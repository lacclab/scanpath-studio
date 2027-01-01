"""The Corpus Analysis landing view and its links into the detailed analyses."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING, Any, NamedTuple, cast

import pandas as pd
import streamlit as st

from ..analysis.aggregation import (
    MEASURES,
    Measure,
    available_measures,
    corpus_overview,
    shared_word_values,
    text_screen_options,
)
from ..analysis.analysis_recipe import OVERVIEW_VIEWS
from ..analysis.computations import measure_description
from ..dataio.column_names import active_all
from ..dataio.data import frame_fingerprint
from ..dataio.multipart import SCREEN_ID
from ..figures.corpus_code import Chart
from ..figures.corpus_figures import OVERVIEW_VISIBLE_ROWS
from ..figures.figure_style import PLOTLY_CONFIG
from ..shared.constants import plural
from ..shared.icons import ICONS
from ..shared.session_keys import CORPUS_MEASURE, CORPUS_SHOW, CORPUS_SPREAD
from . import context_menu, corpus_code_ui, corpus_navigation
from .corpus_layout_ui import chart_layout
from .rail_form import drop_stale
from .widget_model import commit_pending_choice, live_editor_key

if TYPE_CHECKING:
    import plotly.graph_objects as go
    from streamlit.delta_generator import DeltaGenerator

    from ..dataio.data import FrameKey

PENDING_TEXT = "_corpus_overview_open_text"
GROUP_MEANS_VIEW = "Group means & difference"


@st.cache_data(show_spinner=False)
def _summary(
    _words: pd.DataFrame,
    words_key: FrameKey,  # noqa: ARG001 — the cache key
    measure_key: str,
    group_by: str,
    spread: str,
) -> pd.DataFrame:
    return corpus_overview(_words, MEASURES[measure_key], group_by, spread=spread)


@st.cache_data(show_spinner=False, max_entries=32)
def _shared_flags(
    _words: pd.DataFrame,
    words_key: FrameKey,  # noqa: ARG001 — the cache key
    measure_key: str,
) -> tuple[bool, bool]:
    """Whether all or any of this measure's values belong to shared stimuli."""
    shared = shared_word_values(_words, MEASURES[measure_key])
    if shared is None:
        return False, False
    return bool(shared.all()), bool(shared.any())


@st.cache_data(show_spinner=False, max_entries=32)
def profile_screens(
    _words: pd.DataFrame,
    words_key: FrameKey,  # noqa: ARG001 — the cache key
    field: str,
    selected: object,
) -> list[str]:
    return text_screen_options(_words, field, selected)


def _open_profile(group_by: str) -> None:
    state = st.session_state
    selection_key = f"corpus_inspect_{group_by}"
    commit_pending_choice(CORPUS_MEASURE)
    commit_pending_choice(CORPUS_SPREAD)
    commit_pending_choice(CORPUS_SHOW)
    commit_pending_choice(selection_key)
    identifier = state.get(selection_key)
    measure_label = MEASURES[state[CORPUS_MEASURE]].label
    corpus_navigation.open_profile(group_by)
    if group_by == "text":
        if identifier is not None:
            state[PENDING_TEXT] = identifier
            if state.get("overview_screen_text") == identifier:
                commit_pending_choice("overview_screen")
                state["ptext_screen"] = state.get("overview_screen")
        state["ptext_view"] = "Cohort profile"
        state["ptext_measure"] = measure_label
    else:
        if identifier is not None:
            state["prdr_pid"] = str(identifier)
        state["prdr_view"] = "Distribution vs cohort"
        state["prdr_measure"] = measure_label


