"""A view may only change the dataset, reading or control that owns the edit."""

from __future__ import annotations

from types import SimpleNamespace

import pandas as pd
import pytest
import streamlit as st

import scanpath_studio.dataio.annotations as ann
from scanpath_studio.dataio import metadata, persistence
from scanpath_studio.dataio.data import share_dataset_fingerprint
from scanpath_studio.dataio.dataset_identity import DATASET_IDS_KEY, match_upload
from scanpath_studio.figures import presets
from scanpath_studio.figures.figure_mode import Mode
from scanpath_studio.figures.plot_config import build_plot_config
from scanpath_studio.figures.saved_view import _saved_options
from scanpath_studio.figures.view_request import ViewRequest
from scanpath_studio.shared.constants import (
    DATASET_ALIASES_KEY,
    DEMO_CHOICE,
    PUBLIC_DATASETS_CHOICE,
    VIEW_CORPUS,
    VIEW_SCANPATH,
)
from scanpath_studio.shared.session_keys import FIX_RANGE_PARAM, SINGLE_FIX_RANGE
from scanpath_studio.ui import (
    app,
    controls,
    data_source,
    dataset_editor,
    dataset_registry,
    dataset_setup,
    menu,
    url_state,
    widget_model,
    wizard,
)
from scanpath_studio.ui.viz_history import Design, PlotHistory


@pytest.fixture
def state(monkeypatch):
    session = {}
    monkeypatch.setattr(st, "session_state", session)
    monkeypatch.setattr(st, "query_params", {})
    return session


def test_missing_corpus_never_receives_edits_to_sample_rows(state):
    state["data_source_choice"] = "Absent"
    grain = metadata.Grain.PARTICIPANT
    metadata.activate_dataset(state, "Absent")
    state[grain.session_key] = grain.build(
        pd.DataFrame({"reader": ["p"], "group": ["lab"]}), "reader"
    )
    ann.activate_dataset(state, "Absent")
    dataset_registry.note_dataset_unavailable(
        label="Absent", reason="files missing", action="Choose the files"
    )
    app._file_annotations_under_shown_dataset("Absent")
    source = app._LoadedSource.resolve("Absent", PUBLIC_DATASETS_CHOICE)
    assert source.unavailable is not None
    assert source.unavailable["reason"] == "files missing"
    assert (source.requested, source.displayed, source.data_choice) == (
        "Absent",
        DEMO_CHOICE,
        DEMO_CHOICE,
    )
    assert metadata.active(grain) is None
    assert controls._plot_history_owner(state) == DEMO_CHOICE
    assert data_source.current_dataset_name() == dataset_registry.dataset_display_name(
        DEMO_CHOICE
    )
    assert state["data_source_choice"] == "Absent"
    state[ann.ANNOTATIONS_STATE_KEY][("p", "t")] = {
        "star": True,
        "note": "Sample only",
        "tags": [],
    }
    state[dataset_registry.PLACEHOLDER_SHOWN_KEY] = False
    app._file_annotations_under_shown_dataset("Absent")
    assert controls._plot_history_owner(state) == "Absent"
    active = metadata.active(grain)
    assert active is not None and active.frame["group"].tolist() == ["lab"]
    assert not state[ann.ANNOTATIONS_STATE_KEY]
    assert ann.store_for(state, DEMO_CHOICE)[("p", "t")]["note"] == "Sample only"


def test_selection_and_filters_follow_the_concrete_public_corpus(state):
    state["data_source_choice"] = PUBLIC_DATASETS_CHOICE
    state["public_dataset_choice"] = "A"
    app._activate_reading_scope(PUBLIC_DATASETS_CHOICE)
    state["_trial_filters_raw"] = {"reader": "p"}
    state["_share_selection"] = {"participant_id": "p"}
    state["public_dataset_choice"] = "B"
    app._activate_reading_scope(PUBLIC_DATASETS_CHOICE)
    assert "_share_selection" not in state
    assert not state["_trial_filters_raw"]
    assert data_source.current_dataset_token() == "B"
    state["public_dataset_choice"] = "A"
    app._activate_reading_scope(PUBLIC_DATASETS_CHOICE)
    assert state["_trial_filters_raw"] == {"reader": "p"}


