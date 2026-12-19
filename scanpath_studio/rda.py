"""Read the data frames in an R ``.rda`` / ``.RData`` file.

Some public corpora (MECO, for one) publish their reports only as R data
files. The Python readers for them are either slow (``rdata`` takes minutes on
a 30 MB file) or under a licence this package cannot ship (``pyreadr`` is
AGPL), so this module reads the format itself. It covers what a saved data
frame holds: logical, integer, double and character vectors, factors, lists and
pairlists, symbols and references, and the compact ALTREP sequences R writes
for row names. Anything else (environments, closures, byte code) raises
:class:`RDataError` rather than guessing.

The format is R's own serialization (``serialize.c`` in R's sources): a
compressed stream that starts ``RDX2`` / ``RDX3``, then XDR (big-endian)
items, each a flags word that gives its type, whether attributes and a tag
follow, and the payload.
"""

from __future__ import annotations

import bz2
import gzip
import lzma
import struct
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar, Literal

import numpy as np
import pandas as pd

__all__ = ["RDataError", "read_rda"]


class RDataError(ValueError):
    """The file is not an R data file this reader understands."""


# SEXP types (Rinternals.h) and the serialization's pseudo-types (serialize.c).
_NILSXP, _SYMSXP, _LISTSXP, _CLOSXP, _ENVSXP, _PROMSXP, _LANGSXP = 0, 1, 2, 3, 4, 5, 6
_CHARSXP, _LGLSXP, _INTSXP, _REALSXP, _CPLXSXP, _STRSXP = 9, 10, 13, 14, 15, 16
_DOTSXP, _VECSXP, _EXPRSXP, _RAWSXP = 17, 19, 20, 24
_REFSXP, _NILVALUE_SXP = 255, 254
_ALTREP_SXP, _ATTRLISTSXP, _ATTRLANGSXP = 238, 239, 240
#: Pseudo-types that stand for one fixed object and carry no payload.
_MARKERS = {
    253: "GlobalEnv",
    252: "UnboundValue",
    251: "MissingArg",
    250: "BaseNamespace",
    242: "EmptyEnv",
    241: "BaseEnv",
}
_PAIRLIST_TYPES = {
    _LISTSXP,
    _LANGSXP,
    _CLOSXP,
    _PROMSXP,
    _DOTSXP,
    _ATTRLISTSXP,
    _ATTRLANGSXP,
}

#: The vectors read straight into an array, by their element type.
_ARRAY_TYPES = {
    _INTSXP: ">i4",
    _LGLSXP: ">i4",
    _REALSXP: ">f8",
    _CPLXSXP: ">c16",
    _RAWSXP: "u1",
}

_IS_OBJECT = 1 << 8
_HAS_ATTR = 1 << 9
_HAS_TAG = 1 << 10
# CHARSXP encoding bits in the flags' "levels" (Defn.h).
_LATIN1_MASK = 1 << 2
_NA_INT = -(2**31)
_INT = struct.Struct(">i")
_INT_PAIR = struct.Struct(">ii")


@dataclass
class _Symbol:
    name: str


@dataclass
class _Pairlist:
    """A pairlist, flattened: its tags and values in order."""

    tags: list[str | None] = field(default_factory=list)
    values: list[Any] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {tag: value for tag, value in zip(self.tags, self.values) if tag}


@dataclass
class _Logical:
    """An R logical vector: integers where 1 is TRUE and ``NA_integer_`` NA."""

    codes: np.ndarray


@dataclass
class _RObject:
    """A vector with its attributes, before it becomes a Python value."""

    value: Any
    attributes: dict[str, Any]


def _decompress(raw: bytes) -> bytes:
    if raw[:2] == b"\x1f\x8b":
        return gzip.decompress(raw)
    if raw[:3] == b"BZh":
        return bz2.decompress(raw)
    if raw[:6] == b"\xfd7zXZ\x00":
        return lzma.decompress(raw)
    return raw


