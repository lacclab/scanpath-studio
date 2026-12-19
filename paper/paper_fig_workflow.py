"""Draw the manuscript's overview figure: load, then view and compare single
trials and summarize the corpus, then annotate, export and share.

Produces ``fig_scanpath_studio_workflow.pdf`` (into paper/figures, or
$PAPER_FIGURES_DIR). The two middle blocks use Scanpath Studio's headless API
to draw the files in ``figure1/`` (see ``figure1_inputs.py``). Kaleido renders
the panels as vector PDFs with the manuscript fonts. The icons are Phosphor's
(MIT), read from the font file qtawesome ships. No Qt import is needed.

Run from the repo root:
  uv run --with pymupdf --with matplotlib --with qtawesome python paper/paper_fig_workflow.py
"""

from __future__ import annotations

import base64
import importlib.util
import json
import os
import tempfile
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import kaleido
import matplotlib.pyplot as plt
import numpy as np
import plotly.graph_objects as go
from matplotlib import font_manager
from matplotlib.font_manager import FontProperties
from matplotlib.lines import Line2D
from matplotlib.patches import Circle, FancyArrowPatch, FancyBboxPatch
from matplotlib.text import Text

import scanpath_studio as sps
from scanpath_studio.animation_export import (
    KALEIDO_LOCK,
    chromium_browser_path,
    figure_page,
)
from scanpath_studio.file_citation import stamp

INK = "#111111"
MUTED = "#555555"
NAVY = "#1f3864"  # the block headers
FRAME = "#222222"

# The files every panel is drawn from (written by figure1_inputs.py): the
# made-up sentence, its two readings and a settings file per Scanpath View panel.
SENTENCE_DIR = Path(__file__).resolve().parent / "figure1" / "sentence"
# The example study's tables and the two Corpus Analysis panels' recipes.
TEXTS_DIR = Path(__file__).resolve().parent / "figure1" / "texts"
Rect = tuple[float, float, float, float]
# Compare's colors for the first and second trial, as the settings files draw
# them: the Compare key's and the Load block's glyphs.
TRIAL_COLORS = ("#1f77b4", "#e45756")
# The views under the scanpath, two to a row.
GRID = (
    {"compare": "Compare trials", "heatmap": "Heatmap"},
    {"time": "Gaze over time", "illustration": "Illustration"},
)
N_OPTIONS = "100+"  # api.figure_options() lists over a hundred
N_CORPUS_VIEWS = "20+"  # Corpus Analysis renders over twenty charts and tables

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
    clip: Rect  # PDF points: left, top, right, bottom

    @property
    def aspect(self) -> float:
        left, top, right, bottom = self.clip
        return (right - left) / (bottom - top)

    @classmethod
    def from_pdf(cls, pdf: Path, width: int, height: int, family: str) -> View:
        """Translate layout pixels to PDF points and check the printed panel."""
        import pymupdf

        with pymupdf.open(pdf) as doc:
            page = doc[0]
            sx, sy = page.rect.width / width, page.rect.height / height
            x0, y0, x1, y1 = CROPS[pdf.stem]
            clip = (x0 * sx, y0 * sy, x1 * sx, y1 * sy)
            text = page.get_text(clip=pymupdf.INFINITE_RECT())
            # Compare replaces the words with unlabelled blocks.
            if not text.strip() and pdf.stem != "compare":
                raise ValueError(f"No searchable text in {pdf.name}.")
            if page.get_text(clip=pymupdf.Rect(clip)) != text:
                raise ValueError(f"The crop cuts off text in {pdf.name}.")
            for _, _, _, font, *_ in page.get_fonts():
                if not font.split("+")[-1].startswith(family.replace(" ", "")):
                    raise ValueError(f"Unexpected font {font} in {pdf.name}.")
        return cls(pdf, clip)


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
    glyphs = {str(name): chr(int(code, 16)) for name, code in charmap.items()}
    return FontProperties(fname=next(fonts.glob("phosphor-*.ttf"))), glyphs


# ------------------------------------------------------------------ renders


# The manuscript's crops, in the saved charts' layout pixels (left, top,
# right, bottom). Measuring a second, raster export makes the entire grid
# shift when a browser rounds a label's width differently.
CROPS = {
    "scanpath": (39, 35, 919, 219),
    "compare": (38, 36, 922, 219),
    "heatmap": (24, 10, 936, 247),
    "time": (0, 19, 937, 526),
    "illustration": (39, 59, 919, 322),
    "by_text": (0, 0, 970, 560),
    "along_text": (0, 10, 981, 560),
}


