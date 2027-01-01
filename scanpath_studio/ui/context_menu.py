"""Right-click menus: one shared menu, drawn by the browser, for the rail's
preset tiles, saved presets and layer rows, the trial picker, the Scanpath
figure and the drawing editor.

Streamlit has no right-click event, so a small v2 component installs the menu
on the page once (:data:`MENU_JS`, kept on ``window.__spsMenu``) and listens,
delegated from the document, for ``contextmenu`` on the elements it is told
about by widget key. Other parts of the page hand it their menus through
instances of their own. The figure's own menu is opened by the data panel's
link (`data_panel`), which already hit-tests fixations, saccades and word
boxes in the figure's iframe.

A menu is a shortcut to what the app already does elsewhere (apply, rename,
a settings menu, a layer switch, a filter). What it adds on its own works on
what is on screen in this browser (copying values or the figure, duplicating
a saved preset), so nothing here needs a CLI or API counterpart. The same
menu opens from the keyboard (Shift+F10 or the Menu key on a focused button,
which browsers report as a ``contextmenu`` event) and from a long press on a
touch screen.

A pick comes back as ``{"target": …, "action": …, "nonce": n}`` through the
component's ``pick`` trigger; :func:`_on_pick` checks both against what this
run offered before acting on them.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from functools import partial
from typing import TYPE_CHECKING, Any, NamedTuple, cast

import streamlit as st

if TYPE_CHECKING:
    from streamlit.components.v2.types import ComponentRenderer
    from streamlit.delta_generator import DeltaGenerator

#: The component's widget key. Its slot is hidden by its own ``:host`` rule.
#: Other parts of the page draw more instances, keyed ``context_menu_<part>``.
MENU_KEY = "context_menu"

#: The columns *Copy fixation values* writes in the figure and the drawing editor.
MENU_COPY_HEADER = "fixation\tx\ty\tduration_ms"

#: A rail settings menu (`controls._plot_menu` slug) to open on the next run,
#: once the rail shows it. Set by :func:`open_settings`.
PENDING_SETTINGS_KEY = "_context_menu_open_settings"

#: Set by :func:`open_subtab`: scroll the trial's subtab bar into view on the
#: next run.
PENDING_SUBTAB_KEY = "_context_menu_show_subtab"

#: This run's menus, by target name: what :func:`_on_pick` may act on.
_OFFERED_KEY = "_context_menu_offered"


class Item(NamedTuple):
    """One row of a menu. ``action`` is what comes back when it is picked.

    With ``copy``, the browser copies that text itself, and with ``settings`` it
    opens that rail menu itself; then nothing comes back unless it can't.
    """

    action: str
    label: str
    run: Callable[[], object]
    copy: str | None = None
    #: A rail settings menu (`controls._plot_menu` slug) the browser opens.
    settings: str | None = None
    #: Offered only over a chart's point (the one under the pointer), which
    #: :func:`picked_point` hands to ``run``.
    point: bool = False
    #: Over a point, the browser copies its ``"x"`` or ``"y"`` itself.
    copy_point: str | None = None
    #: The browser copies the chart under the menu itself: its traces as
    #: ``"csv"`` text, or an ``"image"`` (a PNG at twice its size).
    copy_chart: str | None = None
    #: Offered only over a panel of a figure drawn in panels (a comparison
    #: split side by side or stacked), the one whose title starts ``panel``.
    panel: str | None = None


def _nothing() -> None:
    """The ``run`` of an item the browser handles on its own."""


def copy_item(action: str, label: str, text: str) -> Item:
    """An item that copies ``text`` to the clipboard."""
    return Item(action, label, _nothing, copy=text)


def settings_item(action: str, label: str, slug: str) -> Item:
    """An item that opens the rail's ``slug`` settings menu: the browser clicks
    it open when it is on screen, else the pick shows it (:func:`open_settings`)."""
    return Item(action, label, partial(open_settings, slug), settings=slug)


def css_key(key: str) -> str:
    """The class Streamlit puts on a keyed element (``st-key-<key>``, with every
    character outside ``[A-Za-z0-9_-]`` turned into ``-``)."""
    return "st-key-" + re.sub(r"[^a-zA-Z0-9_-]", "-", key.strip())


#: The shared menu. Installed once per page; every component that opens a
#: menu calls ``window.__spsMenu.show(…)``. The menu is a plain element on the
#: page's body (not in a component's shadow root), so it can sit over the
#: figure's iframe. Theme colors are read from the opening component's host,
#: where Streamlit sets its ``--st-*`` variables.
MENU_JS = r"""
const installMenu = () => {
  const w = window;
  if (w.__spsMenu && w.__spsMenu.version === 4) return w.__spsMenu;
  const doc = document;
  if (!doc.getElementById('sps-context-menu-style')) {
    const style = doc.createElement('style');
    style.id = 'sps-context-menu-style';
    style.textContent = `
      .sps-context-menu { position: fixed; z-index: 1000200; min-width: 13rem;
        max-width: 22rem; padding: .3rem; border-radius: .5rem;
        background: var(--sps-menu-bg, #fff); color: var(--sps-menu-fg, #31333f);
        border: 1px solid var(--sps-menu-border, rgba(49,51,63,.2));
        box-shadow: 0 6px 24px rgba(0,0,0,.16); font: 14px/1.3 var(--sps-menu-font, sans-serif); }
      .sps-context-menu .sps-menu-title { padding: .3rem .6rem .35rem; font-size: 12px;
        opacity: .65; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
      .sps-context-menu button { display: block; width: 100%; text-align: left; border: 0;
        background: transparent; color: inherit; font: inherit; padding: .38rem .6rem;
        border-radius: .3rem; cursor: pointer; }
      .sps-context-menu button:hover, .sps-context-menu button:focus-visible {
        background: var(--sps-menu-hover, rgba(23,107,173,.12)); outline: none; }
      .sps-context-menu [role=menuitemcheckbox] { display: flex; align-items: baseline; }
      .sps-context-menu .sps-menu-tick { display: inline-block; width: 1.2rem; flex: none;
        color: var(--sps-menu-accent, #176bad); font-weight: 600; }
      .sps-context-menu hr { border: 0; border-top: 1px solid var(--sps-menu-border, rgba(49,51,63,.2));
        margin: .25rem .2rem; }
      .sps-menu-flash { position: fixed; z-index: 1000201; padding: .25rem .6rem;
        border-radius: .4rem; background: rgba(38,39,48,.92); color: #fff;
        font: 13px/1.3 sans-serif; pointer-events: none; transition: opacity .3s; }`;
    doc.head.appendChild(style);
  }
  let current = null;
  // A canvas can ignore the press that closed a menu. Mark the event in
  // document capture, before it reaches the canvas inside its shadow root.
  const dismissals = new WeakSet();

  const close = (refocus = true) => {
    if (!current) return;
    const { el, cleanup, returnFocus } = current;
    current = null;
    cleanup();
    el.remove();
    if (refocus && returnFocus && returnFocus.isConnected) returnFocus.focus({ preventScroll: true });
  };

  // `x`, `y`: page (top document) pixels. `docs`: other documents (the
  // figure's iframe) whose clicks should also close the menu.
  const show = ({ x, y, title, items, onPick, themeFrom, returnFocus, docs, trigger }) => {
    close(false);
    if (!items || !items.length) return;
    trigger?.setAttribute('aria-expanded', 'true');
    const el = doc.createElement('div');
    el.className = 'sps-context-menu';
    el.setAttribute('role', 'menu');
    if (title) el.setAttribute('aria-label', title);
    // A v2 component's root is a shadow root; its variables are on the host.
    const themed = themeFrom && (themeFrom.host || themeFrom);
    if (themed && themed.nodeType === 1) {
      const cs = getComputedStyle(themed);
      const pick = (name) => cs.getPropertyValue(name).trim();
      const set = (name, value) => { if (value) el.style.setProperty(name, value); };
      set('--sps-menu-bg', pick('--st-background-color'));
      set('--sps-menu-fg', pick('--st-text-color'));
      set('--sps-menu-border', pick('--st-border-color'));
      set('--sps-menu-font', pick('--st-font'));
      set('--sps-menu-accent', pick('--st-primary-color'));
    }
    if (title) {
      const head = doc.createElement('div');
      head.className = 'sps-menu-title';
      head.textContent = title;
      el.appendChild(head);
    }
    const buttons = [];
    for (const item of items) {
      if (item === '-') { el.appendChild(doc.createElement('hr')); continue; }
      if (item.header) {
        const head = doc.createElement('div');
        head.className = 'sps-menu-title';
        head.textContent = item.header;
        el.appendChild(head);
        continue;
      }
      const b = doc.createElement('button');
      b.type = 'button';
      b.tabIndex = -1;
      // A switch (a layer shown or hidden) reads as a checkbox row with a tick.
      if (typeof item.checked === 'boolean') {
        b.setAttribute('role', 'menuitemcheckbox');
        b.setAttribute('aria-checked', String(item.checked));
        const tick = doc.createElement('span');
        tick.className = 'sps-menu-tick';
        tick.setAttribute('aria-hidden', 'true');
        tick.textContent = item.checked ? '✓' : '';
        b.appendChild(tick);
        b.appendChild(doc.createTextNode(item.label));
      } else {
        b.setAttribute('role', 'menuitem');
        b.textContent = item.label;
      }
      b.addEventListener('click', (e) => {
        e.preventDefault();
        e.stopPropagation();
        close(false);
        onPick(item.action);
      });
      el.appendChild(b);
      buttons.push(b);
    }
    doc.body.appendChild(el);
    const box = el.getBoundingClientRect();
    const vw = doc.documentElement.clientWidth, vh = doc.documentElement.clientHeight;
    el.style.left = Math.max(4, Math.min(x, vw - box.width - 4)) + 'px';
    el.style.top = Math.max(4, Math.min(y, vh - box.height - 4)) + 'px';

    let index = 0;
    const focusAt = (i) => {
      index = (i + buttons.length) % buttons.length;
      buttons[index].focus({ preventScroll: true });
    };
    focusAt(0);
    const onKey = (e) => {
      if (e.key === 'ArrowDown') focusAt(index + 1);
      else if (e.key === 'ArrowUp') focusAt(index - 1);
      else if (e.key === 'Home') focusAt(0);
      else if (e.key === 'End') focusAt(buttons.length - 1);
      else if (e.key === 'Escape' || e.key === 'Tab') close();
      else return;
      e.preventDefault();
      e.stopPropagation();
    };
    const onOutside = (e) => {
      if (!el.contains(e.target) && !(trigger && e.composedPath().includes(trigger))) {
        dismissals.add(e);
        close(false);
      }
    };
    const onAway = () => close(false);
    // The press that opened the menu can focus a control and scroll it into
    // view: a scroll that soon is that, not the reader moving away.
    const opened = Date.now();
    const onScroll = () => { if (Date.now() - opened > 300) close(false); };
    el.addEventListener('keydown', onKey);
    const all = [doc, ...(docs || [])];
    // Deferred, so the press that opened the menu doesn't close it.
    const timer = setTimeout(() => {
      for (const d of all) d.addEventListener('pointerdown', onOutside, true);
    }, 0);
    w.addEventListener('blur', onAway);
    w.addEventListener('resize', onAway);
    doc.addEventListener('scroll', onScroll, true);
    current = {
      el, returnFocus,
      cleanup: () => {
        trigger?.setAttribute('aria-expanded', 'false');
        clearTimeout(timer);
        for (const d of all) d.removeEventListener('pointerdown', onOutside, true);
        w.removeEventListener('blur', onAway);
        w.removeEventListener('resize', onAway);
        doc.removeEventListener('scroll', onScroll, true);
      },
    };
    // A component replacing its content can discard its own stale menu
    // without closing a different component's menu.
    return () => { if (current?.el === el) close(false); };
  };

  // A touch screen has no right click: a still press of half a second on
  // `el` calls `open(x, y)`. Returns the function that stops listening.
  const longPress = (el, open) => {
    let timer = null, start = null;
    const cancel = () => { clearTimeout(timer); timer = null; };
    const down = (e) => {
      if (e.pointerType !== 'touch') return;
      // Across a shadow boundary e.target becomes the host after dispatch.
      // Keep the actual element pressed inside the component.
      const { clientX, clientY, target } = e;
      start = [clientX, clientY];
      cancel();
      timer = setTimeout(() => {
        timer = null;
        if (open(clientX, clientY, target)) api.lastLongPress = Date.now();
      }, 550);
    };
    const move = (e) => {
      if (timer && Math.hypot(e.clientX - start[0], e.clientY - start[1]) > 8) cancel();
    };
    el.addEventListener('pointerdown', down, true);
    el.addEventListener('pointermove', move, true);
    el.addEventListener('pointerup', cancel, true);
    el.addEventListener('pointercancel', cancel, true);
    // A browser that reports the press as `contextmenu` first: that opens it.
    el.addEventListener('contextmenu', cancel, true);
    return () => {
      cancel();
      el.removeEventListener('pointerdown', down, true);
      el.removeEventListener('pointermove', move, true);
      el.removeEventListener('pointerup', cancel, true);
      el.removeEventListener('pointercancel', cancel, true);
      el.removeEventListener('contextmenu', cancel, true);
    };
  };

  // Click a rail settings menu (`plot_menu_<slug>`) open, if it is on screen.
  const openSettings = (slug) => {
    const host = [...doc.querySelectorAll('[class*="st-key-plot_menu_"]')]
      .find((el) => el.classList.contains('st-key-plot_menu_' + slug));
    const button = host && host.querySelector('button');
    if (!button || !button.offsetParent) return false;
    button.scrollIntoView({ block: 'nearest' });
    // After the click that picked it is done with: the popover would read
    // that click as one outside it and close again.
    setTimeout(() => {
      if (button.getAttribute('aria-expanded') !== 'true') button.click();
    }, 0);
    return true;
  };

  // A word at (x, y) that fades: says a copy (which shows nothing) happened.
  const flash = (x, y, text) => {
    const el = doc.createElement('div');
    el.className = 'sps-menu-flash';
    el.setAttribute('role', 'status');
    el.textContent = text;
    el.style.left = x + 'px';
    el.style.top = y + 'px';
    doc.body.appendChild(el);
    setTimeout(() => { el.style.opacity = '0'; }, 900);
    setTimeout(() => el.remove(), 1300);
  };

  // Copy `what` (text, or a promise of a PNG blob) and say whether it worked.
  // `what` is text, or a promise of a blob of `type` (a PNG by default).
  const copy = (what, x, y, type = 'image/png') => {
    const clip = navigator.clipboard;
    let done;
    if (typeof what === 'string') {
      done = clip && clip.writeText ? clip.writeText(what) : Promise.reject();
    } else {
      done = clip && clip.write && w.ClipboardItem
        ? clip.write([new w.ClipboardItem({ [type]: what })])
        : Promise.reject();
    }
    done.then(() => flash(x, y, 'Copied'), () => flash(x, y, 'Could not copy'));
  };

  // A text field keeps the browser's own menu (paste, spelling); a select's
  // search box does not count, its menu is the select's.
  const editable = (node) => {
    const el = node && node.nodeType === 1 ? node : node && node.parentElement;
    if (!el || !el.closest) return false;
    if (el.closest('[data-testid="stSelectbox"]')) return false;
    const field = el.closest('input, textarea, [contenteditable=""], [contenteditable="true"]');
    if (!field) return false;
    if (field.tagName !== 'INPUT') return true;
    const type = (field.getAttribute('type') || '').toLowerCase();
    return ['', 'text', 'search', 'email', 'number', 'password', 'url', 'tel'].includes(type);
  };

  // A long press on Android also fires `contextmenu`: the menu it opened
  // already stands, so that event is swallowed.
  const justLongPressed = () => Date.now() - (api.lastLongPress || 0) < 1000;

  const api = {
    version: 4, show, close, longPress, openSettings, flash, copy, editable,
    dismissedBy: e => dismissals.has(e),
    justLongPressed, lastLongPress: 0,
  };
  w.__spsMenu = api;
  return api;
};
"""

_CSS = ":host { display: none; }"

#: The rail's component: it binds the menus for the targets it is given
#: (``data.targets``: ``{css class: {title, items}}``) by delegation from the
#: document, so Streamlit redrawing a button never loses its menu.
_JS = (
    MENU_JS
    + r"""
