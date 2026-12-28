"""Behaviour pinned before code moves between modules.

Each test states, from its input tables, what a piece of code that is about to
be moved or merged returns today, so the move can show it changed nothing:

- one reading's rows, as the app slices them (`trial_picker.extract_trial`)
  and as the API does (`caller_frames.select_trial`), across the data shapes of
  `test_shape_matrix`;
- the Data page's dataset statistics (`data_page._dataset_statistics`).
"""

from __future__ import annotations

import pandas as pd
import pytest

from scanpath_studio import api
from scanpath_studio.dataio import caller_frames
from scanpath_studio.dataio.readings import extract_trial
from scanpath_studio.ui import data_page
from tests.test_shape_matrix import SHAPES

#: Shapes with words and fixations, the tables both slices read.
_TABLE_SHAPES = [name for name in SHAPES if name != "raw gaze only"]


@pytest.fixture(scope="module", params=_TABLE_SHAPES)
def loaded(request):
    words, fixations, raw_gaze = SHAPES[request.param]().load()
    return words, fixations, raw_gaze


def _readings(words, fixations, raw_gaze) -> list[tuple[str, str]]:
    trials = api.list_trials(words, fixations, raw_gaze=raw_gaze)
    return [(str(p), str(t)) for p, t in trials.iloc[:, :2].itertuples(index=False)]


def test_the_app_and_the_api_slice_the_same_rows_of_a_reading(loaded):
    words, fixations, raw_gaze = loaded
    readings = _readings(words, fixations, raw_gaze)
    assert readings
    for participant, trial in readings:
        api_words, api_fixations, pid, tid = caller_frames.select_trial(
            words,
            fixations,
            participant,
            trial,
            raw_gaze=raw_gaze,
            positions_needed=False,
        )
        assert (pid, tid) == (participant, trial)
        assert list(extract_trial(fixations, pid, tid).index) == list(
            api_fixations.index
        )
        assert list(extract_trial(words, pid, tid).index) == list(api_words.index)


def test_a_reading_with_a_numeric_participant_id_slices_alike():
    rows = [
        {"participant_id": "7", "trial_id": "t1", "word_id": i, "x": 10.0 * i}
        for i in range(1, 4)
    ]
    frame = pd.DataFrame(rows)
    assert list(extract_trial(frame, 7, "t1").index) == [0, 1, 2]
    assert list(extract_trial(frame, "7", "t1").index) == [0, 1, 2]


def _stats_tables() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Two readers; r1 read texts a and b, r2 read a only. The fixations of
    r2's reading have no words."""
    words = pd.DataFrame(
        [
            {"participant_id": p, "trial_id": t, "text_id": t, "word_id": w}
            for p, t in (("r1", "a"), ("r1", "b"), ("r2", "a"))
            for w in range(1, 4 if t == "a" else 6)
        ]
    )
    fixations = pd.DataFrame(
        [
            {"participant_id": p, "trial_id": t, "text_id": t, "fixation_id": i}
            for p, t, n in (("r1", "a", 2), ("r1", "b", 4), ("r2", "b", 6))
            for i in range(n)
        ]
    )
    return words, fixations


def test_the_data_page_statistics_count_readings_and_rows():
    words, fixations = _stats_tables()
    stats = data_page._dataset_statistics(
        words, fixations, pd.DataFrame(), ("characterization",)
    )
    assert stats["n_participants"] == 2
    # (r1, a), (r1, b), (r2, a) from the words; (r2, b) from the fixations.
    assert stats["n_trials"] == 4
    assert stats["n_texts"] == 2
    assert stats["recordings"]["words"] == (len(words), 3)
    assert stats["recordings"]["fixations"] == (len(fixations), 3)
    assert stats["fixations_without_words"] == 1
    table = stats["stats_df"].set_index("Metric")
    assert table.loc["Trials per participant", "Mean"] == pytest.approx(2.0)
    assert table.loc["Fixations per trial", "Mean"] == pytest.approx(4.0)
    assert table.loc["Words per trial", "Mean"] == pytest.approx(11 / 3)
    assert "Gaze samples per trial" not in table.index
