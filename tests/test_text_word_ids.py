"""Word IDs spelled as text (`w1`, `Hello_3`) are word keys.

A Word ID column with text and not one number is read as keys
(`data.read_word_ids`): the text is kept in `word_key`, each word's numeric
`word_id` is its place in its text in the Words table's row order — one
number for every reader — and a fixation's is the number of the word with
exactly its key in the same trial (`data.match_text_word_ids`). Every numeric
consumer then works unchanged, and a numeric Word ID reads as numbers.
"""

from __future__ import annotations

import json
import warnings

import numpy as np
import pandas as pd
import pytest

from scanpath_studio import api, cli
from scanpath_studio.analysis import measures
from scanpath_studio.dataio import data as data_module
from scanpath_studio.dataio.column_names import ColumnNames
from scanpath_studio.dataio.data import (
    harmonize_frames,
    harmonize_frames_reporting,
    normalize,
    read_word_ids,
)
from scanpath_studio.dataio.data_fields import TableKind
from scanpath_studio.figures import plots
from scanpath_studio.shared.constants import WORD_KEY
from scanpath_studio.ui import dataset_editor

WORD_SCHEMA = {
    "participant": "reader",
    "trial": "trial",
    "word_id": "ia",
    "text": "word",
    "x": "x",
    "y": "y",
    "width": "width",
    "height": "height",
}
FIX_SCHEMA = {
    "participant": "reader",
    "trial": "trial",
    "word_id": "fix_ia",
    "duration": "duration",
}


def _words(ids=("Hello_1", "big_2", "world_3"), *, trial="t1", reader="r1"):
    """One line of boxes 100 px apart, 50 px wide: word n is centred at
    x = 100 (n − 1) + 25."""
    n = len(ids)
    return pd.DataFrame(
        {
            "reader": [reader] * n,
            "trial": [trial] * n,
            "ia": list(ids),
            "word": [str(i).split("_")[0] for i in ids],
            "x": [100.0 * i for i in range(n)],
            "y": [0.0] * n,
            "width": [50.0] * n,
            "height": [20.0] * n,
        }
    )


def _fixations(ids, *, trial="t1", reader="r1", **extra):
    n = len(ids)
    return pd.DataFrame(
        {
            "reader": [reader] * n,
            "trial": [trial] * n,
            "fix_ia": list(ids),
            "duration": [100.0 + 10 * i for i in range(n)],
            **extra,
        }
    )


def _load(
    words, fixations, *, word_schema=None, fixation_schema=None, names="canonical"
):
    return api.load_scanpath_data(
        words,
        fixations,
        word_schema=word_schema or WORD_SCHEMA,
        fixation_schema=fixation_schema or FIX_SCHEMA,
        names=names,
    )


def _quiet_load(*args, **kwargs):
    """`_load`, failing on any warning: a clean text-id pair has none."""
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        # Between pandas and its Excel reader: the app can't pass the option, and
        # Python hides the warning from users.
        warnings.filterwarnings(
            "ignore", "The default load_merged_cells", DeprecationWarning
        )
        return _load(*args, **kwargs)


class TestReadingTheColumn:
    def test_text_with_no_number_is_keys(self):
        number, key = read_word_ids(pd.Series([" w1", "w2 ", None, "", ".", "w3"]))
        assert number.isna().all()
        assert key.tolist()[:2] == ["w1", "w2"]  # stripped
        assert key.isna().tolist() == [False, False, True, True, True, False]

    def test_any_number_makes_it_numbers(self):
        """A column of numbers with a few words in it is a numeric column with
        blanks — what `numeric_parse_issues` reports — never keys."""
        number, key = read_word_ids(pd.Series(["1", "2", "w3"]))
        assert key is None
        assert number.tolist()[:2] == [1.0, 2.0]
        assert np.isnan(number.iloc[2])

    def test_a_numeric_column_is_numbers(self):
        number, key = read_word_ids(pd.Series([3, 1, 2]))
        assert key is None
        assert number.tolist() == [3, 1, 2]

    def test_a_column_of_blanks_is_no_keys(self):
        number, key = read_word_ids(pd.Series([None, " ", "."], dtype=object))
        assert key is None
        assert number.isna().all()

    def test_a_repeated_index_is_read_by_position(self):
        """A concatenated table repeats its row labels."""
        values = pd.Series(["w1", "w2"], index=[0, 0])
        _number, key = read_word_ids(values)
        assert key.tolist() == ["w1", "w2"]


