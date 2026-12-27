"""The files a stored dataset was added from, and the conversion that makes its
frames from them.

➕ Add dataset and ``api.add_dataset`` keep a copy of each table's files as
uploaded — their names and bytes, and how the add read them — beside the
dataset's normalized frames, under :data:`KEPT_UPLOAD_KEY`. ✏️ Edit dataset's
✅ Save changes reads that copy again as the add read it, under the edited
mapping (:func:`read_kept`), and converts it with :func:`convert`, the
conversion the add ran. A dataset stored without the copy is re-derived from
its normalized frames instead (``data.remap_normalized_frame``).

Nothing that leaves the app reads the copy: exports, Share, Share → Code, setup
files and the share digest read the normalized frames and the mapping.
"""

from __future__ import annotations

import io
import re
import uuid
from collections.abc import Callable, Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from ..shared import progress
from .column_names import ColumnNames
from .data import (
    FIX_OPTIONAL_FIELDS,
    SOURCE_FILE_COLUMN,
    WORD_OPTIONAL_FIELDS,
    Normalized,
    NormalizedPair,
    ReadPlan,
    Rewrite,
    StimulusJoin,
    aggregate_char_boxes,
    assign_derived,
    assign_fingerprint,
    dropped_columns,
    empty_fixations_frame,
    empty_words_frame,
    extract_columns_from_source_file,
    fixation_word_mapping,
    frame_fingerprint,
    harmonize_pair,
    hashable_key,
    identity_text_plan,
    normalize,
    plan_table_read,
    read_table,
    read_table_columns,
    read_tables,
    schema_source_columns,
    source_labels,
    split_named_columns,
    trial_mapping_columns,
)
from .data_fields import TableKind, TableName, column_fields
from .r_files import R_SUFFIXES
from .text_files import AUTOMATIC, TextFormat, text_format

if TYPE_CHECKING:
    from _typeshed import WriteableBuffer

#: The ``_datasets`` entry key the copy is kept under, a :class:`KeptUpload`.
KEPT_UPLOAD_KEY = "kept_upload"

#: One table's mapping: each field to the column, or columns, it is read from.
Schema = dict[str, Any]
#: A dataset's mapping per table (``"words"`` …), ``None`` for a table it lacks.
Schemas = Mapping[str, Schema | None]

#: The ``source_recipe`` step :attr:`KeptUpload.aggregate_char_boxes` names.
AGGREGATE_STEP = "aggregate_char_boxes"

#: *Extract IDs*'s two ways of making columns, as its lines name them.
SPLIT_MODE = "Split on a delimiter"
REGEX_MODE = "Extract with a regex"

_PAIR = (TableKind.WORDS, TableKind.FIXATIONS)

#: Each table's title on the import screen, which a recorded derive line names.
TABLE_TITLES = {
    TableKind.WORDS: "Words table",
    TableKind.FIXATIONS: "Fixations",
    TableKind.RAW_GAZE: "Raw gaze",
}


class DeriveLine(NamedTuple):
    """One applied line of *Extract IDs*: the columns it made from
    ``column``'s text, split on ``delimiter`` or extracted by ``pattern``."""

    mode: str
    column: str = SOURCE_FILE_COLUMN
    delimiter: str | None = None
    pattern: str | None = None
    lower: bool = False


def derive_line(
    frame: pd.DataFrame, line: DeriveLine, existing: Iterable[str]
) -> tuple[pd.DataFrame, list[str]]:
    """``frame`` with the columns ``line`` makes, and their names. A split
    numbers its columns past the names in ``existing``; a regex names them by
    its groups, and a group already a column keeps that column."""
    if frame.empty or line.column not in frame.columns:
        return frame, []
    if line.mode == SPLIT_MODE:
        delimiter = line.delimiter or "_"
        derived, names = split_named_columns(
            frame, line.column, delimiter, set(existing)
        )
        # Named by what made it, so it is not re-hashed each rerun.
        assign_derived(
            derived, "split_source_file", frame, (delimiter, line.column, tuple(names))
        )
        return derived, names
    if not line.pattern:
        return frame, []
    derived = extract_columns_from_source_file(
        frame, line.pattern, column=line.column, lowercase=line.lower
    )
    assign_derived(
        derived,
        "extract_columns_from_source_file",
        frame,
        (line.pattern, line.column, line.lower),
    )
    return derived, [
        c for c in re.compile(line.pattern).groupindex if c in derived.columns
    ]


