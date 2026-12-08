"""Keyed, entity-level metadata tables: one implementation for every grain.

A metadata table is a separate table whose rows describe one kind of entity —
a **participant** (reader), a **trial** (a reading) or a **text** — and whose
columns (``native_language``, ``condition``, ``genre``, …) behave "as if they
were fields in the data": filterable, chip-able, sortable, inspectable,
exportable, without being any part of the recorded eye movements.
:class:`MetadataTable` is that table at any :class:`Grain`.

Two rules shape everything here.

**The table stays separate.** It is never broadcast across every word/fixation
row: a 40-row participant table joined onto three million fixations costs
memory and buys nothing, and it would make a *reader* attribute look like a
per-fixation measurement. Instead the frame is kept as-is and consumed at three
narrow boundaries:

* *filtering* — :func:`matching` turns a selection into the ids the existing
  filters already know how to apply: reader ids for the participant filter,
  text ids for the text filter, ``(participant_id, trial_id)`` readings for
  ``data.filter_to_keys``. No join at all.
* *projection* — :func:`project` left-joins chosen columns onto a **small**
  frame (the per-trial ``combos`` table, a group-by result), which is where
  sorting, grouping and chips read from.
* *display / export* — the frame itself, shown and written as its own table.

**Nothing is silently collapsed.** Duplicate rows that disagree are not
resolved by taking the first one: the key is reported as *conflicting* and
contributes no value, so a downstream field reads as missing rather than as an
arbitrary winner. Unmatched keys are reported on both sides — rows describing
entities that are not in the data, and entities in the data with no row.

The grains differ in one place only: a trial table's key is the user's choice —
a trial id alone (a row describes every reading of that trial) or a reader
**and** a trial id (a row describes one reading) — so its filter resolves to
readings against the loaded pool rather than to its own ids.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterable, Mapping, MutableMapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any, Final, assert_never

import numpy as np
import pandas as pd

from . import data as _data
from .data import (
    composite_respelling_map,
    stable_id,
    trial_id_series,
    trial_keys,
    trial_mapping_columns,
    zero_padding_map,
)
from .session_keys import COMPARE_SOURCE_STATE_KEY, SAME_DATASET

Session = MutableMapping[Any, Any]


class Grain(StrEnum):
    """The entity one row of a metadata table describes.

    Every per-grain name derives from the value, so a grain carries its own
    canonical id column and session keys.
    """

    PARTICIPANT = "participant"
    TRIAL = "trial"
    TEXT = "text"

    @property
    def key(self) -> str:
        """The canonical id column a table of this grain is keyed by."""
        return f"{self}_id"

    @property
    def plural(self) -> str:
        """``participants`` / ``trials`` / ``texts``: the table's name in a pattern."""
        return f"{self}s"

    @property
    def session_key(self) -> str:
        """The attached, validated table."""
        return f"_{self}_metadata"

    @property
    def raw_key(self) -> str:
        """The raw frame the table was built from, so a different id column can
        be picked without uploading the file again."""
        return f"_{self}_metadata_raw"

    @property
    def file_key(self) -> str:
        """What the uploader held when the table was read."""
        return f"_{self}_metadata_file"

    @property
    def name_key(self) -> str:
        """The files the table was read from, for its captions."""
        return f"_{self}_metadata_name"

    @property
    def id_column_key(self) -> str:
        """The section's id-column picker."""
        return f"{self}_metadata_id_column"

    @property
    def keep_fields_key(self) -> str:
        """The section's *Extra fields to keep* picker."""
        return f"{self}_metadata_keep_fields"

    def infer_id_column(self, frame: pd.DataFrame | None) -> str | None:
        """Best guess at this grain's id column, or ``None`` when nothing fits —
        the UI's initial pick. An exact spelling wins over a case-insensitive
        one."""
        if frame is None or frame.empty:
            return None
        lowered = {str(column).lower(): str(column) for column in frame.columns}
        for candidate in ID_CANDIDATES[self]:
            if candidate in frame.columns:
                return candidate
            hit = lowered.get(candidate.lower())
            if hit is not None:
                return hit
        return None

    def read_plan(
        self, id_column: str | Sequence[str] | None, *extra: str | None
    ) -> Callable[[Sequence[object]], _data.ReadPlan]:
        """``plan_for`` for a metadata table: read its id column(s) as text.

        The same protection the data tables get — read as numbers, readers
        ``1`` and ``01`` become one reader before the metadata ever sees them.
        The id column is the caller's, else the one :meth:`infer_id_column`
        would pick from the header.
        """

        def plan(header: Sequence[object]) -> _data.ReadPlan:
            names = [str(name) for name in header]
            # `infer_id_column` treats a row-less frame as "no table" — give it a row.
            resolved = id_column or self.infer_id_column(
                pd.DataFrame([[None] * len(names)], columns=names)
            )
            columns = [*trial_mapping_columns(resolved or []), *extra]
            return _data.ReadPlan(
                identity=tuple(c for c in dict.fromkeys(columns) if c and c in names)
            )

        return plan

    def loaded_keys(self, readings: pd.DataFrame | None) -> set:
        """The records of this grain that ``readings`` carry — what a table's
        join report is measured against (:meth:`build`'s ``keys``)."""
        match self:
            case Grain.PARTICIPANT:
                return set(participant_ids(readings))
            case Grain.TRIAL:
                return trial_keys(readings)
            case Grain.TEXT:
                return text_keys(readings)
            case _:
                assert_never(self)

    def build(
        self,
        frame: pd.DataFrame | None,
        id_column: str | Sequence[str],
        participant_column: str | None = None,
        *,
        source_name: str | None = None,
        keys: Iterable | None = None,
    ) -> MetadataTable:
        """Validate a raw table into a registry + clean frame, at this grain.

        ``id_column`` is a single column name, or **several** to build a unique
        id on the fly (joined with ``_``, like the Trial ID mapping the uploaded
        data itself uses — see :func:`data.trial_id_series`). The id is spelled
        the way ``data.normalize_*`` spells the app's: a blank cell anywhere else
        in this file's id column is enough to read it as floats ("101.0")
        against the data's "101", and the join would silently match nothing.

        ``participant_column`` keys a trial table by reader *and* trial —
        optional and explicit, never inferred.

        ``keys`` are the records the loaded data has — reader ids, text ids, or
        ``(participant_id, trial_id)`` pairs for a trial table — and fill in the
        two "unmatched" halves of the report. Rows whose key repeats are only a
        problem when they *disagree*: rows that do not are combined field by
        field (:func:`_merge_duplicates`, counted in ``report.combined_rows``),
        rows that say something different are dropped and reported.
        """
        source_name = source_name or f"{self} metadata"
        id_cols = trial_mapping_columns(id_column)
        empty = MetadataTable(
            self,
            pd.DataFrame(columns=[self.key]),
            (),
            source_name,
            " + ".join(str(column) for column in id_cols),
            id_columns=tuple(id_cols),
            participant_column=str(participant_column) if participant_column else None,
        )
        if (
            frame is None
            or frame.empty
            or not id_cols
            or any(column not in frame.columns for column in id_cols)
        ):
            return empty
        reader = participant_column if participant_column in frame.columns else None
        work = _rows_with_ids(frame, [*id_cols, *([reader] if reader else [])])
        work[self.key] = trial_id_series(work, id_cols)
        if reader:
            work["participant_id"] = stable_id(work[reader])
        data_keys = (
            None
            if keys is None
            else _data_keys(self, keys, keyed_by_participant=bool(reader))
        )
        if data_keys is not None:
            work[self.key] = _respell_ids(work[self.key], _id_part(data_keys))
        reserved = {self.key, *map(str, id_cols), *_BOOKKEEPING_COLUMNS}
        if self is Grain.TRIAL:
            # A reader column is part of a trial table's key whether or not it keys it.
            reserved |= {"participant_id", str(reader or "participant_id")}
        value_columns = [str(c) for c in frame.columns if str(c) not in reserved]
        key_columns = ("participant_id", self.key) if reader else (self.key,)
        work, key, duplicated, conflicting, combined = _merge_duplicates(
            work, _keys_of(work, key_columns), value_columns
        )
        clean = pd.DataFrame(
            {column: work[column].to_numpy() for column in key_columns}
        )
        fields: list[MetadataField] = []
        for column in value_columns:
            dtype = _classify(work[column])
            values = _coerce(work[column], dtype)
            clean[column] = values.to_numpy()
            fields.append(
                MetadataField(
                    column,
                    field_label(column),
                    self,
                    dtype,
                    source_name,
                    int(values.isna().sum()),
                )
            )
        report = JoinReport(
            duplicated=duplicated,
            conflicting=tuple(sorted(conflicting, key=str)),
            combined_rows=combined,
        )
        return replace(
            empty,
            frame=clean,
            fields=tuple(fields),
            report=_join_report(set(key), report, data_keys),
            participant_column=str(reader) if reader else None,
        )


