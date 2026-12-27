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

from scanpath_studio.dataio.item_annotations import Item
from scanpath_studio.ui import annotations_ui, context_menu, controls, data_panel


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


def test_the_figure_menu_switches_only_known_live_layers(state):
    state["global_show_saccades"] = True
    state["global_show_raw_gaze"] = False
    state[controls.LAYER_GATES_KEY] = {
        "global_show_saccades": False,
        "global_show_raw_gaze": True,
    }
    _menu(state, action="layer", key="global_show_saccades")
    _menu(state, action="layer", key="global_show_raw_gaze")
    _menu(state, action="layer", key="global_palette")
    assert state["global_show_saccades"] is False
    assert state["global_show_raw_gaze"] is False
    assert "global_palette" not in state
    assert [layer["key"] for layer in data_panel._menu_layers()] == [
        "global_show_saccades"
    ]


def test_a_layer_rows_menu_offers_show_only_while_the_switch_is_live(state):
    state[controls.LAYER_GATES_KEY] = {
        "global_show_fixations": False,
        "global_show_saccades": False,
        "global_show_heatmap": False,
        "global_show_raw_gaze": True,
    }
    state.update(
        global_show_fixations=True,
        global_show_saccades=True,
        global_show_heatmap=False,
        global_show_raw_gaze=False,
    )
    live = controls._layer_menu("heatmap", "Heatmap", "global_show_heatmap")
    greyed = controls._layer_menu("rawgaze", "Raw gaze", "global_show_raw_gaze")
    assert [i.action for i in live.items if i] == ["settings", "only"]
    assert [i.action for i in greyed.items if i] == ["settings"]
    assert live.items[0] is not None and live.items[0].settings == "heatmap"
    controls.show_only_layer("global_show_heatmap")
    assert state["global_show_heatmap"] is True
    assert state["global_show_fixations"] is False
    assert state["global_show_saccades"] is False
    assert state["global_show_raw_gaze"] is False


@pytest.mark.parametrize(
    ("which", "classes"),
    [
        (
            "hide_regressions",
            ["forward", "skip", "refixation", "return_sweep", "other"],
        ),
        ("only_regressions", ["regression"]),
        (
            "all",
            ["forward", "skip", "refixation", "return_sweep", "regression", "other"],
        ),
        ("nonsense", None),
    ],
)
def test_the_saccade_menu_sets_the_rails_saccade_filter(state, which, classes):
    state[data_panel._SACCADE_MENU_LIVE_KEY] = True
    _menu(state, action="saccades", which=which)
    assert state.get("global_saccade_classes") == classes


def test_show_regressions_puts_them_back_in_the_rails_order(state):
    state["global_saccade_classes"] = ["skip", "forward"]
    state[data_panel._SACCADE_MENU_LIVE_KEY] = True
    _menu(state, action="saccades", which="show_regressions")
    assert state["global_saccade_classes"] == ["forward", "skip", "regression"]


def test_a_saccade_pick_is_ignored_once_the_figure_offers_none(state):
    state[data_panel._SACCADE_MENU_LIVE_KEY] = False
    _menu(state, action="saccades", which="only_regressions")
    assert "global_saccade_classes" not in state


def test_saccade_lines_get_a_menu_only_on_screen_axes(state):
    assert data_panel._menu_saccades(spatial=True)["live"] is True
    assert data_panel._menu_saccades(spatial=False)["live"] is False
    state["global_show_saccades"] = False
    assert data_panel._menu_saccades(spatial=True)["live"] is False


def test_the_saccade_menu_names_the_filter_state(state):
    state["global_saccade_classes"] = ["regression"]
    menu = data_panel._menu_saccades(spatial=True)
    assert menu["filtered"] and menu["regressions"] and menu["only_regressions"]


