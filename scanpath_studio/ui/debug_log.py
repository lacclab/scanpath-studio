"""In-app debug log + state inspector.

Streamlit reruns the script top-to-bottom on every interaction, and plain
``logging`` / ``print`` output only reaches the *server* terminal — never the
browser. This module bridges that gap: a :class:`logging.Handler` captures log
records into a capped buffer in ``st.session_state`` so they can be rendered
inside the app, behind a debug toggle.

Activation is a single toggle in the 🐛 **Debug** drawer under
❓ Help → About & citation → App details. Switching it on adds the log panel under it: a
level filter, an app/session-state snapshot, and a JSON export. A ``?debug=1``
URL param is honoured as a *seed* of the toggle, so old links keep working.
"""

from __future__ import annotations

import json
import logging
from collections import deque
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from time import perf_counter
from typing import TYPE_CHECKING, Any, TextIO

import streamlit as st
from streamlit.runtime.scriptrunner import StopException

from ..shared.constants import DATASET_ALIASES_KEY, parse_switch
from ..shared.icons import ICONS
from . import dialogs
from .crash_report import guarded

if TYPE_CHECKING:
    from streamlit.delta_generator import DeltaGenerator

# Keep the buffer small: it lives in session_state and is re-rendered every run.
_MAX_RECORDS = 500
_BUFFER_KEY = "_debug_log_records"

#: Session key of the "🐛 Debug mode" toggle under ❓ Help. This *is* the gate —
#: :func:`debug_enabled` reads nothing else.
DEBUG_STATE_KEY = "_debug_mode_on"

#: The URL param old links carry, read as a one-shot seed of the toggle; see
#: :func:`seed_debug_mode`.
DEBUG_URL_PARAM = "debug"

#: The package's own logger. Everything the app logs is a child of this, which is
#: what :class:`_AppRecordsOnly` keys on.
_APP_LOGGER = "scanpath_studio"

_LEVELS = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
_LEVEL_COLOR = {
    "DEBUG": "#888",
    "INFO": "#3b82f6",
    "WARNING": "#d97706",
    "ERROR": "#dc2626",
    "CRITICAL": "#dc2626",
}


@contextmanager
def timed(
    what: str, level: int = logging.INFO, **fields: object
) -> Generator[None, None, None]:
    """Log ``what`` with how long it took, and with any facts worth having.

    The debug panel's whole value is answering "what did that click actually
    do?", and a log line per *computation* is what makes it answerable — the
    stages are otherwise invisible: Streamlit reruns the script top to bottom and
    a cache hit looks exactly like a cache miss.

    Cheap enough to leave on: one ``perf_counter`` pair and one formatted string
    per stage, at stage granularity, not per row. An exception still logs (at
    WARNING, marked ``failed``) and then propagates — a stage that blew up is
    exactly the line you want in the report.

        with timed("normalize", rows=len(df)):
            ...
    """
    extra = " ".join(f"{k}={v}" for k, v in fields.items())
    start = perf_counter()
    try:
        yield
    except Exception as exc:  # re-raised below
        logging.getLogger("scanpath_studio").warning(
            "%s failed after %.0f ms%s: %s",
            what,
            (perf_counter() - start) * 1000,
            f" · {extra}" if extra else "",
            exc,
        )
        raise
    logging.getLogger("scanpath_studio").log(
        level,
        "%s · %.0f ms%s",
        what,
        (perf_counter() - start) * 1000,
        f" · {extra}" if extra else "",
    )


def log_event(what: str, **fields: object) -> None:
    """Log a user-driven state change (a pick, a toggle, a step).

    Interactions are logged when they *change something* — the data source, the
    trial, the view — not on every widget touch: Streamlit reruns the script for
    each one, so a line per widget would be a line per rerun per widget and the
    computation lines would drown in it.
    """
    extra = " ".join(f"{k}={v}" for k, v in fields.items())
    logging.getLogger("scanpath_studio").info(
        "%s%s", what, f" · {extra}" if extra else ""
    )


