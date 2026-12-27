"""The layer menus keep common controls visible and group the detailed settings."""

from __future__ import annotations

from plotly.colors import get_colorscale
from streamlit.testing.v1 import AppTest

from scanpath_studio.figures.code_snippet import SNIPPET_STATE_KEY
from scanpath_studio.figures.figure_style import (
    COLORSCALE_NOTES,
    CUSTOM_PALETTE,
    DEFAULT_PALETTE,
    palette_settings,
)
from scanpath_studio.figures.plots import _colorscale_as_drawn
from scanpath_studio.ui import tabs
from tests.conftest import APP_SCRIPT, editor_key, editor_owners


def _app(source: str = "synthetic", *, menus=()):
    app = AppTest.from_file(APP_SCRIPT, default_timeout=60)
    app.query_params.update({"ui": "full", "source": source})
    for menu in menus:
        app.session_state[f"plot_menu_{menu}"] = True
    return app.run()


def _menu(app, layer):
    return next(m for m in app.get("popover") if m.key == f"plot_menu_{layer}")


def _previews(app, layer):
    return [
        item.value for item in _menu(app, layer).html if "linear-gradient" in item.value
    ]


def _drawn_settings(app, layer) -> set[str]:
    """The settings whose controls one menu draws this run."""
    owners = editor_owners(app)
    menu = _menu(app, layer)
    return {
        owners.get(w.key, w.key)
        for w in (*menu.slider, *menu.checkbox, *menu.selectbox, *menu.color_picker)
    }


def _editor_keys(app, model_key: str) -> set[str]:
    return {key for key, owner in editor_owners(app).items() if owner == model_key}


def test_full_mode_draws_a_closed_menus_first_rows_so_it_opens_complete():
    """A menu opens with its first rows drawn, not filled in a rerun later.

    Its collapsed detail sections fill with the rerun opening it starts, so a
    closed menu leaves them out. Opening and closing must not re-key a
    widget, or an edit made just after opening would land on one the next run
    replaces.
    """
    app = _app()
    for layer in ("fix", "sac", "stim", "heatmap", "rawgaze", "boxes"):
        menu = _menu(app, layer)
        assert any((menu.slider, menu.checkbox, menu.selectbox, menu.color_picker))
    closed = _drawn_settings(app, "fix")
    assert "global_marker_size_range" in closed
    assert "global_fixation_symbol" not in closed  # Marker appearance

    app.session_state["plot_menu_fix"] = True
    app.run()
    assert {"global_fixation_symbol", "global_show_fixation_colorbar"} <= (
        _drawn_settings(app, "fix")
    )
    size_keys = _editor_keys(app, "global_marker_size_range")
    app.session_state["plot_menu_fix"] = False
    app.run()
    assert _editor_keys(app, "global_marker_size_range") == size_keys

    def highlight_key():
        return next(
            w.key
            for w in _menu(app, "stim").checkbox
            if w.key.startswith("_highlight_span_on__w")
        )

    app.session_state["plot_menu_stim"] = True
    app.run()
    original = highlight_key()
    app.session_state["plot_menu_stim"] = False
    app.run()
    assert not any(
        w.key.startswith("_highlight_span_on__w") for w in _menu(app, "stim").checkbox
    )
    app.session_state["plot_menu_stim"] = True
    app.run()
    assert highlight_key() == original
    assert not app.exception


def test_a_detail_section_left_expanded_is_drawn_while_its_menu_is_closed():
    """Reopening the menu shows the section still expanded, rows in place."""
    app = _app()
    app.session_state["plot_detail_fix_marker"] = True
    app.run()
    assert "global_fixation_symbol" in _drawn_settings(app, "fix")
    assert "global_show_fixation_colorbar" not in _drawn_settings(app, "fix")
    assert not app.exception


def test_essentials_builds_a_layer_menu_only_while_it_is_open():
    """Essentials hides the editor, so its closed menus cost nothing to draw."""
    app = AppTest.from_file(APP_SCRIPT, default_timeout=60)
    app.query_params.update({"ui": "essentials", "source": "synthetic"})
    app.run()
    for layer in ("fix", "sac", "stim", "heatmap", "rawgaze", "boxes"):
        menu = _menu(app, layer)
        assert not any((menu.slider, menu.checkbox, menu.selectbox, menu.color_picker))
    app.session_state["plot_menu_stim"] = True
    app.run()
    assert _menu(app, "stim").checkbox
    assert not app.exception


