"""The example study: generated readings by fictional readers.

The shipped files hold the columns and the rows the app relies on, and the
measures its Words table brings are the ones the app computes from its
fixations; the API, the CLI and the app's link all open it. The tests check
the files rather than regenerate them: the generator's random draws are
NumPy's, which NumPy does not promise to keep across versions, so the full
regeneration is the maintainer's command (`example_study`'s docstring).
"""

from __future__ import annotations

import json
import zipfile

import numpy as np
import pandas as pd
import pytest

import scanpath_studio as sps
from scanpath_studio import api, cli
from scanpath_studio.analysis.aggregation import MEASURES
from scanpath_studio.analysis.analysis_recipe import (
    analysis_choices,
    build_analysis_recipe,
)
from scanpath_studio.dataio import example_study, persistence
from scanpath_studio.shared.constants import EXAMPLE_CHOICE, EXAMPLE_NAME

PASSAGE, QUESTION = example_study.PASSAGE, example_study.QUESTION


@pytest.fixture(scope="module")
def shipped() -> example_study.ExampleTables:
    return example_study.read_tables()


def _reading(frame: pd.DataFrame, participant: str, trial: str, screen: str):
    return frame[
        (frame["participant_id"] == participant)
        & (frame["trial_id"] == trial)
        & (frame["screen_id"] == screen)
    ]


#: The columns each shipped table holds, in order, and what kind of values
#: each column holds.
_DESIGN = {
    "participant_id": "string",
    "trial_id": "string",
    "text_id": "string",
    "trial_index": "integer",
    "reader_group": "string",
    "condition": "string",
    "text_title": "string",
    "text_language": "string",
    "is_correct": "bool",
    "screen_id": "string",
    "screen_index": "integer",
}
_MEASURES = {
    "total_fixation_duration_ms": "float",
    "first_fixation_ms": "float",
    "first_pass_gaze_duration_ms": "float",
    "regression_path_duration_ms": "float",
    "second_pass_duration_ms": "float",
    "single_fixation_duration_ms": "float",
    "n_fixations": "integer",
    "skip_flag": "integer",
    "regression_in_flag": "integer",
    "regression_out_flag": "integer",
    "number_of_regressions_in": "float",
    "initial_landing_position": "float",
    "initial_landing_distance": "float",
}
_SCHEMA = {
    "words": {
        **_DESIGN,
        "word_id": "integer",
        "text": "string",
        "line_idx": "integer",
        "x": "float",
        "y": "float",
        "width": "float",
        "height": "float",
        "right_to_left": "bool",
        "stimulus_font_px": "float",
        "stimulus_font_family": "string",
        **_MEASURES,
    },
    "fixations": {
        **_DESIGN,
        "fixation_id": "integer",
        "timestamp_ms": "integer",
        "duration_ms": "integer",
        "x": "float",
        "y": "float",
        "eye": "string",
    },
    "raw_gaze": {
        "participant_id": "string",
        "trial_id": "string",
        "screen_id": "string",
        "screen_index": "integer",
        "timestamp_ms": "integer",
        "x": "float",
        "y": "float",
        "pupil_area": "float",
        "eye": "string",
    },
}
_KINDS = {
    "string": pd.api.types.is_string_dtype,
    "integer": pd.api.types.is_integer_dtype,
    "float": pd.api.types.is_float_dtype,
    "bool": pd.api.types.is_bool_dtype,
}
#: Words laid out from the texts alone, without a random draw.
_LAYOUT = ["participant_id", "trial_id", "screen_id", "word_id", "text", "x", "y"]


def _kinds(frame: pd.DataFrame) -> dict[str, str]:
    return {
        column: next(
            (kind for kind, test in _KINDS.items() if test(frame[column])), "other"
        )
        for column in frame.columns
    }


