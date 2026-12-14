"""The Scanpath rail's controls read `label | field`, not label-above.

Putting a control's title in a column of its own changes the widget tree, and
almost all of what that must NOT break is invisible in the rendered page:

* the widget keeps its **key** — every `global_*` / `single_*` / `filter_*` key
  is share-link and saved-config wire format, so a layout change that renamed or
  dropped one would silently break users' old links;
* it keeps its **label**, merely collapsed, so the accessible name (and every
  `AppTest` lookup by label) survives;
* the `?` help icon folds into the title as its own hover tooltip, with the
  title text repeated at the head of it — that repetition is the escape hatch
  for a label the shared-width column had to truncate.

These pin all four, plus the escaping that keeps a label or a help string from
injecting markup into the page.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.proto.LabelVisibility_pb2 import LabelVisibility

from tests.conftest import APP_SCRIPT, editor_key, needs_node, run_node

streamlit_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = streamlit_testing.AppTest

#: A widget whose title is drawn in the label column hides its own label rather
#: than losing it — the accessible name (and every AppTest label lookup) stays.
COLLAPSED = LabelVisibility.LabelVisibilityOptions.COLLAPSED


def _row_app():
    """One converted control, standing in for every rail row."""
    from scanpath_studio.rail_form import current_form

    current_form().field(
        "selectbox",
        "Color fixations by",
        options=["(uniform)", "duration_ms"],
        key="global_color_by",
        persist_state="session",
        help="The metric mapped to fixation marker **hue**.",
    )


def _plain_row_app():
    """A control with no help — no tooltip affordance to add."""
    from scanpath_studio.rail_form import current_form

    current_form().field(
        "selectbox", "Marker shape", options=["circle"], key="global_x"
    )


def _unsafe_row_app():
    """A label and a help string that would be markup if left unescaped."""
    from scanpath_studio.rail_form import current_form

    current_form().field(
        "selectbox",
        '<b>Size</b> & "shape"',
        options=["a"],
        key="global_x",
        help='</span><script>alert("x")</script>',
    )


def _gated_row_app():
    """A control greyed by the mode gate, whose help is therefore two paragraphs."""
    from scanpath_studio.rail_form import current_form, gated_help

    current_form().field(
        "selectbox",
        "Playback speed",
        options=["a"],
        key="global_x",
        disabled=True,
        help=gated_help(
            "Playback speed relative to the recorded fixation timings.",
            "⚠️ Turn on **Animate** to change playback.",
        ),
    )


def _slider_app():
    """The slider + typed box, in its `label | slider | box` form."""
    from scanpath_studio.controls import _numeric_slider
    from scanpath_studio.rail_form import SLIDER_W, current_form

    _numeric_slider(
        current_form().row("Opacity", "Fixation marker opacity.", split=SLIDER_W),
        "Opacity",
        key="global_fixation_opacity",
        min_value=0.1,
        max_value=1.0,
        step=0.05,
        slider_format="%.2f",
        help="Fixation marker opacity.",
    )


def _label_markup(at) -> list[str]:
    """Every `label | field` row label rendered this run, as raw markdown."""
    return [m.value for m in at.markdown if "sps-flabel" in (m.value or "")]


class TestOneRow:
    def test_the_widget_keeps_its_key_label_and_help(self):
        """Only where the title is DRAWN moves — not the wire format."""
        at = AppTest.from_function(_row_app)
        at.run(timeout=30)
        assert not at.exception, at.exception

        box = at.selectbox(key="global_color_by")
        assert box.label == "Color fixations by"
        assert box.proto.help == "The metric mapped to fixation marker **hue**."
        # Collapsed, not removed: the accessible name is still the real label.
        assert box.proto.label_visibility.value == COLLAPSED

    def test_the_title_renders_in_its_own_column(self):
        at = AppTest.from_function(_row_app)
        at.run(timeout=30)
        labels = _label_markup(at)
        assert len(labels) == 1, labels
        assert ">Color fixations by</span>" in labels[0]

    def test_the_help_folds_into_the_title_tooltip(self):
        """In place of a `?` icon, hovering the title shows the help.

        The markdown emphasis is stripped: the tooltip is plain text, so
        `**hue**` would otherwise reach the user as literal asterisks.

        The text rides on `data-tip`, read by a CSS tooltip, and NOT on the
        browser's native `title=` — that one waits about a second to appear,
        which is unusable when it is where every row in the rail keeps its
        description.
        """
        at = AppTest.from_function(_row_app)
        at.run(timeout=30)
        (label,) = _label_markup(at)
        assert (
            'data-tip="Color fixations by — The metric mapped to fixation marker hue."'
            in label
        )
        assert "title=" not in label, (
            "the native browser tooltip is ~1 s slow; the help must ride on "
            "data-tip so styles.py's .sps-fhelp rule can open it in 120 ms"
        )
        assert "sps-flabel-help" in label, (
            "a title carrying help needs the hover affordance class — it is the "
            "only hint left that there is something to hover"
        )
        assert "sps-fhelp" in label, "the tooltip needs its positioning wrapper"

    def test_the_tooltip_repeats_the_title(self):
        """What makes a truncated label recoverable.

        The label column is one shared width per section, so an over-long title
        ellipsises. It must still be readable in full from the tooltip.
        """
        at = AppTest.from_function(_row_app)
        at.run(timeout=30)
        (label,) = _label_markup(at)
        assert 'data-tip="Color fixations by' in label

    def test_a_title_without_help_gets_no_hover_affordance(self):
        at = AppTest.from_function(_plain_row_app)
        at.run(timeout=30)
        (label,) = _label_markup(at)
        assert "sps-flabel-help" not in label
        assert "sps-fhelp" not in label
        assert "data-tip" not in label
        assert ">Marker shape</span>" in label

    def test_markup_in_a_title_or_help_is_escaped(self):
        """The label is rendered with `unsafe_allow_html`, so it must escape."""
        at = AppTest.from_function(_unsafe_row_app)
        at.run(timeout=30)
        assert not at.exception, at.exception
        (label,) = _label_markup(at)
        assert "<b>" not in label and "<script>" not in label
        assert "&lt;b&gt;Size&lt;/b&gt;" in label

    def test_a_two_paragraph_help_does_not_break_out_of_the_tag(self):
        """Every `gated_help` string is two paragraphs, and a **blank line**
        ends a raw HTML block in markdown — so an un-collapsed one would split
        the opening `<span …>` and print the rest of the tag as page text."""
        at = AppTest.from_function(_gated_row_app)
        at.run(timeout=30)
        assert not at.exception, at.exception
        (label,) = _label_markup(at)
        assert "\n" not in label
        # The whole tooltip is inside the attribute, both halves of it, with the
        # markdown emphasis stripped and the paragraph break collapsed to a space.
        assert (
            'data-tip="Playback speed — ⚠️ Turn on Animate to change playback. '
            'Playback speed relative to the recorded fixation timings."' in label
        )
        assert label.count("<span") == 2 and label.endswith("</span>")


class TestSliderRow:
    def test_the_slider_and_box_edit_the_same_setting(self):
        at = AppTest.from_function(_slider_app)
        at.session_state["global_fixation_opacity"] = 0.7
        at.run(timeout=30)
        assert not at.exception, at.exception

        assert at.slider(
            key=editor_key(at, "global_fixation_opacity")
        ).value == pytest.approx(0.7)
        assert at.number_input(
            key=editor_key(at, "global_fixation_opacity", "__num")
        ).value == pytest.approx(0.7)
        # Typing an exact value still writes the canonical key.
        at.number_input(
            key=editor_key(at, "global_fixation_opacity", "__num")
        ).set_value(0.35).run(timeout=30)
        assert at.session_state["global_fixation_opacity"] == pytest.approx(0.35)

    def test_the_slider_label_moves_to_the_column(self):
        at = AppTest.from_function(_slider_app)
        at.run(timeout=30)
        (label,) = _label_markup(at)
        assert ">Opacity</span>" in label
        slider = at.slider(key=editor_key(at, "global_fixation_opacity"))
        assert slider.label == "Opacity"
        assert slider.proto.label_visibility.value == COLLAPSED


TIP_PLACEMENT = r"""
const listeners = {};
const body = {};
globalThis.document = {
  body,
  documentElement: { clientHeight: 800 },
  addEventListener: (type, fn) => { listeners[type] = fn; },
};
class Element {
  constructor(parentElement, rect, overflowY = "visible") {
    Object.assign(this, { parentElement, rect, overflowY, up: false });
    this.classList = { toggle: (name, on) => { if (name === "sps-tip-up") this.up = on; } };
  }
  getBoundingClientRect() { return this.rect; }
  closest(selector) { return selector === ".sps-fhelp" && this.isTip ? this : null; }
}
globalThis.Element = Element;
globalThis.getComputedStyle = (el, pseudo) =>
  pseudo ? { height: "80px" } : { overflowY: el.overflowY };