def test_uploaded_stimulus_survives_closing_the_menu_until_removed():
    """Essentials draws a closed menu's rows only while it holds a file."""
    from base64 import b64decode

    app = AppTest.from_file(APP_SCRIPT, default_timeout=60)
    app.query_params.update({"ui": "essentials", "source": "synthetic"})
    app.session_state["plot_menu_stim"] = True
    app.run()
    key = "global_stimulus_image_upload"
    image = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jFOQAAAAASUVORK5CYII="
    app.file_uploader(key=key).upload("page.png", b64decode(image), "image/png").run()
    app.checkbox(key=editor_key(app, "global_show_stimulus_image")).check().run()
    for opened in (False, True):
        app.session_state["plot_menu_stim"] = opened
        app.run()
        assert (
            app.session_state["_stimulus_image_upload_uri"]
            == f"data:image/png;base64,{image}"
        )
        assert app.file_uploader(key=key).value.name == "page.png"
        assert app.session_state["global_show_stimulus_image"]
    app.file_uploader(key=key).clear().run()
    assert app.session_state["_stimulus_image_upload_uri"] is None
    assert not app.exception


def test_each_layer_exposes_its_common_controls_before_the_details():
    app = _app(menus=("fix", "sac", "stim", "heatmap", "rawgaze", "boxes"))
    assert not app.exception
    owners = editor_owners(app)
    menus = {menu.key: menu for menu in app.get("popover")}
    for layer, common, details in (
        (
            "fix",
            (
                "global_color_by",
                "global_marker_size_range",
                "global_show_fixation_index",
            ),
            (
                "plot_detail_fix_marker",
                "plot_detail_fix_duration",
                "plot_detail_fix_colors",
                "plot_detail_fix_position",
            ),
        ),
        (
            "sac",
            ("global_saccade_width", "global_show_saccade_arrows"),
            ("plot_detail_sac_line",),
        ),
        (
            "stim",
            ("global_show_text", "global_redact_text"),
            (
                "plot_detail_stim_text",
                "plot_detail_stim_highlight",
                "plot_detail_stim_image",
            ),
        ),
        (
            "heatmap",
            ("global_heatmap_metric", "global_heatmap_style", "global_heatmap_opacity"),
            ("plot_detail_heat_scale", "plot_detail_heat_bar"),
        ),
        (
            "rawgaze",
            ("global_raw_gaze_marker_size", "global_raw_gaze_opacity"),
            ("plot_detail_raw_color", "plot_detail_raw_bar"),
        ),
        ("boxes", ("global_word_box_color", "global_word_box_fill_color"), ()),
    ):
        menu = menus[f"plot_menu_{layer}"]
        sections = list(menu.expander)
        assert tuple(section.key for section in sections) == details
        controls = {owners.get(element.key, element.key) for element in menu}
        nested = {
            owners.get(element.key, element.key)
            for section in sections
            for element in section
        }
        assert set(common) <= controls - nested


def test_undo_restores_marker_shape_inside_its_disclosure():
    app = _app(menus=("fix",))
    shape = "global_fixation_symbol"
    app.selectbox(key=editor_key(app, shape)).set_value("diamond").run()
    assert app.session_state[shape] == "diamond"
    app.button(key="viz_undo").click().run()
    assert app.selectbox(key=editor_key(app, shape)).value == "circle"
    app.button(key="viz_redo").click().run()
    assert app.selectbox(key=editor_key(app, shape)).value == "diamond"
    assert not app.exception


def test_saccade_style_previews_keep_the_same_choices_for_both_readings():
    app = _app("demo", menus=("sac",))
    style = app.selectbox(key=editor_key(app, "global_saccade_style"))
    previews = style.options
    assert previews == ["━━━━ Solid", "━ ━ ━ Dashed", "······ Dotted", "━·━·━ Dash-dot"]
    style.set_value("Dotted").run()
    assert app.session_state["global_saccade_style"] == "Dotted"
    app.toggle(key=editor_key(app, "single_compare_toggle")).set_value(True).run()
    for idx in (0, 1):
        assert (
            app.selectbox(key=editor_key(app, f"cmp{idx}_saccade_style")).options
            == previews
        )
    app.selectbox(key=editor_key(app, "cmp1_saccade_style")).set_value("Dash-dot").run()
    assert app.session_state["cmp1_saccade_style"] == "Dash-dot"
    assert not app.exception


def test_only_active_color_scales_show_their_plotly_stops():
    app = _app("demo", menus=("fix", "heatmap"))
    assert _previews(app, "fix") == _previews(app, "heatmap") == []
    app.selectbox(key=editor_key(app, "global_color_by")).set_value("duration_ms").run()
    app.toggle(key=editor_key(app, "global_show_heatmap")).set_value(True).run()
    next(s for s in _menu(app, "fix").selectbox if s.label == "Colorscale").set_value(
        "Viridis"
    ).run()
    assert len(_previews(app, "fix")) == len(_previews(app, "heatmap")) == 1
    fixation_scale = _previews(app, "fix")[0]
    assert "Viridis color scale, low to high" in fixation_scale
    for position, color in get_colorscale("Viridis"):
        assert f"{color} {position * 100:g}%" in fixation_scale
    assert app.session_state["global_palette"] == CUSTOM_PALETTE
    assert (
        app.session_state[SNIPPET_STATE_KEY].settings["fixation_colorscale"]
        == "Viridis"
    )

    app.selectbox(key=editor_key(app, "global_color_by")).set_value("line").run()
    assert _previews(app, "fix") == []
    assert not app.exception


