"""The versioned JSON files Scanpath Studio writes and reads back.

Each one a user holds — the settings file, the designs file, a draft, an
analysis recipe, a cohort snapshot, the recovery cache's manifest, an EyeLink
study folder's manifest — is described once by a :class:`DocumentFormat`.
:func:`envelope` stamps what its writer puts first, and :func:`decode` reads it
back: it checks the envelope, refuses what this version cannot read, walks an
older document forward one version at a time, and returns the current shape.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Mapping
from dataclasses import dataclass

#: A JSON object, as ``json.loads`` returns one.
Document = dict[str, object]
#: Turns a version-``n`` document into version ``n + 1``.
Migration = Callable[[Document], Document]


class DocumentError(ValueError):
    """A JSON document a format does not read; ``str()`` is what the user is told."""


@dataclass(frozen=True)
class DocumentFormat:
    """One versioned JSON file.

    ``name`` is what the user calls it, ``version`` the one written now, under
    ``version_key``, and ``kind`` the value under ``"kind"`` that names the
    format, when it carries one. ``migrations`` run in order and end at
    ``version``, so the first one starts from the oldest version still read.
    A document with no usable version is read as ``missing``, or refused with
    ``not_this`` when that is ``None``. ``newer_note`` is what the user is told
    when a document from a newer version is read anyway, for what this version
    knows of it; ``None`` refuses one.
    """

    name: str
    version: int
    not_this: str
    version_key: str = "schema"
    kind: str | None = None
    migrations: tuple[Migration, ...] = ()
    missing: int | None = None
    newer_note: str | None = None


def envelope(
    fmt: DocumentFormat, body: Mapping[str, object], *, app: str | None = None
) -> Document:
    """``body`` behind ``fmt``'s kind and current version, and the ``app`` that
    wrote it when given."""
    return {
        **({"kind": fmt.kind} if fmt.kind is not None else {}),
        fmt.version_key: fmt.version,
        **(
            {"app": {"name": "Scanpath Studio", "version": app}}
            if app is not None
            else {}
        ),
        **body,
    }


def decode(
    fmt: DocumentFormat, payload: object, notes: list[str] | None = None
) -> Document:
    """``payload`` as a current ``fmt`` document, in a copy that carries the
    current version; one from a newer version keeps its own.

    Raises :class:`DocumentError` for a payload that is not a ``fmt`` document
    (not a JSON object, another ``kind``, no usable version and no ``missing``)
    and for one from a newer version when ``fmt`` refuses those. A newer one
    read anyway adds ``fmt.newer_note`` to ``notes``. A usable version is a
    whole number, not a boolean, from the oldest one read up.
    """
    if not isinstance(payload, Mapping) or (
        fmt.kind is not None and payload.get("kind") != fmt.kind
    ):
        raise DocumentError(fmt.not_this)
    oldest = fmt.version - len(fmt.migrations)
    found = payload.get(fmt.version_key)
    version = found if type(found) is int and found >= oldest else fmt.missing
    if version is None:
        raise DocumentError(fmt.not_this)
    document: Document = copy.deepcopy(dict(payload))
    if version > fmt.version:
        if fmt.newer_note is None:
            raise DocumentError(
                f"This {fmt.name} is from a newer version of Scanpath Studio "
                f"(format {version}; this one reads format {fmt.version}). "
                "Update Scanpath Studio to open it."
            )
        if notes is not None:
            notes.append(fmt.newer_note)
        return document
    for migrate in fmt.migrations[version - oldest :]:
        document = migrate(document)
    document[fmt.version_key] = fmt.version
    return document
