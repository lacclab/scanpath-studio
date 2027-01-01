"""The data panel beside the Scanpath figure: the trial's fixations or AOIs in a
table, linked to the figure both ways.

Rows picked in the table ring their fixation markers or word boxes in the
figure; a click on a marker or box picks its row and scrolls it into view, a
Cmd/Ctrl+click adds it to the picked rows or takes it out, and the figure's box
and lasso select pick every fixation or box inside the shape (the last two open
the panel when it is closed). The link is view-only, like the figure's zoom: it
draws over the embedded figure in the browser and never changes the figure. The Export
subtab marks the picked items in the figure it saves, as do links, code and
settings files (`selection.included_selection`), and the images the browser
copies or its toolbar's camera saves (``link.marked``).

The figure lives in `tabs.render_true_scale_chart`'s same-origin iframe, so a
small v2 component on the page reaches its Plotly graph div by id, as the
Export subtab's image button does. Fixations are found in the figure by the
``publication_event`` (their within-reading key) the builder stamps on each
fixation trace's ``meta``, at the positions the figure drew them — snapped or
drift-corrected positions included; word boxes by the data's own rectangles
(`measures.word_box_rectangles`), which is what the figure outlines.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, MutableMapping, Sequence
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, NamedTuple, cast

import numpy as np
import pandas as pd
import streamlit as st

from ..analysis.measures import (
    assign_fixations_to_words,
    cluster_word_lines,
    word_box_bounds,
    word_box_rectangles,
)
from ..dataio.annotation_highlights import drawn_parts
from ..dataio.annotations import (
    Key,
    annotate_items,
    item_marks,
    reading_key,
)
from ..dataio.data import (
    PER_TRIAL_CACHE_ENTRIES,
    FrameKey,
    frame_fingerprint,
    in_fixation_order,
    recorded_fixations,
)
from ..dataio.item_annotations import (
    ANNOTATED_COLUMNS,
    FIXATIONS,
    WORDS,
    Change,
    Item,
    Mark,
    mark_for,
    marks_for,
    row_items,
    row_screens,
)
from ..dataio.multipart import SCREEN_ID, grouping_columns
from ..dataio.selection import fixation_names, names_of_words
from ..figures import chart_axes
from ..figures.figure_style import (
    DEFAULT_SELECTED_WORD_STYLE,
    DEFAULT_SELECTION_COLOR,
    DEFAULT_SELECTION_SYMBOL,
    FIXATION_GLYPH_SIZE_SCALE,
    FIXATION_RING_SCALES,
)
from ..shared.constants import WORD_KEY
from ..shared.icons import ICONS, spoken
from ..shared.session_keys import (
    EXPORT_SELECTION,
    SELECTION_READING,
    SELECTION_STATE_KEYS,
    SINGLE_COMPARE_TOGGLE,
    SINGLE_DATA_PANEL,
)
from . import context_menu, ui_mode
from .phrases_ui import render_aoi_phrase
from .widget_model import edit_model

if TYPE_CHECKING:
    from streamlit.components.v2.types import ComponentRenderer
    from streamlit.delta_generator import DeltaGenerator

    from ..figures.figure_fields import FigureSettings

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
#: Each table's kept selection: the names (`selection`) of its picked rows,
#: which outlive the table being closed or switched.
_PICKED_KEYS = {
    PANEL_FIXATIONS: SELECTION_STATE_KEYS["selected_fixations"],
    PANEL_AOIS: SELECTION_STATE_KEYS["selected_words"],
}
#: Each table's row names, and the rows it was last drawn with selected: rows
#: that differ from them are the user's new selection.
_NAMES_KEY = "_data_panel_names"
_DRAWN_ROWS_KEY = "_data_panel_drawn_rows"
#: One-shot: a click or a selection in the figure picked rows, so the table
#: scrolls to the row clicked, or to the first one a box or lasso picked.
_SCROLL_KEY = "_data_panel_scroll"
_REQUESTED_WORD = "_data_panel_requested_word"
#: The nonce of the last pick reported from the figure.
_PICK_NONCE_KEY = "_data_panel_pick_nonce"
LINK_COMPONENT_KEY = "data_panel_link"
GRID_CONTAINER_KEY = "data_panel_grid"

_ROW_PX = 35
#: Narrow numeric columns, so the panel shows most of a row without scrolling.
_COLUMN_WIDTHS = {
    "#": st.column_config.NumberColumn(width=44),
    "Flagged": st.column_config.CheckboxColumn(
        "⚑",
        width=40,
        help="Flagged for review. Right-click it in the figure to clear the flag.",
    ),
    "Tags": st.column_config.ListColumn(width=110),
    "Word": st.column_config.TextColumn(width=96),
    "Onset (ms)": st.column_config.NumberColumn(
        "Onset",
        width=64,
        help="ms from the first recorded onset. Blank where the data has none.",
    ),
    "Screen (ms)": st.column_config.NumberColumn(
        "Screen", width=72, help="Milliseconds since the first fixation on this screen"
    ),
    "Trial (ms)": st.column_config.NumberColumn(
        "Trial",
        width=64,
        help="Milliseconds since the first fixation of the whole trial",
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
        icon=ICONS["data_panel_close" if open_ else "data_panel_open"],
        key="data_panel_toggle",
        help=(
            "Hide the data panel."
            if open_
            else "Show the trial’s fixations and areas of interest beside the "
            "plot. Click a row to find it in the figure, or a fixation or word "
            "box to find its row. ⌘/Ctrl+click, box select or lasso select in "
            "the figure picks several."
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
    return pd.to_numeric(values, errors="coerce").round(digits)


@st.cache_data(show_spinner=False, max_entries=PER_TRIAL_CACHE_ENTRIES)
def _c_placed_word_ids(
    _fixations: pd.DataFrame,
    _words: pd.DataFrame,
    cache_key: tuple[FrameKey, FrameKey],  # noqa: ARG001 — the cache key
) -> np.ndarray:
    """`measures.assign_fixations_to_words`'s word ids for one trial's fixations,
    cached so a rerun of the open panel does not place them again.
    ``cache_key`` is both frames' `data.frame_fingerprint`."""
    return assign_fixations_to_words(_fixations, _words)["word_id"].to_numpy()


def _placed_on_words(fixations: pd.DataFrame, words: pd.DataFrame) -> pd.DataFrame:
    """``fixations`` with each one the data gives no word placed in its word box.

    Placement groups by the reading's ids and screen, so frames that don't
    carry the same ones (a table without ids, a screen id in one table only)
    are left as they are rather than refused."""
    keys = grouping_columns(fixations)
    if words.empty or not keys or keys != grouping_columns(words):
        return fixations
    key = (frame_fingerprint(fixations), frame_fingerprint(words))
    return fixations.assign(word_id=_c_placed_word_ids(fixations, words, key))


def fixation_table(
    fixations: pd.DataFrame,
    words: pd.DataFrame,
    *,
    marks: Sequence[Mark] = (),
) -> pd.DataFrame:
    """The fixations in reading order, one row each.

    ``#`` is the displayed ``order_in_trial``;
    ``Onset (ms)`` counts from the first recorded onset and is blank for a
    fixation without one: the times a replay estimates stay in the replay.
    A fixation the data gives no word is placed in the word box it falls in,
    as the reading measures place it (`measures.assign_fixations_to_words`).
    ``marks`` are the reading's annotated fixations (:func:`_add_marks`).
    """
    columns = ["#", "Word", "Onset (ms)", "Duration (ms)", "X", "Y", "Word ID"]
    if fixations.empty or "order_in_trial" not in fixations.columns:
        return pd.DataFrame(columns=columns)
    ordered = in_fixation_order(fixations).reset_index(drop=True)
    stamp = (
        chart_axes.recorded_onsets(ordered).astype(float)
        if "timestamp_ms" in ordered
        else pd.Series(np.nan, index=ordered.index)
    )
    known = stamp.dropna()
    zero = known.iloc[0] if len(known) else np.nan
    measurements = recorded_fixations(ordered)
    table = pd.DataFrame(
        {
            "#": pd.to_numeric(ordered["order_in_trial"], errors="coerce").astype(
                "Int64"
            ),
            "Onset (ms)": (stamp - zero).round(1),
            "Duration (ms)": _rounded(measurements.get("duration_ms", pd.Series()), 1),
            "X": _rounded(measurements["x"], 1),
            "Y": _rounded(measurements["y"], 1),
        }
    )
    if len(known) == len(ordered) and SCREEN_ID in ordered:
        table = table.rename(columns={"Onset (ms)": "Screen (ms)"})
        columns[2] = "Screen (ms)"
        if chart_axes.SCREEN_START in ordered.attrs:
            table["Screen (ms)"] = (
                stamp - ordered.attrs[chart_axes.SCREEN_START]
            ).round(1)
        table["Trial (ms)"] = (stamp - chart_axes.origin_ms(ordered)).round(1)
        table["Recorded timestamp (ms)"] = stamp
        columns.insert(3, "Trial (ms)")
        columns.append("Recorded timestamp (ms)")
    placed = _placed_on_words(ordered, words)
    if "word_id" in placed.columns:
        joined = placed[["word_id"]].merge(
            _word_lookup(words), on="word_id", how="left"
        )
        table["Word ID"] = joined["Word ID"].to_numpy()
        table["Word"] = joined["Word"].to_numpy()
    else:
        table["Word ID"] = pd.NA
        table["Word"] = pd.NA
    return _add_marks(table[columns], FIXATIONS, marks, ordered, after="#")


def _add_marks(
    table: pd.DataFrame,
    kind: str,
    marks: Sequence[Mark],
    rows: pd.DataFrame,
    *,
    after: str,
) -> pd.DataFrame:
    """``table`` with a ``Flagged`` and a ``Tags`` column behind ``after``,
    each while an item shown has one. ``rows`` are the data's rows behind the
    table's, in its order."""
    if not marks:
        return table
    found = marks_for(kind, marks, row_items(kind, rows))
    at = list(table.columns).index(after) + 1
    if any(mark and mark["tags"] for mark in found):
        table.insert(at, "Tags", [list(mark["tags"]) if mark else [] for mark in found])
    if any(mark and mark["flagged"] for mark in found):
        table.insert(at, "Flagged", [bool(mark and mark["flagged"]) for mark in found])
    return table


def _line_numbers(words: pd.DataFrame) -> pd.Series:
    """Each word's line: the data's own number, or the line drawn when the data
    has none. Normalization fills a missing line column with 1 for every word."""
    recorded = words.get("line_idx")
    if recorded is not None and not recorded.eq(1).all():
        return recorded
    drawn = cluster_word_lines(words) + 1
    return drawn.astype("Int64").where(words["y"].notna())


def aoi_table(words: pd.DataFrame, *, marks: Sequence[Mark] = ()) -> pd.DataFrame:
    """The word boxes in the data's own order: ID, word, line and rectangle.
    ``marks`` are the reading's annotated words (:func:`_add_marks`)."""
    columns = ["Word", "Word ID", "Line", "Left", "Top", "Width", "Height"]
    if words.empty:
        return pd.DataFrame(columns=columns)
    rows = words.reset_index(drop=True)
    shown_id = rows[WORD_KEY] if WORD_KEY in rows.columns else rows.get("word_id")
    table = pd.DataFrame(
        {
            "Word ID": shown_id,
            "Word": rows.get("text"),
            "Line": _line_numbers(rows),
            "Left": _rounded(rows["x"], 1),
            "Top": _rounded(rows["y"], 1),
            "Width": _rounded(rows["width"], 1),
            "Height": _rounded(rows["height"], 1),
        }
    )
    return _add_marks(table[columns], WORDS, marks, rows, after="Word")


