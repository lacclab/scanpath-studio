"""Unit tests for the Corpus Analysis aggregation helpers (``aggregation.py``).

Every public helper gets a tiny hand-built tidy frame whose grouped output is
worked out by hand in the test — grouping keys, NaN/empty handling, the
min-readers guard, the raw-vs-z-scored normalization toggle, and the two-group
difference + effect size. Figure builders are smoke-tested separately in
``tests/test_analysis_figures.py``.

Two of them guard against easy mistakes: the min-readers guard must count
readers, not rows, and normalization must not turn an unfixated word into an
exactly-average observation.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from scanpath_studio.analysis import aggregation as agg
from scanpath_studio.analysis.aggregation import (
    MEASURES,
    Measure,
    add_normalized_column,
    aggregate_value,
    apply_group,
    available_features,
    available_measures,
    bootstrap_ci,
    cohort_summary_table,
    cohort_word_profile,
    effective_spread,
    ensure_fixation_enrichment,
    group_mask,
    group_mean_difference,
    group_word_difference,
    landing_positions,
    measure_values,
    metric_by_trial_index,
    metric_over_time,
    paired_group_summary,
    per_participant_trend,
    per_reader_word_measure,
    progressive_regressive_counts,
    reader_means,
    reader_summary,
    reader_summary_table,
    reader_vs_cohort_values,
    saccade_vs_duration,
    spread_bounds,
    text_read_counts,
    text_screen_options,
    trial_summary_table,
    two_group_values,
    two_group_word_profiles,
    word_box_aggregate,
    word_measure_vs_feature,
    word_rate_profile,
)
from scanpath_studio.analysis.measures import word_box_space_px
from scanpath_studio.dataio.data import derive_trial_index, has_explicit_trial_index
from scanpath_studio.dataio.data_fields import TableKind

# -----------------------------------------------------------------------------
# Hand-built fixtures
# -----------------------------------------------------------------------------
#
# Text "A" is read by p1 and p2 (3 words each); text "B" by p3 (1 word), so every
# helper that takes a ``text_col``/``text_id`` can be checked for actually
# scoping. p1's word 2 was skipped, so its TFD is NaN — that single NaN drives
# the NaN-handling and min-readers assertions below.
#
# TFD by (reader, word):        word 0   word 1   word 2
#   p1                            100      300      NaN   (skipped)
#   p2                            200      500      150
#   cohort mean                   150      400      150   (n = 2, 2, 1)


def _tidy_words() -> pd.DataFrame:
    """Two readers × a 3-word text, plus a third reader on a different text.

    The boxes are 10 px wide at x = 0/20/40, i.e. with real 10 px gaps, so
    ``measures.word_box_space_px`` reads the layout as glyph-tight (no trailing
    padding baked into the box) and every landing position below is measured
    from the raw box left. ``test_layout_is_glyph_tight`` pins that premise.
    """
    return pd.DataFrame(
        {
            "participant_id": ["p1", "p1", "p1", "p2", "p2", "p2", "p3"],
            "trial_id": ["t1", "t1", "t1", "t2", "t2", "t2", "t3"],
            "text_id": ["A", "A", "A", "A", "A", "A", "B"],
            "difficulty_level": ["Adv", "Adv", "Adv", "Ele", "Ele", "Ele", "Adv"],
            "word_id": [0, 1, 2, 0, 1, 2, 0],
            "x": [0.0, 20.0, 40.0, 0.0, 20.0, 40.0, 0.0],
            "y": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
            "width": [10.0] * 7,
            "height": [10.0] * 7,
            "text": ["the", "cat", "sat", "the", "cat", "sat", "dog"],
            "total_fixation_duration_ms": [
                100.0,
                300.0,
                np.nan,
                200.0,
                500.0,
                150.0,
                900.0,
            ],
            "first_fixation_duration_ms": [
                80.0,
                120.0,
                np.nan,
                90.0,
                140.0,
                100.0,
                200.0,
            ],
            "n_fixations": [1, 2, 0, 1, 3, 1, 4],
            "first_pass_skip_flag": [False, False, True, False, False, False, False],
            "regression_in_flag": [False, True, False, False, True, False, False],
            "gpt2_surprisal": [2.0, 8.0, 5.0, 2.0, 8.0, 5.0, 1.0],
            "universal_pos": ["DET", "NOUN", "VERB", "DET", "NOUN", "VERB", "NOUN"],
            "first_fix_x": [2.0, 23.0, np.nan, 1.0, 25.0, 44.0, 3.0],
        }
    )


def _tidy_fixations() -> pd.DataFrame:
    """p1: 3 fixations (word 0 → 1 → back to 0); p2: 2 fixations (0 → 1).

    p1's third fixation is the only regression. Reading spans: p1 = 380 ms
    (0 → 250+130), p2 = 300 ms (0 → 120+180).
    """
    return pd.DataFrame(
        {
            "participant_id": ["p1", "p1", "p1", "p2", "p2"],
            "trial_id": ["t1", "t1", "t1", "t2", "t2"],
            "difficulty_level": ["Adv", "Adv", "Adv", "Ele", "Ele"],
            "order_in_trial": [1, 2, 3, 1, 2],
            "timestamp_ms": [0.0, 100.0, 250.0, 0.0, 120.0],
            "duration_ms": [100.0, 150.0, 130.0, 200.0, 180.0],
            "saccade_amplitude": [np.nan, 3.0, 1.0, np.nan, 4.0],
            "word_id": [0.0, 1.0, 0.0, 0.0, 1.0],
            "x": [2.0, 23.0, 4.0, 1.0, 25.0],
            "y": [0.0, 0.0, 0.0, 0.0, 0.0],
            "is_regression": [False, False, True, False, False],
        }
    )


def _trend_frame() -> pd.DataFrame:
    """Per-trial-index frame: p1 reads t1 (index 1) then t2 (index 2), p2 tA."""
    return pd.DataFrame(
        {
            "participant_id": ["p1", "p1", "p1", "p1", "p2", "p2", "p2"],
            "trial_id": ["t1", "t1", "t2", "t2", "tA", "tA", "tA"],
            "trial_index": [1, 1, 2, 2, 1, 1, 1],
            "duration_ms": [10.0, 20.0, 30.0, 50.0, 100.0, 200.0, np.nan],
        }
    )


def test_layout_is_glyph_tight():
    """The fixture's boxes leave real gaps, so each box is its glyph run and a
    landing fraction is over the letters as well as the box."""
    assert word_box_space_px(_tidy_words()) == 0.0


class TestDeriveTrialIndex:
    def test_uses_explicit_column(self):
        df = pd.DataFrame(
            {
                "participant_id": ["p1", "p1", "p2"],
                "trial_id": ["t1", "t2", "t1"],
                "trial_index": [5, 6, 1],
            }
        )
        assert has_explicit_trial_index(df)
        out = derive_trial_index(df)
        assert list(out) == [5.0, 6.0, 1.0]

    def test_derives_from_timestamp_per_participant(self):
        # p1 reads t2 (ts 0) before t1 (ts 100) → t2=1, t1=2.
        df = pd.DataFrame(
            {
                "participant_id": ["p1", "p1", "p1", "p1", "p2"],
                "trial_id": ["t1", "t1", "t2", "t2", "tX"],
                "timestamp_ms": [100, 150, 0, 50, 999],
            }
        )
        assert not has_explicit_trial_index(df)
        out = derive_trial_index(df)
        # rows for t1 → 2, t2 → 1, p2 tX → 1
        assert list(out) == [2.0, 2.0, 1.0, 1.0, 1.0]

    def test_single_trial_per_participant(self):
        df = pd.DataFrame(
            {
                "participant_id": ["p1", "p1"],
                "trial_id": ["t1", "t1"],
                "timestamp_ms": [0, 10],
            }
        )
        assert list(derive_trial_index(df)) == [1.0, 1.0]

    def test_empty(self):
        out = derive_trial_index(pd.DataFrame())
        assert out.empty


class TestMetricByTrialIndex:
    def test_averages_per_trial_then_per_index(self):
        # Two trials at index 1 (means 100 and 200) → index-1 value = 150.
        df = pd.DataFrame(
            {
                "participant_id": ["p1", "p1", "p2", "p2"],
                "trial_id": ["t1", "t1", "tA", "tA"],
                "trial_index": [1, 1, 1, 1],
                "duration_ms": [50, 150, 100, 300],
            }
        )
        out = metric_by_trial_index(df, "duration_ms")
        assert list(out["trial_index"]) == [1]
        assert out.iloc[0]["value"] == 150.0
        assert out.iloc[0]["n_trials"] == 2

    def test_missing_metric_returns_empty(self):
        df = pd.DataFrame(
            {"participant_id": ["p1"], "trial_id": ["t1"], "trial_index": [1]}
        )
        assert metric_by_trial_index(df, "nope").empty

    def test_exact_values_sem_and_nan_rows_dropped(self):
        # Per-trial means: (p1,t1)=15, (p1,t2)=40, (p2,tA)=150 — the NaN row is
        # dropped before the per-trial mean, so tA is mean(100, 200) not NaN.
        out = metric_by_trial_index(_trend_frame(), "duration_ms")
        assert list(out["trial_index"]) == [1, 2]
        assert list(out["value"]) == [82.5, 40.0]  # mean(15, 150), mean(40)
        assert list(out["n_trials"]) == [2, 1]
        # sd([15, 150], ddof=1) / sqrt(2) = 95.4594 / 1.41421
        assert out.loc[0, "sem"] == pytest.approx(67.5)
        assert out.loc[1, "sem"] == 0.0  # single trial → NaN sem filled with 0

    def test_agg_applies_within_trial_only(self):
        # agg collapses each trial; the across-trial step is always the mean.
        out = metric_by_trial_index(_trend_frame(), "duration_ms", agg="sum")
        # per-trial sums 30 / 80 / 300 → index 1 = mean(30, 300) = 165.
        assert list(out["value"]) == [165.0, 80.0]

    def test_empty_frame(self):
        out = metric_by_trial_index(pd.DataFrame(), "duration_ms")
        assert out.empty
        assert list(out.columns) == ["trial_index", "value", "sem", "n_trials"]


class TestPerTextAggregates:
    def _words(self):
        return pd.DataFrame(
            {
                "participant_id": ["p1", "p1", "p2", "p2"],
                "trial_id": ["t1", "t1", "t2", "t2"],
                "text_id": ["A", "A", "A", "A"],
                "word_id": [0, 1, 0, 1],
                "x": [0, 10, 0, 10],
                "y": [0, 0, 0, 0],
                "width": [10, 10, 10, 10],
                "height": [10, 10, 10, 10],
                "text": ["the", "cat", "the", "cat"],
                "total_fixation_duration_ms": [100, 200, 300, 400],
                "n_fixations": [1, 2, 3, 4],
            }
        )

    def test_text_read_counts(self):
        counts = text_read_counts(self._words(), "text_id")
        assert list(counts["text"]) == ["A"]
        assert list(counts["n_participants"]) == [2]

    def test_text_read_counts_sorted_by_readers_desc(self):
        counts = text_read_counts(_tidy_words(), "text_id")
        assert list(counts["text"]) == ["A", "B"]
        assert list(counts["n_participants"]) == [2, 1]

    def test_text_read_counts_missing_columns(self):
        out = text_read_counts(_tidy_words(), "nope")
        assert out.empty
        assert list(out.columns) == ["text", "n_participants"]


# -----------------------------------------------------------------------------
# Measure registry + primitives
# -----------------------------------------------------------------------------


class TestMeasureRegistry:
    def test_axis_label_appends_unit_only_when_present(self):
        assert MEASURES["tfd"].axis_label == "Total fixation duration — TFD (ms)"
        assert MEASURES["sacc_amp"].axis_label == "Saccade amplitude (px)"
        assert MEASURES["skip"].axis_label == "Skip rate"  # unitless → bare label

    def test_registry_invariants(self):
        for key, m in MEASURES.items():
            assert isinstance(m, Measure)
            assert m.key == key  # the dict is keyed by the measure's own key
            assert m.frame in {"words", "fixations"}
            if m.is_rate:
                assert m.unit == ""  # a 0–1 rate has no axis unit
                assert m.frame == "words"
        # TFD is the default → first in insertion (picker) order.
        assert next(iter(MEASURES)) == "tfd"

    def test_available_measures_filters_on_backing_column(self):
        words = pd.DataFrame(
            {"total_fixation_duration_ms": [1.0], "first_pass_skip_flag": [True]}
        )
        fixations = pd.DataFrame({"duration_ms": [1.0]})
        assert [m.key for m in available_measures(words, fixations)] == [
            "tfd",
            "skip",
            "fix_dur",
        ]
        assert [
            m.key for m in available_measures(words, fixations, per_word_only=True)
        ] == ["tfd", "skip"]
        # A missing fixations frame simply contributes nothing.
        assert [m.key for m in available_measures(words, None)] == ["tfd", "skip"]

    def test_available_features(self):
        feats = available_features(_tidy_words())
        # The letters are counted from the words' text, which the frame has.
        assert feats == {
            "GPT-2 surprisal": ("gpt2_surprisal", False),
            "Word length (letters)": ("word_letters", False),
            "Part of speech": ("universal_pos", True),
        }
        assert "Word length (letters)" not in available_features(
            _tidy_words().drop(columns="text")
        )
        assert available_features(pd.DataFrame()) == {}
        assert available_features(None) == {}
        # A frame carrying every registered column gets the whole registry —
        # pins the four labels the linguistic-feature picker offers.
        rich = _tidy_words().assign(wordfreq_frequency=1.0, word_length=3)
        assert available_features(rich) == {
            "GPT-2 surprisal": ("gpt2_surprisal", False),
            "Word frequency (wordfreq)": ("wordfreq_frequency", False),
            "Word length": ("word_length", False),
            "Word length (letters)": ("word_letters", False),
            "Part of speech": ("universal_pos", True),
        }


class TestPrimitives:
    def test_aggregate_value(self):
        assert aggregate_value([1, 2, 3], "mean") == 2.0
        assert aggregate_value([1, 2, 3, 4], "median") == 2.5
        assert aggregate_value([1, 2, 3], "sum") == 6.0
        assert aggregate_value([1.0, np.nan, 3.0], "mean") == 2.0  # NaNs ignored
        assert np.isnan(aggregate_value([np.nan], "mean"))
        assert np.isnan(aggregate_value([], "mean"))
        assert aggregate_value([1, 2, 3], "not-an-agg") == 2.0  # falls back to mean

    def test_spread_bounds_bands(self):
        vals = np.array([10.0, 20.0, 30.0])  # sd(ddof=1) = 10.0
        assert spread_bounds(vals, 20.0, "IQR") == (15.0, 25.0)
        assert spread_bounds(vals, 20.0, "SD") == pytest.approx((10.0, 30.0))
        # SEM = sd / sqrt(3) = 5.7735
        assert spread_bounds(vals, 20.0, "SEM") == pytest.approx(
            (20.0 - 10.0 / np.sqrt(3), 20.0 + 10.0 / np.sqrt(3))
        )

    def test_spread_bounds_degenerate_inputs(self):
        assert spread_bounds(np.array([]), 5.0, "SD") == (5.0, 5.0)
        lo, hi = spread_bounds(np.array([1.0, 2.0]), float("nan"), "SD")
        assert np.isnan(lo) and np.isnan(hi)
        # A single observation has no SD → a zero-width band around the centre.
        assert spread_bounds(np.array([7.0]), 7.0, "SD") == (7.0, 7.0)

    def test_bootstrap_spread_delegates_to_bootstrap_ci(self):
        vals = np.array([10.0, 20.0, 30.0, 40.0])
        assert spread_bounds(vals, 25.0, "Bootstrap CI") == bootstrap_ci(vals)
        # The band is around the *aggregate*, so it is far tighter than the SD
        # of the individual observations.
        lo, hi = spread_bounds(vals, 25.0, "Bootstrap CI")
        assert lo > 25.0 - float(np.std(vals, ddof=1))
        assert hi < 25.0 + float(np.std(vals, ddof=1))

    def test_sum_band_brackets_the_total(self):
        # SD/SEM of individual observations is meaningless around a total, so
        # `sum` bootstraps the aggregate instead.
        lo, hi = spread_bounds(np.array([100.0, 200.0, 300.0]), 600.0, "SD", agg="sum")
        assert lo <= 600.0 <= hi

    @pytest.mark.parametrize("spread", ["SD", "SEM", "IQR", "Bootstrap CI"])
    def test_every_sum_band_is_the_bootstrap_of_the_total(self, spread):
        # The quartiles of the individual values (115–145) say nothing about
        # where a total of 520 lies.
        vals = np.array([100.0, 120.0, 140.0, 160.0])
        band = spread_bounds(vals, 520.0, spread, agg="sum")
        assert band == bootstrap_ci(vals, agg="sum")
        assert band[0] <= 520.0 <= band[1]
        assert effective_spread(spread, "sum") == "Bootstrap CI"
        assert effective_spread(spread, "mean") == spread

    def test_bootstrap_ci(self):
        vals = np.arange(50, dtype=float)
        assert bootstrap_ci(vals, seed=0) == bootstrap_ci(vals, seed=0)
        lo, hi = bootstrap_ci(vals, seed=0)
        assert lo < float(np.mean(vals)) < hi
        # A narrower CI level is strictly inside the wider one.
        lo50, hi50 = bootstrap_ci(vals, seed=0, ci=50.0)
        assert lo < lo50 and hi50 < hi
        # Fewer than two observations → the point estimate for both bounds.
        assert bootstrap_ci(np.array([4.0]), seed=0) == (4.0, 4.0)


class TestAddNormalizedColumn:
    def test_z_scores_within_group(self):
        df = pd.DataFrame(
            {"participant_id": ["p1", "p1", "p2", "p2"], "v": [100.0, 300.0, 1.0, 3.0]}
        )
        out = add_normalized_column(df, "v")
        # Two observations per reader → z = ±1/sqrt(2) in both groups, so slow
        # and fast readers land on the same scale.
        assert list(out["v"]) == pytest.approx(
            [-1 / np.sqrt(2), 1 / np.sqrt(2), -1 / np.sqrt(2), 1 / np.sqrt(2)]
        )

    def test_zero_variance_and_singleton_groups_map_to_zero(self):
        df = pd.DataFrame({"participant_id": ["p1", "p1", "p2"], "v": [5.0, 5.0, 42.0]})
        out = add_normalized_column(df, "v")
        assert list(out["v"]) == [0.0, 0.0, 0.0]

    def test_out_col_keeps_the_source_column(self):
        df = pd.DataFrame({"participant_id": ["p1", "p1"], "v": [1.0, 3.0]})
        out = add_normalized_column(df, "v", out_col="z")
        assert list(out["v"]) == [1.0, 3.0]
        assert list(out["z"]) == pytest.approx([-1 / np.sqrt(2), 1 / np.sqrt(2)])

    def test_missing_by_column_z_scores_globally(self):
        df = pd.DataFrame({"v": [1.0, 2.0, 3.0]})  # sd(ddof=1) = 1.0
        assert list(add_normalized_column(df, "v")["v"]) == pytest.approx(
            [-1.0, 0.0, 1.0]
        )
        flat = pd.DataFrame({"v": [2.0, 2.0, 2.0]})
        assert list(add_normalized_column(flat, "v")["v"]) == [0.0, 0.0, 0.0]

    def test_does_not_mutate_the_input(self):
        df = pd.DataFrame({"participant_id": ["p1", "p1"], "v": [1.0, 3.0]})
        add_normalized_column(df, "v")
        assert list(df["v"]) == [1.0, 3.0]


# -----------------------------------------------------------------------------
# Per text: one text, many readers
# -----------------------------------------------------------------------------


class TestPerReaderWordMeasure:
    def test_one_row_per_reader_word_scoped_to_the_text(self):
        out = per_reader_word_measure(_tidy_words(), "text_id", "A", MEASURES["tfd"])
        assert list(out["participant_id"]) == ["p1", "p1", "p2", "p2", "p2"]
        assert list(out["word_id"]) == [0, 1, 0, 1, 2]
        assert list(out["value"]) == [100.0, 300.0, 200.0, 500.0, 150.0]
        assert list(out["word_text"]) == ["the", "cat", "the", "cat", "sat"]
        # p3 reads text B only.
        assert "p3" not in set(out["participant_id"])

    def test_repeated_readings_collapse_under_agg(self):
        # Same reader, same word, two readings → one row.
        w = pd.concat([_tidy_words(), _tidy_words().head(1)], ignore_index=True)
        w.loc[w.index[-1], "total_fixation_duration_ms"] = 500.0
        out = per_reader_word_measure(w, "text_id", "A", MEASURES["tfd"], agg="mean")
        assert len(out) == 5
        val = out[(out.participant_id == "p1") & (out.word_id == 0)]["value"].iloc[0]
        assert val == 300.0  # mean(100, 500)
        out_max = per_reader_word_measure(w, "text_id", "A", MEASURES["tfd"], agg="max")
        val_max = out_max[(out_max.participant_id == "p1") & (out_max.word_id == 0)][
            "value"
        ].iloc[0]
        assert val_max == 500.0

    def test_normalize_z_scores_within_reader(self):
        out = per_reader_word_measure(
            _tidy_words(), "text_id", "A", MEASURES["tfd"], normalize=True
        )
        p1 = out[out.participant_id == "p1"]["value"].to_numpy()
        assert list(p1) == pytest.approx([-1 / np.sqrt(2), 1 / np.sqrt(2)])
        p2 = out[out.participant_id == "p2"]["value"].to_numpy()
        assert p2.mean() == pytest.approx(0.0)
        assert p2.std(ddof=1) == pytest.approx(1.0)

    def test_normalize_is_a_no_op_for_rates(self):
        # A 0–1 rate is already on a comparable scale; z-scoring would destroy it.
        raw = per_reader_word_measure(_tidy_words(), "text_id", "A", MEASURES["skip"])
        z = per_reader_word_measure(
            _tidy_words(), "text_id", "A", MEASURES["skip"], normalize=True
        )
        assert list(raw["value"]) == [0.0, 0.0, 1.0, 0.0, 0.0, 0.0]
        pd.testing.assert_frame_equal(raw, z)

    def test_missing_columns_and_unknown_text(self):
        cols = ["participant_id", "word_id", "value", "word_text"]
        assert (
            list(
                per_reader_word_measure(
                    _tidy_words(), "text_id", "nope", MEASURES["tfd"]
                ).columns
            )
            == cols
        )
        no_measure = _tidy_words().drop(columns=["total_fixation_duration_ms"])
        out = per_reader_word_measure(no_measure, "text_id", "A", MEASURES["tfd"])
        assert out.empty and list(out.columns) == cols


class TestCohortWordProfile:
    def test_centre_band_and_reader_counts(self):
        out = cohort_word_profile(
            _tidy_words(), "text_id", "A", MEASURES["tfd"], spread="SD"
        )
        assert list(out["word_id"]) == [0, 1, 2]
        assert list(out["value"]) == [150.0, 400.0, 150.0]
        assert list(out["n"]) == [2, 2, 1]  # p1's word 2 is NaN → one reader
        assert list(out["word_text"]) == ["the", "cat", "sat"]
        sd0 = float(np.std([100.0, 200.0], ddof=1))  # 70.7107
        assert out.loc[0, "lo"] == pytest.approx(150.0 - sd0)
        assert out.loc[0, "hi"] == pytest.approx(150.0 + sd0)
        # One reader supplies the value but cannot establish between-reader spread.
        assert out.loc[2, ["lo", "hi"]].isna().all()

    def test_min_readers_guard_is_per_word(self):
        out = cohort_word_profile(
            _tidy_words(), "text_id", "A", MEASURES["tfd"], min_readers=2
        )
        assert list(out["enough"]) == [True, True, False]
        assert list(
            cohort_word_profile(
                _tidy_words(), "text_id", "A", MEASURES["tfd"], min_readers=3
            )["enough"]
        ) == [False, False, False]
        # The guard flags rows, it never drops them.
        assert len(out) == 3

    def test_aggregates_within_each_participant_then_across_and_keeps_empty_words(
        self,
    ):
        # p1 read the text twice. The median within p1 (200) and then across
        # participants (125) differs from a median of the pooled values (100).
        words = pd.DataFrame(
            {
                "participant_id": ["p1", "p1", "p2", "p1", "p1", "p2"],
                "trial_id": ["t1", "t2", "t1", "t1", "t2", "t1"],
                "word_id": [1, 1, 1, 2, 2, 2],
                "total_fixation_duration_ms": [100.0, 300.0, 50.0, *[np.nan] * 3],
            }
        ).assign(text_id="A", text="w")
        out = cohort_word_profile(words, "text_id", "A", MEASURES["tfd"], agg="median")
        assert out["word_id"].tolist() == [1, 2]
        assert out.loc[0, "value"] == 125.0
        assert out.loc[0, "n"] == 2
        assert np.isnan(out.loc[1, "value"])
        assert out.loc[1, "n"] == 0
        assert not out.loc[1, "enough"]

    def test_iqr_band(self):
        out = cohort_word_profile(
            _tidy_words(), "text_id", "A", MEASURES["tfd"], spread="IQR"
        )
        assert (out.loc[1, "lo"], out.loc[1, "hi"]) == (350.0, 450.0)

    def test_sum_agg_totals_across_readers_and_bootstraps_the_band(self):
        out = cohort_word_profile(
            _tidy_words(), "text_id", "A", MEASURES["tfd"], agg="sum", spread="SD"
        )
        assert list(out["value"]) == [300.0, 800.0, 150.0]  # totals, not means
        # An SD of individual readers says nothing about their total, so the
        # band bootstraps the sum instead: resampling two readers from
        # {100, 200} can only total 200 / 300 / 400.
        assert (out.loc[0, "lo"], out.loc[0, "hi"]) == (200.0, 400.0)
        assert (out.loc[1, "lo"], out.loc[1, "hi"]) == (600.0, 1000.0)
        # One reader supplies the value but cannot establish between-reader spread.
        assert out.loc[2, ["lo", "hi"]].isna().all()

    def test_empty_returns_typed_columns(self):
        out = cohort_word_profile(_tidy_words(), "text_id", "nope", MEASURES["tfd"])
        assert out.empty
        assert list(out.columns) == [
            "word_id",
            "value",
            "lo",
            "hi",
            "n",
            "enough",
            "word_text",
        ]


class TestWordBoxAggregate:
    def test_geometry_plus_value_and_synthetic_identity(self):
        out = word_box_aggregate(_tidy_words(), "text_id", "A", MEASURES["tfd"])
        assert list(out["word_id"]) == [0, 1, 2]
        assert list(out["value"]) == [150.0, 400.0, 150.0]  # NaN skipped on word 2
        assert list(out["x"]) == [0.0, 20.0, 40.0]
        assert {"x", "y", "width", "height", "text"} <= set(out.columns)
        assert set(out["participant_id"]) == {"aggregate"}
        assert set(out["trial_id"]) == {"A"}

    def test_sum_agg_totals_across_readers(self):
        out = word_box_aggregate(
            _tidy_words(), "text_id", "A", MEASURES["tfd"], agg="sum"
        )
        assert list(out["value"]) == [300.0, 800.0, 150.0]

    def test_it_keeps_how_the_stimulus_drew_each_word(self):
        words = _tidy_words().assign(
            stimulus_font_px=32.0,
            stimulus_font_weight=700,
            stimulus_baseline_px=217.0,
            stimulus_center_px=425.0,
        )
        out = word_box_aggregate(words, "text_id", "A", MEASURES["tfd"])
        assert out["stimulus_baseline_px"].eq(217.0).all()
        assert out["stimulus_center_px"].eq(425.0).all()
        assert out["stimulus_font_weight"].eq(700).all()

    def test_rate_measure_becomes_a_share(self):
        out = word_box_aggregate(_tidy_words(), "text_id", "A", MEASURES["skip"])
        # Word 2 skipped by p1 only → 0.5; the others by nobody → 0.0.
        assert list(out["value"]) == [0.0, 0.0, 0.5]

    def test_missing_measure_or_geometry(self):
        assert word_box_aggregate(
            _tidy_words().drop(columns=["total_fixation_duration_ms"]),
            "text_id",
            "A",
            MEASURES["tfd"],
        ).empty
        no_geom = _tidy_words().drop(columns=["x", "y", "width", "height", "text"])
        assert word_box_aggregate(no_geom, "text_id", "A", MEASURES["tfd"]).empty


class TestWordMeasureVsFeature:
    def test_pairs_cohort_value_with_the_per_word_feature(self):
        out = word_measure_vs_feature(
            _tidy_words(), "text_id", "A", MEASURES["tfd"], "gpt2_surprisal"
        )
        assert list(out["word_id"]) == [0, 1, 2]
        assert list(out["value"]) == [150.0, 400.0, 150.0]
        assert list(out["feature"]) == [2.0, 8.0, 5.0]
        assert list(out["word_text"]) == ["the", "cat", "sat"]

    def test_categorical_feature_passes_through(self):
        out = word_measure_vs_feature(
            _tidy_words(), "text_id", "A", MEASURES["tfd"], "universal_pos"
        )
        assert list(out["feature"]) == ["DET", "NOUN", "VERB"]

    def test_letters_are_counted_from_the_words(self):
        words = _tidy_words().assign(
            text=["the,", "1995", "sat", "the,", "1995", "sat", "dog"]
        )
        counted = word_measure_vs_feature(
            words, "text_id", "A", MEASURES["tfd"], "word_letters"
        )
        # A number has no letter, so no length: the chart leaves it out.
        assert counted["feature"].tolist()[::2] == [3.0, 3.0]
        assert np.isnan(counted["feature"].iloc[1])
        own = word_measure_vs_feature(
            words.assign(word_letters=[4, 3, 3, 4, 3, 3, 3]),
            "text_id",
            "A",
            MEASURES["tfd"],
            "word_letters",
        )
        assert list(own["feature"]) == [4, 3, 3]

    @pytest.mark.parametrize(
        ("word", "letters"),
        [
            ("eleven.", 6),
            ("e\u0301te", 3),
            ("naïve", 5),
            ("שָׁלוֹם", 4),
            ("COVID-19", 5),
            ("1995", None),
            ("—", None),
            ("  ", None),
        ],
    )
    def test_a_words_letters(self, word, letters):
        from scanpath_studio.analysis.aggregation import word_letters

        (got,) = word_letters(pd.Series([word])).tolist()
        assert np.isnan(got) if letters is None else got == letters

    def test_missing_feature_column(self):
        out = word_measure_vs_feature(
            _tidy_words(), "text_id", "A", MEASURES["tfd"], "not_a_feature"
        )
        assert out.empty
        assert list(out.columns) == ["word_id", "value", "feature", "word_text"]

    def test_no_text_column_yields_no_word_text_at_all(self):
        # Without a `text` column the named-aggregation must not synthesize a
        # `word_text` key — pandas would fill it with the per-word row count,
        # and the hover label would read "2" instead of the word.
        w = _tidy_words().drop(columns=["text"])
        out = word_measure_vs_feature(
            w, "text_id", "A", MEASURES["tfd"], "gpt2_surprisal"
        )
        assert list(out.columns) == ["word_id", "value", "feature"]
        assert list(out["value"]) == [150.0, 400.0, 150.0]


class TestWordRateProfile:
    def test_rates_counts_and_guard(self):
        out = word_rate_profile(_tidy_words(), "text_id", "A", min_readers=2)
        assert list(out["word_id"]) == [0, 1, 2]
        assert list(out["skip_rate"]) == [0.0, 0.0, 0.5]  # p1 skipped word 2
        assert list(out["regression_in_rate"]) == [0.0, 1.0, 0.0]
        assert list(out["n_skip"]) == [2, 2, 2]
        assert list(out["n_regression_in"]) == [2, 2, 2]
        assert list(out["enough_skip"]) == [True, True, True]
        assert list(out["enough_regression_in"]) == [True, True, True]
        assert list(out["word_text"]) == ["the", "cat", "sat"]
        strict = word_rate_profile(_tidy_words(), "text_id", "A", min_readers=3)
        assert not strict["enough_skip"].any()
        assert not strict["enough_regression_in"].any()

    def test_min_readers_guard_counts_readers_not_rows(self):
        # p1 reads text A a second time: word 0 now has three rows but still
        # only two distinct readers, so a 3-reader guard must reject it.
        w = pd.concat([_tidy_words(), _tidy_words().head(1)], ignore_index=True)
        reference = cohort_word_profile(
            w, "text_id", "A", MEASURES["tfd"], min_readers=3
        )
        assert list(reference["n"]) == [2, 2, 1]  # the per-reader collapse
        assert not reference["enough"].any()
        out = word_rate_profile(w, "text_id", "A", min_readers=3)
        assert not out["enough_skip"].any()
        assert not out["enough_regression_in"].any()

    def test_missing_flag_columns_yield_nan_rates(self):
        w = _tidy_words().drop(columns=["first_pass_skip_flag", "regression_in_flag"])
        out = word_rate_profile(w, "text_id", "A")
        assert out["skip_rate"].isna().all()
        assert out["regression_in_rate"].isna().all()
        # Nobody reported either flag: no reader stands behind either rate.
        assert list(out["n_skip"]) == [0, 0, 0]
        assert not out["enough_skip"].any()

    def test_empty_returns_typed_columns(self):
        out = word_rate_profile(_tidy_words(), "text_id", "nope")
        assert out.empty
        assert list(out.columns) == [
            "word_id",
            "skip_rate",
            "regression_in_rate",
            "n_skip",
            "n_regression_in",
            "enough_skip",
            "enough_regression_in",
            "word_text",
        ]


class TestMissingIsNotFalse:
    """A supplied reading-measure flag left empty is no observation: it must
    not count as "no", nor as a reader behind the rate."""

    @staticmethod
    def _words():
        return pd.DataFrame(
            {
                "participant_id": ["p1", "p2"],
                "trial_id": ["t", "t"],
                "text_id": ["text", "text"],
                "word_id": [1, 1],
                "text": ["test", "test"],
                "first_pass_skip_flag": [0, np.nan],
                "regression_in_flag": [1, np.nan],
            }
        )

    def test_the_rate_counts_only_reporting_readers(self):
        out = word_rate_profile(self._words(), "text_id", "text", min_readers=2)
        row = out.iloc[0]
        assert row["skip_rate"] == 0.0 and row["regression_in_rate"] == 1.0
        assert row["n_skip"] == 1 and row["n_regression_in"] == 1
        assert not row["enough_skip"] and not row["enough_regression_in"]

    def test_normalization_keeps_the_missing_flags(self):
        from scanpath_studio.dataio import data

        raw = self._words().assign(x=100, y=100, width=50, height=20)
        words = data.normalize(
            TableKind.WORDS, raw, data.propose_word_schema(raw)
        ).frame
        assert words["first_pass_skip_flag"].isna().tolist() == [False, True]
        assert words["regression_in_flag"].isna().tolist() == [False, True]
        out = word_rate_profile(words, "text_id", "text", min_readers=2)
        row = out.iloc[0]
        # 1.0 among the readers who reported it — not 0.5 with p2 as a "no".
        assert row["regression_in_rate"] == 1.0
        assert row["n_regression_in"] == 1 and not row["enough_regression_in"]

    def test_eyelink_dot_is_missing_and_zero_is_false(self):
        from scanpath_studio.dataio import data

        flags = data.coerce_measure_flag(pd.Series(["0", "1", ".", "", None, "nan"]))
        assert flags.tolist()[:2] == [False, True]
        assert flags.isna().tolist() == [False, False, True, True, True, True]

    def test_operational_flags_still_read_missing_as_false(self):
        from scanpath_studio.dataio import data

        assert data.coerce_flag(pd.Series([1, np.nan])).tolist() == [True, False]

    def test_each_series_has_its_own_guard(self):
        # Two readers report skips for both words; only one reports
        # regressions for word 2 (no first pass).
        words = pd.DataFrame(
            {
                "participant_id": ["p1", "p1", "p2", "p2"],
                "text_id": "text",
                "word_id": [1, 2, 1, 2],
                "first_pass_skip_flag": pd.array(
                    [False, True, False, False], dtype="boolean"
                ),
                "regression_in_flag": pd.array(
                    [False, pd.NA, True, False], dtype="boolean"
                ),
            }
        )
        out = word_rate_profile(words, "text_id", "text", min_readers=2)
        assert out["enough_skip"].tolist() == [True, True]
        assert out["enough_regression_in"].tolist() == [True, False]

        # The page blanks the under-supported rate, keeps the word for the
        # other, and says which series lost what.
        from scanpath_studio.ui import corpus_tab

        class Host:
            captions: list = []

            def caption(self, text):
                self.captions.append(text)

        host = Host()
        shown = corpus_tab._apply_rate_min_readers(host, out, 2)
        assert shown["word_id"].tolist() == [1, 2]
        assert shown["skip_rate"].tolist() == [0.0, 0.5]
        assert shown["regression_in_rate"].isna().tolist() == [False, True]
        assert "regression-in rate for 1 word" in host.captions[0]
        assert "skip rate" not in host.captions[0]


# -----------------------------------------------------------------------------
# Per reader: one reader, many trials
# -----------------------------------------------------------------------------


class TestMeasureValues:
    def test_flat_values_with_nans_dropped(self):
        vals = measure_values(_tidy_words(), MEASURES["tfd"])
        assert sorted(vals) == [100.0, 150.0, 200.0, 300.0, 500.0, 900.0]

    def test_rates_coerced_to_floats_and_never_normalized(self):
        raw = measure_values(_tidy_words(), MEASURES["skip"])
        assert raw.dtype == np.dtype("float64")
        assert raw.sum() == 1.0 and raw.size == 7
        z = measure_values(_tidy_words(), MEASURES["skip"], normalize=True)
        np.testing.assert_array_equal(raw, z)

    def test_normalize_z_scores_within_reader(self):
        w = _tidy_words()
        # p1's two *observed* words → z = ±1/sqrt(2) about their own mean.
        one_reader = w[
            (w.participant_id == "p1") & w.total_fixation_duration_ms.notna()
        ]
        vals = measure_values(one_reader, MEASURES["tfd"], normalize=True)
        assert sorted(vals) == pytest.approx([-1 / np.sqrt(2), 1 / np.sqrt(2)])

    def test_normalize_keeps_the_same_observations_as_raw(self):
        raw = measure_values(_tidy_words(), MEASURES["tfd"])
        z = measure_values(_tidy_words(), MEASURES["tfd"], normalize=True)
        assert z.size == raw.size

    def test_missing_column_and_empty_frame(self):
        assert measure_values(_tidy_words(), MEASURES["sacc_amp"]).size == 0
        assert measure_values(pd.DataFrame(), MEASURES["tfd"]).size == 0
        assert measure_values(None, MEASURES["tfd"]).size == 0


class TestGroupTestUnit:
    """The unit of a group test is the reader: pooled words would count one
    reader's words as that many subjects (two readers giving n = 1 307 each
    and p ≈ 0)."""

    def test_one_value_per_reader(self):
        vals = reader_means(_tidy_fixations(), MEASURES["fix_dur"])
        # p1: mean(100, 150, 130); p2: mean(200, 180).
        assert sorted(vals) == pytest.approx(sorted([380 / 3, 190.0]))

    def test_no_reader_column_says_so(self):
        frame = _tidy_fixations().drop(columns=["participant_id"])
        assert reader_means(frame, MEASURES["fix_dur"]) is None

    def test_a_missing_measure_is_empty(self):
        assert reader_means(_tidy_fixations(), MEASURES["tfd"]).size == 0


def test_measured_zero_missing_time_and_unfixated_words_have_distinct_denominators():
    words = pd.DataFrame(
        {
            "participant_id": "p",
            "trial_id": "t",
            "text_id": "story",
            "word_id": [1, 2, 3],
            "first_fixation_duration_ms": [0.0, np.nan, 0.0],
            "n_fixations": [1, 1, 0],
            "first_pass_skip_flag": [False, np.nan, True],
            "total_fixation_duration_ms": [0.0, np.nan, 0.0],
        }
    )
    first = agg.corpus_overview(words, MEASURES["ffd"], "text").iloc[0]
    total = agg.corpus_overview(words, MEASURES["tfd"], "text").iloc[0]
    assert first["value"] == total["value"] == 0
    assert first["n_values"] == 1 and total["n_values"] == 2
    profile = agg.cohort_word_profile(words, "text_id", "story", MEASURES["ffd"])
    assert profile["n"].tolist() == [1, 0, 0]
    fixations = pd.DataFrame(
        {
            "participant_id": "p",
            "trial_id": "t",
            "word_id": [1, 2],
            "duration_ms": [0.0, np.nan],
        }
    )
    trial = agg.trial_summary_table(words, fixations).iloc[0]
    reader = agg.reader_summary(words, fixations, "p")
    for summary in (trial, reader):
        assert summary["n_fixations"] == 2 and summary["n_timed_fixations"] == 1
        assert summary["mean_fixation_ms"] == 0
        assert pd.isna(summary["total_fixation_ms"])
        assert pd.isna(summary["first_pass_ms"])
        assert (summary["skip_rate"], summary["n_skip"]) == (0.5, 2)
        assert "wpm" not in summary
    assert pd.isna(trial["reading_time_ms"])


class TestReaderViews:
    def test_trial_summary_table_includes_runs_and_reading_splits(self):
        words = _tidy_words().copy()
        words["is_correct"] = [True, True, True, False, False, False, True]
        table = trial_summary_table(words, _tidy_fixations())
        p1 = table[table.participant_id == "p1"].iloc[0]
        assert p1["n_fixations"] == 3
        assert p1["total_fixation_ms"] == pytest.approx(380.0)
        assert p1["mean_forward_saccade_px"] == pytest.approx(3.0)
        assert p1["nrun"] == 3
        assert p1["first_pass_ms"] == pytest.approx(250.0)
        assert p1["rereading_ms"] == pytest.approx(130.0)
        assert p1["refixation_rate"] == pytest.approx(0.0)
        assert p1["regression_in_rate"] == pytest.approx(1 / 3)
        assert p1["question_correct"] == 1.0

    def test_mean_forward_saccade_leaves_out_the_return_sweep(self):
        """The sweep to the next line advances in reading order but is a
        line-length leftward jump — "not a regression" is not "forward"."""
        words = pd.DataFrame(
            {
                "participant_id": ["p1"] * 4,
                "trial_id": ["t1"] * 4,
                "word_id": [0, 1, 2, 3],
                "text": ["aa", "bb", "cc", "dd"],
                "x": [0.0, 100.0, 0.0, 100.0],
                "y": [0.0, 0.0, 100.0, 100.0],
                "width": [50.0] * 4,
                "height": [40.0] * 4,
            }
        )
        fixations = pd.DataFrame(
            {
                "participant_id": ["p1"] * 4,
                "trial_id": ["t1"] * 4,
                "timestamp_ms": [0.0, 200.0, 400.0, 600.0],
                "duration_ms": [150.0] * 4,
                "word_id": [0.0, 1.0, 2.0, 3.0],
                "x": [25.0, 125.0, 25.0, 125.0],
                "y": [20.0, 20.0, 120.0, 120.0],
                # Into word 1: 100 px · the return sweep: ~141 px · into 3: 100.
                "saccade_amplitude": [np.nan, 100.0, 141.4, 100.0],
                "is_regression": [False] * 4,
            }
        )
        row = trial_summary_table(words, fixations).iloc[0]
        assert row["mean_forward_saccade_px"] == pytest.approx(100.0)
        assert row["mean_saccade_px"] == pytest.approx((100 + 141.4 + 100) / 3)

    def test_words_per_minute_counts_every_screens_words(self):
        """MultiplEYE restarts ``word_id`` on each page, so words are counted
        per screen: counting (trial, word) would fold two 3-word pages into 3
        words."""
        words = pd.DataFrame(
            {
                "participant_id": ["p1"] * 6,
                "trial_id": ["t1"] * 6,
                "screen_id": ["page_1"] * 3 + ["page_2"] * 3,
                "screen_index": [1] * 3 + [2] * 3,
                "word_id": [0, 1, 2, 0, 1, 2],
                "text": ["a", "b", "c", "d", "e", "f"],
                "x": [0.0, 20.0, 40.0] * 2,
                "y": [0.0] * 6,
                "width": [10.0] * 6,
                "height": [10.0] * 6,
            }
        )
        fixations = pd.DataFrame(
            {
                "participant_id": ["p1"] * 2,
                "trial_id": ["t1"] * 2,
                "screen_id": ["page_1", "page_2"],
                "screen_index": [1, 2],
                "timestamp_ms": [0.0, 300.0],
                "duration_ms": [300.0, 300.0],
                "word_id": [0.0, 0.0],
                "x": [2.0, 2.0],
                "y": [0.0, 0.0],
            }
        )
        s = reader_summary(words, fixations, "p1")
        assert s["wpm"] == pytest.approx(6 / (600 / 60000.0))

    def test_reader_summary_table_aggregates_trial_table_fields(self):
        words = _tidy_words().copy()
        words["is_correct"] = [True, True, True, False, False, False, True]
        table = reader_summary_table(words, _tidy_fixations())
        p1 = table[table.participant_id == "p1"].iloc[0]
        assert p1["total_fixation_ms"] == pytest.approx(380.0)
        assert p1["first_pass_ms"] == pytest.approx(250.0)
        assert p1["rereading_ms"] == pytest.approx(130.0)
        assert p1["n_question_correct"] == 1.0
        assert p1["comprehension_accuracy"] == 1.0

    def test_reader_vs_cohort_values(self):
        groups = reader_vs_cohort_values(_tidy_fixations(), "p1", MEASURES["fix_dur"])
        assert set(groups) == {"This participant", "Cohort"}
        np.testing.assert_array_equal(
            groups["This participant"], np.array([100.0, 150.0, 130.0])
        )
        np.testing.assert_array_equal(groups["Cohort"], np.array([200.0, 180.0]))

    def test_reader_vs_cohort_omits_an_empty_side(self):
        groups = reader_vs_cohort_values(
            _tidy_fixations(), "nobody", MEASURES["fix_dur"]
        )
        assert set(groups) == {"Cohort"}
        assert groups["Cohort"].size == 5

    def test_reader_summary_exact(self):
        s = reader_summary(_tidy_words(), _tidy_fixations(), "p1")
        assert s["participant_id"] == "p1"
        assert s["n_trials"] == 1
        assert s["n_fixations"] == 3
        assert s["mean_fixation_ms"] == pytest.approx(380 / 3)
        assert s["mean_saccade_px"] == pytest.approx(2.0)  # mean(3, 1); NaN skipped
        assert s["regression_rate"] == pytest.approx(1 / 3)
        assert s["skip_rate"] == pytest.approx(1 / 3)
        # 3 words over a 380 ms span (0 → 250 + 130).
        assert s["wpm"] == pytest.approx(3 / (380 / 60000.0))

    def test_reading_time_falls_back_to_summed_durations(self):
        fx = _tidy_fixations().drop(columns=["timestamp_ms"])
        s = reader_summary(_tidy_words(), fx, "p1")
        assert s["wpm"] == pytest.approx(3 / (380 / 60000.0))  # 100+150+130 = 380
        assert s["reading_time_source"] == agg.READING_TIME_ESTIMATED

    def test_cohort_summary_table_one_row_per_reader(self):
        t = cohort_summary_table(_tidy_words(), _tidy_fixations())
        assert list(t["participant_id"]) == ["p1", "p2"]
        assert list(t["n_fixations"]) == [3, 2]
        row = t[t.participant_id == "p1"].iloc[0]
        assert row["wpm"] == pytest.approx(3 / (380 / 60000.0))

    def test_reader_summary_for_a_reader_with_no_fixations(self):
        # p3 has word rows but no fixation stream: only the words-derived stat
        # is reported, and nothing is faked for the fixation-derived ones.
        assert reader_summary(_tidy_words(), _tidy_fixations(), "p3") == {
            "participant_id": "p3",
            "skip_rate": 0.0,
            "n_skip": 1,
        }

    def test_cohort_summary_reader_list_comes_from_the_fixations(self):
        # The reader list is taken from the FIRST frame carrying participant_id
        # (fixations, then words), so p3 — words-only — gets no row at all,
        # even though `reader_summary` happily builds one for it.
        table = cohort_summary_table(_tidy_words(), _tidy_fixations())
        assert list(table["participant_id"]) == ["p1", "p2"]
        # With no fixations at all the list falls back to the words frame.
        words_only = cohort_summary_table(_tidy_words(), pd.DataFrame())
        assert list(words_only["participant_id"]) == ["p1", "p2", "p3"]
        assert list(words_only["skip_rate"]) == pytest.approx([1 / 3, 0.0, 0.0])
        assert "n_fixations" not in words_only.columns

    def test_cohort_summary_table_participant_filter(self):
        t = cohort_summary_table(_tidy_words(), _tidy_fixations(), participants=["p2"])
        assert list(t["participant_id"]) == ["p2"]
        assert cohort_summary_table(
            _tidy_words(), _tidy_fixations(), participants=["nobody"]
        ).empty

    def test_metric_over_time_by_fixation_index(self):
        out = metric_over_time(_tidy_fixations(), MEASURES["fix_dur"])
        assert list(out["x"]) == [1, 2, 3]
        assert list(out["value"]) == [150.0, 165.0, 130.0]
        assert list(out["n"]) == [2, 2, 1]
        assert list(out["sem"]) == pytest.approx([50.0, 15.0, 0.0])

    def test_metric_over_time_filters_and_switches_axis(self):
        out = metric_over_time(
            _tidy_fixations(), MEASURES["fix_dur"], participant_id="p2"
        )
        assert list(out["x"]) == [1, 2]
        assert list(out["value"]) == [200.0, 180.0]
        by_time = metric_over_time(
            _tidy_fixations(), MEASURES["fix_dur"], by="timestamp_ms"
        )
        assert list(by_time["x"]) == [0.0, 100.0, 120.0, 250.0]
        assert list(by_time["value"]) == [150.0, 150.0, 180.0, 130.0]

    def test_metric_over_time_missing_axis_column(self):
        out = metric_over_time(_tidy_fixations(), MEASURES["fix_dur"], by="nope")
        assert out.empty and list(out.columns) == ["x", "value", "sem", "n"]

    def test_saccade_vs_duration_drops_nan_rows(self):
        out = saccade_vs_duration(_tidy_fixations())
        assert list(out["duration_ms"]) == [150.0, 130.0, 180.0]
        assert list(out["saccade_amplitude"]) == [3.0, 1.0, 4.0]
        one = saccade_vs_duration(_tidy_fixations(), participant_id="p1")
        assert len(one) == 2

    def test_saccade_vs_duration_missing_columns(self):
        out = saccade_vs_duration(_tidy_fixations().drop(columns=["saccade_amplitude"]))
        assert out.empty
        assert list(out.columns) == ["duration_ms", "saccade_amplitude"]

    def test_saccade_vs_duration_keeps_only_finite_pairs(self):
        fix = pd.DataFrame(
            {"duration_ms": [10, 20, np.inf], "saccade_amplitude": [np.inf, 0, 50]}
        )
        assert saccade_vs_duration(fix).values.tolist() == [[20, 0]]

    def test_progressive_regressive_counts(self):
        out = progressive_regressive_counts(_tidy_fixations())
        assert list(out["trial_id"]) == ["t1", "t2"]
        assert list(out["regressive"]) == [1, 0]
        assert list(out["progressive"]) == [2, 2]
        assert list(out["regression_share"]) == pytest.approx([1 / 3, 0.0])
        one = progressive_regressive_counts(_tidy_fixations(), participant_id="p2")
        assert list(one["trial_id"]) == ["t2"]

    def test_progressive_regressive_requires_is_regression(self):
        out = progressive_regressive_counts(
            _tidy_fixations().drop(columns=["is_regression"])
        )
        assert out.empty
        assert list(out.columns) == [
            "trial_id",
            "progressive",
            "regressive",
            "regression_share",
        ]

    def test_per_participant_trend(self):
        out = per_participant_trend(_trend_frame(), "duration_ms")
        assert list(out["participant_id"]) == ["p1", "p1", "p2"]
        assert list(out["trial_index"]) == [1, 2, 1]
        assert list(out["value"]) == [15.0, 40.0, 150.0]

    def test_per_participant_trend_missing_columns(self):
        out = per_participant_trend(_trend_frame().drop(columns=["trial_index"]), "x")
        assert out.empty
        assert list(out.columns) == ["participant_id", "trial_index", "value"]


class TestEnsureFixationEnrichment:
    def test_derives_regression_and_amplitude(self):
        fx = _tidy_fixations().drop(columns=["is_regression", "saccade_amplitude"])
        out = ensure_fixation_enrichment(fx)
        # p1 goes word 0 → 1 → 0: the third fixation is behind the running max.
        assert list(out["is_regression"]) == [False, False, True, False, False]
        # Amplitude = |Δx| along a flat line; the first fixation of a trial has none.
        amps = out["saccade_amplitude"].to_numpy()
        assert np.isnan(amps[0]) and np.isnan(amps[3])
        assert list(amps[[1, 2, 4]]) == pytest.approx([21.0, 19.0, 24.0])

    def test_passthrough_when_already_enriched_or_unassignable(self):
        already = _tidy_fixations()
        assert ensure_fixation_enrichment(already) is already
        no_words = _tidy_fixations().drop(columns=["is_regression", "word_id"])
        assert ensure_fixation_enrichment(no_words) is no_words
        empty = pd.DataFrame()
        assert ensure_fixation_enrichment(empty) is empty


class TestLandingPositions:
    def test_shared_layout_does_not_supply_an_individual_landing(self):
        from scanpath_studio.dataio.data import AOI_TRIAL_ID

        words = _tidy_words().assign(**{AOI_TRIAL_ID: "page"}, first_fix_x=100)
        assert not landing_positions(words).size
        values = landing_positions(words, _tidy_fixations(), participant_id="p1")
        assert list(values) == pytest.approx([0.2, 0.3])

    def test_from_precomputed_first_fix_x(self):
        # p1: word 0 lands at 2 px into a 10 px box → 0.2; word 1 at 23 − 20 → 0.3.
        # Word 2 is flagged skipped, so it contributes nothing.
        fracs = landing_positions(_tidy_words(), participant_id="p1")
        assert list(fracs) == pytest.approx([0.2, 0.3])

    def test_as_pixels(self):
        px = landing_positions(_tidy_words(), participant_id="p1", as_fraction=False)
        assert list(px) == pytest.approx([2.0, 3.0])

    def test_derived_from_fixations_matches_precomputed(self):
        w = _tidy_words().drop(columns=["first_fix_x"])
        derived = landing_positions(w, _tidy_fixations(), participant_id="p1")
        # The earliest fixation on each word: word 0 at x = 2 (not the later
        # revisit at x = 4), word 1 at x = 23.
        assert list(derived) == pytest.approx([0.2, 0.3])

    def test_pools_every_reader_when_unfiltered(self):
        # No participant filter → every non-skipped word of all three readers,
        # in row order: p1 (2, 3 px), p2 (1, 5, 4 px), p3 (3 px) over 10 px boxes.
        assert list(landing_positions(_tidy_words())) == pytest.approx(
            [0.2, 0.3, 0.1, 0.5, 0.4, 0.3]
        )

    def test_derived_ordering_falls_back_to_timestamp(self):
        w = _tidy_words().drop(columns=["first_fix_x"])
        fx = _tidy_fixations().drop(columns=["order_in_trial"])
        # Re-time p1 so the *revisit* of word 0 (x = 4) is now its earliest
        # fixation — the landing has to follow the clock, not the row order.
        fx["timestamp_ms"] = [250.0, 100.0, 0.0, 0.0, 120.0]
        assert list(landing_positions(w, fx, participant_id="p1")) == pytest.approx(
            [0.4, 0.3]
        )

    def test_a_landing_outside_the_box_is_not_clipped_onto_its_edge(self):
        """A first fixation the word got although it lies beside the box
        (an imported ``word_id``) keeps its position. Clipping would pile every
        such landing onto 0 or 1, where it reads as a fixation on the first or
        last letter."""
        w = _tidy_words().head(2).copy()
        w["first_fix_x"] = [-5.0, 33.0]  # boxes 0 → 10 and 20 → 30
        assert list(landing_positions(w)) == pytest.approx([-0.5, 1.3])

    def test_no_usable_source(self):
        w = _tidy_words().drop(columns=["first_fix_x"])
        assert landing_positions(w).size == 0
        assert landing_positions(pd.DataFrame(), pd.DataFrame()).size == 0


# -----------------------------------------------------------------------------
# Groups + group comparison
# -----------------------------------------------------------------------------


class TestGroupSelection:
    def test_group_mask_ands_columns_and_ors_values(self):
        w = _tidy_words()
        assert group_mask(w, {"difficulty_level": ["Adv"]}).sum() == 4  # p1 + p3
        assert group_mask(w, {"difficulty_level": ["Adv"], "text_id": ["A"]}).sum() == 3
        assert group_mask(w, {"text_id": ["A", "B"]}).sum() == 7
        assert group_mask(w, {}).all()  # empty spec → every row
        # Values are compared as strings, so a numeric column takes "0".
        assert group_mask(w, {"word_id": ["0"]}).sum() == 3
        # {} is unrestricted. A supplied field with no allowed values is empty.
        assert not group_mask(w, {"text_id": []}).any()
        assert not group_mask(w, {"nope": ["x"]}).any()
        assert group_mask(pd.DataFrame(), {"text_id": ["A"]}).empty

    def test_a_composite_key_matches_the_pair_not_each_part(self):
        """A trial-metadata cohort is a set of (reader, trial) readings.

        p1's t1 and p2's t2 must not also admit p1's t2 — which is what two
        independent column constraints would do."""
        w = pd.concat(
            [
                _tidy_words(),
                pd.DataFrame({"participant_id": ["p1"], "trial_id": ["t2"]}),
            ],
            ignore_index=True,
        )
        pairs = {("participant_id", "trial_id"): [("p1", "t1"), ("p2", "t2")]}
        mask = group_mask(w, pairs)
        assert mask.sum() == 6
        assert not mask.iloc[-1]  # p1 / t2
        # It ANDs with ordinary columns, and compares as strings.
        assert group_mask(w, {**pairs, "difficulty_level": ["Ele"]}).sum() == 3
        numeric = pd.DataFrame({"participant_id": ["p1", "p1"], "trial_id": [1, 2]})
        assert group_mask(
            numeric, {("participant_id", "trial_id"): [("p1", "2")]}
        ).tolist() == [
            False,
            True,
        ]
        # A frame missing a key column selects nothing, like a missing column.
        assert not group_mask(w.drop(columns=["trial_id"]), pairs).any()
        assert not group_mask(w, {("participant_id", "trial_id"): []}).any()

    def test_apply_group(self):
        w = _tidy_words()
        assert len(apply_group(w, {"text_id": ["A"]})) == 6
        assert set(apply_group(w, {"difficulty_level": ["Ele"]})["participant_id"]) == {
            "p2"
        }
        assert len(apply_group(w, {})) == 7
        empty = pd.DataFrame()
        assert apply_group(empty, {"text_id": ["A"]}) is empty

    def test_two_group_values(self):
        groups = two_group_values(
            _tidy_fixations(),
            MEASURES["fix_dur"],
            {"difficulty_level": ["Adv"]},
            {"difficulty_level": ["Ele"]},
            label_a="Adv",
            label_b="Ele",
        )
        assert set(groups) == {"Adv", "Ele"}
        np.testing.assert_array_equal(groups["Adv"], np.array([100.0, 150.0, 130.0]))
        np.testing.assert_array_equal(groups["Ele"], np.array([200.0, 180.0]))

    def test_two_group_values_omits_an_empty_group(self):
        groups = two_group_values(
            _tidy_fixations(),
            MEASURES["fix_dur"],
            {"difficulty_level": ["Adv"]},
            {"difficulty_level": ["Nope"]},
        )
        assert set(groups) == {"Group A"}

    def test_two_group_values_normalizes_within_reader(self):
        # Each reader is z-scored over their own values, so the two readers'
        # absolute levels (p1 ≈ 127 ms, p2 = 190 ms) stop driving the comparison.
        groups = two_group_values(
            _tidy_fixations(),
            MEASURES["fix_dur"],
            {"difficulty_level": ["Adv"]},
            {"difficulty_level": ["Ele"]},
            normalize=True,
        )
        assert groups["Group A"].mean() == pytest.approx(0.0)
        assert groups["Group A"].std(ddof=1) == pytest.approx(1.0)
        assert sorted(groups["Group B"]) == pytest.approx(
            [-1 / np.sqrt(2), 1 / np.sqrt(2)]
        )

    def test_normalizing_keeps_a_difference_inside_each_reader(self):
        # Both readers read both conditions. Each reader is z-scored once over
        # all their readings and the conditions are split afterwards, so the
        # slower condition stays above the reader's mean instead of both
        # conditions being centred on 0.
        frame = pd.DataFrame(
            {
                "participant_id": ["p1"] * 4 + ["p2"] * 4,
                "trial_id": ["hard", "hard", "easy", "easy"] * 2,
                "duration_ms": [300.0, 320.0, 200.0, 220.0, 600.0, 640.0, 400.0, 440.0],
            }
        )
        hard, easy = {"trial_id": ["hard"]}, {"trial_id": ["easy"]}
        shift = 50 / np.std([300.0, 320.0, 200.0, 220.0], ddof=1)
        groups = two_group_values(
            frame, MEASURES["fix_dur"], hard, easy, normalize=True
        )
        assert groups["Group A"].mean() == pytest.approx(shift)
        assert groups["Group B"].mean() == pytest.approx(-shift)
        bars = paired_group_summary(
            frame, [MEASURES["fix_dur"]], hard, easy, normalize=True
        )
        assert bars["value"].tolist() == pytest.approx([shift, -shift])
        assert bars["n_observations"].tolist() == [4, 4]


class TestGroupComparison:
    _SPEC_A = {"participant_id": ["p1"]}
    _SPEC_B = {"participant_id": ["p2"]}

    def test_group_word_difference(self):
        out = group_word_difference(
            _tidy_words(),
            "text_id",
            "A",
            MEASURES["tfd"],
            spec_a=self._SPEC_A,
            spec_b=self._SPEC_B,
        )
        assert list(out["word_id"]) == [0, 1, 2]
        assert list(out["a"]) == pytest.approx([100.0, 300.0, np.nan], nan_ok=True)
        assert list(out["b"]) == [200.0, 500.0, 150.0]
        assert list(out["diff"]) == pytest.approx([-100.0, -200.0, np.nan], nan_ok=True)
        assert list(out["n_a"]) == [1, 1, 0]
        assert list(out["n_b"]) == [1, 1, 1]
        # Word 2 has no A reader → below the guard even at min_readers=1.
        assert list(out["enough"]) == [True, True, False]
        assert list(out["word_text"]) == ["the", "cat", "sat"]

    def test_group_word_difference_guard(self):
        out = group_word_difference(
            _tidy_words(),
            "text_id",
            "A",
            MEASURES["tfd"],
            spec_a=self._SPEC_A,
            spec_b=self._SPEC_B,
            min_readers=2,
        )
        assert not out["enough"].any()  # one reader per group, guard wants two

    def test_group_word_difference_empty(self):
        out = group_word_difference(
            _tidy_words(),
            "text_id",
            "A",
            MEASURES["tfd"],
            spec_a={"participant_id": ["nobody"]},
            spec_b={"participant_id": ["also-nobody"]},
        )
        assert out.empty
        assert list(out.columns) == [
            "word_id",
            "a",
            "b",
            "diff",
            "n_a",
            "n_b",
            "enough",
            "word_text",
        ]

    def test_two_group_word_profiles(self):
        out = two_group_word_profiles(
            _tidy_words(),
            "text_id",
            "A",
            MEASURES["tfd"],
            spec_a=self._SPEC_A,
            spec_b=self._SPEC_B,
            label_a="P1",
            label_b="P2",
        )
        assert list(out.columns) == ["group", "word_id", "value"]
        assert list(out["group"]) == ["P1"] * 3 + ["P2"] * 3
        assert list(out["word_id"]) == [0, 1, 2] * 2
        np.testing.assert_allclose(out["value"], [100, 300, np.nan, 200, 500, 150])

    def test_two_group_word_profiles_empty(self):
        out = two_group_word_profiles(
            _tidy_words(),
            "text_id",
            "A",
            MEASURES["tfd"],
            spec_a={"participant_id": ["nobody"]},
            spec_b={"participant_id": ["also-nobody"]},
        )
        assert out.empty and list(out.columns) == ["group", "word_id", "value"]

    def test_paired_group_summary_values_without_error_bars(self):
        out = paired_group_summary(
            _tidy_fixations(),
            [MEASURES["fix_dur"]],
            {"difficulty_level": ["Adv"]},
            {"difficulty_level": ["Ele"]},
            label_a="Adv",
            label_b="Ele",
        )
        # No spread columns: a pooled-word SEM would overstate precision.
        assert list(out.columns) == ["measure", "group", "value", "n_observations"]
        assert list(out["measure"]) == ["Fixation duration", "Fixation duration"]
        assert list(out["group"]) == ["Adv", "Ele"]
        assert list(out["value"]) == pytest.approx([380 / 3, 190.0])
        assert list(out["n_observations"]) == [3, 2]

    def test_paired_group_summary_routes_each_measure_to_its_frame(self):
        out = paired_group_summary(
            pd.DataFrame(),
            [MEASURES["tfd"], MEASURES["fix_dur"]],
            {"difficulty_level": ["Adv"]},
            {"difficulty_level": ["Ele"]},
            words=_tidy_words(),
            fixations=_tidy_fixations(),
        )
        tfd = out[out.measure == "Total fixation duration — TFD"]
        # Adv words = p1 (100, 300) + p3 (900) → mean 433.33; Ele = p2's three.
        assert list(tfd["value"]) == pytest.approx([1300 / 3, 850 / 3])
        assert list(tfd["n_observations"]) == [3, 3]
        fix = out[out.measure == "Fixation duration"]
        assert list(fix["value"]) == pytest.approx([380 / 3, 190.0])

    def test_paired_group_summary_skips_a_measure_with_no_frame(self):
        out = paired_group_summary(
            _tidy_fixations(),
            [MEASURES["tfd"], MEASURES["fix_dur"]],
            {"difficulty_level": ["Adv"]},
            {"difficulty_level": ["Ele"]},
            words=_tidy_words(),
            fixations=None,
        )
        # Once either frame is supplied, `frame` stops being a fallback: the
        # fixation-level measure has no source and is dropped rather than being
        # silently read off the words frame.
        assert list(out["measure"]) == ["Total fixation duration — TFD"] * 2
        assert list(out["value"]) == pytest.approx([1300 / 3, 850 / 3])

    def test_group_mean_difference(self):
        a = np.array([1.0, 2, 3, 4, 5])
        b = np.array([3.0, 4, 5, 6, 7])
        res = group_mean_difference(a, b)
        assert res["mean_a"] == 3.0 and res["mean_b"] == 5.0
        assert res["mean_diff"] == pytest.approx(-2.0)
        assert res["n_a"] == 5 and res["n_b"] == 5
        # Both groups have sd = sqrt(2.5) → pooled sd = sqrt(2.5), d = -2/1.5811.
        assert res["cohen_d"] == pytest.approx(-2.0 / np.sqrt(2.5))

    def test_group_mean_difference_runs_no_significance_test(self):
        """The group comparison is descriptive: no test, no p-value."""
        res = group_mean_difference(np.arange(5.0), np.arange(5.0) + 1)
        assert set(res) == {"mean_a", "mean_b", "n_a", "n_b", "mean_diff", "cohen_d"}

    def test_group_mean_difference_ignores_nans(self):
        res = group_mean_difference(
            np.array([1.0, 2, 3, 4, 5, np.nan]), np.array([3.0, 4, 5, 6, 7])
        )
        assert res["n_a"] == 5 and res["mean_a"] == 3.0

    def test_group_mean_difference_tiny_and_empty_groups(self):
        res = group_mean_difference(np.array([1.0]), np.array([2.0]))
        assert np.isnan(res["cohen_d"])
        assert res["mean_diff"] == pytest.approx(-1.0)
        empty = group_mean_difference(np.array([]), np.array([]))
        assert empty["n_a"] == 0 and empty["n_b"] == 0
        assert np.isnan(empty["mean_a"]) and np.isnan(empty["mean_diff"])

    def test_cohen_d_nan_when_pooled_sd_zero(self):
        # Both groups internally constant but means differ → d is undefined;
        # 0.0 would falsely read as "no effect" next to a non-zero mean diff.
        res = group_mean_difference(np.array([1.0, 1, 1]), np.array([2.0, 2, 2]))
        assert res["mean_diff"] == -1.0
        assert np.isnan(res["cohen_d"])


# -----------------------------------------------------------------------------
# Per-text views are scoped to ONE screen
# -----------------------------------------------------------------------------


def _multipart_words() -> pd.DataFrame:
    """One text spread over two screens, word ids restarting on each.

    This is the MultiplEYE shape: ``text_id`` is the stimulus, a
    trial is the whole reading, and each page (and each comprehension-question
    screen) is a ``screen_id`` with its own ``word_id`` space **and its own
    coordinate space** — note that word 0 sits at x=0 on both screens.

    The two screens carry deliberately different values so a pooled aggregate is
    arithmetically distinguishable from either screen's own.
    """
    return pd.DataFrame(
        {
            "participant_id": ["p1", "p1", "p1", "p1", "p2", "p2", "p2", "p2"],
            "trial_id": ["t1", "t1", "t1", "t1", "t2", "t2", "t2", "t2"],
            "text_id": ["A"] * 8,
            "screen_id": [
                "page_1",
                "page_1",
                "question_9",
                "question_9",
                "page_1",
                "page_1",
                "question_9",
                "question_9",
            ],
            # Deliberately NOT in id order: the question screen was read second
            # by p1 and the ordering has to come from screen_index, not the name.
            "screen_index": [1, 1, 2, 2, 1, 1, 2, 2],
            "word_id": [0, 1, 0, 1, 0, 1, 0, 1],
            "x": [0.0, 20.0, 0.0, 20.0, 0.0, 20.0, 0.0, 20.0],
            "y": [0.0] * 8,
            "width": [10.0] * 8,
            "height": [10.0] * 8,
            "text": ["the", "cat", "Q1", "opt", "the", "cat", "Q1", "opt"],
            "total_fixation_duration_ms": [
                100.0,
                200.0,
                1000.0,
                2000.0,
                300.0,
                400.0,
                3000.0,
                4000.0,
            ],
            "first_pass_skip_flag": [False] * 8,
            "regression_in_flag": [False] * 8,
            "gpt2_surprisal": [2.0, 8.0, 1.0, 9.0, 2.0, 8.0, 1.0, 9.0],
        }
    )


class TestScreenScoping:
    """A ``word_id`` is unique only within a screen, so a per-text aggregate keyed
    on ``(text_id, word_id)`` would pool page 1's word 0 with the question
    screen's.
    """

    MEASURE = MEASURES["tfd"]

    def test_screens_are_listed_in_reading_order(self):
        assert text_screen_options(_multipart_words(), "text_id", "A") == [
            "page_1",
            "question_9",
        ]

    def test_a_single_screen_dataset_offers_nothing_to_pick(self):
        """Every non-multipart corpus: no `screen_id` column, no options, and the
        argument is inert — which is what keeps their figures byte-identical."""
        assert text_screen_options(_tidy_words(), "text_id", "A") == []

    def test_the_default_is_the_first_screen_not_every_screen(self):
        """A caller that names no screen gets one coherent screen, not a
        silently pooled average."""
        out = per_reader_word_measure(
            _multipart_words(), "text_id", "A", self.MEASURE, agg="mean"
        )
        p1 = out[out["participant_id"] == "p1"].set_index("word_id")["value"]
        # page_1 only: 100 / 200. Pooled with the question screen it would be
        # (100+1000)/2 = 550 and (200+2000)/2 = 1100.
        assert p1.loc[0] == pytest.approx(100.0)
        assert p1.loc[1] == pytest.approx(200.0)

    def test_picking_the_other_screen_changes_the_answer(self):
        out = per_reader_word_measure(
            _multipart_words(),
            "text_id",
            "A",
            self.MEASURE,
            agg="mean",
            screen_id="question_9",
        )
        p1 = out[out["participant_id"] == "p1"].set_index("word_id")["value"]
        assert p1.loc[0] == pytest.approx(1000.0)
        assert p1.loc[1] == pytest.approx(2000.0)

    def test_one_row_per_word_per_reader_not_one_per_screen(self):
        """Never two screens' worth of rows under one word axis."""
        out = per_reader_word_measure(
            _multipart_words(), "text_id", "A", self.MEASURE, agg="mean"
        )
        assert len(out) == 4  # 2 readers x 2 words on one screen
        assert sorted(out["word_id"].unique()) == [0, 1]

    def test_the_stimulus_tint_never_mixes_two_coordinate_spaces(self):
        """`word_box_aggregate` feeds `make_scanpath_figure`'s words-only path, so
        pooling would draw the question screen's boxes on top of page 1's — both
        sets start at x=0 on their own screen."""
        page = word_box_aggregate(_multipart_words(), "text_id", "A", self.MEASURE)
        assert list(page["text"]) == ["the", "cat"]
        question = word_box_aggregate(
            _multipart_words(), "text_id", "A", self.MEASURE, screen_id="question_9"
        )
        assert list(question["text"]) == ["Q1", "opt"]
        # One box per word on each screen — never one row per word with a
        # value averaged across two unrelated boxes.
        assert len(page) == len(question) == 2

    def test_the_cohort_band_and_rates_scope_too(self):
        words = _multipart_words()
        prof = cohort_word_profile(words, "text_id", "A", self.MEASURE)
        assert list(prof["word_text"]) == ["the", "cat"]
        rate = word_rate_profile(words, "text_id", "A")
        assert list(rate["word_text"]) == ["the", "cat"]

    def test_measure_vs_feature_scopes_too(self):
        out = word_measure_vs_feature(
            _multipart_words(),
            "text_id",
            "A",
            self.MEASURE,
            "gpt2_surprisal",
            screen_id="question_9",
        )
        assert sorted(out["feature"]) == [1.0, 9.0]

    def test_a_single_screen_frame_is_unchanged_by_the_new_argument(self):
        """Regression net for every non-multipart corpus."""
        words = _tidy_words()
        before = per_reader_word_measure(words, "text_id", "A", self.MEASURE)
        after = per_reader_word_measure(
            words, "text_id", "A", self.MEASURE, screen_id="anything"
        )
        pd.testing.assert_frame_equal(before, after)