class TestTheFiles:
    @pytest.mark.parametrize("table", example_study.TABLES)
    def test_each_file_holds_its_columns(self, shipped, table):
        frame = getattr(shipped, table)
        assert list(frame.columns) == list(_SCHEMA[table])
        assert _kinds(frame) == _SCHEMA[table]

    def test_the_row_counts(self, shipped):
        assert (len(shipped.words), len(shipped.fixations), len(shipped.raw_gaze)) == (
            1434,
            1247,
            152_314,
        )
        for frame in shipped:
            readings = frame.drop_duplicates(
                ["participant_id", "trial_id", "screen_id"]
            )
            assert len(readings) == 48
            assert frame["participant_id"].nunique() == 6

    def test_its_measures_are_the_apps_own_on_its_fixations(self, shipped):
        """Every measure the Words table brings is what
        `compute_per_word_measures` gives on the shipped fixations."""
        from scanpath_studio.analysis.measures import compute_per_word_measures

        keys = ["participant_id", "trial_id", "screen_id", "word_id"]
        layout = shipped.words.drop(columns=list(_MEASURES))
        canonical = api.load_scanpath_data(layout, shipped.fixations, names="canonical")
        measured = compute_per_word_measures(canonical.fixations, canonical.words)
        computed = (
            measured[keys + list(_MEASURES)]
            .astype({"word_id": "int64"})
            .sort_values(keys, ignore_index=True)
        )
        expected = shipped.words[keys + list(_MEASURES)].sort_values(
            keys, ignore_index=True
        )
        assert expected["total_fixation_duration_ms"].gt(0).any()
        pd.testing.assert_frame_equal(computed, expected, check_dtype=False)

    def test_the_generator_still_writes_these_tables(self, shipped):
        """The generator gives the shipped columns and the same word layout;
        its draws, and so the fixations, are NumPy's to change."""
        generated = example_study.generate()
        for table, frame in zip(example_study.TABLES, generated, strict=True):
            assert _kinds(frame) == _SCHEMA[table], table
        pd.testing.assert_frame_equal(
            generated.words[_LAYOUT], shipped.words[_LAYOUT], check_dtype=False
        )

    def test_the_files_stay_small(self):
        sizes = [
            (example_study.EXAMPLE_DIR / f"{name}.parquet").stat().st_size
            for name in example_study.TABLES
        ]
        assert sum(sizes) < 1_000_000


class TestTheDesign:
    def test_six_readers_in_two_groups(self, shipped):
        groups = shipped.words.groupby("participant_id")["reader_group"].agg(set)
        assert groups.to_dict() == {
            "p01": {"L1"},
            "p02": {"L1"},
            "p03": {"L1"},
            "p04": {"L2"},
            "p05": {"L2"},
            "p06": {"L2"},
        }

    def test_four_texts_and_the_hebrew_one_reads_right_to_left(self, shipped):
        words = shipped.words
        languages = words.groupby("text_id")["text_language"].agg(set).to_dict()
        assert languages == {
            "ferry": {"English"},
            "bees": {"English"},
            "maps": {"English"},
            "fisherman": {"Hebrew"},
        }
        assert words["right_to_left"].eq(words["text_language"].eq("Hebrew")).all()
        hebrew = _reading(words, "p04", "fisherman", PASSAGE)
        first_line = hebrew[hebrew["line_idx"] == hebrew["line_idx"].min()]
        # Right to left: each word's box lies left of the one before it.
        assert first_line["x"].is_monotonic_decreasing

    def test_each_reader_reads_each_text_once_in_balanced_conditions(self, shipped):
        trials = shipped.words.drop_duplicates(["participant_id", "trial_id"])
        assert len(trials) == 24
        assert set(trials["condition"]) == {"Reading", "Skimming"}
        assert trials.groupby(["reader_group", "condition"]).size().eq(6).all()
        assert trials.groupby(["text_id", "condition"]).size().eq(3).all()
        assert (
            trials.groupby("participant_id")["trial_index"]
            .agg(sorted)
            .map([1, 2, 3, 4].__eq__)
            .all()
        )

    def test_every_trial_is_a_passage_then_a_question(self, shipped):
        screens = shipped.fixations.drop_duplicates(
            ["participant_id", "trial_id", "screen_id"]
        )
        order = screens.groupby(["participant_id", "trial_id"])["screen_id"].agg(tuple)
        assert all(screens == (PASSAGE, QUESTION) for screens in order)
        assert (
            shipped.words.groupby(["participant_id", "trial_id"])["screen_id"]
            .nunique()
            .eq(2)
            .all()
        )

    def test_word_boxes_fit_the_screen(self, shipped):
        words = shipped.words
        width, height = example_study.SCREEN_SIZE
        assert words["x"].min() >= 0 and (words["x"] + words["width"]).max() <= width
        assert words["y"].min() >= 0
        assert (words["y"] + words["height"]).max() <= height


