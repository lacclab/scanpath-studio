"""Tests for data.py module."""

import warnings

import numpy as np
import pandas as pd
import pytest

from scanpath_studio.dataio import data as data_module
from scanpath_studio.dataio.data import (
    compute_canvas_size,
    compute_word_metrics,
    default_filters,
    filter_data,
    filter_raw_gaze,
    frame_fingerprint,
    normalize,
    pick_column,
    propose_fixation_schema,
    propose_raw_gaze_schema,
    propose_word_schema,
    trial_id_series,
    trial_mapping_columns,
    validate_fixation_schema,
    validate_raw_gaze_schema,
    validate_word_schema,
)
from scanpath_studio.dataio.data_fields import TableKind
from scanpath_studio.ui.mapping_ui import (
    BOX_FORMAT_EDGES,
    BOX_FORMAT_ORIGIN,
    _default_box_format,
)


class TestPickColumn:
    """Tests for pick_column function."""

    def test_pick_column_found(self):
        df = pd.DataFrame({"col1": [1, 2], "col2": [3, 4]})
        assert pick_column(df, ["col1", "col2"]) == "col1"
        assert pick_column(df, ["col2", "col1"]) == "col2"

    def test_pick_column_not_found(self):
        df = pd.DataFrame({"col1": [1, 2]})
        assert pick_column(df, ["col3", "col4"]) is None

    def test_pick_column_empty_candidates(self):
        df = pd.DataFrame({"col1": [1, 2]})
        assert pick_column(df, []) is None

    def test_pick_column_case_insensitive(self):
        df = pd.DataFrame({"Participant_ID": ["p1"], "IA_LEFT": [1]})
        assert pick_column(df, ["participant_id"]) == "Participant_ID"
        assert pick_column(df, ["ia_left"]) == "IA_LEFT"

    def test_pick_column_separator_insensitive(self):
        df = pd.DataFrame({"participant id": ["p1"], "Word-Id": [1]})
        assert pick_column(df, ["participant_id"]) == "participant id"
        assert pick_column(df, ["word_id"]) == "Word-Id"

    def test_pick_column_priority_order_preserved(self):
        # The first candidate that matches anything wins, even case-insensitively.
        df = pd.DataFrame({"X": [1], "left": [2]})
        assert pick_column(df, ["x", "left"]) == "X"
        assert pick_column(df, ["left", "x"]) == "left"

    def test_pick_column_leftmost_duplicate_wins(self):
        # Two columns folding to the same key — the leftmost original wins.
        df = pd.DataFrame({"IA_LEFT": [1], "ia_left": [2]})
        assert pick_column(df, ["ia_left"]) == "IA_LEFT"


class TestPickColumnPrefixSuffixSecondPass:
    """`pick_column`'s second pass: a vendor prefix or suffix on a
    known name (`AOI_LEFT`, `LEFT_px`) is caught by matching whole,
    separator-split tokens — but only when exactly one column survives it
    across the whole candidate list. Two or more survivors is ambiguity and
    falls back to `None`, same as no match at all."""

    def test_prefixed_column_is_matched(self):
        df = pd.DataFrame({"AOI_LEFT": [1], "other": [2]})
        assert pick_column(df, ["left"]) == "AOI_LEFT"

    def test_suffixed_column_is_matched(self):
        df = pd.DataFrame({"LEFT_px": [1], "other": [2]})
        assert pick_column(df, ["left"]) == "LEFT_px"

    def test_exact_pass_wins_before_the_second_pass_is_even_tried(self):
        # A literal "left" column wins outright; AOI_LEFT is never considered.
        df = pd.DataFrame({"left": [1], "AOI_LEFT": [2]})
        assert pick_column(df, ["left"]) == "left"

    def test_ambiguous_shared_token_falls_back_to_none(self):
        # Both columns contain the whole token "left" — ambiguity, not a guess.
        df = pd.DataFrame({"top_left_x": [1], "top_left_y": [2]})
        assert pick_column(df, ["left"]) is None

    def test_ambiguous_single_letter_token_falls_back_to_none(self):
        # Both contain the whole token "x" — same ambiguity, different shape.
        df = pd.DataFrame({"max_x": [1], "fix_x": [2]})
        assert pick_column(df, ["x"]) is None

    def test_unique_survivor_among_similar_names_still_wins(self):
        # Only one column carries the token "x" this time — no ambiguity.
        df = pd.DataFrame({"fix_x": [1], "other": [2]})
        assert pick_column(df, ["x"]) == "fix_x"

    def test_whole_token_match_not_substring(self):
        # "top" must never match inside "stop_time" — whole tokens only.
        df = pd.DataFrame({"stop_time": [1]})
        assert pick_column(df, ["top"]) is None

    def test_whole_token_match_not_substring_for_short_candidates(self):
        # "id" must never match inside "guid".
        df = pd.DataFrame({"guid": [1]})
        assert pick_column(df, ["id"]) is None

    def test_second_pass_checks_every_candidate_in_the_list(self):
        df = pd.DataFrame({"AOI_RIGHT": [1], "other": [2]})
        assert pick_column(df, ["IA_RIGHT", "right", "end_x"]) == "AOI_RIGHT"

    def test_survivors_are_scoped_to_one_candidate_list_at_a_time(self):
        df = pd.DataFrame({"AOI_LEFT": [1], "AOI_RIGHT": [2]})
        assert pick_column(df, ["left"]) == "AOI_LEFT"
        assert pick_column(df, ["right"]) == "AOI_RIGHT"

    def test_a_word_id_candidate_stays_safe_next_to_aoi_edge_columns(self):
        # "aoi" is itself a literal Word ID candidate (some exports
        # call an interest-area index column "aoi"). With all four AOI edge
        # columns present, "aoi" is a token on every one of them — ambiguous,
        # so a missing word-id column correctly falls to manual mapping
        # instead of silently grabbing one of the edges.
        df = pd.DataFrame(
            {"AOI_LEFT": [1], "AOI_RIGHT": [2], "AOI_TOP": [3], "AOI_BOTTOM": [4]}
        )
        assert pick_column(df, ["word_id", "IA_ID", "aoi"]) is None

    def test_aoi_id_beside_the_aoi_edges_is_the_word_id(self):
        """All five columns carry the token ``aoi``, but only
        ``AOI_ID`` is spelled entirely in the word-id list's own words."""
        df = pd.DataFrame(
            {
                c: [1]
                for c in (
                    "participant_id",
                    "trial_id",
                    "AOI_ID",
                    "AOI_LABEL",
                    "AOI_LEFT",
                    "AOI_RIGHT",
                    "AOI_TOP",
                    "AOI_BOTTOM",
                )
            }
        )
        schema = propose_word_schema(df)
        assert schema["word_id"] == "AOI_ID"
        assert schema["text"] == "AOI_LABEL"
        assert (schema["left"], schema["bottom"]) == ("AOI_LEFT", "AOI_BOTTOM")

    def test_the_narrowing_still_needs_exactly_one_column(self):
        # Two columns spelled in the list's words stay ambiguous.
        df = pd.DataFrame({"AOI_ID": [1], "WORD_AOI_ID": [2], "AOI_LEFT": [3]})
        assert pick_column(df, ["word_id", "IA_ID", "aoi"]) is None


class TestTextColumnIsNotABoxField:
    """OneStop's IA report carries ``TOP_LEFT``, the box corner as the text
    ``(368,186)``, beside the ``IA_*`` edges. Its tokens ``top`` + ``left`` must
    not make it the x and the y proposal, or every load warns that none of its
    values are numbers."""

    @staticmethod
    def _onestop_like() -> pd.DataFrame:
        return pd.DataFrame(
            {
                "participant_id": ["p1", "p1"],
                "TRIAL_INDEX": [1, 1],
                "IA_ID": [1, 2],
                "IA_LABEL": ["The", "cat"],
                "IA_LEFT": [368.0, 420.0],
                "IA_RIGHT": [420.0, 470.0],
                "IA_TOP": [186.0, 186.0],
                "IA_BOTTOM": [230.0, 230.0],
                "TOP_LEFT": ["(368,186)", "(420, 186)"],
            }
        )

    def test_the_tuple_column_is_not_proposed_for_x_or_y(self):
        schema = propose_word_schema(self._onestop_like())
        assert "TOP_LEFT" not in schema.values()
        assert (schema["left"], schema["right"], schema["top"], schema["bottom"]) == (
            "IA_LEFT",
            "IA_RIGHT",
            "IA_TOP",
            "IA_BOTTOM",
        )

    def test_the_load_warns_about_nothing(self):
        words = self._onestop_like()
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            out = normalize(TableKind.WORDS, words, propose_word_schema(words)).frame
        assert out["x"].tolist() == [368.0, 420.0]
        assert out["width"].tolist() == [52.0, 50.0]

    def test_a_header_only_frame_still_proposes_by_name(self):
        # The mapping screen proposes from a header; there are no cells to read.
        schema = propose_word_schema(pd.DataFrame(columns=["box_x", "box_y"]))
        assert (schema["x"], schema["y"]) == ("box_x", "box_y")

    def test_a_numeric_column_with_a_few_bad_cells_is_still_proposed(self):
        # Mostly numbers: still the x column, and its bad cells get reported.
        df = pd.DataFrame({"x": ["1", "2", "oops"], "y": [1, 2, 3]})
        assert propose_word_schema(df)["x"] == "x"


class TestBoxEdgesResolveAsOneSet:
    """The four edges are picked as a set sharing one affix, so an AOI
    table carrying two box encodings still auto-fills instead of every edge
    being ambiguous."""

    def test_two_edge_sets_pick_the_last_in_the_header(self):
        # The shape of a real AOI export: aoi_left … (plus aoi_width /
        # aoi_height) with LEFT_px … appended after it.
        df = pd.DataFrame(
            {
                c: [1]
                for c in (
                    "word",
                    "aoi_bottom",
                    "aoi_height",
                    "aoi_left",
                    "aoi_right",
                    "aoi_top",
                    "aoi_width",
                    "BOTTOM_px",
                    "LEFT_px",
                    "RIGHT_px",
                    "TOP_px",
                )
            }
        )
        schema = propose_word_schema(df)
        assert [schema[e] for e in ("left", "right", "top", "bottom")] == [
            "LEFT_px",
            "RIGHT_px",
            "TOP_px",
            "BOTTOM_px",
        ]
        # Origin + size follow the same set — no `*_px` size columns, so none,
        # rather than aoi_width from the other box.
        assert (schema["x"], schema["y"]) == ("LEFT_px", "TOP_px")
        assert schema["width"] is None and schema["height"] is None

    def test_the_chosen_sets_size_columns_come_with_it(self):
        df = pd.DataFrame(
            {
                c: [1]
                for c in (
                    "LEFT_px",
                    "RIGHT_px",
                    "TOP_px",
                    "BOTTOM_px",
                    "aoi_left",
                    "aoi_right",
                    "aoi_top",
                    "aoi_bottom",
                    "aoi_width",
                    "aoi_height",
                )
            }
        )
        schema = propose_word_schema(df)
        assert schema["left"] == "aoi_left"
        assert (schema["width"], schema["height"]) == ("aoi_width", "aoi_height")

    def test_camel_case_edges_are_auto_detected(self):
        df = pd.DataFrame(
            {c: [1] for c in ("Word", "BoxLeft", "BoxRight", "BoxTop", "BoxBottom")}
        )
        schema = propose_word_schema(df)
        assert [schema[e] for e in ("left", "right", "top", "bottom")] == [
            "BoxLeft",
            "BoxRight",
            "BoxTop",
            "BoxBottom",
        ]

    def test_an_incomplete_set_is_not_guessed(self):
        # Two lefts and nothing else of either set: still ambiguous.
        df = pd.DataFrame({c: [1] for c in ("LEFT_px", "aoi_left", "aoi_right")})
        assert propose_word_schema(df)["left"] is None

    def test_exact_edges_keep_winning(self):
        df = pd.DataFrame(
            {
                c: [1]
                for c in (
                    "IA_LEFT",
                    "IA_RIGHT",
                    "IA_TOP",
                    "IA_BOTTOM",
                    "aoi_left",
                    "aoi_right",
                    "aoi_top",
                    "aoi_bottom",
                )
            }
        )
        assert propose_word_schema(df)["left"] == "IA_LEFT"


class TestProposeWordSchemaMatching:
    """propose_word_schema resolves real-world column-name variants."""

    def test_mixed_case_and_separators(self):
        df = pd.DataFrame(
            {
                "Participant ID": ["p1"],
                "TRIAL-ID": ["t1"],
                "Ia Id": [1],
                "IA Left": [100],
                "IA Right": [150],
                "IA Top": [50],
                "IA Bottom": [100],
            }
        )
        schema = propose_word_schema(df)
        assert schema["participant"] == "Participant ID"
        assert schema["trial"] == "TRIAL-ID"
        assert schema["word_id"] == "Ia Id"
        assert schema["left"] == "IA Left"
        assert schema["right"] == "IA Right"
        assert schema["top"] == "IA Top"
        assert schema["bottom"] == "IA Bottom"

    def test_aoi_prefixed_edges_are_auto_detected(self):
        # The second pass: a vendor's AOI_LEFT/RIGHT/TOP/BOTTOM naming
        # reaches the same fields IA_LEFT etc. do, without the manual
        # column-mapping step.
        df = pd.DataFrame(
            {
                "participant_id": ["p1"],
                "trial_id": ["t1"],
                "AOI_LEFT": [100],
                "AOI_RIGHT": [150],
                "AOI_TOP": [50],
                "AOI_BOTTOM": [100],
            }
        )
        schema = propose_word_schema(df)
        assert schema["left"] == "AOI_LEFT"
        assert schema["right"] == "AOI_RIGHT"
        assert schema["top"] == "AOI_TOP"
        assert schema["bottom"] == "AOI_BOTTOM"

    def test_unit_suffixed_edges_are_auto_detected(self):
        # A different shape of the same problem: a bare unit suffix rather
        # than a vendor prefix.
        df = pd.DataFrame(
            {
                "participant_id": ["p1"],
                "trial_id": ["t1"],
                "LEFT_px": [100],
                "RIGHT_px": [150],
                "TOP_px": [50],
                "BOTTOM_px": [100],
            }
        )
        schema = propose_word_schema(df)
        assert schema["left"] == "LEFT_px"
        assert schema["right"] == "RIGHT_px"
        assert schema["top"] == "TOP_px"
        assert schema["bottom"] == "BOTTOM_px"


@pytest.mark.parametrize(
    ("columns", "proposed"),
    [
        (["TRIAL_START_TIME"], None),
        (["IP_START_TIME"], None),
        (["TrialStart"], None),
        (["trial_onset"], None),
        (["NEXT_SAC_START_TIME"], None),
        (["TRIAL_START_TIME", "PREVIOUS_SAC_START_TIME"], None),
        (["trial_start_ms", "start_x"], None),
        (["IP_START_TIME", "stimulus_start"], None),
        (["TRIAL_START_TIME", "fix_start"], "fix_start"),
        (["fix_start_trial"], "fix_start_trial"),
        (["TRIAL_START_TIME", "CURRENT_FIX_START"], "CURRENT_FIX_START"),
    ],
)
def test_the_start_of_something_else_is_not_a_fixation_start_time(columns, proposed):
    """Every fixation of a trial shares its start, so the replay would show
    them all at once; a saccade's start is near the fixation's end."""
    frame = pd.DataFrame({"x": [1.0], "y": [2.0], **{c: [5] for c in columns}})
    assert propose_fixation_schema(frame)["timestamp"] == proposed


