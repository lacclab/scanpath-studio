"""Export files from other eye-tracking software load as their makers wrote them.

Each fixture under ``fixtures/vendor_exports/`` keeps the vendor's own header,
delimiter, encoding and quirks (a byte-order mark, decimal commas, a trailing
delimiter, ``-`` for no value, a bracketed date in a column name), with a few
made-up rows. Together they cover the formats GazePlotter reads: Tobii Pro
Lab, SMI BeGaze, Gazepoint Analysis, Pupil Cloud, Varjo Base, OGAMA and
GazePlotter's own CSV. A strict ``xfail`` marks behaviour an open issue still
has to deliver; it fails the run once the issue's fix lands, so the mark comes
off with it.
"""

from __future__ import annotations

import warnings
import zipfile
from pathlib import Path

import pandas as pd
import pytest

import scanpath_studio as sps
from scanpath_studio.api import SchemaError
from scanpath_studio.dataio.data import (
    propose_fixation_schema,
    read_table,
    read_table_columns,
    read_table_sample,
)

EXPORTS = Path(__file__).parent / "fixtures" / "vendor_exports"

TOBII = EXPORTS / "tobii_pro_lab" / "data_export.tsv"
TOBII_GLASSES = EXPORTS / "tobii_pro_lab" / "glasses_export.tsv"
BEGAZE_EVENTS = EXPORTS / "smi_begaze" / "event_statistics.txt"
BEGAZE_FIXATIONS = EXPORTS / "smi_begaze" / "fixations_right_eye.txt"
GAZEPOINT_FIXATIONS = sorted((EXPORTS / "gazepoint").glob("User *_fixations.csv"))
GAZEPOINT_GAZE = EXPORTS / "gazepoint" / "User 1_all_gaze.csv"
PUPIL_FIXATIONS = EXPORTS / "pupil_cloud" / "fixations.csv"
PUPIL_SURFACE = EXPORTS / "pupil_cloud" / "marker_mapper" / "fixations.csv"
OGAMA = EXPORTS / "ogama" / "fixations.txt"
GAZEPLOTTER = EXPORTS / "gazeplotter" / "segmented_duration.csv"
VARJO = EXPORTS / "varjo" / "varjo_gaze_output.csv"


def _fixations(path: Path | list[Path]) -> pd.DataFrame:
    return sps.load_scanpath_data(None, path, names="canonical").fixations


def _per_reading(fixations: pd.DataFrame) -> dict[tuple[str, str], int]:
    counts = fixations.groupby(["participant_id", "trial_id"]).size()
    return {(str(p), str(t)): int(n) for (p, t), n in counts.items()}


@pytest.mark.parametrize(
    "path",
    [
        TOBII,
        TOBII_GLASSES,
        BEGAZE_EVENTS,
        BEGAZE_FIXATIONS,
        *GAZEPOINT_FIXATIONS,
        GAZEPOINT_GAZE,
        PUPIL_FIXATIONS,
        PUPIL_SURFACE,
        OGAMA,
        GAZEPLOTTER,
        VARJO,
    ],
    ids=lambda p: str(p.relative_to(EXPORTS)),
)
def test_the_import_screen_reads_the_file(path):
    # The add screen's first read: the header and a few rows, for the mapping.
    sample = read_table_sample(path, nrows=5)
    assert len(sample.columns) > 5
    assert not sample.empty


class TestTobiiProLab:
    def test_samples_load_as_raw_gaze(self):
        gaze = sps.load_raw_gaze(TOBII, names="canonical")
        assert len(gaze) == 19
        assert set(gaze["participant_id"]) == {"P01"}
        assert set(gaze["trial_id"]) == {"passage_01.png"}
        assert gaze["x"].dropna().between(400, 620).all()

    def test_the_fixations_are_its_fixation_events(self):
        # One row per gaze sample: saccade, unclassified and eyes-not-found
        # samples are left out, and each fixation's samples read as one.
        with pytest.warns(UserWarning, match="one row per gaze sample"):
            fixations = _fixations(TOBII)
        assert _per_reading(fixations) == {("P01", "passage_01.png"): 3}
        assert fixations["x"].tolist() == [412, 530, 601]
        assert fixations["duration_ms"].tolist() == [68, 85, 68]
        assert fixations["timestamp_ms"].tolist() == [1051, 1153, 1255]

    def test_a_glasses_recording_says_its_clock_is_in_microseconds(self):
        # An older export: `Recording timestamp` in microseconds beside
        # durations in milliseconds, with no unit in either name, and a scene
        # video in place of a presented stimulus.
        schema = propose_fixation_schema(read_table(TOBII_GLASSES))
        schema["trial"] = "Recording name"
        with pytest.warns(UserWarning, match="'Recording timestamp' looks like micro"):
            sps.load_scanpath_data(None, TOBII_GLASSES, fixation_schema=schema)

        schema["timestamp_unit"] = "us"
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            fixations = sps.load_scanpath_data(
                None, TOBII_GLASSES, fixation_schema=schema, names="canonical"
            ).fixations
        assert not [w for w in caught if "same unit" in str(w.message)]
        assert _per_reading(fixations) == {
            ("Y1", "Recording 16"): 4,
            ("K1", "Recording 17"): 4,
        }
        first = fixations[fixations["participant_id"] == "Y1"]
        assert (first["timestamp_ms"] - first["timestamp_ms"].iloc[0]).tolist() == (
            pytest.approx([0, 280, 540, 840])
        )


