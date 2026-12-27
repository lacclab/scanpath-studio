"""Corpus Analysis's *Text characteristics*: the texts' own properties, charted
like the reading measures beside them — each text's number of words and the
mean of each word feature, such as word length or frequency."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any, cast

import pandas as pd
import streamlit as st

from ..analysis.analysis_recipe import CHARACTERISTICS_VIEW
from ..dataio.data import frame_fingerprint
from ..dataio.dataset_overview import (
    characteristic_columns,
    characteristic_label,
    text_characteristics,
    text_screens,
)
from ..figures.corpus_figures import OVERVIEW_VISIBLE_ROWS, make_corpus_overview_figure
from ..shared import progress
from ..shared.icons import md_literal
from ..shared.session_keys import CORPUS_CHARACTERISTIC
from . import corpus_navigation, loading
from .corpus_layout_ui import chart_layout
from .corpus_overview import draw_overview_chart, find_selection, visible_page
from .rail_form import drop_stale

if TYPE_CHECKING:
    from streamlit.delta_generator import DeltaGenerator

    from ..dataio.data import FrameKey

_SCREEN_KEY = "corpus_characteristic_screen"
_ALL_SCREENS = "All screens"


@st.cache_data(show_spinner=False, max_entries=32)
def _characteristics(
    _words: pd.DataFrame,
    words_key: FrameKey,  # noqa: ARG001 — the cache key
    screen: str | None,
) -> pd.DataFrame:
    progress.report()  # A miss: real work.
    return text_characteristics(_words, screen=screen)


@st.cache_data(show_spinner=False, max_entries=32)
def _screens(
    _words: pd.DataFrame,
    words_key: FrameKey,  # noqa: ARG001 — the cache key
) -> list[str]:
    return text_screens(_words)


def _characteristic_choice(host: DeltaGenerator, columns: dict[str, str]) -> str:
    """The column of the characteristic picked in ``host``."""
    drop_stale(CORPUS_CHARACTERISTIC, list(columns))
    choice = corpus_navigation.edit_corpus_option(
        host.selectbox,
        "Text characteristic",
        options=list(columns),
        format_func=lambda key: characteristic_label(columns[key]),
        key=CORPUS_CHARACTERISTIC,
    )
    return columns[cast("str", choice)]


def _screen_choice(host: DeltaGenerator, words: pd.DataFrame) -> str | None:
    """The one screen of each text to describe, or ``None`` for all of them;
    offered when the texts have more than one."""
    screens = _screens(words, frame_fingerprint(words))
    if len(screens) < 2:
        return None
    drop_stale(_SCREEN_KEY, [_ALL_SCREENS, *screens])
    choice = corpus_navigation.edit_corpus_option(
        host.selectbox,
        "Screen",
        options=[_ALL_SCREENS, *screens],
        key=_SCREEN_KEY,
        width=180,
        help="Count and average the words of one screen of each text, such as "
        "its passage without the question after it.",
    )
    return None if choice in (None, _ALL_SCREENS) else cast("str", choice)


def _caption(
    column: str, screen: str | None, *, start: int, shown: int, total: int
) -> str:
    counted = column == "# Words"
    text = (
        "Dots show each text's number of words."
        if counted
        else "Dots show the mean over each text's words, leaving out words "
        "without a value."
    )
    if screen is not None:
        text += f" Only the words of the {md_literal(screen)} screen."
    if total > OVERVIEW_VISIBLE_ROWS:
        text += f" Showing ranks {start + 1:,}–{start + shown:,} of {total:,}."
    return text


def render_text_characteristics(
    words: pd.DataFrame,
    *,
    measure_host: DeltaGenerator,
    layout_host: DeltaGenerator | None,
    download: Callable[..., Any],
    fonts: dict[str, Any],
    colors: tuple[str, str],
    pool_options: Callable[[str], list[str]] | None = None,
) -> None:
    """One chart of a characteristic by text, with every characteristic in the
    table under it."""
    column = _characteristic_choice(measure_host, characteristic_columns(words))
    label = characteristic_label(column)
    plot = st.container(key="corpus_characteristics_plot")
    heading = plot.container(
        horizontal=True, horizontal_alignment="distribute", vertical_alignment="bottom"
    )
    heading.subheader(f"{label} by text", anchor=False, width="content")
    screen = _screen_choice(heading, words)
    with loading.card(
        plot.empty(),
        key="corpus_characteristics",
        title="Describing the texts",
        reveal_on_work=True,
    ):
        table = _characteristics(words, frame_fingerprint(words), screen)
    if table.empty or column not in table:
        plot.info(
            "Text characteristics need each word's text and a Text ID in the "
            "Words table."
        )
        return
    field = "Text ID"
    chart = plot.container()
    ranked = (
        table.loc[table[column].notna(), [field, column]]
        .sort_values(column, ascending=False, kind="stable")
        .reset_index(drop=True)
    )
    lookup = st.container(horizontal=True, vertical_alignment="center")
    selected = find_selection(lookup, ranked[field].tolist(), "text")
    if selected is not None:
        value = ranked.loc[ranked[field] == selected, column].iloc[0]
        shown = f"{value:,.0f}" if column == "# Words" else f"{value:,.4g}"
        lookup.markdown(f"**{shown}** {label[:1].lower()}{label[1:]}")
    figure = None
    if ranked.empty:
        chart.info("No text in this selection has a value for this characteristic.")
    else:
        start, page = visible_page(ranked, field, selected)
        caption = _caption(
            column, screen, start=start, shown=len(page), total=len(ranked)
        )
        chart.caption(f"{caption} Select a dot to inspect a text.")
        layout = chart_layout(
            layout_host, key="corpus_characteristics", kind="overview", fonts=fonts
        )
        fig = make_corpus_overview_figure(
            page,
            group_col=field,
            value_col=column,
            measure_label=label,
            overview_spread="none",
            colors=colors,
            **layout.fonts,
        )
        # On touchscreens Plotly keeps its toolbar visible above the first point.
        fig.update_layout(margin_t=32)
        layout.apply(fig)
        figure = layout.figure(
            fig,
            columns=list(table.columns),
            colors=colors,
            measure_label=label,
            series_col=field,
            value_col=column,
            overview_spread="none",
        )
        page_ids = page[field].tolist()
        if selected is not None:
            fig.update_traces(
                marker_symbol=[
                    "diamond" if i == selected else "circle" for i in page_ids
                ]
            )
        draw_overview_chart(
            chart,
            fig,
            "text",
            page_ids,
            f"{label} by text. {caption}",
            pool_options=pool_options,
            name="corpus_characteristics_chart",
        )
    with st.expander(
        "Table and downloads", key="corpus_characteristics_table", on_change="rerun"
    ) as panel:
        if panel.open:
            st.dataframe(table, hide_index=True, width="stretch")
            download(
                st,
                table,
                name="text_characteristics.csv",
                key="dl_corpus_characteristics",
                recipe=dict(view=CHARACTERISTICS_VIEW, screen=screen, figure=figure),
            )
