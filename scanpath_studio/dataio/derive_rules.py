"""Column derivations: the import screen's *Extract IDs*, as a
script, the CLI and a dataset's recipe write it.

A rule makes columns from the text of one column, the file name in
``source_file`` unless it names another: split on a delimiter, or extracted by
a regex's named groups. :func:`parse_derive` reads the rules
``api.load_scanpath_data(derive=…)`` and ``render --derive`` take, and the lines
the import screen records, into the screen's own
:class:`~scanpath_studio.dataio.source_tables.DeriveLine`; :func:`derive_table` makes
their columns with the screen's ``derive_line``. So a rule makes the same
columns, under the same names, on every surface.
"""

from __future__ import annotations

import os
import re
import sys
import warnings
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

import pandas as pd

from .data import (
    SOURCE_FILE_COLUMN,
    pick_column,
    propose_table_schema,
    trial_mapping_columns,
)
from .data_fields import (
    PARTICIPANT_CANDIDATES,
    TEXT_ID_CANDIDATES,
    TRIAL_CANDIDATES,
    TableKind,
)
from .source_tables import (
    REGEX_MODE,
    SPLIT_MODE,
    TABLE_TITLES,
    DeriveLine,
    derive_line,
)

#: One rule as a caller writes it: a regex with named groups, read from every
#: table's file names, or a mapping with ``pattern`` or ``split`` and,
#: optionally, ``table``, ``column`` and ``lower``.
DeriveRule = str | Mapping[str, object]
#: What ``derive=`` takes: one rule, or a list of them applied in order.
DeriveLike = DeriveRule | Sequence[DeriveRule]

#: A rule's ``table``: the API's name for it, or the import screen's title.
_TABLES = {
    **{str(kind): kind for kind in TableKind},
    **{title: kind for kind, title in TABLE_TITLES.items()},
}
#: A rule's keys: the API's (``pattern`` / ``split``) and those of a line the
#: import screen records (``mode`` with ``pattern`` / ``delimiter``).
_KEYS = frozenset({"pattern", "split", "column", "lower", "table", "mode", "delimiter"})

#: The identity fields a derived column can fill, in the order they claim one.
#: A column named like a stimulus fits both the Trial ID and the Text ID, and
#: the Trial ID takes it: an empty Text ID already reads as the Trial ID.
DERIVED_ID_FIELDS = (
    ("trial", TRIAL_CANDIDATES),
    ("participant", PARTICIPANT_CANDIDATES),
    ("text_id", TEXT_ID_CANDIDATES),
)


class Derivation(NamedTuple):
    """One parsed rule: its line, and the table it reads, ``None`` for every
    table but the Words table that has the line's column. A Words file is
    often one for every reader, whose name a pattern for the readers' files
    could still match (``ia_words`` as participant ``ia``), so a rule reads it
    only when it names it.

    A ``recorded`` rule is a line the import screen applied, replayed from a
    setup file or a dataset's recipe: it makes what the screen made, so a line
    the screen passed over (no pattern yet, a column the table lacks) is passed
    over here too, without the checks a rule written for a script gets."""

    table: TableKind | None
    line: DeriveLine
    recorded: bool = False


class Derived(NamedTuple):
    """A table after its rules: the frame, the columns they made, the lines
    that made columns, which rules (by position) read this table, and, by the
    rule's position, what a rule for every table whose pattern matched none
    of its values missed, or the column a recorded line read that the table
    lacks."""

    frame: pd.DataFrame
    columns: list[str]
    lines: tuple[DeriveLine, ...]
    used: frozenset[int]
    missed: Mapping[int, str]


def parse_derive(derive: object) -> tuple[Derivation, ...]:
    """``derive`` as :class:`Derivation` s, in order. Raises ``ValueError``
    for a rule that is not one, naming what is wrong with it."""
    if derive is None:
        return ()
    rules = [derive] if isinstance(derive, (str, Mapping)) else derive
    if not isinstance(rules, Sequence):
        raise ValueError(
            "derive= takes a regex, a rule as a dict, or a list of them, "
            f"not {type(derive).__name__}."
        )
    return tuple(p for rule in rules if (p := _parse_rule(rule)) is not None)


