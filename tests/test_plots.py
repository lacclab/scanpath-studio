"""Tests for plots.py module."""

from itertools import pairwise

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import pytest

from scanpath_studio.figures.figure_style import (
    DRAWABLE_PX_LIMIT,
    SACCADE_CLASS_COLORS,
    SACCADE_CLASS_LABELS,
)
from scanpath_studio.figures.plots import (
    _ANIM_MAX_FRAMES,
    _arch_points,
    _image_to_data_uri,
    _latin_advance,
    _line_pitch,
    _padded_monospace_font,
    _saccade_arrow_markers,
    _width_fit_font,
    _word_label_font_px,
    _word_label_x,
    _word_label_y,
    animation_player_post_script,
    animation_timeline_summary,
    build_critical_span_overlay,
    build_word_boxes,
    heatmap_style_opacity,
    make_comparison_figure,
    make_scanpath_animation,
    make_scanpath_figure,
    png_pixel_size,
    split_scanpath_layers,
    word_font_weights,
)

# A valid 1x1 RGBA PNG — header lets png_pixel_size + base64 encoding work.
_PNG_1x1 = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
    "890000000d49444154789c6360000002000100052301e20000000049454e44ae"
    "426082"
)


def _scanpath_kwargs(**overrides):
    """Baseline make_scanpath_figure kwargs for the decoration/colour tests."""
    base = dict(
        canvas_width=800,
        canvas_height=600,
        base_font_size=12,
        font_family="Arial",
        x_field="x",
        y_field="y",
        show_word_boxes=True,
        show_text=True,
        show_fixations=True,
        show_fixation_index=False,
        show_saccades=True,
        show_heatmap=False,
        color_by="duration_ms",
        heatmap_metric=None,
        marker_size_range=(8, 24),
        fixation_index_font_size=10,
        fixation_index_font_color="#000000",
        show_fixation_colorbar=False,
        show_heatmap_colorbar=False,
        fixation_color_range=None,
        heatmap_color_range=None,
    )
    base.update(overrides)
    return base


def _plot_region(fig):
    """The plotting area (figure minus margins) — what scaleanchor sizes."""
    m = fig.layout.margin
    return (
        fig.layout.width - (m.l or 0) - (m.r or 0),
        fig.layout.height - (m.t or 0) - (m.b or 0),
    )


class TestDecorationDoesNotShrinkPlot:
    """A colorbar/legend must sit in reserved margin, not steal space from the
    equal-aspect plot region."""

    def test_colorbar_keeps_plot_region(
        self, normalized_words_df, normalized_fixations_df
    ):
        off = make_scanpath_figure(
            normalized_words_df, normalized_fixations_df, **_scanpath_kwargs()
        )
        on = make_scanpath_figure(
            normalized_words_df,
            normalized_fixations_df,
            **_scanpath_kwargs(show_fixation_colorbar=True, show_heatmap_colorbar=True),
        )
        assert _plot_region(on) == _plot_region(off)
        # The figure itself grew to hold the colorbar (it didn't shrink the plot).
        assert on.layout.width > off.layout.width

    def test_discrete_legend_keeps_plot_region(
        self, normalized_words_df, normalized_fixations_df
    ):
        off = make_scanpath_figure(
            normalized_words_df, normalized_fixations_df, **_scanpath_kwargs()
        )
        on = make_scanpath_figure(
            normalized_words_df,
            normalized_fixations_df,
            **_scanpath_kwargs(color_by_line=True),
        )
        # Same plot region; the by-line legend stands on the text's top, and
        # only what of it pokes out of the plot is reserved above it.
        assert _plot_region(on) == _plot_region(off)
        assert on.layout.height >= off.layout.height


class TestDriftConnectors:
    """The drift-connector overlay adds exactly one extra Scatter trace."""

    def test_connectors_add_one_trace(
        self, normalized_words_df, normalized_fixations_df
    ):
        off = make_scanpath_figure(
            normalized_words_df, normalized_fixations_df, **_scanpath_kwargs()
        )
        connector_y = [float(y) + 25 for y in normalized_fixations_df["y"]]
        on = make_scanpath_figure(
            normalized_words_df,
            normalized_fixations_df,
            **_scanpath_kwargs(show_connectors=True, connector_y=connector_y),
        )
        assert len(on.data) == len(off.data) + 1

    def test_connectors_noop_without_connector_y(
        self, normalized_words_df, normalized_fixations_df
    ):
        off = make_scanpath_figure(
            normalized_words_df, normalized_fixations_df, **_scanpath_kwargs()
        )
        # show_connectors on but no connector_y → nothing drawn.
        on = make_scanpath_figure(
            normalized_words_df,
            normalized_fixations_df,
            **_scanpath_kwargs(show_connectors=True),
        )
        assert len(on.data) == len(off.data)


class TestSaccadeColor:
    def test_saccade_color_threads_to_line_and_arrows(
        self, normalized_words_df, normalized_fixations_df
    ):
        fig = make_scanpath_figure(
            normalized_words_df,
            normalized_fixations_df,
            **_scanpath_kwargs(show_saccade_arrows=True, saccade_color="#123456"),
        )
        line = [t for t in fig.data if t.name == "saccades"]
        assert line and line[0].line.color == "#123456"
        arrows = [t for t in fig.data if t.name == "saccade direction"]
        assert arrows and arrows[0].marker.color == "#123456"

    def test_saccade_width_threads_to_line(
        self, normalized_words_df, normalized_fixations_df
    ):
        fig = make_scanpath_figure(
            normalized_words_df,
            normalized_fixations_df,
            **_scanpath_kwargs(saccade_width=5.5),
        )
        line = [t for t in fig.data if t.name == "saccades"]
        assert line and float(line[0].line.width) == 5.5


class TestSaccadeColorByType:
    """Colour each saccade by its reading class."""

    def test_uniform_mode_is_a_single_trace(
        self, normalized_words_df, normalized_fixations_df
    ):
        fig = make_scanpath_figure(
            normalized_words_df,
            normalized_fixations_df,
            **_scanpath_kwargs(),  # saccade_color_mode defaults to "One color"
        )
        assert [t for t in fig.data if t.name == "saccades"]
        assert not [t for t in fig.data if t.legendgroup == "saccade_type"]

    def test_by_type_splits_into_legended_class_traces(self):
        # A 2-line trial that exercises forward + return-sweep + regression, so
        # the by-type render must produce more than one class sub-trace.
        words = pd.DataFrame(
            {
                "participant_id": ["p1"] * 6,
                "trial_id": ["t1"] * 6,
                "word_id": [1, 2, 3, 4, 5, 6],
                "text": ["the", "cat", "sat", "on", "the", "mat"],
                "x": [100, 200, 300, 100, 200, 300],
                "y": [50, 50, 50, 150, 150, 150],
                "width": [80, 80, 80, 80, 80, 80],
                "height": [40, 40, 40, 40, 40, 40],
            }
        )
        fix = pd.DataFrame(
            {
                "participant_id": ["p1"] * 5,
                "trial_id": ["t1"] * 5,
                "x": [140, 240, 340, 140, 240],
                "y": [70, 70, 70, 170, 170],
                "word_id": [1, 2, 3, 4, 5],  # forward, forward, return sweep, forward
                "duration_ms": [200, 200, 200, 200, 200],
                "timestamp_ms": [0, 200, 400, 600, 800],
                "order_in_trial": [1, 2, 3, 4, 5],
            }
        )
        fig = make_scanpath_figure(
            words, fix, **_scanpath_kwargs(saccade_color_mode="By type")
        )
        # No single "saccades" trace; instead one legended sub-trace per class.
        assert not [t for t in fig.data if t.name == "saccades"]
        by_type = [t for t in fig.data if t.legendgroup == "saccade_type"]
        assert len(by_type) >= 2
        assert all(t.showlegend for t in by_type)
        assert SACCADE_CLASS_LABELS["return_sweep"] in {t.name for t in by_type}
        # Legend order follows SACCADE_CLASS_ORDER (forward before return sweep).
        names = [t.name for t in by_type]
        assert names == sorted(
            names, key=lambda n: list(SACCADE_CLASS_LABELS.values()).index(n)
        )

    def test_by_type_honors_custom_palette(
        self, normalized_words_df, normalized_fixations_df
    ):
        fig = make_scanpath_figure(
            normalized_words_df,
            normalized_fixations_df,
            **_scanpath_kwargs(
                saccade_color_mode="By type",
                saccade_type_colors={**SACCADE_CLASS_COLORS, "forward": "#abcdef"},
            ),
        )
        fwd = [
            t
            for t in fig.data
            if t.name == SACCADE_CLASS_LABELS["forward"]
            and t.legendgroup == "saccade_type"
        ]
        assert fwd and fwd[0].line.color == "#abcdef"

    def test_other_class_stays_grey_with_ui_palette(self):
        # The UI supplies a 5-key palette (no "other"). An off-text fixation
        # produces an "other" saccade; it must still render its fixed grey, not
        # fall back to the uniform line colour (parity with CLI/API).
        from scanpath_studio.figures.figure_style import SACCADE_CLASS_EDITABLE

        words = pd.DataFrame(
            {
                "participant_id": ["p1"] * 3,
                "trial_id": ["t1"] * 3,
                "word_id": [1, 2, 3],
                "text": ["a", "b", "c"],
                "x": [100, 200, 300],
                "y": [50, 50, 50],
                "width": [80, 80, 80],
                "height": [40, 40, 40],
            }
        )
        fix = pd.DataFrame(
            {
                "participant_id": ["p1"] * 3,
                "trial_id": ["t1"] * 3,
                "x": [140, 5000, 240],  # middle fixation is far off-text
                "y": [70, 5000, 70],
                "duration_ms": [200, 200, 200],
                "timestamp_ms": [0, 200, 400],
                "order_in_trial": [1, 2, 3],
            }
        )
        ui_palette = {c: SACCADE_CLASS_COLORS[c] for c in SACCADE_CLASS_EDITABLE}
        fig = make_scanpath_figure(
            words,
            fix,
            **_scanpath_kwargs(
                saccade_color="#ff0000",  # uniform colour, must NOT leak to "other"
                saccade_color_mode="By type",
                saccade_type_colors=ui_palette,
            ),
        )
        other = [
            t
            for t in fig.data
            if t.name == SACCADE_CLASS_LABELS["other"]
            and t.legendgroup == "saccade_type"
        ]
        assert other and other[0].line.color == SACCADE_CLASS_COLORS["other"]


class TestHeatmapNormalization:
    """Linear vs Log heatmap colour scaling."""

    def test_apply_heatmap_norm_helper(self):
        from scanpath_studio.figures.plots import _apply_heatmap_norm

        assert list(_apply_heatmap_norm([0, 1, 9, 99], "Linear")) == [0, 1, 9, 99]
        log = _apply_heatmap_norm([0, 1, 9, 99], "Log")
        # log1p: log(1)=0, log(2), log(10), log(100).
        assert log[0] == 0.0
        assert log[1] == pytest.approx(0.6931, rel=1e-3)
        # Negative values are clamped to 0 (log1p(0)=0), never NaN.
        assert _apply_heatmap_norm([-5.0], "Log")[0] == 0.0

    def _heat_kwargs(self, style, norm):
        return _scanpath_kwargs(
            show_word_boxes=False,
            show_text=False,
            show_fixations=False,
            show_saccades=False,
            show_heatmap=True,
            heatmap_style=style,
            heatmap_norm=norm,
            heatmap_metric="duration_ms",
        )

    def test_word_box_log_changes_colours(
        self, normalized_words_df, normalized_fixations_df
    ):
        def box_colors(norm):
            fig = make_scanpath_figure(
                normalized_words_df,
                normalized_fixations_df,
                **self._heat_kwargs("Word boxes", norm),
            )
            return [s.fillcolor for s in fig.layout.shapes if s.layer == "below"]

        lin, log = box_colors("Linear"), box_colors("Log")
        assert lin and len(lin) == len(log)
        assert lin != log  # log scaling remaps the box tints

    def test_smoothed_log_changes_z(self, normalized_words_df, normalized_fixations_df):
        def heat_z(norm):
            fig = make_scanpath_figure(
                normalized_words_df,
                normalized_fixations_df,
                **self._heat_kwargs("Smoothed", norm),
            )
            t = next(t for t in fig.data if t.name == "Fixation heatmap")
            import numpy as np

            return np.nan_to_num(np.array(t.z, dtype=float))

        import numpy as np

        assert not np.allclose(heat_z("Linear"), heat_z("Log"))

    def test_density_fallback_is_a_heatmap_trace(
        self, normalized_words_df, normalized_fixations_df
    ):
        # No words → density fallback; must render a go.Heatmap (so it honours
        # the norm) and mark the colour bar "(log)" in log mode.
        fig = make_scanpath_figure(
            normalized_words_df.iloc[0:0],
            normalized_fixations_df,
            **_scanpath_kwargs(
                show_word_boxes=False,
                show_text=False,
                show_fixations=False,
                show_saccades=False,
                show_heatmap=True,
                heatmap_style="Word boxes",  # no words → density path
                heatmap_norm="Log",
                heatmap_metric="counts",
                show_fixation_colorbar=True,
                show_heatmap_colorbar=True,
            ),
        )
        heat = [t for t in fig.data if t.name == "Fixation heatmap"]
        assert heat and isinstance(heat[0], go.Heatmap)
        (bar,) = [t for t in fig.data if t.name == "Fixation heatmap colorbar"]
        assert bar.marker.colorbar.title.text.endswith("(log)")
        assert (bar.marker.cmin, bar.marker.cmax) == (heat[0].zmin, heat[0].zmax)
        # One fixation in every cell: the one value is mid-scale and labelled.
        assert bar.marker.colorbar.ticktext == ("1",)
        # The grid draws no second bar in the colours of an opaque heatmap.
        assert heat[0].showscale is False

    @pytest.mark.parametrize(
        ("background", "paper"),
        [
            (None, (255, 255, 255)),
            ("#223344", (34, 51, 68)),
            ("black", (0, 0, 0)),
            ("rgba(0,0,0,0)", (255, 255, 255)),
            ("rgba(0, 0, 0, 0.2)", (204, 204, 204)),
            ("#00000000", (255, 255, 255)),
            ("hsl(0, 100%, 50%)", (255, 0, 0)),
            ("hsla(0, 100%, 50%, 1)", (255, 0, 0)),
            ("rgba(10,20,30)", (10, 20, 30)),
            ("rgba(0,0,0,5)", (0, 0, 0)),
        ],
    )
    @pytest.mark.parametrize("opacity", [None, 0.2, 1.0])
    @pytest.mark.parametrize("style", ["Word boxes", "Density", "Smoothed"])
    def test_the_colorbar_shows_the_heatmaps_colours_as_drawn(
        self,
        normalized_words_df,
        normalized_fixations_df,
        style,
        opacity,
        background,
        paper,
    ):
        """Each colour on the bar is the heatmap's own, seen through its opacity
        over the background, so a word or cell is read off the bar as it looks."""
        from plotly.colors import sample_colorscale, unlabel_rgb

        words = normalized_words_df
        fig = make_scanpath_figure(
            words.iloc[0:0] if style == "Density" else words,
            normalized_fixations_df,
            **_scanpath_kwargs(
                show_heatmap=True,
                heatmap_style="Smoothed" if style == "Smoothed" else "Word boxes",
                heatmap_metric="duration_ms",
                heatmap_opacity=opacity,
                heatmap_colorscale="Blues",
                background_color=background,
                show_heatmap_colorbar=True,
            ),
        )
        (bar,) = [t for t in fig.data if str(t.name).endswith("heatmap colorbar")]
        if style == "Word boxes":
            drawn = next(
                s for s in fig.layout.shapes if s.name == "__sps_layer:heatmap"
            )
            shown = drawn.opacity
        else:
            shown = next(t for t in fig.data if isinstance(t, go.Heatmap)).opacity
        assert shown == heatmap_style_opacity(style, opacity)
        places = [0, 0.3, 0.5, 0.8, 1]
        full = sample_colorscale("Blues", places)
        on_bar = sample_colorscale([list(s) for s in bar.marker.colorscale], places)
        for own, seen in zip(full, on_bar, strict=True):
            mixed = [
                shown * front + (1 - shown) * back
                for front, back in zip(unlabel_rgb(own), paper, strict=True)
            ]
            assert unlabel_rgb(seen) == pytest.approx(mixed, abs=1)

    def test_a_smoothed_heatmap_and_its_bar_share_one_range(
        self, normalized_words_df, normalized_fixations_df
    ):
        fig = make_scanpath_figure(
            normalized_words_df,
            normalized_fixations_df,
            **_scanpath_kwargs(
                show_heatmap=True,
                heatmap_style="Smoothed",
                show_heatmap_colorbar=True,
            ),
        )
        (heat,) = [t for t in fig.data if isinstance(t, go.Heatmap)]
        (bar,) = [t for t in fig.data if t.name == "Fixation heatmap colorbar"]
        assert heat.zmin == bar.marker.cmin == 0
        assert heat.zmax == bar.marker.cmax == np.nanmax(heat.z)

    def test_word_box_range_endpoints_transform_with_values(self):
        # The core contract: under Log the raw-unit heatmap_color_range keeps its
        # meaning because the endpoints are transformed alongside the values. So a
        # word AT an endpoint maps to the same colour under Linear and Log (both
        # land at colour position 0 or 1), while a mid-range word is compressed.
        # (Kills the mutation "compare transformed values against RAW endpoints".)
        words = pd.DataFrame(
            {
                "participant_id": ["p1"] * 3,
                "trial_id": ["t1"] * 3,
                "word_id": [1, 2, 3],
                "text": ["a", "b", "c"],
                "x": [100, 300, 500],
                "y": [50, 50, 50],
                "width": [80, 80, 80],
                "height": [40, 40, 40],
            }
        )
        fix = pd.DataFrame(
            {
                "participant_id": ["p1"] * 3,
                "trial_id": ["t1"] * 3,
                "x": [140, 340, 540],  # one fixation centred in each box
                "y": [70, 70, 70],
                "duration_ms": [100.0, 500.0, 1000.0],  # → per-word summed weights
                "timestamp_ms": [0, 100, 200],
                "order_in_trial": [1, 2, 3],
            }
        )

        def box_colors(norm):
            fig = make_scanpath_figure(
                words,
                fix,
                **_scanpath_kwargs(
                    show_word_boxes=False,
                    show_text=False,
                    show_fixations=False,
                    show_saccades=False,
                    show_heatmap=True,
                    heatmap_style="Word boxes",
                    heatmap_norm=norm,
                    heatmap_metric="duration_ms",
                    heatmap_color_range=(
                        100.0,
                        1000.0,
                    ),  # value 100 → pos 0, 1000 → pos 1
                ),
            )
            return [s.fillcolor for s in fig.layout.shapes if s.layer == "below"]

        lin, log = box_colors("Linear"), box_colors("Log")
        assert len(lin) == len(log) == 3
        assert lin[0] == log[0]  # value == range min → colour position 0.0 in both
        assert lin[2] == log[2]  # value == range max → colour position 1.0 in both
        assert lin[1] != log[1]  # mid-range word: log compresses it

    def _density_trace(self, norm, metric):
        empty_words = pd.DataFrame({"x": [], "y": [], "width": [], "height": []})
        # Five fixations stacked on one point + one elsewhere → an unambiguous hot
        # cell whose count / duration-sum and location are known. The cluster sits
        # at an ASYMMETRIC corner (low x, high y) so a dropped `grid.T` transpose
        # would misplace it (caught below).
        fix = pd.DataFrame(
            {
                "participant_id": ["p1"] * 6,
                "trial_id": ["t1"] * 6,
                "x": [200.0] * 5 + [800.0],
                "y": [700.0] * 5 + [300.0],
                "duration_ms": [10.0] * 6,
                "timestamp_ms": list(range(6)),
                "order_in_trial": list(range(6)),
            }
        )
        fig = make_scanpath_figure(
            empty_words,
            fix,
            **_scanpath_kwargs(
                show_word_boxes=False,
                show_text=False,
                show_fixations=False,
                show_saccades=False,
                show_heatmap=True,
                heatmap_style="Word boxes",  # no words → density path
                heatmap_norm=norm,
                heatmap_metric=metric,
            ),
        )
        return next(t for t in fig.data if t.name == "Fixation heatmap")

    def test_density_linear_orientation_and_magnitude(self):
        import numpy as np

        # counts: the hottest cell holds the 5 stacked fixations…
        t = self._density_trace("Linear", "counts")
        z = np.array(t.z, dtype=float)
        assert np.nanmax(z) == 5.0
        # …and sits at the (x, y) they were placed at (pins the grid.T orientation:
        # cluster is at low-x / high-y, so a missing transpose flips it).
        row, col = np.unravel_index(np.nanargmax(z), z.shape)
        assert abs(float(t.x[col]) - 200.0) < abs(float(t.x[col]) - 800.0)
        assert abs(float(t.y[row]) - 700.0) < abs(float(t.y[row]) - 300.0)
        # duration-weighted: the same cell now holds the summed dwell (5 × 10 ms).
        tw = self._density_trace("Linear", "duration_ms")
        assert np.nanmax(np.array(tw.z, dtype=float)) == 50.0

    def test_density_log_is_log1p_of_linear(self):
        import numpy as np

        lin = np.array(self._density_trace("Linear", "counts").z, dtype=float)
        log = np.array(self._density_trace("Log", "counts").z, dtype=float)
        # Log density is exactly log1p of the linear grid (NaNs — empty cells —
        # stay NaN in both). Kills the "density ignores the norm" mutation.
        assert not np.allclose(np.nan_to_num(lin), np.nan_to_num(log))
        mask = ~np.isnan(lin)
        assert np.allclose(log[mask], np.log1p(lin[mask]))