# Session state: plain keys rather than widget keys — they are not wire format,
# and `session_keys.py` deliberately does not pin them.
SESSION_KEY: Final = Grain.PARTICIPANT.session_key
RAW_SESSION_KEY: Final = Grain.PARTICIPANT.raw_key
FILE_SESSION_KEY: Final = Grain.PARTICIPANT.file_key
TRIAL_SESSION_KEY: Final = Grain.TRIAL.session_key
TRIAL_RAW_SESSION_KEY: Final = Grain.TRIAL.raw_key
TRIAL_FILE_SESSION_KEY: Final = Grain.TRIAL.file_key
TEXT_SESSION_KEY: Final = Grain.TEXT.session_key
TEXT_RAW_SESSION_KEY: Final = Grain.TEXT.raw_key
TEXT_FILE_SESSION_KEY: Final = Grain.TEXT.file_key


def _with_data_candidates(data_candidates: list[str], *extras: str) -> tuple[str, ...]:
    """``data``'s own candidate list, in its order, then the metadata-only
    spellings it does not already hold (compared case-insensitively, as
    :func:`infer_id_column` compares).

    Derived rather than hand-copied, so the lists cannot drift apart: a name
    ``data`` learns is a name a metadata table is keyed by, and a table exported
    beside the data needs no manual pick."""
    seen: set[str] = set()
    out: list[str] = []
    for name in (*data_candidates, *extras):
        if name.lower() not in seen:
            seen.add(name.lower())
            out.append(name)
    return tuple(out)


#: Source columns that plausibly hold each grain's id, most explicit first: the
#: names ``data`` maps the id from, so a table exported beside the data usually
#: needs no picking, plus a few spellings only a hand-made table tends to use.
#: First hit wins, and the user can always override the guess in the UI.
ID_CANDIDATES: Final[Mapping[Grain, tuple[str, ...]]] = {
    Grain.PARTICIPANT: _with_data_candidates(
        _data.PARTICIPANT_CANDIDATES, "participant", "subject", "reader", "pid"
    ),
    Grain.TRIAL: _with_data_candidates(_data.TRIAL_CANDIDATES, "item_id"),
    Grain.TEXT: _with_data_candidates(
        _data.TEXT_ID_CANDIDATES, "text", "item_id", "stimulus_id"
    ),
}

# Loader bookkeeping, never user metadata: `data.read_tables` tags each row with
# the file it came from, which would otherwise be registered as a field called
# "Source file" and offered as a filter and a chip. Excluded here, in the one
# place every ingestion route passes through, rather than at each caller.
_BOOKKEEPING_COLUMNS = frozenset({"source_file"})

_DTYPE_CATEGORICAL = "categorical"
_DTYPE_NUMERIC = "numeric"
_DTYPE_BOOLEAN = "boolean"


@dataclass(frozen=True)
class MetadataField:
    """One registered column, with everything a consumer needs to place it."""

    name: str
    label: str
    grain: Grain
    dtype: str
    source: str
    n_missing: int

    @property
    def is_numeric(self) -> bool:
        return self.dtype == _DTYPE_NUMERIC

    @property
    def is_categorical(self) -> bool:
        return self.dtype in (_DTYPE_CATEGORICAL, _DTYPE_BOOLEAN)


@dataclass(frozen=True)
class JoinReport:
    """What happened when the table met the records actually loaded.

    Every count is a list of keys rather than a number so the UI can name them —
    "3 unmatched" is not actionable, "``p07``, ``p12``, ``p31``" is.
    """

    matched: tuple = ()
    only_in_table: tuple = ()
    only_in_data: tuple = ()
    duplicated: tuple = ()
    conflicting: tuple = ()
    #: How many rows of the file were folded together because they repeated a
    #: key without disagreeing (each field takes the one value its rows hold).
    combined_rows: int = 0

    @property
    def is_clean(self) -> bool:
        return not (
            self.only_in_table
            or self.only_in_data
            or self.duplicated
            or self.conflicting
        )


