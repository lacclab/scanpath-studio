"""Local, single-user session persistence for Scanpath Studio.

The hosted app deliberately does not persist anything: there is no user identity
there, so a process-wide cache could expose one visitor's data to another.  A
session served on loopback only (the desktop app, a launch bound to
``127.0.0.1``) stores uploaded datasets as Parquet plus a small JSON manifest and
restores them on the next browser or process session. Which of the two a server
is comes from its own bind address, never from the browser — see
:func:`persistence_enabled`.

Storing a researcher's tables on their disk is invisible by nature, so the cache
is also *inspectable*: :func:`cache_status` reports what is stored, where, how
big it is and when it was written without importing Streamlit, and it backs the
in-app 🗂️ Data → *Dataset library* tab
(``app._render_saved_here_section``), the ``scanpath-studio cache`` CLI
subcommand and ``api.cache_status``. The stored files are deleted from outside
the app — ``scanpath-studio cache --clear`` / ``api.clear_cache``, both
:func:`clear_local_state`. Saving is paused for a session by the crash-loop
breaker and when a manifest exists but cannot be read (:func:`persistence_paused`,
:func:`cache_failure`); opting out is a launch choice
(``run --no-persist`` / ``SCANPATH_STUDIO_PERSIST=0``).

Each stored dataset restores on its own. One whose files are missing or
unreadable is held back (:func:`failed_datasets`) — the others, the settings,
the annotations and the metadata tables restore regardless — and its manifest
entry and files are written back unchanged by every save until the user retries
it (:func:`retry_failed_datasets`) or removes it (:func:`discard_failed_dataset`).

A save is all or nothing. The manifest is the only file it replaces:
a dataset whose frames changed, and metadata tables that changed, are written
to files of their own under fresh names, and the manifest that names them is
swapped in last. Until that swap the previous manifest names only the previous
files, untouched, so a save that fails part-way — a full disk, a killed
process — leaves the whole previous session, never some of each. Files no
manifest names any more are removed after the swap (:func:`_remove_unreferenced`).
"""

from __future__ import annotations

import contextlib
import hashlib
import ipaddress
import json
import logging
import math
import os
import re
import secrets
import sys
import threading
import time
from collections.abc import (
    Callable,
    Collection,
    Generator,
    Iterable,
    Mapping,
    MutableMapping,
)
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple, cast
from urllib.parse import urlparse

import pandas as pd

import scanpath_studio.dataio.annotations as annotations_mod

from ..shared import atomic_write, progress
from ..shared.constants import (
    BUILTIN_SHOWN_NAMES,
    DATASET_ALIASES_KEY,
    DATASET_COUNTS_STORE_KEY,
    DATASET_DESCRIPTIONS_KEY,
    DATASET_NAME_MAX_CHARS,
    DATASET_SETUP_OVERRIDES_KEY,
    DATASET_STIMULUS_IMAGES_KEY,
    DEMO_CHOICE,
    DOWNLOAD_DIR_KEY,
    GUIDE_RETURN_KEY,
    HEBREW_SAMPLE_CHOICE,
    MANUAL_SAMPLE_CHOICE,
    NO_DATASET_CHOICE,
    ONESTOP_CHOICE,
    RAW_GAZE_SEEDED_FOR_KEY,
    RAW_GAZE_SNAP_RESTORE_KEY,
    SETUP_OVERRIDE_FOR_KEY,
    SETUP_OVERRIDE_RESTORE_KEY,
    SETUP_OVERRIDE_SESSION_KEYS,
    SYNTHETIC_CHOICE,
    env_switch,
)
from ..shared.documents import (
    DocumentError,
    DocumentFormat,
    decode,
    envelope,
    loads,
    version_of,
)
from ..shared.file_lock import file_lock
from ..shared.link_names import RENAMED_COLUMNS, renamed
from ..shared.session_keys import (
    COLUMN_MAPPING_PREFIX,
    COMPARE_B_FILTER_STATE_KEYS,
    COMPARE_EXTRA_FILTER_STATE_KEYS,
    COMPARE_EXTRA_FIX_RANGES,
    COMPARE_EXTRA_STATE_KEYS,
    COMPARE_IDENTITY_STATE_KEY,
    COMPARE_SOURCE_STATE_KEY,
    DESIGN_PRESETS,
    EMPTY_VIEW_SEEDED_KEY,
    EXPORT_FIGURE_DPI,
    EXPORT_FIGURE_WIDTH,
    EXPORT_FIGURE_WIDTH_UNIT,
    MULTI_N_COLS,
    MULTI_SHOW_SELECTED,
    ORIGINAL_SCREEN_SHOWN,
    PENDING_COMPARE_STATE_KEY,
    PLOT_CONFIG_STATE_KEYS,
    SELECTION_STATE_KEYS,
    SINGLE_COMPARE_FIX_RANGE,
    SINGLE_COMPARE_LAYOUT,
    SINGLE_COMPARE_SCREEN_ID,
    SINGLE_COMPARE_STIMULUS,
    SINGLE_COMPARE_TOGGLE,
    SINGLE_DATA_PANEL,
    SINGLE_FIX_RANGE,
    SINGLE_PLAYBACK_SPEED,
    SINGLE_SCREEN_ID,
    SINGLE_SHOW_CHIPS,
    SINGLE_TRIAL_CHOSEN,
    TRIAL_SUMMARY_FIELDS,
    compare_state_keys,
    rename_legacy_keys,
)
from . import dataset_credit
from .corpora import CORPORA, PUBLIC_DATASET_NAMES, RESERVED_SOURCE_NAMES
from .data_fields import TableKind
from .dataset_identity import DATASET_IDS_KEY, dataset_share_id, forget_dataset_identity
from .item_annotations import (
    FIXATIONS,
    KINDS,
    WORDS,
    annotated_trials,
    item_table,
    settle_marks,
    trial_rows,
)
from .source_tables import (
    KEPT_UPLOAD_KEY,
    KeptTable,
    KeptUpload,
    kept_upload,
    save_files,
    table_from_record,
    table_record,
)

if TYPE_CHECKING:
    from contextlib import AbstractContextManager

    from .annotations import Entry, Key

SCHEMA_VERSION = 1
#: Its refusals are spliced into "…couldn't be read: <reason>" (`_failure_reason`).
RECOVERY_CACHE = DocumentFormat(
    name="saved work",
    version=SCHEMA_VERSION,
    not_this="its index file (manifest.json) is not one Scanpath Studio wrote",
)

#: The default cache folder's name. Versioned by :data:`SCHEMA_VERSION` rather
#: than by the app's version, and derived from it so the two cannot drift: the
#: "v1" a user sees in the path is the *cache format's* version, so it stays put
#: across app releases, and a format change starts a new folder beside this one
#: instead of overwriting a session the new code could not read.
CACHE_DIR_NAME = f"session-v{SCHEMA_VERSION}"
PERSIST_ENV_VAR = "SCANPATH_STUDIO_PERSIST"
STATE_DIR_ENV_VAR = "SCANPATH_STUDIO_STATE_DIR"
_RESTORED_KEY = "_local_persistence_restored"
_RESTORED_PAYLOAD_KEY = "_local_persistence_restored_payload"
_PAUSED_KEY = "_local_persistence_paused"
#: The saved settings an open link kept out of this session, which its saves
#: write back: ``{"saved": {key: value}, "opened": {key: value} | None}``, where
#: ``opened`` is what the session held for each once the link had opened.
_HELD_SETTINGS_KEY = "_local_persistence_held_settings"
_ANNOTATION_BASE_KEY = "_local_annotation_base"
_MANIFEST_BASE_KEY = "_local_persistence_manifest_base"
_MANIFEST_REVISION_KEY = "_local_persistence_manifest_revision"
SAVE_CONFLICT_KEY = "_local_persistence_save_conflict"
SAVE_FAILED_KEY = "_local_persistence_save_failed"
_LAST_FINGERPRINT_KEY = "_local_persistence_fingerprint"
_LAST_DATASET_IDENTITY_KEY = "_local_persistence_dataset_identity"
_LAST_DATASET_ENTRIES_KEY = "_local_persistence_dataset_entries"
#: The crash-loop breaker. Each session that applies the cache writes its own
#: marker beside the manifest (this name, then a token) just before, and
#: removes it once a run that applied it reaches `save_local_state` (the
#: epilogue, i.e. the run rendered). A marker counts against the next session
#: only when its session broke (`_marker_broke`); one whose session is still
#: opening is another tab at work — see `restore_local_state`.
RESTORE_MARKER_NAME = "restore-in-progress"
#: How long a session's first run with the cache may take before its marker
#: counts as a hang rather than a slow open. A first run slower than this (a
#: huge corpus on a slow disk) makes a tab opened meanwhile skip the cache.
_RESTORE_RUN_TIMEOUT_S = 600.0
_RESTORE_PENDING_KEY = "_local_persistence_restore_pending"
_RESTORE_SKIPPED_KEY = "_local_persistence_restore_skipped"
#: Stored datasets this session could not read back, ``{name: {"entry": the
#: manifest entry, verbatim, "reason": why}}``. Each dataset restores on its own:
#: one with a missing or unreadable file stays out of the session, and its entry
#: and files stay in the cache — every save writes the entry back unchanged —
#: until the user retries it or removes it (:func:`retry_failed_datasets`,
#: :func:`discard_failed_dataset`).
_FAILED_DATASETS_KEY = "_local_persistence_failed_datasets"
#: Why the manifest itself could not be read, when it could not. A cache that
#: exists but cannot be read pauses saving, so this session cannot replace it;
#: an absent or cleared cache saves normally.
_CACHE_FAILURE_KEY = "_local_persistence_cache_failure"
#: The metadata tables' file, when the manifest points at it and it would not
#: read: ``{"pointer": …, "reason": …}``. Held back like a dataset —
#: every save keeps the pointer and leaves the file as it is — until
#: :func:`retry_failed_metadata` reads it or :func:`discard_failed_metadata`
#: removes it.
_FAILED_METADATA_KEY = "_local_persistence_failed_metadata"
_FRAME_KEYS = ("words", "fixations", "raw_gaze")
#: The payload keys that are not metadata: the frames, and the copy of the
#: files the dataset was added from, each written to its own Parquet files.
_TABLE_KEYS = (*_FRAME_KEYS, KEPT_UPLOAD_KEY)
#: Frames a dataset often lacks, written only when they hold rows; a missing
#: one restores as an empty frame (:func:`_read_dataset`).
_OPTIONAL_FRAME_KEYS = ("raw_gaze",)
#: The attached metadata tables live beside the manifest, not in it, and are
#: rewritten only when their content changes: the manifest is rewritten on
#: every durable settings change (a layer toggle, a trial switch), and a trial
#: table can run to tens of thousands of rows. Each write is a new
#: ``metadata-<token>.json`` that the manifest's pointer names; this fixed name
#: is the one older caches used, and a pointer to it still reads.
METADATA_FILE = "metadata.json"
_LAST_METADATA_SIGNATURE_KEY = "_local_persistence_metadata_signature"
#: The manifest pointer written with that file, reused while nothing changed
#: (it lists every dataset's tables, which the signature does not).
_LAST_METADATA_POINTER_KEY = "_local_persistence_metadata_pointer"
#: The cache files the manifest this session last wrote or restored names, as
#: paths relative to the cache folder. What the next save's manifest no longer
#: names is this session's to remove at once (see `_remove_unreferenced`).
_LAST_REFERENCED_KEY = "_local_persistence_referenced"
#: The files this module writes, and so may remove: a dataset's frames — a
#: random token per write (an older cache's are named by a slug of the dataset
#: name) — and the copy of the files it was added from, by the copy's own
#: token (`_write_kept`); and the metadata sidecar, ``metadata-<token>.json``
#: (an older cache's is ``metadata.json``). A version that knows nothing of the
#: copy names only the frames, so it removes the copy and keeps the dataset.
_FRAME_FILE_RE = re.compile(r"^[0-9a-f]+-(?:words|fixations|raw_gaze)\.parquet$")
#: The tokens of copies `_write_kept` could not write, so it does not try again
#: for this process; the dataset is saved without its copy.
_UNSAVED_COPIES: set[str] = set()
_METADATA_FILE_RE = re.compile(r"^metadata(?:-[0-9a-f]+)?\.json$")
#: An unnamed file this session did not retire itself is removed only by the
#: session's first save — a pass at startup, not one per save, since a file
#: another tab or process sharing the folder still names would otherwise be
#: swept from under it on every save, and re-encoded by it on every next one —
#: and only once it is this old, in seconds: a younger one may be another
#: process's save not yet swapped in. Anything older is an interrupted save's
#: leftover, or a manifest's that has since been replaced.
_STALE_AFTER_S = 600.0
_SWEPT_KEY = "_local_persistence_swept"
_STATE_LOCK = threading.RLock()
_CACHE_LOCK_FILE = ".scanpath-recovery.lock"
_LOGGER = logging.getLogger(__name__)
#: A Streamlit session state, or a plain dict standing in for one.
_Session = MutableMapping[Any, Any]
_SESSION_KEYS = frozenset(PLOT_CONFIG_STATE_KEYS) | {
    "data_source_choice",
    "main_nav",
    "single_select_trial_mode",
    "single_trial_id",
    "single_participant",
    "single_slider",
    "single_animate",
    "wizard_filter_fields",
    "_composite_trial_columns",
    # The saved design library. It is the user's own work, not a setting
    # derived from a dataset, so it belongs in the cache for the same reason
    # annotations do: closing the app must not be how you lose it.
    DESIGN_PRESETS,
    # Compare mode and the replay speed, beside `single_animate`: a restart
    # keeps Compare, its layout, whose stimulus an overlay draws, and each
    # scanpath's styling, as it keeps Animate.
    SINGLE_COMPARE_TOGGLE,
    SINGLE_COMPARE_LAYOUT,
    SINGLE_COMPARE_STIMULUS,
    SINGLE_PLAYBACK_SPEED,
    # Scanpath B itself — its dataset and its trial, as A's `single_trial_id`
    # is kept: a refresh in Compare must not swap B for the first candidate.
    COMPARE_SOURCE_STATE_KEY,
    COMPARE_IDENTITY_STATE_KEY,
    # …and the screen each one shows, on a trial recorded over several screens.
    # A screen the restored trial does not have falls back to its first.
    SINGLE_SCREEN_ID,
    SINGLE_COMPARE_SCREEN_ID,
    ORIGINAL_SCREEN_SHOWN,
    # Scanpaths C and D: how many, and each one's dataset, trial and screen.
    *COMPARE_EXTRA_STATE_KEYS,
    *compare_state_keys(0),
    *compare_state_keys(1),
    *compare_state_keys(2),
    *compare_state_keys(3),
    # B's, C's and D's fixation and saccade filters, kept as A's `global_*`
    # ones are.
    *COMPARE_B_FILTER_STATE_KEYS,
    *COMPARE_EXTRA_FILTER_STATE_KEYS,
    # The figure's print width and resolution, kept like the rest of the figure.
    EXPORT_FIGURE_WIDTH,
    EXPORT_FIGURE_WIDTH_UNIT,
    EXPORT_FIGURE_DPI,
    # View preferences a link carries: whether the trial summary shows above
    # the plot and its fields, the data panel beside it, the Comparisons
    # grid's columns and its selected trial, "keep this fixation range across
    # trials", and the eye a binocular recording is read with.
    SINGLE_SHOW_CHIPS,
    TRIAL_SUMMARY_FIELDS,
    SINGLE_DATA_PANEL,
    MULTI_N_COLS,
    MULTI_SHOW_SELECTED,
    "single_fix_range_all_trials",
    "single_eye",
    # The descriptions the user wrote: their own words, like the design
    # library. A plain session key so editing one never touches the stored
    # frames (see `constants.DATASET_DESCRIPTIONS_KEY`).
    DATASET_ALIASES_KEY,
    DATASET_IDS_KEY,
    DATASET_DESCRIPTIONS_KEY,
    dataset_credit.STORE_KEY,
    # Each dataset's stimulus-image folder and pattern, kept the same way and
    # for the same reason. A local path in a local cache.
    DATASET_STIMULUS_IMAGES_KEY,
    # Which dataset the raw-gaze layer's default was last decided for, and
    # what it overwrote. Without them a relaunch onto a raw-gaze-only dataset
    # decides again and turns back on a layer the user switched off.
    RAW_GAZE_SEEDED_FOR_KEY,
    RAW_GAZE_SNAP_RESTORE_KEY,
    # The same for the dataset's declared font (`app.seed_canvas_state`): a
    # relaunch must not snap a font the user changed back to the corpus'.
    "_font_seeded_for",
    "_font_snap_restore",
    "_font_snap_values",
    # What the empty Scanpath view seeded: restored with the settings it
    # describes, so the first dataset after a relaunch still seeds them anew.
    EMPTY_VIEW_SEEDED_KEY,
    # The folder the user chose for corpus downloads. A preference, like the
    # design library: a restart must not send the next download back to the
    # default folder.
    DOWNLOAD_DIR_KEY,
    # The recording setup the user saved for a built-in or public dataset, and
    # which one the `global_*` keys hold now with what they held before — all
    # three, or a relaunch would stash the override as the "before" it restores.
    DATASET_SETUP_OVERRIDES_KEY,
    SETUP_OVERRIDE_FOR_KEY,
    SETUP_OVERRIDE_RESTORE_KEY,
}
_FIXATION_WINDOW = (
    "The fixation window belongs to the reading it was drawn on. A settings "
    "file restores it only once its reading is found in the open data "
    "(url_state._restore_selection); the cache would put it on whatever "
    "reading opens first, where the slider clamps it and silently hides "
    "fixations."
)
_PICKED = (
    "The fixations and words picked in the figure belong to the reading they "
    "were picked in, as the fixation window does."
)
#: Keys a link or a settings file restores that the cache leaves out, each with
#: the reason. Any other such key must be in `_SESSION_KEYS`:
#: `tests/test_saved_state_contract.py` fails on one that is in neither.
NOT_CACHED: dict[str, str] = {
    "global_word_hover_measure": (
        "Superseded by global_word_hover_fields, which the cache keeps: the app "
        "draws word hover from that list."
    ),
    PENDING_COMPARE_STATE_KEY: (
        "A one-shot handoff that B's picker resolves on the next run; the cache "
        "keeps what it resolves to, B's dataset and identity."
    ),
    SINGLE_TRIAL_CHOSEN: (
        "A one-shot handoff that the trial picker resolves; the cache keeps the "
        "reading it resolves to (single_trial_id)."
    ),
    **dict.fromkeys(SELECTION_STATE_KEYS.values(), _PICKED),
    SINGLE_FIX_RANGE: _FIXATION_WINDOW,
    "single_fix_range_user_set": _FIXATION_WINDOW,
    SINGLE_COMPARE_FIX_RANGE: _FIXATION_WINDOW,
    "single_compare_fix_range_user_set": _FIXATION_WINDOW,
    **{key: _FIXATION_WINDOW for key in COMPARE_EXTRA_FIX_RANGES.values()},
    **{
        f"{key}_user_set": _FIXATION_WINDOW for key in COMPARE_EXTRA_FIX_RANGES.values()
    },
}
#: The durable session keys that hold the user's work rather than a tab's
#: view: two sessions sharing the cache must not overwrite each other's copy
#: of them, so another session's change to one makes a save a conflict, as a
#: changed dataset does (:func:`_manifest_base`). Every other durable key —
#: the page, the trial on screen, the view and plot settings, the wizard's
#: mapping — is the saving tab's own, and the last save wins it.
_SHARED_SESSION_KEYS = frozenset(
    {
        DESIGN_PRESETS,
        DATASET_ALIASES_KEY,
        DATASET_IDS_KEY,
        DATASET_DESCRIPTIONS_KEY,
        dataset_credit.STORE_KEY,
        DATASET_STIMULUS_IMAGES_KEY,
        DATASET_SETUP_OVERRIDES_KEY,
    }
)


