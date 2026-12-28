"""A combined screen shows other screens of its trial again: its fixations keep
their numbers, and whatever adds screens up counts them once."""

from __future__ import annotations

import pandas as pd
import pytest

import scanpath_studio as sps
from scanpath_studio.analysis.aggregation import (
    reader_summary_table,
    trial_summary_table,
)
from scanpath_studio.dataio import data
from scanpath_studio.dataio.dataset_overview import dataset_statistics, stimuli_table
from scanpath_studio.dataio.item_annotations import own_columns
from scanpath_studio.dataio.multipart import (
    COMBINED_SCREEN,
    SCREEN_ID,
    counted_once,
)
from scanpath_studio.dataio.onestop import one_box_per_word, onestop_parts_as_screens

TRIAL = "l57_288_1_2_6_Adv"


@pytest.fixture(scope="module")
def demo() -> tuple[pd.DataFrame, pd.DataFrame]:
    words, fixations = sps.load_sample_data(names="canonical")
    return words, fixations


def _raw(rows: list[tuple[str, int, int]]) -> pd.DataFrame:
    """Fixations of one trial, as ``(screen, onset, duration)``."""
    frame = pd.DataFrame(rows, columns=["screen_id", "start", "duration"])
    return frame.assign(
        participant_id="p1",
        trial_id="t1",
        x=1.0,
        y=1.0,
        combined_screen=frame["screen_id"].eq("both"),
    )


def _order(raw: pd.DataFrame) -> list[int]:
    schema = {
        "participant": "participant_id",
        "trial": "trial_id",
        "screen_id": "screen_id",
        "x": "x",
        "y": "y",
        "duration": "duration",
        "timestamp": "start",
    }
    loaded = data._normalize_fixations(
        raw, schema, keep_columns=None, keep_source_cells=False, renormalizing=False
    )
    return loaded.frame["order_in_trial"].tolist()


def test_the_separate_screens_are_numbered_as_if_the_combined_one_were_not_there():
    raw = _raw(
        [
            ("text", 0, 90),
            ("question", 100, 90),
            ("question", 200, 90),
            ("answers", 300, 90),
            ("both", 100, 90),
            ("both", 200, 190),
            ("after", 400, 90),
        ]
    )
    assert _order(raw) == [1, 2, 3, 4, 2, 3, 5]
    assert _order(raw.iloc[::-1]) == [5, 3, 2, 4, 3, 2, 1]


def test_the_demos_qa_screen_runs_from_the_question_to_the_answers(demo):
    _, fixations = demo
    trial = fixations[fixations["trial_id"].eq(TRIAL)]
    order = trial.groupby(SCREEN_ID)["order_in_trial"]
    first, last = order.min(), order.max()
    assert first["QA"] == first["Questions"] == last["Paragraph"] + 1
    assert first["Answers"] == last["Questions"] + 1
    assert first["Feedback"] == last["Answers"] + 1
    alone = counted_once(trial)["order_in_trial"]
    assert sorted(alone) == list(range(1, len(alone) + 1))


def test_every_demo_reading_has_one_qa_screen_with_its_words_once(demo):
    words, fixations = demo
    keys = ["participant_id", "trial_id"]
    for frame in demo:
        combined = frame[frame[COMBINED_SCREEN]]
        assert set(combined[SCREEN_ID]) == {"QA"}
        assert combined.groupby(keys).ngroups == frame.groupby(keys).ngroups == 36
    assert not words.duplicated([*keys, SCREEN_ID, "word_id"]).any()
    # The box kept is the one with the measures: they add up to the fixations.
    on_words = fixations[fixations[COMBINED_SCREEN] & fixations["word_id"].notna()]
    dwell = on_words.groupby([*keys, "word_id"])["duration_ms"].sum()
    recorded = words[words[COMBINED_SCREEN]].set_index([*keys, "word_id"])[
        "total_fixation_duration_ms"
    ]
    recorded = pd.to_numeric(recorded, errors="coerce").fillna(0)
    pd.testing.assert_series_equal(
        dwell.reindex(recorded.index, fill_value=0),
        recorded,
        check_names=False,
        check_dtype=False,
    )


def test_the_qa_screen_draws_on_the_answers_image(demo):
    words, _ = demo
    placed = words.groupby(["trial_id", SCREEN_ID])[
        ["image_path", "image_x", "image_y"]
    ].first()
    pd.testing.assert_frame_equal(
        placed.xs("QA", level=SCREEN_ID), placed.xs("Answers", level=SCREEN_ID)
    )


def test_one_box_per_word_keeps_the_row_with_the_measures():
    identity = {
        "participant_id": "p1",
        "article_batch": 1,
        "article_id": 2,
        "paragraph_id": 6,
        "difficulty_level": "Adv",
        "repeated_reading_trial": False,
    }
    words = pd.DataFrame(
        [
            {**identity, "IA_ID": 1, "IA_DWELL_TIME": 210},
            {**identity, "IA_ID": 1, "IA_DWELL_TIME": 0},
            {**identity, "IA_ID": 2, "IA_DWELL_TIME": 0},
            {**identity, "repeated_reading_trial": True, "IA_ID": 1}
            | {"IA_DWELL_TIME": 90},
        ]
    )
    assert one_box_per_word(words)["IA_DWELL_TIME"].tolist() == [210, 0, 90]


