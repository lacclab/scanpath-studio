"""R data files (.rda, .RData, .rds) read as tables: `scanpath_studio.dataio.r_files`.

The files in ``fixtures/r`` were written by R itself (``make.R`` there); the
rest are built with `tests.rda_fixtures`.
"""

from __future__ import annotations

import gzip
import io
import warnings
import zipfile
from pathlib import Path

import pandas as pd
import pytest

import scanpath_studio as sps
from scanpath_studio.dataio import r_files
from scanpath_studio.dataio.data import (
    TableReadError,
    pop_read_notes,
    read_table,
    read_table_columns,
    read_tables,
    zip_member_split,
)
from scanpath_studio.dataio.rda import RDataError, read_r_data, read_rda
from tests.rda_fixtures import (
    VECSXP,
    Writer,
    factor_col,
    int_col,
    real_col,
    save,
    str_col,
)

R_WRITTEN = Path(__file__).parent / "fixtures" / "r"
_COLUMNS = [
    "uniform_id",
    "trialid",
    "itemid",
    "fixid",
    "start",
    "dur",
    "xs",
    "ys",
    "ianum",
    "ia",
    "blink",
    "day",
    "at",
    "big",
]


def _upload(name: str, *, as_name: str | None = None) -> io.BytesIO:
    file = io.BytesIO((R_WRITTEN / name).read_bytes())
    file.name = as_name or name
    return file


def _fixation_columns(n: int = 2, first: int = 1) -> dict:
    return {
        "trialid": real_col([1.0] * n),
        "fixid": int_col(list(range(first, first + n))),
        "dur": real_col([200.0] * n),
        "xs": real_col([10.0] * n),
        "ys": real_col([20.0] * n),
    }


def _list_of(**items):
    """A writer of an R list with names."""

    def write(w: Writer) -> None:
        w.flags(VECSXP, attr=True)
        w.int(len(items))
        for item in items.values():
            item(w)
        w.attributes({"names": lambda w: w.strings(list(items))})

    return write


def _written_by_windows(folder: Path, text: bytes, encoding: bytes | None) -> Path:
    """A table holding ``text`` as R on Windows wrote it before 4.2: marked with
    no encoding, which a version 3 file names once at its start."""
    placeholder = b"x" * len(text)
    columns = {"w": str_col([placeholder.decode()]), "n": int_col([1])}
    writer = Writer()
    data = writer.file(
        {"df": lambda w: w.data_frame(columns)}, version=3 if encoding else 2
    )
    if encoding:
        size = (5).to_bytes(4, "big")
        named = len(encoding).to_bytes(4, "big") + encoding
        data = data.replace(size + b"UTF-8", named, 1)
    unmarked = (9).to_bytes(4, "big") + len(text).to_bytes(4, "big")
    marked = (9 | 8 << 12).to_bytes(4, "big") + len(text).to_bytes(4, "big")
    assert marked + placeholder in data
    path = folder / "windows.RData"
    path.write_bytes(data.replace(marked + placeholder, unmarked + text))
    return path


@pytest.fixture(autouse=True)
def _nothing_kept(monkeypatch):
    monkeypatch.setattr(r_files, "_KEPT", r_files._Kept())


