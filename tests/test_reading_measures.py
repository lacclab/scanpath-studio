"""Corpus Analysis shows the reading measures a dataset brings.

The page computes no FFD, TFD, … of its own. Each measure is an optional field
of the Words table, mapped on ➕ Add dataset and ✏️ Edit dataset (two lines under
the word box), auto-detected from EyeLink's interest-area report names. With
none mapped the page says so and greys its sections.
"""

from __future__ import annotations

import pandas as pd
import pytest

from scanpath_studio.dataio import data
from scanpath_studio.dataio.data import (
    READING_MEASURE_KEYS,
    normalize,
    propose_word_schema,
)
from scanpath_studio.dataio.data_fields import BROUGHT_MEASURES, TOTAL_SKIP, TableKind
from scanpath_studio.ui import uploads
from tests.conftest import editor_key, pin_view, rendered_keys


def _ia() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "participant_id": ["p1", "p1"],
            "trial_id": ["t1", "t1"],
            "IA_ID": [1, 2],
            "IA_LABEL": ["a", "b"],
            "IA_LEFT": [0, 10],
            "IA_RIGHT": [10, 20],
            "IA_TOP": [0, 0],
            "IA_BOTTOM": [10, 10],
            "IA_DWELL_TIME": [250, 0],
            "IA_FIRST_FIXATION_DURATION": [200, None],
            "IA_SKIP": [0, 1],
        }
    )


class TestTheMapping:
    def test_eyelink_names_are_auto_detected(self):
        schema = propose_word_schema(_ia())
        assert schema["measure_tfd"] == "IA_DWELL_TIME"
        assert schema["measure_ffd"] == "IA_FIRST_FIXATION_DURATION"
        assert schema["measure_skip"] == "IA_SKIP"
        assert schema["measure_rpd"] is None

    def test_the_bundled_eyelink_report_maps_its_measures(self):
        words, _ = data.load_sample_data()
        schema = propose_word_schema(words)
        mapped = {key for key in READING_MEASURE_KEYS if schema[key]}
        assert {"measure_tfd", "measure_ffd", "measure_fprt", "measure_rpd"} <= mapped

    def test_a_mapped_measure_lands_under_its_canonical_column(self):
        raw = _ia().rename(columns={"IA_DWELL_TIME": "dwell"})
        schema = {**propose_word_schema(raw), "measure_tfd": "dwell"}
        out = normalize(TableKind.WORDS, raw, schema).frame
        assert out["total_fixation_duration_ms"].tolist() == [250, 0]
        assert out["first_pass_skip_flag"].tolist() == [False, True]

    def test_a_cleared_measure_is_absent_even_where_the_report_has_it(self):
        schema = {**propose_word_schema(_ia()), "measure_tfd": None}
        out = normalize(TableKind.WORDS, _ia(), schema).frame
        assert "total_fixation_duration_ms" not in out.columns
        assert "first_fixation_duration_ms" in out.columns

    def test_a_schema_from_before_keeps_the_passthrough(self):
        schema = {
            k: v
            for k, v in propose_word_schema(_ia()).items()
            if k not in READING_MEASURE_KEYS
        }
        out = normalize(TableKind.WORDS, _ia(), schema).frame
        assert "total_fixation_duration_ms" in out.columns

    def test_every_measure_is_a_corpus_measure(self):
        from scanpath_studio.analysis.aggregation import MEASURES

        columns = {m.column for m in MEASURES.values() if m.per_word}
        assert {m.column for m in BROUGHT_MEASURES} | {TOTAL_SKIP} == columns

    def test_the_editor_seeds_stored_measures(self):
        from scanpath_studio.ui.dataset_editor import (
            _WORD_REMAP_CANON,
            _remap_proposed,
        )

        frame = pd.DataFrame(
            columns=["participant_id", "trial_id", "total_fixation_duration_ms"]
        )
        # An older schema names no measure key; the column is still what the
        # dataset brought.
        proposed = _remap_proposed(
            {"trial": "trial_id"}, frame.columns, _WORD_REMAP_CANON
        )
        assert proposed["measure_tfd"] == "total_fixation_duration_ms"
        assert proposed["measure_ffd"] is None


def _normalized(
    raw: pd.DataFrame, *, edit: bool = False, **changes: str | None
) -> pd.DataFrame:
    schema = {**propose_word_schema(raw), **changes}
    return normalize(
        TableKind.WORDS, raw, schema, keep_columns=set(raw), renormalizing=edit
    ).frame


