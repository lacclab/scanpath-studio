"""Trace one fixation to the parsed input cells used to draw it."""

from __future__ import annotations

import json
from collections.abc import Hashable, Mapping
from typing import Any, cast

import numpy as np
import pandas as pd

from .column_names import MAPPED, ColumnNames

SOURCE_ROW = "_fixation_input_row"
SOURCE_FILE = "_fixation_input_file"
SOURCE_FILE_INDEX = "_fixation_input_file_index"
MERGED_ROWS = "_fixation_contributors"
FILE_SPANS = "scanpath_studio.input_files"
ROLES = {
    "duration_ms": "duration",
    "timestamp_ms": "timestamp",
    "x": "x",
    "y": "y",
    "word_id": "word_id",
}
INPUT_CELLS = {column: f"_fixation_input_{role}" for column, role in ROLES.items()}
PRIVATE_COLUMNS = frozenset(
    {SOURCE_ROW, SOURCE_FILE, SOURCE_FILE_INDEX, MERGED_ROWS, *INPUT_CELLS.values()}
)


def without_source_cells(frame: pd.DataFrame | None) -> pd.DataFrame | None:
    """Exclude private input cells from figures and public tables."""
    if frame is None:
        return None
    private = PRIVATE_COLUMNS.intersection(frame.columns)
    return frame.drop(columns=sorted(private)) if private else frame


def record_rows(
    target: pd.DataFrame, source: pd.DataFrame, keep: np.ndarray, *, remap: bool
) -> None:
    """Record the one-based parsed row before identity filtering or sorting."""
    if remap:
        for key in (SOURCE_ROW, SOURCE_FILE, SOURCE_FILE_INDEX, MERGED_ROWS):
            if key in source:
                target[key] = source[key].iloc[keep]
        return
    spans = source.attrs.get(FILE_SPANS, ())
    if spans and sum(count for _, count in spans) == len(source):
        # Expand the categorical codes, so each filename is stored only once.
        names = pd.Categorical([name for name, _ in spans])
        lengths = [n for _, n in spans]
        target[SOURCE_FILE] = names.repeat(lengths)[keep]
        # Source identity is the input ordinal, independent of its displayed name.
        if len(spans) > 1:
            target[SOURCE_FILE_INDEX] = np.repeat(
                np.arange(1, len(spans) + 1, dtype=np.int32), lengths
            )[keep]
        rows = np.concatenate([np.arange(1, n + 1) for _, n in spans])
        target[SOURCE_ROW] = rows[keep]
    else:
        target[SOURCE_ROW] = keep + 1


def record_cells(
    target: pd.DataFrame,
    source: pd.DataFrame,
    schema: Mapping[str, Any],
    *,
    remap: bool,
) -> None:
    """Retain only cells that normalization might change or replace."""
    from .data import declared_unit, time_unit_ms
    from .table_cleaning import missing_codes

    coded = bool(missing_codes(schema))

    for column, role in ROLES.items():
        original = INPUT_CELLS[column]
        mapped = schema.get(role)
        if not mapped or mapped not in source:
            continue
        if remap and mapped == column:
            if original in source:
                target[original] = source[original]
            continue
        values = source[mapped]
        # A remap can point at another canonical, already transformed column.
        # Its earlier raw cells, when present, name the actual source.
        if remap and mapped in INPUT_CELLS and INPUT_CELLS[mapped] in source:
            target[original] = source[INPUT_CELLS[mapped]]
        elif (
            not pd.api.types.is_numeric_dtype(values)
            or values.hasnans
            or coded
            or (
                role in ("duration", "timestamp")
                and time_unit_ms(mapped, declared_unit(schema, role)) != 1
            )
        ):
            target[original] = values.astype("string")


def _value(value: object) -> str:
    return "Blank" if pd.isna(value) else str(value)


def source_location(row: pd.Series) -> dict[str, Any]:
    """The source record, with a file only when the reader recorded its name."""
    where = row.get(SOURCE_ROW)
    file = row.get(SOURCE_FILE)
    return {
        "File": str(file) if pd.notna(file) else None,
        "Row": int(where) if pd.notna(where) else None,
    }


