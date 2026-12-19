"""MECO, the Multilingual Eye-movement Corpus (`datasets.load_meco`).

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

from scanpath_studio import citation, code_snippet, datasets
from scanpath_studio.constants import (
    MECO_RELEASE_CHOICES,
    MECO_RELEASE_LABELS,
    meco_release_for_choice,
)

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
    spec = datasets.MECO_RELEASES[RELEASE]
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

    monkeypatch.setattr(datasets, "_read_meco_rda", read)
    return tmp_path


def _box(words: pd.DataFrame, text_id: str, word: str) -> tuple[float, float]:
    row = words[(words["text_id"] == text_id) & (words["ia"] == word)].iloc[0]
    return float(row["left"]), float(row["right"])


class TestWordBoxes:
    def test_a_fixated_word_spans_its_letters_cells(self, meco_root):
        words, _ = datasets.meco_raw_frames(meco_root, release=RELEASE)
        # "cat" is letters 5-7: from the left edge of 5 to the right edge of 7.
        assert _box(words, "en-1", "cat") == pytest.approx(
            (_center(5) - CELL / 2, _center(7) + CELL / 2)
        )

    def test_a_word_no_reader_fixated_is_placed_after_the_word_before_it(
        self, meco_root
    ):
        words, _ = datasets.meco_raw_frames(meco_root, release=RELEASE)
        assert _box(words, "en-1", "on") == pytest.approx(
            (_center(13) - CELL / 2, _center(14) + CELL / 2)
        )

    def test_every_word_of_every_text_has_a_box(self, meco_root):
        words, _ = datasets.meco_raw_frames(meco_root, release=RELEASE)
        n_words = sum(len(line) for line in LINES.values())
        assert words.groupby("text_id").size().to_dict() == {
            "en-1": n_words,
            "he-1": n_words,
        }
        assert words[["left", "right", "top", "bottom"]].notna().all().all()

    def test_a_box_is_its_line_high_centred_on_the_line(self, meco_root):
        words, _ = datasets.meco_raw_frames(meco_root, release=RELEASE)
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
        words, fixations = datasets.meco_raw_frames(meco_root, release=RELEASE)
        on_letter = fixations[fixations["word.land"] >= 1].merge(
            words, on=["text_id", "ianum"], suffixes=("", "_word")
        )
        inside = (on_letter["xn"] >= on_letter["left"]) & (
            on_letter["xn"] <= on_letter["right"]
        )
        assert inside.all()


class TestReadings:
    def test_a_text_is_the_lab_and_item_numbered_from_one(self, meco_root):
        words, fixations = datasets.meco_raw_frames(meco_root, release=RELEASE)
        assert set(fixations["text_id"]) == {"en-1", "he-1"}
        assert set(words["text_id"]) == {"en-1", "he-1"}

    def test_a_trial_is_the_reader_and_the_text(self, meco_root):
        _, fixations = datasets.meco_raw_frames(meco_root, release=RELEASE)
        assert set(fixations["trial"]) == {"en_1-1", "en_2-1", "he_1-1"}

    def test_the_session_position_is_not_kept_as_a_key(self, meco_root):
        _, fixations = datasets.meco_raw_frames(meco_root, release=RELEASE)
        assert "trialid" not in fixations and "itemid" not in fixations

    def test_texts_are_numbered_alike_in_both_tables(self):
        """A lab whose first text is missing from one report still numbers
        its texts from the other's first, so words and fixations agree."""
        fixations = pd.DataFrame({"lang": ["en", "en"], "itemid": [2, 3]})
        words = pd.DataFrame({"lang": ["en", "en"], "itemid": [1, 2]})
        first = datasets._meco_first_items(fixations, words)
        assert datasets._meco_item(fixations, first).tolist() == [2, 3]
        assert datasets._meco_item(words, first).tolist() == [1, 2]

    def test_rows_saved_twice_are_kept_once(self, meco_root):
        _, fixations = datasets.meco_raw_frames(meco_root, release=RELEASE)
        per_reader = fixations.groupby("uniform_id").size()
        assert per_reader["he_1"] == per_reader["en_1"]

    def test_each_reading_is_in_time_order(self, meco_root):
        _, fixations = datasets.meco_raw_frames(meco_root, release=RELEASE)
        for _, reading in fixations.groupby("trial"):
            assert reading["fixid"].is_monotonic_increasing
            assert reading["start"].is_monotonic_increasing


