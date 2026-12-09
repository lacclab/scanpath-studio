"""Draw the manuscript's overview figure: load → inspect and compare → export.

Produces ``fig_scanpath_studio_workflow.pdf`` (into paper/figures, or
$PAPER_FIGURES_DIR). The four views in the middle are rendered by Scanpath
Studio itself, through the headless API, from one paragraph of the bundled demo
that both demo readers read.

Run from the repo root:  uv run python paper/paper_fig_workflow.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch
from PIL import Image, ImageChops

import scanpath_studio as sps
from scanpath_studio import constants
from scanpath_studio.api import save_figure

sys.path.insert(0, str(Path(__file__).resolve().parent))
from paper_figs import paragraph_demo

INK = "#1f2d3a"
MUTED = "#5b6770"
RULE = "#c9d1d6"
ACCENT = "#0f7466"
PANEL_FILL = "#f6f8f8"

TEXT = "2_2_4_Ele"  # a four-line paragraph read by both demo readers
READER = "l7_183"  # Reader 1, also the reader drawn alone
OTHER = "l37_273"
Rect = tuple[float, float, float, float]
# The overlay and heatmap thumbnails show the left end of the paragraph's first
# three lines, at a size where the words can be read.
DETAIL: Rect = (0, 0.02, 0.6, 0.78)
ZOOM: dict[str, Rect] = {"compare": DETAIL, "heatmap": DETAIL}
# compare_scanpaths' colors for the first and second reading.
READER_COLORS = ("#1f77b4", "#e45756")
MORE_VIEWS = "and more: replay, sentence schematic, raw gaze, custom axes"


def _figures_dir() -> Path:
    env = os.environ.get("PAPER_FIGURES_DIR")
    out = Path(env) if env else Path(__file__).resolve().parent / "figures"
    out.mkdir(parents=True, exist_ok=True)
    return out


# ------------------------------------------------------------------ renders


def _trim(path: Path, zoom: Rect = (0, 0, 1, 1), pad: int = 12) -> np.ndarray:
    """The render without its white margin, cut to the ``zoom`` fractions
    (left, top, right, bottom) of what remains."""
    image = Image.open(path).convert("RGB")
    background = Image.new("RGB", image.size, "white")
    bbox = ImageChops.difference(image, background).getbbox()
    if bbox is None:
        return np.asarray(image)
    left, top, right, bottom = bbox
    left, top = max(left - pad, 0), max(top - pad, 0)
    right, bottom = min(right + pad, image.width), min(bottom + pad, image.height)
    w, h = right - left, bottom - top
    zl, zt, zr, zb = zoom
    box = (left + zl * w, top + zt * h, left + zr * w, top + zb * h)
    return np.asarray(image.crop(tuple(round(v) for v in box)))


def _render_views(workdir: Path) -> dict[str, np.ndarray]:
    """Render the four Scanpath View panels through the API."""
    words, fixations = paragraph_demo()
    trials = words[["participant_id", "trial_id", "text_id"]].drop_duplicates()
    trial = dict(
        trials[trials.text_id == TEXT][["participant_id", "trial_id"]].itertuples(
            index=False
        )
    )
    screen = {"canvas_size": constants.DEFAULT_FIGURE_SIZE, "fit_to_monitor": False}
    quiet = {"show_fixation_colorbar": False, "show_heatmap_colorbar": False}
    reader = (words, fixations, READER, trial[READER])
    figures = {
        "scanpath": sps.plot_scanpath(
            *reader, show_words=False, color_by="duration_ms", **screen, **quiet
        ),
        "compare": sps.compare_scanpaths(
            words,
            fixations,
            (READER, trial[READER]),
            (OTHER, trial[OTHER]),
            labels=("Reader 1", "Reader 2"),
            show_words=False,
            show_legend=False,
            **screen,
        ),
        "heatmap": sps.plot_scanpath(
            *reader,
            show_heatmap=True,
            show_fixations=False,
            show_saccades=False,
            show_words=False,
            **screen,
            **quiet,
        ),
        "time": sps.plot_scanpath(
            *reader,
            x_field="@elapsed_seconds",
            y_field="x",
            canvas_size=(1500, 900),
            base_font_size=20,
            **quiet,
        ),
    }
    out = {}
    for name, fig in figures.items():
        path = workdir / f"{name}.png"
        save_figure(fig, str(path), scale=2)
        out[name] = _trim(path, ZOOM.get(name, (0, 0, 1, 1)))
    return out


# --------------------------------------------------------------- drawing


WIDTH = 6.27  # in, the manuscript's text width
MARGIN = 0.04  # in, between the figure edge and a card
PAD = 0.14  # in, inside a card


class _Canvas:
    """Place things in inches from the figure's top-left corner."""

    def __init__(self, height: float) -> None:
        self.height = height
        self.fig = plt.figure(figsize=(WIDTH, height))

    def xy(self, x: float, y: float) -> tuple[float, float]:
        return x / WIDTH, 1 - y / self.height

    def text(self, x: float, y: float, s: str, **kw: object) -> None:
        self.fig.text(*self.xy(x, y), s, **kw)  # ty: ignore[invalid-argument-type]

    def card(self, top: float, height: float) -> None:
        x, y = self.xy(MARGIN, top + height)
        self.fig.add_artist(
            FancyBboxPatch(
                (x, y),
                (WIDTH - 2 * MARGIN) / WIDTH,
                height / self.height,
                boxstyle="round,pad=0,rounding_size=0.01",
                transform=self.fig.transFigure,
                fc=PANEL_FILL,
                ec=RULE,
                lw=0.8,
                zorder=-1,
            )
        )

    def heading(self, top: float, number: int, title: str, subtitle: str) -> None:
        x = MARGIN + PAD
        badge = {"boxstyle": "circle,pad=0.25", "fc": ACCENT, "ec": "none"}
        self.text(x + 0.06, top, str(number), ha="center", va="center", fontsize=9,
                  weight="bold", color="white", bbox=badge)  # fmt: skip
        self.text(
            x + 0.2, top, title, fontsize=10, weight="bold", color=INK, va="center"
        )
        self.text(x + 0.2, top + 0.19, subtitle, fontsize=7.5, color=MUTED, va="center")

    def arrow_down(self, top: float, bottom: float) -> None:
        self.fig.add_artist(
            FancyArrowPatch(
                self.xy(WIDTH / 2, top),
                self.xy(WIDTH / 2, bottom),
                transform=self.fig.transFigure,
                arrowstyle="-|>",
                mutation_scale=12,
                lw=1.6,
                color=ACCENT,
            )
        )

    def image(
        self, x: float, top: float, size: tuple[float, float], image: np.ndarray
    ) -> None:
        """Draw ``image`` in a box of ``size`` inches, keeping its aspect, top-left aligned."""
        w, h = size
        ax = self.fig.add_axes((*self.xy(x, top + h), w / WIDTH, h / self.height))
        ax.imshow(image, interpolation="lanczos")
        ax.set_anchor("NW")
        ax.set_xticks([])
        ax.set_yticks([])
        for spine in ax.spines.values():
            spine.set_visible(False)


