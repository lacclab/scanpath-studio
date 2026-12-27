"""Raw gaze's colour, marker size and opacity reach the figure — and last.

The 🔵 Raw gaze layer's style controls go through `rail_settings.build_figure_settings`,
as the headless API's three settings do, so an app figure draws what the rail
says rather than the builder's ``#888888`` / 4 / 0.6. They are also in the
saved config, and so in the recovery cache, which saves exactly the keys the
config restores.
"""

from __future__ import annotations

import pandas as pd
import pytest

from scanpath_studio import api
from scanpath_studio.dataio import persistence
from scanpath_studio.dataio.synthetic import load_synthetic_data
from scanpath_studio.figures import replay_frames
from scanpath_studio.figures.plots import FigureSettings, make_scanpath_figure
from scanpath_studio.figures.rail_settings import build_figure_settings
from scanpath_studio.shared import session_keys

streamlit_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = streamlit_testing.AppTest

_STYLE = {
    "raw_gaze_color_mode": "One color",
    "raw_gaze_color": "#FF00FF",
    "raw_gaze_marker_size": 7.5,
    "raw_gaze_opacity": 0.25,
}


def _viz_settings(**extra) -> dict:
    """A rail settings dict with the keys these tests read."""
    return {
        "show_word_boxes": True,
        "show_labels": True,
        "show_fix": True,
        "show_fixation_index": False,
        "show_saccades": True,
        "show_heatmap": False,
        "color_by": "(uniform)",
        "heatmap_metric": "duration_ms",
        "marker_size_range": (8, 24),
        "fixation_index_font_size": 12,
        "fixation_index_font_color": "#000000",
        "show_fixation_colorbar": False,
        "show_heatmap_colorbar": False,
        "fixation_color_range": None,
        "heatmap_color_range": None,
        "fixation_colorscale": "Viridis",
        "heatmap_colorscale": "Viridis",
        **extra,
    }


def test_the_figure_settings_carry_the_rails_raw_gaze_style():
    settings = build_figure_settings(
        _viz_settings(**_STYLE), effective_show_raw_gaze=True
    )
    for key, value in _STYLE.items():
        assert settings[key] == value, key


def test_the_raw_gaze_trace_is_drawn_in_that_style(
    normalized_words_df, normalized_fixations_df
):
    raw = pd.DataFrame(
        {
            "participant_id": ["p1"] * 3,
            "trial_id": ["t1"] * 3,
            "x": [110.0, 120.0, 130.0],
            "y": [72.0, 74.0, 76.0],
        }
    )
    settings = FigureSettings.from_mapping(
        {
            **build_figure_settings(
                _viz_settings(**_STYLE), effective_show_raw_gaze=True
            ),
            "canvas_width": 800,
            "canvas_height": 600,
            "base_font_size": 12,
        }
    )
    fig = make_scanpath_figure(
        normalized_words_df, normalized_fixations_df, settings=settings, raw_gaze=raw
    )
    trace = next(t for t in fig.data if t.name == "Raw gaze")
    assert trace.marker.color == "#FF00FF"
    assert trace.marker.size == 7.5
    assert trace.marker.opacity == 0.25


@pytest.mark.parametrize("shown", [False, True])
def test_the_raw_gaze_legend_entry_follows_its_switch(
    normalized_words_df, normalized_fixations_df, shown
):
    raw = pd.DataFrame(
        {
            "participant_id": ["p1"] * 2,
            "trial_id": ["t1"] * 2,
            "x": [110.0, 120.0],
            "y": [72.0, 74.0],
        }
    )
    extra = {} if not shown else {"show_raw_gaze_legend": True}
    settings = FigureSettings.from_mapping(
        {
            **build_figure_settings(
                _viz_settings(**extra), effective_show_raw_gaze=True
            ),
            "canvas_width": 800,
            "canvas_height": 600,
            "base_font_size": 12,
        }
    )
    fig = make_scanpath_figure(
        normalized_words_df, normalized_fixations_df, settings=settings, raw_gaze=raw
    )
    trace = next(t for t in fig.data if t.name == "Raw gaze")
    assert trace.showlegend is shown


def test_the_recovery_cache_carries_them():
    # The cache writes `PLOT_CONFIG_STATE_KEYS`, so pinning them there is what
    # makes a restart keep the style.
    style_keys = {
        session_keys.GLOBAL_RAW_GAZE_COLOR_MODE,
        session_keys.GLOBAL_RAW_GAZE_COLOR,
        session_keys.GLOBAL_RAW_GAZE_MARKER_SIZE,
        session_keys.GLOBAL_RAW_GAZE_OPACITY,
        session_keys.GLOBAL_SHOW_RAW_GAZE_LEGEND,
    }
    assert style_keys <= session_keys.PLOT_CONFIG_STATE_KEYS
    assert style_keys <= persistence._SESSION_KEYS


def test_the_cache_clamps_a_stored_opacity_it_cannot_draw(tmp_path):
    persistence.save_state(
        {"global_raw_gaze_opacity": 7, "global_raw_gaze_color": "#123456"}, tmp_path
    )
    restored: dict = {}
    assert persistence.restore_state(restored, tmp_path)
    assert restored["global_raw_gaze_opacity"] == 1.0
    assert restored["global_raw_gaze_color"] == "#123456"


