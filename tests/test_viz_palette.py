"""Marker shape, uniform fixation colour, selectable palettes, and the two-way
saccade split.

Each has to hold on all four surfaces (UI state → figure, deep link, CLI,
headless API), so these check the figure output and the plumbing rather than the
widgets.
"""

from __future__ import annotations

import itertools
import math

import numpy as np
import pytest
from plotly.colors import sample_colorscale, unlabel_rgb

from scanpath_studio import api
from scanpath_studio.figures import plots
from scanpath_studio.figures.figure_style import (
    COLORSCALE_NOTES,
    COLORSCALES,
    COMPARISON_PALETTE,
    CUSTOM_PALETTE,
    DEFAULT_FIXATION_OPACITY,
    DEFAULT_PALETTE,
    FIXATION_GLYPH_SYMBOLS,
    FIXATION_SYMBOLS,
    PALETTES,
    QUALITATIVE_PALETTE,
    UNIFORM_COLOR_FIELD,
    palette_settings,
)
from tests.conftest import APP_SCRIPT, editor_key

#: Linear RGB as it is seen with each complete dichromacy (Machado, Oliveira &
#: Fernandes, 2009, severity 1.0).
_VISION = {
    "normal vision": np.eye(3),
    "protanopia": [
        [0.152286, 1.052583, -0.204868],
        [0.114503, 0.786281, 0.099216],
        [-0.003882, -0.048116, 1.051998],
    ],
    "deuteranopia": [
        [0.367322, 0.860646, -0.227968],
        [0.280085, 0.672501, 0.047413],
        [-0.011820, 0.042940, 0.968881],
    ],
    "tritanopia": [
        [1.255528, -0.076749, -0.178779],
        [-0.078411, 0.930809, 0.147602],
        [0.004733, 0.691367, 0.303900],
    ],
}
#: How far apart (ΔE*ab) every two colors of a set stay, however they are seen.
_APART = 15


def _rgb(color: str) -> np.ndarray:
    return np.array([int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)])


def _linear(rgb: np.ndarray) -> np.ndarray:
    return np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)


def _seen(color: str, vision: str, opacity: float = 1.0) -> str:
    """``color`` over white at ``opacity``, as ``vision`` sees it."""
    seen = np.asarray(_VISION[vision]) @ _linear(_rgb(color) * opacity + 1 - opacity)
    seen = seen.clip(0, 1)
    srgb = np.where(seen <= 0.0031308, seen * 12.92, 1.055 * seen ** (1 / 2.4) - 0.055)
    return "#" + "".join(f"{round(255 * channel):02x}" for channel in srgb)


@pytest.mark.parametrize("vision", _VISION)
@pytest.mark.parametrize(
    ("colors", "opacity"),
    [
        (COMPARISON_PALETTE, 1.0),
        (COMPARISON_PALETTE, DEFAULT_FIXATION_OPACITY),
        (QUALITATIVE_PALETTE, 1.0),
        *(
            (list(PALETTES[name]["saccade_type_colors"].values()), 1.0)
            for name in (DEFAULT_PALETTE, "High contrast")
        ),
    ],
    ids=["compare", "compare markers", "chart series", "default", "high contrast"],
)
def test_no_two_default_colors_look_alike(colors, opacity, vision):
    labs = {color: plots._color_lab(_seen(color, vision, opacity)) for color in colors}
    alike = {
        pair: round(gap, 1)
        for pair in itertools.combinations(colors, 2)
        if (gap := math.dist(labs[pair[0]], labs[pair[1]])) < _APART
    }
    assert not alike


def test_high_contrast_colors_read_on_white():
    palette = PALETTES["High contrast"]
    colors = [
        *palette["saccade_type_colors"].values(),
        *(palette[k] for k in ("fixation_color", "saccade_color", "word_label_color")),
    ]
    for color in colors:
        luminance = _linear(_rgb(color)) @ [0.2126, 0.7152, 0.0722]
        assert 1.05 / (luminance + 0.05) >= 4.5, color


