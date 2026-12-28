"""One trial pool for every surface: each trial any table has.

When a dataset's Words and Fixations tables cover different trials, every
surface — the app's picker, `api.list_trials`, `plot_scanpath` — holds the
**union** of them, not one table's trials or the intersection (which can be
empty). A trial is listed when any table has it, once however many have it,
and a table that lacks it draws as an empty layer. A stimulus-level Words table adds no
phantom readings: its rows only count once they have been broadcast onto a
real reading.
"""

from __future__ import annotations

import io
import zipfile

import pandas as pd
import pytest

from scanpath_studio import api, cli
from scanpath_studio.dataio.data import names_readings, trial_pool
from scanpath_studio.dataio.data_fields import TableKind
from scanpath_studio.figures.export import ExportOptions, ExportRequest, bulk_export
from scanpath_studio.ui.trial_picker import build_combo_options_for, combo_source
from tests.conftest import APP_SCRIPT, editor_key, picked_trial_id, picker_trial_id

WORD_SCHEMA = {
    "participant": "participant_id",
    "trial": "trial_id",
    "text_id": None,
    "word_id": "word_id",
    "text": "text",
    "line": None,
    "x": "x",
    "y": "y",
    "width": "width",
    "height": "height",
}
FIX_SCHEMA = {
    "participant": "participant_id",
    "trial": "trial_id",
    "text_id": None,
    "x": "x",
    "y": "y",
    "duration": "duration_ms",
    "timestamp": None,
    "fixation_id": None,
    "word_id": None,
}
EVERY = [("p", "both"), ("p", "fix_only"), ("p", "words_only")]


def _raw() -> tuple[pd.DataFrame, pd.DataFrame]:
    """A trial only the words have, one only the fixations have, and one both have."""
    words = pd.DataFrame(
        {
            "participant_id": ["p", "p"],
            "trial_id": ["words_only", "both"],
            "word_id": [1, 1],
            "text": ["hello", "hello"],
            "x": [0, 0],
            "y": [0, 0],
            "width": [80, 80],
            "height": [20, 20],
        }
    )
    fixations = pd.DataFrame(
        {
            "participant_id": ["p", "p", "p", "p"],
            "trial_id": ["fix_only", "fix_only", "both", "both"],
            "x": [5, 50, 5, 50],
            "y": [5, 5, 5, 5],
            "duration_ms": [100, 200, 100, 200],
        }
    )
    return words, fixations


@pytest.fixture(scope="module")
def mixed() -> tuple[pd.DataFrame, pd.DataFrame]:
    words, fixations = _raw()
    return api.load_scanpath_data(
        words,
        fixations,
        word_schema=WORD_SCHEMA,
        fixation_schema=FIX_SCHEMA,
        names="canonical",
    )


def _listed(frame: pd.DataFrame) -> list[tuple[str, str]]:
    return sorted(
        (str(p), str(t)) for p, t in zip(frame["participant_id"], frame["trial_id"])
    )


class TestEverySurfaceListsTheSameTrials:
    def test_the_api(self, mixed):
        assert _listed(api.list_trials(*mixed)) == EVERY

    def test_the_app_picker(self, mixed):
        words, fixations = mixed
        combos, _, _ = build_combo_options_for(combo_source(fixations, words))
        assert _listed(combos) == EVERY

    def test_the_cli(self, mixed, tmp_path, capsys):
        words, fixations = _raw()
        words.to_csv(tmp_path / "words.csv", index=False)
        fixations.to_csv(tmp_path / "fixations.csv", index=False)
        cli.main(
            [
                "render",
                "--words",
                str(tmp_path / "words.csv"),
                "--fixations",
                str(tmp_path / "fixations.csv"),
                "--list-trials",
            ]
        )
        out = capsys.readouterr()
        assert len(out.out.splitlines()) == 1 + len(EVERY)
        assert out.err == ""
        for _, trial in EVERY:
            assert trial in out.out

    def test_the_export_bundle(self, mixed, tmp_path):
        """The app hands its pool to the bundle, which writes each trial."""
        words, fixations = mixed
        combos, _, _ = build_combo_options_for(combo_source(fixations, words))
        payload, progress = bulk_export(
            ExportRequest(
                combos,
                words,
                fixations,
                canvas_width=800,
                canvas_height=400,
                base_font_size=14,
                font_family="monospace",
                x_field="x",
                y_field="y",
                settings={"show_word_boxes": True, "show_fixations": True},
            ),
            ExportOptions(
                include_png=False,
                include_svg=False,
                include_html=True,
                include_plot_config=False,
                include_fixations=True,
            ),
        )
        assert progress.errors == []
        assert progress.finished_trials == 3
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            names = set(archive.namelist())
        for _, trial in EVERY:
            assert any(f"p__{trial}/" in name for name in names), (trial, names)