class TestLinearReadingView:
    """Arced saccades + fixations snapped onto their line."""

    def _trial(self):
        words = pd.DataFrame(
            {
                "participant_id": ["p1"] * 2,
                "trial_id": ["t1"] * 2,
                "word_id": [1, 2],
                "text": ["the", "cat"],
                "x": [100, 300],
                "y": [50, 200],  # two different lines
                "width": [80, 80],
                "height": [40, 40],
            }
        )
        fix = pd.DataFrame(
            {
                "participant_id": ["p1"] * 2,
                "trial_id": ["t1"] * 2,
                # Inside each word box but OFF its centre (word centres are 140 /
                # 340) so the x-snap is observable, not a coincidental match.
                "x": [120.0, 320.0],
                "y": [75.0, 225.0],  # raw gaze, below each word's top edge
                "word_id": [1, 2],
                "duration_ms": [200.0, 200.0],
                "timestamp_ms": [0, 100],
                "order_in_trial": [1, 2],
            }
        )
        return words, fix

    def _kwargs(self, **over):
        return _scanpath_kwargs(
            show_word_boxes=False,
            show_text=False,
            show_fixations=True,
            show_fixation_index=False,
            show_saccades=True,
            show_heatmap=False,
            **over,
        )

    def test_arch_points_apex_is_above_chord(self):
        xs, ys = _arch_points(0.0, 100.0, 100.0, 100.0, 0.28)
        assert (xs[0], ys[0]) == (0.0, 100.0)  # endpoints preserved
        assert xs[-1] == pytest.approx(100.0) and ys[-1] == pytest.approx(100.0)
        assert min(ys) < 100.0  # apex rises above the chord (smaller y = up)
        # The rise scales with the HORIZONTAL span: doubling |dx| ~doubles the
        # bulge (pins `rise = frac*abs(x1-x0)`, not abs(y1-y0)).
        bulge_narrow = 100.0 - min(_arch_points(0.0, 100.0, 50.0, 100.0, 0.28)[1])
        bulge_wide = 100.0 - min(_arch_points(0.0, 100.0, 100.0, 100.0, 0.28)[1])
        assert bulge_wide == pytest.approx(2 * bulge_narrow, rel=1e-6)

    def test_arch_points_degenerate_cases(self):
        import numpy as np

        # Vertical saccade (x0==x1): rise = frac*|dx| = 0, so NO upward bulge past
        # the top endpoint (this fails if the rise used abs(y1-y0) instead).
        xs, ys = _arch_points(50.0, 0.0, 50.0, 100.0, 0.28)
        assert all(x == pytest.approx(50.0) for x in xs)
        assert min(ys) == pytest.approx(0.0, abs=1e-9)
        # Zero-length (refixation): collapses to a single point, no bulge.
        _xs0, ys0 = _arch_points(10.0, 10.0, 10.0, 10.0, 0.28)
        assert min(ys0) == pytest.approx(10.0) and max(ys0) == pytest.approx(10.0)
        # A NaN endpoint propagates to NaN samples (Plotly skips them).
        xn, _ = _arch_points(float("nan"), 0.0, 100.0, 0.0, 0.28)
        assert any(np.isnan(v) for v in xn)

    def test_arc_mode_curves_the_saccade(self):
        words, fix = self._trial()
        straight = make_scanpath_figure(
            words, fix, **self._kwargs(saccade_render_mode="Straight")
        )
        arc = make_scanpath_figure(
            words, fix, **self._kwargs(saccade_render_mode="Arc")
        )
        s = next(t for t in straight.data if t.name == "saccades")
        a = next(t for t in arc.data if t.name == "saccades")
        # One segment: straight = 3 pts (p0, p1, None); arc = many sampled pts.
        assert len(s.x) == 3
        assert len(a.x) > 10

    def test_snap_moves_fixations_onto_their_line_only_vertically(self):
        words, fix = self._trial()
        base = make_scanpath_figure(
            words, fix, **self._kwargs(fixation_snap_to_line=False)
        )
        snapped = make_scanpath_figure(
            words, fix, **self._kwargs(fixation_snap_to_line=True)
        )
        raw = next(t for t in base.data if t.mode == "markers")
        snap = next(t for t in snapped.data if t.mode == "markers")
        assert list(raw.x) == [120.0, 320.0]  # raw gaze x (off the word centre)
        assert list(raw.y) == [75.0, 225.0]  # raw gaze y
        # x stays the recorded x; y goes to each line's top edge (50/200,
        # NOT the raw 75/225) — the default position, −0.5 line heights.
        assert list(snap.x) == [120.0, 320.0]
        assert list(snap.y) == [50.0, 200.0]

    def test_a_snapped_fixation_is_colored_by_the_line_it_is_on(self):
        # Touching lines (0–40, 40–80): the second fixation snaps to y 40, as
        # near the first line's middle as its own, so guessing its line again
        # from y would name the wrong one. It is tinted by the line it snapped to.
        words, fix = self._trial()
        words = words.assign(x=[100, 100], y=[0, 40])
        fix = fix.assign(x=[120.0, 120.0], y=[10.0, 60.0])
        fig = make_scanpath_figure(
            words,
            fix,
            **self._kwargs(fixation_snap_to_line=True, color_by="line"),
        )
        snap = next(t for t in fig.data if t.mode == "markers")
        assert list(snap.y) == [0.0, 40.0]
        first, second = snap.marker.color
        assert first != second

    @pytest.mark.parametrize(
        ("position", "ys"),
        [(0.0, [70.0, 220.0]), (0.5, [90.0, 240.0]), (-1.0, [30.0, 180.0])],
    )
    def test_snap_position_moves_up_and_down_the_line(self, position, ys):
        # Line height 40, middles 70 / 220: y = middle + position × 40.
        words, fix = self._trial()
        fig = make_scanpath_figure(
            words,
            fix,
            **self._kwargs(fixation_snap_to_line=True, fixation_snap_position=position),
        )
        snap = next(t for t in fig.data if t.mode == "markers")
        assert list(snap.x) == [120.0, 320.0]
        assert list(snap.y) == ys

    def test_arc_mode_reserves_headroom_so_apex_is_not_clipped(self):
        import numpy as np

        # A wide saccade along the top line arcs high; the view must grow upward so
        # the apex isn't clipped — while Straight mode leaves the range unchanged.
        words = pd.DataFrame(
            {
                "participant_id": ["p1"] * 2,
                "trial_id": ["t1"] * 2,
                "word_id": [1, 2],
                "text": ["a", "b"],
                "x": [100, 900],
                "y": [50, 50],
                "width": [80, 80],
                "height": [40, 40],
            }
        )
        fix = pd.DataFrame(
            {
                "participant_id": ["p1"] * 2,
                "trial_id": ["t1"] * 2,
                "x": [140.0, 940.0],
                "y": [70.0, 70.0],
                "duration_ms": [200.0, 200.0],
                "timestamp_ms": [0, 100],
                "order_in_trial": [1, 2],
            }
        )

        def top_and_apex(mode):
            fig = make_scanpath_figure(
                words, fix, **self._kwargs(saccade_render_mode=mode)
            )
            top = min(fig.layout.yaxis.range)  # smallest y = top edge
            sac = next(t for t in fig.data if t.name == "saccades")
            apex = float(np.nanmin([v for v in sac.y if v is not None]))
            return top, apex

        straight_top, _ = top_and_apex("Straight")
        arc_top, arc_apex = top_and_apex("Arc")
        assert arc_apex >= arc_top  # apex sits inside the view (not clipped)
        assert arc_top < straight_top  # Arc reserved extra headroom above

    def test_arc_headroom_counts_only_saccades_inside_a_set_window(self):
        # A window on the bottom line: its own saccade arches above the
        # window's top, so the window grows a little; the wide saccade along
        # the top line is outside it and must not stretch the window further.
        words = pd.DataFrame(
            {
                "participant_id": ["p1"] * 4,
                "trial_id": ["t1"] * 4,
                "word_id": [1, 2, 3, 4],
                "text": ["a", "b", "c", "d"],
                "x": [100, 900, 100, 250],
                "y": [50, 50, 300, 300],
                "width": [80, 80, 80, 80],
                "height": [40, 40, 40, 40],
            }
        )
        fix = pd.DataFrame(
            {
                "participant_id": ["p1"] * 4,
                "trial_id": ["t1"] * 4,
                "x": [140.0, 940.0, 110.0, 290.0],
                "y": [70.0, 70.0, 320.0, 320.0],
                "duration_ms": [200.0] * 4,
                "timestamp_ms": [0, 100, 200, 300],
                "order_in_trial": [1, 2, 3, 4],
            }
        )
        fig = make_scanpath_figure(
            words,
            fix,
            **self._kwargs(
                saccade_render_mode="Arc", x_range=(80.0, 300.0), y_range=(300.0, 360.0)
            ),
        )
        top = min(fig.layout.yaxis.range)
        assert 250 < top < 300

    def test_arc_mode_works_with_by_type_colouring(self):
        words, fix = self._trial()
        fig = make_scanpath_figure(
            words,
            fix,
            **self._kwargs(saccade_render_mode="Arc", saccade_color_mode="By type"),
        )
        by_type = [t for t in fig.data if t.legendgroup == "saccade_type"]
        assert by_type  # a class sub-trace exists…
        assert any(len(t.x) > 10 for t in by_type)  # …and it is arced, not straight


class TestHighlightColumn:
    def test_overlay_uses_chosen_column(self):
        words = pd.DataFrame(
            {
                "x": [0.0, 10.0, 20.0],
                "y": [0.0, 0.0, 0.0],
                "width": [10.0, 10.0, 10.0],
                "height": [10.0, 10.0, 10.0],
                "my_flag": [True, True, False],
            }
        )
        # One line with two adjacent flagged words → a single outline rectangle.
        assert len(build_critical_span_overlay(words, "my_flag")) == 1
        # The default column is absent → nothing to outline.
        assert build_critical_span_overlay(words, "is_in_aspan") == []


class TestSaccadeArrowMarkers:
    """Tests for _saccade_arrow_markers (direction-arrow geometry)."""

    def test_direction_angles_account_for_reversed_y(self):
        # (0,0)->(10,0) is rightward; (10,0)->(10,10) goes to larger data y,
        # which is DOWN on the reversed y-axis. marker.angle is clockwise from
        # up, so rightward=90 and screen-down=180.
        df = pd.DataFrame(
            {"x": [0, 10, 10], "y": [0, 0, 10], "timestamp_ms": [0, 1, 2]}
        )
        mid_x, mid_y, angles = _saccade_arrow_markers(df, "x", "y")
        assert mid_x == [5.0, 10.0]
        assert mid_y == [0.0, 5.0]
        assert angles == pytest.approx([90.0, 180.0])

    def test_single_fixation_yields_no_arrows(self):
        df = pd.DataFrame({"x": [1], "y": [2], "timestamp_ms": [0]})
        assert _saccade_arrow_markers(df, "x", "y") == ([], [], [])

    def test_zero_length_saccade_skipped(self):
        # Identical consecutive points produce no arrow (no direction).
        df = pd.DataFrame({"x": [5, 5], "y": [5, 5], "timestamp_ms": [0, 1]})
        assert _saccade_arrow_markers(df, "x", "y") == ([], [], [])

    def test_micro_saccade_below_threshold_skipped(self):
        # A large saccade then a sub-pixel refixation: only the large one gets an
        # arrow (the tiny one's heading would be noise).
        df = pd.DataFrame(
            {"x": [0, 100, 100.2], "y": [0, 0, 0], "timestamp_ms": [0, 1, 2]}
        )
        _mid_x, _mid_y, angles = _saccade_arrow_markers(df, "x", "y")
        assert angles == pytest.approx([90.0])


