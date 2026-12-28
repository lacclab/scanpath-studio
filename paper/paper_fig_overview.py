"""Draw the manuscript's overview figure: the components of Table 1, in its order.

Produces ``fig_overview.pdf`` and ``fig_overview_preprocessing.pdf``, which also shows
Preprocessing, crossed out (into paper/figures, or $PAPER_FIGURES_DIR). Scanpath Studio
draws the trial panels from the made-up readings and the settings files in ``overview/``,
so each can be opened in the app; for Drift
correction the script first moves the fixations down. The Analysis panels plot the OneStop questions in
``corpus_texts/``. Pass ``--inputs`` to write ``overview/`` again after changing the
readings or a panel. The icons are Phosphor's (MIT), from the font file qtawesome ships.

Run from the repo root:
  uv run --with pymupdf --with matplotlib --with qtawesome python paper/paper_fig_overview.py
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import zipfile
from dataclasses import dataclass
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
from matplotlib.patches import FancyArrowPatch, Polygon

import scanpath_studio as sps
from scanpath_studio.figures import animation_export
from scanpath_studio.figures.export import ExportOptions
from scanpath_studio.figures.file_citation import stamp_file

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paper_fig_workflow as workflow

HERE = Path(__file__).resolve().parent
INPUTS = HERE / "overview"
CORPUS = HERE / "corpus_texts"  # OneStop questions

INK = "#111111"
MUTED = "#555555"
BLUE = "#0072B2"  # the app's default colors for fixations and saccades
PINK = "#CC79A7"
ORANGE = "#D55E00"  # a second reader, a change or a highlight
RED = "#C8102E"  # the cross on Preprocessing
BLOCKS = "#d9d9d9"  # redacted words

# ---------------------------------------------------------------- inputs

# A made-up text short enough to read in a panel, and each reader's made-up reading
# of it: (word number, where in the word from its left edge, duration in ms).
TEXT = ("The red fox", "ran home.")
READINGS: dict[str, tuple[tuple[int, float, int], ...]] = {
    "P1": (
        (1, 0.45, 180),
        (2, 0.45, 260),
        (3, 0.5, 340),
        (4, 0.4, 210),
        (5, 0.35, 380),
    ),
    "P2": ((1, 0.7, 240), (3, 0.3, 200), (2, 0.6, 150), (5, 0.55, 300)),
}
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
    "show_word_boxes": False,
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
    "saccade_color": PINK,
}
SCANPATH: dict[str, Any] = {
    **TEXT_VIEW,
    "show_fixations": True,
    "show_saccades": True,
    "saccade_width": 9.0,
    "marker_size_range": (46, 112),
    "marker_size_scale": "linear",
    "marker_duration_range": (150, 400),
}
PANELS: dict[str, dict[str, Any]] = {
    "scanpath": SCANPATH,
    "heatmap": {**TEXT_VIEW, "show_heatmap": True},
    "overlay": {**SCANPATH, "redact_text": True, "text_color": BLOCKS},
    "replay": {**SCANPATH, **_window(-15)},
    "fixations": {**SCANPATH, "show_saccades": False, "fixation_symbol": "diamond",
                  "fixation_color": ORANGE, "fixation_opacity": 0.85},
    "highlight": {**SCANPATH, "fixation_opacity": 0.3, "saccade_opacity": 0.35,
                  "highlight_column": "highlighted", "highlight_style": "Mark text",
                  "highlight_text_color": ORANGE, "show_highlight_legend": False},
    "samples": {**TEXT_VIEW, "show_raw_gaze": True, "raw_gaze_color_mode": "One color",
                "raw_gaze_color": BLUE, "raw_gaze_marker_size": 12.0, "show_text": False},
    "fixes": {**SCANPATH, "show_saccades": False, "show_text": False},
    "areas": {**TEXT_VIEW, **_window(zoom=0.94), "show_word_boxes": True},
    "drift": {**SCANPATH, "saccade_width": 7.0},
}  # fmt: skip
DRIFT_PX = 26  # how far below its line the Drift correction panel's gaze has slid
REPLAY_AT = 0.55  # s, the replay's moment in the figure


def reading_tables() -> tuple[pd.DataFrame, pd.DataFrame]:
    """The made-up texts and their readings, as Words and Fixations tables."""
    word_rows, fixation_rows = [], []
    for participant, reading in READINGS.items():
        ids = {"participant_id": participant, "trial_id": "Trial 1", "text_id": "fox"}
        boxes = _word_boxes(TEXT)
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
    return table[table["participant_id"].eq("P1")]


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
    raw: pd.DataFrame,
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
                    "fixation_color": color,
                    "saccade_color": color,
                    "saccade_style": "Solid",
                    "saccade_width": options["saccade_width"],
                    "marker_size_range": list(options["marker_size_range"]),
                    "opacity": 0.8,
                }
                for color in (BLUE, ORANGE)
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
    slid = fixations.assign(y=fixations["y"] + DRIFT_PX)
    figs["drift"] = sps.figure_from_settings(
        words, slid, INPUTS / "settings" / "drift.json"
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
            y0 = y1 - (x1 - x0) / views["scanpath"].aspect
        views[name] = workflow.View(pdf, (x0, y0, x1, y1))
    return views


# --------------------------------------------------------------- drawing

WIDTH = workflow.WIDTH
EDGE = 0.01  # in
TITLE, SUB, LABEL = 10.0, 8.5, 7.8  # pt
TITLE_H = 0.25  # in, a component's name under its rule
SUB_H = 0.19  # in, a group's name inside Visualization
NAME_H = 0.17  # in, a panel's name under it
ROW_GAP = 0.27  # in, between rows, where the arrows are
PRE_W = 0.92  # in, the Preprocessing block
GROUP_GAP = 0.24  # in, between two groups of panels
PANEL_GAP = 0.11  # in, between two panels of a group
Place = tuple[float, float]


class _Page(workflow._Canvas):
    """The workflow figure's canvas, with this diagram's rules, arrows and glyphs."""

    def stroke(
        self, points: list[Place], color: str = INK, lw: float = 0.6, **kw: object
    ) -> None:
        xs, ys = zip(*(self.xy(*p) for p in points), strict=True)
        self.fig.add_artist(
            Line2D(xs, ys, color=color, lw=lw, transform=self.fig.transFigure, **kw)
        )

    def component(
        self, x: float, top: float, w: float, name: str, color: str = INK
    ) -> None:
        """A component's name under a rule as wide as its panels, as in Table 1."""
        self.stroke([(x, top), (x + w, top)], color, 0.9)
        self.line(x, top + 0.13, name, TITLE, weight="bold", color=color)

    def group(self, x: float, top: float, name: str) -> None:
        """A group's name inside Visualization, in italics as in Table 1."""
        italic = workflow._carlito()[0].with_name("Carlito-Italic.ttf")
        if not italic.is_file():
            raise SystemExit(f"The overview figure also needs {italic}.")
        font = font_manager.FontProperties(fname=italic)
        self.line(x, top + 0.06, name, SUB, color=INK, fontproperties=font)

    def icons(self, x: float, y: float, names: tuple[str, ...], size: float) -> None:
        """Icons side by side, centered on (x, y)."""
        for k, name in enumerate(names):
            self.icon(x + (k - (len(names) - 1) / 2) * 0.27, y, name, size)

    def name(self, x: float, bottom: float, s: str, color: str) -> None:
        """A panel's name centered on ``x``, kept inside the figure."""
        half = self.measure(s, LABEL) / 2
        x = min(max(x, EDGE + half), WIDTH - EDGE - half)
        self.line(x, bottom + NAME_H / 2 + 0.005, s, LABEL, color=color, ha="center")

    def down(self, x: float, top: float) -> None:
        """An arrow in the gap above the row that starts at ``top``."""
        self.fig.add_artist(
            FancyArrowPatch(
                self.xy(x, top - ROW_GAP + 0.05),
                self.xy(x, top - 0.035),
                transform=self.fig.transFigure,
                arrowstyle="-|>",
                mutation_scale=7,
                lw=0.8,
                color=INK,
                shrinkA=0,
                shrinkB=0,
            )
        )

    def axes(self, rect: workflow.Rect) -> Axes:
        """Left and bottom axis lines alone, in a panel's place."""
        x, top, w, h = rect
        place = (
            (x + 0.05) / WIDTH,
            1 - (top + h - 0.03) / self.height,
            (w - 0.09) / WIDTH,
            (h - 0.05) / self.height,
        )
        axes = self.fig.add_axes(place)
        axes.set(xticks=[], yticks=[], facecolor="none")
        axes.spines[["top", "right"]].set_visible(False)
        axes.spines[["left", "bottom"]].set(color=INK, linewidth=0.5)
        return axes

    def cursor(self, x: float, y: float, size: float = 0.11) -> None:
        """A mouse pointer with its tip at (x, y)."""
        shape = [
            (0, 0),
            (0, 1),
            (0.23, 0.79),
            (0.39, 1.13),
            (0.54, 1.06),
            (0.39, 0.73),
            (0.7, 0.7),
        ]
        points = [self.xy(x + a * size, y + b * size) for a, b in shape]
        self.fig.add_artist(
            Polygon(
                points,
                closed=True,
                fc=INK,
                ec="white",
                lw=0.5,
                transform=self.fig.transFigure,
                zorder=6,
            )
        )

    def flag(self, x: float, y: float) -> None:
        """A review flag standing at (x, y)."""
        self.stroke([(x, y), (x, y - 0.15)], ORANGE, 1.0, zorder=5)
        cloth = [(x, y - 0.15), (x + 0.1, y - 0.11), (x, y - 0.07)]
        self.fig.add_artist(
            Polygon(
                [self.xy(*p) for p in cloth],
                closed=True,
                fc=ORANGE,
                ec="none",
                transform=self.fig.transFigure,
                zorder=5,
            )
        )

    def code(self, x: float, y: float, s: str, size: float) -> None:
        mono = font_manager.findfont("DejaVu Sans Mono")
        font = font_manager.FontProperties(fname=mono, size=size)
        self.line(x, y, s, size, color=INK, fontproperties=font)

    def save(self, out: Path) -> None:
        """As the workflow figure's, without a frame around each view."""
        import pymupdf

        self.fig.savefig(out, metadata={"CreationDate": None}, transparent=True)
        plt.close(self.fig)
        with pymupdf.open(out) as doc:
            for (x, top, w, h), view in self.slots:
                target = pymupdf.Rect(x * 72, top * 72, (x + w) * 72, (top + h) * 72)
                with pymupdf.open(view.pdf) as src:
                    doc[0].show_pdf_page(
                        target, src, 0, clip=pymupdf.Rect(view.clip), overlay=False
                    )
            doc.save(out.with_suffix(".tmp.pdf"), garbage=4, deflate=True)
        out.with_suffix(".tmp.pdf").replace(out)
        stamp_file(out)