def test_equal_group_labels_keep_both_groups():
    """The charts key series by label, so two cohorts both called "Control"
    must stay two: merged, B's values would replace A's."""
    words = pd.DataFrame(
        {
            "participant_id": ["p1", "p2"],
            "total_fixation_duration_ms": [100.0, 700.0],
        }
    )
    a, b = {"participant_id": ["p1"]}, {"participant_id": ["p2"]}
    groups = agg.two_group_values(
        words, agg.MEASURES["tfd"], a, b, label_a="Control", label_b="Control"
    )
    assert {k: v.tolist() for k, v in groups.items()} == {
        "Control (A)": [100.0],
        "Control (B)": [700.0],
    }
    assert agg.distinct_group_labels("Adv", "Ele") == ("Adv", "Ele")


def _aoi_only_groups_app():
    from scanpath_studio import api
    from scanpath_studio.ui.corpus_tab import CorpusContext, render_group_comparison_tab

    words, fixations = api.load_sample_data(names="canonical")
    render_group_comparison_tab(
        CorpusContext(words, fixations.iloc[:0], {}, 2560, 1440, 16, "Arial")
    )


def test_aoi_only_cohorts_count_their_readers():
    """Readers are not counted on the fixations alone, so a dataset of word
    measures does not read "0 reader(s)" beside charts drawn from its readers."""
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.shared.icons import md_literal

    at = AppTest.from_function(_aoi_only_groups_app).run(timeout=60)
    assert not at.exception, at.exception
    assert any(
        c.value.startswith(
            f"**Group A ({md_literal('difficulty_level = Adv')})**: 4 participants · "
            f"**Group B ({md_literal('difficulty_level = Ele')})**: 4 participants · **4 in both**"
        )
        for c in at.caption
    )


