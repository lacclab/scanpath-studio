"""The Data page's summaries of a loaded dataset: the Statistics counts and
spreads, and the Participants, Trials and Texts tables built from the
recordings when no table of their own is attached.

The golden file is a change detector: it freezes every summary for six
datasets (the synthetic trial, a multipart dataset with gaze-only trials,
a made-up study of six readers, readers who saw different versions of a text, screens
named by their kind under a text's own unique id, and words without ids),
so a change to how any of them is counted or laid out shows up as a diff. After an
intended change, regenerate it with
``uv run python tests/test_dataset_overview_golden.py`` and review the diff.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pandas as pd
import pytest

from scanpath_studio.dataio import dataset_overview, metadata
from scanpath_studio.dataio.data import (
    frame_fingerprint,
    normalize,
    propose_fixation_schema,
    propose_word_schema,
)
from scanpath_studio.dataio.data_fields import TableKind
from scanpath_studio.dataio.synthetic import (
    load_synthetic_data,
    make_multipart_synthetic_data,
)
from scanpath_studio.ui import data_page
from tests import made_up_study

GOLDEN = Path(__file__).parent / "fixtures" / "dataset_overview.json"

Frames = tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]


def _synthetic() -> Frames:
    words, fixations = load_synthetic_data()
    return words, fixations, pd.DataFrame()


def _multipart_with_gaze_only_trials() -> Frames:
    words, fixations = make_multipart_synthetic_data()
    gaze = pd.concat([fixations, fixations.assign(trial_id="samples-only")])
    return words, fixations, gaze


def _made_up_study() -> Frames:
    words_raw, fixations_raw = made_up_study.read_tables()[:2]
    words = normalize(
        TableKind.WORDS, words_raw, propose_word_schema(words_raw), keep_columns=None
    ).frame
    fixations = normalize(
        TableKind.FIXATIONS,
        fixations_raw,
        propose_fixation_schema(fixations_raw),
        keep_columns=None,
    ).frame
    return words, fixations, made_up_study.read_table("raw_gaze")


def _reader_versions() -> Frames:
    """Three readers of one text: p3 saw other answers and a word without an
    id, and p1 read it twice, the second time as p3 did."""

    def reading(participant: str, trial: str, texts: list[object]) -> pd.DataFrame:
        return pd.DataFrame(
            {
                "participant_id": participant,
                "trial_id": trial,
                "text_id": "a",
                "word_id": [1, 2, 3, None],
                "line_idx": [0, 0, 1, 1],
                "x": [0.0, 40.0, 0.0, 40.0],
                "y": [0.0, 0.0, 30.0, 30.0],
                "text": texts,
            }
        )

    plain = ["The", "cat", "sat", None]
    other = ["The", "dog", "sat", "down"]
    words = pd.concat(
        [
            reading("p1", "t1", plain),
            reading("p2", "t1", plain),
            reading("p3", "t1", other),
            reading("p1", "t2", other),
        ],
        ignore_index=True,
    )
    fixations = words.dropna(subset=["text"])[
        ["participant_id", "trial_id", "text_id", "word_id"]
    ].reset_index(drop=True)
    return words, fixations, pd.DataFrame()


def _screens_with_their_own_ids() -> Frames:
    """Two readers of a two-screen text whose unique id differs from its text
    id: the question screen is named by its kind, and the readers saw
    different answers on it but the same passage."""

    def reading(participant: str, answer: str) -> pd.DataFrame:
        return pd.DataFrame(
            {
                "participant_id": participant,
                "trial_id": "t1",
                "text_id": "a",
                "unique_text_id": "a-1",
                "screen_id": ["s1", "s1", "s2", "s2"],
                "screen_index": [0, 0, 1, 1],
                "screen_kind": ["passage", "passage", "question", "question"],
                "word_id": [1, 2, 1, 2],
                "line_idx": [0, 0, 0, 0],
                "text": ["Hello", "world", "Pick", answer],
            }
        )

    words = pd.concat([reading("p1", "yes"), reading("p2", "no")], ignore_index=True)
    fixations = words[["participant_id", "trial_id", "text_id"]].copy()
    return words, fixations, pd.DataFrame()


def _words_without_ids() -> Frames:
    """A Words table with no word ids: its rows are told apart by their text
    and place alone."""
    words = pd.DataFrame(
        {
            "participant_id": ["p1"] * 3 + ["p2"] * 3,
            "trial_id": "t1",
            "text_id": "a",
            "line_idx": [0, 0, 1] * 2,
            "x": [0.0, 40.0, 0.0] * 2,
            "y": [0.0, 0.0, 30.0] * 2,
            "text": ["One", "two", "three"] * 2,
        }
    )
    fixations = words[["participant_id", "trial_id", "text_id"]].copy()
    return words, fixations, pd.DataFrame()


DATASETS: dict[str, Callable[[], Frames]] = {
    "synthetic": _synthetic,
    "multipart with gaze-only trials": _multipart_with_gaze_only_trials,
    "made-up study": _made_up_study,
    "reader versions": _reader_versions,
    "screens with their own ids": _screens_with_their_own_ids,
    "words without ids": _words_without_ids,
}


def _table(frame: pd.DataFrame) -> dict[str, object]:
    return {
        "dtypes": {str(c): str(t) for c, t in frame.dtypes.items()},
        **json.loads(frame.to_json(orient="split", index=False, default_handler=str)),
    }


def _summaries(name: str) -> dict[str, object]:
    words, fixations, raw_gaze = DATASETS[name]()
    key = tuple(frame_fingerprint(f) for f in (words, fixations, raw_gaze))
    stats = data_page._dataset_statistics(words, fixations, raw_gaze, ("golden", *key))
    gaze = None if raw_gaze.empty else raw_gaze
    return {
        "statistics": {
            **{k: v for k, v in stats.items() if k not in ("parts", "stats_df")},
            "recordings": {k: list(v) for k, v in stats["recordings"].items()},
            "parts": _table(stats["parts"]),
            "stats_df": _table(stats["stats_df"]),
        },
        "stimuli": _table(
            data_page._build_stimuli_table_cached(words, cache_key=("golden", *key))
        ),
        **{
            f"ids: {kind}": _table(
                data_page._ids_from_data(
                    kind,
                    words,
                    fixations,
                    _raw_gaze=gaze,
                    cache_key=("golden", kind, *key),
                )
            )
            for kind in ("participant", "trial", "text")
        },
    }


def _snapshot() -> dict[str, object]:
    return {name: _summaries(name) for name in DATASETS}


@pytest.mark.parametrize("name", list(DATASETS))
def test_the_data_page_summaries_match_the_golden_file(name):
    golden = json.loads(GOLDEN.read_text("utf-8"))
    current = json.loads(json.dumps(_summaries(name), sort_keys=True))
    assert current == golden[name]


@pytest.mark.parametrize("name", list(DATASETS))
def test_the_module_gives_what_the_cached_tables_show(name):
    """Without Streamlit, `dataset_overview` builds the same summaries."""
    words, fixations, raw_gaze = DATASETS[name]()
    gaze = None if raw_gaze.empty else raw_gaze
    tables = dataset_overview.Recordings(words, fixations, gaze)
    readings = metadata.recording_keys(fixations, words, gaze)
    shown = _summaries(name)
    stats = dataset_overview.dataset_statistics(words, fixations, raw_gaze)
    assert stats["n_trials"] == shown["statistics"]["n_trials"]
    assert _table(stats["stats_df"]) == shown["statistics"]["stats_df"]
    assert _table(dataset_overview.stimuli_table(words)) == shown["stimuli"]
    for kind in ("participant", "trial", "text"):
        table = dataset_overview.ids_from_data(kind, tables, readings)
        assert _table(table) == shown[f"ids: {kind}"]


if __name__ == "__main__":
    GOLDEN.write_text(
        json.dumps(_snapshot(), indent=1, ensure_ascii=False, sort_keys=True) + "\n",
        "utf-8",
    )
