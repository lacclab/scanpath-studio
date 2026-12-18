"""Draw the manuscript's overview figure: load, then view and compare single
trials and summarize the corpus, then annotate, export and share.

Produces ``fig_scanpath_studio_workflow.pdf`` (into paper/figures, or
$PAPER_FIGURES_DIR). The views in the two middle blocks are Scanpath Studio's own
PDF exports, rendered through the headless API from the sample data, and placed
into the figure as vector graphics. The icons are Phosphor's (MIT), read from the
font file qtawesome ships; nothing of Qt is imported.

Run from the repo root:
  uv run --with pymupdf --with matplotlib --with qtawesome python paper/paper_fig_workflow.py
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
import tempfile
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from matplotlib import font_manager
from matplotlib.font_manager import FontProperties
from matplotlib.lines import Line2D
from matplotlib.patches import Circle, FancyArrowPatch, FancyBboxPatch
from matplotlib.text import Text
from PIL import Image, ImageChops

import scanpath_studio as sps
from scanpath_studio import aggregation, figure_style
from scanpath_studio.api import plot_corpus_figure, save_figure

sys.path.insert(0, str(Path(__file__).resolve().parent))
from paper_figs import paragraph_demo

INK = "#111111"
MUTED = "#555555"
NAVY = "#1f3864"  # the block headers
FRAME = "#222222"
# Carlito is metric-compatible with Calibri; the first one installed is used.
FONTS = ("Carlito", "Calibri", "DejaVu Sans")

TEXT = "2_2_4_Ele"  # a paragraph both sample participants read; its layout is kept
READER = "l7_183"  # Trial 1's participant, also the trial drawn alone
OTHER = "l37_273"
# The made-up text the scanpath views draw, one string per line, set in the
# study's monospace layout (its left edge, character width and line box).
SENTENCE = ("The farmers built a new fence", "to keep the wolves out.")
Rect = tuple[float, float, float, float]
# compare_scanpaths' colors for the first and second trial; Trial 1's is also
# the single-trial views' color, so the views read as the same trial.
TRIAL_COLORS = ("#1f77b4", "#e45756")
# The views under the scanpath, two to a row.
GRID = (
    {"compare": "Compare trials", "heatmap": "Heatmap"},
    {"time": "Gaze over time", "illustration": "Illustration"},
)
N_OPTIONS = "100+"  # api.figure_options() lists 107
N_CORPUS_VIEWS = "20+"  # Corpus Analysis renders 27 charts and tables
MEASURE = aggregation.MEASURES["tfd"]
GROUPS = ("L1", "L2")  # the example study's reader groups, as its data names them
GROUP_LABELS = ("Native", "Non-native")  # and as the figure names them
GROUP_TEXT = "bees"  # the example text the two groups are drawn along
GROUP_WORDS = 25  # its first words: enough to see the two groups part

WIDTH = 6.27  # in, the manuscript's text width
MARGIN = 0.02  # in, between the figure edge and a block
PAD = 0.08  # in, inside a block
ARROW = 0.2  # in, between columns, where the arrows are
LOAD_W = 1.22  # in, the Load block
EXPORT_W = 1.27  # in, the Export block
MID_W = WIDTH - 2 * MARGIN - LOAD_W - EXPORT_W - 2 * ARROW  # in, the two view blocks
MID_X = MARGIN + LOAD_W + ARROW
INNER = MID_W - 2 * PAD  # a view block's content width
TITLE_H = 0.27  # in, a block's title above it
ROW_H = 0.2  # in, a row of icon-labelled items in a view block
LABEL_H = 0.15  # in, a thumbnail's label above it
BAR_H = 0.17  # in, a navy header bar
THUMB_GAP = 0.1  # in, between thumbnails in a row
BLOCK_GAP = 0.08  # in, between the two middle blocks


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


@cache
def _icons() -> tuple[FontProperties, dict[str, str]]:
    """Phosphor's font and its name → glyph map, from qtawesome's package folder."""
    spec = importlib.util.find_spec("qtawesome")
    if spec is None or not spec.submodule_search_locations:
        raise SystemExit("The icons need qtawesome: add `--with qtawesome` to uv run.")
    fonts = Path(next(iter(spec.submodule_search_locations))) / "fonts"
    charmap = json.loads(next(fonts.glob("phosphor-charmap-*.json")).read_text())
    glyphs = {name: chr(int(code, 16)) for name, code in charmap.items()}
    return FontProperties(fname=next(fonts.glob("phosphor-*.ttf"))), glyphs


# ------------------------------------------------------------------ renders


def _content_box(png: Path, pad: int = 20, edge: int = 4) -> Rect:
    """The non-white part of a render, as fractions of the page.

    The outermost ``edge`` pixels are left out of the search, since a scanpath's
    canvas has a frame around the whole page."""
    image = Image.open(png).convert("RGB")
    inner = image.crop((edge, edge, image.width - edge, image.height - edge))
    bbox = ImageChops.difference(inner, Image.new("RGB", inner.size, "white")).getbbox()
    left, top, right, bottom = (
        (bbox[0] + edge, bbox[1] + edge, bbox[2] + edge, bbox[3] + edge)
        if bbox
        else (0, 0, image.width, image.height)
    )
    left, top = max(left - pad, 0), max(top - pad, 0)
    right, bottom = min(right + pad, image.width), min(bottom + pad, image.height)
    return (
        left / image.width,
        top / image.height,
        right / image.width,
        bottom / image.height,
    )


def _unjoined(s: str) -> str:
    """``s`` with each t that a letter follows in a span of its own.

    The browser that renders Plotly's PDFs sets Carlito's ligatures, and a PDF
    reader extracts its "ti" as one unknown character, so "Position" can't be
    searched or copied. A ligature does not form across two spans; the span's
    style restates the default, so the text looks the same."""
    return re.sub(r"t(?=[a-z])", '<span style="font-style:normal">t</span>', s)


def _y_title_above(fig: go.Figure, title: str, font_size: int) -> go.Figure:
    """The y-axis title as one line above the plot, starting over the tick
    labels: a rotated title longer than a short panel is tall won't fit."""
    fig.add_annotation(
        text=_unjoined(title),
        xref="paper",
        yref="paper",
        x=0,
        y=1,
        xanchor="left",
        yanchor="bottom",
        xshift=-1.7 * font_size,  # back over three-digit tick labels
        yshift=4,
        showarrow=False,
        font={"family": ", ".join(FONTS), "size": font_size, "color": INK},
    )
    return fig.update_layout(margin_t=round(1.5 * font_size))