def keep_first_group() -> None:
    """Carry the first group's definition across the one- and two-group controls."""
    state = st.session_state
    adding = state["groups_compare"]
    source, target = ("pgrp", "cmp") if adding else ("cmp", "pgrp")
    mode = state.get(f"{source}_mode")
    if mode is None:
        return
    state[f"{target}_mode"] = mode
    if mode == "Split a field":
        field = state.get(f"{source}_field")
        if field is None:
            return
        if adding and field != state.get("cmp_field"):
            state.pop("cmp_b", None)
        state[f"{target}_field"] = field
        old_values, new_values = ("pgrp_g", "cmp_a") if adding else ("cmp_a", "pgrp_g")
        state[new_values] = state.get(old_values, [])
        state[f"{new_values}_label"] = state.get(f"{old_values}_label", "")
    else:
        old, new = (
            ("pgrp_set0_", "cmp_setA_") if adding else ("cmp_setA_", "pgrp_set0_")
        )
        for key in list(state):
            if key.startswith(old):
                state[new + key.removeprefix(old)] = state[key]


def _format_value(value: float, measure: Measure) -> str:
    if pd.isna(value):
        return "—"
    if measure.is_rate:
        return f"{value:.1%}"
    number = f"{value:,.2f}".rstrip("0").rstrip(".")
    return f"{number} {measure.unit}" if measure.unit else number


def _selection_details(
    host: DeltaGenerator, row: pd.Series, group_by: str, measure: Measure
) -> None:
    if row["n_values"]:
        mean = _format_value(row["value"], measure)
        text = f"**{mean}** mean"
        if "sd" in row:
            if pd.isna(row["sd"]):
                text += " · SD unavailable with one observation"
            else:
                text += f" · SD {_format_value(row['sd'], measure)}"
        elif "lo" not in row:
            pass  # Spread is None: the mean alone.
        elif row["lo"] < row["hi"]:
            text += f" · {_format_value(row['lo'], measure)} to {_format_value(row['hi'], measure)}"
        elif group_by == "text" and row["n_participants"] == 1:
            text += " · One participant, no between-reader range"
        host.markdown(text)
        counts = plural(int(row["n_readings"]), "reading")
        if group_by == "text":
            counts += f" from {plural(int(row['n_participants']), 'participant')}"
        host.caption(
            f"{counts} · {int(row['n_values']):,} of {int(row['n_word_rows']):,} word observations measured"
        )
    else:
        host.caption(f"This {group_by} has no recorded values for this measure.")


def _chart_key(group_by: str, chart: str = "corpus_overview_chart") -> str:
    # A chart click and the lookup choose the same row. Retire the chart's
    # native ID whenever its lookup moves to a different dataset or summary.
    return f"{chart}_{live_editor_key(f'corpus_inspect_{group_by}')}"


class ShownGroups(NamedTuple):
    """The groups a summary chart draws, and how: a page of the ranked list,
    or every group side by side."""

    #: The chart's name: its widgets' prefix, and its click's.
    name: str
    #: The rows in the summary table's order, highest first.
    rows: pd.DataFrame
    #: The group behind each dot, in the chart's own order.
    ids: list[Any]
    #: ``plot_corpus_figure``'s keywords for this way of showing them.
    options: dict[str, Any]
    #: The rank of the group picked in the find box, 0 for none.
    highlight_rank: int
    #: What the caption says about the groups shown.
    note: str

    @property
    def kind(self) -> str:
        return str(self.options["kind"])

    @property
    def recipe(self) -> dict[str, Any]:
        """``options`` as a recipe's figure records them beside its kind."""
        return {name: v for name, v in self.options.items() if name != "kind"}


