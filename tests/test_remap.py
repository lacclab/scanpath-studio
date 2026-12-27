"""Tests for post-normalization re-mapping of stored datasets.

Covers ``data.remap_normalized_frame`` (re-derive an already-normalized frame
under a new mapping, choosing among the columns that survived the first
normalization) and ``data.dropped_columns`` (the columns discarded at import,
surfaced as a note in the Data Inspection remap editor)."""

import io

import numpy as np
import pandas as pd
import pytest

from scanpath_studio.dataio.data import (
    compute_canvas_size,
    compute_keep_columns,
    dropped_columns,
    normalize,
    remap_normalized_frame,
)
from scanpath_studio.dataio.data_fields import TableKind
from scanpath_studio.dataio.source_tables import KEPT_UPLOAD_KEY
from scanpath_studio.ui import dataset_editor
from tests.conftest import editor_key


def _raw_fixations() -> pd.DataFrame:
    """A small raw fixation table with two extra-kept columns (``dwell``,
    ``block``) and one column that should be dropped (``junk``)."""
    return pd.DataFrame(
        {
            "subj": ["p1", "p1", "p1", "p1"],
            "tr": ["t1", "t1", "t2", "t2"],
            "fx": [10.0, 20.0, 30.0, 40.0],
            "fy": [11.0, 21.0, 31.0, 41.0],
            "dur": [100, 150, 200, 250],
            "dwell": [111, 222, 333, 444],
            "block": ["b1", "b1", "b2", "b2"],
            "junk": ["a", "b", "c", "d"],
        }
    )


_FIX_SCHEMA = {
    "participant": "subj",
    "trial": "tr",
    "x": "fx",
    "y": "fy",
    "duration": "dur",
}


def _normalized_fixations():
    raw = _raw_fixations()
    keep = compute_keep_columns(_FIX_SCHEMA, keep_columns={"dwell", "block"})
    return raw, normalize(
        TableKind.FIXATIONS, raw, _FIX_SCHEMA, keep_columns=keep
    ).frame


class TestRemapNormalizedFrame:
    def test_an_edit_away_from_a_composite_trial_id_adds_no_unique_trial_id(self):
        """A composite Trial ID derives its own `unique_trial_id`. Edited to
        one column, the dataset holds what adding the files with that column
        gives: no `unique_trial_id`."""
        raw = _raw_fixations()
        composite = _FIX_SCHEMA | {"trial": ["subj", "block"]}
        keep = compute_keep_columns(composite, keep_columns={"dwell", "block"})
        stored = normalize(TableKind.FIXATIONS, raw, composite, keep_columns=keep).frame
        assert "unique_trial_id" in stored.columns
        single = _FIX_SCHEMA | {"trial": "block"}
        added = normalize(
            TableKind.FIXATIONS,
            raw,
            single,
            keep_columns=compute_keep_columns(single, keep_columns={"dwell", "block"}),
        ).frame
        assert "unique_trial_id" not in added.columns
        stored_names = {
            "participant": "participant_id",
            "trial": "block",
            "x": "x",
            "y": "y",
            "duration": "duration_ms",
        }
        edited = remap_normalized_frame(
            stored, stored_names, kind="fixations", stored_schema=composite
        ).frame
        assert list(edited["trial_id"]) == ["b1", "b1", "b2", "b2"]
        assert "unique_trial_id" not in edited.columns
        # Without the stored mapping, the composite's id is taken for the files'.
        kept = remap_normalized_frame(stored, stored_names, kind="fixations").frame
        assert "unique_trial_id" in kept.columns

    def test_a_composites_participant_copy_goes_after_an_edit_saved_before(self):
        """A dataset saved once in the editor stores the editor's mapping, in
        the stored frame's names (`participant_id`, the kept `subj`), not the
        files'. Edited away from the composite then, the Participant column's
        copy still goes; cleared, the field leaves its copy as the only one."""
        raw = _raw_fixations()
        composite = _FIX_SCHEMA | {"trial": ["subj", "block"]}
        keep = compute_keep_columns(composite, keep_columns={"dwell", "block"})
        stored = normalize(TableKind.FIXATIONS, raw, composite, keep_columns=keep).frame
        assert "subj" in stored.columns
        saved_schema = {
            "participant": "participant_id",
            "trial": ["subj", "block"],
            "x": "x",
            "y": "y",
            "duration": "duration_ms",
        }
        saved = remap_normalized_frame(
            stored, saved_schema, kind="fixations", stored_schema=composite
        ).frame
        edited = remap_normalized_frame(
            saved,
            saved_schema | {"trial": "block"},
            kind="fixations",
            stored_schema=saved_schema,
        ).frame
        assert "subj" not in edited.columns
        assert list(edited["participant_id"]) == list(saved["participant_id"])
        # Participant cleared: `subj` is the only copy of the readers' ids.
        cleared = {k: v for k, v in saved_schema.items() if k != "participant"}
        unmapped = remap_normalized_frame(
            saved,
            cleared | {"trial": "block"},
            kind="fixations",
            stored_schema=saved_schema,
        ).frame
        assert "subj" in unmapped.columns

    def test_identity_roundtrip(self):
        """Re-mapping with the canonical schema leaves the frame unchanged."""
        _, norm = _normalized_fixations()
        schema = {
            "participant": "participant_id",
            "trial": "trial_id",
            "x": "x",
            "y": "y",
            "duration": "duration_ms",
        }
        out = remap_normalized_frame(norm, schema, kind="fixations").frame
        assert list(out["duration_ms"]) == list(norm["duration_ms"])
        assert list(out["trial_id"]) == list(norm["trial_id"])
        assert list(out["x"]) == list(norm["x"])
        assert len(out) == len(norm)
        # Kept extras survive the remap.
        assert "dwell" in out.columns
        assert "block" in out.columns

    def test_remap_duration_to_kept_extra(self):
        """Pointing Duration at a surviving extra column rebuilds duration_ms
        from it while preserving the other columns."""
        _, norm = _normalized_fixations()
        schema = {
            "participant": "participant_id",
            "trial": "trial_id",
            "x": "x",
            "y": "y",
            "duration": "dwell",
        }
        out = remap_normalized_frame(norm, schema, kind="fixations").frame
        assert list(out["duration_ms"]) == [111.0, 222.0, 333.0, 444.0]
        # Unrelated fields untouched.
        assert list(out["x"]) == list(norm["x"])
        assert list(out["trial_id"]) == list(norm["trial_id"])

    def test_remap_trial_single_column_is_authoritative(self):
        """Changing the Trial mapping to a different surviving column re-derives
        trial_id from it — the stale unique_trial_id must not win."""
        _, norm = _normalized_fixations()
        schema = {
            "participant": "participant_id",
            "trial": "block",
            "x": "x",
            "y": "y",
            "duration": "duration_ms",
        }
        out = remap_normalized_frame(norm, schema, kind="fixations").frame
        assert list(out["trial_id"]) == ["b1", "b1", "b2", "b2"]
        # The stored frame held no unique_trial_id, as adding these files
        # gives none, so the edit adds none either.
        assert "unique_trial_id" not in out.columns
        stored = norm.assign(unique_trial_id=norm["trial_id"])
        restored = remap_normalized_frame(stored, schema, kind="fixations").frame
        # One the stored frame held follows the new Trial ID, never the stale one.
        assert list(restored["unique_trial_id"]) == ["b1", "b1", "b2", "b2"]

    def test_remap_trial_to_composite(self):
        """A multi-column Trial mapping builds a composite trial_id on the fly."""
        _, norm = _normalized_fixations()
        schema = {
            "participant": "participant_id",
            "trial": ["participant_id", "block"],
            "x": "x",
            "y": "y",
            "duration": "duration_ms",
        }
        out = remap_normalized_frame(norm, schema, kind="fixations").frame
        assert list(out["trial_id"]) == ["p1_b1", "p1_b1", "p1_b2", "p1_b2"]
        assert list(out["unique_trial_id"]) == list(out["trial_id"])
        # Composite component columns remain available for further remaps.
        assert "block" in out.columns
        assert "participant_id" in out.columns

    def test_words_identity_roundtrip(self):
        """Word boxes (stored as canonical x/y/width/height) round-trip, and a
        kept linguistic-feature column survives."""
        raw_w = pd.DataFrame(
            {
                "subj": ["p1", "p1"],
                "tr": ["t1", "t1"],
                "wid": [1, 2],
                "txt": ["The", "cat"],
                "L": [0.0, 50.0],
                "R": [40.0, 90.0],
                "T": [0.0, 0.0],
                "B": [20.0, 20.0],
                "freq": [0.1, 0.2],
            }
        )
        w_schema = {
            "participant": "subj",
            "trial": "tr",
            "word_id": "wid",
            "text": "txt",
            "left": "L",
            "right": "R",
            "top": "T",
            "bottom": "B",
        }
        keep_w = compute_keep_columns(w_schema, keep_columns={"freq"})
        norm_w = normalize(TableKind.WORDS, raw_w, w_schema, keep_columns=keep_w).frame
        schema = {
            "participant": "participant_id",
            "trial": "trial_id",
            "word_id": "word_id",
            "text": "text",
            "x": "x",
            "y": "y",
            "width": "width",
            "height": "height",
        }
        out = remap_normalized_frame(norm_w, schema, kind="words").frame
        assert list(out["x"]) == [0.0, 50.0]
        assert list(out["width"]) == [40.0, 40.0]
        assert list(out["text"]) == ["The", "cat"]
        assert "freq" in out.columns


def _normalized_raw_gaze() -> pd.DataFrame:
    raw = pd.DataFrame(
        {
            "reader": ["p1", "p1"],
            "trial": ["t1", "t1"],
            "gx": [100.0, 110.0],
            "gy": [200.0, 210.0],
            "alt_x": [333.0, 343.0],
            "time_ms": [50, 51],
            "pupil": [3.5, 3.6],
            "quality": ["good", "poor"],
            "source_file": ["s1", "s1"],
        }
    )
    schema = {
        "participant": "reader",
        "trial": "trial",
        "x": "gx",
        "y": "gy",
        "timestamp": "time_ms",
    }
    keep = {"alt_x", "pupil", "quality", "source_file"}
    return normalize(TableKind.RAW_GAZE, raw, schema, keep_columns=keep).frame


_RAW_GAZE_IDENTITY = {
    "participant": "participant_id",
    "trial": "trial_id",
    "x": "x",
    "y": "y",
    "timestamp": "timestamp_ms",
}


class TestRawGazeRemapKeepsColumns:
    """A raw-gaze remap reassigns roles; it never drops retained columns."""

    def test_identity_remap_keeps_extras(self):
        before = _normalized_raw_gaze()
        after = remap_normalized_frame(
            before, _RAW_GAZE_IDENTITY, kind="raw_gaze"
        ).frame
        assert set(before.columns) <= set(after.columns)
        assert after["pupil"].tolist() == [3.5, 3.6]
        assert after["quality"].tolist() == ["good", "poor"]
        assert after["source_file"].tolist() == ["s1", "s1"]

    def test_changed_mapping_keeps_unrelated_extras(self):
        before = _normalized_raw_gaze()
        after = remap_normalized_frame(
            before, {**_RAW_GAZE_IDENTITY, "x": "alt_x"}, kind="raw_gaze"
        ).frame
        assert after["x"].tolist() == [333.0, 343.0]
        assert after["pupil"].tolist() == [3.5, 3.6]
        assert after["quality"].tolist() == ["good", "poor"]
        assert after["source_file"].tolist() == ["s1", "s1"]


def _normalized_onestop_fixations():
    """A OneStop-shaped frame: text derives from ``unique_paragraph_id`` and the
    same paragraph is read twice (disambiguated via ``TRIAL_INDEX``)."""
    raw = pd.DataFrame(
        {
            "participant": ["p1", "p1", "p1", "p1"],
            "unique_paragraph_id": ["para1", "para1", "para1", "para1"],
            "TRIAL_INDEX": [1, 1, 2, 2],
            "fx": [1.0, 2.0, 3.0, 4.0],
            "fy": [1.0, 1.0, 1.0, 1.0],
            "dur": [100, 110, 120, 130],
        }
    )
    return raw


class TestRemapOneStopShaped:
    """Regression tests for datasets whose identity rides on unique_* columns."""

    def test_composite_trial_from_unique_paragraph_id_does_not_crash(self):
        """A composite trial built from unique_paragraph_id must not be dropped
        before re-normalizing (else trial_id_series raises KeyError)."""
        raw = _normalized_onestop_fixations()
        schema = {
            "participant": "participant",
            "trial": ["participant", "unique_paragraph_id"],
            "x": "fx",
            "y": "fy",
            "duration": "dur",
        }
        norm = normalize(
            TableKind.FIXATIONS, raw, schema, keep_columns=compute_keep_columns(schema)
        ).frame
        # Re-map with the same composite mapping (the component column survives
        # as unique_paragraph_id) — must not raise and must rebuild trial_id.
        remap_schema = {
            "participant": "participant_id",
            "trial": ["participant", "unique_paragraph_id"],
            "x": "x",
            "y": "y",
            "duration": "duration_ms",
            "text_id": "text_id",
        }
        out = remap_normalized_frame(norm, remap_schema, kind="fixations").frame
        assert list(out["trial_id"]) == ["p1_para1"] * 4

    def test_remap_preserves_text_id_and_unique_text_id(self):
        """A single-column trial remap must not collapse text_id into trial_id or
        lose unique_text_id (both derived from unique_paragraph_id originally)."""
        raw = _normalized_onestop_fixations()
        schema = {
            "participant": "participant",
            "trial": ["unique_paragraph_id", "TRIAL_INDEX"],
            "x": "fx",
            "y": "fy",
            "duration": "dur",
        }
        norm = normalize(
            TableKind.FIXATIONS, raw, schema, keep_columns=compute_keep_columns(schema)
        ).frame
        # The two readings share text "para1" but get distinct trial ids.
        assert list(norm["trial_id"]) == ["para1_1", "para1_1", "para1_2", "para1_2"]
        assert list(norm["text_id"]) == ["para1"] * 4

        # The editor seeds text_id -> "text_id" (see _remap_proposed).
        remap_schema = {
            "participant": "participant_id",
            "trial": "trial_id",
            "x": "x",
            "y": "y",
            "duration": "duration_ms",
            "text_id": "text_id",
        }
        out = remap_normalized_frame(norm, remap_schema, kind="fixations").frame
        # trial_id is preserved; text_id stays the shared text, NOT trial_id.
        assert list(out["trial_id"]) == ["para1_1", "para1_1", "para1_2", "para1_2"]
        assert list(out["text_id"]) == ["para1"] * 4
        assert "unique_text_id" in out.columns
        assert list(out["unique_text_id"]) == ["para1"] * 4


def test_remap_proposed_always_seeds_text_id():
    """The editor must seed text_id even when the stored schema had no explicit
    text_id key — the normalized frame always has a text_id column to preserve."""
    from scanpath_studio.ui.dataset_editor import (
        _FIX_REMAP_CANON,
        _remap_proposed,
    )

    cols = ["participant_id", "trial_id", "text_id", "x", "y", "duration_ms"]
    proposed = _remap_proposed(
        {
            "participant": "participant_id",
            "trial": "trial_id",
            "duration": "duration_ms",
        },
        cols,
        _FIX_REMAP_CANON,
    )
    assert proposed["text_id"] == "text_id"


