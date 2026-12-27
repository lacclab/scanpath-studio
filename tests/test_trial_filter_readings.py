"""A trial filter decides each *reading*, from the table that has its field.

A condition such as ``difficulty_level`` may be on the Words table only, the
Fixations table only, or both. Filtering each table by its own column would,
with the field on Words alone, make **Adv** drop the Ele word rows but keep the
Ele fixations — and the trial pool, built from every table, would keep offering
the Ele reading. So each condition is resolved to ``(participant_id, trial_id)``
readings once, and that answer narrows every table; readings the two tables
disagree on are left out and reported.
"""

from __future__ import annotations

import pandas as pd
import pytest

from scanpath_studio import api
from scanpath_studio.dataio.data import (
    TEXT_ID_MAPPED,
    distinct_key_codes,
    filter_trials,
    frames_held,
    raw_gaze_in_pool,
    select_trials,
    trial_filter_conflict_note,
    vouch_for_frames,
)
from scanpath_studio.dataio.trial_filters import Membership, TrialFilters
from tests.conftest import APP_SCRIPT, editor_key


def _readings(frame: pd.DataFrame) -> list[tuple[str, str]]:
    return sorted(set(zip(frame["participant_id"], frame["trial_id"])))


def _words(**extra) -> pd.DataFrame:
    """Two readings, two words each: Adv read by p_adv, Ele by p_ele."""
    return pd.DataFrame(
        {
            "participant_id": ["p_adv", "p_adv", "p_ele", "p_ele"],
            "trial_id": ["adv", "adv", "ele", "ele"],
            "word_id": [0, 1, 0, 1],
            **extra,
        }
    )


def _fixations(**extra) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "participant_id": ["p_adv", "p_adv", "p_ele", "p_ele"],
            "trial_id": ["adv", "adv", "ele", "ele"],
            "duration_ms": [100, 100, 300, 300],
            **extra,
        }
    )


LEVELS = ["Adv", "Adv", "Ele", "Ele"]


class TestTheFieldNarrowsEveryTable:
    def test_a_field_on_the_words_table_only(self):
        """Choosing Adv drops Ele's fixations as well as its words."""
        w, f = filter_trials(
            _words(difficulty_level=LEVELS),
            _fixations(),
            metadata={"difficulty_level": {"Adv"}},
        )
        assert _readings(w) == [("p_adv", "adv")]
        assert _readings(f) == [("p_adv", "adv")]

    def test_a_field_on_the_fixations_table_only(self):
        w, f = filter_trials(
            _words(),
            _fixations(difficulty_level=LEVELS),
            metadata={"difficulty_level": {"Ele"}},
        )
        assert _readings(w) == [("p_ele", "ele")]
        assert _readings(f) == [("p_ele", "ele")]

    def test_a_numeric_range_on_one_table(self):
        w, f = filter_trials(
            _words(score=[0.2, 0.2, 0.9, 0.9]),
            _fixations(),
            ranges={"score": (0.0, 0.5)},
        )
        assert _readings(w) == _readings(f) == [("p_adv", "adv")]

    def test_trial_ids_reused_across_participants(self):
        """Two readers' trial ``t``: the reading is the pair, not the trial id."""
        words = pd.DataFrame(
            {
                "participant_id": ["p1", "p2"],
                "trial_id": ["t", "t"],
                "difficulty_level": ["Adv", "Ele"],
            }
        )
        fixations = pd.DataFrame(
            {"participant_id": ["p1", "p1", "p2"], "trial_id": ["t", "t", "t"]}
        )
        w, f = filter_trials(words, fixations, metadata={"difficulty_level": {"Adv"}})
        assert _readings(w) == _readings(f) == [("p1", "t")]
        assert len(f) == 2

    def test_a_reading_only_the_other_table_has_is_unknown(self):
        """A category never matches a missing value; a range keeps one."""
        words = _words(difficulty_level=LEVELS, score=[0.2, 0.2, 0.9, 0.9])
        fixations = pd.concat(
            [
                _fixations(),
                pd.DataFrame(
                    {
                        "participant_id": ["p_x"],
                        "trial_id": ["fix_only"],
                        "duration_ms": [50],
                    }
                ),
            ],
            ignore_index=True,
        )
        _, f = filter_trials(words, fixations, metadata={"difficulty_level": {"Adv"}})
        assert _readings(f) == [("p_adv", "adv")]
        _, f = filter_trials(words, fixations, ranges={"score": (0.0, 0.5)})
        assert _readings(f) == [("p_adv", "adv"), ("p_x", "fix_only")]
        _, f = filter_trials(
            words, fixations, ranges={"score": (0.0, 0.5)}, drop_unknown=["score"]
        )
        assert _readings(f) == [("p_adv", "adv")]

    def test_nothing_dropped_hands_back_the_frames_themselves(self):
        words, fixations = _words(difficulty_level=LEVELS), _fixations()
        w, f = filter_trials(
            words, fixations, metadata={"difficulty_level": {"Adv", "Ele"}}
        )
        assert w is words and f is fixations

    def test_a_column_neither_table_has_is_ignored(self):
        words, fixations = _words(), _fixations()
        result = select_trials(words, fixations, metadata={"nope": {"x"}})
        assert result.words is words and result.fixations is fixations
        assert result.selection is None


