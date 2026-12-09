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
    Also compares with the merge base of ``REF``: no Ruff allowance or global
    ignore added, no selected rule dropped, no finding added to the baseline,
    and — inside the files still on the Ruff debt list — the lines this branch
    adds meet the per-line rules (annotations, boolean flags, unused
    arguments), and a function it adds meets the size and complexity caps.

Run it with the pinned tools: ``uv run --extra lint python scripts/lint_debt.py
check --base origin/main``.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
import tempfile
import tomllib
from collections import Counter
from collections.abc import Iterable, Mapping
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASELINE = "ty-baseline.json"

# Rules a single line breaks: a line the branch adds must meet them.
LINE_RULES = ("ANN", "FBT", "ARG")
# Rules a whole function breaks, reported on its `def` line: a function the
# branch adds must meet them. Growing an old function does not oblige the
# author to split it.
FUNCTION_RULES = ("C901", "PLR0911", "PLR0912", "PLR0913", "PLR0915")

# One ty baseline entry, without its file: the rule and where on its line it
# falls. ty matches entries without line numbers, so code moving up or down a
# file keeps its entry.
Entry = tuple[str, int, int, int]


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout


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


def _selected(tool: Mapping) -> set[str]:
    lint = lint_table(tool)
    return set(lint.get("select", [])) | set(lint.get("extend-select", []))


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
    for where, rule in sorted(allowances(head) - before):
        if (renames.get(where), rule) in before:
            continue
        if where == "exclude":
            problems.append(f"Ruff now skips {rule}.")
        else:
            place = "everywhere" if where == "*" else f"in {where}"
            problems.append(f"Ruff now lets {rule} pass {place}.")
    problems += [
        f"Ruff no longer selects {rule}."
        for rule in sorted(_selected(base) - _selected(head))
    ]
    # The branch that brings the baseline replaces ty's per-module debt
    # settings with it wholesale; from then on they only tighten.
    if base.get("ty", {}).get("baseline"):
        problems += ty_weakened(head, base)
    return problems


def stale_entries(
    debt: Mapping[str, Iterable[str]], violations: Iterable[tuple[str, str]]
) -> list[str]:
    """The debt entries that suppress nothing: ``violations`` are the
    ``(path, code)`` pairs Ruff reports with no debt entries at all."""
    found: dict[str, set[str]] = {}
    for path, code in violations:
        found.setdefault(path, set()).add(code)
    return [
        f"{path}: {rule} no longer fires; delete it from the debt list."
        for path, rules in sorted(debt.items())
        for rule in rules
        if not any(code.startswith(rule) for code in found.get(path, ()))
    ]


def ruff_without_debt(paths: Iterable[str] = (".",)) -> list[dict]:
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
            *paths,
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    findings = json.loads(result.stdout)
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


