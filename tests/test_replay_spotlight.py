"""The replay's gaze spotlight: the screen is shaded but for the current gaze."""

from __future__ import annotations

import math
from itertools import pairwise

import pytest

from scanpath_studio import api
from scanpath_studio.dataio import synthetic
from scanpath_studio.figures import plots, replay_frames

WIDTH, HEIGHT = 800, 600


def _replay(**options):
    words, fixations = synthetic.load_synthetic_data()
    fig, _ = plots.build_scanpath_replay(
        options.pop("words", words),
        options.pop("fixations", fixations),
        **{
            "canvas_width": WIDTH,
            "canvas_height": HEIGHT,
            "base_font_size": 16,
            "gaze_spotlight": True,
            **options,
        },
    )
    return fig


def _frame(fig, ms):
    """The shade's outline at ``ms``: the box, then a ring for each circle."""
    runs = fig.layout.meta[replay_frames.READINGS]
    terminal = fig.frames[-1].to_plotly_json()
    slot = next(run["spotlight"]["slot"] for run in runs if "spotlight" in run)
    shade = replay_frames.at_time(terminal, runs, ms, "probe")["data"][slot]
    rings: list[list[tuple[float, float]]] = [[]]
    for x, y in zip(shade["x"], shade["y"]):
        if x is None:
            rings.append([])
        else:
            rings[-1].append((x, y))
    return rings


def _center(ring):
    xs, ys = zip(*ring)
    return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2


def _area(ring) -> float:
    """Signed: the hole is wound against the box, or the fill would cover it."""
    return sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in pairwise(ring)) / 2


def test_the_circle_moves_with_the_current_fixation():
    _, fixations = synthetic.load_synthetic_data()
    fixations = fixations.assign(y=fixations["y"].clip(upper=400))
    fig = _replay(fixations=fixations, spotlight_size=0.1, fit_to_monitor=True)
    onsets = fixations["timestamp_ms"] - fixations["timestamp_ms"].iloc[0]
    for ms, x, y in zip(onsets, fixations["x"], fixations["y"]):
        box, ring = _frame(fig, ms)
        assert _center(ring) == pytest.approx((x, y), abs=0.2)
        xs = [px for px, _ in ring]
        assert max(xs) - min(xs) == pytest.approx(0.1 * WIDTH, abs=0.2)
        assert _area(box) * _area(ring) < 0


def test_the_shade_covers_the_words_and_their_boxes_but_not_the_scanpath():
    fig = _replay(show_word_boxes=True, spotlight_shade=0.4)
    names = [t.name for t in fig.data]
    shade = names.index("Gaze spotlight")
    assert fig.data[shade].fillcolor == "rgba(0,0,0,0.4)"
    layers = [plots._trace_layer(t) for t in fig.data]
    assert layers.index("saccades") > shade
    assert layers.index("fixations") > shade
    boxes = [s for s in fig.layout.shapes if s.name and "word_boxes" in s.name]
    assert boxes and {s.layer for s in boxes} == {"between"}
    off = _replay(show_word_boxes=True, gaze_spotlight=False)
    assert "Gaze spotlight" not in [t.name for t in off.data]
    assert "between" not in {s.layer for s in off.layout.shapes}
    assert not any("spotlight" in r for r in off.layout.meta[replay_frames.READINGS])


def test_it_follows_the_raw_gaze_while_samples_play_and_closes_in_a_gap():
    _, fixations = synthetic.load_synthetic_data()
    start = fixations["timestamp_ms"].iloc[0]
    samples = fixations.iloc[[0, 0, 0, 0]].assign(
        timestamp_ms=[start, start + 10, start + 20, start + 30],
        x=[300.0, 310.0, None, 330.0],
        y=[200.0, 210.0, None, 230.0],
    )
    options = dict(raw_gaze=samples, show_raw_gaze=True)
    for history in ("current", "trail"):
        fig = _replay(gaze_history=history, **options)
        assert _center(_frame(fig, 12)[1]) == pytest.approx((310, 210), abs=0.2)
        # A blink: no gaze is known, so nothing is left clear.
        assert len(_frame(fig, 22)) == 1
        assert _center(_frame(fig, 30)[1]) == pytest.approx((330, 230), abs=0.2)
    held = _replay(gaze_hold=True, **options)
    assert _center(_frame(held, 22)[1]) == pytest.approx((310, 210), abs=0.2)


def _drawn_apart(shift: float):
    words, fixations = synthetic.load_synthetic_data()
    first = fixations.assign(x=200.0, y=300.0)
    fig = _replay(
        fixations=first,
        words_b=words,
        fixations_b=first.assign(x=200.0 + shift),
        spotlight_size=0.2,
        fit_to_monitor=True,
    )
    return _frame(fig, 0)[1:]


