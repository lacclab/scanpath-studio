"""The license texts the desktop bundle carries for the libraries inside it.

A wheel leaves its dependencies to pip, which installs each one with its own
license file. The bundle holds the libraries themselves, and their licenses ask
that a copy come with the license text. PyInstaller collects a library's
metadata only where code reads it, so the spec hands :func:`write_licenses` the
files it collected and ships the result as ``licenses/``: a folder per library
and an index.

Streamlit's wheel holds no license text, and neither it nor every Python
installer names the software built into it (hundreds of JavaScript packages and
the fonts; OpenSSL, libffi, …). Those texts are downloaded from the projects'
repositories at the bundled version, so a build needs the network.
"""

from __future__ import annotations

import os
import platform
import re
import shutil
import ssl
import subprocess
import sys
import sysconfig
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable
from importlib import metadata
from pathlib import Path

from packaging.utils import canonicalize_name

INDEX_NAME = "README.txt"
#: The distributions whose own texts are only in their repository.
REMOTE_TEXTS = {
    "streamlit": (
        "https://raw.githubusercontent.com/streamlit/streamlit/{version}/LICENSE",
        "https://raw.githubusercontent.com/streamlit/streamlit/{version}/NOTICES",
    ),
}
PYTHON_THIRD_PARTY = (
    "https://raw.githubusercontent.com/python/cpython/v{version}/Doc/license.rst"
)
_LICENSE_NAME = re.compile(
    r"(licen[sc]e|copying|copyright|notice|authors)", re.IGNORECASE
)

_INTRODUCTION = """\
The software inside the Scanpath Studio desktop app, and its licenses.

Scanpath Studio's own license is in LICENSE, one folder up. NOTICE, beside it,
credits the code and data adapted in Scanpath Studio. Below, "License" is what
each package declares; the texts in its folder are what applies.
"""

_FFMPEG_SOURCES = """\
Where its source code is
------------------------
FFmpeg is under the GNU General Public License; the text of version 3 is in
LICENSE, two folders up.

- The build this program comes from, and its download address:
  https://github.com/imageio/imageio-ffmpeg/blob/v{version}/tools/ffmpeg-sources.json
- FFmpeg, at the version printed above: https://ffmpeg.org/releases/, or
  https://github.com/FFmpeg/FFmpeg when the version ends in "g" and a commit.
- The builds, their scripts and the libraries built into them:
  https://github.com/BtbN/FFmpeg-Builds (Linux),
  https://www.gyan.dev/ffmpeg/builds/ (Windows) and
  https://www.osxexperts.net/ (macOS).
- The GPL libraries among those: https://code.videolan.org/videolan/x264 and
  https://bitbucket.org/multicoreware/x265_git
"""


def _key(path: str | os.PathLike[str]) -> str:
    return os.path.normcase(os.path.realpath(path))


def _folder_name(dist: metadata.Distribution) -> str:
    return f"{canonicalize_name(dist.metadata['Name'])}-{dist.version}"


def bundled_distributions(sources: Iterable[str]) -> list[metadata.Distribution]:
    """The installed distributions that any of ``sources`` belongs to, by name;
    not Scanpath Studio, whose license is the bundle's own."""
    wanted = {_key(source) for source in sources}
    found = {
        _folder_name(dist): dist
        for dist in metadata.distributions()
        if any(_key(str(dist.locate_file(file))) in wanted for file in dist.files or [])
    }
    return [
        dist
        for _, dist in sorted(found.items())
        if canonicalize_name(dist.metadata["Name"]) != "scanpath-studio"
    ]


def license_name(dist: metadata.Distribution) -> str:
    """The license a distribution declares, in its own words."""
    meta = dist.metadata
    if expression := meta.get("License-Expression"):
        return expression
    classifiers = [
        line.rsplit("::", 1)[-1].strip()
        for line in meta.get_all("Classifier") or []
        if line.startswith("License ::")
    ]
    declared = (meta.get("License") or "").strip().splitlines()
    return "; ".join(classifiers) or (declared[0] if declared else "not stated")


def license_files(dist: metadata.Distribution) -> list[tuple[Path, Path]]:
    """``(file, its path in the bundle's folder)`` for every license text the
    distribution installed: all of ``*.dist-info/licenses/``, or what is named
    like one in an older ``*.dist-info/``. A package vendored inside another
    has such a folder of its own."""
    found = []
    for file in dist.files or []:
        at = next(
            (i for i, part in enumerate(file.parts) if part.endswith(".dist-info")),
            None,
        )
        if at is None:
            continue
        rest = file.parts[at + 1 :]
        if rest[0] == "licenses" or (len(rest) == 1 and _LICENSE_NAME.match(rest[0])):
            vendored = file.parts[at : at + 1] if at else ()
            found.append((Path(str(dist.locate_file(file))), Path(*vendored, *rest)))
    return found