class TestLoading:
    def test_the_second_load_reads_the_tables_the_first_built(
        self, meco_root, rda_reads
    ):
        first = datasets.meco_raw_frames(meco_root, release=RELEASE)
        reads = list(rda_reads)
        second = datasets.meco_raw_frames(meco_root, release=RELEASE)
        assert rda_reads == reads  # no R file read again
        for built, cached in zip(first, second):
            pd.testing.assert_frame_equal(built, cached, check_dtype=False)

    def test_a_built_table_is_one_of_the_releases_files(self, meco_root):
        datasets.meco_raw_frames(meco_root, release=RELEASE)
        names = {p.name for p in datasets.meco_files(meco_root, release=RELEASE)}
        assert datasets._meco_table_path(meco_root, RELEASE, "words").name in names
        assert datasets.MECO_RELEASES[RELEASE].fixations_file in names

    def test_a_replaced_report_builds_the_tables_again(self, meco_root, rda_reads):
        datasets.meco_raw_frames(meco_root, release=RELEASE)
        first_build = set(datasets._meco_built_tables(meco_root, RELEASE))
        report = meco_root / datasets.MECO_RELEASES[RELEASE].words_file
        report.write_bytes(b"another version")
        reads = len(rda_reads)
        datasets.meco_raw_frames(meco_root, release=RELEASE)
        assert len(rda_reads) > reads  # read from R again
        rebuilt = set(datasets._meco_built_tables(meco_root, RELEASE))
        assert len(rebuilt) == 2 and not rebuilt & first_build

    def test_a_new_app_release_builds_the_tables_again(self, meco_root, monkeypatch):
        import scanpath_studio

        before = datasets._meco_table_path(meco_root, RELEASE, "words")
        monkeypatch.setattr(scanpath_studio, "__release__", "99.0.0")
        assert datasets._meco_table_path(meco_root, RELEASE, "words") != before

    def test_labs_narrows_the_load(self, meco_root):
        words, fixations = datasets.meco_raw_frames(
            meco_root, release=RELEASE, labs=["he"]
        )
        assert set(words["lang"]) == set(fixations["lang"]) == {"he"}

    def test_an_unknown_lab_is_refused(self, meco_root):
        with pytest.raises(ValueError, match="Unknown MECO labs"):
            datasets.meco_raw_frames(meco_root, release=RELEASE, labs=["xx"])

    def test_a_missing_release_says_how_to_get_it(self, tmp_path):
        with pytest.raises(FileNotFoundError, match="download=True"):
            datasets.meco_raw_frames(tmp_path, release="l2_wave1")

    def test_an_unknown_release_is_refused(self, tmp_path):
        with pytest.raises(ValueError, match="release must be one of"):
            datasets.meco_present(tmp_path, release="l3")

    def test_load_meco_gives_frames_ready_to_plot(self, meco_root):
        words, fixations = datasets.load_meco(
            meco_root, release=RELEASE, names="canonical"
        )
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

        monkeypatch.setattr(datasets, "_fetch_to_file", fetch)
        datasets.download_meco(tmp_path, release="l2_wave2")
        datasets.download_meco(tmp_path, release="l2_wave2")
        spec = datasets.MECO_RELEASES["l2_wave2"]
        assert fetched == [
            (spec.fixations.url, spec.fixations.size),
            (spec.words.url, spec.words.size),
        ]
        assert datasets.meco_present(tmp_path, release="l2_wave2")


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
        assert datasets.meco_letter_count(word) == letters


class TestEverySurface:
    def test_each_release_is_a_dataset_of_its_own(self):
        assert set(MECO_RELEASE_CHOICES) == set(datasets.MECO_RELEASES)
        for release, choice in MECO_RELEASE_CHOICES.items():
            assert meco_release_for_choice(choice) == release

    def test_each_release_cites_its_own_paper(self):
        keys = {citation.corpus_for(c) for c in MECO_RELEASE_CHOICES.values()}
        assert keys == {f"meco_{release}" for release in MECO_RELEASE_CHOICES}
        assert keys <= set(citation.CORPORA)

    def test_the_snippet_loads_the_same_release_and_labs(self):
        source = code_snippet.SnippetSource(
            kind=code_snippet.SOURCE_MECO,
            options={"root": "data/MECO", "release": "l2_wave1", "labs": ["du"]},
        )
        python = "\n".join(code_snippet._meco_python(source))
        assert "release='l2_wave1'" in python or 'release="l2_wave1"' in python
        assert "download=True" in python
        assert code_snippet._meco_cli(source) == [
            "--meco",
            "data/MECO",
            "--meco-release",
            "l2_wave1",
            "--meco-lab",
            "du",
        ]

    def test_share_links_name_each_release_by_a_fixed_slug(self):
        """Released links carry these values; a relabelled release must keep
        answering to them."""
        from scanpath_studio import dataset_registry, view_links

        slugs = view_links.corpus_slugs(dataset_registry.public_dataset_registry())
        assert {choice: slugs[choice] for choice in MECO_RELEASE_CHOICES.values()} == {
            MECO_RELEASE_CHOICES["l1_wave1"]: "meco-l1-wave-1",
            MECO_RELEASE_CHOICES["l1_wave2"]: "meco-l1-wave-2",
            MECO_RELEASE_CHOICES["l2_wave1"]: "meco-l2-wave-1",
            MECO_RELEASE_CHOICES["l2_wave2"]: "meco-l2-wave-2",
        }

    def test_its_screen_reads_as_assumed_not_measured(self):
        """MECO declares a canvas its text fits, not a recorded monitor, so an
        overlay on it is cautioned like any assumed screen."""
        from scanpath_studio import dataset_setup
        from scanpath_studio.constants import POTEC_CHOICE
        from scanpath_studio.experimental_setup import Provenance

        for choice in MECO_RELEASE_CHOICES.values():
            assert dataset_setup.declared_screen_provenance(choice) is (
                Provenance.ASSUMED
            )
        assert dataset_setup.declared_screen_provenance(POTEC_CHOICE) is (
            Provenance.MEASURED
        )

    def test_the_download_size_is_what_the_pins_add_up_to(self):
        pins = [datasets.MECO_RELEASES[r] for r in MECO_RELEASE_LABELS]
        expected = sum(p.fixations.size + p.words.size for p in pins)
        assert datasets.meco_download_bytes(MECO_RELEASE_LABELS) == expected
        assert np.all([p.fixations.version == 1 for p in pins])