class _Reader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.view = memoryview(data)
        self.pos = 0
        self.refs: list[Any] = []
        # Most strings in a report repeat (a participant id on every row), so
        # each distinct byte string is decoded once.
        self.strings: dict[bytes, str] = {}

    # -- primitives ---------------------------------------------------------
    def int32(self) -> int:
        (value,) = _INT.unpack_from(self.data, self.pos)
        self.pos += 4
        return int(value)

    def length(self) -> int:
        n = self.int32()
        if n == -1:
            upper, lower = _INT_PAIR.unpack_from(self.data, self.pos)
            self.pos += 8
            n = (int(upper) << 32) + int(lower)
        return n

    def array(self, dtype: str, n: int) -> np.ndarray:
        size = np.dtype(dtype).itemsize * n
        if self.pos + size > len(self.data):
            raise RDataError("The R data file ends early.")
        out = np.frombuffer(self.data, dtype=dtype, count=n, offset=self.pos)
        self.pos += size
        return out

    def chars(self, levels: int) -> str | None:
        n = self.int32()
        if n == -1:
            return None
        raw = bytes(self.view[self.pos : self.pos + n])
        self.pos += n
        text = self.strings.get(raw)
        if text is None:
            encoding = "latin-1" if levels & _LATIN1_MASK else "utf-8"
            text = raw.decode(encoding, errors="replace")
            self.strings[raw] = text
        return text

    # -- items --------------------------------------------------------------
    def item(self) -> object:
        flags = self.int32()
        kind = flags & 0xFF
        reader = self._READERS.get(kind)
        if reader is not None:
            return reader(self, flags)
        if kind in _MARKERS:
            return _Symbol(_MARKERS[kind])
        if kind in _PAIRLIST_TYPES:
            return self.pairlist(flags)
        value = self.vector(kind)
        if flags & _HAS_ATTR:
            return _RObject(value, self.attributes())
        return value

    def _nil(self, _flags: int) -> None:
        return None

    def _reference(self, flags: int) -> object:
        index = flags >> 8 or self.int32()
        return self.refs[index - 1]

    def _symbol(self, _flags: int) -> _Symbol:
        symbol = _Symbol(str(self.item()))
        self.refs.append(symbol)
        return symbol

    def _chars(self, flags: int) -> str | None:
        return self.chars(flags >> 12)

    def _altrep(self, _flags: int) -> object:
        return self.altrep()

    _READERS: ClassVar[dict[int, Callable[[_Reader, int], object]]] = {
        _NILVALUE_SXP: _nil,
        _REFSXP: _reference,
        _SYMSXP: _symbol,
        _CHARSXP: _chars,
        _ALTREP_SXP: _altrep,
    }

    def attributes(self) -> dict[str, Any]:
        attrs = self.item()
        return attrs.as_dict() if isinstance(attrs, _Pairlist) else {}

    def pairlist(self, flags: int) -> _Pairlist:
        out = _Pairlist()
        # A pairlist is a chain of cells, each flagged like the first; walked
        # as a loop so a long one does not recurse once per cell.
        while True:
            if flags & _HAS_ATTR:
                self.item()
            tag = self.item() if flags & _HAS_TAG else None
            out.tags.append(tag.name if isinstance(tag, _Symbol) else None)
            out.values.append(self.item())
            flags = self.int32()
            kind = flags & 0xFF
            if kind == _NILVALUE_SXP:
                return out
            if kind not in _PAIRLIST_TYPES:
                # The tail is some other item: read it as the last value.
                self.pos -= 4
                out.tags.append(None)
                out.values.append(self.item())
                return out

    def vector(self, kind: int) -> object:
        if kind == _NILSXP:
            return None
        if kind == _ENVSXP:
            raise RDataError("R environments are not supported.")
        n = self.length()
        if kind in _ARRAY_TYPES:
            array = self.array(_ARRAY_TYPES[kind], n)
            return _Logical(array) if kind == _LGLSXP else array
        if kind == _STRSXP:
            return self.strings_vector(n)
        if kind in (_VECSXP, _EXPRSXP):
            return [self.item() for _ in range(n)]
        raise RDataError(f"Unsupported R object type {kind}.")

    def strings_vector(self, n: int) -> list[str | None]:
        out: list[str | None] = [None] * n
        data, unpack, strings = self.data, _INT_PAIR.unpack_from, self.strings
        pos = self.pos
        for i in range(n):
            flags, size = unpack(data, pos)
            pos += 8
            if (flags & 0xFF) != _CHARSXP:
                raise RDataError("A character vector holds something else.")
            if size == -1:
                continue
            raw = data[pos : pos + size]
            pos += size
            text = strings.get(raw)
            if text is None:
                encoding = "latin-1" if (flags >> 12) & _LATIN1_MASK else "utf-8"
                text = raw.decode(encoding, errors="replace")
                strings[raw] = text
            out[i] = text
        self.pos = pos
        return out

    def altrep(self) -> object:
        info = self.item()
        state = self.item()
        attributes = self.item()
        name = ""
        if isinstance(info, _Pairlist) and info.values:
            first = info.values[0]
            name = first.name if isinstance(first, _Symbol) else ""
        value = _ALTREP_CLASSES.get(name, _unsupported_altrep(name))(state)
        if isinstance(attributes, _Pairlist):
            return _RObject(value, attributes.as_dict())
        return value


