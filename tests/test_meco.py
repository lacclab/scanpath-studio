"""MECO, the Multilingual Eye-movement Corpus (`meco.load_meco`).

The release is popEye's reports as R files, with no table of word positions.
These tests hand the loader small reports laid out by hand, and check the word
boxes it reads from the letters, the measures it takes over, and the reports'
quirks it cleans up (rows saved twice, rows out of time order).
"""

from __future__ import annotations

import pandas as pd
import pytest

import scanpath_studio as sps
from scanpath_studio.dataio import meco, rda

#: One text on two lines, by the y of each line's middle, and the letter of its
#: line each word starts at. A word broken at a hyphen is two, with no blank
#: between them.
LINES = {101.0: ["The", "wood-", "based"], 150.0: ["It", "was"]}
FIRST_LETTERS = {"The": 1, "wood-": 5, "based": 10, "It": 1, "was": 4}


def _report(lab: str, reader: str, *, letter: int = 15) -> pd.DataFrame:
    """One reader's fixations: on the second letter of every word, then on the
    blank before "was"."""
    rows = []
    placed = [
        (number, y, word)
        for number, (y, word) in enumerate(
            ((y, word) for y, row in LINES.items() for word in row), start=1
        )
    ]
    for fixid, (number, y, word) in enumerate([*placed, placed[-1]], start=1):
        land = 0 if fixid > len(placed) else 2
        on_line = FIRST_LETTERS[word] + land - 1
        rows.append(
            {
                "uniform_id": reader,
                "lang": lab,
                "itemid": 3,
                "trialid": 1,
                "fixid": fixid,
                "start": fixid * 250.0,
                "dur": 200.0,
                "xs": 100.0 + letter * (on_line - 0.5),
                "ys": y + 7,
                "ym": y,
                "line": 1.0 if y == 101 else 2.0,
                "line.let": float(on_line),
                "ianum": float(number),
                "ia": word,
                "word.land": float(land),
            }
        )
    return pd.DataFrame(rows)


@pytest.fixture
def report() -> pd.DataFrame:
    """Three readers of two labs, one saved twice, out of time order."""
    readers = [
        _report("en", "en_1"),
        _report("en", "en_2"),
        _report("en", "en_2"),
        _report("du", "du_1", letter=16),
    ]
    return pd.concat(readers).sample(frac=1.0, random_state=0).reset_index(drop=True)


@pytest.fixture
def word_report() -> pd.DataFrame:
    """One reader's word report: "The" read for 200 ms, "wood-" never fixated,
    "based" skipped at first and read later, with a go-past time of 0. Its
    rows are saved twice, and MECO has none for the other readers."""
    rows = pd.DataFrame(
        {
            "uniform_id": "en_1",
            "itemid": "3",
            "wordnum": [1.0, 2.0, 3.0],
            **{name: [200.0, None, 200.0] for name in meco._MECO_MEASURES.values()},
            "nfix": [1.0, None, 1.0],
            "firstrun.skip": [0.0, 1.0, 1.0],
            "firstrun.gopast": [200.0, None, 0.0],
        }
    )
    return pd.concat([rows, rows], ignore_index=True)


@pytest.fixture
def meco_root(tmp_path, monkeypatch, report, word_report):
    """A folder holding the two reports, read as the frames above."""
    frames = {meco._MECO_FIXATIONS: report, meco._MECO_WORDS: word_report}
    for name in frames:
        (tmp_path / name).write_bytes(b"")
    monkeypatch.setattr(rda, "read_rda", lambda path: {"df": frames[path.name].copy()})
    return tmp_path


def _boxes(words: pd.DataFrame, trial: str) -> dict[str, tuple[float, ...]]:
    rows = words[words["trial"] == trial].set_index("ia")
    return {
        str(word): tuple(row)
        for word, row in rows[["left", "right", "top", "bottom"]].iterrows()
    }


class TestWordBoxes:
    def test_a_box_spans_its_words_letters_and_its_line(self, meco_root):
        words, _ = meco.meco_raw_frames(meco_root)
        assert _boxes(words, "en_1-3") == {
            "The": (100, 145, 76.5, 125.5),
            "wood-": (160, 235, 76.5, 125.5),
            "based": (235, 310, 76.5, 125.5),
            "It": (100, 130, 125.5, 174.5),
            "was": (145, 190, 125.5, 174.5),
        }

    def test_the_dutch_labs_letters_are_16_px_wide(self, meco_root):
        words, _ = meco.meco_raw_frames(meco_root)
        assert _boxes(words, "du_1-3")["based"][:2] == (100 + 9 * 16, 100 + 14 * 16)

    def test_every_fixation_on_a_letter_is_in_its_words_box(self, meco_root):
        words, fixations = meco.meco_raw_frames(meco_root)
        on_letter = fixations[fixations["word.land"] >= 1]
        placed = on_letter.merge(words, on=["trial", "ianum"])
        assert len(placed) == 3 * 5
        assert placed["xs"].between(placed["left"], placed["right"]).all()

    def test_a_report_that_places_a_word_twice_is_refused(self, meco_root, report):
        report.loc[report["ia"] == "The", "line.let"] += [0, 0, 0, 1]
        with pytest.raises(ValueError, match="more than one position"):
            meco.meco_raw_frames(meco_root)


