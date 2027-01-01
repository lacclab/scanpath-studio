"""Where each legend sits (Figure → Legends).

Each legend kind can be moved to a spot of its own, laid out as a stack or a
row and given a text size, on top of its layer's own show/hide switch. Auto
throughout keeps the default placement. An outside spot grows the figure
so the equal-aspect plot region — and the true-to-scale text — keeps its size.
"""

from __future__ import annotations

import math
from types import SimpleNamespace

import pandas as pd
import plotly.graph_objects as go
import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from scanpath_studio.figures import plots
from scanpath_studio.figures.figure_style import LEGEND_POSITIONS
from scanpath_studio.figures.plots import (
    apply_legend_layout,
    legend_spec_text,
    normalize_legend_layout,
    parse_legend_spec,
)

streamlit_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = streamlit_testing.AppTest


def _plot_region(fig) -> tuple[float, float]:
    m = fig.layout.margin
    return (
        fig.layout.width - (m.l or 0) - (m.r or 0),
        fig.layout.height - (m.t or 0) - (m.b or 0),
    )


def _figure(*, comparing: bool = False) -> go.Figure:
    """A bare figure carrying one entry of each legend kind."""
    fig = go.Figure()
    for name in ("forward", "regression"):
        fig.add_trace(
            go.Scatter(x=[None], y=[None], name=name, legendgroup="saccade_type")
        )
    fig.add_trace(
        go.Scatter(x=[None], y=[None], name="line: 1", meta=plots._COLORS_LEGEND_META)
    )
    if comparing:
        for label in ("A · p1", "B · p2"):
            fig.add_trace(go.Scatter(x=[None], y=[None], name=label, legendgroup=label))
    fig.update_layout(width=800, height=600, margin=dict(l=0, r=0, t=60, b=0))
    return fig


class TestTheLayoutValue:
    def test_auto_everywhere_is_the_default(self):
        layout = normalize_legend_layout(None)
        assert set(layout) == set(plots.LEGEND_KINDS)
        assert all(not plots.legend_is_moved(spec) for spec in layout.values())

    @pytest.mark.parametrize(
        "bad",
        [
            {"sacades": {"position": "right-outside"}},
            {"saccades": {"position": "middle"}},
            {"saccades": {"arrangement": "diagonal"}},
            {"saccades": {"size": 0}},
            {"saccades": {"colour": "red"}},
        ],
    )
    def test_a_typo_raises_rather_than_drawing_the_default(self, bad):
        with pytest.raises(
            ValueError,
            match="Legend arrangement|Legend position|Legend size|Unknown legend",
        ):
            normalize_legend_layout(bad)

    def test_the_spec_text_round_trips(self):
        spec = parse_legend_spec("right-outside,14,stacked")
        assert spec == {
            "position": "right-outside",
            "arrangement": "stacked",
            "size": 14,
        }
        full = normalize_legend_layout({"saccades": spec})["saccades"]
        assert parse_legend_spec(legend_spec_text(full)) == spec

    def test_every_spot_is_offered_inside_and_outside(self):
        spots = {
            "top-left",
            "top-center",
            "top-right",
            "left",
            "right",
            "bottom-left",
            "bottom-center",
            "bottom-right",
        }
        assert set(plots.LEGEND_POSITIONS) == {"auto"} | {
            f"{spot}-{side}" for spot in spots for side in ("outside", "inside")
        }


class TestMovingTraceLegends:
    def test_auto_moves_only_the_saccade_types_and_blackens_the_text(self):
        fig = _figure()
        apply_legend_layout(fig, None)
        assert [t.legend for t in fig.data] == ["legend3", "legend3", None]
        assert fig.layout.legend.font.color == "#000000"
        assert "legend2" not in fig.to_dict()["layout"]

    @pytest.mark.parametrize(
        "position", [p for p in plots.LEGEND_POSITIONS if p.endswith("-outside")]
    )
    def test_an_outside_spot_keeps_the_plot_region(self, position):
        fig = _figure()
        region = _plot_region(fig)
        apply_legend_layout(fig, {"saccades": {"position": position}})
        assert _plot_region(fig) == pytest.approx(region)
        assert {t.legend for t in fig.data if t.legendgroup == "saccade_type"} == {
            "legend3"
        }

    @pytest.mark.parametrize(
        "position", [p for p in plots.LEGEND_POSITIONS if p.endswith("-inside")]
    )
    def test_inside_spots_do_not_grow_the_figure(self, position):
        fig = _figure()
        apply_legend_layout(fig, {"saccades": {"position": position}})
        # The plot keeps its size; only the default legend's strip can shrink.
        assert _plot_region(fig) == pytest.approx((800, 540))
        assert fig.layout.width == 800 and fig.layout.height <= 600
        legend = fig.layout.legend3
        assert 0 <= legend.x <= 1 and 0 <= legend.y <= 1

    @pytest.mark.parametrize(
        ("position", "xanchor", "yanchor", "x", "y"),
        [
            ("top-left-inside", "left", "top", 0, 1),
            ("top-center-inside", "center", "top", 0.5, 1),
            ("top-center-outside", "center", "bottom", 0.5, 1),
            ("bottom-right-outside", "right", "top", 1, 0),
            ("bottom-center-inside", "center", "bottom", 0.5, 0),
            ("left-outside", "right", "middle", 0, 0.5),
            ("left-inside", "left", "middle", 0, 0.5),
            ("right-outside", "left", "middle", 1, 0.5),
        ],
    )
    def test_each_spot_anchors_its_legend(self, position, xanchor, yanchor, x, y):
        fig = _figure()
        apply_legend_layout(fig, {"saccades": {"position": position}})
        legend = fig.layout.legend3
        assert (legend.xanchor, legend.yanchor) == (xanchor, yanchor)
        # An outside spot sits off the plot, on its own edge (past the default
        # legend, above it); along that edge it is where the spot says.
        if position.endswith("outside") and yanchor == "middle":
            assert (legend.x < 0) if x == 0 else (legend.x > 1)
            assert legend.y == pytest.approx(y)
        elif position.endswith("outside"):
            assert (legend.y > 1) if y == 1 else (legend.y < 0)
            assert legend.x == pytest.approx(x)
        else:
            assert legend.x == pytest.approx(x, abs=0.05)
            assert legend.y == pytest.approx(y, abs=0.05)

    def test_the_sides_run_down_and_the_middles_across(self):
        """Left and right stack down the side; top and bottom centre make a row."""
        fig = _figure(comparing=True)
        apply_legend_layout(
            fig,
            {
                "compare": {"position": "left-outside"},
                "saccades": {"position": "bottom-center-outside"},
                "colors": {"position": "right-inside"},
            },
            comparing=True,
        )
        assert fig.layout.legend2.orientation == "v"
        assert fig.layout.legend3.orientation == "h"
        assert fig.layout.legend4.orientation == "v"

    def test_arrangement_and_size_reach_the_legend(self):
        fig = _figure()
        apply_legend_layout(
            fig,
            {
                "saccades": {
                    "position": "right-outside",
                    "arrangement": "side-by-side",
                    "size": 20,
                }
            },
        )
        assert fig.layout.legend3.orientation == "h"
        assert fig.layout.legend3.font.size == 20

    def test_compare_entries_are_told_from_the_colour_entries(self):
        fig = _figure(comparing=True)
        apply_legend_layout(
            fig,
            {
                "compare": {"position": "left-outside"},
                "colors": {"position": "bottom-left-outside"},
            },
            comparing=True,
        )
        by_name = {t.name: t.legend for t in fig.data}
        assert by_name["A · p1"] == by_name["B · p2"] == "legend2"
        assert by_name["line: 1"] == "legend4"
        # The saccade types have their own legend wherever the others go.
        assert by_name["forward"] == "legend3"

    @pytest.mark.parametrize(
        ("position", "axis"),
        [
            ("right-outside", "x"),
            ("left-inside", "x"),
            ("top-center-outside", "y"),
            ("bottom-right-inside", "y"),
        ],
    )
    def test_two_legends_on_one_spot_stack(self, position, axis):
        fig = _figure(comparing=True)
        apply_legend_layout(
            fig,
            {"compare": {"position": position}, "saccades": {"position": position}},
            comparing=True,
        )
        first, second = fig.layout.legend2, fig.layout.legend3
        assert getattr(first, axis) != getattr(second, axis)