def _columns(x: float, w: float, groups: list[int]) -> tuple[float, list[list[float]]]:
    """Equal panels across ``w``, more space between groups than inside one."""
    n = sum(groups)
    panel = (w - GROUP_GAP * (len(groups) - 1) - PANEL_GAP * (n - len(groups))) / n
    out: list[list[float]] = []
    at = x
    for count in groups:
        out.append([at + k * (panel + PANEL_GAP) for k in range(count)])
        at = out[-1][-1] + panel + GROUP_GAP
    return panel, out


@dataclass
class _Block:
    """One component: its name, its panels' left edges and how big they are."""

    page: _Page
    name: str
    top: float
    w: float
    panel: float
    xs: list[float]
    color: str = INK

    def __post_init__(self) -> None:
        self.page.component(self.xs[0], self.top, self.w, self.name, self.color)
        self.y = self.top + TITLE_H
        self.h = self.panel * TILE_H / TILE_W

    def view(self, k: int, view: workflow.View) -> None:
        self.page.view((self.xs[k], self.y, self.panel, self.h), view)

    def icons(self, k: int, names: tuple[str, ...], size: float = 15) -> None:
        self.page.icons(self.xs[k] + self.panel / 2, self.y + self.h / 2, names, size)

    def label(self, *names: str) -> None:
        for x, name in zip(self.xs, names, strict=True):
            self.page.name(x + self.panel / 2, self.y + self.h, name, self.color)


