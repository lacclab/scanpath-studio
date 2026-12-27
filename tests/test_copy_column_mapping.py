"""Reuse an upload's mapping without taking its recording setup."""

from __future__ import annotations

from copy import deepcopy

from streamlit.testing.v1 import AppTest

from scanpath_studio.dataio.column_names import CONVERTED, ColumnNames, SourceName
from scanpath_studio.dataio.data_fields import TableKind
from scanpath_studio.ui import app, dataset_editor, wizard
from tests.conftest import (
    APP_SCRIPT,
    answer_setup_step,
    editor_key,
    open_dataset_editor,
    pin_data_view,
)


def _upload(at: AppTest, name: str, width: int, csv: bytes) -> None:
    at.session_state["wizard_dataset_name"] = name
    answer_setup_step(at, screen=wizard._SCREEN_KNOW, geometry=wizard._GEOM_KNOW)
    at.session_state["wizard_setup_screen_w"] = width
    at.session_state["wizard_setup_screen_h"] = width * 9 // 16
    at.session_state["wizard_setup_monitor_mm"] = width / 4
    at.run()
    at.file_uploader(key="col_map_fix_upload").upload(f"{name}.csv", csv).run()
    assert not at.exception, at.exception


def _pilot() -> AppTest:
    at = AppTest.from_file(APP_SCRIPT, default_timeout=90)
    at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
    at.session_state["_show_upload_wizard"] = True
    at.session_state["setup_complete"] = False
    pin_data_view(at)
    _upload(
        at,
        "Pilot",
        1920,
        b"participant_id,block,item,x,y,corrected,elapsed,group_name\n"
        b"p1,A,001,100,200,105,0.25,control\n",
    )
    at.multiselect(key=editor_key(at, "col_map_fix_trial")).set_value(["block", "item"])
    at.selectbox(key=editor_key(at, "col_map_fix_x")).select("corrected")
    at.selectbox(key=editor_key(at, "col_map_fix_duration")).select("elapsed").run()
    at.selectbox(key=editor_key(at, "col_map_fix_duration_unit")).select("s").run()
    at.button(key="wizard_finalize").click().run()
    assert not at.exception, at.exception
    assert len(at.session_state["_datasets"]) == 1
    at.button(key="add_data_btn").click().run()
    return at


def test_add_from_another_datasets_mapping():
    at = _pilot()
    state = at.session_state
    pilot = next(iter(state["_datasets"]))
    source = deepcopy(state["_datasets"][pilot]["source_recipe"])
    _upload(
        at,
        "Main study",
        2560,
        b"participant_id,block,item,x,y,corrected,elapsed,checked\n"
        b"p2,B,002,110,220,115,0.32,117\n",
    )
    at.segmented_control(key="wizard_start_from").set_value("A dataset you added").run()
    at.button(key="wizard_copy_mapping").click().run()
    assert not at.exception, at.exception
    assert state["col_map_fix_trial"] == ["block", "item"]
    assert state["col_map_fix_x"] == "corrected"
    assert state["col_map_fix_duration_unit"] == "s"
    assert "_wizard_restored_setup" not in state
    assert state["wizard_setup_screen_w"] == 2560
    assert len(state["_datasets"]) == 1
    at.selectbox(key=editor_key(at, "col_map_fix_x")).select("checked").run()
    at.button(key="wizard_finalize").click().run()
    assert not at.exception, at.exception
    target = state["_datasets"][state["data_source_choice"]]
    assert target["fixations"]["trial_id"].tolist() == ["B_002"]
    assert target["fixations"]["x"].tolist() == [117]
    assert target["fixations"]["duration_ms"].tolist() == [320]
    assert target["setup"]["canvas_width"] == 2560
    assert target["setup"]["monitor_width_mm"] == 640
    assert state["_datasets"][pilot]["setup"]["canvas_width"] == 1920
    assert state["_datasets"][pilot]["source_recipe"] == source


def test_edit_matches_fields_without_shortening_ids_or_changing_setup():
    at = _pilot()
    state = at.session_state
    pilot = next(iter(state["_datasets"]))
    _upload(
        at,
        "Follow-up",
        1600,
        b"participant_id,trial_id,block,x,y,corrected,duration\n"
        b"p3,t1,C,130,230,135,240\n",
    )
    at.button(key="wizard_finalize").click().run()
    name = state["data_source_choice"]
    target = state["_datasets"][name]
    before = dict(target["setup"])
    open_dataset_editor(at)
    assert at.selectbox(key="remap_copy_from").options == ["Pilot"]
    y_field = f"remap_{name}_fixations_y"
    prior_y = editor_key(at, y_field)
    at.button(key="remap_copy_mapping").click().run()
    assert not at.exception, at.exception
    # Even an unchanged choice belongs to the new draft. A delayed
    # selection from the previous control must not change it.
    assert editor_key(at, y_field) != prior_y
    state[prior_y] = "x"
    at.run()
    pending = state["_remap_pending_schemas"]["fixations"]
    assert pending["trial"] == "trial_id"
    assert pending["x"] == "corrected"
    assert pending["y"] == "y"
    assert pending["duration"] == "duration"
    assert not pending.get("duration_unit")
    assert any("item" in w.value and "elapsed" in w.value for w in at.warning)
    assert state["_datasets"][name]["fixations"]["x"].tolist() == [130]
    at.button(key=f"remap_apply_{name}").click().run()
    assert not at.exception, at.exception
    saved = state["_datasets"][name]
    assert saved["fixations"]["x"].tolist() == [135]
    assert saved["fixations"]["duration_ms"].tolist() == [240]
    assert saved["setup"] == before
    assert state["_datasets"][pilot]["fixations"]["x"].tolist() == [105]


