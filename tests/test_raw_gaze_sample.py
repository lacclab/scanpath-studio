"""The published L1 demo readings share one clock with their EyeLink samples."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from scanpath_studio.dataio.update_sample_data import (
    DEFAULT_OUTPUT_DIR,
    extract_raw_gaze,
    without_lost_pupil,
    write_tables,
)


def _report():
    return pd.DataFrame(
        {
            "participant_id": ["reader"],
            "unique_trial_id": ["reader_p"],
            "unique_paragraph_id": ["p"],
            "TRIAL_START_TIME": [1000],
            "IP_START_TIME": [1010],
            "IP_END_TIME": [1014],
            "EYE_TRACKED": ["Left"],
        }
    )


_ASC = """START 900 LEFT SAMPLES EVENTS
SAMPLES GAZE LEFT RATE 1000.00
901 11.1 12.3 500 ...
END 950 SAMPLES EVENTS
START 1000 LEFT SAMPLES EVENTS
PUPIL AREA
SAMPLES GAZE LEFT RATE 1000.00
1009 1.1 2.2 500 ...
1010 9.3 71.2 501 ...
1011 . . 0 ...
1012 3.2 . 0 ...
1013 -3.1 208.8 502 ...
1014 2.2 3.3 500 ...
END 1020 SAMPLES EVENTS
"""


@pytest.mark.parametrize(
    ("declared", "column"), [("AREA", "pupil_area"), ("DIAMETER", "pupil_diameter")]
)
def test_extracts_the_report_interval_on_the_trial_clock(tmp_path, declared, column):
    (tmp_path / "reader_clean.asc").write_text(
        _ASC.replace("PUPIL AREA", f"PUPIL {declared}")
    )
    gaze = extract_raw_gaze(_report(), tmp_path)
    assert gaze["timestamp_ms"].tolist() == [10, 11, 12, 13]
    np.testing.assert_equal(gaze["x"].to_numpy(), [9.3, np.nan, 3.2, -3.1])
    np.testing.assert_equal(gaze["y"].to_numpy(), [71.2, np.nan, np.nan, 208.8])
    # EyeLink's 0 for a sample without a position is no measurement.
    np.testing.assert_equal(gaze[column].to_numpy(), [501, np.nan, np.nan, 502])
    assert set(gaze["eye"]) == {"Left"}


def test_a_lost_eyes_zero_pupil_is_missing_but_a_measured_zero_stays():
    assert np.isnan(without_lost_pupil(np.nan, np.nan, 0.0))
    assert np.isnan(without_lost_pupil(3.2, np.nan, 0.0))
    assert without_lost_pupil(3.2, 4.0, 0.0) == 0
    assert without_lost_pupil(np.nan, np.nan, 480.0) == 480


def test_raw_gaze_ships_as_parquet_alone(tmp_path):
    (tmp_path / "raw_gaze.csv").write_text("left,over\n")
    table = pd.DataFrame({"x": [1.0], "y": [2.0]})
    write_tables(tmp_path, ia=table, raw_gaze=table)
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "ia.csv",
        "ia.parquet",
        "raw_gaze.parquet",
    ]


@pytest.mark.parametrize(
    ("asc", "problem"),
    [
        (_ASC.replace("START 1000", "START 999"), "no matching recording block"),
        (_ASC.replace("GAZE LEFT", "GAZE RIGHT"), "monocular GAZE LEFT"),
        (_ASC.replace("GAZE LEFT", "HREF LEFT"), "monocular GAZE LEFT"),
        (_ASC.replace("PUPIL AREA", "PUPIL UNKNOWN"), "pupil measurement type"),
        (_ASC.replace("END 1020 SAMPLES EVENTS", ""), "Missing END"),
    ],
)
def test_mismatched_or_incomplete_recordings_stop_the_build(tmp_path, asc, problem):
    (tmp_path / "reader.asc").write_text(asc)
    with pytest.raises(ValueError, match=problem):
        extract_raw_gaze(_report(), tmp_path)


def test_bundled_samples_match_the_public_recordings_and_report_windows():
    raw = pd.read_parquet(DEFAULT_OUTPUT_DIR / "raw_gaze.parquet")
    assert not (DEFAULT_OUTPUT_DIR / "raw_gaze.csv").exists()
    fixes = pd.read_parquet(DEFAULT_OUTPUT_DIR / "fixations.parquet")
    words = pd.read_parquet(DEFAULT_OUTPUT_DIR / "ia.parquet")
    # Every screen of a reading has its own interest period and samples.
    keys = ["participant_id", "unique_trial_id", "part"]
    screens = fixes.groupby(keys)
    gaze = raw.groupby(keys)
    assert set(gaze.groups) == set(screens.groups) == set(words.groupby(keys).groups)
    assert raw.groupby(keys[:2]).ngroups == 36
    assert len(gaze) == 216
    assert raw["unique_paragraph_id"].nunique() == 18
    assert (
        gaze["unique_paragraph_id"]
        .first()
        .equals(screens["unique_paragraph_id"].first())
    )
    assert gaze["screen_index"].first().equals(screens["screen_index"].first())
    bounds = screens[["IP_START_TIME", "IP_END_TIME", "TRIAL_START_TIME"]].first()
    times = gaze["timestamp_ms"].agg(["min", "max"])
    assert (times["min"] >= bounds["IP_START_TIME"] - bounds["TRIAL_START_TIME"]).all()
    assert (times["max"] < bounds["IP_END_TIME"] - bounds["TRIAL_START_TIME"]).all()
    assert gaze["timestamp_ms"].diff().dropna().eq(1).all()
    assert gaze.size().equals(bounds["IP_END_TIME"] - bounds["IP_START_TIME"])
    assert len(raw) == 1_286_082
    assert raw["part"].eq("Paragraph").sum() == 654_967
    lost = raw[["x", "y"]].isna().any(axis=1)
    assert lost.sum() == 32_759
    # A sample without a position has no pupil value either; every measured
    # pupil is a real size.
    assert raw["pupil_area"].isna().equals(lost)
    assert raw["pupil_area"].min() >= 30
    assert gaze["eye"].first().equals(screens["EYE_TRACKED"].first())
    # First paragraph sample for each reader, transcribed from the four ASCs.
    passage = raw[raw["part"].eq("Paragraph")].drop(
        columns=["part", "screen_index", "combined_screen"]
    )
    first = passage.groupby("participant_id", sort=True).first()
    assert list(first.itertuples(name=None)) == [
        (
            "l37_273",
            "l37_273_2_2_1_Adv",
            "2_2_1_Adv",
            381.6,
            208.8,
            5835,
            1362,
            "Right",
        ),
        ("l45_135", "l45_135_1_2_1_Adv", "1_2_1_Adv", 362.4, 207.8, 2755, 647, "Left"),
        (
            "l57_288",
            "l57_288_1_2_1_Adv",
            "1_2_1_Adv",
            360.9,
            220.7,
            10073,
            731,
            "Right",
        ),
        ("l7_183", "l7_183_2_2_1_Adv", "2_2_1_Adv", 369.9, 208.5, 7165, 1501, "Left"),
    ]


def test_demo_highlights_match_the_released_per_word_labels():
    words = pd.read_parquet(DEFAULT_OUTPUT_DIR / "ia.parquet")
    assert set(words["auxiliary_span_type"]) == {"critical", "distractor", "outside"}
    # The spans are ranges of the paragraph's words; the other screens carry the
    # labels by word position, so only the paragraph's words are flagged.
    passage = words["part"].eq("Paragraph")
    for flag, label in (("is_in_aspan", "critical"), ("is_in_dspan", "distractor")):
        assert words[flag].equals(words["auxiliary_span_type"].eq(label) & passage)
        assert (
            words.loc[~passage, flag.replace("is_in_", "") + "_ind_start"].isna().all()
        )
