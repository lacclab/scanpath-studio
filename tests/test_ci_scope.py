"""`scripts/ci_scope.py`: which pull requests may skip most of the suite."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "ci_scope", ROOT / "scripts" / "ci_scope.py"
)
assert _spec and _spec.loader
ci_scope = importlib.util.module_from_spec(_spec)
sys.modules["ci_scope"] = ci_scope
_spec.loader.exec_module(ci_scope)


@pytest.mark.parametrize(
    "paths",
    [
        ["REVIEW.md"],
        ["AGENTS.md", "docs/guides/loading-data/index.md"],
        ["changelog.d/900.fixed.md", ".claude/rules/data.md"],
        ["docs/index.md", ".claude/skills/verify/feature-map.md"],
    ],
)
def test_markdown_outside_the_package_is_docs_only(paths):
    assert ci_scope.docs_only(paths)


@pytest.mark.parametrize(
    "paths",
    [
        [],
        ["scanpath_studio/ui/app.py"],
        ["REVIEW.md", "tests/test_app.py"],
        # Shipped with the package, so the app reads it.
        ["scanpath_studio/sample_data/coauthor/README.md"],
        # The in-app "Report a bug" link opens an issue template by name.
        [".github/ISSUE_TEMPLATE/bug_report.md"],
        ["mkdocs.yml"],
        [".github/workflows/ci.yml"],
    ],
)
def test_anything_else_runs_the_whole_suite(paths):
    assert not ci_scope.docs_only(paths)


def test_the_tests_that_read_markdown_are_run():
    tests = ci_scope.markdown_tests()
    # Each of these reads a Markdown file a docs-only change can edit.
    assert {
        "tests/test_agents_map.py",
        "tests/test_cache_conventions.py",
        "tests/test_changelog_fragments.py",
        "tests/test_repo_hygiene.py",
        "tests/test_ci_scope.py",
    } <= set(tests)
    assert all((ROOT / path).is_file() for path in tests)


@pytest.mark.parametrize(
    "source",
    [
        'ROOT / "docs" / "index.md"',
        'ROOT / "docs" / page',
        'sorted((ROOT / "changelog.d").glob("*"))',
    ],
)
def test_a_test_that_reads_docs_by_any_of_its_names_is_run(tmp_path, source):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_reads.py").write_text(f"PAGE = {source}\n")
    (tmp_path / "tests" / "test_other.py").write_text("X = 1\n")
    assert ci_scope.markdown_tests(tmp_path) == ["tests/test_reads.py"]


def test_a_test_that_reads_no_markdown_is_left_out():
    assert "tests/test_measures.py" not in ci_scope.markdown_tests()


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@t",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "core.hooksPath=/dev/null",
            *args,
        ],
        cwd=root,
        check=True,
        capture_output=True,
    )


def _merged(tmp_path: Path, change: Callable[[Path], object]) -> Path:
    """A repository whose HEAD merges a branch that made ``change`` into its
    base, the way GitHub checks out a pull request."""
    _git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "pkg.py").write_text("x = 1\n" * 20)
    (tmp_path / "README.md").write_text("# Read me\n")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "base")
    _git(tmp_path, "checkout", "-qb", "change")
    change(tmp_path)
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "change")
    _git(tmp_path, "checkout", "-q", "main")
    (tmp_path / "other.txt").write_text("main moved on\n")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "main")
    _git(tmp_path, "merge", "-q", "--no-ff", "-m", "merge", "change")
    return tmp_path


def test_the_merge_commit_reports_the_pull_requests_files(tmp_path):
    root = _merged(tmp_path, lambda r: (r / "README.md").write_text("# New\n"))
    assert ci_scope.changed_paths(root) == ["README.md"]


def test_a_rename_into_markdown_reports_the_file_it_removed(tmp_path):
    root = _merged(tmp_path, lambda r: (r / "pkg.py").rename(r / "notes.md"))
    paths = ci_scope.changed_paths(root)
    assert set(paths) == {"pkg.py", "notes.md"}
    assert not ci_scope.docs_only(paths)


def test_a_commit_that_is_not_a_merge_runs_everything(tmp_path):
    _git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "README.md").write_text("# Read me\n")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "base")
    (tmp_path / "README.md").write_text("# New\n")
    _git(tmp_path, "commit", "-qam", "docs")
    assert ci_scope.changed_paths(tmp_path) == []


def test_markdown_test_imports_are_transitive(tmp_path):
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "reader.py").write_text('PAGE = "guide.md"')
    (tests / "helper.py").write_text("from .reader import PAGE")
    (tests / "test_guide.py").write_text("from tests import helper")
    assert ci_scope.markdown_tests(tmp_path) == ["tests/test_guide.py"]
