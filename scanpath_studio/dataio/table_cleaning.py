"""Cleaning a table as its files give it, before it is read under its mapping:
codes that stand for a missing value, and rows the files hold more than once.

Both are settings of a table's column mapping (`data_fields.MISSING_CODES_KEY`,
`data_fields.DROP_REPEATED_KEY`), so a saved dataset, a setup file, Share → Code
and ``api.load_scanpath_data`` all clean a table alike. Normalization applies
them (:func:`clean`, from `data.normalize` and `data.aggregate_char_boxes`);
the import screen counts what they would change (:func:`repeated_rows`,
:func:`suspected_codes`) and applies them to what it checks. Applying them
twice changes nothing more.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import Any, NamedTuple, cast

import numpy as np
import pandas as pd
from pandas.api.types import is_hashable

from ..shared.constants import plural
from .data_fields import (
    ALTERNATIVES,
    DROP_REPEATED_KEY,
    FIELDS,
    MISSING_CODES_KEY,
    TableKind,
    Value,
    column_fields,
)

#: What each table's rows are called, and what a copy of one does.
_ROW_EFFECT = {
    TableKind.WORDS: "each of these words is in its trial more than once",
    TableKind.FIXATIONS: "each of these fixations counts more than once",
    TableKind.RAW_GAZE: "each of these samples is drawn more than once",
}

#: The codes suggested where a column repeats one: numbers trackers and
#: analysis packages write for "no value". Any number can be given.
COMMON_CODES = (-1.0, -9.0, -99.0, -999.0, -9999.0, -99999.0, -32768.0)
#: The ones a real value can equal: suggested only where every other value of
#: the column is zero or more.
_ORDINARY_NEGATIVES = frozenset({-1.0, -9.0})
#: Those codes as a column of text spells them, whichever decimal mark it uses.
_CODE_SPELLINGS = frozenset(
    f"{int(code)}{decimals}"
    for code in COMMON_CODES
    for decimals in ("", *(mark + "0" * n for mark in ".," for n in range(1, 7)))
)
#: How often a column holds a value before it can be a code.
_MIN_REPEATS = 3


def missing_codes(schema: Mapping[str, Any] | None) -> tuple[float, ...]:
    """The numbers ``schema`` reads as missing values, in the order given.

    Raises ``ValueError`` for one that is not a number; one number, or a
    string of them split by commas or spaces, is read too, as a hand-written
    mapping may spell it."""
    value = (schema or {}).get(MISSING_CODES_KEY)
    if value is None or (isinstance(value, str) and not value.strip()):
        return ()
    given: Iterable[Any]
    if isinstance(value, str):
        given = value.replace(",", " ").split()
    elif isinstance(value, Iterable):
        given = value
    else:
        given = (value,)
    codes: list[float] = []
    for item in given:
        code = _code(item)
        if code is None:
            raise ValueError(
                f"{MISSING_CODES_KEY!r} holds {item!r}; a missing-value code is a "
                "number, such as -99"
            )
        codes.append(code)
    return tuple(dict.fromkeys(codes))


def _code(value: object) -> float | None:
    """``value`` as a code, or ``None`` when it is not a finite number."""
    if isinstance(value, bool) or not isinstance(value, (str, int, float, np.number)):
        return None
    try:
        code = float(str(value).strip().replace("−", "-"))
    except ValueError:
        return None
    return code if math.isfinite(code) else None


def code_text(code: float) -> str:
    """A code as a person writes it: ``-99``, not ``-99.0``."""
    return str(int(code)) if code == int(code) else str(code)


def as_setting(codes: Iterable[object]) -> list[int | float]:
    """``codes`` as the mapping stores them: numbers, whole ones as integers;
    an entry that is no number is left out."""
    read = (_code(code) for code in codes)
    return [int(c) if c == int(c) else c for c in dict.fromkeys(read) if c is not None]


def drops_repeated_rows(schema: Mapping[str, Any] | None) -> bool:
    """Whether ``schema`` removes repeated rows."""
    return (schema or {}).get(DROP_REPEATED_KEY) is True


def setting_problems(schema: Mapping[str, Any] | None) -> list[tuple[str, str]]:
    """``(setting key, message)`` for each cleaning setting that cannot be read."""
    problems = []
    try:
        missing_codes(schema)
    except ValueError as exc:
        problems.append((MISSING_CODES_KEY, str(exc)))
    drop = (schema or {}).get(DROP_REPEATED_KEY)
    if drop is not None and not isinstance(drop, bool):
        problems.append(
            (
                DROP_REPEATED_KEY,
                f"{DROP_REPEATED_KEY!r} is {drop!r}; it is true or false",
            )
        )
    return problems


def _columns_of(value: object) -> list[Any]:
    """The columns one mapping entry names."""
    if not value:
        return []
    return list(value) if isinstance(value, (list, tuple)) else [value]


def _mapped_by_use(
    kind: TableKind, frame: pd.DataFrame, schema: Mapping[str, Any]
) -> tuple[list[Any], set[Any]]:
    """``frame``'s mapped columns: those read as numbers, and those read as
    labels or text (the IDs of a participant, trial, text or screen, and the
    word itself)."""
    uses = {field.key: field.value for field in FIELDS[kind]}
    numbers: list[Any] = []
    labels: set[Any] = set()
    for key, value in column_fields(schema).items():
        use = uses.get(key, Value.LABEL)
        columns = [c for c in _columns_of(value) if c in frame.columns]
        if use.numeric or use is Value.MEASURE:
            numbers += columns
        else:
            labels.update(columns)
    return [c for c in dict.fromkeys(numbers) if c not in labels], labels


def _read_as_numbers(
    kind: TableKind, frame: pd.DataFrame, schema: Mapping[str, Any]
) -> tuple[list[Any], set[Any]]:
    """The columns the load reads as numbers, mapped or recognized by their
    name, and those it reads as labels or text."""
    from .data import FIX_OPTIONAL_FIELDS, WORD_OPTIONAL_FIELDS

    recognized = {
        TableKind.WORDS: WORD_OPTIONAL_FIELDS,
        TableKind.FIXATIONS: FIX_OPTIONAL_FIELDS,
    }.get(kind, [])
    numbers, labels = _mapped_by_use(kind, frame, schema)
    found = [
        source
        for source, _name, reading, _use in recognized
        if reading == "numeric" and source in frame.columns and source not in labels
    ]
    return list(dict.fromkeys([*numbers, *found])), labels


def number_columns(
    kind: TableKind, frame: pd.DataFrame, schema: Mapping[str, Any]
) -> list[Any]:
    """The columns of ``frame`` a missing-value code applies to: those the load
    reads as numbers, and every other column that holds only numbers."""
    numbers, labels = _read_as_numbers(kind, frame, schema)
    skip = {*numbers, *labels}
    others = [
        c
        for c, dtype in frame.dtypes.items()
        if c not in skip
        and pd.api.types.is_numeric_dtype(dtype)
        and not pd.api.types.is_bool_dtype(dtype)
    ]
    return [*numbers, *others]


def _numbers(frame: pd.DataFrame, column: str) -> pd.Series:
    """``frame[column]`` read as normalization reads a number column."""
    from .data import column_parse

    return column_parse(frame, column).parsed


def without_codes(
    kind: TableKind, frame: pd.DataFrame, schema: Mapping[str, Any]
) -> pd.DataFrame:
    """``frame`` with every cell that holds one of ``schema``'s missing-value
    codes empty, in the columns :func:`number_columns` names; ``frame`` itself
    when no cell does."""
    codes = missing_codes(schema)
    if not codes or frame.empty:
        return frame
    blanked = {}
    for column in number_columns(kind, frame, schema):
        coded = _numbers(frame, column).isin(codes)
        if coded.any():
            blanked[column] = frame[column].mask(coded)
    if not blanked:
        return frame
    out = frame.copy(deep=False)
    for column, values in blanked.items():
        out[column] = values
    return out


def mapped_without_codes(
    kind: TableKind,
    frame: pd.DataFrame,
    schema: Mapping[str, Any],
    fields: Iterable[str],
) -> pd.DataFrame:
    """:func:`without_codes` of the columns mapped to ``fields`` alone."""
    if not missing_codes(schema):
        return frame
    mapped = {k: v for k, v in schema.items() if k in {*fields, MISSING_CODES_KEY}}
    columns = [c for v in column_fields(mapped).values() for c in _columns_of(v)]
    return without_codes(kind, frame[[c for c in frame if c in columns]], mapped)


def coded_cells(
    kind: TableKind, frame: pd.DataFrame, schema: Mapping[str, Any]
) -> dict[float, int]:
    """How many cells each of ``schema``'s codes empties."""
    codes = missing_codes(schema)
    counts = dict.fromkeys(codes, 0)
    if codes:
        for column in number_columns(kind, frame, schema):
            values = _numbers(frame, column)
            for code in codes:
                counts[code] += int((values == code).sum())
    return counts


