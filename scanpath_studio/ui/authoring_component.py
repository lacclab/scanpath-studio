"""Bidirectional browser canvas for the authoring document, and its tables."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

import pandas as pd
import streamlit as st

from ..figures.authoring import DEFAULT_DURATION_MS, MIN_CANVAS_HEIGHT, MIN_WORD_SIZE
from ..figures.figure_style import DEFAULT_MARKER_DURATION_RANGE
from ..shared import js_assets
from . import context_menu

if TYPE_CHECKING:
    from streamlit.components.v2.types import ComponentRenderer

_DIAMETERS = (20, 38)
_EVENT_FIELDS = ["fixation_id", "order_in_trial", "word_id", "x", "y", "duration_ms"]
#: One canvas for every drawing, so its zoom and open table outlast a switch.
CANVAS_KEY = "authoring_spatial_editor"

_HTML = """
<div class="editor">
<div class="tools">
  <button class="panel-toggle" type="button" aria-controls="drawing-tables">
    <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6">
      <rect x="2" y="3" width="14" height="12" rx="2"/><path d="M7 3v12"/>
    </svg>
  </button>
  <div class="modes" role="group" aria-label="Canvas mode">
    <button class="draw" type="button">Draw</button>
    <button class="edit" type="button">Select &amp; move</button>
  </div>
  <div role="group" aria-label="History">
    <button class="undo" type="button" data-edit="undo">Undo</button>
    <button class="redo" type="button" data-edit="redo">Redo</button>
  </div>
  <button class="preview" type="button">Play preview</button>
  <span class="summary" role="status"></span>
  <div class="zoom" role="group" aria-label="Zoom">
    <span aria-hidden="true">Zoom</span>
    <button type="button" data-zoom="fit">Fit</button><button type="button" data-zoom="1">100%</button><button type="button" data-zoom="1.5">150%</button><button type="button" data-zoom="2">200%</button>
  </div>
  <button class="layers" type="button" aria-haspopup="menu" aria-expanded="false">Layers <span aria-hidden="true">▾</span></button>
</div>
<div class="work">
  <div class="panel" id="drawing-tables"><div class="tables">
    <div class="tabs" role="tablist" aria-label="Tables">
      <button type="button" role="tab" id="fixations-tab" aria-controls="fixations-panel" data-table="fixations">Fixations</button>
      <button type="button" role="tab" id="words-tab" aria-controls="words-panel" data-table="words">Words</button>
    </div>
    <div class="rows">
      <div class="fixations-panel" id="fixations-panel" role="tabpanel" aria-labelledby="fixations-tab">
        <table class="fixation-table">
          <thead><tr>
            <th scope="col" title="Reading order. A new number moves the fixation there.">#</th>
            <th scope="col" title="The word the fixation is on. It changes when you move the fixation.">Word</th>
            <th scope="col" title="Pixels from the left of the canvas">X</th>
            <th scope="col" title="Pixels from the top of the canvas">Y</th>
            <th scope="col" title="How long the fixation lasts, in milliseconds">Duration (ms)</th>
            <th><span class="spoken">Delete</span></th>
          </tr></thead><tbody></tbody>
        </table>
        <p class="no-fixations">Click the canvas to add a fixation.</p>
      </div>
      <div class="words-panel" id="words-panel" role="tabpanel" aria-labelledby="words-tab">
        <table class="word-table">
          <thead><tr>
            <th scope="col">#</th>
            <th scope="col">Word</th>
            <th scope="col" title="Left edge of the word's box, in pixels from the left of the canvas">Left</th>
            <th scope="col" title="Top edge of the word's box, in pixels from the top of the canvas">Top</th>
            <th scope="col" title="Right edge of the word's box, in pixels from the left of the canvas">Right</th>
            <th scope="col" title="Bottom edge of the word's box, in pixels from the top of the canvas">Bottom</th>
            <th scope="col" title="How many fixations are on this word">Number of fixations</th>
            <th scope="col" title="All the fixations on this word together, in milliseconds">Total fixation duration (ms)</th>
          </tr></thead><tbody></tbody>
        </table>
        <p class="no-words">Type a text above to add words.</p>
      </div>
    </div>
    <div class="fixations-tools">
      <button type="button" data-edit="one_per_word" title="Replace the path with a 220 ms fixation at the center of each word. Undo brings your path back."></button>
      <button type="button" data-edit="clear" title="Remove every fixation and keep the text. Undo brings them back.">Clear fixations</button>
    </div>
    <div class="words-tools">
      <button type="button" data-edit="reset_words" title="Give every word its own place and size again. Your fixations stay where they are.">Reset word boxes</button>
    </div>
  </div></div>
  <div class="canvas">
    <div class="board">
      <div class="viewport" role="region" tabindex="0" aria-label="Drawing area">
        <svg class="authoring-canvas" role="group" aria-label="Interactive fixation authoring canvas"></svg>
      </div>
      <div class="duration-popover" role="status" hidden>
        <span>Shorter</span><strong></strong><span>Longer</span>
      </div>
      <div class="empty" id="authoring-empty" hidden>
        <svg width="114" height="48" viewBox="0 0 114 48" aria-hidden="true">
          <path d="M11 33 L53 12 L101 29" stroke="#688cb7" stroke-width="2" fill="none"/>
          <circle cx="11" cy="33" r="8" fill="#225b9e"/>
          <circle cx="53" cy="12" r="11" fill="#225b9e"/>
          <circle cx="101" cy="29" r="9" fill="#b3540e"/>
        </svg>
        <strong>Click anywhere to place your first fixation</strong>
        <span>Hold until you see the duration, then drag right for longer or left for shorter.</span>
      </div>
    </div>
    <p class="hint" id="authoring-hint"></p>
  </div>
