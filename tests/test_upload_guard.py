"""The upload-size guard that protects the memory-limited hosted demo."""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass
from typing import Any, cast

import pytest

from scanpath_studio.dataio.data import (
    UPLOAD_SIZE_WARN_BYTES,
    TableReadError,
    check_upload_total,
    unpacked_bytes,
    upload_exceeds_limit,
    uploaded_files_total_bytes,
)
from scanpath_studio.shared.constants import UPLOAD_LIMIT_ENV


@dataclass
class _FakeUpload:
    """Stand-in for a Streamlit ``UploadedFile`` (only ``.size`` is read)."""

    size: int


def test_total_bytes_none_and_empty():
    assert uploaded_files_total_bytes(None) == 0
    assert uploaded_files_total_bytes([]) == 0


def test_total_bytes_single_and_list():
    assert uploaded_files_total_bytes(_FakeUpload(10)) == 10
    assert uploaded_files_total_bytes([_FakeUpload(10), _FakeUpload(5)]) == 15


def test_exceeds_limit_boundary():
    # At the threshold is fine; one byte over trips the guard.
    assert not upload_exceeds_limit(_FakeUpload(UPLOAD_SIZE_WARN_BYTES))
    assert upload_exceeds_limit(_FakeUpload(UPLOAD_SIZE_WARN_BYTES + 1))


def test_small_upload_is_under_limit():
    assert not upload_exceeds_limit(_FakeUpload(1_000_000))  # 1 MB
    assert not upload_exceeds_limit(None)


def test_onestop_repeated_export_would_trip_guard():
    # A OneStop repeated-reading export: ~37 MB (fixations) and ~29 MB (IA)
    # zipped tables — each over the guard.
    assert upload_exceeds_limit(_FakeUpload(36_529_375))
    assert upload_exceeds_limit(_FakeUpload(28_875_283))


# --- a zip counts as what it unpacks to ---------------------------------------

_HEADER = b"participant,trial,x,y,duration\n"


def _table(megabytes: float) -> bytes:
    row = b"p1,t1,1,2,200\n"
    return _HEADER + row * int(megabytes * 1_000_000 / len(row))


class _ZipUpload(io.BytesIO):
    """An uploaded zip: a named, sized, seekable buffer."""

    def __init__(self, members: dict[str, bytes], name: str = "fixations.zip") -> None:
        super().__init__()
        with zipfile.ZipFile(self, "w", zipfile.ZIP_DEFLATED) as archive:
            for member, data in members.items():
                archive.writestr(member, data)
        self.name = name
        self.size = self.tell()
        self.seek(0)


class _NamedUpload(io.BytesIO):
    """An uploaded file of these bytes."""

    def __init__(self, name: str, data: bytes) -> None:
        super().__init__(data)
        self.name = name
        self.size = len(data)


def test_a_zip_counts_as_its_unzipped_tables():
    table = _table(2)
    upload = _ZipUpload({"a.csv": table, "b.tsv": table, "README.md": b"x" * 500_000})
    assert upload.size < 100_000
    assert unpacked_bytes(upload) == 2 * len(table)
    assert uploaded_files_total_bytes([upload, _FakeUpload(5)]) == 2 * len(table) + 5
    assert upload.tell() == 0, "the read that follows starts where it did"


def test_a_broken_zip_counts_as_its_own_size():
    upload = _NamedUpload("fixations.zip", b"not a zip")
    assert unpacked_bytes(upload) == 9


def test_a_zip_with_an_unreadable_member_name_counts_as_its_own_size():
    """`zipfile` raises UnicodeDecodeError, not BadZipFile, for this one."""
    data = _ZipUpload({"é.csv": _table(0.001)}).getvalue()
    upload = _NamedUpload("fixations.zip", data.replace("é".encode(), b"\xff\xff"))
    with pytest.raises(UnicodeDecodeError):
        zipfile.ZipFile(upload)
    assert unpacked_bytes(upload) == len(data)


def test_a_file_the_browser_accepted_is_not_refused(monkeypatch):
    """The browser already held a plain file to it, counting a megabyte as
    1024² bytes on Windows; refusing it again would refuse an accepted file."""
    monkeypatch.setenv(UPLOAD_LIMIT_ENV, "1")
    check_upload_total([_NamedUpload("fix.csv", _table(1.04))])


def test_a_metadata_table_refuses_a_zip_over_the_limit(monkeypatch):
    from scanpath_studio.ui.metadata_editor import (
        _MetadataReadError,
        _read_metadata_uploads,
    )

    monkeypatch.setenv(UPLOAD_LIMIT_ENV, "1")
    with pytest.raises(_MetadataReadError, match="unzips to 2 MB"):
        _read_metadata_uploads(cast("Any", [_ZipUpload({"a.csv": _table(1.5)})]))


