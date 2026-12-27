"""Bidirectional browser canvas for the authoring document."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

import pandas as pd
import streamlit as st

from ..figures.authoring import DEFAULT_DURATION_MS
from ..figures.figure_style import DEFAULT_MARKER_DURATION_RANGE
from ..shared import js_assets
from . import context_menu

if TYPE_CHECKING:
    from streamlit.components.v2.types import ComponentRenderer

_DIAMETERS = (20, 38)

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
  <button class="layers" type="button" aria-haspopup="menu" aria-expanded="false">Layers <span aria-hidden="true">▾</span></button>
</div>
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
<div class="tips" id="authoring-hint">
  <span class="hint"></span>
  <span class="shortcuts"></span>
</div>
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
.tips {margin-top:.4rem;font-size:.92rem;display:flex;flex-wrap:wrap;gap:.2rem 1rem}
.shortcuts {color:color-mix(in srgb,currentColor 78%,transparent);margin-inline-start:auto}
.board {position:relative;margin-top:.6rem}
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
.authoring-canvas.locked {cursor:default}
.authoring-canvas:not(.locked) .fixation {-webkit-touch-callout:none}
.edit-mode .fixation {cursor:grab;touch-action:none}
.authoring-canvas .fixation.timing {cursor:ew-resize;outline:2px solid #1465a6;outline-offset:4px;border-radius:50%}
.duration-popover {position:absolute;pointer-events:none;display:flex;align-items:center;gap:.75rem;
  background:#182e46;color:#e2efff;box-shadow:0 2px 8px #10284033;border-radius:.5rem;
  font-size:.82rem;padding:.4rem .65rem;white-space:nowrap}
.duration-popover strong {color:white;font-size:1rem;font-variant-numeric:tabular-nums}
.duration-popover span:first-child::before {content:'← '}
.duration-popover span:last-child::after {content:' →'}
.duration-popover.vertical span:first-child::before {content:'↓ '}
.duration-popover.vertical span:last-child::after {content:' ↑'}
.word-box {fill:#f7f9fc;stroke:#bbc9da}
.hide-boxes .word-box {fill:transparent;stroke:none}
.hide-saccades .path,.hide-numbers .order {display:none}
.authoring-canvas:not(.replaying) .word-box.assigned {fill:#fff1dc;stroke:#9e470b;stroke-width:2}
.edit-mode:not(.locked) .word-box {cursor:pointer}
.authoring-canvas:not(.locked) .word-box:hover,
.word-box:focus-visible {fill:#dceeff;stroke:#185994;stroke-width:2}
.authoring-canvas:not(.replaying) .word-box.inspected {fill:#dcf5f2;stroke:#00645f;stroke-width:3;stroke-dasharray:6 3}
.word-label {fill:#182535;font:calc(18px * var(--letter-scale)) sans-serif;dominant-baseline:middle;pointer-events:none}
.path {fill:none;stroke:#5a79a5;stroke-width:2;pointer-events:none}
.fixation {fill:#225b9e;fill-opacity:.85;stroke:white;stroke-width:2}
.authoring-canvas:not(.replaying) .fixation.inspected {fill:#00645f;stroke:#003b37;stroke-width:3;stroke-dasharray:4 2}
.authoring-canvas:not(.replaying) .fixation.selected,.fixation.playing {fill:#9e470b;stroke:#172330;stroke-width:3}
.fixation:focus-visible {stroke:#101722;stroke-width:4}
.order {fill:white;font:bold calc(13px * var(--letter-scale)) sans-serif;dominant-baseline:middle;text-anchor:middle;pointer-events:none}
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
    // Opening an existing drawing should let the user pick a marker
    // without adding another visit on top of it.
    const state = svg.editorState ??= { mode: events.length ? 'edit' : 'draw', pending: [], sent: null };
    // Streamlit can update the data on the same SVG without unmounting it.
    // Retire listeners and pending holds before replacing their markers.
    state.dispose?.();
    const menu = installMenu();
    const sendNext = () => {
        if (state.sent === null && state.pending.length && data.editable) {
            state.sent = data.revision;
            setTriggerValue('event', state.pending.shift());
        }
        // Wait for the new selection and coordinates before editing them.
        // Further clicks on the canvas can still queue up.
        get('.selection').inert = state.sent !== null;
        syncDownload();
    };
    // The download button is drawn after this canvas, in the same script run.
    // Until its own update arrives it still asks for the previous draft, whose
    // file the server may already have dropped. The note drawn right after the
    // button names the revision both were drawn for: a click before that matches
    // the canvas is kept, and made once it does and every queued edit is in. A
    // click kept for long is dropped, so it can't save a file after the user has
    // moved on.
    const DOWNLOAD = '[class*="st-key-author_download_"]';
    const downloadReady = () => state.sent === null
        && [...document.querySelectorAll('[class*="st-key-author_draft_r"]')].some(note =>
            note.classList.contains('st-key-author_draft_r' + data.revision));
    const holdDownload = ev => {
        if (!ev.target.closest?.(DOWNLOAD) || downloadReady()) return;
        ev.preventDefault();
        ev.stopPropagation();
        state.downloadHeld = performance.now();
    };
    const syncDownload = () => {
        if (!state.downloadHeld || !downloadReady()) return;
        const recent = performance.now() - state.downloadHeld < 10000;
        state.downloadHeld = null;
        if (recent) document.querySelector(DOWNLOAD + ' button')?.click();
    };
    document.addEventListener('click', holdDownload, true);
    const downloadWatch = new MutationObserver(syncDownload);
    downloadWatch.observe(document.body, {
        subtree: true, childList: true, attributes: true, attributeFilter: ['class'],
    });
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
    const wordAt = ({ x, y }) =>
        words.find(w => w.x <= x && x < w.x + w.width && w.y <= y && y < w.y + w.height);
    const width = data.canvas_width, height = data.canvas_height;
    const focusedWord = svg.querySelector('.word-box:focus')?.dataset.wordId;
    svg.replaceChildren();
    svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
    svg.style.setProperty('--letter-scale', data.letter_scale);
    const zoomButtons = [...parentElement.querySelectorAll('.zoom button')];
    const viewport = get('.viewport');
    const resize = () => {
        // Fit as long as the letters stay readable.
        const readable = viewport.clientWidth * data.letter_scale >= 0.7 * width;
        const value = state.zoom ?? (readable ? 'fit' : '1');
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
    const observer = new ResizeObserver(resize);
    observer.observe(viewport);
    const blank = !words.length && !events.length;
    const hint = () => {
        if (!data.editable)
            return 'Correct the errors in Edit fixation rows to continue drawing.';
        if (blank)
            return '';
        if (state.mode === 'edit' && !events.length)
            return 'Select a word to see its box. Choose Draw to place your first fixation.';
        if (state.mode === 'edit')
            return words.length
                ? 'Click a word to see its fixations. Drag a marker to move it.'
                : 'Drag to move a marker. Use the Fixation list for overlapping visits.';
        if (!events.length)
            return 'Click a word to place your first fixation. Use the arrow keys and Enter to draw with the keyboard.';
        if (!words.length)
            return 'Click to add a fixation. Choose Select & move to reposition it.';
        return 'Click a word to add a visit, or click between words for no target.';
    };
    const mode = value => {
        state.mode = value;
        get('.draw').setAttribute('aria-pressed', value === 'draw');
        get('.edit').setAttribute('aria-pressed', value === 'edit');
        svg.classList.toggle('edit-mode', value === 'edit');
        get('.hint').textContent = hint();
        const drawing = value === 'draw' && data.editable;
        for (const box of svg.querySelectorAll('.word-box')) {
            const id = box.dataset.wordId;
            const word = labels.get(Number(id));
            box.setAttribute('role', data.editable ? 'button' : 'group');
            const action = drawing ? 'Add fixation on word' : data.editable ? 'Inspect word' : 'Word';
            box.setAttribute('aria-label', `${action} ${id}, ${word}`);
            if (data.editable && !drawing)
                box.setAttribute('aria-pressed', Number(id) === data.inspected_word_id);
            else
                box.removeAttribute('aria-pressed');
        }
        // Words still have a menu in Select & move.
        get('.word-box')?.setAttribute('tabindex', 0);
    };
    get('.empty').hidden = !blank || !data.editable;
    get('.tips').hidden = !get('.empty').hidden;
    const menuHint = matchMedia('(pointer: coarse)').matches
        ? 'Hold and release for options.' : 'Right-click for options.';
    get('.shortcuts').textContent = data.editable
        ? 'Hold until the duration appears, then drag to adjust it. ' + menuHint : menuHint;
    viewport.setAttribute('aria-describedby', get('.empty').hidden ? 'authoring-hint' : 'authoring-empty');
    svg.classList.toggle('locked', !data.editable);
    get('.edit').disabled = blank || !data.editable;
    get('.draw').disabled = !data.editable;
    get('.draw').onclick = () => mode('draw');
    get('.edit').onclick = () => mode('edit');
    const total = events.reduce((sum, e) => sum + e.duration_ms, 0);
    const showTotal = (ms, count = events.length) => {
        get('.summary').textContent = `${count} fixation${count === 1 ? '' : 's'}`
            + (count ? ` · ${ms.toLocaleString()} ms` : '');
    };
    showTotal(total);
    // Isolate right-to-left words so they don't pull the duration to the
    // other side of the word in a numbered option.
    const labels = new Map(words.map(w => [Number(w.word_id),
        data.right_to_left ? `\u2068${w.text}\u2069` : w.text]));
    const target = get('.target');
    target.replaceChildren(new Option('No target word', ''));
    for (const w of words) {
        target.add(new Option(`${w.word_id}. ${labels.get(w.word_id)}`, w.word_id));
        const box = make('rect', { class: 'word-box', x: w.x, y: w.y, width: w.width, height: w.height,
            rx: 4, tabindex: -1, 'data-word-id': w.word_id,
            'aria-haspopup': 'menu', 'aria-keyshortcuts': 'Shift+F10' });
        box.onkeydown = ev => {
            if (data.editable && (ev.key === 'Enter' || ev.key === ' ')) {
                ev.preventDefault();
                emit(state.mode === 'draw'
                    ? { type: 'add', x: w.x + w.width / 2, y: w.y + w.height / 2, word_id: w.word_id }
                    : { type: 'inspect_word', word_id: w.word_id });
            } else if (ev.key === 'ArrowLeft' || ev.key === 'ArrowRight') {
                ev.preventDefault();
                const step = (ev.key === 'ArrowRight') !== data.right_to_left ? 1 : -1;
                get(`[data-word-id="${w.word_id + step}"]`)?.focus();
            }
        };
        make('text', { class: 'word-label', direction: data.right_to_left ? 'rtl' : 'ltr',
            'text-anchor': 'middle', x: w.x + w.width / 2, y: w.y + w.height / 2 }, w.text);
    }
    // A table selection lets the next click inspect another word or marker.
    // Only switch on a new selection so Draw stays available during inspection.
    const inspected = get(`[data-word-id="${data.inspected_word_id}"]`);
    const selected = events.find(e => e.fixation_id === data.selected_fixation_id);
    const showWord = inspected && state.inspectedWord !== data.inspected_word_id;
    if (blank || (state.hadEvents && !events.length))
        mode('draw');
    else if (showWord || (data.reveal_selection && selected))
        mode('edit');
    else
        mode(state.mode);
    state.hadEvents = Boolean(events.length);
    state.inspectedWord = data.inspected_word_id;
    if (focusedWord)
        get(`[data-word-id="${focusedWord}"]`)?.focus({ preventScroll: true });
    const path = make('polyline', { class: 'path', points: events.map(e => `${e.x},${e.y}`).join(' ') });
    visits.replaceChildren(new Option('Select a fixation', ''));
    // Pan only the drawing area. Scrolling the page would move the controls
    // out of reach when a long passage plays back.
    const reveal = node => {
        const bounds = viewport.getBoundingClientRect();
        const dot = node.getBoundingClientRect();
        if (dot.left < bounds.left || dot.right > bounds.right)
            viewport.scrollLeft += (dot.left + dot.right - bounds.left - bounds.right) / 2;
        if (dot.top < bounds.top || dot.bottom > bounds.bottom)
            viewport.scrollTop += (dot.top + dot.bottom - bounds.top - bounds.bottom) / 2;
    };
    const markers = new Map();
    // A secondary press (including Control-click on macOS) must never start
    // a drag. A primary press that only dismissed a menu is consumed too.
    const canEdit = ev => ev.isPrimary && ev.button === 0 && !ev.ctrlKey
        && !menu.dismissedBy(ev) && data.editable;
    let allowClick = false, cancelDrag;
    const popover = get('.duration-popover');
    const showPlacement = ({ x, y }) => {
        const group = make('g', { class: 'placement', 'aria-hidden': true });
        const last = events.at(-1);
        if (last) group.append(make('line', { class: 'path', x1: last.x, y1: last.y, x2: x, y2: y }));
        const circle = make('circle', { class: 'fixation selected', cx: x, cy: y });
        group.append(circle, make('text', { class: 'order', x, y }, (last?.order_in_trial ?? 0) + 1));
        return { circle, remove: () => group.remove() };
    };
    svg.onpointerdown = ev => {
        allowClick = canEdit(ev);
        if (!allowClick) return;
        const marker = markers.get(Number(ev.target.dataset.fixationId));
        const editing = state.mode === 'edit';
        if (editing && !marker) return;
        const pos = point(ev);
        // A drag may end over a different word. Keep both the coordinates
        // and the optional target from where the press began.
        const placement = marker ? null : {
            ...pos, word_id: wordAt(pos)?.word_id ?? null, duration_ms: data.default_duration_ms,
        };
        cancelDrag = fixationPress({
            down: ev, marker, placement, point, editing, emit, popover, showPlacement,
            size: data.marker_size, openMenu: menus.open,
            consume: () => { allowClick = false; stop(); },
            previewDuration: ms => {
                if (marker) {
                    const value = ms ?? marker.event.duration_ms;
                    showTotal(total - marker.event.duration_ms + value);
                    if (selected === marker.event) duration.value = value;
                } else {
                    showTotal(total + (ms ?? 0), events.length + Number(ms !== null));
                }
            },
        });
    };
    // Browsers can start scrolling and cancel the pointer even with
    // touch-action on an SVG circle. A quick swipe in Draw should still pan.
    const keepMarkerDrag = ev => {
        const marker = ev.target.closest('.fixation');
        if (data.editable && ev.cancelable &&
            (!popover.hidden || (marker && state.mode === 'edit')))
            ev.preventDefault();
    };
    // A touch release can click the menu that just appeared under the finger.
    // Suppress that synthetic click only for a consumed gesture.
    const suppressTap = ev => { if (!allowClick && ev.cancelable) ev.preventDefault(); };
    svg.addEventListener('touchmove', keepMarkerDrag, { passive: false });
    svg.addEventListener('touchend', suppressTap, { passive: false });
    for (const [index, e] of events.entries()) {
        const id = e.fixation_id, order = e.order_in_trial;
        const word = labels.get(e.word_id);
        const description = `${order}. ${word ?? 'No target word'} · ${e.duration_ms} ms (ID ${id})`;
        visits.add(new Option(description, id));
        const circle = make('circle', { class: 'fixation', cx: e.x, cy: e.y, r: e.diameter / 2, tabindex: 0,
            role: 'button', 'aria-pressed': id === data.selected_fixation_id, 'aria-haspopup': 'menu',
            'aria-keyshortcuts': 'Shift+F10',
            'aria-label': description, 'data-fixation-id': id });
        circle.append(make('title', {}, description));
        if (inspected && e.word_id === data.inspected_word_id)
            circle.classList.add('inspected');
        const label = make('text', { class: 'order', x: e.x, y: e.y }, order);
        const move = (x, y) => {
            const point = path.points.getItem(index);
            point.x = x;
            point.y = y;
            circle.setAttribute('cx', x);
            circle.setAttribute('cy', y);
            label.setAttribute('x', x);
            label.setAttribute('y', y);
        };
        markers.set(id, { circle, label, event: e, move });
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
        if (!allowClick)
            return;
        if (state.mode === 'edit') {
            // A marker already handled its own click or drag, even over a word.
            if (ev.target.matches('.word-box'))
                emit({ type: 'inspect_word', word_id: Number(ev.target.dataset.wordId) });
            return;
        }
        const pos = point(ev);
        emit({ type: 'add', ...pos, word_id: wordAt(pos)?.word_id ?? null });
    };
    const editable = Boolean(selected) && data.editable;
    get('.selection').hidden = !events.length;
    target.parentElement.hidden = !words.length;
    target.disabled = !editable;
    target.value = selected?.word_id ?? '';
    // A table row can derive its coordinates from a word. Keep the visible
    // position even when that target is cleared or changed on the canvas.
    const retarget = word_id => emit({ type: 'update', fixation_id: selected.fixation_id,
        x: selected.x, y: selected.y, word_id });
    target.onchange = () => { if (selected) retarget(target.value ? Number(target.value) : null); };
    visits.disabled = !events.length || !data.editable;
    visits.value = selected?.fixation_id ?? '';
    const select = fixation_id => {
        reveal(markers.get(fixation_id).circle);
        emit({ type: 'select', fixation_id });
    };
    visits.onchange = () => { if (visits.value) select(Number(visits.value)); };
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
    if (inspected) {
        inspected.classList.add('inspected');
        if (showWord) reveal(inspected);
    } else if (selected) {
        get(`[data-word-id="${selected.word_id}"]`)?.classList.add('assigned');
    }
    if (selected) {
        const marker = markers.get(selected.fixation_id);
        marker.circle.classList.add('selected');
        svg.append(marker.circle, marker.label);
        if (data.reveal_selection) reveal(marker.circle);
    }
    // Keep a selection on a long passage visible without scrolling the page.
    // Only the two grids owned by the drawing editor are eligible.
    const row = inspected ? words.findIndex(w => w.word_id === data.inspected_word_id)
        : events.indexOf(selected);
    const table = inspected ? 'author_words_table' : 'author_fixations_table';
    const frame = requestAnimationFrame(() => {
        if (row < 0) return;
        const scroller = document.querySelector(`.st-key-${table} .dvn-scroller`);
        if (!scroller?.clientHeight) return;
        const rowHeight = 35, top = row * rowHeight;
        const room = scroller.clientHeight - rowHeight;
        if (top < scroller.scrollTop || top + rowHeight > scroller.scrollTop + room)
            scroller.scrollTop = Math.max(0, top - room / 2);
    });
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
    const replay = start => {
        stop();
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
        play(start);
    };
    preview.onclick = () => playing ? stop() : replay(0);
    const focusDuration = () => {
        duration.focus();
        duration.select();
    };
    const editDuration = id => {
        if (id === selected?.fixation_id) return focusDuration();
        state.editDuration = id;
        select(id);
    };
    const menus = canvasMenus({
        menu, parentElement, svg, viewport, data, selected, point, wordAt,
        ready: () => state.sent === null,
        select, editDuration, retarget, replay, emit,
        beforeOpen: () => {
            cancelDrag?.();
            allowClick = false;
            stop();
        },
    });
    sendNext();
    if (state.sent === null && state.editDuration != null) {
        if (editable && selected.fixation_id === state.editDuration) focusDuration();
        state.editDuration = null;
    }
    state.dispose = () => {
        cancelDrag?.();
        svg.removeEventListener('touchmove', keepMarkerDrag);
        svg.removeEventListener('touchend', suppressTap);
        cancelAnimationFrame(frame);
        clearTimeout(state.timer);
        observer.disconnect();
        downloadWatch.disconnect();
        document.removeEventListener('click', holdDownload, true);
        menus.dispose();
    };
    return state.dispose;
}
"""


