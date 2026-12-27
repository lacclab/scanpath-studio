"""R data files (``.rda`` / ``.RData`` and ``.rds``) as the table readers in
:mod:`data` take them.

A read asks for one table, and an R file can hold several, among objects that
are no table at all. :func:`table_source` picks the tables the read is for and
hands them over as a Feather file in memory, with the values a CSV export of the
same data frame would give: factors as their labels, and whole numbers as
integers whichever way R stored them.

R's format has no index: naming the columns of a file already takes reading all
of it. What the last files read hold is therefore kept, the values compressed, so
the passes one import makes (names, rows, a preview) parse a file once.
"""

from __future__ import annotations

import hashlib
import io
import os
import threading
from collections import OrderedDict
from collections.abc import Callable, Iterable, Iterator, Sequence
from typing import TYPE_CHECKING, Any, NamedTuple

import numpy as np
import pandas as pd
import pyarrow as pa
from pyarrow import feather

from ..shared.constants import SOURCE_FILE_COLUMN
from .rda import SKIPPED_COLUMNS_ATTR, RDataError, read_r_data

if TYPE_CHECKING:
    from typing import TypeAlias

    #: A table to read, as `data._TableSource` describes one.
    _Source: TypeAlias = Any
    #: Says from a table's column names whether it holds fixations or words.
    _KindOf: TypeAlias = Callable[[Sequence[str]], str | None]
    #: The most bytes a file of a given size may unpack to.
    _Limit: TypeAlias = Callable[[int], int]

#: File names that hold R data, in lower case. ``.rds`` holds one object.
R_SUFFIXES = (".rda", ".rdata", ".rds")
#: How many bytes of converted tables are kept for the next read. The newest
#: stays whatever its size.
_KEPT_BYTES = 128 * 1024 * 1024
#: How many files' contents (names, no values) are remembered.
_KEPT_FILES = 512
#: Past this a double no longer holds every whole number.
_WHOLE = 2.0**53
_SAVE_ONE = (
    'In R, save the table you need by itself, as in saveRDS(fixations, "fixations.rds")'
)


class RTable(NamedTuple):
    """One data frame of an R file."""

    #: The name R reaches it by; "" for the one table of an ``.rds`` file.
    name: str
    #: The list it is an item of; ``None`` for a table in no list.
    parent: str | None
    #: How many lists it is inside of.
    depth: int
    columns: tuple[str, ...]
    #: The columns left out, as they hold no single value per row.
    skipped: tuple[str, ...]


class _File(NamedTuple):
    """What an R file was found to hold, without the values."""

    tables: tuple[RTable, ...]
    guessed_encoding: bool


class ChoiceNote(str):
    """A read note that says which tables were read: for information, where
    others warn."""

    __slots__ = ()


class TableFile(io.BytesIO):
    """An R file's table as a Feather file, with what its read should say."""

    def __init__(
        self, data: bytes, name: str, notes: Iterable[str], *, stacked: bool
    ) -> None:
        super().__init__(data)
        self.name = f"{name}.feather"
        self.read_notes = list(notes)
        #: Is it several tables of the file, each row naming its own?
        self.stacked = stacked