def log_state_change(
    state_key: str, value: object, what: str, **fields: object
) -> None:
    """:func:`log_event`, but only when ``value`` differs from the last run's.

    A rerun re-executes everything, so logging a selection unconditionally would
    print the same line on every interaction anywhere in the app. This keeps one
    line per actual change, which is what makes the log readable.
    """
    marker = f"_logged_{state_key}"
    if st.session_state.get(marker) == value:
        return
    st.session_state[marker] = value
    log_event(what, **fields)


def _buffer() -> deque[dict[str, Any]]:
    """The session-scoped ring buffer of captured log records."""
    buf = st.session_state.get(_BUFFER_KEY)
    if buf is None:
        buf = deque(maxlen=_MAX_RECORDS)
        st.session_state[_BUFFER_KEY] = buf
    return buf


class _AppRecordsOnly(logging.Filter):
    """Keep the app's own records, plus anything that went wrong anywhere.

    The handler sits on the *root* logger, so without a filter the panel fills
    with third-party chatter — tornado logs a line per websocket frame, watchdog
    per filesystem event, urllib3 per connection. That would make the panel
    unreadable — the same entry a hundred times over — and none of it answers
    "what did the app just do?".

    ``WARNING`` and above is kept whatever its source: a library that failed is
    exactly what a bug report needs, and those arrive one at a time.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        return (
            record.name == _APP_LOGGER
            or record.name.startswith(f"{_APP_LOGGER}.")
            or record.levelno >= logging.WARNING
        )


class _SessionStateHandler(logging.Handler):
    """Append each emitted record to the session-state ring buffer.

    Identical lines are **collapsed** rather than repeated: a match anywhere in
    the buffer bumps that entry's ``count``, refreshes its timestamp and moves it
    to the newest position. Streamlit reruns the whole script per interaction, so
    anything logged outside a cache or a change-guard recurs verbatim — and 100
    copies of one line push the other 99 events out of a 500-entry buffer. The
    count keeps the "this happened a lot" signal without the noise.

    The handler is attached to the root logger, so it can capture every module's
    ``logging`` output; :class:`_AppRecordsOnly` narrows that to the app's own
    records plus WARNING-and-above from anywhere. It never raises into the
    logging machinery: a failure to record a log line must not break the thing
    being logged.

    One instance serves the whole process (see ``install_log_capture``): the
    buffer it appends to is resolved through ``st.session_state`` at emit time,
    which Streamlit binds to the *calling* thread's script-run context, so a
    record logged during a session's run lands in that session's buffer and
    nowhere else. A record emitted from a thread with no context raises inside
    ``_buffer`` and is swallowed here rather than being misfiled.
    """

    def emit(self, record: logging.LogRecord) -> None:
        try:
            buf = _buffer()
            stamp = datetime.fromtimestamp(record.created).strftime("%H:%M:%S.%f")[:-3]
            seen = (record.levelname, record.name, record.getMessage())
            for index, entry in enumerate(buf):
                if (entry["level"], entry["logger"], entry["message"]) == seen:
                    entry["count"] += 1
                    entry["time"] = stamp
                    # Move to the newest position. Safe mid-iteration only
                    # because this returns immediately.
                    del buf[index]
                    buf.append(entry)
                    return
            buf.append(
                {
                    "time": stamp,
                    "level": record.levelname,
                    "logger": record.name,
                    "message": record.getMessage(),
                    "count": 1,
                }
            )
        except (Exception, StopException):
            # An abandoned run's session state raises StopException on any
            # access. Escaping here, it would throw away the finished result of
            # every cached build that logs through `timed()` — the log line comes
            # after the value is computed. A stop stays requested, so the run
            # still stops at its next yield point; logging must never crash its
            # caller. RerunException is deliberately NOT caught here: unlike a
            # stop, `ScriptRequests.on_scriptrunner_yield` *consumes* a rerun
            # request as it hands it over, so swallowing it here — if `emit` is
            # the first checkpoint after the request — would discard the rerun
            # itself (reachable with `runner.fastReruns = false`).
            pass


class _TerminalHandler(logging.StreamHandler[TextIO]):
    """The app logger's own stderr handler, marked so it is added once."""