def _fig(normalized_words_df, normalized_fixations_df, **kwargs):
    """One trial's static figure with the app's defaults, plus ``kwargs``.

    Goes through ``plot_scanpath`` rather than the raw builder so these also
    exercise the headless surface's defaults.
    """
    return api.plot_scanpath(
        normalized_words_df,
        normalized_fixations_df,
        canvas_size=(1000, 600),
        **kwargs,
    )


def _fixation_marker(fig):
    """The marker dict of the main fixation trace."""
    for trace in fig.data:
        if getattr(trace, "name", None) == "Fixations":
            return trace.marker
    raise AssertionError("no fixation trace in the figure")


def _lightness(name: str, vision: str) -> np.ndarray:
    """CIE L* along a color scale, as ``vision`` sees it."""
    colors = sample_colorscale(name, np.linspace(0, 1, 101).tolist())
    rgb = np.array([unlabel_rgb(color) for color in colors]) / 255
    seen = (_linear(rgb) @ np.transpose(_VISION[vision])).clip(0, 1)
    luminance = seen @ [0.2126729, 0.7151522, 0.0721750]
    return np.where(
        luminance > 0.008856, 116 * np.cbrt(luminance) - 16, 903.3 * luminance
    )


@pytest.mark.parametrize("vision", _VISION)
@pytest.mark.parametrize("name", COLORSCALES)
def test_the_menus_mark_the_scales_without_a_steady_lightness(name, vision):
    steps = np.diff(_lightness(name, vision))
    turns_back = min(steps[steps > 0].sum(), -steps[steps < 0].sum())
    assert (turns_back > 1) == (name in COLORSCALE_NOTES)


class TestUniformFixationColor:
    """Size already encodes duration, so hue is free by default."""

    def test_uniform_paints_one_flat_colour(
        self, normalized_words_df, normalized_fixations_df
    ):
        fig = _fig(
            normalized_words_df,
            normalized_fixations_df,
            color_by=UNIFORM_COLOR_FIELD,
            fixation_color="#123456",
        )
        assert _fixation_marker(fig).color == "#123456"

    def test_a_real_column_still_maps_to_hue(
        self, normalized_words_df, normalized_fixations_df
    ):
        fig = _fig(normalized_words_df, normalized_fixations_df, color_by="duration_ms")
        color = _fixation_marker(fig).color
        # A per-point array, not one colour.
        assert hasattr(color, "__len__") and not isinstance(color, str)

    def test_headless_default_is_uniform(self):
        assert api.CANONICAL_FIGURE_DEFAULTS["color_by"] == UNIFORM_COLOR_FIELD

    def test_uniform_option_leads_the_picker(self, normalized_fixations_df):
        from scanpath_studio.ui.controls import color_field_options

        assert color_field_options(normalized_fixations_df)[0] == UNIFORM_COLOR_FIELD