class TestFilesRWrote:
    def test_a_data_frame_reads_as_its_csv_would(self):
        frame = read_table(R_WRITTEN / "fixations.rds")
        assert list(frame.columns) == _COLUMNS
        assert frame["uniform_id"].tolist() == ["en_1"] * 3 + ["he_2"] * 3
        assert not isinstance(frame["uniform_id"].dtype, pd.CategoricalDtype)
        # R's numbers are doubles unless told otherwise: 1, never 1.0.
        assert frame["trialid"].dtype.kind == "i"
        assert frame["dur"].tolist()[:2] == [200, 180] and pd.isna(frame["dur"][2])
        assert frame["ia"].tolist()[:4] == ["The", "café", '"q"', "שלום"]
        assert pd.isna(frame["ia"][4])
        assert frame["blink"].tolist()[:2] == [True, False]
        assert frame["day"][1] == pd.Timestamp("2024-03-02")
        assert frame["at"][5] == pd.Timestamp("2024-03-01 10:00:05")
        assert frame["big"][0] == 9007199254740993

    @pytest.mark.parametrize("name", ["data_table.rds", "readr.rds", "nested.rds"])
    def test_what_packages_hang_on_a_table_does_not_matter(self, name):
        frame = read_table(R_WRITTEN / name)[_COLUMNS]
        plain = read_table(R_WRITTEN / "fixations.rds")
        # A CSV read by readr holds `big` as a rounded double.
        same = [c for c in _COLUMNS if c != "big"]
        pd.testing.assert_frame_equal(frame[same], plain[same], check_dtype=False)

    def test_columns_of_lists_and_matrices_are_left_out_and_named(self):
        frame = read_table(R_WRITTEN / "nested.rds")
        assert list(frame.columns) == _COLUMNS
        (note,) = pop_read_notes(frame)
        assert "“samples”, “box”" in note

    @pytest.mark.parametrize(
        ("kind", "read", "left_out"),
        [("fixations", "fixations", "words"), ("words", "words", "fixations")],
    )
    def test_a_workspace_gives_each_table_its_own(self, kind, read, left_out):
        frame = read_table(_upload("workspace.RData"), kind=kind)
        alone = read_rda(R_WRITTEN / "workspace.RData")[read]
        assert list(frame.columns) == list(alone.columns)
        assert len(frame) == len(alone)
        assert pop_read_notes(frame) == [
            f"Read “{read}” from this R file and left out “{left_out}”."
        ]
        header = read_table_columns(_upload("workspace.RData"), kind=kind)
        assert header == list(frame.columns)

    def test_a_list_of_one_table_per_participant_is_one_table(self):
        frame = read_tables([_upload("list.rds")], kind="fixations")
        assert frame["source_file"].tolist() == ["en_1"] * 3 + ["he_2"] * 3
        assert pop_read_notes(frame) == [
            "Read “en_1”, “he_2” from this R file as one table."
        ]
        plain = read_table(R_WRITTEN / "fixations.rds")
        assert frame["xs"].equals(plain["xs"])

    def test_no_table_and_a_text_file_say_what_to_do_in_r(self):
        with pytest.raises(TableReadError, match=r"no data frame.*saveRDS"):
            read_tables([_upload("vector.rds")])
        with pytest.raises(TableReadError, match="without ascii = TRUE"):
            read_tables([_upload("ascii.rds")])