def aoi_boxes(words: pd.DataFrame) -> list[list[float] | None]:
    """Each word's rectangles as consecutive x0, y0, x1, y1 groups.

    A selection is a word row. Clicking any one of its rectangles picks
    that row, while the space between its rectangles belongs to neither.
    """
    boxes: list[list[float] | None] = [None] * len(words)
    bounds, owners = word_box_rectangles(words.reset_index(drop=True))
    for row, *edges in zip(owners, *bounds, strict=True):
        if all(np.isfinite(v) for v in edges):
            coords = boxes[row]
            if coords is None:
                boxes[row] = coords = []
            coords.extend(float(v) for v in edges)
    return boxes


def _valid_rows(rows: object, n_rows: int | None = None) -> list[int]:
    """The distinct row positions in ``rows``, in order, inside the table."""
    if not isinstance(rows, (list, tuple)):
        return []
    valid = [
        row
        for row in rows
        if isinstance(row, int)
        and not isinstance(row, bool)
        and row >= 0
        and (n_rows is None or row < n_rows)
    ]
    return list(dict.fromkeys(valid))


def _selected_rows(table: str, n_rows: int) -> list[int]:
    state = st.session_state.get(TABLE_KEYS[table])
    if isinstance(state, dict):
        rows = (state.get("selection") or {}).get("rows")
    else:
        rows = getattr(getattr(state, "selection", None), "rows", None)
    return _valid_rows(rows, n_rows)


def _selection_state(rows: list[int]) -> dict[str, Any]:
    return {"selection": {"rows": list(rows), "columns": [], "cells": []}}


def _select(table: str, rows: list[int]) -> None:
    st.session_state[TABLE_KEYS[table]] = _selection_state(rows)


def _forget_selection(session: MutableMapping[Any, Any]) -> None:
    for table, key in TABLE_KEYS.items():
        # Written empty, not dropped: the browser keeps the rows of a table it
        # still shows ticked until it is sent others.
        if key in session:
            session[key] = _selection_state([])
        session.pop(_PICKED_KEYS[table], None)
    for key in (_NAMES_KEY, _DRAWN_ROWS_KEY, _SCROLL_KEY):
        session.pop(key, None)


def _reading(scope: tuple[object, ...]) -> tuple[object, ...]:
    """The reading a scope names, whichever fixation window it is seen in."""
    return scope[:4]


def request_word(reading: tuple[object, ...], word_id: object) -> None:
    """Open AOIs now and resolve the profile's word once the screen is known."""
    st.session_state[SINGLE_DATA_PANEL] = PANEL_AOIS
    st.session_state[_REQUESTED_WORD] = (reading, word_id)


def _reveal_word(words: pd.DataFrame) -> None:
    """Return only axes that crop the requested word to the full screen."""
    from .controls import forget_color_range

    if not {"x", "y", "width", "height"} <= set(words):
        return
    x0, y0, x1, y1 = word_box_bounds(words)
    for key, lower, upper in (("global_x_range", x0, x1), ("global_y_range", y0, y1)):
        limits = st.session_state.get(key)
        if limits is not None and (
            (lower < limits[0]).any() or (upper > limits[1]).any()
        ):
            forget_color_range(key)


def pick_requested_word(scope: tuple[object, ...], words: pd.DataFrame) -> None:
    """Resolve a profile's word on this screen before the axis controls draw."""
    state = st.session_state
    pending = state.pop(_REQUESTED_WORD, None)
    if pending is None:
        return
    reading, word_id = pending
    rows = (
        np.flatnonzero(words["word_id"].eq(word_id).fillna(False)).tolist()
        if reading == _reading(scope) and "word_id" in words
        else []
    )
    if not rows:
        st.toast("The requested word is unavailable on this screen.")
        return
    _reveal_word(words.iloc[rows])
    _forget_selection(state)
    state[SELECTION_READING] = reading
    select_aois(rows)


def bind_selection(
    scope: tuple[object, ...], words: pd.DataFrame, fixations: pd.DataFrame
) -> None:
    """Bring the kept selection and the open table's rows together, before the
    figure is drawn from it. ``scope`` names the reading; a new one clears the
    selection.

    Rows picked since the table was last drawn replace the kept names; else
    the table shows the kept names' rows, where this window has them."""
    state = st.session_state
    if state.get(SELECTION_READING, _reading(scope)) != _reading(scope):
        _forget_selection(state)
    state[SELECTION_READING] = _reading(scope)
    names = {
        PANEL_FIXATIONS: fixation_names(_reading_orders(fixations)),
        PANEL_AOIS: names_of_words(words),
    }
    earlier = state.get(_NAMES_KEY) or names
    state[_NAMES_KEY] = names
    shown = panel_table()
    drawn = state.setdefault(_DRAWN_ROWS_KEY, {})
    for table, kept in _PICKED_KEYS.items():
        if table == shown and TABLE_KEYS[table] in state:
            picked = sorted(_selected_rows(table, len(earlier[table])))
            if picked != drawn.get(table, []):
                state[kept] = [earlier[table][row] for row in picked]
        rows = _kept_rows(table)
        if table == shown and sorted(_selected_rows(table, len(names[table]))) != rows:
            _select(table, rows)
        drawn[table] = rows


def _kept_rows(table: str) -> list[int]:
    """The rows of ``table`` that the kept selection names, in table order."""
    state = st.session_state
    kept = set(state.get(_PICKED_KEYS[table]) or ())
    names = (state.get(_NAMES_KEY) or {}).get(table, []) if kept else []
    return [row for row, name in enumerate(names) if name in kept]


def _bind_once(
    scope: tuple[object, ...], words: pd.DataFrame, fixations: pd.DataFrame
) -> None:
    """`bind_selection`, unless the selection already belongs to this reading:
    the figure's own binding, earlier in the run, is not repeated."""
    if st.session_state.get(SELECTION_READING) != _reading(scope):
        bind_selection(scope, words, fixations)


def forget_dataset(session: MutableMapping[Any, Any], token: str) -> None:
    """Drop the panel's selections when they belong to the removed dataset
    ``token``, so a dataset that later takes its name starts with none."""
    scope = session.get(SELECTION_READING)
    if isinstance(scope, tuple) and scope and scope[0] == token:
        session.pop(SELECTION_READING, None)
        _forget_selection(session)


def select_aois(rows: list[int]) -> None:
    """Show the words chosen in Word highlights or Stimulus & context."""
    st.session_state[SINGLE_DATA_PANEL] = PANEL_AOIS
    if rows:
        _select(PANEL_AOIS, rows)
        st.session_state[_SCROLL_KEY] = True


def _on_pick() -> None:
    """``on_pick_change``: a click, a Cmd/Ctrl+click or a box/lasso selection
    in the figure.

    The report names the table and the rows it picked (``rows``). A selection
    that picks rows while the panel is closed opens it on that table, so the
    picked rows are seen; one around nothing leaves a closed panel closed.
    """
    state = st.session_state
    result = state.get(LINK_COMPONENT_KEY)
    pick = getattr(result, "pick", None)
    if pick is None and isinstance(result, dict):
        pick = result.get("pick")
    if isinstance(pick, dict):
        state[_PICK_NONCE_KEY] = pick.get("nonce")
    if not isinstance(pick, dict) or pick.get("table") not in PANEL_TABLES:
        return
    raw = pick.get("rows")
    rows = _valid_rows(raw)
    if not isinstance(raw, (list, tuple)) or len(rows) != len(
        dict.fromkeys(map(repr, raw))
    ):
        return
    table = pick["table"]
    _select(table, rows)
    if not rows:
        # A closed panel's table is not read back (`bind_selection`).
        state[_PICKED_KEYS[table]] = []
    if rows and state.get(SINGLE_DATA_PANEL) != table:
        state[SINGLE_DATA_PANEL] = table
    state[_SCROLL_KEY] = bool(rows)


def _num(value: object, unit: str = "") -> str:
    if pd.isna(value):
        return "–"
    return f"{value:,.1f}".rstrip("0").rstrip(".") + unit


#: How many words a several-row detail line names before it stops.
_DETAIL_WORDS = 6


def _word_list(words: pd.Series) -> str:
    """The distinct words in ``words``, in order, quoted, cut after a few."""
    shown = list(dict.fromkeys(str(w) for w in words.dropna()))
    text = ", ".join(f"“{w}”" for w in shown[:_DETAIL_WORDS])
    return text + (", …" if len(shown) > _DETAIL_WORDS else "")


def _detail_of_rows(table: str, picked: pd.DataFrame) -> str:
    """One line about several selected rows: how many, and what they cover."""
    words = _word_list(picked["Word"])
    on = f" · {words}" if words else ""
    if table != PANEL_FIXATIONS:
        return f"**{len(picked)} word boxes**{on}"
    durations = pd.to_numeric(picked["Duration (ms)"], errors="coerce")
    timed = int(durations.count())
    timing = ""
    if timed:
        coverage = (
            f"total {_num(durations.sum(), ' ms')}"
            if timed == len(picked)
            else f"{timed} of {len(picked)} timed"
        )
        timing = f" · {coverage} · mean {_num(durations.mean(), ' ms')}"
    return f"**{len(picked)} fixations**{timing}{on}"