class TestTheEmptyLegendStrip:
    """Once every entry has left the default legend, its strip above the plot
    goes too — the Compare overlay's as well as a single trial's."""

    def test_the_overlay_hands_its_strip_back(self):
        import scanpath_studio as sps

        words, fixations = sps.load_sample_data()
        (p1, t1), (p2, t2) = sps.list_trials(words, fixations).iloc[:2].values.tolist()
        kept = sps.compare_scanpaths(words, fixations, (p1, t1), (p2, t2))
        moved = sps.compare_scanpaths(
            words,
            fixations,
            (p1, t1),
            (p2, t2),
            legend_layout={"compare": {"position": "right-outside"}},
        )
        assert moved.layout.margin.t == 0
        assert _plot_region(moved) == pytest.approx(_plot_region(kept))

    def test_legends_above_stand_on_the_text_not_the_plot_edge(self):
        """The plot reaches past the text; a legend above it sits just over
        the topmost word or fixation instead of floating at the plot's edge."""
        import scanpath_studio as sps

        words, fixations = sps.load_sample_data()
        (p1, t1), (p2, t2) = sps.list_trials(words, fixations).iloc[:2].values.tolist()
        fig = sps.compare_scanpaths(
            words,
            fixations,
            (p1, t1),
            (p2, t2),
            legend_layout={"compare": {"position": "top-left-outside"}},
        )
        inset = plots._content_top_inset(fig)
        assert inset > 0
        _w, plot_h = _plot_region(fig)
        # The legend's bottom is a gap above the content's top, inside the plot.
        expected = 1.0 + (plots._LEGEND_GAP_PX - inset) / plot_h
        assert fig.layout.legend2.y == pytest.approx(expected)
        assert fig.layout.legend2.y < 1


class TestTheSizeKey:
    def _key(self, layout=None):
        fig = go.Figure()
        fig.update_layout(width=800, height=600, margin=dict(l=0, r=0, t=0, b=0))
        plots._add_duration_size_key(
            fig, (8, 24), "sqrt", (50.0, 600.0), legend_layout=layout
        )
        return fig

    @staticmethod
    def _diameters(fig):
        return sorted(
            round(float(s.x1) - float(s.x0), 6)
            for s in fig.layout.shapes
            if s.type == "circle"
        )

    def test_auto_is_inside_bottom_right(self):
        fig = self._key()
        circles = [s for s in fig.layout.shapes if s.type == "circle"]
        assert {(s.xanchor, s.yanchor) for s in circles} == {(1, 0)}
        assert all(float(s.x1) <= 0 and float(s.y0) >= 0 for s in circles)

    @pytest.mark.parametrize(
        "spec",
        [
            {"position": "left-outside", "arrangement": "stacked", "size": 18},
            {"position": "top-left-inside"},
            {"position": "bottom-center-outside", "size": 14},
            {"position": "right-inside"},
        ],
    )
    def test_the_circles_keep_their_true_size(self, spec):
        assert self._diameters(self._key({"size_key": spec})) == self._diameters(
            self._key()
        )

    def test_its_labels_take_the_text_size(self):
        fig = self._key({"size_key": {"position": "right-outside", "size": 18}})
        assert {a.font.size for a in fig.layout.annotations} == {18}

    def test_an_outside_spot_keeps_the_plot_region(self):
        fig = self._key({"size_key": {"position": "right-outside"}})
        assert _plot_region(fig) == pytest.approx((800, 600))
        assert fig.layout.margin.r > 0

    def test_centre_spots_centre_the_key(self):
        fig = self._key({"size_key": {"position": "top-center-inside"}})
        circles = [s for s in fig.layout.shapes if s.type == "circle"]
        assert {(s.xanchor, s.yanchor) for s in circles} == {(0.5, 1)}
        left = min(float(s.x0) for s in circles)
        right = max(float(s.x1) for s in circles)
        assert left < 0 < right

    def test_it_stacks_past_a_legend_on_its_spot(self):
        fig = _figure()
        fig.update_layout(margin=dict(l=0, r=0, t=0, b=0))
        layout = {
            "saccades": {"position": "bottom-right-inside"},
            "size_key": {"position": "bottom-right-inside"},
        }
        apply_legend_layout(fig, layout)
        plots._add_duration_size_key(
            fig, (8, 24), "sqrt", (50.0, 600.0), legend_layout=layout
        )
        circles = [s for s in fig.layout.shapes if s.type == "circle"]
        # The legend holds the corner; the key sits above it.
        assert min(float(s.y0) for s in circles) > 20