class TestProposeFixSchemaMatching:
    """propose_fixation_schema resolves EyeGenBench's harmonized column names.

    The Fixation ID and Word ID candidates list `fix_index` / `ia_index`, and
    the Participant ID candidates list `unique_participant_id`, so
    the app's auto-detect path finds all three on an EyeGenBench table; without
    them it would silently drop them.
    """

    def test_eyegenbench_columns_resolve_participant_fixation_id_and_word_id(self):
        df = pd.DataFrame(
            {
                "unique_participant_id": ["r1", "r1"],
                "unique_paragraph_id": ["p1", "p1"],
                "fix_duration": [200, 180],
                "x": [35.0, 95.0],
                "y": [30.0, 30.0],
                "fix_index": [0, 1],
                "ia_index": [0, 1],
            }
        )
        schema = propose_fixation_schema(df)
        assert schema["participant"] == "unique_participant_id"
        assert schema["fixation_id"] == "fix_index"
        assert schema["word_id"] == "ia_index"

    def test_unique_participant_id_outranks_recording_session_label(self):
        # Provo carries both columns (a coincidental parallel id);
        # `unique_participant_id` is EyeGenBench's own reader id, and it must
        # win regardless of which column exists in a given corpus. Pin the
        # *priority*, not just presence of either alone.
        df = pd.DataFrame(
            {
                "unique_participant_id": ["r1", "r1"],
                "RECORDING_SESSION_LABEL": ["session_9", "session_9"],
                "unique_paragraph_id": ["p1", "p1"],
                "fix_duration": [200, 180],
                "x": [35.0, 95.0],
                "y": [30.0, 30.0],
            }
        )
        schema = propose_fixation_schema(df)
        assert schema["participant"] == "unique_participant_id"


class TestDefaultBoxFormat:
    """_default_box_format picks the encoding auto-detect actually found."""

    def test_edges_when_edges_detected(self):
        proposed = {
            "left": "IA_LEFT",
            "right": "IA_RIGHT",
            "top": "IA_TOP",
            "bottom": "IA_BOTTOM",
            "x": None,
            "y": None,
            "width": None,
            "height": None,
        }
        assert _default_box_format(proposed) == BOX_FORMAT_EDGES

    def test_origin_when_origin_detected(self):
        proposed = {
            "left": None,
            "right": None,
            "top": None,
            "bottom": None,
            "x": "x",
            "y": "y",
            "width": "width",
            "height": "height",
        }
        assert _default_box_format(proposed) == BOX_FORMAT_ORIGIN

    def test_defaults_to_edges_when_nothing_detected(self):
        assert _default_box_format({}) == BOX_FORMAT_EDGES


class TestAutoDetectedWordSchema:
    """The Words mapping `propose_word_schema` detects, as `validate_word_schema`
    judges it."""

    def test_a_complete_table_maps_every_required_field(self):
        df = pd.DataFrame(
            {
                "participant_id": ["p1"],
                "trial_id": ["t1"],
                "IA_ID": [1],
                "IA_LEFT": [100],
                "IA_RIGHT": [150],
                "IA_TOP": [50],
                "IA_BOTTOM": [100],
                "IA_LABEL": ["word"],
            }
        )
        schema = propose_word_schema(df)
        assert not validate_word_schema(schema)
        assert schema["participant"] == "participant_id"
        assert schema["trial"] == "trial_id"
        assert schema["word_id"] == "IA_ID"
        assert schema["left"] == "IA_LEFT"

    def test_missing_required_fields_are_reported(self):
        df = pd.DataFrame({"col1": [1]})
        assert validate_word_schema(propose_word_schema(df))

    def test_missing_coordinates_are_reported(self):
        df = pd.DataFrame(
            {
                "participant_id": ["p1"],
                "trial_id": ["t1"],
                "IA_ID": [1],
            }
        )
        assert validate_word_schema(propose_word_schema(df))


class TestAutoDetectedFixSchema:
    """The fixations mapping `propose_fixation_schema` detects, as
    `validate_fixation_schema` judges it."""

    def test_a_complete_table_maps_every_required_field(self):
        df = pd.DataFrame(
            {
                "participant_id": ["p1"],
                "trial_id": ["t1"],
                "CURRENT_FIX_X": [100],
                "CURRENT_FIX_Y": [200],
                "CURRENT_FIX_DURATION": [250],
            }
        )
        schema = propose_fixation_schema(df)
        assert not validate_fixation_schema(schema)
        assert schema["participant"] == "participant_id"
        assert schema["x"] == "CURRENT_FIX_X"
        assert schema["y"] == "CURRENT_FIX_Y"
        assert schema["duration"] == "CURRENT_FIX_DURATION"

    def test_missing_required_fields_are_reported(self):
        df = pd.DataFrame({"col1": [1]})
        assert validate_fixation_schema(propose_fixation_schema(df))


class TestAutoDetectedRawGazeSchema:
    """The raw gaze mapping `propose_raw_gaze_schema` detects, as
    `validate_raw_gaze_schema` judges it."""

    def test_a_complete_table_maps_every_required_field(self):
        df = pd.DataFrame(
            {
                "participant_id": ["p1"],
                "trial_id": ["t1"],
                "x": [100],
                "y": [200],
                "timestamp": [0],
            }
        )
        schema = propose_raw_gaze_schema(df)
        assert not validate_raw_gaze_schema(schema)
        assert schema["participant"] == "participant_id"
        assert schema["trial"] == "trial_id"
        assert schema["x"] == "x"
        assert schema["y"] == "y"

    def test_missing_required_fields_are_reported(self):
        df = pd.DataFrame({"col1": [1]})
        assert validate_raw_gaze_schema(propose_raw_gaze_schema(df))


class TestNormalizeWords:
    """Tests for normalizing a words table."""

    def test_normalize_words_with_box_coordinates(self):
        df = pd.DataFrame(
            {
                "participant_id": ["p1", "p1"],
                "trial_id": ["t1", "t1"],
                "IA_ID": [1, 2],
                "IA_LEFT": [100, 200],
                "IA_RIGHT": [150, 250],
                "IA_TOP": [50, 50],
                "IA_BOTTOM": [100, 100],
                "IA_LABEL": ["word1", "word2"],
            }
        )
        schema = {
            "participant": "participant_id",
            "trial": "trial_id",
            "word_id": "IA_ID",
            "left": "IA_LEFT",
            "right": "IA_RIGHT",
            "top": "IA_TOP",
            "bottom": "IA_BOTTOM",
            "text": "IA_LABEL",
        }
        result = normalize(TableKind.WORDS, df, schema).frame
        assert "participant_id" in result.columns
        assert "trial_id" in result.columns
        assert "word_id" in result.columns
        assert "x" in result.columns
        assert "y" in result.columns
        assert "width" in result.columns
        assert "height" in result.columns
        assert result["x"].iloc[0] == 100
        assert result["width"].iloc[0] == 50

    def test_normalize_words_with_xywh_coordinates(self):
        df = pd.DataFrame(
            {
                "participant_id": ["p1"],
                "trial_id": ["t1"],
                "word_id": [1],
                "x": [100],
                "y": [50],
                "width": [50],
                "height": [50],
            }
        )
        schema = {
            "participant": "participant_id",
            "trial": "trial_id",
            "word_id": "word_id",
            "x": "x",
            "y": "y",
            "width": "width",
            "height": "height",
        }
        result = normalize(TableKind.WORDS, df, schema).frame
        assert result["x"].iloc[0] == 100
        assert result["width"].iloc[0] == 50

    def test_sentence_direction_and_preaggregated_new_measures_survive(self):
        df = pd.DataFrame(
            {
                "participant_id": ["p1"],
                "trial_id": ["t1"],
                "word_id": [1],
                "x": [100],
                "y": [50],
                "width": [50],
                "height": [20],
                "text": ["שלום"],
                "sentence_id": [7],
                "right_to_left": [1],
                "IA_SECOND_RUN_DWELL_TIME": [321],
                "IA_REGRESSION_IN_COUNT": [4],
            }
        )
        schema = {
            "participant": "participant_id",
            "trial": "trial_id",
            "word_id": "word_id",
            "x": "x",
            "y": "y",
            "width": "width",
            "height": "height",
            "text": "text",
        }
        result = normalize(TableKind.WORDS, df, schema).frame
        assert result.iloc[0]["sentence_id"] == 7
        assert bool(result.iloc[0]["right_to_left"])
        assert result.iloc[0]["second_pass_duration_ms"] == 321
        assert result.iloc[0]["regression_in_count"] == 4


class TestNormalizeFixations:
    """Tests for normalizing a fixations table."""

    def test_normalize_fixations_basic(self):
        df = pd.DataFrame(
            {
                "participant_id": ["p1", "p1"],
                "trial_id": ["t1", "t1"],
                "CURRENT_FIX_X": [100, 200],
                "CURRENT_FIX_Y": [150, 250],
                "CURRENT_FIX_DURATION": [250, 300],
                "CURRENT_FIX_START": [0, 250],
            }
        )
        schema = {
            "participant": "participant_id",
            "trial": "trial_id",
            "x": "CURRENT_FIX_X",
            "y": "CURRENT_FIX_Y",
            "duration": "CURRENT_FIX_DURATION",
            "timestamp": "CURRENT_FIX_START",
        }
        result = normalize(TableKind.FIXATIONS, df, schema).frame
        assert "participant_id" in result.columns
        assert "trial_id" in result.columns
        assert "x" in result.columns
        assert "y" in result.columns
        assert "duration_ms" in result.columns
        assert "timestamp_ms" in result.columns
        assert "order_in_trial" in result.columns
        assert result["x"].iloc[0] == 100
        assert result["duration_ms"].iloc[0] == 250

    def test_normalize_fixations_without_timestamp(self):
        df = pd.DataFrame(
            {
                "participant_id": ["p1", "p1"],
                "trial_id": ["t1", "t1"],
                "CURRENT_FIX_X": [100, 200],
                "CURRENT_FIX_Y": [150, 250],
                "CURRENT_FIX_DURATION": [250, 300],
            }
        )
        schema = {
            "participant": "participant_id",
            "trial": "trial_id",
            "x": "CURRENT_FIX_X",
            "y": "CURRENT_FIX_Y",
            "duration": "CURRENT_FIX_DURATION",
        }
        result = normalize(TableKind.FIXATIONS, df, schema).frame
        assert "timestamp_ms" in result.columns
        # Should auto-generate timestamps
        assert result["timestamp_ms"].iloc[0] == 0
        assert result["timestamp_ms"].iloc[1] == 1

    def test_blink_alias_survives_as_canonical_boolean(self):
        df = pd.DataFrame(
            {
                "participant_id": ["p1", "p1"],
                "trial_id": ["t1", "t1"],
                "x": [100, 200],
                "y": [150, 250],
                "duration_ms": [250, 300],
                "BLINK": ["0", "1"],
            }
        )
        schema = {
            "participant": "participant_id",
            "trial": "trial_id",
            "x": "x",
            "y": "y",
            "duration": "duration_ms",
        }
        result = normalize(TableKind.FIXATIONS, df, schema).frame
        assert result["is_blink"].tolist() == [False, True]


