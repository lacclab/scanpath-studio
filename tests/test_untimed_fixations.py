"""A fixation table with no Duration column loads, draws and measures.

A model's predicted scanpath, or hand-placed fixations, has positions and an
order but no durations. The table loads without a Duration mapping; every
duration is missing, never 0 ms, so a time measure is missing while counts,
skips, regressions and landing positions are computed as usual. Markers draw
at one middle size, the heatmap counts fixations, and the replay paces each
fixation at a nominal length.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from scanpath_studio import api, measures, plots
from scanpath_studio.data import (
    DURATION_MISSING,
    shareable_frame,
    table_kind_of_columns,
)
from scanpath_studio.export import pattern_fields
from scanpath_studio.figure_fields import FigureSettings
from scanpath_studio.trial_picker import compute_trial_stats

WORDS = pd.DataFrame(
    {
        "participant_id": "model",
        "trial_id": "t1",
        "word_id": [1, 2, 3],
        "text": ["The", "quick", "fox"],
        "x": [0.0, 60.0, 160.0],
        "y": 0.0,
        "width": [50.0, 90.0, 50.0],
        "height": 20.0,
    }
)
#: Word 1, word 3, back to word 2, word 3: a regression into the skipped word.
PREDICTED = pd.DataFrame(
    {
        "participant_id": "model",
        "trial_id": "t1",
        "fixation_index": [1, 2, 3, 4],
        "x": [20.0, 175.0, 100.0, 180.0],
        "y": 10.0,
    }
)


def _settings(**options) -> FigureSettings:
    return FigureSettings(
        canvas_width=800,
        canvas_height=400,
        base_font_size=16,
        marker_size_range=(8, 24),
        **options,
    )


def _load():
    return api.load_scanpath_data(WORDS, PREDICTED, names="canonical")


def test_a_table_without_durations_loads_with_every_duration_missing():
    _words, fixations = _load()
    assert fixations["duration_ms"].isna().all()
    # Missing, not a blank read as 0 ms: the blank-cell mark is not set.
    assert DURATION_MISSING not in fixations
    assert len(fixations) == len(PREDICTED)


def test_time_measures_are_missing_and_the_rest_are_computed():
    words, fixations = _load()
    words = words[[c for c in WORDS.columns if c in words.columns]]
    out = measures.compute_per_word_measures(fixations, words).set_index("word_id")
    for column in (
        "first_fixation_ms",
        "first_pass_gaze_duration_ms",
        "regression_path_duration_ms",
        "total_fixation_duration_ms",
        "second_pass_duration_ms",
        "single_fixation_duration_ms",
    ):
        assert out[column].isna().all(), column
    assert out["n_fixations"].tolist() == [1, 1, 2]
    assert out["skip_flag"].tolist() == [False, True, False]
    assert out.loc[2, "regression_in_flag"]
    assert out["initial_landing_position"].notna().all()


def test_a_timed_reading_beside_an_untimed_one_keeps_its_times():
    words, fixations = _load()
    timed = fixations.assign(trial_id="t2", duration_ms=[200.0, 180.0, 220.0, 150.0])
    both = pd.concat([fixations, timed], ignore_index=True)
    words = words[[c for c in WORDS.columns if c in words.columns]]
    words = pd.concat([words, words.assign(trial_id="t2")], ignore_index=True)
    out = measures.compute_per_word_measures(both, words)
    tfd = out.groupby("trial_id")["total_fixation_duration_ms"]
    assert tfd.apply(lambda s: s.isna().all())["t1"]
    assert tfd.sum()["t2"] == pytest.approx(750.0)


def test_markers_draw_at_the_middle_size_and_without_a_size_key():
    words, fixations = _load()
    fig = plots.make_scanpath_figure(
        words, fixations, settings=_settings(duration_size_legend=True)
    )
    markers = next(t for t in fig.data if t.name == "Fixations")
    assert set(np.atleast_1d(markers.marker.size)) == {16.0}
    assert not any(
        (a.name or "") == plots._SIZE_KEY_NAME for a in fig.layout.annotations
    )


def test_the_heatmap_counts_fixations_when_there_is_no_dwell():
    _words, fixations = _load()
    settings = _settings(heatmap_metric="duration_ms")
    assert plots._counted_when_untimed(settings, fixations).heatmap_metric == "counts"
    timed = fixations.assign(duration_ms=200.0)
    assert plots._counted_when_untimed(settings, timed).heatmap_metric == "duration_ms"


def test_a_dwell_range_pinned_on_a_timed_reading_is_not_applied_to_counts():
    _words, fixations = _load()
    settings = _settings(heatmap_metric="duration_ms", heatmap_range=(0.0, 900.0))
    assert plots._counted_when_untimed(settings, fixations).heatmap_range is None


def test_the_replay_paces_each_fixation_at_a_nominal_length():
    _words, fixations = _load()
    onsets, recorded = measures.fixation_clock(fixations.sort_values("timestamp_ms"))
    assert not recorded
    step = measures.NOMINAL_FIXATION_MS
    assert onsets.tolist() == [0.0, step, 2 * step, 3 * step]


def test_an_export_leaves_the_durations_empty():
    _words, fixations = _load()
    frame = shareable_frame(fixations, table="fixations")
    rows = frame[["duration_ms"]].to_csv(index=False).splitlines()
    assert rows == ["duration_ms", '""', '""', '""', '""']


def test_a_numbered_fixation_table_without_durations_is_sorted_as_fixations():
    assert (
        table_kind_of_columns(["participant", "trial", "fixation_id", "x", "y"])
        == "fixations"
    )


def test_render_draws_a_table_without_durations(tmp_path):
    from scanpath_studio import cli

    words, fixations = tmp_path / "words.csv", tmp_path / "fixations.csv"
    WORDS.to_csv(words, index=False)
    PREDICTED.to_csv(fixations, index=False)
    out = tmp_path / "figure.html"
    cli.main(
        ["render", "--words", str(words), "--fixations", str(fixations), "-o", str(out)]
    )
    assert out.stat().st_size > 0


def test_a_compared_pair_counts_fixations_when_either_side_is_untimed(monkeypatch):
    words, fixations = _load()
    timed = fixations.assign(trial_id="t2", duration_ms=200.0)
    pair = pd.concat([timed, fixations], ignore_index=True)
    both_words = pd.concat([words, words.assign(trial_id="t2")], ignore_index=True)
    metrics = []
    real = plots._comparison_word_heatmap_data

    def spy(readings, *, metric, **kwargs):
        metrics.append(metric)
        return real(readings, metric=metric, **kwargs)

    monkeypatch.setattr(plots, "_comparison_word_heatmap_data", spy)
    plots.make_comparison_figure(
        both_words,
        pair,
        ("model", "t2"),
        ("model", "t1"),
        settings=_settings(show_heatmap=True, heatmap_metric="duration_ms"),
    )
    assert metrics and set(metrics) == {"counts"}


def test_reading_time_is_unknown_not_zero():
    words, fixations = _load()
    stats = compute_trial_stats(words, fixations)
    assert np.isnan(stats["total_reading_time_ms"])
    fields = pattern_fields("model", "t1", words, fixations, {})
    assert fields["reading_time_s"] == ""
