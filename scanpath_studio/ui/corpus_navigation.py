"""Corpus navigation and the published bookmarks for its summaries and profiles."""

from __future__ import annotations

from collections.abc import Callable, Hashable, Sequence
from functools import partial
from typing import TYPE_CHECKING, TypeVar, cast

import streamlit as st

from ..analysis.aggregation import MEASURES, Measure
from ..analysis.analysis_recipe import OVERVIEW_VIEWS
from ..dataio.dataset_overview import N_WORDS
from ..shared.constants import sentence_analysis_enabled
from ..shared.session_keys import (
    CORPUS_CHARACTERISTIC,
    CORPUS_GROUP_BY,
    CORPUS_MEASURE,
    CORPUS_SHOW,
    CORPUS_SPREAD,
    CORPUS_SUBTAB,
    CorpusSection,
)
from .menu import ARRIVED_KEY
from .widget_model import ModelMenu, commit_pending_choice, dataset_owner

if TYPE_CHECKING:
    from streamlit.delta_generator import DeltaGenerator

DESTINATION_KEY = "corpus_destination"
_KEYS = (
    CORPUS_SUBTAB,
    CORPUS_GROUP_BY,
    CORPUS_MEASURE,
    CORPUS_SPREAD,
    CORPUS_SHOW,
    CORPUS_CHARACTERISTIC,
)
#: The sections with one value per text or participant.
_SUMMARIES = (CorpusSection.OVERVIEW, CorpusSection.TEXT_CHARACTERISTICS)
_LAST_ROUTE = "_corpus_navigation_route"
_PROFILE = {
    "text": CorpusSection.PER_TEXT,
    "participant": CorpusSection.PER_PARTICIPANT,
}
_DESTINATIONS = {
    CorpusSection.TEXT_CHARACTERISTICS: "Texts",
    CorpusSection.PER_TEXT: "Texts",
    CorpusSection.PER_PARTICIPANT: "Participants",
    CorpusSection.GROUPS: "Groups",
    CorpusSection.PER_SENTENCE: "Sentences",
}


def _measure_by_label(label: object) -> Measure | None:
    """Read a visible label from a detail control or an older bookmark."""
    matches = [measure for measure in MEASURES.values() if measure.label == label]
    return matches[0] if len(matches) == 1 else None


def destinations() -> list[str]:
    values = ["Texts", "Participants", "Groups"]
    if sentence_analysis_enabled():
        values.append("Sentences")
    return values


def open_profile(group_by: str) -> None:
    """Open a detail view underneath the selected summary."""
    st.session_state[CORPUS_SUBTAB] = _PROFILE[group_by]
    st.session_state[CORPUS_GROUP_BY] = group_by.capitalize()


def open_characteristics() -> None:
    """Open the texts' own properties, beside their reading measures."""
    commit_pending_choice(CORPUS_MEASURE)
    commit_pending_choice(CORPUS_SPREAD)
    commit_pending_choice(CORPUS_SHOW)
    st.session_state[CORPUS_SUBTAB] = CorpusSection.TEXT_CHARACTERISTICS
    st.session_state[CORPUS_GROUP_BY] = "Text"


def _open_summary(group_by: str) -> None:
    if st.session_state.get(CORPUS_SUBTAB) in _SUMMARIES:
        commit_pending_choice(CORPUS_SHOW)
    st.session_state[CORPUS_SUBTAB] = CorpusSection.OVERVIEW
    st.session_state[CORPUS_GROUP_BY] = group_by


def _choose_destination(*, has_text: bool) -> None:
    state = st.session_state
    destination = state[DESTINATION_KEY]
    section = state.get(CORPUS_SUBTAB)
    detail_key = _detail_measure_key(section)
    commit_pending_choice(detail_key or CORPUS_MEASURE)
    if section == CorpusSection.OVERVIEW:
        commit_pending_choice(CORPUS_SPREAD)
    if section in _SUMMARIES:
        commit_pending_choice(CORPUS_SHOW)
    if section == CorpusSection.TEXT_CHARACTERISTICS:
        commit_pending_choice(CORPUS_CHARACTERISTIC)
    if destination == "Groups":
        if section in (
            CorpusSection.OVERVIEW,
            CorpusSection.TEXT_CHARACTERISTICS,
            CorpusSection.PER_TEXT,
            CorpusSection.PER_PARTICIPANT,
        ):
            measure = _measure_by_label(state.get(detail_key)) if detail_key else None
            measure = measure or MEASURES.get(state.get(CORPUS_MEASURE))
            if measure is not None:
                state["cmp_measure"] = state["pgrp_measure"] = measure.label
        state[CORPUS_SUBTAB] = CorpusSection.GROUPS
    elif destination == "Sentences":
        state[CORPUS_SUBTAB] = CorpusSection.PER_SENTENCE
    elif destination == "Texts" and not has_text:
        open_profile("text")
    else:
        _open_summary("Text" if destination == "Texts" else "Participant")