def _parse_rule(rule: object) -> Derivation | None:
    """``rule`` parsed, or ``None`` for a recorded line that makes nothing."""
    if isinstance(rule, Mapping) and "mode" in rule:
        return _recorded_rule(rule)
    if isinstance(rule, str):
        return Derivation(None, _regex_line(rule, SOURCE_FILE_COLUMN, lower=False))
    if not isinstance(rule, Mapping):
        raise ValueError(
            f"A derive rule is a regex or a dict, not {type(rule).__name__}."
        )
    if unknown := sorted(map(str, set(rule) - _KEYS)):
        raise ValueError(
            f"Unknown derive rule key(s): {', '.join(unknown)}. A rule takes "
            "pattern or split, and optionally table, column and lower."
        )
    column = rule.get("column", SOURCE_FILE_COLUMN)
    if not isinstance(column, str) or not column:
        raise ValueError("A derive rule's column must be a column name.")
    lower = rule.get("lower", False)
    if not isinstance(lower, bool):
        raise ValueError("A derive rule's lower must be true or false.")
    table = _rule_table(rule.get("table"))
    if "split" in rule:
        return Derivation(table, _split_line(rule, column))
    pattern = rule.get("pattern")
    if not isinstance(pattern, str):
        raise ValueError(
            "A derive rule needs a pattern (a regex with named groups) or a "
            "split (a delimiter)."
        )
    return Derivation(table, _regex_line(pattern, column, lower=lower))


def _recorded_rule(rule: Mapping[str, object]) -> Derivation | None:
    """A line the import screen recorded (``mode``, ``column``, ``delimiter``
    or ``pattern``, ``lower``, ``table`` by its title), or ``None`` when the
    screen would make nothing of it: a regex line with no usable pattern."""
    mode, column = rule.get("mode"), rule.get("column", SOURCE_FILE_COLUMN)
    table = _rule_table(rule.get("table"))
    if not isinstance(column, str) or mode not in (SPLIT_MODE, REGEX_MODE):
        raise ValueError(f"Unsupported column derivation: {dict(rule)!r}.")
    if mode == SPLIT_MODE:
        delimiter = rule.get("delimiter") or "_"
        line = DeriveLine(SPLIT_MODE, column, delimiter=str(delimiter))
        return Derivation(table, line, recorded=True)
    pattern = rule.get("pattern")
    try:
        usable = isinstance(pattern, str) and bool(re.compile(pattern).groupindex)
    except re.error:
        usable = False
    if not usable:
        return None
    line = DeriveLine(
        REGEX_MODE, column, pattern=str(pattern), lower=bool(rule.get("lower"))
    )
    return Derivation(table, line, recorded=True)


def _rule_table(value: object) -> TableKind | None:
    if value is None:
        return None
    if isinstance(value, str) and value in _TABLES:
        return _TABLES[value]
    raise ValueError(
        f"A derive rule's table is words, fixations or raw_gaze, not {value!r}."
    )


def _split_line(rule: Mapping[str, object], column: str) -> DeriveLine:
    if "pattern" in rule:
        raise ValueError("A derive rule takes a pattern or a split, not both.")
    delimiter = rule.get("split")
    if not isinstance(delimiter, str) or not delimiter:
        raise ValueError("A derive rule's split must be text, such as '_'.")
    return DeriveLine(SPLIT_MODE, column, delimiter=delimiter)


def _regex_line(pattern: str, column: str, *, lower: bool) -> DeriveLine:
    try:
        compiled = re.compile(pattern)
    except re.error as exc:
        raise ValueError(f"derive pattern {pattern!r} is not a regex: {exc}.") from exc
    if not compiled.groupindex:
        raise ValueError(
            f"derive pattern {pattern!r} has no named group, so it makes no "
            r"column. Name each part to keep, as in (?P<participant>[^_]+)_."
        )
    return DeriveLine(REGEX_MODE, column, pattern=pattern, lower=lower)


