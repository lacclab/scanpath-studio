"""A time column's unit can be declared on the mapping, not only read from
its header.

A duration column named plain ``dur`` that holds seconds is declared as
seconds (``duration_unit: "s"``) and read in milliseconds. The declaration
rides with the mapping, so it reaches every surface the mapping does: the
import wizard, a saved dataset, ``api.load_scanpath_data`` and ``render
--fixation-schema``. Without one, the header's unit (``dur [s]``) is used, as
before.
"""

from __future__ import annotations

import json

import pandas as pd
import pytest

from scanpath_studio import api, cli
from scanpath_studio.dataio.data import check_declared_units
from scanpath_studio.dataio.data_fields import column_fields

WORDS = pd.DataFrame(
    {
        "participant_id": "p1",
        "trial_id": "t1",
        "word_id": [1, 2],
        "text": ["one", "two"],
        "x": [0.0, 60.0],
        "y": 0.0,
        "width": 50.0,
        "height": 20.0,
    }
)
FIXATIONS = pd.DataFrame(
    {
        "participant_id": "p1",
        "trial_id": "t1",
        "x": [20.0, 80.0],
        "y": 10.0,
        "dur": [0.2, 0.25],
        "onset": [1_000_000, 1_300_000],
    }
)
SCHEMA = {
    "participant": "participant_id",
    "trial": "trial_id",
    "x": "x",
    "y": "y",
    "duration": "dur",
    "timestamp": "onset",
}


def _fixations(schema: dict) -> pd.DataFrame:
    _words, fixations = api.load_scanpath_data(
        WORDS, FIXATIONS, fixation_schema=schema, names="canonical"
    )
    return fixations


def test_a_declared_unit_converts_a_column_whose_header_names_none():
    fixations = _fixations(SCHEMA | {"duration_unit": "s", "timestamp_unit": "us"})
    assert fixations["duration_ms"].tolist() == pytest.approx([200.0, 250.0])
    assert fixations["timestamp_ms"].tolist() == pytest.approx([1000.0, 1300.0])


def test_without_a_declaration_the_header_decides_as_before():
    fixations = _fixations(SCHEMA)
    assert fixations["duration_ms"].tolist() == pytest.approx([0.2, 0.25])
    renamed = FIXATIONS.rename(columns={"dur": "dur [s]"})
    _w, fixations = api.load_scanpath_data(
        WORDS,
        renamed,
        fixation_schema=SCHEMA | {"duration": "dur [s]"},
        names="canonical",
    )
    assert fixations["duration_ms"].tolist() == pytest.approx([200.0, 250.0])


def test_a_declaration_beats_the_header():
    renamed = FIXATIONS.rename(columns={"dur": "dur [s]"}).assign(
        **{"dur [s]": [200.0, 250.0]}
    )
    _w, fixations = api.load_scanpath_data(
        WORDS,
        renamed,
        fixation_schema=SCHEMA | {"duration": "dur [s]", "duration_unit": "ms"},
        names="canonical",
    )
    assert fixations["duration_ms"].tolist() == pytest.approx([200.0, 250.0])


def test_an_unknown_unit_is_refused_with_the_units_it_can_be():
    with pytest.raises(ValueError, match="a time unit is one of ms, s, us, ns"):
        _fixations(SCHEMA | {"duration_unit": "minutes"})


def test_a_unit_for_a_field_the_table_lacks_is_refused():
    assert check_declared_units("words", {"duration_unit": "s"})
    assert not check_declared_units("fixations", {"duration_unit": "s"})


def test_a_unit_names_no_column():
    schema = SCHEMA | {"duration_unit": "s"}
    assert "duration_unit" not in column_fields(schema)
    # A column that happens to be called like a unit is not taken as mapped.
    frame = FIXATIONS.assign(s=1)
    _w, fixations = api.load_scanpath_data(
        WORDS, frame, fixation_schema=schema, names="canonical"
    )
    assert fixations["duration_ms"].tolist() == pytest.approx([200.0, 250.0])


def test_raw_gaze_reads_a_declared_timestamp_unit():
    gaze = pd.DataFrame(
        {"trial_id": "t1", "x": [1.0, 2.0], "y": [3.0, 4.0], "t": [0.5, 0.502]}
    )
    samples = api.load_raw_gaze(
        gaze,
        raw_gaze_schema={
            "trial": "trial_id",
            "x": "x",
            "y": "y",
            "timestamp": "t",
            "timestamp_unit": "s",
        },
        names="canonical",
    )
    assert samples["timestamp_ms"].tolist() == pytest.approx([500.0, 502.0])


def test_render_takes_a_declared_unit_in_its_fixation_mapping(tmp_path):
    words, fixations = tmp_path / "words.csv", tmp_path / "fixations.csv"
    WORDS.to_csv(words, index=False)
    FIXATIONS.to_csv(fixations, index=False)
    out = tmp_path / "figure.html"
    cli.main(
        [
            "render",
            "--words",
            str(words),
            "--fixations",
            str(fixations),
            "--fixation-schema",
            json.dumps(SCHEMA | {"duration_unit": "s"}),
            "-o",
            str(out),
        ]
    )
    assert out.stat().st_size > 0


