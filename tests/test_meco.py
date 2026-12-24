"""MECO, the Multilingual Eye-movement Corpus (`meco.load_meco`).

MECO publishes popEye's fixation and word reports as R files, and no word
boxes. These tests hand the loader small reports laid out on a known grid
(each letter a 10 px cell, the first centred at x = 100) and check the boxes it
rebuilds, the keys it gives readings, and the quirks of the real reports it
cleans up: texts numbered from 0, rows saved twice, rows out of time order.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from scanpath_studio import corpora, dataset_registry, dataset_setup, meco, view_links
from scanpath_studio.constants import POTEC_CHOICE
from scanpath_studio.experimental_setup import Provenance

RELEASE = "l1_wave1"
CELL = 10.0
FIRST_X = 100.0
LINE_Y = {1: 200.0, 2: 250.0}
# Each line's words and the letter (popEye's line.let) each starts on. "on"
# is the word no reader fixated: only the word report knows it.
LINES = {
    1: [("The", 1), ("cat", 5), ("sat", 9), ("on", 13), ("the", 16), ("mat", 20)],
    2: [("It", 1), ("was", 4), ("fun", 8)],
}
UNFIXATED = {"on"}


def _center(letter: int) -> float:
    return FIRST_X + CELL * (letter - 1)


def _report(lab: str, readers: list[str], *, first_item: int) -> pd.DataFrame:
    """A popEye fixation report: two fixations on every letter of every word
    but the unfixated one, 4 px either side of the letter's centre, and one on
    the blank before each word."""
    rows = []
    for reader in readers:
        fixid = 0
        ianum = 0
        for line, words in LINES.items():
            for word, first in words:
                ianum += 1
                if word in UNFIXATED:
                    continue
                landings = [(first - 1, 0)] if first > 1 else []
                landings += [(first + k, k + 1) for k in range(len(word))]
                for letter, land in landings:
                    for offset in (-4.0, 4.0):
                        fixid += 1
                        x = _center(letter) + offset
                        rows.append(
                            {
                                "uniform_id": reader,
                                "lang": lab,
                                "itemid": first_item,
                                "trialid": 3,
                                "fixid": fixid,
                                "start": fixid * 250,
                                "stop": fixid * 250 + 200,
                                "dur": 200,
                                "xs": x + 1.0,
                                "ys": LINE_Y[line] + 2.0,
                                "xn": x,
                                "yn": LINE_Y[line],
                                "ym": LINE_Y[line],
                                "type": "in",
                                "line": line,
                                "line.let": letter,
                                "letternum": letter,
                                "letter": " " if land == 0 else word[land - 1],
                                "ianum": ianum,
                                "ia": word,
                                "word.land": land,
                                "sentnum": 1,
                            }
                        )
    return pd.DataFrame(rows)


def _word_report(lab: str, *, first_item: int) -> pd.DataFrame:
    words = [word for line in LINES.values() for word, _ in line]
    return pd.DataFrame(
        {
            "lang": lab,
            "itemid": first_item,
            "wordnum": range(1, len(words) + 1),
            "word": words,
        }
    )


@pytest.fixture
def rda_reads() -> list[str]:
    """The R files a test's loads read, by name, in order."""
    return []


@pytest.fixture
def meco_root(tmp_path, monkeypatch, rda_reads):
    """A folder holding one release's two reports, read as the frames above.

    The English lab numbers its text from 1; the Hebrew one, as wave 2's labs
    do, from 0, and one of its readers' rows are all saved twice."""
    spec = meco.MECO_RELEASES[RELEASE]
    fixations = pd.concat(
        [
            _report("en", ["en_1", "en_2"], first_item=1),
            _report("he", ["he_1"], first_item=0),
            _report("he", ["he_1"], first_item=0),
        ],
        ignore_index=True,
    )
    # Saved out of time order, as the real reports are.
    fixations = fixations.sample(frac=1.0, random_state=0).reset_index(drop=True)
    words = pd.concat(
        [_word_report("en", first_item=1), _word_report("he", first_item=0)],
        ignore_index=True,
    )
    reports = {spec.fixations_file: fixations, spec.words_file: words}
    for name in reports:
        (tmp_path / name).write_bytes(b"")

    def read(path: Path) -> pd.DataFrame:
        rda_reads.append(path.name)
        return reports[path.name].copy()

    monkeypatch.setattr(meco, "_read_meco_rda", read)
    return tmp_path


def _box(words: pd.DataFrame, text_id: str, word: str) -> tuple[float, float]:
    row = words[(words["text_id"] == text_id) & (words["ia"] == word)].iloc[0]
    return float(row["left"]), float(row["right"])