def install_log_capture(level: int = logging.INFO) -> None:
    """Attach the session-state handler to the root logger (once per *process*).

    Idempotent, and idempotent at the right scope: the guard reads the root
    logger's own handler list, not ``st.session_state``. The root logger is
    process-wide while session state is not, so a session-scoped flag would let
    every new session add another handler — N sessions would mean N handlers,
    each record appended N times to whichever session's buffer was live, and
    handlers piling up for the process's lifetime. One handler is enough: it
    resolves the buffer per script-run context, so each session still sees only
    its own records. Call this early in ``main()``.

    The level is raised on the **app's** logger, not the root one. Raising root
    to INFO switches on every library that hasn't set its own level — tornado,
    watchdog, urllib3, PIL, streamlit's internals — and they, not the app,
    would flood the panel. A record's level is tested where it is logged, and
    propagation to an ancestor's *handlers* ignores the ancestor's level, so
    scoping it here still delivers every ``scanpath_studio`` INFO line to this
    handler; WARNING and up also go to the terminal.
    """
    app_logger = logging.getLogger(_APP_LOGGER)
    if app_logger.level == logging.NOTSET or app_logger.level > level:
        app_logger.setLevel(level)
    # A handler anywhere on the chain switches off logging's ``lastResort`` —
    # the stderr fallback that prints warnings when no handler exists — so with
    # only the handler below, every app warning and traceback (a dataset whose
    # normalization failed, say) would vanish from the server terminal. Put the
    # terminal back, for WARNING and up: INFO stays in the in-app panel.
    if not any(isinstance(h, _TerminalHandler) for h in app_logger.handlers):
        terminal = _TerminalHandler()
        terminal.setLevel(logging.WARNING)
        terminal.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
        )
        app_logger.addHandler(terminal)
    root = logging.getLogger()
    if any(isinstance(h, _SessionStateHandler) for h in root.handlers):
        return
    handler = _SessionStateHandler()
    handler.setLevel(logging.DEBUG)
    handler.addFilter(_AppRecordsOnly())
    root.addHandler(handler)


def seed_debug_mode() -> None:
    """Honour an old ``?debug=1`` link by pre-arming the toggle, once.

    ``setdefault`` rather than a write: the toggle is the gate, so a user who
    turns debug mode *off* on a ``?debug=1`` URL must stay off for the rest of
    the session instead of having the param switch it back on every rerun. Call
    from ``main`` before :func:`debug_enabled` is read.
    """
    if parse_switch(st.query_params.get(DEBUG_URL_PARAM)):
        st.session_state.setdefault(DEBUG_STATE_KEY, True)


def debug_enabled() -> bool:
    """True when the ❓ Help → "🐛 Debug mode" toggle is on."""
    return bool(st.session_state.get(DEBUG_STATE_KEY))


#: The toggle's own widget key, mirrored into :data:`DEBUG_STATE_KEY`. The
#: toggle lives in the Debug **dialog**, whose body is a fragment that runs only
#: while the modal is open — and Streamlit drops a widget's key at the end of any
#: run in which it did not render, so with one key debug mode would switch
#: itself off the moment the modal was dismissed. Two keys make the durable flag
#: the source of truth and the widget a view of it.
_DEBUG_TOGGLE_KEY = "_debug_mode_toggle"

#: Set by the toggle's ``on_change`` and popped by :func:`debug_dialog`, which
#: then reruns the whole page: the gate also decides the dataset list outside
#: the drawer, and a widget inside a dialog reruns only the dialog.
_DEBUG_FLIPPED_KEY = "_debug_mode_flipped"


def _mirror_debug_toggle() -> None:
    """``on_change``: write the widget's value into the durable gate."""
    st.session_state[DEBUG_STATE_KEY] = bool(st.session_state.get(_DEBUG_TOGGLE_KEY))
    st.session_state[_DEBUG_FLIPPED_KEY] = True


