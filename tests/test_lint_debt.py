"""`scripts/lint_debt.py` holds the lint and type debt to shrinking.

CI's Lint job runs the script itself with the pinned Ruff and ty. These tests
pin its decisions on hand-built inputs, so a change to the script that lets
debt grow fails here without either tool installed.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from collections import Counter
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "lint_debt.py"
_SPEC = importlib.util.spec_from_file_location("lint_debt", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
lint_debt = importlib.util.module_from_spec(_SPEC)
sys.modules["lint_debt"] = lint_debt
_SPEC.loader.exec_module(lint_debt)


def _lint(ignores: dict, *, ignore: tuple = (), select: tuple = ("ANN",)) -> dict:
    """A ``[tool]`` table holding only Ruff's lint settings."""
    return {
        "ruff": {
            "lint": {
                "per-file-ignores": ignores,
                "ignore": list(ignore),
                "extend-select": list(select),
            }
        }
    }


def test_an_added_allowance_widens():
    base = _lint({"a.py": ["ANN"]})
    head = _lint({"a.py": ["ANN", "C901"], "b.py": ["ANN"]}, ignore=("E501",))
    assert lint_debt.widened(head, base, {}) == [
        "Ruff now lets E501 pass everywhere.",
        "Ruff now lets C901 pass in a.py.",
        "Ruff now lets ANN pass in b.py.",
    ]


def test_a_renamed_file_keeps_its_entry_but_no_more():
    base = _lint({"old.py": ["ANN"]})
    assert (
        lint_debt.widened(_lint({"new.py": ["ANN"]}), base, {"new.py": "old.py"}) == []
    )
    assert lint_debt.widened(
        _lint({"new.py": ["ANN", "C901"]}), base, {"new.py": "old.py"}
    ) == ["Ruff now lets C901 pass in new.py."]


def test_removing_an_allowance_or_dropping_a_rule():
    base = _lint({"a.py": ["ANN", "C901"]}, select=("ANN", "C901"))
    assert (
        lint_debt.widened(_lint({"a.py": ["ANN"]}, select=("ANN", "C901")), base, {})
        == []
    )
    assert lint_debt.widened(_lint({"a.py": ["ANN"]}, select=("ANN",)), base, {}) == [
        "Ruff no longer selects C901."
    ]


def test_a_replaced_rule_passes_its_allowances_to_its_successor():
    base = _lint({"a.py": ["PLR0913"], "old.py": ["PLR0913"]}, select=("PLR0913",))
    head = _lint(
        {"a.py": ["PLR0917"], "new.py": ["PLR0917"], "b.py": ["PLR0917"]},
        select=("PLR0917",),
    )
    assert lint_debt.widened(head, base, {"new.py": "old.py"}) == [
        "Ruff now lets PLR0917 pass in b.py."
    ]
    assert lint_debt.widened(_lint({}, select=()), base, {}) == [
        "Ruff no longer selects PLR0913."
    ]


def test_a_debt_entry_that_suppresses_nothing_is_stale():
    debt = {"a.py": ["ANN", "C901"], "b.py": ["PLR0912"]}
    violations = [("a.py", "ANN001"), ("b.py", "PLR0912"), ("c.py", "C901")]
    assert lint_debt.stale_entries(debt, violations) == [
        "a.py: C901 no longer fires; delete it from the debt list."
    ]


def test_glob_entries_are_not_debt():
    tool = _lint({"tests/*": ["ANN"], "a.py": ["C901"]})
    assert lint_debt.debt_entries(lint_debt.lint_table(tool)) == {"a.py": ["C901"]}


def test_every_ruff_setting_that_lets_a_rule_pass_counts():
    base = _lint({})
    head = _lint({})
    head["ruff"]["lint"]["extend-per-file-ignores"] = {"a.py": ["ANN"]}
    head["ruff"]["lint"]["extend-ignore"] = ["E501"]
    head["ruff"]["extend-exclude"] = ["vendor/"]
    assert lint_debt.widened(head, base, {}) == [
        "Ruff now lets E501 pass everywhere.",
        "Ruff now lets ANN pass in a.py.",
        "Ruff now skips vendor/.",
    ]


