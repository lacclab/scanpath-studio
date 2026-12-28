"""A small complete study for the tests: made-up readings of made-up texts.

Six readers (``p01`` to ``p06``, three *L1* and three *L2*) each read four texts,
``ferry``, ``bees`` and ``maps`` in English and ``fisherman`` in Hebrew, for
*Reading* or *Skimming*. Every trial is a passage screen, then a question
screen, with gaze sampled at 500 Hz. One reading blinks and one drifts down the
screen. The Words table brings its own reading measures. The tables are the
Parquet files in ``fixtures/made_up_study``.

In the app it is a dataset of the user's: `open_in` puts it in a session.
"""

from __future__ import annotations

import functools
from pathlib import Path
from typing import Any, NamedTuple
from unittest.mock import patch

import pandas as pd

from scanpath_studio import api
from scanpath_studio.dataio import data as data_module
from scanpath_studio.dataio import persistence

FOLDER = Path(__file__).parent / "fixtures" / "made_up_study"
#: The tables, in the order the loaders take them.
TABLES = ("words", "fixations", "raw_gaze")
#: What the app calls it, as the user's dataset (`open_in`).
NAME = "Made-up study"
SCREEN_SIZE = (1920, 1080)
PASSAGE, QUESTION = "passage", "question"
SAMPLE_INTERVAL_MS = 2
#: The reading with a blink, and how long the eyes are closed.
BLINK_READING, BLINK_MS = ("p01", "ferry"), 110
#: The reading that drifts down the screen.
DRIFT_READING = ("p05", "maps")


class Tables(NamedTuple):
    words: pd.DataFrame
    fixations: pd.DataFrame
    raw_gaze: pd.DataFrame


def path(table: str) -> str:
    """The file of one of `TABLES`."""
    return str(FOLDER / f"{table}.parquet")


def read_table(table: str) -> pd.DataFrame:
    return pd.read_parquet(path(table))


def read_tables() -> Tables:
    """The tables, as their files hold them."""
    return Tables(*(read_table(table) for table in TABLES))


def flags(*tables: str, prefix: str = "") -> list[str]:
    """The command-line flags that load ``tables``, the words and fixations by
    default: ``--words PATH``, or ``--compare-words PATH`` with a ``prefix``."""
    return [
        part
        for table in tables or TABLES[:2]
        for part in (f"--{prefix}{table.replace('_', '-')}", path(table))
    ]


def load(*, names: str = "source") -> api.ScanpathData:
    """Its words and fixations, normalized, on the screen it was made for."""
    data = api.load_scanpath_data(path("words"), path("fixations"), names=names)
    for frame in data:
        frame.attrs[api.RECORDED_SCREEN_ATTR] = SCREEN_SIZE
    return data


def load_raw_gaze(*, names: str = "source") -> pd.DataFrame:
    """Its gaze samples, normalized."""
    samples = api.load_raw_gaze(path("raw_gaze"), names=names)
    samples.attrs[api.RECORDED_SCREEN_ATTR] = SCREEN_SIZE
    return samples


@functools.cache
def _payload() -> dict[str, Any]:
    with (
        patch.object(persistence, "store_dataset") as store,
        patch.object(persistence, "persistence_enabled", return_value=True),
    ):
        api.add_dataset(
            NAME,
            path("words"),
            path("fixations"),
            raw_gaze=path("raw_gaze"),
            canvas_size=SCREEN_SIZE,
        )
    return store.call_args.args[0]


def stored() -> dict[str, Any]:
    """Its ``_datasets`` entry, as adding the files makes it: tables of its own,
    named so that no rerun hashes them."""
    entry = {
        key: value.copy() if isinstance(value, pd.DataFrame) else value
        for key, value in _payload().items()
    }
    data_module.assign_new(entry, "made-up study")
    return entry


def open_in(at: Any, *, select: bool = True) -> None:
    """Give the app session ``at`` the study as a dataset of the user's, open
    unless ``select`` is false."""
    at.session_state["_datasets"] = {NAME: stored()}
    if select:
        at.session_state["data_source_choice"] = NAME