def is_loopback_url(url: str = "") -> bool:
    """Return whether ``url`` is addressed to this machine's loopback interface."""
    host = (urlparse(str(url or "")).hostname or "").lower()
    return host in {"localhost", "127.0.0.1", "::1"}


def _is_loopback_host(host: str) -> bool:
    name = str(host or "").strip().strip("[]").lower()
    if name == "localhost":
        return True
    try:
        return ipaddress.ip_address(name).is_loopback
    except ValueError:
        return False


def server_bound_to_loopback() -> bool:
    """Whether the running Streamlit server listens on a loopback address only.

    This is the server's *own* configuration (``server.address``), which is what a
    locality decision has to rest on. The page URL is not: Streamlit copies
    ``st.context.url`` from the browser's own message, so any client can claim to
    be at ``http://localhost/``. Unset — Streamlit's default, which listens on
    every interface — is not loopback. Imports Streamlit lazily so the cache CLI
    and API stay Streamlit-free.
    """
    try:
        import streamlit as st

        address = st.get_option("server.address")
    except Exception:
        return False
    return _is_loopback_host(address or "")


def persistence_enabled(
    url: str = "", environ: Mapping[str, Any] | None = None
) -> bool:
    """Return whether disk persistence is safe for this process.

    ``SCANPATH_STUDIO_PERSIST=1`` explicitly enables it and ``=0`` disables it.
    Without an override, inside a Streamlit server it is enabled only when that
    server listens on loopback alone (:func:`server_bound_to_loopback`) — the
    desktop app and ``scanpath-studio run`` bind ``127.0.0.1``; a bare
    ``streamlit run``, which listens on every interface, does not persist unless
    opted in.

    Inside a server, ``url`` is never consulted: the app passes
    ``st.context.url``, which Streamlit copies from the browser's own message,
    so any machine that could reach the port could claim to be at
    ``http://localhost/`` and have the owner's cached datasets restored into its
    session. The URL is consulted only **outside** a Streamlit server (the
    ``cache`` CLI, the API, tests), where no browser supplies it and the caller
    is describing where the app would be served.
    """
    env = os.environ if environ is None else environ
    if (override := env_switch(PERSIST_ENV_VAR, env)) is not None:
        return override
    # A running server has already imported Streamlit. Scripts building a
    # link can check their local cache without starting the UI dependency.
    if "streamlit" not in sys.modules:
        return is_loopback_url(url)
    try:
        from streamlit import runtime

        serving = runtime.exists()
    except Exception:  # pragma: no cover - streamlit is a hard dependency
        serving = False
    return server_bound_to_loopback() if serving else is_loopback_url(url)


def state_directory(environ: Mapping[str, Any] | None = None) -> Path:
    env = os.environ if environ is None else environ
    configured = str(env.get(STATE_DIR_ENV_VAR, "")).strip()
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".cache" / "scanpath-studio" / CACHE_DIR_NAME


def _json_safe(value: object) -> object:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]
    item = getattr(value, "item", None)
    if callable(item):
        try:
            return _json_safe(item())
        except (TypeError, ValueError):
            pass
    return str(value)


def _metadata_signature(session: MutableMapping[str, Any]) -> list[Any]:
    """The attached metadata tables' content fingerprint.

    Imported here rather than at module level: `metadata` pulls in `data`, and
    with it Streamlit, which :func:`cache_status` (the CLI's `cache` subcommand)
    promises not to import.
    """
    from . import metadata as metadata_mod

    return metadata_mod.store_signature(session)


def _dataset_identity(session: MutableMapping[str, Any]) -> list[Any]:
    """Cheap session identity for datasets whose frames are immutable objects.

    A stored table has an assigned revision. For an unnamed table, compare
    contents so a replacement of the same shape cannot inherit its identity
    when Python recycles memory. Only the local comparison uses this key.
    """
    from .data import frame_fingerprint

    datasets = []
    for name, payload in sorted(dict(session.get("_datasets", {})).items()):
        frames = []
        for frame_key in _FRAME_KEYS:
            frame = payload.get(frame_key)
            if isinstance(frame, pd.DataFrame):
                frames.append(
                    (frame_key, repr(frame_fingerprint(frame)), tuple(frame.shape))
                )
            else:
                frames.append((frame_key, None, None))
        if (kept := kept_upload(payload)) is not None:
            # By its files' tokens, never their bytes: a copy restored from the
            # cache is not read to save it again.
            frames.append((KEPT_UPLOAD_KEY, kept.signature(), None))
        metadata = {
            k: _json_safe(v) for k, v in payload.items() if k not in _TABLE_KEYS
        }
        datasets.append((str(name), frames, metadata))
    return datasets


def _durable_settings(session: MutableMapping[str, Any]) -> dict[str, Any]:
    """The viewer's own settings, as they were before a guide that is open.

    No dataset open (`NO_DATASET_CHOICE`) is saved as no selection: the next
    session decides afresh what to open (`app._healed_choice`), so the cache
    never names a selection that is not a dataset.
    """
    values = {
        key: _json_safe(value)
        for key, value in session.items()
        if key in _SESSION_KEYS or str(key).startswith(COLUMN_MAPPING_PREFIX)
    }
    for key, original in session.get(GUIDE_RETURN_KEY, {}).items():
        if key in _SESSION_KEYS:
            values[key] = _json_safe(original)
    values.update(session.get(_HELD_SETTINGS_KEY, {}).get("saved", {}))
    if values.get("data_source_choice") == NO_DATASET_CHOICE:
        del values["data_source_choice"]
    return values


def _release_changed_settings(session: _Session) -> None:
    """Stop writing back the held settings the user has changed since the link
    opened: from then on their new value is the one to save."""
    held = session.get(_HELD_SETTINGS_KEY)
    if not held:
        return
    now = {
        key: _json_safe(session[key]) if key in session else None
        for key in held["saved"]
    }
    opened = held["opened"]
    if opened is None:
        session[_HELD_SETTINGS_KEY] = {**held, "opened": now}
        return
    kept = {key: v for key, v in held["saved"].items() if now[key] == opened[key]}
    session[_HELD_SETTINGS_KEY] = {"saved": kept, "opened": opened}


