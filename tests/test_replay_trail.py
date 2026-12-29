"""The replay's trail: only the last few fixations before the current one."""

from __future__ import annotations

from bisect import bisect_right

import pytest

from scanpath_studio.dataio.synthetic import load_synthetic_data
from scanpath_studio.figures import plots, replay_frames


def _replay(**options):
    words, fixations = load_synthetic_data()
    fig, _ = plots.build_scanpath_replay(
        words,
        fixations,
        canvas_width=800,
        canvas_height=600,
        base_font_size=16,
        anim_grid_step_ms=10,
        show_saccade_arrows=True,
        **options,
    )
    run = fig.layout.meta[replay_frames.READINGS][0]
    return fig, run


def _drawn(trace) -> list[int]:
    return [k for k, x in enumerate(trace.x) if x is not None]


@pytest.mark.parametrize("length", [0, 1, 3])
def test_only_the_last_fixations_and_their_saccades_stay_drawn(length):
    fig, run = _replay(trail_fixations=True, trail_length=length)
    assert run["trail_length"] == length
    times = fig.layout.meta["scanpath_frame_times_ms"]
    for k, ms in enumerate(times):
        count = bisect_right(run["times"], ms)
        first = max(0, count - 1 - length)
        for slot in run["points"]:
            assert _drawn(fig.frames[k].data[slot]) == list(range(first, count))
        # Three entries a saccade (start, end, gap), from the first kept fixation.
        saccades = fig.frames[k].data[run["saccades"]]
        kept = [i for i in _drawn(saccades) if i % 3 == 0]
        assert kept == [3 * i for i in range(first, max(first, count - 1))]
        arrows = fig.frames[k].data[run["arrows"]]
        assert _drawn(arrows) == [
            i for i, s in enumerate(run["segments"]) if first <= s <= count - 2
        ]


def test_off_keeps_every_earlier_fixation():
    fig, run = _replay(trail_length=1)
    assert "trail_length" not in run
    last = fig.frames[-1].data[run["points"][0]]
    assert _drawn(last) == list(range(len(run["times"])))


def test_the_trail_and_the_fade_work_together():
    fig, run = _replay(trail_fixations=True, trail_length=2, fade_fixations=True)
    trail = fig.frames[-1].data[run["points"][0]]
    n = len(run["times"])
    assert _drawn(trail) == [n - 3, n - 2, n - 1]
    opacity = list(trail.marker.opacity)
    assert opacity[n - 2] < opacity[n - 1]


@pytest.mark.parametrize("length", [-1, 101])
def test_a_length_out_of_range_is_refused(length):
    with pytest.raises(ValueError, match="trail_length"):
        _replay(trail_fixations=True, trail_length=length)


def test_the_playback_menu_offers_the_trail():
    from streamlit.testing.v1 import AppTest

    from tests.conftest import APP_SCRIPT, editor_key

    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    at.query_params["ui"] = "full"
    at.run()
    at.toggle(key=editor_key(at, "single_animate")).set_value(True).run()
    assert not at.exception
    length = at.number_input(key=editor_key(at, "global_trail_length"))
    assert length.disabled
    at.checkbox(key=editor_key(at, "global_trail_fixations")).check().run()
    assert not at.exception
    assert at.session_state["global_trail_fixations"] is True
    assert not at.number_input(key=editor_key(at, "global_trail_length")).disabled


def test_the_playback_menu_shows_every_setting_before_any_is_on():
    """A setting that has no effect yet is drawn greyed, not left out."""
    from streamlit.testing.v1 import AppTest

    from tests.conftest import APP_SCRIPT, editor_key

    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    at.query_params["ui"] = "full"
    at.run()
    at.toggle(key=editor_key(at, "single_animate")).set_value(True).run()
    assert not at.exception
    greyed = {
        field.label: field.disabled
        for kind in (at.checkbox, at.number_input, at.selectbox)
        for field in kind
    }
    waiting = {
        "Shade",
        "Spotlight size",
        "Start size",
        "Faded opacity",
        "Fixations kept",
        "Gaze history",
        "Trail length (ms)",
        "Hold last point",
        "Fade by age",
        "Estimate missing",
        "Fixation gap (ms)",
    }
    assert waiting <= greyed.keys()
    assert all(greyed[label] for label in waiting)