</div>
</div>
"""

_CSS = """
:host {display:block;color:var(--st-text-color);font-family:var(--st-font);
  --accent:var(--st-primary-color,#1f77b4);--line:var(--st-border-color,#adb5bd)}
[hidden] {display:none !important}
.tools,.tools [role=group] {display:flex;align-items:center;gap:.4rem;flex-wrap:wrap}
.tools {gap:.5rem .8rem;font-size:.9rem}
.tools [role=group] {gap:0}
.tools [role=group] button:not(:last-child) {border-top-right-radius:0;border-bottom-right-radius:0}
.tools [role=group] button+button {margin-left:-1px;border-top-left-radius:0;border-bottom-left-radius:0}
.zoom {margin-inline-start:auto}
.zoom span {margin-inline-end:.5rem}
.summary {font-variant-numeric:tabular-nums}
button {font:inherit;color:inherit;background:var(--st-background-color);
  border:1px solid var(--line);border-radius:.45rem;min-height:2.25rem;padding:.25rem .65rem;
  box-sizing:border-box}
button {cursor:pointer}
button:hover:enabled,button[aria-pressed=true] {border-color:var(--accent);position:relative}
button[aria-pressed=true] {background:color-mix(in srgb,var(--accent) 14%,var(--st-background-color));
  font-weight:600;z-index:1}
button:focus-visible {z-index:2;position:relative;outline:2px solid var(--accent);outline-offset:2px}
button:disabled {opacity:.55;cursor:default}
.hint {margin:.5rem 0 0;min-height:var(--under);font-size:.88rem;line-height:1.45;
  color:color-mix(in srgb,currentColor 78%,transparent)}
/* What is under the canvas and under the tables is equally tall, so that both
   end at the same height. */
.work {--under:2.6rem;display:flex;gap:.8rem;margin-top:.6rem}
.canvas {flex:1;min-width:0}
.panel {position:relative;flex:0 0 27.5rem}
/* As tall as the canvas, so that nothing under them moves with the rows. */
.tables {position:absolute;inset:0;display:flex;flex-direction:column;align-items:flex-start}
.tables>* {box-sizing:border-box;max-width:100%}
.panel-toggle {display:flex;align-items:center;padding:.25rem .55rem}
.tabs {display:flex;gap:.3rem;width:100%;flex:none;border-bottom:1px solid var(--line)}
.tabs button {border:0;border-bottom:2px solid transparent;border-radius:.45rem .45rem 0 0;font-size:.9rem}
.tabs button[aria-selected=true] {border-bottom-color:var(--accent);font-weight:600;color:var(--accent)}
.rows {position:relative;flex:1 1 0;min-height:0;overflow:auto;width:100%;border:1px solid var(--line);
  border-top:0;border-radius:0 0 .45rem .45rem}
.rows p {margin:0;padding:.8rem;font-size:.9rem}
table {border-collapse:collapse;width:100%;table-layout:fixed;font-size:.88rem;font-variant-numeric:tabular-nums}
th {position:sticky;top:0;z-index:1;text-align:right;vertical-align:bottom;font-weight:600;
  line-height:1.2;padding:.4rem .3rem;background:var(--st-secondary-background-color,#f4f6fa)}
th:nth-child(2) {text-align:left}
.fixation-table th:first-child {width:2.9rem}
.fixation-table th:nth-child(2) {width:34%}
.fixation-table th:last-child {width:2rem;padding:0}
.word-table th {font-size:.82rem;padding-inline:.2rem}
.word-table th:nth-child(n+3) {padding-right:.3rem}
.word-table th:first-child {width:1.6rem}
.word-table th:nth-child(2) {width:17%}
.word-table th:nth-child(7),.word-table th:nth-child(8) {width:4rem}
td {padding:0;border-top:1px solid color-mix(in srgb,var(--line) 55%,transparent)}
td.number {text-align:right;padding:0 .3rem}
td.word {padding:0 .3rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
tbody tr {height:2.05rem;cursor:pointer}
tbody tr:hover {background:color-mix(in srgb,var(--accent) 6%,transparent)}
tbody tr[aria-selected=true] {background:color-mix(in srgb,var(--accent) 16%,transparent)}
td input {font:inherit;color:inherit;background:transparent;border:1px solid transparent;
  border-radius:.3rem;box-sizing:border-box;width:100%;height:1.9rem;padding:0 .25rem}
td input {text-align:right;appearance:textfield;-moz-appearance:textfield}
td input::-webkit-inner-spin-button,td input::-webkit-outer-spin-button {appearance:none;margin:0}
td input:hover {border-color:var(--line)}
td input:focus {outline:2px solid var(--accent);outline-offset:-1px;
  background:var(--st-background-color)}
td input:invalid {outline-color:#b42318}
.remove {min-height:0;width:1.6rem;height:1.6rem;padding:0;border-color:transparent;background:transparent;opacity:.6}
.remove:hover,.remove:focus-visible {opacity:1}
.fixations-tools,.words-tools {display:flex;gap:.4rem;margin-top:.5rem;min-height:var(--under);
  flex:none;align-items:flex-start;font-size:.88rem}
.spoken {position:absolute;right:0;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
.board {position:relative}
.viewport {overflow:auto;max-height:55vh;background:white;border:1px solid #adb5bd;border-radius:.55rem}
.empty {position:absolute;inset:1px;display:flex;flex-direction:column;gap:.3rem;border-radius:.55rem;
  align-items:center;justify-content:center;text-align:center;padding:.5rem;color:#465569;
  background:radial-gradient(#dce4ed .9px,transparent 1px) center/20px 20px;pointer-events:none}
.empty strong {color:#203752;font-size:1.1rem}
.empty svg {margin-bottom:.45rem;flex-shrink:0}
.board:has(.placement) .empty {display:none}
.placement {pointer-events:none}
.authoring-canvas {display:block;-webkit-user-select:none; user-select:none;cursor:crosshair}
.authoring-canvas.edit-mode {cursor:default}
.fixation {-webkit-touch-callout:none;cursor:grab}
.edit-mode .fixation {touch-action:none}
.authoring-canvas .fixation.timing {cursor:ew-resize;outline:2px solid #1465a6;outline-offset:4px;border-radius:50%}
.duration-popover {position:absolute;pointer-events:none;display:flex;align-items:center;gap:.75rem;
  background:#182e46;color:#e2efff;box-shadow:0 2px 8px #10284033;border-radius:.5rem;
  font-size:.82rem;padding:.4rem .65rem;white-space:nowrap}
.duration-popover strong {color:white;font-size:1rem;font-variant-numeric:tabular-nums}
.duration-popover span:first-child::before {content:'← '}
.duration-popover span:last-child::after {content:' →'}
.duration-popover.vertical span:first-child::before {content:'↓ '}
.duration-popover.vertical span:last-child::after {content:' ↑'}
.handle {fill:white;stroke:#00645f;stroke-width:2.5;touch-action:none}
.handle:hover {fill:#dceeff}
.handle.duration {stroke:#9e470b;cursor:ew-resize}
.handle.falling {cursor:nwse-resize}
.handle.rising {cursor:nesw-resize}
.replaying .handle {display:none}
.word-box {fill:#f7f9fc;stroke:#bbc9da}
.hide-boxes .word-box {fill:transparent;stroke:none}
.hide-saccades .path,.hide-numbers .order {display:none}
.authoring-canvas:not(.replaying) .word-box.assigned {fill:#fff1dc;stroke:#9e470b;stroke-width:2}
.edit-mode .word-box {cursor:grab}
.word-box:hover,
.word-box:focus-visible {fill:#dceeff;stroke:#185994;stroke-width:2}
.authoring-canvas:not(.replaying) .word-box.inspected {fill:#dcf5f2;stroke:#00645f;stroke-width:3;stroke-dasharray:6 3}
.word-label {fill:#182535;font:calc(18px * var(--letter-scale)) sans-serif;dominant-baseline:middle;pointer-events:none}
.path {fill:none;stroke:#5a79a5;stroke-width:2;pointer-events:none}
.fixation {fill:#225b9e;fill-opacity:.85;stroke:white;stroke-width:2}
.authoring-canvas:not(.replaying) .fixation.inspected {fill:#00645f;stroke:#003b37;stroke-width:3;stroke-dasharray:4 2}
.authoring-canvas:not(.replaying) .fixation.selected,.fixation.playing {fill:#9e470b;stroke:#172330;stroke-width:3}
.fixation:focus-visible {stroke:#101722;stroke-width:4}
.order {fill:white;font:bold calc(13px * var(--letter-scale)) sans-serif;dominant-baseline:middle;text-anchor:middle;pointer-events:none}
@media (max-width: 900px) {
  .work {--under:0;flex-direction:column;align-items:stretch}
  .panel {flex-basis:auto}
  .tables {position:static}
  .rows {flex:none;max-height:30vh}
}
@media (max-width: 650px) {
  .zoom {margin-inline-start:0}
  .summary {order:1}
  .empty svg {display:none}
  .empty strong {font-size:1rem}
  .viewport {max-height:36vh}
}
"""

_SCRIPTS = ("edits", "gestures", "tables", "menus", "editor")


def _spatial_editor() -> ComponentRenderer:
    """Register once per script run (the v2 registry is run-scoped in AppTest)."""
    return st.components.v2.component(
        "scanpath_authoring_canvas",
        html=_HTML,
        css=_CSS,
        js="\n".join(
            [
                context_menu.MENU_JS,
                *(js_assets.read(f"authoring/{name}.js") for name in _SCRIPTS),
            ]
        ),
    )


def _records(frame: pd.DataFrame, whole: tuple[str, ...]) -> list[dict[str, Any]]:
    """The rows for the browser: blanks as ``None``, IDs as whole numbers."""
    rows = frame.astype(object).where(frame.notna(), None).to_dict("records")
    return [
        {
            str(key): int(value) if key in whole and value is not None else value
            for key, value in row.items()
        }
        for row in rows
    ]


def sent_edits() -> object:
    """What the canvas last sent: the edits it had no answer to by then."""
    canvas = st.session_state.get(CANVAS_KEY)
    return canvas.get("edits") if isinstance(canvas, Mapping) else None


def render_authoring_canvas(
    words: pd.DataFrame,
    events: pd.DataFrame,
    *,
    canvas_width: int,
    canvas_height: int,
    margin: int,
    placed_words: bool,
    document: int,
    applied: int,
    history: tuple[int, int],
    right_to_left: bool,
    letter_scale: float,
    on_edits: Callable[[object], None],
) -> None:
    """Draw the canvas and its tables; ``on_edits`` gets what is edited there.

    ``document`` names the drawing, and an edit numbered up to ``applied`` is
    already in ``events`` and ``words``. ``history`` counts the steps there are to
    undo and to redo. ``letter_scale``
    (`authoring.letter_scale`) sizes the labels and markers to the drawing's
    letters.
    """
    word_fields = ["word_id", "text", "x", "y", "width", "height"]
    rows = events[_EVENT_FIELDS].apply(pd.to_numeric, errors="coerce")
    rows["duration_ms"] = rows["duration_ms"].where(rows["duration_ms"] > 0)
    rows["duration_ms"] = rows["duration_ms"].fillna(DEFAULT_DURATION_MS)

    _spatial_editor()(
        key=CANVAS_KEY,
        data={
            "words": _records(words[word_fields], ("word_id",)),
            "events": _records(
                rows.sort_values("order_in_trial", kind="stable"),
                ("fixation_id", "order_in_trial", "word_id"),
            ),
            "placed_words": placed_words,
            "default_duration_ms": DEFAULT_DURATION_MS,
            "min_word_size": MIN_WORD_SIZE,
            "min_canvas_height": MIN_CANVAS_HEIGHT,
            "margin": margin,
            "marker_size": {
                "duration": DEFAULT_MARKER_DURATION_RANGE,
                "diameter": [letter_scale * size for size in _DIAMETERS],
            },
            "menu_copy_header": context_menu.MENU_COPY_HEADER,
            "right_to_left": right_to_left,
            "letter_scale": letter_scale,
            "document": document,
            "applied": applied,
            "history": history,
            "canvas_width": canvas_width,
            "canvas_height": canvas_height,
        },
        on_edits_change=lambda: on_edits(sent_edits()),
        height="content",
    )