def _keys_of(frame: pd.DataFrame, columns: Sequence[str]) -> pd.Series:
    """``frame``'s keys in ``columns``: one string per row for a one-column key,
    a tuple of strings for a reader-and-trial key."""
    if len(columns) == 1:
        return frame[columns[0]].astype(str)
    parts = [frame[column].astype(str) for column in columns]
    return pd.Series(list(zip(*parts, strict=True)), index=frame.index)


@dataclass(frozen=True)
class MetadataTable:
    """A validated metadata table plus its field registry, at one grain.

    ``frame`` always carries the grain's string key column (``participant_id``,
    ``trial_id`` or ``text_id``), and a trial table keyed by reader and trial a
    ``participant_id`` column as well. Rows whose key repeats *with different
    values* have been dropped and named in :attr:`report`, so a lookup either
    finds one unambiguous row or none.

    ``id_column`` is the table's own id column as the user picked it (several
    joined with " + "), ``id_columns`` those columns. ``participant_column`` is
    the trial grain's answer to whether a row describes a text (every reading
    of a trial id) or one reading. It is not inferred: a corpus where every
    reader reads every text can key by trial id alone and mean it, one with
    repeated readings cannot, and nothing in the file says which.
    """

    grain: Grain
    frame: pd.DataFrame
    fields: tuple[MetadataField, ...]
    source_name: str
    id_column: str
    report: JoinReport = JoinReport()
    id_columns: tuple[str, ...] = ()
    participant_column: str | None = None

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(field.name for field in self.fields)

    def field(self, name: str) -> MetadataField | None:
        return next((field for field in self.fields if field.name == name), None)

    @property
    def keyed_by_participant(self) -> bool:
        return bool(self.participant_column)

    @property
    def key_columns(self) -> tuple[str, ...]:
        if self.keyed_by_participant:
            return ("participant_id", self.grain.key)
        return (self.grain.key,)

    @property
    def trial_column(self) -> str:
        """``id_column``, under the name the trial table's attribute had."""
        return self.id_column

    @property
    def text_column(self) -> str:
        """``id_column``, under the name the text table's attribute had."""
        return self.id_column

    @property
    def keyed_by(self) -> str:
        """The id columns the key was built from, for a message."""
        if self.keyed_by_participant:
            return f"`{self.participant_column}` + `{self.id_column}`"
        return f"`{self.id_column}`"

    def key_series(self) -> pd.Series:
        """The frame's own keys, as the strings (or string tuples) the reports
        speak in."""
        if self.frame.empty:
            return pd.Series(dtype="object")
        return _keys_of(self.frame, self.key_columns)

    def reading_key(self, key: tuple) -> object:
        """What a loaded ``(participant_id, trial_id)`` reading is called in
        this trial table: the pair itself, or its trial id when the table is
        keyed by trial alone."""
        if self.keyed_by_participant:
            return key
        return key[1] if len(key) > 1 else None

    @property
    def joined_frame(self) -> pd.DataFrame:
        """Only the rows describing records that are actually loaded.

        What the *controls* must be built from. Offering a value that belongs to
        a record the report has just called "not loaded — ignored" gives the
        user a filter that can only ever empty the pool, and stretches a numeric
        slider to a bound nobody in the data has. With nothing to join against,
        the report matches everything and this is the whole frame.
        """
        if self.frame.empty:
            return self.frame
        return self.frame[self.key_series().isin(set(self.report.matched))]

    def values_for(self, *ids: object) -> dict[str, object]:
        """Every registered value for one record (an unknown key gives ``{}``).

        ``ids`` name it as the grain does: a reader id, a text id, or a trial
        table's ``(participant_id, trial_id)`` — of which a table keyed by
        trial alone reads the trial id.
        """
        if self.frame.empty:
            return {}
        columns = self.key_columns
        mask = pd.Series(True, index=self.frame.index)
        for column, value in zip(columns, ids[-len(columns) :], strict=True):
            mask &= self.frame[column] == str(value)
        hit = self.frame[mask]
        if hit.empty:
            return {}
        row = hit.iloc[0]
        return {name: row[name] for name in self.names if name in hit.columns}


#: The table at each grain, under the names :mod:`scanpath_studio.api`'s
#: loaders return.
ParticipantMetadata = MetadataTable
TrialMetadata = MetadataTable
TextMetadata = MetadataTable


def _rows_with_ids(frame: pd.DataFrame, columns: Sequence[str]) -> pd.DataFrame:
    """A copy of ``frame`` without the rows that have no value in an id column.

    A blank row — the one Excel leaves at the end of a sheet — would become a
    phantom reader named "nan": under pandas 3 a missing id stays NaN through
    ``stable_id``, so an ``!= ""`` test alone lets it through, and a composite
    id with a missing part raises in the join. Such a row describes no one, so
    it goes.
    """
    ids = frame[list(columns)]
    missing = ids.isna() | ids.apply(lambda c: c.astype(str).str.strip() == "")
    return frame.loc[~missing.any(axis=1)].copy()


def _merge_duplicates(
    work: pd.DataFrame, key: pd.Series, value_columns: Sequence[str]
) -> tuple[pd.DataFrame, pd.Series, tuple, set, int]:
    """Fold the rows that repeat a key, unless they disagree.

    Returns ``(work, key, duplicated, conflicting, combined_rows)``: ``work``
    and ``key`` with one row per key, the keys that repeated, the keys whose
    rows disagree (dropped whole, at every grain), and how many rows were
    folded together.

    Rows *disagree* when a field holds two different non-missing values. Rows
    that do not are one record written twice, and each field takes the one
    value they hold — two ``p1`` rows, one with a language and one with an age,
    become one reader with both. Keeping the first row instead would lose the
    second row's values, and which ones would depend on the file's row order.
    """
    repeated = key.duplicated(keep=False)
    if not repeated.any():
        return work, key, (), set(), 0
    duplicated = tuple(sorted(set(key[repeated]), key=str))
    columns = [column for column in value_columns if column in work.columns]
    work, key = work.reset_index(drop=True), key.reset_index(drop=True)
    repeated = repeated.to_numpy()
    groups = work.loc[repeated, columns].groupby(key[repeated], sort=False)
    conflicts = groups.nunique(dropna=True).gt(1).any(axis=1)
    conflicting = set(conflicts.index[conflicts])
    first = repeated & ~key.duplicated() & ~key.isin(conflicting)
    # GroupBy.first coalesces each field independently, preserving its dtype.
    if columns and first.any():
        folded = groups.first().reindex(pd.Index(key[first], tupleize_cols=False))
        folded.index = work.index[first]
        work.loc[first, columns] = folded
    combined = int((repeated & ~key.isin(conflicting)).sum())
    keep = ~key.duplicated() & ~key.isin(conflicting)
    return work[keep], key[keep], duplicated, conflicting, combined