def _load(block: _Block, views: dict[str, workflow.View]) -> None:
    for k, key in enumerate(("samples", "fixes", "areas")):
        block.view(k, views[key])
    block.icons(3, ("users", "file-text"), 19)
    _screens(block.page, block.xs[4] + block.panel / 2, block.y + block.h / 2)
    block.label(
        "Gaze samples", "Fixations", "Areas of interest", "Metadata", "Several screens"
    )


def _screens(page: _Page, x: float, y: float) -> None:
    """Three screens behind each other around (x, y), the front one with text."""
    w, h = 0.4, 0.31
    left, top = x - w / 2, y - h / 2
    for k in (-1, 0, 1):
        page.box(
            (left + k * 0.12, top + k * 0.06, w, h),
            zorder=3 + k,
            fc="white",
            ec=INK,
            lw=0.6,
        )
    for row, parts in enumerate(((0.1, 0.12), (0.14, 0.08), (0.11,))):
        at = left + 0.17
        for part in parts:
            page.box(
                (at, top + 0.11 + row * 0.08, part, 0.042),
                zorder=6,
                fc="#bdbdbd",
                ec="none",
            )
            at += part + 0.03


def _preprocessing(block: _Block, views: dict[str, workflow.View]) -> None:
    """The slid scanpath that drift correction would fix, crossed out."""
    x, y, h = block.xs[0] + (block.w - block.panel) / 2, block.y, block.h
    block.page.view((x, y, block.panel, h), views["drift"])
    block.page.name(x + block.panel / 2, y + h, "Drift correction", MUTED)
    for a, b in ((y - 0.01, y + h), (y + h, y - 0.01)):
        block.page.stroke(
            [(x + 0.05, a), (x + block.panel - 0.05, b)],
            RED,
            1.8,
            zorder=8,
            solid_capstyle="round",
        )