class TestUnreadableNumbers:
    """A mapped numeric column that does not parse is never silent.

    A decimal-comma export (`117,7`) reads as all-NaN, and the fallbacks would
    then snap every fixation to its word's centre and make every duration 0 — a
    plausible figure, with nothing said.
    """

    SCHEMA = {
        "participant": "RECORDING_SESSION_LABEL",
        "trial": "TRIAL_INDEX",
        "x": "CURRENT_FIX_X",
        "y": "CURRENT_FIX_Y",
        "duration": "CURRENT_FIX_DURATION",
        "word_id": "CURRENT_FIX_INTEREST_AREA_ID",
    }

    def _fixations(self, x, duration):
        return pd.DataFrame(
            {
                "RECORDING_SESSION_LABEL": ["p1"] * len(x),
                "TRIAL_INDEX": [1] * len(x),
                "CURRENT_FIX_X": x,
                "CURRENT_FIX_Y": ["221,7"] * len(x),
                "CURRENT_FIX_DURATION": duration,
                "CURRENT_FIX_INTEREST_AREA_ID": ["1", "."] + ["2"] * (len(x) - 2),
            }
        )

    def test_a_decimal_comma_export_reads_as_numbers(self, tmp_path):
        path = tmp_path / "fix.tsv"
        self._fixations(["117,7", "171,7", "180"], ["187,5", "194", "201,5"]).to_csv(
            path, sep="\t", index=False
        )
        raw = data_module.read_table(path)
        with warnings.catch_warnings():
            warnings.simplefilter("error")  # converted, so nothing to report
            fixations = normalize(TableKind.FIXATIONS, raw, self.SCHEMA).frame
        assert fixations["x"].tolist() == [117.7, 171.7, 180.0]
        assert fixations["duration_ms"].tolist() == [187.5, 194.0, 201.5]

    def test_a_thousands_shaped_column_is_reported_not_guessed(self):
        raw = self._fixations(["1,204", "1,512", "2,105"], [200, 200, 200])
        issues = data_module.numeric_parse_issues(raw, self.SCHEMA, table="Fixations")
        assert len(issues) == 1
        assert "`CURRENT_FIX_X`" in issues[0]
        assert "thousands separator" in issues[0]
        with pytest.warns(UserWarning, match="CURRENT_FIX_X"):
            fixations = normalize(TableKind.FIXATIONS, raw, self.SCHEMA).frame
        assert fixations["x"].isna().all()

    def test_an_unreadable_duration_is_named_with_what_was_done(self):
        raw = self._fixations(["10", "20", "30"], ["200", "2OO", "n/a?"])
        issues = data_module.numeric_parse_issues(raw, self.SCHEMA, table="Fixations")
        assert issues == [
            "Fixations: **Duration (ms)** is mapped to `CURRENT_FIX_DURATION`, but "
            "2 of its 3 values aren't numbers (e.g. '2OO', 'n/a?'); those "
            "durations stay blank. Choose the column that holds "
            "fixation durations."
        ]

    def test_a_field_mapped_to_a_column_of_words_names_the_field(self):
        """Counted over every row, so unreadable + empty is what *Data checks*
        reports as missing after the load."""
        raw = self._fixations(["10", "20", "30", "40"], ["200", "200", "200", "200"])
        raw["CURRENT_FIX_INTEREST_AREA_LABEL"] = ["Robert", "stops", ".", "1998"]
        schema = {**self.SCHEMA, "duration": "CURRENT_FIX_INTEREST_AREA_LABEL"}
        (issue,) = data_module.numeric_parse_issues(raw, schema, table="Fixations")
        assert issue == (
            "Fixations: **Duration (ms)** is mapped to "
            "`CURRENT_FIX_INTEREST_AREA_LABEL`, but 2 of its 4 values aren't "
            "numbers (e.g. 'Robert', 'stops') and 1 is empty; those durations "
            "stay blank. Choose the column that holds fixation "
            "durations."
        )
        with pytest.warns(UserWarning, match="Choose the column"):
            fixations = normalize(TableKind.FIXATIONS, raw, schema).frame
        from scanpath_studio.dataio.data_health import check_data_health

        (found,) = [
            f
            for f in check_data_health(None, fixations)
            if f.check == "fixation_duration"
        ]
        assert (found.rows, found.total_rows) == (2 + 1, 4)

    def test_a_few_bad_cells_say_to_correct_them(self):
        raw = self._fixations(["10", "20", "30"], ["200", "180", "2OO"])
        (issue,) = data_module.numeric_parse_issues(raw, self.SCHEMA, table="F")
        assert "1 of its 3 values isn't a number" in issue
        assert issue.endswith(
            "If this is the right column, correct those cells in the file."
        )

    def test_the_mapping_form_note_only_for_a_wrong_column(self):
        frame = pd.DataFrame(
            {
                "words": ["Robert", "stops", "1998", "."],
                "mostly": ["200", "180", "2OO", "190"],
                "numbers": [1.0, 2.0, 3.0, 4.0],
            }
        )
        assert data_module.wrong_column_note(frame, "words", "duration") == (
            "2 of 4 values aren't numbers (e.g. 'Robert', 'stops'). Choose the "
            "column that holds fixation durations."
        )
        assert data_module.wrong_column_note(frame, "mostly", "duration") == ""
        assert data_module.wrong_column_note(frame, "numbers", "duration") == ""

    def test_a_column_is_read_once_for_the_note_and_the_warnings(self, monkeypatch):
        """The field note and the warnings above Add share one reading of a
        column per frame (`column_parse`, kept in `frame_cache`)."""
        raw = self._fixations(["10", "20", "30"], ["Robert", "stops", "wolf"])
        schema = {**self.SCHEMA}
        reads = []
        real = data_module._read_column
        monkeypatch.setattr(
            data_module, "_read_column", lambda v: reads.append(v.name) or real(v)
        )
        store: dict = {}
        monkeypatch.setattr(
            data_module,
            "frame_cache",
            lambda slot, key, build, keep=1: (
                store.setdefault(key, build()) if key not in store else store[key]
            ),
        )
        fingerprint = data_module.frame_fingerprint(raw)
        note = data_module.wrong_column_note(
            raw, "CURRENT_FIX_DURATION", "duration", fingerprint=fingerprint
        )
        assert note.startswith("3 of 3 values aren't numbers")
        issues = data_module.normalization_issues(
            raw, schema, table="Fixations", fixations=True, fingerprint=fingerprint
        )
        assert any("Duration (ms)" in line for line in issues)
        assert reads.count("CURRENT_FIX_DURATION") == 1
        assert reads.count("CURRENT_FIX_X") == 1

    def test_rows_without_an_id_are_not_counted(self):
        raw = self._fixations(["10", "20", "30"], ["Robert", "stops", "200"])
        raw.loc[2, "TRIAL_INDEX"] = None
        raw.loc[1, "CURRENT_FIX_DURATION"] = "200"
        issues = data_module.normalization_issues(
            raw, self.SCHEMA, table="Fixations", fixations=True
        )
        (line,) = [i for i in issues if "Duration (ms)" in i]
        assert "1 of its 2 values isn't a number (e.g. 'Robert')" in line

    def test_the_field_names_match_the_mapping_form(self):
        from scanpath_studio.dataio.data_fields import FIELDS, TableKind
        from scanpath_studio.ui.mapping_ui import (
            _BOX_SUBFIELDS,
            FIX_FIELD_SPECS,
            WORD_FIELD_SPECS,
        )

        labels = {
            "fixations": {s["key"]: s["label"] for s in FIX_FIELD_SPECS},
            "words": {
                **{s["key"]: s["label"] for s in WORD_FIELD_SPECS},
                **{
                    k: label
                    for fields in _BOX_SUBFIELDS.values()
                    for k, label in fields
                },
            },
        }
        named = 0
        for table in (TableKind.FIXATIONS, TableKind.WORDS):
            for field in FIELDS[table]:
                fixations = table is TableKind.FIXATIONS
                name, holds = data_module._field_text(field.key, fixations=fixations)
                if field.holds:
                    assert (labels[table][field.key], field.holds) == (name, holds)
                    named += 1
                else:
                    assert (name, holds) == (field.key, "")
        assert named == 24

    def test_values_that_cannot_be_right_are_said_at_import(self):
        raw = self._fixations(
            [np.nan, "1e309", "-1", "100", "100"],
            ["200", "-50", "0", "200", "99999999999999999999"],
        )
        raw["CURRENT_FIX_Y"] = ["100", "100", "-1e300", "100", "100"]
        raw["CURRENT_FIX_INTEREST_AREA_ID"] = "1"
        issues = data_module.value_range_issues(raw, self.SCHEMA, table="Fixations")
        assert issues == [
            "Fixations: **Duration (ms)** (`CURRENT_FIX_DURATION`): 1 value is "
            "negative and 1 is longer than an hour (e.g. -50, 1e+20). They are "
            "kept as they are, and they distort reading-time sums and marker "
            "sizes. Check the column and its unit.",
            "Fixations: **X coordinate** (`CURRENT_FIX_X`): 1 value is infinite "
            "and 1 is empty (e.g. inf). A word ID can supply the missing coordinate "
            "from its word box. Fixations still missing a coordinate are left off the plot.",
            "Fixations: **Y coordinate** (`CURRENT_FIX_Y`): 1 value is too far "
            "off the screen to draw (e.g. -1e+300). Those fixations are left off "
            "the plot.",
        ]
        with pytest.warns(UserWarning, match="longer than an hour"):
            normalize(TableKind.FIXATIONS, raw, self.SCHEMA).frame

    def test_sound_values_raise_no_range_warning(self):
        raw = self._fixations(["10", "20", "30"], ["200", "180", "0"])
        assert data_module.value_range_issues(raw, self.SCHEMA, table="F") == []

    def test_the_eyelink_missing_marker_is_not_an_issue(self):
        """`.` is EyeLink's "no value" — the word-id column above carries one."""
        raw = self._fixations(["10", "20", "30"], [200, 200, 200])
        assert data_module.numeric_parse_issues(raw, self.SCHEMA, table="F") == []


class TestTextWordIds:
    """Text Word IDs (`w1`, `w2`) are keys, matched across the two tables by
    their text; a missing id is no key — pandas joins NaN to NaN, so without a
    guard every coordinate-less fixation would be placed on the first word's
    box. `tests/test_text_word_ids.py` covers the keys in depth."""

    WORD_SCHEMA = {
        "participant": "participant",
        "trial": "trial",
        "text_id": None,
        "word_id": "id",
        "text": "text",
        "line": None,
        "x": "x",
        "y": "y",
        "width": "width",
        "height": "height",
    }
    FIX_SCHEMA = {
        "participant": "participant",
        "trial": "trial",
        "text_id": None,
        "word_id": "id",
        "duration": "duration",
        "x": None,
        "y": None,
        "timestamp": None,
        "fixation_id": None,
    }

    @staticmethod
    def _words(ids=("w1", "w2")):
        return pd.DataFrame(
            {
                "participant": ["r", "r"],
                "trial": ["one", "one"],
                "id": list(ids),
                "text": ["Hello", "world"],
                "x": [0, 100],
                "y": [0, 0],
                "width": [50, 50],
                "height": [20, 20],
            }
        )

    @staticmethod
    def _fixations(ids=("w1", "w2"), **extra):
        return pd.DataFrame(
            {
                "participant": ["r", "r"],
                "trial": ["one", "one"],
                "id": list(ids),
                "duration": [100, 200],
                **extra,
            }
        )

    def _load(self, words, fixations, **fixation_schema):
        from scanpath_studio import api

        return api.load_scanpath_data(
            words,
            fixations,
            word_schema=self.WORD_SCHEMA,
            fixation_schema={**self.FIX_SCHEMA, **fixation_schema},
            names="canonical",
        )

    def test_text_ids_with_no_xy_place_each_fixation_on_its_word(self):
        with warnings.catch_warnings():
            warnings.simplefilter("error")  # text ids are not unreadable numbers
            words, fixations = self._load(self._words(), self._fixations())
        assert words["word_id"].tolist() == [1.0, 2.0]
        assert fixations["word_id"].tolist() == [1.0, 2.0]
        assert fixations["x"].tolist() == [25.0, 125.0]

    def test_text_ids_against_numbers_with_no_xy_are_refused(self):
        """A text id never names a numbered word: placed by guess, both
        fixations would land somewhere they were never recorded."""
        with pytest.raises(data_module.UnplacedFixationsError) as raised:
            self._load(self._words(ids=(1, 2)), self._fixations())
        message = str(raised.value)
        assert message.startswith(
            "Fixations: the Word IDs are text (e.g. 'w1', 'w2'), but the Words "
            "table's are numbers"
        )
        assert "Map the fixations' X and Y" in message
        assert isinstance(raised.value, ValueError)  # for API callers

    def test_a_missing_word_id_matches_no_box(self):
        words = normalize(
            TableKind.WORDS, self._words(ids=(0, np.nan)), self.WORD_SCHEMA
        ).frame
        fixations = normalize(
            TableKind.FIXATIONS, self._fixations(ids=(np.nan, 0)), self.FIX_SCHEMA
        ).frame
        filled = data_module.fill_fixation_xy_from_words(fixations, words)
        assert filled["x"].isna().tolist() == [True, False]
        assert filled["x"].iloc[1] == 25.0

    @pytest.mark.parametrize(
        "dtype", ["int64", "Int64", "uint8", "int64[pyarrow]", "float32", "bool"]
    )
    def test_box_center_fills_only_the_unmapped_axis(self, dtype):
        """Y is recorded. Only X needs the center of its word box."""
        boxes = self._words(ids=(0, 1)).assign(width=[50.2, 50.2], height=[20.2, 20.2])
        recorded = self._fixations(ids=(0, 1)).assign(fy=pd.array([1, 0], dtype=dtype))
        words = normalize(TableKind.WORDS, boxes, self.WORD_SCHEMA).frame
        fixations = normalize(
            TableKind.FIXATIONS, recorded, {**self.FIX_SCHEMA, "y": "fy"}
        ).frame
        _, placed, _, rewrites = data_module.harmonize_frames_reporting(
            words, fixations
        )
        assert placed["x"].tolist() == pytest.approx([25.1, 125.1])
        assert placed["y"].tolist() == pytest.approx([1.0, 0.0])
        assert {(table, column) for table, column, _ in rewrites} == {
            ("fixations", "x")
        }
        recorded = data_module.shareable_frame(placed, table="fixations")
        assert recorded["x"].isna().all()
        assert recorded["y"].tolist() == [1.0, 0.0]

    def test_an_axis_left_unfilled_keeps_its_type(self):
        """Blank X only where there is no Word ID: nothing is placed, so the
        recorded Y comes back as it was read."""
        words = normalize(
            TableKind.WORDS, self._words(ids=(0, 1)), self.WORD_SCHEMA
        ).frame
        fixations = normalize(
            TableKind.FIXATIONS, self._fixations(ids=(np.nan, np.nan)), self.FIX_SCHEMA
        ).frame.assign(y=pd.array([7, 9], dtype="int64"))
        kept = data_module.fill_fixation_xy_from_words(fixations, words)
        assert kept is fixations

    def test_a_few_unreadable_ids_leave_only_those_fixations_off(self):
        with pytest.warns(UserWarning, match="left off the plot"):
            _, fixations = self._load(
                self._words(ids=(1, 2)), self._fixations(ids=("w1", "2"))
            )
        assert fixations["x"].isna().tolist() == [True, False]
        assert fixations["x"].iloc[1] == 125.0

    def test_mapped_xy_keep_their_positions_beside_text_ids(self):
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            _, fixations = self._load(
                self._words(),
                self._fixations(fx=[10.0, 110.0], fy=[5.0, 5.0]),
                x="fx",
                y="fy",
            )
        assert fixations["x"].tolist() == [10.0, 110.0]
        assert fixations["word_id"].tolist() == [1.0, 2.0]

    def test_an_edit_that_leaves_only_text_ids_is_refused(self):
        """✏️ Edit dataset re-normalizes the stored frame and harmonizes it with
        the stored words: a Word ID moved onto a kept text column, with X and Y
        cleared, names none of the stored words' numbers."""
        words = normalize(
            TableKind.WORDS, self._words(ids=(1, 2)), self.WORD_SCHEMA
        ).frame
        stored = normalize(
            TableKind.FIXATIONS,
            self._fixations(ids=(1, 2), label=["w1", "w2"], fx=[1.0, 2.0], fy=[0, 0]),
            {**self.FIX_SCHEMA, "x": "fx", "y": "fy"},
            keep_columns={"label"},
        ).frame
        remap = {
            "participant": "participant_id",
            "trial": "trial_id",
            "word_id": "label",
            "duration": "duration_ms",
        }
        remapped = data_module.remap_normalized_frame(
            stored, remap, kind="fixations"
        ).frame
        with pytest.raises(data_module.UnplacedFixationsError, match="are text"):
            data_module.harmonize_frames(words, remapped)

    def test_the_cli_says_it_in_its_own_terms(self):
        from scanpath_studio.cli import _COMPARE_SCHEMA_FLAGS, _load_error_message

        words = normalize(
            TableKind.WORDS, self._words(ids=(1, 2)), self.WORD_SCHEMA
        ).frame
        fixations = normalize(
            TableKind.FIXATIONS, self._fixations(), self.FIX_SCHEMA
        ).frame
        exc = data_module.UnplacedFixationsError(
            data_module.unplaced_fixations_issue(words, fixations)
        )
        said = _load_error_message(exc)
        assert "`" not in said
        assert "the Word IDs are text (e.g. 'w1', 'w2')" in said
        assert "--fixation-schema" in said
        # Scanpath B's tables name B's own flag.
        said_b = _load_error_message(exc, schema_flags=_COMPARE_SCHEMA_FLAGS)
        assert "--compare-fixation-schema" in said_b
        assert " --fixation-schema" not in said_b

    def test_snapping_skips_a_box_with_no_id(self):
        """Looking boxes up by id through `Series.map` matches a NaN key to a
        NaN id too, so the snap to line skips id-less boxes: a fixation on no
        word takes the line nearest its y, never the line of the box with no
        id."""
        from scanpath_studio.figures import plots

        # The id-less box is on the lower line (y 100), word 1 on the upper (0).
        words = normalize(
            TableKind.WORDS,
            self._words(ids=(np.nan, 1)).assign(y=[100, 0]),
            self.WORD_SCHEMA,
        ).frame
        fixations = pd.DataFrame(
            {"x": [300.0, 110.0], "y": [40.0, 5.0], "word_id": [np.nan, 1.0]}
        )
        snapped = plots._snap_fixations_to_lines(fixations, words, "y")
        assert snapped["x"].tolist() == [300.0, 110.0]
        # Both on the upper line's top edge: the first by nearness, the second
        # by its word.
        assert snapped["y"].tolist() == [0.0, 0.0]


