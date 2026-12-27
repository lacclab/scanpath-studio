"""Editors for settings that also change through history, files, links and designs."""

from __future__ import annotations

from collections.abc import Callable, Generator, Hashable, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from itertools import count
from typing import Literal, Protocol, TypeVar, cast

import streamlit as st
from streamlit.runtime.scriptrunner import get_script_run_ctx

from ..shared.session_keys import DATA_SOURCE_CHOICE, PUBLIC_DATASET_CHOICE

_MISSING = object()
_SCOPED_WIDGET_IDS = count()
_T = TypeVar("_T")
_ENDPOINTS = {"__num_lo": 0, "__num_hi": 1}


@dataclass
class _Slot:
    key: str
    value: object
    identity: tuple[object, ...]
    generation: int = 0
    edited: bool = False
    deferred: bool = False
    read_owner: Callable[[], tuple[object, ...]] | None = None


# Widgets can send input while a new page is drawing. Keep the callbacks of the
# last visible page until a full render has replaced it.
_Drawn = dict[str | None, dict[tuple[str, str], _Slot]]
_rendering: ContextVar[_Drawn | None] = ContextVar(
    "drawing_model_widgets", default=None
)


def _release_widget(key: str) -> None:
    """Release a retired editor's native option tables and callback captures.

    Streamlit keeps metadata for unmounted widget IDs, even after dropping
    their values. Our temporary editors own those IDs exclusively. No future
    callback should deserialize a delayed packet with their retired options.
    """
    ctx = get_script_run_ctx(suppress_warning=True)
    if ctx is None:
        return
    safe = ctx.session_state
    # The public lookup first lets a superseded script stop before it can
    # discard state already used by its replacement.
    has_value = key in safe
    with safe._lock:
        state = safe._state
        widget_id = state.get_widget_id_from_key(key)
        if widget_id is not None:
            if has_value:
                del safe[key]
            state._new_widget_state.widget_metadata.pop(widget_id, None)


@contextmanager
def widget_render(*reading_controls: str) -> Generator[None]:
    """Publish this page's editors together once the render completes."""
    # A new reading can have the same bounds as the previous one. Accept its
    # range edits only after its slider and endpoint boxes register together.
    # A Save or Cancel callback can run before other callbacks from its packet.
    # Reject their edits immediately, and release their native metadata here
    # after Streamlit has finished dispatching the packet.
    for retired in st.session_state.pop("_discarded_editor_widgets", ()):
        _release_widget(retired)
    previous = {
        slot.key
        for menu in st.session_state.get("_active_model_widgets", {}).values()
        for slot in menu.values()
    }
    commit_deferred_edits()
    begin_widget_render(*reading_controls)
    drawn: _Drawn = {}
    token = _rendering.set(drawn)
    try:
        yield
        st.session_state["_active_model_widgets"] = drawn
        current = {slot.key for menu in drawn.values() for slot in menu.values()}
        for retired in previous - current:
            _release_widget(retired)
    finally:
        _rendering.reset(token)


def _snapshot(value: object) -> object:
    return tuple(value) if isinstance(value, list) else value


def _display_value(value: object, view: str) -> object:
    # Older settings can store a fractional index-label size. Its editor
    # displays whole pixels and preserves the stored size until an edit.
    if view == "__num_px" and isinstance(value, (int, float)):
        return round(value)
    if view in _ENDPOINTS and isinstance(value, (tuple, list)):
        return value[_ENDPOINTS[view]]
    return value


def dataset_owner(*parent_keys: str) -> tuple[object, ...]:
    """The active dataset, including a source change still drawing its new controls."""
    state = st.session_state
    return (
        state.get(DATA_SOURCE_CHOICE),
        state.get(PUBLIC_DATASET_CHOICE),
        state.get("_filters_for"),
        *(state.get(key) for key in parent_keys),
    )


def edit_model(
    widget: Callable[..., _T],
    label: str,
    *,
    key: str | tuple[str, str],
    on_change: Callable[[], None] | Literal["ignore"] | None = None,
    **options: object,
) -> _T:
    """Edit a setting shared by several controls, links, files and history. A
    second control of one setting has a ``(key, view)`` of its own."""
    editor = ModelMenu(owner=() if on_change == "ignore" else None)
    return editor.draw(widget, label, key=key, on_change=on_change, **options)


