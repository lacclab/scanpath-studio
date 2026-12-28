"""Build the paper's Corpus Analysis figure: reading time across the experiment,
groups, texts, participants and word properties, from the whole of OneStop.

Run from the repository root with the optional dependencies in paper/README.md.
Needs the interest area reports of the first readings under ``ONESTOP_ROOT``.
"""

from __future__ import annotations

import math
import os
from collections.abc import Callable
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
from scanpath_studio.figures.corpus_figures import CORRELATION_ANNOTATION
from scanpath_studio.figures.file_citation import stamp

ONESTOP_ROOT = Path(os.environ.get("ONESTOP_ROOT", "data/OneStop"))
#: The passage of the Scanpath View figure and the paper's code example.
TEXT = "1_2_6_Adv"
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
STYLE: dict[str, Any] = {
    "chart_title": "",
    "font_family": "Carlito",
    "base_font_size": round(8 * PX),
    "font_color": "#111111",
    "canvas_width": round((PANEL_W - LETTER_W) * PX),
    "height": round(PANEL_H * PX),
}
TIME = "Reading time (ms)"
TIME_ABOVE = {"y_axis_title": TIME, "y_axis_title_position": "above"}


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
    # OneStop gives wordfreq's frequency as -log2 of the proportion.
    words["wordfreq_frequency"] = 9 - words["wordfreq_frequency"] * math.log10(2)
    words["question_preview"] = words["question_preview"].astype(str)
    return words


def _experiment(words: pd.DataFrame) -> go.Figure:
    """Groups → Group trend, for all participants."""
    return sps.plot_corpus_figure(
        aggregation.metric_by_trial_index(words, MEASURE.column),
        kind="trend",
        measure_label=TIME,
        x_axis_title="Trial number",
        x_tick_step=10,
        marker_size=9,
        **TIME_ABOVE,
        **STYLE,
    )


def _groups(words: pd.DataFrame) -> go.Figure:
    """Groups → Overlaid word profiles, for one passage."""
    preview, no_preview = ({"question_preview": [value]} for value in GROUPS.values())
    label_a, label_b = GROUPS
    profiles = aggregation.two_group_cohort_profiles(
        words,
        "text_id",
        TEXT,
        MEASURE,
        spec_a=preview,
        spec_b=no_preview,
        label_a=label_a,
        label_b=label_b,
        spread="SEM",
        min_readers=1,
    )
    return sps.plot_corpus_figure(
        profiles,
        kind="profile",
        series_col="group",
        measure_label=TIME,
        spread_label="SEM",
        x_axis_title="Word position in text",
        x_tick_step=20,
        y_tick_step=200,
        y_range=(0, 880),
        legend={"position": "top-right-inside", "arrangement": "stacked", "size": None},
        legend_names_colored=True,
        **TIME_ABOVE,
        **STYLE,
    )


def _overview(words: pd.DataFrame, by: str, label: Callable[[str], str]) -> go.Figure:
    """Texts or Participants, with Spread set to SD: the 12 highest means."""
    table = aggregation.corpus_overview(words, MEASURE, by, spread="SD")
    column = table.columns[0]
    shown = table.head(12)
    print(shown.assign(label=shown[column].map(label)).to_string(index=False))
    table[column] = table[column].map(label)
    return sps.plot_corpus_figure(
        table,
        kind="overview",
        overview_spread="sd",
        series_col=column,
        measure_label=TIME,
        colors=[BLUE],
        x_tick_count=5,
        marker_size=12,
        **STYLE,
    )


def _by_word(words: pd.DataFrame, feature: str, axis: str, step: int) -> go.Figure:
    """Texts → Word profile → Measure vs feature, for one passage."""
    chart = sps.plot_corpus_figure(
        aggregation.word_measure_vs_feature(words, "text_id", TEXT, MEASURE, feature),
        kind="feature",
        feature_label=axis,
        colors=[BLUE],
        marker_size=12,
        marker_opacity=0.65,
        x_tick_step=step,
        y_tick_step=200,
        y_range=(-30, 720),
        **TIME_ABOVE,
        **STYLE,
    )
    # The paper shows the observations alone, without the fit or its statistics.
    chart.data = tuple(t for t in chart.data if t.mode == "markers")
    chart.layout.annotations = tuple(
        a for a in chart.layout.annotations if a.name != CORRELATION_ANNOTATION
    )
    return chart


def _panels(words: pd.DataFrame) -> list[go.Figure]:
    texts = sorted(words["text_id"].unique())
    number = {text: f"Text {i}" for i, text in enumerate(texts, start=1)}
    return [
        _experiment(words),
        _groups(words),
        _overview(words, "text", number.__getitem__),
        _overview(words, "participant", lambda pid: f"P{pid.split('_')[1]}"),
        _by_word(words, "word_letters", "Word length (letters)", 5),
        _by_word(words, "wordfreq_frequency", "Word frequency (Zipf)", 1),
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
        page.insert_font(fontname="Bold", fontfile=str(_carlito()[1]))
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
            letter = "abcdef"[index]
            page.insert_text((x, y + 8), f"({letter})", fontname="Bold", fontsize=9)
        doc.subset_fonts()
        out.write_bytes(stamp(doc.tobytes(garbage=4, deflate=True), "pdf"))
    print(f"wrote {out} ({page_h:.0f} pt high)")


if __name__ == "__main__":
    main()
