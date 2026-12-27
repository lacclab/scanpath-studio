"""The guides point at code that exists.

AGENTS.md's module map names every module of the package, and only modules
that exist; each rule in `.claude/rules/` loads for the modules it names; and
every `module.name` the guides and the review checklist cite still resolves.

The map is how an agent (or a person) finds where a rule lives. A module
missing from it is one nobody is pointed at, and a name left behind after a
move points at nothing.
"""

from __future__ import annotations

import ast
import re
import subprocess
from pathlib import Path

import scanpath_studio
from tests.package_modules import MODULE_FILES, load

ROOT = Path(scanpath_studio.__file__).parent.parent


def _mapped() -> set[str]:
    text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    start = text.index("```text\nscanpath_studio/")
    block = text[start : text.index("```", start + len("```text"))]
    return set(re.findall(r"\b([a-z_][a-z0-9_]*\.py)\b", block))


def test_every_module_is_on_the_map():
    modules = {path.name for path in MODULE_FILES.values()}
    missing = sorted(modules - _mapped())
    assert not missing, (
        f"add these to AGENTS.md's module map, with what each holds: {missing}"
    )


def test_every_name_on_the_map_is_a_module():
    modules = {path.name for path in MODULE_FILES.values()}
    stale = sorted(_mapped() - modules)
    assert not stale, f"AGENTS.md's module map names files that are gone: {stale}"


def _rule_paths(text: str) -> set[str]:
    header = text.split("---", 2)[1]
    return {
        path.rpartition("/")[2]
        for path in re.findall(r'"scanpath_studio/([^"]+)"', header)
    }


def test_every_path_in_a_rules_header_matches_a_file():
    stale = [
        f"{rule.name}: {path}"
        for rule in sorted((ROOT / ".claude" / "rules").glob("*.md"))
        for path in re.findall(
            r'^  - "([^"]+)"',
            rule.read_text(encoding="utf-8").split("---", 2)[1],
            re.MULTILINE,
        )
        if not any(ROOT.glob(path))
    ]
    assert not stale, f"these load for no file: {stale}"


def test_every_rule_loads_for_the_modules_it_names():
    """A rule in `.claude/rules/` loads only for the files its `paths:` header
    lists, so a module the rule names (`data.pick_column`, `plots.py`) must be
    among them, or editing that module never shows the rule."""
    modules = set(MODULE_FILES)
    gaps = {}
    for rule in sorted((ROOT / ".claude" / "rules").glob("*.md")):
        text = rule.read_text(encoding="utf-8")
        listed = _rule_paths(text)
        named = set(re.findall(r"`([a-z_]+)\.[A-Za-z_]", text)) & modules
        missing = sorted(
            m
            for m in named
            if f"{m}.py" not in listed
            and not any(p.endswith("*.py") and m.startswith(p[:-4]) for p in listed)
        )
        if missing:
            gaps[rule.name] = missing
    assert not gaps, f"add these modules to the rules' paths: headers: {gaps}"


# The files that point an agent or a reviewer at code by name. A name left
# behind after a rename sends the reader to code that is gone, and nothing
# else checks these files.
_GUIDES = (
    "AGENTS.md",
    "CLAUDE.md",
    "REVIEW.md",
    "RENDER_PATHS.md",
    "CONTRIBUTING.md",
    ".github/copilot-instructions.md",
)

# A backticked ``module.name`` (or ``module.Class.attr``), optionally written
# as a call.
_REFERENCE = re.compile(
    r"(?<![/\w.])`([a-z_][a-z0-9_]*)((?:\.[A-Za-z_][A-Za-z0-9_]*)+)(?:\([^`]*\))?`"
)
# `annotations.json`, `pyproject.toml`: a file, not code.
_FILE_SUFFIXES = frozenset(
    [
        "json",
        "py",
        "md",
        "toml",
        "yml",
        "yaml",
        "csv",
        "tsv",
        "txt",
        "html",
        "parquet",
        "zip",
        "png",
        "svg",
        "pdf",
        "bib",
        "cff",
        "log",
        "ipynb",
        "sh",
        "gif",
        "mp4",
        "lock",
        "cfg",
        "ini",
    ]
)
# Prefixes the guides use for things that are not this repo's modules: a
# library's import alias, a local variable in an example, a tool.
_NOT_CODE = frozenset(
    [
        "at",
        "df",
        "fig",
        "layout",
        "np",
        "pd",
        "st",
        "streamlit",
        "raw_gaze",
        "uv",
        "plotly",
        "px",
        "go",
        "os",
        "sys",
    ]
)
# Code outside the package that the guides also name.
_OTHER_CODE = ("scripts", "desktop", "tests")


def _guide_files() -> list[Path]:
    """The guides, and every tracked Markdown file under ``.claude/`` — never
    another branch's worktree checked out beneath it."""
    tracked = subprocess.run(
        ["git", "ls-files", "--", ".claude/*.md"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    files = [ROOT / name for name in (*_GUIDES, *tracked)]
    return [path for path in files if path.is_file()]


def _top_level_names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = set()
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names |= {t.id for t in node.targets if isinstance(t, ast.Name)}
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    return names


def _has(target: object, name: str) -> bool:
    """``target.name`` exists — counting a dataclass field without a
    default, which is no class attribute."""
    return hasattr(target, name) or name in getattr(target, "__dataclass_fields__", {})


def _resolves(module: str, parts: list[str], modules: set[str]) -> bool:
    if module in modules:
        target: object = load(module)
        for part in parts:
            if not _has(target, part):
                return False
            target = getattr(target, part, None)
        return True
    for folder in _OTHER_CODE:
        path = ROOT / folder / f"{module}.py"
        if path.is_file():
            return parts[0] in _top_level_names(path)
    return module in _NOT_CODE


def _unresolved(text: str, modules: set[str]) -> set[str]:
    stale = set()
    for module, dotted in _REFERENCE.findall(text):
        parts = dotted.lstrip(".").split(".")
        if parts[-1] in _FILE_SUFFIXES:
            continue
        if not _resolves(module, parts, modules):
            stale.add(f"{module}{dotted}")
    return stale


def test_every_code_name_in_the_guides_exists():
    """`module.name` in the agent guides and the review checklist names
    something that module holds (or re-exports), so a rename that leaves a
    guide behind fails here rather than misleading the next reader."""
    modules = set(MODULE_FILES)
    stale = {}
    for path in _guide_files():
        missing = _unresolved(path.read_text(encoding="utf-8"), modules)
        if missing:
            stale[str(path.relative_to(ROOT))] = sorted(missing)
    assert not stale, f"these guides name code that no longer exists: {stale}"


def test_the_reference_check_sees_a_stale_name():
    modules = {"documents", "figure_fields"}
    assert _unresolved("see `documents.envelope`", modules) == set()
    assert _unresolved("see `documents.envelope(fmt, body)`", modules) == set()
    # A renamed attribute, and a module that is gone.
    assert _unresolved("`documents.no_such(x)` and `utils.combo_source`", modules) == {
        "documents.no_such",
        "utils.combo_source",
    }
    # A dataclass field without a default is still a name.
    assert _unresolved("`figure_fields.FigureSettings.canvas_width`", modules) == set()
    # Files, paths and library aliases are not references.
    assert (
        _unresolved(
            "`documents.json`, `data.parquet`, `tests/fixtures/x.y`, `st.session_state`",
            modules,
        )
        == set()
    )
    # Code outside the package resolves against its file.
    assert _unresolved("`docs_support.no_such_name`", modules) == {
        "docs_support.no_such_name"
    }
