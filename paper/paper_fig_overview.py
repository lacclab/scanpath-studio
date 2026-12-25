"""Draw the manuscript's overview diagram: its five workflow parts (load, visualize,
summarize, annotate, export and share), with highlighting and the settings around them.

Produces ``fig_overview.pdf`` (into paper/figures, or $PAPER_FIGURES_DIR). The
trial panels are drawn by Scanpath Studio from the made-up readings and the
settings files in ``overview/``, so each can be opened in the app; the corpus
panels plot the example study's passages in ``figure1/texts``. Pass ``--inputs``
to write ``overview/`` again after changing the reading or a panel. The icons are
Phosphor's (MIT), read from the font file qtawesome ships.

Run from the repo root:
  uv run --with pymupdf --with matplotlib --with qtawesome python paper/paper_fig_overview.py
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any

import kaleido
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from matplotlib import font_manager
from matplotlib.axes import Axes
from matplotlib.lines import Line2D
from matplotlib.patches import FancyArrowPatch

import scanpath_studio as sps
from scanpath_studio import animation_export
from scanpath_studio.aggregation import MEASURES
from scanpath_studio.export import ExportOptions

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paper_fig_workflow as workflow

HERE = Path(__file__).resolve().parent
TEXTS_DIR = HERE / "figure1" / "texts"
INPUTS = HERE / "overview"

INK = "#111111"
MUTED = "#555555"
FRAME = "#777777"
BLUE = "#1f77b4"
RED = "#d1495b"
GREEN = "#3a7d44"
BLOCKS = "#d9d9d9"  # redacted words

# ---------------------------------------------------------------- inputs

# Made-up texts short enough to read in a panel, and made-up readings of them:
# (word number, where in the word from its left edge, duration in ms).
TEXTS = {
    "fox": ("The red fox", "ran home."),
    "bird": ("A small bird", "sang today."),
    "rain": ("Rain fell on", "my garden."),
    "lunch": ("We ate lunch", "outside."),
}
READINGS: dict[tuple[str, str], tuple[str, tuple[tuple[int, float, int], ...]]] = {
    ("P1", "Trial 1"): ("fox", (
        (1, 0.45, 180), (2, 0.45, 260), (3, 0.5, 340), (4, 0.4, 210), (5, 0.35, 380),
    )),
    ("P1", "Trial 2"): ("bird", (
        (2, 0.3, 300), (3, 0.6, 200), (2, 0.8, 160), (4, 0.5, 350), (5, 0.5, 240),
    )),
    ("P1", "Trial 3"): ("rain", (
        (1, 0.6, 250), (3, 0.5, 170), (5, 0.6, 390), (4, 0.4, 200),
    )),
    ("P1", "Trial 4"): ("lunch", (
        (1, 0.5, 200), (2, 0.5, 180), (3, 0.3, 280), (3, 0.9, 220), (4, 0.4, 360),
    )),
    ("P2", "Trial 1"): ("fox", (
        (1, 0.7, 240), (3, 0.3, 200), (2, 0.6, 150), (5, 0.55, 300),
    )),
}  # fmt: skip
TILED = ("Trial 1", "Trial 2", "Trial 3", "Trial 4")  # P1's, in the Tile panel
Y_OFFSET = (-7, 6, -4, 8, -5)  # px, so a line isn't ruler-straight
SACCADE_MS = 30
SAMPLE_MS = 4  # between two gaze samples
CHAR_W, LINE_BOX, FONT_PX = 19.0, 64.0, 31.5
LEFT, TOP = 400.0, 300.0  # the text's corner on the screen

TILE_W, TILE_H = 0.63, 0.41  # in, a panel
WINDOW_W = 12.3 * CHAR_W  # px of the screen a panel shows
WINDOW_H = WINDOW_W * TILE_H / TILE_W
NOTHING = {
    "show_fixations": False,
    "show_saccades": False,
    "show_raw_gaze": False,
    "show_heatmap": False,
    "show_words": False,
}


def _window(shift: float = 0.0, zoom: float = 1.0) -> dict[str, tuple[float, float]]:
    """The part of the screen a panel shows, moved up by ``shift`` px."""
    w, h = WINDOW_W / zoom, WINDOW_H / zoom
    x, y = LEFT - 6 - (w - WINDOW_W) / 2, TOP + LINE_BOX - h / 2 - shift
    return {"x_range": (x, x + w), "y_range": (y, y + h)}


TEXT_VIEW: dict[str, Any] = {
    **NOTHING,
    **_window(),
    "canvas_size": (2560, 1440),
    "fit_to_monitor": False,
    "illustration_label": "hide",
    "show_plot_frame": False,
    "show_fixation_colorbar": False,
    "show_heatmap_colorbar": False,
    "fixation_color": BLUE,
    "saccade_color": BLUE,
}
SCANPATH: dict[str, Any] = {
    **TEXT_VIEW,
    "show_fixations": True,
    "show_saccades": True,
    "saccade_width": 9.0,
    "marker_size_range": (36, 100),
    "marker_size_scale": "linear",
    "marker_duration_range": (150, 400),
}
PANELS: dict[str, dict[str, Any]] = {
    "scanpath": SCANPATH,
    "heatmap": {**TEXT_VIEW, "show_heatmap": True},
    "raw_gaze": {
        **TEXT_VIEW,
        "show_raw_gaze": True,
        "raw_gaze_color_mode": "One color",
        "raw_gaze_color": BLUE,
        "raw_gaze_marker_size": 12.0,
        "raw_gaze_opacity": 0.55,
    },
    "overlay": {**SCANPATH, "redact_text": True, "text_color": BLOCKS},
    "tile": {**SCANPATH, **_window(zoom=0.87), "saccade_width": 10.0, "marker_size_range": (50, 120),
             "redact_text": True, "text_color": BLOCKS},
    "replay": {**SCANPATH, **_window(-15)},
    "colors": {**SCANPATH, "fixation_color": "#e09f3e", "saccade_color": "#6a4c93"},
    "highlight": {
        **TEXT_VIEW,
        "highlight_column": "highlighted",
        "critical_span_style": "Mark text",
        "highlight_text_color": RED,
        "show_highlight_legend": False,
    },
    "markers": {**SCANPATH, "fixation_symbol": "diamond", "show_saccades": False,
                "redact_text": True, "text_color": BLOCKS},
    "stimulus": {**TEXT_VIEW, "background_color": "#fbf1d8", "text_color": "#5b3a1a"},
}  # fmt: skip
REPLAY_AT = 0.55  # s, the replay's moment in the figure


def reading_tables() -> tuple[pd.DataFrame, pd.DataFrame]:
    """The made-up texts and their readings, as Words and Fixations tables."""
    word_rows, fixation_rows = [], []
    for (participant, trial), (text_id, reading) in READINGS.items():
        ids = {"participant_id": participant, "trial_id": trial, "text_id": text_id}
        boxes = _word_boxes(TEXTS[text_id])
        for word_id, (word, line, x, y, width) in enumerate(boxes, start=1):
            word_rows.append(ids | {
                "word_id": word_id, "text": word, "line_idx": line, "x": x, "y": y,
                "width": width, "height": LINE_BOX, "stimulus_font_px": FONT_PX,
                "stimulus_font_family": "monospace", "highlighted": word == "fox",
            })  # fmt: skip
        start = 0
        for k, (word_id, where, duration) in enumerate(reading):
            _, _, x, y, width = boxes[word_id - 1]
            fixation_rows.append(ids | {
                "fixation_id": k + 1, "x": x + where * (width - CHAR_W),
                "y": y + LINE_BOX / 2 + Y_OFFSET[k], "duration_ms": duration,
                "timestamp_ms": start, "word_id": word_id,
            })  # fmt: skip
            start += duration + SACCADE_MS
    return pd.DataFrame(word_rows), pd.DataFrame(fixation_rows)


def _word_boxes(
    lines: tuple[str, ...],
) -> list[tuple[str, int, float, float, float]]:
    """Each word with its line number and its box's left, top and width."""
    boxes = []
    for line, text in enumerate(lines):
        x = LEFT
        for word in text.split():
            width = (len(word) + 1) * CHAR_W
            boxes.append((word, line + 1, x, TOP + line * LINE_BOX, width))
            x += width
    return boxes


