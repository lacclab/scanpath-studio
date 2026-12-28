"""Annotations on single fixations and words: a review flag and tags.

A *mark* is one annotated item as a record of the annotations file holds it::

    {"fixation_id": "12", "eye": "L", "flagged": True, "tags": ["Review"]}
    {"word_id": "7", "flagged": False, "tags": ["Target"]}

An entry of the annotation store (:mod:`scanpath_studio.dataio.annotations`) keeps
its marks under :data:`FIXATIONS` and :data:`WORDS`. Ids are read within the
entry's reading: on a trial recorded over several screens both kinds of id may
start again on each screen, so a mark made on a screen is in that screen's
entry. A mark that states no screen (or no eye) is on every item with its id.

The functions here are pure, on marks and on the plain store dict; the session
and the file format are in :mod:`scanpath_studio.dataio.annotations`, the widgets in
:mod:`scanpath_studio.ui.item_annotations_ui`.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import TYPE_CHECKING, Any, NamedTuple, Protocol, TypedDict, cast

import numpy as np
import pandas as pd

from ..shared.constants import WORD_KEY

if TYPE_CHECKING:
    from .annotations import Entry, Key

#: The two kinds of item, by the store entry's (and file record's) field.
FIXATIONS = "fixations"
WORDS = "words"
KINDS = (FIXATIONS, WORDS)
#: Each kind's id column in a table, and id field in a mark.
ID_COLUMNS = {FIXATIONS: "fixation_id", WORDS: "word_id"}

#: The columns an exported table's rows gain for the annotations on them.
FLAGGED_COLUMN = "annotation_flagged"
TAGS_COLUMN = "annotation_tags"
#: The column each highlight of annotated items reads.
ANNOTATED_COLUMNS = {"flagged": FLAGGED_COLUMN, "tagged": TAGS_COLUMN}
#: What separates the tags in one cell of a CSV file.
TAG_SEPARATOR = ";"


class Mark(TypedDict, total=False):
    """One annotated item. A stored mark has ``flagged`` and ``tags``; a mark
    a script gives may leave ``flagged`` out, which states nothing about it."""

    fixation_id: str
    word_id: str
    eye: str
    flagged: bool
    tags: list[str]


class Item(NamedTuple):
    """One fixation or word within its reading (and screen); ``eye`` is
    ``""`` where the data, or the mark, names none."""

    id: str
    eye: str = ""

    def covers(self, row: Item) -> bool:
        """Whether an annotation on this item is on the data's ``row``."""
        return self.id == row.id and (
            not self.eye or not row.eye or self.eye == row.eye
        )


class Change(NamedTuple):
    """An edit of some items' annotations; ``flagged`` ``None`` leaves each
    item's flag as it is."""

    flagged: bool | None = None
    add: tuple[str, ...] = ()
    remove: tuple[str, ...] = ()


# ---------------------------------------------------------------------------
# Ids, tags and marks
# ---------------------------------------------------------------------------


class _HasItem(Protocol):
    """A numpy or pandas scalar: ``item()`` gives the plain Python value."""

    def item(self) -> object: ...


def id_text(value: object) -> str:
    """An id cell as the app keys it: a whole number read as a decimal
    (``3.0``) is ``3``, as `data.stable_id` casts it; text stays as written,
    so ``"t.0"`` is not ``"t"``."""
    if hasattr(value, "item") and not isinstance(value, str):
        value = cast("_HasItem", value).item()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def id_order(value: str) -> tuple[int, float, str]:
    """Ids in number order where they are numbers (``2`` before ``10``), then
    as text."""
    try:
        number = float(value)
    except ValueError:
        return (1, 0.0, value)
    return (0, number, value) if math.isfinite(number) else (1, 0.0, value)


def is_missing(value: object) -> bool:
    """Whether a cell or field holds nothing (``None``, NaN, NA)."""
    if value is None:
        return True
    if isinstance(value, (list, tuple, set, frozenset)) or hasattr(value, "shape"):
        return False
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _text(value: object) -> str:
    return "" if is_missing(value) else id_text(value)


def eye_text(value: object) -> str:
    """An eye as the fixations table spells it (``left`` is ``L``)."""
    from .data import spell_eye

    return spell_eye(_text(value))