class TestStimulusLevelWordsRemap:
    """A per-*text* Words table (no participant column) is broadcast onto the
    readers at import, so the stored words carry real reader ids while their
    schema maps no Participant. ✅ Save changes on the ✏️ Edit dataset screen —
    which attaching a metadata table there requires — re-derives those words
    onto the ``""`` placeholder reader, so it must broadcast them back, or every
    scanpath loses its AOIs and its text."""

    _WORD_SCHEMA = {
        "trial": "tr",
        "word_id": "wid",
        "text": "txt",
        "left": "L",
        "right": "R",
        "top": "T",
        "bottom": "B",
    }
    _FIX_SCHEMA = {
        "participant": "subj",
        "trial": "tr",
        "x": "fx",
        "y": "fy",
        "duration": "dur",
    }

    def _stored(self):
        """The frames a finished upload stores: normalized, then harmonized."""
        from scanpath_studio.dataio.data import harmonize_frames

        raw_w, raw_f = self._raw()
        return harmonize_frames(
            normalize(TableKind.WORDS, raw_w, self._WORD_SCHEMA).frame,
            normalize(TableKind.FIXATIONS, raw_f, self._FIX_SCHEMA).frame,
        )

    @staticmethod
    def _raw():
        """The two files that upload was read from."""
        raw_w = pd.DataFrame(
            {
                "tr": ["t1", "t1", "t2"],
                "wid": [0, 1, 0],
                "txt": ["The", "cat", "Dogs"],
                "L": [0.0, 50.0, 0.0],
                "R": [40.0, 90.0, 60.0],
                "T": [0.0, 0.0, 0.0],
                "B": [20.0, 20.0, 20.0],
            }
        )
        raw_f = pd.DataFrame(
            {
                "subj": ["p1", "p1", "p2", "p2"],
                "tr": ["t1", "t1", "t1", "t2"],
                "fx": [10.0, 60.0, 12.0, 20.0],
                "fy": [5.0, 5.0, 5.0, 5.0],
                "dur": [100, 150, 90, 120],
            }
        )
        return raw_w, raw_f

    def _save(self, words, fixations):
        """What ✅ Save changes does to an untouched mapping."""
        from scanpath_studio.dataio.data import harmonize_frames
        from scanpath_studio.ui.dataset_editor import (
            _FIX_REMAP_CANON,
            _WORD_REMAP_CANON,
            _remap_proposed,
        )

        w_schema = _remap_proposed(self._WORD_SCHEMA, words.columns, _WORD_REMAP_CANON)
        f_schema = _remap_proposed(
            self._FIX_SCHEMA, fixations.columns, _FIX_REMAP_CANON
        )
        # The premise: the editor seeds no Participant for these words.
        assert w_schema["participant"] is None
        return harmonize_frames(
            remap_normalized_frame(words, w_schema, kind="words").frame,
            remap_normalized_frame(fixations, f_schema, kind="fixations").frame,
        )

    @staticmethod
    def _boxes(words):
        return sorted(
            zip(words["participant_id"], words["trial_id"], words["text"]),
        )

    def test_every_reader_keeps_their_boxes_after_a_save(self):
        from scanpath_studio.dataio.readings import extract_trial

        words, fixations = self._stored()
        before = self._boxes(words)
        words, fixations = self._save(words, fixations)
        assert self._boxes(words) == before
        assert len(extract_trial(words, "p1", "t1")) == 2
        assert len(extract_trial(words, "p2", "t2")) == 1
        assert "_stimulus_words" not in words.columns

    def test_saving_twice_neither_duplicates_nor_drops_boxes(self):
        words, fixations = self._stored()
        before = self._boxes(words)
        for _ in range(2):
            words, fixations = self._save(words, fixations)
        assert self._boxes(words) == before

    # -- through ✅ Save changes itself (`dataset_editor._apply_remap`) -------------------

    @staticmethod
    def _apply(entry, pending, *, added=(), raws=None, uploads=None):
        """Press ✅ Save changes on ``entry`` with ``pending`` mappings, and
        the tables ``added`` read as ``raws`` from ``uploads``."""
        import streamlit as st

        st.session_state.clear()
        st.session_state["data_source_choice"] = "study"
        st.session_state["_datasets"] = {"study": entry}
        st.session_state["_remap_pending_schemas"] = pending
        st.session_state["_remap_added_tables"] = list(added)
        for table_key, raw in (raws or {}).items():
            st.session_state[dataset_editor._added_raw_key("study", table_key)] = raw
        for table_key, files in (uploads or {}).items():
            st.session_state[f"remap_add_upload_study_{table_key}"] = files
        dataset_editor._apply_remap()
        problems = st.session_state.get("_remap_problems")
        return problems, st.session_state["_datasets"]["study"]

    def _entry_and_pending(self, words, fixations):
        from scanpath_studio.ui.dataset_editor import (
            _FIX_REMAP_CANON,
            _WORD_REMAP_CANON,
            _remap_proposed,
        )

        entry = {
            "words": words,
            "fixations": fixations,
            "raw_gaze": pd.DataFrame(),
            "schemas": {"words": self._WORD_SCHEMA, "fixations": self._FIX_SCHEMA},
        }
        pending = {
            "words": _remap_proposed(
                self._WORD_SCHEMA, words.columns, _WORD_REMAP_CANON
            )
        }
        if not fixations.empty:
            pending["fixations"] = _remap_proposed(
                self._FIX_SCHEMA, fixations.columns, _FIX_REMAP_CANON
            )
        return entry, pending

    def test_save_changes_keeps_every_readers_boxes(self):
        words, fixations = self._stored()
        entry, pending = self._entry_and_pending(words, fixations)
        problems, saved = self._apply(entry, pending)
        assert not problems
        assert self._boxes(saved["words"]) == self._boxes(words)

    def test_save_changes_keeps_a_mapping_the_files_can_be_loaded_with(self):
        """Share → Code loads the dataset's own files. ✅ Save changes stores
        a mapping onto the canonical columns, so the snippet's record of the
        mapping is restated in the files' names — and still loads them."""
        from scanpath_studio import api

        raw_w, raw_f = self._raw()
        words, fixations = self._stored()
        entry, pending = self._entry_and_pending(words, fixations)
        entry["column_names"] = {
            table: normalize(
                TableKind(table), raw, entry["schemas"][table]
            ).names.to_payload()
            for table, raw in (("words", raw_w), ("fixations", raw_f))
        }
        problems, saved = self._apply(entry, pending)
        assert not problems
        recipe = saved["source_recipe"]
        assert not recipe.get("unresolved")
        schemas = recipe["schemas"]
        assert schemas["fixations"]["duration"] == "dur"
        assert schemas["words"]["left"] == "L" and schemas["words"]["right"] == "R"
        reloaded, _fix = api.load_scanpath_data(
            raw_w,
            raw_f,
            word_schema=schemas["words"],
            fixation_schema=schemas["fixations"],
            names="canonical",
        )
        assert self._boxes(reloaded) == self._boxes(saved["words"])

    def test_save_changes_applies_the_name_typed_on_the_editor(self):
        """The editor's **Name** is applied by ✅ Save changes, after
        the entry is saved under the name its widgets were keyed by."""
        import streamlit as st

        from scanpath_studio.ui import dataset_editor, tabs

        words, fixations = self._stored()
        entry, pending = self._entry_and_pending(words, fixations)
        st.session_state.clear()
        st.session_state["data_source_choice"] = "study"
        st.session_state["_datasets"] = {"study": entry}
        st.session_state["_remap_pending_schemas"] = pending
        st.session_state[dataset_editor.EDITOR_NAME_FIELD_KEY] = "Pilot study"
        dataset_editor._apply_remap()
        assert not st.session_state.get("_remap_problems")
        assert set(st.session_state["_datasets"]) == {"study"}
        assert tabs._dataset_label("study") == "Pilot study"
        assert st.session_state["_remap_applied"] == "study"
        # The edit is over: the staged name goes with the rest of it.
        assert dataset_editor.EDITOR_NAME_FIELD_KEY not in st.session_state

    def test_a_fixations_table_added_to_a_words_only_dataset_gets_the_boxes(self):
        """Adding the missing fixations on the edit screen harmonizes
        the added table with the words itself. Harmonizing the words against
        the (still empty) fixations *first* would stamp them with the synthetic
        reader and leave nothing to broadcast onto the added readers."""
        from scanpath_studio.dataio.data import harmonize_frames
        from scanpath_studio.dataio.readings import extract_trial

        words_only, _empty = harmonize_frames(
            normalize(
                TableKind.WORDS,
                pd.DataFrame(
                    {
                        "tr": ["t1", "t1"],
                        "wid": [0, 1],
                        "txt": ["The", "cat"],
                        "L": [0.0, 50.0],
                        "R": [40.0, 90.0],
                        "T": [0.0, 0.0],
                        "B": [20.0, 20.0],
                    }
                ),
                self._WORD_SCHEMA,
            ).frame,
            normalize(
                TableKind.FIXATIONS,
                pd.DataFrame(columns=["subj", "tr", "fx", "fy", "dur"]),
                self._FIX_SCHEMA,
            ).frame,
        )
        entry, pending = self._entry_and_pending(words_only, pd.DataFrame())
        pending["fixations"] = self._FIX_SCHEMA
        raw_fix = pd.DataFrame(
            {
                "subj": ["p1", "p2"],
                "tr": ["t1", "t1"],
                "fx": [10.0, 60.0],
                "fy": [5.0, 5.0],
                "dur": [100, 90],
            }
        )
        problems, saved = self._apply(
            entry, pending, added=["fixations"], raws={"fixations": raw_fix}
        )
        assert not problems
        for reader in ("p1", "p2"):
            assert sorted(extract_trial(saved["words"], reader, "t1")["text"]) == [
                "The",
                "cat",
            ]

    def test_rows_that_are_not_reader_copies_are_never_merged(self):
        """The collapse keeps one *reader's* copy, never one row per word id:
        character AOIs share a word id, and word ids that are not numbers all
        fold to NaN — deduplicating on the id would merge either into one box."""
        words, fixations = self._stored()
        # Two boxes per word (character AOIs) for t1, on every reader's copy.
        doubled = pd.concat([words, words.assign(x=words["x"] + 5)])
        doubled.loc[doubled["trial_id"] == "t2", "word_id"] = float("nan")
        entry, pending = self._entry_and_pending(doubled, fixations)
        problems, saved = self._apply(entry, pending)
        assert not problems
        assert len(saved["words"]) == len(doubled)

    def test_a_mapping_that_matches_no_trial_is_refused_not_saved(self):
        """The broadcast keeps only texts someone read; a Trial *and* Text pick
        that match none would otherwise overwrite the boxes with nothing."""
        words, fixations = self._stored()
        words = words.assign(item=["zz"] * len(words))
        entry, pending = self._entry_and_pending(words, fixations)
        pending["words"] = {**pending["words"], "trial": "item", "text_id": "item"}
        problems, saved = self._apply(entry, pending)
        assert problems and "words" in problems
        # Refused by the join itself (`StimulusJoinError`, via
        # `uploads.mapping_failure_problem`), not by a later "no boxes" check.
        from scanpath_studio.ui.uploads import MAPPING_FAILURE_LEAD

        (problem,) = problems["words"]
        assert problem.startswith(MAPPING_FAILURE_LEAD)
        assert "in the fixations finds them" in problem
        assert "share neither a Trial ID nor a Text ID" in problem
        assert saved is entry
        assert self._boxes(saved["words"]) == self._boxes(words)

    def test_a_text_joined_dataset_survives_a_new_fixation_trial_pick(self):
        """Once joined by Text ID, the stored boxes carry each reading's own
        trial id. The save must collapse them back to one copy
        per *text*, or changing the fixations' Trial ID pick finds every text
        naming several trials and refuses a dataset that still joins."""
        from scanpath_studio.dataio.data import harmonize_frames
        from scanpath_studio.dataio.readings import extract_trial
        from scanpath_studio.ui.dataset_editor import (
            _FIX_REMAP_CANON,
            _WORD_REMAP_CANON,
            _remap_proposed,
        )

        word_schema = {**self._WORD_SCHEMA, "trial": "text", "text_id": "text"}
        fixation_schema = {**self._FIX_SCHEMA, "text_id": "text"}
        raw_w = pd.DataFrame(
            {
                "text": ["t1", "t1", "t2"],
                "wid": [0, 1, 0],
                "txt": ["The", "cat", "Dogs"],
                "L": [0.0, 50.0, 0.0],
                "R": [40.0, 90.0, 60.0],
                "T": [0.0, 0.0, 0.0],
                "B": [20.0, 20.0, 20.0],
            }
        )
        raw_f = pd.DataFrame(
            {
                "subj": ["p1", "p1", "p2", "p2"],
                "tr": ["p1_t1", "p1_t2", "p2_t1", "p2_t2"],
                "alt": ["A1", "A2", "B1", "B2"],
                "text": ["t1", "t2", "t1", "t2"],
                "fx": [10.0, 20.0, 12.0, 20.0],
                "fy": [5.0, 5.0, 5.0, 5.0],
                "dur": [100, 150, 90, 120],
            }
        )
        words, fixations = harmonize_frames(
            normalize(TableKind.WORDS, raw_w, word_schema).frame,
            normalize(
                TableKind.FIXATIONS, raw_f, fixation_schema, keep_columns={"alt"}
            ).frame,
        )
        assert set(words["trial_id"]) == {"p1_t1", "p1_t2", "p2_t1", "p2_t2"}
        entry = {
            "words": words,
            "fixations": fixations,
            "raw_gaze": pd.DataFrame(),
            "schemas": {"words": word_schema, "fixations": fixation_schema},
        }
        pending = {
            "words": _remap_proposed(word_schema, words.columns, _WORD_REMAP_CANON),
            "fixations": {
                **_remap_proposed(fixation_schema, fixations.columns, _FIX_REMAP_CANON),
                "trial": "alt",
            },
        }
        problems, saved = self._apply(entry, pending)
        assert not problems
        for reader, trial, text in (
            ("p1", "A1", ["The", "cat"]),
            ("p1", "A2", ["Dogs"]),
            ("p2", "B1", ["The", "cat"]),
            ("p2", "B2", ["Dogs"]),
        ):
            assert extract_trial(saved["words"], reader, trial)["text"].tolist() == text

    def test_a_trial_pick_that_matches_nothing_is_refused_without_a_text_id(self):
        """With no Text ID mapped on the fixations, their ``text_id`` is only
        their own trial id, which names no text — so it cannot stand in for a
        Trial pick the fixations do not share, and the save is refused rather
        than guessed. (With a real Text ID it saves:
        ``TestStimulusProvenanceOnRemap``.)"""
        words, fixations = self._stored()
        words = words.assign(item=["zz"] * len(words))
        entry, pending = self._entry_and_pending(words, fixations)
        pending["words"] = {**pending["words"], "trial": "item"}
        problems, saved = self._apply(entry, pending)
        assert problems and "words" in problems
        assert saved is entry

    def test_per_reader_aoi_tables_are_untouched(self):
        """The ordinary shape — a Participant mapped on the words — takes the
        same save and comes back identical."""
        from scanpath_studio.dataio.data import harmonize_frames

        raw_w = pd.DataFrame(
            {
                "subj": ["p1", "p1"],
                "tr": ["t1", "t1"],
                "wid": [0, 1],
                "txt": ["The", "cat"],
                "L": [0.0, 50.0],
                "R": [40.0, 90.0],
                "T": [0.0, 0.0],
                "B": [20.0, 20.0],
            }
        )
        raw_f = pd.DataFrame(
            {"subj": ["p1"], "tr": ["t1"], "fx": [10.0], "fy": [5.0], "dur": [100]}
        )
        w_schema = {**self._WORD_SCHEMA, "participant": "subj"}
        words, fixations = harmonize_frames(
            normalize(TableKind.WORDS, raw_w, w_schema).frame,
            normalize(TableKind.FIXATIONS, raw_f, self._FIX_SCHEMA).frame,
        )
        canonical = {
            "participant": "participant_id",
            "trial": "trial_id",
            "word_id": "word_id",
            "text": "text",
            "x": "x",
            "y": "y",
            "width": "width",
            "height": "height",
        }
        out = remap_normalized_frame(words, canonical, kind="words").frame
        out, _ = harmonize_frames(out, fixations)
        assert self._boxes(out) == self._boxes(words)


