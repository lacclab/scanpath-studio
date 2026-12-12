"""The file formats an export bundle writes its tables in.

The Export panel, the CLI's ``--table-format`` and `api.export_bundle` take the
same three words from here, and the CLI reads them without loading the app.
"""

from __future__ import annotations

from typing import Literal

#: One table file's format.
TableFileFormat = Literal["csv", "parquet"]

#: A bundle's tables: in one of the two formats, or each table in both.
ExportTableFormat = Literal["csv", "parquet", "both"]

TABLE_FORMATS: tuple[ExportTableFormat, ...] = ("csv", "parquet", "both")

#: How the Export panel names each choice.
TABLE_FORMAT_LABELS: dict[ExportTableFormat, str] = {
    "csv": "CSV",
    "parquet": "Parquet",
    "both": "Both",
}


def table_format(value: object) -> ExportTableFormat:
    """``value`` as a table format: CSV, the default, when it names none."""
    for choice in TABLE_FORMATS:
        if value == choice:
            return choice
    return "csv"


def table_files(choice: ExportTableFormat) -> list[TableFileFormat]:
    """The formats each table is written in, for a bundle's choice."""
    if choice == "both":
        return ["csv", "parquet"]
    return [choice]


def described(formats: tuple[str, ...] = TABLE_FORMATS) -> str:
    """The choices as a sentence names them: ``'csv', 'parquet' or 'both'``."""
    return f"{', '.join(map(repr, formats[:-1]))} or {formats[-1]!r}"