class _Kept:
    """What the R files read last hold, by their content.

    What is in a file (:class:`_File`, or why it can't be read) is small and
    kept for many files, so the passes that only ask for names never parse one
    twice. The values, as Feather files, are kept up to `_KEPT_BYTES`."""

    def __init__(self) -> None:
        self._files: OrderedDict[bytes, _File | RDataError] = OrderedDict()
        self._data: OrderedDict[tuple[bytes, tuple[str, ...]], bytes] = OrderedDict()
        self._lock = threading.Lock()
        #: Held while a file is parsed: two sessions reading one file parse it
        #: once, and two large files are never unpacked at the same time.
        self.parsing = threading.Lock()

    def file(self, key: bytes) -> _File | RDataError | None:
        with self._lock:
            return self._files.get(key)

    def add_file(self, key: bytes, file: _File | RDataError) -> None:
        with self._lock:
            self._files[key] = file
            while len(self._files) > _KEPT_FILES:
                self._files.popitem(last=False)

    def data(self, key: bytes, names: tuple[str, ...]) -> bytes | None:
        """The table ``names`` of a file make: one of its own or several as one."""
        with self._lock:
            if (key, names) in self._data:
                self._data.move_to_end((key, names))
            return self._data.get((key, names))

    def add_data(self, key: bytes, names: tuple[str, ...], data: bytes) -> None:
        with self._lock:
            self._data[key, names] = data
            while len(self._data) > 1 and self._size() > _KEPT_BYTES:
                self._data.popitem(last=False)

    def _size(self) -> int:
        return sum(map(len, self._data.values()))


_KEPT = _Kept()


class _Choice(NamedTuple):
    """The tables of a file that one read takes."""

    key: bytes
    raw: bytes
    file: _File
    used: tuple[RTable, ...]

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(t.name for t in self.used)


def is_r_file(name: str) -> bool:
    """Whether a file of this name holds R data."""
    return name.lower().endswith(R_SUFFIXES)


def table_columns(
    source: _Source, kind: str | None, kind_of: _KindOf, limit: _Limit | None = None
) -> list[str]:
    """The columns of the table :func:`table_source` gives."""
    used = _choice(source, kind, kind_of, limit).used
    columns = list(used[0].columns)
    if len(used) > 1 and SOURCE_FILE_COLUMN not in columns:
        columns.append(SOURCE_FILE_COLUMN)
    return columns


def table_kinds(
    source: _Source, kind_of: _KindOf, limit: _Limit | None = None
) -> set[str | None]:
    """What ``kind_of`` calls each table of an R file."""
    return set(_kinds(_opened(source, limit)[2].tables, kind_of).values())


def table_source(
    source: _Source, kind: str | None, kind_of: _KindOf, limit: _Limit | None = None
) -> TableFile:
    """The table a read of ``kind`` takes from an R file.

    Of several data frames, that is the one whose columns ``kind_of`` calls
    ``kind``; a read of any other table takes the one that is neither fixations
    nor words. One outside any list comes before one inside, as a fitted model
    or a plot holds a copy of its data, and so does one whose columns are not
    recognized. A list of tables with the same columns,
    such as one per participant, is read as one table, whose ``source_file``
    column names each row's. The read's notes say which were read and which
    left out.

    Raises:
        RDataError: The file holds no data frame, or several and no telling
            which one is meant.
    """
    choice = _choice(source, kind, kind_of, limit)
    data = _KEPT.data(choice.key, choice.names)
    if data is None:
        with _KEPT.parsing:
            data = _KEPT.data(choice.key, choice.names) or _made(choice, limit)
    return TableFile(
        data,
        str(getattr(source, "name", source)),
        _notes(choice),
        stacked=len(choice.used) > 1,
    )


def _choice(
    source: _Source, kind: str | None, kind_of: _KindOf, limit: _Limit | None
) -> _Choice:
    key, raw, file = _opened(source, limit)
    return _Choice(key, raw, file, _chosen(file.tables, kind, kind_of))


def _opened(source: _Source, limit: _Limit | None) -> tuple[bytes, bytes, _File]:
    """An R file's key, its bytes and what it holds, which is some table."""
    raw = _bytes(source)
    key = hashlib.blake2b(raw, digest_size=16).digest()
    file = _KEPT.file(key)
    if file is None:
        with _KEPT.parsing:
            file = _KEPT.file(key) or _parsed(key, raw, limit)
    if isinstance(file, RDataError):
        raise RDataError(str(file))
    if not file.tables:
        raise RDataError(f"it holds no data frame. {_SAVE_ONE}")
    return key, raw, file


