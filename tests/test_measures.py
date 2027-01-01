"""Tests for scanpath_studio.analysis.measures."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from scanpath_studio.analysis.measures import (
    assign_fixation_lines,
    assign_fixations_to_words,
    classify_saccades,
    cluster_word_lines,
    compute_per_word_measures,
    enrich_fixations,
)
from scanpath_studio.dataio.data_fields import TableKind


@pytest.fixture
def four_word_layout():
    """Single trial, 4 words laid out horizontally."""
    return pd.DataFrame(
        {
            "participant_id": ["p1"] * 4,
            "trial_id": ["t1"] * 4,
            "word_id": [1, 2, 3, 4],
            "text": ["the", "cat", "sat", "down"],
            "x": [100, 200, 300, 400],
            "y": [50, 50, 50, 50],
            "width": [80, 80, 80, 80],
            "height": [40, 40, 40, 40],
            "line_idx": [1, 1, 1, 1],
        }
    )


def _make_fixations(rows: list[tuple]) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=["x", "y", "duration_ms", "timestamp_ms"])
    df["participant_id"] = "p1"
    df["trial_id"] = "t1"
    return df


class TestAssignFixationsToWords:
    def test_box_containment(self, four_word_layout):
        # Fixation at x=140 falls inside word 1 (100-180); x=240 inside word 2.
        fix = _make_fixations(
            [(140, 70, 200, 0), (240, 70, 250, 250), (340, 70, 180, 500)]
        )
        assigned = assign_fixations_to_words(fix, four_word_layout, overwrite=True)
        assert list(assigned["word_id"]) == [1.0, 2.0, 3.0]

    def test_no_snapping_to_a_nearby_word(self, four_word_layout):
        # Just below word 2's box (centre 240, 70): no box, so no word.
        fix = _make_fixations([(245, 110, 200, 0), (1000, 1000, 200, 250)])
        assigned = assign_fixations_to_words(fix, four_word_layout, overwrite=True)
        assert assigned["word_id"].isna().all()

    def test_mapped_word_ids_are_used_as_given(self, four_word_layout):
        # The data's own ids win, and its blank ("no word") stays blank even
        # where the fixation sits inside a box.
        fix = _make_fixations([(140, 70, 200, 0), (240, 70, 250, 250)])
        fix["word_id"] = [3.0, np.nan]
        assigned = assign_fixations_to_words(fix, four_word_layout)
        assert assigned["word_id"].iloc[0] == 3.0
        assert pd.isna(assigned["word_id"].iloc[1])

    def test_a_mapped_blank_stays_blank_and_an_unusable_one_is_placed(
        self, four_word_layout
    ):
        """A blank the data's own Word ID gave is "no word"; a blank left
        where the mapped id could not be used, or whose flag is blank, is
        placed from the boxes, also after a trial with no words. A given id
        is kept, flagged or not."""
        from scanpath_studio.dataio.data import FIX_WORD_ID_MAPPED

        fix = _make_fixations(
            [
                (140, 70, 200, 0),
                (240, 70, 250, 250),
                (340, 70, 180, 500),
                (140, 70, 200, 750),
                (440, 70, 200, 1000),
            ]
        )
        fix["word_id"] = [np.nan, np.nan, 4.0, 3.0, np.nan]
        fix[FIX_WORD_ID_MAPPED] = [True, False, True, None, None]
        orphan = fix.iloc[[0]].assign(trial_id="t0", **{FIX_WORD_ID_MAPPED: False})
        fix = pd.concat([orphan, fix], ignore_index=True)
        assigned = assign_fixations_to_words(fix, four_word_layout)
        word_ids = assigned["word_id"]
        assert pd.isna(word_ids.iloc[0])  # Its trial has no words.
        assert pd.isna(word_ids.iloc[1])  # The data's own "no word".
        assert word_ids.iloc[2:].tolist() == [2.0, 4.0, 3.0, 4.0]

    def test_a_trial_without_words_does_not_stop_the_next_one(self, four_word_layout):
        fix = _make_fixations([(140, 70, 200, 0), (240, 70, 250, 250)])
        fix["trial_id"] = ["t0", "t1"]
        assigned = assign_fixations_to_words(fix, four_word_layout, overwrite=True)
        assert pd.isna(assigned["word_id"].iloc[0])
        assert assigned["word_id"].iloc[1] == 2.0

    def test_no_words_leaves_the_fixations_as_they_are(self, four_word_layout):
        fix = _make_fixations([(140, 70, 200, 0)])
        assert assign_fixations_to_words(fix, four_word_layout.iloc[:0]) is fix

    def test_screen_ids_in_one_table_only_are_refused(self, four_word_layout):
        fix = _make_fixations([(140, 70, 200, 0)]).assign(screen_id="s1")
        with pytest.raises(ValueError, match="^Screen ID is set in only one table"):
            assign_fixations_to_words(fix, four_word_layout, overwrite=True)


class TestClusterWordLines:
    @staticmethod
    def _words(*boxes: tuple[float, float]) -> pd.DataFrame:
        return pd.DataFrame(boxes, columns=["y", "height"]).rename(lambda i: f"w{i}")

    def test_a_word_broken_across_two_lines_does_not_join_them(self):
        # The layout of PoTeC's text b3: the third box covers lines 2 and 3.
        words = self._words((21, 78), (99, 82), (99, 164), (181, 82), (263, 82))
        lines = cluster_word_lines(words)
        assert lines.tolist() == [0, 1, 1, 2, 3]
        assert list(lines.index) == list(words.index)

    def test_a_tall_word_on_one_line_stays_on_it(self):
        # A taller word on the first line, and a title in a larger font.
        words = self._words((0, 90), (105, 40), (90, 70), (105, 40), (205, 40))
        assert cluster_word_lines(words).tolist() == [0, 1, 1, 1, 2]

    def test_a_missing_height_in_a_nullable_column(self):
        words = self._words((0, 40), (0, 40), (40, 40), (40, 40)).astype("Int64")
        words.loc["w1", "height"] = pd.NA
        assert cluster_word_lines(words).iloc[[0, 2, 3]].tolist() == [0, 1, 1]


class TestAssignFixationLines:
    @pytest.fixture
    def two_lines(self, four_word_layout):
        """Words 1-2 on a line whose box spans y 100-140, words 3-4 on one
        spanning 140-180: centres 120 and 160."""
        return four_word_layout.assign(y=[100, 100, 140, 140], line_idx=[1, 1, 2, 2])

    def test_a_fixation_goes_to_the_line_whose_centre_is_nearest(self, two_lines):
        # y=139 is 19 px from the first line's centre and 21 from the second's,
        # though only 1 px from the second line's top edge.
        fix = _make_fixations([(140, 139, 200, 0), (140, 141, 200, 250)])
        assert assign_fixation_lines(fix, two_lines).tolist() == [0.0, 1.0]

    def test_a_fixation_without_a_position_has_no_line(self, two_lines):
        fix = _make_fixations([(140, 120, 200, 0), (140, np.nan, 200, 250)])
        lines = assign_fixation_lines(fix, two_lines)
        assert lines.iloc[0] == 0.0
        assert pd.isna(lines.iloc[1])

    def test_no_fixations_or_no_words_give_a_float_series_on_their_index(
        self, two_lines
    ):
        fix = _make_fixations([(140, 120, 200, 0)]).set_axis([7])
        none = assign_fixation_lines(fix.iloc[:0], two_lines)
        assert none.empty
        assert none.dtype == "float64"
        unplaced = assign_fixation_lines(fix, two_lines.iloc[:0])
        assert unplaced.index.tolist() == [7]
        assert unplaced.dtype == "float64"
        assert unplaced.isna().all()


class TestEnrichFixations:
    def test_saccade_amplitude(self, four_word_layout):
        fix = _make_fixations(
            [(140, 70, 200, 0), (240, 70, 250, 200), (440, 70, 180, 450)]
        )
        fix = assign_fixations_to_words(fix, four_word_layout, overwrite=True)
        enriched = enrich_fixations(fix)
        amps = enriched["saccade_amplitude"].tolist()
        assert pd.isna(amps[0])  # first fixation has no predecessor
        assert amps[1] == pytest.approx(100.0)
        assert amps[2] == pytest.approx(200.0)

    def test_is_regression(self, four_word_layout):
        # forward, forward, back to word 1 (regression)
        fix = _make_fixations(
            [(140, 70, 200, 0), (240, 70, 250, 200), (140, 70, 180, 450)]
        )
        fix = assign_fixations_to_words(fix, four_word_layout, overwrite=True)
        enriched = enrich_fixations(fix)
        assert list(enriched["is_regression"]) == [False, False, True]


@pytest.fixture
def two_line_layout():
    """Single trial, 6 words on 2 lines (3 per line) — enough to exercise every
    reading-saccade class (return sweep needs a line change)."""
    return pd.DataFrame(
        {
            "participant_id": ["p1"] * 6,
            "trial_id": ["t1"] * 6,
            "word_id": [1, 2, 3, 4, 5, 6],
            "text": ["the", "cat", "sat", "on", "the", "mat"],
            "x": [100, 200, 300, 100, 200, 300],
            "y": [50, 50, 50, 150, 150, 150],
            "width": [80, 80, 80, 80, 80, 80],
            "height": [40, 40, 40, 40, 40, 40],
            "line_idx": [1, 1, 1, 2, 2, 2],
        }
    )


class TestClassifySaccades:
    def test_all_reading_classes(self, two_line_layout):
        # word1 → word2 → word3 (forward, forward), sweep down to word4
        # (return sweep), refixate word4 (refixation), skip to word6 (skip),
        # regress back to word4 (regression), end on word4 (no outgoing saccade).
        fix = _make_fixations(
            [
                (140, 70, 200, 0),  # word1  → forward
                (240, 70, 200, 200),  # word2  → forward
                (340, 70, 200, 400),  # word3  → return sweep (to line 2)
                (140, 170, 200, 600),  # word4  → refixation
                (140, 170, 200, 800),  # word4  → skip (to word6)
                (340, 170, 200, 1000),  # word6  → regression (back to word4)
                (140, 170, 200, 1200),  # word4  → None (last fixation)
            ]
        )
        fix = assign_fixations_to_words(fix, two_line_layout, overwrite=True)
        cls = classify_saccades(fix, two_line_layout)
        # Align to reading order (the fixtures are already in timestamp order).
        ordered = cls.reindex(fix.sort_values("timestamp_ms").index).tolist()
        assert ordered == [
            "forward",
            "forward",
            "return_sweep",
            "refixation",
            "skip",
            "regression",
            None,
        ]

    def test_a_fixation_moved_to_another_word_is_on_its_line(self, two_line_layout):
        """Word 2's fixation was recorded a line too low and the study counts it
        for word 2, so reading on is neither a sweep nor a regression."""
        fix = _make_fixations([(140, 70, 200, 0), (240, 170, 200, 200)])
        fix = pd.concat([fix, _make_fixations([(340, 70, 200, 400)])])
        fix = fix.reset_index(drop=True).assign(word_id=[1, 2, 3])
        moved = fix.assign(is_fixation_adjusted=[False, True, False])
        assert classify_saccades(fix, two_line_layout).tolist() == [
            "return_sweep",
            "regression",
            None,
        ]
        assert classify_saccades(moved, two_line_layout).tolist() == [
            "forward",
            "forward",
            None,
        ]
        assert assign_fixation_lines(moved, two_line_layout).tolist() == [0, 0, 0]
        # Without a word of its own it stays on the nearest line.
        wordless = moved.assign(word_id=[1, None, 3])
        boxes = two_line_layout.assign(
            word_id=two_line_layout["word_id"].where(two_line_layout.index != 0)
        )
        assert assign_fixation_lines(wordless, boxes).tolist() == [0, 1, 0]
        # A drift correction sets the lines anew.
        corrected = moved.assign(y_correction=0.0)
        assert assign_fixation_lines(corrected, two_line_layout).tolist() == [0, 1, 0]

    def test_out_of_text_endpoint_is_other(self, two_line_layout):
        # The middle fixation lands far outside every box (word_id NaN), so the
        # saccades touching it can't be classified → "other"; the last fixation
        # still has no outgoing saccade → None.
        fix = _make_fixations(
            [
                (140, 70, 200, 0),  # word1 → segment to an off-text point
                (5000, 5000, 200, 200),  # off-text → segment to word2
                (240, 70, 200, 400),  # word2 → None
            ]
        )
        fix = assign_fixations_to_words(fix, two_line_layout, overwrite=True)
        cls = classify_saccades(fix, two_line_layout)
        ordered = cls.reindex(fix.sort_values("timestamp_ms").index).tolist()
        assert ordered == ["other", "other", None]

    def test_single_fixation_has_no_saccade(self, two_line_layout):
        fix = _make_fixations([(140, 70, 200, 0)])
        fix = assign_fixations_to_words(fix, two_line_layout, overwrite=True)
        cls = classify_saccades(fix, two_line_layout)
        assert cls.tolist() == [None]

    def test_empty_frame(self, two_line_layout):
        empty = _make_fixations([]).iloc[0:0]
        cls = classify_saccades(empty, two_line_layout)
        assert cls.empty

    def test_aligned_to_input_index(self, two_line_layout):
        # A shuffled (non-monotonic) index must round-trip: the result is aligned
        # to fixations.index, not to reading order.
        fix = _make_fixations(
            [
                (240, 70, 200, 200),  # word2, ts=200
                (140, 70, 200, 0),  # word1, ts=0 (earlier, but row 1)
                (340, 70, 200, 400),  # word3, ts=400
            ]
        )
        fix = assign_fixations_to_words(fix, two_line_layout, overwrite=True)
        cls = classify_saccades(fix, two_line_layout)
        # Reading order is word1(ts0) → word2(ts200) → word3(ts400): forward,
        # forward, then None on the last. Row 0 is word2 (a forward), row 1 is
        # word1 (a forward), row 2 is word3 (the last → None).
        assert cls.iloc[2] is None
        assert cls.iloc[0] == "forward"
        assert cls.iloc[1] == "forward"


class TestComputePerWordMeasures:
    def test_basic_first_pass(self, four_word_layout):
        # Read words 1,2,3,4 left-to-right, one fixation each
        fix = _make_fixations(
            [
                (140, 70, 200, 0),
                (240, 70, 250, 200),
                (340, 70, 180, 450),
                (440, 70, 220, 630),
            ]
        )
        out = compute_per_word_measures(fix, four_word_layout)
        ffd = dict(zip(out["word_id"], out["first_fixation_duration_ms"]))
        assert ffd[1] == 200
        assert ffd[4] == 220
        # No skips since each word got a first-pass fixation
        assert (~out["first_pass_skip_flag"]).all()
        # No regressions
        assert (~out["regression_in_flag"]).all()
        assert (~out["regression_out_flag"]).all()
        # n_fixations all 1
        assert (out["n_fixations"] == 1).all()

    def test_first_pass_skip_flag(self, four_word_layout):
        # Read only words 1 and 3 (skipping 2 and 4)
        fix = _make_fixations([(140, 70, 200, 0), (340, 70, 250, 200)])
        out = compute_per_word_measures(fix, four_word_layout).sort_values("word_id")
        skipped = dict(zip(out["word_id"], out["first_pass_skip_flag"]))
        assert skipped[1] is False or skipped[1] == False  # noqa: E712
        assert skipped[2] is True or skipped[2] == True  # noqa: E712
        assert skipped[3] is False or skipped[3] == False  # noqa: E712
        assert skipped[4] is True or skipped[4] == True  # noqa: E712

    def test_total_skip_is_never_fixated_not_first_pass(self, four_word_layout):
        # Word 2 is passed over and reached by a regression; word 4 never is.
        fix = _make_fixations(
            [(140, 70, 200, 0), (340, 70, 250, 200), (240, 70, 180, 450)]
        )
        out = compute_per_word_measures(fix, four_word_layout).sort_values("word_id")
        assert out["first_pass_skip_flag"].tolist() == [False, True, False, True]
        assert out["total_skip_flag"].tolist() == [False, False, False, True]
        assert out["total_skip_flag"].dtype == bool

    def test_a_supplied_count_decides_total_skip(self, four_word_layout):
        fix = _make_fixations([(140, 70, 200, 0)])
        words = four_word_layout.sort_values("word_id").assign(
            n_fixations=[0, 2, np.nan, np.nan]
        )
        out = compute_per_word_measures(fix, words).sort_values("word_id")
        assert out["n_fixations"].tolist() == [0, 2, 0, 0]
        assert out["total_skip_flag"].tolist() == [True, False, True, True]

    def test_gaze_duration_multiple_fixations(self, four_word_layout):
        # Two fixations on word 1, then move to word 2 — gaze duration on
        # word 1 should be sum of those two.
        fix = _make_fixations(
            [
                (110, 70, 100, 0),
                (150, 70, 120, 100),
                (240, 70, 200, 220),
            ]
        )
        out = compute_per_word_measures(fix, four_word_layout)
        row1 = out[out["word_id"] == 1].iloc[0]
        assert row1["first_pass_gaze_duration_ms"] == 220
        assert row1["total_fixation_duration_ms"] == 220
        assert row1["n_fixations"] == 2

    def test_regression_path(self, four_word_layout):
        # Read w1, w2, then regress back to w1, then re-fixate w2, then go to w3.
        # Under DataViewer's regression-path definition (Vasishth/Inhoff):
        #   RPD(w2) = sum of fixation durations from first entry to w2 until
        #             the first fixation in a later word, INCLUDING any
        #             regressions to earlier words during that window.
        #   = 250 (w2 first pass) + 180 (regression to w1) + 150 (w2 re-fix) = 580
        fix = _make_fixations(
            [
                (140, 70, 200, 0),  # w1
                (240, 70, 250, 200),  # w2 first pass
                (140, 70, 180, 450),  # regression to w1
                (240, 70, 150, 630),  # back to w2
                (340, 70, 200, 780),  # w3 — first fixation past w2, closes RPD(w2)
            ]
        )
        out = compute_per_word_measures(fix, four_word_layout)
        row2 = out[out["word_id"] == 2].iloc[0]
        assert row2["first_pass_gaze_duration_ms"] == 250
        assert row2["regression_path_duration_ms"] == 580
        # Total fixation duration on word 2 = 250 + 150
        assert row2["total_fixation_duration_ms"] == 400
        # regression_in_flag on word 1: a fixation on w1 followed a fixation on
        # a later word (w2), so w1 has a regression-in.
        row1 = out[out["word_id"] == 1].iloc[0]
        assert bool(row1["regression_in_flag"]) is True
        # And w2 has a regression-out (we left w2 going backward to w1).
        assert bool(row2["regression_out_flag"]) is True

    def test_preserves_existing_eyelink_metrics(self, four_word_layout):
        # If words already has IA-exported values, those should win.
        four_word_layout["first_fixation_duration_ms"] = [999, 888, 777, 666]
        four_word_layout["total_fixation_duration_ms"] = [1, 2, 3, 4]
        fix = _make_fixations([(140, 70, 200, 0), (240, 70, 250, 200)])
        out = compute_per_word_measures(fix, four_word_layout)
        # Existing values preserved
        assert out.set_index("word_id").loc[1, "first_fixation_duration_ms"] == 999
        assert out.set_index("word_id").loc[2, "total_fixation_duration_ms"] == 2

    def test_empty_fixations(self, four_word_layout):
        empty = pd.DataFrame(
            columns=[
                "x",
                "y",
                "duration_ms",
                "timestamp_ms",
                "participant_id",
                "trial_id",
            ]
        )
        out = compute_per_word_measures(empty, four_word_layout)
        # With no fixations, all words skipped
        assert out["first_pass_skip_flag"].all()
        assert (out["n_fixations"] == 0).all()


class TestSaccadeAmplitudePreserved:
    @pytest.mark.parametrize("dtype", ["Int16", "UInt16", "UInt32"])
    def test_geometry_respects_screens_and_fills_integer_reports(self, dtype):
        from scanpath_studio.analysis.measures import with_saccade_geometry

        fix = _make_fixations(
            [
                (900, 300, 200, 0),
                (200, 300, 200, 200),
                (500, 301, 200, 400),
                (50, 301, 200, 600),
                (30, 305, 200, 800),
            ]
        ).astype({"x": dtype, "y": dtype})
        fix["screen_id"] = ["A", "A", "A", "B", "B"]
        fix["saccade_amplitude"] = pd.array([None, None, None, None, 10], dtype="Int64")
        result = with_saccade_geometry(fix)
        np.testing.assert_allclose(
            result["saccade_amplitude"], [np.nan, 700, np.hypot(300, 1), np.nan, 10]
        )
        assert abs(result["angle_incoming"].iloc[1]) == pytest.approx(180)

    def test_existing_saccade_amplitude_kept(self, four_word_layout):
        fix = _make_fixations([(140, 70, 200, 0), (240, 70, 250, 200)])
        fix["saccade_amplitude"] = [42.0, np.nan]
        fix = assign_fixations_to_words(fix, four_word_layout, overwrite=True)
        enriched = enrich_fixations(fix)
        assert enriched["saccade_amplitude"].iloc[0] == 42.0
        # NaN gets filled from x,y diff
        assert enriched["saccade_amplitude"].iloc[1] == pytest.approx(100.0)


class TestEyeLinkAmplitudesStayInDegrees:
    """EyeLink's two amplitude columns are degrees, and are two
    *different* saccades. Neither may land on the pixel-valued canonical
    ``saccade_amplitude``."""

    def test_normalization_gives_each_source_column_its_own_name(self):
        from scanpath_studio.dataio import data as data_mod
        from tests.conftest import infer_fixation_schema

        raw = pd.DataFrame(
            {
                "participant_id": ["p1", "p1"],
                "trial_id": ["t1", "t1"],
                "CURRENT_FIX_X": [140, 240],
                "CURRENT_FIX_Y": [70, 70],
                "CURRENT_FIX_DURATION": [200, 250],
                "CURRENT_FIX_START": [0, 200],
                "NEXT_SAC_AMPLITUDE": [1.9, 2.1],
                "PREVIOUS_SAC_AMPLITUDE": [0.8, 1.9],
            }
        )
        schema = infer_fixation_schema(raw)
        keep = data_mod.compute_keep_columns(schema, optional_sources=list(raw.columns))
        out = data_mod.normalize(
            TableKind.FIXATIONS, raw, schema, keep_columns=keep
        ).frame
        assert out["next_saccade_amplitude_deg"].tolist() == [1.9, 2.1]
        assert out["prev_saccade_amplitude_deg"].tolist() == [0.8, 1.9]
        # The px column must NOT have been claimed by either of them.
        assert "saccade_amplitude" not in out.columns

    def test_the_pixel_amplitude_is_computed_not_borrowed(self, four_word_layout):
        fix = _make_fixations([(140, 70, 200, 0), (240, 70, 250, 200)])
        fix["next_saccade_amplitude_deg"] = [1.9, 2.1]
        fix = assign_fixations_to_words(fix, four_word_layout, overwrite=True)
        enriched = enrich_fixations(fix)
        # 100 px apart — the degree column must not leak into the px one.
        assert enriched["saccade_amplitude"].iloc[1] == pytest.approx(100.0)
        assert enriched["next_saccade_amplitude_deg"].iloc[1] == 2.1


class TestWithinWordLetterScale:
    """A letter is one *advance* wide, not ``width / len(text)``.

    On a tiling corpus each box carries the trailing inter-word space, so
    ``width / len(text)`` would divide a box of ``n + 1`` advances by ``n``
    characters — every letter ~``(n+1)/n`` too wide, and by a factor that
    *varies with word length*. The box is kept whole — the space is the word's
    last cell — so the letter scale is ``width / (n + 1)``.
    """

    @staticmethod
    def _tiling_layout(advance: float = 20.0) -> pd.DataFrame:
        """Monospaced boxes that tile, each carrying one trailing space.

        The bundled OneStop demo's shape: ``width == (len(text) + 1) * advance``
        and no gap between neighbours.
        """
        words = ["the", "cats", "sat"]
        widths = [(len(w) + 1) * advance for w in words]
        xs = np.cumsum([100.0] + widths[:-1])
        return pd.DataFrame(
            {
                "participant_id": ["p1"] * len(words),
                "trial_id": ["t1"] * len(words),
                "word_id": list(range(1, len(words) + 1)),
                "text": words,
                "x": xs,
                "y": [50.0] * len(words),
                "width": widths,
                "height": [40.0] * len(words),
                "line_idx": [1] * len(words),
            }
        )

    def test_the_advance_is_constant_across_word_lengths(self):
        from scanpath_studio.analysis.measures import word_char_advance

        layout = self._tiling_layout(advance=20.0)
        assert word_char_advance(layout) == pytest.approx([20.0, 20.0, 20.0])

    def test_a_glyph_tight_layout_keeps_width_over_characters(self, four_word_layout):
        """The correction is conditional — a layout with real gaps between the
        boxes is already glyph-tight, and dividing by ``n + 1`` there would
        introduce the very error this fixes."""
        from scanpath_studio.analysis.measures import word_char_advance

        # 80px boxes at 100px pitch: 20px gaps, so no trailing padding.
        assert word_char_advance(four_word_layout) == pytest.approx(
            [80 / 3, 80 / 3, 80 / 3, 80 / 4]
        )

    def test_landing_on_the_third_letter_reports_three(self):
        """A fixation on the centre of letter 3 of a 4-letter word lands at 3.5 —
        the convention is that an integer is a letter *boundary* and 1.0 is the
        word's first glyph, so the middle of letter k is k + 0.5."""
        advance = 20.0
        layout = self._tiling_layout(advance)
        word = layout.iloc[1]  # "cats", x = 180
        centre_of_letter_3 = float(word["x"]) + 2.5 * advance
        fix = _make_fixations([(centre_of_letter_3, 70, 200, 0)])
        out = compute_per_word_measures(fix, layout)
        row = out[out["word_id"] == word["word_id"]].iloc[0]
        assert row["initial_landing_position"] == pytest.approx(3.5)
        # …and the centred distance is measured against the same scale: the
        # glyphs span [1, 5), so the centre is 3.0 and letter 3's middle is
        # half a letter right of it.
        assert row["initial_landing_distance"] == pytest.approx(0.5)

    def test_the_exact_centre_of_a_word_is_zero(self):
        """The exact middle of a word reads 0, as the computation register
        defines it — measuring from ``(n + 1) / 2`` would read it as +0.5."""
        advance = 20.0
        layout = self._tiling_layout(advance)
        word = layout.iloc[1]  # "cats": 4 glyphs from x
        centre = float(word["x"]) + 2.0 * advance
        fix = _make_fixations([(centre, 70, 200, 0)])
        out = compute_per_word_measures(fix, layout)
        row = out[out["word_id"] == word["word_id"]].iloc[0]
        assert row["initial_landing_distance"] == pytest.approx(0.0)

    def test_the_last_letter_stays_inside_the_word(self):
        """A ``width / n`` scale would put the end of a 4-letter word at 5.0 even
        though the box is 5 advances wide, so a landing on the final glyph would
        read as if it were a letter earlier."""
        advance = 20.0
        layout = self._tiling_layout(advance)
        word = layout.iloc[1]
        last_glyph_centre = float(word["x"]) + 3.5 * advance
        fix = _make_fixations([(last_glyph_centre, 70, 200, 0)])
        out = compute_per_word_measures(fix, layout)
        row = out[out["word_id"] == word["word_id"]].iloc[0]
        assert row["initial_landing_position"] == pytest.approx(4.5)
        assert 4.0 < row["initial_landing_position"] < 5.0

    def test_right_to_left_counts_from_where_the_glyphs_end(self):
        """The RTL origin is `x + n × advance`, not the padded box edge.

        Those are one whole advance apart on a tiling layout, so counting from
        the box edge would read RTL a letter late — and disagree with
        `aggregation.landing_positions`, which measures across the glyph run on
        both sides.
        """
        from scanpath_studio.analysis import aggregation

        advance = 20.0
        layout = self._tiling_layout(advance)
        layout["right_to_left"] = True
        word = layout.iloc[1]  # "cats" — 4 glyphs, running x … x + 80
        # 2.5 advances in *from the right*, i.e. the middle of letter 3.
        fix = _make_fixations(
            [(float(word["x"]) + 4 * advance - 2.5 * advance, 70, 200, 0)]
        )
        out = compute_per_word_measures(fix, layout)
        row = out[out["word_id"] == word["word_id"]].iloc[0]
        assert row["initial_landing_position"] == pytest.approx(3.5)
        # …and the fraction agrees, as it does for LTR: 2.5 advances into a box
        # of five cells (four glyphs + the trailing space).
        fraction = aggregation.landing_positions(out, fix)
        assert fraction[0] == pytest.approx(2.5 / 5.0)

    def test_the_landing_fraction_agrees_with_the_letter_position(self):
        """``aggregation.landing_positions`` and ``initial_landing_position`` are
        the same quantity in different units, so they must agree."""
        from scanpath_studio.analysis import aggregation

        advance = 20.0
        layout = self._tiling_layout(advance)
        word = layout.iloc[1]  # "cats" — 4 glyphs
        fix = _make_fixations([(float(word["x"]) + 2.5 * advance, 70, 200, 0)])
        measured = compute_per_word_measures(fix, layout)
        fraction = aggregation.landing_positions(measured, fix)
        assert len(fraction) == 1
        # Letter 3.5 is 2.5 advances in, over the box's five cells — four glyphs
        # and the trailing space the experiment put in it.
        row = measured[measured["word_id"] == word["word_id"]].iloc[0]
        assert row["initial_landing_position"] == pytest.approx(3.5)
        assert fraction[0] == pytest.approx(2.5 / 5.0)
        assert fraction[0] == pytest.approx((row["initial_landing_position"] - 1) / 5)

    def test_a_landing_on_the_trailing_space_reads_letter_n_plus_one(self):
        """The space after a word is the last cell of its box, so a first
        fixation there belongs to the word and reads between ``n + 1`` and
        ``n + 2`` — unclipped, not folded onto the last letter. Its centred
        distance is still from the *glyphs'* centre."""
        advance = 20.0
        layout = self._tiling_layout(advance)
        word = layout.iloc[1]  # "cats": glyphs x … x + 80, space x + 80 … x + 100
        # Three quarters of the way across the space — a boundary shifted half-way
        # into the space would give this fixation to "sat".
        fix = _make_fixations([(float(word["x"]) + 4.75 * advance, 70, 200, 0)])
        out = compute_per_word_measures(fix, layout)
        row = out[out["word_id"] == word["word_id"]].iloc[0]
        assert row["n_fixations"] == 1
        assert row["initial_landing_position"] == pytest.approx(5.75)
        assert row["initial_landing_distance"] == pytest.approx(5.75 - 3.0)