class TestDisagreement:
    def test_a_reading_the_tables_disagree_on_is_left_out_and_reported(self):
        """Words say p_adv's reading is Adv, Fixations say Ele: neither wins."""
        result = select_trials(
            _words(difficulty_level=LEVELS),
            _fixations(difficulty_level=["Ele"] * 4),
            metadata={"difficulty_level": {"Adv"}},
        )
        assert result.words.empty and result.fixations.empty
        assert result.conflicts == {"difficulty_level": (("p_adv", "adv"),)}
        note = trial_filter_conflict_note(result.conflicts)
        assert "1 trial" in note and "p_adv · adv" in note
        assert "Words table" in note and "Fixations table" in note

    def test_a_selection_with_both_values_keeps_it(self):
        result = select_trials(
            _words(difficulty_level=LEVELS),
            _fixations(difficulty_level=["Ele"] * 4),
            metadata={"difficulty_level": {"Adv", "Ele"}},
        )
        assert result.conflicts == {}
        assert len(_readings(result.fixations)) == 2

    def test_a_fallback_text_id_gives_way_to_a_mapped_one(self):
        """With no Text ID mapped, a table's ``text_id`` is its trial id. That
        is not a text, so it does not contradict the Words table's real one."""
        words = _words(text_id=["passage"] * 4).assign(**{TEXT_ID_MAPPED: True})
        fixations = _fixations(text_id=["adv", "adv", "ele", "ele"]).assign(
            **{TEXT_ID_MAPPED: False}
        )
        result = select_trials(words, fixations, metadata={"text_id": {"passage"}})
        assert result.conflicts == {}
        assert len(_readings(result.fixations)) == 2


class TestReadingCodes:
    """`distinct_key_codes`, which the filters, the groups and the pool share."""

    def test_rows_point_at_their_reading_spelled_as_strings(self):
        frame = pd.DataFrame({"participant_id": [1, "1", 2], "trial_id": ["a"] * 3})
        codes, keys = distinct_key_codes(frame)
        assert list(keys) == [("1", "a"), ("2", "a")]
        assert [keys[c] for c in codes] == [("1", "a"), ("1", "a"), ("2", "a")]

    def test_a_registered_frame_is_grouped_once(self):
        frame = _fixations()
        vouch_for_frames(frame)
        first = distinct_key_codes(frame)
        assert distinct_key_codes(frame)[0] is first[0]
        # Another frame, even one made from it, is never served its codes.
        other = frame.iloc[:2]
        assert len(distinct_key_codes(other)[1]) == 1

    def test_a_frame_edited_between_two_held_calls_gets_its_new_keys(self):
        frame = pd.DataFrame({"participant_id": ["a", "b"], "trial_id": ["1", "1"]})
        with frames_held(frame):
            distinct_key_codes(frame)
        frame["participant_id"] = ["x", "y"]
        with frames_held(frame):
            assert list(distinct_key_codes(frame)[1]) == [("x", "1"), ("y", "1")]

    def test_a_hold_leaves_no_codes_behind(self):
        from scanpath_studio.dataio import data

        frame = pd.DataFrame({"participant_id": ["a", "b"], "trial_id": ["1", "1"]})
        with frames_held(frame):
            distinct_key_codes(frame)
            assert any(key[0] == id(frame) for key in data._KEY_CODES_MEMO)
        assert not any(key[0] == id(frame) for key in data._KEY_CODES_MEMO)

    def test_any_other_frame_edited_in_place_gets_its_new_keys(self):
        frame = pd.DataFrame({"participant_id": ["a", "b"], "trial_id": ["1", "1"]})
        distinct_key_codes(frame)
        frame["participant_id"] = ["x", "y"]
        assert list(distinct_key_codes(frame)[1]) == [("x", "1"), ("y", "1")]