def _state_fingerprint(
    session: MutableMapping[str, Any], metadata_signature: list[Any] | None = None
) -> str:
    """Cheap rerun fingerprint over datasets plus durable UI state."""
    if metadata_signature is None:
        metadata_signature = _metadata_signature(session)
    datasets = _dataset_identity(session)
    values = _durable_settings(session)
    # Annotations: the live store by content, every other dataset's by revision.
    annotations = annotations_mod.store_signature(session)
    encoded = json.dumps(
        [
            datasets,
            values,
            annotations,
            metadata_signature,
            sorted(_failed(session)),
            # Resolving held-back metadata tables changes what the manifest
            # says, so it is a change worth saving.
            failed_metadata(session),
            # So is a dataset counted for the first time: the library keeps
            # its row after a restart without counting it again.
            _json_safe(session.get(DATASET_COUNTS_STORE_KEY)),
        ],
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _atomic_parquet(frame: pd.DataFrame, destination: Path) -> None:
    """Write one frame without exposing a partial Parquet file to readers."""
    atomic_write.replace_file(
        destination,
        lambda temporary: frame.to_parquet(temporary, index=False),
        durable=True,
        private=True,
    )


def _atomic_text(source: str, destination: Path) -> None:
    """Replace a UTF-8 text file without exposing a partial one to readers."""
    atomic_write.write_text(destination, source, durable=True, private=True)


def _new_token() -> str:
    """A fresh name for one write's files: never one a manifest names."""
    return secrets.token_hex(8)


def _write_dataset(
    payload: dict[str, Any], frames_dir: Path, written: list[Path]
) -> dict[str, Any]:
    """Write one dataset's frames under a fresh token; its manifest entry.

    Each path goes into ``written`` before its write, so a save that fails
    can remove what it left (see :func:`save_state`).

    A dataset without raw gaze writes no raw-gaze file: its entry names none,
    and :func:`_read_dataset` gives back the empty frame such a dataset
    carries. Words and fixations are always written, since an empty one can
    still hold the columns the app reads. The copy of the files the dataset
    was added from is written beside them (:func:`_write_kept`).
    """
    token = _new_token()
    metadata = {k: _json_safe(v) for k, v in payload.items() if k not in _TABLE_KEYS}
    frame_files = {}
    frame_rows = {}
    for frame_key in _FRAME_KEYS:
        frame = payload.get(frame_key)
        if not isinstance(frame, pd.DataFrame):
            frame = pd.DataFrame()
        if frame_key in _OPTIONAL_FRAME_KEYS and frame.empty:
            frame_rows[frame_key] = 0
            continue
        filename = f"{token}-{frame_key}.parquet"
        written.append(frames_dir / filename)
        _atomic_parquet(frame, frames_dir / filename)
        frame_files[frame_key] = f"datasets/{filename}"
        frame_rows[frame_key] = len(frame)
    # ``rows`` is reporting-only (cache_status / the in-app panel say how
    # much is stored without opening the Parquet files). The restore path
    # reads ``frames`` alone, so an older manifest without it still loads.
    entry = {"metadata": metadata, "frames": frame_files, "rows": frame_rows}
    kept = kept_upload(payload)
    if kept is not None and (sources := _write_kept(kept, frames_dir, written)):
        entry["sources"] = sources
    return entry


def _write_kept(
    kept: KeptUpload, frames_dir: Path, written: list[Path]
) -> dict[str, Any] | None:
    """Write a dataset's copy of the files it was added from; its manifest
    record (`_read_kept`).

    Each table's files go in one compressed Parquet file named by the table's
    token, which is drawn once when the files are kept: a file of that name
    already holds them and is not written again, so a dataset saved after a
    remap or a rename names the copy's files as they are. ``written`` gains
    only the files this call wrote. ``None`` when one cannot be written (a
    full disk, say): this call's files are removed, the dataset is saved
    without its copy, and later saves do not try again (`copy_unsaved`).
    """
    if copy_unsaved(kept):
        return None
    tables, mine = {}, []
    try:
        for kind, table in kept.tables.items():
            path = frames_dir / f"{table.token}-{kind}.parquet"
            if not path.is_file():
                atomic_write.replace_file(
                    path,
                    lambda temporary, t=table: save_files(t.packed(), temporary),
                    durable=True,
                    private=True,
                )
                mine.append(path)
            tables[str(kind)] = {
                "file": f"datasets/{path.name}",
                **table_record(table),
            }
    except Exception:  # any failure costs the copy, never the dataset
        _LOGGER.warning(
            "Could not save the files a dataset was added from", exc_info=True
        )
        for path in mine:
            _unlink_quietly(path)
        _UNSAVED_COPIES.update(table.token for table in kept.tables.values())
        return None
    written.extend(mine)
    return {"aggregate_char_boxes": kept.aggregate_char_boxes, "tables": tables}


def _settle_copies(
    session: MutableMapping[str, Any], root: Path, manifest: dict[str, Any]
) -> None:
    """Where each live dataset's copy of its files is read from, once this
    save's manifest is in place. A copy the manifest names is read from the
    cache's files rather than held in memory; one this save could not write
    (`copy_unsaved`) is held in memory again, read before the files it was
    read from are removed. The tables keep their tokens, so the copy is the
    same one and nothing is written again."""
    live = session.get("_datasets")
    if not isinstance(live, dict):
        return
    for name, payload in live.items():
        kept = kept_upload(payload) if isinstance(payload, dict) else None
        if kept is None:
            continue
        entry = manifest["datasets"].get(name) or {}
        records = (entry.get("sources") or {}).get("tables") or {}
        tables = {
            kind: _settled(table, records.get(str(kind)), root)
            for kind, table in kept.tables.items()
        }
        if any(tables[kind] is not table for kind, table in kept.tables.items()):
            payload[KEPT_UPLOAD_KEY] = KeptUpload(tables, kept.aggregate_char_boxes)


def _settled(table: KeptTable, record: object, root: Path) -> KeptTable:
    """``table`` read from the cache file its manifest ``record`` names, or
    held in memory once the cache could not save it; else itself."""
    if table.token in _UNSAVED_COPIES:
        if table.files is None and table.path is not None and table.path.is_file():
            return replace(table, files=table.packed(), path=None)
        return table
    if (
        table.files is not None
        and isinstance(record, dict)
        and record.get("token") == table.token
    ):
        return table.on_disk(_frame_path(root, record["file"]))
    return table


def copy_unsaved(kept: KeptUpload) -> bool:
    """Whether the recovery cache could not save this copy of a dataset's
    files, so it lasts only as long as the session."""
    return any(table.token in _UNSAVED_COPIES for table in kept.tables.values())


def _manifest_for(
    session: MutableMapping[str, Any],
    root: Path,
    dataset_identity: list[Any],
    written: list[Path],
    annotations: dict[str, Any],
) -> dict[str, Any]:
    """The manifest this save writes, with the frames of every changed dataset
    written beside it under new names (``written`` lists them), and
    ``annotations`` — `{"datasets": {name: [records]}}`, each dataset's own.

    A dataset reuses its last entry — no Parquet is written — when its
    identity is the one that entry was written for and the files it names are
    still there; any other is written afresh. Per dataset, so adding one never
    rewrites the others. The existence check is a ``stat`` per frame: another
    session sharing the folder may have removed them since.
    """
    cached_entries = session.get(_LAST_DATASET_ENTRIES_KEY)
    last_entries = cached_entries if isinstance(cached_entries, dict) else {}
    last_identity = {
        item[0]: item for item in session.get(_LAST_DATASET_IDENTITY_KEY) or ()
    }
    identity = {item[0]: item for item in dataset_identity}
    frames_dir = root / "datasets"
    frames_dir.mkdir(parents=True, exist_ok=True)
    datasets = {}
    for name, payload in dict(session.get("_datasets", {})).items():
        name = str(name)
        entry = last_entries.get(name)
        if (
            isinstance(entry, dict)
            and name in last_identity
            and last_identity[name] == identity.get(name)
            and _entry_files_present(root, entry)
        ):
            if not entry.get("rows") and isinstance(payload, dict):
                # An older manifest's entries carry no ``rows``, and restoring
                # seeds these entries verbatim — so without this backfill a
                # reused entry would stay row-less forever and the panel would
                # read "1 dataset · 0 rows · 812 MB". Reuse means the live
                # frames ARE the ones on disk, so counting them is accurate
                # and free (len is O(1)).
                entry = {
                    **entry,
                    "rows": {
                        frame_key: len(payload[frame_key])
                        for frame_key in _FRAME_KEYS
                        if isinstance(payload.get(frame_key), pd.DataFrame)
                    },
                }
            datasets[name] = entry
            continue
        datasets[name] = _write_dataset(payload, frames_dir, written)

    # A stored dataset this session could not read goes back exactly as it was
    # found — entry and files untouched — so a save never costs the cache a
    # dataset it merely failed to open. A dataset of the same name added since
    # is the user's newer work and takes the name (see `save_state`).
    for name, record in _failed(session).items():
        datasets.setdefault(name, record["entry"])

    values = _durable_settings(session)
    if values.get(COMPARE_SOURCE_STATE_KEY) == "This dataset":
        # A literal upload ID. Older manifests used this text for A's source.
        values[COMPARE_SOURCE_STATE_KEY] = {"dataset": "This dataset"}
    body = {"datasets": datasets, "session": values, "annotations": annotations}
    if values.get(DESIGN_PRESETS):
        from ..figures.presets import DESIGNS_FILE_SCHEMA

        body["designs_schema"] = DESIGNS_FILE_SCHEMA
    return envelope(RECOVERY_CACHE, body)


def _save_metadata(
    session: MutableMapping[str, Any],
    root: Path,
    signature: list[Any],
    written: list[Path],
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Write the attached tables to a new sidecar if they changed.

    Returns the manifest's pointer to them (``None`` when nothing is attached)
    and the bookkeeping to keep once a manifest naming it is in place —
    ``{key: value}``, ``None`` meaning "forget". The tables are `metadata`'s
    JSON payloads; the pointer is optional, so a manifest without it still
    restores, and the schema version does not move.

    A change is written to a new ``metadata-<token>.json`` (listed in
    ``written``), never over the file the current manifest names, and nothing
    is deleted here — the old file goes once the new manifest is in place.
    """
    from . import metadata as metadata_mod

    held = session.get(_FAILED_METADATA_KEY)
    if isinstance(held, dict):
        # The stored tables did not read back. Writing this session's
        # (often none) would replace or delete them, so the file and the
        # manifest's pointer stay as they are until a retry or a discard.
        pointer = held.get("pointer")
        return (dict(pointer) if isinstance(pointer, dict) else None), {}
    forget = {_LAST_METADATA_SIGNATURE_KEY: None, _LAST_METADATA_POINTER_KEY: None}
    if not signature:
        return None, forget
    pointer = session.get(_LAST_METADATA_POINTER_KEY)
    if (
        session.get(_LAST_METADATA_SIGNATURE_KEY) == signature
        and isinstance(pointer, dict)
        and not _metadata_file_problem(root, pointer)
    ):
        return pointer, {}
    # One entry per dataset, `{"datasets": {name: {grain: …}}}`.
    datasets = metadata_mod.dataset_payloads(session)
    if not datasets:
        return None, forget
    # No `sort_keys`: each row keeps its columns in the table's own order.
    encoded = json.dumps(_json_safe({"datasets": datasets}), ensure_ascii=False)
    name = f"metadata-{_new_token()}.json"
    written.append(root / name)
    _atomic_text(encoded, root / name)
    pointer = {
        "file": name,
        "tables": [
            f"{dataset}:{grain}"
            for dataset, tables in datasets.items()
            for grain in tables
        ],
    }
    return pointer, {
        _LAST_METADATA_SIGNATURE_KEY: signature,
        _LAST_METADATA_POINTER_KEY: pointer,
    }


class RecoveryConflictError(ValueError):
    """Publishing this tab's changes would overwrite newer saved work."""


class AnnotationConflictError(RecoveryConflictError):
    """Two sessions independently changed the same cached trial or screen."""


def _merge_saved_annotations(
    base: object, local: dict[str, Any], disk: dict[str, Any]
) -> dict[str, Any]:
    """Apply this session's annotation edits to the latest saved annotations."""
    if disk in (base, local):
        return local
    if local == base:
        return disk

    def entries(payload: object) -> dict[tuple[str | None, Key], Entry]:
        payload = payload if isinstance(payload, dict) else {}
        by_dataset = {
            **(payload.get("datasets") or {}),
            None: payload.get("unassigned", []),
        }
        return {
            (owner, key): value
            for owner, records in by_dataset.items()
            for key, value in annotations_mod.records_to_store(records).items()
        }

    before, edited, latest = map(entries, (base, local, disk))
    result = latest.copy()
    for key in before.keys() | edited.keys():
        mine, old, saved = edited.get(key), before.get(key), latest.get(key)
        if mine == old:
            continue
        if saved not in (old, mine):
            owner, reading = key
            raise AnnotationConflictError(
                f"Another session changed the annotation for {owner or 'unassigned dataset'}, "
                f"{' / '.join(reading)}. Your local changes are still open. Export them from "
                "Data Management → Annotations, then reopen the saved session and review the imported notes."
            )
        if mine is None:
            result.pop(key, None)
        else:
            result[key] = mine
    owners = {}
    for (owner, key), entry in result.items():
        owners.setdefault(owner, {})[key] = entry
    unassigned = owners.pop(None, {})
    merged = {
        "datasets": {
            owner: annotations_mod.store_to_records(store)
            for owner, store in owners.items()
        }
    }
    if unassigned:
        merged["unassigned"] = annotations_mod.store_to_records(unassigned)
    return merged


def _cache_file_lock(
    root: Path, *, reading: bool = False
) -> AbstractContextManager[None]:
    # A failed dataset or metadata sidecar can outlive its directory.
    return (
        file_lock(root / _CACHE_LOCK_FILE, reading=reading)
        if root.is_dir()
        else contextlib.nullcontext()
    )


def _digest(snapshot: dict[str, Any]) -> str:
    encoded = json.dumps(snapshot, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()


def _manifest_revision(manifest: dict[str, Any]) -> str:
    """Identify one saved copy: everything in it but its annotations.

    What removing a held-back dataset's or metadata tables' files checks: any
    save since this session read the copy, by any session, may name them as
    readable, so only the very copy it read lets it delete them.
    """
    return _digest({k: v for k, v in manifest.items() if k != "annotations"})


def _manifest_base(manifest: dict[str, Any]) -> str:
    """Identify what a save may replace only from the copy it last read.

    That is the datasets, their metadata tables and the session keys that are
    the user's work about them (:data:`_SHARED_SESSION_KEYS`): another
    session's change to any of them makes this one's save a conflict.
    Annotations merge by trial instead. The rest of the session block — the
    page, the trial on screen, the view and plot settings — belongs to each
    tab, and the last tab to save wins it, as it does the dataset table's
    remembered counts.

    An empty shared value counts as an absent one: the app's ✕ Remove leaves
    an emptied table as ``{}`` and a script's removal drops it, and neither
    is a change to anyone's work.
    """
    snapshot = {
        key: value
        for key, value in manifest.items()
        if key not in ("annotations", "session", "dataset_counts")
    }
    session = manifest.get("session")
    snapshot["session"] = (
        {
            key: value
            for key, value in session.items()
            if key in _SHARED_SESSION_KEYS and value not in ({}, [], None)
        }
        if isinstance(session, dict)
        else session
    )
    return _digest(snapshot)


def _remember_saved_copy(session: _Session, manifest: dict[str, Any]) -> None:
    """Note the copy on disk this session has now read or written."""
    session[_MANIFEST_BASE_KEY] = _manifest_base(manifest)
    session[_MANIFEST_REVISION_KEY] = _manifest_revision(manifest)


def _check_saved_copy(
    session: _Session, root: Path, *, exact: bool = False
) -> dict[str, Any] | None:
    """Read under the cache lock, before writing or removing any files.

    A save needs the copy's :func:`_manifest_base` to be the one this session
    last read or wrote; ``exact`` (removing files) needs its
    :func:`_manifest_revision` to be.
    """
    try:
        disk = _as_mapping(
            json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        )
    except FileNotFoundError:
        disk = None
    except (OSError, ValueError) as exc:
        raise RecoveryConflictError(
            "This tab couldn't read the saved copy to check for changes. "
            "Your edits are still open. Keep this tab open until you've copied or exported them."
        ) from exc
    identify, key = (
        (_manifest_revision, _MANIFEST_REVISION_KEY)
        if exact
        else (_manifest_base, _MANIFEST_BASE_KEY)
    )
    if (identify(disk) if disk is not None else None) != session.get(key):
        raise RecoveryConflictError(
            "The saved work on this computer changed in another session. "
            "Your edits are still in this tab and haven't been saved. "
            "Copy or export them before closing or reloading. To download notes, open "
            "Data Management → Annotations."
        )
    return disk


def _can_discard_saved_files(session: _Session, root: Path) -> bool:
    try:
        _check_saved_copy(session, root, exact=True)
    except RecoveryConflictError as exc:
        session[SAVE_CONFLICT_KEY] = str(exc)
        return False
    return True


def save_state(session: MutableMapping[str, Any], root: Path) -> bool:
    """Save local datasets and durable session preferences, all or nothing.

    What changed is written to new files, and the manifest naming them
    replaces the old one in a single atomic rename — the save's only
    replacement. A failure before it leaves the old manifest and every file it
    names as they were (the new files are removed again), so the next launch
    restores the whole previous session; after it, the whole new one. Files no
    manifest names any longer are removed only once the new one is in place.

    Raises RecoveryConflictError if the saved copy changed since this session
    restored or saved it. Independent annotation edits merge by trial.
    """
    with _STATE_LOCK:
        failed = _failed(session)
        live_names = {str(name) for name in dict(session.get("_datasets", {}))}
        if failed.keys() & live_names:
            # Re-added under the same name: the new dataset is the one to keep.
            _set_failed(
                session, {k: v for k, v in failed.items() if k not in live_names}
            )
        metadata_signature = _metadata_signature(session)
        fingerprint = _state_fingerprint(session, metadata_signature)
        if session.get(_LAST_FINGERPRINT_KEY) == fingerprint:
            return False
        root.mkdir(parents=True, exist_ok=True)
        return _publish_state(session, root, metadata_signature, fingerprint)


def _publish_state(
    session: MutableMapping[str, Any],
    root: Path,
    metadata_signature: list[Any],
    fingerprint: str,
) -> bool:
    """Write and retire files while the same disk revision stays exclusively ours."""
    with file_lock(root / _CACHE_LOCK_FILE):
        disk = _check_saved_copy(session, root)
        # Merged before any file is written: a conflict must cost nothing,
        # since it recurs on every rerun until the user resolves it.
        local_annotations = annotations_mod.cache_payload(session)
        annotations = local_annotations
        if disk is not None:
            annotations = _merge_saved_annotations(
                session.get(_ANNOTATION_BASE_KEY, {"datasets": {}}),
                local_annotations,
                disk.get("annotations", {"datasets": {}}),
            )
        dataset_identity = _dataset_identity(session)
        written: list[Path] = []
        swapped = False
        try:
            manifest = _manifest_for(
                session, root, dataset_identity, written, annotations
            )
            metadata, metadata_bookkeeping = _save_metadata(
                session, root, metadata_signature, written
            )
            if metadata:
                manifest["metadata"] = metadata
            # The dataset table's remembered counts ride along with the
            # datasets they describe — one small dict, and it is what stops a
            # restored session recounting every corpus it has ever opened.
            # Written here rather than inside `_manifest_for` because it is
            # session state, not a frame on disk.
            counts = session.get(DATASET_COUNTS_STORE_KEY)
            if isinstance(counts, dict) and counts:
                manifest["dataset_counts"] = _json_safe(
                    _counts_as_restored(session, root, manifest["datasets"], counts)
                )
            encoded = json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2)
            # The commit point: before this rename the old manifest is the
            # cache, after it the new one is.
            _atomic_text(encoded, root / "manifest.json")
            swapped = True
        finally:
            if not swapped:
                # Named by no manifest: this save's files would only be litter.
                for path in written:
                    _unlink_quietly(path)
        _remember_saved_copy(session, manifest)
        session[_ANNOTATION_BASE_KEY] = local_annotations
        session.pop(SAVE_CONFLICT_KEY, None)
        session[_LAST_FINGERPRINT_KEY] = fingerprint
        session[_LAST_DATASET_IDENTITY_KEY] = dataset_identity
        _settle_copies(session, root, manifest)
        # The live datasets' entries only: a held-back one is merged in by
        # `_manifest_for` from its own record on every save, and must leave the
        # manifest the moment that record is removed.
        held_back = _failed(session)
        session[_LAST_DATASET_ENTRIES_KEY] = {
            name: entry
            for name, entry in manifest["datasets"].items()
            if name not in held_back
        }
        for key, value in metadata_bookkeeping.items():
            if value is None:
                session.pop(key, None)
            else:
                session[key] = value
        referenced = _manifest_references(root, manifest)
        previous = session.get(_LAST_REFERENCED_KEY)
        retired = (set(previous) if isinstance(previous, list) else set()) - referenced
        session[_LAST_REFERENCED_KEY] = sorted(referenced)
        _remove_unreferenced(
            root, referenced, retired, sweep=not session.get(_SWEPT_KEY)
        )
        session[_SWEPT_KEY] = True
        return True


#: Part of every remembered count's key: bump it when `app._dataset_counts`
#: counts differently, so counts remembered in a saved session are recomputed.
COUNTS_VERSION = 2


def counts_key(fingerprints: Iterable[Any]) -> list[Any]:
    """What the dataset table remembers a dataset's counts under, for frames
    with these fingerprints (`data.frame_fingerprint`), spelled as JSON spells
    it so an entry read back from the recovery cache still matches.

    The fingerprints, the counts' version, and the exact build of the app and
    of pandas: an assigned fingerprint names a frame by how this build made it
    (`data.assign_derived`), so another build may make other rows under the
    same name.
    """
    from .. import __version__

    key = [*fingerprints, COUNTS_VERSION, __version__, pd.__version__]
    return json.loads(json.dumps(key, default=str))


#: The label of every name :func:`_stored_versions` gives a table.
_STORED = "stored"


def _restored_name(name: object) -> bool:
    """Whether ``name`` is one :func:`_read_dataset` gave a table."""
    return (
        isinstance(name, tuple) and len(name) == 2 and cast("bool", name[0] == _STORED)
    )


def _counts_as_restored(
    session: MutableMapping[str, Any],
    root: Path,
    entries: dict[str, Any],
    counts: dict[str, Any],
) -> dict[str, Any]:
    """``counts`` as the next session finds them: each stored dataset's under
    the key its frames have once read back from its manifest entry in
    ``entries``, while its key is still that of the frames in memory.

    A dataset just added or edited is named by how this session made it, and
    read back by its files (:func:`_stored_versions`); keyed as it is in
    memory, its counts would be taken again after the first restart. The
    session's own counts stay keyed on the frames it holds.

    A dataset whose tables were all read from the cache already has the
    restored key. One holding a table nobody named or vouched for is left as
    it is: fingerprinting that table would hash it on every save.
    """
    from .data import Assigned, assigned_name, frame_fingerprint, registered

    live = session.get("_datasets") or {}
    restored = dict(counts)
    for name, remembered in counts.items():
        payload, entry = live.get(name), entries.get(name)
        if not (
            isinstance(payload, dict)
            and isinstance(entry, dict)
            and isinstance(remembered, dict)
        ):
            continue
        frames = [payload.get(frame_key) for frame_key in _FRAME_KEYS]
        tables = [f for f in frames if isinstance(f, pd.DataFrame) and not f.empty]
        if not all(map(registered, tables)) or all(
            _restored_name(assigned_name(f)) for f in tables
        ):
            continue
        if remembered.get("key") != counts_key(map(frame_fingerprint, frames)):
            continue
        versions = _stored_versions(root, entry)
        restored[name] = {
            **remembered,
            "key": counts_key(
                # A frame not written restores empty (`_read_dataset`).
                Assigned(versions[frame_key])
                if frame_key in versions
                and isinstance(frame, pd.DataFrame)
                and not frame.empty
                else frame_fingerprint(frame if frame_key in versions else None)
                for frame_key, frame in zip(_FRAME_KEYS, frames, strict=True)
            ),
        }
    return restored


def _manifest_references(root: Path, manifest: object) -> set[str]:
    """The cache files ``manifest`` names, relative to ``root``.

    Tolerant of any shape, since a manifest on disk can hold anything: what
    does not name a file inside the cache folder names nothing to keep.
    """
    referenced: set[str] = set()
    if not isinstance(manifest, dict):
        return referenced
    datasets = manifest.get("datasets")
    for entry in datasets.values() if isinstance(datasets, dict) else ():
        for relative in _entry_files(entry):
            plain = _plain_frame_file(relative)
            if plain:
                referenced.add(plain)
                continue
            try:
                referenced.add(f"datasets/{_frame_path(root, relative).name}")
            except (ValueError, OSError):
                continue
    pointer = manifest.get("metadata")
    if isinstance(pointer, dict):
        try:
            referenced.add(_metadata_path(root, pointer).name)
        except (ValueError, OSError):
            pass
    return referenced


def _plain_frame_file(relative: object) -> str | None:
    """``relative`` when it is a frame path of the shape this module writes —
    ``datasets/<name>`` with one of its own file names, which nothing can
    resolve outside the cache folder — else ``None``.

    The save path's shortcut past :func:`_frame_path`'s two ``resolve`` calls
    per frame, which were most of a settings-only save's time; anything else
    still goes through it.
    """
    if not isinstance(relative, str):
        return None
    folder, _, name = relative.partition("/")
    return relative if folder == "datasets" and _FRAME_FILE_RE.match(name) else None


def _entry_files(entry: object) -> list[Any]:
    """Every file a manifest entry names — its frames, then the tables its
    dataset keeps as uploaded — tolerant of any shape."""
    if not isinstance(entry, dict):
        return []
    frames = entry.get("frames")
    sources = entry.get("sources")
    tables = sources.get("tables") if isinstance(sources, dict) else None
    return [
        *(frames.values() if isinstance(frames, dict) else ()),
        *(
            table.get("file")
            for table in (tables.values() if isinstance(tables, dict) else ())
            if isinstance(table, dict)
        ),
    ]


def _entry_files_present(root: Path, entry: dict[str, Any]) -> bool:
    """Whether every file a reused entry names is still on disk."""
    if not isinstance(entry.get("frames"), dict):
        return False
    plain = [_plain_frame_file(relative) for relative in _entry_files(entry)]
    named = [relative for relative in plain if relative]
    if len(named) == len(plain):
        return all((root / relative).is_file() for relative in named)
    return not _entry_problem(root, entry)


def _owned(relative: str) -> bool:
    """Whether ``relative`` (to the cache folder) names a file of this module's."""
    folder, _, name = relative.rpartition("/")
    if folder == "datasets":
        return bool(_FRAME_FILE_RE.match(name))
    return not folder and bool(_METADATA_FILE_RE.match(name))


def _remove_unreferenced(
    root: Path, referenced: set[str], retired: set[str], *, sweep: bool
) -> None:
    """Remove the cache files the manifest just written does not name.

    Run after the swap, never before: until then the old manifest is the
    cache. What this session's previous manifest named (``retired``) goes at
    once. With ``sweep`` — the session's first save — every other unnamed file
    of ours goes too, once it is :data:`_STALE_AFTER_S` old: the leftovers of an
    interrupted save, or of a manifest another session replaced. Only this
    module's own file names are touched, and a file that will not go is left.
    """
    now = time.time()
    candidates = [(relative, root / relative) for relative in retired]
    folders = ((root / "datasets", "datasets/"), (root, "")) if sweep else ()
    for folder, prefix in folders:
        try:
            candidates += [(f"{prefix}{path.name}", path) for path in folder.iterdir()]
        except OSError:
            continue  # a folder that will not list is left to a later session
    for relative, path in candidates:
        if not _owned(relative):
            continue
        if relative in referenced:
            continue
        if relative not in retired:
            try:
                if now - path.stat().st_mtime < _STALE_AFTER_S:
                    continue
            except OSError:
                continue
        _unlink_quietly(path)


def restore_state(
    session: MutableMapping[str, Any],
    root: Path,
    *,
    skip_session_keys: Iterable[str] | Callable[[], Iterable[str]] = (),
    held_session_keys: frozenset[str] = frozenset(),
) -> bool:
    """Restore a manifest once, without overwriting already-seeded values.

    A skipped key that is also in ``held_session_keys`` stays saved: the
    session's own saves write its stored value back until the user changes it.

    Returns whether a manifest was found and applied — the *mechanism*. Whether
    that is worth telling the user about is a different question, answered by
    :func:`restored_summary` / :func:`restored_from_cache` and asked by
    :func:`restore_local_state`; see there.
    """
    if session.get(_RESTORED_KEY):
        return False
    session[_RESTORED_KEY] = True
    if not root.is_dir():
        return False
    with _STATE_LOCK, contextlib.ExitStack() as locks:
        try:
            locks.enter_context(_cache_file_lock(root, reading=True))
            path = root / "manifest.json"
            if not path.exists():
                return False
            manifest = decode(RECOVERY_CACHE, loads(path.read_text(encoding="utf-8")))
            stored_datasets = _as_mapping(manifest.get("datasets", {}))
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            RecursionError,
        ) as exc:
            # An empty session must never overwrite data it could not open.
            session[_CACHE_FAILURE_KEY] = _failure_reason(exc)
            session[_PAUSED_KEY] = True
            _LOGGER.warning("Could not read the recovery cache at %s: %s", root, exc)
            return False
        return _restore_manifest(
            session,
            root,
            skip_session_keys,
            manifest,
            stored_datasets,
            held_session_keys=held_session_keys,
        )


def _restore_manifest(
    session: MutableMapping[str, Any],
    root: Path,
    skip_session_keys: Iterable[str] | Callable[[], Iterable[str]],
    manifest: dict[str, Any],
    stored_datasets: dict[str, Any],
    *,
    held_session_keys: frozenset[str] = frozenset(),
) -> bool:
    """Apply the validated manifest while its referenced sidecars remain locked."""
    _remember_saved_copy(session, manifest)
    # What the manifest on disk names, so the save that replaces it
    # removes what the new one no longer does.
    session[_LAST_REFERENCED_KEY] = sorted(_manifest_references(root, manifest))

    restored_datasets, stored_entries, failed = _read_stored_datasets(
        root, stored_datasets
    )
    stored_session = _stored_session(manifest)
    existing = dict(session.get("_datasets", {}))
    if restored_datasets:
        session["_datasets"] = {**restored_datasets, **existing}
    _set_failed(session, {k: v for k, v in failed.items() if k not in existing})
    # Only the names that were not already open actually *landed* — an
    # in-memory dataset of the same name shadows the stored one above.
    summary = {"datasets": len(set(restored_datasets) - set(existing))}
    # A private link looks up the restored tables by their local ID or display
    # name before deciding which saved view settings it can replace.
    skip = set() if callable(skip_session_keys) else set(skip_session_keys)
    _restore_dataset_names(session, stored_session, existing=existing, skip=skip)
    if callable(skip_session_keys):
        resolve = cast("Callable[[], Iterable[str]]", skip_session_keys)
        skip = set(resolve())
    # Counted before the loop below writes it: `setdefault` means a
    # design library already in this session keeps its own, so the stored
    # one restored nothing.
    summary["designs"] = (
        len(stored_session.get(DESIGN_PRESETS) or {})
        if DESIGN_PRESETS not in skip and DESIGN_PRESETS not in session
        else 0
    )
    held = {
        key: _json_safe(value)
        for key, value in stored_session.items()
        if key in skip and key in held_session_keys and key not in session
    }
    if held:
        session[_HELD_SETTINGS_KEY] = {"saved": held, "opened": None}
    for key, value in stored_session.items():
        if key not in skip:
            session.setdefault(key, value)
    for token in restored_datasets:
        dataset_share_id(session, token)
    # Per dataset, `{"datasets": {name: [records]}}`, plus the `unassigned`
    # records no dataset owned when they were saved, which `restore_payload`
    # files under the datasets they belong to — see its docstring. A
    # held-back dataset's annotations restore too: they are filed under
    # its name and written back with it.
    try:
        session[_ANNOTATION_BASE_KEY] = manifest.get("annotations", {"datasets": {}})
        summary["annotations"] = annotations_mod.restore_payload(
            session, manifest.get("annotations")
        )
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        _LOGGER.warning("Could not restore the cached annotations: %s", exc)
        summary["annotations"] = 0
    # The attached metadata tables. Counted, because a user recognises
    # their participant table coming back (the test for what is worth
    # announcing, see `restore_local_state`), unlike a restored canvas width.
    summary["metadata"] = _restore_metadata(session, root, manifest.get("metadata"))
    # A clean restore can reuse the Parquet files on the first rendered
    # settings change. Pre-existing in-memory datasets still need a save.
    if not existing:
        session[_LAST_DATASET_IDENTITY_KEY] = _dataset_identity(session)
        session[_LAST_DATASET_ENTRIES_KEY] = stored_entries
    counts = manifest.get("dataset_counts")
    if isinstance(counts, dict):
        # An older manifest has none, and the table recounts what it can.
        session[DATASET_COUNTS_STORE_KEY] = dict(counts)
    # Separate from _RESTORED_KEY, which only records that a restore was
    # *attempted* this session. The app reads this one to tell the user
    # their previous session came back (restored_from_cache), so it holds
    # the summary rather than a bare flag — see the docstring.
    session[_RESTORED_PAYLOAD_KEY] = summary
    return True


def _restore_dataset_names(
    session: MutableMapping[str, Any],
    stored_session: dict[str, Any],
    *,
    existing: dict[str, Any],
    skip: set[str],
) -> None:
    """Move the stored datasets' display names and share IDs out of
    ``stored_session`` into ``session``, but for the datasets ``existing``
    already holds; a name or ID the session has wins."""
    for key in (DATASET_ALIASES_KEY, DATASET_IDS_KEY):
        if key in stored_session and key not in skip:
            restored = {
                token: item
                for token, item in stored_session.pop(key).items()
                if token not in existing
            }
            session[key] = {**restored, **(session.get(key) or {})}


def _read_stored_datasets(
    root: Path, stored_datasets: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """The manifest's datasets read back — ``(restored, their entries,
    failed)``, ``failed`` holding each one that did not read, with its entry and
    the reason."""
    # Each dataset restores on its own: one with a missing or damaged file
    # costs that dataset — held back, entry and files kept — never the
    # others, the settings, the annotations or the metadata tables.
    restored_datasets = {}
    stored_entries = {}
    failed = {}
    for index, (name, entry) in enumerate(stored_datasets.items(), start=1):
        try:
            restored_datasets[str(name)] = _read_dataset(root, entry)
            stored_entries[str(name)] = entry
        except Exception as exc:  # any failure costs this dataset, nothing more
            failed[str(name)] = {
                "entry": _json_safe(entry),
                "reason": _failure_reason(exc),
            }
            _LOGGER.warning(
                "Could not restore the cached dataset %r: %s", str(name), exc
            )
        progress.report(index, len(stored_datasets), unit="datasets")
    return restored_datasets, stored_entries, failed


def _stored_session(manifest: dict[str, Any]) -> dict[str, Any]:
    """The manifest's settings that are safe to seed; none when its
    ``session`` block does not read."""
    try:
        return _restorable_session(
            manifest.get("session", {}),
            designs_schema=manifest.get("designs_schema"),
        )
    except (ValueError, TypeError, AttributeError) as exc:
        # Settings are rewritten from this session on the next save; a block
        # that is not even an object has nothing in it worth keeping.
        _LOGGER.warning("Ignored the recovery cache's settings: %s", exc)
        return {}


def _failure_reason(exc: BaseException) -> str:
    """A short, user-facing reason for a part of the cache that would not read."""
    if isinstance(exc, FileNotFoundError):
        name = Path(str(exc.filename or "")).name
        return f"a stored file is missing ({name})" if name else "a file is missing"
    if isinstance(exc, PermissionError):
        return "a stored file can't be opened (permission denied)"
    if isinstance(exc, (json.JSONDecodeError, RecursionError)):
        return "its index file (manifest.json) is damaged"
    message = str(exc).strip()
    if isinstance(exc, DocumentError):
        return (message[:1].lower() + message[1:]).removesuffix(".")
    if isinstance(exc, ValueError) and message.startswith("it "):
        return message
    # The class and message are for a bug report, not for the warning.
    _LOGGER.warning("Saved data unreadable: %s: %s", type(exc).__name__, message)
    return "it can't be read (damaged, or written by another version)"


def _frame_path(root: Path, relative: object) -> Path:
    """Where a manifest entry's frame lives — only ever inside the cache folder."""
    base = (root / "datasets").resolve()
    path = (root / str(relative)).resolve()
    if path.parent != base:
        raise ValueError(f"it names a file outside the cache folder ({relative})")
    return path


def _current_word_columns(words: pd.DataFrame) -> pd.DataFrame:
    """A stored Words table with its columns under the names they have now. In
    a table that has the current name too, the former one is the user's own
    column and stays."""
    return words.rename(
        columns={
            f"{old}{part}": f"{name}{part}"
            for old, name in RENAMED_COLUMNS.items()
            if name not in words.columns
            # A measure's own column, and where each of its values came from.
            for part in ("", "_source")
        }
    )


def _name_words_currently(payload: dict[str, Any]) -> None:
    """Put a stored dataset's Words table, and the record of its source columns,
    under the names those columns have now."""
    payload["words"] = _current_word_columns(payload["words"])
    names = payload.get("column_names")
    if isinstance(names, dict) and isinstance(names.get("words"), dict):
        words = renamed(names["words"], RENAMED_COLUMNS)
        payload["column_names"] = {**names, "words": words}


def _read_dataset(root: Path, entry: object) -> dict[str, Any]:
    """One stored dataset's payload, frames read and named by the files they
    were read from (:func:`_stored_versions`) — or the exception that stopped it.
    """
    from .column_names import ColumnNames
    from .data import (
        adopt_reading_texts,
        assign_fingerprint,
        note_reading_texts,
        read_eye,
        with_total_skip,
    )

    entry = _as_mapping(entry)
    payload = dict(_as_mapping(entry.get("metadata", {})))
    versions = _stored_versions(root, entry)
    for frame_key, relative in _as_mapping(entry.get("frames", {})).items():
        payload[frame_key] = pd.read_parquet(_frame_path(root, relative))
    for frame_key in _FRAME_KEYS:
        payload.setdefault(frame_key, pd.DataFrame())
    _name_words_currently(payload)
    if (kept := _read_kept(root, entry.get("sources"))) is not None:
        payload[KEPT_UPLOAD_KEY] = kept
    fixations = payload["fixations"]
    if _drops_screen_clock(payload) and "screen_timestamp_ms" in fixations:
        payload["fixations"] = fixations.drop(columns="screen_timestamp_ms")
    # Older imports left a fixation report's texts as its trial ids beside a
    # Words table that names them; the stored frames are already broadcast,
    # so each reading's text is a lookup by participant and trial.
    payload["fixations"], adopted = adopt_reading_texts(
        payload["words"], payload["fixations"]
    )
    names = payload.get("column_names")
    if adopted and isinstance(names, dict) and "fixations" in names:
        payload["column_names"] = {
            **names,
            "fixations": note_reading_texts(
                ColumnNames.from_payload(names["fixations"]), payload["fixations"]
            ).to_payload(),
        }
    # Eye columns saved before they were read as L / R (``LEFT``, ``Right``):
    # the Eye filter, links and ``--eye`` name the two eyes that way.
    for frame_key in ("fixations", "raw_gaze"):
        frame = payload.get(frame_key)
        if isinstance(frame, pd.DataFrame) and "eye" in frame.columns:
            eyes = read_eye(frame["eye"])
            if eyes is not frame["eye"]:
                payload[frame_key] = frame.assign(eye=eyes)
    # A Words table saved before the app derived which words were never fixated.
    payload["words"] = with_total_skip(payload["words"])
    for frame_key, version in versions.items():
        assign_fingerprint(payload[frame_key], version)
    return payload


def _drops_screen_clock(metadata: dict[str, Any]) -> bool:
    """Whether a restore drops the fixations' ``screen_timestamp_ms``: older
    imports assigned a screen-local row count to this clock when the user
    mapped no screen onset, and the saved mapping identifies those counts."""
    schema = (metadata.get("schemas") or {}).get("fixations")
    return isinstance(schema, dict) and not schema.get("screen_timestamp")


def _stored_versions(root: Path, entry: dict[str, Any]) -> dict[str, tuple[Any, ...]]:
    """The ID of each frame :func:`_read_dataset` reads for ``entry``, by what
    decides it: the file's resolved path, inode, size, ``st_mtime_ns`` and
    ``st_ctime_ns``, whether the read drops the fixations' legacy clock, and
    the Parquet reader's version, since the ID outlives this process in a
    remembered count's key.

    A save writes a changed dataset's frames to files under fresh names,
    never into a file a manifest names, and keeps an unchanged dataset's entry
    and files (:func:`_manifest_for`). So a different frame never gets an ID
    another frame had, and every session restoring one manifest gives a frame
    the same one. A file rewritten from outside the app changes its inode or
    its ctime, which no tool sets back, even when its size and mtime are kept.
    """
    import pyarrow

    clock = _drops_screen_clock(_as_mapping(entry.get("metadata", {})))
    versions = {}
    for frame_key, relative in _as_mapping(entry.get("frames", {})).items():
        path = _frame_path(root, relative)
        stat = path.stat()
        parts = (
            str(path),
            stat.st_ino,
            stat.st_size,
            stat.st_mtime_ns,
            stat.st_ctime_ns,
            clock and frame_key == "fixations",
            pyarrow.__version__,
        )
        digest = hashlib.blake2b(repr(parts).encode(), digest_size=16).hexdigest()
        versions[frame_key] = (_STORED, digest)
    return versions


def _read_kept(root: Path, record: object) -> KeptUpload | None:
    """A stored dataset's copy of the files it was added from, by its manifest
    record (`_write_kept`); the files stay on disk until ✏️ Edit dataset reads
    them.

    ``None`` for an entry without a copy, and for one whose record is damaged
    or whose files are gone (a version that knows nothing of the copy removes
    them): the dataset still restores, and ✏️ Edit dataset re-derives it from
    its normalized frames, as it does for a dataset stored without a copy.
    """
    if not isinstance(record, dict):
        return None
    tables = record.get("tables")
    if not isinstance(tables, dict) or not tables:
        return None
    try:
        kept = KeptUpload(
            {
                TableKind(kind): table_from_record(
                    table, _frame_path(root, table["file"])
                )
                for kind, table in tables.items()
            },
            aggregate_char_boxes=bool(record.get("aggregate_char_boxes")),
        )
    except Exception as exc:  # any failure costs the copy, never the dataset
        _LOGGER.warning("Could not restore the files a dataset was added from: %s", exc)
        return None
    if not all(t.path is not None and t.path.is_file() for t in kept.tables.values()):
        return None
    return kept


def _failed(session: MutableMapping[str, Any]) -> dict[str, Any]:
    value = session.get(_FAILED_DATASETS_KEY)
    return dict(value) if isinstance(value, dict) else {}


def _set_failed(session: MutableMapping[str, Any], failed: dict[str, Any]) -> None:
    if failed:
        session[_FAILED_DATASETS_KEY] = dict(failed)
    else:
        session.pop(_FAILED_DATASETS_KEY, None)


def failed_datasets(session: _Session) -> dict[str, str]:
    """The cached datasets this session could not read back: ``{name: reason}``.

    Their entries and files stay in the cache — every save writes them back as
    they were — until :func:`retry_failed_datasets` reads them or
    :func:`discard_failed_dataset` removes them.
    """
    return {
        name: str(record.get("reason", "")) for name, record in _failed(session).items()
    }


def cache_failure(session: _Session) -> str | None:
    """Why this session could not read the cache at all, or ``None``.

    Set only when a manifest *exists* and failed to read; saving is paused for
    the session then, so the stored copy is not replaced. An absent cache — never
    written, or cleared on purpose — is not a failure and saves normally.
    """
    reason = session.get(_CACHE_FAILURE_KEY)
    return str(reason) if reason else None


def retry_failed_datasets(
    session: _Session, root: Path | None = None
) -> dict[str, str]:
    """Try the held-back datasets again; returns those that still fail.

    One that now reads joins the session's datasets (a dataset of the same name
    opened since keeps its place, and the stored copy is dropped from the
    held-back list).
    """
    directory = state_directory() if root is None else root
    failed = _failed(session)
    if not failed:
        return {}
    with _STATE_LOCK, _cache_file_lock(directory, reading=True):
        live = dict(session.get("_datasets", {}))
        entries = session.get(_LAST_DATASET_ENTRIES_KEY)
        # The reuse bookkeeping stays valid only if it described the session
        # before these were added; extend it rather than force a full rewrite.
        reusable = isinstance(entries, dict) and session.get(
            _LAST_DATASET_IDENTITY_KEY
        ) == _dataset_identity(session)
        recovered = {}
        for name, record in list(failed.items()):
            if name in live:
                failed.pop(name)
                continue
            try:
                payload = _read_dataset(directory, record.get("entry"))
            except Exception as exc:  # still unreadable: it stays held back
                failed[name] = {**record, "reason": _failure_reason(exc)}
                continue
            live[name] = payload
            recovered[name] = record.get("entry")
            failed.pop(name)
        if recovered:
            session["_datasets"] = live
            for token in recovered:
                dataset_share_id(session, token)
            if reusable:
                session[_LAST_DATASET_ENTRIES_KEY] = {**entries, **recovered}
                session[_LAST_DATASET_IDENTITY_KEY] = _dataset_identity(session)
        _set_failed(session, failed)
    return failed_datasets(session)


def discard_failed_dataset(
    session: _Session, name: str, root: Path | None = None
) -> bool:
    """Remove one held-back dataset from the cache: its entry and its files.

    The next save writes the manifest without it. Its annotations and metadata
    tables keep their owner so another upload cannot inherit them.
    """
    directory = state_directory() if root is None else root
    failed = _failed(session)
    record = failed.pop(str(name), None)
    if record is None:
        return False
    with _STATE_LOCK, _cache_file_lock(directory):
        if not _can_discard_saved_files(session, directory):
            return False
        # Only the files its entry names, never guessed from its name: a
        # rename keeps a dataset's files where they are, so files named after
        # this name's slug (an older cache's naming) may be another's now. A
        # file an entry too damaged to name it leaves behind goes with the next
        # save's sweep.
        paths = set()
        for relative in _entry_files(record.get("entry")):
            try:
                paths.add(_frame_path(directory, relative))
            except ValueError:
                continue  # never delete outside the cache folder
        for path in paths:
            _unlink_quietly(path)
        from . import metadata

        if (
            name not in (session.get("_datasets") or {})
            and name not in annotations_mod.dataset_names(session)
            and name not in (session.get(metadata.DATASET_STORE_KEY) or {})
            and name != session.get(metadata.OWNER_KEY)
            and not failed_metadata(session)
        ):
            forget_dataset_identity(session, name)
            dataset_credit.save_credit(session, name, {})
        _set_failed(session, failed)
    return True


def retry_cache_restore(session: _Session, url: str) -> bool:
    """Try a cache that could not be read again, from scratch, this session.

    Clears the failure and the pause it set, and restores as at launch — what a
    reload would do, without losing what the session already holds.
    """
    session.pop(_CACHE_FAILURE_KEY, None)
    session.pop(_PAUSED_KEY, None)
    session.pop(_RESTORED_KEY, None)
    return restore_local_state(session, url)


def _as_mapping(value: object) -> dict[str, Any]:
    """``value`` if it is a JSON object, else ``ValueError``."""
    if not isinstance(value, dict):
        raise ValueError(
            f"expected an object in the manifest, got {type(value).__name__}"
        )
    return value


def _restorable_session(
    stored: object, *, designs_schema: object = None
) -> dict[str, Any]:
    """The manifest's ``session`` block, cut down to what is safe to seed.

    Only keys this module writes are restored — the durable settings and the
    column mapping — so a hand-edited or foreign manifest cannot seed arbitrary
    session state. Each value is held to its widget's rules by
    ``settings_kinds.sanitize_session_value`` (clamped into range, or dropped): a
    restored value is seeded before its widget renders, exactly like a deep link,
    so an opacity of 7 or a colour of ``"zzz"`` would stop the app on every launch.
    Dropping it costs the user that one setting. Imported here, not at the top,
    because ``settings_kinds`` pulls in Streamlit and the cache CLI must not.
    The design library is read as a designs file of ``designs_schema``, the
    current one when the manifest names none.
    """
    from ..figures.settings_kinds import sanitize_session_value

    clean = {}
    # Renamed keys move to their new names before the allow-list sees them.
    for key, value in rename_legacy_keys(_as_mapping(stored)).items():
        if not isinstance(key, str) or not (
            key in _SESSION_KEYS or key.startswith(COLUMN_MAPPING_PREFIX)
        ):
            continue
        cleaned = _clean_session_value(
            key,
            value,
            designs_schema=designs_schema,
            sanitize=sanitize_session_value,
        )
        if cleaned is not _DROPPED:
            clean[key] = cleaned
    return clean


#: What a `_clean_session_value` cleaner returns for a value it drops.
_DROPPED = object()


def _clean_session_value(
    key: str,
    value: object,
    *,
    designs_schema: object,
    sanitize: Callable[[str, Any], Any],
) -> object:
    """The stored session value of ``key`` as it may be seeded, or `_DROPPED`.

    A key with its own shape has its own cleaner; any other is held to its
    widget's rules by ``sanitize``, and a value they refuse is logged."""
    if key == SETUP_OVERRIDE_RESTORE_KEY:
        return _clean_setup_override_restore(value, sanitize)
    if key == DESIGN_PRESETS:
        return _clean_design_presets(value, designs_schema)
    cleaner = _SESSION_VALUE_CLEANERS.get(key)
    if cleaner is not None:
        return cleaner(value)
    try:
        return sanitize(key, value)
    except (TypeError, ValueError, OverflowError):
        _LOGGER.warning(
            "Dropped %s from the recovery cache: %.80r is not a value its "
            "control accepts.",
            key,
            value,
        )
        return _DROPPED


def _clean_credits(value: object) -> object:
    """``{dataset: credit}``; anything else is dropped."""
    if not isinstance(value, dict):
        return _DROPPED
    return {
        str(name): credit
        for name, payload in value.items()
        if (credit := dataset_credit.clean_credit(payload))
    }


def _clean_text_map(value: object) -> object:
    """``{dataset: sentence}``; anything else is dropped."""
    if not isinstance(value, dict):
        return _DROPPED
    return {
        str(name): str(text) for name, text in value.items() if isinstance(text, str)
    }


def _clean_stimulus_images(value: object) -> object:
    """``{dataset: {"folder", "pattern"}}``; an entry naming no folder is
    dropped."""
    if not isinstance(value, dict):
        return _DROPPED
    from .data import stimulus_image_source

    return {
        str(name): source
        for name, entry in value.items()
        if (source := stimulus_image_source(entry)) is not None
    }


def _clean_string(value: object) -> object:
    """A string, which may seed a text box; anything else is dropped."""
    return value if isinstance(value, str) else _DROPPED


def _clean_setup_overrides(value: object) -> object:
    """``{dataset: setup}``, each read back through `SetupSnapshot`, which
    degrades a bad field rather than the whole setup."""
    if not isinstance(value, dict):
        return _DROPPED
    from .experimental_setup import SetupSnapshot

    return {
        str(name): SetupSnapshot.from_dict(setup).to_dict()
        for name, setup in value.items()
        if isinstance(setup, dict)
    }


def _clean_compare_source(value: object) -> object:
    """The comparison source: a dataset name, ``""`` for this dataset."""
    if isinstance(value, str):
        return "" if value == "This dataset" else value
    if value == {"dataset": "This dataset"}:
        return "This dataset"
    return _DROPPED


def _clean_compare_identity(value: object) -> object:
    """``[participant_id, trial_id]`` in JSON as the tuple the picker reads."""
    if isinstance(value, (list, tuple)) and len(value) == 2:
        return tuple(str(v) for v in value)
    return _DROPPED


def _clean_setup_override_restore(
    value: object, sanitize: Callable[[str, Any], Any]
) -> object:
    """``{global_* key: value or None}`` — each value held to its own
    control's rules, and a key that is not a setup key dropped."""
    if not isinstance(value, dict):
        return _DROPPED
    restore = {}
    for name, saved in value.items():
        if name not in SETUP_OVERRIDE_SESSION_KEYS:
            continue
        try:
            restore[name] = None if saved is None else sanitize(name, saved)
        except (TypeError, ValueError, OverflowError):
            continue
    return restore


def _clean_design_presets(value: object, designs_schema: object) -> object:
    """The design library read as a designs file of ``designs_schema`` (the
    current one when ``None``). It is the user's own work: every well-formed
    design is kept rather than all-or-nothing."""
    if not isinstance(value, dict):
        return _DROPPED
    from ..figures.presets import (
        DESIGNS_FILE_KIND,
        DESIGNS_FILE_SCHEMA,
        read_designs,
    )

    try:
        return read_designs(
            {
                "kind": DESIGNS_FILE_KIND,
                "schema": DESIGNS_FILE_SCHEMA
                if designs_schema is None
                else designs_schema,
                "designs": value,
            }
        )
    except ValueError as exc:
        _LOGGER.warning("Dropped the saved designs from recovery: %s", exc)
        return _DROPPED


#: The session keys whose stored value has its own shape, and its cleaner.
_SESSION_VALUE_CLEANERS: dict[str, Callable[[object], object]] = {
    dataset_credit.STORE_KEY: _clean_credits,
    DATASET_DESCRIPTIONS_KEY: _clean_text_map,
    DATASET_ALIASES_KEY: _clean_text_map,
    DATASET_IDS_KEY: _clean_text_map,
    DATASET_STIMULUS_IMAGES_KEY: _clean_stimulus_images,
    DOWNLOAD_DIR_KEY: _clean_string,
    DATASET_SETUP_OVERRIDES_KEY: _clean_setup_overrides,
    COMPARE_SOURCE_STATE_KEY: _clean_compare_source,
    COMPARE_IDENTITY_STATE_KEY: _clean_compare_identity,
    SETUP_OVERRIDE_FOR_KEY: _clean_string,
}


def _restore_metadata(
    session: MutableMapping[str, Any], root: Path, pointer: object
) -> int:
    """Re-attach the tables :func:`_save_metadata` wrote; how many.

    They come back into the per-dataset store, each dataset's own, and reach
    the session keys when that dataset is selected. Its own error boundary: a
    missing or unreadable sidecar costs the tables, never the datasets and
    settings the rest of the manifest restores — and it is held back
    (:func:`failed_metadata`), so no save replaces it.
    """
    if not isinstance(pointer, dict) or not pointer.get("file"):
        return 0
    from . import metadata as metadata_mod

    try:
        payloads = _read_metadata_file(root, pointer)
        return metadata_mod.restore_dataset_payloads(session, payloads)
    except Exception as exc:  # any failure costs the tables, nothing more
        session[_FAILED_METADATA_KEY] = {
            "pointer": _json_safe(pointer),
            "reason": _metadata_failure_reason(exc),
        }
        _LOGGER.warning("Could not restore the cached metadata tables: %s", exc)
        return 0


def _metadata_path(root: Path, pointer: object) -> Path:
    """Where a manifest's metadata pointer leads — only ever inside the cache
    folder, directly (``metadata-<token>.json``, or an older cache's
    ``metadata.json``)."""
    name = str(_as_mapping(pointer).get("file") or "")
    path = (root / name).resolve()
    if not name or path.parent != root.resolve():
        raise ValueError(f"it names a file outside the cache folder ({name})")
    return path


def _read_metadata_file(root: Path, pointer: object) -> object:
    """The metadata sidecar's JSON, from inside the cache folder only."""
    return json.loads(_metadata_path(root, pointer).read_text("utf-8"))


def _metadata_failure_reason(exc: BaseException) -> str:
    if isinstance(exc, json.JSONDecodeError):
        return "its file is not valid JSON"
    if isinstance(exc, FileNotFoundError):
        return f"its file is missing ({METADATA_FILE})"
    return _failure_reason(exc)


def failed_metadata(session: _Session) -> str | None:
    """Why the cached metadata tables did not read back, or ``None``."""
    held = session.get(_FAILED_METADATA_KEY)
    return str(held.get("reason", "")) if isinstance(held, dict) else None


def retry_failed_metadata(session: _Session, root: Path | None = None) -> str | None:
    """Read the held-back metadata tables again; the reason if they still fail.

    Tables that read join the store (a dataset holding tables of its own keeps
    them), and saving them resumes.
    """
    held = session.get(_FAILED_METADATA_KEY)
    if not isinstance(held, dict):
        return None
    directory = state_directory() if root is None else root
    from . import metadata as metadata_mod

    with _STATE_LOCK, _cache_file_lock(directory, reading=True):
        try:
            payloads = _read_metadata_file(directory, held.get("pointer"))
            metadata_mod.restore_dataset_payloads(session, payloads)
        except Exception as exc:  # still unreadable: it stays held back
            reason = _metadata_failure_reason(exc)
            session[_FAILED_METADATA_KEY] = {**held, "reason": reason}
            return reason
        session.pop(_FAILED_METADATA_KEY, None)
        # Written afresh on the next save, from the store as it now stands.
        session.pop(_LAST_METADATA_SIGNATURE_KEY, None)
    return None


def discard_failed_metadata(session: _Session, root: Path | None = None) -> bool:
    """Delete the held-back metadata tables' file; saving them resumes.

    Only that copy: the datasets, their annotations and the tables attached
    this session are left alone, and the next save writes the latter.
    """
    held = session.get(_FAILED_METADATA_KEY)
    if not isinstance(held, dict):
        return False
    directory = state_directory() if root is None else root
    with _STATE_LOCK, _cache_file_lock(directory):
        if not _can_discard_saved_files(session, directory):
            return False
        session.pop(_FAILED_METADATA_KEY)
        try:
            path = _metadata_path(directory, held.get("pointer"))
        except ValueError:
            # A pointer that names no file in the cache folder is not followed.
            path = directory / METADATA_FILE
        _unlink_quietly(path)
        session.pop(_LAST_METADATA_SIGNATURE_KEY, None)
        session.pop(_LAST_METADATA_POINTER_KEY, None)
    return True


def _metadata_files(root: Path) -> list[Path]:
    """Every metadata sidecar in ``root``: an older cache's fixed name and the
    token-named ones."""
    if not root.is_dir():
        return []
    return sorted(
        path
        for path in root.iterdir()
        if _METADATA_FILE_RE.match(path.name) and path.is_file()
    )


def forget_state(root: Path) -> None:
    """Remove the known persistence files without recursively deleting ``root``."""
    if not root.is_dir():
        return
    with _STATE_LOCK, _cache_file_lock(root):
        manifest = root / "manifest.json"
        if manifest.exists():
            manifest.unlink()
        for marker in _restore_markers(root):
            marker.unlink(missing_ok=True)
        for path in _metadata_files(root):
            path.unlink(missing_ok=True)
        frames_dir = root / "datasets"
        if frames_dir.is_dir():
            for path in frames_dir.glob("*.parquet"):
                path.unlink()
            try:
                frames_dir.rmdir()
            except OSError:
                pass


class StoredDatasetExistsError(ValueError):
    """The recovery cache already holds a dataset of the requested name."""


def _read_manifest_for_update(root: Path) -> dict[str, Any]:
    """The manifest a headless write adds to: a new one when none is stored.

    A manifest that exists but does not read, or that another version wrote,
    is an error, never replaced: writing over it would cost every dataset in it.
    """
    path = root / "manifest.json"
    if not path.exists():
        body = {"datasets": {}, "session": {}, "annotations": {"datasets": {}}}
        return envelope(RECOVERY_CACHE, body)
    try:
        text = path.read_text(encoding="utf-8")
        manifest = decode(RECOVERY_CACHE, loads(text))
    except (OSError, ValueError, RecursionError) as exc:
        if isinstance(exc, DocumentError) and exc.newer:
            # Clearing it would lose work the newer version opens.
            raise ValueError(
                f"{exc} Nothing was added to the saved work at {root}."
            ) from exc
        raise ValueError(
            f"The saved work at {root} can't be read ({_failure_reason(exc)}), "
            "so nothing was added to it. Open the app to see what it says, or "
            "clear it with `scanpath-studio cache --clear`."
        ) from exc
    manifest["datasets"] = dict(_as_mapping(manifest.get("datasets", {})))
    manifest["session"] = dict(_as_mapping(manifest.get("session", {})))
    return manifest


class StoredDatasetNotFoundError(LookupError):
    """The recovery cache holds no dataset of the requested name."""


@contextlib.contextmanager
def _manifest_update(root: Path) -> Generator[tuple[dict[str, Any], list[Path]]]:
    """Change the manifest from outside the app, as a save does: under the cache
    lock, new files first, then the manifest swapped in one rename.

    Yields ``(manifest, written)``: the body edits ``manifest`` in place and
    lists every file it writes in ``written``, so a failure removes them again
    and leaves the saved copy as it was. Files only the old manifest named go
    once the new one is in place.
    """
    with _STATE_LOCK:
        root.mkdir(parents=True, exist_ok=True)
        with file_lock(root / _CACHE_LOCK_FILE):
            manifest = _read_manifest_for_update(root)
            before = _manifest_references(root, manifest)
            written: list[Path] = []
            swapped = False
            try:
                yield manifest, written
                encoded = json.dumps(
                    _json_safe(manifest), ensure_ascii=False, sort_keys=True, indent=2
                )
                _atomic_text(encoded, root / "manifest.json")
                swapped = True
            finally:
                if not swapped:
                    for path in written:
                        _unlink_quietly(path)
            after = _manifest_references(root, manifest)
            _remove_unreferenced(root, after, before - after, sweep=False)


def _session_map(values: dict[str, Any], key: str) -> dict[str, Any]:
    return dict(_as_mapping(values.get(key) or {}))


def _metadata_owners(manifest: dict[str, Any]) -> set[str]:
    """The datasets the stored metadata tables belong to (``"name:grain"``)."""
    pointer = manifest.get("metadata")
    tables = pointer.get("tables") if isinstance(pointer, dict) else None
    return {
        str(table).rpartition(":")[0]
        for table in (tables if isinstance(tables, list) else ())
    }


def _stored_tokens(manifest: dict[str, Any], label: str) -> list[str]:
    """The store keys of the saved datasets the list shows as ``label``
    (ignoring case)."""
    aliases = _session_map(manifest["session"], DATASET_ALIASES_KEY)
    return [
        token
        for token in manifest["datasets"]
        if str(aliases.get(token) or token).casefold() == label.casefold()
    ]


def _stored_dataset_label(name: str) -> str:
    """``name`` stripped, as `store_dataset` stores it; ``ValueError`` when it
    is empty, too long, or a built-in source's."""
    label = str(name or "").strip()
    if not label:
        raise ValueError("A dataset needs a name.")
    if len(label) > DATASET_NAME_MAX_CHARS:
        raise ValueError(
            f"A dataset name can be at most {DATASET_NAME_MAX_CHARS} characters; "
            f"{label[:20]!r}… has {len(label)}."
        )
    if label.casefold() in {n.casefold() for n in RESERVED_SOURCE_NAMES}:
        raise ValueError(
            f"{label!r} is the name of a built-in data source. Choose another name."
        )
    return label


def _new_dataset_token(
    manifest: dict[str, Any],
    label: str,
    *,
    aliases: dict[str, Any],
    ids: dict[str, Any],
    descriptions: dict[str, Any],
) -> str:
    """The store key for a new dataset shown as ``label``: the label itself
    unless a stored dataset, session entry or sidecar already uses it, then a
    fresh ``upload-…`` one. ``ValueError`` when a renamed dataset is shown
    as ``label``."""
    if any(str(shown).casefold() == label.casefold() for shown in aliases.values()):
        raise ValueError(
            f"{label!r} is the name a renamed dataset is shown under. "
            "Choose another name."
        )
    annotation_owners = _as_mapping(
        _as_mapping(manifest.get("annotations") or {}).get("datasets") or {}
    )
    occupied = (
        set(manifest["datasets"])
        | set(aliases)
        | set(ids)
        | set(descriptions)
        | set(annotation_owners)
        | _metadata_owners(manifest)
    )
    return label if label not in occupied else f"upload-{_new_token()}"


def store_dataset(
    payload: dict[str, Any],
    name: str,
    *,
    description: str | None = None,
    select: bool = True,
    replace: bool = False,
    keep_setup: bool = False,
    trial_metadata: dict[str, Any] | None = None,
    drop_trial_metadata: bool = False,
    root: Path | None = None,
) -> str:
    """Add one dataset to the recovery cache from outside the app.

    ``payload`` is a ``_datasets`` entry as the ➕ Add-dataset wizard builds it:
    canonical ``words`` / ``fixations`` / ``raw_gaze`` frames beside the
    entry's own keys (``schemas``, ``column_names``, ``setup`` …). The next app
    session on this computer restores it like a dataset added in the app; a tab
    already open sees it once reloaded.

    ``name`` is the name the dataset list shows. A name a built-in source holds,
    or another dataset shows (a renamed built-in), is refused, and one a stored
    dataset holds (ignoring case) raises :class:`StoredDatasetExistsError`
    unless ``replace``, which swaps that dataset's tables and keeps its
    annotations, metadata tables and share ID — and its description unless a
    new one is given, and with ``keep_setup`` its recording setup. ``select``
    makes it the dataset the next session opens on.

    ``trial_metadata`` is the dataset's trial table as
    ``metadata.session_payloads`` builds it, written into the metadata sidecar
    under this dataset's store key, as the app saves a table attached on the
    Data page; left out, a replaced dataset keeps the one it has, unless
    ``drop_trial_metadata`` drops it.

    An app tab that saved before this finds the saved copy changed on its next
    save and says so, as it does when two tabs change the same saved work.
    Returns the dataset's store key.
    """
    label = _stored_dataset_label(name)
    root = state_directory() if root is None else Path(root)
    with _manifest_update(root) as (manifest, written):
        datasets = manifest["datasets"]
        values = manifest["session"]
        aliases = _session_map(values, DATASET_ALIASES_KEY)
        ids = _session_map(values, DATASET_IDS_KEY)
        descriptions = _session_map(values, DATASET_DESCRIPTIONS_KEY)
        existing = _stored_tokens(manifest, label)
        if existing and not replace:
            raise StoredDatasetExistsError(
                f"A dataset named {label!r} is already saved on this computer. "
                "Pass replace=True (--replace) to replace its tables, or "
                "choose another name."
            )
        token = (
            existing[0]
            if existing
            else _new_dataset_token(
                manifest, label, aliases=aliases, ids=ids, descriptions=descriptions
            )
        )
        payload = dict(payload)
        old_entry = _as_mapping(datasets.get(token) or {})
        old_setup = _as_mapping(old_entry.get("metadata") or {}).get("setup")
        if existing and keep_setup and isinstance(old_setup, dict):
            payload["setup"] = old_setup
        if token != label:
            aliases[token] = label
        ids.setdefault(token, secrets.token_hex(16))
        if description is not None and description.strip():
            descriptions[token] = description.strip()
        (root / "datasets").mkdir(exist_ok=True)
        if trial_metadata is not None:
            _put_metadata_table(
                root, manifest, token, "trial", trial_metadata, written=written
            )
        elif drop_trial_metadata and existing:
            _drop_metadata_table(root, manifest, token, "trial", written)
        datasets[token] = _write_dataset(payload, root / "datasets", written)
        counts = manifest.get("dataset_counts")
        if isinstance(counts, dict):
            # Remembered for the tables being replaced; the app recounts.
            counts.pop(token, None)
        _put_dataset_names(values, aliases=aliases, ids=ids, descriptions=descriptions)
        if select:
            values["data_source_choice"] = token
    return token


def _put_dataset_names(
    values: dict[str, Any],
    *,
    aliases: dict[str, Any],
    ids: dict[str, Any],
    descriptions: dict[str, Any],
) -> None:
    """Write the datasets' display names, share IDs and descriptions into the
    manifest's session ``values``; an empty name or description table is left
    as it was."""
    if aliases:
        values[DATASET_ALIASES_KEY] = aliases
    values[DATASET_IDS_KEY] = ids
    if descriptions:
        values[DATASET_DESCRIPTIONS_KEY] = descriptions


#: Session keys holding one entry per dataset, keyed by its store key: a
#: removed dataset's entry goes with it, as ``wizard.remove_session_dataset`` drops
#: it (which leaves an emptied table as ``{}``; `_manifest_base` reads that as
#: no table).
_PER_DATASET_SESSION_KEYS = (
    DATASET_ALIASES_KEY,
    DATASET_IDS_KEY,
    DATASET_DESCRIPTIONS_KEY,
    dataset_credit.STORE_KEY,
    DATASET_STIMULUS_IMAGES_KEY,
)
#: What the trial picker holds for the dataset it is open on: a removed open
#: dataset's reading goes too, so the next session opens on its default.
_OPEN_DATASET_SESSION_KEYS = (
    "data_source_choice",
    "single_trial_id",
    "single_participant",
    "single_slider",
    SINGLE_SCREEN_ID,
)


def _stored_metadata_tables(
    root: Path, manifest: dict[str, Any], action: str, advice: str
) -> dict[str, Any]:
    """The stored metadata tables, ``{dataset: {grain: payload}}``; a sidecar
    that does not read is an error naming what was not done (``action``) and
    what to do instead (``advice``)."""
    pointer = manifest.get("metadata")
    if not isinstance(pointer, dict):
        return {}
    try:
        stored = _as_mapping(_read_metadata_file(root, pointer))
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        raise ValueError(
            f"The saved metadata tables at {root} can't be read "
            f"({_metadata_failure_reason(exc)}), so nothing was {action}. "
            f"{advice}"
        ) from exc
    return dict(_as_mapping(stored.get("datasets") or {}))


def _write_metadata_tables(
    root: Path, manifest: dict[str, Any], tables: dict[str, Any], written: list[Path]
) -> None:
    """Write ``tables`` to a new sidecar (listed in ``written``) and point the
    manifest at it, or drop the pointer when none is left; the old file goes
    once the manifest is swapped."""
    if not tables:
        manifest.pop("metadata", None)
        return
    name = f"metadata-{_new_token()}.json"
    written.append(root / name)
    _atomic_text(
        json.dumps(_json_safe({"datasets": tables}), ensure_ascii=False), root / name
    )
    manifest["metadata"] = {
        "file": name,
        "tables": [
            f"{dataset}:{grain}"
            for dataset, grains in tables.items()
            for grain in _as_mapping(grains)
        ],
    }


def _put_metadata_table(
    root: Path,
    manifest: dict[str, Any],
    token: str,
    grain: str,
    table: dict[str, Any],
    *,
    written: list[Path],
) -> None:
    """Store ``table`` as ``token``'s ``grain`` table, keeping its others and
    every other dataset's."""
    tables = _stored_metadata_tables(
        root,
        manifest,
        "saved",
        "Open the app and attach the table on the Data Management page instead.",
    )
    tables[token] = {**_as_mapping(tables.get(token) or {}), grain: table}
    _write_metadata_tables(root, manifest, tables, written)


def _drop_metadata_table(
    root: Path, manifest: dict[str, Any], token: str, grain: str, written: list[Path]
) -> None:
    """Drop ``token``'s ``grain`` table, keeping its others and every other
    dataset's."""
    if token not in _metadata_owners(manifest):
        return
    tables = _stored_metadata_tables(
        root,
        manifest,
        "saved",
        "Open the app and remove the table on the Data Management page instead.",
    )
    own = dict(_as_mapping(tables.get(token) or {}))
    if own.pop(grain, None) is None:
        return
    if own:
        tables[token] = own
    else:
        tables.pop(token, None)
    _write_metadata_tables(root, manifest, tables, written)


def _drop_metadata_tables(
    root: Path, manifest: dict[str, Any], token: str, written: list[Path]
) -> None:
    """Write the stored metadata tables again without ``token``'s, to a new file
    (listed in ``written``); the old one goes once the manifest is swapped."""
    if token not in _metadata_owners(manifest):
        return
    tables = _stored_metadata_tables(
        root,
        manifest,
        "removed",
        "Open the app and remove the dataset on the Data Management page instead.",
    )
    tables.pop(token, None)
    _write_metadata_tables(root, manifest, tables, written)


def _drop_dataset_entries(values: dict[str, Any], token: str) -> None:
    """``token``'s entry out of each per-dataset session table, a table it
    empties dropped as if never written (`_manifest_base` reads both alike)."""
    for key in _PER_DATASET_SESSION_KEYS:
        entries = _session_map(values, key)
        if entries.pop(token, None) is None:
            continue
        if entries:
            values[key] = entries
        else:
            values.pop(key, None)


def remove_stored_dataset(name: str, *, root: Path | None = None) -> str:
    """Remove a saved dataset from the recovery cache from outside the app.

    ``name`` is the name the dataset list shows (ignoring case). What the app's
    remove takes goes too: its tables, annotations, metadata tables,
    description, share ID, credit and stimulus-image folder, its place as
    scanpath B, and — when the saved session had it open — the reading on
    screen, so the next session opens on the default dataset. A dataset the
    app held back as unreadable is removed the same way.

    Raises :class:`StoredDatasetNotFoundError` when no saved dataset has the
    name. Returns the removed dataset's store key.
    """
    label = str(name or "").strip()
    root = state_directory() if root is None else Path(root)
    missing = StoredDatasetNotFoundError(
        f"No dataset named {label!r} is saved on this computer."
    )
    if not (root / "manifest.json").exists():
        raise missing
    with _manifest_update(root) as (manifest, written):
        tokens = _stored_tokens(manifest, label)
        if not tokens:
            raise missing
        token = tokens[0]
        _drop_metadata_tables(root, manifest, token, written)
        manifest["datasets"].pop(token)
        annotations = _as_mapping(manifest.get("annotations") or {})
        owners = dict(_as_mapping(annotations.get("datasets") or {}))
        if owners.pop(token, None) is not None:
            manifest["annotations"] = {**annotations, "datasets": owners}
        counts = manifest.get("dataset_counts")
        if isinstance(counts, dict):
            counts.pop(token, None)
        values = manifest["session"]
        _drop_dataset_entries(values, token)
        if values.get("data_source_choice") == token:
            for key in _OPEN_DATASET_SESSION_KEYS:
                values.pop(key, None)
        if values.get(COMPARE_SOURCE_STATE_KEY) in (token, {"dataset": token}):
            values.pop(COMPARE_SOURCE_STATE_KEY, None)
            values.pop(COMPARE_IDENTITY_STATE_KEY, None)
        _leave_dataset_values(values, token)
    return token


def _stored_dataset(manifest: dict[str, Any], label: str) -> tuple[str, str]:
    """``(store key, shown name)`` of the saved dataset the list shows as
    ``label``, or :class:`StoredDatasetNotFoundError`."""
    tokens = _stored_tokens(manifest, label)
    if not tokens:
        raise StoredDatasetNotFoundError(
            f"No dataset named {label!r} is saved on this computer."
        )
    token = tokens[0]
    aliases = _session_map(manifest["session"], DATASET_ALIASES_KEY)
    return token, str(aliases.get(token) or token)


#: The built-in and public datasets that keep annotations, by the key the app
#: files them under (the dataset list's choice) → the name the list shows by
#: default (`dataset_registry.picker_name_for`: a public corpus' ``short``, a built-in
#: source's `BUILTIN_SHOWN_NAMES` entry). A name is matched by either.
BUILTIN_ANNOTATION_DATASETS: dict[str, str] = {
    DEMO_CHOICE: BUILTIN_SHOWN_NAMES[DEMO_CHOICE],
    SYNTHETIC_CHOICE: SYNTHETIC_CHOICE,
    MANUAL_SAMPLE_CHOICE: BUILTIN_SHOWN_NAMES[MANUAL_SAMPLE_CHOICE],
    HEBREW_SAMPLE_CHOICE: BUILTIN_SHOWN_NAMES[HEBREW_SAMPLE_CHOICE],
    ONESTOP_CHOICE: ONESTOP_CHOICE,
    **PUBLIC_DATASET_NAMES,
}

#: The built-in datasets recorded over several screens, whose annotations
#: list a ``screen_id`` even before any is on a screen.
_MULTIPART_BUILTINS = frozenset(
    {DEMO_CHOICE, ONESTOP_CHOICE}
    | {d.choice for corpus in CORPORA if corpus.multipart for d in corpus.datasets}
)


def builtin_annotation_dataset(
    label: str, aliases: Mapping[str, object] | None = None
) -> tuple[str, str] | None:
    """``(store key, shown name)`` of the built-in or public dataset named
    ``label``, else ``None``. Case is ignored, and the dataset is found by its
    key, its default name, or the name it was renamed to in the app
    (``aliases``, the saved session's `DATASET_ALIASES_KEY`), which is then
    the name shown."""
    wanted = str(label or "").strip().casefold()
    aliases = aliases or {}
    for token, default in BUILTIN_ANNOTATION_DATASETS.items():
        alias = str(aliases.get(token) or "")
        if wanted in {token.casefold(), default.casefold(), alias.casefold()} - {""}:
            return token, alias or default
    return None


def _annotation_dataset(
    manifest: dict[str, Any] | None, label: str
) -> tuple[str, str, bool]:
    """``(store key, shown name, built in)`` of the dataset whose annotations
    ``label`` names: a saved dataset first, then a built-in or public one, so
    a saved dataset's shown name wins, as in the list. Raises
    :class:`StoredDatasetNotFoundError` when neither has it."""
    if manifest is not None and _stored_tokens(manifest, label):
        token, shown = _stored_dataset(manifest, label)
        return token, shown, False
    aliases = (
        _session_map(manifest["session"], DATASET_ALIASES_KEY) if manifest else None
    )
    builtin = builtin_annotation_dataset(label, aliases)
    if builtin is None:
        raise StoredDatasetNotFoundError(
            f"No dataset named {label!r} is saved on this computer or built in."
        )
    return *builtin, True


def _stored_readings(
    root: Path, entry: object
) -> tuple[frozenset[tuple[str, str]], frozenset[tuple[str, str, str]], bool]:
    """A saved dataset's readings, as the app keys annotations on them.

    ``(trials, screens, multipart)``: every ``(participant, trial)`` any of
    its tables has — the trial picker's ids, ``unique_trial_id`` where a table
    has one (`annotations.upload_trials`) — every ``(participant, trial,
    screen)``, and whether it was recorded over several screens. Only the id
    columns are read.
    """
    import pyarrow.parquet as pq

    trials: set[tuple[str, str]] = set()
    screens: set[tuple[str, str, str]] = set()
    multipart = False
    for relative in _as_mapping(_as_mapping(entry).get("frames", {})).values():
        path = _frame_path(root, relative)
        names = set(pq.read_schema(path).names)
        trial = "unique_trial_id" if "unique_trial_id" in names else "trial_id"
        if not {"participant_id", trial} <= names:
            continue
        columns = ["participant_id", trial]
        if "screen_id" in names:
            multipart = True
            columns.append("screen_id")
        frame = pd.read_parquet(path, columns=columns).drop_duplicates()
        pids, tids = frame["participant_id"].astype(str), frame[trial].astype(str)
        trials.update(zip(pids, tids))
        if "screen_id" in frame:
            on_screen = frame["screen_id"].notna()
            screens.update(
                zip(
                    pids[on_screen],
                    tids[on_screen],
                    frame.loc[on_screen, "screen_id"].astype(str),
                )
            )
    return frozenset(trials), frozenset(screens), multipart


def _stored_multipart(root: Path, entry: object) -> bool:
    """Whether a saved dataset's tables carry screens, from their schemas.

    A table file that is gone or unreadable says no: whether to list screens
    is all it decides, and the annotations still say so themselves.
    """
    import pyarrow.parquet as pq

    for relative in _as_mapping(_as_mapping(entry).get("frames", {})).values():
        try:
            if "screen_id" in pq.read_schema(_frame_path(root, relative)).names:
                return True
        except (OSError, ValueError):
            continue
    return False


def _annotation_owners(
    manifest: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The manifest's ``annotations`` value, as ``(payload, {owner: records})``.

    A value that is not an object holds no annotations, as
    `annotations.restore_payload` reads it.
    """
    stored = manifest.get("annotations")
    payload = dict(stored) if isinstance(stored, dict) else {}
    return payload, dict(_as_mapping(payload.get("datasets") or {}))


def _owner_store(
    owners: dict[str, Any], token: str
) -> dict[annotations_mod.Key, annotations_mod.Entry]:
    """The store of the annotations ``owners`` (`_annotation_owners`) files
    under ``token``, as `annotations.records_to_store` builds it."""
    records = owners.get(token)
    return annotations_mod.records_to_store(
        [
            r
            for r in (records if isinstance(records, list) else [])
            if isinstance(r, dict)
        ]
    )


def stored_annotations(
    name: str, *, root: Path | None = None
) -> tuple[str, dict[tuple[str, ...], annotations_mod.Entry], bool]:
    """A dataset's annotations, read from outside the app: a saved dataset's,
    or a built-in or public one's (`BUILTIN_ANNOTATION_DATASETS`).

    Returns ``(shown name, store, multipart)``: the store as
    `annotations.records_to_store` builds it. Raises
    :class:`StoredDatasetNotFoundError` when no dataset has the name.
    """
    label = str(name or "").strip()
    root = state_directory() if root is None else Path(root)
    if not (root / "manifest.json").exists():
        token, shown, _ = _annotation_dataset(None, label)
        return shown, {}, token in _MULTIPART_BUILTINS
    with _cache_file_lock(root, reading=True):
        manifest = _read_manifest_for_update(root)
        token, shown, builtin = _annotation_dataset(manifest, label)
        _, owners = _annotation_owners(manifest)
        store = _owner_store(owners, token)
        if builtin:
            multipart = token in _MULTIPART_BUILTINS or any(len(k) > 2 for k in store)
        else:
            multipart = _stored_multipart(root, manifest["datasets"][token])
    return shown, store, multipart


#: What reading and writing annotations asks for a built-in dataset's tables:
#: its words and fixations, or ``None`` when they are not to hand.
BuiltinFrames = Callable[[str], tuple[pd.DataFrame, pd.DataFrame] | None]


def _stored_tables(
    root: Path, entry: object, trials: Collection[tuple[str, str]]
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """A saved dataset's words and fixations on ``trials``, read whole and cut
    to them; empty for a table it does not have."""
    files = _as_mapping(_as_mapping(entry).get("frames", {}))
    words, fixations = (
        trial_rows(pd.read_parquet(_frame_path(root, files[key])), trials)
        if key in files
        else pd.DataFrame()
        for key in ("words", "fixations")
    )
    return _current_word_columns(words), fixations


def stored_item_table(
    name: str,
    kind: str,
    *,
    root: Path | None = None,
    builtin_frames: BuiltinFrames | None = None,
) -> tuple[str, pd.DataFrame]:
    """``(shown name, table)``: a dataset's annotated fixations or words as
    `item_annotations.item_table` lists them, with what its own tables say
    about each. A built-in dataset's tables come from ``builtin_frames``,
    asked only when it has such annotations."""
    shown, store, multipart = stored_annotations(name, root=root)
    trials = annotated_trials(store, kind)
    root = state_directory() if root is None else Path(root)
    frames: tuple[pd.DataFrame, pd.DataFrame] | None = None
    if trials:
        with _cache_file_lock(root, reading=True):
            manifest = _read_manifest_for_update(root)
            token, _, builtin = _annotation_dataset(manifest, str(name).strip())
            if not builtin:
                frames = _stored_tables(root, manifest["datasets"][token], trials)
        if builtin and builtin_frames is not None:
            frames = builtin_frames(token)
    words, fixations = frames or (None, None)
    return shown, item_table(
        store, kind, words=words, fixations=fixations, screens=multipart
    )


def _peek_manifest(root: Path) -> dict[str, Any] | None:
    """The manifest as stored now, read without the lock, or ``None`` when
    there is none or it does not read: only a guess, for work worth doing
    before the lock is taken."""
    try:
        return _read_manifest_for_update(root)
    except ValueError:
        return None


class AnnotationsWritten(NamedTuple):
    """What `write_stored_annotations` did."""

    shown: str
    #: What was written, by reading, on the dataset's exact readings and items.
    known: dict[annotations_mod.Key, dict[str, object]]
    #: The readings, and the fixations and words, the dataset does not have.
    unknown: list[annotations_mod.Key]
    left_out: list[annotations_mod.ItemsLeftOut]
    #: The dataset's store afterwards.
    after: dict[annotations_mod.Key, annotations_mod.Entry]


def write_stored_annotations(
    name: str,
    incoming: dict[tuple[str, ...], dict[str, object]],
    *,
    replace: Collection[str] = (),
    root: Path | None = None,
    builtin_frames: BuiltinFrames | None = None,
) -> AnnotationsWritten:
    """Write annotations into a dataset from outside the app: a saved one, or
    a built-in or public one (`BUILTIN_ANNOTATION_DATASETS`).

    ``incoming`` is ``{reading key: given fields}``
    (`annotations.frame_entries` / `record_entries`). The readings the
    dataset has are written — merged with its annotations by
    `annotations.apply_entries`, or in place of the parts ``replace`` names —
    under the cache lock, the manifest swapped in one rename; the others are
    left out. A saved dataset's readings are read from its stored tables; a
    built-in one's come from ``builtin_frames``, and where that gives
    ``None`` everything given is written. An annotation on a fixation or word
    is written on the exact one of the dataset's tables it names, and left out
    when there is none. An app tab already open merges
    its own edits with these by reading on its next save, and shows these
    once reloaded.

    Raises :class:`StoredDatasetNotFoundError` when no dataset has the name.
    """
    label = str(name or "").strip()
    root = state_directory() if root is None else Path(root)
    # A built-in dataset's readings are loaded before the cache lock is taken,
    # so an open app's save does not wait on it; the name is resolved again
    # under the lock, and the readings loaded there only if it changed.
    loaded: dict[str, Any] = {}
    try:
        guess, _, builtin = _annotation_dataset(_peek_manifest(root), label)
    except StoredDatasetNotFoundError:
        if not (root / "manifest.json").exists():
            raise
        guess, builtin = "", False
    if builtin and builtin_frames is not None:
        loaded[guess] = builtin_frames(guess)
    with _manifest_update(root) as (manifest, _written):
        token, shown, builtin = _annotation_dataset(manifest, label)
        if builtin:
            if token not in loaded and builtin_frames is not None:
                loaded[token] = builtin_frames(token)
            frames = loaded.get(token)
            readings = annotations_mod.frame_readings(*frames) if frames else None
        else:
            entry = manifest["datasets"][token]
            trials, screens, _ = _stored_readings(root, entry)
            readings = (trials, screens)
            annotated = annotations_mod.item_trials(incoming)
            frames = _stored_tables(root, entry, annotated) if annotated else None
        known, unknown = dict(incoming), list[tuple[str, ...]]()
        if readings is not None:
            known, unknown = annotations_mod.resolve_readings(incoming, *readings)
        left_out: list[annotations_mod.ItemsLeftOut] = []
        if frames is not None:
            known, left_out = annotations_mod.resolve_items(known, *frames)
        if replace and not known:
            # Replacing with nothing — an empty file, or one made for another
            # dataset — would delete every annotation the dataset has.
            raise ValueError(
                f"None of the {_given_nouns(incoming)} given is in {shown!r}, so "
                "its annotations were not replaced."
                if incoming
                else f"No annotations were given, so those of {shown!r} were not "
                "replaced."
            )
        payload, owners = _annotation_owners(manifest)
        before = _settled_store(owners, token, frames)
        after = annotations_mod.apply_entries(before, known, replace=replace)
        if after:
            owners[token] = annotations_mod.store_to_records(after)
        else:
            owners.pop(token, None)
        manifest["annotations"] = {**payload, "datasets": owners}
    return AnnotationsWritten(shown, known, unknown, left_out, after)


def _settled_store(
    owners: dict[str, Any],
    token: str,
    frames: tuple[pd.DataFrame, pd.DataFrame] | None,
) -> dict[annotations_mod.Key, annotations_mod.Entry]:
    """`_owner_store`, a mark in it without a screen or eye put on each item
    of the words and fixations ``frames`` it is on, where they are loaded."""
    store = _owner_store(owners, token)
    if frames is not None:
        words, fixations = frames
        settle_marks(store, FIXATIONS, fixations)
        settle_marks(store, WORDS, words)
    return store


def _given_nouns(incoming: dict[annotations_mod.Key, dict[str, object]]) -> str:
    """What `write_stored_annotations` was given, counted."""
    counts = {
        kind: sum(
            len(marks)
            for given in incoming.values()
            if isinstance(marks := given.get(kind), list)
        )
        for kind in KINDS
    }
    named = [f"{count} {kind}" for kind, count in counts.items() if count]
    return " or ".join(named) if named else f"{len(incoming)} readings"


def _leave_dataset_values(values: dict[str, Any], token: str) -> None:
    """What leaving ``token`` does to the figure, done to the saved session
    since the app will not open it again: its recording setup comes off the
    ``global_*`` keys, which get back what they held before it
    (`dataset_setup.restore_setup_override_stash`), and its raw-gaze default is no
    longer the one decided (`app.seed_raw_gaze_default`)."""
    if values.get(SETUP_OVERRIDE_FOR_KEY) == token:
        values.pop(SETUP_OVERRIDE_FOR_KEY, None)
        stashed = values.pop(SETUP_OVERRIDE_RESTORE_KEY, None)
        for key, value in _as_mapping(stashed or {}).items():
            if value is None:
                values.pop(key, None)
            else:
                values[key] = value
    seeded = values.get(RAW_GAZE_SEEDED_FOR_KEY)
    if isinstance(seeded, str) and seeded.split("\x1f", 1)[0] == token:
        values.pop(RAW_GAZE_SEEDED_FOR_KEY, None)
    # Its declared font comes off too, putting back what the font controls
    # held before it (`app.seed_canvas_state`).
    font_for = values.get("_font_seeded_for")
    if isinstance(font_for, list | tuple) and font_for and font_for[0] == token:
        values.pop("_font_seeded_for", None)
        values.pop("_font_snap_values", None)
        stashed = values.pop("_font_snap_restore", None)
        for key, value in _as_mapping(stashed or {}).items():
            if value is None:
                values.pop(key, None)
            else:
                values[key] = value


def restore_local_state(
    session: _Session,
    url: str,
    *,
    protect_data_source: bool = False,
    protect_view: bool | Callable[[], bool] = False,
    protect_settings: frozenset[str] = frozenset(),
) -> bool:
    """Restore this machine's cached session, once, and say whether to announce it.

    ``protect_data_source`` keeps the stored dataset choice out (a link named
    its own), and ``protect_view`` the stored view (a link opens on the view it
    was made for, not on whichever one this machine used last). A callable
    decides that after this machine’s datasets have been recovered and before
    its saved view settings are applied. ``protect_settings`` are the saved
    settings kept out along with the view; they stay saved
    (`_release_changed_settings`).

    The return value is **not** "a manifest was applied" — that is
    :func:`restore_state`'s answer. Every rerun writes the cache, so a session
    that has only ever changed view settings still leaves a manifest behind,
    and announcing its restore would claim a recovery that the user could not
    see anywhere — worst of all immediately after they had cleared the cache by
    hand, where it reads as "clearing it did nothing". So the announcement is
    gated on something a user would *recognise* coming back: a dataset they
    added, an annotation they wrote, a design they saved. Settings still restore;
    they just do it silently, because nobody can tell a restored canvas width
    from the default one.
    """
    if not persistence_enabled(url):
        session[_RESTORED_KEY] = True
        return False
    if session.get(_RESTORED_KEY):
        return False
    root = state_directory()
    if _claim_restore(session, root):
        # A session that applied this cache broke before its first run
        # finished, and a restore that breaks the app breaks it before the Data
        # page can offer a reset — so every launch would break again. Open
        # without it, once. The files stay, and saving is paused so this
        # session's (empty) state cannot overwrite them; the marker goes, so a
        # reload tries again — one strike, because a tab closed mid-way through
        # a slow first run can leave its marker too, and that must not cost the
        # cache.
        session[_RESTORED_KEY] = True
        session[_RESTORE_SKIPPED_KEY] = True
        session[_PAUSED_KEY] = True
        _LOGGER.warning(
            "The previous session never finished opening with the recovery cache "
            "at %s; opened without restoring it (the files are kept).",
            root,
        )
        return False

    def protected_keys() -> set[str]:
        protected: set[str] = {"data_source_choice"} if protect_data_source else set()
        view_claimed = protect_view() if callable(protect_view) else protect_view
        if view_claimed:
            protected.add("main_nav")
            protected |= protect_settings
        return protected

    if not restore_state(
        session,
        root,
        skip_session_keys=protected_keys,
        held_session_keys=protect_settings,
    ):
        finish_restore(session)
        return False
    return restored_from_cache(session)


def stored_dataset_reference(
    name: str, *, root: Path | None = None
) -> tuple[str, str | None, str] | None:
    """How a link names the saved dataset the list shows as ``name``
    (ignoring case): ``(shown name, share ID, digest of its tables)``, the
    three params 🔗 Share writes for it, so the app opens it without asking
    whether it is the sender's data. ``None`` when no saved dataset has the
    name, or the saved work can't be read.

    The digest is the one the app computes for the dataset once restored,
    so its tables are read here as a session restores them.
    """
    from .data import share_dataset_fingerprint

    label = str(name or "").strip()
    root = state_directory() if root is None else Path(root)
    if not (root / "manifest.json").exists():
        return None
    with _STATE_LOCK, contextlib.ExitStack() as locks:
        try:
            locks.enter_context(_cache_file_lock(root, reading=True))
            manifest = _read_manifest_for_update(root)
            tokens = _stored_tokens(manifest, label)
            if not tokens:
                return None
            token = tokens[0]
            payload = _read_dataset(root, manifest["datasets"][token])
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return None
    session = manifest["session"]
    shown = str(_session_map(session, DATASET_ALIASES_KEY).get(token) or token)
    share_id = cast("str | None", _session_map(session, DATASET_IDS_KEY).get(token))
    return shown, share_id, share_dataset_fingerprint(payload)


def stored_dataset_aliases(*, root: Path | None = None) -> dict[str, str]:
    """The names the saved session gives datasets in its list, renamed ones
    the app has itself included: ``{source: name}``. Empty when nothing is
    saved or the saved work can't be read."""
    root = state_directory() if root is None else Path(root)
    if not (root / "manifest.json").exists():
        return {}
    with _STATE_LOCK, contextlib.ExitStack() as locks:
        try:
            locks.enter_context(_cache_file_lock(root, reading=True))
            manifest = _read_manifest_for_update(root)
            aliases = _session_map(manifest["session"], DATASET_ALIASES_KEY)
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return {}
    return {str(token): str(alias) for token, alias in aliases.items() if alias}


def stored_dataset_names(*, root: Path | None = None) -> frozenset[str]:
    """The names the list shows the datasets saved on this computer under:
    each one's new name if it was renamed, else its own. Empty when nothing is
    saved or the saved work can't be read. Only the manifest is read."""
    root = state_directory() if root is None else Path(root)
    if not (root / "manifest.json").exists():
        return frozenset()
    with _STATE_LOCK, contextlib.ExitStack() as locks:
        try:
            locks.enter_context(_cache_file_lock(root, reading=True))
            manifest = _read_manifest_for_update(root)
            aliases = _session_map(manifest["session"], DATASET_ALIASES_KEY)
            return frozenset(
                str(aliases.get(token) or token) for token in manifest["datasets"]
            )
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return frozenset()


def local_state_restored(session: _Session) -> bool:
    """Whether this session has had its one restore attempt already.

    Set by :func:`restore_local_state` on its first call whatever the outcome —
    restored, nothing cached, persistence off, or skipped by the crash-loop
    breaker — and every later call returns at once. The app opens the restore
    card only before it: a card around a call that does nothing would cost each
    run a timer thread and a task for nothing.
    """
    return bool(session.get(_RESTORED_KEY))


def _unlink_quietly(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        _LOGGER.warning("Could not remove %s.", path)


def _claim_restore(session: MutableMapping[str, Any], root: Path) -> bool:
    """Whether a session that applied the cache at ``root`` broke, its
    markers then removed; otherwise, with a manifest to apply, this session's
    own marker is written. Checked and written under the cache lock, so two
    tabs opening at once each see the other's marker as at work."""
    if not root.is_dir():
        return False
    try:
        with _STATE_LOCK, _cache_file_lock(root):
            now = time.time()
            broken = [m for m in _restore_markers(root) if _marker_broke(m, now)]
            for marker in broken:
                _unlink_quietly(marker)
            if broken or not (root / "manifest.json").is_file():
                return bool(broken)
            marker = root / f"{RESTORE_MARKER_NAME}.{secrets.token_hex(8)}"
            _atomic_text(json.dumps({"pid": os.getpid(), "started": now}), marker)
            session[_RESTORE_PENDING_KEY] = str(marker)
    except OSError:
        # A cache we cannot lock or write to goes without the breaker; the
        # restore that follows reports why it cannot be read.
        pass
    return False


def _restore_markers(root: Path) -> list[Path]:
    """Every session's restore marker under ``root``."""
    return sorted(
        path for path in root.glob(f"{RESTORE_MARKER_NAME}*") if path.is_file()
    )


def _marker_broke(path: Path, now: float) -> bool:
    """Whether the session that wrote ``path`` stopped before its first run
    with the cache finished: its run raised (`abandon_restore`), its process
    is gone, or it has run past `_RESTORE_RUN_TIMEOUT_S`. A marker that does
    not read as one — an older build's, which held only a time — counts as
    broken, as every marker did then."""
    try:
        record = json.loads(path.read_text("utf-8"))
        pid = int(record["pid"])
        started = float(record["started"])
        crashed = record.get("crashed") is True
    except (OSError, ValueError, TypeError, KeyError):
        return True
    return (
        crashed
        or not math.isfinite(started)
        or abs(now - started) > _RESTORE_RUN_TIMEOUT_S  # a clock set back, too
        or not _process_alive(pid)
    )


def _process_alive(pid: int) -> bool:
    """Whether a process ``pid`` runs. On Windows, signal 0 would be Ctrl+C,
    so the process is opened and its exit code read instead."""
    if pid == os.getpid():
        return True
    if os.name == "nt":
        return _windows_process_alive(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True  # it runs, as another user
    return True


def _windows_process_alive(pid: int) -> bool:
    """Whether Windows runs a process ``pid``: one it will not open for us
    (another user's) counts as running."""
    if sys.platform != "win32":
        return True
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, wintypes.LPDWORD)
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    query_limited_information, still_active, access_denied = 0x1000, 259, 5
    handle = kernel32.OpenProcess(query_limited_information, False, pid)
    if not handle:
        return ctypes.get_last_error() == access_denied
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return True
        return code.value == still_active
    finally:
        kernel32.CloseHandle(handle)


def abandon_restore(session: MutableMapping[Any, Any]) -> None:
    """This session's first run with the cache raised: mark its marker, so
    the next session opens without the cache though this server still runs.
    Nothing to do once the run that applied it has finished."""
    marker = session.get(_RESTORE_PENDING_KEY)
    if not marker:
        return
    path = Path(marker)
    try:
        record = json.loads(path.read_text("utf-8"))
        _atomic_text(json.dumps({**record, "crashed": True}), path)
    except (OSError, ValueError, TypeError):
        _LOGGER.warning("Could not mark %s as a broken restore.", path)


def finish_restore(session: MutableMapping[Any, Any]) -> None:
    """This session's restore held (or never happened): drop its marker.
    `crash_report.run_app` calls it when a run ends without an error, on
    every path, early returns included. A stopped run counts as clean, so a
    tab closed on a hang that still calls Streamlit clears its marker; one
    that never does is left to the timeout."""
    marker = session.pop(_RESTORE_PENDING_KEY, None)
    if marker:
        _unlink_quietly(Path(marker))


def consume_restore_skipped(session: _Session) -> bool:
    """Whether this session opened without its cache because the last one broke.

    One-shot, so the app says it once: the notice belongs to the launch, not to
    every rerun after it. See :func:`restore_local_state`.
    """
    return bool(session.pop(_RESTORE_SKIPPED_KEY, False))


def restored_summary(session: _Session) -> dict[str, Any]:
    """How much of *what* this session got back from the cache, by kind.

    ``{"datasets": n, "annotations": n, "designs": n, "metadata": n}`` — what
    the *Dataset library* tab counts, and what a user would recognise as
    their last session (``metadata`` is the number of attached participant /
    trial / text tables). View settings are deliberately absent: they restore, but
    silently (see :func:`restore_local_state`). Empty when no restore
    happened, and after :func:`clear_local_state`.
    """
    summary = session.get(_RESTORED_PAYLOAD_KEY)
    return dict(summary) if isinstance(summary, dict) else {}


def session_was_restored(session: _Session) -> bool:
    """Whether this session applied a saved manifest at all.

    Wider than :func:`restored_from_cache`: settings alone count, since they
    still say the app was used here before. The welcome tour reads it."""
    return isinstance(session.get(_RESTORED_PAYLOAD_KEY), dict)


def restored_from_cache(session: _Session) -> bool:
    """Whether this session got back something the user would recognise.

    Not "was a manifest read" — see :func:`restore_local_state` for why the
    two differ.
    """
    return any(restored_summary(session).values())


def persistence_paused(session: _Session) -> bool:
    """Whether saving is paused for this session.

    Set by :func:`restore_local_state`'s crash-loop breaker, after a launch that
    never finished opening with the cache, and by a manifest that exists but
    cannot be read (:func:`cache_failure`): this session then leaves the stored
    copy untouched, and a reload — or :func:`retry_cache_restore` — tries it
    again. :func:`clear_local_state` lifts it.
    """
    return bool(session.get(_PAUSED_KEY))


def clear_local_state(
    session: _Session | None = None, root: Path | None = None
) -> bool:
    """Delete the stored cache and forget what this session had written.

    The in-memory datasets are deliberately left alone — this removes the copy
    on disk, it does not close the user's work.

    Deleting the files is best-effort: a locked or read-only cache directory
    must not wedge ``scanpath-studio cache --clear``, which a user reaches for
    precisely when the session is already broken. An :class:`OSError` is logged and reported as ``False``; the
    in-session bookkeeping is cleared either way.
    """
    removed = True
    try:
        forget_state(state_directory() if root is None else root)
    except OSError as exc:
        removed = False
        _LOGGER.warning("Could not delete the recovery cache: %s", exc)
    if session is not None:
        for key in (
            _LAST_FINGERPRINT_KEY,
            _MANIFEST_BASE_KEY,
            _MANIFEST_REVISION_KEY,
            _ANNOTATION_BASE_KEY,
            SAVE_CONFLICT_KEY,
            SAVE_FAILED_KEY,
            _LAST_DATASET_IDENTITY_KEY,
            _LAST_DATASET_ENTRIES_KEY,
            _RESTORED_PAYLOAD_KEY,
            _LAST_METADATA_SIGNATURE_KEY,
            _LAST_METADATA_POINTER_KEY,
            _LAST_REFERENCED_KEY,
            # The remembered counts are part of what "forget this session"
            # means.
            DATASET_COUNTS_STORE_KEY,
            # Nothing is left to protect or to retry: a cleared cache saves
            # normally, like one that never existed.
            _FAILED_DATASETS_KEY,
            _FAILED_METADATA_KEY,
            _CACHE_FAILURE_KEY,
            _PAUSED_KEY,
            _HELD_SETTINGS_KEY,
        ):
            session.pop(key, None)
    return removed


def clear_saved_work(session: _Session) -> bool:
    """Delete what is saved on this computer and start over.

    The Data page's *Clear saved session…*. Deleting the files alone
    would be undone within a click, because every run ends in
    ``save_local_state`` and this tab still holds the datasets, annotations and
    settings. So the session is emptied too: the next run is a first visit (the
    default dataset and settings), and saving carries on from there as usual.
    Returns whether the files were removed.
    """
    removed = clear_local_state(session)
    session.clear()
    return removed


def _cache_files(root: Path) -> list[Any]:
    """The files this module owns under ``root`` (mirrors forget_state)."""
    files = [root / "manifest.json", *_restore_markers(root), *_metadata_files(root)]
    frames_dir = root / "datasets"
    if frames_dir.is_dir():
        files.extend(sorted(frames_dir.glob("*.parquet")))
    return [path for path in files if path.is_file()]


def human_size(num_bytes: int) -> str:
    """Format a byte count for the cache panel / CLI (1 decimal, binary units)."""
    size = float(max(int(num_bytes), 0))
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"  # pragma: no cover - unreachable, loop returns first


def cache_status(
    root: Path | None = None,
    *,
    url: str = "",
    environ: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Describe the on-device recovery cache — the whole read-only surface.

    Streamlit-free on purpose: the same dict backs the in-app panel, the
    ``scanpath-studio cache`` subcommand and ``api.cache_status``. Reading is
    best-effort — a partial or corrupt manifest reports ``readable=False``
    rather than raising, exactly as ``restore_state`` refuses to break the app
    over one. ``rows`` is ``None`` (not ``0``) when a stored dataset's entry
    has no ``rows`` field (an older manifest): "0 rows · 812 MB on disk" would
    be a lie, "size only" is the truth. The next save backfills it.
    """
    env = os.environ if environ is None else environ
    override = env_switch(PERSIST_ENV_VAR, env)
    directory = state_directory(env) if root is None else Path(root)
    manifest_path = directory / "manifest.json"
    status = {
        "enabled": persistence_enabled(url, env),
        "override": "" if override is None else "on" if override else "off",
        "directory": str(directory),
        "exists": manifest_path.is_file(),
        "readable": False,
        "schema": None,
        "datasets": [],
        "rows": 0,
        "annotations": 0,
        "designs": 0,
        "metadata": 0,
        "settings": 0,
        "bytes": 0,
        "saved_at": None,
        # Stored datasets the app cannot restore: ``[{"name", "reason"}]``.
        "damaged": [],
        # Why the stored metadata tables cannot restore, or "".
        "damaged_metadata": "",
    }
    if not directory.is_dir():
        # The common hosted case: one stat, then out — no glob over a folder
        # this deployment never creates.
        return status
    status["bytes"] = sum(path.stat().st_size for path in _cache_files(directory))
    if not status["exists"]:
        return status
    try:
        status["saved_at"] = datetime.fromtimestamp(
            manifest_path.stat().st_mtime
        ).isoformat(timespec="seconds")
        # Its shape is checked as it is read: a list or a string raises below.
        manifest: Any = loads(manifest_path.read_text(encoding="utf-8"))
        schema = version_of(RECOVERY_CACHE, manifest)
        status["schema"] = schema
        datasets = dict(manifest.get("datasets", {}))
        # Each stored dataset is described on its own, and one that cannot be
        # restored — an entry of the wrong shape, a file that is gone — is
        # listed under `damaged` with the reason, as the app's restore holds it
        # back. A stat per file, never a Parquet read: this runs on every
        # render of the Data page. (A file that is present but corrupt shows
        # only when the app tries to read it.)
        stored_session = dict(manifest.get("session", {}))
        aliases = stored_session.get(DATASET_ALIASES_KEY)
        aliases = aliases if isinstance(aliases, dict) else {}
        good, damaged = [], []
        for name, entry in sorted(datasets.items()):
            label = aliases.get(name)
            label = label if isinstance(label, str) and label else str(name)
            reason = _entry_problem(directory, entry)
            if reason:
                damaged.append({"name": label, "reason": reason})
                continue
            good.append(
                {
                    "name": label,
                    "rows": {
                        key: int(value)
                        for key, value in dict(entry.get("rows") or {}).items()
                    },
                    # Its stored copy's size: the Data page lists it beside the
                    # downloaded corpora.
                    "bytes": _entry_bytes(directory, entry),
                }
            )
        status["datasets"] = good
        status["damaged"] = damaged
        status["rows"] = (
            sum(sum(entry["rows"].values()) for entry in status["datasets"])
            if all(entry["rows"] for entry in status["datasets"])
            else None
        )
        status["annotations"] = annotations_mod.payload_count(
            manifest.get("annotations")
        )
        status["designs"] = len(dict(stored_session.get(DESIGN_PRESETS, {})))
        pointer = dict(manifest.get("metadata") or {})
        status["metadata"] = len(list(pointer.get("tables") or []))
        if pointer:
            status["damaged_metadata"] = _metadata_file_problem(directory, pointer)
        status["settings"] = len(stored_session)
        # A newer/unknown schema is present but will not restore — say so here
        # rather than let the panel claim the work is safely stored.
        status["readable"] = schema == SCHEMA_VERSION
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        status["readable"] = False
    return status


def _metadata_file_problem(root: Path, pointer: dict[str, Any]) -> str:
    """Why the manifest's metadata tables cannot restore, by a ``stat``; ``""``
    when nothing is wrong that one can see (a corrupt file shows only when the
    app reads it, as for datasets)."""
    try:
        path = _metadata_path(root, pointer)
    except ValueError:
        return "its entry in the manifest is damaged"
    if not path.is_file():
        return f"its file is missing ({path.name})"
    return ""


def saved_dataset_bytes(session: _Session) -> dict[str, int]:
    """The size of each open dataset's saved copy, by its token.

    From the entries this session last read or wrote, a ``stat`` per file, so
    the Dataset library can ask on every rerun. A dataset not saved yet, or
    whose saved files are gone, is left out."""
    entries = session.get(_LAST_DATASET_ENTRIES_KEY)
    if not isinstance(entries, dict):
        return {}
    root = state_directory()
    return {
        str(token): _entry_bytes(root, entry)
        for token, entry in entries.items()
        if not _entry_problem(root, entry)
    }


def _entry_bytes(root: Path, entry: dict[str, Any]) -> int:
    """The bytes of a sound entry's files, a ``stat`` each."""
    total = 0
    for relative in _entry_files(entry):
        with contextlib.suppress(OSError, ValueError):
            total += _frame_path(root, relative).stat().st_size
    return total


def _entry_problem(root: Path, entry: object) -> str:
    """Why a manifest dataset entry cannot restore, by its shape and files.

    ``""`` when nothing is wrong that a ``stat`` can see.
    """
    if not isinstance(entry, dict) or not isinstance(entry.get("frames", {}), dict):
        return "its entry in the manifest is damaged"
    for relative in entry.get("frames", {}).values():
        try:
            path = _frame_path(root, relative)
        except ValueError as exc:
            return str(exc)
        if not path.is_file():
            return f"a stored file is missing ({path.name})"
    return ""


def save_local_state(session: _Session, url: str) -> bool:
    # Reaching the epilogue means this run rendered, so a restore it
    # applied is not the kind that breaks the app — before any early return, since
    # a paused save still ran to here.
    finish_restore(session)
    _release_changed_settings(session)
    if not persistence_enabled(url) or persistence_paused(session):
        return False
    try:
        written = save_state(session, state_directory())
        session.pop(SAVE_FAILED_KEY, None)
        return written
    except RecoveryConflictError as exc:
        session[SAVE_CONFLICT_KEY] = str(exc)
        return False
    except Exception:
        # Persistence is a recovery convenience, never a reason for the app to
        # stop rendering (read-only homes, full disks, or unsupported Parquet
        # values are all recoverable by continuing without this save).
        session[SAVE_FAILED_KEY] = True
        _LOGGER.warning(
            "Could not persist the local Scanpath Studio session.", exc_info=True
        )
        return False
