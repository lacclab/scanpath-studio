"""The listener scripts installed into the Streamlit page, once per page load.

Each script is a file in ``assets/page_scripts/`` and runs in the Streamlit
page's own realm, where ``document`` and ``window`` are the page's. It has to:
Streamlit re-mounts an iframe on every rerun, and a listener created by a
removed iframe's script belongs to a dead context. So one zero-height carrier,
drawn on every run, adds each script to the page's ``<head>`` as a
``<script>`` element with the script's id, unless one with that id is already
there; every run after the page's first installs nothing. A page the carrier
cannot reach (not same-origin) runs without them.

The scripts are browser-only: no session state and no setting, so there is
nothing to expose on the deep link, the CLI or the headless API.
"""

from __future__ import annotations

import functools
import json
from dataclasses import dataclass
from importlib.resources import files

from scanpath_studio import loading
from scanpath_studio.html_embed import embed_html_iframe


@dataclass(frozen=True)
class PageScript:
    """One script that runs once in the Streamlit page's own realm."""

    #: The id of its ``<script>`` element in the page's head. An element with
    #: this id already there means the script is installed.
    id: str
    #: The code, run with the page's ``document`` and ``window``.
    body: str

    @property
    def source(self) -> str:
        """The body as it is installed: inside a function, so the names it
        declares stay its own."""
        return f"(function () {{\n{self.body}\n}})();\n"


@functools.cache
def _read(name: str) -> str:
    """``assets/page_scripts/<name>.js`` without its header comment, which
    documents the file and is not sent to the browser."""
    path = files("scanpath_studio") / "assets" / "page_scripts" / f"{name}.js"
    text = path.read_text(encoding="utf-8")
    if text.startswith("/*"):
        text = text[text.index("*/") + 2 :]
    return text.strip("\n")


def load(name: str, **values: object) -> PageScript:
    """The script in ``assets/page_scripts/<name>.js``, installed as ``sps-<name>``.

    Each ``__KEY__`` placeholder in it becomes ``json.dumps(values["key"])``:
    the few values Python owns as well, such as a selector the server's own
    code uses or a config the server computes.
    """
    body = _read(name)
    for key, value in values.items():
        body = body.replace(f"__{key.upper()}__", json.dumps(value))
    return PageScript(id="sps-" + name.replace("_", "-"), body=body)


def always_on() -> tuple[PageScript, ...]:
    """Every script the app installs, in the order the carrier adds them.

    Built on every call, not cached: the trial card's config reads
    ``loading.DELAY_S``, which tests set. The file reads are cached in
    :func:`_read`, and :func:`carrier_html` caches on the scripts' values.
    """
    return (
        load("force_ltr_locale"),
        load("tooltip_owner"),
        load("iframe_click_closes_popover"),
        load("a11y_names"),
        load("field_tip_placement"),
        load("trial_loading", cfg=loading.trial_loading_config()),
        load(
            "scanpath_shortcuts",
            stage=loading.PLOT_STAGE_SELECTOR,
            drawn=loading.PLOT_DRAWN_EVENT,
        ),
        load("truncation_tooltip"),
        load("color_picker_commit"),
        load("save_dialog"),
        load("subtab_scroll"),
    )


_CARRIER = """<script>
(function () {
  var doc;
  try {
    doc = window.parent.document;
  } catch (err) {
    return;  // Not same-origin: the page runs without them.
  }
  if (!doc.head) { return; }
  __SCRIPTS__.forEach(function (script) {
    if (doc.getElementById(script.id)) { return; }
    var node = doc.createElement("script");
    node.id = script.id;
    node.textContent = script.source;
    doc.head.appendChild(node);
  });
})();
</script>"""


@functools.cache
def carrier_html(scripts: tuple[PageScript, ...]) -> str:
    """The carrier's document: it adds each of ``scripts`` the page does not
    have yet to the page's head."""
    payload = json.dumps([{"id": s.id, "source": s.source} for s in scripts])
    # A `</script>` in a script (the trial card's markup holds `</div>`s) would
    # end the carrier's own script early. `<` is `<` to JSON and to JS,
    # and nothing to the HTML parser.
    return _CARRIER.replace("__SCRIPTS__", payload.replace("<", "\\u003c"))


def render() -> None:
    """Draw the carrier for every script in :func:`always_on`.

    Drawn on every run, so the elements after it keep their places.
    """
    embed_html_iframe(carrier_html(always_on()), height=0)
