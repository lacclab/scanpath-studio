"""Editors for settings that also change through history, files, links and designs."""

from __future__ import annotations

from collections.abc import Callable, Hashable, KeysView, Mapping, Sequence
from dataclasses import dataclass
from typing import TypeVar, cast

import streamlit as st

_MISSING = object()
_T = TypeVar("_T")
_ENDPOINTS = {"__num_lo": 0, "__num_hi": 1}


@dataclass
class _Slot:
    key: str
    value: object
    identity: tuple[object, ...]
    generation: int = 0
    edited: bool = False


def _snapshot(value: object) -> object:
    return tuple(value) if isinstance(value, list) else value


def _display_value(value: object, view: str) -> object:
    if view in _ENDPOINTS and isinstance(value, (tuple, list)):
        return value[_ENDPOINTS[view]]
    return value


def model_keys() -> KeysView[str]:
    """Settings edited through temporary widgets in this session."""
    slots = cast(
        "dict[str, dict[str, _Slot]]", st.session_state.get("_model_widget_slots", {})
    )
    return slots.keys()


def edit_model(
    widget: Callable[..., _T],
    label: str,
    *,
    key: str,
    on_change: Callable[[], None] | None = None,
    **options: object,
) -> _T:
    """Edit a setting shared by several controls, links, files and history."""
    return ModelMenu().draw(widget, label, key=key, on_change=on_change, **options)


def _native_default(
    widget: Callable[..., object], options: dict[str, object], displayed: object
) -> bool:
    """Give the browser the model value when it mounts a formerly closed control."""
    if displayed is _MISSING:
        return False
    kind = getattr(widget, "__name__", None)
    if kind in ("selectbox", "radio"):
        choices = cast("Sequence[object]", options["options"])
        if displayed in choices:
            options["index"] = choices.index(displayed)
            return True
    elif kind in ("multiselect", "segmented_control"):
        # A popover can first mount in the browser several reruns after the
        # server drew it. Its initial chips or segment must match the model.
        options["default"] = displayed
        return True
    elif kind in (
        "checkbox",
        "color_picker",
        "toggle",
        "text_input",
        "select_slider",
    ) or ("min_value" in options and options.get("value", _MISSING) is not None):
        # An explicit None keeps a number box clearable (e.g. Auto legend size).
        options["value"] = displayed
        return True
    return False


def retire_model_editor(key: str) -> None:
    """Reject delayed input when a reading has no editable range."""
    st.session_state.get("_active_model_widgets", {}).pop(key, None)
    for slot in st.session_state.get("_model_widget_slots", {}).get(key, {}).values():
        slot.value = _MISSING


def begin_widget_render(*menus: str) -> None:
    """Retire the previous render's callback registrations after its final input arrives."""
    if menus:
        active = st.session_state.get("_active_model_widgets", {})
        for menu in menus:
            active.pop(menu, None)
    else:
        st.session_state.pop("_active_model_widgets", None)


class ModelMenu:
    """Draw the open menu's widgets as editors of plain session values."""

    def __init__(
        self, menu_key: str | None = None, *, owner: tuple[object, ...] | None = None
    ) -> None:
        self.key = menu_key
        self.owner = owner
        active = st.session_state.setdefault("_active_model_widgets", {})
        # Standalone controls share one callback registry for the render. A
        # named menu registers its own currently visible fields and endpoints.
        if menu_key is not None:
            active[menu_key] = {}
        self.active = active.setdefault(menu_key, {})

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
        slots = ss.setdefault("_model_widget_slots", {}).setdefault(key, {})
        model = ss.get(key, _MISSING)
        value = _snapshot(model)
        displayed = _display_value(model, view)
        identity = (
            self.owner,
            options.get("min_value"),
            options.get("max_value"),
            options.get("step"),
        )
        native_default = _native_default(widget, options, displayed)
        slot = slots.get(stem)
        changed = (
            slot is None
            or slot.value != value
            or slot.identity != identity
            or (self.owner is not None and slot.key not in ss)
            # Sorting crossed endpoints can restore the same model value
            # while the browser still holds the two numbers in reverse.
            or (
                native_default
                and _snapshot(ss.get(slot.key, displayed)) != _snapshot(displayed)
            )
        )
        if slot is None:
            slot = slots[stem] = _Slot(stem + "_0", value, identity)
        elif changed:
            # Streamlit also replaces a slider when its limits change, even
            # when the next trial can keep the same selected window.
            # A typed value can arrive several slider drags later. Retiring
            # that number box permanently keeps its old packet out of the model.
            # Switches and option pickers reuse identities for the same
            # displayed choice. Applying a preset repeatedly must not grow
            # Streamlit's widget metadata on every round trip.
            kind = getattr(widget, "__name__", None)
            if kind in (
                "toggle",
                "checkbox",
                "radio",
                "selectbox",
                "select_slider",
                "segmented_control",
                "text_input",
            ) or (kind == "multiselect" and not vocabulary):
                # A widget that received an edit can still send that edit
                # after Undo returns to the same choice. Its old ID cannot
                # be used again, even when the displayed choice matches.
                if slot.edited:
                    slot.generation += 1
                    slot.edited = False
                choice_key = f"{stem}_{slot.generation}_choice_{hash(value):x}"
                slot.key = (
                    choice_key + "_sync" if slot.key == choice_key else choice_key
                )
            else:
                slot.generation = (
                    1 - slot.generation if vocabulary else slot.generation + 1
                )
                slot.key = f"{stem}_{slot.generation}"
            slot.value = value
            slot.identity = identity
        self.active[control] = slot
        if (
            displayed is not _MISSING
            and not native_default
            and (changed or ss.get(slot.key, _MISSING) != displayed)
        ):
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
    menu_key: str | None,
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
    # All changes in the browser message are visible before any callback runs.
    # Typed values take precedence over the drag, in either callback order.
    if not view and _typed_edit(active, model_key):
        return
    if view in _ENDPOINTS:
        low = _endpoint_value(active, model_key, "__num_lo")
        high = _endpoint_value(active, model_key, "__num_hi")
        if low is None or high is None:
            return
        picked = (min(low, high), max(low, high))
    if _snapshot(picked) != slot.value:
        slot.edited = True
    ss[model_key] = picked
    # A crossed endpoint moves to the opposite end. Retire its old display
    # even when the other box's callback is the one that committed both edits.
    if ss[widget_key] == _display_value(picked, view):
        slot.value = _snapshot(picked)
    if callback is not None:
        callback()


def _endpoint_value(
    active: Mapping[tuple[str, str], _Slot], key: str, view: str
) -> int | float | None:
    # A rerun can interrupt drawing the pair between its two number boxes.
    slot = active.get((key, view))
    value = st.session_state.get(slot.key) if slot is not None else None
    return value if isinstance(value, (int, float)) else None


def _typed_edit(active: Mapping[tuple[str, str], _Slot], model_key: str) -> bool:
    for view in ("__num", *_ENDPOINTS):
        slot = active.get((model_key, view))
        if slot is not None:
            shown = _display_value(slot.value, view)
            if st.session_state.get(slot.key, shown) != shown:
                return True
    return False
