"""The tables a stored dataset was added from, and the conversion that makes
its frames from them.

➕ Add dataset and ``api.add_dataset`` keep each table as normalization
received it, beside the dataset's normalized frames, under
:data:`SOURCE_TABLES_KEY`. ✏️ Edit dataset's ✅ Save changes converts that copy
again under the edited mapping with :func:`convert`, the conversion the add
ran, so a remapped dataset is the one adding its files with that mapping
gives. A dataset stored without the copy is re-derived from its normalized
frames instead (``data.remap_normalized_frame``).

The copy holds the columns the user chose not to keep. Nothing that leaves the
app reads it: exports, Share and the share digest read the normalized frames.
"""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from dataclasses import dataclass
from typing import Any, NamedTuple

import pandas as pd

from . import progress
from .column_names import ColumnNames
from .data import (
    Normalized,
    NormalizedPair,
    Rewrite,
    StimulusJoin,
    aggregate_char_boxes,
    dropped_columns,
    empty_fixations_frame,
    empty_words_frame,
    frame_fingerprint,
    harmonize_pair,
    hashable_key,
    normalize,
    schema_source_columns,
    trial_mapping_columns,
)
from .data_fields import TableKind

#: The ``_datasets`` entry key the copy is kept under, a :class:`SourceTables`.
SOURCE_TABLES_KEY = "source_tables"

#: One table's mapping: each field to the column, or columns, it is read from.
Schema = dict[str, Any]
#: A dataset's mapping per table (``"words"`` …), ``None`` for a table it lacks.
Schemas = Mapping[str, Schema | None]

#: The ``source_recipe`` step :attr:`SourceTables.aggregate_char_boxes` names.
AGGREGATE_STEP = "aggregate_char_boxes"


@dataclass(frozen=True, eq=False)
class SourceTable:
    """One table as normalization received it: its files concatenated, with
    the columns the add screen made from their names."""

    frame: pd.DataFrame
    #: The columns kept beyond the mapping (with those normalization reads by
    #: name); ``None`` keeps every recognized optional field and nothing else.
    keep: frozenset[str] | None = None
    #: The columns made from the file names rather than read from the files.
    derived: frozenset[str] = frozenset()

    def keep_columns(self, schema: Schema) -> set[str] | None:
        """What normalization keeps of this table under ``schema``."""
        if self.keep is None:
            return None
        return {*self.keep, *schema_source_columns(schema)}


@dataclass(frozen=True, eq=False)
class SourceTables:
    """A dataset's tables as normalization received them."""

    tables: Mapping[TableKind, SourceTable]
    #: The words are character rows, merged into one box per word under the
    #: Words mapping before normalization.
    aggregate_char_boxes: bool = False

    def frames(self) -> dict[str, pd.DataFrame]:
        """Each table's frame, by table name."""
        return {str(kind): table.frame for kind, table in self.tables.items()}

    def cache_key(self, schemas: Schemas) -> Hashable:
        """What :func:`convert` reads, as a cache key: each frame by its
        fingerprint, never by its content."""
        return (
            self.aggregate_char_boxes,
            tuple(
                (
                    str(kind),
                    frame_fingerprint(table.frame),
                    hashable_key(table.keep),
                    hashable_key(schemas.get(kind)),
                )
                for kind in TableKind
                if (table := self.tables.get(kind)) is not None
            ),
        )


def kept_sources(entry: Mapping[str, object]) -> SourceTables | None:
    """The tables a stored dataset was added from, if it kept them."""
    sources = entry.get(SOURCE_TABLES_KEY)
    return sources if isinstance(sources, SourceTables) else None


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


def convert(sources: SourceTables, schemas: Schemas) -> Converted:
    """The dataset's frames from its tables under ``schemas``: the character
    boxes merged, each table normalized, and the cross-table fixups.

    A table without a mapping is left out. Raises what normalization and
    ``harmonize_pair`` raise for a mapping the data does not fit."""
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
    raw_gaze = _normalized(sources, TableKind.RAW_GAZE, schemas)
    progress.report(3, 3)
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


def _normalized(
    sources: SourceTables, kind: TableKind, schemas: Schemas
) -> Normalized | None:
    table, schema = sources.tables.get(kind), schemas.get(kind)
    if table is None or not schema:
        return None
    frame = table.frame
    if kind is TableKind.WORDS and sources.aggregate_char_boxes:
        frame = aggregate_char_boxes(frame, schema)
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
    sources: SourceTables, schemas: Schemas, converted: Converted
) -> dict[str, object]:
    """The ``_datasets`` entry keys a conversion decides: the frames, the
    mapping and what it read, the composite Trial ID's parts, the columns left
    out, the recipe Share → Code loads the files with, and the copy itself."""
    return {
        "words": converted.words,
        "fixations": converted.fixations,
        "raw_gaze": converted.raw_gaze,
        "schemas": {str(kind): dict(s) if s else None for kind, s in schemas.items()},
        "column_names": {t: names.to_payload() for t, names in converted.names.items()},
        "composite_trial_columns": composite_trial_parts(schemas),
        "dropped_columns": {
            str(kind): _dropped(kind, sources.tables.get(kind), schemas.get(kind))
            for kind in TableKind
        },
        "source_recipe": source_recipe(sources, schemas),
        SOURCE_TABLES_KEY: sources,
    }


def _dropped(
    kind: TableKind, table: SourceTable | None, schema: Schema | None
) -> list[str]:
    """The columns of ``table`` normalization leaves out under ``schema``."""
    if table is None or not schema:
        return []
    if kind is TableKind.RAW_GAZE:
        return dropped_columns(table.frame, schema=schema)
    return dropped_columns(table.frame, keep=table.keep_columns(schema))


def source_recipe(sources: SourceTables, schemas: Schemas) -> dict[str, object]:
    """A dataset's ``source_recipe``, read by Share → Code
    (`code_snippet.upload_source`): each table's mapping, in the files' own
    column names; the steps the loader cannot replay; and the mapped columns
    made from the file names."""
    derived = {
        str(column)
        for kind, table in sources.tables.items()
        if (schema := schemas.get(kind))
        for value in schema.values()
        if value
        for column in trial_mapping_columns(value)
        if str(column) in table.derived
    }
    return {
        "schemas": {str(kind): dict(s) if s else None for kind, s in schemas.items()},
        "steps": [AGGREGATE_STEP] if sources.aggregate_char_boxes else [],
        "derived": sorted(derived),
    }
