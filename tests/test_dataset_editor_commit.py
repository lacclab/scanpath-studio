"""✏️ Edit dataset's commit boundary: what Cancel discards and Save commits.

Each test drives the real editor (``dataset_editor._render_remap_editor``) and its
lifecycle callbacks (``app._edit_open_dataset`` / ``close_dataset_editor`` /
``dataset_editor._apply_remap``) in an isolated ``AppTest`` over a small stored dataset.
"""

from __future__ import annotations

import pytest
from streamlit.testing.v1 import AppTest

from tests.conftest import editor_key, is_restored


def _probe_entry(kind: str = "fixations") -> dict:
    """The stored Probe dataset: Fixations, and Words too for ``"words"``."""
    import pandas as pd

    from scanpath_studio.dataio.data import normalize
    from scanpath_studio.dataio.data_fields import TableKind

    fix_raw = pd.DataFrame(
        {
            "reader": ["p1", "p1"],
            "item": ["t1", "t1"],
            "block": ["b1", "b1"],
            "fx": [100, 110],
            "fy": [200, 210],
            "dwell": [250, 260],
            "alternative": [333, 343],
        }
    )
    fixation_schema = {
        "participant": "reader",
        "trial": ["item", "block"],
        "x": "fx",
        "y": "fy",
        "duration": "dwell",
    }
    fixations = normalize(
        TableKind.FIXATIONS,
        fix_raw,
        fixation_schema,
        keep_columns={"alternative", "block", "item"},
    )
    entry = {
        "fixations": fixations.frame,
        "schemas": {"fixations": fixation_schema},
        "column_names": {"fixations": fixations.names.to_payload()},
        "composite_trial_columns": ["item", "block"],
    }
    if kind == "words":
        word_raw = pd.DataFrame(
            {
                "reader": ["p1", "p1"],
                "item": ["t1", "t1"],
                "block": ["b1", "b1"],
                "wid": [1, 2],
                "txt": ["Hi", "there"],
                "L": [0.0, 50.0],
                "R": [40.0, 90.0],
                "T": [0.0, 0.0],
                "B": [20.0, 20.0],
                "IA_DWELL_TIME": [100, 200],
            }
        )
        word_schema = {
            "participant": "reader",
            "trial": ["item", "block"],
            "word_id": "wid",
            "text": "txt",
            "left": "L",
            "right": "R",
            "top": "T",
            "bottom": "B",
            "measure_tfd": "IA_DWELL_TIME",
        }
        entry["words"] = normalize(
            TableKind.WORDS, word_raw, word_schema, keep_columns={"item", "block"}
        ).frame
        entry["schemas"]["words"] = word_schema
    return entry


def _editor_app(kind: str = "fixations") -> None:
    import streamlit as st

    from scanpath_studio.shared.constants import DATASET_EDITOR_OPEN_KEY
    from scanpath_studio.ui.app import (
        _edit_open_dataset,
        close_dataset_editor,
    )
    from scanpath_studio.ui.dataset_editor import (
        _apply_remap,
        _render_remap_editor,
    )
    from tests.test_dataset_editor_commit import _probe_entry

    name = "Probe"
    if "_datasets" not in st.session_state:
        st.session_state["_datasets"] = {name: _probe_entry(kind)}
        st.session_state["data_source_choice"] = name
        _edit_open_dataset(name)
    st.button("Close", on_click=close_dataset_editor)
    st.button("Reopen", on_click=_edit_open_dataset, args=(name,))
    st.button("Save", on_click=_apply_remap)
    if st.session_state.get(DATASET_EDITOR_OPEN_KEY):
        _render_remap_editor(name, st.session_state["_datasets"][name])
        st.session_state["pending_probe"] = st.session_state["_remap_pending_schemas"]


def _close_and_reopen(at: AppTest) -> AppTest:
    at.button[0].click().run()
    at.button[1].click().run()
    assert not at.exception
    return at


def test_saving_a_changed_mapping_requests_a_trial_identity_check():
    from scanpath_studio.ui import dialogs
    from tests.conftest import armed_dialog

    at = AppTest.from_function(_editor_app).run()
    at.multiselect(key=editor_key(at, "remap_Probe_fixations_trial")).set_value(
        ["item"]
    ).run()
    assert armed_dialog(at) is None
    next(button for button in at.button if button.label == "Save").click().run()
    assert not at.exception
    assert armed_dialog(at) == dialogs.MappingSaved("Probe")


