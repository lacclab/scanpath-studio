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
INK, FRAME, MARK = "#111111", (0.71, 0.71, 0.71), (0.35, 0.35, 0.35)
RAW = "#0072B2"
MONO = "DejaVu Sans Mono"

# Inches: the row labels' band, the gaps, and each panel's title line.
BAND, GAP, GUTTER, MARGIN, TITLE, ROW_GAP = 0.16, 0.04, 0.14, 0.01, 0.19, 0.1
CHART_GAP = 0.06
AVAILABLE = WIDTH - BAND - GAP - GUTTER - 2 * MARGIN
#: The raw gaze and fixation rows give the whole text the wider column.
WIDE = (AVAILABLE * 0.62, AVAILABLE * 0.38)
HALF = (AVAILABLE / 2, AVAILABLE / 2)

#: Screen px around the text, and above and below the outlined last line.
SIDE, ABOVE, BELOW = 24, 54, 34
PART_ABOVE, OUTLINE_BELOW = 36, 92

ROWS = (("(a) Raw gaze", "ab"), ("(b) Fixations", "cd"), ("(c) Heatmaps", "ef"))
TITLES = {
    "a": "Over the text",
    "b": "Position over time",
    "c": "Whole text",
    "d": "Part of the text (Illustration view)",
    "e": "Continuous",
    "f": "By word",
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


def _windows(words: pd.DataFrame) -> tuple[Window, Window]:
    """The whole text, and its last line in a panel of the same height."""
    right, bottom = words["x"] + words["width"], words["y"] + words["height"]
    whole = Window(
        words["x"].min() - SIDE,
        right.max() + SIDE,
        words["y"].min() - ABOVE,
        bottom.max() + BELOW,
    )
    last = words["y"].eq(words["y"].max())
    left, end = words.loc[last, "x"].min() - SIDE, right[last].max() + SIDE
    top = words["y"].max() - PART_ABOVE
    height = (end - left) * WIDE[0] * whole.shape / WIDE[1]
    return whole, Window(left, end, top, top + height)


def _panel_options(whole: Window, part: Window, seconds: float) -> dict[str, Any]:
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
        "show_fixations": True,
        "show_saccades": True,
        "show_fixation_index": True,
        "fixation_index_font_size": 17,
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
        "d": {
            **sequence,
            **part.ranges(),
            "fixation_snap_to_line": True,
            "fixation_snap_position": -0.3,
            "fixation_index_font_size": 27,
            "marker_size_range": (10, 30),
            "saccade_width": 3.0,
            "saccade_render_mode": "Arc",
            "show_saccade_arrows": True,
            "saccade_arrow_size": 14.0,
        },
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
        size = (480, round(480 * chart_shape))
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


def _outline(panel: pymupdf.Rect, whole: Window, part: Window) -> pymupdf.Rect:
    """The part's line in the whole-text panel, without the blank space below it."""
    scale = panel.width / (whole.right - whole.left)
    return pymupdf.Rect(
        panel.x0 + (part.left + 8 - whole.left) * scale,
        panel.y0 + (part.top - whole.top) * scale,
        panel.x0 + (part.right - whole.left) * scale,
        panel.y0 + (part.top + PART_ABOVE + OUTLINE_BELOW - whole.top) * scale,
    )


def main() -> None:
    trial = Trial(
        *(pd.read_csv(DATA / f"{name}.csv") for name in ("words", "fixations")),
        pd.read_csv(DATA / "raw_gaze.csv"),
    )
    whole, part = _windows(trial.words)
    times = trial.raw_gaze["timestamp_ms"]
    options = _panel_options(whole, part, (times.max() - times.min()) / 1000)

    regular, bold = (FontProperties(fname=str(face)) for face in _carlito())
    rows = [(cols, cols[0] * whole.shape) for cols in (WIDE, WIDE, HALF)]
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
                places += [
                    ("b1", _rect(x, y + TITLE, half, panel_h)),
                    ("b2", _rect(x + half + CHART_GAP, y + TITLE, half, panel_h)),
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
                    color = MARK if panel == "d" else FRAME
                    page.draw_rect(box, color=color, width=0.5)
                if panel == "c":
                    page.draw_rect(_outline(box, whole, part), color=MARK, width=0.5)
            data = doc.tobytes(garbage=4, deflate=True)
    out.write_bytes(stamp(data, "pdf"))
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