class TestBuildWordBoxes:
    """Tests for build_word_boxes function."""

    def test_build_word_boxes(self, normalized_words_df):
        shapes = build_word_boxes(normalized_words_df)
        assert len(shapes) == len(normalized_words_df)
        assert all(shape["type"] == "rect" for shape in shapes)
        assert all("x0" in shape for shape in shapes)
        assert all("y0" in shape for shape in shapes)

    def test_build_word_boxes_empty(self):
        empty_df = pd.DataFrame()
        shapes = build_word_boxes(empty_df)
        assert shapes == []

    def test_default_style_is_the_grey_outline_and_faint_fill(
        self, normalized_words_df
    ):
        shape = build_word_boxes(normalized_words_df)[0]
        assert shape["line"]["color"] == "#6c757d"
        assert shape["fillcolor"] == "rgba(100,100,100,0.05)"

    def test_outline_and_fill_are_styled_independently(self, normalized_words_df):
        shape = build_word_boxes(
            normalized_words_df,
            color="#ff0000",
            fill_color="#0000ff",
            fill_opacity=0.25,
        )[0]
        # The fill's opacity is its own: the outline stays fully opaque.
        assert shape["line"]["color"] == "#ff0000"
        assert shape["fillcolor"] == "rgba(0,0,255,0.25)"

    @pytest.mark.parametrize(
        "color, expected",
        [
            ("#0af", "rgba(0,170,255,0.5)"),
            ("rgb(1, 2, 3)", "rgba(1,2,3,0.5)"),
            ("rgba(1,2,3,0.9)", "rgba(1,2,3,0.5)"),
        ],
    )
    def test_the_fill_takes_any_rgb_spelling(
        self, normalized_words_df, color, expected
    ):
        shape = build_word_boxes(
            normalized_words_df, fill_color=color, fill_opacity=0.5
        )[0]
        assert shape["fillcolor"] == expected

    def test_a_fill_it_cannot_read_is_an_error_not_grey(self, normalized_words_df):
        with pytest.raises(ValueError, match="'red'"):
            build_word_boxes(normalized_words_df, fill_color="red")

    def test_the_figure_draws_the_word_box_settings(
        self, normalized_words_df, normalized_fixations_df
    ):
        fig = make_scanpath_figure(
            normalized_words_df,
            normalized_fixations_df,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            show_word_boxes=True,
            word_box_color="#123456",
            word_box_fill_color="#abcdef",
            word_box_fill_opacity=0.0,
        )
        boxes = [s for s in fig.layout.shapes if "word_boxes" in str(s.name)]
        assert boxes
        assert {s.line.color for s in boxes} == {"#123456"}
        assert {s.fillcolor for s in boxes} == {"rgba(171,205,239,0.0)"}


class TestMakeScanpathFigure:
    """Tests for make_scanpath_figure function."""

    def test_fit_to_monitor_spans_full_canvas(
        self, normalized_words_df, normalized_fixations_df
    ):
        """fit_to_monitor frames the whole virtual monitor; default crops to data."""
        common = dict(
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
            x_field="x",
            y_field="y",
            show_word_boxes=True,
            show_text=True,
            show_fixations=True,
            show_fixation_index=True,
            show_saccades=True,
            show_heatmap=False,
            color_by="duration_ms",
            heatmap_metric=None,
            marker_size_range=(8, 24),
            fixation_index_font_size=10,
            fixation_index_font_color="#000000",
            show_fixation_colorbar=False,
            show_heatmap_colorbar=False,
            fixation_color_range=None,
            heatmap_color_range=None,
        )
        cropped = make_scanpath_figure(
            normalized_words_df, normalized_fixations_df, **common
        )
        full = make_scanpath_figure(
            normalized_words_df,
            normalized_fixations_df,
            fit_to_monitor=True,
            **common,
        )
        # Full-monitor view spans exactly the canvas (y inverted), so the scanpath
        # sits at its true on-screen position with the rest of the monitor around it.
        assert list(full.layout.xaxis.range) == [0, 800]
        assert list(full.layout.yaxis.range) == [600, 0]
        # The default view crops tightly to the data extent — strictly inside.
        assert cropped.layout.xaxis.range[0] > 0
        assert cropped.layout.xaxis.range[1] < 800

    def test_make_scanpath_figure_basic(
        self, normalized_words_df, normalized_fixations_df
    ):
        fig = make_scanpath_figure(
            normalized_words_df,
            normalized_fixations_df,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
            x_field="x",
            y_field="y",
            show_word_boxes=True,
            show_text=True,
            show_fixations=True,
            show_fixation_index=True,
            show_saccades=True,
            show_heatmap=False,
            color_by="duration_ms",
            heatmap_metric=None,
            marker_size_range=(8, 24),
            fixation_index_font_size=10,
            fixation_index_font_color="#000000",
            show_fixation_colorbar=False,
            show_heatmap_colorbar=False,
            fixation_color_range=None,
            heatmap_color_range=None,
        )
        assert isinstance(fig, go.Figure)
        # The figure shrinks to the data's aspect ratio (see fit_display_size);
        # dimensions are capped at the requested canvas, not pinned to it.
        assert 0 < fig.layout.width <= 800
        assert 0 < fig.layout.height <= 600

    def test_make_scanpath_figure_with_heatmap(
        self, normalized_words_df, normalized_fixations_df
    ):
        fig = make_scanpath_figure(
            normalized_words_df,
            normalized_fixations_df,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
            x_field="x",
            y_field="y",
            show_word_boxes=True,
            show_text=False,
            show_fixations=True,
            show_fixation_index=False,
            show_saccades=False,
            show_heatmap=True,
            color_by="duration_ms",
            heatmap_metric="duration_ms",
            marker_size_range=(8, 24),
            fixation_index_font_size=10,
            fixation_index_font_color="#000000",
            show_fixation_colorbar=True,
            show_heatmap_colorbar=True,
            fixation_color_range=None,
            heatmap_color_range=None,
        )
        # The word-box heatmap tints each fixated word's box, beneath the data.
        heat = [s for s in fig.layout.shapes if s.name == "__sps_layer:heatmap"]
        assert sorted((s.x0, s.x1) for s in heat) == [
            (100, 150),
            (200, 250),
            (300, 350),
        ]
        assert all(s.layer == "below" for s in heat)
        # Dwell times 200 / 250 / 180 ms are three different tints.
        assert len({s.fillcolor for s in heat}) == 3
        # Both requested colorbars draw: the heatmap's own scale, spanning the
        # longest dwell, and the fixation markers' duration scale.
        (bar,) = [t for t in fig.data if t.name == "heatmap colorbar"]
        assert bar.marker.cmin == 0 and bar.marker.cmax == 250
        fixations = next(t for t in fig.data if t.name == "Fixations")
        assert fixations.marker.showscale is True
        assert list(fixations.marker.color) == [200, 250, 180]

    def test_make_scanpath_figure_smoothed_heatmap(
        self, normalized_words_df, normalized_fixations_df
    ):
        """heatmap_style='Smoothed' adds a smooth go.Heatmap density trace."""
        fig = make_scanpath_figure(
            normalized_words_df,
            normalized_fixations_df,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
            x_field="x",
            y_field="y",
            show_word_boxes=True,
            show_text=False,
            show_fixations=True,
            show_fixation_index=False,
            show_saccades=False,
            show_heatmap=True,
            heatmap_style="Smoothed",
            color_by="duration_ms",
            heatmap_metric="duration_ms",
            marker_size_range=(8, 24),
            fixation_index_font_size=10,
            fixation_index_font_color="#000000",
            show_fixation_colorbar=False,
            show_heatmap_colorbar=False,
            fixation_color_range=None,
            heatmap_color_range=None,
        )
        assert any(isinstance(t, go.Heatmap) for t in fig.data)

    def test_make_scanpath_figure_saccade_arrows(
        self, normalized_words_df, normalized_fixations_df
    ):
        """show_saccade_arrows adds an arrow-marker trace with one angle/saccade."""
        fig = make_scanpath_figure(
            normalized_words_df,
            normalized_fixations_df,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
            x_field="x",
            y_field="y",
            show_word_boxes=True,
            show_text=False,
            show_fixations=True,
            show_fixation_index=False,
            show_saccades=True,
            show_saccade_arrows=True,
            show_heatmap=False,
            color_by="duration_ms",
            heatmap_metric=None,
            marker_size_range=(8, 24),
            fixation_index_font_size=10,
            fixation_index_font_color="#000000",
            show_fixation_colorbar=False,
            show_heatmap_colorbar=False,
            fixation_color_range=None,
            heatmap_color_range=None,
        )
        arrow_traces = [
            t
            for t in fig.data
            if isinstance(t, go.Scatter)
            and getattr(t.marker, "symbol", None) == "arrow"
        ]
        assert len(arrow_traces) == 1
        # Three fixations -> two saccade segments -> two arrowheads.
        assert len(arrow_traces[0].x) == 2

    def test_make_scanpath_figure_empty_fixations(self, normalized_words_df):
        """No fixations still draws the text: its boxes and labels, nothing else."""
        empty_fixations = pd.DataFrame()
        fig = make_scanpath_figure(
            normalized_words_df,
            empty_fixations,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
            x_field="x",
            y_field="y",
            show_word_boxes=True,
            show_text=True,
            show_fixations=True,
            show_fixation_index=True,
            show_saccades=True,
            show_heatmap=False,
            color_by="duration_ms",
            heatmap_metric=None,
            marker_size_range=(8, 24),
            fixation_index_font_size=10,
            fixation_index_font_color="#000000",
            show_fixation_colorbar=False,
            show_heatmap_colorbar=False,
            fixation_color_range=None,
            heatmap_color_range=None,
        )
        boxes = [s for s in fig.layout.shapes if s.name == "__sps_layer:word_boxes"]
        assert sorted((s.x0, s.x1) for s in boxes) == [
            (100, 150),
            (200, 250),
            (300, 350),
        ]
        assert [t.name for t in fig.data] == ["words"]
        assert list(fig.data[0].text) == ["word1", "word2", "word3"]

    def test_make_scanpath_figure_with_raw_gaze(
        self, normalized_words_df, normalized_fixations_df
    ):
        raw_gaze = pd.DataFrame(
            {
                "participant_id": ["p1", "p1"],
                "trial_id": ["t1", "t1"],
                "x": [120, 125],
                "y": [70, 75],
                "timestamp_ms": [0, 1],
            }
        )
        fig = make_scanpath_figure(
            normalized_words_df,
            normalized_fixations_df,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
            x_field="x",
            y_field="y",
            show_word_boxes=True,
            show_text=True,
            show_fixations=True,
            show_fixation_index=True,
            show_saccades=True,
            show_heatmap=False,
            color_by="duration_ms",
            heatmap_metric=None,
            marker_size_range=(8, 24),
            fixation_index_font_size=10,
            fixation_index_font_color="#000000",
            show_fixation_colorbar=False,
            show_heatmap_colorbar=False,
            fixation_color_range=None,
            heatmap_color_range=None,
            raw_gaze=raw_gaze,
            show_raw_gaze=True,
        )
        names = [t.name for t in fig.data]
        (raw,) = [t for t in fig.data if t.name == "Raw gaze"]
        assert (list(raw.x), list(raw.y)) == ([120, 125], [70, 75])
        # The samples sit beneath the fixations they were classified into.
        assert names.index("Raw gaze") < names.index("Fixations")

    def test_make_scanpath_figure_non_spatial_axes(self, normalized_fixations_df):
        """Time x duration is a chart, not a screen: titled axes, no flip."""
        empty_words = pd.DataFrame()
        fig = make_scanpath_figure(
            empty_words,
            normalized_fixations_df,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
            x_field="timestamp_ms",
            y_field="duration_ms",
            show_word_boxes=False,
            show_text=False,
            show_fixations=True,
            show_fixation_index=False,
            show_saccades=False,
            show_heatmap=False,
            color_by="duration_ms",
            heatmap_metric=None,
            marker_size_range=(8, 24),
            fixation_index_font_size=10,
            fixation_index_font_color="#000000",
            show_fixation_colorbar=False,
            show_heatmap_colorbar=False,
            fixation_color_range=None,
            heatmap_color_range=None,
        )
        (fixations,) = fig.data
        assert list(fixations.x) == [0, 200, 450]
        assert list(fixations.y) == [200, 250, 180]
        assert fig.layout.xaxis.title.text == "Recorded time (ms)"
        assert fig.layout.yaxis.title.text == "Duration (ms)"
        # Only screen y is inverted; a duration axis grows upwards.
        low, high = fig.layout.yaxis.range
        assert low < 180 and high > 250
        assert not fig.layout.shapes


