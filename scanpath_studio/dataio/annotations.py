"""Researcher annotations: stars, tags and free notes on trials, and
a review flag and tags on single fixations and words.

Annotations are keyed by ``(participant_id, trial_id)`` and live in Streamlit
session state, so they persist across reruns within a session. There is no
backend; a local run keeps them in the recovery cache, and to share them 🗂️
Data → **Annotations** exports and imports a dataset's as JSON. The Scanpath
view's Export bundle can include the same file.

**Annotations belong to a dataset**, as the metadata tables do:
:data:`ANNOTATIONS_STATE_KEY` holds the *selected* dataset's store only (so
every reader — the per-trial editor, the pickers' markers, the ⭐ / tag filters,
the Data page, the Export bundle — reads it unchanged), and every other
dataset's waits in :data:`DATASET_STORE_KEY`. :func:`activate_dataset`, called
by ``app.main`` beside ``metadata.activate_dataset``, swaps them when the
selection changes. Two datasets that reuse ``(participant, trial)`` ids
therefore never share a star, a tag or a note.

The module is split into a *pure* core (``records_to_store`` /
``store_to_records`` / ``serialize`` / ``deserialize`` — no Streamlit, unit
tested) and a thin session-backed layer. What a single fixation's or word's
annotation is, and how it is matched to the data, is in
:mod:`scanpath_studio.dataio.item_annotations`. The widgets that edit, import and list
annotations live in :mod:`scanpath_studio.ui.annotations_ui`.
"""

from __future__ import annotations

import json
import warnings
from collections.abc import Collection, Iterable, Mapping
from pathlib import Path
from typing import IO, Any, NamedTuple, NotRequired, Protocol, TypedDict, cast

import numpy as np
import pandas as pd

from ..shared import documents
from .dataset_store import PENDING_DATASET, DatasetStore, Session
from .item_annotations import (
    FIXATIONS,
    ID_COLUMNS,
    KINDS,
    TAG_SEPARATOR,
    WORDS,
    Change,
    Item,
    Mark,
    change_items,
    clean_marks,
    clean_tags,
    given_marks,
    id_text,
    is_missing,
    item_of,
    item_tags,
    make_mark,
    marks_on,
    marks_problem,
    merge_marks,
    place_marks,
    row_items,
    settle_marks,
    tags_text,
    trial_column,
)

ANNOTATIONS_STATE_KEY = "trial_annotations"
#: The annotations file (🗂️ Data → Annotations, an Export bundle's
#: ``annotations.json``). Schema 3 adds the optional ``dataset`` the file was
#: exported from — for the reader, not the importer: a file of any schema
#: imports into the dataset that is open, the only one it can belong to.
#: Schema 4 adds the optional :data:`FLAGS_FIELD` list on a record; schema 5
#: replaces it with the ``fixations`` and ``words`` lists of
#: :mod:`scanpath_studio.dataio.item_annotations`.
SCHEMA_VERSION = 5
_FORMAT = documents.DocumentFormat(
    name="annotations file",
    version=SCHEMA_VERSION,
    not_this="Invalid annotations format number",
    missing=SCHEMA_VERSION,
    newer_note="This annotations file uses a newer format. Scanpath Studio can read "
    "the stars, tags, notes, and fixation and word annotations it recognizes. "
    "Other fields may be missing.",
)

# Per-trial annotation widgets use this prefix so they can be cleared on import
# (forcing a re-seed from the freshly loaded store), and on a dataset swap.
WIDGET_PREFIX = "annotrial_"
#: The trial editor's last saved edit, ``(dataset, (participant, trial,
#: screen or None), message)``, for that reading's editor to confirm.
RECEIPT_KEY = "_annotation_edit_receipt"

#: A schema-4 record's list of the reading's fixations flagged for review, by
#: their ``fixation_id``.
FLAGS_FIELD = "flagged_for_review"

# Always-available tag suggestions (users can add their own on top).
PRESET_TAGS = ["To exclude", "Review", "Good example", "Check alignment"]

# Parent entries use ``(participant_id, trial_id)``; screen entries add a third
# ``screen_id`` component. Keeping parent keys unchanged preserves filtering and
# every schema-1 annotation sidecar.
Key = tuple[str, ...]


class Entry(TypedDict):
    """One reading's annotation as the store keeps it."""

    star: bool
    tags: list[str]
    note: str
    #: The reading's annotated fixations and words; absent when there are none.
    fixations: NotRequired[list[Mark]]
    words: NotRequired[list[Mark]]


# ---------------------------------------------------------------------------
# Pure core (no Streamlit) — unit tested in tests/test_annotations.py
# ---------------------------------------------------------------------------


def default_entry() -> Entry:
    return {"star": False, "tags": [], "note": ""}


def _normalize_entry(
    star: object,
    tags: object,
    note: object,
    fixations: object = None,
    words: object = None,
) -> Entry:
    entry: Entry = {
        "star": bool(star),
        "tags": clean_tags(tags),
        "note": str(note or "").strip(),
    }
    if marks := clean_marks(FIXATIONS, fixations):
        entry["fixations"] = marks
    if marks := clean_marks(WORDS, words):
        entry["words"] = marks
    return entry


def has_trial_part(entry: Entry) -> bool:
    """Whether an entry says anything about its reading itself: a star, a tag
    or a note."""
    return bool(
        entry.get("star") or entry.get("tags") or str(entry.get("note") or "").strip()
    )


def is_empty_entry(entry: Entry) -> bool:
    """True when an entry carries no information (and can be dropped)."""
    return not (has_trial_part(entry) or entry.get("fixations") or entry.get("words"))


def _record_entry(record: dict[str, Any]) -> Entry:
    """The entry a file record holds, its schema-4 flags read as annotated
    fixations."""
    return _normalize_entry(
        record.get("star"),
        record.get("tags"),
        record.get("note"),
        _record_marks(record, FIXATIONS),
        _record_marks(record, WORDS),
    )


def _record_marks(record: dict[str, Any], kind: str) -> list[object]:
    """The marks a file record gives, as the file has them."""
    given = record.get(kind)
    marks: list[object] = [*given] if isinstance(given, list) else []
    if kind == FIXATIONS:
        marks += _flag_marks(record.get(FLAGS_FIELD))
    return marks


def _flag_marks(flags: object) -> list[Mark]:
    if not isinstance(flags, list):
        return []
    return [
        make_mark(FIXATIONS, Item(id_text(flag)), flagged=True)
        for flag in flags
        if not is_missing(flag)
    ]


def reading_key(
    participant_id: object, trial_id: object, screen_id: object = None
) -> Key:
    """The store key of a trial, or of its ``screen_id`` when that is given."""
    key = (str(participant_id), str(trial_id))
    return key if screen_id in (None, "") else (*key, str(screen_id))


def _record_key(record: dict[str, Any]) -> Key:
    screen = record.get("screen_id")
    # A table's blank screen is NaN in the records pandas makes of it.
    return reading_key(
        record["participant_id"],
        record["trial_id"],
        None if is_missing(screen) else screen,
    )