def merge_sources(frame: pd.DataFrame, target: Hashable, donor: Hashable) -> None:
    """Preserve chained contributions while the preprocessing table still has every row."""
    if SOURCE_ROW not in frame:
        return
    if MERGED_ROWS not in frame:
        frame[MERGED_ROWS] = pd.Series(pd.NA, index=frame.index, dtype="string")
    refs = []
    for index in (target, donor):
        existing = frame.at[index, MERGED_ROWS]
        if pd.notna(existing):
            # The column is string-typed, so a present cell holds JSON text.
            refs.extend(json.loads(cast("str", existing)))
        else:
            # The caller reached this row through `.at`, so the label names one row.
            refs.append(source_location(cast("pd.Series", frame.xs(index))))
    frame.at[target, MERGED_ROWS] = json.dumps(refs, ensure_ascii=False)


def _position_details(row: pd.Series, words: pd.DataFrame) -> dict[str, Any]:
    """Report the location separately from the study's word assignment."""
    from ..analysis.measures import assign_fixations_to_words
    from .data import PLACED_COORDINATES, recorded_fixations

    measured = recorded_fixations(row.to_frame().T)
    sources = {}
    for axis, mark in PLACED_COORDINATES.items():
        estimated = row.get(mark, False)
        if pd.notna(estimated) and estimated:
            sources[axis] = "word box"
        elif pd.isna(row.get(axis)):
            sources[axis] = "missing"
        else:
            sources[axis] = _value(row.get("position_source", "input"))
    inside = None
    if not words.empty and all(
        pd.notna(measured.iloc[0].get(axis)) for axis in ("x", "y")
    ):
        contained = assign_fixations_to_words(measured, words, overwrite=True)
        inside = _value(contained.iloc[0].get("word_id"))
    return {"coordinate_sources": sources, "containing_word": inside}


def explain(
    row: pd.Series,
    words: pd.DataFrame,
    names: ColumnNames,
    *,
    displayed: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The parsed source of one point, its normalized values and its word assignment."""
    from ..analysis.measures import assign_fixations_to_words
    from .data import FIX_WORD_ID_MAPPED, SOURCE_WORD_ID, source_time_unit

    where = source_location(row)
    rows = row.get(MERGED_ROWS)
    contributors = json.loads(rows) if isinstance(rows, str) else []
    fields = []
    for column, role in ROLES.items():
        entry = names.source(column)
        name = entry.display if entry and entry.sources else None
        cell = INPUT_CELLS[column]
        normalized = row.get(column)
        if cell in row:
            raw = _value(row[cell])
        elif column == "word_id" and SOURCE_WORD_ID in row and where["Row"] is not None:
            raw = _value(row[SOURCE_WORD_ID])
        elif entry and name and where["Row"] is not None and entry.kind == MAPPED:
            previous = {"duration_ms": "original_duration_ms", "y": "y_original"}.get(
                column, column
            )
            raw = _value(row.get(previous, normalized))
        else:
            raw = "Unavailable" if name else "—"
        unit = ""
        if role in ("duration", "timestamp") and name:
            unit = {1000: "s", 1: "ms", 0.001: "µs", 0.000001: "ns"}[
                source_time_unit(entry)
            ]
        elif role in ("x", "y") and name:
            unit = "px"
        fields.append(
            {
                "Field": column,
                "Input column": name or "—",
                "Input value": raw,
                "Input unit": unit,
                "Current value": _value(normalized),
            }
        )
    assigned = assign_fixations_to_words(row.to_frame().T, words).iloc[0].get("word_id")
    mapped = row.get(FIX_WORD_ID_MAPPED)
    if pd.notna(mapped):
        if mapped:
            method = (
                "Mapped word ID"
                if pd.notna(assigned)
                else "Mapped word ID is blank or unmatched"
            )
        else:
            method = (
                "Contained by word box"
                if pd.notna(assigned)
                else "Outside the word boxes"
            )
    else:
        method = "Assignment source unavailable for this reading"
    return {
        "location": where,
        "input_file_index": int(row[SOURCE_FILE_INDEX])
        if pd.notna(row.get(SOURCE_FILE_INDEX))
        else None,
        **_position_details(row, words),
        "contributors": contributors,
        "fields": fields,
        "word": _value(assigned),
        "assignment": method,
        "displayed": dict(displayed or {}),
    }