class TestADesignInAnyDataset:
    """`reader_group`, `condition`, `text_title` and `text_language` are read
    from any dataset that has them, as its own file holds them."""

    def test_a_numeric_condition_stays_numeric(self):
        from scanpath_studio.dataio.synthetic import load_synthetic_data

        words, fixations = load_synthetic_data()
        design = {"condition": 2, "reader_group": 1, "text_language": 7}
        loaded = api.load_scanpath_data(
            words.assign(**design), fixations.assign(**design), names="canonical"
        )
        for frame in (loaded.words, loaded.fixations):
            for column, value in design.items():
                assert pd.api.types.is_integer_dtype(frame[column]), column
                assert frame[column].eq(value).all(), column
        assert (loaded.fixations["condition"] == 2).all()

    def test_text_stays_text(self, shipped):
        loaded = api.load_scanpath_data(
            shipped.words, shipped.fixations, names="canonical"
        )
        assert set(loaded.fixations["condition"]) == {"Reading", "Skimming"}
        assert set(loaded.words["reader_group"]) == {"L1", "L2"}


class TestTheRawGaze:
    def test_a_sample_every_2_ms(self, shipped):
        steps = (
            shipped.raw_gaze.groupby(["participant_id", "trial_id", "screen_id"])[
                "timestamp_ms"
            ]
            .diff()
            .dropna()
        )
        assert steps.eq(example_study.SAMPLE_INTERVAL_MS).all()

    def test_one_reading_blinks(self, shipped):
        samples = shipped.raw_gaze
        lost = samples[samples["x"].isna()]
        assert set(zip(lost["participant_id"], lost["trial_id"], strict=True)) == {
            example_study.BLINK_READING
        }
        assert lost["y"].isna().all() and lost["pupil_area"].isna().all()
        span = lost["timestamp_ms"].max() - lost["timestamp_ms"].min()
        assert example_study.BLINK_MS <= span <= 200
        assert len(lost) == span / 2 + 1  # one gap, no sample inside it kept

    def test_one_reading_drifts_down_the_screen(self, shipped):
        """Fixations sit on their lines, except in the drifting reading, whose
        last ones sit well below where its first ones did."""
        shift = {}
        passages = shipped.fixations[shipped.fixations["screen_id"] == PASSAGE]
        for (participant, trial), fixations in passages.groupby(
            ["participant_id", "trial_id"]
        ):
            words = _reading(shipped.words, participant, trial, PASSAGE)
            centres = np.sort((words["y"] + words["height"] / 2).unique())
            y = fixations["y"].to_numpy()
            nearest = np.abs(y[:, None] - centres[None, :]).argmin(axis=1)
            offset = y - centres[nearest]
            shift[participant, trial] = offset[-5:].mean() - offset[:5].mean()
        drifting = shift.pop(example_study.DRIFT_READING)
        assert drifting > 15
        assert max(abs(value) for value in shift.values()) < 8


