from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from scanpath_studio.analysis import alignment
from scanpath_studio.analysis.measures import (
    compute_per_word_measures,
    enrich_fixations,
)
from scanpath_studio.analysis.preprocessing import (
    add_text_direction,
    character_grid,
    materialize_runs,
    measure_sensitivity,
    preprocess_fixations,
    saccade_table,
    sentence_measures,
)
from scanpath_studio.figures.chart_axes import fixation_window
from scanpath_studio.figures.plots import discard_flagged_fixations


def test_disabled_preprocessing_is_identity(
    normalized_words_df, normalized_fixations_df
):
    result, report = preprocess_fixations(
        normalized_fixations_df, normalized_words_df, settings={"enabled": False}
    )
    assert result is normalized_fixations_df
    assert report.empty


def test_merge_short_fixation_preserves_duration_and_provenance(normalized_words_df):
    fixations = pd.DataFrame(
        {
            "participant_id": ["p1", "p1"],
            "trial_id": ["t1", "t1"],
            "timestamp_ms": [0, 40],
            "duration_ms": [40, 200],
            "x": [110, 115],
            "y": [60, 60],
            "word_id": [1, 1],
        }
    )
    processed, report = preprocess_fixations(
        fixations,
        normalized_words_df,
        settings={"enabled": True, "short_policy": "Merge"},
    )
    assert processed.loc[~processed["excluded"], "duration_ms"].sum() == 240
    assert processed["excluded_reason"].eq("merged_short").sum() == 1
    assert report.iloc[0]["n_merged"] == 1


def test_blink_adjacent_rows_are_soft_excluded(normalized_words_df):
    fixations = pd.DataFrame(
        {
            "participant_id": ["p1"] * 3,
            "trial_id": ["t1"] * 3,
            "timestamp_ms": [0, 100, 200],
            "duration_ms": [100, 100, 100],
            "x": [100, 110, 120],
            "y": [60, 60, 60],
            "word_id": [1, 1, 1],
            "is_blink": [False, True, False],
        }
    )
    processed, _ = preprocess_fixations(
        fixations,
        normalized_words_df,
        settings={"enabled": True, "discard_blink_adjacent": True},
    )
    assert processed["excluded"].all()
    assert set(processed["excluded_reason"]) == {"blink_adjacent"}


def test_recorded_blink_neighbours_are_soft_excluded(
    normalized_words_df, normalized_fixations_df
):
    """A table that leaves its blinks out can still flag the fixations beside
    them, and those flags stand."""
    fixations = normalized_fixations_df.assign(
        blink_before=[True, False, False], blink_after=[False, True, False]
    )
    processed, report = preprocess_fixations(
        fixations,
        normalized_words_df,
        settings={"enabled": True, "discard_blink_adjacent": True},
    )
    assert list(processed["blink_before"]) == [True, False, False]
    assert list(processed["blink_after"]) == [False, True, False]
    assert list(processed["excluded"]) == [True, True, False]
    assert report["n_blink_adjacent"].sum() == 2


def test_text_blink_flags_read_as_flags():
    """An export writing its flags as text ("." for missing) marks only the
    rows that say yes, not every row holding some text."""
    from scanpath_studio.dataio.data import normalize, propose_fixation_schema
    from scanpath_studio.dataio.data_fields import TableKind

    raw = pd.DataFrame(
        {
            "participant_id": ["p1"] * 3,
            "trial_id": ["t1"] * 3,
            "duration_ms": [100, 100, 100],
            "x": [100, 110, 120],
            "y": [60, 60, 60],
            "blink_before": [".", "0", "1"],
        }
    )
    fixations = normalize(TableKind.FIXATIONS, raw, propose_fixation_schema(raw)).frame
    processed, _ = preprocess_fixations(
        fixations,
        pd.DataFrame(),
        settings={"enabled": True, "discard_blink_adjacent": True},
    )
    assert list(processed["excluded"]) == [False, False, True]


def _reading(**columns) -> pd.DataFrame:
    """Five fixations of one reading, 100 ms apart."""
    return pd.DataFrame(
        {
            "participant_id": "p1",
            "trial_id": "t1",
            "timestamp_ms": [0, 100, 200, 300, 400],
            "order_in_trial": [1, 2, 3, 4, 5],
            "duration_ms": 100,
            "x": [100, 110, 120, 130, 140],
            "y": 60,
            **columns,
        }
    )


