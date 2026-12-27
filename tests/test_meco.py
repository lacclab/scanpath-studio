"""MECO, the Multilingual Eye-movement Corpus (`meco.load_meco`).

MECO publishes popEye's fixation report as an R file, and no word positions.
These tests hand the loader small reports and check the keys it gives readings,
the quirks of the real reports it cleans up (texts numbered from 0, rows saved
twice, rows out of time order), and that it adds nothing the release lacks.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

import scanpath_studio as sps
from scanpath_studio import cli
from scanpath_studio.api import RECORDED_SCREEN_ATTR
from scanpath_studio.dataio import corpora, meco
from scanpath_studio.dataio.experimental_setup import Provenance
from scanpath_studio.figures import code_snippet, view_links
from scanpath_studio.ui import dataset_registry, dataset_setup

RELEASE = "l1_wave1"
LINES = {1: ["The", "cat", "sat"], 2: ["It", "was", "fun"]}


def _report(lab: str, readers: list[str], *, first_item: int) -> pd.DataFrame:
    """A popEye fixation report: one fixation on every word."""
    words = [(line, word) for line, row in LINES.items() for word in row]
    rows = [
        {
            "uniform_id": reader,
            "lang": lab,
            "itemid": first_item,
            "trialid": 3,
            "fixid": n,
            "start": n * 250,
            "stop": n * 250 + 200,
            "dur": 200,
            "xs": 100.0 + 40 * n,
            "ys": 200.0 + 50 * line,
            "xn": 101.0 + 40 * n,
            "yn": 198.0 + 50 * line,
            "line": line,
            "ianum": n,
            "ia": word,
        }
        for reader in readers
        for n, (line, word) in enumerate(words, start=1)
    ]
    return pd.DataFrame(rows)


@pytest.fixture
def rda_reads() -> list[str]:
    """The R files a test's loads read, by name, in order."""
    return []


@pytest.fixture
def meco_root(tmp_path, monkeypatch, rda_reads):
    """A folder holding one release's report, read as the frame above.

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
    (tmp_path / spec.fixations_file).write_bytes(b"")

    def read(path: Path) -> pd.DataFrame:
        rda_reads.append(path.name)
        return fixations.copy()

    monkeypatch.setattr(meco, "_read_meco_rda", read)
    return tmp_path


class TestOnlyWhatIsPublished:
    def test_no_word_box_is_made_up(self, meco_root):
        words, _ = meco.load_meco(meco_root, release=RELEASE)
        assert words.empty

    def test_fixations_are_where_they_were_recorded(self, meco_root):
        """``xs``/``ys``, not popEye's corrected ``xn``/``yn``."""
        _, raw = meco.meco_raw_frames(meco_root, release=RELEASE)
        _, fixations = meco.load_meco(meco_root, release=RELEASE, names="canonical")
        assert fixations["x"].tolist() == raw["xs"].tolist()
        assert fixations["y"].tolist() == raw["ys"].tolist()

    def test_popeyes_word_line_and_corrected_position_are_kept(self, meco_root):
        _, fixations = meco.load_meco(meco_root, release=RELEASE, names="canonical")
        reading = fixations[fixations["trial_id"] == "en_1-1"]
        assert reading["ia"].tolist() == [w for row in LINES.values() for w in row]
        assert {"line", "xn", "yn"} <= set(reading.columns)

    def test_a_reading_draws_without_a_words_table(self, meco_root):
        words, fixations = meco.load_meco(meco_root, release=RELEASE)
        figure = sps.plot_scanpath(words, fixations, "en_1", "en_1-1")
        drawn = next(trace for trace in figure.data if trace.name == "Fixations")
        assert len(drawn.x) == sum(map(len, LINES.values()))