def records_to_store(records: list[dict[str, Any]]) -> dict[Key, Entry]:
    """Build a ``{(pid, tid): entry}`` store from a list of flat records."""
    store: dict[Key, Entry] = {}
    for rec in records or []:
        pid = rec.get("participant_id")
        tid = rec.get("trial_id")
        if pid is None or tid is None:
            continue
        entry = _record_entry(rec)
        if not is_empty_entry(entry):
            store[_record_key(rec)] = entry
    return store


def store_to_records(store: dict[Key, Entry]) -> list[dict[str, Any]]:
    """Flatten a store into a sorted list of records for JSON export."""
    records = []
    for key, entry in sorted(store.items()):
        pid, tid, *screen = key
        record: dict[str, Any] = {
            "participant_id": pid,
            "trial_id": tid,
            "star": bool(entry.get("star", False)),
            "tags": list(entry.get("tags", [])),
            "note": str(entry.get("note", "")),
        }
        for kind in KINDS:
            if marks := entry.get(kind) or []:
                record[kind] = [{**mark, "tags": list(mark["tags"])} for mark in marks]
        if screen:
            record["screen_id"] = screen[0]
        records.append(record)
    return records


def serialize(store: dict[Key, Entry], *, dataset: str | None = None) -> str:
    """Serialize a store to a JSON document string.

    ``dataset`` names the dataset the annotations were made on; the file says
    so, and :func:`deserialize` does not need it back.
    """
    body = {
        **({"dataset": str(dataset)} if dataset else {}),
        "annotations": store_to_records(store),
    }
    return json.dumps(documents.envelope(_FORMAT, body), indent=2)


def json_document(text: str | bytes) -> object:
    """Accept exported bytes or text a caller has already decoded.

    Raises ``ValueError`` for anything that is not JSON, nesting too deep for
    `json.loads` to read included."""
    try:
        return documents.loads(
            text.removeprefix("\ufeff") if isinstance(text, str) else text
        )
    except RecursionError:
        raise ValueError("the JSON is nested too deeply to read") from None


def file_dataset(text: str | bytes) -> str | None:
    """The ``dataset`` an annotations file names, if any (schema 3+)."""
    try:
        data = json_document(text)
    except ValueError:
        return None
    name = data.get("dataset") if isinstance(data, dict) else None
    return name if isinstance(name, str) and name else None


class AnnotationsFileError(ValueError):
    """A JSON document that is not an annotations file — wrong shape, not syntax."""


_ID_TYPES = (str, int, float)


def _check_record(index: int, record: object) -> None:
    """Raise :class:`AnnotationsFileError` unless ``record`` has the exported shape."""
    where = f"entry {index + 1}"
    if not isinstance(record, dict):
        raise AnnotationsFileError(f"{where} is not an annotation")
    for field in ("participant_id", "trial_id"):
        value = record.get(field)
        if isinstance(value, bool) or not isinstance(value, _ID_TYPES):
            raise AnnotationsFileError(f"{where} has no usable {field}")
    screen_id = record.get("screen_id")
    if screen_id is not None and (
        isinstance(screen_id, bool) or not isinstance(screen_id, _ID_TYPES)
    ):
        raise AnnotationsFileError(f"{where} has an unusable screen_id")
    if not isinstance(record.get("star", False), bool):
        raise AnnotationsFileError(f"{where}: star must be true or false")
    tags = record.get("tags", [])
    if tags is not None and (
        not isinstance(tags, list)
        or any(isinstance(t, bool) or not isinstance(t, _ID_TYPES) for t in tags)
    ):
        raise AnnotationsFileError(f"{where}: tags must be a list of text labels")
    note = record.get("note", "")
    if note is not None and not isinstance(note, str):
        raise AnnotationsFileError(f"{where}: note must be text")
    _check_record_items(record, where)


def _check_record_items(record: dict[str, Any], where: str) -> None:
    flags = record.get(FLAGS_FIELD) or []
    if not isinstance(flags, list) or any(
        isinstance(f, bool) or not isinstance(f, _ID_TYPES) for f in flags
    ):
        raise AnnotationsFileError(
            f"{where}: {FLAGS_FIELD} must be a list of fixation ids"
        )
    for kind in KINDS:
        if kind in record and (problem := marks_problem(kind, record[kind])):
            raise AnnotationsFileError(f"{where}: {problem}")


def deserialize(
    text: str | bytes, *, notes: list[str] | None = None
) -> dict[Key, Entry]:
    """Parse a JSON document (object with ``annotations`` or a bare list).

    The shape is checked before anything is built, so a JSON file that is not
    an annotations file — another app's, a settings file, a hand edit gone
    wrong — raises :class:`AnnotationsFileError` (a ``ValueError``) rather than
    importing nothing or failing half-way. Invalid JSON raises ``ValueError``
    from :func:`json.loads`.
    """
    records = document_records(json_document(text), notes=notes)
    seen: dict[Key, tuple[int, Entry]] = {}
    for index, record in enumerate(records):
        key = _record_key(record)
        entry = _record_entry(record)
        if key in seen:
            first, previous = seen[key]
            if entry != previous:
                raise AnnotationsFileError(
                    f"entries {first + 1} and {index + 1} disagree for {' / '.join(key)}"
                )
        else:
            seen[key] = (index, entry)
    return {key: entry for key, (_, entry) in seen.items() if not is_empty_entry(entry)}


def _trial_of(key: Key) -> tuple[str, str]:
    return (key[0], key[1])


def trial_set(trials: Iterable[tuple[object, object]]) -> frozenset[tuple[str, str]]:
    if isinstance(trials, frozenset):
        # Already built by the caller, as strings.
        return cast("frozenset[tuple[str, str]]", trials)
    return frozenset((str(pid), str(tid)) for pid, tid in trials)


def records_in(
    store: dict[Key, Entry], trials: Iterable[tuple[object, object]]
) -> list[dict[str, Any]]:
    """The records of ``store`` on the trials in ``trials``, sorted.

    ``trials`` is ``(participant_id, trial_id)`` pairs. Keeps what an Export
    bundle writes to the trials it exports, and tells a dataset's annotations
    on trials it has loaded from ones on trials it has not. A screen
    annotation belongs to its parent trial.
    """
    keep = trial_set(trials)
    return store_to_records(
        {key: entry for key, entry in store.items() if _trial_of(key) in keep}
    )


#: What an annotation is on: its reading (:data:`TRIALS`), or one of the
#: reading's fixations or words.
TRIALS = "trials"
PARTS = (TRIALS, *KINDS)


class Unit(NamedTuple):
    """One annotation of a store: a reading's own star, tags and note, or one
    fixation's or word's flag and tags."""

    key: Key
    part: str = TRIALS
    item: Item | None = None