BLINK_ROW = [False, False, True, False, False]
BESIDE_IT = [False, True, True, True, False]


def test_near_a_blink_takes_the_fixations_beside_a_blink_row():
    from scanpath_studio.dataio.data import near_blink

    fixations = _reading(is_blink=BLINK_ROW)
    assert near_blink(fixations).tolist() == BESIDE_IT
    # In onset order, whatever the table's own.
    assert near_blink(fixations.iloc[[4, 2, 0, 3, 1]]).tolist() == [
        False,
        True,
        False,
        True,
        True,
    ]
    # Never across two trials.
    split = fixations.assign(trial_id=["t1", "t1", "t1", "t2", "t2"])
    assert near_blink(split).tolist() == [False, True, True, False, False]


@pytest.mark.parametrize("order", [[0, 1, 2, 3, 4, 5], [0, 2, 4, 1, 3, 5]])
def test_a_blink_marks_the_fixations_of_its_own_eye(order):
    """Whether the table lists the eyes interleaved or one after the other."""
    from scanpath_studio.dataio.data import near_blink

    both = pd.DataFrame(
        {
            "participant_id": "p1",
            "trial_id": "t1",
            "eye": ["L", "R"] * 3,
            "timestamp_ms": [0, 5, 100, 105, 200, 205],
            "is_blink": [False, False, True, False, False, False],
        }
    )
    marked = near_blink(both.iloc[order]).sort_index()
    assert marked.tolist() == [True, False, True, False, True, False]


def test_the_saccade_table_knows_the_blinks_without_preprocessing():
    around = ["NONE", "AFTER", "BEFORE", "NONE", "NONE"]
    recorded = saccade_table(_reading(blink_around=around))
    assert recorded["blink_before"].tolist() == [False, True, False, False]
    assert recorded["blink_after"].tolist() == [False, True, False, False]


def test_data_viewer_blink_around_places_the_blink():
    """`AFTER` is a blink after the fixation, so the fixation is before it."""
    from scanpath_studio.dataio.data import (
        blink_flags,
        near_blink,
        normalize,
        propose_fixation_schema,
    )
    from scanpath_studio.dataio.data_fields import TableKind

    raw = pd.DataFrame(
        {
            "RECORDING_SESSION_LABEL": "p1",
            "TRIAL_INDEX": 1,
            "CURRENT_FIX_INDEX": [1, 2, 3, 4, 5],
            "CURRENT_FIX_START": [0, 200, 400, 600, 800],
            "CURRENT_FIX_DURATION": 150,
            "CURRENT_FIX_X": [100, 110, 120, 130, 140],
            "CURRENT_FIX_Y": 60,
            "CURRENT_FIX_BLINK_AROUND": ["NONE", "AFTER", "BOTH", "BEFORE", "."],
        }
    )
    fixations = normalize(TableKind.FIXATIONS, raw, propose_fixation_schema(raw)).frame
    assert (
        fixations["blink_around"].tolist() == raw["CURRENT_FIX_BLINK_AROUND"].tolist()
    )
    assert near_blink(fixations).tolist() == BESIDE_IT
    flags = blink_flags(fixations)
    assert flags["blink_before"].tolist() == [False, True, True, False, False]
    assert flags["blink_after"].tolist() == [False, False, True, True, False]
    processed, _ = preprocess_fixations(
        fixations,
        pd.DataFrame(),
        settings={"enabled": True, "discard_blink_adjacent": True},
    )
    assert processed["excluded"].tolist() == BESIDE_IT
    # The table has no blink rows, so it gives no blink count.
    assert "is_blink" not in processed