def test_compare_heatmap_scales_inherit_the_palette_until_a_reading_gets_its_own():
    app = _app("demo", menus=("heatmap",))
    app.button(key="viz_view_heatmap").click().run()
    app.toggle(key=editor_key(app, "single_compare_toggle")).set_value(True).run()
    assert app.button(key="viz_view_heatmap").proto.type == "primary"
    assert "cmp0_heatmap_colorscale" not in app.session_state
    assert "cmp1_heatmap_colorscale" not in app.session_state

    def b_picker():
        return next(
            s for s in _menu(app, "heatmap").selectbox if "Scanpath B" in s.label
        )

    b_picker().set_value("Plasma").run()
    both_scales = _previews(app, "heatmap")
    assert len(both_scales) == 2
    assert "Blues color scale" in both_scales[0]
    assert "Plasma color scale" in both_scales[1]
    assert app.button(key="viz_view_custom").proto.type == "primary"
    assert app.session_state["global_palette"] == DEFAULT_PALETTE
    assert "cmp0_heatmap_colorscale" not in app.session_state
    assert (
        app.session_state[SNIPPET_STATE_KEY].settings["style_b"]["heatmap_colorscale"]
        == "Plasma"
    )
    b_picker().set_value("Blues").run()
    assert app.session_state["cmp1_heatmap_colorscale"] == ""
    assert (
        not app.session_state[SNIPPET_STATE_KEY]
        .settings["style_b"]
        .get("heatmap_colorscale")
    )
    app.button(key="viz_palette_high_contrast").click().run()
    inherited = palette_settings("High contrast")["heatmap_colorscale"]
    assert all(
        f"{inherited} color scale" in scale for scale in _previews(app, "heatmap")
    )
    assert not app.exception


def test_a_color_scale_that_does_not_suit_amounts_is_marked_in_the_menu():
    app = _app("demo")
    app.button(key="viz_view_heatmap").click().run()
    app.selectbox(key="plot_setting_finder").set_value(
        "Heatmap measure, colors and opacity"
    ).run()

    def picker():
        return next(s for s in _menu(app, "heatmap").selectbox if s.label == "Colors")

    def cautions():
        return [c.value for c in _menu(app, "heatmap").caption if "warning" in c.value]

    marked = [option for option in picker().options if "(" in option]
    assert marked == ["Turbo (rainbow)", "RdBu (two-sided)", "Spectral (rainbow)"]
    assert cautions() == []
    picker().set_value("Turbo").run()
    assert app.session_state["global_heatmap_colorscale"] == "Turbo"
    assert len(cautions()) == 1
    assert COLORSCALE_NOTES["Turbo"][1] in cautions()[0]
    picker().set_value("Viridis").run()
    assert cautions() == []
    assert not app.exception


def test_heatmap_scale_updates_the_palette_view_and_figure_in_one_rerun(monkeypatch):
    figures = []
    render_chart = tabs.render_true_scale_chart

    def capture_chart(fig, **kwargs):
        figures.append(fig)
        return render_chart(fig, **kwargs)

    monkeypatch.setattr(tabs, "render_true_scale_chart", capture_chart)
    app = _app("demo")
    app.button(key="viz_view_heatmap").click().run()
    app.selectbox(key="plot_setting_finder").set_value(
        "Heatmap measure, colors and opacity"
    ).run()
    assert app.session_state["plot_menu_heatmap"]

    def picker():
        return next(s for s in _menu(app, "heatmap").selectbox if s.label == "Colors")

    def check(scale, palette, view):
        assert picker().value == scale
        assert app.session_state["global_palette"] == palette
        assert app.button(key=f"viz_view_{view}").proto.type == "primary"
        assert (
            app.session_state[SNIPPET_STATE_KEY].settings["heatmap_colorscale"] == scale
        )
        colorbar = next(t for t in figures[-1].data if t.name == "heatmap colorbar")
        # The bar shows the scale through the heatmap's opacity.
        assert [color for _, color in colorbar.marker.colorscale] == [
            color for _, color in _colorscale_as_drawn(scale, 0.5, "#ffffff")
        ]
        assert not app.exception

    picker().set_value("Hot").run()
    check("Hot", CUSTOM_PALETTE, "custom")
    app.button(key="viz_undo").click().run()
    check("Blues", DEFAULT_PALETTE, "heatmap")
    app.button(key="viz_redo").click().run()
    check("Hot", CUSTOM_PALETTE, "custom")
    app.button(key="viz_palette_high_contrast").click().run()
    check(
        palette_settings("High contrast")["heatmap_colorscale"],
        "High contrast",
        "custom",
    )
    picker().set_value("Hot").run()
    check("Hot", CUSTOM_PALETTE, "custom")
