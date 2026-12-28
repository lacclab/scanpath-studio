"""R data files written item by item, the way R's ``serialize.c`` writes
them: XDR integers, a flags word per item, pairlists for attributes, and the
compact forms R 3.5+ uses for a data frame's row names. No R runs in CI, so
the tests of `scanpath_studio.dataio.rda` build their files with this.
"""

from __future__ import annotations

import gzip
import struct

import numpy as np

NA_INT = -(2**31)
NA_REAL = struct.unpack(">d", bytes.fromhex("7ff00000000007a2"))[0]

LISTSXP, SYMSXP, CHARSXP, LGLSXP, INTSXP, REALSXP, STRSXP, VECSXP = (
    2,
    1,
    9,
    10,
    13,
    14,
    16,
    19,
)
ALTREP_SXP, NILVALUE, REFSXP = 238, 254, 255
IS_OBJECT, HAS_ATTR, HAS_TAG = 1 << 8, 1 << 9, 1 << 10
UTF8, LATIN1 = 1 << 3, 1 << 2


class Writer:
    """Just enough of R's serializer to write a data frame."""

    def __init__(self) -> None:
        self.out = bytearray()
        # R writes a symbol once; each later use is a reference to it.
        self.symbols: dict[str, int] = {}

    def int(self, value: int) -> None:
        self.out += struct.pack(">i", value)

    def flags(self, kind: int, *, attr=False, tag=False, obj=False, levels=0):
        self.int(
            kind
            | (IS_OBJECT if obj else 0)
            | (HAS_ATTR if attr else 0)
            | (HAS_TAG if tag else 0)
            | (levels << 12)
        )

    def chars(self, text: str | None, *, latin1: bool = False) -> None:
        if text is None:
            self.flags(CHARSXP)
            self.int(-1)
            return
        raw = text.encode("latin-1" if latin1 else "utf-8")
        self.flags(CHARSXP, levels=LATIN1 if latin1 else UTF8)
        self.int(len(raw))
        self.out += raw

    def symbol(self, name: str) -> None:
        if name in self.symbols:
            self.int(REFSXP | (self.symbols[name] << 8))
            return
        self.flags(SYMSXP)
        self.chars(name)
        self.symbols[name] = len(self.symbols) + 1

    def strings(self, values, *, attrs=None, latin1=False) -> None:
        self.flags(STRSXP, attr=bool(attrs))
        self.int(len(values))
        for value in values:
            self.chars(value, latin1=latin1)
        if attrs:
            self.attributes(attrs)

    def ints(self, values, *, kind=INTSXP, attrs=None, obj=False) -> None:
        self.flags(kind, attr=bool(attrs), obj=obj)
        self.int(len(values))
        self.out += np.asarray(values, dtype=">i4").tobytes()
        if attrs:
            self.attributes(attrs)

    def reals(self, values) -> None:
        self.flags(REALSXP)
        self.int(len(values))
        self.out += np.asarray(values, dtype=">f8").tobytes()

    def attributes(self, attrs: dict) -> None:
        """A pairlist of ``name -> writer`` cells."""
        for name, write in attrs.items():
            self.flags(LISTSXP, tag=True)
            self.symbol(name)
            write(self)
        self.int(NILVALUE)

    def altrep(self, class_name: str, kind: int, state) -> None:
        """An ALTREP vector: its class, then ``state`` (a writer), then no
        attributes."""
        self.flags(ALTREP_SXP)
        # info: pairlist(class symbol, package symbol, type)
        self.flags(LISTSXP)
        self.symbol(class_name)
        self.flags(LISTSXP)
        self.symbol("base")
        self.flags(LISTSXP)
        self.ints([kind])
        self.int(NILVALUE)
        state(self)
        self.int(NILVALUE)

    def compact_rows(self, n: int) -> None:
        """Row names 1..n as R 3.5+ saves them: ALTREP compact_intseq."""
        # state: length, start, step
        self.altrep("compact_intseq", INTSXP, lambda w: w.reals([float(n), 1.0, 1.0]))

    def wrapped_reals(self, values) -> None:
        """A double vector behind R's ``wrap_real``: list(vector, metadata)."""

        def state(w: Writer) -> None:
            w.flags(VECSXP)
            w.int(2)
            w.reals(values)
            w.ints([0, 0])

        self.altrep("wrap_real", REALSXP, state)

    def deferred_strings(self, numbers) -> None:
        """Numbers R will print as strings when asked (``deferred_string``):
        the state is a pairlist of the numbers and their print settings."""

        def state(w: Writer) -> None:
            w.flags(LISTSXP)
            w.ints(numbers)
            w.flags(LISTSXP)
            w.ints([0])
            w.int(NILVALUE)

        self.altrep("deferred_string", STRSXP, state)

    def data_frame(self, columns: dict, *, rows: str = "short") -> None:
        n = len(next(iter(columns.values()))[1]) if columns else 0
        self.flags(VECSXP, attr=True, obj=True)
        self.int(len(columns))
        for write, _ in columns.values():
            write(self)

        def row_names(w: Writer) -> None:
            if rows == "altrep":
                w.compact_rows(n)
            else:
                w.ints([NA_INT, -n])

        self.attributes(
            {
                "names": lambda w: w.strings(list(columns)),
                "class": lambda w: w.strings(["data.frame"]),
                "row.names": row_names,
            }
        )

    def file(self, objects: dict, *, version: int = 3) -> bytes:
        body = Writer()
        body.out += b"RDX%d\nX\n" % version
        body.int(version)
        body.int(0x040300)  # written by R 4.3.0
        body.int(0x030500)  # readable from R 3.5.0
        if version == 3:
            body.int(5)
            body.out += b"UTF-8"
        for name, write in objects.items():
            body.flags(LISTSXP, tag=True)
            body.symbol(name)
            write(body)
        body.int(NILVALUE)
        return bytes(body.out)


def int_col(values):
    return (lambda w: w.ints(values), values)


def real_col(values):
    return (lambda w: w.reals(values), values)


def str_col(values, *, latin1=False):
    return (lambda w: w.strings(values, latin1=latin1), values)


def lgl_col(values):
    return (lambda w: w.ints(values, kind=LGLSXP), values)


def factor_col(codes, levels):
    attrs = {
        "levels": lambda w: w.strings(levels),
        "class": lambda w: w.strings(["factor"]),
    }
    return (lambda w: w.ints(codes, attrs=attrs, obj=True), codes)


def save(tmp_path, objects, *, compress=gzip.compress, version=3, name="x.rda"):
    path = tmp_path / name
    path.write_bytes(compress(Writer().file(objects, version=version)))
    return path


def frame_file(tmp_path, columns, **kwargs):
    return save(tmp_path, {"df": lambda w: w.data_frame(columns, **kwargs)})