def _ty(**settings: object) -> dict:
    return {"ty": settings}


def test_weakening_ty_widens():
    base = _ty(
        rules={"unsound-return": "error", "unsound-yield": "error"},
        src={"include": ["pkg", "extra.py"]},
        terminal={"error-on-warning": True},
        baseline="ty-baseline.json",
    )
    head = _ty(
        analysis={"allowed-unresolved-imports": ["optional.**"]},
        rules={"unsound-return": "warn", "deprecated": "ignore"},
        src={"include": ["pkg"], "exclude": ["pkg/old.py"]},
        terminal={"error-on-warning": False},
        baseline="other.json",
        overrides=[{"include": ["pkg/a.py"], "rules": {"x": "ignore"}}],
    )
    assert lint_debt.widened(head, base, {}) == [
        "ty now reports deprecated as ignore.",
        "ty now reports unsound-return as warn.",
        "ty no longer sets unsound-yield to error.",
        "ty has a new override, which relaxes rules for the files it names.",
        "ty no longer checks extra.py.",
        "ty now skips pkg/old.py.",
        "ty warnings no longer fail the run.",
        "ty now lets optional.** go unchecked (allowed-unresolved-imports).",
        "ty reads its baseline from other.json now.",
    ]


def test_strengthening_ty_is_not_widening():
    base = _ty(
        rules={"unsound-return": "warn"},
        overrides=[{"include": ["pkg/a.py"]}],
        terminal={"error-on-warning": False},
    )
    head = _ty(
        rules={"unsound-return": "error"},
        terminal={"error-on-warning": True},
        baseline="b.json",
    )
    assert (
        lint_debt.widened(head, {"ty": base["ty"] | {"baseline": "b.json"}}, {}) == []
    )


def test_the_branch_that_brings_the_baseline_may_reshape_ty():
    base = _ty(
        overrides=[{"include": ["pkg/a.py"]}], terminal={"error-on-warning": False}
    )
    head = _ty(
        baseline="ty-baseline.json", analysis={"allowed-unresolved-imports": ["x"]}
    )
    assert lint_debt.widened(head, base, {}) == []


def _baseline(**files: list[tuple[str, int, int]]) -> dict:
    return {
        "version": 0,
        "files": {
            path.replace("__", "/") + ".py": [
                {"rule": rule, "startColumn": a, "endColumn": b, "lineCount": 1}
                for rule, a, b in entries
            ]
            for path, entries in files.items()
        },
    }


def test_baseline_entries_count_each_finding():
    entries = lint_debt.baseline_entries(
        _baseline(pkg__a=[("x", 1, 2), ("x", 1, 2), ("y", 3, 4)])
    )
    assert entries == {"pkg/a.py": Counter({("x", 1, 2, 1): 2, ("y", 3, 4, 1): 1})}


def test_a_grown_baseline_names_what_it_gained():
    before = lint_debt.baseline_entries(_baseline(a=[("x", 1, 2)]))
    after = lint_debt.baseline_entries(
        _baseline(a=[("x", 1, 2), ("x", 1, 2)], b=[("y", 5, 9)])
    )
    grown = lint_debt.baseline_difference(after, before)
    assert lint_debt.describe(grown) == ["a.py: 1 × x", "b.py: 1 × y"]
    assert lint_debt.baseline_difference(before, after) == {}


def test_a_renamed_file_keeps_its_baseline():
    before = lint_debt.baseline_entries(_baseline(old=[("x", 1, 2)]))
    after = lint_debt.baseline_entries(_baseline(new=[("x", 1, 2)]))
    assert lint_debt.baseline_difference(after, before, {"new.py": "old.py"}) == {}
    assert lint_debt.baseline_difference(after, before) != {}


def test_the_committed_baseline_reads():
    document = json.loads((lint_debt.ROOT / lint_debt.BASELINE).read_text("utf-8"))
    assert document["version"] == 0
    entries = lint_debt.baseline_entries(document)
    # A clean run writes an empty files mapping. A missing mapping is invalid.
    assert {path: counts.total() for path, counts in entries.items()} == {
        path: len(findings) for path, findings in document["files"].items()
    }
    assert all(path.endswith(".py") for path in entries)