def shown_groups(
    measured: pd.DataFrame, field: str, selected: object, *, group_by: str, name: str
) -> ShownGroups:
    """What the *Show* choice draws of ``measured``, a summary table without
    its blank rows, highest first."""
    total = len(measured)
    ranked = measured[field].tolist()
    if st.session_state.get(CORPUS_SHOW) == "All":
        rank = ranked.index(selected) + 1 if selected in ranked else 0
        note = f" All {total:,} {group_by}s are shown, from the lowest to the highest."
        options = {"kind": "ranked", "row_label": f"{group_by.capitalize()}s"}
        return ShownGroups(f"{name}_all", measured, ranked[::-1], options, rank, note)
    start, page = visible_page(measured, field, selected)
    ids = page[field].tolist()
    note = (
        f" Showing ranks {start + 1:,}–{start + len(page):,} of {total:,}."
        if total > OVERVIEW_VISIBLE_ROWS
        else ""
    )
    rank = ids.index(selected) + 1 if selected in ids else 0
    return ShownGroups(name, page, ids, {"kind": "overview"}, rank, note)


def show_choice(host: DeltaGenerator | None, group_by: str) -> None:
    """The *Show* menu: the ranked list, a page at a time, or every group on
    one chart."""
    names = {"List": "Ranked list", "All": f"All {group_by}s"}
    corpus_navigation.edit_corpus_option(
        (host if host is not None else st).selectbox,
        "Show",
        key=CORPUS_SHOW,
        options=list(names),
        format_func=names.__getitem__,
        width=150,
        help=f"The ranked list names {OVERVIEW_VISIBLE_ROWS} {group_by}s at a time, "
        f"highest first. All {group_by}s puts every one side by side, from the "
        "lowest to the highest.",
    )


def draw_overview_chart(
    chart: DeltaGenerator,
    fig: go.Figure,
    group_by: str,
    shown: ShownGroups,
    alt: str,
    *,
    code: Chart,
    pool_options: Callable[[str], list[str]] | None = None,
) -> None:
    """A summary's dot chart: a click inspects a dot, a right-click opens
    its menu."""
    name, page_ids = f"{shown.name}_chart", shown.ids
    chart_key = _chart_key(group_by, name)
    chart.plotly_chart(
        fig,
        key=chart_key,
        width="stretch",
        config=PLOTLY_CONFIG,
        on_select=partial(
            _inspect_point,
            chart_key,
            group_by,
            page_ids,
            corpus_navigation.chart_owner(),
            name,
        ),
        selection_mode="points",
        alt=alt,
    )
    context_menu.render(
        chart,
        [
            _overview_menu(
                chart_key,
                group_by,
                page_ids,
                pool_options,
                value_axis="y" if shown.kind == "ranked" else "x",
            )
        ],
        key=OVERVIEW_MENU_KEY,
    )
    with chart:
        corpus_code_ui.render(code, key=name)


#: The right-click menu of the overview chart's dots.
OVERVIEW_MENU_KEY = "context_menu_corpus_overview"


def _overview_menu(
    chart_key: str,
    group_by: str,
    plotted_ids: list[Any],
    pool_options: Callable[[str], list[str]] | None = None,
    *,
    value_axis: str = "x",
) -> context_menu.Menu:
    """A dot's menu: inspect its text or participant, show its readings in
    the Scanpath view, leave it out of the pool, or copy its value.

    Leaving it out unpicks it in the pool's **Narrow by** filter, whose values
    ``pool_options`` gives, so the trial filters, the recipes and the CLI
    replaying them all carry it. It is offered while that filter lists more
    than one value; without ``pool_options``, never. The values are read
    now, so the menu, which session state keeps, holds a list of names and
    not the pool's frames.
    """
    options = pool_options(group_by) if pool_options is not None else []

    def inspect(index: int) -> None:
        if 0 <= index < len(plotted_ids):
            st.session_state[f"corpus_inspect_{group_by}"] = plotted_ids[index]

    def readings(index: int) -> None:
        from .trial_filters_ui import narrow_to
        from .url_state import go_scanpath

        if 0 <= index < len(plotted_ids):
            narrow_to(group_by, str(plotted_ids[index]))
            go_scanpath()

    def omit(index: int) -> None:
        from .trial_filters_ui import leave_out

        if 0 <= index < len(plotted_ids) and not leave_out(
            group_by, str(plotted_ids[index]), options
        ):
            st.toast(
                f"Couldn't leave this {group_by} out: the trial filters don't "
                "list it, or it is all they keep."
            )

    return context_menu.Menu(
        chart_key,
        f"This {group_by}",
        [
            context_menu.point_item("inspect", f"Inspect this {group_by}", inspect),
            context_menu.point_item(
                "readings", "Show its readings in Scanpath View", readings
            ),
            *(
                [
                    context_menu.point_item(
                        "leave_out", "Leave it out of this analysis", omit
                    )
                ]
                if len(options) > 1
                else []
            ),
            context_menu.Item(
                "copy", "Copy value", lambda: None, copy_point=value_axis
            ),
        ],
    )


