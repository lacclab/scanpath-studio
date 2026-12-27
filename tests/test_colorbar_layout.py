"""Several colour bars each get a place of their own.

`_colorbar_dict` puts every bar of one orientation at one spot, so a word
heatmap's scale and the fixations' numeric colour scale need positions of
their own, or their gradients, titles and ticks are drawn over each other.
"""

from __future__ import annotations

import pandas as pd
import pytest

from scanpath_studio import api
from scanpath_studio.figures import plots
from scanpath_studio.figures.figure_fields import FigureSettings
from scanpath_studio.figures.plots import _COLORBAR_RESERVE_PX, _colorbar_owners


def _frames(participant: str = "p"):
    words = pd.DataFrame(
        {
            "participant_id": [participant] * 2,
            "trial_id": ["t"] * 2,
            "text_id": ["text"] * 2,
            "word_id": [1, 2],
            "text": ["One", "Two"],
            "line_idx": [0, 0],
            "x": [100, 200],
            "y": [100, 100],
            "width": [80, 80],
            "height": [20, 20],
        }
    )
    fixations = pd.DataFrame(
        {
            "participant_id": [participant] * 4,
            "trial_id": ["t"] * 4,
            "text_id": ["text"] * 4,
            "x": [110, 120, 210, 220],
            "y": [110] * 4,
            "duration_ms": [100, 200, 300, 300],
            "timestamp_ms": [0, 100, 300, 600],
            "order_in_trial": [1, 2, 3, 4],
            "fixation_id": [1, 2, 3, 4],
            "word_id": [1, 1, 2, 2],
        }
    )
    return words, fixations


def _options(orientation: str, heatmap: bool = True) -> dict:
    return dict(
        show_heatmap=heatmap,
        heatmap_style="Word boxes",
        color_by="timestamp_ms",
        fixation_colorscale="Plasma",
        show_fixation_colorbar=True,
        show_heatmap_colorbar=True,
        fixation_colorbar_orientation=orientation,
        heatmap_colorbar_orientation=orientation,
        canvas_width=800,
        canvas_height=600,
        base_font_size=16,
    )


def _plot_size(fig) -> tuple[float, float]:
    m = fig.layout.margin
    return (
        fig.layout.width - (m.l or 0) - (m.r or 0),
        fig.layout.height - (m.t or 0) - (m.b or 0),
    )


def _bars(fig) -> list:
    return [owner.colorbar for owner in _colorbar_owners(fig)]


class TestTheStaticFigure:
    def test_vertical_bars_stand_side_by_side(self):
        words, fixations = _frames()
        one = plots.make_scanpath_figure(
            words, fixations, **_options("Vertical", heatmap=False)
        )
        two = plots.make_scanpath_figure(words, fixations, **_options("Vertical"))
        bars = _bars(two)
        assert len(bars) == 2
        assert bars[0].x == pytest.approx(1.02)
        assert bars[1].x > bars[0].x + 0.1
        assert len({bar.y for bar in bars}) == 1
        # The figure grows to hold the second bar; the plot keeps its size.
        assert two.layout.margin.r > one.layout.margin.r
        assert _plot_size(two) == _plot_size(one)

    def test_horizontal_bars_stack_below(self):
        words, fixations = _frames()
        one = plots.make_scanpath_figure(
            words, fixations, **_options("Horizontal", heatmap=False)
        )
        two = plots.make_scanpath_figure(words, fixations, **_options("Horizontal"))
        bars = _bars(two)
        assert len(bars) == 2
        assert bars[0].y == pytest.approx(-0.04)
        assert bars[1].y < bars[0].y - 0.1
        assert two.layout.margin.b > one.layout.margin.b
        assert _plot_size(two) == _plot_size(one)

    @pytest.mark.parametrize("orientation", ["Vertical", "Horizontal"])
    def test_one_bar_keeps_its_geometry(self, orientation):
        words, fixations = _frames()
        fig = plots.make_scanpath_figure(
            words, fixations, **_options(orientation, heatmap=False)
        )
        (bar,) = _bars(fig)
        expected = plots._colorbar_dict("Timestamp (ms)", orientation=orientation)
        assert (bar.x, bar.y, bar.len) == (
            expected["x"],
            expected["y"],
            expected["len"],
        )
        if orientation == "Vertical":
            assert fig.layout.margin.r == _COLORBAR_RESERVE_PX