def clean_tags(tags: object) -> list[str]:
    """``tags`` trimmed, sorted, each once; anything but a list is none."""
    tags = tags if isinstance(tags, (list, tuple, set, frozenset)) else []
    return sorted({str(t).strip() for t in tags if str(t).strip()})


def chosen_tags(tags: object) -> list[str]:
    """The tags a highlight keeps to, as `clean_tags` has them; one tag given
    as text is a list of one."""
    return clean_tags([tags] if isinstance(tags, str) else tags)


def make_mark(
    kind: str, item: Item, *, flagged: bool = False, tags: Iterable[str] = ()
) -> Mark:
    fields: dict[str, object] = {ID_COLUMNS[kind]: item.id}
    if item.eye:
        fields["eye"] = item.eye
    fields |= {"flagged": bool(flagged), "tags": clean_tags(list(tags))}
    return cast("Mark", fields)


def item_of(kind: str, mark: Mapping[str, Any]) -> Item:
    """The item ``mark`` is on; its ``id`` is ``""`` when it names none."""
    eye = eye_text(mark.get("eye")) if kind == FIXATIONS else ""
    return Item(_text(mark.get(ID_COLUMNS[kind])), eye)


def is_marked(mark: Mapping[str, Any] | None) -> bool:
    """Whether a mark says anything: a flag or a tag."""
    return bool(mark and (mark.get("flagged") or mark.get("tags")))


def _joined(
    kind: str, given: Iterable[Mapping[str, Any]], *, stated_wins: bool
) -> list[Mark]:
    """``given`` as stored marks, one per item, in id order, the empty ones
    left out. Marks on one item join their tags; a later mark's stated flag
    replaces the earlier one's with ``stated_wins``, else either flag holds."""
    found: dict[Item, Mark] = {}
    for mark in given:
        item = item_of(kind, mark)
        if not item.id:
            continue
        old = found.get(item) or make_mark(kind, item)
        flagged = old["flagged"]
        if "flagged" in mark and not is_missing(mark["flagged"]):
            stated = bool(mark["flagged"])
            flagged = stated if stated_wins else flagged or stated
        tags = [*old["tags"], *clean_tags(mark.get("tags"))]
        found[item] = make_mark(kind, item, flagged=flagged, tags=tags)
    ordered = sorted(found, key=lambda item: (id_order(item.id), item.eye))
    return [found[item] for item in ordered if is_marked(found[item])]


def clean_marks(kind: str, values: object) -> list[Mark]:
    """``values`` as stored marks; what is not a mark is left out."""
    listed = values if isinstance(values, (list, tuple)) else []
    return _joined(
        kind, [m for m in listed if isinstance(m, Mapping)], stated_wins=False
    )


def given_marks(kind: str, values: object) -> list[Mark]:
    """``values`` as a script states them: like :func:`clean_marks`, but a mark
    that says nothing about its flag has no ``flagged``, and one that only
    clears a flag is kept."""
    listed = values if isinstance(values, (list, tuple)) else []
    found: dict[Item, Mark] = {}
    for mark in listed:
        if not isinstance(mark, Mapping) or not (item := item_of(kind, mark)).id:
            continue
        old = found.get(item)
        stated = [m["flagged"] for m in (old, mark) if m and "flagged" in m]
        tags = [*(old["tags"] if old else []), *clean_tags(mark.get("tags"))]
        found[item] = make_mark(kind, item, flagged=any(stated), tags=tags)
        if not stated:
            del found[item]["flagged"]
    return [mark for mark in found.values() if "flagged" in mark or mark["tags"]]


def merge_marks(
    kind: str, old: Sequence[Mark], given: Sequence[Mapping[str, Any]]
) -> list[Mark]:
    """``given`` written over ``old``: tags join, a stated flag replaces."""
    return _joined(kind, [*old, *given], stated_wins=True)