class TestTheBuilders:
    def test_every_builder_takes_it(self):
        import scanpath_studio as sps

        words, fixations = sps.load_sample_data()
        (p1, t1), (p2, t2) = sps.list_trials(words, fixations).iloc[:2].values.tolist()
        layout = {
            "saccades": {"position": "right-outside"},
            "size_key": {"position": "top-left-inside"},
        }
        static = sps.plot_scanpath(
            words,
            fixations,
            p1,
            t1,
            saccade_color_mode="By type",
            show_saccade_type_legend=True,
            legend_layout=layout,
        )
        assert any(t.legend == "legend3" for t in static.data)
        anim = sps.animate_scanpath(
            words,
            fixations,
            p1,
            t1,
            show_duration_size_legend=True,
            legend_layout=layout,
        )
        assert any(s.type == "circle" and s.yanchor == 1 for s in anim.layout.shapes), (
            "the size key went to the top-left corner"
        )
        compare = sps.compare_scanpaths(
            words,
            fixations,
            (p1, t1),
            (p2, t2),
            legend_layout={"compare": {"position": "bottom-center-outside"}},
        )
        assert any(t.legend == "legend2" for t in compare.data)


def _cli_parse(argv):
    from scanpath_studio.cli import _parse_legend_layout

    return _parse_legend_layout(argv)


class TestTheCli:
    def test_a_spec_per_flag(self):
        assert _cli_parse(
            ["saccades=right-outside,stacked,14", "size-key=bottom-left-outside"]
        ) == {
            "saccades": {
                "position": "right-outside",
                "arrangement": "stacked",
                "size": 14,
            },
            "size_key": {"position": "bottom-left-outside"},
        }

    def test_a_bad_spec_is_refused(self):
        with pytest.raises(SystemExit):
            _cli_parse(["saccades=middle"])


def _link_round_trip_app():
    from urllib.parse import parse_qs

    import streamlit as st

    from scanpath_studio.figures.view_links import _legend_query
    from scanpath_studio.ui.url_state import _apply_url_legends

    for key, value in st.session_state["_given"].items():
        st.session_state[key] = value
    params: dict = {}
    _legend_query(params, st.session_state)
    st.session_state["_params"] = params
    for key in list(st.session_state["_given"]):
        del st.session_state[key]
    _apply_url_legends(
        {
            k: v[0]
            for k, v in parse_qs(
                "&".join(f"{k}={v}" for k, v in params.items())
            ).items()
        }
    )


class TestTheLink:
    def test_only_moved_legends_travel_and_they_round_trip(self):
        given = {
            "global_legend_saccades_position": "right-outside",
            "global_legend_saccades_arrangement": "stacked",
            "global_legend_saccades_size": 14,
            "global_legend_compare_position": "auto",
            "global_legend_compare_arrangement": "auto",
            "global_legend_compare_size": None,
        }
        at = AppTest.from_function(_link_round_trip_app)
        at.session_state["_given"] = given
        at.run(timeout=30)
        assert not at.exception, at.exception
        assert at.session_state["_params"] == {
            "legend_saccades": "right-outside,stacked,14"
        }
        for key in (
            "global_legend_saccades_position",
            "global_legend_saccades_arrangement",
            "global_legend_saccades_size",
        ):
            assert at.session_state[key] == given[key]


class TestStoredValues:
    """Designs and the recovery cache go through `sanitize_session_value`."""

    def test_the_two_lists_of_kinds_agree(self):
        from scanpath_studio.figures.figure_style import LEGEND_KINDS
        from scanpath_studio.shared import session_keys

        assert session_keys.LEGEND_KIND_NAMES == LEGEND_KINDS

    @pytest.mark.parametrize(
        ("key", "value", "expected"),
        [
            ("global_legend_saccades_size", 999, 72),
            ("global_legend_saccades_size", 2, 6),
            ("global_legend_saccades_size", None, None),
            ("global_legend_compare_position", "left-inside", "left-inside"),
            ("global_legend_size_key_arrangement", "stacked", "stacked"),
        ],
    )
    def test_a_stored_value_is_clamped_or_kept(self, key, value, expected):
        from scanpath_studio.ui.url_state import sanitize_session_value

        assert sanitize_session_value(key, value) == expected

    @pytest.mark.parametrize(
        ("key", "value"),
        [
            ("global_legend_compare_position", "bogus"),
            ("global_legend_compare_position", "left"),
            ("global_legend_colors_arrangement", "diagonal"),
            ("global_legend_colors_size", True),
        ],
    )
    def test_a_stored_value_outside_the_vocabulary_is_refused(self, key, value):
        from scanpath_studio.ui.url_state import sanitize_session_value

        with pytest.raises((ValueError, TypeError)):
            sanitize_session_value(key, value)

    def test_the_export_record_lists_every_legend(self):
        from scanpath_studio.figures import export

        record = export._plot_config_dict(
            "p1",
            "t1",
            800,
            600,
            x_field="x",
            y_field="y",
            settings={"legend_layout": {"saccades": {"position": "right-outside"}}},
        )
        legends = record["settings"]["legend_layout"]
        assert set(legends) == set(plots.LEGEND_KINDS)
        assert legends["saccades"]["position"] == "right-outside"
        assert legends["compare"]["position"] == "auto"


def test_a_linked_legend_counts_as_a_departure_from_the_design(monkeypatch):
    """A link that moves a legend opens on Custom, not on the design whose
    other settings it matches: the first run compares every plot setting with
    each design's own."""
    from copy import deepcopy

    from scanpath_studio.figures import presets
    from scanpath_studio.ui import controls
    from scanpath_studio.ui.url_state import legend_state

    store = deepcopy(controls._VIZ_WIDGET_DEFAULTS)
    store.update(presets.palette_state(controls.DEFAULT_PALETTE, include_compare=True))
    monkeypatch.setattr(controls.st, "session_state", store)
    stock = controls._capture_quick_view_state()
    assert controls._initial_plot_design(stock) == "scanpath"
    store.update(legend_state("saccades", parse_legend_spec("right-outside")))
    linked = controls._capture_quick_view_state()
    assert controls._initial_plot_design(linked) == controls._CUSTOM_VIEW