class TestCancelledMappingDoesNotReturn:
    def test_a_cancelled_x_pick_reopens_on_the_saved_column(self):
        at = AppTest.from_function(_editor_app).run()
        at.selectbox(key=editor_key(at, "remap_Probe_fixations_x")).set_value(
            "alternative"
        ).run()
        assert at.session_state["_remap_dirty"]
        _close_and_reopen(at)
        assert at.selectbox(key=editor_key(at, "remap_Probe_fixations_x")).value == "x"
        assert at.session_state["pending_probe"]["fixations"]["x"] == "x"
        assert not at.session_state["_remap_dirty"]
        # Saving the untouched reopened editor keeps the stored values.
        at.button[2].click().run()
        stored = at.session_state["_datasets"]["Probe"]["fixations"]
        assert stored["x"].tolist() == [100, 110]

    def test_a_cancelled_recording_setup_choice_does_not_return(self):
        # The setup form persists its widgets across runs and seeds them with
        # `setdefault`, so the end of an edit has to clear them too.
        at = AppTest.from_function(_editor_app).run()
        mode = at.segmented_control(
            key=editor_key(at, "edit_Probe_setup_geometry_mode")
        )
        saved = mode.value
        other = next(o for o in mode.options if o != saved)
        mode.set_value(other).run()
        _close_and_reopen(at)
        assert (
            at.segmented_control(
                key=editor_key(at, "edit_Probe_setup_geometry_mode")
            ).value
            == saved
        )

    def test_a_draft_survives_reruns_within_one_edit(self):
        at = AppTest.from_function(_editor_app).run()
        at.selectbox(key=editor_key(at, "remap_Probe_fixations_x")).set_value(
            "alternative"
        ).run()
        at.run()
        assert (
            at.selectbox(key=editor_key(at, "remap_Probe_fixations_x")).value
            == "alternative"
        )
        assert at.session_state["_remap_dirty"]

    def test_a_cancelled_composite_trial_id_comes_back_composed(self):
        at = AppTest.from_function(_editor_app).run()
        trial = at.multiselect(key=editor_key(at, "remap_Probe_fixations_trial"))
        assert list(trial.value) == ["item", "block"]
        trial.set_value(["item"]).run()
        _close_and_reopen(at)
        trial = at.multiselect(key=editor_key(at, "remap_Probe_fixations_trial"))
        assert list(trial.value) == ["item", "block"]
        assert not at.session_state["_remap_dirty"]

    def test_a_cancelled_measure_clear_comes_back(self):
        # The stored box's format is fixed (`TestAStoredWordBoxCannotBeMappedAsEdges`),
        # so the measure is the Words edit to cancel here.
        at = AppTest.from_function(_editor_app, kwargs={"kind": "words"}).run()
        assert not at.exception
        measure = at.selectbox(key=editor_key(at, "remap_Probe_words_measure_tfd"))
        assert measure.value == "total_fixation_duration_ms"
        measure.set_value(None).run()
        assert at.session_state["_remap_dirty"]
        _close_and_reopen(at)
        assert (
            at.selectbox(key=editor_key(at, "remap_Probe_words_measure_tfd")).value
            == "total_fixation_duration_ms"
        )
        assert (
            at.radio(key=editor_key(at, "remap_Probe_words_box_format")).value
            == "Origin + size"
        )
        assert not at.session_state["_remap_dirty"]

    def test_touch_marks_from_a_cancelled_edit_are_dropped(self):
        from scanpath_studio.ui.mapping_ui import TOUCHED_FIELDS_KEY

        at = AppTest.from_function(_editor_app).run()
        at.selectbox(key=editor_key(at, "remap_Probe_fixations_x")).set_value(
            "alternative"
        ).run()
        assert "remap_Probe_fixations_x" in at.session_state[TOUCHED_FIELDS_KEY]
        _close_and_reopen(at)
        touched = at.session_state[TOUCHED_FIELDS_KEY]
        assert not any(str(key).startswith("remap_") for key in touched)


def _invalid_mapping_app() -> None:
    import pandas as pd
    import streamlit as st

    from scanpath_studio.dataio.data import normalize
    from scanpath_studio.dataio.data_fields import TableKind
    from scanpath_studio.ui.dataset_editor import (
        _apply_remap,
        render_dataset_editor_footer,
    )

    if "_datasets" not in st.session_state:
        fix_raw = pd.DataFrame(
            {
                "participant_id": ["p1", "p1"],
                "trial_id": ["t1", "t1"],
                "screen_id": ["a", "b"],
                "screen_index": [1, 2],
                "block": ["same", "same"],
                "x": [10, 20],
                "y": [20, 30],
                "duration_ms": [200, 250],
            }
        )
        fixation_schema = {
            "participant": "participant_id",
            "trial": "trial_id",
            "screen_id": "screen_id",
            "screen_index": "screen_index",
            "x": "x",
            "y": "y",
            "duration": "duration_ms",
        }
        word_raw = pd.DataFrame(
            {
                "participant_id": ["p1", "p1"],
                "trial_id": ["t1", "t1"],
                "screen_id": ["a", "b"],
                "screen_index": [1, 2],
                "word_id": [1, 2],
                "text": ["Hi", "there"],
                "alt_text": ["Yo", "you"],
                "x": [0.0, 50.0],
                "y": [0.0, 0.0],
                "width": [40.0, 40.0],
                "height": [20.0, 20.0],
            }
        )
        word_schema = {
            "participant": "participant_id",
            "trial": "trial_id",
            "screen_id": "screen_id",
            "screen_index": "screen_index",
            "word_id": "word_id",
            "text": "text",
            "x": "x",
            "y": "y",
            "width": "width",
            "height": "height",
        }
        st.session_state["_datasets"] = {
            "Probe": {
                "fixations": normalize(
                    TableKind.FIXATIONS,
                    fix_raw,
                    fixation_schema,
                    keep_columns={"block"},
                ).frame,
                "words": normalize(
                    TableKind.WORDS, word_raw, word_schema, keep_columns={"alt_text"}
                ).frame,
                "schemas": {"fixations": fixation_schema, "words": word_schema},
            }
        }
        st.session_state["data_source_choice"] = "Probe"
        st.session_state["fixation_schema"] = fixation_schema
        st.session_state["word_schema"] = word_schema
    st.session_state["_remap_pending_schemas"] = {
        "words": {**st.session_state["word_schema"], "text": "alt_text"},
        "fixations": {
            **st.session_state["fixation_schema"],
            "screen_id": st.session_state.get("screen_pick", "block"),
        },
    }
    st.button("Save", on_click=_apply_remap)
    render_dataset_editor_footer(st.container())