@pytest.mark.parametrize("layout", ["overlay", "side_by_side", "stacked"])
@pytest.mark.parametrize("orientation", ["Vertical", "Horizontal"])
def test_a_comparison_separates_its_bars(layout, orientation):
    words_a, fix_a = _frames("p")
    words_b, fix_b = _frames("q")
    fig = plots.make_comparison_figure(
        pd.concat([words_a, words_b], ignore_index=True),
        pd.concat([fix_a, fix_b], ignore_index=True),
        ("p", "t"),
        ("q", "t"),
        layout=layout,
        **{**_options(orientation), "color_by": "duration_ms"},
    )
    bars = _bars(fig)
    assert len(bars) == 2
    positions = {(bar.x, bar.y) for bar in bars}
    assert len(positions) == 2
    if orientation == "Vertical":
        assert fig.layout.margin.r >= _COLORBAR_RESERVE_PX


def _comparison(fixations, layout: str, **options):
    words_a, fix_a = _frames("p")
    words_b, fix_b = _frames("q")
    return plots.make_comparison_figure(
        pd.concat([words_a, words_b], ignore_index=True),
        fixations(fix_a, fix_b),
        ("p", "t"),
        ("q", "t"),
        layout=layout,
        **{**_options("Vertical", heatmap=False), "color_by": "duration_ms", **options},
    )


LAYOUTS = ["overlay", "side_by_side", "stacked"]


#: Hides every fixation: each is longer than 1 ms.
_HIDE_ALL = {"fixation_flags": {"long": {"mode": "Hide", "threshold_ms": 1}}}
#: Scanpath A's states: whether it draws filled, metric-coloured markers.
_A_STATES = {
    "A draws": ({}, True),
    "A has no fixations": ({}, False),
    "A hides them all": ({"style_a": _HIDE_ALL}, False),
    "A is hollow_fixations": ({"style_a": {"hollow_fixations": True}}, False),
}


def _size(fig) -> tuple:
    m = fig.layout.margin
    return fig.layout.width, fig.layout.height, m.r, m.b


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("orientation", ["Vertical", "Horizontal"])
@pytest.mark.parametrize("a_state", list(_A_STATES))
@pytest.mark.parametrize("b_hollow", [False, True], ids=["B filled", "B hollow"])
def test_a_bar_is_drawn_and_given_room_only_when_a_track_can_draw_it(
    layout, orientation, a_state, b_hollow
):
    """Hollow markers carry no bar, so the first track with filled markers
    left to draw draws it, and room is kept for it exactly when it is drawn."""
    options, a_draws = _A_STATES[a_state]

    def fixations(fix_a, fix_b):
        if a_state == "A has no fixations":
            return fix_b
        return pd.concat([fix_a, fix_b], ignore_index=True)

    options = {
        **options,
        "fixation_colorbar_orientation": orientation,
        **({"style_b": {"hollow_fixations": True}} if b_hollow else {}),
    }
    coloured = _comparison(fixations, layout, **options)
    plain = _comparison(fixations, layout, **options, color_by=None)
    drawn = a_draws or not b_hollow
    assert len(_bars(coloured)) == int(drawn)
    # The overlay hangs a vertical bar off its right edge.
    roomless = layout == "overlay" and orientation == "Vertical"
    assert (_size(coloured) != _size(plain)) == (drawn and not roomless)


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("orientation", ["Vertical", "Horizontal"])
def test_a_comparison_without_fixations_keeps_no_room_for_their_bar(
    layout, orientation
):
    def both(fix_a, fix_b):
        return pd.concat([fix_a, fix_b], ignore_index=True)

    options = {"show_fixations": False, "fixation_colorbar_orientation": orientation}
    coloured = _comparison(both, layout, **options)
    plain = _comparison(both, layout, **options, color_by=None)
    assert _bars(coloured) == []
    assert _size(coloured) == _size(plain)