_DIFF = """\
diff --git a/pkg/a.py b/pkg/a.py
--- a/pkg/a.py
+++ b/pkg/a.py
@@ -3,0 +4,2 @@ def f():
+    x = 1
+    y = 2
@@ -10 +12 @@ def g():
-    old
+    new
diff --git a/pkg/gone.py b/pkg/gone.py
--- a/pkg/gone.py
+++ /dev/null
@@ -1,2 +0,0 @@
-a
-b
"""


def test_function_names_are_qualified():
    source = "def f():\n    def inner():\n        pass\n\nclass C:\n    def m(self):\n        pass\n"
    assert lint_debt.function_names(source) == {1: "f", 2: "f.inner", 6: "C.m"}


def test_a_stale_entry_fails_only_in_a_file_the_branch_changes(tmp_path, monkeypatch):
    for name in ("a.py", "b.py"):
        (tmp_path / name).write_text("", encoding="utf-8")
    monkeypatch.setattr(lint_debt, "ROOT", tmp_path)
    debt = {"a.py": ["ANN"], "b.py": ["ANN"]}
    assert lint_debt.stale_entries(debt, [], {"b.py"}) == [
        "b.py: ANN no longer fires; delete it from the debt list."
    ]
    assert len(lint_debt.stale_entries(debt, [])) == 2


def _ruff(**lint) -> dict:
    return {"ruff": {"lint": lint}}


def test_a_setting_the_script_cannot_read_widens():
    """Any change to a Ruff or ty setting the checks do not read fails, since
    the script cannot tell whether it loosens one."""
    base = _ruff(**{"flake8-annotations": {"ignore-fully-untyped": False}})
    head = _ruff(**{"flake8-annotations": {"ignore-fully-untyped": True}})
    assert lint_debt.unread_changes(head, base) == [
        "[tool.ruff] lint.flake8-annotations.ignore-fully-untyped changed; this "
        "check cannot tell whether that loosens it (see scripts/lint_debt.py)."
    ]
    moved = {"ty": {"environment": {"python-version": "3.14"}}}
    assert lint_debt.unread_changes(moved, {"ty": {}})
    added = _ruff(**{"dummy-variable-rgx": "^_|.*"})
    assert lint_debt.unread_changes(added, _ruff())


def test_a_ceiling_may_fall_but_not_rise():
    def at(n: int) -> dict:
        return _ruff(pylint={"max-args": n}, mccabe={"max-complexity": n})

    assert lint_debt.unread_changes(at(5), at(8)) == []
    assert lint_debt.unread_changes(at(8), at(5)) == [
        "Ruff's lint.mccabe.max-complexity rises from 5 to 8.",
        "Ruff's lint.pylint.max-args rises from 5 to 8.",
    ]


def test_settings_the_checks_read_or_layout_settings_pass():
    base = {"ruff": {"line-length": 88, "format": {"quote-style": "double"}}}
    head = {"ruff": {"line-length": 100, "format": {"quote-style": "single"}}}
    assert lint_debt.unread_changes(head, base) == []
    assert lint_debt.unread_changes(_lint({"a.py": ["ANN"]}), _lint({})) == []


def test_a_narrow_select_drops_ruffs_defaults():
    assert lint_debt.widened(_ruff(select=["ANN"]), _ruff(), {}) == [
        f"Ruff no longer selects {rule}." for rule in ("E4", "E7", "E9", "F")
    ]


def test_only_real_comments_count():
    source = 'x = "# noqa"  # noqa: ANN001\ny = 1\n"""\n# ty: ignore\n"""\n'
    assert lint_debt.comments(source) == {1: "# noqa: ANN001"}