@pytest.mark.parametrize(
    "leave_out",
    [
        lambda f: fixation_window(f, 4, 5),
        # The blink row is the short one.
        lambda f: discard_flagged_fixations(
            f, pd.DataFrame(), {"short": {"mode": "Hide", "threshold_ms": 80}}
        ),
    ],
    ids=["window", "hide"],
)
def test_near_a_blink_is_settled_before_rows_are_left_out(leave_out):
    from scanpath_studio.dataio.data import drop_internal_columns, near_blink

    fixations = _reading(is_blink=BLINK_ROW, duration_ms=[100, 100, 40, 100, 100])
    columns = list(fixations)
    left = leave_out(fixations)
    whole = pd.Series(BESIDE_IT, index=fixations.index)
    assert len(left) < len(fixations)
    assert near_blink(left).tolist() == whole[left.index].tolist()
    # Neither the reading nor what is exported of it gains a column.
    assert list(fixations) == columns
    assert set(drop_internal_columns(left)) == set(columns)


def test_the_import_screen_keeps_columns_other_views_work_from():
    from scanpath_studio.dataio.data import FIX_OPTIONAL_FIELDS, categorize_columns
    from scanpath_studio.ui.wizard import _keep_options

    header = pd.DataFrame(
        columns=[
            "CURRENT_FIX_BLINK_AROUND",
            "blink",
            "is_fixation_adjusted",
            "NEXT_SAC_AMPLITUDE",
        ]
    )
    found = categorize_columns(header, {}, FIX_OPTIONAL_FIELDS)["detected_optional"]
    kept = _keep_options(found, [], mapped=set(), sample=header).default
    assert set(kept) == {"CURRENT_FIX_BLINK_AROUND", "blink", "is_fixation_adjusted"}


def test_run_structure_marks_word_revisits(normalized_fixations_df):
    fixations = normalized_fixations_df.copy()
    fixations["word_id"] = [1, 2, 1]
    runs = materialize_runs(fixations)
    assert list(runs["word_run"].astype(int)) == [1, 1, 2]
    assert list(runs["reread"]) == [False, False, True]


def test_excluded_rows_do_not_create_runs_saccades_or_summary_counts(
    normalized_words_df,
):
    from scanpath_studio.analysis.aggregation import trial_summary_table

    fixations = pd.DataFrame(
        {
            "participant_id": ["p1"] * 3,
            "trial_id": ["t1"] * 3,
            "timestamp_ms": [0.0, 40.0, 280.0],
            "duration_ms": [40.0, 240.0, 100.0],
            "x": [100.0, 110.0, 300.0],
            "y": [60.0, 60.0, 60.0],
            "word_id": [1.0, 1.0, 2.0],
            "excluded": [True, False, False],
        }
    )
    runs = materialize_runs(fixations)
    assert pd.isna(runs.loc[0, "word_run"])
    assert runs.loc[1:, "word_run"].notna().all()
    saccades = saccade_table(runs, words=normalized_words_df)
    assert len(saccades) == 1
    summary = trial_summary_table(normalized_words_df, runs).iloc[0]
    assert summary["n_fixations"] == 2
    assert summary["total_fixation_ms"] == 340


def test_new_word_measures_include_landing_second_pass_and_regression_count(
    normalized_words_df, normalized_fixations_df
):
    revisit = normalized_fixations_df.iloc[[0]].copy()
    revisit["timestamp_ms"] = 700
    revisit["duration_ms"] = 150
    fixations = pd.concat([normalized_fixations_df, revisit], ignore_index=True)
    measured = compute_per_word_measures(fixations, normalized_words_df)
    first = measured.set_index("word_id").loc[1]
    assert first["regression_in_count"] == 1
    assert first["second_pass_duration_ms"] == 150
    assert np.isfinite(first["initial_landing_position"])


def test_rtl_detection_character_grid_and_landing_direction():
    words = pd.DataFrame(
        {
            "participant_id": ["p"],
            "trial_id": ["t"],
            "text_id": ["x"],
            "word_id": [1],
            "text": ["שלום"],
            "line_idx": [0],
            "x": [100.0],
            "y": [50.0],
            "width": [80.0],
            "height": [30.0],
        }
    )
    directed = add_text_direction(words)
    assert bool(directed.iloc[0]["right_to_left"])
    chars = character_grid(directed)
    assert list(chars["letternum"]) == [4, 3, 2, 1]
    assert list(chars["letword"]) == [4, 3, 2, 1]
    assert "letline" in chars
    # Physical left-to-right boxes contain the logical word in reverse order.
    assert "".join(chars.sort_values("x")["character"]) == "םולש"