def _spatial_editor() -> ComponentRenderer:
    """Register once per script run (the v2 registry is run-scoped in AppTest)."""
    return st.components.v2.component(
        "scanpath_authoring_canvas",
        html=_HTML,
        css=_CSS,
        js=context_menu.MENU_JS
        + js_assets.read("authoring/menus.js")
        + js_assets.read("authoring/gestures.js")
        + _JS,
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
    canvas_id: str,
    right_to_left: bool,
    letter_scale: float = 1.0,
    inspected_word_id: int | None = None,
    reveal_selection: bool = False,
) -> Mapping[str, Any] | None:
    """Mount the editor and return its compact ``result.event`` trigger value.

    ``letter_scale`` (`authoring.letter_scale`) sizes the labels and markers to
    the drawing's letters.
    """
    from ..figures.plots import compute_marker_sizes

    word_fields = ["word_id", "text", "line_idx", "x", "y", "width", "height"]
    event_fields = ["fixation_id", "order_in_trial", "x", "y", "duration_ms", "word_id"]
    rows = events[event_fields].copy()
    smallest, largest = _DIAMETERS
    diameters = (letter_scale * smallest, letter_scale * largest)
    rows["diameter"] = (
        compute_marker_sizes(rows["duration_ms"], size_range=diameters, scale="sqrt")
        if not rows.empty
        else []
    )
    records = rows.astype(object).where(rows.notna(), None).to_dict("records")
    result = _spatial_editor()(
        key=f"authoring_spatial_editor_{canvas_id}",
        data={
            "words": words[word_fields].to_dict("records") if not words.empty else [],
            "events": records,
            "default_duration_ms": DEFAULT_DURATION_MS,
            "marker_size": {
                "duration": DEFAULT_MARKER_DURATION_RANGE,
                "diameter": diameters,
            },
            "menu_copy_header": context_menu.MENU_COPY_HEADER,
            "right_to_left": right_to_left,
            "letter_scale": letter_scale,
            "revision": revision,
            "editable": editable,
            "canvas_width": canvas_width,
            "canvas_height": canvas_height,
            "selected_fixation_id": selected_fixation_id,
            "inspected_word_id": inspected_word_id,
            "reveal_selection": reveal_selection,
        },
        on_event_change=lambda: None,
        height="content",
    )
    return getattr(result, "event", None)
