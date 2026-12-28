"""A layer's settings stay reachable while the layer toggle is off.

Each layer section on the Scanpath rail is a toggle beside a ▾ that opens its
settings popover. The ▾ is always clickable, so the popover's *body* is never
gated on `show_<layer>` — that would leave an affordance that opens onto
nothing. The controls always render and are greyed instead, which also lets a
user prepare a layer's styling before switching it on.

Two halves are pinned here: the mechanism (`_layer_off` greys whatever renders
inside it, and folds the reason into each control's help) and the four layers
that use it (fixations, saccades, heatmap, raw gaze), which must still expose
their wire-format keys with the layer off.
"""

from __future__ import annotations

import pytest

from scanpath_studio.ui import rail_form
from tests.conftest import APP_SCRIPT, editor_key

streamlit_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = streamlit_testing.AppTest


def _off_app():
    """One `Form.field` row and one slider, both inside an off layer."""
    from scanpath_studio.ui.controls import _layer_off, numeric_slider
    from scanpath_studio.ui.rail_form import SLIDER_W, current_form

    with _layer_off("↗️ Saccades", off=True):
        current_form().field(
            "selectbox",
            "Line style",
            options=["solid", "dash"],
            key="global_saccade_style",
            help="Saccade line style.",
        )
        numeric_slider(
            current_form().row("Line width", split=SLIDER_W),
            "Line width",
            key="global_saccade_width",
            min_value=0.5,
            max_value=6.0,
            step=0.5,
        )


def _on_app():
    """The same row with the layer on — nothing is greyed."""
    from scanpath_studio.ui.controls import _layer_off
    from scanpath_studio.ui.rail_form import current_form

    with _layer_off("↗️ Saccades", off=False):
        current_form().field(
            "selectbox",
            "Line style",
            options=["solid", "dash"],
            key="global_saccade_style",
            help="Saccade line style.",
        )


class TestTheLayerOffGate:
    def test_it_greys_every_control_and_says_why(self):
        at = AppTest.from_function(_off_app)
        at.run(timeout=30)
        assert not at.exception, at.exception

        style = at.selectbox(key="global_saccade_style")
        assert style.proto.disabled
        # The reason rides the control's own help, so the tooltip explains the
        # greying rather than leaving the user guessing (as `_mode_gate` does).
        assert "Saccades" in style.proto.help
        assert "Saccade line style." in style.proto.help
        # The slider *and* its typed box both grey.
        assert at.slider(key=editor_key(at, "global_saccade_width")).proto.disabled
        assert at.number_input(
            key=editor_key(at, "global_saccade_width", "__num")
        ).proto.disabled
        # Plus one caption at the head of the popover, for the case where the
        # user never hovers a control.
        assert any("Turn the layer on" in (c.value or "") for c in at.caption)

    def test_the_stored_value_is_untouched(self):
        """A disabled widget keeps its key — greying must not rewrite settings.

        Same contract as `_mode_gate`: these are share-link and saved-config
        wire format, so a layer toggle may not clobber them.
        """
        at = AppTest.from_function(_off_app)
        at.session_state["global_saccade_style"] = "dash"
        at.run(timeout=30)
        assert not at.exception, at.exception
        assert at.session_state["global_saccade_style"] == "dash"

    def test_an_on_layer_greys_nothing(self):
        at = AppTest.from_function(_on_app)
        at.run(timeout=30)
        assert not at.exception, at.exception
        style = at.selectbox(key="global_saccade_style")
        assert not style.proto.disabled
        assert style.proto.help == "Saccade line style."


#: One control per layer, named by the widget method that finds it: with the
#: layer off it must still RENDER (`in at.session_state` proves nothing — the
#: `global_*` defaults are seeded whether or not the widget draws) and be greyed.
_LAYER_CONTROLS = [
    ("sac", "global_show_saccades", "slider", "global_saccade_width"),
    ("heatmap", "global_show_heatmap", "selectbox", "global_heatmap_metric"),
    ("rawgaze", "global_show_raw_gaze", "slider", "global_raw_gaze_marker_size"),
    ("boxes", "global_show_word_boxes", "color_picker", "global_word_box_fill_color"),
]


@pytest.mark.timeout(180)
@pytest.mark.parametrize("menu, toggle_key, kind, setting_key", _LAYER_CONTROLS)
def test_the_rail_still_renders_a_layers_settings_with_the_layer_off(
    menu, toggle_key, kind, setting_key
):
    """The real rail, not the helper: the popover body is not gated away."""
    at = AppTest.from_file(str(APP_SCRIPT), default_timeout=180)
    at.session_state[f"plot_menu_{menu}"] = True
    at.session_state[toggle_key] = False
    at.run()
    assert not at.exception, at.exception

    control = getattr(at, kind)(key=editor_key(at, setting_key))
    assert control.proto.disabled
    assert "Turn the layer on" in control.proto.help


@pytest.mark.timeout(180)
@pytest.mark.parametrize("menu, toggle_key, kind, setting_key", _LAYER_CONTROLS)
def test_the_same_controls_are_live_with_the_layer_on(
    menu, toggle_key, kind, setting_key
):
    """The other half: greying is the layer's doing, not a permanent state."""
    at = AppTest.from_file(str(APP_SCRIPT), default_timeout=180)
    at.session_state[f"plot_menu_{menu}"] = True
    at.session_state[toggle_key] = True
    at.run()
    assert not at.exception, at.exception
    assert not getattr(at, kind)(key=editor_key(at, setting_key)).proto.disabled


def test_a_greyed_rows_caption_says_why_as_its_title_does():
    """While a layer is off, a grouped row's caption carries the reason on its
    tooltip, as a plain row's title does."""

    class Host:
        def __init__(self) -> None:
            self.marks: list[str] = []

        def columns(self, weights, **_kwargs):
            return [self] * len(weights)

        def markdown(self, body, **_kwargs) -> None:
            self.marks.append(body)

    host = Host()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(rail_form, "_HERE", host)
        with rail_form.using_form(rail_form.Form(gate="Turn the layer on")):
            rail_form.current_form().sub("Range", "What the range spans")
            rail_form.current_form().row("Width", "How wide")
    assert len(host.marks) == 2
    assert all("Turn the layer on" in mark for mark in host.marks)