class TestNumberingTheWords:
    def test_each_key_is_numbered_by_its_row_in_the_trial(self):
        raw = pd.concat(
            [
                _words(("b", "a", "c"), trial="t1"),
                _words(("x", "y"), trial="t2"),
            ],
            ignore_index=True,
        )
        words = normalize(TableKind.WORDS, raw, WORD_SCHEMA).frame
        # The table's order, not the keys' sort order; restarted per trial.
        assert words["word_id"].tolist() == [1.0, 2.0, 3.0, 1.0, 2.0]
        assert words[WORD_KEY].tolist() == ["b", "a", "c", "x", "y"]

    def test_a_key_listed_twice_is_one_word(self):
        words = normalize(
            TableKind.WORDS, _words(("w1", "w2", "w1", "w3")), WORD_SCHEMA
        ).frame
        assert words["word_id"].tolist() == [1.0, 2.0, 1.0, 3.0]

    def test_a_blank_key_has_no_number(self):
        words = normalize(
            TableKind.WORDS, _words(("w1", None, "w2")), WORD_SCHEMA
        ).frame
        assert words["word_id"].tolist()[0] == 1.0
        assert np.isnan(words["word_id"].iloc[1])
        assert words["word_id"].tolist()[2] == 2.0

    def test_no_text_column_shows_the_key(self):
        schema = {**WORD_SCHEMA, "text": None}
        words = normalize(TableKind.WORDS, _words(("Hello_1", "world_2")), schema).frame
        assert words["text"].tolist() == ["Hello_1", "world_2"]

    def test_one_key_is_one_number_for_every_reader_of_a_text(self):
        """Readers pooled by (text, word_id) must mean the same word: r2's
        table lists only some of the text's keys, in its own order, and the
        first table read is the partial one."""
        raw = pd.concat(
            [
                _words(("w1", "w3"), reader="r2", trial="r2_t"),
                _words(("w1", "w2", "w3"), reader="r1", trial="r1_t"),
            ],
            ignore_index=True,
        ).assign(passage="P")
        words = normalize(
            TableKind.WORDS, raw, {**WORD_SCHEMA, "text_id": "passage"}
        ).frame
        number = dict(
            zip(zip(words["participant_id"], words[WORD_KEY]), words["word_id"])
        )
        assert number == {
            ("r2", "w1"): 1.0,
            ("r2", "w3"): 3.0,
            # The fullest listing, r1's, sets the order: w2 is between them.
            ("r1", "w1"): 1.0,
            ("r1", "w2"): 2.0,
            ("r1", "w3"): 3.0,
        }

    def test_pooled_readers_measure_the_same_word(self):
        """A word's measure across readers (`aggregation`'s per-reader
        profiles key on text and word_id) counts the same word for both."""
        raw_words = pd.concat(
            [
                _words(("w1", "w3"), reader="r2", trial="t"),
                _words(("w1", "w2", "w3"), reader="r1", trial="t"),
            ],
            ignore_index=True,
        )
        raw_fix = pd.concat(
            [
                _fixations(["w3"], reader="r1", trial="t"),
                _fixations(["w3"], reader="r2", trial="t"),
            ],
            ignore_index=True,
        )
        words, fixations = _quiet_load(raw_words, raw_fix)
        assert fixations["word_id"].tolist() == [3.0, 3.0]
        pooled = words.groupby(["text_id", "word_id"])[WORD_KEY].unique()
        assert all(len(keys) == 1 for keys in pooled)

    def test_a_row_with_no_text_id_is_numbered_in_its_own_reading(self):
        raw = pd.concat(
            [
                _words(("w2", "w3"), reader="r2", trial="t"),
                _words(("w1", "w2", "w3"), reader="r1", trial="t"),
            ],
            ignore_index=True,
        ).assign(passage=None)
        words = normalize(
            TableKind.WORDS, raw, {**WORD_SCHEMA, "text_id": "passage"}
        ).frame
        assert words["word_id"].tolist() == [1.0, 2.0, 1.0, 2.0, 3.0]

    def test_each_screen_numbers_its_own_words(self):
        raw = pd.concat(
            [
                _words(("w1", "w2")).assign(page="p1"),
                _words(("w1", "w2")).assign(page="p2"),
            ],
            ignore_index=True,
        )
        words = normalize(
            TableKind.WORDS, raw, {**WORD_SCHEMA, "screen_id": "page"}
        ).frame
        assert words["word_id"].tolist() == [1.0, 2.0, 1.0, 2.0]