def test_cohort_word_comparisons_share_one_screen():
    """Both cohorts share one screen: if each chose its own first screen, A's
    page 1 and B's page 2 would be compared as the same word id."""
    words = pd.DataFrame(
        {
            "participant_id": ["p1", "p2", "p2"],
            "trial_id": ["t1", "t2", "t2"],
            "text_id": ["text"] * 3,
            "screen_id": ["page1", "page2", "page1"],
            "screen_index": [1, 2, 1],
            "word_id": [1, 1, 1],
            "text": ["apple", "banana", "apple"],
            "total_fixation_duration_ms": [100.0, 700.0, 300.0],
        }
    )
    tfd = agg.MEASURES["tfd"]
    a, b = {"participant_id": ["p1"]}, {"participant_id": ["p2"]}
    page1 = agg.group_word_difference(words, "text_id", "text", tfd, spec_a=a, spec_b=b)
    assert page1[["a", "b", "diff"]].to_dict("records") == [
        {"a": 100.0, "b": 300.0, "diff": -200.0}
    ]
    # On page 2 only B read: A is missing, never borrowed from page 1.
    page2 = agg.group_word_difference(
        words, "text_id", "text", tfd, spec_a=a, spec_b=b, screen_id="page2"
    )
    assert page2["n_a"].tolist() == [0] and page2["b"].tolist() == [700.0]
    profiles = agg.two_group_word_profiles(
        words, "text_id", "text", tfd, spec_a=a, spec_b=b, screen_id="page2"
    )
    assert profiles[["group", "value"]].values.tolist() == [["Group B", 700.0]]