def _first_reading(table: pd.DataFrame) -> pd.DataFrame:
    return table[table["participant_id"].eq("P1") & table["trial_id"].eq("Trial 1")]


def gaze_samples(fixations: pd.DataFrame) -> pd.DataFrame:
    """Made-up gaze samples behind the first reading's fixations: noise and a slow
    drift around each fixation, and a fast smooth jump to the next one."""
    rng = np.random.default_rng(7)
    reading = _first_reading(fixations)
    rows: list[tuple[int, float, float]] = []
    points = list(
        zip(
            reading["timestamp_ms"],
            reading["duration_ms"],
            reading["x"],
            reading["y"],
            strict=True,
        )
    )
    for k, (start, duration, x, y) in enumerate(points):
        times = np.arange(start, start + duration, SAMPLE_MS)
        drift = np.linspace(-2.0, 2.0, len(times))
        for t, d in zip(times, drift, strict=True):
            rows.append((int(t), x + d + rng.normal(0, 4.0), y + rng.normal(0, 5.0)))
        if k + 1 < len(points):
            end, _, x2, y2 = points[k + 1]
            for t in np.arange(start + duration, end, SAMPLE_MS):
                s = (t - start - duration) / (end - start - duration)
                s = s * s * (3 - 2 * s)
                rows.append((int(t), x + s * (x2 - x), y + s * (y2 - y)))
    table = pd.DataFrame(rows, columns=["timestamp_ms", "x", "y"]).round(1)
    table.insert(0, "trial_id", "Trial 1")
    table.insert(0, "participant_id", "P1")
    return table