class TestMarkerSymbol:
    """Shape as a second channel that survives greyscale."""

    @pytest.mark.parametrize(
        "symbol", [s for s in FIXATION_SYMBOLS if s not in FIXATION_GLYPH_SYMBOLS]
    )
    def test_every_offered_symbol_reaches_the_marker(
        self, normalized_words_df, normalized_fixations_df, symbol
    ):
        fig = _fig(normalized_words_df, normalized_fixations_df, fixation_symbol=symbol)
        assert _fixation_marker(fig).symbol == symbol

    @pytest.mark.parametrize("symbol", list(FIXATION_GLYPH_SYMBOLS))
    def test_glyph_shapes_render_as_sized_text(
        self, normalized_words_df, normalized_fixations_df, symbol
    ):
        """Plotly's symbol enum has no ♥, so glyph shapes are drawn as text —
        with a per-point size array, so duration→size still holds."""
        fig = _fig(normalized_words_df, normalized_fixations_df, fixation_symbol=symbol)
        trace = next(t for t in fig.data if t.name == "Fixations")
        assert trace.mode == "text"
        assert set(trace.text) == {FIXATION_GLYPH_SYMBOLS[symbol]}
        assert len(trace.textfont.size) == len(trace.x)

    def test_a_glyph_shape_keeps_the_fixation_index_labels(
        self, normalized_words_df, normalized_fixations_df
    ):
        """One Scatter has one text field, so the indices get their own trace."""
        fig = _fig(
            normalized_words_df,
            normalized_fixations_df,
            fixation_symbol="heart",
            show_fixation_index=True,
        )
        assert any(t.name == "Fixation index" for t in fig.data)

    def test_the_animation_draws_a_glyph_trail(
        self, normalized_words_df, normalized_fixations_df
    ):
        """The replay's trail is drawn as the glyph too, frame by frame, and
        never hands Plotly a ``heart`` marker symbol it would reject."""
        fig = api.animate_scanpath(
            normalized_words_df,
            normalized_fixations_df,
            canvas_size=(1000, 600),
            fixation_symbol="heart",
        )
        symbols = {
            getattr(t.marker, "symbol", None) for t in fig.data if hasattr(t, "marker")
        }
        assert "heart" not in symbols
        trail = next(t for t in fig.data if t.name == "Scanpath A")
        assert trail.mode == "text" and set(trail.text) == {"♥"}
        assert len(trail.textfont.size) == len(trail.x)
        index = list(fig.data).index(trail)
        frame = fig.frames[-1]
        restated = frame.data[list(frame.traces).index(index)]
        assert set(restated.text) == {"♥"}
        assert all(x is not None for x in restated.x)

    def test_animation_honours_the_symbol(
        self, normalized_words_df, normalized_fixations_df
    ):
        fig = api.animate_scanpath(
            normalized_words_df,
            normalized_fixations_df,
            canvas_size=(1000, 600),
            fixation_symbol="diamond",
        )
        assert any(
            getattr(t.marker, "symbol", None) == "diamond"
            for t in fig.data
            if hasattr(t, "marker")
        )


class TestPalettes:
    """A palette is a preset over the ordinary colour keys."""

    @pytest.mark.parametrize("name", list(PALETTES))
    def test_every_palette_is_complete(self, name):
        settings = palette_settings(name)
        for key in (
            "fixation_color",
            "fixation_colorscale",
            "heatmap_colorscale",
            "saccade_color",
            "saccade_type_colors",
            "word_label_color",
            "highlight_text_color",
        ):
            assert key in settings, f"{name} is missing {key}"

    def test_settings_are_copies_not_registry_references(self):
        settings = palette_settings(DEFAULT_PALETTE)
        settings["saccade_type_colors"]["forward"] = "#000000"
        assert PALETTES[DEFAULT_PALETTE]["saccade_type_colors"]["forward"] != "#000000"

    def test_api_expands_a_palette_into_colours(
        self, normalized_words_df, normalized_fixations_df
    ):
        fig = api.plot_scanpath(
            normalized_words_df,
            normalized_fixations_df,
            canvas_size=(1000, 600),
            palette="Print / grayscale",
        )
        expected = palette_settings("Print / grayscale")["fixation_color"]
        assert _fixation_marker(fig).color == expected

    def test_an_explicit_colour_beats_the_palette(
        self, normalized_words_df, normalized_fixations_df
    ):
        fig = api.plot_scanpath(
            normalized_words_df,
            normalized_fixations_df,
            canvas_size=(1000, 600),
            palette="Print / grayscale",
            fixation_color="#ff0000",
        )
        assert _fixation_marker(fig).color == "#ff0000"

    def test_unknown_palette_raises_rather_than_silently_defaulting(
        self, normalized_words_df, normalized_fixations_df
    ):
        with pytest.raises(ValueError, match="Unknown palette"):
            api.plot_scanpath(
                normalized_words_df,
                normalized_fixations_df,
                canvas_size=(1000, 600),
                palette="Nope",
            )

    def test_greyscale_palette_is_actually_greyscale(self):
        """Every mark colour has R == G == B, so a B&W conversion loses nothing."""
        settings = palette_settings("Print / grayscale")
        colors = [
            settings["fixation_color"],
            settings["saccade_color"],
            *settings["saccade_type_colors"].values(),
        ]
        for hex_color in colors:
            r, g, b = (int(hex_color[i : i + 2], 16) for i in (1, 3, 5))
            assert r == g == b, f"{hex_color} is not a grey"

    def test_palette_maps_onto_session_keys(self):
        from scanpath_studio.figures.presets import palette_state

        state = palette_state("Default (colorblind-safe)")
        assert state["global_fixation_color"] == "#0072B2"
        assert state["global_saccade_color_regression"] == "#D55E00"
        # `other` is not user-editable, so it gets no session key.
        assert "global_saccade_color_other" not in state