def _detail(table: str, frame: pd.DataFrame, rows: list[int]) -> str:
    """One line about the selected rows, or how to pick some."""
    if not rows:
        what = "a fixation" if table == PANEL_FIXATIONS else "a word box"
        return (
            f"Click a row, or {what} in the figure. ⌘/Ctrl+click, box select "
            "or lasso select in the figure picks several."
        )
    if len(rows) > 1:
        return _detail_of_rows(table, frame.iloc[rows])
    rec = frame.iloc[rows[0]]
    num = _num

    if table == PANEL_FIXATIONS:
        word = "" if pd.isna(rec["Word"]) else f" · on “{rec['Word']}”"
        onset = (
            f"{num(rec['Screen (ms)'], ' ms')} on this screen · {num(rec['Trial (ms)'], ' ms')} into the trial"
            if "Screen (ms)" in rec
            else "no onset recorded"
            if pd.isna(rec["Onset (ms)"])
            else f"onset {num(rec['Onset (ms)'], ' ms')}"
        )
        return (
            f"**Fixation {rec['#']}** · {onset} · "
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
// The page's shared right-click menu, installed by the rail's
// `context_menu` component (absent until it has drawn).
const sharedMenu = () => window.__spsMenu || null;

export default function (component) {
  const { data, parentElement, setTriggerValue } = component;
  // One link per page, kept as Streamlit mounts the component anew.
  const link = window.__spsDataLink || (window.__spsDataLink = {
    // Counted from the clock, so a link drawn anew never repeats a nonce the
    // server already answered.
    gd: null, detach: null, retry: null, nonce: Date.now(), pick: null, run: null,
  });
  // Streamlit can mount the next component before it cleans up the last one:
  // each run lets go of the figure for the one before it, whose late cleanup
  // then leaves this run's marks and handlers alone.
  const release = () => {
    clearTimeout(link.retry);
    if (link.detach) link.detach();
    link.gd = null;
    link.detach = null;
  };
  release();
  const run = {};
  link.run = run;
  // A run that started before the latest pick still carries the selection from
  // before it. Keep the picked rows until a run answers that pick, so a quick
  // second Cmd/Ctrl+click adds to the first.
  const waiting = link.pick && link.pick.table === data.table
    && link.pick.nonce !== data.pick_nonce;
  if (!waiting) link.pick = null;
  link.data = waiting ? { ...data, selected: link.pick.rows } : data;
  // *Copy this word's measures* waits for this run's answer to its pick.
  const answer = data.menu_word_copy;
  if (link.wordCopy && answer && answer.nonce === link.wordCopy.nonce) {
    link.wordCopy.resolve(answer.text);
    link.wordCopy = null;
  }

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

  // The fixation markers as drawn: event key -> {x, y, r} in data units
  // and marker pixels, from the traces carrying `meta.publication_event`.
  const markers = (gd) => {
    const out = new Map();
    for (const trace of gd._fullData || []) {
      const order = trace.meta && trace.meta.publication_event;
      if (!Array.isArray(order) || trace.visible !== true) continue;
      if (trace.xaxis !== 'x' || trace.yaxis !== 'y') continue;
      // A fixation drawn as a character (♥) has a font size, scaled from its own.
      const text = trace.mode === 'text';
      const size = text ? trace.textfont.size : trace.marker && trace.marker.size;
      const half = text ? 2 * link.data.glyph_scale : 2;
      for (let i = 0; i < order.length; i++) {
        const x = Number(trace.x[i]), y = Number(trace.y[i]);
        if (!Number.isFinite(x) || !Number.isFinite(y) || out.has(order[i])) continue;
        const s = Number(size && size.length !== undefined ? size[i] : size);
        out.set(order[i], { x, y, r: Number.isFinite(s) ? s / half : 6 });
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

  // Each table row can own more than one disjoint rectangle.
  function* rectangles(coords) {
    if (!coords) return;
    for (let i = 0; i < coords.length; i += 4) yield coords.slice(i, i + 4);
  }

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
    d.boxes.forEach((coords, row) => {
      for (const b of rectangles(coords)) {
        // Half-open, as `measures.word_box_contains`: a shared edge belongs to
        // the box that starts there.
        if (x >= b[0] && x < b[2] && y >= b[1] && y < b[3]) {
          const area = (b[2] - b[0]) * (b[3] - b[1]);
          if (area < bestArea) { best = row; bestArea = area; }
        }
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
    const d = link.data;
    const make = (tag, attrs) => {
      const el = gd.ownerDocument.createElementNS(SVGNS, tag);
      for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
      g.appendChild(el);
      return el;
    };
    // A saved phrase is independent of the table selection. Keep the
    // underline within the axes while panning or zooming the live plot.
    for (const box of d.marks || []) {
      if (!box) continue;
      const [left, topY] = toPx(gd, box[0], box[1]);
      const [right, bottom] = toPx(gd, box[2], box[3]);
      const { xaxis: x, yaxis: y } = gd._fullLayout;
      const x1 = Math.max(x._offset, Math.min(left, right));
      const x2 = Math.min(x._offset + x._length, Math.max(left, right));
      const line = Math.max(topY, bottom) - 2;
      if (x2 <= x1 || line < y._offset || line > y._offset + y._length) continue;
      make('line', { class: 'sps-phrase', x1, x2, y1: line, y2: line,
                     stroke: '#0072B2', 'stroke-width': 3 });
    }
    // Annotated items keep a dashed outline, panel open or not: a ring on a
    // fixation, a box on a word; orange when flagged, blue with tags only.
    const outline = (tag, shape, flagged) => {
      const cls = flagged ? 'sps-flag' : 'sps-tag';
      make(tag, { class: cls, ...shape, fill: 'none', stroke: '#fff',
                  'stroke-width': 5, 'stroke-opacity': 0.85 });
      make(tag, { class: cls, ...shape, fill: 'none', stroke: flagged ? '#D55E00' : '#0072B2',
                  'stroke-width': 2.5, 'stroke-dasharray': '4 3' });
    };
    const marked = (kind) => {
      const { flagged = [], tagged = [], flagged_drawn = [], tagged_drawn = [] } =
        (d.menu_marks || {})[kind] || {};
      const rows = new Map();
      for (const row of tagged) if (!tagged_drawn.includes(row)) rows.set(row, false);
      for (const row of flagged) if (!flagged_drawn.includes(row)) rows.set(row, true);
      return rows;
    };
    const markedWords = d.spatial ? marked('words') : new Map();
    for (const [row, flagged] of markedWords) {
      for (const box of rectangles((d.menu_boxes || d.boxes)[row])) {
        const [x0, y0] = toPx(gd, box[0], box[1]);
        const [x1, y1] = toPx(gd, box[2], box[3]);
        outline('rect', {
          x: Math.min(x0, x1) + 2, y: Math.min(y0, y1) + 2,
          width: Math.max(0, Math.abs(x1 - x0) - 4), height: Math.max(0, Math.abs(y1 - y0) - 4),
        }, flagged);
      }
    }
    const markedFixations = marked('fixations');
    if (markedFixations.size) {
      const markOrders = d.menu_orders || d.orders;
      const shown = markers(gd);
      for (const [row, flagged] of markedFixations) {
        const m = shown.get(markOrders[row]);
        if (!m) continue;
        const [cx, cy] = toPx(gd, m.x, m.y);
        outline('circle', { cx, cy, r: m.r + 4 }, flagged);
      }
    }
    untint();
    drawPicked(gd, d.table, d.selected || [], d.style, make);
    drawPicked(gd, d.other.table, d.other.selected, d.other.style, make);
  };

  // The picked rows of one table, marked in its style.
  const drawPicked = (gd, table, rows, style, make) => {
    if (!rows.length) return;
    const d = link.data;
    if (table === 'Fixations') {
      const orders = d.table === table ? d.orders : d.menu_orders || d.orders;
      const drawn = markers(gd);
      for (const row of rows) drawFixation(gd, style, drawn.get(orders[row]), make);
    } else if (d.spatial) {
      const boxes = d.table === table ? d.boxes : d.menu_boxes || d.boxes;
      const text = style.shape === 'Mark text' ? wordNodes(gd) : null;
      for (const row of rows) drawWord(gd, style, boxes[row], text && text.get(row), make);
    }
  };

  // Give the words drawn in the selection's color their own color back.
  const untint = () => {
    for (const [node, fill] of link.tinted || []) node.style.fill = fill;
    link.tinted = [];
  };

  // The highlight shapes but the circle, `s` px across, as the figure draws them.
  const shapePath = (shape, s) => {
    const r = s / 2;
    if (shape === 'square-open') return `M${-r},${-r}H${r}V${r}H${-r}Z`;
    if (shape === 'diamond-open') {
      const d = r * 1.3;
      return `M${d},0L0,${d}L${-d},0L0,${-d}Z`;
    }
    if (shape === 'triangle-up-open' || shape === 'triangle-down-open') {
      const w = r * 2 / Math.sqrt(3), up = shape === 'triangle-up-open' ? 1 : -1;
      return `M${-w},${up * r / 2}H${w}L0,${-up * r}Z`;
    }
    if (shape === 'x') {
      const a = r * 0.8 / Math.SQRT2;
      const ne = `l${a},${-a}`, se = `l${a},${a}`, sw = `l${-a},${a}`, nw = `l${-a},${-a}`;
      return `M0,${a}${se}${ne}${nw}${ne}${nw}${sw}${nw}${sw}${se}${sw}${se}Z`;
    }
    if (shape === 'star') {
      const points = [];
      for (let k = 0; k < 10; k += 1) {
        const at = r * 1.4 * (k % 2 ? 0.382 : 1), turn = Math.PI * k / 5;
        points.push(`${at * Math.sin(turn)},${-at * Math.cos(turn)}`);
      }
      return `M${points.join('L')}Z`;
    }
    return '';
  };

  // How wide a fixation's mark is: an open shape clears the marker it goes round.
  const markSize = (shape, m) => {
    const scale = link.data.ring_scales[shape];
    return scale ? Math.max(13, (m.r * 2 + 10) * scale) : 13;
  };

  const drawFixation = (gd, { shape, color }, m, make) => {
    if (!m) return;
    const [cx, cy] = toPx(gd, m.x, m.y);
    const size = markSize(shape, m);
    const at = { transform: `translate(${cx},${cy})`, 'stroke-linejoin': 'round' };
    if (!link.data.ring_scales[shape]) {
      make('path', { ...at, d: shapePath(shape, size), fill: color, stroke: '#111',
                     'stroke-width': 2, 'stroke-opacity': 0.55 });
      return;
    }
    const [tag, ring] = shape === 'circle-open'
      ? ['circle', { cx, cy, r: size / 2, fill: 'none' }]
      : ['path', { ...at, d: shapePath(shape, size), fill: 'none' }];
    make(tag, { ...ring, stroke: '#111', 'stroke-width': 6, 'stroke-opacity': 0.55 });
    make(tag, { ...ring, stroke: color, 'stroke-width': 3 });
  };

  // The drawn words, by their row: the text elements of the label trace.
  const wordNodes = (gd) => {
    const out = new Map();
    for (const group of gd.querySelectorAll('.scatterlayer .trace')) {
      const calc = group.__data__, trace = calc && calc[0] && calc[0].trace;
      if (!trace || !trace.meta || trace.meta.scanpath_role !== 'word') continue;
      for (const node of group.querySelectorAll('.textpoint text, text.textpoint')) {
        const at = node.__data__ || (node.parentNode && node.parentNode.__data__);
        if (at && Number.isInteger(at.i)) out.set(at.i, node);
      }
    }
    return out;
  };

  const drawWord = (gd, { shape, color }, box, node, make) => {
    if (node) {
      link.tinted.push([node, node.style.fill]);
      node.style.fill = color;
      return;
    }
    for (const b of rectangles(box)) {
      const [x0, y0] = toPx(gd, b[0], b[1]);
      const [x1, y1] = toPx(gd, b[2], b[3]);
      if (shape === 'Underline') {
        const y = Math.max(y0, y1);
        make('line', { x1: x0, x2: x1, y1: y, y2: y, stroke: color, 'stroke-width': 3 });
        continue;
      }
      const rect = {
        x: Math.min(x0, x1), y: Math.min(y0, y1),
        width: Math.abs(x1 - x0), height: Math.abs(y1 - y0),
      };
      make('rect', { ...rect, fill: color, 'fill-opacity': shape === 'Shade box' ? 0.22 : 0,
                     stroke: '#111', 'stroke-width': 5, 'stroke-opacity': 0.55 });
      make('rect', { ...rect, fill: 'none', stroke: color, 'stroke-width': 2.5 });
    }
  };

  // The figure `gd` shows, with the selection marked in it as the builder
  // marks it (`plots._add_selected_fixations`, `_selected_word_shapes`), for the
  // images the browser saves or copies: they leave the page's own marks out.
  link.marked = (gd) => {
    const d = link.data;
    if (gd !== link.gd || !d.include) return gd;
    const edge = 'rgba(17,17,17,0.55)', clear = 'rgba(0,0,0,0)';
    const data = [...gd.data], shapes = [...(gd.layout.shapes || [])];
    const fixations = (rows, orders, { shape, color }) => {
      const drawn = markers(gd);
      const marks = rows.map((row) => drawn.get(orders[row])).filter(Boolean);
      if (!marks.length) return;
      const lines = d.ring_scales[shape]
        ? [{ color: edge, line: { width: 6 } }, { color, line: { width: 3 } }]
        : [{ color, line: { color: edge, width: 2 } }];
      for (const line of lines) {
        data.push({
          type: 'scatter', mode: 'markers', name: 'Selected', showlegend: false,
          x: marks.map((m) => m.x), y: marks.map((m) => m.y),
          marker: { symbol: shape, size: marks.map((m) => markSize(shape, m)), opacity: 1, ...line },
        });
      }
    };
    const words = (rows, boxes, { shape, color }) => {
      const at = shape === 'Mark text' ? data.findIndex((trace) => trace.meta
        && trace.meta.scanpath_role === 'word' && trace.mode === 'text'
        && trace.visible !== false) : -1;  // redacted words have no text to color
      if (at >= 0) {
        const trace = data[at], own = (trace.textfont || {}).color;
        const colors = Array.from(trace.text, (_, i) =>
          (rows.includes(i) ? color : typeof own === 'string' ? own : own[i]));
        data[at] = { ...trace, textfont: { ...trace.textfont, color: colors } };
        return;
      }
      const [r, g, b] = [1, 3, 5].map((i) => parseInt(color.slice(i, i + 2), 16));
      const tint = `rgba(${r},${g},${b},${shape === 'Shade box' ? 0.22 : 0})`;
      for (const row of rows) {
        for (const [x0, y0, x1, y1] of rectangles(boxes[row])) {
          const box = { type: 'rect', layer: 'above', x0, y0, x1, y1 };
          if (shape === 'Underline') {
            shapes.push({ ...box, type: 'line', y0: y1, line: { color, width: 3 } });
            continue;
          }
          shapes.push({ ...box, fillcolor: tint, line: { color: edge, width: 5 } });
          shapes.push({ ...box, fillcolor: clear, line: { color, width: 2.5 } });
        }
      }
    };
    for (const { table, selected, style } of [d, d.other]) {
      if (!selected || !selected.length) continue;
      const own = table === d.table;
      if (table === 'Fixations') {
        fixations(selected, own ? d.orders : d.menu_orders || d.orders, style);
      } else if (d.spatial) {
        words(selected, own ? d.boxes : d.menu_boxes || d.boxes, style);
      }
    }
    return { data, layout: { ...gd.layout, shapes } };
  };

  // The rows a box or lasso selection encloses, in table order: a fixation
  // whose marker centre is inside, or a word box whose centre is. The shape
  // comes in data units (`range` for a box, `lassoPoints` for a lasso).
  const inside = (ev) => {
    if (ev.range && ev.range.x && ev.range.y) {
      const [xa, xb] = ev.range.x, [ya, yb] = ev.range.y;
      return (x, y) => x >= Math.min(xa, xb) && x <= Math.max(xa, xb)
        && y >= Math.min(ya, yb) && y <= Math.max(ya, yb);
    }
    const poly = ev.lassoPoints;
    if (!poly || !poly.x || poly.x.length < 3) return null;
    const px = poly.x.map(Number), py = poly.y.map(Number);
    return (x, y) => {  // even-odd ray casting
      let hit = false;
      for (let i = 0, j = px.length - 1; i < px.length; j = i++) {
        if ((py[i] > y) !== (py[j] > y)
            && x < (px[j] - px[i]) * (y - py[i]) / (py[j] - py[i]) + px[i]) hit = !hit;
      }
      return hit;
    };
  };

  const rowsIn = (gd, ev) => {
    const d = link.data, test = inside(ev);
    if (!test) return [];
    const rows = [];
    if (d.table === 'Fixations') {
      const drawn = markers(gd);
      d.orders.forEach((order, row) => {
        const m = drawn.get(order);
        if (m && test(m.x, m.y)) rows.push(row);
      });
      return rows;
    }
    if (!d.spatial) return rows;
    d.boxes.forEach((coords, row) => {
      for (const b of rectangles(coords)) {
        if (test((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)) {
          rows.push(row);
          break;
        }
      }
    });
    return rows;
  };

  // The figure's axes, and the range each was first drawn with.
  const axesOf = (gd) => Object.entries(gd._fullLayout || {})
    .filter(([name, ax]) => /^[xy]axis\d*$/.test(name) && ax && ax.range);
  const initialRange = (ax) => (ax._rangeInitial0 !== undefined
    ? [ax._rangeInitial0, ax._rangeInitial1] : ax._rangeInitial);
  const zoomed = (gd) => axesOf(gd).some(([, ax]) => {
    const start = initialRange(ax);
    return Boolean(start) && (ax.range[0] !== start[0] || ax.range[1] !== start[1]);
  });
  const resetZoom = (gd) => {
    const update = {};
    for (const [name, ax] of axesOf(gd)) {
      const start = initialRange(ax);
      if (!start) continue;
      update[name + '.range[0]'] = start[0];
      update[name + '.range[1]'] = start[1];
    }
    const Plotly = gd.ownerDocument.defaultView.Plotly;
    if (Plotly) Plotly.relayout(gd, update);
  };
  // The picker's ◀ or ▶ (`step`: prev, next), when it can be pressed.
  const stepButton = (step) => {
    const name = link.data.menu_steps && link.data.menu_steps[step];
    const host = name && document.querySelector('.st-key-' + name);
    const button = host && host.querySelector('[data-testid^="stBaseButton"]');
    return button && !button.disabled && button.offsetParent ? button : null;
  };
  // A number in a copied line: one decimal at most, blank when missing.
  const cell = (v) => (Number.isFinite(v) ? String(Math.round(v * 10) / 10) : '');
  // Pixel distance from (px, py) to the segment a–b.
  const toSegment = (px, py, a, b) => {
    const dx = b[0] - a[0], dy = b[1] - a[1];
    const len = dx * dx + dy * dy;
    const t = len ? Math.max(0, Math.min(1, ((px - a[0]) * dx + (py - a[1]) * dy) / len)) : 0;
    return Math.hypot(px - (a[0] + t * dx), py - (a[1] + t * dy));
  };

  // The drawn fixation (its event key) at figure data point `xy`, if any.
  const markerAt = (gd, xy) => {
    const [px, py] = toPx(gd, xy[0], xy[1]);
    for (const [key, m] of markers(gd)) {
      const [mx, my] = toPx(gd, m.x, m.y);
      if (Math.hypot(px - mx, py - my) <= 2) return key;
    }
    return null;
  };

  // The saccade line nearest (px, py), within 5 px: its two ends, in data
  // units. A trace's lines are runs of points split by gaps; a run that only
  // joins fixations is cut at the segment hit, an arc's run is kept whole.
  const saccadeAt = (gd, px, py) => {
    let best = 5, found = null;
    for (const t of gd._fullData || []) {
      if (!t.meta || t.meta.scanpath_layer !== 'saccades' || t.visible !== true) continue;
      if (!String(t.mode || '').includes('lines') || t.xaxis !== 'x' || t.yaxis !== 'y') continue;
      const xs = t.x, ys = t.y;
      for (let k = 0; k + 1 < xs.length; k += 1) {
        if (xs[k] == null || xs[k + 1] == null) continue;
        const dist = toSegment(px, py, toPx(gd, xs[k], ys[k]), toPx(gd, xs[k + 1], ys[k + 1]));
        if (dist < best) { best = dist; found = [t, k]; }
      }
    }
    if (!found) return null;
    const [t, k] = found;
    const at = (i) => [Number(t.x[i]), Number(t.y[i])];
    if (markerAt(gd, at(k)) !== null && markerAt(gd, at(k + 1)) !== null) return [at(k), at(k + 1)];
    let a = k, b = k + 1;
    while (a > 0 && t.x[a - 1] != null) a -= 1;
    while (b + 1 < t.x.length && t.x[b + 1] != null) b += 1;
    return [at(a), at(b)];
  };

  // Report `rows` of `table` as the new selection. `at` is the row to scroll
  // to, the first one when not given.
  const pickRows = (table, rows, at = null) => {
    link.nonce += 1;
    link.pick = { table, rows, nonce: link.nonce };
    link.scrollTo = at;
    setTriggerValue('pick', { table, rows, nonce: link.nonce });
  };

  // Cmd+click on a Mac, where Ctrl+click is a right click; Ctrl+click elsewhere.
  const isMac = /Mac|iPhone|iPad|iPod/.test(navigator.platform);
  const additive = (e) => e.metaKey || (e.ctrlKey && !isMac);

  // Each legend of a figure is a group classed by its id.
  const LEGENDS = '.legend, .legend2, .legend3, .legend4';

  const attach = (gd) => {
    let down = null, adding = false;
    const onControls = (e) => Boolean(e.target.closest
      && e.target.closest('.modebar, .updatemenu-container, ' + LEGENDS));
    const still = (e) => Boolean(down)
      && Math.abs(e.clientX - down[0]) + Math.abs(e.clientY - down[1]) <= 4;
    const onDown = (e) => {
      down = e.button === 0 ? [e.clientX, e.clientY] : null;
      adding = Boolean(down) && additive(e) && !onControls(e);
    };
    const onClick = (e) => {
      if (!link.data.open || e.ctrlKey || e.metaKey) return;
      if (!still(e) || onControls(e)) return;
      const row = hit(gd, e);
      if (row === null) return;
      link.data = { ...link.data, selected: [row] };
      pickRows(link.data.table, [row]);
      draw();
    };
    // Cmd/Ctrl+click adds a row to the selection, or takes it out. It acts as
    // the button is released: Plotly swallows a Ctrl+click's click event. With
    // the panel closed it opens it, as a box or lasso selection does.
    const onUp = (e) => {
      if (!adding || e.button !== 0) return;
      adding = false;
      if (!still(e)) return;
      // A menu pick is about to switch tables: its rows are not this one's.
      if (link.pick && link.pick.table !== link.data.table) return;
      const row = hit(gd, e);
      if (row === null) return;
      const before = link.data.selected || [];
      const rows = before.includes(row)
        ? before.filter((r) => r !== row) : [...before, row].sort((a, b) => a - b);
      link.data = { ...link.data, open: link.data.open || rows.length > 0, selected: rows };
      pickRows(link.data.table, rows, row);
      draw();
    };
    // Box and lasso are one-shot: once a shape is drawn, its rows are picked,
    // Plotly's own selection (the dimmed points, the outline) is cleared, and
    // dragging goes back to panning the zoomed view.
    // Clearing the selection makes Plotly report an empty one, with no shape:
    // that report (and a double-click's) carries no range or lasso and is
    // ignored, so only a drawn shape picks rows.
    const onSelected = (ev) => {
      if (!ev || (!ev.range && !ev.lassoPoints)) return;
      const rows = rowsIn(gd, ev);
      link.data = { ...link.data, open: link.data.open || rows.length > 0, selected: rows };
      pickRows(link.data.table, rows);
      const Plotly = gd.ownerDocument.defaultView.Plotly;
      if (Plotly) {
        Plotly.restyle(gd, { selectedpoints: [null] });
        Plotly.relayout(gd, { dragmode: false, selections: [] });
      }
      draw();
    };
    // Right click (or a long press): a menu for the fixation or word box
    // under the pointer, or for the figure as a whole.
    const openMenu = (clientX, clientY, target) => {
      const d = link.data;
      if (target.closest && target.closest('.modebar, .updatemenu-container')) return false;
      const on = (selector) => Boolean(target.closest && target.closest(selector));
      const frame = gd.ownerDocument.defaultView.frameElement;
      const off = frame ? frame.getBoundingClientRect() : { left: 0, top: 0 };
      const scale = frame && frame.offsetWidth ? off.width / frame.offsetWidth : 1;
      const e = { clientX, clientY };
      const [px, py] = eventPx(gd, e);
      let order = null, bestDist = Infinity;
      for (const [key, m] of markers(gd)) {
        const [mx, my] = toPx(gd, m.x, m.y);
        const dist = Math.hypot(px - mx, py - my);
        if (dist <= Math.max(m.r + 3, 7) && dist < bestDist) { order = key; bestDist = dist; }
      }
      const orders = d.menu_orders || d.orders;
      const fixRow = order === null ? -1 : orders.indexOf(order);
      // A saccade: a line the figure drew (its saccade traces, so the
      // filter, arcs and recorded saccades are as drawn), and the fixations
      // at its two ends when they are drawn too.
      const sac = d.menu_saccades || {};
      const line = fixRow < 0 && sac.live ? saccadeAt(gd, px, py) : null;
      const ends = line ? line.map((xy) => markerAt(gd, xy)) : null;
      const sacRows = ends && ends.every((o) => o !== null)
        ? ends.map((o) => orders.indexOf(o)) : null;
      let wordRow = null;
      if (fixRow < 0 && !line && d.spatial) {
        const fl = gd._fullLayout;
        const x = fl.xaxis.p2d(px - fl.xaxis._offset), y = fl.yaxis.p2d(py - fl.yaxis._offset);
        let bestArea = Infinity;
        (d.menu_boxes || d.boxes).forEach((coords, row) => {
          for (const b of rectangles(coords)) {
            if (x >= b[0] && x < b[2] && y >= b[1] && y < b[3]) {
              const area = (b[2] - b[0]) * (b[3] - b[1]);
              if (area < bestArea) { wordRow = row; bestArea = area; }
            }
          }
        });
      }
      const items = [], picks = {};
      let title = 'Figure';
      // Flag and tags of the item in `row`, and of the whole selection when
      // the item is part of one.
      const annotating = (kind, row, table) => {
        const marks = (d.menu_marks || {})[kind];
        if (!marks) return;
        items.push({
          action: 'flag', label: 'Flagged for review', checked: marks.flagged.includes(row),
        });
        items.push({
          action: 'annotate', label: marks.tagged.includes(row) ? 'Edit tags…' : 'Add tags…',
        });
        picks.annotate = { kind, rows: [row] };
        const selected = d.table === table ? d.selected : d.other.selected;
        if (selected.length > 1 && selected.includes(row)) {
          items.push({
            action: 'annotate_selected', label: `Annotate the ${selected.length} selected ${kind}…`,
          });
          picks.annotateSelected = { kind, rows: selected };
        }
      };
      const settings = (slug, label) => items.push({ action: 'settings:' + slug, label });
      // The figure's layers as switches; `keys` picks the ones this menu shows.
      const layers = (keys) => {
        const shown = d.menu_layers.filter((layer) => !keys || keys.includes(layer.key));
        if (!shown.length) return;
        items.push('-', { header: 'Show' });
        for (const layer of shown) {
          items.push({ action: 'layer:' + layer.key, label: layer.label, checked: layer.on });
        }
      };
      if (on(LEGENDS)) {
        title = 'Legend';
        settings('legends', 'Legends…');
        layers(null);
      } else if (on('.xaxislayer-above, .yaxislayer-above, .g-xtitle, .g-ytitle')) {
        title = 'Axis';
        if (zoomed(gd)) items.push({ action: 'reset_zoom', label: 'Reset zoom' }, '-');
        settings('axis_text', 'Titles and ticks…');
        settings('grid', 'Coordinate grid…');
      } else if (fixRow >= 0) {
        const number = String(order).split(':')[0] || String(fixRow + 1);
        const ms = (d.menu_durations || [])[fixRow];
        title = Number.isFinite(ms) ? `Fixation ${number} · ${Math.round(ms)} ms` : `Fixation ${number}`;
        items.push({ action: 'row', label: 'Show in the data panel' });
        picks.row = { table: 'Fixations', rows: [fixRow] };
        const values = [(d.menu_x || [])[fixRow], (d.menu_y || [])[fixRow], ms];
        if (values.some(Number.isFinite)) {
          items.push({ action: 'copy', label: 'Copy fixation values' });
          picks.copy = `${d.menu_copy_header}\n${[number, ...values.map(cell)].join('\t')}\n`;
        }
        annotating('fixations', fixRow, 'Fixations');
        if (d.menu_replay) items.push({ action: 'replay', label: 'Replay from this fixation' });
        picks.fixRow = fixRow;
        picks.number = number;
        items.push('-');
        settings('fix', 'Fixation style…');
        settings('filter', 'Filters & highlights…');
        settings('sac', 'Saccade style…');
        layers(['global_show_fixations', 'global_show_saccades']);
      } else if (line) {
        title = 'Saccade';
        if (sacRows && sacRows.every((row) => row >= 0)) {
          const name = (o) => String(o).split(':')[0];
          title = `Saccade ${name(ends[0])} → ${name(ends[1])}`;
          items.push({ action: 'row', label: 'Show its two fixations in the data panel' });
          picks.row = { table: 'Fixations', rows: sacRows };
          items.push('-');
        }
        settings('sac', 'Saccade style…');
        if (sac.only_regressions) {
          items.push({ action: 'saccades:all', label: 'Show every saccade' });
        } else if (sac.regressions) {
          items.push({ action: 'saccades:hide_regressions', label: 'Hide regressions' });
          items.push({ action: 'saccades:only_regressions', label: 'Show only regressions' });
          if (sac.filtered) items.push({ action: 'saccades:all', label: 'Show every saccade' });
        } else {
          items.push({ action: 'saccades:show_regressions', label: 'Show regressions' });
          items.push({ action: 'saccades:all', label: 'Show every saccade' });
        }
        layers(['global_show_fixations', 'global_show_saccades']);
      } else if (wordRow !== null) {
        title = d.menu_words[wordRow] ? `Word “${d.menu_words[wordRow]}”` : 'Word box';
        items.push({ action: 'row', label: 'Show in the AOIs table' });
        picks.row = { table: 'AOIs', rows: [wordRow] };
        const onWord = [];
        (d.menu_word_fix || []).forEach((word, row) => { if (word === wordRow) onWord.push(row); });
        if (onWord.length) {
          items.push({
            action: 'word_fixations',
            label: onWord.length === 1 ? 'Select its fixation' : `Select its ${onWord.length} fixations`,
          });
          picks.wordFixations = { table: 'Fixations', rows: onWord };
        }
        annotating('words', wordRow, 'AOIs');
        items.push({ action: 'word_copy', label: 'Copy this word’s measures' });
        picks.wordRow = wordRow;
        if (d.menu_corpus) items.push({ action: 'word_corpus', label: 'Open this text in Corpus Analysis' });
        items.push('-');
        settings('boxes', 'Word box style…');
        settings('stim', 'Text style…');
        layers(['global_show_word_boxes', 'global_show_stimulus', 'global_show_heatmap']);
      } else {
        title = '';  // the section headers name what each part is about
        if (d.menu_trial) {
          items.push({ header: 'This trial' });
          items.push({
            action: 'trial:star', checked: d.menu_trial.starred,
            label: d.menu_trial.screen ? 'Starred (this screen)' : 'Starred',
          });
          items.push({ action: 'trial:annotations', label: 'Add a tag or note…' });
        }
        if (stepButton('prev')) items.push({ action: 'step:prev', label: 'Previous trial' });
        if (stepButton('next')) items.push({ action: 'step:next', label: 'Next trial' });
        if (d.menu_compare) items.push({ action: 'trial:compare', label: 'Compare with another trial…' });
        items.push('-', { header: 'Figure' });
        if (zoomed(gd)) items.push({ action: 'reset_zoom', label: 'Reset zoom' });
        items.push({ action: 'copy_image', label: 'Copy figure as image' });
        if (d.menu_export) {
          items.push({ action: 'copy_export', label: 'Copy at export size (' + d.menu_export.label + ')' });
        }
        if (d.menu_trial) {
          items.push({ action: 'trial:export', label: 'Export figure…' });
          items.push({ action: 'trial:share', label: 'Share this view…' });
        }
        items.push('-', { header: 'Figure settings' });
        const layerOn = (key) => (d.menu_layers || []).some((l) => l.key === key && l.on);
        if (layerOn('global_show_heatmap')) settings('heatmap', 'Heatmap style…');
        if (layerOn('global_show_raw_gaze')) settings('rawgaze', 'Raw gaze style…');
        settings('screen', 'Screen & framing…');
        settings('axis_text', 'Titles and ticks…');
        settings('labels', 'Title & labels…');
        settings('legends', 'Legends…');
        settings('hover', 'Hover fields…');
        layers(null);
      }
      const menu = sharedMenu();
      if (!menu) return false;
      const Plotly = gd.ownerDocument.defaultView.Plotly;
      if (Plotly && Plotly.Fx) Plotly.Fx.unhover(gd);
      menu.show({
        x: off.left + clientX * scale, y: off.top + clientY * scale, title, items,
        themeFrom: parentElement, returnFocus: null, docs: [gd.ownerDocument],
        onPick: (action) => {
          if (action === 'row' || action === 'word_fixations') {
            const pick = action === 'row' ? picks.row : picks.wordFixations;
            link.data = { ...link.data, open: true, selected: pick.rows };
            pickRows(pick.table, pick.rows);
            return;
          }
          link.nonce += 1;
          const at = [off.left + clientX * scale, off.top + clientY * scale];
          if (action === 'copy') {
            menu.copy(picks.copy, ...at);
            return;
          }
          if (action === 'copy_image') {
            const Plotly = gd.ownerDocument.defaultView.Plotly;
            const png = Plotly
              ? Plotly.toImage(link.marked(gd), { format: 'png', scale: 2 }).then((url) => fetch(url)).then((r) => r.blob())
              : Promise.reject(new Error('no figure'));
            menu.copy(png, ...at);
            return;
          }
          if (action === 'copy_export') {
            // The PNG Export → Current figure writes: its print width at its
            // dpi, else the figure's own size at the export scale.
            const Plotly = gd.ownerDocument.defaultView.Plotly;
            const size = d.menu_export;
            const width = gd.layout.width || gd._fullLayout.width;
            const height = gd.layout.height || gd._fullLayout.height;
            // The canvas drops any fraction of a pixel, so aim just past the width.
            const scale = size.px ? (size.px + 0.01) / width : size.scale;
            const png = Plotly
              ? Plotly.toImage(link.marked(gd), { format: 'png', width, height, scale })
                .then((url) => fetch(url)).then((r) => r.blob())
              : Promise.reject(new Error('no figure'));
            menu.copy(png, ...at);
            return;
          }
          if (action === 'reset_zoom') {
            resetZoom(gd);
            return;
          }
          if (action === 'flag') {
            // Outline it (or not) now; the rerun keeps the store's answer.
            const { kind, rows } = picks.annotate;
            const marks = link.data.menu_marks;
            const flagged = new Set(marks[kind].flagged);
            if (flagged.has(rows[0])) flagged.delete(rows[0]);
            else flagged.add(rows[0]);
            link.data = {
              ...link.data,
              menu_marks: { ...marks, [kind]: { ...marks[kind], flagged: [...flagged] } },
            };
            draw();
            setTriggerValue('menu', { action: 'flag', kind, rows, nonce: link.nonce });
            return;
          }
          if (action === 'annotate' || action === 'annotate_selected') {
            const pick = action === 'annotate' ? picks.annotate : picks.annotateSelected;
            setTriggerValue('menu', { action: 'annotate', ...pick, nonce: link.nonce });
            return;
          }
          if (action === 'word_copy') {
            const nonce = link.nonce;
            const text = new Promise((resolve, reject) => {
              link.wordCopy = { nonce, resolve };
              setTimeout(() => reject(new Error('no answer')), 20000);
            });
            const blob = text.then((t) => new Blob([t], { type: 'text/plain' }));
            menu.copy(blob, ...at, 'text/plain');
            setTriggerValue('menu', { action: 'word_measures', row: picks.wordRow, nonce });
            return;
          }
          if (action === 'word_corpus') {
            setTriggerValue('menu', { action: 'word_corpus', nonce: link.nonce });
            return;
          }
          if (action === 'replay') {
            // The replay's player reads this when it starts (`player.js`).
            window.__spsReplayFrom = { order: picks.number, at: Date.now() };
            setTriggerValue('menu', { action: 'replay', nonce: link.nonce });
            return;
          }
          if (action.startsWith('step:')) {
            const button = stepButton(action.slice('step:'.length));
            if (button) button.click();
            return;
          }
          if (action.startsWith('saccades:')) {
            setTriggerValue('menu', {
              action: 'saccades', which: action.slice('saccades:'.length), nonce: link.nonce,
            });
            return;
          }
          if (action.startsWith('trial:')) {
            setTriggerValue('menu', {
              action: 'trial', what: action.slice('trial:'.length), nonce: link.nonce,
            });
            return;
          }
          if (action.startsWith('layer:')) {
            setTriggerValue('menu', {
              action: 'layer', key: action.slice('layer:'.length), nonce: link.nonce,
            });
            return;
          }
          const slug = action.slice('settings:'.length);
          if (!menu.openSettings(slug)) {
            setTriggerValue('menu', { action: 'settings', slug, nonce: link.nonce });
          }
        },
      });
      return true;
    };
    const onContext = (e) => {
      const menu = sharedMenu();
      if (menu && menu.justLongPressed()) { e.preventDefault(); return; }
      if (openMenu(e.clientX, e.clientY, e.target)) e.preventDefault();
    };
    // Bound once the shared menu is on the page.
    let stopLongPress = () => {};
    let pressWait = null;
    const bindLongPress = () => {
      const menu = sharedMenu();
      if (menu) stopLongPress = menu.longPress(gd, (x, y, target) => openMenu(x, y, target));
      else pressWait = setTimeout(bindLongPress, 250);
    };
    bindLongPress();
    // A pointer over something clickable says so.
    const onMove = (e) => {
      const drag = gd.querySelector('.nsewdrag');
      if (!drag) return;
      const clickable = link.data.open || additive(e);
      drag.style.cursor = clickable && hit(gd, e) !== null ? 'pointer' : '';
    };
    // The toolbar's camera saves the figure without what the page draws over
    // it: with a selection to include, save the marked one in its place.
    const onCamera = (e) => {
      const button = e.target.closest && e.target.closest('.modebar-btn');
      if (!button || !/^Download plot/.test(button.dataset.title || '')) return;
      const figure = link.marked(gd);
      if (figure === gd) return;
      e.stopPropagation();
      gd.ownerDocument.defaultView.Plotly.downloadImage(
        figure, { ...gd._context.toImageButtonOptions });
    };
    gd.addEventListener('click', onCamera, true);
    gd.addEventListener('mousedown', onDown, true);
    gd.addEventListener('click', onClick, true);
    const page = gd.ownerDocument;
    page.addEventListener('mouseup', onUp, true);
    gd.addEventListener('mousemove', onMove);
    gd.addEventListener('contextmenu', onContext);
    if (gd.on) {
      gd.on('plotly_afterplot', draw);
      gd.on('plotly_selected', onSelected);
    }
    return () => {
      gd.removeEventListener('mousedown', onDown, true);
      gd.removeEventListener('click', onClick, true);
      gd.removeEventListener('click', onCamera, true);
      page.removeEventListener('mouseup', onUp, true);
      gd.removeEventListener('mousemove', onMove);
      gd.removeEventListener('contextmenu', onContext);
      clearTimeout(pressWait);
      stopLongPress();
      if (gd.removeListener) {
        gd.removeListener('plotly_afterplot', draw);
        gd.removeListener('plotly_selected', onSelected);
      }
      const drag = gd.querySelector('.nsewdrag');
      if (drag) drag.style.cursor = '';
      const g = gd.querySelector('g.sps-data-link');
      if (g) g.remove();
      untint();
    };
  };

  // The figure redraws in a new iframe for each new reading or setting, and
  // may still be loading on this run (a first load can take longer than any
  // fixed wait), or be swapped for a new frame later: look for it quickly at
  // first, then keep checking once a second while this link is mounted.
  const connect = (tries) => {
    clearTimeout(link.retry);
    const gd = findPlot();
    if (gd && gd !== link.gd) {
      if (link.detach) link.detach();
      link.gd = gd;
      link.detach = attach(gd);
      draw();
    }
    const found = gd && gd.isConnected;
    link.retry = setTimeout(() => connect(tries - 1), !found && tries > 0 ? 250 : 1000);
  };
  connect(80);
  if (link.gd && link.gd.isConnected) draw();

  // A row a click in the figure picked is scrolled into view in the table.
  const chosen = link.data.selected || [];
  if (data.scroll && chosen.length) {
    const row = Number.isInteger(link.scrollTo) ? link.scrollTo : chosen[0];
    setTimeout(() => {
      const scroller = document.querySelector(
        `.st-key-${data.grid_key} .dvn-scroller`);
      if (!scroller) return;
      const top = row * data.row_px;
      const room = scroller.clientHeight - data.row_px;  // under the header
      if (top < scroller.scrollTop || top + data.row_px > scroller.scrollTop + room) {
        scroller.scrollTop = Math.max(0, top - room / 2);
      }
    }, 60);
  }

  if (!waiting) link.scrollTo = null;

  return () => { if (link.run === run) release(); };
}
"""


def _link_component() -> ComponentRenderer:
    """Register once per script run (the v2 registry is run-scoped in AppTest)."""
    return st.components.v2.component(
        "scanpath_data_link", html="", css=_LINK_CSS, js=_LINK_JS
    )


class SelectionStyle(NamedTuple):
    """How a table's selected rows are marked: a fixation's ``shape`` or a
    word's style, and the color."""

    shape: str
    color: str


def selection_styles(settings: FigureSettings) -> dict[str, SelectionStyle]:
    """Each table's marks, as the figure of ``settings`` draws them."""
    return {
        PANEL_FIXATIONS: SelectionStyle(
            settings.selected_fixation_symbol, settings.selected_fixation_color
        ),
        PANEL_AOIS: SelectionStyle(
            settings.selected_word_style, settings.selected_word_color
        ),
    }


_DEFAULT_STYLES: Mapping[str, SelectionStyle] = MappingProxyType(
    {
        PANEL_FIXATIONS: SelectionStyle(
            DEFAULT_SELECTION_SYMBOL, DEFAULT_SELECTION_COLOR
        ),
        PANEL_AOIS: SelectionStyle(
            DEFAULT_SELECTED_WORD_STYLE, DEFAULT_SELECTION_COLOR
        ),
    }
)


class FigureLink(NamedTuple):
    """The figure the table links to.

    ``plot_id`` is its graph div, ``None`` when the figure shown cannot be
    linked (``note`` says why). ``spatial`` says it draws the screen, so word
    boxes are where the data puts them."""

    plot_id: str | None
    spatial: bool
    note: str | None = None
    marks: list[list[float] | None] | None = None
    #: How the figure marks a table's selected rows, by table.
    styles: Mapping[str, SelectionStyle] = _DEFAULT_STYLES


def _open_style(table: str) -> None:
    """Open the menu that styles ``table``'s selected rows, at their row."""
    from .controls import show_plot_settings
    from .plot_navigation import open_destination

    show_plot_settings()
    if table == PANEL_FIXATIONS:
        open_destination("Layers", "plot_menu_filter", "plot_detail_highlight_markers")
    else:
        open_destination("Layers", "plot_menu_stim", "plot_detail_stim_highlight")


def _link_single_plot() -> None:
    from .controls import leave_animation

    leave_animation()
    st.session_state[SINGLE_COMPARE_TOGGLE] = False


def render_panel(
    host: DeltaGenerator,
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    figure: FigureLink,
    scope: tuple[object, ...],
    *,
    head: DeltaGenerator | None = None,
) -> None:
    """Draw the open panel into ``host``, its table switch into ``head``
    (the row with the panel's button) when given. ``scope`` names the
    reading; a new one clears the selection."""
    plot_id, spatial, unlinked_note = figure.plot_id, figure.spatial, figure.note
    table = panel_table()
    if table is None:
        return
    _bind_once(scope, words, fixations)
    reading = _shown_reading(scope, words, fixations)
    edit_model(
        (head or host).segmented_control,
        "Table",
        key=SINGLE_DATA_PANEL,
        options=list(PANEL_TABLES),
        required=True,
        label_visibility="collapsed",
        width="stretch",
    )
    with host:
        table = panel_table() or PANEL_FIXATIONS
        frame = (
            fixation_table(fixations, words, marks=_reading_marks(FIXATIONS, reading))
            if table == PANEL_FIXATIONS
            else aoi_table(words, marks=_reading_marks(WORDS, reading))
        )
        rows = _selected_rows(table, len(frame))
        linked = plot_id is not None and (spatial or table == PANEL_FIXATIONS)
        if rows or (linked and not frame.empty):
            st.markdown(_detail(table, frame, rows))
        if not frame.empty and not linked:
            if table == PANEL_AOIS and not spatial:
                st.caption("Select rows here. Word boxes are linked on screen axes.")
            elif unlinked_note:
                st.caption(unlinked_note)
                st.button(
                    "Switch to a single static plot",
                    key="data_panel_link_plot",
                    on_click=_link_single_plot,
                    help="Stop playback and close Compare. Keep the selected rows.",
                )
        with st.container(key="data_panel_actions", horizontal=True):
            _render_annotate_button(table, reading, words, fixations, rows)
            if linked:
                st.button(
                    spoken("Style the selection"),
                    icon=ICONS["selection_style"],
                    key="data_panel_style",
                    on_click=_open_style,
                    args=(table,),
                )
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
                selection_mode="multi-row",
                hide_index=True,
                width="stretch",
                height=min(_ROW_PX * (len(frame) + 1) + 3, _MAX_TABLE_PX),
                row_height=_ROW_PX,
                column_config=_COLUMN_WIDTHS,
            )
        selected = _valid_rows(
            getattr(getattr(event, "selection", None), "rows", None), len(frame)
        )
        if table == PANEL_AOIS and not frame.empty:
            with ui_mode.advanced_only(host, "aoi_phrase"):
                render_aoi_phrase(words, selected)
        if plot_id is None:
            st.session_state.pop(_SCROLL_KEY, None)
            return
        fixations_shown = table == PANEL_FIXATIONS
        orders = _fixation_orders(frame) if fixations_shown else []
        boxes = [] if fixations_shown else aoi_boxes(words)
        _render_link(
            table,
            orders,
            boxes,
            figure,
            selected,
            menu=_menu_targets(words, fixations, orders, boxes, spatial=figure.spatial),
            menu_trial=_menu_trial(scope),
            reading=reading,
        )


def _shown_reading(
    scope: tuple[object, ...], words: pd.DataFrame, fixations: pd.DataFrame
) -> Key | None:
    """The annotation store's key of the reading ``scope`` names: with its
    screen when the data records one, ``None`` when no trial is shown."""
    if len(scope) < 3 or not scope[1] or not scope[2]:
        return None
    screen = scope[3] if len(scope) > 3 else None
    if screen is None:
        screens = {
            name
            for frame in (fixations, words)
            for name in dict.fromkeys(row_screens(frame))
            if name is not None
        }
        screen = screens.pop() if len(screens) == 1 else None
    return reading_key(scope[1], scope[2], screen)


def _reading_marks(kind: str, reading: Key | None) -> list[Mark]:
    return [] if reading is None else item_marks(kind, *reading)


def _table_items(
    table: str, words: pd.DataFrame, fixations: pd.DataFrame
) -> list[Item]:
    """The fixations or words of ``table``, in its row order."""
    if table == PANEL_AOIS:
        return row_items(WORDS, words)
    if fixations.empty or "order_in_trial" not in fixations.columns:
        return []
    return row_items(FIXATIONS, in_fixation_order(fixations))


def _render_annotate_button(
    table: str,
    reading: Key | None,
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    rows: list[int],
) -> None:
    """*Annotate*, for the rows selected in the table. Drawn while none is, so
    the table keeps its place."""
    kind = FIXATIONS if table == PANEL_FIXATIONS else WORDS
    items = _table_items(table, words, fixations) if reading and rows else []
    rows = [row for row in rows if row < len(items) and items[row].id]
    picked = [items[row] for row in rows]
    noun = "fixation" if kind == FIXATIONS else "word"
    st.button(
        f"Annotate {len(picked)} {kind}" if len(picked) > 1 else f"Annotate {noun}",
        key="data_panel_annotate",
        icon=ICONS["annotations"],
        disabled=not picked,
        help=f"Flag or tag the selected {kind}. To export them, open "
        "**Data Management → Annotations**."
        if picked
        else f"Select {kind} to flag or tag them.",
        on_click=_ask_annotate,
        args=(kind, reading, picked, _item_names(kind, words, fixations, rows)),
    )


def _item_names(
    kind: str, words: pd.DataFrame, fixations: pd.DataFrame, rows: Sequence[int]
) -> str:
    """The rows as the annotation dialog's title names them."""
    if len(rows) != 1:
        return f"{len(rows)} {kind}"
    if kind == FIXATIONS:
        orders = _reading_orders(fixations)
        return f"Fixation {orders[rows[0]].split(':')[0]}" if orders else "Fixation"
    text = words["text"].iloc[rows[0]] if "text" in words.columns else None
    return "Word" if text is None or pd.isna(text) else f"Word “{text}”"


def _ask_annotate(
    kind: str, reading: Key | None, items: Sequence[Item], title: str
) -> None:
    from .item_annotations_ui import ask

    if reading is not None and items:
        ask(kind, reading, items, title)


def _fixation_orders(frame: pd.DataFrame) -> list[str]:
    """Event keys in the underlying order Streamlit uses for row selection."""
    return chart_axes.event_keys(frame["#"])


def _reading_orders(fixations: pd.DataFrame) -> list[str]:
    """The same event keys without building a table when the panel is shut."""
    if fixations.empty or "order_in_trial" not in fixations.columns:
        return []
    return chart_axes.event_keys(in_fixation_order(fixations)["order_in_trial"])


class _MenuTargets(NamedTuple):
    """What the figure's right-click menu can name: every fixation's event key
    in Fixations-table order, and every word's box and text in AOIs order."""

    orders: list[str]
    boxes: list[list[float] | None]
    words: list[str]
    #: Each fixation's recorded duration (ms) and position, ``None`` where the
    #: app estimated or nobody recorded it, in ``orders``' order.
    durations: list[float | None]
    x: list[float | None]
    y: list[float | None]
    #: The figure's saccades, for the menu of a line between two fixations.
    saccades: dict[str, object]
    #: Each fixation, in ``orders``' order, and each word of the AOIs table,
    #: as annotations name it.
    fixation_items: list[Item]
    word_items: list[Item]
    #: Each fixation's word, as its row in the AOIs table (``-1`` for none),
    #: in ``orders``' order.
    word_fix: list[int]
    #: The answer to *Copy this word's measures*: ``{"nonce", "text"}``.
    word_copy: dict[str, object] | None


def _recorded(frame: pd.DataFrame, column: str) -> list[float | None]:
    """``column`` as numbers to one decimal, ``None`` where missing."""
    if column not in frame.columns:
        return [None] * len(frame)
    values = pd.to_numeric(frame[column], errors="coerce").round(1)
    return cast(
        "list[float | None]", values.astype(object).where(values.notna(), None).tolist()
    )


def _fixation_facts(
    fixations: pd.DataFrame,
) -> tuple[list[float | None], list[float | None], list[float | None]]:
    """Recorded durations, x and y for the figure's fixation menu, in reading
    order. Values the app placed or filled in are left out, as in the
    Fixations table."""
    if fixations.empty or "order_in_trial" not in fixations.columns:
        return [], [], []
    ordered = recorded_fixations(in_fixation_order(fixations))
    return (
        _recorded(ordered, "duration_ms"),
        _recorded(ordered, "x"),
        _recorded(ordered, "y"),
    )


#: The figure layers its right-click menu can show or hide, by their
#: ``global_show_*`` key, in the rail's order.
MENU_LAYERS = {
    "global_show_fixations": "Fixations",
    "global_show_saccades": "Saccades",
    "global_show_stimulus": "Text",
    "global_show_word_boxes": "Word boxes",
    "global_show_heatmap": "Heatmap",
    "global_show_raw_gaze": "Raw gaze",
}


def _menu_layers() -> list[dict[str, object]]:
    """Each layer the rail lets be switched now, and whether it is on."""
    from .controls import layer_live

    state = st.session_state
    return [
        {"key": key, "label": label, "on": bool(state[key])}
        for key, label in MENU_LAYERS.items()
        if key in state and layer_live(key)
    ]


#: The saccade classes the figure's saccade menu hides or keeps alone.
_REGRESSION = "regression"
#: Whether the figure on screen offers its saccade menu: its pick is only
#: acted on then.
_SACCADE_MENU_LIVE_KEY = "_data_panel_saccade_menu_live"


def _menu_saccades(*, spatial: bool) -> dict[str, object]:
    """Whether the figure's saccade lines get a menu, and which reading
    classes its saccade filter keeps. A figure on chart axes draws its
    fixation sequence, which the filter doesn't apply to, so it gets none."""
    from ..figures.figure_style import SACCADE_CLASS_ORDER

    state = st.session_state
    shown = list(state.get("global_saccade_types") or SACCADE_CLASS_ORDER)
    return {
        "live": bool(spatial and state.get("global_show_saccades", True)),
        "filtered": set(shown) != set(SACCADE_CLASS_ORDER),
        "regressions": _REGRESSION in shown,
        "only_regressions": shown == [_REGRESSION],
    }


def _menu_targets(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    orders: list[str],
    boxes: list[list[float] | None],
    *,
    spatial: bool,
) -> _MenuTargets:
    """The right-click menu's targets, reusing what the link already built."""
    if not orders:
        orders = _reading_orders(fixations)
    if spatial and not boxes:
        boxes = aoi_boxes(words)
    texts = (
        words.reset_index(drop=True)["text"].fillna("").astype(str).tolist()
        if spatial and "text" in words.columns
        else []
    )
    durations, x, y = _fixation_facts(fixations)
    if len(durations) != len(orders):
        durations, x, y = [], [], []
    items = _table_items(PANEL_FIXATIONS, words, fixations)
    word_fix = _fixation_words(words, fixations) if spatial else []
    return _MenuTargets(
        orders,
        boxes if spatial else [],
        texts,
        durations,
        x,
        y,
        _menu_saccades(spatial=spatial),
        items if len(items) == len(orders) else [],
        row_items(WORDS, words) if spatial else [],
        word_fix if len(word_fix) == len(orders) else [],
        _word_copy(words, fixations) if spatial else None,
    )


def _fixation_words(words: pd.DataFrame, fixations: pd.DataFrame) -> list[int]:
    """Each fixation's word as its AOIs-table row, in reading order: the word
    the data gives it, or the box it falls in. Keyed on the frames as given
    (stamped by the view, so cheap to key), not on a sorted copy, since the
    figure's menu asks for it on every run."""
    if fixations.empty or "order_in_trial" not in fixations.columns:
        return []
    if words.empty or "word_id" not in words.columns:
        return []
    key = (frame_fingerprint(fixations), frame_fingerprint(words))
    return _c_fixation_words(words, fixations, key)


@st.cache_data(show_spinner=False, max_entries=PER_TRIAL_CACHE_ENTRIES)
def _c_fixation_words(
    _words: pd.DataFrame,
    _fixations: pd.DataFrame,
    cache_key: tuple[FrameKey, FrameKey],  # noqa: ARG001 — the cache key
) -> list[int]:
    """`_fixation_words` for one trial; ``cache_key`` is both frames'
    `data.frame_fingerprint`."""
    words, fixations = _words, _fixations
    placed = _placed_on_words(in_fixation_order(fixations), words)
    if "word_id" not in placed.columns:
        return []
    rows = (
        pd.Series(range(len(words)), index=words["word_id"].to_numpy())
        .groupby(level=0)
        .first()
    )
    found = pd.to_numeric(placed["word_id"], errors="coerce").map(rows)
    return found.fillna(-1).astype(int).tolist()


#: The measures *Copy this word's measures* writes, tab-separated, in order.
WORD_COPY_MEASURES = (
    "first_fixation_duration_ms",
    "first_pass_gaze_duration_ms",
    "regression_path_duration_ms",
    "total_fixation_duration_ms",
    "n_fixations",
    "first_pass_skip_flag",
)
#: A *Copy this word's measures* pick waiting for this run: ``(row, nonce)``.
_WORD_COPY_KEY = "_data_panel_word_copy"


def _word_copy(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> dict[str, object] | None:
    """The asked-for word's reading measures as a header line and a value
    line, computed only once a word's copy is picked."""
    from ..dataio.data import compute_word_metrics

    asked = st.session_state.pop(_WORD_COPY_KEY, None)
    if not (isinstance(asked, tuple) and len(asked) == 2):
        return None
    row, nonce = asked
    if not (isinstance(row, int) and 0 <= row < len(words)):
        return None
    measured = compute_word_metrics(words, fixations).reset_index(drop=True)
    word = measured.iloc[row]
    shown_id = word.get(WORD_KEY, word.get("word_id"))
    header = ["word", "word_id", *WORD_COPY_MEASURES]
    values = [word.get("text"), shown_id, *(word.get(m) for m in WORD_COPY_MEASURES)]
    cells = ["" if _missing_cell(v) else _cell_text(v) for v in values]
    return {"nonce": nonce, "text": "\t".join(header) + "\n" + "\t".join(cells) + "\n"}


def _missing_cell(value: object) -> bool:
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _cell_text(value: object) -> str:
    """A copied cell: whole numbers without a decimal point, others to one."""
    if isinstance(value, (bool, np.bool_)):
        return str(int(value))
    if isinstance(value, (int, float, np.integer, np.floating)):
        number = float(value)
        return str(int(number)) if number.is_integer() else f"{number:.1f}"
    return str(value)


#: The figure's settings menus its right-click menu may open
#: (`controls._plot_menu` slugs).
_MENU_SETTINGS = frozenset(
    {
        "fix",
        "sac",
        "filter",
        "boxes",
        "stim",
        "screen",
        "axis_text",
        "grid",
        "labels",
        "legends",
        "hover",
        "heatmap",
        "rawgaze",
    }
)


def _saccade_filter(which: object) -> None:
    """Hide the regressions, keep them alone, or draw every saccade again,
    with the rail's saccade filter."""
    from ..figures.figure_style import SACCADE_CLASS_ORDER

    state = st.session_state
    shown = list(state.get("global_saccade_types") or SACCADE_CLASS_ORDER)
    if which == "hide_regressions":
        state["global_saccade_types"] = [c for c in shown if c != _REGRESSION]
    elif which == "show_regressions":
        state["global_saccade_types"] = [
            c for c in SACCADE_CLASS_ORDER if c in shown or c == _REGRESSION
        ]
    elif which == "only_regressions":
        state["global_saccade_types"] = [_REGRESSION]
    elif which == "all":
        state["global_saccade_types"] = list(SACCADE_CLASS_ORDER)


#: The reading the figure's menu is about: ``(participant, trial, screen)``,
#: the screen ``None`` when its annotations are for the whole trial.
_MENU_TRIAL_KEY = "_data_panel_menu_trial"
#: The screen the figure shows, ``None`` on a single-screen reading.
_MENU_SCREEN_KEY = "_data_panel_menu_screen"
#: Corpus Analysis → Texts' Screen picker.
CORPUS_TEXT_SCREEN = "ptext_screen"


class _MenuItems(NamedTuple):
    """The items the figure's menu can annotate, and their names, by kind and
    in the menu's row order."""

    reading: Key | None
    items: dict[str, list[Item]]
    names: dict[str, list[str]]


#: This run's `_MenuItems`.
_MENU_ITEMS_KEY = "_data_panel_menu_items"


def _menu_marks(menu: _MenuTargets, reading: Key | None) -> dict[str, Any]:
    """The menu's rows that are flagged and tagged, by kind, and remember
    whose they are; a kind that can't be annotated here (no trial, or no ids
    in the data) is ``None``."""
    items = {FIXATIONS: menu.fixation_items, WORDS: menu.word_items}
    names = {FIXATIONS: [o.split(":")[0] for o in menu.orders], WORDS: menu.words}
    st.session_state[_MENU_ITEMS_KEY] = _MenuItems(reading, items, names)
    if reading is None:
        return dict.fromkeys(items)
    return {
        kind: _marked_rows(kind, rows, reading) if any(i.id for i in rows) else None
        for kind, rows in items.items()
    }


def _marked_rows(kind: str, items: list[Item], reading: Key) -> dict[str, list[int]]:
    marks = item_marks(kind, *reading)
    found = marks_for(kind, marks, items) if marks else []
    return {
        "flagged": [row for row, mark in enumerate(found) if mark and mark["flagged"]],
        "tagged": [row for row, mark in enumerate(found) if mark and mark["tags"]],
        # What the figure marks itself, so gets no outline of the page's.
        **{
            f"{part}_drawn": [
                row for row, mark in enumerate(found) if part in drawn_parts(kind, mark)
            ]
            for part in ANNOTATED_COLUMNS
        },
    }


def _picked_items(pick: dict[str, Any]) -> tuple[str, Key, dict[int, Item]] | None:
    """The kind, reading and items a menu pick is about, by row."""
    target = st.session_state.get(_MENU_ITEMS_KEY)
    kind = pick.get("kind")
    if not (isinstance(target, _MenuItems) and target.reading):
        return None
    if not isinstance(kind, str) or kind not in target.items:
        return None
    items = target.items[kind]
    rows = _valid_rows(pick.get("rows"), len(items))
    return kind, target.reading, {row: items[row] for row in rows if items[row].id}


def _toggle_flag(pick: dict[str, Any]) -> None:
    """Flag the menu's fixation or word for review, or clear its flag."""
    picked = _picked_items(pick)
    if picked is None:
        return
    kind, reading, items = picked
    marks = item_marks(kind, *reading)
    for item in items.values():
        mark = mark_for(kind, marks, item)
        change = Change(flagged=not (mark and mark["flagged"]))
        annotate_items(kind, reading, [item], change)


def _annotate_pick(pick: dict[str, Any]) -> None:
    """Open the tags dialog for the menu's fixations or words."""
    picked = _picked_items(pick)
    if picked is None:
        return
    kind, reading, items = picked
    names = st.session_state[_MENU_ITEMS_KEY].names[kind]
    title = f"{len(items)} {kind}"
    if len(items) == 1:
        row = next(iter(items))
        name = names[row] if row < len(names) else ""
        title = f"Fixation {name}" if kind == FIXATIONS else f"Word “{name}”"
        title = title if name else title.split(maxsplit=1)[0]
    _ask_annotate(kind, reading, list(items.values()), title)


def _ask_word_copy(pick: dict[str, Any]) -> None:
    """Have this run answer *Copy this word's measures* for the word picked."""
    row, nonce = pick.get("row"), pick.get("nonce")
    if isinstance(row, int) and not isinstance(row, bool):
        st.session_state[_WORD_COPY_KEY] = (row, nonce)


def _open_text_in_corpus() -> None:
    """Corpus Analysis → Texts, which opens on the text of the trial shown."""
    from ..shared.constants import VIEW_CORPUS
    from .corpus_navigation import open_profile

    open_profile("text")
    screen = st.session_state.get(_MENU_SCREEN_KEY)
    if screen is not None:
        # Its Screen picker opens on the screen shown, as its text does.
        st.session_state[CORPUS_TEXT_SCREEN] = screen
    st.session_state["main_nav"] = VIEW_CORPUS


def _replay_from() -> None:
    """Start the replay, which the page then moves to the fixation picked."""
    from .controls import start_animation

    start_animation()


def _can_compare() -> bool:
    """Whether Compare can be switched on for the figure shown: an
    illustration has no compared form."""
    from .controls import static_plot_view

    state = st.session_state
    return not state.get(SINGLE_COMPARE_TOGGLE) and static_plot_view() != "illustration"


def _menu_trial(scope: tuple[object, ...]) -> dict[str, object] | None:
    """The trial facts the figure's menu shows, and remember which trial it is.

    ``scope`` is ``(dataset, participant, trial, screen, …)``, as `render_panel`
    takes. The star follows the Annotations editor's scope: the screen's own
    when it is set to *This screen*.
    """
    from ..dataio.annotations import get_entry
    from .annotations_ui import annotation_screen

    if len(scope) < 3 or not scope[1] or not scope[2]:
        st.session_state.pop(_MENU_TRIAL_KEY, None)
        return None
    participant, trial = str(scope[1]), str(scope[2])
    shown = scope[3] if len(scope) > 3 else None
    st.session_state[_MENU_SCREEN_KEY] = shown
    screen = annotation_screen(participant, trial, shown)
    st.session_state[_MENU_TRIAL_KEY] = (participant, trial, screen)
    return {
        "starred": bool(get_entry(participant, trial, screen)["star"]),
        "screen": screen is not None,
    }


def _on_trial_action(what: str) -> None:
    """A *This trial* item of the figure's menu."""
    from ..shared.constants import SUBTAB_ANNOTATIONS, SUBTAB_EXPORT, SUBTAB_SHARE
    from .annotations_ui import toggle_star

    trial = st.session_state.get(_MENU_TRIAL_KEY)
    subtabs = {
        "annotations": SUBTAB_ANNOTATIONS,
        "export": SUBTAB_EXPORT,
        "share": SUBTAB_SHARE,
    }
    if what == "star" and isinstance(trial, tuple) and len(trial) == 3:
        toggle_star(*trial)
    elif what == "compare" and _can_compare():
        # Compare's B row opens above the figure, its trial picker first.
        st.session_state[SINGLE_COMPARE_TOGGLE] = True
    elif what in subtabs:
        context_menu.open_subtab(subtabs[what])


def _on_menu() -> None:
    """``on_menu_change``: a layer switched from the figure's right-click menu,
    or a settings menu picked there that the rail does not show yet."""
    result = st.session_state.get(LINK_COMPONENT_KEY)
    pick = getattr(result, "menu", None)
    if pick is None and isinstance(result, dict):
        pick = result.get("menu")
    if not isinstance(pick, dict):
        return
    handler = _MENU_ACTIONS.get(str(pick.get("action")))
    if handler is not None:
        handler(pick)
    elif pick.get("slug") in _MENU_SETTINGS:
        context_menu.open_settings(str(pick["slug"]))


def _menu_saccade_pick(pick: dict[str, Any]) -> None:
    if st.session_state.get(_SACCADE_MENU_LIVE_KEY):
        _saccade_filter(pick.get("which"))


def _menu_layer_pick(pick: dict[str, Any]) -> None:
    from .controls import layer_live

    key = pick.get("key")
    if key in MENU_LAYERS and layer_live(str(key)):
        st.session_state[str(key)] = not st.session_state.get(str(key), False)


#: What each kind of pick from the figure's menu does.
_MENU_ACTIONS: dict[str, Callable[[dict[str, Any]], None]] = {
    "saccades": _menu_saccade_pick,
    "trial": lambda pick: _on_trial_action(str(pick.get("what"))),
    "flag": _toggle_flag,
    "annotate": _annotate_pick,
    "replay": lambda _pick: _replay_from(),
    "word_measures": lambda pick: _ask_word_copy(pick),
    "word_corpus": lambda _pick: _open_text_in_corpus(),
    "layer": _menu_layer_pick,
}


#: The Scanpath view's trial picker (its ``key_prefix``), whose ◀ ▶ the
#: figure's menu presses.
_PICKER = "single"


def _render_link(
    table: str,
    orders: list[str],
    boxes: list[list[float] | None],
    figure: FigureLink,
    selected: list[int],
    *,
    menu: _MenuTargets,
    menu_trial: dict[str, object] | None = None,
    reading: Key | None = None,
) -> None:
    """The component that links ``table``'s rows to ``figure``'s graph div.

    With the panel closed it still marks the selection, and ignores plain
    clicks; it listens for a Cmd/Ctrl+click or a box or lasso selection, which opens the
    panel on ``table`` with those rows picked.
    """
    from .trial_picker import step_key

    st.session_state[_SACCADE_MENU_LIVE_KEY] = bool(menu.saccades.get("live"))
    other = PANEL_AOIS if table == PANEL_FIXATIONS else PANEL_FIXATIONS
    _link_component()(
        key=LINK_COMPONENT_KEY,
        data={
            "plot_id": figure.plot_id,
            "table": table,
            "open": panel_table() is not None,
            "selected": selected,
            # The last pick this run knows of, so the browser can tell a run
            # that began before its latest one.
            "pick_nonce": st.session_state.get(_PICK_NONCE_KEY),
            "orders": orders,
            "boxes": boxes,
            "marks": figure.marks,
            "style": figure.styles[table]._asdict(),
            "include": bool(st.session_state.get(EXPORT_SELECTION, True)),
            # The other table's selection is marked too: exports carry both.
            "other": {
                "table": other,
                "selected": _kept_rows(other),
                "style": figure.styles[other]._asdict(),
            },
            "ring_scales": dict(FIXATION_RING_SCALES),
            "glyph_scale": FIXATION_GLYPH_SIZE_SCALE,
            "spatial": figure.spatial,
            "scroll": bool(st.session_state.pop(_SCROLL_KEY, False)),
            "grid_key": GRID_CONTAINER_KEY,
            "row_px": _ROW_PX,
            # The link's own lists when they are the same, sent once.
            "menu_orders": None if menu.orders == orders else menu.orders,
            "menu_boxes": None if menu.boxes == boxes else menu.boxes,
            "menu_words": menu.words,
            "menu_durations": menu.durations,
            "menu_x": menu.x,
            "menu_y": menu.y,
            "menu_copy_header": context_menu.MENU_COPY_HEADER,
            "menu_layers": _menu_layers(),
            "menu_saccades": menu.saccades,
            "menu_trial": menu_trial,
            "menu_steps": {step: step_key(_PICKER, step) for step in ("prev", "next")},
            "menu_marks": _menu_marks(menu, reading),
            "menu_replay": bool(menu.fixation_items) and figure.spatial,
            "menu_word_fix": menu.word_fix,
            "menu_word_copy": menu.word_copy,
            "menu_corpus": figure.spatial and menu_trial is not None,
            "menu_compare": menu_trial is not None and _can_compare(),
            "menu_export": _menu_export_size(),
        },
        on_pick_change=_on_pick,
        on_menu_change=_on_menu,
        height=0,
    )


def _menu_export_size() -> dict[str, Any]:
    """Export → Current figure's PNG size, for *Copy at export size*: its
    print width in pixels (``px``, ``None`` for the screen size) and the scale
    used without one, with a label naming it."""
    from ..figures.export import DEFAULT_PRINT_DPI, print_width_px
    from ..shared.session_keys import (
        EXPORT_FIGURE_DPI,
        EXPORT_FIGURE_WIDTH,
        EXPORT_FIGURE_WIDTH_UNIT,
    )
    from .tabs import PNG_EXPORT_SCALE

    state = st.session_state
    width = state.get(EXPORT_FIGURE_WIDTH)
    if not width:
        return {
            "px": None,
            "scale": PNG_EXPORT_SCALE,
            "label": f"{PNG_EXPORT_SCALE}× screen",
        }
    unit = state.get(EXPORT_FIGURE_WIDTH_UNIT) or "mm"
    dpi = int(state.get(EXPORT_FIGURE_DPI) or DEFAULT_PRINT_DPI)
    return {
        "px": print_width_px(float(width), unit, dpi),
        "scale": PNG_EXPORT_SCALE,
        "label": f"{float(width):g} {unit}, {dpi} dpi",
    }


def render_closed_link(
    host: DeltaGenerator,
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    figure: FigureLink,
    scope: tuple[object, ...],
) -> None:
    """With the panel closed, listen for a Cmd/Ctrl+click or a box or lasso
    selection in the figure.

    The selection opens the panel on the table it last showed (Fixations
    first, and on a figure without screen axes, where word boxes can't be
    found).
    """
    # Track the reading even in playback. A phrase can open AOIs there, and
    # the first render of the panel must preserve that new selection.
    _bind_once(scope, words, fixations)
    if figure.plot_id is None or panel_table() is not None:
        return
    last = st.session_state.get(_LAST_TABLE_KEY)
    table = PANEL_AOIS if last == PANEL_AOIS and figure.spatial else PANEL_FIXATIONS
    if table == PANEL_FIXATIONS:
        orders, boxes = _reading_orders(fixations), []
    else:
        orders, boxes = [], aoi_boxes(words)
    menu = _menu_targets(words, fixations, orders, boxes, spatial=figure.spatial)
    with host:
        _render_link(
            table,
            orders,
            boxes,
            figure,
            _kept_rows(table),
            menu=menu,
            menu_trial=_menu_trial(scope),
            reading=_shown_reading(scope, words, fixations),
        )
