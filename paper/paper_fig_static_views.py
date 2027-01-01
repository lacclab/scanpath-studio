"""Build the paper's static visualizations figure from one OneStop question
screen: raw gaze, fixations and heatmaps, a row each.

Run from the repository root with the optional dependencies in paper/README.md.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any, NamedTuple

import kaleido
import matplotlib.pyplot as plt
import pandas as pd
import pymupdf
from matplotlib import font_manager
from matplotlib.font_manager import FontProperties
from paper_fig_workflow import WIDTH, _carlito, _figures_dir, _panel_page

import scanpath_studio as sps
from scanpath_studio.figures.animation_export import KALEIDO_LOCK, chromium_browser_path
from scanpath_studio.figures.file_citation import stamp

DATA = Path(__file__).resolve().parent / "static_views"
INK, FRAME = "#111111", (0.71, 0.71, 0.71)
RAW = "#0072B2"
MONO = "DejaVu Sans Mono"

# Inches: the row labels' band, the gaps, and each panel's title line.
BAND, GAP, GUTTER, MARGIN, TITLE, ROW_GAP = 0.16, 0.04, 0.14, 0.01, 0.19, 0.1
CHART_GAP = 0.06
AVAILABLE = WIDTH - BAND - GAP - GUTTER - 2 * MARGIN
HALF = (AVAILABLE / 2, AVAILABLE / 2)
#: Width in px of a raw gaze chart, which sets its text's size in print.
CHART_PX = 600
#: Inches of blank that a chart has under its tick labels: its box reaches this
#: far below the row, so the labels end at the row's lower edge.
CHART_BLANK = 0.08

#: Screen px around the text, and above it where saccades are drawn as arcs.
SIDE, ABOVE, BELOW = 24, 54, 34
ARC_ABOVE = 178

ROWS = (("(a) Raw gaze", "ab"), ("(b) Fixations", "cd"), ("(c) Heatmaps", "ef"))
TITLES = {
    "a": "Recorded positions over the text",
    "b": "Recorded position over time",
    "c": "Recorded positions over the text",
    "d": "Illustration mode",
    "e": "Continuous",
    "f": "By area of interest",
}


class Window(NamedTuple):
    """A rectangle of the screen, in px."""

    left: float
    right: float
    top: float
    bottom: float

    @property
    def shape(self) -> float:
        return (self.bottom - self.top) / (self.right - self.left)

    def ranges(self) -> dict[str, Any]:
        return {
            "x_range": (self.left, self.right),
            "y_range": (self.top, self.bottom),
        }


class Trial(NamedTuple):
    words: pd.DataFrame
    fixations: pd.DataFrame
    raw_gaze: pd.DataFrame


def _window(words: pd.DataFrame, above: float = ABOVE) -> Window:
    """The whole text, with ``above`` px over its first line's word boxes."""
    right, bottom = words["x"] + words["width"], words["y"] + words["height"]
    return Window(
        words["x"].min() - SIDE,
        right.max() + SIDE,
        words["y"].min() - above,
        bottom.max() + BELOW,
    )


def _panel_options(whole: Window, arcs: Window, seconds: float) -> dict[str, Any]:
    """Each panel's plot settings, as the app spells them."""
    hidden = {
        "show_fixations": False,
        "show_saccades": False,
        "show_raw_gaze": False,
        "show_heatmap": False,
        "show_fixation_index": False,
        "show_word_boxes": False,
    }
    view = {
        **hidden,
        **whole.ranges(),
        "canvas_size": (2560, 1440),
        "fit_to_monitor": False,
        "font_family": f"'{MONO}', monospace",
        "show_plot_frame": False,
        "show_heatmap_colorbar": False,
        "show_fixation_colorbar": False,
    }
    gaze = {
        "show_raw_gaze": True,
        "raw_gaze_color": RAW,
        "raw_gaze_color_mode": "One color",
    }
    chart = {
        **hidden,
        **gaze,
        "canvas_size": (1920, 300),
        "fit_to_monitor": True,
        "font_family": "Carlito, Calibri, sans-serif",
        "font_color": INK,
        "base_font_size": 30,
        "raw_gaze_marker_size": 2.5,
        "x_field": "@elapsed_seconds",
        "x_axis_title": "",
        "x_tick_step": 1,
        "x_tick_suffix": " s",
        "chart_x_range": (-0.02 * seconds, 1.03 * seconds),
        "y_axis_title_position": "above",
    }
    sequence = {
        **view,
        **arcs.ranges(),
        "show_fixations": True,
        "show_saccades": True,
        "show_fixation_index": True,
        "fixation_index_font_size": 20,
    }
    return {
        "a": {**view, **gaze, "raw_gaze_marker_size": 4.0},
        "b1": {
            **chart,
            "y_field": "x",
            "y_axis_title": "Horizontal (px)",
            "y_tick_step": 1000,
        },
        "b2": {
            **chart,
            "y_field": "y",
            "y_axis_title": "Vertical (px)",
            "y_tick_step": 100,
        },
        "c": sequence,
        "d": {**sequence, "illustration": True, "fixation_snap_position": -0.33},
        "e": {
            **view,
            "show_heatmap": True,
            "heatmap_style": "Smoothed",
            "heatmap_opacity": 0.75,
            "heatmap_sigma_px": 28.0,
        },
        "f": {**view, "show_heatmap": True, "heatmap_style": "Word boxes"},
    }