class TestTheColourLegendSwitch:
    def test_off_hides_only_the_colour_entries(self):
        fig = _figure()
        apply_legend_layout(fig, None, show_colors=False)
        shown = {t.name: t.showlegend for t in fig.data}
        assert shown["line: 1"] is False
        assert shown["forward"] is not False


def _drawn_app():
    import streamlit as st

    from scanpath_studio.figures.figure_mode import Mode
    from scanpath_studio.ui.controls import _legends_drawn

    for key, value in st.session_state["_given"].items():
        st.session_state[key] = value
    st.session_state["_drawn"] = _legends_drawn(
        show_fix=True,
        show_saccades=True,
        mode=Mode.from_flags(
            animate=st.session_state.get("_animating", False),
            compare=st.session_state.get("_comparing", False),
        ),
        numeric_fields=["duration_ms"],
    )


def _drawn(given, **flags):
    at = AppTest.from_function(_drawn_app)
    at.session_state["_given"] = given
    for key, value in flags.items():
        at.session_state[key] = value
    at.run(timeout=30)
    assert not at.exception, at.exception
    return at.session_state["_drawn"]


class TestOnlyTheLegendsDrawnGetARow:
    def test_a_plain_figure_has_only_the_size_key(self):
        assert _drawn({"global_color_by": "duration_ms"}) == ["size_key"]

    def test_a_highlight_adds_the_fixation_colours(self):
        drawn = _drawn({"global_fixclass_short_mode": "Highlight"})
        assert "colors" in drawn

    def test_a_categorical_colour_adds_them_too(self):
        assert "colors" in _drawn({"global_color_by": "line"})

    def test_saccade_types_only_on_the_static_figure(self):
        by_type = {"global_saccade_color_mode": "By type"}
        assert "saccades" in _drawn(by_type)
        assert "saccades" not in _drawn(by_type, _animating=True)
        assert "saccades" not in _drawn(by_type, _comparing=True)
        by_direction = {"global_saccade_color_mode": "Forward / regression"}
        assert "saccades" in _drawn(by_direction)

    def test_compare_only_while_comparing(self):
        assert "compare" not in _drawn({})
        assert "compare" in _drawn({}, _comparing=True)

    def test_a_relative_scale_has_no_size_key(self):
        assert "size_key" not in _drawn({"global_marker_size_scale": "relative"})


class TestTheContentTop:
    """A legend above the plot stands on the top of the highest marker, not its
    centre — on the centre, its background would wash out the top of that
    fixation."""

    @staticmethod
    def _inset(size):
        fig = go.Figure(
            go.Scatter(x=[100], y=[100], mode="markers", marker={"size": size})
        )
        fig.update_layout(
            width=800,
            height=600,
            margin=dict(l=0, r=0, t=0, b=0),
            yaxis={"range": [600, 0]},
        )
        return plots._content_top_inset(fig)

    def test_a_markers_radius_counts(self):
        assert self._inset(0) == pytest.approx(100)
        assert self._inset(40) == pytest.approx(80)

    def test_a_marker_at_the_edge_leaves_no_inset(self):
        assert self._inset(400) == 0


class TestTheSizeKeyAboveThePlot:
    """A size key above the plot sits right on the screen's top line, wherever
    the text and the other legends are."""

    @staticmethod
    def _key(y, size=10, layout=None):
        fig = go.Figure(
            go.Scatter(x=[780], y=[y], mode="markers", marker={"size": size})
        )
        fig.update_layout(
            width=800,
            height=600,
            margin=dict(l=0, r=0, t=0, b=0),
            xaxis={"range": [0, 800]},
            yaxis={"range": [600, 0]},
        )
        layout = layout or {"size_key": {"position": "top-right-outside"}}
        apply_legend_layout(fig, layout)
        plots._add_duration_size_key(
            fig, (8, 24), "sqrt", (50.0, 600.0), legend_layout=layout
        )
        return fig

    @staticmethod
    def _lowest_text(fig):
        return min(
            float(a.yshift) - float(a.font.size) / 2
            for a in fig.layout.annotations
            if a.name == plots._SIZE_KEY_NAME
        )

    @pytest.mark.parametrize("y", [5, 100, 400])
    def test_its_labels_stand_right_on_the_line(self, y):
        assert self._lowest_text(self._key(y)) == pytest.approx(
            plots._SIZE_KEY_LINE_GAP_PX
        )

    def test_a_legend_beside_it_does_not_move_it(self):
        fig = self._key(
            300,
            layout={
                "compare": {"position": "top-left-outside"},
                "size_key": {"position": "top-right-outside"},
            },
        )
        assert self._lowest_text(fig) == pytest.approx(plots._SIZE_KEY_LINE_GAP_PX)

    def test_the_figure_grows_to_hold_it(self):
        fig = self._key(300)
        assert fig.layout.margin.t > 0
        assert _plot_region(fig) == pytest.approx((800, 600))

    @staticmethod
    def _circles_box(fig) -> tuple:
        """The key's circles, in px from the plot's bottom-left corner."""
        width, height = _plot_region(fig)
        circles = [s for s in fig.layout.shapes if s.type == "circle"]
        xs = [
            float(s.xanchor) * width + float(v) for s in circles for v in (s.x0, s.x1)
        ]
        ys = [
            float(s.yanchor) * height + float(v) for s in circles for v in (s.y0, s.y1)
        ]
        return min(xs), min(ys), max(xs), max(ys)

    @staticmethod
    def _legend_box(fig, kind: str) -> tuple:
        """Where `_LegendSlots` put the legend of ``kind``, from its layout."""
        width, height = _plot_region(fig)
        legend = fig.layout[plots._LEGEND_IDS[kind]]
        box = fig._sps_legend_slots.boxes[0]
        w, h = box[2] - box[0], box[3] - box[1]
        x0 = legend.x * width - _ANCHOR[legend.xanchor] * w
        y0 = legend.y * height - _ANCHOR[legend.yanchor] * h
        return x0, y0, x0 + w, y0 + h

    @pytest.mark.parametrize("key_spot", ["top-center-outside", "top-left-outside"])
    def test_a_wide_legend_it_would_cover_lifts_it_clear(self, key_spot):
        """A row legend as wide as most of the plot on the top edge, and the key
        beside it: the key rises above the legend rather than over it."""
        fig = self._key(40, layout={"size_key": {"position": key_spot}})
        layout = {
            "saccades": {
                "position": "top-left-outside",
                "arrangement": "side-by-side",
                "size": 30,
            },
            "size_key": {"position": key_spot},
        }
        fig = go.Figure(fig.data)
        for name in ("forward", "regression", "return sweep", "refixation"):
            fig.add_trace(
                go.Scatter(x=[None], y=[None], name=name, legendgroup="saccade_type")
            )
        fig.update_layout(
            width=800,
            height=600,
            margin=dict(l=0, r=0, t=0, b=0),
            xaxis={"range": [0, 800]},
            yaxis={"range": [600, 0]},
        )
        apply_legend_layout(fig, layout)
        plots._add_duration_size_key(
            fig, (8, 24), "sqrt", (50.0, 600.0), legend_layout=layout
        )
        legend = self._legend_box(fig, "saccades")
        assert legend[2] - legend[0] > 400
        assert not _overlap(self._circles_box(fig), legend)
        assert _plot_region(fig) == pytest.approx((800, 600))


