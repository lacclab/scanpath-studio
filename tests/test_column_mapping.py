"""Tests for the column-mapping UI (mapping_ui.column_mapping_ui).

The Trial ID field is multi-capable: selecting several columns means "build a
unique trial ID on the fly by joining their values" (see data.trial_id_series).
"""

from __future__ import annotations

import pytest

from scanpath_studio.dataio.data_fields import TableKind
from tests.conftest import editor_key

streamlit_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = streamlit_testing.AppTest


def _mapping_app():
    """Minimal app rendering the Fixations column-mapping UI over a frame
    that has no recognizable unique-trial column."""
    import pandas as pd
    import streamlit as st

    from scanpath_studio.dataio.data import propose_fixation_schema
    from scanpath_studio.ui.mapping_ui import FIX_FIELD_SPECS, column_mapping_ui

    df = pd.DataFrame(
        {
            "participant_id": ["p1"],
            "paragraph": ["A"],
            "repeated": [False],
            "CURRENT_FIX_X": [1.0],
            "CURRENT_FIX_Y": [2.0],
            "CURRENT_FIX_DURATION": [100],
        }
    )
    mapping = column_mapping_ui(
        df,
        table_label="Fixations",
        state_key_prefix="col_map_fix",
        field_specs=FIX_FIELD_SPECS,
        proposed=propose_fixation_schema(df),
    )
    st.session_state["_result_mapping"] = mapping


@pytest.mark.timeout(60)
class TestTrialMappingMultiselect:
    def test_trial_field_renders_as_multiselect(self):
        at = AppTest.from_function(_mapping_app)
        at.run(timeout=15)
        assert not at.exception
        keys = [m.key for m in at.multiselect]
        assert editor_key(at, "col_map_fix_trial") in keys

    def test_single_selection_returns_plain_string(self):
        at = AppTest.from_function(_mapping_app)
        at.run(timeout=15)
        at.multiselect(key=editor_key(at, "col_map_fix_trial")).set_value(
            ["paragraph"]
        ).run(timeout=15)
        mapping = at.session_state["_result_mapping"]
        assert mapping["trial"] == "paragraph"

    def test_multi_selection_returns_column_list(self):
        at = AppTest.from_function(_mapping_app)
        at.run(timeout=15)
        at.multiselect(key=editor_key(at, "col_map_fix_trial")).set_value(
            ["participant_id", "paragraph", "repeated"]
        ).run(timeout=15)
        mapping = at.session_state["_result_mapping"]
        assert mapping["trial"] == ["participant_id", "paragraph", "repeated"]

    def test_empty_selection_returns_none_and_fails_validation(self):
        from scanpath_studio.dataio.data import validate_fixation_schema

        at = AppTest.from_function(_mapping_app)
        at.run(timeout=15)
        at.multiselect(key=editor_key(at, "col_map_fix_trial")).set_value([]).run(
            timeout=15
        )
        mapping = at.session_state["_result_mapping"]
        assert mapping["trial"] is None
        assert any("Trial" in p for p in validate_fixation_schema(mapping))

    def test_composite_mapping_normalizes_end_to_end(self):
        """The list mapping returned by the UI feeds `data.normalize` and
        yields the joined on-the-fly unique trial id."""
        import pandas as pd

        from scanpath_studio.dataio.data import normalize

        at = AppTest.from_function(_mapping_app)
        at.run(timeout=15)
        at.multiselect(key=editor_key(at, "col_map_fix_trial")).set_value(
            ["participant_id", "paragraph", "repeated"]
        ).run(timeout=15)
        mapping = at.session_state["_result_mapping"]

        df = pd.DataFrame(
            {
                "participant_id": ["p1", "p1"],
                "paragraph": ["A", "A"],
                "repeated": [False, True],
                "CURRENT_FIX_X": [1.0, 2.0],
                "CURRENT_FIX_Y": [2.0, 3.0],
                "CURRENT_FIX_DURATION": [100, 90],
            }
        )
        result = normalize(TableKind.FIXATIONS, df, mapping).frame
        assert result["trial_id"].tolist() == ["p1_A_False", "p1_A_True"]
        assert (result["unique_trial_id"] == result["trial_id"]).all()


