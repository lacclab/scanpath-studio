"""The Smoothed / Duration-mass heatmap's smoothing grid."""

from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import pytest

from scanpath_studio.figures import plots


def _heatmap_trace(words: pd.DataFrame, fixations: pd.DataFrame, style: str):
    fig = plots.make_scanpath_figure(
        words,
        fixations,
        canvas_width=800,
        canvas_height=600,
        base_font_size=16,
        show_heatmap=True,
        heatmap_style=style,
        heatmap_metric="duration_ms",
    )
    return next(t for t in fig.data if isinstance(t, go.Heatmap))


def _fixations(xs, ys) -> pd.DataFrame:
    n = len(xs)
    return pd.DataFrame(
        {
            "participant_id": "p1",
            "trial_id": "t1",
            "x": [float(x) for x in xs],
            "y": [float(y) for y in ys],
            "duration_ms": [200.0] * n,
            "timestamp_ms": [i * 250.0 for i in range(n)],
            "fixation_id": list(range(n)),
            "order_in_trial": list(range(n)),
        }
    )


def _single_line_words() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "participant_id": "p1",
            "trial_id": "t1",
            "text_id": "text",
            "word_id": [0, 1],
            "text": ["short", "line"],
            "line_idx": [0, 0],
            "x": [100.0, 200.0],
            "y": [100.0, 100.0],
            "width": [100.0, 100.0],
            "height": [20.0, 20.0],
        }
    )