def _multiselect_display(
    widget: Callable[..., object],
    options: Mapping[str, object],
    displayed: object,
    vocabulary: Hashable,
) -> tuple[object, tuple[object, ...], bool]:
    """Project a selection onto the available chips and remember its hidden fields."""
    if (
        getattr(widget, "__name__", "") not in ("multiselect", "pills")
        or not vocabulary
        or not isinstance(displayed, (list, tuple))
    ):
        return displayed, (), False
    choices = set(cast("Sequence[Hashable]", options["options"]))
    hidden = tuple(item for item in displayed if item not in choices)
    visible = [item for item in displayed if item in choices] if hidden else displayed
    # Streamlit maps each default back to an index with a linear search.
    # Its session-value path serializes the selected labels in one pass.
    return visible, hidden, len(visible) * len(choices) > 65536


def _native_default(
    widget: Callable[..., object], options: dict[str, object], displayed: object
) -> bool:
    """Give the browser the model value when it mounts a formerly closed control."""
    if displayed is _MISSING:
        return False
    kind = getattr(widget, "__name__", None)
    if kind in ("selectbox", "radio"):
        if kind == "selectbox" and options.get("index", 0) is None:
            # A cleared selectbox deserializes to its index default.
            return False
        choices = cast("Sequence[object]", options["options"])
        if displayed in choices:
            options["index"] = choices.index(displayed)
            return True
    elif kind in ("multiselect", "pills", "segmented_control", "pagination"):
        # A popover can first mount in the browser several reruns after the
        # server drew it. Its initial chips or segment must match the model.
        options["default"] = displayed
        return True
    elif kind in (
        "checkbox",
        "color_picker",
        "toggle",
        "text_input",
        "text_area",
        "select_slider",
    ) or ("min_value" in options and options.get("value", _MISSING) is not None):
        # An explicit None keeps a number box clearable (e.g. Auto legend size).
        options["value"] = displayed
        return True
    return False


def discard_editor_value(key: str) -> None:
    """Dispose of a finished draft and its standalone editors."""
    state = st.session_state
    state.pop(key, None)
    active = state.get("_active_model_widgets", {}).get(None, {})
    drawn = (_rendering.get() or {}).get(None, {})
    for view, slot in state.get("_model_widget_slots", {}).pop(key, {}).items():
        active.pop((key, view), None)
        drawn.pop((key, view), None)
        state.setdefault("_discarded_editor_widgets", set()).add(slot.key)


def retire_model_editor(key: str) -> None:
    """Reject delayed input when the choices of an existing editor change meaning."""
    st.session_state.get("_active_model_widgets", {}).pop(key, None)
    for slot in st.session_state.get("_model_widget_slots", {}).get(key, {}).values():
        slot.value = _MISSING


def begin_widget_render(*menus: str) -> None:
    """Retire menus drawn in isolation. A whole page publishes its menus on completion."""
    if _rendering.get() is not None:
        return
    active = st.session_state.get("_active_model_widgets", {})
    for menu in menus:
        active.pop(menu, None)