class TestWordBoxes:
    def test_a_fixated_word_spans_its_letters_cells(self, meco_root):
        words, _ = meco.meco_raw_frames(meco_root, release=RELEASE)
        # "cat" is letters 5-7: from the left edge of 5 to the right edge of 7.
        assert _box(words, "en-1", "cat") == pytest.approx(
            (_center(5) - CELL / 2, _center(7) + CELL / 2)
        )

    def test_a_word_no_reader_fixated_is_placed_after_the_word_before_it(
        self, meco_root
    ):
        words, _ = meco.meco_raw_frames(meco_root, release=RELEASE)
        assert _box(words, "en-1", "on") == pytest.approx(
            (_center(13) - CELL / 2, _center(14) + CELL / 2)
        )

    def test_every_word_of_every_text_has_a_box(self, meco_root):
        words, _ = meco.meco_raw_frames(meco_root, release=RELEASE)
        n_words = sum(len(line) for line in LINES.values())
        assert words.groupby("text_id").size().to_dict() == {
            "en-1": n_words,
            "he-1": n_words,
        }
        assert words[["left", "right", "top", "bottom"]].notna().all().all()

    def test_a_box_is_its_line_high_centred_on_the_line(self, meco_root):
        words, _ = meco.meco_raw_frames(meco_root, release=RELEASE)
        pitch = LINE_Y[2] - LINE_Y[1]
        for line, y in LINE_Y.items():
            on_line = words[words["line"] == line]
            assert on_line["top"].tolist() == pytest.approx(
                [y - pitch / 2] * len(on_line)
            )
            assert on_line["bottom"].tolist() == pytest.approx(
                [y + pitch / 2] * len(on_line)
            )

    def test_every_letter_fixation_lands_in_its_own_words_box(self, meco_root):
        words, fixations = meco.meco_raw_frames(meco_root, release=RELEASE)
        on_letter = fixations[fixations["word.land"] >= 1].merge(
            words, on=["text_id", "ianum"], suffixes=("", "_word")
        )
        inside = (on_letter["xn"] >= on_letter["left"]) & (
            on_letter["xn"] <= on_letter["right"]
        )
        assert inside.all()