def _parsed(key: bytes, raw: bytes, limit: _Limit | None) -> _File | RDataError:
    """Read an R file, keeping what it holds."""
    try:
        file, frames = _read(raw, limit)
        for table in file.tables:
            most = limit(len(raw)) if limit is not None else None
            _KEPT.add_data(
                key, (table.name,), _feather(_arrow(frames[table.name], most))
            )
    except RDataError as exc:
        if not isinstance(exc.__cause__, MemoryError):  # Which can pass.
            _KEPT.add_file(key, exc)
        return exc
    finally:
        pa.default_memory_pool().release_unused()
    _KEPT.add_file(key, file)
    return file


def _read(raw: bytes, limit: _Limit | None) -> tuple[_File, dict[str, pd.DataFrame]]:
    held = io.BytesIO(raw)
    held.name = "The file"
    found = read_r_data(held, limit=limit(len(raw)) if limit is not None else None)
    tables: list[RTable] = []
    frames: dict[str, pd.DataFrame] = {}
    items = found.value if found.workspace else {"": found.value}
    for name, value in items.items():
        for table, frame in _tables(value, name, None, 0):
            tables.append(table)
            frames[table.name] = frame
    return _File(tuple(tables), found.guessed_encoding), frames


def _tables(
    value: object, name: str, parent: str | None, depth: int
) -> Iterator[tuple[RTable, pd.DataFrame]]:
    """The data frames in an R value, named as R would reach them."""
    if isinstance(value, pd.DataFrame):
        if len(value.columns):
            skipped = tuple(value.attrs.get(SKIPPED_COLUMNS_ATTR, ()))
            columns = tuple(str(c) for c in value.columns)
            yield RTable(name, parent, depth, columns, skipped), value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _tables(item, f"{name}${key}" if name else key, name, depth + 1)
    elif isinstance(value, list):
        for i, item in enumerate(value, start=1):
            yield from _tables(item, f"{name}[[{i}]]", name, depth + 1)


def _made(choice: _Choice, limit: _Limit | None) -> bytes:
    """The chosen tables as one Feather file, kept."""
    parts = [_KEPT.data(choice.key, (name,)) for name in choice.names]
    if any(part is None for part in parts):
        _file, frames = _read(choice.raw, limit)
        most = limit(len(choice.raw)) if limit is not None else None
        tables = [_arrow(frames[name], most) for name in choice.names]
    else:
        tables = [feather.read_table(io.BytesIO(part)) for part in parts if part]
    data = _feather(_stacked(tables, choice.names))
    _KEPT.add_data(choice.key, choice.names, data)
    return data


def _chosen(
    tables: tuple[RTable, ...], kind: str | None, kind_of: _KindOf
) -> tuple[RTable, ...]:
    kinds = _kinds(tables, kind_of)
    depth = min(t.depth for t in tables)
    top = [t for t in tables if t.depth == depth]
    candidates = [t for t in top if kinds[t.columns] == kind]
    if not candidates and kind is not None:
        # Deeper ones can be a model's copy of its data. One is taken only when
        # no table above it could be the one meant, under names not recognized.
        deeper = [t for t in tables if kinds[t.columns] == kind]
        level = min((t.depth for t in deeper), default=0)
        candidates = [t for t in top if kinds[t.columns] is None]
        candidates += [t for t in deeper if t.depth == level]
    candidates = candidates or top
    first = candidates[0]
    if len(candidates) == 1 or all(
        first.parent is not None
        and t.parent == first.parent
        and set(t.columns) == set(first.columns)
        for t in candidates
    ):
        return tuple(candidates)
    raise RDataError(
        f"it holds several tables ({_quoted([t.name for t in candidates])}) and no "
        f"telling which one to read. {_SAVE_ONE}"
    )


def _kinds(
    tables: Iterable[RTable], kind_of: _KindOf
) -> dict[tuple[str, ...], str | None]:
    """What each set of columns holds: a list has many tables with one set."""
    return {columns: kind_of(columns) for columns in {t.columns for t in tables}}