class TestTheSelectorStopsClaimingAPalette:
    """A palette is one-way — it writes the ordinary colour keys and never
    reads them back — so without a derived "which palette is actually active?"
    the dropdown would keep reading *Default (colorblind-safe)* after you've
    hand-edited one of its colours. The Quick views follow the same rule."""

    @pytest.fixture
    def state(self, monkeypatch):
        """A bare dict standing in for `st.session_state`."""
        from scanpath_studio.ui import controls

        store: dict = {}
        monkeypatch.setattr(controls.st, "session_state", store)
        return store

    @pytest.mark.parametrize("name", list(PALETTES))
    def test_a_freshly_applied_palette_reports_itself(self, state, name):
        from scanpath_studio.ui.controls import _active_palette, apply_palette

        apply_palette(name)
        assert _active_palette() == name

    def test_editing_one_colour_drops_it_to_custom(self, state):
        from scanpath_studio.ui.controls import _active_palette, apply_palette

        apply_palette("Default (colorblind-safe)")
        state["global_saccade_color"] = "#123456"
        assert _active_palette() is None

    def test_editing_a_colorscale_drops_it_to_custom(self, state):
        """The colourscales are part of the palette too — this is the half of
        the question that isn't obvious from looking at the figure."""
        from scanpath_studio.ui.controls import _active_palette, apply_palette

        apply_palette("Print / grayscale")
        state["global_heatmap_colorscale"] = "Turbo"
        assert _active_palette() is None

    def test_editing_a_saccade_class_colour_drops_it_to_custom(self, state):
        from scanpath_studio.ui.controls import _active_palette, apply_palette

        apply_palette("High contrast")
        state["global_saccade_color_regression"] = "#010203"
        assert _active_palette() is None

    def test_putting_the_colour_back_restores_the_name(self, state):
        """Custom is derived, not sticky — undo your edit and the palette
        returns, so the option disappears from the list again."""
        from scanpath_studio.ui.controls import _active_palette, apply_palette

        apply_palette("Default (colorblind-safe)")
        original = state["global_saccade_color"]
        state["global_saccade_color"] = "#123456"
        assert _active_palette() is None
        state["global_saccade_color"] = original
        assert _active_palette() == "Default (colorblind-safe)"

    def test_a_lowercased_hex_still_matches(self, state):
        """`st.color_picker` hands colours back lowercase; the registry spells
        the Okabe-Ito hues in caps. Without normalizing, every palette would
        read Custom the first time its own picker was touched."""
        from scanpath_studio.ui.controls import _active_palette, apply_palette

        apply_palette("Default (colorblind-safe)")
        state["global_fixation_color"] = state["global_fixation_color"].lower()
        assert _active_palette() == "Default (colorblind-safe)"

    def test_empty_state_is_not_silently_a_palette(self, state):
        from scanpath_studio.ui.controls import _active_palette

        assert _active_palette() is None

    def test_reselecting_custom_does_not_overwrite_your_colours(self, state):
        """`Custom` names the absence of a palette. Applying it must be a no-op,
        or picking it would wipe the very colours it stands for."""
        from scanpath_studio.ui.controls import apply_palette

        apply_palette("Default (colorblind-safe)")
        state["global_saccade_color"] = "#123456"
        apply_palette(CUSTOM_PALETTE)
        assert state["global_saccade_color"] == "#123456"

    def test_custom_is_not_offered_as_a_real_palette(self):
        """It must stay out of the registry: `--palette`'s choices, the API's
        expansion and the deep link all iterate PALETTES."""
        from scanpath_studio.cli import _render_parser

        assert CUSTOM_PALETTE not in PALETTES
        assert CUSTOM_PALETTE not in _render_parser().format_help()

    def test_viz_settings_report_custom_rather_than_a_stale_name(
        self, state, normalized_words_df, normalized_fixations_df
    ):
        """The name reaches Share, the settings file and the export caption. It
        has to be derived there too, or a hand-edited figure is exported labelled
        with a palette it doesn't use. Goes through the real non-rendering reader
        (`viz_settings_from_state`) so this covers the path those surfaces use."""
        from scanpath_studio.ui.controls import apply_palette, viz_settings_from_state

        def settings():
            return viz_settings_from_state(
                normalized_fixations_df, words=normalized_words_df
            )

        apply_palette("Print / grayscale")
        assert settings()["palette"] == "Print / grayscale"
        state["global_fixation_color"] = "#ff0000"
        assert settings()["palette"] == CUSTOM_PALETTE

    @pytest.mark.timeout(120)
    def test_the_rail_selector_says_custom_after_you_edit_a_colour(self):
        """End to end through the real rail: the unit tests above pin the
        derivation, this pins that the *widget* shows it — which is the whole
        point."""
        streamlit_testing = pytest.importorskip("streamlit.testing.v1")

        at = streamlit_testing.AppTest.from_file(APP_SCRIPT)
        at.query_params["source"] = "synthetic"
        at.run(timeout=60)

        palette_descriptions = {entry["description"] for entry in PALETTES.values()}
        assert palette_descriptions.isdisjoint(c.value for c in at.caption)

        at.button(key="viz_palette_default_colorblind_safe").click().run(timeout=60)
        assert (
            at.button(key="viz_palette_default_colorblind_safe").proto.type == "primary"
        )
        assert "viz_palette_custom" not in {button.key for button in at.button}

        # Hand-edit one of the palette's colours, exactly as the colour picker
        # in the Saccades popover would.
        at.session_state["global_saccade_color"] = "#123456"
        at.run(timeout=60)
        assert at.button(key="viz_palette_custom").proto.type == "primary"
        assert (
            at.button(key="viz_palette_default_colorblind_safe").proto.type
            == "secondary"
        )
        assert not any("Your own colours" in c.value for c in at.caption)

    @pytest.mark.parametrize(
        ("saved", "expect_skipped"),
        [
            (CUSTOM_PALETTE, False),
            ("Default (colorblind-safe)", False),
            ("Nope", True),
        ],
    )
    def test_restoring_a_custom_config_is_not_reported_as_skipped(
        self, monkeypatch, saved, expect_skipped
    ):
        """A config saved from hand-edited colours round-trips through the
        explicit colour keys, so its `Custom` is a valid value — flagging it as
        an unknown palette would warn the user about their own good file. A
        genuinely bad name must still be flagged."""
        import pandas as pd

        from scanpath_studio.ui import url_state

        monkeypatch.setattr(url_state.st, "session_state", {})
        monkeypatch.setattr(url_state.st, "toast", lambda *a, **k: None)
        _, skipped = url_state._restore_plot_config(
            {"coloring": {"palette": saved}}, pd.DataFrame(), pd.DataFrame()
        )
        assert ("palette" in skipped) is expect_skipped


