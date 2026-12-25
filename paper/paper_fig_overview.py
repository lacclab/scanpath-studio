"""Draw the manuscript's overview figure: the five parts of the workflow, in
the paper's order, each shown on the same made-up reading.

(a) data loading, (b) visualization, (c) reading measures and text properties,
(d) trial annotation, (e) exporting and sharing. The tables in (a) are the first
rows of the files the plots in (b) are drawn from.

Produces ``fig_overview.pdf`` (into paper/figures, or $PAPER_FIGURES_DIR). Every
plot is drawn by Scanpath Studio from the tables in ``figure1/`` and the settings
files and recipes in ``overview/``, so each can be opened in the app. Pass
``--inputs`` to write ``overview/`` again after changing them.

Run from the repo root:
  uv run --with pymupdf --with matplotlib python paper/paper_fig_overview.py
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
from matplotlib.font_manager import FontProperties
from matplotlib.lines import Line2D

import scanpath_studio as sps
from scanpath_studio import animation_export
from scanpath_studio.corpus_figures import CORRELATION_ANNOTATION
from scanpath_studio.export import ExportOptions

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paper_fig_workflow as workflow

HERE = Path(__file__).resolve().parent
SENTENCE_DIR = HERE / "figure1" / "sentence"
TEXTS_DIR = HERE / "figure1" / "texts"
INPUTS = HERE / "overview"

INK = "#111111"
MUTED = "#555555"
BLUE = "#1f77b4"
RED = "#e45756"
SANS = "Carlito, Calibri, DejaVu Sans"

# ---------------------------------------------------------------- inputs

SAMPLE_MS = 4  # between two gaze samples
READER = "p04"  # the example study's reader whose trials are tiled

# The part of the screen the sentence fills, and the panels' shape.
SENTENCE_X = (357.0, 930.0)
SENTENCE_Y = (174.0, 307.0)
NOTHING = {
    "show_fixations": False,
    "show_saccades": False,
    "show_raw_gaze": False,
    "show_heatmap": False,
    "show_words": False,
}
TEXT_VIEW: dict[str, Any] = {
    **NOTHING,
    "canvas_size": (2560, 1440),
    "fit_to_monitor": False,
    "x_range": SENTENCE_X,
    "y_range": SENTENCE_Y,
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
    "saccade_width": 2.0,
    "fixation_opacity": 0.75,
    "marker_size_range": (10, 40),
    "marker_size_scale": "linear",
    "marker_duration_range": (100, 400),
}
PANELS: dict[str, dict[str, Any]] = {
    "raw_gaze": {
        **TEXT_VIEW,
        "show_raw_gaze": True,
        "raw_gaze_color_mode": "One color",
        "raw_gaze_color": BLUE,
        "raw_gaze_marker_size": 6.0,
        "raw_gaze_opacity": 0.6,
    },
    "over_time": {
        **NOTHING,
        "show_raw_gaze": True,
        "raw_gaze_color_mode": "One color",
        "raw_gaze_color": BLUE,
        "raw_gaze_marker_size": 5.0,
        "canvas_size": (1600, 440),
        "x_field": "@elapsed_seconds",
        "y_field": "x",
        "x_axis_title": "",
        "x_tick_step": 1,
        "x_tick_suffix": " s",
        "chart_x_range": (-0.05, 3.05),
        "y_axis_title": "Horizontal position (px)",
        "y_axis_title_position": "above",
        "y_tick_step": 200,
        "base_font_size": 60,
        "font_family": SANS,
        "font_color": INK,
        "illustration_label": "hide",
    },
    "fixations": SCANPATH,
    "heatmap": {**TEXT_VIEW, "show_heatmap": True},
    "replay": SCANPATH,
    "overlay": {
        **SCANPATH,
        "redact_text": True,
        "text_color": "#dcdcdc",
        "fixation_opacity": 0.9,
    },
    "highlight": {
        **SCANPATH,
        "fixation_color": "#b9c6d3",
        "saccade_color": "#c9d2db",
        "highlight_column": "total_skip_flag",
        "critical_span_style": "Mark text",
        "highlight_text_color": "#c44e00",
        "show_highlight_legend": False,
    },
}
REPLAY_AT = 1.5  # s, the replay's moment in the figure

# The example study's trials drawn small, side by side, with the words as blocks.
TILED = ("maps", "bees", "ferry")
PASSAGE: dict[str, Any] = {
    **SCANPATH,
    "x_range": (225.0, 1665.0),
    "y_range": (235.0, 565.0),
    "redact_text": True,
    "text_color": "#dcdcdc",
    "marker_size_range": (14, 44),
    "saccade_width": 4.0,
}
# The annotated trial: the first tiled one, its fixations moved down more and more
# from the first line to the last, as a slipping calibration would.
DRIFTED = "maps"
DRIFT_PX = (14.0, 46.0)  # on the first and last line
DRIFT_Y = (235.0, 600.0)


def gaze_samples(fixations: pd.DataFrame) -> pd.DataFrame:
    """Made-up gaze samples behind the first reading's fixations: noise and a slow
    drift around each fixation, and a fast smooth jump to the next one."""
    rng = np.random.default_rng(7)
    reading = fixations[fixations["participant_id"].eq("P1")]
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
            rows.append((int(t), x + d + rng.normal(0, 2.0), y + rng.normal(0, 2.4)))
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


def drifted(fixations: pd.DataFrame) -> pd.DataFrame:
    """The annotated trial's fixations, moved down by ``DRIFT_PX``."""
    trial = _one_trial(fixations, DRIFTED).copy()
    low, high = trial["y"].min(), trial["y"].max()
    trial["y"] += np.interp(trial["y"], (low, high), DRIFT_PX).round(1)
    return trial