def store_units(store: dict[Key, Entry]) -> dict[Unit, Entry | Mark]:
    """``store`` taken apart, one value per annotation."""
    units: dict[Unit, Entry | Mark] = {}
    for key, entry in store.items():
        if has_trial_part(entry):
            units[Unit(key)] = _normalize_entry(
                entry["star"], entry["tags"], entry["note"]
            )
        for kind in KINDS:
            for mark in entry.get(kind) or []:
                units[Unit(key, kind, item_of(kind, mark))] = mark
    return units


def write_units(
    store: dict[Key, Entry], units: Mapping[Unit, Entry | Mark | None]
) -> None:
    """Write each annotation of ``units`` over the one in ``store``, in place;
    ``None`` removes it. The rest of a reading's entry stays."""
    by_key: dict[Key, dict[Unit, Entry | Mark | None]] = {}
    for unit, value in units.items():
        by_key.setdefault(unit.key, {})[unit] = value
    for key, changed in by_key.items():
        entry = store.get(key) or default_entry()
        own = changed.get(Unit(key), entry) or default_entry()
        marks = {}
        for kind in KINDS:
            named = {u.item for u in changed if u.part == kind}
            marks[kind] = [
                *(m for m in entry.get(kind) or [] if item_of(kind, m) not in named),
                *(v for u, v in changed.items() if u.part == kind and v),
            ]
        own = cast("Entry", own)
        written = _normalize_entry(
            own["star"], own["tags"], own["note"], marks[FIXATIONS], marks[WORDS]
        )
        if is_empty_entry(written):
            store.pop(key, None)
        else:
            store[key] = written


def dataset_units(
    store: dict[Key, Entry],
    trials: Iterable[tuple[object, object]],
    *,
    words: pd.DataFrame | None = None,
    fixations: pd.DataFrame | None = None,
) -> tuple[dict[Unit, Entry | Mark], int]:
    """An imported ``store`` as the annotations of the dataset with ``trials``.

    An annotation on a trial, or on a fixation or word, the dataset does not
    have is left out; the second value counts them. One that names a fixation
    or word without its screen or eye is on each one it matches. A table not
    given is not checked.
    """
    keep = trial_set(trials)
    inside = {key: entry for key, entry in store.items() if _trial_of(key) in keep}
    outside = {key: entry for key, entry in store.items() if key not in inside}
    units = {
        unit: value
        for unit, value in store_units(inside).items()
        if unit.part == TRIALS
    }
    skipped = len(store_units(outside))
    for kind, frame in ((FIXATIONS, fixations), (WORDS, words)):
        if frame is None:
            units |= {
                unit: value
                for unit, value in store_units(inside).items()
                if unit.part == kind
            }
            continue
        placed, lost = place_marks(inside, kind, frame)
        skipped += len(lost)
        for key, marks in placed.items():
            for mark in marks:
                units[Unit(key, kind, item_of(kind, mark))] = mark
    return units, skipped


# ---------------------------------------------------------------------------
# A script's annotations table (`api.read_annotations` / `write_annotations`)
# ---------------------------------------------------------------------------

#: The columns of the trials table a script reads and writes; ``screen_id`` only on a
#: dataset recorded over several screens.
FRAME_COLUMNS = (
    "participant_id",
    "trial_id",
    "screen_id",
    "star",
    "tags",
    "note",
)
_TRUE_TEXT = frozenset({"true", "1", "yes", "y", "t"})
_FALSE_TEXT = frozenset({"false", "0", "no", "n", "f"})

#: A reading's annotation as a script gives it: only the fields it states —
#: ``star`` (bool), ``tags`` (list), ``note`` (non-empty text), and
#: ``fixations`` and ``words`` (lists of marks, where one without ``flagged``
#: leaves that item's flag as it is).
Given = dict[str, object]


class _HasToList(Protocol):
    """An array or series: ``tolist()`` gives its values as a list."""

    def tolist(self) -> Iterable[object]: ...


def store_to_frame(store: dict[Key, Entry], *, screens: bool = False) -> pd.DataFrame:
    """One row per reading with a star, tags or a note, in
    :data:`FRAME_COLUMNS` order.

    ``screen_id`` is a column when ``screens`` or when any of them is on a
    screen, blank on a whole-trial entry. Annotated fixations and words have
    tables of their own (`item_annotations.item_table`).
    """
    records = store_to_records({k: e for k, e in store.items() if has_trial_part(e)})
    screens = screens or any("screen_id" in record for record in records)
    columns = [c for c in FRAME_COLUMNS if screens or c != "screen_id"]
    rows = [
        {
            "participant_id": record["participant_id"],
            "trial_id": record["trial_id"],
            "screen_id": record.get("screen_id"),
            "star": record["star"],
            "tags": list(record["tags"]),
            "note": record["note"],
        }
        for record in records
    ]
    frame = pd.DataFrame(rows, columns=columns)
    return frame.astype({"star": bool}) if not frame.empty else frame


def frame_csv(frame: pd.DataFrame) -> str:
    """An annotations table as CSV, its tags in one cell as
    :func:`frame_entries` splits them."""
    if "tags" in frame.columns:
        frame = frame.assign(tags=[tags_text(tags) for tags in frame["tags"]])
    return frame.to_csv(index=False, lineterminator="\n")


def _given_bool(value: object, where: str, what: str = "star") -> bool | None:
    if is_missing(value):
        return None
    if isinstance(value, (bool, int, float)) and value in (0, 1):
        return bool(value)
    if hasattr(value, "item") and not isinstance(value, str):
        return _given_bool(cast("Any", value).item(), where, what)
    text = str(value).strip().casefold()
    if not text:
        return None
    if text in _TRUE_TEXT:
        return True
    if text in _FALSE_TEXT:
        return False
    raise AnnotationsFileError(f"{where}: {what} must be true or false, not {value!r}")


def _cell_parts(value: object) -> list[object]:
    """A cell holding several values: a list or array, text split at
    :data:`TAG_SEPARATOR`, or one value (a NumPy scalar from a numeric column
    included)."""
    if isinstance(value, str):
        return list(value.split(TAG_SEPARATOR))
    if hasattr(value, "tolist"):
        listed = cast("_HasToList", value).tolist()
        return list(listed) if isinstance(listed, list) else [listed]
    if isinstance(value, (list, tuple, set, frozenset)):
        return list(value)
    return [value]


def _given_tags(value: object, where: str) -> list[str]:
    if is_missing(value):
        return []
    parts = [t for t in _cell_parts(value) if not is_missing(t)]
    if any(isinstance(t, bool) or not isinstance(t, (*_ID_TYPES, str)) for t in parts):
        raise AnnotationsFileError(f"{where}: tags must be text labels")
    return sorted({str(t).strip() for t in parts if str(t).strip()})


def _star_cell(star: object, favorite: object) -> object:
    """The star a row or record states, under either name: ``favorite``, its
    older one, unless that is blank (a table joined from both has both)."""
    blank = is_missing(favorite) or not str(favorite).strip()
    return star if blank else favorite