class TestPlacingTheFixations:
    def test_fixations_with_no_xy_land_on_their_words(self):
        words, fixations = _quiet_load(
            _words(), _fixations(["world_3", "Hello_1", "big_2"])
        )
        assert fixations["word_id"].tolist() == [3.0, 1.0, 2.0]
        assert fixations[WORD_KEY].tolist() == ["world_3", "Hello_1", "big_2"]
        assert fixations["x"].tolist() == [225.0, 25.0, 125.0]
        assert fixations["y"].tolist() == [10.0, 10.0, 10.0]
        assert words[WORD_KEY].tolist() == ["Hello_1", "big_2", "world_3"]

    def test_a_key_is_looked_up_in_its_own_trial(self):
        raw_words = pd.concat(
            [_words(("a", "b"), trial="t1"), _words(("b", "a"), trial="t2")],
            ignore_index=True,
        )
        raw_fix = pd.concat(
            [_fixations(["a"], trial="t1"), _fixations(["a"], trial="t2")],
            ignore_index=True,
        )
        _words_out, fixations = _quiet_load(raw_words, raw_fix)
        # 'a' is t1's first word and t2's second.
        assert fixations["word_id"].tolist() == [1.0, 2.0]
        assert fixations["x"].tolist() == [25.0, 125.0]

    def test_a_key_the_trial_does_not_list_is_no_word(self):
        """Never a near spelling, never the first box with no id: pandas
        joins NaN to NaN, so a missing key must stay out of the lookup."""
        with pytest.warns(UserWarning, match=r"2 of 3 Word IDs name no word") as said:
            _words_out, fixations = _load(
                _words(), _fixations(["Hello_1", "hello_1", "nope"])
            )
        assert "'hello_1', 'nope'" in str(said[0].message)
        assert fixations["word_id"].isna().tolist() == [False, True, True]
        assert fixations["x"].isna().tolist() == [False, True, True]

    def test_a_blank_fixation_id_stays_blank(self):
        _words_out, fixations = _quiet_load(_words(), _fixations(["big_2", None]))
        assert fixations["word_id"].isna().tolist() == [False, True]

    def test_stimulus_level_words_are_keyed_per_reader(self):
        """A Words table with no reader is copied onto each reading, keys and
        numbers alike."""
        raw_fix = pd.concat(
            [
                _fixations(["big_2"], reader="r1"),
                _fixations(["world_3"], reader="r2"),
            ],
            ignore_index=True,
        )
        word_schema = {**WORD_SCHEMA, "participant": None}
        _words_out, fixations = _quiet_load(
            _words().drop(columns="reader"), raw_fix, word_schema=word_schema
        )
        assert fixations["word_id"].tolist() == [2.0, 3.0]
        assert fixations["x"].tolist() == [125.0, 225.0]

    def test_keys_restarting_per_screen_find_their_screens_box(self):
        raw_words = pd.concat(
            [
                _words(("w1", "w2")).assign(page="p1"),
                _words(("w1", "w2")).assign(page="p2", y=200.0),
            ],
            ignore_index=True,
        )
        raw_fix = _fixations(["w2", "w1"], page=["p1", "p2"])
        _words_out, fixations = _quiet_load(
            raw_words,
            raw_fix,
            word_schema={**WORD_SCHEMA, "screen_id": "page"},
            fixation_schema={**FIX_SCHEMA, "screen_id": "page"},
        )
        assert fixations["x"].tolist() == [125.0, 25.0]
        assert fixations["y"].tolist() == [10.0, 210.0]

    def test_recorded_positions_stand_beside_text_ids(self):
        _words_out, fixations = _quiet_load(
            _words(),
            _fixations(["big_2", "world_3"], fx=[110.0, 230.0], fy=[5.0, 5.0]),
            fixation_schema={**FIX_SCHEMA, "x": "fx", "y": "fy"},
        )
        assert fixations["x"].tolist() == [110.0, 230.0]
        assert fixations["word_id"].tolist() == [2.0, 3.0]