class TestRawGaze:
    def _samples(self) -> pd.DataFrame:
        return pd.DataFrame(
            {
                "participant_id": ["p_adv", "p_ele", "p_s"],
                "trial_id": ["adv", "ele", "samples_only"],
                "x": [1.0, 2.0, 3.0],
                "y": [1.0, 2.0, 3.0],
            }
        )

    def _kept(self, words, fixations, **filters):
        result = select_trials(words, fixations, **filters)
        return _readings(
            raw_gaze_in_pool(
                self._samples(),
                words,
                fixations,
                result.words,
                result.fixations,
                keep_unknown=result.selection.keeps_unknown,
            )
        )

    def test_a_category_leaves_out_a_samples_only_trial(self):
        """Its samples cannot say it is Adv, so it is not."""
        kept = self._kept(
            _words(difficulty_level=LEVELS),
            _fixations(),
            metadata={"difficulty_level": {"Adv"}},
        )
        assert kept == [("p_adv", "adv")]

    def test_a_range_keeps_a_samples_only_trial(self):
        kept = self._kept(
            _words(score=[0.2, 0.2, 0.9, 0.9]),
            _fixations(),
            ranges={"score": (0.0, 0.5)},
        )
        assert kept == [("p_adv", "adv"), ("p_s", "samples_only")]


# -----------------------------------------------------------------------------
# The app: the trial picker offers only what the filter keeps.
# -----------------------------------------------------------------------------


def _loaded(words_levels=None, fixation_levels=None):
    words = pd.DataFrame(
        {
            "participant_id": ["p_adv", "p_adv", "p_ele", "p_ele"],
            "trial_id": ["adv", "adv", "ele", "ele"],
            "word_id": [0, 1, 0, 1],
            "text": ["hello", "world", "hello", "world"],
            "x": [0, 100, 0, 100],
            "y": [0, 0, 0, 0],
            "width": [90, 90, 90, 90],
            "height": [20, 20, 20, 20],
        }
    )
    fixations = pd.DataFrame(
        {
            "participant_id": ["p_adv", "p_adv", "p_ele", "p_ele"],
            "trial_id": ["adv", "adv", "ele", "ele"],
            "x": [5, 105, 5, 105],
            "y": [5, 5, 5, 5],
            "duration_ms": [100, 100, 300, 300],
        }
    )
    if words_levels is not None:
        words["difficulty_level"] = words_levels
    if fixation_levels is not None:
        fixations["difficulty_level"] = fixation_levels
    return api.load_scanpath_data(words, fixations, names="canonical")


