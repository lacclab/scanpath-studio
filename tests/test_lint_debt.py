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
    entries = lint_debt.baseline_entries(document)
    assert entries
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


def test_added_lines_follow_the_new_file():
    assert lint_debt.added_lines(_DIFF) == {"pkg/a.py": {4, 5, 12}}


def test_function_names_are_qualified():
    source = "def f():\n    def inner():\n        pass\n\nclass C:\n    def m(self):\n        pass\n"
    assert lint_debt.function_names(source) == {1: "f", 2: "f.inner", 6: "C.m"}


def _finding(code: str, row: int, path: str = "a.py") -> dict:
    return {"filename": path, "code": code, "message": "m", "location": {"row": row}}


def test_new_code_in_a_debt_file_meets_the_limits():
    debt = {"a.py": ["ANN", "C901"]}
    findings = [
        _finding("ANN001", 4),  # on an added line
        _finding("ANN001", 9),  # on an old line
        _finding("C901", 20),  # a new function
        _finding("C901", 30),  # an old function that grew
        _finding("E501", 4),  # not hidden by debt: plain ruff reports it
    ]
    problems = lint_debt.new_debt(
        findings,
        debt,
        {"a.py": {4, 21, 31}},
        {"a.py": {20: "fresh", 30: "old"}},
        {"a.py": {"old"}},
    )
    assert problems == ["a.py:4: ANN001 m", "a.py:20: C901 m"]


def test_a_stale_entry_fails_only_in_a_file_the_branch_changes():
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
    ]


def test_added_text_is_each_new_lines_text():
    assert lint_debt.added_text(_DIFF) == {
        "pkg/a.py": {4: "    x = 1", 5: "    y = 2", 12: "    new"}
    }


def test_a_function_renamed_or_moved_keeps_its_body():
    before = "def refusal(a):\n    return a\n"
    after = "\n\nclass C:\n    pass\n\ndef refusal_for(a):\n    return a\n"
    assert set(lint_debt.function_bodies(before).values()) == set(
        lint_debt.function_bodies(after).values()
    )
    changed = "def refusal(a):\n    return a + 1\n"
    assert lint_debt.function_bodies(changed) != lint_debt.function_bodies(before)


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


_MOVE = """\
diff --git a/pkg/a.py b/pkg/a.py
--- a/pkg/a.py
+++ b/pkg/a.py
@@ -3,3 +2,0 @@
-def f(
-    df,
-    fig,
diff --git a/pkg/b.py b/pkg/b.py
--- a/pkg/b.py
+++ b/pkg/b.py
@@ -1,0 +1,5 @@
+def f(
+    df,
+    fig,
+    df,
+    extra,
"""


def test_a_line_is_moved_only_where_the_diff_removes_it_once():
    """A removed line answers for one added line: the second ``df,`` and a
    line nothing removed are new."""
    assert lint_debt.removed_lines(_MOVE) == {"def f(": 1, "df,": 1, "fig,": 1}
    text = lint_debt.added_text(_MOVE)
    assert lint_debt.moved(text, lint_debt.removed_lines(_MOVE)) == {
        "pkg/b.py": {1, 2, 3}
    }
    assert lint_debt.diff_files(_MOVE) == [
        ("pkg/a.py", "pkg/a.py"),
        ("pkg/b.py", "pkg/b.py"),
    ]


def test_growth_needs_a_branch_that_changes_no_checked_python():
    include = ["scanpath_studio", "desktop/desktop_update.py"]
    assert lint_debt.checks_python({"scanpath_studio/x.py"}, include)
    assert lint_debt.checks_python({"desktop/desktop_update.py"}, include)
    assert not lint_debt.checks_python(
        {"ty-baseline.json", "pyproject.toml", "tests/test_x.py"}, include
    )
    assert lint_debt.checks_python({"x.py"}, ["."])
