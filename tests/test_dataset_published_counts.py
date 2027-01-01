"""The dataset table's count columns, filled before anything is loaded.

A public corpus is not read until it is opened, so without published figures its
row on 🗂️ Data would be blank — which is most of the table on a fresh session.
Each dataset declares the figures its own documentation publishes, and the
table shows those until the dataset is actually loaded, at which point what
loaded takes over.

Two contracts are pinned here. **Honesty**: a declared figure names where it came
from, is a real count, and — for the two datasets that ship inside this repo — is
checked against the files themselves, so a regenerated demo corpus fails a test
instead of quietly publishing a stale number. **Precedence**: a row shows one
side or the other, never a mixture, and a load that finds *more* than was
published is the one case that says the published figure is wrong (you cannot
load more of a corpus than exists; you can easily load less).
"""

from __future__ import annotations

import pandas as pd
import pytest

from scanpath_studio.dataio.corpora import CORPORA
from scanpath_studio.dataio.data import (
    load_sample_data,
    normalize,
    propose_fixation_schema,
    propose_word_schema,
    read_sample_raw_gaze,
    text_ids,
)
from scanpath_studio.dataio.data_fields import TableKind
from scanpath_studio.dataio.onestop import ONESTOP
from scanpath_studio.dataio.synthetic import load_synthetic_data
from scanpath_studio.shared.constants import (
    DEMO_CHOICE,
    SAMPLE_DATA_NAME,
    SYNTHETIC_CHOICE,
)
from scanpath_studio.ui import app, data_page, dataset_registry


def _measure(words, fixations, raw_gaze=None, key=("k",)) -> dict:
    """The counts the table computes for frames in memory."""
    return app._dataset_counts(
        words,
        fixations,
        pd.DataFrame() if raw_gaze is None else raw_gaze,
        key,
    )


def _published(token: str) -> dict:
    """The figures the catalogue publishes for a dataset, or ``{}``, read as the
    dataset table reads them: through `dataset_about`."""
    return dict(dataset_registry.dataset_about(token).get("published_counts") or {})


def _normalized_sample() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    return _normalized(*load_sample_data(), read_sample_raw_gaze())


