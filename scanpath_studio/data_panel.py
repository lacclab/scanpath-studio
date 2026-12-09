"""The data panel beside the Scanpath figure: the trial's fixations or AOIs in a
table, linked to the figure both ways.

A row picked in the table rings its fixation marker or word box in the figure;
a click on a marker or box picks its row and scrolls it into view. The link is
view-only, like the figure's zoom: it draws over the embedded figure in the
browser and never changes the figure, its exports or its settings.

The figure lives in `tabs._render_true_scale_chart`'s same-origin iframe, so a
small v2 component on the page reaches its Plotly graph div by id, as the
Export subtab's image button does. Fixations are found in the figure by the
``publication_order`` (their ``order_in_trial``) the builder stamps on each
fixation trace's ``meta``, at the positions the figure drew them — snapped or
drift-corrected positions included; word boxes by the data's own rectangles
(`measures.word_box_bounds`), which is what the figure outlines.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple, cast

import numpy as np
import pandas as pd
import streamlit as st

from .constants import WORD_KEY
from .icons import spoken
from .measures import fixation_clock, word_box_bounds
from .session_keys import SINGLE_DATA_PANEL
from .widget_model import edit_model

if TYPE_CHECKING:
    from streamlit.components.v2.types import ComponentRenderer
    from streamlit.delta_generator import DeltaGenerator

#: The panel's state, on the link as ``data_panel=``: closed, or the table shown.
PANEL_OFF = "Off"
PANEL_FIXATIONS = "Fixations"
PANEL_AOIS = "AOIs"
PANEL_TABLES = (PANEL_FIXATIONS, PANEL_AOIS)
PANEL_CHOICES = (PANEL_OFF, *PANEL_TABLES)

#: The table a reopened panel shows: the one it showed when it was closed.
_LAST_TABLE_KEY = "_data_panel_last_table"
#: Each table's selection (`st.dataframe` state), by table.
TABLE_KEYS = {
    PANEL_FIXATIONS: "data_panel_fixation_rows",
    PANEL_AOIS: "data_panel_aoi_rows",
}
#: The reading the selections belong to; a new one clears them.
_SCOPE_KEY = "_data_panel_scope"
#: One-shot: a click in the figure picked the row, so the table scrolls to it.
_SCROLL_KEY = "_data_panel_scroll"
LINK_COMPONENT_KEY = "data_panel_link"
GRID_CONTAINER_KEY = "data_panel_grid"

_ROW_PX = 35
#: Narrow numeric columns, so the panel shows most of a row without scrolling.
_COLUMN_WIDTHS = {
    "#": st.column_config.NumberColumn(width=44),
    "Word": st.column_config.TextColumn(width=96),
    "Onset (ms)": st.column_config.NumberColumn(
        "Onset", width=64, help="ms from the first fixation"
    ),
    "Duration (ms)": st.column_config.NumberColumn(
        "Dur.", width=52, help="Duration, ms"
    ),
    "X": st.column_config.NumberColumn(width=60),
    "Y": st.column_config.NumberColumn(width=56),
    "Word ID": st.column_config.Column(width=64),
    "Line": st.column_config.NumberColumn(width=48),
    "Left": st.column_config.NumberColumn(width=60),
    "Top": st.column_config.NumberColumn(width=56),
    "Width": st.column_config.NumberColumn(width=56),
    "Height": st.column_config.NumberColumn(width=56),
}
_MAX_TABLE_PX = 560


def panel_table() -> str | None:
    """The table the panel shows, or ``None`` when it is closed."""
    value = st.session_state.get(SINGLE_DATA_PANEL, PANEL_OFF)
    return str(value) if value in PANEL_TABLES else None


def _toggle_panel() -> None:
    state = st.session_state
    current = state.get(SINGLE_DATA_PANEL, PANEL_OFF)
    if current in PANEL_TABLES:
        state[_LAST_TABLE_KEY] = current
        state[SINGLE_DATA_PANEL] = PANEL_OFF
    else:
        last = state.get(_LAST_TABLE_KEY)
        state[SINGLE_DATA_PANEL] = last if last in PANEL_TABLES else PANEL_FIXATIONS


def render_toggle(host: DeltaGenerator) -> None:
    """The button that opens and closes the panel."""
    open_ = panel_table() is not None
    host.button(
        spoken("Hide the data panel" if open_ else "Show the data panel"),
        icon=":material/left_panel_close:" if open_ else ":material/left_panel_open:",
        key="data_panel_toggle",
        help=(
            "Hide the data panel."
            if open_
            else "Show the trial’s fixations and areas of interest beside the "
            "plot. Click a row to find it in the figure, or a fixation or word "
            "box to find its row."
        ),
        on_click=_toggle_panel,
    )


def _word_lookup(words: pd.DataFrame) -> pd.DataFrame:
    """One row per numeric Word ID: its text and the ID as the data spells it."""
    if words.empty or "word_id" not in words.columns:
        return pd.DataFrame(columns=["word_id", "Word", "Word ID"])
    shown_id = words[WORD_KEY] if WORD_KEY in words.columns else words["word_id"]
    text = words["text"] if "text" in words.columns else pd.Series(pd.NA, words.index)
    lookup = pd.DataFrame(
        {"word_id": words["word_id"], "Word": text, "Word ID": shown_id}
    )
    return lookup.dropna(subset=["word_id"]).drop_duplicates("word_id")


def _rounded(values: pd.Series, digits: int) -> pd.Series:
    return cast("pd.Series", pd.to_numeric(values, errors="coerce")).round(digits)


def fixation_table(fixations: pd.DataFrame, words: pd.DataFrame) -> pd.DataFrame:
    """The fixations in reading order, one row each.

    ``#`` is ``order_in_trial``, the fixation's identity in the figure;
    ``Onset (ms)`` is from the reading's first fixation (`measures.fixation_clock`).
    """
    columns = ["#", "Word", "Onset (ms)", "Duration (ms)", "X", "Y", "Word ID"]
    if fixations.empty or "order_in_trial" not in fixations.columns:
        return pd.DataFrame(columns=columns)
    ordered = fixations.sort_values("timestamp_ms", kind="stable").reset_index(
        drop=True
    )
    onsets, _recorded = fixation_clock(ordered)
    table = pd.DataFrame(
        {
            "#": pd.to_numeric(ordered["order_in_trial"], errors="coerce").astype(
                "Int64"
            ),
            "Onset (ms)": np.round(onsets, 1),
            "Duration (ms)": _rounded(ordered.get("duration_ms", pd.Series()), 1),
            "X": _rounded(ordered["x"], 1),
            "Y": _rounded(ordered["y"], 1),
        }
    )
    if "word_id" in ordered.columns:
        joined = ordered[["word_id"]].merge(
            _word_lookup(words), on="word_id", how="left"
        )
        table["Word ID"] = joined["Word ID"].to_numpy()
        table["Word"] = joined["Word"].to_numpy()
    else:
        table["Word ID"] = pd.NA
        table["Word"] = pd.NA
    return cast("pd.DataFrame", table[columns])


def aoi_table(words: pd.DataFrame) -> pd.DataFrame:
    """The word boxes in the data's own order: ID, word, line and rectangle."""
    columns = ["Word", "Word ID", "Line", "Left", "Top", "Width", "Height"]
    if words.empty:
        return pd.DataFrame(columns=columns)
    rows = words.reset_index(drop=True)
    shown_id = rows[WORD_KEY] if WORD_KEY in rows.columns else rows.get("word_id")
    table = pd.DataFrame(
        {
            "Word ID": shown_id,
            "Word": rows.get("text"),
            "Line": rows.get("line_idx"),
            "Left": _rounded(rows["x"], 1),
            "Top": _rounded(rows["y"], 1),
            "Width": _rounded(rows["width"], 1),
            "Height": _rounded(rows["height"], 1),
        }
    )
    return cast("pd.DataFrame", table[columns])