class SuspectedCode(NamedTuple):
    """A number a table seems to write for "no value"."""

    code: float
    #: The columns that repeat it, with how often each does.
    columns: dict[str, int]

    def describe(self) -> str:
        """``-99 (312 times in `x`, `y`)``, for a sentence."""
        named = ", ".join(f"`{c}`" for c in list(self.columns)[:4])
        more = len(self.columns) - 4
        if more > 0:
            named += f" and {more} more"
        count = sum(self.columns.values())
        return f"{code_text(self.code)} ({count:,} times in {named})"


def _repeats_as_code(values: pd.Series, code: float) -> int:
    """How often ``values`` holds ``code``, when it stands apart from the
    column's other values as a code does; else 0.

    Real positions left of or above the screen are negative too, but spread
    out: a code is one value repeated far more than any other below zero."""
    count = int((values == code).sum())
    if count < _MIN_REPEATS:
        return 0
    negative = values[(values < 0) & (values != code) & ~values.isin(COMMON_CODES)]
    if code in _ORDINARY_NEGATIVES:
        return 0 if len(negative) else count
    rival = int(negative.value_counts().max()) if len(negative) else 0
    return count if count >= _MIN_REPEATS * rival else 0


def _may_hold_code(column: pd.Series) -> bool:
    """Whether a column that is not all numbers has a cell that is or spells
    one of :data:`COMMON_CODES`: reading every cell as a number takes far longer."""
    if pd.api.types.is_numeric_dtype(column.dtype):
        return True
    return bool(column.isin([*_CODE_SPELLINGS, *COMMON_CODES]).any())


