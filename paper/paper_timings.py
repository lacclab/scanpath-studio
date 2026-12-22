"""Runtime and memory measurements for the manuscript's benchmark table.

For each dataset, a fresh app server is started and a headless Chromium does
what a reader does in it. A time in the interface runs until the new figure is
on screen, so it covers the server's work, the transfer and the drawing. It
starts at the click, or at the page load for opening a dataset:

- open the dataset (its files are on disk; the server is already running);
- go to the next trial, over consecutive trials nobody has opened yet;
- switch the trial to a heatmap;
- open Corpus Analysis for the first time, where the dataset brings reading
  measures.

The figure export runs through the Python API, which writes the bundle the
app's Export button does. Memory is the server process's resident memory: the
highest value sampled while the dataset opens, and the value once it is idle.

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


@dataclass(frozen=True)
class Dataset:
    name: str
    token: str
    """Its ``?source=`` (or ``&corpus=``) value in a link."""
    folder: str = ""
    """Its folder in ``--data-dir``; empty for the sample data."""
    has_measures: bool = True
    """Whether it brings reading measures. Corpus Analysis draws nothing without."""
    monitor: tuple[int, int] | None = None
    """The recording's screen in pixels, where its tables don't carry it."""


DATASETS = (
    Dataset("Sample data", "source=demo"),
    Dataset(
        "PoTeC",
        "source=corpus&corpus=potec",
        "PoTeC",
        has_measures=False,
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

#: Click `selector` and time until another figure stands: another trial's when
#: `newTrial`, else any new one.
CLICK_JS = """async ([selector, newTrial, timeout]) => {
  const before = window.__figure(), trial = window.__trial();
  const control = [...document.querySelectorAll(selector)]
    .find(el => el.getBoundingClientRect().width > 0);
  if (!before || !control || control.disabled) throw Error(`cannot click ${selector}`);
  const frame = () => new Promise(done => requestAnimationFrame(done));
  const start = performance.now();
  control.click();
  while (performance.now() - start < timeout) {
    await frame();
    const now = window.__figure();
    if (!now || now === before) continue;
    if (newTrial && window.__trial() === trial) continue;
    await frame();
    return (performance.now() - start) / 1000;
  }
  throw Error(`no new figure after ${selector}`);
}"""


@dataclass
class Timings:
    open: list[float] = field(default_factory=list)
    next_trial: list[float] = field(default_factory=list)
    heatmap: list[float] = field(default_factory=list)
    corpus: list[float] = field(default_factory=list)
    export: list[float] = field(default_factory=list)
    peak_gb: list[float] = field(default_factory=list)
    idle_gb: list[float] = field(default_factory=list)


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
def app_server(data_dir: Path) -> Iterator[tuple[str, psutil.Process]]:
    """A fresh app server, started as an installed copy is: from another folder,
    so the checkout's `.streamlit/config.toml` does not apply."""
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
                "SCANPATH_OPEN_EMPTY": "0",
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
                    time.sleep(0.2)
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


def click(page: Page, selector: str, *, new_trial: bool) -> float:
    return page.evaluate(CLICK_JS, [selector, new_trial, TIMEOUT_S * 1000])


def measure_interface(
    browser: Browser, dataset: Dataset, data_dir: Path, trials: int, into: Timings
) -> None:
    """One fresh server: open ``dataset``, then ``trials`` trial changes, each
    with a switch to a heatmap and back, then Corpus Analysis where it draws."""
    with app_server(data_dir) as (url, process):
        # A first visit to another dataset imports the app's modules.
        warm, _ = open_dataset(browser, url, "source=example")
        settle(warm)
        warm.context.close()
        with PeakMemory(process) as memory:
            page, seconds = open_dataset(browser, url, dataset.token)
            settle(page)
        into.open.append(seconds)
        into.peak_gb.append(memory.peak / GB)
        into.idle_gb.append(process.memory_info().rss / GB)
        for _ in range(trials):
            into.next_trial.append(
                click(page, ".st-key-single_next_trial button", new_trial=True)
            )
            settle(page)
            tile = page.locator(".st-key-tour_grp_views").get_by_role("button")
            tile.filter(has_text="Heatmap").first.evaluate("e => e.id = 'bench-heat'")
            into.heatmap.append(click(page, "#bench-heat", new_trial=False))
            settle(page)
            tile.filter(has_text="Scanpath").first.click()
            settle(page)
        if dataset.has_measures:
            start = time.perf_counter()
            page.get_by_role("link", name="Corpus Analysis").first.click()
            page.locator(".js-plotly-plot .main-svg:visible").first.wait_for(
                timeout=TIMEOUT_S * 1000
            )
            into.corpus.append(time.perf_counter() - start)
            settle(page)
        page.context.close()