class TestAnInvalidStoredMappingIsReportedNotRaised:
    def test_the_failure_is_an_editor_problem_and_nothing_is_saved(self):
        at = AppTest.from_function(_invalid_mapping_app).run()
        at.button[0].click().run()
        assert not at.exception
        problems = at.session_state["_remap_problems"]
        assert list(problems) == ["fixations"]
        assert "screen_index" in problems["fixations"][0]
        # Shown at the foot of the editor, named after its table.
        assert any(
            "Fixations" in error.value and "screen_index" in error.value
            for error in at.error
        )
        stored = at.session_state["_datasets"]["Probe"]
        assert stored["fixations"]["screen_id"].tolist() == ["a", "b"]
        # The Words table remapped before it is not committed either.
        assert stored["words"]["text"].tolist() == ["Hi", "there"]

    def test_a_blocked_save_is_not_repeated_in_every_field(self):
        at = AppTest.from_function(_editor_app).run()
        at.selectbox(key=editor_key(at, "remap_Probe_fixations_x")).set_value(
            None
        ).run()
        at.button[2].click().run()
        assert at.session_state["_remap_problems"]["fixations"]
        assert not any("Fix these" in warning.value for warning in at.warning)

    def test_a_corrected_mapping_then_saves(self):
        at = AppTest.from_function(_invalid_mapping_app).run()
        at.button[0].click().run()
        at.session_state["screen_pick"] = "screen_id"
        at.run()
        at.button[0].click().run()
        assert not at.exception
        assert "_remap_problems" not in at.session_state
        stored = at.session_state["_datasets"]["Probe"]
        assert stored["words"]["text"].tolist() == ["Yo", "you"]


def _missing_table_app(table_key: str, content: bytes, file_name: str) -> None:
    import io

    import pandas as pd
    import streamlit as st
    from streamlit.delta_generator import DeltaGenerator

    from scanpath_studio.ui.dataset_editor import (
        _render_missing_table_uploads,
    )
    from scanpath_studio.ui.uploads import _read_upload

    class Upload(io.BytesIO):
        name = file_name
        file_id = "probe-file"
        size = len(content)

    other = "fixations" if table_key == "words" else "words"
    original = DeltaGenerator.file_uploader
    DeltaGenerator.file_uploader = lambda *a, **k: [Upload(content)]
    try:
        added = _render_missing_table_uploads(
            "Probe", {other: pd.DataFrame({"x": [1]})}
        )
    finally:
        DeltaGenerator.file_uploader = original
    st.session_state["editor_read"] = added[table_key].to_dict("records")
    prefixes = {
        "words": "col_map_words",
        "fixations": "col_map_fix",
        "raw_gaze": "col_map_raw_gaze",
    }
    st.session_state["wizard_read"] = _read_upload(
        [Upload(content)], prefixes[table_key], multi=True, kind=table_key
    ).to_dict("records")


_AOI_CSV = (
    b"participant_id,trial_id,word_id,text,x,y,width,height\n"
    b"007,01,1,NA,10,20,30,20\n"
    b"007,01,2,001,40,20,30,20\n"
)
_FIX_CSV = (
    b"participant_id,trial_id,x,y,duration_ms\n007,01,10,20,200\n007,01,40,20,180\n"
)


class TestAnAddedTableIsReadLikeTheAddScreenReadsIt:
    def test_an_aoi_table_keeps_its_zeros_and_literal_words(self):
        at = AppTest.from_function(
            _missing_table_app, args=("words", _AOI_CSV, "aoi.csv")
        ).run()
        assert not at.exception
        editor = at.session_state["editor_read"]
        assert editor == at.session_state["wizard_read"]
        assert [row["participant_id"] for row in editor] == ["007", "007"]
        assert [row["trial_id"] for row in editor] == ["01", "01"]
        assert [row["text"] for row in editor] == ["NA", "001"]

    def test_a_pick_that_changes_nothing_does_not_read_the_file_again(self):
        at = AppTest.from_function(
            _missing_table_app, args=("words", _AOI_CSV, "aoi.csv")
        ).run()
        first = at.session_state["_remap_add_raw_Probe_words"]
        # The column auto-detection proposed — already read as text.
        at.session_state["remap_Probe_words_add_participant"] = "participant_id"
        at.run()
        assert at.session_state["_remap_add_raw_Probe_words"] is first

    def test_a_fixation_table_keeps_its_zeros(self):
        at = AppTest.from_function(
            _missing_table_app, args=("fixations", _FIX_CSV, "fix.csv")
        ).run()
        assert not at.exception
        editor = at.session_state["editor_read"]
        assert editor == at.session_state["wizard_read"]
        assert [row["participant_id"] for row in editor] == ["007", "007"]
        assert [row["trial_id"] for row in editor] == ["01", "01"]

    def test_unfamiliar_columns_are_read_again_once_they_are_mapped(self):
        content = (
            b"rdr,itm,wnum,wort,x,y,width,height\n"
            b"007,01,1,NA,10,20,30,20\n"
            b"007,01,2,001,40,20,30,20\n"
        )
        at = AppTest.from_function(
            _missing_table_app, args=("words", content, "aoi.csv")
        ).run()
        # Nothing names these columns yet, so nothing protects them.
        before = at.session_state["editor_read"]
        assert [row["rdr"] for row in before] == [7, 7]
        # Mapped by hand — the file is read again under the new plan.
        at.session_state["remap_Probe_words_add_participant"] = "rdr"
        at.session_state["remap_Probe_words_add_trial"] = ["itm"]
        at.session_state["remap_Probe_words_add_text"] = "wort"
        at.run()
        assert not at.exception
        after = at.session_state["editor_read"]
        assert [row["rdr"] for row in after] == ["007", "007"]
        assert [row["itm"] for row in after] == ["01", "01"]
        assert [row["wort"] for row in after] == ["NA", "001"]
        # Unmapped columns are all still there for the editor to offer.
        assert set(after[0]) >= {"rdr", "itm", "wnum", "wort", "x", "width"}


