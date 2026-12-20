"""The datasets the app offers, what it calls them, and where their files are.

The public corpora (`PUBLIC_DATASET_REGISTRY`) and the packaged sources
(`dataset_about`) answer the same questions: the name the picker shows, what
the Data page says about them, the figures they publish, and whether their
files are on this computer. Each public corpus' loader is here too, with the
data-location controls and download card it draws. So is the switch that
decides whether the app may read and write local folders at all
(`local_filesystem_enabled`).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Required, TypedDict, Unpack, cast

import pandas as pd
import streamlit as st
from streamlit import runtime

from scanpath_studio import (
    data_source,
    dataset_table,
    loading,
    progress,
    sample_store,
)
from scanpath_studio.build_info import (
    build_info,
)
from scanpath_studio.constants import (
    AUTHOR_CHOICE,
    BUILTIN_SHOWN_NAMES,
    DATASET_ALIASES_KEY,
    DEMO_CHOICE,
    DOWNLOAD_DIR_ENV,
    DOWNLOAD_DIR_KEY,
    EXAMPLE_CHOICE,
    HEBREW_SAMPLE_CHOICE,
    MANUAL_SAMPLE_CHOICE,
    MECO_PUBLIC_DEFAULT_DIR,
    MECO_RELEASE_CHOICES,
    MECO_RELEASE_LABELS,
    ONESTOP_CHOICE,
    ONESTOP_PUBLIC_DEFAULT_DIR,
    ONESTOP_REGIME_CHOICES,
    ONESTOP_REGIME_LABELS,
    ONESTOP_REGIME_SOURCE_TOKENS,
    POTEC_CHOICE,
    POTEC_DEFAULT_DIR,
    SYNTHETIC_CHOICE,
    env_switch,
)
from scanpath_studio.data import (
    load_sample_data,
)
from scanpath_studio.dataset_table import (
    CatalogueEntry,
)
from scanpath_studio.datasets import (
    MECO_CANVAS,
    MECO_FIX_SCHEMA,
    MECO_WORD_SCHEMA,
    ONESTOP_MONITOR,
    POTEC_FIX_SCHEMA,
    POTEC_MONITOR,
    POTEC_WORD_SCHEMA,
    meco_download_bytes,
    onestop_download_bytes,
)
from scanpath_studio.icons import ICONS, spoken
from scanpath_studio.persistence import (
    human_size,
    server_bound_to_loopback,
)

from .constants import PUBLIC_CORPUS_NAMES
from .widget_model import (
    edit_model,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from streamlit.delta_generator import DeltaGenerator


def public_datasets_enabled() -> bool:
    """Whether the "Public datasets" source (PoTeC, OneStop) is offered.

    Enabled unless ``SCANPATH_PUBLIC_DATASETS`` is off (`constants.SWITCH_OFF`).
    Read at call time so tests can toggle the env var."""
    return env_switch("SCANPATH_PUBLIC_DATASETS") is not False


_POTEC_STRUCTURE_MD = """\
**Expected layout**: a clone of
[DiLi-Lab/PoTeC](https://github.com/DiLi-Lab/PoTeC) with its data files, or a
folder that **Download** fills:
```
<dir>/
├─ eyetracking_data/
│  └─ scanpaths/              # per-trial fixation TSVs (or fixations/)
│     └─ *.tsv
└─ stimuli/
   ├─ word_aoi_texts/         # word boxes, one file per text
   │  └─ word_aoi_<text>.tsv   (texts b0–b5, p0–p5)
   └─ aoi_texts/              # character AOIs, one file per text
      └─ <text>.ias
```
"""


def _onestop_structure_md(regime: str) -> str:
    """Expected-files note for one OneStop regime's dataset."""
    from scanpath_studio import datasets

    listing = "\n".join(
        f"├─ {datasets.onestop_report_path(Path('<dir>'), kind, regime, part).name}"
        for part in datasets.onestop_regime_parts(regime)
        for kind in ("ia", "fixations")
    )
    return f"""\
**Expected files**: this dataset's OSF reports, two per screen, directly in
the folder or fetched by **Download**. Only the *Paragraph* reports are
published per reading regime. The other screens' reports are shared by the four
OneStop datasets, and the app reads only this dataset's part of them:
```
<dir>/
{listing}
```
"""


def _meco_structure_md(release: str) -> str:
    """Expected-files note for one MECO release's dataset."""
    from scanpath_studio import datasets

    spec = datasets.MECO_RELEASES[release]
    return f"""\
**Expected files**: this release's two OSF reports, directly in the folder or
fetched by **Download**. The four MECO datasets can share the folder. The
first load builds this release's tables from them and saves them beside the
reports, as `meco_{release}_*.parquet`:
```
<dir>/
├─ {spec.fixations_file}
└─ {spec.words_file}
```
"""


def _project_root() -> Path:
    """Where the *relative* data dirs (``data/OneStop`` etc.) resolve.

    Used to anchor the relative default data dirs and relative user-entered
    paths, so the "found vs. download" status resolves regardless of the
    process cwd (the server may run from anywhere). Computed from this module's
    location, not ``os.getcwd()``.

    That location is only a *project* in a source checkout. In an installed
    copy the folder above the package is ``site-packages`` (or the desktop
    bundle's ``_internal/``), where ⬇ Download would write the corpora into the
    environment — orphaned by ``pip uninstall``, lost with the venv, refused on
    a read-only install. There they resolve under a per-user data directory
    instead (``SCANPATH_STUDIO_DATA_HOME`` overrides it).
    """
    checkout = Path(__file__).resolve().parent.parent
    if (checkout / "pyproject.toml").is_file():
        return checkout
    return sample_store.user_data_home()


def default_download_folder() -> Path:
    """Where downloads go when nobody chose: ``SCANPATH_STUDIO_DOWNLOAD_DIR``,
    else ``data/`` under :func:`_project_root`."""
    configured = os.environ.get(DOWNLOAD_DIR_ENV, "").strip()
    if configured:
        return Path(resolve_data_dir(configured))
    return (_project_root() / "data").resolve()


def download_folder() -> Path:
    """The folder every downloadable corpus goes into, one subfolder each.

    The 🗂️ Data page's *Download folder* (a blank box means the default), else
    :func:`default_download_folder`. A relative entry anchors like a Data
    directory does, and ``SCANPATH_DATA_ROOT`` confines it the same way."""
    chosen = local_folder_setting(DOWNLOAD_DIR_KEY)
    if chosen:
        return Path(resolve_data_dir(chosen))
    return default_download_folder()


def download_target(default_dir: str) -> str:
    """A downloadable corpus' default Data directory under :func:`download_folder`.

    The built-in defaults are ``data/<corpus>``; that ``data/`` is the download
    folder, so ``data/PoTeC`` becomes ``<folder>/PoTeC``. Anything else (an
    absolute path a test or a deployment pinned) is left as it is."""
    rel = Path(default_dir)
    if not default_dir or rel.is_absolute() or rel.parts[:1] != ("data",):
        return default_dir
    return str(download_folder().joinpath(*rel.parts[1:]))


# The corpus **Data directory** box takes a free-text path from the browser,
# stats it, reports the result back into the page, and — via ⬇ Download —
# writes into it. On a local run that's just a file picker. On anything another
# person can reach it's a path-existence oracle plus an arbitrary-directory
# write, and the app has no authentication on any deployment.
#
# With `SCANPATH_LOCAL_FS` unset, local folder access follows the server's bind
# address — on for a server that
# listens on loopback only (`scanpath-studio run`, the desktop app), off for one
# other machines can reach (a bare `streamlit run`, a hosted demo), the same rule
# as the recovery cache. `SCANPATH_LOCAL_FS=1` turns it on for a trusted lab
# server and `=0` forces it off. Off hides the path box, the folder picker and
# the download button; `SCANPATH_DATA_ROOT` then supplies the corpus location
# server-side. Setting `SCANPATH_DATA_ROOT` alone is also useful locally: it
# confines every entered path to that subtree.
LOCAL_FS_ENV = "SCANPATH_LOCAL_FS"


DATA_ROOT_ENV = "SCANPATH_DATA_ROOT"


def local_filesystem_enabled() -> bool:
    """Whether the user may point the app at an arbitrary local directory.

    ``SCANPATH_LOCAL_FS`` set on or off (`constants.parse_switch`) decides.
    Otherwise, inside a Streamlit server, it is on only when that server
    listens on loopback alone
    (:func:`persistence.server_bound_to_loopback`) — so a hosted
    deployment is safe without remembering to set anything — and outside one
    (the API, the CLI) it is on. Read at call time so tests can toggle it."""
    if (flag := env_switch(LOCAL_FS_ENV)) is not None:
        return flag
    return server_bound_to_loopback() if runtime.exists() else True


def data_root() -> Path | None:
    """The configured allow-root for corpus paths, or ``None`` if unset."""
    raw = os.environ.get(DATA_ROOT_ENV, "").strip()
    return Path(raw).expanduser().resolve() if raw else None


def local_folder_setting(key: str, default: str = "") -> str:
    """A folder committed by a local editor. A hosted session cannot supply one."""
    if not local_filesystem_enabled():
        return ""
    folder = st.session_state.get(key, default)
    if not isinstance(folder, str) or "\x00" in folder:
        return ""
    return str(folder).strip()


def resolve_data_dir(root: str) -> str:
    """Resolve a possibly-relative data dir against the project root.

    Absolute paths (and ``~``) are used verbatim; a relative path is joined to
    the project root so it resolves no matter where the server was launched from
    (otherwise a cwd other than the repo root reads as "No data found"). A blank
    stays blank (the loader then shows its missing-data note).

    When ``SCANPATH_DATA_ROOT`` is set, the result is confined to that subtree:
    a path resolving outside it — including via ``..`` or a symlink, since
    the comparison is on the *resolved* path — collapses to the root itself
    rather than being passed through to a stat or a download."""
    text = (root or "").strip()
    if not text:
        return text
    expanded = Path(text).expanduser()
    # Unchanged when no allow-root is configured: absolute paths pass through
    # verbatim (resolving them would rewrite a symlinked data dir in the "Found
    # in `…`" line), relative ones anchor to the project root.
    literal = expanded if expanded.is_absolute() else (_project_root() / expanded)
    allow_root = data_root()
    if allow_root is None:
        return str(literal if expanded.is_absolute() else literal.resolve())
    # The containment test is on the *resolved* path, so `..` and symlinks are
    # caught rather than string-matched.
    if not literal.resolve().is_relative_to(allow_root):
        return str(allow_root)
    return str(literal)


#: How long a 📁 click may wait for the user to pick a folder.
_FOLDER_PICKER_TIMEOUT_S = 600


_MACOS_PICKER = 'POSIX path of (choose folder with prompt "Choose a folder")'


# STA + a TopMost owner form, or the dialog opens behind the browser; UTF-8 so a
# folder name outside the console's code page comes back intact.
_WINDOWS_PICKER = (
    "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
    "Add-Type -AssemblyName System.Windows.Forms; "
    "$d = New-Object System.Windows.Forms.FolderBrowserDialog; "
    "$o = New-Object System.Windows.Forms.Form -Property @{TopMost = $true}; "
    "if ($d.ShowDialog($o) -eq 'OK') { [Console]::Out.Write($d.SelectedPath) }"
)


_TK_PICKER = (
    "import tkinter as tk; from tkinter import filedialog; "
    "r = tk.Tk(); r.withdraw(); r.wm_attributes('-topmost', 1); "
    "print(filedialog.askdirectory() or '', end='')"
)


def _folder_picker_command() -> list[str] | None:
    """The command that shows this OS's folder dialog and prints the pick.

    The dialog runs in a child process. In-process tkinter would run on
    Streamlit's script thread, and macOS refuses to open a window off the main
    thread — it aborts the whole server (``NSWindow should only be instantiated
    on the main thread``), so one 📁 click would take the app down. A child has
    its own main thread, and whatever it does cannot reach the server. The
    OS's own dialog comes first; tkinter is the fallback for a Linux desktop
    without zenity or kdialog, and never in the desktop bundle, which ships no
    tkinter and whose ``sys.executable`` is the app itself. ``None`` when there
    is none."""
    if sys.platform == "darwin":
        return ["osascript", "-e", _MACOS_PICKER] if shutil.which("osascript") else None
    if sys.platform == "win32":
        shell = shutil.which("powershell") or shutil.which("pwsh")
        if shell:
            return [shell, "-NoProfile", "-STA", "-Command", _WINDOWS_PICKER]
    elif shutil.which("zenity"):
        return ["zenity", "--file-selection", "--directory"]
    elif shutil.which("kdialog"):
        return ["kdialog", "--getexistingdirectory"]
    if getattr(sys, "frozen", False):
        return None
    return [sys.executable, "-c", _TK_PICKER]


def pick_directory_dialog() -> str | None:
    """Open a native folder picker and return the chosen path, or None.

    Only works when the app runs on a machine with a display (a locally-run
    app). Returns None — and never raises — on a headless host, with no dialog
    to run, or on a cancelled dialog, so the text input stays the portable
    fallback. The dialog is a child process (:func:`_folder_picker_command`);
    this blocks until it closes.

    Refuses outright on a shared deployment. Degrading to None on a headless
    host is not enough — on a host that *does* have a display, a remote
    visitor clicking 📁 pops a modal dialog on the server's own desktop and blocks
    the thread until someone there dismisses it."""
    if not local_filesystem_enabled():
        return None
    command = _folder_picker_command()
    if command is None:
        return None
    try:
        done = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_FOLDER_PICKER_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    # A cancel exits non-zero (osascript, zenity, kdialog) or prints nothing.
    chosen = done.stdout.strip() if done.returncode == 0 else ""
    # osascript's POSIX path ends in "/"; keep a bare root as it is.
    return (chosen.rstrip("/\\") or chosen) if chosen else None


def _dataset_dir_input(
    cfg: DeltaGenerator,
    *,
    default_dir: str,
    dir_help: str,
    structure_md: str,
    key_prefix: str,
) -> str:
    """Data-location input + a native **Browse…** button + an Expected-files note.

    Returns the *resolved* directory (relative paths anchored to the project
    root, so the found/download status is correct regardless of cwd). A
    "📁 Browse…" button opens a native folder dialog when available (local app)
    and writes the pick back into the text input; it's silently skipped on a
    headless host, where the text box is the only control."""
    dir_key = f"{key_prefix}_dir"
    # On a shared deployment the path box is a path-existence oracle, so it
    # isn't rendered at all — the location comes from the server's environment.
    if not local_filesystem_enabled():
        configured = _dataset_folder(key_prefix, default_dir)
        cfg.caption(
            f"Reading from the server's configured data location: `{configured}`"
        )
        with cfg.expander("Expected files", expanded=False):
            st.markdown(structure_md)
        return configured
    # A prior Browse pick is applied before the widget instantiates (assigning a
    # widget-backed key inline after render is unreliable — see the source picker).
    picked = st.session_state.pop(f"{dir_key}_picked", None)
    if picked:
        st.session_state[dir_key] = picked
    # A box still showing the default it was given follows a new
    # Download folder; one the user edited keeps what they typed.
    seeded_key = f"{dir_key}_default"
    seeded = st.session_state.get(seeded_key)
    if (
        seeded is not None
        and seeded != default_dir
        and st.session_state.get(dir_key) == seeded
    ):
        st.session_state[dir_key] = default_dir
    st.session_state[seeded_key] = default_dir
    # Seeded rather than `value=`-ed: the two writes above go through session
    # state, and passing both makes Streamlit warn.
    st.session_state.setdefault(dir_key, default_dir)
    text_col, browse_col = cfg.columns([4, 1])
    edit_model(
        text_col.text_input,
        "Data directory",
        help=dir_help,
        key=dir_key,
    )
    # Vertical-align the button with the input (past its label).
    browse_col.markdown("<div style='height:1.7em'></div>", unsafe_allow_html=True)
    if browse_col.button(
        # Named for screen readers; the folder icon is all that shows.
        f"{ICONS['folder']} {spoken('Choose the data folder')}",
        wrap=True,
        key=f"{key_prefix}_browse",
        help="Browse for a folder",
    ):
        chosen = pick_directory_dialog()
        if chosen:
            st.session_state[f"{dir_key}_picked"] = chosen
            st.rerun()
        else:
            cfg.caption("Enter or paste the folder path.")
    resolved = _dataset_folder(key_prefix, default_dir)
    # A relative entry such as the default `data/PoTeC` resolves against the
    # checkout, or in an installed copy against the per-user data home — on
    # Windows `%LOCALAPPDATA%`, a folder the box never names, so a finished
    # download would look lost. Name the folder it actually means.
    if resolved and resolved != st.session_state[dir_key]:
        cfg.caption(f"Full path: `{resolved}`")
    with cfg.expander("Expected files", expanded=False):
        st.markdown(structure_md)
    return resolved


def _dataset_folder(key_prefix: str, default_dir: str) -> str:
    """The folder :func:`_dataset_dir_input` would resolve, without drawing it.

    The dataset table states every row's status, and a corpus that is not open
    has no loader running to draw its location box. This reads the same state
    the box keeps — a typed path, else the default, which a box still showing
    its old seeded default follows — and resolves it the same way, so the row
    and the loader can never disagree about where the files are.
    """
    if not local_filesystem_enabled():
        return str(data_root()) if data_root() else resolve_data_dir(default_dir)
    dir_key = f"{key_prefix}_dir"
    typed = local_folder_setting(dir_key, default_dir)
    if typed == st.session_state.get(f"{dir_key}_default"):
        typed = default_dir
    return resolve_data_dir(typed)


def _potec_folder() -> str:
    return _dataset_folder("potec", download_target(POTEC_DEFAULT_DIR))


def _onestop_public_folder() -> str:
    """The OSF OneStop folder, which every regime's dataset shares."""
    return _dataset_folder(
        "onestop_public", download_target(ONESTOP_PUBLIC_DEFAULT_DIR)
    )


def _meco_folder() -> str:
    """The MECO folder, which every release's dataset shares."""
    return _dataset_folder("meco", download_target(MECO_PUBLIC_DEFAULT_DIR))


def _meco_files_present(release: str) -> bool:
    from scanpath_studio import datasets

    return datasets.meco_present(_meco_folder(), release=release)


def _meco_download_files(release: str) -> list[Path]:
    from scanpath_studio import datasets

    return datasets.meco_files(_meco_folder(), release=release)


def _potec_files_present() -> bool:
    from scanpath_studio import datasets

    return datasets.potec_present(_potec_folder())


def _onestop_files_present(regime: str) -> bool:
    from scanpath_studio import datasets

    root = _onestop_public_folder()
    parts = datasets.onestop_regime_parts(regime)
    return datasets.onestop_present(root, regime=regime, parts=parts)


def _potec_download_files() -> list[Path]:
    from scanpath_studio import datasets

    return datasets.potec_files(_potec_folder())


def _onestop_download_files(regime: str) -> list[Path]:
    from scanpath_studio import datasets

    parts = datasets.onestop_regime_parts(regime)
    return datasets.onestop_files(_onestop_public_folder(), regime=regime, parts=parts)


# Session slot describing a data source the user selected but that
# isn't available locally. Written by `_dataset_access_status` (and the bundle
# sources) on the run it happens, read + cleared by `_render_dataset_unavailable`
# in the main area — and dropped at the start of every full run, so a
# run that returns early never passes it on. Kept out of the loader return
# value so the loaders can keep falling back to the demo corpus and the app
# stays usable.
UNAVAILABLE_KEY = "_dataset_unavailable"


#: Whether this run is showing the demo *in place of* the selected
#: corpus. Cleared at the start of every full run and set with the note above
#: (which is consumed before the dataset table draws), so it describes this run
#: on every path, early returns included; a fragment rerun of the table reads
#: the last full run's answer. The table reads it so the demo's rows are never
#: counted as that corpus' "loaded" figures.
PLACEHOLDER_SHOWN_KEY = "_dataset_placeholder_shown"


class UnavailableNote(TypedDict, total=False):
    """What the main area says about a dataset it couldn't load
    (`note_dataset_unavailable`)."""

    label: Required[str]
    reason: Required[str]
    action: Required[str]
    root: str | None
    size_hint: str
    download: Callable[[str], object] | None
    key_prefix: str
    switch_to_demo: bool
    offline_hint: str


def note_dataset_unavailable(**note: Unpack[UnavailableNote]) -> None:
    """Record that ``label`` couldn't be loaded, for the main-area empty state.

    ``switch_to_demo``: nothing can be done about it from here (this server
    doesn't download), so rather than leave the corpus selected over the demo's
    trials, the run switches the picker to the demo itself
    (`_switch_missing_corpus_to_demo`).

    ``offline_hint``: what to do when the download fails, in place of the
    generic advice to copy the files into the folder the panel names.
    """
    st.session_state[PLACEHOLDER_SHOWN_KEY] = True
    st.session_state[UNAVAILABLE_KEY] = dict(
        label=note["label"],
        reason=note["reason"],
        action=note["action"],
        root=note.get("root"),
        size_hint=note.get("size_hint", ""),
        download=note.get("download"),
        key_prefix=note.get("key_prefix", ""),
        switch_to_demo=note.get("switch_to_demo", False),
        offline_hint=note.get("offline_hint", ""),
    )


def _stop_download(task_key: tuple[Any, ...]) -> None:
    """Stop on a download card — the transfer ends at its next chunk."""
    progress.cancel(task_key)


def download_with_card(
    slot: DeltaGenerator,
    download: Callable[[str], object],
    root: str,
    *,
    label: str,
    key: str,
) -> None:
    """Run ``download(root)`` under a card with a Stop button."""
    task_key = ("download", loading.session_id(), key)
    with loading.card(
        slot,
        key=f"download_{key}",
        title=f"Downloading {label}",
        task_key=task_key,
        cancel=loading.Cancel("Stop download", _stop_download, args=(task_key,)),
    ):
        try:
            download(root)
        finally:
            # Finished or stopped part way, the folder holds other files now.
            forget_files_present()


def download_now(fetch: Callable[[], None], *, offline: str) -> str:
    """Act on a ⬇ Download now click: run ``fetch`` (`download_with_card`),
    then rerun, so the next run reads the files. When the download fails,
    return the message to show in its place: the error, and ``offline``, what
    to do without the network."""
    # The download is a wait of its own. Take the dataset card and the
    # skeleton down first, or they hide the button and its card while
    # describing a step that isn't what is running.
    loading.release_page()
    try:
        fetch()
    except (OSError, ValueError) as exc:
        return f"Download failed: {exc}\n\nOffline? {offline}"
    st.rerun()


def download_sample_data(_root: str) -> None:
    """⬇ Download for the sample data, which has one folder of its own."""
    from scanpath_studio import datasets

    datasets.download_sample_data()


def sample_data_offline_hint(*, named_above: bool) -> str:
    """How to put the sample data in place by hand when its download fails.

    The folder is the one ``named_above`` on screen, else spelled out where
    local folders are the user's own. The files may sit in it directly or in
    the one folder an unzip tool makes for the archive
    (`sample_store.sample_folder` reads either).
    """
    folder = f"the `{sample_store.ARCHIVE_TAG}` folder in the download folder"
    if named_above:
        folder = f"the `{sample_store.ARCHIVE_TAG}` folder named above"
    elif local_filesystem_enabled():
        folder = f"`{sample_store.download_folder()}`"
    return (
        f"Download {sample_store.ARCHIVE_URL} on another computer, then unzip "
        f"it into {folder}."
    )


def sample_data_download_button(host: DeltaGenerator, *, key: str) -> None:
    """⬇ Download now for the sample data, under a control that offers the
    demo while another dataset is open (Compare's scanpath B and the ones
    after it). The main area's download (`download_now`): its rerun finds
    the demo ready, with the open dataset and the control's choice kept."""
    clicked = host.button(
        "⬇ Download now",
        key=f"{key}_download",
        help="Download the sample data "
        f"({sample_store.ARCHIVE_SIZE / 1e6:.1f} MB) once; later loads read it "
        "from this computer.",
    )
    slot = host.empty()
    if clicked:
        host.error(
            download_now(
                partial(
                    download_with_card,
                    slot,
                    download_sample_data,
                    "",
                    label=dataset_display_name(DEMO_CHOICE),
                    key=key,
                ),
                offline=sample_data_offline_hint(named_above=False),
            )
        )


class _CorpusAccess(TypedDict, total=False):
    """A public corpus' files, as its loader found them (`_dataset_access_status`)."""

    root: Required[str]
    present: Required[bool]
    download: Required[Callable[[str], object]]
    size_hint: str
    key_prefix: str
    label: str


def _dataset_access_status(
    cfg: DeltaGenerator, **access: Unpack[_CorpusAccess]
) -> bool:
    """Found / missing status + a **Download** button.

    Returns ``True`` when the corpus is present on disk (ready to load). When
    it's missing, renders a Download button that fetches the files with
    ``download`` then reruns — the next run loads from disk with no
    re-download, and an already-downloaded corpus never re-checks the network.

    A missing corpus is also recorded for the main-area empty state: the
    data-location line alone is easy to miss when the plot keeps rendering demo
    data.
    """
    root, download = access["root"], access["download"]
    size_hint = access.get("size_hint", "")
    key_prefix = access.get("key_prefix", "")
    label = access.get("label", "This dataset")
    if access["present"]:
        cfg.success(f"Found in `{root}`")
        return True
    cfg.info(
        f"Not downloaded yet{f' ({size_hint})' if size_hint else ''}. "
        f"**Download** saves it to `{root}`."
    )
    # Fetching writes tens-to-hundreds of MB into a browser-supplied path. On
    # a shared deployment that's a remote visitor filling the server's disk, so
    # the corpus has to be placed by whoever runs it.
    if not local_filesystem_enabled():
        cfg.caption(
            "This server doesn't download datasets. Open it in the desktop app "
            "or a pip install, where it downloads in one click. If you run this "
            "server yourself, put the corpus in its data location, or start it "
            "with `SCANPATH_LOCAL_FS=1` on a trusted network."
        )
        note_dataset_unavailable(
            label=label,
            reason="this server doesn't download datasets.",
            action=f"[Install Scanpath Studio ↗]({install_url()}) to open it on "
            "your computer, where it downloads once, in one click",
            switch_to_demo=True,
        )
        return False
    note_dataset_unavailable(
        label=label,
        reason="it hasn't been downloaded yet.",
        action="Download it once; later loads read it from disk",
        root=root,
        size_hint=size_hint,
        download=download,
        key_prefix=key_prefix,
    )
    clicked = cfg.button("⬇ Download", key=f"{key_prefix}_download", type="primary")
    download_slot = cfg.empty()
    if clicked:
        # As for the main area's ⬇ Download now — the dataset card must
        # not cover the download with a step that isn't what is running.
        loading.release_page()
        try:
            download_with_card(
                download_slot, download, root, label=label, key=key_prefix
            )
        except (OSError, ValueError) as exc:
            cfg.error(f"Download failed: {exc}. Check your connection and retry.")
            return False
        st.rerun()
    return False


def _load_potec_source(
    location_host: DeltaGenerator | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Location controls + loader for the PoTeC corpus data source.

    PoTeC can't be loaded through the generic Upload flow (trial/word ids live
    in filenames, fixation coordinates come from a separate character-AoI
    file), so this dedicated source wraps ``datasets.potec_raw_frames``. The
    returned raw frames go through the same normalization as an upload, so the
    Column-mapping panels still appear and stay overridable. The whole
    corpus loads — narrow it with the **Narrow by** trial filters.

    ``location_host`` is the data-location sub-slot (a plain container when
    called without one).
    """
    from scanpath_studio import datasets

    loc = location_host if location_host is not None else st.container()
    root = _dataset_dir_input(
        loc,
        default_dir=download_target(POTEC_DEFAULT_DIR),
        dir_help="The folder that holds the PoTeC files, or that **Download** "
        "fills. A clone of github.com/DiLi-Lab/PoTeC works.",
        structure_md=_POTEC_STRUCTURE_MD,
        key_prefix="potec",
    )
    present = datasets.potec_present(root)
    _remember_files_present(POTEC_CHOICE, root, present=present)
    ready = _dataset_access_status(
        loc,
        root=root,
        present=present,
        download=datasets.download_potec,
        size_hint=_POTEC_DOWNLOAD_SIZE,
        key_prefix="potec",
        label=POTEC_CHOICE,
    )
    if not ready:
        return load_sample_data()
    try:
        return data_source.editable_public_frames(
            data_source.Public(POTEC_CHOICE), root
        )
    except (FileNotFoundError, ValueError, OSError) as exc:
        loc.error(
            f"Couldn't load PoTeC from `{root}`: {exc}. Check it holds the "
            "**Expected files**."
        )
        return pd.DataFrame(), pd.DataFrame()


def _load_onestop_regime_source(
    location_host: DeltaGenerator | None = None, *, regime: str
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Loader for one OneStop regime's dataset — every part, from OSF.

    Each reading regime is its own entry in the dataset table, so there are no
    source options to pick: the regime is the dataset, and it holds all of that
    regime's parts (`datasets.onestop_regime_parts`), each part its own trial.
    The reports are the public OSF release, downloaded once into one folder the
    four regimes share (the parts other than Paragraph are the same files for
    all of them). They share the bundled demo's schema, so the raw frames go
    through the normal normalization pipeline and the Column-mapping panels
    still appear. Distinct from the env-var "OneStop (local export)" source.

    ``location_host`` is the data-location sub-slot.
    """
    from scanpath_studio import datasets

    loc = location_host if location_host is not None else st.container()
    parts = datasets.onestop_regime_parts(regime)
    root = _dataset_dir_input(
        loc,
        # Under the one Download folder every public corpus shares.
        default_dir=download_target(ONESTOP_PUBLIC_DEFAULT_DIR),
        dir_help="The folder to download the OneStop reports into. They stay "
        "there, so only the first load downloads them. The four OneStop datasets "
        "can share it.",
        structure_md=_onestop_structure_md(regime),
        key_prefix="onestop_public",
    )
    present = datasets.onestop_present(root, regime=regime, parts=parts)
    _remember_files_present(ONESTOP_REGIME_CHOICES[regime], root, present=present)
    ready = _dataset_access_status(
        loc,
        root=root,
        present=present,
        download=lambda r: datasets.download_onestop(r, regime=regime, parts=parts),
        size_hint=f"{2 * len(parts)} OSF reports, hundreds of MB each",
        # Per regime: two regimes' Download buttons must not share a key.
        key_prefix=f"onestop_{regime}",
        label=picker_name_for(ONESTOP_REGIME_CHOICES[regime]),
    )
    if not ready:
        return load_sample_data()
    try:
        return data_source.editable_public_frames(
            data_source.Public(ONESTOP_REGIME_CHOICES[regime]), root
        )
    except (FileNotFoundError, ValueError, OSError) as exc:
        loc.error(
            f"Couldn't load OneStop from `{root}`: {exc}. Check it holds the "
            "**Expected files**."
        )
        return pd.DataFrame(), pd.DataFrame()


def _load_meco_release_source(
    location_host: DeltaGenerator | None = None, *, release: str
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Loader for one MECO release's dataset, from OSF.

    Each release (reader group and wave) is its own entry in the dataset
    table, holding every lab of that release. Its two reports download once
    into one folder the four releases share; the first load builds the tables
    from them (`datasets.meco_raw_frames`).

    ``location_host`` is the data-location sub-slot.
    """
    from scanpath_studio import datasets

    loc = location_host if location_host is not None else st.container()
    choice = MECO_RELEASE_CHOICES[release]
    root = _dataset_dir_input(
        loc,
        default_dir=download_target(MECO_PUBLIC_DEFAULT_DIR),
        dir_help="The folder to download the MECO reports into. They stay "
        "there, so only the first load downloads them. The four MECO datasets "
        "can share it.",
        structure_md=_meco_structure_md(release),
        key_prefix="meco",
    )
    present = datasets.meco_present(root, release=release)
    _remember_files_present(choice, root, present=present)
    ready = _dataset_access_status(
        loc,
        root=root,
        present=present,
        download=lambda r: datasets.download_meco(r, release=release),
        size_hint=human_size(meco_download_bytes([release])),
        # Per release: two releases' Download buttons must not share a key.
        key_prefix=f"meco_{release}",
        label=picker_name_for(choice),
    )
    if not ready:
        return load_sample_data()
    try:
        return data_source.editable_public_frames(data_source.Public(choice), root)
    except (FileNotFoundError, ValueError, OSError) as exc:
        loc.error(
            f"Couldn't load MECO from `{root}`: {exc}. Check it holds the "
            "**Expected files**."
        )
        return pd.DataFrame(), pd.DataFrame()


# A `files_present` check that trips over a malformed file must degrade to "not
# here", not crash the app: `KeyError` is in here because it escapes the usual IO
# triple.
MANIFEST_ERRORS = (FileNotFoundError, ValueError, OSError, KeyError)


def picker_name_for(choice: str, registry: dict[str, Any] | None = None) -> str:
    """Exactly the name the **Data source** picker renders for ``choice``.

    Anything that tells a user to "select X" must quote this, not the registry
    key. The two differ: the picker shows the entry's `short`, so *"PoTeC —
    Potsdam Textbook Corpus"* is offered as *"PoTeC"*, and a built-in source
    by its `BUILTIN_SHOWN_NAMES` entry (the demo as *"Sample data"*). A remedy
    naming a string that appears nowhere in the list is worse than no remedy —
    the reader hunts for it and concludes the app is broken.

    Pass ``registry`` when formatting a list of options, so one run formats
    every option against **one** snapshot. Re-resolving per option lets an
    option's rendered text change underneath a widget mid-run, and Streamlit
    finds the selected value's formatted form no longer among its own options.
    """
    spec = (registry if registry is not None else public_dataset_registry()).get(choice)
    if spec is None:
        return BUILTIN_SHOWN_NAMES.get(choice, choice)
    return str(spec.get("short") or choice)


# Registry behind the "Public datasets" source: label → loader (renders its own
# data-location controls and returns raw, pre-normalization frames), the corpus'
# presentation-monitor size (canvas default for true-to-scale rendering; None to
# estimate from data extents), and a little presentation metadata (a short name
# for the picker, plus language / size / description / home link shown as a
# caption). To add a corpus: write a loader in datasets.py, wrap it in a
# `_load_*_source` function above, and add one entry here — the
# searchable picker scales as the catalogue grows.

#: A regime dataset's ``?source=`` token → its registry label.
ONESTOP_REGIME_TOKEN_CHOICES = {
    token: ONESTOP_REGIME_CHOICES[regime]
    for regime, token in ONESTOP_REGIME_SOURCE_TOKENS.items()
}


#: What each OneStop regime's dataset says about itself.
_ONESTOP_REGIME_DESCRIPTIONS = {
    "ordinary": "native English speakers reading Guardian articles for "
    "comprehension, without seeing the question first.",
    "information_seeking": "native English speakers reading Guardian articles "
    "after seeing the question they will answer.",
    "repeated": "native English speakers reading a paragraph for the second "
    "time, without seeing the question first.",
    "information_seeking_repeated": "native English speakers reading a "
    "paragraph for the second time, after seeing the question.",
}


#: Each regime's figures, counted from the reports at the OSF version
#: `datasets` pins, through this app's own load (every part, as the regime's
#: dataset loads them) and `_dataset_counts`. The corpus
#: publishes figures for the whole release only, so these are measured, not
#: quoted; the pin is what makes them stay true. A regime not listed has not been
#: counted yet and fills in once it is opened. Recount after a pipeline change
#: that moves trials, texts or screens.
_ONESTOP_REGIME_COUNTS: dict[str, dict[str, int]] = {
    "ordinary": {
        "Participants": 180,
        "Texts": 330,
        "Trials": 10078,
        "Screens": 52369,
        "Words": 2096092,
        "Fixations": 2085412,
    },
    "information_seeking": {
        "Participants": 180,
        "Texts": 330,
        "Trials": 10080,
        "Screens": 62459,
        "Words": 2191989,
        "Fixations": 1944158,
    },
    "repeated": {
        "Participants": 180,
        "Texts": 324,
        "Trials": 1944,
        "Screens": 10080,
        "Words": 399394,
        "Fixations": 296202,
    },
    "information_seeking_repeated": {
        "Participants": 180,
        "Texts": 324,
        "Trials": 1944,
        "Screens": 12023,
        "Words": 416956,
        "Fixations": 260190,
    },
}


def _onestop_regime_entry(regime: str) -> dict[str, Any]:
    """The registry entry for one OneStop regime's dataset.

    ``published_counts`` are this regime's own, measured
    (:data:`_ONESTOP_REGIME_COUNTS`) — never the whole release's, which no single
    regime holds.
    """
    label = ONESTOP_REGIME_LABELS[regime]
    counts = _ONESTOP_REGIME_COUNTS.get(regime)
    extra = (
        dict(
            published_counts=counts,
            published_counts_source=(
                "Counted from the OSF reports at the version this release pins, "
                "by this app's own load of every part of the regime."
            ),
        )
        if counts
        else {}
    )
    return dict(
        **extra,
        loader=partial(_load_onestop_regime_source, regime=regime),
        # One of OneStop's datasets, listed as one corpus in the library.
        family="onestop",
        variant=label,
        # The dataset table's Status, for a row that is not open.
        files_present=partial(_onestop_files_present, regime),
        # Where those files are, and which they are: *Saved work*
        # lists the download and can delete it.
        folder=_onestop_public_folder,
        download_files=partial(_onestop_download_files, regime),
        downloadable=True,
        # OneStop presentation monitor (full-screen px coords).
        monitor=ONESTOP_MONITOR,
        # Distinct per regime: `short` is the stable identifier a Share link's
        # corpus slug and the code snippet are derived from.
        short=PUBLIC_CORPUS_NAMES[ONESTOP_REGIME_CHOICES[regime]],
        onestop_regime=regime,
        language="English (L1)",
        size=f"{label} · all screens, from the OSF release",
        description=f"OneStop Eye Movements, {label.lower()}: "
        f"{_ONESTOP_REGIME_DESCRIPTIONS[regime]}",
        link="https://github.com/lacclab/OneStop-Eye-Movements",
    )


#: What each MECO release's dataset says about itself.
_MECO_RELEASE_DESCRIPTIONS = {
    "l1_wave1": "native readers in 13 labs, each reading 12 encyclopedic texts in "
    "its own language, five translated from shared English originals and seven "
    "written locally on the same topics (Dutch, English, Estonian, Finnish, "
    "German, Greek, Hebrew, Italian, Korean, Norwegian, Russian, Spanish, "
    "Turkish).",
    "l1_wave2": "native readers in 16 labs, each reading 12 encyclopedic texts in "
    "its own language, five translated from shared English originals and seven "
    "written locally on the same topics (Basque, Brazilian Portuguese, "
    "simplified and traditional Chinese, Danish, English, German, Hindi, "
    "Icelandic, Norwegian, Russian, Serbian, Spanish, Turkish).",
    "l2_wave1": "readers of English as a second language in 12 labs, all reading "
    "the same 12 English texts in the session where they also read MECO's L1 "
    "texts.",
    "l2_wave2": "readers of English as a second language in 16 labs, all reading "
    "the same 12 English texts in the session where they also read MECO's L1 "
    "texts.",
}

#: The labs a release's word boxes cannot be rebuilt for: their reports do
#: not say which letter or line each fixation fell on.
_MECO_LABS_WITHOUT_BOXES = {"l2_wave2": "ch_s"}


def _meco_release_entry(release: str) -> dict[str, Any]:
    """The registry entry for one MECO release's dataset."""
    label = MECO_RELEASE_LABELS[release]
    note = (
        "Word boxes are rebuilt, not recorded: MECO publishes none, so each "
        "word's box is placed from the letter cells its readers' fixations "
        "were assigned to. Fixations are drawn where they were recorded, on a "
        "1920 × 1080 px screen: the reports don't record each lab's monitor, "
        "and every lab's text fits that one."
    )
    if lab := _MECO_LABS_WITHOUT_BOXES.get(release):
        note += (
            f" The {lab} lab's report does not say which letter each fixation "
            "fell on, so its texts have no word boxes."
        )
    counts = _MECO_RELEASE_COUNTS.get(release)
    extra = (
        dict(
            published_counts=counts,
            published_counts_source=(
                "Counted from the OSF reports at the version this release pins, "
                "by this app's own load."
            ),
        )
        if counts
        else {}
    )
    return dict(
        **extra,
        loader=partial(_load_meco_release_source, release=release),
        family="meco",
        variant=label,
        files_present=partial(_meco_files_present, release),
        folder=_meco_folder,
        download_files=partial(_meco_download_files, release),
        downloadable=True,
        download_size=human_size(meco_download_bytes([release])),
        # The schema `load_meco` uses, so the app's Trial ID is the headless
        # one: reader + text.
        declared_schemas=(MECO_WORD_SCHEMA, MECO_FIX_SCHEMA),
        # Not a recorded monitor: the canvas every lab's text fits, so the
        # screen reads as assumed (an overlay of two MECO readings is
        # cautioned like any two assumed screens).
        monitor=MECO_CANVAS,
        monitor_assumed=True,
        short=PUBLIC_CORPUS_NAMES[MECO_RELEASE_CHOICES[release]],
        meco_release=release,
        language="Multilingual (L1)" if release.startswith("l1") else "English (L2)",
        size=f"{label} · every lab, from the OSF release",
        description=f"MECO, {label}: {_MECO_RELEASE_DESCRIPTIONS[release]}",
        link="https://meco-read.com",
        reading_note=note,
    )


#: Each release's figures, counted from the reports at the OSF version
#: `datasets` pins, through this app's own load and `_dataset_counts`.
_MECO_RELEASE_COUNTS: dict[str, dict[str, int]] = {
    "l1_wave1": {
        "Participants": 580,
        "Texts": 156,
        "Trials": 5240,
        "Words": 855425,
        "Fixations": 1197535,
    },
    "l1_wave2": {
        "Participants": 654,
        "Texts": 192,
        "Trials": 7540,
        "Words": 1309950,
        "Fixations": 1885819,
    },
    "l2_wave1": {
        "Participants": 542,
        "Texts": 144,
        "Trials": 6501,
        "Words": 898129,
        "Fixations": 1211338,
    },
    "l2_wave2": {
        "Participants": 663,
        "Texts": 192,
        "Trials": 7755,
        "Words": 1022513,
        "Fixations": 1415138,
    },
}


#: Corpora published as several datasets, one per variant. A registry entry
#: joins one by naming it as its ``family``, with its ``variant`` label. The
#: Dataset library and the docs list the corpus once, and the library asks for
#: the variant when it is opened; everywhere else (the picker, links, settings
#: files, annotations) each variant is a dataset of its own.
#: ``published_counts`` holds what does not add up over the variants;
#: `dataset_table.catalogue_entries` sums the rest.
PUBLIC_DATASET_FAMILIES: dict[str, dict[str, object]] = {
    "onestop": dict(
        name="OneStop Eye Movements",
        short="OneStop",
        variant_kind="reading regime",
        language="English (L1)",
        link="https://github.com/lacclab/OneStop-Eye-Movements",
        license="CC BY 4.0 (texts: CC BY-SA 4.0)",
        provides="Fixations, word boxes, per-word reading measures and "
        "linguistic annotations, for every screen of a trial. One dataset per "
        "reading regime: " + ", ".join(ONESTOP_REGIME_LABELS.values()) + ".",
        download_size=human_size(onestop_download_bytes(ONESTOP_REGIME_CHOICES)),
        published_counts={"Participants": 360, "Texts": 330},
        published_counts_source=(
            "Participants from the OneStop paper (Berzak et al. 2025). Texts are "
            "the 330 each first-reading regime covers. Trials and fixations add "
            "up the four reading regimes' own counts."
        ),
    ),
    "meco": dict(
        name="MECO — Multilingual Eye-movement Corpus",
        short="MECO",
        variant_kind="reader group and wave",
        language="Multilingual",
        link="https://meco-read.com",
        provides="Fixations with their recorded positions, and word boxes "
        "rebuilt from them. One dataset per reader group and wave: "
        + ", ".join(MECO_RELEASE_LABELS.values())
        + ".",
        download_size=human_size(meco_download_bytes(MECO_RELEASE_CHOICES)),
        published_counts_source=(
            "Trials, words and fixations add up the four releases' own counts. "
            "Readers and texts are not added up: the same texts recur across "
            "releases, and a reader can be in more than one."
        ),
    ),
}


#: PoTeC's files on disk once downloaded: the OSF archive, extracted, and the
#: AOI files from its repository.
_POTEC_DOWNLOAD_SIZE = "~45 MB"


PUBLIC_DATASET_REGISTRY: dict[str, Any] = {
    POTEC_CHOICE: dict(
        loader=_load_potec_source,
        files_present=_potec_files_present,  # the dataset table's Status
        folder=_potec_folder,  # where those files are
        download_files=_potec_download_files,  # and which they are
        downloadable=True,
        download_size=_POTEC_DOWNLOAD_SIZE,
        provides="Fixations and word boxes. Fixation positions are "
        "reconstructed from the character each fixation landed on.",
        # The schema `load_potec` uses, so the app's Trial ID is the headless
        # one: reader + text, not the text name every reader shares.
        declared_schemas=(POTEC_WORD_SCHEMA, POTEC_FIX_SCHEMA),
        monitor=POTEC_MONITOR,
        short=PUBLIC_CORPUS_NAMES[POTEC_CHOICE],
        language="German",
        size="75 participants · 12 texts",
        description="Potsdam Textbook Corpus: German experts and novices "
        "reading biology and physics textbook passages.",
        link="https://github.com/DiLi-Lab/PoTeC",
        # What the row shows before anyone opens it.
        published_counts={
            "Participants": 75,
            "Texts": 12,
            "Trials": 900,
            "Words": 142125,
            "Fixations": 404420,
        },
        published_counts_source=(
            "PoTeC's README for participants, texts and trials. Words and "
            "fixations were measured from the released corpus."
        ),
        # Word boxes come from the corpus' own `.ias` character files, but the
        # release discards the recorded screen (x, y) — `datasets._potec_fixations`
        # places each fixation at the centre of the character it names. That is
        # the one provenance fact that changes how a figure is read, so it is
        # the one said on the Data page.
        reading_note="Fixation positions are reconstructed, not recorded: "
        "PoTeC's release keeps no screen coordinates, so each fixation is drawn "
        "at the center of the character it landed on.",
    ),
    # One dataset per reading regime, each holding every part.
    **{
        ONESTOP_REGIME_CHOICES[regime]: _onestop_regime_entry(regime)
        for regime in ONESTOP_REGIME_CHOICES
    },
    # One dataset per reader group and wave, each holding every lab.
    **{
        MECO_RELEASE_CHOICES[release]: _meco_release_entry(release)
        for release in MECO_RELEASE_CHOICES
    },
}


#: The same presentation metadata for the sources that are **not** registry
#: entries — the packaged demo, the synthetic trial, the authoring canvas — so
#: the Data page can answer the same questions about every dataset.
#: Uploads are absent on purpose: nothing here knows anything about them that
#: their own row does not already show.
_BUILTIN_DATASET_ABOUT: dict[str, dict[str, Any]] = {
    DEMO_CHOICE: dict(
        language="English (L1)",
        # The subset `python -m scanpath_studio.update_sample_data` writes. A
        # test recounts these numbers from the files, as it does the counts
        # below.
        description="24 readings by 2 native English speakers of the same 12 "
        "paragraphs from 2 Guardian articles, with fixations, word boxes, "
        "stimulus images and 1,000 Hz raw gaze for every screen, a subset of "
        "OneStop Eye Movements.",
        link="https://github.com/lacclab/OneStop-Eye-Movements",
        # This corpus is pinned with the package (`sample_store`), so its
        # figures are checked against the files themselves — the tests
        # recount them, so regenerating the subset fails a test rather than
        # quietly leaving a stale number in the table.
        published_counts={
            "Participants": 2,
            "Texts": 12,
            "Trials": 24,
            "Screens": 124,
            "Words": 4004,
            "Fixations": 3020,
            "Gaze points": 640_441,
        },
        published_counts_source=(
            "Counted from the files bundled with this release of the package."
        ),
        reading_note="Each reading keeps every screen the reader saw, from the "
        "article's title to the answer feedback, each with the experiment's own "
        "stimulus image. Raw gaze comes from the original recordings for every "
        "screen. Gaps mark samples without a recorded position.",
    ),
    EXAMPLE_CHOICE: dict(
        language="English, Hebrew",
        # Written by `python -m scanpath_studio.example_study`.
        description="Generated readings by six fictional readers, three with "
        "English as their first language (L1) and three with English as their "
        "second (L2), of three short English texts and one Hebrew text, read "
        "for comprehension or skimmed.",
        published_counts={
            "Participants": 6,
            "Texts": 4,
            "Trials": 24,
            "Screens": 48,
            "Words": 1434,
            "Fixations": 1247,
            "Gaze points": 152_314,
        },
        published_counts_source=(
            "Counted from the files bundled with this release of the package."
        ),
        reading_note="Nothing in it was recorded: the app generates every "
        "fixation and gaze sample, for trying the app out, so it shows no real "
        "person's eye movements. Every trial has a passage screen and a question "
        "screen, with gaze sampled at 500 Hz; one reading (p01, ferry) has a "
        "blink and one (p05, maps) drifts down the screen.",
    ),
    ONESTOP_CHOICE: dict(
        language="English (L1)",
        description="OneStop Eye Movements (native English speakers reading "
        "Guardian articles), read from the lab export at `$ONESTOP_DATA_DIR`.",
        link="https://github.com/lacclab/OneStop-Eye-Movements",
        # Seeded from the *public* release, because that is the only
        # figure that can be known before the export on this machine is read.
        # A lab export is a superset — it carries cohorts the public release
        # does not — so this row is the one where loading more than was
        # published is expected rather than alarming; the ⚠️ is then saying
        # "your export is bigger than the public corpus", which is true.
        published_counts={"Participants": 360},
        published_counts_source=(
            "The public release's figure (Berzak et al. 2025). A lab export can "
            "hold more, such as the L2 cohort, which is not in the public "
            "release. Treat this as a minimum."
        ),
    ),
    MANUAL_SAMPLE_CHOICE: dict(
        language="English",
        description="A scanpath drawn by hand over a short English text, "
        "yours to edit.",
    ),
    HEBREW_SAMPLE_CHOICE: dict(
        language="Hebrew",
        description="An editable right-to-left scanpath over a short Hebrew text.",
    ),
    SYNTHETIC_CHOICE: dict(
        language="English",
        description="A hand-built six-word English trial, for checking what a "
        "plot option does.",
        published_counts={
            "Participants": 1,
            "Texts": 1,
            "Trials": 1,
            "Words": 6,
            "Fixations": 9,
        },
        published_counts_source=(
            "Set by how the trial is built: six words on two lines and nine "
            "fixations, one of them outside the text."
        ),
    ),
    AUTHOR_CHOICE: dict(
        description="Type a text and place fixations on it yourself, for "
        "figures that illustrate a pattern rather than report a recording.",
    ),
}


def dataset_about(token: str, registry: dict[str, Any] | None = None) -> dict[str, Any]:
    """What the dataset table knows about one row beyond its counts.

    One lookup for both halves of the catalogue — a public corpus' registry
    entry and the packaged sources' table above — so neither the table's row nor
    the open dataset's section has to care which kind of dataset it is.
    ``language`` feeds the table's filter; ``description``, ``link`` and
    ``reading_note`` are the lines under *What's in the dataset*. Returns ``{}``
    for an upload, which is the honest answer: nothing here knows anything about
    it that its own row does not already show.
    """
    spec = (registry if registry is not None else public_dataset_registry()).get(token)
    if spec:
        # `published_counts` is a dict living in the registry, so it is copied
        # on the way out — everything else here is an immutable string, and a
        # caller that edited this one in place would be editing the catalogue.
        return {
            key: dict(spec[key]) if key == "published_counts" else spec[key]
            for key in (
                "language",
                "description",
                "link",
                "reading_note",
                # The published figures ride this same lookup rather
                # than a second one, so a public corpus and a packaged source
                # answer for themselves the same way — and an upload answers
                # `{}`.
                "published_counts",
                "published_counts_source",
            )
            if spec.get(key)
        }
    about = dict(_BUILTIN_DATASET_ABOUT.get(token) or {})
    if "published_counts" in about:
        about["published_counts"] = dict(about["published_counts"])
    return about


def public_dataset_registry() -> dict[str, Any]:
    """Every public corpus on offer.

    `PUBLIC_DATASET_REGISTRY` is the literal home of the built-in corpora, and
    every consumer calls this instead of reading the dict.
    """
    return dict(PUBLIC_DATASET_REGISTRY)


def public_catalogue(
    registry: Mapping[str, Mapping[str, object]] | None = None,
) -> list[CatalogueEntry]:
    """The public corpora, one entry each: what the Dataset library lists as
    rows and the docs' *Public datasets* table as lines."""
    return dataset_table.catalogue_entries(
        public_dataset_registry() if registry is None else registry,
        PUBLIC_DATASET_FAMILIES,
    )


#: Each public corpus' **Status** by token (`dataset_files_status`), published by
#: `resolve_data_source`: the picker's list follows it, and the Dataset
#: library's rows read it instead of checking the files again.
DATA_SOURCE_STATUS_KEY = "_data_source_status"


#: Whether each public corpus' files are here, by ``(token, folder)``
#: (`dataset_files_present`). Kept for the session: a changed **Data directory** is a
#: folder not asked about yet, a download, a deleted download or a visit to
#: the Dataset library drops every answer (`forget_files_present`), and the
#: open corpus' loader writes the answer its own check gives on every run
#: (`_remember_files_present`).
FILES_PRESENT_KEY = "_sps_public_files_present"


def dataset_display_name(token: str, registry: dict[str, Any] | None = None) -> str:
    """User-facing dataset name without changing the source's stable token."""
    alias = (st.session_state.get(DATASET_ALIASES_KEY) or {}).get(token)
    if alias:
        return str(alias)
    registry = public_dataset_registry() if registry is None else registry
    return picker_name_for(token, registry)


def _sample_data_present() -> bool:
    return sample_store.sample_folder() is not None


#: The bundled datasets whose files may not be on this computer yet, with the
#: registry's status hooks (`dataset_files_status`): the sample data downloads on
#: first use in an installed copy.
BUILTIN_DATASET_FILES: dict[str, dict[str, Any]] = {
    DEMO_CHOICE: dict(files_present=_sample_data_present, downloadable=True),
}


def dataset_files_status(token: str, spec: Mapping[str, Any] | None) -> str:
    """``token``'s **Status** by its files alone — ``""`` when they are here.

    A corpus with files on disk has a ``files_present`` check in its registry
    entry (`dataset_files_present`), and a missing set reads *Not downloaded* where
    the app can fetch it and *Needs setup* where it cannot. A server other
    machines reach fetches nothing and takes no folder, so there a missing set
    reads *Opens in the desktop app*.
    """
    if dataset_files_present(token, spec or {}) is not False:
        return ""
    if token in BUILTIN_DATASET_FILES:
        # Downloaded into a folder of its own, which any server can fetch.
        return dataset_table.NOT_DOWNLOADED
    if not local_filesystem_enabled():
        return dataset_table.OPENS_IN_DESKTOP
    if (spec or {}).get("downloadable"):
        return dataset_table.NOT_DOWNLOADED
    return dataset_table.NEEDS_SETUP


def dataset_files_present(token: str, spec: Mapping[str, Any]) -> bool | None:
    """Whether ``token``'s files are here, by its registry entry's
    ``files_present`` check — path stats only, never a read — or ``None`` for
    a dataset with no files to check.

    Asked once per session and folder (`FILES_PRESENT_KEY`): the resolver asks
    after every corpus on every rerun, and on a network share each check is
    many round trips.
    """
    check = spec.get("files_present")
    if check is None:
        return None
    memo = _files_present_memo()
    key = (token, _corpus_folder(spec))
    if key not in memo:
        try:
            memo[key] = bool(check())
        except MANIFEST_ERRORS:
            memo[key] = False
    return memo[key]


def _corpus_folder(spec: Mapping[str, Any]) -> str:
    """The folder a registry entry's files are looked for in, ``""`` if none."""
    folder = spec.get("folder")
    if not callable(folder):
        return ""
    try:
        return str(folder())
    except MANIFEST_ERRORS:
        return ""


def _files_present_memo() -> dict[tuple[str, str], bool]:
    memo = st.session_state.get(FILES_PRESENT_KEY)
    if isinstance(memo, dict):
        return cast("dict[tuple[str, str], bool]", memo)
    fresh: dict[tuple[str, str], bool] = {}
    st.session_state[FILES_PRESENT_KEY] = fresh
    return fresh


def _remember_files_present(token: str, folder: str, *, present: bool) -> None:
    """Keep what the open corpus' loader found in its folder this run, for the
    picker and the rows that ask after it — the one check made on every run,
    so files put there by hand show as soon as the corpus is opened."""
    present = bool(present)
    memo = _files_present_memo()
    if memo.get((token, folder)) is present:
        return
    memo[(token, folder)] = present
    statuses = st.session_state.get(DATA_SOURCE_STATUS_KEY)
    if isinstance(statuses, dict) and token in statuses:
        spec = public_dataset_registry().get(token)
        st.session_state[DATA_SOURCE_STATUS_KEY] = {
            **statuses,
            token: dataset_files_status(token, spec),
        }


def forget_files_present() -> None:
    """Ask every corpus' files again: a download or a deletion changed them,
    or the Dataset library is being opened, which lists what is here now.

    Compare's dataset options are asked again too, so a corpus is offered as
    B, C or D exactly when **Select dataset** offers it.
    """
    st.session_state.pop(FILES_PRESENT_KEY, None)
    data_source.forget_public_readiness()


def install_url() -> str:
    """The docs' install page, on the channel this build's Help links use."""
    return f"{build_info().docs_url}install/"