class TestTheMeasures:
    @pytest.mark.parametrize(
        ("reading", "screen", "word_id", "expected"),
        [
            # A long word, refixated on the first pass.
            (
                ("p01", "ferry"),
                PASSAGE,
                10,
                {
                    "text": "passengers",
                    "first_fixation_ms": 364.0,
                    "first_pass_gaze_duration_ms": 574.0,
                    "total_fixation_duration_ms": 574.0,
                    "n_fixations": 2,
                    "skip_flag": 0,
                    "regression_in_flag": 0,
                },
            ),
            # A short word, skipped.
            (
                ("p01", "ferry"),
                PASSAGE,
                7,
                {
                    "text": "at",
                    "total_fixation_duration_ms": 0.0,
                    "n_fixations": 0,
                    "skip_flag": 1,
                },
            ),
            # The Hebrew text's first word, which is its rightmost.
            (
                ("p04", "fisherman"),
                PASSAGE,
                1,
                {
                    "text": "בכל",
                    "first_fixation_ms": 102.0,
                    "first_pass_gaze_duration_ms": 102.0,
                    "total_fixation_duration_ms": 102.0,
                    "n_fixations": 1,
                },
            ),
            # A question word looked back at while choosing an answer.
            (
                ("p05", "maps"),
                QUESTION,
                4,
                {
                    "text": "maps",
                    "first_fixation_ms": 242.0,
                    "first_pass_gaze_duration_ms": 242.0,
                    "total_fixation_duration_ms": 490.0,
                    "n_fixations": 2,
                    "regression_in_flag": 1,
                },
            ),
        ],
    )
    def test_a_words_measures(self, shipped, reading, screen, word_id, expected):
        words = _reading(shipped.words, *reading, screen)
        (row,) = words[words["word_id"] == word_id].to_dict("records")
        assert {key: row[key] for key in expected} == expected

    def test_the_app_reads_them_as_brought_measures(self):
        from scanpath_studio.dataio.data_fields import READING_MEASURE_COLUMNS

        words = api.load_example_data(names="canonical").words
        brought = [column for column in READING_MEASURE_COLUMNS if column in words]
        assert {
            "first_fixation_ms",
            "first_pass_gaze_duration_ms",
            "total_fixation_duration_ms",
            "skip_flag",
            "regression_in_flag",
        } <= set(brought)

    def test_l2_readers_read_english_slower_and_skip_less(self, shipped):
        words = shipped.words
        english = words[
            (words["text_language"] == "English")
            & (words["screen_id"] == PASSAGE)
            & (words["condition"] == "Reading")
        ]
        by_group = english.groupby("reader_group")
        reading_time = by_group["total_fixation_duration_ms"].mean()
        skipping = by_group["skip_flag"].mean()
        assert reading_time["L2"] > 1.2 * reading_time["L1"]
        assert skipping["L1"] > skipping["L2"]

    def test_skimming_is_quicker_than_reading(self, shipped):
        fixations = shipped.fixations[shipped.fixations["screen_id"] == PASSAGE]
        duration = fixations.groupby("condition")["duration_ms"].mean()
        assert duration["Skimming"] < duration["Reading"]
        words = shipped.words[shipped.words["screen_id"] == PASSAGE]
        skipping = words.groupby("condition")["skip_flag"].mean()
        assert skipping["Skimming"] > skipping["Reading"]


class TestTheApi:
    def test_the_loaders_are_public(self):
        assert {"load_example_data", "load_example_raw_gaze"} <= set(sps.__all__)

    def test_load_example_data_carries_its_screen_and_design(self):
        words, fixations = sps.load_example_data()
        for frame in (words, fixations):
            assert frame.attrs[api.RECORDED_SCREEN_ATTR] == example_study.SCREEN_SIZE
            assert frame.attrs[api.GENERATED_ATTR] is True
        canonical = sps.load_example_data(names="canonical")
        design = {"reader_group", "condition", "text_title", "text_language"}
        assert design <= set(canonical.words.columns)
        assert design <= set(canonical.fixations.columns)

    def test_load_example_raw_gaze(self, shipped):
        samples = sps.load_example_raw_gaze(names="canonical")
        assert len(samples) == len(shipped.raw_gaze)
        assert samples.attrs[api.RECORDED_SCREEN_ATTR] == example_study.SCREEN_SIZE
        assert samples.attrs[api.GENERATED_ATTR] is True

    def test_plots_the_hebrew_reading_with_its_raw_gaze(self):
        words, fixations = sps.load_example_data()
        fig = sps.plot_scanpath(
            words,
            fixations,
            "p04",
            "fisherman",
            screen=PASSAGE,
            raw_gaze=sps.load_example_raw_gaze(),
        )
        labels = [
            str(text)
            for trace in fig.data
            for text in np.atleast_1d(getattr(trace, "text", None) or [])
        ]
        # Each right-to-left label comes wrapped in Unicode direction marks.
        assert any("הדייג" in label for label in labels)

    def test_its_figures_are_labelled_synthetic_data(self):
        """Every figure the API draws of it says that nothing in it was
        recorded, as the app's do; the bundled demo's say nothing of the kind."""
        words, fixations = sps.load_example_data()
        gaze = sps.load_example_raw_gaze()
        reading = ("p04", "fisherman")
        figures = {
            "plot": sps.plot_scanpath(words, fixations, *reading, screen=PASSAGE),
            "raw gaze alone": sps.plot_scanpath(
                None, None, *reading, screen=PASSAGE, raw_gaze=gaze
            ),
            "replay": sps.animate_scanpath(words, fixations, *reading, screen=PASSAGE),
            "comparison": sps.compare_scanpaths(
                words, fixations, reading, ("p01", "fisherman"), screen=PASSAGE
            ),
        }
        for name, fig in figures.items():
            assert "synthetic data" in fig.layout.meta["illustration_reasons"], name
        demo_words, demo_fixations = sps.load_sample_data()
        pid, tid = sps.list_trials(demo_words, demo_fixations).iloc[0]
        demo = sps.plot_scanpath(demo_words, demo_fixations, pid, tid)
        assert "synthetic data" not in (demo.layout.meta or {}).get(
            "illustration_reasons", []
        )

    def test_the_figure_code_names_the_example_loaders(self):
        def code(flavor: str) -> str:
            return sps.figure_code(
                source="example",
                participant="p01",
                trial="ferry",
                screen=PASSAGE,
                flavor=flavor,
                show_raw_gaze=True,
            )

        python, command = code("python"), code("cli")
        assert "sps.load_example_data()" in python
        assert "sps.load_example_raw_gaze()" in python
        assert "--canvas 1920x1080" in command
        assert "--example " in command and "--example-raw-gaze" in command