class TestDroppedColumns:
    def test_dropped_columns_from_keep_set(self):
        """Everything in the raw frame that's not in the keep set is dropped."""
        raw = _raw_fixations()
        keep = compute_keep_columns(_FIX_SCHEMA, keep_columns={"dwell", "block"})
        assert dropped_columns(raw, keep=keep) == ["junk"]

    def test_dropped_columns_from_schema_for_raw_gaze(self):
        """Raw gaze keeps only schema-referenced columns, so the rest are
        reported as dropped."""
        rg = pd.DataFrame(
            {"subj": ["p"], "tr": ["t"], "gx": [1.0], "gy": [2.0], "extra": [9]}
        )
        rg_schema = {"participant": "subj", "trial": "tr", "x": "gx", "y": "gy"}
        assert dropped_columns(rg, schema=rg_schema) == ["extra"]

    def test_dropped_columns_empty_when_unspecified(self):
        raw = _raw_fixations()
        assert dropped_columns(raw) == []


class Upload(io.BytesIO):
    """A file as Streamlit's uploader hands it over: its bytes and its name."""

    def __init__(self, name: str, data: bytes) -> None:
        super().__init__(data)
        self.name = name
        self.file_id = name
        self.size = len(data)


def csv_bytes(frame: pd.DataFrame) -> bytes:
    return frame.to_csv(index=False).encode()


def kept_table(table: str, raw: pd.DataFrame, *, keep=()):
    """``raw`` written to a CSV file and kept as ➕ Add dataset keeps an
    upload, keeping the columns in ``keep`` beyond its mapping (``None``:
    every recognized optional field, as ``api.add_dataset`` keeps)."""
    from scanpath_studio.dataio.source_tables import (
        KeptFile,
        KeptTable,
        new_token,
        pack_files,
    )

    return KeptTable(
        token=new_token(),
        columns=tuple(map(str, raw.columns)),
        multi=False,
        read_kind=None if table == "raw_gaze" else table,
        keep=None
        if keep is None
        else frozenset(compute_keep_columns({}, keep_columns=keep)),
        files=pack_files([KeptFile(f"{table}.csv", csv_bytes(raw))]),
    )


def kept_upload_entry(raws: dict, schemas: dict, *, keep=()) -> dict:
    """A dataset entry as ➕ Add dataset stores it: ``raws`` written to CSV
    files, read and converted under ``schemas``, with a copy of the files."""
    return kept_tables_entry(
        {
            TableKind(table): kept_table(table, raw, keep=keep)
            for table, raw in raws.items()
        },
        schemas,
    )


def kept_tables_entry(tables: dict, schemas: dict) -> dict:
    """A dataset entry as ➕ Add dataset stores it from the kept ``tables``,
    read and converted under ``schemas``."""
    from scanpath_studio.dataio.source_tables import (
        KeptUpload,
        convert,
        read_kept,
        stored_entry,
    )

    kept = KeptUpload(tables)
    full = {table: schemas.get(table) for table in ("words", "fixations", "raw_gaze")}
    sources = read_kept(kept, full)
    return stored_entry(sources, full, convert(sources, full), kept)


class TestEditingADatasetThatKeptItsUpload:
    """✅ Save changes on a dataset that kept a copy of its files reads them
    again for the edited mapping and converts them as ➕ Add dataset did — so
    every column of the files can be mapped, read under its own heading."""

    _WORDS = TestStimulusLevelWordsRemap._WORD_SCHEMA
    _FIXATIONS = TestStimulusLevelWordsRemap._FIX_SCHEMA
    _apply = staticmethod(TestStimulusLevelWordsRemap._apply)
    _boxes = staticmethod(TestStimulusLevelWordsRemap._boxes)

    @staticmethod
    def _raw():
        raw_w, raw_f = TestStimulusLevelWordsRemap._raw()
        return raw_w, raw_f.assign(
            dur_alt=[200, 250, 190, 220],
            FPOGD=[0.3, 0.35, 0.29, 0.32],
            private=["a1", "b2", "c3", "d4"],
        )

    def _entry(self, **raws):
        schemas = {"words": self._WORDS, "fixations": self._FIXATIONS}
        return kept_upload_entry(raws, schemas)

    def test_a_column_not_kept_at_import_can_be_mapped(self):
        raw_w, raw_f = self._raw()
        entry = self._entry(words=raw_w, fixations=raw_f)
        assert "dur_alt" not in entry["fixations"].columns
        assert "dur_alt" in entry["dropped_columns"]["fixations"]

        problems, saved = self._apply(
            entry, {"fixations": {**self._FIXATIONS, "duration": "dur_alt"}}
        )
        assert not problems
        assert sorted(saved["fixations"]["duration_ms"]) == [190, 200, 220, 250]
        assert saved["schemas"]["fixations"]["duration"] == "dur_alt"
        assert "dur" in saved["dropped_columns"]["fixations"]
        assert "dur_alt" not in saved["dropped_columns"]["fixations"]
        assert saved["source_recipe"]["schemas"]["fixations"]["duration"] == "dur_alt"

    def test_a_column_is_read_under_its_files_heading_and_unit(self):
        """Gazepoint's ``FPOGD`` is seconds; read from the file it is
        converted to milliseconds, and the dataset says where it came from."""
        raw_w, raw_f = self._raw()
        entry = self._entry(words=raw_w, fixations=raw_f)
        problems, saved = self._apply(
            entry, {"fixations": {**self._FIXATIONS, "duration": "FPOGD"}}
        )
        assert not problems
        assert sorted(saved["fixations"]["duration_ms"]) == pytest.approx(
            [290, 300, 320, 350]
        )
        names = saved["column_names"]["fixations"]["duration_ms"]
        assert names["sources"] == ["FPOGD"]

    def test_an_unchanged_mapping_changes_nothing(self):
        raw_w, raw_f = self._raw()
        entry = self._entry(words=raw_w, fixations=raw_f)
        problems, saved = self._apply(
            entry, {"words": self._WORDS, "fixations": self._FIXATIONS}
        )
        assert not problems
        for table in ("words", "fixations"):
            pd.testing.assert_frame_equal(saved[table], entry[table])
        assert saved["column_names"] == entry["column_names"]

    def test_every_reader_keeps_the_texts_boxes(self):
        """Words without a participant are one text's boxes, copied onto each
        reader — and copied again when the conversion runs again."""
        raw_w, raw_f = self._raw()
        entry = self._entry(words=raw_w, fixations=raw_f)
        problems, saved = self._apply(
            entry, {"fixations": {**self._FIXATIONS, "duration": "dur_alt"}}
        )
        assert not problems
        assert self._boxes(saved["words"]) == self._boxes(entry["words"])
        assert set(saved["words"]["participant_id"]) == {"p1", "p2"}

    def test_a_repeated_reading_stays_two_readings(self):
        raw_w, raw_f = self._raw()
        raw_f = pd.concat([raw_f, raw_f.iloc[:2]], ignore_index=True).assign(
            TRIAL_INDEX=[1, 1, 1, 2, 3, 3]
        )
        mapping = dict(self._FIXATIONS, trial=["tr", "TRIAL_INDEX"], text_id="tr")
        entry = kept_upload_entry(
            {"words": raw_w, "fixations": raw_f},
            {"words": dict(self._WORDS, text_id="tr"), "fixations": mapping},
        )
        readings = set(
            zip(entry["fixations"]["participant_id"], entry["fixations"]["trial_id"])
        )
        assert ("p1", "t1_3") in readings

        problems, saved = self._apply(
            entry, {"fixations": {**mapping, "duration": "dur_alt"}}
        )
        assert not problems
        after = set(
            zip(saved["fixations"]["participant_id"], saved["fixations"]["trial_id"])
        )
        assert after == readings
        assert self._boxes(saved["words"]) == self._boxes(entry["words"])

    def test_saving_keeps_the_copy_itself(self):
        """The copy is the same object after ✅ Save changes, so the recovery
        cache never writes its files again; the character-box switch makes a
        copy of the same files."""
        from scanpath_studio.dataio.source_tables import kept_upload

        raw_w, raw_f = self._raw()
        entry = self._entry(words=raw_w, fixations=raw_f)
        problems, saved = self._apply(
            entry, {"fixations": {**self._FIXATIONS, "duration": "dur_alt"}}
        )
        assert not problems
        assert kept_upload(saved) is kept_upload(entry)

        merged = kept_upload(entry).with_aggregate(aggregate=True)
        assert merged.tables == kept_upload(entry).tables
        assert merged.signature() != kept_upload(entry).signature()

    def test_the_character_box_switch_alone_is_a_change_saved(self):
        """✅ Save changes with only the character-box switch turned, no
        mapping changed: the dataset is converted again, its copy merging the
        Words table's boxes from now on."""
        import streamlit as st

        from scanpath_studio.dataio.source_tables import AGGREGATE_STEP, kept_upload

        raw_w, raw_f = self._raw()
        entry = self._entry(words=raw_w, fixations=raw_f)
        st.session_state.clear()
        st.session_state["data_source_choice"] = "study"
        st.session_state["_datasets"] = {"study": entry}
        st.session_state["_remap_pending_schemas"] = {
            "words": self._WORDS,
            "fixations": self._FIXATIONS,
        }
        st.session_state[dataset_editor.aggregate_key("study")] = True
        dataset_editor._apply_remap()
        assert not st.session_state.get("_remap_problems")
        saved = st.session_state["_datasets"]["study"]
        assert kept_upload(saved).aggregate_char_boxes
        assert saved["source_recipe"]["steps"] == [AGGREGATE_STEP]

    def test_a_table_added_on_the_edit_screen_is_kept_with_the_others(self):
        from scanpath_studio.dataio.source_tables import kept_upload

        raw_w, raw_f = self._raw()
        entry = self._entry(words=raw_w)
        assert entry["fixations"].empty
        upload = Upload("fixations.csv", csv_bytes(raw_f))
        problems, saved = self._apply(
            entry,
            {"words": self._WORDS, "fixations": self._FIXATIONS},
            added=["fixations"],
            raws={"fixations": raw_f},
            uploads={"fixations": [upload]},
        )
        assert not problems
        kept = kept_upload(saved)
        assert kept is not None
        files = kept.tables[TableKind.FIXATIONS]
        assert [(f.name, f.data) for f in files.load()] == [
            ("fixations.csv", upload.getvalue())
        ]
        assert "dur_alt" in files.columns
        assert (
            kept.tables[TableKind.WORDS] is kept_upload(entry).tables[TableKind.WORDS]
        )
        assert set(saved["words"]["participant_id"]) == {"p1", "p2"}

        # The added table's every column is there for the next edit too.
        problems, again = self._apply(
            saved, {"fixations": {**self._FIXATIONS, "duration": "dur_alt"}}
        )
        assert not problems
        assert sorted(again["fixations"]["duration_ms"]) == [190, 200, 220, 250]

    def test_a_table_added_without_its_files_costs_the_copy(self):
        """A copy without one of the dataset's tables would convert to a
        dataset without it, so the dataset is edited from its frames next."""
        from scanpath_studio.dataio.source_tables import kept_upload

        raw_w, raw_f = self._raw()
        problems, saved = self._apply(
            self._entry(words=raw_w),
            {"words": self._WORDS, "fixations": self._FIXATIONS},
            added=["fixations"],
            raws={"fixations": raw_f},
        )
        assert not problems
        assert kept_upload(saved) is None
        assert not saved["fixations"].empty

    def test_a_dataset_stored_without_its_upload_is_re_derived_as_before(self):
        from scanpath_studio.dataio.source_tables import KEPT_UPLOAD_KEY, kept_upload

        raw_w, raw_f = self._raw()
        entry = self._entry(words=raw_w, fixations=raw_f)
        del entry[KEPT_UPLOAD_KEY]
        legacy = TestStimulusLevelWordsRemap()
        _entry, pending = legacy._entry_and_pending(entry["words"], entry["fixations"])
        problems, saved = self._apply(entry, pending)
        assert not problems
        assert kept_upload(saved) is None
        assert self._boxes(saved["words"]) == self._boxes(entry["words"])
        assert "dur_alt" not in saved["fixations"].columns

    def test_what_was_not_kept_never_leaves_the_app(self, tmp_path):
        """The copy holds the columns the user chose not to keep: the share
        digest, the recipe Share → Code loads with and the saved frames are
        those of the normalized tables alone, and the recovery cache's index
        holds none of the copy's values, only how to read its files."""
        import json

        from scanpath_studio.dataio import persistence
        from scanpath_studio.dataio.data import share_dataset_fingerprint
        from scanpath_studio.dataio.source_tables import KEPT_UPLOAD_KEY

        raw_w, raw_f = self._raw()
        entry = self._entry(words=raw_w, fixations=raw_f)
        without = {k: v for k, v in entry.items() if k != KEPT_UPLOAD_KEY}
        assert share_dataset_fingerprint(entry) == share_dataset_fingerprint(without)
        assert "private" not in entry["fixations"].columns
        assert "private" not in json.dumps(entry["source_recipe"])

        assert persistence.save_state({"_datasets": {"study": entry}}, tmp_path)
        index = (tmp_path / "manifest.json").read_text(encoding="utf-8")
        assert '"a1"' not in index and KEPT_UPLOAD_KEY not in index
        stored = json.loads(index)["datasets"]["study"]
        for relative in stored["frames"].values():
            assert "private" not in pd.read_parquet(tmp_path / relative).columns

    def test_the_editor_offers_it_and_save_changes_reads_it(self):
        """Through the real field grid and footer: the column left out at
        import is a choice, and ✅ Save changes reads it from the files."""
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_function(_kept_upload_editor_app, default_timeout=30).run()
        assert not at.exception, at.exception
        duration = at.selectbox(key=editor_key(at, "remap_study_fixations_duration"))
        assert duration.value == "dur"
        assert {"dur_alt", "FPOGD", "private"} <= set(duration.options)
        duration.set_value("dur_alt").run()
        assert not at.exception, at.exception
        at.button(key="remap_apply_study").click().run()
        assert not at.exception, at.exception
        assert at.session_state["_remap_applied"] == "study"
        saved = at.session_state["_datasets"]["study"]
        assert sorted(saved["fixations"]["duration_ms"]) == [190, 200, 220, 250]

    def test_saving_the_untouched_editor_changes_no_frame(self):
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_function(_kept_upload_editor_app, default_timeout=30).run()
        before = at.session_state["_datasets"]["study"]
        at.button(key="remap_apply_study").click().run()
        assert not at.exception, at.exception
        assert at.session_state["_remap_applied"] == "study"
        saved = at.session_state["_datasets"]["study"]
        for table in ("words", "fixations", "raw_gaze"):
            pd.testing.assert_frame_equal(saved[table], before[table])
        assert saved["column_names"] == before["column_names"]


# Two EyeLink reports as uploaded: a zero-padded trial number no mapping
# reads at first, and a second duration column no mapping keeps.
_UPLOADED_WORDS = pd.DataFrame(
    {
        "RECORDING_SESSION_LABEL": ["p1"] * 4 + ["p2"] * 4,
        "TRIAL_INDEX": [1, 1, 2, 2] * 2,
        "TRIAL_PAD": ["007", "007", "008", "008"] * 2,
        "IA_ID": [1, 2, 1, 2] * 2,
        "IA_LABEL": ["The", "cat", "A", "dog"] * 2,
        "IA_LEFT": [0, 50, 0, 50] * 2,
        "IA_RIGHT": [40, 90, 40, 90] * 2,
        "IA_TOP": [0] * 8,
        "IA_BOTTOM": [20] * 8,
    }
)
_UPLOADED_FIXATIONS = pd.DataFrame(
    {
        "RECORDING_SESSION_LABEL": ["p1", "p1", "p1", "p2", "p2", "p2"],
        "TRIAL_INDEX": [1, 1, 2, 1, 2, 2],
        "TRIAL_PAD": ["007", "007", "008", "007", "008", "008"],
        "CURRENT_FIX_X": [10.0, 60.0, 12.0, 20.0, 15.0, 70.0],
        "CURRENT_FIX_Y": [5.0] * 6,
        "CURRENT_FIX_DURATION": [100, 150, 90, 120, 110, 130],
        "DUR_ALT": [200, 250, 190, 220, 210, 230],
        "X_ALT": [11.0, 61.0, 13.0, 21.0, 16.0, 71.0],
    }
)


