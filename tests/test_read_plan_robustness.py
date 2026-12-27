"""Edge cases in the planned read.

Planning the read is an *optimization*, so every one of these is the same rule
stated three ways: it must never change what comes back, never fail on input the
whole-file read handled, and never weaken a guard the whole-file read enforced.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pandas as pd
import pytest

from scanpath_studio.dataio import data as data_module
from scanpath_studio.dataio.data import (
    WORD_OPTIONAL_FIELDS,
    ReadPlan,
    plan_table_read,
    propose_word_schema,
    read_table,
    read_table_columns,
)
from scanpath_studio.dataio.data_fields import TableKind

CORE = {
    "RECORDING_SESSION_LABEL": ["p1"],
    "paragraph_id": ["t1"],
    "IA_ID": [1],
    "IA_LABEL": ["Hello"],
    "IA_LEFT": [10],
    "IA_RIGHT": [50],
    "IA_TOP": [100],
    "IA_BOTTOM": [130],
}

#: A real Excel 97–2003 (OLE2) workbook holding CORE's columns, word "NA" first.
#: Written once with xlwt, which nothing here depends on.
LEGACY_XLS = Path(__file__).parent / "fixtures" / "legacy_words.xls"


def _plan(header):
    return plan_table_read(
        header, propose_word_schema(pd.DataFrame(columns=header)), WORD_OPTIONAL_FIELDS
    )


class TestZipDecompressionLimits:
    """The header read must not be a way around the size guard."""

    def test_an_oversized_archive_is_refused(self, tmp_path, monkeypatch):
        path = tmp_path / "big.zip"
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("a.csv", pd.DataFrame(CORE).to_csv(index=False))
        monkeypatch.setattr(data_module, "ZIP_MAX_MEMBER_UNCOMPRESSED_BYTES", 4)
        monkeypatch.setattr(data_module, "ZIP_MAX_TOTAL_UNCOMPRESSED_BYTES", 4)
        with pytest.raises(ValueError, match="limit"):
            read_table_columns(path)

    def test_the_same_archive_is_refused_by_the_full_read(self, tmp_path, monkeypatch):
        """The guard the header read has to match."""
        path = tmp_path / "big.zip"
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("a.csv", pd.DataFrame(CORE).to_csv(index=False))
        monkeypatch.setattr(data_module, "ZIP_MAX_MEMBER_UNCOMPRESSED_BYTES", 4)
        monkeypatch.setattr(data_module, "ZIP_MAX_TOTAL_UNCOMPRESSED_BYTES", 4)
        with pytest.raises(ValueError, match="limit"):
            read_table(path)


class TestHeterogeneousZipMembers:
    """A zip may hold several tables whose columns differ."""

    def test_a_member_missing_a_planned_column_still_reads(self, tmp_path):
        path = tmp_path / "pair.zip"
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr(
                "a.csv",
                pd.DataFrame({**CORE, "IA_DWELL_TIME": [220]}).to_csv(index=False),
            )
            zf.writestr("b.csv", pd.DataFrame(CORE).to_csv(index=False))
        frame = read_table(path, plan=_plan(read_table_columns(path)))
        assert len(frame) == 2
        assert "IA_DWELL_TIME" in frame.columns
        assert frame["IA_DWELL_TIME"].isna().tolist() == [False, True]

    def test_it_matches_what_an_unplanned_read_returns(self, tmp_path):
        path = tmp_path / "pair.zip"
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr(
                "a.csv",
                pd.DataFrame({**CORE, "IA_DWELL_TIME": [220]}).to_csv(index=False),
            )
            zf.writestr("b.csv", pd.DataFrame(CORE).to_csv(index=False))
        planned = read_table(path, plan=_plan(read_table_columns(path)))
        full = read_table(path)
        assert len(planned) == len(full)
        # `assert_series_equal`, not `==`: the whole point of this fixture is a
        # column one member lacks, and NaN never equals NaN.
        for column in planned.columns:
            pd.testing.assert_series_equal(planned[column], full[column])

    @pytest.mark.parametrize("layout", ["zip", "files"])
    def test_a_file_holding_no_rows_keeps_the_others_types(self, tmp_path, layout):
        """A header-only file reads as text; the table keeps the types of the
        files that hold rows, and the header-only file's own columns where a
        read of all of them puts them."""
        texts = {
            "a.csv": ",".join([*CORE, "IA_DWELL_TIME"]) + "\n",
            "b.csv": pd.DataFrame(CORE).to_csv(index=False),
        }
        if layout == "zip":
            path = tmp_path / "pair.zip"
            with zipfile.ZipFile(path, "w") as zf:
                for name, text in texts.items():
                    zf.writestr(name, text)
            frame = read_table(path)
        else:
            for name, text in texts.items():
                (tmp_path / name).write_text(text)
            frame = data_module.read_tables([tmp_path / name for name in texts])
        assert len(frame) == 1
        assert list(frame.columns) == [*CORE, "IA_DWELL_TIME", "source_file"]
        assert frame["IA_LEFT"].dtype == "int64"
        assert frame["IA_DWELL_TIME"].isna().all()


class TestZippedBinaryMembers:
    """A zipped workbook or columnar file passes the planned read.

    The member's in-memory copy must carry its name, or the header pass reads
    the binary as CSV — and every wizard upload of ``words.parquet.zip`` dies
    on it.
    """

    @pytest.mark.parametrize(
        ("suffix", "write"),
        [
            ("parquet", lambda frame, path: frame.to_parquet(path)),
            ("feather", lambda frame, path: frame.to_feather(path)),
            ("xlsx", lambda frame, path: frame.to_excel(path, index=False)),
        ],
    )
    def test_it_reads_with_the_word_text_verbatim(self, tmp_path, suffix, write):
        member = tmp_path / f"words.{suffix}"
        write(pd.DataFrame({**CORE, "IA_LABEL": ["NA"]}), member)
        path = tmp_path / "words.zip"
        with zipfile.ZipFile(path, "w") as zf:
            zf.write(member, member.name)
        frame = read_table(path, plan=_plan(read_table_columns(path)))
        assert frame["IA_LABEL"].tolist() == ["NA"]


class TestEmptyPlan:
    """An empty column tuple has to mean the same thing on every reader."""

    def test_csv_reads_everything(self, tmp_path):
        path = tmp_path / "a.csv"
        pd.DataFrame(CORE).to_csv(path, index=False)
        assert list(read_table(path, plan=ReadPlan(columns=())).columns) == list(CORE)

    def test_parquet_reads_everything(self, tmp_path):
        path = tmp_path / "a.parquet"
        pd.DataFrame(CORE).to_parquet(path)
        assert list(read_table(path, plan=ReadPlan(columns=())).columns) == list(CORE)


class TestWordTextIsReadVerbatim:
    """ "None", "NA", "null" and a blank cell are words, not missing.

    pandas' default NA spellings would turn each into NaN at read time, pandas
    3's `astype(str)` keeps the NaN, and the load would then die in a
    `" ".join` over the trial's text — reported by the wizard as "this column
    mapping doesn't work".
    """

    WORDS = ["None", "NA", "null", "", "fox"]

    def _table(self):
        n = len(self.WORDS)
        return pd.DataFrame(
            {
                "RECORDING_SESSION_LABEL": ["p1"] * n,
                "paragraph_id": ["t1"] * n,
                "IA_ID": list(range(1, n + 1)),
                "IA_LABEL": self.WORDS,
                "IA_LEFT": [10 * i for i in range(n)],
                "IA_RIGHT": [10 * i + 9 for i in range(n)],
                "IA_TOP": [100] * n,
                "IA_BOTTOM": [".", 130, 130, 130, 130],
            }
        )

    def test_a_planned_csv_read_keeps_the_words(self, tmp_path):
        path = tmp_path / "ia.tsv"
        self._table().to_csv(path, sep="\t", index=False)
        frame = read_table(path, plan=_plan(read_table_columns(path)))
        assert frame["IA_LABEL"].tolist() == self.WORDS
        # The numeric columns still read EyeLink's "." as missing.
        assert frame["IA_BOTTOM"].isna().tolist() == [True] + [False] * 4

    def test_an_excel_read_keeps_the_words(self, tmp_path):
        path = tmp_path / "ia.xlsx"
        self._table().to_excel(path, index=False)
        frame = read_table(path, plan=_plan(read_table_columns(path)))
        assert frame["IA_LABEL"].tolist() == self.WORDS

    def test_the_headless_api_loads_them(self, tmp_path):
        from scanpath_studio import api

        path = tmp_path / "ia.tsv"
        self._table().to_csv(path, sep="\t", index=False)
        words, _ = api.load_scanpath_data(words=str(path), names="canonical")
        assert words["text"].tolist() == self.WORDS

    def _whole_file(self) -> tuple[str, ReadPlan]:
        """The table as TSV text with an "NA" in a number column, and the
        whole-file plan the headless API reads it under."""
        table = self._table()
        table["IA_TOP"] = ["NA", *table["IA_TOP"].iloc[1:]]
        plan = data_module.verbatim_text_plan(list(table.columns))
        return table.to_csv(sep="\t", index=False), plan

    def _assert_read_as_planned(self, frame: pd.DataFrame) -> None:
        assert frame["IA_LABEL"].tolist() == self.WORDS
        # Every other column still reads pandas' own NA spellings as missing.
        assert frame["IA_TOP"].isna().tolist() == [True] + [False] * 4

    def test_a_whole_zipped_member_keeps_the_words(self, tmp_path):
        text, plan = self._whole_file()
        path = tmp_path / "ia.zip"
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("ia.tsv", text)
        self._assert_read_as_planned(read_table(path, plan=plan))

    def test_a_stream_that_cannot_rewind_keeps_the_words(self):
        class OneWay(io.RawIOBase):
            def __init__(self, data: bytes):
                self._inner = io.BytesIO(data)

            def readable(self) -> bool:
                return True

            def readinto(self, buffer) -> int:
                chunk = self._inner.read(len(buffer))
                buffer[: len(chunk)] = chunk
                return len(chunk)

        text, plan = self._whole_file()
        stream = io.BufferedReader(OneWay(text.encode()))
        self._assert_read_as_planned(data_module._read_delimited(stream, "\t", plan))

    def test_a_hand_mapped_text_column_is_the_one_kept(self):
        from scanpath_studio.ui.uploads import upload_read_plan

        header = [*self._table().columns, "word_form"]
        plan = upload_read_plan(header, "words", text_column="word_form")
        assert plan.verbatim == ("word_form",)
        assert "word_form" in plan.columns

    def test_a_missing_word_normalizes_to_an_empty_string(self):
        """A frame read without a plan (a parquet null, a DataFrame passed in)
        still normalizes and harmonizes instead of raising."""
        table = self._table()
        table.loc[0, "IA_LABEL"] = None
        schema = propose_word_schema(table)
        words = data_module.normalize(TableKind.WORDS, table, schema).frame
        assert words["text"].tolist()[0] == ""
        data_module.harmonize_frames(words, data_module.empty_fixations_frame())


class TestTheWorkbookEngine:
    """Workbooks are read with calamine (`data.EXCEL_ENGINE`), which pandas is
    moving its own defaults to. It must give the frame the previous engine
    gave, on the kinds of cell where engines are known to differ."""

    CELLS = {
        **CORE,
        "IA_ID": [1, 2, 3],
        "RECORDING_SESSION_LABEL": ["p1", "p1", "p1"],
        "paragraph_id": ["t1", "t1", "t1"],
        # A word "NA", an empty cell, and ordinary text.
        "IA_LABEL": ["NA", None, "fox"],
        "IA_LEFT": [10, 60, 120],
        "IA_RIGHT": [50, 110, 160],
        "IA_TOP": [100, 100, 100],
        "IA_BOTTOM": [130, 130, 130],
        "IA_DWELL_TIME": [212.5, 0.0, 180.25],
        "IA_SKIP": [True, False, True],
        "item": ["007", "010", "100"],
    }

    def test_calamine_reads_a_workbook_as_openpyxl_did(self, tmp_path):
        pytest.importorskip("openpyxl")
        path = tmp_path / "words.xlsx"
        pd.DataFrame(self.CELLS).to_excel(path, index=False)
        header = read_table_columns(path)
        plan = _plan(header)

        def read_with(engine: str) -> pd.DataFrame:
            with pd.ExcelFile(path, engine=engine) as book:
                return pd.read_excel(book, **data_module._excel_na_kwargs(book, plan))

        before = read_with("openpyxl")
        pd.testing.assert_frame_equal(before, read_with(data_module.EXCEL_ENGINE))
        assert data_module.EXCEL_ENGINE == "calamine"
        assert header == list(self.CELLS)
        # The app's reader keeps the plan's columns of that same frame.
        after = read_table(path, plan=plan)
        pd.testing.assert_frame_equal(before[list(after.columns)], after)


class TestFilesTheReadersUsedToRefuse:
    """An Excel-named text export, a non-UTF-8 CSV and an empty file.

    None of them may escape the wizard as a raw traceback over the whole page.
    """

    def _tsv(self, **extra) -> bytes:
        return pd.DataFrame({**CORE, **extra}).to_csv(sep="\t", index=False).encode()

    def test_a_tab_separated_export_named_xls_reads_as_text(self, tmp_path):
        """EyeLink Data Viewer's "Excel" export is tab-separated text."""
        path = tmp_path / "fix_report.xls"
        path.write_bytes(self._tsv())
        assert read_table_columns(path) == list(CORE)
        frame = read_table(path, plan=_plan(read_table_columns(path)))
        assert frame["IA_LABEL"].tolist() == ["Hello"]

    def test_a_legacy_workbook_reads(self):
        """A genuine Excel 97–2003 workbook opens, word text verbatim."""
        header = read_table_columns(LEGACY_XLS)
        assert header == list(CORE)
        frame = read_table(LEGACY_XLS, plan=_plan(header))
        assert frame["IA_LABEL"].tolist() == ["NA", "fox"]
        assert frame["IA_LEFT"].tolist() == [10, 60]

    def test_an_uploaded_legacy_workbook_reads(self):
        """The upload path hands the reader a named buffer, not a path."""
        upload = io.BytesIO(LEGACY_XLS.read_bytes())
        upload.name = "words.xls"
        header = read_table_columns(upload)
        frame = read_table(upload, plan=_plan(header))
        assert frame["IA_LABEL"].tolist() == ["NA", "fox"]

    def test_a_zipped_legacy_workbook_reads(self, tmp_path):
        path = tmp_path / "words.zip"
        with zipfile.ZipFile(path, "w") as zf:
            zf.write(LEGACY_XLS, "words.xls")
        frame = read_table(path, plan=_plan(read_table_columns(path)))
        assert frame["IA_LABEL"].tolist() == ["NA", "fox"]

    def test_a_windows_encoded_csv_reads(self, tmp_path):
        path = tmp_path / "fix_latin1.csv"
        path.write_bytes(
            pd.DataFrame({**CORE, "IA_LABEL": ["Straße"]})
            .to_csv(index=False)
            .encode("cp1252")
        )
        frame = read_table(path, plan=_plan(read_table_columns(path)))
        assert frame["IA_LABEL"].tolist() == ["Straße"]

    def test_a_windows_encoded_csv_inside_a_zip_reads(self, tmp_path):
        """A zip member cannot be rewound, so it is retried from memory."""
        path = tmp_path / "words.zip"
        body = pd.DataFrame({**CORE, "IA_LABEL": ["Straße"]}).to_csv(index=False)
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("words.csv", body.encode("cp1252"))
        frame = read_table(path, plan=_plan(read_table_columns(path)))
        assert frame["IA_LABEL"].tolist() == ["Straße"]

    @pytest.mark.parametrize("name", ["fixations.tsv", "fixations.txt"])
    def test_a_utf16_data_viewer_export_reads(self, tmp_path, name):
        """Data Viewer writes UTF-16 with a BOM; a Latin-1 fallback would read
        it as one garbled column and ``Unnamed: n`` for the rest."""
        path = tmp_path / name
        body = pd.DataFrame({**CORE, "IA_LABEL": ["Straße"]}).to_csv(
            index=False, sep="\t"
        )
        path.write_bytes(body.encode("utf-16"))
        columns = read_table_columns(path)
        assert columns == list(CORE)
        frame = read_table(path, plan=_plan(columns))
        assert frame["IA_LABEL"].tolist() == ["Straße"]

    def test_a_utf16_export_inside_a_zip_reads(self, tmp_path):
        path = tmp_path / "fixations.zip"
        body = pd.DataFrame({**CORE, "IA_LABEL": ["Straße"]}).to_csv(
            index=False, sep="\t"
        )
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("fixations.txt", body.encode("utf-16"))
        assert read_table_columns(path) == list(CORE)
        frame = read_table(path, plan=_plan(read_table_columns(path)))
        assert frame["IA_LABEL"].tolist() == ["Straße"]

    def test_an_empty_file_says_it_is_empty(self, tmp_path):
        path = tmp_path / "empty.csv"
        path.write_bytes(b"")
        with pytest.raises(ValueError, match="'empty.csv' is empty"):
            read_table_columns(path)
        with pytest.raises(ValueError, match="'empty.csv' is empty"):
            read_table(path)

    def test_the_upload_box_reports_it_instead_of_crashing(self):
        from streamlit.testing.v1 import AppTest

        def script():
            import io

            import streamlit as st

            from scanpath_studio.ui import uploads

            class Upload(io.BytesIO):
                name, size, file_id = "empty.csv", 0, "empty"

            class Host:
                def file_uploader(self, *args, **kwargs):
                    return Upload(b"")

                def error(self, body):
                    st.error(body)

            frame = uploads.read_uploaded_frame(
                uploader_label="Fixations",
                upload_help="",
                state_prefix="col_map_fix",
                multi=False,
                container=Host(),
                kind="fixations",
            )
            st.write(f"rows={len(frame)}")

        at = AppTest.from_function(script).run(timeout=60)
        assert not at.exception
        (message,) = [e.value for e in at.error]
        assert message.startswith("**empty.csv** is empty and has no header row.")
        # One sentence after another, never the doubled period of a reader's
        # message with ". Check …" glued on.
        assert ".." not in message


