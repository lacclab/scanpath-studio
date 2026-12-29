"""Replays of readings whose fixations lack some or all start times."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from scanpath_studio.analysis import measures, preprocessing, similarity
from scanpath_studio.dataio import data
from scanpath_studio.dataio.synthetic import load_synthetic_data
from scanpath_studio.figures import plots, replay_frames
from scanpath_studio.ui import comparisons_tab, data_panel, tabs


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
        **{"estimate_onsets": True, **options},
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
    assert prefix == spaced_prefix == "Estimated time "


def test_the_figure_editor_gets_the_times_the_replay_plays():
    words, fixations = _untimed()
    fig, _ = plots.build_scanpath_replay(
        words,
        fixations,
        canvas_width=800,
        canvas_height=600,
        base_font_size=16,
        estimate_onsets=True,
        fixation_gap_ms=30,
    )
    run = fig.layout.meta[replay_frames.READINGS][0]
    events = [t.meta for t in fig.data if t.meta and "publication_onset" in t.meta]
    assert events
    for meta in events:
        assert list(meta["publication_onset"]) == run["times"]


def test_the_gap_counts_only_where_it_places_a_fixation():
    """Moving it rebuilds nothing when the recorded onsets place every one."""
    interior = _reading([0, _NAN, 500], [100, 200, 50])
    assert not tabs._replay_uses_gap(interior)
    assert tabs._replay_uses_gap(_reading([0, 200, _NAN], [100, 200, 50]))
    assert tabs._replay_uses_gap(_reading([_NAN] * 3, [100, 200, 50]))
    assert not tabs._replay_uses_gap(_reading([0, 200, 500], [100, 200, 50]))
    near = measures.reading_clock(interior, fixation_gap_ms=0)
    far = measures.reading_clock(interior, fixation_gap_ms=500)
    np.testing.assert_array_equal(near.onsets, far.onsets)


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

    assert text([_NAN] * 3).startswith("Estimated time 0.3 s (no onset times")
    assert text([_NAN] * 3, 100).startswith("Estimated time 0.6 s (no onset times")
    assert text([0, _NAN, 500]) == (
        "Estimated time 0.6 s (1 of 3 onset times estimated)"
    )
    assert text([0, 200, 500], 100) == "Trial 0.6 s"


@pytest.mark.parametrize(
    ("onsets", "gap", "said"),
    [
        ([_NAN] * 3, 0, "back to back from the first sample"),
        ([_NAN] * 3, 300, "the gaps are the ones you set"),
        ([1000, _NAN, 1500], 0, "1 of 3 onset times estimated"),
    ],
)
def test_the_duration_row_says_so_beside_raw_gaze_too(onsets, gap, said):
    gaze = pd.DataFrame({"timestamp_ms": [900.0, 1600.0], "x": [1.0, 2], "y": [1.0, 2]})
    summary = plots.animation_timeline_summary(
        [_reading(onsets, [100, 200, 50])],
        1.0,
        raw_gaze_list=[gaze],
        fixation_gap_ms=gap,
    )
    assert said in tabs._replay_span_text({"": summary})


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
    backwards = _reading([500, _NAN, 100], [100, 200, 50])
    assert "incomplete and out of order" in note([backwards], 0)
    unmeasured = _reading([_NAN] * 3, [_NAN] * 3)
    assert "250 ms" in note([unmeasured], 0)


def test_a_replay_estimates_nothing_unless_allowed():
    words, fixations = _untimed()
    with pytest.raises(plots.MissingOnsetsError, match="estimate_onsets=True"):
        _run(words, fixations, estimate_onsets=False)
    recorded_words, recorded = load_synthetic_data()
    _run(recorded_words, recorded, estimate_onsets=False)
    # Only the samples play here, on their own recorded times.
    gaze = pd.DataFrame(
        {"timestamp_ms": [0.0, 100.0], "x": [10.0, 20], "y": [10.0, 20]}
    )
    plots.make_scanpath_animation(
        words,
        fixations,
        raw_gaze=gaze,
        canvas_width=800,
        canvas_height=600,
        base_font_size=16,
        show_raw_gaze=True,
        show_fixations=False,
        show_saccades=False,
    )


def test_the_prompt_says_what_is_missing():
    recorded = _reading([0, 200, 500], [100, 200, 50])
    untimed = _reading([_NAN] * 3, [100, 200, 50])
    partial = _reading([0, _NAN, 500], [100, 200, 50])
    ask = tabs._estimate_prompt
    assert ask([recorded, None, pd.DataFrame()]) == ""
    assert ask([untimed]).startswith("This trial has no recorded fixation")
    assert ask([partial]).startswith("1 of 3 fixations have no recorded start time")
    assert ask([recorded, untimed]).startswith("3 of 6 fixations")
    backwards = _reading([500, _NAN, 100], [100, 200, 50])
    said = "1 of 3 fixations have no recorded start time, and recorded ones are out of"
    assert ask([backwards]).startswith(said)
    assert measures.missing_onsets_text([backwards]).startswith(said)


def test_a_saccade_between_untimed_fixations_has_no_duration():
    table = preprocessing.saccade_table(
        _reading([0, _NAN, 500, 700], [100, 200, 50, 60])
    )
    assert table["duration_ms"].isna().tolist() == [True, True, False]
    assert table["duration_ms"].iloc[2] == 150
    counted = _reading([0, 1, 2, 3], [200] * 4)
    counted = counted.drop(columns=data.TIMESTAMP_SYNTHESIZED, errors="ignore")
    assert preprocessing.saccade_table(counted)["duration_ms"].isna().all()


@pytest.mark.parametrize("gap", [-1, 1001])
def test_a_pause_out_of_range_is_refused(gap):
    words, fixations = _untimed()
    with pytest.raises(ValueError, match="fixation_gap_ms"):
        _run(words, fixations, fixation_gap_ms=gap)


_TRIALS = ("recorded", "untimed", "second", "third")


def _app():
    """The app on a dataset of a recorded reading and three without start times."""
    from streamlit.testing.v1 import AppTest

    from scanpath_studio import api
    from scanpath_studio.dataio.synthetic import example_import_tables
    from tests.conftest import APP_SCRIPT

    words, fix = api.load_scanpath_data(*example_import_tables(), names="canonical")
    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    at.query_params["ui"] = "full"
    at.session_state["_datasets"] = {
        "Mixed": {
            "words": pd.concat([words.assign(trial_id=trial) for trial in _TRIALS]),
            "fixations": pd.concat(
                [
                    fix.assign(trial_id="recorded"),
                    *(
                        fix.assign(trial_id=trial, timestamp_ms=np.nan)
                        for trial in _TRIALS[1:]
                    ),
                ]
            ),
            "raw_gaze": pd.DataFrame(),
            "filter_fields": [],
        }
    }
    at.session_state["data_source_choice"] = "Mixed"
    return at


def test_the_playback_menu_offers_the_pause_only_without_start_times():
    from tests.conftest import editor_key

    at = _app().run()
    at.toggle(key=editor_key(at, "single_animate")).set_value(True).run()

    def pick(trial):
        at.selectbox(key=editor_key(at, "single_trial_id")).set_value(trial).run()
        assert not at.exception

    def field():
        shown = [n for n in at.number_input if n.label == "Fixation gap (ms)"]
        return shown[0] if shown else None

    def estimate():
        shown = [c for c in at.checkbox if c.label == "Estimate missing ones"]
        return shown[0] if shown else None

    def notes():
        return [c.value for c in at.caption if "fixation start times" in c.value]

    pick("recorded")
    assert field() is None and estimate() is None
    assert notes() == []
    pick("untimed")
    # No replay until the reader allows estimated times.
    asked = [w.value for w in at.warning if "needs estimated ones" in w.value]
    assert len(asked) == 1 and "Your data does not change" in asked[0]
    assert notes() == [] and field() is None
    assert not estimate().disabled
    at.button(key="allow_estimated_onsets").click().run()
    assert not at.exception
    assert not any("needs estimated ones" in w.value for w in at.warning)
    assert estimate().value is True
    assert not field().disabled
    assert (field().min, field().max) == tabs.field_bounds("fixation_gap_ms")
    assert len(notes()) == 1 and "back to back" in notes()[0]
    field().set_value(30).run()
    assert not at.exception
    assert at.session_state["global_fixation_gap_ms"] == 30
    assert "30 ms between fixations" in notes()[0]
    pick("recorded")
    assert at.session_state["global_fixation_gap_ms"] == 30
    assert notes() == []


def _asks(at) -> bool:
    assert not at.exception
    return any("needs estimated ones" in w.value for w in at.warning)


def test_a_replay_with_every_layer_off_asks_first_too():
    """The rail turns the fixations on for it, after the view decided."""
    at = _app()
    at.session_state["single_trial_id"] = "untimed"
    at.session_state["single_animate"] = True
    at.session_state["global_show_fixations"] = False
    at.session_state["global_show_saccades"] = False
    assert _asks(at.run())
    at.button(key="allow_estimated_onsets").click().run()
    assert not _asks(at)


def test_a_spotlight_on_raw_gaze_asks_only_once_the_window_drops_the_samples():
    """Fixations without start times can't say which samples a window keeps."""
    at = _app()
    dataset = at.session_state["_datasets"]["Mixed"]
    fixations = dataset["fixations"]
    untimed = fixations[fixations["trial_id"] == "untimed"]
    dataset["raw_gaze"] = untimed[["participant_id", "trial_id", "x", "y"]].assign(
        timestamp_ms=[20.0 * i for i in range(len(untimed))]
    )
    at.session_state["single_trial_id"] = "untimed"
    at.session_state["single_animate"] = True
    at.session_state["global_show_fixations"] = False
    at.session_state["global_show_saccades"] = False
    at.session_state["global_show_raw_gaze"] = True
    at.session_state["global_gaze_spotlight"] = True
    assert not _asks(at.run())
    assert at.session_state["global_show_fixations"] is False
    at.session_state["single_fix_range"] = (1, 3)
    at.session_state["single_fix_range_user_set"] = True
    assert _asks(at.run())


