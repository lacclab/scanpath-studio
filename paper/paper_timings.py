"""Measure how long Scanpath Studio takes, and how much memory it needs.

Reproduces the runtime and memory table of the manuscript, for two public datasets:
PoTeC and the ordinary reading trials of OneStop. For each dataset, the script

1. starts the app, opens the dataset in a browser and moves to the next trial 10 times,
   as a user would. Once the app is running, it measures
   - the time from opening the dataset's link until its first figure is on the screen,
   - the time from clicking "next trial" until the new figure is on the screen, as the
     mean of the 10 clicks,
   - the highest amount of memory the app uses while it opens the dataset, without the
     browser;
2. exports the figures of 100 trials as PDF files with the Python package, one figure of
   the paragraph per trial, and measures the time this takes.

It also measures how long the app takes to launch: from the command that starts it until
its start page is on the screen.

Everything is repeated 10 times. The output gives the value of every run, and then the
mean and standard deviation, as in the manuscript. The times depend on the computer, so
nothing else should run on it meanwhile.

Run from the repo root, with the datasets in data/PoTeC and data/OneStop (paper/README.md
says which files). A dataset that isn't complete is skipped. The first command installs
the browser, and is needed only once:

    uv run --with playwright playwright install chromium
    uv run --with playwright python paper/paper_timings.py

To try it quickly, without any dataset: add --only launch --runs 1.
"""

import argparse
import contextlib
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
from collections.abc import Generator
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
import psutil
from playwright.sync_api import Browser, Page, sync_playwright

import scanpath_studio as sps
from scanpath_studio.dataio.corpus_spec import PublicCorpus, PublicDataset
from scanpath_studio.dataio.onestop import ONESTOP
from scanpath_studio.dataio.potec import POTEC

REPO = Path(__file__).resolve().parents[1]
NEXT_TRIALS = 10  # how many times each run moves to the next trial
EXPORTED_TRIALS = 100
TIMEOUT_S = 600  # stop with an error if the app takes longer than this for any step
GB = 1e9


@dataclass(frozen=True)
class Dataset:
    name: str
    folder: str
    link: str  # the end of the app's address, which makes it open this dataset
    corpus: PublicCorpus  # finds and loads the files
    part: PublicDataset  # which of the corpus' datasets this is


DATASETS = [
    Dataset(
        name="PoTeC",
        folder="PoTeC",
        link="source=corpus&corpus=potec",
        corpus=POTEC,
        part=POTEC.datasets[0],
    ),
    Dataset(
        name="OneStop (ordinary reading)",
        folder="OneStop",
        link="source=onestop_ordinary",
        corpus=ONESTOP,
        part=next(d for d in ONESTOP.datasets if d.variant == "ordinary"),
    ),
]


# --- The app and the browser ---------------------------------------------------------


