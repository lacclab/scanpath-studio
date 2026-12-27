"""Text tables the readers can't read as they are: columns separated by spaces,
no row of column names, an encoding to be named (`text_files`)."""

from __future__ import annotations

import io
import zipfile

import pandas as pd
import pytest

from scanpath_studio.dataio.data import (
    ReadPlan,
    TableReadError,
    pop_read_notes,
    read_table,
    read_table_columns,
    read_table_sample,
    read_tables,
)
from scanpath_studio.dataio.text_files import (
    AUTOMATIC,
    TextFormat,
    detected_delimiter,
    format_problems,
    format_settings,
    looks_like_data,
    text_format,
)

ROWS = [("p1", "t1", 1, 100.5, 200), ("p1", "t1", 2, 140.25, 180)]
NAMES = ["participant", "trial", "fix", "x", "dur"]
EXPECTED = pd.DataFrame(ROWS, columns=NAMES)


def _file(text: str | bytes, name: str = "table.txt") -> io.BytesIO:
    buf = io.BytesIO(text if isinstance(text, bytes) else text.encode("utf-8"))
    buf.name = name
    return buf


def _table(sep: str, *, header: bool = True, end: str = "") -> str:
    lines = [NAMES, *ROWS] if header else ROWS
    return "".join(sep.join(map(str, line)) + end + "\n" for line in lines)


def _read(buf: io.BytesIO, form: TextFormat = AUTOMATIC) -> pd.DataFrame:
    """A header pass, then a planned read, as an upload is read."""
    columns = read_table_columns(buf, text_format=form)
    plan = ReadPlan(columns=tuple(columns))
    return read_table(buf, plan=plan, text_format=form)


class TestSpaces:
    @pytest.mark.parametrize("name", ["t.txt", "t.csv", "t.dat"])
    def test_columns_separated_by_spaces_are_found(self, name):
        pd.testing.assert_frame_equal(_read(_file(_table(" "), name)), EXPECTED)

    def test_aligned_columns_and_indented_rows(self):
        text = (
            "  participant trial  fix      x   dur\n"
            "           p1    t1    1  100.5   200\n"
            "           p1    t1    2 140.25   180\n"
        )
        pd.testing.assert_frame_equal(_read(_file(text)), EXPECTED)

    def test_quoted_text_keeps_its_spaces(self):
        text = '"word" "x"\n"New York" 10\n"the" 20\n'
        assert _read(_file(text))["word"].tolist() == ["New York", "the"]

    def test_row_names_that_r_writes_are_left_out(self):
        text = '"participant" "x"\n"1" "p1" 10\n"2" "p2" 20\n'
        frame = _read(_file(text))
        assert frame.columns.tolist() == ["participant", "x"]
        assert frame["participant"].tolist() == ["p1", "p2"]

    def test_a_sentence_column_is_not_split(self):
        text = "sentence text\nthe dog ran\na cat\n"
        assert read_table_columns(_file(text)) == ["sentence text"]

    def test_names_with_spaces_between_tabs_are_not_split(self):
        text = "trial id\tx pos\n1\t2\n"
        assert read_table_columns(_file(text)) == ["trial id", "x pos"]

    def test_a_row_with_a_cell_too_many_is_reported_by_its_own_line(self):
        text = "a b\n1 2\n3 4\n5 6 7\n8 9\n"
        frame = read_table(
            _file(text),
            plan=ReadPlan(columns=("a",)),
            text_format=TextFormat(None, " "),
        )
        assert frame["a"].tolist() == [1, 3, 8]
        (note,) = pop_read_notes(frame)
        assert "line 4" in note


class TestNoHeader:
    FORM = TextFormat(header=False)

    @pytest.mark.parametrize("sep", [",", "\t", ";", "|", " "])
    def test_the_first_row_is_data(self, sep):
        frame = _read(_file(_table(sep, header=False), "t.csv"), self.FORM)
        assert frame.columns.tolist() == [f"column_{i}" for i in range(1, 6)]
        pd.testing.assert_frame_equal(frame.set_axis(NAMES, axis=1), EXPECTED)

    def test_decimal_commas_are_not_the_separator(self):
        frame = _read(_file("1,5;20\n2;30\n", "t.csv"), self.FORM)
        assert frame.shape == (2, 2)

    def test_a_separator_at_the_end_of_every_row_adds_no_column(self):
        buf = _file(_table(",", header=False, end=","), "t.csv")
        assert _read(buf, self.FORM).shape == (2, 5)

    def test_an_overlong_row_is_reported_by_its_own_line(self):
        rows = "\n".join(["1,2"] * 60 + ["1,2,3"]) + "\n"
        frame = read_table(
            _file(rows, "t.csv"),
            plan=ReadPlan(columns=("column_1",)),
            text_format=self.FORM,
        )
        assert "line 61" in pop_read_notes(frame)[0]

    def test_numbers_as_names_look_like_data(self):
        assert looks_like_data(["p1", "512", "384.5", "512.1"])
        assert not looks_like_data(["participant", "x", "1"])


