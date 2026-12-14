"""Local dataset ownership and portable references for uploads."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, MutableMapping
from typing import Any, cast
from uuid import uuid4

from .constants import DATASET_ALIASES_KEY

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


def resolve_dataset_reference(
    session: Mapping[Any, Any], name: str, share_id: str | None = None
) -> str | None:
    """Prefer an exact local ID, then the portable name. Old files used store keys."""
    uploads = session.get("_datasets") or {}
    if share_id:
        matches = [
            token
            for token, identifier in (session.get(DATASET_IDS_KEY) or {}).items()
            if identifier == share_id
        ]
        if matches:
            if len(matches) == 1 and matches[0] in uploads:
                return cast("str", matches[0])
            return None
    elif name in uploads:
        return name
    return dataset_key_for_display_name(session, name)


def own_dataset_names(session: Mapping[Any, Any]) -> frozenset[str]:
    """The names the list shows the session's uploads under: each one's new
    name if it was renamed, else its own (`constants.builtin_token`'s
    ``own``)."""
    aliases = session.get(DATASET_ALIASES_KEY) or {}
    return frozenset(
        str(aliases.get(token) or token) for token in session.get("_datasets") or {}
    )


def dataset_key_for_display_name(session: Mapping[Any, Any], name: str) -> str | None:
    """Look up an upload by the name shown in the picker."""
    uploads = session.get("_datasets") or {}
    aliases = session.get(DATASET_ALIASES_KEY) or {}
    matches = [token for token in uploads if aliases.get(token, token) == name]
    return cast("str", matches[0]) if len(matches) == 1 else None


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
