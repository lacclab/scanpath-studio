"""The widgets that annotate single fixations and words.

The figure's right-click menu and the data panel (`data_panel`) ask for the
dialog here; 🗂️ Data → **Annotations** lists and exports what it saves
(`annotations_ui`). Everything is read and written through
:mod:`scanpath_studio.dataio.annotations`.
"""

from __future__ import annotations

from collections.abc import Sequence

import pandas as pd
import streamlit as st

from ..dataio.annotations import Key, annotate_items, item_marks, known_item_tags
from ..dataio.data import PER_TRIAL_CACHE_ENTRIES, frame_fingerprint
from ..dataio.item_annotations import (
    WORDS,
    Change,
    Item,
    Mark,
    make_mark,
    marks_for,
    readings_of_words,
)
from ..shared.icons import ICONS, md_literal
from . import dialogs
from .crash_report import guarded

_FLAG_KEY = "annotate_items_flag"
_TAGS_KEY = "annotate_items_tags"
_EVERYONE_KEY = "annotate_items_everyone"
_FLAGGED, _NOT_FLAGGED = "Flagged", "Not flagged"


def ask(kind: str, reading: Key, items: Sequence[Item], title: str) -> None:
    """Open the dialog for ``items`` of ``reading`` on this run (a callback)."""
    for key in (_FLAG_KEY, _TAGS_KEY, _EVERYONE_KEY):
        st.session_state.pop(key, None)
    dialogs.arm(dialogs.AnnotateItems(kind, reading, tuple(items), title))


def render_dialog(words: pd.DataFrame) -> None:
    """Open the dialog when it was asked for. ``words`` is the dataset's whole
    words table, for *Apply to all readers of this text*."""
    asked = dialogs.armed()
    if isinstance(asked, dialogs.AnnotateItems):
        opened = st.dialog(md_literal(asked.title), on_dismiss=dialogs.close)
        opened(_annotate_dialog)(asked, words)


@guarded()
def _annotate_dialog(asked: dialogs.AnnotateItems, words: pd.DataFrame) -> None:
    """A flag and tags for the items, kept when *Save* is pressed. Its buttons
    act on their return value and rerun the app: a dialog body is a fragment."""
    kind, reading, items = asked.kind, asked.reading, asked.items
    saved = item_marks(kind, *reading)
    marks = [
        mark or make_mark(kind, item)
        for mark, item in zip(marks_for(kind, saved, items), items, strict=True)
    ]
    common = set.intersection(*(set(mark["tags"]) for mark in marks))
    flagged = _flag_field(marks)
    st.session_state.setdefault(_TAGS_KEY, sorted(common))
    tags = st.multiselect(
        "Tags",
        options=sorted({*known_item_tags(), *st.session_state[_TAGS_KEY]}),
        key=_TAGS_KEY,
        accept_new_options=True,
        placeholder="Choose tags or type a new one",
        wrap=True,
    )
    some = {tag for mark in marks for tag in mark["tags"]} - common - set(tags)
    if some:
        named = ", ".join(md_literal(tag) for tag in sorted(some))
        st.caption(f"Only some of these have: {named}. They keep those tags.")
    everyone = _everyone_field(words, reading, items) if kind == WORDS else {}
    save, cancel = st.columns(2, gap="small")
    if save.button(
        "Save",
        key="annotate_items_save",
        icon=ICONS["save"],
        type="primary",
        width="stretch",
    ):
        chosen = {tag.strip() for tag in tags} - {""}
        change = Change(
            flagged=flagged,
            add=tuple(sorted(chosen)),
            remove=tuple(sorted(common - chosen)),
        )
        annotate_items(kind, reading, items, change)
        # Another reader's own flag is cleared only when this edit clears one.
        cleared = flagged is False and any(mark["flagged"] for mark in marks)
        shared = change._replace(flagged=flagged if flagged or cleared else None)
        for other, same in everyone.items():
            annotate_items(kind, other, same, shared)
        dialogs.close()
        st.rerun(scope="app")
    if cancel.button("Cancel", key="annotate_items_cancel", width="stretch"):
        dialogs.close()
        st.rerun(scope="app")


def _flag_field(marks: Sequence[Mark]) -> bool | None:
    """The flag control's answer; ``None`` leaves each item's flag as it is,
    offered only when some are flagged and some are not."""
    flags = {mark["flagged"] for mark in marks}
    if len(flags) == 1:
        st.session_state.setdefault(_FLAG_KEY, flags.pop())
        return st.checkbox("Flagged for review", key=_FLAG_KEY)
    count = sum(mark["flagged"] for mark in marks)
    answer = st.segmented_control(
        "Flagged for review",
        options=(_FLAGGED, _NOT_FLAGGED),
        key=_FLAG_KEY,
        help=f"{count} of {len(marks)} are flagged. Choose neither to keep each "
        "one as it is.",
    )
    return None if answer is None else answer == _FLAGGED


@st.cache_data(show_spinner=False, max_entries=PER_TRIAL_CACHE_ENTRIES)
def _c_readings_of_words(
    _words: pd.DataFrame,
    words_key: object,  # noqa: ARG001 — the frame, in the cache key
    reading: Key,
    items: tuple[Item, ...],
) -> dict[Key, list[Item]]:
    return readings_of_words(_words, reading, items)


def _everyone_field(
    words: pd.DataFrame, reading: Key, items: Sequence[Item]
) -> dict[Key, list[Item]]:
    """The same words in every other trial on this text, when *Apply to all
    readers* is ticked."""
    others = _c_readings_of_words(
        words, frame_fingerprint(words), reading, tuple(items)
    )
    if not others:
        return {}
    trials = len({key[:2] for key in others})
    ticked = st.checkbox(
        "Apply to all readers of this text",
        key=_EVERYONE_KEY,
        help=f"Also annotates {'this word' if len(items) == 1 else 'these words'} "
        f"in the {trials:,} other {'trial' if trials == 1 else 'trials'} on this "
        "text, trials the filters hide included. Their other tags stay.",
    )
    return others if ticked else {}
