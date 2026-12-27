"""A column mapping does not carry over between two datasets.

`mapping_ui.forget_mapping_for_other_table` decides whether a stored `col_map_*`
pick still applies by the table's **column universe** and its dataset. Two
datasets that share an AOI file — or an upload in the same EyeLink/OneStop
format as the bundled demo — have identical headers by construction, so under
a columns-only signature the second would silently inherit the first one's
picks, with nothing cleared or said because every pick still names a real
column. Within one dataset, a table that grows a column keeps its picks.

The first test is the end-to-end case: the add-dataset wizard maps its tables
under the same `col_map_*` keys the 🗂️ Data page uses for the demo, its field
widgets persist, and going back to the demo must reset them — even though
`_colmap_seeded_for` still names the demo, so the source-change reset does not
fire — or a Duration picked for the upload becomes the demo's Duration.
"""

from __future__ import annotations

import pandas as pd
import pytest

from tests.conftest import (
    APP_SCRIPT,
    answer_setup_step,
    editor_key,
    open_data_view,
    pin_view,
)

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest


@pytest.mark.timeout(240)
def test_a_pick_made_while_adding_a_dataset_does_not_carry_into_the_demo(
    monkeypatch,
):
    from scanpath_studio.dataio import data
    from scanpath_studio.shared.constants import DEMO_CHOICE
    from scanpath_studio.ui import uploads

    # The upload is the demo's own two tables, so every header matches — the
    # shape of one AOI file shared by two datasets.
    raw_words, raw_fix = data.load_sample_data()
    monkeypatch.setattr(
        uploads,
        "read_uploaded_frame",
        lambda **kw: (
            raw_words
            if kw["state_prefix"] == "col_map_words"
            else raw_fix
            if kw["state_prefix"] == "col_map_fix"
            else pd.DataFrame()
        ),
    )
    at = AppTest.from_file(APP_SCRIPT)
    at.run(timeout=120)
    assert not at.exception, at.exception
    detected = at.session_state["col_map_fix_duration"]
    assert detected == "CURRENT_FIX_DURATION"

    open_data_view(at)
    next(b for b in at.button if b.key == "add_data_btn").click()
    at.run(timeout=120)
    # A deliberate, different choice for the new dataset.
    at.selectbox(key=editor_key(at, "col_map_fix_duration")).set_value(
        "CURRENT_FIX_END"
    )
    at.run(timeout=120)
    answer_setup_step(at)
    at.run(timeout=120)
    next(b for b in at.button if b.key == "wizard_finalize").click()
    at.run(timeout=120)
    assert not at.exception, at.exception
    name = at.session_state["data_source_choice"]
    stored = at.session_state["_datasets"][name]["schemas"]["fixations"]
    assert stored["duration"] == "CURRENT_FIX_END"

    # The dataset picker is on the Scanpath view; Add dataset leaves the user
    # on the Data page (AppTest remembers it since Streamlit 1.66).
    pin_view(at, "Scanpath")
    at.run(timeout=120)
    at.selectbox(key="data_source_picker").set_value(DEMO_CHOICE)
    at.run(timeout=120)
    assert not at.exception, at.exception
    assert at.session_state["data_source_choice"] == DEMO_CHOICE
    assert at.session_state["col_map_fix_duration"] == detected, (
        "the demo inherited the Duration picked for the uploaded dataset"
    )
    # The upload keeps its own mapping.
    stored = at.session_state["_datasets"][name]["schemas"]["fixations"]
    assert stored["duration"] == "CURRENT_FIX_END"