def recorded_lines(
    lines: Mapping[TableKind, Sequence[DeriveLine]],
) -> list[dict[str, object]]:
    """``lines`` as a dataset's ``source_recipe["derive"]`` records them, the
    import screen's form: one line per table it read, which names it."""
    return [
        {**line._asdict(), "table": TABLE_TITLES[kind]}
        for kind, table_lines in lines.items()
        for line in table_lines
    ]


def derive_columns(
    frame: pd.DataFrame, lines: Sequence[DeriveLine]
) -> tuple[pd.DataFrame, list[str]]:
    """``frame`` with every line's columns, each line reading the ones before
    it; and the columns made that the frame did not have."""
    original = set(frame.columns)
    existing = set(original)
    for line in lines:
        frame, made = derive_line(frame, line, existing)
        existing.update(made)
    return frame, [c for c in frame.columns if c not in original]


@dataclass(frozen=True)
class KeptFile:
    """One uploaded file: its name, as the add named it, and its bytes."""

    name: str
    data: bytes


#: How a kept file's bytes are compressed in memory and in the cache: zstd at
#: its default level packs a CSV report to a fifth of its size or less in a
#: fraction of a second per 100 MB.
_CODEC = pa.Codec("zstd", compression_level=3)


class DamagedCopy(Exception):
    """A kept table's files no longer decode: the recovery cache's file of
    them, or their compressed bytes, is damaged."""


@dataclass(frozen=True)
class PackedFile:
    """A kept file compressed (:func:`pack_files`): its name, its bytes
    compressed, and their size as uploaded."""

    name: str
    data: bytes
    size: int

    def unpacked(self) -> KeptFile:
        """The file as uploaded. Raises :class:`DamagedCopy` when the bytes do
        not decompress."""
        try:
            data = _CODEC.decompress(
                self.data, decompressed_size=self.size, asbytes=True
            )
        except OSError as exc:  # the codec's own error: the bytes are damaged
            raise DamagedCopy(f"{self.name} does not decompress: {exc}") from exc
        return KeptFile(self.name, data)


def pack_files(files: Iterable[KeptFile]) -> tuple[PackedFile, ...]:
    """``files`` compressed, as a copy holds them."""
    return tuple(
        PackedFile(f.name, _CODEC.compress(f.data, asbytes=True), len(f.data))
        for f in files
    )


@dataclass(frozen=True, eq=False)
class KeptTable:
    """One table's files as uploaded, and how the add read them.

    The files are held in memory, compressed (``files``), or, once in the
    recovery cache, read from its file ``path`` only when a read needs them.
    ``token`` names these files: it is drawn once, when they are kept, so a
    table that keeps its token is the same files, and the cache writes them
    once.
    """

    token: str
    #: Every column of the files, in first-seen order.
    columns: tuple[str, ...]
    #: Read like a multi-file upload, each row tagged with its file's name.
    multi: bool
    #: The report a zip's members are read for (``data.zip_member_split``).
    read_kind: TableName | None
    #: The columns kept beyond the mapping (with those normalization reads by
    #: name); ``None`` keeps every recognized optional field and nothing else.
    keep: frozenset[str] | None = None
    #: The applied *Extract IDs* lines that read this table.
    derive: tuple[DeriveLine, ...] = ()
    #: The columns the add read as text, its ids and its word text, whatever
    #: the mapping: read as text again, so the mapping saved untouched reads
    #: the files as the add did.
    as_text: frozenset[str] = frozenset()
    files: tuple[PackedFile, ...] | None = None
    path: Path | None = None

    def packed(self) -> tuple[PackedFile, ...]:
        """The files compressed, read from disk when they are not in memory."""
        if self.files is not None:
            return self.files
        if self.path is None:
            raise ValueError("A kept table holds no files.")
        return load_files(self.path)

    def load(self) -> tuple[KeptFile, ...]:
        """The files as uploaded."""
        return tuple(file.unpacked() for file in self.packed())

    def on_disk(self, path: Path) -> KeptTable:
        """This table with its files read from ``path``, the cache's copy of
        them, rather than held in memory."""
        return replace(self, files=None, path=path)

    def keep_columns(self, schema: Schema) -> set[str] | None:
        """What normalization keeps of this table under ``schema``."""
        if self.keep is None:
            return None
        return {*self.keep, *schema_source_columns(schema)}

    def read_plan(
        self, kind: TableKind, header: Sequence[str], schema: Schema
    ) -> ReadPlan:
        """How to read files with ``header`` for ``schema``: what the mapping,
        the kept columns and the derived columns' sources need — every column,
        for raw gaze — the mapping's ids and those the add read as text
        (:attr:`as_text`) as text, and its word text verbatim."""
        as_text = sorted(self.as_text)
        if kind is TableKind.RAW_GAZE:
            plan = identity_text_plan(header, schema, kind="raw_gaze")
            present = set(header)
            return ReadPlan(
                identity=tuple(
                    dict.fromkeys(
                        [*plan.identity, *(c for c in as_text if c in present)]
                    )
                )
            )
        registry = (
            WORD_OPTIONAL_FIELDS if kind is TableKind.WORDS else FIX_OPTIONAL_FIELDS
        )
        return plan_table_read(
            header,
            schema,
            registry,
            keep_columns={*(self.keep or ()), *(line.column for line in self.derive)},
            identity_columns=as_text,
        )


