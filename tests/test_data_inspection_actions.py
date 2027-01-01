"""Data Management's links and counts follow the current selection."""

from __future__ import annotations

import pytest
from streamlit.testing.v1 import AppTest

from scanpath_studio.shared.constants import (
    BOTH_EYES,
    DATA_INSPECTION_KEY,
    DEMO_CHOICE,
)
from scanpath_studio.shared.session_keys import SINGLE_EYE
from scanpath_studio.ui.trial_filters_ui import DATASET_EYES_KEY
from scanpath_studio.ui.url_state import PENDING_TRIAL_KEY
from tests.conftest import APP_SCRIPT, pin_data_view, pin_view


def _run_data(at):
    pin_data_view(at)
    at.run()
    assert not at.exception, at.exception


@pytest.mark.parametrize("table", ["participant", "trial", "text"])
def test_overview_jumps_to_the_selected_study_table(table):
    at = AppTest.from_file(APP_SCRIPT, default_timeout=90)
    at.session_state["data_source_choice"] = DEMO_CHOICE
    _run_data(at)
    at.button(key=f"data_inspect_{table}").click()
    _run_data(at)
    assert at.session_state[DATA_INSPECTION_KEY] == "Tables"
    assert any(f"data_table_{table}" in str(item.proto) for item in at.get("iframe"))
    assert "_data_table_target" not in at.session_state
    links = [m.value for m in at.markdown]
    assert any(f"(#data-table-{table})" in text for text in links)
    assert links.count("[Table index ↑](#data-table-index)") == 5


def test_filtered_tables_and_overview_count_combined_screens_consistently():
    at = AppTest.from_file(APP_SCRIPT, default_timeout=90)
    pin_view(at, "Scanpath")
    at.run()
    at.session_state["filter_participants"] = ["l37_273"]
    at.run()
    _run_data(at)
    assert at.button(key="data_scope_stats_clear")
    at.button(key="data_inspect_trial").click()
    _run_data(at)
    captions = [c.value for c in at.caption]
    for count in ("1,667 of 6,040", "2,437 of 7,468", "344,280 of 1,286,082"):
        assert any(c.startswith(f"{count} rows · ") for c in captions)
    assert any(c.startswith("1 row · One row per participant") for c in captions)

    at.button(key="data_scope_tables_clear").click()
    _run_data(at)
    assert at.session_state[DATA_INSPECTION_KEY] == "Tables"
    assert not any(b.label == "Clear Scanpath filters" for b in at.button)
    captions = [c.value for c in at.caption]
    for total, overview, repeat in (
        ("6,040", "4,828", "1,212"),
        ("7,468", "6,024", "1,444"),
        ("1,286,082", "1,033,062", "253,020"),
    ):
        caption = next(c for c in captions if c.startswith(f"{total} rows · "))
        assert f"Overview counts {overview} rows." in caption
        assert f"combined question-and-answer screens repeat {repeat} rows" in caption


def test_reset_clears_the_main_pool_and_eye_only():
    def scope():
        from scanpath_studio.ui.analysis_pool import render_data_scope

        render_data_scope("One filter", key="data_scope_stats")

    at = AppTest.from_function(scope)
    at.session_state[SINGLE_EYE] = "L"
    at.session_state["filter_participants"] = ["P"]
    at.session_state["cmpfilter_participants"] = ["B"]
    at.run()
    at.button(key="data_scope_stats_clear").click().run()
    assert not at.exception
    assert at.session_state[SINGLE_EYE] == BOTH_EYES
    assert "filter_participants" not in at.session_state
    assert at.session_state["cmpfilter_participants"] == ["B"]