def _given_entry(star: object, tags: object, note: object, where: str) -> Given:
    given: Given = {"tags": _given_tags(tags, where)}
    starred = _given_bool(star, where)
    if starred is not None:
        given["star"] = starred
    if not is_missing(note) and str(note).strip():
        given["note"] = str(note).strip()
    return given


def _combine(entries: dict[Key, Given], key: Key, given: Given, where: str) -> None:
    """Add ``given`` to ``entries``: tags join, a star or note must agree."""
    if key not in entries:
        entries[key] = given
        return
    first = entries[key]
    for field in ("star", "note"):
        if field in first and field in given and first[field] != given[field]:
            raise AnnotationsFileError(
                f"{where} gives {' / '.join(key)} another {field}"
            )
    entries[key] = {
        **first,
        **given,
        "tags": sorted(
            {
                *cast("list[str]", first.get("tags", [])),
                *cast("list[str]", given.get("tags", [])),
            }
        ),
    }


def _frame_ids(frame: pd.DataFrame) -> dict[str, pd.Series]:
    """The id columns a table states, as key text per row (``None`` where a
    ``screen_id`` cell is blank); a row without a participant or trial id
    raises."""
    ids = {}
    for column in ("participant_id", "trial_id", "screen_id"):
        if column not in frame.columns:
            continue
        values = frame[column]
        present = ~values.map(is_missing) & (values.astype(str).str.strip() != "")
        if column != "screen_id" and not present.all():
            row = int(np.argmax((~present).to_numpy())) + 1
            raise AnnotationsFileError(f"row {row} has no {column}")
        text = pd.Series([None] * len(frame), index=frame.index, dtype=object)
        if present.any():
            text[present] = values[present].map(id_text)
        ids[column] = text
    return ids


def table_part(columns: Collection[object]) -> str:
    """What a table with ``columns`` annotates: fixations when it has a
    ``fixation_id``, else words when it has a ``word_id``, else trials."""
    for kind in KINDS:
        if ID_COLUMNS[kind] in columns:
            return kind
    return TRIALS


def frame_entries(frame: pd.DataFrame) -> dict[Key, Given]:
    """The annotations a table gives, by reading, with the fields it states.

    ``participant_id`` and ``trial_id`` name the reading — ``unique_trial_id``
    in place of ``trial_id`` when the table has one, as the trial picker lists
    it — and an optional ``screen_id`` one screen of it. On a trial, the table
    gives ``star`` (or ``favorite``, its older name), ``tags`` (a list, or text
    split at :data:`TAG_SEPARATOR`) and ``note``, each optional. With a
    ``fixation_id`` column (and an optional ``eye``), or else a ``word_id``
    one, each row is on that fixation or word instead, and gives ``flagged``
    and ``tags``. A blank cell states nothing. Rows on the same reading or
    item join their tags; their stars, notes and flags must agree. Other
    columns are ignored.
    """
    if not isinstance(frame, pd.DataFrame):
        raise TypeError(f"Expected a DataFrame, got {type(frame).__name__}.")
    # Rows are walked by label; a `pd.concat` result repeats its labels.
    frame = frame.reset_index(drop=True)
    if "unique_trial_id" in frame.columns:
        # The trial picker's id where a table has one (`upload_trials`).
        frame = frame.drop(columns="trial_id", errors="ignore").rename(
            columns={"unique_trial_id": "trial_id"}
        )
    missing = [c for c in ("participant_id", "trial_id") if c not in frame.columns]
    if missing:
        raise AnnotationsFileError(
            f"the table has no {' or '.join(missing)} column; it needs "
            "participant_id and trial_id to name each reading"
        )
    part = table_part(frame.columns)
    if part != TRIALS:
        _check_item_columns(frame, part)
    elif not {"star", "favorite", "tags", "note"} & set(frame.columns):
        raise AnnotationsFileError(
            "the table has no star, tags or note column, so it annotates nothing"
        )
    if frame.empty:
        return {}
    keys = _frame_keys(frame)
    if part != TRIALS:
        return _item_entries(frame, part, keys)
    entries: dict[Key, Given] = {}
    for position, key in enumerate(keys):
        where = f"row {position + 1}"
        row = frame.loc[position]
        given = _given_entry(
            _star_cell(row.get("star"), row.get("favorite")),
            row.get("tags"),
            row.get("note"),
            where,
        )
        _combine(entries, key, given, where)
    return entries


def _frame_keys(frame: pd.DataFrame) -> list[Key]:
    """The reading each row of a table names."""
    ids = _frame_ids(frame)
    screens = ids.get("screen_id", [None] * len(frame))
    return [
        reading_key(*names)
        for names in zip(ids["participant_id"], ids["trial_id"], screens, strict=True)
    ]


def _item_entries(frame: pd.DataFrame, kind: str, keys: list[Key]) -> dict[Key, Given]:
    """The annotations of a table with a row per fixation (or word)."""
    marks: dict[tuple[Key, Item], Mark] = {}
    items = row_items(kind, frame)
    for position, on in enumerate(zip(keys, items, strict=True)):
        _add_given_mark(marks, on, kind, frame.iloc[position], f"row {position + 1}")
    grouped: dict[Key, list[Mark]] = {}
    for (key, _), mark in marks.items():
        grouped.setdefault(key, []).append(mark)
    return {key: {kind: found} for key, found in grouped.items()}


def _check_item_columns(frame: pd.DataFrame, kind: str) -> None:
    """Raise unless ``frame`` can annotate fixations (or words): they take a
    flag and tags, not a trial's star or note."""
    column = ID_COLUMNS[kind]
    if not {"flagged", "tags"} & set(frame.columns):
        raise AnnotationsFileError(
            f"the table names {kind} (it has a {column} column) but has no flagged "
            "or tags column, so it annotates nothing"
        )
    for other in ("favorite", "star", "note"):
        if other in frame.columns and any(
            not is_missing(v) and str(v).strip() for v in frame[other].tolist()
        ):
            raise AnnotationsFileError(
                f"{kind} take flagged and tags, not a {other}; leave out the "
                f"{column} column to annotate trials"
            )


def _add_given_mark(
    marks: dict[tuple[Key, Item], Mark],
    where_on: tuple[Key, Item],
    kind: str,
    row: pd.Series,
    where: str,
) -> None:
    """Add one table row's annotation to ``marks``: tags join, flags agree."""
    _, item = where_on
    if not item.id:
        raise AnnotationsFileError(f"{where} has no {ID_COLUMNS[kind]}")
    tags = _given_tags(row.get("tags"), where)
    flagged = _given_bool(row.get("flagged"), where, "flagged")
    mark = make_mark(kind, item, flagged=bool(flagged), tags=tags)
    if flagged is None:
        del mark["flagged"]
    if (old := marks.get(where_on)) is not None:
        if "flagged" in old and "flagged" in mark and old["flagged"] != mark["flagged"]:
            raise AnnotationsFileError(
                f"{where} gives {ID_COLUMNS[kind]} {item.id} another flagged"
            )
        joined = clean_tags([*old["tags"], *tags])
        mark = cast("Mark", {**old, **mark, "tags": joined})
    marks[where_on] = mark