def derive_table(
    frame: pd.DataFrame, kind: TableKind, rules: Sequence[Derivation]
) -> Derived:
    """``frame``, ``kind``'s table, with the columns ``rules`` make, each rule
    reading those made before it.

    A rule for every table passes over the Words table, a table without its
    column, and one whose values its pattern matches none of: one pattern for
    the fixations' file names passes over the raw gaze's. A rule for this
    table raises ``ValueError`` instead."""
    existing = set(frame.columns)
    made: list[str] = []
    lines: list[DeriveLine] = []
    used: set[int] = set()
    missed: dict[int, str] = {}
    for index, rule in enumerate(rules):
        if rule.table != kind and (rule.table is not None or kind is TableKind.WORDS):
            continue
        if rule.line.column not in frame.columns:
            if rule.recorded and rule.table is not None:
                # Passed over, as the import screen does; said, for a replay.
                missed[index] = f"{rule.line.column!r} in the {_noun(kind)} table"
            if rule.table is None or rule.recorded:
                continue
            raise ValueError(
                f"derive: the {_noun(kind)} table has no {rule.line.column!r} "
                "column to read."
            )
        if (miss := _rule_misses(frame, kind, rule)) is not None:
            missed[index] = miss
            continue
        used.add(index)
        frame, new = derive_line(frame, rule.line, existing)
        existing.update(new)
        made += new
        if new:
            lines.append(rule.line)
    return Derived(frame, made, tuple(lines), frozenset(used), missed)


def check_all_used(
    rules: Sequence[Derivation], tables: Mapping[TableKind, Derived]
) -> None:
    """Warn of a rule for every table that none of the loaded ``tables`` has
    the column of, or whose pattern matches none of their values: it made
    nothing. A warning, not an error, as the rule may be meant for a table the
    other loader reads, so one list serves ``load_scanpath_data`` and
    ``load_raw_gaze``; a rule for one table is that table's loader's. A line
    the import screen saved warns when its table lacks the column it reads."""
    used = {index for table in tables.values() for index in table.used}
    for index, rule in enumerate(rules):
        misses = [t.missed[index] for t in tables.values() if index in t.missed]
        if rule.recorded and misses:
            # A saved import's line for a table these files lack the column of.
            _warn(
                f"derive: the import screen's line reading {'; '.join(misses)} "
                "made no column: there is no such column."
            )
        if index in used or rule.recorded or rule.table is not None:
            continue
        what = rule.line.pattern if rule.line.mode == REGEX_MODE else "the split"
        if misses:
            # Matched nowhere here: perhaps the other loader's table.
            _warn(
                f"derive: {what!r} matches none of "
                + "; nor ".join(misses)
                + ", so it made no column there."
            )
        elif rule.line.column == SOURCE_FILE_COLUMN:
            _warn(
                f"derive: {what!r} made no column: no table here was read from "
                "files, and only those have source_file (a data frame has its "
                "own columns alone)."
            )
        else:
            _warn(
                f"derive: {what!r} made no column: no table here has {rule.line.column!r}."
            )


def _rule_misses(frame: pd.DataFrame, kind: TableKind, rule: Derivation) -> str | None:
    """What ``rule``'s pattern missed when it matches none of ``frame``'s
    values (:func:`_unmatched`), for a rule for every table; ``ValueError``
    for a rule for this one. A split, or a recorded line, misses nothing."""
    if rule.line.mode != REGEX_MODE or rule.recorded:
        return None
    miss = _unmatched(frame, kind, rule.line)
    if miss is not None and rule.table is not None:
        raise ValueError(f"derive: {rule.line.pattern!r} matches none of {miss}.")
    return miss


