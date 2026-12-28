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
    from scanpath_studio.ui.app import build_marker_css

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


@pytest.mark.parametrize(
    ("source", "marked"),
    [
        ('return f"<style>:root {{ --sps-commit: ...', True),
        ("def main():\n    st.title('Scanpath Studio')\n", False),
    ],
)
def test_a_build_names_its_commit_when_its_source_writes_the_marker(
    monkeypatch, source, marked
):
    calls = []

    def fake_run(cmd, **_kwargs):
        calls.append(cmd[:2])
        return subprocess.CompletedProcess(cmd, 0, stdout=source.encode())

    monkeypatch.setattr(deploy_canary.subprocess, "run", fake_run)
    assert deploy_canary.names_its_commit("r", FULL) is marked
    assert calls == [["git", "fetch"], ["git", "show"]]


def test_a_build_whose_source_cannot_be_read_is_held_to_the_marker(monkeypatch):
    def failing(cmd, **_kwargs):
        raise subprocess.CalledProcessError(128, cmd)

    monkeypatch.setattr(deploy_canary.subprocess, "run", failing)
    assert deploy_canary.names_its_commit("r", FULL) is True


def test_the_repo_s_own_app_writes_the_marker_the_check_looks_for():
    """`names_its_commit` reads `_MARKER_SOURCE` for the marker: moving the
    marker out of that file would quietly turn every check draw-only."""
    source = (_SCRIPT.parent.parent / deploy_canary._MARKER_SOURCE).read_bytes()
    assert b"--sps-commit" in source


@pytest.mark.parametrize(
    ("drawn", "code", "wakes"),
    [
        ([3], 0, 1),  # Draws at once.
        ([0, 0, 4], 0, 3),  # Still booting twice, then draws.
        ([0] * 10, 1, 3),  # Draws nothing before the time runs out.
    ],
)
def test_a_build_without_the_marker_is_polled_until_it_draws(
    monkeypatch, tmp_path, drawn, code, wakes
):
    import argparse

    clock = [0.0]
    woken = []
    counts = iter(drawn)
    monkeypatch.setattr(deploy_canary, "wake", lambda *a: woken.append(a[2]))
    monkeypatch.setattr(deploy_canary, "read_marker", lambda *_a: "")
    monkeypatch.setattr(deploy_canary, "fixations_drawn", lambda _p: next(counts))
    monkeypatch.setattr(deploy_canary.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(
        deploy_canary.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s)
    )
    args = argparse.Namespace(
        url="https://demo.test", poll=60.0, screenshot=tmp_path / "s.png"
    )
    page = _Page()
    assert deploy_canary._check_draws(page, args, "u", 120.0) == code
    assert len(page.shots) == (code == 1)
    assert woken == [120.0, 60.0, 0.0][:wakes]


@pytest.mark.parametrize(
    ("marked", "chosen"), [(True, "_check"), (False, "_check_draws")]
)
def test_main_holds_a_marked_build_to_its_commit_and_an_unmarked_one_to_drawing(
    monkeypatch, marked, chosen
):
    import contextlib
    import types

    ran = []
    browser = types.SimpleNamespace(new_page=lambda **_k: "page", close=lambda: None)
    playwright = types.SimpleNamespace(
        chromium=types.SimpleNamespace(launch=lambda: browser)
    )
    module = types.ModuleType("playwright.sync_api")
    module.sync_playwright = lambda: contextlib.nullcontext(playwright)  # ty: ignore[unresolved-attribute] -- a stand-in module
    monkeypatch.setitem(sys.modules, "playwright", types.ModuleType("playwright"))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", module)
    monkeypatch.setattr(deploy_canary, "branch_head", lambda *_a: FULL)
    monkeypatch.setattr(deploy_canary, "names_its_commit", lambda *_a: marked)
    for name in ("_check", "_check_draws"):
        monkeypatch.setattr(deploy_canary, name, lambda *_a, n=name: ran.append(n) or 0)
    assert deploy_canary.main(["--url", "https://demo.test", "--branch", "b"]) == 0
    assert ran == [chosen]


class _PlaywrightError(Exception):
    pass


@pytest.fixture
def fake_playwright(monkeypatch):
    """`wake` catches `playwright.sync_api.Error`; the tests need no browser."""
    import types

    module = types.ModuleType("playwright.sync_api")
    module.Error = _PlaywrightError  # ty: ignore[unresolved-attribute] -- a stand-in module
    monkeypatch.setitem(sys.modules, "playwright", types.ModuleType("playwright"))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", module)


class _WakePage:
    """The outer page: a wake-up button when ``asleep``, and a frame wait."""

    def __init__(self, asleep: bool, wakes: bool = True):
        self.asleep, self.wakes, self.error = asleep, wakes, _PlaywrightError
        self.events: list[object] = []

    def goto(self, url, **_kwargs):
        self.events.append(("goto", url))

    def get_by_role(self, _role, **_kwargs):
        return self

    def click(self, **_kwargs):
        if not self.asleep:
            raise self.error("no wake-up button")
        self.events.append("click")

    def wait_for_selector(self, selector, timeout):
        self.events.append(("wait", selector, timeout))
        if not self.wakes:
            raise self.error("timed out")


@pytest.mark.usefixtures("fake_playwright")
def test_a_sleeping_app_is_waited_for_on_the_page_that_woke_it():
    """Leaving the outer page right after the click leaves the app asleep, so
    wake stays there until the app's frame appears, within its budget."""
    page = _WakePage(asleep=True)
    deploy_canary.wake(page, "https://demo.test", budget=90)
    assert page.events == [
        ("goto", "https://demo.test"),
        "click",
        ("wait", 'iframe[title="streamlitApp"]', 90_000),
    ]
    capped = _WakePage(asleep=True, wakes=False)
    deploy_canary.wake(capped, "https://demo.test", budget=10_000)
    assert capped.events[-1] == ("wait", 'iframe[title="streamlitApp"]', 600_000)


@pytest.mark.usefixtures("fake_playwright")
def test_a_spent_wake_budget_still_waits_a_second():
    page = _WakePage(asleep=True, wakes=False)
    deploy_canary.wake(page, "https://demo.test", budget=-5)
    assert page.events[-1] == ("wait", 'iframe[title="streamlitApp"]', 1_000)


@pytest.mark.usefixtures("fake_playwright")
def test_an_awake_app_is_not_waited_for():
    page = _WakePage(asleep=False)
    deploy_canary.wake(page, "https://demo.test")
    assert page.events == [("goto", "https://demo.test")]