def test_star_from_the_figure_keeps_tags_and_note(state):
    store = {("p1", "t1"): {"star": False, "tags": ["Review"], "note": "odd"}}
    star_key = (
        f"{annotations_ui.WIDGET_PREFIX}star_{annotations_ui.widget_slug('p1', 't1')}"
    )
    state[star_key] = False
    with patch("scanpath_studio.dataio.annotations.live_store", return_value=store):
        assert annotations_ui.toggle_star("p1", "t1") is True
    assert store[("p1", "t1")] == {"star": True, "tags": ["Review"], "note": "odd"}
    assert star_key not in state


def test_the_figure_star_follows_the_editors_screen_scope(state):
    store: dict = {}
    scope_key = annotations_ui._scope_key("p1", "t1")
    with patch("scanpath_studio.dataio.annotations.live_store", return_value=store):
        assert data_panel._menu_trial(("d", "p1", "t1", "2", None)) == {
            "starred": False,
            "screen": False,
        }
        state[scope_key] = "This screen"
        assert data_panel._menu_trial(("d", "p1", "t1", "2", None)) == {
            "starred": False,
            "screen": True,
        }
        _menu(state, action="trial", what="star")
    assert store == {("p1", "t1", "2"): {"star": True, "tags": [], "note": ""}}


def test_fixation_facts_follow_reading_order_and_leave_estimates_out():
    fixations = pd.DataFrame(
        {
            "order_in_trial": [2, 1, 3],
            "timestamp_ms": [300.0, 100.0, 500.0],
            "x": [10.25, 3.0, 7.0],
            "y": [5.0, float("nan"), 9.0],
            "duration_ms": [120.0, float("nan"), 80.0],
            "_duration_missing": [False, False, True],
            "_estimated_x": [False, True, False],
        }
    )
    durations, x, y = data_panel._fixation_facts(fixations)
    assert durations == [None, 120.0, None]
    assert x == [None, 10.2, 7.0]
    assert y == [None, 5.0, 9.0]


def test_update_asks_through_the_save_dialog_before_overwriting(state):
    state[controls.DESIGN_PRESETS_KEY] = {"Mine": {"global_show_saccades": False}}
    menu = controls._design_menu("Mine")
    _render([menu])
    with patch.object(controls, "save_design_preset") as saved:
        _pick(state, menu.key, "update")
    saved.assert_not_called()
    assert state[controls._DESIGN_SAVE_MODE_KEY] == controls._SAVE_MODE_REPLACE
    assert state[controls._DESIGN_REPLACE_TARGET_KEY] == "Mine"


def test_a_duplicate_name_stays_within_the_name_limit(state):
    long = "x" * 60
    state[controls.DESIGN_PRESETS_KEY] = {long: {}}
    first = controls.duplicate_design_preset(long)
    second = controls.duplicate_design_preset(long)
    assert first is not None and second is not None
    assert first.endswith(" copy") and second.endswith(" copy 2")
    assert len(first) <= 60 and len(second) <= 60


def test_a_copy_item_carries_its_text_to_the_browser(state):
    data = _render(
        [
            context_menu.Menu(
                "single_trial_id",
                "Trial t1",
                [context_menu.copy_item("copy_trial", "Copy trial ID", "t1")],
            )
        ]
    )
    item = data["targets"]["st-key-single_trial_id"]["items"][0]
    assert item == {"action": "copy_trial", "label": "Copy trial ID", "copy": "t1"}


