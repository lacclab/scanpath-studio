"""`metadata.py`'s three grains, through their pure helpers.

`tests/test_metadata.py` drives the participant table end to end. These cover
the surface each of the three grains exposes to the rest of the app
— id inference, key extraction, the option/bounds readers the filter widgets are
built from, the payload round-trip that save & restore rides, and `rejoin_*`,
which re-derives a report against a *different* pool.

These matter more than their size suggests: `infer_*_id_column` decides what a
table joins on before the user sees a picker, and `*_options_for` decides which
values a filter can even offer — a wrong answer there produces a filter that can
only empty the pool, with no error anywhere.
"""

from __future__ import annotations

import pandas as pd
import pytest

from scanpath_studio.dataio import data_fields
from scanpath_studio.dataio import metadata as md


def _combos():
    return pd.DataFrame(
        {
            "participant_id": ["p1", "p1", "p2"],
            "trial_id": ["t1", "t2", "t1"],
            "text_id": ["x1", "x2", "x1"],
        }
    )


class TestKeyExtraction:
    def test_trial_keys_are_reader_and_trial_pairs(self):
        assert md.trial_keys(_combos()) == {("p1", "t1"), ("p1", "t2"), ("p2", "t1")}

    def test_text_keys_are_distinct_text_ids(self):
        assert md.text_keys(_combos()) == {"x1", "x2"}

    @pytest.mark.parametrize("frame", [None, pd.DataFrame()])
    def test_nothing_in_nothing_out(self, frame):
        assert md.trial_keys(frame) == set()
        assert md.text_keys(frame) == set()

    def test_a_frame_without_the_key_columns_yields_nothing(self):
        """Not an error — a raw frame simply cannot answer yet."""
        assert md.trial_keys(pd.DataFrame({"other": [1]})) == set()
        assert md.text_keys(pd.DataFrame({"other": [1]})) == set()

    def test_participant_ids_are_sorted_strings_across_frames(self):
        a = pd.DataFrame({"participant_id": ["p2", "p1"]})
        b = pd.DataFrame({"participant_id": ["p3", "p1"]})
        assert md.participant_ids(a, b, None, pd.DataFrame()) == ["p1", "p2", "p3"]


class TestIdInference:
    """The first guess the UI shows — and, headlessly, the only guess."""

    @pytest.mark.parametrize(
        "infer, column",
        [
            (md.Grain.TRIAL.infer_id_column, "trial_id"),
            (md.Grain.TEXT.infer_id_column, "text_id"),
            (md.Grain.PARTICIPANT.infer_id_column, "participant_id"),
        ],
    )
    def test_the_canonical_name_is_found(self, infer, column):
        assert infer(pd.DataFrame({column: ["a"], "other": [1]})) == column

    @pytest.mark.parametrize(
        "infer, column",
        [
            (md.Grain.TRIAL.infer_id_column, "TRIAL_ID"),
            (md.Grain.TEXT.infer_id_column, "Text_ID"),
            (md.Grain.PARTICIPANT.infer_id_column, "Participant_ID"),
        ],
    )
    def test_matching_ignores_case(self, infer, column):
        assert infer(pd.DataFrame({column: ["a"]})) == column

    @pytest.mark.parametrize(
        "metadata_list, data_list",
        [
            (
                md.ID_CANDIDATES[md.Grain.PARTICIPANT],
                data_fields.PARTICIPANT_CANDIDATES,
            ),
            (md.ID_CANDIDATES[md.Grain.TRIAL], data_fields.TRIAL_CANDIDATES),
            (md.ID_CANDIDATES[md.Grain.TEXT], data_fields.TEXT_ID_CANDIDATES),
        ],
    )
    def test_every_name_the_data_maps_keys_a_metadata_table(
        self, metadata_list, data_list
    ):
        """The metadata id lists lead with the mapping fields' auto-detection
        names, in their order, so they cannot drift from them (a text list
        without `unique_paragraph_id`)."""
        assert list(metadata_list[: len(data_list)]) == list(data_list)

    def test_the_demo_text_id_keys_a_texts_table(self):
        """A Texts table keyed by the demo's own text id."""
        frame = pd.DataFrame({"unique_paragraph_id": ["t1"], "topic": ["x"]})
        assert md.Grain.TEXT.infer_id_column(frame) == "unique_paragraph_id"

    @pytest.mark.parametrize(
        "infer",
        [
            md.Grain.TRIAL.infer_id_column,
            md.Grain.TEXT.infer_id_column,
            md.Grain.PARTICIPANT.infer_id_column,
        ],
    )
    def test_no_plausible_column_is_none_not_a_guess(self, infer):
        assert infer(pd.DataFrame({"height_cm": [1]})) is None
        assert infer(pd.DataFrame()) is None
        assert infer(None) is None