class TestRowsWithoutIdentity:
    """A blank row does not make a dataset impossible to add.

    Excel leaves a `,,,,` line at the end of a saved sheet; its NaN trial id
    must not reach `_disambiguate_repeated_readings`' integer cast.
    """

    SCHEMA = {
        "participant": "RECORDING_SESSION_LABEL",
        "trial": "unique_paragraph_id",
        "x": "CURRENT_FIX_X",
        "y": "CURRENT_FIX_Y",
        "duration": "CURRENT_FIX_DURATION",
    }

    def _csv(self, tmp_path, lines):
        path = tmp_path / "fix.csv"
        header = (
            "RECORDING_SESSION_LABEL,unique_paragraph_id,TRIAL_INDEX,"
            "CURRENT_FIX_X,CURRENT_FIX_Y,CURRENT_FIX_DURATION"
        )
        path.write_text("\n".join([header, *lines]) + "\n")
        return data_module.read_table(path)

    def test_a_trailing_blank_row_is_dropped_quietly(self, tmp_path):
        raw = self._csv(tmp_path, ["p1,t1,1,10,20,200", "p1,t1,1,30,20,180", ",,,,,"])
        with warnings.catch_warnings():
            warnings.simplefilter("error")  # a blank row is not data
            fixations = normalize(TableKind.FIXATIONS, raw, self.SCHEMA).frame
        assert len(fixations) == 2
        assert fixations["trial_id"].tolist() == ["t1", "t1"]

    def test_a_row_with_data_but_no_trial_is_left_out_and_said(self, tmp_path):
        raw = self._csv(tmp_path, ["p1,t1,1,10,20,200", "p1,,1,30,20,180"])
        issues = data_module.identity_issues(raw, self.SCHEMA, table="Fixations")
        assert issues == [
            "Fixations: 1 row has no value in `unique_paragraph_id`, so it "
            "belongs to no trial and was left out."
        ]
        with pytest.warns(UserWarning, match="unique_paragraph_id"):
            fixations = normalize(TableKind.FIXATIONS, raw, self.SCHEMA).frame
        assert len(fixations) == 1

    def test_a_reading_with_no_trial_index_keeps_its_id(self, tmp_path):
        raw = self._csv(tmp_path, ["p1,t1,1,10,20,200", "p1,t1,,30,20,180"])
        fixations = normalize(TableKind.FIXATIONS, raw, self.SCHEMA).frame
        assert set(fixations["trial_id"]) == {"t1"}

    def test_a_composite_trial_id_with_a_missing_part_is_left_out(self, tmp_path):
        raw = self._csv(tmp_path, ["p1,t1,1,10,20,200", "p1,t1,,30,20,180"])
        schema = {**self.SCHEMA, "trial": ["unique_paragraph_id", "TRIAL_INDEX"]}
        with pytest.warns(UserWarning, match="TRIAL_INDEX"):
            fixations = normalize(TableKind.FIXATIONS, raw, schema).frame
        assert fixations["trial_id"].tolist() == ["t1_1"]


class TestOpaqueAndBlankIds:
    """Ids are opaque within a column, and an id that is
    only whitespace is missing — never a trial named ``""``."""

    SCHEMA = {
        "participant": "reader",
        "trial": "trial",
        "x": "x",
        "y": "y",
        "duration": "duration",
    }

    @staticmethod
    def _raw(readers, trials):
        n = len(readers)
        return pd.DataFrame(
            {
                "reader": readers,
                "trial": trials,
                "x": [10.0] * n,
                "y": [20.0] * n,
                "duration": [200.0] * n,
            }
        )

    def test_one_and_one_point_zero_as_text_stay_two_readers(self):
        fixations = normalize(
            TableKind.FIXATIONS, self._raw(["1", "1.0"], ["reading"] * 2), self.SCHEMA
        ).frame
        assert sorted(set(fixations["participant_id"])) == ["1", "1.0"]

    def test_two_tables_of_the_same_shape_decide_alike(self):
        """A text table holding "1.0" beside other whole numbers keeps it,
        whether or not that table also holds a "1"."""
        words = data_module.stable_id(pd.Series(["1", "1.0", "2"]))
        fixations = data_module.stable_id(pd.Series(["1.0", "2"]))
        assert words.tolist() == ["1", "1.0", "2"]
        assert fixations.tolist() == ["1.0", "2"]

    def test_repeated_index_labels_do_not_break_a_mixed_column(self):
        """Two frames concatenated as they were repeat their labels; the mixed
        object column's float cells are found by position, not by label."""
        ids = pd.Series([1, 2, 2.0, "t3"], index=[0, 1, 0, 1], dtype=object)
        assert data_module.stable_id(ids).tolist() == ["1", "2", "2", "t3"]

    def test_a_column_of_decimals_still_loses_its_point_zero(self):
        ids = data_module.stable_id(pd.Series([101.0, 102.0, np.nan]))
        assert ids.tolist()[:2] == ["101", "102"]
        text = data_module.stable_id(pd.Series(["101.0", "102.0"]))
        assert text.tolist() == ["101", "102"]

    @pytest.mark.parametrize("blank", ["  ", "\t", " \t "])
    @pytest.mark.parametrize("column", ["reader", "trial"])
    def test_a_whitespace_id_is_left_out_and_said(self, blank, column):
        raw = self._raw(["p1", "p1"], ["t1", "t1"])
        raw.loc[1, column] = blank
        with pytest.warns(UserWarning, match=column):
            fixations = normalize(TableKind.FIXATIONS, raw, self.SCHEMA).frame
        assert len(fixations) == 1
        words = raw.rename(columns={"duration": "w"}).assign(
            word=[1, 2], text=["a", "b"], width=10.0, height=10.0
        )
        with pytest.warns(UserWarning, match=column):
            normalized = normalize(
                TableKind.WORDS,
                words,
                {
                    "participant": "reader",
                    "trial": "trial",
                    "word_id": "word",
                    "text": "text",
                    "x": "x",
                    "y": "y",
                    "width": "width",
                    "height": "height",
                },
            ).frame
        assert "" not in set(normalized["trial_id"]) | set(normalized["participant_id"])

    def test_raw_gaze_without_an_id_is_left_out_and_said(self):
        raw = pd.DataFrame(
            {
                "reader": ["p1", np.nan, "  ", "p1"],
                "trial": ["t1", "t1", "t1", "\t"],
                "x": [1.0, 2.0, 3.0, 4.0],
                "y": [1.0, 2.0, 3.0, 4.0],
                "time": [0, 1, 2, 3],
            }
        )
        schema = {"participant": "reader", "trial": "trial", "x": "x", "y": "y"}
        schema["timestamp"] = "time"
        with pytest.warns(UserWarning, match="Raw gaze: 3 rows"):
            gaze = data_module.normalize(TableKind.RAW_GAZE, raw, schema).frame
        assert gaze[["participant_id", "trial_id"]].values.tolist() == [["p1", "t1"]]


class TestZeroPaddedIds:
    """`007` in one table and 7 in the other still join."""

    def test_the_map_names_each_id_by_its_padded_twin(self):
        assert data_module.zero_padding_map(["7", "12"], ["007", "012"]) == {
            "7": "007",
            "12": "012",
        }

    @pytest.mark.parametrize(
        "ids, reference",
        [
            (["7", "12"], ["7", "012"]),  # something already matches as it is
            (["1", "01"], ["001"]),  # two readers that differ only by padding
            (["007"], ["7"]),  # the padded spelling is not on the other side
            (["p7"], ["p007"]),  # not a number at all
        ],
    )
    def test_the_map_refuses_anything_but_the_one_clear_case(self, ids, reference):
        assert data_module.zero_padding_map(ids, reference) == {}

    def test_a_planned_csv_read_keeps_the_zeros(self, tmp_path):
        path = tmp_path / "fix.csv"
        path.write_text(
            "RECORDING_SESSION_LABEL,TRIAL_INDEX,x,y,duration\n007,1,1,1,1\n"
        )
        header = data_module.read_table_columns(path)
        plan = data_module.plan_table_read(
            header,
            propose_fixation_schema(pd.DataFrame(columns=header)),
            data_module.FIX_OPTIONAL_FIELDS,
        )
        frame = data_module.read_table(path, plan=plan)
        assert frame["RECORDING_SESSION_LABEL"].tolist() == ["007"]
        assert frame["TRIAL_INDEX"].tolist() == [1]  # an ordinal stays a number

    def test_a_csv_and_a_parquet_table_line_up_headlessly(self, tmp_path):
        import scanpath_studio as sps

        words = pd.DataFrame(
            {
                "participant_id": [7, 7],
                "trial_id": [1, 1],
                "word_id": [1, 2],
                "text": ["a", "b"],
                "x": [0, 10],
                "y": [0, 0],
                "width": [9, 9],
                "height": [9, 9],
            }
        )
        words.to_csv(tmp_path / "words.csv", index=False)
        fixations = pd.DataFrame(
            {"participant_id": ["007"], "trial_id": ["1"], "x": [2.0], "y": [2.0]}
        ).assign(duration_ms=200.0)
        fixations.to_parquet(tmp_path / "fix.parquet")
        w, f = sps.load_scanpath_data(
            str(tmp_path / "words.csv"),
            str(tmp_path / "fix.parquet"),
            names="canonical",
        )
        assert set(w["participant_id"]) == {"007"}
        assert data_module.trial_keys(w) == data_module.trial_keys(f)


class TestNormalizeRawGaze:
    """Tests for normalizing a raw gaze table."""

    def test_normalize_raw_gaze_basic(self):
        df = pd.DataFrame(
            {
                "participant_id": ["p1", "p1"],
                "trial_id": ["t1", "t1"],
                "x": [100, 200],
                "y": [150, 250],
                "timestamp": [0, 1],
            }
        )
        schema = {
            "participant": "participant_id",
            "trial": "trial_id",
            "x": "x",
            "y": "y",
            "timestamp": "timestamp",
        }
        result = normalize(TableKind.RAW_GAZE, df, schema).frame
        assert "participant_id" in result.columns
        assert "trial_id" in result.columns
        assert "x" in result.columns
        assert "y" in result.columns
        assert "timestamp_ms" in result.columns


class TestCompositeTrialId:
    """Composite (multi-column) trial mapping: build unique_trial_id on the fly."""

    WORD_SCHEMA = {
        "participant": "participant_id",
        "trial": ["participant_id", "para", "rep"],
        "text_id": "para",
        "word_id": "word_id",
        "text": None,
        "line": None,
        "x": "x",
        "y": "y",
        "width": "width",
        "height": "height",
        "left": None,
        "right": None,
        "top": None,
        "bottom": None,
    }

    FIX_SCHEMA = {
        "participant": "participant_id",
        "trial": ["participant_id", "para", "rep"],
        "text_id": "para",
        "fixation_id": None,
        "timestamp": None,
        "duration": "dur",
        "x": "x",
        "y": "y",
        "word_id": None,
        "pass_index": None,
        "saccade_type": None,
        "saccade_amplitude": None,
        "eye": None,
        "noise_flag": None,
    }

    @staticmethod
    def _words(**extra):
        return pd.DataFrame(
            {
                "participant_id": ["p1", "p1", "p2", "p2"],
                "para": ["A", "A", "A", "B"],
                "rep": [False, True, False, False],
                "word_id": [1, 1, 1, 1],
                "x": [0, 0, 0, 0],
                "y": [0, 0, 0, 0],
                "width": [10, 10, 10, 10],
                "height": [10, 10, 10, 10],
                **extra,
            }
        )

    def test_trial_mapping_columns(self):
        assert trial_mapping_columns("trial_id") == ["trial_id"]
        assert trial_mapping_columns(["a", "b"]) == ["a", "b"]
        assert trial_mapping_columns(("a",)) == ["a"]

    def test_trial_id_series_joins_with_underscore(self):
        df = pd.DataFrame({"p": ["p1"], "t": [3], "r": [True]})
        assert trial_id_series(df, ["p", "t", "r"]).tolist() == ["p1_3_True"]
        assert trial_id_series(df, "t").tolist() == ["3"]

    def test_words_composite_builds_unique_trial_id(self):
        result = normalize(TableKind.WORDS, self._words(), self.WORD_SCHEMA).frame
        assert result["trial_id"].tolist() == [
            "p1_A_False",
            "p1_A_True",
            "p2_A_False",
            "p2_B_False",
        ]
        assert (result["unique_trial_id"] == result["trial_id"]).all()

    def test_composite_wins_over_raw_unique_trial_id_column(self):
        # An explicit multi-column choice is authoritative even when the data
        # already carries a unique_trial_id column.
        words = self._words(unique_trial_id=["u1", "u1", "u2", "u3"])
        result = normalize(TableKind.WORDS, words, self.WORD_SCHEMA).frame
        assert result["trial_id"].tolist() == [
            "p1_A_False",
            "p1_A_True",
            "p2_A_False",
            "p2_B_False",
        ]

    def test_a_single_column_pick_wins_over_a_raw_unique_trial_id(self):
        """A hand-picked single column is never replaced by a literal
        `unique_trial_id` column — here only the fixations carry one, so the two
        tables would join on nothing."""
        words = self._words()
        fixations = self._words(unique_trial_id=["u1", "u1", "u2", "u3"])[
            ["participant_id", "para", "unique_trial_id", "x", "y"]
        ].assign(duration=200)
        schema = {"participant": "participant_id", "trial": "para"}
        w = normalize(
            TableKind.WORDS, words, {**self.WORD_SCHEMA, "trial": "para"}
        ).frame
        f = normalize(
            TableKind.FIXATIONS,
            fixations,
            {**schema, "x": "x", "y": "y", "duration": "duration"},
        ).frame
        assert f["trial_id"].tolist() == ["A", "A", "A", "B"]
        # …and the picker's key column agrees with it, not with the raw column.
        assert (f["unique_trial_id"] == f["trial_id"]).all()
        assert set(zip(f.participant_id, f.trial_id)) == set(
            zip(w.participant_id, w.trial_id)
        )

    def test_single_element_list_matches_plain_string_mapping(self):
        words = self._words()
        as_list = normalize(
            TableKind.WORDS, words, {**self.WORD_SCHEMA, "trial": ["para"]}
        ).frame
        as_str = normalize(
            TableKind.WORDS, words, {**self.WORD_SCHEMA, "trial": "para"}
        ).frame
        assert as_list["trial_id"].tolist() == as_str["trial_id"].tolist()

    def test_fixations_align_with_words_on_same_composite(self):
        words = normalize(TableKind.WORDS, self._words(), self.WORD_SCHEMA).frame
        fixations = pd.DataFrame(
            {
                "participant_id": ["p1", "p1", "p2"],
                "para": ["A", "A", "B"],
                "rep": [False, True, False],
                "x": [1, 2, 3],
                "y": [1, 2, 3],
                "dur": [100, 120, 90],
            }
        )
        result = normalize(TableKind.FIXATIONS, fixations, self.FIX_SCHEMA).frame
        assert (result["unique_trial_id"] == result["trial_id"]).all()
        assert set(result["trial_id"]) <= set(words["trial_id"])

    def test_raw_gaze_composite(self):
        raw = pd.DataFrame(
            {
                "participant_id": ["p1", "p1"],
                "para": ["A", "A"],
                "rep": [False, False],
                "x": [1.0, 2.0],
                "y": [3.0, 4.0],
            }
        )
        schema = {
            "participant": "participant_id",
            "trial": ["participant_id", "para", "rep"],
            "text": None,
            "x": "x",
            "y": "y",
            "timestamp": None,
        }
        result = normalize(TableKind.RAW_GAZE, raw, schema).frame
        assert result["trial_id"].tolist() == ["p1_A_False", "p1_A_False"]
        assert (result["unique_trial_id"] == result["trial_id"]).all()

    def test_raw_gaze_composite_participant(self):
        # A composite participant id on raw gaze must join (like the fixations)
        # so the overlay stays key-compatible with a composite-participant trial.
        raw = pd.DataFrame(
            {
                "site": ["s1", "s2"],
                "subject": ["a", "b"],
                "para": ["A", "A"],
                "x": [1.0, 2.0],
                "y": [3.0, 4.0],
            }
        )
        schema = {
            "participant": ["site", "subject"],
            "trial": "para",
            "text": None,
            "x": "x",
            "y": "y",
            "timestamp": None,
        }
        result = normalize(TableKind.RAW_GAZE, raw, schema).frame
        assert result["participant_id"].tolist() == ["s1_a", "s2_b"]

    def test_composite_participant_and_text_join_like_trial(self):
        # Participant and text ids can also be composed from several columns
        # (joined with '_'), mirroring the trial id (the wizard's Participants /
        # Texts steps allow this).
        words = pd.DataFrame(
            {
                "site": ["s1", "s1", "s2"],
                "subject": ["a", "a", "b"],
                "batch": ["1", "1", "2"],
                "article": ["x", "y", "x"],
                "word_id": [1, 1, 1],
                "x": [0, 0, 0],
                "y": [0, 0, 0],
                "width": [10, 10, 10],
                "height": [10, 10, 10],
            }
        )
        schema = {
            **self.WORD_SCHEMA,
            "participant": ["site", "subject"],
            "trial": ["site", "subject", "batch", "article"],
            "text_id": ["batch", "article"],
        }
        result = normalize(TableKind.WORDS, words, schema).frame
        assert result["participant_id"].tolist() == ["s1_a", "s1_a", "s2_b"]
        assert result["text_id"].tolist() == ["1_x", "1_y", "2_x"]

    def test_composite_participant_respects_the_selected_trial_id(self):
        words = pd.DataFrame(
            {
                "site": ["s1", "s1"],
                "subject": ["a", "a"],
                "para": ["A", "A"],
                "TRIAL_INDEX": [1, 2],
                "word_id": [1, 1],
                "x": [0, 0],
                "y": [0, 0],
                "width": [10, 10],
                "height": [10, 10],
            }
        )
        schema = {
            **self.WORD_SCHEMA,
            "participant": ["site", "subject"],
            "trial": "para",
            "text_id": "para",
        }
        result = normalize(TableKind.WORDS, words, schema).frame
        assert result["trial_id"].tolist() == ["A", "A"]
        schema["trial"] = ["para", "TRIAL_INDEX"]
        assert normalize(TableKind.WORDS, words, schema).frame.trial_id.tolist() == [
            "A_1",
            "A_2",
        ]

    def test_onestop_composite_reproduces_unique_trial_id_partition(self):
        # OneStop's unique trial id is participant + paragraph + repeated
        # reading; composing those three columns must partition the bundled
        # OneStop sample exactly like the precomputed unique_trial_id.
        from scanpath_studio.dataio.data import load_sample_data

        words, _ = load_sample_data()
        composite_cols = [
            "participant_id",
            "unique_paragraph_id",
            "repeated_reading_trial",
        ]
        stripped = words.drop(columns=["unique_trial_id"])
        schema = propose_word_schema(stripped)
        schema["trial"] = composite_cols
        result = normalize(TableKind.WORDS, stripped, schema).frame

        pairs = pd.DataFrame(
            {
                "composite": result["trial_id"].to_numpy(),
                "original": words["unique_trial_id"].astype(str).to_numpy(),
            }
        ).drop_duplicates()
        # Bijection: every composite id maps to exactly one original unique
        # trial id and vice versa.
        assert pairs["composite"].nunique() == pairs["original"].nunique() == len(pairs)