def marks_problem(kind: str, values: object) -> str | None:
    """What is wrong with a file record's ``kind`` field, or ``None``."""
    if not isinstance(values, list) or not all(isinstance(m, dict) for m in values):
        return f"{kind} must be a list of annotations"
    column = ID_COLUMNS[kind]
    checks = (
        (lambda m: _is_id(m.get(column)), f"one of its {kind} has no usable {column}"),
        (
            lambda m: isinstance(m.get("flagged", False), bool),
            f"flagged must be true or false on its {kind}",
        ),
        (
            lambda m: isinstance(m.get("eye") or "", str),
            f"eye must be text on its {kind}",
        ),
        (
            lambda m: (
                isinstance(m.get("tags") or [], list)
                and all(map(_is_id, m.get("tags") or []))
            ),
            f"tags must be a list of text labels on its {kind}",
        ),
    )
    return next(
        (problem for valid, problem in checks for mark in values if not valid(mark)),
        None,
    )


def _is_id(value: object) -> bool:
    return isinstance(value, (str, int, float)) and not isinstance(value, bool)


# ---------------------------------------------------------------------------
# One reading's items in a store
# ---------------------------------------------------------------------------


def _marks(entry: Mapping[str, Any], kind: str) -> list[Mark]:
    return list(entry.get(kind) or [])


def _reading_keys(store: Mapping[Key, Entry], reading: Key) -> list[Key]:
    """The entries whose marks are on ``reading``: a screen's own and its
    trial's, or for a whole trial every one of the trial's."""
    if len(reading) > 2:
        keys: list[Key] = [reading[:2], reading]
        return [key for key in keys if key in store]
    return [key for key in store if key[:2] == reading]


def marks_on(store: Mapping[Key, Entry], kind: str, reading: Key) -> list[Mark]:
    """The ``kind`` marks on ``reading``: a trial, or one screen of it."""
    return clean_marks(
        kind,
        [
            mark
            for key in _reading_keys(store, reading)
            for mark in _marks(store[key], kind)
        ],
    )


def mark_for(kind: str, marks: Iterable[Mark], row: Item) -> Mark | None:
    """What ``marks`` say about the data's ``row``, or ``None``."""
    return marks_for(kind, marks, [row])[0]


def marks_for(
    kind: str, marks: Iterable[Mark], rows: Iterable[Item]
) -> list[Mark | None]:
    """What ``marks`` say about each of the data's ``rows``."""
    by_id: dict[str, list[tuple[Item, Mark]]] = {}
    for mark in marks:
        item = item_of(kind, mark)
        by_id.setdefault(item.id, []).append((item, mark))
    return [
        _row_mark(kind, row, [m for i, m in by_id.get(row.id, ()) if i.covers(row)])
        for row in rows
    ]


def _row_mark(kind: str, row: Item, covering: Sequence[Mark]) -> Mark | None:
    """The marks ``covering`` the data's ``row`` as one mark on it."""
    if not row.id or not covering:
        return None
    stated = [m["flagged"] for m in covering if "flagged" in m]
    tags = [tag for m in covering for tag in m["tags"]]
    mark = make_mark(kind, row, flagged=any(stated), tags=tags)
    if not stated:
        # Given by a script that says nothing about the flag.
        del mark["flagged"]
    return mark


def change_items(
    store: dict[Key, Entry],
    kind: str,
    reading: Key,
    rows: Iterable[Item],
    change: Change,
) -> None:
    """Apply ``change`` to the data's ``rows`` of ``reading``, in place.

    What ``rows`` had is written back on exactly those items: a mark that
    covered one of them without naming its screen or eye is replaced.
    """
    from .annotations import default_entry, is_empty_entry

    rows = [row for row in dict.fromkeys(rows) if row.id]
    before = marks_on(store, kind, reading)
    changed = []
    for row, found in zip(rows, marks_for(kind, before, rows), strict=True):
        old = found or make_mark(kind, row)
        flagged = old["flagged"] if change.flagged is None else change.flagged
        tags = {*old["tags"], *change.add} - set(change.remove)
        changed.append(make_mark(kind, row, flagged=flagged, tags=tags))
    by_id: dict[str, list[Item]] = {}
    for row in rows:
        by_id.setdefault(row.id, []).append(row)
    for key in _reading_keys(store, reading):
        kept = [
            m
            for m in _marks(store[key], kind)
            if (item := item_of(kind, m)).id not in by_id
            or not any(item.covers(row) for row in by_id[item.id])
        ]
        _put_marks(store, key, kind, kept)
        if is_empty_entry(store[key]):
            store.pop(key)
    entry = store.setdefault(reading, default_entry())
    _put_marks(store, reading, kind, [*_marks(entry, kind), *changed])
    if is_empty_entry(store[reading]):
        store.pop(reading)