class TestTheDelimiterIsReadOffTheHeader:
    """A `;`-separated CSV and a tab-separated `.txt` are split on their own
    delimiter, not loaded as one column holding the whole line."""

    def test_a_semicolon_csv_with_decimal_commas(self, tmp_path):
        path = tmp_path / "words_euro.csv"
        pd.DataFrame({**CORE, "IA_LEFT": [10.5]}).to_csv(
            path, sep=";", decimal=",", index=False
        )
        assert read_table_columns(path) == list(CORE)
        frame = read_table(path, plan=_plan(read_table_columns(path)))
        words = data_module.normalize(
            TableKind.WORDS, frame, propose_word_schema(frame)
        ).frame
        assert words["x"].tolist() == [10.5]

    def test_a_tab_separated_txt(self, tmp_path):
        path = tmp_path / "ia_report.txt"
        path.write_text(pd.DataFrame(CORE).to_csv(sep="\t", index=False))
        assert read_table_columns(path) == list(CORE)
        assert read_table(path)["IA_LABEL"].tolist() == ["Hello"]

    def test_a_semicolon_csv_inside_a_zip(self, tmp_path):
        path = tmp_path / "words.zip"
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("words.csv", pd.DataFrame(CORE).to_csv(sep=";", index=False))
        assert read_table_columns(path) == list(CORE)
        frame = read_table(path, plan=_plan(read_table_columns(path)))
        assert frame["IA_LABEL"].tolist() == ["Hello"]

    def test_a_delimiter_inside_a_quoted_name_does_not_count(self, tmp_path):
        path = tmp_path / "a.csv"
        path.write_text('"a;b;c",d\n1,2\n')
        assert read_table_columns(path) == ["a;b;c", "d"]

    def test_a_one_column_csv_keeps_the_comma(self, tmp_path):
        path = tmp_path / "ids.csv"
        path.write_text("participant_id\np1\np2\n")
        assert read_table(path)["participant_id"].tolist() == ["p1", "p2"]


