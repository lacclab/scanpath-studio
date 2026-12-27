"""Ordering the trial pool by reader / text / condition / computed stats."""

from __future__ import annotations

import warnings

import pandas as pd
import pytest

from tests.conftest import editor_key

streamlit_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = streamlit_testing.AppTest

from scanpath_studio.dataio.readings import reading_key  # noqa: E402
from scanpath_studio.shared import progress  # noqa: E402
from scanpath_studio.ui.trial_picker import (  # noqa: E402
    TRIAL_SORT_DEFAULT,
    _merge_trial_level_sources,
    format_sort_value,
    sort_trial_options,
    trial_sort_keys,
)


def test_trial_metadata_merge_does_not_warn_on_its_first_source():
    source = {"condition": pd.Series(["easy"], index=["t1"])}
    with warnings.catch_warnings():
        warnings.simplefilter("error", FutureWarning)
        merged = _merge_trial_level_sources([source])
    assert merged["condition"].to_dict() == {"t1": "easy"}


@pytest.fixture
def combos() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "participant_id": "p2",
                "trial_id": "t1",
                "text_id": "b",
                "is_correct": True,
            },
            {
                "participant_id": "p1",
                "trial_id": "t2",
                "text_id": "a",
                "is_correct": False,
            },
            {
                "participant_id": "p3",
                "trial_id": "t3",
                "text_id": "c",
                "is_correct": True,
            },
        ]
    )


@pytest.fixture
def fixations() -> pd.DataFrame:
    """t1: 1 fixation (100 ms) · t2: 3 (600 ms total) · t3: 2 (500 ms total)."""
    rows = (
        [("p2", "t1", 100.0)]
        + [("p1", "t2", d) for d in (100.0, 200.0, 300.0)]
        + [("p3", "t3", d) for d in (200.0, 300.0)]
    )
    return pd.DataFrame(rows, columns=["participant_id", "trial_id", "duration_ms"])