def _thumbnail(
    fig: go.Figure,
    x_title: str,
    y_title: str = "",
    nticks: int = 5,
    font_size: int = 60,
    **layout: object,
) -> go.Figure:
    """Fit a chart to a thumbnail: no chart title (the panel's label says what it
    shows), short axis titles, and ticks in the figure's own font at a size that
    reads once the chart is scaled down (``font_size`` px on the chart's canvas)."""
    font = {"family": ", ".join(FONTS), "size": font_size, "color": INK}
    x_title, y_title = _unjoined(x_title), _unjoined(y_title)
    fig.update_xaxes(title_text=x_title, title_font=font, tickfont=font, nticks=nticks)
    fig.update_yaxes(title_text=y_title, title_font=font, tickfont=font, nticks=nticks)
    fig.update_layout(
        title_text="", margin={"l": 10, "r": 20, "t": 10, "b": 10}, **layout
    )
    return fig


# Two made-up readings of SENTENCE, as (word number, where in the word from its
# left edge, duration in ms): a careful reader who refixates and regresses, and a
# fast one who skips and regresses once. Made up so each view shows its point.
# Words: The 1, farmers 2, built 3, a 4, new 5, fence 6 / to 7, keep 8, the 9,
# wolves 10, out. 11.
READINGS: dict[str, tuple[tuple[int, float, int], ...]] = {
    READER: (
        (1, 0.5, 120), (2, 0.35, 260), (3, 0.2, 340), (5, 0.45, 180),
        (3, 0.85, 220), (6, 0.5, 300),
        (8, 0.4, 280), (10, 0.35, 380), (10, 0.75, 160), (11, 0.4, 240),
    ),
    OTHER: (
        (2, 0.4, 160), (3, 0.5, 230), (6, 0.4, 300), (2, 0.6, 130),
        (6, 0.5, 190), (8, 0.5, 250), (10, 0.4, 320), (11, 0.3, 170),
    ),
}  # fmt: skip
SACCADE_MS = 30
LINE_BOX = 64  # px of each word box kept, of the study's 111
# Fixation size by duration: 100 to 400 ms drawn 8 to 40 px, linearly, so the
# made-up durations' spread shows at thumbnail size.
SIZE_BY_DURATION = {
    "marker_size_range": (8, 40),
    "marker_size_scale": "linear",
    "marker_duration_range": (100, 400),
}
Y_JITTER = (
    -6,
    4,
    -2,
    7,
    0,
    -5,
    3,
    -3,
    6,
    -1,
    2,
    -4,
)  # px, so a line isn't ruler-straight


