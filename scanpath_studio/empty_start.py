"""The app with no dataset open: how a fresh desktop session starts.

A copy running on the user's own computer (the desktop app, ``pip install``'s
``scanpath-studio``) opens on **Open your recordings** rather than on an
example: its users came with data of their own. A hosted copy keeps opening
the default dataset, which is what a visitor came to look at. A link, or a
session the recovery cache restores, opens what it names either way.

While no dataset is open the selection is `NO_DATASET_CHOICE`, and the
Scanpath and Corpus Analysis views draw the panel below in place of the view;
Data Management's *Current dataset* says so. Leaving something with nothing to
go back to (cancelling the import, a load, the drawing canvas, or removing
the open dataset) lands here too, never on an example the user did not open.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import streamlit as st

from .constants import (
    _VIEW_DATA,
    DEMO_CHOICE,
    EXAMPLE_CHOICE,
    EXAMPLE_NAME,
    SAMPLE_DATA_NAME,
)
from .icons import ICONS

if TYPE_CHECKING:
    from streamlit.delta_generator import DeltaGenerator

#: ``1`` opens every fresh session with no dataset, ``0`` never; unset, a
#: copy on the user's own computer does (`opens_empty`). For tests and
#: development: a server's address decides it for everyone else.
OPEN_EMPTY_ENV = "SCANPATH_OPEN_EMPTY"
_ON = frozenset({"1", "true", "yes", "on"})
_OFF = frozenset({"0", "false", "no", "off"})

#: Set by the panel's **Sample data**, read once by the missing-sample-data
#: panel (`app._render_dataset_unavailable`): the user asked for the sample
#: data, so its first download starts without a second click.
SAMPLE_DOWNLOAD_ASKED_KEY = "_sps_sample_download_asked"


def opens_empty() -> bool:
    """Whether a session with no dataset selected opens with none.

    ``SCANPATH_OPEN_EMPTY`` decides when set. Otherwise a copy running on the
    user's own computer does: one whose server listens on loopback alone and
    keeps its folder controls (`app.local_filesystem_enabled`). A server
    behind a proxy on loopback turns those off with ``SCANPATH_LOCAL_FS=0``,
    and so opens the default dataset as any hosted copy does. Reads an option
    and the environment, never the disk, so it is free on every rerun.
    """
    raw = os.environ.get(OPEN_EMPTY_ENV, "").strip().lower()
    if raw in _ON:
        return True
    if raw in _OFF:
        return False
    from . import persistence
    from .app import local_filesystem_enabled

    return persistence.server_bound_to_loopback() and local_filesystem_enabled()


def _open_builtin(token: str) -> None:
    """Open a built-in dataset through the pre-widget seam (an ``on_click``)."""
    st.session_state["_pending_source_choice"] = token


def _open_sample_data() -> None:
    """Open the sample data, downloading it first if it isn't here yet."""
    st.session_state[SAMPLE_DOWNLOAD_ASKED_KEY] = True
    _open_builtin(DEMO_CHOICE)


def _open_dataset_library() -> None:
    """The Dataset library, on its public datasets where they are offered."""
    from . import app

    if app.public_datasets_enabled() and app.public_dataset_registry():
        app._open_public_dataset_library()
        return
    app._show_dataset_library()
    st.session_state["main_nav"] = _VIEW_DATA


def render_open_recordings(host: DeltaGenerator) -> None:
    """**Open your recordings**: the Scanpath and Corpus Analysis views while
    no dataset is open. Import and drawing lead; the bundled datasets and the
    Dataset library sit on one quiet line under them."""
    from . import app
    from .wizard import _enter_add_data_wizard

    with host.container(border=True, key="open_recordings_panel"):
        st.markdown(f"### {ICONS['upload']} Open your recordings")
        st.markdown(
            "Import a fixation report and its interest areas (word boxes) "
            "from EyeLink, Tobii or your own pipeline, as CSV, Excel or "
            "Parquet tables. Raw gaze samples are optional. The files stay "
            "on this computer."
        )
        actions = st.container(horizontal=True, gap="small")
        actions.button(
            "Import files",
            icon=ICONS["upload"],
            key="open_recordings_import",
            type="primary",
            on_click=_enter_add_data_wizard,
            help="Add your Fixations and Words (interest areas) tables, map "
            "their columns and set up the screen.",
        )
        actions.button(
            "Draw a scanpath",
            icon=ICONS["author"],
            key="open_recordings_draw",
            on_click=app._enter_manual_dataset,
            help="Write a text and place its fixations by hand.",
        )
        others = st.container(
            horizontal=True, vertical_alignment="center", gap="xsmall"
        )
        others.caption("Or look around first:", width="content")
        others.button(
            EXAMPLE_NAME,
            key="open_recordings_example",
            type="tertiary",
            on_click=_open_builtin,
            args=(EXAMPLE_CHOICE,),
            help="Six made-up readers, built into the app.",
        )
        others.button(
            SAMPLE_DATA_NAME,
            key="open_recordings_sample",
            type="tertiary",
            on_click=_open_sample_data,
            help="24 real readings from OneStop, with gaze samples. Downloads "
            "once (about 7 MB) the first time.",
        )
        others.button(
            "Dataset library",
            key="open_recordings_library",
            type="tertiary",
            on_click=_open_dataset_library,
            help="Public eye-tracking-while-reading corpora.",
        )


def render_no_dataset_note(host: DeltaGenerator) -> None:
    """Data Management's *Current dataset* while no dataset is open."""
    with host.container(border=True, key="no_dataset_note"):
        st.markdown("#### No dataset open")
        st.markdown(
            f"Add one with {ICONS['add']} **Add dataset**, or open one from "
            "**Dataset library**."
        )
