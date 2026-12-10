"""Draw the manuscript's overview figure: load → inspect and compare → export.

Produces ``fig_scanpath_studio_workflow.pdf`` (into paper/figures, or
$PAPER_FIGURES_DIR). The four views in the middle are Scanpath Studio's own PDF
exports, rendered through the headless API from one paragraph of the bundled demo
that both demo readers read, and placed into the figure as vector graphics.

Run from the repo root:  uv run --with pymupdf python paper/paper_fig_workflow.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import matplotlib.pyplot as plt
import plotly.graph_objects as go
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch
from matplotlib.text import Text
from PIL import Image, ImageChops

import scanpath_studio as sps
from scanpath_studio import figure_style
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
# compare_scanpaths' colors for the first and second reading; Reader 1's is also
# the single-reader views' color, so the views read as the same person.
READER_COLORS = ("#1f77b4", "#e45756")
MORE_VIEWS = "and more: replay, sentence schematic, raw gaze, custom axes"

WIDTH = 6.27  # in, the manuscript's text width
MARGIN = 0.03  # in, between the figure edge and a card
PAD = 0.12  # in, inside a card
STRIP_H = 0.64  # in, the Load and Export cards
GAP = 0.17  # in, between cards, where the arrows are
HEAD = 0.42  # in, from a card's top to its content


@dataclass(frozen=True)
class View:
    """One exported view: its PDF and the part of its page to show."""

    pdf: Path
    clip: Rect  # fractions of the page: left, top, right, bottom

    @property
    def aspect(self) -> float:
        """Width over height of the shown part, in the page's own units."""
        import pymupdf

        with pymupdf.open(self.pdf) as doc:
            page = doc[0].rect
        left, top, right, bottom = self.clip
        return (right - left) * page.width / ((bottom - top) * page.height)


def _figures_dir() -> Path:
    env = os.environ.get("PAPER_FIGURES_DIR")
    out = Path(env) if env else Path(__file__).resolve().parent / "figures"
    out.mkdir(parents=True, exist_ok=True)
    return out


# ------------------------------------------------------------------ renders


def _content_box(png: Path, zoom: Rect, pad: int = 12) -> Rect:
    """The non-white part of a render, cut to ``zoom``, as fractions of the page."""
    image = Image.open(png).convert("RGB")
    bbox = ImageChops.difference(image, Image.new("RGB", image.size, "white")).getbbox()
    left, top, right, bottom = bbox or (0, 0, image.width, image.height)
    left, top = max(left - pad, 0), max(top - pad, 0)
    right, bottom = min(right + pad, image.width), min(bottom + pad, image.height)
    w, h = right - left, bottom - top
    zl, zt, zr, zb = zoom
    return (
        (left + zl * w) / image.width,
        (top + zt * h) / image.height,
        (left + zr * w) / image.width,
        (top + zb * h) / image.height,
    )


def _time_figure(fig: go.Figure) -> go.Figure:
    """Fit the time chart to a thumbnail: ticks a reader can see, no axis titles
    (the panel's label says what the axes are)."""
    fig.update_xaxes(title_text="", tickfont_size=40, nticks=6, ticksuffix=" s")
    fig.update_yaxes(title_text="", tickfont_size=40, nticks=4)
    fig.update_layout(margin={"l": 10, "r": 10, "t": 10, "b": 10})
    return fig


def _render_views(workdir: Path) -> dict[str, View]:
    """Export the four Scanpath View panels through the API, as PDF and PNG."""
    words, fixations = paragraph_demo()
    trials = words[["participant_id", "trial_id", "text_id"]].drop_duplicates()
    trial = dict(
        trials[trials.text_id == TEXT][["participant_id", "trial_id"]].itertuples(
            index=False
        )
    )
    screen = {"canvas_size": figure_style.DEFAULT_FIGURE_SIZE, "fit_to_monitor": False}
    reader_1 = {
        "fixation_color": READER_COLORS[0],
        "saccade_color": READER_COLORS[0],
        "show_fixation_colorbar": False,
        "show_heatmap_colorbar": False,
    }
    reader = (words, fixations, READER, trial[READER])
    figures = {
        "scanpath": sps.plot_scanpath(*reader, show_words=False, **screen, **reader_1),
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
            **reader_1,
        ),
        "time": _time_figure(
            sps.plot_scanpath(
                *reader,
                x_field="@elapsed_seconds",
                y_field="x",
                canvas_size=(1500, 700),
                **reader_1,
            )
        ),
    }
    views = {}
    for name, fig in figures.items():
        png, pdf = workdir / f"{name}.png", workdir / f"{name}.pdf"
        save_figure(fig, str(png), scale=1)
        save_figure(fig, str(pdf))
        views[name] = View(pdf, _content_box(png, ZOOM.get(name, (0, 0, 1, 1))))
    return views


