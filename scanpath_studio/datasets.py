"""Loaders for public eye-tracking-while-reading corpora.

PoTeC (Potsdam Textbook Corpus, Jakobi et al. 2024,
https://github.com/DiLi-Lab/PoTeC) — a German corpus of 75 readers × 12
textbook texts — MultiplEYE (https://multipleye.eu), a large multilingual
corpus whose per-session, filename-keyed shape :func:`load_multipleye` adapts
to the generic pipeline, and OneStop Eye Movements (:func:`load_onestop`).
PoTeC and MultiplEYE between them exercise the two dataset shapes the
generic pipeline supports:

* **multi-file** — fixations ship as one TSV per reader × text
  (``reader0_b0_scanpath.tsv`` … 900 files), concatenated on load;
* **stimulus-level AoIs** — word bounding boxes ship once per *text* with no
  participant column, and are broadcast across readers
  (``data.broadcast_stimulus_words``).

PoTeC fixations carry no pixel coordinates — only the fixated character's
index. The loader reconstructs (x, y) as the center of that character's
bounding box from the per-text ``.ias`` AOI files, giving within-word landing
positions. (For AOI-sequence datasets *without* character AOIs, the generic
fallback places fixations at word-box centers instead.)

The sample data, a subset of OneStop the package does not ship, downloads
through the same helpers (:func:`download_sample_data`).

Typical use::

    from scanpath_studio.datasets import load_potec

    words, fixations = load_potec("data/PoTeC", download=True)
    fig = scanpath_studio.plot_scanpath(words, fixations, participant="0", trial="0_b0")
"""

from __future__ import annotations

import contextlib
import http.client
import io
import json
import logging
import re
import shutil
import ssl
import sys
import tempfile
import time
import urllib.error
import urllib.request
import warnings
import zipfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, SupportsInt, cast

import numpy as np
import pandas as pd
import truststore

if TYPE_CHECKING:
    from .api import ScanpathData


from . import atomic_write, progress
from .constants import MECO_RELEASE_LABELS

_LOGGER = logging.getLogger(__name__)

# PoTeC text p3 contains the German word "null" — pandas' default NA list
# would turn it into NaN (see the PoTeC README), so every PoTeC table is read
# with keep_default_na=False and this explicit list.
_POTEC_NA_VALUES = [
    "#N/A",
    "#N/A N/A",
    "#NA",
    "-1.#IND",
    "-1.#QNAN",
    "-NaN",
    "-nan",
    "1.#IND",
    "1.#QNAN",
    "<NA>",
    "N/A",
    "NA",
    "NaN",
    "None",
    "n/a",
    "nan",
    "",
]

_POTEC_TEXTS = [f"{domain}{i}" for domain in ("b", "p") for i in range(6)]

#: One OSF file version, pinned. ``osf.io/download/<id>`` with no version
#: serves whatever was uploaded last, and PoTeC's own files have been replaced
#: several times (the scanpaths archive is at version 5), so an unpinned
#: download could hand two users two corpora under one name — and the dataset
#: table's published figures would describe neither. A pin is the file's
#: version *and* its size in bytes, which the download is checked against.
_OSF_DOWNLOAD_URL = "https://osf.io/download/{resource}/?version={version}"


@dataclass(frozen=True)
class OsfFile:
    """One pinned OSF file: its storage id, version and size in bytes."""

    resource: str
    version: int
    size: int

    @property
    def url(self) -> str:
        return _OSF_DOWNLOAD_URL.format(resource=self.resource, version=self.version)


def _check_download_size(got: int, pin: OsfFile, detail: str) -> None:
    """Refuse a download that is not the pinned file."""
    if got != pin.size:
        raise OSError(
            f"{detail}: OSF sent a different file ({got:,} bytes, expected "
            f"{pin.size:,}). Try again later."
        )


# OSF storage ids from the PoTeC repo's download_data_files.py, each pinned to
# one version.
_POTEC_OSF_RESOURCES = {
    "scanpaths": OsfFile("thgv2", 5, 9_796_046),
    "fixations": OsfFile("53zwb", 2, 6_456_542),
    "reading_measures": OsfFile("g5jds", 6, 3_326_244),
}
#: The AOI files come from the PoTeC repo itself — pinned to a commit,
#: not ``main``, for the same reason as the OSF versions above.
_POTEC_REPO_COMMIT = "46247ca2aea5876311acf6b59338880d0bf5449d"
_POTEC_RAW_URL = (
    f"https://raw.githubusercontent.com/DiLi-Lab/PoTeC/{_POTEC_REPO_COMMIT}/{{path}}"
)


def _read_potec_tsv(path: Path) -> pd.DataFrame:
    return pd.read_csv(
        path, sep="\t", keep_default_na=False, na_values=_POTEC_NA_VALUES
    )


#: Download in reads of at most this size, reporting bytes after each — the
#: progress the card shows, and the checkpoint a Cancel stops at. Each is a
#: `read1`, which returns whatever has arrived: a `read` would wait for the
#: whole MiB, so on a 100 KB/s line Stop would take ~10 s to act.
_DOWNLOAD_CHUNK = 1 << 20
#: Seconds a download may wait on the network — to connect, or for its next
#: bytes — before giving up. Without it a stalled connection would block its
#: read forever, and Stop, which acts between reads, never could; the timeout
#: surfaces as an `OSError`, which both ⬇ Download buttons already report.
_DOWNLOAD_TIMEOUT_S = 60


def _content_length(response: http.client.HTTPResponse) -> int | None:
    value = response.headers.get("Content-Length")
    return int(value) if value and str(value).isdigit() else None


class _WrongSizeError(OSError):
    """A download that is not the size its caller pinned (`_read_body`)."""


def _read_body(
    response: http.client.HTTPResponse,
    write: Callable[[bytes], object],
    *,
    detail: str,
    size: int | None = None,
) -> None:
    """Hand ``response``'s body to ``write`` as it arrives, with progress.

    Only a body that arrives whole returns. `read1` returns ``b""`` on
    an early EOF — a server, proxy or load balancer closing the connection
    mid-body — exactly as at the real end, so a body shorter than its
    ``Content-Length`` is a `ConnectionError`; so is a chunked body cut short,
    which `http.client` raises as an `IncompleteRead` (an `HTTPException`, not
    an `OSError`). Both ⬇ Download buttons report an `OSError`, and a caller
    must never commit what was read.

    ``size`` is the body's exact size in bytes, for a pinned file: a body
    announced or arriving at any other size is a `_WrongSizeError`, raised
    before the first byte past ``size`` is written, so a server sending more
    can never fill the disk.
    """
    total = _content_length(response)
    if size is not None and total is not None and total != size:
        raise _WrongSizeError(f"{total:,} bytes, expected {size:,}")
    done = 0
    try:
        while chunk := response.read1(_DOWNLOAD_CHUNK):
            done += len(chunk)
            if size is not None and done > size:
                raise _WrongSizeError(f"more than {size:,} bytes")
            write(chunk)
            progress.report(
                done, total if size is None else size, unit="bytes", detail=detail
            )
    except http.client.HTTPException as exc:
        raise ConnectionError(
            f"the download stopped after {done:,} bytes; try again"
        ) from exc
    if total is not None and done < total:
        raise ConnectionError(
            f"the download stopped at {done:,} of {total:,} bytes; try again"
        )
    if size is not None and done != size:
        raise _WrongSizeError(f"{done:,} bytes, expected {size:,}")


def _open_url(url: str) -> http.client.HTTPResponse:
    """Open ``url`` for a download, trusting what the operating system trusts.

    Python's own `ssl` defaults read OpenSSL's CA list, which a python.org
    install on macOS ships empty until *Install Certificates.command* is run,
    and which never holds the root a TLS-inspecting campus or company proxy
    re-signs with. Either way every download would fail with
    ``CERTIFICATE_VERIFY_FAILED``. `truststore` verifies against the macOS
    Keychain / Windows certificate store / the system bundle instead, as the
    browser does.
    """
    context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    return cast(
        "http.client.HTTPResponse",
        urllib.request.urlopen(url, timeout=_DOWNLOAD_TIMEOUT_S, context=context),
    )


def _fetch_bytes(url: str, *, detail: str) -> bytes:
    """``url``'s body, read as it arrives with progress — all of it, or
    a `ConnectionError` (`_read_body`)."""
    with _open_url(url) as response:
        buffer = io.BytesIO()
        _read_body(response, buffer.write, detail=detail)
        return buffer.getvalue()


def _fetch_to_file(
    url: str, dest: Path, *, detail: str, size: int | None = None
) -> None:
    """Stream ``url`` into ``dest`` through a temporary file of this fetch's
    own (`atomic_write.replace_file`).

    The rename keeps an interrupted fetch from passing for a complete file,
    and it happens only once the whole body has arrived (`_read_body`, which
    also holds it to ``size`` when given); a cancel (or any failure) deletes
    the partial file. Two processes fetching the same file never write into
    one temporary; the ones a killed fetch left are swept first.
    """
    atomic_write.remove_stale_temporaries(dest, _STALE_DOWNLOAD_S)

    def fetch(temporary: Path) -> None:
        with _open_url(url) as response, temporary.open("wb") as out:
            _read_body(response, out.write, detail=detail, size=size)

    atomic_write.replace_file(dest, fetch)


_ISSUES_URL = "https://github.com/lacclab/scanpath-studio/issues"


def download_sample_data() -> Path:
    """Download the sample data unless it is already here; the folder holding it.

    The sample data, the subset of OneStop Eye Movements that
    [`load_sample_data`][scanpath_studio.api.load_sample_data] and
    [`load_sample_raw_gaze`][scanpath_studio.api.load_sample_raw_gaze] read,
    is not shipped in the package. Both download it on first use; call this to
    fetch it ahead of time, before working offline, say. It downloads one
    archive (about 7 MB) from Scanpath Studio's GitHub releases, checks it
    against the size and SHA-256 this version pins, and unpacks it into a
    folder of its own under the download folder the public datasets use:
    ``SCANPATH_STUDIO_DOWNLOAD_DIR`` when set, else ``data`` under the per-user
    data folder (``SCANPATH_STUDIO_DATA_HOME``, else ``~/.local/share/scanpath-studio``,
    or ``%LOCALAPPDATA%\\scanpath-studio`` on Windows). Nothing is downloaded
    when the files are already there, or when the package holds them, as a
    source checkout does.

    Returns:
        The folder holding the sample data.

    Raises:
        OSError: The download failed (no internet connection, say), or it is
            not the pinned archive.
    """
    from . import sample_store

    found = sample_store.sample_folder()
    if found is not None:
        return found
    folder = sample_store.download_folder()
    folder.parent.mkdir(parents=True, exist_ok=True)
    url = sample_store.ARCHIVE_URL
    prefix = f".{folder.name}-"
    _remove_stale_downloads(folder.parent, prefix)
    # Everything is fetched and unpacked in a folder of this download's own,
    # so two processes downloading at once never write the same file, and the
    # files appear under their name only once complete.
    work = Path(tempfile.mkdtemp(prefix=prefix, dir=folder.parent))
    try:
        archive = work / sample_store.ARCHIVE_NAME
        size = sample_store.ARCHIVE_SIZE / 1e6
        print(
            f"Downloading the sample data ({size:.1f} MB) from {url} …", file=sys.stderr
        )
        try:
            _fetch_to_file(
                url, archive, detail="Sample data", size=sample_store.ARCHIVE_SIZE
            )
        except _WrongSizeError as exc:
            raise _not_the_sample_archive(url, str(exc)) from exc
        except urllib.error.HTTPError as exc:
            # The server answered, so the connection is not what failed.
            raise OSError(
                f"Couldn't download the sample data from {url} ({exc}). Try "
                f"again later, or report it at {_ISSUES_URL} if it keeps failing."
            ) from exc
        except OSError as exc:
            reason = getattr(exc, "reason", None) or exc
            raise OSError(
                f"Couldn't download the sample data from {url} ({reason}). It is "
                "downloaded once, the first time it is used: check the internet "
                "connection and try again."
            ) from exc
        digest = sample_store.file_sha256(archive)
        if digest != sample_store.ARCHIVE_SHA256:
            raise _not_the_sample_archive(
                url, f"SHA-256 {digest}, expected {sample_store.ARCHIVE_SHA256}"
            )
        staging = work / "files"
        with zipfile.ZipFile(archive) as unpack:
            members = unpack.infolist()
            for index, member in enumerate(members, start=1):
                unpack.extract(member, staging)
                progress.report(
                    index,
                    len(members),
                    unit="files",
                    detail="Unpacking the sample data",
                )
        _move_into_place(staging, folder)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print(f"Saved the sample data to {folder}", file=sys.stderr)
    return folder


def _not_the_sample_archive(url: str, difference: str) -> OSError:
    return OSError(
        f"The sample data from {url} is not the archive this version of "
        f"Scanpath Studio expects ({difference}), so it was not used. Try again "
        "later."
    )


#: Seconds after which a sample-data download's own folder that nothing has
#: written to belongs to a download that was killed. A live one writes at least
#: every `_DOWNLOAD_TIMEOUT_S`, or gives up and removes its folder.
_STALE_DOWNLOAD_S = 10 * _DOWNLOAD_TIMEOUT_S


def _remove_stale_downloads(parent: Path, prefix: str) -> None:
    """Remove the folders under ``parent`` named ``prefix…`` that killed
    downloads left: a download removes its own when it ends, but a process
    killed outright cannot. One another process is still writing to is
    kept."""
    cutoff = time.time() - _STALE_DOWNLOAD_S
    for work in parent.glob(f"{prefix}*"):
        try:
            if not work.is_dir() or work.is_symlink():
                continue
            newest = max(
                [work.lstat().st_mtime, *(p.lstat().st_mtime for p in work.rglob("*"))]
            )
        except OSError:
            continue  # removed meanwhile by the download that owns it
        if newest < cutoff:
            shutil.rmtree(work, ignore_errors=True)


def _move_into_place(staging: Path, folder: Path) -> None:
    """Rename a complete download to ``folder``, or keep the copy another
    process put there first.

    The rename comes first, and fails on a folder that is there and not empty,
    so a complete copy another process has just renamed into place is never
    removed. Only a folder that is there and does not hold the sample (a copy
    cut short by hand, say) is replaced: moved aside into the download's own
    folder, which the download removes, then the rename tried again.
    """
    from .sample_store import holds_sample

    try:
        staging.replace(folder)
        return
    except OSError:
        if holds_sample(folder):
            return
    with contextlib.suppress(FileNotFoundError):
        folder.replace(staging.with_name(f"{staging.name}-replaced"))
    try:
        staging.replace(folder)
    except OSError:
        if not holds_sample(folder):
            raise


def download_potec(root: str | Path, *, fixation_source: str = "scanpaths") -> Path:
    """Download the PoTeC files :func:`load_potec` needs into ``root``.

    Fetches the per-trial eye-tracking archive (~10 MB zip) from PoTeC's OSF
    repository and the 24 per-text AOI files (word boxes + character boxes)
    from the PoTeC GitHub repo. Skips anything already present, so it's safe
    to call repeatedly (and it's a no-op on a full clone of the PoTeC repo
    where ``download_data_files.py`` has been run).

    ``fixation_source`` is ``"scanpaths"`` (default; temporally ordered
    fixations with word indices) or ``"fixations"``.
    """
    if fixation_source not in _POTEC_OSF_RESOURCES:
        raise ValueError(
            f"fixation_source must be one of {sorted(_POTEC_OSF_RESOURCES)}, "
            f"got {fixation_source!r}"
        )
    root = Path(root)

    eyetracking_dir = root / "eyetracking_data" / fixation_source
    if not eyetracking_dir.is_dir():
        pin = _POTEC_OSF_RESOURCES[fixation_source]
        print(f"Downloading PoTeC {fixation_source} from {pin.url} …")
        detail = f"PoTeC {fixation_source} archive"
        payload = _fetch_bytes(pin.url, detail=detail)
        _check_download_size(len(payload), pin, detail)
        target = root / "eyetracking_data"
        target.mkdir(parents=True, exist_ok=True)
        # Unpack into a staging folder and rename it into place only
        # when complete. A cancel mid-unpack would otherwise leave a partial
        # `scanpaths/` that `potec_present`'s "any .tsv" check accepts.
        staging = target / f".{fixation_source}.part"
        shutil.rmtree(staging, ignore_errors=True)
        try:
            with zipfile.ZipFile(io.BytesIO(payload)) as archive:
                members = [
                    m
                    for m in archive.namelist()
                    # The OSF zips carry macOS resource-fork cruft; keep only the
                    # real per-trial TSVs.
                    if m.startswith(f"{fixation_source}/") and m.endswith(".tsv")
                ]
                if not members:
                    # Say what is wrong, not that the staging folder is missing.
                    raise ValueError(
                        f"The PoTeC archive from {pin.url} holds no "
                        f"{fixation_source}/*.tsv files; its layout may have changed."
                    )
                for index, member in enumerate(members, start=1):
                    archive.extract(member, staging)
                    progress.report(
                        index,
                        len(members),
                        unit="files",
                        detail="Unpacking the archive",
                    )
            (staging / fixation_source).replace(eyetracking_dir)
        except zipfile.BadZipFile as exc:
            # A damaged archive — opened or extracted — is a data error
            # both ⬇ Download buttons report, not a raw traceback.
            raise ValueError(
                "The downloaded PoTeC archive is damaged; download it again."
            ) from exc
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    for text_id in _POTEC_TEXTS:
        for rel in (
            f"stimuli/word_aoi_texts/word_aoi_{text_id}.tsv",
            f"stimuli/aoi_texts/{text_id}.ias",
        ):
            dest = root / rel
            if dest.is_file():
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            url = _POTEC_RAW_URL.format(path=rel)
            print(f"Downloading {url} …")
            # Write to a temp file and atomically rename into place, so an
            # interrupted fetch never leaves a truncated AOI file that
            # `dest.is_file()` / `potec_present` would then treat as complete —
            # mirroring download_onestop.
            _fetch_to_file(url, dest, detail=f"AOI file {rel.rsplit('/', 1)[-1]}")
    return root


def potec_present(root: str | Path) -> bool:
    """True when ``root`` already holds the full PoTeC corpus a load needs.

    The app loads *every* text, so this requires the per-text word + character
    AOI files for **all** texts (exactly what :func:`download_potec` fetches),
    plus a populated eye-tracking folder. A lenient "any AOI file" check would
    pass a partial tree and then crash mid-load (`_potec_words` raises on the
    first missing text) with no way to recover; requiring all of them instead
    lets the app offer the Download button, which self-heals the gap. Cheap
    (path stats only), so the status shows without reading any CSV."""
    root = Path(root)
    base = root / "eyetracking_data"
    has_fixations = any(
        (base / s).is_dir() and any((base / s).glob("*.tsv"))
        for s in ("scanpaths", "fixations")
    )
    word_dir = root / "stimuli" / "word_aoi_texts"
    char_dir = root / "stimuli" / "aoi_texts"
    has_all_aoi = all(
        (word_dir / f"word_aoi_{text_id}.tsv").is_file()
        and (char_dir / f"{text_id}.ias").is_file()
        for text_id in _POTEC_TEXTS
    )
    return has_fixations and has_all_aoi


def potec_files(root: str | Path) -> list[Path]:
    """The files of PoTeC's that :func:`download_potec` writes, as ``root`` holds them now.

    The per-trial eye-tracking files of either fixation source and the per-text
    AOI files — what a load reads, and all a delete of the download may touch:
    anything else in the folder is not PoTeC's to remove.
    """
    root = Path(root)
    files = [
        path
        for source in _POTEC_OSF_RESOURCES
        for path in sorted((root / "eyetracking_data" / source).glob("*.tsv"))
    ]
    for text_id in _POTEC_TEXTS:
        for rel in (
            f"stimuli/word_aoi_texts/word_aoi_{text_id}.tsv",
            f"stimuli/aoi_texts/{text_id}.ias",
        ):
            if (root / rel).is_file():
                files.append(root / rel)
    return files


