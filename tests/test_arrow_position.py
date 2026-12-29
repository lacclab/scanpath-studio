"""Direction arrows at the saccades' ends (``saccade_arrow_position="End"``).

Each arrowhead's point is the saccade's end and its ``marker.standoff`` the
radius of the fixation marker there, so the tip touches that marker's edge."""

from __future__ import annotations

import itertools

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import pytest

from scanpath_studio import api

_WORDS = pd.DataFrame(
    {
        "participant_id": "p",
        "trial_id": "t",
        "word_id": [1, 2, 3],
        "text": ["The", "cat", "sat"],
        "x": [100, 200, 300],
        "y": [150, 150, 150],
        "width": [100, 100, 100],
        "height": [100, 100, 100],
    }
)
_X = [120.0, 250.0, 180.0, 350.0]
_Y = [200.0, 201.0, 199.0, 205.0]
_RECORDED = {
    "NEXT_SAC_START_X": [125.0, 245.0, 185.0, np.nan],
    "NEXT_SAC_START_Y": [200.0, 201.0, 199.0, np.nan],
    "NEXT_SAC_END_X": [245.0, 185.0, 345.0, np.nan],
    "NEXT_SAC_END_Y": [205.0, 190.0, 200.0, np.nan],
}


def _tables(**columns) -> tuple[pd.DataFrame, pd.DataFrame]:
    fixations = pd.DataFrame(
        {
            "participant_id": "p",
            "trial_id": "t",
            "fixation_id": [1, 2, 3, 4],
            "word_id": [1, 2, 1, 3],
            "x": _X,
            "y": _Y,
            "duration_ms": [200, 60, 250, 500],
            "timestamp_ms": [0, 210, 300, 600],
        }
    ).assign(**columns)
    words, fixations = api.load_scanpath_data(_WORDS, fixations)
    return words, fixations


def _static(tables, **options):
    return api.plot_scanpath(*tables, "p", "t", **options)


def _compare(tables, **options):
    return api.compare_scanpaths(*tables, ("p", "t"), ("p", "t"), **options)


def _replay(tables, **options):
    return api.animate_scanpath(*tables, "p", "t", **options)


def _arrows(fig):
    """The first scanpath's arrowhead trace; a replay's as its last frame, with
    every saccade drawn, leaves it."""
    index = next(i for i, t in enumerate(fig.data) if t.marker.symbol == "arrow")
    trace = go.Scatter(fig.data[index])
    if fig.frames:
        last = fig.frames[-1]
        trace.update(last.data[list(last.traces).index(index)].to_plotly_json())
    return trace


def _radii(fig) -> list[float]:
    """The first scanpath's marker radii, outline included, in reading order."""
    markers = next(
        t
        for t in fig.data
        if "markers" in (t.mode or "")
        and t.marker.symbol != "arrow"
        and np.size(t.marker.size) == len(_X)
    )
    return [(size + markers.marker.line.width) / 2 for size in markers.marker.size]


@pytest.mark.parametrize("draw", [_static, _compare, _replay])
def test_an_end_arrow_touches_the_marker_its_saccade_lands_on(draw):
    fig = draw(_tables(), show_saccade_arrows=True, saccade_arrow_position="End")
    arrows = _arrows(fig)
    assert list(arrows.x) == _X[1:]
    assert list(arrows.y) == _Y[1:]
    radii = _radii(fig)
    assert len(set(radii)) > 1
    assert list(arrows.marker.standoff) == pytest.approx(radii[1:])


@pytest.mark.parametrize("draw", [_static, _compare, _replay])
def test_the_middle_is_the_default_and_stands_back_from_nothing(draw):
    arrows = _arrows(draw(_tables(), show_saccade_arrows=True))
    assert list(arrows.x) == [(a + b) / 2 for a, b in itertools.pairwise(_X)]
    assert arrows.marker.standoff is None


