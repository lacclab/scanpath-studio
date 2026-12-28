"""Codes for a missing value and rows a table holds twice (`table_cleaning`),
from the raw table through every loader."""

from __future__ import annotations

import warnings

import numpy as np
import pandas as pd
import pytest

import scanpath_studio as sps
from scanpath_studio.dataio.data import aggregate_char_boxes
from scanpath_studio.dataio.data_fields import TableKind
from scanpath_studio.dataio.table_cleaning import (
    as_setting,
    clean,
    missing_codes,
    repeated_rows,
    setting_problems,
    suspected_codes,
)

FIX_SCHEMA = {
    "participant": "who",
    "trial": "trial",
    "x": "x",
    "y": "y",
    "duration": "dur",
    "timestamp": "start",
    "word_id": "word",
}


def _fixations(**changes) -> pd.DataFrame:
    n = 6
    frame = pd.DataFrame(
        {
            "who": ["p1"] * n,
            "trial": ["-99"] * n,
            "x": [100.0, -99.0, 140.0, -99.0, 180.0, -99.0],
            "y": [50.0, -99.0, 50.0, -99.0, 50.0, -99.0],
            "dur": [200, 180, 210, 190, 220, 230],
            "start": [0, 250, 500, 750, 1000, 1250],
            "word": [1, -99, 2, -99, 3, -99],
        }
    )
    return frame.assign(**changes)


def _words() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "who": ["p1"] * 3,
            "trial": ["-99"] * 3,
            "word": [1, 2, 3],
            "text": ["the", "-99", "dog"],
            "left": [90, 130, 170],
            "right": [120, 160, 200],
            "top": [40] * 3,
            "bottom": [60] * 3,
        }
    )


WORD_SCHEMA = {
    "participant": "who",
    "trial": "trial",
    "word_id": "word",
    "text": "text",
    **{edge: edge for edge in ("left", "right", "top", "bottom")},
}


def _load(words=None, fixations=None, **kwargs):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return sps.load_scanpath_data(
            words,
            fixations,
            word_schema=None if words is None else WORD_SCHEMA,
            names="canonical",
            **{"fixation_schema": None if fixations is None else FIX_SCHEMA, **kwargs},
        )


class TestMissingCodes:
    def test_a_code_empties_number_cells_and_no_id_or_word(self):
        words, fixations = _load(_words(), _fixations(), missing_codes=[-99])
        assert fixations["x"].isna().tolist()[1::2] == [True] * 3
        assert (fixations["trial_id"] == "-99").all()
        assert words["text"].tolist() == ["the", "-99", "dog"]

    def test_a_table_can_have_its_own_code(self):
        schema = {**FIX_SCHEMA, "missing_codes": [-99]}
        _, fixations = _load(None, _fixations(), fixation_schema=schema)
        assert fixations["duration_ms"].notna().all()
        assert fixations["x"].isna().sum() == 3

    def test_a_table_s_own_codes_come_before_the_loader_s(self):
        schema = {**FIX_SCHEMA, "missing_codes": [230]}
        _, fixations = _load(
            None, _fixations(), fixation_schema=schema, missing_codes=[-99]
        )
        assert (fixations["x"] == -99).sum() == 3
        assert fixations["duration_ms"].isna().sum() == 1

    def test_numbers_written_as_text_are_read_too(self):
        frame = _fixations(x=["100", "-99", "140", "-99.0", "180", " -99"])
        cleaned = clean(
            TableKind.FIXATIONS, frame, {**FIX_SCHEMA, "missing_codes": [-99]}
        )
        assert cleaned.frame["x"].isna().sum() == 3

    def test_the_given_frame_is_left_as_it_was(self):
        frame = _fixations()
        before = frame.copy(deep=True)
        clean(TableKind.FIXATIONS, frame, {**FIX_SCHEMA, "missing_codes": [-99]})
        pd.testing.assert_frame_equal(frame, before)

    def test_a_code_never_stretches_a_merged_word_box(self):
        characters = pd.DataFrame(
            {
                "trial": ["t"] * 2,
                "word": [1, 1],
                "left": [100, -99],
                "right": [110, -99],
                "top": [10, -99],
                "bottom": [20, -99],
            }
        )
        schema = {
            "trial": "trial",
            "word_id": "word",
            "missing_codes": [-99],
            **{edge: edge for edge in ("left", "right", "top", "bottom")},
        }
        box = aggregate_char_boxes(characters, schema).iloc[0]
        assert [box["left"], box["right"]] == [100, 110]

    def test_a_kept_column_of_numbers_is_read_too(self):
        frame = _fixations(pupil=[3.1, -99, 3.0, 3.2, 3.3, 3.1])
        _, fixations = _load(None, frame, missing_codes=[-99], keep_columns=["pupil"])
        assert fixations["pupil"].isna().sum() == 1

    def test_the_load_warns_of_a_code_it_was_not_given(self):
        with pytest.warns(UserWarning, match=r"missing_codes=\[-99\]"):
            sps.load_scanpath_data(None, _fixations(), fixation_schema=FIX_SCHEMA)

    def test_the_source_cell_keeps_the_code(self):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            data = sps.load_scanpath_data(
                None,
                _fixations(),
                fixation_schema=FIX_SCHEMA,
                missing_codes=[-99],
                include_source_cells=True,
            )
        report = str(data.explain_fixation("p1", "-99", 2))
        assert "-99" in report