# --------------------------------------------------------------- drawing


class _Canvas:
    """Place things in inches from the figure's top-left corner."""

    def __init__(self, height: float) -> None:
        self.height = height
        self.fig = plt.figure(figsize=(WIDTH, height))
        self.slots: list[tuple[Rect, View]] = []  # inches: x, top, w, h

    def xy(self, x: float, y: float) -> tuple[float, float]:
        return x / WIDTH, 1 - y / self.height

    def text(self, x: float, y: float, s: str, **kw: object) -> None:
        self.fig.text(*self.xy(x, y), s, **kw)  # ty: ignore[invalid-argument-type]

    def box(self, rect: Rect, zorder: float = -1, **style: object) -> None:
        x, top, w, h = rect
        self.fig.add_artist(
            FancyBboxPatch(
                self.xy(x, top + h),
                w / WIDTH,
                h / self.height,
                boxstyle="round,pad=0,rounding_size=0.01",
                transform=self.fig.transFigure,
                zorder=zorder,
                **style,  # ty: ignore[invalid-argument-type]
            )
        )

    def card(self, top: float, height: float) -> None:
        self.box(
            (MARGIN, top, WIDTH - 2 * MARGIN, height), fc=PANEL_FILL, ec=RULE, lw=0.8
        )

    def heading(self, top: float, number: int, title: str, subtitle: str) -> None:
        x = MARGIN + PAD
        badge = {"boxstyle": "circle,pad=0.25", "fc": ACCENT, "ec": "none"}
        self.text(x + 0.06, top, str(number), ha="center", va="center", fontsize=9,
                  weight="bold", color="white", bbox=badge)  # fmt: skip
        self.text(
            x + 0.2, top, title, fontsize=10, weight="bold", color=INK, va="center"
        )
        self.text(x + 0.2, top + 0.18, subtitle, fontsize=7.5, color=MUTED, va="center")

    def arrow_down(self, top: float) -> None:
        self.fig.add_artist(
            FancyArrowPatch(
                self.xy(WIDTH / 2, top + 0.015),
                self.xy(WIDTH / 2, top + GAP - 0.015),
                transform=self.fig.transFigure,
                arrowstyle="-|>",
                mutation_scale=11,
                lw=1.5,
                color=ACCENT,
            )
        )

    def view(self, rect: Rect, view: View) -> None:
        """Reserve ``rect`` for a vector view, framed; it is placed after saving."""
        self.slots.append((rect, view))
        self.box(rect, fc="white", ec="none")

    def save(self, out: Path) -> None:
        """Save the frame, then place each view's PDF into its slot as vectors."""
        import pymupdf

        self.fig.savefig(out, metadata={"CreationDate": None})
        plt.close(self.fig)
        with pymupdf.open(out) as doc:
            page = doc[0]
            for (x, top, w, h), view in self.slots:
                with pymupdf.open(view.pdf) as src:
                    size = src[0].rect
                    left, upper, right, lower = view.clip
                    clip = pymupdf.Rect(
                        left * size.width,
                        upper * size.height,
                        right * size.width,
                        lower * size.height,
                    )
                    target = pymupdf.Rect(
                        x * 72, top * 72, (x + w) * 72, (top + h) * 72
                    )
                    page.show_pdf_page(target, src, 0, clip=clip)
            doc.save(out.with_suffix(".tmp.pdf"), garbage=4, deflate=True)
        out.with_suffix(".tmp.pdf").replace(out)


