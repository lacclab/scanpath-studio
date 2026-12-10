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


class _Page:
    def __init__(self):
        self.shots: list[str] = []

    def screenshot(self, path, **_kwargs):
        self.shots.append(path)


def _run_check(monkeypatch, tmp_path, *, markers, heads, drawn=5, timeout=1000.0):
    """Drive `_check` with the browser and the clock faked out."""
    import argparse

    markers, heads = iter(markers), iter(heads)
    clock = [0.0]
    woken = []
    monkeypatch.setattr(deploy_canary, "wake", lambda *_a: woken.append(1))
    monkeypatch.setattr(deploy_canary, "read_marker", lambda *_a: next(markers))
    monkeypatch.setattr(deploy_canary, "branch_head", lambda *_a: next(heads))
    monkeypatch.setattr(deploy_canary, "fixations_drawn", lambda _p: drawn)
    monkeypatch.setattr(deploy_canary.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(
        deploy_canary.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s)
    )
    args = argparse.Namespace(
        url="https://demo.test",
        branch="dev",
        repo="r",
        timeout=timeout,
        poll=60.0,
        screenshot=tmp_path / "shot.png",
    )
    page = _Page()
    code = deploy_canary._check(page, args, FULL, "https://demo.test/~/+/", timeout)
    _run_check.woken = len(woken)
    return code, page.shots


def test_the_check_passes_once_the_app_runs_the_commit_and_draws(monkeypatch, tmp_path):
    code, shots = _run_check(
        monkeypatch, tmp_path, markers=["", "aaaaaaa", FULL[:9]], heads=[FULL, FULL]
    )
    assert (code, shots) == (0, [])


def test_a_branch_that_moves_on_is_superseded_not_failed(monkeypatch, tmp_path):
    code, shots = _run_check(
        monkeypatch, tmp_path, markers=["aaaaaaa"], heads=["f" * 40]
    )
    assert (code, shots) == (0, [])


def test_running_out_of_time_fails_with_a_screenshot(monkeypatch, tmp_path):
    code, shots = _run_check(
        monkeypatch,
        tmp_path,
        markers=["aaaaaaa"] * 10,
        heads=[FULL] * 10,
        timeout=150.0,
    )
    assert code == 1
    assert shots == [str(tmp_path / "shot.png")]


def test_an_app_that_draws_nothing_fails_with_a_screenshot(monkeypatch, tmp_path):
    code, shots = _run_check(
        monkeypatch, tmp_path, markers=[FULL[:9]], heads=[], drawn=0
    )
    assert code == 1
    assert len(shots) == 1


def test_a_failed_ls_remote_mid_wait_keeps_waiting(monkeypatch, tmp_path):
    def flaky(*_a):
        raise subprocess.CalledProcessError(128, "git")

    monkeypatch.setattr(deploy_canary, "branch_head", flaky)
    assert deploy_canary._current_head("r", "dev", FULL) == FULL


def test_an_awake_app_is_woken_only_once(monkeypatch, tmp_path):
    _run_check(monkeypatch, tmp_path, markers=["aaaaaaa", FULL[:9]], heads=[FULL])
    assert _run_check.woken == 1
    _run_check(monkeypatch, tmp_path, markers=["", FULL[:9]], heads=[FULL])
    assert _run_check.woken == 2