__SCRIPT__
// A popover from 100 px to 500 px down a page 800 px tall.
const popover = new Element(body, { top: 100, bottom: 500 }, "auto");
const enter = (type, parent, top) => {
  const tip = new Element(parent, { top, bottom: top + 20 });
  tip.isTip = true;
  listeners[type]({ target: tip });
  return tip.up;
};
console.log(JSON.stringify({
  lastRow: enter("mouseover", popover, 450),
  firstRow: enter("mouseover", popover, 120),
  focused: enter("focusin", popover, 450),
  pageBottom: enter("mouseover", body, 760),
}));
"""


@needs_node
def test_a_tooltip_with_no_room_below_opens_upward(tmp_path):
    """A tooltip on a popover's last row must not open past the popover's
    bottom edge: the popover would scroll while it shows — and a scrollbar that
    takes room narrows the rows, slides the title from under the pointer and
    shakes the popover for as long as the pointer rests there.

    The page script `field_tip_placement.js` marks such a title `sps-tip-up`
    on hover or focus, and the stylesheet draws that tooltip above the title
    instead (`test_the_stylesheet_opens_a_marked_tooltip_upward`)."""
    from scanpath_studio import page_scripts

    placement = page_scripts.load("field_tip_placement")
    assert placement in page_scripts.always_on()
    harness = TIP_PLACEMENT.replace("__SCRIPT__", placement.source)
    assert run_node(tmp_path, harness) == {
        "lastRow": True,
        "firstRow": False,
        "focused": True,
        "pageBottom": True,
    }


def test_the_stylesheet_opens_a_marked_tooltip_upward():
    """A title the page script marks `sps-tip-up` draws its tooltip above it."""
    from scanpath_studio.styles import get_app_css

    css = " ".join(get_app_css().split())
    assert (
        ".sps-fhelp.sps-tip-up::after { top: auto; bottom: calc(100% + 0.3rem); }"
        in css
    )


def test_fixation_controls_drop_the_linear_reading_subheading():
    """The snap setting keeps its row, without a redundant mini-heading."""
    source = (Path(APP_SCRIPT).parent / "scanpath_studio" / "controls.py").read_text()
    assert 'st.caption("Linear-reading schematic")' not in source
    assert '"global_fixation_snap_to_line"' in source


@pytest.mark.timeout(180)
class TestTheRealRail:
    """The whole rail, through the app, not one control in isolation."""

    def test_rail_controls_keep_their_settings(self):
        at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
        at.session_state["data_source_choice"] = "Synthetic test trial"
        at.session_state["plot_menu_fix"] = True
        at.session_state["plot_menu_hover"] = True
        at.run()
        assert not at.exception, at.exception

        keys = (
            {s.key for s in at.selectbox}
            | {s.key for s in at.slider}
            | {m.key for m in at.multiselect}
        )
        # One converted control per widget kind that the Fixations section opens
        # with: a selectbox, a range slider and a multiselect.
        for key in (
            editor_key(at, "global_color_by"),
            editor_key(at, "global_drift_correction"),
            editor_key(at, "global_marker_size_range"),
        ):
            assert key in keys, f"{key} is gone from the rail"
        fields = next(w for w in at.multiselect if w.label == "Fields on a fixation")
        assert fields.value == at.session_state["global_fixation_hover_fields"]

    def test_rail_rows_render_their_titles_as_label_columns(self):
        at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
        at.session_state["data_source_choice"] = "Synthetic test trial"
        at.session_state["plot_menu_fix"] = True
        at.session_state["plot_menu_sac"] = True
        at.run()
        labels = " ".join(_label_markup(at))
        assert labels, "no `label | field` row labels rendered anywhere in the rail"
        for title in (
            "Marker",
            "Drift correction",
            "Fixation index",
            "Direction arrows",
            "Color bar",
        ):
            assert f">{title}</span>" in labels, f"{title} lost its label column"
        # …carrying the control's help as the title's own tooltip.
        assert 'data-tip="Drift correction — Move each fixation' in labels