class TestTextAgainstNumbers:
    """A text id never names a numbered word, nor a number a text-keyed one:
    either would be a guess."""

    def test_text_fixation_ids_against_numeric_words_are_refused_without_xy(self):
        with pytest.raises(data_module.UnplacedFixationsError, match="are text"):
            _load(_words((1, 2, 3)), _fixations(["w1", "w2"]))

    def test_numeric_fixation_ids_against_text_words_are_refused_without_xy(self):
        with pytest.raises(
            data_module.UnplacedFixationsError, match="Word IDs are numbers"
        ):
            _load(_words(), _fixations([1, 2]))

    def test_with_xy_numeric_ids_are_set_aside_for_the_geometry(self):
        """The numbers are not the words' places, so they are not used; the
        boxes the fixations fall in decide their words."""
        with pytest.warns(UserWarning, match="so they are not used"):
            words, fixations = _load(
                _words(),
                _fixations([3, 1], fx=[125.0, 225.0], fy=[5.0, 5.0]),
                fixation_schema={**FIX_SCHEMA, "x": "fx", "y": "fy"},
            )
        assert fixations["word_id"].isna().all()
        assigned = measures.assign_fixations_to_words(fixations, words)
        assert assigned["word_id"].tolist() == [2.0, 3.0]

    def test_with_xy_text_ids_against_numbers_are_not_used(self):
        with pytest.warns(UserWarning, match="text ID never names a numbered word"):
            words, fixations = _load(
                _words((1, 2, 3)),
                _fixations(["w3", "w1"], fx=[225.0, 25.0], fy=[5.0, 5.0]),
                fixation_schema={**FIX_SCHEMA, "x": "fx", "y": "fy"},
            )
        assert fixations["word_id"].isna().all()
        assigned = measures.assign_fixations_to_words(fixations, words)
        assert assigned["word_id"].tolist() == [3.0, 1.0]

    def test_no_fixation_naming_a_word_is_refused_without_xy(self):
        with pytest.raises(data_module.UnplacedFixationsError) as raised:
            _load(_words(), _fixations(["a1", "a2"]))
        message = str(raised.value)
        assert message.startswith(
            "Fixations: no fixation's Word ID (e.g. 'a1', 'a2') names a word"
        )
        assert "'Hello_1', 'big_2'" in message
        assert "Map the fixations' X and Y" in message

    def test_text_fixation_ids_with_no_words_table_are_refused(self):
        with pytest.raises(data_module.UnplacedFixationsError, match="no Words"):
            api.load_scanpath_data(
                fixations=_fixations(["w1"]),
                fixation_schema=FIX_SCHEMA,
                names="canonical",
            )


class TestConsumersLineUp:
    """The numeric consumers read the derived `word_id` unchanged."""

    @pytest.fixture
    def pair(self):
        return _quiet_load(
            _words(("w1", "w2", "w3")),
            _fixations(["w1", "w3", "w2", "w3"]),
        )

    def test_measures_attach_to_the_fixated_words(self, pair):
        words, fixations = pair
        per_word = measures.compute_per_word_measures(fixations, words)
        counts = dict(zip(per_word[WORD_KEY], per_word["n_fixations"]))
        assert counts == {"w1": 1, "w2": 1, "w3": 2}

    def test_the_row_order_is_the_reading_order(self, pair):
        """w3 → w2 is a regression: the numbers order the words as the Words
        table lists them."""
        _, fixations = pair
        enriched = measures.enrich_fixations(fixations)
        assert enriched["is_regression"].tolist() == [False, False, True, False]

    def test_heatmap_keys_join_the_word_boxes(self, pair):
        words, fixations = pair
        values, *_ = plots._comparison_word_heatmap_data(
            [(words, fixations)],
            metric="count",
            heatmap_color_range=None,
            heatmap_norm="Linear",
        )
        box_keys = set(plots._word_id_keys(words["word_id"]))
        assert set(values[0]) <= box_keys
        assert values[0] == {"1": 1.0, "2": 1.0, "3": 2.0}

    def test_the_fixation_hover_names_the_word_by_its_own_id(self, pair):
        words, fixations = pair
        head = plots._fixation_hover_head(
            fixations, ["order_in_trial", "word_id"], words
        )
        assert head.iloc[1] == "Fixation 2 · assigned to “w3” (w3)"

    def test_redacted_text_takes_the_text_ids_with_it(self, pair):
        """`Hello_3` spells its word, so a figure that masks the words does
        not name them by it either."""
        words, fixations = pair
        redacted = plots.redact_word_text(words)
        assert WORD_KEY not in redacted.columns
        head = plots._fixation_hover_head(fixations, ["word_id"], redacted)
        assert "w3" not in head.iloc[1] and "word 3" in head.iloc[1]

    def test_the_word_hover_shows_the_text_id(self, pair):
        words, _fixations_out = pair
        customdata, template = plots._hover_payload(
            words, ["text", "word_id"], table="words"
        )
        assert "Word ID: %{customdata[1]}" in template
        assert customdata[:, 1].tolist() == ["w1", "w2", "w3"]


