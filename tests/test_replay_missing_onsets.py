"""Replays of readings whose fixations lack some or all start times."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from scanpath_studio import data, measures, plots, replay_frames, tabs
from scanpath_studio.synthetic import load_synthetic_data


def _reading(onsets, durations) -> pd.DataFrame:
    n = len(durations)
    return pd.DataFrame(
        {
            "participant_id": "p",
            "trial_id": "t",
            "x": np.arange(n) * 10.0,
            "y": 5.0,
            "order_in_trial": range(1, n + 1),
            "duration_ms": pd.Series(durations, dtype=float),
            "timestamp_ms": pd.Series(onsets, dtype=float),
            data.TIMESTAMP_SYNTHESIZED: pd.Series(onsets, dtype=float).isna(),
        }
    )


_NAN = float("nan")


@pytest.mark.parametrize(
    ("onsets", "durations", "gap", "expected", "start"),
    [
        # None recorded: back to back, or with the pause that was set.
        ([_NAN] * 3, [100, 200, 50], 0, [0, 100, 300], None),
        ([_NAN] * 3, [100, 200, 50], 30, [0, 130, 360], None),
        # All recorded: the pause changes nothing.
        ([1000, 1150, 1400], [100, 200, 50], 30, [0, 150, 400], 1000),
        # Between two recorded ones: 500 - 300 ms free, 100 before and after.
        ([1000, _NAN, 1500], [100, 200, 50], 30, [0, 200, 500], 1000),
        # Durations too long for the interval shrink in proportion.
        ([0, _NAN, _NAN, 200], [100, 200, 100, 50], 0, [0, 50, 150, 200], 0),
        # Before the first recorded one and after the last: the set pause.
        ([_NAN, 1000, _NAN], [100, 200, 50], 30, [0, 130, 360], 870),
        # A clock that runs backwards can't be filled in.
        ([500, _NAN, 100], [100, 200, 50], 0, [0, 100, 300], None),
    ],
)
def test_missing_onsets_are_estimated_around_the_recorded_ones(
    onsets, durations, gap, expected, start
):
    clock = measures.reading_clock(_reading(onsets, durations), fixation_gap_ms=gap)
    np.testing.assert_allclose(clock.onsets, expected)
    assert clock.start_ms == start


def _untimed():
    words, fixations = load_synthetic_data()
    return words, fixations.assign(**{data.TIMESTAMP_SYNTHESIZED: True})


def _run(words, fixations, **options):
    fig, _ = plots.build_scanpath_replay(
        words,
        fixations,
        canvas_width=800,
        canvas_height=600,
        base_font_size=16,
        **options,
    )
    prefix = fig.layout.sliders[0].currentvalue.prefix
    return fig.layout.meta[replay_frames.READINGS][0], prefix


def test_the_pause_reaches_the_replay_and_its_readout():
    words, fixations = _untimed()
    run, prefix = _run(words, fixations)
    spaced, spaced_prefix = _run(words, fixations, fixation_gap_ms=30)
    np.testing.assert_allclose(
        np.subtract(spaced["times"], run["times"]), 30 * np.arange(len(run["times"]))
    )
    assert run["recorded"] is False and spaced["recorded"] is False
    assert prefix == "Fixation time "
    assert spaced_prefix == "Estimated time "


def test_a_recorded_replay_ignores_the_pause():
    words, fixations = load_synthetic_data()
    run, prefix = _run(words, fixations)
    spaced, spaced_prefix = _run(words, fixations, fixation_gap_ms=500)
    assert spaced["times"] == run["times"]
    assert run["recorded"] is True
    assert prefix == spaced_prefix


def test_a_partly_recorded_replay_marks_each_estimated_onset():
    words, fixations = load_synthetic_data()
    stamps = fixations["timestamp_ms"].astype(float)
    partial = fixations.assign(timestamp_ms=stamps.mask(stamps.index == 1)).drop(
        columns=data.TIMESTAMP_SYNTHESIZED, errors="ignore"
    )
    run, prefix = _run(words, partial)
    assert run["recorded"] == [i != 1 for i in range(len(fixations))]
    known = [t for i, t in enumerate(run["times"]) if i != 1]
    expected = (stamps - stamps.iloc[0]).drop(index=1).tolist()
    np.testing.assert_allclose(known, expected)
    assert prefix == "Estimated time "


def test_samples_line_up_with_a_partly_recorded_reading():
    """One recorded onset is enough to place the fixations on the samples' clock."""
    spec = plots._scanpath_anim_specs(
        [(_reading([_NAN, 1000], [100, 200]), "red", "A")],
        (8, 32),
        fixation_gap_ms=20,
    )[0]
    gaze = pd.DataFrame(
        {"timestamp_ms": [800.0, 900.0, 1200.0], "x": [1.0, 2, 3], "y": [1.0, 2, 3]}
    )
    replay_frames.sample_clocks([spec], [replay_frames.timed_samples(gaze)])
    np.testing.assert_allclose(spec["onsets"], [80, 200])