def test_each_character_is_centred_in_its_share_of_the_word_box():
    words = pd.DataFrame(
        {
            "participant_id": ["p"],
            "trial_id": ["t"],
            "word_id": [1],
            "text": ["abc"],
            "line_idx": [0],
            "x": [0.0],
            "y": [0.0],
            "width": [30.0],
            "height": [20.0],
        }
    )
    chars = character_grid(words)
    assert chars["center_x"].tolist() == [5.0, 15.0, 25.0]


def test_sentence_and_saccade_tables(normalized_words_df, normalized_fixations_df):
    words = normalized_words_df.copy()
    words["text"] = ["One", "sentence.", "Next!"]
    fixations = enrich_fixations(normalized_fixations_df)
    sentences = sentence_measures(words, fixations)
    assert set(sentences["sentence_id"]) == {1, 2}
    saccades = saccade_table(fixations, pixels_per_degree=50, words=words)
    assert len(saccades) == len(fixations) - 1
    assert saccades["amplitude_deg"].notna().all()
    assert {"angle", "launch_letter", "landing_letter"} <= set(saccades)


def test_peak_velocity_uses_only_sample_pairs_inside_each_saccade_and_screen():
    fixes = pd.DataFrame(
        {
            "participant_id": "p",
            "trial_id": "t",
            "screen_id": "a",
            "timestamp_ms": [0, 10, 20],
            "duration_ms": 5,
            "x": [0, 10, 20],
            "y": 0,
        }
    )
    gaze = pd.DataFrame(
        {
            "participant_id": "p",
            "trial_id": "t",
            "screen_id": "a",
            "timestamp_ms": [15, 6, 4, 10, 5, 11, 6],
            "x": [0, 3, -900, 6, 0, 900, 3],
            "y": [0, 4, 0, 8, 0, 0, 4],
        }
    )
    result = saccade_table(
        pd.concat([fixes, fixes.assign(screen_id="b")]),
        pixels_per_degree=50,
        raw_gaze=pd.concat(
            [gaze, gaze.assign(screen_id="b", x=2 * gaze.x, y=2 * gaze.y)]
        ),
    )
    np.testing.assert_allclose(
        result["peak_velocity_deg_s"], [100, np.nan, 200, np.nan]
    )


def test_peak_speed_uses_one_eye_and_never_spans_a_missing_position_or_unassigned_screen():
    fix = pd.DataFrame(
        {
            "participant_id": "p",
            "trial_id": "t",
            "screen_id": "page",
            "timestamp_ms": [0, 4],
            "duration_ms": 1,
            "x": [0, 30],
            "y": 0,
            "eye": "L",
        }
    )
    left = pd.DataFrame(
        {
            "participant_id": "p",
            "trial_id": "t",
            "screen_id": "page",
            "timestamp_ms": [1, 2, 3, 4],
            "x": [29, 30, 30.5, 31],
            "y": 0,
            "eye": "Left",
        }
    )
    gaze = pd.concat([left, left.assign(x=[200, 300, 400, 500], eye="Right")])

    def peak(events, samples):
        return saccade_table(events, raw_gaze=samples, pixels_per_degree=50)[
            "peak_velocity_deg_s"
        ].item()

    assert peak(fix, gaze) == 20
    assert np.isnan(peak(fix, left.assign(x=[29, np.nan, 30.5, 31])))
    assert np.isnan(peak(fix.drop(columns="eye"), gaze))
    assert np.isnan(peak(fix, gaze.drop(columns="screen_id")))
    assert np.isnan(peak(fix.assign(_timestamp_synthesized=True), gaze))
    right = fix.assign(eye="R", x=[10, 40])
    both = saccade_table(pd.concat([fix, right]), raw_gaze=gaze, pixels_per_degree=50)
    assert both.set_index("eye").peak_velocity_deg_s.to_dict() == {"L": 20, "R": 2000}
    uncalibrated = saccade_table(fix, raw_gaze=gaze, pixels_per_degree=-50)
    assert uncalibrated[["peak_velocity_deg_s", "amplitude_deg"]].isna().all().all()
    assert np.isnan(peak(fix, left.assign(timestamp_ms=[1, np.nan, 4, 4])))


