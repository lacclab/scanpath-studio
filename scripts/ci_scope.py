#!/usr/bin/env python3
"""Decide how much of the test suite a pull request needs.

A pull request that changes only Markdown outside the package and
``.github/`` (the docs pages, README, AGENTS.md, REVIEW.md, ``.claude/`` notes,
changelog fragments) cannot change what the code does. CI then runs the tests
that read Markdown, rather than the whole suite: the Lint and Docs build jobs
still run in full, and main runs the whole suite again after the merge. Any
other change runs everything.

Run in a pull request's merge commit (``actions/checkout`` with
``fetch-depth: 2``), whose first parent is the base branch, it prints
``docs_only=true|false`` and ``tests=<files>`` lines for ``$GITHUB_OUTPUT``.
Anywhere else (no second parent) it says ``docs_only=false``.
"""

from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

#: A test that names a Markdown file, the docs folder or the changelog
#: fragments reads one of them, so a docs-only change runs it.
READS_MARKDOWN = re.compile(r'\.md\b|"docs"|changelog\.d')

#: Markdown the app itself depends on: the package ships its own, and the
#: in-app "Report a bug" link opens an issue template by name.
NOT_DOCS = ("scanpath_studio/", ".github/")


def docs_only(paths: Iterable[str]) -> bool:
    """Whether ``paths`` are all Markdown outside `NOT_DOCS` (and not none)."""
    paths = list(paths)
    return bool(paths) and all(
        path.endswith(".md") and not path.startswith(NOT_DOCS) for path in paths
    )


def markdown_tests(root: Path = ROOT) -> list[str]:
    """The test files that read Markdown, relative to ``root``, sorted."""
    return sorted(
        path.relative_to(root).as_posix()
        for path in (root / "tests").glob("test_*.py")
        if READS_MARKDOWN.search(path.read_text(encoding="utf-8"))
    )


def _git(*args: str, root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args], cwd=root, check=False, capture_output=True, text=True
    )


def changed_paths(root: Path = ROOT) -> list[str]:
    """The files the checked-out merge commit changes against its base, both
    sides of a rename; empty when ``HEAD`` is not a merge commit."""
    if _git("rev-parse", "-q", "--verify", "HEAD^2", root=root).returncode:
        return []
    diff = _git("diff", "--name-only", "--no-renames", "HEAD^1", "HEAD", root=root)
    diff.check_returncode()
    return [line for line in diff.stdout.splitlines() if line]


def main() -> int:
    if docs_only(changed_paths()):
        print("docs_only=true")
        print(f"tests={' '.join(markdown_tests())}")
    else:
        print("docs_only=false")
        print("tests=")
    return 0


if __name__ == "__main__":
    sys.exit(main())