def _inspect_point(
    chart_key: str,
    group_by: str,
    plotted_ids: list[Any],
    owner: tuple[Any, ...],
    name: str = "corpus_overview_chart",
) -> None:
    # A deselection can arrive after changing tabs or replacing the chart.
    chart = st.session_state.get(chart_key)
    points = chart["selection"]["points"] if chart is not None else []
    if (
        points
        and owner == corpus_navigation.chart_owner()
        and chart_key == _chart_key(group_by, name)
    ):
        position = points[-1]["point_index"]
        if 0 <= position < len(plotted_ids):
            st.session_state[f"corpus_inspect_{group_by}"] = plotted_ids[position]


def _measure_choice(words: pd.DataFrame, measure_host: DeltaGenerator) -> str:
    """The reading measure picked in ``measure_host``, from the per-word
    measures ``words`` has."""
    keys = [m.key for m in available_measures(words, None, per_word_only=True)]
    drop_stale(CORPUS_MEASURE, keys)
    choice = corpus_navigation.edit_corpus_option(
        measure_host.selectbox,
        "Reading measure",
        options=keys,
        format_func=lambda k: MEASURES[k].label,
        key=CORPUS_MEASURE,
    )
    # A selectbox with options and no blank entry always returns one of them.
    return cast("str", choice)


def find_selection(lookup: DeltaGenerator, ids: list[Any], group_by: str) -> object:
    """The text or participant picked in the find box, or ``None``."""
    selection_key = f"corpus_inspect_{group_by}"
    if st.session_state.get(selection_key) is not None:
        drop_stale(selection_key, ids)
    return corpus_navigation.edit_corpus_option(
        lookup.selectbox,
        f"Find a {group_by}",
        options=ids,
        index=None,
        placeholder=f"Find a {group_by}…",
        key=selection_key,
        label_visibility="collapsed",
        width=280,
    )


def visible_page(
    measured: pd.DataFrame, field: str, selected: object
) -> tuple[int, pd.DataFrame]:
    """The chart's page of rows: its first rank (counted from 0) and its rows,
    the page holding ``selected`` or else the first."""
    rank = (
        int(pd.Index(measured[field]).get_indexer(pd.Index([selected]))[0])
        if selected is not None
        else 0
    )
    start = max(0, rank) // OVERVIEW_VISIBLE_ROWS * OVERVIEW_VISIBLE_ROWS
    return start, measured.iloc[start : start + OVERVIEW_VISIBLE_ROWS]


def _overview_detail(
    lookup: DeltaGenerator,
    words: pd.DataFrame,
    table: pd.DataFrame,
    selected: object,
    *,
    group_by: str,
    measure: Measure,
) -> None:
    field = table.columns[0]
    by_text = group_by == "text"
    if selected is not None:
        detail = lookup.container(key="corpus_overview_detail", width="stretch")
        if by_text:
            screens = profile_screens(words, frame_fingerprint(words), field, selected)
            st.session_state["overview_screen_text"] = (
                selected if len(screens) > 1 else None
            )
            if len(screens) > 1:
                detail.caption(f"Mean per word across all {len(screens)} screens")
                drop_stale("overview_screen", screens)
                corpus_navigation.edit_corpus_option(
                    detail.selectbox,
                    "Screen for word profile",
                    options=screens,
                    key="overview_screen",
                    help="This changes the profile you open. The summary still includes all screens.",
                )
        _selection_details(
            detail,
            table.loc[table[field] == selected].iloc[0],
            group_by,
            measure,
        )