class TestSmiBeGaze:
    def test_a_fixation_export_of_one_eye(self):
        fixations = _fixations(BEGAZE_FIXATIONS)
        assert _per_reading(fixations) == {("P01", "Trial001"): 3}
        assert set(fixations["text_id"]) == {"passage_01.png"}
        assert fixations["x"].tolist() == pytest.approx([414.4, 532.2, 603.0])
        assert fixations["duration_ms"].tolist() == pytest.approx([231.9, 191.9, 215.9])
        assert fixations["timestamp_ms"].tolist() == pytest.approx([0, 263.9, 567.8])

    def test_an_event_export_keeps_its_fixations(self):
        with pytest.warns(UserWarning, match="not fixations by 'Category'"):
            fixations = _fixations(BEGAZE_EVENTS)
        # Each eye's three fixations; saccades and blinks left out.
        assert _per_reading(fixations) == {("P01", "Trial001"): 6}
        assert fixations["x"].notna().all()

    @pytest.mark.parametrize("event_type", [None, "Event"], ids=["unmapped", "mapped"])
    def test_without_its_event_column_the_warning_names_the_fix(self, event_type):
        from scanpath_studio.dataio.data import numeric_parse_issues

        table = pd.read_csv(BEGAZE_EVENTS, sep="\t").rename(
            columns={"Category": "Event"}
        )
        x = "Fixation Position X [px]"
        issues = numeric_parse_issues(
            table, {"x": x, "event_type": event_type}, table="Fixations"
        )
        assert len(issues) == 1
        assert ("usually a saccade or a blink" in issues[0]) is (event_type is None)
        assert ("correct those cells" in issues[0]) is (event_type is not None)
        # The mapping form's note under the field doesn't send them elsewhere.
        from scanpath_studio.dataio.data import wrong_column_note

        events = table[table["Event"].ne("Fixation")]
        mostly = pd.concat([table, events], ignore_index=True)
        assert wrong_column_note(mostly, x, "x") == ""
        # Another text among them is not that: the cells are what is wrong.
        table.loc[0, x] = "n/a?"
        (issue,) = numeric_parse_issues(table, {"x": x}, table="Fixations")
        assert "saccade" not in issue

    def test_each_eye_reads_as_its_own_scanpath(self):
        with pytest.warns(UserWarning, match="not fixations"):
            data = sps.load_scanpath_data(
                None, BEGAZE_EVENTS, eye="R", names="canonical"
            )
        right = data.fixations
        assert set(right["eye"]) == {"R"}
        assert right["order_in_trial"].tolist() == [1, 2, 3]
        assert right["timestamp_ms"].tolist() == pytest.approx([0, 263.9, 567.8])

    def test_both_eyes_are_not_read_as_merged_trials(self):
        from scanpath_studio.dataio.data import diagnose_trial_identity

        with pytest.warns(UserWarning, match="not fixations"):
            fixations = _fixations(BEGAZE_EVENTS)
        assert sorted(set(fixations["eye"])) == ["L", "R"]
        assert not diagnose_trial_identity(None, fixations)["affected_trials"]

    def test_fixation_ids_that_restart_per_eye_stay_apart(self):
        # `Index` counts each eye's events from 1: the same ID at another
        # position is the other eye's fixation, not a repeated sample.
        schema = {
            **sps.propose_schema(BEGAZE_EVENTS, "fixations"),
            "fixation_id": "Index",
        }
        with pytest.warns(UserWarning, match="not fixations"):
            fixations = sps.load_scanpath_data(
                None, BEGAZE_EVENTS, fixation_schema=schema, names="canonical"
            ).fixations
        assert len(fixations) == 6


