"""Where the package's modules are, for the tests that read their source.

The modules sit in folders (`ui`, `dataio`, `analysis`, `figures`, `shared`)
or beside the package's `__init__`. Their names are unique across folders, so
a test names a module without its folder: ``plots``, not ``figures.plots``.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from types import ModuleType

PACKAGE = Path(__file__).resolve().parents[1] / "scanpath_studio"

#: The folders code is sorted into.
FOLDERS = tuple(sorted(path.parent.name for path in PACKAGE.glob("*/__init__.py")))


def _module_files() -> dict[str, Path]:
    files = {path.stem: path for path in sorted(PACKAGE.glob("*.py"))}
    for folder in FOLDERS:
        for path in sorted((PACKAGE / folder).glob("*.py")):
            if path.stem == "__init__":
                continue
            assert path.stem not in files, f"two modules are called {path.stem}"
            files[path.stem] = path
    return files


#: Every module's file by its name; ``__init__`` is the package's own.
MODULE_FILES = _module_files()


def dotted(module: str) -> str:
    """A module's import name: ``plots`` → ``scanpath_studio.figures.plots``."""
    parts = MODULE_FILES[module].relative_to(PACKAGE.parent).with_suffix("").parts
    return ".".join(part for part in parts if part != "__init__")


def load(module: str) -> ModuleType:
    return importlib.import_module(dotted(module))
