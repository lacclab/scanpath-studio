"""Bidirectional browser canvas for the authoring document."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

import pandas as pd
import streamlit as st

if TYPE_CHECKING:
    from streamlit.components.v2.types import ComponentRenderer

_HTML = """
<div class="tools">
  <div class="modes" role="group" aria-label="Canvas mode">
    <button class="draw" type="button">Draw</button>
    <button class="edit" type="button">Select &amp; move</button>
  </div>
  <button class="preview" type="button">Play preview</button>
  <span class="summary" role="status"></span>
  <div class="zoom" role="group" aria-label="Zoom">
    <span aria-hidden="true">Zoom</span>
    <button type="button" data-zoom="fit">Fit</button><button type="button" data-zoom="1">100%</button><button type="button" data-zoom="1.5">150%</button><button type="button" data-zoom="2">200%</button>
  </div>
</div>
<div class="board">
  <div class="viewport" role="region" tabindex="0" aria-label="Drawing area">
    <svg class="authoring-canvas" role="group" aria-label="Interactive fixation authoring canvas"></svg>
  </div>
  <div class="empty" id="authoring-empty" hidden>
    <svg width="114" height="48" viewBox="0 0 114 48" aria-hidden="true">
      <path d="M11 33 L53 12 L101 29" stroke="#688cb7" stroke-width="2" fill="none"/>
      <circle cx="11" cy="33" r="8" fill="#225b9e"/>
      <circle cx="53" cy="12" r="11" fill="#225b9e"/>
      <circle cx="101" cy="29" r="9" fill="#b3540e"/>
    </svg>
    <strong>Click anywhere to place your first fixation</strong>
    <span>Each click marks a pause in the reader’s gaze.</span>
  </div>
</div>
<p class="hint" id="authoring-hint"></p>
<div class="tools selection" hidden>
  <label>Fixation <select class="visits"></select></label>
  <label>Duration (ms) <input class="duration" type="number" min="1" step="any"></label>
  <label>Target word <select class="target"></select></label>
  <button type="button" class="delete">Delete selected</button>
