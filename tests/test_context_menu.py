"""The right-click menus: what a menu offers, and what a pick may run.

The browser half (the menu itself, right click, Shift+F10, long press) runs in
a real browser only; these pin the Python half that decides what each menu
holds and acts on a pick.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pandas as pd
import pytest
import streamlit as st

from scanpath_studio import annotations_ui, context_menu, controls, data_panel


class _Drawn:
    """Stands in for the component: records the ``data`` of its one draw."""

    def __init__(self) -> None:
        self.data: dict[str, Any] = {}

    def __call__(self, **kwargs: Any) -> None:
        self.data = kwargs["data"]


@pytest.fixture
def state() -> Any:
    session: dict[str, Any] = {}
    with patch.object(st, "session_state", session):
        yield session


def _render(menus: list[context_menu.Menu]) -> dict[str, Any]:
    drawn = _Drawn()
    with patch.object(context_menu, "_component", return_value=drawn):
        context_menu.render(st.container(), menus)
    return drawn.data


def _pick(state: dict[str, Any], target: str, action: str) -> None:
    state[context_menu.MENU_KEY] = {
        "pick": {"target": target, "action": action, "nonce": 1}
    }
    context_menu._on_pick()


def test_a_pick_runs_only_what_this_run_offered(state):
    ran: list[str] = []
    _render(
        [
            context_menu.Menu(
                "viz_view_heatmap",
                "Heatmap preset",
                [context_menu.Item("apply", "Apply", lambda: ran.append("apply"))],
            )
        ]
    )
    _pick(state, "viz_view_heatmap", "apply")
    _pick(state, "viz_view_heatmap", "delete")
    _pick(state, "viz_view_scanpath", "apply")
    assert ran == ["apply"]


def test_dividers_never_lead_trail_or_double_and_an_empty_menu_is_left_out(state):
    noop = context_menu.Item("a", "A", lambda: None)
    data = _render(
        [
            context_menu.Menu("one", "One", [None, noop, None, None, noop, None]),
            context_menu.Menu("none", "None", [None]),
        ]
    )
    assert set(data["targets"]) == {"st-key-one"}
    items = data["targets"]["st-key-one"]["items"]
    assert items == [{"action": "a", "label": "A"}, "-", {"action": "a", "label": "A"}]


def test_a_settings_menu_asked_for_is_handed_to_the_browser_once(state):
    state[context_menu.PENDING_SETTINGS_KEY] = "fix"
    assert _render([])["open_settings"] == "fix"
    assert _render([])["open_settings"] is None


def test_duplicate_keeps_the_design_and_lands_right_after_it(state):
    state[controls.DESIGN_PRESETS_KEY] = {
        "Mine": {"global_show_saccades": False},
        "Mine copy": {"global_show_saccades": True},
        "Other": {},
    }
    assert controls.duplicate_design_preset("Mine") == "Mine copy 2"
    saved = state[controls.DESIGN_PRESETS_KEY]
    assert list(saved) == ["Mine", "Mine copy 2", "Mine copy", "Other"]
    assert saved["Mine copy 2"] == {"global_show_saccades": False}
    assert saved["Mine copy 2"] is not saved["Mine"]
    assert controls.duplicate_design_preset("Missing") is None


def test_a_disabled_tile_offers_no_apply_and_a_lit_tile_offers_no_reapply(state):
    def actions(name: str, current: str, **kw: bool) -> list[str]:
        menu = controls._tile_menu(name, name.title(), current, **kw)
        return [item.action for item in menu.items if item is not None]

    assert actions("illustration", "scanpath", comparing=True, has_time=True) == []
    assert actions("scanpath", "scanpath", comparing=False, has_time=True) == ["save"]
    assert actions("heatmap", "scanpath", comparing=False, has_time=True) == [
        "apply",
        "save",
    ]
    assert "settings" in actions("custom", "scanpath", comparing=False, has_time=True)


def _menu(state: dict[str, Any], **pick: Any) -> None:
    state[data_panel.LINK_COMPONENT_KEY] = {"menu": pick}
    data_panel._on_menu()


def test_the_figure_menu_switches_only_known_layers(state):
    state["global_show_saccades"] = True
    _menu(state, action="layer", key="global_show_saccades")
    _menu(state, action="layer", key="global_palette")
    assert state["global_show_saccades"] is False
    assert "global_palette" not in state


@pytest.mark.parametrize("ms", [0, -5, "120", True, None, float("nan")])
def test_hide_shorter_ignores_a_duration_that_is_not_one(state, ms):
    _menu(state, action="hide_shorter", ms=ms)
    assert "global_fixclass_short_mode" not in state


def test_hide_shorter_sets_the_short_fixation_filter(state):
    _menu(state, action="hide_shorter", ms=151.6)
    assert state["global_fixclass_short_threshold_ms"] == 152
    assert state["global_fixclass_short_mode"] == "Hide"


def test_star_from_the_figure_keeps_tags_and_note(state):
    store = {("p1", "t1"): {"star": False, "tags": ["Review"], "note": "odd"}}
    star_key = (
        f"{annotations_ui.WIDGET_PREFIX}star_{annotations_ui.widget_slug('p1', 't1')}"
    )
    state[star_key] = False
    with patch("scanpath_studio.annotations.live_store", return_value=store):
        assert annotations_ui.toggle_star("p1", "t1") is True
    assert store[("p1", "t1")] == {"star": True, "tags": ["Review"], "note": "odd"}
    assert star_key not in state


def test_fixation_facts_follow_reading_order_and_copy_one_decimal():
    fixations = pd.DataFrame(
        {
            "order_in_trial": [2, 1],
            "timestamp_ms": [300.0, 100.0],
            "x": [10.25, 3.0],
            "y": [5.0, float("nan")],
            "duration_ms": [120.0, float("nan")],
        }
    )
    durations, lines = data_panel._fixation_facts(fixations)
    assert durations == [None, 120.0]
    assert lines == ["1\t3\t\t", "2\t10.2\t5\t120"]


#: Names that share a class under Streamlit's key rule: punctuation, two Hebrew
#: words of one length, emoji.
_CLASHING_NAMES = ["My preset", "My-preset", "שלום", "עולם", "🎨", "🌊"]


def test_presets_whose_names_share_a_css_class_keep_their_own_menus(state):
    menus = [controls._design_menu(name) for name in _CLASHING_NAMES]
    data = _render(menus)
    assert len(data["targets"]) == len(_CLASHING_NAMES)
    titles = [data["targets"][context_menu.css_key(m.key)]["title"] for m in menus]
    assert titles == _CLASHING_NAMES
    applied: list[str] = []
    with patch.object(controls, "_apply_view_preset", applied.append):
        _render([controls._design_menu(name) for name in _CLASHING_NAMES])
        _pick(state, controls.design_row_key("My-preset"), "apply")
        _pick(state, controls.design_row_key("עולם"), "apply")
    assert applied == ["My-preset", "עולם"]


def test_a_pick_on_a_row_that_moved_away_acts_on_nothing(state):
    """A pick sent before the browser saw a delete names the old row."""
    ran: list[str] = []
    with patch.object(controls, "save_design_preset", ran.append):
        _render([controls._design_menu(name) for name in ("A", "B", "C")])
        _render([controls._design_menu(name) for name in ("A", "C")])
        _pick(state, controls.design_row_key("B"), "update")
    assert ran == []


def _saved_designs_app() -> None:
    import streamlit as st

    from scanpath_studio import controls

    controls._render_saved_designs(st.container())


def test_each_saved_preset_row_carries_its_menu_key():
    """The rows and the menus must agree on the key, or no right click finds one."""
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_function(_saved_designs_app, default_timeout=30)
    at.session_state[controls.DESIGN_PRESETS_KEY] = {n: {} for n in _CLASHING_NAMES}
    at.run()
    assert not at.exception, at.exception

    def keys(node: Any) -> list[str]:
        own = (
            [node.key]
            if str(getattr(node, "key", "")).startswith("design_row_")
            else []
        )
        children = getattr(node, "children", None)
        kids = children.values() if isinstance(children, dict) else []
        return own + [key for child in kids for key in keys(child)]

    assert keys(at._tree) == [controls._design_menu(n).key for n in _CLASHING_NAMES]