def test_no_matches_and_absent_recordings_are_distinct_and_keep_metadata():
    def tables():
        import pandas as pd
        import streamlit as st

        from scanpath_studio.dataio.metadata import Grain
        from scanpath_studio.ui.data_page import render_data_tables

        grain = Grain.PARTICIPANT
        st.session_state[grain.session_key] = grain.build(
            pd.DataFrame({"p": ["A", "B"], "group": [1, 2]}),
            "p",
            source_name="readers.csv",
        )
        empty = pd.DataFrame()
        whole = (
            pd.DataFrame({"participant_id": ["A"]}) if st.checkbox("Filter") else empty
        )
        render_data_tables(
            empty,
            empty,
            empty,
            scope="No matches" if not whole.empty else None,
            whole_dataset=(empty, whole, empty),
            show_filter_reset=False,
        )

    at = AppTest.from_function(tables).run()
    assert not at.exception
    for table in ("fixations", "word areas", "raw gaze samples"):
        assert any(f"This dataset has no {table}." in c.value for c in at.caption)
    at.checkbox[0].check().run()
    assert not at.exception
    assert any(c.value == "No rows match the Scanpath filters." for c in at.caption)
    assert any(
        c.value.startswith("2 rows · From **readers.csv**")
        and "includes all rows" in c.value
        for c in at.caption
    )
    assert not any(b.label == "Clear Scanpath filters" for b in at.button)


def _review():
    import pandas as pd
    import streamlit as st

    from scanpath_studio.ui.data_page import render_data_health

    frame = pd.DataFrame(
        {
            "participant_id": ["P", "P", "Q"],
            "trial_id": [3, 3, 3],
            "duration_ms": [-1.0, -2.0, -3.0],
        }
    )
    if st.query_params.get("screens"):
        frame["screen_id"] = ["a", "b", "c"]
    render_data_health(None, frame, None, open_trials=frozenset({("P", "3")}))


def test_review_links_to_the_selected_screen_only_within_the_pool():
    at = AppTest.from_function(_review)
    at.query_params["screens"] = "1"
    at.session_state["data_health_readings"] = True
    at.session_state[DATASET_EYES_KEY] = ("L", "R")
    at.session_state[SINGLE_EYE] = "R"
    at.session_state["_preprocessing_settings"] = {"enabled": True}
    at.run()
    assert not at.exception
    assert any(
        "Checks use the right eye. Checks use preprocessed fixations." in c.value
        for c in at.caption
    )
    assert any(
        "Screen 1 of 3 across 2 trials · 1 flagged row on this screen." in c.value
        for c in at.caption
    )
    assert at.selectbox[1].label == "Participant / Trial / Screen"
    for _ in range(2):
        next(b for b in at.button if b.label == "Next affected reading").click().run()
    assert at.button(key="health_open_reading").disabled
    assert PENDING_TRIAL_KEY not in at.session_state
    next(b for b in at.button if b.label == "Previous affected reading").click().run()
    at.button(key="health_open_reading").click().run()
    assert at.session_state[PENDING_TRIAL_KEY] == {
        "participant_id": "P",
        "trial_id": "3",
        "screen_id": "b",
    }


def test_review_uses_readings_when_there_is_no_screen_id():
    at = AppTest.from_function(_review)
    at.session_state["data_health_readings"] = True
    at.run()
    assert not at.exception
    assert at.selectbox[1].label == "Participant / Trial"
    assert any(
        "Reading 1 of 2 · 2 flagged rows in this reading." in c.value
        for c in at.caption
    )
    assert not any("Checks use" in c.value for c in at.caption)
    at.button(key="health_open_reading").click().run()
    assert at.session_state[PENDING_TRIAL_KEY]["screen_id"] is None


@pytest.mark.parametrize("supplied", [False, True])
def test_participant_table_distinguishes_a_placeholder_from_a_supplied_id(supplied):
    def participants():
        import pandas as pd
        import streamlit as st

        from scanpath_studio import api
        from scanpath_studio.ui.data_page import render_data_tables

        source = pd.DataFrame({"trial_id": ["t"], "x": [3], "y": [4]})
        if st.checkbox("Include ID"):
            source["participant_id"] = "(all)"
        loaded = api.load_scanpath_data(fixations=source, names="canonical")
        tables = loaded.words, loaded.fixations, pd.DataFrame()
        render_data_tables(*tables, scope=None, whole_dataset=tables)

    at = AppTest.from_function(participants).run()
    assert not at.exception
    if supplied:
        at.checkbox[0].check().run()
    assert not at.exception
    captions = [c.value for c in at.caption]
    assert any("participant count is unknown" in c for c in captions) is not supplied
    assert any("One row per participant," in c for c in captions) is supplied
