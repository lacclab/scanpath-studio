"""What the user sees when the app itself breaks: an error that asks them to tell us.

Streamlit's own handler draws a bare traceback, which reads as the user's
problem to solve. :func:`run_app` runs the whole script — the import of
``app.py`` included, so an error at import time is caught too — inside
:func:`guarded`, which draws a short note saying this is a bug in the app and
where to report it, followed by the same traceback (with its *Copy* button) for
the report.

A fragment or dialog that reruns on its own is called by Streamlit directly,
outside that run, so every ``@st.dialog`` / ``@st.fragment`` in the package also
carries ``@guarded()`` (pinned by ``tests/test_crash_report.py``). Widget
callbacks are **not** covered: Streamlit runs them before the script starts, and
an error there still shows Streamlit's bare traceback.

Streamlit's control flow (``st.rerun``, ``st.stop``) raises ``BaseException``
subclasses, so it passes through untouched, and so does
``FragmentHandledException`` — a fragment whose error Streamlit has already
drawn. Streamlit 1.65's ``on_script_error`` hook covers callbacks too, but only
when the app is served as an ``st.App`` (a different, Starlette-based server),
which none of our surfaces is.

This module imports only the standard library, Streamlit, ``constants`` and
``icons`` — which need only the standard library, ``build_info`` and
``packaging`` — so it still loads when the module that failed is one of ours.
"""

from __future__ import annotations

import logging
from collections.abc import Generator
from contextlib import contextmanager
from urllib.parse import urlencode

import streamlit as st
from streamlit.errors import FragmentHandledException
from streamlit.runtime.scriptrunner import StopException

from scanpath_studio.shared.constants import CITATION
from scanpath_studio.shared.icons import ICONS

_LOGGER = logging.getLogger(__name__)


def report_url(error: BaseException) -> str:
    """The bug-report form, its title pre-filled with the error type and version.

    Only the exception's *type* goes into the URL — its message and traceback
    can carry file paths or values from the user's data, so those are left for
    the user to paste from the details below.
    """
    from scanpath_studio import __version__

    title = f"Crash: {type(error).__name__} (v{__version__})"
    return f"{CITATION['bug_report_url']}&{urlencode({'title': title})}"


def crash_message(error: BaseException) -> str:
    """The markdown shown above the traceback."""
    from scanpath_studio import __version__

    return (
        "**Scanpath Studio hit an unexpected error.** This is probably a bug "
        "in the app. Please report it so we can fix it.\n\n"
        f"{ICONS['bug']} [Report this bug]({report_url(error)}) ↗ and paste the "
        "error details below (use their **Copy** button), what you were doing "
        "and your operating system. "
        f"{ICONS['question']} Ask questions on "
        f"[Discussions → Q&A]({CITATION['questions_url']}) ↗.\n\n"
        f"Version {__version__}. Reloading the page often fixes it."
    )


def show_crash(error: Exception) -> None:
    """Log ``error`` to the server terminal and draw the report-it note + traceback."""
    _LOGGER.exception("Uncaught error in the app script", exc_info=error)
    st.error(crash_message(error), icon=ICONS["error"])
    st.exception(error)


@contextmanager
def guarded() -> Generator[None]:
    """Turn an uncaught app error into :func:`show_crash` instead of a bare traceback.

    A context manager, and — like any ``contextmanager`` — a decorator too:
    ``@guarded()`` under ``@st.dialog`` / ``@st.fragment``.
    """
    try:
        yield
    except FragmentHandledException:
        raise
    except Exception as error:
        _abandon_restore()
        show_crash(error)


def _abandon_restore() -> None:
    """Tell the recovery cache this run broke (`persistence.abandon_restore`).
    The error being reported may be the persistence module's own import, so a
    failure here is logged, never raised over it."""
    try:
        from scanpath_studio.dataio.persistence import abandon_restore

        abandon_restore(st.session_state)
    except Exception:
        _LOGGER.warning("Could not mark the recovery cache's restore", exc_info=True)


def run_app() -> None:
    """One script run of the app, crash note included — every entry script calls this."""
    with guarded():
        from scanpath_studio.ui.app import main
        from scanpath_studio.ui.debug_log import timed

        try:
            # The whole run's time, one line in the Debug panel's log.
            with timed("rerun"):
                main()
        except StopException:
            _finish_restore()
            raise
        _finish_restore()


def _finish_restore() -> None:
    """The run ended without an error: whatever it restored held
    (`persistence.finish_restore`)."""
    from scanpath_studio.dataio.persistence import finish_restore

    finish_restore(st.session_state)
