"""The column choices a setup carries, independent of the form editing them.

A document holds schemas by table. Only its reader and writer need the
released flat names. The Add form also needs lists for identity pickers,
even when the saved field names just one column.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .data_fields import (
    ALTERNATIVES,
    DROP_REPEATED_KEY,
    FIELDS,
    HEADER_KEY,
    MISSING_CODES_KEY,
    TABLE_SETTING_KEYS,
    UNIT_KEYS,
    Place,
    TableKind,
)
from .table_cleaning import as_setting

BOX_FORMAT_EDGES = "Edges"
BOX_FORMAT_ORIGIN = "Origin + size"
_PREFIXES = {
    TableKind.WORDS: "col_map_words",
    TableKind.FIXATIONS: "col_map_fix",
    TableKind.RAW_GAZE: "col_map_raw_gaze",
}
_FIELDS = {
    kind: {f.key for f in fields if f.place != Place.RESOLVED}
    | UNIT_KEYS[kind]
    | TABLE_SETTING_KEYS
    for kind, fields in FIELDS.items()
}
_FIELDS[TableKind.WORDS].add("box_format")
_LEGACY_TRIAL = "col_map_trial_unified"


def _word_box(schema: dict[str, Any]) -> None:
    """Retain only the coordinates belonging to the selected box format."""
    groups = ALTERNATIVES[TableKind.WORDS].groups
    edges, origin = groups["edges"], groups["origin"]
    box = schema.get("box_format")
    if not box:
        if any(schema.get(key) for key in edges):
            box = BOX_FORMAT_EDGES
        elif any(schema.get(key) for key in origin):
            box = BOX_FORMAT_ORIGIN
        else:
            return
        schema["box_format"] = box
    if box in (BOX_FORMAT_EDGES, BOX_FORMAT_ORIGIN):
        for key in origin if box == BOX_FORMAT_EDGES else edges:
            schema.pop(key, None)


def _drop_unset(schema: dict[str, Any]) -> None:
    """Leave out the table settings that change nothing, and hold the
    missing-value codes as numbers: the form edits them as text."""
    codes = schema.get(MISSING_CODES_KEY)
    if isinstance(codes, (list, tuple)):
        schema[MISSING_CODES_KEY] = as_setting(codes)
    for key in TABLE_SETTING_KEYS & schema.keys():
        value = schema[key]
        if (
            value in (None, "", [])
            or (key == DROP_REPEATED_KEY and value is False)
            or (key == HEADER_KEY and value is True)
        ):
            del schema[key]


def _choice(value: object) -> list[str]:
    if not value:
        return []
    return list(value) if isinstance(value, (list, tuple)) else [str(value)]


@dataclass(frozen=True)
class MappingDocument:
    tables: dict[TableKind, dict[str, Any]]
    legacy_trial: Any = None

    @classmethod
    def from_schemas(cls, schemas: Mapping[str, Any]) -> MappingDocument:
        """Copy only mapped fields and settings. Keep editor scaffolding out."""
        tables: dict[TableKind, dict[str, Any]] = {}
        for kind, fields in _FIELDS.items():
            schema = schemas.get(kind.value)
            if not isinstance(schema, Mapping):
                continue
            result = {k: v for k, v in schema.items() if k in fields}
            if kind == TableKind.WORDS:
                _word_box(result)
            _drop_unset(result)
            if result:
                tables[kind] = result
        return cls(tables)

    @classmethod
    def read(cls, values: Mapping[Any, Any]) -> MappingDocument:
        """Read a released setup or the Add form's current answers."""
        schemas = {
            kind.value: {
                key: values[wire]
                for key in sorted(_FIELDS[kind])
                if (wire := f"{prefix}_{key}") in values
            }
            for kind, prefix in _PREFIXES.items()
        }
        return cls(cls.from_schemas(schemas).tables, values.get(_LEGACY_TRIAL))

    def keys_for_setup(
        self, *, for_add: bool = False, clear: bool = False
    ) -> dict[str, Any]:
        """Keep the file spellings, adapting single columns for Add's multiselects.

        With ``clear``, a table setting the document leaves out comes back as
        ``None``, so that applying it turns off one an earlier setup set."""
        result: dict[str, Any] = {}
        if clear:
            result = {
                f"{_PREFIXES[kind]}_{key}": None
                for kind in self.tables
                for key in sorted(TABLE_SETTING_KEYS)
            }
        for kind, schema in self.tables.items():
            for key, value in schema.items():
                if key == "trial":
                    value = _choice(value)
                elif key in ("participant", "text_id") and kind != TableKind.RAW_GAZE:
                    choices = _choice(value)
                    if for_add or len(choices) > 1:
                        value = choices
                    else:
                        value = choices[0] if choices else None
                result[f"{_PREFIXES[kind]}_{key}"] = value
        if self.legacy_trial is not None:
            result[_LEGACY_TRIAL] = self.legacy_trial
        return result