class TestWhatTheUserSees:
    def test_the_text_ids_keep_the_files_column_name(self):
        words, fixations = _quiet_load(_words(), _fixations(["big_2"]), names="source")
        assert words["ia"].tolist() == ["Hello_1", "big_2", "world_3"]
        assert fixations["fix_ia"].tolist() == ["big_2"]
        # The numbers are the app's, under their own name.
        assert words["word_id"].tolist() == [1.0, 2.0, 3.0]
        assert fixations["word_id"].tolist() == [2.0]

    def test_the_column_map_says_which_is_which(self):
        data = _quiet_load(_words(), _fixations(["big_2"]))
        words_map = data.column_names["words"]
        assert words_map.label(WORD_KEY) == "ia"
        assert words_map.field_label(WORD_KEY) == "Word ID"
        assert words_map.to_canonical("ia") == WORD_KEY
        assert words_map.kind_of("word_id") == "generated"
        assert words_map.label("word_id") == "Word # (computed)"
        assert words_map.export_headers([WORD_KEY, "word_id"]) == {WORD_KEY: "ia"}
        assert data.column_names["fixations"].label(WORD_KEY) == "fix_ia"

    def test_a_text_id_column_is_not_reported_as_unreadable_numbers(self):
        raw = _fixations(["w1", "w2"])
        assert data_module.numeric_parse_issues(raw, FIX_SCHEMA, table="F") == []
        assert data_module.wrong_column_note(raw, "fix_ia", "word_id") == ""

    def test_a_mostly_text_column_with_a_number_still_says_so(self):
        raw = _fixations(["w1", "w2", "3"])
        issues = data_module.numeric_parse_issues(raw, FIX_SCHEMA, table="F")
        assert issues and "read as text only when none of its values" in issues[0]


class TestLoadingItAgain:
    def test_the_apps_own_tables_load_again_with_their_keys(self):
        """`word_key` is proposed first, so a table the app wrote keeps its
        ids and numbers."""
        words, fixations = _quiet_load(_words(), _fixations(["world_3", "big_2"]))
        again = api.load_scanpath_data(words, fixations, names="canonical")
        assert again.words[WORD_KEY].tolist() == words[WORD_KEY].tolist()
        assert again.words["word_id"].tolist() == words["word_id"].tolist()
        assert again.fixations["word_id"].tolist() == [3.0, 2.0]

    def test_an_edit_remaps_the_stored_keys(self):
        """✏️ Edit dataset seeds the Word ID with the stored keys
        (`dataset_editor._remap_proposed`), re-numbers the words and matches the
        fixations again — the same numbers, the same keys."""
        from scanpath_studio.ui.dataset_editor import (
            _FIX_REMAP_CANON,
            _WORD_REMAP_CANON,
            _remap_proposed,
        )

        words, fixations = _quiet_load(_words(), _fixations(["world_3", "big_2"]))
        word_schema = _remap_proposed(WORD_SCHEMA, words.columns, _WORD_REMAP_CANON)
        fixation_schema = _remap_proposed(
            FIX_SCHEMA, fixations.columns, _FIX_REMAP_CANON
        )
        assert word_schema["word_id"] == fixation_schema["word_id"] == WORD_KEY
        remapped_words = data_module.remap_normalized_frame(
            words, word_schema, kind="words"
        ).frame
        remapped_fix = data_module.remap_normalized_frame(
            fixations, fixation_schema, kind="fixations"
        ).frame
        words_again, fixations_again = harmonize_frames(remapped_words, remapped_fix)
        assert words_again["word_id"].tolist() == words["word_id"].tolist()
        assert fixations_again["word_id"].tolist() == [3.0, 2.0]
        assert fixations_again[WORD_KEY].tolist() == ["world_3", "big_2"]

    @staticmethod
    def _save_fixations_only(stored, pending_fix):
        """Press ✅ Save changes (`dataset_editor._apply_remap`) on a dataset with no
        Words table."""
        import streamlit as st

        entry = {
            "words": pd.DataFrame(),
            "fixations": stored,
            "raw_gaze": pd.DataFrame(),
            "schemas": {"fixations": {**FIX_SCHEMA, "x": "fx", "y": "fy"}},
        }
        st.session_state.clear()
        st.session_state["data_source_choice"] = "study"
        st.session_state["_datasets"] = {"study": entry}
        st.session_state["_remap_pending_schemas"] = {"fixations": pending_fix}
        st.session_state["_remap_added_tables"] = []
        dataset_editor._apply_remap()
        return (
            st.session_state.get("_remap_problems"),
            st.session_state["_datasets"]["study"],
        )

    @staticmethod
    def _stored_fixations_only():
        return api.load_scanpath_data(
            fixations=_fixations(
                [1, 2], fx=[10.0, 20.0], fy=[0.0, 0.0], lbl=["w1", "w2"]
            ),
            fixation_schema={**FIX_SCHEMA, "x": "fx", "y": "fy"},
            keep_columns=["lbl"],
            names="canonical",
        ).fixations

    def test_an_edit_leaving_a_fixations_only_table_unplaceable_is_refused(self):
        """With no Words table nothing harmonizes the save, but a Word ID moved
        onto text, with X and Y cleared, still places no fixation — refused
        like the add screen refuses it, and nothing is saved."""
        stored = self._stored_fixations_only()
        problems, saved = self._save_fixations_only(
            stored,
            {
                "participant": "participant_id",
                "trial": "trial_id",
                "word_id": "lbl",
                "duration": "duration_ms",
                "x": None,
                "y": None,
            },
        )
        assert problems and "fixations" in problems
        assert "no Words table" in problems["fixations"][0]
        assert saved["fixations"] is stored

    def test_an_edit_keeping_the_positions_saves(self):
        stored = self._stored_fixations_only()
        problems, saved = self._save_fixations_only(
            stored,
            {
                "participant": "participant_id",
                "trial": "trial_id",
                "word_id": "lbl",
                "duration": "duration_ms",
                "x": "x",
                "y": "y",
            },
        )
        assert not problems
        assert saved["fixations"][WORD_KEY].tolist() == ["w1", "w2"]
        assert saved["fixations"]["x"].tolist() == [10.0, 20.0]

    def test_an_edit_to_numeric_ids_drops_the_stored_keys(self):
        """A `word_key` left over from the old mapping would match fixations
        by ids the new one no longer names."""
        words, _fixations_out = _quiet_load(_words(), _fixations(["big_2"]))
        stored = words.assign(numbers=[10, 20, 30])
        schema = {
            "participant": "participant_id",
            "trial": "trial_id",
            "word_id": "numbers",
            "text": "text",
            "x": "x",
            "y": "y",
            "width": "width",
            "height": "height",
        }
        remapped = data_module.remap_normalized_frame(
            stored, schema, kind="words"
        ).frame
        assert WORD_KEY not in remapped.columns
        assert remapped["word_id"].tolist() == [10, 20, 30]


