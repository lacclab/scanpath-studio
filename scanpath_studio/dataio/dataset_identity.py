"""Local dataset ownership and portable references for uploads."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, MutableMapping
from typing import Any, Literal, NamedTuple, cast
from uuid import uuid4

from ..shared.constants import DATASET_ALIASES_KEY

DATASET_IDS_KEY = "_upload_dataset_ids"


def dataset_share_id(session: MutableMapping[Any, Any], token: str) -> str | None:
    """Give an upload a persistent ID. Legacy stores keep their original local key."""
    if token not in (session.get("_datasets") or {}):
        return None
    ids = session.get(DATASET_IDS_KEY) or {}
    if token not in ids:
        ids = {**ids, token: uuid4().hex}
        session[DATASET_IDS_KEY] = ids
    return cast("str", ids[token])


class UploadMatch(NamedTuple):
    token: str | None
    problem: Literal["missing", "ambiguous", "different"] | None = None


def match_upload(
    session: Mapping[Any, Any],
    name: str,
    share_id: str | None = None,
    digest: str | None = None,
) -> UploadMatch:
    """Resolve an upload, never a built-in, before applying a view.

    An exact ID belongs to this installation. A colleague's ID may be
    unfamiliar here, so try the displayed name. Files predating IDs used
    the local store key. Never let a failed content check redirect an exact
    match to a different dataset merely because it now uses the same name.
    """
    uploads = session.get("_datasets") or {}
    ids = session.get(DATASET_IDS_KEY) or {}
    aliases = session.get(DATASET_ALIASES_KEY) or {}
    candidates = [
        token for token, value in ids.items() if share_id and value == share_id
    ]
    if len(candidates) > 1:
        return UploadMatch(None, "ambiguous")
    if not candidates:
        candidates = [
            token for token in uploads if (aliases.get(token) or token) == name
        ]
        if not share_id and name in uploads and name not in candidates:
            # The legacy key and a new label point at different uploads.
            # Only a digest confirming that key can resolve the conflict.
            if candidates and digest is None:
                return UploadMatch(None, "ambiguous")
            candidates = [name]
    if not candidates or candidates[0] not in uploads:
        return UploadMatch(None, "missing")
    if digest is not None:
        from .data import share_dataset_fingerprint

        candidates = [
            token
            for token in candidates
            if share_dataset_fingerprint(uploads[token]) == digest
        ]
        if not candidates:
            return UploadMatch(None, "different")
    if len(candidates) != 1:
        return UploadMatch(None, "ambiguous")
    return UploadMatch(candidates[0])


def resolve_dataset_reference(
    session: Mapping[Any, Any], name: str, share_id: str | None = None
) -> str | None:
    """The local key of an unambiguous reference, if available."""
    return match_upload(session, name, share_id).token


def own_dataset_names(session: Mapping[Any, Any]) -> frozenset[str]:
    """The names the list shows the session's uploads under: each one's new
    name if it was renamed, else its own (`constants.builtin_token`'s
    ``own``)."""
    aliases = session.get(DATASET_ALIASES_KEY) or {}
    return frozenset(
        str(aliases.get(token) or token) for token in session.get("_datasets") or {}
    )


def unique_name(requested: str, taken: Iterable[str], *, max_chars: int) -> str:
    """A dataset name that no name in ``taken`` matches (ignoring case) and that
    fits ``max_chars``: ``requested`` cut to fit, or with the first free
    ``" (n)"`` suffix, the base shortened to make room for it.

    The one rule for naming an upload, a saved drawing and a renamed built-in;
    each caller passes the names it must not collide with.
    """
    base = requested.strip()[:max_chars].rstrip()
    used = {str(name).casefold() for name in taken}
    name, n = base, 2
    while name.casefold() in used:
        suffix = f" ({n})"
        name = base[: max(0, max_chars - len(suffix))].rstrip() + suffix
        n += 1
    return name


def forget_dataset_identity(session: MutableMapping[Any, Any], token: str) -> None:
    """Release the display name and share ID after the last owner is removed."""
    for key in (DATASET_ALIASES_KEY, DATASET_IDS_KEY):
        values = session.get(key) or {}
        if token in values:
            session[key] = {k: v for k, v in values.items() if k != token}
