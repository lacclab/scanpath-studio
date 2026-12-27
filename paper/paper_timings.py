"""Runtime and memory measurements for the manuscript's benchmark table.

In each run, a fresh app server is started and a headless Chromium does what a
reader does in it; the output gives means and sample SDs over the runs. A time
in the interface runs until the new figure is on screen, so it covers the
server's work, the transfer and the drawing. It starts at the click, or at the
page load for opening a dataset:

- open the dataset (its files are on disk; the server is already running);
- go to the next trial, the mean of consecutive trials nobody has opened yet.

Launching the app is timed apart from the datasets, from the command that
starts it until its start page stands in a browser that is already open. An
untimed launch comes first, so the files are compiled and in the disk cache.
The first dataset opened after a launch also imports modules, which neither
time includes.

The figure export runs through the Python API, which writes the bundle the
app's Export button does. Its runs share one process, after an untimed export
that starts what draws the figures. Memory is the server process's resident
memory: the highest value sampled while the dataset opens.

Run from the repository root, with nothing else running on the machine::

    uv run --with playwright python paper/paper_timings.py \
        --data-dir data --json timings.json

``--data-dir`` holds the downloaded corpora, ``PoTeC/`` and ``OneStop/``; a
dataset that is not there is skipped. ``PAPER_CHROME`` points at a Chrome or
Chromium binary to use instead of Playwright's own. The times depend on the
machine, which the output names.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import math
import os
import platform
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Self

import pandas as pd
import psutil
from playwright.sync_api import Browser, Page, ViewportSize, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
CHROME = os.environ.get("PAPER_CHROME")
VIEWPORT: ViewportSize = {"width": 1440, "height": 900}
MB, GB = 1e6, 1e9

#: A figure that takes longer than this fails the run.
TIMEOUT_S = 600
#: How long the app must stay idle to count as finished.
QUIET_S = 1.5
MEMORY_SAMPLE_S = 0.05
#: How often a starting server is asked whether it is up.
START_POLL_S = 0.02
EXPORT_TRIALS = 100


@dataclass(frozen=True)
class Dataset:
    name: str
    token: str
    """Its ``?source=`` (or ``&corpus=``) value in a link."""
    folder: str
    """Its folder in ``--data-dir``."""
    monitor: tuple[int, int]
    """The recording's screen in pixels, which its tables don't carry."""


DATASETS = (
    Dataset(
        "PoTeC",
        "source=corpus&corpus=potec",
        "PoTeC",
        monitor=(1680, 1050),
    ),
    Dataset(
        "OneStop (ordinary reading)",
        "source=onestop_ordinary",
        "OneStop",
        monitor=(2560, 1440),
    ),
)

#: The figure on screen, or null while the app still covers it: with a trial
#: change's card, or with a copy of the figure before it (`figure_hold.js`).
FIGURE_JS = """
window.__figure = () => {
  if (document.querySelector('.sps-trial-loading, .sps-figure-hold')
      || document.documentElement.hasAttribute('data-sps-trial-loading')) return null;
  for (const frame of document.querySelectorAll('iframe')) {
    let graph = null;
    try { graph = frame.contentDocument?.querySelector('#truescale-single'); }
    catch (error) { continue; }
    if (graph?.querySelector('.main-svg') && graph._fullData) return graph;
  }
  return null;
};
window.__trial = () =>
  document.querySelector('.st-key-single_trial_id input')?.value;