def _compact_seq(dtype: str) -> Callable[[object], np.ndarray]:
    def expand(state: object) -> np.ndarray:
        n, start, step = (float(v) for v in np.asarray(state)[:3])
        return (start + step * np.arange(int(n))).astype(dtype)

    return expand


def _wrapped(state: object) -> object:
    # A wrapper's state is list(<the vector>, <metadata>).
    return state[0] if isinstance(state, list) else state


def _deferred_string(state: object) -> list[str | None]:
    # list/pairlist(<the numbers>, <scalar info>): the numbers as R prints them.
    if isinstance(state, _Pairlist):
        values = state.values[0]
    elif isinstance(state, list):
        values = state[0]
    else:
        raise RDataError("A compact R string vector holds no numbers.")
    if isinstance(values, _RObject):
        values = values.value
    numbers = np.asarray(values)
    if numbers.dtype.kind == "i":
        return [None if v == _NA_INT else str(int(v)) for v in numbers]
    return [None if np.isnan(v) else f"{v:.15g}" for v in numbers]


def _unsupported_altrep(name: str) -> Callable[[object], object]:
    def fail(_state: object) -> object:
        raise RDataError(f"Unsupported compact R vector {name or '(unnamed)'}.")

    return fail


_ALTREP_CLASSES: dict[str, Callable[[object], object]] = {
    "compact_intseq": _compact_seq("int32"),
    "compact_realseq": _compact_seq("float64"),
    "wrap_integer": _wrapped,
    "wrap_logical": _wrapped,
    "wrap_real": _wrapped,
    "wrap_string": _wrapped,
    "wrap_complex": _wrapped,
    "wrap_raw": _wrapped,
    "wrap_list": _wrapped,
    "deferred_string": _deferred_string,
}


def _class_of(obj: object) -> list[str]:
    if not isinstance(obj, _RObject):
        return []
    cls = obj.attributes.get("class")
    if isinstance(cls, _RObject):
        cls = cls.value
    return [c for c in cls or [] if c]


def _bare(obj: object) -> object:
    return obj.value if isinstance(obj, _RObject) else obj


def _column(obj: object, n_rows: int) -> object:
    """One data-frame column as an array pandas takes."""
    value = _bare(obj)
    if isinstance(obj, _RObject) and "factor" in _class_of(obj):
        levels = _bare(obj.attributes.get("levels"))
        levels = [str(level) for level in levels] if isinstance(levels, list) else []
        codes = np.asarray(value).astype(np.int64) - 1
        codes[codes < 0] = -1  # NA_integer_ - 1 is far below zero.
        return pd.Categorical.from_codes(
            codes, categories=pd.Index(levels, dtype="str")
        )
    if isinstance(value, list):
        if all(v is None or isinstance(v, str) for v in value):
            return pd.array(value, dtype="str")
        return pd.Series(value, dtype=object)
    if value is None:
        return np.full(n_rows, np.nan)
    return _numeric_column(value)