def added_through_the_upload_read(monkeypatch, uploads=None) -> dict:
    """The dataset ➕ Add dataset stores for ``uploads`` (by upload box; else
    the two reports), uploaded as the browser hands files over, read by the
    add screen's own upload read (`uploads._read_upload`) under the mapping it
    proposes, and added with the button."""
    at = _add_screen(monkeypatch, uploads)
    next(b for b in at.button if b.key == "wizard_finalize").click().run()
    assert not at.exception, at.exception
    return at.session_state["_datasets"][at.session_state["data_source_choice"]]


def _add_screen(monkeypatch, uploads=None):
    """The add screen with ``uploads`` read (`added_through_the_upload_read`),
    before ✅ Add dataset."""
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.dataio.data import adopt_source
    from scanpath_studio.ui import app
    from scanpath_studio.ui import uploads as uploads_mod
    from tests.conftest import APP_SCRIPT, answer_setup_step

    if uploads is None:
        uploads = {
            "col_map_words": Upload("words.csv", csv_bytes(_UPLOADED_WORDS)),
            "col_map_fix": Upload("fixations.csv", csv_bytes(_UPLOADED_FIXATIONS)),
        }

    def read(**kw):
        import streamlit as st

        upload = uploads.get(kw["state_prefix"])
        if upload is None:
            return pd.DataFrame()
        uploaded = [upload] if kw["multi"] else upload
        st.session_state[f"{kw['state_prefix']}_upload"] = uploaded
        frame = uploads_mod._read_upload(
            uploaded,
            kw["state_prefix"],
            multi=kw["multi"],
            kind=kw.get("kind"),
            raw_gaze=kw.get("raw_gaze", False),
        )
        adopt_source(frame)
        return frame

    monkeypatch.setattr(uploads_mod, "read_uploaded_frame", read)
    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
    answer_setup_step(at)
    at.run()
    assert not at.exception, at.exception
    return at


@pytest.mark.timeout(300)
def test_a_rerun_of_the_add_screen_plans_no_read_for_the_copy(monkeypatch):
    """The add screen describes the copy it will keep from the headers its
    fields read: a rerun with the files uploaded proposes no mapping again.
    What their read takes as text is planned when ✅ Add dataset runs
    (`test_the_copy_is_held_compressed_until_the_cache_saves_it`)."""
    import sys

    from scanpath_studio.dataio import data

    at = _add_screen(monkeypatch)
    # The fields' first picks read the files again, under the picked columns.
    at.run()
    assert not at.exception, at.exception
    proposed: list[str] = []
    for name in ("propose_word_schema", "propose_fixation_schema"):
        original = getattr(data, name)

        def counted(*args, _original=original, _name=name, **kwargs):
            proposed.append(_name)
            return _original(*args, **kwargs)

        for module in list(sys.modules.values()):
            if getattr(module, name, None) is original:
                monkeypatch.setattr(module, name, counted)
    at.run()
    assert not at.exception, at.exception
    assert proposed == []


def test_a_table_added_on_the_edit_screen_records_what_it_read_as_text():
    """A table added on ✏️ Edit dataset keeps a copy that records the ids its
    upload box read as text, as the add screen's copy of the same file does
    (`test_the_copy_is_held_compressed_until_the_cache_saves_it`)."""
    import streamlit as st

    st.session_state.clear()
    st.session_state["remap_add_upload_study_fixations"] = [
        Upload("fixations.csv", csv_bytes(_UPLOADED_FIXATIONS))
    ]
    table = dataset_editor._added_kept_table("study", "fixations")
    assert table is not None
    assert table.as_text == {"RECORDING_SESSION_LABEL"}


@pytest.mark.timeout(300)
def test_the_copy_is_held_compressed_until_the_cache_saves_it(monkeypatch):
    """With the recovery cache off, ➕ Add dataset holds the uploaded files
    compressed, under a loading card that counts them, and reading them gives
    back the bytes uploaded. The copy records the columns the add read as
    text: the ids auto-detection proposed, and the word text."""
    from scanpath_studio.shared import progress

    reported: list = []
    report = progress.report

    def recorded(*args, **kwargs):
        reported.append(kwargs.get("detail"))
        report(*args, **kwargs)

    monkeypatch.setattr(progress, "report", recorded)
    entry = added_through_the_upload_read(monkeypatch)
    assert {"words.csv", "fixations.csv"} <= set(reported)
    kept = entry[KEPT_UPLOAD_KEY]
    assert kept.tables[TableKind.FIXATIONS].as_text == {"RECORDING_SESSION_LABEL"}
    assert kept.tables[TableKind.WORDS].as_text == {
        "RECORDING_SESSION_LABEL",
        "IA_LABEL",
    }
    uploaded = {
        "fixations": csv_bytes(_UPLOADED_FIXATIONS),
        "words": csv_bytes(_UPLOADED_WORDS),
    }
    for kind, table in kept.tables.items():
        ((packed,),) = [table.files]
        assert packed.data != uploaded[str(kind)]
        assert packed.size == len(uploaded[str(kind)])
        assert [f.data for f in table.load()] == [uploaded[str(kind)]]


@pytest.mark.timeout(300)
def test_saving_the_untouched_editor_after_the_add_changes_nothing(monkeypatch):
    """A dataset added through the add screen's own upload read, saved from
    ✏️ Edit dataset with no field touched: the same frames, names and
    mapping."""
    from streamlit.testing.v1 import AppTest

    before = added_through_the_upload_read(monkeypatch)
    at = AppTest.from_function(_kept_upload_editor_app, default_timeout=60)
    at.session_state["_datasets"] = {"study": dict(before)}
    at.run()
    assert not at.exception, at.exception
    at.button(key="remap_apply_study").click().run()
    assert not at.exception, at.exception
    assert at.session_state["_remap_applied"] == "study"
    saved = at.session_state["_datasets"]["study"]
    for table in ("words", "fixations", "raw_gaze"):
        pd.testing.assert_frame_equal(saved[table], before[table])
    assert saved["column_names"] == before["column_names"]
    assert saved["schemas"] == before["schemas"]


@pytest.mark.timeout(300)
def test_raw_gaze_uploaded_on_the_add_screen_keeps_its_ids_as_written(monkeypatch):
    """Read by the add screen's own upload read: a zero-padded trial id in a
    Raw gaze table keeps its zeros, so its samples find their readings."""
    fixations = _UPLOADED_FIXATIONS.drop(columns="TRIAL_INDEX").rename(
        columns={"TRIAL_PAD": "trial_id"}
    )
    gaze = pd.DataFrame(
        {
            "RECORDING_SESSION_LABEL": ["p1", "p1", "p2"],
            "trial_id": ["007", "008", "007"],
            "TIMESTAMP": [0, 4, 0],
            "RIGHT_GAZE_X": [10.0, 12.0, 20.0],
            "RIGHT_GAZE_Y": [5.0, 5.0, 5.0],
        }
    )
    entry = added_through_the_upload_read(
        monkeypatch,
        {
            "col_map_fix": Upload("fixations.csv", csv_bytes(fixations)),
            "col_map_raw_gaze": Upload("gaze.csv", csv_bytes(gaze)),
        },
    )
    assert entry["schemas"]["raw_gaze"]["trial"] == "trial_id"
    assert set(entry["fixations"]["trial_id"]) == {"007", "008"}
    assert set(entry["raw_gaze"]["trial_id"]) == {"007", "008"}


@pytest.mark.timeout(300)
def test_monocular_sample_report_uploaded_on_the_add_screen_maps_its_eye(
    monkeypatch,
):
    """A sample report whose binocular average and left eye are ``.``
    throughout maps the right eye, and its blink reads as a missing sample."""
    fixations = _UPLOADED_FIXATIONS.drop(columns="TRIAL_INDEX").rename(
        columns={"TRIAL_PAD": "trial_id"}
    )
    gaze = pd.DataFrame(
        {
            "RECORDING_SESSION_LABEL": ["p1", "p1", "p1"],
            "trial_id": ["007", "007", "007"],
            "TIMESTAMP": [0, 4, 8],
            "AVERAGE_GAZE_X": [".", ".", "."],
            "AVERAGE_GAZE_Y": [".", ".", "."],
            "LEFT_GAZE_X": [".", ".", "."],
            "LEFT_GAZE_Y": [".", ".", "."],
            "RIGHT_GAZE_X": ["10.0", ".", "12.0"],
            "RIGHT_GAZE_Y": ["5.0", ".", "5.0"],
        }
    )
    entry = added_through_the_upload_read(
        monkeypatch,
        {
            "col_map_fix": Upload("fixations.csv", csv_bytes(fixations)),
            "col_map_raw_gaze": Upload("gaze.csv", csv_bytes(gaze)),
        },
    )
    schema = entry["schemas"]["raw_gaze"]
    assert (schema["x"], schema["y"]) == ("RIGHT_GAZE_X", "RIGHT_GAZE_Y")
    assert schema["participant"] == "RECORDING_SESSION_LABEL"
    assert not schema.get("text")
    x = entry["raw_gaze"]["x"].tolist()
    assert x[0] == 10.0 and np.isnan(x[1]) and x[2] == 12.0


def test_raw_gaze_fields_that_come_to_hold_the_proposed_ids_read_nothing_again(
    monkeypatch,
):
    """The add screen reads a Raw gaze table once: its fields taking the ids
    auto-detection proposed, as they do when they first draw, plan the same
    read."""
    import uuid

    from streamlit.testing.v1 import AppTest

    from scanpath_studio.ui import uploads

    gaze = pd.DataFrame(
        {
            "RECORDING_SESSION_LABEL": ["p1", "p2"],
            "trial_id": ["007", "007"],
            "TIMESTAMP": [0, 4],
            "RIGHT_GAZE_X": [10.0, 12.0],
            "RIGHT_GAZE_Y": [5.0, 5.0],
        }
    )
    reads = {"n": 0}
    real = uploads.read_table

    def counted(*args, **kwargs):
        reads["n"] += 1
        return real(*args, **kwargs)

    monkeypatch.setattr(uploads, "read_table", counted)

    def screen():
        import streamlit as st

        from scanpath_studio.ui import uploads

        uploads._read_upload(
            st.session_state["upload"],
            "col_map_raw_gaze",
            multi=False,
            kind=None,
            raw_gaze=True,
        )

    at = AppTest.from_function(screen, default_timeout=60)
    at.session_state["upload"] = Upload(f"{uuid.uuid4().hex}.csv", csv_bytes(gaze))
    at.run()
    assert not at.exception, at.exception
    assert reads["n"] == 1
    # The fields draw one by one: the Trial ID's first, then the reader's.
    at.session_state["col_map_raw_gaze_trial"] = "trial_id"
    at.run()
    assert not at.exception, at.exception
    at.session_state["col_map_raw_gaze_participant"] = "RECORDING_SESSION_LABEL"
    at.run()
    assert not at.exception, at.exception
    assert reads["n"] == 1


@pytest.mark.timeout(300)
def test_a_column_the_upload_read_left_out_is_offered_and_saved(monkeypatch):
    """Through the add screen's real upload read and the editor's real field
    grid: a column neither mapped nor kept at import is a choice, ✅ Save
    changes reads it from the files, and a Trial ID mapped to a zero-padded
    column keeps its zeros."""
    from streamlit.testing.v1 import AppTest

    entry = added_through_the_upload_read(monkeypatch)
    assert entry["schemas"]["fixations"]["trial"] == "TRIAL_INDEX"
    assert "DUR_ALT" in entry["dropped_columns"]["fixations"]

    at = AppTest.from_function(_kept_upload_editor_app, default_timeout=60)
    at.session_state["_datasets"] = {"study": entry}
    at.run()
    assert not at.exception, at.exception
    duration = at.selectbox(key=editor_key(at, "remap_study_fixations_duration"))
    assert {"DUR_ALT", "TRIAL_PAD"} <= set(duration.options)
    duration.set_value("DUR_ALT")
    at.selectbox(key=editor_key(at, "remap_study_fixations_x")).set_value("X_ALT")
    for table in ("words", "fixations"):
        at.multiselect(key=editor_key(at, f"remap_study_{table}_trial")).set_value(
            ["TRIAL_PAD"]
        )
    at.run()
    assert not at.exception, at.exception
    # The preview reads the files through the mapping in force too, a column
    # it no longer maps included.
    assert any("`1` → `007`" in m.value for m in at.markdown)
    assert any("`10` → `11`" in m.value for m in at.markdown)

    at.button(key="remap_apply_study").click().run()
    assert not at.exception, at.exception
    assert at.session_state["_remap_applied"] == "study"
    saved = at.session_state["_datasets"]["study"]
    assert sorted(saved["fixations"]["duration_ms"]) == [190, 200, 210, 220, 230, 250]
    assert sorted(saved["fixations"]["x"]) == [11.0, 13.0, 16.0, 21.0, 61.0, 71.0]
    for table in ("words", "fixations"):
        assert set(saved[table]["trial_id"]) == {"007", "008"}
    assert len(saved["words"]) == len(entry["words"])


def test_turning_the_character_box_merge_on_is_a_change_to_save():
    """On a dataset whose Words table is read from its copy, the merge switch
    alone makes the editor's changes unsaved."""
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.ui.dataset_editor import (
        aggregate_key,
    )

    at = AppTest.from_function(_kept_upload_editor_app, default_timeout=60).run()
    assert not at.exception, at.exception
    assert at.session_state["_remap_dirty"] is False
    at.toggle(key=aggregate_key("study")).set_value(True).run()
    assert not at.exception, at.exception
    assert at.session_state["_remap_dirty"] is True


def test_a_rerun_with_the_counts_shown_hashes_no_table(monkeypatch):
    """With the counts shown and a participant table attached, a rerun hashes
    no table in full: the conversions are cache entries, the stored tables are
    named, and the attached table is hashed once, the first time a key asks."""
    from types import SimpleNamespace

    from streamlit.testing.v1 import AppTest

    from scanpath_studio.dataio import data
    from scanpath_studio.dataio import metadata as md

    at = AppTest.from_function(_named_kept_upload_editor_app, default_timeout=60)
    at.session_state[md.SESSION_KEY] = SimpleNamespace(
        frame=pd.DataFrame({"participant_id": ["p1", "p2"], "age": [30, 40]}),
        source_name="participants.csv",
    )
    at.run()
    assert not at.exception, at.exception
    at.selectbox(key=editor_key(at, "remap_study_fixations_x")).set_value("FPOGD")
    at.run()
    assert not at.exception, at.exception
    at.button(key="remap_preview_census_study").click().run()
    assert not at.exception, at.exception
    hashed: list[int] = []
    real = data._compute_frame_fingerprint

    def counted(frame):
        hashed.append(len(frame))
        return real(frame)

    monkeypatch.setattr(data, "_compute_frame_fingerprint", counted)
    for _ in range(2):
        at.run()
        assert not at.exception, at.exception
    assert any("trials" in m.value.lower() for m in at.markdown), "no counts shown"
    assert hashed == []


def _held_conversions(at) -> int:
    """How many conversions `frame_cache` holds in ``at``'s session."""
    from scanpath_studio.dataio.data import _FRAME_CACHE_KEY
    from scanpath_studio.dataio.source_tables import Converted

    store = at.session_state[_FRAME_CACHE_KEY]
    held = [
        entry[1]
        for slot, entry in store.items()
        if isinstance(slot, str) and isinstance(entry, tuple) and len(entry) == 2
    ] + [
        value
        for slot, earlier in store.items()
        if isinstance(slot, tuple) and isinstance(earlier, list)
        for _key, value in earlier
    ]
    return sum(isinstance(value, Converted) for value in held)


def _counting_copy_work(monkeypatch) -> dict:
    """Count, in ``tabs``, the reads of a copy's first rows and of all of
    it, the conversions and the reading pairs."""
    from scanpath_studio.ui import dataset_editor

    calls = {"head": 0, "full": 0, "convert": 0, "pairs": 0}
    read = dataset_editor.read_kept_table

    def counted_read(table, kind, schema, *, head=False):
        calls["head" if head else "full"] += 1
        return read(table, kind, schema, head=head)

    def counted(name, original):
        def call(*args, **kwargs):
            calls[name] += 1
            return original(*args, **kwargs)

        return call

    monkeypatch.setattr(dataset_editor, "read_kept_table", counted_read)
    monkeypatch.setattr(
        dataset_editor, "convert", counted("convert", dataset_editor.convert)
    )
    monkeypatch.setattr(
        dataset_editor,
        "converted_reading_pairs",
        counted("pairs", dataset_editor.converted_reading_pairs),
    )
    return calls