class TestLetterGrids:
    """A lab that used a fixed-width font has one letter grid for all its lines."""

    @staticmethod
    def _edges(width: float, start: float, *, stretch: float = 0.0) -> pd.DataFrame:
        """Two lines' letter boundaries, measured up to 2 px off; ``stretch``
        widens every other word's letters, as a proportional font would."""
        at = np.arange(1.5, 60.5)
        off = np.tile([-2.0, 0.0, 2.0, 1.0, -1.0], 12)[: len(at)]
        wide = np.cumsum(np.where((at // 10) % 2 == 0, stretch, 0.0))
        lines = [
            pd.DataFrame(
                {
                    "text_id": "xx-1",
                    "line": line,
                    "at": at,
                    "x": start + width * (at - 0.5) + off + wide,
                }
            )
            for line in (1, 2)
        ]
        return pd.concat(lines, ignore_index=True)

    @pytest.mark.parametrize(("width", "start"), [(15, 100), (-16, 1820), (11, 100)])
    def test_the_grid_is_read_to_the_pixel(self, width, start):
        grids = meco._meco_letter_grids(
            self._edges(width, start), pd.Series({"xx-1": "xx"})
        )
        assert grids == {"xx": (start, width)}

    def test_letters_of_different_widths_have_no_grid(self):
        edges = self._edges(15, 100, stretch=6.0)
        assert meco._meco_letter_grids(edges, pd.Series({"xx-1": "xx"})) == {}

    def test_a_line_too_sparsely_read_to_measure_still_has_boxes(self, meco_root):
        """One fixation says which line a word is on; the grid does the rest."""
        _, fixations = meco.meco_raw_frames(meco_root, release=RELEASE)
        kept = (fixations["line"] == 1) | (
            (fixations["word.land"] == 1) & (fixations["ianum"] >= 7)
        )
        report = _word_report("en", first_item=1)
        words = meco._meco_word_boxes(
            fixations[kept & (fixations["lang"] == "en")],
            report,
            pd.Series({"en": 1}),
        )
        assert _box(words, "en-1", "fun") == pytest.approx(
            (_center(8) - CELL / 2, _center(10) + CELL / 2)
        )

    @staticmethod
    def _boxes(fixations: pd.DataFrame, items: int = 1) -> pd.DataFrame:
        """The boxes of a lab's texts, from its fixation report alone."""
        fixations = fixations.assign(
            text_id="xx-" + fixations["itemid"].astype(str), item=fixations["itemid"]
        ).reset_index(drop=True)
        report = pd.concat(
            [_word_report("xx", first_item=item) for item in range(1, items + 1)],
            ignore_index=True,
        )
        return meco._meco_word_boxes(fixations, report, pd.Series({"xx": 1}))

    def test_a_right_to_left_word_runs_left_from_its_first_letter(self):
        fixations = _report("xx", ["xx_1"], first_item=1)
        words = self._boxes(fixations.assign(xn=1000 - fixations["xn"]))
        assert _box(words, "xx-1", "cat") == pytest.approx(
            (1000 - _center(7) - CELL / 2, 1000 - _center(5) + CELL / 2)
        )

    def test_letters_of_different_widths_are_measured(self):
        """Letters 1-12 are 6 px wide and the rest 24 px: no one grid fits."""
        fixations = _report("xx", ["xx_1"], first_item=1)
        letter = fixations["line.let"]
        width = np.where(letter > 12, 24.0, 6.0)
        left = 100 + 6.0 * (letter - 1) + 18.0 * (letter - 13).clip(lower=0)
        within = (fixations["xn"] - _center(1)) / CELL - (letter - 1) + 0.5
        words = self._boxes(fixations.assign(xn=left + within * width))
        assert _box(words, "xx-1", "cat") == pytest.approx((124, 142), abs=1)
        assert _box(words, "xx-1", "the") == pytest.approx((244, 316), abs=1)

    def test_a_line_that_leaves_the_grid_is_measured(self):
        """In one text of twenty, narrow characters before letter 10 move the
        rest of the line back by 9 px; its boxes move, and only its."""
        items = 20
        fixations = pd.concat(
            [_report("xx", ["xx_1"], first_item=i) for i in range(1, items + 1)],
            ignore_index=True,
        )
        moved = (
            (fixations["itemid"] == 1)
            & (fixations["line"] == 1)
            & (fixations["line.let"] >= 10)
        )
        # Moves a measured box of the second text, but not one on the grid.
        jitter = (fixations["itemid"] == 2) & (fixations["line.let"] == 16)
        words = self._boxes(
            fixations.assign(xn=fixations["xn"] - 9 * moved + 3 * jitter),
            items,
        )
        on_grid = (_center(16) - CELL / 2, _center(18) + CELL / 2)
        assert _box(words, "xx-2", "the") == pytest.approx(on_grid)
        assert _box(words, "xx-1", "the") == pytest.approx(
            tuple(edge - 9 for edge in on_grid), abs=1
        )

    @pytest.mark.parametrize(
        ("upper", "lower", "line", "letters"),
        [(3, 1, 1, (5, 5)), (1, 3, 2, (1, 2)), (2, 2, 1, (5, 5))],
        ids=["read above", "read below", "read as often"],
    )
    def test_a_word_split_over_two_lines_is_boxed_on_one(
        self, upper, lower, line, letters
    ):
        """A text without spaces: "abcd", then "e fg" broken after its first
        letter, then "hij". The blank in the label is not a letter."""
        # (word, label, line, letter of the line, letter of the word)
        cells = [(1, "abcd", 1, k, k) for k in range(1, 5)]
        cells += [(2, "e fg", 1, 5, 1)] * upper
        cells += [(2, "e fg", 2, 1, 2)] * lower
        cells += [(3, "hij", 2, k + 2, k) for k in range(1, 4)]
        columns = ["ianum", "ia", "line", "line.let", "word.land"]
        both_sides = [
            pd.DataFrame(cells, columns=columns).assign(side=side) for side in (-4, 4)
        ]
        fixations = pd.concat(both_sides, ignore_index=True)
        y = fixations["line"].map(LINE_Y)
        fixations = fixations.assign(
            lang="xx",
            item=1,
            text_id="xx-1",
            type="in",
            ym=y,
            xn=_center(1) + CELL * (fixations["line.let"] - 1) + fixations["side"],
        )
        report = pd.DataFrame(
            {"lang": "xx", "itemid": 1, "wordnum": [1, 2, 3], "word": ["a", "b", "c"]}
        )
        words = meco._meco_word_boxes(fixations, report, pd.Series({"xx": 1}))
        assert words.set_index("ia").loc["e fg", "line"] == line
        first, last = letters
        assert _box(words, "xx-1", "e fg") == pytest.approx(
            (_center(first) - CELL / 2, _center(last) + CELL / 2)
        )


class TestReadings:
    def test_a_text_is_the_lab_and_item_numbered_from_one(self, meco_root):
        words, fixations = meco.meco_raw_frames(meco_root, release=RELEASE)
        assert set(fixations["text_id"]) == {"en-1", "he-1"}
        assert set(words["text_id"]) == {"en-1", "he-1"}

    def test_a_trial_is_the_reader_and_the_text(self, meco_root):
        _, fixations = meco.meco_raw_frames(meco_root, release=RELEASE)
        assert set(fixations["trial"]) == {"en_1-1", "en_2-1", "he_1-1"}

    def test_the_session_position_is_not_kept_as_a_key(self, meco_root):
        _, fixations = meco.meco_raw_frames(meco_root, release=RELEASE)
        assert "trialid" not in fixations and "itemid" not in fixations

    def test_texts_are_numbered_alike_in_both_tables(self):
        """A lab whose first text is missing from one report still numbers
        its texts from the other's first, so words and fixations agree."""
        fixations = pd.DataFrame({"lang": ["en", "en"], "itemid": [2, 3]})
        words = pd.DataFrame({"lang": ["en", "en"], "itemid": [1, 2]})
        first = meco._meco_first_items(fixations, words)
        assert meco._meco_item(fixations, first).tolist() == [2, 3]
        assert meco._meco_item(words, first).tolist() == [1, 2]

    def test_rows_saved_twice_are_kept_once(self, meco_root):
        _, fixations = meco.meco_raw_frames(meco_root, release=RELEASE)
        per_reader = fixations.groupby("uniform_id").size()
        assert per_reader["he_1"] == per_reader["en_1"]

    def test_each_reading_is_in_time_order(self, meco_root):
        _, fixations = meco.meco_raw_frames(meco_root, release=RELEASE)
        for _, reading in fixations.groupby("trial"):
            assert reading["fixid"].is_monotonic_increasing
            assert reading["start"].is_monotonic_increasing


class TestLoading:
    def test_the_second_load_reads_the_tables_the_first_built(
        self, meco_root, rda_reads
    ):
        first = meco.meco_raw_frames(meco_root, release=RELEASE)
        reads = list(rda_reads)
        second = meco.meco_raw_frames(meco_root, release=RELEASE)
        assert rda_reads == reads  # no R file read again
        for built, cached in zip(first, second):
            pd.testing.assert_frame_equal(built, cached, check_dtype=False)

    def test_a_built_table_is_one_of_the_releases_files(self, meco_root):
        meco.meco_raw_frames(meco_root, release=RELEASE)
        names = {p.name for p in meco.meco_files(meco_root, release=RELEASE)}
        assert meco._meco_table_path(meco_root, RELEASE, "words").name in names
        assert meco.MECO_RELEASES[RELEASE].fixations_file in names

    def test_a_replaced_report_builds_the_tables_again(self, meco_root, rda_reads):
        meco.meco_raw_frames(meco_root, release=RELEASE)
        first_build = set(meco._meco_built_tables(meco_root, RELEASE))
        report = meco_root / meco.MECO_RELEASES[RELEASE].words_file
        report.write_bytes(b"another version")
        reads = len(rda_reads)
        meco.meco_raw_frames(meco_root, release=RELEASE)
        assert len(rda_reads) > reads  # read from R again
        rebuilt = set(meco._meco_built_tables(meco_root, RELEASE))
        assert len(rebuilt) == 2 and not rebuilt & first_build

    def test_a_new_app_release_builds_the_tables_again(self, meco_root, monkeypatch):
        import scanpath_studio

        before = meco._meco_table_path(meco_root, RELEASE, "words")
        monkeypatch.setattr(scanpath_studio, "__release__", "99.0.0")
        assert meco._meco_table_path(meco_root, RELEASE, "words") != before

    def test_labs_narrows_the_load(self, meco_root):
        words, fixations = meco.meco_raw_frames(meco_root, release=RELEASE, labs=["he"])
        assert set(words["lang"]) == set(fixations["lang"]) == {"he"}

    def test_an_unknown_lab_is_refused(self, meco_root):
        with pytest.raises(ValueError, match="Unknown MECO labs"):
            meco.meco_raw_frames(meco_root, release=RELEASE, labs=["xx"])

    def test_a_missing_release_says_how_to_get_it(self, tmp_path):
        with pytest.raises(FileNotFoundError, match="download=True"):
            meco.meco_raw_frames(tmp_path, release="l2_wave1")

    def test_an_unknown_release_is_refused(self, tmp_path):
        with pytest.raises(ValueError, match="release must be one of"):
            meco.meco_present(tmp_path, release="l3")

    def test_load_meco_gives_frames_ready_to_plot(self, meco_root):
        words, fixations = meco.load_meco(meco_root, release=RELEASE, names="canonical")
        assert {"participant_id", "trial_id", "x", "y", "duration_ms"} <= set(
            fixations.columns
        )
        assert {"trial_id", "x", "y", "width", "height"} <= set(words.columns)
        assert fixations["participant_id"].nunique() == 3

    def test_the_download_fetches_both_pinned_reports_once(self, tmp_path, monkeypatch):
        fetched = []

        def fetch(url, dest, *, detail, size):
            fetched.append((url, size))
            dest.write_bytes(b"x")

        monkeypatch.setattr(meco, "fetch_to_file", fetch)
        meco.download_meco(tmp_path, release="l2_wave2")
        meco.download_meco(tmp_path, release="l2_wave2")
        spec = meco.MECO_RELEASES["l2_wave2"]
        assert fetched == [
            (spec.fixations.url, spec.fixations.size),
            (spec.words.url, spec.words.size),
        ]
        assert meco.meco_present(tmp_path, release="l2_wave2")


class TestLetters:
    @pytest.mark.parametrize(
        ("word", "letters"),
        [
            ("cat", 3),
            ("Größe", 5),
            ("שלום", 4),
            ("自然", 2),
            # Devanagari: a consonant with its marks is one letter, and so is
            # a conjunct (consonants joined by a virama).
            ("हिंदी", 2),
            ("प्रकाश", 3),
            ("विद्यालय", 4),
        ],
    )
    def test_letters_are_counted_as_popeye_counts_them(self, word, letters):
        assert meco.meco_letter_count(word) == letters


class TestTheCatalogue:
    def test_a_dataset_is_one_language_of_an_l1_wave_or_a_whole_l2_wave(self):
        labs = {
            release: [
                lab
                for dataset in meco.MECO.datasets
                if dataset.options["release"] == release
                for lab in dataset.options.get("labs", ())
            ]
            for release in meco.MECO_RELEASES
        }
        # Every lab the release holds, each in one dataset.
        assert " ".join(sorted(labs["l1_wave1"])) == (
            "du ee en fi ge gr he it ko no ru sp tr"
        )
        assert " ".join(sorted(labs["l1_wave2"])) == (
            "ba bp ch_s ch_t da en_uk ge_po ge_zu hi_iiith hi_iitk ic no ru_mo se "
            "sp_ch tr"
        )
        assert labs["l2_wave1"] == labs["l2_wave2"] == []

    def test_the_datasets_are_stored_under_names_that_never_change(self):
        """Links, settings files and annotations carry both."""
        slugs = view_links.corpus_slugs(dataset_registry.public_dataset_registry())
        found = {d.choice: slugs[d.choice] for d in meco.MECO.datasets}
        assert len(set(found.values())) == len(found) == 29
        assert {
            "MECO — Hebrew · Wave 1": "meco-hebrew-wave-1",
            "MECO — Chinese (simplified) · Wave 2": "meco-chinese-simplified-wave-2",
            "MECO — L2 English · Wave 1": "meco-l2-english-wave-1",
        }.items() <= found.items()

    def test_a_language_opens_its_own_readers_alone(self, meco_root):
        choice = "MECO — Hebrew · Wave 1"
        corpus, dataset = corpora.find_dataset(choice)
        assert corpus.present(meco_root, dataset)
        words, fixations = corpus.raw_frames(meco_root, dataset)
        assert set(words["lang"]) == set(fixations["lang"]) == {"he"}

    def test_a_dataset_cites_its_releases_paper(self):
        """Under one name, whichever of the release's languages is open."""
        assert {
            (d.options["release"], corpora.citation_key(d.choice))
            for d in meco.MECO.datasets
        } == {(release, f"meco_{release}") for release in meco.MECO_RELEASES}
        dois = {corpora.CITATIONS[f"meco_{r}"].doi for r in meco.MECO_RELEASES}
        assert len(dois) == len(meco.MECO_RELEASES)

    def test_its_screen_reads_as_assumed_not_measured(self):
        """MECO declares a canvas its text fits, not a recorded monitor, so an
        overlay on it is cautioned like any assumed screen."""
        for dataset in meco.MECO.datasets:
            assert dataset_setup.declared_screen_provenance(dataset.choice) is (
                Provenance.ASSUMED
            )
        assert dataset_setup.declared_screen_provenance(POTEC_CHOICE) is (
            Provenance.MEASURED
        )

    def test_the_download_size_is_what_the_pins_add_up_to(self):
        pins = list(meco.MECO_RELEASES.values())
        expected = sum(p.fixations.size + p.words.size for p in pins)
        assert meco.meco_download_bytes(meco.MECO_RELEASES) == expected
        assert np.all([p.fixations.version == 1 for p in pins])