def _notes(choice: _Choice) -> list[str]:
    notes: list[str] = []
    tables, used = choice.file.tables, choice.used
    left_out = [t.name for t in tables if t not in used]
    if len(tables) > 1:
        notes.append(
            ChoiceNote(
                f"Read {_quoted(choice.names)} from this R file"
                + (" as one table" if len(used) > 1 else "")
                + (f" and left out {_quoted(left_out)}." if left_out else ".")
            )
        )
    if skipped := dict.fromkeys(c for t in used for c in t.skipped):
        notes.append(
            f"Left out {_quoted(list(skipped))}, which hold lists, tables or complex "
            "numbers instead of one value per row."
        )
    if choice.file.guessed_encoding:
        notes.append(
            "Some of its text doesn't say how its letters are encoded, so it was "
            "read as Western European. If letters look wrong, save the file again "
            "from a current version of R."
        )
    return notes


def _quoted(names: Sequence[str], most: int = 6) -> str:
    shown = [f"“{name}”" for name in names[:most]]
    if len(names) > most:
        shown.append(f"{len(names) - most} more")
    return ", ".join(shown)


def _bytes(source: _Source) -> bytes:
    """All of ``source``, left rewound."""
    if isinstance(source, (str, os.PathLike)):
        with open(source, "rb") as handle:
            return handle.read()
    source.seek(0)
    data = source.read()
    source.seek(0)
    return bytes(data)


def _arrow(frame: pd.DataFrame, most: int | None) -> pa.Table:
    """``frame`` as an Arrow table whose text takes no more than ``most`` bytes."""
    return pa.table({str(c): _values(frame[c], most) for c in frame.columns})


def _values(column: pd.Series, most: int | None) -> pa.Array:
    """A column's values, typed as reading them from a CSV file would."""
    values = pa.Array.from_pandas(column)
    if pa.types.is_dictionary(values.type):
        # A factor writes each label once, however many rows have it.
        sizes = [len(label.encode()) for label in values.dictionary.to_pylist()]
        rows = column.cat.codes.to_numpy()
        if most is not None and np.append(sizes, 0)[rows].sum() > most:
            raise RDataError("The R data file unpacks to too much data.")
        values = values.cast(pa.large_string())
    if values.null_count == len(values):
        return pa.nulls(len(values))
    if pa.types.is_floating(values.type) and not values.null_count:
        numbers = column.to_numpy()
        if (abs(numbers) <= _WHOLE).all() and (numbers % 1 == 0).all():
            return pa.array(numbers.astype("int64"))
    return values


def _feather(table: pa.Table) -> bytes:
    """``table`` as a Feather file, a column without values as empty numbers."""
    empty = [f.name for f in table.schema if pa.types.is_null(f.type)]
    for name in empty:
        at = table.column_names.index(name)
        table = table.set_column(at, name, table[name].cast(pa.float64()))
    out = io.BytesIO()
    feather.write_feather(table, out, compression="zstd")
    return out.getvalue()


def _stacked(tables: list[pa.Table], names: tuple[str, ...]) -> pa.Table:
    """Tables with the same columns as one, each row naming its table."""
    if len(tables) == 1:
        return tables[0]
    parts = []
    for name, table in zip(names, tables):
        part = table
        for at, column in enumerate(part.column_names):
            if part[column].null_count == len(part):  # Of no type of its own.
                part = part.set_column(at, column, pa.nulls(len(part)))
        if SOURCE_FILE_COLUMN not in part.column_names:
            part = part.append_column(
                SOURCE_FILE_COLUMN,
                pa.repeat(pa.scalar(name, pa.large_string()), len(part)),
            )
        parts.append(part)
    try:
        return pa.concat_tables(parts, promote_options="permissive")
    except (pa.ArrowInvalid, pa.ArrowTypeError) as exc:
        raise RDataError(
            f"its tables {_quoted(names)} hold different kinds of values in one "
            f"column ({exc})"
        ) from exc