def test_each_instance_runs_only_its_own_picks(state):
    ran: list[str] = []
    drawn = _Drawn()
    with patch.object(context_menu, "_component", return_value=drawn):
        context_menu.render(
            st.container(),
            [
                context_menu.Menu(
                    "a", "A", [context_menu.Item("go", "Go", lambda: ran.append("a"))]
                )
            ],
        )
        context_menu.render(
            st.container(),
            [
                context_menu.Menu(
                    "b", "B", [context_menu.Item("go", "Go", lambda: ran.append("b"))]
                )
            ],
            key="context_menu_other",
        )
    state["context_menu_other"] = {"pick": {"target": "a", "action": "go", "nonce": 1}}
    context_menu._on_pick("context_menu_other")
    state["context_menu_other"] = {"pick": {"target": "b", "action": "go", "nonce": 2}}
    context_menu._on_pick("context_menu_other")
    assert ran == ["b"]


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
    with patch.object(controls, "_ask_replace_design", ran.append):
        _render([controls._design_menu(name) for name in ("A", "B", "C")])
        _render([controls._design_menu(name) for name in ("A", "C")])
        _pick(state, controls.design_row_key("B"), "update")
    assert ran == []


def _saved_designs_app() -> None:
    import streamlit as st

    from scanpath_studio.ui import controls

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


def _menu_items(ids: list[str]) -> dict[str, Any]:
    """The figure's menu on a trial of fixations ``ids``, as a run draws it."""
    menu = data_panel._MenuTargets(
        orders=[f"{n}: a fixation" for n in range(1, len(ids) + 1)],
        boxes=[None],
        words=["the"],
        durations=[None] * len(ids),
        x=[None] * len(ids),
        y=[None] * len(ids),
        saccades={},
        fixation_items=[Item(i, "L") for i in ids],
        word_items=[Item("")],
        word_fix=[-1] * len(ids),
        word_copy=None,
    )
    return data_panel._menu_marks(menu, ("p1", "t1", "s1"))


def test_flagging_from_the_figure_names_the_fixation_by_its_id(state):
    store: dict = {}
    with patch("scanpath_studio.dataio.annotations.live_store", return_value=store):
        assert _menu_items(["5", "9"]) == {
            "fixations": {
                "flagged": [],
                "tagged": [],
                "flagged_drawn": [],
                "tagged_drawn": [],
            },
            # No word here has an id, so its menu offers no annotation.
            "words": None,
        }
        _menu(state, action="flag", kind="fixations", rows=[1])
        assert store == {
            ("p1", "t1", "s1"): {
                "star": False,
                "tags": [],
                "note": "",
                "fixations": [
                    {"fixation_id": "9", "eye": "L", "flagged": True, "tags": []}
                ],
            }
        }
        assert _menu_items(["5", "9"])["fixations"]["flagged"] == [1]
        # A row past the menu's list, not a row, or another kind flags nothing.
        _menu(state, action="flag", kind="fixations", rows=[2])
        _menu(state, action="flag", kind="fixations", rows=[True])
        _menu(state, action="flag", kind="trials", rows=[1])
        _menu(state, action="flag", kind="fixations", rows=[1])
    assert store == {}


def test_a_menu_pick_opens_the_annotation_dialog_for_the_picked_rows(state):
    from scanpath_studio.ui import dialogs

    _menu_items(["5", "9", "11"])
    _menu(state, action="annotate", kind="fixations", rows=[0, 2])
    asked = dialogs.armed()
    assert isinstance(asked, dialogs.AnnotateItems)
    assert asked.items == (Item("5", "L"), Item("11", "L"))
    assert (asked.reading, asked.title) == (("p1", "t1", "s1"), "2 fixations")


def test_replay_from_a_fixation_starts_the_replay(state):
    from scanpath_studio.shared.session_keys import SINGLE_ANIMATE

    with patch.object(controls, "on_animation_change"):
        _menu(state, action="replay")
    assert state[SINGLE_ANIMATE] is True


def test_compare_from_the_figure_turns_compare_on_unless_it_cant(state):
    from scanpath_studio.shared.session_keys import SINGLE_COMPARE_TOGGLE

    with patch.object(controls, "static_plot_view", return_value="illustration"):
        _menu(state, action="trial", what="compare")
    assert not state.get(SINGLE_COMPARE_TOGGLE)
    with patch.object(controls, "static_plot_view", return_value="scanpath"):
        _menu(state, action="trial", what="compare")
    assert state[SINGLE_COMPARE_TOGGLE] is True