def aoi_boxes(words: pd.DataFrame) -> list[list[float] | None]:
    """Each word's ``[x0, y0, x1, y1]`` in data units, ``None`` when incomplete."""
    boxes: list[list[float] | None] = []
    for edges in zip(*word_box_bounds(words.reset_index(drop=True)), strict=True):
        boxes.append(
            [float(v) for v in edges] if all(np.isfinite(v) for v in edges) else None
        )
    return boxes


def _selected_row(table: str, n_rows: int) -> int | None:
    state = st.session_state.get(TABLE_KEYS[table])
    rows = []
    if isinstance(state, dict):
        rows = (state.get("selection") or {}).get("rows") or []
    else:
        rows = getattr(getattr(state, "selection", None), "rows", None) or []
    row = rows[0] if rows else None
    return row if isinstance(row, int) and 0 <= row < n_rows else None


def _select(table: str, row: int | None) -> None:
    st.session_state[TABLE_KEYS[table]] = {
        "selection": {"rows": [] if row is None else [row], "columns": [], "cells": []}
    }


def _forget_selection_on_new_reading(scope: tuple[object, ...]) -> None:
    state = st.session_state
    if state.get(_SCOPE_KEY) != scope:
        state[_SCOPE_KEY] = scope
        for key in TABLE_KEYS.values():
            state.pop(key, None)
        state.pop(_SCROLL_KEY, None)