class ModelMenu:
    """Draw a menu's widgets as editors of plain session values."""

    def __init__(
        self,
        menu_key: str | None = None,
        *,
        owner: tuple[object, ...] | Callable[[], tuple[object, ...]] | None = None,
        paired: bool = False,
    ) -> None:
        self.key = menu_key
        self.read_owner = None if isinstance(owner, tuple) else owner
        self.owner = self.read_owner() if self.read_owner is not None else owner
        active = st.session_state.setdefault("_active_model_widgets", {})
        # Standalone controls share one callback registry for the render. A
        # named menu registers its own currently visible fields and endpoints.
        drawing = _rendering.get()
        # A numeric editor registers its slider and boxes together. A partially
        # drawn pair must never combine a new lower box with a retired upper box.
        if menu_key is not None and (paired or drawing is None):
            active[menu_key] = {}
        self.active = active.setdefault(menu_key, {})
        self.drawn = drawing.setdefault(menu_key, {}) if drawing is not None else None
        if paired and self.drawn is not None:
            self.drawn.clear()

    def draw(
        self,
        widget: Callable[..., _T],
        label: str | int,
        *,
        key: str | tuple[str, str],
        vocabulary: Hashable = (),
        on_change: Callable[[], None] | Literal["ignore"] | None = None,
        **options: object,
    ) -> _T:
        ss = st.session_state
        # The browser sends the displayed labels. A different column map needs
        # its own widget even when the underlying selection is still valid.
        # A slider and its number box edit one setting through separate views.
        control = (key, "") if isinstance(key, str) else key
        key, view = control
        vocab = hash(vocabulary)
        stem = f"_{key}{view}_{vocab:x}"
        slots = ss.setdefault("_model_widget_slots", {}).setdefault(key, {})
        deferred = on_change == "ignore"
        _commit_deferred(self.key, control, self.active.get(control))
        model = ss.get(key, _MISSING)
        value = _snapshot(model)
        displayed = _display_value(model, view)
        displayed, hidden, send_selection = _multiselect_display(
            widget, options, displayed, vocabulary
        )
        identity = (
            self.owner,
            vocab,
            options.get("min_value"),
            options.get("max_value"),
            options.get("step"),
        )
        if send_selection:
            options.pop("default", None)
        native_default = not send_selection and _native_default(
            widget, options, displayed
        )
        slot = slots.get(view)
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
            first_key = (
                f"{stem}_mount_{next(_SCOPED_WIDGET_IDS)}"
                if self.owner is not None
                else stem + "_0"
            )
            slot = slots[view] = _Slot(first_key, value, identity)
        elif changed:
            # Streamlit also replaces a slider when its limits change, even
            # when the next trial can keep the same selected window.
            # A typed value can arrive several slider drags later. Retiring
            # that number box permanently keeps its old packet out of the model.
            # Switches and option pickers reuse identities for the same
            # displayed choice. Applying a preset repeatedly must not grow
            # Streamlit's widget metadata on every round trip.
            _release_widget(slot.key)
            kind = getattr(widget, "__name__", None)
            if self.owner is not None:
                slot.key = f"{stem}_mount_{next(_SCOPED_WIDGET_IDS)}"
            elif kind in (
                "toggle",
                "checkbox",
                "radio",
                "selectbox",
                "select_slider",
                "segmented_control",
                "pills",
                "text_input",
                "text_area",
                "multiselect",
            ):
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
        slot.read_owner = self.read_owner
        slot.deferred = deferred
        self.active[control] = slot
        if self.drawn is not None:
            self.drawn[control] = slot
        if (
            displayed is not _MISSING
            and not native_default
            and (send_selection or changed or ss.get(slot.key, _MISSING) != displayed)
        ):
            ss[slot.key] = displayed
        callback = (
            {"on_change": "ignore"}
            if deferred
            else {
                "on_change": None if options.get("disabled") else _commit,
                "args": (self.key, control, slot.key, on_change, hidden),
            }
        )
        result = widget(label, key=slot.key, **callback, **options)
        if displayed is _MISSING:
            ss[key] = result
            slot.value = _snapshot(result)
        return result


def shadow_stem(widget_key: str) -> str:
    """The name a `shadow_widget_key` key was made from (``_{name}__w{n}``),
    or ``widget_key`` itself when it is not one."""
    name, sep, generation = widget_key.rpartition("__w")
    if sep and name.startswith("_") and generation.isdigit():
        return name[1:]
    return widget_key


def shadow_widget_key(name: str, value: object, *, seed: bool = True) -> str:
    """The key a shadow widget showing ``value`` is drawn under.

    A shadow shows a value derived from wire keys it does not own, and writes
    them only from its own ``on_change``. Inside a popover a browser
    that once showed the widget keeps sending back the value it last showed, so
    a shadow re-seeded under one fixed key could take that stale value for a
    pick and write it back over a change made elsewhere (a link, a settings
    file, a design, another dataset). So, like the fixation window's slider,
    the widget moves to a fresh key whenever ``value`` changed without it: a
    widget the browser has never seen has nothing old to send back. Returns
    the key to draw under; its value is already ``value``.

    ``seed=False`` leaves the fresh key out of session state, and the caller
    passes ``value`` as the widget's own ``value=`` / ``index=``. Prefer it: a
    widget made inside a *closed* popover never receives a value set through
    session state, so the browser mounts it at its built-in default — a colour
    picker's ``#000000`` — and sends that back on the next rerun as if picked
    (the background turning black on a dataset switch). A widget's own default
    is in the element itself, so it mounts right whenever it is opened."""
    ss = st.session_state
    gen_key = f"_{name}_gen"
    generation = int(ss.get(gen_key) or 0)
    widget_key = f"_{name}__w{generation}"
    # Streamlit removes the widget when its menu closes. Keep its last shown
    # value so reopening an unchanged menu can reuse its browser identity.
    last_values = ss.setdefault("_shadow_display_values", {})
    if not generation or ss.get(widget_key, last_values.get(name)) != value:
        ss.pop(widget_key, None)
        generation += 1
        ss[gen_key] = generation
        widget_key = f"_{name}__w{generation}"
    last_values[name] = value
    if seed and widget_key not in ss:
        ss[widget_key] = value
    return widget_key