def test_a_presets_menu_ends_with_delete(state):
    state[controls.DESIGN_PRESETS_KEY] = {"A": {}, "B": {}}
    actions = [i.action for i in controls._design_items("A") if i is not None]
    assert actions == ["apply", "update", "rename", "duplicate", "delete"]


def _edit(key: str, before: object, after: object) -> Any:
    from scanpath_studio.ui.viz_history import Design, Edit

    blank = Design(None, None, None)
    return Edit({key: before}, {key: after}, (blank, blank), (False, False))


def test_the_undo_menu_lists_newest_first_and_jumps_that_many_steps(state):
    stack = [_edit(f"global_k{i}", i, i + 1) for i in range(12)]
    menu = controls._history_menu("Undo", stack)
    assert menu.key == "viz_undo"
    assert len(menu.items) == controls._HISTORY_MENU_STEPS
    first, third = menu.items[0], menu.items[2]
    assert first is not None and third is not None
    assert "steps" not in first.label
    assert third.label.endswith("· 3 steps")
    with patch.object(controls, "_step_plot_history") as step:
        third.run()
    assert step.call_count == 3
    assert all(call.kwargs == {"redo": False} for call in step.call_args_list)


def test_the_step_menus_jump_to_the_ends_and_the_nearest_marked_trial(state):
    from scanpath_studio.dataio.readings import reading_key
    from scanpath_studio.ui import trial_picker

    options = [reading_key("p", f"t{i}") for i in range(6)]
    state[trial_picker.trial_options_snapshot_key("single")] = options
    key = trial_picker.picker_key("single")
    state[key] = options[3]
    store = {
        ("p", "t0"): {"star": True, "tags": [], "note": ""},
        ("p", "t1"): {"star": True, "tags": [], "note": ""},
        ("p", "t5", "s2"): {
            "star": False,
            "tags": [],
            "note": "",
            "fixations": [{"fixation_id": "7", "flagged": True, "tags": []}],
        },
    }
    with patch("scanpath_studio.dataio.annotations.live_store", return_value=store):
        prev, nxt = trial_picker.step_menus("single")
    labels = {i.action: i for i in prev.items if i is not None}
    assert set(labels) == {"end", "starred"}
    labels["starred"].run()
    assert state[key] == options[1]
    ahead = {i.action: i for i in nxt.items if i is not None}
    assert set(ahead) == {"end", "flagged"}
    ahead["end"].run()
    assert state[key] == options[5]


def test_narrowing_from_the_trial_menu_derives_the_filters_again(state):
    from scanpath_studio.dataio.readings import reading_key
    from scanpath_studio.ui import trial_filters_ui, trial_picker

    snapshot = trial_picker.trial_options_snapshot_key("single")
    state[snapshot] = [reading_key("p1", "t"), reading_key("p2", "t")]
    state["_trial_filters_raw"] = {"filter_text_id": ["a"]}
    items = annotations_ui._narrow_items("p1", "text 2")
    assert [i.action for i in items] == ["only_participant", "only_text"]
    items[0].run()
    assert state["filter_participants"] == ["p1"]
    assert state["_trial_filters_raw"] == {
        "filter_text_id": ["a"],
        "filter_participants": ["p1"],
    }
    assert state["_trial_filters"] == trial_filters_ui._DERIVE_AGAIN
    state.pop("filter_participants")
    state[snapshot] = [reading_key("p1", "t")]
    assert [i.action for i in annotations_ui._narrow_items("p1", None)] == []