def test_the_editor_reads_heads_and_the_counts_read_each_plan_once(monkeypatch):
    """The editor reads only the first rows of the files until the counts are
    asked for, which read each plan once. One conversion is held for ✅ Save
    changes — a pick lets the last one go, and the counts of a second mapping
    replace the first's — and Save stores it, reading and converting nothing
    more."""
    from streamlit.testing.v1 import AppTest

    calls = _counting_copy_work(monkeypatch)
    at = AppTest.from_function(_kept_upload_editor_app, default_timeout=60).run()
    at.selectbox(key=editor_key(at, "remap_study_fixations_x")).set_value("FPOGD").run()
    assert not at.exception, at.exception
    assert calls["head"] and not calls["full"] and not calls["convert"]
    at.button(key="remap_preview_census_study").click().run()
    assert not at.exception, at.exception
    # The words, read alike under both mappings, and each mapping's fixations.
    assert calls["full"] == 3
    at.selectbox(key=editor_key(at, "remap_study_fixations_x")).set_value(
        "dur_alt"
    ).run()
    assert not at.exception, at.exception
    assert _held_conversions(at) == 0
    at.button(key="remap_preview_census_study").click().run()
    assert not at.exception, at.exception
    assert _held_conversions(at) == 1
    counted = dict(calls)
    at.run()
    assert calls == counted
    at.button(key="remap_apply_study").click().run()
    assert not at.exception, at.exception
    assert at.session_state["_remap_applied"] == "study"
    assert calls == counted
    saved = at.session_state["_datasets"]["study"]
    assert sorted(saved["fixations"]["x"]) == [190, 200, 220, 250]


def _full_reads(monkeypatch) -> list:
    """The tables of a copy read in full from now on, in order."""
    from scanpath_studio.ui import dataset_editor

    full: list = []
    read = dataset_editor.read_kept_table

    def counted_read(table, kind, schema, *, head=False):
        if not head:
            full.append(kind)
        return read(table, kind, schema, head=head)

    monkeypatch.setattr(dataset_editor, "read_kept_table", counted_read)
    return full


def test_the_estimate_reads_the_files_once_the_mapping_changes(monkeypatch):
    """*Estimate from my data* measures the stored frames while the edit maps
    their geometry as saved, so the editor opens on an estimated screen
    without reading the files in full, a Duration picked or not. A coordinate
    picked anew reads the mapped tables' files, which the estimate then
    encloses; a pick the screen does not depend on reads nothing again."""
    from streamlit.testing.v1 import AppTest

    full = _full_reads(monkeypatch)
    at = AppTest.from_function(_kept_upload_editor_app, default_timeout=60).run()
    at.selectbox(key=editor_key(at, "remap_study_fixations_duration")).set_value(
        "FPOGD"
    ).run()
    at.segmented_control(key=editor_key(at, "edit_study_setup_screen_mode")).set_value(
        "Estimate from my data"
    ).run()
    assert not at.exception, at.exception
    assert full == []
    # The word boxes reach 90 px, the saved X 60.
    assert at.session_state["_remap_pending_setup"]["canvas_width"] == 100
    at.selectbox(key=editor_key(at, "remap_study_fixations_x")).set_value(
        "dur_alt"
    ).run()
    assert not at.exception, at.exception
    assert sorted(full) == [TableKind.FIXATIONS, TableKind.WORDS]
    assert at.session_state["_remap_pending_setup"]["canvas_width"] == 300
    full.clear()
    at.selectbox(key=editor_key(at, "remap_study_fixations_duration")).set_value(
        "dur"
    ).run()
    assert not at.exception, at.exception
    assert full == []
    assert at.session_state["_remap_pending_setup"]["canvas_width"] == 300


def test_the_estimate_follows_the_boxes_of_a_table_added_on_the_editor():
    """A dataset that kept a copy of its fixations, with Words added on ✏️
    Edit dataset: the screen estimated encloses the added table's boxes as
    they are mapped now, not as they were the first time it was measured."""
    import streamlit as st

    Kept = TestEditingADatasetThatKeptItsUpload
    raw_w, raw_f = Kept._raw()
    added = {"words": raw_w.assign(R2=[400.0, 900.0, 600.0])}
    entry = kept_upload_entry({"fixations": raw_f}, {"fixations": Kept._FIXATIONS})
    st.session_state.clear()
    st.session_state["_datasets"] = {"study": entry}
    pending = {"fixations": dict(Kept._FIXATIONS), "words": dict(Kept._WORDS)}
    width, _ = dataset_editor._editor_canvas_estimate("study", entry, pending, added)
    pending["words"]["right"] = "R2"
    assert dataset_editor._editor_canvas_estimate("study", entry, pending, added) == (
        dataset_editor._pending_canvas_estimate({"fixations": raw_f}, pending, added)
    )
    assert (
        dataset_editor._editor_canvas_estimate("study", entry, pending, added)[0]
        > width
    )


def test_a_screen_saved_as_an_estimate_is_estimated_again_on_request(monkeypatch):
    """A screen saved as an estimate keeps its size on ✏️ Edit dataset, and
    nothing is measured for it: a coordinate picked anew reads no file in
    full until *Re-estimate* is clicked."""
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.dataio.experimental_setup import SetupSnapshot

    Kept = TestEditingADatasetThatKeptItsUpload
    entry = Kept()._entry(words=Kept._raw()[0], fixations=Kept._raw()[1])
    setup = SetupSnapshot().to_dict()
    setup.update(canvas_width=3000, canvas_height=2000)
    setup["provenance"] = {**setup["provenance"], "screen": "estimated"}
    full = _full_reads(monkeypatch)
    at = AppTest.from_function(_kept_upload_editor_app, default_timeout=60)
    at.session_state["_datasets"] = {"study": {**entry, "setup": setup}}
    at.run()
    at.selectbox(key=editor_key(at, "remap_study_fixations_x")).set_value(
        "dur_alt"
    ).run()
    assert not at.exception, at.exception
    assert full == []
    assert at.session_state["_remap_pending_setup"]["canvas_width"] == 3000
    at.button(key="edit_study_setup_reestimate_btn").click().run()
    assert not at.exception, at.exception
    assert sorted(full) == [TableKind.FIXATIONS, TableKind.WORDS]
    assert at.session_state["_remap_pending_setup"]["canvas_width"] == 300
    assert not [c for c in at.caption if "Matches the current screen" in c.value]


def test_a_re_estimate_that_changes_nothing_says_so():
    """*Re-estimate* on a screen saved as the estimate it gives says that it
    matches, with the size, where the button was."""
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.dataio.experimental_setup import SetupSnapshot

    Kept = TestEditingADatasetThatKeptItsUpload
    entry = Kept()._entry(words=Kept._raw()[0], fixations=Kept._raw()[1])
    width, height = compute_canvas_size(entry["words"], entry["fixations"])
    setup = SetupSnapshot().to_dict()
    setup.update(canvas_width=width, canvas_height=height)
    setup["provenance"] = {**setup["provenance"], "screen": "estimated"}
    at = AppTest.from_function(_kept_upload_editor_app, default_timeout=60)
    at.session_state["_datasets"] = {"study": {**entry, "setup": setup}}
    at.run()
    at.button(key="edit_study_setup_reestimate_btn").click().run()
    assert not at.exception, at.exception
    assert f"Matches the current screen of {width} × {height} px." in [
        c.value for c in at.caption
    ]


def test_counts_of_a_mapping_no_longer_picked_are_let_go():
    """Picks put back as saved drop the conversion the counts made, and the
    request for them: the next change asks again."""
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.ui.dataset_editor import (
        _PREVIEW_CENSUS_KEY,
    )

    at = AppTest.from_function(_kept_upload_editor_app, default_timeout=60).run()
    saved = at.selectbox(key=editor_key(at, "remap_study_fixations_x")).value
    at.selectbox(key=editor_key(at, "remap_study_fixations_x")).set_value("FPOGD").run()
    at.button(key="remap_preview_census_study").click().run()
    assert not at.exception, at.exception
    assert _held_conversions(at) == 1
    at.selectbox(key=editor_key(at, "remap_study_fixations_x")).set_value(saved).run()
    assert not at.exception, at.exception
    assert _held_conversions(at) == 0
    assert _PREVIEW_CENSUS_KEY not in at.session_state
    at.selectbox(key=editor_key(at, "remap_study_fixations_x")).set_value("FPOGD").run()
    assert not at.exception, at.exception
    assert at.button(key="remap_preview_census_study") is not None


def test_a_save_that_changes_no_mapping_keeps_the_frames_and_the_copy(monkeypatch):
    """✅ Save changes after only a recording-setup number changed: the stored
    frames stay the same objects, and the copy too, and nothing is read or
    converted again."""
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.ui import dataset_editor

    calls = {"read": 0, "convert": 0}

    def counted(name, original):
        def call(*args, **kwargs):
            calls[name] += 1
            return original(*args, **kwargs)

        return call

    monkeypatch.setattr(
        dataset_editor,
        "read_kept_table",
        counted("read", dataset_editor.read_kept_table),
    )
    monkeypatch.setattr(
        dataset_editor, "convert", counted("convert", dataset_editor.convert)
    )
    at = AppTest.from_function(_kept_upload_editor_app, default_timeout=60).run()
    assert not at.exception, at.exception
    before = dict(at.session_state["_datasets"]["study"])
    number = next(w for w in at.number_input if "setup" in str(w.key))
    number.set_value(number.value + 1).run()
    assert not at.exception, at.exception
    calls.update(read=0, convert=0)
    at.button(key="remap_apply_study").click().run()
    assert not at.exception, at.exception
    assert at.session_state["_remap_applied"] == "study"
    saved = at.session_state["_datasets"]["study"]
    for table in ("words", "fixations", "raw_gaze", KEPT_UPLOAD_KEY):
        assert saved[table] is before[table]
    assert saved.get("setup") != before.get("setup")
    assert calls == {"read": 0, "convert": 0}


def test_a_copy_that_may_read_again_is_set_aside_not_dropped(monkeypatch):
    """The copy's files that cannot be read for a reason that may pass — the
    app out of memory — leave the dataset its copy: the editor says so, and
    edits from the stored frames until the page is reloaded without trying the
    files again."""
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.dataio.source_tables import kept_upload
    from scanpath_studio.ui import dataset_editor

    tries = {"n": 0}

    def out_of_memory(*_args, **_kwargs):
        tries["n"] += 1
        raise MemoryError

    monkeypatch.setattr(dataset_editor, "read_kept_table", out_of_memory)
    at = AppTest.from_function(_kept_upload_editor_app, default_timeout=60).run()
    assert not at.exception, at.exception
    assert kept_upload(at.session_state["_datasets"]["study"]) is not None
    assert any("ran out of memory" in w.value for w in at.warning)
    duration = at.selectbox(key=editor_key(at, "remap_study_fixations_duration"))
    assert duration.value == "duration_ms"
    seen = tries["n"]
    at.run()
    assert not at.exception, at.exception
    assert tries["n"] == seen
    assert any("until the page is reloaded" in w.value for w in at.warning)


@pytest.mark.parametrize("damage", ["footer", "columns"])
def test_a_cache_file_that_does_not_decode_is_damaged(tmp_path, damage):
    """A copy's cache file whose Parquet footer no longer decodes, or that
    holds other columns, is damaged — never an error that may pass. One that
    is gone says so."""
    from scanpath_studio.dataio.source_tables import (
        DamagedCopy,
        KeptFile,
        load_files,
        pack_files,
        save_files,
    )

    path = tmp_path / "copy.parquet"
    save_files(pack_files([KeptFile("f.csv", b"a,b\n1,2\n")]), path)
    data = path.read_bytes()
    if damage == "footer":
        flipped = bytes(b ^ 0xFF for b in data[-40:-8])
        path.write_bytes(data[:-40] + flipped + data[-8:])
    else:
        pd.DataFrame({"name": ["f.csv"], "data": ["text"], "size": [3]}).to_parquet(
            path
        )
    with pytest.raises(DamagedCopy):
        load_files(path)
    with pytest.raises(FileNotFoundError):
        load_files(tmp_path / "gone.parquet")


def test_a_setup_only_save_keeps_a_copy_set_aside(monkeypatch):
    """✅ Save changes of the recording setup alone, while the copy is set
    aside, keeps the frames and the copy."""
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.ui import dataset_editor

    def out_of_memory(*_args, **_kwargs):
        raise MemoryError

    monkeypatch.setattr(dataset_editor, "read_kept_table", out_of_memory)
    at = AppTest.from_function(_kept_upload_editor_app, default_timeout=60).run()
    assert not at.exception, at.exception
    assert any("until the page is reloaded" in w.value for w in at.warning)
    before = dict(at.session_state["_datasets"]["study"])
    number = next(w for w in at.number_input if "setup" in str(w.key))
    number.set_value(number.value + 1).run()
    at.button(key="remap_apply_study").click().run()
    assert not at.exception, at.exception
    assert at.session_state["_remap_applied"] == "study"
    saved = at.session_state["_datasets"]["study"]
    for table in ("words", "fixations", KEPT_UPLOAD_KEY):
        assert saved[table] is before[table]
    assert saved.get("setup") != before.get("setup")


def test_raw_gaze_an_edit_maps_as_saved_is_neither_read_nor_converted(monkeypatch):
    """Counting and saving an edit of the fixations alone keeps the stored raw
    gaze: its files are not read nor normalized, the saved raw gaze is the
    stored one, with its names, dropped columns and recipe — a column its
    mapping derives from text included — and its readings pair with
    themselves."""
    from dataclasses import replace

    from scanpath_studio.dataio import source_tables
    from scanpath_studio.dataio.source_tables import DeriveLine, kept_upload
    from scanpath_studio.ui import dataset_editor

    Kept = TestEditingADatasetThatKeptItsUpload
    raw_w, raw_f = Kept._raw()
    gaze = pd.DataFrame(
        {
            "subj": ["p1", "p1", "p2", "p3"],
            "tr": ["t1", "t1", "t2", "t9"],
            "time": [0, 4, 0, 0],
            "gx": [10.0, 12.0, 20.0, 30.0],
            "gy": [5.0, 5.0, 5.0, 5.0],
            "pupil": [3.0, 3.1, 2.9, 3.0],
            "code": ["t1-a", "t1-b", "t2-a", "t9-a"],
        }
    )
    gaze_schema = {
        "participant": "subj",
        "trial": "part",
        "timestamp": "time",
        "x": "gx",
        "y": "gy",
    }
    derive = DeriveLine("Extract with a regex", "code", pattern=r"(?P<part>t\d)")
    entry = kept_tables_entry(
        {
            TableKind.WORDS: kept_table("words", raw_w),
            TableKind.FIXATIONS: kept_table("fixations", raw_f),
            TableKind.RAW_GAZE: replace(kept_table("raw_gaze", gaze), derive=(derive,)),
        },
        {"words": Kept._WORDS, "fixations": Kept._FIXATIONS, "raw_gaze": gaze_schema},
    )
    assert "part" in entry["source_recipe"]["derived"]
    read, normalize = dataset_editor.read_kept_table, source_tables.normalize
    done: list = []

    def counted_read(table, kind, schema, *, head=False):
        done.append(("head" if head else "read", kind))
        return read(table, kind, schema, head=head)

    def counted_normalize(kind, *args, **kwargs):
        done.append(("normalize", kind))
        return normalize(kind, *args, **kwargs)

    monkeypatch.setattr(dataset_editor, "read_kept_table", counted_read)
    monkeypatch.setattr(source_tables, "normalize", counted_normalize)
    pending = {"fixations": {**Kept._FIXATIONS, "duration": "dur_alt"}}
    _census, pairs = dataset_editor._kept_census(
        "study", entry, kept_upload(entry), pending, {"participants": None}
    )
    assert ("p3", "t9", "p3", "t9") in set(
        pairs[
            ["old_participant", "old_trial", "new_participant", "new_trial"]
        ].itertuples(index=False, name=None)
    )
    problems, saved = Kept._apply(entry, pending)
    assert not problems
    assert not [step for step in done if step[1] == TableKind.RAW_GAZE]
    assert saved["raw_gaze"] is entry["raw_gaze"]
    assert sorted(saved["fixations"]["duration_ms"]) == [190, 200, 220, 250]
    for key in ("column_names", "dropped_columns"):
        assert saved[key]["raw_gaze"] == entry[key]["raw_gaze"]
    assert saved["source_recipe"]["derived"] == entry["source_recipe"]["derived"]


