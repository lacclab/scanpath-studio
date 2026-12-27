"""The Texts table's word count and word-feature means, over every screen of
a text or one of them (Data Management → Tables → Texts, `api.texts_table`,
`scanpath-studio texts`)."""

from __future__ import annotations

import io

import pandas as pd
import pytest

import scanpath_studio.api as sps
from scanpath_studio import cli
from scanpath_studio.dataio.dataset_overview import stimuli_table, text_screens
from tests import made_up_study


def _words(readers: dict[str, list[str]]) -> pd.DataFrame:
    """One text, ``t1``: a passage (word ids 1-3) then a question (ids 1-2),
    as each reader in ``readers`` saw it, five words in all."""
    rows = []
    for reader, spelled in readers.items():
        screens = [("passage", 1, spelled[:3]), ("question", 2, spelled[3:])]
        for screen, index, words in screens:
            for word_id, word in enumerate(words, start=1):
                rows.append(
                    {
                        "participant_id": reader,
                        "trial_id": "t1",
                        "text_id": "t1",
                        "screen_id": screen,
                        "screen_index": index,
                        "line_idx": 0,
                        "word_id": word_id,
                        "text": word,
                        "gpt2_surprisal": float(len(word)),
                    }
                )
    return pd.DataFrame(rows)


SEEN = ["A", "big", "cat.", "Why", "42?"]


def test_the_means_average_the_words_counted():
    """Word length counts letters only: "cat." has 3, and "42?" has none, so
    it counts as a word but has no length to average."""
    table = stimuli_table(_words({"p1": SEEN, "p2": SEEN}))
    row = table.iloc[0]
    assert row["# Words"] == 5
    assert row["Mean word length (letters)"] == pytest.approx((1 + 3 + 3 + 3) / 4)
    # A feature the words bring is averaged as given.
    assert row["Mean GPT-2 surprisal"] == pytest.approx((1 + 3 + 4 + 3 + 3) / 5)
    assert list(table.columns) == [
        "Text ID",
        "# Screens",
        "# Words",
        "Mean GPT-2 surprisal",
        "Mean word length (letters)",
        "Text",
    ]


def test_one_screen_is_counted_and_averaged_alone():
    words = _words({"p1": SEEN})
    assert text_screens(words) == ["passage", "question"]
    passage = stimuli_table(words, screen="passage").iloc[0]
    assert passage["# Words"] == 3
    assert passage["Mean word length (letters)"] == pytest.approx(7 / 3)
    assert passage["Text"] == "A big cat."
    question = stimuli_table(words, screen="question").iloc[0]
    assert question["# Words"] == 2
    assert question["Mean word length (letters)"] == 3


def test_the_means_are_of_the_text_as_most_readers_saw_it():
    """A reader who saw "huge" in place of "big" doesn't move the mean."""
    huge = ["A", "huge", "cat.", "Why", "42?"]
    table = stimuli_table(_words({"p1": SEEN, "p2": SEEN, "p3": huge}))
    assert table.iloc[0]["Mean word length (letters)"] == pytest.approx(10 / 4)


def test_a_screen_on_words_without_screens_is_refused():
    words = _words({"p1": SEEN}).drop(columns=["screen_id", "screen_index"])
    assert text_screens(words) == []
    with pytest.raises(ValueError, match="no screens"):
        stimuli_table(words, screen="passage")


def test_the_made_up_study_s_passages(capsys):
    """The passages alone, without their questions: 33 to 51 words."""
    words, fixations = made_up_study.load()
    table = sps.texts_table(words, fixations, screen="passage")
    counts = dict(zip(table["Text ID"], table["# Words"], strict=True))
    assert counts == {"fisherman": 33, "maps": 46, "bees": 48, "ferry": 51}
    assert table["# Participants"].eq(6).all()
    assert table["Mean word length (letters)"].between(3, 6).all()
    cli.main(["texts", *made_up_study.flags(), "--screen", "passage"])
    printed = pd.read_csv(io.StringIO(capsys.readouterr().out))
    pd.testing.assert_frame_equal(printed, table, check_dtype=False)


def test_the_cli_refuses_fixations_beside_a_bundled_dataset():
    with pytest.raises(SystemExit, match="bundled"):
        cli.main(["texts", "--sample", "--fixations", "f.csv"])


@pytest.mark.timeout(400)
def test_the_texts_table_counts_the_screen_picked():
    from scanpath_studio.shared.constants import DATA_INSPECTION_KEY
    from scanpath_studio.ui.data_page import TEXTS_SCREEN_KEY
    from tests.conftest import APP_SCRIPT, pin_data_view

    at = pytest.importorskip("streamlit.testing.v1").AppTest.from_file(
        APP_SCRIPT, default_timeout=240
    )
    made_up_study.open_in(at)
    at.run()
    pin_data_view(at)
    at.session_state[DATA_INSPECTION_KEY] = "Tables"
    at.run()
    assert not at.exception, [e.value for e in at.exception]

    def texts() -> pd.DataFrame:
        return next(
            frame.value
            for frame in at.dataframe
            if "Mean word length (letters)" in frame.value.columns
        )

    assert texts()["# Words"].tolist() == [67, 67, 62, 43]
    at.selectbox(key=TEXTS_SCREEN_KEY).set_value("passage").run()
    assert texts()["# Words"].tolist() == [51, 48, 46, 33]
    assert "# Screens" not in texts().columns


def test_a_feature_that_differs_by_reader_leaves_the_words_alone():
    """Words without ids are told apart by place and spelling: a value beside
    them that differs by reader doesn't make each reader's words a new copy."""
    words = _words({"p1": SEEN, "p2": SEEN}).drop(columns=["word_id"])
    words["gpt2_surprisal"] = [*range(5), *(n + 0.5 for n in range(5))]
    row = stimuli_table(words).iloc[0]
    assert row["# Words"] == 5
    assert row["Text"].count("cat.") == 1


def test_a_screen_the_words_lack_is_refused_with_the_screens_named():
    with pytest.raises(ValueError, match="passage, question"):
        stimuli_table(_words({"p1": SEEN}), screen="pasage")
    with pytest.raises(SystemExit, match="passage"):
        cli.main(["texts", *made_up_study.flags(), "--screen", "pasage"])


def test_the_cli_refuses_a_derive_beside_a_bundled_dataset():
    with pytest.raises(SystemExit, match="no files of your own"):
        cli.main(["texts", "--sample", "--derive", "(?P<x>a)"])