class TestMakeScanpathAnimation:
    """Tests for make_scanpath_animation function."""

    def test_make_scanpath_animation_basic(
        self, normalized_words_df, normalized_fixations_df
    ):
        fig = make_scanpath_animation(
            normalized_words_df,
            normalized_fixations_df,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
            playback_speed=1.0,
            show_word_boxes=True,
            show_text=True,
            show_saccades=True,
            show_fixation_index=True,
            marker_size_range=(8, 24),
            fixation_index_font_size=10,
            fixation_index_font_color="#000000",
        )
        assert isinstance(fig, go.Figure)
        assert hasattr(fig, "frames")
        assert 1 <= len(fig.frames) <= _ANIM_MAX_FRAMES

    @pytest.mark.parametrize(
        "style",
        [
            {},
            dict(color_by="duration_ms", show_fixation_colorbar=True),
            dict(color_by_line=True, show_legend=True),
            dict(fixation_symbol="heart", fade_fixations=True, grow_fixations=True),
            dict(hollow_fixations=True, show_saccade_arrows=True),
            dict(show_fixations=False),
        ],
    )
    @pytest.mark.parametrize("shape", ["single", "dual", "compact"])
    def test_the_replay_is_what_validating_every_frame_built(
        self, monkeypatch, normalized_words_df, normalized_fixations_df, style, shape
    ):
        """The replay validates its terminal frame once and sets the frames
        derived from it unvalidated (`_set_replay_frames`). It is byte for byte
        the replay built by deriving the frames from the raw terminal and
        assigning every one through Plotly's own validating setter, and every
        frame's traces read back the same."""
        from plotly.io.json import to_json_plotly

        from scanpath_studio.figures import plots

        def frame_traces(figure):
            return to_json_plotly(
                [[t.to_plotly_json() for t in f.data] for f in figure.frames]
            )

        def build():
            fig, _step = plots.build_scanpath_replay(
                normalized_words_df,
                normalized_fixations_df,
                compact=shape == "compact",
                fixations_b=(
                    normalized_fixations_df.assign(x=normalized_fixations_df["x"] + 7)
                    if shape == "dual"
                    else None
                ),
                canvas_width=800,
                canvas_height=600,
                base_font_size=12,
                **style,
            )
            return fig

        built = build()
        assert built.frames and all(f.data for f in built.frames)
        monkeypatch.setattr(
            plots,
            "_replay_terminal",
            lambda traces, indices: dict(data=traces, traces=indices, name="terminal"),
        )
        monkeypatch.setattr(
            plots,
            "_set_replay_frames",
            lambda fig, frames: setattr(fig, "frames", frames),
        )
        validated = build()

        assert built.to_json() == validated.to_json()
        assert frame_traces(built) == frame_traces(validated)

    def test_the_replay_s_frames_are_set_without_validating_them(
        self, monkeypatch, normalized_words_df, normalized_fixations_df
    ):
        """The frames go onto the figure past Plotly's frames validator: were
        Plotly to keep them elsewhere, `_set_replay_frames` would fall back to
        it, and the replay would build as slowly as validating every frame."""
        validator = go.Figure()._frames_validator
        validated = []
        real = validator.validate_coerce

        def counted(frames, *args, **kwargs):
            validated.extend(frames or ())
            return real(frames, *args, **kwargs)

        monkeypatch.setattr(validator, "validate_coerce", counted)
        fig = make_scanpath_animation(
            normalized_words_df,
            normalized_fixations_df,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
        )

        assert len(fig.frames) > 1
        assert validated == []

    def test_the_replay_s_frames_take_edits_as_plotly_s_own_do(
        self, normalized_words_df, normalized_fixations_df
    ):
        """A replay handed to a script is edited frame by frame: an edit to one
        frame stays in it, and a frame's traces can be replaced."""
        fig = make_scanpath_animation(
            normalized_words_df,
            normalized_fixations_df,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
        )
        from plotly.io.json import to_json_plotly

        first, second = fig.frames[1], fig.frames[2]
        before = to_json_plotly(second.to_plotly_json())
        trace = next(i for i, t in enumerate(first.data) if "marker" in t)

        first.data[trace].marker.color = "red"
        assert to_json_plotly(second.to_plotly_json()) == before

        second.data = [go.Scatter(x=[1, 2], y=[3, 4])]
        assert list(second.data[0].x) == [1, 2]
        with pytest.raises(ValueError, match="Invalid value"):
            first.data[trace].marker.size = "large"

    @pytest.mark.parametrize(
        "style",
        [
            dict(fixation_symbol="heart"),
            dict(fixation_symbol="heart", hollow_fixations=True),
            dict(fixation_symbol="circle", hollow_fixations=True),
        ],
    )
    def test_the_replay_samples_trail_colours_once(
        self, monkeypatch, normalized_words_df, normalized_fixations_df, style
    ):
        """A glyph or hollow trail samples its colorscale once per scanpath, not
        once per frame — every frame restates the same full-length colours."""
        from scanpath_studio.figures import plots

        calls = []
        real = plots._sample_colorscale_colors

        def counting(*args, **kwargs):
            calls.append(1)
            return real(*args, **kwargs)

        monkeypatch.setattr(plots, "_sample_colorscale_colors", counting)
        fig = make_scanpath_animation(
            normalized_words_df,
            normalized_fixations_df,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            color_by="duration_ms",
            **style,
        )
        assert len(fig.frames) > 5
        assert len(calls) == 1

    def test_heart_replay_frames_restate_the_base_trail(
        self, normalized_words_df, normalized_fixations_df
    ):
        """Hoisting the glyph layers out of the frame loop keeps every frame's
        trail identical to the base trace but for the revealed positions."""
        fig = make_scanpath_animation(
            normalized_words_df,
            normalized_fixations_df,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            color_by="duration_ms",
            fixation_symbol="heart",
        )
        hearts = [
            i
            for i, t in enumerate(fig.data)
            if t.mode == "text" and t.text and set(t.text) == {"♥"}
        ]
        assert hearts
        base = fig.data[hearts[0]].to_plotly_json()
        assert len(set(base["textfont"]["color"])) > 1  # sampled per fixation
        for frame in fig.frames:
            trail = next(
                t for t, idx in zip(frame.data, frame.traces) if idx == hearts[0]
            ).to_plotly_json()
            assert trail["textfont"] == base["textfont"]
            assert trail["text"] == base["text"]
            assert trail["opacity"] == base["opacity"]

    def test_make_scanpath_animation_stimulus_image_layer(
        self, tmp_path, normalized_words_df, normalized_fixations_df
    ):
        # The stimulus-image background must show in the animated
        # replay too — placed at its centered origin, below the traces, and
        # persisting across frames (a layout image, not per-frame data).
        p = tmp_path / "stim.png"
        p.write_bytes(_PNG_1x1)
        fig = make_scanpath_animation(
            normalized_words_df,
            normalized_fixations_df,
            canvas_width=1920,
            canvas_height=1080,
            base_font_size=12,
            font_family="Arial",
            stimulus_image=str(p),
            stimulus_image_size=(1310, 991),
            stimulus_image_origin=(305.0, 44.5),
        )
        assert len(fig.layout.images) == 1
        im = fig.layout.images[0]
        assert (im.x, im.y, im.sizex, im.sizey) == (305.0, 44.5, 1310, 991)
        assert im.layer == "below" and im.yanchor == "top"
        assert str(im.source).startswith("data:image/png;base64,")
        assert 1 <= len(fig.frames) <= _ANIM_MAX_FRAMES

    def test_make_scanpath_animation_stimulus_image_dual_overlay(
        self, tmp_path, normalized_words_df, normalized_fixations_df
    ):
        # Compare + Animate is an overlay on the same axes, so the stimulus image
        # must show there too (a second scanpath via fixations_b must not drop it).
        p = tmp_path / "stim.png"
        p.write_bytes(_PNG_1x1)
        fig = make_scanpath_animation(
            normalized_words_df,
            normalized_fixations_df,
            fixations_b=normalized_fixations_df,
            words_b=normalized_words_df,
            canvas_width=1920,
            canvas_height=1080,
            base_font_size=12,
            font_family="Arial",
            stimulus_image=str(p),
            stimulus_image_size=(1310, 991),
            stimulus_image_origin=(305.0, 44.5),
        )
        assert len(fig.layout.images) == 1
        im = fig.layout.images[0]
        assert (im.x, im.y, im.sizex, im.sizey) == (305.0, 44.5, 1310, 991)
        assert im.layer == "below"

    def test_make_scanpath_animation_empty_fixations(self, normalized_words_df):
        """Nothing to replay: the text is drawn, with no frames and no player."""
        empty_fixations = pd.DataFrame()
        fig = make_scanpath_animation(
            normalized_words_df,
            empty_fixations,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
        )
        assert not fig.frames
        assert not fig.layout.updatemenus and not fig.layout.sliders
        assert [t.name for t in fig.data] == ["words"]
        boxes = [s for s in fig.layout.shapes if s.name == "__sps_layer:word_boxes"]
        assert len(boxes) == 3

    def test_make_scanpath_animation_playback_speed(
        self, normalized_words_df, normalized_fixations_df
    ):
        """Double speed plays the same frames in half the time."""

        def replay(speed):
            return make_scanpath_animation(
                normalized_words_df,
                normalized_fixations_df,
                canvas_width=800,
                canvas_height=600,
                base_font_size=12,
                font_family="Arial",
                playback_speed=speed,
            )

        def play_frame_ms(fig):
            (menu,) = fig.layout.updatemenus
            play = next(b for b in menu.buttons if "Play" in b.label)
            return play.args[1]["frame"]["duration"]

        normal, double = replay(1.0), replay(2.0)
        assert len(double.frames) == len(normal.frames) > 1
        assert play_frame_ms(double) == play_frame_ms(normal) / 2
        assert double.layout.meta["scanpath_playback_speed"] == 2.0

    def test_animation_colors_by_numeric_metric(
        self, normalized_words_df, normalized_fixations_df
    ):
        # The replay must honour the rail's color-by metric + colorscale like
        # the static figure does, with cmin/cmax pinned to the WHOLE trial so
        # colours don't renormalise as the trail grows frame by frame.
        fig = make_scanpath_animation(
            normalized_words_df,
            normalized_fixations_df,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
            color_by="duration_ms",
            fixation_colorscale="Viridis",
        )
        # 0 = word labels, 1 = trail, 2 = order numbers, 3 = saccades, 4 = current
        trail = fig.data[1]
        assert trail.marker.colorscale is not None
        assert trail.marker.cmin == 180.0 and trail.marker.cmax == 250.0
        # Colours are stated at FULL length (one per fixation) in every frame; the
        # base reveals only the first fixation's POSITION (the rest are masked to
        # None x/y), but the colour array stays whole so cmin/cmax never
        # renormalise to the partial trail as it grows.
        assert list(trail.marker.color) == [200, 250, 180]
        assert list(trail.x) == [125, None, None]
        last = fig.frames[-1].data[0]
        assert list(last.marker.color) == [200, 250, 180]
        assert last.marker.cmin == 180.0 and last.marker.cmax == 250.0
        assert last.marker.colorscale is not None

    def test_animation_explicit_color_range_pins_cmin_cmax(
        self, normalized_words_df, normalized_fixations_df
    ):
        fig = make_scanpath_animation(
            normalized_words_df,
            normalized_fixations_df,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
            color_by="duration_ms",
            fixation_color_range=(0.0, 500.0),
        )
        trail = fig.data[1]
        assert trail.marker.cmin == 0.0 and trail.marker.cmax == 500.0

    def test_animation_categorical_color_gets_legend(
        self, normalized_words_df, normalized_fixations_df
    ):
        fig = make_scanpath_animation(
            normalized_words_df,
            normalized_fixations_df,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
            color_by="saccade_type",
        )
        trail = fig.data[1]
        # Per-fixation colours stated at full length (masked positions aren't
        # drawn); the base reveals only the first fixation's position.
        assert len(trail.marker.color) == 3
        assert list(trail.x) == [125, None, None]
        assert len(fig.frames[-1].data[0].marker.color) == 3
        legend_names = {t.name for t in fig.data if t.showlegend}
        assert legend_names == {"saccade_type: RIGHT", "saccade_type: LEFT"}

    def test_animation_default_keeps_flat_color(
        self, normalized_words_df, normalized_fixations_df
    ):
        from scanpath_studio.figures.figure_style import DEFAULT_FIXATION_COLOR

        fig = make_scanpath_animation(
            normalized_words_df,
            normalized_fixations_df,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
        )
        assert fig.data[1].marker.color == DEFAULT_FIXATION_COLOR

    def test_order_numbers_never_glide_in_from_corner(
        self, normalized_words_df, normalized_fixations_df
    ):
        # Order numbers live in their own FULL-LENGTH text trace whose `text`
        # strings are CONSTANT across every frame — riding the growing
        # markers+text trail instead, each new <text> node would flash at the
        # (0,0) corner before snapping to its fixation. A number is revealed by
        # un-masking its x/y from None straight to its fixation's true coordinate
        # (never an intermediate / origin position), so a label only ever turns
        # on in place — it never moves. (Full length + position-only change is
        # also what lets Play animate with redraw=False; see
        # _animation_play_buttons.)
        n = len(normalized_fixations_df)
        fig = make_scanpath_animation(
            normalized_words_df,
            normalized_fixations_df,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
            show_fixation_index=True,
        )
        # 0 = word labels, 1 = trail (markers, hover only), 2 = order numbers.
        order = fig.data[2]
        assert order.mode == "text"
        assert "text" not in (fig.data[1].mode or "")  # trail draws no numbers
        const_text = tuple(str(j + 1) for j in range(n))
        # Every number is present in the trace from the first frame on; the text
        # never changes — only positions un-mask.
        assert tuple(str(v) for v in order.text) == const_text
        assert len(order.x) == n
        # True fixation coordinates: the last frame reveals all of them.
        true_x = tuple(fig.frames[-1].data[1].x)
        true_y = tuple(fig.frames[-1].data[1].y)
        assert None not in true_x  # fully revealed at the end

        prev_shown = 0
        for frame in fig.frames:
            # The order trace is the second per-spec entry in each frame.
            order_f = frame.data[1]
            assert tuple(str(v) for v in order_f.text) == const_text  # text fixed
            xs, ys = list(order_f.x), list(order_f.y)
            shown = sum(1 for x in xs if x is not None)
            # Revealed positions are a contiguous prefix sitting at the TRUE
            # fixation coordinates; the unreached tail is None (not the origin or
            # any intermediate) — labels turn on in place, they never move.
            assert tuple(xs[:shown]) == true_x[:shown]
            assert tuple(ys[:shown]) == true_y[:shown]
            assert all(x is None for x in xs[shown:])
            assert shown >= prev_shown  # monotonic reveal, never un-reveals
            prev_shown = shown
        assert prev_shown == n  # last frame shows the whole reading

    def test_slider_uniform_time_grid_bounded_and_labelled(self, normalized_words_df):
        # Frames sit on a uniform time grid, so the slider scrubs linearly
        # and every per-step label reads "elapsed / total s". A long reading
        # coarsens the grid instead of emitting one frame per fixation, so the step
        # count stays bounded (the GIF/MP4 export can't balloon). The per-step tick
        # ruler + labels are hidden — the single readout is the one time display.
        n = 60
        fixations = pd.DataFrame(
            {
                "participant_id": ["p1"] * n,
                "trial_id": ["t1"] * n,
                "x": [100 + (i % 3) * 50 for i in range(n)],
                "y": [50] * n,
                "duration_ms": [100] * n,
                "timestamp_ms": list(range(0, n * 100, 100)),
                "word_id": [1] * n,
                "order_in_trial": list(range(1, n + 1)),
                "pass_index": [1] * n,
            }
        )
        fig = make_scanpath_animation(
            normalized_words_df,
            fixations,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
        )
        slider = fig.layout.sliders[0]
        assert 1 <= len(slider.steps) <= _ANIM_MAX_FRAMES
        # "elapsed / total s" label on every step (meaningful for any reader count).
        assert all(" / " in s.label and s.label.endswith("s") for s in slider.steps)
        assert slider.currentvalue.visible
        # The readout names its clock, and the transport is drawn in
        # the app's font rather than the figure's stimulus font.
        assert slider.currentvalue.prefix == "Trial time "
        assert slider.currentvalue.font.family == "sans-serif"
        assert fig.layout.updatemenus[0].font.family == "sans-serif"
        # Tick ruler hidden, and per-step labels drawn transparent.
        assert slider.ticklen == 0
        assert slider.minorticklen == 0
        assert "0)" in slider.font.color or "rgba" in str(slider.font.color)

        # A very long reading coarsens the grid rather than exceeding the cap.
        # The grid counts time, not fixations: 80 s at the default 100 ms step
        # would be about 800 frames, and one frame per fixation would be 5.
        # Few fixations keep each frame small.
        long_n = 5
        long_fix = pd.DataFrame(
            {
                "participant_id": ["p1"] * long_n,
                "trial_id": ["t1"] * long_n,
                "x": [100 + (i % 3) * 50 for i in range(long_n)],
                "y": [50] * long_n,
                "duration_ms": [100] * long_n,
                "timestamp_ms": [i * 20_000 for i in range(long_n)],
                "word_id": [1] * long_n,
                "order_in_trial": list(range(1, long_n + 1)),
                "pass_index": [1] * long_n,
            }
        )
        long_fig = make_scanpath_animation(
            normalized_words_df,
            long_fix,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
        )
        assert len(long_fig.frames) == _ANIM_MAX_FRAMES
        assert long_fig.layout.meta["scanpath_frame_times_ms"][-1] > 80_000


class TestAnimationPlayer:
    """The replay's clock and its autoplay intent ride on ``layout.meta``, for
    the wall-clock player every HTML surface embeds. (How that player keeps time
    is `tests/test_replay_player.py`.)"""

    def _anim(self, words, fixations, **kw):
        return make_scanpath_animation(
            words,
            fixations,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
            playback_speed=4.0,
            **kw,
        )

    def test_meta_carries_the_frame_clock(
        self, normalized_words_df, normalized_fixations_df
    ):
        fig = self._anim(normalized_words_df, normalized_fixations_df)
        meta = fig.layout.meta
        assert meta["scanpath_autoplay"] is True
        assert meta["scanpath_playback_speed"] == 4.0
        # One reading time per frame, from the first fixation to the reading's
        # end — what the player turns elapsed wall time into a frame with.
        times = meta["scanpath_frame_times_ms"]
        assert len(times) == len(fig.frames)
        assert times[0] == 0
        assert times == sorted(times)
        summary = animation_timeline_summary([normalized_fixations_df], 4.0)
        assert times[-1] == pytest.approx(summary["reading_span_ms"])

    def test_autoplay_off_still_gets_the_player(
        self, normalized_words_df, normalized_fixations_df
    ):
        # Autoplay is a flag the player reads; ▶ Play needs the player's clock
        # whether or not the replay starts by itself.
        fig = self._anim(normalized_words_df, normalized_fixations_df, autoplay=False)
        assert fig.layout.meta["scanpath_autoplay"] is False
        assert animation_player_post_script(fig) is not None

    def test_no_frames_no_player(self, normalized_words_df, normalized_fixations_df):
        # Empty fixations → no frames → nothing to play, even with autoplay on.
        empty = normalized_fixations_df.iloc[0:0]
        fig = self._anim(normalized_words_df, empty, autoplay=True)
        assert fig.layout.meta["scanpath_autoplay"] is False
        assert animation_player_post_script(fig) is None

    def test_static_figure_has_no_player(
        self, normalized_words_df, normalized_fixations_df
    ):
        fig = make_scanpath_figure(
            normalized_words_df, normalized_fixations_df, **_scanpath_kwargs()
        )
        assert animation_player_post_script(fig) is None

    def test_the_player_finds_the_buttons_by_name(
        self, normalized_words_df, normalized_fixations_df
    ):
        fig = self._anim(normalized_words_df, normalized_fixations_df)
        buttons = fig.layout.updatemenus[0].buttons
        assert [b.name for b in buttons] == ["play", "pause", "restart"]
        assert buttons[0].label.startswith("▶")

    def test_the_player_waits_for_the_real_frame_list(
        self, normalized_words_df, normalized_fixations_df
    ):
        # Plotly keeps frames on gd._transitionData._frames,
        # NOT gd.frames (undefined), and attaches them after newPlot resolves —
        # so the player polls for that list instead of trusting a fixed delay.
        script = animation_player_post_script(
            self._anim(normalized_words_df, normalized_fixations_df)
        )
        # {plot_id} stays literal for Plotly to substitute at write time.
        assert "{plot_id}" in script
        assert "_transitionData" in script
        assert "_frames" in script
        assert "setTimeout" in script


class TestStimulusImageOpacity:
    """The stimulus-image layer honours an opacity (dataset + uploads)."""

    def test_static_figure_applies_opacity(
        self, tmp_path, normalized_words_df, normalized_fixations_df
    ):
        p = tmp_path / "stim.png"
        p.write_bytes(_PNG_1x1)
        fig = make_scanpath_figure(
            normalized_words_df,
            normalized_fixations_df,
            **_scanpath_kwargs(
                stimulus_image=str(p),
                stimulus_image_size=(1310, 991),
                stimulus_image_opacity=0.35,
            ),
        )
        assert len(fig.layout.images) == 1
        assert fig.layout.images[0].opacity == 0.35

    def test_static_figure_defaults_to_opaque(
        self, tmp_path, normalized_words_df, normalized_fixations_df
    ):
        p = tmp_path / "stim.png"
        p.write_bytes(_PNG_1x1)
        fig = make_scanpath_figure(
            normalized_words_df,
            normalized_fixations_df,
            **_scanpath_kwargs(stimulus_image=str(p), stimulus_image_size=(1310, 991)),
        )
        assert fig.layout.images[0].opacity == 1.0

    def test_animation_applies_opacity(
        self, tmp_path, normalized_words_df, normalized_fixations_df
    ):
        p = tmp_path / "stim.png"
        p.write_bytes(_PNG_1x1)
        fig = make_scanpath_animation(
            normalized_words_df,
            normalized_fixations_df,
            canvas_width=1920,
            canvas_height=1080,
            base_font_size=12,
            font_family="Arial",
            stimulus_image=str(p),
            stimulus_image_size=(1310, 991),
            stimulus_image_opacity=0.5,
        )
        assert fig.layout.images[0].opacity == 0.5

    def test_uploaded_data_uri_is_drawn(
        self, normalized_words_df, normalized_fixations_df
    ):
        # An uploaded image reaches the builder as a `data:` URI (controls encodes
        # it); it must be accepted straight through and stretched to the size given.
        import base64

        data_uri = "data:image/png;base64," + base64.b64encode(_PNG_1x1).decode()
        fig = make_scanpath_figure(
            normalized_words_df,
            normalized_fixations_df,
            **_scanpath_kwargs(
                stimulus_image=data_uri,
                stimulus_image_size=(1920, 1080),
                stimulus_image_opacity=0.8,
            ),
        )
        assert str(fig.layout.images[0].source).startswith("data:image/png")
        assert (fig.layout.images[0].sizex, fig.layout.images[0].opacity) == (1920, 0.8)