def read_as_text(plans: Iterable[ReadPlan]) -> frozenset[str]:
    """The columns ``plans`` read as text — ids and word text — as a copy
    records them (:attr:`KeptTable.as_text`)."""
    return frozenset(c for plan in plans for c in (*plan.identity, *plan.verbatim))


def new_token() -> str:
    """A token for files kept now (:attr:`KeptTable.token`)."""
    return uuid.uuid4().hex


@dataclass(frozen=True, eq=False)
class KeptUpload:
    """A dataset's tables as uploaded."""

    tables: Mapping[TableKind, KeptTable]
    #: The words are character rows, merged into one box per word under the
    #: Words mapping before normalization.
    aggregate_char_boxes: bool = False

    def signature(self) -> tuple[bool, tuple[tuple[str, str], ...]]:
        """What tells two copies apart: the files, by their tokens, and the
        aggregation. The same signature is the same copy."""
        return (
            self.aggregate_char_boxes,
            tuple(sorted((str(kind), t.token) for kind, t in self.tables.items())),
        )

    def with_aggregate(self, *, aggregate: bool) -> KeptUpload:
        """This copy with the Words table merged, or not; itself if unchanged."""
        if aggregate == self.aggregate_char_boxes:
            return self
        return replace(self, aggregate_char_boxes=aggregate)

    def with_table(self, kind: TableKind, table: KeptTable) -> KeptUpload:
        """This copy with ``table`` in place of its ``kind`` table."""
        return replace(self, tables={**self.tables, kind: table})

    def missing_files(self) -> bool:
        """Whether a table's files, read from the recovery cache, are no
        longer there."""
        return any(
            table.files is None and (table.path is None or not table.path.is_file())
            for table in self.tables.values()
        )


def kept_upload(entry: Mapping[str, object]) -> KeptUpload | None:
    """The files a stored dataset was added from, if it kept them."""
    kept = entry.get(KEPT_UPLOAD_KEY)
    return kept if isinstance(kept, KeptUpload) else None


def table_record(table: KeptTable) -> dict[str, Any]:
    """How ``table`` reads its files, as JSON — what the recovery cache records
    beside the file it writes them to (:func:`table_from_record`)."""
    return {
        "token": table.token,
        "columns": list(table.columns),
        "multi": table.multi,
        "read_kind": table.read_kind,
        "keep": None if table.keep is None else sorted(table.keep),
        "derive": [line._asdict() for line in table.derive],
        "as_text": sorted(table.as_text),
    }


def table_from_record(record: Mapping[str, Any], path: Path) -> KeptTable:
    """The table :func:`table_record` recorded, its files left at ``path``
    until a read needs them. Raises on a record of any other shape."""
    token = str(record["token"])
    if not re.fullmatch(r"[0-9a-f]+", token):
        raise ValueError(f"Not a kept table's token: {token!r}")
    keep, read_kind = record["keep"], record["read_kind"]
    return KeptTable(
        token=token,
        columns=tuple(map(str, record["columns"])),
        multi=bool(record["multi"]),
        read_kind=None if read_kind is None else TableKind(read_kind),
        keep=None if keep is None else frozenset(map(str, keep)),
        derive=tuple(DeriveLine(**line) for line in record["derive"]),
        # A record without ``as_text`` reads its mapping's ids alone as text.
        as_text=frozenset(map(str, record.get("as_text") or ())),
        path=path,
    )