def _strip(
    canvas: _Canvas,
    top: float,
    heading: tuple[int, str, str],
    items: tuple[tuple[str, str], ...],
) -> None:
    """A short stage: its heading on the left, its items in columns."""
    canvas.card(top, STRIP_H)
    canvas.heading(top + 0.22, *heading)
    x0 = 1.75
    weights = [
        max(len(head), *map(len, detail.split("\n"))) + 4 for head, detail in items
    ]
    unit = (WIDTH - MARGIN - PAD - x0) / sum(weights)
    for k, (head, detail) in enumerate(items):
        x = x0 + sum(weights[:k]) * unit
        canvas.text(
            x, top + 0.22, head, fontsize=8, weight="bold", color=INK, va="center"
        )
        canvas.text(
            x, top + 0.34, detail, fontsize=7.3, color=MUTED, va="top", linespacing=1.35
        )


def _chips(
    canvas: _Canvas, at: tuple[float, float], labels: tuple[str, ...], *, optional: bool
) -> None:
    """A row of rounded labels; an optional group's are dashed and muted."""
    x, y = at
    style = {
        "boxstyle": "round,pad=0.35,rounding_size=0.5",
        "fc": "white",
        "ec": MUTED if optional else ACCENT,
        "lw": 0.8,
        "ls": (0, (2.5, 1.5)) if optional else "-",
    }
    renderer = canvas.fig.canvas.get_renderer()  # ty: ignore[unresolved-attribute]
    for label in labels:
        text = canvas.fig.text(
            *canvas.xy(x, y),
            label,
            fontsize=7.5,
            color=MUTED if optional else INK,
            va="center",
            bbox=style,
        )
        x += text.get_window_extent(renderer).width / canvas.fig.dpi + 0.12


