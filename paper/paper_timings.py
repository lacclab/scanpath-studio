"""Measure how long Scanpath Studio takes, and how much memory it needs.

Reproduces the runtime and memory table of the manuscript, for two public datasets:
PoTeC and the ordinary reading trials of OneStop. A OneStop trial has several screens,
of which the figures here show the paragraph. For each dataset, the script

1. starts the app, opens the dataset in a browser and moves to the next trial 10 times,
   as a user would. Once the app is running, it measures
   - the time from opening the dataset's link until its first figure is on the screen,
   - the time from clicking "next trial" until the new figure is on the screen, as the
     mean of the 10 clicks,
   - the highest amount of memory the app uses while it opens the dataset, without the
     browser;
2. exports the figures of 100 trials as PDF files with the Python package, and measures
   the time this takes.

It also measures how long the app takes to launch: from the command that starts it until
its start page is on the screen.

Pictures decide when something is on the screen. While the app works, the browser takes
a picture of its window at every change, and notes the time. A figure (or the start page)
counts as shown from the picture after which it no longer changes or moves. For every
time, the script saves this picture and the one before it in paper/figures/timings, so
that anyone can check them by eye.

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
import io
import os
import platform
import shutil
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

import numpy as np
import pandas as pd
import psutil
from PIL import Image
from playwright.sync_api import (
    Browser,
    FloatRect,
    Page,
    ScreencastFrame,
    ViewportSize,
    sync_playwright,
)

import scanpath_studio as sps
from scanpath_studio.dataio.corpus_spec import PublicCorpus, PublicDataset
from scanpath_studio.dataio.onestop import ONESTOP
from scanpath_studio.dataio.potec import POTEC

REPO = Path(__file__).resolve().parents[1]
PICTURES = REPO / "paper" / "figures" / "timings"
NEXT_TRIALS = 10  # how many times each run moves to the next trial
EXPORTED_TRIALS = 100
TIMEOUT_S = 600  # stop with an error if the app takes longer than this for any step
WINDOW: ViewportSize = {"width": 1440, "height": 900}  # of the browser, in pixels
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
        link="source=onestop_ordinary&screen=Paragraph",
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
    page = browser.new_context(viewport=WINDOW).new_page()
    page.set_default_timeout(TIMEOUT_S * 1000)
    return page


def wait_until_idle(page: Page) -> None:
    """Wait until the app hasn't been working on anything for 1.5 seconds."""
    # Streamlit's sign that it is working, and the app's two signs that the old figure is
    # still on the screen: a "loading" card and a copy of that figure.
    working = page.locator(
        '[data-testid="stStatusWidget"], .sps-trial-loading, .sps-figure-hold'
    )
    start = idle_since = time.monotonic()
    while time.monotonic() - idle_since < 1.5:
        if working.count() > 0:
            idle_since = time.monotonic()
        if time.monotonic() - start > TIMEOUT_S:
            raise RuntimeError("the app never became idle")
        page.wait_for_timeout(100)
    if page.locator('[data-testid="stException"]').count() > 0:
        raise RuntimeError("the app shows an error")


# --- Timing with pictures of the browser window ---------------------------------------


class ScreenTimer:
    """A stopwatch that starts now, and stops when the browser window shows the result."""

    def __init__(self, page: Page) -> None:
        self.page = page
        self.pictures: list[ScreencastFrame] = []
        page.screencast.start(on_frame=self.pictures.append)
        self.start = time.time()

    def seconds_until_shown(self, area: str, name: str) -> float:
        """Seconds until an area of the page looked as it does once the app is idle."""
        wait_until_idle(self.page)
        self.page.screencast.stop()
        box = self.page.locator(area).bounding_box()
        if box is None:
            raise RuntimeError(f"the app doesn't show {area}")

        # Go back from the last picture for as long as the area still looks the same.
        final = cut_out(self.pictures[-1], box)
        first = len(self.pictures) - 1
        while first > 0 and look_the_same(
            cut_out(self.pictures[first - 1], box), final
        ):
            first -= 1
        if first == 0:
            raise RuntimeError("nothing changed on the screen")

        (PICTURES / f"{name}, before.jpg").write_bytes(self.pictures[first - 1]["data"])
        (PICTURES / f"{name}, shown.jpg").write_bytes(self.pictures[first]["data"])
        return self.pictures[first]["timestamp"] / 1000 - self.start


