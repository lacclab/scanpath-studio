"""Words in an exported SVG or PDF figure stay text a reader can search and copy."""

from __future__ import annotations

import json
import shutil
import subprocess
from contextlib import contextmanager
from urllib.parse import quote, unquote

import plotly.graph_objects as go
import pytest

from scanpath_studio.figures import animation_export, bulk_renderer, export

# The stylesheet assets/kaleido_page/no_ligatures.js puts in every SVG.
NO_LIGATURES = "<style>text,tspan{font-variant-ligatures:none!important}</style>"
NODE = shutil.which("node")

# Loads the page script under a stand-in Plotly whose toImage answers with
# each given result in turn, and prints what the wrapped toImage returns.
_HARNESS = """
const fs = require("fs");
const [script, cases] = process.argv.slice(2);
globalThis.Plotly = {toImage: (gd, opts) => Promise.resolve(opts.result)};
eval(fs.readFileSync(script, "utf8"));
Promise.all(
  JSON.parse(cases).map(([format, result]) => Plotly.toImage(null, {format, result}))
).then((out) => process.stdout.write(JSON.stringify(out)));
"""


@pytest.mark.skipif(NODE is None, reason="needs node to run the page script")
def test_the_page_script_adds_the_rule_to_svg_and_to_the_pdf_data_url(tmp_path):
    svg = '<svg class="main-svg" width="4"><text>time 100%</text></svg>'
    url = "data:image/svg+xml," + quote(svg, safe="")
    harness = tmp_path / "harness.cjs"
    harness.write_text(_HARNESS, encoding="utf-8")
    cases = [["svg", svg], ["svg", url], ["png", "data:image/png;base64,AA=="]]
    out = subprocess.run(
        [NODE, str(harness), str(animation_export._NO_LIGATURES_JS), json.dumps(cases)],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    ).stdout
    expected = svg.replace('width="4">', f'width="4">{NO_LIGATURES}')
    raw, encoded, png = json.loads(out)
    assert raw == expected
    # Kaleido prints the PDF from this URL. It must decode to the same SVG.
    prefix = "data:image/svg+xml,"
    assert encoded.startswith(prefix)
    assert unquote(encoded.removeprefix(prefix)) == expected
    assert png == cases[2][1]


def _figure() -> go.Figure:
    # Calibri and Carlito draw "ti" as one glyph, which the PDF maps to no letters.
    return go.Figure(go.Bar(x=["time", "Position"], y=[1, 2])).update_layout(
        title="Reading time", font_family="Carlito, Calibri, sans-serif"
    )


@pytest.mark.parametrize(
    ("readings", "found", "bulk"),
    [(1, True, False), (3, True, True), (1, False, False)],
    ids=["warm server", "bulk page", "one-shot"],
)
def test_every_renderer_draws_svg_text_without_ligatures(
    monkeypatch, readings, found, bulk
):
    if not animation_export.chrome_available():
        pytest.skip("static export needs Chrome")
    if not found:
        # No browser path of its own: Kaleido finds one for a single figure.
        monkeypatch.setattr(animation_export, "chromium_browser_path", lambda: None)
    pages = []
    opened = bulk_renderer.bulk_renderer

    @contextmanager
    def spy(path):
        with opened(path) as draw:
            pages.append(path)
            yield draw

    monkeypatch.setattr(bulk_renderer, "bulk_renderer", spy)
    with export._figure_renderer(readings) as render:
        svg = render(_figure(), "svg", 300, 200, 1).decode()
        pdf = render(_figure(), "pdf", 300, 200, 1)
    assert bool(pages) == bulk
    assert svg.startswith("<svg") and svg.count(NO_LIGATURES) == 1
    assert pdf.startswith(b"%PDF")