# ---------------------------------------------------------------------------
# The mechanism, one call at a time
# ---------------------------------------------------------------------------
def _mapping_app():
    """Render the fixations mapping for the seeded (dataset, frame), after an
    optional restore — the three things these tests vary."""
    import pandas as pd
    import streamlit as st

    from scanpath_studio.dataio.data import propose_fixation_schema
    from scanpath_studio.ui.mapping_ui import FIX_FIELD_SPECS, column_mapping_ui
    from scanpath_studio.ui.url_state import seed_column_mapping

    columns = {
        "participant_id": ["p1"],
        "trial": ["t1"],
        "CURRENT_FIX_X": [1.0],
        "CURRENT_FIX_Y": [2.0],
        "CURRENT_FIX_DURATION": [100],
        "CURRENT_FIX_END": [300],
    }
    if st.session_state.get("_grown"):
        columns["file_part_1"] = ["x"]
    df = pd.DataFrame(columns)
    restore = st.session_state.pop("_restore", None)
    if restore is not None:
        seed_column_mapping(
            restore, overwrite=True, dataset=st.session_state.pop("_restore_for")
        )
    st.session_state["_mapping"] = column_mapping_ui(
        df,
        table_label="Fixations",
        state_key_prefix="col_map_fix",
        field_specs=FIX_FIELD_SPECS,
        proposed=propose_fixation_schema(df),
        dataset=st.session_state["_dataset"],
    )


def _mapped(dataset: str) -> AppTest:
    at = AppTest.from_function(_mapping_app)
    at.session_state["_dataset"] = dataset
    at.run(timeout=30)
    assert not at.exception, at.exception
    assert at.session_state["_mapping"]["duration"] == "CURRENT_FIX_DURATION"
    at.selectbox(key=editor_key(at, "col_map_fix_duration")).set_value(
        "CURRENT_FIX_END"
    )
    at.run(timeout=30)
    assert at.session_state["_mapping"]["duration"] == "CURRENT_FIX_END"
    return at


def _rerun(at: AppTest) -> dict:
    at.run(timeout=30)
    assert not at.exception, at.exception
    return at.session_state["_mapping"]


def test_another_dataset_with_the_same_headers_starts_from_detection():
    at = _mapped("dataset A")
    at.session_state["_dataset"] = "dataset B"
    assert _rerun(at)["duration"] == "CURRENT_FIX_DURATION"


def test_the_same_dataset_keeps_the_pick():
    at = _mapped("dataset A")
    assert _rerun(at)["duration"] == "CURRENT_FIX_END"


def test_the_same_dataset_growing_a_column_keeps_the_pick():
    """The wizard appends `file_part_N` to its own frame."""
    at = _mapped("dataset A")
    at.session_state["_grown"] = True
    assert _rerun(at)["duration"] == "CURRENT_FIX_END"


def test_a_mapping_restored_for_a_dataset_is_kept_by_it():
    """A restored config does not break: the restore claims the keys for the dataset it is restoring into, so that
    dataset's first table keeps them instead of clearing them as another's."""
    at = _mapped("dataset A")
    at.session_state["_dataset"] = "dataset B"
    at.session_state["_restore"] = {"col_map_fix_duration": "CURRENT_FIX_END"}
    at.session_state["_restore_for"] = "dataset B"
    assert _rerun(at)["duration"] == "CURRENT_FIX_END"


def test_a_mapping_restored_for_one_dataset_is_dropped_by_another():
    """➕ Add dataset → *Start from → A setup file* → ✕ Cancel before any upload:
    the restored keys were claimed for the dataset being added, so the demo,
    meeting them first, does not adopt them."""
    at = _mapped("demo")
    at.session_state["_restore"] = {"col_map_fix_duration": "CURRENT_FIX_END"}
    at.session_state["_restore_for"] = "add-dataset wizard"
    # The wizard's table never arrives; the demo re-renders instead.
    assert _rerun(at)["duration"] == "CURRENT_FIX_DURATION"


def test_entering_the_wizard_claims_the_mapping_for_the_new_dataset():
    """A setup restored in the wizard before its first upload must survive that
    upload, and nothing the wizard seeds may reach the demo after ✕ Cancel —
    so the reset that starts a new dataset claims the keys for it."""

    def _enter():
        import streamlit as st

        from scanpath_studio.ui.wizard import _reset_wizard_widgets

        st.session_state["_mapped_columns_col_map_fix"] = ("demo", ("a",))
        _reset_wizard_widgets()
        st.session_state["_marker"] = st.session_state["_mapped_columns_col_map_fix"]

    from scanpath_studio.ui.wizard import WIZARD_MAPPING_DATASET

    at = AppTest.from_function(_enter)
    at.run(timeout=30)
    assert not at.exception, at.exception
    assert at.session_state["_marker"] == (WIZARD_MAPPING_DATASET, None)