def shadow_key_missing(*keys: str) -> bool:
    """Also reject a retired editor whose old value arrived in a late packet."""
    state = st.session_state
    for key in keys:
        if key not in state:
            return True
        name = shadow_stem(key)
        if name != key and (
            f"_{name}_gen" not in state or key != _current_shadow(state, name)
        ):
            return True
    return False


class _EditorState(Protocol):
    """The editor registry can be read both in a live run and in an AppTest."""

    def __getitem__(self, key: str, /) -> object: ...


def _current_shadow(state: _EditorState, name: str) -> str:
    key = f"_{name}_gen"
    return f"_{name}__w{state[key]}"


def editor_bindings(state: _EditorState) -> dict[str, str]:
    """Physical control key to the model setting or derived value it edits."""
    try:
        active = cast("_Drawn", state["_active_model_widgets"])
    except KeyError:
        active = {}
    try:
        shadows = cast("Mapping[str, object]", state["_shadow_display_values"])
    except KeyError:
        shadows = {}
    return {
        **{
            slot.key: key
            for menu in active.values()
            for (key, _view), slot in menu.items()
        },
        **{_current_shadow(state, name): name for name in shadows},
    }


def _live_slot(key: str, view: str = "") -> _Slot | None:
    active = cast("_Drawn", st.session_state.get("_active_model_widgets", {}))
    return active.get(None, {}).get((key, view))


def live_editor_key(key: str) -> str | None:
    """The visible control editing this setting, if its panel is mounted."""
    slot = _live_slot(key)
    return slot.key if slot is not None else None


def submitted_choice(key: str, *views: str) -> object:
    """The parent's selection, including a change sent with one of its child controls."""
    model = st.session_state.get(key)
    for view in views:
        slot = _live_slot(key, view)
        if slot is not None and slot.value == _snapshot(model):
            value = st.session_state.get(slot.key, model)
            if value != model and (
                slot.read_owner is None or slot.read_owner() == slot.identity[0]
            ):
                return value
    return model


def commit_pending_choice(key: str, view: str = "") -> None:
    """Read a visible choice submitted in the same packet as a navigation click."""
    control = (key, view)
    slot = _live_slot(key, view)
    if slot is not None and st.session_state.get(slot.key, _MISSING) != slot.value:
        _commit(None, control, slot.key, None)


def _commit_deferred(
    menu_key: str | None, control: tuple[str, str], slot: _Slot | None
) -> None:
    if (
        slot is not None
        and slot.deferred
        and st.session_state.get(slot.key, _MISSING) != slot.value
    ):
        _commit(menu_key, control, slot.key, None)


def commit_deferred_edits(*also_submitted: str) -> None:
    """Collect text submitted with the next action while typing caused no rerun."""
    for key in also_submitted:
        commit_pending_choice(key)
    for menu_key, controls in st.session_state.get("_active_model_widgets", {}).items():
        for control, slot in controls.items():
            _commit_deferred(menu_key, control, slot)


def _commit(
    menu_key: str | None,
    control: tuple[str, str],
    widget_key: str,
    callback: Callable[[], None] | None,
    hidden: tuple[object, ...] = (),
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
        or (slot.read_owner is not None and slot.read_owner() != slot.identity[0])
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
    if hidden:
        # Keep a field selected on readings where it has no available chip.
        previous = ss[model_key]
        retained = set(hidden).union(picked)
        previous_fields = set(previous)
        picked = [field for field in previous if field in retained] + [
            field for field in picked if field not in previous_fields
        ]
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