def _put_marks(
    store: dict[Key, Entry], key: Key, kind: str, marks: Sequence[Mark]
) -> None:
    """Replace the entry's ``kind`` marks with a new entry, leaving the old
    one (which a preview may hold) as it was."""
    entry: dict[str, Any] = {k: v for k, v in store[key].items() if k != kind}
    if clean := clean_marks(kind, marks):
        entry[kind] = clean
    store[key] = cast("Entry", entry)


def item_tags(store: Mapping[Key, Entry]) -> set[str]:
    """Every tag used on a fixation or word."""
    return {
        tag
        for entry in store.values()
        for kind in KINDS
        for mark in _marks(entry, kind)
        for tag in mark["tags"]
    }


# ---------------------------------------------------------------------------
# The data's rows
# ---------------------------------------------------------------------------


def row_items(kind: str, frame: pd.DataFrame) -> list[Item]:
    """Each row of a words or fixations table as annotations name it: the
    fixation ID and eye, or the word ID as the data spells it. ``id`` is
    ``""`` on a row without one."""
    column = ID_COLUMNS[kind]
    if column not in frame.columns:
        return [Item("")] * len(frame)
    ids = [_text(value) for value in frame[column].tolist()]
    if kind == WORDS:
        if WORD_KEY in frame.columns:
            keys = [_text(value) for value in frame[WORD_KEY].tolist()]
            ids = [key or number for key, number in zip(keys, ids, strict=True)]
        return [Item(value) for value in ids]
    if "eye" not in frame.columns:
        return [Item(value) for value in ids]
    spelled = {eye: eye_text(eye) for eye in frame["eye"].dropna().unique()}
    eyes = [spelled.get(eye, "") for eye in frame["eye"].tolist()]
    return [Item(value, eye) for value, eye in zip(ids, eyes, strict=True)]


def trial_column(frame: pd.DataFrame) -> str:
    """The column annotations key a trial by, as the trial picker lists it."""
    return "unique_trial_id" if "unique_trial_id" in frame.columns else "trial_id"


def trial_rows(
    frame: pd.DataFrame | None, trials: Collection[tuple[str, str]]
) -> pd.DataFrame:
    """The rows of ``frame`` on ``trials``, their index counting from 0."""
    if frame is None:
        return pd.DataFrame()
    trial = trial_column(frame)
    if frame.empty or not trials or not {"participant_id", trial} <= set(frame.columns):
        return frame.iloc[:0]
    # The trial ids narrow a large table before any row is read as text.
    kept = frame[_text_isin(frame[trial], {t for _, t in trials})]
    kept = kept[_text_isin(kept["participant_id"], {p for p, _ in trials})]
    pairs = zip(kept["participant_id"].astype(str), kept[trial].astype(str))
    return kept[[pair in trials for pair in pairs]].reset_index(drop=True)


def _text_isin(values: pd.Series, wanted: set[str]) -> pd.Series:
    if not pd.api.types.is_string_dtype(values):
        values = values.astype(str)
    return values.isin(wanted)


def row_screens(frame: pd.DataFrame) -> list[str | None]:
    """Each row's screen ID, ``None`` where the data names none."""
    if "screen_id" not in frame.columns:
        return [None] * len(frame)
    return [None if is_missing(v) else str(v) for v in frame["screen_id"].tolist()]


class _Row(NamedTuple):
    """One annotated row of a table: where it is, and its mark."""

    trial: tuple[str, str]
    screen: str | None
    mark: Mark
    #: Its position in the trials' rows of the data, ``None`` for a mark on an
    #: item the data does not have.
    position: int | None


def annotated_trials(
    store: Mapping[Key, Entry], kind: str
) -> frozenset[tuple[str, str]]:
    """The trials with a ``kind`` mark on them or on one of their screens."""
    return frozenset((k[0], k[1]) for k, e in store.items() if e.get(kind))