def _render(
    trial: Trial, options: dict[str, Any], *, chart_shape: float | None = None
) -> bytes:
    """One panel's PDF; a chart is drawn in ``chart_shape`` (height / width)."""
    fig = sps.plot_scanpath(
        trial.words,
        trial.fixations,
        raw_gaze=trial.raw_gaze,
        illustration_label="hide",
        **options,
    )
    if chart_shape is None:
        size = (fig.layout.width, fig.layout.height)
        font = MONO, Path(font_manager.findfont(MONO, fallback_to_default=False))
    else:
        size = (CHART_PX, round(CHART_PX * chart_shape))
        font = "Carlito", _carlito()[0]
    with KALEIDO_LOCK:
        return kaleido.calc_fig_sync(
            fig,
            opts={"format": "pdf", "width": size[0], "height": size[1], "scale": 1},
            kopts={
                "path": chromium_browser_path(),
                "page_generator": _panel_page(*font, marginless=True),
            },
        )


def _rect(x: float, y: float, width: float, height: float) -> pymupdf.Rect:
    """A page rectangle from inches."""
    return pymupdf.Rect(x * 72, y * 72, (x + width) * 72, (y + height) * 72)


def main() -> None:
    trial = Trial(
        *(pd.read_csv(DATA / f"{name}.csv") for name in ("words", "fixations")),
        pd.read_csv(DATA / "raw_gaze.csv"),
    )
    whole, arcs = _window(trial.words), _window(trial.words, ARC_ABOVE)
    times = trial.raw_gaze["timestamp_ms"]
    options = _panel_options(whole, arcs, (times.max() - times.min()) / 1000)

    regular, bold = (FontProperties(fname=str(face)) for face in _carlito())
    rows = [
        (cols, cols[0] * window.shape)
        for cols, window in ((HALF, whole), (HALF, arcs), (HALF, whole))
    ]
    height = sum(TITLE + h for _, h in rows) + 2 * ROW_GAP + 2 * MARGIN
    sheet = plt.figure(figsize=(WIDTH, height))
    places: list[tuple[str, pymupdf.Rect]] = []
    y = MARGIN
    for (label, panels), (cols, panel_h) in zip(ROWS, rows, strict=True):
        sheet.text(
            (MARGIN + BAND / 2) / WIDTH,
            1 - (y + (TITLE + panel_h) / 2) / height,
            label,
            color=INK,
            fontproperties=bold,
            fontsize=8.5,
            rotation=90,
            va="center",
            ha="center",
        )
        x = MARGIN + BAND + GAP
        for panel, width in zip(panels, cols, strict=True):
            sheet.text(
                x / WIDTH,
                1 - (y + TITLE / 2) / height,
                TITLES[panel],
                color=INK,
                fontproperties=regular,
                fontsize=8.5,
                va="center",
            )
            if panel == "b":
                half = (width - CHART_GAP) / 2
                chart_h = panel_h + CHART_BLANK
                places += [
                    ("b1", _rect(x, y + TITLE, half, chart_h)),
                    ("b2", _rect(x + half + CHART_GAP, y + TITLE, half, chart_h)),
                ]
            else:
                places.append((panel, _rect(x, y + TITLE, width, panel_h)))
            x += width + GUTTER
        y += TITLE + panel_h + ROW_GAP

    out = _figures_dir() / "fig_static_views.pdf"
    with tempfile.TemporaryDirectory() as folder:
        labels = Path(folder) / "labels.pdf"
        sheet.savefig(labels, metadata={"CreationDate": None}, transparent=True)
        with pymupdf.open(labels) as doc:
            page = doc[0]
            for panel, box in places:
                chart = panel.startswith("b")
                shape = box.height / box.width if chart else None
                data = _render(trial, options[panel], chart_shape=shape)
                with pymupdf.open(stream=data, filetype="pdf") as source:
                    page.show_pdf_page(
                        box, source, 0, keep_proportion=not chart, overlay=False
                    )
                if not chart:
                    page.draw_rect(box, color=FRAME, width=0.5)
            data = doc.tobytes(garbage=4, deflate=True)
    out.write_bytes(stamp(data, "pdf"))
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
