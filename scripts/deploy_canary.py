"""Check that a hosted demo runs the commit its branch points at, and draws.

``python scripts/deploy_canary.py --url https://scanpath-studio-dev.streamlit.app
--branch dev`` waits, up to ``--timeout`` seconds, until the app at ``--url``
names the commit ``--branch`` points at, then checks that its Scanpath view
draws a reading with at least one fixation. The app names its commit in the
``--sps-commit`` CSS property on the page root (``app.build_marker_css``).

Exits 0 when the app runs the commit and draws; 0 too, with a notice, when the
branch moved on while waiting (that newer deploy gets its own check); 1 when
the time runs out or the view draws nothing, after saving a screenshot to
``--screenshot``.

Streamlit Community Cloud serves the app itself under ``/~/+/`` and puts a
sleeping app behind a wake-up button on the outer page. This presses it and
stays on that page until the app's frame appears: leaving it at once leaves
the app asleep.

A build from before the marker existed (a release still on ``stable``) names
no commit, so for one the check only asks that the view draws.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from playwright.sync_api import Page

#: The most fixation markers any figure frame on the page draws, or a falsy
#: ``0`` that keeps `wait_for_function` waiting.
_COUNT_POINTS = """() => Math.max(0, ...[...document.querySelectorAll('iframe')].map(f => {
  try { return f.contentDocument.querySelectorAll('.scatterlayer .point').length; }
  catch (e) { return 0; }
}))"""
_WAKE = re.compile(r"get this app back up", re.IGNORECASE)
#: The frame the outer page shows the running app in.
_APP_FRAME = 'iframe[title="streamlitApp"]'
#: The longest a woken app is waited for before the next poll.
_WAKE_WAIT_S = 600.0
#: The file whose source writes the commit marker.
_MARKER_SOURCE = "scanpath_studio/ui/app.py"


def branch_head(repo: str, branch: str) -> str:
    """The commit ``branch`` points at on ``repo``, as ``git ls-remote`` reads it."""
    out = subprocess.run(
        ["git", "ls-remote", repo, f"refs/heads/{branch}"],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout.split()
    if not out:
        raise SystemExit(f"no branch {branch!r} on {repo}")
    return out[0]


def same_commit(marker: str, full: str) -> bool:
    """Whether the app's abbreviated ``marker`` names the ``full`` hash."""
    return len(marker) >= 7 and full.startswith(marker)


def names_its_commit(repo: str, commit: str) -> bool:
    """Whether the app built from ``commit`` writes the commit marker.

    Fetches that one commit into the current checkout to read its source.
    ``True`` when it cannot tell, so the check stays strict.
    """
    try:
        subprocess.run(
            ["git", "fetch", "--quiet", "--depth=1", repo, commit],
            capture_output=True,
            check=True,
            timeout=120,
        )
        source = subprocess.run(
            ["git", "show", f"{commit}:{_MARKER_SOURCE}"],
            capture_output=True,
            check=True,
            timeout=60,
        ).stdout
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError):
        return True
    return b"--sps-commit" in source


def wake(page: Page, url: str, budget: float = _WAKE_WAIT_S) -> None:
    """Open the outer page and, if the app sleeps, press the wake-up button
    and wait there, up to ``budget`` seconds, for the app's frame.

    A page that fails to load (Cloud rebuilding) counts as nothing to press.
    """
    from playwright.sync_api import Error as PlaywrightError

    try:
        page.goto(url, wait_until="domcontentloaded")
        page.get_by_role("button", name=_WAKE).click(timeout=5_000)
    except PlaywrightError:
        return
    print("The app was asleep; pressed its wake-up button.")
    try:
        page.wait_for_selector(
            _APP_FRAME, timeout=max(1.0, min(budget, _WAKE_WAIT_S)) * 1000
        )
        print("It woke up.")
    except PlaywrightError:
        print("It has not woken up yet.")


def read_marker(page: Page, app_url: str) -> str:
    """The commit the app names, or ``""`` before it has drawn its first run
    or while the page fails to load."""
    from playwright.sync_api import Error as PlaywrightError

    try:
        page.goto(app_url, wait_until="domcontentloaded")
        page.wait_for_function(
            "getComputedStyle(document.documentElement)"
            ".getPropertyValue('--sps-commit') !== ''",
            timeout=60_000,
        )
        value = page.evaluate(
            "getComputedStyle(document.documentElement).getPropertyValue('--sps-commit')"
        )
    except PlaywrightError:
        return ""
    return str(value).strip().strip('"')