def test_a_comparisons_colour_scale_spans_the_fixations_it_draws():
    """As on the static figure, a fixation the *Hide* options drop does not
    stretch the shared colour scale."""

    def b_at_half_duration(fix_a, fix_b):
        halved = fix_b.assign(duration_ms=fix_b["duration_ms"] / 2)
        return pd.concat([fix_a, halved], ignore_index=True)

    # A draws its 100 and 200 ms fixations; B draws 50 to 150 ms.
    hide_long = {"fixation_flags": {"long": {"mode": "Hide", "threshold_ms": 250}}}
    fig = _comparison(b_at_half_duration, "side_by_side", style_a=hide_long)
    (owner,) = _colorbar_owners(fig)
    assert (owner.cmin, owner.cmax) == (50, 200)


def test_the_readings_overlay_bar_comes_from_the_first_reading_that_draws():
    words, fixations = _frames()
    options = {**_options("Vertical", heatmap=False), "color_by": "duration_ms"}
    fig = plots.make_readings_overlay_figure(
        words, [("A", fixations.iloc[:0]), ("B", fixations)], **options
    )
    assert len(_bars(fig)) == 1
    off = plots.make_readings_overlay_figure(
        words,
        [("A", fixations), ("B", fixations)],
        **{**options, "show_fixation_colorbar": False},
    )
    assert _bars(off) == []


@pytest.mark.parametrize("symbol", ["circle", "heart"])
def test_readings_with_no_finite_metric_do_not_claim_the_colour_bar(symbol):
    words, fixations = _frames()
    missing = fixations.assign(metric=float("nan"))
    readings = [("Missing", missing)]
    options = {
        **_options("Vertical", heatmap=False),
        "fixation_symbol": symbol,
        "color_by": "metric",
    }
    coloured = plots.make_readings_overlay_figure(words, readings, **options)
    plain = plots.make_readings_overlay_figure(
        words, readings, **{**options, "color_by": None}
    )
    assert _bars(coloured) == []
    assert _size(coloured) == _size(plain)

    readings.append(("Measured", fixations.assign(metric=fixations["duration_ms"])))
    mixed = plots.make_readings_overlay_figure(words, readings, **options)
    (bar,) = _colorbar_owners(mixed)
    assert (bar.cmin, bar.cmax) == (100, 300)
    if symbol == "circle":
        assert next(t.name for t in mixed.data if t.marker is bar) == "Measured"


@pytest.mark.parametrize("orientation", ["Vertical", "Horizontal"])
def test_the_readings_overlay_keeps_room_for_its_bar(orientation):
    """As on the static figure, the bar takes room beside or below the plot
    rather than from it, so the true-to-scale text keeps its size."""
    words, fixations = _frames()
    options = {**_options(orientation, heatmap=False), "color_by": "duration_ms"}
    readings = [("A", fixations), ("B", fixations)]
    fig = plots.make_readings_overlay_figure(words, readings, **options)
    plain = plots.make_readings_overlay_figure(
        words, readings, **{**options, "color_by": None}
    )
    assert _plot_size(fig) == _plot_size(plain)
    static = plots.make_scanpath_figure(words, fixations, **options)
    margin, static_margin = fig.layout.margin, static.layout.margin
    assert (margin.r, margin.b) == (static_margin.r, static_margin.b)


def test_the_word_heatmap_bar_names_dwell_not_fixation_duration():
    words, fixations = _frames()
    options = {
        **_options("Vertical"),
        "color_by": "duration_ms",
        "heatmap_metric": "duration_ms",
    }
    fig = plots.make_scanpath_figure(words, fixations, **options)
    titles = sorted(bar.title.text for bar in _bars(fig))
    assert titles == [
        "Duration (ms)",
        "Dwell time per word (ms)<br>0–600 ms · this trial",
    ]
    log = plots.make_scanpath_figure(
        words, fixations, **{**options, "heatmap_norm": "Log"}
    )
    assert "Dwell time per word (ms) (log)<br>0–600 ms · this trial" in [
        b.title.text for b in _bars(log)
    ]
    fourfold = fixations.assign(duration_ms=4 * fixations["duration_ms"])
    other = plots.make_scanpath_figure(words, fourfold, **options)
    assert any("0–2400 ms · this trial" in bar.title.text for bar in _bars(other))
    shared = plots.make_scanpath_figure(
        words, fourfold, **{**options, "heatmap_color_range": (0, 600)}
    )
    assert any("0–600 ms · fixed range" in bar.title.text for bar in _bars(shared))