def _one_trial(table: pd.DataFrame, trial: str) -> pd.DataFrame:
    return table[table["participant_id"].eq(READER) & table["trial_id"].eq(trial)]


def interest_areas(words: pd.DataFrame, fixations: pd.DataFrame) -> pd.DataFrame:
    """``words`` with each reading's fixation count and total duration per word."""
    keys = ["participant_id", "trial_id", "word_id"]
    durations = fixations.groupby(keys)["duration_ms"]
    measures = pd.DataFrame(
        {
            "n_fixations": durations.count(),
            "total_fixation_duration_ms": durations.sum(),
        }
    ).reset_index()
    merged = words.merge(measures, on=keys, how="left")
    columns = ["n_fixations", "total_fixation_duration_ms"]
    merged[columns] = merged[columns].fillna(0).astype(int)
    return merged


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


def _sentence() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    words, fixations = sps.load_scanpath_data(
        INPUTS / "words.csv", SENTENCE_DIR / "fixations.csv"
    )
    return words, fixations, sps.load_raw_gaze(INPUTS / "gaze_samples.csv")


def _texts() -> tuple[pd.DataFrame, pd.DataFrame]:
    words, fixations = sps.load_scanpath_data(
        TEXTS_DIR / "words.csv", TEXTS_DIR / "fixations.csv"
    )
    return words, fixations


def _write_json(path: Path, document: dict[str, Any]) -> None:
    text = json.dumps(document, indent=1, sort_keys=True) + "\n"
    path.write_text(text, encoding="utf-8")


def write_inputs() -> None:
    settings = INPUTS / "settings"
    settings.mkdir(parents=True, exist_ok=True)
    fixations = pd.read_csv(SENTENCE_DIR / "fixations.csv")
    for name, table in (
        ("gaze_samples", gaze_samples(fixations)),
        ("words", interest_areas(pd.read_csv(SENTENCE_DIR / "words.csv"), fixations)),
        ("drifted_fixations", drifted(pd.read_csv(TEXTS_DIR / "fixations.csv"))),
    ):
        table.to_csv(INPUTS / f"{name}.csv", index=False, lineterminator="\n")
    words, fixations, raw = _sentence()
    first = words["participant_id"].eq("P1"), fixations["participant_id"].eq("P1")
    for name, options in PANELS.items():
        document = _settings_file(words[first[0]], fixations[first[1]], options, raw)
        if name == "replay":
            document["mode"] = "replay"
            document["settings"]["fade_fixations"] = True
            document["settings"]["fade_opacity"] = 0.45
        if name == "overlay":
            document["mode"] = "comparison"
            document["selection"]["compared"] = [
                {
                    "participant_id": "P2",
                    "trial_id": "Trial 2",
                    "fixation_window": None,
                    "source": None,
                }
            ]
            document["figure_text"]["labels"] = ["Trial 1", "Trial 2"]
            document["settings"]["show_legend"] = False
        _write_json(settings / f"{name}.json", document)
    words, fixations = _texts()
    for trial in TILED:
        document = _settings_file(
            _one_trial(words, trial), _one_trial(fixations, trial), PASSAGE
        )
        _write_json(settings / f"trial_{trial}.json", document)
    slipped = sps.load_scanpath_data(None, INPUTS / "drifted_fixations.csv").fixations
    options = {**PASSAGE, "y_range": DRIFT_Y}
    document = _settings_file(_one_trial(words, DRIFTED), slipped, options)
    _write_json(settings / "drifted.json", document)


