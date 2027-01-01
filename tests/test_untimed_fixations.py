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

from scanpath_studio import api
from scanpath_studio.analysis import measures
from scanpath_studio.dataio.data import (
    DURATION_MISSING,
    shareable_frame,
    synthesized_onset_mask,
    table_kind_of_columns,
)
from scanpath_studio.dataio.readings import compute_trial_stats
from scanpath_studio.figures import plots
from scanpath_studio.figures.export import pattern_fields
from scanpath_studio.figures.figure_fields import FigureSettings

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


def test_add_dataset_accepts_the_untimed_fixations_it_describes():
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.ui import app
    from tests.conftest import APP_SCRIPT, answer_setup_step, pin_data_view

    at = AppTest.from_file(APP_SCRIPT, default_timeout=90)
    at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
    at.session_state["_show_upload_wizard"] = True
    at.session_state["setup_complete"] = False
    pin_data_view(at)
    answer_setup_step(at)
    at.run()
    assert not at.exception, at.exception
    assert any("Duration is optional" in c.value for c in at.caption)
    at.file_uploader(key="col_map_fix_upload").upload(
        "predicted.csv", PREDICTED[["trial_id", "x", "y"]].to_csv(index=False).encode()
    ).run()
    at.button(key="wizard_finalize").click().run()
    assert not at.exception, at.exception
    added = at.session_state["_datasets"][at.session_state["data_source_choice"]]
    assert len(added["fixations"]) == len(PREDICTED)
    assert added["fixations"]["duration_ms"].isna().all()
    assert any("1 trial. Participant count unknown." in m.value for m in at.markdown)
    assert any(m.label == "Participants" and m.value == "Unknown" for m in at.metric)


def test_a_table_without_durations_loads_with_every_duration_missing():
    _words, fixations = _load()
    assert fixations["duration_ms"].isna().all()
    # An absent column has no individual blank cells to mark.
    assert DURATION_MISSING not in fixations
    assert len(fixations) == len(PREDICTED)


def test_time_measures_are_missing_and_the_rest_are_computed():
    words, fixations = _load()
    words = words[[c for c in WORDS.columns if c in words.columns]]
    out = measures.compute_per_word_measures(fixations, words).set_index("word_id")
    for column in (
        "first_fixation_duration_ms",
        "first_pass_gaze_duration_ms",
        "regression_path_duration_ms",
        "total_fixation_duration_ms",
        "second_pass_duration_ms",
        "single_fixation_duration_ms",
    ):
        assert out[column].isna().all(), column
    assert out["n_fixations"].tolist() == [1, 1, 2]
    assert out["first_pass_skip_flag"].tolist() == [False, True, False]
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
        words, fixations, settings=_settings(show_duration_size_legend=True)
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
    settings = _settings(heatmap_metric="duration_ms", heatmap_color_range=(0.0, 900.0))
    assert plots._counted_when_untimed(settings, fixations).heatmap_color_range is None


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


def test_incomplete_clock_keeps_row_order_and_export_preserves_a_real_zero():
    supplied = PREDICTED.assign(
        timestamp_ms=[200, np.nan, 50, 70], duration_ms=[0, np.nan, 50, 50]
    )
    timed = supplied.assign(trial_id="t2", timestamp_ms=[200, 30, 30, 180])
    _, frame = api.load_scanpath_data(
        None, pd.concat([supplied, timed], ignore_index=True), names="canonical"
    )
    assert frame["order_in_trial"].tolist() == [1, 2, 3, 4, 4, 1, 2, 3]
    exported = shareable_frame(frame)
    np.testing.assert_equal(
        exported["duration_ms"].to_numpy()[:4], [0.0, np.nan, 50.0, 50.0]
    )
    np.testing.assert_equal(
        exported["timestamp_ms"].to_numpy()[:4], [200.0, np.nan, 50.0, 70.0]
    )


def test_a_screen_clock_tie_is_not_broken_by_the_shortest_duration():
    supplied = PREDICTED.assign(
        screen_id=["a", "a", "b", "b"],
        screen_index=[1, 1, 2, 2],
        screen_timestamp_ms=[10, 10, np.nan, 20],
        duration_ms=[90, 10, 100, 200],
    )
    _, frame = api.load_scanpath_data(None, supplied, names="canonical")
    assert frame["order_in_screen"].tolist() == [1, 2, 1, 2]


def test_an_incomplete_duration_is_not_a_trial_total():
    from scanpath_studio.ui import tabs
    from scanpath_studio.ui.trial_filters_ui import SUMMARY_CHIP_FIELDS

    frame = PREDICTED.assign(
        timestamp_ms=[0, 200, 400, 600], duration_ms=[200.0, np.nan, 180.0, 100.0]
    )
    assert np.isnan(compute_trial_stats(WORDS, frame)["total_reading_time_ms"])
    assert pattern_fields("model", "t1", WORDS, frame, {})["reading_time_s"] == ""
    assert SUMMARY_CHIP_FIELDS["@reading_time_s"] not in {
        row["Field"] for row in tabs._summary_rows(WORDS, frame)
    }
    assert tabs._trial_duration_ms(frame) == 700
    frame.loc[3, "duration_ms"] = np.nan
    assert tabs._trial_duration_ms(frame) is None
    assert measures.total_fixation_ms(frame.fillna(0)) == 380


@pytest.mark.parametrize("dtype", ["Int64", "Float64", "int64[pyarrow]"])
def test_nullable_times_keep_blanks_in_measures_and_pace_replay(dtype):
    words, fixations = api.load_scanpath_data(
        WORDS,
        PREDICTED.assign(
            duration_ms=pd.array([100, None, 200, 100], dtype=dtype),
            timestamp_ms=pd.array([0, None, 250, 600], dtype=dtype),
        ),
        names="canonical",
    )
    assert synthesized_onset_mask(fixations).tolist() == [False, True, False, False]
    onsets, recorded = measures.fixation_clock(fixations)
    assert not recorded and np.isfinite(onsets).all()
    totals = measures.compute_per_word_measures(fixations, words).set_index("word_id")[
        "total_fixation_duration_ms"
    ]
    assert totals.loc[1] == 100 and pd.isna(totals.loc[3])
    api.animate_scanpath(words, fixations, estimate_onsets=True)