class TestACommentPreambleAboveTheHeader:
    """OGAMA writes ``# File: …`` / ``# Created: …`` lines above the header:
    the header is the first line after them."""

    PREAMBLE = "# File: FixationMetrics.txt\n# Created: 4 March 2026,10:21:09\n#\n"
    TABLE = "id\tx\ty\n1\t10\t20\n2\t30\t40\n"

    @pytest.mark.parametrize("bom", ["", "\ufeff"])
    def test_the_header_is_the_line_after_it(self, tmp_path, bom):
        path = tmp_path / "fixations.txt"
        path.write_text(bom + self.PREAMBLE + self.TABLE, encoding="utf-8")
        assert read_table_columns(path) == ["id", "x", "y"]
        assert read_table(path)["x"].tolist() == [10, 30]
        planned = read_table(path, plan=ReadPlan(columns=("x",)))
        assert planned["x"].tolist() == [10, 30]
        assert data_module.read_table_sample(path)["y"].tolist() == [20, 40]

    def test_an_upload_reads_the_same(self):
        upload = io.BytesIO((self.PREAMBLE + self.TABLE).encode())
        upload.name = "fixations.txt"
        assert read_table_columns(upload) == ["id", "x", "y"]
        assert read_table(upload)["y"].tolist() == [20, 40]
        # The upload itself is left where a reader expects it.
        assert upload.tell() == 0

    def test_a_header_that_starts_with_a_hash_is_the_header(self, tmp_path):
        path = tmp_path / "a.csv"
        path.write_text("#fix,x,y\n1,10,20\n")
        assert read_table_columns(path) == ["#fix", "x", "y"]

    @pytest.mark.parametrize("plan", [None, ReadPlan()], ids=["whole", "planned"])
    def test_a_bad_row_is_named_by_its_line_in_the_file(self, tmp_path, plan):
        path = tmp_path / "fixations.txt"
        path.write_text(self.PREAMBLE + self.TABLE + "3\t50\t60\t70\n")
        with pytest.raises(ValueError, match="line 7"):
            data_module.read_tables(path, plan_for=lambda _: plan)

    def test_a_text_stream_with_non_ascii_comments_reads(self):
        stream = io.StringIO("# File: Müller.txt\n" + self.TABLE)
        stream.name = "fixations.txt"
        assert list(read_table(stream).columns) == ["id", "x", "y"]

    def test_a_header_with_no_rows_or_line_end(self, tmp_path):
        path = tmp_path / "fixations.txt"
        path.write_text("# File: a.txt\nid\tx\ty")
        assert read_table_columns(path) == ["id", "x", "y"]

    def test_a_hash_header_over_rows_with_a_trailing_delimiter_stays(self, tmp_path):
        path = tmp_path / "a.csv"
        path.write_text("#id,x\n1,10,\n2,30,\n")
        assert read_table_columns(path)[:2] == ["#id", "x"]

    def test_the_header_pass_reads_only_the_head(self, tmp_path):
        path = tmp_path / "fixations.txt"
        rows = "".join(f"{i}\t{i}\t{i}\n" for i in range(400_000))
        path.write_text(self.PREAMBLE + "id\tx\ty\n" + rows)
        source = data_module._without_preamble(
            path, path.name, limit=data_module._HEADER_MAX_BYTES
        )
        assert len(source.getvalue()) <= data_module._HEADER_MAX_BYTES

    @pytest.mark.parametrize("upload", [False, True], ids=["path", "upload"])
    @pytest.mark.parametrize("bom", ["", "\ufeff"], ids=["plain", "bom"])
    def test_the_first_rows_are_read_without_the_rest(self, tmp_path, upload, bom):
        import tracemalloc

        path = tmp_path / "fixations.txt"
        rows = "".join(f"{i}\t{i}\t{i}\n" for i in range(800_000))
        path.write_text(bom + self.PREAMBLE + "id\tx\ty\n" + rows, encoding="utf-8")
        size = path.stat().st_size
        with open(path, "rb") as file:
            tracemalloc.start()
            try:
                frame = read_table(file if upload else path, nrows=200)
                peak = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
            assert not file.closed
        assert frame["x"].tolist() == list(range(200))
        assert peak < size / 2

    def test_an_encoding_fallback_reads_from_the_header_again(self, tmp_path):
        path = tmp_path / "fixations.txt"
        # Far enough down that the stream has moved on when it is met.
        table = "id\tname\n" + "0\tSmith\n" * 50_000 + "1\tM\u00fcller\n"
        path.write_bytes((self.PREAMBLE + table).encode("cp1252"))
        names = read_table(path)["name"].tolist()
        assert (len(names), names[0], names[-1]) == (50_001, "Smith", "M\u00fcller")