def _raw_gaze_app(content: bytes) -> None:
    import io

    import pandas as pd
    import streamlit as st
    from streamlit.delta_generator import DeltaGenerator

    from scanpath_studio.dataio.data import normalize
    from scanpath_studio.dataio.data_fields import TableKind
    from scanpath_studio.shared.constants import DATASET_EDITOR_OPEN_KEY
    from scanpath_studio.ui.app import _edit_open_dataset, close_dataset_editor
    from scanpath_studio.ui.dataset_editor import (
        _apply_remap,
        _render_remap_editor,
    )

    class Upload(io.BytesIO):
        name = "gaze.csv"
        file_id = "probe-gaze"
        size = len(content)

    name = "Probe"
    if "_datasets" not in st.session_state:
        raw = pd.DataFrame(
            {
                "participant_id": ["007", "007"],
                "trial_id": ["t1", "t1"],
                "x": [100, 110],
                "y": [200, 210],
                "duration_ms": [250, 260],
            }
        )
        schema = {
            "participant": "participant_id",
            "trial": "trial_id",
            "x": "x",
            "y": "y",
            "duration": "duration_ms",
        }
        st.session_state["_datasets"] = {
            name: {
                "fixations": normalize(
                    TableKind.FIXATIONS, raw.astype({"x": int}), schema
                ).frame,
                "schemas": {"fixations": schema},
                "setup": {
                    "canvas_width": 1280,
                    "canvas_height": 1024,
                    "monitor_width_mm": 500.0,
                    "viewing_distance_mm": 700.0,
                    "base_font_size": 16,
                    "font_family": "monospace",
                    "line_spacing": 3.0,
                    "scale_text_to_boxes": True,
                    "provenance": {
                        "screen": "measured",
                        "geometry": "measured",
                        "text": "measured",
                    },
                },
            }
        }
        st.session_state["data_source_choice"] = name
        _edit_open_dataset(name)
    st.button("Close", on_click=close_dataset_editor)
    st.button("Save", on_click=_apply_remap)
    if st.session_state.get(DATASET_EDITOR_OPEN_KEY):
        original = DeltaGenerator.file_uploader

        def uploader(self, label, *args, key=None, **kwargs):
            if key and "raw_gaze" in key and st.session_state.get("attach", True):
                return [Upload(content)]
            return original(self, label, *args, key=key, **kwargs)

        DeltaGenerator.file_uploader = uploader
        try:
            _render_remap_editor(name, st.session_state["_datasets"][name])
        finally:
            DeltaGenerator.file_uploader = original


_GAZE_CSV = (
    b"participant_id,trial_id,x,y,timestamp_ms\n"
    b"007,t1,101,201,0\n007,t1,102,202,1\n007,t1,103,203,2\n"
)


class TestAnExistingDatasetGainsRawGaze:
    def test_raw_gaze_is_added_and_matched(self):
        at = AppTest.from_function(_raw_gaze_app, args=(_GAZE_CSV,)).run()
        assert not at.exception
        assert at.session_state["_remap_dirty"]
        at.button[1].click().run()
        assert not at.exception
        assert "_remap_problems" not in at.session_state
        entry = at.session_state["_datasets"]["Probe"]
        gaze = entry["raw_gaze"]
        assert len(gaze) == 3
        assert set(gaze["participant_id"].astype(str)) == {"007"}
        assert gaze["x"].tolist() == [101, 102, 103]
        assert entry["schemas"]["raw_gaze"]["x"] == "x"
        # The rest of the dataset is as it was.
        assert entry["fixations"]["x"].tolist() == [100, 110]
        assert entry["setup"]["canvas_width"] == 1280

    def test_cancel_leaves_the_dataset_without_it(self):
        at = AppTest.from_function(_raw_gaze_app, args=(_GAZE_CSV,)).run()
        at.button[0].click().run()
        assert not at.exception
        assert "raw_gaze" not in at.session_state["_datasets"]["Probe"]
        assert not any(
            str(key).startswith("_remap_add_raw_") for key in at.session_state
        )

    def test_samples_of_other_readers_are_refused(self):
        content = b"participant_id,trial_id,x,y,timestamp_ms\n7,t1,101,201,0\n"
        at = AppTest.from_function(_raw_gaze_app, args=(content,)).run()
        at.button[1].click().run()
        assert not at.exception
        problem = at.session_state["_remap_problems"]["raw_gaze"][0]
        assert "Participant ID" in problem
        assert "raw_gaze" not in at.session_state["_datasets"]["Probe"]

    def test_screens_have_to_match_on_a_multipart_dataset(self):
        import pandas as pd

        from scanpath_studio.ui.dataset_editor import (
            raw_gaze_identity_problem,
        )

        fixations = pd.DataFrame(
            {"participant_id": ["p1"], "trial_id": ["t1"], "screen_id": ["a"]}
        )
        gaze = fixations.assign(screen_id=["z"])
        problem = raw_gaze_identity_problem(gaze, {"fixations": fixations})
        assert problem and "Screen ID" in problem
        assert raw_gaze_identity_problem(fixations, {"fixations": fixations}) is None
        problem = raw_gaze_identity_problem(
            gaze, {"fixations": fixations.drop(columns="screen_id")}
        )
        assert problem and "no screens" in problem