def _participants():
    return md.Grain.PARTICIPANT.build(
        pd.DataFrame(
            {
                "participant_id": ["p1", "p2"],
                "age": [21, 44],
                "cohort": ["A", "B"],
            }
        ),
        "participant_id",
        keys=["p1", "p2"],
    )


class TestTheFilterReaders:
    """What a filter widget is built from. `None` metadata must answer safely —
    the panels render before a table is attached."""

    def test_categorical_options_are_sorted_strings(self):
        assert md.options_for(_participants(), "cohort") == ["A", "B"]

    def test_numeric_bounds_come_back_as_a_pair(self):
        assert md.numeric_extent(_participants(), "age") == (21.0, 44.0)

    def test_an_unknown_field_answers_empty(self):
        assert md.options_for(_participants(), "nope") == []
        assert md.numeric_extent(_participants(), "nope") is None

    def test_no_table_answers_empty(self):
        assert md.options_for(None, "cohort") == []
        assert md.numeric_extent(None, "age") is None

    def test_options_are_dtype_agnostic_the_field_registry_picks_the_widget(self):
        """`options_for` answers for any field; which *control* to build comes
        from `MetadataField.is_numeric`, not from this function refusing."""
        table = _participants()
        assert md.options_for(table, "age") == ["21", "44"]
        assert table.field("age").is_numeric
        assert not table.field("cohort").is_numeric

    def test_a_constant_numeric_field_is_its_one_value(self):
        """min == max is not a range: the panel shows that value in place of a
        slider, which Streamlit refuses to draw with equal ends."""
        table = md.Grain.PARTICIPANT.build(
            pd.DataFrame({"participant_id": ["p1", "p2"], "age": [30, 30]}),
            "participant_id",
            keys=["p1", "p2"],
        )
        assert md.numeric_extent(table, "age") == (30.0, 30.0)

    def test_options_come_from_the_loaded_readers_only(self):
        """A value belonging to a reader the report just called "not in the
        data" would build a filter that can only empty the pool."""
        table = md.Grain.PARTICIPANT.build(
            pd.DataFrame({"participant_id": ["p1", "ghost"], "cohort": ["A", "Z"]}),
            "participant_id",
            keys=["p1"],
        )
        assert md.options_for(table, "cohort") == ["A"]
        assert "ghost" in set(table.report.only_in_table)


class TestThePayloadRoundTrip:
    """Save & restore carries the table itself, so the round trip has to be
    lossless — a dropped field is a filter that silently stops working."""

    def test_a_participant_table_survives(self):
        original = _participants()
        restored = md.from_payload(md.Grain.PARTICIPANT, md.to_payload(original))
        assert restored is not None
        assert restored.names == original.names
        assert restored.values_for("p2") == original.values_for("p2")

    def test_a_trial_table_survives(self):
        original = md.Grain.TRIAL.build(
            pd.DataFrame({"trial_id": ["t1", "t2"], "list_position": [1, 2]}),
            "trial_id",
            keys=md.trial_keys(_combos()),
        )
        restored = md.from_payload(md.Grain.TRIAL, md.to_payload(original))
        assert restored is not None
        assert restored.names == original.names
        assert restored.keyed_by_participant == original.keyed_by_participant

    def test_a_text_table_survives(self):
        original = md.Grain.TEXT.build(
            pd.DataFrame({"text_id": ["x1", "x2"], "genre": ["news", "news"]}),
            "text_id",
            keys=md.text_keys(_combos()),
        )
        restored = md.from_payload(md.Grain.TEXT, md.to_payload(original))
        assert restored is not None
        assert restored.names == original.names
        assert restored.values_for("x1") == original.values_for("x1")

    @pytest.mark.parametrize("grain", list(md.Grain))
    def test_no_table_round_trips_as_no_table(self, grain):
        assert md.to_payload(None) is None
        assert md.from_payload(grain, None) is None
        assert md.from_payload(grain, {}) is None
