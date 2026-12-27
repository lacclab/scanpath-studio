"""Names that moved out of `scanpath_studio.datasets` stay importable from it."""

import pytest

from scanpath_studio import datasets, onestop, potec


@pytest.mark.parametrize(
    ("name", "module"),
    [("load_potec", potec), ("potec_raw_frames", potec), ("load_onestop", onestop)],
)
def test_moved_name_still_imports_with_a_warning(name, module):
    with pytest.warns(DeprecationWarning, match=f"datasets.{name} has moved"):
        found = getattr(datasets, name)
    assert found is getattr(module, name)


def test_from_import_still_works():
    with pytest.warns(DeprecationWarning):
        from scanpath_studio.datasets import load_potec  # noqa: F401


def test_unknown_name_still_raises():
    with pytest.raises(AttributeError):
        _ = datasets.no_such_name