# --------------------------------------------------------------- renders


def _replay_frame(fig: go.Figure) -> go.Figure:
    """The app's replay at ``REPLAY_AT``, as its GIF and MP4 exports draw it."""
    still = animation_export._static_base(fig)
    for _, updates in animation_export._frame_updates(fig, [0], [REPLAY_AT * 1000]):
        for index, change in updates:
            still.data[index].update(change)
    return still


def _figures() -> dict[str, go.Figure]:
    words, fixations, raw = _sentence()
    figs = {
        name: sps.figure_from_settings(
            words, fixations, INPUTS / "settings" / f"{name}.json", raw_gaze=raw
        )
        for name in PANELS
    }
    figs["replay"] = _replay_frame(figs["replay"])
    words, fixations = _texts()
    slipped = sps.load_scanpath_data(None, INPUTS / "drifted_fixations.csv").fixations
    for name in (*(f"trial_{trial}" for trial in TILED), "drifted"):
        figs[name] = sps.figure_from_settings(
            words,
            slipped if name == "drifted" else fixations,
            INPUTS / "settings" / f"{name}.json",
        )
    for name in ("by_group", "by_length"):
        recipe = INPUTS / "recipes" / f"{name}.json"
        table = sps.run_analysis_recipe(recipe, words, fixations)
        figs[name] = sps.plot_analysis_recipe(recipe, table)
    # As in the paper's corpus figure: the words alone, without the fitted line.
    chart = figs["by_length"]
    chart.data = tuple(t for t in chart.data if t.mode == "markers")
    chart.layout.annotations = tuple(
        a for a in chart.layout.annotations if a.name != CORRELATION_ANNOTATION
    )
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
            y0 = y1 - (x1 - x0) / views["fixations"].aspect
        views[name] = workflow.View(pdf, (x0, y0, x1, y1))
    return views


# --------------------------------------------------------------- drawing

WIDTH = workflow.WIDTH
LEFT_W, RIGHT_W = 1.25, 1.42  # in, the outer columns
GUTTER = 0.21  # in, between columns
MID_X = LEFT_W + GUTTER
RIGHT_X = WIDTH - RIGHT_W
MID_W = RIGHT_X - GUTTER - MID_X
TILE_GAP = 0.17  # in, between two panels in a row
TILE_W = (MID_W - TILE_GAP) / 2
HEAD_H = 0.25  # in, a part's heading, down to where its content starts
LABEL_H = 0.155  # in, a panel's label above it
ROW_GAP = 0.09  # in, between two rows of panels
LINE_H = 0.128  # in, a table row
TABLE_GAP = 0.155  # in, between two tables

TOP = 0.02  # in, above the headings
PART_GAP = 0.2  # in, between two parts in a column
HEIGHT = 4.5  # in

LABEL = 8.0  # pt
BODY = 7.5  # pt


class _Page(workflow._Canvas):
    """The workflow figure's canvas, with unframed panels."""

    def rule(self, x: float, y: float, w: float, lw: float, color: str = INK) -> None:
        ends = zip(self.xy(x, y), self.xy(x + w, y), strict=True)
        self.fig.add_artist(
            Line2D(*ends, transform=self.fig.transFigure, color=color, lw=lw)
        )

    def heading(self, x: float, top: float, w: float, s: str) -> float:
        """A part's letter and name over a rule; returns the y below it."""
        letter, name = s.split(" ", 1)
        y = top + 0.075
        mark = self.line(x, y, letter, 9, weight="bold", color=INK)
        self.line(x + self.width(mark) + 0.05, y, name, 9, weight="bold", color=INK)
        self.rule(x, top + 0.175, w, 0.7)
        return top + HEAD_H

    def table(
        self,
        top: float,
        title: str,
        header: tuple[str, ...],
        rows: list[tuple[str, ...]],
        stops: tuple[tuple[float, str], ...],
    ) -> float:
        """A small table in the left column: title, column names over a hairline, first rows."""
        y = top + LINE_H / 2
        self.line(0, y, title, LABEL, weight="bold", color=INK)
        y += LINE_H + 0.012
        for cell, (at, align) in zip(header, stops, strict=True):
            self.line(at, y, cell, BODY - 0.5, color=MUTED, ha=align)
        self.rule(0, y + LINE_H / 2 + 0.003, LEFT_W, 0.35, "#888888")
        y += 0.012
        for row in rows:
            y += LINE_H
            for cell, (at, align) in zip(row, stops, strict=True):
                self.line(at, y, cell, BODY, color=INK, ha=align)
        return y + LINE_H / 2

    def save(self, out: Path) -> None:
        import pymupdf

        self.fig.savefig(out, metadata={"CreationDate": None}, transparent=True)
        plt.close(self.fig)
        with pymupdf.open(out) as doc:
            for (x, top, w, h), view in self.slots:
                target = pymupdf.Rect(x * 72, top * 72, (x + w) * 72, (top + h) * 72)
                with pymupdf.open(view.pdf) as src:
                    clip = pymupdf.Rect(view.clip)
                    doc[0].show_pdf_page(target, src, 0, clip=clip, overlay=False)
            doc.save(out.with_suffix(".tmp.pdf"), garbage=4, deflate=True)
        out.with_suffix(".tmp.pdf").replace(out)