class TestNumericIdsAreUnchanged:
    def test_numeric_ids_carry_no_key_and_read_as_numbers(self):
        words, fixations = _quiet_load(_words((5, 7, 9)), _fixations([9, 5]))
        assert WORD_KEY not in words.columns
        assert WORD_KEY not in fixations.columns
        assert words["word_id"].tolist() == [5, 7, 9]
        assert fixations["word_id"].tolist() == [9, 5]
        assert fixations["x"].tolist() == [225.0, 25.0]

    def test_the_demo_loads_without_keys_or_new_rewrites(self):
        raw_words, raw_fix = data_module.load_sample_data()
        words, fixations, _join, rewrites = harmonize_frames_reporting(
            normalize(
                TableKind.WORDS, raw_words, data_module.propose_word_schema(raw_words)
            ).frame,
            normalize(
                TableKind.FIXATIONS,
                raw_fix,
                data_module.propose_fixation_schema(raw_fix),
            ).frame,
        )
        assert WORD_KEY not in words.columns and WORD_KEY not in fixations.columns
        assert rewrites == ()

    def test_the_numeric_map_has_no_key_entry(self):
        data = _quiet_load(_words((1, 2, 3)), _fixations([2]))
        assert WORD_KEY not in data.column_names["words"].entries
        assert data.column_names["words"].label("word_id") == "ia"

    def test_a_map_without_a_word_id_source_ignores_the_key_rewrite(self):
        names = ColumnNames().with_rewrites("words", [("words", WORD_KEY, ", x")])
        assert names.entries == {}


class TestTheCommandLine:
    """`render` loads through `api.load_scanpath_data`, so it reads text ids
    the same way."""

    @staticmethod
    def _files(tmp_path, words, fixations):
        words_csv, fix_csv = tmp_path / "words.csv", tmp_path / "fixations.csv"
        words.to_csv(words_csv, index=False)
        fixations.to_csv(fix_csv, index=False)
        return [
            "render",
            "--words",
            str(words_csv),
            "--fixations",
            str(fix_csv),
            "--word-schema",
            json.dumps(WORD_SCHEMA),
            "--fixation-schema",
            json.dumps(FIX_SCHEMA),
        ]

    def test_render_draws_text_keyed_fixations(self, tmp_path):
        args = self._files(tmp_path, _words(), _fixations(["big_2", "world_3"]))
        out = tmp_path / "out.html"
        cli.main([*args, "-o", str(out)])
        assert out.exists() and out.stat().st_size > 0

    def test_render_refuses_text_ids_that_name_no_word(self, tmp_path):
        args = self._files(tmp_path, _words((1, 2, 3)), _fixations(["w1"]))
        with pytest.raises(SystemExit) as raised:
            cli.main([*args, "-o", str(tmp_path / "out.html")])
        said = str(raised.value)
        assert "the Word IDs are text (e.g. 'w1')" in said
        assert "--fixation-schema" in said