def test_a_suppression_names_its_rule_and_its_reason():
    added = {
        "a.py": {
            1: "# ruff: noqa: ANN",
            2: "# noqa",
            3: "# noqa: ANN001",
            4: "# noqa: ANN001 — a callback's fixed signature",
            5: "# noqa: E501",
            6: "# ty: ignore[invalid-argument-type]",
            7: "# ty: ignore[invalid-argument-type] - pandas' stub is wrong",
            8: "# noqa: FBT002 -",
            9: "# flake8: noqa",
            10: "# NOQA",
            11: "# type: ignore[arg-type]",
            12: "# noqa: ann001",
            13: "# noqa: E501 ANN001",
        }
    }
    assert lint_debt.suppressions(added) == [
        "a.py:1: a file-wide `# noqa`.",
        "a.py:2: a `# noqa` that names no rule.",
        "a.py:3: `# noqa: ANN001` without its reason.",
        "a.py:6: `# ty: ignore` without its reason.",
        "a.py:8: `# noqa: FBT002` without its reason.",
        "a.py:9: a file-wide `# noqa`.",
        "a.py:10: a `# noqa` that names no rule.",
        "a.py:11: `# type: ignore` without its reason.",
        "a.py:12: `# noqa: ann001` without its reason.",
        "a.py:13: `# noqa: E501 ANN001` without its reason.",
    ]


def test_added_text_is_each_new_lines_text():
    assert lint_debt.added_text(_DIFF) == {
        "pkg/a.py": {4: "    x = 1", 5: "    y = 2", 12: "    new"}
    }


def test_a_ceiling_ruff_sets_by_default_may_not_rise():
    assert lint_debt.unread_changes(_ruff(mccabe={"max-complexity": 50}), _ruff()) == [
        "Ruff's lint.mccabe.max-complexity rises from 10 to 50."
    ]
    assert lint_debt.unread_changes(_ruff(), _ruff(pylint={"max-args": 3})) == [
        "Ruff's lint.pylint.max-args rises from 3 to 5."
    ]


def test_a_ban_may_be_added_but_not_lifted():
    def banned(*apis: str) -> dict:
        table = {api: {"msg": "no"} for api in apis}
        return _ruff(**{"flake8-tidy-imports": {"banned-api": table}})

    assert lint_debt.unread_changes(banned("a.b", "c.d"), banned("a.b")) == []
    assert lint_debt.unread_changes(banned("a.b"), banned("a.b", "c.d")) == [
        "Ruff no longer bans c.d."
    ]


def _finding(code: str, row: int, message: str = "m", path: str = "a.py") -> dict:
    return {
        "filename": path,
        "code": code,
        "message": message,
        "location": {"row": row},
    }


def test_a_finding_is_its_function_code_and_message():
    ann = _finding("ANN001", 3, "Missing type annotation for `df`")
    assert lint_debt.finding_key(ann, "f") == ("f", "ANN001", ann["message"])
    # An old function that grew is the same finding, whatever its numbers.
    c901 = _finding("C901", 1, "`f` is too complex (14 > 10)")
    assert lint_debt.finding_key(c901, "f") == ("f", "C901")


def test_a_finding_is_new_only_beyond_what_the_base_had():
    df = ("f", "ANN001", "`df`")
    before = [("a.py", df), ("a.py", ("g", "C901"))]
    now = [
        ("a.py", df, "a.py:9: ANN001 `df`", False),  # moved down: the same one
        ("a.py", ("g", "C901"), "a.py:20: C901 g", True),  # an old function grown
        ("a.py", ("f", "ANN001", "`fig`"), "a.py:10: ANN001 `fig`", True),
        ("b.py", ("h", "ANN001", "`df`"), "b.py:3: ANN001 `df`", True),
    ]
    assert lint_debt.new_findings(before, now) == [
        "a.py:10: ANN001 `fig`",
        "b.py:3: ANN001 `df`",
    ]
    # Two where the base had one: the one on an added line is new.
    twice = [
        ("a.py", df, "a.py:4: ANN001 `df`", False),
        ("a.py", df, "a.py:30: ANN001 `df`", True),
    ]
    assert lint_debt.new_findings([("a.py", df)], twice) == ["a.py:30: ANN001 `df`"]