class TestSeparator:
    def test_the_one_stated_is_used(self):
        text = "a|b,c\n1|2,3\n"
        frame = _read(_file(text, "t.csv"), TextFormat(delimiter="|"))
        assert frame.columns.tolist() == ["a", "b,c"]
        assert frame["b,c"].tolist() == ["2,3"]

    def test_quoted_cells_holding_it_stay_whole(self):
        text = 'word;x\n"a;b";1\n"say ""hi""";2\n'
        frame = _read(_file(text, "t.tsv"), TextFormat(delimiter=";"))
        assert frame["word"].tolist() == ["a;b", 'say "hi"']


class TestEncoding:
    WORDS = ["שלום", "עולם"]

    def _hebrew(self) -> io.BytesIO:
        text = "word,x\n" + "".join(f"{w},{i}\n" for i, w in enumerate(self.WORDS))
        return _file(text.encode("cp1255"), "hebrew.csv")

    def test_the_one_stated_is_used(self):
        frame = _read(self._hebrew(), TextFormat(encoding="cp1255"))
        assert frame["word"].tolist() == self.WORDS
        assert not pop_read_notes(frame)

    def test_a_guess_is_said(self):
        frame = _read(self._hebrew())
        assert frame["word"].tolist() != self.WORDS
        (note,) = pop_read_notes(frame)
        assert "isn't UTF-8" in note

    def test_a_guess_is_said_for_a_table_separated_by_spaces(self):
        frame = _read(_file("mot x\nété 1\nça 2\n".encode("cp1252")))
        assert frame["mot"].tolist() == ["été", "ça"]
        assert "isn't UTF-8" in pop_read_notes(frame)[0]

    def test_a_wrong_one_is_refused_with_the_line(self):
        with pytest.raises(TableReadError, match="line 2"):
            _read(self._hebrew(), TextFormat(encoding="utf-8"))

    def test_a_byte_order_mark_wins(self):
        data = "word,x\nשלום,1\n".encode("utf-16")
        frame = _read(_file(data, "t.csv"), TextFormat(encoding="cp1252"))
        assert frame["word"].tolist() == ["שלום"]

    def test_comment_lines_above_the_header_are_skipped(self):
        text = "# File: a\n# Created: b\nword,x,y\nété,1,2\n"
        frame = _read(_file(text.encode("cp1252"), "t.csv"), TextFormat("cp1252"))
        assert frame.columns.tolist() == ["word", "x", "y"]


class TestZip:
    def _zip(self, **members: bytes) -> io.BytesIO:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            for name, data in members.items():
                zf.writestr(name.replace("__", "."), data)
        buf.name = "tables.zip"
        return buf

    def test_members_separated_by_spaces(self):
        table = _table(" ").encode()
        buf = self._zip(a__txt=table, b__dat=table)
        assert read_table_columns(buf) == NAMES
        frame = read_table(buf)
        assert frame["source_file"].tolist() == ["a", "a", "b", "b"]
        pd.testing.assert_frame_equal(frame[NAMES].iloc[:2], EXPECTED)

    def test_the_format_stated_reads_every_member(self):
        buf = self._zip(a__csv="word,x\nשלום,1\n".encode("cp1255"))
        frame = read_table(buf, text_format=TextFormat(encoding="cp1255"))
        assert frame["word"].tolist() == ["שלום"]


def test_files_on_disk_and_several_at_once(tmp_path):
    for name in ("a.dat", "b.dat"):
        (tmp_path / name).write_text(_table(" "), encoding="utf-8")
    frame = read_tables(str(tmp_path / "*.dat"))
    assert frame["source_file"].tolist() == ["a", "a", "b", "b"]


def test_a_sample_reads_the_same_columns():
    sample = read_table_sample(
        _file(_table(" ", header=False)), text_format=TextFormat(header=False)
    )
    assert sample.shape == (2, 5)


def test_an_ordinary_table_is_read_from_the_file_itself(monkeypatch):
    """Only a table that needs it is rewritten in memory."""
    from scanpath_studio.dataio import text_files

    monkeypatch.setattr(text_files, "_rewritten", lambda *a, **k: 1 / 0)
    for sep, name in ((",", "t.csv"), ("\t", "t.txt"), (";", "t.csv")):
        pd.testing.assert_frame_equal(_read(_file(_table(sep), name)), EXPECTED)