def save_files(files: Sequence[PackedFile], destination: Path) -> None:
    """Write a table's files, as compressed, in one Parquet file.

    The bytes go in as they are held: one buffer handed to Arrow without a
    copy, and no statistics or dictionary, which would each copy a whole
    file's bytes again."""
    data = files[0].data if len(files) == 1 else b"".join(f.data for f in files)
    offsets = [0]
    for file in files:
        offsets.append(offsets[-1] + len(file.data))
    blobs = pa.Array.from_buffers(
        pa.large_binary(),
        len(files),
        [None, pa.array(offsets, pa.int64()).buffers()[1], pa.py_buffer(data)],
    )
    table = pa.table(
        {
            "name": pa.array([f.name for f in files], pa.string()),
            "data": blobs,
            "size": pa.array([f.size for f in files], pa.int64()),
        }
    )
    pq.write_table(
        table,
        destination,
        compression="none",
        write_statistics=False,
        use_dictionary=False,
    )


def load_files(path: Path) -> tuple[PackedFile, ...]:
    """The files :func:`save_files` wrote. Raises ``FileNotFoundError`` once
    the file is gone, and :class:`DamagedCopy` when it is not what
    :func:`save_files` writes."""
    try:
        table = pq.read_table(path)
        columns = [table.column(c).to_pylist() for c in ("name", "data", "size")]
        return tuple(
            PackedFile(str(name), bytes(data), int(size))
            for name, data, size in zip(*columns, strict=True)
        )
    except FileNotFoundError:
        raise
    except (ValueError, KeyError, TypeError, OSError) as exc:
        # Arrow raises a damaged file's thrift or page errors as an `OSError`
        # without an ``errno``; a failure to read the disk carries one.
        if isinstance(exc, OSError) and exc.errno is not None:
            raise
        raise DamagedCopy(f"{path.name} is not a copy's files: {exc}") from exc


#: The rows a head read keeps (:func:`read_kept_table`), and the rows ✏️ Edit
#: dataset's preview reads: enough to find a few distinct values.
HEAD_ROWS = 200


class _NamedBytes(io.BytesIO):
    """A kept file as the readers take an upload: its bytes, and its name."""

    def __init__(self, file: KeptFile) -> None:
        super().__init__(file.data)
        self.name = file.name


#: The kept files a head read decompresses whole: those a reader seeks about
#: in. The head is still made of their first rows alone; a version-1 Feather
#: file, which has no record batches, is read whole first.
_READ_WHOLE = (".parquet", ".feather", ".xlsx", ".zip", *R_SUFFIXES)


class _Unpacking(io.RawIOBase):
    """A kept file read as it decompresses, so a read that stops early
    decompresses only what it read. A seek back starts the decompression
    again: the readers seek only back to the start, after a look at the first
    bytes."""

    def __init__(self, file: PackedFile) -> None:
        super().__init__()
        self.name, self._file = file.name, file
        self._restart()

    def _restart(self) -> None:
        self._stream = pa.input_stream(
            pa.py_buffer(self._file.data), compression="zstd"
        )
        self._at = 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._at

    def readinto(self, buffer: WriteableBuffer) -> int:
        view = memoryview(buffer).cast("B")
        try:
            data = self._stream.read(len(view))
        except OSError as exc:
            raise DamagedCopy(f"{self.name} does not decompress: {exc}") from exc
        view[: len(data)] = data
        self._at += len(data)
        return len(data)

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        target = offset + (0, self._at, self._file.size)[whence]
        if target < self._at:
            self._restart()
        while self._at < target and self.readinto(
            bytearray(min(target - self._at, 1 << 20))
        ):
            pass
        return self._at


def file_columns(
    files: Iterable[KeptFile],
    read_kind: TableName | None,
    form: TextFormat = AUTOMATIC,
) -> tuple[str, ...]:
    """Every column the files' headers name, in first-seen order
    (:attr:`KeptTable.columns`), their text written as ``form`` says."""
    return tuple(
        dict.fromkeys(
            str(column)
            for file in files
            for column in read_table_columns(
                _NamedBytes(file), kind=read_kind, text_format=form
            )
        )
    )