class TestScreens:
    """The monitor each lab's paper gives, where its readings can be drawn on it."""

    @staticmethod
    def _declared(choice: str) -> tuple[tuple[int, int], Provenance]:
        spec = dataset_registry.public_dataset_registry()[choice]
        return spec["monitor"], dataset_setup.declared_screen_provenance(choice)

    @pytest.mark.parametrize(
        ("name", "screen"),
        [
            ("Hebrew · Wave 1", (1920, 1080)),
            ("Russian · Wave 1", (1600, 1024)),
            ("Chinese (simplified) · Wave 2", (1024, 768)),
            ("Serbian · Wave 2", (1280, 1024)),
        ],
    )
    def test_a_published_monitor_reads_as_measured(self, name, screen):
        assert self._declared(f"MECO — {name}") == (screen, Provenance.MEASURED)

    @pytest.mark.parametrize(
        "name",
        [
            "German · Wave 2",  # two labs, two monitors
            "Basque · Wave 2",  # its published monitor is narrower than its text
            "L2 English · Wave 1",
            "L2 English · Wave 2",
        ],
    )
    def test_where_no_one_monitor_is_theirs_it_reads_as_assumed(self, name):
        assert self._declared(f"MECO — {name}") == (
            meco.MECO_CANVAS,
            Provenance.ASSUMED,
        )
        spec = dataset_registry.public_dataset_registry()[f"MECO — {name}"]
        assert "1920 × 1080" in spec["reading_note"]

    @pytest.mark.parametrize(
        ("release", "labs", "screen"),
        [
            ("l1_wave1", ["ru"], (1600, 1024)),
            ("l1_wave1", ["ru", "en"], (1920, 1080)),
            ("l1_wave1", None, (1920, 1080)),
            ("l1_wave2", ["ge_zu"], (1280, 1024)),
            ("l1_wave2", ["ge_po", "ge_zu"], (1920, 1080)),
            ("l2_wave1", ["ru"], (1600, 1024)),
            # Published narrower than its recorded text.
            ("l2_wave2", ["se"], (1920, 1080)),
        ],
    )
    def test_a_load_is_drawn_on_its_datasets_screen(self, release, labs, screen):
        options = {"root": "data/MECO", "release": release, "labs": labs}
        assert meco.MECO.screen_for(options) == screen
        assert code_snippet.source_canvas("meco", options) == screen

    def test_a_loaded_reading_carries_its_labs_screen(self, meco_root, monkeypatch):
        monkeypatch.setitem(meco._OTHER_MONITORS[RELEASE], "he", (1024, 768))
        for labs in (["he"], iter(["he"])):
            for frame in meco.load_meco(meco_root, release=RELEASE, labs=labs):
                assert frame.attrs[RECORDED_SCREEN_ATTR] == (1024, 768)

    def test_a_snippet_and_render_agree_on_the_screen(self, meco_root, monkeypatch):
        """Both narrow the load to the lab of the reader named."""
        monkeypatch.setitem(meco._OTHER_MONITORS[RELEASE], "he", (1024, 768))
        code = sps.figure_code(
            source="meco",
            source_options={"root": str(meco_root), "release": RELEASE},
            participant="he_1",
            trial="he_1-1",
        )
        assert "(1024, 768)" in code
        out = meco_root / "he.html"
        argv = ["render", "--meco", str(meco_root), "-p", "he_1", "-t", "he_1-1"]
        assert not cli.main([*argv, "-o", str(out)])
        assert '"range":[0,1024]' in out.read_text(encoding="utf-8")

    def test_a_compared_reading_keeps_its_labs_screen(self):
        """A Russian reader compared with the sample data is drawn on the
        Russian lab's monitor, as B and as C."""
        russian = {"source": "meco", "root": "data/MECO", "release": RELEASE}
        code = sps.figure_code(
            kind="comparison",
            participant="l7_183",
            trial="l7_183_2_1_1_Ele",
            compare=("ru_1", "ru_1-1"),
            compare_source_options=russian,
            compare_extras=[{"trial": ("ru_2", "ru_2-1"), "source_options": russian}],
        )
        assert code.count("canvas_width=1600") == 2

    @pytest.mark.parametrize(
        ("kind", "others", "screen"),
        [
            ("comparison", ["ru_2"], (1600, 1024)),
            ("comparison", ["en_1"], (1920, 1080)),
            ("comparison", ["ru_2", "en_1"], (1920, 1080)),
            ("static", ["en_1"], (1600, 1024)),  # draws no B
        ],
    )
    def test_the_readers_drawn_from_one_load_decide_its_screen(
        self, kind, others, screen
    ):
        """Readers of labs with different monitors share the usual screen."""
        b, *extras = [(reader, f"{reader}-1") for reader in others]
        code = sps.figure_code(
            kind=kind,
            source="meco",
            source_options={"root": "data/MECO", "release": RELEASE},
            participant="ru_1",
            trial="ru_1-1",
            compare=b,
            compare_extras=extras,
        )
        assert f"canvas_size={screen}" in code

    def test_the_screen_of_an_unknown_release_is_refused(self):
        with pytest.raises(ValueError, match="release must be one of"):
            meco.MECO.screen_for({"release": "l3"})


