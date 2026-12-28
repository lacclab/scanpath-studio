"""The column-mapping form draws the same way in every shape its callers use.

Each case renders `mapping_ui.column_mapping_ui` the way one caller does: the
🗂️ Data page's expander, the Edit-dataset grid of four, the wizard's one-field
cells, a locked word box, a failed add, the advanced and measure groups. A
case checks that the form draws and returns a mapping; with
``SCANPATH_SNAPSHOT`` set it also writes the rendered tree, so two checkouts
can be compared when a change only restructures the form (see
``tests/element_tree.py``).
"""

from __future__ import annotations

import re

import pytest
from streamlit.testing.v1 import AppTest

from tests.conftest import editor_key
from tests.element_tree import snapshot, write_snapshot

CASES = (
    "fixations_expander",
    "fixations_problems",
    "fixations_failed_add",
    "fixations_grid",
    "fixations_units",
    "fixations_declared_unit",
    "words_grid_edges",
    "words_locked_box",
    "words_groups",
    "words_failed_add",
    "raw_gaze",
    "one_field_cell",
    "wizard_subset",
)


def _mapping_app(case: str) -> None:
    import pandas as pd
    import streamlit as st

    from scanpath_studio.dataio.data import propose_fixation_schema, propose_word_schema
    from scanpath_studio.ui import mapping_ui

    fixations = pd.DataFrame(
        {
            "RECORDING_SESSION_LABEL": ["p1", "p1"],
            "TRIAL_INDEX": [1, 1],
            "CURRENT_FIX_X": [10.0, 20.0],
            "CURRENT_FIX_Y": [5.0, 6.0],
            "CURRENT_FIX_DURATION": [100, 200],
            "dur [s]": [0.1, 0.2],
            "IA_ID": ["a", "b"],
            "page": [1, 1],
        }
    )
    words = pd.DataFrame(
        {
            "subject": ["p1", "p1"],
            "trial": [1, 1],
            "word_index": [1, 2],
            "word": ["The", "cat"],
            "left": [0, 30],
            "right": [25, 55],
            "top": [0, 0],
            "bottom": [20, 20],
            "block": [1, 1],
            "IA_FIRST_FIXATION_DURATION": [120, 0],
            "IA_DWELL_TIME": [200, 0],
        }
    )
    raw = pd.DataFrame(
        {
            "participant": ["p1", "p1"],
            "trial": [1, 1],
            "time": [0, 1],
            "gx": [1.0, 2.0],
            "gy": [3.0, 4.0],
        }
    )
    fix_specs = mapping_ui.FIX_FIELD_SPECS
    word_specs = mapping_ui.WORD_FIELD_SPECS
    common = {"dataset": "pin"}
    if case in ("fixations_failed_add", "words_failed_add"):
        st.session_state[mapping_ui.ADD_ATTEMPTED_KEY] = True
    calls = {
        "fixations_expander": (
            fixations,
            {
                "table_label": "Fixations",
                "state_key_prefix": "col_map_fix",
                "field_specs": fix_specs,
                "proposed": propose_fixation_schema(fixations),
            },
        ),
        "fixations_problems": (
            fixations,
            {
                "table_label": "Fixations",
                "state_key_prefix": "col_map_fix",
                "field_specs": fix_specs,
                "proposed": {"x": None, "y": "CURRENT_FIX_Y", "duration": "IA_ID"},
                "problems": ["Map the X column"],
            },
        ),
        "fixations_failed_add": (
            fixations,
            {
                "table_label": "Fixations",
                "state_key_prefix": "col_map_fix",
                "field_specs": fix_specs,
                "proposed": {"duration": "CURRENT_FIX_DURATION"},
                "problems": ["Map the X column"],
                "expand_on_problem": False,
            },
        ),
        "fixations_grid": (
            fixations,
            {
                "table_label": "Fixations",
                "state_key_prefix": "col_map_fix",
                "field_specs": fix_specs,
                "proposed": propose_fixation_schema(fixations),
                "use_expander": False,
                "columns_per_row": 4,
                "stack_labels": True,
            },
        ),
        "fixations_units": (
            fixations,
            {
                "table_label": "Fixations",
                "state_key_prefix": "col_map_fix",
                "field_specs": fix_specs,
                "proposed": {"duration": "dur [s]", "x": "IA_ID"},
                "detected_label": "currently mapped",
                "option_labels": {"dur [s]": "Duration (s)"},
            },
        ),
        "fixations_declared_unit": (
            fixations,
            {
                "table_label": "Fixations",
                "state_key_prefix": "col_map_fix",
                "field_specs": fix_specs,
                "proposed": {
                    "duration": "CURRENT_FIX_DURATION",
                    "duration_unit": "s",
                },
            },
        ),
        "words_failed_add": (
            words,
            {
                "table_label": "Words",
                "state_key_prefix": "col_map_words",
                "field_specs": word_specs,
                "proposed": {"text": "word"},
                "columns_per_row": 3,
                "stack_labels": False,
            },
        ),
        "words_grid_edges": (
            words,
            {
                "table_label": "Words (interest areas)",
                "state_key_prefix": "col_map_words",
                "field_specs": word_specs,
                "proposed": propose_word_schema(words),
                "use_expander": False,
                "columns_per_row": 4,
                "stack_labels": True,
            },
        ),
        "words_locked_box": (
            words,
            {
                "table_label": "Words",
                "state_key_prefix": "col_map_words",
                "field_specs": word_specs,
                "proposed": propose_word_schema(words),
                "use_expander": False,
                "columns_per_row": 4,
                "box_format_lock": "Stored as origin and size.",
            },
        ),
        "words_groups": (
            words,
            {
                "table_label": "Words",
                "state_key_prefix": "col_map_words",
                "field_specs": word_specs,
                "proposed": {
                    **propose_word_schema(words),
                    "block": "block",
                    "measure_ffd": "IA_FIRST_FIXATION_DURATION",
                },
                "header": False,
            },
        ),
        "raw_gaze": (
            raw,
            {
                "table_label": "Raw gaze",
                "state_key_prefix": "col_map_raw_gaze",
                "field_specs": mapping_ui.RAW_GAZE_FIELD_SPECS,
                "proposed": {"participant": "participant", "x": "gx"},
            },
        ),
        "one_field_cell": (
            fixations,
            {
                "table_label": "",
                "state_key_prefix": "edit_fix",
                "field_specs": fix_specs,
                "proposed": propose_fixation_schema(fixations),
                "container": st.container(),
                "use_expander": False,
                "only_keys": ["duration"],
                "header": False,
                "columns_per_row": 1,
                "stack_labels": True,
                "detected_label": "currently mapped",
            },
        ),
        "wizard_subset": (
            fixations,
            {
                "table_label": "",
                "state_key_prefix": "wiz_fix",
                "field_specs": fix_specs,
                "proposed": propose_fixation_schema(fixations),
                "use_expander": False,
                "only_keys": ["participant", "trial", "x", "y", "duration"],
                "header": False,
                "columns_per_row": 3,
            },
        ),
    }
    frame, kwargs = calls[case]
    st.session_state["_mapping"] = mapping_ui.column_mapping_ui(
        frame, **common, **kwargs
    )