export default function (component) {
  const { data, parentElement, setTriggerValue } = component;
  const menu = installMenu();
  const w = window;
  // Each instance (`data.instance`) brings the menus of one part of the page;
  // one listener on the document serves them all.
  const state = w.__spsMenuTargets || (w.__spsMenuTargets = { nonce: 0, sources: {} });
  state.sources[data.instance] = { data, send: setTriggerValue, host: parentElement };

  const targetOf = (node) => {
    for (let el = node; el && el !== document.body; el = el.parentElement) {
      if (!el.classList) continue;
      // A part of an element drawn as HTML (a table cell) names its menu in
      // `data-sps-menu`; its target is that name after "@".
      const part = el.dataset && el.dataset.spsMenu;
      if (part) {
        for (const source of Object.values(state.sources)) {
          if (source.data.targets['@' + part]) return [source, '@' + part, el];
        }
      }
      for (const cls of el.classList) {
        if (!cls.startsWith('st-key-')) continue;
        for (const source of Object.values(state.sources)) {
          if (source.data.targets[cls]) return [source, cls, el];
        }
      }
    }
    return [null, null, null];
  };
  // A chart's traces as CSV, one row a value: its series, x, y and z (a
  // heatmap's cell), as the trace holds them (a histogram's samples, not its
  // bins). A trace the legend hid is left out.
  const chartCsv = (plot) => {
    const cell = (v) => {
      const text = v === null || v === undefined ? '' : String(v);
      return /[",\n]/.test(text) ? '"' + text.replace(/"/g, '""') + '"' : text;
    };
    const rows = [['series', 'x', 'y', 'z']];
    // `_fullData`: Plotly's decoded copy (`data` can still hold the
    // base64-packed arrays the figure was sent with).
    (plot._fullData || plot.data || []).forEach((trace, i) => {
      if (trace.visible === false || trace.visible === 'legendonly') return;
      const name = trace.name || 'trace ' + (i + 1);
      const xs = trace.x || [];
      const ys = trace.y || [];
      if (trace.z) {
        Array.from(trace.z).forEach((row, j) => Array.from(row || []).forEach(
          (z, k) => rows.push([name, xs[k] ?? k, ys[j] ?? j, z])));
        return;
      }
      for (let k = 0; k < Math.max(xs.length, ys.length); k++) {
        rows.push([name, xs[k], ys[k], '']);
      }
    });
    return rows.map((row) => row.map(cell).join(',')).join('\n');
  };
  const chartPng = (plot) => {
    const Plotly = plot.ownerDocument.defaultView.Plotly;
    return Plotly
      ? Plotly.toImage(plot, { format: 'png', scale: 2 }).then((url) => fetch(url)).then((r) => r.blob())
      : Promise.reject(new Error('no chart'));
  };
  // A figure drawn in a page iframe names its menu `#<graph div id>`.
  const frameTarget = (name, plot) => {
    for (const source of Object.values(state.sources)) {
      if (source.data.targets[name]) return [source, name, plot];
    }
    return [null, null, null];
  };
  // The panel under a pointer event in a figure drawn in panels: the letter
  // its subplot title starts with ("B · reader 3"), in the panels' order.
  const panelAt = (gd, e) => {
    const fl = gd._fullLayout;
    if (!fl || !fl.width) return null;
    const box = gd.getBoundingClientRect();
    const scale = box.width / fl.width;
    const px = (e.clientX - box.left) / scale;
    const py = (e.clientY - box.top) / scale;
    // The k-th title's panel is drawn on the k-th axes pair (x, x2, …),
    // whether or not anything is drawn on it.
    const titles = (fl.annotations || []).filter((a) => a.name === 'panel_name');
    for (let k = 0; k < titles.length; k++) {
      const suffix = k ? String(k + 1) : '';
      const xa = fl['xaxis' + suffix];
      const ya = fl['yaxis' + suffix];
      if (!xa || !ya) continue;
      if (px >= xa._offset && px <= xa._offset + xa._length
          && py >= ya._offset && py <= ya._offset + ya._length) {
        return String(titles[k].text || '').replace(/<[^>]*>/g, '').split(' · ')[0].trim();
      }
    }
    return null;
  };
  const open = (x, y, node, inner) => {
    const [source, cls, el] = inner ? frameTarget(inner.name, inner.plot) : targetOf(node);
    if (!source) return false;
    const spec = source.data.targets[cls];
    const panel = inner ? inner.panel : null;
    const focusTarget = inner ? el : el.querySelector('button, input') || el;
    if (x === null) {
      const r = focusTarget.getBoundingClientRect();
      x = r.left + 8; y = r.bottom + 2;
    }
    // A chart's point under the pointer, as Plotly last hovered it.
    const plot = inner ? inner.plot : el.querySelector('.js-plotly-plot');
    const hover = plot && plot._hoverdata && plot._hoverdata[0];
    const point = hover ? {
      index: hover.pointIndex ?? hover.pointNumber, curve: hover.curveNumber,
      x: hover.x, y: hover.y,
    } : null;
    const items = [];
    for (const it of spec.items) {
      if (it !== '-' && it.point && !point) continue;
      if (it !== '-' && it.panel && it.panel !== panel) continue;
      if (it === '-' && (!items.length || items[items.length - 1] === '-')) continue;
      items.push(it);
    }
    while (items.length && items[items.length - 1] === '-') items.pop();
    if (!items.length) return false;
    const title = panel && spec.panel_title
      ? spec.panel_title.replace('{panel}', panel) : spec.title;
    menu.show({
      x, y, title, items, themeFrom: source.host,
      // A press inside the figure's frame is outside the menu too.
      docs: inner ? [inner.plot.ownerDocument] : undefined,
      returnFocus: focusTarget,
      onPick: (action) => {
        const item = items.find((it) => it && it.action === action);
        if (item && typeof item.copy === 'string') {
          menu.copy(item.copy, x, y);
          return;
        }
        if (item && item.copy_point && point) {
          menu.copy(String(point[item.copy_point]), x, y);
          return;
        }
        if (item && item.copy_chart && plot) {
          menu.copy(item.copy_chart === 'csv' ? chartCsv(plot) : chartPng(plot), x, y);
          return;
        }
        if (item && item.settings && menu.openSettings(item.settings)) return;
        state.nonce += 1;
        source.send('pick', { target: spec.name, action, nonce: state.nonce, point });
      },
    });
    return true;
  };

  if (!state.bound) {
    state.bound = true;
    document.addEventListener('contextmenu', (e) => {
      if (menu.editable(e.target)) return;
      if (menu.justLongPressed()) { e.preventDefault(); return; }
      // A keyboard-opened menu (Shift+F10, the Menu key) has no pointer.
      const keyboard = e.clientX === 0 && e.clientY === 0;
      if (open(keyboard ? null : e.clientX, keyboard ? null : e.clientY, e.target)) {
        e.preventDefault();
      }
    }, true);
    menu.longPress(document, (x, y, node) => !menu.editable(node) && open(x, y, node));
    // Plotly takes a right button press on a chart for a click, which would
    // select the point (and rerun the app) under the menu. A chart whose menu
    // names points keeps the press to the menu.
    const keepRightPress = (e) => {
      if (e.button !== 2) return;
      const [source, cls] = targetOf(e.target);
      if (!source) return;
      const spec = source.data.targets[cls];
      if (spec.items.some((it) => it && it.point)) e.stopPropagation();
    };
    for (const type of ['pointerdown', 'mousedown', 'mouseup', 'pointerup']) {
      document.addEventListener(type, keepRightPress, true);
    }
    // A figure drawn in a page iframe (same origin) gets its menu from a
    // listener in that frame's document, bound as each frame loads.
    const bindFrame = (frame) => {
      let doc = null;
      try { doc = frame.contentDocument; } catch (err) { return; }
      if (!doc || doc.__spsMenuBound) return;
      doc.__spsMenuBound = true;
      // `at`: the pointer in the frame's own coordinates.
      const openIn = (at, node) => {
        const gd = node && node.closest && node.closest('.js-plotly-plot');
        if (!gd || !gd.id || !frameTarget('#' + gd.id, gd)[0]) return false;
        const r = frame.getBoundingClientRect();
        const inner = { name: '#' + gd.id, plot: gd, panel: panelAt(gd, at) };
        return open(r.left + at.clientX, r.top + at.clientY, null, inner);
      };
      doc.addEventListener('contextmenu', (e) => {
        if (menu.justLongPressed()) { e.preventDefault(); return; }
        if (openIn(e, e.target)) e.preventDefault();
      }, true);
      menu.longPress(doc, (x, y, node) => openIn({ clientX: x, clientY: y }, node));
    };
    const watchFrames = () => {
      for (const frame of document.querySelectorAll('iframe')) {
        if (frame.__spsMenuWatched) continue;
        frame.__spsMenuWatched = true;
        frame.addEventListener('load', () => bindFrame(frame));
        bindFrame(frame);
      }
    };
    let scanQueued = false;
    new MutationObserver(() => {
      if (scanQueued) return;
      scanQueued = true;
      requestAnimationFrame(() => { scanQueued = false; watchFrames(); });
    }).observe(document.body, { childList: true, subtree: true });
    watchFrames();
  }

  // A subtab picked on the last run: bring the subtab bar into view.
  if (data.show_subtab) {
    let tries = 0;
    const scroll = () => {
      const bar = document.querySelector('.st-key-single_subtab');
      if (bar && bar.offsetParent) { bar.scrollIntoView({ block: 'start', behavior: 'smooth' }); return; }
      if (++tries <= 30) setTimeout(scroll, 100);
    };
    setTimeout(scroll, 50);
  }

  // A settings menu asked for on the last run: open it once the rail shows it.
  if (data.open_settings) {
    let tries = 0;
    const attempt = () => {
      if (menu.openSettings(data.open_settings) || ++tries > 30) return;
      setTimeout(attempt, 100);
    };
    setTimeout(attempt, 50);
  }

  return () => {
    if (state.sources[data.instance] && state.sources[data.instance].data === data) {
      delete state.sources[data.instance];
    }
  };
}
"""
)


#: Every other instance only hands its menus to the main one's listener, so
#: the menu's script travels once a run.
_PART_JS = r"""
export default function (component) {
  const { data, parentElement, setTriggerValue } = component;
  const w = window;
  const state = w.__spsMenuTargets || (w.__spsMenuTargets = { nonce: 0, sources: {} });
  state.sources[data.instance] = { data, send: setTriggerValue, host: parentElement };
  return () => {
    if (state.sources[data.instance] && state.sources[data.instance].data === data) {
      delete state.sources[data.instance];
    }
  };
}
"""


def _component(instance: str = MENU_KEY) -> ComponentRenderer:
    """Register once per script run (the v2 registry is run-scoped in AppTest)."""
    if instance == MENU_KEY:
        return st.components.v2.component(
            "scanpath_context_menu", html="", css=_CSS, js=_JS
        )
    return st.components.v2.component(
        "scanpath_context_menu_part", html="", css=_CSS, js=_PART_JS
    )


class Menu(NamedTuple):
    """A menu for the element with widget key ``key``; for a ``key`` of
    ``@name``, for the HTML element marked ``data-sps-menu="name"``; for a
    ``key`` of ``#id``, for the Plotly graph div ``id`` drawn in a page iframe
    (a true-scale figure).

    Over a panel of a figure drawn in panels, the title is ``panel_title`` with
    ``{panel}`` read as that panel's letter.
    """

    key: str
    title: str
    items: Sequence[Item | None]  # None draws a divider
    panel_title: str | None = None


def open_settings(slug: str) -> None:
    """Show the rail's ``slug`` settings menu: switch to Full, unfold
    Customize, and have the browser click the menu open on the next run."""
    from .controls import show_plot_settings

    show_plot_settings()
    st.session_state[PENDING_SETTINGS_KEY] = slug


def open_subtab(label: str) -> None:
    """Select the trial's ``label`` subtab (Annotations, Export, Share) and
    scroll to it on the next run. Annotations is Full-only, so it switches."""
    from ..shared.constants import SUBTAB_COMPARISONS, SUBTAB_EXPORT, SUBTAB_SHARE
    from ..shared.session_keys import MATCH_LINK_STATE_KEY
    from .ui_mode import is_simple, switch_to_full

    # An explicit shortcut takes priority over the link. Keep its match
    # field for the next visit to Comparisons.
    link = st.session_state.get(MATCH_LINK_STATE_KEY)
    if link and label != SUBTAB_COMPARISONS:
        link["open"] = False
    if label not in (SUBTAB_EXPORT, SUBTAB_SHARE) and is_simple():
        switch_to_full()
    st.session_state["single_subtab"] = label
    st.session_state[PENDING_SUBTAB_KEY] = True


#: The chart point the last pick was made over: ``{"index", "curve", "x", "y"}``.
_POINT_KEY = "_context_menu_point"


def picked_point() -> Mapping[str, Any] | None:
    """The chart point a pick being run was made over, or ``None``."""
    point = st.session_state.get(_POINT_KEY)
    return point if isinstance(point, Mapping) else None


def point_item(action: str, label: str, run: Callable[[int], object]) -> Item:
    """An item offered over a chart's point, which runs ``run`` with the
    point's index in its trace."""

    def over_point() -> None:
        point = picked_point()
        index = point.get("index") if point is not None else None
        if isinstance(index, int):
            run(index)

    return Item(action, label, over_point, point=True)


def _on_pick(instance: str = MENU_KEY) -> None:
    """``on_pick_change``: run the picked item, if this run offered it."""
    state = st.session_state
    result = state.get(instance)
    pick = getattr(result, "pick", None)
    if pick is None and isinstance(result, Mapping):
        pick = result.get("pick")
    if not isinstance(pick, Mapping):
        return
    state[_POINT_KEY] = pick.get("point")
    every = cast(
        "Mapping[str, Mapping[str, Mapping[str, Callable[[], object]]]]",
        state.get(_OFFERED_KEY, {}),
    )
    offered = every.get(instance, {})
    run = offered.get(str(pick.get("target")), {}).get(str(pick.get("action")))
    if run is not None:
        run()


def tidy(items: Sequence[Item | None]) -> list[Item | None]:
    """``items`` with their dividers (``None``) only between two items: none
    first, last, or twice in a row."""
    out: list[Item | None] = []
    for item in items:
        if item is not None or (out and out[-1] is not None):
            out.append(item)
    while out and out[-1] is None:
        out.pop()
    return out


def _item_spec(item: Item) -> dict[str, object]:
    """What the browser is told of ``item``."""
    spec: dict[str, object] = {"action": item.action, "label": item.label}
    if item.copy is not None:
        spec["copy"] = item.copy
    if item.settings is not None:
        spec["settings"] = item.settings
    if item.point:
        spec["point"] = True
    if item.copy_point is not None:
        spec["copy_point"] = item.copy_point
        spec["point"] = True
    if item.copy_chart is not None:
        spec["copy_chart"] = item.copy_chart
    if item.panel is not None:
        spec["panel"] = item.panel
    return spec


def forget_instances(prefix: str, *, keep: int) -> None:
    """Keep the callables of only the ``keep`` instances whose key starts with
    ``prefix`` that were drawn last; for menus keyed by what they show, which
    would otherwise pile up over a session."""
    state = st.session_state
    offered = state.get(_OFFERED_KEY, {})
    named = [k for k in offered if k.startswith(prefix)]
    if len(named) > keep:
        stale = set(named[: len(named) - keep])
        state[_OFFERED_KEY] = {k: v for k, v in offered.items() if k not in stale}


def render(host: DeltaGenerator, menus: Sequence[Menu], *, key: str = MENU_KEY) -> None:
    """Draw the component into ``host`` with this run's ``menus``.

    ``key`` is the widget key: one per part of the page, each drawn once
    a run (an empty ``menus`` keeps its place). Only :data:`MENU_KEY`, drawn
    with the rail, opens a settings menu or a subtab asked for on the last run.

    The callables are kept in session state (this session's memory only) so
    the pick's callback, which runs before the next script run, can reach them.
    """
    targets: dict[str, Any] = {}
    offered: dict[str, dict[str, Callable[[], object]]] = {}
    for menu in menus:
        items: list[object] = []
        for item in tidy(menu.items):
            if item is None:
                items.append("-")
                continue
            items.append(_item_spec(item))
        if not items:
            continue
        targets[menu.key if menu.key.startswith(("@", "#")) else css_key(menu.key)] = {
            "name": menu.key,
            "title": menu.title,
            "panel_title": menu.panel_title,
            "items": items,
        }
        offered[menu.key] = {
            item.action: item.run for item in menu.items if item is not None
        }
    state = st.session_state
    # Drawn last, listed last: `forget_instances` drops from the front.
    kept = {k: v for k, v in state.get(_OFFERED_KEY, {}).items() if k != key}
    state[_OFFERED_KEY] = {**kept, key: offered}
    main = key == MENU_KEY
    with host:
        _component(key)(
            key=key,
            data={
                "instance": key,
                "targets": targets,
                "open_settings": state.pop(PENDING_SETTINGS_KEY, None)
                if main
                else None,
                "show_subtab": bool(main and state.pop(PENDING_SUBTAB_KEY, False)),
            },
            on_pick_change=partial(_on_pick, key),
            height=0,
        )
