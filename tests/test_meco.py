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
from scanpath_studio.dataio import corpora, meco, rda

WAVE_1 = meco.MECO_RELEASES["l2_wave1"]
WAVE_2 = meco.MECO_RELEASES["l2_wave2"]

#: One text on two lines, by the y of each line's middle. A word broken at a
#: hyphen is two, with no blank between them.
LINES = {101.0: ["The", "wood-", "based"], 150.0: ["It", "was"]}


def _placed(lines: dict[float, list[str]]) -> list[tuple[float, str, int]]:
    """Each word with its line's y and the letter of the line it starts at."""
    placed = []
    for y, row in lines.items():
        first = 1
        for word in row:
            placed.append((y, word, first))
            first += len(word) + (not word.endswith("-"))
    return placed


def _report(
    lab: str,
    reader: str,
    *,
    letter: int = 15,
    lines: dict[float, list[str]] = LINES,
) -> pd.DataFrame:
    """One reader's fixations: on the second letter of every word, or its
    only one, then on the blank before the last word."""
    rows = []
    placed = list(enumerate(_placed(lines), start=1))
    for fixid, (number, (y, word, first)) in enumerate([*placed, placed[-1]], start=1):
        land = 0 if fixid > len(placed) else min(2, len(word))
        on_line = first + land - 1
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
    return _save(tmp_path, monkeypatch, WAVE_1, report, word_report)


def _save(root, monkeypatch, wave, fixations, words):
    """``root``, holding ``wave``'s two reports, read as the given frames."""
    frames = {wave.fixations: fixations, wave.words: words}
    for name in frames:
        (root / name).write_bytes(b"")
    monkeypatch.setattr(rda, "read_rda", lambda path: {"df": frames[path.name].copy()})
    return root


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
        with pytest.raises(ValueError, match="more than one spot"):
            meco.meco_raw_frames(meco_root)


class TestWave2:
    """What wave 2's reports hold and wave 1's do not."""

    @pytest.fixture
    def load(self, tmp_path, monkeypatch, word_report):
        """Load a report made of the given readers' fixations as wave 2."""

        def load(*readers: pd.DataFrame):
            report = pd.concat(readers, ignore_index=True)
            _save(tmp_path, monkeypatch, WAVE_2, report, word_report)
            return meco.meco_raw_frames(tmp_path, release="l2_wave2")

        return load

    def test_a_word_no_reader_of_a_lab_fixated_goes_between_its_neighbors(self, load):
        """Another lab's readers fixated it, which names it."""
        lines = {101.0: ["Such", "a", "tree"], 150.0: ["fell"]}
        every = _report("bp", "bp_1", lines=lines)
        all_but_one = _report("tr", "tr_1", lines=lines).query("ia != 'a'")
        words, _ = load(every, all_but_one)
        assert _boxes(words, "tr_1-3") == _boxes(words, "bp_1-3")
        assert _boxes(words, "tr_1-3")["a"][:2] == (175, 190)

    def test_a_word_that_does_not_fit_between_its_neighbors_is_refused(self, load):
        unread = _report("tr", "tr_1")
        unread = unread[unread["ia"] != "wood-"]
        with pytest.raises(ValueError, match="without a position"):
            load(_report("bp", "bp_1"), unread)

    def test_the_serbian_labs_letters_have_widths_of_their_own(self, load):
        words, _ = load(_report("se", "se_1"))
        boxes = _boxes(words, "se_1-3")
        the = 16 + 15 + 15
        wood = 19 + 15 + 15 + 15 + 9
        assert boxes["The"][:2] == (100, 100 + the)
        assert boxes["wood-"][:2] == (100 + the + 8, 100 + the + 8 + wood)
        assert boxes["based"][0] == boxes["wood-"][1]
        assert boxes["was"][0] == 100 + 8 + 8 + 8

    def test_readings_without_letters_keep_their_fixations_alone(self, load):
        beijing = _report("ch_s", "ch_s_1")
        beijing[["line", "line.let", "word.land", "ym"]] = float("nan")
        words, fixations = load(_report("bp", "bp_1"), beijing)
        assert set(words["trial"]) == {"bp_1-3"}
        assert (fixations["trial"] == "ch_s_1-3").sum() == 6
        loaded = meco.normalize_meco(words, fixations, names="source")
        figure = sps.plot_scanpath(*loaded, "ch_s_1", "ch_s_1-3")
        drawn = next(trace for trace in figure.data if trace.name == "Fixations")
        assert len(drawn.x) == 6

    def test_a_fixation_off_the_text_has_no_word(self, load):
        off = _report("bp", "bp_1")
        off.loc[5, ["line.let", "ianum", "ia", "word.land"]] = None
        _, fixations = load(off)
        assert fixations["ianum"].isna().tolist() == [False] * 5 + [True]

    def test_recordings_without_a_reader_id_are_left_out(self, load):
        pilot = _report("da", "da_1").assign(uniform_id=None)
        _, fixations = load(_report("da", "da_1"), pilot)
        assert set(fixations["trial"]) == {"da_1-3"}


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
        (tmp_path / WAVE_1.fixations).write_bytes(b"")
        assert not meco.meco_present(tmp_path)
        assert meco.meco_files(tmp_path) == [tmp_path / WAVE_1.fixations]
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
        assert not meco.meco_present(root, release="l2_wave2")
        meco.download_meco(root, release="l2_wave2")
        assert [size for _, size in fetched[2:]] == [38_399_136, 7_358_216]
        assert meco.meco_present(root, release="l2_wave2")

    def test_an_unknown_release_lists_the_ones_there_are(self, tmp_path):
        with pytest.raises(ValueError, match="l2_wave1, l2_wave2"):
            meco.load_meco(tmp_path, release="l3")

    def test_each_wave_cites_its_own_paper(self):
        first, second = (dataset.choice for dataset in meco.MECO.datasets)
        assert corpora.citation_key(first) == "meco"
        assert corpora.citation_key(second) == "meco_l2_wave2"
        assert corpora.in_text_citation([first, second]) == (
            "Kuperman et al., 2023; Kuperman et al., 2025"
        )