def _config_roundtrip_app():
    import pandas as pd
    import streamlit as st

    from scanpath_studio.ui.tabs import _build_studio_config
    from scanpath_studio.ui.url_state import _restore_plot_config

    viz_settings = {
        "heatmap_metric": "duration_ms",
        "raw_gaze_color_mode": "One color",
        "raw_gaze_color": "#FF00FF",
        "raw_gaze_marker_size": 7.5,
        "raw_gaze_opacity": 0.25,
    }
    figure_settings = {
        "show_word_boxes": True,
        "show_text": True,
        "show_fixations": True,
        "show_fixation_index": True,
        "show_saccades": True,
        "show_heatmap": False,
        "show_raw_gaze": True,
        "color_by": "duration_ms",
        "show_fixation_colorbar": False,
        "show_heatmap_colorbar": False,
        "fixation_color_range": None,
        "heatmap_color_range": None,
        "fixation_colorscale": "Blues",
        "heatmap_colorscale": "Greens",
        "marker_size_range": (8, 24),
        "fixation_index_font_size": 12,
        "fixation_index_font_color": "#000000",
    }
    config = _build_studio_config(
        selected_participant="p1",
        selected_trial="t1",
        canvas_width=1000,
        canvas_height=800,
        x_field="x",
        y_field="y",
        figure_settings=figure_settings,
        viz_settings=viz_settings,
        base_font_size=14,
        trial_raw_gaze=pd.DataFrame(),
        font_family="Arial",
        data_source="demo",
        app_version="0.0.0",
        exported_at="2026-09-23T00:00:00",
    )
    st.session_state["_saved"] = config["settings"]
    _restore_plot_config(config, pd.DataFrame(), pd.DataFrame())
    st.session_state["_restored"] = {
        key: st.session_state.get(f"global_{key}")
        for key in (
            "raw_gaze_color_mode",
            "raw_gaze_color",
            "raw_gaze_marker_size",
            "raw_gaze_opacity",
        )
    }


def test_the_saved_config_round_trips_them():
    at = AppTest.from_function(_config_roundtrip_app)
    at.run(timeout=30)
    assert not at.exception, at.exception
    saved = at.session_state["_saved"]
    assert (
        saved["raw_gaze_color_mode"],
        saved["raw_gaze_color"],
        saved["raw_gaze_marker_size"],
        saved["raw_gaze_opacity"],
    ) == (
        "One color",
        "#FF00FF",
        7.5,
        0.25,
    )
    assert at.session_state["_restored"] == _STYLE


_TIMED = pd.DataFrame(
    {
        "participant_id": ["p1"] * 3,
        "trial_id": ["t1"] * 3,
        "x": [110.0, 120.0, 130.0],
        "y": [72.0, 74.0, 76.0],
        "timestamp_ms": [0.0, 20.0, 40.0],
    }
)
_ORDERED = _TIMED.drop(columns="timestamp_ms").assign(sample_index=[1, 2, 3])


@pytest.mark.parametrize(
    ("samples", "scale", "group_title", "hover"),
    [
        (_TIMED, [0.0, 20.0, 40.0], None, "Timestamp: %{customdata} ms"),
        (_ORDERED, [1, 2, 3], "Sample order", "Sample #: %{customdata}"),
    ],
    ids=["clock", "sample order"],
)
def test_the_color_mode_picks_the_scale_or_the_one_color(
    normalized_words_df, normalized_fixations_df, samples, scale, group_title, hover
):
    def trace(**options):
        fig = make_scanpath_figure(
            normalized_words_df,
            normalized_fixations_df,
            raw_gaze=samples,
            settings=FigureSettings(
                canvas_width=800,
                canvas_height=600,
                base_font_size=12,
                show_raw_gaze=True,
                raw_gaze_color="#FF00FF",
                **options,
            ),
        )
        return next(t for t in fig.data if t.name == "Raw gaze")

    by_time = trace()
    assert list(by_time.marker.color) == scale
    assert by_time.legendgrouptitle.text == group_title

    one = trace(raw_gaze_color_mode="One color")
    assert one.marker.color == "#FF00FF"
    assert one.marker.colorscale is None
    # Nothing is colored by order, so the legend doesn't say so.
    assert one.legendgrouptitle.text is None
    # The hover still names when each sample was recorded.
    assert hover in one.hovertemplate
    assert hover in by_time.hovertemplate


@pytest.mark.parametrize("compact", [False, True])
def test_a_replay_draws_its_samples_and_legend_in_the_one_color(compact):
    words, fixations = load_synthetic_data()

    def replay(**options):
        """The samples' and their legend swatch's colors, then whether a frame
        colors the samples again."""
        fig = api.animate_scanpath(
            words,
            fixations,
            raw_gaze=fixations.iloc[:3].assign(timestamp_ms=[0, 25, 100]),
            show_raw_gaze_legend=True,
            gaze_history="all",
            compact=compact,
            raw_gaze_color="#FF00FF",
            **options,
        )
        frames = replay_frames.expand_figure(fig.to_dict())["frames"]
        (slot,) = (
            run["sample_slot"]
            for run in fig.layout.meta[replay_frames.READINGS]
            if "sample_slot" in run
        )
        return (
            [t.marker.color for t in fig.data if t.name == "Raw gaze"],
            any("color" in frame["data"][slot].get("marker", {}) for frame in frames),
        )

    assert replay(raw_gaze_color_mode="One color") == (["#FF00FF", "#FF00FF"], False)
    colors, recolored = replay()
    assert "#FF00FF" not in colors
    assert recolored