class TestGazepoint:
    def test_every_fixation_loads_and_times_read_in_seconds(self):
        # USER is Gazepoint's user-data marker column, empty here; read as the
        # participant, it would leave every row out.
        with pytest.warns(UserWarning, match="fractions of the screen"):
            fixations = _fixations(GAZEPOINT_FIXATIONS[0])
        assert len(fixations) == 3
        assert fixations["duration_ms"].tolist() == pytest.approx([232, 192, 216])
        assert fixations["timestamp_ms"].tolist() == pytest.approx([0, 264, 568])

    def test_the_sample_clock_reads_in_seconds(self):
        # TIME(<date>) names the recording's start, not a unit: seconds.
        gaze = sps.load_raw_gaze(GAZEPOINT_GAZE, names="canonical")
        assert len(gaze) == 8
        assert gaze["timestamp_ms"].iloc[:3].tolist() == pytest.approx(
            [0, 16.67, 33.33], abs=0.01
        )

    def test_files_named_only_by_their_name_are_said_to_be_one_participant(self):
        # Gazepoint names the participant only in the file name. Which part
        # of a name is the participant is the user's to say; the load says
        # that every file was read as one.
        with pytest.warns(UserWarning, match="2 files are read as one participant"):
            fixations = _fixations(GAZEPOINT_FIXATIONS)
        assert len(_per_reading(fixations)) == 1

    def test_the_file_name_as_participant_reads_each_file_apart(self):
        schema = {
            **sps.propose_schema(GAZEPOINT_FIXATIONS[0], "fixations"),
            "participant": "source_file",
        }
        with pytest.warns(UserWarning, match="fractions of the screen"):
            fixations = sps.load_scanpath_data(
                None, GAZEPOINT_FIXATIONS, fixation_schema=schema, names="canonical"
            ).fixations
        assert len(_per_reading(fixations)) == 2

    def test_gaze_files_holding_the_same_trial_are_said_to_be_one_participant(
        self, tmp_path
    ):
        copies = []
        for name in ("User 1_all_gaze.csv", "User 2_all_gaze.csv"):
            path = tmp_path / name
            path.write_bytes(Path(GAZEPOINT_GAZE).read_bytes())
            copies.append(path)
        with pytest.warns(UserWarning, match="Raw gaze: no Participant ID"):
            sps.load_raw_gaze(copies, names="canonical")


class TestPupilCloud:
    def test_timeseries_fixations(self):
        fixations = _fixations(PUPIL_FIXATIONS)
        assert len(_per_reading(fixations)) == 1
        assert fixations["participant_id"].iloc[0].startswith("f78244d8")
        assert fixations["trial_id"].iloc[0].startswith("2a3719f5")
        assert fixations["duration_ms"].tolist() == [185, 215, 240]
        starts = fixations["timestamp_ms"].diff().dropna().tolist()
        assert starts == pytest.approx([400, 400])  # read in ns, kept in ms

    def test_marker_mapper_keeps_a_fixation_off_the_surface_unplaced(self):
        # A fixation off the page is still time the reader spent: it stays in
        # the tables and its duration counts, with no position to draw.
        with pytest.warns(UserWarning, match="fractions of the screen"):
            fixations = _fixations(PUPIL_SURFACE)
        assert len(fixations) == 4
        assert fixations["x"].isna().sum() == 1


class TestGazePlotterCsv:
    def test_segmented_duration_maps_its_fields(self):
        schema = sps.propose_schema(GAZEPLOTTER, "fixations")
        assert schema["participant"] == "participant"
        assert schema["trial"] == "stimulus"
        assert schema["duration"] == "duration"
        assert (schema["x"], schema["y"]) == ("X", "Y")

    def test_segmented_duration_maps_its_start_times(self):
        # Matched exactly only: as a token it would take `end_timestamp`.
        assert sps.propose_schema(GAZEPLOTTER, "fixations")["timestamp"] == "timestamp"

    def test_numeric_event_codes_with_a_blank_cell(self, tmp_path):
        # A blank code reads the column as float: 0.0 is still a fixation.
        text = GAZEPLOTTER.read_text().replace(",fixation,", ",0,")
        text = text.replace("456,24,1,", "456,24,,")
        path = tmp_path / "segmented_duration.csv"
        path.write_text(text)
        assert sps.propose_schema(path, "fixations")["event_type"] == "eyemovementtype"
        with pytest.warns(UserWarning, match=r"\(1: 1, \(empty\): 1\)"):
            fixations = _fixations(path)
        assert fixations["timestamp_ms"].tolist() == [0, 264, 480]

    def test_only_fixation_rows_load(self):
        with pytest.warns(UserWarning, match="not fixations by 'eyemovementtype'"):
            fixations = _fixations(GAZEPLOTTER)
        assert fixations["timestamp_ms"].tolist() == [0, 264, 480]


