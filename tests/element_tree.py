"""An AppTest run's rendered element tree as text, for diffing two checkouts.

A test that drives a view through its cases can write each case's tree when
``SCANPATH_SNAPSHOT`` names a folder; the folders two checkouts write diff to
nothing when a change only moves code. Run both with the same
``PYTHONHASHSEED``: which of two settings changed in one run an Undo names
follows set order. And run them in one process (``-p no:xdist``), in the same
order: whether a chart's HTML carries Plotly's whole template depends on what
the process drew before it.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

#: A widget id is ``$$ID-<hash of its arguments>-<key>``, a model widget's key
#: carries a hash of its vocabulary and a run counter, some component keys end
#: in Python's (salted) hash of their items, and a download, a deferred file and
#: a session marker carry a random or content hash; these vary between
#: processes and with how many runs a case took, not with the code.
_WIDGET_ID = re.compile(r"\$\$ID-[0-9a-f]+-")
_KEY_SUFFIX = re.compile(r"_-?[0-9a-f]{10,16}_(?:mount_)?\d+")
_HASH_SUFFIX = re.compile(r"_(?:choice_)?-?(?:\d{12,}|[0-9a-f]{10,16})\b")
_HEX_ID = re.compile(r"\b[0-9a-f]{32}\b")
#: The page names the commit it was built from.
_COMMIT = re.compile(r"(--sps-commit: \\\")[0-9a-f]+")
#: A styled table's CSS ids carry the Styler's random uuid.
_STYLER_UUID = re.compile(r"(T_|\"uuid\": \")[0-9a-f]{5}(?![0-9a-f])")


def nodes(node) -> list:
    """``node`` and everything under it, in the order they are drawn."""
    out = [node]
    for child in getattr(node, "children", {}).values():
        out.extend(nodes(child))
    return out


def snapshot(at) -> str:
    """One line per element: its type and its message, ids made stable."""
    from google.protobuf import json_format

    lines = []
    for node in nodes(at._tree)[1:]:
        proto = getattr(node, "proto", None)
        fields = json_format.MessageToDict(proto) if proto is not None else {}
        line = f"{type(node).__name__} {json.dumps(fields, sort_keys=True)}"
        line = _HEX_ID.sub("#", _WIDGET_ID.sub("", line))
        line = _COMMIT.sub(r"\1#", _HASH_SUFFIX.sub("_#", line))
        line = _STYLER_UUID.sub(r"\1#", line)
        lines.append(_KEY_SUFFIX.sub("_#", line))
    return "\n".join(lines) + "\n"


def write_snapshot(name: str, text: str) -> None:
    """Write ``text`` as ``<name>.txt`` under ``SCANPATH_SNAPSHOT``, if set."""
    if folder := os.environ.get("SCANPATH_SNAPSHOT"):
        Path(folder).mkdir(parents=True, exist_ok=True)
        (Path(folder) / f"{name}.txt").write_text(text)