class TestReadings:
    def test_a_text_is_the_lab_and_item_numbered_from_one(self, meco_root):
        _, fixations = meco.meco_raw_frames(meco_root, release=RELEASE)
        assert set(fixations["text_id"]) == {"en-1", "he-1"}

    def test_a_trial_is_the_reader_and_the_text(self, meco_root):
        _, fixations = meco.meco_raw_frames(meco_root, release=RELEASE)
        assert set(fixations["trial"]) == {"en_1-1", "en_2-1", "he_1-1"}

    def test_the_session_position_is_not_kept_as_a_key(self, meco_root):
        _, fixations = meco.meco_raw_frames(meco_root, release=RELEASE)
        assert "trialid" not in fixations and "itemid" not in fixations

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
    def test_the_second_load_reads_the_table_the_first_built(
        self, meco_root, rda_reads
    ):
        first = meco.meco_raw_frames(meco_root, release=RELEASE)
        reads = list(rda_reads)
        second = meco.meco_raw_frames(meco_root, release=RELEASE)
        assert rda_reads == reads  # no R file read again
        pd.testing.assert_frame_equal(first[1], second[1], check_dtype=False)

    def test_a_built_table_is_one_of_the_releases_files(self, meco_root):
        meco.meco_raw_frames(meco_root, release=RELEASE)
        names = {p.name for p in meco.meco_files(meco_root, release=RELEASE)}
        assert meco._meco_table_path(meco_root, RELEASE).name in names
        assert meco.MECO_RELEASES[RELEASE].fixations_file in names

    def test_a_replaced_report_builds_the_table_again(self, meco_root, rda_reads):
        meco.meco_raw_frames(meco_root, release=RELEASE)
        first_build = set(meco._meco_built_tables(meco_root, RELEASE))
        report = meco_root / meco.MECO_RELEASES[RELEASE].fixations_file
        report.write_bytes(b"another version")
        reads = len(rda_reads)
        meco.meco_raw_frames(meco_root, release=RELEASE)
        assert len(rda_reads) > reads  # read from R again
        rebuilt = set(meco._meco_built_tables(meco_root, RELEASE))
        assert len(rebuilt) == 1 and not rebuilt & first_build

    def test_a_new_app_release_builds_the_table_again(self, meco_root, monkeypatch):
        import scanpath_studio

        before = meco._meco_table_path(meco_root, RELEASE)
        monkeypatch.setattr(scanpath_studio, "__release__", "99.0.0")
        assert meco._meco_table_path(meco_root, RELEASE) != before

    def test_labs_narrows_the_load(self, meco_root):
        _, fixations = meco.meco_raw_frames(meco_root, release=RELEASE, labs=["he"])
        assert set(fixations["lang"]) == {"he"}

    def test_an_unknown_lab_is_refused(self, meco_root):
        with pytest.raises(ValueError, match="Unknown MECO labs"):
            meco.meco_raw_frames(meco_root, release=RELEASE, labs=["xx"])

    def test_no_lab_at_all_is_refused(self, meco_root):
        with pytest.raises(ValueError, match="names no MECO lab"):
            meco.meco_raw_frames(meco_root, release=RELEASE, labs=[])

    def test_a_missing_release_says_how_to_get_it(self, tmp_path):
        with pytest.raises(FileNotFoundError, match="download=True"):
            meco.meco_raw_frames(tmp_path, release="l2_wave1")

    def test_an_unknown_release_is_refused(self, tmp_path):
        with pytest.raises(ValueError, match="release must be one of"):
            meco.meco_present(tmp_path, release="l3")

    def test_load_meco_gives_frames_ready_to_plot(self, meco_root):
        _, fixations = meco.load_meco(meco_root, release=RELEASE, names="canonical")
        assert {"participant_id", "trial_id", "x", "y", "duration_ms"} <= set(
            fixations.columns
        )
        assert fixations["participant_id"].nunique() == 3

    def test_the_download_fetches_the_pinned_report_once(self, tmp_path, monkeypatch):
        fetched = []

        def fetch(url, dest, *, detail, size):
            fetched.append((url, size))
            dest.write_bytes(b"x")

        monkeypatch.setattr(meco, "fetch_to_file", fetch)
        meco.download_meco(tmp_path, release="l2_wave2")
        meco.download_meco(tmp_path, release="l2_wave2")
        spec = meco.MECO_RELEASES["l2_wave2"]
        assert fetched == [(spec.fixations.url, spec.fixations.size)]
        assert meco.meco_present(tmp_path, release="l2_wave2")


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
        _, fixations = corpus.raw_frames(meco_root, dataset)
        assert set(fixations["lang"]) == {"he"}

    def test_a_dataset_cites_its_releases_paper(self):
        """Under one name, whichever of the release's languages is open."""
        assert {
            (d.options["release"], corpora.citation_key(d.choice))
            for d in meco.MECO.datasets
        } == {(release, f"meco_{release}") for release in meco.MECO_RELEASES}
        dois = {corpora.CITATIONS[f"meco_{r}"].doi for r in meco.MECO_RELEASES}
        assert len(dois) == len(meco.MECO_RELEASES)

    def test_the_download_size_is_what_the_pins_add_up_to(self):
        pins = list(meco.MECO_RELEASES.values())
        expected = sum(p.fixations.size for p in pins)
        assert meco.meco_download_bytes(meco.MECO_RELEASES) == expected
        assert all(p.fixations.version == 1 for p in pins)