def _classify(series: pd.Series) -> str:
    """Dtype bucket driving which control a field gets (range vs membership)."""
    cleaned = series.dropna()
    if cleaned.empty:
        return _DTYPE_CATEGORICAL
    if pd.api.types.is_bool_dtype(cleaned):
        return _DTYPE_BOOLEAN
    if pd.api.types.is_numeric_dtype(cleaned):
        return _DTYPE_NUMERIC
    # A column of numeric strings ("23", "4.5") is numeric in every way the user
    # cares about; anything else stays categorical rather than being coerced.
    numeric = pd.to_numeric(cleaned, errors="coerce")
    if numeric.notna().all():
        return _DTYPE_NUMERIC
    return _DTYPE_CATEGORICAL


def _coerce(series: pd.Series, dtype: str) -> pd.Series:
    if dtype == _DTYPE_NUMERIC:
        # An infinite value is no value: the record counts as unknown, which a
        # range keeps unless *Keep unknown values* is off — and a slider never
        # gets an infinite end.
        numbers = pd.to_numeric(series, errors="coerce")
        infinite = np.isinf(numbers.astype(float))
        return numbers.mask(infinite) if infinite.any() else numbers
    if dtype == _DTYPE_BOOLEAN:
        return series
    return series.astype("object").where(series.notna(), np.nan)


def field_label(name: str) -> str:
    """The label for a metadata field: its column name, as the table spelled it.

    A field the user attached is shown under the name it has in their file
    (``native_language``, not "Native language"). Public because it is the
    *only* labeller for a metadata field: the picker in ``tabs._pretty_col`` has
    to name a field the same way whether or not it can reach the attached table
    at that moment.
    """
    return str(name)


def _respell_ids(ids: pd.Series, reference: set) -> pd.Series:
    """``ids`` spelled the way ``reference`` spells them, when the two differ
    only by zero-padding (a metadata CSV reads a reader ``007`` as the number 7
    while the data kept "007") or by the escaping of a ``_`` inside a composite
    id's part (``data.composite_respelling_map``: a dataset restored from an
    older recovery cache keeps the unescaped ids it was stored with, while a
    table attached now composes them escaped). Both maps refuse anything
    ambiguous."""
    unique = ids.unique()
    mapping = zero_padding_map(unique, reference) or composite_respelling_map(
        unique, reference
    )
    return ids.replace(mapping) if mapping else ids


def _data_keys(grain: Grain, keys: Iterable, *, keyed_by_participant: bool) -> set:
    """The loaded records' keys as a table of ``grain`` compares them.

    A trial table keyed by trial alone is compared on the trial half of each
    loaded ``(participant_id, trial_id)`` pair, so "this file describes texts,
    not readings" is a supported answer rather than a report full of misses.
    """
    if grain is not Grain.TRIAL:
        return {str(key) for key in keys}
    pairs = {tuple(str(part) for part in key) for key in keys}
    if keyed_by_participant:
        return pairs
    return {pair[1] for pair in pairs if len(pair) > 1}


def _id_part(data_keys: set) -> set:
    """The grain's own ids in ``data_keys`` — a reading's trial id."""
    return {key[-1] if isinstance(key, tuple) else key for key in data_keys}


def _join_report(usable: set, base: JoinReport, data_keys: set | None) -> JoinReport:
    """``base`` with its join halves measured against ``data_keys``.

    Conflicting keys are *in the table* — so they are not "only in the data" —
    but they carry no values, so they are not joined either.
    """
    if data_keys is None:
        return replace(base, matched=tuple(sorted(usable, key=str)))
    table_keys = usable | set(base.conflicting)
    return replace(
        base,
        matched=tuple(sorted(usable & data_keys, key=str)),
        only_in_table=tuple(sorted(table_keys - data_keys, key=str)),
        only_in_data=tuple(sorted(data_keys - table_keys, key=str)),
    )


def rejoin(table: MetadataTable, keys: Iterable) -> MetadataTable:
    """Recompute the join report against the records actually loaded.

    ``keys`` are reader ids, text ids, or ``(participant_id, trial_id)`` pairs
    for a trial table, as :func:`build` takes them.
    """
    data_keys = _data_keys(
        table.grain, keys, keyed_by_participant=table.keyed_by_participant
    )
    column = table.grain.key
    if not table.frame.empty:
        respelled = _respell_ids(table.frame[column], _id_part(data_keys))
        if not respelled.equals(table.frame[column]):
            table = replace(table, frame=table.frame.assign(**{column: respelled}))
    usable = set(table.key_series())
    return replace(table, report=_join_report(usable, table.report, data_keys))


def _range_mask(
    frame: pd.DataFrame,
    ranges: Mapping[str, tuple[float, float]],
    keep_unknown: Mapping[str, bool] | None,
) -> pd.Series:
    """Rows inside every range in ``ranges`` (inclusive).

    A row with no value for a ranged field is kept — a range narrows, it does
    not exclude the unmeasured — unless ``keep_unknown`` maps that
    field to ``False``: the researcher's explicit "only records with a
    measured value".
    """
    mask = pd.Series(True, index=frame.index)
    for name, (low, high) in ranges.items():
        numeric = pd.to_numeric(frame[name], errors="coerce")
        inside = numeric.between(low, high)
        if (keep_unknown or {}).get(name, True) is not False:
            inside |= numeric.isna()
        mask &= inside
    return mask


def _keeps_unlisted(
    ranges: Mapping[str, tuple[float, float]],
    keep_unknown: Mapping[str, bool] | None,
) -> bool:
    """Whether a record the table has **no row** for survives ``ranges``.

    It has no value for any field, so it is unknown for every range: kept
    while every active range keeps its unknowns, left out once one does not.
    """
    return all((keep_unknown or {}).get(name, True) is not False for name in ranges)