def _strip(
    canvas: _Canvas,
    top: float,
    heading: tuple[int, str, str],
    items: tuple[tuple[str, str], ...],
    right: float = WIDTH - MARGIN - PAD,
) -> None:
    """A short stage: its heading on the left, its items in columns up to ``right``."""
    canvas.card(top, STRIP_H)
    canvas.heading(top + 0.2, *heading)
    x0 = 1.75
    weights = [
        max(len(head), *map(len, detail.split("\n"))) + 4 for head, detail in items
    ]
    unit = (right - x0) / sum(weights)
    for k, (head, detail) in enumerate(items):
        x = x0 + sum(weights[:k]) * unit
        canvas.text(
            x, top + 0.2, head, fontsize=8, weight="bold", color=INK, va="center"
        )
        canvas.text(
            x, top + 0.31, detail, fontsize=7.3, color=MUTED, va="top", linespacing=1.3
        )


def _chips(
    canvas: _Canvas,
    at: tuple[float, float],
    labels: tuple[str, ...],
    *,
    optional: bool,
    joiner: str = "",
) -> list[Text]:
    """A row of rounded labels; an optional group's are dashed and muted.
    Returns the row's texts, joiners included."""
    x, y = at
    style = {
        "boxstyle": "round,pad=0.35,rounding_size=0.5",
        "fc": "white",
        "ec": MUTED if optional else ACCENT,
        "lw": 0.8,
        "ls": (0, (2.5, 1.5)) if optional else "-",
    }
    renderer = canvas.fig.canvas.get_renderer()  # ty: ignore[unresolved-attribute]
    texts = []
    for label in labels:
        text = canvas.fig.text(
            *canvas.xy(x, y),
            label,
            fontsize=7.5,
            color=MUTED if optional else INK,
            va="center",
            bbox=style,
        )
        texts.append(text)
        x += text.get_window_extent(renderer).width / canvas.fig.dpi + 0.12
        if joiner and label != labels[-1]:
            texts.append(
                canvas.fig.text(*canvas.xy(x - 0.02, y), joiner, fontsize=8, color=MUTED,
                                va="center", ha="center")
            )  # fmt: skip
            x += 0.1
    return texts


def _extent(canvas: _Canvas, artists: list[Text]) -> tuple[float, float, float, float]:
    """The inches box (left, top, right, bottom) around ``artists``, label boxes included."""
    renderer = canvas.fig.canvas.get_renderer()  # ty: ignore[unresolved-attribute]
    boxes = []
    for artist in artists:
        patch = artist.get_bbox_patch()
        artist.update_bbox_position_size(renderer)
        boxes.append(
            (patch or artist).get_window_extent(renderer)
            if patch is None
            else patch.get_window_extent(renderer)
        )
    dpi = canvas.fig.dpi
    return (
        min(b.x0 for b in boxes) / dpi,
        canvas.height - max(b.y1 for b in boxes) / dpi,
        max(b.x1 for b in boxes) / dpi,
        canvas.height - min(b.y0 for b in boxes) / dpi,
    )


def _load_strip(canvas: _Canvas, top: float) -> None:
    canvas.card(top, STRIP_H)
    canvas.heading(top + 0.2, 1, "Load", "Data Management")
    groups = (
        (1.75, "Recording and stimulus tables", ("Raw gaze", "Fixations", "AOIs"), False),
        (4.05, "Optional metadata", ("Participants", "Trials", "Texts"), True),
    )
    for x, title, labels, optional in groups:
        canvas.text(
            x, top + 0.2, title, fontsize=8, weight="bold", color=INK, va="center"
        )
        _chips(canvas, (x + 0.04, top + 0.42), labels, optional=optional)