class TestTimestampFreeReadingTime:
    """A fixation table with no onset column: normalization numbers the
    fixations 0, 1, 2, … so they still sort. Those are not milliseconds — the
    summaries lay the fixations end to end by duration and say it is an
    estimate, as the replay clock does."""

    @staticmethod
    def _load(drop_timestamps: bool = True):
        from scanpath_studio import api
        from tests.synthetic_data import (
            make_synthetic_fixations,
            make_synthetic_words,
        )

        fixations = make_synthetic_fixations()
        if drop_timestamps:
            fixations = fixations.drop(columns=["timestamp_ms"])
        return api.load_scanpath_data(make_synthetic_words(), fixations)

    def test_normalization_marks_the_made_up_timestamps(self):
        from scanpath_studio.dataio import data

        _, fixations = self._load()
        assert data.timestamps_synthesized(fixations)
        assert fixations["timestamp_ms"].tolist() == list(range(len(fixations)))

    def test_trial_summary_is_a_labelled_duration_estimate(self):
        words, fixations = self._load()
        row = agg.trial_summary_table(words, fixations).iloc[0]
        # 9 fixations totalling 960 ms over 6 words: not 205 ms / 1,756 wpm.
        assert row["reading_time_ms"] == pytest.approx(960.0)
        assert row["wpm"] == pytest.approx(6 / (960 / 60000.0))
        assert row["reading_time_source"] == agg.READING_TIME_ESTIMATED

    def test_reader_summary_says_so_too(self):
        words, fixations = self._load()
        row = agg.reader_summary_table(words, fixations).iloc[0]
        assert row["wpm"] == pytest.approx(375.0)
        assert row["reading_time_source"] == agg.READING_TIME_ESTIMATED

    def test_recorded_timestamps_are_the_recorded_span(self):
        from scanpath_studio.dataio import data

        words, fixations = self._load(drop_timestamps=False)
        assert not data.timestamps_synthesized(fixations)
        row = agg.trial_summary_table(words, fixations).iloc[0]
        assert row["reading_time_source"] == agg.READING_TIME_RECORDED

    def test_the_replay_clock_is_the_same_estimate(self):
        from scanpath_studio.analysis import measures

        _, fixations = self._load()
        ordered = fixations.sort_values("timestamp_ms")
        onsets = measures.fixation_clock(ordered)[0]
        durations = ordered["duration_ms"].to_numpy()
        assert onsets[-1] + durations[-1] == pytest.approx(960.0)

    def test_each_screen_is_its_own_estimate(self):
        from scanpath_studio.dataio import data

        fixations = pd.DataFrame(
            {
                "participant_id": "p",
                "trial_id": "t",
                "screen_id": ["a", "a", "b"],
                "screen_index": [1, 1, 2],
                "duration_ms": [100.0, 200.0, 400.0],
                "timestamp_ms": [0, 1, 2],
                data.TIMESTAMP_SYNTHESIZED: True,
            }
        )
        reading = agg._trial_reading_time_ms(fixations)
        assert reading.set_index("screen_id")["reading_time_ms"].to_dict() == {
            "a": 300.0,
            "b": 400.0,
        }
        assert set(reading["reading_time_source"]) == {agg.READING_TIME_ESTIMATED}

    def test_a_remap_that_keeps_the_stored_clock_keeps_the_mark(self):
        from scanpath_studio.dataio import data

        _, fixations = self._load()
        schema = data.propose_fixation_schema(fixations)
        assert schema["timestamp"] == "timestamp_ms"
        remapped = data.remap_normalized_frame(
            fixations, schema, kind="fixations"
        ).frame
        assert data.timestamps_synthesized(remapped)


