"""`atomic_write`: a reader sees the old file or the new one, never part of one."""

from __future__ import annotations

import os
import stat
import threading
import time
from pathlib import Path

import pytest

from scanpath_studio.shared import atomic_write


def test_a_failed_write_leaves_the_old_file_and_no_temporary(tmp_path):
    target = tmp_path / "table.parquet"
    target.write_text("old")

    def fails(temporary: Path) -> None:
        temporary.write_text("half")
        raise OSError("disk full")

    with pytest.raises(OSError, match="disk full"):
        atomic_write.replace_file(target, fails, durable=True)
    assert target.read_text() == "old"
    assert [p.name for p in tmp_path.iterdir()] == ["table.parquet"]


def test_the_writer_fills_a_hidden_temporary_beside_the_destination(tmp_path):
    seen: list[Path] = []

    def write(temporary: Path) -> None:
        seen.append(temporary)
        temporary.write_bytes(b"new")

    target = tmp_path / "figure.svg"
    atomic_write.replace_file(target, write)
    assert target.read_bytes() == b"new"
    assert seen[0].parent == tmp_path
    assert seen[0].name.startswith(".figure.svg.")
    assert seen[0].suffix == ".partial"
    assert not seen[0].exists()


def test_writers_of_one_file_never_share_a_temporary(tmp_path):
    """Two processes (here threads) fetching the same file each write their
    own temporary, so neither publishes the other's half-written bytes."""
    target = tmp_path / "report.csv.zip"
    temporaries: list[Path] = []
    both_writing = threading.Barrier(2)

    def write(payload: bytes):
        def into(temporary: Path) -> None:
            temporaries.append(temporary)
            both_writing.wait(timeout=5)
            temporary.write_bytes(payload)

        return into

    threads = [
        threading.Thread(
            target=atomic_write.replace_file, args=(target, write(payload))
        )
        for payload in (b"a" * 1000, b"b" * 1000)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(set(temporaries)) == 2
    assert target.read_bytes() in (b"a" * 1000, b"b" * 1000)
    assert [p.name for p in tmp_path.iterdir()] == ["report.csv.zip"]


def test_text_and_bytes_round_trip(tmp_path):
    atomic_write.write_text(tmp_path / "m.json", '{"é": 1}', durable=True)
    atomic_write.write_bytes(tmp_path / "b.bin", b"\x00\x01")
    assert (tmp_path / "m.json").read_text(encoding="utf-8") == '{"é": 1}'
    assert (tmp_path / "b.bin").read_bytes() == b"\x00\x01"


def test_a_cancel_mid_write_leaves_no_temporary(tmp_path):
    class Cancelled(BaseException):
        pass

    def cancelled(temporary: Path) -> None:
        temporary.write_bytes(b"half")
        raise Cancelled

    with pytest.raises(Cancelled):
        atomic_write.replace_file(tmp_path / "report.csv.zip", cancelled)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
def test_a_published_file_gets_an_ordinary_files_mode(tmp_path):
    """A shared file (a download, an export) reads as one ``open`` would
    have made it; the recovery cache asks for owner-only."""
    plain = tmp_path / "plain.svg"
    plain.write_bytes(b"x")
    atomic_write.write_bytes(tmp_path / "shared.svg", b"x")
    atomic_write.write_bytes(tmp_path / "cache.parquet", b"x", private=True)
    assert stat.S_IMODE((tmp_path / "shared.svg").stat().st_mode) == stat.S_IMODE(
        plain.stat().st_mode
    )
    assert stat.S_IMODE((tmp_path / "cache.parquet").stat().st_mode) == 0o600


def test_only_old_temporaries_of_that_file_are_swept(tmp_path):
    target = tmp_path / "report.csv.zip"
    old = tmp_path / ".report.csv.zip.abc123.partial"
    live = tmp_path / ".report.csv.zip.def456.partial"
    other = tmp_path / ".other.zip.abc123.partial"
    for path in (old, live, other):
        path.write_bytes(b"x")
    long_ago = time.time() - 3600
    os.utime(old, (long_ago, long_ago))
    os.utime(other, (long_ago, long_ago))
    atomic_write.remove_stale_temporaries(target, older_than_s=600)
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted([live.name, other.name])
