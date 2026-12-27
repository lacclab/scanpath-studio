"""Widget-driven end-to-end flows through ``streamlit.testing.v1.AppTest``.

``tests/test_apptest.py`` boots the app and asserts that surfaces *render*.
``test_column_mapping.py`` / ``test_filters.py`` / ``test_export.py`` cover the
mapping widget, the filtering helpers and ``bulk_export`` as units. Neither
side covers the path in between: the user changing a control and the *next*
render coming back re-derived. That is what this file does — it drives the real
widgets (the column-mapping selectbox, the condition + annotation filters, the
Export subtab's format pills and its Build button) and asserts on the data the
following render actually produced.

Booting is the expensive part (~1.5-3 s for the bundled demo, and every
interaction re-runs the whole script), so each test shares ONE ``AppTest``
across a sequence of interactions instead of booting per assertion.

Facts about the bundled demo used as expectations below:

- 4 readers, two with 12 trials and two with 6 = **36**, every one with
  fixations, so the words table and the trial picker (built from fixations) agree. Half of them are ``Adv``,
  half ``Ele``.
- ``universal_pos`` holds the 16 Universal-POS tags listed in ``_POS_TAGS``.
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pandas as pd
import pytest

from scanpath_studio.dataio.data import load_sample_data
from scanpath_studio.dataio.data_fields import TableKind
from scanpath_studio.dataio.trial_filters import Membership, TrialFilters
from scanpath_studio.shared.constants import (
    AUTHOR_CHOICE,
    DEMO_CHOICE,
    HEBREW_SAMPLE_CHOICE,
    MANUAL_SAMPLE_CHOICES,
    SAMPLE_DATA_NAME,
    VIEW_SCANPATH,
)
from tests.conftest import (
    APP_SCRIPT,
    SUBTAB_EXPORT,
    SUBTAB_KEY,
    VIEW_DATA,
    edit_builtin_mapping,
    editor_key,
    infer_raw_gaze_schema,
    open_dataset_editor,
    pin_view,
    widget_named,
)

streamlit_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = streamlit_testing.AppTest

SYNTHETIC_SOURCE = "Synthetic test trial"

DEMO_TRIALS_IN_PICKER = 36  # (participant, trial) pairs that have fixations
DEMO_TRIALS_IN_WORDS = 36  # the same pairs: every demo trial has fixations
DEMO_TRIALS_OF_L7_183 = 12
DEMO_ADV_TRIALS_IN_PICKER = 18
DEMO_ADV_TRIALS_IN_WORDS = 18

# The Universal-POS values shipped with the demo's word table. Remapping the
# word "text" field onto that column must make every rendered word label one of
# these — i.e. no real word survived the remap.
_POS_TAGS = {
    "ADJ",
    "ADP",
    "ADV",
    "AUX",
    "CCONJ",
    "DET",
    "INTJ",
    "NOUN",
    "NUM",
    "PART",
    "PRON",
    "PROPN",
    "PUNCT",
    "SCONJ",
    "SYM",
    "VERB",
}


def _boot(
    *,
    synthetic: bool = False,
    timeout: int = 60,
    subtab: str | None = None,
    view: str | None = None,
) -> AppTest:
    """Boot the app. ``synthetic=True`` picks the 6-word synthetic trial (one
    trial, no raw gaze) instead of the bundled demo.

    ``subtab`` opens one of the per-trial subtabs: the expensive ones render
    only when they are the selected tab, so a flow that reads Export content
    has to open it, exactly as a user does. ``view`` switches top-level page —
    the dataset's tables and stats are on the 🗂️ Data page, so a flow reading
    those asks for ``VIEW_DATA`` instead of a subtab.
    """
    at = AppTest.from_file(APP_SCRIPT)
    if synthetic:
        at.session_state["data_source_choice"] = SYNTHETIC_SOURCE
    if subtab:
        at.session_state[SUBTAB_KEY] = subtab
    if view:
        pin_view(at, view)
    at.run(timeout=timeout)
    return at


def _rerun(
    at: AppTest,
    subtab: str | None = None,
    timeout: int = 60,
    view: str | None = None,
) -> AppTest:
    """Rerun, re-asserting the open subtab/view — an interaction can drop it."""
    if subtab:
        at.session_state[SUBTAB_KEY] = subtab
    if view:
        pin_view(at, view)
    return at.run(timeout=timeout)


def _clean(at: AppTest, note: str = "") -> None:
    assert not at.exception, f"{note} Streamlit exceptions: {at.exception}"
    assert at.error == [], f"{note} st.error calls: {[e.value for e in at.error]}"


def _trial_ids(at: AppTest) -> list[str]:
    """The trial ids currently offered by the picker (the live trial pool).

    Favorited trials are labelled ``<id> ★``. The options are the ids as shown;
    `picker_trial_id` gives each id back.
    """
    from tests.conftest import picker_trial_id, rendered_keys

    if "single_trial_id" not in rendered_keys(at, at.selectbox):
        return []
    picker = at.selectbox(key=editor_key(at, "single_trial_id"))
    return [picker_trial_id(o) for o in picker.options]


def _metric(at: AppTest, label: str) -> str | None:
    for m in at.metric:
        if m.label == label:
            return m.value
    return None


def _dataset_names(at: AppTest) -> list[str]:
    """The names 📂 Available datasets lists (its rows seam)."""
    from scanpath_studio.ui.app import DATASET_TABLE_ROWS_KEY

    return [row["Dataset"] for row in at.session_state[DATASET_TABLE_ROWS_KEY]]


def _open_hand_drawn_sample(at: AppTest, token: str) -> None:
    """Open the hand-drawn sample ``token`` as its old link does: the Dataset
    library does not list them."""
    at.session_state["_pending_source_choice"] = token
    at.run(timeout=60)


def _frames_with(at: AppTest, *columns: str) -> list[pd.DataFrame]:
    """Every rendered dataframe holding all of ``columns``."""
    out = []
    for element in at.dataframe:
        value = element.value
        cols = list(getattr(value, "columns", []))
        if all(c in cols for c in columns):
            out.append(value)
    return out


def _inspect_tables(at: AppTest) -> None:
    at.segmented_control(key=editor_key(at, "data_inspection_panel")).set_value(
        "Tables"
    )
    _rerun(at, view=VIEW_DATA)
    _clean(at, "inspecting tables")


def _fixation_durations(at: AppTest) -> list:
    """Durations from the Fixations table in display order."""
    _inspect_tables(at)
    frames = _frames_with(at, "duration_ms", "x")
    assert frames, "fixation-level table not rendered"
    return list(frames[0]["duration_ms"])


def _word_labels(at: AppTest) -> set[str]:
    """Distinct text values from the Words table."""
    _inspect_tables(at)
    frames = _frames_with(at, "word_id", "text")
    assert frames, "word-level table not rendered"
    return set(frames[0]["text"].dropna().astype(str))


@pytest.mark.timeout(120)
class TestColumnMappingOverrideFlow:
    """The Column-mapping panel is editable for the bundled demo.
    Overriding a field there must re-normalize the data the whole app renders,
    not just relabel the mapping table."""

    def test_remapping_word_text_re_derives_every_consumer(self):
        at = _boot(view=VIEW_DATA)
        before = _word_labels(at)
        # Auto-detection maps the word label to EyeLink's IA_LABEL — real words,
        # not POS tags.
        assert at.session_state["_active_column_mapping"]["words"]["text"] == "IA_LABEL"
        assert not before <= _POS_TAGS, "demo should start with real word labels"

        edit_builtin_mapping(at, {"col_map_words_text": "universal_pos"})
        _clean(at, "after remapping word text:")

        # The mapping the app normalized with — and the read-only table that
        # reports it — both name the new column.
        assert (
            at.session_state["_active_column_mapping"]["words"]["text"]
            == "universal_pos"
        )
        # The Column mapping section's editable panel is its own report — the
        # selectbox itself; no read-only table repeats it underneath. ✅ Save
        # changes closed the editor, so open it again to read the panel.
        open_dataset_editor(at)
        assert (
            at.selectbox(key=editor_key(at, "col_map_words_text")).value
            == "universal_pos"
        )
        # Saved, it is the dataset's mapping now: drawn plain, with nothing
        # to confirm and no mark of a change.
        assert not any("· changed" in m.value for m in at.markdown)
        assert "col_map_words_text_cell_confirm" not in {b.key for b in at.button}
        # Moved off it, the ✨ flag's tooltip names the saved column.
        at.selectbox(key=editor_key(at, "col_map_words_text")).set_value("IA_LABEL")
        _rerun(at, view=VIEW_DATA)
        assert any(
            "universal_pos" in m.value and "· changed" in m.value for m in at.markdown
        ), "the ✨ flag should name the saved column on hover"
        at.selectbox(key=editor_key(at, "col_map_words_text")).set_value(
            "universal_pos"
        )
        _rerun(at, view=VIEW_DATA)

        at.button(key="dataset_editor_close").click()
        _rerun(at, view=VIEW_DATA)
        # The frames were re-derived, not just re-labelled: every word label on
        # the word-level table is now a POS tag…
        after = _word_labels(at)
        assert after <= _POS_TAGS, f"non-POS labels survived the remap: {after}"
        assert {"NOUN", "VERB", "DET", "PUNCT"} <= after, after
        # …and the stimulus text, reconstructed downstream from the same column,
        # reads as POS tags too.
        _inspect_tables(at)
        stimuli = _frames_with(at, "Text ID", "# Words", "Text")
        assert stimuli, "stimuli table not rendered"
        # A multi-screen text heads each screen's words with a `[Screen]` marker.
        passage = [
            token
            for token in str(stimuli[0]["Text"].iloc[0]).split()
            if not (token.startswith("[") and token.endswith("]"))
        ]
        assert passage, "empty reconstructed passage"
        assert set(passage) <= _POS_TAGS, passage[:10]

    def test_remapping_fixation_duration_re_derives_the_fixation_table(self):
        # The other mapping panel: `col_map_fix_*`. Point the required Duration
        # field at a different numeric column (next-saccade amplitude, degrees)
        # and the canonical `duration_ms` must carry that column's values — i.e.
        # the fixations frame was re-normalized, not relabelled.
        raw_fix = load_sample_data()[1]
        before_expected = list(raw_fix["CURRENT_FIX_DURATION"].head(5))
        after_expected = pd.to_numeric(raw_fix["NEXT_SAC_AMPLITUDE"].head(5)).tolist()
        assert before_expected != after_expected  # the remap must be observable

        at = _boot(view=VIEW_DATA)
        assert (
            at.session_state["_active_column_mapping"]["fixations"]["duration"]
            == "CURRENT_FIX_DURATION"
        )
        # Normalization preserves row order, so the rendered fixation table's
        # first rows are the sample file's first rows.
        assert _fixation_durations(at)[:5] == before_expected

        edit_builtin_mapping(at, {"col_map_fix_duration": "NEXT_SAC_AMPLITUDE"})
        _clean(at, "after remapping the fixation duration:")

        assert (
            at.session_state["_active_column_mapping"]["fixations"]["duration"]
            == "NEXT_SAC_AMPLITUDE"
        )
        assert _fixation_durations(at)[:5] == after_expected
        open_dataset_editor(at)
        assert (
            at.selectbox(key=editor_key(at, "col_map_fix_duration")).value
            == "NEXT_SAC_AMPLITUDE"
        )

    def test_clearing_a_required_field_shows_guidance_and_recovers(self):
        # A mapping with a *required* field un-mapped — what a restored
        # settings file can carry, since ✅ Save changes refuses one — must
        # degrade to the guidance view (the raw tables + what's missing), not
        # halt or crash; and re-mapping it must bring the app straight back.
        at = _boot()
        assert len(_trial_ids(at)) == DEMO_TRIALS_IN_PICKER

        at.session_state["col_map_words_word_id"] = None
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        warnings = " ".join(w.value for w in at.warning)
        assert "Finish the column mapping" in warnings
        assert "Word ID" in warnings, warnings
        # No plot/picker while the mapping is unusable.
        assert _trial_ids(at) == []

        # The mapping control stays editable on ✏️ Edit dataset, beside the
        # raw (un-normalized) words table to choose the column from.
        open_dataset_editor(at)
        assert at.selectbox(key=editor_key(at, "col_map_words_word_id"))
        assert _frames_with(at, "IA_ID", "IA_LABEL"), "raw words table not shown"

        edit_builtin_mapping(at, {"col_map_words_word_id": "IA_ID"})
        _clean(at, "after restoring the mapping:")
        pin_view(at, VIEW_SCANPATH)
        at.run(timeout=60)
        assert [w.value for w in at.warning] == []
        assert len(_trial_ids(at)) == DEMO_TRIALS_IN_PICKER


@pytest.mark.timeout(120)
class TestTrialFilterFlow:
    """Condition + annotation filters, driven through their widgets, must narrow
    the pool every downstream surface sees — and emptying it must land on the
    empty-pool guidance state."""

    def test_condition_then_annotation_filter_narrow_the_pool(self):
        # This flow spans two pages: the filter widgets, the picker and the
        # star live on Scanpath, while the counts and the raw tables that prove
        # the narrowing reached the *data* are the 🗂️ Data page's. So the
        # interactions run here and the evidence is read one hop over, below.
        at = _boot()
        assert len(_trial_ids(at)) == DEMO_TRIALS_IN_PICKER

        # (1) Condition filter: keep only the advanced-level readings.
        difficulty = at.multiselect(key=editor_key(at, "filter_difficulty_level"))
        assert sorted(difficulty.options) == ["Adv", "Ele"]
        difficulty.set_value(["Adv"])
        at.run(timeout=60)
        _clean(at, "after the difficulty filter:")
        assert at.session_state["_trial_filters"].filters == (
            Membership(
                "difficulty_level", frozenset({"Adv"}), ("filter_difficulty_level",)
            ),
        )
        assert len(_trial_ids(at)) == DEMO_ADV_TRIALS_IN_PICKER

        # The narrowing reached the data, not just the picker — checked on the
        # 🗂️ Data page, then back to the filters.
        _rerun(at, view=VIEW_DATA)
        _clean(at, "on the Data page after the difficulty filter:")
        assert _metric(at, "Trials") == str(DEMO_ADV_TRIALS_IN_WORDS)
        _inspect_tables(at)
        graded = _frames_with(at, "difficulty_level")
        assert graded, "no rendered frame carries difficulty_level"
        for frame in graded:
            assert set(frame["difficulty_level"].dropna().unique()) == {"Adv"}
        _rerun(at, view=VIEW_SCANPATH)
        _clean(at, "back on Scanpath:")
        assert len(_trial_ids(at)) == DEMO_ADV_TRIALS_IN_PICKER

        # (2) Annotation: star the selected trial. Starring alone must not filter.
        stars = [
            c for c in at.checkbox if c.key and c.key.startswith("annotrial_star_")
        ]
        assert len(stars) == 1, [c.key for c in stars]
        stars[0].check()
        at.run(timeout=60)
        _clean(at, "after starring the trial:")
        store = at.session_state["trial_annotations"]
        assert len(store) == 1, store
        (_pid, starred_trial), entry = next(iter(store.items()))
        assert entry["star"] is True
        assert len(_trial_ids(at)) == DEMO_ADV_TRIALS_IN_PICKER
        picker = next(
            s for s in at.selectbox if s.key == editor_key(at, "single_trial_id")
        )
        assert any("★" in str(option) for option in picker.options)

        # (3) Favorites-only narrows to exactly the starred trial.
        # AppTest cannot replay a selectbox whose format_func reads Streamlit
        # session state outside a script run. The marker appears immediately,
        # so start a fresh tree for the next interaction and seed the persisted
        # annotation store into it.
        saved_store = dict(store)
        at = _boot()
        at.session_state["trial_annotations"] = saved_store
        at.checkbox(key=editor_key(at, "filter_favorites")).check()
        at.run(timeout=60)
        _clean(at, "after the favorites filter:")
        assert at.session_state["_trial_filters"].annotations == {
            "favorites_only": True
        }
        assert _trial_ids(at) == [starred_trial]
        # NOTE: this run is the last one possible on `at`; see the AppTest
        # format_func limitation above.

    def test_emptying_the_pool_renders_the_guidance_state(self):
        # Favorites-only with nothing starred leaves no trials. The synthetic
        # source is used because it ships no raw-gaze table: annotation filters
        # are applied to the words/fixations frames only, so on the bundled demo
        # the leftover raw-gaze trial keeps the pool non-empty and this state is
        # never reached.
        at = _boot(synthetic=True)
        assert _trial_ids(at) == ["synthetic_2line_demo"]

        at.checkbox(key=editor_key(at, "filter_favorites")).check()
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.error == [], f"st.error calls: {[e.value for e in at.error]}"
        # Guidance, not a plot: what happened, which filter did it, and a way out.
        # It is ONE panel, not a warning banner plus loose markdown, which would
        # read as three unrelated messages.
        assert [w.value for w in at.warning] == []
        body = " ".join(m.value for m in at.markdown)
        assert "No trials match your filters" in body
        # The count has to say what it counts — not a bare "(dataset has 1)".
        assert "**1 trial** before filtering; **0** after filtering." in body
        assert "★ Starred trials only" in body
        assert _trial_ids(at) == []
        assert [b for b in at.button if b.key == "clear_all_trial_filters"], (
            "the empty state must offer a one-click reset"
        )

        # Clearing just the culprit, rather than everything.
        one = [b for b in at.button if b.key == "clear_one_filter_0"]
        assert one, "each named filter must offer to clear only itself"
        one[0].click()
        at.run(timeout=60)
        _clean(at, "after clearing the one filter:")
        assert at.session_state["filter_favorites"] is False
        assert _trial_ids(at) == ["synthetic_2line_demo"]

    def test_clear_all_filters_resets_every_widget(self):
        at = _boot(synthetic=True)
        at.checkbox(key=editor_key(at, "filter_favorites")).check()
        at.run(timeout=60)
        clear = [b for b in at.button if b.key == "clear_all_trial_filters"]
        assert clear
        clear[0].click()
        at.run(timeout=60)
        _clean(at, "after clearing the filters:")
        assert _trial_ids(at) == ["synthetic_2line_demo"]
        # The reset reaches the widgets themselves (they re-seed to "no
        # constraint"), not just the derived result.
        assert at.session_state["filter_favorites"] is False
        # No filter at all — not an empty one, which would be a constraint
        # nothing satisfies, the opposite of cleared.
        assert at.session_state["_trial_filters"] == TrialFilters()


def _assert_whole_dataset_bundle(names_all):
    """Assert the scope-All bundle holds every reader and two files per trial."""
    exported = {
        name.split("/")[1].split("__")[0]
        for name in names_all
        if name.startswith("per_trial/")
    }
    assert exported == {"l7_183", "l37_273", "l57_288", "l45_135"}
    # README, citation, inventory, dictionary and R reader, then two files
    # per trial.
    assert len(names_all) == 5 + 2 * DEMO_TRIALS_IN_PICKER


def _assert_one_reader_bundle(zip_bytes, pool):
    """Assert the one-reader bundle's files, per-trial config and fixation tables."""
    raw_fix = load_sample_data()[1]
    paragraphs = raw_fix[raw_fix["part"] == "Paragraph"]
    position = paragraphs.groupby("unique_trial_id")["screen_index"].first()

    def folder(trial: str) -> str:
        screen = f"screen-{int(position[trial]):03d}-Paragraph"
        return f"per_trial/l7_183__{trial}/screens/{screen}"

    expected = {
        "README.md",
        "CITATION.bib",
        "index.csv",
        "columns.json",
        "read_csv.R",
    }
    for trial in pool:
        expected.add(f"{folder(trial)}/fixations.csv")
        expected.add(f"{folder(trial)}/plot_config.json")
    assert TestBulkExportFlow._zip_names(zip_bytes) == expected

    # The per-trial config identifies its own trial, and records the live
    # word-box toggle in the file itself (not just in the call kwargs).
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        cfg = json.loads(zf.read(f"{folder(pool[0])}/plot_config.json"))
        fix_csv = pd.read_csv(io.BytesIO(zf.read(f"{folder(pool[0])}/fixations.csv")))
    assert cfg["selection"]["participant_id"] == "l7_183"
    assert cfg["selection"]["trial_id"] == pool[0]
    assert cfg["settings"]["show_words"] is True

    # Each per-trial table holds that trial's fixations on that screen and
    # nothing else. Expectation comes from the bundled CSV, not from the
    # app's own frames.
    on_screen = (
        (raw_fix["participant_id"] == "l7_183")
        & (raw_fix["unique_trial_id"] == pool[0])
        & (raw_fix["part"] == "Paragraph")
    )
    expected_rows = int(on_screen.sum())
    assert expected_rows > 0
    assert len(fix_csv) == expected_rows
    assert set(fix_csv["participant_id"].unique()) == {"l7_183"}
    # Under the demo's own names: its file calls the trial id
    # `unique_trial_id` and the duration `CURRENT_FIX_DURATION`.
    assert set(fix_csv["unique_trial_id"].unique()) == {pool[0]}
    assert sorted(fix_csv["CURRENT_FIX_DURATION"]) == sorted(
        raw_fix.loc[on_screen, "CURRENT_FIX_DURATION"]
    )