class TestFixationFieldSpecs:
    """The Fixations panel's required markers must match validate_fixation_schema:
    Trial is required; Participant ID is optional (one anonymous reader
    without it), Duration is optional (a predicted scanpath has none), and X/Y
    are conditional on a Word ID (AOI-sequence data), so none of those may be
    hard-required."""

    def test_required_flags_match_validator(self):
        from scanpath_studio.dataio.data import validate_fixation_schema
        from scanpath_studio.ui.mapping_ui import FIX_FIELD_SPECS

        required = {s["key"] for s in FIX_FIELD_SPECS if s.get("required")}
        assert required == {"trial"}
        assert validate_fixation_schema({"trial": "t", "word_id": "w"}) == []

    def test_participant_id_is_optional_on_every_table(self):
        """`*` means "validation blocks without it", and no validator needs a
        Participant ID — so the add screen and ✏️ Edit dataset (which draws
        these specs) both show it without a star."""
        from scanpath_studio.dataio.data import validate_raw_gaze_schema
        from scanpath_studio.ui.mapping_ui import (
            FIX_FIELD_SPECS,
            RAW_GAZE_FIELD_SPECS,
            WORD_FIELD_SPECS,
        )

        for specs in (FIX_FIELD_SPECS, WORD_FIELD_SPECS, RAW_GAZE_FIELD_SPECS):
            participant = next(s for s in specs if s["key"] == "participant")
            assert not participant.get("required")
        assert validate_raw_gaze_schema({"trial": "t", "x": "x", "y": "y"}) == []

    def test_aoi_only_fixations_pass_validation(self):
        # A Word ID with no X/Y is valid (AOI-sequence fixations).
        from scanpath_studio.dataio.data import validate_fixation_schema

        schema = {
            "participant": "p",
            "trial": "t",
            "duration": "d",
            "x": None,
            "y": None,
            "word_id": "w",
        }
        assert validate_fixation_schema(schema) == []

    def test_no_location_fails_validation(self):
        from scanpath_studio.dataio.data import validate_fixation_schema

        schema = {"participant": "p", "trial": "t", "duration": "d"}
        problems = validate_fixation_schema(schema)
        assert any("X, Y" in p or "Word ID" in p for p in problems)

    def test_fixation_extras_are_kept_not_mapped(self):
        # pass_index / saccade_type / saccade_amplitude / eye are not explicit
        # mapping fields — they ride the optional-keep registry (auto-detected,
        # kept, colour-by-able). noise_flag is in neither.
        from scanpath_studio.dataio.data import FIX_OPTIONAL_FIELDS
        from scanpath_studio.ui.mapping_ui import FIX_FIELD_SPECS

        spec_keys = {s["key"] for s in FIX_FIELD_SPECS}
        optional_dests = {dest for _src, dest, _kind, _cat in FIX_OPTIONAL_FIELDS}
        for field in ("pass_index", "saccade_type", "saccade_amplitude", "eye"):
            assert field not in spec_keys
            assert field in optional_dests
        assert "noise_flag" not in spec_keys
        assert "noise_flag" not in optional_dests


