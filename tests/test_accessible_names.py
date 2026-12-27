"""What a screen reader announces for the app's controls.

Streamlit sets a widget's ``aria-label`` to its label string verbatim, so a
label written as ``**Select Trial**`` or ``:material/star: Favorite`` would be
read out with its markdown. These pin the source side, and run the page script
that cleans the labels which must keep an icon against a stand-in page.
"""

from __future__ import annotations

from unittest import mock

import pytest

from scanpath_studio.ui import html_embed, page_scripts, tabs
from scanpath_studio.ui.fields import accessible_name
from tests.conftest import needs_node, run_node


def test_accessible_name_drops_icons_and_bold():
    assert accessible_name(":material/star: Favorite (star this trial)") == (
        "Favorite (star this trial)"
    )
    assert accessible_name("**Select trial**  ·  by Fixations ↑") == (
        "Select trial · by Fixations ↑"
    )
    assert accessible_name("Plain") == "Plain"


@pytest.mark.timeout(180)
def test_the_main_pickers_have_plain_labels():
    """The dataset and trial pickers, and B's trial picker, as drawn: no
    markdown or icon for a screen reader to read out."""
    from streamlit.testing.v1 import AppTest

    from tests.conftest import APP_SCRIPT, editor_key

    at = AppTest.from_file(APP_SCRIPT, default_timeout=150)
    at.session_state["tour_seen"] = True
    at.session_state["single_compare_toggle"] = True
    at.run()
    assert not at.exception, at.exception
    for key in (
        "data_source_picker",
        editor_key(at, "single_trial_id"),
        editor_key(at, "single_compare_trial"),
    ):
        label = at.selectbox(key=key).label
        assert label and accessible_name(label) == label, (key, label)


def test_a_figure_summary_names_participant_text_and_count():
    assert tabs._scanpath_alt("l37_1129", "2_2_1_Adv", 178) == (
        "Scanpath of participant l37_1129 on text 2_2_1_Adv: 178 fixations"
    )
    assert tabs._scanpath_alt("p", "t", 1).endswith(": 1 fixation")


def test_only_a_visible_embed_takes_a_tab_stop():
    with mock.patch.object(html_embed.st, "iframe") as iframe:
        html_embed.embed_html_iframe("<p>x</p>", height=10)
        html_embed.embed_html_iframe("<p>x</p>", height=10, alt="Fig", focusable=True)
    assert [c.kwargs["tab_index"] for c in iframe.call_args_list] == [-1, 0]


def test_the_zoom_buttons_are_named():
    html, _ = tabs._true_scale_html(
        "", key="k", width=10, height=10, max_height=None, zoomable=True
    )
    for name in ("Zoom out", "Zoom in", "Reset zoom", "Fullscreen"):
        assert f'aria-label="{name}"' in html


NAME_CLEANER = r"""
class El {
  constructor({ attrs = {}, text = "", owner = null, label = "" } = {}) {
    Object.assign(this, { attrs, textContent: text, owner, label });
  }
  getAttribute(name) { return name in this.attrs ? this.attrs[name] : null; }
  setAttribute(name, value) { this.attrs[name] = value; }
  closest() { return this.owner; }
  // A copy whose one glyph removes to leave just the control's words.
  cloneNode() {
    const copy = new El({ text: this.textContent });
    copy.querySelectorAll = () => [{ remove: () => { copy.textContent = this.label; } }];
    return copy;
  }
}
const labelled = new El({ attrs: { "aria-label": ":material/movie: **Animate**" } });
const dropzone = new El();
const fileInput = new El();
const uploader = {
  querySelector: () => ({ textContent: "Fixations table (optional)" }),
  querySelectorAll: () => [dropzone, fileInput],
};
const named = new El({ text: "movieAnimate", label: "Animate" });
const iconOnly = new El({ text: "close", label: "" });
const glyphs = [new El({ owner: named }), new El({ owner: iconOnly })];
globalThis.document = {
  body: {},
  querySelectorAll: (selector) =>
    selector.includes("aria-label*=") ? [labelled]
    : selector.includes("stFileUploader") ? [uploader]
    : glyphs,
};
globalThis.MutationObserver = class { observe() {} };
globalThis.requestAnimationFrame = () => 0;
__SCRIPT__
console.log(JSON.stringify({
  label: labelled.getAttribute("aria-label"),
  upload: [dropzone, fileInput].map((el) => el.getAttribute("aria-label")),
  hidden: glyphs.map((g) => g.getAttribute("aria-hidden")),
}));
"""


@needs_node
def test_the_page_reads_each_control_by_its_words(tmp_path):
    """The page script `a11y_names.js` drops shortcodes and ``**`` from a
    label, names a file uploader's button after its field, and hides an icon's
    glyph from a screen reader unless the glyph is all that names its control."""
    cleaner = page_scripts.load("a11y_names")
    assert cleaner in page_scripts.always_on()
    harness = NAME_CLEANER.replace("__SCRIPT__", cleaner.source)
    assert run_node(tmp_path, harness) == {
        "label": "Animate",
        "upload": ["Upload fixations", "Upload fixations"],
        "hidden": ["true", None],
    }