def _load(page: _Page, top: float) -> float:
    fixations = pd.read_csv(SENTENCE_DIR / "fixations.csv").head(4)
    samples = pd.read_csv(INPUTS / "gaze_samples.csv").head(4)
    words = pd.read_csv(INPUTS / "words.csv").head(4)
    readers = pd.read_csv(TEXTS_DIR / "words.csv").drop_duplicates("participant_id")
    y = page.heading(0, top, LEFT_W, "(a) Data loading")
    y = page.table(
        y, "Gaze samples", ("time (ms)", "x", "y"),
        [(f"{r.timestamp_ms}", f"{r.x:.1f}", f"{r.y:.1f}") for r in samples.itertuples()],
        ((0.42, "right"), (0.88, "right"), (LEFT_W, "right")),
    )  # fmt: skip
    y = page.table(
        y + TABLE_GAP, "Fixations", ("x", "y", "duration (ms)"),
        [(f"{r.x:.1f}", f"{r.y:.1f}", f"{r.duration_ms}") for r in fixations.itertuples()],
        ((0.27, "right"), (0.62, "right"), (LEFT_W, "right")),
    )  # fmt: skip
    y = page.table(
        y + TABLE_GAP, "Areas of interest", ("word", "x", "total time (ms)"),
        [(r.text, f"{r.x:.0f}", f"{r.total_fixation_duration_ms}") for r in words.itertuples()],
        ((0, "left"), (0.6, "right"), (LEFT_W, "right")),
    )  # fmt: skip
    y = page.table(
        y + TABLE_GAP, "Metadata", ("participant", "group"),
        [(r.participant_id, r.reader_group) for r in readers.iloc[[0, 1, 3, 5]].itertuples()],
        ((0, "left"), (0.68, "left")),
    )  # fmt: skip
    y += TABLE_GAP + LINE_H / 2
    page.line(0, y, "Public datasets", LABEL, weight="bold", color=INK)
    for line in ("PoTeC, OneStop and others,", "from the dataset library"):
        y += LINE_H
        page.line(0, y, line, BODY, color=INK)
    return y + LINE_H / 2


def _label(page: _Page, x: float, top: float, label: str) -> None:
    """A panel's name, and after a colon what it shows here, in grey."""
    name, _, detail = label.partition(": ")
    y = top + LABEL_H / 2 - 0.01
    bold = page.line(x, y, name, LABEL, weight="bold", color=INK)
    if detail:
        page.line(x + page.width(bold) + 0.05, y, detail, BODY, color=MUTED)


def _panel(
    page: _Page, view: workflow.View, x: float, top: float, w: float, *, label: str = ""
) -> float:
    """A labelled panel; returns the y under it."""
    if label:
        _label(page, x, top, label)
        top += LABEL_H
    h = w / view.aspect
    page.view((x, top, w, h), view)
    return top + h


def _visualization(page: _Page, views: dict[str, workflow.View], top: float) -> float:
    left, right = MID_X, MID_X + TILE_W + TILE_GAP
    top = page.heading(MID_X, top, MID_W, "(b) Visualization")
    y = _panel(page, views["raw_gaze"], left, top, TILE_W, label="Raw gaze")
    y = _panel(page, views["fixations"], left, y + ROW_GAP, TILE_W, label="Fixations")
    chart = views["over_time"]
    chart_h = TILE_W / chart.aspect
    _label(page, right, top, "Gaze over time")
    page.view((right, y - chart_h, TILE_W, chart_h), chart)
    for (name, label), (name_2, label_2) in (
        (("heatmap", "Heatmap"), ("replay", "Replay: at 1.5 s")),
        (
            ("overlay", "Trials overlaid: two readers"),
            ("highlight", "Highlighting: words never fixated"),
        ),
    ):
        row = y + ROW_GAP
        _panel(page, views[name_2], right, row, TILE_W, label=label_2)
        y = _panel(page, views[name], left, row, TILE_W, label=label)
    y += ROW_GAP
    gap = 0.1
    tile_w = (MID_W - gap * (len(TILED) - 1)) / len(TILED)
    _label(page, left, y, "Trials side by side: one reader, three texts")
    for k, trial in enumerate(TILED):
        bottom = _panel(page, views[f"trial_{trial}"], left + k * (tile_w + gap),
                        y + LABEL_H, tile_w)  # fmt: skip
    return bottom