def test_ambiguous_private_name_must_be_resolved_before_opening_a_view(state):
    first = {"words": pd.DataFrame({"x": [1]})}
    second = {"words": pd.DataFrame({"x": [2]})}
    state.update(
        {
            "_datasets": {"a": first, "b": second},
            DATASET_ALIASES_KEY: {"a": "Lab", "b": "Lab"},
            DATASET_IDS_KEY: {"a": "local-id"},
        }
    )
    st.query_params.update({"dataset": "Lab", "dataset_id": "another-computer"})
    assert url_state.resolve_link_dataset((), DEMO_CHOICE) is None
    message = url_state.link_dataset_notice(DEMO_CHOICE)
    assert message and "More than one" in message
    assert not st.query_params
    token, notice = url_state._linked_upload_comparison("Lab", None, None, DEMO_CHOICE)
    assert token is None and notice and "More than one" in notice
    digest = share_dataset_fingerprint(second)
    assert match_upload(state, "Lab", "another-computer", digest).token == "b"
    assert match_upload(state, "Lab", "local-id", digest).problem == "different"


def test_reused_legacy_label_cannot_redirect_a_saved_reference(state):
    state["_datasets"] = {"Lab": {}, "New": {}}
    state[DATASET_ALIASES_KEY] = {"Lab": "Archive", "New": "Lab"}
    assert match_upload(state, "Lab").problem == "ambiguous"
    assert match_upload(state, "Lab", "foreign-id").token == "New"


def test_unknown_frame_revision_follows_contents_not_memory_address(state):
    table = pd.DataFrame({"x": [1]})
    entry = {"fixations": table}
    state["_datasets"] = {"Lab": entry}
    original = persistence._dataset_identity(state)
    entry["fixations"] = table.copy()
    assert persistence._dataset_identity(state) == original
    entry["fixations"].loc[0, "x"] = 2
    assert persistence._dataset_identity(state) != original


def test_reopening_an_import_step_does_not_replace_the_original_setup(state):
    state["global_canvas_width"] = 1400
    state["global_font_family"] = None
    dataset_setup.remember_setup_before_wizard()
    state.update(
        global_canvas_width=900, global_canvas_height=800, global_font_family="Courier"
    )
    dataset_setup.remember_setup_before_wizard()
    dataset_setup.restore_setup_before_wizard()
    assert state["global_canvas_width"] == 1400
    assert "global_canvas_height" not in state
    assert state["global_font_family"] is None


def test_setup_correction_can_cover_an_extra_measurement_and_still_reset(state):
    state.update(global_canvas_width=1200, global_monitor_width_mm=550)
    dataset_setup.apply_dataset_values("Lab", {"global_canvas_width": 1000})
    dataset_setup.apply_dataset_values(
        "Lab", {"global_canvas_width": 850, "global_monitor_width_mm": 480}
    )
    dataset_setup.restore_setup_override_stash()
    assert state["global_canvas_width"] == 1200
    assert state["global_monitor_width_mm"] == 550
    state["_wizard_setup_snapshot"] = {"canvas_width": 600}
    assert dataset_setup.active_setup_snapshot("Unrelated") is None


def test_hidden_stimulus_keeps_its_choices_but_renders_neither_layer(state):
    state.update(
        global_show_stimulus=False,
        global_show_word_labels=True,
        global_show_stimulus_image=True,
    )
    config = build_plot_config(
        ViewRequest(font_family="Arial", settings={"show_word_labels": False}),
        state=state,
        viz_settings={"show_stimulus_image": False},
        gaze_points=0,
        data_source=DEMO_CHOICE,
        app_version="test",
        exported_at="today",
    )
    settings = config["settings"]
    assert settings["show_stimulus"] is False
    assert settings["show_word_labels"] and settings["show_stimulus_image"]
    assert settings["font_family"] == "Arial"
    rendered = _saved_options(settings, Mode.STATIC, None)
    assert not rendered["show_word_labels"] and not rendered["show_stimulus_image"]


def test_design_keeps_the_chosen_layer_only_and_ignores_temporary_editors(state):
    state.update(
        global_show_fixations=False,
        global_show_saccades=False,
        global_fixation_opacity=0.7,
        global_fixation_opacity__num=0.2,
        global_unregistered_control=True,
        single_animate=True,
    )
    controls.on_animation_change()
    assert state["global_show_fixations"]
    design = controls._capture_quick_view_state()
    assert not design["global_show_fixations"]
    assert "global_fixation_opacity__num" not in design
    assert "global_unregistered_control" not in design
    controls.leave_animation()
    assert not state["global_show_fixations"]
    assert not presets.is_design_key("global_stimulus_image_upload")