def test_peak_speed_is_unknown_for_a_saccade_holding_a_tracking_gap():
    # Two saccades; the first spans a blink whose edges the lid distorts into
    # off-screen jumps that never touch a missing sample.
    fix = pd.DataFrame(
        {
            "participant_id": "p",
            "trial_id": "t",
            "timestamp_ms": [0, 20, 40],
            "duration_ms": 5,
            "x": [0, 10, 20],
            "y": 0,
        }
    )
    samples = pd.DataFrame(
        {
            "participant_id": "p",
            "trial_id": "t",
            "timestamp_ms": [*range(5, 21), *range(25, 41)],
            "x": [0, 1, 3, 400, -300, *[np.nan] * 6, 900, 50, 12, 10, 10]
            + [10, 11, 13, 15, 17, 19, 20, *[20] * 9],
            "y": 0,
        }
    )
    peaks = saccade_table(fix, raw_gaze=samples, pixels_per_degree=50)
    assert np.isnan(peaks["peak_velocity_deg_s"].iloc[0])
    assert peaks["peak_velocity_deg_s"].iloc[1] == 40


def test_peak_speed_resolves_legacy_fixation_onsets_before_exclusions():
    fix = pd.DataFrame(
        {
            "participant_id": "p",
            "trial_id": "t",
            "timestamp_ms": range(6),
            "x": range(6),
            "y": 10,
            "duration_ms": 2,
            "excluded": [False, True, True, True, True, False],
        }
    )
    samples = fix[["participant_id", "trial_id", "timestamp_ms", "x", "y"]]
    peaks = saccade_table(
        fix, raw_gaze=samples, pixels_per_degree=50
    ).peak_velocity_deg_s
    assert len(peaks) == 1 and peaks.isna().all()


def test_saccade_duration_is_gap_after_fixation_and_uses_canonical_line_idx():
    fixations = pd.DataFrame(
        {
            "participant_id": ["p", "p"],
            "trial_id": ["t", "t"],
            "timestamp_ms": [100.0, 380.0],
            "duration_ms": [250.0, 200.0],
            "x": [10.0, 30.0],
            "y": [10.0, 20.0],
            "line_idx": [2, 3],
        }
    )
    row = saccade_table(fixations).iloc[0]
    assert row["duration_ms"] == 30.0
    assert row["launch_line"] == 2
    assert row["landing_line"] == 3


def test_cleaning_report_has_after_counts_reason_percentages_and_terminal_merge_drop(
    normalized_words_df,
):
    fixations = pd.DataFrame(
        {
            "participant_id": ["p1", "p1"],
            "trial_id": ["t1", "t1"],
            "timestamp_ms": [0, 200],
            "duration_ms": [200, 40],
            "x": [1000, 10],
            "y": [60, 60],
            "word_id": [1, 2],
        }
    )
    processed, report = preprocess_fixations(
        fixations,
        normalized_words_df,
        settings={"enabled": True, "short_policy": "Merge"},
    )
    assert processed.iloc[-1]["excluded_reason"] == "short_unmerged"
    row = report.iloc[0]
    assert row["n_fixations_after"] == 1
    assert row["short_discarded_pct"] == 0.5
    assert {"blink_adjacent_pct", "merged_pct"} <= set(report)


def test_sentence_lookback_and_lookfrom_are_distinct_paths():
    words = pd.DataFrame(
        {
            "participant_id": ["p"] * 3,
            "trial_id": ["t"] * 3,
            "text_id": ["text"] * 3,
            "word_id": [1, 2, 3],
            "sentence_id": [1, 2, 3],
            "text": ["One.", "Two.", "Three."],
            "line_idx": [0, 0, 0],
            "x": [0.0, 100.0, 200.0],
            "y": [0.0, 0.0, 0.0],
            "width": [80.0] * 3,
            "height": [20.0] * 3,
        }
    )
    sequence = [1, 2, 1, 2, 3, 2]
    fixations = pd.DataFrame(
        {
            "participant_id": ["p"] * len(sequence),
            "trial_id": ["t"] * len(sequence),
            "word_id": sequence,
            "timestamp_ms": np.arange(len(sequence)) * 100.0,
            "duration_ms": [80.0] * len(sequence),
            "x": [words.set_index("word_id").loc[w, "x"] + 10 for w in sequence],
            "y": [10.0] * len(sequence),
        }
    )
    sentence_two = sentence_measures(words, fixations).set_index("sentence_id").loc[2]
    assert sentence_two["lookback_n_fixations"] == 1
    assert sentence_two["lookfrom_n_fixations"] == 1
    assert sentence_two["firstpass_reread_n_fixations"] == 1