class TestReaderPercentileAmongOthers:
    """Reading summary says "vs the other readers", so the selected reader is
    not part of the population it is ranked in."""

    cohort = pd.DataFrame(
        {"participant_id": ["p1", "p2", "p3"], "wpm": [100.0, 200.0, np.nan]}
    )

    def test_the_selected_reader_is_left_out(self):
        from scanpath_studio.ui.corpus_tab import _percentile_among_others

        # p2 against p1 alone: everyone else is lower → 100th, out of 1.
        assert _percentile_among_others(self.cohort, "p2", "wpm", 200.0) == (100.0, 1)
        assert _percentile_among_others(self.cohort, "p1", "wpm", 100.0) == (0.0, 1)

    def test_no_other_reader_with_a_value_means_no_percentile(self):
        from scanpath_studio.ui.corpus_tab import _percentile_among_others

        alone = self.cohort[self.cohort["participant_id"] == "p1"]
        assert _percentile_among_others(alone, "p1", "wpm", 100.0) == (None, 0)
        # p3 is in scope but has no value for this measure, so it is not counted.
        no_value = self.cohort[self.cohort["participant_id"] != "p2"]
        assert _percentile_among_others(no_value, "p1", "wpm", 100.0) == (None, 0)

    def test_ordinals(self):
        from scanpath_studio.ui.corpus_tab import _ordinal

        numbers = (0, 1, 2, 3, 11, 12, 13, 21, 22, 100)
        assert [_ordinal(n) for n in numbers] == [
            "0th",
            "1st",
            "2nd",
            "3rd",
            "11th",
            "12th",
            "13th",
            "21st",
            "22nd",
            "100th",
        ]


