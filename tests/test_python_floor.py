"""No dataclass in the package has a default Python 3.11 refuses.

Pull requests are tested on one newer Python, which accepts some defaults
3.11 rejects when the module is imported.
"""

import dataclasses
import importlib
import inspect
import pkgutil
from types import MappingProxyType

import scanpath_studio

# Importing these runs the app.
_ENTRY_SCRIPTS = frozenset({"__main__", "streamlit_entry"})

# 3.11's dataclasses refuse a default whose class is unhashable. A
# mappingproxy only became hashable in 3.12, so the Python the tests run on
# accepts it.
_UNHASHABLE_ON_311 = (MappingProxyType,)


def _classes_in(owner: object, module: str, seen: set[type]):
    """The classes ``module`` defines under ``owner``, nested ones too."""
    for _, obj in inspect.getmembers(owner, inspect.isclass):
        if obj.__module__ == module and obj not in seen:
            seen.add(obj)
            yield obj
            yield from _classes_in(obj, module, seen)


def _package_dataclasses():
    for info in pkgutil.iter_modules(scanpath_studio.__path__):
        if info.name in _ENTRY_SCRIPTS:
            continue
        module = importlib.import_module(f"scanpath_studio.{info.name}")
        for cls in _classes_in(module, module.__name__, set()):
            if dataclasses.is_dataclass(cls):
                yield cls


def test_no_dataclass_default_is_unhashable_on_python_311():
    offenders = [
        f"{cls.__module__}.{cls.__qualname__}.{field.name}"
        for cls in _package_dataclasses()
        for field in dataclasses.fields(cls)
        if field.default is not dataclasses.MISSING
        and (
            isinstance(field.default, _UNHASHABLE_ON_311)
            or type(field.default).__hash__ is None
        )
    ]
    assert not offenders, (
        "Python 3.11 cannot import a dataclass with these defaults; use "
        f"field(default_factory=...): {offenders}"
    )