def test_the_duration_row_says_how_the_time_was_estimated():
    def text(onsets, gap=0):
        reading = _reading(onsets, [100, 200, 50])
        return tabs._replay_span_text(
            {"": plots.animation_timeline_summary([reading], 1.0, fixation_gap_ms=gap)}
        )

    assert text([_NAN] * 3).startswith("Fixation time 0.3 s (no onset times")
    assert text([_NAN] * 3, 100).startswith("Estimated time 0.6 s (no onset times")
    assert text([0, _NAN, 500]) == (
        "Estimated time 0.6 s (1 of 3 onset times estimated)"
    )
    assert text([0, 200, 500], 100) == "Trial 0.6 s"


def test_the_note_under_the_replay_says_which_readings_are_estimated():
    recorded = _reading([0, 200, 500], [100, 200, 50])
    untimed = _reading([_NAN] * 3, [100, 200, 50])
    partial = _reading([0, _NAN, 500], [100, 200, 50])
    note = tabs._replay_timing_note
    assert note([recorded], 30) == ""
    assert note([recorded, None], 0) == ""
    assert "back to back" in note([untimed], 0)
    assert note([untimed], 0, essentials=True).count("Switch to Full") == 1
    assert "leaves 30 ms between" in note([untimed], 30)
    assert note([partial], 0).startswith("1 of 3 fixations have no start time.")
    assert note([recorded, untimed], 0).startswith("Scanpath B has no")
    assert note([untimed, recorded, untimed], 0).startswith("Scanpaths A and C have")
    unmeasured = _reading([_NAN] * 3, [_NAN] * 3)
    assert "250 ms" in note([unmeasured], 0)


@pytest.mark.parametrize("gap", [-1, 1001])
def test_a_pause_out_of_range_is_refused(gap):
    words, fixations = _untimed()
    with pytest.raises(ValueError, match="fixation_gap_ms"):
        _run(words, fixations, fixation_gap_ms=gap)


def test_the_playback_menu_offers_the_pause_only_without_start_times():
    from streamlit.testing.v1 import AppTest

    from scanpath_studio import api
    from scanpath_studio.synthetic import example_import_tables
    from tests.conftest import APP_SCRIPT, editor_key

    words, fix = api.load_scanpath_data(*example_import_tables(), names="canonical")
    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    at.query_params["ui"] = "full"
    at.session_state["_datasets"] = {
        "Mixed": {
            "words": pd.concat(
                [words.assign(trial_id=trial) for trial in ("recorded", "untimed")]
            ),
            "fixations": pd.concat(
                [
                    fix.assign(trial_id="recorded"),
                    fix.assign(trial_id="untimed", timestamp_ms=np.nan),
                ]
            ),
            "raw_gaze": pd.DataFrame(),
            "filter_fields": [],
        }
    }
    at.session_state["data_source_choice"] = "Mixed"
    at.run()
    at.toggle(key=editor_key(at, "single_animate")).set_value(True).run()

    def pick(trial):
        at.selectbox(key=editor_key(at, "single_trial_id")).set_value(trial).run()
        assert not at.exception

    def field():
        return at.number_input(key=editor_key(at, "global_fixation_gap_ms"))

    def notes():
        return [c.value for c in at.caption if "fixation start times" in c.value]

    pick("recorded")
    assert field().disabled
    assert notes() == []
    pick("untimed")
    assert not field().disabled
    assert len(notes()) == 1 and "back to back" in notes()[0]
    field().set_value(30).run()
    assert not at.exception
    assert at.session_state["global_fixation_gap_ms"] == 30
    assert "30 ms between fixations" in notes()[0]
    pick("recorded")
    assert at.session_state["global_fixation_gap_ms"] == 30
    assert notes() == []
