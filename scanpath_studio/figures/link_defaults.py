"""The settings a Share link leaves out because nobody changed them.

A link with ``defaults=N`` states only what differs from version ``N`` of the
app's default settings, and the reader fills in the rest. The versions are
kept in ``link_defaults.json`` under the names links use, so a link keeps
opening the figure it was made from after a later release changes a default.

The first version is written in full, and each later one says only what
changed. A param a version names by its former name is read as its current one
(`link_names.RENAMED_PARAMS`). A version is never edited once it is on main,
where the online app writes it into links (`tests/test_wire_golden.py` holds
the released links to what they opened); ``scripts/capture_golden.py
--link-defaults`` adds the next one.

Some defaults are left out of a complete link too, because they matter only
beside something else it names: a comparison's styles and the assumed
recording setup. The app seeds those itself, so the reader fills in only the
ones that have changed since the link was made. A setting whose default is
*nothing set* has no text on a link, so giving it a value later, or adding a
new setting that alters the figure, is not something a version can undo.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from functools import lru_cache
from importlib.resources import files
from types import MappingProxyType
from typing import Any
from urllib.parse import parse_qsl, urlencode

from ..shared.link_names import RENAMED_PARAMS, renamed
from ..shared.session_keys import (
    COMPARE_EXTRA_PARAMS,
    COMPARE_EXTRA_STYLE_PARAMS,
    COMPARE_PARAM,
    COMPARE_STYLE_PARAMS,
    PARAM_LINK_DEFAULTS,
    SETUP_PARAMS,
)

FILE_NAME = "link_defaults.json"


#: The parts of a version that map a param to its text, or ``None`` for one
#: that stopped having a default.
_PARAMS = ("settings", "implied")


@lru_cache(maxsize=1)
def versions() -> tuple[Mapping[str, Any], ...]:
    """The stored versions, oldest first, each with some of: ``settings`` (what
    Share leaves out), ``implied`` (what a complete link leaves out as well),
    ``palettes`` (name → the params that palette gives another default) and
    ``summary_fields`` (the trial summary's, in order)."""
    text = (
        files(__package__ or "scanpath_studio.figures")
        .joinpath(FILE_NAME)
        .read_text(encoding="utf-8")
    )
    return tuple(_current_names(version) for version in json.loads(text))


def _current_names(version: Mapping[str, Any]) -> dict[str, Any]:
    """A stored version with its params under the names links use now."""
    out = dict(version)
    for part in _PARAMS:
        if part in out:
            out[part] = renamed(out[part], RENAMED_PARAMS)
    if "palettes" in out:
        out["palettes"] = {
            name: renamed(params, RENAMED_PARAMS)
            for name, params in out["palettes"].items()
        }
    return out


def latest_version() -> int:
    return len(versions())


def merged(entries: tuple[Mapping[str, Any], ...]) -> dict[str, Any]:
    """``entries`` applied in order, as one version written in full."""
    full: dict[str, Any] = {"summary_fields": []}
    for part in (*_PARAMS, "palettes"):
        values: dict[str, Any] = {}
        for entry in entries:
            values.update(entry.get(part, {}))
        full[part] = {
            name: value for name, value in values.items() if value not in (None, {})
        }
    for entry in entries:
        full["summary_fields"] = entry.get("summary_fields", full["summary_fields"])
    return full


@lru_cache(maxsize=32)
def _defaults(part: str, version: int, palette: str | None) -> Mapping[str, str]:
    full = merged(versions()[:version])
    own = full["palettes"].get(palette or "", {})
    # A palette's comparison styles are implied, like the comparison's own.
    implied = part == "implied"
    return MappingProxyType(
        {
            **full[part],
            **{k: v for k, v in own.items() if (k in COMPARE_STYLE_PARAMS) is implied},
        }
    )


def defaults_at(version: int, palette: str | None = None) -> Mapping[str, str]:
    """What Share leaves out at ``version`` under ``palette``: ``{param: text}``."""
    return _defaults("settings", version, palette)


def _changed_since(version: int, params: Mapping[str, str]) -> dict[str, str]:
    """The implied defaults this link was made with that are different now,
    for what the link names: a comparison's readings, or its dataset."""
    palette = params.get("palette")
    then = _defaults("implied", version, palette)
    now = _defaults("implied", latest_version(), palette)
    extra = {
        name: COMPARE_EXTRA_PARAMS[slot]["trial"]
        for slot, names in COMPARE_EXTRA_STYLE_PARAMS.items()
        for name in names
    }
    return {
        name: text
        for name, text in then.items()
        if now.get(name) != text
        and ("source" if name in SETUP_PARAMS else COMPARE_PARAM) in params
        and (name not in extra or extra[name] in params)
    }


def summary_fields(params: Mapping[str, str]) -> list[str] | None:
    """The trial summary's default fields when the link was made, or ``None``
    for a link that names no version."""
    version = _known_version(params)
    if version is None:
        return None
    return list(merged(versions()[:version])["summary_fields"])


def link_version(params: Mapping[str, str]) -> int | None:
    """The version of the defaults a link names: ``None`` for a link that
    names none, ``0`` for one that can't be read."""
    raw = params.get(PARAM_LINK_DEFAULTS)
    if raw is None:
        return None
    text = str(raw)
    return int(text) if text.isascii() and text.isdigit() and len(text) < 6 else 0


def _known_version(params: Mapping[str, str]) -> int | None:
    """`link_version`, or the latest for one this app doesn't have."""
    version = link_version(params)
    if version is None or 0 < version <= latest_version():
        return version
    return latest_version()


def shorten(query: str) -> str:
    """``query``, a complete Share link, without the settings at their default."""
    params = dict(parse_qsl(query, keep_blank_values=True))
    version = latest_version()
    defaults = defaults_at(version, params.get("palette"))
    short = {k: v for k, v in params.items() if defaults.get(k) != v}
    return urlencode({**short, PARAM_LINK_DEFAULTS: str(version)})


def expand(params: Mapping[str, str]) -> dict[str, str]:
    """A link's params with the settings it left out filled in.

    A version this app doesn't know (a link from a newer release) or can't
    read is filled in from the latest one it has; `url_state` says so."""
    version = _known_version(params)
    if version is None:
        return dict(params)
    defaults = {
        name: text
        for name, text in defaults_at(version, params.get("palette")).items()
        # A field list has a second spelling, which states the same setting.
        if f"{name}_json" not in params
    }
    return {**defaults, **_changed_since(version, params), **params}
