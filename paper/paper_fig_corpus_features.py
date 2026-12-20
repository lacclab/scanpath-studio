"""Build the paper's corpus panels and the Texts table from the same passages.

Run from the repository root with the optional dependencies in paper/README.md.
The frequency column comes from wordfreq, as it would in an imported Words table.
"""

from __future__ import annotations

import json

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
from scanpath_studio.file_citation import stamp

LANGUAGES = {"English": "en", "Hebrew": "he"}
PAGE_W = WIDTH * 72
GAP = 16
PANEL_W = (PAGE_W - GAP) / 2
PANEL_H = PANEL_W * 0.56
ROW_H = PANEL_H + 23
FONT_SIZE = 37  # 8 pt at manuscript width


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


def _panels(words: pd.DataFrame, fixations: pd.DataFrame) -> dict[str, go.Figure]:
    """Use the two Figure 1 recipes and the two Measure vs feature displays."""
    panels = {}
    for label, name in [
        ("(a)  By text", "by_text"),
        ("(b)  By word, two groups", "two_groups"),
    ]:
        recipe = json.loads((TEXTS_DIR / "recipes" / f"{name}.json").read_text())
        recipe["figure"]["base_font_size"] = FONT_SIZE
        table = sps.run_analysis_recipe(recipe, words, fixations)
        panels[label] = sps.plot_analysis_recipe(recipe, table)
    for letter, feature, axis in [
        ("c", "word_letters", "Word length (letters)"),
        ("d", "wordfreq_frequency", "Word frequency (Zipf)"),
    ]:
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
            chart_title="",
            y_axis_title="Reading time (ms)",
            y_axis_title_position="above",
            font_family="Carlito",
            base_font_size=FONT_SIZE,
            font_color="#111111",
            colors=["#1f77b4"],
            canvas_width=1000,
            height=560,
            marker_size=16,
            marker_opacity=0.78,
            x_tick_step=1,
            y_tick_step=200,
            y_range=(0, 500),
        )
        # The paper shows the observations alone, without the fit or its statistics.
        chart.data = tuple(t for t in chart.data if t.mode == "markers")
        chart.layout.annotations = tuple(
            a for a in chart.layout.annotations if a.name != CORRELATION_ANNOTATION
        )
        panels[f"({letter})  {axis.split(' (')[0]}"] = chart
    return panels


def _table(page: pymupdf.Page, words: pd.DataFrame, fixations: pd.DataFrame) -> None:
    """Typeset selected columns of the app's Texts table at manuscript size."""
    summary = sps.texts_table(words, fixations, screen="passage").sort_values("Text ID")
    languages = words.groupby("text_id")["text_language"].first()
    top = 2 * ROW_H + 10
    page.insert_text(
        (1, top), "(e)  Text characteristics", fontname="Bold", fontsize=10
    )
    columns = [
        (5, "Text", "Text ID", ""),
        (57, "Language", "text_language", ""),
        (149, "Words", "# Words", "d"),
        (286, "Mean word length (letters)", "Mean word length (letters)", ".2f"),
        (
            PAGE_W - 5,
            "Mean word frequency (Zipf)",
            "Mean word frequency (wordfreq)",
            ".2f",
        ),
    ]
    summary["text_language"] = summary["Text ID"].map(languages)
    faces = {
        name: pymupdf.Font(fontfile=str(path))
        for name, path in zip(("Regular", "Bold"), _carlito(), strict=True)
    }
    for x, label, key, fmt in columns:
        for i, value in enumerate([label, *summary[key]]):
            font = "Regular" if i else "Bold"
            text = f"{value:{fmt}}" if i else label
            width = faces[font].text_length(text, fontsize=9) if fmt else 0
            page.insert_text(
                (x - width, top + 18 + 14 * i), text, fontname=font, fontsize=9
            )
    for dy in (6, 22, 79):
        page.draw_line(
            (1, top + dy), (PAGE_W - 1, top + dy), color=(0.4,) * 3, width=0.55
        )


def main() -> None:
    words, fixations = _passages()
    panels = _panels(words, fixations)
    page_generator = _panel_page("Carlito", _carlito()[0], marginless=True)
    options = {"path": chromium_browser_path(), "page_generator": page_generator}
    out = _figures_dir() / "fig_corpus_features.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page(width=PAGE_W, height=2 * ROW_H + 91)
        for font, path in zip(("Regular", "Bold"), _carlito(), strict=True):
            page.insert_font(fontname=font, fontfile=str(path))
        for i, (label, chart) in enumerate(panels.items()):
            x, y = (i % 2) * (PANEL_W + GAP), (i // 2) * ROW_H
            page.insert_text((x + 1, y + 10), label, fontname="Bold", fontsize=10)
            with KALEIDO_LOCK:
                data = kaleido.calc_fig_sync(
                    chart,
                    opts={"format": "pdf", "width": 1000, "height": 560},
                    kopts=options,
                )
            with pymupdf.open(stream=data, filetype="pdf") as panel:
                rect = pymupdf.Rect(x, y + 13, x + PANEL_W, y + 13 + PANEL_H)
                page.show_pdf_page(rect, panel, 0)
        _table(page, words, fixations)
        doc.subset_fonts()
        out.write_bytes(stamp(doc.tobytes(garbage=4, deflate=True), "pdf"))
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