def matching(
    table: MetadataTable | None,
    selections: Mapping[str, Sequence] | None = None,
    ranges: Mapping[str, tuple[float, float]] | None = None,
    *,
    keys: Iterable | None = None,
    keep_unknown: Mapping[str, bool] | None = None,
) -> set | None:
    """The records satisfying every constraint, or ``None`` for "any".

    Reader ids for a participant table, text ids for a text table, and for a
    trial table the loaded ``(participant_id, trial_id)`` readings. Returning
    ``None`` rather than "all" is deliberate: an empty constraint must not
    narrow the pool to the records *listed in the table*, which would quietly
    drop everyone the table forgot.

    Membership follows the categorical selections; a numeric range keeps
    records with **no value**, matching ``data.filter_trials``' rule that a
    range is a narrowing control and not an exclusion of the unmeasured — and
    a record with no row at all is the most unmeasured there is, so it is kept
    on the same terms. ``keep_unknown`` maps a ranged field to ``False`` to
    leave those records out instead (the *Keep unknown values* choice beside
    the slider). A categorical selection still excludes them: "only Hebrew
    speakers" cannot include a reader whose language is unknown.

    ``keys`` are the loaded readings, which a trial table cannot do without:
    they expand a trial-id-keyed table back to every reading of that trial,
    and they are the readings a range keeps when the table has no row for them.
    """
    if table is None or table.frame.empty:
        return None
    columns = table.frame.columns
    chosen = {
        name: list(values)
        for name, values in (selections or {}).items()
        if values and name in columns
    }
    bounded = {name: b for name, b in (ranges or {}).items() if b and name in columns}
    if not chosen and not bounded:
        return None
    frame = table.frame
    mask = pd.Series(True, index=frame.index)
    for name, values in chosen.items():
        mask &= frame[name].astype(str).isin({str(value) for value in values})
    mask &= _range_mask(frame, bounded, keep_unknown)
    matched = set(table.key_series()[mask])
    keeps_unlisted = not chosen and _keeps_unlisted(bounded, keep_unknown)
    if table.grain is not Grain.TRIAL:
        return matched | set(table.report.only_in_data) if keeps_unlisted else matched
    loaded = {tuple(str(part) for part in key) for key in (keys or ())}
    if table.keyed_by_participant and not loaded:
        return matched
    result = {key for key in loaded if table.reading_key(key) in matched}
    if keeps_unlisted:
        # "Has a row" is read from the whole table, never from the rows that
        # passed the range: a reading described *outside* the range is
        # described, and treating it as unlisted would add every one back.
        listed = set(table.key_series())
        result |= {key for key in loaded if table.reading_key(key) not in listed}
    return result


def project(
    table: MetadataTable | None,
    frame: pd.DataFrame,
    columns: Iterable[str] | None = None,
) -> pd.DataFrame:
    """Left-join chosen metadata columns onto a **small** keyed frame.

    For ``combos`` (one row per trial) and group-by results — never for words or
    fixations. Columns already present on ``frame`` win, so a real recorded
    column is never shadowed by a metadata field of the same name.
    """
    if (
        table is None
        or table.frame.empty
        or frame is None
        or frame.empty
        or not set(table.key_columns) <= set(frame.columns)
    ):
        return frame
    wanted = [
        name
        for name in (list(columns) if columns is not None else list(table.names))
        if name in table.frame.columns and name not in frame.columns
    ]
    if not wanted:
        return frame
    out = frame.copy()
    keys = _keys_of(out, table.key_columns)
    lookup = table.frame.set_index(table.key_series())
    for name in wanted:
        out[name] = keys.map(lookup[name])
    return out


def options_for(table: MetadataTable | None, name: str) -> list[str]:
    """Sorted distinct values of a categorical field, for a multiselect.

    Built from :attr:`MetadataTable.joined_frame` — the loaded records only —
    so the control cannot offer a value that matches nobody.
    """
    if table is None or table.frame.empty or name not in table.frame.columns:
        return []
    return sorted({str(value) for value in table.joined_frame[name].dropna()})


def numeric_extent(
    table: MetadataTable | None, name: str
) -> tuple[float, float] | None:
    """``(min, max)`` of a numeric field over the loaded records, **equal ends
    included** — or ``None`` when no loaded record has a value.

    It answers "what values are there?", which a constant field still has: the
    filter panel shows it as a fixed value rather than a slider, and its *Keep
    unknown values* choice can still leave out the records that have none.
    """
    if table is None or table.frame.empty or name not in table.frame.columns:
        return None
    numeric = pd.to_numeric(table.joined_frame[name], errors="coerce").dropna()
    if numeric.empty:
        return None
    return float(numeric.min()), float(numeric.max())


def unknown_count(
    table: MetadataTable | None, name: str, keys: Iterable | None = None
) -> int:
    """How many loaded records have no value for ``name`` — the unknowns a
    range keeps or, with *Keep unknown values* off, leaves out.

    Counted in the unit the filter keeps or drops: readers for the participant
    table, texts for the text table, and for the trial table **readings**
    (``(participant_id, trial_id)`` pairs) when ``keys`` — the loaded pool's
    pairs — is given, the table's own keys otherwise. A record with no row at
    all is unknown too.
    """
    if table is None or table.frame.empty or name not in table.frame.columns:
        return 0
    if table.grain is Grain.TRIAL and keys is not None:
        loaded = {tuple(str(part) for part in key) for key in keys}
        values = pd.to_numeric(table.frame[name], errors="coerce")
        known = set(table.key_series()[values.notna()])
        return sum(1 for key in loaded if table.reading_key(key) not in known)
    values = pd.to_numeric(table.joined_frame[name], errors="coerce")
    return int(values.isna().sum()) + len(table.report.only_in_data)


# -----------------------------------------------------------------------------
# The loaded records' keys
# -----------------------------------------------------------------------------


def participant_ids(*frames: pd.DataFrame | None) -> list[str]:
    """Every distinct reader id across the given frames, as sorted strings."""
    found: set = set()
    for frame in frames:
        if frame is None or frame.empty or "participant_id" not in frame.columns:
            continue
        found |= {str(value) for value in frame["participant_id"].dropna().unique()}
    return sorted(found)


def text_keys(combos: pd.DataFrame | None) -> set:
    """The distinct ``text_id`` values the loaded data actually has."""
    if combos is None or combos.empty or "text_id" not in combos.columns:
        return set()
    return {str(value) for value in combos["text_id"].dropna().unique()}


def _text_candidates(frame: pd.DataFrame, identity: list[str]) -> pd.DataFrame:
    """Distinct recorded IDs and their precedence, optionally grouped by reading."""
    columns = [*identity, "text_id"]
    fields = [
        c
        for c in (*columns, "unique_text_id", _data.TEXT_ID_MAPPED)
        if c in frame.columns
    ]
    keys = frame[fields].drop_duplicates().copy()
    if "text_id" not in keys:
        keys["text_id"] = None
    keys[columns] = keys[columns].astype("str")
    unique_text = keys.get("unique_text_id")
    has_unique: Any = False
    if unique_text is not None:
        has_unique = unique_text.notna()
        keys["text_id"] = unique_text.astype("str").fillna(keys["text_id"])
    mapped = (
        keys[_data.TEXT_ID_MAPPED].fillna(False).astype(bool)
        if _data.TEXT_ID_MAPPED in keys
        else True
    )
    # A recorded ID outranks a fallback, and unique_text_id breaks a tie.
    keys["_priority"] = keys["text_id"].notna() * (1 + 2 * mapped + has_unique)
    return keys[[*columns, "_priority"]]


