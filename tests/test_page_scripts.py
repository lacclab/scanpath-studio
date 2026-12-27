"""The listener scripts the app installs into the Streamlit page.

The carrier and the scripts run under node against a stand-in page, so what is
pinned is what they do: the carrier installs every script once, however many
runs draw it, and each script does its job in the page. That the app draws the
carrier on every view is checked on the running app in test_app.py
(`test_every_view_installs_every_page_script_from_one_carrier`).
"""

from __future__ import annotations

import json
import re
from importlib.resources import files

from scanpath_studio.ui import page_scripts
from tests.conftest import needs_node, run_node

PLACEHOLDER = re.compile(r"__[A-Z][A-Z0-9_]*__")


def _carrier_js(scripts: tuple[page_scripts.PageScript, ...]) -> str:
    """The carrier's script, without the tags around it."""
    html = page_scripts.carrier_html(scripts)
    assert html.startswith("<script>") and html.endswith("</script>")
    return html[len("<script>") : -len("</script>")]


def _installed(name: str) -> str:
    """The source of the page script ``name`` as the app installs it."""
    script = page_scripts.load(name)
    assert script in page_scripts.always_on()
    return script.source


def test_every_placeholder_is_filled():
    for script in page_scripts.always_on():
        assert not PLACEHOLDER.search(script.body), script.id


def test_each_script_has_its_own_id():
    ids = [script.id for script in page_scripts.always_on()]
    assert len(ids) == len(set(ids))


def test_the_app_installs_every_script_file():
    """A file in assets/page_scripts/ that the app does not install, or a
    script it installs without a file, is a mistake either way."""
    folder = files("scanpath_studio") / "assets" / "page_scripts"
    on_disk = {
        "sps-" + entry.name.removesuffix(".js").replace("_", "-")
        for entry in folder.iterdir()
        if entry.name.endswith(".js")
    }
    assert {script.id for script in page_scripts.always_on()} == on_disk


def test_a_value_python_owns_is_written_as_json():
    selector = '.st-key-a "b"'
    script = page_scripts.load("scanpath_shortcuts", stage=selector, drawn="x")
    assert f"const stage = {json.dumps(selector)};" in script.body


def test_the_header_comment_stays_out_of_the_page():
    for script in page_scripts.always_on():
        assert not script.body.startswith("/*"), script.id


def test_no_script_can_end_the_carriers_own_script_early():
    scripts = page_scripts.always_on()
    # The trial card's markup is one that would.
    assert any("</" in script.body for script in scripts)
    html = page_scripts.carrier_html(scripts)
    assert "</" not in html[: -len("</script>")]
    assert "<!--" not in html


INSTALL = r"""
const head = [];
const doc = {
  head: { appendChild: (node) => head.push(node) },
  createElement: () => ({}),
  getElementById: (id) => head.find((node) => node.id === id) || null,
};
globalThis.window = { parent: { document: doc } };
for (let run = 0; run < 3; run++) {
__CARRIER__
}
console.log(JSON.stringify(head.map((node) => [node.id, node.textContent])));
"""


@needs_node
def test_the_carrier_installs_each_script_once_however_many_runs_draw_it(tmp_path):
    scripts = page_scripts.always_on()
    harness = INSTALL.replace("__CARRIER__", _carrier_js(scripts))
    installed = run_node(tmp_path, harness)
    assert installed == [[script.id, script.source] for script in scripts]


CROSS_ORIGIN = r"""
globalThis.window = {
  get parent() {
    return { get document() { throw new Error("SecurityError"); } };
  },
};
__CARRIER__
console.log(JSON.stringify("quiet"));
"""


@needs_node
def test_a_page_the_carrier_cannot_reach_is_left_alone(tmp_path):
    harness = CROSS_ORIGIN.replace("__CARRIER__", _carrier_js(page_scripts.always_on()))
    assert run_node(tmp_path, harness) == "quiet"


PARSES = r"""
const broken = [];
for (const [id, source] of __SOURCES__) {
  try { new Function(source); } catch (err) { broken.push(id + ": " + err.message); }
}
console.log(JSON.stringify(broken));
"""


@needs_node
def test_every_script_is_valid_javascript(tmp_path):
    sources = [[script.id, script.source] for script in page_scripts.always_on()]
    assert run_node(tmp_path, PARSES.replace("__SOURCES__", json.dumps(sources))) == []