class TestGaussianBlurShape:
    @pytest.mark.parametrize(
        ("shape", "sigma_rows", "sigma_cols"),
        [
            ((80, 240), 4.0, 6.0),  # ordinary
            ((10, 240), 25.0, 6.0),  # short: row kernel longer than the axis
            ((240, 3), 4.0, 50.0),  # narrow: column kernel longer than the axis
            ((1, 1), 30.0, 30.0),  # single cell
        ],
    )
    def test_output_keeps_input_shape(self, shape, sigma_rows, sigma_cols):
        grid = np.zeros(shape)
        grid[shape[0] // 2, shape[1] // 2] = 1.0
        out = plots._gaussian_blur_2d(grid, sigma_rows, sigma_cols)
        assert out.shape == shape

    @pytest.mark.parametrize(
        ("shape", "impulse", "sigma_rows", "sigma_cols"),
        [
            ((80, 240), (30, 100), 4.0, 6.0),
            ((10, 240), (3, 100), 25.0, 6.0),
            ((240, 7), (100, 2), 4.0, 50.0),
            ((5, 5), (1, 3), 40.0, 40.0),
        ],
    )
    def test_impulse_stays_at_its_cell(self, shape, impulse, sigma_rows, sigma_cols):
        grid = np.zeros(shape)
        grid[impulse] = 1.0
        out = plots._gaussian_blur_2d(grid, sigma_rows, sigma_cols)
        assert np.unravel_index(np.argmax(out), out.shape) == impulse

    def test_ordinary_grid_matches_same_mode_convolution(self):
        """Where the kernel fits, the result is a plain ``mode="same"`` blur."""
        rng = np.random.default_rng(0)
        grid = rng.random((80, 240))
        expected = grid.copy()
        k = plots._gaussian_kernel_1d(4.5)
        expected = np.apply_along_axis(
            lambda v: np.convolve(v, k, mode="same"), 0, expected
        )
        k = plots._gaussian_kernel_1d(7.25)
        expected = np.apply_along_axis(
            lambda v: np.convolve(v, k, mode="same"), 1, expected
        )
        np.testing.assert_allclose(plots._gaussian_blur_2d(grid, 4.5, 7.25), expected)

    def test_trimmed_kernel_is_the_full_kernels_centre(self):
        full = plots._gaussian_kernel_1d(30.0)
        trimmed = plots._gaussian_kernel_1d(30.0, max_radius=4)
        centre = len(full) // 2
        np.testing.assert_allclose(trimmed, full[centre - 4 : centre + 5])


class TestHeatmapCoordinates:
    @pytest.mark.parametrize("style", ["Smoothed"])
    def test_single_line_z_matches_its_coordinates(self, style):
        words = _single_line_words()
        trace = _heatmap_trace(words, _fixations([150, 250], [110, 110]), style)
        z = np.asarray(trace.z, dtype=float)
        assert z.shape == (len(trace.y), len(trace.x))

    def test_single_line_density_peaks_on_the_fixation_row(self):
        words = _single_line_words()
        trace = _heatmap_trace(words, _fixations([150, 250], [110, 110]), "Smoothed")
        z = np.nan_to_num(np.asarray(trace.z, dtype=float))
        peak_row = np.unravel_index(np.argmax(z), z.shape)[0]
        step = trace.y[1] - trace.y[0]
        assert abs(trace.y[peak_row] - 110) <= step


_NO_WORDS = pd.DataFrame(
    columns=[
        "participant_id",
        "trial_id",
        "text_id",
        "word_id",
        "text",
        "line_idx",
        "x",
        "y",
        "width",
        "height",
    ]
)


class TestInterpolationGridBudget:
    @pytest.mark.parametrize(
        ("xs", "ys"),
        [
            ([100, 500], [100, 100]),  # horizontal, one row
            ([100, 100], [100, 500]),  # vertical, one column
            ([100, 101], [100, 50_000]),  # tall and narrow
            ([100, 100], [100, 100]),  # coincident
            ([100, 100.0001], [100, 100.0002]),  # near-coincident
        ],
    )
    def test_fixation_only_grid_stays_within_budget(self, xs, ys, monkeypatch):
        requested = {}
        real_histogram2d = np.histogram2d

        def spy(x, y, bins, **kwargs):
            requested["nx"], requested["ny"] = len(bins[0]) - 1, len(bins[1]) - 1
            return real_histogram2d(x, y, bins=bins, **kwargs)

        monkeypatch.setattr(plots.np, "histogram2d", spy)
        trace = _heatmap_trace(_NO_WORDS, _fixations(xs, ys), "Smoothed")
        nx, ny = requested["nx"], requested["ny"]
        assert max(nx, ny) == plots._INTERP_GRID
        assert min(nx, ny) >= plots._INTERP_MIN_CELLS
        assert nx * ny <= plots._INTERP_GRID**2
        z = np.asarray(trace.z, dtype=float)
        assert z.shape == (len(trace.y), len(trace.x)) == (ny, nx)
        # Every edge is distinct, so the blob has real extent on both axes.
        assert trace.x[-1] > trace.x[0] and trace.y[-1] > trace.y[0]

    def test_budget_goes_to_the_wider_axis(self):
        assert plots._interp_grid_shape(800.0, 200.0) == (240, 60)
        assert plots._interp_grid_shape(200.0, 800.0) == (60, 240)
        assert plots._interp_grid_shape(10_000.0, 1.0) == (240, 10)

    def test_coincident_fixations_peak_at_their_point(self):
        trace = _heatmap_trace(
            _NO_WORDS, _fixations([100, 100], [300, 300]), "Smoothed"
        )
        z = np.nan_to_num(np.asarray(trace.z, dtype=float))
        row, col = np.unravel_index(np.argmax(z), z.shape)
        assert abs(trace.x[col] - 100) <= trace.x[1] - trace.x[0]
        assert abs(trace.y[row] - 300) <= trace.y[1] - trace.y[0]


class TestTheBlur:
    """The Smoothed heatmap's σ: automatic, or a fixed number of px."""

    def _peak_width(self, sigma_px):
        fig = plots.make_scanpath_figure(
            _single_line_words(),
            _fixations([400], [110]),
            canvas_width=800,
            canvas_height=600,
            base_font_size=16,
            show_heatmap=True,
            heatmap_style="Smoothed",
            heatmap_metric="duration_ms",
            heatmap_sigma_px=sigma_px,
        )
        trace = next(t for t in fig.data if isinstance(t, go.Heatmap))
        z = np.nan_to_num(np.asarray(trace.z, dtype=float))
        row = z[np.unravel_index(np.argmax(z), z.shape)[0]]
        step = trace.x[1] - trace.x[0]
        return float((row > 0.5 * row.max()).sum() * step)

    def test_a_larger_sigma_blurs_wider(self):
        assert self._peak_width(40.0) > 2 * self._peak_width(10.0)

    def test_auto_is_two_percent_of_the_span_at_least_8_px(self):
        assert plots.interpolated_sigma_px(100, 50) == 8.0
        assert plots.interpolated_sigma_px(2000, 500) == 40.0


class TestTheScale:
    """A smoothed value is in ms (or fixations): each fixation counts in full
    where it is and less around it."""

    def _drawn(self, words, fixations, **options):
        """The heatmap, and its colour bar."""
        fig = plots.make_scanpath_figure(
            words,
            fixations,
            canvas_width=800,
            canvas_height=600,
            base_font_size=16,
            show_heatmap=True,
            heatmap_style="Smoothed",
            **options,
        )
        heatmap = next(t for t in fig.data if isinstance(t, go.Heatmap))
        bar = next(t for t in fig.data if t.name == "Fixation heatmap colorbar")
        assert (heatmap.zmin, heatmap.zmax) == (bar.marker.cmin, bar.marker.cmax)
        return heatmap, bar.marker.colorbar

    def _heatmap(self, words, fixations, **options):
        return self._drawn(words, fixations, **options)[0]

    @pytest.mark.parametrize("sigma_px", [None, 5.0, 40.0])
    @pytest.mark.parametrize(("metric", "peak"), [("duration_ms", 200), ("counts", 1)])
    @pytest.mark.parametrize("words", [_NO_WORDS, _single_line_words()])
    def test_a_lone_fixation_peaks_at_its_own_value(
        self, words, metric, peak, sigma_px
    ):
        trace, bar = self._drawn(
            words,
            _fixations([400], [110]),
            heatmap_metric=metric,
            heatmap_sigma_px=sigma_px,
        )
        assert np.nanmax(trace.z) == pytest.approx(peak)
        assert (trace.zmin, trace.zmax) == (0, pytest.approx(peak))
        unit = "ms" if metric == "duration_ms" else "fixations"
        assert f"0–{peak} {unit} · this trial" in bar.title.text

    def test_a_fixed_range_gives_two_readings_one_scale(self):
        (once, once_bar), (twice, twice_bar) = (
            self._drawn(
                _single_line_words(),
                _fixations([150] * n, [110] * n),
                heatmap_metric="duration_ms",
                heatmap_color_range=(0.0, 1000.0),
            )
            for n in (1, 2)
        )
        for trace, bar in ((once, once_bar), (twice, twice_bar)):
            assert (trace.zmin, trace.zmax) == (0, 1000)
            assert "0–1000 ms · fixed range" in bar.title.text
        assert np.nanmax(twice.z) == pytest.approx(2 * np.nanmax(once.z))
        # The same value is drawn, or left transparent, in both.
        assert np.nanmin(once.z) >= 20 and np.nanmin(twice.z) >= 20

    def test_the_log_scale_keeps_the_limits_in_ms(self):
        trace, bar = self._drawn(
            _single_line_words(),
            _fixations([150], [110]),
            heatmap_color_range=(0.0, 1000.0),
            heatmap_norm="Log",
        )
        assert bar.ticktext[0] == "0"
        assert bar.ticktext[-1] == "1000"
        assert bar.tickvals[-1] == pytest.approx(trace.zmax)

    @pytest.mark.parametrize("norm", ["Linear", "Log"])
    @pytest.mark.parametrize("bounds", [(0.0, 0.0), (-10.0, 0.0), (-20.0, -10.0)])
    def test_a_range_that_ends_at_zero_or_below_still_draws(self, norm, bounds):
        """Both ends of the range can be dragged to 0. The text stays clear of
        color away from the fixations."""
        trace = self._heatmap(
            _single_line_words(),
            _fixations([150], [110]),
            heatmap_color_range=bounds,
            heatmap_norm=norm,
        )
        assert trace.zmin <= trace.zmax
        assert np.isnan(trace.z).any() and not np.isnan(trace.z).all()

    @pytest.mark.parametrize("metric", ["duration_ms", "count"])
    def test_a_fixations_rim_is_faint_on_the_log_scale(self, metric):
        """Darker than on the linear scale, but far lighter than the middle."""
        linear, log = (
            self._heatmap(
                _single_line_words(),
                _fixations([150], [110]),
                heatmap_metric=metric,
                heatmap_norm=norm,
            )
            for norm in ("Linear", "Log")
        )
        rims = [np.nanmin(trace.z) / trace.zmax for trace in (linear, log)]
        assert rims[0] < rims[1] < 0.15


def test_a_link_names_one_of_the_two_heatmap_styles():
    from scanpath_studio.figures.settings_kinds import read_text

    assert read_text("global_heatmap_style", "Smoothed") == "Smoothed"
    assert read_text("global_heatmap_style", "Word boxes") == "Word boxes"
    with pytest.raises(ValueError, match="not one of the widget's options"):
        read_text("global_heatmap_style", "Duration mass")
    with pytest.raises(ValueError, match="not one of the widget's options"):
        read_text("global_heatmap_style", "Contours")
