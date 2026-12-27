"""The primary figure controls and their detailed settings edit the same figure."""

from __future__ import annotations

from streamlit.testing.v1 import AppTest

from scanpath_studio.figures.code_snippet import SNIPPET_STATE_KEY
from scanpath_studio.shared.constants import VIEW_CORPUS
from tests.conftest import APP_SCRIPT, editor_key, pin_view, widget_named


def _details(at, label):
    return next(panel for panel in at.expander if panel.label == label)


def test_choose_axis_fields_and_restore_grid_spacing():
    at = AppTest.from_file(APP_SCRIPT, default_timeout=60)
    at.session_state["plot_menu_grid"] = True
    at.run()
    widget_named(at.checkbox, "Show coordinate grid").check().run()
    grid = _details(at, "Grid spacing and labels")
    widget_named(grid.checkbox, "Set spacing automatically").uncheck().run()
    widget_named(at.number_input, "Distance between grid lines (px)").set_value(
        180.0
    ).run()

    widget_named(at.slider, "Grid label size (px)").set_value(24).run()
    assert widget_named(at.number_input, "Grid label size (px)").value == 24
    widget_named(at.number_input, "Grid label size (px)").set_value(18).run()
    assert widget_named(at.slider, "Grid label size (px)").value == 18
    widget_named(at.slider, "Grid label size (px)").set_value(21)
    widget_named(at.number_input, "Grid label size (px)").set_value(31).run()
    assert (
        at.session_state[SNIPPET_STATE_KEY].settings["coordinate_grid_font_size"] == 31
    )

    fields = _details(at, "Choose axis fields")
    fields.selectbox(key=editor_key(at, "global_x_field")).set_value(
        "duration_ms"
    ).run()
    assert not at.exception
    assert at.selectbox(key="_plot_axis_preset").value is None
    assert at.session_state[SNIPPET_STATE_KEY].settings["x_field"] == "duration_ms"
    assert widget_named(at.number_input, "Distance between grid lines (px)").disabled

    at.selectbox(key="_plot_axis_preset").set_value("Screen X and Y").run()
    spacing = widget_named(at.number_input, "Distance between grid lines (px)")
    assert not spacing.disabled and spacing.value == 180.0


def test_title_and_legend_keep_their_styles_while_hidden():
    at = AppTest.from_file(APP_SCRIPT, default_timeout=60)
    at.session_state["plot_menu_labels"] = True
    at.run()
    widget_named(at.checkbox, "Show title").check().run()
    widget_named(at.text_input, "Title").set_value("Reading {trial_id}").run()
    appearance = _details(at, "Text size and color")
    widget_named(appearance.number_input, "Title size (px)").set_value(32).run()
    assert at.session_state[SNIPPET_STATE_KEY].title.startswith("Reading ")
    assert at.session_state[SNIPPET_STATE_KEY].settings["title_font_size"] == 32
    widget_named(at.checkbox, "Show title").uncheck().run()
    assert widget_named(at.number_input, "Title size (px)").disabled
    assert widget_named(at.text_input, "Title").value == "Reading {trial_id}"

    at.session_state["plot_menu_labels"] = False
    at.session_state["plot_menu_legends"] = True
    at.run()
    widget_named(at.checkbox, "Fixation sizes").check().run()
    placement = _details(at, "Legend position and style")
    position_label = "Fixation sizes legend position"
    widget_named(placement.selectbox, position_label).set_value(
        "bottom-left-inside"
    ).run()
    widget_named(at.checkbox, "Fixation sizes").uncheck().run()
    assert widget_named(at.selectbox, position_label).disabled
    at.button(key="viz_undo").click().run()
    assert not at.exception
    position = widget_named(at.selectbox, position_label)
    assert not position.disabled and position.value == "bottom-left-inside"
    size_label = "Fixation sizes legend text size (px)"
    widget_named(at.number_input, size_label).set_value(29).run()
    widget_named(at.number_input, size_label).set_value(None).run()
    assert widget_named(at.number_input, size_label).value is None
    legend = at.session_state[SNIPPET_STATE_KEY].settings["legend_layout"]["size_key"]
    assert legend["size"] is None


def test_screen_background_is_available_without_stimulus_text():
    at = AppTest.from_file(APP_SCRIPT, default_timeout=60)
    at.session_state["plot_menu_stim"] = True
    at.run()
    at.checkbox(key=editor_key(at, "global_show_word_labels")).uncheck().run()
    at.selectbox(key="_plot_axis_preset").set_value("Duration by fixation index").run()
    screen = next(menu for menu in at.get("popover") if menu.key == "plot_menu_screen")
    background = screen.selectbox(key=editor_key(at, "global_bg_choice"))
    assert not background.disabled
    background.set_value("Black").run()
    assert not at.exception
    assert at.session_state[SNIPPET_STATE_KEY].settings["background_color"] == "#000000"
    pin_view(at, VIEW_CORPUS)
    at.run()
    assert not at.exception
    assert at.selectbox(key=editor_key(at, "global_bg_choice")).value == "Black"


def test_a_title_committed_as_its_menu_closes_reaches_the_figure():
    at = AppTest.from_file(APP_SCRIPT, default_timeout=60)
    at.session_state["plot_menu_labels"] = True
    at.session_state["global_show_title"] = True
    at.run()
    field = widget_named(at.text_input, "Title").set_value("Last edit")
    at.session_state["plot_menu_labels"] = False
    field.run()
    assert at.session_state[SNIPPET_STATE_KEY].title == "Last edit"
    assert at.session_state["global_title_pattern"] == "Last edit"
