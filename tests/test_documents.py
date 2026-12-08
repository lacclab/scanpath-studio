"""The one reader of the versioned JSON files a user holds (`documents.decode`).

Each format's own tests check what its file means; these check the steps every
format shares, on a format made up for the test. The invariants over every
real format are in `tests/test_properties.py`.
"""

from __future__ import annotations

import pytest

from scanpath_studio.documents import DocumentError, DocumentFormat, decode, envelope

_CALLS: list[int] = []


def _step(version: int):
    def migrate(document: dict) -> dict:
        _CALLS.append(version)
        return {**document, f"via_{version}": True}

    return migrate


TOY = DocumentFormat(
    name="toy file",
    version=4,
    not_this="Not a toy file.",
    kind="toy",
    migrations=(_step(2), _step(3)),
    missing=2,
)


def test_an_old_document_walks_through_each_step_in_order():
    _CALLS.clear()
    document = decode(TOY, {"kind": "toy", "schema": 2})
    assert _CALLS == [2, 3]
    assert document == {"kind": "toy", "schema": 4, "via_2": True, "via_3": True}
    _CALLS.clear()
    assert decode(TOY, {"kind": "toy", "schema": 3}) == {
        "kind": "toy",
        "schema": 4,
        "via_3": True,
    }
    assert _CALLS == [3]


@pytest.mark.parametrize("version", [None, "4", 4.0, True, 1, -1, float("nan")])
def test_a_document_without_a_usable_version_reads_as_missing(version):
    """A version is a whole number from the oldest one read up; anything else
    reads as `missing`, here the oldest."""
    _CALLS.clear()
    decode(TOY, {"kind": "toy", "schema": version})
    assert _CALLS == [2, 3]


@pytest.mark.parametrize(
    "payload", [[1], "toy", {"schema": 4}, {"kind": "other", "schema": 4}]
)
def test_anything_but_a_document_of_the_kind_is_refused(payload):
    with pytest.raises(DocumentError, match="Not a toy file"):
        decode(TOY, payload)


def test_a_format_without_missing_refuses_an_unversioned_document():
    strict = DocumentFormat(name="strict file", version=1, not_this="Not strict.")
    with pytest.raises(DocumentError, match="Not strict"):
        decode(strict, {"datasets": {}})
    assert decode(strict, envelope(strict, {"datasets": {}})) == {
        "schema": 1,
        "datasets": {},
    }


def test_the_document_is_copied_before_a_step_changes_it():
    nested = {"kind": "toy", "schema": 2, "section": {"a": 1}}
    document = decode(TOY, nested)
    document["section"]["a"] = 2
    assert nested == {"kind": "toy", "schema": 2, "section": {"a": 1}}


def test_the_envelope_comes_first_in_the_order_files_have_always_had():
    written = envelope(TOY, {"body": 1}, app="1.0")
    assert list(written) == ["kind", "schema", "app", "body"]
    assert written["app"] == {"name": "Scanpath Studio", "version": "1.0"}
