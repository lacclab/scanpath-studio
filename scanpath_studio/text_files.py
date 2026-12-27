"""How a text table is written: its encoding, what separates its columns and
whether its first row names them.

The readers in :mod:`data` work these out for an ordinary export. A file they
cannot read as it is (columns separated by spaces, no row of column names, an
encoding to be named) is rewritten here as one they can, UTF-8 text separated
by tabs under a row of names (:func:`standard_source`), and read like any other.

A person states what cannot be worked out as settings of the table's column
mapping (`data_fields.ENCODING_KEY`, `DELIMITER_KEY`, `HEADER_KEY`), read back
as a :class:`TextFormat`, so a saved dataset, a setup file, Share → Code and
``api.load_scanpath_data`` read the file alike.
"""

from __future__ import annotations

import codecs
import csv
import io
import os
import re
import zipfile
from collections.abc import Iterable, Mapping, Sequence
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, NamedTuple, cast

from .data_fields import DELIMITER_KEY, ENCODING_KEY, HEADER_KEY

if TYPE_CHECKING:
    from typing import TypeAlias

    #: A table to read, as `data._TableSource` describes one.
    _Source: TypeAlias = Any

#: The separators offered, each with its name on the import screen. A space
#: stands for any run of spaces, as R's ``write.table`` and aligned files use.
DELIMITERS: Mapping[str, str] = MappingProxyType(
    {
        ",": "Comma",
        "\t": "Tab",
        ";": "Semicolon",
        "|": "Vertical bar",
        " ": "Spaces",
    }
)
#: A separator by a name a shell or a hand-written mapping can spell.
_DELIMITER_NAMES = {
    "comma": ",",
    "tab": "\t",
    "\\t": "\t",
    "semicolon": ";",
    "pipe": "|",
    "bar": "|",
    "space": " ",
    "spaces": " ",
    "whitespace": " ",
}
#: The encodings offered, each with its name on the import screen. Python can
#: read more; any it knows can be named in a mapping.
ENCODINGS: Mapping[str, str] = MappingProxyType(
    {
        "utf-8": "UTF-8",
        "cp1252": "Western European (Windows-1252)",
        "cp1250": "Central European (Windows-1250)",
        "cp1251": "Cyrillic (Windows-1251)",
        "cp1253": "Greek (Windows-1253)",
        "cp1254": "Turkish (Windows-1254)",
        "cp1255": "Hebrew (Windows-1255)",
        "cp1256": "Arabic (Windows-1256)",
        "gb18030": "Chinese, simplified (GB18030)",
        "big5": "Chinese, traditional (Big5)",
        "shift_jis": "Japanese (Shift JIS)",
        "euc_kr": "Korean (EUC-KR)",
        "cp437": "DOS, US (437)",
        "cp850": "DOS, Western European (850)",
        "mac_roman": "Mac, Western European (Roman)",
        "utf-16": "UTF-16",
    }
)
#: What a file that names no encoding is tried as, in order. The last decodes
#: any byte, so it always ends the search.
FALLBACK_ENCODINGS = ("utf-8", "cp1252", "latin-1")