def _settings_file(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    options: dict[str, Any],
    raw: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """The settings file the app writes for one trial drawn with ``options``:
    the export bundle's ``plot_config.json``."""
    only_settings = ExportOptions(
        include_png=False,
        include_svg=False,
        include_plot_config=True,
        include_fixations=False,
        include_measures=False,
    )
    with tempfile.TemporaryDirectory() as tmp:
        path = sps.export_bundle(
            words,
            fixations,
            Path(tmp) / "bundle.zip",
            options=only_settings,
            raw_gaze=raw,
            **options,
        )
        with zipfile.ZipFile(path) as bundle:
            (name,) = (n for n in bundle.namelist() if n.endswith("plot_config.json"))
            document = json.loads(bundle.read(name))
    document.pop("exported_at", None)
    document["app"]["version"] = sps.__release__
    return document


def _reading() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    words, fixations = sps.load_scanpath_data(
        INPUTS / "words.csv", INPUTS / "fixations.csv", keep_columns=["highlighted"]
    )
    return words, fixations, sps.load_raw_gaze(INPUTS / "gaze_samples.csv")


def write_inputs() -> None:
    settings = INPUTS / "settings"
    settings.mkdir(parents=True, exist_ok=True)
    words, fixations = reading_tables()
    tables = {
        "words": words,
        "fixations": fixations,
        "gaze_samples": gaze_samples(fixations),
    }
    for name, table in tables.items():
        table.to_csv(INPUTS / f"{name}.csv", index=False, lineterminator="\n")
    words, fixations, raw = _reading()
    words, fixations = _first_reading(words), _first_reading(fixations)
    for name, options in PANELS.items():
        document = _settings_file(words, fixations, options, raw)
        if name == "replay":
            document["mode"] = "replay"
            document["settings"]["fade_fixations"] = True
            document["settings"]["fade_opacity"] = 0.5
        if name == "overlay":
            document["mode"] = "comparison"
            document["selection"]["compared"] = [
                {
                    "participant_id": "P2",
                    "trial_id": "Trial 1",
                    "fixation_window": None,
                    "source": None,
                }
            ]
            document["settings"]["show_legend"] = False
            document["compare"] = [
                {
                    "fix_color": color,
                    "saccade_color": color,
                    "saccade_style": "Solid",
                    "saccade_width": options["saccade_width"],
                    "marker_size_range": list(options["marker_size_range"]),
                    "opacity": 0.8,
                }
                for color in (BLUE, RED)
            ]
        text = json.dumps(document, indent=1, sort_keys=True) + "\n"
        (settings / f"{name}.json").write_text(text, encoding="utf-8")


# --------------------------------------------------------------- renders


def _replay_frame(fig: go.Figure) -> go.Figure:
    """The app's replay at ``REPLAY_AT``, as its GIF and MP4 exports draw it."""
    still = animation_export._static_base(fig)
    for _, updates in animation_export._frame_updates(fig, [0], [REPLAY_AT * 1000]):
        for index, change in updates:
            still.data[index].update(change)
    return still


def _figures() -> dict[str, go.Figure]:
    words, fixations, raw = _reading()
    figs = {
        name: sps.figure_from_settings(
            words, fixations, INPUTS / "settings" / f"{name}.json", raw_gaze=raw
        )
        for name in PANELS
    }
    figs["replay"] = _replay_frame(figs["replay"])
    # The same settings file, applied to each of the reader's trials.
    tile = INPUTS / "settings" / "tile.json"
    for trial in TILED:
        figs[f"tile {trial}"] = sps.figure_from_settings(
            words, fixations, tile, participant="P1", trial=trial
        )
    del figs["tile"]
    return figs


def _render(workdir: Path) -> dict[str, workflow.View]:
    """Each figure as a vector PDF, on a page its own size."""
    import pymupdf

    carlito, _ = workflow._carlito()
    mono = Path(font_manager.findfont("DejaVu Sans Mono", fallback_to_default=False))
    views = {}
    for name, fig in _figures().items():
        family, font = "Carlito", carlito
        if "monospace" in fig.layout.font.family:
            family, font = "DejaVu Sans Mono", mono
            fig.update_layout(font_family=family)
            fig.update_traces(textfont_family=family, selector={"type": "scatter"})
        with animation_export.KALEIDO_LOCK:
            data = kaleido.calc_fig_sync(
                fig,
                opts={"format": "pdf", "width": fig.layout.width,
                      "height": fig.layout.height},
                kopts={"path": animation_export.chromium_browser_path(),
                       "page_generator": workflow._panel_page(
                           family, font, marginless=True)},
            )  # fmt: skip
        pdf = workdir / f"{name}.pdf"
        pdf.write_bytes(data)
        with pymupdf.open(pdf) as doc:
            x0, y0, x1, y1 = doc[0].rect
        if name == "replay":  # leave out the room the app keeps for its buttons
            y0 = y1 - (x1 - x0) / views["scanpath"].aspect
        views[name] = workflow.View(pdf, (x0, y0, x1, y1))
    return views


# --------------------------------------------------------------- drawing

WIDTH = workflow.WIDTH
EDGE = 0.01  # in, so a frame at the page's edge keeps its full line
SIDE_W = 1.3  # in, Load; and Export and share
GAP = 0.23  # in, between blocks, where the arrows are
MID_X = EDGE + SIDE_W + GAP
MID_W = WIDTH - 2 * EDGE - 2 * SIDE_W - 2 * GAP
RIGHT_X = MID_X + MID_W + GAP
MID = MID_X + MID_W / 2
BAR_H = 0.36  # in, Filter and annotate trials; and Settings
CLOUD_H = 2.86  # in
CUSTOM_H = 0.88  # in
CLOUD_Y = EDGE + BAR_H + GAP
CLOUD_MID = CLOUD_Y + 1.43  # in, the widest lobes and the arrows beside them
CUSTOM_Y = CLOUD_Y + CLOUD_H + GAP
SETTINGS_Y = CUSTOM_Y + CUSTOM_H + GAP
HEIGHT = SETTINGS_Y + BAR_H + EDGE

TITLE = 10.0  # pt
LABEL = 8.5
DETAIL = 7.5
CUSTOM_W = 0.55  # in, a panel in Highlight and customize
TILE_LABEL_H = 0.17  # in, a panel's name under it


class _Page(workflow._Canvas):
    """The workflow figure's canvas, with the diagram's frames and arrows."""

    def frame(self, x: float, top: float, w: float, h: float) -> None:
        self.box((x, top, w, h), fc="none", ec=FRAME, lw=0.6)

    def title(self, x: float, y: float, s: str, **kw: object) -> float:
        """A block's name centered on ``y``; returns its width."""
        return self.width(self.line(x, y, s, TITLE, weight="bold", color=INK, **kw))

    def join(
        self, start: tuple[float, float], end: tuple[float, float], style: str = "-|>"
    ) -> None:
        self.fig.add_artist(
            FancyArrowPatch(
                self.xy(*start), self.xy(*end), transform=self.fig.transFigure,
                arrowstyle=style, mutation_scale=6.5, lw=0.7, color=INK,
                shrinkA=0, shrinkB=0,
            )
        )  # fmt: skip

    def cloud(self, lobes: tuple[tuple[float, float, float], ...]) -> None:
        """The outline around overlapping circles (x, y, radius), in inches. The
        first one only fills the middle, so no inner edge shows."""
        for x, y, radius in lobes[1:]:
            angle = np.linspace(0, 2 * np.pi, 721)
            px, py = x + radius * np.cos(angle), y + radius * np.sin(angle)
            hidden = np.zeros(len(angle), dtype=bool)
            for other in lobes:
                if other != (x, y, radius):
                    hidden |= np.hypot(px - other[0], py - other[1]) < other[2]
            px, py = np.where(hidden, np.nan, px), np.where(hidden, np.nan, py)
            self.fig.add_artist(
                Line2D(px / WIDTH, 1 - py / self.height, color=FRAME, lw=0.6,
                       transform=self.fig.transFigure)
            )  # fmt: skip

    def axes(self, x: float, top: float) -> Axes:
        """A panel's plot area, with its left and bottom axis lines alone."""
        rect = ((x + 0.07) / WIDTH, 1 - (top + TILE_H - 0.06) / self.height,
                (TILE_W - 0.12) / WIDTH, (TILE_H - 0.11) / self.height)  # fmt: skip
        axes = self.fig.add_axes(rect)
        axes.set(xticks=[], yticks=[], facecolor="none")
        axes.spines[["top", "right"]].set_visible(False)
        axes.spines[["left", "bottom"]].set(color=INK, linewidth=0.5)
        return axes


def _tile(
    page: _Page,
    at: tuple[float, float],
    name: str,
    view: workflow.View | None = None,
    *,
    w: float = TILE_W,
) -> None:
    """A framed panel with its name under it."""
    x, top = at
    h = w * TILE_H / TILE_W
    if view:
        page.view((x, top, w, h), view)
    else:
        page.box((x, top, w, h), fc="none", ec="#b5b5b5", lw=0.5)
    page.line(x + w / 2, top + h + TILE_LABEL_H / 2 + 0.01, name, LABEL,
              color=INK, ha="center")  # fmt: skip


def _row(names: int, gap: float) -> list[float]:
    """The left edges of ``names`` panels centered under the cloud's middle."""
    width = names * TILE_W + (names - 1) * gap
    return [MID - width / 2 + k * (TILE_W + gap) for k in range(names)]


def _over_time(axes: Axes) -> None:
    raw = pd.read_csv(INPUTS / "gaze_samples.csv")
    axes.plot(raw["timestamp_ms"], raw["x"], color=BLUE, lw=0.8)


def _corpus_axes(page: _Page, xs: list[float], top: float) -> None:
    """Mean reading time ±1 SD across the example study's readers: by text, along
    the first words of one text, and by reader group."""
    words = pd.read_csv(TEXTS_DIR / "words.csv")
    time = MEASURES["tfd"].column
    text, word, group = (page.axes(x, top) for x in xs)
    style = {"color": GREEN, "fmt": "o", "ms": 2.6, "lw": 0.8, "capsize": 0}
    reader = words.groupby(["text_id", "participant_id"])[time].mean()
    stats = reader.groupby("text_id").agg(["mean", "std"])
    rows = np.arange(len(stats))[::-1]
    text.errorbar(stats["mean"], rows, xerr=stats["std"], **style)
    text.set_ylim(-0.6, len(stats) - 0.4)
    along = words[words["text_id"].eq("Text 3") & words["word_id"].le(12)]
    stats = along.groupby("word_id")[time].agg(["mean", "std"])
    low = (stats["mean"] - stats["std"]).clip(lower=0)
    word.fill_between(stats.index, low, stats["mean"] + stats["std"], color=GREEN,
                      alpha=0.2, lw=0)  # fmt: skip
    word.plot(stats.index, stats["mean"], color=GREEN, lw=0.8)
    reader = words.groupby(["reader_group", "participant_id"])[time].mean()
    stats = reader.groupby("reader_group").agg(["mean", "std"])
    for k, (_, row) in enumerate(stats.iterrows()):
        color = {"color": (GREEN, RED)[k]}
        group.errorbar([k], [row["mean"]], yerr=[row["std"]], **(style | color))
    group.set_xlim(-0.7, 1.7)


def _visualize(page: _Page, views: dict[str, workflow.View]) -> None:
    top = CLOUD_Y
    side = 0.68
    page.cloud((
        (MID, top + 1.4, 0.9),
        (MID, top + 0.62, 0.62),
        (MID - 0.71, top + 0.93, 0.74), (MID + 0.71, top + 0.93, 0.74),
        (MID_X + side, CLOUD_MID, side), (MID_X + MID_W - side, CLOUD_MID, side),
        (MID - 0.73, top + 2.1, 0.72), (MID + 0.73, top + 2.1, 0.72),
        (MID, top + CLOUD_H - 0.62, 0.62),
    ))  # fmt: skip
    page.title(MID, top + 0.24, "2  Visualize", ha="center")
    y, pitch = top + 0.44, TILE_H + TILE_LABEL_H + 0.09
    for x, (name, label) in zip(_row(3, 0.16), (
        ("raw_gaze", "Raw gaze"), ("scanpath", "Scanpath"), ("heatmap", "Heatmap"),
    ), strict=True):  # fmt: skip
        _tile(page, (x, y), label, views[name])
    y += pitch
    over_time, replay, overlay, tile = _row(4, 0.09)
    _tile(page, (over_time, y), "Over time")
    _over_time(page.axes(over_time, y))
    _tile(page, (replay, y), "Replay", views["replay"])
    _slider(page, replay, y + TILE_H - 0.055)
    _tile(page, (overlay, y), "Overlay", views["overlay"])
    _tiled_trials(page, tile, y, [views[f"tile {trial}"] for trial in TILED])
    y += pitch + 0.09
    page.title(MID, y, "3  Summarize", ha="center")
    y += 0.17
    xs = _row(3, 0.16)
    for x, label in zip(xs, ("By text", "By word", "By group"), strict=True):
        _tile(page, (x, y), label)
    _corpus_axes(page, xs, y)


def _tiled_trials(
    page: _Page, x: float, top: float, views: list[workflow.View]
) -> None:
    """Four trials of one reader, two by two in one panel."""
    w, h = TILE_W / 2, TILE_H / 2
    for k, view in enumerate(views):
        page.view((x + k % 2 * w, top + k // 2 * h, w, h), view)
    _tile(page, (x, top), "Tile")


def _slider(page: _Page, x: float, y: float) -> None:
    """The replay's play button and slider, under the text."""
    total = pd.read_csv(INPUTS / "gaze_samples.csv")["timestamp_ms"].max() / 1000
    left, right = x + 0.13, x + TILE_W - 0.06
    now = left + (right - left) * REPLAY_AT / total
    for x0, x1, color in ((left, right, "#c4c4c4"), (left, now, INK)):
        ends = zip(page.xy(x0, y), page.xy(x1, y), strict=True)
        page.fig.add_artist(Line2D(*ends, color=color, lw=1.0, zorder=3,
                                   transform=page.fig.transFigure))  # fmt: skip
    px, py = page.xy(x + 0.07, y)
    page.fig.add_artist(Line2D([px], [py], marker=">", ms=2.8, color=INK, mew=0,
                               transform=page.fig.transFigure))  # fmt: skip


def _customize(page: _Page, views: dict[str, workflow.View]) -> None:
    page.frame(MID_X, CUSTOM_Y, MID_W, CUSTOM_H)
    page.title(MID, CUSTOM_Y + 0.15, "Highlight and customize", ha="center")
    y = CUSTOM_Y + 0.29
    gap = (MID_W - 5 * CUSTOM_W) / 6
    for k, (name, label) in enumerate((
        ("highlight", "Highlight"), ("colors", "Colors"), ("markers", "Markers"),
        ("", "Legend"), ("stimulus", "Stimulus"),
    )):  # fmt: skip
        x = MID_X + gap + k * (CUSTOM_W + gap)
        _tile(page, (x, y), label, views.get(name), w=CUSTOM_W)
        if not name:
            page.line(x + CUSTOM_W / 2, y + 0.075, "Title", 6.5, weight="bold",
                      color=INK, ha="center")  # fmt: skip
            for row, color in ((0.18, BLUE), (0.28, RED)):
                page.line(x + 0.05, y + row, "●", 6.5, color=color)
                page.line(x + 0.14, y + row, f"Reader {1 + (color == RED)}", 6.5,
                          color=INK)  # fmt: skip


def _annotate(page: _Page) -> None:
    w = RIGHT_X + SIDE_W - MID_X
    page.frame(MID_X, EDGE, w, BAR_H)
    y = EDGE + BAR_H / 2
    start = (
        MID_X
        + 0.12
        + page.title(MID_X + 0.12, y, "4  Filter and annotate trials")
        + 0.2
    )
    items = (("funnel", "Filter"), ("star", "Star"), ("tag", "Tag"),
             ("note-pencil", "Note"))  # fmt: skip
    step = (MID_X + w - start) / len(items)
    for k, (icon, label) in enumerate(items):
        page.icon(start + k * step + 0.1, y, icon, 13)
        page.line(start + k * step + 0.24, y, label, LABEL, color=INK)


def _side(
    page: _Page,
    x: float,
    top: float,
    title: str,
    items: tuple[tuple[str, str, tuple[str, ...]], ...],
) -> None:
    """A side block: each item's icon and name, and what it covers in the paper."""
    bottom = CUSTOM_Y + CUSTOM_H
    page.frame(x, top, SIDE_W, bottom - top)
    page.title(x + 0.09, top + 0.19, title)
    line_h = 0.135
    used = sum(0.17 + line_h * len(details) for *_, details in items)
    space = (bottom - top - 0.36 - used) / len(items)
    y = top + 0.36 + space / 2
    for icon, label, details in items:
        page.icon(x + 0.2, y + 0.08, icon, 14)
        page.line(x + 0.38, y + 0.08, label, LABEL, color=INK)
        y += 0.17
        for detail in details:
            page.line(x + 0.38, y + line_h / 2, detail, DETAIL, color=MUTED)
            y += line_h
        y += space


def overview_fig(views: dict[str, workflow.View], out: Path) -> None:
    plt.switch_backend("Agg")
    plt.rcParams.update({"pdf.fonttype": 42, "text.hinting": "none", "figure.dpi": 200})
    page = _Page(HEIGHT)
    _annotate(page)
    _side(page, EDGE, EDGE, "1  Load", (
        ("eye", "Eye-tracking data", ("gaze samples", "fixations", "areas of interest")),
        ("user", "Metadata", ("participants", "trials", "texts")),
        ("sliders-horizontal", "Setup file", ("column names", "screen and font")),
        ("database", "Public datasets", ("dataset library",)),
    ))  # fmt: skip
    _visualize(page, views)
    _customize(page, views)
    _side(page, RIGHT_X, CLOUD_Y, "5  Export and share", (
        ("image", "Figures", ("PDF, SVG, PNG,", "HTML", "many trials at once")),
        ("film-strip", "Replays", ("MP4, GIF, HTML",)),
        ("link", "Links and code", ("settings file", "Python", "command line")),
    ))  # fmt: skip
    page.frame(EDGE, SETTINGS_Y, WIDTH - 2 * EDGE, BAR_H)
    y = SETTINGS_Y + BAR_H / 2
    w = page.title(1.75, y, "Settings")
    page.line(1.75 + w + 0.15, y, "Save and import them to reproduce a figure", LABEL,
              color=INK)  # fmt: skip
    _arrows(page)
    page.save(out)


def _arrows(page: _Page) -> None:
    pad = 0.035
    right = RIGHT_X + SIDE_W / 2
    middle = CLOUD_MID
    page.join((MID_X - GAP + pad, middle), (MID_X - pad, middle))
    page.join((RIGHT_X - GAP + pad, middle), (RIGHT_X - pad, middle))
    for x in (MID, right):
        page.join((x, CLOUD_Y - GAP + pad), (x, CLOUD_Y - pad))
    page.join((MID, CUSTOM_Y - pad), (MID, CUSTOM_Y - GAP + pad))
    for x in (EDGE + SIDE_W / 2, MID, right):
        page.join((x, SETTINGS_Y - pad), (x, SETTINGS_Y - GAP + pad), "<|-|>")


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--inputs", action="store_true", help="write overview/ first")
    if parser.parse_args().inputs:
        write_inputs()
    out = workflow._figures_dir() / "fig_overview.pdf"
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        overview_fig(_render(Path(tmp)), out)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