class TestTheCli:
    def test_list_trials(self, capsys):
        cli.main(["render", "--example", "--list-trials"])
        out = capsys.readouterr().out
        assert "fisherman" in out and "p06" in out
        assert len(out.strip().splitlines()) == 1 + 24

    def test_render_with_raw_gaze_prints_the_same_recipe(self, tmp_path, capsys):
        out = tmp_path / "ferry.html"
        cli.main(
            [
                "render",
                "--example",
                "-p",
                "p01",
                "-t",
                "ferry",
                "--screen",
                PASSAGE,
                "--example-raw-gaze",
                "--print-code",
                "both",
                "-o",
                str(out),
            ]
        )
        printed = capsys.readouterr().out
        assert out.stat().st_size > 0
        assert "words, fixations = sps.load_example_data()" in printed
        assert "raw_gaze = sps.load_example_raw_gaze()" in printed
        assert "scanpath-studio render --example " in printed
        assert "--example-raw-gaze" in printed

    def test_example_raw_gaze_needs_the_example(self, tmp_path):
        with pytest.raises(SystemExit, match="needs --example"):
            cli.main(
                [
                    "render",
                    "--sample",
                    "--example-raw-gaze",
                    "-o",
                    str(tmp_path / "x.html"),
                ]
            )

    def test_export(self, tmp_path):
        out = tmp_path / "bundle.zip"
        cli.main(
            [
                "export",
                "--example",
                "-o",
                str(out),
                "--formats",
                "html",
                "--tables",
                "fixations",
                "-p",
                "p04",
                "-t",
                "fisherman",
                "--screens",
                PASSAGE,
            ]
        )
        with zipfile.ZipFile(out) as bundle:
            names = bundle.namelist()
            readme = bundle.read("README.md").decode()
        assert any("p04__fisherman" in name for name in names)
        assert f"Dataset: {EXAMPLE_NAME}" in readme

    def test_its_figures_are_labelled_synthetic_data(self, tmp_path):
        """render and export stamp the label on its figures, as the app does."""
        figure = tmp_path / "fisherman.html"
        reading = ["-p", "p04", "-t", "fisherman"]
        cli.main(
            ["render", "--example", *reading, "--screen", PASSAGE, "-o", str(figure)]
        )
        bundle = tmp_path / "bundle.zip"
        cli.main(
            [
                "export",
                "--example",
                *reading,
                "--screens",
                PASSAGE,
                "--formats",
                "html",
                "--tables",
                "fixations",
                "-o",
                str(bundle),
            ]
        )
        with zipfile.ZipFile(bundle) as archive:
            (exported,) = (n for n in archive.namelist() if n.endswith("figure.html"))
            exported_html = archive.read(exported).decode()
        for html in (figure.read_text(encoding="utf-8"), exported_html):
            assert '"illustration_reasons":["synthetic data"]' in html

    @pytest.mark.parametrize("recorded", [EXAMPLE_CHOICE, EXAMPLE_NAME])
    def test_a_settings_file_saved_on_it_renders_it(
        self, tmp_path, monkeypatch, recorded
    ):
        monkeypatch.setattr(api, "cache_status", lambda: {"datasets": []})
        out = self._render_saved(tmp_path, recorded)
        assert out.stat().st_size > 0

    def test_a_saved_dataset_of_that_name_is_the_files_own(
        self, tmp_path, monkeypatch, capsys
    ):
        """A dataset saved under the name the example shows owns a file that
        names it so; the example's own token still opens the example."""
        monkeypatch.setattr(
            persistence,
            "stored_dataset_names",
            lambda: frozenset({EXAMPLE_NAME.upper()}),
        )
        with pytest.raises(SystemExit):
            self._render_saved(tmp_path, EXAMPLE_NAME)
        assert "is a dataset saved on this computer" in capsys.readouterr().err
        assert self._render_saved(tmp_path, EXAMPLE_CHOICE).stat().st_size > 0

    @staticmethod
    def _render_saved(tmp_path, recorded: str):
        settings = tmp_path / "ferry.json"
        settings.write_text(
            json.dumps(
                {
                    "schema": 11,
                    "mode": "static",
                    "data_source": recorded,
                    "selection": {
                        "participant_id": "p01",
                        "trial_id": "ferry",
                        "screen_id": PASSAGE,
                    },
                    "settings": {},
                }
            ),
            encoding="utf-8",
        )
        out = tmp_path / "ferry.html"
        cli.main(["render", "--settings", str(settings), "-o", str(out)])
        return out

    def test_check_finds_the_blink(self, capsys):
        cli.main(["check", "--example"])
        out = capsys.readouterr().out
        assert "Raw-gaze samples with no usable position" in out
        assert "participant_id=p01, trial_id=ferry" in out

    def test_recipe_reruns_on_the_example(self, tmp_path):
        recipe = build_analysis_recipe(
            app_version="1",
            dataset={},
            trial_filters=[],
            pool={},
            analysis=analysis_choices(
                section="Per text",
                view="Cohort profile",
                text=("text_id", "ferry"),
                measure=MEASURES["tfd"],
                aggregation="mean",
                spread="SD",
                normalize=False,
                min_readers=1,
            ),
            table_file="profile.csv",
            # The ferry passage's words, one row each.
            counts={"rows": 51},
            selection={},
        )
        saved = tmp_path / "profile.recipe.json"
        saved.write_text(json.dumps(recipe), encoding="utf-8")
        out = tmp_path / "profile.csv"
        cli.main(["recipe", str(saved), "--example", "-o", str(out)])
        expected = api.run_analysis_recipe(saved, *api.load_example_data())
        assert out.read_text() == expected.to_csv(index=False, lineterminator="\n")