def test_comparison_toggle_cannot_keep_a_window_for_another_trial():
    history = PlotHistory("Lab")
    window = {SINGLE_FIX_RANGE: (2, 5), f"?{FIX_RANGE_PARAM}": "2,5"}
    initial = {"single_compare_toggle": False}
    history.observe(initial, Design(), ("one", None, None, None))
    history.observe(
        {**initial, **window},
        Design(custom={SINGLE_FIX_RANGE: (2, 5)}),
        ("one", None, None, None),
    )
    history.observe(
        {"single_compare_toggle": True}, Design(), ("two", "other", None, None)
    )
    undo = history.step(redo=False)
    assert undo is not None
    keys, restored, design = undo
    assert keys == {"single_compare_toggle"} and restored == initial
    assert not design.custom
    assert not history.past
    redo = history.step(redo=True)
    assert redo is not None and redo[1] == {"single_compare_toggle": True}


def test_delayed_background_pick_cannot_overwrite_the_new_choice(state):
    old = widget_model.shadow_widget_key("rail_bg_swatch", "#ffffff")
    new = widget_model.shadow_widget_key("rail_bg_swatch", "#112233")
    state[old] = "#ff0000"
    controls._apply_background_swatch(old)
    assert "global_bg_custom" not in state
    controls._apply_background_swatch(new)
    assert state["global_bg_custom"] == "#112233"


def test_an_edit_sent_by_the_previous_mode_cannot_change_the_current_design(state):
    callbacks = []
    state.update(mode="essentials", global_show_fixations=True)

    def toggle(_label, *, key, on_change, args, value):
        state[key] = value
        callbacks.append((key, on_change, args))
        return value

    for mode in ("essentials", "full"):
        state["mode"] = mode
        with widget_model.widget_render():
            widget_model.ModelMenu(owner=lambda: (state["mode"],)).draw(
                toggle, "Fixations", key="global_show_fixations"
            )
    old, callback, args = callbacks[0]
    state[old] = False
    callback(*args)
    assert state["global_show_fixations"]
    current, callback, args = callbacks[-1]
    state[current] = False
    callback(*args)
    assert not state["global_show_fixations"]


def test_add_and_edit_save_the_same_choices_without_touching_each_other(state):
    state.update(
        col_map_fix_participant=["p"],
        col_map_fix_trial=["session", "trial"],
        col_map_fix_x="x",
        col_map_fix_x_cell_confirm=True,
        col_map_fix_header="draft",
        remap_Lab_fixations_x="other",
    )
    saved = wizard._collect_column_mapping()
    edited, notes = dataset_editor._setup_file_mapping(
        {"fixations": {"participant": "p", "trial": ["session", "trial"], "x": "x"}},
        {},
        from_files={"fixations"},
    )
    assert not notes and edited == saved
    state["col_map_fix_x"] = "changed"
    assert edited["col_map_fix_x"] == "x"
    url_state.seed_column_mapping(edited, overwrite=True, for_add=True)
    assert state["col_map_fix_participant"] == ["p"]
    assert state["remap_Lab_fixations_x"] == "other"
    assert (
        "col_map_fix_x_cell_confirm" not in edited
        and "col_map_fix_header" not in edited
    )


def test_only_help_returns_to_the_views_address(state, monkeypatch):
    class Query(dict[str, list[str]]):
        def get_all(self, key):
            return self[key]

    monkeypatch.setattr(st, "query_params", Query(field=["x", "y"], trial_id=["07"]))
    menu.remember_view_address(VIEW_CORPUS)
    state[menu._MIRROR_KEY] = VIEW_CORPUS
    state["main_nav"] = VIEW_CORPUS
    st.query_params.clear()
    switched = []
    monkeypatch.setattr(st, "Page", lambda *a, **kw: SimpleNamespace(**kw))
    monkeypatch.setattr(
        st, "navigation", lambda pages, **kw: pages[menu.HELP_SECTION][0]
    )

    class Rerun(Exception):
        pass

    def switch(page, *, query_params):
        switched.append((page.title, query_params))
        raise Rerun

    monkeypatch.setattr(st, "switch_page", switch)
    with pytest.raises(Rerun):
        menu.render_nav()
    assert switched == [
        (menu.view_label(VIEW_CORPUS), {"field": ["x", "y"], "trial_id": ["07"]})
    ]
    assert state["main_nav"] == VIEW_CORPUS
    with pytest.raises(Rerun):
        menu.switch_to_view(VIEW_SCANPATH)
    assert switched[-1][1] == {}