"""

#: Whether the page an installed copy opens on stands: its panel is on screen
#: and the app's first run is over.
START_PAGE_JS = """() => {
  const button = document.querySelector('.st-key-open_recordings_import button');
  return button?.getBoundingClientRect().width > 0
    && document.querySelector('[data-testid="stApp"]')
      ?.getAttribute('data-test-script-state') === 'notRunning';
}"""

#: Go to the next trial and time until its figure stands.
NEXT_TRIAL_JS = """async timeout => {
  const before = window.__figure(), trial = window.__trial();
  const button = [...document.querySelectorAll('.st-key-single_next_trial button')]
    .find(el => el.getBoundingClientRect().width > 0);
  if (!before || !button || button.disabled) throw Error('no next trial to go to');
  const frame = () => new Promise(done => requestAnimationFrame(done));
  const start = performance.now();
  button.click();
  while (performance.now() - start < timeout) {
    await frame();
    const now = window.__figure();
    if (!now || now === before || window.__trial() === trial) continue;
    await frame();
    return (performance.now() - start) / 1000;
  }
  throw Error('the next trial never appeared');
}"""


@dataclass
class Timings:
    open: list[float] = field(default_factory=list)
    next_trial: list[float] = field(default_factory=list)
    export: list[float] = field(default_factory=list)
    peak_gb: list[float] = field(default_factory=list)


class PeakMemory:
    """The highest resident memory of a process while the block runs."""

    def __init__(self, process: psutil.Process) -> None:
        self._process = process
        self._done = threading.Event()
        self._thread = threading.Thread(target=self._sample, daemon=True)
        self.peak = 0

    def _sample(self) -> None:
        while not self._done.wait(MEMORY_SAMPLE_S):
            self.peak = max(self.peak, self._process.memory_info().rss)

    def __enter__(self) -> Self:
        self._thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self._done.set()
        self._thread.join()


@contextlib.contextmanager
def app_server(
    data_dir: Path, *, open_empty: bool = False
) -> Iterator[tuple[str, psutil.Process]]:
    """A fresh app server, started as an installed copy is: from another folder,
    so the checkout's `.streamlit/config.toml` does not apply. ``open_empty``
    opens it on the start page, with no dataset."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix="sps_timings_") as scratch:
        process = subprocess.Popen(
            [
                *(sys.executable, "-m", "scanpath_studio"),
                *(f"--server.port={port}", "--server.headless=true"),
            ],
            cwd=scratch,
            env={
                **os.environ,
                "PYTHONPATH": str(ROOT),
                "SCANPATH_STUDIO_PERSIST": "0",
                "SCANPATH_STUDIO_STATE_DIR": scratch,
                "SCANPATH_STUDIO_DOWNLOAD_DIR": str(data_dir),
                "SCANPATH_OPEN_EMPTY": "1" if open_empty else "0",
            },
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        url = f"http://127.0.0.1:{port}"
        try:
            deadline = time.monotonic() + 120
            while True:
                try:
                    with urllib.request.urlopen(f"{url}/_stcore/health", timeout=2):
                        break
                except OSError as error:
                    if process.poll() is not None or time.monotonic() > deadline:
                        raise RuntimeError("the app did not start") from error
                    time.sleep(START_POLL_S)
            yield url, psutil.Process(process.pid)
        finally:
            process.terminate()
            process.wait(timeout=30)


def settle(page: Page) -> None:
    """Wait until the app has been idle for `QUIET_S`."""
    quiet = time.monotonic()
    deadline = quiet + TIMEOUT_S
    status = page.locator('[data-testid="stStatusWidget"]')
    while time.monotonic() - quiet < QUIET_S:
        if status.count():
            quiet = time.monotonic()
        if time.monotonic() > deadline:
            raise RuntimeError("the app never went idle")
        page.wait_for_timeout(100)
    if page.locator('[data-testid="stException"]').count():
        raise RuntimeError("the app shows an error")


def open_dataset(browser: Browser, url: str, token: str) -> tuple[Page, float]:
    """A new visit to ``token``'s dataset, and the seconds until its figure."""
    page = browser.new_context(viewport=VIEWPORT).new_page()
    page.add_init_script(FIGURE_JS)
    start = time.perf_counter()
    page.goto(f"{url}/?{token}&ui=full")
    page.wait_for_function("() => window.__figure()", timeout=TIMEOUT_S * 1000)
    return page, time.perf_counter() - start


def launch_app(browser: Browser, data_dir: Path) -> float:
    """Seconds from the app's command until its start page stands."""
    page = browser.new_context(viewport=VIEWPORT).new_page()
    start = time.perf_counter()
    with app_server(data_dir, open_empty=True) as (url, _process):
        page.goto(url)
        page.wait_for_function(START_PAGE_JS, timeout=TIMEOUT_S * 1000)
        seconds = time.perf_counter() - start
        settle(page)
        page.context.close()
    return seconds


def measure_interface(
    browser: Browser, dataset: Dataset, data_dir: Path, trials: int, into: Timings
) -> None:
    """One run on a fresh server: open ``dataset``, then ``trials`` trial changes."""
    with app_server(data_dir) as (url, process):
        # A first visit to another dataset imports the app's modules.
        warm, _ = open_dataset(browser, url, "source=synthetic")
        settle(warm)
        warm.context.close()
        with PeakMemory(process) as memory:
            page, seconds = open_dataset(browser, url, dataset.token)
            settle(page)
        into.open.append(seconds)
        into.peak_gb.append(memory.peak / GB)
        seconds_each = []
        for _ in range(trials):
            seconds_each.append(page.evaluate(NEXT_TRIAL_JS, TIMEOUT_S * 1000))
            settle(page)
        into.next_trial.append(statistics.mean(seconds_each))
        page.context.close()


def load_tables(dataset: Dataset, data_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The words and fixations the app opens, normalized: every screen."""
    from scanpath_studio.dataio import onestop, potec

    if dataset.folder == "OneStop":
        return onestop.load_onestop(
            data_dir / "OneStop",
            parts=onestop.onestop_regime_parts("ordinary"),
            names="canonical",
        )[:2]
    return potec.load_potec(data_dir / "PoTeC", names="canonical")[:2]


def is_downloaded(dataset: Dataset, data_dir: Path) -> bool:
    """Whether every file the app needs is there; it opens other data if not."""
    from scanpath_studio.dataio import onestop, potec

    root = data_dir / dataset.folder
    if dataset.folder == "OneStop":
        parts = onestop.onestop_regime_parts("ordinary")
        return onestop.onestop_present(root, parts=parts)
    return potec.potec_present(root)


def source_files(dataset: Dataset, data_dir: Path) -> list[Path]:
    """The files the app reads the words and fixations from."""
    from scanpath_studio.dataio import onestop, potec

    if dataset.folder == "OneStop":
        parts = onestop.onestop_regime_parts("ordinary")
        return onestop.onestop_files(data_dir / "OneStop", parts=parts)
    # Of the release's eye-tracking tables, the app reads the scan paths.
    others = {"fixations", "reading_measures"}
    files = potec.potec_files(data_dir / "PoTeC")
    return [path for path in files if path.parent.name not in others]


def unpacked_size(path: Path) -> int:
    """A file's size in bytes, a zip archive's once unpacked."""
    if path.suffix != ".zip":
        return path.stat().st_size
    with zipfile.ZipFile(path) as archive:
        return sum(member.file_size for member in archive.infolist())


def passages(table: pd.DataFrame) -> pd.DataFrame:
    """The screens that hold the passage, where a dataset has others."""
    if "screen_id" not in table or not (table["screen_id"] == "Paragraph").any():
        return table
    return table[table["screen_id"] == "Paragraph"]


def measure_export(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    monitor: tuple[int, int],
    trials: int,
    repeats: int,
) -> list[float]:
    """Seconds to export a PDF figure of each of the first ``trials`` trials,
    ``repeats`` times after an untimed first export."""
    import scanpath_studio as sps

    keys = ["participant_id", "trial_id"]
    chosen = sps.list_trials(words, fixations)[keys].head(trials)
    if len(chosen) < trials:
        raise ValueError(f"the dataset has only {len(chosen)} trials")
    some_words = words.merge(chosen, on=keys)
    some_fixations = fixations.merge(chosen, on=keys)
    options = sps.ExportOptions(
        include_png=False,
        include_svg=False,
        include_pdf=True,
        include_plot_config=False,
    )
    seconds = []
    with tempfile.TemporaryDirectory() as folder:
        bundle = Path(folder) / "b.zip"
        for run in range(repeats + 1):
            start = time.perf_counter()
            sps.export_bundle(
                some_words,
                some_fixations,
                bundle,
                options=options,
                canvas_size=monitor,
            )
            if run > 0:
                seconds.append(time.perf_counter() - start)
            # A figure that fails to draw is left out of the bundle.
            with zipfile.ZipFile(bundle) as archive:
                figures = [n for n in archive.namelist() if n.endswith(".pdf")]
            if len(figures) != trials:
                raise RuntimeError(f"{len(figures)} of {trials} figures exported")
    return seconds


def dataset_facts(
    files: list[Path], words: pd.DataFrame, fixations: pd.DataFrame
) -> dict[str, float]:
    import scanpath_studio as sps

    return {
        "participants": int(fixations["participant_id"].nunique()),
        "trials": len(sps.list_trials(words, fixations)),
        "words": len(words),
        "fixations": len(fixations),
        "files_mb": sum(path.stat().st_size for path in files) / MB,
        "unpacked_mb": sum(map(unpacked_size, files)) / MB,
    }


def machine() -> dict[str, Any]:
    from importlib.metadata import version

    import scanpath_studio

    return {
        "platform": platform.platform(),
        "processor": platform.processor() or platform.machine(),
        "cores": psutil.cpu_count(logical=False),
        "memory_gib": round(psutil.virtual_memory().total / 2**30),
        "python": platform.python_version(),
        "scanpath_studio": scanpath_studio.__version__,
        **{name: version(name) for name in ("streamlit", "pandas", "plotly")},
    }


def summary(name: str, values: list[float]) -> str:
    """One measurement's line in the printed output."""
    spread = statistics.stdev(values) if len(values) > 1 else math.nan
    return (
        f"  {name:11s} mean {statistics.mean(values):6.2f}   SD {spread:.2f}"
        f"   range {min(values):.2f} to {max(values):.2f} (n={len(values)})"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument(
        "--json",
        type=Path,
        help="Write the results here, replacing what the file holds.",
    )
    parser.add_argument("--runs", type=int, default=10, help="Runs of everything.")
    parser.add_argument("--trials", type=int, default=10, help="Trial changes a run.")
    parser.add_argument(
        "--only", help="Measure only the datasets whose name holds this, or 'launch'."
    )
    args = parser.parse_args()
    data_dir = args.data_dir.resolve()

    report: dict[str, Any] = {"machine": machine(), "datasets": {}}
    with sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=CHROME)
        if not args.only or args.only.lower() == "launch":
            launches = [launch_app(browser, data_dir) for _ in range(args.runs + 1)]
            report["launch"] = launches[1:]
            print(f"Launch the app\n{summary('launch', launches[1:])}")
            if args.json:
                args.json.write_text(json.dumps(report, indent=2), encoding="utf-8")
        for dataset in DATASETS:
            if args.only and args.only.lower() not in dataset.name.lower():
                continue
            if not is_downloaded(dataset, data_dir):
                print(f"{dataset.name}: not complete in {data_dir}, skipped")
                continue
            timings = Timings()
            for _ in range(args.runs):
                measure_interface(browser, dataset, data_dir, args.trials, timings)
            words, fixations = load_tables(dataset, data_dir)
            facts = dataset_facts(source_files(dataset, data_dir), words, fixations)
            timings.export = measure_export(
                passages(words),
                passages(fixations),
                dataset.monitor,
                EXPORT_TRIALS,
                args.runs,
            )
            del words, fixations
            report["datasets"][dataset.name] = {**facts, **vars(timings)}
            print(f"\n{dataset.name}: {facts}")
            for name, values in vars(timings).items():
                print(summary(name, values))
            if args.json:
                args.json.write_text(json.dumps(report, indent=2), encoding="utf-8")
        browser.close()
    print(json.dumps(report["machine"], indent=2))


if __name__ == "__main__":
    main()
