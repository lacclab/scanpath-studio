#!/usr/bin/env python3
"""Keep the lint and type debt from growing.

The code written before the project's lint and type limits is let off them in
two places: Ruff's per-file ignores in ``pyproject.toml``, and the type
checker's baseline (``ty-baseline.json``), which records each finding ty
reported when the limits arrived. Both are meant to shrink and never grow. This
script is what holds them to it:

``check``
    Every Ruff per-file entry still suppresses something, and the baseline
    holds exactly the findings ty reports now. A file that passes without its
    entry, or a finding that was fixed, leaves a stale allowance behind that
    would later let the same mistake back in.

``check --base REF``
    Compares with the merge base of ``REF`` too, as a pull request is
    checked. A stale Ruff entry fails only in a file the branch changes, or
    one that no longer exists, since Ruff's findings are per file; a stale baseline entry fails anywhere, since
    a branch can fix a finding in a file it never touches by changing a type
    that file uses. And

    - no Ruff allowance or global ignore is added, no selected rule dropped,
      and no other Ruff or ty setting changed that this script cannot tell
      only tightens;
    - no finding is added to the baseline, unless the branch changes no
      Python file: a regeneration for a ty bump or a dependency release,
      which change what ty reports without any new code;
    - inside the files still on the Ruff debt list, the branch adds no
      finding the list hides: no unannotated argument, boolean flag or unused
      argument, and no function over the size and complexity caps. Findings
      are matched by function, so code that only moves, or a function only
      renamed, is not new; a copy, or a function renamed and edited at once,
      is;
    - no added comment switches a rule off for a whole file, or turns off a
      debt rule or a type check without saying why.

Run it with the pinned tools on CI's Python: ``uv run --python 3.12 --extra
lint python scripts/lint_debt.py check --base origin/main``.
"""

from __future__ import annotations

import argparse
import ast
import io
import json
import re
import subprocess
import sys
import tempfile
import tokenize
import tomllib
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASELINE = "ty-baseline.json"

# Rules a single line breaks: new code meets them, matched by its function,
# code and message.
LINE_RULES = ("ANN", "FBT", "ARG")
# Rules a whole function breaks, reported on its `def` line: a function the
# branch adds meets them, and so does an old one it grows past a cap. An old
# function already over a cap may grow without being split first.
FUNCTION_RULES = ("C901", "PLR0911", "PLR0912", "PLR0915", "PLR0917")
# A selected rule the project replaced with another, and the one replacing it:
# the argument cap counts positional parameters only (PLR0917), since a
# keyword-only parameter is named at every call. Dropping the old rule for the
# new one is no widening, and where an entry let the old rule pass, the new
# one may pass too.
REPLACED_RULES = {"PLR0913": "PLR0917"}

# One ty baseline entry, without its file: the rule and where on its line it
# falls. ty matches entries without line numbers, so code moving up or down a
# file keeps its entry.
Entry = tuple[str, int, int, int]


class GitError(RuntimeError):
    """A git command failed; ``str()`` says which and what git said."""


