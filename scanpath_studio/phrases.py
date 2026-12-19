"""A named interval of words on one screen of the same passage."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

import pandas as pd

from .data import stable_id


@dataclass(frozen=True)
class Phrase:
    """Zero-based, inclusive positions in the passage's ordered words."""

    name: str
    start: int
    end: int


def selected_interval(order: pd.Index, rows: list[int]) -> tuple[int, int] | None:
    """Translate original AOI row positions into a single span in passage order."""
    positions = order.get_indexer(pd.Index(rows)).tolist()
    if not positions or -1 in positions:
        return None
    start, end = int(min(positions)), int(max(positions))
    return (start, end) if end - start + 1 == len(set(rows)) else None


def passage_key(words: pd.DataFrame, dataset: str) -> str | None:
    """Identify an ordered passage independently of the reader and coordinates.

    Require the same text, screen, word keys and spelling. A repeated string
    alone does not identify a word. Leave ambiguous inputs unmarked.
    """
    if words.empty or not {"word_id", "text"} <= set(words.columns):
        return None
    ids = words["word_id"]
    if ids.isna().any() or not ids.is_unique or not ids.is_monotonic_increasing:
        return None
    identity = [dataset]
    for col in ("text_id", "screen_id"):
        if col not in words:
            identity.append(None)
            continue
        values = words[col].unique()
        if len(values) != 1:
            return None
        identity.append(None if pd.isna(values[0]) else str(values[0]))
    keys = words.get("word_key")
    if keys is None or keys.isna().all():
        keys = stable_id(ids)
    if keys.isna().any() or not keys.is_unique:
        return None
    tokens = list(
        zip(keys.astype(str), words["text"].fillna("").astype(str), strict=True)
    )
    return hashlib.sha256(json.dumps([identity, tokens]).encode()).hexdigest()