def test_explicit_word_order_preserves_numeric_ids_for_matching_and_round_trips():
    words, fixations = _load(
        _words((10, 30, 20)).assign(position=[1, 2, 3]),
        _fixations([10, 30, 20]),
        word_schema={**WORD_SCHEMA, "word_order": "position"},
    )
    assert (
        words[WORD_KEY].tolist() == fixations[WORD_KEY].tolist() == ["10", "30", "20"]
    )
    assert words["word_id"].tolist() == fixations["word_id"].tolist() == [1, 2, 3]
    assert not measures.enrich_fixations(fixations)["is_regression"].any()
    reopened = api.load_scanpath_data(
        data_module.shareable_frame(words, table="words"),
        data_module.shareable_frame(fixations, table="fixations"),
        names="canonical",
    )
    assert reopened.words["word_order"].tolist() == [1, 2, 3]
    assert reopened.fixations["word_id"].tolist() == [1, 2, 3]
    assert reopened.fixations[WORD_KEY].tolist() == ["10", "30", "20"]


@pytest.mark.parametrize("positions", [[1, 1, 3], [1, 2, None], [1, 2, 2.5]])
def test_an_ambiguous_word_order_is_reported(positions):
    with pytest.raises(ValueError, match="Word order"):
        _load(
            _words().assign(position=positions),
            _fixations(["big_2"]),
            word_schema={**WORD_SCHEMA, "word_order": "position"},
        )


def test_row_order_keeps_mixed_keys_and_handles_a_numeric_subset():
    words = _words(["01", "1", "w3"])
    schema = {**WORD_SCHEMA, "word_order": "@rows"}
    mapped, fixations = _quiet_load(words, _fixations(["1", "01"]), word_schema=schema)
    assert mapped[WORD_KEY].tolist() == ["01", "1", "w3"]
    assert fixations["word_id"].tolist() == [2, 1]
    assert fixations[WORD_KEY].tolist() == ["1", "01"]
    assert mapped["word_order"].tolist() == [1, 2, 3]


def test_row_order_handles_mixed_fixation_keys_and_reopens():
    w, f = _quiet_load(
        _words(["w1", "2", "w3"]),
        _fixations(["2", "w1", "w3"]),
        word_schema={**WORD_SCHEMA, "word_order": "@rows"},
    )
    assert w[WORD_KEY].tolist() == ["w1", "2", "w3"]
    assert f[WORD_KEY].tolist() == ["2", "w1", "w3"]
    assert f["word_id"].tolist() == [2, 1, 3]
    again = api.load_scanpath_data(
        data_module.shareable_frame(w, table="words"),
        data_module.shareable_frame(f, table="fixations"),
        names="canonical",
    )
    assert again.fixations["word_id"].tolist() == [2, 1, 3]


def test_a_position_column_alone_does_not_change_automatic_order():
    words = _words([10, 30, 20]).assign(word_order=[1, 2, 3])
    assert data_module.propose_word_schema(words).get("word_order") is None
    _, automatic = _quiet_load(words, _fixations([10, 30, 20]))
    assert automatic["word_id"].tolist() == [10, 30, 20]
    _, manual = _quiet_load(
        words,
        _fixations([10, 30, 20]),
        word_schema={**WORD_SCHEMA, "word_order": "@rows"},
    )
    assert manual["word_id"].tolist() == [1, 2, 3]


def test_explicit_row_order_is_local_to_the_reading_and_screen():
    rows = []
    gaze = []
    for reader, page, ids in [
        ("A", "one", [10, 20, 30]),
        ("B", "one", [30, 20, 10]),
        ("B", "two", [20, 30, 10]),
    ]:
        rows.append(_words(ids, reader=reader).assign(page=page))
        gaze.append(_fixations(ids, reader=reader).assign(page=page))
    words, fixations = _quiet_load(
        pd.concat(rows),
        pd.concat(gaze),
        word_schema={**WORD_SCHEMA, "screen_id": "page", "word_order": "@rows"},
        fixation_schema={**FIX_SCHEMA, "screen_id": "page"},
    )
    assert words["word_order"].tolist() == [1, 2, 3] * 3
    assert fixations["word_id"].tolist() == [1, 2, 3] * 3
    assert not measures.enrich_fixations(fixations.reset_index(drop=True))[
        "is_regression"
    ].any()