def test_an_off_text_fixation_is_in_no_sentence_beside_a_word_with_no_id():
    """The fixation → sentence join must not match a fixation on no word to a
    word with no id (pandas joins NaN to NaN), crediting it to that sentence."""
    words = pd.DataFrame(
        {
            "participant_id": ["p"] * 2,
            "trial_id": ["t"] * 2,
            "word_id": [1.0, np.nan],
            "sentence_id": [1, 2],
            "text": ["One.", "Two."],
            "line_idx": [0, 0],
            "x": [0.0, 100.0],
            "y": [0.0, 0.0],
            "width": [80.0] * 2,
            "height": [20.0] * 2,
        }
    )
    fixations = pd.DataFrame(
        {
            "participant_id": ["p"] * 2,
            "trial_id": ["t"] * 2,
            "word_id": [1.0, np.nan],
            "timestamp_ms": [0.0, 100.0],
            "duration_ms": [80.0, 90.0],
            "x": [10.0, 500.0],
            "y": [10.0, 300.0],
        }
    )
    table = sentence_measures(words, fixations).set_index("sentence_id")
    assert table.loc[1, "total_n_fixations"] == 1
    assert table.loc[2, "total_n_fixations"] == 0


def test_sensitivity_is_trial_scoped():
    words = pd.DataFrame(
        {
            "participant_id": [17] * 4,
            "trial_id": ["a", "a", "b", "b"],
            "word_id": [1, 2, 1, 2],
            "text": ["a", "b", "a", "b"],
            "line_idx": [0, 1, 0, 1],
            "x": [0.0, 0.0, 0.0, 0.0],
            "y": [0.0, 100.0, 1000.0, 1100.0],
            "width": [20.0] * 4,
            "height": [20.0] * 4,
        }
    )
    fixations = pd.DataFrame(
        {
            "participant_id": [17] * 4,
            "trial_id": ["a", "a", "b", "b"],
            "timestamp_ms": [0.0, 100.0, 0.0, 100.0],
            "duration_ms": [80.0] * 4,
            "x": [10.0] * 4,
            "y": [10.0, 110.0, 1010.0, 1110.0],
            "word_id": [1, 2, 1, 2],
        }
    )
    _, report = measure_sensitivity(words, fixations, methods=("attach", "slice"))
    assert len(report) == 4
    assert set(report["participant_id"]) == {17}
    assert set(report["trial_id"]) == {"a", "b"}


def test_slice_consensus_and_sensitivity_are_available(
    normalized_words_df, normalized_fixations_df
):
    words = pd.concat(
        [
            normalized_words_df.assign(y=40, line_idx=0),
            normalized_words_df.assign(word_id=[4, 5, 6], y=140, line_idx=1),
        ],
        ignore_index=True,
    )
    for method in ("slice", "consensus"):
        corrected, assigned = alignment.correct(
            normalized_fixations_df, words, method=method
        )
        assert assigned.notna().all()
        assert "y_correction" in corrected
    combined, report = alignment.correction_sensitivity(normalized_fixations_df, words)
    assert "assignment_disagreement" in combined
    assert set(report["algorithm"]) == {"attach", "slice", "consensus"}