def _mapping_app():
    import pandas as pd
    import streamlit as st

    from scanpath_studio.ui.mapping_ui import FIX_FIELD_SPECS, column_mapping_ui

    df = pd.DataFrame(
        {
            "trial": [1, 1],
            "x": [10.0, 20.0],
            "y": [5.0, 5.0],
            "dur": [0.12, 0.3],
        }
    )
    st.session_state["_m"] = column_mapping_ui(
        df,
        table_label="Fixations",
        state_key_prefix="col_map_fix",
        field_specs=FIX_FIELD_SPECS,
        proposed={"duration": "dur", "x": "x"},
        only_keys=["duration", "x"],
        columns_per_row=4,
    )


def test_the_mapping_form_declares_a_unit_under_a_time_column():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_function(_mapping_app)
    at.run(timeout=30)
    assert not at.exception, at.exception
    from tests.conftest import editor_key

    unit = at.selectbox(key=editor_key(at, "col_map_fix_duration_unit"))
    assert unit.value is None
    # This header gives no unit. The fallback must not look like a declaration.
    assert unit.options[0] == "Auto: milliseconds"
    assert "assumes milliseconds" in unit.help
    assert at.session_state["_m"].get("duration_unit") is None
    unit.set_value("s").run(timeout=30)
    assert not at.exception, at.exception
    assert at.session_state["_m"]["duration_unit"] == "s"
    captions = " ".join(str(c.value) for c in at.caption)
    assert "0.12 → 120 ms" in captions


@pytest.mark.parametrize(
    "unit_entry",
    [{}, {"duration_unit": None}],
    ids=["no unit key", "blank unit key, as the editor builds it"],
)
def test_an_edit_restates_a_declared_unit_in_the_files_names(
    unit_entry: dict[str, str | None],
) -> None:
    """✏️ Edit dataset maps the stored frame's ``duration_ms``, already in ms;
    Share → Code restates it as the file's ``dur``, so it must say seconds."""
    from scanpath_studio.dataio.column_names import source_schema
    from scanpath_studio.dataio.data import normalize
    from scanpath_studio.dataio.data_fields import TableKind

    _frame, names = normalize(
        TableKind.FIXATIONS, FIXATIONS, SCHEMA | {"duration_unit": "s"}
    )
    restated, _unresolved = source_schema(
        {"trial": "trial_id", "x": "x", "y": "y", "duration": "duration_ms"}
        | unit_entry,
        names,
    )
    assert restated["duration"] == "dur"
    assert restated["duration_unit"] == "s"


def _saved_unit_app():
    import pandas as pd
    import streamlit as st

    from scanpath_studio.ui.mapping_ui import FIX_FIELD_SPECS, column_mapping_ui

    df = pd.DataFrame({"trial": [1, 1], "x": [1.0, 2.0], "dur": [0.12, 0.3]})
    st.session_state["_m"] = column_mapping_ui(
        df,
        table_label="Fixations",
        state_key_prefix="col_map_fix",
        field_specs=FIX_FIELD_SPECS,
        proposed={"duration": "dur", "duration_unit": "S"},
        only_keys=["duration"],
    )


def test_a_saved_unit_seeds_the_box_and_clearing_it_returns_none():
    """An edit returns the unit even when cleared, so the save drops the
    saved one instead of keeping it under a box that says otherwise."""
    from streamlit.testing.v1 import AppTest

    from tests.conftest import editor_key

    at = AppTest.from_function(_saved_unit_app)
    at.run(timeout=30)
    assert not at.exception, at.exception
    assert at.session_state["_m"]["duration_unit"] == "s"
    unit = at.selectbox(key=editor_key(at, "col_map_fix_duration_unit"))
    # The first option restores automatic unit selection.
    unit.select_index(0).run(timeout=30)
    assert not at.exception, at.exception
    assert at.session_state["_m"]["duration_unit"] is None


def _grown_frame_app() -> None:
    import pandas as pd
    import streamlit as st

    from scanpath_studio.ui.mapping_ui import (
        FIX_FIELD_SPECS,
        forget_mapping_for_other_table,
    )

    df = pd.DataFrame({"trial": [1], "x": [1.0], "y": [1.0], "dur": [0.1]})
    forget_mapping_for_other_table(df, "col_map_fix", FIX_FIELD_SPECS, dataset="d")
    st.session_state["col_map_fix_duration"] = "dur"
    st.session_state["col_map_fix_duration_unit"] = "s"
    grown = df.assign(file_part_1="a")
    forget_mapping_for_other_table(grown, "col_map_fix", FIX_FIELD_SPECS, dataset="d")


def test_a_declared_unit_survives_the_table_gaining_a_column() -> None:
    """A unit names no column, so it is kept for as long as its column is."""
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_function(_grown_frame_app)
    at.run(timeout=60)
    assert not at.exception
    assert at.session_state["col_map_fix_duration"] == "dur"
    assert at.session_state["col_map_fix_duration_unit"] == "s"