def git(*args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=ROOT, capture_output=True, text=True, check=False
    )
    if result.returncode:
        raise GitError(f"git {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout


def git_show(ref: str, path: str) -> str | None:
    """``path`` as it was at ``ref``, or None when it did not exist there."""
    try:
        return git("show", f"{ref}:{path}")
    except GitError:
        return None


def tool_table(pyproject: str) -> dict:
    return tomllib.loads(pyproject).get("tool", {})


def lint_table(tool: Mapping) -> dict:
    return tool.get("ruff", {}).get("lint", {})


def debt_entries(lint: Mapping) -> dict[str, list[str]]:
    """The per-file entries that are debt: one named file each. Glob entries
    (``tests/*``) are standing decisions, each with its reason beside it."""
    return {
        path: list(rules)
        for path, rules in lint.get("per-file-ignores", {}).items()
        if "*" not in path
    }


def allowances(tool: Mapping) -> set[tuple[str, str]]:
    """Every ``(where, rule)`` Ruff is told to let pass, from every setting
    that can: a per-file entry is ``(path, rule)``, a global ignore
    ``("*", rule)``, and an excluded path ``("exclude", pattern)``."""
    ruff = tool.get("ruff", {})
    lint = ruff.get("lint", {})
    pairs = set()
    for key in ("per-file-ignores", "extend-per-file-ignores"):
        for table in (lint.get(key, {}), ruff.get(key, {})):
            pairs |= {(path, rule) for path, rules in table.items() for rule in rules}
    for key in ("ignore", "extend-ignore"):
        for table in (lint, ruff):
            pairs |= {("*", rule) for rule in table.get(key, [])}
    for key in ("exclude", "extend-exclude"):
        for table in (lint, ruff):
            pairs |= {("exclude", pattern) for pattern in table.get(key, [])}
    return pairs


# What Ruff selects when the settings name nothing.
RUFF_DEFAULT_SELECT = ("E4", "E7", "E9", "F")


def _selected(tool: Mapping) -> set[str]:
    lint = lint_table(tool)
    return set(lint.get("select", RUFF_DEFAULT_SELECT)) | set(
        lint.get("extend-select", [])
    )


# The Ruff and ty settings the checks above read. Any other change to either
# table fails: the script cannot tell whether it loosens a check (a higher
# `max-args`, `ignore-fully-untyped`, a narrower `include`, another
# `python-version`), so it has to be argued in review and taught to this list.
_RUFF_READ = (
    ("per-file-ignores",),
    ("extend-per-file-ignores",),
    ("ignore",),
    ("extend-ignore",),
    ("exclude",),
    ("extend-exclude",),
    ("lint", "per-file-ignores"),
    ("lint", "extend-per-file-ignores"),
    ("lint", "ignore"),
    ("lint", "extend-ignore"),
    ("lint", "exclude"),
    ("lint", "extend-exclude"),
    ("lint", "select"),
    ("lint", "extend-select"),
    # How code is laid out, not what is reported.
    ("format",),
    ("line-length",),
)
_TY_READ = (
    ("rules",),
    ("overrides",),
    ("src", "include"),
    ("src", "exclude"),
    ("terminal", "error-on-warning"),
    ("analysis", "allowed-unresolved-imports"),
    ("analysis", "replace-imports-with-any"),
    ("baseline",),
)
# Limits a lower value only tightens, with the value Ruff uses when none is
# set.
_CEILINGS = {
    ("lint", "mccabe", "max-complexity"): 10,
    ("lint", "pylint", "max-args"): 5,
    ("lint", "pylint", "max-positional-args"): 5,
    ("lint", "pylint", "max-branches"): 12,
    ("lint", "pylint", "max-returns"): 6,
    ("lint", "pylint", "max-statements"): 50,
}
# Imports Ruff refuses (TID251): adding one or rewording its message only
# tightens.
_BANNED = ("lint", "flake8-tidy-imports", "banned-api")


def _without(table: Mapping, paths: Iterable[tuple[str, ...]]) -> dict:
    """``table`` with the settings at ``paths`` taken out, and any table they
    leave empty."""
    out = json.loads(json.dumps(table))
    for path in paths:
        node = out
        for key in path[:-1]:
            node = node.get(key)
            if not isinstance(node, dict):
                break
        else:
            node.pop(path[-1], None)
    return _prune(out)


def _prune(node: object) -> object:
    if not isinstance(node, dict):
        return node
    pruned = {key: _prune(value) for key, value in node.items()}
    return {key: value for key, value in pruned.items() if value != {}}


def _leaves(
    node: object, prefix: tuple[str, ...] = ()
) -> dict[tuple[str, ...], object]:
    if not isinstance(node, dict) or not node:
        return {prefix: node}
    found = {}
    for key, value in node.items():
        found |= _leaves(value, (*prefix, key))
    return found


def unread_changes(head: Mapping, base: Mapping) -> list[str]:
    """The Ruff and ty settings ``head`` changes that no check here reads."""
    problems = []
    for name, read in (("ruff", _RUFF_READ), ("ty", _TY_READ)):
        now, before = head.get(name, {}), base.get(name, {})
        if name == "ruff":
            problems += _loosened_ruff_limits(now, before)
            read = (*read, *_CEILINGS, _BANNED)
        rest_now, rest_before = (
            _leaves(_without(now, read)),
            _leaves(_without(before, read)),
        )
        problems += [
            f"[tool.{name}] {'.'.join(path)} changed; this check cannot tell "
            "whether that loosens it (see scripts/lint_debt.py)."
            for path in sorted(set(rest_now) | set(rest_before))
            if rest_now.get(path) != rest_before.get(path)
        ]
    return problems


def _loosened_ruff_limits(now: Mapping, before: Mapping) -> list[str]:
    problems = []
    for path, default in _CEILINGS.items():
        old, new = _get(before, path), _get(now, path)
        old = default if old is None else old
        new = default if new is None else new
        if new > old:
            problems.append(f"Ruff's {'.'.join(path)} rises from {old} to {new}.")
    banned_before, banned_now = _get(before, _BANNED), _get(now, _BANNED)
    if isinstance(banned_before, Mapping):
        kept = banned_now if isinstance(banned_now, Mapping) else {}
        problems += [
            f"Ruff no longer bans {api}."
            for api in sorted(set(banned_before) - set(kept))
        ]
    return problems


def _get(table: Mapping, path: tuple[str, ...]) -> object:
    node: object = table
    for key in path:
        if not isinstance(node, Mapping):
            return None
        node = node.get(key)
    return node


_SEVERITY = {"ignore": 0, "warn": 1, "error": 2}


def ty_weakened(head: Mapping, base: Mapping) -> list[str]:
    """What ``head``'s ty settings stop checking that ``base``'s checked."""
    now, before = head.get("ty", {}), base.get("ty", {})
    problems = []
    rules_now, rules_before = now.get("rules", {}), before.get("rules", {})
    for rule in sorted(set(rules_now) | set(rules_before)):
        level, was = rules_now.get(rule), rules_before.get(rule)
        if level is None:
            if was == "error":
                problems.append(f"ty no longer sets {rule} to error.")
        elif _SEVERITY.get(level, 2) < _SEVERITY.get(was or "error", 2):
            problems.append(f"ty now reports {rule} as {level}.")
    known = {json.dumps(o, sort_keys=True) for o in before.get("overrides", [])}
    problems += [
        "ty has a new override, which relaxes rules for the files it names."
        for o in now.get("overrides", [])
        if json.dumps(o, sort_keys=True) not in known
    ]
    src_now, src_before = now.get("src", {}), before.get("src", {})
    problems += [
        f"ty no longer checks {path}."
        for path in sorted(
            set(src_before.get("include", [])) - set(src_now.get("include", []))
        )
    ]
    problems += [
        f"ty now skips {path}."
        for path in sorted(
            set(src_now.get("exclude", [])) - set(src_before.get("exclude", []))
        )
    ]
    if before.get("terminal", {}).get("error-on-warning") and not now.get(
        "terminal", {}
    ).get("error-on-warning"):
        problems.append("ty warnings no longer fail the run.")
    for key in ("allowed-unresolved-imports", "replace-imports-with-any"):
        added = set(now.get("analysis", {}).get(key, [])) - set(
            before.get("analysis", {}).get(key, [])
        )
        problems += [
            f"ty now lets {pattern} go unchecked ({key})." for pattern in sorted(added)
        ]
    if before.get("baseline") and now.get("baseline") != before.get("baseline"):
        problems.append(f"ty reads its baseline from {now.get('baseline')} now.")
    return problems


def widened(head: Mapping, base: Mapping, renames: Mapping[str, str]) -> list[str]:
    """What ``head``'s Ruff and ty settings let pass that ``base``'s did not.
    A file renamed on the branch keeps the Ruff entry it had under its old
    name."""
    before = allowances(base)
    problems = []
    replaced_by = {new: old for old, new in REPLACED_RULES.items()}
    for where, rule in sorted(allowances(head) - before):
        if (renames.get(where), rule) in before:
            continue
        old = replaced_by.get(rule)
        if old and {(where, old), (renames.get(where), old)} & before:
            continue
        if where == "exclude":
            problems.append(f"Ruff now skips {rule}.")
        else:
            place = "everywhere" if where == "*" else f"in {where}"
            problems.append(f"Ruff now lets {rule} pass {place}.")
    problems += [
        f"Ruff no longer selects {rule}."
        for rule in sorted(_selected(base) - _selected(head))
        if REPLACED_RULES.get(rule) not in _selected(head)
    ]
    problems += unread_changes(head, base)
    # The branch that brings the baseline replaces ty's per-module debt
    # settings with it wholesale; from then on they only tighten.
    if base.get("ty", {}).get("baseline"):
        problems += ty_weakened(head, base)
    return problems


def stale_entries(
    debt: Mapping[str, Iterable[str]],
    violations: Iterable[tuple[str, str]],
    changed: set[str] | None = None,
) -> list[str]:
    """The debt entries that suppress nothing: ``violations`` are the
    ``(path, code)`` pairs Ruff reports with no debt entries at all. With
    ``changed``, only the entries of those files, and of files that no longer
    exist, are checked."""
    found: dict[str, set[str]] = {}
    for path, code in violations:
        found.setdefault(path, set()).add(code)
    return [
        f"{path}: {rule} no longer fires; delete it from the debt list."
        for path, rules in sorted(debt.items())
        if changed is None or path in changed or not (ROOT / path).is_file()
        for rule in rules
        if not any(code.startswith(rule) for code in found.get(path, ()))
    ]


def _ruff(*args: str, source: str | None = None) -> list[dict]:
    """Ruff's findings with the debt entries removed (glob entries kept)."""
    lint = lint_table(tool_table((ROOT / "pyproject.toml").read_text(encoding="utf-8")))
    kept = {
        path: rules
        for path, rules in lint.get("per-file-ignores", {}).items()
        if "*" in path
    }
    table = ", ".join(f"{json.dumps(p)} = {json.dumps(r)}" for p, r in kept.items())
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--output-format",
            "json",
            "--exit-zero",
            "--config",
            f"lint.per-file-ignores = {{{table}}}",
            "--config",
            "lint.extend-per-file-ignores = {}",
            *args,
        ],
        cwd=ROOT,
        input=source,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(result.stdout)