def test_a_finding_matches_in_another_file_only_once_its_function_left():
    key = ("render", "C901")
    elsewhere = [("b.py", key, "b.py:1: C901 render", True)]
    # `render` is still in a.py at the head (fixed there): b.py's is new.
    assert lint_debt.new_findings([("a.py", key)], elsewhere) == ["b.py:1: C901 render"]
    # `render` left a.py (moved, or a.py deleted): b.py's is the same one.
    assert lint_debt.new_findings([(None, key)], elsewhere) == []


def test_a_rename_or_a_move_keeps_a_functions_name_but_a_copy_does_not():
    body, other = "body", "edited"
    before = {"a.py": {("refusal", body), ("keep", "k")}}
    # Renamed, unchanged: the old name.
    renamed = {"a.py": {("refusal_for", body), ("keep", "k")}}
    assert lint_debt.renamed_functions(before, renamed) == {
        ("a.py", "refusal_for"): "refusal"
    }
    # Moved to another file: the old name.
    moved = {"a.py": {("keep", "k")}, "b.py": {("refusal", body)}}
    assert lint_debt.renamed_functions(before, moved) == {
        ("b.py", "refusal"): "refusal"
    }
    # Copied, the original kept, edited or not: the copy is new.
    for original in (body, other):
        copied = {"a.py": {("refusal", original), ("copy", body), ("keep", "k")}}
        assert lint_debt.renamed_functions(before, copied) == {}
    # Renamed and edited at once: new.
    both = {"a.py": {("refusal_for", other), ("keep", "k")}}
    assert lint_debt.renamed_functions(before, both) == {}


def test_a_line_belongs_to_its_innermost_function():
    source = (
        "x = 1\n"
        "@dec\n"
        "def f(\n"
        "    a,\n"
        "):\n"
        "    def g():\n"
        "        pass\n"
        "class C:\n"
        "    def m(self):\n"
        "        pass\n"
    )
    scope = lint_debt.scopes(source)
    assert [scope(row) for row in range(1, 11)] == [
        "<module>",
        "f",
        "f",
        "f",
        "f",
        "f.g",
        "f.g",
        "<module>",
        "C.m",
        "C.m",
    ]


_SPACED = (
    "diff --git a/a b.py b/a b.py\n"
    "--- a/a b.py\t\n"
    "+++ b/a b.py\t\n"
    "@@ -1,0 +1,2 @@\n"
    "+++ not a header\n"
    "+x = 1\n"
    "diff --git a/new.py b/new.py\n"
    "new file mode 100644\n"
    "--- /dev/null\n"
    "+++ b/new.py\n"
    "@@ -0,0 +1 @@\n"
    "+y = 2\n"
    "diff --git a/gone.py b/gone.py\n"
    "--- a/gone.py\n"
    "+++ /dev/null\n"
    "@@ -1 +0,0 @@\n"
    "-z = 3\n"
)


def test_the_diff_reads_paths_with_spaces_and_lines_that_look_like_headers():
    assert lint_debt.parse_diff(_SPACED) == [
        ("a b.py", "a b.py", {1: "++ not a header", 2: "x = 1"}),
        (None, "new.py", {1: "y = 2"}),
        ("gone.py", None, {}),
    ]


def test_only_a_branch_that_changes_no_python_may_grow_the_baseline():
    assert lint_debt.changes_python({"scanpath_studio/x.py"})
    assert lint_debt.changes_python({"scanpath_studio/zz.pyi"})
    assert lint_debt.changes_python({"tests/test_x.py"})
    assert not lint_debt.changes_python({"ty-baseline.json", "pyproject.toml"})


def test_renamed_and_changed_files_keep_their_names_as_written(tmp_path, monkeypatch):
    """git quotes a name with a space or a non-ASCII letter unless asked not
    to: the debt check reads them as written."""
    import subprocess

    def run(*args: str) -> None:
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    run("init", "-q", "-b", "main")
    run("config", "user.email", "t@example.com")
    run("config", "user.name", "t")
    (tmp_path / "café.py").write_text("x = 1\n" * 20, encoding="utf-8")
    run("add", ".")
    run("commit", "-q", "-m", "base")
    base = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True
    ).stdout.strip()
    run("mv", "café.py", "a b.py")
    (tmp_path / "ñ.py").write_text("y = 2\n", encoding="utf-8")
    run("add", ".")
    monkeypatch.setattr(lint_debt, "ROOT", tmp_path)
    assert lint_debt.renamed_files(base) == {"a b.py": "café.py"}
    assert lint_debt.changed_files(base) == {"a b.py", "ñ.py"}


