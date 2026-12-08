"""JavaScript the package ships as files under ``assets/``."""

from __future__ import annotations

import functools
from importlib.resources import files


@functools.cache
def read(path: str) -> str:
    """``assets/<path>`` without its header comment, which documents the file
    and is not sent to the browser."""
    text = (files("scanpath_studio") / "assets" / path).read_text(encoding="utf-8")
    if text.startswith("/*"):
        text = text[text.index("*/") + 2 :]
    return text.strip("\n")