class TestMappedTextIdWins:
    """The mapped Text ID wins over a literal `unique_paragraph_id` column, on
    both tables — the same rule as for the Trial ID."""

    WORD_SCHEMA = {
        "trial": "legacy_trial",
        "text_id": "passage_id",
        "word_id": "word_id",
        "text": "text",
        "x": "x",
        "y": "y",
        "width": "width",
        "height": "height",
    }
    FIX_SCHEMA = {
        "participant": "participant_id",
        "trial": "reading_trial",
        "text_id": "passage_id",
        "x": "x",
        "y": "y",
        "duration": "duration",
    }

    @staticmethod
    def _words(**extra):
        return pd.DataFrame(
            {
                "legacy_trial": ["stimulus-1"],
                "passage_id": ["passage-1"],
                "unique_paragraph_id": ["legacy-other"],
                "word_id": [1],
                "text": ["Hello"],
                "x": [10],
                "y": [10],
                "width": [40],
                "height": [20],
                **extra,
            }
        )

    @staticmethod
    def _fixations(**extra):
        return pd.DataFrame(
            {
                "participant_id": ["p1"],
                "reading_trial": ["p1-read"],
                "passage_id": ["passage-1"],
                "x": [20],
                "y": [20],
                "duration": [100],
                **extra,
            }
        )

    def test_the_tables_join_on_the_mapped_text_id(self):
        """The Words table is stimulus-level and joins its fixations by Text ID
        only, so a stray column overriding the mapping would fail the load."""
        from scanpath_studio import api

        words, fixations = api.load_scanpath_data(
            words=self._words(),
            fixations=self._fixations(),
            word_schema=self.WORD_SCHEMA,
            fixation_schema=self.FIX_SCHEMA,
            names="canonical",
        )
        assert words["text_id"].tolist() == ["passage-1"]
        assert words["trial_id"].tolist() == ["p1-read"]
        assert fixations["text_id"].tolist() == ["passage-1"]

    @pytest.mark.parametrize("table", ["words", "fixations"])
    def test_both_tables_follow_the_mapping(self, table):
        if table == "words":
            frame, schema = self._words(), self.WORD_SCHEMA
        else:
            frame = self._fixations(unique_paragraph_id=["legacy-other"])
            schema = self.FIX_SCHEMA
        kind = TableKind(table)
        mapped = normalize(kind, frame, schema).frame
        # …and the column the picker reads ahead of `text_id` agrees with it.
        assert mapped["text_id"].tolist() == ["passage-1"]
        assert mapped["unique_text_id"].tolist() == ["passage-1"]
        # Changing the Text ID changes the text id.
        repicked = normalize(
            kind, frame, {**schema, "text_id": "unique_paragraph_id"}
        ).frame
        assert repicked["text_id"].tolist() == ["legacy-other"]
        # With no Text ID mapped, `unique_paragraph_id` is still the fallback.
        fallback = normalize(kind, frame, {**schema, "text_id": None}).frame
        assert fallback["text_id"].tolist() == ["legacy-other"]
        assert fallback["unique_text_id"].tolist() == ["legacy-other"]

    def test_the_stray_column_is_kept_as_an_extra(self):
        keep = data_module.compute_keep_columns(self.WORD_SCHEMA)
        words = normalize(
            TableKind.WORDS, self._words(), self.WORD_SCHEMA, keep_columns=keep
        ).frame
        assert words["unique_paragraph_id"].tolist() == ["legacy-other"]

    def test_the_column_name_map_names_the_mapped_column(self):
        names = normalize(TableKind.WORDS, self._words(), self.WORD_SCHEMA).names
        assert names.source("text_id").sources == ("passage_id",)
        assert names.source("unique_text_id").sources == ("passage_id",)
        unmapped = normalize(
            TableKind.WORDS, self._words(), {**self.WORD_SCHEMA, "text_id": None}
        ).names
        assert unmapped.source("text_id").sources == ("unique_paragraph_id",)

    def test_an_edit_keeps_the_stored_text_id(self):
        """✏️ Edit dataset keeps `unique_paragraph_id` when a composite Trial ID
        names it — and the kept column must not override the editor's Text ID."""
        frame = self._fixations(unique_paragraph_id=["legacy-other"])
        keep = data_module.compute_keep_columns(self.FIX_SCHEMA)
        stored = normalize(
            TableKind.FIXATIONS, frame, self.FIX_SCHEMA, keep_columns=keep
        ).frame
        remap = {
            "participant": "participant_id",
            "trial": ["participant_id", "unique_paragraph_id"],
            "text_id": "text_id",
            "x": "x",
            "y": "y",
            "duration": "duration_ms",
        }
        out = data_module.remap_normalized_frame(stored, remap, kind="fixations").frame
        assert out["text_id"].tolist() == ["passage-1"]


class TestFilterData:
    """Tests for filter_data function."""

    def test_filter_data_by_participants(
        self, normalized_words_df, normalized_fixations_df
    ):
        filters = {"participants": ["p1"], "trials": ["t1"]}
        words_filtered, fixations_filtered = filter_data(
            normalized_words_df, normalized_fixations_df, filters
        )
        assert all(words_filtered["participant_id"] == "p1")
        assert all(fixations_filtered["participant_id"] == "p1")

    def test_filter_data_by_trials(self, normalized_words_df, normalized_fixations_df):
        filters = {"participants": ["p1", "p2"], "trials": ["t1"]}
        words_filtered, fixations_filtered = filter_data(
            normalized_words_df, normalized_fixations_df, filters
        )
        assert all(words_filtered["trial_id"] == "t1")
        assert all(fixations_filtered["trial_id"] == "t1")

    def test_filter_data_by_pass_index(self, normalized_fixations_df):
        normalized_fixations_df["pass_index"] = [1, 1, 2]
        filters = {"participants": ["p1"], "trials": ["t1"], "pass_indices": [1]}
        words_df = pd.DataFrame(
            {
                "participant_id": ["p1"],
                "trial_id": ["t1"],
            }
        )
        _words_filtered, fixations_filtered = filter_data(
            words_df, normalized_fixations_df, filters
        )
        assert all(fixations_filtered["pass_index"] == 1)


class TestFilterRawGaze:
    """Tests for filter_raw_gaze function."""

    def test_filter_raw_gaze_basic(self, sample_raw_gaze_df):
        result = filter_raw_gaze(sample_raw_gaze_df, ["p1"], ["t1"])
        assert len(result) == 5
        assert all(result["participant_id"] == "p1")

    def test_filter_raw_gaze_empty(self):
        empty_df = pd.DataFrame()
        result = filter_raw_gaze(empty_df, ["p1"], ["t1"])
        assert result.empty

    def test_filter_raw_gaze_no_match(self, sample_raw_gaze_df):
        result = filter_raw_gaze(sample_raw_gaze_df, ["p2"], ["t2"])
        assert len(result) == 0


class TestComputeCanvasSize:
    """Tests for compute_canvas_size function."""

    def test_compute_canvas_size(self, normalized_words_df, normalized_fixations_df):
        width, height = compute_canvas_size(
            normalized_words_df, normalized_fixations_df
        )
        assert isinstance(width, int)
        assert isinstance(height, int)
        assert width >= 100
        assert height >= 100


class TestComputeWordMetrics:
    """Tests for compute_word_metrics function."""

    def test_compute_word_metrics_basic(
        self, normalized_words_df, normalized_fixations_df
    ):
        normalized_words_df["first_fixation_duration_ms"] = [200, 250, 180]
        normalized_words_df["n_fixations"] = [1, 2, 1]
        result = compute_word_metrics(normalized_words_df, normalized_fixations_df)
        assert "participant_id" in result.columns
        assert "trial_id" in result.columns
        assert "word_id" in result.columns
        assert "first_fixation_duration_ms" in result.columns


class TestCoerceFlag:
    """EyeLink writes flags as strings ``'0'`` / ``'1'`` / ``'.'`` (its
    missing-value sentinel), so a truthiness cast would make every row True."""

    def test_the_eyelink_sentinel_column_is_not_all_true(self):
        from scanpath_studio.dataio.data import coerce_flag

        col = pd.Series(["0", "1", ".", "1", "0"])
        assert list(coerce_flag(col)) == [False, True, False, True, False]

    def test_plain_numbers_go_by_non_zero(self):
        from scanpath_studio.dataio.data import coerce_flag

        assert list(coerce_flag(pd.Series([0, 1, 2, 0]))) == [
            False,
            True,
            True,
            False,
        ]

    def test_real_booleans_pass_through(self):
        from scanpath_studio.dataio.data import coerce_flag

        col = pd.Series([True, False, None], dtype="object")
        assert list(coerce_flag(col)) == [True, False, False]

    def test_missing_values_are_false(self):
        from scanpath_studio.dataio.data import coerce_flag

        assert list(coerce_flag(pd.Series([float("nan"), 1.0]))) == [False, True]

    @pytest.mark.parametrize("dtype", ["Int64", "float64", "object"])
    def test_a_flag_missing_in_every_row_is_false(self, dtype):
        from scanpath_studio.dataio.data import coerce_flag

        assert list(coerce_flag(pd.Series([None, None], dtype=dtype))) == [False] * 2

    def test_word_sentinels_are_recognised(self):
        from scanpath_studio.dataio.data import coerce_flag

        col = pd.Series(["yes", "no", "NA", "true", "False", "-"])
        assert list(coerce_flag(col)) == [True, False, False, True, False, False]

    def test_normalize_words_applies_it_to_measure_flags(self):
        """The whole point: the canonical flag columns come out of normalization
        with real values, not True everywhere."""
        raw = pd.DataFrame(
            {
                "RECORDING_SESSION_LABEL": ["p1"] * 4,
                "TRIAL_INDEX": [1] * 4,
                "IA_ID": [0, 1, 2, 3],
                "IA_LABEL": list("abcd"),
                "IA_LEFT": [0, 10, 20, 30],
                "IA_RIGHT": [10, 20, 30, 40],
                "IA_TOP": [0, 0, 0, 0],
                "IA_BOTTOM": [10, 10, 10, 10],
                "IA_REGRESSION_IN": ["0", "1", ".", "0"],
            }
        )
        schema = propose_word_schema(raw)
        out = normalize(TableKind.WORDS, raw, schema).frame
        flags = out["regression_in_flag"]
        # EyeLink's `.` (no first pass) is not recorded — missing, not False.
        assert flags.isna().tolist() == [False, False, True, False]
        assert flags.dropna().tolist() == [False, True, False]

    def test_the_bundled_demo_no_longer_flags_every_row(self):
        """EyeLink flags must keep their recorded values during normalization."""
        from scanpath_studio.dataio.data import load_sample_data, normalize

        words_raw, _ = load_sample_data()
        words = normalize(
            TableKind.WORDS, words_raw, propose_word_schema(words_raw)
        ).frame
        for col in ("regression_in_flag", "regression_out_flag"):
            assert words[col].any(), f"{col} is all False"
            assert not words[col].all(), f"{col} is all True"


class TestDefaultFilters:
    """Tests for default_filters function."""

    def test_default_filters_basic(self, normalized_words_df, normalized_fixations_df):
        filters = default_filters(normalized_words_df, normalized_fixations_df)
        assert "participants" in filters
        assert "trials" in filters
        assert isinstance(filters["participants"], list)
        assert isinstance(filters["trials"], list)

    def test_default_filters_with_pass_index(
        self, normalized_words_df, normalized_fixations_df
    ):
        normalized_fixations_df["pass_index"] = [1, 1, 2]
        filters = default_filters(normalized_words_df, normalized_fixations_df)
        assert "pass_indices" in filters

    def test_default_filters_with_saccade_type(
        self, normalized_words_df, normalized_fixations_df
    ):
        normalized_fixations_df["saccade_type"] = ["RIGHT", "LEFT", "RIGHT"]
        filters = default_filters(normalized_words_df, normalized_fixations_df)
        assert "saccade_types" in filters