class TestTheHighlightNote:
    """The note naming the highlighted words is a Legends row of its own:
    Show hides it, Position moves it, Text size sizes it; Auto leaves it in
    the plot's bottom-left corner."""

    @staticmethod
    def _fig():
        fig = _figure()
        fig.update_layout(margin=dict(l=0, r=0, t=0, b=0))
        plots._add_highlight_key(
            fig, SimpleNamespace(highlight_column="is_in_aspan"), "#d55e00"
        )
        return fig

    @staticmethod
    def _notes(fig):
        return [
            a for a in fig.layout.annotations if a.name == plots._HIGHLIGHT_KEY_NAME
        ]

    def test_auto_leaves_it_where_it_was(self):
        fig = self._fig()
        before = self._notes(fig)[0].to_plotly_json()
        apply_legend_layout(fig, None)
        assert self._notes(fig)[0].to_plotly_json() == before

    def test_show_off_removes_it(self):
        fig = self._fig()
        apply_legend_layout(fig, None, show_highlight=False)
        assert self._notes(fig) == []

    def test_a_spot_moves_it_and_a_size_sizes_it(self):
        fig = self._fig()
        apply_legend_layout(
            fig, {"highlight": {"position": "top-center-outside", "size": 16}}
        )
        (note,) = self._notes(fig)
        assert (note.x, note.xanchor, note.yanchor) == (0.5, "center", "bottom")
        assert note.font.size == 16
        assert _plot_region(fig) == pytest.approx((800, 600))

    def test_a_legend_moved_to_its_corner_on_auto_stacks_above_it(self):
        fig = self._fig()
        apply_legend_layout(
            fig, {"saccades": {"position": "bottom-left-inside", "size": 20}}
        )
        (note,) = self._notes(fig)
        legend = fig.layout[plots._LEGEND_IDS["saccades"]]
        assert (note.x, note.y, note.xshift, note.yshift) == (0, 0, 6, 6)
        # Above the note's line of 12 px text, with the gap between.
        assert legend.yanchor == "bottom"
        assert legend.y * 600 >= 6 + 12 + plots._LEGEND_GAP_PX

    def test_every_builder_honours_the_switch(self):
        import scanpath_studio as sps

        words, fixations = sps.load_sample_data()
        p, t = sps.list_trials(words, fixations).iloc[0].tolist()
        # The highlighted span is on the paragraph screen.
        kwargs = dict(highlight_column="is_in_aspan", screen="Paragraph")
        drawn = sps.plot_scanpath(words, fixations, p, t, **kwargs)
        hidden = sps.plot_scanpath(
            words, fixations, p, t, show_highlight_legend=False, **kwargs
        )
        assert self._notes(drawn) and not self._notes(hidden)


def test_a_compare_legend_that_wraps_grows_its_band_instead_of_covering_the_text():
    """Two labels too long for one row wrap to two; the band above the plot
    grows to hold them, the plot region keeping its size, so Plotly has no
    reason to push the legend down onto the text."""
    import scanpath_studio as sps

    words, fixations = sps.load_sample_data()
    a = ("l37_273", "l37_273_2_2_1_Adv")
    b = ("l7_183", "l7_183_2_2_1_Adv")
    short = sps.compare_scanpaths(words, fixations, a, b, labels=("A", "B"))
    long = sps.compare_scanpaths(
        words,
        fixations,
        a,
        b,
        labels=(
            "A very long custom label naming the first reading in detail",
            "And another very long custom label for reading B",
        ),
    )
    assert _plot_region(long) == _plot_region(short)
    assert long.layout.margin.t > short.layout.margin.t
    # The legend stands on the text's top: the margin plus the gap down to the
    # text has room for every row.
    room = long.layout.margin.t + plots._content_top_inset(long)
    assert room >= plots._default_legend_height(long)


# --- no two placed boxes overlap ----------------------------------------------

_SPOTS = [p for p in LEGEND_POSITIONS if p != "auto"]


# Where along a box Plotly's ``xanchor`` / ``yanchor`` sits, written out here
# so a wrong share in the code under test can't skew the check with it.
_ANCHOR = {"left": 0, "center": 0.5, "right": 1, "bottom": 0, "middle": 0.5, "top": 1}


def _overlap(a: tuple, b: tuple) -> bool:
    """Whether two ``(x0, y0, x1, y1)`` boxes share more than an edge."""
    return min(a[2], b[2]) - max(a[0], b[0]) > 0.5 and (
        min(a[3], b[3]) - max(a[1], b[1]) > 0.5
    )


def _within(box: tuple, frame: tuple) -> bool:
    return (
        box[0] >= frame[0] - 0.5
        and box[1] >= frame[1] - 0.5
        and box[2] <= frame[2] + 0.5
        and box[3] <= frame[3] + 0.5
    )