def _shared_stimulus_notice(host: DeltaGenerator, label: str, group_by: str) -> None:
    st.info(
        "The Words table supplies one set of values per stimulus, shared across readings. "
        "To compare readings here, supply word measurements for each participant and trial."
    )
    host.button(
        label,
        icon=ICONS["open"],
        on_click=corpus_navigation.open_profile,
        args=(group_by,),
    )


def _spread_choice(host: DeltaGenerator | None, contributors: str) -> str:
    choice = corpus_navigation.edit_corpus_option(
        (host if host is not None else st).selectbox,
        "Spread",
        key=CORPUS_SPREAD,
        options=list(OVERVIEW_VIEWS),
        width=115,
        help=f"Range shows the lowest and highest means across {contributors}. "
        "SD shows one sample standard deviation on either side of the mean. "
        "None shows the means alone.",
    )
    return cast("str", choice)


def _overview_caption(
    measured: pd.DataFrame, words: pd.DataFrame, contributors: str
) -> str:
    explanation = (
        f"Dots show means, with each {contributors.removesuffix('s')} counting equally."
    )
    if "sd" in measured:
        explanation += f" Lines show ±1 SD across {contributors}."
    elif "lo" in measured:
        explanation += f" Lines show the range across {contributors}."
    if "sd" in measured and measured["sd"].isna().any():
        explanation += f" SD requires at least two {contributors}."
    if SCREEN_ID in words:
        explanation = "Each reading includes words from all screens. " + explanation
    return explanation


def _overview_heading(
    plot: DeltaGenerator, measure: Measure, group_by: str, *, any_shared: bool
) -> None:
    weighting = "Words with a recorded value are averaged within each reading. " + (
        "Repeated readings are averaged for each participant, then each participant contributes equally to the text mean."
        if group_by == "text"
        else "Each reading contributes equally to the participant mean."
    )
    plot.subheader(
        f"{measure.label.partition(' — ')[0]} by {group_by}",
        help=f"{measure_description(measure.column)}\n\n{weighting}",
        anchor=False,
    )
    if any_shared:
        plot.caption(
            "The summary excludes shared stimulus values copied across readings."
        )


def _characteristics_button(host: DeltaGenerator, group_by: str) -> None:
    """The way from the texts' reading measures to their own properties;
    a participant has none to show."""
    if group_by != "text":
        return
    host.button(
        "Text characteristics",
        key="corpus_open_characteristics",
        icon=ICONS["texts"],
        on_click=corpus_navigation.open_characteristics,
        help="Compare the texts themselves: their number of words and the "
        "mean of each word feature, such as word length.",
    )


