"""Mark a passage in Stimulus & context and on the live reading."""

from __future__ import annotations

from collections.abc import Callable
from typing import cast

import pandas as pd
import streamlit as st

from ..dataio.annotations import current_dataset
from ..dataio.dataset_identity import dataset_share_id
from ..dataio.phrases import Phrase, passage_key, selected_interval


def _marks(key: str) -> dict[str, Phrase]:
    return cast(
        dict[str, Phrase], st.session_state.get("_passage_phrases", {}).get(key, {})
    )


def _key(ordered: pd.DataFrame) -> str | None:
    owner = current_dataset(st.session_state)
    if not owner:
        return None
    # An upload's name can be reused after removal. Its ID survives a rename
    # but belongs only to that upload. Built-in datasets have stable tokens.
    return passage_key(ordered, dataset_share_id(st.session_state, owner) or owner)


def _active(key: str) -> str:
    return str(st.session_state.get("_last_phrase", {}).get(key, ""))


def _choose(key: str, widget: str) -> None:
    st.session_state.setdefault("_last_phrase", {})[key] = st.session_state[widget]


def marked_words(words: pd.DataFrame) -> pd.DataFrame | None:
    """Give the plot overlay only the matching words on this page."""
    if not st.session_state.get("_passage_phrases") or "word_id" not in words:
        return None
    ordered = words.sort_values("word_id")
    if not (key := _key(ordered)) or not (phrase := _marks(key).get(_active(key))):
        return None
    return ordered.iloc[phrase.start : phrase.end + 1]


def _save(key: str, field: str, start: int, end: int) -> None:
    name = str(st.session_state[field]).strip()
    if not name:
        message = "Give the phrase a name."
    elif name in _marks(key):
        message = "Choose a different name, or remove the earlier mark first."
    else:
        saved = st.session_state.setdefault("_passage_phrases", {}).setdefault(key, {})
        saved[name] = Phrase(name, start, end)
        st.session_state.setdefault("_last_phrase", {})[key] = name
        message = "Phrase saved."
    st.session_state["_phrase_message"] = (field, message)


def _name_phrase(
    ordered: pd.DataFrame, key: str, start: int, end: int, *, source: str
) -> None:
    excerpt = " ".join(ordered["text"].iloc[start : end + 1].fillna("").astype(str))
    st.text(excerpt)
    field = f"phrase_name_{source}_{key}"
    with st.form(f"phrase_add_{source}_{key}", border=False, clear_on_submit=True):
        st.text_input(
            "Phrase name",
            max_chars=80,
            key=field,
            placeholder="For example, the answer",
        )
        st.caption("Saved for this passage and screen in this session only.")
        st.form_submit_button(
            "Save phrase",
            disabled=not excerpt.strip(),
            on_click=_save,
            args=(key, field, start, end),
        )
    notice = st.session_state.get("_phrase_message")
    if notice and notice[0] == field:
        st.caption(notice[1])
        del st.session_state["_phrase_message"]


def render_aoi_phrase(words: pd.DataFrame, rows: list[int]) -> None:
    """The grid returns positions in its input even after the user sorts it."""
    if "word_id" not in words:
        return
    ordered = words.reset_index(drop=True).sort_values("word_id")
    if not (key := _key(ordered)):
        return
    if not rows:
        st.caption("Select consecutive words to mark a phrase.")
        return
    interval = selected_interval(ordered.index, rows)
    if interval is None:
        st.caption("To mark one phrase, select consecutive words in the passage.")
        return
    with st.popover("Mark as phrase", width="stretch"):
        _name_phrase(ordered, key, *interval, source="aois")


def _new_phrase(words: pd.DataFrame, key: str) -> None:
    tokens = words["text"].fillna("").astype(str).tolist()

    def label(i: int) -> str:
        return f"{i + 1} · {tokens[i]}"

    with st.popover("Mark a phrase"):
        st.caption(
            "Search by word or position. Choose the same word twice to mark just one."
        )
        start = st.selectbox(
            "First word",
            range(len(tokens)),
            key=f"phrase_first_{key}",
            format_func=label,
        )
        end = st.selectbox(
            "Last word",
            range(start, len(tokens)),
            key=f"phrase_last_{key}_{start}",
            format_func=label,
        )
        _name_phrase(words, key, start, end, source="context")


def _remove(key: str, name: str) -> None:
    saved = _marks(key)
    saved.pop(name, None)
    if not saved:
        st.session_state["_passage_phrases"].pop(key, None)
    st.session_state.get("_last_phrase", {}).pop(key, None)


def render_phrase(
    words: pd.DataFrame,
    select_aois: Callable[[list[int]], None],
    *,
    in_rail: bool = False,
) -> Phrase | None:
    """Both menus edit one mark. Preserve table positions for the return trip."""
    if "word_id" not in words:
        return None
    ordered = words.reset_index(drop=True).sort_values("word_id")
    if not (key := _key(ordered)):
        return None
    saved = _marks(key)
    if in_rail:
        st.markdown("**Passage phrases**")
        if not saved:
            st.caption(
                "Select consecutive words in the AOI table, then choose Mark as phrase."
            )
            st.button(
                "Open AOIs", on_click=select_aois, args=([],), key="phrase_open_aois"
            )
            return None
    with st.container(horizontal=True, vertical_alignment="bottom"):
        if not in_rail:
            _new_phrase(ordered, key)
        if not saved:
            return None
        # Each menu has its own widget. Re-seed it on a change from elsewhere.
        surface = "rail" if in_rail else "context"
        names = ["", *saved]
        name = _active(key)
        index = names.index(name)
        widget = f"phrase_{surface}_{key}_{index}"
        st.selectbox(
            "Saved phrase",
            names,
            index=index,
            key=widget,
            width=220,
            format_func=lambda label: label or "No phrase",
            on_change=_choose,
            args=(key, widget),
        )
        if not name:
            return None
        phrase = saved[name]
        rows = ordered.index[phrase.start : phrase.end + 1].tolist()
        st.button(
            "Select in AOIs",
            key=f"phrase_select_{surface}",
            on_click=select_aois,
            args=(rows,),
        )
        st.button(
            "Remove mark",
            key=f"phrase_remove_{surface}",
            on_click=_remove,
            args=(key, name),
        )
    st.caption(
        "Underlined in Stimulus & context and on single static plots with visible words. This session only."
    )
    return phrase
