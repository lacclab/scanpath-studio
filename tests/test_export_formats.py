"""The export bundle's table formats: one vocabulary on every surface."""

from __future__ import annotations

import typing

import pytest

from scanpath_studio import cli
from scanpath_studio.figures.export_formats import (
    TABLE_FORMAT_LABELS,
    TABLE_FORMATS,
    ExportTableFormat,
    described,
    table_files,
    table_format,
)


def test_the_choices_are_the_types():
    assert TABLE_FORMATS == typing.get_args(ExportTableFormat)
    assert TABLE_FORMAT_LABELS.keys() == set(TABLE_FORMATS)
    assert described() == "'csv', 'parquet' or 'both'"


@pytest.mark.parametrize(
    ("choice", "files"),
    [("csv", ["csv"]), ("parquet", ["parquet"]), ("both", ["csv", "parquet"])],
)
def test_each_choice_writes_its_files(choice, files):
    assert table_format(choice) == choice
    assert table_files(choice) == files


@pytest.mark.parametrize("stored", [None, "", "xlsx", "CSV", 3])
def test_a_value_that_names_no_format_reads_as_csv(stored):
    """The panel reads its choice back from the session, where a cleared
    control leaves None; the bundle then writes CSV."""
    assert table_format(stored) == "csv"


def test_the_cli_offers_the_same_choices(tmp_path, capsys):
    with pytest.raises(SystemExit) as raised:
        cli.main(
            ["export", "--sample", "-o", str(tmp_path / "b.zip")]
            + ["--table-format", "xlsx"]
        )
    assert raised.value.code == 2
    # Python versions differ on whether argparse quotes each choice.
    err = capsys.readouterr().err.replace("'", "")
    assert "choose from csv, parquet, both" in err
    assert list(tmp_path.iterdir()) == []
