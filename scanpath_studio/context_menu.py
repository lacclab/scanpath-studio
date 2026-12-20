"""Right-click menus: one shared menu, drawn by the browser, for the rail's
preset tiles, the saved presets and the Scanpath figure.

Streamlit has no right-click event, so a small v2 component installs the menu
on the page once (:data:`MENU_JS`, kept on ``window.__spsMenu``) and listens,
delegated from the document, for ``contextmenu`` on the elements it is told
about by widget key. The figure's own menu is opened by the data panel's link
(`data_panel`), which already hit-tests fixations and word boxes in the
figure's iframe.

Every menu only offers actions the app already has somewhere else, so nothing
here needs a CLI or API counterpart. The same menu opens from the keyboard
(Shift+F10 or the Menu key on a focused button, which browsers report as a
``contextmenu`` event) and from a long press on a touch screen.

A pick comes back as ``{"target": …, "action": …, "nonce": n}`` through the
component's ``pick`` trigger; :func:`_on_pick` checks both against what this
run offered before acting on them.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any, NamedTuple, cast

import streamlit as st

if TYPE_CHECKING:
    from streamlit.components.v2.types import ComponentRenderer
    from streamlit.delta_generator import DeltaGenerator

#: The component's widget key. Its slot is hidden by its own ``:host`` rule.
MENU_KEY = "context_menu"

#: A rail settings menu (`controls._plot_menu` slug) to open on the next run,
#: once the rail shows it. Set by :func:`open_settings`.
PENDING_SETTINGS_KEY = "_context_menu_open_settings"

#: Set by :func:`open_subtab`: scroll the trial's subtab bar into view on the
#: next run.
PENDING_SUBTAB_KEY = "_context_menu_show_subtab"

#: This run's menus, by target name: what :func:`_on_pick` may act on.
_OFFERED_KEY = "_context_menu_offered"


class Item(NamedTuple):
    """One row of a menu. ``action`` is what comes back when it is picked."""

    action: str
    label: str
    run: Callable[[], object]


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
  if (w.__spsMenu && w.__spsMenu.version === 1) return w.__spsMenu;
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
        margin: .25rem .2rem; }`;
    doc.head.appendChild(style);
  }
  let current = null;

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
  const show = ({ x, y, title, items, onPick, themeFrom, returnFocus, docs }) => {
    close(false);
    if (!items || !items.length) return;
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
    const onOutside = (e) => { if (!el.contains(e.target)) close(false); };
    const onAway = () => close(false);
    el.addEventListener('keydown', onKey);
    const all = [doc, ...(docs || [])];
    // Deferred, so the press that opened the menu doesn't close it.
    const timer = setTimeout(() => {
      for (const d of all) d.addEventListener('pointerdown', onOutside, true);
    }, 0);
    w.addEventListener('blur', onAway);
    w.addEventListener('resize', onAway);
    doc.addEventListener('scroll', onAway, true);
    current = {
      el, returnFocus,
      cleanup: () => {
        clearTimeout(timer);
        for (const d of all) d.removeEventListener('pointerdown', onOutside, true);
        w.removeEventListener('blur', onAway);
        w.removeEventListener('resize', onAway);
        doc.removeEventListener('scroll', onAway, true);
      },
    };
  };

  // A touch screen has no right click: a still press of half a second on
  // `el` calls `open(x, y)`. Returns the function that stops listening.
  const longPress = (el, open) => {
    let timer = null, start = null;
    const cancel = () => { clearTimeout(timer); timer = null; };
    const down = (e) => {
      if (e.pointerType !== 'touch') return;
      start = [e.clientX, e.clientY];
      cancel();
      timer = setTimeout(() => { timer = null; open(e.clientX, e.clientY, e.target); }, 550);
    };
    const move = (e) => {
      if (timer && Math.hypot(e.clientX - start[0], e.clientY - start[1]) > 8) cancel();
    };
    el.addEventListener('pointerdown', down, true);
    el.addEventListener('pointermove', move, true);
    el.addEventListener('pointerup', cancel, true);
    el.addEventListener('pointercancel', cancel, true);
    return () => {
      cancel();
      el.removeEventListener('pointerdown', down, true);
      el.removeEventListener('pointermove', move, true);
      el.removeEventListener('pointerup', cancel, true);
      el.removeEventListener('pointercancel', cancel, true);
    };
  };

  // Click a rail settings menu (`plot_menu_<slug>`) open, if it is on screen.
  const openSettings = (slug) => {
    const host = [...doc.querySelectorAll('[class*="st-key-plot_menu_"]')]
      .find((el) => el.classList.contains('st-key-plot_menu_' + slug));
    const button = host && host.querySelector('button');
    if (!button || !button.offsetParent) return false;
    button.scrollIntoView({ block: 'nearest' });
    if (button.getAttribute('aria-expanded') !== 'true') button.click();
    return true;
  };

  w.__spsMenu = { version: 1, show, close, longPress, openSettings };
  return w.__spsMenu;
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
  const state = w.__spsMenuTargets || (w.__spsMenuTargets = { nonce: 0 });
  state.data = data;
  state.send = setTriggerValue;
  state.host = parentElement;

  const targetOf = (node) => {
    for (let el = node; el && el !== document.body; el = el.parentElement) {
      if (!el.classList) continue;
      for (const cls of el.classList) {
        if (cls.startsWith('st-key-') && state.data.targets[cls]) return [cls, el];
      }
    }
    return [null, null];
  };
  const open = (x, y, node) => {
    const [cls, el] = targetOf(node);
    if (!cls) return false;
    const spec = state.data.targets[cls];
    const focusTarget = el.querySelector('button') || el;
    if (x === null) {
      const r = focusTarget.getBoundingClientRect();
      x = r.left + 8; y = r.bottom + 2;
    }
    menu.show({
      x, y, title: spec.title, items: spec.items, themeFrom: state.host,
      returnFocus: focusTarget,
      onPick: (action) => {
        state.nonce += 1;
        state.send('pick', { target: spec.name, action, nonce: state.nonce });
      },
    });
    return true;
  };

  if (!state.bound) {
    state.bound = true;
    document.addEventListener('contextmenu', (e) => {
      // A keyboard-opened menu (Shift+F10, the Menu key) has no pointer.
      const keyboard = e.clientX === 0 && e.clientY === 0;
      if (open(keyboard ? null : e.clientX, keyboard ? null : e.clientY, e.target)) {
        e.preventDefault();
      }
    }, true);
    menu.longPress(document, (x, y, node) => open(x, y, node));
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
}
"""
)