class TestTrialSortKeys:
    def test_computed_stats_are_offered_when_the_frame_is_there(
        self, combos, fixations
    ):
        keys = trial_sort_keys(combos, "trial_id", fixations=fixations)
        assert "Fixation count (computed)" in keys
        assert "Total fixation time, s (computed)" in keys
        assert keys["Fixation count (computed)"][reading_key("p1", "t2")] == 3
        assert keys["Total fixation time, s (computed)"][
            reading_key("p1", "t2")
        ] == pytest.approx(0.6)
        assert keys["Mean fixation duration, ms (computed)"][
            reading_key("p3", "t3")
        ] == pytest.approx(250.0)

    def test_computed_stats_are_dropped_without_their_frame(self, combos):
        keys = trial_sort_keys(combos, "trial_id")
        assert "Fixation count (computed)" not in keys
        assert "Word count (computed)" not in keys

    def test_trial_level_columns_are_offered(self, combos, fixations):
        keys = trial_sort_keys(combos, "trial_id", fixations=fixations)
        assert keys["participant_id"][reading_key("p2", "t1")] == "p2"
        assert keys["text_id"][reading_key("p1", "t2")] == "a"
        assert bool(keys["is_correct"][reading_key("p3", "t3")]) is True

    def test_a_column_that_varies_within_a_trial_is_not_offered(self, fixations):
        """Two rows for the same trial disagreeing on a column can't order it."""
        combos = pd.DataFrame(
            [
                {"participant_id": "p1", "trial_id": "t1", "text_id": "a"},
                {"participant_id": "p1", "trial_id": "t1", "text_id": "b"},
            ]
        )
        assert "text_id" not in trial_sort_keys(combos, "trial_id")

    def test_empty_combos_still_returns_the_computed_stats(self, fixations):
        keys = trial_sort_keys(pd.DataFrame(), "trial_id", fixations=fixations)
        assert "Fixation count (computed)" in keys
        assert "participant_id" not in keys

    def test_discovers_metadata_before_the_combo_projection_drops_it(self):
        combos = pd.DataFrame(
            {
                "participant_id": ["p1", "p1"],
                "trial_id": ["t1", "t2"],
                "text_id": ["a", "b"],
            }
        )
        words = pd.DataFrame(
            {
                "participant_id": ["p1", "p1", "p1", "p1"],
                "trial_id": ["t1", "t1", "t2", "t2"],
                "word_index": [1, 2, 1, 2],
                "difficulty_band": ["easy", "easy", "hard", "hard"],
            }
        )
        fixations = pd.DataFrame(
            {
                "participant_id": ["p1", "p1", "p1"],
                "trial_id": ["t1", "t2", "t2"],
                "duration_ms": [100, 150, 200],
                "device_batch": [3, 7, 7],
            }
        )

        keys = trial_sort_keys(combos, "trial_id", words=words, fixations=fixations)

        assert keys["difficulty_band"].to_dict() == {
            reading_key("p1", "t1"): "easy",
            reading_key("p1", "t2"): "hard",
        }
        assert keys["device_batch"].to_dict() == {
            reading_key("p1", "t1"): 3,
            reading_key("p1", "t2"): 7,
        }
        assert "word_index" not in keys
        assert "duration_ms" not in keys

    def test_a_reading_level_value_may_be_missing_and_payloads_are_skipped(self):
        """A missing cell is one value: a reading that lacks the column keeps it
        as missing, and a reading where only some rows lack it varies. A column
        of lists is left out without costing the others."""
        combos = pd.DataFrame(
            {"participant_id": ["p1", "p1"], "trial_id": ["t1", "t2"], "text_id": "a"}
        )
        words = pd.DataFrame(
            {
                "participant_id": ["p1"] * 4,
                "trial_id": ["t1", "t1", "t2", "t2"],
                "band": pd.Series([None, None, "hard", "hard"], dtype=object),
                "batch": pd.Series([3, 3, 7, 7], dtype=object),
                "partly_missing": pd.Series([None, "x", "y", "y"], dtype=object),
                "payload": [[1], [1], [2], [2]],
            }
        )
        with progress.task(("t", "trial sort keys"), title="Listing trials") as task:
            keys = trial_sort_keys(combos, "trial_id", words=words)
        assert task.worked
        assert pd.isna(keys["band"][reading_key("p1", "t1")])
        assert keys["band"][reading_key("p1", "t2")] == "hard"
        assert keys["batch"].to_dict() == {
            reading_key("p1", "t1"): 3,
            reading_key("p1", "t2"): 7,
        }
        assert "partly_missing" not in keys
        assert "payload" not in keys

    def test_participant_scope_prevents_repeated_trial_ids_from_colliding(self):
        # The picker has already been narrowed to p1, while its source tables
        # still contain another participant using the same plain trial labels
        # with different metadata.
        combos = pd.DataFrame(
            {
                "participant_id": ["p1", "p1"],
                "trial_id": ["t1", "t2"],
            }
        )
        words = pd.DataFrame(
            {
                "participant_id": ["p1", "p1", "p2", "p2"],
                "trial_id": ["t1", "t2", "t1", "t2"],
                "condition": ["A", "B", "B", "A"],
            }
        )

        keys = trial_sort_keys(combos, "trial_id", words=words)

        p1_t1, p1_t2 = reading_key("p1", "t1"), reading_key("p1", "t2")
        assert keys["condition"].to_dict() == {p1_t1: "A", p1_t2: "B"}
        assert sort_trial_options([p1_t1, p1_t2], keys["condition"]) == [p1_t1, p1_t2]

    def test_matching_cross_table_metadata_is_merged_once(self):
        combos = pd.DataFrame(
            {"participant_id": ["p1", "p1"], "trial_id": ["t1", "t2"]}
        )
        words = pd.DataFrame(
            {
                "participant_id": ["p1", "p1"],
                "trial_id": ["t1", "t2"],
                "session": ["s1", None],
            }
        )
        fixations = pd.DataFrame(
            {
                "participant_id": ["p1", "p1"],
                "trial_id": ["t1", "t2"],
                "session": ["s1", "s2"],
            }
        )

        keys = trial_sort_keys(combos, "trial_id", words=words, fixations=fixations)

        assert list(keys).count("session") == 1
        assert keys["session"].to_dict() == {
            reading_key("p1", "t1"): "s1",
            reading_key("p1", "t2"): "s2",
        }

    def test_cross_table_conflict_is_not_silently_resolved(self):
        combos = pd.DataFrame(
            {"participant_id": ["p1", "p1"], "trial_id": ["t1", "t2"]}
        )
        words = pd.DataFrame(
            {
                "participant_id": ["p1", "p1"],
                "trial_id": ["t1", "t2"],
                "genre": ["news", "fiction"],
            }
        )
        fixations = words.assign(genre=["news", "essay"])

        keys = trial_sort_keys(combos, "trial_id", words=words, fixations=fixations)

        assert "genre" not in keys

    def test_unique_trial_identity_drives_metadata_and_computed_stats(self):
        combos = pd.DataFrame(
            {
                "participant_id": ["p1", "p1"],
                "trial_id": ["u1", "u2"],
                "unique_trial_id": ["u1", "u2"],
            }
        )
        fixations = pd.DataFrame(
            {
                "participant_id": ["p1", "p1", "p1"],
                "trial_id": ["reused", "reused", "reused"],
                "unique_trial_id": ["u1", "u2", "u2"],
                "duration_ms": [100, 200, 300],
                "is_correct": [True, False, False],
            }
        )

        keys = trial_sort_keys(combos, "unique_trial_id", fixations=fixations)

        u1, u2 = reading_key("p1", "u1"), reading_key("p1", "u2")
        assert keys["Fixation count (computed)"].to_dict() == {u1: 1.0, u2: 2.0}
        assert keys["is_correct"].to_dict() == {u1: True, u2: False}

    def test_within_trial_variation_and_non_metadata_payloads_are_excluded(self):
        combos = pd.DataFrame(
            {"participant_id": ["p1", "p1"], "trial_id": ["t1", "t2"]}
        )
        words = pd.DataFrame(
            {
                "participant_id": ["p1"] * 4,
                "trial_id": ["t1", "t1", "t2", "t2"],
                "condition": ["A", "B", "C", "C"],
                "source_file": ["/private/a.csv"] * 2 + ["/private/b.csv"] * 2,
                "image_x": [100, 100, 200, 200],
                "notes": ["word " * 30] * 4,
            }
        )

        keys = trial_sort_keys(combos, "trial_id", words=words)

        assert "condition" not in keys
        assert "source_file" not in keys
        assert "image_x" not in keys
        assert "notes" not in keys

    def test_readers_who_share_a_trial_id_keep_their_own_values(self):
        """One key per reading, so two readers' trials of one id are
        neither counted as one trial nor dropped for disagreeing."""
        combos = pd.DataFrame(
            {
                "participant_id": ["p1", "p2"],
                "trial_id": ["shared", "shared"],
                "_data_order": [0, 1],
            }
        )
        fixations = pd.DataFrame(
            {
                "participant_id": ["p1", "p2", "p2", "p2"],
                "trial_id": ["shared"] * 4,
                "duration_ms": [100.0] * 4,
                "condition": ["A", "B", "B", "B"],
            }
        )

        keys = trial_sort_keys(combos, "trial_id", fixations=fixations)

        p1, p2 = reading_key("p1", "shared"), reading_key("p2", "shared")
        assert keys["Fixation count (computed)"].to_dict() == {p1: 1.0, p2: 3.0}
        assert keys["condition"].to_dict() == {p1: "A", p2: "B"}
        assert keys["Data order"].to_dict() == {p1: 0, p2: 1}
        count = keys["Fixation count (computed)"]
        assert sort_trial_options([p1, p2], count, descending=True) == [p2, p1]

    def test_a_table_without_readers_gives_every_reading_its_value(self):
        combos = pd.DataFrame(
            {"participant_id": ["p1", "p2"], "trial_id": ["shared", "shared"]}
        )
        words = pd.DataFrame({"trial_id": ["shared"] * 2, "genre": ["news"] * 2})

        keys = trial_sort_keys(combos, "trial_id", words=words)

        p1, p2 = reading_key("p1", "shared"), reading_key("p2", "shared")
        assert keys["genre"].to_dict() == {p1: "news", p2: "news"}
        assert keys["Word count (computed)"].to_dict() == {p1: 2.0, p2: 2.0}