@pytest.mark.timeout(240)
class TestTheApp:
    NAME = "Two tables"

    def _open(self, words, fixations, selection):
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
        at.session_state["_datasets"] = {
            self.NAME: {
                "words": words,
                "fixations": fixations,
                "raw_gaze": pd.DataFrame(),
                "filter_fields": ["difficulty_level"],
                "composite_trial_columns": [],
            }
        }
        at.session_state["data_source_choice"] = self.NAME
        at.run()
        assert not at.exception, at.exception
        at.session_state["filter_difficulty_level"] = selection
        at.session_state["_trial_filters"] = TrialFilters(
            (
                Membership(
                    "difficulty_level",
                    frozenset(selection),
                    ("filter_difficulty_level",),
                ),
            )
        )
        at.run()
        assert not at.exception, at.exception
        return at

    @pytest.mark.parametrize("owner", ["words", "fixations"])
    def test_choosing_adv_leaves_only_the_adv_reading(self, owner):
        levels = ["Adv", "Adv", "Ele", "Ele"]
        words, fixations = _loaded(
            words_levels=levels if owner == "words" else None,
            fixation_levels=levels if owner == "fixations" else None,
        )
        at = self._open(words, fixations, ["Adv"])
        options = [
            str(o) for o in at.selectbox(key=editor_key(at, "single_trial_id")).options
        ]
        assert any("adv" in o for o in options)
        assert not any("ele" in o for o in options), options

    def test_a_disagreement_is_said_on_the_page(self):
        words, fixations = _loaded(
            words_levels=["Adv", "Adv", "Ele", "Ele"],
            fixation_levels=["Ele", "Ele", "Ele", "Ele"],
        )
        at = self._open(words, fixations, ["Ele"])
        text = " ".join(w.value for w in at.warning)
        assert "in the Words table than in the Fixations table" in text
        assert "p_adv · adv" in text
        options = [
            str(o) for o in at.selectbox(key=editor_key(at, "single_trial_id")).options
        ]
        assert not any("adv" in o for o in options), options


@pytest.mark.parametrize("primary_fields", [[], ["difficulty_level"]])
def test_compare_uses_its_own_condition_fields(primary_fields):
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.shared.session_keys import COMPARE_SOURCE_STATE_KEY
    from tests.conftest import rendered_keys

    def dataset(fields, levels=None):
        words, fixations = _loaded(LEVELS, levels)
        return dict(
            words=words,
            fixations=fixations,
            raw_gaze=pd.DataFrame(),
            filter_fields=fields,
            composite_trial_columns=[],
        )

    at = AppTest.from_file(APP_SCRIPT, default_timeout=90)
    at.session_state["_datasets"] = {
        "Alpha": dataset(primary_fields),
        "Bravo": dataset(["difficulty_level"], ["Ele"] * 4),
    }
    at.session_state["data_source_choice"] = "Alpha"
    at.session_state["single_compare_toggle"] = True
    at.session_state[COMPARE_SOURCE_STATE_KEY] = "Bravo"
    at.run()
    assert not at.exception, at.exception
    assert "cmpfilter_difficulty_level" in rendered_keys(at, at.multiselect)
    at.multiselect(key=editor_key(at, "cmpfilter_difficulty_level")).select("Ele").run()
    assert not at.exception, at.exception
    assert at.session_state["cmp_trial_filters_raw"]["cmpfilter_difficulty_level"] == [
        "Ele"
    ]
    assert any(
        "p_adv · adv" in item.value and "Bravo" in item.value for item in at.warning
    )
    assert all(
        "adv" not in name
        for name in at.selectbox(key=editor_key(at, "single_compare_trial")).options
    )
    assert not at.session_state["_trial_filters"].filters


@pytest.mark.parametrize("primary", ["Alpha", "Bravo"])
@pytest.mark.parametrize("configured", [None, ["difficulty_level"]])
def test_condition_choices_follow_the_dataset_on_either_side(primary, configured):
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.shared.session_keys import COMPARE_SOURCE_STATE_KEY
    from tests.conftest import rendered_keys

    words, fixations = _loaded(LEVELS)
    other = "Bravo" if primary == "Alpha" else "Alpha"
    at = AppTest.from_file(APP_SCRIPT, default_timeout=90)
    at.session_state["_datasets"] = {
        name: dict(
            words=words,
            fixations=fixations,
            raw_gaze=pd.DataFrame(),
            filter_fields=fields,
            composite_trial_columns=[],
        )
        for name, fields in [("Alpha", []), ("Bravo", configured)]
    }
    at.session_state["data_source_choice"] = primary
    at.session_state["single_compare_toggle"] = True
    at.session_state[COMPARE_SOURCE_STATE_KEY] = other
    at.run()
    assert not at.exception, at.exception
    keys = rendered_keys(at, at.multiselect)
    assert ("filter_difficulty_level" in keys) == (primary == "Bravo")
    assert ("cmpfilter_difficulty_level" in keys) == (other == "Bravo")