@cache
def _carlito() -> tuple[Path, Path]:
    """Use the same font files for Matplotlib's labels and Plotly's charts."""
    directory = os.environ.get("PAPER_CARLITO_DIR")
    mactex = Path("/Library/TeX/Root/texmf-dist/fonts/truetype/google/carlito")
    if directory or mactex.is_dir():
        folder = Path(directory).expanduser() if directory else mactex
        regular, bold = folder / "Carlito-Regular.ttf", folder / "Carlito-Bold.ttf"
        if regular.is_file() and bold.is_file():
            return regular, bold
    else:
        faces = {
            face.weight: Path(face.fname)
            for face in font_manager.fontManager.ttflist
            if face.name == "Carlito" and face.style == "normal"
        }
        if 400 in faces and 700 in faces:
            return faces[400], faces[700]
    raise SystemExit(
        "Figure 1 needs Carlito Regular and Bold. Set PAPER_CARLITO_DIR "
        "to the folder containing Carlito-Regular.ttf and Carlito-Bold.ttf."
    )


def _panel_page(family: str, font: Path, *, marginless: bool) -> kaleido.PageGenerator:
    """Load the font before Plotly measures text and inside the SVG Chrome prints."""
    page = figure_page()
    data = base64.b64encode(font.read_bytes()).decode("ascii")
    face = f'@font-face{{font-family:"{family}";src:url(data:font/ttf;base64,{data})}}'
    # The by-text panel fills its page. The other six include Kaleido's print margin.
    if marginless:
        page.header += "<style>@page{margin:0}</style>"
    page.footer = (
        f'<style id="panel-font">{face}</style>'
        + """
    <script>
    const toImage = Plotly.toImage;
    Plotly.toImage = async function (gd, opts) {
        await Promise.all(Array.from(document.fonts, face => face.load()));
        const url = await toImage.call(this, gd, opts);
        const css = document.getElementById("panel-font").textContent;
        return url.replace("%3E", "%3E" + encodeURIComponent("<style>" + css + "</style>"));
    };
    </script>
    """
        + page.footer
    )
    return page


def _scanpath_views() -> dict[str, go.Figure]:
    """The view block: a made-up trial, and four other views of it, each drawn
    from its settings file in ``figure1/sentence``."""
    words, fixations = sps.load_scanpath_data(
        SENTENCE_DIR / "words.csv", SENTENCE_DIR / "fixations.csv"
    )
    return {
        name: sps.figure_from_settings(
            words, fixations, SENTENCE_DIR / "settings" / f"{name}.json"
        )
        for name in ("scanpath", "compare", "heatmap", "time", "illustration")
    }


def _compare_labels() -> tuple[str, ...]:
    """The two trials' names, as the Compare panel's settings file gives them."""
    settings = json.loads((SENTENCE_DIR / "settings" / "compare.json").read_text())
    return tuple(str(label) for label in settings["figure_text"]["labels"])


def _corpus_views() -> dict[str, go.Figure]:
    """The Corpus Analysis block: the measure by text, and word by word along one
    text for two reader groups, each rerun from its analysis recipe in
    ``figure1/texts`` and drawn as the recipe saved its chart."""
    words, fixations = sps.load_scanpath_data(
        TEXTS_DIR / "words.csv", TEXTS_DIR / "fixations.csv"
    )
    views: dict[str, go.Figure] = {}
    for name, recipe in (("by_text", "by_text"), ("along_text", "two_groups")):
        path = TEXTS_DIR / "recipes" / f"{recipe}.json"
        table = sps.run_analysis_recipe(path, words, fixations)
        views[name] = sps.plot_analysis_recipe(path, table)
    return views


