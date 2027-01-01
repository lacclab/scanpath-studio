"""Scanpaths B, C and D: the readings a comparison draws after A.

One typed value names each of them wherever a comparison is written down or
read back: a settings file, Share's selection, a snippet's view request and
the CLI's and API's saved views. A settings file lists them in order under
``selection.compared``, B first, and `read_compared` is its one reader: the
app's restore, ``render --settings`` and ``figure_from_settings`` all go
through it, so a reading one of them draws is one the others draw too.

Files and links number the readings by position. Only the session keeps a
reading under a slot (`slot`): the ``cmp{slot}_*`` settings and window it
draws with, which stay D's when C has no reading to draw.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ..dataio.experimental_setup import Provenance
from .figure_fields import fixation_window
from .figure_style import COMPARE_SIDE_LETTERS, MAX_COMPARE_SCANPATHS

if TYPE_CHECKING:
    import pandas as pd

    from ..dataio.experimental_setup import SetupSnapshot
    from .figure_fields import ComparisonWindow

#: B's slot. C's and D's follow it (`session_keys.COMPARE_EXTRA_SLOTS`).
B_SLOT = 1

#: The ``selection`` key a settings file lists the compared readings under.
COMPARED = "compared"


def _text(value: object) -> str | None:
    return None if value in (None, "") else str(value)


_COMPARE_ESCAPE = re.compile(r"\\([\\:])")


def compare_value(participant: object, trial: object) -> str:
    """``?compare=``'s value for scanpath B: ``<participant>:<trial>``.

    A colon or backslash inside the participant is written ``\\:`` / ``\\\\``,
    so the first unescaped colon is always the separator, whatever the ids
    hold; everything after it is the trial, colons and all. An id
    without either reads exactly as before, so older links still restore."""
    escaped = str(participant).replace("\\", "\\\\").replace(":", "\\:")
    return f"{escaped}:{trial}"


def parse_compare_value(raw: object) -> tuple[str, str] | None:
    """:func:`compare_value` read back: ``(participant, trial)``, or ``None``
    when either is empty or there is no separator."""
    text = str(raw or "")
    index = 0
    while index < len(text):
        if text[index] == "\\":
            index += 2
            continue
        if text[index] == ":":
            participant = _COMPARE_ESCAPE.sub(r"\1", text[:index])
            trial = text[index + 1 :]
            return (participant, trial) if participant and trial else None
        index += 1
    return None


def window_pair(value: object) -> tuple[int, int] | None:
    """Read a saved window. Interactive restoration reports invalid fields and continues."""
    if not isinstance(value, (list, tuple)):
        return None
    try:
        return fixation_window(value)
    except ValueError:
        return None


def chosen_window(
    state: Mapping[Any, Any],
    key: str,
    full_key: str | None = None,
    *,
    full: tuple[int, int] | None = None,
) -> tuple[int, int] | None:
    """Only persist a deliberate cut, or a window kept across trials.

    A sticky window can span this reading but still cut a longer one.
    """
    from ..shared.session_keys import SINGLE_FIX_RANGE, SINGLE_FIX_RANGE_ALL_TRIALS

    if not state.get(f"{key}_user_set"):
        return None
    if full_key:
        full = window_pair((state.get("_share_selection") or {}).get(full_key))
    window = window_pair(state.get(key))
    sticky = key == SINGLE_FIX_RANGE and state.get(SINGLE_FIX_RANGE_ALL_TRIALS)
    return window if sticky or window != full else None


def _canvas(value: object) -> tuple[int, int] | None:
    if not isinstance(value, Mapping):
        return None
    width, height = value.get("width"), value.get("height")
    if type(width) is not int or type(height) is not int or min(width, height) < 1:
        return None
    return width, height


@dataclass(frozen=True)
class ReadingFiles:
    """How a recipe loads a reading of a dataset other than A's again. Never
    written to a settings file."""

    #: The table paths it was read from, when there are any to name
    #: (``render --print-code`` has them; the app's datasets do not, so a
    #: recipe writes placeholders where no ``loader`` reads them).
    words: tuple[str, ...] = ()
    fixations: tuple[str, ...] = ()
    #: Its raw gaze: ``None`` when it has none; the paths it was read from, or
    #: ``()`` when it has samples but no path to name (a placeholder).
    raw_gaze: tuple[str, ...] | None = None
    #: The column mapping each table was loaded with, under ``word_schema`` /
    #: ``fixation_schema`` / ``raw_gaze_schema`` (in its own files' column names).
    #: Empty when its columns were auto-detected.
    schemas: Mapping[str, dict[str, object]] = field(default_factory=dict, hash=False)
    #: The ``derive=`` rules that make the columns ``schemas`` names from its
    #: file names, as a script writes them; applied to every table it loads.
    derive: tuple[str | Mapping[str, object], ...] = field(default=(), hash=False)
    #: What adding its dataset did that loading its files with ``schemas``
    #: does not repeat (`upload_caveats`), said of "this dataset".
    caveats: tuple[str, ...] = ()
    #: How a script loads a built-in or public dataset, which has a loader of
    #: its own: the ``kind`` and ``options`` of its `code_snippet.SnippetSource`.
    #: Empty for any other, and unused by ``render``, which reads B, C and D
    #: from tables alone.
    loader: str = ""
    loader_options: Mapping[str, object] = field(default_factory=dict, hash=False)
    #: It supplies only sample rows, so a recipe can omit word and fixation
    #: files.
    samples_only: bool = False
    #: The screen its positions were scaled to, when they are fractions of it.
    screen_size: tuple[int, int] | None = None
    #: How the app knows the screen size, for Share's code only. A canvas
    #: stated by a script or command is measured unless told otherwise.
    screen_provenance: Provenance = Provenance.MEASURED


@dataclass(frozen=True)
class ComparedReading:
    """One reading after A, named as its own dataset names it.

    The figure builders namespace another dataset's participant IDs; this
    never does (`trial_picker.qualify_for_compare`).
    """

    participant: str
    trial: str
    screen: str | None = None
    #: Its dataset, when that is not A's: the name a file saves it under.
    dataset: str | None = None
    #: An added dataset's share id (`dataset_identity.dataset_share_id`).
    dataset_id: str | None = None
    #: Its own screen size, beside a dataset of its own.
    canvas: tuple[int, int] | None = None
    #: Its own fixation window, when one was chosen; ``None`` draws every
    #: fixation.
    window: tuple[int, int] | None = None
    #: The fixation range of the reading on screen, which a chosen window is
    #: tested against before it is saved. Never written.
    full_window: tuple[int, int] | None = None
    #: The session slot whose ``cmp{slot}_*`` settings it draws with:
    #: 1 for B, 2 for C, 3 for D. Never written.
    slot: int = B_SLOT
    #: Its legend name as the figure drew it; ``None`` keeps the default.
    label: str | None = None
    #: Its own style, with the keys ``compare_scanpaths`` lists.
    style: Mapping[str, object] | None = None
    #: What its entry held that could not be read, by name: ``"dataset"``,
    #: ``"fixation window"`` or ``"canvas"``.
    problems: tuple[str, ...] = ()
    #: How a recipe loads it again, beside a ``dataset``. Never written.
    files: ReadingFiles = field(default_factory=ReadingFiles)
    #: A reading of A's own dataset that only its samples have, so a recipe
    #: loads A's samples to find it even with the raw-gaze layer off. Never
    #: written.
    found_in_samples: bool = False

    @property
    def letter(self) -> str:
        """``"B"``, ``"C"`` or ``"D"``, by its slot."""
        return COMPARE_SIDE_LETTERS[self.slot]

    @property
    def ids(self) -> tuple[str, str]:
        return self.participant, self.trial

    @property
    def named(self) -> bool:
        """Whether its entry named both a participant and a trial."""
        return bool(self.participant and self.trial)

    def entry(self) -> dict[str, Any]:
        """The reading as a settings file lists it under ``selection.compared``."""
        return {
            "participant_id": self.participant,
            "trial_id": self.trial,
            "source": self.dataset,
            "screen_id": self.screen,
            "fixation_window": list(self.window) if self.window else None,
            **({"source_id": self.dataset_id} if self.dataset_id else {}),
            **(
                {"canvas_px": {"width": self.canvas[0], "height": self.canvas[1]}}
                if self.canvas
                else {}
            ),
        }

    @classmethod
    def from_entry(cls, entry: Mapping[str, Any], slot: int) -> ComparedReading:
        """Read one ``selection.compared`` entry. A value that cannot be read
        is left out and named in ``problems``, for the reader to report."""
        problems: list[str] = []
        source = entry.get("source")
        if source is not None and not isinstance(source, str):
            problems.append("dataset")
            source = None
        window = entry.get("fixation_window")
        parsed = window_pair(window)
        if window is not None and parsed is None:
            problems.append("fixation window")
        canvas = entry.get("canvas_px")
        if canvas is not None and _canvas(canvas) is None:
            problems.append("canvas")
        return cls(
            participant=_text(entry.get("participant_id")) or "",
            trial=_text(entry.get("trial_id")) or "",
            screen=_text(entry.get("screen_id")),
            dataset=source or None,
            dataset_id=_text(entry.get("source_id")),
            canvas=_canvas(canvas),
            window=parsed,
            slot=slot,
            problems=tuple(problems),
        )


def read_compared(selection: Mapping[str, Any]) -> tuple[ComparedReading, ...]:
    """The readings a settings file's ``selection`` compares A with, B first.

    The list stops at an entry that is not an object, since a reading after
    it would take its letter.
    """
    entries = selection.get(COMPARED)
    readings: list[ComparedReading] = []
    if not isinstance(entries, list):
        return ()
    for slot, entry in enumerate(entries[: MAX_COMPARE_SCANPATHS - 1], start=B_SLOT):
        if not isinstance(entry, Mapping):
            break
        readings.append(ComparedReading.from_entry(entry, slot))
    return tuple(readings)


def compared_entries(readings: Sequence[ComparedReading]) -> list[dict[str, Any]]:
    """``readings`` as a settings file's ``selection.compared``."""
    return [reading.entry() for reading in readings]