def _found_rows(
    store: Mapping[Key, Entry], kind: str, rows: pd.DataFrame
) -> list[_Row]:
    """Every mark of ``store`` on the data's ``rows`` (`trial_rows`), one per
    row it is on, then the marks on an item the data does not have."""
    placed: list[_Row] = []
    used: set[tuple[Key, Item]] = set()
    if not rows.empty:
        trials = zip(
            rows["participant_id"].astype(str), rows[trial_column(rows)].astype(str)
        )
        by_id: dict[tuple[Key, str], list[Mark]] = {}
        for key, entry in store.items():
            for mark in _marks(entry, kind):
                by_id.setdefault((key, item_of(kind, mark).id), []).append(mark)
        for position, (trial, screen, item) in enumerate(
            zip(trials, row_screens(rows), row_items(kind, rows), strict=True)
        ):
            keys: list[Key] = [trial] if screen is None else [trial, (*trial, screen)]
            marks: list[Mark] = []
            for key in keys:
                for mark in by_id.get((key, item.id), ()):
                    if item_of(kind, mark).covers(item):
                        marks.append(mark)
                        used.add((key, item_of(kind, mark)))
            if found := _row_mark(kind, item, marks):
                placed.append(_Row(trial, screen, found, position))
    lost = [
        _Row((key[0], key[1]), key[2] if len(key) > 2 else None, mark, None)
        for key, entry in sorted(store.items())
        for mark in _marks(entry, kind)
        if (key, item_of(kind, mark)) not in used
    ]
    return placed + lost


def place_marks(
    store: Mapping[Key, Entry], kind: str, frame: pd.DataFrame | None
) -> tuple[dict[Key, list[Mark]], list[tuple[Key, Mark]]]:
    """The ``kind`` marks on the exact items of the data's ``frame``, by the
    reading or screen each is on, and the marks on an item it lacks."""
    rows = trial_rows(frame, annotated_trials(store, kind))
    placed: dict[Key, list[Mark]] = {}
    lost: list[tuple[Key, Mark]] = []
    for row in _found_rows(store, kind, rows):
        key: Key = row.trial if row.screen is None else (*row.trial, row.screen)
        if row.position is None:
            lost.append((key, row.mark))
        else:
            placed.setdefault(key, []).append(row.mark)
    return placed, lost


def _is_loose(kind: str, key: Key, mark: Mark) -> bool:
    """Whether a mark leaves out its screen or eye, which the data may have."""
    return len(key) == 2 or (kind == FIXATIONS and not mark.get("eye"))


def settle_marks(
    store: dict[Key, Entry], kind: str, frame: pd.DataFrame | None
) -> None:
    """Put each mark that names no screen or eye on the exact items of
    ``frame`` it covers, in place, so that editing one of them leaves the
    others as they are. A mark on none of them stays as given."""
    from .annotations import default_entry, is_empty_entry

    loose: dict[Key, Entry] = {}
    for key, entry in store.items():
        if marks := [m for m in _marks(entry, kind) if _is_loose(kind, key, m)]:
            loose[key] = {**default_entry(), kind: marks}
    if not loose:
        return
    placed, lost = place_marks(loose, kind, frame)
    for key, mark in lost:
        placed.setdefault(key, []).append(mark)
    for key in {*loose, *placed}:
        entry = store.get(key) or default_entry()
        exact = [m for m in _marks(entry, kind) if not _is_loose(kind, key, m)]
        store[key] = entry
        _put_marks(store, key, kind, [*exact, *placed.get(key, [])])
        if is_empty_entry(store[key]):
            store.pop(key)


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------

#: What each kind's table says about an item beside its annotations, read from
#: the data; blank where the data is not to hand.
_CONTEXT = {
    FIXATIONS: ("order_in_trial", "timestamp_ms", "duration_ms", "x", "y", "word_id"),
    WORDS: ("text_id",),
}


def table_columns(kind: str, *, screens: bool) -> list[str]:
    """The columns of a ``kind`` table, in order."""
    return [
        "participant_id",
        "trial_id",
        *(["screen_id"] if screens else []),
        ID_COLUMNS[kind],
        *(["eye"] if kind == FIXATIONS else []),
        "flagged",
        "tags",
        *_CONTEXT[kind],
        "text",
    ]


