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
import json
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass

#: A JSON object, as ``json.loads`` returns one.
Document = dict[str, object]
#: Turns a version-``n`` document into version ``n + 1``.
Migration = Callable[[Document], Document]


MAX_JSON_DEPTH = 256
"""Deepest nesting a file or link may hold; every real one stays far below."""


def loads(text: str | bytes, *, max_depth: int = MAX_JSON_DEPTH) -> object:
    """`json.loads`, refusing nesting deeper than *max_depth* on every Python.

    Older Pythons' reader raises `RecursionError` on deep nesting by itself;
    3.14 bounds recursion by stack size and reads far deeper. Either way this
    raises `RecursionError`, which the readers of outside files already turn
    into "nested too deeply" or "damaged", so a crafted file is refused the
    same way wherever it is opened. The depth is counted without recursing.
    """
    value = json.loads(text)
    stack: list[tuple[object, int]] = [(value, 1)]
    while stack:
        node, depth = stack.pop()
        if isinstance(node, dict):
            children = node.values()
        elif isinstance(node, list):
            children = node
        else:
            continue
        if depth > max_depth:
            raise RecursionError(f"JSON nested deeper than {max_depth} levels")
        stack.extend((child, depth + 1) for child in children)
    return value


class DocumentError(ValueError):
    """A JSON document a format does not read; ``str()`` is what the user is
    told, ``newer`` whether it is from a newer version and ``older`` whether it
    is from one older than the format still reads."""

    def __init__(
        self, message: str, *, newer: bool = False, older: bool = False
    ) -> None:
        super().__init__(message)
        self.newer = newer
        self.older = older


@dataclass(frozen=True)
class DocumentFormat:
    """One versioned JSON file.

    ``name`` is what the user calls it, ``version`` the one written now, under
    ``version_key``, and ``kind`` the value under ``"kind"`` that names the
    format, when it carries one. ``migrations`` run in order and end at
    ``version``, so the first one starts from the oldest version still read.
    A document without a version is read as ``missing``, or refused with
    ``not_this`` when that is ``None``. One with a version older than the
    oldest read is refused as older when ``older_note`` says what to do
    instead, and otherwise read like one without a version. ``newer_note`` is
    what the user is told when a document from a newer version is read
    anyway, for what this version knows of it; ``None`` refuses one.
    """

    name: str
    version: int
    not_this: str
    version_key: str = "schema"
    kind: str | None = None
    migrations: tuple[Migration, ...] = ()
    missing: int | None = None
    newer_note: str | None = None
    older_note: str | None = None

    def __post_init__(self) -> None:
        # `decode` walks the migrations from `missing`, so it must be one of
        # the versions they start from.
        oldest = self.version - len(self.migrations)
        if self.missing is not None and not oldest <= self.missing <= self.version:
            raise ValueError(
                f"{self.name}: missing={self.missing} is outside the versions "
                f"{oldest}–{self.version} its migrations read"
            )


def envelope(
    fmt: DocumentFormat, body: Mapping[str, object], *, app: str | None = None
) -> Document:
    """``body`` behind ``fmt``'s kind and current version, and the ``app`` that
    wrote it when given.

    The header is the envelope's own: a body that supplies one of its keys
    would silently replace it, writing a document that names another format
    or version, so it raises :class:`ValueError` instead."""
    header: dict[str, object] = {
        **({"kind": fmt.kind} if fmt.kind is not None else {}),
        fmt.version_key: fmt.version,
        **(
            {"app": {"name": "Scanpath Studio", "version": app}}
            if app is not None
            else {}
        ),
    }
    if clash := sorted(header.keys() & body.keys()):
        raise ValueError(
            f"{fmt.name}: the body supplies the header's {', '.join(clash)}"
        )
    return {**header, **body}


def version_of(fmt: DocumentFormat, payload: Mapping[str, object]) -> int | None:
    """The version ``payload`` names under ``fmt.version_key``, ``None`` when
    it names none.

    A whole number is a version, also when written as a float (``2.0``) or a
    string of digits (``"2"``). Raises :class:`DocumentError` with
    ``fmt.not_this`` for anything else there: a boolean, a fraction, a
    non-finite float, any other string or value.
    """
    if fmt.version_key not in payload:
        return None
    found = payload[fmt.version_key]
    if type(found) is int:
        return found
    if isinstance(found, float) and math.isfinite(found) and found.is_integer():
        return int(found)
    if isinstance(found, str) and found.isascii() and found.isdigit():
        try:
            return int(found)
        except ValueError:  # more digits than Python converts
            raise DocumentError(fmt.not_this) from None
    raise DocumentError(fmt.not_this)


def decode(
    fmt: DocumentFormat, payload: object, notes: list[str] | None = None
) -> Document:
    """``payload`` as a current ``fmt`` document, in a new dict that carries
    the current version; one from a newer version keeps its own.

    The values are deep copies when a migration runs, so a migration never
    edits the caller's payload, and the payload's own otherwise. Raises
    :class:`DocumentError` for a payload that is not a ``fmt`` document (not a
    JSON object, another ``kind``, a version that is not one (`version_of`),
    none and no ``missing``, or nesting too deep to migrate), for one from a
    newer version when ``fmt`` refuses those, and for one older than the oldest
    read when ``fmt`` has an ``older_note``. A newer one read anyway adds
    ``fmt.newer_note`` to ``notes``.
    """
    if not isinstance(payload, Mapping) or (
        fmt.kind is not None and payload.get("kind") != fmt.kind
    ):
        raise DocumentError(fmt.not_this)
    oldest = fmt.version - len(fmt.migrations)
    found = version_of(fmt, payload)
    if found is not None and found < oldest and fmt.older_note is not None:
        raise DocumentError(
            f"This {fmt.name} was saved by an older version of Scanpath Studio, "
            f"which this version can no longer read. {fmt.older_note}",
            older=True,
        )
    version = found if found is not None and found >= oldest else fmt.missing
    if version is None:
        raise DocumentError(fmt.not_this)
    if version > fmt.version:
        if fmt.newer_note is None:
            raise DocumentError(
                f"This {fmt.name} is from a newer version of Scanpath Studio "
                f"(format {version}; this one reads format {fmt.version}). "
                "Update Scanpath Studio to open it.",
                newer=True,
            )
        if notes is not None:
            notes.append(fmt.newer_note)
        return dict(payload)
    steps = fmt.migrations[version - oldest :]
    try:
        document: Document = copy.deepcopy(dict(payload)) if steps else dict(payload)
        for migrate in steps:
            document = migrate(document)
    except RecursionError:
        # `json.loads` reads deeper nesting than `copy.deepcopy` copies.
        raise DocumentError(fmt.not_this) from None
    document[fmt.version_key] = fmt.version
    return document
