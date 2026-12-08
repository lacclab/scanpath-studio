"""Every file the package reads from its asset folders ships in the wheel.

Only the globs in `pyproject.toml`'s package-data ship, so a new asset folder
without a glob works from a checkout and is missing from every pip install and
desktop bundle.
"""

from __future__ import annotations

import tomllib
from fnmatch import fnmatch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "scanpath_studio"


def _shipped(relative: str, globs: list[str]) -> bool:
    # setuptools' `*` does not cross a folder; fnmatch's does.
    return any(
        fnmatch(relative, glob) and relative.count("/") == glob.count("/")
        for glob in globs
    )


def test_every_asset_file_ships():
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    globs = config["tool"]["setuptools"]["package-data"]["scanpath_studio"]
    assets = [
        path.relative_to(PACKAGE).as_posix()
        for folder in ("assets", "publication_assets")
        for path in (PACKAGE / folder).rglob("*")
        if path.is_file() and path.name != ".DS_Store"
    ]
    assert assets
    assert [path for path in assets if not _shipped(path, globs)] == []