def test_only_the_fixations_in_the_window_are_asked_about():
    at = _app()
    fixations = at.session_state["_datasets"]["Mixed"]["fixations"]
    last = (fixations["trial_id"] == "recorded") & (
        fixations["order_in_trial"] == fixations["order_in_trial"].max()
    )
    fixations.loc[last, "timestamp_ms"] = np.nan
    fixations.loc[last, data.TIMESTAMP_SYNTHESIZED] = True
    at.session_state["single_trial_id"] = "recorded"
    at.session_state["single_animate"] = True
    assert _asks(at.run())
    at.session_state["single_fix_range"] = (1, 3)
    at.session_state["single_fix_range_user_set"] = True
    assert not _asks(at.run())


@pytest.mark.parametrize(
    ("onsets", "expected"),
    [
        ([1000, _NAN, 1500], [0.0, None, 500.0]),
        ([_NAN, 1000, 1500], [None, 0.0, 500.0]),
        ([_NAN] * 3, [None] * 3),
    ],
)
def test_the_data_panel_leaves_a_missing_onset_blank(onsets, expected):
    """The replay estimates it; a table of the data does not."""
    table = data_panel.fixation_table(
        _reading(onsets, [100, 200, 50]), pd.DataFrame(columns=["x"])
    )
    shown = [None if pd.isna(v) else v for v in table["Onset (ms)"]]
    assert shown == expected
    missing = shown.index(None)
    line = data_panel._detail(data_panel.PANEL_FIXATIONS, table, [missing])
    assert "no onset recorded" in line


def test_similarity_over_time_uses_no_estimated_onset():
    recorded = _reading([0, 150, 400], [100, 200, 50]).assign(word_id=[0, 1, 2])
    partly = _reading([0, _NAN, 400], [100, 200, 50]).assign(word_id=[0, 1, 2])
    words = pd.DataFrame({"word_id": [0, 1, 2]})
    assert similarity.nld_by_time(recorded, recorded, words)[0] == [0.0, 0.15, 0.4]
    assert similarity.nld_by_time(recorded, partly, words) == ([], [])
    assert similarity.nld_by_time(partly, recorded, words) == ([], [])

    note = comparisons_tab._untimed_curves_note
    assert note(recorded, 0, 4) == ""
    assert "leaves out 1 of 4 trials" in note(recorded, 1, 4)
    assert "the selected trial lacks" in note(partly, 4, 4)