def _fixture_keys() -> tuple[str, str, str]:
    """The ``combos`` fixture's three readings, as the picker keys them."""
    return reading_key("p2", "t1"), reading_key("p1", "t2"), reading_key("p3", "t3")


class TestSortTrialOptions:
    def test_default_is_id_order(self, combos, fixations):
        assert sort_trial_options(["t3", "t1", "t2"], None) == ["t1", "t2", "t3"]

    def test_sorts_by_a_numeric_key(self, combos, fixations):
        keys = trial_sort_keys(combos, "trial_id", fixations=fixations)
        t1, t2, t3 = _fixture_keys()
        options = [t1, t2, t3]
        count = keys["Fixation count (computed)"]
        assert sort_trial_options(options, count) == [t1, t3, t2]
        assert sort_trial_options(options, count, descending=True) == [t2, t3, t1]

    def test_sorts_by_a_text_key(self, combos, fixations):
        keys = trial_sort_keys(combos, "trial_id", fixations=fixations)
        t1, t2, t3 = _fixture_keys()
        assert sort_trial_options([t1, t2, t3], keys["text_id"]) == [t2, t1, t3]

    def test_unranked_trials_sort_last_in_both_directions(self):
        key = pd.Series({"t1": 5.0, "t2": 1.0})
        options = ["t1", "t2", "t9"]
        assert sort_trial_options(options, key) == ["t2", "t1", "t9"]
        assert sort_trial_options(options, key, descending=True) == ["t1", "t2", "t9"]

    def test_nan_counts_as_unranked(self):
        key = pd.Series({"t1": 5.0, "t2": float("nan")})
        assert sort_trial_options(["t1", "t2"], key) == ["t1", "t2"]

    def test_ties_break_on_the_trial_id_so_the_order_is_stable(self):
        key = pd.Series({"tb": 1.0, "ta": 1.0, "tc": 1.0})
        assert sort_trial_options(["tc", "tb", "ta"], key) == ["ta", "tb", "tc"]

    def test_mixed_numeric_and_text_values_do_not_raise(self):
        key = pd.Series({"t1": 3, "t2": "later", "t3": 1})
        assert sort_trial_options(["t1", "t2", "t3"], key) == ["t3", "t1", "t2"]