def trial_text_id(*frames: pd.DataFrame | None) -> str | None:
    """The recorded text of one reading, or None when absent or ambiguous."""
    parts = [_text_candidates(f, []) for f in frames if f is not None and not f.empty]
    if not parts:
        return None
    candidates = pd.concat(parts, ignore_index=True)
    best = candidates["_priority"].max()
    texts = (
        candidates.loc[candidates["_priority"].eq(best), "text_id"].dropna().unique()
    )
    return str(texts[0]) if len(texts) == 1 else None


def recording_keys(*frames: pd.DataFrame | None) -> pd.DataFrame:
    """Distinct participant, trial and text IDs available for metadata joins.

    A reading can occur in any recording table. Prefer its recorded text IDs
    to copies of its trial ID. Older normalized frames keep their stored IDs.
    """
    reading = ["participant_id", "trial_id"]
    columns = [*reading, "text_id"]
    parts = [
        _text_candidates(f, reading)
        for f in frames
        if f is not None and _data.names_readings(f)
    ]
    if not parts:
        return pd.DataFrame(columns=columns)
    keys = pd.concat(parts, ignore_index=True)
    best = keys.groupby(reading, sort=False)["_priority"].transform("max")
    return keys.loc[keys["_priority"].eq(best), columns].drop_duplicates(
        ignore_index=True
    )


def unambiguous_readings(keys: pd.DataFrame) -> pd.DataFrame:
    """One row per reading. Conflicting recorded text IDs leave its text unassigned."""
    identity = ["participant_id", "trial_id"]
    return keys.assign(
        text_id=keys["text_id"].mask(keys.duplicated(identity, keep=False))
    ).drop_duplicates(identity)


def readings_for_texts(keys: pd.DataFrame, text_ids: Iterable) -> set:
    """Readings whose recording tables agree on a selected text."""
    readings = unambiguous_readings(keys)
    return trial_keys(readings[readings["text_id"].isin(set(text_ids))])


# -----------------------------------------------------------------------------
# Serialization — the on-device recovery cache, a stored dataset's tables and
# the payload `api`/`cli` hand in. Records rather than a pickled frame, so it
# round-trips through JSON like every other saved setting.
# -----------------------------------------------------------------------------

#: Each grain's payload names its id mapping and its rows its own way; every
#: payload ever written spells them so, and every one reads back.
_PAYLOAD_KEYS: Final[Mapping[Grain, tuple[str, str]]] = {
    Grain.PARTICIPANT: ("id_column", "records"),
    Grain.TRIAL: ("trial_column", "rows"),
    Grain.TEXT: ("text_column", "rows"),
}


def to_payload(table: MetadataTable | None) -> dict | None:
    """Serialize a table for save & restore.

    ``columns`` keeps the field order through a JSON writer that sorts keys,
    which would otherwise hand the rows back alphabetised and reorder the
    table's fields everywhere they are listed.
    """
    if table is None or table.frame.empty:
        return None
    label_key, rows_key = _PAYLOAD_KEYS[table.grain]
    return {
        "grain": str(table.grain),
        "source_name": table.source_name,
        label_key: table.id_column,
        "id_columns": list(table.id_columns),
        "participant_column": table.participant_column,
        rows_key: table.frame.to_dict("records"),
        "columns": list(table.frame.columns),
    }


def from_payload(grain: Grain, payload: object) -> MetadataTable | None:
    """Rebuild a table from :func:`to_payload`'s output, or ``None`` when it
    holds no rows that build."""
    if not isinstance(payload, Mapping):
        return None
    label_key, rows_key = _PAYLOAD_KEYS[grain]
    rows = payload.get(rows_key)
    if not isinstance(rows, list) or not rows:
        return None
    columns = payload.get("columns") or None
    frame = pd.DataFrame(
        [row for row in rows if isinstance(row, dict)], columns=columns
    )
    source_name = str(payload.get("source_name") or f"{grain} metadata")
    label = str(payload.get(label_key) or grain.key)
    id_columns = tuple(payload.get("id_columns") or ())
    participant_column = payload.get("participant_column")
    if grain.key in frame.columns:
        # The payload holds the *clean* frame, whose key columns are already
        # canonical — rebuild against those rather than the original names.
        table = replace(
            grain.build(
                frame,
                grain.key,
                "participant_id" if participant_column else None,
                source_name=source_name,
            ),
            id_column=label,
            id_columns=id_columns,
            participant_column=participant_column,
        )
    else:
        table = grain.build(
            frame,
            list(id_columns) or label,
            participant_column,
            source_name=source_name,
        )
    return None if table.frame.empty else table


# -----------------------------------------------------------------------------
# Attached tables in session state — and the tables belong to a dataset.
#
# Each grain's session key holds the *selected* dataset's table only — the one
# every consumer (filters, chips, sort, inspection, export) reads through
# `active`. Every other dataset's tables wait in a per-dataset store, and
# `activate_dataset` swaps them in and out when the selection changes, so a
# dataset never opens with another's tables, and attaching or detaching a table
# touches only its own dataset. The cache writes the store, keyed by dataset.
# -----------------------------------------------------------------------------

#: What a grain's file key holds when its table came back from the recovery
#: cache or a saved config, rather than from a file in the uploader. The
#: metadata sections read an empty uploader as "the user just removed the
#: file" and detach on sight — and a restored table has no file in the
#: uploader, so without this marker the first visit to the 🗂️ Data page would
#: detach exactly what the restore brought back.
RESTORED_FILE_SIGNATURE = "restored"

#: Every dataset's tables but the selected one's, as the payloads
#: :func:`session_payloads` builds: ``{dataset: {grain: payload}}``. Payloads
#: rather than table objects so the cache can write them as they are.
DATASET_STORE_KEY = "_metadata_by_dataset"
#: Which dataset the session keys' tables belong to right now.
OWNER_KEY = "_metadata_owner"
#: Bumped on every change to the store — the cache's cheap "did it change" test,
#: since hashing every stored table on every rerun would not be cheap.
STORE_REVISION_KEY = "_metadata_store_revision"
#: The add-dataset wizard's dataset, before it has a name. Never cached.
PENDING_DATASET = "\x00pending"
#: Bumped by :func:`reset_uploads`; part of every metadata uploader's key.
UPLOAD_GENERATION_KEY = "_metadata_upload_generation"
#: The key prefix for Compare's scanpath B filters, and the picker's "same dataset"
#: answer (``compare_source.THIS_DATASET`` — not imported: `compare_source`
#: imports `app`, which imports this).
_COMPARE_PREFIX = "cmp"
_COMPARE_SAME_DATASET = SAME_DATASET
_BUILT_KEY = "_metadata_built_for_compare"