def read_csv(source: str | Path | IO[bytes]) -> pd.DataFrame:
    """An annotations table from a CSV path or file, every cell as text."""
    return pd.read_csv(source, dtype=str, keep_default_na=False, encoding="utf-8-sig")


def document_records(
    document: object, *, notes: list[str] | None = None
) -> list[dict[str, Any]]:
    """Read the records from a file object or a legacy bare list.

    The import preview displays any format notice. A script receives it as a
    Python warning when it did not supply a list to collect notices.
    """
    if isinstance(document, dict):
        if "annotations" not in document:
            raise AnnotationsFileError("it has no annotations list")
        records = document["annotations"]
    else:
        records = document
    if not isinstance(records, list):
        raise AnnotationsFileError("its annotations are not a list")
    for index, record in enumerate(records):
        _check_record(index, record)
    if isinstance(document, dict):
        format_notes: list[str] = []
        try:
            documents.decode(_FORMAT, document, format_notes)
        except documents.DocumentError:
            # The annotation records also stand on their own. An unrecognized
            # schema label on an otherwise readable file has no version to compare.
            pass
        for note in format_notes:
            if notes is None:
                warnings.warn(note, UserWarning, stacklevel=2)
            else:
                notes.append(note)
    return records


def _as_read(given: Given) -> Entry:
    """A file record as :func:`deserialize` reads it: a missing star is false."""
    return _normalize_entry(
        given.get("star", False),
        given.get("tags", []),
        given.get("note", ""),
        given.get(FIXATIONS),
        given.get(WORDS),
    )


def _stated(given: Given) -> tuple[Entry, list[object]]:
    """What two records on one reading must agree on: the entry they read as,
    and each mark as given, cleared flags included."""
    marks = [
        sorted(cast("list[Mark]", given.get(kind) or []), key=str) for kind in KINDS
    ]
    return _as_read(given), [*marks]


def record_entries(document: object) -> dict[Key, Given]:
    """The readings a list of file records annotates, with the fields each
    record states (a record without ``star``, or its older name ``favorite``,
    leaves the star as it is).

    Two records on one reading must agree, as :func:`deserialize` requires.
    """
    entries: dict[Key, Given] = {}
    first: dict[Key, int] = {}
    for index, record in enumerate(document_records(document)):
        key = _record_key(record)
        given = _given_entry(
            _star_cell(record.get("star"), record.get("favorite")),
            record.get("tags"),
            record.get("note"),
            f"entry {index + 1}",
        )
        given |= {
            kind: marks
            for kind in KINDS
            if (marks := given_marks(kind, _record_marks(record, kind)))
        }
        if key in entries and _stated(entries[key]) != _stated(given):
            raise AnnotationsFileError(
                f"entries {first[key] + 1} and {index + 1} disagree for {' / '.join(key)}"
            )
        entries[key] = given
        first.setdefault(key, index)
    return entries


def apply_entries(
    store: dict[Key, Entry],
    incoming: dict[Key, Given],
    *,
    replace: Collection[str] = (),
) -> dict[Key, Entry]:
    """``store`` with ``incoming`` written over it; a new store.

    Merging, tags join the ones a reading, fixation or word has, and a stated
    star, note or flag replaces its own; what a row leaves out stays. The
    :data:`PARTS` in ``replace`` start from nothing instead: those annotations
    become exactly ``incoming``'s. An entry left with nothing on it is dropped.
    """
    result = {
        key: entry
        for key, old in store.items()
        if not is_empty_entry(entry := _without_parts(old, replace))
    }
    for key, given in incoming.items():
        old = result.get(key) or default_entry()
        entry = _normalize_entry(
            given.get("star", old["star"]),
            [*old["tags"], *cast("list[str]", given.get("tags", []))],
            given.get("note") or old["note"],
            *(
                merge_marks(
                    kind,
                    cast("list[Mark]", old.get(kind) or []),
                    cast("list[Mark]", given.get(kind) or []),
                )
                for kind in KINDS
            ),
        )
        if is_empty_entry(entry):
            result.pop(key, None)
        else:
            result[key] = entry
    return result


def _without_parts(entry: Entry, parts: Collection[str]) -> Entry:
    """``entry`` without its :data:`PARTS` in ``parts``."""
    if not parts:
        return entry
    own = default_entry() if TRIALS in parts else entry
    return _normalize_entry(
        own["star"],
        own["tags"],
        own["note"],
        *(None if kind in parts else entry.get(kind) for kind in KINDS),
    )


def item_trials(incoming: dict[Key, Given]) -> frozenset[tuple[str, str]]:
    """The trials ``incoming`` annotates a fixation or word of."""
    return frozenset(
        _trial_of(key)
        for key, given in incoming.items()
        if any(given.get(kind) for kind in KINDS)
    )


class ItemsLeftOut(NamedTuple):
    """A fixation or word annotation given for one the dataset does not have."""

    key: Key
    kind: str
    mark: Mark


def resolve_items(
    incoming: dict[Key, Given],
    words: pd.DataFrame,
    fixations: pd.DataFrame,
) -> tuple[dict[Key, Given], list[ItemsLeftOut]]:
    """``incoming`` with each fixation and word annotation on the exact items
    of the dataset's tables that it names, and the ones on none of them."""
    resolved: dict[Key, Given] = {
        key: own
        for key, given in incoming.items()
        if (own := {f: v for f, v in given.items() if f not in KINDS})
    }
    left_out: list[ItemsLeftOut] = []
    for kind, frame in ((FIXATIONS, fixations), (WORDS, words)):
        placed, lost = place_marks(cast("dict[Key, Entry]", incoming), kind, frame)
        for key, marks in placed.items():
            resolved.setdefault(key, {})[kind] = marks
        left_out += [ItemsLeftOut(key, kind, mark) for key, mark in lost]
    return resolved, left_out


def resolve_readings(
    incoming: dict[Key, Given],
    trials: frozenset[tuple[str, str]],
    screens: frozenset[tuple[str, str, str]],
) -> tuple[dict[Key, Given], list[Key]]:
    """Split ``incoming`` into the readings a dataset has and the ones it lacks.

    ``trials`` are its ``(participant, trial)`` pairs and ``screens`` its
    ``(participant, trial, screen)`` triples.
    """
    known: dict[Key, Given] = {}
    unknown: list[Key] = []
    for key, given in incoming.items():
        if (key in screens) if len(key) == 3 else (key in trials):
            known[key] = given
        else:
            unknown.append(key)
    return known, sorted(unknown)


# ---------------------------------------------------------------------------
# Session-backed layer
# ---------------------------------------------------------------------------


def _session() -> Session:
    """The running app's session state. Streamlit is imported here, on the
    first call, so scripts that only read and write annotation files never
    load it."""
    import streamlit as st

    return cast("Session", st.session_state)