def _context_rows(
    kind: str, rows: pd.DataFrame, words: pd.DataFrame | None
) -> pd.DataFrame:
    """``rows``' context columns: each fixation with the word it is on, as the
    reading measures place it; onsets and positions the app filled in blank."""
    from .data import shareable_frame

    if kind == WORDS:
        return rows.reindex(columns=[*_CONTEXT[kind], "text"])
    placed = _on_words(rows, words)
    numbers = placed.get("word_id", pd.Series(pd.NA, index=rows.index, dtype=object))
    shown = shareable_frame(rows, table="fixations").reindex(columns=_CONTEXT[kind])
    shown["word_id"] = numbers.to_numpy()
    shown["text"] = pd.NA
    if words is None or not {"word_id"} <= set(words.columns) & set(placed.columns):
        return shown
    keys = [*_reading_columns(rows, words), "word_id"]
    lookup = words[words["word_id"].notna()].drop_duplicates(keys)
    named = pd.DataFrame(
        {
            **{key: lookup[key] for key in keys},
            "_shown": [item.id for item in row_items(WORDS, lookup)],
            "_text": lookup["text"] if "text" in lookup.columns else pd.NA,
        }
    )
    joined = placed[keys].merge(named, on=keys, how="left")
    shown["word_id"] = joined["_shown"].to_numpy()
    shown["text"] = joined["_text"].to_numpy()
    return shown


def _reading_columns(rows: pd.DataFrame, words: pd.DataFrame) -> list[str]:
    return [
        c
        for c in ("participant_id", trial_column(rows), "screen_id")
        if c in rows.columns and c in words.columns
    ]


def _on_words(rows: pd.DataFrame, words: pd.DataFrame | None) -> pd.DataFrame:
    from ..analysis.measures import assign_fixations_to_words
    from .multipart import grouping_columns

    if words is None or words.empty:
        return rows
    if "word_id" not in rows.columns and not (
        {"x", "y"} <= set(rows.columns)
        and {"x", "y", "width", "height"} <= set(words.columns)
    ):
        return rows
    keys = grouping_columns(rows)
    if not keys or keys != grouping_columns(words):
        return rows
    return assign_fixations_to_words(rows, words)


def item_table(
    store: Mapping[Key, Entry],
    kind: str,
    *,
    words: pd.DataFrame | None = None,
    fixations: pd.DataFrame | None = None,
    screens: bool = False,
) -> pd.DataFrame:
    """One row per annotated fixation or word, in :func:`table_columns` order.

    With the dataset's tables, each row is an item of the data with what
    identifies it there (a fixation's position, onset, duration and word; a
    word's text), and a mark that names no screen or eye gives a row for each
    item it is on. A mark on an item the data does not have keeps its row,
    those columns blank.
    """
    trials = annotated_trials(store, kind)
    rows = trial_rows(fixations if kind == FIXATIONS else words, trials)
    found = _found_rows(store, kind, rows)
    screens = screens or any(row.screen is not None for row in found)
    columns = table_columns(kind, screens=screens)
    ids = pd.DataFrame(
        [
            {
                "participant_id": row.trial[0],
                "trial_id": row.trial[1],
                "screen_id": row.screen,
                ID_COLUMNS[kind]: item_of(kind, row.mark).id,
                "eye": item_of(kind, row.mark).eye or None,
                "flagged": row.mark["flagged"],
                "tags": list(row.mark["tags"]),
            }
            for row in found
        ],
        columns=[c for c in columns if c not in (*_CONTEXT[kind], "text")],
    )
    if found:
        ids["flagged"] = ids["flagged"].astype(bool)
    positions = [row.position for row in found if row.position is not None]
    if positions:
        shown = trial_rows(words, trials) if kind == FIXATIONS else None
        context = _context_rows(
            kind, rows.iloc[positions].reset_index(drop=True), shown
        )
        ids = ids.join(context)
    return ids.reindex(columns=columns)


