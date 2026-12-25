"""The license texts the desktop bundle carries for what is inside it."""

from __future__ import annotations

import http.client
import io
import re
import shutil
from importlib import metadata

import imageio_ffmpeg
import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from desktop import bundle_licenses
from desktop.bundle_licenses import (
    INDEX_NAME,
    REMOTE_TEXTS,
    _write_system_libraries,
    bundled_distributions,
    download,
    license_files,
    license_name,
    write_licenses,
)

#: What the GPL, version 3, can't be combined with, as packages declare it.
CONFLICTING = re.compile(
    r"\bGPL-?2\.0(-only)?($|[ ;)])|\(GPLv2\)|SSPL|BUSL|non-?commercial|\bBY-NC\b"
    r"|Proprietary|not stated|Commons Clause|\bCDDL\b|\bEPL-1|Free for|Freely Distributable",
    re.IGNORECASE,
)


def _runtime_distributions() -> list[metadata.Distribution]:
    """Everything a plain install of the app brings, itself left out."""
    seen, queue = set(), [Requirement("scanpath-studio")]
    while queue:
        requirement = queue.pop()
        name = canonicalize_name(requirement.name)
        for extra in {"", *requirement.extras} - {e for n, e in seen if n == name}:
            seen.add((name, extra))
            queue += [
                needed
                for needed in map(Requirement, metadata.requires(name) or [])
                if needed.marker is None or needed.marker.evaluate({"extra": extra})
            ]
    names = {name for name, _ in seen} - {"scanpath-studio"}
    return [metadata.distribution(name) for name in names]


def _a_module_of(name: str) -> str:
    dist = metadata.distribution(name)
    file = next(f for f in dist.files or [] if f.name == "__init__.py")
    return str(dist.locate_file(file))


def test_every_runtime_dependency_has_a_license_text():
    dists = _runtime_distributions()
    names = {canonicalize_name(dist.metadata["Name"]) for dist in dists}
    assert {"streamlit", "pandas", "anyio", "imageio-ffmpeg", "psutil"} <= names
    without = {name for name in names if not license_files(metadata.distribution(name))}
    assert without <= set(REMOTE_TEXTS)


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("pandas", "HAVEN_LICENSE"),
        ("scipy", "COPYING_QHULL.txt"),
        ("scipy", "LICENSE_DOP"),
        ("imageio-ffmpeg", "LICENSE"),
    ],
)
def test_the_texts_of_the_code_inside_a_package_are_found(name, text):
    found = license_files(metadata.distribution(name))
    assert text in {path.name for _, path in found}
    assert len({path for _, path in found}) == len(found)


def test_the_bundle_gets_the_texts_of_what_it_was_collected_from(tmp_path):
    sources = [
        _a_module_of("pandas"),
        _a_module_of("streamlit"),
        imageio_ffmpeg.get_ffmpeg_exe(),
        __file__,
    ]
    assert [dist.metadata["Name"] for dist in bundled_distributions(sources)] == [
        "imageio-ffmpeg",
        "pandas",
        "streamlit",
    ]
    fetched = []

    def fetch(url: str) -> bytes:
        fetched.append(url)
        return b"text"

    folder = write_licenses(tmp_path / "licenses", sources, fetch)
    index = (folder / INDEX_NAME).read_text(encoding="utf-8")
    entries = re.findall(r"^(\S+)\n  License: .+$", index, re.MULTILINE)
    pandas, python, streamlit = (
        next(entry for entry in entries if entry.startswith(name))
        for name in ("pandas-", "python-", "streamlit-")
    )
    assert "Python Software Foundation" in (folder / python / "LICENSE.txt").read_text(
        encoding="utf-8"
    )
    assert (folder / python / "license.rst").read_bytes() == b"text"
    assert (folder / streamlit / "NOTICES").read_bytes() == b"text"
    assert list((folder / pandas).rglob("*HAVEN_LICENSE"))
    version = metadata.version("streamlit")
    assert (
        f"https://raw.githubusercontent.com/streamlit/streamlit/{version}/NOTICES"
        in (fetched)
    )
    ffmpeg = (folder / "ffmpeg" / INDEX_NAME).read_text(encoding="utf-8")
    assert ffmpeg.startswith("ffmpeg version ")
    assert f"/blob/v{metadata.version('imageio-ffmpeg')}/tools/" in ffmpeg