class TestSplitScanpathLayers:
    """Split the figure into one registered figure per layer."""

    def _rich_figure(self, tmp_path, words, fixations):
        p = tmp_path / "stim.png"
        p.write_bytes(_PNG_1x1)
        return make_scanpath_figure(
            words,
            fixations,
            **_scanpath_kwargs(
                show_text=True,
                show_fixation_index=True,
                show_saccade_arrows=True,
                show_heatmap=True,
                heatmap_style="Word boxes",
                heatmap_metric="duration_ms",
                stimulus_image=str(p),
                stimulus_image_size=(1310, 991),
                show_duration_size_legend=True,
            ),
        )

    def test_partition_is_complete_and_disjoint(
        self, tmp_path, normalized_words_df, normalized_fixations_df
    ):
        fig = self._rich_figure(tmp_path, normalized_words_df, normalized_fixations_df)
        layers = split_scanpath_layers(fig)
        retry = split_scanpath_layers(fig, only={"word_boxes"})
        assert tuple(retry) == ("word_boxes",)
        assert retry["word_boxes"].to_json() == layers["word_boxes"].to_json()
        # Every trace and shape lands in exactly one layer (no drops, no dupes).
        assert sum(len(g.data) for g in layers.values()) == len(fig.data)
        assert sum(len(g.layout.shapes or ()) for g in layers.values()) == len(
            fig.layout.shapes or ()
        )
        # The stimulus image lives on exactly one layer.
        total_imgs = sum(len(g.layout.images or ()) for g in layers.values())
        assert total_imgs == len(fig.layout.images)

    def test_layers_register_identically(
        self, tmp_path, normalized_words_df, normalized_fixations_df
    ):
        # Same axis ranges + size across every layer ⇒ they stack in perfect
        # registration in a vector editor.
        fig = self._rich_figure(tmp_path, normalized_words_df, normalized_fixations_df)
        layers = split_scanpath_layers(fig)
        fingerprints = {
            (
                tuple(g.layout.xaxis.range),
                tuple(g.layout.yaxis.range),
                g.layout.width,
                g.layout.height,
            )
            for g in layers.values()
        }
        assert len(fingerprints) == 1

    def test_layers_have_transparent_background(
        self, tmp_path, normalized_words_df, normalized_fixations_df
    ):
        fig = self._rich_figure(tmp_path, normalized_words_df, normalized_fixations_df)
        for g in split_scanpath_layers(fig).values():
            assert str(g.layout.paper_bgcolor) == "rgba(0,0,0,0)"
            assert str(g.layout.plot_bgcolor) == "rgba(0,0,0,0)"

    def test_elements_land_on_the_right_layer(
        self, tmp_path, normalized_words_df, normalized_fixations_df
    ):
        fig = self._rich_figure(tmp_path, normalized_words_df, normalized_fixations_df)
        layers = split_scanpath_layers(fig)
        # Word boxes and heatmap rects are both fill rects but split apart.
        assert layers["word_boxes"].layout.shapes  # AOI rectangles
        assert layers["heatmap"].layout.shapes  # coloured heatmap rects
        assert all(
            "heatmap" not in (sh.name or "")
            for sh in layers["word_boxes"].layout.shapes
        )
        # Labels are the word-text trace; saccades carry the line + arrow traces.
        assert [tr.name for tr in layers["labels"].data] == ["words"]
        assert "saccades" in {tr.name for tr in layers["saccades"].data}
        assert len(layers["stimulus_image"].layout.images) == 1
        # Fixations layer holds the markers, not saccades/labels.
        assert any("Fixation" in (tr.name or "") for tr in layers["fixations"].data)

    def test_size_key_labels_ride_the_fixations_layer(
        self, tmp_path, normalized_words_df, normalized_fixations_df
    ):
        # The key's circles are fixations-layer shapes; its ms labels must
        # follow them rather than appear on every layer file.
        fig = self._rich_figure(tmp_path, normalized_words_df, normalized_fixations_df)

        def key_labels(g):
            return [
                a for a in g.layout.annotations or () if a.name == "duration_size_key"
            ]

        assert key_labels(fig)
        layers = split_scanpath_layers(fig)
        assert len(key_labels(layers["fixations"])) == len(key_labels(fig))
        for name, g in layers.items():
            if name != "fixations":
                assert not key_labels(g), name

    def test_no_heatmap_layer_when_off(
        self, normalized_words_df, normalized_fixations_df
    ):
        fig = make_scanpath_figure(
            normalized_words_df,
            normalized_fixations_df,
            **_scanpath_kwargs(show_heatmap=False),
        )
        assert "heatmap" not in split_scanpath_layers(fig)


class TestDualScanpathAnimation:
    """Tests for the dual path of make_scanpath_animation (the fixations_b arg)."""

    @staticmethod
    def _second_fixations():
        # Onsets are recorded timestamps rebased to t=0: [0, 300]. Paired with
        # scanpath A's [0, 200, 450] the merged onset set is {0, 200, 300, 450}
        # → 4 frames.
        return pd.DataFrame(
            {
                "participant_id": ["p2", "p2"],
                "trial_id": ["t1", "t1"],
                "x": [130, 230],
                "y": [80, 80],
                "duration_ms": [300, 100],
                "timestamp_ms": [0, 300],
                "order_in_trial": [1, 2],
            }
        )

    def test_dual_animation_basic(self, normalized_words_df, normalized_fixations_df):
        fig = make_scanpath_animation(
            normalized_words_df,
            normalized_fixations_df,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
            playback_speed=1.0,
            fixations_b=self._second_fixations(),
        )
        assert isinstance(fig, go.Figure)
        assert hasattr(fig, "frames")
        # Frames sit on a uniform time grid, bounded regardless of the
        # onset pattern across the two overlaid scanpaths.
        assert 1 <= len(fig.frames) <= _ANIM_MAX_FRAMES
        # A/B legend is off by default — the flat colours already tell the
        # two readers apart.
        assert [t.name for t in fig.data if t.showlegend] == []

    def test_dual_animation_legend_when_enabled(
        self, normalized_words_df, normalized_fixations_df
    ):
        # With show_legend=True both trails appear in the legend.
        fig = make_scanpath_animation(
            normalized_words_df,
            normalized_fixations_df,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
            fixations_b=self._second_fixations(),
            show_legend=True,
        )
        assert len([t.name for t in fig.data if t.showlegend]) == 2

    def test_dual_animation_keeps_ab_identity_under_color_by(
        self, normalized_words_df, normalized_fixations_df
    ):
        # The metric fills both trails on one shared scale, as in the comparison
        # figure; the flat A/B colours — the scanpath identity — move to the
        # marker outline, so the two readings stay distinguishable.
        from scanpath_studio.figures.figure_style import COMPARISON_PALETTE

        fig = make_scanpath_animation(
            normalized_words_df,
            normalized_fixations_df,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
            color_by="duration_ms",
            fixations_b=self._second_fixations(),
        )
        trails = [t for t in fig.data if t.name in ("Scanpath A", "Scanpath B")]
        assert [t.marker.line.color for t in trails] == list(COMPARISON_PALETTE[:2])
        assert all(t.marker.colorscale for t in trails)
        assert len({(t.marker.cmin, t.marker.cmax) for t in trails}) == 1

    def test_dual_animation_uses_real_timestamps(self, normalized_words_df):
        # The shared clock must come from recorded timestamp_ms (rebased), NOT
        # cumulative durations — otherwise readings with saccade/blink gaps
        # desync. Here fixation 2 starts at t=1000ms but lasts only 100ms, so a
        # duration-based clock would place its onset at 100ms. The elapsed-time
        # slider label proves which clock is used.
        fix_a = pd.DataFrame(
            {
                "participant_id": ["p1", "p1"],
                "trial_id": ["t1", "t1"],
                "x": [120, 220],
                "y": [70, 70],
                "duration_ms": [100, 100],
                "timestamp_ms": [0, 1000],
                "order_in_trial": [1, 2],
            }
        )
        fig = make_scanpath_animation(
            normalized_words_df,
            fix_a,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
            fixations_b=fix_a.iloc[:1].copy(),  # single fixation at t=0
        )
        labels = [s.label for s in fig.layout.sliders[0].steps]
        # Uniform time grid: every label reads "elapsed / total s". The
        # *total* proves the clock — real timestamps span ~1.1s (fixation 2 onset
        # at 1.0s + 0.1s dwell); a duration-based clock would collapse it to 0.2s.
        total_s = float(labels[0].split("/")[1].strip().rstrip("s"))
        assert total_s >= 1.0, labels
        assert labels[0].startswith("0.0 / "), labels
        assert labels[-1].startswith(f"{total_s:.1f} / "), labels

    def test_dual_animation_identical_inputs(
        self, normalized_words_df, normalized_fixations_df
    ):
        # Identical scanpaths animate on the same uniform time grid.
        fig = make_scanpath_animation(
            normalized_words_df,
            normalized_fixations_df,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
            fixations_b=normalized_fixations_df,
        )
        assert 1 <= len(fig.frames) <= _ANIM_MAX_FRAMES

    def test_dual_animation_one_empty_falls_back(
        self, normalized_words_df, normalized_fixations_df
    ):
        # An empty second scanpath degrades to the single replay (no legend).
        fig = make_scanpath_animation(
            normalized_words_df,
            normalized_fixations_df,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
            fixations_b=pd.DataFrame(),
        )
        assert isinstance(fig, go.Figure)
        assert 1 <= len(fig.frames) <= _ANIM_MAX_FRAMES
        assert [t for t in fig.data if t.showlegend] == []

    def test_dual_animation_both_empty(self, normalized_words_df):
        fig = make_scanpath_animation(
            normalized_words_df,
            pd.DataFrame(),
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
            fixations_b=pd.DataFrame(),
        )
        assert isinstance(fig, go.Figure)
        assert len(fig.frames) == 0


class TestAnimationFrameGrid:
    """The frame grid is the user's tradeoff to make, and the
    cap coarsening the requested step must be *reported*, not silent."""

    def _fix(self, n=200, gap_ms=100.0):
        import pandas as pd

        return pd.DataFrame(
            {
                "participant_id": ["p1"] * n,
                "trial_id": ["t1"] * n,
                "x": [100.0 + i for i in range(n)],
                "y": [100.0] * n,
                "duration_ms": [200.0] * n,
                "timestamp_ms": [i * gap_ms for i in range(n)],
                "order_in_trial": list(range(1, n + 1)),
            }
        )

    def test_a_finer_step_emits_more_frames(self):
        from scanpath_studio.figures.plots import animation_timeline_summary

        # A cap high enough not to bind, so this isolates the step alone.
        fine = animation_timeline_summary(
            [self._fix()], 1.0, grid_step_ms=50, max_frames=10_000
        )
        coarse = animation_timeline_summary(
            [self._fix()], 1.0, grid_step_ms=400, max_frames=10_000
        )
        assert fine["n_frames"] > coarse["n_frames"]
        assert fine["step_ms"] == pytest.approx(50)
        assert coarse["step_ms"] == pytest.approx(400)
        assert not fine["coarsened"] and not coarse["coarsened"]

    def test_the_cap_coarsens_the_step_and_says_so(self):
        from scanpath_studio.figures.plots import animation_timeline_summary

        summary = animation_timeline_summary(
            [self._fix()], 1.0, grid_step_ms=10, max_frames=25
        )
        # The limit counts every frame, the first and the last included.
        assert summary["n_frames"] == 25
        assert summary["max_frames"] == 25
        assert summary["coarsened"] is True
        assert summary["requested_step_ms"] == pytest.approx(10)
        assert summary["step_ms"] > 10

    def test_the_defaults_reproduce_the_previous_behaviour(self):
        from scanpath_studio.figures.plots import (
            _ANIM_GRID_STEP_MS,
            _ANIM_MAX_FRAMES,
            animation_timeline_summary,
        )

        fixations = self._fix()
        explicit = animation_timeline_summary(
            [fixations],
            1.0,
            grid_step_ms=_ANIM_GRID_STEP_MS,
            max_frames=_ANIM_MAX_FRAMES,
        )
        implicit = animation_timeline_summary([fixations], 1.0)
        assert implicit == explicit

    def test_the_standard_preset_is_the_default_grid(self):
        # A fresh session's grid is named *Standard*, not *Custom* — so it
        # has to be the grid the rail, the API and `render` all start on.
        from scanpath_studio.figures.plots import _ANIM_GRID_STEP_MS, _ANIM_MAX_FRAMES
        from scanpath_studio.ui.controls import _VIZ_WIDGET_DEFAULTS
        from scanpath_studio.ui.tabs import _ANIM_QUALITY_PRESETS

        assert _ANIM_QUALITY_PRESETS["Standard"] == (
            _ANIM_GRID_STEP_MS,
            _ANIM_MAX_FRAMES,
        )
        assert _ANIM_QUALITY_PRESETS["Standard"] == (
            _VIZ_WIDGET_DEFAULTS["global_anim_grid_step_ms"],
            _VIZ_WIDGET_DEFAULTS["global_anim_max_frames"],
        )

    def test_the_figure_honours_the_grid(self, normalized_words_df):
        from scanpath_studio.figures.plots import make_scanpath_animation

        fixations = self._fix()
        kwargs = dict(
            canvas_width=1920,
            canvas_height=1080,
            base_font_size=14,
            font_family="monospace",
        )
        fine = make_scanpath_animation(
            normalized_words_df, fixations, anim_grid_step_ms=50, **kwargs
        )
        capped = make_scanpath_animation(
            normalized_words_df,
            fixations,
            anim_grid_step_ms=50,
            anim_max_frames=20,
            **kwargs,
        )
        assert len(fine.frames) > len(capped.frames)
        assert len(capped.frames) == 20


class TestAnimationPlaybackTiming:
    """The side panel must quote the *actual* animation runtime."""

    @pytest.mark.parametrize("speed", [0.25, 1.0, 1.5, 8.0])
    def test_playback_ms_is_the_reading_span_over_the_speed(
        self, normalized_fixations_df, speed
    ):
        # The replay runs on the wall clock (animation_player_post_script), so
        # what it takes — and what the side panel quotes — is the reading span
        # divided by the speed, not n_frames × Play's frame duration (a floored,
        # truncated duration that Play would overrun).
        summary = animation_timeline_summary([normalized_fixations_df], speed)
        span, playback_ms = summary["reading_span_ms"], summary["playback_ms"]
        assert span > 0
        assert playback_ms == pytest.approx(span / speed)

    def test_playback_ms_empty(self):
        summary = animation_timeline_summary([], 1.0)
        assert (summary["reading_span_ms"], summary["playback_ms"]) == (0.0, 0.0)

    def test_frame_floor_clamps_fast_playback(self, normalized_words_df):
        # Plotly's own Play — what a figure plays with where the player script
        # isn't embedded, e.g. `fig.show()` — floors its frame duration at
        # _ANIM_MIN_FRAME_MS. Under the uniform time grid that duration
        # is step / playback_speed, so a very high speed would drive it below
        # the floor — the clamp keeps it at the floor.
        from scanpath_studio.figures.plots import _ANIM_MIN_FRAME_MS

        fix = pd.DataFrame(
            {
                "participant_id": ["p1"] * 10,
                "trial_id": ["t1"] * 10,
                "x": [100 + i * 10 for i in range(10)],
                "y": [50] * 10,
                "duration_ms": [100] * 10,
                "timestamp_ms": list(range(0, 1000, 100)),
                "order_in_trial": list(range(1, 11)),
            }
        )
        fig = make_scanpath_animation(
            normalized_words_df,
            fix,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
            playback_speed=1000.0,  # step / speed << floor
        )
        play_ms = fig.layout.updatemenus[0].buttons[0].args[1]["frame"]["duration"]
        assert play_ms == _ANIM_MIN_FRAME_MS

    def test_fake_index_timestamps_fall_back_to_durations(self, normalized_words_df):
        # data.normalize synthesizes timestamp_ms = 0,1,2,... when the
        # source has no timestamp column. Those row indices must NOT be read as
        # milliseconds; the clock falls back to fixation durations laid out
        # back-to-back, so reading time ~ sum(durations), not a couple of ms.
        fix = pd.DataFrame(
            {
                "participant_id": ["p1", "p1", "p1"],
                "trial_id": ["t1", "t1", "t1"],
                "x": [120, 220, 320],
                "y": [70, 70, 70],
                "duration_ms": [200, 250, 180],
                "timestamp_ms": [0, 1, 2],  # row-index sentinel, not real ms
                "order_in_trial": [1, 2, 3],
            }
        )
        span_ms = animation_timeline_summary([fix], 1.0)["reading_span_ms"]
        assert span_ms == 630  # 200+250+180, NOT ~2 ms

    def test_single_mode_color_is_canonical_from_b_slot(
        self, normalized_words_df, normalized_fixations_df
    ):
        # Degenerate direct call: only the second slot is populated. The lone
        # trail must still be the single-replay fixation colour, never the red
        # "B" colour.
        from scanpath_studio.figures.figure_style import (
            COMPARISON_PALETTE,
            DEFAULT_FIXATION_COLOR,
        )

        fig = make_scanpath_animation(
            normalized_words_df,
            pd.DataFrame(),
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
            fixations_b=normalized_fixations_df,
        )
        marker_colors = [
            t.marker.color
            for t in fig.data
            if t.marker is not None and isinstance(t.marker.color, str)
        ]
        assert DEFAULT_FIXATION_COLOR in marker_colors
        assert COMPARISON_PALETTE[1] not in marker_colors

    def test_animation_transitions_are_zero(
        self, normalized_words_df, normalized_fixations_df
    ):
        # Zero transition = labels/markers appear on their fixation instead of
        # gliding in from the corner, and the runtime stays exact.
        fig = make_scanpath_animation(
            normalized_words_df,
            normalized_fixations_df,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
            show_fixation_index=True,
        )
        play_btn = fig.layout.updatemenus[0].buttons[0]
        assert play_btn.args[1]["transition"]["duration"] == 0
        assert fig.layout.sliders[0].transition.duration == 0