def test_a_zip_over_the_servers_limit_is_refused(monkeypatch):
    upload = _ZipUpload({"a.csv": _table(1.9)})
    monkeypatch.delenv(UPLOAD_LIMIT_ENV, raising=False)
    check_upload_total([upload])  # no limit set: every install but a capped host
    monkeypatch.setenv(UPLOAD_LIMIT_ENV, "3")
    check_upload_total([upload])
    monkeypatch.setenv(UPLOAD_LIMIT_ENV, "1")
    with pytest.raises(TableReadError, match=r"unzips to 2 MB, over .* 1 MB for a"):
        check_upload_total([upload])


def test_the_files_of_a_dataset_share_the_limit(monkeypatch):
    monkeypatch.setenv(UPLOAD_LIMIT_ENV, "2")
    files = [_FakeUpload(1_000_000), _FakeUpload(900_000)]
    check_upload_total(files)
    with pytest.raises(
        TableReadError, match=r"files would come to 3 MB unzipped, over"
    ):
        check_upload_total([*files, _FakeUpload(900_000)])
    with pytest.raises(
        TableReadError, match=r"files would come to 3 MB unzipped, over"
    ):
        check_upload_total(files, held=900_000)


def test_the_wizard_says_a_capped_server_counts_zips_unzipped(monkeypatch):
    from scanpath_studio.ui.wizard import upload_types_note

    monkeypatch.delenv(UPLOAD_LIMIT_ENV, raising=False)
    assert upload_types_note().endswith("per file.")
    monkeypatch.setenv(UPLOAD_LIMIT_ENV, "100")
    assert upload_types_note().endswith("Up to 100MB per dataset, unzipped.")


# --- the guard is a *hosted-demo* guard ---------------------------------------
# It exists because the hosted demo OOM-kills without a traceback. Running
# locally there is no such ceiling, so the warning would be noise and the "Load
# it anyway" tick a step between the user and their own data on their own
# machine. Same loopback test the wizard's "run locally" tip uses.


def _upload_box_app():
    """One upload box; the rows it read go to ``_rows``."""
    import streamlit as st

    from scanpath_studio.ui import uploads

    frame = uploads.read_uploaded_frame(
        uploader_label="Fixations",
        upload_help="",
        state_prefix="col_map_fix",
        multi=False,
    )
    st.session_state["_rows"] = len(frame)


@pytest.mark.parametrize("local", [True, False], ids=["local", "hosted"])
def test_the_size_warning_is_skipped_on_a_local_run(monkeypatch, local):
    """A local run must not be asked to confirm its own file size; the
    hosted demo reads a large upload only once it is ticked."""
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.ui import uploads

    monkeypatch.setattr(uploads, "upload_exceeds_limit", lambda uploaded: True)
    monkeypatch.setattr(uploads, "is_loopback_url", lambda url: local)
    at = AppTest.from_function(_upload_box_app, default_timeout=60).run()
    at.file_uploader[0].set_value(
        (
            "fixations.csv",
            b"participant,trial,x,y,duration\np1,t1,1,2,200\n",
            "text/csv",
        )
    ).run()
    assert not at.exception, at.exception
    asked = [box for box in at.checkbox if box.label == "Load it anyway"]
    if local:
        assert not asked and not at.warning
        assert at.session_state["_rows"] == 1
        return
    assert asked and any("online demo" in w.value for w in at.warning)
    assert at.session_state["_rows"] == 0
    asked[0].check().run()
    assert not at.exception, at.exception
    assert at.session_state["_rows"] == 1


@pytest.mark.parametrize("local", [True, False], ids=["local", "hosted"])
def test_an_upload_box_refuses_a_zip_over_the_limit(monkeypatch, local):
    """Over the server's own limit there is nothing to tick: the zip is
    refused, and never read."""
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.ui import uploads

    monkeypatch.setattr(uploads, "is_loopback_url", lambda url: local)
    monkeypatch.setenv(UPLOAD_LIMIT_ENV, "30")
    at = AppTest.from_function(_upload_box_app, default_timeout=60).run()

    def upload(megabytes: float) -> None:
        data = _ZipUpload({"fixations.csv": _table(megabytes)}).getvalue()
        at.file_uploader[0].set_value(("fixations.zip", data, "application/zip")).run()
        assert not at.exception, at.exception

    upload(32.5)
    assert at.session_state["_rows"] == 0
    assert not at.warning and not at.checkbox
    (error,) = at.error
    assert "unzips to 33 MB" in error.value and "limit of 30 MB" in error.value

    upload(28)
    assert not at.error
    if local:
        assert at.session_state["_rows"] > 0
    else:
        assert "**28 MB** unzipped" in at.warning[0].value
        at.checkbox[0].check().run()
        assert at.session_state["_rows"] > 0