def test_a_summary_chip_offers_its_value_as_a_filter_only_for_listed_values(state):
    from scanpath_studio.ui import tabs, trial_filters_ui

    words = pd.DataFrame(
        {"difficulty_level": ["Adv", "Adv"], "is_correct": [True, True], "n": [1, 1]}
    )
    fixations = pd.DataFrame({"x": [1.0]})
    pool = pd.DataFrame(
        {"difficulty_level": ["Adv", "Ele"], "is_correct": [True, False], "n": [1, 2]}
    )
    state["wizard_filter_fields"] = ["difficulty_level", "is_correct", "n"]
    menu = tabs._chip_menu(
        tabs.ChipEntry("difficulty_level", "Difficulty", "Adv"),
        words,
        fixations,
        (pool, fixations),
    )
    assert menu.key == "@chip:difficulty_level"
    only = next(i for i in menu.items if i is not None and i.action == "only")
    only.run()
    assert state["filter_difficulty_level"] == ["Adv"]
    assert state["_trial_filters"] == trial_filters_ui._DERIVE_AGAIN
    assert trial_filters_ui.filter_value_of("n", words, fixations) is None
    state["trial_chip_fields"] = ["difficulty_level", "n"]
    tabs._hide_chip("n")
    assert state["trial_chip_fields"] == ["difficulty_level"]
    # The ✏️ buckets remount on the new list, or a drag's order would win.
    assert state[trial_filters_ui.CHIP_SORT_GENERATION] == 1


@pytest.mark.parametrize("correct", [True, False])
def test_a_true_false_summary_chip_keeps_the_trials_with_its_value(state, correct):
    from scanpath_studio.ui import tabs, trial_filters_ui

    words = pd.DataFrame({"is_correct": [correct, correct]})
    fixations = pd.DataFrame({"x": [1.0]})
    pool = pd.DataFrame({"is_correct": [True, False]})
    state["wizard_filter_fields"] = ["is_correct"]
    entry = tabs.ChipEntry("is_correct", "is_correct", str(correct))
    menu = tabs._chip_menu(entry, words, fixations, (pool, fixations))
    only = next(i for i in menu.items if i is not None and i.action == "only")
    assert only.label == f"Show only trials with is_correct = {correct}"
    only.run()
    # What the filter panel's own widget holds, read back as the raw value.
    choice = trial_filters_ui._BoolChoice(
        "is_correct", *trial_filters_ui._bool_labels("is_correct"), "filter_is_correct"
    )
    assert trial_filters_ui._bool_filter_narrowing(choice, pool) == {correct}


def test_a_summary_chip_offers_no_filter_that_would_keep_every_trial(state):
    from scanpath_studio.ui import tabs

    pool = pd.DataFrame({"is_correct": [True, True], "difficulty_level": ["Adv"] * 2})
    fixations = pd.DataFrame({"x": [1.0]})
    state["wizard_filter_fields"] = ["is_correct", "difficulty_level"]
    for col, value in (("is_correct", "True"), ("difficulty_level", "Adv")):
        menu = tabs._chip_menu(
            tabs.ChipEntry(col, col, value), pool, fixations, (pool, fixations)
        )
        assert "only" not in [i.action for i in menu.items if i is not None]


def test_an_html_part_menu_keeps_its_at_name_as_the_target(state):
    item = context_menu.Item("a", "A", lambda: None)
    data = _render([context_menu.Menu("@chip:x", "X", [item])])
    assert set(data["targets"]) == {"@chip:x"}


def test_a_compared_scanpath_can_swap_with_a_or_open_alone(state):
    from scanpath_studio.dataio.readings import reading_key
    from scanpath_studio.figures.compared_readings import compare_value
    from scanpath_studio.ui import tabs, trial_picker

    a, c = reading_key("p1", "t1"), reading_key("p2", "t9")
    state[trial_picker.trial_options_snapshot_key("single")] = [a, c]
    state[trial_picker.picker_key("single")] = a
    slot = 2
    state[tabs.compare_extra_key(slot, "trial")] = compare_value("p2", "t9")
    menu = tabs.compare_row_menu(slot, same_dataset=True)
    assert [i.action for i in menu.items if i is not None] == [
        "swap",
        "alone",
        "filters",
        "remove",
    ]
    tabs._show_as_a(slot, swap=True)
    assert state[trial_picker.picker_key("single")] == c
    assert state[tabs.compare_extra_key(slot, "trial")] == compare_value("p1", "t1")
    state[tabs.SINGLE_COMPARE_TOGGLE] = True
    tabs._show_as_a(slot, swap=False)
    assert state[trial_picker.picker_key("single")] == a
    assert state[tabs.SINGLE_COMPARE_TOGGLE] is False
    other = tabs.compare_row_menu(1, same_dataset=False)
    assert [i.action for i in other.items if i is not None] == ["remove"]