class TestMakeComparisonFigure:
    """Tests for make_comparison_figure function."""

    def test_make_comparison_figure(self, normalized_words_df, normalized_fixations_df):
        # Create data for two trials
        words_multi = pd.concat(
            [
                normalized_words_df.assign(participant_id="p1", trial_id="t1"),
                normalized_words_df.assign(participant_id="p2", trial_id="t1"),
            ]
        )
        fixations_multi = pd.concat(
            [
                normalized_fixations_df.assign(participant_id="p1", trial_id="t1"),
                normalized_fixations_df.assign(participant_id="p2", trial_id="t1"),
            ]
        )

        fig = make_comparison_figure(
            words_multi,
            fixations_multi,
            trial_a=("p1", "t1"),
            trial_b=("p2", "t1"),
            canvas_width=800,
            canvas_height=600,
            font_family="Arial",
            base_font_size=12,
        )
        assert isinstance(fig, go.Figure)
        # Each trial contributes a saccade line trace + a fixation-marker trace.
        marker_traces = [t for t in fig.data if t.mode and "markers" in t.mode]
        assert len(marker_traces) == 2
        # Default per-scanpath colours come from the comparison palette.
        from scanpath_studio.figures.figure_style import COMPARISON_PALETTE

        assert marker_traces[0].marker.color == COMPARISON_PALETTE[0]
        assert marker_traces[1].marker.color == COMPARISON_PALETTE[1]

    def test_comparison_per_scanpath_style(
        self, normalized_words_df, normalized_fixations_df
    ):
        """Per-scanpath style overrides (colour, hollow, dashed saccades) apply."""
        words_multi = pd.concat(
            [
                normalized_words_df.assign(participant_id="p1", trial_id="t1"),
                normalized_words_df.assign(participant_id="p2", trial_id="t1"),
            ]
        )
        fixations_multi = pd.concat(
            [
                normalized_fixations_df.assign(participant_id="p1", trial_id="t1"),
                normalized_fixations_df.assign(participant_id="p2", trial_id="t1"),
            ]
        )
        fig = make_comparison_figure(
            words_multi,
            fixations_multi,
            trial_a=("p1", "t1"),
            trial_b=("p2", "t1"),
            canvas_width=800,
            canvas_height=600,
            font_family="Arial",
            base_font_size=12,
            style_a={"fixation_color": "#123456", "hollow_fixations": True},
            style_b={"saccade_color": "#abcdef", "saccade_style": "dash"},
        )
        marker_traces = [t for t in fig.data if t.mode and "markers" in t.mode]
        # Scanpath 1 is hollow: transparent fill, coloured outline.
        assert marker_traces[0].marker.color == "rgba(0,0,0,0)"
        assert marker_traces[0].marker.line.color == "#123456"
        # Scanpath 2 saccades are dashed in the requested colour.
        sac_traces = [t for t in fig.data if t.mode == "lines"]
        dashed = [t for t in sac_traces if t.line.dash == "dash"]
        assert dashed and dashed[0].line.color == "#abcdef"

    def test_comparison_per_scanpath_opacity(
        self, normalized_words_df, normalized_fixations_df
    ):
        """A per-scanpath opacity < 1.0 sets that marker's alpha."""
        words_multi = pd.concat(
            [
                normalized_words_df.assign(participant_id="p1", trial_id="t1"),
                normalized_words_df.assign(participant_id="p2", trial_id="t1"),
            ]
        )
        fixations_multi = pd.concat(
            [
                normalized_fixations_df.assign(participant_id="p1", trial_id="t1"),
                normalized_fixations_df.assign(participant_id="p2", trial_id="t1"),
            ]
        )
        fig = make_comparison_figure(
            words_multi,
            fixations_multi,
            trial_a=("p1", "t1"),
            trial_b=("p2", "t1"),
            canvas_width=800,
            canvas_height=600,
            font_family="Arial",
            base_font_size=12,
            style_a={"fixation_opacity": 0.3},
            style_b={"fixation_opacity": 1.0},
        )
        marker_traces = [t for t in fig.data if t.mode and "markers" in t.mode]
        assert marker_traces[0].marker.opacity == 0.3
        # The opacity is always set explicitly, so a fully-opaque scanpath is 1.0
        # (overriding Plotly's ~0.7 variable-size-marker default).
        assert marker_traces[1].marker.opacity == 1.0

    @pytest.mark.parametrize("layout", ["overlay", "side_by_side", "stacked"])
    def test_a_style_opacity_that_is_not_a_number_fails_every_comparison(
        self, normalized_words_df, normalized_fixations_df, layout
    ):
        """The settings are read when they are built, so a bad style value
        fails the figure whether or not it draws that scanpath's markers."""
        pair = {
            frame_name: pd.concat(
                frame.assign(participant_id=p, trial_id="t1") for p in ("p1", "p2")
            )
            for frame_name, frame in (
                ("words", normalized_words_df),
                ("fixations", normalized_fixations_df),
            )
        }

        def build(*, show_fixations: bool) -> go.Figure:
            return make_comparison_figure(
                pair["words"],
                pair["fixations"],
                trial_a=("p1", "t1"),
                trial_b=("p2", "t1"),
                canvas_width=800,
                canvas_height=600,
                base_font_size=12,
                layout=layout,
                style_a={"fixation_opacity": "abc"},
                show_fixations=show_fixations,
            )

        for show_fixations in (False, True):
            with pytest.raises(ValueError, match="style_a fixation_opacity.*abc"):
                build(show_fixations=show_fixations)

    @pytest.mark.parametrize("layout", ["overlay", "side_by_side", "stacked"])
    def test_comparison_word_heatmap_uses_shared_scale(
        self, normalized_words_df, normalized_fixations_df, layout
    ):
        words_multi = pd.concat(
            [
                normalized_words_df.assign(participant_id="p1", trial_id="t1"),
                normalized_words_df.assign(participant_id="p2", trial_id="t1"),
            ]
        )
        fixations_multi = pd.concat(
            [
                normalized_fixations_df.assign(
                    participant_id="p1", trial_id="t1", duration_ms=100
                ),
                normalized_fixations_df.assign(
                    participant_id="p2", trial_id="t1", duration_ms=400
                ),
            ]
        )

        fig = make_comparison_figure(
            words_multi,
            fixations_multi,
            trial_a=("p1", "t1"),
            trial_b=("p2", "t1"),
            canvas_width=800,
            canvas_height=600,
            font_family="Arial",
            base_font_size=12,
            layout=layout,
            show_heatmap=True,
            heatmap_metric="duration_ms",
            show_fixation_colorbar=True,
            show_heatmap_colorbar=True,
        )

        heat_shapes = [
            shape
            for shape in fig.layout.shapes
            if str(getattr(shape, "name", "")).endswith("layer:heatmap")
        ]
        assert heat_shapes
        bars = [
            trace for trace in fig.data if trace.name == "comparison heatmap colorbar"
        ]
        assert len(bars) == 1
        assert bars[0].marker.cmin < bars[0].marker.cmax
        if layout == "overlay":
            # One left and one right half per fixated word.
            midpoint = len(heat_shapes) // 2
            assert midpoint > 0
            assert float(heat_shapes[0].x1) == pytest.approx(
                float(heat_shapes[midpoint].x0)
            )

    @staticmethod
    def _pair(words, fixations):
        return (
            pd.concat(
                [words.assign(participant_id=p, trial_id="t1") for p in ("p1", "p2")]
            ),
            pd.concat(
                [
                    fixations.assign(participant_id=p, trial_id="t1")
                    for p in ("p1", "p2")
                ]
            ),
        )

    @pytest.mark.parametrize("axes", [("x", "y"), ("timestamp_ms", "duration_ms")])
    @pytest.mark.parametrize(
        ("spelling", "layout"),
        [("Side by side", "side_by_side"), (" STACKED ", "stacked")],
    )
    def test_a_layout_in_any_spelling_draws_that_layout(
        self, normalized_words_df, normalized_fixations_df, axes, spelling, layout
    ):
        words, fixations = self._pair(normalized_words_df, normalized_fixations_df)

        def build(value):
            return make_comparison_figure(
                words,
                fixations,
                trial_a=("p1", "t1"),
                trial_b=("p2", "t1"),
                canvas_width=800,
                canvas_height=600,
                base_font_size=12,
                x_field=axes[0],
                y_field=axes[1],
                layout=value,
            ).to_json()

        assert build(spelling) == build(layout)

    def test_an_unknown_layout_is_refused(
        self, normalized_words_df, normalized_fixations_df
    ):
        words, fixations = self._pair(normalized_words_df, normalized_fixations_df)
        with pytest.raises(ValueError, match="layout"):
            make_comparison_figure(
                words,
                fixations,
                trial_a=("p1", "t1"),
                trial_b=("p2", "t1"),
                canvas_width=800,
                canvas_height=600,
                base_font_size=12,
                layout="diagonal",
            )


class TestPlotEnhancements:
    """Background color, out-of-text highlight, and color-by-line options."""

    def _figure(self, words, fixations, **overrides):
        kwargs = dict(
            canvas_width=500,
            canvas_height=300,
            base_font_size=12,
            font_family="Arial",
            x_field="x",
            y_field="y",
            show_word_boxes=True,
            show_text=True,
            show_fixations=True,
            show_fixation_index=True,
            show_saccades=True,
            show_heatmap=False,
            color_by="duration_ms",
            heatmap_metric=None,
            marker_size_range=(8, 24),
            fixation_index_font_size=10,
            fixation_index_font_color="#000000",
            show_fixation_colorbar=False,
            show_heatmap_colorbar=False,
            fixation_color_range=None,
            heatmap_color_range=None,
        )
        kwargs.update(overrides)
        return make_scanpath_figure(words, fixations, **kwargs)

    def test_background_color_applied(self, synthetic_words_df, synthetic_fixations_df):
        fig = self._figure(
            synthetic_words_df, synthetic_fixations_df, background_color="#bdbdbd"
        )
        assert fig.layout.plot_bgcolor == "#bdbdbd"
        assert fig.layout.paper_bgcolor == "#bdbdbd"

    def test_background_color_default_is_none(
        self, synthetic_words_df, synthetic_fixations_df
    ):
        # Default leaves the template's background untouched.
        fig = self._figure(synthetic_words_df, synthetic_fixations_df)
        assert fig.layout.plot_bgcolor is None

    def test_outside_the_text_overlay_trace(
        self, synthetic_words_df, synthetic_fixations_df
    ):
        # The synthetic trial has exactly one outside-the-text fixation.
        fig = self._figure(
            synthetic_words_df,
            synthetic_fixations_df,
            fixation_flags={
                "oob": {"mode": "Highlight", "symbol": "x", "color": "#d62728"}
            },
        )
        oob = [t for t in fig.data if t.name == "Outside the text"]
        assert len(oob) == 1
        assert len(oob[0].x) == 1  # one off-text fixation

    def test_outside_the_text_hide_drops_fixation(
        self, synthetic_words_df, synthetic_fixations_df
    ):
        # Hiding outside-the-text fixations removes them from the marker trace
        # (viz-only) without adding a highlight overlay.
        base = self._figure(synthetic_words_df, synthetic_fixations_df)
        n_base = len(next(t for t in base.data if t.name == "Fixations").x)
        fig = self._figure(
            synthetic_words_df,
            synthetic_fixations_df,
            fixation_flags={"oob": {"mode": "Hide"}},
        )
        n_kept = len(next(t for t in fig.data if t.name == "Fixations").x)
        assert n_kept == n_base - 1
        assert not any(t.name == "Outside the text" for t in fig.data)

    def test_fixation_flags_absent_by_default(
        self, synthetic_words_df, synthetic_fixations_df
    ):
        fig = self._figure(synthetic_words_df, synthetic_fixations_df)
        assert not any(
            t.name in ("Outside the text", "Short", "Long") for t in fig.data
        )

    def test_color_by_line_legend(self, synthetic_words_df, synthetic_fixations_df):
        # Two lines in the layout -> two "line:" legend entries.
        fig = self._figure(
            synthetic_words_df, synthetic_fixations_df, color_by_line=True
        )
        line_traces = [t for t in fig.data if str(t.name).startswith("Line ")]
        assert len(line_traces) == 2

    def test_hollow_fixations(self, synthetic_words_df, synthetic_fixations_df):
        # Hollow markers have a transparent fill and a visible outline.
        fig = self._figure(
            synthetic_words_df, synthetic_fixations_df, hollow_fixations=True
        )
        fix = next(t for t in fig.data if t.name == "Fixations")
        assert fix.marker.color == "rgba(0,0,0,0)"
        assert float(fix.marker.line.width) >= 1.0

    def test_fixation_opacity(self, synthetic_words_df, synthetic_fixations_df):
        # The opacity is always set explicitly, so the control overrides
        # Plotly's own default for variable-size markers: "opacity at 1" really
        # renders fully opaque, and the builder's default is the rail's and the
        # API's.
        from scanpath_studio.figures.figure_style import DEFAULT_FIXATION_OPACITY

        fig = self._figure(
            synthetic_words_df, synthetic_fixations_df, fixation_opacity=0.4
        )
        fix = next(t for t in fig.data if t.name == "Fixations")
        assert fix.marker.opacity == 0.4
        opaque = self._figure(
            synthetic_words_df, synthetic_fixations_df, fixation_opacity=1.0
        )
        assert next(t for t in opaque.data if t.name == "Fixations").marker.opacity == 1
        default = self._figure(synthetic_words_df, synthetic_fixations_df)
        fix_default = next(t for t in default.data if t.name == "Fixations")
        assert fix_default.marker.opacity == DEFAULT_FIXATION_OPACITY == 0.7

    def test_saccade_style_dash(self, synthetic_words_df, synthetic_fixations_df):
        fig = self._figure(
            synthetic_words_df, synthetic_fixations_df, saccade_style="dash"
        )
        sac = next(t for t in fig.data if t.name == "saccades")
        assert sac.line.dash == "dash"

    def test_text_color_applied(self, synthetic_words_df, synthetic_fixations_df):
        fig = self._figure(
            synthetic_words_df,
            synthetic_fixations_df,
            show_text=True,
            text_color="#0a0b0c",
        )
        words = next(t for t in fig.data if t.name == "words")
        # No highlight column active -> a single base colour for all words.
        assert words.textfont.color == "#0a0b0c"

    def test_rtl_word_labels_are_centred_and_kept_isolated(
        self, synthetic_words_df, synthetic_fixations_df
    ):
        """Labels centre on their glyphs, in either direction.

        Anchoring at the leading edge — `x` for LTR, `x + width` for RTL — would
        leave all of the box's spare room on the trailing side. A
        centred label needs no direction-dependent anchor at all; the Unicode
        isolates stay, because they are about shaping mixed runs, not placement.
        """
        from scanpath_studio.analysis.measures import word_box_bounds

        rtl_words = synthetic_words_df.iloc[[0]].copy()
        rtl_words["text"] = "שלום"
        rtl_words["right_to_left"] = True
        fig = self._figure(
            rtl_words,
            synthetic_fixations_df.iloc[[0]],
            show_text=True,
        )
        trace = next(t for t in fig.data if t.name == "words")
        x0, _, x1, _ = word_box_bounds(rtl_words)
        assert trace.x[0] == pytest.approx((x0[0] + x1[0]) / 2.0)
        assert trace.textposition == "middle center"
        # RTL isolate / pop-isolate, spelled by codepoint: the literal control
        # characters in a source file trip ruff's PLE2502.
        isolate, pop_isolate = chr(0x2067), chr(0x2069)
        assert trace.text[0].startswith(isolate)
        assert trace.text[0].endswith(pop_isolate)

    def test_labels_centre_in_a_glyph_tight_box(
        self, synthetic_words_df, synthetic_fixations_df
    ):
        """The synthetic boxes leave real gaps, so each box is its glyph run and
        the label sits in the middle of the box as drawn."""
        from scanpath_studio.analysis.measures import word_box_bounds

        fig = self._figure(
            synthetic_words_df,
            synthetic_fixations_df,
            show_text=True,
        )
        trace = next(t for t in fig.data if t.name == "words")
        x0, _, x1, _ = word_box_bounds(synthetic_words_df)
        assert list(trace.x) == pytest.approx(list((x0 + x1) / 2.0))

    def test_labels_on_a_tiling_corpus_are_centred_in_the_box(self):
        """On the demo the boxes meet in the middle of the space between two words,
        and a label is centred in its box — 'Robert', 358 → 491, at 424.5 — not on
        its glyph run from the box's edge (415), which would draw it flush left."""
        from scanpath_studio import api
        from scanpath_studio.analysis.measures import word_box_bounds
        from scanpath_studio.figures import plots

        words, _ = api.load_sample_data(names="canonical")
        trial = words[
            (words["participant_id"] == "l37_273")
            & (words["trial_id"] == "l37_273_2_2_1_Adv")
            & (words["screen_id"] == "Paragraph")
        ]
        # The box alone, without the middle that OneStop declares for each word.
        trial = trial.drop(columns="stimulus_center_px")
        fig = go.Figure()
        settings = plots.FigureSettings(
            canvas_width=1920, canvas_height=1080, base_font_size=12, font_family="mono"
        )
        fig.add_traces(plots._word_label_traces(fig, trial, settings, 12))
        trace = next(t for t in fig.data if t.name == "words")
        first = trial.iloc[0]
        assert (first["text"], first["x"], first["width"]) == ("Robert", 358, 133)
        x0, _, x1, _ = word_box_bounds(trial)
        assert trace.x[0] == pytest.approx((x0[0] + x1[0]) / 2.0)
        assert trace.x[0] == pytest.approx(424.5)