@pytest.mark.parametrize(
    ("choice", "positions"), [("@rows", [1, 2, 3]), ("pos", [3, 1, 2])]
)
def test_edit_and_share_keep_manual_word_order(choice, positions):
    from scanpath_studio.dataio.column_names import source_schema

    schema = {**WORD_SCHEMA, "word_order": choice}
    loaded = _quiet_load(
        _words([10, 30, 20]).assign(pos=[3, 1, 2]),
        _fixations([10, 30, 20]),
        word_schema=schema,
    )
    words, fixations = loaded
    word_map = dataset_editor._remap_proposed(
        schema, words.columns, dataset_editor._WORD_REMAP_CANON
    )
    fix_map = dataset_editor._remap_proposed(
        FIX_SCHEMA, fixations.columns, dataset_editor._FIX_REMAP_CANON
    )
    original, unresolved = source_schema(word_map, loaded.column_names["words"])
    assert original["word_order"] == choice
    assert "word_order" not in unresolved
    remapped = data_module.remap_normalized_frame(words, word_map, kind="words").frame
    events = data_module.remap_normalized_frame(
        fixations, fix_map, kind="fixations"
    ).frame
    again, events = harmonize_frames(remapped, events)
    assert again["word_id"].tolist() == events["word_id"].tolist() == positions
    assert again[WORD_KEY].tolist() == events[WORD_KEY].tolist() == ["10", "30", "20"]


@pytest.mark.parametrize("order", ["@rows", "position"])
@pytest.mark.parametrize("extension", ["csv", "xlsx"])
def test_manual_order_matches_literal_ids_before_file_type_inference(
    tmp_path, order, extension
):
    paths = [tmp_path / f"{table}.{extension}" for table in ("words", "fixations")]
    frames = [
        _words(["01", "1", "03"]).assign(position=[1, 2, 3]),
        _fixations(["1", "01"]),
    ]
    for path, frame in zip(paths, frames, strict=True):
        if extension == "csv":
            frame.to_csv(path, index=False)
        else:
            frame.to_excel(path, index=False)
    words, fixations = _quiet_load(
        *paths, word_schema={**WORD_SCHEMA, "word_order": order}
    )
    assert words[WORD_KEY].tolist() == ["01", "1", "03"]
    assert fixations[WORD_KEY].tolist() == ["1", "01"]
    assert fixations["word_id"].tolist() == [2, 1]


def test_editing_automatic_order_rereads_literal_word_ids_in_both_tables(tmp_path):
    from scanpath_studio.dataio.source_tables import (
        KEPT_UPLOAD_KEY,
        convert_pair,
        read_kept,
    )

    words, fixations = tmp_path / "words.csv", tmp_path / "fixations.csv"
    _words(["01", "1"]).to_csv(words, index=False)
    _fixations(["1", "01"]).to_csv(fixations, index=False)
    kept = api._kept_files(
        {
            TableKind.WORDS: (words, WORD_SCHEMA),
            TableKind.FIXATIONS: (fixations, FIX_SCHEMA),
        },
        None,
        None,
    )[KEPT_UPLOAD_KEY]
    edited = {
        TableKind.WORDS: {**WORD_SCHEMA, "word_order": "@rows"},
        TableKind.FIXATIONS: FIX_SCHEMA,
    }
    pair = convert_pair(read_kept(kept, edited), edited)
    assert pair.fixations["word_id"].tolist() == [2, 1]


def test_upload_rereads_the_chosen_word_ids_when_switching_to_row_order(monkeypatch):
    import io

    import streamlit as st

    from scanpath_studio.ui import uploads

    state = {"col_map_words_word_id": "ia", "col_map_fixations_word_id": "fix_ia"}
    monkeypatch.setattr(st, "session_state", state)
    for kind, frame, field in (
        ("words", _words(["01", "1"]), "ia"),
        ("fixations", _fixations(["01", "1"]), "fix_ia"),
    ):
        file = io.BytesIO(frame.to_csv(index=False).encode())
        file.name = f"{kind}.csv"
        state["col_map_words_word_order"] = "@rows"
        result = uploads._read_upload(file, f"col_map_{kind}", multi=False, kind=kind)
        assert result[field].tolist() == ["01", "1"]