@contextlib.contextmanager
def running_app(data_dir: Path) -> Generator[tuple[str, psutil.Process]]:
    """Start the app, give its address and its process, and stop it at the end."""
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    address = f"http://127.0.0.1:{port}"
    # The app runs in an empty folder, as a user's copy would. In the repo's folder it
    # would use the developers' settings (.streamlit/config.toml), which affect the times.
    with tempfile.TemporaryDirectory() as empty:
        settings = {
            "PYTHONPATH": str(REPO),
            "SCANPATH_STUDIO_DOWNLOAD_DIR": str(data_dir),
            "SCANPATH_STUDIO_STATE_DIR": empty,
            "SCANPATH_STUDIO_PERSIST": "0",  # don't save or restore a session
            "SCANPATH_OPEN_EMPTY": "1",  # without a link, show the start page
        }
        command = [sys.executable, "-m", "scanpath_studio"]
        options = [f"--server.port={port}", "--server.headless=true"]
        app = subprocess.Popen(
            command + options,
            cwd=empty,
            env=os.environ | settings,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            wait_until_started(app, address)
            yield address, psutil.Process(app.pid)
        finally:
            app.terminate()
            app.wait(timeout=30)


def wait_until_started(app: subprocess.Popen[bytes], address: str) -> None:
    """Ask the app every 0.02 seconds whether it is up."""
    start = time.monotonic()
    while True:
        try:
            urllib.request.urlopen(f"{address}/_stcore/health", timeout=2).close()
            return
        except OSError as error:
            if app.poll() is not None or time.monotonic() - start > TIMEOUT_S:
                raise RuntimeError("the app did not start") from error
            time.sleep(0.02)


def new_page(browser: Browser) -> Page:
    """A new browser window, as a new user would have it."""
    page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
    page.set_default_timeout(TIMEOUT_S * 1000)
    page.add_init_script(PAGE_FUNCTIONS)
    return page


def wait_until_idle(page: Page) -> None:
    """Wait until the app hasn't been working on anything for 1.5 seconds."""
    working = page.locator('[data-testid="stStatusWidget"]')  # Streamlit's sign for it
    start = idle_since = time.monotonic()
    while time.monotonic() - idle_since < 1.5:
        if working.count() > 0:
            idle_since = time.monotonic()
        if time.monotonic() - start > TIMEOUT_S:
            raise RuntimeError("the app never became idle")
        page.wait_for_timeout(100)
    if page.locator('[data-testid="stException"]').count() > 0:
        raise RuntimeError("the app shows an error")


# --- What runs inside the browser ----------------------------------------------------

# Three JavaScript functions that say what is on the screen:
# - startPageReady() says whether the start page is there and the app is done with it.
# - shownFigure() gives the scanpath figure, or null if there is none yet. While the app
#   changes trials, it covers the figure or keeps showing a copy of the previous one.
#   Both count as "none yet".
# - shownTrial() gives the trial selected in the app.
PAGE_FUNCTIONS = """
window.startPageReady = () => {
  const button = document.querySelector('.st-key-open_recordings_import button');
  const done = document.querySelector('[data-test-script-state="notRunning"]');
  return button?.offsetWidth > 0 && done !== null;
};
window.shownFigure = () => {
  const changingTrials = document.querySelector(
    '.sps-trial-loading, .sps-figure-hold, html[data-sps-trial-loading]');
  if (changingTrials) return null;
  for (const frame of document.querySelectorAll('iframe')) {
    const figure = frame.contentDocument?.querySelector('#truescale-single');
    if (figure?.querySelector('.main-svg') && figure._fullData) return figure;
  }
  return null;
};
window.shownTrial = () =>
  document.querySelector('.st-key-single_trial_id input')?.value;
"""

# Click "next trial", check whether the new trial's figure is there each time the browser
# redraws the screen, and give the seconds this took. The clock runs inside the browser,
# so that the time for sending commands to it isn't counted.
TIME_NEXT_TRIAL = """async timeout => {
  const nextRedraw = () => new Promise(requestAnimationFrame);
  const button = [...document.querySelectorAll('.st-key-single_next_trial button')]
    .find(button => button.offsetWidth > 0);
  if (!button || button.disabled) throw Error('there is no next trial');
  const oldFigure = shownFigure(), oldTrial = shownTrial();
  const start = performance.now();
  button.click();
  while (!shownFigure() || shownFigure() === oldFigure || shownTrial() === oldTrial) {
    if (performance.now() - start > timeout * 1000) throw Error('no new trial appeared');
    await nextRedraw();
  }
  await nextRedraw();
  return (performance.now() - start) / 1000;
}"""


# --- The measurements ----------------------------------------------------------------


def time_launch(browser: Browser, data_dir: Path) -> float:
    """Seconds from the command that starts the app until its start page is ready."""
    page = new_page(browser)
    start = time.perf_counter()
    with running_app(data_dir) as (address, _):
        page.goto(address)
        page.wait_for_function("() => startPageReady()")
        seconds = time.perf_counter() - start
        wait_until_idle(page)
        page.context.close()
    return seconds


def time_opening(page: Page, address: str, link: str) -> float:
    """Seconds from opening a dataset's link until its first figure is shown."""
    start = time.perf_counter()
    page.goto(f"{address}/?{link}&ui=full")
    page.wait_for_function("() => shownFigure()")
    return time.perf_counter() - start


@contextlib.contextmanager
def memory_use(process: psutil.Process) -> Generator[list[int]]:
    """A list that fills with the process's memory use, read every 0.05 seconds."""
    readings: list[int] = []
    finished = threading.Event()

    def read() -> None:
        while not finished.wait(0.05):
            readings.append(process.memory_info().rss)

    reader = threading.Thread(target=read)
    reader.start()
    try:
        yield readings
    finally:
        finished.set()
        reader.join()


def measure_app(
    browser: Browser, dataset: Dataset, data_dir: Path
) -> tuple[float, float, float]:
    """One run in a newly started app: the seconds to open the dataset, the mean
    seconds to move to the next trial, and the highest memory use in GB."""
    with running_app(data_dir) as (address, process):
        # The first figure after a launch takes longer, because Python still has to load
        # the packages. A small built-in trial does that before the clock starts.
        page = new_page(browser)
        time_opening(page, address, "source=synthetic")
        wait_until_idle(page)
        page.context.close()

        page = new_page(browser)
        with memory_use(process) as memory:
            opening = time_opening(page, address, dataset.link)
            wait_until_idle(page)

        next_trial: list[float] = []
        for _ in range(NEXT_TRIALS):
            next_trial.append(page.evaluate(TIME_NEXT_TRIAL, TIMEOUT_S))
            wait_until_idle(page)
        page.context.close()
    return opening, statistics.mean(next_trial), max(memory) / GB


def time_exports(
    words: pd.DataFrame, fixations: pd.DataFrame, screen: tuple[int, int], runs: int
) -> list[float]:
    """Seconds to export the figures of the first 100 trials as PDF files, per run."""
    ids = ["participant_id", "trial_id"]
    first_trials = sps.list_trials(words, fixations)[ids].head(EXPORTED_TRIALS)
    words = words.merge(first_trials, on=ids)
    fixations = fixations.merge(first_trials, on=ids)
    only_pdf = sps.ExportOptions(
        include_pdf=True,
        include_png=False,
        include_svg=False,
        include_plot_config=False,
    )
    seconds = []
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "figures.zip"
        for _ in range(runs + 1):
            start = time.perf_counter()
            sps.export_bundle(
                words, fixations, file, options=only_pdf, canvas_size=screen
            )
            seconds.append(time.perf_counter() - start)
            with zipfile.ZipFile(file) as exported:
                figures = [name for name in exported.namelist() if name.endswith("pdf")]
            if len(figures) != EXPORTED_TRIALS:
                raise RuntimeError(f"only {len(figures)} figures were exported")
    return seconds[1:]  # the first export also starts the program that draws the PDFs


def uncompressed_size(files: list[Path]) -> int:
    """The size of the files in bytes, after unpacking the zip files."""
    size = 0
    for file in files:
        if file.suffix == ".zip":
            with zipfile.ZipFile(file) as packed:
                size += sum(member.file_size for member in packed.infolist())
        else:
            size += file.stat().st_size
    return size


# --- The table -----------------------------------------------------------------------


def summarize(name: str, values: list[float]) -> str:
    """Print the value of every run, and give the mean and the standard deviation as in
    the manuscript's table."""
    print(f"{name}, every run:", *(f"{value:.2f}" for value in values))
    sd = f"{statistics.stdev(values):.2f}" if len(values) > 1 else "one run"
    return f"{statistics.mean(values):.2f} ({sd})"


def measure(
    browser: Browser, dataset: Dataset, data_dir: Path, runs: int
) -> dict[str, str]:
    """The dataset's column of the table."""
    in_app = [measure_app(browser, dataset, data_dir) for _ in range(runs)]
    opening, next_trial, memory = (list(values) for values in zip(*in_app, strict=True))

    folder = data_dir / dataset.folder
    words, fixations = dataset.corpus.load(
        folder, names="canonical", **dataset.part.options
    )
    column = {
        "Trials": f"{len(sps.list_trials(words, fixations)):,}",
        "Fixations": f"{len(fixations):,}",
    }
    # Export only the paragraphs: OneStop also has screens with titles and questions.
    if dataset.corpus.multipart:
        words = words[words["screen_id"] == "Paragraph"]
        fixations = fixations[fixations["screen_id"] == "Paragraph"]
    exports = time_exports(words, fixations, dataset.corpus.screen, runs)

    # PoTeC comes with tables that the app doesn't open.
    unused = {"fixations", "reading_measures"}
    files = dataset.corpus.files(folder, dataset.part)
    files = [file for file in files if file.parent.name not in unused]
    column["Uncompressed size (GB)"] = f"{uncompressed_size(files) / GB:.2f}"
    measured = {
        "Open the dataset (s)": opening,
        "Move to the next trial (s)": next_trial,
        f"Export figures of {EXPORTED_TRIALS} trials (s)": exports,
        "Peak memory (GB)": memory,
    }
    return column | {name: summarize(name, values) for name, values in measured.items()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--runs", type=int, default=10)
    parser.add_argument("--only", choices=["launch", *(d.folder for d in DATASETS)])
    args = parser.parse_args()
    data_dir = args.data_dir.resolve()

    print(f"Scanpath Studio {sps.__version__}, Python {platform.python_version()}")
    processor = platform.processor() or platform.machine()
    cores = psutil.cpu_count(logical=False)
    memory = psutil.virtual_memory().total / 2**30
    print(f"{platform.platform()}, {processor}, {cores} cores, {memory:.0f} GiB memory")
    with sync_playwright() as playwright:
        # To use an installed Chrome or Edge, set PAPER_CHROME to the program's path.
        browser = playwright.chromium.launch(
            executable_path=os.environ.get("PAPER_CHROME")
        )
        if args.only in (None, "launch"):
            # The first launch isn't counted: it reads the app from the disk.
            launches = [time_launch(browser, data_dir) for _ in range(args.runs + 1)]
            print("Mean (SD):", summarize("Launch the app (s)", launches[1:]))

        table = {}
        for dataset in DATASETS:
            if args.only not in (None, dataset.folder):
                continue
            if not dataset.corpus.present(data_dir / dataset.folder, dataset.part):
                print(f"{dataset.name} isn't complete in {data_dir}, so it is skipped")
                continue
            print(f"\n{dataset.name}")
            table[dataset.name] = measure(browser, dataset, data_dir, args.runs)
            print(f"\n{pd.DataFrame(table).to_string()}")


if __name__ == "__main__":
    main()
