"""Every data file in the package ships in the wheel.

Only the globs in `pyproject.toml`'s package-data ship, so a new asset folder
without a glob works from a checkout and is missing from every pip install and
desktop bundle.
"""

from __future__ import annotations

import glob
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "scanpath_studio"
SKIPPED = {"__pycache__", ".DS_Store"}


def test_every_data_file_ships():
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    globs = config["tool"]["setuptools"]["package-data"]["scanpath_studio"]
    # Expanded as setuptools expands them (build_py.find_data_files).
    shipped = {
        Path(match).relative_to(PACKAGE).as_posix()
        for pattern in globs
        for match in glob.glob(str(PACKAGE / pattern), recursive=True)
        if Path(match).is_file()
    }
    data = {
        path.relative_to(PACKAGE).as_posix()
        for path in PACKAGE.rglob("*")
        if path.is_file()
        and path.suffix != ".py"
        and not SKIPPED.intersection(path.relative_to(PACKAGE).parts)
    }
    assert any(name.startswith("assets/replay/") for name in data)
    assert sorted(data - shipped) == []