def _component() -> ComponentRenderer:
    """Register once per script run (the v2 registry is run-scoped in AppTest)."""
    return st.components.v2.component(
        "scanpath_context_menu", html="", css=_CSS, js=_JS
    )


class Menu(NamedTuple):
    """A menu for the element with widget key ``key``."""

    key: str
    title: str
    items: Sequence[Item | None]  # None draws a divider


def open_settings(slug: str) -> None:
    """Show the rail's ``slug`` settings menu: switch to Full, unfold
    Customize, and have the browser click the menu open on the next run."""
    from .controls import show_plot_settings

    show_plot_settings()
    st.session_state[PENDING_SETTINGS_KEY] = slug


def open_subtab(label: str) -> None:
    """Select the trial's ``label`` subtab (Annotations, Export, Share) and
    scroll to it on the next run. Annotations is Full-only, so it switches."""
    from .constants import SUBTAB_EXPORT, SUBTAB_SHARE
    from .ui_mode import is_simple, switch_to_full

    if label not in (SUBTAB_EXPORT, SUBTAB_SHARE) and is_simple():
        switch_to_full()
    st.session_state["single_subtab"] = label
    st.session_state[PENDING_SUBTAB_KEY] = True


def _on_pick() -> None:
    """``on_pick_change``: run the picked item, if this run offered it."""
    state = st.session_state
    result = state.get(MENU_KEY)
    pick = getattr(result, "pick", None)
    if pick is None and isinstance(result, Mapping):
        pick = result.get("pick")
    if not isinstance(pick, Mapping):
        return
    offered = cast(
        "Mapping[str, Mapping[str, Callable[[], object]]]", state.get(_OFFERED_KEY, {})
    )
    run = offered.get(str(pick.get("target")), {}).get(str(pick.get("action")))
    if run is not None:
        run()


def render(host: DeltaGenerator, menus: Sequence[Menu]) -> None:
    """Draw the component into ``host`` with this run's ``menus``.

    The callables are kept in session state (this session's memory only) so
    the pick's callback, which runs before the next script run, can reach them.
    """
    targets: dict[str, Any] = {}
    offered: dict[str, dict[str, Callable[[], object]]] = {}
    for menu in menus:
        items: list[object] = []
        for item in menu.items:
            if item is None:
                if items and items[-1] != "-":
                    items.append("-")
                continue
            items.append({"action": item.action, "label": item.label})
        while items and items[-1] == "-":
            items.pop()
        if not items:
            continue
        targets[css_key(menu.key)] = {
            "name": menu.key,
            "title": menu.title,
            "items": items,
        }
        offered[menu.key] = {
            item.action: item.run for item in menu.items if item is not None
        }
    st.session_state[_OFFERED_KEY] = offered
    with host:
        _component()(
            key=MENU_KEY,
            data={
                "targets": targets,
                "open_settings": st.session_state.pop(PENDING_SETTINGS_KEY, None),
                "show_subtab": bool(st.session_state.pop(PENDING_SUBTAB_KEY, False)),
            },
            on_pick_change=_on_pick,
            height=0,
        )