def _sortable_picker_app():
    """Render the trial picker over three trials with distinct fixation counts."""
    import pandas as pd
    import streamlit as st

    from scanpath_studio.ui.trial_picker import build_combo_options, select_trial

    rows = []
    for trial, n in (("t_a", 5), ("t_b", 12), ("t_c", 2)):
        rows += [
            {
                "participant_id": "p1",
                "trial_id": trial,
                "text_id": "x",
                "duration_ms": 200.0,
            }
        ] * n
    fixations = pd.DataFrame(rows)
    combos, _, _ = build_combo_options(fixations)
    select_trial(combos, key_prefix="single", fixations=fixations)
    st.session_state["_picker_rendered"] = True


def _participant_scoped_metadata_picker_app():
    """Narrow to p1 while the source frames retain p2's repeated trial ids."""
    import pandas as pd
    import streamlit as st

    from scanpath_studio.ui.trial_picker import build_combo_options, select_trial

    fixations = pd.DataFrame(
        {
            "participant_id": ["p1", "p1", "p2", "p2"],
            "trial_id": ["t1", "t2", "t1", "t2"],
            "duration_ms": [100.0, 100.0, 100.0, 100.0],
        }
    )
    words = pd.DataFrame(
        {
            "participant_id": ["p1", "p1", "p2", "p2"],
            "trial_id": ["t1", "t2", "t1", "t2"],
            "condition": ["B", "A", "A", "B"],
        }
    )
    combos, _, _ = build_combo_options(fixations)
    narrowed = combos[combos["participant_id"] == "p1"]
    select_trial(
        narrowed,
        key_prefix="single",
        words=words,
        fixations=fixations,
    )
    st.session_state["_picker_rendered"] = True


