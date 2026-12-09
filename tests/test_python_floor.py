"""The package imports on the oldest Python it supports, checked from the
Python CI runs.

Pull requests are tested on one Python, so this pins what the older ones
refuse at import time.
"""

import dataclasses
import importlib
import inspect
import pkgutil
from types import MappingProxyType

import scanpath_studio

# Python 3.11's dataclasses refuse a default whose class is unhashable. A
# mappingproxy only became hashable in 3.12, so a newer Python accepts it.
_UNHASHABLE_ON_311 = (list, dict, set, MappingProxyType)


def _package_dataclasses():
    for info in pkgutil.iter_modules(scanpath_studio.__path__):
        module = importlib.import_module(f"scanpath_studio.{info.name}")
        for _, obj in inspect.getmembers(module, inspect.isclass):
            if dataclasses.is_dataclass(obj) and obj.__module__ == module.__name__:
                yield obj


def test_no_dataclass_default_is_unhashable_on_the_oldest_python():
    offenders = [
        f"{cls.__module__}.{cls.__qualname__}.{field.name}"
        for cls in _package_dataclasses()
        for field in dataclasses.fields(cls)
        if isinstance(field.default, _UNHASHABLE_ON_311)
        or (
            field.default is not dataclasses.MISSING
            and type(field.default).__hash__ is None
        )
    ]
    assert not offenders, (
        "Python 3.11 cannot import a dataclass with these defaults; use "
        f"field(default_factory=...): {offenders}"
    )