class TestSuspectedCodes:
    def _suspects(self, **columns) -> list[float]:
        frame = _fixations(**columns)
        found = suspected_codes(TableKind.FIXATIONS, frame, FIX_SCHEMA)
        return [s.code for s in found]

    def test_a_repeated_code_is_found(self):
        assert self._suspects() == [-99.0]

    def test_positions_off_the_screen_are_not_codes(self):
        xs = [-3.5, -12.0, 140.0, -99.0, -40.2, -1.0]
        assert self._suspects(x=xs, y=[1.0] * 6, word=[1] * 6) == []

    def test_minus_one_among_other_negatives_is_a_value(self):
        xs = [-1.0, -1.0, -1.0, -2.0, 5.0, 6.0]
        assert self._suspects(x=xs, y=[1.0] * 6, word=[1] * 6) == []
        assert self._suspects(x=[1.0] * 6, y=[1.0] * 6, word=[-1, -1, -1, 2, 3, 4]) == [
            -1.0
        ]


class TestRepeatedRows:
    def test_copies_are_left_out_on_request(self):
        doubled = pd.concat([_fixations()] * 2, ignore_index=True)
        assert len(_load(None, doubled).fixations) == 12
        assert len(_load(None, doubled, drop_repeated_rows=True).fixations) == 6

    def test_the_load_warns_of_copies(self):
        doubled = pd.concat([_words()] * 2, ignore_index=True)
        with pytest.warns(UserWarning, match="3 rows repeat an earlier row"):
            sps.load_scanpath_data(doubled, None, word_schema=WORD_SCHEMA)

    def test_fixations_alike_in_all_but_time_are_kept(self):
        frame = _fixations(x=1.0, y=1.0, dur=200, word=1)
        kept = clean(
            TableKind.FIXATIONS, frame, {**FIX_SCHEMA, "drop_repeated_rows": True}
        )
        assert len(kept.frame) == 6

    def test_without_a_time_or_number_alike_fixations_are_kept(self):
        schema = {k: v for k, v in FIX_SCHEMA.items() if k != "timestamp"}
        schema["drop_repeated_rows"] = True
        frame = pd.concat([_fixations().drop(columns="start")] * 2, ignore_index=True)
        repeated = repeated_rows(TableKind.FIXATIONS, frame, schema)
        assert repeated.rows == 6 and not repeated.certain
        assert len(clean(TableKind.FIXATIONS, frame, schema).frame) == 12

    def test_the_same_file_under_two_names_holds_copies(self):
        one = _fixations(source_file="a")
        two = _fixations(source_file="b")
        frame = pd.concat([one, two], ignore_index=True)
        assert repeated_rows(TableKind.FIXATIONS, frame, FIX_SCHEMA).rows == 6
        mapped = {**FIX_SCHEMA, "participant": "source_file"}
        assert repeated_rows(TableKind.FIXATIONS, frame, mapped).rows == 0

    def test_a_sample_report_s_rows_are_not_copies(self):
        schema = {**FIX_SCHEMA, "fixation_id": "id", "event_type": "kind"}
        frame = _fixations(kind="Fixation", id=[1, 1, 1, 2, 2, 2], x=1.0, y=1.0)
        frame = frame.assign(dur=200, start=[0, 0, 0, 300, 300, 300], word=1)
        assert repeated_rows(TableKind.FIXATIONS, frame, schema).rows == 0

    def test_rows_of_nothing_are_not_copies(self):
        frame = pd.concat([_fixations(), pd.DataFrame(index=range(3))])
        assert repeated_rows(TableKind.FIXATIONS, frame, FIX_SCHEMA).rows == 0

    def test_source_rows_count_the_copies_left_out(self):
        frame = _fixations().iloc[[0, 0, 2]]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            data = sps.load_scanpath_data(
                None,
                frame,
                fixation_schema=FIX_SCHEMA,
                drop_repeated_rows=True,
                include_source_cells=True,
            )
        assert "3" in str(data.explain_fixation("p1", "-99", 2))

    def test_raw_gaze(self):
        gaze = pd.DataFrame(
            {"who": "p", "trial": "t", "x": [1.0, 1.0, 1.0], "y": 2.0, "ms": [0, 0, 2]}
        )
        schema = {
            "participant": "who",
            "trial": "trial",
            "x": "x",
            "y": "y",
            "timestamp": "ms",
        }
        loaded = sps.load_raw_gaze(
            gaze, raw_gaze_schema=schema, drop_repeated_rows=True
        )
        assert len(loaded) == 2