class TestSwitchingToAnotherTable:
    """A mapping made for one dataset must not govern the next one.

    A mapping widget owns its key once it has rendered, and an existing key beats
    the ``index=`` auto-detection computes — that is what makes an override
    stick. But the app switches data sources *in place*, so those keys outlive
    the table they describe. Opening the bundled demo (no screen columns, so
    *Screen ID* = ``(none)``) and then switching to a multipart corpus must not
    leave the field on ``(none)`` while the caption under it reads
    "✨ auto-detected ``page``" — a stale widget would hide the screens the
    proposal found, so the multipart trial would never see its own screens.
    """

    @staticmethod
    def _switch_app():
        import pandas as pd
        import streamlit as st

        from scanpath_studio.dataio.data import propose_fixation_schema
        from scanpath_studio.ui.mapping_ui import FIX_FIELD_SPECS, column_mapping_ui

        columns = {
            "participant_id": ["p1"],
            "trial": ["t1"],
            "CURRENT_FIX_X": [1.0],
            "CURRENT_FIX_Y": [2.0],
            "CURRENT_FIX_DURATION": [100],
        }
        if st.session_state.get("_multipart"):
            columns = {**columns, "page": ["page_1"], "screen_index": [1]}
        df = pd.DataFrame(columns)
        st.session_state["_mapping"] = column_mapping_ui(
            df,
            table_label="Fixations",
            state_key_prefix="col_map_fix",
            field_specs=FIX_FIELD_SPECS,
            proposed=propose_fixation_schema(df),
        )

    def test_a_field_detected_only_in_the_new_table_is_used(self):
        at = AppTest.from_function(self._switch_app)
        at.run(timeout=30)
        assert at.session_state["_mapping"]["screen_id"] is None

        at.session_state["_multipart"] = True
        at.run(timeout=30)
        assert not at.exception, at.exception
        assert at.session_state["_mapping"]["screen_id"] == "page", (
            "the second table has a `page` column and auto-detection proposes "
            "it as the screen id, so the field must not stay on the (none) left "
            "behind by the first table"
        )
        # There is no *Screen name* field, so `screen_index` is not part of a
        # mapping at all — the column is derived downstream.
        assert "screen_index" not in at.session_state["_mapping"]

    def test_a_pick_that_still_applies_survives_the_switch(self):
        """Only what has gone stale is cleared — the wizard grows its own frame
        mid-flow (`file_part_N`), so a column-universe change is routine there
        and must not reset the steps already filled in."""
        at = AppTest.from_function(self._switch_app)
        at.run(timeout=30)
        at.selectbox(key=editor_key(at, "col_map_fix_participant")).select("trial").run(
            timeout=30
        )
        assert at.session_state["_mapping"]["participant"] == "trial"

        at.session_state["_multipart"] = True
        at.run(timeout=30)
        assert not at.exception, at.exception
        assert at.session_state["_mapping"]["participant"] == "trial"

    def test_none_is_respected_while_the_table_is_the_same(self):
        """Within one table the widget stays authoritative, so a field the user
        deliberately cleared is not quietly re-detected on the next rerun.

        Uses ``screen_id``, not ``screen_index``: no mapping surface has a
        *Screen name* field, so there is no widget for a "None stays None" check
        to apply to; `screen_id` exercises the identical mechanism."""
        at = AppTest.from_function(self._switch_app)
        at.session_state["_multipart"] = True
        at.run(timeout=30)
        assert at.session_state["_mapping"]["screen_id"] == "page"

        at.selectbox(key=editor_key(at, "col_map_fix_screen_id")).set_value(None).run(
            timeout=30
        )
        assert at.session_state["_mapping"]["screen_id"] is None
        at.run(timeout=30)
        assert at.session_state["_mapping"]["screen_id"] is None

    def test_the_table_marker_stays_out_of_the_saved_config(self):
        """It records this session's widget state, not the mapping.

        `wizard._collect_column_mapping` sweeps every `col_map_*` key that does not
        end in `_upload` into the saved-config JSON, so a marker named
        `col_map_fix__mapped_columns` would travel in one — and come back as a
        *list* rather than the tuple it was written as, never compare equal to the
        signature again, and clear the mapping on the first run after every
        restore.
        """

        def _sweep_app():
            import pandas as pd
            import streamlit as st

            from scanpath_studio.dataio.data import propose_fixation_schema
            from scanpath_studio.ui.mapping_ui import FIX_FIELD_SPECS, column_mapping_ui
            from scanpath_studio.ui.wizard import _collect_column_mapping

            df = pd.DataFrame(
                {
                    "participant_id": ["p1"],
                    "trial": ["t1"],
                    "CURRENT_FIX_X": [1.0],
                    "CURRENT_FIX_Y": [2.0],
                    "CURRENT_FIX_DURATION": [100],
                }
            )
            column_mapping_ui(
                df,
                table_label="Fixations",
                state_key_prefix="col_map_fix",
                field_specs=FIX_FIELD_SPECS,
                proposed=propose_fixation_schema(df),
            )
            st.session_state["_swept"] = _collect_column_mapping()

        at = AppTest.from_function(_sweep_app)
        at.run(timeout=30)
        assert not at.exception, at.exception
        swept = at.session_state["_swept"]
        assert swept, "the sweep should still collect the real mapping keys"
        assert not any("mapped_columns" in key for key in swept), (
            f"the table marker rode into the saved config: {sorted(swept)}"
        )
        import json

        json.dumps(swept)  # the config is written as JSON; a tuple would survive