def _placed_boxes(placements, plot_w: float, plot_h: float):
    """Each placement's content box, in px from the plot's bottom-left corner,
    as `_LegendSlots.place` puts it; a box's ``pad`` is empty space inside it."""
    fig = go.Figure(
        layout={
            "width": plot_w + 100,
            "height": plot_h + 110,
            "margin": {"l": 50, "r": 50, "t": 60, "b": 50},
        }
    )
    slots = plots._LegendSlots(fig, top_start=0.0, inset=0.0)
    boxes = []
    for position, w, h, pad in placements:
        at = slots.place(fig, position, w, h, gap=plots._LEGEND_GAP_PX, pad=pad)
        width, height, _margin = plots._plot_px(fig)
        x0 = at["x"] * width + at["dx"] - _ANCHOR[at["xanchor"]] * w
        y0 = at["y"] * height + at["dy"] - _ANCHOR[at["yanchor"]] * h
        boxes.append((position, (x0 + pad, y0 + pad, x0 + w - pad, y0 + h - pad)))
    return boxes, (0.0, 0.0, width, height)


@pytest.mark.parametrize(
    "placements",
    [
        # Spots that meet: two inside a corner, two on the top edge outside,
        # a side box below a corner's stack.
        [("left-inside", 20.0, 96.0, 0.0), ("bottom-left-inside", 20.0, 95.0, 0.0)],
        [
            ("top-left-outside", 191.0, 16.0, 0.0),
            ("top-center-outside", 20.0, 16.0, 0.0),
        ],
        [
            ("top-right-inside", 20.0, 16.0, 0.0),
            ("top-right-inside", 20.0, 96.0, 0.0),
            ("right-inside", 20.0, 46.0, 0.0),
        ],
    ],
)
def test_boxes_at_spots_that_meet_make_room_for_each_other(placements):
    boxes, _plot = _placed_boxes(placements, 400, 300)
    for i, (position, box) in enumerate(boxes):
        for other_position, other in boxes[i + 1 :]:
            assert not _overlap(box, other), (position, box, other_position, other)


@pytest.mark.parametrize(
    "placements",
    [
        [("left-inside", 300.0, 40.0, 0.0), ("right-inside", 300.0, 40.0, 0.0)],
        [
            ("top-center-inside", 100.0, 250.0, 0.0),
            ("bottom-center-inside", 100.0, 250.0, 0.0),
        ],
    ],
)
def test_an_inside_box_with_no_room_keeps_its_spot_in_the_plot(placements):
    """Clearing the box before it would carry it past the plot's far edge,
    out of the figure; it stays at its own spot instead."""
    boxes, plot_box = _placed_boxes(placements, 400, 300)
    assert all(_within(box, plot_box) for _position, box in boxes)


def test_a_box_pushed_out_by_its_own_move_keeps_its_spots_carry():
    """The last box at a spot whose stack another spot already carried up would
    leave the figure only by clearing a box elsewhere. It undoes just that move,
    keeping the carry, so it never lands on the earlier boxes at its own spot."""
    placements = [
        ("bottom-center-inside", 100.0, 30.0, 0.0),
        ("bottom-left-inside", 200.0, 20.0, 0.0),
        ("bottom-left-inside", 20.0, 20.0, 0.0),
        ("top-center-inside", 100.0, 200.0, 0.0),
        ("bottom-left-inside", 300.0, 70.0, 0.0),
    ]
    boxes, _plot_box = _placed_boxes(placements, 400, 300)
    last = boxes[-1][1]
    own_spot = [box for position, box in boxes[:-1] if position == "bottom-left-inside"]
    assert not any(_overlap(last, box) for box in own_spot), (last, own_spot)


@settings(max_examples=300)
@example(
    # The first box at one inside spot clears the box at another, carrying the
    # spot's stack; the next box at that spot would then run off the figure.
    placements=[
        ("left-inside", 20.0, 106.0, 0.0),
        ("bottom-left-inside", 20.0, 90.0, 0.0),
        ("bottom-left-inside", 20.0, 52.0, 0.0),
    ],
    plot=(400, 300),
)
@example(
    # The same at a side spot: the carry alone takes the third box past the
    # figure's left edge, so it goes back to its place in the stack.
    placements=[
        ("top-right-inside", 254.0, 108.0, 0.0),
        ("right-inside", 55.0, 70.0, 0.0),
        ("right-inside", 55.0, 16.0, 0.0),
        ("right-inside", 55.0, 16.0, 0.0),
    ],
    plot=(400, 300),
)
@given(
    placements=st.lists(
        st.tuples(
            st.sampled_from(_SPOTS),
            st.floats(20, 300),
            st.floats(16, 120),
            st.sampled_from([0.0, 8.0]),
        ),
        min_size=2,
        max_size=4,
    ),
    plot=st.sampled_from([(800, 600), (400, 300), (1600, 900)]),
)
def test_no_two_legends_or_keys_overlap_wherever_they_are_placed(placements, plot):
    """The legends, the size key and the highlight key each go to a spot of
    their own, and each spot stacks its own boxes; two spots on one edge, or
    round one corner, still meet when a box is wide or tall for the plot.

    No box placed outside the plot covers it or any box placed before it. An
    inside box clears the boxes before it only while that keeps it in the
    figure, so one whose spot's stack fits the plot is never clipped."""
    boxes, plot_box = _placed_boxes(placements, *plot)
    # The figure's starting margins; outside boxes only ever grow them.
    figure = (-50.0, -50.0, plot[0] + 50.0, plot[1] + 60.0)
    stacks: dict = {}
    for i, (position, box) in enumerate(boxes):
        earlier = [other for _p, other in boxes[:i]]
        if position.endswith("-outside"):
            assert not _overlap(box, plot_box), (position, box)
            assert not any(_overlap(box, other) for other in earlier), (position, box)
            continue
        _position, w, h, _pad = placements[i]
        vertical = position.split("-")[0] in ("top", "bottom")
        stacks[position] = stacks.get(position, 0.0) + (h if vertical else w)
        stacks[position] += plots._LEGEND_GAP_PX
        fits = stacks[position] <= (plot[1] if vertical else plot[0])
        if fits and w <= plot[0] and h <= plot[1]:
            assert _within(box, figure), (position, box)


