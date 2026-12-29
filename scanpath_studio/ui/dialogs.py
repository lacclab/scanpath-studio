"""The dialog the app has open, or is about to open: one value in one key.

Streamlit opens at most one ``st.dialog`` per run, and a callback cannot open
one at all. So a click *arms* a dialog — :func:`arm` stores one `OpenDialog`
variant, holding exactly what that dialog shows, in `OPEN_DIALOG_KEY` — and a
later point of the run opens it. One key holds one dialog, so arming one
replaces whichever was armed. A post-load check (`LoadedDialog`) is the
exception, a safeguard a click must not drop: one displaced before it opened
waits in `WAITING_DIALOG_KEY`, and :func:`start_run` arms it again on the first
run that starts with no dialog armed. So a control drawn after the post-load
point arms its dialog in its ``on_click``, which runs before :func:`start_run`:
armed from the button's return value instead, its dialog would open in the run
that re-armed a check, after the check, and Streamlit refuses a second dialog.

Each variant opens at exactly one point, by group:

* `PageDialog` — at the top of the page, before the data and figures load
  (``app._show_page_dialog``);
* `TaskGuides` — once the run knows which task guides it can offer
  (``tour.maybe_show_tutorial_library``);
* `LoadedDialog` — once the open dataset has loaded, from what it loaded
  (``app._show_loaded_dialog``);
* `TableDialog` — in the dataset table, a fragment, so the table's own rerun
  opens them (``app.render_dataset_table``);
* `LeaveEditor`, `PresetDialog`, `ResetPlot`, `AnnotateItems` and
  `LeaveSetup` — beside the control that asks, by the editor bar, the rail's
  presets, its Reset button, the figure's data panel and the add-dataset
  wizard.

The first three open once: their opening closes them, and a later full run
does not draw them again. The rest stay armed until a button in them, or their
``on_dismiss`` (✕, Esc, a click outside), closes them; a full run in between
draws them again. `LeaveSetup` has no ``on_dismiss``: every run that finds the
wizard open and the nav on another view arms it, and any other run closes it.

A dialog body is a fragment, so most of its buttons act on their return value
and end in ``reruns.rerun(scope="app")``: a callback inside one reruns the
dialog alone. Session state only; nothing here is written to a link, a
settings file or the recovery cache.
"""

from __future__ import annotations

from dataclasses import dataclass

import streamlit as st

from ..dataio.annotations import Key
from ..dataio.item_annotations import Item

#: The armed dialog, an `OpenDialog`.
OPEN_DIALOG_KEY = "_open_dialog"
#: A `LoadedDialog` another dialog displaced before it opened.
WAITING_DIALOG_KEY = "_waiting_dialog"


@dataclass(frozen=True)
class About:
    """❓ Help → About & citation."""


@dataclass(frozen=True)
class Shortcuts:
    """❓ Help → Keyboard shortcuts."""


@dataclass(frozen=True)
class Feedback:
    """❓ Help → Troubleshooting & feedback, or About's link to it."""


@dataclass(frozen=True)
class Debug:
    """About → App details → Debug: the log drawer."""


@dataclass(frozen=True)
class DeleteDownload:
    """A downloaded public dataset's row → its 🗑. ``token`` is the row's, so a
    corpus of several datasets asks which of them to delete."""

    token: str


@dataclass(frozen=True)
class ClearSaved:
    """Dataset library → Storage settings → *Clear saved session…*."""


@dataclass(frozen=True)
class TaskGuides:
    """❓ Help → Task guides."""


@dataclass(frozen=True)
class DatasetAdded:
    """✅ Add dataset: check the new dataset's Trial ID, then offer the next step."""

    token: str


@dataclass(frozen=True)
class MappingSaved:
    """✏️ Edit dataset → ✅ Save changes: check the Trial ID it now uses."""

    token: str


@dataclass(frozen=True)
class RemoveDataset:
    """A dataset row's 🗑 Remove."""

    token: str


@dataclass(frozen=True)
class UnreachableDataset:
    """A public dataset's row, on a server that can neither find nor fetch it."""

    token: str


@dataclass(frozen=True)
class ChooseVariant:
    """A row that stands for a corpus of several datasets: which one to open,
    or to open and edit (``edit``, the row's ✏️)."""

    token: str
    edit: bool = False


@dataclass(frozen=True)
class LeaveEditor:
    """✏️ Edit dataset with unsaved edits, left by ✕ Cancel or another way.

    ``target`` is the dataset a library row asked to open, ``edit`` whether
    that was the row's ✏️ (its editor opens too), and ``panel`` the inspection
    panel asked for from another view."""

    target: str | None = None
    edit: bool = False
    panel: str | None = None


@dataclass(frozen=True)
class SavePreset:
    """My presets → 💾: name the plot settings on screen."""


@dataclass(frozen=True)
class CustomPreset:
    """Presets → 🛠️ Custom, clicked when it has no figure of its own to
    bring back: where the plot settings are, and saving them as a preset."""


@dataclass(frozen=True)
class DeletePreset:
    """My presets → a preset's 🗑."""

    name: str


@dataclass(frozen=True)
class ResetPlot:
    """The rail's ♻️ Reset."""


@dataclass(frozen=True)
class AnnotateItems:
    """A fixation's or word's *Tags…* in the figure's menu, or the data
    panel's *Annotate* on its selected rows.

    ``reading`` is the annotation store's key, ``items`` the fixations or
    words (`item_annotations.Item`), and ``title`` names them."""

    kind: str
    reading: Key
    items: tuple[Item, ...]
    title: str


@dataclass(frozen=True)
class LeaveSetup:
    """The add-dataset wizard, left for ``destination`` before the dataset is added."""

    destination: str


PageDialog = About | Shortcuts | Feedback | Debug | ClearSaved
LoadedDialog = DatasetAdded | MappingSaved
TableDialog = RemoveDataset | DeleteDownload | UnreachableDataset | ChooseVariant
PresetDialog = SavePreset | CustomPreset | DeletePreset
OpenDialog = (
    PageDialog
    | TaskGuides
    | LoadedDialog
    | TableDialog
    | LeaveEditor
    | PresetDialog
    | ResetPlot
    | AnnotateItems
    | LeaveSetup
)


def armed() -> OpenDialog | None:
    """The armed dialog, or ``None``."""
    dialog = st.session_state.get(OPEN_DIALOG_KEY)
    return dialog if isinstance(dialog, OpenDialog) else None


def arm(dialog: OpenDialog) -> None:
    """Open ``dialog`` where it opens, in place of any other armed dialog.

    A displaced `LoadedDialog` waits for :func:`start_run`; a new one replaces
    any that waits, since it checks the newer frames."""
    if isinstance(dialog, LoadedDialog):
        st.session_state.pop(WAITING_DIALOG_KEY, None)
    elif isinstance(displaced := armed(), LoadedDialog):
        st.session_state[WAITING_DIALOG_KEY] = displaced
    st.session_state[OPEN_DIALOG_KEY] = dialog


def start_run() -> None:
    """Arm the waiting `LoadedDialog`, when the run starts with no dialog armed."""
    if armed() is None and isinstance(
        waiting := st.session_state.pop(WAITING_DIALOG_KEY, None), LoadedDialog
    ):
        st.session_state[OPEN_DIALOG_KEY] = waiting


def close(*kinds: type[OpenDialog]) -> None:
    """Close the armed dialog — only one of ``kinds``, when any are given.

    Called with none, it is the ``on_dismiss`` of a dialog that stays armed."""
    if not kinds or isinstance(armed(), kinds):
        st.session_state.pop(OPEN_DIALOG_KEY, None)