def cut_out(picture: ScreencastFrame, box: FloatRect) -> np.ndarray:
    """The part of a picture that lies inside the box, in shades of gray (0 to 255)."""
    image = Image.open(io.BytesIO(picture["data"])).convert("L")
    pixels = np.asarray(image, dtype=int)
    scale = image.width / WINDOW["width"]  # the pictures are smaller than the window
    left, top = max(0, box["x"]), max(0, box["y"])
    right, bottom = box["x"] + box["width"], box["y"] + box["height"]
    rows = slice(round(top * scale), round(bottom * scale))
    columns = slice(round(left * scale), round(right * scale))
    return pixels[rows, columns]


def look_the_same(one: np.ndarray, other: np.ndarray) -> bool:
    """Whether fewer than 1 in 1,000 pixels differ clearly. Pictures of the same screen
    can differ slightly, because they are saved as JPEG."""
    return bool((abs(one - other) > 40).mean() < 0.001)


# --- The measurements ----------------------------------------------------------------

# Where to find parts of the page, as CSS selectors: names from the app's or Streamlit's
# code.
START_PAGE = '[data-testid="stMain"]'
FIGURE = ".st-key-tour_grp_plot iframe"
TRIAL = ".st-key-single_trial_id input"
NEXT_TRIAL_BUTTON = ".st-key-single_next_trial button"


def time_launch(browser: Browser, data_dir: Path, name: str) -> float:
    """Seconds from the command that starts the app until its start page is shown."""
    page = new_page(browser)
    timer = ScreenTimer(page)
    with running_app(data_dir) as (address, _):
        page.goto(address)
        # Wait for the page first: before it starts working, the app looks idle too.
        page.locator(".st-key-open_recordings_import").first.wait_for()
        seconds = timer.seconds_until_shown(START_PAGE, name)
        page.context.close()
    return seconds


def time_opening(page: Page, address: str, link: str, name: str) -> float:
    """Seconds from opening a dataset's link until its first figure is shown."""
    timer = ScreenTimer(page)
    page.goto(f"{address}/?{link}&ui=full")
    # Wait for the figure first: before it starts working, the app looks idle too.
    page.frame_locator(FIGURE).locator("#truescale-single .main-svg").first.wait_for()
    return timer.seconds_until_shown(FIGURE, name)


def time_next_trial(page: Page, name: str) -> float:
    """Seconds from clicking "next trial" until the new trial's figure is shown."""
    old_trial = page.locator(TRIAL).input_value()
    timer = ScreenTimer(page)
    page.locator(NEXT_TRIAL_BUTTON).filter(visible=True).click()
    seconds = timer.seconds_until_shown(FIGURE, name)
    if page.locator(TRIAL).input_value() == old_trial:
        raise RuntimeError("the app didn't move to the next trial")
    return seconds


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
    browser: Browser, dataset: Dataset, data_dir: Path, run: int
) -> tuple[float, float, float]:
    """One run in a newly started app: the seconds to open the dataset, the mean
    seconds to move to the next trial, and the highest memory use in GB."""
    name = f"{dataset.folder}, run {run}"
    with running_app(data_dir) as (address, process):
        # The first figure after a launch takes longer, because Python still has to load
        # the packages. A small built-in trial does that before the clock starts.
        page = new_page(browser)
        time_opening(page, address, "source=synthetic", "warm-up")
        page.context.close()

        page = new_page(browser)
        with memory_use(process) as memory:
            opening = time_opening(page, address, dataset.link, f"{name}, open")
        next_trial = [
            time_next_trial(page, f"{name}, next trial {click}")
            for click in range(1, NEXT_TRIALS + 1)
        ]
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
    in_app = [measure_app(browser, dataset, data_dir, run + 1) for run in range(runs)]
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
    shutil.rmtree(PICTURES, ignore_errors=True)  # remove the pictures of an earlier run
    PICTURES.mkdir(parents=True)
    with sync_playwright() as playwright:
        # To use an installed Chrome or Edge, set PAPER_CHROME to the program's path.
        browser = playwright.chromium.launch(
            executable_path=os.environ.get("PAPER_CHROME")
        )
        if args.only in (None, "launch"):
            # The first launch (run 0) isn't counted. It can take longer, because Python prepares
            # the app's code, which happens only once per installation.
            launches = [
                time_launch(browser, data_dir, f"launch, run {run}")
                for run in range(args.runs + 1)
            ]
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
