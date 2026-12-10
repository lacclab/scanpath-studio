"""`scripts/deploy_canary.py` matches a demo's commit marker to its branch.

The browser part runs only in the Deploy canary workflow; these tests pin how
it reads the marker and the branch, and that the app writes the marker the
check reads.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "deploy_canary.py"
_SPEC = importlib.util.spec_from_file_location("deploy_canary", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
deploy_canary = importlib.util.module_from_spec(_SPEC)
sys.modules["deploy_canary"] = deploy_canary
_SPEC.loader.exec_module(deploy_canary)

FULL = "b56c3f944d2a1e0f9c8b7a6d5e4f3a2b1c0d9e8f"


@pytest.mark.parametrize(
    ("marker", "same"),
    [
        ("b56c3f944", True),
        ("b56c3f9", True),
        ("b56c3f", False),
        ("", False),
        ("c56c3f944", False),
    ],
)
def test_an_abbreviated_marker_names_the_full_commit(marker, same):
    assert deploy_canary.same_commit(marker, FULL) is same


def test_the_branch_head_is_read_with_ls_remote(monkeypatch):
    calls = []

    def fake_run(cmd, **_kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout=f"{FULL}\trefs/heads/dev\n")

    monkeypatch.setattr(deploy_canary.subprocess, "run", fake_run)
    assert deploy_canary.branch_head("https://example.test/repo", "dev") == FULL
    assert calls == [
        ["git", "ls-remote", "https://example.test/repo", "refs/heads/dev"]
    ]


def test_a_missing_branch_stops_the_check(monkeypatch):
    monkeypatch.setattr(
        deploy_canary.subprocess,
        "run",
        lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 0, stdout=""),
    )
    with pytest.raises(SystemExit):
        deploy_canary.branch_head("https://example.test/repo", "gone")


def test_the_app_marker_carries_only_the_hash():
    from scanpath_studio.app import build_marker_css

    css = build_marker_css("b56c3f944")
    assert css == '<style>:root { --sps-commit: "b56c3f944"; }</style>'
    # Nothing but hex reaches the page, whatever the build reports.
    assert (
        build_marker_css('z"; } q { r') == '<style>:root { --sps-commit: ""; }</style>'
    )
    assert deploy_canary.same_commit("", FULL) is False