class TestMadeUpTimestampsStayInside:
    """The 0, 1, 2, … that stand in for a missing onset never leave the app
    under ``timestamp_ms``: read back, they would be recorded milliseconds."""

    def test_the_export_and_analyze_tables_drop_them(self):
        import io
        import zipfile

        from scanpath_studio import api
        from scanpath_studio.figures import export
        from tests.synthetic_data import make_synthetic_fixations, make_synthetic_words

        _, fixations = api.load_scanpath_data(
            make_synthetic_words(),
            make_synthetic_fixations().drop(columns=["timestamp_ms"]),
        )
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            export._write_table(zf, "fixations.csv", fixations, "csv")
        with zipfile.ZipFile(buf) as zf:
            header = zf.read("fixations.csv").decode().splitlines()[0].split(",")
        assert "timestamp_ms" not in header
        assert "duration_ms" in header

    def test_recorded_timestamps_are_kept(self):
        from scanpath_studio import api
        from scanpath_studio.dataio import data
        from tests.synthetic_data import make_synthetic_fixations, make_synthetic_words

        _, fixations = api.load_scanpath_data(
            make_synthetic_words(), make_synthetic_fixations()
        )
        assert "timestamp_ms" in data.shareable_frame(fixations).columns


def test_reader_weight_and_infinite_values_agree_across_stimulus_and_profile():
    words = pd.DataFrame(
        {
            "participant_id": ["A", "A", "B", "C", "D"],
            "trial_id": ["one", "again", "one", "one", "one"],
            "total_fixation_duration_ms": [100, 100, 700, np.inf, -np.inf],
        }
    ).assign(text_id="page", word_id=1, text="ink", x=10)
    args = (words, "text_id", "page", MEASURES["tfd"])
    profile = cohort_word_profile(*args, min_readers=3).iloc[0]
    assert profile["n"] == 2 and not profile["enough"]
    assert profile["value"] == word_box_aggregate(*args).iloc[0]["value"] == 400
    assert np.isinf(words["total_fixation_duration_ms"]).sum() == 2