class SourceTable(NamedTuple):
    """One table as normalization receives it."""

    frame: pd.DataFrame
    #: See :attr:`KeptTable.keep`.
    keep: frozenset[str] | None = None
    #: The columns made from the files' text rather than read from them.
    derived: frozenset[str] = frozenset()

    def keep_columns(self, schema: Schema) -> set[str] | None:
        """What normalization keeps of this table under ``schema``."""
        if self.keep is None:
            return None
        return {*self.keep, *schema_source_columns(schema)}


@dataclass(frozen=True, eq=False)
class SourceTables:
    """A dataset's tables as normalization receives them."""

    tables: Mapping[TableKind, SourceTable]
    #: See :attr:`KeptUpload.aggregate_char_boxes`.
    aggregate_char_boxes: bool = False

    def frames(self) -> dict[str, pd.DataFrame]:
        """Each table's frame, by table name."""
        return {str(kind): table.frame for kind, table in self.tables.items()}

    def without_rows(self) -> SourceTables:
        """These tables with no frames: what :func:`stored_entry` records of
        them, the columns kept and derived."""
        return replace(
            self,
            tables={
                k: t._replace(frame=pd.DataFrame()) for k, t in self.tables.items()
            },
        )

    def cache_key(self, schemas: Schemas, kinds: Iterable[TableKind]) -> Hashable:
        """What converting ``kinds`` reads, as a cache key: each frame by its
        fingerprint, never by its content, and the character-box merge only
        where the Words table is converted."""
        kinds = tuple(kinds)
        return (
            self.aggregate_char_boxes if TableKind.WORDS in kinds else None,
            tuple(
                (
                    str(kind),
                    frame_fingerprint(table.frame),
                    hashable_key(table.keep),
                    hashable_key(schemas.get(kind)),
                )
                for kind in kinds
                if (table := self.tables.get(kind)) is not None
            ),
        )


def read_kept_table(
    table: KeptTable, kind: TableKind, schema: Schema, *, head: bool = False
) -> SourceTable:
    """``table``'s files read the way ➕ Add reads an upload, planned for
    ``schema``, with the add's derived columns made again. ``head`` reads the
    first :data:`HEAD_ROWS` rows of the first file alone, the parser stopping
    there, labelled as among the others and with every column the files read
    under the plan give (empty where only a later file has one): what ✏️ Edit
    dataset's fields and preview read. A text file is read as it decompresses
    (`_Unpacking`).

    A head sees only its rows, so it can differ from the full read where later
    rows decide how a file reads: row labels on each of its rows but not on
    each later record (one without a label, or with a field more), or an R
    export (``write.table(na="")``) whose last column is empty in all of its
    rows, which reads their labels as the first column. ✅ Save changes reads
    in full, so this shows only in the editor (its fields and preview), never
    in what Save stores."""
    packed = table.packed()
    names = [f.name for f in packed]
    if not head:
        files = [_NamedBytes(f.unpacked()) for f in packed]
    elif packed[0].name.lower().endswith(_READ_WHOLE):
        files = [_NamedBytes(packed[0].unpacked())]
    else:
        files = [io.BufferedReader(_Unpacking(packed[0]))]
    # A copy read from disk is held compressed; it goes before the parse, but
    # for the file a head streams, which `_Unpacking` reads from as it parses.
    del packed
    nrows = HEAD_ROWS if head else None
    form = text_format(schema)

    def plan_for(header: Sequence[str]) -> ReadPlan:
        return table.read_plan(kind, header, schema)

    if table.multi:
        frame = read_tables(
            files,
            None if head else SOURCE_FILE_COLUMN,
            plan_for=plan_for,
            kind=table.read_kind,
            nrows=nrows,
            text_format=form,
        )
        if head and SOURCE_FILE_COLUMN not in frame:
            frame[SOURCE_FILE_COLUMN] = source_labels(names)[0]
    else:
        (file,) = files
        header = read_table_columns(file, kind=table.read_kind, text_format=form)
        frame = read_table(
            file,
            plan=plan_for(header),
            kind=table.read_kind,
            nrows=nrows,
            text_format=form,
        )
    if head:
        planned = table.read_plan(kind, table.columns, schema).columns or table.columns
        later = [c for c in planned if c not in frame.columns]
        frame = frame.head(HEAD_ROWS).reindex(columns=[*frame.columns, *later])
    # The files and the plan decide the frame, so they are its ID.
    assign_fingerprint(
        frame, ("kept_upload", table.token, kind, plan_key(table, kind, schema), head)
    )
    frame, derived = derive_columns(frame, table.derive)
    return SourceTable(frame, table.keep, frozenset(derived))