def download(url: str) -> bytes:
    """The bytes at ``url``, trying again after a passing failure."""
    import truststore

    context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    for pause in (5, 15, 45, None):
        try:
            with urllib.request.urlopen(url, timeout=60, context=context) as response:
                return response.read()
        except urllib.error.URLError as error:
            missing = isinstance(error, urllib.error.HTTPError) and error.code == 404
            if missing or pause is None:
                raise
            time.sleep(pause)
    raise AssertionError  # the last round returned or raised


def _write_python(folder: Path, fetch: Callable[[str], bytes]) -> str:
    """Python's license and those of what is built into it; return its entry."""
    version = platform.python_version()
    places = (sysconfig.get_path("stdlib"), sys.base_prefix)
    text = next(
        (
            path
            for place in places
            for path in (Path(place, "LICENSE.txt"), Path(place, "LICENSE"))
            if path.is_file()
        ),
        None,
    )
    if text is None:
        raise FileNotFoundError(f"no Python license text in {places}")
    target = folder / f"python-{version}"
    target.mkdir()
    shutil.copyfile(text, target / "LICENSE.txt")
    third_party = fetch(PYTHON_THIRD_PARTY.format(version=version))
    (target / "license.rst").write_bytes(third_party)
    return (
        f"{target.name}\n  License: PSF-2.0; license.rst has those of the software "
        "built into Python"
    )


def _write_distribution(
    folder: Path, dist: metadata.Distribution, fetch: Callable[[str], bytes]
) -> str:
    """One library's texts; return its index entry."""
    target = folder / _folder_name(dist)
    texts = {str(path): file.read_bytes() for file, path in license_files(dist)}
    for url in REMOTE_TEXTS.get(canonicalize_name(dist.metadata["Name"]), ()):
        texts[url.rsplit("/", 1)[1]] = fetch(url.format(version=dist.version))
    if not texts:
        raise FileNotFoundError(
            f"{target.name} installs no license text: name where its repository "
            "keeps one in REMOTE_TEXTS"
        )
    for name, text in texts.items():
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text)
    return f"{target.name}\n  License: {license_name(dist)}"


def _write_ffmpeg(folder: Path) -> str:
    """What the bundled FFmpeg says of itself and where its source is; return
    its index entry."""
    import imageio_ffmpeg

    program = imageio_ffmpeg.get_ffmpeg_exe()
    said = [
        subprocess.run(
            [program, "-hide_banner", flag], capture_output=True, text=True, check=True
        ).stdout.strip()
        for flag in ("-version", "-L")
    ]
    sources = _FFMPEG_SOURCES.format(version=imageio_ffmpeg.__version__)
    (folder / "ffmpeg").mkdir()
    (folder / "ffmpeg" / INDEX_NAME).write_text(
        "\n\n".join([*said, sources]), encoding="utf-8"
    )
    return (
        "ffmpeg\n  License: GNU General Public License; README.txt has its version "
        "and where its source is"
    )


def _write_system_libraries(folder: Path, sources: Iterable[str]) -> list[str]:
    """The copyright files of the Debian or Ubuntu packages that ``sources``
    come from; elsewhere Python brings its libraries, and their licenses."""
    names = {os.path.basename(source) for source in sources}
    if not names or shutil.which("dpkg-query") is None:
        return []
    found = subprocess.run(
        ["dpkg-query", "-S", *(f"*/{name}" for name in sorted(names))],
        capture_output=True,
        text=True,
        check=False,  # 1 when any name is in no package
    ).stdout
    entries = []
    packages = re.findall(r"^([a-z0-9][\w.+-]*)(?::\w+)?: /", found, re.MULTILINE)
    for package in sorted(set(packages)):
        text = Path("/usr/share/doc", package, "copyright")
        if text.is_file():
            target = folder / "system" / package
            target.mkdir(parents=True)
            shutil.copyfile(text, target / "copyright")
            entries.append(f"system/{package}\n  License: see its copyright file")
    return entries


def write_licenses(
    folder: Path,
    sources: Iterable[str],
    fetch: Callable[[str], bytes] = download,
) -> Path:
    """Fill ``folder`` with the license texts of what ``sources``, the files a
    bundle was collected from, belong to, and an index; return ``folder``."""
    sources = list(sources)
    dists = bundled_distributions(sources)
    owned = {_key(str(d.locate_file(file))) for d in dists for file in d.files or []}
    libraries = [
        source
        for source in sources
        if _key(source) not in owned and re.search(r"\.so(\.|$)", source)
    ]
    folder.mkdir(parents=True, exist_ok=True)
    entries = [
        _write_python(folder, fetch),
        *(_write_distribution(folder, dist, fetch) for dist in dists),
        _write_ffmpeg(folder),
        *_write_system_libraries(folder, libraries),
    ]
    (folder / INDEX_NAME).write_text(
        "\n\n".join([_INTRODUCTION, *entries]) + "\n", encoding="utf-8"
    )
    return folder
