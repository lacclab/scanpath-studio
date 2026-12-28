"""Build the paper's Corpus Analysis figure: reading time across the experiment,
groups, texts, participants and word properties, from the whole of OneStop.

Run from the repository root with the optional dependencies in paper/README.md.
Needs the interest area reports of the first readings under ``ONESTOP_ROOT``.
"""

from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Any

import kaleido
import pandas as pd
import plotly.graph_objects as go
import pymupdf
from paper_fig_workflow import WIDTH, _carlito, _figures_dir, _panel_page

import scanpath_studio as sps
from scanpath_studio.analysis import aggregation
from scanpath_studio.dataio import onestop
from scanpath_studio.dataio.data import read_mapped_table
from scanpath_studio.figures.animation_export import KALEIDO_LOCK, chromium_browser_path
from scanpath_studio.figures.file_citation import stamp

ONESTOP_ROOT = Path(os.environ.get("ONESTOP_ROOT", "data/OneStop"))
MEASURE = aggregation.MEASURES["tfd"]
GROUPS = {"Preview": "True", "No preview": "False"}

PAGE_W = WIDTH * 72
COLUMNS = 3
GAP = 12
PANEL_W = (PAGE_W - GAP * (COLUMNS - 1)) / COLUMNS
LETTER_W = 14  # pt, the panel letter's column left of each chart
PANEL_H = 118  # pt
ROW_GAP = 6
PX = 4.5  # canvas px per manuscript pt

BLUE = "#1f77b4"
RED = "#e45756"
STYLE: dict[str, Any] = {
    "chart_title": "",
    "font_family": "Carlito",
    "base_font_size": round(8 * PX),
    "font_color": "#111111",
    "canvas_width": round((PANEL_W - LETTER_W) * PX),
    "height": round(PANEL_H * PX),
}
TIME = "Reading time (ms)"
TIME_SIZE = 8.6  # pt
PLOT_MIDDLE = 48  # pt, the middle of a chart's y axis below the panel's top


def _words() -> pd.DataFrame:
    """Every first reading of a passage, with and without question preview."""
    raw = pd.concat(
        [
            read_mapped_table(
                onestop.onestop_report_path(ONESTOP_ROOT, "ia", regime), kind="words"
            )
            for regime in ("ordinary", "information_seeking")
        ],
        ignore_index=True,
    )
    words, _ = sps.load_scanpath_data(
        words=onestop.compose_onestop_ids(raw), names="canonical"
    )
    # Article 0 holds the two practice trials.
    words = words[words["article_id"].astype(int) != 0].copy()
    # OneStop gives wordfreq's frequency as -log2 of the proportion. A word that
    # wordfreq doesn't know gets a stand-in, which comes out at 0 or below.
    zipf = 9 - words["wordfreq_frequency"] * math.log10(2)
    words["wordfreq_frequency"] = zipf.where(zipf > 0)
    words["question_preview"] = words["question_preview"].astype(str)
    return words


def _chart(table: pd.DataFrame, kind: str, **options: object) -> go.Figure:
    return sps.plot_corpus_figure(
        table, kind=kind, measure_label=TIME, y_axis_title="", **(STYLE | options)
    )


def _experiment(words: pd.DataFrame) -> go.Figure:
    """Groups → Group trend, for all participants."""
    return _chart(
        aggregation.metric_by_trial_index(words, MEASURE.column),
        "trend",
        x_axis_title="Trial number",
        x_tick_step=10,
        y_tick_step=10,
        marker_size=9,
    )


def _groups(words: pd.DataFrame) -> go.Figure:
    """Groups → Group means & difference, with Chart set to Bars."""
    rows = []
    for label, value in GROUPS.items():
        readers = words[words["question_preview"] == value]
        means = pd.Series(aggregation.reader_means(readers, MEASURE))
        rows.append({"series": label, "value": means.mean(), "error": means.sem()})
    table = pd.DataFrame(rows)
    print(table.to_string(index=False))
    return _chart(
        table,
        "means",
        spread_label="SEM",
        colors=[BLUE, RED],
        y_range=(0, 230),
        y_tick_step=50,
        error_bar_thickness=3,
        error_bar_width=10,
    )