def live_store() -> dict[Key, Entry]:
    return cast("dict[Key, Entry]", _session().setdefault(ANNOTATIONS_STATE_KEY, {}))


# ---------------------------------------------------------------------------
# The annotations belong to a dataset
#
# `ANNOTATIONS_STATE_KEY` holds the selected dataset's store; every other
# dataset's waits in `DATASET_STORE_KEY`, and `activate_dataset` swaps them in
# and out when the selection changes — the metadata tables' swap
# (`dataset_store.DatasetStore`), so the two follow one selection by one set of
# rules. These functions take the session mapping explicitly, so the swap is
# testable on a plain dict.
# ---------------------------------------------------------------------------

#: Every dataset's annotations but the selected one's: ``{dataset: {key:
#: entry}}``. The selected dataset is never in it.
DATASET_STORE_KEY = "_annotations_by_dataset"
#: Which dataset :data:`ANNOTATIONS_STATE_KEY`'s store belongs to right now.
#: Absent until the first :func:`activate_dataset`.
OWNER_KEY = "_annotations_owner"
#: Entries that belong to no dataset yet — a session store saved while no
#: dataset owned it (:func:`unassigned_records`) that no upload's trials
#: claimed on restore (:func:`restore_payload`). The first *real*
#: dataset activated adopts them; the add wizard's never does, since nothing
#: of it is cached and they would be lost with it.
UNASSIGNED_KEY = "_annotations_unassigned"
#: Bumped on every change to the stored (not live) stores — the recovery
#: cache's cheap "did it change" test (:func:`store_signature`): serializing
#: every dataset's annotations on every rerun is not cheap once there are
#: several thousand.
STORE_REVISION_KEY = "_annotations_store_revision"


def _live(session: Session) -> dict[Key, Entry]:
    live = session.get(ANNOTATIONS_STATE_KEY)
    return dict(live) if isinstance(live, dict) else {}


def _unassigned(session: Session) -> dict[Key, Entry]:
    pool = session.get(UNASSIGNED_KEY)
    return dict(pool) if isinstance(pool, dict) else {}


def _set_unassigned(session: Session, pool: dict[Key, Entry]) -> None:
    if pool:
        session[UNASSIGNED_KEY] = pool
    else:
        session.pop(UNASSIGNED_KEY, None)


def reseed_editors(session: Session) -> None:
    """Drop the per-trial editors' widget state from ``session``.

    Their keys carry the trial's ids, not the dataset's: left in place across a
    swap, the editor of a trial the next dataset shares would seed from the last
    dataset's values and write them into the new dataset's store. Nothing typed
    is lost by it — every editor field saves itself on change (see
    :mod:`scanpath_studio.ui.annotations_ui`), and a widget's callback runs before
    the run that swaps.
    """
    for key in [
        k
        for k in list(session.keys())
        if isinstance(k, str) and k.startswith(WIDGET_PREFIX)
    ]:
        del session[key]
    session.pop(RECEIPT_KEY, None)


def _clear_live(session: Session) -> None:
    session[ANNOTATIONS_STATE_KEY] = {}
    reseed_editors(session)


def _put_live(session: Session, entries: dict[Key, Entry] | None) -> None:
    session[ANNOTATIONS_STATE_KEY] = dict(entries or {})
    reseed_editors(session)


def _pool_unowned(session: Session) -> None:
    """A store no dataset owns yet (entries put there before the first run)
    joins the :data:`UNASSIGNED_KEY` pool, which :func:`adopt_unassigned`
    hands on."""
    _set_unassigned(session, {**_live(session), **_unassigned(session)})


#: The annotations' per-dataset store; the selected dataset's is the live
#: :data:`ANNOTATIONS_STATE_KEY` store.
STORE: DatasetStore[dict[Key, Entry]] = DatasetStore(
    store_key=DATASET_STORE_KEY,
    owner_key=OWNER_KEY,
    revision_key=STORE_REVISION_KEY,
    take=_live,
    clear=_clear_live,
    put=_put_live,
    unowned=_pool_unowned,
)
begin_pending_dataset = STORE.begin_pending
adopt_pending_dataset = STORE.adopt_pending
forget_dataset = STORE.forget
rename_dataset = STORE.rename


def activate_dataset(session: Session, dataset: str, *, adopt: bool = True) -> bool:
    """Make ``dataset``'s annotations the session store; whether it changed.

    Called by ``app.main`` on every run with the dataset on screen
    (:meth:`DatasetStore.activate`). ``app.main`` passes ``adopt=False`` and
    adopts the :data:`UNASSIGNED_KEY` pool only once the load has said which
    dataset is really shown (a missing corpus is shown as the demo); the
    default adopts here, for callers with no load.
    """
    changed = STORE.activate(session, dataset)
    if adopt:
        adopt_unassigned(session)
    return changed


def adopt_unassigned(session: Session) -> int:
    """Give the :data:`UNASSIGNED_KEY` pool to the dataset on screen; how many.

    The pool holds restored entries that no dataset owned when they were saved
    and that no restored upload's trials claimed (:func:`restore_payload`) — so
    they are on trials of a built-in or public corpus, and only such a dataset
    may adopt them. Never
    an upload (each was asked in the claim pass, and said no), and never the
    add wizard's unnamed dataset, which is not cached. The dataset's own entry
    wins a collision with an adopted one.
    """
    pool = _unassigned(session)
    owner = session.get(OWNER_KEY)
    if not pool or owner is None or owner == PENDING_DATASET:
        return 0
    uploads = session.get("_datasets")
    if isinstance(uploads, dict) and owner in uploads:
        return 0
    session[ANNOTATIONS_STATE_KEY] = {**pool, **_live(session)}
    session.pop(UNASSIGNED_KEY, None)
    STORE.bump(session)
    reseed_editors(session)
    return len(pool)


def current_dataset(session: Session) -> str | None:
    """The dataset the session store belongs to; ``None`` before the first run
    and while the add wizard's unnamed dataset is open."""
    owner = session.get(OWNER_KEY)
    return None if owner in (None, PENDING_DATASET) else str(owner)


def dataset_names(session: Session) -> set[str]:
    """Every dataset name that holds (or owns) an annotation store."""
    names = {str(name) for name, entries in STORE.stored(session).items() if entries}
    owner = session.get(OWNER_KEY)
    if owner is not None:
        names.add(str(owner))
    names.discard(PENDING_DATASET)
    return names


def store_for(session: Session, dataset: str) -> dict[Key, Entry]:
    """``dataset``'s annotation store — the live one while it is selected."""
    return dict(STORE.value_for(session, dataset) or {})