@pytest.mark.parametrize(
    ("parts", "marked"),
    [
        (["Paragraph", "QA"], None),
        (["Questions", "QA"], [False, True]),
        (["Questions", "Answers", "QA"], [False, False, True]),
    ],
)
def test_qa_is_combined_only_beside_a_screen_it_repeats(parts, marked):
    frame = pd.DataFrame({"participant_id": "p", "unique_trial_id": "t", "part": parts})
    for stamped in onestop_parts_as_screens(frame, frame):
        found = stamped.get(COMBINED_SCREEN)
        assert (None if found is None else found.tolist()) == marked


def test_totals_count_a_combined_screens_rows_once(demo):
    words, fixations = demo
    apart = counted_once(fixations)
    assert len(apart) < len(fixations)
    stats = dataset_statistics(words, fixations, pd.DataFrame())
    assert stats["recordings"]["fixations"] == (len(apart), 36)
    assert stats["n_combined_screens"] == 36

    readers = reader_summary_table(words, fixations).set_index("participant_id")
    expected = apart.groupby("participant_id").size()
    assert readers["n_fixations"].to_dict() == expected.to_dict()

    trials = trial_summary_table(
        words[words["trial_id"].eq(TRIAL)], fixations[fixations["trial_id"].eq(TRIAL)]
    ).set_index(SCREEN_ID)
    assert trials.index[trials[COMBINED_SCREEN]].tolist() == ["QA"]


def test_a_text_reads_its_combined_screen_only_when_asked(demo):
    words, _ = demo
    whole = stimuli_table(words).set_index("Text ID").loc["1_2_6_Adv"]
    qa = stimuli_table(words, screen="QA").set_index("Text ID").loc["1_2_6_Adv"]
    assert "[QA]" not in whole["Text"]
    # Its two readers had the answers in different orders, so it is read twice,
    # with the question once in each.
    assert qa["Text"].count("[QA") == qa["Text"].count("According to Frith") == 2


def test_screens_are_listed_in_reading_order_when_a_reader_skipped_one():
    """Reader b was not shown the preview, so b's paragraph has the preview's
    place in a's trial; the preview is still listed before the paragraph."""
    from scanpath_studio.analysis.aggregation import text_screen_options
    from scanpath_studio.dataio.dataset_overview import text_screens
    from scanpath_studio.figures.export import screen_choices

    shown = {"a": ["title", "preview", "body", "end"], "b": ["title", "body", "end"]}
    words = pd.DataFrame(
        [
            {
                "participant_id": reader,
                "trial_id": f"{reader}_t",
                "text_id": "t",
                "screen_id": screen,
                "screen_index": place,
                "word_id": 1,
                "text": screen,
            }
            for reader, screens in reversed(shown.items())
            for place, screen in enumerate(screens, 1)
        ]
    )
    assert text_screens(words) == shown["a"]
    assert screen_choices(words) == shown["a"]
    assert text_screen_options(words, "text_id", "t") == shown["a"]
    (text,) = stimuli_table(words)["Text"]
    assert text == "[title] title [preview] preview [body] body [end] end"


def test_a_selection_of_combined_screens_alone_is_counted(demo):
    words, fixations = (frame[frame[COMBINED_SCREEN]] for frame in demo)
    assert counted_once(fixations) is fixations
    summary = reader_summary_table(words, fixations)
    assert sorted(summary["participant_id"]) == [
        "l37_273",
        "l45_135",
        "l57_288",
        "l7_183",
    ]
    empty = fixations.iloc[:0]
    assert dataset_statistics(words, fixations, empty)["n_combined_screens"] == 0


def test_every_derived_table_with_screens_marks_the_combined_ones(demo):
    words, fixations = (frame[frame["trial_id"].eq(TRIAL)] for frame in demo)
    tables = sps.analysis_tables(words, fixations)
    with_screens = [t for t in tables.values() if SCREEN_ID in t and len(t)]
    assert len(with_screens) >= 6
    for table in with_screens:
        assert table[COMBINED_SCREEN].tolist() == table[SCREEN_ID].eq("QA").tolist()


def test_choosing_an_eye_takes_repeated_row_labels(demo):
    _, fixations = demo
    trial = fixations[fixations["trial_id"].eq(TRIAL)]
    both = pd.concat([trial.assign(eye="L"), trial.assign(eye="R")])
    left = data.choose_eye(both, "L")
    assert left["order_in_trial"].tolist() == trial["order_in_trial"].tolist()


def test_the_mark_is_not_offered_as_reading_data(demo):
    words, fixations = demo
    assert COMBINED_SCREEN not in own_columns(words)
    assert COMBINED_SCREEN not in own_columns(fixations)