def ruff_source(source: str, path: str) -> list[dict]:
    """Ruff's findings, debt entries removed, on ``source`` read as ``path``."""
    findings = _ruff("--stdin-filename", path, "-", source=source)
    for finding in findings:
        finding["filename"] = path
    return findings


def ruff_without_debt(paths: Iterable[str] = (".",)) -> list[dict]:
    """Ruff's findings on the working tree with the debt entries removed."""
    findings = _ruff(*paths)
    for finding in findings:
        finding["filename"] = Path(finding["filename"]).relative_to(ROOT).as_posix()
    return findings


def baseline_entries(document: Mapping) -> dict[str, Counter[Entry]]:
    return {
        path: Counter(
            (e["rule"], e["startColumn"], e["endColumn"], e["lineCount"])
            for e in entries
        )
        for path, entries in document.get("files", {}).items()
    }


def baseline_difference(
    have: Mapping[str, Counter[Entry]],
    want: Mapping[str, Counter[Entry]],
    renames: Mapping[str, str] | None = None,
) -> dict[str, Counter[Entry]]:
    """The entries ``have`` holds beyond ``want``, per file; ``renames`` maps a
    file's name in ``have`` to its name in ``want``."""
    renames = renames or {}
    extra = {}
    for path, entries in have.items():
        beyond = entries - want.get(renames.get(path, path), Counter())
        if beyond:
            extra[path] = beyond
    return extra