def store_for_prefix(prefix: str = "") -> dict[Key, Entry]:
    """The store the trial filters under key ``prefix`` narrow by.

    The main pool's filters read the selected dataset's. Compare mode's
    scanpaths B, C and D (the ``cmp``, ``cmp2`` and ``cmp3`` prefixes) can
    each come from another dataset, and then its ⭐ / tag filters, its tag
    list and its picker's markers are *that* dataset's
    (:meth:`DatasetStore.compare_dataset`) — the rule ``metadata.active``
    follows for its tables. Outside a script run (API,
    CLI) there is no store: ``{}``.
    """
    try:
        session = _session()
        other = STORE.compare_dataset(session, prefix)
        return _live(session) if other is None else store_for(session, other)
    except Exception:  # no script run context
        return {}


def upload_trials(entry: object) -> frozenset[tuple[str, str]]:
    """An upload's ``(participant, trial)`` pairs, as annotations are keyed.

    The trial picker's ids: `trial_picker.build_combo_options` lists the fixation
    table's trials under ``unique_trial_id`` when there is one, else
    ``trial_id``. A table without fixations is read from its words instead.
    """
    for key in ("fixations", "words"):
        frame = entry.get(key) if isinstance(entry, dict) else None
        if not isinstance(frame, pd.DataFrame) or frame.empty:
            continue
        trial_col = trial_column(frame)
        if {"participant_id", trial_col} <= set(frame.columns):
            pairs = frame[["participant_id", trial_col]].drop_duplicates()
            return frozenset(
                zip(pairs["participant_id"].astype(str), pairs[trial_col].astype(str))
            )
    return frozenset()