def _fixations_past_a_mebibyte(name: str):
    """The fixations, repeated past a mebibyte, kept as the file ``name``: a
    UTF-16 text export (``.txt``), else a CSV whose every row has a quoted
    note of line breaks."""
    from dataclasses import replace

    from scanpath_studio.dataio.source_tables import KeptFile, pack_files

    rows = pd.concat(
        [TestEditingADatasetThatKeptItsUpload._raw()[1]] * 6000, ignore_index=True
    )
    if name.endswith(".txt"):
        data = rows.to_csv(index=False, sep="\t").encode("utf-16")
    else:
        rows = rows.assign(note="line\n" * 40)
        data = csv_bytes(rows)
    assert len(data) > 1 << 20
    table = kept_table("fixations", rows)
    return replace(table, files=pack_files([KeptFile(name, data)]))


@pytest.mark.parametrize("name", ["fixations.txt", "fixations.csv"])
def test_a_head_read_is_the_first_rows_of_the_full_read(name):
    """A copy's first rows are read by the parser stopping after them, so a
    UTF-16 export and quoted fields holding line breaks read as in the full
    read, however far past a mebibyte the file runs."""
    from scanpath_studio.dataio.source_tables import HEAD_ROWS, read_kept_table

    table = _fixations_past_a_mebibyte(name)
    schema = TestEditingADatasetThatKeptItsUpload._FIXATIONS
    head = read_kept_table(table, TableKind.FIXATIONS, schema, head=True).frame
    full = read_kept_table(table, TableKind.FIXATIONS, schema).frame
    pd.testing.assert_frame_equal(head, full.head(HEAD_ROWS))