def _numeric_column(value: object) -> object:
    if isinstance(value, _Logical):
        return _with_missing(value.codes != 0, value.codes == _NA_INT, "boolean")
    array = np.asarray(value)
    if array.dtype.kind == "i":
        return _with_missing(array.astype(np.int32), array == _NA_INT, "Int32")
    if array.dtype.kind == "f":
        return array.astype(np.float64)
    return array


def _with_missing(
    values: np.ndarray, missing: np.ndarray, dtype: Literal["boolean", "Int32"]
) -> object:
    """``values`` as they are, or as pandas' nullable ``dtype`` where any is NA."""
    if not missing.any():
        return values
    out = pd.array(values, dtype=dtype)
    out[missing] = pd.NA
    return out


def _row_count(obj: _RObject, columns: list[Any]) -> int:
    row_names = _bare(obj.attributes.get("row.names"))
    if isinstance(row_names, list):
        return len(row_names)
    if row_names is not None:
        names = np.asarray(row_names)
        # The compact form c(NA_integer_, -n) stands for rows 1..n.
        if names.dtype.kind == "i" and len(names) == 2 and names[0] == _NA_INT:
            return abs(int(names[1]))
        return len(names)
    if not columns:
        return 0
    first = _bare(columns[0])
    if isinstance(first, _Logical):
        return len(first.codes)
    return len(first) if isinstance(first, (list, np.ndarray)) else 0


def _to_python(obj: object) -> object:
    columns = _bare(obj)
    if (
        isinstance(obj, _RObject)
        and isinstance(columns, list)
        and "data.frame" in _class_of(obj)
    ):
        names = _bare(obj.attributes.get("names"))
        names = names if isinstance(names, list) else []
        n_rows = _row_count(obj, columns)
        frame = {
            str(name): _column(column, n_rows) for name, column in zip(names, columns)
        }
        return pd.DataFrame(frame)
    if isinstance(columns, list):
        return [_to_python(v) for v in columns]
    if isinstance(columns, _Logical):
        return _column(columns, len(columns.codes))
    return columns


def read_rda(path: str | Path) -> dict[str, Any]:
    """Every object an ``.rda`` file saves, by name.

    A data frame comes back as a :class:`pandas.DataFrame`: its integer
    columns as ``int32`` (``Int32`` where any value is ``NA``), doubles as
    ``float64``, character columns as strings and factors as categoricals.
    Other vectors come back as NumPy arrays or lists.

    Raises:
        RDataError: The file is not an R data file, or saves an object this
            reader does not support.
    """
    name = Path(path).name
    raw = Path(path).read_bytes()
    try:
        return _read(name, _decompress(raw))
    except RDataError:
        raise
    except (EOFError, lzma.LZMAError, zlib.error, OSError, struct.error) as exc:
        raise RDataError(f"{name} is damaged or incomplete ({exc}).") from exc
    except (IndexError, KeyError, TypeError, ValueError) as exc:
        raise RDataError(f"{name} is not an R data file this reader can read.") from exc


def _read(name: str, data: bytes) -> dict[str, Any]:
    if data[:5] not in (b"RDX2\n", b"RDX3\n"):
        raise RDataError(f"{name} is not an R data (.rda) file.")
    if data[5:7] != b"X\n":
        raise RDataError("Only R data files in XDR (the default) format are read.")
    reader = _Reader(data)
    reader.pos = 7
    version = reader.int32()
    reader.int32()  # The R version that wrote it.
    reader.int32()  # The oldest R version that can read it.
    if version == 3:
        encoding_length = reader.int32()
        reader.pos += encoding_length  # The writer's native encoding name.
    elif version != 2:
        raise RDataError(f"R serialization version {version} is not supported.")
    top = reader.item()
    if not isinstance(top, _Pairlist):
        raise RDataError("The R data file saves no named objects.")
    return {
        tag: _to_python(value)
        for tag, value in zip(top.tags, top.values)
        if tag is not None
    }
