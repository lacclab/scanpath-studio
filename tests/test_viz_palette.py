"""Marker shape, uniform fixation colour, selectable palettes, and the two-way
saccade split.

Each has to hold on all four surfaces (UI state → figure, deep link, CLI,
headless API), so these check the figure output and the plumbing rather than the
widgets.
"""

from __future__ import annotations

import pytest

from scanpath_studio import api
from scanpath_studio.constants import (
    CUSTOM_PALETTE,
    DEFAULT_PALETTE,
    FIXATION_GLYPH_SYMBOLS,
    FIXATION_SYMBOLS,
    PALETTES,
    UNIFORM_COLOR_FIELD,
    palette_settings,
)
from tests.conftest import APP_SCRIPT, editor_key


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
        from scanpath_studio.controls import color_field_options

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
            show_order=True,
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
            "saccade_class_colors",
            "word_label_color",
            "highlight_text_color",
        ):
            assert key in settings, f"{name} is missing {key}"

    def test_settings_are_copies_not_registry_references(self):
        settings = palette_settings(DEFAULT_PALETTE)
        settings["saccade_class_colors"]["forward"] = "#000000"
        assert PALETTES[DEFAULT_PALETTE]["saccade_class_colors"]["forward"] != "#000000"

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
            *settings["saccade_class_colors"].values(),
        ]
        for hex_color in colors:
            r, g, b = (int(hex_color[i : i + 2], 16) for i in (1, 3, 5))
            assert r == g == b, f"{hex_color} is not a grey"

    def test_palette_maps_onto_session_keys(self):
        from scanpath_studio.presets import palette_state

        state = palette_state("Default (colorblind-safe)")
        assert state["global_fixation_color"] == "#0072B2"
        assert state["global_saccade_class_color_regression"] == "#D55E00"
        # `other` is not user-editable, so it gets no session key.
        assert "global_saccade_class_color_other" not in state


class TestTheSelectorStopsClaimingAPalette:
    """A palette is one-way — it writes the ordinary colour keys and never
    reads them back — so without a derived "which palette is actually active?"
    the dropdown would keep reading *Default (colorblind-safe)* after you've
    hand-edited one of its colours. The Quick views follow the same rule."""

    @pytest.fixture
    def state(self, monkeypatch):
        """A bare dict standing in for `st.session_state`."""
        from scanpath_studio import controls

        store: dict = {}
        monkeypatch.setattr(controls.st, "session_state", store)
        return store

    @pytest.mark.parametrize("name", list(PALETTES))
    def test_a_freshly_applied_palette_reports_itself(self, state, name):
        from scanpath_studio.controls import _active_palette, apply_palette

        apply_palette(name)
        assert _active_palette() == name

    def test_editing_one_colour_drops_it_to_custom(self, state):
        from scanpath_studio.controls import _active_palette, apply_palette

        apply_palette("Default (colorblind-safe)")
        state["global_saccade_color"] = "#123456"
        assert _active_palette() is None

    def test_editing_a_colorscale_drops_it_to_custom(self, state):
        """The colourscales are part of the palette too — this is the half of
        the question that isn't obvious from looking at the figure."""
        from scanpath_studio.controls import _active_palette, apply_palette

        apply_palette("Print / grayscale")
        state["global_heatmap_colorscale"] = "Turbo"
        assert _active_palette() is None

    def test_editing_a_saccade_class_colour_drops_it_to_custom(self, state):
        from scanpath_studio.controls import _active_palette, apply_palette

        apply_palette("High contrast")
        state["global_saccade_class_color_regression"] = "#010203"
        assert _active_palette() is None

    def test_putting_the_colour_back_restores_the_name(self, state):
        """Custom is derived, not sticky — undo your edit and the palette
        returns, so the option disappears from the list again."""
        from scanpath_studio.controls import _active_palette, apply_palette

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
        from scanpath_studio.controls import _active_palette, apply_palette

        apply_palette("Default (colorblind-safe)")
        state["global_fixation_color"] = state["global_fixation_color"].lower()
        assert _active_palette() == "Default (colorblind-safe)"

    def test_empty_state_is_not_silently_a_palette(self, state):
        from scanpath_studio.controls import _active_palette

        assert _active_palette() is None

    def test_reselecting_custom_does_not_overwrite_your_colours(self, state):
        """`Custom` names the absence of a palette. Applying it must be a no-op,
        or picking it would wipe the very colours it stands for."""
        from scanpath_studio.controls import apply_palette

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
        from scanpath_studio.controls import apply_palette, viz_settings_from_state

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

        from scanpath_studio import url_state

        monkeypatch.setattr(url_state.st, "session_state", {})
        monkeypatch.setattr(url_state.st, "toast", lambda *a, **k: None)
        _, skipped = url_state._restore_plot_config(
            {"coloring": {"palette": saved}}, pd.DataFrame(), pd.DataFrame()
        )
        assert ("palette" in skipped) is expect_skipped


