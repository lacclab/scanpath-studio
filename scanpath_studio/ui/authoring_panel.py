"""Linked tables for the drawing canvas. Selection never edits a fixation."""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING, Any

import pandas as pd
import streamlit as st

from ..shared.icons import md_literal

if TYPE_CHECKING:
    from streamlit.delta_generator import DeltaGenerator

_TAB = "author_inspector"
_WORD = "_author_inspected_word"
_REVEAL = "_author_reveal_selection"
_JUMP = "_author_next_tab"


def reset(*, has_path: bool) -> None:
    """A new canvas has no previous word or row to scroll to."""
    st.session_state.pop(_WORD, None)
    st.session_state.pop(_REVEAL, None)
    st.session_state[_JUMP] = "Fixations" if has_path else "Text"


def canvas_selection(action: str, word: int | None = None) -> None:
    """Reveal an explicit selection. Keep Text open during ordinary drawing."""
    ss = st.session_state
    ss[_WORD] = word
    if word is not None:
        ss[_JUMP] = "Words"
    elif action in {"select", "move"} or ss.get(_TAB) == "Words":
        ss[_JUMP] = "Fixations"


def inspected_word() -> int | None:
    word = st.session_state.get(_WORD)
    return (
        word
        if isinstance(word, int) and st.session_state.get(_TAB) == "Words"
        else None
    )


def reveal_selection() -> bool:
    return bool(st.session_state.pop(_REVEAL, False))


def tabs() -> tuple[DeltaGenerator, DeltaGenerator, DeltaGenerator]:
    ss = st.session_state
    if tab := ss.pop(_JUMP, None):
        ss[_TAB] = tab
    text, fixations, words = st.tabs(
        ["Text", "Fixations", "Words"], key=_TAB, on_change="rerun"
    )
    if ss.get(_TAB) != "Words":
        ss.pop(_WORD, None)
    return text, fixations, words


def _choose_fixation(fixation_id: int | None) -> None:
    st.session_state["_author_selected_fixation"] = fixation_id
    st.session_state[_REVEAL] = fixation_id is not None
    canvas_selection("select")


def _choose_row(key: str, ids: list[int], *, word: bool) -> None:
    selection = st.session_state[key]["selection"]
    # A click on the label, duration or ID should work just like the checkbox.
    if selection["cells"]:
        index = selection["cells"][0][0]
    else:
        index = selection["rows"][0] if selection["rows"] else -1
    item = ids[index] if 0 <= index < len(ids) else None
    if word:
        st.session_state[_WORD] = item
    else:
        _choose_fixation(item)


def _table(
    frame: pd.DataFrame, selected: int | None, columns: dict[str, Any], *, word: bool
) -> None:
    key = "author_words_table" if word else "author_fixations_table"
    ids = frame["word_id" if word else "fixation_id"].astype(int).tolist()
    rows = [ids.index(selected)] if selected in ids else []
    previous = st.session_state.get(key, {}).get("selection", {})
    if previous.get("rows", []) != rows or previous.get("cells"):
        st.session_state[key] = {
            "selection": {"rows": rows, "columns": [], "cells": []}
        }
    st.dataframe(
        frame,
        key=key,
        hide_index=True,
        column_config=columns,
        selection_mode=["single-row", "single-cell"],
        on_select=partial(_choose_row, key, ids, word=word),
        alt="Select a word to see its box and assigned fixations."
        if word
        else "Select a fixation to find its marker and edit its duration or target word.",
        height=min((len(frame) + 1) * 35 + 3, 353),
        row_height=35,
    )


def fixation_table(words: pd.DataFrame, path: pd.DataFrame) -> None:
    if path.empty:
        st.caption(
            "Click the drawing area to add a fixation. You can also enter coordinates in **Edit fixation rows** below."
        )
        return
    frame = path[["order_in_trial", "word_id", "duration_ms", "fixation_id"]].copy()
    frame["target"] = (
        frame["word_id"].map(words.set_index("word_id")["text"]).fillna("No target")
    )
    _table(
        frame[["order_in_trial", "target", "word_id", "duration_ms", "fixation_id"]],
        st.session_state.get("_author_selected_fixation"),
        {
            "order_in_trial": st.column_config.NumberColumn("Order", width=66),
            "target": "Target word",
            "word_id": st.column_config.NumberColumn(
                "Word ID",
                width=80,
                help="The word’s position in the passage, counting from 1.",
            ),
            "duration_ms": st.column_config.NumberColumn(
                "ms", width=70, help="Fixation duration in milliseconds."
            ),
            "fixation_id": None,
        },
        word=False,
    )
    st.caption("Select a row to find its marker and edit its duration or target.")
    st.button(
        "Edit rows",
        on_click=_open_grid,
        help="Open the full table below the canvas to edit positions and reading order.",
    )