def _on_pick() -> None:
    """``on_pick_change``: a marker or word box was clicked in the figure."""
    result = st.session_state.get(LINK_COMPONENT_KEY)
    pick = getattr(result, "pick", None)
    if pick is None and isinstance(result, dict):
        pick = result.get("pick")
    if not isinstance(pick, dict) or pick.get("table") not in PANEL_TABLES:
        return
    row = pick.get("row")
    if not isinstance(row, int):
        return
    _select(pick["table"], row)
    st.session_state[_SCROLL_KEY] = True


def _close_panel() -> None:
    state = st.session_state
    current = state.get(SINGLE_DATA_PANEL)
    if current in PANEL_TABLES:
        state[_LAST_TABLE_KEY] = current
    state[SINGLE_DATA_PANEL] = PANEL_OFF


def _detail(table: str, frame: pd.DataFrame, row: int | None) -> str:
    """One line about the selected row, or how to pick one."""
    if row is None:
        what = "a fixation" if table == PANEL_FIXATIONS else "a word box"
        return f"Click a row, or {what} in the figure."
    rec = frame.iloc[row]

    def num(value: object, unit: str = "") -> str:
        return "–" if pd.isna(value) else f"{value:,.1f}".rstrip("0").rstrip(".") + unit

    if table == PANEL_FIXATIONS:
        word = "" if pd.isna(rec["Word"]) else f" · on “{rec['Word']}”"
        return (
            f"**Fixation {rec['#']}** · onset {num(rec['Onset (ms)'], ' ms')} · "
            f"{num(rec['Duration (ms)'], ' ms')} · "
            f"({num(rec['X'])}, {num(rec['Y'])}){word}"
        )
    word = "(no text)" if pd.isna(rec["Word"]) else f"“{rec['Word']}”"
    word_id = "–" if pd.isna(rec["Word ID"]) else rec["Word ID"]
    return (
        f"**{word}** · ID {word_id} · "
        f"({num(rec['Left'])}, {num(rec['Top'])}) · "
        f"{num(rec['Width'])} × {num(rec['Height'])}"
    )


_LINK_CSS = ":host { display: none; }"