_FAKE_MAX_BRANCHES = 2


_FAKE_MAX_POSITIONAL = 5


def _fake_ruff(source: str, path: str) -> list[dict]:
    """The findings the debt check reads, from a few lines of AST: each
    unannotated argument (ANN001), unused argument (ARG001), missing return
    annotation (ANN201 or ANN202), function with more than two ``if``
    (C901) and function with more than five positional parameters
    (PLR0917). The check's glue is under test here, not Ruff's rules, and
    the test job installs no Ruff."""
    import ast

    findings = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.FunctionDef):
            continue
        for arg in node.args.args:
            if arg.annotation is None and arg.arg != "self":
                findings.append(
                    {
                        "filename": path,
                        "code": "ANN001",
                        "message": "Missing type annotation for function "
                        f"argument `{arg.arg}`",
                        "location": {"row": arg.lineno},
                    }
                )
        used = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
        findings += [
            {
                "filename": path,
                "code": "ARG001",
                "message": f"Unused function argument: `{arg.arg}`",
                "location": {"row": arg.lineno},
            }
            for arg in node.args.args
            if arg.arg not in used
        ]
        branches = sum(isinstance(child, ast.If) for child in ast.walk(node))
        if branches > _FAKE_MAX_BRANCHES:
            findings.append(
                {
                    "filename": path,
                    "code": "C901",
                    "message": f"`{node.name}` is too complex "
                    f"({branches} > {_FAKE_MAX_BRANCHES})",
                    "location": {"row": node.lineno},
                }
            )
        positional = len(node.args.posonlyargs) + len(node.args.args)
        if positional > _FAKE_MAX_POSITIONAL:
            findings.append(
                {
                    "filename": path,
                    "code": "PLR0917",
                    "message": "Too many positional arguments "
                    f"({positional} > {_FAKE_MAX_POSITIONAL})",
                    "location": {"row": node.lineno},
                }
            )
        if node.returns is None:
            private = node.name.startswith("_")
            findings.append(
                {
                    "filename": path,
                    "code": "ANN202" if private else "ANN201",
                    "message": "Missing return type annotation for "
                    f"{'private' if private else 'public'} function `{node.name}`",
                    "location": {"row": node.lineno},
                }
            )
    return findings


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A git repository the debt check reads as its own, with Ruff stood in
    for by `_fake_ruff`; ``repo(files)`` commits ``files`` and returns the
    commit."""
    import subprocess

    def run(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=tmp_path, check=True, capture_output=True, text=True
        ).stdout

    run("init", "-q", "-b", "main")
    run("config", "user.email", "t@example.com")
    run("config", "user.name", "t")
    monkeypatch.setattr(lint_debt, "ROOT", tmp_path)
    monkeypatch.setattr(lint_debt, "ruff_source", _fake_ruff)

    def ruff_without_debt(paths=(".",)) -> list[dict]:
        files = (
            sorted(p.name for p in tmp_path.glob("*.py"))
            if tuple(paths) == (".",)
            else paths
        )
        return [
            f
            for path in files
            for f in _fake_ruff((tmp_path / path).read_text(encoding="utf-8"), path)
        ]

    monkeypatch.setattr(lint_debt, "ruff_without_debt", ruff_without_debt)

    def write(files: dict[str, str | None], *, commit: bool = True) -> str:
        for name, text in files.items():
            if text is None:
                run("rm", "-q", name)
            elif text.startswith("mv "):
                run("mv", text[3:], name)
            else:
                (tmp_path / name).write_text(text, encoding="utf-8")
                run("add", name)
        if commit:
            run("commit", "-q", "-m", "c")
        return run("rev-parse", "HEAD").strip()

    return write


def _new_code(debt: dict[str, list[str]], base: str, base_debt=None) -> list[str]:
    diff = lint_debt.python_diff(base)
    return lint_debt.check_new_code(debt, base, diff, base_debt)


_RENDER = "def render(figure):\n    return figure\n"
_OTHER = "def other(x: int) -> int:\n    return x\n"


def test_new_code_in_a_debt_file_is_flagged_and_a_pure_rename_is_not(repo):
    debt = {"a.py": ["ANN"]}
    base = repo({"a.py": _RENDER + "\n\n" + _OTHER})
    repo(
        {"a.py": _RENDER + "\n\n" + _OTHER + "\n\ndef added(df):\n    pass\n"},
        commit=False,
    )
    found = _new_code(debt, base)
    assert found[0] == (
        "New code in files on the debt list breaks the limits the list "
        "exempts only old code from:"
    )
    assert sorted(found[1:]) == [
        "  a.py:9: ANN001 Missing type annotation for function argument `df`",
        "  a.py:9: ANN201 Missing return type annotation for public function `added`",
    ]
    # A pure rename keeps its findings, the return annotation's included,
    # whose message names the function, and across public and private.
    repo({"a.py": _RENDER.replace("render", "_draw") + "\n\n" + _OTHER}, commit=False)
    assert _new_code(debt, base) == []


def test_a_debt_file_that_only_shrinks_excuses_nothing_elsewhere(repo):
    debt = {"a.py": ["ANN"], "b.py": ["ANN"]}
    base = repo({"a.py": _OTHER, "b.py": "\n" + _RENDER})
    # `b.py` loses a blank line and `a.py` gains a `render(figure)` of its own:
    # b's still holds its findings, so a's is new.
    repo({"a.py": _OTHER + "\n\n" + _RENDER, "b.py": _RENDER}, commit=False)
    assert sorted(line.strip() for line in _new_code(debt, base)[1:]) == [
        "a.py:5: ANN001 Missing type annotation for function argument `figure`",
        "a.py:5: ANN201 Missing return type annotation for public function `render`",
    ]
    # Moved from one debt file to the other: not new.
    repo({"a.py": _OTHER + "\n\n" + _RENDER, "b.py": "\n"}, commit=False)
    assert _new_code(debt, base) == []


def test_code_moved_out_of_a_deleted_debt_file_is_not_new(repo):
    base = repo({"a.py": _OTHER, "gone.py": _RENDER})
    repo({"a.py": _OTHER + "\n\n" + _RENDER, "gone.py": None}, commit=False)
    # The deleted file's entry leaves the list with it; its findings count by
    # the base's list.
    assert (
        _new_code({"a.py": ["ANN"]}, base, {"a.py": ["ANN"], "gone.py": ["ANN"]}) == []
    )


_SIX = (
    "def place(a: int, b: int, c: int, d: int, e: int, f: int) -> int:\n"
    "    return a + b + c + d + e + f\n"
)


def test_a_replaced_rules_old_findings_are_not_new(repo):
    base = repo({"a.py": _SIX + "\n\n" + _OTHER})
    repo(
        {"a.py": _SIX + "\n\n" + _OTHER + "\n\n" + _OTHER.replace("other", "more")},
        commit=False,
    )
    # The base listed the old argument cap; its findings excuse the new one's.
    assert _new_code({"a.py": ["PLR0917"]}, base, {"a.py": ["PLR0913"]}) == []
    # A function the branch adds still meets the new cap.
    repo({"a.py": _SIX + "\n\n" + _SIX.replace("place", "again")}, commit=False)
    assert [
        line.strip()
        for line in _new_code({"a.py": ["PLR0917"]}, base, {"a.py": ["PLR0913"]})[1:]
    ] == ["a.py:5: PLR0917 Too many positional arguments (6 > 5)"]


def test_a_debt_entry_for_a_file_that_no_longer_exists_is_stale(repo):
    repo({"a.py": _RENDER})
    debt = {"a.py": ["ANN"], "moved_away.py": ["ANN"]}
    violations = [("a.py", "ANN001")]
    assert lint_debt.stale_entries(debt, violations, changed=set()) == [
        "moved_away.py: ANN no longer fires; delete it from the debt list."
    ]


_BRANCHY = (
    "def compare(a: int) -> int:\n"
    "    if a:\n        a += 1\n"
    "    if a > 1:\n        a += 1\n"
    "    if a > 2:\n        a += 1\n"
    "    return a\n"
)
_PLAIN = "def compare(a: int) -> int:\n    return a\n"


def test_a_function_fixed_in_one_file_excuses_none_added_in_another(repo):
    debt = {"a.py": ["C901"], "b.py": ["C901"]}
    base = repo({"a.py": _OTHER, "b.py": _BRANCHY})
    repo({"a.py": _OTHER + "\n\n" + _BRANCHY, "b.py": _PLAIN}, commit=False)
    assert [line.strip() for line in _new_code(debt, base)[1:]] == [
        "a.py:5: C901 `compare` is too complex (3 > 2)"
    ]


def test_a_function_grown_past_a_cap_is_new_but_one_already_over_may_grow(repo):
    debt = {"a.py": ["C901"]}
    base = repo({"a.py": _BRANCHY.replace("    if a > 2:\n        a += 1\n", "")})
    repo({"a.py": _BRANCHY}, commit=False)
    assert len(_new_code(debt, base)) == 2
    base = repo({"a.py": _BRANCHY})
    repo(
        {
            "a.py": _BRANCHY.replace(
                "    return a", "    if a > 3:\n        a += 1\n    return a"
            )
        },
        commit=False,
    )
    assert _new_code(debt, base) == []


def _pyproject(debt: dict[str, list[str]]) -> str:
    table = "\n".join(f'"{path}" = {json.dumps(rules)}' for path, rules in debt.items())
    return (
        f"[tool.ruff.lint]\nselect = []\n\n[tool.ruff.lint.per-file-ignores]\n{table}\n"
    )


@pytest.fixture
def checked(repo, monkeypatch):
    """``check`` on the repository, with ty's half stood in for."""
    monkeypatch.setattr(lint_debt, "check_baseline", lambda committed: [])
    monkeypatch.setattr(lint_debt, "check_baseline_growth", lambda *a, **k: [])
    return repo


