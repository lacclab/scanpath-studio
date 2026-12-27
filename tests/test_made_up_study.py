"""The made-up study the tests load (`tests.made_up_study`), and what the app
makes of a complete dataset of a user's: the measures its Words table brings are
the ones the app computes from its fixations, its design columns are read as its
files hold them, and its right-to-left text and its blink are found.
"""

from __future__ import annotations

import json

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
from tests import made_up_study
from tests.made_up_study import PASSAGE, QUESTION


@pytest.fixture(scope="module")
def study() -> made_up_study.Tables:
    return made_up_study.read_tables()


def _reading(frame: pd.DataFrame, participant: str, trial: str, screen: str):
    return frame[
        (frame["participant_id"] == participant)
        & (frame["trial_id"] == trial)
        & (frame["screen_id"] == screen)
    ]


#: The columns each study table holds, in order, and what kind of values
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
    "first_fixation_duration_ms": "float",
    "first_pass_gaze_duration_ms": "float",
    "regression_path_duration_ms": "float",
    "second_pass_duration_ms": "float",
    "single_fixation_duration_ms": "float",
    "n_fixations": "integer",
    "first_pass_skip_flag": "integer",
    "regression_in_flag": "integer",
    "regression_out_flag": "integer",
    "regression_in_count": "float",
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


def _kinds(frame: pd.DataFrame) -> dict[str, str]:
    return {
        column: next(
            (kind for kind, test in _KINDS.items() if test(frame[column])), "other"
        )
        for column in frame.columns
    }


class TestTheFiles:
    @pytest.mark.parametrize("table", made_up_study.TABLES)
    def test_each_file_holds_its_columns(self, study, table):
        frame = getattr(study, table)
        assert list(frame.columns) == list(_SCHEMA[table])
        assert _kinds(frame) == _SCHEMA[table]

    def test_the_row_counts(self, study):
        assert (len(study.words), len(study.fixations), len(study.raw_gaze)) == (
            1434,
            1247,
            152_314,
        )
        for frame in study:
            readings = frame.drop_duplicates(
                ["participant_id", "trial_id", "screen_id"]
            )
            assert len(readings) == 48
            assert frame["participant_id"].nunique() == 6

    def test_its_measures_are_the_apps_own_on_its_fixations(self, study):
        """Every measure the Words table brings is what
        `compute_per_word_measures` gives on the study fixations."""
        from scanpath_studio.analysis.measures import compute_per_word_measures

        keys = ["participant_id", "trial_id", "screen_id", "word_id"]
        layout = study.words.drop(columns=list(_MEASURES))
        canonical = api.load_scanpath_data(layout, study.fixations, names="canonical")
        measured = compute_per_word_measures(canonical.fixations, canonical.words)
        computed = (
            measured[keys + list(_MEASURES)]
            .astype({"word_id": "int64"})
            .sort_values(keys, ignore_index=True)
        )
        expected = study.words[keys + list(_MEASURES)].sort_values(
            keys, ignore_index=True
        )
        assert expected["total_fixation_duration_ms"].gt(0).any()
        pd.testing.assert_frame_equal(computed, expected, check_dtype=False)


class TestTheDesign:
    def test_six_readers_in_two_groups(self, study):
        groups = study.words.groupby("participant_id")["reader_group"].agg(set)
        assert groups.to_dict() == {
            "p01": {"L1"},
            "p02": {"L1"},
            "p03": {"L1"},
            "p04": {"L2"},
            "p05": {"L2"},
            "p06": {"L2"},
        }

    def test_four_texts_and_the_hebrew_one_reads_right_to_left(self, study):
        words = study.words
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

    def test_each_reader_reads_each_text_once_in_balanced_conditions(self, study):
        trials = study.words.drop_duplicates(["participant_id", "trial_id"])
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

    def test_every_trial_is_a_passage_then_a_question(self, study):
        screens = study.fixations.drop_duplicates(
            ["participant_id", "trial_id", "screen_id"]
        )
        order = screens.groupby(["participant_id", "trial_id"])["screen_id"].agg(tuple)
        assert all(screens == (PASSAGE, QUESTION) for screens in order)
        assert (
            study.words.groupby(["participant_id", "trial_id"])["screen_id"]
            .nunique()
            .eq(2)
            .all()
        )

    def test_word_boxes_fit_the_screen(self, study):
        words = study.words
        width, height = made_up_study.SCREEN_SIZE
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

    def test_text_stays_text(self, study):
        loaded = api.load_scanpath_data(study.words, study.fixations, names="canonical")
        assert set(loaded.fixations["condition"]) == {"Reading", "Skimming"}
        assert set(loaded.words["reader_group"]) == {"L1", "L2"}