class TestFrameFingerprint:
    """`frame_fingerprint` changes with an edit anywhere in the frame.

    The fingerprint is the explicit `@st.cache_data` key for ~32 call sites,
    including the whole normalize step. A key sampled from the first and last 64
    rows would be identical for a table of >=129 rows edited anywhere in between
    — a certain collision, not a probabilistic one — and a re-uploaded corrected
    table of the same shape would silently be served every figure, measure and
    aggregate from the pre-edit data.
    """

    def _pair(self, n, edit_at):
        a = pd.DataFrame(
            {"participant_id": [f"p{i}" for i in range(n)], "duration_ms": range(n)}
        )
        b = a.copy()
        b.loc[edit_at, "duration_ms"] = 999999
        return a, b

    @pytest.mark.parametrize("n", [129, 130, 300, 1000, 10_000])
    def test_an_edit_in_the_middle_changes_the_key(self, n):
        a, b = self._pair(n, n // 2)
        assert frame_fingerprint(a) != frame_fingerprint(b)

    def test_an_edit_in_the_middle_of_a_frame_gets_a_key_of_its_own(self):
        """A 300-row frame edited at row 150 gets a key of its own."""
        a = pd.DataFrame(
            {
                "participant_id": [f"p{i}" for i in range(300)],
                "duration_ms": list(range(300)),
            }
        )
        b = a.copy()
        b.loc[150, "duration_ms"] = 999999
        assert frame_fingerprint(a) != frame_fingerprint(b)

    @pytest.mark.parametrize("where", ["start", "middle", "end"])
    def test_an_edit_anywhere_is_caught_below_the_full_hash_cap(self, where):
        n = 5000
        index = {"start": 3, "middle": n // 2, "end": n - 3}[where]
        a, b = self._pair(n, index)
        assert frame_fingerprint(a) != frame_fingerprint(b)

    def test_identical_frames_still_share_a_key(self):
        """It's a cache key — equal content must hit, or nothing is ever cached."""
        a, _ = self._pair(500, 0)
        assert frame_fingerprint(a) == frame_fingerprint(a.copy())

    def test_row_order_matters(self):
        a, _ = self._pair(500, 0)
        assert frame_fingerprint(a) != frame_fingerprint(a.iloc[::-1])

    def test_an_empty_or_missing_frame_is_stable(self):
        assert frame_fingerprint(None) == data_module.EMPTY_KEY
        assert frame_fingerprint(pd.DataFrame()) == data_module.EMPTY_KEY

    def test_an_empty_frame_is_keyed_by_its_columns(self):
        """A header with no rows is all an empty frame holds, so two headers
        are two keys (the mapping form keys a file's header this way)."""
        one = frame_fingerprint(pd.DataFrame(columns=["a", "b"]))
        assert one == frame_fingerprint(pd.DataFrame(columns=["a", "b"]))
        assert one != frame_fingerprint(pd.DataFrame(columns=["a", "c"]))
        assert one != data_module.EMPTY_KEY

    def test_a_large_frame_is_hashed_in_full(self):
        """Above 200,000 rows the key is still a full digest. A key of ~384
        sampled rows would miss this edit — row 100, past the first 64 and
        between two stride rows — and serve a corrected re-upload the old
        results."""
        n = 200_001
        a = pd.DataFrame({"duration_ms": np.full(n, 100.0)})
        b = a.copy()
        b.loc[100, "duration_ms"] = 999.0
        assert frame_fingerprint(a) != frame_fingerprint(b)
        assert isinstance(frame_fingerprint(a), data_module.Hashed)

    def test_an_edited_frame_reaches_a_cached_consumer(self):
        """The same edit through a real cached consumer: the corrected frame gets
        its own trial summary, not the one cached for the original."""
        from scanpath_studio.ui import corpus_tab

        n = 200_001
        fix = pd.DataFrame(
            {
                "participant_id": "p1",
                "trial_id": "t1",
                "duration_ms": np.full(n, 100.0),
                "x": 1.0,
                "y": 1.0,
            }
        )
        fixed = fix.copy()
        fixed.loc[100, "duration_ms"] = 999.0
        words = pd.DataFrame()

        def total(frame):
            _, summary = corpus_tab._c_summary_tables(
                words, frame, frame_fingerprint(words), frame_fingerprint(frame)
            )
            return summary.filter(like="reading_time").iloc[0, 0]

        assert total(fixed) - total(fix) == pytest.approx(899.0, abs=0.5)

    def test_an_unhashable_frame_fails_closed(self):
        """A frame that can't be hashed must miss the cache. A constant last
        resort such as (n, cols, 0, 0) would make every frame of the same shape
        collide — failing *open*."""
        rows = [{"span": {"a": 1}} for _ in range(3)]
        df = pd.DataFrame({"span": [frozenset({1}) | frozenset() for _ in rows]})
        df["span"] = [object() for _ in range(3)]  # unhashable-to-stringify path
        first = frame_fingerprint(df)
        second = frame_fingerprint(df)
        # Either it hashed fine (equal keys) or it failed closed (unique keys) —
        # what must NOT happen is a constant that other frames also produce.
        if first != second:
            assert frame_fingerprint(pd.DataFrame({"span": [1, 2, 3]})) != first


class TestUnregisteredFramesAreHashedEachCall:
    """A frame with no assigned ID is hashed on every call, so a frame written
    into between two calls — a script's own frame, given to the API — gets a
    new key and is never served the old one's results."""

    def test_a_frame_edited_in_place_gets_a_new_key(self):
        df = pd.DataFrame({"x": range(500)})
        first = frame_fingerprint(df)
        df.loc[250, "x"] = 999999
        assert frame_fingerprint(df) != first

    def test_an_equal_but_distinct_frame_gets_the_same_key(self):
        a = pd.DataFrame({"x": range(500)})
        assert frame_fingerprint(a) == frame_fingerprint(a.copy())

    def test_a_held_frame_is_hashed_once_then_forgotten(self, monkeypatch):
        df = pd.DataFrame({"x": range(500)})
        calls = []
        real = data_module._compute_frame_fingerprint
        monkeypatch.setattr(
            data_module,
            "_compute_frame_fingerprint",
            lambda frame: calls.append(1) or real(frame),
        )
        with data_module.frames_held(df):
            first = frame_fingerprint(df)
            assert frame_fingerprint(df) == first
        assert len(calls) == 1
        # Out of the call, the caller may write into it: the next call sees it.
        df.loc[250, "x"] = 999999
        with data_module.frames_held(df):
            assert frame_fingerprint(df) != first

    def test_a_hold_that_ends_while_hashing_is_not_put_back(self, monkeypatch):
        df = pd.DataFrame({"x": range(500)})
        real = data_module._compute_frame_fingerprint

        def ending(frame):
            # Another call's hold of the same frame ends meanwhile.
            data_module._STABLE_FINGERPRINTS.pop(id(frame), None)
            return real(frame)

        with data_module.frames_held(df):
            monkeypatch.setattr(data_module, "_compute_frame_fingerprint", ending)
            frame_fingerprint(df)
            assert not data_module._known(df)

    def test_the_api_sees_durations_edited_in_place(self):
        from scanpath_studio import api
        from scanpath_studio.dataio.synthetic import load_synthetic_data

        words, fixations = api.load_scanpath_data(
            *load_synthetic_data(), names="canonical"
        )
        column = "total_fixation_duration_ms"
        before = api.compute_word_metrics(words, fixations)[column].sum()
        fixations["duration_ms"] = fixations["duration_ms"] * 2
        after = api.compute_word_metrics(words, fixations)[column].sum()
        assert after == pytest.approx(2 * before)


# ---------------------------------------------------------------------------
# Vendor export column names, and the unit suffixes they carry
# ---------------------------------------------------------------------------


class TestNormColDropsTrailingUnits:
    """`_norm_col` strips one trailing ``[unit]`` / ``(unit)`` block before folding.

    Every name here is one a real export writes. Folding the brackets' letters
    into the key (``fixationpointxdacspx``) would keep every one of them from
    matching a candidate that names the same thing."""

    @pytest.mark.parametrize(
        "raw, key",
        [
            ("Fixation point X [DACS px]", "fixationpointx"),  # Tobii Pro Lab
            ("Recording timestamp [ms]", "recordingtimestamp"),
            ("Eye movement event duration [ms]", "eyemovementeventduration"),
            ("FixationPointX (MCSpx)", "fixationpointx"),  # Tobii Studio
            ("Fixation Duration [ms]", "fixationduration"),  # SMI BeGaze
            ("Event Start Trial Time [ms]", "eventstarttrialtime"),
            ("L POR X [px]", "lporx"),  # SMI raw IDF
            ("fixation x [px]", "fixationx"),  # Pupil Labs Neon
            ("start timestamp [ns]", "starttimestamp"),
            ("Amplitude [°]", "amplitude"),
        ],
    )
    def test_a_trailing_unit_block_is_dropped(self, raw, key):
        assert data_module._norm_col(raw) == key

    def test_only_the_trailing_block_goes(self):
        # A bracket in the middle of a name is part of the name.
        assert data_module._norm_col("gaze [left] x") == "gazeleftx"
        # Two trailing blocks: only the last one is a unit.
        assert data_module._norm_col("x (mapped) [px]") == "xmapped"

    def test_names_without_units_are_unchanged(self):
        assert data_module._norm_col("IA_LEFT") == "ialeft"
        assert data_module._norm_col("Participant ID") == "participantid"
        assert data_module._norm_col("x") == "x"

    def test_an_empty_or_bracket_only_name_does_not_crash(self):
        assert data_module._norm_col("") == ""
        assert data_module._norm_col("[ms]") == ""


class TestVendorExportsAreAutoDetected:
    """`propose_fixation_schema` / `propose_raw_gaze_schema` find the fields in each
    vendor's export without the manual mapping step."""

    def test_tobii_pro_lab_fixation_export(self):
        df = pd.DataFrame(
            {
                "Recording timestamp [ms]": [0, 250],
                "Participant name": ["P01", "P01"],
                "Recording name": ["Rec 1", "Rec 1"],
                "Presented Stimulus name": ["text_03.png", "text_03.png"],
                "Eye movement type": ["Fixation", "Fixation"],
                "Eye movement event duration [ms]": [230, 190],
                "Eye movement type index": [1, 2],
                "Fixation point X [DACS px]": [412.0, 530.5],
                "Fixation point Y [DACS px]": [300.0, 301.2],
                "Gaze point X [DACS px]": [412.0, 530.5],
                "Gaze point Y [DACS px]": [300.0, 301.2],
            }
        )
        schema = propose_fixation_schema(df)
        assert schema["participant"] == "Participant name"
        assert schema["trial"] == "Presented Stimulus name"
        assert schema["text_id"] == "Presented Stimulus name"
        assert schema["x"] == "Fixation point X [DACS px]"
        assert schema["y"] == "Fixation point Y [DACS px]"
        assert schema["duration"] == "Eye movement event duration [ms]"
        assert schema["timestamp"] == "Recording timestamp [ms]"
        assert schema["fixation_id"] == "Eye movement type index"

    def test_ogama_fixation_export(self):
        df = pd.DataFrame(
            {
                "ID": [101, 102],
                "SubjectName": ["P01", "P01"],
                "TrialID": [1, 1],
                "CountInTrial": [1, 2],
                "StartTime": [0, 264],
                "Length": [232, 192],
                "PosX": [412.4, 530.2],
                "PosY": [300.1, 302.6],
            }
        )
        schema = propose_fixation_schema(df)
        assert schema["participant"] == "SubjectName"
        assert schema["fixation_id"] == "CountInTrial"
        assert schema["timestamp"] == "StartTime"
        assert schema["duration"] == "Length"

    def test_a_bare_length_elsewhere_is_not_a_duration(self):
        # A word's length, say, in a fixation table that isn't OGAMA's.
        df = pd.DataFrame({"trial_id": [1], "x": [10.0], "y": [20.0], "Length": [5]})
        assert propose_fixation_schema(df)["duration"] is None

    def test_tobii_studio_legacy_export(self):
        df = pd.DataFrame(
            {
                "RecordingTimestamp": [0, 250],
                "ParticipantName": ["P01", "P01"],
                "MediaName": ["text_03.png", "text_03.png"],
                "GazeEventType": ["Fixation", "Fixation"],
                "GazeEventDuration": [230, 190],
                "FixationIndex": [1, 2],
                "FixationPointX (MCSpx)": [412, 530],
                "FixationPointY (MCSpx)": [300, 301],
            }
        )
        schema = propose_fixation_schema(df)
        assert schema["participant"] == "ParticipantName"
        assert schema["trial"] == "MediaName"
        assert schema["x"] == "FixationPointX (MCSpx)"
        assert schema["y"] == "FixationPointY (MCSpx)"
        assert schema["duration"] == "GazeEventDuration"
        assert schema["timestamp"] == "RecordingTimestamp"
        assert schema["fixation_id"] == "FixationIndex"

    def test_smi_begaze_fixation_details_export(self):
        df = pd.DataFrame(
            {
                "Trial Number": [1, 1],
                "Stimulus": ["text_03.jpg", "text_03.jpg"],
                "Participant": ["s01", "s01"],
                "Fixation Start [ms]": [0, 250],
                "Fixation Duration [ms]": [230, 190],
                "Fixation End [ms]": [230, 440],
                "Position X [px]": [412.0, 530.5],
                "Position Y [px]": [300.0, 301.2],
                "Dispersion [px]": [12.0, 9.5],
            }
        )
        schema = propose_fixation_schema(df)
        assert schema["participant"] == "Participant"
        assert schema["trial"] == "Trial Number"
        assert schema["text_id"] == "Stimulus"
        assert schema["x"] == "Position X [px]"
        assert schema["y"] == "Position Y [px]"
        assert schema["duration"] == "Fixation Duration [ms]"
        assert schema["timestamp"] == "Fixation Start [ms]"

    def test_smi_raw_idf_gaze_export(self):
        df = pd.DataFrame(
            {
                "Time": [0, 4, 8],
                "Type": ["SMP", "SMP", "SMP"],
                "L POR X [px]": [412.0, 413.0, 414.0],
                "L POR Y [px]": [300.0, 300.5, 301.0],
                "R POR X [px]": [413.0, 414.0, 415.0],
                "R POR Y [px]": [300.2, 300.7, 301.2],
            }
        )
        schema = data_module.propose_raw_gaze_schema(df)
        assert schema["x"] == "L POR X [px]"  # left eye first
        assert schema["y"] == "L POR Y [px]"
        assert schema["timestamp"] == "Time"

    @staticmethod
    def _eyelink_sample_report(*filled: bool) -> pd.DataFrame:
        """A Data Viewer sample report as read, every cell text. ``filled`` says
        which of the average, left and right gaze pairs were recorded; an
        unrecorded pair is ``.`` (missing) throughout, and the second sample is
        a blink, missing in every pair."""
        return pd.DataFrame(
            {
                "RECORDING_SESSION_LABEL": ["p1", "p1"],
                "TRIAL_INDEX": ["1", "1"],
                "TIMESTAMP": ["1002", "1004"],
                "EYE_TRACKED": ["Right", "Right"],
                **{
                    f"{eye}_GAZE_{axis}": ["101.5" if recorded else ".", "."]
                    for eye, recorded in zip(
                        ("AVERAGE", "LEFT", "RIGHT"), filled, strict=True
                    )
                    for axis in "XY"
                },
                "RESOLUTION_X": ["31.2", "31.2"],
                "SAMPLE_MESSAGE": [".", "."],
            }
        )

    @pytest.mark.parametrize(
        ("filled", "expected"),
        [
            # Binocular, or a monocular recording with cyclopean output on.
            ((True, True, True), "AVERAGE"),
            # Monocular, Data Viewer's default: the average is left empty.
            ((False, False, True), "RIGHT"),
            ((False, True, False), "LEFT"),
            # Binocular without the average exported.
            ((False, True, True), "LEFT"),
        ],
    )
    def test_eyelink_sample_report_maps_the_eye_that_has_gaze(self, filled, expected):
        schema = data_module.propose_raw_gaze_schema(
            self._eyelink_sample_report(*filled)
        )
        assert schema["x"] == f"{expected}_GAZE_X"
        assert schema["y"] == f"{expected}_GAZE_Y"
        assert schema["participant"] == "RECORDING_SESSION_LABEL"
        assert schema["trial"] == "TRIAL_INDEX"
        assert schema["timestamp"] == "TIMESTAMP"
        assert schema["eye"] == "EYE_TRACKED"
        # `label` is a word-text token, but this column is the participant.
        assert schema["text"] is None

    def test_eyelink_sample_report_opening_with_track_loss_maps_its_eye(self):
        # Past the first cells detection looks at before reading a column whole.
        lost = 200
        report = pd.DataFrame(
            {
                "AVERAGE_GAZE_X": ["."] * (lost + 1),
                "LEFT_GAZE_X": ["."] * (lost + 1),
                "RIGHT_GAZE_X": ["."] * lost + ["101.5"],
            }
        )
        schema = data_module.propose_raw_gaze_schema(report)
        assert schema["x"] == "RIGHT_GAZE_X"

    def test_eyelink_sample_report_header_alone_takes_the_average(self):
        header = self._eyelink_sample_report(False, False, True).iloc[:0]
        schema = data_module.propose_raw_gaze_schema(header)
        assert schema["x"] == "AVERAGE_GAZE_X"

    def test_eyelink_sample_report_loads_missing_samples_as_nan(self, tmp_path):
        from scanpath_studio import api

        path = tmp_path / "samples.txt"
        self._eyelink_sample_report(False, False, True).to_csv(
            path, sep="\t", index=False
        )
        gaze = api.load_raw_gaze(str(path))
        assert gaze["RIGHT_GAZE_X"].tolist()[0] == 101.5
        assert np.isnan(gaze["RIGHT_GAZE_X"].tolist()[1])
        assert np.isnan(gaze["RIGHT_GAZE_Y"].tolist()[1])

    def test_pupil_labs_neon_fixations_export(self):
        df = pd.DataFrame(
            {
                "section id": ["a", "a"],
                "recording id": ["r1", "r1"],
                "fixation id": [1, 2],
                "start timestamp [ns]": [0, 250_000_000],
                "end timestamp [ns]": [230_000_000, 440_000_000],
                "duration [ms]": [230, 190],
                "fixation x [px]": [412.0, 530.5],
                "fixation y [px]": [300.0, 301.2],
            }
        )
        schema = propose_fixation_schema(df)
        assert schema["participant"] == "recording id"
        assert schema["fixation_id"] == "fixation id"
        assert schema["x"] == "fixation x [px]"
        assert schema["y"] == "fixation y [px]"
        assert schema["duration"] == "duration [ms]"
        assert schema["timestamp"] == "start timestamp [ns]"

    def test_pupil_labs_core_fixations_export(self):
        df = pd.DataFrame(
            {
                "id": [1, 2],
                "start_timestamp": [10.0, 10.25],
                "duration": [230.0, 190.0],
                "norm_pos_x": [0.41, 0.53],
                "norm_pos_y": [0.30, 0.31],
                "dispersion": [0.5, 0.4],
            }
        )
        schema = propose_fixation_schema(df)
        assert schema["x"] == "norm_pos_x"
        assert schema["y"] == "norm_pos_y"
        assert schema["duration"] == "duration"
        assert schema["timestamp"] == "start_timestamp"

    def test_a_numbered_category_is_not_an_event_type(self):
        # Codes count as events only in a column named for them: a numbered
        # Category is as likely a condition.
        df = pd.DataFrame({"duration": [200, 30], "x": [1, 2], "y": [1, 2]})
        assert propose_fixation_schema(df.assign(Category=[0, 1]))["event_type"] is None
        assert (
            propose_fixation_schema(df.assign(EyeMovementType=[0, 1]))["event_type"]
            == "EyeMovementType"
        )
        assert (
            propose_fixation_schema(df.assign(Category=["Fixation", "Saccade"]))[
                "event_type"
            ]
            == "Category"
        )

    def test_an_edit_that_maps_event_type_reads_what_an_add_reads(self):
        raw = pd.DataFrame(
            {
                "p": ["p1"] * 4,
                "t": ["t1"] * 4,
                "kind": ["Fixation", "Saccade", "Fixation", "Blink"],
                "x": [1.0, 2.0, 3.0, 4.0],
                "y": [1.0, 2.0, 3.0, 4.0],
                "d": [200, 30, 210, 90],
            }
        )
        schema = {"participant": "p", "trial": "t", "x": "x", "y": "y", "duration": "d"}
        stored = normalize(
            TableKind.FIXATIONS, raw, schema, keep_columns={"kind"}
        ).frame
        assert len(stored) == 4
        remap = {
            "participant": "participant_id",
            "trial": "trial_id",
            "x": "x",
            "y": "y",
            "duration": "duration_ms",
            "event_type": "kind",
        }
        with pytest.warns(UserWarning, match="2 rows are not fixations"):
            out = data_module.remap_normalized_frame(stored, remap, kind="fixations")
        assert out.frame["duration_ms"].tolist() == [200, 210]

    def test_row_counts_say_which_rows_event_type_left_out(self):
        raw = pd.DataFrame(
            {
                "p": ["p1"] * 5,
                "t": ["t1"] * 5,
                "kind": ["Fixation", "Fixation", "Saccade", "Fixation", "Blink"],
                "id": [1, 1, None, 2, None],
                "x": [5.0, 5.0, None, 9.0, None],
            }
        )
        schema = {
            "participant": "p",
            "trial": "t",
            "event_type": "kind",
            "fixation_id": "id",
            "x": "x",
        }
        counts = data_module.input_row_counts(
            data_module.TableKind.FIXATIONS, raw, schema, 2
        )
        assert (counts["not_fixations"], counts["repeated_samples"]) == (2, 1)

    def test_fixation_ids_that_restart_per_screen_stay_apart(self):
        raw = pd.DataFrame(
            {
                "p": ["p1"] * 2,
                "t": ["t1"] * 2,
                "screen": [1, 2],
                "kind": ["Fixation"] * 2,
                "id": [5, 5],
                "d": [200, 200],
            }
        )
        schema = {
            "participant": "p",
            "trial": "t",
            "screen_id": "screen",
            "event_type": "kind",
            "fixation_id": "id",
            "duration": "d",
        }
        events = data_module.fixation_events(raw, schema, table="Fixations")
        assert events.keep.tolist() == [True, True]
        assert events.notes == ()

    def test_gazepoint_fixation_export(self):
        df = pd.DataFrame(
            {
                "MEDIA_NAME": ["text_03.png", "text_03.png"],
                "USER": ["u01", "u01"],
                "TIME": [0.0, 0.25],
                "FPOGX": [0.41, 0.53],
                "FPOGY": [0.30, 0.31],
                "FPOGS": [0.0, 0.25],
                "FPOGD": [0.23, 0.19],
                "FPOGID": [1, 2],
                "FPOGV": [1, 1],
            }
        )
        schema = propose_fixation_schema(df)
        # USER holds the experiment's user-data markers, not a participant.
        assert schema["participant"] is None
        assert (
            propose_fixation_schema(df.rename(columns={"USER": "user_id"}))[
                "participant"
            ]
            == "user_id"
        )
        assert schema["trial"] == "MEDIA_NAME"
        assert schema["x"] == "FPOGX"
        assert schema["y"] == "FPOGY"
        assert schema["duration"] == "FPOGD"
        assert schema["timestamp"] == "FPOGS"
        assert schema["fixation_id"] == "FPOGID"

    def test_tobii_pro_lab_raw_gaze_export(self):
        df = pd.DataFrame(
            {
                "Recording timestamp [ms]": [0, 8, 16],
                "Participant name": ["P01"] * 3,
                "Gaze point X [DACS px]": [412.0, 413.0, 414.0],
                "Gaze point Y [DACS px]": [300.0, 300.5, 301.0],
            }
        )
        schema = data_module.propose_raw_gaze_schema(df)
        assert schema["x"] == "Gaze point X [DACS px]"
        assert schema["y"] == "Gaze point Y [DACS px]"
        assert schema["timestamp"] == "Recording timestamp [ms]"
        assert schema["participant"] == "Participant name"

    def test_eyelink_still_wins_when_both_conventions_are_present(self):
        # Candidate order is priority order: an EyeLink IA report that also
        # happens to carry a Tobii-named column keeps its EyeLink mapping.
        df = pd.DataFrame(
            {
                "CURRENT_FIX_X": [1.0],
                "Fixation point X [DACS px]": [2.0],
                "CURRENT_FIX_DURATION": [200],
                "Fixation Duration [ms]": [210],
            }
        )
        schema = propose_fixation_schema(df)
        assert schema["x"] == "CURRENT_FIX_X"
        assert schema["duration"] == "CURRENT_FIX_DURATION"


class TestVendorUnitsAreRead:
    """Auto-detection reads each vendor's time and position numbers in the unit
    the export uses, not as if they were milliseconds and pixels."""

    @pytest.mark.parametrize(
        "column, factor",
        [
            ("Recording timestamp [μs]", 1e-3),  # Tobii Pro Lab
            ("Recording timestamp [µs]", 1e-3),  # the micro sign, not mu
            ("start timestamp [ns]", 1e-6),  # Pupil Labs Neon
            ("Fixation Duration [ms]", 1.0),
            ("duration (s)", 1000.0),
            ("duration (source) [ μs ]  ", 1e-3),
            ("duration (s) in report", 1.0),
            ("FPOGD", 1000.0),  # Gazepoint: seconds, by the manual
            ("start_timestamp", 1000.0),  # Pupil Labs Core: seconds
            ("CURRENT_FIX_DURATION", 1.0),
            ("Fixation point X [DACS px]", 1.0),  # a unit, just not a time
        ],
    )
    def test_the_header_names_the_unit(self, column, factor):
        assert data_module.time_unit_ms(column) == factor

    def test_a_gazepoint_export_reads_in_milliseconds(self):
        raw = pd.DataFrame(
            {
                "USER": ["P1", "P1"],
                "MEDIA_NAME": ["page1.png"] * 2,
                "FPOGX": [0.21, 0.33],
                "FPOGY": [0.30, 0.31],
                "FPOGS": [1.204, 1.512],
                "FPOGD": [0.248, 0.221],
            }
        )
        schema = propose_fixation_schema(raw)
        with pytest.warns(UserWarning, match="fractions of the screen"):
            fixations = normalize(TableKind.FIXATIONS, raw, schema).frame
        assert fixations["duration_ms"].tolist() == pytest.approx([248.0, 221.0])
        assert fixations["timestamp_ms"].tolist() == pytest.approx([1204.0, 1512.0])

    def test_pixel_positions_raise_no_fraction_warning(self):
        raw = pd.DataFrame({"x": [120.5, 300.0], "y": [80.0, 80.0]})
        schema = {"x": "x", "y": "y"}
        assert data_module.screen_fraction_issues(raw, schema, table="F") == []


class TestCanvasGeometryFrames:
    """The wizard estimates the screen before anything is normalized,
    so it has to read the *mapped* geometry, not columns called ``x``."""

    def test_eyelink_edges_estimate_from_the_boxes_and_fixations(self):
        words = pd.DataFrame(
            {
                "IA_LEFT": [100, 900],
                "IA_RIGHT": [180, 2150],
                "IA_TOP": [200, 1150],
                "IA_BOTTOM": [240, 1190],
            }
        )
        fixations = pd.DataFrame({"CURRENT_FIX_X": [120.0], "CURRENT_FIX_Y": [210.0]})
        geometry = data_module.canvas_geometry_frames(
            words,
            {
                "left": "IA_LEFT",
                "right": "IA_RIGHT",
                "top": "IA_TOP",
                "bottom": "IA_BOTTOM",
            },
            fixations,
            {"x": "CURRENT_FIX_X", "y": "CURRENT_FIX_Y"},
        )
        assert data_module.compute_canvas_size(*geometry) == (2200, 1200)
        # The raw tables alone read as "nothing to estimate from".
        raw = data_module.compute_canvas_size(words, fixations)
        assert raw == tuple(int(v) for v in data_module.DEFAULT_FIGURE_SIZE)

    def test_origin_and_size_boxes(self):
        words = pd.DataFrame(
            {"left_px": [10], "top_px": [20], "w": [1990], "h": [1380]}
        )
        geometry = data_module.canvas_geometry_frames(
            words,
            {"x": "left_px", "y": "top_px", "width": "w", "height": "h"},
            None,
            None,
        )
        assert data_module.compute_canvas_size(*geometry) == (2000, 1400)

    def test_an_unmapped_field_is_simply_absent(self):
        words = pd.DataFrame({"IA_LEFT": [0], "IA_RIGHT": [10]})
        word_geometry, fixation_geometry = data_module.canvas_geometry_frames(
            words, {"left": "IA_LEFT", "right": "IA_RIGHT"}, None, {"x": None}
        )
        assert "y" not in word_geometry.columns
        assert fixation_geometry.empty


class TestEyes:
    """Recordings that name each fixation's eye."""

    def _two_eyes(self):
        return pd.DataFrame(
            {
                "participant_id": ["p1"] * 4 + ["p2"] * 2,
                "trial_id": ["t1"] * 6,
                "eye": ["L", "R", "L", "R", "R", "R"],
                "order_in_trial": [1, 2, 3, 4, 1, 2],
            }
        )

    def test_every_spelling_of_an_eye_reads_as_its_letter(self):
        values = pd.Series(["Left", "RIGHT", " l ", "r", "Both", None])
        read = data_module.read_eye(values)
        assert read[:5].tolist() == ["L", "R", "L", "R", "Both"]
        assert pd.isna(read[5])

    def test_one_eye_is_numbered_again_per_reading(self):
        right = data_module.choose_eye(self._two_eyes(), "R")
        assert right["order_in_trial"].tolist() == [1, 2, 1, 2]
        assert data_module.choose_eye(self._two_eyes(), "Both").equals(self._two_eyes())

    def test_a_value_that_names_no_eye_is_refused(self):
        with pytest.raises(ValueError, match="names no eye"):
            data_module.choose_eye(self._two_eyes(), "X")

    def test_any_spelling_of_an_eye_chooses_it(self):
        frame = self._two_eyes()
        for spelling in ("R", "r", "right", "RIGHT"):
            assert data_module.choose_eye(frame, spelling)["eye"].eq("R").all()
        for every in (None, "Both", "both"):
            assert data_module.choose_eye(frame, every) is frame

    def test_a_table_without_the_eye_is_kept_whole(self):
        left_only = self._two_eyes().query("eye == 'L'")
        assert data_module.choose_eye(left_only, "R") is left_only

    def test_a_blank_screen_stays_unnumbered(self):
        frame = pd.DataFrame(
            {
                "participant_id": ["p"] * 4,
                "trial_id": ["t"] * 4,
                "screen_id": ["s1", None, "s1", None],
                "eye": ["L", "L", "R", "R"],
                "order_in_trial": [1, 2, 3, 4],
                "order_in_screen": [1.0, float("nan"), 2.0, float("nan")],
            }
        )
        kept = data_module.choose_eye(frame, "R")
        assert kept["order_in_trial"].tolist() == [1, 2]
        assert kept["order_in_screen"].iloc[0] == 1
        assert pd.isna(kept["order_in_screen"].iloc[1])

    def test_only_a_reading_with_two_eyes_offers_a_choice(self):
        assert data_module.binocular_eyes(self._two_eyes()) == ("L", "R")
        # Each reader tracked with one eye: nothing to choose within a reading.
        one_each = self._two_eyes().iloc[[0, 2, 4, 5]]
        assert data_module.binocular_eyes(one_each) == ()

    def test_the_load_refuses_an_eye_for_data_that_names_none(self, tmp_path):
        import scanpath_studio as sps

        path = tmp_path / "f.csv"
        path.write_text("participant_id,trial_id,x,y,duration_ms\np,t,1,2,200\n")
        with pytest.raises(ValueError, match="record no eye"):
            sps.load_scanpath_data(None, path, eye="L")

    def test_choose_eye_keeps_the_files_own_column_names(self, tmp_path):
        import scanpath_studio as sps

        path = tmp_path / "f.csv"
        path.write_text(
            "RECORDING_SESSION_LABEL,TRIAL_INDEX,CURRENT_FIX_X,CURRENT_FIX_Y,"
            "CURRENT_FIX_DURATION,EYE_USED\n"
            "p,1,1,2,200,LEFT\np,1,3,4,210,RIGHT\n"
        )
        fixations = sps.load_scanpath_data(None, path).fixations
        right = sps.choose_eye(fixations, "R")
        assert "CURRENT_FIX_X" in right.columns
        assert right["CURRENT_FIX_X"].tolist() == [3]


class TestUnnamedParticipants:
    @staticmethod
    def _files(trials: list[str], labels: list[str]) -> pd.DataFrame:
        return pd.DataFrame(
            {"trial": trials, "x": [1.0] * len(labels), "source_file": labels}
        )

    def test_files_holding_the_same_trial_are_named(self):
        issues = data_module.unnamed_participant_issues(
            self._files(["t1", "t1"], ["User 1_fixations", "User 2_fixations"]),
            {"trial": "trial", "participant": None},
            table="Fixations",
        )
        assert len(issues) == 1
        assert "rows of these 2 files are read as one participant" in issues[0]
        assert "`source_file`" in issues[0]

    def test_one_reader_s_files_and_mapped_names_say_nothing(self):
        same_trial = self._files(["t1", "t1"], ["a", "b"])
        for frame, schema in (
            # One file.
            (self._files(["t1", "t2"], ["a", "a"]), {"trial": "trial"}),
            # One file per trial: one reader's.
            (self._files(["t1", "t2"], ["a", "b"]), {"trial": "trial"}),
            # A participant mapped.
            (same_trial, {"trial": "trial", "participant": "x"}),
            # The file name mapped, alone or in a composite.
            (same_trial, {"trial": "source_file"}),
            (same_trial, {"trial": ["trial", "source_file"]}),
        ):
            assert not data_module.unnamed_participant_issues(
                frame, schema, table="Fixations"
            ), schema


class TestScreenFractions:
    """X/Y recorded as fractions of the screen are scaled to its pixels."""

    @staticmethod
    def _fixations(**columns):
        return pd.DataFrame({"trial": ["t1", "t1"], "duration": [200, 220], **columns})

    def _load(self, raw, **schema):
        schema = {"trial": "trial", "duration": "duration", **schema}
        return normalize(TableKind.FIXATIONS, raw, schema)

    def test_gazepoint_fractions_scale_to_the_assumed_screen(self):
        raw = self._fixations(FPOGX=[0.25, 0.5], FPOGY=[0.5, 1.0])
        with pytest.warns(UserWarning, match=r"2560 × 1440 px screen.*assumed"):
            loaded = self._load(raw, x="FPOGX", y="FPOGY")
        assert loaded.frame["x"].tolist() == [640, 1280]
        assert loaded.frame["y"].tolist() == [720, 1440]
        assert loaded.names.scaled_from_fractions

    def test_the_mapping_s_screen_size_is_used_and_not_called_assumed(self):
        raw = self._fixations(FPOGX=[0.25, 0.5], FPOGY=[0.5, 1.0])
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            frame = self._load(
                raw, x="FPOGX", y="FPOGY", screen_size=[1920, 1080]
            ).frame
        messages = " ".join(str(w.message) for w in caught)
        assert "1920 × 1080 px screen" in messages
        assert "assumed" not in messages
        assert frame["x"].tolist() == [480, 960]
        assert frame["y"].tolist() == [540, 1080]

    def test_a_written_out_size_reads_too(self):
        assert data_module.declared_screen_size({"screen_size": "1600x900"}) == (
            1600,
            900,
        )
        assert data_module.declared_screen_size({"screen_size": None}) is None

    @pytest.mark.parametrize("size", [[0, 900], "wide", [1600], 1600])
    def test_an_unreadable_size_blocks_the_mapping(self, size):
        schema = {"trial": "trial", "x": "x", "y": "y", "screen_size": size}
        blockers = data_module.validate_fixation_schema(schema)
        assert any("screen_size" in b for b in blockers)

    def test_a_size_for_word_boxes_blocks_the_mapping(self):
        schema = {"trial": "t", "screen_size": [1920, 1080]}
        assert any("screen_size" in b for b in data_module.validate_word_schema(schema))

    def test_each_row_s_canvas_wins(self):
        raw = self._fixations(
            FPOGX=[0.5, 0.5], FPOGY=[0.5, 0.5], w=[1000, 1000], h=[500, 500]
        )
        with pytest.warns(UserWarning, match="each row's screen"):
            frame = self._load(
                raw, x="FPOGX", y="FPOGY", canvas_width="w", canvas_height="h"
            ).frame
        assert frame["x"].tolist() == [500, 500]
        assert frame["y"].tolist() == [250, 250]

    def test_pupil_core_y_counts_from_the_bottom(self):
        raw = self._fixations(x_norm=[0.5, 0.5], y_norm=[0.25, 1.0])
        with pytest.warns(UserWarning, match="y counted from the bottom"):
            frame = self._load(
                raw, x="x_norm", y="y_norm", screen_size=[1000, 1000]
            ).frame
        assert frame["y"].tolist() == [750, 0]

    def test_an_unnamed_column_of_fractions_is_found_by_its_values(self):
        raw = self._fixations(gx=[0.2, 0.4], gy=[0.3, 0.3])
        with pytest.warns(UserWarning, match="fractions of the screen"):
            frame = self._load(raw, x="gx", y="gy", screen_size=[1000, 1000]).frame
        assert frame["x"].tolist() == pytest.approx([200, 400])

    def test_pixel_positions_are_read_as_they_are(self):
        raw = self._fixations(x=[120.5, 300.0], y=[80.0, 80.0])
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            loaded = self._load(raw, x="x", y="y", screen_size=[1000, 1000])
        assert loaded.frame["x"].tolist() == [120.5, 300.0]
        assert not loaded.names.scaled_from_fractions

    def test_editing_a_loaded_table_does_not_scale_it_again(self):
        raw = self._fixations(FPOGX=[0.25, 0.5], FPOGY=[0.5, 1.0])
        with pytest.warns(UserWarning):
            stored = self._load(raw, x="FPOGX", y="FPOGY").frame
        remapped = data_module.remap_normalized_frame(
            stored,
            {"trial": "trial_id", "x": "x", "y": "y", "duration": "duration_ms"},
            kind="fixations",
        ).frame
        assert remapped["x"].tolist() == [640, 1280]

    def test_raw_gaze_fractions_scale_too(self):
        raw = pd.DataFrame({"trial": ["t1"] * 2, "BPOGX": [0.5, 1], "BPOGY": [0, 1]})
        schema = {"trial": "trial", "x": "BPOGX", "y": "BPOGY", "screen_size": "100x50"}
        with pytest.warns(UserWarning, match="Raw gaze: the positions"):
            frame = normalize(TableKind.RAW_GAZE, raw, schema).frame
        assert frame["x"].tolist() == [50, 100]
        assert frame["y"].tolist() == [0, 50]

    def test_the_screen_estimate_leaves_fractions_out(self):
        fixations = self._fixations(FPOGX=[0.25, 0.5], FPOGY=[0.5, 1.0])
        _, geometry = data_module.canvas_geometry_frames(
            None, None, fixations, {"x": "FPOGX", "y": "FPOGY"}
        )
        assert geometry.empty

    def test_pixels_under_a_fraction_header_are_read_as_they_are(self):
        # A file converted to pixels before upload keeps Gazepoint's headers.
        raw = self._fixations(FPOGX=[640.0, 1280.0], FPOGY=[720.0, 700.0])
        frame = self._load(raw, x="FPOGX", y="FPOGY").frame
        assert frame["x"].tolist() == [640, 1280]

    def test_a_fraction_header_needs_no_value_strictly_inside(self):
        raw = self._fixations(FPOGX=[0.0, 1.0], FPOGY=[0.0, 1.0])
        with pytest.warns(UserWarning, match="fractions of the screen"):
            frame = self._load(raw, x="FPOGX", y="FPOGY", screen_size="100x50").frame
        assert frame["x"].tolist() == [0, 100]


class TestTimeUnitIssues:
    """Start times and durations a thousandfold apart are said at import."""

    SCHEMA = {
        "participant": "reader",
        "trial": "trial",
        "timestamp": "t",
        "duration": "dur",
    }

    @staticmethod
    def _table(trials=3, fixations=20, *, readers=1, session_clock=False):
        """Correct milliseconds: fixations of 200 to 295 ms, 30 ms apart."""
        rows = []
        clock = 0.0
        for reader in range(readers):
            for trial in range(trials):
                clock = clock + 60_000 if session_clock else 0.0
                for i in range(fixations):
                    dur = 200.0 + 5 * (i % 20)
                    rows.append((f"r{reader}", trial, clock, dur))
                    clock += dur + 30
        return pd.DataFrame(rows, columns=["reader", "trial", "t", "dur"])

    def _issues(self, raw, *, keep=None, **units):
        return data_module.time_unit_issues(
            raw, {**self.SCHEMA, **units}, table="Fixations", keep=keep
        )

    @pytest.mark.parametrize(
        ("onset_scale", "duration_scale", "units", "named"),
        [
            (1e3, 1, {}, "`t` looks like microseconds"),
            (1e6, 1, {}, "`t` looks like nanoseconds"),
            (1e-3, 1, {}, "`t` looks like seconds"),
            (1, 1e-3, {}, "`dur` looks like seconds"),
            (1, 1e3, {}, "`dur` looks like microseconds"),
            (1, 1e6, {}, "`dur` looks like nanoseconds"),
            (1e3, 1e-3, {}, "`dur` looks like seconds"),
            (1e6, 1, {"timestamp_unit": "us"}, "`t` looks like nanoseconds"),
        ],
    )
    def test_the_column_in_the_wrong_unit_is_named(
        self, onset_scale, duration_scale, units, named
    ):
        raw = self._table()
        raw["t"] *= onset_scale
        raw["dur"] *= duration_scale
        (issue,) = self._issues(raw, **units)
        assert named in issue

    @pytest.mark.parametrize(
        ("onset_scale", "duration_scale", "units"),
        [
            (1, 1, {}),
            (1e3, 1, {"timestamp_unit": "us"}),
            (1e-3, 1e-3, {"timestamp_unit": "s", "duration_unit": "s"}),
        ],
    )
    def test_matching_units_say_nothing(self, onset_scale, duration_scale, units):
        raw = self._table()
        raw["t"] *= onset_scale
        raw["dur"] *= duration_scale
        assert self._issues(raw, **units) == []

    @pytest.mark.parametrize("session_clock", [True, False])
    @pytest.mark.parametrize("by", ["shuffled", "t", "dur"])
    def test_row_order_does_not_matter(self, session_clock, by):
        raw = self._table(trials=40, readers=5, session_clock=session_clock)
        rows = raw.sample(frac=1, random_state=1) if by == "shuffled" else None
        ordered = raw.sort_values(by) if rows is None else rows
        assert self._issues(ordered) == []
        (issue,) = self._issues(ordered.assign(t=ordered["t"] * 1e3))
        assert "`t` looks like microseconds" in issue

    def test_row_numbers_in_place_of_start_times_say_nothing(self):
        raw = self._table()
        raw["dur"] += 200
        raw["t"] = raw.groupby("trial").cumcount()
        assert self._issues(raw) == []
        # A fixation left out leaves a hole in the numbering.
        raw.loc[4, "dur"] = np.nan
        assert self._issues(raw) == []

    def test_one_very_long_pause_is_not_a_unit(self):
        raw = self._table(trials=1)
        raw.loc[10:, "t"] += 1e8
        assert self._issues(raw) == []

    def test_the_time_between_trials_does_not_count(self):
        raw = self._table(trials=10, fixations=1, session_clock=True)
        raw["t"] *= 10
        assert self._issues(raw) == []

    def test_the_unit_already_read_is_not_advised(self):
        raw = self._table()
        raw["t"] *= 1e6
        raw["dur"] *= 25
        (issue,) = self._issues(raw)
        assert "looks like" not in issue

    def test_one_row_per_gaze_sample_says_nothing(self):
        raw = self._table(trials=1).loc[lambda d: d.index.repeat(300)]
        raw["t"] = np.arange(len(raw)) * 0.5
        assert self._issues(raw) == []

    def test_infinite_and_missing_values_are_left_out(self):
        raw = self._table()
        raw.loc[raw.index % 3 != 0, "dur"] = np.inf
        raw.loc[1, "t"] = np.nan
        assert self._issues(raw) == []

    def test_long_pauses_between_fixations_are_not_a_unit(self):
        raw = self._table()
        raw["t"] *= 200
        assert self._issues(raw) == []

    def test_too_few_fixations_say_nothing(self):
        raw = self._table(trials=1, fixations=3)
        raw["t"] *= 1e3
        assert self._issues(raw) == []

    def test_only_the_rows_the_load_keeps_count(self):
        raw = self._table()
        raw.loc[raw["trial"] > 0, "t"] *= 1e3
        assert self._issues(raw, keep=raw["trial"] == 0) == []
        assert self._issues(raw, keep=raw["trial"] > 0)
