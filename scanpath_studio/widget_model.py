"""Editors for settings that also change through history, files, links and designs."""

from __future__ import annotations

from collections.abc import Callable, Hashable
from dataclasses import dataclass
from typing import TypeVar

import streamlit as st

_MISSING = object()
_T = TypeVar("_T")


@dataclass
class _Slot:
    key: str
    value: object


def _snapshot(value: object) -> object:
    return tuple(value) if isinstance(value, list) else value


def begin_widget_render() -> None:
    """Retire the previous render's callback registrations after its final input arrives."""
    st.session_state.pop("_active_model_widgets", None)


class ModelMenu:
    """Draw the open menu's widgets as editors of plain session values."""

    def __init__(self, menu_key: str) -> None:
        self.key = menu_key
        active = st.session_state.setdefault("_active_model_widgets", {})
        self.active = active[menu_key] = {}

    def draw(
        self,
        widget: Callable[..., _T],
        label: str,
        *,
        key: str | tuple[str, str],
        vocabulary: Hashable = (),
        on_change: Callable[[], None] | None = None,
        **options: object,
    ) -> _T:
        ss = st.session_state
        # The browser sends the displayed labels. A different column map needs
        # its own widget even when the underlying selection is still valid.
        # A slider and its number box edit one setting through separate views.
        control = (key, "") if isinstance(key, str) else key
        key, view = control
        stem = f"_{key}{view}_{hash(vocabulary):x}"
        slots = ss.setdefault("_model_widget_slots", {})
        displayed = ss.get(key, _MISSING)
        value = _snapshot(displayed)
        slot = slots.get(stem)
        if slot is None:
            slot = slots[stem] = _Slot(stem + "_a", value)
        elif slot.value != value:
            # Retire the identity the browser last saw. Two slots bound the
            # option tables Streamlit retains across Undo and repeated edits.
            slot.key = stem + ("_b" if slot.key.endswith("_a") else "_a")
            slot.value = value
        self.active[control] = slot
        if displayed is not _MISSING and ss.get(slot.key, _MISSING) != displayed:
            ss[slot.key] = displayed
        result = widget(
            label,
            key=slot.key,
            on_change=None if options.get("disabled") else _commit,
            args=(self.key, control, slot.key, on_change),
            **options,
        )
        if displayed is _MISSING:
            ss[key] = result
            slot.value = _snapshot(result)
        return result


def _commit(
    menu_key: str,
    control: tuple[str, str],
    widget_key: str,
    callback: Callable[[], None] | None,
) -> None:
    ss = st.session_state
    model_key, view = control
    active = ss.get("_active_model_widgets", {}).get(menu_key, {})
    slot = active.get(control)
    picked = ss.get(widget_key, _MISSING)
    if (
        slot is None
        or slot.key != widget_key
        or _snapshot(ss.get(model_key, _MISSING)) != slot.value
        or picked is _MISSING
    ):
        return
    # Streamlit delivers every changed value before invoking the callbacks.
    # When both halves change together, the exact value typed into the box wins.
    number = active.get((model_key, "__num")) if not view else None
    if (
        number is not None
        and _snapshot(ss.get(number.key, number.value)) != number.value
    ):
        return
    ss[model_key] = picked
    slot.value = _snapshot(picked)
    if callback is not None:
        callback()