class TestTheRawGaze:
    def test_a_sample_every_2_ms(self, study):
        steps = (
            study.raw_gaze.groupby(["participant_id", "trial_id", "screen_id"])[
                "timestamp_ms"
            ]
            .diff()
            .dropna()
        )
        assert steps.eq(made_up_study.SAMPLE_INTERVAL_MS).all()

    def test_one_reading_blinks(self, study):
        samples = study.raw_gaze
        lost = samples[samples["x"].isna()]
        assert set(zip(lost["participant_id"], lost["trial_id"], strict=True)) == {
            made_up_study.BLINK_READING
        }
        assert lost["y"].isna().all() and lost["pupil_area"].isna().all()
        span = lost["timestamp_ms"].max() - lost["timestamp_ms"].min()
        assert made_up_study.BLINK_MS <= span <= 200
        assert len(lost) == span / 2 + 1  # one gap, no sample inside it kept

    def test_one_reading_drifts_down_the_screen(self, study):
        """Fixations sit on their lines, except in the drifting reading, whose
        last ones sit well below where its first ones did."""
        shift = {}
        passages = study.fixations[study.fixations["screen_id"] == PASSAGE]
        for (participant, trial), fixations in passages.groupby(
            ["participant_id", "trial_id"]
        ):
            words = _reading(study.words, participant, trial, PASSAGE)
            centres = np.sort((words["y"] + words["height"] / 2).unique())
            y = fixations["y"].to_numpy()
            nearest = np.abs(y[:, None] - centres[None, :]).argmin(axis=1)
            offset = y - centres[nearest]
            shift[participant, trial] = offset[-5:].mean() - offset[:5].mean()
        drifting = shift.pop(made_up_study.DRIFT_READING)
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
                    "first_fixation_duration_ms": 364.0,
                    "first_pass_gaze_duration_ms": 574.0,
                    "total_fixation_duration_ms": 574.0,
                    "n_fixations": 2,
                    "first_pass_skip_flag": 0,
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
                    "first_pass_skip_flag": 1,
                },
            ),
            # The Hebrew text's first word, which is its rightmost.
            (
                ("p04", "fisherman"),
                PASSAGE,
                1,
                {
                    "text": "בכל",
                    "first_fixation_duration_ms": 102.0,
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
                    "first_fixation_duration_ms": 242.0,
                    "first_pass_gaze_duration_ms": 242.0,
                    "total_fixation_duration_ms": 490.0,
                    "n_fixations": 2,
                    "regression_in_flag": 1,
                },
            ),
        ],
    )
    def test_a_words_measures(self, study, reading, screen, word_id, expected):
        words = _reading(study.words, *reading, screen)
        (row,) = words[words["word_id"] == word_id].to_dict("records")
        assert {key: row[key] for key in expected} == expected

    def test_the_app_reads_them_as_brought_measures(self):
        from scanpath_studio.dataio.data_fields import READING_MEASURE_COLUMNS

        words = made_up_study.load(names="canonical").words
        brought = [column for column in READING_MEASURE_COLUMNS if column in words]
        assert {
            "first_fixation_duration_ms",
            "first_pass_gaze_duration_ms",
            "total_fixation_duration_ms",
            "first_pass_skip_flag",
            "regression_in_flag",
        } <= set(brought)

    def test_l2_readers_read_english_slower_and_skip_less(self, study):
        words = study.words
        english = words[
            (words["text_language"] == "English")
            & (words["screen_id"] == PASSAGE)
            & (words["condition"] == "Reading")
        ]
        by_group = english.groupby("reader_group")
        reading_time = by_group["total_fixation_duration_ms"].mean()
        skipping = by_group["first_pass_skip_flag"].mean()
        assert reading_time["L2"] > 1.2 * reading_time["L1"]
        assert skipping["L1"] > skipping["L2"]

    def test_skimming_is_quicker_than_reading(self, study):
        fixations = study.fixations[study.fixations["screen_id"] == PASSAGE]
        duration = fixations.groupby("condition")["duration_ms"].mean()
        assert duration["Skimming"] < duration["Reading"]
        words = study.words[study.words["screen_id"] == PASSAGE]
        skipping = words.groupby("condition")["first_pass_skip_flag"].mean()
        assert skipping["Skimming"] > skipping["Reading"]


def _labels(fig) -> list[str]:
    return [
        str(text)
        for trace in fig.data
        for text in np.atleast_1d(getattr(trace, "text", None) or [])
    ]


class TestTheSurfaces:
    def test_the_api_plots_the_hebrew_reading_with_its_raw_gaze(self):
        fig = sps.plot_scanpath(
            *made_up_study.load(),
            "p04",
            "fisherman",
            screen=PASSAGE,
            raw_gaze=made_up_study.load_raw_gaze(),
        )
        # Each right-to-left label comes wrapped in Unicode direction marks.
        assert any("הדייג" in label for label in _labels(fig))

    def test_check_finds_the_blink(self, capsys):
        cli.main(["check", *made_up_study.flags(*made_up_study.TABLES)])
        out = capsys.readouterr().out
        assert "Raw-gaze samples with no usable position" in out
        assert "participant_id=p01, trial_id=ferry" in out

    def test_a_recipe_reruns_on_its_files(self, tmp_path):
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
        cli.main(["recipe", str(saved), *made_up_study.flags(), "-o", str(out)])
        expected = api.run_analysis_recipe(saved, *made_up_study.load())
        assert out.read_text() == expected.to_csv(index=False, lineterminator="\n")