class TestTrueToScaleText:
    """Word-label text is sized true-to-scale from the box geometry.

    The reading text must track the word boxes (so it always fills the real
    line slot) instead of being a fixed screen-pixel size. See
    `plots._word_label_font_px`.
    """

    def _label_size(self, fig):
        """Pixel size of the word-label text trace in a scanpath figure."""
        trace = next(t for t in fig.data if t.name == "words")
        return float(trace.textfont.size)

    def _figure(self, words, fixations, **overrides):
        kwargs = dict(
            canvas_width=800,
            canvas_height=600,
            base_font_size=16,
            font_family="monospace",
            x_field="x",
            y_field="y",
            show_word_boxes=True,
            show_text=True,
            show_fixations=False,
            show_fixation_index=False,
            show_saccades=False,
            show_heatmap=False,
            color_by="duration_ms",
            heatmap_metric=None,
            marker_size_range=(8, 24),
            fixation_index_font_size=10,
            fixation_index_font_color="#000000",
            show_fixation_colorbar=False,
            show_heatmap_colorbar=False,
            fixation_color_range=None,
            heatmap_color_range=None,
        )
        kwargs.update(overrides)
        return make_scanpath_figure(words, fixations, **kwargs)

    # -- _word_label_font_px unit behaviour -------------------------------

    def test_autofit_uses_box_height_over_line_spacing(self, normalized_words_df):
        # 50px boxes; line_spacing 3 budgets 50/3 height. width_fit (5-char
        # words in 50px boxes) is the tighter bound here, so it wins — but the
        # result is always <= the height budget and scales linearly with `scale`.
        font = _word_label_font_px(
            normalized_words_df,
            scale=1.0,
            line_spacing=3.0,
            manual_font_px=99,
            scale_text_to_boxes=True,
        )
        assert 0 < font <= 50 / 3 + 1e-6
        # Linear in scale.
        font2 = _word_label_font_px(
            normalized_words_df,
            scale=2.0,
            line_spacing=3.0,
            manual_font_px=99,
            scale_text_to_boxes=True,
        )
        assert font2 == pytest.approx(2 * font)

    def test_autofit_shrinks_with_larger_line_spacing(self, normalized_words_df):
        # Past the point where the height budget is the binding constraint,
        # a bigger line spacing yields strictly smaller text.
        big = _word_label_font_px(
            normalized_words_df,
            scale=1.0,
            line_spacing=3.0,
            manual_font_px=0,
            scale_text_to_boxes=True,
        )
        bigger = _word_label_font_px(
            normalized_words_df,
            scale=1.0,
            line_spacing=10.0,
            manual_font_px=0,
            scale_text_to_boxes=True,
        )
        assert bigger < big
        assert bigger == pytest.approx(50 / 10)  # height budget binds

    def test_manual_mode_is_real_font_times_scale(self, normalized_words_df):
        # scale_text_to_boxes off -> manual font (monitor px) * display scale,
        # independent of line_spacing.
        font = _word_label_font_px(
            normalized_words_df,
            scale=0.5,
            line_spacing=3.0,
            manual_font_px=20,
            scale_text_to_boxes=False,
        )
        assert font == pytest.approx(10.0)

    def test_falls_back_to_manual_without_boxes(self):
        empty = pd.DataFrame()
        font = _word_label_font_px(
            empty,
            scale=0.5,
            line_spacing=3.0,
            manual_font_px=20,
            scale_text_to_boxes=True,
        )
        assert font == pytest.approx(10.0)

    def test_width_fit_recovers_per_char_advance(self, normalized_words_df):
        # 5-char words in 50px boxes -> 10px/char advance; /0.6 monospace aspect.
        wf = _width_fit_font(normalized_words_df)
        assert wf == pytest.approx(10 / 0.6 * 0.92, rel=1e-6)

    # -- integration through the figure builder ---------------------------

    def test_label_font_tracks_line_spacing(
        self, normalized_words_df, normalized_fixations_df
    ):
        small_spacing = self._figure(
            normalized_words_df, normalized_fixations_df, line_spacing=3.0
        )
        large_spacing = self._figure(
            normalized_words_df, normalized_fixations_df, line_spacing=10.0
        )
        assert self._label_size(large_spacing) < self._label_size(small_spacing)

    def test_label_font_independent_of_line_spacing_when_manual(
        self, normalized_words_df, normalized_fixations_df
    ):
        a = self._figure(
            normalized_words_df,
            normalized_fixations_df,
            scale_text_to_boxes=False,
            line_spacing=3.0,
        )
        b = self._figure(
            normalized_words_df,
            normalized_fixations_df,
            scale_text_to_boxes=False,
            line_spacing=10.0,
        )
        assert self._label_size(a) == pytest.approx(self._label_size(b))


class TestPaddedMonospaceFont:
    """A monospace box holding its word plus half the gap either side gives the
    font exactly: the slope of box width over word length is one character
    cell. Neither a line-spacing guess nor a safety margin may shrink it."""

    CELL = 21.6  # 18 px Courier (0.6 em) drawn at 2 device px per CSS px

    def _layout(self, lines, *, pad_cells=1.0, cross=False):
        rows, y = [], 20.0
        for line in lines:
            x = 20.0
            if cross:
                rows.append(dict(text="+", x=x, y=y, width=self.CELL, height=99.0))
            for k, word in enumerate(line):
                cells = len(word) + (pad_cells / 2 if k == 0 else pad_cells)
                rows.append(
                    dict(text=word, x=x, y=y, width=cells * self.CELL, height=99.0)
                )
                x += cells * self.CELL
            y += 99.0
            cross = False
        return pd.DataFrame(rows)

    LINES = [
        ["Since", "the", "2008", "financial", "crisis,", "the", "gap"],
        ["between", "the", "rich", "and", "the", "poor", "has", "grown"],
        ["and", "the", "situation", "has", "gotten", "worse"],
    ]

    def test_half_a_space_each_side_reads_the_font_exactly(self):
        words = self._layout(self.LINES, cross=True)
        assert _padded_monospace_font(words) == pytest.approx(self.CELL / 0.6)

    def test_extra_word_spacing_is_padding_too(self):
        words = self._layout(self.LINES, pad_cells=3.0)
        assert _padded_monospace_font(words) == pytest.approx(self.CELL / 0.6)

    def test_the_label_is_not_shrunk_by_line_spacing_or_margin(self):
        words = self._layout(self.LINES)
        font = _word_label_font_px(
            words,
            scale=1.0,
            line_spacing=3.0,
            manual_font_px=10,
            scale_text_to_boxes=True,
        )
        assert font == pytest.approx(self.CELL / 0.6)

    def test_boxes_that_disagree_fall_back(self):
        words = self._layout(self.LINES)
        rng = np.random.default_rng(0)
        words["width"] = words["width"] * rng.uniform(0.7, 1.3, len(words))
        assert _padded_monospace_font(words) is None

    def test_one_word_length_is_not_enough(self, normalized_words_df):
        assert _padded_monospace_font(normalized_words_df) is None

    def test_a_line_start_word_sits_flush_left_as_it_was_shown(self):
        from scanpath_studio.figures.plots import _word_label_x

        words = self._layout(self.LINES)
        label_x = _word_label_x(words)
        x, width = words["x"].to_numpy(), words["width"].to_numpy()
        chars = words["text"].str.len().to_numpy()
        starts = x == 20.0
        # The line's first word: centred on its own letters, from the box's edge.
        assert label_x[starts] == pytest.approx(
            x[starts] + chars[starts] * self.CELL / 2
        )
        # Every other word: centred in its box, half a gap either side.
        assert label_x[~starts] == pytest.approx(x[~starts] + width[~starts] / 2)

    def test_other_layouts_keep_the_box_middle(self, normalized_words_df):
        from scanpath_studio.figures.plots import _word_label_x

        words = normalized_words_df
        assert _word_label_x(words) == pytest.approx(
            (words["x"] + words["width"] / 2).to_numpy()
        )


class TestLinePitchAndScript:
    """Line-pitch budget + script-aware width cap for true-to-scale text.

    Word boxes that hug the glyph (MultiplEYE) have a height far smaller than the
    line slot, so the font is budgeted from the line *pitch*; and CJK/full-width
    corpora must not be width-capped as if their glyphs were narrow Latin.
    """

    def _two_line_boxes(self, *, height, pitch, n_chars=2, box_w=56, text="月球"):
        """Two stacked lines of word boxes with a given box height + line pitch."""
        rows = []
        for line, top in enumerate((50.0, 50.0 + pitch)):
            for w in range(2):
                rows.append(
                    {
                        "x": 100.0 + w * box_w,
                        "y": top,
                        "width": box_w,
                        "height": height,
                        "text": text,
                        "word_id": line * 2 + w,
                        "line_idx": line,
                    }
                )
        return pd.DataFrame(rows)

    def test_line_pitch_uses_line_gap_not_box_height(self):
        # Tight boxes (height 34) spaced 98.6 apart -> pitch is the line gap.
        words = self._two_line_boxes(height=34, pitch=98.6)
        assert _line_pitch(words) == pytest.approx(98.6)

    def test_line_pitch_equals_box_height_when_tiling(self, normalized_words_df):
        # OneStop-style tiling / single line -> pitch falls back to box height.
        assert _line_pitch(normalized_words_df) == pytest.approx(50.0)

    def test_tight_boxes_size_from_pitch_not_height(self):
        # A glyph-tight box (34) would budget 34/3 ≈ 11px off its height; from the
        # 98.6 pitch it's 98.6/3 ≈ 33 — much closer to the real font.
        words = self._two_line_boxes(height=34, pitch=98.6)
        font = _word_label_font_px(
            words,
            scale=1.0,
            line_spacing=3.0,
            manual_font_px=0,
            scale_text_to_boxes=True,
        )
        assert font > 34 / 3 + 1  # strictly bigger than the box-height budget

    def test_latin_advance_detects_cjk(self):
        cjk = pd.DataFrame({"text": ["月球是地球", "唯一卫星"]})
        latin = pd.DataFrame({"text": ["word", "another"]})
        assert _latin_advance(cjk) == pytest.approx(0.5)
        assert _latin_advance(latin) == pytest.approx(0.6)

    def test_width_fit_handles_mixed_cjk_and_latin(self):
        # A CJK-dominant page (so the font's Latin glyphs are half-width): a 12-glyph
        # full-width CJK word in 336px -> 28 em, beside a 10-char half-width Latin URL
        # in 140px -> also 28 em. Both recover ~28, so the line isn't sized down to
        # the narrow Latin run.
        words = pd.DataFrame(
            {
                "text": ["月球是地球唯一的天然卫星", "wikipedia."],
                "width": [336.0, 140.0],
            }
        )
        wf = _width_fit_font(words)
        assert wf == pytest.approx(28 * 0.92, rel=0.02)

    def test_width_fit_latin_only_unchanged(self, normalized_words_df):
        # No CJK -> the plain (box_width / n) / 0.6 formula.
        wf = _width_fit_font(normalized_words_df)
        assert wf == pytest.approx(10 / 0.6 * 0.92, rel=1e-6)

    def test_nan_label_does_not_crash(self):
        # A missing word label (NaN) must not break sizing — with the Arrow `str`
        # dtype `.astype(str)` keeps NaN a float, so a naive char scan would raise.
        # The valid word is still measured; an all-NaN frame falls back cleanly.
        mixed = pd.DataFrame({"text": [float("nan"), "月球"], "width": [56.0, 56.0]})
        assert _latin_advance(mixed) == pytest.approx(0.5)
        assert _width_fit_font(mixed) == pytest.approx(28 * 0.92, rel=0.02)
        all_nan = pd.DataFrame({"text": [float("nan")], "width": [56.0]})
        assert _width_fit_font(all_nan) is None
        assert _latin_advance(all_nan) == pytest.approx(0.6)


class TestBackgroundImageLayer:
    """The stimulus-page background image layer."""

    def test_png_size_and_data_uri(self, tmp_path):
        p = tmp_path / "stim.png"
        p.write_bytes(_PNG_1x1)
        assert png_pixel_size(str(p)) == (1, 1)
        assert png_pixel_size(str(tmp_path / "missing.png")) is None
        uri = _image_to_data_uri(str(p))
        assert uri.startswith("data:image/png;base64,")
        assert _image_to_data_uri(str(tmp_path / "missing.png")) is None
        assert _image_to_data_uri(None) is None
        assert (
            _image_to_data_uri("data:image/png;base64,AAAA")
            == "data:image/png;base64,AAAA"
        )

    def test_layer_added_below_at_data_origin(
        self, tmp_path, normalized_words_df, normalized_fixations_df
    ):
        p = tmp_path / "stim.png"
        p.write_bytes(_PNG_1x1)
        fig = make_scanpath_figure(
            normalized_words_df,
            normalized_fixations_df,
            **_scanpath_kwargs(stimulus_image=str(p), stimulus_image_size=(1310, 991)),
        )
        assert len(fig.layout.images) == 1
        im = fig.layout.images[0]
        assert im.layer == "below"
        assert (im.x, im.y, im.sizex, im.sizey) == (0, 0, 1310, 991)
        assert im.yanchor == "top"  # reversed y-axis → top-left at data (0,0)
        assert str(im.source).startswith("data:image/png;base64,")

    def test_layer_honors_origin(
        self, tmp_path, normalized_words_df, normalized_fixations_df
    ):
        # A centered stimulus (MultiplEYE) places the image at a non-zero origin.
        p = tmp_path / "stim.png"
        p.write_bytes(_PNG_1x1)
        fig = make_scanpath_figure(
            normalized_words_df,
            normalized_fixations_df,
            **_scanpath_kwargs(
                stimulus_image=str(p),
                stimulus_image_size=(1310, 991),
                stimulus_image_origin=(305.0, 44.5),
            ),
        )
        im = fig.layout.images[0]
        assert (im.x, im.y) == (305.0, 44.5)

    def test_no_layer_without_image_or_size(
        self, tmp_path, normalized_words_df, normalized_fixations_df
    ):
        p = tmp_path / "stim.png"
        p.write_bytes(_PNG_1x1)
        # No size → no image.
        assert (
            len(
                make_scanpath_figure(
                    normalized_words_df,
                    normalized_fixations_df,
                    **_scanpath_kwargs(stimulus_image=str(p)),
                ).layout.images
            )
            == 0
        )
        # Missing file → no image (no crash).
        assert (
            len(
                make_scanpath_figure(
                    normalized_words_df,
                    normalized_fixations_df,
                    **_scanpath_kwargs(
                        stimulus_image=str(tmp_path / "nope.png"),
                        stimulus_image_size=(10, 10),
                    ),
                ).layout.images
            )
            == 0
        )