def test_a_package_without_a_text_stops_the_build(tmp_path, monkeypatch):
    monkeypatch.setattr(bundle_licenses, "REMOTE_TEXTS", {})
    with pytest.raises(FileNotFoundError, match="streamlit"):
        write_licenses(tmp_path, [_a_module_of("streamlit")], lambda _url: b"text")


@pytest.mark.parametrize(
    ("declared", "conflicts"),
    [
        ("GPL-2.0-only", True),
        ("GPL-2.0", True),
        ("GNU General Public License v2 (GPLv2)", True),
        ("CC-BY-NC-4.0", True),
        ("Other/Proprietary License", True),
        ("GPL-2.0-or-later", False),
        ("GNU General Public License v2 or later (GPLv2+)", False),
        ("Apache-2.0 AND MIT", False),
    ],
)
def test_the_conflict_pattern(declared, conflicts):
    assert bool(CONFLICTING.search(declared)) is conflicts


def test_no_runtime_dependency_conflicts_with_the_gpl():
    declared = {d.metadata["Name"]: license_name(d) for d in _runtime_distributions()}
    # Its classifiers say "Other/Proprietary" too; its license text is MIT and
    # Apache 2.0.
    declared["streamlit-sortables"] = declared["streamlit-sortables"].replace(
        "; Other/Proprietary License", ""
    )
    assert not {name for name, text in declared.items() if CONFLICTING.search(text)}


@pytest.mark.skipif(shutil.which("dpkg-query") is None, reason="Debian packages")
def test_a_system_library_brings_its_package_s_copyright(tmp_path, capsys):
    entries = _write_system_libraries(
        tmp_path,
        ["/lib/x86_64-linux-gnu/libz.so.1", "/opt/libmine.so", "/opt/libpython3.so"],
    )
    assert entries == ["system/zlib1g\n  License: see its copyright file"]
    assert (tmp_path / "system/zlib1g/copyright").stat().st_size
    assert (tmp_path / "system/common-licenses/LGPL-2.1").is_file()
    assert capsys.readouterr().out.endswith("no license text: libmine.so\n")


@pytest.mark.skipif(shutil.which("dpkg-query") is None, reason="Debian packages")
def test_a_library_of_the_same_name_elsewhere_is_not_the_package_s(tmp_path, capsys):
    assert _write_system_libraries(tmp_path, ["/opt/other/libz.so.1"]) == []
    assert "libz.so.1" in capsys.readouterr().out


def test_license_files_of_an_older_layout_are_found(tmp_path):
    site = tmp_path / "lib/python3/site-packages"
    info = site / "old-1.0.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text("Metadata-Version: 2.1\nName: old\nVersion: 1.0\n")
    listed = [
        "old-1.0.dist-info/LICENSE.APACHE",
        "../../../share/doc/old/COPYING",
        "old/licenses.py",
    ]
    for path in listed:
        (site / path).resolve().parent.mkdir(parents=True, exist_ok=True)
        (site / path).resolve().touch()
    (info / "RECORD").write_text("".join(f"{path},,\n" for path in listed))
    found = license_files(metadata.PathDistribution(info))
    assert [path.as_posix() for _, path in found] == [
        "LICENSE.APACHE",
        "share/doc/old/COPYING",
    ]


def test_a_dropped_download_is_tried_again(monkeypatch):
    answers = [http.client.RemoteDisconnected("gone"), io.BytesIO(b"text")]

    def urlopen(*_args, **_kwargs):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(bundle_licenses.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(bundle_licenses.time, "sleep", lambda _seconds: None)
    assert download("https://example.org/LICENSE") == b"text"
