"""The one reader of the versioned JSON files a user holds (`documents.decode`).

Each format's own tests check what its file means; these check the steps every
format shares, on a format made up for the test. The invariants over every
real format are in `tests/test_properties.py`.
"""

from __future__ import annotations

import pytest

from scanpath_studio.shared import documents
from scanpath_studio.shared.documents import (
    DocumentError,
    DocumentFormat,
    decode,
    envelope,
    version_of,
)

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


@pytest.mark.parametrize("version", [1, 0, -1])
def test_a_document_without_a_version_or_older_than_read_reads_as_missing(version):
    """No version, or one older than the oldest read, reads as `missing`,
    here the oldest."""
    for payload in ({"kind": "toy"}, {"kind": "toy", "schema": version}):
        _CALLS.clear()
        decode(TOY, payload)
        assert _CALLS == [2, 3]


@pytest.mark.parametrize("version", [3, 3.0, "3"])
def test_a_version_written_as_a_float_or_digits_reads_as_that_version(version):
    _CALLS.clear()
    assert decode(TOY, {"kind": "toy", "schema": version})["schema"] == 4
    assert _CALLS == [3]


@pytest.mark.parametrize(
    "version",
    [None, True, False, 2.5, float("inf"), float("nan"), "abc", "-3", " 3", "", [3]],
)
def test_a_version_that_is_not_a_whole_number_is_refused(version):
    with pytest.raises(DocumentError, match="Not a toy file") as refused:
        decode(TOY, {"kind": "toy", "schema": version})
    assert not refused.value.newer
    with pytest.raises(DocumentError, match="Not a toy file"):
        version_of(TOY, {"schema": version})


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
    with pytest.raises(DocumentError, match="Not strict"):
        decode(strict, {"schema": True})
    assert decode(strict, envelope(strict, {"datasets": {}})) == {
        "schema": 1,
        "datasets": {},
    }


def test_the_document_is_copied_before_a_step_changes_it():
    nested = {"kind": "toy", "schema": 2, "section": {"a": 1}}
    document = decode(TOY, nested)
    document["section"]["a"] = 2
    assert nested == {"kind": "toy", "schema": 2, "section": {"a": 1}}


def test_a_newer_document_is_refused_as_newer():
    strict = DocumentFormat(name="strict file", version=1, not_this="Not strict.")
    with pytest.raises(DocumentError) as refused:
        decode(strict, {"schema": 2})
    assert refused.value.newer
    assert str(refused.value) == (
        "This strict file is from a newer version of Scanpath Studio "
        "(format 2; this one reads format 1). Update Scanpath Studio to open it."
    )


def test_a_format_with_an_older_note_refuses_an_older_document():
    """A format that says what to do instead refuses a document older than it
    reads, rather than reading it as ``missing``; an unversioned one still is."""
    advised = DocumentFormat(
        name="toy file",
        version=4,
        not_this="Not a toy file.",
        kind="toy",
        migrations=(_step(3),),
        missing=3,
        older_note="Save it again.",
    )
    with pytest.raises(DocumentError, match="older version") as refused:
        decode(advised, {"kind": "toy", "schema": 2})
    assert refused.value.older and not refused.value.newer
    assert str(refused.value).endswith("Save it again.")
    assert decode(advised, {"kind": "toy"}) == {
        "kind": "toy",
        "schema": 4,
        "via_3": True,
    }


def test_missing_must_be_a_version_the_migrations_start_from():
    with pytest.raises(ValueError, match="missing"):
        DocumentFormat(
            name="toy file", version=4, not_this="", migrations=(_step(3),), missing=2
        )


def test_missing_may_be_the_current_version():
    """A format that has always read an unversioned file as its current one
    (the annotations file) reads it without a migration."""
    current = DocumentFormat(
        name="toy file", version=4, not_this="", migrations=(_step(3),), missing=4
    )
    assert decode(current, {"body": 1}) == {"body": 1, "schema": 4}


def test_a_version_with_more_digits_than_python_reads_is_refused():
    with pytest.raises(DocumentError) as refused:
        version_of(TOY, {"schema": "9" * 5000})
    assert str(refused.value) == "Not a toy file."


def test_a_document_nested_too_deep_to_migrate_is_refused():
    """`json.loads` reads nesting deeper than a migration's copy can take: the
    reader refuses the file rather than raise `RecursionError` at its caller.
    A current document is not copied, so it reads at any depth."""
    deep: object = 0
    for _ in range(1000):
        deep = {"a": deep}
    with pytest.raises(DocumentError, match="Not a toy file"):
        decode(TOY, {"kind": "toy", "schema": 2, "extra": deep})
    assert decode(TOY, {"kind": "toy", "schema": 4, "extra": deep})["extra"] is deep


def test_the_envelope_comes_first_in_the_order_files_have_always_had():
    written = envelope(TOY, {"body": 1}, app="1.0")
    assert list(written) == ["kind", "schema", "app", "body"]
    assert written["app"] == {"name": "Scanpath Studio", "version": "1.0"}


def test_a_body_that_supplies_the_header_is_refused_by_name():
    """The error names every header key the body would overwrite, so the
    writer's bug is found from the message alone."""
    with pytest.raises(
        ValueError, match=r"^toy file: the body supplies the header's kind, schema$"
    ):
        envelope(TOY, {"schema": 9, "kind": "other", "body": 1})


def test_loads_refuses_deep_nesting_on_every_python():
    """Python 3.14's `json.loads` reads 100,000 nested lists; `loads` does not."""
    with pytest.raises(RecursionError):
        documents.loads("[" * 100_000 + "]" * 100_000)
    with pytest.raises(RecursionError):
        documents.loads('{"a": ' * 300 + "1" + "}" * 300)


def test_loads_reads_nesting_up_to_its_limit():
    depth = documents.MAX_JSON_DEPTH
    assert documents.loads(b"[" * depth + b"]" * depth) is not None
    with pytest.raises(RecursionError):
        documents.loads("[" * (depth + 1) + "]" * (depth + 1))