def plan_key(table: KeptTable, kind: TableKind, schema: Schema) -> Hashable:
    """What a read of ``table`` for ``schema`` parses, as a key: the plan over
    all its columns, which alone decides the frame the files read into, so
    two mappings that read the same columns the same way share one read."""
    plan = table.read_plan(kind, table.columns, schema)
    return (
        plan.columns,
        tuple(sorted((k, tuple(v)) for k, v in plan.na_values.items())),
        plan.verbatim,
        plan.identity,
        text_format(schema),
    )


def read_kept(
    kept: KeptUpload,
    schemas: Schemas,
    read: Callable[[KeptTable, TableKind, Schema], SourceTable] = read_kept_table,
) -> SourceTables:
    """The copy's tables with a mapping in ``schemas``, each read for it
    (``read``, :func:`read_kept_table` or a cached form of it)."""
    return SourceTables(
        {
            kind: read(
                table,
                kind,
                fixation_word_mapping(schema, schemas.get(TableKind.WORDS))
                if kind is TableKind.FIXATIONS
                else schema,
            )
            for kind, table in kept.tables.items()
            if (schema := schemas.get(kind))
        },
        aggregate_char_boxes=kept.aggregate_char_boxes,
    )


class Converted(NamedTuple):
    """A dataset's frames, converted from its tables. A tuple, so
    ``frame_cache`` fingerprints each frame as its own part."""

    words: pd.DataFrame
    fixations: pd.DataFrame
    raw_gaze: pd.DataFrame
    #: What each table's columns were read from, the fixups' rewrites applied;
    #: a table the dataset lacks has none.
    names: dict[str, ColumnNames]
    join: StimulusJoin | None
    rewrites: tuple[Rewrite, ...]
    #: The tables converted, without their rows (:meth:`SourceTables.without_rows`),
    #: for a conversion kept to be stored later.
    sources: SourceTables | None = None


def convert_pair(sources: SourceTables, schemas: Schemas) -> NormalizedPair:
    """The words and fixations from their tables: the character boxes merged,
    each normalized, and the cross-table fixups. A table without a mapping is
    left out; neither gives the empty pair."""
    progress.report(0, 3, detail="words")
    words = _normalized(sources, TableKind.WORDS, schemas)
    progress.report(1, 3, detail="fixations")
    fixations = _normalized(sources, TableKind.FIXATIONS, schemas)
    progress.report(2, 3, detail="matching tables")
    pair = (
        NormalizedPair(empty_words_frame(), empty_fixations_frame(), {}, None, ())
        if words is None and fixations is None
        else harmonize_pair(words, fixations)
    )
    progress.report(3, 3)
    return pair


def convert_raw_gaze(sources: SourceTables, schemas: Schemas) -> Normalized | None:
    """The raw gaze from its table, or ``None`` without a mapped one."""
    return _normalized(sources, TableKind.RAW_GAZE, schemas)


def converted(pair: NormalizedPair, raw_gaze: Normalized | None) -> Converted:
    """The dataset's frames from its converted parts."""
    names = dict(pair.names)
    if raw_gaze is not None and not raw_gaze.frame.empty:
        names["raw_gaze"] = raw_gaze.names
    return Converted(
        pair.words,
        pair.fixations,
        pd.DataFrame() if raw_gaze is None else raw_gaze.frame,
        names,
        pair.join,
        pair.rewrites,
    )


def convert(sources: SourceTables, schemas: Schemas) -> Converted:
    """The dataset's frames from its tables under ``schemas``.

    Raises what normalization and ``harmonize_pair`` raise for a mapping the
    data does not fit."""
    return converted(convert_pair(sources, schemas), convert_raw_gaze(sources, schemas))


def _normalized(
    sources: SourceTables, kind: TableKind, schemas: Schemas
) -> Normalized | None:
    table, schema = sources.tables.get(kind), schemas.get(kind)
    if table is None or not schema:
        return None
    frame = table.frame
    if kind is TableKind.WORDS and sources.aggregate_char_boxes:
        frame = aggregate_char_boxes(frame, schema)
    if kind is TableKind.FIXATIONS:
        schema = fixation_word_mapping(schema, schemas.get(TableKind.WORDS))
    return normalize(kind, frame, schema, keep_columns=table.keep_columns(schema))


