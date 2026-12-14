"""Draw the manuscript's overview figure: load → view and compare → summarize →
annotate, export and share, with the files that make each step reproducible.

Produces ``fig_scanpath_studio_workflow.pdf`` (into paper/figures, or
$PAPER_FIGURES_DIR). The views in the second and third bands are Scanpath
Studio's own PDF exports, rendered through the headless API from the sample data,
and placed into the figure as vector graphics.

Run from the repo root:  uv run --with pymupdf python paper/paper_fig_workflow.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
import plotly.graph_objects as go
from matplotlib.lines import Line2D
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch
from matplotlib.text import Text
from PIL import Image, ImageChops

import scanpath_studio as sps
from scanpath_studio import aggregation, figure_style
from scanpath_studio.api import plot_corpus_figure, save_figure

sys.path.insert(0, str(Path(__file__).resolve().parent))
from paper_figs import paragraph_demo

INK = "#1f2d3a"
MUTED = "#5b6770"
RULE = "#c9d1d6"
ACCENT = "#0f7466"
PANEL_FILL = "#f6f8f8"

TEXT = "2_2_4_Ele"  # a four-line paragraph read by both sample participants
READER = "l7_183"  # Trial 1's participant, also the trial drawn alone
OTHER = "l37_273"
Rect = tuple[float, float, float, float]
# The overlay and heatmap thumbnails show the left end of the paragraph's first
# three lines, at a size where the words can be read.
DETAIL: Rect = (0, 0.02, 0.5, 0.78)
ZOOM: dict[str, Rect] = {"compare": DETAIL, "heatmap": DETAIL}
# compare_scanpaths' colors for the first and second trial; Trial 1's is also
# the single-trial views' color, so the views read as the same trial.
TRIAL_COLORS = ("#1f77b4", "#e45756")
MORE_VIEWS = "and more: Illustration, Animation, raw gaze"
MEASURE = aggregation.MEASURES["tfd"]
MEASURE_NOTE = "Mean total fixation duration per word (ms)"
OVERVIEW_ROWS = 6  # texts in the overview thumbnail, enough to read as a ranking

WIDTH = 6.27  # in, the manuscript's text width
MARGIN = 0.03  # in, between the figure edge and a card
PAD = 0.12  # in, inside a card
GAP = 0.17  # in, between cards, where the arrows are
HEAD = 0.42  # in, from a card's top to its content
RAIL_W = 1.16  # in, the reproducibility rail beside the four cards
RAIL_GAP = 0.1  # in, between the cards and the rail
CARD_W = WIDTH - 2 * MARGIN - RAIL_GAP - RAIL_W
CARD_RIGHT = MARGIN + CARD_W
INNER = CARD_W - 2 * PAD  # a card's content width
LOAD_H = 0.9  # in, the Load card
SUMMARY_THUMB_H = 0.72  # in, the Corpus Analysis thumbnails
SUMMARY_H = HEAD + 0.22 + SUMMARY_THUMB_H + PAD  # in, the Summarize card
EXPORT_H = 0.93  # in, the last card
THUMB_GAP = 0.15  # in, between thumbnails in a row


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


def _thumbnail(fig: go.Figure, tick_size: int, **layout: object) -> go.Figure:
    """Fit a chart to a thumbnail: ticks a reader can see, and no titles (the
    panel's label says what the chart shows)."""
    fig.update_xaxes(title_text="", tickfont_size=tick_size)
    fig.update_yaxes(title_text="", tickfont_size=tick_size)
    fig.update_layout(
        title_text="", margin={"l": 10, "r": 10, "t": 10, "b": 10}, **layout
    )
    return fig


def _scanpath_views(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> dict[str, go.Figure]:
    """The Scanpath View band: one trial, then three other views of the same text."""
    trials = words[["participant_id", "trial_id", "text_id"]].drop_duplicates()
    trial = dict(
        trials[trials.text_id == TEXT][["participant_id", "trial_id"]].itertuples(
            index=False
        )
    )
    screen = {"canvas_size": figure_style.DEFAULT_FIGURE_SIZE, "fit_to_monitor": False}
    trial_1 = {
        "fixation_color": TRIAL_COLORS[0],
        "saccade_color": TRIAL_COLORS[0],
        "show_fixation_colorbar": False,
        "show_heatmap_colorbar": False,
    }
    reader = (words, fixations, READER, trial[READER])
    time = sps.plot_scanpath(
        *reader,
        x_field="@elapsed_seconds",
        y_field="x",
        canvas_size=(1500, 700),
        marker_size_range=(4, 4),
        **trial_1,
    )
    time.update_xaxes(nticks=6, ticksuffix=" s")
    time.update_yaxes(nticks=4)
    return {
        "scanpath": sps.plot_scanpath(*reader, show_words=False, **screen, **trial_1),
        "compare": sps.compare_scanpaths(
            words,
            fixations,
            (READER, trial[READER]),
            (OTHER, trial[OTHER]),
            labels=("Trial 1", "Trial 2"),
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
            **trial_1,
        ),
        "time": _thumbnail(time, 40),
    }


def _corpus_views() -> dict[str, go.Figure]:
    """The Corpus Analysis band: the measure by text, and word by word along one text.

    Corpus Analysis summarizes every screen of a trial, so the overview reads the
    whole sample data, as the app's own overview does; the profile follows the
    paragraph the band above draws."""
    words, _ = sps.load_sample_data(names="canonical")
    overview = aggregation.corpus_overview(words, MEASURE, "text").head(OVERVIEW_ROWS)
    by_text = plot_corpus_figure(
        overview,
        kind="overview",
        series_col=overview.columns[0],
        canvas_width=1000,
        base_font_size=30,
    )
    by_text.update_traces(marker_size=18, error_x_thickness=3, error_x_width=8)
    # The interquartile band stays within the observed values, as the overview's
    # range does; a standard-deviation band around two readers dips below zero.
    profile = aggregation.cohort_word_profile(
        words, "text_id", TEXT, MEASURE, spread="IQR", screen_id="Paragraph"
    )
    along_text = plot_corpus_figure(profile, kind="profile", canvas_width=1000)
    return {
        "by_text": _thumbnail(by_text, 30, height=420),
        "along_text": _thumbnail(along_text, 30, height=420, showlegend=False),
    }


def _render_views(workdir: Path) -> dict[str, View]:
    """Export every panel through the API, as PDF and PNG."""
    words, fixations = paragraph_demo()
    figures = _scanpath_views(words, fixations) | _corpus_views()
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

    def text(self, x: float, y: float, s: str, **kw: object) -> Text:
        # The keywords are Matplotlib's own, passed through untyped.
        return self.fig.text(*self.xy(x, y), s, **kw)  # ty: ignore[invalid-argument-type] — passed through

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
        self.box((MARGIN, top, CARD_W, height), fc=PANEL_FILL, ec=RULE, lw=0.8)

    def heading(self, top: float, number: int, title: str, subtitle: str) -> None:
        x = MARGIN + PAD
        badge = {"boxstyle": "circle,pad=0.25", "fc": ACCENT, "ec": "none"}
        self.text(x + 0.06, top, str(number), ha="center", va="center", fontsize=9,
                  weight="bold", color="white", bbox=badge)  # fmt: skip
        self.text(
            x + 0.2, top, title, fontsize=10, weight="bold", color=INK, va="center"
        )
        self.text(x + 0.2, top + 0.18, subtitle, fontsize=7.5, color=MUTED, va="center")

    def label(self, x: float, y: float, s: str, **kw: object) -> Text:
        """A panel's or a group's bold label."""
        style = {"fontsize": 7.5, "weight": "bold", "color": INK, "va": "center"}
        return self.text(x, y, s, **(style | kw))

    def note(self, x: float, y: float, s: str, **kw: object) -> Text:
        """A muted line of small print."""
        style = {"fontsize": 7, "color": MUTED, "va": "center"}
        return self.text(x, y, s, **(style | kw))

    def arrow_down(self, top: float) -> None:
        x = MARGIN + CARD_W / 2
        self.fig.add_artist(
            FancyArrowPatch(
                self.xy(x, top + 0.015),
                self.xy(x, top + GAP - 0.015),
                transform=self.fig.transFigure,
                arrowstyle="-|>",
                mutation_scale=11,
                lw=1.5,
                color=ACCENT,
            )
        )

    def line(self, start: tuple[float, float], end: tuple[float, float]) -> None:
        (x0, y0), (x1, y1) = self.xy(*start), self.xy(*end)
        self.fig.add_artist(
            Line2D(
                (x0, x1),
                (y0, y1),
                transform=self.fig.transFigure,
                color=ACCENT,
                lw=0.9,
                marker="o",
                markersize=2.4,
                markevery=[0],
            )
        )

    def extent(self, artists: list[Text]) -> Rect:
        """The inches box (left, top, right, bottom) around ``artists``, label boxes included."""
        # The Agg canvas has a renderer; the canvas base class does not declare one.
        renderer = self.fig.canvas.get_renderer()  # ty: ignore[unresolved-attribute] — Agg canvas
        boxes = []
        for artist in artists:
            patch = artist.get_bbox_patch()
            artist.update_bbox_position_size(renderer)
            boxes.append((patch or artist).get_window_extent(renderer))
        dpi = self.fig.dpi
        return (
            min(b.x0 for b in boxes) / dpi,
            self.height - max(b.y1 for b in boxes) / dpi,
            max(b.x1 for b in boxes) / dpi,
            self.height - min(b.y0 for b in boxes) / dpi,
        )

    def align_right(self, artists: list[Text], right: float) -> None:
        """Move ``artists`` together so that their right edge is at ``right``."""
        shift = (right - self.extent(artists)[2]) / WIDTH
        for artist in artists:
            x, y = artist.get_position()
            artist.set_position((x + shift, y))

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


def _chips(
    canvas: _Canvas,
    at: tuple[float, float],
    labels: tuple[str, ...],
    *,
    optional: bool = False,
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
        text = canvas.text(
            x, y, label, fontsize=7, color=MUTED if optional else INK, va="center",
            bbox=style,
        )  # fmt: skip
        texts.append(text)
        x += text.get_window_extent(renderer).width / canvas.fig.dpi + 0.12
        if joiner and label != labels[-1]:
            texts.append(
                canvas.text(x - 0.01, y, joiner, fontsize=8, color=MUTED, va="center",
                            ha="center")
            )  # fmt: skip
            x += 0.11
    return texts


def _load_card(canvas: _Canvas, top: float) -> float:
    """Step 1: the tables a researcher brings and the two things the import asks.
    Returns the height at which the setup file leaves the card."""
    canvas.card(top, LOAD_H)
    canvas.heading(top + 0.2, 1, "Load", "Data Management")
    groups = (
        (1.4, "Recording and stimulus tables", ("Raw gaze", "Fixations", "AOIs"), False),
        (3.33, "Optional metadata", ("Participants", "Trials", "Texts"), True),
    )  # fmt: skip
    for x, title, labels, optional in groups:
        canvas.label(x, top + 0.14, title)
        _chips(canvas, (x + 0.04, top + 0.35), labels, optional=optional)
    y = top + 0.68
    canvas.label(1.4, y, "At import")
    _chips(canvas, (2.04, y), ("Column mapping", "Recording setup"), joiner="+")
    return y


def _view_card(
    canvas: _Canvas, top: float, views: dict[str, View], height: float
) -> float:
    """Step 2: how trials are found, one trial's scanpath, and three other views.
    Returns the height at which the settings file leaves the card."""
    canvas.card(top, height)
    canvas.heading(top + 0.2, 2, "View and compare", "Scanpath View")
    found_by = [
        canvas.note(3.0, top + 0.2, "Find trials by"),
        *_chips(canvas, (3.78, top + 0.2), ("metadata", "statistics", "annotations")),
    ]
    canvas.align_right(found_by, CARD_RIGHT - PAD)
    x, y = MARGIN + PAD, top + HEAD
    hero_h = INNER / views["scanpath"].aspect
    canvas.view((x, y, INNER, hero_h), views["scanpath"])
    settings_y = y + hero_h / 2
    y += hero_h + 0.14
    canvas.note(x, y, "One trial as a scanpath; marker size shows fixation duration")
    y += 0.3
    thumbs = (
        ("compare", "Compare trials"),
        ("heatmap", "Heatmap"),
        ("time", "Gaze over time"),
    )
    thumb_h = _thumb_height(views)
    tx = x
    for name, label in thumbs:
        w = thumb_h * views[name].aspect
        canvas.label(tx, y - 0.09, label)
        canvas.view((tx, y, w, thumb_h), views[name])
        tx += w + THUMB_GAP
    # The overlay's own legend lies outside the detail, so name the trials here.
    for k, color in enumerate(TRIAL_COLORS):
        canvas.note(x + 0.52 * k, y + thumb_h + 0.13, f"● Trial {k + 1}", color=color)
    canvas.note(x + INNER, y + thumb_h + 0.13, MORE_VIEWS, ha="right")
    return settings_y


def _thumb_height(views: dict[str, View]) -> float:
    """One height for the thumbnail row, each thumbnail as wide as its aspect asks."""
    return (INNER - 2 * THUMB_GAP) / sum(
        views[n].aspect for n in ("compare", "heatmap", "time")
    )


def _view_card_height(views: dict[str, View]) -> float:
    return HEAD + INNER / views["scanpath"].aspect + 0.44 + _thumb_height(views) + 0.26


def _summary_card(canvas: _Canvas, top: float, views: dict[str, View]) -> float:
    """Step 3: two Corpus Analysis summaries of the trials selected in step 2.
    Returns the height at which the recipe leaves the card."""
    canvas.card(top, SUMMARY_H)
    canvas.heading(top + 0.2, 3, "Summarize", "Corpus Analysis")
    canvas.note(
        CARD_RIGHT - PAD, top + 0.2, "Same trial selection as in step 2", ha="right"
    )
    canvas.note(CARD_RIGHT - PAD, top + 0.36, MEASURE_NOTE, ha="right", fontsize=6.5)
    x, y = MARGIN + PAD, top + HEAD + 0.22
    for name, label in (("by_text", "By text"), ("along_text", "Along a text")):
        w = SUMMARY_THUMB_H * views[name].aspect
        canvas.label(x, y - 0.09, label)
        canvas.view((x, y, w, SUMMARY_THUMB_H), views[name])
        x += w + THUMB_GAP
    canvas.label(x, y - 0.09, "Also by")
    for k, grouping in enumerate(("participant", "word property", "two groups")):
        _chips(canvas, (x + 0.04, y + 0.12 + 0.24 * k), (grouping,))
    return y + SUMMARY_THUMB_H / 2


def _export_card(canvas: _Canvas, top: float) -> float:
    """Step 4: what leaves the tool. Returns the height at which the figure's
    code leaves the card."""
    canvas.card(top, EXPORT_H)
    canvas.heading(
        top + 0.2, 4, "Annotate, export and share", "Annotations, Export, Share"
    )
    items = (
        ("Annotations", "stars, tags,\nnotes"),
        ("Figures", "PNG, SVG,\nPDF, HTML"),
        ("Replays", "GIF, MP4,\nHTML"),
        ("Many trials", "one ZIP file"),
        ("Link", "reopens a trial\nand its view"),
    )  # fmt: skip
    weights = [
        max(len(head), *map(len, detail.split("\n"))) + 3 for head, detail in items
    ]
    unit = INNER / sum(weights)
    y = top + 0.53
    for k, (head, detail) in enumerate(items):
        x = MARGIN + PAD + sum(weights[:k]) * unit
        canvas.label(x, y, head)
        canvas.note(x, y + 0.1, detail, va="top", linespacing=1.3)
    return y


def _rail(
    canvas: _Canvas, height: float, files: tuple[tuple[float, str, str], ...]
) -> None:
    """The reproducibility rail: one pipeline behind three interfaces, and the file
    each step leaves behind, level with the card it comes from."""
    x = CARD_RIGHT + RAIL_GAP
    canvas.box((x, MARGIN, RAIL_W, height), fc="white", ec=ACCENT, lw=0.8)
    cx = x + RAIL_W / 2
    canvas.text(cx, MARGIN + 0.16, "Reproducibility", fontsize=8.5, weight="bold",
                color=ACCENT, va="center", ha="center")  # fmt: skip
    canvas.text(cx, MARGIN + 0.33, "GUI = Python = CLI", fontsize=7, weight="bold",
                color=INK, va="center", ha="center")  # fmt: skip
    canvas.note(cx, MARGIN + 0.46, "one pipeline", ha="center", fontsize=6.5)
    for y, name, records in files:
        canvas.line((CARD_RIGHT, y), (x + 0.1, y))
        canvas.label(x + 0.16, y, name)
        canvas.note(
            x + 0.16, y + 0.09, records, fontsize=6.3, va="top", linespacing=1.25
        )


def workflow_fig(views: dict[str, View], out: Path) -> None:
    plt.rcParams["font.family"] = "DejaVu Sans"
    plt.rcParams["pdf.fonttype"] = 42
    view_h = _view_card_height(views)
    cards_h = LOAD_H + view_h + SUMMARY_H + EXPORT_H + 3 * GAP
    canvas = _Canvas(cards_h + 2 * MARGIN)

    top = MARGIN
    setup_y = _load_card(canvas, top)
    top += LOAD_H
    canvas.arrow_down(top)
    top += GAP
    settings_y = _view_card(canvas, top, views, view_h)
    top += view_h
    canvas.arrow_down(top)
    top += GAP
    recipe_y = _summary_card(canvas, top, views)
    top += SUMMARY_H
    canvas.arrow_down(top)
    top += GAP
    code_y = _export_card(canvas, top)
    _rail(
        canvas,
        cards_h,
        (
            (setup_y, "Setup file", "how the data\nwere read"),
            (settings_y, "Settings file", "how a figure\nwas drawn"),
            (recipe_y, "Recipe", "how a summary\nwas computed"),
            (code_y, "Figure code", "Python or a CLI call\nthat redraws it"),
        ),
    )
    canvas.save(out)


def main() -> None:
    out = _figures_dir() / "fig_scanpath_studio_workflow.pdf"
    with tempfile.TemporaryDirectory() as tmp:
        workflow_fig(_render_views(Path(tmp)), out)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