class TestEachTrialPlots:
    def test_a_trial_with_words_alone(self, mixed):
        fig = api.plot_scanpath(*mixed, "p", "words_only")
        assert [trace.name for trace in fig.data] == ["words"]

    def test_a_trial_with_fixations_alone(self, mixed):
        fig = api.plot_scanpath(*mixed, "p", "fix_only")
        names = [trace.name for trace in fig.data]
        assert "words" not in names and "saccades" in names

    def test_a_trial_both_tables_have_is_one_entry_with_both_layers(self, mixed):
        assert _listed(api.list_trials(*mixed)).count(("p", "both")) == 1
        names = [trace.name for trace in api.plot_scanpath(*mixed, "p", "both").data]
        assert "words" in names and "saccades" in names

    def test_the_replay_and_scanpath_a_need_fixations(self, mixed):
        with pytest.raises(ValueError, match="no fixations to replay"):
            api.animate_scanpath(*mixed, "p", "words_only")
        with pytest.raises(ValueError, match="scanpath A needs fixations"):
            api.compare_scanpaths(*mixed, ("p", "words_only"), ("p", "both"))

    def test_a_words_only_b_is_drawn_without_a_scanpath(self, mixed, caplog):
        """B's pool is every reading any table has, so a B with words alone is
        drawn: its word boxes, and no trace of a scanpath."""
        with caplog.at_level("WARNING", logger="scanpath_studio.api"):
            fig = api.compare_scanpaths(
                *mixed, ("p", "both"), ("p", "words_only"), layout="side_by_side"
            )
        assert "has no fixations" in caplog.text
        # B's panel holds its word box and nothing else; A's has its scanpath.
        assert [t.name for t in fig.data if t.xaxis == "x2"] == ["words"]
        assert any(t.name != "words" for t in fig.data if t.xaxis == "x")

    def test_a_replay_with_a_words_only_b_replays_a_with_a_warning(self, mixed):
        with pytest.warns(UserWarning, match="only scanpath A is replayed"):
            fig = api.animate_scanpath(
                *mixed, "p", "both", trial_b=("p", "words_only"), estimate_onsets=True
            )
        assert fig.frames


class TestStimulusLevelWords:
    """A words table with no participant names texts, not readings."""

    @staticmethod
    def _stimulus_words() -> pd.DataFrame:
        words, _ = _raw()
        return words.drop(columns="participant_id").assign(trial_id=["A", "B"])

    def test_it_adds_no_reading_beside_fixations(self):
        fixations = pd.DataFrame(
            {
                "participant_id": ["r1", "r2"],
                "trial_id": ["A", "A"],
                "x": [5, 5],
                "y": [5, 5],
                "duration_ms": [100, 100],
            }
        )
        # Text B, which nobody read, is not a reading of anyone's.
        words, fixations = api.load_scanpath_data(
            self._stimulus_words(),
            fixations,
            word_schema={**WORD_SCHEMA, "participant": None},
            fixation_schema=FIX_SCHEMA,
            names="canonical",
        )
        assert _listed(api.list_trials(words, fixations)) == [("r1", "A"), ("r2", "A")]
        combos, _, _ = build_combo_options_for(combo_source(fixations, words))
        assert _listed(combos) == [("r1", "A"), ("r2", "A")]

    def test_before_the_broadcast_it_names_no_reading(self):
        from scanpath_studio.dataio.data import normalize

        words = normalize(
            TableKind.WORDS,
            self._stimulus_words(),
            {**WORD_SCHEMA, "participant": None},
        ).frame
        assert not names_readings(words)
        gaze = pd.DataFrame({"participant_id": ["r1"], "trial_id": ["A"]})
        assert combo_source(pd.DataFrame(), words, gaze) is gaze
        assert combo_source(pd.DataFrame(), words).empty
        fixations = pd.DataFrame({"participant_id": ["r1"], "trial_id": ["A"]})
        assert _listed(trial_pool(fixations, words)) == [("r1", "A")]

    def test_alone_it_is_one_reader_per_text(self):
        words, fixations = api.load_scanpath_data(
            self._stimulus_words(),
            None,
            word_schema={**WORD_SCHEMA, "participant": None},
            names="canonical",
        )
        assert len(api.list_trials(words, fixations)) == 2


@pytest.mark.timeout(240)
def test_the_app_offers_and_draws_both_trials(mixed):
    from streamlit.testing.v1 import AppTest

    words, fixations = mixed
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.session_state["_datasets"] = {
        "Mixed": {
            "words": words,
            "fixations": fixations,
            "raw_gaze": pd.DataFrame(),
            "filter_fields": [],
            "composite_trial_columns": [],
        }
    }
    at.session_state["data_source_choice"] = "Mixed"
    at.run()
    assert not at.exception, at.exception
    picker = at.selectbox(key=editor_key(at, "single_trial_id"))
    by_id = {picker_trial_id(option): option for option in picker.options}
    assert set(by_id) == {"both", "fix_only", "words_only"}
    for trial in ("words_only", "fix_only"):
        at.selectbox(key=editor_key(at, "single_trial_id")).set_value(
            by_id[trial]
        ).run()
        assert not at.exception, at.exception
        assert not at.error, [e.value for e in at.error]
        assert (
            picked_trial_id(at.selectbox(key=editor_key(at, "single_trial_id")).value)
            == trial
        )


def test_late_text_ids_follow_their_readings():
    rows = pd.DataFrame(
        dict(
            participant_id=["p"] * 3,
            trial_id=["a", "b", "a"],
            text_id=[None, "second", "first"],
            TRIAL_INDEX=[1, 2, 3],
        )
    )
    combos, _, _ = build_combo_options_for(rows)
    assert list(combos.trial_id) == ["a", "b"]
    assert list(combos.text_id) == ["first", "second"]