def suspected_codes(
    kind: TableKind, frame: pd.DataFrame, schema: Mapping[str, Any]
) -> list[SuspectedCode]:
    """The :data:`COMMON_CODES` repeated in the columns the load reads as
    numbers, and that ``schema`` does not already read as missing."""
    given = set(missing_codes(schema))
    found: dict[float, dict[str, int]] = {}
    for column in _read_as_numbers(kind, frame, schema)[0]:
        if not _may_hold_code(frame[column]):
            continue
        values = _numbers(frame, column)
        if not bool((values < 0).any()):
            continue
        for code in COMMON_CODES:
            if code not in given and (n := _repeats_as_code(values, code)):
                found.setdefault(code, {})[str(column)] = n
    return [SuspectedCode(code, found[code]) for code in COMMON_CODES if code in found]


class RepeatedRows(NamedTuple):
    """The rows of a table equal to an earlier one."""

    #: By position: a row equal to an earlier one in every loaded column.
    mask: np.ndarray
    #: Whether equal rows are certainly one row written again. Two fixations
    #: can last equally long at one place, so a Fixations table says so only
    #: with the time or the number of each.
    certain: bool

    @property
    def rows(self) -> int:
        return int(self.mask.sum())


def _compared(
    kind: TableKind,
    frame: pd.DataFrame,
    schema: Mapping[str, Any],
    keep: Collection[Any] | None,
) -> list[Any]:
    """The columns two rows must share to be copies: those the load reads
    (raw gaze reads them all). The name of the file is not one, unless an ID
    is read from it: a file added twice under two names holds copies."""
    from .data import (
        FIX_OPTIONAL_FIELDS,
        SOURCE_FILE_COLUMN,
        WORD_OPTIONAL_FIELDS,
        compute_keep_columns,
        schema_source_columns,
    )

    mapped = schema_source_columns(dict(schema))
    if kind is TableKind.RAW_GAZE:
        loaded = set(frame.columns)
    else:
        optional = (
            WORD_OPTIONAL_FIELDS if kind is TableKind.WORDS else FIX_OPTIONAL_FIELDS
        )
        loaded = compute_keep_columns(
            dict(schema),
            optional_sources=[entry[0] for entry in optional],
            keep_columns=keep,
        )
    if SOURCE_FILE_COLUMN not in mapped:
        loaded.discard(SOURCE_FILE_COLUMN)
    return [c for c in frame.columns if c in loaded]


def _numbered_by(kind: TableKind, schema: Mapping[str, Any]) -> list[Any]:
    """The columns that tell one row of a trial from the next: a fixation's
    or sample's time or number, a word's ID or box."""
    if kind is not TableKind.WORDS:
        keys: Sequence[str] = ("timestamp", "fixation_id")
    elif schema.get("word_id"):
        keys = ("word_id",)
    else:
        groups = ALTERNATIVES[TableKind.WORDS].groups.values()
        keys = next((g for g in groups if all(schema.get(k) for k in g)), ())
    return [c for key in keys for c in _columns_of(schema.get(key))]