def _assert_one_filtered_export_built(calls, pool):
    """Assert one export ran over the filtered pool with the live settings; return its zip."""
    assert len(calls) == 1, "Build export should run exactly one export"
    (_, request, options), zip_bytes, progress = calls[-1]
    assert progress.errors == []
    assert progress.finished_trials == len(pool)
    assert request.settings["show_words"] is True
    assert options.figure_formats() == []
    assert options.include_fixations is True
    assert options.export_unfiltered is False
    return zip_bytes


@pytest.mark.timeout(180)
class TestBulkExportFlow:
    """The Export subtab, driven end to end: pick formats, press Build export,
    get a zip whose contents match the trial pool and the live plot settings.

    ``st.download_button`` is drivable from ``AppTest``, and the test clicks the
    real one — but the bytes it serves live in Streamlit's media-file manager,
    not in the element tree, so there is no way to *read* the zip back from the
    click. The payload is therefore captured at the ``export_ui.build_download`` seam by
    a wrapper that calls the real function. Everything up to and including the
    button press — the options collected from the widgets, the scope, the trial
    pool, the figure settings — is the real UI path; only the *inspection* of
    the bytes is substituted.
    """

    @staticmethod
    def _download_labels(at: AppTest) -> list[str]:
        return [str(getattr(e, "label", "")) for e in at.download_button]

    @staticmethod
    def _zip_names(zip_bytes: bytes) -> set[str]:
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            return set(zf.namelist())

    def test_combine_trials_toggle_replaces_the_mega_table(self, monkeypatch):
        """No *Mega-table* pill; a table choice reveals *Combine all
        trials into one file*, and the build then writes `aggregate/` only."""
        from scanpath_studio.ui import export_ui

        calls: list = []
        real_build_download = export_ui.build_download

        def capturing(*args, **kwargs):
            result = real_build_download(*args, **kwargs)
            calls.append((args, result[0]))
            return result

        monkeypatch.setattr(export_ui, "build_download", capturing)

        at = _boot(subtab=SUBTAB_EXPORT)
        tabular = at.pills(key=editor_key(at, "bulk_export_tabular"))
        assert "Mega-table" not in tabular.options
        at.multiselect(key=editor_key(at, "filter_participants")).set_value(["l7_183"])
        at.pills(key=editor_key(at, "bulk_export_figfmts")).set_value([])
        tabular.set_value(["Fixations"])
        at.run(timeout=60)
        at.toggle(key=editor_key(at, "bulk_export_combine")).set_value(True)
        at.run(timeout=60)
        _clean(at, "after combining the tables:")
        next(b for b in at.button if b.label == "Build export").click()
        at.run(timeout=120)
        _clean(at, "after building the combined export:")

        (_, _, options), zip_bytes = calls[-1]
        assert options.combine_trials is True
        names = self._zip_names(zip_bytes)
        assert "aggregate/all_fixations.csv" in names
        assert not any(n.endswith("/fixations.csv") for n in names)

    def test_a_script_writes_the_bundle_the_app_builds(self, monkeypatch, tmp_path):
        """`api.export_bundle` with the choices the panel collected writes the
        app's files and the same tables: one writer, two surfaces."""
        import scanpath_studio as sps
        from scanpath_studio.ui import export_ui

        calls: list = []
        real_build_download = export_ui.build_download

        def capturing(*args, **kwargs):
            result = real_build_download(*args, **kwargs)
            calls.append((args, result[0]))
            return result

        monkeypatch.setattr(export_ui, "build_download", capturing)

        at = _boot(subtab=SUBTAB_EXPORT)
        at.radio(key=editor_key(at, "bulk_export_scope")).set_value(
            "All trials of one participant"
        )
        at.pills(key=editor_key(at, "bulk_export_figfmts")).set_value([])
        at.pills(key=editor_key(at, "bulk_export_tabular")).set_value(
            ["Fixations", "Word measures"]
        )
        at.multiselect(key=editor_key(at, "bulk_export_screens")).set_value(
            ["Paragraph"]
        )
        at.run(timeout=60)
        at.selectbox(key=editor_key(at, "bulk_export_scope_pid")).set_value("l7_183")
        at.run(timeout=60)
        _clean(at, "after picking the tables:")
        next(b for b in at.button if b.label == "Build export").click()
        at.run(timeout=120)
        _clean(at, "after building the bundle:")

        (_, _, options), app_zip = calls[-1]
        words, fixations = sps.load_sample_data()
        script_zip = sps.export_bundle(
            words, fixations, tmp_path / "bundle.zip", options=options
        ).read_bytes()
        with (
            zipfile.ZipFile(io.BytesIO(app_zip)) as app,
            zipfile.ZipFile(io.BytesIO(script_zip)) as script,
        ):
            assert script.namelist() == app.namelist()
            tables = [n for n in app.namelist() if n.endswith(".csv")]
            assert any(n.endswith("/measures.csv") for n in tables)
            for name in [*tables, "read_csv.R"]:
                assert script.read(name) == app.read(name), name

    def test_build_export_zips_the_filtered_pool_and_honours_the_scope(
        self, monkeypatch
    ):
        from scanpath_studio.ui import export_ui

        calls: list = []
        real_build_download = export_ui.build_download

        def capturing(*args, **kwargs):
            result = real_build_download(*args, **kwargs)
            calls.append((args, result[0], result[1]))
            return result

        monkeypatch.setattr(export_ui, "build_download", capturing)

        at = _boot(subtab=SUBTAB_EXPORT)
        # No zip to download yet. The Current figure's "⬇ Download PNG" is always
        # there (it renders on click), so look for the zip by label.
        assert "⬇ Download bundle (zip)" not in self._download_labels(at), (
            "the zip download button must only appear after a build"
        )

        # Narrow to one reader — the export's default scope is the filtered pool.
        participants = at.multiselect(key=editor_key(at, "filter_participants"))
        participants.set_value(["l7_183"])
        at.run(timeout=60)
        _clean(at, "after narrowing to one participant:")
        pool = _trial_ids(at)
        assert len(pool) == DEMO_TRIALS_OF_L7_183

        # Figures off (PDF is the default and needs Kaleido/Chrome); one table;
        # one screen of each trial, so each trial is one unit of the build.
        at.pills(key=editor_key(at, "bulk_export_figfmts")).set_value([])
        at.pills(key=editor_key(at, "bulk_export_tabular")).set_value(["Fixations"])
        at.multiselect(key=editor_key(at, "bulk_export_screens")).set_value(
            ["Paragraph"]
        )
        # Word boxes on, so the figure settings threaded into the export are
        # demonstrably the live ones rather than a default snapshot. (Their own
        # rail section's switch, not 📄 Stimulus.)
        at.toggle(key=editor_key(at, "global_show_words")).set_value(True)
        at.run(timeout=60)
        _clean(at, "after choosing export artifacts:")

        build = [b for b in at.button if b.label == "Build export"]
        assert build, "Build export button missing"
        build[0].click()
        at.run(timeout=120)
        _clean(at, "after building the export:")

        zip_bytes = _assert_one_filtered_export_built(calls, pool)

        # The demo's column-name map travels with its tables.
        # A screen's files sit in a folder named by its position in the trial
        # and its id. The Paragraph follows the title on an article's first
        # paragraph, and the question preview on every paragraph.
        _assert_one_reader_bundle(zip_bytes, pool)

        # The rendered download button is the real delivery path — and it is
        # drivable, so click it rather than only asserting it exists: that is
        # what proves the button is wired to a live payload and that the app
        # survives serving it.
        zip_button = [
            b for b in at.download_button if b.label == "⬇ Download bundle (zip)"
        ]
        assert zip_button, "the zip download button should render after a build"
        zip_button[0].click()
        at.run(timeout=60)
        _clean(at, "after clicking the zip download button:")

        # Scope "All" ignores the participant filter: the other readers' trials
        # come back, while the picker stays narrowed.
        at.radio(key=editor_key(at, "bulk_export_scope")).set_value("All")
        at.run(timeout=60)
        _clean(at, "after switching the export scope:")
        assert _trial_ids(at) == pool, "the scope radio must not change the pool"
        next(b for b in at.button if b.label == "Build export").click()
        at.run(timeout=120)
        _clean(at, "after building the whole-dataset export:")

        assert len(calls) == 2
        (_, _, options_all), zip_all, progress_all = calls[-1]
        assert options_all.export_unfiltered is True
        assert progress_all.errors == []
        assert progress_all.finished_trials == DEMO_TRIALS_IN_PICKER
        names_all = self._zip_names(zip_all)
        _assert_whole_dataset_bundle(names_all)

    def test_picking_an_item_keeps_a_finished_bundle(self):
        """A click in the figure does not discard a built bundle; the panel says
        that it lacks the new selection."""
        at = _boot(subtab=SUBTAB_EXPORT)
        at.radio(key=editor_key(at, "bulk_export_scope")).set_value("This trial")
        at.pills(key=editor_key(at, "bulk_export_figfmts")).set_value(["HTML"])
        at.run(timeout=60)
        next(b for b in at.button if b.label == "Build export").click().run(timeout=60)
        built = at.session_state["_bulk_export_cache"]["data"]

        def notes() -> list[str]:
            return [c.value for c in at.caption if "since this bundle" in c.value]

        assert not notes()
        at.session_state["single_selected_fixations"] = ["2"]
        at.run(timeout=60)
        _clean(at, "after picking a fixation:")
        assert at.session_state["_bulk_export_cache"]["data"] is built
        assert notes()
        next(b for b in at.button if b.label == "Build export").click().run(timeout=60)
        built = at.session_state["_bulk_export_cache"]["data"]
        assert not notes()
        # Clearing the selection leaves marks the bundle still has.
        at.session_state["single_selected_fixations"] = []
        at.run(timeout=60)
        assert at.session_state["_bulk_export_cache"]["data"] is built
        assert notes()
        # Leaving the selection out is an export setting: no marked bundle stays
        # on offer.
        at.session_state["single_selected_fixations"] = ["2"]
        at.session_state["export_selection"] = False
        at.run(timeout=60)
        _clean(at, "after leaving the selection out:")
        assert "_bulk_export_cache" not in at.session_state

    def test_a_retry_marks_the_items_the_bundle_was_built_with(self, monkeypatch):
        from contextlib import contextmanager

        from scanpath_studio.figures import export
        from scanpath_studio.ui import export_ui

        @contextmanager
        def unavailable(_enabled):
            def render(*_args):
                raise RuntimeError("Layer renderer unavailable")

            yield render

        requests = []
        bulk_export = export_ui.bulk_export

        def recorded(request, *args, **kwargs):
            requests.append(request.settings.get("selected_fixations"))
            return bulk_export(request, *args, **kwargs)

        monkeypatch.setattr(export, "_figure_renderer", unavailable)
        monkeypatch.setattr(export_ui, "bulk_export", recorded)
        at = _boot(subtab=SUBTAB_EXPORT)
        at.radio(key=editor_key(at, "bulk_export_scope")).set_value("This trial")
        at.pills(key=editor_key(at, "bulk_export_figfmts")).set_value(["HTML"])
        at.toggle(key=editor_key(at, "bulk_export_layers")).set_value(True)
        at.session_state["single_selected_fixations"] = ["2"]
        at.run(timeout=60)
        next(b for b in at.button if b.label == "Build export").click().run(timeout=60)
        at.session_state["single_selected_fixations"] = ["7"]
        at.run(timeout=60)
        next(
            b for b in at.button if b.label == "Retry failed figure files"
        ).click().run(timeout=60)
        _clean(at, "after the retry:")
        assert requests == [["2"], ["2"]]
        assert any("since this bundle" in c.value for c in at.caption)

    def test_stopping_a_layer_retry_keeps_the_partial_bundle(self, monkeypatch):
        from contextlib import contextmanager

        from scanpath_studio.figures import export
        from scanpath_studio.ui import export_ui

        @contextmanager
        def unavailable(_enabled):
            def render(*_args):
                raise RuntimeError("Layer renderer unavailable")

            yield render

        monkeypatch.setattr(export, "_figure_renderer", unavailable)
        at = _boot(subtab=SUBTAB_EXPORT)
        at.radio(key=editor_key(at, "bulk_export_scope")).set_value("This trial")
        at.pills(key=editor_key(at, "bulk_export_figfmts")).set_value(["HTML"])
        at.toggle(key=editor_key(at, "bulk_export_layers")).set_value(True)
        at.run(timeout=60)
        next(b for b in at.button if b.label == "Build export").click().run(timeout=60)
        _clean(at, "after the layer failures:")
        original = at.session_state["_bulk_export_cache"]["data"]

        @contextmanager
        def stopped(_enabled):
            export_ui._stop_bulk_export(export_ui._bulk_export_task_key(), retry=True)
            yield None  # The cancellation checkpoint fires before rendering.

        monkeypatch.setattr(export, "_figure_renderer", stopped)
        next(
            b for b in at.button if b.label == "Retry failed figure files"
        ).click().run(timeout=60)
        at.run(timeout=60)
        _clean(at, "after stopping the retry:")
        assert any("Retry stopped" in str(w.value) for w in at.warning)
        assert at.session_state["_bulk_export_cache"]["data"] == original
        assert "⬇ Download bundle (zip)" in self._download_labels(at)
        assert any(b.label == "Retry failed figure files" for b in at.button)

    def test_the_plan_is_said_and_a_stopped_build_offers_no_bundle(self, monkeypatch):
        """Before the build, the panel says what it will write; Stop mid-build
        ends it before the next screen, says so, and offers no zip."""
        from scanpath_studio.ui import export_ui

        real_bulk_export = export_ui.bulk_export

        def stopped_at_once(*args, **kwargs):
            # What a Stop click does, from inside the running build.
            export_ui._stop_bulk_export(export_ui._bulk_export_task_key())
            return real_bulk_export(*args, **kwargs)

        monkeypatch.setattr(export_ui, "bulk_export", stopped_at_once)
        at = _boot(subtab=SUBTAB_EXPORT)
        at.radio(key=editor_key(at, "bulk_export_scope")).set_value("This trial")
        at.pills(key=editor_key(at, "bulk_export_figfmts")).set_value(["HTML", "SVG"])
        at.multiselect(key=editor_key(at, "bulk_export_screens")).set_value(
            ["Paragraph"]
        )
        at.run(timeout=60)
        _clean(at, "after picking HTML + SVG:")
        captions = " ".join(str(c.value) for c in at.caption)
        assert "Exports 1 of 36 trials: 2 figure files." in captions

        next(b for b in at.button if b.label == "Build export").click()
        at.run(timeout=120)
        assert not at.exception, at.exception
        assert "⬇ Download bundle (zip)" not in self._download_labels(at)
        at.run(timeout=60)
        _clean(at, "after the stopped build:")
        warnings = " ".join(str(w.value) for w in at.warning)
        assert "Export stopped" in warnings
        assert "⬇ Download bundle (zip)" not in self._download_labels(at)
        # The session is as it was: the choices that led to the build stand.
        assert at.radio(key=editor_key(at, "bulk_export_scope")).value == "This trial"
        assert list(at.pills(key=editor_key(at, "bulk_export_figfmts")).value) == [
            "HTML",
            "SVG",
        ]

    def test_smaller_png_files_rebuilds_figures_and_layers(self, monkeypatch):
        from contextlib import contextmanager

        from PIL import Image

        from scanpath_studio.figures import export
        from scanpath_studio.figures.file_citation import stamp

        buffer = io.BytesIO()
        Image.new("RGBA", (120, 80), (31, 73, 122, 128)).save(
            buffer, "PNG", compress_level=0
        )
        original = stamp(buffer.getvalue(), "png")

        @contextmanager
        def renderer(_enabled):
            yield lambda _fig, fmt, *_: original if fmt == "png" else b"<svg/>"

        monkeypatch.setattr(export, "_figure_renderer", renderer)
        at = _boot(subtab=SUBTAB_EXPORT)
        at.radio(key=editor_key(at, "bulk_export_scope")).set_value("This trial")
        at.pills(key=editor_key(at, "bulk_export_figfmts")).set_value(["PNG", "SVG"])
        at.toggle(key=editor_key(at, "bulk_export_layers")).set_value(True)
        at.run(timeout=60)
        assert at.toggle(key=editor_key(at, "bulk_export_compact_pngs")).value is False

        def build():
            next(b for b in at.button if b.label == "Build export").click().run(
                timeout=60
            )
            _clean(at, "after building PNG figures and layers:")
            with zipfile.ZipFile(
                io.BytesIO(at.session_state["_bulk_export_cache"]["data"])
            ) as z:
                return {
                    p: z.read(p) for p in z.namelist() if p.endswith((".png", ".svg"))
                }

        fast = build()
        at.toggle(key=editor_key(at, "bulk_export_compact_pngs")).set_value(True).run(
            timeout=60
        )
        assert "⬇ Download bundle (zip)" not in self._download_labels(at)
        smaller = build()
        assert smaller.keys() == fast.keys()
        assert any("/layers/" in path and path.endswith(".png") for path in fast)
        for path in fast:
            if path.endswith(".png"):
                assert fast[path] == original and len(smaller[path]) < len(original)
            else:
                assert smaller[path] == fast[path] == b"<svg/>"

    def test_the_html_files_choice_reaches_the_bundle(self, monkeypatch):
        from scanpath_studio.ui import export_ui

        calls: list = []
        real_bulk_export = export_ui.bulk_export

        def capturing(request, options, **kwargs):
            calls.append(options)
            return real_bulk_export(request, options, **kwargs)

        monkeypatch.setattr(export_ui, "bulk_export", capturing)
        at = _boot(subtab=SUBTAB_EXPORT)
        at.radio(key=editor_key(at, "bulk_export_scope")).set_value("This trial")
        at.pills(key=editor_key(at, "bulk_export_figfmts")).set_value(["HTML"])
        at.run(timeout=60)
        choice = at.checkbox(key=editor_key(at, "bulk_export_html_self_contained"))
        assert choice.value is False
        choice.set_value(True)
        at.run(timeout=60)
        next(b for b in at.button if b.label == "Build export").click()
        at.run(timeout=120)
        _clean(at, "after a self-contained HTML build:")
        assert calls and calls[-1].html_self_contained is True

    def test_a_missing_browser_is_said_and_a_partial_build_counts_its_failures(
        self, monkeypatch
    ):
        """With no browser on the server, picking PNG says so before the
        build; the build reports how many figures it made and how many failed,
        keeps the HTML it could make downloadable — and when it made none, the
        error list opens by itself."""
        from contextlib import contextmanager

        import scanpath_studio.figures.animation_export as anim
        import scanpath_studio.figures.export as export_mod

        @contextmanager
        def no_browser(enabled):
            def render(fig, fmt, width, height, scale):
                raise RuntimeError(anim.CHROME_INSTALL_HINT)

            yield render

        monkeypatch.setattr(anim, "chrome_available", lambda: False)
        monkeypatch.setattr(export_mod, "_figure_renderer", no_browser)

        at = _boot(subtab=SUBTAB_EXPORT)
        at.radio(key=editor_key(at, "bulk_export_scope")).set_value("This trial")
        at.pills(key=editor_key(at, "bulk_export_figfmts")).set_value(["PNG", "HTML"])
        at.multiselect(key=editor_key(at, "bulk_export_screens")).set_value(
            ["Paragraph"]
        )
        at.run(timeout=60)
        _clean(at, "after picking PNG + HTML:")
        warnings = " ".join(str(w.value) for w in at.warning)
        assert "on the computer running Scanpath Studio" in warnings

        next(b for b in at.button if b.label == "Build export").click()
        at.run(timeout=120)
        assert not at.exception, at.exception
        partial = [str(w.value) for w in at.warning if "Partly built" in str(w.value)]
        assert partial and "1 of 2 figures made · 1 failed" in partial[0]
        errors = next(e for e in at.expander if e.label.startswith("Export errors"))
        assert errors.proto.expanded is False
        assert "⬇ Download bundle (zip)" in self._download_labels(at)

        at.pills(key=editor_key(at, "bulk_export_figfmts")).set_value(["PNG"])
        at.run(timeout=60)
        next(b for b in at.button if b.label == "Build export").click()
        at.run(timeout=120)
        assert not at.exception, at.exception
        failed = [str(e.value) for e in at.error]
        assert failed and failed[0].startswith("No figures were made")
        errors = next(e for e in at.expander if e.label.startswith("Export errors"))
        assert errors.proto.expanded is True
        assert "⬇ Download bundle (zip)" in self._download_labels(at)