class TestATrailingDelimiter:
    """A delimiter at the end of every line (Tobii Pro Lab, Gazepoint, OGAMA)
    adds no column."""

    def test_the_blank_column_is_left_out(self, tmp_path):
        path = tmp_path / "fixations.tsv"
        path.write_text("id\tx\t\n1\t10\t\n2\t30\t\n")
        assert read_table_columns(path) == ["id", "x"]
        assert list(read_table(path).columns) == ["id", "x"]
        assert list(read_table(path, plan=ReadPlan()).columns) == ["id", "x"]

    def test_an_unnamed_column_with_values_stays_in_a_whole_read(self, tmp_path):
        path = tmp_path / "fixations.tsv"
        path.write_text("id\tx\t\n1\t10\tnote\n2\t30\t\n")
        assert read_table(path)["Unnamed: 2"].tolist()[0] == "note"

    def test_a_row_with_a_field_too_many_is_still_skipped(self, tmp_path):
        # The header pass reads no rows, so the planned read is what notes it.
        path = tmp_path / "fixations.tsv"
        path.write_text("id\tx\t\n1\t10\t\n2\t30\t\textra\n3\t50\t\n")
        assert read_table_columns(path) == ["id", "x"]
        frame = read_table(path, plan=ReadPlan(columns=("x",)))
        assert frame["x"].tolist() == [10, 50]