def _over_time(axes: Axes) -> None:
    raw = pd.read_csv(INPUTS / "gaze_samples.csv")
    axes.plot(raw["timestamp_ms"], raw["x"], color=BLUE, lw=0.9)


def _visualization(page: _Page, top: float, views: dict[str, workflow.View]) -> None:
    w = WIDTH - 2 * EDGE
    panel, (formats, custom, interact) = _columns(EDGE, w, [5, 1, 1])
    block = _Block(page, "Visualization", top, w, panel, [*formats, *custom, *interact])
    page.group(formats[0], block.y + 0.02, "Formats")
    page.group(custom[0], block.y + 0.02, "Customization")
    page.group(interact[0], block.y + 0.02, "Interaction")
    block.y += SUB_H + 0.04
    y, h = block.y, block.h
    for k, key in enumerate(
        ("scanpath", "heatmap", "", "overlay", "replay", "fixations", "highlight")
    ):
        if key:
            block.view(k, views[key])
    block.label(
        "Scanpath",
        "Heatmap",
        "Over time",
        "Overlaid",
        "Replay",
        "Colors, markers",
        "Hover, highlight",
    )
    _over_time(page.axes((formats[2], y, panel, h)))
    _slider(page, (formats[4], y + h - 0.045), panel)
    page.cursor(interact[0] + panel * 0.8, y + h * 0.3)


def _slider(page: _Page, at: Place, w: float) -> None:
    """The replay's play button and slider, under the text."""
    x, y = at
    total = pd.read_csv(INPUTS / "gaze_samples.csv")["timestamp_ms"].max() / 1000
    left, right = x + 0.13, x + w - 0.05
    now = left + (right - left) * REPLAY_AT / total
    page.stroke([(left, y), (right, y)], "#c4c4c4", 1.1, zorder=3)
    page.stroke([(left, y), (now, y)], INK, 1.1, zorder=4)
    page.stroke([(x + 0.07, y)], INK, 0, marker=">", ms=3.2, mew=0)