class TestConfirmingAnAutoDetectedField:
    """Clicking the ✨ flag is "I chose this", and clears the amber.

    Re-picking the value a select already holds fires no ``on_change``:
    Streamlit dedupes it in the frontend and does not rerun at all. The value
    lives in the widget key with ``index=None`` (which is what makes the ✕
    clear work), so the detected column *is* the widget's value and confirming
    it by hand is invisible to Python by construction.
    The flag button is the signal that case has instead.
    """

    @staticmethod
    def _app():
        import pandas as pd
        import streamlit as st

        from scanpath_studio.dataio.data import propose_word_schema
        from scanpath_studio.ui.mapping_ui import WORD_FIELD_SPECS, column_mapping_ui

        df = pd.DataFrame(
            {
                "participant_id": ["p1"],
                "trial": ["t1"],
                "IA_ID": [1],
                "word": ["a"],
                "IA_LEFT": [0],
                "IA_RIGHT": [10],
                "IA_TOP": [0],
                "IA_BOTTOM": [10],
            }
        )
        st.session_state["_m"] = column_mapping_ui(
            df,
            table_label="AOI",
            state_key_prefix="col_map_words",
            field_specs=WORD_FIELD_SPECS,
            proposed=propose_word_schema(df),
            only_keys=["box"],
            columns_per_row=4,
        )

    @staticmethod
    def _amber(at) -> str:
        """The one <style> block carrying the auto-detected tint."""
        return " ".join(
            str(m.value)
            for m in at.markdown
            if "<style" in str(m.value) and "234, 179, 8" in str(m.value)
        )

    def test_the_flag_is_a_button_while_the_row_is_amber(self):
        at = AppTest.from_function(self._app)
        at.run(timeout=30)
        assert not at.exception, at.exception
        keys = [b.key for b in at.button]

        assert "col_map_words_left_cell_confirm" in keys, (
            "an auto-detected row must offer the one-click confirm — a "
            f"same-value re-pick cannot report itself. Buttons: {keys}"
        )
        assert ".st-key-col_map_words_left_cell " in self._amber(at)

    def test_confirming_clears_the_amber_for_that_field_only(self):
        at = AppTest.from_function(self._app)
        at.run(timeout=30)
        at.button(key="col_map_words_left_cell_confirm").click()
        at.run(timeout=30)
        assert not at.exception, at.exception
        amber = self._amber(at)

        assert ".st-key-col_map_words_left_cell " not in amber, (
            "the confirmed field must go neutral, not stay auto-detected"
        )
        assert ".st-key-col_map_words_right_cell " in amber, (
            "confirming one field must not silently approve the rest"
        )
        # And the mapping itself is untouched — this is a claim about who
        # decided, not a change of value.
        assert at.session_state["_m"]["left"] == "IA_LEFT"


class TestASavedMapping:
    """✏️ Edit dataset opens on the dataset's saved mapping, which is a decision
    already made: its fields draw plain, with no ✨ to confirm, and the lead-in
    calls it the current mapping rather than suggestions to check."""

    @staticmethod
    def _app():
        import pandas as pd
        import streamlit as st

        from scanpath_studio.ui.mapping_ui import WORD_FIELD_SPECS, column_mapping_ui

        df = pd.DataFrame(
            {
                "participant_id": ["p1"],
                "trial": ["t1"],
                "IA_ID": [1],
                "word": ["a"],
                "IA_LEFT": [0],
                "IA_RIGHT": [10],
                "IA_TOP": [0],
                "IA_BOTTOM": [10],
            }
        )
        saved = {
            "trial": ["trial"],
            "word_id": "IA_ID",
            "left": "IA_LEFT",
            "right": "IA_RIGHT",
            "top": "IA_TOP",
            "bottom": "IA_BOTTOM",
        }
        st.session_state["_m"] = column_mapping_ui(
            df,
            table_label="Words",
            state_key_prefix="col_map_words",
            field_specs=WORD_FIELD_SPECS,
            proposed=saved,
            use_expander=False,
            columns_per_row=4,
            saved_mapping=saved if st.session_state.get("_saved", True) else None,
        )

    def _run(self, *, saved: bool = True) -> AppTest:
        at = AppTest.from_function(self._app)
        at.session_state["_saved"] = saved
        at.run(timeout=30)
        assert not at.exception, at.exception
        return at

    def test_saved_fields_are_plain(self):
        at = self._run()
        confirms = [b.key for b in at.button if str(b.key).endswith("_confirm")]
        assert confirms == [], f"a saved field offered a ✨ confirm: {confirms}"
        assert not TestConfirmingAnAutoDetectedField._amber(at), (
            "a saved field was tinted as a fresh guess"
        )
        assert at.session_state["_m"]["left"] == "IA_LEFT"

    def test_the_lead_in_calls_it_the_current_mapping(self):
        captions = [str(c.value) for c in self._run().caption]
        assert any("current mapping" in c for c in captions), captions
        assert not any("Suggested from" in c for c in captions), captions

    def test_a_guessed_proposal_is_still_amber(self):
        at = self._run(saved=False)
        assert "col_map_words_left_cell_confirm" in {b.key for b in at.button}
        captions = [str(c.value) for c in at.caption]
        assert any("Suggested from" in c for c in captions), captions