def added_lines(diff: str) -> dict[str, set[int]]:
    """The line numbers each file gains in a ``git diff -U0`` of Python files."""
    lines: dict[str, set[int]] = {}
    path = None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            target = line[4:]
            path = target[2:] if target.startswith("b/") else None
        elif line.startswith("@@") and path is not None:
            match = re.match(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@", line)
            if match:
                start, count = int(match[1]), int(match[2] or 1)
                lines.setdefault(path, set()).update(range(start, start + count))
    return lines


def renamed_files(base: str) -> dict[str, str]:
    """Each file renamed since ``base``: new name → old name."""
    renames = {}
    for row in git("diff", "-M", "--name-status", base).splitlines():
        fields = row.split("\t")
        if fields[0].startswith("R") and len(fields) == 3:
            renames[fields[2]] = fields[1]
    return renames


def function_names(source: str) -> dict[int, str]:
    """Each function's ``def`` line → its qualified name."""
    names: dict[int, str] = {}

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = f"{prefix}{child.name}"
                names[child.lineno] = name
                visit(child, f"{name}.")
            elif isinstance(child, ast.ClassDef):
                visit(child, f"{prefix}{child.name}.")
            else:
                visit(child, prefix)

    visit(ast.parse(source), "")
    return names


def new_debt(
    findings: Iterable[Mapping],
    debt: Mapping[str, Iterable[str]],
    added: Mapping[str, set[int]],
    functions_now: Mapping[str, Mapping[int, str]],
    functions_before: Mapping[str, set[str]],
) -> list[str]:
    """Findings on new work in a debt-listed file that only its debt entry
    hides: a line-rule finding on an added line, or a function-rule finding on
    a function the base did not have."""
    problems = []
    for finding in findings:
        path, code = finding["filename"], finding["code"]
        if not any(code.startswith(rule) for rule in debt.get(path, ())):
            continue  # not hidden by debt: plain `ruff check` reports it
        row = finding["location"]["row"]
        where = f"{path}:{row}: {code} {finding['message']}"
        if code.startswith(LINE_RULES) and row in added.get(path, ()):
            problems.append(where)
        elif code.startswith(FUNCTION_RULES):
            name = functions_now.get(path, {}).get(row)
            if name is not None and name not in functions_before.get(path, set()):
                problems.append(where)
    return problems


def check_baseline(committed: Mapping[str, Counter[Entry]]) -> list[str]:
    """The baseline holds exactly what ty reports now."""
    current = ty_now()
    problems = []
    fixed = baseline_difference(committed, current)
    if fixed:
        problems.append(
            "ty-baseline.json lists findings ty no longer reports; run "
            "`uv run --extra lint ty check --update-baseline`:"
        )
        problems += [f"  {line}" for line in describe(fixed)]
    unlisted = baseline_difference(current, committed)
    if unlisted:
        problems.append("ty reports findings the baseline does not hold (`ty check`):")
        problems += [f"  {line}" for line in describe(unlisted)]
    return problems


def check_baseline_growth(
    committed: Mapping[str, Counter[Entry]], merge_base: str, renames: Mapping[str, str]
) -> list[str]:
    """The baseline holds nothing its merge base did not."""
    try:
        before = json.loads(git("show", f"{merge_base}:{BASELINE}"))
    except subprocess.CalledProcessError:
        return []  # the baseline arrives with this branch
    grown = baseline_difference(committed, baseline_entries(before), renames)
    if not grown:
        return []
    return [
        "ty-baseline.json gained findings; fix them instead (or, where ty is "
        "wrong, a `# ty: ignore[rule]` with the reason beside it):",
        *(f"  {line}" for line in describe(grown)),
    ]


def check_new_code(
    debt: Mapping[str, Iterable[str]], merge_base: str, renames: Mapping[str, str]
) -> list[str]:
    """New work inside debt-listed files meets the limits."""
    diff = git(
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
    added = added_lines(diff)
    touched = sorted(p for p in added if p in debt and (ROOT / p).is_file())
    if not touched:
        return []
    functions_now = {
        path: function_names((ROOT / path).read_text(encoding="utf-8"))
        for path in touched
    }
    functions_before = {}
    for path in touched:
        try:
            source = git("show", f"{merge_base}:{renames.get(path, path)}")
        except subprocess.CalledProcessError:
            source = ""
        functions_before[path] = set(function_names(source).values())
    new = new_debt(
        ruff_without_debt(touched), debt, added, functions_now, functions_before
    )
    if not new:
        return []
    return [
        "New code in files on the debt list breaks the limits the list "
        "exempts only old code from:",
        *(f"  {line}" for line in new),
    ]


# Settings files Ruff or ty would read before `pyproject.toml`, which this
# script does not look at.
OTHER_CONFIGS = ("ruff.toml", ".ruff.toml", "ty.toml")


def other_configs() -> list[str]:
    tracked = git("ls-files", *(f"**/{name}" for name in OTHER_CONFIGS), *OTHER_CONFIGS)
    return [
        f"{path}: Ruff and ty are configured in pyproject.toml only."
        for path in sorted(set(tracked.split()))
    ]


def check(base: str | None) -> list[str]:
    tool = tool_table((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    debt = debt_entries(lint_table(tool))
    findings = ruff_without_debt()
    problems = other_configs()
    problems += stale_entries(debt, ((f["filename"], f["code"]) for f in findings))
    committed = baseline_entries(
        json.loads((ROOT / BASELINE).read_text(encoding="utf-8"))
    )
    problems += check_baseline(committed)
    if base is None:
        return problems
    merge_base = git("merge-base", "HEAD", base).strip()
    renames = renamed_files(merge_base)
    base_tool = tool_table(git("show", f"{merge_base}:pyproject.toml"))
    problems += widened(tool, base_tool, renames)
    problems += check_baseline_growth(committed, merge_base, renames)
    problems += check_new_code(debt, merge_base, renames)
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
    problems = check(args.base)
    for problem in problems:
        print(problem)
    if problems:
        return 1
    print("Lint and type debt: nothing added, nothing stale.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