def test_the_check_reads_a_deleted_files_code_by_the_bases_list(checked):
    base = checked(
        {
            "pyproject.toml": _pyproject({"a.py": ["ANN"], "gone.py": ["ANN"]}),
            lint_debt.BASELINE: '{"files": {}}',
            "a.py": _RENDER,
            "gone.py": _RENDER.replace("render", "draw"),
        }
    )
    checked(
        {
            "pyproject.toml": _pyproject({"a.py": ["ANN"]}),
            "a.py": _RENDER + "\n\n" + _RENDER.replace("render", "draw"),
            "gone.py": None,
        }
    )
    assert lint_debt.check(base) == []


def test_the_check_finds_a_renamed_files_entry_left_behind(checked):
    base = checked(
        {
            "pyproject.toml": _pyproject({"old.py": ["ANN"]}),
            lint_debt.BASELINE: '{"files": {}}',
            "old.py": _RENDER,
        }
    )
    checked(
        {
            "pyproject.toml": _pyproject({"old.py": ["ANN"], "new.py": ["ANN"]}),
            "new.py": "mv old.py",
        }
    )
    assert "old.py: ANN no longer fires; delete it from the debt list." in (
        lint_debt.check(base)
    )


def test_a_line_removed_can_break_a_rule_too(repo):
    """Deleting the only use of an argument leaves it unused: new, though
    the branch adds no line to the file."""
    debt = {"a.py": ["ANN", "ARG"]}
    base = repo({"a.py": "def use(df) -> None:\n    print(df)\n    pass\n"})
    repo({"a.py": "def use(df) -> None:\n    pass\n"}, commit=False)
    assert [line.strip() for line in _new_code(debt, base)[1:]] == [
        "a.py:1: ARG001 Unused function argument: `df`"
    ]