class TestNameDescriptionAndMetadataWaitForSave:
    """The parts of an edit the editor's widgets do not hold
    (the metadata tables) are noted when it opens and put back on Cancel; the
    name and description are drafts until Save."""

    @staticmethod
    def _session(monkeypatch) -> dict:
        from scanpath_studio.ui import app

        state: dict = {}
        monkeypatch.setattr(app.st, "session_state", state)
        return state

    @staticmethod
    def _table(ids):
        import pandas as pd

        from scanpath_studio.dataio import metadata as md

        raw = pd.DataFrame({"participant_id": ids, "age": [30] * len(ids)})
        return raw, md.Grain.PARTICIPANT.build(raw, "participant_id")

    def _attach(self, state, ids, file_sig):
        from scanpath_studio.dataio import metadata as md

        raw, table = self._table(ids)
        state[md.SESSION_KEY] = table
        state[md.RAW_SESSION_KEY] = raw
        state[md.FILE_SESSION_KEY] = file_sig
        state["participant_metadata_upload"] = object()
        return table

    def test_a_table_attached_during_a_cancelled_edit_is_detached(self, monkeypatch):
        from scanpath_studio.dataio import metadata as md
        from scanpath_studio.ui import app

        state = self._session(monkeypatch)
        state[md.OWNER_KEY] = "Probe"
        app.hold_editor_staging("Probe")
        assert not app.editor_staging_dirty()
        self._attach(state, ["p1"], "file-1")
        assert app.editor_staging_dirty()
        app._discard_editor_staging()
        app.apply_editor_restore()
        for key in (md.SESSION_KEY, md.RAW_SESSION_KEY, md.FILE_SESSION_KEY):
            assert key not in state
        assert "participant_metadata_upload" not in state

    def test_a_table_replaced_during_a_cancelled_edit_comes_back(self, monkeypatch):
        from scanpath_studio.dataio import metadata as md
        from scanpath_studio.ui import app

        state = self._session(monkeypatch)
        state[md.OWNER_KEY] = "Probe"
        original = self._attach(state, ["p1"], "file-1")
        app.hold_editor_staging("Probe")
        self._attach(state, ["p2"], "file-2")
        assert app.editor_staging_dirty()
        app._discard_editor_staging()
        app.apply_editor_restore()
        assert state[md.SESSION_KEY] is original
        # Its file is no longer in the uploader: it is back as a restored table.
        assert is_restored(state, "participant")
        assert "participant_metadata_upload" not in state

    def test_an_untouched_table_is_left_alone(self, monkeypatch):
        from scanpath_studio.dataio import metadata as md
        from scanpath_studio.ui import app

        state = self._session(monkeypatch)
        state[md.OWNER_KEY] = "Probe"
        self._attach(state, ["p1"], "file-1")
        upload = state["participant_metadata_upload"]
        app.hold_editor_staging("Probe")
        # Rebuilt by the section on the next run: a new object, same content.
        state[md.SESSION_KEY] = self._table(["p1"])[1]
        assert not app.editor_staging_dirty()
        app._discard_editor_staging()
        app.apply_editor_restore()
        assert state[md.FILE_SESSION_KEY] == "file-1"
        assert state["participant_metadata_upload"] is upload

    def test_save_keeps_what_is_attached(self, monkeypatch):
        from scanpath_studio.dataio import metadata as md
        from scanpath_studio.ui import app

        state = self._session(monkeypatch)
        state[md.OWNER_KEY] = "Probe"
        app.hold_editor_staging("Probe")
        table = self._attach(state, ["p1"], "file-1")
        app.commit_editor_staging("Probe")
        app._discard_editor_staging()
        app.apply_editor_restore()
        assert state[md.SESSION_KEY] is table

    def test_a_dataset_credit_can_be_committed_cleared_or_cancelled(
        self, monkeypatch, tmp_path
    ):
        from scanpath_studio.dataio import dataset_credit, persistence
        from scanpath_studio.ui import app

        state = self._session(monkeypatch)
        state["_datasets"] = {"Probe": {}}
        app.hold_editor_staging("Probe")
        prefix = app._credit_prefix("Probe")
        state[f"{prefix}_title"] = "Pilot"
        state[f"{prefix}_credit"] = "Credit the Canal Lab."
        assert app.editor_staging_dirty() and dataset_credit.STORE_KEY not in state
        app.commit_editor_staging("Probe")
        assert persistence.save_state(state, tmp_path)
        restored = {}
        assert persistence.restore_state(restored, tmp_path)
        assert restored[dataset_credit.STORE_KEY]["Probe"] == {
            "title": "Pilot",
            "credit": "Credit the Canal Lab.",
        }
        app.hold_editor_staging("Probe")
        state[f"{prefix}_title"] = "Changed"
        app._discard_editor_staging()
        assert state[dataset_credit.STORE_KEY]["Probe"]["title"] == "Pilot"
        app.hold_editor_staging("Probe")
        state[f"{prefix}_title"] = ""
        app.commit_editor_staging("Probe")
        assert "Probe" not in state[dataset_credit.STORE_KEY]

    def test_a_description_is_a_draft_until_save(self, monkeypatch):
        from scanpath_studio.shared.constants import DATASET_DESCRIPTIONS_KEY
        from scanpath_studio.ui import app

        state = self._session(monkeypatch)
        state["_datasets"] = {"Probe": {}}
        app.hold_editor_staging("Probe")
        state[app._description_field_key("Probe")] = "A pilot."
        assert app.editor_staging_dirty()
        assert DATASET_DESCRIPTIONS_KEY not in state
        app.commit_editor_staging("Probe")
        assert state[DATASET_DESCRIPTIONS_KEY]["Probe"] == "A pilot."
        assert app._description_field_key("Probe") not in state

    def test_a_cancelled_description_is_dropped(self, monkeypatch):
        from scanpath_studio.shared.constants import DATASET_DESCRIPTIONS_KEY
        from scanpath_studio.ui import app

        state = self._session(monkeypatch)
        app.hold_editor_staging("Probe")
        state[app._description_field_key("Probe")] = "Not this."
        app._discard_editor_staging()
        assert app._description_field_key("Probe") not in state
        assert DATASET_DESCRIPTIONS_KEY not in state