</div>
"""

_CSS = """
:host {display:block;color:var(--st-text-color);font-family:var(--st-font);
  --accent:var(--st-primary-color,#1f77b4);--line:var(--st-border-color,#adb5bd)}
[hidden] {display:none !important}
.tools,.tools [role=group],label {display:flex;align-items:center;gap:.4rem;flex-wrap:wrap}
.tools {gap:.5rem .8rem;font-size:.9rem}
.tools [role=group] {gap:0}
.tools [role=group] button:not(:last-child) {border-top-right-radius:0;border-bottom-right-radius:0}
.tools [role=group] button+button {margin-left:-1px;border-top-left-radius:0;border-bottom-left-radius:0}
.zoom {margin-inline-start:auto}
.zoom span {margin-inline-end:.5rem}
.summary {font-variant-numeric:tabular-nums}
button,select,input {font:inherit;color:inherit;background:var(--st-background-color);
  border:1px solid var(--line);border-radius:.45rem;min-height:2.25rem;padding:.25rem .65rem;
  box-sizing:border-box}
button,select {cursor:pointer}
button:hover:enabled,button[aria-pressed=true] {border-color:var(--accent);position:relative}
button[aria-pressed=true] {background:color-mix(in srgb,var(--accent) 14%,var(--st-background-color));
  font-weight:600;z-index:1}
button:focus-visible {z-index:2;position:relative;outline:2px solid var(--accent);outline-offset:2px}
button:disabled,input:disabled,select:disabled {opacity:.55;cursor:default}
.hint {margin:.4rem 0 0;font-size:.92rem}
.hint:empty {display:none}
.board {position:relative;margin-top:.6rem}
.viewport {overflow:auto;max-height:55vh;background:white;border:1px solid #adb5bd;border-radius:.55rem}
.empty {position:absolute;inset:1px;display:flex;flex-direction:column;gap:.3rem;border-radius:.55rem;
  align-items:center;justify-content:center;text-align:center;padding:.5rem;color:#465569;
  background:radial-gradient(#dce4ed .9px,transparent 1px) center/20px 20px;pointer-events:none}
.empty strong {color:#203752;font-size:1.1rem}
.empty svg {margin-bottom:.45rem;flex-shrink:0}
.authoring-canvas {display:block;user-select:none;cursor:crosshair}
.authoring-canvas.edit-mode {cursor:default}
.authoring-canvas.locked {cursor:default}
.edit-mode .fixation {cursor:grab;touch-action:none}
.word-box {fill:#f7f9fc;stroke:#bbc9da}
.authoring-canvas:not(.edit-mode,.locked) .word-box:hover,
.word-box:focus-visible {fill:#dceeff;stroke:#185994;stroke-width:2}
.word-label {fill:#182535;font:18px sans-serif;dominant-baseline:middle;pointer-events:none}
.path {fill:none;stroke:#5a79a5;stroke-width:2;pointer-events:none}
.fixation {fill:#225b9e;fill-opacity:.85;stroke:white;stroke-width:2}
.authoring-canvas:not(.replaying) .fixation.selected,.fixation.playing {fill:#9e470b;stroke:#172330;stroke-width:3}
.fixation:focus-visible {stroke:#101722;stroke-width:4}
.order {fill:white;font:bold 13px sans-serif;dominant-baseline:middle;text-anchor:middle;pointer-events:none}
.selection {margin:.5rem 0;gap:.45rem 1rem}
.selection label {max-width:100%}
select {max-width:min(15rem,100%);text-overflow:ellipsis}
.duration {width:6rem}
@media (max-width: 650px) {
  .zoom {margin-inline-start:0}
  .summary {order:1}
  .empty svg {display:none}
  .empty strong {font-size:1rem}
  .viewport {max-height:36vh}
  .selection label {justify-content:space-between;width:100%}
  .selection select {max-width:65%}
}
"""

_JS = r"""
export default function (component) {
    const { data, parentElement, setTriggerValue } = component;
    const get = selector => parentElement.querySelector(selector);
    const svg = get('.authoring-canvas');
    const visits = get('.visits'), duration = get('.duration'), preview = get('.preview');
    const events = data.events, words = data.words;
    // A second click can arrive while Streamlit is applying the first.
    // Send the next edit when the server mounts the updated table revision.
    const state = svg.editorState ??= { mode: 'draw', pending: [], sent: null };
    clearTimeout(state.timer);
    const sendNext = () => {
        if (state.sent === null && state.pending.length && data.editable) {
            state.sent = data.revision;
            setTriggerValue('event', state.pending.shift());
        }
        // Wait for the new selection and coordinates before editing them.
        // Further clicks on the canvas can still queue up.
        get('.selection').inert = state.sent !== null;
    };
    if (state.sent !== data.revision)
        state.sent = null;
    const emit = event => { state.pending.push(event); sendNext(); };
    const make = (tag, attrs, text) => {
        const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
        for (const [key, value] of Object.entries(attrs))
            node.setAttribute(key, value);
        if (text != null)
            node.textContent = text;
        svg.appendChild(node);
        return node;
    };
    const point = e => {
        const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(svg.getScreenCTM().inverse());
        return { x: Math.round(p.x * 10) / 10, y: Math.round(p.y * 10) / 10 };
    };
    const width = data.canvas_width, height = data.canvas_height;
    const focusedWord = svg.querySelector('.word-box:focus')?.dataset.wordId;
    svg.replaceChildren();
    svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
    const zoomButtons = [...parentElement.querySelectorAll('.zoom button')];
    const viewport = get('.viewport');
    const resize = () => {
        const value = state.zoom ?? (viewport.clientWidth < 0.7 * width ? '1' : 'fit');
        for (const button of zoomButtons)
            button.setAttribute('aria-pressed', button.dataset.zoom === value);
        svg.style.width = value === 'fit' ? '100%' : `${width * Number(value)}px`;
        svg.style.aspectRatio = `${width} / ${height}`;
        if (data.right_to_left !== state.wasRTL || value !== state.lastZoom)
            viewport.scrollLeft = data.right_to_left ? viewport.scrollWidth : 0;
        state.wasRTL = data.right_to_left;
        state.lastZoom = value;
    };
    for (const button of zoomButtons)
        button.onclick = () => { state.zoom = button.dataset.zoom; resize(); };
    resize();
    state.observer?.disconnect();
    state.observer = new ResizeObserver(resize);
    state.observer.observe(viewport);
    const blank = !words.length && !events.length;
    const hint = () => {
        if (!data.editable)
            return 'Fix the errors in the Fixation table below to continue drawing.';
        if (blank)
            return '';
        if (state.mode === 'edit')
            return words.length
                ? 'Drag a fixation to move it. Its target stays the same unless you change Target word below.'
                : 'Drag a fixation to move it. Use the Fixation list to select overlapping markers.';
        if (!events.length)
            return 'Click a word to place your first fixation. Use the arrow keys and Enter to draw with the keyboard.';
        if (!words.length)
            return 'Click to add the next fixation. Choose Select & move to adjust a marker.';
        return 'Click the next word, revisit a word, or click between words for a fixation without a target.';
    };
    const mode = value => {
        state.mode = value;
        get('.draw').setAttribute('aria-pressed', value === 'draw');
        get('.edit').setAttribute('aria-pressed', value === 'edit');
        svg.classList.toggle('edit-mode', value === 'edit');
        get('.hint').textContent = hint();
        for (const box of svg.querySelectorAll('.word-box'))
            box.setAttribute('aria-disabled', value !== 'draw' || !data.editable);
        get('.word-box')?.setAttribute('tabindex', value === 'draw' && data.editable ? 0 : -1);
    };
    get('.empty').hidden = !blank || !data.editable;
    viewport.setAttribute('aria-describedby', get('.empty').hidden ? 'authoring-hint' : 'authoring-empty');
    svg.classList.toggle('locked', !data.editable);
    get('.edit').disabled = !events.length || !data.editable;
    get('.draw').disabled = !data.editable;
    get('.draw').onclick = () => mode('draw');
    get('.edit').onclick = () => mode('edit');
    const total = events.reduce((sum, e) => sum + e.duration_ms, 0);
    get('.summary').textContent = `${events.length} fixation${events.length === 1 ? '' : 's'}`
        + (events.length ? ` · ${total.toLocaleString()} ms` : '');
    // Isolate right-to-left words so they don't pull the duration to the
    // other side of the word in a numbered option.
    const labels = new Map(words.map(w => [Number(w.word_id),
        data.right_to_left ? `\u2068${w.text}\u2069` : w.text]));
    const target = get('.target');
    target.replaceChildren(new Option('No target word', ''));
    for (const w of words) {
        target.add(new Option(`${w.word_id}. ${labels.get(w.word_id)}`, w.word_id));
        const box = make('rect', { class: 'word-box', x: w.x, y: w.y, width: w.width, height: w.height,
            rx: 4, role: 'button', tabindex: -1, 'data-word-id': w.word_id,
            'aria-label': `Add fixation on word ${w.word_id}, ${w.text}` });
        box.onkeydown = ev => {
            if (!data.editable || state.mode !== 'draw')
                return;
            if (ev.key === 'Enter' || ev.key === ' ') {
                ev.preventDefault();
                emit({ type: 'add', x: w.x + w.width / 2, y: w.y + w.height / 2, word_id: w.word_id });
            } else if (ev.key === 'ArrowLeft' || ev.key === 'ArrowRight') {
                ev.preventDefault();
                const step = (ev.key === 'ArrowRight') !== data.right_to_left ? 1 : -1;
                get(`[data-word-id="${w.word_id + step}"]`)?.focus();
            }
        };
        make('text', { class: 'word-label', direction: data.right_to_left ? 'rtl' : 'ltr',
            'text-anchor': 'middle', x: w.x + w.width / 2, y: w.y + w.height / 2 }, w.text);
    }
    // An empty path has nothing to select. A click should draw again after a clear.
    mode(events.length ? state.mode : 'draw');
    if (focusedWord)
        get(`[data-word-id="${focusedWord}"]`)?.focus({ preventScroll: true });
    const path = make('polyline', { class: 'path', points: events.map(e => `${e.x},${e.y}`).join(' ') });
    visits.replaceChildren(new Option('Select a fixation', ''));
    // Pan only the drawing area. Scrolling the page would move the controls
    // out of reach when a long passage plays back.
    const reveal = circle => {
        const bounds = viewport.getBoundingClientRect();
        const dot = circle.getBoundingClientRect();
        if (dot.left < bounds.left || dot.right > bounds.right)
            viewport.scrollLeft += (dot.left + dot.right - bounds.left - bounds.right) / 2;
        if (dot.top < bounds.top || dot.bottom > bounds.bottom)
            viewport.scrollTop += (dot.top + dot.bottom - bounds.top - bounds.bottom) / 2;
    };
    const markers = new Map();
    for (const [index, e] of events.entries()) {
        const id = e.fixation_id, order = e.order_in_trial;
        const word = labels.get(e.word_id);
        const description = `${order}. ${word ?? 'No target word'} · ${e.duration_ms} ms (ID ${id})`;
        visits.add(new Option(description, id));
        const circle = make('circle', { class: 'fixation', cx: e.x, cy: e.y, r: e.diameter / 2, tabindex: 0,
            role: 'button', 'aria-pressed': id === data.selected_fixation_id,
            'aria-label': description, 'data-fixation-id': id });
        circle.append(make('title', {}, description));
        const label = make('text', { class: 'order', x: e.x, y: e.y }, order);
        markers.set(id, { circle, label });
        const move = (x, y) => {
            const point = path.points.getItem(index);
            point.x = x;
            point.y = y;
            circle.setAttribute('cx', x);
            circle.setAttribute('cy', y);
            label.setAttribute('x', x);
            label.setAttribute('y', y);
        };
        let start;
        circle.onpointerdown = ev => {
            if (state.mode !== 'edit' || !data.editable)
                return;
            start = point(ev);
            circle.setPointerCapture(ev.pointerId);
        };
        circle.onpointermove = ev => {
            if (!start)
                return;
            const { x, y } = point(ev);
            move(x, y);
        };
        circle.onpointercancel = () => {
            start = null;
            move(e.x, e.y);
        };
        circle.onpointerup = ev => {
            if (!start)
                return;
            const pos = point(ev);
            emit(Math.hypot(pos.x - start.x, pos.y - start.y) > 2
                ? { type: 'move', fixation_id: id, ...pos } : { type: 'select', fixation_id: id });
            start = null;
        };
        circle.onkeydown = ev => {
            if (!data.editable)
                return;
            if (ev.key === 'Enter' || ev.key === ' ') {
                ev.preventDefault();
                emit({ type: 'select', fixation_id: id });
            }
            if (ev.key === 'Delete' || ev.key === 'Backspace') {
                ev.preventDefault();
                emit({ type: 'delete', fixation_id: id });
            }
        };
    }
    svg.onclick = ev => {
        if (!data.editable || state.mode !== 'draw')
            return;
        const { x, y } = point(ev);
        const w = words.find(w => w.x <= x && x < w.x + w.width && w.y <= y && y < w.y + w.height);
        emit({ type: 'add', x, y, word_id: w?.word_id ?? null });
    };
    const selected = events.find(e => e.fixation_id === data.selected_fixation_id);
    const editable = Boolean(selected) && data.editable;
    get('.selection').hidden = !events.length;
    target.parentElement.hidden = !words.length;
    target.disabled = !editable;
    target.value = selected?.word_id ?? '';
    // A table row can derive its coordinates from a word. Keep the visible
    // position even when that target is cleared or changed on the canvas.
    target.onchange = () => { if (selected)
        emit({ type: 'update', fixation_id: selected.fixation_id, x: selected.x, y: selected.y,
            word_id: target.value ? Number(target.value) : null }); };
    visits.disabled = !events.length || !data.editable;
    visits.value = selected?.fixation_id ?? '';
    visits.onchange = () => {
        if (visits.value) {
            const fixation_id = Number(visits.value);
            reveal(markers.get(fixation_id).circle);
            emit({ type: 'select', fixation_id });
        }
    };
    duration.disabled = !editable;
    duration.value = selected?.duration_ms ?? '';
    duration.onchange = () => {
        if (selected && duration.value && duration.reportValidity())
            emit({ type: 'update', fixation_id: selected.fixation_id, duration_ms: duration.valueAsNumber });
        else
            duration.value = selected?.duration_ms ?? '';
    };
    get('.delete').disabled = !editable;
    get('.delete').onclick = () => { if (selected)
        emit({ type: 'delete', fixation_id: selected.fixation_id }); };
    if (selected) {
        const marker = markers.get(selected.fixation_id);
        marker.circle.classList.add('selected');
        svg.append(marker.circle, marker.label);
    }
    let playing = null;
    svg.classList.remove('replaying');
    const stop = () => {
        clearTimeout(state.timer);
        playing?.remove();
        playing = null;
        svg.classList.remove('replaying');
        preview.textContent = 'Play preview';
    };
    preview.textContent = 'Play preview';
    preview.disabled = !events.length;
    preview.onclick = () => {
        if (playing) {
            stop();
            return;
        }
        const play = i => {
            playing?.remove();
            if (i === events.length) {
                stop();
                return;
            }
            svg.classList.add('replaying');
            const marker = markers.get(events[i].fixation_id);
            reveal(marker.circle);
            playing = make('g', { 'pointer-events': 'none', 'aria-hidden': true });
            const dot = marker.circle.cloneNode();
            dot.removeAttribute('tabindex');
            dot.removeAttribute('data-fixation-id');
            dot.setAttribute('class', 'fixation playing');
            playing.append(dot, marker.label.cloneNode(true));
            preview.textContent = `Stop preview (${i + 1}/${events.length})`;
            state.timer = setTimeout(() => play(i + 1), events[i].duration_ms);
        };
        play(0);
    };
    sendNext();
    return () => {
        clearTimeout(state.timer);
        state.observer.disconnect();
    };
}
"""


def _spatial_editor() -> ComponentRenderer:
    """Register once per script run (the v2 registry is run-scoped in AppTest)."""
    return st.components.v2.component(
        "scanpath_authoring_canvas",
        html=_HTML,
        css=_CSS,
        js=_JS,
    )


def render_authoring_canvas(
    words: pd.DataFrame,
    events: pd.DataFrame,
    *,
    canvas_width: int,
    canvas_height: int,
    selected_fixation_id: int | None,
    revision: int,
    editable: bool,
    source: str,
    right_to_left: bool,
) -> Mapping[str, Any] | None:
    """Mount the editor and return its compact ``result.event`` trigger value."""
    from .plots import compute_marker_sizes

    word_fields = ["word_id", "text", "line_idx", "x", "y", "width", "height"]
    event_fields = ["fixation_id", "order_in_trial", "x", "y", "duration_ms", "word_id"]
    rows = events[event_fields].copy()
    rows["diameter"] = (
        compute_marker_sizes(rows["duration_ms"], size_range=(20, 38))
        if not rows.empty
        else []
    )
    records = rows.astype(object).where(rows.notna(), None).to_dict("records")
    result = _spatial_editor()(
        key=f"authoring_spatial_editor_{source}",
        data={
            "words": words[word_fields].to_dict("records") if not words.empty else [],
            "events": records,
            "right_to_left": right_to_left,
            "revision": revision,
            "editable": editable,
            "canvas_width": canvas_width,
            "canvas_height": canvas_height,
            "selected_fixation_id": selected_fixation_id,
        },
        on_event_change=lambda: None,
        height="content",
    )
    return getattr(result, "event", None)
