"""Links in the Scanpath view that open a panel of the Data Management page."""

from __future__ import annotations

import pytest

from scanpath_studio.shared.constants import (
    DATA_INSPECTION_KEY,
    DATA_LIBRARY,
    DEMO_CHOICE,
    SUBTAB_ANNOTATIONS,
    SUBTAB_SHARE,
    VIEW_DATA,
    VIEW_SCANPATH,
)
from tests.conftest import APP_SCRIPT, editor_key, pin_data_view, pin_view

streamlit_testing = pytest.importorskip("streamlit.testing.v1")


def _scanpath_app():
    at = streamlit_testing.AppTest.from_file(APP_SCRIPT)
    at.run(timeout=90)
    pin_view(at, "Scanpath")
    return at


def _assert_on_data_panel(at, panel: str) -> None:
    assert not at.exception, at.exception
    assert at.session_state["main_nav"] == VIEW_DATA
    assert at.session_state[DATA_INSPECTION_KEY] == panel
    assert at.segmented_control(key=editor_key(at, DATA_INSPECTION_KEY)).value == panel


@pytest.mark.timeout(240)
def test_tables_button_beside_the_dataset_picker_opens_the_tables():
    at = _scanpath_app()
    at.run(timeout=90)
    assert not at.exception, at.exception
    at.button(key="open_data_tables_btn").click().run(timeout=90)
    _assert_on_data_panel(at, "Tables")
    assert "Fixations" in [h.value for h in at.subheader]


@pytest.mark.timeout(240)
def test_annotations_subtab_pointer_opens_the_annotations_panel():
    at = _scanpath_app()
    at.session_state["single_subtab"] = SUBTAB_ANNOTATIONS
    at.run(timeout=90)
    assert not at.exception, at.exception
    at.button(key="annotation_open_data_annotations").click().run(timeout=90)
    _assert_on_data_panel(at, "Annotations")


def _library(at):
    pin_data_view(at, section=DATA_LIBRARY)
    at.run(timeout=90)
    assert not at.exception, at.exception


@pytest.mark.timeout(180)
def test_show_all_datasets_resets_the_search_and_kind_but_keeps_the_sort():
    from scanpath_studio.ui import app

    at = _scanpath_app()
    at.session_state[app.DATASET_SEARCH_KEY] = "unknown study"
    at.session_state[app.DATASET_KIND_FILTER_KEY] = ["Public"]
    at.session_state[app._DATASET_TABLE_SORT_KEY] = ("Participants", True)
    _library(at)
    assert any("No dataset matches" in c.value for c in at.caption)
    assert "dataset_sort_participants" not in {b.key for b in at.button}
    at.button(key="dataset_table_reset").click()
    _library(at)
    assert not at.session_state[app.DATASET_SEARCH_KEY]
    assert not at.session_state[app.DATASET_KIND_FILTER_KEY]
    assert at.session_state[app._DATASET_TABLE_SORT_KEY] == ("Participants", True)
    assert "dataset_sort_participants" in {b.key for b in at.button}
    assert at.session_state["data_source_choice"] == DEMO_CHOICE


@pytest.mark.timeout(180)
def test_library_opens_share_at_the_settings_file():
    from scanpath_studio.ui.url_state import SHARE_FILE, SHARE_SECTION_KEY

    at = _scanpath_app()
    _library(at)
    assert any(
        "Keep a copy" in m.value and "Sample data" in m.value for m in at.markdown
    )
    at.button(key="saved_open_settings").click().run(timeout=90)
    assert not at.exception, at.exception
    assert at.session_state["main_nav"] == VIEW_SCANPATH
    assert at.session_state["single_subtab"] == SUBTAB_SHARE
    assert at.session_state[SHARE_SECTION_KEY] == SHARE_FILE


@pytest.mark.timeout(180)
def test_library_keeps_annotations_available_when_filters_hide_all_trials():
    at = _scanpath_app()
    at.session_state["filter_favorites"] = True
    at.run(timeout=90)
    _library(at)
    assert at.button(key="saved_open_settings").disabled
    at.button(key="saved_open_annotations").click().run(timeout=90)
    _assert_on_data_panel(at, "Annotations")
    assert (
        "choose a reading to annotate" in at.button(key="clear_all_trial_filters").help
    )