def _session_state() -> Session | None:
    """Streamlit's session state, or ``None`` outside a script run (the API,
    the CLI, a plain import)."""
    try:
        import streamlit as st

        return st.session_state
    except Exception:  # no script run context
        return None


def active(grain: Grain, prefix: str = "") -> MetadataTable | None:
    """The table of ``grain`` the filters under key ``prefix`` narrow by.

    The main pool's filters read the selected dataset's table — the one
    attached to this session. Compare mode's scanpath B (the ``cmp`` prefix)
    can come from another dataset, and then its filters must read *that*
    dataset's own table — which waits in the store — not A's; it is built from
    the stored payload once per store revision. Outside a script run (the API,
    the CLI) there is none.
    """
    session = _session_state()
    if session is None:
        return None
    try:
        live = session.get(grain.session_key)
    except Exception:  # no script run context
        return None
    other = session.get(COMPARE_SOURCE_STATE_KEY) if prefix == _COMPARE_PREFIX else None
    if (
        not other
        or other == _COMPARE_SAME_DATASET
        or str(other) == session.get(OWNER_KEY)
    ):
        return live
    payload = (_store(session).get(str(other)) or {}).get(grain)
    if not isinstance(payload, dict):
        return None
    revision = session.get(STORE_REVISION_KEY)
    built = session.get(_BUILT_KEY)
    cache_key = (str(other), grain, revision)
    if not isinstance(built, dict) or cache_key not in built:
        try:
            table = from_payload(grain, payload)
        except (ValueError, TypeError, KeyError):
            table = None
        kept = {
            k: v
            for k, v in (built or {}).items()
            if isinstance(k, tuple) and k[-1] == revision
        }
        session[_BUILT_KEY] = built = {**kept, cache_key: table}
    return built[cache_key]


def session_payloads(session: Session) -> dict[str, dict]:
    """Every attached table as its save & restore payload, keyed by grain."""
    payloads = {}
    for grain in Grain:
        payload = to_payload(session.get(grain.session_key))
        if payload is not None:
            payloads[str(grain)] = payload
    return payloads


def session_signature(session: Session) -> list:
    """A cheap content fingerprint of the attached tables.

    For the recovery cache's every-rerun "did anything change" check. Object
    identity will not do: the tables are rebuilt on every render of the Data
    page, and the participant one is re-joined on every run, so a new object
    arrives when nothing changed. The frames are small (one row per reader,
    trial or text), so hashing their content is cheap.
    """
    signature = []
    for grain in Grain:
        attached = session.get(grain.session_key)
        frame = getattr(attached, "frame", None)
        if not isinstance(frame, pd.DataFrame) or frame.empty:
            continue
        try:
            # Row hashes in row order — a sum would miss a reordered table.
            cells = pd.util.hash_pandas_object(frame, index=False).to_numpy().tobytes()
        except (TypeError, ValueError):  # unhashable cells — hash their text
            cells = frame.to_csv(index=False).encode("utf-8")
        digest = hashlib.sha256(cells).hexdigest()
        signature.append(
            [
                str(grain),
                str(getattr(attached, "source_name", "")),
                list(frame.columns),
                digest,
            ]
        )
    return signature


def mark_restored(session: Session, attached: MetadataTable) -> None:
    """Attach ``attached`` as a table with no live upload behind it.

    The recovery cache hands back a table the uploader never saw — see
    :data:`RESTORED_FILE_SIGNATURE`.
    """
    grain = attached.grain
    session[grain.session_key] = attached
    session[grain.raw_key] = attached.frame
    session[grain.file_key] = RESTORED_FILE_SIGNATURE


def restore_payloads(session: Session, payloads: object) -> int:
    """Re-attach the tables :func:`session_payloads` wrote; how many landed.

    A grain already attached in this session keeps its own table — the same
    "never overwrite what is already seeded" rule the rest of the restore
    follows — and a payload that no longer builds is skipped, not raised: a
    stale cache must never stop the app opening.
    """
    if not isinstance(payloads, dict):
        return 0
    restored = 0
    for grain in Grain:
        if session.get(grain.session_key) is not None:
            continue
        try:
            attached = from_payload(grain, payloads.get(str(grain)))
        except (ValueError, TypeError, KeyError):
            attached = None
        if attached is None:
            continue
        mark_restored(session, attached)
        restored += 1
    return restored


def upload_key(grain: Grain | str, session: Session | None = None) -> str:
    """``grain``'s uploader widget key, in the current upload generation.

    Popping an uploader's key from session state does not empty it: the browser
    still holds the file and sends it back on the next rerun, where it reads as
    a new upload — so a table attached to one dataset would re-attach itself to
    the next one opened. Only a new key gives the browser a fresh, empty uploader,
    so a dataset switch moves every uploader to a new generation.
    """
    if session is None:
        import streamlit as st

        session = st.session_state
    generation = int(session.get(UPLOAD_GENERATION_KEY) or 0)
    base = f"{grain}_metadata_upload"
    return base if generation == 0 else f"{base}_{generation}"


def reset_uploads(session: Session) -> None:
    """Empty every metadata uploader, in the browser too (:func:`upload_key`)."""
    for grain in Grain:
        session.pop(upload_key(grain, session), None)
    session[UPLOAD_GENERATION_KEY] = int(session.get(UPLOAD_GENERATION_KEY) or 0) + 1


def forget_grain(session: Session, grain: Grain) -> None:
    """Detach ``grain``'s table and forget the section's picks for its columns
    — the display name, the id-column and keep-fields picks — so the next
    table starts from its own auto-detect. The uploader is emptied separately,
    by :func:`reset_uploads`."""
    for name in (
        grain.session_key,
        grain.raw_key,
        grain.file_key,
        grain.name_key,
        grain.id_column_key,
        grain.keep_fields_key,
    ):
        session.pop(name, None)


def clear_active(session: Session) -> None:
    """Detach the selected dataset's tables from the session keys — all grains."""
    for grain in Grain:
        forget_grain(session, grain)
    reset_uploads(session)