def with_annotation_columns(
    kind: str,
    frame: pd.DataFrame,
    store: Mapping[Key, Entry],
    trial: Key,
) -> pd.DataFrame:
    """One trial's exported table with :data:`FLAGGED_COLUMN` and
    :data:`TAGS_COLUMN` saying what is annotated on each row."""
    items = row_items(kind, frame)
    by_screen: dict[str | None, list[int]] = {}
    for position, screen in enumerate(row_screens(frame)):
        by_screen.setdefault(screen, []).append(position)
    flagged, tags = [False] * len(items), [""] * len(items)
    for screen, positions in by_screen.items():
        if screen is None:
            marks = clean_marks(kind, (store.get(trial) or {}).get(kind))
        else:
            marks = marks_on(store, kind, (*trial, screen))
        found = marks_for(kind, marks, [items[position] for position in positions])
        for position, mark in zip(positions, found, strict=True):
            if mark:
                flagged[position] = mark["flagged"]
                tags[position] = tags_text(mark["tags"])
    return frame.assign(**{FLAGGED_COLUMN: flagged, TAGS_COLUMN: tags})


def tags_text(tags: Iterable[str]) -> str:
    """Tags as one cell of a CSV file."""
    return f"{TAG_SEPARATOR} ".join(tags)


def flagged_rows(frame: pd.DataFrame) -> pd.Series:
    """Which rows of ``frame`` its :data:`FLAGGED_COLUMN` flags."""
    from .data import display_mask

    if FLAGGED_COLUMN not in frame.columns:
        return pd.Series(data=False, index=frame.index)
    return display_mask(frame[FLAGGED_COLUMN])


def tagged_rows(
    frame: pd.DataFrame, tags: Collection[str] | str | None = None
) -> pd.Series:
    """Which rows of ``frame`` have one of ``tags`` in their
    :data:`TAGS_COLUMN`; any tag when ``tags`` names none."""
    if TAGS_COLUMN not in frame.columns:
        return pd.Series(data=False, index=frame.index)
    cells = frame[TAGS_COLUMN].map(lambda v: "" if is_missing(v) else str(v).strip())
    wanted = chosen_tags(tags)
    if not wanted:
        return cells.ne("")
    # Between separators, so a tag that holds one is still found whole.
    spaced = cells.map(lambda cell: f"{TAG_SEPARATOR} {cell}{TAG_SEPARATOR} ")
    found = pd.Series(data=False, index=frame.index)
    for tag in wanted:
        found |= spaced.str.contains(
            f"{TAG_SEPARATOR} {tag}{TAG_SEPARATOR} ", regex=False
        )
    return found


def highlighted_kinds(settings: Mapping[str, Any]) -> set[str]:
    """Which of :data:`KINDS` a figure's settings mark or hide by annotation:
    the *Flagged* and *Tagged* rules, of any compared scanpath, and a highlight
    of the flagged or tagged words."""
    kinds = set()
    if settings.get("highlight_column") in ANNOTATED_COLUMNS.values():
        kinds.add(WORDS)
    styles = [settings, *(settings.get(f"style_{side}") for side in "abcd")]
    flags = [style.get("fixation_flags") for style in styles if style]
    # A replay takes B's rules as an option of its own.
    if any(map(annotated_rules, [*flags, settings.get("fixation_flags_b")])):
        kinds.add(FIXATIONS)
    return kinds


def records_of(
    records: Iterable[Mapping[str, Any]], kinds: Collection[str]
) -> list[dict[str, Any]]:
    """Annotation ``records`` cut to their marks of ``kinds``."""
    ids = ("participant_id", "trial_id", "screen_id")
    return [
        {name: record[name] for name in (*ids, *sorted(kinds)) if name in record}
        for record in records
        if any(record.get(kind) for kind in kinds)
    ]


def annotated_rules(flags: Mapping[str, Any] | None) -> list[str]:
    """The fixation rules on annotations that ``flags`` turns on."""
    return [
        rule
        for rule in ANNOTATED_COLUMNS
        if str(((flags or {}).get(rule) or {}).get("mode") or "Off") != "Off"
    ]


def with_columns(frame: pd.DataFrame) -> pd.DataFrame:
    """``frame`` with the annotation columns, blank where it has none."""
    blank = {FLAGGED_COLUMN: False, TAGS_COLUMN: ""}
    return frame.assign(**{c: v for c, v in blank.items() if c not in frame.columns})