def test_copy_before_upload_keeps_custom_box_format_and_reports_missing_columns():
    at = AppTest.from_file(APP_SCRIPT, default_timeout=90)
    state = at.session_state
    state["data_source_choice"] = app.UPLOAD_CHOICE
    state["_show_upload_wizard"] = True
    state["setup_complete"] = False
    state["_datasets"] = {
        "Lab": {
            "source_recipe": {
                "schemas": {
                    "words": {
                        "trial": "trial",
                        "word_id": "word_id",
                        "text": None,
                        "line": "row_number",
                        "x": "cx",
                        "y": "cy",
                        "width": "span",
                        "height": "depth",
                    }
                },
                "steps": ["aggregate_char_boxes"],
            },
            "wizard_choices": {
                "keep_and_filter": {
                    "wizard_keep_by_table": {"col_map_words": ["extra"]}
                },
                "filename_derive": {"widgets": {"wizard_filename_split": True}},
            },
        }
    }
    state["wizard_start_from"] = "A dataset you added"
    pin_data_view(at)
    at.run()
    at.button(key="wizard_copy_mapping").click().run()
    assert not state.get("wizard_keep_col_map_words")
    assert not state.get("wizard_filename_split")
    assert not state.get("wizard_aggregate_char_boxes")
    at.file_uploader(key="col_map_words_upload").upload(
        "boxes.csv",
        b"trial,word_id,text,cx,cy,span,depth,IA_LEFT,IA_TOP,IA_RIGHT,IA_BOTTOM\n"
        b"a,1,first,40,50,24,30,100,200,130,230\n",
    ).run()
    assert not at.exception, at.exception
    assert state["col_map_words_box_format"] == "Origin + size"
    assert state["col_map_words_x"] == "cx"
    assert state["col_map_words_text"] is None
    assert any("differ from the saved column mapping" in w.value for w in at.warning)
    assert any(
        "row_number" in df.value["mapped_header"].tolist()
        for df in at.dataframe
        if "mapped_header" in df.value
    )


def test_undo_only_resets_the_mapping_and_copy_clears_a_stale_unit():
    at = _pilot()
    state = at.session_state
    _upload(at, "Study", 1600, b"trial_id,x,y,duration,elapsed\nt,1,2,0.3,240\n")
    state["_datasets"]["Other"] = {
        "source_recipe": {"schemas": {"fixations": {"duration": "elapsed"}}}
    }
    at.selectbox(key=editor_key(at, "col_map_fix_duration_unit")).select("s").run()
    at.segmented_control(key="wizard_start_from").set_value("A dataset you added").run()
    at.selectbox(key="wizard_copy_from").select("Other").run()
    at.button(key="wizard_copy_mapping").click().run()
    assert state["col_map_fix_duration"] == "elapsed"
    assert state["col_map_fix_duration_unit"] is None
    at.number_input(key=editor_key(at, "wizard_setup_screen_w")).set_value(1680).run()
    at.button(key="wizard_restore_undo").click().run()
    assert not at.exception, at.exception
    assert state["col_map_fix_duration"] == "duration"
    assert state["col_map_fix_duration_unit"] == "s"
    assert state["wizard_setup_screen_w"] == 1680


def test_edit_uses_original_headers_and_never_converts_stored_ms_twice():
    names = ColumnNames(
        {
            "trial_id": SourceName(("stim",)),
            "text_id": SourceName(("stim",)),
            "duration_ms": SourceName(
                ("elapsed",), CONVERTED, "elapsed (seconds), in ms"
            ),
        }
    )
    picks, skipped = dataset_editor._copy_table_mapping(
        TableKind.FIXATIONS,
        {
            "trial": "stim",
            "text_id": "stim",
            "duration": "elapsed",
            "duration_unit": "s",
            "word_id": None,
        },
        dataset_editor._MappingTarget("remap_A_fixations", list(names.entries), names),
    )
    assert skipped == []
    assert picks == {
        "trial": ["trial_id"],
        "text_id": "text_id",
        "duration": "duration_ms",
        "duration_unit": None,
        "word_id": None,
    }