def _ranked(words: pd.DataFrame, by: str, top: int, step: int) -> go.Figure:
    """Texts or Participants, with Show set to All and Spread to SD."""
    table = aggregation.corpus_overview(words, MEASURE, by, spread="SD")
    return _chart(
        table,
        "ranked",
        series_col=table.columns[0],
        overview_spread="sd",
        x_axis_title=f"{by.capitalize()}s (sorted)",
        colors=[BLUE],
        marker_size=7,
        x_tick_step=100,
        y_range=(0, top),
        y_tick_step=step,
        error_bar_thickness=1.6,
    )


def _by_word(
    words: pd.DataFrame, feature: str, axis: str, **options: object
) -> go.Figure:
    """Texts → Word profile → Measure vs feature, with Words of set to All texts."""
    table = aggregation.pooled_word_measure_vs_feature(
        words, "text_id", MEASURE, feature
    )
    print(table.dropna(subset=["feature"])["value"].describe().rename(axis))
    return _chart(
        table,
        "feature",
        feature_label=axis,
        feature_line="mean",
        colors=[BLUE],
        marker_size=4,
        marker_opacity=0.1,
        trend_line_width=3,
        y_range=(0, 1200),
        y_tick_step=200,
        **options,
    )


def _panels(words: pd.DataFrame) -> list[go.Figure]:
    return [
        _experiment(words),
        _groups(words),
        _ranked(words, "text", 450, 100),
        _ranked(words, "participant", 790, 200),
        _by_word(
            words,
            "word_letters",
            "Word length (letters)",
            feature_jitter=True,
            x_tick_step=5,
        ),
        _by_word(
            words,
            "wordfreq_frequency",
            "Word frequency (Zipf)",
            x_range=(-0.3, 8.2),
            x_tick_step=2,
        ),
    ]


def main() -> None:
    panels = _panels(_words())
    page_generator = _panel_page("Carlito", _carlito()[0], marginless=True)
    options = {"path": chromium_browser_path(), "page_generator": page_generator}
    out = _figures_dir() / "fig_corpus_features.pdf"
    rows = math.ceil(len(panels) / COLUMNS)
    page_h = rows * PANEL_H + (rows - 1) * ROW_GAP
    with pymupdf.open() as doc:
        page = doc.new_page(width=PAGE_W, height=page_h)
        regular, bold = (str(path) for path in _carlito())
        page.insert_font(fontname="Regular", fontfile=regular)
        time_length = pymupdf.Font(fontfile=regular).text_length(TIME, TIME_SIZE)
        page.insert_font(fontname="Bold", fontfile=bold)
        for index, chart in enumerate(panels):
            row, column = divmod(index, COLUMNS)
            x, y = column * (PANEL_W + GAP), row * (PANEL_H + ROW_GAP)
            size = {"width": chart.layout.width, "height": chart.layout.height}
            with KALEIDO_LOCK:
                data = kaleido.calc_fig_sync(
                    chart, opts={"format": "pdf", **size}, kopts=options
                )
            with pymupdf.open(stream=data, filetype="pdf") as panel:
                rect = pymupdf.Rect(x + LETTER_W, y, x + PANEL_W, y + PANEL_H)
                page.show_pdf_page(rect, panel, 0)
            if column == 0:  # each row's shared y-axis title
                page.insert_text(
                    (x + LETTER_W - 1, y + PLOT_MIDDLE + time_length / 2),
                    TIME,
                    fontname="Regular",
                    fontsize=TIME_SIZE,
                    rotate=90,
                )
            letter = "abcdef"[index]
            page.insert_text((x, y + 8), f"({letter})", fontname="Bold", fontsize=9)
        doc.subset_fonts()
        out.write_bytes(stamp(doc.tobytes(garbage=4, deflate=True), "pdf"))
    print(f"wrote {out} ({page_h:.0f} pt high)")


if __name__ == "__main__":
    main()