class TestAPaletteSurvivesAClosedPopover:
    """A colour picker inside a rail popover that has been opened once keeps
    echoing the colour it last showed, on every rerun, even after a palette
    wrote a new one while the popover was closed. Unless that echo is
    discarded, the palette holds for one run and then snaps back, and the box
    reads Custom."""

    @pytest.fixture
    def state(self, monkeypatch):
        from scanpath_studio import controls

        store: dict = {}
        monkeypatch.setattr(controls.st, "session_state", store)
        return store

    @staticmethod
    def _run(state, echo=None):
        """One rerun: the browser's widget values land, then the script starts."""
        from scanpath_studio.controls import reassert_pending_writes

        state.update(echo or {})
        reassert_pending_writes()

    def test_a_stale_echo_does_not_undo_the_palette(self, state):
        from scanpath_studio.controls import _active_palette, apply_palette

        apply_palette("Print / grayscale")
        grey = state["global_fixation_color"]
        self._run(state)
        self._run(state)
        apply_palette("High contrast")  # the callback run
        self._run(state)
        for _ in range(4):  # the browser keeps sending greyscale's colour
            self._run(state, {"global_fixation_color": grey.lower()})
            assert _active_palette() == "High contrast"

    def test_a_hand_picked_colour_still_wins(self, state):
        from scanpath_studio.controls import _active_palette, apply_palette

        apply_palette("Print / grayscale")
        grey = state["global_fixation_color"]
        apply_palette("High contrast")
        self._run(state)
        self._run(state, {"global_fixation_color": grey})  # stale echo
        self._run(state, {"global_fixation_color": "#ff0000"})  # the user's pick
        assert state["global_fixation_color"] == "#ff0000"
        assert _active_palette() is None
        self._run(state, {"global_fixation_color": "#ff0000"})
        assert state["global_fixation_color"] == "#ff0000"

    def test_the_write_lets_go_once_the_browser_has_it(self, state):
        from scanpath_studio.controls import _PENDING_WRITES_KEY, apply_palette

        apply_palette("High contrast")
        self._run(state)
        self._run(state)  # nothing stale: the value read back is the write
        assert _PENDING_WRITES_KEY not in state

    def test_the_first_pick_after_the_palette_is_the_users(self, state):
        """The echo is the colour the browser sent with the click, so the first
        rerun bringing a different one is a pick the user made in the picker
        once it showed the palette's colour, and it stands."""
        from scanpath_studio.controls import apply_palette

        state["global_fixation_color"] = "#111111"  # what the browser sent
        apply_palette("High contrast")  # the callback run
        self._run(state)
        self._run(state, {"global_fixation_color": "#ff0000"})  # the user's pick
        assert state["global_fixation_color"] == "#ff0000"
        self._run(state, {"global_fixation_color": "#ff0000"})
        assert state["global_fixation_color"] == "#ff0000"

    def test_a_second_write_in_one_callback_keeps_the_first_ones_echo(self, state):
        """An Essentials view applies its design, then the palette, in one
        callback: the browser's echo is still the colour from before both."""
        from scanpath_studio.controls import write_through

        state["global_fixation_color"] = "#111111"
        write_through("global_fixation_color", "#222222")
        write_through("global_fixation_color", "#333333")
        self._run(state)
        for _ in range(3):
            self._run(state, {"global_fixation_color": "#111111"})
            assert state["global_fixation_color"] == "#333333"

    def test_a_key_cleared_before_the_write_learns_its_echo(self, state):
        """A key the callback cleared first (a design's reset does) has no
        value to record, so the first one sent after the write is the echo."""
        from scanpath_studio.controls import write_through

        write_through("global_text_color", "#222222")
        self._run(state)
        for _ in range(3):
            self._run(state, {"global_text_color": "#999999"})
            assert state["global_text_color"] == "#222222"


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
        from scanpath_studio.presets import palette_state
        from scanpath_studio.url_state import _URL_PRESETS

        for key in ("palette", "fixation_color", "fixation_symbol"):
            assert key in _URL_PRESETS, f"{key} is not deep-linkable"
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


class TestADesignPresetSurvivesAClosedPopover:
    """The same stale echo, for the design presets: Illustration writes
    popover widgets (Saccades ▾ Shape, Fixations ▾ Snap, opacity); a stale echo
    of the old value must not undo them, and the dataset-seeded keys are not
    held."""

    @pytest.fixture
    def state(self, monkeypatch):
        from scanpath_studio import controls

        store: dict = {}
        monkeypatch.setattr(controls.st, "session_state", store)
        monkeypatch.setattr(controls.st, "query_params", {})
        return store

    def test_a_stale_echo_does_not_undo_the_preset(self, state):
        from scanpath_studio.controls import (
            _PENDING_WRITES_KEY,
            _apply_view_preset,
            reassert_pending_writes,
        )

        state["global_saccade_render_mode"] = "Straight"
        state["global_canvas_width"] = 1234
        _apply_view_preset("illustration")
        assert state["global_saccade_render_mode"] == "Arc"
        assert "global_canvas_width" not in state.get(_PENDING_WRITES_KEY, {})
        reassert_pending_writes()  # the callback run
        for _ in range(3):  # the opened popover keeps echoing "Straight"
            state["global_saccade_render_mode"] = "Straight"
            reassert_pending_writes()
            assert state["global_saccade_render_mode"] == "Arc"


