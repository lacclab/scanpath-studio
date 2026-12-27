"""A composite id keeps different source tuples apart.

Joining the parts with a bare ``_`` would make ``("block_A", "B")`` and
``("block", "A_B")`` the same trial, ``block_A_B``. ``data.compose_id`` escapes
a ``_`` or backslash inside a part, so the two stay distinct, while parts with
neither — almost every id — compose as a plain ``_`` join.
"""

from __future__ import annotations

import pandas as pd

from scanpath_studio import api
from scanpath_studio.dataio import metadata as md
from scanpath_studio.dataio.data import (
    compose_id,
    mapping_value_preview,
    trial_id_series,
)

TUPLES = [("block_A", "B"), ("block", "A_B")]


def _source(rows=TUPLES) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=["session", "item"])


def test_the_two_tuples_stay_distinct():
    ids = trial_id_series(_source(), ["session", "item"])
    assert ids.nunique() == 2
    assert list(ids) == ["block\\_A_B", "block_A\\_B"]


def test_parts_without_underscores_compose_as_before():
    frame = pd.DataFrame({"p": ["p1", "7.0"], "t": ["t3", "x"]})
    assert list(trial_id_series(frame, ["p", "t"])) == ["p1_t3", "7_x"]
    assert compose_id(["p1", "t3"]) == "p1_t3"


def test_repeated_rows_of_one_tuple_are_one_trial():
    ids = trial_id_series(_source([*TUPLES, TUPLES[0], TUPLES[0]]), ["session", "item"])
    assert ids.nunique() == 2


def _tables():
    rows = []
    fixations = []
    for (session, item), x in zip(TUPLES, (100, 400), strict=True):
        rows.append(
            {
                "participant_id": "r1",
                "session": session,
                "item": item,
                "word_id": 1,
                "text": "word",
                "x": x,
                "y": 100,
                "width": 50,
                "height": 20,
            }
        )
        fixations.append(
            {
                "participant_id": "r1",
                "session": session,
                "item": item,
                "word_id": 1,
                "x": x + 10,
                "y": 110,
                "duration_ms": 200,
                "timestamp_ms": 0,
            }
        )
    return pd.DataFrame(rows), pd.DataFrame(fixations)


def test_words_and_fixations_join_per_reading():
    words, fixations = _tables()
    schema = {"trial": ["session", "item"]}
    word_schema = api.propose_schema(words, "words") | schema
    fixation_schema = api.propose_schema(fixations, "fixations") | schema
    words_n, fix_n = api.load_scanpath_data(
        words, fixations, word_schema=word_schema, fixation_schema=fixation_schema
    )
    assert sorted(fix_n["trial_id"].unique()) == sorted(
        trial_id_series(_source(), ["session", "item"])
    )
    assert set(words_n["trial_id"]) == set(fix_n["trial_id"])
    for trial in fix_n["trial_id"].unique():
        boxes = words_n[words_n["trial_id"] == trial]
        assert len(boxes) == 1  # each reading keeps its own box


def test_trial_metadata_joins_the_composed_ids():
    keys = {("r1", tid) for tid in trial_id_series(_source(), ["session", "item"])}
    table = pd.DataFrame(
        {"session": ["block_A", "block"], "item": ["B", "A_B"], "level": [1, 2]}
    )
    built = md.Grain.TRIAL.build(table, ["session", "item"], keys=keys)
    assert len(built.report.matched) == 2
    assert not built.report.only_in_data


def test_the_mapping_preview_shows_the_escape():
    preview = mapping_value_preview(_source(), "trial", ["session", "item"])
    assert "block_A + B → block\\_A_B" in preview
    assert "block + A_B → block_A\\_B" in preview


def _one_reading():
    words, fixations = _tables()
    words, fixations = words.iloc[[0]], fixations.iloc[[0]]
    schema = {"trial": ["session", "item"]}
    return api.load_scanpath_data(
        words,
        fixations,
        word_schema=api.propose_schema(words, "words") | schema,
        fixation_schema=api.propose_schema(fixations, "fixations") | schema,
    )


def test_the_api_finds_a_reading_by_its_escaped_id():
    words_n, fix_n = _one_reading()
    trial = compose_id(TUPLES[0])
    fig = api.plot_scanpath(words_n, fix_n, participant="r1", trial=trial)
    assert fig is not None
    pair = ("r1", trial)
    assert api.compare_scanpaths(words_n, fix_n, pair, pair) is not None