class TestSettings:
    def test_names_and_characters_mean_the_same(self):
        for spelled in (" ", "space", "Spaces"):
            assert text_format({"delimiter": spelled}).delimiter == " "
        assert text_format({"delimiter": "tab"}).delimiter == "\t"
        assert text_format({"encoding": "Windows-1255"}).encoding == "cp1255"

    def test_only_what_is_stated_is_kept(self):
        assert format_settings(AUTOMATIC) == {}
        form = TextFormat("cp1255", "\t", header=False)
        assert text_format(format_settings(form)) == form

    @pytest.mark.parametrize(
        "bad", [{"encoding": "klingon"}, {"delimiter": "ab"}, {"first_row_names": "no"}]
    )
    def test_a_setting_that_cannot_be_read_is_named(self, bad):
        ((key, message),) = format_problems(bad)
        assert key in bad and repr(key) in message


class TestWhatTheBytesHold:
    @pytest.mark.parametrize("word", ["בניין", "хлеб", "Å", "a\u2028b"])
    def test_a_letter_whose_bytes_look_like_a_space_or_a_line_end(self, word):
        text = f"trial word x\nt1 {word} 10\nt1 b 20\n"
        table = _read(_file(text))
        assert list(table["word"]) == [word, "b"]
        assert detected_delimiter(_file(text), AUTOMATIC) == " "

    @pytest.mark.parametrize("encoding", ["utf-16-le", "utf-16-be"])
    def test_wide_characters_without_a_mark(self, encoding):
        file = _file(_table("\t").encode(encoding))
        form = TextFormat(encoding=encoding)
        pd.testing.assert_frame_equal(_read(file, form), EXPECTED)

    def test_utf_16_as_the_menu_names_it(self):
        file = _file(_table("\t").encode("utf-16-le"))
        form = TextFormat(encoding="utf-16")
        pd.testing.assert_frame_equal(_read(file, form), EXPECTED)


class TestQuotes:
    @pytest.mark.parametrize("sep", [" ", "~"])
    def test_a_quotation_mark_as_a_word(self, sep):
        rows = ["trial word x", 't1 " 30', "t1 b 20", 't1 5" 10']
        text = "\n".join(rows).replace(" ", sep) + "\n"
        table = _read(_file(text), TextFormat(delimiter=sep))
        assert list(table["word"]) == ['"', "b", '5"']
        assert list(table["x"]) == [30, 20, 10]

    @pytest.mark.parametrize(
        "form", [AUTOMATIC, TextFormat("cp1255"), TextFormat(header=False)]
    )
    def test_a_quote_never_closed_is_refused_not_swallowed(self, form):
        rows = "".join(f"t1,{i},b,20\n" for i in range(30_000))
        text = 'trial,id,word,x\nt1,1,"a,10\n' + rows
        with pytest.raises(pd.errors.ParserError, match="EOF inside string"):
            read_table(_file(text, "t.csv"), plan=None, text_format=form)

    def test_quoted_cells_keep_what_they_hold(self):
        text = 'trial~word~x\nt1~"a~b ""c"""~10\n'
        table = _read(_file(text), TextFormat(delimiter="~"))
        assert table.loc[0, "word"] == 'a~b "c"'


class TestQuotesInTheText:
    def test_as_r_writes_a_table(self):
        text = (
            '"participant" "trial" "word" "id"\n'
            '"1" "s 1" "t1" "the" 1\n'
            '"2" "s 1" "t1" "\\"" 2\n'
            '"3" "s 1" "t1" "\\"Hello there" 3\n'
            '"4" "s 1" "t1" "dog" 4\n'
        )
        table = read_table(_file(text), plan=None)
        assert list(table["word"]) == ["the", '"', '"Hello there', "dog"]
        assert set(table["participant"]) == {"s 1"}

    @pytest.mark.parametrize("sep", [" ", "~"])
    def test_two_cells_that_end_in_a_quote(self, sep):
        rows = ["p word label x", 's1 dog." dog." 60', "s1 a b 70"]
        text = "\n".join(rows).replace(" ", sep) + "\n"
        table = _read(_file(text), TextFormat(delimiter=sep))
        assert table.iloc[0].tolist() == ["s1", 'dog."', 'dog."', 60]

    @pytest.mark.parametrize("cell", ["one\ntwo", "one\ntwo\nthree ~"])
    @pytest.mark.parametrize("last", [False, True])
    def test_a_line_break_in_a_quoted_cell(self, cell, last):
        note, x = f'"{cell}"', "5"
        cells = [x, note] if last else [note, x]
        names = ["x", "note"] if last else ["note", "x"]
        text = "\n".join("~".join(c) for c in (names, cells, cells)) + "\n"
        table = _read(_file(text), TextFormat(delimiter="~"))
        assert list(table["note"]) == [cell, cell]
        assert list(table["x"]) == [5, 5]


def test_a_column_filled_only_further_down_is_named():
    rows = [f"p1,{i},{'' if i < 80 else i}" for i in range(100)]
    table = _read(_file("\n".join(rows), "t.csv"), TextFormat(header=False))
    assert list(table.columns) == ["column_1", "column_2", "column_3"]
    assert table["column_3"].notna().sum() == 20