def _analysis(block: _Block) -> None:
    """OneStop's questions: reading times by group, and the words' lengths."""
    words = pd.read_csv(CORPUS / "words.csv")
    group, length = (
        block.page.axes((x, block.y, block.panel, block.h)) for x in block.xs
    )
    along = words[words["text_id"].eq("Text 1")]
    for preview, color in ((True, BLUE), (False, ORANGE)):
        by = along[along["question_preview"].eq(preview)].groupby("word_id")
        times = by["total_fixation_duration_ms"]
        mean, error = times.mean(), times.sem()
        group.fill_between(
            mean.index, mean - error, mean + error, color=color, alpha=0.22, lw=0
        )
        group.plot(mean.index, mean, color=color, lw=0.9)
    screens = words.drop_duplicates(["text_id", "word_id"])
    letters = screens["text"].str.count(r"\w").value_counts().sort_index()
    length.bar(letters.index, letters, color=BLUE, width=0.75, alpha=0.75, lw=0)
    block.label("Reading measures", "Text properties")


def _annotation(block: _Block, views: dict[str, workflow.View]) -> None:
    block.icons(0, ("star", "tag", "note-pencil"))
    block.view(1, views["scanpath"])
    block.page.flag(block.xs[1] + block.panel * 0.83, block.y + block.h * 0.23)
    block.label("Trials", "Fixations, words")


def _export(block: _Block) -> None:
    block.icons(0, ("image", "film-strip"), 19)
    block.icons(1, ("sliders-horizontal", "link", "code"))
    block.label("Figures, replays", "Settings, link, code")


def _access(page: _Page, top: float) -> None:
    page.component(EDGE, top, WIDTH - 2 * EDGE, "Access")
    y = top + 0.13
    at = EDGE + 0.95
    page.icon(at, y, "globe", 11)
    page.line(at + 0.13, y, "Web application", LABEL, color=INK)
    at += 1.35
    page.icon(at, y, "desktop", 11)
    page.line(at + 0.13, y, "Desktop application", LABEL, color=INK)
    at += 1.42
    page.code(at, y, ">>>", 6.2)
    page.line(at + 0.2, y, "Python", LABEL, color=INK)
    at += 0.93
    page.code(at, y, "$_", 6.2)
    page.line(at + 0.16, y, "Command line", LABEL, color=INK)


def overview_fig(
    views: dict[str, workflow.View], out: Path, *, preprocessing: bool
) -> None:
    plt.switch_backend("Agg")
    plt.rcParams.update({"pdf.fonttype": 42, "text.hinting": "none", "figure.dpi": 200})
    full = WIDTH - 2 * EDGE
    panel, _ = _columns(EDGE, full, [5, 1, 1])
    h = panel * TILE_H / TILE_W
    row = TITLE_H + h + NAME_H + ROW_GAP
    top2 = EDGE + row
    top3 = top2 + row + SUB_H + 0.04
    top4 = top3 + row - 0.08
    page = _Page(top4 + 0.26)
    load_w = full - (PRE_W + 0.3 if preprocessing else 0)
    step = (load_w - 5 * panel) / 4 + panel
    load = [EDGE + k * step for k in range(5)]
    _load(_Block(page, "Data loading and management", EDGE, load_w, panel, load), views)
    if preprocessing:
        x = WIDTH - EDGE - PRE_W
        _preprocessing(
            _Block(page, "Preprocessing", EDGE, PRE_W, panel, [x], MUTED), views
        )
    page.down(WIDTH / 2, top2)
    _visualization(page, top2, views)
    inner = 0.2
    width = 2 * panel + inner
    names = ("Analysis", "Annotation", "Export and sharing")
    blocks = []
    for k, name in enumerate(names):
        x = EDGE + k * (full - width) / 2
        page.down(x + width / 2, top3)
        blocks.append(_Block(page, name, top3, width, panel, [x, x + panel + inner]))
    _analysis(blocks[0])
    _annotation(blocks[1], views)
    _export(blocks[2])
    _access(page, top4)
    page.save(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--inputs", action="store_true", help="write overview/ first")
    if parser.parse_args().inputs:
        write_inputs()
    folder = workflow._figures_dir()
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        views = _render(Path(tmp))
        for name, crossed in (
            ("fig_overview", False),
            ("fig_overview_preprocessing", True),
        ):
            overview_fig(views, folder / f"{name}.pdf", preprocessing=crossed)
            print(f"wrote {folder / name}.pdf")


if __name__ == "__main__":
    main()