def _editor_with_added_words_app() -> None:
    """The editor on a fixations-only dataset, with a Words table (given as
    edges) attached through its own uploader."""
    import io

    from streamlit.delta_generator import DeltaGenerator

    content = (
        b"reader,item,block,wid,txt,L,R,T,B\n"
        b"p1,t1,b1,1,Hi,0,40,0,20\n"
        b"p1,t1,b1,2,there,50,90,0,20\n"
    )

    class Upload(io.BytesIO):
        name = "words.csv"
        file_id = "probe-words"
        size = len(content)

    original = DeltaGenerator.file_uploader
    DeltaGenerator.file_uploader = lambda self, label, *a, **k: (
        [Upload(content)] if str(label).startswith("Word table") else None
    )
    try:
        from tests.test_dataset_editor_commit import _editor_app

        _editor_app("fixations")
    finally:
        DeltaGenerator.file_uploader = original


class TestAStoredWordBoxCannotBeMappedAsEdges:
    """A stored Words table holds x/y/width/height only — its edges were
    turned into a width and a height when the dataset was added — so ✏️ Edit
    dataset shows *Edges* greyed out with the reason, and keeps the box on
    *Origin + size*."""

    def test_the_format_radio_is_disabled_on_origin_and_size(self):
        from scanpath_studio.ui.dataset_editor import (
            STORED_BOX_FORMAT_REASON,
        )

        at = AppTest.from_function(_editor_app, args=("words",)).run()
        assert not at.exception
        (radio,) = [
            r
            for r in at.radio
            if r.key == editor_key(at, "remap_Probe_words_box_format")
        ]
        assert radio.disabled
        assert radio.value == "Origin + size"
        assert any(STORED_BOX_FORMAT_REASON in c.value for c in at.caption)
        words = at.session_state["pending_probe"]["words"]
        assert words["width"] == "width" and words["left"] is None

    def test_edges_in_its_state_still_map_origin_and_size(self):
        at = AppTest.from_function(_editor_app, args=("words",)).run()
        at.session_state["remap_Probe_words_box_format"] = "Edges"
        at.run()
        assert not at.exception
        words = at.session_state["pending_probe"]["words"]
        assert words["x"] == "x" and words["width"] == "width"
        assert all(words.get(k) is None for k in ("left", "right", "top", "bottom"))

    def test_a_words_table_being_added_can_still_be_edges(self):
        at = AppTest.from_function(_editor_with_added_words_app).run()
        assert not at.exception
        radios = [
            r
            for r in at.radio
            if r.key == editor_key(at, "remap_Probe_words_add_box_format")
        ]
        assert radios, [r.key for r in at.radio]
        assert not radios[0].disabled
        assert radios[0].value == "Edges"


def _metadata_upload_app(live, grain="trial"):
    import pandas as pd
    import streamlit as st

    from scanpath_studio.ui import metadata_editor as editor

    readings = pd.DataFrame(
        {"participant_id": ["p"], "trial_id": ["t"], "text_id": ["a"]}
    )
    editor.render_metadata_section(grain, readings if live else None, live_join=live)
    st.button(
        "Save", on_click=editor.commit_deferred_metadata, args=({"words": readings},)
    )


@pytest.mark.parametrize("grain", ["participant", "trial", "text"])
def test_removing_a_wizard_upload_excludes_it_from_the_saved_dataset(grain):
    from scanpath_studio.dataio import metadata as md

    at = AppTest.from_function(_metadata_upload_app, args=(False, grain)).run()
    contents = f"{grain}_id,genre\nt,fiction\n".encode()
    at.file_uploader[0].upload("metadata.csv", contents).run()
    attached, raw = md.Grain(grain).session_key, md.Grain(grain).raw_key
    assert raw in at.session_state
    assert at.get("popover")[0].proto.popover.label == "Preview the first rows"
    at.file_uploader[0].clear().run()
    at.button[0].click().run()
    assert not at.exception
    assert raw not in at.session_state
    assert attached not in at.session_state


