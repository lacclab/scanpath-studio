"""Where the sample data's files are, and the archive they are downloaded from.

The sample data is a small subset of OneStop Eye Movements: four readers' Words
and Fixations tables, their recorded raw gaze and the experiment's stimulus
images. The repository keeps it under ``sample_data/``, where the tests, the
docs build and the hosted app read it, but the package does not ship it: a
pip install or a desktop bundle downloads it once, as one zip archive attached
to a GitHub release and pinned here by its SHA-256, into a folder under the
per-user download folder the public corpora use.

`sample_folder` finds the files: the package's own ``sample_data/`` first
(a source checkout, an editable install, the hosted app), then the downloaded
copy, else ``None``. The API and the CLI answer ``None`` by downloading
(`datasets.download_sample_data`); the app offers the download.

The archive is built from the repository's files by `write_archive`
(``scripts/build_sample_data_archive.py``), byte for byte the same on every
machine, so a test can check that the files here are the ones the pinned
archive holds. Regenerating the sample data changes them: that needs a new
archive under a new tag, with `ARCHIVE_TAG`, `ARCHIVE_SHA256` and
`ARCHIVE_SIZE` moved to it.

Neither Streamlit nor the network is imported here: the download itself sits
with the public corpora's in `datasets`.
"""

from __future__ import annotations

import hashlib
import os
import zipfile
from importlib import resources
from pathlib import Path

from ..shared.constants import DOWNLOAD_DIR_ENV, PACKAGE_NAME

#: The GitHub release that carries the archive, and the folder a downloaded
#: copy is kept in. A tag of its own, not a ``v*`` release tag: the asset's URL
#: stays the same across app releases, and only new sample data needs a new
#: tag (``sample-data-v<N>``), whose copy then sits beside the old one rather
#: than replacing a folder an older install still reads.
ARCHIVE_TAG = "sample-data-v2"
ARCHIVE_NAME = f"scanpath-studio-{ARCHIVE_TAG}.zip"
ARCHIVE_URL = (
    "https://github.com/lacclab/scanpath-studio/releases/download/"
    f"{ARCHIVE_TAG}/{ARCHIVE_NAME}"
)
#: The archive's SHA-256 and size in bytes. A download that differs in either
#: is refused, one that runs past the size as soon as it does, so the URL can
#: only ever deliver these files.
ARCHIVE_SHA256 = "7fcb338f1739f1eac5ff3d6b8121cc4e5f812ad8125144d0eccfa2e464b9a9d9"
ARCHIVE_SIZE = 13_409_713

#: The subset's files under its folder, as globs. The mixed-script tables,
#: the ``coauthor/`` example and the ``example_study/`` in ``sample_data/``
#: are not OneStop's and ship in the package. The tables' CSV copies stay in the repository only: the
#: loaders read the Parquet.
ARCHIVE_GLOBS = (
    "fixations.parquet",
    "ia.parquet",
    "raw_gaze.parquet",
    "images/*.csv",
    "images/*.png",
)
#: Every file of the subset under ``sample_data/``, none of which the wheel or
#: the desktop bundle ships: the archive's, and the tables' CSV copies.
REPOSITORY_ONLY = (*ARCHIVE_GLOBS, "fixations.csv", "ia.csv")
#: The files whose presence means a folder holds the sample data.
_MARKERS = (
    "fixations.parquet",
    "ia.parquet",
    "raw_gaze.parquet",
    "images/manifest.csv",
)

#: Every member's timestamp, permissions and host system, fixed so the archive
#: does not depend on when, where or on which system it was built. Members are
#: stored uncompressed: the Parquet and PNG files are compressed already, and
#: a deflated member's bytes would depend on the zlib that wrote them.
_MEMBER_TIME = (1980, 1, 1, 0, 0, 0)
_MEMBER_MODE = 0o644
_UNIX_HOST = 3


