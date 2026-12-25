"""Export's and Share's *Include the selection*."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import streamlit as st

from .figure_mode import Mode
from .selection import picked_names
from .session_keys import EXPORT_SELECTION, SELECTION_STATE_KEYS
from .widget_model import edit_model

if TYPE_CHECKING:
    from collections.abc import Mapping


def _counted(name: str, count: int) -> str:
    noun = name.removeprefix("selected_")
    return f"{count} selected {noun if count != 1 else noun.removesuffix('s')}"


def render_include_selection() -> None:
    """The switch that keeps the picked fixations and words marked outside the
    app; nothing while none are picked, or in a view that marks none."""
    state = st.session_state
    picked = {
        name: len(picked_names(state.get(key)))
        for name, key in SELECTION_STATE_KEYS.items()
    }
    if (
        not any(picked.values())
        or Mode.requested(cast("Mapping[str, object]", state)) is not Mode.STATIC
    ):
        return
    state.setdefault(EXPORT_SELECTION, True)
    shown = " and ".join(_counted(name, n) for name, n in picked.items() if n)
    edit_model(
        st.checkbox,
        "Include the selection",
        key=EXPORT_SELECTION,
        help=f"Mark the {shown} in exported figures, the share link, the code "
        "and the settings file.",
    )