def load_tables(dataset: Dataset, data_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The words and fixations the app opens, normalized: every screen."""
    import scanpath_studio as sps
    from scanpath_studio import datasets

    if dataset.folder == "OneStop":
        return datasets.load_onestop(
            data_dir / "OneStop",
            parts=datasets.onestop_regime_parts("ordinary"),
            names="canonical",
        )[:2]
    if dataset.folder == "PoTeC":
        return datasets.load_potec(data_dir / "PoTeC", names="canonical")[:2]
    return sps.load_sample_data(names="canonical")[:2]


def is_downloaded(dataset: Dataset, data_dir: Path) -> bool:
    """Whether every file the app needs is there; it opens other data if not."""
    from scanpath_studio import datasets

    root = data_dir / dataset.folder
    if dataset.folder == "OneStop":
        parts = datasets.onestop_regime_parts("ordinary")
        return datasets.onestop_present(root, parts=parts)
    return dataset.folder != "PoTeC" or datasets.potec_present(root)


def source_files(dataset: Dataset, data_dir: Path) -> list[Path]:
    """The files the app reads the words and fixations from."""
    from scanpath_studio import datasets, sample_store

    if dataset.folder == "OneStop":
        parts = datasets.onestop_regime_parts("ordinary")
        return datasets.onestop_files(data_dir / "OneStop", parts=parts)
    if dataset.folder == "PoTeC":
        # Of the release's eye-tracking tables, the app reads the scan paths.
        others = {"fixations", "reading_measures"}
        files = datasets.potec_files(data_dir / "PoTeC")
        return [path for path in files if path.parent.name not in others]
    folder = sample_store.sample_folder()
    if folder is None:
        raise FileNotFoundError("the sample data is not downloaded")
    return [folder / "ia.parquet", folder / "fixations.parquet"]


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
    monitor: tuple[int, int] | None,
    trials: int,
    repeats: int,
) -> list[float]:
    """Seconds to export a PDF figure of each of the first ``trials`` trials."""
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
        for _ in range(repeats):
            start = time.perf_counter()
            sps.export_bundle(
                some_words,
                some_fixations,
                Path(folder) / "b.zip",
                options=options,
                canvas_size=monitor,
            )
            seconds.append(time.perf_counter() - start)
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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--json", type=Path, help="Write the results here.")
    parser.add_argument("--loads", type=int, default=5, help="Fresh servers each.")
    parser.add_argument("--trials", type=int, default=20, help="Trial changes.")
    parser.add_argument("--only", help="Measure the datasets whose name holds this.")
    args = parser.parse_args()
    data_dir = args.data_dir.resolve()

    report: dict[str, Any] = {"machine": machine(), "datasets": {}}
    with sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=CHROME)
        for dataset in DATASETS:
            if args.only and args.only.lower() not in dataset.name.lower():
                continue
            if not is_downloaded(dataset, data_dir):
                print(f"{dataset.name}: not complete in {data_dir}, skipped")
                continue
            timings = Timings()
            for load in range(args.loads):
                # The trial changes run once; every load opens the dataset.
                trials = args.trials if load == 0 else 0
                measure_interface(browser, dataset, data_dir, trials, timings)
            words, fixations = load_tables(dataset, data_dir)
            facts = dataset_facts(source_files(dataset, data_dir), words, fixations)
            timings.export = measure_export(
                passages(words), passages(fixations), dataset.monitor, 20, args.loads
            )
            del words, fixations
            report["datasets"][dataset.name] = {**facts, **vars(timings)}
            print(f"\n{dataset.name}: {facts}")
            measured = {name: times for name, times in vars(timings).items() if times}
            for name, values in measured.items():
                print(
                    f"  {name:11s} median {statistics.median(values):7.2f}"
                    f"   range {min(values):.2f} to {max(values):.2f} (n={len(values)})"
                )
            if args.json:
                args.json.write_text(json.dumps(report, indent=2), encoding="utf-8")
        browser.close()
    print(json.dumps(report["machine"], indent=2))


if __name__ == "__main__":
    main()