def _read_words(layout: pd.DataFrame, sequence: list, *, step: int = 250):
    """Fixations landing on the centre of each word id in ``sequence`` in turn
    (``None`` = a fixation outside every box), durations from the tuple."""
    centres = {
        int(r.word_id): (float(r.x) + float(r.width) / 2, float(r.y) + 20)
        for r in layout.itertuples()
    }
    rows = []
    for i, (word, duration) in enumerate(sequence):
        x, y = centres[word] if word is not None else (2000.0, 2000.0)
        rows.append((x, y, duration, i * step))
    return _make_fixations(rows)


def _row(out: pd.DataFrame, word_id: int) -> pd.Series:
    return out[out["word_id"] == word_id].iloc[0]


class TestEyeLinkDefinitions:
    """The computed measures mean what EyeLink's IA_* columns mean, because an
    imported value takes precedence over a computed one and the two must not
    disagree about what a column *is*. Validated on the bundled OneStop demo
    (its IA report came from these fixations): FFD, first run, total time, skip
    and regression-in agree on all 1780 fixated words, RPD on 1779 and
    regression-out on 1774."""

    def test_go_past_counts_a_first_visit_made_during_the_regression(
        self, four_word_layout
    ):
        # 1 → 3 → 2 → 3 → 4: word 2 is first seen *during* the regression
        # from 3, and that fixation belongs to 3's go-past time.
        fix = _read_words(
            four_word_layout, [(1, 200), (3, 210), (2, 220), (3, 230), (4, 240)]
        )
        out = compute_per_word_measures(fix, four_word_layout)
        assert _row(out, 3)["regression_path_duration_ms"] == pytest.approx(660)
        assert _row(out, 1)["regression_path_duration_ms"] == pytest.approx(200)
        assert _row(out, 2)["regression_path_duration_ms"] == pytest.approx(220)

    def test_a_word_first_reached_by_a_regression_was_skipped(self, four_word_layout):
        fix = _read_words(
            four_word_layout, [(1, 200), (3, 210), (2, 220), (3, 230), (4, 240)]
        )
        out = compute_per_word_measures(fix, four_word_layout)
        assert bool(_row(out, 2)["first_pass_skip_flag"]) is True
        assert [bool(_row(out, w)["first_pass_skip_flag"]) for w in (1, 3, 4)] == [
            False
        ] * 3
        # First fixation / first run stay defined, as EyeLink reports them.
        assert _row(out, 2)["first_fixation_duration_ms"] == pytest.approx(220)

    def test_regression_out_is_a_first_pass_event(self, four_word_layout):
        # 1 2 3 4 → 2 → 1: the regression from 4 happens in first pass; the one
        # from 2 comes after 2 was left forwards, so it does not count.
        fix = _read_words(
            four_word_layout,
            [(1, 200), (2, 200), (3, 200), (4, 200), (2, 200), (1, 200)],
        )
        out = compute_per_word_measures(fix, four_word_layout)
        assert bool(_row(out, 4)["regression_out_flag"]) is True
        assert bool(_row(out, 2)["regression_out_flag"]) is False
        assert bool(_row(out, 1)["regression_in_flag"]) is True

    def test_an_off_text_fixation_ends_the_first_run(self, four_word_layout):
        fix = _read_words(four_word_layout, [(2, 100), (None, 50), (2, 120), (3, 200)])
        out = compute_per_word_measures(fix, four_word_layout)
        row = _row(out, 2)
        assert row["first_pass_gaze_duration_ms"] == pytest.approx(100)
        assert row["second_pass_duration_ms"] == pytest.approx(120)
        assert row["total_fixation_duration_ms"] == pytest.approx(220)
        assert row["single_fixation_duration_ms"] == pytest.approx(100)