def fixations_drawn(page: Page) -> int:
    """How many fixation markers the Scanpath view draws, static or replayed.

    The figure is drawn into a same-origin frame (``srcdoc``); its fixations
    are the points of its Plotly scatter traces. ``0`` when none appear.
    """
    from playwright.sync_api import Error as PlaywrightError

    try:
        handle = page.wait_for_function(_COUNT_POINTS, timeout=120_000)
        return int(handle.json_value())
    except PlaywrightError:
        return 0


def main(argv: list[str] | None = None) -> int:
    """Wait for the deploy, check it draws; see the module docstring."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", required=True, help="the app's public URL")
    parser.add_argument("--branch", required=True, help="the branch it deploys")
    parser.add_argument("--repo", default="https://github.com/lacclab/scanpath-studio")
    parser.add_argument("--timeout", type=float, default=1200.0, help="seconds")
    parser.add_argument("--poll", type=float, default=60.0, help="seconds")
    parser.add_argument("--screenshot", type=Path, default=Path("canary.png"))
    args = parser.parse_args(argv)

    expected = branch_head(args.repo, args.branch)
    app_url = args.url.rstrip("/") + "/~/+/"
    marked = names_its_commit(args.repo, expected)
    if marked:
        print(f"Waiting for {args.url} to run {args.branch} at {expected[:9]}.")
    else:
        print(
            f"::notice::{args.branch} at {expected[:9]} predates the commit marker; "
            "checking only that the app draws."
        )
    deadline = time.monotonic() + args.timeout
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1400, "height": 900})
        try:
            if not marked:
                return _check_draws(page, args, app_url, deadline)
            return _check(page, args, expected, app_url, deadline)
        finally:
            browser.close()


def _current_head(repo: str, branch: str, expected: str) -> str:
    """The branch's head, or ``expected`` when ``git ls-remote`` fails for now."""
    try:
        return branch_head(repo, branch)
    except (
        subprocess.CalledProcessError,
        subprocess.TimeoutExpired,
        SystemExit,
    ) as exc:
        print(f"Could not read {branch}'s head ({exc}); assuming it has not moved.")
        return expected


def _check(
    page: Page, args: argparse.Namespace, expected: str, app_url: str, deadline: float
) -> int:
    """Poll until the app names ``expected``, then count what it draws.

    No wait starts past ``deadline``, so the last poll ends within about two
    minutes of it (one page load and the marker wait).
    """
    wake(page, args.url, deadline - time.monotonic())
    marker = read_marker(page, app_url)
    while not same_commit(marker, expected):
        head = _current_head(args.repo, args.branch, expected)
        if head != expected:
            print(
                f"::notice::{args.branch} moved on to {head[:9]} while waiting for "
                f"{expected[:9]}; the newer deploy gets its own check."
            )
            return 0
        left = deadline - time.monotonic()
        if left <= 0:
            page.screenshot(path=str(args.screenshot), full_page=True)
            print(
                f"::error::{args.url} still runs {marker or 'an unknown commit'} after "
                f"{args.timeout:.0f}s, not {expected[:9]}."
            )
            return 1
        print(f"Running {marker or 'nothing yet'}; checking again shortly.")
        time.sleep(min(args.poll, left))
        if not marker:
            wake(page, args.url, deadline - time.monotonic())
        marker = read_marker(page, app_url)
    return _report_drawing(page, args, marker, fixations_drawn(page))


def _check_draws(
    page: Page, args: argparse.Namespace, app_url: str, deadline: float
) -> int:
    """For a build that names no commit: poll, waking the app, until it draws
    a fixation or the time runs out."""
    while True:
        wake(page, args.url, deadline - time.monotonic())
        # Loads the app, waiting out the marker wait: there is no marker to read.
        read_marker(page, app_url)
        left = deadline - time.monotonic()
        drawn = fixations_drawn(page)
        if drawn > 0 or left <= 0:
            return _report_drawing(page, args, "its build", drawn)
        print("Nothing drawn yet; checking again shortly.")
        time.sleep(min(args.poll, left))


def _report_drawing(
    page: Page, args: argparse.Namespace, running: str, drawn: int
) -> int:
    """0 when the app's Scanpath view drew ``drawn`` > 0 fixations; 1, with a
    screenshot, when it drew none."""
    if drawn < 1:
        page.screenshot(path=str(args.screenshot), full_page=True)
        print(f"::error::{args.url} runs {running} but its Scanpath view drew nothing.")
        return 1
    print(f"{args.url} runs {running} and draws {drawn} fixations.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