@pytest.mark.parametrize("live", [False, True])
def test_trial_metadata_can_be_keyed_by_participant_without_losing_leading_zeros(live):
    from scanpath_studio.dataio import metadata as md

    at = AppTest.from_function(_metadata_upload_app, args=(live,)).run()
    at.file_uploader[0].upload(
        "trial.csv", b"trial_id,reader,score\nt,01,10\nt,1,20\n"
    ).run()
    assert not at.exception
    picker = at.selectbox(key=editor_key(at, md.TRIAL_PARTICIPANT_KEY))
    assert picker.value is None
    if live:
        assert not at.session_state[md.TRIAL_SESSION_KEY].keyed_by_participant
    picker.select("reader").run()
    assert not at.exception
    if not live:
        at.button[0].click().run()
    assert not at.exception
    attached = at.session_state[md.TRIAL_SESSION_KEY]
    assert attached.keyed_by_participant
    assert attached.names == ("score",)
    assert attached.frame["participant_id"].tolist() == ["01", "1"]
    assert md.matching(attached, {"score": ["10"]}, keys={("01", "t"), ("1", "t")}) == {
        ("01", "t")
    }
    at.file_uploader[0].set_value(
        [("shared.csv", b"trial_id,reader,score\nt,1,12\n", "text/csv")]
    ).run()
    assert not at.exception
    assert at.selectbox(key=editor_key(at, md.TRIAL_PARTICIPANT_KEY)).value is None


def test_replacing_a_metadata_upload_drops_the_previous_mapping():
    from scanpath_studio.dataio import metadata as md

    at = AppTest.from_function(_metadata_upload_app, args=(True,)).run()
    at.file_uploader[0].upload("first.csv", b"trial_id,previous\nt,old\n").run()
    assert at.session_state[md.TRIAL_SESSION_KEY].names == ("previous",)
    at.file_uploader[0].set_value(
        [("second.csv", b"custom,current\nt,new\n", "text/csv")]
    ).run()
    assert not at.exception
    assert md.TRIAL_SESSION_KEY not in at.session_state
    at.multiselect(key=editor_key(at, "trial_metadata_id_column")).set_value(
        ["custom"]
    ).run()
    assert at.session_state[md.TRIAL_SESSION_KEY].names == ("current",)
    at.file_uploader[0].set_value(
        [("broken.parquet", b"invalid", "application/octet-stream")]
    ).run()
    assert not at.exception
    assert md.TRIAL_SESSION_KEY not in at.session_state
    assert md.TRIAL_RAW_SESSION_KEY not in at.session_state


def test_temporarily_clearing_a_metadata_id_preserves_the_chosen_fields():
    from scanpath_studio.dataio import metadata as md

    at = AppTest.from_function(_metadata_upload_app, args=(False,)).run()
    at.file_uploader[0].upload(
        "metadata.csv", b"orig_id,other_id,genre,private\nt,1,story,hidden\n"
    ).run()

    def choose_id():
        return at.multiselect(key=editor_key(at, "trial_metadata_id_column"))

    choose_id().set_value(["orig_id"]).run()
    at.multiselect(key=editor_key(at, "trial_metadata_keep_fields")).set_value(
        ["genre"]
    ).run()
    choose_id().set_value([]).run()
    choose_id().set_value(["orig_id"]).run()
    at.button[0].click().run()
    assert not at.exception
    assert at.session_state[md.TRIAL_SESSION_KEY].names == ("genre",)


@pytest.mark.parametrize(
    "action", ["change_id_and_fields", "replace", "remove", "first_upload"]
)
@pytest.mark.parametrize("save_first", [False, True])
def test_metadata_saved_from_the_submitted_files_and_choices(action, save_first):
    from streamlit.proto.WidgetStates_pb2 import WidgetStates

    from scanpath_studio.dataio import metadata as md

    at = AppTest.from_function(_metadata_upload_app, args=(False,)).run()
    edits = []
    if action != "first_upload":
        at.file_uploader[0].upload(
            "metadata.csv", b"trial_id,alternate,genre,notes\nt,001,story,old\n"
        ).run()
        edits.extend(
            [
                at.multiselect(key=editor_key(at, "trial_metadata_id_column"))
                .set_value(["alternate"])
                ._widget_state,
                at.multiselect(key=editor_key(at, "trial_metadata_keep_fields"))
                .set_value(["genre"])
                ._widget_state,
            ]
        )
    if action in ("replace", "first_upload"):
        edits.append(
            at.file_uploader[0]
            .set_value([("new.csv", b"trial_id,condition\n002,new\n", "text/csv")])
            ._widget_state
        )
    elif action == "remove":
        edits.append(at.file_uploader[0].clear()._widget_state)
    save = at.button[0].click()._widget_state
    packet = [save, *edits] if save_first else [*edits, save]
    changed = {event.id for event in packet}
    others = [
        event
        for event in at._tree.get_widget_states().widgets
        if event.id not in changed
    ]
    at._run(WidgetStates(widgets=[*others, *packet]))
    assert not at.exception
    if action == "remove":
        assert md.TRIAL_SESSION_KEY not in at.session_state
        return
    saved = at.session_state[md.TRIAL_SESSION_KEY]
    if action == "change_id_and_fields":
        assert saved.id_columns == ("alternate",)
        assert saved.names == ("genre",)
        assert saved.frame["trial_id"].tolist() == ["001"]
    else:
        assert saved.source_name == "new.csv"
        assert saved.names == ("condition",)
        assert saved.frame["trial_id"].tolist() == ["002"]


@pytest.mark.parametrize("replacing", [False, True])
@pytest.mark.parametrize("save_first", [False, True])
def test_a_multipart_metadata_upload_saves_the_same_reader_ids_as_its_preview(
    replacing, save_first
):
    from streamlit.proto.WidgetStates_pb2 import WidgetStates

    from scanpath_studio.dataio import metadata as md

    at = AppTest.from_function(_metadata_upload_app, args=(False, "participant")).run()
    if replacing:
        at.file_uploader[0].upload(
            "old.csv", b"participant_id,note\np,previous\n"
        ).run()
    files = (
        at.file_uploader[0]
        .set_value(
            [
                ("first.csv", b"panelist,genre\n001,A\n", "text/csv"),
                ("second.csv", b"genre,panelist\nB,002\n", "text/csv"),
            ]
        )
        ._widget_state
    )
    save = at.button[0].click()._widget_state
    at._run(WidgetStates(widgets=[save, files] if save_first else [files, save]))
    assert not at.exception
    saved = at.session_state[md.Grain.PARTICIPANT.session_key]
    assert saved.id_column == "panelist"
    assert saved.frame["participant_id"].tolist() == ["001", "002"]
    at.run()
    assert at.session_state[md.Grain.PARTICIPANT.raw_key]["panelist"].tolist() == [
        "001",
        "002",
    ]