class TestTotalSkip:
    """`total_skip_flag`: the words never fixated, by the measures a dataset
    brought."""

    def test_the_fixation_count_decides(self):
        # The count wins over a total that says otherwise.
        out = _normalized(_ia().assign(IA_FIXATION_COUNT=[0, 1]))
        assert out[TOTAL_SKIP].tolist() == [True, False]

    def test_the_total_duration_fills_a_missing_count(self):
        assert _normalized(_ia())[TOTAL_SKIP].tolist() == [False, True]
        out = _normalized(_ia().assign(IA_FIXATION_COUNT=[None, 0]))
        assert out[TOTAL_SKIP].tolist() == [False, True]

    def test_a_word_neither_measures_is_missing(self):
        out = _normalized(_ia().assign(IA_DWELL_TIME=[250, None]))
        assert out[TOTAL_SKIP].tolist() == [False, pd.NA]

    def test_first_pass_skips_alone_do_not_give_it(self):
        out = _normalized(_ia().drop(columns="IA_DWELL_TIME"))
        assert "first_pass_skip_flag" in out
        assert TOTAL_SKIP not in out

    def test_it_is_offered_to_highlight_words(self):
        from scanpath_studio.ui.controls import highlight_column_options

        assert TOTAL_SKIP in highlight_column_options(_normalized(_ia()))

    def test_clearing_its_measure_removes_it_on_an_edit(self):
        stored = _normalized(_ia())
        edited = _normalized(stored, edit=True, measure_tfd=None)
        assert TOTAL_SKIP not in edited

    def test_an_edit_reads_it_from_the_new_measure(self):
        stored = _normalized(_ia().assign(count=[0, 1]))
        edited = _normalized(stored, edit=True, measure_nfix="count")
        assert edited[TOTAL_SKIP].tolist() == [True, False]

    def test_a_dataset_s_own_column_stays_when_nothing_derives_it(self):
        raw = _ia().drop(columns="IA_DWELL_TIME").assign(**{TOTAL_SKIP: [1, 0]})
        read = normalize(
            TableKind.WORDS, raw, propose_word_schema(raw), keep_columns=set(raw)
        )
        assert read.frame[TOTAL_SKIP].tolist() == [True, False]
        assert read.names.label(TOTAL_SKIP) == TOTAL_SKIP
        edited = _normalized(read.frame, edit=True)
        assert edited[TOTAL_SKIP].tolist() == [True, False]

    def test_importing_keeps_it_beside_an_unmapped_measure(self):
        raw = (
            _ia()
            .drop(columns="IA_DWELL_TIME")
            .assign(total_fixation_duration_ms=[250, 0], **{TOTAL_SKIP: [1, 0]})
        )
        out = _normalized(raw, measure_tfd=None)
        assert out[TOTAL_SKIP].tolist() == [True, False]

    def test_a_dataset_saved_without_it_gets_it_on_restore(self, tmp_path):
        from scanpath_studio.dataio.persistence import restore_state, save_state

        stored = _normalized(_ia()).drop(columns=TOTAL_SKIP)
        entry = {"words": stored, "fixations": pd.DataFrame(), "schemas": {}}
        assert save_state({"_datasets": {"study": entry}}, tmp_path)
        session: dict = {}
        restore_state(session, tmp_path)
        restored = session["_datasets"]["study"]
        assert restored["words"][TOTAL_SKIP].tolist() == [False, True]
        # A link made before the restore still names this dataset's data.
        share = data.share_dataset_fingerprint
        assert share(restored) == share(entry)

    def test_a_dataset_s_own_column_counts_in_a_link_s_digest(self):
        raw = _ia().drop(columns="IA_DWELL_TIME")
        digests = {
            data.share_dataset_fingerprint(
                {"words": _normalized(raw.assign(**{TOTAL_SKIP: own}))}
            )
            for own in ([1, 0], [0, 1])
        }
        assert len(digests) == 2

    def test_the_figure_marks_only_the_words_never_fixated(self):
        from scanpath_studio import api

        words, fixations = api.load_sample_data()[:2]
        trial = api.list_trials(fixations).iloc[0]
        reading = {
            "participant_id": trial["participant_id"],
            "unique_trial_id": trial["unique_trial_id"],
            "part": "Paragraph",
        }
        marked_color, plain_color = "#d55e00", "#000000"
        fig = api.plot_scanpath(
            words,
            fixations,
            participant=reading["participant_id"],
            trial=reading["unique_trial_id"],
            screen="Paragraph",
            highlight_column=TOTAL_SKIP,
            highlight_style="Mark text",
            highlight_text_color=marked_color,
            text_color=plain_color,
        )

        def of_reading(table):
            keep = pd.Series(True, index=table.index)
            for column, value in reading.items():
                keep &= table[column] == value
            return table[keep]

        labels = next(trace for trace in fig.data if trace.name == "words")
        shown = of_reading(words)
        assert list(labels.text) == shown["IA_LABEL"].tolist()
        counts = shown["IA_FIXATION_COUNT"].tolist()
        assert 0 in counts
        assert any(counts)
        assert [color.lower() for color in labels.textfont.color] == [
            marked_color if count == 0 else plain_color for count in counts
        ]
        notes = [a.text for a in fig.layout.annotations if "Highlighted" in a.text]
        assert len(notes) == 1
        assert "total_skip_flag (never fixated)" in notes[0]