def test_ogama_fixation_export():
    # A `#` preamble above the header, decimal commas and a trailing tab.
    assert "Unnamed" not in " ".join(read_table_sample(OGAMA).columns)
    fixations = _fixations(OGAMA)
    assert _per_reading(fixations) == {("P01", "1"): 3}
    assert fixations["x"].tolist() == pytest.approx([412.4, 530.2, 601.0])
    assert fixations["duration_ms"].tolist() == [232, 192, 216]
    assert fixations["timestamp_ms"].tolist() == [0, 264, 568]
    assert fixations["fixation_id"].tolist() == [1, 2, 3]


@pytest.mark.parametrize(
    ("member", "text"),
    [
        ("fixations.txt", OGAMA.read_bytes()),
        ("fixations.txt", b"\xef\xbb\xbf" + OGAMA.read_bytes()),
        # A header that starts with `#` is no preamble.
        ("fixations.csv", b"#fix,x,y\n1,412,300\n2,530,302\n"),
        # A `.tsv` member's preamble is judged by tabs, whatever it holds.
        (
            "fixations.tsv",
            b"# Created: 4 March 2026, 10:21\nfix (a, b)\tx (px, py)\ty\n1\t412\t300\n",
        ),
        # A row too long is reported at its line in the file.
        (
            "fixations.txt",
            OGAMA.read_bytes() + b"9\tP01\t1\t1\t4\t800\t1\t2\t3\t\t\t\tx\n",
        ),
        # Not UTF-8: read again in memory, past the preamble.
        ("fixations.txt", OGAMA.read_bytes().replace(b"P01", b"P\xe9")),
        (
            "fixations.txt",
            OGAMA.read_bytes().replace(b"P01", b"P\xe9")
            + b"9\tP01\t1\t1\t4\t800\t1\t2\t3\t\t\t\tx\n",
        ),
    ],
    ids=[
        "ogama",
        "ogama-bom",
        "hash-header",
        "tsv-commas",
        "overlong",
        "cp1252",
        "cp1252-overlong",
    ],
)
def test_a_zip_member_reads_as_the_file_does(tmp_path, member, text):
    # A zip member is read by its header line and streamed, past any `#`
    # preamble; it must read as the same file outside the zip.
    plain = tmp_path / member
    plain.write_bytes(text)
    archive = tmp_path / "export.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.write(plain, member)
    assert read_table_columns(archive) == read_table_columns(plain)
    assert "Unnamed" not in " ".join(read_table_columns(archive))
    assert read_table_sample(archive).equals(read_table_sample(plain))

    def read(path: Path) -> pd.DataFrame | str:
        try:
            return read_table(path).drop(columns="source_file", errors="ignore")
        except ValueError as exc:
            return str(exc)

    zipped, unzipped = read(archive), read(plain)
    if isinstance(unzipped, str):
        assert zipped == unzipped.replace(plain.name, member)
    else:
        assert isinstance(zipped, pd.DataFrame)
        pd.testing.assert_frame_equal(zipped, unzipped)
        head = read_table(archive, nrows=2).drop(columns="source_file", errors="ignore")
        pd.testing.assert_frame_equal(head, unzipped.head(2))


def test_ogama_fixation_export_in_a_zip(tmp_path):
    archive = tmp_path / "ogama.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.write(OGAMA, "fixations.txt")
    fixations = _fixations(archive)
    assert _per_reading(fixations) == {("P01", "1"): 3}
    assert fixations["x"].tolist() == pytest.approx([412.4, 530.2, 601.0])


def test_varjo_gaze_has_no_screen_positions_to_draw():
    # Varjo Base logs 3D gaze directions in the headset, not positions on a
    # page, so the import says X and Y are missing rather than guess.
    with pytest.raises(SchemaError, match="missing X; missing Y"):
        sps.load_raw_gaze(VARJO)