def _load_strip(canvas: _Canvas, top: float) -> None:
    canvas.card(top, STRIP_H)
    canvas.heading(top + 0.22, 1, "Load", "Data Management")
    groups = (
        (1.75, "Eye-tracking data", ("Fixations", "Words", "Raw gaze"), False),
        (4.05, "Optional metadata", ("Participants", "Texts", "Trials"), True),
    )
    for x, title, labels, optional in groups:
        canvas.text(
            x, top + 0.22, title, fontsize=8, weight="bold", color=INK, va="center"
        )
        _chips(canvas, (x + 0.04, top + 0.48), labels, optional=optional)


STRIP_H = 0.74  # in, the Load and Export cards


def workflow_fig(views: dict[str, np.ndarray], out: Path) -> None:
    plt.rcParams["font.family"] = "DejaVu Sans"
    inner = WIDTH - 2 * (MARGIN + PAD)
    hero_h = inner * views["scanpath"].shape[0] / views["scanpath"].shape[1]
    thumb_gap = 0.15
    thumbs = (
        ("compare", "Two readers"),
        ("heatmap", "Word heatmap"),
        ("time", "Position over time"),
    )
    # One height for the row; each thumbnail as wide as its aspect asks.
    aspects = [views[name].shape[1] / views[name].shape[0] for name, _ in thumbs]
    thumb_h = (inner - 2 * thumb_gap) / sum(aspects)
    gap = 0.24
    inspect_h = 0.5 + hero_h + 0.5 + thumb_h + PAD
    canvas = _Canvas(2 * STRIP_H + 2 * gap + inspect_h + 2 * MARGIN)

    top = MARGIN
    _load_strip(canvas, top)
    top += STRIP_H
    canvas.arrow_down(top + 0.02, top + gap - 0.02)
    top += gap

    canvas.card(top, inspect_h)
    canvas.heading(top + 0.22, 2, "Inspect and compare", "Scanpath View")
    x = MARGIN + PAD
    y = top + 0.5
    canvas.image(x, y, (inner, hero_h), views["scanpath"])
    canvas.text(
        x + inner, top + 0.22, "One reading, fixations colored by duration",
        fontsize=7.3, color=MUTED, va="center", ha="right",
    )  # fmt: skip
    y += hero_h + 0.2
    canvas.text(
        x, y, "Other views of the same data, for example:",
        fontsize=7.3, color=MUTED, va="center",
    )  # fmt: skip
    canvas.text(
        x + inner, y, MORE_VIEWS, fontsize=7.3, color=MUTED, va="center", ha="right"
    )
    y += 0.3
    tx = x
    for (name, label), aspect in zip(thumbs, aspects, strict=True):
        w = thumb_h * aspect
        canvas.text(
            tx, y - 0.1, label, fontsize=7.5, weight="bold", color=INK, va="center"
        )
        if name == "compare":
            # The overlay's own legend lies outside the detail, so name the readers here.
            for k, color in enumerate(READER_COLORS):
                canvas.text(
                    tx + w - (1 - k) * 0.6, y - 0.1, f"● Reader {k + 1}",
                    fontsize=6.8, color=color, va="center", ha="right",
                )  # fmt: skip
        canvas.image(tx, y, (w, thumb_h), views[name])
        tx += w + thumb_gap
    top += inspect_h
    canvas.arrow_down(top + 0.02, top + gap - 0.02)
    top += gap

    _strip(
        canvas,
        top,
        (3, "Export", "Export and Share"),
        (
            ("Figures", "PNG, SVG,\nPDF, HTML"),
            ("Replays", "GIF, MP4"),
            ("Link or settings file", "reopens the\nsame view"),
            ("Code that redraws it", "Python script or\ncommand-line call"),
        ),
    )
    canvas.fig.savefig(out, dpi=600, metadata={"CreationDate": None})
    plt.close(canvas.fig)


def main() -> None:
    out = _figures_dir() / "fig_scanpath_studio_workflow.pdf"
    with tempfile.TemporaryDirectory() as tmp:
        views = _render_views(Path(tmp))
    workflow_fig(views, out)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