def _made_up_reading(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """``SENTENCE`` laid out as the study lays out ``TEXT``, and ``READINGS`` of it.

    Each made-up word and fixation copies a real one of its trial for the columns
    the plots don't read, so the tables keep the shape the API loaded. The lines
    sit closer than the study's double spacing: each box keeps the middle
    ``LINE_BOX`` px of the study's line height, and the next line starts below it."""
    text = words[words["text_id"].eq(TEXT)].sort_values("word_id")
    first = text[text["word_id"].eq(text["word_id"].min())]
    char_w = float((first["width"] / (first["text"].str.len() + 1)).iloc[0])
    left = float(first["x"].iloc[0])
    top = float(first["y"].iloc[0] + (first["height"].iloc[0] - LINE_BOX) / 2)
    made = []
    for template in first.itertuples(index=False):
        word_id = 0
        for line, line_text in enumerate(SENTENCE):
            x = left
            for token in line_text.split():
                word_id += 1
                width = (len(token) + 1) * char_w
                made.append(template._asdict() | {
                    "word_id": word_id, "text": token, "line_idx": line + 1,
                    "word_length": len(token), "x": x, "y": top + line * LINE_BOX,
                    "width": width, "height": LINE_BOX,
                })  # fmt: skip
                x += width
    kept = pd.DataFrame(made, columns=words.columns)
    rows = []
    for participant, reading in READINGS.items():
        trial_words = kept[kept["participant_id"].eq(participant)].set_index("word_id")
        trial = trial_words["trial_id"].iloc[0]
        template = fixations[fixations["trial_id"].eq(trial)].iloc[0]
        start = 0
        for k, (word_id, where, duration) in enumerate(reading):
            word = trial_words.loc[word_id]
            row = template.copy()
            row["x"] = word["x"] + where * word["width"]
            row["y"] = word["y"] + 0.5 * word["height"] + Y_JITTER[k % len(Y_JITTER)]
            row["duration_ms"], row["timestamp_ms"] = duration, start
            row["fixation_id"] = row["order_in_trial"] = k + 1
            row["word_id"] = float(word_id)
            rows.append(row)
            start += duration + SACCADE_MS
    return kept, pd.DataFrame(rows).reset_index(drop=True)


def _scanpath_views(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> dict[str, go.Figure]:
    """The view block: a made-up trial, and four other views of it."""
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
    words, fixations = _made_up_reading(words, fixations)
    reader = (words, fixations, READER, trial[READER])
    # Drawn about as wide for its height as the two lines, so it sits in the grid.
    time = sps.plot_scanpath(
        *reader,
        x_field="@elapsed_seconds",
        y_field="x",
        canvas_size=(1600, 440),
        marker_size_range=(6, 6),
        **trial_1,
    )
    # Whole seconds up to 3 s, past the last fixation, so the axis ends on a tick.
    time.update_xaxes(ticksuffix=" s", range=[-0.05, 3.05], tickmode="linear",
                      tick0=0, dtick=1)  # fmt: skip
    return {
        "scanpath": sps.plot_scanpath(
            *reader,
            show_words=False,
            **SIZE_BY_DURATION,
            **screen,
            **trial_1,
        ),
        "compare": sps.compare_scanpaths(
            words,
            fixations,
            (READER, trial[READER]),
            (OTHER, trial[OTHER]),
            labels=("Trial 1", "Trial 2"),
            show_words=False,
            show_legend=False,
            # Two overlaid readings: the words become light blocks, so the two
            # scanpaths drawn over them carry the comparison.
            redact_text=True,
            text_color="#d9d9d9",
            saccade_opacity=0.8,
            fixation_opacity=1.0,
            **SIZE_BY_DURATION,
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
        # Right margin room for the last tick's label, "3 s", centered on the edge.
        "time": _y_title_above(
            _thumbnail(time, "", nticks=3, font_size=84), "Position (px)", 84
        ).update_layout(margin_r=70),
        "illustration": _headroom(
            sps.plot_scanpath(
                *reader,
                illustration=True,
                illustration_label="hide",
                fixation_snap_position=-0.3,
                show_order=True,
                order_font_size=44,
                show_saccade_arrows=True,
                saccade_arrow_size=18,
                # The panel's own frame stands in for the plot's border, which
                # the headroom would leave as a second line under it.
                show_plot_frame=False,
                **screen,
            )
        ),
    }


def _headroom(fig: go.Figure, px: float = 50) -> go.Figure:
    """Extend a screen chart ``px`` above its top, and the figure's height with
    it, so an arc that rises above the text (a return sweep) isn't cut flat by
    the plot's edge."""
    bottom, top = fig.layout.yaxis.range  # screen y: the range runs top-down
    span = bottom - top
    fig.update_yaxes(range=[bottom, top - px])
    return fig.update_layout(height=round(fig.layout.height * (span + px) / span))


GROUP_COLORS = ("#55a868", "#dd8452")  # the two reader groups, apart from the trials'


def _corpus_views() -> dict[str, go.Figure]:
    """The Corpus Analysis block: the measure by text, and word by word along one
    text for two reader groups, from the example study (L1 and L2 readers)."""
    words, _ = sps.load_example_data(names="canonical")
    overview = aggregation.corpus_overview(words, MEASURE, "text")
    # Generic names: the example study's text titles mean nothing to a reader.
    overview[overview.columns[0]] = [f"Text {k}" for k in range(1, len(overview) + 1)]
    by_text = plot_corpus_figure(
        overview, kind="overview", series_col=overview.columns[0], canvas_width=1000
    )
    by_text.update_traces(marker_size=18, error_x_thickness=3, error_x_width=8)
    profiles = [
        aggregation.cohort_word_profile(
            words[words["reader_group"].eq(group)], "text_id", GROUP_TEXT, MEASURE
        ).assign(series=label)
        for group, label in zip(GROUPS, GROUP_LABELS, strict=True)
    ]
    profile = pd.concat(profiles)
    profile = profile[profile["word_id"].le(GROUP_WORDS)]
    along_text = plot_corpus_figure(
        profile, kind="profile", canvas_width=1000, colors=GROUP_COLORS
    )
    # Headroom above the bands for the group key drawn over the chart's corner.
    along_text.update_yaxes(range=[0, 1.3 * profile["hi"].max()])
    return {
        "by_text": _thumbnail(by_text, "", height=480),
        "along_text": _y_title_above(
            _thumbnail(along_text, "", height=480, showlegend=False),
            "Reading time (ms)",
            60,
        ).update_yaxes(nticks=3),  # a short plot: three ticks read, five crowd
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
        views[name] = View(pdf, _content_box(png))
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

    def line(self, x: float, y: float, s: str, size: float, **kw: object) -> Text:
        """Text whose capitals are centered on ``y``.

        Matplotlib's ``va="center"`` centers the line's full height, descender
        room included, which sets capitals and lowercase visibly high in a box."""
        cap = 0.64 * size / 72  # in, Carlito's cap height
        return self.text(x, y + cap / 2, s, fontsize=size, va="baseline", **kw)

    def width(self, artist: Text) -> float:
        renderer = self.fig.canvas.get_renderer()  # ty: ignore[unresolved-attribute] — Agg canvas
        return artist.get_window_extent(renderer).width / self.fig.dpi

    def box(self, rect: Rect, zorder: float = -1, **style: object) -> None:
        x, top, w, h = rect
        self.fig.add_artist(
            FancyBboxPatch(
                self.xy(x, top + h),
                w / WIDTH,
                h / self.height,
                boxstyle="square,pad=0",
                transform=self.fig.transFigure,
                zorder=zorder,
                **style,  # ty: ignore[invalid-argument-type]
            )
        )

    def block(self, rect: Rect, number: str, title: str, page: str = "") -> None:
        """A framed block with its title above it: number, title, the app's page."""
        x, top = rect[:2]
        self.box(rect, fc="none", ec=FRAME, lw=1.0)
        y = top - TITLE_H / 2 - 0.01
        badge = (x + 0.08, self.height - y)  # inches from the bottom-left corner
        self.fig.add_artist(
            Circle(badge, 0.075, transform=self.fig.dpi_scale_trans, fc=NAVY, ec="none")
        )
        # Two characters (2a) set smaller, to stay inside the badge.
        self.line(x + 0.08, y, number, 7.5 if len(number) == 1 else 6.3,
                  ha="center", weight="bold", color="white")  # fmt: skip
        head = self.line(x + 0.2, y, title, 10.5, weight="bold", color=INK)
        if page:
            self.line(x + 0.26 + self.width(head), y, page, 8, color=MUTED,
                      style="italic")  # fmt: skip

    def bar(self, x: float, top: float, w: float, s: str) -> float:
        """A navy header across a block; returns the y below it."""
        self.box((x, top, w, BAR_H), zorder=0, fc=NAVY, ec="none")
        self.line(x + w / 2, top + BAR_H / 2, s, 8, ha="center", weight="bold",
                  color="white")  # fmt: skip
        return top + BAR_H

    def icon(
        self, x: float, y: float, name: str, size: float = 9, **kw: object
    ) -> Text:
        """A Phosphor icon centered on (x, y)."""
        font, glyphs = _icons()
        style = {"color": NAVY, "ha": "center", "va": "center"} | kw
        return self.text(x, y, glyphs[name], fontproperties=font, fontsize=size,
                         **style)  # fmt: skip

    def measure(self, s: str, size: float, **kw: object) -> float:
        """The width of ``s`` set at ``size``, in inches."""
        text = self.text(0, 0, s, fontsize=size, **kw)
        width = self.width(text)
        text.remove()
        return width

    def item(self, x: float, y: float, icon: str, label: str, size: float = 8) -> float:
        """An icon and its label; returns the x after them."""
        self.icon(x + 0.07, y, icon, size + 1.5)
        text = self.line(x + 0.17, y, label, size, color=INK)
        return x + 0.17 + self.width(text)

    def arrow(self, x0: float, x1: float, y: float) -> None:
        self.fig.add_artist(
            FancyArrowPatch(
                self.xy(x0 + 0.02, y),
                self.xy(x1 - 0.02, y),
                transform=self.fig.transFigure,
                arrowstyle="-|>",
                mutation_scale=8,
                lw=1.0,
                color=INK,
            )
        )

    def view(self, rect: Rect, view: View, below: float = 0.0) -> None:
        """Reserve ``rect`` for a vector view; it is placed, and framed, after
        saving. The frame reaches ``below`` in further down, for a caption."""
        self.slots.append((rect, view, below))

    def save(self, out: Path) -> None:
        """Save the frame, then place each view's PDF into its slot as vectors."""
        import pymupdf

        self.fig.savefig(out, metadata={"CreationDate": None}, transparent=True)
        plt.close(self.fig)
        with pymupdf.open(out) as doc:
            page = doc[0]
            for (x, top, w, h), view, below in self.slots:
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
                    # Under the frame's own drawing, so labels can sit on a view.
                    page.show_pdf_page(target, src, 0, clip=clip, overlay=False)
                    frame = target + (0, 0, 0, below * 72)
                    page.draw_rect(frame, color=(0.71, 0.71, 0.71), width=0.5)
            doc.save(out.with_suffix(".tmp.pdf"), garbage=4, deflate=True)
        out.with_suffix(".tmp.pdf").replace(out)


# ------------------------------------------------------------- glyphs

# A line of four words for the input glyphs: each word's left edge and width, in.
GLYPH_WORDS = ((0.0, 0.08), (0.1, 0.11), (0.23, 0.05), (0.3, 0.08))
GLYPH_W = 0.38  # in


def _glyph_text(canvas: _Canvas, x: float, y: float) -> None:
    """The words a glyph draws its gaze over, as grey bars."""
    for left, w in GLYPH_WORDS:
        canvas.box((x + left, y - 0.022, w, 0.044), zorder=0, fc="#c8ccd2", ec="none")


def _centers(x: float) -> list[float]:
    return [x + left + w / 2 for left, w in GLYPH_WORDS]


def _polyline(
    canvas: _Canvas, points: list[tuple[float, float]], **style: object
) -> None:
    xy = [canvas.xy(px, py) for px, py in points]
    canvas.fig.add_artist(
        Line2D(*zip(*xy, strict=True), transform=canvas.fig.transFigure, zorder=2,
               **({"color": TRIAL_COLORS[0]} | style))  # ty: ignore[invalid-argument-type]
    )  # fmt: skip


def _glyph_raw(canvas: _Canvas, x: float, y: float) -> None:
    """Raw gaze: a cloud of tiny samples on each word, and the few samples a
    saccade leaves between them; no circles and no lines, unlike fixations."""
    _glyph_text(canvas, x, y)
    rng = np.random.default_rng(4)
    centers = _centers(x)
    points: list[tuple[float, float]] = []
    for k, cx in enumerate(centers):
        points += zip(
            cx + rng.normal(0, 0.01, 16), y + rng.normal(0, 0.012, 16), strict=True
        )
        if k + 1 < len(centers):
            jump = np.linspace(cx, centers[k + 1], 6)[2:-2]
            points += [(px, y + rng.normal(0, 0.004)) for px in jump]
    _polyline(canvas, points, lw=0, marker="o", ms=1.0, mew=0)


def _glyph_fixations(canvas: _Canvas, x: float, y: float) -> None:
    """Fixations: one circle per word, sized by duration, joined by saccades."""
    _glyph_text(canvas, x, y)
    points = [(px, y) for px in _centers(x)]
    _polyline(canvas, points, lw=0.6)
    for point, size in zip(points, (3.5, 5.5, 2.8, 4.5), strict=True):
        _polyline(canvas, [point], marker="o", ms=size, alpha=0.85, mec="white",
                  mew=0.3)  # fmt: skip


AOI_WORDS = ("to", "keep")  # two neighbours from SENTENCE


def _glyph_aois(canvas: _Canvas, x: float, y: float) -> None:
    """Word boxes: the words of a line, one box around each; neighbours share an
    edge, as a line's word boxes do."""
    texts = [canvas.line(0, y, word, 7, color=INK)
             for word in AOI_WORDS]  # fmt: skip
    widths = [canvas.width(text) for text in texts]
    gap = (GLYPH_W - sum(widths)) / len(widths)
    left = x + gap / 2
    for text, w in zip(texts, widths, strict=True):
        text.set_x(canvas.xy(left, y)[0])
        canvas.box((left - gap / 2, y - 0.065, w + gap, 0.13),
                   zorder=1, fc="none", ec=NAVY, lw=0.7)  # fmt: skip
        left += w + gap


GLYPHS = {"raw": _glyph_raw, "fixations": _glyph_fixations, "aois": _glyph_aois}


# --------------------------------------------------------------- blocks


SIDE_PAD = 0.1  # in, above the first and below the last section of a side block
SECTION_GAP = 0.14  # in, between the sections of a side block
SIDE_SIZE = 9  # pt, a side block's labels


def _rows(h: float, sections: int, units: float) -> float:
    """The row height that fills a side block of height ``h``: its sections' bars
    and gaps take what they need, and ``units`` rows share the rest."""
    return (h - 2 * SIDE_PAD - sections * BAR_H - (sections - 1) * SECTION_GAP) / units


def _load_block(canvas: _Canvas, rect: Rect) -> None:
    """Block 1: the tables a researcher brings, and what the import asks."""
    x, top, w, h = rect
    canvas.block(rect, "1", "Load")
    sections = (
        ("Recordings", (("raw", "Raw gaze"), ("fixations", "Fixations"),
                        ("aois", "Word boxes"))),
        ("Metadata (optional)", (("user", "Participants"), ("list-bullets", "Trials"),
                        ("file-text", "Texts"))),
        ("Import settings", (("columns", "Column mapping"),
                             ("monitor", "Screen setup"))),
    )  # fmt: skip
    row_h = _rows(h, len(sections), sum(len(items) for _, items in sections))
    # Each label starts after its icon or glyph; the widest row sets the list's
    # width, and the list is centered in the block.
    offsets = {icon: GLYPH_W + 0.07 if icon in GLYPHS else 0.2
               for _, items in sections for icon, _ in items}  # fmt: skip
    list_w = max(offsets[icon] + canvas.measure(label, SIDE_SIZE)
                 for _, items in sections for icon, label in items)  # fmt: skip
    left = x + (w - list_w) / 2
    y = top + SIDE_PAD
    for title, items in sections:
        y = canvas.bar(x + PAD, y, w - 2 * PAD, title) + row_h / 2
        for icon, label in items:
            if icon in GLYPHS:
                GLYPHS[icon](canvas, left, y)
            else:
                canvas.icon(left + 0.08, y, icon, SIDE_SIZE + 2.5)
            canvas.line(left + offsets[icon], y, label, SIDE_SIZE, color=INK)
            y += row_h
        y += SECTION_GAP - row_h / 2


def _view_block(canvas: _Canvas, rect: Rect, views: dict[str, View]) -> None:
    """Block 2a: one trial large, four other views of it, and how far it can be tuned."""
    x, top = rect[:2]
    canvas.block(rect, "2a", "Scanpath View")
    x += PAD
    y = top + PAD
    hero_h = INNER / views["scanpath"].aspect
    canvas.view((x, y, INNER, hero_h), views["scanpath"])
    y += hero_h
    for row in GRID:
        y += LABEL_H + 0.02
        thumb_h = _thumb_height(views, list(row))
        tx = x
        for name, label in row.items():
            thumb_w = thumb_h * views[name].aspect
            canvas.line(tx, y - LABEL_H / 2 - 0.01, label, 8, weight="bold", color=INK)
            canvas.view((tx, y, thumb_w, thumb_h), views[name])
            if name == "compare":
                # The overlay's own legend lies outside the crop; name the trials here.
                _key(canvas, tx + thumb_w, y - LABEL_H / 2 - 0.01,
                     ("Trial 1", "Trial 2"), TRIAL_COLORS)  # fmt: skip
            tx += thumb_w + THUMB_GAP
        y += thumb_h
    y += ROW_H / 2 + 0.03
    canvas.item(x, y, "sliders-horizontal",
                f"{N_OPTIONS} customization options, and an animated replay",
                size=8.5)  # fmt: skip


def _key(
    canvas: _Canvas,
    right: float,
    y: float,
    labels: tuple[str, ...],
    colors: tuple[str, ...],
) -> None:
    """A one-line color key, right-aligned at ``right``."""
    for label, color in reversed(list(zip(labels, colors, strict=True))):
        key = canvas.line(right, y, f"● {label}", 7.5, color=color, ha="right")
        right -= canvas.width(key) + 0.08


def _thumb_height(views: dict[str, View], names: list[str]) -> float:
    """One height for a row of thumbnails, each as wide as its aspect asks."""
    gaps = (len(names) - 1) * THUMB_GAP
    return (INNER - gaps) / sum(views[n].aspect for n in names)


def _view_height(views: dict[str, View]) -> float:
    hero_h = INNER / views["scanpath"].aspect
    rows = sum(LABEL_H + 0.02 + _thumb_height(views, list(row)) for row in GRID)
    return PAD + hero_h + rows + ROW_H + 0.08


X_TITLE_H = 0.12  # in, under a Corpus Analysis panel, for its x-axis title
X_TITLES = {
    "by_text": "Reading time per word (ms)",
    "along_text": "Word position in text",
}


def _summary_block(canvas: _Canvas, rect: Rect, views: dict[str, View]) -> None:
    """Block 2b: two Corpus Analysis summaries, and how far they reach."""
    x, top = rect[:2]
    canvas.block(rect, "2b", "Corpus Analysis")
    x += PAD
    y = top + PAD + LABEL_H / 2
    names = ["by_text", "along_text"]
    thumb_h = _thumb_height(views, names)
    tx = x
    for name, label in zip(names, ("By text", "Two groups, word by word"), strict=True):
        canvas.line(tx, y, label, 8, weight="bold", color=INK)
        thumb_w = thumb_h * views[name].aspect
        view_top = y + LABEL_H / 2 + 0.02
        canvas.view((tx, view_top, thumb_w, thumb_h), views[name], below=X_TITLE_H)
        # The x-axis title, centered on the whole panel: Plotly centers it on the
        # plot area, which the y labels push right.
        canvas.line(tx + thumb_w / 2, view_top + thumb_h + X_TITLE_H / 2 - 0.02,
                    X_TITLES[name], 6.8, color=INK, ha="center")  # fmt: skip
        if name == "along_text":
            # Stacked in the chart's top-right corner, beside the y title's line.
            for k, (label, color) in enumerate(zip(GROUP_LABELS, GROUP_COLORS,
                                                   strict=True)):  # fmt: skip
                canvas.line(tx + thumb_w - 0.06, view_top + 0.08 + 0.11 * k,
                            f"● {label}", 7, color=color, ha="right")  # fmt: skip
        tx += thumb_w + THUMB_GAP
    y += LABEL_H / 2 + 0.02 + thumb_h + X_TITLE_H + ROW_H / 2 + 0.03
    canvas.item(
        x,
        y,
        "squares-four",
        f"{N_CORPUS_VIEWS} charts and tables, by text, participant, group or sentence",
        size=8.5,
    )


def _summary_height(views: dict[str, View]) -> float:
    thumb_h = _thumb_height(views, ["by_text", "along_text"])
    return PAD + LABEL_H + 0.02 + thumb_h + X_TITLE_H + ROW_H + 0.06


def _export_block(canvas: _Canvas, rect: Rect) -> None:
    """Block 3: what leaves the tool."""
    x, top, w, h = rect
    canvas.block(rect, "3", "Export and share")
    annotate = (("star", "Stars"), ("tag", "Tags"), ("note-pencil", "Notes"))
    sections = (
        ("Export", (("image", "Figures", "PNG, SVG, PDF"),
                    ("film-strip", "Replays", "GIF, MP4"),
                    ("archive", "Many trials", "one ZIP"))),
        ("Share", (("sliders-horizontal", "Settings", "apply to any trial"),
                   ("link", "Link", "reopens the view"))),
    )  # fmt: skip
    annotate_units = 1.5  # the icon row, its labels below, counted in rows
    row_h = _rows(h, 3, annotate_units + sum(len(items) for _, items in sections))
    inner = w - 2 * PAD
    y = canvas.bar(x + PAD, top + SIDE_PAD, inner, "Annotate")
    y += annotate_units * row_h / 2
    for k, (icon, label) in enumerate(annotate):
        cx = x + PAD + inner * (k + 0.5) / 3
        canvas.icon(cx, y - 0.07, icon, 16)
        canvas.line(cx, y + 0.13, label, SIDE_SIZE, color=INK, ha="center")
    y += annotate_units * row_h / 2 + SECTION_GAP
    list_w = 0.3 + max(
        max(canvas.measure(label, SIDE_SIZE + 0.5, weight="bold"),
            canvas.measure(detail, SIDE_SIZE - 1))
        for _, items in sections for _, label, detail in items
    )  # fmt: skip
    left = x + (w - list_w) / 2
    for title, items in sections:
        y = canvas.bar(x + PAD, y, inner, title) + row_h / 2
        for icon, label, detail in items:
            canvas.icon(left + 0.11, y, icon, 17)
            canvas.line(left + 0.3, y - 0.065, label, SIDE_SIZE + 0.5, color=INK,
                        weight="bold")  # fmt: skip
            canvas.line(left + 0.3, y + 0.08, detail, SIDE_SIZE - 1, color=MUTED)
            y += row_h
        y += SECTION_GAP - row_h / 2


LOOP_H = 0.32  # in, under the blocks, for the arrow back from Export to Load
LOOP_LABEL = "Reopen from the settings file: same data, same view, same figure"


def _reopen_loop(canvas: _Canvas, bottom: float, export: Rect) -> None:
    """Reproducibility as a round trip: an arrow from Export back to Load,
    under the blocks, labelled with what the settings file brings back."""
    y = bottom + LOOP_H / 2 - 0.01
    x_from = export[0] + export[2] / 2
    x_to = MARGIN + LOAD_W / 2
    to_fig = canvas.fig.transFigure
    path = (canvas.xy(x_from, bottom), canvas.xy(x_from, y), canvas.xy(x_to, y))
    canvas.fig.add_artist(Line2D(*zip(*path, strict=True), color=NAVY, lw=1.4,
                                 transform=to_fig))  # fmt: skip
    canvas.fig.add_artist(
        FancyArrowPatch(
            canvas.xy(x_to, y),
            canvas.xy(x_to, bottom),
            transform=to_fig,
            arrowstyle="-|>,head_length=4,head_width=2.5",
            color=NAVY,
            lw=1.4,
            shrinkA=0,
            shrinkB=0,
        )
    )
    # The label sits on the line, on a white patch that breaks it.
    label_w = canvas.measure(LOOP_LABEL, 9) + 0.3
    left = WIDTH / 2 - label_w / 2
    canvas.box((left, y - 0.1, label_w, 0.2), zorder=2, fc="white", ec="none")
    canvas.icon(left + 0.12, y, "arrows-counter-clockwise", 11, zorder=3)
    canvas.line(left + 0.25, y, LOOP_LABEL, 9, color=INK, zorder=3)


def workflow_fig(views: dict[str, View], out: Path) -> None:
    installed = {font.name for font in font_manager.fontManager.ttflist}
    plt.rcParams["font.family"] = next(f for f in FONTS if f in installed)
    plt.rcParams["pdf.fonttype"] = 42
    view_h, summary_h = _view_height(views), _summary_height(views)
    top = MARGIN + TITLE_H
    body_h = view_h + BLOCK_GAP + TITLE_H + summary_h
    canvas = _Canvas(top + body_h + LOOP_H)

    load = (MARGIN, top, LOAD_W, body_h)
    view = (MID_X, top, MID_W, view_h)
    summary = (MID_X, top + view_h + BLOCK_GAP + TITLE_H, MID_W, summary_h)
    export = (MID_X + MID_W + ARROW, top, EXPORT_W, body_h)
    _load_block(canvas, load)
    _view_block(canvas, view, views)
    _summary_block(canvas, summary, views)
    _export_block(canvas, export)
    # Loaded data opens in both views, and both lead to the exports.
    for _, block_top, _, block_h in (view, summary):
        y = block_top + block_h / 2
        canvas.arrow(MARGIN + LOAD_W, MID_X, y)
        canvas.arrow(MID_X + MID_W, export[0], y)
    _reopen_loop(canvas, top + body_h, export)
    canvas.save(out)


def main() -> None:
    out = _figures_dir() / "fig_scanpath_studio_workflow.pdf"
    with tempfile.TemporaryDirectory() as tmp:
        workflow_fig(_render_views(Path(tmp)), out)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