def _unmatched(frame: pd.DataFrame, kind: TableKind, line: DeriveLine) -> str | None:
    """What a pattern that matches none of the values it reads missed, said
    as the values (``"the words table's source_file values, such as
    'words'"``), else ``None``, warning of a pattern that misses some (their
    rows get no value) or names a column the table already has (the column is
    kept, the group not extracted)."""
    pattern = str(line.pattern)
    compiled = re.compile(pattern)
    table = _noun(kind)
    values = frame[line.column].dropna().astype(str).drop_duplicates()
    missed = values[[compiled.search(v) is None for v in values]]
    examples = ", ".join(repr(v) for v in missed.head(3))
    if not values.empty and len(missed) == len(values):
        return f"the {table} table's {line.column} values, such as {examples}"
    if taken := [g for g in compiled.groupindex if g in frame.columns]:
        _warn(
            f"derive: the {table} table already has {', '.join(taken)}, so the "
            "pattern's group(s) of that name were not extracted. Rename the "
            "group(s) to extract them."
        )
    if missed.empty:
        return None
    _warn(
        f"derive: {pattern!r} does not match {len(missed)} of the {table} "
        f"table's {len(values)} {line.column} values, such as {examples}; "
        "their rows get no value."
    )
    return None


#: The package's own folder: a warning names the first frame outside it.
_PACKAGE = str(Path(__file__).resolve().parents[1]) + os.sep


def _warn(message: str) -> None:
    """Warn as from the caller's own code, the first frame outside the
    package, however deep in it the warning is raised."""
    level, frame = 2, sys._getframe(1)
    while frame is not None and frame.f_code.co_filename.startswith(_PACKAGE):
        frame, level = frame.f_back, level + 1
    warnings.warn(message, UserWarning, stacklevel=level)


def _noun(kind: TableKind) -> str:
    return {TableKind.RAW_GAZE: "raw gaze"}.get(kind, str(kind))


def derived_id_fields(columns: Iterable[str]) -> dict[str, str]:
    """``{field: column}``: the identity fields ``columns`` are detected as, by
    the candidate names a file's columns are, one column to one field."""
    header = pd.DataFrame(columns=list(dict.fromkeys(columns)))
    fields: dict[str, str] = {}
    for field, candidates in DERIVED_ID_FIELDS:
        column = pick_column(header, candidates)
        if column is not None and column not in fields.values():
            fields[field] = column
    return fields


def fill_derived_ids(
    schema: Mapping[str, object],
    columns: Iterable[str],
    fields: Iterable[str] | None = None,
) -> dict[str, object]:
    """``schema`` with each empty identity field that a derived column in
    ``columns`` is named like filled with it, as **Apply** fills the import
    screen's. A field that names a column is kept, and a column another
    identity field already names is not used twice. ``fields`` are the
    table's fields, for a mapping that leaves some out; without it only the
    fields ``schema`` names are filled."""
    out = dict(schema)
    fields = set(out if fields is None else fields)
    in_use = {
        column
        for field, _candidates in DERIVED_ID_FIELDS
        for column in trial_mapping_columns(out.get(field) or [])
    }
    for field, column in derived_id_fields(columns).items():
        if field not in fields or out.get(field) or column in in_use:
            continue
        out[field] = column
        in_use.add(column)
    return out


def derived_schema(
    schema: Mapping[str, object] | None, derived: Derived, kind: str
) -> dict[str, Any]:
    """``schema``, else the mapping auto-detection proposes, for a table
    ``derived`` made columns in, its empty identity fields filled with derived
    columns named like them, as the import screen's **Apply** fills them."""
    if schema is None:
        schema = propose_table_schema(derived.frame, kind)
    if not derived.columns:
        return dict(schema)
    fields = propose_table_schema(derived.frame.iloc[:0, :0], kind)
    return fill_derived_ids(schema, derived.columns, fields)


def api_rule(line: Mapping[str, object]) -> dict[str, object] | None:
    """A recorded line as a script writes it, with only what differs from the
    defaults; ``None`` for one that makes nothing."""
    parsed = _parse_rule(line)
    if parsed is None:
        return None
    rule: dict[str, object] = {}
    if parsed.table is not None:
        rule["table"] = str(parsed.table)
    if parsed.line.column != SOURCE_FILE_COLUMN:
        rule["column"] = parsed.line.column
    if parsed.line.mode == SPLIT_MODE:
        rule["split"] = parsed.line.delimiter
    else:
        rule["pattern"] = parsed.line.pattern
    if parsed.line.lower:
        rule["lower"] = True
    return rule