def _render_views(workdir: Path) -> dict[str, View]:
    """Render the API figures on the app's Kaleido page with local fonts."""
    carlito, _ = _carlito()
    mono = Path(font_manager.findfont("DejaVu Sans Mono", fallback_to_default=False))
    browser = chromium_browser_path()
    views = {}
    for name, fig in (_scanpath_views() | _corpus_views()).items():
        family, font = "Carlito", carlito
        if "monospace" in fig.layout.font.family:
            # Make the manuscript's monospace face independent of the OS default.
            family, font = "DejaVu Sans Mono", mono
            fig.update_layout(font_family=family)
            fig.update_traces(textfont_family=family, selector={"type": "scatter"})
        page = _panel_page(family, font, marginless=name == "by_text")
        width, height = fig.layout.width, fig.layout.height
        with KALEIDO_LOCK:
            data = kaleido.calc_fig_sync(
                fig,
                opts={"format": "pdf", "width": width, "height": height, "scale": 2},
                kopts={"path": browser, "page_generator": page},
            )
        pdf = workdir / f"{name}.pdf"
        pdf.write_bytes(stamp(data, "pdf"))
        views[name] = View.from_pdf(pdf, width, height, family)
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
        if "fontproperties" not in kw:
            regular, bold = _carlito()
            kw["fontproperties"] = FontProperties(
                fname=bold if kw.get("weight") == "bold" else regular
            )
        # The keywords are Matplotlib's own, passed through untyped.
        return self.fig.text(*self.xy(x, y), s, **kw)  # ty: ignore[invalid-argument-type] — passed through

    def line(self, x: float, y: float, s: str, size: float, **kw: object) -> Text:
        """Text whose capitals are centered on ``y``.

        Matplotlib's ``va="center"`` centers the line's full height, descender
        room included, which sets capitals and lowercase visibly high in a box."""
        cap = 0.64 * size / 72  # in, Carlito's cap height
        return self.text(x, y + cap / 2, s, fontsize=size, va="baseline", **kw)

    def width(self, artist: Text) -> float:
        renderer = self.fig.canvas.get_renderer()  # ty: ignore[missing-attribute] — Agg canvas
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

    def block(self, rect: Rect, number: str, title: str) -> None:
        """A framed block with its numbered title above it."""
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
        self.line(x + 0.2, y, title, 10.5, weight="bold", color=INK)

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

    def view(self, rect: Rect, view: View) -> None:
        """Reserve ``rect`` for a vector view; it is placed, and framed, after
        saving."""
        self.slots.append((rect, view))

    def save(self, out: Path) -> None:
        """Save the frame, then place each view's PDF into its slot as vectors."""
        import pymupdf

        self.fig.savefig(out, metadata={"CreationDate": None}, transparent=True)
        plt.close(self.fig)
        with pymupdf.open(out) as doc:
            page = doc[0]
            for (x, top, w, h), view in self.slots:
                with pymupdf.open(view.pdf) as src:
                    clip = pymupdf.Rect(view.clip)
                    target = pymupdf.Rect(
                        x * 72, top * 72, (x + w) * 72, (top + h) * 72
                    )
                    # Under the frame's own drawing, so labels can sit on a view.
                    page.show_pdf_page(target, src, 0, clip=clip, overlay=False)
                    page.draw_rect(target, color=(0.71, 0.71, 0.71), width=0.5)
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
               **({"color": TRIAL_COLORS[0]} | style))  # ty: ignore[invalid-argument-type] — Matplotlib's Line2D keywords, passed through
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


AOI_WORDS = ("to", "keep")  # two neighbours from the made-up sentence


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
                # The settings file hides the overlay's legend; name its trials here.
                _key(canvas, tx + thumb_w, y - LABEL_H / 2 - 0.01,
                     _compare_labels(), TRIAL_COLORS)  # fmt: skip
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
        canvas.view((tx, view_top, thumb_w, thumb_h), views[name])
        tx += thumb_w + THUMB_GAP
    y += LABEL_H / 2 + 0.02 + thumb_h + ROW_H / 2 + 0.03
    canvas.item(
        x,
        y,
        "squares-four",
        f"{N_CORPUS_VIEWS} charts and tables, by text, participant, group or sentence",
        size=8.5,
    )


def _summary_height(views: dict[str, View]) -> float:
    thumb_h = _thumb_height(views, ["by_text", "along_text"])
    return PAD + LABEL_H + 0.02 + thumb_h + ROW_H + 0.06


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
    # Measure unhinted glyphs, independent of the display's pixel grid.
    plt.switch_backend("Agg")
    plt.rcParams.update(
        {
            "pdf.fonttype": 42,
            "text.hinting": "none",
            "figure.dpi": 200,
        }
    )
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
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        staged = Path(tmp) / out.name
        workflow_fig(_render_views(Path(tmp)), staged)
        staged.replace(out)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