class TestImportedMeasuresOnUnfixatedWords:
    """An imported zero for an unfixated word would count as a 0-ms fixation
    in the mean. First-pass measures treat those words as missing."""

    def test_an_imported_zero_on_an_unfixated_word_becomes_nan(self, four_word_layout):
        words = four_word_layout.assign(
            n_fixations=[1, 0, 0, 0],
            first_fixation_duration_ms=[200.0, 0.0, 0.0, 0.0],
            first_pass_gaze_duration_ms=[200.0, 0.0, 0.0, 0.0],
            regression_path_duration_ms=[200.0, 0.0, 0.0, 0.0],
            total_fixation_duration_ms=[200.0, 0.0, 0.0, 0.0],
        )
        fix = _read_words(four_word_layout, [(1, 200)])
        out = compute_per_word_measures(fix, words)
        for column in (
            "first_fixation_duration_ms",
            "first_pass_gaze_duration_ms",
            "regression_path_duration_ms",
        ):
            assert out[column].iloc[1:].isna().all(), column
            assert out[column].iloc[0] == pytest.approx(200)
        # Total time stays 0: the word was read past and got no time.
        assert (out["total_fixation_duration_ms"].iloc[1:] == 0).all()

    def test_an_imported_blank_second_pass_reads_as_zero(self, four_word_layout):
        words = four_word_layout.assign(
            n_fixations=[1, 1, 0, 0],
            second_pass_duration_ms=[np.nan, 150.0, np.nan, np.nan],
        )
        fix = _read_words(four_word_layout, [(1, 200), (2, 150)])
        out = compute_per_word_measures(fix, words)
        assert list(out["second_pass_duration_ms"]) == [0.0, 150.0, 0.0, 0.0]