#: The `_share_selection` key under which the Scanpath view publishes the C
#: and D it draws, as `ComparedReading` values with their slots.
SHARED_EXTRAS = "compare_extras"


def shared_extras(state: Mapping[Any, Any]) -> tuple[ComparedReading, ...]:
    """The C and D Share's selection names in ``state``, in the order drawn."""
    extras = (state.get("_share_selection") or {}).get(SHARED_EXTRAS) or ()
    return tuple(reading for reading in extras if isinstance(reading, ComparedReading))


def join_compared(config: Mapping[str, Any]) -> dict[str, Any]:
    """Upgrade a schema 11 settings file: its ``selection.compare`` (B) and
    ``selection.compare_extras`` (C and D) become one ``selection.compared``
    list. A file that compares nothing is returned as it was."""
    document = dict(config)
    selection = document.get("selection")
    if not isinstance(selection, dict):
        return document
    selection = dict(selection)
    second = selection.pop("compare", None)
    extras = selection.pop("compare_extras", None)
    if second is not None:
        selection[COMPARED] = [second, *(extras if isinstance(extras, list) else ())]
    document["selection"] = selection
    return document


@dataclass(frozen=True)
class CompareScanpath:
    """A scanpath after B in
    [`compare_scanpaths`][scanpath_studio.api.compare_scanpaths] and
    [`animate_scanpath`][scanpath_studio.api.animate_scanpath]: C or D.

    Each field reads as B's counterpart does. Without ``words``, ``fixations``
    and ``raw_gaze`` the reading is looked up in A's frames; with any of them it
    is another dataset's, its participant IDs prefixed with ``dataset`` inside
    the figure, and a table of that dataset left out is empty, never A's.

    Attributes:
        trial: The reading's ``(participant, trial)``.
        words: Its dataset's words frame, when it is not A's dataset.
        fixations: Its dataset's fixations frame, likewise.
        dataset: The name its participant IDs are prefixed with across datasets;
            ``"Dataset C"`` / ``"Dataset D"`` when left out.
        screen: Its screen of a multipart trial, looked up in its own frames.
        raw_gaze: Its samples, across datasets (one dataset's are ``raw_gaze``).
            A co-animation does not replay them.
        setup: Its `experimental_setup.SetupSnapshot`.
        style: Its style, with the keys ``compare_scanpaths`` lists.
        label: Its legend name, when not the default. In ``compare_scanpaths``
            a name ``labels`` gives for its position wins.
        fixation_index_range: Its own ``(start, end)`` fixation window. Left out,
            every fixation is drawn, whatever window A and B have.
        fixation_flags: Its own fixation flags in a co-animation.
    """

    trial: tuple[str, str]
    words: pd.DataFrame | None = None
    fixations: pd.DataFrame | None = None
    dataset: str | None = None
    screen: str | None = None
    raw_gaze: pd.DataFrame | None = None
    setup: SetupSnapshot | None = None
    style: dict[str, object] | None = None
    label: str | None = None
    fixation_index_range: ComparisonWindow | None = None
    fixation_flags: dict[str, object] | None = None