@settings(max_examples=200)
@given(
    placements=st.lists(
        st.tuples(st.sampled_from(_SPOTS), st.floats(20, 300), st.floats(16, 120)),
        min_size=1,
        max_size=3,
    ),
    key=st.tuples(
        st.sampled_from(
            ["top-left-outside", "top-center-outside", "top-right-outside"]
        ),
        st.floats(60, 300),
        st.floats(16, 40),
    ),
    at=st.integers(0, 3),
    plot=st.sampled_from([(800, 600), (400, 300)]),
)
def test_a_box_its_owner_pins_neither_covers_nor_is_covered(placements, key, at, plot):
    """The size key above the plot is pinned to the screen's top line rather
    than stacked at its spot. Placed before or after the legends, it still
    ends up clear of every box outside the plot, and they of it."""
    width, height = plot
    fig = go.Figure(
        layout={
            "width": width + 100,
            "height": height + 110,
            "margin": {"l": 50, "r": 50, "t": 60, "b": 50},
        }
    )
    slots = plots._LegendSlots(fig, top_start=0.0, inset=0.0)
    gap = plots._LEGEND_GAP_PX
    boxes = []
    entries = [("place", *p) for p in placements]
    entries.insert(min(at, len(entries)), ("claim", *key))
    for how, position, w, h in entries:
        if how == "claim":
            along = position.split("-")[1]
            out = {"x": _ANCHOR[along], "xanchor": along, "dx": 0.0}
            out |= {"y": 1.0, "yanchor": "bottom", "dy": -5.0}
            got = slots.claim(fig, position, out, (w, h), gap=gap)
        else:
            got = slots.place(fig, position, w, h, gap=gap)
        plot_w, plot_h, _margin = plots._plot_px(fig)
        x0 = got["x"] * plot_w + got["dx"] - _ANCHOR[got["xanchor"]] * w
        y0 = got["y"] * plot_h + got["dy"] - _ANCHOR[got["yanchor"]] * h
        boxes.append((how, position, (x0, y0, x0 + w, y0 + h)))
    (key_box,) = [box for how, _p, box in boxes if how == "claim"]
    for how, position, box in boxes:
        if how == "place" and position.endswith("-outside"):
            assert not _overlap(box, key_box), (position, box, key_box)


# --- a row legend wider than its room wraps ------------------------------------


@given(
    names=st.lists(st.text(min_size=1, max_size=20), min_size=1, max_size=8),
    font_px=st.floats(8, 72),
    max_width=st.floats(50, 2000),
)
def test_a_row_legend_is_reserved_as_the_grid_plotly_wraps_it_into(
    names, font_px, max_width
):
    """Within ``max_width`` the row keeps its own width and one row's height;
    wider, it becomes a grid of equal cells, as many to a row as fit (at least
    one), with a row's height for each row of the grid."""
    row_w, row_h = plots._legend_extent(names, font_px, horizontal=True)
    w, h = plots._legend_extent(names, font_px, horizontal=True, max_width=max_width)
    if row_w <= max_width:
        assert (w, h) == (row_w, row_h)
        return
    cell = max(40.0 + 0.6 * font_px * len(n) for n in names)
    per_row = round((w - 10.0) / cell)
    assert 1 <= per_row <= len(names)
    assert w <= max_width or per_row == 1
    # As many cells to a row as fit.
    assert per_row == len(names) or (per_row + 1) * cell + 10.0 > max_width
    rows = round((h - 10.0) / (row_h - 10.0))
    assert per_row * rows >= len(names) > per_row * (rows - 1)


def test_a_wrapped_row_legend_above_the_plot_grows_the_figure_by_its_rows():
    """A side-by-side legend too wide for the plot wraps; the top margin holds
    every row, so the rows past the first don't reach over the plot."""

    def top(size: int) -> float:
        fig = _figure()
        apply_legend_layout(
            fig,
            {
                "saccades": {
                    "position": "top-left-outside",
                    "arrangement": "side-by-side",
                    "size": size,
                }
            },
        )
        assert _plot_region(fig) == pytest.approx((800, 540))
        return fig.layout.margin.t

    # "forward" and "regression" fit one 800 px row at 60 px, not at 80.
    one_row, two_rows = top(60), top(80)
    assert two_rows - one_row > 80 * 1.3


def test_a_side_legend_keeps_room_for_its_row_as_the_figure_grows():
    """Beside the plot a row legend wraps at half the figure's final width,
    which later boxes can widen until the row fits unwrapped: its margin holds
    the whole row."""
    fig = _figure()
    layout = {
        "saccades": {"position": "left-outside", "arrangement": "side-by-side"},
        "colors": {"position": "right-outside", "size": 60},
    }
    apply_legend_layout(fig, layout)
    row_w, _h = plots._legend_extent(["forward", "regression"], 12.0, horizontal=True)
    assert fig.layout.margin.l >= row_w


def test_limits_above_everything_drawn_keep_the_legend_on_the_figure():
    """Typed limits can leave every fixation below the plot: the legend then
    stays on the plot's edge instead of following them off the figure."""
    fixations = pd.DataFrame(
        {
            "participant_id": "p",
            "trial_id": "t",
            "order_in_trial": [1, 2],
            "duration_ms": 200,
            "x": [10.0, 20.0],
            "y": [20.0, 150.0],
        }
    )
    fig = plots.make_readings_overlay_figure(
        pd.DataFrame(),
        [("p", fixations)],
        canvas_width=400,
        canvas_height=200,
        base_font_size=14,
        x_field="order_in_trial",
        y_field="y",
        chart_y_range=(-3, 3),
    )
    assert plots._content_top_inset(fig) == 0
    assert fig.layout.legend.y >= 1