_LINK_JS = r"""
export default function (component) {
  const { data, parentElement, setTriggerValue } = component;
  const link = parentElement.__spsDataLink || (parentElement.__spsDataLink = {
    gd: null, detach: null, retry: null, nonce: 0,
  });
  link.data = data;

  const SVGNS = 'http://www.w3.org/2000/svg';
  const findPlot = () => {
    for (const frame of document.querySelectorAll('iframe')) {
      try {  // a cross-origin frame (an extension's, a host's) throws here
        const gd = frame.contentDocument && frame.contentDocument.getElementById(data.plot_id);
        if (gd && gd._fullLayout && gd._fullLayout.xaxis) return gd;
      } catch (err) { /* not ours */ }
    }
    return null;
  };

  // The fixation markers as drawn: order_in_trial -> {x, y, r} in data units
  // and marker pixels, from the traces carrying `meta.publication_order`.
  const markers = (gd) => {
    const out = new Map();
    for (const trace of gd._fullData || []) {
      const order = trace.meta && trace.meta.publication_order;
      if (!Array.isArray(order) || trace.visible !== true) continue;
      if (trace.xaxis !== 'x' || trace.yaxis !== 'y') continue;
      const size = trace.marker && trace.marker.size;
      for (let i = 0; i < order.length; i++) {
        const x = Number(trace.x[i]), y = Number(trace.y[i]);
        if (!Number.isFinite(x) || !Number.isFinite(y) || out.has(order[i])) continue;
        const s = Number(size && size.length !== undefined ? size[i] : size);
        out.set(order[i], { x, y, r: Number.isFinite(s) ? s / 2 : 6 });
      }
    }
    return out;
  };

  const toPx = (gd, x, y) => {
    const fl = gd._fullLayout;
    return [fl.xaxis._offset + fl.xaxis.d2p(x), fl.yaxis._offset + fl.yaxis.d2p(y)];
  };

  // The click's position in figure pixels: the figure is CSS-scaled (and
  // zoomed) as a whole, so the graph div's on-screen box over its layout size
  // is the scale.
  const eventPx = (gd, e) => {
    const box = gd.getBoundingClientRect();
    const scale = box.width / gd._fullLayout.width;
    return [(e.clientX - box.left) / scale, (e.clientY - box.top) / scale];
  };

  const hit = (gd, e) => {
    const d = link.data;
    const [px, py] = eventPx(gd, e);
    if (d.table === 'Fixations') {
      let best = null, bestDist = Infinity;
      for (const [order, m] of markers(gd)) {
        const [mx, my] = toPx(gd, m.x, m.y);
        const dist = Math.hypot(px - mx, py - my);
        if (dist <= Math.max(m.r + 3, 7) && dist < bestDist) { best = order; bestDist = dist; }
      }
      if (best === null) return null;
      const row = d.orders.indexOf(best);
      return row < 0 ? null : row;
    }
    if (!d.spatial) return null;
    const fl = gd._fullLayout;
    const x = fl.xaxis.p2d(px - fl.xaxis._offset), y = fl.yaxis.p2d(py - fl.yaxis._offset);
    let best = null, bestArea = Infinity;
    d.boxes.forEach((b, row) => {
      if (!b) return;
      // Half-open, as `measures.word_box_contains`: a shared edge belongs to
      // the box that starts there.
      if (x >= b[0] && x < b[2] && y >= b[1] && y < b[3]) {
        const area = (b[2] - b[0]) * (b[3] - b[1]);
        if (area < bestArea) { best = row; bestArea = area; }
      }
    });
    return best;
  };

  const draw = () => {
    const gd = link.gd;
    if (!gd || !gd._fullLayout || !gd._fullLayout.xaxis) return;
    const layers = gd.querySelectorAll('svg.main-svg');
    const top = layers[layers.length - 1];
    if (!top) return;
    let g = top.querySelector('g.sps-data-link');
    if (!g) {
      g = gd.ownerDocument.createElementNS(SVGNS, 'g');
      g.setAttribute('class', 'sps-data-link');
      g.setAttribute('pointer-events', 'none');
      g.setAttribute('aria-hidden', 'true');
      top.appendChild(g);
    }
    g.replaceChildren();
    const d = link.data, row = d.selected;
    if (row === null || row === undefined) return;
    const make = (tag, attrs) => {
      const el = gd.ownerDocument.createElementNS(SVGNS, tag);
      for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
      g.appendChild(el);
      return el;
    };
    const ring = { fill: 'none', 'stroke-linejoin': 'round' };
    if (d.table === 'Fixations') {
      const m = markers(gd).get(d.orders[row]);
      if (!m) return;
      const [cx, cy] = toPx(gd, m.x, m.y);
      const r = m.r + 5;
      make('circle', { cx, cy, r, ...ring, stroke: '#111', 'stroke-width': 6, 'stroke-opacity': 0.55 });
      make('circle', { cx, cy, r, ...ring, stroke: '#FFC400', 'stroke-width': 3 });
      return;
    }
    const b = d.spatial && d.boxes[row];
    if (!b) return;
    const [x0, y0] = toPx(gd, b[0], b[1]);
    const [x1, y1] = toPx(gd, b[2], b[3]);
    const rect = {
      x: Math.min(x0, x1) - 2, y: Math.min(y0, y1) - 2,
      width: Math.abs(x1 - x0) + 4, height: Math.abs(y1 - y0) + 4, rx: 3,
    };
    make('rect', { ...rect, fill: '#FFC400', 'fill-opacity': 0.22, stroke: '#111',
                   'stroke-width': 5, 'stroke-opacity': 0.55 });
    make('rect', { ...rect, fill: 'none', stroke: '#FFC400', 'stroke-width': 2.5 });
  };

  const attach = (gd) => {
    let down = null;
    const onDown = (e) => { down = e.button === 0 ? [e.clientX, e.clientY] : null; };
    const onClick = (e) => {
      if (!down || Math.abs(e.clientX - down[0]) + Math.abs(e.clientY - down[1]) > 4) return;
      if (e.target.closest && e.target.closest('.modebar, .legend, .updatemenu-container')) return;
      const row = hit(gd, e);
      if (row === null) return;
      link.data = { ...link.data, selected: row };
      draw();
      link.nonce += 1;
      setTriggerValue('pick', { table: link.data.table, row, nonce: link.nonce });
    };
    // A pointer over something clickable says so.
    const onMove = (e) => {
      const drag = gd.querySelector('.nsewdrag');
      if (drag) drag.style.cursor = hit(gd, e) === null ? '' : 'pointer';
    };
    gd.addEventListener('mousedown', onDown, true);
    gd.addEventListener('click', onClick, true);
    gd.addEventListener('mousemove', onMove);
    if (gd.on) gd.on('plotly_afterplot', draw);
    return () => {
      gd.removeEventListener('mousedown', onDown, true);
      gd.removeEventListener('click', onClick, true);
      gd.removeEventListener('mousemove', onMove);
      if (gd.removeListener) gd.removeListener('plotly_afterplot', draw);
      const drag = gd.querySelector('.nsewdrag');
      if (drag) drag.style.cursor = '';
      const g = gd.querySelector('g.sps-data-link');
      if (g) g.remove();
    };
  };

  // The figure redraws in a new iframe for each new reading or setting, and
  // may still be loading on this run: look for it until it is there.
  const connect = (tries) => {
    clearTimeout(link.retry);
    const gd = findPlot();
    if (gd && gd !== link.gd) {
      if (link.detach) link.detach();
      link.gd = gd;
      link.detach = attach(gd);
    }
    if (link.gd && link.gd.isConnected) draw();
    if ((!gd || !gd.isConnected) && tries > 0) {
      link.retry = setTimeout(() => connect(tries - 1), 250);
    }
  };
  connect(80);

  // A row a click in the figure picked is scrolled into view in the table.
  if (data.scroll && data.selected !== null) {
    setTimeout(() => {
      const scroller = document.querySelector(
        `.st-key-${data.grid_key} .dvn-scroller`);
      if (!scroller) return;
      const top = data.selected * data.row_px;
      const room = scroller.clientHeight - data.row_px;  // under the header
      if (top < scroller.scrollTop || top + data.row_px > scroller.scrollTop + room) {
        scroller.scrollTop = Math.max(0, top - room / 2);
      }
    }, 60);
  }

  return () => {
    clearTimeout(link.retry);
    if (link.detach) link.detach();
    link.gd = null;
    link.detach = null;
  };
}
"""


