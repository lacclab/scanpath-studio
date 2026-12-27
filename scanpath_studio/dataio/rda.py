"""Read the data frames in an R ``.rda`` / ``.RData`` or ``.rds`` file.

Some public corpora (MECO, for one) publish their reports only as R data
files. The Python readers for them are either slow (``rdata`` takes minutes on
a 30 MB file) or under the AGPL (``pyreadr``), whose terms for software used
over a network would then reach the hosted app too, so this module reads the
format itself. It covers what a saved data frame holds: logical, integer,
double and character vectors, factors, lists and pairlists, symbols and
references, and the compact ALTREP sequences R writes for row names. What else
a workspace holds (functions, environments, the pointers data.table and readr
hang on a table) is read past. Anything else raises :class:`RDataError` rather
than guessing.

The format is R's own serialization (``serialize.c`` in R's sources): a
compressed stream, which in an ``.rda`` file starts ``RDX2`` / ``RDX3``, then
XDR (big-endian) items, each a flags word that gives its type, whether
attributes and a tag follow, and the payload. An ``.rda`` file holds named
objects, an ``.rds`` file one object without a name.

A file may come from anyone, so every length it declares is held to the bytes
that are there before memory is set aside for it, and what the compact forms are
written out to counts against a limit.
"""

from __future__ import annotations

import bz2
import contextlib
import gzip
import io
import lzma
import math
import os
import struct
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any, ClassVar, Literal, NamedTuple, TypeAlias, cast

import numpy as np
import pandas as pd

__all__ = ["SKIPPED_COLUMNS_ATTR", "RData", "RDataError", "read_r_data", "read_rda"]

#: An R data file: its path, or the file itself, open for reading bytes.
RSource: TypeAlias = "str | os.PathLike[str] | IO[bytes]"

#: The `DataFrame.attrs` entry naming the columns a frame was read without,
#: because they hold a list, a matrix or another table rather than one value
#: per row.
SKIPPED_COLUMNS_ATTR = "r_skipped_columns"


class RDataError(ValueError):
    """The file is not an R data file this reader understands."""


# SEXP types (Rinternals.h) and the serialization's pseudo-types (serialize.c).
_NILSXP, _SYMSXP, _LISTSXP, _CLOSXP, _ENVSXP, _PROMSXP, _LANGSXP = 0, 1, 2, 3, 4, 5, 6
_CHARSXP, _LGLSXP, _INTSXP, _REALSXP, _CPLXSXP, _STRSXP = 9, 10, 13, 14, 15, 16
_SPECIALSXP, _BUILTINSXP = 7, 8
_DOTSXP, _VECSXP, _EXPRSXP, _RAWSXP = 17, 19, 20, 24
_BCODESXP, _EXTPTRSXP, _WEAKREFSXP, _S4SXP = 21, 22, 23, 25
_NAMESPACESXP, _PACKAGESXP = 249, 248
_REFSXP, _NILVALUE_SXP = 255, 254
_ALTREP_SXP, _ATTRLISTSXP, _ATTRLANGSXP = 238, 239, 240
_BCREPREF, _BCREPDEF = 243, 244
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

