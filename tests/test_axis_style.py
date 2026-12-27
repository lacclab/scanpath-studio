"""Axis titles, ticks and limits set on a chart's axes (`axis_style`)."""

from __future__ import annotations

import plotly.graph_objects as go
import pytest

from scanpath_studio.figures.axis_style import (
    ABOVE_TITLE_NAME,
    AxisText,
    style_axes,
    tick_labels,
)


def _chart() -> go.Figure:
    fig = go.Figure(go.Scatter(x=[0.2, 1.4, 2.7], y=[410, 620, 880]))
    return fig.update_layout(
        xaxis_title_text="Time (s)",
        yaxis_title_text="Horizontal position (px)",
        yaxis_range=[380, 900],
        margin={"l": 10, "r": 10, "t": 10, "b": 10},
        font={"size": 20},
    )


def _above(fig: go.Figure) -> list[go.layout.Annotation]:
    return [
        a for a in fig.layout.annotations if str(a.name).startswith(ABOVE_TITLE_NAME)
    ]


def test_defaults_leave_the_builders_figure_as_it_was() -> None:
    fig = _chart()
    before = fig.to_plotly_json()
    assert style_axes(fig).to_plotly_json() == before


def test_title_none_keeps_it_and_empty_hides_it() -> None:
    fig = style_axes(_chart(), AxisText(title=""), AxisText(title="Position (px)"))
    assert fig.layout.xaxis.title.text is None
    assert fig.layout.yaxis.title.text == "Position (px)"


def test_tick_step_suffix_and_range() -> None:
    fig = style_axes(
        _chart(),
        AxisText(tick_step=1, tick_suffix=" s", range=(3.05, -0.05)),
        AxisText(tick_step=200),
    )
    assert (fig.layout.xaxis.tickmode, fig.layout.xaxis.dtick) == ("linear", 1)
    assert fig.layout.xaxis.range == (-0.05, 3.05)
    assert tick_labels(fig, "x") == ["0 s", "1 s", "2 s", "3 s"]
    assert tick_labels(fig, "y") == ["400", "600", "800"]
    # Half of "3 s", the last label, fits right of the plot.
    assert fig.layout.margin.r > 10


def test_tick_count() -> None:
    fig = style_axes(_chart(), y=AxisText(tick_count=3))
    assert (fig.layout.yaxis.tickmode, fig.layout.yaxis.nticks) == ("auto", 3)


def test_a_reversed_axis_keeps_running_high_to_low() -> None:
    fig = _chart().update_yaxes(range=[900, 380])
    style_axes(fig, y=AxisText(range=(100, 1000)))
    assert fig.layout.yaxis.range == (1000, 100)
    fig = _chart().update_yaxes(range=None, autorange="reversed")
    style_axes(fig, y=AxisText(range=(100, 1000)))
    assert fig.layout.yaxis.range == (1000, 100)
    assert fig.layout.yaxis.autorange is False


@pytest.mark.parametrize("title", [None, "Position (px)"])
def test_y_title_above_the_plot_over_the_tick_labels(title: str | None) -> None:
    fig = style_axes(
        _chart(),
        y=AxisText(title=title, tick_step=200),
        y_title_position="above",
        color="#111111",
    )
    (note,) = _above(fig)
    assert note.text == (title or "Horizontal position (px)")
    assert fig.layout.yaxis.title.text is None
    assert (note.x, note.y, note.xanchor, note.yanchor) == (0, 1, "left", "bottom")
    assert (note.xref, note.yref) == ("x domain", "y domain")
    # Back over "400", the widest label, and room above the plot for the line.
    assert note.xshift < -3 * 0.5 * 20
    assert fig.layout.margin.t >= 1.5 * 20
    assert fig.layout.margin.l >= -note.xshift
    assert note.font.color == "#111111"
    assert fig.layout.yaxis.tickfont.color == "#111111"


def test_styling_again_replaces_the_title_above() -> None:
    fig = style_axes(_chart(), y_title_position="above")
    style_axes(fig, y_title_position="above")
    assert [a.text for a in _above(fig)] == ["Horizontal position (px)"]
    style_axes(fig, y=AxisText(title="Again"), y_title_position="above")
    assert [a.text for a in _above(fig)] == ["Again"]
    style_axes(fig, y_title_position="side")
    assert _above(fig) == []
    assert fig.layout.yaxis.title.text == "Again"


def test_a_hidden_y_title_draws_nothing_above() -> None:
    fig = style_axes(_chart(), y=AxisText(title=""), y_title_position="above")
    assert _above(fig) == []


def test_category_labels_place_the_title_above() -> None:
    fig = go.Figure(
        go.Scatter(x=[180, 200, 175], y=["Text 1", "Text 2", "A longer name"])
    ).update_layout(yaxis_title_text="Texts", font={"size": 10})
    assert tick_labels(fig, "y") == ["Text 1", "Text 2", "A longer name"]
    style_axes(fig, y_title_position="above")
    (note,) = _above(fig)
    assert note.xshift < -len("A longer name") * 0.5 * 10


def test_named_ticks_keep_their_names() -> None:
    fig = go.Figure(go.Scatter(x=[180, 200], y=[0, 1])).update_yaxes(
        tickmode="array", tickvals=[0, 1], ticktext=["Text 1", "Text 2"]
    )
    style_axes(fig, y=AxisText(tick_step=1, tick_count=3, tick_suffix="!"))
    assert fig.layout.yaxis.tickmode == "array"
    assert tick_labels(fig, "y") == ["Text 1!", "Text 2!"]


def test_every_panel_of_a_figure_of_several() -> None:
    from plotly.subplots import make_subplots

    fig = make_subplots(rows=1, cols=2)
    fig.add_scatter(x=[0, 1], y=[400, 800], row=1, col=1)
    fig.add_scatter(x=[0, 2], y=[300, 900], row=1, col=2)
    fig.update_yaxes(title_text="Position (px)")
    style_axes(
        fig,
        AxisText(tick_suffix=" s", range=(0, 3)),
        AxisText(tick_step=200),
        y_title_position="above",
    )
    assert fig.layout.xaxis2.ticksuffix == " s"
    assert fig.layout.xaxis2.range == (0, 3)
    assert fig.layout.yaxis2.dtick == 200
    assert sorted((a.xref, a.yref) for a in _above(fig)) == [
        ("x domain", "y domain"),
        ("x2 domain", "y2 domain"),
    ]
    style_axes(fig)
    assert _above(fig) == []
    assert fig.layout.yaxis2.title.text == "Position (px)"
