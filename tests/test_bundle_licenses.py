"""The license texts the desktop bundle carries for what is inside it."""

from __future__ import annotations

import re
from importlib import metadata

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from desktop import bundle_licenses
from desktop.bundle_licenses import (
    INDEX_NAME,
    REMOTE_TEXTS,
    bundled_distributions,
    license_files,
    license_name,
    write_licenses,
)

#: What the GPL, version 3, can't be combined with, as packages declare it.
CONFLICTING = re.compile(
    r"\bGPL-?2\.0(-only)?($|[ ;)])|\(GPLv2\)|SSPL|BUSL|non-?commercial|\bBY-NC\b"
    r"|Commons Clause|\bCDDL\b|\bEPL-1|Free for|Freely Distributable",
    re.IGNORECASE,
)


def _runtime_distributions() -> list[metadata.Distribution]:
    """Everything a plain install of the app brings, itself left out."""
    names, queue = set(), [Requirement("scanpath-studio")]
    while queue:
        name = canonicalize_name(queue.pop().name)
        if name not in names:
            names.add(name)
            queue += [
                needed
                for needed in map(Requirement, metadata.requires(name) or [])
                if needed.marker is None or needed.marker.evaluate({"extra": ""})
            ]
    return [metadata.distribution(name) for name in names - {"scanpath-studio"}]


def _a_module_of(name: str) -> str:
    dist = metadata.distribution(name)
    file = next(f for f in dist.files or [] if f.name == "__init__.py")
    return str(dist.locate_file(file))


def test_every_runtime_dependency_has_a_license_text():
    dists = _runtime_distributions()
    names = {canonicalize_name(dist.metadata["Name"]) for dist in dists}
    assert {"streamlit", "pandas", "pyarrow", "starlette", "anyio"} <= names
    without = {name for name in names if not license_files(metadata.distribution(name))}
    assert without <= set(REMOTE_TEXTS)


def test_every_text_of_a_package_is_found():
    """pandas and numpy name the texts of the code inside them in many ways."""
    for name in ("pandas", "numpy"):
        dist = metadata.distribution(name)
        installed = [file for file in dist.files or [] if "licenses" in file.parts]
        assert len(installed) > 2
        assert len(license_files(dist)) == len(installed)


def test_the_bundle_gets_the_texts_of_what_it_was_collected_from(tmp_path):
    sources = [_a_module_of("pandas"), _a_module_of("streamlit"), __file__]
    assert [dist.metadata["Name"] for dist in bundled_distributions(sources)] == [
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
        ("GPL-2.0-or-later", False),
        ("GNU General Public License v2 or later (GPLv2+)", False),
        ("Apache-2.0 AND MIT", False),
    ],
)
def test_the_conflict_pattern(declared, conflicts):
    assert bool(CONFLICTING.search(declared)) is conflicts


def test_no_runtime_dependency_conflicts_with_the_gpl():
    for dist in _runtime_distributions():
        assert not CONFLICTING.search(license_name(dist)), dist.metadata["Name"]