def test_editing_a_dataset_read_as_one_participant_does_not_warn_again():
    from scanpath_studio.dataio import data

    with pytest.warns(UserWarning):
        fixations = _fixations(GAZEPOINT_FIXATIONS)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        data.remap_normalized_frame(
            fixations, {"participant": None, "trial": "trial_id"}, kind="fixations"
        )


class TestScreenFractions:
    """Gazepoint and Pupil Cloud's surface positions are fractions of the
    screen: they load as pixels of the screen given, else of 2560 × 1440."""

    def test_gazepoint_fixations_load_in_pixels_of_the_given_screen(self):
        with pytest.warns(UserWarning, match="1920 × 1080 px screen"):
            fixations = sps.load_scanpath_data(
                None,
                GAZEPOINT_FIXATIONS[0],
                screen_size=(1920, 1080),
                names="canonical",
            ).fixations
        assert fixations["x"].iloc[0] == pytest.approx(0.2146 * 1920)
        assert fixations["y"].iloc[0] == pytest.approx(0.2778 * 1080)

    def test_gazepoint_samples_load_in_pixels(self):
        with pytest.warns(UserWarning, match="assumed"):
            gaze = sps.load_raw_gaze(GAZEPOINT_GAZE, names="canonical")
        assert gaze["x"].iloc[0] == pytest.approx(0.21 * 2560)

    def test_pupil_surface_fixations_load_in_pixels(self):
        with pytest.warns(UserWarning, match="2560 × 1440 px screen"):
            fixations = _fixations(PUPIL_SURFACE)
        assert fixations["x"].iloc[0] == pytest.approx(0.2146 * 2560)
        assert fixations["y"].iloc[0] == pytest.approx(0.2778 * 1440)

    def test_the_mapping_carries_the_screen(self):
        schema = {
            **sps.propose_schema(GAZEPOINT_FIXATIONS[0], "fixations"),
            "screen_size": "1600x900",
        }
        with pytest.warns(UserWarning, match="1600 × 900 px screen"):
            fixations = sps.load_scanpath_data(
                None, GAZEPOINT_FIXATIONS[0], fixation_schema=schema, names="canonical"
            ).fixations
        assert fixations["x"].iloc[0] == pytest.approx(0.2146 * 1600)

    def test_the_mapping_s_screen_beats_the_argument(self):
        schema = {
            **sps.propose_schema(GAZEPOINT_FIXATIONS[0], "fixations"),
            "screen_size": [1600, 900],
        }
        with pytest.warns(UserWarning, match="1600 × 900 px screen"):
            sps.load_scanpath_data(
                None,
                GAZEPOINT_FIXATIONS[0],
                fixation_schema=schema,
                screen_size="1920x1080",
                names="canonical",
            )

    def test_the_fixations_record_the_screen_they_were_scaled_to(self):
        from scanpath_studio.api import RECORDED_SCREEN_ATTR

        with pytest.warns(UserWarning):
            data = sps.load_scanpath_data(
                None, GAZEPOINT_FIXATIONS[0], screen_size="1920x1080"
            )
        assert data.fixations.attrs[RECORDED_SCREEN_ATTR] == (1920, 1080)
        with pytest.warns(UserWarning):
            gaze = sps.load_raw_gaze(GAZEPOINT_GAZE, screen_size=(1280, 720))
        assert gaze.attrs[RECORDED_SCREEN_ATTR] == (1280, 720)

    def test_pixel_files_get_no_screen_size(self):
        schemas: dict = {}
        frame = pd.DataFrame(
            {"trial": ["t"] * 2, "x": [100.0, 300.0], "y": [50.0, 50.0], "d": [1, 2]}
        )
        sps.load_scanpath_data(
            None,
            frame,
            fixation_schema={"trial": "trial", "x": "x", "y": "y", "duration": "d"},
            screen_size=(1920, 1080),
            _schemas=schemas,
        )
        assert "screen_size" not in schemas["fixations"]

    def test_the_command_line_takes_a_screen_size_in_the_mapping(self):
        from scanpath_studio import cli

        mapping = cli._parse_schema_arg(
            '{"x": "FPOGX", "screen_size": [1920, 1080]}', "--fixation-schema"
        )
        assert mapping == {"x": "FPOGX", "screen_size": [1920, 1080]}
