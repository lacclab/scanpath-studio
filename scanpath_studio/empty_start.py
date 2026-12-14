"""The app with no dataset open: how a fresh desktop session starts.

A copy running on the user's own computer (the desktop app, ``pip install``'s
``scanpath-studio``) opens on **Open your recordings** rather than on an
example: its users came with data of their own. A hosted copy keeps opening
the default dataset, which is what a visitor came to look at. A link, or a
session the recovery cache restores, opens what it names either way.

While no dataset is open the selection is `NO_DATASET_CHOICE`. The Scanpath
view keeps its page (the picker row, with the trial picker and its buttons
disabled, the Plot controls rail and the subtab bar) and draws the panel
where its figure stands;
Corpus Analysis keeps its dataset row and draws it where its charts stand;
Data Management's *Current dataset* says so. Leaving something with nothing to
go back to (cancelling the import, a load, the drawing canvas, or removing
the open dataset) lands here too, never on an example the user did not open.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import streamlit as st

from .constants import (
    DEMO_CHOICE,
    EXAMPLE_CHOICE,
    EXAMPLE_NAME,
    SAMPLE_DATA_NAME,
    VIEW_DATA,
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
    keeps its folder controls (`dataset_registry.local_filesystem_enabled`). A server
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
    from .dataset_registry import local_filesystem_enabled

    return persistence.server_bound_to_loopback() and local_filesystem_enabled()


#: How many of the user's own datasets the panel names before **All datasets**.
YOUR_DATASETS_SHOWN = 4


def _your_datasets() -> list[str]:
    """The user's own datasets (added, imported or drawn and saved), in the
    order they were added."""
    from .app import HIDDEN_DATASETS_KEY

    hidden = set(st.session_state.get(HIDDEN_DATASETS_KEY) or ())
    return [
        str(token)
        for token in st.session_state.get("_datasets") or {}
        if token not in hidden
    ]


def _open_dataset(token: str) -> None:
    """Open a dataset through the pre-widget seam (an ``on_click``)."""
    st.session_state["_pending_source_choice"] = token


def _open_sample_data() -> None:
    """Open the sample data, downloading it first if it isn't here yet."""
    st.session_state[SAMPLE_DOWNLOAD_ASKED_KEY] = True
    _open_dataset(DEMO_CHOICE)


def _open_all_datasets() -> None:
    """The Dataset library listing every dataset, with no search or kind
    filter left over from an earlier visit."""
    from . import app

    st.session_state[app.DATASET_KIND_FILTER_KEY] = []
    st.session_state[app.DATASET_SEARCH_KEY] = ""
    app.show_dataset_library()
    st.session_state["main_nav"] = VIEW_DATA


def _open_dataset_library() -> None:
    """The Dataset library: every dataset once the user has their own, else
    its public datasets where they are offered."""
    from . import app, dataset_registry

    if (
        not _your_datasets()
        and dataset_registry.public_datasets_enabled()
        and dataset_registry.public_dataset_registry()
    ):
        app.open_public_dataset_library()
        return
    _open_all_datasets()


def _render_your_datasets(host: DeltaGenerator, tokens: list[str]) -> None:
    """**Your datasets**: the first few of the user's own, one click each to
    open, then **All datasets** for the rest."""
    from . import dataset_registry

    row = host.container(horizontal=True, vertical_alignment="center", gap="xsmall")
    row.caption("Your datasets:", width="content")
    stored = st.session_state.get("_datasets") or {}
    for index, token in enumerate(tokens[:YOUR_DATASETS_SHOWN]):
        drawn = bool((stored.get(token) or {}).get("authoring"))
        row.button(
            dataset_registry.dataset_display_name(token),
            icon=ICONS["author" if drawn else "private"],
            key=f"open_recordings_yours_{index}",
            on_click=_open_dataset,
            args=(token,),
        )
    if len(tokens) > YOUR_DATASETS_SHOWN:
        row.button(
            "All datasets",
            icon=ICONS["datasets"],
            key="open_recordings_all_datasets",
            on_click=_open_all_datasets,
            help="Every dataset, in the Dataset library.",
        )


#: How wide the panel's text runs, in pixels, inside the figure's frame.
PANEL_WIDTH = 760


def render_open_recordings(host: DeltaGenerator) -> None:
    """**Open your recordings**: what the Scanpath view's figure area and
    Corpus Analysis' chart area hold while no dataset is open. Import and
    drawing lead; the user's own datasets, when there are any, and then the
    bundled datasets and the Dataset library sit on quiet lines under them.
    ``host`` is the frame; the panel draws no border of its own."""
    from . import app, dataset_registry
    from .wizard import enter_add_data_wizard

    with host.container(key="open_recordings_panel", width=PANEL_WIDTH):
        st.markdown(f"### {ICONS['upload']} Open your recordings")
        # Only a copy on the user's own computer keeps the files there; a
        # server forced to open empty (`OPEN_EMPTY_ENV`) receives them.
        local = (
            " The files stay on this computer."
            if dataset_registry.local_filesystem_enabled()
            else ""
        )
        st.markdown(
            "Import fixations, interest areas (word boxes) and raw gaze "
            f"samples from any eye tracker.{local}"
        )
        actions = st.container(horizontal=True, gap="small")
        actions.button(
            "Import files",
            icon=ICONS["upload"],
            key="open_recordings_import",
            type="primary",
            on_click=enter_add_data_wizard,
            help="Add your fixations, interest areas and raw gaze tables, map "
            "their columns and set up the screen.",
        )
        actions.button(
            "Draw a scanpath",
            icon=ICONS["author"],
            key="open_recordings_draw",
            on_click=app.enter_manual_dataset,
            help="Write a text and place its fixations by hand.",
        )
        if yours := _your_datasets():
            _render_your_datasets(st.container(), yours)
        others = st.container(
            horizontal=True, vertical_alignment="center", gap="xsmall"
        )
        others.caption("Or look around first:", width="content")
        others.button(
            EXAMPLE_NAME,
            icon=ICONS["demo"],
            key="open_recordings_example",
            on_click=_open_dataset,
            args=(EXAMPLE_CHOICE,),
            help="Six made-up readers, built into the app.",
        )
        others.button(
            SAMPLE_DATA_NAME,
            icon=ICONS["demo"],
            key="open_recordings_sample",
            on_click=_open_sample_data,
            help="24 recorded readings by two readers, with raw gaze. Downloads "
            "once (about 7 MB) the first time.",
        )
        others.button(
            "Dataset library",
            icon=ICONS["datasets"],
            key="open_recordings_library",
            on_click=_open_dataset_library,
            help="Every dataset, yours and the public eye-tracking-while-reading "
            "corpora."
            if yours
            else "Public eye-tracking-while-reading corpora.",
        )


def render_no_dataset_note(host: DeltaGenerator) -> None:
    """Data Management's *Current dataset* while no dataset is open."""
    with host.container(border=True, key="no_dataset_note"):
        st.markdown("#### No dataset open")
        st.markdown(
            f"Add one with {ICONS['add']} **Add dataset**, or open one from "
            "**Dataset library**."
        )