def render_debug_toggle(host: DeltaGenerator | None = None) -> None:
    """Render the "🐛 Debug mode" toggle into the Debug drawer.

    The single gate. Flipping it reruns the page with the drawer kept open,
    and the log panel under it shows in that run (:func:`debug_dialog`).

    Seeded rather than passed a ``value=``: the widget key is a mirror of
    :data:`DEBUG_STATE_KEY` (see :data:`_DEBUG_TOGGLE_KEY`), and a widget
    carrying both a default and a session-state write logs Streamlit's "default
    value but also had its value set via the Session State API" warning on every
    run.
    """
    st.session_state[_DEBUG_TOGGLE_KEY] = bool(st.session_state.get(DEBUG_STATE_KEY))
    (host if host is not None else st).toggle(
        f"{ICONS['debug']} Debug mode",
        key=_DEBUG_TOGGLE_KEY,
        on_change=_mirror_debug_toggle,
        help="Show the app's log, a summary of what is loaded, and a JSON "
        "download for bug reports. Also adds the *Synthetic test trial* "
        "dataset to the dataset list.",
    )


def _state_snapshot() -> list[dict[str, str]]:
    """A few high-signal facts about what's currently loaded, best-effort.

    Reads optional session-state keys defensively — missing keys are simply
    omitted so this never crashes regardless of app state.
    """
    ss = st.session_state
    rows: list[dict[str, str]] = []

    def add(label: str, value: object) -> None:
        if value is not None:
            rows.append({"key": label, "value": str(value)})

    add("Active view", ss.get("active_view"))
    add("Dataset / source", ss.get("data_source") or ss.get("_active_source_name"))
    add("Participant", ss.get("_deeplink_participant"))

    # Frame shapes for any cached DataFrame-like objects in session_state,
    # and for each loaded dataset's tables.
    for key, val in list(ss.items()):
        if shape := _frame_shape(val):
            add(f"{key} (rows×cols)", shape)
    # Added datasets are keyed by an internal name; label each by the name
    # the user sees.
    datasets = ss.get("_datasets")
    aliases = ss.get(DATASET_ALIASES_KEY) or {}
    if isinstance(datasets, dict):
        for name, tables in datasets.items():
            if not isinstance(tables, dict):
                continue
            label = aliases.get(name, name) if isinstance(aliases, dict) else name
            for table, frame in tables.items():
                if shape := _frame_shape(frame):
                    add(f"{label} · {table} (rows×cols)", shape)

    rows.append({"key": "session_state keys", "value": str(len(ss))})
    return rows


def _frame_shape(value: object) -> str | None:
    """``rows × cols`` of a frame-like ``value``, else ``None``."""
    shape = getattr(value, "shape", None)
    if isinstance(shape, tuple) and len(shape) == 2:
        return f"{shape[0]} × {shape[1]}"
    return None


def environment() -> dict[str, str]:
    """What a bug report needs to place the app: its version and commit, and
    the Python, platform and main libraries it runs on."""
    import platform
    from importlib.metadata import PackageNotFoundError, version

    from ..shared.build_info import build_info, install_kind

    build = build_info()
    facts = {
        "version": build.version,
        "commit": build.commit + (" (modified)" if build.dirty else ""),
        "install": install_kind(build),
        "python": platform.python_version(),
        "platform": platform.platform(terse=True),
    }
    for package in ("streamlit", "pandas", "numpy", "plotly", "pyarrow"):
        try:
            facts[package] = version(package)
        except PackageNotFoundError:
            facts[package] = "not installed"
    return facts


def export_json(records: list[dict[str, Any]], snapshot: list[dict[str, str]]) -> str:
    """The Debug panel's download: the log ``records``, the state
    ``snapshot`` and the `environment`, as indented JSON."""
    export = {
        "exported_at": datetime.now().isoformat(timespec="seconds"),
        "environment": environment(),
        "records": records,
        "state": snapshot,
    }
    return json.dumps(export, indent=2, default=str)