def test_repeated_index_does_not_change_selected_screen():
    words = _multipart_words()
    expected = cohort_word_profile(words, "text_id", "A", MEASURES["tfd"])
    words.index = [0] * len(words)
    pd.testing.assert_frame_equal(
        cohort_word_profile(words, "text_id", "A", MEASURES["tfd"]), expected
    )


@pytest.mark.parametrize("agg", ["mean", "median", "sum"])
def test_bootstrap_batches_preserve_seeded_draw_order(agg):
    from scanpath_studio.analysis.aggregation import bootstrap_ci

    finite = np.arange(4001, dtype=float)
    sampled = np.random.default_rng(9).choice(finite, size=(53, len(finite)))
    expected = np.percentile(getattr(np, agg)(sampled, axis=1), [2.5, 97.5])
    actual = bootstrap_ci(
        np.append(finite, [np.inf, np.nan]), agg=agg, seed=9, n_boot=53
    )
    np.testing.assert_array_equal(actual, expected)


def test_difference_preserves_one_sided_and_conflicting_word_labels():
    words = pd.DataFrame(
        {
            "participant_id": ["A", "B", "B"],
            "word_id": [1, 1, 2],
            "text": ["old", "revised", "extra"],
            "total_fixation_duration_ms": [100, 200, 700],
        }
    ).assign(text_id="page")
    a, b = ({"participant_id": [reader]} for reader in ["A", "B"])
    for left, right in [(a, b), (b, a)]:
        rows = group_word_difference(
            words, "text_id", "page", MEASURES["tfd"], spec_a=left, spec_b=right
        ).set_index("word_id")
        assert rows.loc[2, "word_text"] == "extra" and pd.isna(rows.loc[2, "diff"])
        assert {rows.loc[1, "word_text"], rows.loc[1, "word_text_b"]} == {
            "old",
            "revised",
        }