def ty_now() -> dict[str, Counter[Entry]]:
    """ty's findings on the working tree, as a baseline would record them."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / BASELINE
        subprocess.run(
            [
                sys.executable,
                "-m",
                "ty",
                "check",
                "--update-baseline",
                "--baseline",
                str(path),
            ],
            cwd=ROOT,
            capture_output=True,
            check=True,
        )
        return baseline_entries(json.loads(path.read_text(encoding="utf-8")))


def describe(extra: Mapping[str, Counter[Entry]]) -> list[str]:
    lines = []
    for path, entries in sorted(extra.items()):
        rules = Counter(entry[0] for entry in entries.elements())
        lines += [f"{path}: {count} × {rule}" for rule, count in sorted(rules.items())]
    return lines


def renamed_files(base: str) -> dict[str, str]:
    """Each file renamed since ``base``: new name → old name."""
    fields = git("diff", "-M", "-z", "--name-status", base).split("\0")
    renames = {}
    i = 0
    while i < len(fields) - 1:
        status = fields[i]
        if status.startswith(("R", "C")):
            if status.startswith("R"):
                renames[fields[i + 2]] = fields[i + 1]
            i += 3
        else:
            i += 2
    return renames


def untracked_files() -> set[str]:
    """The files a local branch has not added to git yet (none on CI)."""
    return set(git("ls-files", "-z", "--others", "--exclude-standard").split("\0")) - {
        ""
    }


def changed_files(base: str) -> set[str]:
    """The files the branch adds or changes since ``base``, by their names now."""
    return set(git("diff", "-M", "-z", "--name-only", base).split("\0")) - {""}


def _header_path(line: str, side: str) -> str | None:
    """The path a ``---`` / ``+++`` header names (git ends one with a tab
    when the path has a space), or None for ``/dev/null``."""
    target = line[4:].rstrip("\t")
    return target[2:] if target.startswith(f"{side}/") else None


def parse_diff(diff: str) -> list[tuple[str | None, str | None, dict[int, str]]]:
    """Each file a ``git diff -U0`` covers: its name before and after (None
    where it was added or deleted), and the text of each line it adds by
    line number. Headers are read only before a file's
    first hunk, so an added line that starts ``++`` is not one."""
    files: list[tuple[str | None, str | None, dict[int, str]]] = []
    old: str | None = None
    in_header, row = False, 0
    for line in diff.splitlines():
        if line.startswith("diff "):
            in_header, old = True, None
        elif in_header and line.startswith("--- "):
            old = _header_path(line, "a")
        elif in_header and line.startswith("+++ "):
            files.append((old, _header_path(line, "b"), {}))
        elif line.startswith("@@"):
            in_header = False
            match = re.match(r"@@ -\S+ \+(\d+)", line)
            row = int(match[1]) if match else 0
        elif not in_header and line.startswith("+") and files:
            files[-1][2][row] = line[1:]
            row += 1
    return files


def added_text(diff: str) -> dict[str, dict[int, str]]:
    """The text of each line a ``git diff -U0`` adds, by file and line number."""
    return {new: added for _, new, added in parse_diff(diff) if new and added}


def _function_nodes(
    source: str,
) -> list[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]]:
    """Each function in ``source`` with its qualified name, outermost first."""
    found: list[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]] = []

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = f"{prefix}{child.name}"
                found.append((name, child))
                visit(child, f"{name}.")
            elif isinstance(child, ast.ClassDef):
                visit(child, f"{prefix}{child.name}.")
            else:
                visit(child, prefix)

    visit(ast.parse(source), "")
    return found


def function_names(source: str) -> dict[int, str]:
    """Each function's ``def`` line → its qualified name."""
    return {node.lineno: name for name, node in _function_nodes(source)}