streamlit_testing = pytest.importorskip("streamlit.testing.v1")


@pytest.mark.timeout(240)
class TestThePages:
    def test_the_add_screen_shows_the_measures_on_two_lines(self, monkeypatch):
        from scanpath_studio.ui import app
        from tests.conftest import APP_SCRIPT

        words, fixations = app.load_sample_data()
        frames = {"col_map_words": words, "col_map_fix": fixations}
        monkeypatch.setattr(
            uploads,
            "read_uploaded_frame",
            lambda **kw: frames.get(kw["state_prefix"], pd.DataFrame()),
        )
        at = streamlit_testing.AppTest.from_file(APP_SCRIPT)
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        at.run(timeout=90)
        assert not at.exception, at.exception
        keys = rendered_keys(at, at.selectbox)
        assert {f"col_map_words_{key}" for key in READING_MEASURE_KEYS} <= keys
        assert at.session_state["col_map_words_measure_tfd"] == "IA_DWELL_TIME"

    def test_no_word_measures_still_shows_fixation_charts(self):
        from tests.test_apptest import _make_apptest

        at = _make_apptest(synthetic=True)
        pin_view(at, "Corpus Analysis")
        at.run(timeout=60)
        assert not at.exception, at.exception
        assert any("No reading measures" in i.value for i in at.info)
        assert "ptext_measure" not in rendered_keys(at, at.selectbox)
        assert at.get("plotly_chart")
        # A built-in source has no ✏️ Edit dataset to send you to.
        assert "corpus_map_measures" not in {b.key for b in at.button}
        assert any("built in" in i.value for i in at.info)

    def test_the_demo_shows_only_what_it_uploaded(self):
        from tests.test_apptest import _make_apptest

        at = _make_apptest()
        pin_view(at, "Corpus Analysis")
        at.run(timeout=90)
        assert not at.exception, at.exception
        picker = at.selectbox(key=editor_key(at, "corpus_measure"))
        # The demo's report has no single-fixation or landing measures, and
        # the page does not derive them.
        labels = " ".join(picker.options)
        assert "Total fixation duration" in labels
        assert "Single-fixation" not in labels and "landing" not in labels.lower()


class TestTheKeepPicker:
    """A measure mapped on the *Reading measures* lines is not also offered —
    or pre-kept — as an extra field under its canonical name."""

    def test_a_mapped_measure_is_not_an_extra_field(self):
        words, _ = data.load_sample_data()
        schema = propose_word_schema(words)
        cats = data.categorize_columns(words, schema, data.WORD_OPTIONAL_FIELDS)
        offered = {d["source"] for d in cats["detected_optional"]}
        assert "IA_DWELL_TIME" not in offered
        assert "IA_FIRST_FIXATION_DURATION" not in offered

    def test_a_source_listed_twice_is_offered_once(self):
        raw = pd.DataFrame(
            columns=["IA_SECOND_RUN_DWELL_TIME", "IA_REGRESSION_IN_COUNT"]
        )
        cats = data.categorize_columns(raw, {}, data.WORD_OPTIONAL_FIELDS)
        sources = [d["source"] for d in cats["detected_optional"]]
        assert sorted(sources) == sorted(set(sources))

    def test_leftover_measures_are_not_kept_by_default(self, monkeypatch):
        from scanpath_studio.ui import app
        from tests.conftest import APP_SCRIPT

        words, fixations = app.load_sample_data()
        frames = {"col_map_words": words, "col_map_fix": fixations}
        monkeypatch.setattr(
            uploads,
            "read_uploaded_frame",
            lambda **kw: frames.get(kw["state_prefix"], pd.DataFrame()),
        )
        at = streamlit_testing.AppTest.from_file(APP_SCRIPT)
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        at.run(timeout=90)
        assert not at.exception, at.exception
        kept = set(at.session_state["wizard_keep_col_map_words"])
        assert not kept & {
            "IA_DWELL_TIME",
            "IA_LAST_RUN_DWELL_TIME",
            "TRIAL_DWELL_TIME",
        }
        # A linguistic feature the Corpus page uses is still pre-kept.
        if "word_length" in words.columns:
            assert "word_length" in kept