def _summaries(page: _Page, views: dict[str, workflow.View], top: float) -> float:
    y = page.heading(MID_X, top, MID_W, "(c) Reading measures and text properties")
    _panel(page, views["by_length"], MID_X + TILE_W + TILE_GAP, y, TILE_W,
           label="By word length")  # fmt: skip
    return _panel(page, views["by_group"], MID_X, y, TILE_W, label="By word and group")


STAR = "\u2605"  # Carlito has no star


def _entries(
    page: _Page, top: float, entries: tuple[tuple[str, str], ...], stop: float
) -> float:
    """Name and value, one to a line; an empty name continues the line above."""
    y = top + LINE_H / 2
    for name, value in entries:
        page.line(RIGHT_X, y, name, BODY, color=MUTED)
        star = {"fontproperties": FontProperties(family="DejaVu Sans")}
        page.line(RIGHT_X + stop, y, value, BODY, color=INK,
                  **(star if value == STAR else {}))  # fmt: skip
        y += LINE_H
    return y - LINE_H / 2


def _annotation(page: _Page, views: dict[str, workflow.View], top: float) -> float:
    y = page.heading(RIGHT_X, top, RIGHT_W, "(d) Trial annotation")
    y = _panel(page, views["drifted"], RIGHT_X, y + 0.02, RIGHT_W) + 0.06
    return _entries(
        page, y,
        (("star", STAR), ("tags", "drift, recheck"), ("note", "Fixations fall below"),
         ("", "the lines of text")),
        0.32,
    )  # fmt: skip


# Both draw the heatmap of (b) from its settings file.
CODE = (
    ("Python", ("sps.figure_from_settings(", "  words, fixations,", '  "heatmap.json")')),
    ("Command line", ("scanpath-studio render \\", " --words words.csv \\",
                      " --fixations fixations.csv \\", " --settings heatmap.json \\",
                      " -o heatmap.pdf")),
)  # fmt: skip


def _export(page: _Page, views: dict[str, workflow.View], top: float) -> float:
    y = page.heading(RIGHT_X, top, RIGHT_W, "(e) Exporting and sharing")
    y = _entries(
        page, y,
        (("Images", "PDF, SVG, PNG, HTML"), ("Replays", "MP4, GIF, HTML"),
         ("Trials", "one or many at once")),
        0.45,
    )  # fmt: skip
    y += 0.12
    for line in ("A link, a settings file, Python", "code or a command redraws",
                 "the same figure:"):  # fmt: skip
        page.line(RIGHT_X, y + LINE_H / 2, line, BODY, color=INK)
        y += LINE_H
    mono = FontProperties(family="DejaVu Sans Mono")
    for name, lines in CODE:
        y += 0.075
        page.line(RIGHT_X, y + LINE_H / 2, name, BODY, color=MUTED)
        y += LINE_H + 0.01
        for line in lines:
            page.line(RIGHT_X, y + 0.05, line, 6, color=INK, fontproperties=mono)
            y += 0.108
    return _panel(page, views["heatmap"], RIGHT_X, y + 0.08, RIGHT_W)


def overview_fig(views: dict[str, workflow.View], out: Path) -> None:
    plt.switch_backend("Agg")
    plt.rcParams.update({"pdf.fonttype": 42, "text.hinting": "none", "figure.dpi": 200})
    page = _Page(HEIGHT)
    _load(page, TOP)
    y = _visualization(page, views, TOP)
    _summaries(page, views, y + PART_GAP)
    y = _annotation(page, views, TOP)
    _export(page, views, y + PART_GAP)
    page.save(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--inputs", action="store_true", help="write overview/ first")
    if parser.parse_args().inputs:
        write_inputs()
    out = workflow._figures_dir() / "fig_overview.pdf"
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        overview_fig(_render(Path(tmp)), out)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