LOCALE = r"""
const nav = { language: "he-IL", languages: ["he-IL"] };
Object.defineProperty(globalThis, "navigator", { value: nav, configurable: true });
const events = [];
globalThis.window = { dispatchEvent: (event) => events.push(event.type) };
__SCRIPT__
console.log(JSON.stringify({
  language: navigator.language, languages: navigator.languages, events,
}));
"""


@needs_node
def test_every_react_aria_widget_sees_a_left_to_right_locale(tmp_path):
    """react-aria decides RTL from `navigator.language`, not the page's CSS, and
    Streamlit's slider mirrors its thumb for an RTL locale while its filled
    track stays put. The page reports en-US, and `languagechange` makes the
    widgets that cached the real locale read it again."""
    harness = LOCALE.replace("__SCRIPT__", _installed("force_ltr_locale"))
    assert run_node(tmp_path, harness) == {
        "language": "en-US",
        "languages": ["en-US"],
        "events": ["languagechange"],
    }


TRUNCATION = r"""
const listeners = {};
globalThis.document = { addEventListener: (type, fn) => { listeners[type] = fn; } };
class Element {
  constructor({ role = "option", text = "", value, wide = false, inner = [] } = {}) {
    Object.assign(this, { role, innerText: text, value, inner });
    this.scrollWidth = wide ? 300 : 200;
    this.clientWidth = 200;
  }
  closest(selector) { return selector.includes(`[role="${this.role}"]`) ? this : null; }
  querySelectorAll() { return this.inner; }
  removeAttribute(name) { delete this[name]; }
}
globalThis.Element = Element;
__SCRIPT__
const hover = (el) => { listeners.mouseover({ target: el }); return el.title ?? null; };
const recycled = new Element({ text: "OneStop" });
recycled.title = "an option this row showed before";
console.log(JSON.stringify({
  cut: hover(new Element({ text: " OneStop · Information seeking (repeated) ", wide: true })),
  fits: hover(recycled),
  cutInside: hover(new Element({ text: "Long", inner: [{ scrollWidth: 300, clientWidth: 200 }] })),
  closedBox: hover(new Element({ role: "combobox", value: "PoTeC · reading", wide: true })),
  button: hover(new Element({ role: "button", text: "Next", wide: true })),
}));
"""


@needs_node
def test_a_cut_off_dropdown_label_shows_in_full_on_hover(tmp_path):
    harness = TRUNCATION.replace("__SCRIPT__", _installed("truncation_tooltip"))
    assert run_node(tmp_path, harness) == {
        "cut": "OneStop · Information seeking (repeated)",
        # A recycled row that now fits drops the title it had.
        "fits": None,
        "cutInside": "Long",
        "closedBox": "PoTeC · reading",
        "button": None,
    }


COMMIT = r"""
let listener = null;
let clicks = 0;
let open = true;
class Element {
  constructor(parent = null, dialog = false) { Object.assign(this, { parent, dialog }); }
  closest(selector) {
    for (let el = this; el; el = el.parent) {
      if (el.dialog && selector.includes("stColorPickerPopover")) return el;
    }
    return null;
  }
}
globalThis.Node = Element;
globalThis.Element = Element;
const swatch = new Element();
swatch.contains = (node) => {
  for (let el = node; el; el = el.parent) if (el === swatch) return true;
  return false;
};
swatch.click = () => { clicks += 1; };
globalThis.document = {
  querySelector: (selector) => (open && selector.includes('aria-expanded="true"') ? swatch : null),
};
globalThis.window = {
  addEventListener: (type, fn, capture) => { listener = { type, fn, capture }; },
};
__SCRIPT__
const press = (target) => {
  const before = clicks;
  listener.fn({ target });
  return clicks - before;
};
const out = {
  type: listener.type,
  capture: listener.capture,
  outside: press(new Element()),
  onSwatch: press(new Element(swatch)),
  inPicker: press(new Element(new Element(null, true))),
};
open = false;
out.noPickerOpen = press(new Element());
console.log(JSON.stringify(out));
"""


@needs_node
def test_a_press_outside_an_open_color_picker_sends_its_color_first(tmp_path):
    """A click outside a rail popover closes it, unmounting the picker before
    the picker sends its value: the press that starts the click goes through
    the picker's own swatch first, so the color is sent once."""
    harness = COMMIT.replace("__SCRIPT__", _installed("color_picker_commit"))
    assert run_node(tmp_path, harness) == {
        "type": "pointerdown",
        "capture": True,
        "outside": 1,
        "onSwatch": 0,
        "inPicker": 0,
        "noPickerOpen": 0,
    }