class TestTheApp:
    def test_the_link_token_opens_the_example(self):
        from scanpath_studio.ui import app, dataset_registry, url_state

        # Share writes the token a link reads back, for A and for B.
        token = url_state.SHAREABLE_SOURCES[EXAMPLE_CHOICE]
        assert token == "example"
        assert app._source_token_choice(token) == EXAMPLE_CHOICE
        assert url_state._source_choice_for_param(token) == EXAMPLE_CHOICE
        assert dataset_registry.picker_name_for(EXAMPLE_CHOICE) == EXAMPLE_NAME

    def test_a_link_opens_it_in_the_picker_as_a_built_in(self):
        from streamlit.testing.v1 import AppTest

        from tests.conftest import APP_SCRIPT

        at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
        at.query_params["source"] = "example"
        at.query_params["participant"] = "p04"
        at.query_params["trial_id"] = "fisherman"
        at.run()
        assert not at.exception, at.exception
        assert at.session_state["data_source_choice"] == EXAMPLE_CHOICE
        assert EXAMPLE_CHOICE in at.session_state["_data_source_entries"]
        assert at.session_state["_data_source_kinds"][EXAMPLE_CHOICE] == "🧪"
        assert "🧪 Example study" in at.selectbox(key="data_source_picker").options

    def test_its_figures_are_labelled_synthetic_data(self, monkeypatch):
        """The trial's figure and the bulk export's figures both say that
        nothing in it was recorded."""
        from streamlit.testing.v1 import AppTest

        from scanpath_studio.figures.code_snippet import SNIPPET_STATE_KEY
        from scanpath_studio.ui import export_ui
        from tests.conftest import APP_SCRIPT, SUBTAB_EXPORT, SUBTAB_KEY

        bulk: list[dict] = []
        monkeypatch.setattr(
            export_ui,
            "render_bulk_export",
            lambda filtered, whole, spec, **kwargs: bulk.append(spec.figure_settings),
        )
        at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
        at.query_params["source"] = "example"
        at.session_state[SUBTAB_KEY] = SUBTAB_EXPORT
        at.run()
        assert not at.exception, at.exception
        request = at.session_state[SNIPPET_STATE_KEY]
        assert "synthetic data" in request.settings["illustration_reasons"]
        assert bulk and bulk[-1]["synthetic_source"] is True

    def test_a_dataset_of_yours_by_that_name_stays_yours(self):
        """A dataset saved under the name the example shows opens as its own
        tables, listed as yours beside the built-in."""
        from streamlit.testing.v1 import AppTest

        from scanpath_studio.dataio.synthetic import load_synthetic_data
        from tests.conftest import APP_SCRIPT

        words, fixations = api.load_scanpath_data(
            *load_synthetic_data(), names="canonical"
        )
        at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
        at.session_state["_datasets"] = {
            EXAMPLE_NAME: {
                "words": words,
                "fixations": fixations,
                "raw_gaze": pd.DataFrame(),
                "filter_fields": [],
                "composite_trial_columns": [],
            }
        }
        at.session_state["data_source_choice"] = EXAMPLE_NAME
        at.run()
        assert not at.exception, at.exception
        assert at.session_state["data_source_choice"] == EXAMPLE_NAME
        options = at.selectbox(key="data_source_picker").options
        assert f"🧪 {EXAMPLE_NAME}" in options
        assert any(option.endswith(f"{EXAMPLE_NAME} (yours)") for option in options)
        # The picked reading is the saved dataset's, not the example's.
        (trial,) = set(fixations["trial_id"])
        assert at.session_state["single_trial_id"].endswith(trial)

    def test_an_edit_saved_on_a_dataset_of_yours_by_that_name_keeps_it(self):
        """✏️ Edit dataset's **Name** starts at the name the dataset has, and
        ✅ Save changes keeps it: the edit is saved, the dataset is not renamed
        away from the name links and files know it by."""
        from streamlit.testing.v1 import AppTest

        from scanpath_studio.ui import app
        from tests.conftest import (
            APP_SCRIPT,
            editor_key,
            open_dataset_editor,
            pin_data_view,
        )
        from tests.test_remap import TestEditingADatasetThatKeptItsUpload as Kept

        raw_words, raw_fixations = Kept._raw()
        at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
        at.session_state["_datasets"] = {
            EXAMPLE_NAME: Kept()._entry(words=raw_words, fixations=raw_fixations)
        }
        at.session_state["data_source_choice"] = EXAMPLE_NAME
        at.run()
        open_dataset_editor(at, timeout=180)
        assert not at.exception, at.exception
        name = at.text_input(key=editor_key(at, app.EDITOR_NAME_FIELD_KEY))
        assert name.value == EXAMPLE_NAME
        at.selectbox(
            key=editor_key(at, f"remap_{EXAMPLE_NAME}_fixations_duration")
        ).set_value("dur_alt")
        pin_data_view(at)
        at.run()
        at.button(key=f"remap_apply_{EXAMPLE_NAME}").click()
        pin_data_view(at)
        at.run()
        assert not at.exception, at.exception
        saved = at.session_state["_datasets"][EXAMPLE_NAME]
        assert sorted(saved["fixations"]["duration_ms"]) == [190, 200, 220, 250]
        aliases = (
            at.session_state[app.DATASET_ALIASES_KEY]
            if app.DATASET_ALIASES_KEY in at.session_state
            else None
        )
        assert not (aliases or {}).get(EXAMPLE_NAME)
        assert any(
            s.value.startswith(f"**{EXAMPLE_NAME}** updated") for s in at.success
        )