def test_two_readers_circles_leave_out_their_union():
    radius = 0.2 * WIDTH / 2
    circle = math.pi * radius**2
    first, second = _drawn_apart(400)
    assert abs(_area(first)) == pytest.approx(circle, rel=0.01)
    # Overlapping circles are cut where they meet, so no part is a hole twice.
    first, second = _drawn_apart(radius)
    meet = 200 + radius / 2
    assert max(x for x, _ in first) == pytest.approx(meet, abs=0.2)
    assert min(x for x, _ in second) == pytest.approx(meet, abs=0.2)
    lens = 2 * radius**2 * math.acos(0.5) - radius / 2 * math.sqrt(3) * radius
    union = abs(_area(first)) + abs(_area(second))
    assert union == pytest.approx(2 * circle - lens, rel=0.02)
    # Nearby gazes leave no shaded wedge where the circles meet.
    for apart in (0.1, 0.2, 0.4):
        gap = apart * radius
        lens = 2 * radius**2 * math.acos(apart / 2) - gap / 2 * math.sqrt(
            4 * radius**2 - gap**2
        )
        union = sum(abs(_area(ring)) for ring in _drawn_apart(gap))
        assert union == pytest.approx(2 * circle - lens, rel=0.01)
    # Two readers on one point share a circle.
    assert len(_drawn_apart(0)) == 1


def test_the_circle_stays_on_the_screen():
    _, fixations = synthetic.load_synthetic_data()
    fig = _replay(
        fixations=fixations.assign(x=2.0, y=HEIGHT - 1.0), fit_to_monitor=True
    )
    box, ring = _frame(fig, 0)
    left, right = min(x for x, _ in box), max(x for x, _ in box)
    top, bottom = min(y for _, y in box), max(y for _, y in box)
    assert all(left <= x <= right and top <= y <= bottom for x, y in ring)


def test_the_spotlight_alone_can_carry_a_replay():
    words, fixations = synthetic.load_synthetic_data()
    fig = api.animate_scanpath(
        words,
        fixations,
        synthetic.PARTICIPANT,
        synthetic.TRIAL,
        gaze_spotlight=True,
        show_fixations=False,
        show_saccades=False,
    )
    assert len(fig.frames) > 1
    assert len(_frame(fig, 0)) == 2


@pytest.mark.parametrize("dtype", ["float64", "Float64"])
def test_a_fixation_without_a_position_leaves_nothing_clear(dtype):
    _, fixations = synthetic.load_synthetic_data()
    fixations = fixations.astype({"x": dtype})
    fixations.loc[fixations.index[1], "x"] = None
    run = api.animate_scanpath(
        None, fixations, synthetic.PARTICIPANT, synthetic.TRIAL, gaze_spotlight=True
    )
    onsets = fixations["timestamp_ms"] - fixations["timestamp_ms"].iloc[0]
    assert len(_frame(run, onsets.iloc[0])) == 2
    assert len(_frame(run, onsets.iloc[2])) == 2
    assert len(_frame(run, onsets.iloc[1])) == 1


def test_a_spotlight_on_samples_needs_no_fixation_times():
    words, fixations = synthetic.load_synthetic_data()
    samples = fixations.iloc[:3].assign(timestamp_ms=[0, 10, 20])
    fig = api.animate_scanpath(
        words,
        fixations.drop(columns="timestamp_ms"),
        raw_gaze=samples,
        show_fixations=False,
        show_saccades=False,
        gaze_spotlight=True,
    )
    assert fig.layout.meta["scanpath_frame_times_ms"][-1] == 20
    assert len(_frame(fig, 0)) == 2


def test_render_takes_the_spotlight_alone(tmp_path):
    from scanpath_studio import cli

    out = tmp_path / "replay.html"
    alone = ["--animate", "--no-fixations", "--no-saccades"]
    cli.main(["render", "--sample", *alone, "--gaze-spotlight", "-o", str(out)])
    assert "Gaze spotlight" in out.read_text(encoding="utf-8")
    with pytest.raises(SystemExit, match="nothing to replay"):
        cli.main(["render", "--sample", *alone, "-o", str(out)])


@pytest.mark.parametrize(
    ("name", "value"),
    [("spotlight_size", 0.0), ("spotlight_size", 1.5), ("spotlight_shade", 1.1)],
)
def test_a_value_out_of_range_is_refused(name, value):
    with pytest.raises(ValueError, match=name):
        _replay(**{name: value})


def test_the_playback_menu_offers_the_spotlight():
    from streamlit.testing.v1 import AppTest

    from tests.conftest import APP_SCRIPT, editor_key

    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    at.query_params["ui"] = "full"
    at.run()
    at.toggle(key=editor_key(at, "single_animate")).set_value(True).run()
    assert not at.exception
    assert at.session_state["global_gaze_spotlight"] is False
    at.checkbox(key=editor_key(at, "global_gaze_spotlight")).check().run()
    assert not at.exception
    assert at.session_state["global_gaze_spotlight"] is True