def function_bodies(source: str) -> dict[int, str]:
    """Each function's ``def`` line → its parameters and body, without its
    name: the same function moved or renamed has the same one."""
    return {
        node.lineno: ast.dump(node.args) + ast.dump(ast.Module(node.body, []))
        for node in ast.walk(ast.parse(source))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def scopes(source: str) -> Callable[[int], str]:
    """Which function a line falls in: its qualified name, or ``<module>``."""
    spans = [
        (
            min([node.lineno, *(d.lineno for d in node.decorator_list)]),
            node.end_lineno or node.lineno,
            name,
        )
        for name, node in _function_nodes(source)
    ]

    def scope(row: int) -> str:
        inside = [(start, name) for start, end, name in spans if start <= row <= end]
        return max(inside)[1] if inside else "<module>"

    return scope


def functions(source: str | None) -> set[tuple[str, str]]:
    """Each function in ``source`` as ``(qualified name, body)``."""
    if not source:
        return set()
    try:
        names, bodies = function_names(source), function_bodies(source)
    except SyntaxError:
        return set()
    return {(names[row], body) for row, body in bodies.items()}


def renamed_functions(
    before: Mapping[str, set[tuple[str, str]]],
    now: Mapping[str, set[tuple[str, str]]],
) -> dict[tuple[str, str], str]:
    """``(file, name now)`` → the name the base gave a function the diff only
    renames or moves, unchanged: the base had its body under a name, in a
    file, that the head no longer has. A copy leaves the original where it
    was, so it is new; so is a function renamed and edited at once."""
    names_now = {(path, name) for path, found in now.items() for name, _ in found}
    names_before = {(path, name) for path, found in before.items() for name, _ in found}
    gone: dict[str, list[str]] = {}
    for path, found in sorted(before.items()):
        for name, body in sorted(found):
            if (path, name) not in names_now:
                gone.setdefault(body, []).append(name)
    renamed = {}
    for path, found in sorted(now.items()):
        for name, body in sorted(found):
            if (path, name) not in names_before and gone.get(body):
                renamed[(path, name)] = gone[body].pop(0)
    return renamed


#: The missing-return-annotation rules: their message names the function, and
#: a rename between public and private moves one to another, so a function
#: holds at most one of them, keyed without its message.
_RETURN_RULES = ("ANN201", "ANN202", "ANN203", "ANN204", "ANN205", "ANN206")


def finding_key(finding: Mapping, scope: str) -> tuple[str, ...]:
    """What makes two findings the same, wherever their line moved: a
    line-rule finding is its function, code and message; a function-rule
    finding is its function and code, so an old function that grew is the
    same finding; a missing return annotation is its function alone."""
    code = finding["code"]
    if code in _RETURN_RULES:
        return (scope, "return annotation")
    if code.startswith(FUNCTION_RULES):
        return (scope, code)
    return (scope, code, finding["message"])


def new_findings(
    before: Iterable[tuple[str | None, tuple[str, ...]]],
    now: Iterable[tuple[str, tuple[str, ...], str, bool]],
) -> list[str]:
    """The findings ``now`` holds beyond ``before``, as ``where`` strings.

    ``before`` pairs each base finding's key with its file, or with None when
    its function is gone from that file at the head (moved, or its file
    deleted): such a finding may match one anywhere; the rest match only in
    their own file. ``now`` gives each head finding's file, key, where it is
    and whether its line is one the branch adds; of findings that share a
    file and key, the added ones are new first."""
    local: Counter[tuple[str | None, tuple[str, ...]]] = Counter(before)
    pooled: Counter[tuple[str, ...]] = Counter(
        key for path, key in before if path is None
    )
    grouped: dict[tuple[str, tuple[str, ...]], list[tuple[bool, str]]] = {}
    for path, key, where, added in now:
        grouped.setdefault((path, key), []).append((added, where))
    problems = []
    for (path, key), found in sorted(grouped.items()):
        found.sort(key=lambda item: not item[0])
        extra = max(0, len(found) - local[(path, key)])
        taken = min(extra, pooled[key])
        pooled[key] -= taken
        problems += [where for _, where in found[: extra - taken]]
    return sorted(problems, key=_where_order)


def _where_order(where: str) -> tuple[str, int]:
    path, row, _ = where.split(":", 2)
    return path, int(row)


def hidden_by_debt(finding: Mapping, rules: Iterable[str]) -> bool:
    """Whether a debt entry alone lets this new-code rule's finding pass."""
    code = finding["code"]
    return code.startswith((*LINE_RULES, *FUNCTION_RULES)) and any(
        code.startswith(rule) for rule in rules
    )


UPDATE_BASELINE = (
    "uv run --upgrade --python 3.12 --extra lint --extra edf ty check --update-baseline"
)


def check_baseline(committed: Mapping[str, Counter[Entry]]) -> list[str]:
    """The baseline holds exactly what ty reports now."""
    current = ty_now()
    problems = []
    fixed = baseline_difference(committed, current)
    if fixed:
        problems.append(
            "ty-baseline.json lists findings ty no longer reports; regenerate "
            f"it (`{UPDATE_BASELINE}`):"
        )
        problems += [f"  {line}" for line in describe(fixed)]
    unlisted = baseline_difference(current, committed)
    if unlisted:
        problems.append("ty reports findings the baseline does not hold (`ty check`):")
        problems += [f"  {line}" for line in describe(unlisted)]
    return problems


def changes_python(paths: Iterable[str]) -> bool:
    """Whether any of ``paths`` is Python source or a stub: what a branch
    regenerating the baseline for a ty bump or a dependency release never
    needs to change."""
    return any(path.endswith((".py", ".pyi")) for path in paths)


def check_baseline_growth(
    committed: Mapping[str, Counter[Entry]],
    merge_base: str,
    renames: Mapping[str, str],
    *,
    changes_code: bool,
) -> list[str]:
    """The baseline holds nothing its merge base did not, unless the branch
    changes no Python file."""
    text = git_show(merge_base, BASELINE)
    if text is None:
        return []  # the baseline arrives with this branch
    grown = baseline_difference(committed, baseline_entries(json.loads(text)), renames)
    if not grown or not changes_code:
        return []
    return [
        "ty-baseline.json gained findings; fix them instead (or, where ty is "
        "wrong, a `# ty: ignore[rule]` with the reason beside it). A ty bump "
        "or a dependency release that changes what ty reports regenerates the "
        "baseline in a branch of its own:",
        *(f"  {line}" for line in describe(grown)),
    ]


def python_diff(merge_base: str) -> str:
    return git(
        "-c",
        "core.quotepath=off",
        "diff",
        "-U0",
        "--no-color",
        "-M",
        merge_base,
        "--",
        "*.py",
    )


def base_findings(
    source_before: Mapping[str, tuple[str, str]],
    names_now: set[tuple[str, str]],
    debt: Mapping[str, Iterable[str]],
    base_debt: Mapping[str, Iterable[str]],
) -> list[tuple[str | None, tuple[str, ...]]]:
    """The findings the debt hid at the base, each keyed and paired with its
    file at the head, or with None when its function is no longer there.
    ``source_before`` maps each file's head name to its base name and text;
    ``names_now`` holds each ``(file, function)`` the head has, and
    ``(file, "<module>")`` for each of its files."""
    before: list[tuple[str | None, tuple[str, ...]]] = []
    for path, (old, text) in source_before.items():
        rules = base_debt.get(old) or debt.get(path, ())
        if not rules:
            continue
        rules = [*rules, *(REPLACED_RULES[r] for r in rules if r in REPLACED_RULES)]
        scope = scopes(text)
        for finding in ruff_source(text, old):
            if not hidden_by_debt(finding, rules):
                continue
            name = scope(finding["location"]["row"])
            stays = (path, name) in names_now
            before.append((path if stays else None, finding_key(finding, name)))
    return before


def check_new_code(
    debt: Mapping[str, Iterable[str]],
    merge_base: str,
    diff: str,
    base_debt: Mapping[str, Iterable[str]] | None = None,
) -> list[str]:
    """New work inside debt-listed files meets the limits the list lets old
    code off: a finding the debt hides is new where the debt files the diff
    covers hold more of it than they did at ``merge_base``, read under that
    base's debt list (``base_debt``, by default ``debt``). Findings are
    matched by function, so code that only moves, between files too, or a
    function only renamed, is not new; a copy is. A base finding matches in
    another file only when its function left its own."""
    files = parse_diff(diff)
    # Lines a branch only removes can break a rule too (an argument left
    # unused), so every debt file the diff covers is read.
    if not any(new in debt for _, new, _ in files):
        return []
    base_debt = debt if base_debt is None else base_debt
    source_now: dict[str, str] = {}
    source_before: dict[str, tuple[str, str]] = {}  # path → (old name, text)
    for old, new, _ in files:
        if new and (ROOT / new).is_file():
            source_now[new] = (ROOT / new).read_text(encoding="utf-8")
        if old and (text := git_show(merge_base, old)) is not None:
            source_before[new or old] = (old, text)
    functions_now = {path: functions(text) for path, text in source_now.items()}
    renamed = renamed_functions(
        {path: functions(text) for path, (_, text) in source_before.items()},
        functions_now,
    )
    names_now = {
        (path, name) for path, found in functions_now.items() for name, _ in found
    } | {(path, "<module>") for path in source_now}
    before = base_findings(source_before, names_now, debt, base_debt)
    # Every debt file the diff covers, shrunk ones too: a finding a file
    # still holds must not stay unmatched and excuse a new one elsewhere.
    heads = sorted(path for path in source_now if path in debt)
    scope_of = {path: scopes(source_now[path]) for path in heads}
    added = {new: set(rows) for _, new, rows in files if new}
    now = []
    for finding in ruff_without_debt(heads):
        path, row = finding["filename"], finding["location"]["row"]
        if not hidden_by_debt(finding, debt.get(path, ())):
            continue  # not hidden by debt: plain `ruff check` reports it
        name = scope_of[path](row)
        name = renamed.get((path, name), name)
        where = f"{path}:{row}: {finding['code']} {finding['message']}"
        key = finding_key(finding, name)
        now.append((path, key, where, row in added.get(path, ())))
    new = new_findings(before, now)
    if not new:
        return []
    return [
        "New code in files on the debt list breaks the limits the list "
        "exempts only old code from:",
        *(f"  {line}" for line in new),
    ]


# As Ruff and ty read them: any case, and flake8's file-wide spelling too.
_NOQA = re.compile(
    r"#\s*noqa(?::\s*([A-Z]+[0-9]+(?:[\s,]+[A-Z]+[0-9]+)*))?(.*)$", re.IGNORECASE
)
_TYPE_IGNORE = re.compile(
    r"#\s*(ty|type)\s*:\s*ignore(\[[^\]]*\])?(.*)$", re.IGNORECASE
)
_FILE_NOQA = re.compile(r"^\s*#\s*(ruff|flake8)\s*:\s*noqa", re.IGNORECASE)


def comments(source: str) -> dict[int, str]:
    """Each line's comment, as Python reads it: text that only looks like a
    comment inside a string is not one."""
    found = {}
    try:
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type == tokenize.COMMENT:
                found[token.start[0]] = token.string
    except (tokenize.TokenError, SyntaxError):
        pass
    return found


def suppressions(comments_added: Mapping[str, Mapping[int, str]]) -> list[str]:
    """Added comments that switch a check off without the reason beside
    them: any file-wide ``# ruff: noqa`` (or flake8's), a bare ``# noqa``, a
    ``# noqa`` for a debt rule, and a ``# ty: ignore`` or ``# type: ignore``."""
    problems = []
    debt_rules = (*LINE_RULES, *FUNCTION_RULES)
    for path, lines in sorted(comments_added.items()):
        for row, comment in sorted(lines.items()):
            where = f"{path}:{row}"
            if _FILE_NOQA.match(comment):
                problems.append(f"{where}: a file-wide `# noqa`.")
            elif noqa := _NOQA.search(comment):
                codes = re.split(r"[\s,]+", (noqa[1] or "").strip()) if noqa[1] else []
                if not codes:
                    problems.append(f"{where}: a `# noqa` that names no rule.")
                elif any(c.upper().startswith(debt_rules) for c in codes) and not noqa[
                    2
                ].strip(" -—:"):
                    problems.append(f"{where}: `# noqa: {noqa[1]}` without its reason.")
            if (ignore := _TYPE_IGNORE.search(comment)) and not ignore[3].strip(" -—:"):
                problems.append(f"{where}: `# {ignore[1]}: ignore` without its reason.")
    return problems


def check_suppressions(diff: str) -> list[str]:
    added = {}
    for path, rows in added_text(diff).items():
        if (ROOT / path).is_file():
            found = comments((ROOT / path).read_text(encoding="utf-8"))
            added[path] = {row: found[row] for row in rows if row in found}
    problems = suppressions(added)
    if not problems:
        return []
    return [
        "An added comment switches a check off; name the rule and say why "
        "beside it (`# noqa: ANN001 — reason`):",
        *(f"  {line}" for line in problems),
    ]


# Settings files Ruff or ty would read before `pyproject.toml`, which this
# script does not look at, and the ignore files both honour.
OTHER_CONFIGS = ("ruff.toml", ".ruff.toml", "ty.toml", ".ignore", ".rgignore")


def other_configs() -> list[str]:
    tracked = git("ls-files", *(f"**/{name}" for name in OTHER_CONFIGS), *OTHER_CONFIGS)
    problems = [
        f"{path}: Ruff and ty are configured in pyproject.toml only."
        for path in sorted(set(tracked.split()))
    ]
    for path in sorted(set(git("ls-files", "**/pyproject.toml").split())):
        if path == "pyproject.toml":
            continue
        tool = tool_table((ROOT / path).read_text(encoding="utf-8"))
        if {"ruff", "ty"} & tool.keys():
            problems.append(
                f"{path}: Ruff and ty are configured in the root pyproject.toml only."
            )
    # Ruff and ty skip what .gitignore names, tracked or not.
    hidden = git("ls-files", "-ci", "--exclude-standard", "--", "*.py")
    problems += [
        f"{path}: an ignore rule hides this tracked file from Ruff and ty."
        for path in sorted(set(hidden.split()))
    ]
    return problems


def check(base: str | None) -> list[str]:
    tool = tool_table((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    debt = debt_entries(lint_table(tool))
    violations = [(f["filename"], f["code"]) for f in ruff_without_debt()]
    committed = baseline_entries(
        json.loads((ROOT / BASELINE).read_text(encoding="utf-8"))
    )
    problems = other_configs()
    problems += check_baseline(committed)
    if base is None:
        return problems + stale_entries(debt, violations)
    merge_base = git("merge-base", "HEAD", base).strip()
    renames = renamed_files(merge_base)
    changed = changed_files(merge_base) | untracked_files()
    problems += stale_entries(debt, violations, changed | set(renames.values()))
    base_tool = tool_table(git("show", f"{merge_base}:pyproject.toml"))
    problems += widened(tool, base_tool, renames)
    problems += check_baseline_growth(
        committed,
        merge_base,
        renames,
        changes_code=changes_python(changed | set(renames.values())),
    )
    diff = python_diff(merge_base)
    problems += check_new_code(
        debt, merge_base, diff, debt_entries(lint_table(base_tool))
    )
    problems += check_suppressions(diff)
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("check", help="Check the lint and type debt.")
    run.add_argument(
        "--base",
        help="also compare with the merge base of this ref (e.g. origin/main)",
    )
    args = parser.parse_args(argv)
    try:
        problems = check(args.base)
    except GitError as error:
        print(error)
        print(
            "The check reads the branch's history: run it in a full clone "
            "(`git fetch --unshallow origin`, or checkout with fetch-depth: 0) "
            "where the base ref exists."
        )
        return 2
    for problem in problems:
        print(problem)
    if problems:
        return 1
    print("Lint and type debt: nothing added, nothing stale.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