def repeated_rows(
    kind: TableKind,
    frame: pd.DataFrame,
    schema: Mapping[str, Any],
    keep: Collection[Any] | None = None,
) -> RepeatedRows:
    """The rows of ``frame`` that repeat an earlier one under ``schema``, in
    every column the load reads (``keep`` beyond the mapped and recognized
    ones). With an *Event type* mapped, only rows it reads as fixations count:
    a sample report repeats a fixation's row by design."""
    from .data import fixation_events, trial_mapping_columns

    mask = np.zeros(len(frame), dtype=bool)
    trial = [c for c in trial_mapping_columns(schema.get("trial") or []) if c in frame]
    if frame.empty or not trial:
        return RepeatedRows(mask, certain=True)
    marks = [c for c in _numbered_by(kind, schema) if c in frame.columns]
    certain = bool(marks)
    if not certain:
        # Without them equal rows prove nothing. Gaze samples and words are
        # not worth a word then; fixations are, where place and duration agree.
        needed = [schema.get(key) for key in ("x", "y", "duration")]
        if kind is not TableKind.FIXATIONS or not all(c in frame for c in needed):
            return RepeatedRows(mask, certain=False)
        marks = needed
    rows = np.flatnonzero(frame[marks].notna().any(axis=1).to_numpy())
    if kind is TableKind.FIXATIONS and schema.get("event_type"):
        read = fixation_events(frame, dict(schema), table="").keep.to_numpy()
        rows = rows[read[rows]]
    # A few columns first: a table without copies, the usual one, is told by
    # its IDs alone, and only the rows that share them are compared whole.
    reader = [c for c in _columns_of(schema.get("participant")) if c in frame]
    ids = list(dict.fromkeys([*reader, *trial, *marks]))
    rows = rows[frame[ids].iloc[rows].duplicated(keep=False).to_numpy()]
    if len(rows):
        compared = frame[_compared(kind, frame, schema, keep)].iloc[rows]
        mask[rows[equal_rows(compared).to_numpy()]] = True
    return RepeatedRows(mask, certain)


def equal_rows(frame: pd.DataFrame) -> pd.Series:
    """Which rows of ``frame`` equal an earlier one in every column, also where
    a column holds lists or arrays, which have no hash to compare by."""
    unhashable = [
        c
        for c, dtype in frame.dtypes.items()
        if not pd.api.types.is_numeric_dtype(dtype)
        and not isinstance(dtype, pd.StringDtype)
        and not frame[c].map(is_hashable).all()
    ]
    if unhashable:
        frame = frame.copy(deep=False)
        for column in unhashable:
            frame[column] = frame[column].map(_comparable)
    return frame.duplicated()


def _comparable(value: object) -> object:
    if isinstance(value, np.ndarray):
        value = value.tolist()
    return value if is_hashable(value) else repr(value)


class Cleaned(NamedTuple):
    """A table cleaned as its mapping says (:func:`clean`)."""

    frame: pd.DataFrame
    #: The rows of the table given that ``frame`` holds, by position.
    rows: np.ndarray


def clean(
    kind: TableKind,
    frame: pd.DataFrame,
    schema: Mapping[str, Any],
    keep: Collection[Any] | None = None,
) -> Cleaned:
    """``frame`` cleaned as ``schema`` says: its codes emptied, then, where it
    removes repeated rows, each row equal to an earlier one left out."""
    frame = without_codes(kind, frame, schema)
    rows = np.arange(len(frame))
    if drops_repeated_rows(schema):
        repeated = repeated_rows(kind, frame, schema, keep)
        if repeated.certain and repeated.rows:
            rows = rows[~repeated.mask]
            frame = cast("pd.DataFrame", frame.iloc[rows])
    return Cleaned(frame, rows)


def repeated_note(kind: TableKind, repeated: RepeatedRows) -> str:
    """What the repeated rows do to the dataset, or ``""`` without any."""
    n = repeated.rows
    if not n:
        return ""
    if repeated.certain:
        return (
            f"{plural(n, 'row')} {'repeats' if n == 1 else 'repeat'} an earlier row "
            f"exactly, so {_ROW_EFFECT[kind]}."
        )
    return (
        f"{plural(n, 'row')} {'equals' if n == 1 else 'equal'} an earlier row, but no "
        "Timestamp or Fixation ID is mapped to tell a copied row from two alike "
        "fixations, so all are kept. Map one if the table has it."
    )


def cleaning_issues(
    kind: TableKind,
    frame: pd.DataFrame,
    schema: Mapping[str, Any],
    *,
    table: str,
    keep: Collection[Any] | None = None,
) -> list[str]:
    """What a load should say about codes and copies it was not told to clean,
    each line naming the setting that does."""
    issues = []
    if suspects := suspected_codes(kind, frame, schema):
        codes = as_setting(s.code for s in suspects)
        issues.append(
            f"{table}: "
            + "; ".join(s.describe() for s in suspects)
            + " looks like a code for a missing value, but is read as a number. "
            f"If it is one, pass missing_codes={codes} (--missing-code)."
        )
    repeated = repeated_rows(kind, frame, schema, keep)
    if repeated.rows and not (repeated.certain and drops_repeated_rows(schema)):
        issues.append(
            f"{table}: {repeated_note(kind, repeated)}"
            + (
                " Pass drop_repeated_rows=True (--drop-repeated-rows) to leave "
                "them out."
                if repeated.certain
                else ""
            )
        )
    return issues