def package_folder() -> Path:
    """The package's own ``sample_data/``, which holds the sample data in a
    source checkout and only the small examples in an installed copy."""
    return Path(str(resources.files(PACKAGE_NAME).joinpath("sample_data")))


def user_data_home() -> Path:
    """Where an installed copy keeps the data it downloads.

    ``SCANPATH_STUDIO_DATA_HOME`` when set, else ``scanpath-studio`` under
    ``%LOCALAPPDATA%`` on Windows and under ``$XDG_DATA_HOME`` (by default
    ``~/.local/share``) elsewhere. Never inside the installed package, where a
    download would be lost with the environment or refused on a read-only
    install.
    """
    override = os.environ.get("SCANPATH_STUDIO_DATA_HOME", "").strip()
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "scanpath-studio"
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "scanpath-studio"


def download_folder() -> Path:
    """Where a downloaded copy of the sample data is kept.

    `ARCHIVE_TAG` under the folder the public corpora download into when none
    is chosen: ``SCANPATH_STUDIO_DOWNLOAD_DIR`` when set (a relative one under
    the per-user data home), else ``data`` in the per-user data home, as the
    app's default *Download folder* in an installed copy. The app's own
    *Download folder* setting is a session's and is not read here, so the
    app, the CLI and the API all find one copy. A source checkout has the
    files in its package and never looks here.
    """
    configured = os.environ.get(DOWNLOAD_DIR_ENV, "").strip()
    root = (
        user_data_home() / Path(configured).expanduser()
        if configured
        else user_data_home() / "data"
    )
    return (root / ARCHIVE_TAG).resolve()


def holds_sample(folder: Path) -> bool:
    """Whether ``folder`` holds the sample data. Path stats only."""
    return all((folder / name).is_file() for name in _MARKERS)


def sample_folder() -> Path | None:
    """The folder to read the sample data from, or ``None`` before it is
    downloaded: the package's ``sample_data/``, else the downloaded copy."""
    if holds_sample(package_folder()):
        return package_folder()
    return _downloaded_copy(download_folder())


def _downloaded_copy(folder: Path) -> Path | None:
    """``folder`` when it holds the sample data, else the one folder inside it
    when that one does: the archive unzipped by hand, with an unzip tool that
    puts the files in a folder named after the archive (macOS's and Windows'
    do)."""
    if holds_sample(folder):
        return folder
    try:
        inner = [entry for entry in folder.iterdir() if entry.is_dir()]
    except OSError:
        return None
    if len(inner) == 1 and holds_sample(inner[0]):
        return inner[0]
    return None


def archive_files(folder: Path) -> list[tuple[str, Path]]:
    """The subset's files in ``folder`` as ``(name in the archive, path)``,
    sorted by name: the archive's members, in its order."""
    found: dict[str, Path] = {}
    for pattern in ARCHIVE_GLOBS:
        for path in folder.glob(pattern):
            if path.is_file():
                found[path.relative_to(folder).as_posix()] = path
    return sorted(found.items())


def write_archive(folder: Path, dest: Path) -> str:
    """Write the sample data in ``folder`` to the zip ``dest``; its SHA-256.

    The same files give the same bytes on every machine and Python: members in
    name order, stored, with a fixed timestamp, permissions and host system.
    Raises ``FileNotFoundError`` for a folder that does not hold the sample.
    """
    if not holds_sample(folder):
        raise FileNotFoundError(f"{folder} does not hold the sample data.")
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_STORED) as archive:
        for name, path in archive_files(folder):
            info = zipfile.ZipInfo(name, date_time=_MEMBER_TIME)
            info.compress_type = zipfile.ZIP_STORED
            info.create_system = _UNIX_HOST
            info.external_attr = _MEMBER_MODE << 16
            archive.writestr(info, path.read_bytes())
    return file_sha256(dest)


def file_sha256(path: Path) -> str:
    """The SHA-256 of the file at ``path``."""
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()