@pytest.mark.parametrize(
    ("chosen", "touched", "expected"),
    [
        ("IA_LEFT", False, ("user", "")),
        ("IA_LEFT", True, ("user", "")),
        ("LEFT_EDGE", True, ("user", "currently mapped `IA_LEFT` · changed")),
        (None, True, ("", "currently mapped `IA_LEFT` · not used")),
    ],
)
def test_a_saved_default_is_never_amber(chosen, touched, expected):
    from scanpath_studio.ui.mapping_ui import _field_state, _FieldClaim

    claim = _FieldClaim(
        chosen=chosen,
        default="IA_LEFT",
        is_required=True,
        attempted=False,
        touched=touched,
        saved=True,
    )
    assert _field_state(claim, "currently mapped") == expected


class TestValuePreview:
    """A mapped column's first values, and what the app reads them as — so a
    plausible column name that holds the wrong thing shows it before saving."""

    def test_values_are_read_through_the_loaders_own_conversions(self):
        import pandas as pd

        from scanpath_studio.dataio.data import mapping_value_preview

        df = pd.DataFrame(
            {
                "who": ["p1", "p1", "p2"],
                "item": [1.0, 2.0, 1.0],
                "dur [s]": [0.12, 0.3, 0.25],
                "dwell": [120, 300, 250],
                "left": ["100", "abc", "140"],
                "label": ["The", "cat", "sat"],
            }
        )
        assert mapping_value_preview(df, "trial", "item") == (
            "Read as IDs: 1.0 → 1, 2.0 → 2"
        )
        assert mapping_value_preview(df, "trial", ["who", "item"]).startswith(
            "Read as IDs: p1 + 1.0 → p1_1"
        )
        assert mapping_value_preview(df, "duration", "dur [s]") == (
            "0.12 → 120 ms, 0.3 → 300 ms, 0.25 → 250 ms"
        )
        assert mapping_value_preview(df, "duration", "dwell") == (
            "120 ms, 300 ms, 250 ms"
        )
        assert "abc (not a number)" in mapping_value_preview(df, "left", "left")
        assert mapping_value_preview(df, "duration", "label").startswith("Not numbers")
        assert mapping_value_preview(df, "text", "label") == "“The”, “cat”, “sat”"
        assert mapping_value_preview(df, "x", "absent") == ""

    @staticmethod
    def _app():
        import pandas as pd
        import streamlit as st

        from scanpath_studio.ui.mapping_ui import FIX_FIELD_SPECS, column_mapping_ui

        df = pd.DataFrame(
            {
                "RECORDING_SESSION_LABEL": ["p1", "p1"],
                "TRIAL_INDEX": [1, 1],
                "CURRENT_FIX_X": [10.0, 20.0],
                "CURRENT_FIX_Y": [5.0, 5.0],
                "dwell [s]": [0.12, 0.3],
            }
        )
        st.session_state["_m"] = column_mapping_ui(
            df,
            table_label="Fixations",
            state_key_prefix="col_map_fix",
            field_specs=FIX_FIELD_SPECS,
            proposed={"duration": "dwell [s]", "x": "CURRENT_FIX_X"},
            only_keys=["duration", "x"],
            columns_per_row=4,
        )

    def test_the_preview_rides_on_the_flag(self):
        at = AppTest.from_function(self._app)
        at.run(timeout=30)
        assert not at.exception, at.exception
        # Amber: on the ✨ confirm button's own tooltip.
        confirm = at.button(key="col_map_fix_duration_cell_confirm")
        assert "Values: 0.12 → 120 ms, 0.3 → 300 ms" in confirm.help
        # Confirmed: on the plain ✨'s tooltip, the one icon in the slot.
        confirm.click()
        at.run(timeout=30)
        assert not at.exception, at.exception
        flags = [str(m.value) for m in at.markdown if "sps-map-flag" in str(m.value)]
        assert any("0.12 → 120 ms" in flag for flag in flags), flags
        assert not any("sps-map-preview" in flag for flag in flags), flags