def test_letter_position_is_exact_and_scoped_to_the_right_reader():
    """The lookup is one pre-built index rather than a per-fixation scan of the
    whole words frame, so the arithmetic and the scoping are pinned.

    Two readers share the word ids but not the geometry, which is what a
    per-reader words table looks like (MultiplEYE ships one). A lookup that
    dropped the identity columns would score both saccades off reader ``a``'s
    boxes and still look plausible.
    """
    words = pd.DataFrame(
        {
            "participant_id": ["a", "b"],
            "trial_id": ["t", "t"],
            "word_id": [1.0, 1.0],
            "text": ["abcde", "abcde"],  # 5 characters
            "x": [100.0, 500.0],
            "y": [10.0, 10.0],
            "width": [50.0, 50.0],  # → 10 px per character
            "height": [20.0, 20.0],
        }
    )
    fixations = pd.DataFrame(
        {
            "participant_id": ["a", "a", "b", "b"],
            "trial_id": ["t", "t", "t", "t"],
            "timestamp_ms": [0.0, 100.0, 0.0, 100.0],
            "duration_ms": [50.0, 50.0, 50.0, 50.0],
            # 25 px into a 50 px word == halfway == character 3.5 (1-based).
            "x": [125.0, 105.0, 525.0, 505.0],
            "y": [10.0, 10.0, 10.0, 10.0],
            "word_id": [1.0, 1.0, 1.0, 1.0],
        }
    )
    saccades = saccade_table(fixations, words=words).set_index("participant_id")

    assert saccades.loc["a", "launch_letter"] == 3.5
    assert saccades.loc["a", "landing_letter"] == 1.5
    # Reader b's word sits 400 px right; scored against a's box it would be 41.5.
    assert saccades.loc["b", "launch_letter"] == 3.5
    assert saccades.loc["b", "landing_letter"] == 1.5


def test_letter_position_survives_a_words_table_with_no_identity_columns():
    """A stimulus-level words table (PoTeC) has no participant/trial columns."""
    words = pd.DataFrame(
        {
            "word_id": [1.0],
            "text": ["abcde"],
            "x": [100.0],
            "y": [10.0],
            "width": [50.0],
            "height": [20.0],
        }
    )
    fixations = pd.DataFrame(
        {
            "participant_id": ["a", "a"],
            "trial_id": ["t", "t"],
            "timestamp_ms": [0.0, 100.0],
            "duration_ms": [50.0, 50.0],
            "x": [125.0, 105.0],
            "y": [10.0, 10.0],
            "word_id": [1.0, 1.0],
        }
    )
    row = saccade_table(fixations, words=words).iloc[0]
    assert row["launch_letter"] == 3.5
    assert row["landing_letter"] == 1.5


def test_a_right_to_left_word_counts_letters_from_its_right_edge():
    words = pd.DataFrame(
        {
            "word_id": [1.0],
            "text": ["abcde"],
            "x": [100.0],
            "y": [10.0],
            "width": [50.0],
            "height": [20.0],
            "right_to_left": [True],
        }
    )
    fixations = pd.DataFrame(
        {
            "participant_id": ["a", "a"],
            "trial_id": ["t", "t"],
            "timestamp_ms": [0.0, 100.0],
            "duration_ms": [50.0, 50.0],
            "x": [105.0, 125.0],
            "y": [10.0, 10.0],
            "word_id": [1.0, 1.0],
        }
    )
    row = saccade_table(fixations, words=words).iloc[0]
    # 5 px from the LEFT edge is 45 px from the right → character 5.5.
    assert row["launch_letter"] == 5.5
    assert row["landing_letter"] == 3.5


def test_text_direction_is_detected_once_per_trial_not_once_per_row():
    """The text-direction scan must not be quadratic in trial length.

    Building the trial's whole joined text on *every row* and then scanning
    that string per row would make a W-word trial scan ~W times more characters
    than it needs to. On an ordinary upload that would be the slowest step of
    the entire load — and all of it *after* the wizard has said "Dataset added",
    so it would read as the app hanging. Counting calls is the honest assertion:
    a timing threshold would be flaky, and the call count is the actual defect.
    """
    from unittest.mock import patch

    import pandas as pd

    from scanpath_studio.analysis import preprocessing

    n_words = 40
    words = pd.DataFrame(
        {
            "participant_id": ["p1"] * n_words + ["p2"] * n_words,
            "trial_id": ["t1"] * n_words + ["t1"] * n_words,
            "text": ["word"] * (2 * n_words),
        }
    )
    real = preprocessing.detect_right_to_left
    with patch.object(preprocessing, "detect_right_to_left", side_effect=real) as spy:
        out = preprocessing.add_text_direction(words)

    # Two trials → two scans, not 80.
    assert spy.call_count == 2, (
        f"scanned {spy.call_count}x for 2 trials — the per-row form is back"
    )
    assert list(out["right_to_left"]) == [False] * (2 * n_words)