def _normalized(
    words_raw: pd.DataFrame, fixations_raw: pd.DataFrame, raw_gaze: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """A built-in's tables as the app loads them, raw gaze as it ships."""
    return (
        normalize(
            TableKind.WORDS,
            words_raw,
            propose_word_schema(words_raw),
            keep_columns=None,
        ).frame,
        normalize(
            TableKind.FIXATIONS,
            fixations_raw,
            propose_fixation_schema(fixations_raw),
            keep_columns=None,
        ).frame,
        raw_gaze,
    )


def _declaring_entries() -> dict[str, dict]:
    """Every catalogue entry that publishes figures, by token."""
    entries = dict(dataset_registry._BUILTIN_DATASET_ABOUT)
    entries.update(dataset_registry.PUBLIC_DATASET_REGISTRY)
    return {
        token: spec for token, spec in entries.items() if spec.get("published_counts")
    }


class TestDeclaredFigures:
    """What a catalogue entry is allowed to publish."""

    def test_every_field_is_one_of_the_table_columns(self):
        """A typo (`Readers`) would be silently dropped rather than shown."""
        for token, spec in _declaring_entries().items():
            unknown = set(spec["published_counts"]) - set(app.DATASET_COUNT_FIELDS)
            assert not unknown, f"{token} publishes unknown field(s): {unknown}"

    def test_every_figure_is_a_positive_count(self):
        for token, spec in _declaring_entries().items():
            for field, value in spec["published_counts"].items():
                assert isinstance(value, int) and not isinstance(value, bool), (
                    f"{token}/{field} is not an int"
                )
                assert value > 0, f"{token}/{field} is not a count"

    def test_every_figure_says_where_it_came_from(self):
        """The honesty rule: a number with no stated basis is a guess, and the
        ℹ️ dialog has nowhere to send a reader who wants to check it."""
        for token, spec in _declaring_entries().items():
            assert str(spec.get("published_counts_source") or "").strip(), (
                f"{token} publishes figures with no source"
            )

    def test_the_source_is_reachable_through_the_one_about_lookup(self):
        """`dataset_about` is the single lookup over both halves of the
        catalogue; the figures ride it rather than a second one."""
        for token in _declaring_entries():
            about = dataset_registry.dataset_about(token)
            assert about.get("published_counts")
            assert about.get("published_counts_source")


class TestDatasetsThatShipHere:
    """The datasets inside this repo are checked against their own files."""

    def test_the_demo_figures_match_the_bundled_corpus(self):
        words, fixations, raw_gaze = _normalized_sample()
        measured = _measure(words, fixations, raw_gaze, key=("demo",))
        published = _published(DEMO_CHOICE)
        assert published, "the bundled demo publishes no figures"
        assert published == {k: v for k, v in measured.items() if v is not None}

    def test_the_demo_description_states_the_bundled_corpus(self):
        """The description's numbers are counted from the same files, so a
        regenerated subset fails here instead of describing the old one."""
        words, fixations = load_sample_data()
        for table in (words, fixations):
            readings = table[["participant_id", "unique_trial_id"]].drop_duplicates()
            readers = table.groupby("unique_paragraph_id")["participant_id"].nunique()
            assert set(readers) == {2}
            articles = table[["article_batch", "article_id"]].drop_duplicates()
            stated = (
                f"{len(readings)} readings by {table['participant_id'].nunique()} "
                f"native English speakers, two for each of {len(readers)} "
                "paragraphs from "
                f"{len(articles)} Guardian articles,"
            )
            assert dataset_registry.dataset_about(DEMO_CHOICE)[
                "description"
            ].startswith(stated)

    def test_the_synthetic_figures_match_the_fixture(self):
        words, fixations = load_synthetic_data()
        measured = _measure(words, fixations, key=("synthetic",))
        published = _published(SYNTHETIC_CHOICE)
        assert published, "the synthetic trial publishes no figures"
        assert published == {k: v for k, v in measured.items() if v is not None}


class TestWhichNumbersARowShows:
    """Loaded beats published, and the two are never mixed."""

    published = {"Participants": 75, "Texts": 12, "Trials": 900}

    def test_a_corpus_nobody_opened_shows_the_published_figures(self):
        row = app.dataset_row_counts(measured={}, published=self.published)
        assert row.counts == self.published
        assert row.source == "published"

    def test_a_loaded_dataset_shows_what_loaded(self):
        measured = {"Participants": 75, "Texts": 12, "Trials": 900, "Words": 142125}
        row = app.dataset_row_counts(measured=measured, published=self.published)
        assert row.counts == measured
        assert row.source == "loaded"

    def test_a_row_never_mixes_the_two(self):
        """A load that measures fewer fields than were published must not have
        the gaps back-filled from the catalogue — the row would then read as one
        set of measurements while being two."""
        measured = {"Participants": 70, "Texts": None, "Trials": None}
        row = app.dataset_row_counts(measured=measured, published=self.published)
        assert row.counts == {"Participants": 70}
        assert row.counts.get("Texts") is None
        assert row.source == "loaded"

    def test_all_none_is_not_a_measurement(self):
        """`remembered_dataset_counts` answers with every field `None` for a
        dataset it has never seen frames for; that is 'unknown', not 'zero'."""
        measured = dict.fromkeys(app.DATASET_COUNT_FIELDS)
        row = app.dataset_row_counts(measured=measured, published=self.published)
        assert row.counts == self.published
        assert row.source == "published"

    def test_a_dataset_with_neither_shows_nothing(self):
        row = app.dataset_row_counts(measured={}, published={})
        assert row.counts == {}
        assert row.source == ""


class TestCheckingThePublishedFigures:
    """Comparison is only meaningful where both sides know the field."""

    def test_reports_a_field_both_sides_know_and_disagree_on(self):
        row = app.dataset_row_counts(
            measured={"Participants": 70, "Texts": 12},
            published={"Participants": 75, "Texts": 12},
        )
        assert row.differences == {"Participants": (75, 70)}

    def test_ignores_a_field_only_one_side_knows(self):
        row = app.dataset_row_counts(
            measured={"Participants": 75, "Words": 142125},
            published={"Participants": 75, "Trials": 900},
        )
        assert row.differences == {}

    def test_loading_less_is_a_subset_not_a_wrong_figure(self):
        """One regime of OneStop, or a filtered export, is the normal case —
        it says nothing about whether the published figure is right."""
        row = app.dataset_row_counts(
            measured={"Participants": 180}, published={"Participants": 360}
        )
        assert row.differences == {"Participants": (360, 180)}
        assert row.exceeds_published == ()

    def test_loading_more_than_published_means_the_figure_is_wrong(self):
        """You cannot load more of a corpus than it has."""
        row = app.dataset_row_counts(
            measured={"Participants": 400}, published={"Participants": 360}
        )
        assert row.exceeds_published == ("Participants",)

    def test_nothing_to_compare_when_the_dataset_was_never_loaded(self):
        row = app.dataset_row_counts(measured={}, published={"Participants": 360})
        assert row.differences == {}
        assert row.exceeds_published == ()


class TestTheLookup:
    def test_the_catalogue_cannot_be_edited_through_the_lookup(self):
        """`dataset_about` hands out the entry's own figures; a caller that
        edited them in place would be editing the catalogue for the session."""
        dataset_registry.dataset_about(DEMO_CHOICE)["published_counts"][
            "Participants"
        ] = 999
        assert _published(DEMO_CHOICE)["Participants"] == 4


class TestTrialsAreTrialsNotTrialIds:
    """A trial is a (participant, trial) pair — what the trial picker lists.

    PoTeC names its trials after the text, so all 75 readers share the same
    twelve ``trial_id`` values: counting distinct ids would report **12 trials**
    for a corpus whose own README says 900 (75 participants × 12 texts).
    """

    @staticmethod
    def _shared_ids() -> tuple[pd.DataFrame, pd.DataFrame]:
        rows = [
            {"participant_id": p, "trial_id": t, "text_id": t, "x": 1.0, "y": 1.0}
            for p in ("r1", "r2")
            for t in ("b0", "b1", "b2")
        ]
        words = pd.DataFrame(rows)
        fixations = pd.DataFrame(rows)
        return words, fixations

    def test_counts_reader_trial_pairs(self):
        words, fixations = self._shared_ids()
        counts = _measure(words, fixations, key=("shared",))
        assert counts["Trials"] == 6

    def test_the_data_page_summary_agrees(self):
        """Two 'Trials' numbers on one page that disagree is a bug in itself."""

        words, fixations = self._shared_ids()
        stats = data_page._dataset_statistics(
            words, fixations, pd.DataFrame(), ("shared",)
        )
        assert stats["n_trials"] == 6

    def test_a_reader_who_skipped_a_text_is_not_counted(self):
        words, fixations = self._shared_ids()
        words = words[
            ~((words["participant_id"] == "r2") & (words["trial_id"] == "b2"))
        ]
        fixations = fixations[
            ~((fixations["participant_id"] == "r2") & (fixations["trial_id"] == "b2"))
        ]
        assert _measure(words, fixations, key=("gap",))["Trials"] == 5


class TestUnnamedParticipantsAreNotCounted:
    """A dataset without a participant column gets a placeholder reader from the
    loader; the table's Participants count is then unknown, not 1."""

    words = pd.DataFrame(
        {
            "trial_id": [1, 1, 2],
            "word_id": [1, 2, 1],
            "word": ["a", "b", "c"],
            "left": [0, 15, 0],
            "right": [14, 30, 14],
            "top": [0, 0, 0],
            "bottom": [10, 10, 10],
        }
    )
    fixations = pd.DataFrame(
        {
            "trial_id": [1, 1, 2],
            "word_id": [1, 2, 1],
            "x": [10.0, 20.0, 10.0],
            "y": [5.0, 5.0, 5.0],
            "duration": [200, 210, 190],
        }
    )

    def test_both_tables_without_participants(self):
        from scanpath_studio import api

        loaded = api.load_scanpath_data(self.words, self.fixations, names="canonical")
        counts = _measure(loaded.words, loaded.fixations, key=("no-participants",))
        assert counts["Participants"] is None
        assert counts["Trials"] == 2
        assert app.dataset_added_message("Study", loaded.words, loaded.fixations) == (
            "**Study** added. 2 trials. Participant count unknown."
        )

    def test_explicit_participant_named_like_the_placeholder_counts(self):
        raw = self.fixations.assign(participant_id="(all)")
        fixations = normalize(
            TableKind.FIXATIONS, raw, propose_fixation_schema(raw)
        ).frame
        assert app.dataset_added_message("Study", None, fixations) == (
            "**Study** added: 2 trials, 1 participant."
        )

    def test_confirmation_includes_readings_only_in_raw_gaze(self):
        gaze = pd.DataFrame({"participant_id": ["a", "a", "b"], "trial_id": [1, 1, 1]})
        assert app.dataset_added_message("Gaze", None, None, gaze) == (
            "**Gaze** added: 2 trials, 2 participants."
        )
        fixations = pd.DataFrame({"participant_id": ["a", "c"], "trial_id": [1, 2]})
        assert app.dataset_added_message("Study", None, fixations, gaze) == (
            "**Study** added: 3 trials, 3 participants."
        )

    def test_stimulus_words_alone(self):
        words = normalize(
            TableKind.WORDS, self.words, propose_word_schema(self.words)
        ).frame
        counts = _measure(words, pd.DataFrame(), key=("stimulus-words-only",))
        assert counts["Participants"] is None

    def test_the_stats_tab_says_unknown_too(self):
        from scanpath_studio import api

        loaded = api.load_scanpath_data(self.words, self.fixations, names="canonical")
        stats = data_page._dataset_statistics(
            loaded.words, loaded.fixations, pd.DataFrame(), ("stats-no-participants",)
        )
        assert stats["n_participants"] is None
        assert stats["n_trials"] == 2
        assert "Trials per participant" not in set(stats["stats_df"]["Metric"])

    def test_no_trials_is_zero_participants_not_unknown(self):

        empty = pd.DataFrame(columns=["participant_id", "trial_id"])
        stats = data_page._dataset_statistics(
            empty, empty, pd.DataFrame(), ("stats-nothing-selected",)
        )
        assert stats["n_participants"] == 0

    def test_named_participants_are_still_counted(self):
        fixations = self.fixations.assign(participant_id=["p1", "p2", "p2"])
        fixations = normalize(
            TableKind.FIXATIONS, fixations, propose_fixation_schema(fixations)
        ).frame
        counts = _measure(pd.DataFrame(), fixations, key=("named-participants",))
        assert counts["Participants"] == 2


class TestTextsAreCountedFromEveryTable:
    """The Texts figure reads the fixations too, so a fixations-only dataset
    whose fixations name twelve texts does not say there are none."""

    fixations = pd.DataFrame(
        {
            "participant_id": ["p1", "p1", "p2"],
            "trial_id": ["t1", "t2", "t1"],
            "text_id": ["a", "b", "a"],
            "x": [1.0, 2.0, 3.0],
        }
    )

    def test_a_fixations_only_dataset_counts_its_texts(self):
        counts = _measure(pd.DataFrame(), self.fixations, key=("fix-only",))
        assert counts["Texts"] == 2

    def test_texts_from_several_tables_are_one_union(self):
        words = pd.DataFrame({"participant_id": ["p1"], "text_id": ["c"]})
        counts = _measure(words, self.fixations, key=("union",))
        assert counts["Texts"] == 3

    def test_the_stats_tab_counts_the_same_way(self):

        empty_words = pd.DataFrame(columns=["participant_id", "trial_id"])
        stats = data_page._dataset_statistics(
            empty_words, self.fixations, pd.DataFrame(), ("stats-fix-only",)
        )
        assert stats["n_texts"] == 2

    def test_unique_text_id_wins_over_text_id_everywhere(self):
        """One id space: a frame carrying only `text_id` is not mixed in."""
        words = pd.DataFrame({"unique_text_id": ["u1", "u2"], "text_id": ["1", "2"]})
        assert text_ids(words, self.fixations, None) == {"u1", "u2"}


@pytest.mark.parametrize("token", [DEMO_CHOICE, SYNTHETIC_CHOICE])
def test_the_packaged_sources_publish_figures(token):
    assert _published(token)


@pytest.mark.parametrize(
    "dataset", [d for corpus in CORPORA for d in corpus.datasets], ids=lambda d: d.short
)
def test_the_public_corpora_publish_figures(dataset):
    """Each unopened dataset carries the counts its own release declares."""
    assert _published(dataset.choice) == dataset.published_counts


@pytest.mark.parametrize("dataset", ONESTOP.datasets, ids=lambda d: d.variant)
def test_a_onestop_regime_publishes_only_its_own_measured_figures(dataset):
    """The corpus publishes whole-release figures, not per regime, so a regime
    never quotes them. The reports are pinned to one OSF version, which makes a
    regime's own count stable enough to publish: a counted regime shows exactly what was
    measured, and one not yet counted says *Not counted* until it is opened."""
    published = _published(dataset.choice)
    assert published == dataset.published_counts
    if published:
        assert set(published) <= set(app.DATASET_COUNT_FIELDS)
        # Never the whole release's 360 readers: each regime holds half.
        assert published["Participants"] < 360


class TestTheTableItself:
    """End to end: what the 🗂️ Data page's table actually renders."""

    @staticmethod
    def _table(at) -> pd.DataFrame:
        records = at.session_state[app.DATASET_TABLE_ROWS_KEY]
        assert records, "the dataset table did not render"
        return pd.DataFrame(records)

    @pytest.fixture(scope="class")
    @staticmethod
    def table() -> pd.DataFrame:
        from streamlit.testing.v1 import AppTest

        from tests.conftest import APP_SCRIPT, pin_data_view

        at = AppTest.from_file(APP_SCRIPT, default_timeout=90)
        pin_data_view(at)
        at.run()
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        return TestTheTableItself._table(at)

    def test_a_corpus_nobody_opened_arrives_with_its_figures(self, table):
        row = table.set_index("Dataset").loc["PoTeC"]
        assert row["Counts"] == "Published"
        assert (row["Participants"], row["Texts"], row["Trials"]) == (75, 12, 900)

    def test_the_open_dataset_shows_what_it_loaded(self, table):
        row = table.set_index("Dataset").loc[SAMPLE_DATA_NAME]
        assert row["Counts"] == "Loaded"
        assert row["Participants"] == 4


class TestWhatTheDataPageSays:
    """One sentence per dataset, a note only where it matters."""

    def _catalogue(self):
        registry = dataset_registry.public_dataset_registry()
        return list(registry) + list(dataset_registry._BUILTIN_DATASET_ABOUT), registry

    def test_every_description_is_one_sentence(self):
        tokens, registry = self._catalogue()
        for token in tokens:
            text = (
                dataset_registry.dataset_about(token, registry).get("description") or ""
            )
            assert app._overview_sentence(text)[1] == "", (token, text)

    def test_no_coordinate_badge_is_left_in_the_catalogue(self):
        tokens, registry = self._catalogue()
        for token in tokens:
            assert "geometry" not in dataset_registry.dataset_about(token, registry)

    def test_the_data_page_shows_each_datasets_own_reading_note(self):
        tokens, registry = self._catalogue()
        for corpus in CORPORA:
            for dataset in corpus.datasets:
                about = dataset_registry.dataset_about(dataset.choice, registry)
                assert (about.get("reading_note") or "") == dataset.reading_note
        assert {
            token
            for token in tokens
            if token not in registry
            and dataset_registry.dataset_about(token, registry).get("reading_note")
        } == {DEMO_CHOICE}