def _store(session: Session) -> dict:
    store = session.get(DATASET_STORE_KEY)
    return dict(store) if isinstance(store, dict) else {}


def _set_store(session: Session, store: dict) -> None:
    session[DATASET_STORE_KEY] = store
    session[STORE_REVISION_KEY] = int(session.get(STORE_REVISION_KEY) or 0) + 1


def stash_active(session: Session) -> None:
    """File the session keys' tables under the dataset they belong to."""
    owner = session.get(OWNER_KEY)
    if owner is None:
        return
    store = _store(session)
    payloads = session_payloads(session)
    if payloads:
        if store.get(owner) == payloads:
            return  # unchanged since it was restored — nothing for the cache to do
        store[owner] = payloads
    elif owner not in store:
        return
    else:
        store.pop(owner)
    _set_store(session, store)


def activate_dataset(session: Session, dataset: str) -> bool:
    """Make ``dataset``'s tables the attached ones; whether anything moved.

    Called by ``app.main`` on every run with the selected dataset. When the
    selection changed, the outgoing dataset's tables are filed away, the session
    keys are cleared — section picks included, see :func:`forget_grain` — and
    the incoming dataset's are restored (marked restored, since no uploader
    holds their file). A session whose tables have no owner yet (its first run)
    adopts whatever is attached for ``dataset`` rather than clearing it.
    """
    dataset = str(dataset)
    owner = session.get(OWNER_KEY)
    if owner == dataset:
        return False
    if owner is not None:
        stash_active(session)
        clear_active(session)
    session[OWNER_KEY] = dataset
    restore_payloads(session, _store(session).get(dataset))
    return True


def pattern_rows(
    participant: object, trial: object, text_id: object = None, *, prefix: str = ""
) -> dict[str, dict[str, object]]:
    """This trial's row of every attached metadata table.

    ``{"participants": {...}, "trials": {...}, "texts": {...}}`` — only the
    tables that are attached, each with every registered field (a reader, trial
    or text the table does not mention gets ``None`` values, so the field still
    exists and a pattern naming it still validates). What
    ``export.table_pattern_fields`` turns into ``{trials.font_size}``.
    """
    ids = {
        Grain.PARTICIPANT: (participant,),
        Grain.TRIAL: (participant, trial),
        Grain.TEXT: (text_id,),
    }
    rows: dict[str, dict[str, object]] = {}
    for grain in Grain:
        table = active(grain, prefix)
        if table is None:
            continue
        key = ids[grain]
        found = table.values_for(*key) if key[-1] is not None else {}
        rows[grain.plural] = {name: found.get(name) for name in table.names}
    return rows


def begin_pending_dataset(session: Session) -> None:
    """Start the add-dataset wizard's dataset with no tables of its own."""
    store = _store(session)
    if PENDING_DATASET in store:
        store.pop(PENDING_DATASET)
        _set_store(session, store)


def adopt_pending_dataset(session: Session, dataset: str) -> None:
    """✅ Add dataset: the wizard's tables become ``dataset``'s.

    The session keys already hold them (the deferred join has just attached
    them), so this only renames who owns them — the next run's
    :func:`activate_dataset` then sees nothing to swap.
    """
    begin_pending_dataset(session)
    session[OWNER_KEY] = str(dataset)


def forget_dataset(session: Session, dataset: str) -> None:
    """A removed dataset's tables go with it."""
    dataset = str(dataset)
    store = _store(session)
    if dataset in store:
        store.pop(dataset)
        _set_store(session, store)
    if session.get(OWNER_KEY) == dataset:
        clear_active(session)
        session.pop(OWNER_KEY, None)


def rename_dataset(session: Session, old: str, new: str) -> None:
    """Move ``old``'s tables to ``new``: a drawn scanpath's draft tables go to
    the dataset it is saved as (``app._save_authored_dataset``)."""
    old, new = str(old), str(new)
    store = _store(session)
    if old in store:
        _set_store(session, {(new if k == old else k): v for k, v in store.items()})
    if session.get(OWNER_KEY) == old:
        session[OWNER_KEY] = new


def dataset_payloads(session: Session) -> dict[str, dict]:
    """Every dataset's tables, the selected one's live: ``{dataset: {grain: …}}``.

    What the recovery cache writes. The add-dataset wizard's unnamed dataset is
    left out — it is not a dataset yet, and a restart discards the wizard.
    """
    store = _store(session)
    owner = session.get(OWNER_KEY)
    if owner is not None:
        live = session_payloads(session)
        if live:
            store[owner] = live
        else:
            store.pop(owner, None)
    store.pop(PENDING_DATASET, None)
    return {name: payloads for name, payloads in store.items() if payloads}


def store_signature(session: Session) -> list:
    """A cheap fingerprint of every dataset's tables, for the cache.

    The live tables by content (:func:`session_signature` — they are rebuilt on
    every render), the rest by the store's revision counter. Empty when nothing
    is attached anywhere, which is what tells the cache to delete its file.
    """
    live = session_signature(session)
    # Deliberately not `dataset_payloads`, which serializes the live tables: this
    # runs on every rerun, and the live half is already covered by `live`.
    owner = session.get(OWNER_KEY)
    stored = any(
        tables
        for name, tables in _store(session).items()
        if name not in (owner, PENDING_DATASET)
    )
    if not live and not stored:
        return []
    return [
        ["store", int(session.get(STORE_REVISION_KEY) or 0)],
        ["owner", str(session.get(OWNER_KEY))],
        *live,
    ]


def restore_dataset_payloads(session: Session, payloads: object) -> int:
    """Put the tables :func:`dataset_payloads` wrote back in the store; how many.

    A dataset this session already holds tables for keeps its own. The selected
    dataset's go straight onto the session keys, grain by grain — one already
    attached is kept, like the rest of the restore's ``setdefault`` — and the
    others wait in the store for :func:`activate_dataset`.
    """
    datasets = payloads.get("datasets") if isinstance(payloads, dict) else None
    if not isinstance(datasets, dict):
        return 0
    store = _store(session)
    owner = session.get(OWNER_KEY)
    restored = 0
    changed = False
    for name, tables in datasets.items():
        name = str(name)
        if not isinstance(tables, dict) or name == PENDING_DATASET or name in store:
            continue
        store[name] = tables
        changed = True
        if name == owner:
            restored += restore_payloads(session, tables)
        else:
            restored += sum(
                1 for grain in Grain if isinstance(tables.get(str(grain)), dict)
            )
    if changed:
        _set_store(session, store)
    return restored