def test_the_comparison_figure_offers_each_panel_its_scanpaths_items(state):
    from scanpath_studio.figures.compared_readings import compare_value
    from scanpath_studio.ui import tabs

    state[tabs.compare_extra_key(2, "trial")] = compare_value("p2", "t9")
    state[tabs.compare_extra_key(3, "trial")] = compare_value("p3", "t1")
    # D's reading is drawn first of the extras (C's could not be), so its
    # panel is titled C; a drawn reading no picker holds gets no items.
    menu = tabs.compare_figure_menu(
        drawn_b=False, drawn_extras=[("p3", "t1"), ("p9", "t9")]
    )
    assert menu.key == "#truescale-compare"
    assert menu.panel_title == "Scanpath {panel}"
    items = [i for i in menu.items if i is not None]
    assert [(i.action, i.panel) for i in items] == [
        ("C_swap", "C"),
        ("C_alone", "C"),
        ("C_filters", "C"),
        ("C_remove", "C"),
        ("copy_image", None),
    ]
    assert next(i for i in items if i.action == "C_remove").label == "Remove scanpath D"
    data = _render([menu])
    target = data["targets"]["#truescale-compare"]
    assert target["panel_title"] == "Scanpath {panel}"
    specs = [i for i in target["items"] if i != "-"]
    assert specs[0]["panel"] == "C" and specs[-1]["copy_chart"] == "image"


def test_a_trials_tags_offer_a_filter_and_their_removal(state):
    store = {("p1", "t1"): {"star": True, "tags": ["odd", "check"], "note": "n"}}
    with patch("scanpath_studio.dataio.annotations.live_store", return_value=store):
        items = [i for i in annotations_ui._tag_items("p1", "t1") if i is not None]
        assert [i.label for i in items][:2] == [
            "Show only trials tagged “odd”",
            "Remove “odd” from this trial",
        ]
        items[0].run()
        assert state["filter_req_tags"] == ["odd"]
        items[1].run()
    assert store[("p1", "t1")] == {"star": True, "tags": ["check"], "note": "n"}


def test_a_point_item_runs_with_the_point_the_pick_was_made_over(state):
    seen: list[int] = []
    data = _render(
        [
            context_menu.Menu(
                "chart",
                "Chart",
                [
                    context_menu.point_item("inspect", "Inspect", seen.append),
                    context_menu.Item("copy", "Copy", lambda: None, copy_point="x"),
                ],
            )
        ]
    )
    specs = data["targets"]["st-key-chart"]["items"]
    assert specs[0]["point"] is True and specs[1]["copy_point"] == "x"
    state[context_menu.MENU_KEY] = {
        "pick": {"target": "chart", "action": "inspect", "nonce": 1, "point": None}
    }
    context_menu._on_pick()
    state[context_menu.MENU_KEY] = {
        "pick": {
            "target": "chart",
            "action": "inspect",
            "nonce": 2,
            "point": {"index": 3, "curve": 0, "x": 1.5, "y": 3},
        }
    }
    context_menu._on_pick()
    assert seen == [3]