class TestSaccadeDirectionMode:
    """Forward vs. regression, between Uniform and the five-way split."""

    def _saccade_legend(self, fig):
        return {
            t.name
            for t in fig.data
            if getattr(t, "legendgroup", None) == "saccade_type"
        }

    def test_two_way_draws_two_buckets_not_five(
        self, normalized_words_df, normalized_fixations_df
    ):
        fig = _fig(
            normalized_words_df,
            normalized_fixations_df,
            saccade_color_mode="Forward / regression",
        )
        names = self._saccade_legend(fig)
        assert names <= {"Forward", "Regression", "Off the text"}
        assert "Skip" not in names and "Return sweep" not in names

    def test_by_type_still_splits_five_ways(
        self, normalized_words_df, normalized_fixations_df
    ):
        fig = _fig(
            normalized_words_df, normalized_fixations_df, saccade_color_mode="By type"
        )
        names = self._saccade_legend(fig)
        assert names <= {
            "Forward",
            "Skip",
            "Refixation",
            "Return sweep",
            "Regression",
            "Off the text",
        }

    def test_uniform_draws_a_single_trace(
        self, normalized_words_df, normalized_fixations_df
    ):
        fig = _fig(
            normalized_words_df, normalized_fixations_df, saccade_color_mode="One color"
        )
        assert not self._saccade_legend(fig)
        assert sum(1 for t in fig.data if getattr(t, "name", "") == "saccades") == 1

    def test_folding_preserves_every_saccade(
        self, normalized_words_df, normalized_fixations_df
    ):
        """The two-way split must not drop segments the five-way one drew."""

        def points(mode):
            fig = _fig(
                normalized_words_df,
                normalized_fixations_df,
                saccade_color_mode=mode,
            )
            return sum(
                len(t.x)
                for t in fig.data
                if getattr(t, "legendgroup", None) == "saccade_type"
            )

        assert points("Forward / regression") == points("By type")