#: File names that hold delimited text.
TEXT_SUFFIXES = (".tsv", ".tab", ".csv", ".txt", ".dat")
#: File names that hold a workbook, or text a program saved under its name.
_WORKBOOK_SUFFIXES = (".xls", ".xlsx")
_BINARY_STARTS = (b"PK\x03\x04", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")
#: Byte-order marks, longest first (UTF-32 LE's begins with UTF-16 LE's).
_MARKS = (
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)
#: How much of a file is looked at to tell how it is written.
_HEAD_BYTES = 64 * 1024
#: The lines a guess is made from.
_LOOK_LINES = 50
#: The names a file without a row of names gets: ``column_1``, ``column_2`` ….
COLUMN_STEM = "column_"

_QUOTED = re.compile(r'"[^"]*"')
_LINE_MARGIN = re.compile(r"(?m)^[ \t]+|[ \t]+$")
_LINE_ENDS = re.compile(r"\r\n?")


class _Separator:
    """One separator, as the lines it divides are matched."""

    def __init__(self, sep: str) -> None:
        self.spaces = sep == " "
        between = r"[ \t]+" if self.spaces else re.escape(sep)
        within = r"[^ \t{}]*" if self.spaces else f"[^{re.escape(sep)}{{}}]*"
        self.pattern = re.compile(between)
        #: A cell in quotes, a quote inside it doubled or, as R writes one,
        #: after a backslash. A quote ends the cell only before a separator.
        self.quoted = re.compile(rf'"((?:\\"|""|[^"])*)"(?={between}|\Z)')
        self.plain = re.compile(within.format(""))
        cell = rf'(?:"[^"\\]*"|{within.format(chr(34))})'
        #: A line whose every quote opens or closes a cell and nothing else.
        self.simple = re.compile(f"{cell}(?:{between}{cell})*")

    def cells(self, line: str) -> list[str]:
        """A line's cells, one that holds a quote written so that it reads as
        that text."""
        cells: list[str] = []
        at = 0
        while True:
            if match := self.quoted.match(line, at):
                text = _INNER_QUOTE.sub('"', match[1])
            else:
                match = cast("re.Match[str]", self.plain.match(line, at))
                text = match[0]
            quote = '"' in match[0]
            cells.append('"' + text.replace('"', '""') + '"' if quote else text)
            if not (gap := self.pattern.match(line, match.end())):
                return cells
            at = gap.end()


_SPACES = _Separator(" ")
_INNER_QUOTE = re.compile(r'\\"|""')


class TextFormat(NamedTuple):
    """How a text table is written, as far as a person has said."""

    #: A Python codec name; ``None`` works it out.
    encoding: str | None = None
    #: The separator, ``" "`` for any run of spaces; ``None`` works it out.
    delimiter: str | None = None
    #: Whether the first row holds the column names.
    header: bool = True

    @property
    def automatic(self) -> bool:
        """Whether everything is worked out from the file."""
        return self == AUTOMATIC


AUTOMATIC = TextFormat()


def _encoding(value: object) -> str | None:
    """The codec ``value`` names, or ``None`` when it names none."""
    if value is None or value == "":
        return None
    try:
        name = codecs.lookup(str(value).strip()).name
        "".encode(name)
    except (LookupError, UnicodeError):
        raise ValueError(
            f"{ENCODING_KEY!r} is {value!r}, which is no text encoding Python knows; "
            "use a name such as 'utf-8', 'cp1252' or 'cp1255'"
        ) from None
    return next((k for k in ENCODINGS if codecs.lookup(k).name == name), name)


def _delimiter(value: object) -> str | None:
    """The separator ``value`` names or is."""
    if value is None or value == "":
        return None
    text = str(value)
    known = _DELIMITER_NAMES.get(text.strip().lower(), text)
    if known.strip() == "" and "\t" not in known:
        return " "
    if len(known) == 1 and known not in "\"'\r\n" and not known.isalnum():
        return known
    raise ValueError(
        f"{DELIMITER_KEY!r} is {value!r}; it is the one character between two "
        "columns, or one of comma, tab, semicolon, pipe and space"
    )


def text_format(schema: Mapping[str, Any] | None) -> TextFormat:
    """The format ``schema``'s settings state. Raises ``ValueError`` for one
    that cannot be read."""
    schema = schema or {}
    header = schema.get(HEADER_KEY)
    if header is not None and not isinstance(header, bool):
        raise ValueError(
            f"{HEADER_KEY!r} is {header!r}; it is true when the first row holds the "
            "column names, false when it holds data"
        )
    return TextFormat(
        _encoding(schema.get(ENCODING_KEY)),
        _delimiter(schema.get(DELIMITER_KEY)),
        header is not False,
    )


def format_settings(form: TextFormat) -> dict[str, Any]:
    """``form`` as mapping settings: only what a person stated."""
    settings: dict[str, Any] = {}
    if form.encoding:
        settings[ENCODING_KEY] = form.encoding
    if form.delimiter:
        settings[DELIMITER_KEY] = form.delimiter
    if not form.header:
        settings[HEADER_KEY] = False
    return settings


def format_problems(schema: Mapping[str, Any] | None) -> list[tuple[str, str]]:
    """``(setting key, message)`` for each format setting that cannot be read."""
    problems = []
    for key in (ENCODING_KEY, DELIMITER_KEY, HEADER_KEY):
        try:
            text_format({key: (schema or {}).get(key)})
        except ValueError as exc:
            problems.append((key, str(exc)))
    return problems


def encoding_label(encoding: str) -> str:
    """An encoding as the import screen names it."""
    return ENCODINGS.get(encoding, encoding.replace("latin-1", "Latin-1"))


class StandardText(io.BytesIO):
    """A text table rewritten as UTF-8, tab-separated under a row of names,
    carrying the file's name for the readers."""

    def __init__(self, data: bytes, name: str, *, lines_above: int = 0) -> None:
        super().__init__(data)
        self.name = name
        #: The lines of the file above the first one here, or -1 for a row of
        #: names the file lacks, so a line number a read reports is the file's.
        self.preamble_lines = lines_above
        #: What the read should say about how the file was read.
        self.read_notes: list[str] = []


def standard_source(
    source: _Source, form: TextFormat, *, limit: int | None = None
) -> _Source:
    """``source``, or, for a text table the readers would misread as it is, the
    same table rewritten as they read one (:class:`StandardText`).

    That is one whose ``form`` states something the file alone would not give,
    or whose columns are separated by spaces. A zip is rewritten when one of
    its text members needs it. With ``limit``, about that many bytes of each
    text are rewritten: enough for its names and first rows."""
    name = str(getattr(source, "name", source))
    lower = name.lower()
    if not _rereadable(source):
        return source
    if lower.endswith(".zip"):
        return _standard_zip(source, name, form, limit)
    if not lower.endswith((*TEXT_SUFFIXES, *_WORKBOOK_SUFFIXES)):
        return source
    head = _read(source, _HEAD_BYTES)
    if head.startswith(_BINARY_STARTS) or not _needs_rewriting(head, lower, form):
        return source
    data = (
        head if limit is not None and len(head) < _HEAD_BYTES else _read(source, limit)
    )
    return _rewritten(data, name, form, cut=limit is not None and len(data) == limit)


def _rereadable(source: _Source) -> bool:
    if isinstance(source, (str, os.PathLike)):
        return os.path.isfile(source)
    seekable = getattr(source, "seekable", None)
    try:
        return bool(callable(seekable) and seekable())
    except (OSError, ValueError):
        return False


def _read(source: _Source, size: int | None) -> bytes:
    """The first ``size`` bytes of ``source``, or all of it, left rewound."""
    if isinstance(source, (str, os.PathLike)):
        with open(source, "rb") as handle:
            return handle.read(-1 if size is None else size)
    source.seek(0)
    data = source.read(-1 if size is None else size)
    source.seek(0)
    return data if isinstance(data, bytes) else str(data).encode()


def _marked_encoding(data: bytes) -> str | None:
    """The encoding a byte-order mark at the start of ``data`` declares."""
    return next((codec for mark, codec in _MARKS if data.startswith(mark)), None)


def _lines(text: str) -> list[str]:
    """The first lines of ``text`` that hold anything, for telling how it is
    written."""
    lines = text.split("\n", _LOOK_LINES)[:_LOOK_LINES]
    return [line for line in lines if line.strip()]


def _needs_rewriting(head: bytes, name: str, form: TextFormat) -> bool:
    # NUL bytes mark a file that is not text, unless its encoding writes them.
    wide = _marked_encoding(head) or form.encoding
    if not head or (not wide and b"\x00" in head[:8192]):
        return False
    # The readers try UTF-8 first themselves.
    if (form.encoding or "utf-8") != "utf-8" or not form.header:
        return True
    text, _guessed = _decoded(head, name, form, cut=len(head) >= _HEAD_BYTES)
    lines = _lines(text)
    if form.delimiter is None:
        return _spaced(lines)
    return bool(lines) and form.delimiter != _header_separator(lines[0], name)


def _header_separator(line: str, name: str) -> str:
    """The separator the readers take from a header ``line``."""
    from .data import header_delimiter

    return header_delimiter(line.encode("utf-8"), name)


def _space_cells(line: str) -> list[str]:
    """A line's cells between runs of spaces, a quoted one kept whole."""
    return _SPACES.cells(line.strip(" \t"))


def _spaced(lines: Sequence[str]) -> bool:
    """Whether a table's columns are separated by spaces: no other separator
    in its first line, and as many cells in every row as in it, or one more
    in each (R's row names, which its header leaves out)."""
    if len(lines) < 2:
        return False
    first = _QUOTED.sub("", lines[0])
    if any(sep in first for sep in DELIMITERS if sep != " "):
        return False
    names = len(_space_cells(lines[0]))
    widths = {len(_space_cells(line)) for line in lines[1:]}
    return names > 1 and widths in ({names}, {names + 1})


def _row_separator(lines: Sequence[str], name: str) -> str:
    """The separator of a table without a row of names: the one found equally
    often in every row (decimal commas are not), else what the file's name
    implies."""
    plain = [_QUOTED.sub("", line) for line in lines]
    for sep in ("\t", ";", "|", ","):
        counts = {line.count(sep) for line in plain}
        if len(counts) == 1 and counts != {0}:
            return sep
    if (
        len({len(_space_cells(line)) for line in lines}) == 1
        and " " in lines[0].strip()
    ):
        return " "
    return _header_separator(lines[0], name) if lines else ","


def _decoded(
    data: bytes, name: str, form: TextFormat, *, cut: bool
) -> tuple[str, str | None]:
    """``data`` as text, its lines ended by ``\\n`` alone, and the encoding
    guessed when it is not UTF-8 and none was stated. ``cut`` data stops
    anywhere, so its last, partial line is left out."""
    guessed = None
    stated = _marked_encoding(data) or form.encoding
    if stated:
        try:
            text = data.decode(stated, "ignore" if cut else "strict")
        except UnicodeDecodeError as exc:
            raise _wrong_encoding(name, stated, data, exc) from exc
    else:
        if cut and b"\n" in data:
            data = data[: data.rindex(b"\n") + 1]
        text, encoding = _guessed_text(data)
        guessed = None if encoding == "utf-8" else encoding
    text = text.removeprefix("\ufeff")
    if "\r" in text:
        text = _LINE_ENDS.sub("\n", text)
    if cut and "\n" in text:
        text = text[: text.rindex("\n") + 1]
    return text, guessed


def _guessed_text(data: bytes) -> tuple[str, str]:
    """``data`` decoded in the first of :data:`FALLBACK_ENCODINGS` that reads
    it, and that encoding."""
    *tried, last = FALLBACK_ENCODINGS
    for encoding in tried:
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    return data.decode(last), last


def _wrong_encoding(
    name: str, encoding: str, data: bytes, exc: UnicodeDecodeError
) -> Exception:
    """The refusal of a file whose bytes are not in the encoding stated."""
    from .data import TableReadError

    line = data.count(b"\n", 0, exc.start) + 1
    return TableReadError(
        name,
        f"isn't written in {encoding_label(encoding)}: line {line} can't be read in it",
        "Choose another encoding.",
        str(exc),
    )


def guessed_encoding_note(encoding: str) -> str:
    """What a read says when it had to guess the encoding."""
    return (
        f"The text isn't UTF-8, so it was read as {encoding_label(encoding)}. "
        "If letters look wrong, set the file's text encoding or save it as UTF-8."
    )


def _rewritten(data: bytes, name: str, form: TextFormat, *, cut: bool) -> StandardText:
    """The table in ``data`` as :class:`StandardText`."""
    lower = name.lower()
    text, guessed = _decoded(data, name, form, cut=cut)
    text, above = _past_comments(text, lower)
    looked = _lines(text)
    sep = _separator(looked, lower, form)
    # Quoted names leave the separator the only one outside quotes in the first
    # line, which is where the readers take it from.
    out = sep if _header_separator(_name_line(["a", "b"], sep), lower) == sep else "\t"
    if out != sep:
        text = _with_tabs(text, _SPACES if sep == " " else _Separator(sep))
    if form.header:
        names, text = _names_and_rest(text, out)
    else:
        names = _made_names(text, out)
        above -= 1
    table = StandardText(
        (_name_line(names, out) + text).encode("utf-8"), name, lines_above=above
    )
    if guessed:
        table.read_notes.append(guessed_encoding_note(guessed))
    return table


def _separator(lines: Sequence[str], name: str, form: TextFormat) -> str:
    """The separator stated, or the one the first ``lines`` show."""
    if form.delimiter:
        return form.delimiter
    if not form.header:
        return _row_separator(lines, name)
    if _spaced(lines):
        return " "
    return _header_separator(lines[0], name) if lines else ","


def _past_comments(text: str, name: str) -> tuple[str, int]:
    """``text`` from its header on, and how many ``#`` lines some exports write
    above it. Not a table whose own header starts with ``#``: the rows after
    that hold as many separators as it does."""
    if not text.startswith("#"):
        return text, 0
    lines = text.split("\n", _LOOK_LINES)
    count = next((i for i, line in enumerate(lines) if not line.startswith("#")), 0)
    if not count:
        return text, 0
    sep = _header_separator(lines[count], name)
    cells = lines[count].count(sep)
    if not cells or any(2 * line.count(sep) >= cells for line in lines[:count]):
        return text, 0
    return "\n".join(lines[count:]), count


def _with_tabs(text: str, separator: _Separator) -> str:
    """``text`` with a tab for each ``separator`` outside quotes, and none at
    the ends of its lines where runs of spaces separate."""
    if not separator.spaces:
        text = text.replace("\t", " ")
    elif text != text.strip(" \t") or any(
        margin in text for margin in ("\n ", "\n\t", " \n", "\t\n")
    ):
        text = _LINE_MARGIN.sub("", text)
    if '"' not in text:
        return _tabs_for(separator, text)
    # Once every line is a simple one each second piece between quotes is
    # inside a pair, which replaces a whole file's separators at a time.
    pieces = _simple_lines(text, separator).split('"')
    outside = "\x00".join(pieces[::2])
    pieces[::2] = _tabs_for(separator, outside).split("\x00")
    return '"'.join(pieces)


def _tabs_for(separator: _Separator, text: str) -> str:
    # Single spaces, the usual case, are far quicker replaced than matched.
    if separator.spaces and "  " not in text and "\t" not in text:
        return text.replace(" ", "\t")
    return separator.pattern.sub("\t", text)


def _simple_lines(text: str, separator: _Separator) -> str:
    """``text`` with the cells of each line that uses quotes in another way
    than around a cell written out again (:meth:`_Separator.cells`)."""
    lines = text.split("\n")
    out: list[str] = []
    width = len(separator.cells(lines[0]))
    at = 0
    while at < len(lines):
        line = lines[at]
        at += 1
        if '"' in line and not separator.simple.fullmatch(line):
            taken = _lines_of_record(lines, at - 1, separator, width)
            line = "\n".join(lines[at - 1 : at - 1 + taken])
            at += taken - 1
            line = "\t".join(separator.cells(line))
        out.append(line)
    return "\n".join(out)


def _lines_of_record(
    lines: list[str], at: int, separator: _Separator, width: int
) -> int:
    """How many lines the record that starts at ``lines[at]`` takes: more than
    one where a cell in quotes holds line breaks. A line that is a whole record
    by itself, and is followed by another, has a stray quote instead; so has any
    line of a file separated by spaces, where a lone quote is a word."""
    if separator.spaces:
        return 1
    both = lines[at : at + 2]
    if all(len(separator.cells(line)) == width for line in both if line):
        return 1
    for taken in range(2, _LOOK_LINES):
        record = "\n".join(lines[at : at + taken])
        if record.count('"') % 2 == 0 and len(separator.cells(record)) == width:
            return taken
    return 1


def _names_and_rest(text: str, sep: str) -> tuple[list[str], str]:
    """The column names in a table's first record, and the text after it."""
    lines = io.StringIO(text.lstrip("\n"))
    try:
        return next(csv.reader(lines, delimiter=sep), []), lines.read()
    except csv.Error:  # a quote never closed: the readers refuse the table
        return [], text


def _made_names(text: str, sep: str) -> list[str]:
    """Names for a table without any: ``column_1`` … for as many columns as
    the widest of its first rows holds. A separator that ends every line adds
    none."""
    try:
        width = max(map(len, csv.reader(_lines(text), delimiter=sep)), default=0)
    except csv.Error:
        width = 0
    names = [f"{COLUMN_STEM}{i}" for i in range(1, width + 1)]
    ended = f"{text}\n".count(f"{sep}\n")
    if width > 1 and ended >= text.count("\n") + (not text.endswith("\n")):
        names[-1] = ""
    return names


def _name_line(names: Iterable[str], sep: str) -> str:
    """A header line with every name quoted, whatever it holds."""
    cells = ('"' + name.replace('"', '""') + '"' if name else "" for name in names)
    return sep.join(cells) + "\n"


def _standard_zip(
    source: _Source, name: str, form: TextFormat, limit: int | None
) -> _Source:
    """:func:`standard_source` for a zip: the archive itself, or one in memory
    with its text members rewritten. ``source`` too when it cannot be opened
    as a zip, or holds more than the readers take, for them to refuse."""
    from .data import read_zip_text, zip_table_members

    if not isinstance(source, (str, os.PathLike)):
        source.seek(0)
    try:
        with zipfile.ZipFile(source) as zf:
            members = zip_table_members(zf)
            text = [i for i in members if i.filename.lower().endswith(TEXT_SUFFIXES)]
            if not any(
                _needs_rewriting(
                    read_zip_text(zf, i, _HEAD_BYTES), i.filename.lower(), form
                )
                for i in text
            ):
                return source
            out = io.BytesIO()
            notes: list[str] = []
            unpacked = 0
            with zipfile.ZipFile(out, "w") as rewritten:
                for info in members:
                    whole = info not in text
                    data = read_zip_text(
                        zf, info, None if whole else limit, unpacked=unpacked
                    )
                    unpacked += len(data)
                    if whole:
                        rewritten.writestr(info.filename, data)
                        continue
                    cut = limit is not None and len(data) == limit
                    table = _rewritten(data, info.filename, form, cut=cut)
                    rewritten.writestr(info.filename, table.getvalue())
                    notes += [f"{info.filename}: {n}" for n in table.read_notes]
    except (zipfile.BadZipFile, OSError):
        return source
    finally:
        if not isinstance(source, (str, os.PathLike)):
            source.seek(0)
    archive = StandardText(out.getvalue(), name)
    archive.read_notes = notes
    return archive


def looks_like_data(columns: Sequence[object]) -> bool:
    """Whether a table's column names are really its first row of data: two or
    more of them, and at least half, are numbers."""
    numbers = 0
    for column in columns:
        # pandas numbers a repeated name: `512`, `512.1`.
        try:
            float(str(column).strip())
        except ValueError:
            continue
        numbers += 1
    return numbers >= 2 and 2 * numbers >= len(columns)


def holds_text(name: str) -> bool:
    """Whether a file of this name can hold a text table, itself or in a zip."""
    return name.lower().endswith((*TEXT_SUFFIXES, ".zip"))


def detected_delimiter(source: _Source, form: TextFormat) -> str | None:
    """The separator a read of ``source`` takes, or ``None`` for a file that
    is not text or is not one table (a zip)."""
    name = str(getattr(source, "name", source)).lower()
    if not _rereadable(source) or not name.endswith(TEXT_SUFFIXES):
        return None
    if form.delimiter:
        return form.delimiter
    head = _read(source, _HEAD_BYTES)
    text, _guessed = _decoded(head, name, form, cut=len(head) >= _HEAD_BYTES)
    lines = _lines(_past_comments(text, name)[0])
    return _separator(lines, name, form) if lines else None