def _detail_prefix(section: str | None) -> str | None:
    if section == CorpusSection.GROUPS:
        return "cmp" if st.session_state.get("groups_compare", True) else "pgrp"
    return {CorpusSection.PER_TEXT: "ptext", CorpusSection.PER_PARTICIPANT: "prdr"}.get(
        section
    )


def _detail_measure_key(section: str | None) -> str | None:
    prefix = _detail_prefix(section)
    return f"{prefix}_measure" if prefix else None


def section_owner() -> tuple[object, ...]:
    """The summary or detail before its chart and reading selectors draw."""
    return dataset_owner(CORPUS_SUBTAB, CORPUS_GROUP_BY)


def chart_owner() -> tuple[object, ...]:
    section = st.session_state.get(CORPUS_SUBTAB)
    prefix = _detail_prefix(section)
    parents = (CORPUS_SUBTAB, CORPUS_GROUP_BY)
    if prefix:
        parents += (f"{prefix}_view",)
        parents += (
            ("prdr_pid",)
            if prefix == "prdr"
            else (f"{prefix}_text", f"{prefix}_screen")
        )
    return (*dataset_owner(*parents), prefix)


_T = TypeVar("_T")


def edit_corpus_option(
    widget: Callable[..., _T],
    label: str,
    *,
    key: str,
    owner: Callable[[], tuple[object, ...]] = chart_owner,
    on_change: Callable[[], None] | None = None,
    **options: object,
) -> _T:
    """Edit a choice while its dataset, chart and displayed options still apply."""
    choices = cast("Sequence[Hashable]", options.get("options", ()))
    vocabulary: Hashable = tuple(choices)
    if "format_func" in options:
        # The browser reports displayed labels. A changed label retires the
        # editor even if its column name or reading ID stayed the same.
        format_choice = cast("Callable[[Hashable], str]", options["format_func"])
        labels = {choice: format_choice(choice) for choice in choices}
        vocabulary = tuple(labels.items())
        options["format_func"] = labels.__getitem__
    return ModelMenu(owner=owner).draw(
        widget,
        label,
        key=key,
        vocabulary=vocabulary,
        on_change=on_change,
        **options,
    )


def request_route() -> None:
    """Apply a guide's explicit section even when the page URL also changed."""
    st.session_state["_corpus_route_requested"] = True


def _routed_group(section: CorpusSection, group: str | None, *, has_text: bool) -> str:
    """The unit a section summarizes by: its own, else the one asked for."""
    if section in (CorpusSection.PER_TEXT, CorpusSection.TEXT_CHARACTERISTICS):
        return "Text"
    if (
        section == CorpusSection.PER_PARTICIPANT
        or not has_text
        or group == "Participant"
    ):
        return "Participant"
    return "Text"