def test_partial_duration_is_unknown_not_a_shorter_total(four_word_layout):
    fix = _make_fixations(
        [(140, 70, np.nan, 0), (140, 70, 100, 200), (240, 70, 0, 350)]
    )
    words = four_word_layout.assign(
        first_fixation_duration_ms=[np.nan, 8, np.nan, np.nan],
        n_fixations=[np.nan, 1, np.nan, np.nan],
    )
    result = compute_per_word_measures(fix, words)
    assert pd.isna(result.loc[0, "total_fixation_duration_ms"])
    assert pd.isna(result.loc[0, "first_fixation_duration_ms"])
    assert result.loc[1, "total_fixation_duration_ms"] == 0
    assert result.loc[1, "first_fixation_duration_ms"] == 8
    assert result["n_fixations_source"].tolist() == [
        "computed",
        "imported",
        "computed",
        "computed",
    ]


def test_assignment_across_public_frames(four_word_layout):
    from scanpath_studio.dataio.data import FIX_WORD_ID_MAPPED, shareable_frame

    fix = _make_fixations([(140, 70, 10, 0)]).assign(word_id=np.nan)
    for supplied in (True, False):
        fix[FIX_WORD_ID_MAPPED] = supplied
        share = shareable_frame(fix, table="fixations")
        restored = assign_fixations_to_words(share, four_word_layout)
        assert bool(restored["word_id"].isna().all()) is supplied


def test_endpoint_distance_and_reported_amplitude_have_distinct_origins():
    from scanpath_studio.dataio.data import PLACED_COORDINATES

    fix = _make_fixations(
        [(0, 0, 30, 0), (3, 4, 30, 50), (8, 4, 30, 100), (12, 4, 30, 150)]
    )
    fix["word_id"] = 1
    fix["saccade_amplitude"] = [np.nan, 12, np.nan, np.nan]
    fix[PLACED_COORDINATES["x"]] = [False, False, False, True]
    enriched = enrich_fixations(fix)
    assert enriched["saccade_amplitude_source"].iloc[1:3].tolist() == [
        "reported",
        "endpoints",
    ]
    assert enriched["saccade_amplitude"].iloc[1:3].tolist() == [12, 5]
    assert pd.isna(enriched["saccade_amplitude"].iloc[-1])