class TestNonFiniteValues:
    """A value Data checks reports as infinite is drawn as missing —
    off the axes, with no saccade through it — and never crashes a builder."""

    @staticmethod
    def _frames():
        words = pd.DataFrame(
            {
                "participant_id": ["p"] * 3,
                "trial_id": ["t"] * 3,
                "text_id": ["x"] * 3,
                "word_id": [1, 2, 3],
                "text": ["a", "b", "c"],
                "line_idx": [0] * 3,
                "x": [10.0, 60.0, 110.0],
                "y": [10.0] * 3,
                "width": [40.0] * 3,
                "height": [20.0] * 3,
            }
        )
        fixations = pd.DataFrame(
            {
                "participant_id": ["p"] * 3,
                "trial_id": ["t"] * 3,
                "text_id": ["x"] * 3,
                "fixation_id": [1, 2, 3],
                "order_in_trial": [1, 2, 3],
                "x": [20.0, 70.0, 120.0],
                "y": [20.0] * 3,
                "duration_ms": [100.0] * 3,
                "timestamp_ms": [0.0, 150.0, 300.0],
                "word_id": [1, 2, 3],
            }
        )
        return words, fixations

    _SETTINGS = dict(canvas_width=200, canvas_height=100, base_font_size=16)

    @pytest.mark.parametrize("column", ["x", "y"])
    def test_an_infinite_position_is_left_out_of_the_figure(self, column):
        words, fixations = self._frames()
        clean = make_scanpath_figure(words, fixations, **self._SETTINGS)
        fixations.loc[1, column] = float("inf")
        fig = make_scanpath_figure(words, fixations, **self._SETTINGS)
        assert fig.layout.xaxis.range == clean.layout.xaxis.range
        assert fig.layout.yaxis.range == clean.layout.yaxis.range
        # Both saccades start or end at the omitted fixation, so none is drawn
        # — and none joins its neighbours in its place.
        (saccades,) = [t for t in fig.data if t.name == "saccades"]
        points = list(zip(saccades.x, saccades.y))
        drawn = [
            (a, b)
            for a, b in pairwise(points)
            if None not in (*a, *b) and pd.notna([*a, *b]).all()
        ]
        assert drawn == []
        assert fixations.loc[1, column] == float("inf")  # the caller's copy

    @pytest.mark.parametrize("value", [-1e300, 2e6])
    def test_a_position_too_far_to_draw_is_left_out_like_infinity(self, value):
        """The browser rejects an SVG transform of ``-1e+300``, so a position
        beyond `DRAWABLE_PX_LIMIT` is drawn as missing too."""
        words, fixations = self._frames()
        clean = make_scanpath_figure(words, fixations, **self._SETTINGS)
        fixations.loc[1, "y"] = value
        fig = make_scanpath_figure(words, fixations, **self._SETTINGS)
        assert fig.layout.yaxis.range == clean.layout.yaxis.range
        for trace in fig.data:
            ys = pd.to_numeric(pd.Series(trace.y, dtype=object), errors="coerce")
            assert not (ys.abs() > DRAWABLE_PX_LIMIT).any(), trace.name

    def test_every_path_draws_around_infinite_values(self):
        words, fixations = self._frames()
        words.loc[1, "width"] = float("inf")
        fixations.loc[1, "y"] = float("inf")
        fixations.loc[2, "duration_ms"] = float("inf")
        fixations.loc[0, "timestamp_ms"] = -float("inf")
        raw = fixations[["participant_id", "trial_id", "x", "y"]].assign(
            timestamp_ms=[0, 1, 2]
        )
        # Without words, the word-box style draws its density grid.
        for style, page in (
            ("Word boxes", words),
            ("Smoothed", words),
            ("Word boxes", words.iloc[:0]),
        ):
            make_scanpath_figure(
                page,
                fixations,
                raw_gaze=raw,
                show_raw_gaze=True,
                show_heatmap=True,
                heatmap_style=style,
                **self._SETTINGS,
            )
        anim = make_scanpath_animation(
            words,
            fixations,
            fixations_b=fixations,
            estimate_onsets=True,
            **self._SETTINGS,
        )
        assert anim.frames
        both_words = pd.concat([words, words.assign(participant_id="q")])
        both = pd.concat([fixations, fixations.assign(participant_id="q")])
        for layout in ("overlay", "side_by_side", "stacked"):
            make_comparison_figure(
                both_words,
                both,
                ("p", "t"),
                ("q", "t"),
                layout=layout,
                show_heatmap=True,
                **self._SETTINGS,
            )

    def test_a_word_box_at_infinity_is_not_drawn(self):
        words, fixations = self._frames()
        words.loc[1, "width"] = float("inf")
        fig = make_scanpath_figure(
            words, fixations, show_word_boxes=True, **self._SETTINGS
        )
        boxes = [s for s in fig.layout.shapes if (s.name or "").endswith("word_boxes")]
        assert len(boxes) == 2
        assert all(pd.notna(s.x1) for s in boxes)


def test_humanized_column_writes_id_in_capitals():
    from scanpath_studio.dataio.column_names import humanize_column

    assert humanize_column("participant_id") == "Participant"
    assert humanize_column("unique_text_id") == "Unique text ID"
    assert humanize_column("idle_time_ms") == "Idle time (ms)"


class TestCategoryColors:
    """A categorical colour keeps one colour per label, and the labels of one
    figure wear clearly different colours."""

    # Penn Treebank tags and the demo's saccade types: real label sets.
    _LABEL_SETS = [
        ["RIGHT", "LEFT", ".", "UP", "DOWN"],
        ["Left", "Right"],
        ["NOUN", "VERB", "ADJ", "ADV", "ADP", "DET", "PRON", "PROPN", "AUX"],
        ["NN", "NNS", "NNP", "JJ", "JJR", "JJS", "RB", "RBR", "VB", "VBD", "VBG"]
        + ["VBN", "VBP", "VBZ", "IN", "DT", "PDT", "PRP", "CC", "TO"],
        [f"Line {i}" for i in range(1, 21)],
    ]

    @staticmethod
    def _closest(colors) -> float:
        import math
        from itertools import combinations

        from scanpath_studio.figures.plots import _color_lab

        labs = [_color_lab(c) for c in colors]
        # CIE76 ΔE*ab: the Euclidean distance between two CIELAB colours.
        return min(math.dist(a, b) for a, b in combinations(labs, 2))

    def test_the_palette_is_well_separated_and_apart_from_the_missing_grey(self):
        from scanpath_studio.figures.plots import _CATEGORY_MISSING, _CATEGORY_PALETTE

        assert len(set(_CATEGORY_PALETTE)) == len(_CATEGORY_PALETTE) == 20
        assert self._closest(_CATEGORY_PALETTE) >= 23
        for grey in _CATEGORY_MISSING:
            assert self._closest([*_CATEGORY_PALETTE, grey]) >= 23

    @pytest.mark.parametrize("labels", _LABEL_SETS)
    def test_up_to_the_palettes_size_every_pair_is_at_least_23_delta_e(self, labels):
        from scanpath_studio.figures.plots import _category_color_map

        assert len(labels) <= 20
        mapping = _category_color_map([*labels, None])
        assert self._closest([mapping[label] for label in labels]) >= 23
        assert mapping[None] == "#777777"

    def test_past_the_palette_labels_stay_apart(self):
        from scanpath_studio.figures.plots import (
            _CATEGORY_FALLBACK_DELTA_E,
            _category_color_map,
        )

        labels = [f"relation {i}" for i in range(40)]
        mapping = _category_color_map(labels)
        assert len(set(mapping.values())) == len(labels) + 1
        colors = [mapping[label] for label in labels]
        assert self._closest(colors) >= _CATEGORY_FALLBACK_DELTA_E

    def test_a_label_keeps_its_colour_unless_another_prefers_its_slot(self):
        from scanpath_studio.figures.plots import (
            _CATEGORY_PALETTE,
            _category_color_map,
            _label_digest,
        )

        def slot(label):
            return int.from_bytes(_label_digest(label)[4:8], "big") % 20

        alone = _category_color_map(["DOWN"])["DOWN"]
        assert alone == _CATEGORY_PALETTE[slot("DOWN")]
        others = [f"class {i}" for i in range(30)]
        uncontested = [o for o in others if slot(o) != slot("DOWN")][:12]
        assert _category_color_map(["DOWN", *uncontested])["DOWN"] == alone
        # Row order never matters.
        assert _category_color_map(others) == _category_color_map(others[::-1])

    def test_a_scanpaths_own_colour_is_never_a_fill(self):
        import math

        from scanpath_studio.figures.plots import (
            _CATEGORY_AVOID_DELTA_E,
            _CATEGORY_PALETTE,
            _category_color_map,
            _color_lab,
        )

        outlines = ["#1f77b4", "#e45756", _CATEGORY_PALETTE[0]]
        labels = [f"class {i}" for i in range(17)]
        mapping = _category_color_map([*labels, None], outlines)
        for label in labels:
            for outline in outlines:
                gap = math.dist(_color_lab(mapping[label]), _color_lab(outline))
                assert gap >= _CATEGORY_AVOID_DELTA_E
        assert _category_color_map([None], ["#777777"])[None] == "#aaaaaa"

    def test_scanpaths_a_and_b_share_one_mapping(self):
        from scanpath_studio.figures.plots import _shared_category_colors

        a = pd.Series(["RIGHT", "LEFT", "RIGHT", None])
        b = pd.Series(["DOWN", "RIGHT", "UP"])
        (colors_a, colors_b), legend = _shared_category_colors(
            [a, b], avoid=["#1f77b4", "#e45756"]
        )
        assert colors_a[0] == colors_a[2] == colors_b[1]
        key = dict(legend)
        assert key["RIGHT"] == colors_a[0] and key["DOWN"] == colors_b[0]
        assert len(set(key.values())) == len(key) == 5

    def test_the_demos_saccade_types_wear_distinct_colours(self):
        from scanpath_studio import api

        words, fixations = api.load_sample_data(names="canonical")
        pid, tid = fixations.iloc[0][["participant_id", "trial_id"]]
        fig = api.plot_scanpath(words, fixations, pid, tid, color_by="saccade_type")
        legend = [t.marker.color for t in fig.data if t.showlegend]
        assert len(legend) >= 3
        assert self._closest(legend) >= 23


def sps_text_id(words):
    from scanpath_studio import api

    return api.propose_schema(words, "words").get("text_id")


class TestDeclaredFontWeight:
    """The weight each word declares (`stimulus_font_weight`) is its label's."""

    @staticmethod
    def _words(weights):
        return pd.DataFrame(
            {
                "participant_id": ["p"] * len(weights),
                "trial_id": ["t"] * len(weights),
                "word_id": list(range(len(weights))),
                "text": [f"w{i}" for i in range(len(weights))],
                "x": [100.0 * i for i in range(len(weights))],
                "y": [10.0] * len(weights),
                "width": [90.0] * len(weights),
                "height": [30.0] * len(weights),
                "stimulus_font_weight": weights,
            }
        )

    def test_numbers_and_css_names_are_read_and_a_blank_is_regular(self):
        words = self._words([700, "bold", "Normal", None, "heavy", 1200, 0])
        assert word_font_weights(words) == [700, 700, 400, 400, 400, 1000, 1]
        # Plotly takes the list as the labels' weights.
        go.Scatter(mode="text", textfont=dict(weight=word_font_weights(words)))

    def test_no_declaration_draws_the_default_weight(self):
        assert word_font_weights(self._words([None, ""])) is None
        assert (
            word_font_weights(self._words([1]).drop(columns="stimulus_font_weight"))
            is None
        )

    def test_an_uploaded_column_reaches_the_labels(self):
        """It is kept as its own column, not read as a decorated ``stimulus``
        (a text id)."""
        from scanpath_studio import api

        words = self._words(["bold", None])
        fixations = pd.DataFrame(
            {
                "participant_id": ["p"],
                "trial_id": ["t"],
                "x": [10.0],
                "y": [20.0],
                "duration": [200.0],
            }
        )
        data = api.load_scanpath_data(words, fixations, names="canonical")
        assert data.words["stimulus_font_weight"].tolist()[0] == "bold"
        assert sps_text_id(words) is None
        fig = api.plot_scanpath(*data)
        assert next(t for t in fig.data if t.name == "words").textfont.weight == (
            700,
            400,
        )


class TestDeclaredBaseline:
    """A word that declares the baseline it was drawn on stands there."""

    @staticmethod
    def _word(**extra):
        box = {"x": [0.0], "y": [100.0], "width": [50.0], "height": [114.0]}
        return pd.DataFrame({**box, **extra})

    def test_the_letters_stand_on_the_declared_line(self):
        # Plotly puts the baseline a quarter em below a "middle center" anchor.
        label_y = _word_label_y(self._word(stimulus_baseline_px=[167.0]), 32.0)
        assert label_y.tolist() == [159.0]

    def test_letters_may_end_where_their_box_does(self):
        assert _word_label_y(
            self._word(stimulus_baseline_px=[214.0]), 32.0
        ).tolist() == [206.0]

    @pytest.mark.parametrize("declared", [None, "", 99.0, 215.0])
    def test_without_a_line_inside_its_box_a_word_stays_in_the_middle(self, declared):
        words = self._word(stimulus_baseline_px=[declared])
        assert _word_label_y(words, 32.0).tolist() == [157.0]
        assert _word_label_y(self._word(), 32.0, drop_em=0.15).tolist() == [161.8]


class TestDeclaredCenter:
    """A word that declares the middle its letters had is centred there."""

    @staticmethod
    def _word(**extra):
        box = {"x": [100.0], "y": [0.0], "width": [57.0], "height": [114.0]}
        return pd.DataFrame({**box, "text": ["to"], **extra})

    @pytest.mark.parametrize("center", [100.0, 129.0, 157.0])
    def test_the_label_is_centred_on_the_declared_middle(self, center):
        words = self._word(stimulus_center_px=[center])
        assert _word_label_x(words).tolist() == [center]

    @pytest.mark.parametrize("declared", [None, "", 99.0, 158.0])
    def test_without_a_middle_inside_its_box_a_word_stays_in_the_box_middle(
        self, declared
    ):
        words = self._word(stimulus_center_px=[declared])
        assert _word_label_x(words).tolist() == [128.5]


class TestDeclaredStimulusFont:
    """A size the words declare (`stimulus_font_px`) is the label size on every
    screen, including one whose few boxes cannot give it."""

    @staticmethod
    def _one_word(**extra):
        return pd.DataFrame(
            {
                "participant_id": ["p"],
                "trial_id": ["t"],
                "text": ["CORRECT"],
                "x": [1213.0],
                "y": [718.0],
                "width": [152.0],
                "height": [114.0],
                **extra,
            }
        )

    def test_a_one_word_screen_takes_the_declared_size(self):
        words = self._one_word(stimulus_font_px=[31.5])
        px = _word_label_font_px(
            words,
            scale=2.0,
            line_spacing=3.0,
            manual_font_px=16,
            scale_text_to_boxes=True,
        )
        assert px == pytest.approx(63.0)

    def test_without_a_declaration_the_box_fit_still_applies(self):
        px = _word_label_font_px(
            self._one_word(),
            scale=1.0,
            line_spacing=3.0,
            manual_font_px=16,
            scale_text_to_boxes=True,
        )
        assert px != pytest.approx(31.5)

    def test_scale_text_to_boxes_off_keeps_the_manual_size(self):
        words = self._one_word(stimulus_font_px=[31.5])
        px = _word_label_font_px(
            words,
            scale=1.0,
            line_spacing=3.0,
            manual_font_px=20,
            scale_text_to_boxes=False,
        )
        assert px == pytest.approx(20.0)


@pytest.mark.parametrize(
    "flags", [["False", "True", "False"], ["no", "yes", None], [False, True, False]]
)
def test_custom_span_flags(flags):
    from scanpath_studio import api
    from scanpath_studio.figures import plots

    raw = pd.DataFrame(
        dict(
            participant_id="p",
            trial_id="t",
            word_id=[1, 2, 3],
            text=["one", "two", "three"],
            x=[0, 100, 200],
            y=20,
            width=80,
            height=20,
            answer_span=flags,
        )
    )
    fix = pd.DataFrame(
        dict(participant_id=["p"], trial_id=["t"], x=[110], y=[30], duration_ms=[200])
    )
    words, fixations = api.load_scanpath_data(
        raw, fix, names="canonical", keep_columns=["answer_span"]
    )
    fig = api.plot_scanpath(
        words,
        fixations,
        "p",
        "t",
        show_word_boxes=False,
        highlight_style="Mark border",
        highlight_column="answer_span",
    )
    assert [
        (shape.x0, shape.x1)
        for shape in fig.layout.shapes
        if shape.name == plots._shape_layer_tag("word_boxes")
    ] == [(100, 180)]
    settings = plots.FigureSettings(
        canvas_width=500,
        canvas_height=400,
        base_font_size=16,
        highlight_style="Mark text",
        highlight_column="answer_span",
    )
    assert list(plots._marked_words(words, settings)) == [False, True, False]