class TestTheSavedMappingDrawsPlain:
    """The editor opens on the dataset's saved mapping, a decision already
    made: no field is amber with a ✨ to confirm, a composite Trial ID included,
    and a field moved off it names the saved column."""

    @staticmethod
    def _flags(at: AppTest) -> list[str]:
        return [str(m.value) for m in at.markdown if "sps-map-flag" in str(m.value)]

    def test_no_saved_field_asks_to_be_confirmed(self):
        at = AppTest.from_function(_editor_app, args=("words",)).run()
        assert not at.exception, at.exception
        confirms = [b.key for b in at.button if str(b.key).endswith("_confirm")]
        assert confirms == [], confirms
        assert not any("· changed" in flag for flag in self._flags(at))

    def test_a_changed_field_names_the_saved_column(self):
        at = AppTest.from_function(_editor_app).run()
        at.selectbox(key=editor_key(at, "remap_Probe_fixations_x")).set_value(
            "alternative"
        ).run()
        assert not at.exception, at.exception
        changed = [flag for flag in self._flags(at) if "· changed" in flag]
        assert len(changed) == 1, self._flags(at)
        assert 'data-tip="currently mapped fx · changed — Values:' in changed[0], (
            changed
        )


def _added_words_app() -> None:
    """The editor's mapping grid over the Probe dataset's saved Fixations and a
    Words table being added in the editor."""
    import pandas as pd
    import streamlit as st

    from scanpath_studio.ui.dataset_editor import _render_remap_fields
    from tests.test_dataset_editor_commit import _probe_entry

    st.session_state["_datasets"] = {"Probe": _probe_entry()}
    words = pd.DataFrame(
        {
            "participant_id": ["p1"],
            "trial_id": ["t1"],
            "IA_ID": [1],
            "IA_LABEL": ["Hi"],
            "IA_LEFT": [0.0],
            "IA_RIGHT": [40.0],
            "IA_TOP": [0.0],
            "IA_BOTTOM": [20.0],
        }
    )
    _render_remap_fields(
        "Probe",
        st.session_state["_datasets"]["Probe"],
        ["item", "block"],
        added={"words": words},
    )


def test_a_table_added_in_the_editor_is_still_a_guess_to_check():
    at = AppTest.from_function(_added_words_app).run()
    assert not at.exception, at.exception
    confirms = {str(b.key) for b in at.button if str(b.key).endswith("_confirm")}
    assert any(k.startswith("remap_Probe_words_add_") for k in confirms), confirms
    assert not any(k.startswith("remap_Probe_fixations_") for k in confirms), confirms


def test_editing_a_stored_dataset_keeps_the_event_type_it_was_read_with():
    """The stored frame holds only the fixations an *Event type* kept, not the
    column: a Save that remaps it keeps the mapping, so Share → Code reads the
    files' same rows."""
    import pandas as pd

    from scanpath_studio.dataio.data import normalize
    from scanpath_studio.dataio.data_fields import TableKind
    from scanpath_studio.ui.dataset_editor import (
        _FIX_REMAP_CANON,
        _remap_proposed,
        _remapped_entry,
    )

    raw = pd.DataFrame(
        {
            "reader": ["p1"] * 3,
            "item": ["t1"] * 3,
            "kind": ["Fixation", "Saccade", "Fixation"],
            "fx": [100, None, 110],
            "fy": [200, None, 210],
            "dwell": [250, 30, 260],
        }
    )
    schema = {
        "participant": "reader",
        "trial": "item",
        "x": "fx",
        "y": "fy",
        "duration": "dwell",
        "event_type": "kind",
    }
    with pytest.warns(UserWarning, match="not fixations"):
        fixations = normalize(TableKind.FIXATIONS, raw, schema, keep_columns=set())
    stored = {
        "fixations": fixations.frame,
        "schemas": {"fixations": schema},
        "column_names": {"fixations": fixations.names.to_payload()},
    }
    pending = _remap_proposed(schema, fixations.frame.columns, _FIX_REMAP_CANON)
    assert pending.get("event_type") is None
    saved = _remapped_entry("Probe", stored, {"fixations": pending}, [])
    assert saved is not None
    assert len(saved["fixations"]) == 2
    assert saved["schemas"]["fixations"]["event_type"] == "kind"
    assert saved["source_recipe"]["schemas"]["fixations"]["event_type"] == "kind"


def test_a_changed_screen_scales_positions_read_as_fractions():
    import pandas as pd

    from scanpath_studio.ui.dataset_editor import _rescaled

    frame = pd.DataFrame({"x": [640.0, 1280.0], "y": [720.0, 360.0]})
    out = _rescaled(frame, {"screen_size": [2560, 1440]}, {"screen_size": "1920x1080"})
    assert out["x"].tolist() == [480, 960]
    assert out["y"].tolist() == [540, 270]
    assert _rescaled(frame, {}, {"screen_size": "1920x1080"}) is frame