def _past_the_first_rows(layout: str):
    """A fixations file of several mebibytes in ``layout``, kept: as it was
    written, and damaged past its first rows."""
    import zipfile
    from dataclasses import replace

    from scanpath_studio.dataio.source_tables import (
        KeptFile,
        KeptTable,
        PackedFile,
        file_columns,
        new_token,
        pack_files,
    )

    rows = pd.concat(
        [TestEditingADatasetThatKeptItsUpload._raw()[1]] * 30000, ignore_index=True
    )
    if layout == "zip":

        def zipped(tail: bytes) -> bytes:
            archive = io.BytesIO()
            with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as members:
                members.writestr("a/fixations.csv", csv_bytes(rows))
                members.writestr("b/fixations.csv", csv_bytes(rows.head(4)) + tail)
            return archive.getvalue()

        name, data = "fixations.zip", zipped(b"")
        # The second member's last record opens a quote it never closes.
        (damaged,) = pack_files([KeptFile(name, zipped(b'"unclosed\n'))])
    elif layout == "zipped UTF-16":
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_STORED) as members:
            text = rows.to_csv(index=False, sep="\t").encode("utf-16")
            members.writestr("fixations.txt", text)
        name, data = "fixations.zip", archive.getvalue()
        # Its last row changed, so reading the file to its end fails its check.
        last = data.rindex("p2".encode("utf-16-le"))
        broken = data[:last] + "p9".encode("utf-16-le") + data[last + 4 :]
        (damaged,) = pack_files([KeptFile(name, broken)])
    elif layout == "feather":
        frames = io.BytesIO()
        rows.head(20000).to_feather(frames, chunksize=1000, compression="uncompressed")
        name, data = "fixations.feather", frames.getvalue()
        # The record batches of its middle half overwritten.
        quarter = len(data) // 4
        broken = data[:quarter] + b"\xff" * (2 * quarter) + data[3 * quarter :]
        (damaged,) = pack_files([KeptFile(name, broken)])
    else:
        name = "fixations.csv"
        if layout == "row labels":  # R's `write.table()`
            data = rows.to_csv(index_label=False).encode()
        else:
            data = csv_bytes(rows)
        if layout == "an overlong record":
            lines = data.split(b"\n")
            lines[5] += b",extra"
            data = b"\n".join(lines)
        # The first half compressed intact, then bytes that do not decompress.
        (half,) = pack_files([KeptFile(name, data[: len(data) // 2])])
        damaged = PackedFile(name, half.data + b"damaged", len(data))
    files = [KeptFile(name, data)]
    table = KeptTable(
        token=new_token(),
        columns=file_columns(files, "fixations"),
        multi=False,
        read_kind="fixations",
        keep=frozenset(),
        files=pack_files(files),
    )
    return table, replace(table, files=(damaged,))


@pytest.mark.parametrize(
    "layout",
    ["plain", "row labels", "an overlong record", "zip", "zipped UTF-16", "feather"],
)
def test_a_head_read_reads_no_further_than_its_rows(layout):
    """A copy's first rows read the same as the full read's, from the start
    of the file alone: a copy damaged past them still gives them, whether its
    first records hold a field the header does not name (row labels, or one
    record too long), it is a zip of several files or of UTF-16 text, or it is
    a Feather file. None of these files has rows past the head that change
    how it reads, which a head cannot see (`read_kept_table`)."""
    from scanpath_studio.dataio.source_tables import HEAD_ROWS, read_kept_table

    whole, damaged = _past_the_first_rows(layout)
    schema = TestEditingADatasetThatKeptItsUpload._FIXATIONS
    head = read_kept_table(damaged, TableKind.FIXATIONS, schema, head=True).frame
    full = read_kept_table(whole, TableKind.FIXATIONS, schema).frame
    pd.testing.assert_frame_equal(head, full.head(HEAD_ROWS))


def test_a_head_of_several_files_labels_its_rows_as_the_full_read():
    """Files that share a name, as ``scanpath-studio add`` reads them from
    their folders: the first rows carry the first file's label among them
    all, as ✅ Save changes reads it."""
    from scanpath_studio.dataio.source_tables import (
        KeptFile,
        KeptTable,
        file_columns,
        new_token,
        pack_files,
        read_kept_table,
    )

    Kept = TestEditingADatasetThatKeptItsUpload
    raw_f = Kept._raw()[1]
    files = [
        KeptFile(f"/data/reader-{s}/fixations.csv", csv_bytes(raw_f[raw_f.subj == s]))
        for s in ("p1", "p2")
    ]
    table = KeptTable(
        token=new_token(),
        columns=file_columns(files, "fixations"),
        multi=True,
        read_kind="fixations",
        keep=frozenset(),
        files=pack_files(files),
    )
    schema = {**Kept._FIXATIONS, "participant": "source_file"}
    head = read_kept_table(table, TableKind.FIXATIONS, schema, head=True).frame
    full = read_kept_table(table, TableKind.FIXATIONS, schema).frame
    assert set(head["source_file"]) == {"reader-p1/fixations"}
    pd.testing.assert_frame_equal(head, full.head(len(head)))


def test_a_head_read_shows_its_card_as_it_starts(monkeypatch):
    """A read of a copy's first rows reports before it starts, which shows
    the loading card it runs under; the rows kept, a second read reports
    nothing."""
    import streamlit as st

    from scanpath_studio.shared import progress
    from scanpath_studio.ui import dataset_editor

    done: list = []
    read = dataset_editor.read_kept_table
    monkeypatch.setattr(progress, "report", lambda **kw: done.append(kw.get("detail")))
    monkeypatch.setattr(
        dataset_editor,
        "read_kept_table",
        lambda *a, **kw: done.append("read") or read(*a, **kw),
    )
    st.session_state.clear()
    Kept = TestEditingADatasetThatKeptItsUpload
    table = kept_table("fixations", Kept._raw()[1])
    for _ in range(2):
        dataset_editor._kept_head(table, TableKind.FIXATIONS, Kept._FIXATIONS)
    assert done == [dataset_editor.TABLE_LABELS["fixations"], "read"]


def test_a_utf16_export_opens_the_editor_on_its_copy():
    """EyeLink Data Viewer's UTF-16 text export, past a mebibyte, opens the
    editor on its copy, which is not set aside."""
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.ui.dataset_editor import (
        _KEPT_SET_ASIDE_KEY,
    )

    Kept = TestEditingADatasetThatKeptItsUpload
    at = AppTest.from_function(_kept_upload_editor_app, default_timeout=120)
    at.session_state["_datasets"] = {
        "study": kept_tables_entry(
            {
                TableKind.WORDS: kept_table("words", Kept._raw()[0]),
                TableKind.FIXATIONS: _fixations_past_a_mebibyte("fixations.txt"),
            },
            {"words": Kept._WORDS, "fixations": Kept._FIXATIONS},
        )
    }
    at.run()
    assert not at.exception, at.exception
    assert _KEPT_SET_ASIDE_KEY not in at.session_state
    duration = at.selectbox(key=editor_key(at, "remap_study_fixations_duration"))
    assert "FPOGD" in duration.options


def test_a_column_only_a_later_file_holds_can_be_picked():
    """The editor's first rows come from the first file, with every column
    the files give under the plan: a field mapped to a column only a later
    file holds keeps the pick."""
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.dataio.source_tables import (
        KeptFile,
        KeptTable,
        file_columns,
        new_token,
        pack_files,
    )

    Kept = TestEditingADatasetThatKeptItsUpload
    raw_w, raw_f = Kept._raw()
    files = [
        KeptFile(
            "p1.csv", csv_bytes(raw_f[raw_f["subj"] == "p1"].drop(columns="FPOGD"))
        ),
        KeptFile("p2.csv", csv_bytes(raw_f[raw_f["subj"] == "p2"])),
    ]
    fixations = KeptTable(
        token=new_token(),
        columns=file_columns(files, "fixations"),
        multi=True,
        read_kind="fixations",
        keep=frozenset(),
        files=pack_files(files),
    )
    at = AppTest.from_function(_kept_upload_editor_app, default_timeout=60)
    at.session_state["_datasets"] = {
        "study": kept_tables_entry(
            {
                TableKind.WORDS: kept_table("words", raw_w),
                TableKind.FIXATIONS: fixations,
            },
            {"words": Kept._WORDS, "fixations": Kept._FIXATIONS},
        )
    }
    at.run()
    at.selectbox(key=editor_key(at, "remap_study_fixations_duration")).set_value(
        "FPOGD"
    ).run()
    at.run()
    assert not at.exception, at.exception
    duration = at.selectbox(key=editor_key(at, "remap_study_fixations_duration"))
    assert duration.value == "FPOGD"


def test_a_copy_whose_bytes_do_not_decompress_is_damaged():
    """Compressed bytes that no longer decompress say the copy is damaged, as
    a cache file that is not one does — never an error that may pass — read
    whole or, for the first rows, as they decompress."""
    from dataclasses import replace

    from scanpath_studio.dataio.source_tables import (
        DamagedCopy,
        PackedFile,
        read_kept_table,
    )

    damaged = PackedFile("fixations.csv", b"not compressed", 100)
    with pytest.raises(DamagedCopy):
        damaged.unpacked()
    table = replace(kept_table("fixations", pd.DataFrame({"a": [1]})), files=(damaged,))
    with pytest.raises(DamagedCopy):
        read_kept_table(table, TableKind.FIXATIONS, {}, head=True)


def test_the_files_are_read_for_the_mapping_the_fields_hold():
    """Before the fields draw, the files are read for the mapping they hold —
    a word box edge, a one-column Trial ID and a field emptied included —
    spelled as ✅ Save changes saves it, so Save finds that read."""
    import streamlit as st

    from scanpath_studio.ui.dataset_editor import (
        _edited_schemas,
        _editor_read_schema,
    )
    from scanpath_studio.ui.mapping_ui import NONE_OPTION

    Kept = TestEditingADatasetThatKeptItsUpload
    raw_w, raw_f = Kept._raw()
    entry = Kept()._entry(words=raw_w, fixations=raw_f)
    st.session_state.clear()
    st.session_state["remap_study_words_box_format"] = "edges"
    st.session_state["remap_study_words_left"] = "wid"
    st.session_state["remap_study_words_trial"] = ["tr"]
    st.session_state["remap_study_words_text"] = NONE_OPTION
    read = _editor_read_schema("study", entry, TableKind.WORDS)
    edited = _edited_schemas(
        entry, {"words": {"left": "wid", "trial": "tr", "text": None}}
    )
    assert read == edited["words"]
    assert (read["left"], read["trial"], read["text"]) == ("wid", "tr", None)


def _kept_upload_editor_app():
    """✏️ Edit dataset, field grid and footer, on a dataset that kept a copy
    of its files: the ``study`` dataset the test seeds, else one built here."""
    import streamlit as st

    from scanpath_studio.ui.app import _edit_open_dataset
    from scanpath_studio.ui.dataset_editor import (
        _render_remap_editor,
        render_dataset_editor_footer,
    )
    from tests.test_remap import TestEditingADatasetThatKeptItsUpload as Kept

    if "_datasets" not in st.session_state:
        raw_words, raw_fixations = Kept._raw()
        st.session_state["_datasets"] = {
            "study": Kept()._entry(words=raw_words, fixations=raw_fixations)
        }
    if "_harness_opened" not in st.session_state:
        st.session_state["_harness_opened"] = True
        st.session_state["data_source_choice"] = "study"
        _edit_open_dataset("study")
    stored = st.session_state["_datasets"]["study"]
    if st.session_state.get("_remap_applied"):
        return
    _render_remap_editor("study", stored)
    render_dataset_editor_footer(st.container())


def _named_kept_upload_editor_app():
    """`_kept_upload_editor_app`, with the stored dataset's tables named, as
    adding a dataset or restoring it names them."""
    import streamlit as st

    from scanpath_studio.dataio.data import assign_new
    from tests.test_remap import _kept_upload_editor_app

    for stored in (st.session_state.get("_datasets") or {}).values():
        assign_new(
            tuple(stored.get(t) for t in ("words", "fixations", "raw_gaze")), "added"
        )
    _kept_upload_editor_app()


def _setup_file_raw_tables() -> tuple[pd.DataFrame, pd.DataFrame]:
    """A Words table with *edge* boxes and a fixation table with a seconds
    duration and a composite trial id, every column under a name the app does
    not use — the case a setup file has to restate faithfully."""
    words = pd.DataFrame(
        {
            "reader": ["p1", "p1"],
            "session": ["s1", "s1"],
            "item": ["i1", "i1"],
            "wid": [1, 2],
            "token": ["Hello", "world"],
            "L": [10.0, 70.0],
            "R": [60.0, 130.0],
            "T": [20.0, 20.0],
            "B": [40.0, 40.0],
        }
    )
    fixations = pd.DataFrame(
        {
            "reader": ["p1", "p1"],
            "session": ["s1", "s1"],
            "item": ["i1", "i1"],
            "fx": [30.0, 100.0],
            "fy": [30.0, 30.0],
            "dur [s]": [0.2, 0.25],
            "alt_x": [333.0, 444.0],
        }
    )
    return words, fixations


_SETUP_WORD_SCHEMA = {
    "participant": "reader",
    "trial": ["session", "item"],
    "word_id": "wid",
    "text": "token",
    "left": "L",
    "right": "R",
    "top": "T",
    "bottom": "B",
}
_SETUP_FIX_SCHEMA = {
    "participant": "reader",
    "trial": ["session", "item"],
    "x": "fx",
    "y": "fy",
    "duration": "dur [s]",
}


def _setup_file_editor_app():
    """✏️ Edit dataset over the tables above, with the real field grid; its
    setup file lands in ``config``. ``_choose_alt_x`` maps X to a kept column."""
    import streamlit as st

    from scanpath_studio.dataio.data import harmonize_frames, normalize
    from scanpath_studio.dataio.data_fields import TableKind
    from scanpath_studio.ui.app import _edit_open_dataset
    from scanpath_studio.ui.dataset_editor import (
        _editor_setup_config,
        _render_remap_editor,
    )
    from tests.test_remap import (
        _SETUP_FIX_SCHEMA,
        _SETUP_WORD_SCHEMA,
        _setup_file_raw_tables,
    )

    if "_datasets" not in st.session_state:
        raw_words, raw_fix = _setup_file_raw_tables()
        added_words = normalize(TableKind.WORDS, raw_words, _SETUP_WORD_SCHEMA)
        added_fixations = normalize(
            TableKind.FIXATIONS, raw_fix, _SETUP_FIX_SCHEMA, keep_columns={"alt_x"}
        )
        words, fixations = harmonize_frames(added_words.frame, added_fixations.frame)
        st.session_state["_datasets"] = {
            "Lab": {
                "words": words,
                "fixations": fixations,
                "schemas": {
                    "words": _SETUP_WORD_SCHEMA,
                    "fixations": _SETUP_FIX_SCHEMA,
                },
                "composite_trial_columns": ["session", "item"],
                "column_names": {
                    "words": added_words.names.to_payload(),
                    "fixations": added_fixations.names.to_payload(),
                },
            }
        }
        st.session_state["data_source_choice"] = "Lab"
        _edit_open_dataset("Lab")
    stored = st.session_state["_datasets"]["Lab"]
    _render_remap_editor("Lab", stored)
    st.session_state["config"] = _editor_setup_config("Lab")


def _setup_file_footer_app():
    """That editor with its footer under it, as the ✏️ Edit dataset screen ends."""
    import streamlit as st

    from scanpath_studio.ui.dataset_editor import (
        render_dataset_editor_footer,
    )
    from tests.test_remap import _setup_file_editor_app

    _setup_file_editor_app()
    render_dataset_editor_footer(st.container())


def _setup_file_restore_app():
    """A fresh add screen restoring that file over the *original* files: the
    real ``column_mapping_ui`` for each table, its mapping in ``restored``."""
    import streamlit as st

    from scanpath_studio.dataio.data import propose_fixation_schema, propose_word_schema
    from scanpath_studio.ui.mapping_ui import (
        FIX_FIELD_SPECS,
        WORD_FIELD_SPECS,
        column_mapping_ui,
    )
    from scanpath_studio.ui.url_state import seed_column_mapping
    from tests.test_remap import _setup_file_raw_tables

    if "restored" not in st.session_state:
        seed_column_mapping(st.session_state["file"], overwrite=True)
    raw_words, raw_fix = _setup_file_raw_tables()
    st.session_state["restored"] = {
        "words": column_mapping_ui(
            raw_words,
            table_label="AOI",
            state_key_prefix="col_map_words",
            field_specs=WORD_FIELD_SPECS,
            proposed=propose_word_schema(raw_words),
        ),
        "fixations": column_mapping_ui(
            raw_fix,
            table_label="Fixations",
            state_key_prefix="col_map_fix",
            field_specs=FIX_FIELD_SPECS,
            proposed=propose_fixation_schema(raw_fix),
        ),
    }


class TestEditorSetupExport:
    """The ✏️ Edit dataset footer's ⬇️ Download setup file — the add screen's own export,
    for the screen that edits what it created.

    It exists so an already-added dataset's mapping can travel: a share link
    carries settings but never files, so "send them the files and this JSON" is
    the only way the recipient skips re-mapping by hand. Which means the file
    has to name **the files' columns**, not the stored frame's canonical ones.
    """

    def _names(self, table, schema, raw):
        return normalize(TableKind(table), raw, schema).names.to_payload()

    def test_a_stored_table_is_written_in_its_files_column_names(self):
        from scanpath_studio.ui.dataset_editor import (
            _setup_file_mapping,
        )

        raw_words, raw_fix = _setup_file_raw_tables()
        stored = {
            "column_names": {
                "words": self._names("words", _SETUP_WORD_SCHEMA, raw_words),
                "fixations": self._names("fixations", _SETUP_FIX_SCHEMA, raw_fix),
            }
        }
        # What the editor's pickers hold: the stored frame's canonical columns.
        pending = {
            "fixations": {
                "participant": "participant_id",
                "trial": ["session", "item"],
                "text_id": "text_id",
                "x": "alt_x",
                "y": "y",
                "duration": "duration_ms",
            },
            "words": {
                "participant": "participant_id",
                "trial": ["session", "item"],
                "word_id": "word_id",
                "text": "text",
                "x": "x",
                "y": "y",
                "width": "width",
                "height": "height",
                "left": None,
                "right": None,
                "top": None,
                "bottom": None,
            },
        }
        mapping, notes = _setup_file_mapping(pending, stored)

        assert mapping["col_map_fix_participant"] == "reader"
        assert mapping["col_map_fix_trial"] == ["session", "item"]
        # The pending edit, in the file's name; a seconds column by its own
        # name, which the add screen converts again.
        assert mapping["col_map_fix_x"] == "alt_x"
        assert mapping["col_map_fix_y"] == "fy"
        assert mapping["col_map_fix_duration"] == "dur [s]"
        # The app made the text id from the trial id: written unmapped, so the
        # add screen makes it again, never as a column the files lack.
        assert mapping["col_map_fix_text_id"] is None
        # A box read from edges is restated as those edges.
        assert mapping["col_map_words_box_format"] == "Edges"
        assert [mapping[f"col_map_words_{k}"] for k in ("left", "right")] == [
            "L",
            "R",
        ]
        assert [mapping[f"col_map_words_{k}"] for k in ("top", "bottom")] == [
            "T",
            "B",
        ]
        assert "col_map_words_width" not in mapping
        assert mapping["col_map_words_word_id"] == "wid"
        assert mapping["col_map_words_text"] == "token"
        assert notes == []

    def test_a_table_being_added_uses_the_add_screens_keys(self):
        """Its widgets carry an ``_add`` suffix in the editor; the file must
        not, or the add screen restores nothing for it."""
        from scanpath_studio.ui.dataset_editor import (
            _setup_file_mapping,
        )

        pending = {"words": {"trial": "item", "x": "x0", "y": "y0", "width": "w"}}
        mapping, notes = _setup_file_mapping(
            pending, {}, from_files={"words"}, box_formats={"words": "Origin + size"}
        )
        assert mapping["col_map_words_x"] == "x0"
        assert mapping["col_map_words_box_format"] == "Origin + size"
        # Trial ID is a multiselect on the add screen.
        assert mapping["col_map_words_trial"] == ["item"]
        assert not [k for k in mapping if "_add" in k]
        assert notes == []

    def test_what_a_restore_cannot_reproduce_is_said(self):
        from scanpath_studio.ui.dataset_editor import (
            _setup_file_mapping,
        )

        stored = {
            "column_names": {"fixations": {"trial_id": {"sources": ["item"]}}},
            "source_recipe": {"derived": ["item"], "steps": []},
        }
        _mapping, notes = _setup_file_mapping(
            {"fixations": {"trial": "trial_id"}}, stored
        )
        assert any("Extract IDs from file names or columns" in note for note in notes)
        # A dataset stored before the column-name map existed says so.
        _mapping, notes = _setup_file_mapping({"fixations": {"x": "x"}}, {})
        assert any("before the app recorded" in note for note in notes)

    def test_edit_then_restore_over_the_original_files_gives_the_same_mapping(
        self,
    ):
        """End to end: the real editor writes the file, and a fresh add screen
        restoring it over the original files maps them exactly as the edit
        does — including the edit itself (X → ``alt_x``)."""
        from streamlit.testing.v1 import AppTest

        editor = AppTest.from_function(_setup_file_editor_app, default_timeout=30)
        editor.run()
        assert not editor.exception, editor.exception
        editor.selectbox(key=editor_key(editor, "remap_Lab_fixations_x")).set_value(
            "alt_x"
        ).run()
        assert not editor.exception, editor.exception
        config = editor.session_state["config"]
        assert config["column_mapping_notes"] == []

        restore = AppTest.from_function(_setup_file_restore_app, default_timeout=30)
        restore.session_state["file"] = config["column_mapping"]
        restore.run()
        assert not restore.exception, restore.exception
        restored = restore.session_state["restored"]

        expected_fix = {**_SETUP_FIX_SCHEMA, "x": "alt_x"}
        for key, value in expected_fix.items():
            assert restored["fixations"][key] == value, key
        for key, value in _SETUP_WORD_SCHEMA.items():
            assert restored["words"][key] == value, key
        # And the frames it builds are the ones the edit saves.
        _raw_words, raw_fix = _setup_file_raw_tables()
        again = normalize(TableKind.FIXATIONS, raw_fix, restored["fixations"]).frame
        assert again["x"].tolist() == [333.0, 444.0]
        assert again["duration_ms"].tolist() == [200.0, 250.0]

    def test_the_editor_says_how_to_reach_a_column_it_does_not_offer(self):
        """The editor offers only the columns kept at import, so it names the
        way to the others: add the dataset again from its files."""
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_function(_setup_file_editor_app, default_timeout=30).run()
        assert not at.exception
        said = " ".join(c.value for c in at.caption)
        assert "Only columns kept during import are available." in said
        assert (
            "To use a column that is missing, remove the dataset and add it "
            "again from its files." in said
        )

    def test_the_footer_offers_both_halves_of_the_add_screens_pair(self):
        """The editor's last row is the add screen's pair — ⬇️ Download setup
        file · ✅ Save changes — in the add screen's column widths, so the two
        rows line up; what a restore cannot reproduce is said beside it."""
        from streamlit.testing.v1 import AppTest

        from scanpath_studio.ui.wizard import FOOTER_ROW_W
        from tests.conftest import find_keyed, page_nodes

        at = AppTest.from_function(_setup_file_footer_app, default_timeout=30).run()
        assert not at.exception, at.exception
        row, _ = find_keyed(at, "wizard_footer_row_edit")
        columns = [node for node, _ in page_nodes(row) if node.type == "column"]
        assert [c.weight for c in columns] == pytest.approx(
            [w / sum(FOOTER_ROW_W) for w in FOOTER_ROW_W]
        )
        (download,) = [
            n for n, _ in page_nodes(columns[0]) if n.type == "download_button"
        ]
        assert download.key == "remap_setup_download_Lab"
        assert download.label.endswith(" Download setup file")
        (save,) = [n for n, _ in page_nodes(columns[1]) if n.type == "button"]
        assert save.key == "remap_apply_Lab"
        assert save.label.endswith(" Save changes")
        assert not [c for c in at.caption if "needs fixing" in c.value]

        # A dataset stored before the app recorded its column names: the
        # file it saves needs fixing after a restore, and the footer says so.
        datasets = at.session_state["_datasets"]
        datasets["Lab"] = {
            k: v for k, v in datasets["Lab"].items() if k != "column_names"
        }
        at.session_state["_datasets"] = datasets
        at.run()
        assert not at.exception, at.exception
        notes = at.session_state["config"]["column_mapping_notes"]
        assert notes
        (said,) = [c.value for c in at.caption if "needs fixing" in c.value]
        assert all(note in said for note in notes)


class TestStimulusProvenanceOnRemap:
    """A broadcast copy carries the AOI trial it came from (`data.AOI_TRIAL_ID`),
    so ✏️ Edit dataset gets the stimulus table back exactly — one copy per AOI
    trial — whatever route each reading took."""

    _EDGE = {
        "word_id": "wid",
        "text": "txt",
        "left": "L",
        "right": "R",
        "top": "T",
        "bottom": "B",
    }
    _FIX = {
        "participant": "subj",
        "trial": "tr",
        "x": "fx",
        "y": "fy",
        "duration": "dur",
    }

    @staticmethod
    def _aoi(trials, texts, labels, **extra):
        n = len(trials)
        return pd.DataFrame(
            {
                "item": trials,
                "text": texts,
                "wid": list(range(n)),
                "txt": labels,
                "L": [0.0] * n,
                "R": [40.0] * n,
                "T": [0.0] * n,
                "B": [20.0] * n,
                **extra,
            }
        )

    @staticmethod
    def _fix(subjects, trials, texts, **extra):
        n = len(subjects)
        return pd.DataFrame(
            {
                "subj": subjects,
                "tr": trials,
                "text": texts,
                "fx": [10.0] * n,
                "fy": [5.0] * n,
                "dur": [100] * n,
                **extra,
            }
        )

    def _save(
        self,
        raw_w,
        word_schema,
        raw_f,
        fixation_schema,
        *,
        words_pick=None,
        fix_pick=None,
        keep_w=(),
        keep_f=(),
    ):
        """Load the pair as the wizard stores it, then press ✅ Save changes with
        the editor's own proposals (optionally re-picking one Trial ID)."""
        from scanpath_studio.dataio.data import harmonize_frames
        from scanpath_studio.ui.dataset_editor import (
            _FIX_REMAP_CANON,
            _WORD_REMAP_CANON,
            _remap_proposed,
        )

        words, fixations = harmonize_frames(
            normalize(
                TableKind.WORDS, raw_w, word_schema, keep_columns=set(keep_w) or None
            ).frame,
            normalize(
                TableKind.FIXATIONS,
                raw_f,
                fixation_schema,
                keep_columns=set(keep_f) or None,
            ).frame,
        )
        entry = {
            "words": words,
            "fixations": fixations,
            "raw_gaze": pd.DataFrame(),
            "schemas": {"words": word_schema, "fixations": fixation_schema},
        }
        pending = {
            "words": _remap_proposed(word_schema, words.columns, _WORD_REMAP_CANON),
            "fixations": _remap_proposed(
                fixation_schema, fixations.columns, _FIX_REMAP_CANON
            ),
        }
        if words_pick:
            pending["words"] = {**pending["words"], "trial": words_pick}
        if fix_pick:
            pending["fixations"] = {**pending["fixations"], "trial": fix_pick}
        problems, saved = TestStimulusLevelWordsRemap._apply(entry, pending)
        return words, problems, saved

    @staticmethod
    def _cells(words, reader, trial, column="text"):
        from scanpath_studio.dataio.readings import extract_trial

        return extract_trial(words, reader, trial)[column].tolist()

    def test_a_kept_column_that_differs_between_identical_trials_survives(self):
        """Two AOI trials with the same text and boxes but a different
        `cond` stay two trials; an unchanged save rewrites neither."""
        raw_w = self._aoi(
            ["t4", "t5"], ["T", "T"], ["same", "same"], cond=["easy", "hard"]
        )
        raw_w["wid"] = [0, 0]
        raw_f = self._fix(["p1", "p1", "p2", "p2"], ["t4", "t5", "t4", "t5"], ["T"] * 4)
        _before, problems, saved = self._save(
            raw_w,
            {**self._EDGE, "trial": "item", "text_id": "text"},
            raw_f,
            {**self._FIX, "text_id": "text"},
            keep_w=("cond",),
        )
        assert not problems
        for reader in ("p1", "p2"):
            assert self._cells(saved["words"], reader, "t4", "cond") == ["easy"]
            assert self._cells(saved["words"], reader, "t5", "cond") == ["hard"]

    def test_a_mixed_route_dataset_survives_a_new_fixation_trial_pick(self):
        """One reading joined by trial id, one by Text ID; a new fixations
        Trial ID pick re-joins both by text instead of refusing."""
        raw_w = self._aoi(["A", "B"], ["tA", "tB"], ["a", "b"])
        raw_f = self._fix(["p1", "p2"], ["A", "p2_B"], ["tA", "tB"], alt=["X1", "X2"])
        _before, problems, saved = self._save(
            raw_w,
            {**self._EDGE, "trial": "item", "text_id": "text"},
            raw_f,
            {**self._FIX, "text_id": "text"},
            fix_pick="alt",
            keep_f=("alt",),
        )
        assert not problems
        assert self._cells(saved["words"], "p1", "X1") == ["a"]
        assert self._cells(saved["words"], "p2", "X2") == ["b"]

    def _repeat_case(self, **kwargs):
        raw_w = self._aoi(["a1p1", "a1p2"], ["a1", "a1"], ["first", "second"])
        # The raw paragraph column a re-pick uses, kept as an extra field.
        raw_w["paragraph"] = raw_w["item"]
        raw_f = self._fix(
            ["r1", "r1", "r1"],
            ["a1p1", "a1p2", "a1p1"],
            ["a1"] * 3,
            TRIAL_INDEX=[1, 2, 3],
        )
        return self._save(
            raw_w,
            {**self._EDGE, "trial": "item", "text_id": "item"},
            raw_f,
            {**self._FIX, "trial": "TRIAL_INDEX", "text_id": "tr"},
            keep_w=("paragraph",),
            **kwargs,
        )

    def test_a_repeat_keeps_one_copy_of_its_boxes_under_the_default_proposal(self):
        """The chosen index stays the Trial ID on save."""
        before, problems, saved = self._repeat_case()
        assert not problems
        assert self._cells(before, "r1", "3") == ["first"]
        for trial, text in (
            ("1", ["first"]),
            ("3", ["first"]),
            ("2", ["second"]),
        ):
            assert self._cells(saved["words"], "r1", trial) == text, trial

    def test_a_repeat_keeps_one_copy_after_re_picking_the_words_trial_id(self):
        """The two trials still share the first paragraph."""
        _before, problems, saved = self._repeat_case(words_pick="paragraph")
        assert not problems
        for trial, text in (
            ("1", ["first"]),
            ("3", ["first"]),
            ("2", ["second"]),
        ):
            assert self._cells(saved["words"], "r1", trial) == text, trial

    def test_a_partial_join_during_a_save_is_shown_on_the_page(self):
        """The warning is raised inside the button's callback, so it is
        parked for the screen the save returns to."""
        import warnings

        import streamlit as st

        raw_w = self._aoi(["t1"], ["t1"], ["one"])
        raw_f = self._fix(["p1", "p2"], ["t1", "q"], ["t1", "zz"])
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            _before, problems, _saved = self._save(
                raw_w,
                {**self._EDGE, "trial": "item", "text_id": "text"},
                raw_f,
                {**self._FIX, "text_id": "text"},
            )
        assert not problems
        notices = st.session_state.get(dataset_editor.STIMULUS_JOIN_NOTICE_KEY)
        assert notices and "1 of 2 trials have word boxes" in notices[0]


class TestLegacyStoredRepeats:
    """A stored base link lets a remap recover the copied stimulus."""

    def test_two_saves_keep_every_readings_boxes(self):
        from scanpath_studio.dataio.data import (
            AOI_TRIAL_ID,
            BASE_TRIAL_ID,
            harmonize_frames,
        )
        from scanpath_studio.dataio.readings import extract_trial
        from scanpath_studio.ui.dataset_editor import (
            _FIX_REMAP_CANON,
            _WORD_REMAP_CANON,
            _remap_proposed,
        )

        word_schema = {
            "trial": "tr",
            "word_id": "wid",
            "text": "txt",
            "left": "L",
            "right": "R",
            "top": "T",
            "bottom": "B",
        }
        fixation_schema = {
            "participant": "subj",
            "trial": "tr",
            "text_id": "tx",
            "x": "fx",
            "y": "fy",
            "duration": "dur",
        }
        raw_w = pd.DataFrame(
            {
                "tr": ["a", "a", "b"],
                "wid": [0, 1, 0],
                "txt": ["The", "cat", "Dogs"],
                "L": [0.0, 50.0, 0.0],
                "R": [40.0, 90.0, 60.0],
                "T": [0.0, 0.0, 0.0],
                "B": [20.0, 20.0, 20.0],
            }
        )
        raw_f = pd.DataFrame(
            {
                "subj": ["r1", "r1", "r1", "r2"],
                "tr": ["a", "b", "a_r2", "a"],
                "tx": ["a", "b", "a", "a"],
                "alt": ["A1", "A2", "A3", "B1"],
                "TRIAL_INDEX": [1, 2, 3, 1],
                "fx": [10.0] * 4,
                "fy": [5.0] * 4,
                "dur": [100] * 4,
            }
        )
        words, fixations = harmonize_frames(
            normalize(TableKind.WORDS, raw_w, word_schema).frame,
            normalize(
                TableKind.FIXATIONS,
                raw_f,
                fixation_schema,
                keep_columns={"TRIAL_INDEX", "alt"},
            ).frame,
        )
        # Simulate a stored explicit link. Never recover it by parsing the label.
        words = words.drop(columns=[AOI_TRIAL_ID])
        fixations = fixations.assign(**{BASE_TRIAL_ID: ["a", "b", "a", "a"]})
        assert set(zip(words["participant_id"], words["trial_id"])) == {
            ("r1", "a"),
            ("r1", "a_r2"),
            ("r1", "b"),
            ("r2", "a"),
        }
        entry = {
            "words": words,
            "fixations": fixations,
            "raw_gaze": pd.DataFrame(),
            "schemas": {"words": word_schema, "fixations": fixation_schema},
        }
        cat, dogs = ["The", "cat"], ["Dogs"]
        saves = (
            (
                None,
                {
                    ("r1", "a"): cat,
                    ("r1", "a_r2"): cat,
                    ("r1", "b"): dogs,
                    ("r2", "a"): cat,
                },
            ),
            (
                "alt",
                {
                    ("r1", "A1"): cat,
                    ("r1", "A3"): cat,
                    ("r1", "A2"): dogs,
                    ("r2", "B1"): cat,
                },
            ),
        )
        for fix_pick, expected in saves:
            pending = {
                "words": _remap_proposed(
                    word_schema, entry["words"].columns, _WORD_REMAP_CANON
                ),
                "fixations": _remap_proposed(
                    fixation_schema, entry["fixations"].columns, _FIX_REMAP_CANON
                ),
            }
            if fix_pick:
                pending["fixations"] = {**pending["fixations"], "trial": fix_pick}
            problems, entry = TestStimulusLevelWordsRemap._apply(entry, pending)
            assert not problems
            for (reader, trial), text in expected.items():
                got = extract_trial(entry["words"], reader, trial)["text"].tolist()
                assert got == text, (fix_pick, reader, trial, got)


class TestEditorEstimateUsesPendingMapping:
    """*Estimate from my data* on ✏️ Edit dataset measures the data as it will
    be **saved** — the pending mapping, and a table being added — not the
    stored frame's old coordinates."""

    def test_a_remapped_coordinate_is_what_the_estimate_encloses(self):
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_function(_setup_file_editor_app, default_timeout=30)
        at.run()
        at.selectbox(key=editor_key(at, "remap_Lab_fixations_x")).set_value(
            "alt_x"
        ).run()
        at.segmented_control(
            key=editor_key(at, "edit_Lab_setup_screen_mode")
        ).set_value("Estimate from my data").run()
        assert not at.exception, at.exception
        # The old X reaches 100 and the boxes 130; the new X reaches 444.
        assert at.session_state["_remap_pending_setup"]["canvas_width"] == 500

    def test_a_table_being_added_counts_towards_the_estimate(self):
        from scanpath_studio.ui.dataset_editor import (
            _pending_canvas_estimate,
        )

        _raw_words, raw_fix = _setup_file_raw_tables()
        stored = {
            "fixations": normalize(
                TableKind.FIXATIONS, raw_fix, _SETUP_FIX_SCHEMA
            ).frame
        }
        added_words = pd.DataFrame(
            {"item": ["i1"], "L": [1000.0], "R": [1450.0], "T": [900.0], "B": [950.0]}
        )
        pending = {
            "fixations": {"x": "x", "y": "y"},
            "words": {"left": "L", "right": "R", "top": "T", "bottom": "B"},
        }
        assert _pending_canvas_estimate(stored, pending, {}) == (100, 100)
        assert _pending_canvas_estimate(stored, pending, {"words": added_words}) == (
            1500,
            1000,
        )


def _two_readings() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Two readings of one text by one reader (trials r1/r2, both in block
    "b1") — the case a coarser Trial ID silently merges."""
    raw_fix = pd.DataFrame(
        {
            "subj": ["p1"] * 4,
            "tr": ["r1", "r1", "r2", "r2"],
            "block": ["b1"] * 4,
            "fx": [10.0, 20.0, 30.0, 40.0],
            "fy": [5.0, 5.0, 5.0, 5.0],
            "alt_x": [110.0, 120.0, 130.0, 140.0],
            "dur": [100, 100, 100, 100],
        }
    )
    schema = {
        "participant": "subj",
        "trial": "tr",
        "x": "fx",
        "y": "fy",
        "duration": "dur",
    }
    fixations = normalize(
        TableKind.FIXATIONS, raw_fix, schema, keep_columns={"block", "alt_x"}
    ).frame
    raw_words = pd.DataFrame(
        {
            "tr": ["r1", "r2"],
            "wid": [1, 1],
            "w": ["Hi", "Hi"],
            "x": [0, 0],
            "y": [0, 0],
            "width": [50, 50],
            "height": [20, 20],
        }
    )
    words = normalize(
        TableKind.WORDS,
        raw_words,
        {
            "trial": "tr",
            "word_id": "wid",
            "text": "w",
            "x": "x",
            "y": "y",
            "width": "width",
            "height": "height",
        },
    ).frame
    return words, fixations


_IDENTITY_PICKS = {
    "participant": "participant_id",
    "trial": "trial_id",
    "text_id": "text_id",
    "x": "x",
    "y": "y",
}


class TestPendingChangePreview:
    """✏️ Edit dataset says what ✅ Save changes will do to the ids and
    coordinates before it does — a few rows always, the counts and joins on
    request."""

    def test_an_untouched_mapping_previews_nothing(self):
        from scanpath_studio.ui.dataset_editor import (
            pending_value_changes,
        )

        _words, fixations = _two_readings()
        assert pending_value_changes(fixations, dict(_IDENTITY_PICKS)) == []

    def test_a_changed_pick_shows_rows_now_and_after(self):
        from scanpath_studio.ui.dataset_editor import (
            pending_value_changes,
        )

        _words, fixations = _two_readings()
        pending = {**_IDENTITY_PICKS, "trial": "block", "x": "alt_x"}
        rows = {row["field"]: row for row in pending_value_changes(fixations, pending)}
        assert set(rows) == {"trial", "x"}
        assert rows["trial"]["now"] == ["r1", "r2"]
        assert rows["trial"]["after"] == ["b1", "b1"]
        assert rows["x"]["now"][:2] == ["10", "20"]
        assert rows["x"]["after"][:2] == ["110", "120"]

    def test_the_census_counts_merged_readings_and_broken_joins(self):
        from scanpath_studio.ui.dataset_editor import (
            pending_census,
        )

        words, fixations = _two_readings()
        pending = {"fixations": {**_IDENTITY_PICKS, "trial": "block"}}
        readers = pd.DataFrame({"participant_id": ["p1"], "age": [30]})
        trials = pd.DataFrame({"trial_id": ["r1", "r2"], "cond": ["a", "b"]})
        census = {
            row["what"]: (row["now"], row["after"])
            for row in pending_census(
                {"words": words, "fixations": fixations},
                pending,
                {"participants": readers, "trials": trials},
            )
        }
        # Two readings become one scanpath…
        assert census["Trials"] == (2, 1)
        # …which no word box and no trial-table row is keyed by any more.
        assert census["Trials with word boxes"] == ("2 of 2", "0 of 1")
        assert census["Trials in the trial table"] == ("2 of 2", "0 of 1")
        # The readers are untouched.
        assert census["Participants in the participant table"] == ("1 of 1", "1 of 1")

    def test_the_editor_shows_it_and_counts_on_request(self):
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_function(_setup_file_editor_app, default_timeout=30)
        at.run()
        assert not [m for m in at.markdown if "What Save changes will do" in m.value]
        at.selectbox(key=editor_key(at, "remap_Lab_fixations_x")).set_value(
            "alt_x"
        ).run()
        assert not at.exception, at.exception
        preview = next(m.value for m in at.markdown if "Fixations · X" in m.value)
        assert "`30` → `333`" in preview
        at.button(key="remap_preview_census_Lab").click().run()
        assert not at.exception, at.exception
        table = at.dataframe[-1].value
        assert table.iloc[0].tolist() == ["Trials", "1", "1"]


def test_a_reading_the_edited_mapping_leaves_out_lists_its_annotations():
    """Converted from the copy under each mapping, a reading whose every row
    the edited one leaves out is listed, with the annotations losing it; one
    that keeps some rows keeps its reading."""
    from scanpath_studio.dataio.source_tables import Converted
    from scanpath_studio.ui.dataset_editor import (
        converted_reading_pairs,
        reading_changes,
        reading_keys,
    )

    def converted(fixations: pd.DataFrame) -> Converted:
        return Converted(pd.DataFrame(), fixations, pd.DataFrame(), {}, None, ())

    now = pd.DataFrame(
        {"participant_id": ["p1", "p1", "p2", "p2"], "trial_id": ["a", "a", "b", "c"]}
    )
    # Rows 1 and 3 left out: p1's reading keeps row 0, p2's reading c has none.
    after = now.loc[[0, 2]].assign(trial_id=["a", "b"])
    pairs = converted_reading_pairs(reading_keys(converted(now)), converted(after))
    changes = reading_changes(
        pairs, {("p2", "c"): {"note": "check"}, ("p1", "a"): {"note": "kept"}}
    )
    assert changes[["old_participant", "old_trial", "change"]].values.tolist() == [
        ["p2", "c", "Left out"]
    ]
    assert changes.loc[0, "annotations losing their reading"] == "Whole trial · check"


def test_a_save_that_leaves_a_screen_without_fixations_says_so_on_the_page():
    """✅ Save changes on a dataset that kept its files: a screen with word boxes
    and no fixations is named under the success line, even when the preview
    already made the conversion the save stores, so no warning fires then."""
    import warnings

    import streamlit as st

    from scanpath_studio.ui import dataset_editor

    raw_w = pd.DataFrame(
        {
            "subj": ["p1"] * 4,
            "tr": ["t1"] * 4,
            "page": ["a", "a", "b", "b"],
            "wid": [0, 1, 0, 1],
            "txt": ["The", "cat", "Dogs", "bark"],
            "L": [0.0, 50.0, 0.0, 50.0],
            "R": [40.0, 90.0, 40.0, 90.0],
            "T": [0.0] * 4,
            "B": [20.0] * 4,
        }
    )
    raw_f = pd.DataFrame(
        {
            "subj": ["p1", "p1"],
            "tr": ["t1", "t1"],
            "page": ["a", "a"],
            "fx": [10.0, 60.0],
            "fy": [5.0, 5.0],
            "dur": [100, 150],
            "dur_alt": [110, 160],
        }
    )
    schemas = {
        "words": {
            **TestStimulusLevelWordsRemap._WORD_SCHEMA,
            "participant": "subj",
            "screen_id": "page",
        },
        "fixations": {**TestStimulusLevelWordsRemap._FIX_SCHEMA, "screen_id": "page"},
    }
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        entry = kept_upload_entry({"words": raw_w, "fixations": raw_f}, schemas)
        # A changed mapping, so the save converts the kept files again; the
        # preview converts first, so the save's conversion is a cache hit.
        pending = {
            "words": schemas["words"],
            "fixations": {**schemas["fixations"], "duration": "dur_alt"},
        }
        st.session_state.clear()
        st.session_state["data_source_choice"] = "study"
        st.session_state["_datasets"] = {"study": entry}
        st.session_state["_remap_pending_schemas"] = pending
        st.session_state["_remap_added_tables"] = []
        kept = entry[KEPT_UPLOAD_KEY].with_aggregate(
            aggregate=dataset_editor._aggregating("study", entry)
        )
        dataset_editor._kept_conversion(
            entry, kept, dataset_editor._edited_schemas(entry, pending)
        )
        dataset_editor._apply_remap()
        problems = st.session_state.get("_remap_problems")
        saved = st.session_state["_datasets"]["study"]
    assert sorted(saved["fixations"]["duration_ms"]) == [110, 160]
    assert not problems
    notices = st.session_state.get(dataset_editor.STIMULUS_JOIN_NOTICE_KEY)
    assert notices and any("p1/t1/b" in notice for notice in notices), notices
