"""Replace a file so that a reader sees the old file or the new one, never part
of one.

A writer that publishes a file other code may read at the same time (the
recovery cache, an imported study, a download, a publication file) goes
through `replace_file`: the new content is written to a temporary sibling
with a name of its own, so two processes writing the same file never share a
temporary, then moved over the destination in one rename. A failure at any
point deletes the temporary and leaves the destination as it was. A process
killed outright cannot delete it; `remove_stale_temporaries` sweeps those.

``durable=True`` also flushes the file and the folder entry to the disk, so a
power cut after the rename cannot leave an empty file under the new name.
``private=True`` keeps the file readable by its owner alone; otherwise it gets
the mode an ordinary ``open`` would give it, so a colleague on a shared
machine can read an exported file or a downloaded corpus.
"""

from __future__ import annotations

import contextlib
import logging
import os
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

_LOGGER = logging.getLogger(__name__)

#: What every temporary's name ends with, after a part of its own.
_SUFFIX = ".partial"


def _umask() -> int:
    """The process's umask. ``os.umask`` can only be read by setting it, so
    this sets it back at once; read once, at import, before any thread
    writes a file."""
    mask = os.umask(0o022)
    os.umask(mask)
    return mask


_PUBLIC_MODE = 0o666 & ~_umask()


def replace_file(
    destination: Path,
    write: Callable[[Path], object],
    *,
    durable: bool = False,
    private: bool = False,
) -> None:
    """Call ``write`` with a temporary path beside ``destination``, then move
    the file it wrote over ``destination``.

    The temporary is ``.<destination name>.<random>.partial``: hidden in a
    file manager, and matched by no pattern a reader globs for, such as
    ``*.parquet``.
    """
    handle, name = tempfile.mkstemp(
        dir=destination.parent, prefix=f".{destination.name}.", suffix=_SUFFIX
    )
    os.close(handle)
    temporary: Path | None = Path(name)
    try:
        if not private:
            os.chmod(name, _PUBLIC_MODE)
        write(Path(name))
        if durable:
            _sync_file(Path(name))
        os.replace(name, destination)
        temporary = None
        if durable:
            _sync_directory(destination.parent)
    finally:
        if temporary is not None:
            # A cleanup that fails in turn never masks the error (or the
            # cancel) that caused it.
            with contextlib.suppress(OSError):
                temporary.unlink(missing_ok=True)


def write_bytes(
    destination: Path, data: bytes, *, durable: bool = False, private: bool = False
) -> None:
    """`replace_file` for content already in memory."""
    replace_file(
        destination,
        lambda path: path.write_bytes(data),
        durable=durable,
        private=private,
    )


def write_text(
    destination: Path, text: str, *, durable: bool = False, private: bool = False
) -> None:
    """`replace_file` for UTF-8 text already in memory."""
    replace_file(
        destination,
        lambda path: path.write_text(text, encoding="utf-8"),
        durable=durable,
        private=private,
    )


def remove_stale_temporaries(destination: Path, older_than_s: float) -> None:
    """Delete the temporaries of ``destination`` that a killed writer left,
    those untouched for ``older_than_s`` seconds. One a live writer is still
    filling is newer, and is kept."""
    cutoff = time.time() - older_than_s
    for leftover in destination.parent.glob(f".{destination.name}.*{_SUFFIX}"):
        with contextlib.suppress(OSError):
            if leftover.is_file() and leftover.lstat().st_mtime < cutoff:
                leftover.unlink()


def _sync_file(path: Path) -> None:
    """Flush ``path``'s bytes to the disk, so a rename never publishes a file
    a power cut can leave empty."""
    with path.open("rb+") as handle:
        os.fsync(handle.fileno())


def _sync_directory(path: Path) -> None:
    """Flush ``path``'s entries (a rename into it) to the disk, as far as
    its filesystem allows. Best effort: the rename has already published the
    file, so a filesystem that cannot sync a folder (some network and shared
    mounts) must not fail the write. Windows opens no folder handle to sync."""
    if os.name == "nt":
        return
    try:
        descriptor = os.open(path, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    except OSError:
        _LOGGER.debug("Could not sync the folder %s", path, exc_info=True)