def _potec_words(root: Path, texts: Iterable[str]) -> pd.DataFrame:
    """Stimulus-level word table: one row per word per text, with boxes.

    PoTeC keys the text id in the AOI *filename* only; it becomes a regular
    ``text_id`` column here. Line indices come from the character-level
    ``.ias`` files (the word AOI files don't carry them) via the lines' y
    positions."""
    frames = []
    for text_id in texts:
        path = root / "stimuli" / "word_aoi_texts" / f"word_aoi_{text_id}.tsv"
        if not path.is_file():
            raise FileNotFoundError(
                f"PoTeC word AOI file not found: {path} — pass download=True "
                "or run PoTeC's download_data_files.py in a repo clone."
            )
        words = _read_potec_tsv(path)
        words["text_id"] = text_id

        ias = _read_potec_ias(root, text_id)
        # Character boxes on the same text line share start_y, so the char
        # AOIs give an exact y → line lookup for the word boxes.
        y_to_line = ias.drop_duplicates("start_y").set_index("start_y")["line"]
        words["line"] = words["start_y"].map(y_to_line)
        frames.append(words)
    return pd.concat(frames, ignore_index=True)


def _read_potec_ias(root: Path, text_id: str) -> pd.DataFrame:
    path = root / "stimuli" / "aoi_texts" / f"{text_id}.ias"
    if not path.is_file():
        raise FileNotFoundError(
            f"PoTeC character AOI file not found: {path} — pass download=True "
            "or run PoTeC's download_data_files.py in a repo clone."
        )
    return _read_potec_tsv(path)


def _potec_fixations(
    root: Path,
    texts: Iterable[str],
    readers: Iterable[Any] | None = None,
) -> pd.DataFrame:
    """Concatenated per-trial fixation files with reconstructed coordinates.

    Prefers ``eyetracking_data/scanpaths/`` (fixations in temporal order, with
    word indices) and falls back to ``eyetracking_data/fixations/``. Each
    fixation's (x, y) is the center of the fixated character's box from the
    per-text ``.ias`` file — PoTeC discards the original screen coordinates."""
    base = root / "eyetracking_data"
    source = next((s for s in ("scanpaths", "fixations") if (base / s).is_dir()), None)
    if source is None:
        raise FileNotFoundError(
            f"No PoTeC fixation data under {base} — expected a 'scanpaths' or "
            "'fixations' folder. Pass download=True, or run PoTeC's "
            "download_data_files.py in a repo clone."
        )
    suffix = "scanpath" if source == "scanpaths" else "fixations"

    reader_set = None if readers is None else {str(r) for r in readers}
    # Gather the files first, so the card can say "312 of 900 files".
    jobs: list[tuple[Path, pd.DataFrame]] = []
    for text_id in texts:
        char_boxes = _read_potec_ias(root, text_id)
        char_x = (char_boxes["start_x"] + char_boxes["end_x"]) / 2.0
        char_y = (char_boxes["start_y"] + char_boxes["end_y"]) / 2.0
        # A box with no AOI index places nothing: the merge below would match
        # it to every fixation with none (pandas joins NaN to NaN).
        centers = (
            pd.DataFrame({"aoi": char_boxes["aoi"], "x": char_x, "y": char_y})
            .dropna(subset=["aoi"])
            .drop_duplicates("aoi")
        )
        for path in sorted((base / source).glob(f"reader*_{text_id}_{suffix}.tsv")):
            reader_id = path.stem.removeprefix("reader").split("_")[0]
            if reader_set is not None and reader_id not in reader_set:
                continue
            jobs.append((path, centers))
    # "0 of N" before the first file, so a gated card is armed from the
    # start — a report only after each file would hide the first one.
    progress.report(0, len(jobs), unit="files")
    frames = []
    for index, (path, centers) in enumerate(jobs, start=1):
        fixations = _read_potec_tsv(path)
        located = fixations.merge(centers, on="aoi", how="left")
        located["character_aoi"] = located["aoi"]
        located["position_source"] = np.where(
            located["x"].notna() & located["y"].notna(),
            "character box center",
            "unknown",
        )
        frames.append(located)
        progress.report(index, len(jobs), unit="files")
    if not frames:
        raise FileNotFoundError(
            f"No PoTeC fixation files matched the requested readers/texts "
            f"under {base / source}."
        )
    return pd.concat(frames, ignore_index=True, sort=False)


# Column mappings from the raw PoTeC frames to the canonical schema. Explicit
# (rather than relying on auto-detection) so the loader stays stable even if
# PoTeC adds columns. No participant on words: the word boxes are
# stimulus-level and get broadcast across readers. Shared by load_potec and
# the app's PoTeC data source, which declares them over its auto-detection.
#
# A trial is one reader's reading of one text, so the fixations' Trial ID is
# the composite ``reader_id`` + ``text_id`` (``"0_b0"``): the text name alone
# repeats across all 75 readers. The word boxes stay keyed by text, and each
# reading finds its text's boxes through the Text ID both tables map.
POTEC_WORD_SCHEMA = dict(
    participant=None,
    trial="text_id",
    text_id="text_id",
    word_id="aoi",
    text="word",
    line="line",
    left="start_x",
    right="end_x",
    top="start_y",
    bottom="end_y",
)
POTEC_FIX_SCHEMA = dict(
    participant="reader_id",
    trial=["reader_id", "text_id"],
    text_id="text_id",
    duration="fixation_duration",
    x="x",
    y="y",
    fixation_id="fixation_index",
    word_id="word_index_in_text",
)

# PoTeC presentation monitor (DELL P2210, 60 Hz). Pass as ``canvas_size`` to
# plot_scanpath for true-to-scale rendering.
POTEC_MONITOR = (1680, 1050)

#: The screen MECO's figures are drawn on. MECO's reports do not record each
#: lab's monitor; almost every lab laid its texts out to x = 1800 px, all of
#: them fit 1920 px × 1080 px, and a few fixations far off the screen (past
#: 3000 px) would otherwise set an estimated canvas.
MECO_CANVAS = (1920, 1080)

#: OneStop's presentation monitor, which the sample data (a OneStop subset)
#: shares: Berzak et al. 2025, Sci Data 12:1995, Methods → Apparatus, a Dell
#: U2715H at 2560 px × 1440 px over a 597 mm × 336 mm display area. Every
#: lookup of a OneStop-derived source's screen reads it from here.
ONESTOP_MONITOR = (2560, 1440)