class TestMeasures:
    def test_a_words_measures_are_the_word_reports(self, meco_root):
        words, _ = meco.load_meco(meco_root, names="canonical")
        read = words[words["trial_id"] == "en_1-3"].set_index("text")
        assert len(read) == 5
        assert read.loc["The", "total_fixation_duration_ms"] == 200
        assert read.loc["The", "n_fixations"] == 1

    def test_a_word_never_fixated_was_read_for_0_ms(self, meco_root):
        words, _ = meco.load_meco(meco_root, names="canonical")
        read = words[words["trial_id"] == "en_1-3"].set_index("text")
        skipped = read.loc["wood-"]
        assert skipped["total_fixation_duration_ms"] == skipped["n_fixations"] == 0
        assert skipped["first_pass_skip_flag"] == 1
        assert pd.isna(skipped["first_fixation_duration_ms"])

    def test_a_go_past_time_of_0_is_blank(self, meco_root):
        words, _ = meco.load_meco(meco_root, names="canonical")
        read = words[words["trial_id"] == "en_1-3"].set_index("text")
        assert read.loc["The", "regression_path_duration_ms"] == 200
        assert pd.isna(read.loc["based", "regression_path_duration_ms"])

    def test_a_reading_without_measures_has_none(self, meco_root):
        words, _ = meco.load_meco(meco_root, names="canonical")
        unread = words[words["trial_id"] == "en_2-3"]
        assert len(unread) == 5
        assert unread["total_fixation_duration_ms"].isna().all()


class TestReadings:
    def test_a_trial_is_the_reader_and_the_text(self, meco_root):
        _, fixations = meco.load_meco(meco_root, names="canonical")
        assert set(fixations["trial_id"]) == {"en_1-3", "en_2-3", "du_1-3"}
        assert set(fixations["text_id"]) == {"3"}

    def test_fixations_are_where_they_were_recorded(self, meco_root):
        _, raw = meco.meco_raw_frames(meco_root)
        _, fixations = meco.load_meco(meco_root, names="canonical")
        assert fixations["x"].tolist() == raw["xs"].tolist()
        assert fixations["y"].tolist() == raw["ys"].tolist()

    def test_the_lab_is_kept(self, meco_root):
        _, fixations = meco.load_meco(meco_root)
        assert set(fixations["lang"]) == {"en", "du"}

    def test_rows_saved_twice_are_kept_once_and_in_time_order(self, meco_root):
        _, fixations = meco.load_meco(meco_root, names="canonical")
        for _, reading in fixations.groupby("trial_id"):
            assert reading["fixation_id"].tolist() == [1, 2, 3, 4, 5, 6]
            assert reading["timestamp_ms"].is_monotonic_increasing

    def test_a_reading_draws_with_its_text(self, meco_root):
        words, fixations = meco.load_meco(meco_root)
        figure = sps.plot_scanpath(words, fixations, "du_1", "du_1-3")
        drawn = next(trace for trace in figure.data if trace.name == "Fixations")
        assert len(drawn.x) == 6
        assert "wood-" in figure.to_json()


class TestFiles:
    def test_a_missing_report_says_how_to_get_it(self, tmp_path):
        (tmp_path / meco._MECO_FIXATIONS).write_bytes(b"")
        assert not meco.meco_present(tmp_path)
        assert meco.meco_files(tmp_path) == [tmp_path / meco._MECO_FIXATIONS]
        with pytest.raises(FileNotFoundError, match="download=True"):
            meco.load_meco(tmp_path)

    def test_the_download_fetches_each_pinned_report_once(self, tmp_path, monkeypatch):
        fetched = []

        def fetch(url, dest, *, detail, size):
            fetched.append((url, size))
            dest.write_bytes(b"")

        monkeypatch.setattr(meco, "fetch_to_file", fetch)
        root = tmp_path / "MECO"
        for _ in range(2):
            meco.download_meco(root)
        assert [size for _, size in fetched] == [32_816_760, 6_352_908]
        assert meco.meco_present(root)