@pytest.mark.timeout(180)
class TestRecoveryCachePanelFlow:
    """Saved work reports the session on disk and confirms deletion."""

    @staticmethod
    def _boot_local(tmp_path, monkeypatch) -> AppTest:
        """Boot on the Data page with persistence on, in a throwaway folder.

        Under AppTest neither the server address nor ``st.context.url`` reads
        as loopback, so the persistence gate would otherwise report a hosted
        deployment; the env override is the supported way in. ``SCANPATH_STUDIO_STATE_DIR`` keeps the test off the real
        ``~/.cache`` folder.
        """
        monkeypatch.setenv("SCANPATH_STUDIO_PERSIST", "1")
        monkeypatch.setenv("SCANPATH_STUDIO_STATE_DIR", str(tmp_path))
        at = AppTest.from_file(APP_SCRIPT)
        at.session_state["data_source_choice"] = SYNTHETIC_SOURCE
        at.session_state["data_workspace"] = "Saved work"
        return _rerun(at, view=VIEW_DATA)

    def test_panel_reports_the_store_and_its_folder(self, tmp_path, monkeypatch):
        from scanpath_studio.dataio import persistence

        at = self._boot_local(tmp_path, monkeypatch)
        _clean(at, "cache panel:")
        body = " ".join(str(m.value) for m in at.markdown)
        assert "**Automatic saving is on.** Your work reopens on this server." in body
        captions = " ".join(str(c.value) for c in at.caption)
        assert "The app saves datasets you add" in captions
        assert f"Session folder · `{tmp_path}`" in captions

        # Working in the app writes the cache — the panel's own claim.
        assert (tmp_path / "manifest.json").is_file()
        assert persistence.cache_status(tmp_path)["settings"] > 0
        # No saving toggle, no Reset.
        assert not [t for t in at.toggle if t.key == "persist_local_saving"]
        labels = {p.proto.popover.label for p in at.get("popover")}
        gone = {"Clear recovery cache", "Reset everything", "What's saved, and where"}
        assert not labels & gone, labels

    def test_panel_lists_and_deletes_a_downloaded_dataset(self, tmp_path, monkeypatch):
        """A downloaded corpus is on this computer too, though the cache never
        copies it: the list names it, beside the datasets you added, with its
        size and folder, and its own 🗑
        deletes its files — only after a confirmation, and only its files —
        and **Select dataset** stops offering it."""
        from scanpath_studio.dataio import potec
        from scanpath_studio.shared.constants import POTEC_CHOICE

        folder = tmp_path / "downloads" / "PoTeC"
        tsv = folder / "eyetracking_data" / "scanpaths" / "reader1.tsv"
        tsv.parent.mkdir(parents=True)
        tsv.write_bytes(b"x" * 2048)
        (folder / "notes.txt").write_text("mine")
        from scanpath_studio.dataio.persistence import save_state
        from tests.test_persistence import _dataset

        save_state({"_datasets": {"Corpus": _dataset()}}, tmp_path / "cache")
        monkeypatch.setenv("SCANPATH_STUDIO_DOWNLOAD_DIR", str(folder.parent))
        monkeypatch.setenv("SCANPATH_LOCAL_FS", "1")
        monkeypatch.setattr(
            potec,
            "potec_present",
            lambda root: (Path(root) / "eyetracking_data").is_dir(),
        )
        at = self._boot_local(tmp_path / "cache", monkeypatch)
        _clean(at, "cache panel:")
        body = " ".join(str(m.value) for m in at.markdown)
        assert {"Dataset downloads", "Your session"} <= {h.value for h in at.subheader}
        assert "**Corpus** · " in body
        assert "**PoTeC**" in body
        assert any(f"2.0 KB · `{folder}`" in c.value for c in at.caption)
        assert POTEC_CHOICE in at.session_state["_data_source_entries"]

        at.button(key="saved_here_delete_0").click()
        _rerun(at, view=VIEW_DATA)
        body = " ".join(str(m.value) for m in at.markdown)
        assert "This deletes 1 file of **PoTeC** (2.0 KB)" in body
        assert tsv.is_file(), "nothing goes before Delete"
        # A button inside the dialog reruns only the dialog, as in the browser;
        # the dialog's own rerun brings the page and its toast back.
        at.button(key="saved_here_delete_confirm").click()
        _rerun(at, view=VIEW_DATA)
        assert not at.exception, at.exception
        assert not tsv.exists()
        assert (folder / "notes.txt").is_file()
        assert "Deleted the downloaded PoTeC (2.0 KB)" in " ".join(
            str(t.value) for t in at.toast
        )
        body = " ".join(str(m.value) for m in at.markdown)
        assert "**PoTeC**" not in body
        assert POTEC_CHOICE not in at.session_state["_data_source_entries"]

    def test_a_loopback_run_names_the_computer_as_the_saved_location(
        self, tmp_path, monkeypatch
    ):
        from scanpath_studio.ui import app

        monkeypatch.setattr(app, "server_bound_to_loopback", lambda: True)
        at = self._boot_local(tmp_path, monkeypatch)
        _clean(at, "cache panel:")
        assert any(
            "Your work reopens on this computer." in m.value for m in at.markdown
        )

    def test_clear_what_is_saved_lists_then_starts_over(self, tmp_path, monkeypatch):
        """The confirmation names what goes, and a confirmed clear
        starts the app over — the session is emptied too, so the run that
        follows cannot write the old work back."""
        at = self._boot_local(tmp_path, monkeypatch)
        _clean(at, "cache panel:")
        assert (tmp_path / "manifest.json").is_file()
        at.button(key="saved_here_clear").click()
        _rerun(at, view=VIEW_DATA)
        body = " ".join(str(m.value) for m in at.markdown)
        assert "the view, trial and plot settings you left" in body
        assert (tmp_path / "manifest.json").is_file(), "nothing goes before Delete"
        # A button inside the dialog reruns only the dialog, as in the browser.
        at.button(key="saved_here_clear_confirm").click()
        at.run(timeout=60)
        assert not at.exception, at.exception
        # A first visit: the dataset picked before is gone with the session…
        assert at.session_state["data_source_choice"] != SYNTHETIC_SOURCE
        assert "Cleared what was saved" in " ".join(str(t.value) for t in at.toast)
        # …and what is saved now is the fresh session's, not the old work.
        from scanpath_studio.dataio import persistence

        assert persistence.cache_status(tmp_path)["datasets"] == []

    def test_the_section_is_only_on_the_data_page(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SCANPATH_STUDIO_PERSIST", "1")
        monkeypatch.setenv("SCANPATH_STUDIO_STATE_DIR", str(tmp_path))
        at = AppTest.from_file(APP_SCRIPT)
        at.session_state["data_source_choice"] = SYNTHETIC_SOURCE
        at.run(timeout=60)
        _clean(at, "Scanpath view:")
        body = " ".join(str(m.value) for m in at.markdown)
        assert "**Automatic saving is on.**" not in body

    def test_an_attached_metadata_table_survives_a_refresh(self, tmp_path, monkeypatch):
        """End to end: attach a table, refresh, and its field is still in the
        filter funnel. A fresh ``AppTest`` is a fresh
        browser session on the same machine, which is what a refresh is."""
        from scanpath_studio.dataio import metadata as md

        monkeypatch.setenv("SCANPATH_STUDIO_PERSIST", "1")
        monkeypatch.setenv("SCANPATH_STUDIO_STATE_DIR", str(tmp_path))
        at = AppTest.from_file(APP_SCRIPT)
        at.run(timeout=90)
        _clean(at, "first session:")
        readers = list(
            at.multiselect(key=editor_key(at, "filter_participants")).options
        )
        languages = ["Hebrew"] + ["English"] * (len(readers) - 1)
        attached = md.Grain.PARTICIPANT.build(
            pd.DataFrame({"participant_id": readers, "native_language": languages}),
            "participant_id",
            source_name="readers.csv",
            keys=readers,
        )
        # As the uploader leaves it: the table, its raw frame, the file's id.
        at.session_state[md.SESSION_KEY] = attached
        at.session_state[md.RAW_SESSION_KEY] = attached.frame
        at.session_state[md.FILE_SESSION_KEY] = "readers-file-id"
        at.run(timeout=90)
        _clean(at, "after attaching:")

        refreshed = AppTest.from_file(APP_SCRIPT)
        refreshed.run(timeout=90)
        _clean(refreshed, "after the refresh:")
        assert refreshed.session_state[md.SESSION_KEY].names == ("native_language",)
        refreshed.session_state["filter_meta_native_language"] = ["Hebrew"]
        refreshed.run(timeout=90)
        _clean(refreshed, "filtering on the restored field:")
        assert refreshed.session_state["_trial_filters"].select_params()[0] == [
            readers[0]
        ]
        # And visiting the Data page — whose uploader is empty now — keeps it.
        _rerun(refreshed, view=VIEW_DATA)
        _clean(refreshed, "on the Data page:")
        assert md.SESSION_KEY in refreshed.session_state

    def test_panel_says_nothing_is_stored_on_a_hosted_deployment(self, monkeypatch):
        # No override, and nothing loopback under AppTest == the hosted case.
        monkeypatch.delenv("SCANPATH_STUDIO_PERSIST", raising=False)
        at = AppTest.from_file(APP_SCRIPT)
        at.session_state["data_source_choice"] = SYNTHETIC_SOURCE
        at.session_state["data_workspace"] = "Saved work"
        at = _rerun(at, view=VIEW_DATA)
        _clean(at, "hosted cache panel:")
        captions = " ".join(str(c.value) for c in at.caption)
        assert any("ends when you close or refresh" in m.value for m in at.markdown)
        assert "Session folder ·" not in captions

    def test_panel_says_saving_was_turned_off_in_plain_words(self, monkeypatch):
        """Turned off at launch: the sentence says so for everyone, and the
        variable is named only in the small line under it, for whoever starts
        the app."""
        monkeypatch.setenv("SCANPATH_STUDIO_PERSIST", "0")
        at = AppTest.from_file(APP_SCRIPT)
        at.session_state["data_source_choice"] = SYNTHETIC_SOURCE
        at.session_state["data_workspace"] = "Saved work"
        at = _rerun(at, view=VIEW_DATA)
        _clean(at, "turned-off cache panel:")
        captions = [str(c.value) for c in at.caption]
        lead = next(
            m.value for m in at.markdown if "Automatic saving is off" in m.value
        )
        assert "SCANPATH_STUDIO_PERSIST" not in lead
        assert any("`SCANPATH_STUDIO_PERSIST=0`" in c for c in captions)
        assert not any("ends when you close or refresh" in m.value for m in at.markdown)


class TestAddDatasetMenu:
    """Creation actions and placeholders cannot become real sources."""

    @pytest.mark.parametrize("source", [AUTHOR_CHOICE, *MANUAL_SAMPLE_CHOICES])
    def test_authoring_cancel_and_save_dataset(self, source):
        at = _boot(synthetic=True)

        def _open_editor():
            if source == AUTHOR_CHOICE:
                at.button(key="add_manual_dataset_btn").click().run(timeout=60)
            else:
                _open_hand_drawn_sample(at, source)
                _rerun(at, view=VIEW_DATA)
                at.button(key="data_edit_current").click().run(timeout=60)

        _open_editor()
        at.button(key="cancel_authoring").click().run(timeout=60)
        _clean(at)
        # Cancelling the sample's editor returns to the sample, not the old source.
        assert at.session_state["data_source_choice"] == (
            SYNTHETIC_SOURCE if source == AUTHOR_CHOICE else source
        )
        assert not any(t.key == "author_text" for t in at.text_area)
        _open_editor()
        if source == AUTHOR_CHOICE:
            at.text_area(key=editor_key(at, "author_text")).set_value(
                "My example text"
            ).run()
            at.button(key=f"author_reset_fixations_{source}").click().run()
        at.text_input(key=editor_key(at, f"author_dataset_name_{source}")).set_value(
            "My example"
        ).run(timeout=60)
        if source != AUTHOR_CHOICE:
            stimulus = at.text_area(key=editor_key(at, "author_text"))
            rtl = source == HEBREW_SAMPLE_CHOICE
            assert at.checkbox(key=editor_key(at, "author_right_to_left")).value == rtl
            assert stimulus.value == (
                "החתול ישב\nעל השטיח." if rtl else "The cat sat\non the mat."
            )
            edited = stimulus.value + "!"
            stimulus.set_value(edited)
        next(b for b in at.button if b.label == "Save dataset").click().run(timeout=60)
        _clean(at)
        assert at.session_state["data_source_choice"] == "My example"
        saved = at.session_state["_datasets"]["My example"]
        assert not saved["words"].empty
        assert not saved["fixations"].empty
        assert saved["authoring"]
        assert at.selectbox(key="data_source_picker").value == "My example"
        assert not any(t.key == "author_text" for t in at.text_area)
        if source == AUTHOR_CHOICE:
            at.button(key="add_manual_dataset_btn").click().run(timeout=60)
            name = at.text_input(key=editor_key(at, f"author_dataset_name_{source}"))
            assert name.value == "My saved scanpath"
            at.button(key="cancel_authoring").click().run(timeout=60)
        else:
            assert at.session_state["_manual_scanpath_drafts"][source][0] == edited
            for _, line in saved["words"].groupby("line_idx"):
                assert (
                    line.x.is_monotonic_decreasing
                    if source == HEBREW_SAMPLE_CHOICE
                    else line.x.is_monotonic_increasing
                )
        # The figure's Edit drawing action opens the saved dataset itself.
        at.button(key="edit_drawing_btn").click().run(timeout=60)
        _clean(at)
        assert at.button(key="cancel_authoring").label == "✕ Cancel"
        assert widget_named(at.button, "Save changes")
        at.button(key="cancel_authoring").click().run(timeout=60)
        _rerun(at, view=VIEW_DATA)
        assert "My example" in _dataset_names(at)
        assert at.button(key="data_edit_current").label == "Edit drawing"

    def test_closing_a_draft_returns_to_the_sample_and_both_menus_resume_it(self):
        at = _boot(synthetic=True)
        assert not any(b.key == "edit_drawing_btn" for b in at.button)
        _open_hand_drawn_sample(at, HEBREW_SAMPLE_CHOICE)
        assert at.button(key="add_manual_dataset_btn").label == "Draw a scanpath"
        at.button(key="add_manual_dataset_btn").click().run(timeout=60)
        at.text_area(key=editor_key(at, "author_text")).set_value("First draft").run(
            timeout=60
        )
        at.button(key="cancel_authoring").click().run(timeout=60)
        _clean(at)
        assert at.selectbox(key="data_source_picker").value == HEBREW_SAMPLE_CHOICE
        assert at.button(key="add_manual_dataset_btn").label == "Resume drawing"
        _rerun(at, view=VIEW_DATA)
        resume = at.button(key="create_manual_scanpath_btn")
        assert resume.label == "Resume drawing"
        resume.click().run(timeout=60)
        _clean(at)
        assert at.text_area(key=editor_key(at, "author_text")).value == "First draft"
        _rerun(at, view=VIEW_DATA)
        _clean(at)
        assert at.button(key="data_open_in_scanpath")
        assert not any(b.key == "data_edit_current" for b in at.button)

    def test_editable_sample_and_manual_draft_are_independent(self):
        from scanpath_studio.shared.constants import MANUAL_SAMPLE_CHOICE

        at = _boot(synthetic=True)
        _open_hand_drawn_sample(at, MANUAL_SAMPLE_CHOICE)
        pin_view(at, VIEW_SCANPATH)
        at.run(timeout=60)
        _clean(at)
        # Opening the sample *shows* it; only its Edit button opens the editor.
        assert at.session_state["data_source_choice"] == MANUAL_SAMPLE_CHOICE
        assert not any(t.key == "author_text" for t in at.text_area)
        assert not any(b.key == "cancel_authoring" for b in at.button)
        assert any(s.label.startswith("Select trial") for s in at.selectbox)
        at.button(key="edit_drawing_btn").click().run(timeout=60)
        _clean(at)
        assert (
            at.text_area(key=editor_key(at, "author_text")).value
            == "The cat sat\non the mat."
        )
        assert not any("Plot controls" in h.value for h in at.subheader)
        assert not any(s.label.startswith("Select trial") for s in at.selectbox)
        at.text_area(key=editor_key(at, "author_text")).set_value(
            "An edited example."
        ).run(timeout=60)
        _rerun(at, view=VIEW_DATA)
        at.button(key="create_manual_scanpath_btn").click().run(timeout=60)
        _clean(at)
        assert (
            at.text_area(key=editor_key(at, "author_text")).value
            != "An edited example."
        )
        _rerun(at, view=VIEW_DATA)
        _clean(at)
        assert _dataset_names(at)
        assert "My scanpath" not in _dataset_names(at)
        # The edited sample stays reachable from the Dataset library; the
        # untouched one is listed nowhere.
        assert "Hand-drawn sample (English)" in _dataset_names(at)
        assert "Hand-drawn sample (Hebrew)" not in _dataset_names(at)
        at.button(key="create_manual_scanpath_btn").click().run(timeout=60)
        _clean(at)
        assert at.session_state["main_nav"] == VIEW_SCANPATH
        _open_hand_drawn_sample(at, MANUAL_SAMPLE_CHOICE)
        pin_view(at, "Corpus Analysis")
        at.run(timeout=60)
        _clean(at)
        assert not any(t.key == "author_text" for t in at.text_area)
        at.session_state["_author_editing"] = MANUAL_SAMPLE_CHOICE
        at.run(timeout=60)
        _clean(at)
        assert (
            at.text_area(key=editor_key(at, "author_text")).value
            == "An edited example."
        )

    @pytest.mark.parametrize("view", [VIEW_SCANPATH, VIEW_DATA])
    def test_draw_this_reading_opens_the_selected_reading(self, view):
        at = AppTest.from_file(APP_SCRIPT, default_timeout=60)
        at.query_params.update(
            {
                "source": "demo",
                "participant": "l7_183",
                "trial_id": "l7_183_2_2_5_Ele",
                "screen": "Answers",
            }
        )
        at.run(timeout=60)
        _clean(at)
        assert at.session_state["data_source_choice"] == DEMO_CHOICE
        if view == VIEW_DATA:
            _rerun(at, view=VIEW_DATA)
        widget_named(at.button, "Draw this reading").click().run(timeout=60)
        _clean(at)
        assert at.session_state["data_source_choice"] == AUTHOR_CHOICE
        text = at.text_area(key=editor_key(at, "author_text")).value
        assert text.startswith("Poland didn't have")
        assert len(at.session_state["_authored_events_frame"]) == 81

    def test_draw_this_reading_belongs_to_the_sample_data(self):
        at = _boot(synthetic=True)
        assert "Draw this reading" not in {b.label for b in at.button}

    def test_the_starter_offers_the_sample_data_before_it_is_here(
        self, monkeypatch, tmp_path
    ):
        from scanpath_studio.dataio import sample_store

        monkeypatch.setattr(sample_store, "package_folder", lambda: tmp_path)
        monkeypatch.setenv(sample_store.DOWNLOAD_DIR_ENV, str(tmp_path / "data"))
        at = _boot(synthetic=True)
        at.button(key="add_manual_dataset_btn").click().run(timeout=60)
        _clean(at)
        assert at.button(key=f"author_sample_{AUTHOR_CHOICE}_download")
        assert "Use this reading" not in {b.label for b in at.button}

    def test_trying_a_sentence_and_clearing_its_fixations_are_undoable(self):
        at = _boot(synthetic=True)
        at.button(key="add_manual_dataset_btn").click().run(timeout=60)
        _clean(at)

        def passage():
            return at.text_area(key=editor_key(at, "author_text")).value

        def click(label):
            widget_named(at.button, label).click().run(timeout=60)
            _clean(at)

        def check_without_fixations(text):
            assert passage() == text
            assert at.session_state["_authored_events_frame"].empty
            assert widget_named(at.button, "Save dataset").disabled

        check_without_fixations("")
        click("Try a sentence")
        sentence = passage()
        assert sentence.strip()
        assert all(b.disabled for b in at.button if b.label == "Try a sentence")
        check_without_fixations(sentence)
        click("Undo")
        check_without_fixations("")
        click("Redo")
        check_without_fixations(sentence)

        click("Add one fixation per word")
        drawn = at.session_state["_authored_events_frame"].copy()
        assert drawn["word_id"].tolist() == list(range(1, len(sentence.split()) + 1))
        assert not widget_named(at.button, "Save dataset").disabled
        click("Clear fixations")
        check_without_fixations(sentence)
        click("Undo")
        pd.testing.assert_frame_equal(at.session_state["_authored_events_frame"], drawn)
        assert not widget_named(at.button, "Save dataset").disabled
        click("Redo")
        check_without_fixations(sentence)

    def test_starting_from_a_sample_reading_can_be_undone(self):
        at = _boot(synthetic=True)
        at.button(key="add_manual_dataset_btn").click().run(timeout=60)
        at.text_area(key=editor_key(at, "author_text")).set_value("My own words.").run(
            timeout=60
        )
        source = AUTHOR_CHOICE
        at.selectbox(key=f"author_sample_reading_{source}").select(
            "l7_183\x1fl7_183_2_2_5_Ele"
        ).run(timeout=60)
        at.button(key=f"author_use_sample_reading_{source}").click().run(timeout=60)
        _clean(at)
        text = at.text_area(key=editor_key(at, "author_text")).value
        assert text.startswith("Poland didn't have")
        next(b for b in at.button if b.label == "Undo").click().run(timeout=60)
        _clean(at)
        assert at.text_area(key=editor_key(at, "author_text")).value == "My own words."

    def test_manual_action_opens_the_editor_and_keeps_the_draft(self):
        at = _boot(synthetic=True)
        assert AUTHOR_CHOICE not in at.session_state["_data_source_entries"]
        at.button(key="add_manual_dataset_btn").click().run(timeout=60)
        _clean(at)
        assert at.session_state["data_source_choice"] == AUTHOR_CHOICE
        assert not any("Plot controls" in h.value for h in at.subheader)
        assert not any(s.label.startswith("Select trial") for s in at.selectbox)
        authored = at.session_state["_authored_events_frame"].copy()
        at.text_area(key=editor_key(at, "author_text")).set_value(
            "A small manual trial."
        ).run(timeout=60)
        _rerun(at, view="Corpus Analysis")
        at.selectbox(key="data_source_picker").select("Bundled demo").run(timeout=60)
        at.button(key="add_manual_dataset_btn").click().run(timeout=60)
        _clean(at)
        assert (
            at.text_area(key=editor_key(at, "author_text")).value
            == "A small manual trial."
        )
        # Editing the text keeps the authored fixations rather than reseeding.
        kept = at.session_state["_authored_events_frame"]
        assert kept[["fixation_id", "x", "y"]].equals(
            authored[["fixation_id", "x", "y"]]
        )

    def test_import_action_opens_the_existing_wizard(self):
        at = _boot(synthetic=True)
        at.button(key="import_dataset_btn").click().run(timeout=60)
        _clean(at)
        assert at.session_state["_show_upload_wizard"] is True
        assert at.session_state["main_nav"] == VIEW_DATA
        assert at.session_state["_prev_source"] == SYNTHETIC_SOURCE
        assert at.button(key="cancel_add_data")
        assert at.file_uploader

    def test_the_picker_offers_only_datasets(self):
        """No "More coming soon!" entry; its help says it instead."""
        at = _boot()
        picker = at.selectbox(key="data_source_picker")
        assert "More coming soon!" not in picker.options
        assert len(picker.options) == len(at.session_state["_data_source_entries"])

    def test_the_picker_lists_the_sample_data_beside_your_datasets(self):
        """The hand-drawn samples are listed nowhere until a link opens one."""
        at = AppTest.from_file(APP_SCRIPT, default_timeout=60)
        at.session_state["_datasets"] = {
            "My study": {
                "words": load_sample_data()[0].head(40),
                "fixations": load_sample_data()[1].head(40),
            }
        }
        at.run(timeout=60)
        _clean(at)
        picker = at.selectbox(key="data_source_picker")
        assert picker.value == DEMO_CHOICE
        assert at.session_state["_data_source_entries"] == [
            DEMO_CHOICE,
            "My study",
        ]
        assert not set(MANUAL_SAMPLE_CHOICES) & set(
            at.session_state["_dataset_library_entries"]
        )

    @pytest.mark.parametrize(
        ("link", "source"),
        [
            ("manual_sample", "Hand-drawn sample"),
            ("manual_sample_he", HEBREW_SAMPLE_CHOICE),
        ],
    )
    def test_a_link_to_a_hand_drawn_sample_opens_and_lists_it(self, link, source):
        at = AppTest.from_file(APP_SCRIPT, default_timeout=60)
        at.query_params["source"] = link
        at.run(timeout=60)
        _clean(at)
        assert at.session_state["data_source_choice"] == source
        picker = at.selectbox(key="data_source_picker")
        assert picker.value == source
        assert any(MANUAL_SAMPLE_CHOICES[source] in o for o in picker.options)
        # Another dataset picked, the sample leaves the picker and the Dataset
        # library: drawing starts from a Sample data reading.
        picker.select(DEMO_CHOICE).run(timeout=60)
        _clean(at)
        assert source not in at.session_state["_data_source_entries"]
        assert source not in at.session_state["_dataset_library_entries"]


@pytest.mark.timeout(180)
class TestAuthoringEditorFlow:
    """The ✏️ Draw a scanpath grid, driven the way a browser drives it.

    ``st.data_editor`` keeps its edits as a *delta* against the frame it was
    handed, and the browser re-sends that delta on every rerun. Feeding the
    editor's return value back in as the next run's input would apply the
    delta twice; after a row deletion the frame would also pick up a gapped
    index, which ``num_rows="dynamic"`` cannot add rows to. From there edits
    would land on the wrong rows and rows would disappear. The base frame must
    stay stable and range-indexed no matter how many reruns a live edit
    survives.
    """

    #: One edit, one added row and one deletion — what the browser holds after a
    #: user has been working in the grid for a moment.
    _DELTA = {
        "edited_rows": {0: {"duration_ms": 999}},
        "added_rows": [{"word_id": 2, "x": 100.0, "y": 100.0, "duration_ms": 300}],
        "deleted_rows": [1],
    }

    def _author(self) -> AppTest:
        at = AppTest.from_file(APP_SCRIPT)
        at.session_state["data_source_choice"] = AUTHOR_CHOICE
        at.run(timeout=60)
        at.text_area(key=editor_key(at, "author_text")).set_value(
            "Reading unfolds through several words."
        ).run()
        at.button(key=f"author_reset_fixations_{AUTHOR_CHOICE}").click().run()
        return at

    @staticmethod
    def _editor_key(at: AppTest) -> str:
        revision = int(at.session_state["_author_events_editor_revision"])
        return f"author_events_editor_{revision}"

    def test_the_editor_base_survives_repeated_reruns_with_a_live_edit(self):
        at = self._author()
        _clean(at, "authoring source:")
        base = at.session_state["_authored_events_frame"]
        original = base.copy()

        for _ in range(4):
            at.session_state[self._editor_key(at)] = dict(self._DELTA)
            at = at.run(timeout=60)
            _clean(at, "after an authoring edit:")
            base = at.session_state["_authored_events_frame"]
            # A gapped index is the failure mode: it disables row-adding and
            # misaligns every subsequent edit.
            assert list(base.index) == list(range(len(base)))
            pd.testing.assert_frame_equal(base, original)

    def test_a_new_stimulus_keeps_the_fixations(self):
        """New text re-lays the words but keeps every authored fixation; the
        targets it left out of date are flagged, and one per word is an
        explicit reset."""
        at = self._author()
        before = at.session_state["_authored_events_frame"].copy()
        at.session_state["author_text"] = "one two three"
        at = at.run(timeout=60)
        after = at.session_state["_authored_events_frame"]
        assert after[["fixation_id", "x", "y", "duration_ms"]].equals(
            before[["fixation_id", "x", "y", "duration_ms"]]
        )
        assert any("target word" in str(w.value) for w in at.warning)
        widget_named(at.button, "Reset to one fixation per word").click().run(
            timeout=60
        )
        _clean(at, "after resetting the fixations:")
        after = at.session_state["_authored_events_frame"]
        assert len(after) == 3
        assert list(after.index) == [0, 1, 2]
        geometry_tables = [
            frame
            for frame in at.dataframe
            if {"text", "word_id", "line_idx", "x", "y", "width", "height"}
            <= set(frame.value.columns)
        ]
        assert geometry_tables, "parsed word geometry preview is missing"
        assert geometry_tables[0].value["text"].tolist() == ["one", "two", "three"]

    def test_a_row_with_neither_xy_nor_valid_target_is_called_out(self):
        at = self._author()
        at.session_state[self._editor_key(at)] = {
            "edited_rows": {1: {"word_id": 999, "x": None, "y": None}},
            "added_rows": [],
            "deleted_rows": [],
        }
        at = at.run(timeout=60)
        _clean(at, "with an unusable authoring row:")
        warnings = " ".join(str(w.value) for w in at.warning)
        assert "No X/Y" in warnings, "an undrawable row was dropped without saying so"
        assert "row 2" in warnings

    def _linked(self, events: str) -> AppTest:
        at = AppTest.from_file(APP_SCRIPT)
        at.query_params["source"] = "author"
        at.query_params["author_text"] = "alpha beta"
        at.query_params["author_events"] = events
        return at.run(timeout=60)

    def test_a_malformed_authored_link_warns_and_keeps_the_text(self):
        """A mixed event list is ignored with the existing warning, rather than
        raising from `pd.DataFrame` before the app draws its navigation."""
        at = self._linked('[{"x":100},1]')
        _clean(at, "with a malformed authored link:")
        assert any("unreadable authored scanpath" in str(w.value) for w in at.warning)
        assert at.session_state["author_text"] == "alpha beta"

    def test_valid_authored_link_events_survive_the_first_render(self):
        at = self._linked('[{"word_id": 2, "x": 123, "y": 45, "duration_ms": 456}]')
        _clean(at, "with a valid authored link:")
        events = at.session_state["_authored_events_frame"]
        assert events[["word_id", "x", "y", "duration_ms"]].to_dict("records") == [
            {"word_id": 2, "x": 123, "y": 45, "duration_ms": 456}
        ]


@pytest.mark.timeout(180)
def test_co_animating_two_readings_of_one_text_renders():
    """Animate and Compare can replay two readings recorded on the same text."""
    from scanpath_studio.dataio.synthetic import make_multipart_synthetic_data
    from scanpath_studio.shared.session_keys import (
        PENDING_COMPARE_STATE_KEY,
        SINGLE_ANIMATE,
        SINGLE_COMPARE_TOGGLE,
    )

    words, fixations = make_multipart_synthetic_data()
    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    at.session_state["_datasets"] = {
        "Two readers": {
            "words": pd.concat(
                [words, words.assign(participant_id="reader2")], ignore_index=True
            ),
            "fixations": pd.concat(
                [fixations, fixations.assign(participant_id="reader2")],
                ignore_index=True,
            ),
            "raw_gaze": pd.DataFrame(),
            "filter_fields": [],
            "composite_trial_columns": [],
        }
    }
    at.session_state["data_source_choice"] = "Two readers"
    at.run()
    _clean(at, "on boot:")
    at.session_state[SINGLE_ANIMATE] = True
    at.session_state[SINGLE_COMPARE_TOGGLE] = True
    at.session_state[PENDING_COMPARE_STATE_KEY] = {
        "participant_id": "synthetic",
        "trial_id": "multipart_demo",
    }
    at.run()
    _clean(at, "co-animating two readings of one text:")


@pytest.mark.timeout(180)
class TestCrossDatasetCompareFlow:
    """Pick scanpath B out of a *different* dataset and render it.

    Driven through the real widgets: turn Compare on, pick the second dataset,
    and assert the figure builds without an error and the two panels describe
    two different corpora.
    """

    def test_comparing_against_another_dataset_renders(self):
        from scanpath_studio.ui.data_source import COMPARE_SOURCE_KEY

        at = _boot()
        assert not at.exception, at.exception

        at.session_state["single_compare_toggle"] = True
        at.run(timeout=90)
        assert not at.exception, at.exception

        # The picker offers the other built-in sources; the active one is not
        # offered (that is what "This dataset" already means).
        picker = at.selectbox(key=editor_key(at, COMPARE_SOURCE_KEY))
        assert "This dataset" in picker.options
        assert SYNTHETIC_SOURCE in picker.options
        assert SAMPLE_DATA_NAME not in picker.options

        picker.set_value(SYNTHETIC_SOURCE)
        at.run(timeout=90)
        assert not at.exception, at.exception
        assert [e.value for e in at.error] == []

        # B now comes out of the synthetic corpus, whose single trial is `t1`.
        compare = at.selectbox(key=editor_key(at, "single_compare_trial"))
        assert compare.value is not None
        assert at.session_state["_share_selection"]["compare"]["source"] == (
            SYNTHETIC_SOURCE
        )

    def test_upload_named_this_dataset_selects_its_own_reading(self):
        from scanpath_studio.dataio.synthetic import (
            make_synthetic_fixations,
            make_synthetic_words,
        )
        from scanpath_studio.ui.data_source import COMPARE_SOURCE_KEY

        at = _boot()
        uploaded_trial = "only-in-upload"
        at.session_state["_datasets"] = {
            "This dataset": {
                "words": make_synthetic_words().assign(trial_id=uploaded_trial),
                "fixations": make_synthetic_fixations().assign(trial_id=uploaded_trial),
                "raw_gaze": pd.DataFrame(),
            }
        }
        at.session_state["single_compare_toggle"] = True
        at.run(timeout=90)
        picker = at.selectbox(key=editor_key(at, COMPARE_SOURCE_KEY))
        assert {"Same dataset as A", "This dataset"} <= set(picker.options)
        picker.set_value("This dataset").run(timeout=90)
        _clean(at, "comparing with the similarly named upload:")
        selected = at.session_state["_share_selection"]["compare"]
        assert selected["trial_id"] == uploaded_trial
        assert selected["source"] == "This dataset"

    @pytest.mark.parametrize("custom_labels", [False, True], ids=["default", "custom"])
    def test_renamed_datasets_in_the_plotted_legend(self, monkeypatch, custom_labels):
        from scanpath_studio.dataio.synthetic import (
            make_synthetic_fixations,
            make_synthetic_words,
        )
        from scanpath_studio.shared.constants import DATASET_ALIASES_KEY, DEMO_CHOICE
        from scanpath_studio.ui import tabs
        from scanpath_studio.ui.data_source import COMPARE_SOURCE_KEY

        at = AppTest.from_file(APP_SCRIPT)
        figures = {}
        monkeypatch.setattr(
            tabs,
            "render_true_scale_chart",
            lambda fig, *, key, **kwargs: figures.update({key: fig}),
        )
        fixations = make_synthetic_fixations()
        token = "original-upload-name"
        at.session_state["_datasets"] = {
            token: {
                "words": make_synthetic_words(),
                "fixations": fixations,
                "raw_gaze": pd.DataFrame(),
            }
        }
        at.session_state[DATASET_ALIASES_KEY] = {
            DEMO_CHOICE: "Reader group A",
            token: "Reader group B",
        }
        at.session_state["single_compare_toggle"] = True
        at.session_state[COMPARE_SOURCE_KEY] = token
        if custom_labels:
            at.session_state["cmp0_label_pattern"] = "{dataset_name}"
            at.session_state["cmp1_label_pattern"] = (
                "{dataset_name} / {participant_id} / {n_fixations}"
            )
        at.run(timeout=90)
        _clean(at, "rendering the comparison legend:")
        traces = {
            trace.name: trace for trace in figures["compare"].data if trace.showlegend
        }
        assert all(token not in name for name in traces)
        if custom_labels:
            assert "Reader group A" in traces
            b_label = f"Reader group B / synthetic / {len(fixations)}"
        else:
            (b_label,) = [
                name
                for name in traces
                if "Reader group B" in name and traces[name].mode.startswith("markers")
            ]
        assert list(traces[b_label].x) == fixations["x"].tolist()

    def test_overlay_resolves_to_a_split_layout_without_losing_the_choice(self):
        from scanpath_studio.ui.data_source import COMPARE_SOURCE_KEY

        at = _boot()
        at.session_state["single_compare_toggle"] = True
        at.session_state["single_compare_layout"] = "Overlay"
        at.session_state[COMPARE_SOURCE_KEY] = SYNTHETIC_SOURCE
        at.run(timeout=90)
        assert not at.exception, at.exception
        assert [e.value for e in at.error] == []
        # Resolved for this render, but the user's stored choice stands so a
        # same-dataset pair gets Overlay straight back.
        assert at.session_state["single_compare_layout"] == "Overlay"
        # The gate's reason does not carry the app's fallback, so the app says
        # it where it resolves Overlay away — once.
        captions = " ".join(str(caption.value) for caption in at.caption)
        assert captions.count("They are shown side by side instead.") == 1

    def test_an_animated_pair_on_two_screens_says_it_shows_one_scanpath(self):
        """The co-replay has no split layout and shows A alone, so its warning
        must not borrow the static figure's "shown side by side instead" (which
        the gate's reason does not carry)."""
        from scanpath_studio.ui.data_source import COMPARE_SOURCE_KEY

        at = _boot()
        at.session_state["single_compare_toggle"] = True
        at.session_state["single_animate"] = True
        at.session_state[COMPARE_SOURCE_KEY] = SYNTHETIC_SOURCE
        at.run(timeout=90)
        assert not at.exception, at.exception
        (warning,) = [
            str(w.value) for w in at.warning if "animated comparison" in str(w.value)
        ]
        assert warning.endswith("Only scanpath A is replayed.")
        assert "side by side" not in warning
        # And 🔗 Share's snippet reproduces what is drawn — A alone — rather than
        # a co-animation (`trial_b=` / `--compare-participant`) the app just refused.
        state = at.session_state["_snippet_state"]
        from scanpath_studio.figures import code_snippet

        code = code_snippet.reproduction_code(code_snippet.SnippetSource(), state)
        assert "--animate" in code.cli and "--compare-participant" not in code.cli
        assert "sps.animate_scanpath(" in code.python and "trial_b=" not in code.python

    def test_bs_filters_do_not_disturb_the_main_pool(self):
        from scanpath_studio.ui.data_source import COMPARE_SOURCE_KEY

        at = _boot()
        at.session_state["single_compare_toggle"] = True
        at.session_state[COMPARE_SOURCE_KEY] = SYNTHETIC_SOURCE
        at.run(timeout=90)
        assert not at.exception, at.exception

        before = _trial_ids(at)
        # B's filter set lives under the `cmp` prefix; writing one must not
        # touch `_trial_filters`, which scopes the whole app's pool.
        at.session_state["cmpfilter_participants"] = ["nobody"]
        at.run(timeout=90)
        assert not at.exception, at.exception
        assert _trial_ids(at) == before
        # `at.session_state` has no `.get` — membership first (conftest note).
        main_filters = (
            at.session_state["_trial_filters"]
            if "_trial_filters" in at.session_state
            else TrialFilters()
        )
        assert main_filters.select_params()[0] is None


def test_raw_gaze_switch_left_on_can_be_turned_off_on_a_trial_without_samples():
    """The Raw gaze switch is one setting for every trial, so it can arrive on
    at a trial with no samples of its own. It stays live there while the
    dataset has samples elsewhere, so the warning above the plot can be
    dismissed by switching it off."""
    from scanpath_studio.dataio.data import normalize
    from scanpath_studio.dataio.synthetic import (
        make_synthetic_fixations,
        make_synthetic_words,
    )

    words, fixations = make_synthetic_words(), make_synthetic_fixations()
    trial = fixations["trial_id"].iloc[0]
    # Only the second reader has samples.
    samples = pd.DataFrame(
        {
            "participant_id": ["reader2"] * 3,
            "trial_id": [trial] * 3,
            "timestamp_ms": [0.0, 1.0, 2.0],
            "x": [100.0, 110.0, 120.0],
            "y": [100.0, 100.0, 100.0],
        }
    )
    at = AppTest.from_file(APP_SCRIPT)
    at.session_state["_datasets"] = {
        "Two readers": {
            "words": pd.concat(
                [words, words.assign(participant_id="reader2")], ignore_index=True
            ),
            "fixations": pd.concat(
                [fixations, fixations.assign(participant_id="reader2")],
                ignore_index=True,
            ),
            "raw_gaze": normalize(
                TableKind.RAW_GAZE, samples, infer_raw_gaze_schema(samples)
            ).frame,
            "filter_fields": [],
            "composite_trial_columns": [],
        }
    }
    at.session_state["data_source_choice"] = "Two readers"
    at.run(timeout=60)
    at.session_state["single_participant_id"] = "synthetic"
    at.session_state["global_show_raw_gaze"] = True
    at.toggle(key=editor_key(at, "single_animate")).set_value(True).run(timeout=60)
    _clean(at, "with Raw gaze on, animating:")
    assert not at.toggle(key=editor_key(at, "global_show_raw_gaze")).disabled
    assert any("No raw-gaze samples" in w.value for w in at.warning)

    at.toggle(key=editor_key(at, "single_animate")).set_value(False).run(timeout=60)
    _clean(at, "with Raw gaze on:")
    switch = at.toggle(key=editor_key(at, "global_show_raw_gaze"))
    assert switch.value is True
    assert not switch.disabled
    assert any("No raw-gaze samples" in w.value for w in at.warning)

    switch.set_value(False).run(timeout=60)
    _clean(at, "after switching Raw gaze off:")
    switch = at.toggle(key=editor_key(at, "global_show_raw_gaze"))
    assert switch.value is False
    # Still live: the other reader's samples can be switched on from here.
    assert not switch.disabled
    assert not any("No raw-gaze samples" in w.value for w in at.warning)

    # Axes other than x/y gate on this trial's samples, and it has none.
    at.session_state["global_x_field"] = "@elapsed_seconds"
    switch.set_value(True).run(timeout=60)
    _clean(at, "with Raw gaze on, on time axes:")
    switch = at.toggle(key=editor_key(at, "global_show_raw_gaze"))
    assert switch.value is True
    assert not switch.disabled


def test_raw_gaze_switch_greys_in_a_dataset_without_samples():
    """No trial has samples, so the switch greys and nothing nags above the
    plot, even when it arrives on from another dataset or a link."""
    at = AppTest.from_file(APP_SCRIPT)
    at.session_state["data_source_choice"] = SYNTHETIC_SOURCE
    at.run(timeout=60)
    at.session_state["global_show_raw_gaze"] = True
    at.toggle(key=editor_key(at, "single_animate")).set_value(False).run(timeout=60)
    _clean(at, "with Raw gaze on:")
    switch = at.toggle(key=editor_key(at, "global_show_raw_gaze"))
    assert switch.disabled
    assert switch.help == "No raw gaze samples in the trials shown."
    assert not any("No raw-gaze samples" in w.value for w in at.warning)