def _export_strip(canvas: _Canvas, top: float) -> None:
    """Stage 3: the outputs, and a box saying the GUI, Python and the CLI draw the
    same figure (one pipeline behind three interfaces)."""
    outputs = (
        ("Figures", "PNG, SVG,\nPDF, HTML"),
        ("Replays", "GIF, MP4"),
        ("Link or settings file", "reopens the\nsame view"),
    )
    x = 4.7
    title = canvas.fig.text(*canvas.xy(x, top + 0.2), "Same figure from", fontsize=8,
                            weight="bold", color=INK, va="center")  # fmt: skip
    row = _chips(canvas, (x + 0.04, top + 0.43), ("GUI", "Python", "CLI"),
                 optional=False, joiner="=")  # fmt: skip
    # Fit the frame to its contents, then move both to the card's right edge.
    left, upper, right, lower = _extent(canvas, [title, *row])
    inset = 0.07
    shift = (WIDTH - MARGIN - PAD) - (right + inset)
    for artist in (title, *row):
        ax, ay = artist.get_position()
        artist.set_position((ax + shift / WIDTH, ay))
    canvas.box(
        (left + shift - inset, upper - inset, right - left + 2 * inset, lower - upper + 2 * inset),
        fc="white", ec=ACCENT, lw=0.8, zorder=-0.5,
    )  # fmt: skip
    _strip(
        canvas,
        top,
        (3, "Export", "Export and Share"),
        outputs,
        right=left + shift - 0.2,
    )


def _inspect_card(
    canvas: _Canvas, top: float, views: dict[str, View], height: float
) -> None:
    inner = WIDTH - 2 * (MARGIN + PAD)
    canvas.card(top, height)
    canvas.heading(top + 0.2, 2, "Inspect and compare", "Scanpath View")
    canvas.text(
        WIDTH - MARGIN - PAD, top + 0.2, "One reading; marker size shows fixation duration",
        fontsize=7.3, color=MUTED, va="center", ha="right",
    )  # fmt: skip
    x, y = MARGIN + PAD, top + HEAD
    hero_h = inner / views["scanpath"].aspect
    canvas.view((x, y, inner, hero_h), views["scanpath"])
    y += hero_h + 0.15
    canvas.text(x, y, "Other views of the same data, for example:", fontsize=7.3,
                color=MUTED, va="center")  # fmt: skip
    canvas.text(
        x + inner, y, MORE_VIEWS, fontsize=7.3, color=MUTED, va="center", ha="right"
    )
    y += 0.27
    thumbs = (
        ("compare", "Two readers"),
        ("heatmap", "Word heatmap"),
        ("time", "Position over time"),
    )
    gap = 0.15
    thumb_h = _thumb_height(views)
    tx = x
    for name, label in thumbs:
        w = thumb_h * views[name].aspect
        canvas.text(
            tx, y - 0.09, label, fontsize=7.5, weight="bold", color=INK, va="center"
        )
        if name == "compare":
            # The overlay's own legend lies outside the detail, so name the readers here.
            for k, color in enumerate(READER_COLORS):
                canvas.text(
                    tx + w - (1 - k) * 0.6, y - 0.09, f"● Reader {k + 1}",
                    fontsize=6.8, color=color, va="center", ha="right",
                )  # fmt: skip
        canvas.view((tx, y, w, thumb_h), views[name])
        tx += w + gap


def _thumb_height(views: dict[str, View]) -> float:
    """One height for the thumbnail row, each thumbnail as wide as its aspect asks."""
    inner = WIDTH - 2 * (MARGIN + PAD)
    return (inner - 2 * 0.15) / sum(
        views[n].aspect for n in ("compare", "heatmap", "time")
    )


def workflow_fig(views: dict[str, View], out: Path) -> None:
    plt.rcParams["font.family"] = "DejaVu Sans"
    plt.rcParams["pdf.fonttype"] = 42
    inner = WIDTH - 2 * (MARGIN + PAD)
    inspect_h = (
        HEAD + inner / views["scanpath"].aspect + 0.42 + _thumb_height(views) + PAD
    )
    canvas = _Canvas(2 * STRIP_H + 2 * GAP + inspect_h + 2 * MARGIN)

    top = MARGIN
    _load_strip(canvas, top)
    top += STRIP_H
    canvas.arrow_down(top)
    top += GAP
    _inspect_card(canvas, top, views, inspect_h)
    top += inspect_h
    canvas.arrow_down(top)
    top += GAP
    _export_strip(canvas, top)
    canvas.save(out)


def main() -> None:
    out = _figures_dir() / "fig_scanpath_studio_workflow.pdf"
    with tempfile.TemporaryDirectory() as tmp:
        workflow_fig(_render_views(Path(tmp)), out)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