class TestEachBarIsItsOwn:
    """The fixations' bar and the heatmap's have their own switch and style."""

    def test_one_switch_leaves_the_other_bar(self):
        words, fixations = _frames()
        fig = plots.make_scanpath_figure(
            words,
            fixations,
            **{**_options("Vertical"), "show_fixation_colorbar": False},
        )
        (bar,) = _bars(fig)
        assert "Timestamp" not in str(bar.title.text)

    def test_a_vertical_and_a_horizontal_bar_each_get_their_margin(self):
        words, fixations = _frames()
        alone = plots.make_scanpath_figure(
            words, fixations, **_options("Vertical", heatmap=False)
        )
        fig = plots.make_scanpath_figure(
            words,
            fixations,
            **{**_options("Vertical"), "heatmap_colorbar_orientation": "Horizontal"},
        )
        bars = _bars(fig)
        assert sorted(bar.orientation == "h" for bar in bars) == [False, True]
        # Each bar alone in its orientation keeps its own spot.
        vertical = next(bar for bar in bars if bar.orientation != "h")
        horizontal = next(bar for bar in bars if bar.orientation == "h")
        assert vertical.x == pytest.approx(1.02)
        assert horizontal.y == pytest.approx(-0.04)
        assert fig.layout.margin.r == _COLORBAR_RESERVE_PX
        assert fig.layout.margin.b > alone.layout.margin.b
        assert _plot_size(fig) == _plot_size(alone)

    def test_each_bar_takes_its_own_tick_style(self):
        words, fixations = _frames()
        fig = plots.make_scanpath_figure(
            words,
            fixations,
            **{
                **_options("Vertical"),
                "fixation_colorbar_tickangle": 45,
                "heatmap_colorbar_tickfont_size": 9,
            },
        )
        angles = sorted(int(bar.tickangle or 0) for bar in _bars(fig))
        sizes = sorted(int(bar.tickfont.size) for bar in _bars(fig))
        assert angles == [0, 45]
        assert sizes == [9, 12]


SAMPLES = pd.DataFrame(
    {
        "participant_id": "p",
        "trial_id": "t",
        "text_id": "text",
        "x": [100.0, 140.0, 180.0, 220.0],
        "y": [110.0] * 4,
        "timestamp_ms": [5000.0, 5400.0, 6100.0, 7000.0],
    }
)