class TestDeepLinkAndCli:
    def test_palette_url_param_expands_to_colours(self):
        from scanpath_studio.figures.presets import palette_state
        from scanpath_studio.figures.settings_kinds import LINK_PARAMS

        for key in ("palette", "fixation_color", "fixation_symbol"):
            assert key in LINK_PARAMS, f"{key} is not deep-linkable"
        assert palette_state("High contrast")["global_saccade_color"] == "#cc0000"

    def test_cli_exposes_the_new_flags(self):
        from scanpath_studio.cli import _render_parser

        help_text = _render_parser().format_help()
        for flag in (
            "--palette",
            "--fixation-color",
            "--fixation-symbol",
            "--saccade-color-by-direction",
        ):
            assert flag in help_text, f"{flag} missing from the CLI"

    def test_default_palette_is_registered(self):
        assert DEFAULT_PALETTE in PALETTES


class TestALayerSwitchFlippedAfterAPreset:
    """The rail's layer switches are on screen whenever a design is picked, so
    the browser takes a preset's plain write to them. Held the way a closed
    popover's widget is, the user's first flip of one would read as the
    browser's stale echo and be undone, on that flip and every one after it."""

    @pytest.mark.timeout(180)
    def test_the_first_flip_after_a_preset_holds(self):
        streamlit_testing = pytest.importorskip("streamlit.testing.v1")

        at = streamlit_testing.AppTest.from_file(APP_SCRIPT, default_timeout=120)
        at.run()
        assert not at.exception
        at.button(key="viz_view_heatmap").click().run()
        assert at.session_state["global_show_saccades"] is False
        assert at.session_state["global_show_fixations"] is False

        for key in ("global_show_saccades", "global_show_fixations"):
            at.toggle(key=editor_key(at, key)).set_value(True).run()
            assert not at.exception
            assert at.session_state[key] is True, key
        at.run()
        assert at.session_state["global_show_saccades"] is True
        assert at.session_state["global_show_fixations"] is True
        at.toggle(key=editor_key(at, "global_show_saccades")).set_value(False).run()
        assert at.session_state["global_show_saccades"] is False

    def test_repeated_preset_changes_reuse_the_same_layer_switches(self):
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_file(APP_SCRIPT, default_timeout=90)
        at.session_state["data_source_choice"] = "Synthetic test trial"
        at.run()

        def cycle():
            ids = set()
            for view in ("heatmap", "scanpath"):
                at.button(key=f"viz_view_{view}").click().run()
                assert not at.exception
                for key in (
                    "global_show_fixations",
                    "global_show_heatmap",
                    "global_show_saccades",
                ):
                    ids.add(at.toggle(key=editor_key(at, key)).id)
            return ids

        warm = cycle()
        assert len(warm) == 6
        assert cycle() == warm
        assert cycle() == warm
