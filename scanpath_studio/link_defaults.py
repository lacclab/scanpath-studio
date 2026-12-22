"""The settings a Share link leaves out because nobody changed them.

A link with ``defaults=N`` states only what differs from version ``N`` of the
app's default settings, and the reader fills in the rest. The versions are
kept in ``link_defaults.json`` under the names links use, so a link keeps
opening the figure it was made from after a later release changes a default.

The first version is written in full, and each later one says only what
changed. A version is never edited once it is on main, where the online app
writes it into links (`tests/test_wire_golden.py` holds the released links to
what they opened); ``scripts/capture_golden.py --link-defaults`` adds the next one.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from functools import lru_cache
from importlib.resources import files
from types import MappingProxyType
from typing import Any
from urllib.parse import parse_qsl, urlencode

from .session_keys import PARAM_LINK_DEFAULTS

FILE_NAME = "link_defaults.json"


@lru_cache(maxsize=1)
def versions() -> tuple[Mapping[str, Any], ...]:
    """The stored versions, oldest first: ``settings`` (param → text, or
    ``None`` for one that stopped having a default) and ``palettes`` (name →
    the params that palette gives another default)."""
    text = files("scanpath_studio").joinpath(FILE_NAME).read_text(encoding="utf-8")
    return tuple(json.loads(text))


def latest_version() -> int:
    return len(versions())


def merged(entries: tuple[Mapping[str, Any], ...]) -> dict[str, dict[str, Any]]:
    """``entries`` applied in order, as one version written in full."""
    settings: dict[str, str] = {}
    palettes: dict[str, dict[str, str]] = {}
    for entry in entries:
        settings.update(entry.get("settings", {}))
        palettes.update(entry.get("palettes", {}))
    return {
        "settings": {name: text for name, text in settings.items() if text is not None},
        "palettes": palettes,
    }


@lru_cache(maxsize=32)
def defaults_at(version: int, palette: str | None = None) -> Mapping[str, str]:
    """Version ``version``'s defaults under ``palette``, as ``{param: text}``."""
    full = merged(versions()[:version])
    return MappingProxyType(
        {**full["settings"], **full["palettes"].get(palette or "", {})}
    )


def link_version(params: Mapping[str, str]) -> int | None:
    """The version of the defaults a link names: ``None`` for a link that
    names none, ``0`` for one that can't be read."""
    raw = params.get(PARAM_LINK_DEFAULTS)
    if raw is None:
        return None
    text = str(raw)
    return int(text) if text.isascii() and text.isdigit() and len(text) < 6 else 0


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
    version = link_version(params)
    if version is None:
        return dict(params)
    if not 0 < version <= latest_version():
        version = latest_version()
    defaults = {
        name: text
        for name, text in defaults_at(version, params.get("palette")).items()
        # A field list has a second spelling, which states the same setting.
        if f"{name}_json" not in params
    }
    return {**defaults, **params}