def _design_keys_outside_popovers(at) -> set[str]:
    """The plot-setting widget keys the last run drew outside every popover."""
    from scanpath_studio import presets

    found: set[str] = set()

    def walk(node, in_popover: bool) -> None:
        proto = getattr(node, "proto", None)
        if (
            getattr(getattr(proto, "DESCRIPTOR", None), "name", None) == "Block"
            and proto.WhichOneof("type") == "popover"
        ):
            in_popover = True
        key = getattr(node, "key", None)
        if (
            key
            and not in_popover
            and (presets.is_design_key(key) or key == "single_animate")
        ):
            found.add(key)
        for child in getattr(node, "children", {}).values():
            walk(child, in_popover)

    walk(at._tree, False)
    return found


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
        assert at.session_state["global_show_fix"] is False
        pending = (
            at.session_state["_pending_widget_writes"]
            if "_pending_widget_writes" in at.session_state
            else {}
        )
        assert "global_show_saccades" not in pending
        assert "global_show_fix" not in pending

        for key in ("global_show_saccades", "global_show_fix"):
            at.toggle(key=editor_key(at, key)).set_value(True).run()
            assert not at.exception
            assert at.session_state[key] is True, key
        at.run()
        assert at.session_state["global_show_saccades"] is True
        assert at.session_state["global_show_fix"] is True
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
                    "global_show_fix",
                    "global_show_heatmap",
                    "global_show_saccades",
                ):
                    ids.add(at.toggle(key=editor_key(at, key)).id)
            return ids

        warm = cycle()
        assert len(warm) == 6
        assert cycle() == warm
        assert cycle() == warm

    @pytest.mark.timeout(240)
    def test_the_mounted_keys_are_the_ones_drawn_outside_a_popover(self):
        """`controls._MOUNTED_VIEW_KEYS` is what `_hold_view_writes` leaves
        unheld, so it must be exactly the plot settings drawn outside every
        popover, in each of the rail's modes."""
        from scanpath_studio import controls

        streamlit_testing = pytest.importorskip("streamlit.testing.v1")

        at = streamlit_testing.AppTest.from_file(APP_SCRIPT, default_timeout=120)
        at.run()
        drawn = _design_keys_outside_popovers(at)
        at.toggle(key="single_compare_toggle").set_value(True).run()
        drawn |= _design_keys_outside_popovers(at)
        at.toggle(key="single_compare_toggle").set_value(False).run()
        at.toggle(key="single_animate").set_value(True).run()
        drawn |= _design_keys_outside_popovers(at)
        assert not at.exception
        assert drawn == controls._MOUNTED_VIEW_KEYS, (
            f"drawn outside a popover but not listed: "
            f"{sorted(drawn - controls._MOUNTED_VIEW_KEYS)}; listed but not "
            f"drawn: {sorted(controls._MOUNTED_VIEW_KEYS - drawn)}"
        )

    @pytest.mark.timeout(240)
    def test_no_widget_draws_a_key_listed_as_undrawn(self):
        """`controls._UNDRAWN_VIEW_KEYS` are written plainly, never held, which
        is right only while no widget in any view sends one of them back."""
        from scanpath_studio import controls
        from scanpath_studio.constants import _VIEW_CORPUS, _VIEW_DATA
        from tests.conftest import pin_view

        streamlit_testing = pytest.importorskip("streamlit.testing.v1")

        def keys(node) -> set[str]:
            key = getattr(node, "key", None)
            found = {key} if isinstance(key, str) else set()
            for child in getattr(node, "children", {}).values():
                found |= keys(child)
            return found

        at = streamlit_testing.AppTest.from_file(APP_SCRIPT, default_timeout=120)
        at.run()
        drawn = keys(at._tree)
        for toggle in ("single_compare_toggle", "single_animate"):
            at.toggle(key=toggle).set_value(True).run()
            drawn |= keys(at._tree)
            at.toggle(key=toggle).set_value(False).run()
        for view in (_VIEW_CORPUS, _VIEW_DATA):
            pin_view(at, view)
            at.run()
            drawn |= keys(at._tree)
        assert not at.exception
        assert not drawn & controls._UNDRAWN_VIEW_KEYS, (
            f"a widget draws these: {sorted(drawn & controls._UNDRAWN_VIEW_KEYS)}"
        )