def _overlay_on_a_strip_of_text(
    readings: int, **extra: object
) -> tuple[go.Figure, go.Figure]:
    """``readings`` readings overlaid on two lines of text, cropped to them, and
    the first of them alone, whose legend is empty."""
    words = pd.DataFrame(
        {
            "participant_id": "p",
            "trial_id": "t",
            "word_id": [1, 2, 3, 4],
            "text": ["one", "two", "three", "four"],
            "x": [400, 1300, 400, 1300],
            "y": [180, 180, 280, 280],
            "width": 600,
            "height": 80,
            "is_in_aspan": [False, True, False, False],
        }
    )
    fixations = pd.DataFrame(
        {
            "participant_id": "p",
            "trial_id": "t",
            "order_in_trial": [1, 2, 3],
            "duration_ms": 200,
            "x": [500.0, 1500.0, 700.0],
            "y": [150.0, 200.0, 300.0],
        }
    )
    options = {
        "canvas_width": 2560,
        "canvas_height": 1440,
        "base_font_size": 16,
        "x_range": (334, 2188),
        "y_range": (130, 395),
        **extra,
    }
    named = [(f"participant {n:02d} · trial", fixations) for n in range(readings)]
    return (
        plots.make_readings_overlay_figure(words, named, **options),
        plots.make_scanpath_figure(words, fixations, **options),
    )


def _trial_on_a_strip_of_text(**extra: object) -> go.Figure:
    """One trial with a saccade of every type, on two lines of text cropped to
    them, with no room above the text."""
    words = pd.DataFrame(
        {
            "participant_id": "p",
            "trial_id": "t",
            "word_id": range(1, 9),
            "text": "word",
            "x": [400, 700, 1000, 1300] * 2,
            "y": [180] * 4 + [280] * 4,
            "width": 280,
            "height": 80,
        }
    )
    fixations = pd.DataFrame(
        {
            "participant_id": "p",
            "trial_id": "t",
            "order_in_trial": range(1, 10),
            "duration_ms": 200,
            "x": [500.0, 820, 1120, 900, 920, 1450, 500, 800, 1150],
            "y": [220.0] * 6 + [320.0] * 3,
            "word_id": [1, 2, 3, 2, 2, 4, 5, 6, 7],
            "pos": ["NOUN", "VERB", "ADJ"] * 3,
        }
    )
    options = {
        "canvas_width": 2560,
        "canvas_height": 1440,
        "base_font_size": 16,
        "x_range": (334, 1688),
        "y_range": (130, 395),
        **extra,
    }
    return plots.make_scanpath_figure(words, fixations, **options)


@pytest.mark.parametrize("font", [10, 16, 28])
@pytest.mark.parametrize("color_by", [None, "pos"])
@pytest.mark.parametrize("mode", ["By type", "Forward / regression"])
def test_the_saccade_types_keep_the_plot_size_on_a_strip_of_text(mode, color_by, font):
    """The types run as a row with room of its own above the plot. Plotly stacks
    them in the default legend, and takes the column's height from the plot."""
    look = {"base_font_size": font, "color_by": color_by}
    fig = _trial_on_a_strip_of_text(saccade_color_mode=mode, **look)
    plot_w, plot_h, margin = plots._plot_px(fig)
    bare = _trial_on_a_strip_of_text(**look)
    assert (plot_w, plot_h) == pytest.approx(plots._plot_px(bare)[:2])
    types = [t for t in fig.data if t.legendgroup == "saccade_type"]
    assert {t.legend for t in types} == {"legend3"}
    row = fig.layout.legend3
    assert (row.orientation, row.traceorder) == ("h", "normal")
    # The title is as large as the entries, so it makes the row no taller.
    assert {t.legendgrouptitle.font.size for t in types} == {font}
    names = [types[0].legendgrouptitle.text, *(t.name for t in types)]
    widths = [40 + 0.6 * font * len(name) for name in names]
    rows = 1
    if sum(widths) > plot_w:
        rows = math.ceil(len(names) / (plot_w // max(widths)))
    # Plotly draws a row as a line of text with 3 px around it.
    assert margin["t"] >= (row.y - 1.0) * plot_h + rows * (font * 1.3 + 3)


def test_a_stacked_saccade_legend_stays_stacked():
    fig = _trial_on_a_strip_of_text(
        saccade_color_mode="By type",
        legend_layout={"saccades": {"arrangement": "stacked"}},
    )
    assert fig.layout.legend3.orientation == "v"


def test_sizing_the_saccade_legend_keeps_its_row():
    fig = _trial_on_a_strip_of_text(
        saccade_color_mode="By type", legend_layout={"saccades": {"size": 12}}
    )
    assert fig.layout.legend3.orientation == "h"
    assert fig.layout.legend3.font.size == 12


def test_a_group_title_over_the_default_legend_has_room():
    """Samples colored by their order are listed under a title of their own."""
    fig = _figure()
    plain = plots._default_legend_height(fig)
    fig.data[2].legendgrouptitle.text = "Sample order"
    assert plots._default_legend_height(fig) >= plain + 1.1 * 12 * 1.3 + 3


@pytest.mark.parametrize("readings", [2, 5, 7, 13])
def test_the_readings_overlay_keeps_its_plot_size_on_a_strip_of_text(readings):
    """The legend stands in room of its own above a crop with none to spare.
    Without it Plotly shrinks the plot, and the text, sized in pixels, outgrows
    its boxes."""
    overlay, alone = _overlay_on_a_strip_of_text(readings)
    plot_w, plot_h, margin = plots._plot_px(overlay)
    assert (plot_w, plot_h) == pytest.approx(plots._plot_px(alone)[:2])
    names = [f"participant {n:02d} · trial" for n in range(readings)]
    cell = 40 + 0.6 * 16 * len(names[0])
    rows = math.ceil(readings / (plot_w // cell))
    # Plotly draws a row as a line of text with 3 px around it, and keeps rows
    # whose entries are groups of their own 10 px apart.
    legend_bottom = (overlay.layout.legend.y - 1.0) * plot_h
    assert margin["t"] >= legend_bottom + rows * (16 * 1.3 + 3) + (rows - 1) * 10


def test_the_readings_overlay_places_the_highlight_note_once():
    """The base trial's figure leaves the note where it is drawn, so moving it
    beside the plot takes its room from the margin a single time."""
    marked = {
        "highlight_column": "is_in_aspan",
        "legend_layout": {"highlight": {"position": "right-outside"}},
    }
    overlay, alone = _overlay_on_a_strip_of_text(2, **marked)
    assert plots._plot_px(overlay)[2]["r"] == plots._plot_px(alone)[2]["r"]