class TestWhichTable:
    def test_different_tables_of_one_kind_are_not_guessed_between(self, tmp_path):
        other = {**_fixation_columns(), "note": str_col(["a", "b"])}
        path = save(
            tmp_path,
            {
                "all": lambda w: w.data_frame(_fixation_columns()),
                "noted": lambda w: w.data_frame(other),
            },
        )
        with pytest.raises(RDataError, match=r"several tables \(“all”, “noted”\)"):
            read_table(path, kind="fixations")

    def test_a_copy_of_a_table_is_not_added_to_it(self, tmp_path):
        """A filtered copy beside the table it came from is common in a
        workspace, and reading both would count every fixation twice."""
        table = lambda w: w.data_frame(_fixation_columns())
        path = save(tmp_path, {"fix": table, "fix_clean": table})
        with pytest.raises(RDataError, match=r"several tables \(“fix”, “fix_clean”\)"):
            read_table(path, kind="fixations")

    def test_a_table_comes_before_the_copy_a_plot_holds(self, tmp_path):
        table = lambda w: w.data_frame(_fixation_columns())
        path = save(tmp_path, {"plot": _list_of(data=table), "fix": table})
        frame = read_table(path, kind="fixations")
        assert len(frame) == 2
        assert pop_read_notes(frame) == [
            "Read “fix” from this R file and left out “plot$data”."
        ]

    def test_an_empty_column_takes_the_type_its_other_tables_give(self, tmp_path):
        one = {**_fixation_columns(), "note": str_col([None, None])}
        two = {**_fixation_columns(first=3), "note": str_col(["a", "b"])}
        both = _list_of(
            one=lambda w: w.data_frame(one), two=lambda w: w.data_frame(two)
        )
        frame = read_table(save(tmp_path, {"both": both}), kind="fixations")
        assert frame["fixid"].tolist() == [1, 2, 3, 4]
        assert frame["note"].isna().tolist() == [True, True, False, False]

    def test_readers_stay_apart_when_their_files_name_tables_alike(self):
        files = [
            _upload("list.rds", as_name="monday.rds"),
            _upload("list.rds", as_name="friday.rds"),
        ]
        frame = read_tables(files, kind="fixations")
        assert frame["source_file"].drop_duplicates().tolist() == [
            "monday/en_1",
            "monday/he_2",
            "friday/en_1",
            "friday/he_2",
        ]

    def test_another_table_is_the_one_neither_fixations_nor_words(self, tmp_path):
        people = {"uniform_id": str_col(["en_1"]), "age": int_col([31])}
        path = save(
            tmp_path,
            {
                "fix": lambda w: w.data_frame(_fixation_columns()),
                "people": lambda w: w.data_frame(people),
            },
        )
        assert list(read_table(path).columns) == ["uniform_id", "age"]
        assert read_table_columns(path) == ["uniform_id", "age"]

    def test_a_zip_of_r_files_is_read_like_one_of_text(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            for name in ("a/fixations.rds", "b/fixations.rds"):
                zf.writestr(name, (R_WRITTEN / "fixations.rds").read_bytes())
            zf.writestr("workspace.RData", (R_WRITTEN / "workspace.RData").read_bytes())
        buf.name = "r.zip"
        frame = read_table(buf, kind="fixations")
        assert len(frame) == 18 and frame["source_file"].nunique() == 3
        assert "xs" in read_table_columns(buf, kind="fixations")

    def test_a_table_of_unknown_columns_is_not_passed_over(self, tmp_path):
        """A model's copy of some recognized columns is no reason to leave out
        the table a person sees."""
        own = {"reader": str_col(["a"]), "px": real_col([1.0]), "ms": int_col([2])}
        model = _list_of(model=lambda w: w.data_frame(_fixation_columns()))
        path = save(tmp_path, {"raw_fix": lambda w: w.data_frame(own), "m": model})
        with pytest.raises(RDataError, match=r"\(“raw_fix”, “m\$model”\)"):
            read_table(path, kind="fixations")

    def test_a_metadata_read_never_takes_a_models_copy(self, tmp_path):
        copy = {"g": real_col([1.0]), "z": real_col([2.0])}
        path = save(
            tmp_path,
            {
                "fix": lambda w: w.data_frame(_fixation_columns()),
                "m": _list_of(model=lambda w: w.data_frame(copy)),
            },
        )
        assert "fixid" in read_table(path).columns


_CSV = "participant_id,trial_id,x,y,duration\np1,t1,1,2,200\n"


def _zip(**members: bytes | str) -> io.BytesIO:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in members.items():
            zf.writestr(name.replace("__", "."), data)
    buf.name = "osf.zip"
    return buf


def _r_bytes(name: str) -> bytes:
    return (R_WRITTEN / name).read_bytes()


class TestAZipOfDifferentFiles:
    @pytest.mark.parametrize("beside", ["vector.rds", "fixations.rds", "ascii.rds"])
    def test_r_files_beside_the_table_itself_are_left_out(self, beside):
        """An archive of data and its analysis reads as the data."""
        archive = _zip(fix__csv=_CSV, model__rds=_r_bytes(beside))
        assert len(read_table(archive, kind="fixations")) == 1
        assert read_table_columns(archive, kind="fixations")[0] == "participant_id"
        assert zip_member_split(archive, "fixations").message() == (
            "Using the 1 fixation report in this ZIP; 1 other file was left out."
        )
        assert len(read_table(archive)) == 1

    @pytest.mark.parametrize(
        "other",
        [
            {"README__txt": "Data from the study.\nSee the paper.\n"},
            {"codebook__csv": "column,meaning\nxs,position\n"},
            {"words__csv": "trial_id,word_id,left,top,width,height\n1,1,0,0,9,9\n"},
        ],
    )
    def test_an_r_file_is_read_when_the_others_are_something_else(self, other):
        archive = _zip(fix__rds=_r_bytes("fixations.rds"), **other)
        frame = read_table(archive, kind="fixations")
        assert len(frame) == 6 and "xs" in frame.columns
        assert "xs" in read_table_columns(archive, kind="fixations")
        assert len(zip_member_split(archive, "fixations").left_out) == 1

    def test_an_r_file_without_a_table_matters_only_when_it_is_alone(self):
        vector = _r_bytes("vector.rds")
        both = _zip(fix__rds=_r_bytes("fixations.rds"), vector__rds=vector)
        assert len(read_table(both, kind="fixations")) == 6
        with pytest.raises(TableReadError, match=r"osf\.zip.*vector\.rds in it"):
            read_tables([_zip(vector__rds=vector)], kind="fixations")


class TestValues:
    @pytest.mark.parametrize("name", ["x.rds", "x.RData"])
    def test_a_file_is_told_apart_by_what_it_holds(self, name):
        for written in ("fixations.rds", "workspace.RData"):
            frame = read_table(_upload(written, as_name=name), kind="fixations")
            assert len(frame) == 6

    def test_text_without_an_encoding_is_in_the_one_the_file_names(self, tmp_path):
        text = "שלום"
        path = _written_by_windows(tmp_path, text.encode("cp1255"), b"CP1255")
        frame = read_table(path)
        assert frame["w"].tolist() == [text] and pop_read_notes(frame) == []

    def test_text_in_an_encoding_nobody_names_is_said_to_be_guessed(self, tmp_path):
        path = _written_by_windows(tmp_path, "Größe".encode("cp1252"), None)
        frame = read_table(path)
        assert frame["w"].tolist() == ["Größe"]
        (note,) = pop_read_notes(frame)
        assert "read as Western European" in note

    def test_a_missing_factor_level_is_a_missing_value(self, tmp_path):
        columns = {"who": factor_col([1, 2, 3], ["a", None, "b"])}
        path = save(tmp_path, {"df": lambda w: w.data_frame(columns)})
        who = read_table(path)["who"]
        assert who.isna().tolist() == [False, True, False]
        assert who.dropna().tolist() == ["a", "b"]


class TestEverySurface:
    def test_popeye_columns_map_themselves(self):
        _, fixations = sps.load_scanpath_data(
            fixations=R_WRITTEN / "fixations.rds", names="canonical"
        )
        first = fixations.iloc[0]
        assert (first["participant_id"], first["text_id"]) == ("en_1", "3")
        assert (first["x"], first["y"]) == (100.5, 150)
        assert (first["duration_ms"], first["timestamp_ms"]) == (200, 0)
        assert (first["fixation_id"], first["word_id"]) == (1, 1)

    def test_python_says_what_it_left_out(self):
        path = R_WRITTEN / "workspace.RData"
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            words, fixations = sps.load_scanpath_data(words=path, fixations=path)
        # The words name no reader, so each of the two gets all three.
        assert (len(words), len(fixations)) == (3 * 2, 6)
        said = [str(w.message) for w in caught]
        assert "fixations: Read “fixations” from this R file" in " ".join(said)

    def test_the_command_line_renders_one(self, tmp_path):
        from scanpath_studio.cli import main

        path = str(R_WRITTEN / "workspace.RData")
        out = tmp_path / "x.html"
        main(["render", "--words", path, "--fixations", path, "-o", str(out)])
        assert out.stat().st_size > 1000


class TestReadingOnce:
    @pytest.fixture
    def parsed(self, monkeypatch):
        calls = []

        def read(file, **kwargs):
            calls.append(1)
            return read_r_data(file, **kwargs)

        monkeypatch.setattr(r_files, "read_r_data", read)
        return calls

    @pytest.mark.parametrize("name", ["fixations.rds", "list.rds"])
    def test_the_passes_of_one_import_parse_the_file_once(self, parsed, name):
        upload = _upload(name)
        read_table_columns(upload, kind="fixations")
        read_table(upload, kind="fixations")
        read_table(upload, kind="fixations", nrows=2)
        assert len(parsed) == 1

    def test_a_list_of_tables_is_joined_once(self, monkeypatch):
        joined = []
        stacked = r_files._stacked
        monkeypatch.setattr(
            r_files, "_stacked", lambda *a: joined.append(1) or stacked(*a)
        )
        read_table_columns(_upload("list.rds"), kind="fixations")
        assert joined == []
        for _ in range(3):
            read_table(_upload("list.rds"), kind="fixations")
        assert joined == [1]

    def test_names_are_remembered_when_the_values_are_not(self, parsed, monkeypatch):
        monkeypatch.setattr(r_files, "_KEPT_BYTES", 0)
        for name in ("fixations.rds", "readr.rds", "fixations.rds", "readr.rds"):
            read_table_columns(_upload(name))
        assert len(parsed) == 2
        # The older file's values are gone, and come back whole.
        assert len(read_table(_upload("fixations.rds"))) == 6

    def test_a_file_that_cannot_be_read_is_tried_once(self, parsed):
        for _ in range(2):
            with pytest.raises(RDataError, match="without ascii = TRUE"):
                read_table(_upload("ascii.rds"))
        assert len(parsed) == 1

    def test_running_out_of_memory_is_not_held_against_the_file(self, monkeypatch):
        def full(_file, **_kwargs):
            raise RDataError("x holds more than fits in memory.") from MemoryError()

        with monkeypatch.context() as patched:
            patched.setattr(r_files, "read_r_data", full)
            with pytest.raises(RDataError):
                read_table(_upload("fixations.rds"))
        assert len(read_table(_upload("fixations.rds"))) == 6


class TestAFileMadeToExhaustMemory:
    def test_one_that_unpacks_past_its_limit_is_refused(self, tmp_path):
        path = tmp_path / "x.rds"
        path.write_bytes(gzip.compress(b"X\n" + bytes(1 << 20)))
        with pytest.raises(RDataError, match="unpacks to more than"):
            read_r_data(path, limit=1 << 16)

    def test_a_length_the_file_does_not_hold_is_refused(self, tmp_path):
        def claims_too_much(w):
            w.flags(16)
            w.int(2**31 - 1)

        with pytest.raises(RDataError, match="ends early"):
            read_rda(save(tmp_path, {"x": claims_too_much}))

    def test_compact_sequences_count_against_the_limit(self, tmp_path):
        def sequence(w):
            w.compact_rows(200_000_000)

        path = save(tmp_path, {f"s{i}": sequence for i in range(40)})
        assert path.stat().st_size < 1000
        with pytest.raises(RDataError, match="unpacks to too much data"):
            read_table(path)

    def test_a_long_label_on_every_row_counts_against_the_limit(self, tmp_path):
        label = "x" * 1_000_000
        column = factor_col([1] * 1_000, [label])
        path = save(tmp_path, {"df": lambda w: w.data_frame({"id": column})})
        with pytest.raises(RDataError, match="unpacks to too much data"):
            read_table(path)
