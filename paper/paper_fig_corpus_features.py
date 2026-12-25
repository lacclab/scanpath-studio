"""Build the paper's Corpus Analysis figure: reading measures, text
characteristics, and reading measures by word characteristics, a row each.

Run from the repository root with the optional dependencies in paper/README.md.
The frequency column comes from wordfreq, as it would in an imported Words table.
"""

from __future__ import annotations

import json
from typing import Any

import kaleido
import pandas as pd
import plotly.graph_objects as go
import pymupdf
from paper_fig_workflow import TEXTS_DIR, WIDTH, _carlito, _figures_dir, _panel_page
from wordfreq import zipf_frequency

import scanpath_studio as sps
from scanpath_studio import aggregation
from scanpath_studio.animation_export import KALEIDO_LOCK, chromium_browser_path
from scanpath_studio.corpus_figures import CORRELATION_ANNOTATION
from scanpath_studio.dataset_overview import text_characteristics
from scanpath_studio.file_citation import stamp

LANGUAGES = {"English": "en", "Hebrew": "he"}
PAGE_W = WIDTH * 72
GAP = 14
PANEL_W = (PAGE_W - GAP) / 2
CANVAS_W = 1000
PX = CANVAS_W / PANEL_W  # canvas px per manuscript pt
FONT_SIZE = round(8 * PX)
LETTER_W = 14  # pt, the panel letter's column left of each chart
ROW_GAP = 5
ROWS = (("ab", 82), ("cd", 62), ("ef", 84))  # each row's panels and height, pt

STYLE: dict[str, Any] = {
    "chart_title": "",
    "font_family": "Carlito",
    "base_font_size": FONT_SIZE,
    "font_color": "#111111",
    "canvas_width": round((PANEL_W - LETTER_W) * PX),
    "marker_size": 16,
}
READING_TIME = {"y_axis_title": "Reading time (ms)", "y_axis_title_position": "above"}


def _passages() -> tuple[pd.DataFrame, pd.DataFrame]:
    words, fixations = sps.load_scanpath_data(
        TEXTS_DIR / "words.csv", TEXTS_DIR / "fixations.csv"
    )
    if any(set(frame["screen_id"]) != {"passage"} for frame in (words, fixations)):
        raise ValueError("Use the passage-only figure tables from figure1_inputs.py.")
    words["wordfreq_frequency"] = [
        zipf_frequency(word, LANGUAGES[language])
        for word, language in zip(words["text"], words["text_language"], strict=True)
    ]
    return words, fixations


def _reading_measure(
    name: str, words: pd.DataFrame, fixations: pd.DataFrame, height: int
) -> go.Figure:
    """One of Figure 1's two recipes at this figure's size."""
    recipe = json.loads((TEXTS_DIR / "recipes" / f"{name}.json").read_text())
    recipe["figure"] |= STYLE | {"height": height}
    if name == "two_groups":
        recipe["figure"].pop("marker_size")
        recipe["figure"]["legend"] = {
            "position": "top-right-outside",
            "arrangement": "side-by-side",
            "size": None,
        }
    table = sps.run_analysis_recipe(recipe, words, fixations)
    return sps.plot_analysis_recipe(recipe, table)


def _characteristic(
    texts: pd.DataFrame, column: str, axis: str, height: int
) -> go.Figure:
    """Texts → Text characteristics, one dot per text."""
    return sps.plot_corpus_figure(
        texts,
        kind="overview",
        overview_spread="none",
        series_col="Text ID",
        value_col=column,
        measure_label=axis,
        colors=["#1f77b4"],
        x_tick_count=5,
        height=height,
        **STYLE,
    )


def _by_word(words: pd.DataFrame, feature: str, axis: str, height: int) -> go.Figure:
    """Per text → Measure vs feature for Text 3."""
    table = aggregation.word_measure_vs_feature(
        words,
        "text_id",
        "Text 3",
        aggregation.MEASURES["tfd"],
        feature,
        screen_id="passage",
    )
    chart = sps.plot_corpus_figure(
        table,
        kind="feature",
        feature_label=axis,
        colors=["#1f77b4"],
        height=height,
        marker_opacity=0.78,
        x_tick_step=1,
        y_tick_step=200,
        y_range=(0, 500),
        **READING_TIME,
        **STYLE,
    )
    # The paper shows the observations alone, without the fit or its statistics.
    chart.data = tuple(t for t in chart.data if t.mode == "markers")
    chart.layout.annotations = tuple(
        a for a in chart.layout.annotations if a.name != CORRELATION_ANNOTATION
    )
    return chart


def _panels(words: pd.DataFrame, fixations: pd.DataFrame) -> dict[str, go.Figure]:
    texts = text_characteristics(words, screen="passage")
    heights = {letter: round(h * PX) for letters, h in ROWS for letter in letters}
    return {
        "a": _reading_measure("by_text", words, fixations, heights["a"]),
        "b": _reading_measure("two_groups", words, fixations, heights["b"]),
        "c": _characteristic(texts, "# Words", "Number of words", heights["c"]),
        "d": _characteristic(
            texts,
            "Mean word frequency (wordfreq)",
            "Mean word frequency (Zipf)",
            heights["d"],
        ),
        "e": _by_word(words, "word_letters", "Word length (letters)", heights["e"]),
        "f": _by_word(
            words, "wordfreq_frequency", "Word frequency (Zipf)", heights["f"]
        ),
    }


def main() -> None:
    panels = _panels(*_passages())
    page_generator = _panel_page("Carlito", _carlito()[0], marginless=True)
    options = {"path": chromium_browser_path(), "page_generator": page_generator}
    out = _figures_dir() / "fig_corpus_features.pdf"
    page_h = sum(h for _, h in ROWS) + ROW_GAP * (len(ROWS) - 1)
    with pymupdf.open() as doc:
        page = doc.new_page(width=PAGE_W, height=page_h)
        page.insert_font(fontname="Bold", fontfile=str(_carlito()[1]))
        y = 0.0
        for letters, height in ROWS:
            for column, letter in enumerate(letters):
                x = column * (PANEL_W + GAP)
                chart = panels[letter]
                size = {"width": chart.layout.width, "height": chart.layout.height}
                with KALEIDO_LOCK:
                    data = kaleido.calc_fig_sync(
                        chart, opts={"format": "pdf", **size}, kopts=options
                    )
                with pymupdf.open(stream=data, filetype="pdf") as panel:
                    rect = pymupdf.Rect(x + LETTER_W, y, x + PANEL_W, y + height)
                    page.show_pdf_page(rect, panel, 0)
                page.insert_text((x, y + 8), f"({letter})", fontname="Bold", fontsize=9)
            y += height + ROW_GAP
        doc.subset_fonts()
        out.write_bytes(stamp(doc.tobytes(garbage=4, deflate=True), "pdf"))
    print(f"wrote {out} ({page_h:.0f} pt high)")


if __name__ == "__main__":
    main()
