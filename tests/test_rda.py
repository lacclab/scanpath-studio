"""The R data reader (`scanpath_studio.dataio.rda`).

The files are written with `tests.rda_fixtures`, since no R runs in CI;
`tests/test_r_files.py` reads files R itself wrote.
"""

from __future__ import annotations

import gzip
import lzma
import math

import numpy as np
import pandas as pd
import pytest

from scanpath_studio.dataio.rda import RDataError, _number_text, read_rda
from tests.rda_fixtures import (
    NA_INT,
    NA_REAL,
    Writer,
    factor_col,
    frame_file,
    int_col,
    lgl_col,
    real_col,
    save,
    str_col,
)


class TestADataFrame:
    def test_every_column_type_comes_back_as_pandas_reads_it(self, tmp_path):
        path = frame_file(
            tmp_path,
            {
                "id": int_col([1, 2, 3]),
                "x": real_col([0.5, NA_REAL, 2.25]),
                "who": str_col(["en_1", None, "he_2"]),
                "ok": lgl_col([1, 0, 1]),
                "lab": factor_col([2, 1, NA_INT], ["en", "he"]),
            },
        )
        frame = read_rda(path)["df"]
        assert list(frame.columns) == ["id", "x", "who", "ok", "lab"]
        assert frame["id"].dtype == np.int32
        assert frame["id"].tolist() == [1, 2, 3]
        assert frame["x"].iloc[0] == 0.5 and math.isnan(frame["x"].iloc[1])
        assert frame["who"].iloc[0] == "en_1" and pd.isna(frame["who"].iloc[1])
        assert frame["ok"].tolist() == [True, False, True]
        assert isinstance(frame["lab"].dtype, pd.CategoricalDtype)
        assert frame["lab"].iloc[0] == "he" and pd.isna(frame["lab"].iloc[2])

    def test_missing_integers_and_logicals_become_nullable(self, tmp_path):
        path = frame_file(
            tmp_path,
            {"n": int_col([4, NA_INT]), "b": lgl_col([NA_INT, 1])},
        )
        frame = read_rda(path)["df"]
        assert str(frame["n"].dtype) == "Int32"
        assert frame["n"].iloc[0] == 4 and pd.isna(frame["n"].iloc[1])
        assert str(frame["b"].dtype) == "boolean"
        assert pd.isna(frame["b"].iloc[0]) and bool(frame["b"].iloc[1])

    def test_latin1_strings_are_decoded_as_latin1(self, tmp_path):
        path = frame_file(tmp_path, {"w": str_col(["Größe"], latin1=True)})
        assert read_rda(path)["df"]["w"].iloc[0] == "Größe"

    def test_the_compact_row_names_r_writes_give_the_row_count(self, tmp_path):
        path = frame_file(tmp_path, {"id": int_col([7, 8, 9, 10])}, rows="altrep")
        assert len(read_rda(path)["df"]) == 4

    @pytest.mark.parametrize("compress", [gzip.compress, lzma.compress, bytes])
    def test_every_compression_save_writes_is_read(self, tmp_path, compress):
        path = save(
            tmp_path,
            {"df": lambda w: w.data_frame({"id": int_col([1])})},
            compress=compress,
        )
        assert read_rda(path)["df"]["id"].tolist() == [1]

    def test_version_2_files_are_read(self, tmp_path):
        path = save(
            tmp_path,
            {"df": lambda w: w.data_frame({"id": int_col([5])})},
            version=2,
        )
        assert read_rda(path)["df"]["id"].tolist() == [5]

    def test_several_objects_come_back_by_name(self, tmp_path):
        path = save(
            tmp_path,
            {
                "a": lambda w: w.data_frame({"id": int_col([1])}),
                "b": lambda w: w.reals([1.5, 2.5]),
            },
        )
        objects = read_rda(path)
        assert set(objects) == {"a", "b"}
        assert objects["b"].tolist() == [1.5, 2.5]


class TestWhatRWritesForADataFrame:
    def test_repeated_attribute_names_are_references(self, tmp_path):
        """R writes ``class`` and ``levels`` once and refers back to them, so
        every real data frame with two factors holds references."""
        path = frame_file(
            tmp_path,
            {
                "a": factor_col([1, 2], ["x", "y"]),
                "b": factor_col([2, 2], ["p", "q"]),
            },
        )
        frame = read_rda(path)["df"]
        assert frame["a"].tolist() == ["x", "y"]
        assert frame["b"].tolist() == ["q", "q"]

    def test_wrapped_and_deferred_vectors_read_as_their_values(self, tmp_path):
        path = frame_file(
            tmp_path,
            {
                "r": (lambda w: w.wrapped_reals([1.5, 2.5]), [1.5, 2.5]),
                "s": (lambda w: w.deferred_strings([7, NA_INT]), [7, NA_INT]),
            },
        )
        frame = read_rda(path)["df"]
        assert frame["r"].tolist() == [1.5, 2.5]
        assert frame["s"].iloc[0] == "7" and pd.isna(frame["s"].iloc[1])


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (100000.0, "1e+05"),
        (123456.0, "123456"),
        (0.0001, "1e-04"),
        (0.00012, "0.00012"),
        (1 / 3, "0.333333333333333"),
        (-2.5, "-2.5"),
        (0.0, "0"),
        (3e5, "3e+05"),
        (math.inf, "Inf"),
    ],
)
def test_a_number_turned_into_text_is_written_as_r_writes_it(value, text):
    assert _number_text(value) == text


class TestWhatItRefuses:
    def test_a_file_that_is_not_r_data(self, tmp_path):
        path = tmp_path / "x.rda"
        path.write_bytes(gzip.compress(b"not R at all"))
        with pytest.raises(RDataError, match="not an R data"):
            read_rda(path)

    def test_an_asciisave(self, tmp_path):
        path = tmp_path / "x.rda"
        path.write_bytes(b"RDA3\nA\n3\n")
        with pytest.raises(RDataError):
            read_rda(path)

    def test_an_object_of_a_kind_r_does_not_save(self, tmp_path):
        path = save(tmp_path, {"e": lambda w: w.flags(99)})
        with pytest.raises(RDataError, match="Unsupported R object type 99"):
            read_rda(path)

    def test_a_truncated_file(self, tmp_path):
        whole = Writer().file({"df": lambda w: w.data_frame({"x": real_col([1.0])})})
        path = tmp_path / "x.rda"
        path.write_bytes(whole[:-12])
        with pytest.raises(RDataError, match="damaged|ends early"):
            read_rda(path)

    @pytest.mark.parametrize("compress", [gzip.compress, lzma.compress])
    def test_a_compressed_file_cut_short(self, tmp_path, compress):
        whole = compress(
            Writer().file({"df": lambda w: w.data_frame({"x": real_col([1.0] * 50)})})
        )
        path = tmp_path / "x.rda"
        path.write_bytes(whole[: len(whole) // 2])
        with pytest.raises(RDataError, match="damaged"):
            read_rda(path)
