"""The highlights that read annotations: *Flagged* and *Tagged* in Filters &
highlights, and *Flagged words* and *Tagged words* in Word highlights.

The figure builders read an annotation from two columns of the tables
(`item_annotations.annotated_table`). Here the open dataset's annotations are
put on the readings on screen, while a highlight asks for them.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

import pandas as pd
import streamlit as st

from ..shared.session_keys import (
    COMPARE_STYLE_SIDES,
    FIXATION_FLAG_TAGS,
    HIGHLIGHT_TAGS,
)
from .annotations import ANNOTATIONS_STATE_KEY, live_store
from .item_annotations import (
    ANNOTATED_COLUMNS,
    FIXATIONS,
    WORDS,
    Mark,
    annotated_table,
)


def annotated_with(kind: str) -> set[str]:
    """Which of ``"flagged"`` and ``"tagged"`` some fixation (or word) of the
    open dataset is."""
    store = st.session_state.get(ANNOTATIONS_STATE_KEY) or {}
    marks = [mark for entry in store.values() for mark in entry.get(kind) or ()]
    return {
        name
        for name, field in (("flagged", "flagged"), ("tagged", "tags"))
        if any(mark.get(field) for mark in marks)
    }


def readable_rules(
    fixations: pd.DataFrame | None, *, foreign: bool = False
) -> set[str]:
    """Which of the *Flagged* and *Tagged* rules can find anything on a
    reading: those of the open dataset's annotations, none of which a
    ``foreign`` reading (another dataset's) has, and those of its own columns."""
    columns = () if fixations is None else fixations.columns
    own = {rule for rule, column in ANNOTATED_COLUMNS.items() if column in columns}
    return own if foreign else own | annotated_with(FIXATIONS)


def without_idle_rules(
    flags: Mapping[str, Mapping[str, Any]],
    fixations: pd.DataFrame | None,
    *,
    foreign: bool = False,
) -> dict[str, Any]:
    """``flags`` with each rule off that `readable_rules` leaves out. Its
    control is greyed out on its stored choice, so the figure, its label and
    its code must not carry it."""
    idle = ANNOTATED_COLUMNS.keys() - readable_rules(fixations, foreign=foreign)
    return {
        rule: {**look, "mode": "Off"} if rule in idle else look
        for rule, look in flags.items()
    }


def highlights_annotated(kind: str) -> bool:
    """Whether a setting of this session's figure marks (or hides) annotated
    fixations, or words."""
    state = st.session_state
    if kind == WORDS:
        return bool(
            state.get("global_critical_span_style", "None") != "None"
            and state.get("global_highlight_column") in ANNOTATED_COLUMNS.values()
        )
    sides = ("global", *(f"cmp{slot}" for _, slot in COMPARE_STYLE_SIDES[1:]))
    return any(
        state.get(f"{side}_fixclass_{rule}_mode", "Off") != "Off"
        for side in sides
        for rule in ANNOTATED_COLUMNS
    )


def word_highlight_drawn(state: Mapping[Any, Any]) -> bool:
    """Whether the stimulus layers on screen draw the word highlight's style."""
    style = str(state.get("global_critical_span_style", "None"))
    if style == "None" or not state.get("global_show_stimulus", True):
        return False
    return style == "Mark border" or bool(state.get("global_show_word_labels", True))


def drawn_parts(kind: str, mark: Mark | None) -> set[str]:
    """What of a fixation's (or word's) ``mark`` this session's figure takes
    over from the page: ``"flagged"`` and ``"tagged"`` as it highlights each,
    and both for a fixation it hides."""
    state = st.session_state
    if mark is None:
        return set()
    modes: dict[str, object] = {}
    if kind == WORDS:
        column = state.get("global_highlight_column")
        drawn = word_highlight_drawn(state)
        rules = {r for r, c in ANNOTATED_COLUMNS.items() if drawn and c == column}
        wanted = state.get(HIGHLIGHT_TAGS)
    else:
        modes = {r: state.get(f"global_fixclass_{r}_mode") for r in ANNOTATED_COLUMNS}
        drawn = bool(state.get("global_show_fixations", True))
        rules = {
            rule
            for rule, mode in modes.items()
            if drawn and mode in ("Highlight", "Hide")
        }
        wanted = state.get(FIXATION_FLAG_TAGS)
    tagged = bool(mark["tags"]) and (not wanted or bool({*wanted} & {*mark["tags"]}))
    has = {"flagged": bool(mark.get("flagged")), "tagged": tagged}
    parts = {rule for rule in rules if has[rule]}
    if any(modes.get(part) == "Hide" for part in parts):
        return set(ANNOTATED_COLUMNS)
    return parts


def with_annotated_rows(
    words: pd.DataFrame, fixations: pd.DataFrame, reading: tuple[str, str]
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """A reading of the open dataset with the flag and tags of its words and
    fixations in columns, for the highlights that read them. A table is left as
    it is, and its figure's cache entry with it, while no highlight does."""
    from .data import assign_derived

    tables = {WORDS: words, FIXATIONS: fixations}
    wanted = [kind for kind in tables if highlights_annotated(kind)]
    if not wanted:
        return words, fixations
    own = {key: e for key, e in live_store().items() if key[:2] == reading}
    for kind in wanted:
        frame = tables[kind]
        marked = annotated_table(kind, frame, own)
        if marked is not frame:
            stated = [(key, e.get(kind)) for key, e in sorted(own.items())]
            assign_derived(marked, "annotated_table", frame, json.dumps(stated))
            tables[kind] = marked
    return tables[WORDS], tables[FIXATIONS]