def test_a_dot_of_the_overview_inspects_or_opens_its_readings(state):
    from scanpath_studio.ui import corpus_overview

    menu = corpus_overview._overview_menu("chart", "text", ["a", "b"])
    inspect, readings = (i for i in menu.items if i is not None and i.point)
    state[context_menu._POINT_KEY] = {"index": 1}
    inspect.run()
    assert state["corpus_inspect_text"] == "b"
    readings.run()
    assert state["filter_text_id"] == ["b"]
    assert state["main_nav"] == "Scanpath Visualization"


def test_leaving_a_dot_out_unpicks_it_from_the_pools_narrow_by_filter(state):
    from scanpath_studio.ui import corpus_overview, trial_filters_ui

    assert (
        corpus_overview._overview_menu("chart", "text", ["a", "b"]).items[2].action
        == "copy"
    )
    options = ["a", "b", "c"]
    menu = corpus_overview._overview_menu(
        "chart", "participant", ["a", "b", "c"], lambda what: options
    )
    leave = next(i for i in menu.items if i is not None and i.action == "leave_out")
    state[context_menu._POINT_KEY] = {"index": 1}
    leave.run()
    assert state["filter_participants"] == ["a", "c"]
    assert state["_trial_filters_raw"] == {"filter_participants": ["a", "c"]}
    assert state["_trial_filters"] == trial_filters_ui._DERIVE_AGAIN
    # From an already narrowed filter, and never down to nothing.
    state[context_menu._POINT_KEY] = {"index": 0}
    leave.run()
    assert state["filter_participants"] == ["c"]
    state[context_menu._POINT_KEY] = {"index": 2}
    leave.run()
    assert state["filter_participants"] == ["c"]
    assert trial_filters_ui.leave_out("participant", "zz", options) is False
    # A filter that lists one value (or none) has nothing to leave out.
    one = corpus_overview._overview_menu("c", "text", ["a"], lambda what: ["a"])
    assert "leave_out" not in [i.action for i in one.items if i is not None]


def test_the_overview_menu_keeps_the_pools_values_not_its_frames(state):
    from scanpath_studio.ui import corpus_overview

    asked: list[str] = []

    def options(what: str) -> list[str]:
        asked.append(what)
        return ["a", "b"]

    menu = corpus_overview._overview_menu("chart", "text", ["a", "b"], options)
    assert asked == ["text"]
    leave = next(i for i in menu.items if i is not None and i.action == "leave_out")
    state[context_menu._POINT_KEY] = {"index": 0}
    leave.run()
    assert asked == ["text"] and state["filter_text_id"] == ["b"]


def test_chart_menus_keyed_by_what_they_show_do_not_pile_up(state):
    for n in range(5):
        _render_as(f"context_menu_chart_{n}")
    _render_as("context_menu_chart_1")
    _render_as("context_menu_chips")
    context_menu.forget_instances("context_menu_chart_", keep=2)
    assert list(state[context_menu._OFFERED_KEY]) == [
        "context_menu_chart_4",
        "context_menu_chart_1",
        "context_menu_chips",
    ]


def _render_as(key: str) -> None:
    with patch.object(context_menu, "_component", return_value=_Drawn()):
        context_menu.render(
            st.container(),
            [context_menu.Menu("x", "X", [context_menu.Item("a", "A", lambda: None)])],
            key=key,
        )


def test_the_pools_narrow_by_options_are_the_panels():
    from scanpath_studio.ui.analysis_pool import AnalysisPool

    words = pd.DataFrame({"participant_id": ["p2", "p1"], "text_id": ["x", "y"]})
    fixations = pd.DataFrame({"participant_id": ["p3"]})
    pool = AnalysisPool(words, fixations, None, pd.DataFrame(), pd.DataFrame())
    assert pool.narrow_options("participant") == ["p1", "p2", "p3"]
    assert pool.narrow_options("text") == ["x", "y"]