def _open_grid() -> None:
    st.session_state["author_full_table"] = True


def word_table(
    words: pd.DataFrame, path: pd.DataFrame, *, editable: bool
) -> dict[str, Any] | None:
    """Inspect a box and its visits. Assignment and placement are explicit actions."""
    if words.empty:
        st.caption("Enter a passage under **Text** to create word boxes.")
        return None
    word = inspected_word()
    frame = words[["word_id", "text", "line_idx", "x", "y", "width", "height"]].copy()
    frame["fixations"] = (
        frame["word_id"].map(path["word_id"].value_counts()).fillna(0).astype(int)
    )
    totals = path.groupby("word_id")["duration_ms"].sum()
    frame["total_ms"] = frame["word_id"].map(totals).fillna(0)
    _table(
        frame[
            [
                "word_id",
                "text",
                "fixations",
                "total_ms",
                "line_idx",
                "x",
                "y",
                "width",
                "height",
            ]
        ],
        word,
        {
            "word_id": st.column_config.NumberColumn("ID", width=54),
            "text": "Word",
            "fixations": st.column_config.NumberColumn("Fixations", width=90),
            "total_ms": st.column_config.NumberColumn(
                "Total ms",
                width=84,
                help="Time spent on all fixations assigned to this word.",
            ),
            "line_idx": None,
            "x": None,
            "y": None,
            "width": None,
            "height": None,
        },
        word=True,
    )
    if word is None or not 1 <= word <= len(words):
        st.caption(
            f"{len(words)} {'word' if len(words) == 1 else 'words'} · Select a word to see its box and assigned fixations."
        )
        return None
    box = words.iloc[word - 1]
    st.markdown(
        f"**{md_literal(str(box['text']))}** · Word {word} of {len(words)} · Line {int(box['line_idx']) + 1}"
    )
    st.caption(
        f"Word box · X {box.x:g} · Y {box.y:g} · {box.width:g} × {box.height:g} px"
    )
    visits = path[path["word_id"].eq(word)]
    if not visits.empty:
        jumps = st.container(horizontal=True, vertical_alignment="center", gap="xsmall")
        jumps.caption("Select fixation")
        for order, fixation_id in zip(
            visits["order_in_trial"].astype(int),
            visits["fixation_id"].astype(int),
            strict=True,
        ):
            jumps.button(
                str(order),
                key=f"author_visit_{fixation_id}",
                on_click=_choose_fixation,
                args=(fixation_id,),
                help=f"Select fixation {order} on the canvas.",
            )
    return _word_actions(path, box, word, editable=editable)


def _word_actions(
    path: pd.DataFrame, box: pd.Series, word: int, *, editable: bool
) -> dict[str, Any] | None:
    actions = st.container(horizontal=True, gap="xsmall")
    selected = st.session_state.get("_author_selected_fixation")
    match = path[path["fixation_id"].eq(selected or -1)]
    if not match.empty:
        fix = match.iloc[0]
        if fix.word_id != word and actions.button(
            f"Assign to fixation {int(fix.order_in_trial)}",
            disabled=not editable,
            help="Change this fixation’s target word without moving the marker.",
        ):
            return {
                "type": "update",
                "fixation_id": selected,
                "word_id": word,
                "x": fix.x,
                "y": fix.y,
            }
    if actions.button(
        "Add fixation",
        disabled=not editable,
        help="Add a fixation at the center of this word.",
    ):
        return {
            "type": "add",
            "word_id": word,
            "x": box.x + box.width / 2,
            "y": box.y + box.height / 2,
        }
    return None