def render_chooser(
    host: DeltaGenerator, *, has_text: bool, measures: list[Measure]
) -> tuple[CorpusSection, str]:
    """Draw one destination control and return its section and summary unit.

    One visible destination can represent a summary or its detail. The public
    link distinguishes them with two parameters, so it cannot be bound to
    just the visible widget. Update the route and its measure together to
    make a single browser history entry.
    """
    state = st.session_state
    query = tuple(st.query_params.get(k) or None for k in _KEYS)
    local = tuple(state.get(k) for k in _KEYS)
    last_address, last_state = state.get(_LAST_ROUTE, (None, None))
    restoring = (
        last_address is not None and query != last_address and local == last_state
    )
    # Coming back from another view, or from a Help action's bounce, arrives
    # with the page's parameters dropped. That empty address is not browser
    # history: the route stays where the viewer left it, and
    # `update_bookmark` writes it back to the URL.
    returned = state.get(ARRIVED_KEY, False) and not any(query)
    if state.pop("_corpus_route_requested", False) or returned:
        section, group, measure, spread, show, characteristic = local
        restoring = False
    elif last_address is None:
        section, group, measure, spread, show, characteristic = (
            q or s for q, s in zip(query, local, strict=True)
        )
    elif restoring:
        # Browser history changed the address; a tutorial or widget callback
        # that changed the local route for this run takes precedence.
        section, group, measure, spread, show, characteristic = query
    else:
        section, group, measure, spread, show, characteristic = local

    options = destinations()
    section = (
        CorpusSection(section)
        if _DESTINATIONS.get(section) in options
        else CorpusSection.OVERVIEW
    )
    if section == CorpusSection.TEXT_CHARACTERISTICS and not has_text:
        # A link or a change of dataset: there are no texts to compare.
        section = CorpusSection.OVERVIEW
    group = _routed_group(section, group, has_text=has_text)

    selected = MEASURES.get(measure) or _measure_by_label(measure) or measures[0]
    detail_key = _detail_measure_key(section)
    if detail_key and (restoring or (last_address is None and query[2])):
        state[detail_key] = selected.label
    # A profile may use a fixation measure. The word summary keeps its last
    # available word measure for the return trip.
    if selected not in measures:
        remembered = MEASURES.get(state.get(CORPUS_MEASURE))
        selected = remembered if remembered in measures else measures[0]
    spread = spread if spread in OVERVIEW_VIEWS else "Range"
    show = "All" if show == "All" else "List"
    # The section's own picker drops one these words don't have.
    characteristic = characteristic or N_WORDS
    route = (section, group, selected.key, spread, show, characteristic)
    for key, value in zip(_KEYS, route, strict=True):
        if state.get(key) != value:
            state[key] = value

    destination = _DESTINATIONS.get(
        section, "Texts" if group == "Text" else "Participants"
    )
    if state.get(DESTINATION_KEY) != destination:
        state[DESTINATION_KEY] = destination
    edit_corpus_option(
        host.segmented_control,
        "Corpus destination",
        options=options,
        key=DESTINATION_KEY,
        owner=section_owner,
        required=True,
        label_visibility="collapsed",
        on_change=partial(_choose_destination, has_text=has_text),
    )
    return section, group.lower()


def update_bookmark(*, has_text: bool, measures: list[Measure]) -> None:
    """Publish the measure selected after the view checks its available options."""
    state = st.session_state
    section, group, summary_key, spread, show, characteristic = (
        state[k] for k in _KEYS
    )
    selected = MEASURES[summary_key]
    detail_key = _detail_measure_key(section)
    if detail_key:
        selected = _measure_by_label(state.get(detail_key)) or selected
        if selected in measures:
            state[CORPUS_MEASURE] = selected.key
    address = (
        section if section != CorpusSection.OVERVIEW else None,
        group
        if section == CorpusSection.OVERVIEW and group == "Participant" and has_text
        else None,
        selected.key if selected != measures[0] else None,
        spread if section == CorpusSection.OVERVIEW and spread != "Range" else None,
        show if section in _SUMMARIES and show == "All" else None,
        characteristic
        if section == CorpusSection.TEXT_CHARACTERISTICS and characteristic != N_WORDS
        else None,
    )
    if address != tuple(st.query_params.get(k) or None for k in _KEYS):
        # An empty list removes a key from the encoded URL. Unrelated and
        # repeated parameters retain their values.
        st.query_params.update(
            dict(zip(_KEYS, (v or [] for v in address), strict=True))
        )
    state[_LAST_ROUTE] = (address, tuple(state[k] for k in _KEYS))


def back_to_summary(host: DeltaGenerator, section: str, *, has_text: bool) -> None:
    if section == CorpusSection.TEXT_CHARACTERISTICS:
        host.button(
            "Back to reading measures",
            key="corpus_back_to_summary",
            on_click=_open_summary,
            args=("Text",),
        )
        return
    if section == CorpusSection.PER_PARTICIPANT or (
        section == CorpusSection.PER_TEXT and has_text
    ):
        group = "Text" if section == CorpusSection.PER_TEXT else "Participant"
        host.button(
            "Back to texts" if group == "Text" else "Back to participants",
            key="corpus_back_to_summary",
            on_click=_open_summary,
            args=(group,),
        )