#: The red of a required field left empty after an add was attempted.
_MISSING_TINT = "rgba(239, 68, 68"


def _red_cells(at: AppTest) -> set[str]:
    """The cells the tint block paints red."""
    style = "".join(md.value for md in at.markdown if "<style" in md.value)
    rules = [rule for rule in style.split("}") if _MISSING_TINT in rule]
    return set(re.findall(r"st-key-(\w+)", "".join(rules)))


def _captions(at: AppTest) -> list[str]:
    return [caption.value for caption in at.caption]


def _filled(mapping: dict) -> set[str]:
    return {key for key, value in mapping.items() if value}


#: One fact per case, read from what the case passed in.
CHECKS = {
    "fixations_expander": lambda at, mapping: (
        at.expander[0].proto.expanded is False and mapping["x"] == "CURRENT_FIX_X"
    ),
    "fixations_problems": lambda at, _: (
        at.expander[0].proto.expanded is True
        and "Map the X column" in at.warning[0].value
        and any("aren't numbers" in text for text in _captions(at))
    ),
    "fixations_failed_add": lambda at, _: (
        at.expander[0].proto.expanded is False
        and _red_cells(at) == {"col_map_fix_trial_cell"}
    ),
    "fixations_grid": lambda at, _: any(
        "Column mapping — Fixations" in md.value for md in at.markdown
    ),
    # A full form names a time column's unit under it only when it is not
    # milliseconds; the unit select itself sits under *More fields*.
    "fixations_units": lambda at, _: (
        "In seconds, detected: 0.1 → 100 ms" in _captions(at)
    ),
    "fixations_declared_unit": lambda at, mapping: (
        mapping["duration_unit"] == "s"
        and "In seconds, set under More fields: 100 → 100,000 ms" in _captions(at)
        and at.selectbox(key=editor_key(at, "col_map_fix_duration_unit")).value == "s"
    ),
    "words_grid_edges": lambda at, mapping: (
        at.radio[0].disabled is False
        and mapping["left"] == "left"
        and mapping["x"] is None
    ),
    "words_locked_box": lambda at, mapping: (
        at.radio[0].disabled is True
        and "Stored as origin and size." in _captions(at)
        and mapping["left"] is None
    ),
    "words_groups": lambda at, _: (
        [expander.proto.expanded for expander in at.expander][-2:] == [True, True]
    ),
    "words_failed_add": lambda at, _: (
        {
            "col_map_words_left_cell",
            "col_map_words_right_cell",
            "col_map_words_top_cell",
            "col_map_words_bottom_cell",
        }
        <= _red_cells(at)
    ),
    "raw_gaze": lambda _, mapping: mapping["x"] == "gx",
    "one_field_cell": lambda _, mapping: _filled(mapping) == {"duration"},
    "wizard_subset": lambda _, mapping: (
        _filled(mapping) == {"participant", "trial", "x", "y", "duration"}
    ),
}


@pytest.mark.timeout(120)
@pytest.mark.parametrize("case", CASES)
def test_each_mapping_shape_draws(case):
    at = AppTest.from_function(_mapping_app, args=(case,)).run(timeout=60)
    assert not at.exception, at.exception
    mapping = at.session_state["_mapping"]
    assert CHECKS[case](at, mapping)
    write_snapshot(f"mapping-{case}", snapshot(at))


@pytest.mark.timeout(120)
def test_a_pick_by_hand_redraws_the_same():
    """Changing a field marks it touched; the redraw is pinned too."""
    at = AppTest.from_function(_mapping_app, args=("fixations_expander",))
    at.run(timeout=60)
    at.selectbox(key=editor_key(at, "col_map_fix_x")).set_value("CURRENT_FIX_Y").run(
        timeout=60
    )
    assert not at.exception, at.exception
    assert at.session_state["_mapping"]["x"] == "CURRENT_FIX_Y"
    write_snapshot("mapping-picked", snapshot(at))