def composite_trial_parts(schemas: Schemas) -> list[Any]:
    """The columns a Trial ID built from several columns joins — the first
    mapped table's, in words, fixations, raw gaze order — or none."""
    trial = next(
        (
            schema["trial"]
            for kind in TableKind
            if (schema := schemas.get(kind)) and schema.get("trial")
        ),
        None,
    )
    parts = trial_mapping_columns(trial) if trial else []
    return parts if len(parts) > 1 else []


def stored_entry(
    sources: SourceTables,
    schemas: Schemas,
    result: Converted,
    kept: KeptUpload | None = None,
) -> dict[str, object]:
    """The ``_datasets`` entry keys a conversion decides: the frames, the
    mapping and what it read, the composite Trial ID's parts, the columns left
    out, the recipe Share → Code loads the files with, and the copy of the
    files, when the dataset keeps one."""
    entry: dict[str, object] = {
        "words": result.words,
        "fixations": result.fixations,
        "raw_gaze": result.raw_gaze,
        "schemas": {str(kind): dict(s) if s else None for kind, s in schemas.items()},
        "column_names": {t: names.to_payload() for t, names in result.names.items()},
        "composite_trial_columns": composite_trial_parts(schemas),
        "dropped_columns": {
            str(kind): _dropped(kind, sources, kept, schemas.get(kind))
            for kind in TableKind
        },
        "source_recipe": source_recipe(sources, schemas, kept),
    }
    if kept is not None:
        entry[KEPT_UPLOAD_KEY] = kept
    return entry


def _dropped(
    kind: TableKind,
    sources: SourceTables,
    kept: KeptUpload | None,
    schema: Schema | None,
) -> list[str]:
    """The columns of the ``kind`` table normalization leaves out under
    ``schema``: of every column its files hold, when they are kept, else of
    what was read."""
    table = sources.tables.get(kind)
    if table is None or not schema:
        return []
    files = kept.tables.get(kind) if kept is not None else None
    columns = (
        [*files.columns, *sorted(table.derived - set(files.columns))]
        if files is not None
        else list(table.frame.columns)
    )
    header = pd.DataFrame(columns=columns)
    if kind is TableKind.RAW_GAZE:
        return dropped_columns(header, schema=schema)
    return dropped_columns(header, keep=table.keep_columns(schema))


def source_recipe(
    sources: SourceTables, schemas: Schemas, kept: KeptUpload | None = None
) -> dict[str, object]:
    """A dataset's ``source_recipe``, read by Share → Code
    (`code_snippet.upload_source`): each table's mapping, in the files' own
    column names; the steps the loader cannot replay; the mapped columns made
    from the files' text, and the lines of the copy ``kept`` that made them."""
    derived = {
        str(column)
        for kind, table in sources.tables.items()
        if (schema := schemas.get(kind))
        for value in column_fields(schema).values()
        if value
        for column in trial_mapping_columns(value)
        if str(column) in table.derived
    }
    lines = {
        kind: table.derive
        for kind, table in (kept.tables.items() if kept is not None else ())
        if table.derive
    }
    keep = kept_for_copies(
        schemas, {kind: table.keep or () for kind, table in sources.tables.items()}
    )
    return {
        "schemas": {str(kind): dict(s) if s else None for kind, s in schemas.items()},
        "steps": [AGGREGATE_STEP] if sources.aggregate_char_boxes else [],
        "derived": sorted(derived),
        **({"derive": recorded_lines(lines)} if lines else {}),
        **({"keep": keep} if keep else {}),
    }


def kept_for_copies(
    schemas: Schemas, keep: Mapping[TableKind, Iterable[object]]
) -> list[str]:
    """The columns each table's ``keep`` names that a script must keep too, to remove the repeated rows
    the dataset did: two rows that differ in one of them are not copies."""
    from .table_cleaning import drops_repeated_rows

    if not any(drops_repeated_rows(schema) for schema in schemas.values()):
        return []
    return sorted(
        {
            str(column)
            for kind, columns in keep.items()
            for column in set(columns) - schema_source_columns(schemas.get(kind) or {})
        }
    )