#: How a compiled function's constants start one that is R code.
_SHARED_EXPRESSIONS = {
    _LANGSXP,
    _LISTSXP,
    _ATTRLANGSXP,
    _ATTRLISTSXP,
    _BCREPDEF,
    _BCREPREF,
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
# CHARSXP encoding bits in the flags' "levels" (Defn.h). A string that is not
# ASCII and has neither is in the encoding of the computer that wrote it.
_LATIN1_MASK, _UTF8_MASK = 1 << 2, 1 << 3
#: What R means by Latin-1 on Windows, and what a string in an unnamed encoding
#: is read as. A few bytes stand for nothing in it.
_WESTERN = "cp1252"
_NA_INT = -(2**31)
_INT = struct.Struct(">i")
_INT_PAIR = struct.Struct(">ii")
#: The fewest bytes one element of a vector takes in the file: a character
#: vector's string has its flags and its length, a list's item its flags.
_STRING_BYTES, _ITEM_BYTES = 8, 4
#: What the compact forms of one file may be written out to in all, in bytes,
#: when a read sets no limit. No bytes in the file back up their lengths.
_MOST_WRITTEN_OUT = 2**32
#: About what one element of a compact sequence of numbers takes written out,
#: and one of a compact vector of strings.
_NUMBER_BYTES, _TEXT_BYTES = 8, 64
_CHUNK = 1 << 24
_NOT_BINARY = (
    "The R data file was saved as text. In R, save it again without ascii = TRUE."
)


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


def _decompress(raw: bytes, limit: int | None) -> bytes:
    """``raw`` decompressed, refused once it passes ``limit`` bytes."""
    if raw[:2] == b"\x1f\x8b":
        stream: io.BufferedIOBase = gzip.GzipFile(fileobj=io.BytesIO(raw))
    elif raw[:3] == b"BZh":
        stream = bz2.BZ2File(io.BytesIO(raw))
    elif raw[:6] == b"\xfd7zXZ\x00":
        stream = lzma.LZMAFile(io.BytesIO(raw))
    else:
        return raw
    out, size = io.BytesIO(), 0
    while chunk := stream.read(_CHUNK):
        size += out.write(chunk)
        if limit is not None and size > limit:
            raise RDataError(
                f"The R data file unpacks to more than {limit / 1024**3:.3g} GB."
            )
    return out.getvalue()


class _Reader:
    def __init__(self, data: bytes, limit: int | None = None) -> None:
        self.data = data
        self.view = memoryview(data)
        self.pos = 0
        self.refs: list[Any] = []
        # Most strings in a report repeat (a participant id on every row), so
        # each distinct byte string is decoded once.
        self.strings: dict[bytes, str] = {}
        self.latin1_strings: dict[bytes, str] = {}
        #: The writer's own encoding, which a version 3 file names.
        self.native = ""
        #: Was a string read that names no encoding, in a file that names none?
        self.guessed = False
        self.allowance = _MOST_WRITTEN_OUT if limit is None else limit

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
        if n < 0:
            raise RDataError("The R data file is damaged: a length is negative.")
        return n

    def holds(self, n: int, size: int) -> None:
        """Refuse ``n`` elements of ``size`` bytes that the file has not got."""
        if self.pos + size * n > len(self.data):
            raise RDataError("The R data file ends early.")

    def write_out(self, n: float, size: int) -> None:
        """Count ``n`` elements of a compact form against what is allowed."""
        self.allowance -= int(min(max(n, 0), 2**62)) * size
        if self.allowance < 0:
            raise RDataError("The R data file unpacks to too much data.")

    def decoded(self, raw: bytes, levels: int) -> str:
        """A string's text, from its bytes and encoding bits."""
        latin1 = bool(levels & _LATIN1_MASK)
        known = self.latin1_strings if latin1 else self.strings
        text = known.get(raw)
        if text is None:
            text = known[raw] = self._decode(raw, levels, latin1=latin1)
        return text

    def _decode(self, raw: bytes, levels: int, *, latin1: bool) -> str:
        if not latin1:
            with contextlib.suppress(UnicodeDecodeError):
                return raw.decode("utf-8")
            if levels & _UTF8_MASK:
                return raw.decode("utf-8", errors="replace")
            with contextlib.suppress(UnicodeDecodeError, LookupError):
                return raw.decode(self.native or "ascii")
            self.guessed = True
        try:
            return raw.decode(_WESTERN)
        except UnicodeDecodeError:
            return raw.decode("latin-1")

    def array(self, dtype: str, n: int) -> np.ndarray:
        size = np.dtype(dtype).itemsize * n
        self.holds(size, 1)
        out = np.frombuffer(self.data, dtype=dtype, count=n, offset=self.pos)
        self.pos += size
        return out

    def chars(self, levels: int) -> str | None:
        n = self.int32()
        if n == -1:
            return None
        self.holds(n, 1)
        raw = bytes(self.view[self.pos : self.pos + n])
        self.pos += n
        return self.decoded(raw, levels)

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

    # -- objects a data frame's attributes can refer to, read past -----------
    def _environment(self, _flags: int) -> _Symbol:
        placeholder = self._placeholder("environment")
        self.int32()  # Whether it is locked.
        for _part in ("enclosure", "frame", "hash table", "attributes"):
            self.item()
        return placeholder

    def _named_environment(self, _flags: int) -> _Symbol:
        self.int32()  # Always 0.
        for _ in range(self.length()):
            self.item()
        return self._placeholder("namespace")

    def _pointer(self, flags: int) -> _Symbol:
        placeholder = self._placeholder("pointer")
        if flags & 0xFF == _EXTPTRSXP:
            self.item()  # What it protects.
            self.item()  # Its tag.
        if flags & _HAS_ATTR:
            self.item()
        return placeholder

    def _builtin(self, _flags: int) -> _Symbol:
        n = self.length()
        self.holds(n, 1)
        self.pos += n
        return _Symbol("builtin")

    def _s4(self, flags: int) -> _RObject:
        return _RObject(None, self.attributes() if flags & _HAS_ATTR else {})

    def _byte_code(self, flags: int) -> _Symbol:
        self.int32()  # How many expressions the constants share.
        self._compiled()
        if flags & _HAS_ATTR:
            self.item()
        return _Symbol("function")

    def _compiled(self) -> None:
        self.item()  # The instructions.
        for _ in range(self.length()):
            kind = self.int32()
            if kind == _BCODESXP:
                self._compiled()
            elif kind in _SHARED_EXPRESSIONS:
                self._shared_expression(kind)
            else:
                self.item()

    def _shared_expression(self, kind: int) -> None:
        """One of a compiled function's constants that is R code: cells as in
        a pairlist, each of which a later one can refer back to."""
        while kind in _SHARED_EXPRESSIONS:
            if kind == _BCREPREF:
                self.int32()
                return
            if kind == _BCREPDEF:
                self.int32()
                kind = self.int32()
            if kind in (_ATTRLANGSXP, _ATTRLISTSXP):
                self.item()
            self.item()  # The cell's tag.
            self._shared_expression(self.int32())
            kind = self.int32()
        self.item()

    def _placeholder(self, name: str) -> _Symbol:
        """An object with nothing to read a table from, counted among those
        that later items refer back to."""
        symbol = _Symbol(name)
        self.refs.append(symbol)
        return symbol

    _READERS: ClassVar[dict[int, Callable[[_Reader, int], object]]] = {
        _NILVALUE_SXP: _nil,
        _REFSXP: _reference,
        _SYMSXP: _symbol,
        _CHARSXP: _chars,
        _ALTREP_SXP: _altrep,
        _ENVSXP: _environment,
        _NAMESPACESXP: _named_environment,
        _PACKAGESXP: _named_environment,
        _EXTPTRSXP: _pointer,
        _WEAKREFSXP: _pointer,
        _SPECIALSXP: _builtin,
        _BUILTINSXP: _builtin,
        _S4SXP: _s4,
        _BCODESXP: _byte_code,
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
        n = self.length()
        if kind in _ARRAY_TYPES:
            array = self.array(_ARRAY_TYPES[kind], n)
            return _Logical(array) if kind == _LGLSXP else array
        if kind == _STRSXP:
            return self.strings_vector(n)
        if kind in (_VECSXP, _EXPRSXP):
            self.holds(n, _ITEM_BYTES)
            return [self.item() for _ in range(n)]
        raise RDataError(f"Unsupported R object type {kind}.")

    def strings_vector(self, n: int) -> list[str | None]:
        self.holds(n, _STRING_BYTES)
        out: list[str | None] = [None] * n
        data, unpack = self.data, _INT_PAIR.unpack_from
        strings, latin1_strings = self.strings, self.latin1_strings
        pos = self.pos
        for i in range(n):
            flags, size = unpack(data, pos)
            pos += 8
            if (flags & 0xFF) != _CHARSXP:
                raise RDataError("A character vector holds something else.")
            if size == -1:
                continue
            if size < 0:
                raise RDataError("The R data file is damaged: a length is negative.")
            raw = data[pos : pos + size]
            pos += size
            levels = flags >> 12
            known = latin1_strings if levels & _LATIN1_MASK else strings
            out[i] = known.get(raw) or self.decoded(raw, levels)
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
        if name.startswith("compact_"):
            self.write_out(float(np.asarray(state)[0]), _NUMBER_BYTES)
        elif name == "deferred_string":
            self.write_out(_deferred_length(state), _TEXT_BYTES)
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


def _deferred_numbers(state: object) -> np.ndarray:
    # list/pairlist(<the numbers>, <scalar info>).
    if isinstance(state, _Pairlist):
        values = state.values[0]
    elif isinstance(state, list):
        values = state[0]
    else:
        raise RDataError("A compact R string vector holds no numbers.")
    if isinstance(values, _RObject):
        values = values.value
    return np.asarray(values)


def _deferred_length(state: object) -> int:
    return _deferred_numbers(state).size


def _deferred_string(state: object) -> list[str | None]:
    """Numbers as R prints them."""
    numbers = _deferred_numbers(state)
    if numbers.dtype.kind == "i":
        return [None if v == _NA_INT else str(int(v)) for v in numbers]
    return [None if np.isnan(v) else _number_text(float(v)) for v in numbers]


def _number_text(value: float) -> str:
    """A number as R writes it: up to 15 digits, and with an exponent only
    where that is shorter (``1e+05``)."""
    if math.isinf(value):
        return "Inf" if value > 0 else "-Inf"
    mantissa, _, exponent = f"{value:.14e}".partition("e")
    mantissa = mantissa.rstrip("0").rstrip(".")
    digits = len(mantissa.lstrip("-").replace(".", ""))
    plain = f"{value:.{max(digits - 1 - int(exponent), 0)}f}"
    short = f"{mantissa}e{exponent}"
    return plain if len(plain) <= len(short) else short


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


def _one_value_a_row(obj: object, n_rows: int) -> bool:
    """Is a data frame's column a plain one, not a list, a matrix or a table?"""
    value = _bare(obj)
    if isinstance(value, _Logical):
        value = value.codes
    if isinstance(value, list):
        text = all(v is None or isinstance(v, str) for v in value)
        return text and len(value) == n_rows
    if not isinstance(value, np.ndarray) or value.dtype.kind == "c":
        return False
    return len(value) == n_rows


def _factor(codes: object, levels: list[Any]) -> object:
    """A factor's labels. An ``NA`` among its levels (R's ``addNA``) is a missing
    value like any other."""
    at = np.asarray(codes).astype(np.int64) - 1
    at[at < 0] = -1  # NA_integer_ - 1 is far below zero.
    named = [level for level in levels if level is not None]
    if len(named) < len(levels):
        # Where each level is among the named ones; the last entry is -1's own.
        places = np.cumsum([level is not None for level in levels]) - 1
        places[[level is None for level in levels]] = -1
        at = np.append(places, -1)[at]
    return pd.Categorical.from_codes(at, categories=pd.Index(named, dtype="str"))


def _column(obj: object) -> object:
    """One data-frame column as an array pandas takes."""
    value = _bare(obj)
    classes = _class_of(obj)
    if isinstance(obj, _RObject) and "factor" in classes:
        levels = _bare(obj.attributes.get("levels"))
        return _factor(value, levels if isinstance(levels, list) else [])
    if isinstance(value, list):
        if all(v is None or isinstance(v, str) for v in value):
            return pd.array(value, dtype="str")
        return pd.Series(value, dtype=object)
    zone = _bare(obj.attributes.get("tzone")) if isinstance(obj, _RObject) else None
    named = zone[0] if isinstance(zone, list) and zone else None
    return _numbers(value, classes, str(named or ""))


#: What R counts from 1970 in, for each of its date classes.
_DATE_UNITS: dict[str, Literal["D", "s"]] = {"Date": "D", "POSIXct": "s"}


def _numbers(value: object, classes: list[str], zone: str) -> object:
    """A column of numbers, as what its R class says they stand for: a time as
    the clock of its time ``zone`` showed it."""
    if "integer64" in classes:  # bit64's integers, stored in a double's bytes.
        bits = np.asarray(value).view(">i8").astype(np.int64)
        return _with_missing(bits, bits == np.iinfo(np.int64).min, "Int64")
    if unit := next((_DATE_UNITS[c] for c in classes if c in _DATE_UNITS), None):
        counts = pd.Series(cast("Any", _numeric_column(value))).astype("Float64")
        times = pd.to_datetime(
            counts.to_numpy(dtype=float, na_value=np.nan), unit=unit, errors="coerce"
        )
        if zone and unit == "s":
            with contextlib.suppress(LookupError, ValueError):  # A zone unknown here.
                times = times.tz_localize("UTC").tz_convert(zone).tz_localize(None)
        return times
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
    values: np.ndarray, missing: np.ndarray, dtype: Literal["boolean", "Int32", "Int64"]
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


def _data_frame(obj: _RObject, columns: list[Any]) -> pd.DataFrame:
    n_rows = _row_count(obj, columns)
    kept: dict[str, Any] = {}
    skipped = []
    for name, column in zip(_names(obj), columns):
        label = str(name)
        repeat = 0
        while label in kept:  # Named as pandas names a repeated CSV column.
            repeat += 1
            label = f"{name}.{repeat}"
        if _one_value_a_row(column, n_rows):
            kept[label] = _column(column)
        else:
            skipped.append(label)
    frame = pd.DataFrame(kept)
    if skipped:
        frame.attrs[SKIPPED_COLUMNS_ATTR] = skipped
    return frame


def _names(obj: object) -> list[Any]:
    names = _bare(obj.attributes.get("names")) if isinstance(obj, _RObject) else None
    return names if isinstance(names, list) else []


def _to_python(obj: object) -> object:
    value = _bare(obj)
    if isinstance(value, list):
        if isinstance(obj, _RObject) and "data.frame" in _class_of(obj):
            return _data_frame(obj, value)
        items = [_to_python(v) for v in value]
        names = _names(obj)
        # A list with names, unless two items would share one.
        if len(set(names)) == len(items) and all(names):
            return dict(zip(names, items))
        return items
    if isinstance(value, _Logical):
        return _column(value)
    return value


class RData(NamedTuple):
    """What an R data file holds."""

    #: A workspace's objects by name, or the one object ``saveRDS`` wrote.
    value: Any
    #: Did ``save`` write it, with a name for each object?
    workspace: bool
    #: Was some text read as Western European for want of a stated encoding?
    guessed_encoding: bool


def read_r_data(source: RSource, *, limit: int | None = None) -> RData:
    """An ``.rda`` / ``.RData`` or ``.rds`` file, told apart by what it holds.

    A data frame comes back as a :class:`pandas.DataFrame`: its integer
    columns as ``int32`` (``Int32`` where any value is ``NA``), doubles as
    ``float64``, character columns as strings, factors as categoricals and
    dates as timestamps. A column without one value per row is left out and
    named in the frame's ``attrs`` (`SKIPPED_COLUMNS_ATTR`). A list comes back
    as a list, or a dict where its items have names, and other vectors as NumPy
    arrays.

    Args:
        source: The file's path, or the file open for reading bytes.
        limit: The most bytes the file may unpack to.

    Raises:
        RDataError: The file is not an R data file, or saves an object this
            reader does not support.
    """
    name = Path(str(getattr(source, "name", source))).name
    if isinstance(source, (str, os.PathLike)):
        raw = Path(source).read_bytes()
    else:
        raw = source.read()
    try:
        return _parsed(name, _decompress(raw, limit), limit)
    except RDataError:
        raise
    except (EOFError, lzma.LZMAError, zlib.error, OSError, struct.error) as exc:
        raise RDataError(f"{name} is damaged or incomplete ({exc}).") from exc
    except MemoryError as exc:
        raise RDataError(f"{name} holds more than fits in memory.") from exc
    except (IndexError, KeyError, TypeError, ValueError, RecursionError) as exc:
        raise RDataError(f"{name} is not an R data file this reader can read.") from exc


def read_rda(source: RSource, *, limit: int | None = None) -> dict[str, Any]:
    """Every object an ``.rda`` file saves, by name (:func:`read_r_data`)."""
    data = read_r_data(source, limit=limit)
    if not data.workspace:
        raise RDataError("The R data file saves one object, without a name.")
    return data.value


def _parsed(name: str, data: bytes, limit: int | None) -> RData:
    workspace = data[:5] in (b"RDX2\n", b"RDX3\n")
    start = 5 if workspace else 0
    if data[:3] == b"RDA" or data[:2] == b"A\n":
        raise RDataError(_NOT_BINARY)
    if data[start : start + 2] != b"X\n":
        raise RDataError(f"{name} is not an R data file.")
    reader = _Reader(data, limit)
    reader.pos = start + 2
    version = reader.int32()
    reader.int32()  # The R version that wrote it.
    reader.int32()  # The oldest R version that can read it.
    if version == 3:
        reader.native = (reader.chars(0) or "").strip()
    elif version != 2:
        raise RDataError(f"R serialization version {version} is not supported.")
    top = reader.item()
    if not workspace:
        return RData(_to_python(top), workspace, reader.guessed)
    objects = {}
    if isinstance(top, _Pairlist):
        objects = {
            tag: _to_python(value)
            for tag, value in zip(top.tags, top.values)
            if tag is not None
        }
    elif top is not None:
        raise RDataError("The R data file saves no named objects.")
    return RData(objects, workspace, reader.guessed)