@pytest.mark.parametrize("draw", [_static, _compare, _replay])
def test_the_position_moves_no_arrows_heading(draw):
    middle, end = (
        _arrows(
            draw(_tables(), show_saccade_arrows=True, saccade_arrow_position=position)
        )
        for position in ("Middle", "End")
    )
    assert list(middle.marker.angle) == list(end.marker.angle)


@pytest.mark.parametrize("draw", [_static, _compare, _replay])
def test_with_fixations_hidden_the_tip_is_on_the_end_point(draw):
    fig = draw(
        _tables(),
        show_saccade_arrows=True,
        saccade_arrow_position="End",
        show_fixations=False,
    )
    arrows = _arrows(fig)
    assert list(arrows.x) == _X[1:]
    assert set(arrows.marker.standoff) == {0.0}


def test_a_hidden_fixation_has_no_marker_to_stand_back_from():
    fig = _static(
        _tables(),
        show_saccade_arrows=True,
        saccade_arrow_position="End",
        fixation_flags={"short": {"mode": "Hide", "threshold_ms": 80.0}},
    )
    standoff = _arrows(fig).marker.standoff
    assert standoff[0] == 0.0
    assert min(standoff[1:]) > 0


@pytest.mark.parametrize("draw", [_static, _compare, _replay])
@pytest.mark.parametrize(
    "look",
    [
        {"fixation_outline_width": 4.0},
        {"hollow_fixations": True},
        {"color_by": "duration_ms"},
    ],
)
def test_the_outline_counts_as_part_of_the_marker(draw, look):
    if draw is _compare and "hollow_fixations" in look:
        look = {"style_a": look, "style_b": look}
    fig = draw(
        _tables(), show_saccade_arrows=True, saccade_arrow_position="End", **look
    )
    assert list(_arrows(fig).marker.standoff) == pytest.approx(_radii(fig)[1:])


@pytest.mark.parametrize("draw", [_static, _compare, _replay])
def test_repeated_row_labels_keep_each_marker_its_own_radius(draw):
    words, fixations = _tables()
    fig = draw(
        (words, fixations.set_axis([0, 1, 0, 1])),
        show_saccade_arrows=True,
        saccade_arrow_position="End",
    )
    assert list(_arrows(fig).marker.standoff) == pytest.approx(_radii(fig)[1:])


@pytest.mark.parametrize("draw", [_static, _compare])
def test_a_recorded_saccades_arrow_is_at_its_recorded_end(draw):
    fig = draw(
        _tables(**_RECORDED),
        show_saccade_arrows=True,
        saccade_arrow_position="End",
        saccade_source="Recorded",
    )
    arrows = _arrows(fig)
    assert list(arrows.x) == _RECORDED["NEXT_SAC_END_X"][:-1]
    assert list(arrows.marker.standoff) == pytest.approx(_radii(fig)[1:])


def test_a_filtered_class_takes_its_end_arrows_with_it():
    """Each remaining arrow keeps its own marker's radius."""
    fig = _static(
        _tables(),
        show_saccade_arrows=True,
        saccade_arrow_position="End",
        saccade_types=["regression"],
    )
    arrows = _arrows(fig)
    assert list(arrows.x) == [_X[2]]
    assert list(arrows.marker.standoff) == pytest.approx([_radii(fig)[2]])


def test_an_arcs_end_arrow_comes_down_onto_the_fixation():
    """On an arc the arrowhead heads down into its end, by the slope of the
    arch's last stretch: less steeply than the tangent at the end point."""
    fig = _static(
        _tables(),
        show_saccade_arrows=True,
        saccade_arrow_position="End",
        saccade_render_mode="Arc",
    )
    arrows = _arrows(fig)
    assert list(arrows.x) == _X[1:]
    # Clockwise from up: 90 is level to the right, 180 straight down.
    tangent = 90 + np.degrees(np.arctan2(0.28 * 130 + 1, 65))
    assert 90 < arrows.marker.angle[0] < tangent
    assert -180 < arrows.marker.angle[1] < -90