def potec_raw_frames(
    root: str | Path,
    *,
    readers: Iterable[Any] | None = None,
    texts: Iterable[str] | None = None,
    download: bool = False,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Raw (pre-normalization) PoTeC ``(words, fixations)`` frames.

    Same inputs as :func:`load_potec`, but returns the frames *before* schema
    normalization — for callers that run their own auto-detection / column
    mapping (e.g. the Streamlit app's PoTeC data source). Word boxes are
    stimulus-level (one row per word per text, ``text_id`` column, no
    participant); fixations carry reconstructed ``x``/``y`` from the fixated
    character's box center. Use :func:`load_potec` for the normalized,
    ready-to-plot frames.
    """
    root = Path(root)
    if download:
        download_potec(root)
    texts = list(texts) if texts is not None else list(_POTEC_TEXTS)
    unknown = sorted(set(texts) - set(_POTEC_TEXTS))
    if unknown:
        raise ValueError(f"Unknown PoTeC text ids: {unknown} (valid: {_POTEC_TEXTS})")
    return _potec_words(root, texts), _potec_fixations(root, texts, readers)


def load_potec(
    root: str | Path,
    *,
    readers: Iterable[Any] | None = None,
    texts: Iterable[str] | None = None,
    download: bool = False,
    names: str = "source",
) -> ScanpathData:
    """Load PoTeC as normalized ``(words, fixations)`` frames, ready to plot.

    A participant is a PoTeC reader id, as a string. A trial is one reader's reading of
    one text, ``<reader>_<text>`` (``"0_b0"``), and its ``text_id`` is the text:
    ``b0``–``b5`` are biology, ``p0``–``p5`` physics. The full corpus is 75 participants × 12
    texts = 900 trials.

    PoTeC's monitor was 1680×1050 (DELL P2210, 60 Hz). Pass that as ``canvas_size`` to
    [`plot_scanpath`][scanpath_studio.api.plot_scanpath] for true-to-scale rendering.

    Args:
        root: A clone of the PoTeC repository with its eye-tracking data downloaded, or
            any folder to download into.
        readers: Load only these readers (``[0, 1]``).
        texts: Load only these texts (``["b0", "p3"]``).
        download: Fetch the files the load needs into ``root`` on first use, about 10
            MB.
        names: ``"source"`` for PoTeC's own column names, ``"canonical"`` for the
            internal ones (see `api.load_scanpath_data`).

    Returns:
        A :class:`~scanpath_studio.api.ScanpathData`: the normalized
        ``(words, fixations)`` frames, with ``.column_names`` mapping the
        dataset's own column names.

    Examples:
        ```python
        import scanpath_studio as sps

        words, fixations = sps.load_potec("data/PoTeC", readers=[0], texts=["b0"])
        fig = sps.plot_scanpath(words, fixations, "0", "0_b0", canvas_size=(1680, 1050))
        ```
    """
    words_raw, fixations_raw = potec_raw_frames(
        root, readers=readers, texts=texts, download=download
    )

    return normalize_potec(words_raw, fixations_raw, names=names)


def normalize_potec(
    words_raw: pd.DataFrame, fixations_raw: pd.DataFrame, *, names: str
) -> ScanpathData:
    from . import api

    return api.load_scanpath_data(
        words=words_raw,
        fixations=fixations_raw,
        word_schema=dict(POTEC_WORD_SCHEMA),
        fix_schema=dict(
            POTEC_FIX_SCHEMA,
            word_id=(
                "word_index_in_text"
                if "word_index_in_text" in fixations_raw.columns
                else None
            ),
        ),
        names=names,
    )


# ---------------------------------------------------------------------------
# OneStop Eye Movements — 360-participant English corpus (Berzak et al. 2025,
# https://github.com/lacclab/OneStop-Eye-Movements). Distributed on OSF as
# interest-area (word) + fixation reports, split by reading **regime** and by
# trial **part** (which screen of a trial — title / question preview /
# paragraph / questions / answers / QA / feedback). The reports share the
# bundled demo's schema (the demo is a small subset of these parts), so
# the generic auto-detect → normalize pipeline handles every part with no
# part-specific column mapping — this loader only fetches, reads, and (when more
# than one part is loaded) folds the part into the trial identity so the parts
# don't collide.
#
# Two **variants**:
#   * ``public`` — the OSF download-on-demand release (this module fetches it).
#   * ``lacclab`` — a lab-processed local export with ~40 extra derived columns
#     (``unique_paragraph_id``, span indices, normalized dwell, …); a superset
#     of the public schema, so it flows through the same pipeline (and its
#     ``unique_paragraph_id`` wins in normalization). No download — a local path.
#
# Distinct from the env-var "OneStop (local export)" source
# (``data.load_onestop_server_bundle``), which serves a lacclab export via
# ``$ONESTOP_DATA_DIR`` and its per-pid shards for review-app deep links.
# ---------------------------------------------------------------------------

#: Every OneStop report is at OSF version 1 (2025-05-28); id → size in bytes,
#: the pin `download_onestop` checks against.
_ONESTOP_OSF_VERSION = 1
_ONESTOP_OSF_SIZES = {
    # all-regimes full release, interest areas
    "u7f9b": 8_287_933,
    "zn473": 23_885_174,
    "zhywq": 397_501_066,
    "tcv9h": 43_745_513,
    "q3shp": 130_794_114,
    "3j8av": 151_191_442,
    "t6n8v": 12_472_761,
    # all-regimes full release, fixations
    "uwz2e": 17_724_147,
    "7a3md": 41_597_351,
    "tbxdc": 597_284_698,
    "cmx6k": 64_566_806,
    "ax4md": 185_658_405,
    "fg7se": 207_300_032,
    "e76vz": 25_763_786,
    # per-regime Paragraph reports
    "xkgfz": 177_291_322,
    "ne4az": 288_349_184,
    "yxzte": 165_756_770,
    "bznfk": 245_787_943,
    "dwfk4": 28_875_267,
    "83ctd": 36_529_359,
    "ygjup": 25_606_136,
    "paqn8": 26_657_407,
}

# The seven trial parts (interest periods), in presentation order. Each maps to
# one interest-area + one fixation OSF report in the ``onestop-full`` release
# (all-regimes). Paragraph is the reading passage; the others are the surrounding
# screens (title, the pre/post question, its four answers, the correctness
# feedback) — except QA, which is not a screen: it is the Questions and Answers
# interest periods taken together (the corpus gives its page as "3+4"), so its
# fixations are theirs again. All share the Paragraph report schema
# (IA_LEFT/RIGHT/TOP/BOTTOM boxes, IA_LABEL word text, per-word reading measures),
# so every part renders as a scanpath. Keep the display order = presentation order.
ONESTOP_PARTS: tuple[str, ...] = (
    "Title",
    "Question_Preview",
    "Paragraph",
    "Questions",
    "Answers",
    "QA",
    "Feedback",
)
ONESTOP_DEFAULT_PARTS: tuple[str, ...] = ("Paragraph",)

# OSF ids for the all-regimes **full** release (every part), from the OneStop
# repo's download_data_files.py "onestop-full" group. kind → part → OSF id.
_ONESTOP_FULL_OSF = {
    "ia": {
        "Title": "u7f9b",
        "Question_Preview": "zn473",
        "Paragraph": "zhywq",
        "Questions": "tcv9h",
        "Answers": "q3shp",
        "QA": "3j8av",
        "Feedback": "t6n8v",
    },
    "fixations": {
        "Title": "uwz2e",
        "Question_Preview": "7a3md",
        "Paragraph": "tbxdc",
        "Questions": "cmx6k",
        "Answers": "ax4md",
        "QA": "fg7se",
        "Feedback": "e76vz",
    },
}

# OSF ids for the per-regime **Paragraph-only** releases (the four reading
# regimes each ship just the paragraph reports, filtered to that regime), from
# the "ordinary"/"information_seeking"/"repeated"/"information_seeking_repeated"
# groups. regime → kind → OSF id. Only the Paragraph part is regime-split on OSF;
# the other parts come from the all-regimes full release (see _ONESTOP_FULL_OSF).
_ONESTOP_REGIMES = {
    "ordinary": dict(ia="xkgfz", fixations="ne4az"),
    "information_seeking": dict(ia="yxzte", fixations="bznfk"),
    "repeated": dict(ia="dwfk4", fixations="83ctd"),
    "information_seeking_repeated": dict(ia="ygjup", fixations="paqn8"),
}

ONESTOP_VARIANTS = ("public", "lacclab")

# What makes a trial belong to a regime, as the corpus records it on
# every report — ``(question_preview, repeated_reading_trial)``. The per-regime
# Paragraph files are exactly these slices (checked against the OSF ordinary
# file: every row is ``(False, False)``), and the all-regimes reports of the
# other parts carry the same two columns, so they are cut to the regime by the
# same rule instead of handing every regime's trials to each one.
_ONESTOP_REGIME_FLAGS: dict[str, tuple[bool, bool]] = {
    "ordinary": (False, False),
    "information_seeking": (True, False),
    "repeated": (False, True),
    "information_seeking_repeated": (True, True),
}
_ONESTOP_REGIME_COLUMNS: tuple[str, ...] = (
    "question_preview",
    "repeated_reading_trial",
)


def onestop_regime_parts(regime: str) -> list[str]:
    """Every screen a reader in ``regime`` saw, in presentation order.

    The parts other than QA, and of those the question-preview screen only for
    the information-seeking regimes — its report holds no trial of the others,
    so loading it there would download a file to keep none of it. QA is left
    out: it repeats the Questions and Answers screens' fixations as
    one interest period, so loading it beside them counts each fixation twice
    and shows that stretch of the trial as a further screen. ``parts=["QA"]``
    still loads it on request.
    """
    if regime not in _ONESTOP_REGIME_FLAGS:
        raise ValueError(
            f"regime must be one of {sorted(_ONESTOP_REGIME_FLAGS)}, got {regime!r}"
        )
    preview, _ = _ONESTOP_REGIME_FLAGS[regime]
    return [
        p for p in ONESTOP_PARTS if p != "QA" and (preview or p != "Question_Preview")
    ]


def _keep_onestop_regime(frame: pd.DataFrame, regime: str) -> pd.DataFrame:
    """The rows of an all-regimes report that belong to ``regime``.

    A frame without the two flag columns is returned untouched: there is
    nothing to tell its regimes apart by.
    """
    from . import data

    if not set(_ONESTOP_REGIME_COLUMNS) <= set(frame.columns):
        return frame
    preview, repeated = _ONESTOP_REGIME_FLAGS[regime]
    mask = (data.coerce_flag(frame["question_preview"]) == preview) & (
        data.coerce_flag(frame["repeated_reading_trial"]) == repeated
    )
    return frame.loc[mask].reset_index(drop=True)


def _onestop_osf_resource(kind: str, part: str, regime: str) -> str | None:
    """OSF id for a (kind, part, regime), or None when not published.

    Paragraph is regime-split (four separate downloads); every other part only
    exists in the all-regimes full release, so it uses the full-release id
    regardless of regime."""
    if part == "Paragraph" and regime in _ONESTOP_REGIMES:
        return _ONESTOP_REGIMES[regime].get(kind)
    return _ONESTOP_FULL_OSF.get(kind, {}).get(part)


def onestop_report_path(
    root: Path, kind: str, regime: str, part: str = "Paragraph"
) -> Path:
    """Local path of a public-variant OneStop report CSV.zip.

    Paragraph uses the ``<kind>_Paragraph_<regime>.csv.zip`` name
    (per-regime download). Other parts are all-regimes, so they use
    ``<kind>_<Part>.csv.zip`` (matching the OSF full-release filenames)."""
    if part == "Paragraph":
        return root / f"{kind}_Paragraph_{regime}.csv.zip"
    return root / f"{kind}_{part}.csv.zip"


def _onestop_lacclab_report_path(root: Path, kind: str, part: str) -> Path:
    """Local path of a lacclab-variant OneStop report CSV.zip.

    The lacclab export names files plainly by part (no regime suffix) — e.g.
    ``ia_Paragraph.csv.zip`` / ``fixations_Paragraph.csv.zip`` — since a lacclab
    export folder holds one regime's reports."""
    return root / f"{kind}_{part}.csv.zip"


def _onestop_part_paths(
    root: Path, kind: str, regime: str, part: str, variant: str
) -> Path:
    """Dispatch to the public or lacclab path convention for one report."""
    if variant == "lacclab":
        return _onestop_lacclab_report_path(root, kind, part)
    return onestop_report_path(root, kind, regime, part)


#: What the download progress calls each OneStop report kind.
_ONESTOP_REPORT_NAMES = {"ia": "interest-area", "fixations": "fixation"}


def _normalize_onestop_parts(parts: Iterable[str] | None) -> list[str]:
    """Validate + order a requested parts selection (defaults to Paragraph)."""
    if not parts:
        return list(ONESTOP_DEFAULT_PARTS)
    requested = {str(p) for p in parts}
    unknown = sorted(requested - set(ONESTOP_PARTS))
    if unknown:
        raise ValueError(
            f"Unknown OneStop parts: {unknown} (valid: {list(ONESTOP_PARTS)})"
        )
    # Keep presentation order regardless of how they were passed.
    return [p for p in ONESTOP_PARTS if p in requested]


def onestop_present(
    root: str | Path,
    *,
    regime: str = "ordinary",
    parts: Iterable[str] | None = None,
    variant: str = "public",
) -> bool:
    """True when ``root`` holds the IA + fixation reports for every chosen part.

    Lets the app show a *found vs. download* status before any (large) read.
    ``variant`` selects the file-name convention (public OSF vs lacclab local)."""
    root = Path(root)
    for part in _normalize_onestop_parts(parts):
        for kind in ("ia", "fixations"):
            if not _onestop_part_paths(root, kind, regime, part, variant).is_file():
                return False
    return True


def onestop_files(
    root: str | Path, *, regime: str = "ordinary", parts: Iterable[str] | None = None
) -> list[Path]:
    """The OSF reports of a regime and its parts that ``root`` holds now.

    Exactly the files :func:`download_onestop` writes for them, so a folder
    that also holds a lab export or anything else gives up only these. Every
    part but Paragraph comes from the all-regimes release, so those files are
    the same for every regime that loads that part.
    """
    root = Path(root)
    return [
        path
        for part in _normalize_onestop_parts(parts)
        for kind in ("ia", "fixations")
        if (path := onestop_report_path(root, kind, regime, part)).is_file()
    ]


def onestop_download_bytes(regimes: Iterable[str]) -> int:
    """What :func:`download_onestop` fetches for every part of ``regimes``, in
    bytes, by the pinned sizes. A report two regimes share counts once."""
    resources = {
        resource
        for regime in regimes
        for part in onestop_regime_parts(regime)
        for kind in ("ia", "fixations")
        if (resource := _onestop_osf_resource(kind, part, regime)) is not None
    }
    return sum(_ONESTOP_OSF_SIZES[resource] for resource in resources)


def remove_downloaded_files(root: str | Path, files: Iterable[Path]) -> int:
    """Delete ``files`` from ``root``, and then the folders under it they emptied.

    Returns the bytes freed. A path outside ``root`` raises ``ValueError``
    before anything is deleted. A folder is removed only once empty, ``root``
    itself included, so whatever else the user keeps there stays with its
    folder.
    """
    root = Path(root).resolve()
    targets = [Path(path).resolve() for path in files]
    for path in targets:
        if not path.is_relative_to(root) or path == root:
            raise ValueError(f"{path} is not a file in {root}")
    freed = 0
    folders: set[Path] = set()
    for path in targets:
        size = path.stat().st_size
        path.unlink()
        freed += size
        folders.update(parent for parent in path.parents if parent.is_relative_to(root))
    # Deepest first, so a folder emptied by removing its subfolder goes too.
    for folder in sorted(folders, key=lambda f: len(f.parts), reverse=True):
        with contextlib.suppress(OSError):
            folder.rmdir()
    return freed


def download_onestop(
    root: str | Path,
    *,
    regime: str = "ordinary",
    parts: Iterable[str] | None = None,
) -> Path:
    """Download a OneStop regime + parts' IA + fixation reports into ``root``.

    Fetches the two CSV.zip reports for each chosen ``part`` from OneStop's OSF
    release into ``root``, skipping any already present, so it's safe to call
    repeatedly. The reports are large (tens to hundreds of MB each); caching them
    on disk means only the first load pays the download.

    ``regime`` is one of ``ordinary``, ``information_seeking``, ``repeated``,
    ``information_seeking_repeated``. ``parts`` is any subset of
    ``Title / Question_Preview / Paragraph / Questions / Answers / QA /
    Feedback`` (default: just Paragraph). Only Paragraph is regime-split on OSF;
    the other parts come from the all-regimes full release.

    (Download is a *public*-variant operation — the lacclab variant is a local
    export with no download URL.)
    """
    if regime not in _ONESTOP_REGIMES:
        raise ValueError(
            f"regime must be one of {sorted(_ONESTOP_REGIMES)}, got {regime!r}"
        )
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    for part in _normalize_onestop_parts(parts):
        for kind in ("ia", "fixations"):
            dest = onestop_report_path(root, kind, regime, part)
            if dest.is_file():
                continue
            resource = _onestop_osf_resource(kind, part, regime)
            if resource is None:
                continue
            pin = OsfFile(resource, _ONESTOP_OSF_VERSION, _ONESTOP_OSF_SIZES[resource])
            print(f"Downloading OneStop {regime} {part} {kind} report from {pin.url} …")
            # Write to a temp file and atomically rename into place, so an
            # interrupted write (killed process / full disk) never leaves a
            # truncated .csv.zip that `dest.is_file()` would then skip forever —
            # forcing a manual delete. The reports are large, so the window is real.
            detail = f"{part} {_ONESTOP_REPORT_NAMES[kind]} report"
            _fetch_to_file(pin.url, dest, detail=detail)
            try:
                _check_download_size(dest.stat().st_size, pin, detail)
            except OSError:
                dest.unlink(missing_ok=True)
                raise
    return root


# The public OSF release ships **no** ``unique_paragraph_id``, so the only
# text identity on its reports is ``paragraph_id`` — the paragraph's index
# *within its article*, 1..7. On its own that would make paragraph 3 of
# article 1 and paragraph 3 of article 27 the same text.
# So compose the ids the corpus's own tooling writes, in the same field order
# ``update_sample_data.add_unique_ids`` uses for the bundled demo. The demo is a
# subset of this corpus, so a trial must not change identity depending on which
# of the two was opened. The level is part of the *text* id there, and stays
# one here: OneStop's Advanced and Elementary renderings of a paragraph are
# different texts, not two views of one.
_ONESTOP_PARAGRAPH_ID_PARTS: tuple[str, ...] = (
    "article_batch",
    "article_id",
    "paragraph_id",
    "difficulty_level",
)
_ONESTOP_TRIAL_ID_PARTS: tuple[str, ...] = ("participant_id", "repeated_reading_trial")
#: Every source column the composition needs — handed to the planned read so
#: narrowing it can never quietly cost us the ids.
_ONESTOP_ID_COLUMNS: tuple[str, ...] = (
    _ONESTOP_PARAGRAPH_ID_PARTS + _ONESTOP_TRIAL_ID_PARTS
)


def compose_onestop_ids(frame: pd.DataFrame, *, mixed: bool = False) -> pd.DataFrame:
    """Give an OneStop report the ``unique_paragraph_id`` / ``unique_trial_id``
    the public release omits.

    Each id is composed only when the frame does not already carry it: the
    lacclab export ships its own ``unique_paragraph_id`` (in its own field
    order), and that is the publisher's identity — the trial id is composed
    *under* it rather than over it. A frame missing any of the composing
    columns is returned untouched: there is nothing to invent an id from.
    """
    columns = set(frame.columns)
    if "unique_paragraph_id" not in columns:
        if not set(_ONESTOP_PARAGRAPH_ID_PARTS) <= columns:
            return frame
        frame = frame.copy()
        frame["unique_paragraph_id"] = _join_ids(frame, _ONESTOP_PARAGRAPH_ID_PARTS)
    if "unique_trial_id" not in columns:
        if not set(_ONESTOP_TRIAL_ID_PARTS) <= columns:
            return frame
        frame = frame.copy()
        fields = ["participant_id", "unique_paragraph_id"]
        if mixed:
            # Use the supplied field, selected once for every report. Never
            # name a trial after its row order in one of the files.
            from .data import coerce_flag

            frame["repeated_reading_trial"] = coerce_flag(
                frame["repeated_reading_trial"]
            )
            fields.insert(1, "repeated_reading_trial")
        trial = _join_ids(frame, fields)
        frame["unique_trial_id"] = trial
    return frame


def _join_ids(frame: pd.DataFrame, columns: Iterable[str]) -> pd.Series:
    """``"_"``-joined string form of ``columns`` — one composed id per row.

    Each part goes through ``stable_id``, not a plain ``.astype(str)``
    — several of OneStop's own id components (``paragraph_id``, ``article_id``)
    are whole numbers, and one blank cell anywhere else in that CSV column is
    enough for pandas to read the whole thing as ``float64``. Left uncorrected
    here, the composed id would embed a ``.0`` that a plain string column on
    the other side of a join never has.
    """
    from . import data

    parts = [data.stable_id(frame[column]) for column in columns]
    joined = parts[0]
    for part in parts[1:]:
        joined = joined + "_" + part
    return joined


def _read_onestop_part(
    root: Path, kind: str, regime: str, part: str, variant: str
) -> pd.DataFrame:
    """Read one part's report and stamp a ``part`` column onto it.

    QA repeats the question words in the answer region with the *same* IA_ID, so
    its per-trial word ids aren't unique — drop the exact-duplicate rows so the
    fixation→word assignment (which keys on word id) keeps one box per word."""
    from . import data

    path = _onestop_part_paths(root, kind, regime, part, variant)
    if not path.is_file():
        raise FileNotFoundError(
            f"OneStop {regime} {part} {kind} report not found: {path} — pass "
            "download=True to fetch it from OSF (public variant), or point at a "
            "folder holding the lacclab reports."
        )
    # Read via data.read_mapped_table (not pd.read_csv directly): the OSF
    # .csv.zip archives wrap the CSV alongside macOS __MACOSX resource-fork
    # entries, which pandas' zip reader rejects ("Multiple files found in ZIP").
    # read_table's zip path filters that cruft and reads with low_memory=False —
    # and the planned read parses only the columns normalization keeps,
    # which is most of what a multi-gigabyte report costs.
    frame = data.read_mapped_table(
        path,
        kind="words" if kind == "ia" else "fixations",
        filter_fields=_ONESTOP_ID_COLUMNS + _ONESTOP_REGIME_COLUMNS,
    )
    # Only Paragraph is regime-split on OSF; every other public part
    # holds all four regimes' trials, so cut it to the one asked for.
    if variant == "public" and part != "Paragraph":
        frame = _keep_onestop_regime(frame, regime)
    frame["part"] = part
    if part == "QA":
        frame = frame.drop_duplicates()
    return frame


def onestop_parts_as_screens(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Make each part a *screen* of its trial, in presentation order.

    Every part of a reading shares its ``unique_trial_id`` — the title, the
    passage and the question screens are one trial, shown one after another —
    so the trial is left whole and the part is its screen: the ``part`` column
    is auto-detected as ``screen_id`` (`data_fields.SCREEN_ID_CANDIDATES`), and
    ``screen_index`` numbers the screens a trial *has* 1..N in `ONESTOP_PARTS`
    order. Per trial, because the Screen picker reads it as "n of N": not every
    reading has every part (only an article's first paragraph has a title
    screen, only the information-seeking regimes a question preview), and a
    fixed per-part number would read "3 of 6" on the second screen. Words and
    fixations are numbered from the screens both hold, so the two agree. Each
    screen keeps its own coordinate space and word boxes (`multipart.py`). A
    frame without the ``part`` / ``unique_trial_id`` columns is returned
    untouched.
    """
    keys = ["participant_id", "unique_trial_id"]
    needed = {*keys, "part"}
    if words.empty or not needed <= set(words.columns):
        return words, fixations
    order = {part: index for index, part in enumerate(ONESTOP_PARTS)}
    screens = words[[*keys, "part"]].drop_duplicates().astype(str)
    screens["_order"] = screens["part"].map(order)
    screens = screens.sort_values([*keys, "_order"], kind="stable")
    screens["screen_index"] = screens.groupby(keys, sort=False).cumcount() + 1
    screens = screens.drop(columns="_order")

    def _stamp(frame: pd.DataFrame) -> pd.DataFrame:
        if frame.empty or not needed <= set(frame.columns):
            return frame
        probe = frame[[*keys, "part"]].astype(str)
        index = probe.merge(screens, on=[*keys, "part"], how="left")["screen_index"]
        frame = frame.copy()
        frame["screen_index"] = index.to_numpy()
        return frame

    return _stamp(words), _stamp(fixations)


def onestop_raw_frames(
    root: str | Path,
    *,
    regime: str = "ordinary",
    parts: Iterable[str] | None = None,
    variant: str = "public",
    download: bool = False,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Raw (pre-normalization) OneStop ``(words, fixations)`` frames.

    Reads the interest-area + fixation reports for each chosen ``part`` of
    ``regime`` from ``root`` (fetching the public reports from OSF first when
    ``download=True``). The reports already match the bundled demo's schema, so
    the returned frames go through the same auto-detect → normalize path as an
    upload — no OneStop-specific column mapping is needed here.

    ``parts`` is any subset of the seven trial parts (default: Paragraph;
    :func:`onestop_regime_parts` lists every part of a regime). A public part
    other than Paragraph is cut to ``regime`` by its ``question_preview`` /
    ``repeated_reading_trial`` flags. Each part is a *screen* of its
    trial (``part`` → ``screen_id``, plus a ``screen_index`` in presentation
    order), so a reading's title, passage and question screens are one trial.
    ``variant`` is
    ``"public"`` (OSF release) or ``"lacclab"`` (a local lab-processed export;
    superset schema, no download).
    """
    if regime not in _ONESTOP_REGIMES:
        raise ValueError(
            f"regime must be one of {sorted(_ONESTOP_REGIMES)}, got {regime!r}"
        )
    if variant not in ONESTOP_VARIANTS:
        raise ValueError(
            f"variant must be one of {list(ONESTOP_VARIANTS)}, got {variant!r}"
        )
    part_list = _normalize_onestop_parts(parts)
    root = Path(root)
    if download and variant == "public":
        download_onestop(root, regime=regime, parts=part_list)

    reports = [(kind, part) for kind in ("ia", "fixations") for part in part_list]
    # "0 of N" first — one report here is a whole IA or fixation file,
    # so a report only after it would hide most of the load from a gated card.
    progress.report(0, len(reports), unit="reports")
    word_frames, fix_frames = [], []
    for index, (kind, part) in enumerate(reports, start=1):
        frame = _read_onestop_part(root, kind, regime, part, variant)
        (word_frames if kind == "ia" else fix_frames).append(frame)
        progress.report(index, len(reports), unit="reports")
    from .data import coerce_flag

    flags = {
        flag
        for part_frame in [*word_frames, *fix_frames]
        if "repeated_reading_trial" in part_frame
        for flag in coerce_flag(
            part_frame["repeated_reading_trial"].drop_duplicates()
        ).dropna()
    }

    def combine(frames: list[pd.DataFrame]) -> pd.DataFrame:
        return pd.concat(
            [compose_onestop_ids(frame, mixed=len(flags) > 1) for frame in frames],
            ignore_index=True,
            sort=False,
        )

    words = combine(word_frames)
    fixations = combine(fix_frames)
    if len(part_list) > 1:
        words, fixations = _onestop_drop_unmatched_screens(words, fixations)
    from .constants import ONESTOP_FONT_FAMILY, ONESTOP_FONT_PX
    from .data import with_onestop_title_weight, with_stimulus_font

    words = with_stimulus_font(words, ONESTOP_FONT_PX, ONESTOP_FONT_FAMILY)
    words = with_onestop_title_weight(words)
    return onestop_parts_as_screens(words, fixations)


def _onestop_drop_unmatched_screens(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Keep only the screens both reports have, loudly.

    Several parts make each part a screen, and ``multipart.validate_matching_parts``
    rejects fixations on a screen the interest-area report has no boxes for —
    which the OSF release has: its *Answers* fixation report holds 31 fixations of
    ``l55_519``'s first reading of ``2_9_2_Ele`` that its interest-area report
    has no row for. One such gap would otherwise abort the whole load, as
    ``_multipleye_drop_screens_without_boxes`` already guards against for
    MultiplEYE. A frame without the identity columns is returned untouched.
    """
    keys = ["participant_id", "unique_trial_id", "part"]
    if not (set(keys) <= set(words.columns) and set(keys) <= set(fixations.columns)):
        return words, fixations
    word_keys = pd.MultiIndex.from_frame(words[keys].astype(str))
    fix_keys = pd.MultiIndex.from_frame(fixations[keys].astype(str))
    shared = word_keys.unique().intersection(fix_keys.unique())
    keep_words = word_keys.isin(shared)
    keep_fix = fix_keys.isin(shared)
    omitted: list[tuple[str, ...]] = []
    for name, frame, keep in (
        ("word box", words, keep_words),
        ("fixation", fixations, keep_fix),
    ):
        if not keep.all():
            dropped = frame.loc[~keep, keys].drop_duplicates()
            missing = "Fixations" if name == "word box" else "Words"
            omitted.extend(
                (*row, missing)
                for row in dropped.astype(str).itertuples(index=False, name=None)
            )
            _LOGGER.warning(
                "OneStop: dropped %d %s row(s) on %d screen(s) the other report "
                "does not have (e.g. %s).",
                int((~keep).sum()),
                name,
                len(dropped),
                ", ".join(
                    "/".join(map(str, row)) for row in dropped.head(3).to_numpy()
                ),
            )
    # A fresh index: later steps align on it, and a gapped one is how a
    # positional assignment quietly lands on the wrong rows.
    kept = fixations.loc[keep_fix].reset_index(drop=True)
    _report_missing_screens(kept, omitted)
    return words.loc[keep_words].reset_index(drop=True), kept


def _report_missing_screens(
    frame: pd.DataFrame, omitted: list[tuple[str, ...]]
) -> None:
    """Keep the scope of an incomplete report distinct from an empty recording."""
    if omitted:
        frame.attrs["omitted_screens"] = omitted
        warnings.warn(
            f"{len(omitted):,} screens were left out because a report is missing. "
            "Check the Words and Fixations files for the same participants and screens.",
            UserWarning,
            stacklevel=3,
        )


def load_onestop(
    root: str | Path,
    *,
    regime: str = "ordinary",
    parts: Iterable[str] | None = None,
    variant: str = "public",
    download: bool = False,
    names: str = "source",
) -> ScanpathData:
    """Load OneStop as normalized ``(words, fixations)`` frames, ready to plot.

    OneStop's presentation monitor was 2560×1440 px (``ONESTOP_MONITOR`` in this
    module, where the source is cited). Pass that as ``canvas_size`` to
    [`plot_scanpath`][scanpath_studio.api.plot_scanpath] for true-to-scale rendering.
    The reports already match the bundled demo's schema, so they load through the same
    auto-detection as any other data.

    Args:
        root: A folder holding the OneStop reports, or (public variant only) to download
            them into.
        regime: ``"ordinary"``, ``"information_seeking"``, ``"repeated"`` or
            ``"information_seeking_repeated"``.
        parts: Any subset of ``Title``, ``Question_Preview``, ``Paragraph``,
            ``Questions``, ``Answers``, ``QA`` and ``Feedback``. Left out,
            ``Paragraph``.
        variant: ``"public"`` for the OSF release, ``"lacclab"`` for the lab's local
            export.
        download: Fetch the chosen regime and parts into ``root`` on first use. The
            public reports are large.
        names: ``"source"`` for OneStop's own column names, ``"canonical"`` for the
            internal ones (see `api.load_scanpath_data`).

    Returns:
        A :class:`~scanpath_studio.api.ScanpathData`: the normalized
        ``(words, fixations)`` frames, with ``.column_names`` mapping the
        dataset's own column names.

    Examples:
        ```python
        import scanpath_studio as sps

        words, fixations = sps.load_onestop(
            "data/OneStop", regime="ordinary", parts=["Paragraph"], download=True
        )
        pid, tid = sps.list_trials(words, fixations).iloc[0]  # one reading
        fig = sps.plot_scanpath(words, fixations, pid, tid, canvas_size=(2560, 1440))
        ```
    """
    words_raw, fixations_raw = onestop_raw_frames(
        root, regime=regime, parts=parts, variant=variant, download=download
    )

    from . import api

    return api.load_scanpath_data(words=words_raw, fixations=fixations_raw, names=names)


# ---------------------------------------------------------------------------
# MultiplEYE — multilingual eye-tracking-while-reading corpus
# (https://multipleye.eu). Tested against the read-only ZH/Chinese Zurich
# sample under ``data/MultiplEYE_ZH_CH_Zurich_1_2025``.
# ---------------------------------------------------------------------------
#
# Why a dedicated loader (the generic Upload flow can't do this on its own):
#
# * **Identity is in the path, not the columns.** Per-session folders
#   ``{pid}_ZH_CH_1_ET{1|2}/`` (under ``fixations/`` and ``scanpaths/``) hold
#   one comma-CSV per trial; none of the files carry a participant / trial /
#   stimulus column. We parse all four from the folder + file name.
# * **ET1 and ET2 read disjoint stimuli**, so a *reader* is the whole session
#   string — ``participant_id = "001_ZH_CH_1_ET1"`` — not the bare pid.
# * **One stimulus spans several screens** ``page_1..page_N`` (plus the
#   comprehension-question screens that follow them) which all reuse the *same*
#   on-screen coordinates. The loader models that directly: one reading of one
#   stimulus is **one trial** (``text_id == "<stimulus>"``, and
#   ``trial_id == "<session>_<stimulus>"`` once the frames are finished) whose
#   screens are the corpus's own ``page`` values — ``screen_id = "page_1"`` /
#   ``"question_4111"`` — each its own coordinate space (``multipart.py``).
#   ``screen_index`` is ranked from **that reader's own fixation onsets**, never
#   from the screen name: reading pages are shown in page order but the question
#   order is *shuffled per reader*. ``screen_kind`` (``reading`` | ``question``)
#   labels the two. ``familiarity_rating_screen_*`` / ``subject_difficulty_screen``
#   stay out: the corpus ships no AOI file for them, and
#   ``multipart.validate_matching_parts`` rejects word-box-less screens by design.
# * **Word boxes ship once per stimulus** (no participant) as *character*-level
#   AOI files ``stimuli_*/aoi_stimuli_*/<stimulus>_aoi.csv``. We aggregate chars
#   to one bounding box per (page, word_idx). ``word_idx`` is unique within a
#   page — hence within a screen — so it is the word id directly. The
#   **question** screens' boxes come from ``<stimulus>_aoi_questions.csv``, whose
#   rows are per *answer-layout version*: which version a reader saw is looked up
#   in ``stimuli_*/config/stimulus_order_versions_*.csv`` by their bare pid, so
#   question boxes are always per reader.
#
# Fixation source: ``scanpaths/`` (preferred — already page/word-tagged) or
# ``fixations/`` (raw onset/duration/x/y/page, no word linkage). The
# ``scanpaths/`` export is pre-filtered to reading pages, so **question screens
# are always read from ``fixations/``** whatever ``fixation_source`` says; the
# resulting mixed provenance inside one trial is visible as ``screen_kind``.

MULTIPLEYE_FIXATION_SOURCES = ("scanpaths", "fixations")


# The coordinates in a MultiplEYE export are relative to the stimulus image,
# which the experiment drew **centred** on a larger monitor (the text starts at
# the image's own margins). Placing them where the reader saw them needs both
# sizes, and each session set records its own in its config; nothing here is
# assumed from another lab's setup.


@dataclass(frozen=True)
class MultiplEYEScreen:
    """The screen one MultiplEYE session set was shown on, as its config says.

    Read from the stimulus config ``stimuli_*/config/config_*.py``
    (``RESOLUTION``, ``IMAGE_WIDTH_PX`` / ``IMAGE_HEIGHT_PX``, ``SCREEN_SIZE_CM``,
    ``DISTANCE_CM``, ``FONT_SIZE``, ``FONT``), with the lab configuration
    ``*_lab_configuration.json`` (``Monitor_resolution_in_px``,
    ``Screen_size_in_cm``, ``Distance_in_cm``) filling in what the stimulus
    config leaves out. A value neither file gives stays ``None``.
    """

    monitor_px: tuple[int, int] | None = None
    image_px: tuple[int, int] | None = None
    screen_size_cm: tuple[float, float] | None = None
    distance_cm: float | None = None
    font_px: float | None = None
    font_family: str | None = None

    @property
    def image_origin(self) -> tuple[float, float] | None:
        """Where the centred stimulus image's top-left corner sat on the monitor,
        or ``None`` when the monitor or the image size is unknown."""
        if self.monitor_px is None or self.image_px is None:
            return None
        return (
            (self.monitor_px[0] - self.image_px[0]) / 2,
            (self.monitor_px[1] - self.image_px[1]) / 2,
        )

    @property
    def placed(self) -> bool:
        """Whether the frames are drawn on the monitor (both sizes known)."""
        return self.image_origin is not None

    def missing(self) -> list[str]:
        """What the config did not say, in words, for a note beside the load."""
        out = []
        if self.monitor_px is None:
            out.append("the monitor resolution")
        if self.image_px is None:
            out.append("the stimulus image size")
        if self.font_px is None:
            out.append("the font size")
        return out


_CONFIG_NUMBER_RE = re.compile(r"-?[0-9]+(?:\.[0-9]+)?")


def _config_numbers(value: object) -> list[float]:
    """Every number in a config value: ``(1920, 1080)``, ``"60"``, ``[54.2, 30.5]``."""
    if value is None:
        return []
    return [float(n) for n in _CONFIG_NUMBER_RE.findall(str(value))]


def _config_assignment(text: str, name: str) -> str | None:
    """The right-hand side of ``NAME = …`` in a config ``.py``, or ``None``.

    Read by regex, never executed: the file imports lab-specific paths."""
    match = re.search(
        rf"^\s*{re.escape(name)}\s*=\s*(.+?)\s*(?:#.*)?$", text, re.MULTILINE
    )
    return cast("str", match.group(1)) if match else None


def _config_pair(
    value: object, convert: Callable[[float], float] = float
) -> tuple[Any, ...] | None:
    numbers = _config_numbers(value)
    return (convert(numbers[0]), convert(numbers[1])) if len(numbers) >= 2 else None


def _config_scalar(value: object) -> float | None:
    numbers = _config_numbers(value)
    return numbers[0] if numbers else None


def multipleye_screen_from_texts(
    config_text: str | None = None, lab_configuration_text: str | None = None
) -> MultiplEYEScreen:
    """The `MultiplEYEScreen` two config files describe, given their contents.

    ``config_text`` is the stimulus config (``config_*.py``) and
    ``lab_configuration_text`` the lab configuration (``*_lab_configuration.json``).
    Either may be ``None``. A lab configuration that is not valid JSON counts as
    absent."""
    py = config_text or ""
    lab: dict[str, Any] = {}
    if lab_configuration_text:
        try:
            parsed = json.loads(lab_configuration_text)
        except ValueError:
            parsed = {}
        lab = parsed if isinstance(parsed, dict) else {}

    monitor = _config_pair(_config_assignment(py, "RESOLUTION"), int) or _config_pair(
        lab.get("Monitor_resolution_in_px"), int
    )
    width = _config_scalar(_config_assignment(py, "IMAGE_WIDTH_PX"))
    height = _config_scalar(_config_assignment(py, "IMAGE_HEIGHT_PX"))
    image = (int(width), int(height)) if width and height else None
    size_cm = _config_pair(_config_assignment(py, "SCREEN_SIZE_CM")) or _config_pair(
        lab.get("Screen_size_in_cm")
    )
    distance = _config_scalar(_config_assignment(py, "DISTANCE_CM"))
    if distance is None:
        distance = _config_scalar(lab.get("Distance_in_cm"))
    font_px = _config_scalar(_config_assignment(py, "FONT_SIZE"))
    font_file = _config_assignment(py, "FONT")
    family = _multipleye_font_css(font_file.strip().strip("\"'")) if font_file else None
    return MultiplEYEScreen(
        monitor_px=monitor if monitor and min(monitor) > 0 else None,
        image_px=image if image and min(image) > 0 else None,
        screen_size_cm=size_cm if size_cm and min(size_cm) > 0 else None,
        distance_cm=distance if distance and distance > 0 else None,
        font_px=font_px if font_px and font_px > 0 else None,
        font_family=family,
    )


def multipleye_screen(root: str | Path) -> MultiplEYEScreen:
    """The `MultiplEYEScreen` a session set's own config files describe.

    Looks for ``stimuli_*/config/config_*.py`` and
    ``stimuli_*/config/*_lab_configuration.json`` under ``root``; a missing or
    unreadable file leaves its values ``None``."""
    root = Path(root)

    def _read(pattern: str) -> str | None:
        for path in sorted(root.glob(pattern)):
            try:
                return path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
        return None

    return multipleye_screen_from_texts(
        _read("stimuli_*/config/config_*.py"),
        _read("stimuli_*/config/*_lab_configuration.json"),
    )


def _multipleye_reading_ids(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Give every reading its own Trial ID: ``<session>_<stimulus>``.

    The loader keys a trial by its stimulus while it assembles the frames, and a
    stimulus is read by more than one session; the finished frames name each
    reading the way the other corpora do (``<participant>_<text>``), so a Trial
    ID is unique on its own. The Text ID stays the stimulus. Stimulus-level word
    boxes (no ``participant_id``) keep the stimulus as their Trial ID and attach
    to the readings by Text ID."""
    frames = []
    for frame in (words, fixations):
        if not frame.empty and {"participant_id", "stimulus"} <= set(frame.columns):
            frame = frame.copy()
            frame["trial_id"] = (
                frame["participant_id"].astype(str)
                + "_"
                + frame["stimulus"].astype(str)
            )
        frames.append(frame)
    return frames[0], frames[1]


def _multipleye_place_on_screen(
    words: pd.DataFrame, fixations: pd.DataFrame, screen: MultiplEYEScreen
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Draw the image-relative frames where the reader saw them.

    With both sizes known, shifts the word-box edges and the fixations by the
    centred image's origin, stamps the monitor as every fixation's screen
    (``canvas_width`` / ``canvas_height``, so `multipart.screen_canvas_size`
    reports it) and puts the stimulus image at that origin. Without them the
    coordinates stay image-relative, the image sits at ``(0, 0)`` and the
    screen is left for the data to suggest. The typeface is stamped whenever
    the config names one."""
    origin = screen.image_origin
    dx, dy = origin if origin is not None else (0.0, 0.0)
    if not words.empty:
        words = words.copy()
        for col, shift in (("left", dx), ("right", dx), ("top", dy), ("bottom", dy)):
            if col in words.columns:
                words[col] = pd.to_numeric(words[col], errors="coerce") + shift
    if not fixations.empty:
        fixations = fixations.copy()
        for col, shift in (("location_x", dx), ("location_y", dy)):
            if col in fixations.columns:
                fixations[col] = pd.to_numeric(fixations[col], errors="coerce") + shift
        if origin is not None and screen.monitor_px is not None:
            fixations["canvas_width"] = screen.monitor_px[0]
            fixations["canvas_height"] = screen.monitor_px[1]
    out = []
    for frame in (words, fixations):
        if not frame.empty and "image_path" in frame.columns:
            frame["image_x"] = dx
            frame["image_y"] = dy
        out.append(_multipleye_stamp_font(frame, screen.font_px, screen.font_family))
    return out[0], out[1]


def _multipleye_screen_kind(page: object) -> str:
    """``"reading"`` / ``"question"`` for a corpus ``page`` value, else ``""``.

    The empty string is what excludes a screen from the load — the rating and
    difficulty screens ship no AOI file, so they would be word-box-less screens
    and ``multipart.validate_matching_parts`` rejects those by design."""
    text = str(page)
    if text.startswith("page_"):
        return "reading"
    if text.startswith("question_"):
        return "question"
    return ""


def _multipleye_page_number(page: object) -> int | None:
    """The 1-based page number of a ``page_N`` screen, or None."""
    text = str(page)
    return int(text[5:]) if text.startswith("page_") and text[5:].isdigit() else None


# The question id inside a screen name. It appears **unpadded** on the fixations
# (``question_4111``) and **zero-padded to the stimulus id's width** in the AOI
# file (``Lit_Alchemist_4_question_04111_target``), so the two only ever join on
# ``int(question_id)`` — a string match silently finds nothing.
_MULTIPLEYE_QUESTION_RE = re.compile(r"question_(?P<qid>\d+)(?:_(?P<block>.+))?$")


def _multipleye_question_parts(page: object) -> tuple[int, str] | None:
    """``(question_id, aoi_block)`` for a question screen / AOI page, or None.

    ``question_4111`` → ``(4111, "stem")`` (the fixations' name and the AOI's
    stem block); ``Lit_Alchemist_4_question_04111_target`` → ``(4111, "target")``.
    """
    match = _MULTIPLEYE_QUESTION_RE.search(str(page))
    if match is None:
        return None
    block = cast("str | None", match.group("block"))
    return int(match.group("qid")), (block or "stem")


def _multipleye_question_screen_id(question_id: int) -> str:
    """The ``screen_id`` for a question screen — the fixations' own unpadded name."""
    return f"question_{question_id}"


def _multipleye_bare_pid(participant_id: object) -> int | None:
    """The integer pid inside a session string (``001_ZH_CH_1_ET1`` → 1)."""
    head = str(participant_id).split("_", 1)[0]
    return int(head) if head.isdigit() else None


# Per-trial file name: ``<session>_[PRACTICE_]trial_<n>_<stimulus>_<kind>``
# e.g. ``001_ZH_CH_1_ET1_trial_1_Lit_Alchemist_4_fixation`` or
#      ``001_ZH_CH_1_ET1_PRACTICE_trial_1_Enc_WikiMoon_13_scanpath``.
_MULTIPLEYE_TRIAL_RE = re.compile(
    r"^(?P<session>\d+_[A-Za-z]{2}_[A-Za-z]{2}_\d+_ET\d+)_"
    r"(?:(?P<practice>PRACTICE)_)?trial_(?P<trial_num>\d+)_"
    r"(?P<stimulus>.+)_(?P<kind>fixation|scanpath)$"
)


def _multipleye_parse_filename(stem: str) -> dict[str, Any] | None:
    """Parse a per-trial file stem into its identity parts, or ``None``."""
    match = _MULTIPLEYE_TRIAL_RE.match(stem)
    return match.groupdict() if match else None


def _multipleye_aoi_dir(root: Path) -> Path:
    """Locate the per-stimulus character-AOI directory under ``root``."""
    for aoi_dir in sorted(root.glob("stimuli_*/aoi_stimuli_*")):
        if aoi_dir.is_dir():
            return aoi_dir
    raise FileNotFoundError(
        f"No MultiplEYE AOI directory found under {root} — expected "
        "stimuli_*/aoi_stimuli_*/<stimulus>_aoi.csv files."
    )


# The stimulus images were rendered by the MultiplEYE pipeline with the FONT_SIZE
# (monitor px) + FONT declared in the stimulus config (``stimuli_*/config/
# config_*.py``). Carrying these onto the data lets the app reproduce the exact
# reading text true-to-scale instead of guessing the size from box geometry and
# rendering CJK in a generic fallback font. Known font files → a CSS family stack
# (the actual installed family name + sensible fallbacks); unknown ones get a
# humanised name + a monospace (and CJK, when the name says so) fallback.
_MULTIPLEYE_FONT_CSS = {
    "notosansmonocjksc": "'Noto Sans Mono CJK SC', 'Noto Sans CJK SC', monospace",
    "notosansmonocjktc": "'Noto Sans Mono CJK TC', 'Noto Sans CJK TC', monospace",
    "notosansmonocjkjp": "'Noto Sans Mono CJK JP', 'Noto Sans CJK JP', monospace",
    "notosansmonocjkkr": "'Noto Sans Mono CJK KR', 'Noto Sans CJK KR', monospace",
    "notosansmono": "'Noto Sans Mono', monospace",
}
_FONT_NAME_DROP = ("vf", "variable", "regular", "bold", "italic", "medium")


def _multipleye_font_css(font_file: str) -> str:
    """CSS font-family stack for a config ``FONT`` path (e.g. a ``.ttf`` filename)."""
    stem = re.sub(r"[^a-z0-9]", "", Path(font_file).stem.lower())
    for drop in _FONT_NAME_DROP:
        stem = stem.removesuffix(drop)
    if stem in _MULTIPLEYE_FONT_CSS:
        return _MULTIPLEYE_FONT_CSS[stem]
    # Unknown font: humanise the file stem (spaces at case/digit boundaries) and
    # append a monospace fallback, plus a CJK fallback when the name implies CJK.
    raw = Path(font_file).stem
    human = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Za-z])(?=[0-9])", " ", raw).strip()
    tail = "'Noto Sans CJK SC', monospace" if "cjk" in stem else "monospace"
    return f"'{human}', {tail}" if human else tail


def _multipleye_char_boxes(chars: pd.DataFrame, group: list[Any]) -> pd.DataFrame:
    """Aggregate character AOI rows to one bounding box per ``group``.

    Emits *edge* columns (``left/right/top/bottom``) in the stimulus image's
    own coordinates; `_multipleye_place_on_screen` moves them onto the monitor.
    Groups keep first-appearance order (the caller sorts the characters into
    reading order first)."""
    chars = chars.copy()
    chars["_right"] = chars["top_left_x"] + chars["width"]
    chars["_bottom"] = chars["top_left_y"] + chars["height"]
    boxes = (
        chars.groupby(group, sort=False)
        .agg(
            left=("top_left_x", "min"),
            top=("top_left_y", "min"),
            right=("_right", "max"),
            bottom=("_bottom", "max"),
            line_idx=("line_idx", "min"),
            word=("word", "first"),
        )
        .reset_index()
    )
    return boxes


def _multipleye_stamp_box_identity(boxes: pd.DataFrame, stimulus: str) -> pd.DataFrame:
    """Stamp the stimulus-level identity columns shared by every word box."""
    boxes["stimulus"] = stimulus
    # One reading of one stimulus is one trial; the screens inside it are the
    # corpus's own `page` values (mapped to `screen_id` by the schemas below).
    boxes["trial_id"] = stimulus
    boxes["text_id"] = stimulus
    boxes["genre"] = stimulus.split("_")[0]
    return boxes


def _multipleye_word_boxes_from_frame(
    chars: pd.DataFrame, stimulus: str
) -> pd.DataFrame:
    """Aggregate one stimulus' character-level AOI rows to one box per (page, word).

    Reading pages only (``page_*``) — question screens come from the sibling
    ``_aoi_questions`` file (:func:`_multipleye_question_boxes_from_frame`), whose
    layout is reader-specific. ``stimulus`` is the (CamelCase-canonical) name
    stamped into ``stimulus`` / ``text_id`` / ``genre`` / ``trial_id``. Emits
    *edge* columns (``left/right/top/bottom``) to match ``MULTIPLEYE_WORD_SCHEMA``
    (no participant — stimulus-level boxes broadcast across readers). Shared by
    the directory loader and the upload recipe; returns an empty frame if no
    reading-page rows (or no ``page`` column at all — e.g. a stray upload)."""
    if "page" not in chars.columns:
        return chars.iloc[0:0]
    chars = chars[chars["page"].astype(str).str.startswith("page_")].copy()
    if chars.empty:
        return chars
    boxes = _multipleye_char_boxes(chars, ["page", "word_idx"])
    boxes["screen_kind"] = "reading"
    return _multipleye_stamp_box_identity(boxes, stimulus)


def _multipleye_word_boxes(aoi_dir: Path, stimuli: Iterable[str]) -> pd.DataFrame:
    """Stimulus-level reading-page word boxes from the AOI files under ``aoi_dir``.

    One row per (stimulus, page, word_idx); raises if a stimulus' AOI file is
    missing (the directory loader knows exactly which file each stimulus needs)."""
    frames = []
    for stimulus in sorted(set(stimuli)):
        path = aoi_dir / f"{stimulus.lower()}_aoi.csv"
        if not path.is_file():
            raise FileNotFoundError(
                f"MultiplEYE AOI file not found for stimulus {stimulus!r}: {path}"
            )
        frames.append(_multipleye_word_boxes_from_frame(pd.read_csv(path), stimulus))
    return pd.concat(frames, ignore_index=True)


# --- Question screens: layout version → AOI blocks → per-screen word boxes ---


def _multipleye_versions_path(root: Path) -> Path | None:
    """The answer-layout version table under ``root``, or None."""
    return next(
        iter(sorted(root.glob("stimuli_*/config/stimulus_order_versions_*.csv"))),
        None,
    )


def _multipleye_layout_versions(frame: pd.DataFrame | None) -> dict[int, int]:
    """``{bare pid -> question-image layout version}`` from a versions table.

    ``stimulus_order_versions_*.csv`` has one row per ``version_number`` with an
    optional ``participant_id``; only the assigned rows matter. The file keys on
    the *participant*, not the session, so ET1 and ET2 share one version."""
    if frame is None or getattr(frame, "empty", True):
        return {}
    if not {"version_number", "participant_id"} <= set(frame.columns):
        return {}
    pid = pd.to_numeric(frame["participant_id"], errors="coerce")
    version = pd.to_numeric(frame["version_number"], errors="coerce")
    keep = pid.notna() & version.notna()
    return {int(p): int(v) for p, v in zip(pid[keep], version[keep])}


def _multipleye_read_layout_versions(root: Path) -> dict[int, int]:
    """Read the versions table under ``root`` (empty map when absent/unreadable)."""
    path = _multipleye_versions_path(root)
    if path is None:
        return {}
    try:
        frame = pd.read_csv(path)
    except (
        OSError,
        UnicodeDecodeError,
        pd.errors.ParserError,
        pd.errors.EmptyDataError,
    ):
        return {}
    return _multipleye_layout_versions(frame)


_QUESTION_KEY = ["_question_id", "_aoi_block"]


def _multipleye_question_block_order(chars: pd.DataFrame) -> pd.DataFrame:
    """``_block_order`` per (question, AOI block), by first-character geometry.

    The five blocks of a question screen (``stem`` + ``target`` + three
    distractors) are laid out around the screen, so reading order is the order of
    their first character: top, then left."""
    firsts = chars.groupby(_QUESTION_KEY, sort=False).head(1)
    firsts = firsts.sort_values(
        ["_question_id", "top_left_y", "top_left_x"], kind="stable"
    )
    order = firsts[_QUESTION_KEY].copy()
    order["_block_order"] = order.groupby("_question_id", sort=False).cumcount()
    return order


def _multipleye_question_boxes_from_frame(
    chars: pd.DataFrame, stimulus: str, version: int | None
) -> pd.DataFrame:
    """Question-screen word boxes for one stimulus at one answer-layout version.

    ``chars`` is a ``<stimulus>_aoi_questions.csv`` frame, whose ``page`` values
    name the AOI block (``Lit_Alchemist_4_question_04111_target``) or the question
    stem (``question_04111``) with the stimulus id **zero-padded** — the join back
    to the fixations' ``question_4111`` is therefore on ``int(question_id)``.

    Every block restarts ``word_idx`` at 0, so ``word_idx`` alone cannot be the
    word id: the blocks are put in reading order and one counter runs across
    them, with ``line_idx`` densely re-ranked the same way, so both are unique
    within the screen. The block name survives as ``aoi_block``, a genuinely
    useful per-word facet. Returns an empty frame when the file / version yields
    nothing."""
    if chars is None or getattr(chars, "empty", True) or "page" not in chars.columns:
        return pd.DataFrame()
    if "question_image_version" in chars.columns:
        if version is None:
            return pd.DataFrame()
        wanted = f"question_images_version_{int(version)}"
        # Filter BEFORE copying: the file holds every layout version (250 in the
        # ZH-CH sample), so this keeps well under 1% of the rows.
        chars = chars[chars["question_image_version"].astype(str) == wanted]
    parsed = chars["page"].map(_multipleye_question_parts)
    chars = chars[parsed.notna()].copy()
    if chars.empty:
        return pd.DataFrame()
    parsed = parsed[parsed.notna()]
    chars["_question_id"] = [int(value[0]) for value in parsed]
    chars["_aoi_block"] = [str(value[1]) for value in parsed]

    order = _multipleye_question_block_order(chars)
    sort_by = [
        column
        for column in ("line_idx", "char_idx_in_line", "char_idx")
        if column in chars.columns
    ]
    if sort_by:
        chars = chars.sort_values(_QUESTION_KEY + sort_by, kind="stable")
    # One aggregation for the whole stimulus/version rather than one per block:
    # the groups are ~10 rows each, so per-call pandas overhead would dominate.
    out = _multipleye_char_boxes(chars, _QUESTION_KEY + ["word_idx"])
    out = out.merge(order, on=_QUESTION_KEY, how="left").sort_values(
        ["_question_id", "_block_order", "line_idx", "word_idx"], kind="stable"
    )
    per_question = out.groupby("_question_id", sort=False)
    out["word_idx"] = per_question.cumcount()
    # Dense per-screen line ids: the group codes run in the sorted order above, so
    # subtracting each question's first code rebases them to 0.
    codes = out.groupby(_QUESTION_KEY[:1] + ["_block_order", "line_idx"], sort=False)
    line_key = codes.ngroup()
    out["line_idx"] = line_key - line_key.groupby(out["_question_id"]).transform("min")
    out["page"] = [_multipleye_question_screen_id(q) for q in out["_question_id"]]
    out = out.rename(columns={"_question_id": "question_id", "_aoi_block": "aoi_block"})
    out["screen_kind"] = "question"
    out = out.drop(columns=["_block_order"]).reset_index(drop=True)
    return _multipleye_stamp_box_identity(out, stimulus)


def _stamp_multipleye_fixations(
    df: pd.DataFrame, info: dict[str, Any], *, kinds: tuple[str, ...] = ("reading",)
) -> pd.DataFrame:
    """Filter to the wanted screen kinds and stamp identity parsed from a filename.

    ``info`` is a ``_multipleye_parse_filename`` dict; ``kinds`` selects which
    screens survive (``reading`` and/or ``question`` — see
    :func:`_multipleye_screen_kind`; every other screen is always dropped). Rows
    keep the corpus's own ``page`` as the ``screen_id`` and gain ``screen_kind``;
    ``trial_id`` is the stimulus while the frames are assembled
    (`_multipleye_reading_ids` names each reading once they are).
    ``name == 'fixation'`` filtering applies to the ``scanpaths`` export, which
    tags each row. Returns an empty frame if nothing remains (or the upload has no
    ``page`` column at all). Shared by the directory loader (one file) and the
    upload recipe (one source_file group)."""
    if "page" not in df.columns:
        return df.iloc[0:0]
    screen_kind = df["page"].map(_multipleye_screen_kind)
    df = df[screen_kind.isin(kinds)]
    if "name" in df.columns:  # scanpaths tag each row; keep fixations only
        df = df[df["name"] == "fixation"]
    if df.empty:
        return df
    df = df.copy()
    df["screen_kind"] = screen_kind.loc[df.index]
    session = info["session"]
    stimulus = info["stimulus"]
    # Image-relative until `_multipleye_place_on_screen`.
    df["location_x"] = pd.to_numeric(df["location_x"], errors="coerce")
    df["location_y"] = pd.to_numeric(df["location_y"], errors="coerce")
    df["participant_id"] = session
    df["participant"] = session.split("_", 1)[0]  # bare pid
    df["session"] = session.rsplit("_", 1)[-1]  # ET1 / ET2
    df["stimulus"] = stimulus
    df["text_id"] = stimulus  # stimulus-level grouping key (see word boxes)
    df["genre"] = stimulus.split("_")[0]
    df["is_practice"] = bool(info["practice"])
    df["trial_num"] = int(info["trial_num"])
    df["trial_id"] = stimulus
    return df


def _multipleye_fixations(
    root: Path,
    source: str,
    sessions: Iterable[str] | None,
    stimuli: Iterable[str] | None,
    *,
    include_question_screens: bool = True,
) -> pd.DataFrame:
    """Concatenated per-trial fixations, tagged with parsed identity columns.

    Identity (participant / session / stimulus → ``trial_id``, plus the screen)
    comes from the folder + file name. Reading pages come from ``source``
    (the word-tagged ``scanpaths/`` by preference; ``fixations/`` works too, with
    no ``word_idx``). **Question screens always come from ``fixations/``** — the
    ``scanpaths/`` export is pre-filtered to reading pages — so a default load
    keeps its word-tagged reading fixations and still shows the question screens;
    ``screen_kind`` marks the resulting mixed provenance."""
    base = root / source
    suffix = "scanpath" if source == "scanpaths" else "fixation"
    session_filter = None if sessions is None else {str(s) for s in sessions}
    stim_filter = None if stimuli is None else {str(s) for s in stimuli}
    raw_base = root / "fixations"
    want_questions = include_question_screens and (
        source == "fixations" or raw_base.is_dir()
    )
    kinds = (
        ("reading", "question")
        if source == "fixations" and want_questions
        else ("reading",)
    )

    def _wanted(path: Path) -> dict[str, Any] | None:
        info = _multipleye_parse_filename(path.stem)
        if info is None:
            return None
        if stim_filter is not None and info["stimulus"] not in stim_filter:
            return None
        return info

    # Keep only files `_wanted` will actually
    # read, so "N of M files" isn't inflated by ones a session/stimulus filter
    # (or an unparseable name) was always going to skip.
    reading = [
        (path, info)
        for session_dir in _multipleye_session_dirs(base, session_filter)
        for path in sorted(session_dir.glob(f"*_{suffix}.csv"))
        if (info := _wanted(path)) is not None
    ]
    # "0 of N" before the first file, so a gated card is armed from the
    # start — a report only after each file would hide the first one.
    progress.report(0, len(reading), unit="files")
    frames = []
    for index, (path, info) in enumerate(reading, start=1):
        stamped = _stamp_multipleye_fixations(pd.read_csv(path), info, kinds=kinds)
        if not stamped.empty:
            frames.append(stamped)
        progress.report(index, len(reading), unit="files")
    if not frames:
        raise FileNotFoundError(
            f"No MultiplEYE {source} files matched under {base} "
            f"(sessions={sessions}, stimuli={stimuli})."
        )
    if want_questions and source != "fixations":
        frames.extend(_multipleye_question_fixations(raw_base, session_filter, _wanted))
    return pd.concat(frames, ignore_index=True, sort=False)


def _multipleye_session_dirs(base: Path, session_filter: set[str] | None) -> list[Path]:
    """The session folders under ``base`` that ``session_filter`` keeps, sorted."""
    return sorted(
        path
        for path in base.iterdir()
        if path.is_dir() and (session_filter is None or path.name in session_filter)
    )


def _multipleye_question_fixations(
    raw_base: Path,
    session_filter: set[str] | None,
    wanted: Callable[[Path], dict[str, Any] | None],
) -> list[pd.DataFrame]:
    """The question-screen fixations under ``raw_base`` (the ``fixations/``
    export), one stamped frame per file ``wanted`` keeps that has any."""
    frames = []
    for session_dir in _multipleye_session_dirs(raw_base, session_filter):
        for path in sorted(session_dir.glob("*_fixation.csv")):
            info = wanted(path)
            if info is None:
                continue
            stamped = _stamp_multipleye_fixations(
                pd.read_csv(path), info, kinds=("question",)
            )
            if not stamped.empty:
                frames.append(stamped)
    return frames


# --- Screen ordering: the reader's own onsets, never the screen name ----------


def _multipleye_screen_order(
    fixations: pd.DataFrame, *, by_onset: bool
) -> pd.DataFrame:
    """One row per ``(participant_id, trial_id, page)`` with its 1-based order.

    ``by_onset`` ranks the screens by that reader's **first fixation onset**,
    which is the only correct order: reading pages are shown in page order, but
    the *question order is shuffled per reader* (``001_ZH_CH_1_ET1`` saw
    ``question_4132`` before ``question_4131``). The page-number fallback exists
    for the reading-pages-only load, where the word boxes stay stimulus-level and
    so must carry the same, reader-independent index the fixations do.

    Also returns ``_screen_onset`` — each screen's first onset, which re-zeroes
    ``onset`` into the per-screen clock (``onset`` itself stays parent-global)."""
    keys = ["participant_id", "trial_id", "page"]
    onsets = (
        fixations.assign(_onset=pd.to_numeric(fixations["onset"], errors="coerce"))
        .groupby(keys, sort=False)["_onset"]
        .min()
        .reset_index()
        .rename(columns={"_onset": "_screen_onset"})
    )
    numbers = onsets["page"].map(_multipleye_page_number)
    if not by_onset and numbers.notna().all():
        onsets["screen_index"] = numbers.astype(int)
    else:
        onsets["screen_index"] = (
            onsets.groupby(["participant_id", "trial_id"])["_screen_onset"]
            .rank(method="first")
            .astype(int)
        )
    return onsets


# Explicit schemas from the raw MultiplEYE frames to the canonical schema (no
# participant on words — stimulus-level boxes broadcast across readers). The
# corpus's own ``page`` is the ``screen_id``, so one trial keeps every screen of
# a reading in its own coordinate space (``data._copy_screen_fields`` already
# accepts all of these keys, so nothing in data.py needs plumbing for them).
MULTIPLEYE_WORD_SCHEMA = dict(
    participant=None,
    trial="trial_id",
    text_id="text_id",
    word_id="word_idx",
    text="word",
    line="line_idx",
    left="left",
    right="right",
    top="top",
    bottom="bottom",
    screen_id="page",
    screen_index="screen_index",
)
MULTIPLEYE_FIX_SCHEMA = dict(
    participant="participant_id",
    trial="trial_id",
    text_id="text_id",
    duration="duration",
    timestamp="onset",
    x="location_x",
    y="location_y",
    word_id="word_idx",
    screen_id="page",
    screen_index="screen_index",
    # `onset` stays the parent-global clock; this is it re-zeroed per screen.
    screen_timestamp="screen_timestamp_ms",
    canvas_width="canvas_width",
    canvas_height="canvas_height",
)


def multipleye_fix_schema(fixations: pd.DataFrame) -> dict[str, Any]:
    """The fixation schema matching a raw MultiplEYE fixation frame.

    The word index comes only with the ``scanpaths`` export, and the screen only
    when the session set's config gives the monitor and image size
    (`MultiplEYEScreen.placed`); a field whose column is absent is left
    unmapped."""
    columns = set(getattr(fixations, "columns", ()))
    schema: dict[str, Any] = dict(MULTIPLEYE_FIX_SCHEMA)
    for field, column in (
        ("word_id", "word_idx"),
        ("canvas_width", "canvas_width"),
        ("canvas_height", "canvas_height"),
    ):
        if column not in columns:
            schema[field] = None
    return schema


# When per-reader reading measures or question screens are present, the word
# boxes carry a real ``participant_id`` (per reader) and the per-reader IA_*
# measures, so they take the participant branch in ``data.normalize`` (no
# stimulus-level broadcast).
MULTIPLEYE_WORD_SCHEMA_PER_READER = dict(
    MULTIPLEYE_WORD_SCHEMA, participant="participant_id"
)


def multipleye_word_schema(words: pd.DataFrame) -> dict[str, Any]:
    """The word schema matching a raw MultiplEYE word frame's shape.

    Per-reader boxes (reading measures and/or question screens attached) carry a
    ``participant_id`` and must NOT be broadcast; stimulus-level boxes must."""
    return dict(
        MULTIPLEYE_WORD_SCHEMA_PER_READER
        if "participant_id" in getattr(words, "columns", ())
        else MULTIPLEYE_WORD_SCHEMA
    )


# --- Side data: questions / reader metadata / reading measures / page images ---

# Reader-metadata columns carried from participant_data.csv → namespaced ``pp_*``.
MULTIPLEYE_PARTICIPANT_META_COLS = {
    "age": "pp_age",
    "gender": "pp_gender",
    "native_language_1": "pp_native_language",
    "years_education": "pp_years_education",
    "level_education": "pp_education_level",
}

# MultiplEYE reading-measure column → the canonical EyeLink IA_* name the app
# already recognizes (``data.WORD_OPTIONAL_FIELDS``) and prefers over recomputed
# measures. Regression in/out *flags* are derived from the counts (RR is
# "re-reading", not a regression flag, so it is intentionally not mapped).
MULTIPLEYE_RM_MAP = {
    "FFD": "IA_FIRST_FIXATION_DURATION",
    "FPRT": "IA_FIRST_RUN_DWELL_TIME",  # first-pass / gaze duration
    "TFT": "IA_DWELL_TIME",  # total fixation time
    "TFC": "IA_FIXATION_COUNT",
    "RPD_inc": "IA_REGRESSION_PATH_DURATION",
    "TRC_in": "IA_REGRESSION_IN_COUNT",
    "TRC_out": "IA_REGRESSION_OUT_COUNT",
    "skipped": "IA_SKIP",
}

# Reading-measures file name: the stimulus part has NO trailing ``_<id>``.
_MULTIPLEYE_RM_RE = re.compile(
    r"^(?P<session>\d+_[A-Za-z]{2}_[A-Za-z]{2}_\d+_ET\d+)_"
    r"(?:(?P<practice>PRACTICE)_)?trial_(?P<trial_num>\d+)_"
    r"(?P<stim_name>.+)_reading_measures$"
)


def _multipleye_questions_path(root: Path) -> Path | None:
    """The comprehension-questions workbook under ``root``, or None."""
    return next(
        iter(sorted(root.glob("stimuli_*/multipleye_comprehension_questions_*.xlsx"))),
        None,
    )


def _multipleye_image_dir(root: Path) -> tuple[Path, str] | None:
    """``(stimulus-images dir, language tag)`` or None.

    The language is read from the directory name (``stimuli_images_zh_ch_1`` →
    ``zh``), never hardcoded, so other MultiplEYE languages work."""
    for d in sorted(root.glob("stimuli_*/stimuli_images_*")):
        if d.is_dir():
            parts = d.name.removeprefix("stimuli_images_").split("_")
            return d, (parts[0] if parts and parts[0] else "")
    return None


def _multipleye_question_image_dir(root: Path) -> tuple[Path, str] | None:
    """``(question-images dir, language tag)`` or None.

    Holds one ``question_images_version_<N>/`` per answer layout; the images are
    the same size as a page image, so they sit at the same origin."""
    for d in sorted(root.glob("stimuli_*/question_images_*")):
        if d.is_dir():
            parts = d.name.removeprefix("question_images_").split("_")
            return d, (parts[0] if parts and parts[0] else "")
    return None


def _multipleye_questions_from_frame(qs: pd.DataFrame) -> dict[str, Any]:
    """``{stimulus -> JSON list of comprehension questions}`` from a questions
    frame (workbook sheet 0), joined by ``stimulus_name + "_" + stimulus_id``."""
    if (
        qs is None
        or qs.empty
        or not {"stimulus_name", "stimulus_id"} <= set(qs.columns)
    ):
        return {}
    sort_cols = [c for c in ("condition_no", "question_no") if c in qs.columns]
    out: dict[str, Any] = {}
    for (name, sid), group in qs.groupby(["stimulus_name", "stimulus_id"]):
        if sort_cols:
            group = group.sort_values(sort_cols)
        items = []
        for r in group.to_dict("records"):
            distractors = [
                str(r[c]).strip()
                for c in ("distractor_a", "distractor_b", "distractor_c")
                if c in qs.columns
                and str(r.get(c, "nan")).strip().lower() not in ("", "nan")
            ]
            items.append(
                {
                    "question": str(r.get("question", "")),
                    "target": str(r.get("target", "")),
                    "distractors": distractors,
                    "condition": str(r.get("condition_name", "")),
                    "question_no": (
                        int(r["question_no"])
                        if "question_no" in qs.columns
                        and pd.notna(r.get("question_no"))
                        else None
                    ),
                }
            )
        out[f"{name}_{int(cast('str | SupportsInt', sid))}"] = json.dumps(
            items, ensure_ascii=False
        )
    return out


def _multipleye_questions_by_stimulus(xlsx_path: Path) -> dict[str, Any]:
    """Read the comprehension workbook and return ``{stimulus -> questions JSON}``.

    Comprehension questions are optional enrichment, a per-stimulus JSON
    column; the scanpaths and word boxes don't depend on them, so a workbook
    that cannot be read is skipped with a warning and yields an empty map."""
    from python_calamine import CalamineError

    from .data import EXCEL_ENGINE

    try:
        frame = pd.read_excel(xlsx_path, sheet_name=0, engine=EXCEL_ENGINE)
    except (CalamineError, OSError, ValueError) as exc:
        _LOGGER.warning(
            "MultiplEYE: could not read the comprehension questions in %s (%s); "
            "loading without them.",
            xlsx_path,
            exc,
        )
        return {}
    return _multipleye_questions_from_frame(frame)


def _normalize_multipleye_participant_meta(
    df: pd.DataFrame | None,
) -> pd.DataFrame | None:
    """Select + namespace reader-metadata columns from a participant_data frame.

    One row per ``(participant_id:Int64, session:str)``; None if the join keys
    are absent. Used by both the directory loader and the upload path."""
    if df is None or not {"participant_id", "session"} <= set(df.columns):
        return None
    keep = {
        src: dest
        for src, dest in MULTIPLEYE_PARTICIPANT_META_COLS.items()
        if src in df.columns
    }
    out = df[["participant_id", "session", *keep]].copy()
    out["participant_id"] = pd.to_numeric(
        out["participant_id"], errors="coerce"
    ).astype("Int64")
    out["session"] = out["session"].astype(str)
    return out.rename(columns=keep).drop_duplicates(["participant_id", "session"])


def _multipleye_participant_meta(root: Path) -> pd.DataFrame | None:
    """Reader metadata from ``participant_data.csv`` (namespaced ``pp_*``), or None.

    The metadata is optional enrichment, so a file that cannot be parsed (empty,
    truncated, not text) is skipped with a warning rather than failing the load."""
    path = root / "participant_data.csv"
    if not path.is_file():
        return None
    try:
        frame = pd.read_csv(path)
    except (
        OSError,
        UnicodeDecodeError,
        pd.errors.ParserError,
        pd.errors.EmptyDataError,
    ) as exc:
        _LOGGER.warning(
            "MultiplEYE: could not read %s (%s); loading without reader metadata.",
            path,
            exc,
        )
        return None
    return _normalize_multipleye_participant_meta(frame)


def _merge_multipleye_participant_meta(
    fixations: pd.DataFrame, meta: pd.DataFrame | None
) -> pd.DataFrame:
    """Left-merge reader metadata onto fixations by ``(int(participant), session)``.

    The bare pid is zero-padded text on the fixations (``001``) but an integer in
    participant_data (``1``) — join on the int-coerced value, never the string."""
    if meta is None or fixations.empty:
        return fixations
    fixations = fixations.copy()
    fixations["_pid_int"] = pd.to_numeric(
        fixations["participant"], errors="coerce"
    ).astype("Int64")
    meta = meta.rename(columns={"participant_id": "_pid_int"})
    merged = fixations.merge(meta, on=["_pid_int", "session"], how="left")
    return merged.drop(columns=["_pid_int"])


def _multipleye_read_reading_measures(
    root: Path,
    sessions: Iterable[str] | None,
    stim_namemap: dict[str, Any],
) -> pd.DataFrame:
    """Per-(reader, page, word) reading measures, columns renamed to IA_*.

    ``stim_namemap`` resolves the id-stripped file-name stimulus (``Lit_Alchemist``)
    to the full stimulus (``Lit_Alchemist_4``). One row per ``(participant_id,
    stimulus, page, word_idx)``, the key the word boxes merge on, so the merge
    never multiplies a box. Empty frame if none found.

    A reader can have several files for one stimulus (a practice run of a
    stimulus also read for real, a restarted trial), while the fixations of all
    of them form the one reading ``<session>_<stimulus>``. Merging every file
    would repeat each of that reader's word boxes once per file, so one is kept,
    as `_rm_rank` orders them; the others are named in a warning. Files of
    stimuli outside this load are left out."""
    frames = []
    for (session, stimulus), files in _multipleye_rm_files(
        root / "reading_measures", sessions, stim_namemap
    ).items():
        read = [
            (_rm_rank(df, practice=practice, trial=trial, name=path.name), path, df)
            for practice, trial, path in files
            if (df := _multipleye_rm_frame(path)) is not None
        ]
        if not read:
            _LOGGER.warning(
                "MultiplEYE: no reading measures in %s for reader %s, stimulus %s.",
                ", ".join(sorted(path.name for _p, _t, path in files)),
                session,
                stimulus,
            )
            continue
        _rank, kept, df = min(read, key=lambda candidate: candidate[0])
        used = kept.name
        if len(files) > 1:
            skipped = sorted(path.name for _p, _t, path in files if path.name != used)
            _LOGGER.warning(
                "MultiplEYE: reader %s has %d reading-measures files for %s; "
                "using %s and skipping %s.",
                session,
                len(files),
                stimulus,
                used,
                ", ".join(skipped),
            )
        frames.append(df.assign(participant_id=session, stimulus=stimulus))
    if not frames:
        return pd.DataFrame()
    rm = pd.concat(frames, ignore_index=True, sort=False)
    return rm.drop_duplicates(["participant_id", "stimulus", "page", "word_idx"])


#: The measures that are positive exactly where a word was fixated.
_FIXATION_MEASURES = (
    "IA_FIXATION_COUNT",
    "IA_DWELL_TIME",
    "IA_FIRST_FIXATION_DURATION",
)


def _rm_rank(
    rm: pd.DataFrame, *, practice: bool, trial: int, name: str
) -> tuple[bool, bool, int, int, int, str]:
    """Sorts first the reading-measures file to keep of a reader's several for
    one stimulus: one that records a fixated word, then not a practice run, then
    the most fixated words (an export lists every word, read or not, so an
    aborted attempt has as many rows as the full run), then the most rows, then
    the lowest trial number."""
    cols = [c for c in _FIXATION_MEASURES if c in rm.columns]
    fixated = int((rm[cols].fillna(0) > 0).any(axis=1).sum()) if cols else 0
    return (fixated == 0, practice, -fixated, -len(rm), trial, name)


def _multipleye_rm_frame(path: Path) -> pd.DataFrame | None:
    """One reading-measures file's rows with their columns renamed to IA_*, or
    ``None`` when it holds none: empty, unreadable, or without ``page`` and
    ``word_idx``."""
    try:
        df = pd.read_csv(path)
    except pd.errors.EmptyDataError:
        return None
    except (pd.errors.ParserError, UnicodeDecodeError, OSError) as exc:
        _LOGGER.warning("MultiplEYE: could not read %s (%s).", path.name, exc)
        return None
    if df.empty or "page" not in df.columns or "word_idx" not in df.columns:
        return None
    measures = [c for c in MULTIPLEYE_RM_MAP if c in df.columns]
    df = df[["page", "word_idx", *measures]].rename(columns=MULTIPLEYE_RM_MAP)
    # A measure is a number: a missing-value marker such as EyeLink's "." reads
    # as missing rather than failing the comparisons below.
    renamed = [MULTIPLEYE_RM_MAP[c] for c in measures]
    df[renamed] = df[renamed].apply(pd.to_numeric, errors="coerce")
    if "IA_REGRESSION_IN_COUNT" in df.columns:
        df["IA_REGRESSION_IN"] = (df["IA_REGRESSION_IN_COUNT"] > 0).astype(int)
    if "IA_REGRESSION_OUT_COUNT" in df.columns:
        df["IA_REGRESSION_OUT"] = (df["IA_REGRESSION_OUT_COUNT"] > 0).astype(int)
    return df


def _multipleye_rm_files(
    base: Path, sessions: Iterable[str] | None, stim_namemap: dict[str, Any]
) -> dict[tuple[str, str], list[tuple[bool, int, Path]]]:
    """``{(session, stimulus): [(practice, trial number, path), …]}``: every
    reading-measures file of each reader and stimulus in this load."""
    session_filter = None if sessions is None else {str(s) for s in sessions}
    candidates: dict[tuple[str, str], list[tuple[bool, int, Path]]] = {}
    for session_dir in sorted(p for p in base.iterdir() if p.is_dir()):
        if session_filter is not None and session_dir.name not in session_filter:
            continue
        for path in sorted(session_dir.glob("*_reading_measures.csv")):
            m = _MULTIPLEYE_RM_RE.match(path.stem)
            if m is None:
                continue
            stimulus = stim_namemap.get(m.group("stim_name"))
            if stimulus is None:  # a stimulus not in this load (stimuli filter)
                continue
            candidates.setdefault((m.group("session"), stimulus), []).append(
                (m.group("practice") is not None, int(m.group("trial_num")), path)
            )
    return candidates


def _multipleye_words_per_reader(
    stim_boxes: pd.DataFrame,
    rm: pd.DataFrame,
    fixations: pd.DataFrame,
    question_boxes: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Reading-page boxes per reader, scoped to the screens they actually fixated.

    The stimulus-level boxes are replicated onto the ``(reader, stimulus, page)``
    triples present in that reader's fixations — an **inner** join, so a page the
    reader skipped never becomes a screen with boxes and no fixations. That
    reader's pre-aggregated reading measures merge on
    ``(participant, stimulus, page, word_idx)`` (``word_idx`` restarts per page,
    so page MUST be in the key). Question-screen boxes are already per reader
    and are appended as they are."""
    if stim_boxes.empty:
        words = stim_boxes
    else:
        pairs = fixations[["participant_id", "stimulus", "page"]].drop_duplicates()
        words = pairs.merge(stim_boxes, on=["stimulus", "page"], how="inner")
    if not rm.empty:
        words = words.merge(
            rm, on=["participant_id", "stimulus", "page", "word_idx"], how="left"
        )
    if question_boxes is not None and not question_boxes.empty:
        words = pd.concat([words, question_boxes], ignore_index=True, sort=False)
    return words


def _multipleye_question_word_boxes(
    aoi_source: Path | dict[str, pd.DataFrame],
    fixations: pd.DataFrame,
    versions: dict[int, int],
) -> pd.DataFrame:
    """Per-(reader, stimulus) question-screen word boxes.

    ``aoi_source`` is either the corpus AOI directory (files are read on demand)
    or a ``{stimulus -> question-AOI frame}`` map (the upload path). Which answer
    layout a reader saw is looked up in ``versions`` by their **bare pid**, so a
    reader with no assigned version — or a stimulus with no question-AOI rows —
    contributes no boxes, and the caller drops those question screens rather than
    guessing a layout that would draw plausible boxes in the wrong places."""
    if fixations.empty or "screen_kind" not in fixations.columns:
        return pd.DataFrame()
    wanted = fixations[fixations["screen_kind"] == "question"]
    if wanted.empty:
        return pd.DataFrame()
    if not versions:
        _LOGGER.warning(
            "MultiplEYE: no answer-layout version table, so the %d question "
            "screen(s) are skipped (their AOI layout is reader-specific).",
            wanted[["participant_id", "trial_id", "page"]].drop_duplicates().shape[0],
        )
        return pd.DataFrame()

    # Two memos, because they have different granularities: the corpus assigns a
    # DISTINCT layout version to every participant, so a per-(stimulus, version)
    # box cache almost never hits — but the file it parses is per stimulus and is
    # the expensive part (~15 MB each), so that read is memoized separately.
    files: dict[str, Any] = {}
    cache: dict[tuple[str, Any], pd.DataFrame] = {}
    frames = []
    for (reader, stimulus), group in wanted.groupby(
        ["participant_id", "stimulus"], sort=False
    ):
        stimulus = str(stimulus)
        version = versions.get(_multipleye_bare_pid(reader))
        key = (stimulus, version)
        if key not in cache:
            if version is None:
                # No assigned layout: don't even read the file for it.
                cache[key] = pd.DataFrame()
            else:
                if stimulus not in files:
                    files[stimulus] = _multipleye_question_aoi_frame(
                        aoi_source, stimulus
                    )
                cache[key] = _multipleye_question_boxes_from_frame(
                    files[stimulus], stimulus, version
                )
        boxes = cache[key]
        if boxes.empty:
            _LOGGER.warning(
                "MultiplEYE: no question AOI rows for reader %s on %s "
                "(layout version %s) — its question screens are skipped.",
                reader,
                stimulus,
                version,
            )
            continue
        seen = set(group["page"].astype(str))
        boxes = boxes[boxes["page"].isin(seen)].copy()
        boxes["participant_id"] = cast("str", reader)
        frames.append(boxes)
    return (
        pd.concat(frames, ignore_index=True, sort=False) if frames else pd.DataFrame()
    )


def _multipleye_question_aoi_frame(
    aoi_source: Path | dict[str, pd.DataFrame], stimulus: str
) -> pd.DataFrame | None:
    """One stimulus' question-AOI rows, from a directory or an uploaded map."""
    if isinstance(aoi_source, dict):
        return aoi_source.get(stimulus.lower())
    path = Path(aoi_source) / f"{stimulus.lower()}_aoi_questions.csv"
    return pd.read_csv(path) if path.is_file() else None


def _multipleye_drop_screens_without_boxes(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> pd.DataFrame:
    """Drop fixations on screens that have no word boxes, loudly.

    ``multipart.validate_matching_parts`` rejects fixations on a screen with no
    word boxes, so a screen we could not build boxes for (a
    question screen whose layout version is unknown, a stimulus whose AOI file
    was not uploaded) must be dropped here rather than crashing the whole load
    inside ``data.harmonize_frames``."""
    if words.empty or fixations.empty or "page" not in words.columns:
        return fixations
    keys = ["trial_id", "page"]
    if "participant_id" in words.columns:
        keys.insert(0, "participant_id")
    present = words[keys].drop_duplicates().astype(str)
    present["_has_boxes"] = True
    probe = fixations[keys].astype(str)
    merged = probe.merge(present, on=keys, how="left")
    keep = merged["_has_boxes"].notna().to_numpy(dtype=bool)
    if not keep.all():
        dropped = fixations.loc[~keep, ["trial_id", "page"]].drop_duplicates()
        _LOGGER.warning(
            "MultiplEYE: dropped %d fixation(s) on %d screen(s) with no word "
            "boxes (e.g. %s).",
            int((~keep).sum()),
            len(dropped),
            ", ".join(f"{t}/{p}" for t, p in dropped.head(3).to_numpy()),
        )
    if keep.all():
        return fixations
    included = fixations.loc[keep].copy()
    skipped = fixations.loc[
        ~keep, ["participant_id", "trial_id", "page"]
    ].drop_duplicates()
    _report_missing_screens(
        included,
        [
            (*row, "Words")
            for row in skipped.astype(str).itertuples(index=False, name=None)
        ],
    )
    return included


def _multipleye_apply_screen_order(
    words: pd.DataFrame, fixations: pd.DataFrame, *, by_onset: bool
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Stamp ``screen_index`` (+ the per-screen clock) on both frames.

    Ranks only the **included** screens, so the indices stay a contiguous 1..N
    once the rating / difficulty screens are gone. Per-reader word boxes take the
    reader's own ranking; stimulus-level boxes (reading pages only, no
    participant column to key on) take the page number, which is the same order
    for every reader and — crucially — the same value the fixations get, so
    ``multipart.part_catalog`` sees no conflict between the two reports."""
    order = _multipleye_screen_order(fixations, by_onset=by_onset)
    keys = ["participant_id", "trial_id", "page"]
    omissions = fixations.attrs.get("omitted_screens")
    fixations = fixations.merge(order, on=keys, how="left")
    if omissions:
        fixations.attrs["omitted_screens"] = omissions
    fixations["screen_order_source"] = "first fixation" if by_onset else "page number"
    fixations["screen_timestamp_ms"] = (
        pd.to_numeric(fixations["onset"], errors="coerce") - fixations["_screen_onset"]
    )
    fixations = fixations.drop(columns=["_screen_onset"])
    if words.empty or "page" not in words.columns:
        return words, fixations
    if "participant_id" in words.columns:
        words = words.merge(order.drop(columns=["_screen_onset"]), on=keys, how="left")
    else:
        numbers = words["page"].map(_multipleye_page_number)
        if numbers.notna().all():
            words = words.assign(screen_index=numbers.astype(int))
    return words, fixations


def _multipleye_stamp_questions(
    df: pd.DataFrame, questions: dict[str, Any]
) -> pd.DataFrame:
    """Stamp the per-stimulus comprehension-questions JSON onto a frame."""
    if df.empty or not questions or "stimulus" not in df.columns:
        return df
    df = df.copy()
    df["comprehension_questions"] = df["stimulus"].map(questions)
    return df


def _multipleye_stamp_image_path(
    df: pd.DataFrame, image_dir: Path, lang: str
) -> pd.DataFrame:
    """Stamp the per-(stimulus, reading page) stimulus-image path onto a frame.

    ``Lit_Alchemist_4`` + ``page_3`` → ``…/lit_alchemist_id4_page_3_<lang>.png``.
    Question screens are left blank here — their image lives in a per-reader
    layout directory (:func:`_multipleye_stamp_question_image_path`)."""
    if df.empty or not {"stimulus", "page"} <= set(df.columns):
        return df
    df = df.copy()
    stim = df["stimulus"].astype(str)
    name = stim.str.rsplit("_", n=1).str[0].str.lower()
    sid = stim.str.rsplit("_", n=1).str[1]
    page = df["page"].astype(str)
    pnum = page.str.replace("page_", "", regex=False)
    df["image_path"] = (
        f"{image_dir}/" + name + "_id" + sid + "_page_" + pnum + f"_{lang}.png"
    ).where(page.str.startswith("page_"))
    return df


def _multipleye_stamp_question_image_path(
    df: pd.DataFrame, image_dir: Path, lang: str, versions: dict[int, int]
) -> pd.DataFrame:
    """Fill ``image_path`` for question screens from the reader's layout version.

    ``Lit_Alchemist_4`` + ``question_4111`` for a reader on version 71 →
    ``…/question_images_version_71/Lit_Alchemist_id4_question_04111_<lang>.png``.
    The stimulus name keeps its CamelCase here (unlike the lowercase page images)
    and the question id is zero-padded to five digits, as the corpus writes it."""
    needed = {"stimulus", "page", "participant_id"}
    if df.empty or not needed <= set(df.columns) or not versions:
        return df
    df = df.copy()
    keys = ["participant_id", "stimulus", "page"]
    triples = df.loc[
        df["page"].astype(str).str.startswith("question_"), keys
    ].drop_duplicates()
    if triples.empty:
        return df
    resolved = []
    for reader, stimulus, page in triples.astype(str).to_numpy():
        version = versions.get(_multipleye_bare_pid(reader))
        parts = _multipleye_question_parts(page)
        if version is None or parts is None:
            continue
        name, _, sid = str(stimulus).rpartition("_")
        resolved.append(
            {
                "participant_id": reader,
                "stimulus": stimulus,
                "page": page,
                "_question_image": (
                    f"{image_dir}/question_images_version_{int(version)}/"
                    f"{name}_id{sid}_question_{parts[0]:05d}_{lang}.png"
                ),
            }
        )
    if "image_path" not in df.columns:
        df["image_path"] = pd.NA
    if resolved:
        lookup = pd.DataFrame(resolved)
        probe = df[keys].astype(str).merge(lookup, on=keys, how="left")
        found = probe["_question_image"].notna().to_numpy()
        df.loc[found, "image_path"] = probe.loc[found, "_question_image"].to_numpy()
    return df


def _multipleye_stamp_font(
    df: pd.DataFrame, font_px: float | None, family: str | None
) -> pd.DataFrame:
    """Stamp the stimulus typeface (``stimulus_font_px`` / ``stimulus_font_family``).

    The values are dataset-constant (`MultiplEYEScreen`); the app snaps its font
    controls to them so the reading text renders at the exact size
    and typeface the stimulus images were drawn with."""
    from .data import with_stimulus_font

    return with_stimulus_font(df, font_px, family)


def multipleye_inventory(
    root: str | Path, *, fixation_source: str = "scanpaths"
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(sessions, stimuli) available under a MultiplEYE ``root``.

    Cheap directory scan (filenames only, no CSV reads) for the app's
    session/stimulus pickers. Returns sorted tuples; empties if ``root`` has no
    recognizable per-trial files."""
    root = Path(root)
    base = root / fixation_source
    if not base.is_dir():
        base = root / next(
            (s for s in MULTIPLEYE_FIXATION_SOURCES if (root / s).is_dir()), ""
        )
    sessions: set[str] = set()
    stimuli: set[str] = set()
    if base.is_dir():
        for session_dir in (p for p in base.iterdir() if p.is_dir()):
            for path in session_dir.glob("*.csv"):
                info = _multipleye_parse_filename(path.stem)
                if info is None:
                    continue
                sessions.add(info["session"])
                stimuli.add(info["stimulus"])
    return tuple(sorted(sessions)), tuple(sorted(stimuli))


def multipleye_raw_frames(
    root: str | Path,
    *,
    sessions: Iterable[str] | None = None,
    stimuli: Iterable[str] | None = None,
    fixation_source: str = "scanpaths",
    attach_reading_measures: bool = True,
    include_question_screens: bool = True,
    screen: MultiplEYEScreen | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Raw (pre-normalization) MultiplEYE ``(words, fixations)`` frames.

    Same inputs as :func:`load_multipleye`, but returns the frames *before*
    schema normalization — for callers that run their own auto-detection /
    column mapping (e.g. the Streamlit app's MultiplEYE data source). Fixations
    carry parsed ``participant_id`` (the session), ``trial_id`` (the reading,
    ``<session>_<stimulus>``), ``text_id`` (the stimulus),
    the screen (``page`` + ``screen_index`` + ``screen_kind``), pixel
    ``location_x/y``, the trial-level facets (``genre`` / ``session`` /
    ``is_practice`` / ``trial_num``), and any reader metadata
    (``pp_*`` from participant_data.csv), comprehension questions, and stimulus
    image path that the corpus ships.

    Word boxes are stimulus-level (no participant → broadcast) *unless*
    ``reading_measures/`` exists and ``attach_reading_measures`` is on, or
    question screens are included — in which case the boxes are emitted **per
    reader**, with the corpus's pre-aggregated reading measures merged in as
    ``IA_*`` columns (the app then prefers them over recomputed metrics) and the
    reader's own question-screen boxes appended. ``include_question_screens``
    (on by default) opts out of the comprehension-question screens; they are
    also skipped when the answer-layout version table is missing, since guessing
    a layout would draw entirely plausible boxes in the wrong places. ``screen``
    is the session set's `MultiplEYEScreen`, read from ``root`` when not given.
    Use :func:`load_multipleye` for normalized frames.
    """
    root = Path(root)
    if fixation_source not in MULTIPLEYE_FIXATION_SOURCES:
        raise ValueError(
            f"fixation_source must be one of {list(MULTIPLEYE_FIXATION_SOURCES)}, "
            f"got {fixation_source!r}"
        )
    if not (root / fixation_source).is_dir():
        # Fall back to whichever per-trial source folder exists.
        alt = next(
            (s for s in MULTIPLEYE_FIXATION_SOURCES if (root / s).is_dir()), None
        )
        if alt is None:
            raise FileNotFoundError(
                f"No MultiplEYE fixation data under {root} — expected a "
                f"'scanpaths' or 'fixations' folder of per-session subfolders."
            )
        fixation_source = alt
    # Before any trial file is read: a set without word boxes fails at once.
    aoi_dir = _multipleye_aoi_dir(root)

    fixations = _multipleye_fixations(
        root,
        fixation_source,
        sessions,
        stimuli,
        include_question_screens=include_question_screens,
    )
    # Reader metadata (age/gender/languages…) merged onto every fixation row.
    fixations = _merge_multipleye_participant_meta(
        fixations, _multipleye_participant_meta(root)
    )

    stim_boxes = _multipleye_word_boxes(aoi_dir, fixations["stimulus"].unique())
    versions = _multipleye_read_layout_versions(root)
    question_boxes = (
        _multipleye_question_word_boxes(aoi_dir, fixations, versions)
        if include_question_screens
        else pd.DataFrame()
    )
    # Pre-aggregated reading measures → per-reader word boxes (skips the
    # stimulus-level broadcast). Only when the corpus ships reading_measures/.
    # Question screens force the same shape: their layout is reader-specific.
    per_reader = attach_reading_measures and (root / "reading_measures").is_dir()
    if per_reader or not question_boxes.empty:
        rm = pd.DataFrame()
        if per_reader:
            namemap = {s.rsplit("_", 1)[0]: s for s in fixations["stimulus"].unique()}
            rm = _multipleye_read_reading_measures(root, sessions, namemap)
        words = _multipleye_words_per_reader(stim_boxes, rm, fixations, question_boxes)
    else:
        words = stim_boxes

    # Screens we could not build boxes for would be orphans in harmonize_frames,
    # so drop them (loudly) before the screen order is ranked — that keeps the
    # index a contiguous 1..N over exactly the screens that survive.
    fixations = _multipleye_drop_screens_without_boxes(words, fixations)
    words, fixations = _multipleye_apply_screen_order(
        words, fixations, by_onset="participant_id" in words.columns
    )

    # Comprehension questions on the words, which the Stimulus & context panel
    # reads (a stimulus' questions are ~1 KB, too much to repeat per fixation);
    # stimulus images on both frames.
    qpath = _multipleye_questions_path(root)
    if qpath is not None:
        words = _multipleye_stamp_questions(
            words, _multipleye_questions_by_stimulus(qpath)
        )
    image = _multipleye_image_dir(root)
    if image is not None:
        image_dir, lang = image
        words = _multipleye_stamp_image_path(words, image_dir, lang)
        fixations = _multipleye_stamp_image_path(fixations, image_dir, lang)
    question_image = _multipleye_question_image_dir(root)
    if question_image is not None:
        image_dir, lang = question_image
        words = _multipleye_stamp_question_image_path(words, image_dir, lang, versions)
        fixations = _multipleye_stamp_question_image_path(
            fixations, image_dir, lang, versions
        )
    # The session set's own screen: where the image sat on the monitor, and the
    # typeface the images were drawn in.
    if screen is None:
        screen = multipleye_screen(root)
    words, fixations = _multipleye_reading_ids(words, fixations)
    return _multipleye_place_on_screen(words, fixations, screen)


def load_multipleye(
    root: str | Path,
    *,
    sessions: Iterable[str] | None = None,
    stimuli: Iterable[str] | None = None,
    fixation_source: str = "scanpaths",
    include_question_screens: bool = True,
    names: str = "source",
) -> ScanpathData:
    """Load MultiplEYE as normalized ``(words, fixations)`` frames, ready to plot.

    Under the loader's column names; ``names="canonical"`` for the internal
    ones (see `api.load_scanpath_data`).

    ``root`` is a MultiplEYE session set (e.g.
    ``data/MultiplEYE_ZH_CH_Zurich_1_2025``). Narrow the load with ``sessions``
    (full session ids, e.g. ``["001_ZH_CH_1_ET1"]``) and/or ``stimuli`` (e.g.
    ``["Lit_Alchemist_4"]``).

    Participants are session ids (ET1 and ET2 read disjoint stimuli, so each is
    a distinct reader). A trial is **one reading of one stimulus**
    (``trial_id == "001_ZH_CH_1_ET1_Lit_Alchemist_4"``, ``text_id ==
    "Lit_Alchemist_4"``), and its screens — the reading
    pages ``page_1…page_N`` plus the comprehension-question screens — are
    ``screen_id`` values in presentation order (``screen_index``, ranked from
    that reader's own fixation onsets, since the question order is shuffled per
    reader). ``screen_kind`` is ``reading`` or ``question``::

        words, fixations = load_multipleye(
            "data/MultiplEYE_ZH_CH_Zurich_1_2025", stimuli=["Lit_Alchemist_4"]
        )
        pid, tid = scanpath_studio.list_trials(words, fixations).iloc[0]
        fig = scanpath_studio.plot_scanpath(words, fixations, pid, tid, screen="page_1")

    The screen is the session set's own (`multipleye_screen`): with its config's
    monitor resolution and stimulus image size, every fixation carries the
    monitor as ``canvas_width`` / ``canvas_height``, which ``plot_scanpath``
    draws on when no ``canvas_size`` is given. Without them the coordinates stay
    relative to the stimulus image.

    ``fixation_source`` is ``"scanpaths"`` (default; fixations pre-tagged with
    page + word index) or ``"fixations"`` (raw, no word linkage); question
    screens always come from ``fixations/``, which is the only export that keeps
    them. ``include_question_screens=False`` loads the reading pages alone.

    Experimental (``constants.multipleye_format_enabled``): raises a
    ``ValueError`` unless ``SCANPATH_EXPERIMENTAL=1``.
    """
    from .constants import EXPERIMENTAL_ENV_VAR, multipleye_format_enabled

    if not multipleye_format_enabled():
        raise ValueError(
            "load_multipleye is experimental and off by default. Set "
            f"{EXPERIMENTAL_ENV_VAR}=1 to use it anyway."
        )
    words_raw, fixations_raw = multipleye_raw_frames(
        root,
        sessions=sessions,
        stimuli=stimuli,
        fixation_source=fixation_source,
        include_question_screens=include_question_screens,
    )

    from . import api

    return api.load_scanpath_data(
        words=words_raw,
        fixations=fixations_raw,
        word_schema=multipleye_word_schema(words_raw),
        fix_schema=multipleye_fix_schema(fixations_raw),
        names=names,
    )


# --- Browser-upload path -----------------------------------------------------
# Loading MultiplEYE through the Add-dataset wizard: the browser strips folders,
# so identity is recovered from each row's ``source_file`` (the uploaded filename
# stem, tagged by ``data.read_tables``) instead of the directory tree.


def _multipleye_aoi_stimulus_from_source(stem: str) -> str:
    """Stimulus name from an AOI filename stem, stripping a trailing ``_aoi``.

    ``lit_alchemist_4_aoi`` → ``lit_alchemist_4`` (still lowercase; the caller
    canonicalizes the case). ``_aoi_questions`` files (question/option AOIs, whose
    rows aren't ``page_*`` and so produce no word boxes) are handled too."""
    s = str(stem)
    for suffix in ("_aoi_questions", "_aoi"):
        if s.lower().endswith(suffix):
            return s[: -len(suffix)]
    return s


def _multipleye_is_versions_upload(stem: str, group: pd.DataFrame) -> bool:
    """Whether an uploaded file group is the answer-layout version table."""
    if "stimulus_order_versions" in str(stem).lower():
        return True
    return "version_number" in group.columns and "page" not in group.columns


def _multipleye_fixations_from_frame(
    fixations_df: pd.DataFrame, *, include_question_screens: bool = True
) -> pd.DataFrame:
    """Identity-stamped fixations from a concatenated UPLOAD frame.

    Rows must carry a ``source_file`` column (the uploaded filename stem). Each
    file group is parsed with ``_multipleye_parse_filename``; groups whose name
    isn't MultiplEYE-shaped are skipped. When both a ``_scanpath`` and a
    ``_fixation`` file are uploaded for the same (session, trial), the **reading**
    pages come from the scanpath one (it carries word indices) and the **question**
    screens from the fixation one — mirroring the directory loader, whose
    ``scanpaths/`` export is pre-filtered to reading pages. Returns an empty frame
    if nothing matched (the wizard then surfaces a problem rather than
    crashing)."""
    from .data import SOURCE_FILE_COLUMN, source_file_name

    if SOURCE_FILE_COLUMN not in fixations_df.columns:
        return pd.DataFrame()
    groups: dict[Any, Any] = {}
    for stem, group in fixations_df.groupby(SOURCE_FILE_COLUMN, sort=False):
        # A shared file name is qualified in its label (`data.source_labels`).
        info = _multipleye_parse_filename(source_file_name(cast("str", stem)))
        if info is None:
            continue
        key = (info["session"], info["trial_num"], info["stimulus"])
        groups.setdefault(key, {})[info["kind"]] = (info, group)

    frames = []
    for by_kind in groups.values():
        reading = by_kind.get("scanpath") or by_kind.get("fixation")
        # Question screens only ever survive in the raw fixation export.
        question = by_kind.get("fixation") if include_question_screens else None
        for source, kinds in ((reading, ("reading",)), (question, ("question",))):
            if source is None:
                continue
            stamped = _stamp_multipleye_fixations(source[1], source[0], kinds=kinds)
            if not stamped.empty:
                frames.append(stamped)
    return (
        pd.concat(frames, ignore_index=True, sort=False) if frames else pd.DataFrame()
    )


def multipleye_frames_from_uploads(
    fixations_df: pd.DataFrame,
    aoi_df: pd.DataFrame | None = None,
    *,
    questions_df: pd.DataFrame | None = None,
    participant_meta_df: pd.DataFrame | None = None,
    versions_df: pd.DataFrame | None = None,
    include_question_screens: bool = True,
    screen: MultiplEYEScreen | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Raw MultiplEYE ``(words, fixations)`` frames from UPLOADED files.

    The browser-upload analogue of :func:`multipleye_raw_frames`: identity is
    parsed from each row's ``source_file`` (the uploaded filename stem) instead of
    the directory tree, since browser uploads drop folders. ``fixations_df`` is
    the concatenated scanpath/fixation CSVs; ``aoi_df`` the concatenated AOI CSVs
    (optional — without it you get fixations and no word boxes), which may mix the
    per-stimulus ``*_aoi.csv`` reading boxes, the ``*_aoi_questions.csv``
    question boxes, and ``stimulus_order_versions_*.csv`` — each is routed by its
    filename. AOI filenames are lowercase (``lit_alchemist_4_aoi``) while scanpath
    filenames are CamelCase, so each AOI group's stimulus is relabeled to the
    CamelCase name seen in the fixations before building ``trial_id`` — otherwise
    the stimulus-words broadcast (which inner-joins on ``trial_id``) drops every
    box.

    **Question screens need both** the ``*_aoi_questions.csv`` of their stimulus
    **and** the versions table (as ``versions_df`` or inside ``aoi_df``): which
    answer layout a reader saw is otherwise unknowable, and picking an arbitrary
    one would draw entirely plausible boxes in the wrong places. Without it the
    question screens are dropped with a warning. ``questions_df`` (the
    comprehension workbook) and ``participant_meta_df`` (participant_data.csv) are
    merged when provided. ``screen`` is the uploaded config files' screen
    (`multipleye_screen_from_texts`); without it the coordinates stay relative
    to the stimulus image. Reading measures + stimulus images need the directory
    tree, so they are not available on this path. Feed the result through
    :func:`load_multipleye_uploads`."""
    from .data import SOURCE_FILE_COLUMN, source_file_name

    fixations = _multipleye_fixations_from_frame(
        fixations_df, include_question_screens=include_question_screens
    )
    fixations = _merge_multipleye_participant_meta(
        fixations, _normalize_multipleye_participant_meta(participant_meta_df)
    )
    qmap = (
        _multipleye_questions_from_frame(questions_df)
        if questions_df is not None
        else {}
    )

    has_aoi = aoi_df is not None and not getattr(aoi_df, "empty", True)
    if fixations.empty or not has_aoi or SOURCE_FILE_COLUMN not in aoi_df.columns:
        if not fixations.empty:
            fixations = _multipleye_apply_screen_order(
                pd.DataFrame(), fixations, by_onset=True
            )[1]
        _, fixations = _multipleye_reading_ids(pd.DataFrame(), fixations)
        return _multipleye_place_on_screen(
            pd.DataFrame(), fixations, screen or MultiplEYEScreen()
        )

    # CamelCase canonical per lowercased stimulus, taken from the fixations.
    casemap: dict[str, Any] = {}
    for stim in fixations["stimulus"].unique():
        casemap.setdefault(str(stim).lower(), str(stim))

    frames = []
    question_aoi: dict[str, Any] = {}
    versions = _multipleye_layout_versions(versions_df)
    for stem, group in aoi_df.groupby(SOURCE_FILE_COLUMN, sort=False):
        stem = source_file_name(cast("str", stem))
        if _multipleye_is_versions_upload(str(stem), group):
            versions = versions or _multipleye_layout_versions(group)
            continue
        lower_stim = _multipleye_aoi_stimulus_from_source(str(stem))
        canonical = casemap.get(lower_stim.lower(), lower_stim)
        if str(stem).lower().endswith("_aoi_questions"):
            question_aoi[canonical.lower()] = group
            continue
        boxes = _multipleye_word_boxes_from_frame(group, canonical)
        if not boxes.empty:
            frames.append(boxes)
    words = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

    question_boxes = (
        _multipleye_question_word_boxes(question_aoi, fixations, versions)
        if include_question_screens and question_aoi
        else pd.DataFrame()
    )
    if not question_boxes.empty:
        words = _multipleye_words_per_reader(
            words, pd.DataFrame(), fixations, question_boxes
        )
    words = _multipleye_stamp_questions(words, qmap)
    fixations = _multipleye_drop_screens_without_boxes(words, fixations)
    words, fixations = _multipleye_apply_screen_order(
        words, fixations, by_onset="participant_id" in words.columns
    )
    words, fixations = _multipleye_reading_ids(words, fixations)
    return _multipleye_place_on_screen(words, fixations, screen or MultiplEYEScreen())


def load_multipleye_uploads(
    fixations_df: pd.DataFrame,
    aoi_df: pd.DataFrame | None = None,
    *,
    questions_df: pd.DataFrame | None = None,
    participant_meta_df: pd.DataFrame | None = None,
    versions_df: pd.DataFrame | None = None,
    include_question_screens: bool = True,
    screen: MultiplEYEScreen | None = None,
    names: str = "source",
) -> ScanpathData:
    """Normalized ``(words, fixations)`` from UPLOADED MultiplEYE files.

    Like :func:`load_multipleye`, but for in-memory uploaded frames (identity from
    each row's ``source_file``; see :func:`multipleye_frames_from_uploads`).
    ``words`` is an empty frame when no AOI files were uploaded; the fixations then
    plot at their own ``location_x/y`` with no word boxes. Optional
    ``questions_df`` / ``participant_meta_df`` add the comprehension panel + reader
    metadata, and ``versions_df`` (or a versions table inside ``aoi_df``) unlocks
    the question screens. ``screen`` places the frames on the monitor
    (`multipleye_screen_from_texts` reads it from the uploaded config files).
    Raises ``ValueError`` (via :func:`api.load_scanpath_data`) if the fixations
    frame has no MultiplEYE-shaped filenames."""
    words_raw, fix_raw = multipleye_frames_from_uploads(
        fixations_df,
        aoi_df,
        questions_df=questions_df,
        participant_meta_df=participant_meta_df,
        versions_df=versions_df,
        include_question_screens=include_question_screens,
        screen=screen,
    )

    from . import api

    return api.load_scanpath_data(
        words=words_raw if not words_raw.empty else None,
        fixations=fix_raw if not fix_raw.empty else None,
        word_schema=multipleye_word_schema(words_raw) if not words_raw.empty else None,
        fix_schema=multipleye_fix_schema(fix_raw) if not fix_raw.empty else None,
        names=names,
    )


# ---------------------------------------------------------------------------
# MECO — the Multilingual Eye-movement Corpus (Siegelman et al. 2022, 2025;
# https://meco-read.com). Labs around the world recorded readers of their own
# language reading the same twelve encyclopedic texts in translation (L1), and
# readers of English as a second language reading twelve English texts (L2),
# in two waves. Each wave is published on OSF as popEye reports in R data
# files: a fixation report (one row per fixation, with its screen position and
# the letter, word and line it was assigned to) and a word report.
#
# The release ships no word boxes, so they are rebuilt from the fixation report
# (`_meco_word_boxes`): popEye assigns each fixation to the letter whose cell
# holds its corrected x, so the fixations on one letter, across all of a lab's
# readers, bound that letter's cell, and the cells between them tile each line.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MecoRelease:
    """One MECO dataset: a reader group and wave, and its two pinned OSF reports."""

    label: str
    fixations: OsfFile
    fixations_file: str
    words: OsfFile
    words_file: str


#: L1 is release 2.1 of OSF project 3527a, L2 release 2.2 of q9h43, the latest
#: of each. One file version each (OSF ids are the files' storage paths).
MECO_RELEASES: dict[str, MecoRelease] = {
    "l1_wave1": MecoRelease(
        MECO_RELEASE_LABELS["l1_wave1"],
        OsfFile("6996d73200304e86926568cf", 1, 29_635_196),
        "joint_l1_fixation_report_2.1.rda",
        OsfFile("6996d71d00304e86926568b7", 1, 8_591_504),
        "joint_l1_data_trimmed_version2.1.rda",
    ),
    "l1_wave2": MecoRelease(
        MECO_RELEASE_LABELS["l1_wave2"],
        OsfFile("6996d9162f3ce6907e505d0d", 1, 52_051_800),
        "joint_fix_trimmed_l1_wave2_version2.1.rda",
        OsfFile("6996d9113ccc685cd17b0813", 1, 9_766_092),
        "joint_data_trimmed_wave2_version2.1.rda",
    ),
    "l2_wave1": MecoRelease(
        MECO_RELEASE_LABELS["l2_wave1"],
        OsfFile("6996dc0e7c812d2f5a7b0844", 1, 32_816_760),
        "joint_l2_fixation_trimmed_report_2.2.rda",
        OsfFile("6996dc0aecb34f4a8b656644", 1, 6_352_908),
        "joint_data_l2_trimmed_version2.2.rda",
    ),
    "l2_wave2": MecoRelease(
        MECO_RELEASE_LABELS["l2_wave2"],
        OsfFile("6996dd587ea230b367655f0a", 1, 38_399_136),
        "joint_fix_trimmed_L2_wave2_version2.2.rda",
        OsfFile("6996dd567c812d2f5a7b09b9", 1, 7_358_216),
        "joint_data_trimmed_L2_wave2_version2.2.rda",
    ),
}

#: The tables a load builds from the R files, kept beside them so that only
#: the first load reads R data. Their file name stamps the build (this number,
#: changed with anything that changes the tables, and the package release) and
#: the reports' sizes and modification times, so a newer app or a replaced
#: report builds them again.
_MECO_TABLES_VERSION = 1

#: The fixation report's columns a load keeps, under their popEye names.
_MECO_FIXATION_COLUMNS = (
    "uniform_id",
    "lang",
    "itemid",
    "trialid",
    "fixid",
    "start",
    "stop",
    "dur",
    "xs",
    "ys",
    "xn",
    "yn",
    "ym",
    "type",
    "blink",
    "line",
    "line.let",
    "letternum",
    "letter",
    "ianum",
    "ia",
    "word.land",
    "sentnum",
)


def _meco_release(release: str) -> MecoRelease:
    if release not in MECO_RELEASES:
        raise ValueError(
            f"release must be one of {sorted(MECO_RELEASES)}, got {release!r}"
        )
    return MECO_RELEASES[release]


def _meco_table_path(root: Path, release: str, table: str) -> Path:
    import hashlib

    from . import __release__

    spec = _meco_release(release)
    stamp = [str(_MECO_TABLES_VERSION), __release__]
    for name in (spec.fixations_file, spec.words_file):
        info = (root / name).stat()
        stamp += [str(info.st_size), str(info.st_mtime_ns)]
    key = hashlib.sha1("|".join(stamp).encode(), usedforsecurity=False).hexdigest()
    return root / f"meco_{release}_{table}.{key[:12]}.parquet"


def _meco_built_tables(root: Path, release: str) -> list[Path]:
    """Every table ``release`` has built in ``root``, of any build."""
    return sorted(root.glob(f"meco_{release}_*.parquet"))


def meco_present(root: str | Path, *, release: str = "l1_wave1") -> bool:
    """True when ``root`` holds both of ``release``'s OSF reports."""
    spec = _meco_release(release)
    root = Path(root)
    return (root / spec.fixations_file).is_file() and (root / spec.words_file).is_file()


def meco_files(root: str | Path, *, release: str = "l1_wave1") -> list[Path]:
    """``release``'s files that ``root`` holds now: the two reports
    :func:`download_meco` writes and the tables a load builds from them, of any
    build. Nothing else in the folder is MECO's to remove."""
    spec = _meco_release(release)
    root = Path(root)
    files = [
        path
        for name in (spec.fixations_file, spec.words_file)
        if (path := root / name).is_file()
    ]
    return files + _meco_built_tables(root, release)


def meco_download_bytes(releases: Iterable[str]) -> int:
    """What :func:`download_meco` fetches for ``releases``, in bytes."""
    return sum(
        spec.fixations.size + spec.words.size for spec in map(_meco_release, releases)
    )


def download_meco(root: str | Path, *, release: str = "l1_wave1") -> Path:
    """Download ``release``'s fixation and word reports from OSF into ``root``.

    Skips a report already there, so it is safe to call again. Each file is
    pinned to one OSF version and its size, and a download of any other size is
    refused.
    """
    spec = _meco_release(release)
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    for pin, name, kind in (
        (spec.fixations, spec.fixations_file, "fixation report"),
        (spec.words, spec.words_file, "word report"),
    ):
        dest = root / name
        if dest.is_file():
            continue
        detail = f"MECO {spec.label} {kind}"
        print(f"Downloading {detail} from {pin.url} …")
        _fetch_to_file(pin.url, dest, detail=detail, size=pin.size)
    return root


def _read_meco_rda(path: Path) -> pd.DataFrame:
    """The one data frame a MECO report saves."""
    from .rda import read_rda

    frames = [v for v in read_rda(path).values() if isinstance(v, pd.DataFrame)]
    if len(frames) != 1:
        raise ValueError(f"{path.name} does not hold one MECO table.")
    return frames[0]


# popEye counts Devanagari in letters as they are drawn, not code points: a
# consonant with its vowel signs and other marks is one letter, and so is a
# conjunct, consonants joined by a virama (प्र). Every other script it counts in
# code points. ``word.land`` and ``line.let`` are in these units.
_VIRAMA = "\u094d"
_ZERO_WIDTH_JOINERS = ("\u200c", "\u200d")


def _is_devanagari(char: str) -> bool:
    return "\u0900" <= char <= "\u097f" or "\ua8e0" <= char <= "\ua8ff"


def _is_devanagari_consonant(char: str) -> bool:
    return "\u0915" <= char <= "\u0939" or "\u0958" <= char <= "\u095f"


def meco_letter_count(word: str) -> int:
    """The letters of ``word`` as popEye counts them (see above)."""
    if not any(_is_devanagari(char) for char in word):
        return len(word)
    import unicodedata

    count = 0
    joining = False  # a virama ended the letter so far: a consonant joins it
    for char in word:
        mark = unicodedata.category(char).startswith("M")
        if count and (mark or char in _ZERO_WIDTH_JOINERS):
            if char == _VIRAMA:
                joining = True
            elif unicodedata.category(char) == "Mc" or char == "\u200c":
                joining = False
            continue
        if not (count and joining and _is_devanagari_consonant(char)):
            count += 1
        joining = False
    return count


def _meco_first_items(*reports: pd.DataFrame) -> pd.Series:
    """Each lab's first text number over all of ``reports``: wave 2's labs
    number their texts from 0, wave 1's from 1. Taken over both reports, so a
    text missing from one cannot shift the other's numbering."""
    items = pd.concat(
        [
            pd.DataFrame(
                {
                    "lang": report["lang"].astype(str),
                    "item": pd.to_numeric(report["itemid"], errors="coerce"),
                }
            )
            for report in reports
        ]
    )
    return items.groupby("lang")["item"].min()


def _meco_item(report: pd.DataFrame, first_items: pd.Series) -> pd.Series:
    """``report``'s text numbers, from 1 in every lab."""
    item = pd.to_numeric(report["itemid"], errors="coerce")
    first = report["lang"].astype(str).map(first_items)
    return (item - first + 1).astype("Int64")


def _meco_fixations(report: pd.DataFrame, first_items: pd.Series) -> pd.DataFrame:
    """The fixation report, cleaned and keyed.

    The text is ``itemid``, numbered 1–12 in every lab. MECO's readme says to
    use ``trialid``, but that is the text's position in the session, which
    moves for a reader who missed a text: keyed by it, one word slot holds
    different words for different readers, keyed by ``itemid`` none does.
    Some readers' rows appear twice, identical in every column, and are kept
    once; rows are not stored in time order, so each reading is sorted by
    ``fixid`` (``start`` agrees with it throughout).
    """
    kept = [c for c in _MECO_FIXATION_COLUMNS if c in report.columns]
    fixations = report[kept].drop_duplicates().copy()
    fixations = fixations.dropna(subset=["uniform_id", "lang", "itemid"])
    fixations["item"] = _meco_item(fixations, first_items)
    fixations["lang"] = fixations["lang"].astype(str)
    fixations["text_id"] = fixations["lang"] + "-" + fixations["item"].astype(str)
    # The reader and the text, in one column: a composite of the two would
    # escape the underscores in the reader's id.
    fixations["trial"] = (
        fixations["uniform_id"].astype(str) + "-" + fixations["item"].astype(str)
    )
    fixations = fixations.sort_values(
        ["uniform_id", "item", "fixid"], kind="stable"
    ).reset_index(drop=True)
    return fixations.drop(columns=[c for c in ("itemid", "trialid") if c in fixations])


def _group_mode(frame: pd.DataFrame, keys: list[str], column: str) -> pd.Series:
    """Each ``keys`` group's most common ``column`` value (missing ones left
    out), the first in sorted order on a tie."""
    counts = (
        frame.dropna(subset=[column])
        .groupby([*keys, column], sort=True, observed=True)
        .size()
        .rename("n")
        .reset_index()
        .sort_values("n", ascending=False, kind="stable")
        .drop_duplicates(keys)
    )
    return counts.set_index(keys)[column]


def _meco_fixated_words(fixations: pd.DataFrame) -> pd.DataFrame:
    """One row per word some reader fixated: its line and first letter there.

    ``word.land`` is the letter of the word a fixation fell on, 1 for its first
    and 0 for the blank before it, so ``line.let - word.land + 1`` is where the
    word starts on its line. The readers agree on it for over 99% of words; the
    most common answer is kept.
    """
    on_letter = fixations[
        (fixations["type"] == "in")
        & fixations["ianum"].notna()
        & (pd.to_numeric(fixations["word.land"], errors="coerce") >= 1)
    ]
    starts = on_letter.assign(first=on_letter["line.let"] - on_letter["word.land"] + 1)
    key = ["text_id", "ianum"]
    words = pd.DataFrame(
        {column: _group_mode(starts, key, column) for column in ("line", "first")}
    )
    return words.reset_index()


def _meco_word_list(
    fixations: pd.DataFrame, word_report: pd.DataFrame, first_items: pd.Series
) -> pd.DataFrame:
    """Every word of every text: its lab, text, number and label.

    The word report lists the words no reader fixated, which the fixation
    report cannot; labels come from the fixations where both have one.
    """
    labs = fixations.drop_duplicates("lang").set_index("lang")["text_id"]
    report = pd.DataFrame(
        {
            "lang": word_report["lang"].astype(str),
            "item": _meco_item(word_report, first_items),
            "ianum": pd.to_numeric(word_report["wordnum"], errors="coerce"),
            "ia": word_report["word"],
        }
    )
    report = report[report["lang"].isin(labs.index)].dropna(subset=["item", "ianum"])
    seen = fixations.dropna(subset=["ianum"])[["lang", "item", "ianum", "ia"]]
    words = pd.concat([seen, report], ignore_index=True)
    words = _group_mode(words, ["lang", "item", "ianum"], "ia").reset_index()
    words["text_id"] = words["lang"] + "-" + words["item"].astype(str)
    return words.sort_values(["text_id", "ianum"]).reset_index(drop=True)


def _meco_place_unfixated(words: pd.DataFrame, *, spaced: bool) -> pd.DataFrame:
    """Give the words no reader fixated a line and first letter.

    One sits after the word before it, a blank apart where the script has
    blanks, on that word's line — unless the next word is on a later line and
    leaves room before it, when it opens that line.
    """
    gap = 1 if spaced else 0
    lines = words["line"].to_numpy(dtype=float, copy=True)
    firsts = words["first"].to_numpy(dtype=float, copy=True)
    sizes = words["letters"].to_numpy(dtype=float)
    for i in map(int, np.flatnonzero(np.isnan(firsts))):
        before = i - 1 if i > 0 and not np.isnan(firsts[i - 1]) else None
        after = next(
            (j for j in range(i + 1, len(firsts)) if not np.isnan(firsts[j])), None
        )
        if after is not None and (before is None or lines[after] != lines[before]):
            room = firsts[after] - 1 - gap
            if before is None or room >= sizes[i]:
                lines[i], firsts[i] = lines[after], max(1.0, room - sizes[i] + 1)
                continue
        if before is not None:
            lines[i], firsts[i] = lines[before], firsts[before] + sizes[before] + gap
    return words.assign(line=lines, first=firsts)


def _meco_letter_edges(fixations: pd.DataFrame) -> pd.DataFrame:
    """Where each line's letter cells meet, as popEye drew them.

    The fixations on a letter, over all of a lab's readers, lie inside its
    cell, so two neighbouring letters' cells meet between the last fixation on
    the one and the first on the other. The line's first and last letters are
    left out: popEye gives them the fixations beyond the text's ends too.
    Returns one row per boundary: text, line, its place in letters (``2.5``
    between the second and third letter) and its x.
    """
    inside = fixations[(fixations["type"] == "in") & fixations["line.let"].notna()]
    cells = (
        inside.groupby(["text_id", "line", "line.let"])["xn"]
        .agg(["min", "max"])
        .reset_index()
        .sort_values(["text_id", "line", "line.let"])
    )
    per_line = cells.groupby(["text_id", "line"])["line.let"]
    cells = cells[
        (cells["line.let"] > per_line.transform("min"))
        & (cells["line.let"] < per_line.transform("max"))
    ]
    following = cells.groupby(["text_id", "line"]).shift(-1)
    adjacent = following["line.let"] == cells["line.let"] + 1
    rtl = following["min"] < cells["min"]
    edge = np.where(
        rtl,
        (cells["min"] + following["max"]) / 2,
        (cells["max"] + following["min"]) / 2,
    )
    return pd.DataFrame(
        {
            "text_id": cells["text_id"],
            "line": cells["line"],
            "at": cells["line.let"] + 0.5,
            "x": edge,
        }
    )[adjacent.to_numpy()]


def _meco_edge_x(edges: pd.DataFrame, at: np.ndarray) -> np.ndarray | None:
    """x of the letter boundaries ``at`` on one line, from that line's
    ``edges``: between two measured boundaries, on the line through them; past
    the ends, extended at the line's mean letter width."""
    if len(edges) < 2:
        return None
    measured_at = edges["at"].to_numpy(dtype=float)
    measured_x = edges["x"].to_numpy(dtype=float)
    order = np.argsort(measured_at)
    measured_at, measured_x = measured_at[order], measured_x[order]
    slope = np.polyfit(measured_at, measured_x, 1)[0]
    x = np.interp(at, measured_at, measured_x)
    x = np.where(at < measured_at[0], measured_x[0] + (at - measured_at[0]) * slope, x)
    return np.where(
        at > measured_at[-1], measured_x[-1] + (at - measured_at[-1]) * slope, x
    )


def _meco_word_boxes(
    fixations: pd.DataFrame, word_report: pd.DataFrame, first_items: pd.Series
) -> pd.DataFrame:
    """The Words table: every word of every text, with the box popEye drew.

    A word's box spans its letters' cells, from the edge before its first
    letter to the edge after its last, and its line's height: the distance
    between the text's lines, centered on the line's y (``ym``). A word on a
    line too sparsely read to measure has no box.
    """
    words = _meco_word_list(fixations, word_report, first_items)
    words = words.merge(
        _meco_fixated_words(fixations), on=["text_id", "ianum"], how="left"
    )
    words["letters"] = words["ia"].map(meco_letter_count).astype(float)
    spaced = fixations.groupby("text_id")["word.land"].agg(
        lambda s: bool((s == 0).any())
    )
    words = pd.concat(
        [
            _meco_place_unfixated(
                group.reset_index(drop=True), spaced=bool(spaced.get(text))
            )
            for text, group in words.groupby("text_id", sort=False)
        ],
        ignore_index=True,
    )
    edges = _meco_letter_edges(fixations)
    left = np.full(len(words), np.nan)
    right = np.full(len(words), np.nan)
    by_line = dict(tuple(edges.groupby(["text_id", "line"])))
    for key, rows in words.groupby(["text_id", "line"]).groups.items():
        found = by_line.get(key)
        if found is None:
            continue
        first = words.loc[rows, "first"].to_numpy(dtype=float)
        last = first + words.loc[rows, "letters"].to_numpy(dtype=float) - 1
        start = _meco_edge_x(found, first - 0.5)
        end = _meco_edge_x(found, last + 0.5)
        if start is None or end is None:
            continue
        index = words.index.get_indexer(rows)
        left[index], right[index] = np.minimum(start, end), np.maximum(start, end)
    words["left"], words["right"] = left, right
    line_y = _group_mode(fixations, ["text_id", "line"], "ym")
    words["ym"] = [
        line_y.get((t, ln), np.nan) for t, ln in zip(words["text_id"], words["line"])
    ]
    pitch = line_y.groupby(level="text_id").agg(
        lambda s: (
            float(np.median(np.diff(np.sort(s.unique()))))
            if s.nunique() > 1
            else np.nan
        )
    )
    half = words["text_id"].map(pitch) / 2
    words["top"], words["bottom"] = words["ym"] - half, words["ym"] + half
    words = words.dropna(subset=["left", "right", "top", "bottom"])
    columns = [
        "lang",
        "item",
        "text_id",
        "ianum",
        "ia",
        "line",
        "left",
        "right",
        "top",
        "bottom",
    ]
    return words[columns].reset_index(drop=True)


def _meco_build_tables(root: Path, release: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Read ``release``'s R reports and build its Words and Fixations tables,
    saving them beside the reports for the next load."""
    spec = _meco_release(release)
    progress.report(0, 3, unit="steps", detail="Reading the MECO fixation report")
    report = _read_meco_rda(root / spec.fixations_file)
    progress.report(1, 3, unit="steps", detail="Reading the MECO word report")
    word_report = _read_meco_rda(root / spec.words_file)
    progress.report(2, 3, unit="steps", detail="Placing MECO's word boxes")
    first_items = _meco_first_items(report, word_report)
    fixations = _meco_fixations(report, first_items)
    words = _meco_word_boxes(fixations, word_report, first_items)
    paths = {t: _meco_table_path(root, release, t) for t in ("words", "fixations")}
    for stale in set(_meco_built_tables(root, release)) - set(paths.values()):
        with contextlib.suppress(OSError):
            stale.unlink(missing_ok=True)
    for table, frame in (("words", words), ("fixations", fixations)):
        with contextlib.suppress(OSError):  # A read-only folder still loads.
            atomic_write.replace_file(paths[table], frame.to_parquet)
    progress.report(3, 3, unit="steps")
    return words, fixations


def meco_raw_frames(
    root: str | Path,
    *,
    release: str = "l1_wave1",
    labs: Iterable[str] | None = None,
    download: bool = False,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Raw (pre-normalization) MECO ``(words, fixations)`` frames.

    The same inputs as :func:`load_meco`, before schema normalization. The
    Words table has one row per word per text, with the rebuilt box; the
    Fixations table is popEye's fixation report, cleaned.
    """
    root = Path(root)
    if download:
        download_meco(root, release=release)
    if not meco_present(root, release=release):
        raise FileNotFoundError(
            f"MECO {_meco_release(release).label} is not in {root}: pass "
            "download=True, or put its OSF reports there."
        )
    paths = [_meco_table_path(root, release, t) for t in ("words", "fixations")]
    if not all(p.is_file() for p in paths):
        words, fixations = _meco_build_tables(root, release)
        return _meco_labs(words, labs), _meco_labs(fixations, labs)
    progress.report(0, 2, unit="tables", detail="Reading the MECO tables")
    filters = None
    if labs is not None:
        wanted = sorted({str(lab) for lab in labs})
        known = set(pd.read_parquet(paths[1], columns=["lang"])["lang"].unique())
        if unknown := sorted(set(wanted) - known):
            raise ValueError(f"Unknown MECO labs: {unknown}")
        filters = [("lang", "in", wanted)]
    words = pd.read_parquet(paths[0], filters=filters)
    progress.report(1, 2, unit="tables", detail="Reading the MECO tables")
    fixations = pd.read_parquet(paths[1], filters=filters)
    progress.report(2, 2, unit="tables")
    return words.reset_index(drop=True), fixations.reset_index(drop=True)


def _meco_labs(frame: pd.DataFrame, labs: Iterable[str] | None) -> pd.DataFrame:
    """``frame``'s rows from ``labs`` (every row when ``None``)."""
    if labs is None:
        return frame
    wanted = {str(lab) for lab in labs}
    if unknown := sorted(wanted - set(frame["lang"].unique())):
        raise ValueError(f"Unknown MECO labs: {unknown}")
    return frame[frame["lang"].isin(wanted)].reset_index(drop=True)


# A reading is one reader's reading of one text, so the fixations' Trial ID is
# the reader and the text; the word boxes stay keyed by text (a lab's own
# translation and layout), which both tables map as the Text ID.
MECO_WORD_SCHEMA = dict(
    participant=None,
    trial="text_id",
    text_id="text_id",
    word_id="ianum",
    text="ia",
    line="line",
    left="left",
    right="right",
    top="top",
    bottom="bottom",
)
MECO_FIX_SCHEMA = dict(
    participant="uniform_id",
    trial="trial",
    text_id="text_id",
    timestamp="start",
    duration="dur",
    x="xs",
    y="ys",
    fixation_id="fixid",
    word_id="ianum",
)


def load_meco(
    root: str | Path,
    *,
    release: str = "l1_wave1",
    labs: Iterable[str] | None = None,
    download: bool = False,
    names: str = "source",
) -> ScanpathData:
    """Load MECO, the Multilingual Eye-movement Corpus, ready to plot.

    A participant is MECO's ``uniform_id`` (``"du_1"``), its lab's code and a
    number. A text is one lab's version of one of the twelve texts,
    ``<lab>-<item>`` (``"du-1"``), and a trial is one reader's reading of one,
    ``<participant>-<item>`` (``"du_1-1"``). In the L1 datasets each lab reads
    the texts in its own language: texts 1, 3, 7, 11 and 12 are translations of
    shared English originals, the other seven were written locally on the same
    topics, so the same item number in two labs is only a matched text for
    those five. In the L2 datasets every lab reads the same English texts, each
    on its own screen.

    MECO publishes no word boxes: they are rebuilt from where popEye placed
    each fixation's letter. Fixations are drawn where they were recorded
    (``xs``, ``ys``); popEye's drift-corrected positions are kept as ``xn`` and
    ``yn``.

    MECO does not record each lab's monitor. Pass ``canvas_size=MECO_CANVAS``
    (1920×1080 px, which every lab's text fits) to
    [`plot_scanpath`][scanpath_studio.api.plot_scanpath], as the app and
    ``render --meco`` do: estimated from the data, the canvas would stretch to
    the few fixations far off the screen.

    Args:
        root: The folder holding the release's OSF reports, or to download them
            into.
        release: ``"l1_wave1"``, ``"l1_wave2"``, ``"l2_wave1"`` or
            ``"l2_wave2"``.
        labs: Load only these labs (``["en", "he"]``), by the code in each
            participant's id.
        download: Fetch the two reports on first use, 30–60 MB.
        names: ``"source"`` for popEye's column names, ``"canonical"`` for the
            internal ones (see `api.load_scanpath_data`).

    Returns:
        A :class:`~scanpath_studio.api.ScanpathData`: the normalized
        ``(words, fixations)`` frames, with ``.column_names`` mapping the
        dataset's own column names.

    Examples:
        ```python
        import scanpath_studio as sps

        from scanpath_studio.datasets import MECO_CANVAS

        words, fixations = sps.load_meco("data/MECO", labs=["en"], download=True)
        fig = sps.plot_scanpath(
            words, fixations, "en_1", "en_1-1", canvas_size=MECO_CANVAS
        )
        ```
    """
    words_raw, fixations_raw = meco_raw_frames(
        root, release=release, labs=labs, download=download
    )
    return normalize_meco(words_raw, fixations_raw, names=names)


def normalize_meco(
    words_raw: pd.DataFrame, fixations_raw: pd.DataFrame, *, names: str
) -> ScanpathData:
    from . import api

    return api.load_scanpath_data(
        words=words_raw,
        fixations=fixations_raw,
        word_schema=dict(MECO_WORD_SCHEMA),
        fix_schema=dict(MECO_FIX_SCHEMA),
        names=names,
    )