class TestSortValueIsVisibleInThePicker:
    """Sorting with the key hidden just looks shuffled."""

    def _picker(self, at):
        return next(s for s in at.selectbox if s.label.startswith("Select trial"))

    def test_unsorted_shows_plain_ids_and_a_plain_label(self):
        at = AppTest.from_function(_sortable_picker_app)
        at.run(timeout=20)
        assert not at.exception, at.exception
        picker = self._picker(at)
        assert picker.label == "Select trial"
        assert [picker.format_func(o) for o in picker.options] == ["t_a", "t_b", "t_c"]

    def test_sorting_puts_the_value_on_every_option_and_names_the_key(self):
        at = AppTest.from_function(_sortable_picker_app)
        at.run(timeout=20)
        at.selectbox(key=editor_key(at, "single_trial_sort")).set_value(
            "Fixation count (computed)"
        )
        at.run(timeout=20)
        assert not at.exception, at.exception
        picker = self._picker(at)
        # The label says what the order *is* — ascending by fixation count.
        assert picker.label == "Select trial  ·  by Fixation count (computed) ↑"
        assert [picker.format_func(o) for o in picker.options] == [
            "t_c  ·  2",
            "t_a  ·  5",
            "t_b  ·  12",
        ]

    def test_descending_flips_the_order_and_the_arrow(self):
        at = AppTest.from_function(_sortable_picker_app)
        at.run(timeout=20)
        at.selectbox(key=editor_key(at, "single_trial_sort")).set_value(
            "Fixation count (computed)"
        )
        at.run(timeout=20)
        at.checkbox(key=editor_key(at, "single_trial_sort_desc")).check()
        at.run(timeout=20)
        picker = self._picker(at)
        assert picker.label.endswith("↓")
        assert [picker.format_func(o) for o in picker.options] == [
            "t_b  ·  12",
            "t_a  ·  5",
            "t_c  ·  2",
        ]

    def test_participant_narrowing_keeps_metadata_sort_fields(self):
        at = AppTest.from_function(_participant_scoped_metadata_picker_app)
        at.run(timeout=20)
        assert not at.exception, at.exception
        sorter = at.selectbox(key=editor_key(at, "single_trial_sort"))
        assert "condition" in sorter.options

        sorter.set_value("condition")
        at.run(timeout=20)

        picker = self._picker(at)
        assert [picker.format_func(o) for o in picker.options] == [
            "t2  ·  A",
            "t1  ·  B",
        ]


def _numeric_ids_picker_app():
    """Trials 1..12 recorded in numeric order — their ids sort 1, 10, 11, 12, 2."""
    import pandas as pd

    from scanpath_studio.ui.trial_picker import build_combo_options, select_trial

    fixations = pd.DataFrame(
        {
            "participant_id": "p1",
            "trial_id": [str(n) for n in range(1, 13)],
            "duration_ms": 100.0,
        }
    )
    combos, _, _ = build_combo_options(fixations)
    select_trial(combos, key_prefix="single", fixations=fixations)


class TestDataOrderIsTheDefault:
    """The picker walks trials in the order the data has them; sorting by
    Trial ID is a choice in ⇅, not the default."""

    def _picker(self, at):
        return next(s for s in at.selectbox if s.label.startswith("Select trial"))

    def test_the_picker_starts_in_data_order_on_the_first_trial(self):
        at = AppTest.from_function(_numeric_ids_picker_app)
        at.run(timeout=20)
        assert not at.exception, at.exception
        assert (
            at.selectbox(key=editor_key(at, "single_trial_sort")).value == "Data order"
        )
        picker = self._picker(at)
        assert picker.label == "Select trial"
        assert list(picker.options) == [str(n) for n in range(1, 13)]
        assert picker.value == reading_key("p1", "1")

    def test_trial_id_is_still_a_choice(self):
        at = AppTest.from_function(_numeric_ids_picker_app)
        at.run(timeout=20)
        at.selectbox(key=editor_key(at, "single_trial_sort")).set_value(
            TRIAL_SORT_DEFAULT
        )
        at.run(timeout=20)
        assert list(self._picker(at).options)[:3] == ["1", "10", "11"]


class TestFormatSortValue:
    """An ordering whose key is invisible just looks shuffled, so every picker
    option carries its value — which means the formatting has to stay short."""

    def test_a_whole_number_keeps_a_thousands_separator(self):
        assert format_sort_value(1204) == "1,204"
        assert format_sort_value(1204.0) == "1,204"

    def test_a_fraction_gets_one_decimal(self):
        assert format_sort_value(23.456) == "23.5"

    def test_a_boolean_reads_as_words(self):
        assert format_sort_value(True) == "Yes"
        assert format_sort_value(False) == "No"

    def test_missing_is_an_em_dash_not_nan(self):
        assert format_sort_value(None) == "—"
        assert format_sort_value(float("nan")) == "—"

    def test_text_passes_through(self):
        assert format_sort_value("Adv") == "Adv"