class TestTheRawGazeBar:
    """The samples' time has a colour bar, wherever nothing else shows it."""

    @staticmethod
    def _figure(samples: pd.DataFrame = SAMPLES, **options):
        words, fixations = _frames()
        settings = {
            "canvas_width": 800,
            "canvas_height": 600,
            "base_font_size": 16,
            "show_raw_gaze": True,
            **options,
        }
        return plots.make_scanpath_figure(
            words, fixations, raw_gaze=samples, settings=FigureSettings(**settings)
        )

    def test_it_counts_seconds_from_the_first_sample(self):
        fig = self._figure()
        (bar,) = _bars(fig)
        assert bar.title.text.replace("<br>", " ") == "Time since first sample (s)"
        assert list(bar.ticktext) == ["0", "0.5", "1", "1.5", "2"]
        assert list(bar.tickvals) == [5000, 5500, 6000, 6500, 7000]
        (samples,) = (t for t in fig.data if t.name == "Raw gaze")
        assert (samples.marker.cmin, samples.marker.cmax) == (5000, 7000)
        assert fig.layout.margin.r == _COLORBAR_RESERVE_PX

    def test_samples_without_a_clock_are_on_their_order(self):
        samples = SAMPLES.drop(columns="timestamp_ms").assign(sample_index=range(4))
        (bar,) = _bars(self._figure(samples))
        assert bar.title.text == "Sample order"

    @pytest.mark.parametrize(
        ("samples", "options"),
        [
            (SAMPLES, {"raw_gaze_color_mode": "One color"}),
            (SAMPLES, {"show_raw_gaze_colorbar": False}),
            (SAMPLES, {"show_raw_gaze": False}),
            # The axis is the samples' time already.
            (SAMPLES, {"x_field": "timestamp_ms"}),
            # One moment has no range.
            (SAMPLES.assign(timestamp_ms=5000.0), {}),
        ],
        ids=["one color", "switched off", "no samples", "time axis", "one moment"],
    )
    def test_no_scale_draws_no_bar_and_keeps_no_room(self, samples, options):
        fig = self._figure(samples, **options)
        assert not _bars(fig)
        assert (fig.layout.margin.r or 0) < _COLORBAR_RESERVE_PX

    @pytest.mark.parametrize("orientation", ["Vertical", "Horizontal"])
    def test_it_stands_beside_the_fixations_bar(self, orientation):
        both = {
            "color_by": "duration_ms",
            "fixation_colorscale": "Plasma",
            "fixation_colorbar_orientation": orientation,
            "raw_gaze_colorbar_orientation": orientation,
        }
        fig = self._figure(**both)
        bars = _bars(fig)
        assert len(bars) == 2
        assert len({(bar.x, bar.y) for bar in bars}) == 2
        alone = self._figure(raw_gaze_colorbar_orientation=orientation)
        assert _plot_size(fig) == _plot_size(alone)

    @pytest.mark.parametrize("orientation", ["Vertical", "Horizontal"])
    def test_a_replay_draws_it_on_the_whole_readings_scale(self, orientation):
        words, fixations = _frames()
        style = {
            "color_by": "duration_ms",
            "fixation_colorbar_orientation": orientation,
            "raw_gaze_colorbar_orientation": orientation,
        }
        fig = api.animate_scanpath(
            words, fixations, raw_gaze=SAMPLES, gaze_history="all", **style
        )
        gaze = [t for t in fig.data if (t.name or "").startswith("Raw gaze")]
        # The samples, and the trace that carries their bar.
        assert [(t.marker.cmin, t.marker.cmax) for t in gaze] == [(5000, 7000)] * 2
        assert len({t.marker.colorscale for t in gaze}) == 1
        bars = _bars(fig)
        assert len(bars) == 2
        assert len({(bar.x, bar.y) for bar in bars}) == 2

    def test_a_replay_keeps_it_through_a_blink(self):
        """No frame draws on the trace with the bar: one that empties it, as a
        blink empties the samples, would take the bar away."""
        words, fixations = _frames()
        fig = api.animate_scanpath(words, fixations, raw_gaze=SAMPLES)
        (carrier,) = (i for i, t in enumerate(fig.data) if t.marker.showscale)
        assert fig.frames
        assert all(carrier not in frame.traces for frame in fig.frames)

    def test_a_replay_draws_it_whatever_the_static_charts_axes(self):
        words, fixations = _frames()
        fig = plots.make_scanpath_animation(
            words,
            fixations,
            raw_gaze=SAMPLES,
            settings=FigureSettings(
                canvas_width=800,
                canvas_height=600,
                base_font_size=16,
                show_raw_gaze=True,
                x_field="timestamp_ms",
            ),
        )
        assert len(_bars(fig)) == 1

    def test_a_comparison_draws_none(self):
        words, fixations = _frames()
        other_words, other_fixations = _frames("q")
        fig = api.compare_scanpaths(
            pd.concat([words, other_words]),
            pd.concat([fixations, other_fixations]),
            ("p", "t"),
            ("q", "t"),
            raw_gaze=SAMPLES,
            show_raw_gaze=True,
        )
        assert any(t.name and "aw gaze" in t.name for t in fig.data)
        assert not _bars(fig)