def test_a_corpus_chart_copies_a_value_only_where_a_point_has_one(state):
    import plotly.graph_objects as go

    from scanpath_studio.ui import corpus_tab

    def actions(fig: go.Figure) -> list[str]:
        menu = corpus_tab._chart_menu(fig, "corpus_chart_x", "chart_x")
        return [i.action for i in context_menu.tidy(menu.items) if i is not None]

    dots = go.Figure(go.Scatter(x=[1, 2], y=[3, 4]))
    assert actions(dots) == ["copy_value", "copy_csv", "copy_image", "prepare"]
    assert (
        corpus_tab._value_axis(go.Figure(go.Bar(x=[1], y=["a"], orientation="h")))
        == "x"
    )
    from scanpath_studio.figures.corpus_figures import make_corpus_overview_figure

    assert corpus_tab._value_axis(_overview_figure(make_corpus_overview_figure)) == "x"
    assert actions(go.Figure(go.Violin(y=[1, 2]))) == [
        "copy_csv",
        "copy_image",
        "prepare",
    ]
    data = _render([corpus_tab._chart_menu(dots, "corpus_chart_x", "chart_x")])
    specs = [i for i in data["targets"]["st-key-corpus_chart_x"]["items"] if i != "-"]
    assert [s.get("copy_chart") for s in specs] == [None, "csv", "image", None]
    next(
        i
        for i in corpus_tab._chart_menu(dots, "c", "chart_x").items
        if i and i.action == "prepare"
    ).run()
    assert state["prepare_figure_chart_x"] is True


def test_a_profiles_trial_table_counts_flagged_fixations_when_there_are_any(state):
    from scanpath_studio.dataio import annotations
    from scanpath_studio.ui import corpus_tab

    trials = pd.DataFrame({"trial_id": ["t1", "t2"], "n": [1, 2]})
    with patch.object(annotations, "flag_counts", return_value={}):
        assert corpus_tab.FLAGGED_COLUMN not in corpus_tab._with_flag_counts(
            trials, "p"
        )
    with patch.object(annotations, "flag_counts", return_value={("p", "t2"): 3}):
        shown = corpus_tab._with_flag_counts(trials, "p")
    assert shown[corpus_tab.FLAGGED_COLUMN].tolist() == [0, 3]
    assert corpus_tab.FLAGGED_COLUMN not in trials


def test_a_dataset_row_offers_remove_only_for_a_dataset_you_added(state):
    from scanpath_studio.ui import app
    from scanpath_studio.ui.dataset_table import DatasetRow

    rows = [DatasetRow(token="mine", name="Mine"), DatasetRow(token="demo", name="D")]
    drawn = _Drawn()
    with patch.object(context_menu, "_component", return_value=drawn):
        app._render_dataset_row_menus(st.container(), rows, {"mine"})
    data = drawn.data["targets"]
    actions = {
        name: [i["action"] for i in spec["items"] if i != "-"]
        for name, spec in data.items()
    }
    mine = actions[context_menu.css_key(f"dsrow_{app._dataset_row_slug('mine')}")]
    demo = actions[context_menu.css_key(f"dsrow_{app._dataset_row_slug('demo')}")]
    assert mine[-1] == "remove"
    assert "remove" not in demo


def test_copy_at_export_size_follows_the_print_width_and_dpi(state):
    assert data_panel._menu_export_size()["px"] is None
    state["export_figure_width"] = 25.4
    state["export_figure_width_unit"] = "mm"
    state["export_figure_dpi"] = 300
    size = data_panel._menu_export_size()
    assert size["px"] == 300
    assert size["label"] == "25.4 mm, 300 dpi"


def _overview_figure(make: Any) -> Any:
    table = pd.DataFrame(
        {"text": ["a", "b"], "value": [3.0, 1.0], "lo": [2.0, 0.5], "hi": [4.0, 2.0]}
    )
    return make(
        table,
        group_col="text",
        measure_label="TFD",
        canvas_width=800,
        base_font_size=12,
        font_family="sans-serif",
    )