def _link_component() -> ComponentRenderer:
    """Register once per script run (the v2 registry is run-scoped in AppTest)."""
    return st.components.v2.component(
        "scanpath_data_link", html="", css=_LINK_CSS, js=_LINK_JS
    )


class FigureLink(NamedTuple):
    """The figure the table links to.

    ``plot_id`` is its graph div, ``None`` when the figure shown cannot be
    linked (``note`` says why). ``spatial`` says it draws the screen, so word
    boxes are where the data puts them."""

    plot_id: str | None
    spatial: bool
    note: str | None = None


def render_panel(
    host: DeltaGenerator,
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    figure: FigureLink,
    scope: tuple[object, ...],
) -> None:
    """Draw the open panel into ``host``. ``scope`` names the reading; a new
    one clears the selection."""
    plot_id, spatial, unlinked_note = figure
    table = panel_table()
    if table is None:
        return
    _forget_selection_on_new_reading(scope)
    with host:
        edit_model(
            st.segmented_control,
            "Table",
            key=SINGLE_DATA_PANEL,
            options=list(PANEL_TABLES),
            required=True,
            label_visibility="collapsed",
            width="stretch",
        )
        table = panel_table() or PANEL_FIXATIONS
        frame = (
            fixation_table(fixations, words)
            if table == PANEL_FIXATIONS
            else aoi_table(words)
        )
        selected = _selected_row(table, len(frame))
        st.markdown(_detail(table, frame, selected))
        if frame.empty:
            st.caption(
                "This reading has no fixations."
                if table == PANEL_FIXATIONS
                else "This reading has no word boxes."
            )
        with st.container(key=GRID_CONTAINER_KEY):
            event = st.dataframe(
                frame,
                key=TABLE_KEYS[table],
                on_select="rerun",
                selection_mode="single-row",
                hide_index=True,
                width="stretch",
                height=min(_ROW_PX * (len(frame) + 1) + 3, _MAX_TABLE_PX),
                row_height=_ROW_PX,
                column_config=_COLUMN_WIDTHS,
            )
        rows = getattr(getattr(event, "selection", None), "rows", None) or []
        selected = rows[0] if rows and rows[0] < len(frame) else None
        if table == PANEL_AOIS and not spatial:
            st.caption("Word boxes are found in the figure only on screen axes.")
        if plot_id is None:
            if unlinked_note:
                st.caption(unlinked_note)
            st.session_state.pop(_SCROLL_KEY, None)
            return
        _link_component()(
            key=LINK_COMPONENT_KEY,
            data={
                "plot_id": plot_id,
                "table": table,
                "selected": selected,
                "orders": [None if pd.isna(v) else int(v) for v in frame["#"]]
                if table == PANEL_FIXATIONS
                else [],
                "boxes": aoi_boxes(words) if table == PANEL_AOIS else [],
                "spatial": spatial,
                "scroll": bool(st.session_state.pop(_SCROLL_KEY, False)),
                "grid_key": GRID_CONTAINER_KEY,
                "row_px": _ROW_PX,
            },
            on_pick_change=_on_pick,
            height=0,
        )