def _trial_positions(
    frame: pd.DataFrame, trials: Collection[tuple[str, str]]
) -> dict[tuple[str, str], list[int]]:
    """Which of ``frame``'s rows, counting from 0, are on each of ``trials``."""
    trial = trial_column(frame)
    # The trial ids narrow a large table before any row is read as text.
    kept = np.flatnonzero(_text_isin(frame[trial], {t for _, t in trials}))
    ids = frame[["participant_id", trial]].iloc[kept].astype(str)
    found: dict[tuple[str, str], list[int]] = {}
    for position, key in zip(
        kept.tolist(), zip(ids["participant_id"], ids[trial]), strict=True
    ):
        if key in trials:
            found.setdefault(key, []).append(position)
    return found


def own_columns(frame: pd.DataFrame) -> list[Any]:
    """The columns of a reading's table that a user can pick as its data: not
    the annotation ones, which come and go with a highlight, nor the mark on a
    combined screen, which says how its rows count."""
    from .data import user_columns
    from .multipart import COMBINED_SCREEN

    apart = {*ANNOTATED_COLUMNS.values(), COMBINED_SCREEN}
    return [c for c in user_columns(frame) if c not in apart]


def annotated_table(
    kind: str, frame: pd.DataFrame, store: Mapping[Key, Entry]
) -> pd.DataFrame:
    """A table of any number of trials with the annotation columns of ``store``
    on its rows; ``frame`` itself when ``store`` annotates none of them."""
    trials = annotated_trials(store, kind)
    trial = trial_column(frame)
    if frame.empty or not trials or not {"participant_id", trial} <= set(frame.columns):
        return frame
    positions = _trial_positions(frame, trials)
    if not positions:
        return frame
    flagged = flagged_rows(frame).to_numpy(copy=True)
    tags = (
        frame[TAGS_COLUMN]
        .map(lambda v: "" if is_missing(v) else str(v))
        .to_numpy(object)
        if TAGS_COLUMN in frame.columns
        else np.full(len(frame), "", dtype=object)
    )
    for key, rows in positions.items():
        own = with_annotation_columns(kind, frame.iloc[rows], store, key)
        flagged[rows] = own[FLAGGED_COLUMN].to_numpy(dtype=bool)
        tags[rows] = own[TAGS_COLUMN].to_numpy(object)
    return frame.assign(**{FLAGGED_COLUMN: flagged, TAGS_COLUMN: tags})


def readings_of_words(
    words: pd.DataFrame, reading: Key, items: Iterable[Item]
) -> dict[Key, list[Item]]:
    """The words ``items`` of ``reading`` in the other trials on its text: the
    same ID and spelling, on the same screen. ``words`` is the whole table."""
    text = next((c for c in ("unique_text_id", "text_id") if c in words.columns), None)
    trial = trial_column(words)
    if text is None or not {"participant_id", trial, "word_id"} <= set(words.columns):
        return {}
    wanted = set(items)
    own = trial_rows(words, {(reading[0], reading[1])})
    at = [
        item in wanted and (len(reading) < 3 or screen == reading[2])
        for item, screen in zip(row_items(WORDS, own), row_screens(own), strict=True)
    ]
    own = own[at]
    if own.empty or own[text].isna().any():
        return {}
    same = [c for c in (text, "screen_id", "word_id", "text") if c in words.columns]
    candidates = words[
        words[text].isin(own[text]) & words["word_id"].isin(own["word_id"])
    ]
    signature = set(own[same].astype(str).itertuples(index=False, name=None))
    rows = candidates[same].astype(str).itertuples(index=False, name=None)
    candidates = candidates[[row in signature for row in rows]]
    found: dict[Key, list[Item]] = {}
    for participant, name, screen, item in zip(
        candidates["participant_id"].astype(str),
        candidates[trial].astype(str),
        row_screens(candidates),
        row_items(WORDS, candidates),
        strict=True,
    ):
        key: Key = (
            (participant, name) if screen is None else (participant, name, screen)
        )
        if key[:2] != reading[:2]:
            found.setdefault(key, []).append(item)
    return found
