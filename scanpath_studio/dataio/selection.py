"""The fixations and words picked by hand: how one is named, and how a list of
them is written on a link or a command line.

A fixation is named by its index in the trial (``26``) and a word by its id. A
name that repeats within a reading counts its occurrences, in table order: the
second fixation 26 is ``26:2``.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any, cast

from ..shared.constants import WORD_KEY
from .column_names import encode_field_list, split_field_list

if TYPE_CHECKING:
    import pandas as pd


def _id_text(value: object) -> str:
    from .item_annotations import id_text

    return id_text(value)


def fixation_names(event_keys: Iterable[str]) -> list[str]:
    """Each fixation's name, from its key in the reading
    (`chart_axes.event_keys`), which numbers every occurrence."""
    return [
        key if key.startswith(":") else key.removesuffix(":1") for key in event_keys
    ]


def names_of_words(words: pd.DataFrame) -> list[str]:
    """Each word's name, in the table's own order: its id as the data spells
    it."""
    column = WORD_KEY if WORD_KEY in words.columns else "word_id"
    if column not in words.columns:
        return [f":{row}" for row in range(1, len(words) + 1)]
    counts: dict[str, int] = {}
    names = []
    for value in words[column].tolist():
        text = _id_text(value)
        counts[text] = counts.get(text, 0) + 1
        names.append(text if counts[text] == 1 and text else f"{text}:{counts[text]}")
    return names


def picked_names(value: object) -> tuple[str, ...]:
    """A list of picked items as their names, each once, in order: numbers read
    as the ids they are (``26.0`` is ``26``), and one item as a list of one."""
    if value is None:
        return ()
    items = (
        [value]
        if isinstance(value, (str, bytes)) or not isinstance(value, Iterable)
        else value
    )
    return tuple(
        dict.fromkeys(
            name for name in map(_id_text, cast("Iterable[object]", items)) if name
        )
    )


def write_names(names: Iterable[str]) -> str:
    """``names`` as one text: separated by commas, or a JSON array when a name
    holds a comma or could be read as one."""
    names = list(names)
    text, _as_json = encode_field_list(names)
    if text.startswith("[") and split_field_list(text) == names:
        return json.dumps(names, ensure_ascii=False, separators=(",", ":"))
    return text


def read_names(text: str) -> list[str]:
    """The names in ``text``, as `write_names` writes them."""
    if text.lstrip().startswith("["):
        try:
            listed = json.loads(text)
        except (ValueError, RecursionError):
            listed = None
        if isinstance(listed, list):
            if not all(isinstance(name, str) for name in listed):
                raise ValueError(f"not a list of names: {text!r}")
            return list(picked_names(listed))
    return list(picked_names(split_field_list(text)))


def included_selection(state: Mapping[Any, Any]) -> dict[str, list[str]]:
    """The picked items that leave the app with the figure, by the figure
    option that takes them: all of them unless *Include the selection* is off."""
    from ..shared.session_keys import EXPORT_SELECTION, SELECTION_STATE_KEYS

    if not state.get(EXPORT_SELECTION, True):
        return {}
    return {
        name: list(names)
        for name, key in SELECTION_STATE_KEYS.items()
        if (names := picked_names(state.get(key)))
    }