def frame_readings(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> tuple[frozenset[tuple[str, str]], frozenset[tuple[str, str, str]]]:
    """A loaded dataset's readings, as annotations are keyed on them.

    ``(trials, screens)``: the trial picker's ``(participant, trial)`` pairs
    (`upload_trials`) and every ``(participant, trial, screen)`` either table
    has.
    """
    screens: set[tuple[str, str, str]] = set()
    for frame in (fixations, words):
        trial_col = trial_column(frame)
        if not {"participant_id", trial_col, "screen_id"} <= set(frame.columns):
            continue
        rows = frame.loc[
            frame["screen_id"].notna(), ["participant_id", trial_col, "screen_id"]
        ].drop_duplicates()
        screens.update(
            zip(
                rows["participant_id"].astype(str),
                rows[trial_col].astype(str),
                rows["screen_id"].astype(str),
            )
        )
    return upload_trials({"fixations": fixations, "words": words}), frozenset(screens)


def dataset_records(session: Session) -> dict[str, list[dict[str, Any]]]:
    """Every dataset's annotations, the selected one's live: ``{name: records}``.

    What the recovery cache writes. The wizard's unnamed dataset is left out,
    and so are entries no dataset owns yet — :func:`unassigned_records`.
    """
    return {
        name: store_to_records(entries)
        for name, entries in sorted(STORE.by_dataset(session).items())
    }


def unassigned_records(session: Session) -> list[dict[str, Any]]:
    """Entries no dataset owns yet — cached as such, so none is lost.

    The :data:`UNASSIGNED_KEY` pool, plus the session store itself while no
    dataset owns it (a run that returned before :func:`activate_dataset`).
    """
    pool = _unassigned(session)
    if session.get(OWNER_KEY) is None:
        pool = {**_live(session), **pool}
    return store_to_records(pool)


def cache_payload(session: Session) -> dict[str, Any]:
    """The recovery cache's ``annotations`` value: ``{"datasets": …}``."""
    payload: dict[str, object] = {"datasets": dataset_records(session)}
    unassigned = unassigned_records(session)
    if unassigned:
        payload["unassigned"] = unassigned
    return payload


def store_signature(session: Session) -> list[Any]:
    """A cheap fingerprint of every dataset's annotations, for the cache.

    The live store by content (the editor writes it directly), the rest by
    :data:`STORE_REVISION_KEY`, so a rerun does not serialize every stored
    dataset's annotations.
    """
    return [
        int(session.get(STORE_REVISION_KEY) or 0),
        str(session.get(OWNER_KEY)),
        store_to_records(_live(session)),
        store_to_records(_unassigned(session)),
    ]


def _valid_records(records: object) -> list[dict[str, Any]]:
    """One malformed record costs that record, not the rest."""
    return [
        record
        for record in (records if isinstance(records, list) else [])
        if isinstance(record, dict)
    ]


def _payload_parts(payload: object) -> tuple[dict[object, object], object]:
    """A cached ``annotations`` value's per-dataset records and its
    ``unassigned`` records; empty for a value of any other shape."""
    if not isinstance(payload, dict):
        return {}, []
    found = payload.get("datasets")
    datasets = cast("dict[object, object]", found if isinstance(found, dict) else {})
    unassigned: object = payload.get("unassigned") or []
    return datasets, unassigned


def restore_payload(session: Session, payload: object) -> int:
    """Put back what :func:`cache_payload` wrote; how many annotations landed.

    A dataset this session already holds annotations for keeps its own — the
    restore's ``setdefault`` rule.

    The ``unassigned`` records, which no dataset owned when they were saved,
    go first to every upload whose trials include them — the uploads' frames
    are back in ``_datasets`` by now (``persistence.restore_state`` restores
    them first), and an annotation on a trial only one dataset has is that
    dataset's. An entry no upload claims (one on a built-in or public corpus,
    which is not in memory to ask) waits in :data:`UNASSIGNED_KEY` for the
    first real dataset the session opens — the one the manifest had selected,
    unless a link names another. Nothing is dropped, and the next save writes
    everything back per dataset.
    """
    datasets, unassigned = _payload_parts(payload)
    live = _live(session)
    owner = STORE.owner(session)
    store = STORE.stored(session)
    restored = 0

    def file_under(name: str, entries: dict[Key, Entry]) -> None:
        nonlocal live
        if name == owner:
            live = {**entries, **live}
        else:
            store[name] = {**entries, **(store.get(name) or {})}

    for name, records in datasets.items():
        name = str(name)
        entries = records_to_store(_valid_records(records))
        if not entries or name == PENDING_DATASET or name in store:
            continue
        if name == owner and live:
            continue
        file_under(name, entries)
        restored += len(entries)

    orphans = records_to_store(_valid_records(unassigned))
    if orphans:
        claimed: set[Key] = set()
        uploads = session.get("_datasets")
        for name, entry in (uploads if isinstance(uploads, dict) else {}).items():
            trials = upload_trials(entry)
            mine = {k: e for k, e in orphans.items() if _trial_of(k) in trials}
            if mine:
                file_under(str(name), mine)
                claimed.update(mine)
        rest = {k: e for k, e in orphans.items() if k not in claimed}
        _set_unassigned(session, {**rest, **_unassigned(session)})
        restored += len(orphans)
    session[ANNOTATIONS_STATE_KEY] = live
    if store:
        STORE.write(session, store)
    else:
        STORE.bump(session)
    return restored


def payload_count(payload: object) -> int:
    """How many annotations a cached ``annotations`` value holds."""
    if not isinstance(payload, dict):
        return 0
    datasets = payload.get("datasets")
    total = sum(
        len(records)
        for records in (datasets.values() if isinstance(datasets, dict) else [])
        if isinstance(records, list)
    )
    unassigned = payload.get("unassigned")
    return total + (len(unassigned) if isinstance(unassigned, list) else 0)


def get_entry(
    participant_id: str, trial_id: str, screen_id: str | None = None
) -> Entry:
    key = reading_key(participant_id, trial_id, screen_id)
    return live_store().get(key, default_entry())


def set_entry(
    participant_id: str,
    trial_id: str,
    *,
    star: bool,
    tags: list[str],
    note: str,
    screen_id: str | None = None,
) -> None:
    """Upsert a reading's star, tags and note, keeping its annotated fixations
    and words; empty entries are pruned to keep the store small."""
    key = reading_key(participant_id, trial_id, screen_id)
    store = live_store()
    old = store.get(key, default_entry())
    entry = _normalize_entry(star, tags, note, old.get(FIXATIONS), old.get(WORDS))
    if is_empty_entry(entry):
        store.pop(key, None)
    else:
        store[key] = entry


def item_marks(
    kind: str, participant_id: object, trial_id: object, screen_id: object = None
) -> list[Mark]:
    """The annotated fixations (or words) of a reading in the open dataset, on
    ``screen_id`` when it has screens."""
    return marks_on(
        live_store(), kind, reading_key(participant_id, trial_id, screen_id)
    )


def annotate_items(
    kind: str, reading: Key, items: Iterable[Item], change: Change
) -> None:
    """Apply ``change`` to fixations (or words) of a reading
    (:func:`reading_key`) in the open dataset. ``items`` are the data's own
    rows (`item_annotations.row_items`)."""
    change_items(live_store(), kind, reading, items, change)


#: Which dataset, stored revision and tables :func:`settle_items` last ran for.
_SETTLED_KEY = "_annotations_settled"


def settle_items(words: pd.DataFrame, fixations: pd.DataFrame) -> None:
    """Put the shown dataset's marks on the exact items of its tables
    (:func:`item_annotations.settle_marks`), once for each dataset opened: a
    script may have saved some without a screen or eye. The app itself writes
    both, where the data has them."""
    from .data import frame_fingerprint

    session = _session()
    revision = session.get(STORE_REVISION_KEY)
    tables = (frame_fingerprint(words), frame_fingerprint(fixations))
    shown = (session.get(OWNER_KEY), revision, tables)
    if session.get(_SETTLED_KEY) == shown:
        return
    session[_SETTLED_KEY] = shown
    for kind, frame in ((FIXATIONS, fixations), (WORDS, words)):
        settle_marks(live_store(), kind, frame)


def marked_trials() -> tuple[set[tuple[str, str]], set[tuple[str, str]]]:
    """The ``(participant, trial)`` of every starred trial, and of every trial
    with a flagged fixation or word, from the trials' entries and their
    screens'."""
    starred: set[tuple[str, str]] = set()
    flagged: set[tuple[str, str]] = set()
    for key, entry in live_store().items():
        if entry.get("star"):
            starred.add(_trial_of(key))
        if any(mark["flagged"] for kind in KINDS for mark in entry.get(kind) or []):
            flagged.add(_trial_of(key))
    return starred, flagged


def flag_counts() -> dict[tuple[str, str], int]:
    """How many fixations each ``(participant, trial)`` has flagged for
    review."""
    counts: dict[tuple[str, str], int] = {}
    for key, entry in live_store().items():
        flagged = sum(mark["flagged"] for mark in entry.get("fixations", []))
        if flagged:
            counts[_trial_of(key)] = counts.get(_trial_of(key), 0) + flagged
    return counts


def known_item_tags() -> list[str]:
    """Preset tags plus any tag used on the open dataset's fixations or words,
    sorted. Trials' own tags are another list (:func:`known_tags`)."""
    return sorted(
        {*PRESET_TAGS, *item_tags(_session().get(ANNOTATIONS_STATE_KEY) or {})}
    )


def known_tags(prefix: str = "", *, trial_level: bool = False) -> list[str]:
    """Preset tags plus any tag used in the dataset's store, sorted.

    ``prefix`` picks the dataset as :func:`store_for_prefix` does, so compare
    mode's scanpath B lists its own dataset's tags.

    ``trial_level`` leaves out tags used only on screen annotations — what the
    trial filters offer, since they read the trial's own entry (:func:`select_keys`)
    and a screen-only tag there could never match.
    """
    tags: set[str] = set(PRESET_TAGS)
    store = store_for_prefix(prefix) if prefix else live_store()
    for key, entry in store.items():
        if trial_level and len(key) > 2:
            continue
        tags.update(entry.get("tags", []))
    return sorted(tags)


def has_screen_annotations(prefix: str = "") -> bool:
    """Whether the dataset's store holds a star, tag or note on a screen."""
    store = store_for_prefix(prefix) if prefix else live_store()
    return any(len(key) > 2 and has_trial_part(e) for key, e in store.items())


def current_records() -> list[dict[str, Any]]:
    """The open dataset's annotations as records — the Export bundle's."""
    return store_to_records(live_store())


def select_keys(
    store: dict[Key, Entry],
    keys: list[Key],
    *,
    favorites_only: bool = False,
    required_tags: list[str] | None = None,
    excluded_tags: list[str] | None = None,
) -> list[Key]:
    """Pure core of :func:`filter_keys` — filter ``keys`` against ``store``.

    Trial level only: each key is looked up as given, so a parent
    ``(participant_id, trial_id)`` key reads the trial's own annotation and
    never a screen's. That is the filters' stated scope — a screen star or tag
    neither keeps nor drops its trial, and
    the panel offers only trial-level tags (:func:`known_tags`).

    - ``favorites_only``: keep only starred trials.
    - ``required_tags``: keep trials carrying *any* of these tags.
    - ``excluded_tags``: drop trials carrying *any* of these tags.
    """
    required = set(required_tags or [])
    excluded = set(excluded_tags or [])
    out: list[Key] = []
    for key in keys:
        entry = store.get(key)
        tags = set(entry.get("tags", [])) if entry else set()
        starred = bool(entry.get("star")) if entry else False
        if favorites_only and not starred:
            continue
        if required and not (tags & required):
            continue
        if excluded and (tags & excluded):
            continue
        out.append(key)
    return out


def filter_keys(
    keys: list[Key],
    *,
    favorites_only: bool = False,
    required_tags: list[str] | None = None,
    excluded_tags: list[str] | None = None,
    prefix: str = "",
) -> list[Key]:
    """Session-backed wrapper around :func:`select_keys`.

    ``prefix`` picks the dataset's store as :func:`store_for_prefix` does.
    """
    return select_keys(
        store_for_prefix(prefix) if prefix else live_store(),
        keys,
        favorites_only=favorites_only,
        required_tags=required_tags,
        excluded_tags=excluded_tags,
    )