class TestProposalsFindMeasuresAndConditions:
    """Measures and conditions a schema proposal must still find."""

    def test_a_table_the_app_wrote_keeps_its_measures(self):
        # A normalized frame (an exported words.csv) carries the canonical
        # names; proposing on it must find them, not propose them empty.
        words, _ = data.load_sample_data()
        once = normalize(TableKind.WORDS, words, propose_word_schema(words)).frame
        again = normalize(TableKind.WORDS, once, propose_word_schema(once)).frame
        for column in (
            "total_fixation_duration_ms",
            "first_fixation_duration_ms",
            "first_pass_gaze_duration_ms",
            "regression_path_duration_ms",
        ):
            assert column in again.columns, column

    def test_a_trial_id_component_is_still_a_trial_condition(self):
        raw = pd.DataFrame(
            columns=["participant_id", "unique_paragraph_id", "repeated_reading_trial"]
        )
        schema = {
            "trial": ["participant_id", "unique_paragraph_id", "repeated_reading_trial"]
        }
        cats = data.categorize_columns(raw, schema, data.WORD_OPTIONAL_FIELDS)
        assert "repeated_reading_trial" in {
            d["source"] for d in cats["detected_optional"]
        }


class TestSkippedWordsAreLeftOut:
    """The never-fixated rule on the imported path: an IA report's 0 ms FFD /
    FPRT / RPD / single-fixation duration on a word nobody fixated is blank,
    not a 0 ms fixation; its total fixation duration stays 0."""

    def _report(self, **extra) -> pd.DataFrame:
        frame = _ia()
        frame["IA_FIRST_FIXATION_DURATION"] = [200, 0]
        frame["IA_FIRST_RUN_DWELL_TIME"] = [250, 0]
        frame["IA_REGRESSION_PATH_DURATION"] = [300, 0]
        frame["IA_SINGLE_FIXATION_DURATION"] = [0, 0]
        for column, values in extra.items():
            frame[column] = values
        return frame

    def test_a_zero_fixation_count_blanks_the_durations(self):
        raw = self._report(IA_FIXATION_COUNT=[2, 0])
        out = normalize(TableKind.WORDS, raw, propose_word_schema(raw)).frame
        for column in data.UNFIXATED_BLANK_MEASURES:
            assert pd.isna(out[column].iloc[1]), column
        assert out["first_fixation_duration_ms"].iloc[0] == 200
        # Two fixations, so no single-fixation duration: the imported 0 stays.
        assert out["single_fixation_duration_ms"].iloc[0] == 0
        assert out["total_fixation_duration_ms"].tolist() == [250, 0]

    def test_without_a_count_a_zero_total_says_never_fixated(self):
        raw = self._report()
        out = normalize(TableKind.WORDS, raw, propose_word_schema(raw)).frame
        assert "n_fixations" not in out.columns
        assert out["first_fixation_duration_ms"].iloc[0] == 200
        assert pd.isna(out["first_fixation_duration_ms"].iloc[1])
        assert pd.isna(out["regression_path_duration_ms"].iloc[1])
        assert out["total_fixation_duration_ms"].tolist() == [250, 0]

    def test_the_demo_mean_ffd_covers_fixated_words_only(self):
        from scanpath_studio import api

        words = api.load_sample_data(names="canonical").words
        raw_words, _ = data.read_sample_tables()
        fixated = raw_words["IA_FIXATION_COUNT"].gt(0)
        ffd = words["first_fixation_duration_ms"]
        assert not ffd.eq(0).any()
        assert ffd.count() == fixated.sum()
        assert ffd.mean() == pytest.approx(
            raw_words.loc[fixated, "IA_FIRST_FIXATION_DURATION"].astype(float).mean()
        )
        # TFD keeps the skipped words at 0 ms.
        assert words["total_fixation_duration_ms"].eq(0).sum() == (~fixated).sum()


def test_an_imported_blank_second_pass_is_zero_where_the_count_is_known():
    """Second pass is "fewer than two runs ⇒ 0" on the imported path too."""
    import pandas as pd

    from scanpath_studio.dataio.data import _blank_unfixated_measures

    df = pd.DataFrame(
        {
            "n_fixations": [0, 1, 3, None],
            "second_pass_duration_ms": [None, None, 180.0, None],
        }
    )
    _blank_unfixated_measures(df)
    assert df["second_pass_duration_ms"].tolist()[:3] == [0.0, 0.0, 180.0]
    assert pd.isna(df["second_pass_duration_ms"].iloc[3])