def _answer_words():
    """Three readers of one screen: word 1 is "yes" for two of them and "no"
    for the third (answers drawn per reader); word 2 is "the" for all."""
    return pd.DataFrame(
        {
            "participant_id": ["p1", "p1", "p2", "p2", "p3", "p3"],
            "trial_id": ["t", "t", "t", "t", "t", "t"],
            "text_id": ["story"] * 6,
            "word_id": [1, 2, 1, 2, 1, 2],
            "text": ["yes", "the", "yes", "the", "no", "the"],
            "total_fixation_duration_ms": [100.0, 10.0, 200.0, 20.0, 900.0, 30.0],
        }
    )


def test_word_versions_split_only_readers_who_saw_different_words():
    words = _answer_words()
    assert agg.word_versions(words, "text_id", "story") == [
        (("p1", "t"), ("p2", "t")),
        (("p3", "t"),),
    ]
    same = words.assign(text=words["text"].replace("no", "yes"))
    assert agg.word_versions(same, "text_id", "story") == []
    # Omitting an ID or leaving its spelling blank both remove that word.
    for fewer in (
        same.drop(index=5),
        same.assign(text=same["text"].mask(same.index == 5)),
    ):
        assert agg.word_versions(fewer, "text_id", "story") == [
            (("p1", "t"), ("p2", "t")),
            (("p3", "t"),),
        ]
        table = agg.cohort_word_profile(fewer, "text_id", "story", MEASURES["tfd"])
        assert table["n"].tolist() == [2, 2]
        assert table["value"].tolist() == [150, 15]


def test_cohort_word_profile_pools_one_word_version():
    words, tfd = _answer_words(), MEASURES["tfd"]
    profile = agg.cohort_word_profile(words, "text_id", "story", tfd)
    first = profile.set_index("word_id")
    assert first.loc[1, ["value", "n", "word_text"]].tolist() == [150.0, 2, "yes"]
    other = agg.word_versions(words, "text_id", "story")[1]
    second = agg.cohort_word_profile(
        words, "text_id", "story", tfd, version=other
    ).set_index("word_id")
    assert second.loc[1, ["value", "n", "word_text"]].tolist() == [900.0, 1, "no"]
    pooled = agg.cohort_word_profile(
        words, "text_id", "story", tfd, version=agg.ALL_READINGS
    )
    assert pooled.set_index("word_id").loc[1, "n"] == 3


def test_group_word_difference_compares_one_shared_word_version():
    words = _answer_words().assign(group=["a", "a", "b", "b", "b", "b"])
    diff = agg.group_word_difference(
        words,
        "text_id",
        "story",
        MEASURES["tfd"],
        spec_a={"group": ["a"]},
        spec_b={"group": ["b"]},
    ).set_index("word_id")
    # Group b's "no" reader saw the other version, so b is p2 alone.
    assert diff.loc[1, ["a", "b", "n_b", "word_text"]].tolist() == [100, 200, 1, "yes"]


def test_a_reading_missing_a_disputed_word_has_its_own_version():
    words = pd.DataFrame(
        {
            "participant_id": ["p1", "p1", "p2", "p2", "p3", "p3", "p4", "p4"],
            "trial_id": ["t"] * 8,
            "text_id": ["story"] * 8,
            "word_id": [1, 2] * 4,
            "text": ["yes", "a", "yes", "a", "no", "b", "yes", ""],
        }
    )
    expected = [(("p1", "t"), ("p2", "t")), (("p3", "t"),), (("p4", "t"),)]
    assert agg.word_versions(words, "text_id", "story") == expected
    assert agg.word_versions(words.drop(index=7), "text_id", "story") == expected


@pytest.mark.parametrize("enriched", [False, True], ids=["raw", "enriched"])
def test_corpus_analysis_summaries_are_the_data_pages(enriched):
    """Corpus Analysis's trial, participant and sentence tables are the ones
    `derived_tables` builds for the Data page, Export and ``analyze``, on words
    that brought no skip measure too, and on the fixations as that page holds
    them (already assigned to words) or as loaded."""
    from scanpath_studio import api
    from scanpath_studio.dataio.data import frame_fingerprint
    from scanpath_studio.ui import corpus_tab

    words, fixations = api.load_sample_data(names="canonical")
    words = words.drop(columns=[c for c in words.columns if "skip" in c.lower()])
    expected = agg.derived_tables(words, fixations)
    # A downloaded table marks the combined screens; the page's pool has none.
    expected["sentence_measures"] = expected["sentence_measures"].drop(
        columns="combined_screen"
    )
    shown = (
        corpus_tab._enriched_corpus_fixations(fixations, words)
        if enriched
        else fixations
    )
    keys = frame_fingerprint(words), frame_fingerprint(shown)
    cohort, trials = corpus_tab._c_summary_tables(words, shown, *keys)
    built = {
        "trial_summary": trials,
        "reader_summary": cohort,
        "sentence_measures": corpus_tab._c_sentence_measures(words, shown, *keys),
    }
    for name, table in built.items():
        pd.testing.assert_frame_equal(
            table.reset_index(drop=True),
            expected[name].reset_index(drop=True),
            check_like=True,
            obj=name,
        )
    assert trials["skip_rate"].notna().any()
    # What the Per participant and Groups subtabs draw from, as loaded.
    cohort, trials = corpus_tab._corpus_summary_tables(words, fixations, key="test")
    pd.testing.assert_frame_equal(cohort, expected["reader_summary"], check_like=True)
    pd.testing.assert_frame_equal(trials, expected["trial_summary"], check_like=True)


def test_a_corpus_summary_keeps_its_inputs_out_of_the_per_trial_cache(monkeypatch):
    """A pool's summary reports its work, so its gated card shows, and leaves
    the measured words out of `compute_word_metrics`' per-trial cache, which is
    not sized for a corpus' worth of them per pool."""
    from scanpath_studio import api
    from scanpath_studio.dataio import data
    from scanpath_studio.dataio.data import frame_fingerprint
    from scanpath_studio.shared import progress
    from scanpath_studio.ui import corpus_tab

    words, fixations = api.load_sample_data(names="canonical")
    words = words.iloc[:-1]  # a pool no other test has cached
    reports, cached = [], []
    monkeypatch.setattr(progress, "report", lambda *a, **k: reports.append(a))
    monkeypatch.setattr(
        data, "_compute_word_metrics_cached", lambda *a, **k: cached.append(a)
    )
    keys = frame_fingerprint(words), frame_fingerprint(fixations)
    cohort, trials = corpus_tab._c_summary_tables(words, fixations, *keys)
    assert not cohort.empty and not trials.empty
    assert reports
    assert not cached


@pytest.mark.parametrize("shape", ["one text a reading", "two texts a reading"])
def test_per_text_rates_computed_from_fixations_match_the_whole_corpus_measures(
    shape,
):
    """With nothing supplied, Per text's skip and regression rates come from
    the fixations: the same flags the whole corpus' measures give the text's
    words, also when a reading holds several texts and the fixations carry no
    word id, so they are placed on words by position, and whatever the order
    of the rows."""
    from scanpath_studio import api
    from scanpath_studio.dataio.data import frame_fingerprint, measured_words
    from scanpath_studio.ui import corpus_tab

    words, fixations = api.load_sample_data(names="canonical")
    flags = [
        c for c in words.columns if "skip" in c.lower() or "regression" in c.lower()
    ]
    words = words.drop(columns=flags).sample(frac=1, random_state=0)
    text_col = "text_id"
    if shape == "two texts a reading":
        # The first half of each reading's words is one text, the rest another.
        order = words.groupby(["participant_id", "trial_id"])["word_id"].rank()
        size = words.groupby(["participant_id", "trial_id"])["word_id"].transform(
            "size"
        )
        words = words.assign(half=np.where(order <= size / 2, "a", "b"))
        fixations = fixations.drop(columns=["word_id"])
        text_col = "half"
    whole = measured_words(words, fixations).assign(
        **{text_col: words[text_col].to_numpy()}
    )
    keys = frame_fingerprint(words), frame_fingerprint(fixations)
    for text_id in words[text_col].drop_duplicates()[:2]:
        text_words = corpus_tab._c_text_measured_words(
            words, fixations, text_col, text_id, *keys
        )
        assert set(text_words[text_col].astype(str)) == {str(text_id)}
        flags = ["first_pass_skip_flag", "regression_in_flag"]
        mine = whole[whole[text_col] == text_id]
        assert text_words[flags].notna().any().all()
        pd.testing.assert_frame_equal(
            text_words[flags].reset_index(drop=True),
            mine[flags].reset_index(drop=True),
        )
        pd.testing.assert_frame_equal(
            agg.word_rate_profile(text_words, text_col, text_id),
            agg.word_rate_profile(mine, text_col, text_id),
        )


def test_a_literal_nan_in_the_passage_is_a_word():
    words = pd.DataFrame(
        {
            "participant_id": ["a", "a", "b", "b"],
            "trial_id": "t",
            "text_id": "story",
            "word_id": [1, 2, 1, 2],
            "text": ["nan", "reads", np.nan, "reads"],
        }
    )
    assert agg.word_versions(words, "text_id", "story") == [
        (("a", "t"),),
        (("b", "t"),),
    ]