class TestSettings:
    def test_one_number_or_a_string_of_them_is_read(self):
        assert missing_codes({"missing_codes": -99}) == (-99.0,)
        assert missing_codes({"missing_codes": "-99, -1"}) == (-99.0, -1.0)
        assert as_setting(["-99", "−1", "x", "0.5"]) == [-99, -1, 0.5]

    @pytest.mark.parametrize(
        "bad", [{"missing_codes": ["NA"]}, {"drop_repeated_rows": "yes"}]
    )
    def test_a_setting_that_cannot_be_read_is_named(self, bad):
        ((key, message),) = setting_problems(bad)
        assert key in bad and repr(key) in message
        with pytest.raises(ValueError, match=key):
            _load(None, _fixations(), fixation_schema={**FIX_SCHEMA, **bad})

    def test_cleaning_twice_changes_nothing_more(self):
        schema = {**FIX_SCHEMA, "missing_codes": [-99], "drop_repeated_rows": True}
        frame = pd.concat([_fixations()] * 2, ignore_index=True)
        once = clean(TableKind.FIXATIONS, frame, schema)
        twice = clean(TableKind.FIXATIONS, once.frame, schema)
        pd.testing.assert_frame_equal(once.frame, twice.frame)
        assert np.array_equal(once.rows, np.arange(6))


_MEASURED = {
    "participant": "p",
    "trial": "t",
    "word_id": "w",
    "word": "word",
}


def _measured(**columns) -> pd.DataFrame:
    n = 4
    ids = {"p": ["p1"] * n, "t": ["t1"] * n, "w": range(1, n + 1)}
    return pd.DataFrame({**ids, "word": list("abcd"), **columns})


def test_a_recognized_measure_held_as_text_is_cleaned_too():
    words = _measured(IA_FIRST_FIXATION_DURATION=["120,5", "-99", "-99", "-99"])
    (found,) = suspected_codes(TableKind.WORDS, words, _MEASURED)
    assert (found.code, found.columns) == (-99, {"IA_FIRST_FIXATION_DURATION": 3})
    schema = {**_MEASURED, "missing_codes": [-99]}
    out = clean(TableKind.WORDS, words, schema).frame
    assert out["IA_FIRST_FIXATION_DURATION"].isna().tolist() == [False, *[True] * 3]


def test_rows_holding_lists_are_compared():
    words = _measured(spans=[[1], [2], [1], [1]])
    words["w"] = [1, 1, 1, 2]
    words["word"] = "a"
    schema = {**_MEASURED, "drop_repeated_rows": True}
    out = clean(TableKind.WORDS, words, schema, keep={"spans"}).frame
    assert list(out.index) == [0, 1, 3]
    assert len(clean(TableKind.WORDS, words, schema).frame) == 2


def test_codes_given_as_an_array():
    assert missing_codes({"missing_codes": np.array([-99, -1])}) == (-99, -1)


def test_the_screen_is_not_estimated_from_a_code():
    from scanpath_studio.dataio.data import canvas_geometry_frames

    fixations = pd.DataFrame({"x": [10, 9999, 500], "y": [20, 9999, 300]})
    schema = {"x": "x", "y": "y", "missing_codes": [9999]}
    _words, geometry = canvas_geometry_frames(None, None, fixations, schema)
    assert geometry["x"].max() == 500


def test_a_code_is_found_in_a_column_of_text_and_numbers():
    fixations = pd.DataFrame({"t": ["t1"] * 6, "x": [".", -99, -99, -99, 5, 6]})
    (found,) = suspected_codes(TableKind.FIXATIONS, fixations, {"trial": "t", "x": "x"})
    assert found.code == -99