def render_debug_panel(host: DeltaGenerator | None = None) -> None:
    """Render the debug panel into the 🐛 Debug drawer.

    No-op unless the Debug toggle is on. The panel is the captured-log view, a
    state snapshot and a JSON download, drawn under the toggle in
    :func:`debug_dialog`.
    """
    if not debug_enabled():
        return

    panel = host if host is not None else st.container()
    records = list(_buffer())

    with panel:
        cols = st.columns([3, 1])
        with cols[0]:
            min_level = st.selectbox(
                "Min level", _LEVELS, index=_LEVELS.index("INFO"), key="_debug_level"
            )
        with cols[1]:
            st.write("")
            if st.button("Clear log", key="_debug_clear", width="stretch"):
                _buffer().clear()
                # The dialog body is a fragment: an app-scoped rerun would close
                # the modal on the empty log it just asked for.
                st.rerun(scope="fragment")

        threshold = _LEVELS.index(min_level)
        shown = [
            r
            for r in records
            if r["level"] in _LEVELS and _LEVELS.index(r["level"]) >= threshold
        ]

        # "lines", not "records": identical ones are collapsed, so the two
        # numbers differ and saying which is which is the whole point.
        events = sum(int(r.get("count", 1)) for r in records)
        st.caption(
            f"{len(shown)} / {len(records)} lines"
            + (
                f" · {events} events, identical lines collapsed"
                if events > len(records)
                else ""
            )
        )

        if shown:
            lines = []
            for r in reversed(shown):  # newest first
                color = _LEVEL_COLOR.get(r["level"], "#888")
                # Collapsed repeats carry their tally; a one-off shows nothing,
                # so the common case reads as a plain log line.
                repeats = int(r.get("count", 1))
                tally = (
                    f' <span style="color:#888">× {repeats}</span>'
                    if repeats > 1
                    else ""
                )
                lines.append(
                    f'<div style="font-family:monospace;font-size:11px;'
                    f'line-height:1.5;white-space:pre-wrap;word-break:break-word">'
                    f'<span style="color:#888">{r["time"]}</span> '
                    f'<span style="color:{color};font-weight:600">'
                    f"{r['level']:<7}</span> "
                    f'<span style="color:#888">{r["logger"]}</span> '
                    f"{_escape(r['message'])}{tally}</div>"
                )
            st.markdown(
                f'<div style="max-height:300px;overflow-y:auto">{"".join(lines)}</div>',
                unsafe_allow_html=True,
            )
        else:
            st.caption("No log records at this level yet.")

        st.divider()
        st.caption(
            "App / session state",
            help="The size of each table this browser session holds (rows × "
            "columns), named by its dataset, and the number of session-state "
            "keys. The download also names the app's version and the Python "
            "and libraries it runs on. Include it in a bug report.",
        )
        snapshot = _state_snapshot()
        st.dataframe(snapshot, hide_index=True, width="stretch")

        st.download_button(
            f"{ICONS['download']} Download logs (JSON)",
            data=export_json(records, snapshot),
            file_name="scanpath_studio_debug.json",
            mime="application/json",
            width="stretch",
            key="_debug_download",
        )


@st.dialog(f"{ICONS['debug']} Debug", width="large", position="right")
@guarded()
def debug_dialog() -> None:
    """The Debug drawer: the gate, then — once it is on — the log panel.

    A right-side drawer (Streamlit 1.65) rather than a centred modal, so the
    view the log describes stays in sight beside it; the user can widen it.

    The toggle is the whole of the feature's switch, so it sits here even
    while it is off. Flipping it reruns the whole page with the drawer armed
    again, so the dataset list beside it gains or loses the *Synthetic test
    trial* while the drawer stays open; the panel under the toggle then shows
    in that run.
    """
    render_debug_toggle()
    if st.session_state.pop(_DEBUG_FLIPPED_KEY, False):
        dialogs.arm(dialogs.Debug())
        st.rerun()
    if debug_enabled():
        render_debug_panel()


def _escape(text: str) -> str:
    """Minimal HTML escaping for log messages rendered via st.markdown."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