def render_corpus_overview(
    words: pd.DataFrame,
    *,
    group_by: str,
    profile_host: DeltaGenerator,
    measure_host: DeltaGenerator,
    download: Callable[..., Any],
    canvas_width: int,
    base_font_size: int,
    font_family: str,
    colors: tuple[str, str],
    layout_host: DeltaGenerator | None = None,
    pool_options: Callable[[str], list[str]] | None = None,
) -> None:
    key = _measure_choice(words, measure_host)
    measure = MEASURES[key]
    words_key = frame_fingerprint(words)
    all_shared, any_shared = _shared_flags(words, words_key, key)
    by_text = group_by == "text"
    _characteristics_button(profile_host, group_by)
    profile_label = "Open word profile" if by_text else "Open participant profile"
    if all_shared:
        _shared_stimulus_notice(profile_host, profile_label, group_by)
        return
    plot = st.container(key="corpus_overview_plot")
    contributors = "participants" if by_text else "readings"
    show_choice(layout_host, group_by)
    spread = _spread_choice(layout_host, contributors)
    _overview_heading(plot, measure, group_by, any_shared=any_shared)
    table = _summary(words, words_key, key, group_by, spread)
    if table.empty:
        plot.info(
            f"No word rows have the IDs needed to compare {group_by}s in this selection."
        )
        return
    field = table.columns[0]
    chart = plot.container()
    lookup = st.container(horizontal=True, vertical_alignment="center")
    selected = find_selection(lookup, table[field].tolist(), group_by)
    profile_host.button(
        profile_label,
        key="corpus_open_profile",
        icon=ICONS["open"],
        on_click=_open_profile,
        args=(group_by,),
    )
    _overview_detail(lookup, words, table, selected, group_by=group_by, measure=measure)
    measured = table.loc[table["value"].notna()]
    figure = None
    if measured.empty:
        chart.info(
            "None of the selected readings has a value for this measure. Choose "
            "another reading measure or change the trial filters."
        )
    else:
        shown = shown_groups(
            measured, field, selected, group_by=group_by, name="corpus_overview"
        )
        explanation = _overview_caption(measured, words, contributors) + shown.note
        chart.caption(
            explanation
            + f" Select a dot or use Find a {group_by} below the chart to see details."
        )
        layout = chart_layout(
            layout_host,
            key=shown.name,
            kind=shown.kind,
            fonts=dict(
                canvas_width=canvas_width,
                base_font_size=base_font_size,
                font_family=font_family,
            ),
        )
        plotted = Chart(
            shown.rows,
            **shown.options,
            highlight_rank=shown.highlight_rank,
            series_col=field,
            measure_label=measure.axis_label,
            as_percent=measure.is_rate,
            overview_spread=spread.lower(),
            colors=colors,
            **layout.fonts,
            **layout.style.to_mapping(),
        )
        fig = plotted.draw()
        figure = layout.figure(
            fig,
            columns=list(table.columns),
            colors=colors,
            measure_label=measure.axis_label,
            series_col=field,
            value_col="value",
            as_percent=measure.is_rate,
            **shown.recipe,
        )
        if spread != "Range":
            figure["overview_spread"] = spread.lower()
        draw_overview_chart(
            chart,
            fig,
            group_by,
            shown,
            f"{measure.axis_label} by {group_by}. {explanation}",
            code=plotted,
            pool_options=pool_options,
        )
    with st.expander(
        "Table and downloads", key="corpus_summary_table", on_change="rerun"
    ) as panel:
        if panel.open:
            _show_table(table, field, group_by.capitalize(), measure)
            if measure.is_rate:
                st.caption("The CSV stores rates as proportions from 0 to 1.")
            download(
                st,
                table,
                name=f"overview_by_{group_by}_{key}.csv",
                key="dl_corpus_overview",
                recipe=dict(
                    view=OVERVIEW_VIEWS[spread],
                    group_by=group_by,
                    measure=measure,
                    aggregation="mean",
                    figure=figure,
                ),
            )


def _show_table(
    table: pd.DataFrame, field: str, grouped: str, measure: Measure
) -> None:
    names = active_all(st.session_state)
    unit = f" ({measure.unit})" if measure.unit else ""
    stats = {
        col: st.column_config.NumberColumn(
            label + unit, format="percent" if measure.is_rate else "%.2f"
        )
        for col, label in (
            ("value", "Mean"),
            ("lo", "Minimum"),
            ("hi", "Maximum"),
            ("sd", "SD"),
        )
        if col in table
    }
    st.dataframe(
        table,
        hide_index=True,
        width="stretch",
        column_config={
            field: st.column_config.Column(grouped, help=names.display(field)),
            **stats,
            "n_readings": "Contributing readings",
            "n_participants": "Contributing participants",
            "n_values": "Words with a value",
            "n_word_rows": "Word observations",
        },
    )
