"""The Data page's *Data checks*: values that parsed but cannot be right.

Negative or zero fixation durations, infinite durations and onsets, fixations
that overlap in time or sit off the screen, positions
that are not finite numbers (fixations and raw gaze), word boxes with no area or
at infinity and unusable per-screen screen sizes are counted, quoted and
explained — under the dataset's own column names — and never removed.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

import scanpath_studio as sps
from scanpath_studio import api
from scanpath_studio.dataio.data_health import check_data_health


def _fixations() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "participant_id": ["p1", "p1", "p1", "p2", "p2"],
            "trial_id": ["t1", "t1", "t1", "t1", "t2"],
            "x": [10.0, np.inf, 30.0, 40.0, np.nan],
            "y": [5.0, 5.0, 5.0, -np.inf, 5.0],
            "duration_ms": [200.0, -40.0, 0.0, 180.0, 210.0],
        }
    )


def _words() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "participant_id": ["p1"] * 3,
            "trial_id": ["t1"] * 3,
            "word_id": [1, 2, 3],
            "x": [0.0, 50.0, 100.0],
            "y": [0.0, 0.0, 0.0],
            "width": [40.0, 0.0, 30.0],
            "height": [20.0, 20.0, -3.0],
        }
    )


def _raw_gaze() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "participant_id": ["p1"] * 4,
            "trial_id": ["t1"] * 4,
            "x": [1.0, np.nan, 3.0, 4.0],
            "y": [1.0, 2.0, np.nan, 4.0],
        }
    )


def _by_check(findings):
    return {f.check: f for f in findings}


class TestChecks:
    def test_durations_of_zero_or_less(self):
        found = _by_check(check_data_health(None, _fixations()))["fixation_duration"]
        assert (found.rows, found.total_rows, found.trials) == (2, 5, 1)
        assert found.breakdown == {"negative": 1, "zero": 1}
        assert [e["duration_ms"] for e in found.examples] == [-40.0, 0.0]
        assert found.examples[0]["participant_id"] == "p1"
        assert found.severity == "warning"

    def test_positions_that_are_not_finite(self):
        found = _by_check(check_data_health(None, _fixations()))["fixation_position"]
        assert (found.rows, found.trials) == (3, 3)
        assert found.breakdown == {"infinite": 2, "missing": 1}
        assert found.columns == ("x", "y")

    def test_positions_too_far_off_the_screen_to_draw(self):
        fixations = _fixations().assign(x=[10.0, 2e6, 30.0, 40.0, 50.0])
        fixations["y"] = [5.0, 5.0, -1e300, 5.0, 5.0]
        found = _by_check(check_data_health(None, fixations))["fixation_position"]
        assert found.breakdown == {"too far off the screen": 2}

    def test_word_boxes_with_no_area(self):
        found = _by_check(check_data_health(_words(), None))["word_box_size"]
        assert (found.rows, found.trials) == (2, 1)
        assert found.breakdown == {"width ≤ 0": 1, "height ≤ 0": 1}

    def test_word_boxes_at_infinity(self):
        words = _words().assign(width=[40.0, 30.0, 30.0], height=[20.0] * 3)
        words.loc[0, "y"] = -np.inf
        found = _by_check(check_data_health(words, None))["word_box_size"]
        assert found.breakdown == {"infinite position": 1}

    def test_infinite_durations_and_onsets(self):
        fixations = _fixations().assign(
            duration_ms=[200.0, np.inf, 180.0, -np.inf, 210.0],
            timestamp_ms=[0.0, 250.0, np.inf, 0.0, 0.0],
        )
        found = _by_check(check_data_health(None, fixations))["fixation_timing"]
        assert found.breakdown == {"infinite duration": 2, "infinite onset": 1}
        assert (found.rows, found.trials) == (3, 2)
        assert "replay" in found.consequence

    @pytest.mark.parametrize("table", ["words", "fixations"])
    def test_per_screen_sizes_that_cannot_be_used(self, table):
        frame = (_words() if table == "words" else _fixations()).assign(
            canvas_width=1920.0, canvas_height=1080.0
        )
        frame.loc[0, "canvas_width"] = np.inf
        frame.loc[1, "canvas_height"] = 0.0
        frames = (frame, None) if table == "words" else (None, frame)
        found = _by_check(check_data_health(*frames))
        key = "word_canvas" if table == "words" else "fixation_canvas"
        assert found[key].breakdown == {"infinite": 1, "0 or less": 1}
        assert "Recording setup" in found[key].consequence

    def test_raw_gaze_gaps_are_a_note_and_infinity_a_warning(self):
        found = _by_check(check_data_health(None, None, _raw_gaze()))
        assert found["raw_gaze_position"].severity == "note"
        infinite = _raw_gaze().assign(x=[1.0, np.inf, 3.0, 4.0])
        found = _by_check(check_data_health(None, None, infinite))
        assert found["raw_gaze_position"].severity == "warning"
        assert found["raw_gaze_position"].breakdown == {"infinite": 1, "missing": 1}

    def test_fixations_recorded_without_positions_are_a_note(self):
        """A corpus recorded by word (no pixels, no Words table) has no
        position to miss; one fixation missing among many, or a Words table
        whose boxes none of them reach, is still a warning."""
        positionless = _fixations().assign(x=np.nan, y=np.nan)
        found = _by_check(check_data_health(None, positionless))
        assert found["fixation_position"].severity == "note"
        assert found["fixation_position"].rows == len(positionless)
        no_words = _words().iloc[:0]
        found = _by_check(check_data_health(no_words, positionless))
        assert found["fixation_position"].severity == "note"
        found = _by_check(check_data_health(_words(), positionless))
        assert found["fixation_position"].severity == "warning"
        one_gap = _fixations().assign(x=[10.0, 20.0, 30.0, 40.0, 50.0], y=5.0)
        one_gap.loc[0, "x"] = np.nan
        found = _by_check(check_data_health(None, one_gap))["fixation_position"]
        assert (found.severity, found.breakdown) == ("warning", {"missing": 1})

    def test_nothing_is_changed_or_dropped(self):
        words, fixations, raw = _words(), _fixations(), _raw_gaze()
        check_data_health(words, fixations, raw)
        pd.testing.assert_frame_equal(words, _words())
        pd.testing.assert_frame_equal(fixations, _fixations())
        pd.testing.assert_frame_equal(raw, _raw_gaze())

    def test_every_finding_says_what_happens_to_its_rows(self):
        findings = check_data_health(_words(), _fixations(), _raw_gaze())
        assert len(findings) == 4
        assert all("stay in" in f.consequence for f in findings)

    def test_the_bundled_demo_reports_only_its_recorded_gaze_gaps(self):
        """The demo's one 0 ms fixation starts as the interest period of its
        Answers screen, and so of the combined one, ends: the report cut it short
        and it is not flagged on either."""
        words, fixations = api.load_sample_data(names="canonical")
        cut = fixations.loc[fixations["duration_ms"] == 0, "screen_id"]
        assert cut.tolist() == ["Answers", "QA"]
        findings = check_data_health(words, fixations, api.load_sample_raw_gaze())
        assert [(f.check, f.severity, f.rows) for f in findings] == [
            ("raw_gaze_position", "note", 32_759),
        ]

    @pytest.mark.parametrize(
        ("onsets", "durations", "flagged"),
        [
            # Starts as the last fixation ends: cut by the recording's end.
            ([0.0, 100.0, 300.0], [100.0, 200.0, 0.0], 0),
            # Another fixation ends after it: a 0 ms fixation mid-reading.
            ([0.0, 100.0, 300.0], [100.0, 0.0, 200.0], 1),
            # Starts before the previous fixation ends: overlapping, not cut.
            ([0.0, 100.0, 250.0], [100.0, 200.0, 0.0], 1),
            # No onset to tell by.
            ([0.0, 100.0, np.nan], [100.0, 200.0, 0.0], 1),
        ],
    )
    def test_a_fixation_cut_at_the_recording_end_is_not_flagged(
        self, onsets, durations, flagged
    ):
        fixations = pd.DataFrame(
            {
                "participant_id": ["p1"] * 3,
                "trial_id": ["t1"] * 3,
                "timestamp_ms": onsets,
                "duration_ms": durations,
            }
        )
        found = _by_check(check_data_health(None, fixations))
        rows = found["fixation_duration"].rows if "fixation_duration" in found else 0
        assert rows == flagged

    def test_each_screen_ends_its_own_recording(self):
        """On a trial over several screens, each screen's last fixation is
        judged against its own screen, not the whole trial."""
        fixations = pd.DataFrame(
            {
                "participant_id": ["p1"] * 4,
                "trial_id": ["t1"] * 4,
                "screen_id": ["a", "a", "b", "b"],
                "timestamp_ms": [0.0, 100.0, 500.0, 600.0],
                "duration_ms": [100.0, 0.0, 100.0, 50.0],
            }
        )
        assert "fixation_duration" not in _by_check(check_data_health(None, fixations))

    def test_a_screen_with_no_timed_fixation_flags_them_all(self):
        """Every duration 0 ms (a duration mapped to the wrong column): the
        last fixation is not taken for one cut at the end."""
        fixations = pd.DataFrame(
            {
                "participant_id": ["p1"] * 3,
                "trial_id": ["t1"] * 3,
                "timestamp_ms": [0.0, 100.0, 300.0],
                "duration_ms": [0.0, 0.0, 0.0],
            }
        )
        found = _by_check(check_data_health(None, fixations))["fixation_duration"]
        assert found.rows == 3

    def test_a_blank_last_duration_is_still_flagged(self):
        """A blank duration is missing and is
        flagged even on the reading's last fixation."""
        raw = pd.DataFrame(
            {
                "participant_id": ["p1"] * 3,
                "trial_id": ["t1"] * 3,
                "CURRENT_FIX_START": [0, 250, 500],
                "CURRENT_FIX_DURATION": [200, 250, None],
                "CURRENT_FIX_X": [1.0, 2.0, 3.0],
                "CURRENT_FIX_Y": [1.0, 1.0, 1.0],
            }
        )
        fixations = api.load_scanpath_data(fixations=raw, names="canonical").fixations
        found = _by_check(check_data_health(None, fixations))["fixation_duration"]
        assert found.breakdown == {"missing": 1}
        assert pd.isna(fixations["duration_ms"].iloc[-1])

    def test_a_reading_order_is_no_clock(self):
        """Without mapped onsets the app numbers fixations 0, 1, 2, …; that is
        no time, so a 0 ms fixation at the end is still flagged. Read as a
        clock, these short durations would end before it starts."""
        raw = pd.DataFrame(
            {
                "participant_id": ["p1"] * 3,
                "trial_id": ["t1"] * 3,
                "CURRENT_FIX_DURATION": [0.2, 1.0, 0.0],
                "CURRENT_FIX_X": [1.0, 2.0, 3.0],
                "CURRENT_FIX_Y": [1.0, 1.0, 1.0],
            }
        )
        fixations = api.load_scanpath_data(fixations=raw, names="canonical").fixations
        found = _by_check(check_data_health(None, fixations))["fixation_duration"]
        assert found.breakdown == {"zero": 1}

    def test_a_negative_duration_at_the_end_is_still_flagged(self):
        fixations = pd.DataFrame(
            {
                "participant_id": ["p1"] * 2,
                "trial_id": ["t1"] * 2,
                "timestamp_ms": [0.0, 300.0],
                "duration_ms": [100.0, -5.0],
            }
        )
        found = _by_check(check_data_health(None, fixations))["fixation_duration"]
        assert found.breakdown == {"negative": 1}

    def test_a_table_without_the_columns_is_not_checked(self):
        assert check_data_health(pd.DataFrame({"a": [1]}), pd.DataFrame()) == []


class TestApi:
    def test_one_row_per_finding(self):
        table = sps.check_data_health(_words(), _fixations(), _raw_gaze())
        assert list(table["check"]) == [
            "fixation_duration",
            "fixation_position",
            "raw_gaze_position",
            "word_box_size",
        ]
        assert table.loc[0, "rows"] == 2 and table.loc[0, "of_rows"] == 5
        assert table.loc[2, "severity"] == "note"

    def test_clean_data_gives_an_empty_table_with_its_columns(self):
        words, fixations = api.load_sample_data()
        paragraph = [
            frame[frame["part"] == "Paragraph"] for frame in (words, fixations)
        ]
        table = api.check_data_health(*paragraph)
        assert table.empty
        assert {"table", "check", "rows", "what_happens"} <= set(table.columns)


def _health_app():
    import pandas as pd
    import streamlit as st

    from scanpath_studio.dataio.column_names import ACTIVE_COLUMN_NAMES_KEY
    from scanpath_studio.ui.data_page import (
        render_data_health,
    )

    st.session_state[ACTIVE_COLUMN_NAMES_KEY] = {
        "fixations": {
            "duration_ms": {"sources": ["CURRENT_FIX_DURATION"], "kind": "mapped"},
        }
    }
    fixations = pd.DataFrame(
        {
            "participant_id": ["p1", "p1"],
            "trial_id": ["t1", "t1"],
            "x": [1.0, 2.0],
            "y": [1.0, 2.0],
            "duration_ms": [-5.0, 100.0],
        }
    )
    clean = st.query_params.get("clean") == "1"
    if clean:
        fixations["duration_ms"] = [90.0, 100.0]
    render_data_health(pd.DataFrame(), fixations, None)


@pytest.mark.parametrize("clean", [False, True])
def test_the_data_page_names_the_dataset_s_own_columns(clean):
    at = AppTest.from_function(_health_app)
    at.query_params["clean"] = "1" if clean else "0"
    at.run()
    assert not at.exception
    if clean:
        assert not at.warning
        assert any("No issues found" in c.value for c in at.success)
        assert any(
            "fixation durations and fixation positions" in c.value for c in at.caption
        )
        return
    (warning,) = at.warning
    assert "Fixations lasting 0 ms or less" in warning.value
    assert "1 of 2 fixation rows in 1 trial (1 negative)" in warning.value
    assert "`CURRENT_FIX_DURATION`" in warning.value
    assert any("Flagged rows stay" in c.value for c in at.caption)


def _run_sheet_navigation_app():
    import streamlit as st

    from scanpath_studio.ui.data_page import (
        render_data_health,
    )

    dataset = st.selectbox("Dataset", ["First", "Second"])
    if st.radio("Panel", ["Data checks", "Tables"]) == "Data checks":
        render_data_health(None, None, None, dataset=dataset)


def test_run_sheet_survives_navigation_and_belongs_to_its_dataset():
    at = AppTest.from_function(_run_sheet_navigation_app)

    def show_sheet():
        at.session_state["data_run_sheet"] = True
        at.run()
        assert not at.exception, at.exception

    at.run()
    assert not at.success and not at.file_uploader
    assert any("no recording values" in item.value for item in at.info)
    show_sheet()
    at.file_uploader[0].upload("roster.csv", b"participant_id,trial_id\np,t\n").run()
    assert any(b.label == "Download comparison (CSV)" for b in at.download_button)
    at.radio[0].set_value("Tables").run()
    at.radio[0].set_value("Data checks").run()
    show_sheet()
    assert any(m.value == "roster.csv" for m in at.markdown)
    at.selectbox[0].select("Second").run()
    show_sheet()
    assert len(at.file_uploader) == 1
    assert [b.label for b in at.download_button] == ["Download template (CSV)"]
    at.selectbox[0].select("First").run()
    show_sheet()
    at.button(key="remove_run_sheet").click().run()
    assert len(at.file_uploader) == 1
    assert [b.label for b in at.download_button] == ["Download template (CSV)"]


def test_the_api_reads_frames_under_the_datasets_own_names():
    """`load_scanpath_data` returns the files' own column names; the
    check must still find their problems, and name the columns as they do."""
    raw = pd.DataFrame(
        {
            "RECORDING_SESSION_LABEL": ["p1", "p1", "p1"],
            "TRIAL_INDEX": [1, 1, 1],
            "CURRENT_FIX_X": [10.0, 20.0, 30.0],
            "CURRENT_FIX_Y": [5.0, 5.0, 5.0],
            "CURRENT_FIX_DURATION": [-50.0, 200.0, 180.0],
        }
    )
    _words, fixations = sps.load_scanpath_data(None, raw)
    assert "CURRENT_FIX_DURATION" in fixations.columns
    table = sps.check_data_health(None, fixations)
    row = table.set_index("check").loc["fixation_duration"]
    assert row["rows"] == 1
    assert "CURRENT_FIX_DURATION" in row["columns"]
    assert "CURRENT_FIX_DURATION" in row["examples"][0]


class TestDurationMissingMark:
    """The mark that tells a blank duration from a recorded 0 ms."""

    @staticmethod
    def _stored():
        from scanpath_studio.ui.dataset_editor import (
            _FIX_REMAP_CANON,
            _remap_proposed,
        )
        from tests.conftest import infer_fixation_schema

        raw = pd.DataFrame(
            {
                "participant_id": ["p1"] * 3,
                "trial_id": ["t1"] * 3,
                "CURRENT_FIX_START": [0, 250, 500],
                "CURRENT_FIX_DURATION": [200, 250, None],
                "alt": [200, 250, 0],
                "CURRENT_FIX_X": [1.0, 2.0, 3.0],
                "CURRENT_FIX_Y": [1.0, 1.0, 1.0],
            }
        )
        stored = api.load_scanpath_data(
            fixations=raw, names="canonical", keep_columns=["alt"]
        ).fixations
        schema = _remap_proposed(
            infer_fixation_schema(raw), stored.columns, _FIX_REMAP_CANON
        )
        return stored, schema

    def test_an_edit_that_keeps_the_duration_keeps_the_mark(self):
        from scanpath_studio.dataio import data

        stored, schema = self._stored()
        edited = data.remap_normalized_frame(stored, schema, kind="fixations").frame
        assert edited[data.DURATION_MISSING].tolist() == [False, False, True]

    def test_an_edit_to_a_recorded_duration_drops_the_mark(self):
        """Duration remapped to a column that recorded every value: its 0 ms
        at the recording end is measured, and not flagged."""
        from scanpath_studio.dataio import data

        stored, schema = self._stored()
        edited = data.remap_normalized_frame(
            stored, dict(schema, duration="alt"), kind="fixations"
        ).frame
        assert data.DURATION_MISSING not in edited
        assert "fixation_duration" not in _by_check(check_data_health(None, edited))


class TestTimingAndScreenChecks:
    """Fixations that overlap in time, and fixations off the screen."""

    @staticmethod
    def _timed(onsets, durations, screens=None):
        frame = pd.DataFrame(
            {
                "participant_id": "p1",
                "trial_id": "t1",
                "x": 10.0,
                "y": 10.0,
                "timestamp_ms": onsets,
                "duration_ms": durations,
            }
        )
        return frame if screens is None else frame.assign(screen_id=screens)

    def test_a_fixation_that_ends_after_the_next_begins_overlaps(self):
        # In onset order: 0–300 runs into 200; 200–301 ends 1 ms into 300,
        # which a report writing a fixation's end as its last sample's time does.
        fixations = self._timed([200.0, 0.0, 300.0], [101.0, 300.0, 50.0])
        found = _by_check(check_data_health(None, fixations))["fixation_overlap"]
        assert found.breakdown == {"overlaps the next fixation": 1}
        assert found.examples[0]["timestamp_ms"] == 0.0

    def test_fixations_that_share_an_onset_are_both_named(self):
        fixations = self._timed([0.0, 0.0, 400.0], [100.0, 120.0, 50.0])
        found = _by_check(check_data_health(None, fixations))["fixation_overlap"]
        assert found.breakdown == {"shares its onset": 2}

    def test_each_screen_and_reading_keeps_its_own_clock(self):
        fixations = self._timed([0.0, 100.0], [300.0, 50.0], screens=["s1", "s2"])
        assert "fixation_overlap" not in _by_check(check_data_health(None, fixations))
        other_reading = self._timed([0.0, 100.0], [300.0, 50.0]).assign(
            trial_id=["t1", "t2"]
        )
        assert "fixation_overlap" not in _by_check(
            check_data_health(None, other_reading)
        )

    def test_a_reading_order_is_no_clock_for_overlaps(self):
        raw = pd.DataFrame(
            {
                "participant_id": ["p1"] * 3,
                "trial_id": ["t1"] * 3,
                "CURRENT_FIX_DURATION": [200.0, 200.0, 200.0],
                "CURRENT_FIX_X": [1.0, 2.0, 3.0],
                "CURRENT_FIX_Y": [1.0, 1.0, 1.0],
            }
        )
        fixations = api.load_scanpath_data(fixations=raw, names="canonical").fixations
        assert "fixation_overlap" not in _by_check(check_data_health(None, fixations))

    def test_a_fixation_past_the_margin_is_off_the_screen(self):
        fixations = pd.DataFrame(
            {
                "participant_id": "p1",
                "trial_id": "t1",
                # 1,000 × 500 screen: the margin is 100 px across, 50 px down.
                "x": [500.0, 1099.0, 1101.0, -101.0, 500.0, np.inf, 5e6],
                "y": [250.0, 250.0, 250.0, 250.0, 551.0, 250.0, 250.0],
                "duration_ms": 200.0,
                "canvas_width": 1000.0,
                "canvas_height": 500.0,
            }
        )
        found = _by_check(check_data_health(None, fixations))
        assert found["fixation_off_screen"].rows == 3
        # Infinite or too far to draw is the position check's to report.
        assert found["fixation_position"].rows == 2

    def test_no_usable_screen_size_means_no_screen_to_be_off(self):
        fixations = pd.DataFrame(
            {
                "participant_id": "p1",
                "trial_id": "t1",
                "x": [5000.0],
                "y": [10.0],
                "duration_ms": 200.0,
                "canvas_width": [0.0],
                "canvas_height": [500.0],
            }
        )
        assert "fixation_off_screen" not in _by_check(
            check_data_health(None, fixations)
        )

    def test_each_eye_keeps_its_own_clock(self):
        # Both eyes' fixations interleave; each eye's own run is clean.
        fixations = self._timed(
            [0.0, 0.0, 250.0, 252.0, 500.0, 498.0], [240.0, 245.0] * 3
        ).assign(eye=["L", "R"] * 3)
        assert "fixation_overlap" not in _by_check(check_data_health(None, fixations))
        merged = fixations.drop(columns="eye")
        assert "fixation_overlap" in _by_check(check_data_health(None, merged))

    def test_repeated_index_labels_are_read_by_position(self):
        fixations = self._timed([0.0, 100.0, 0.0, 400.0], [300.0, 50.0, 10.0, 5.0])
        fixations = fixations.assign(trial_id=["t1", "t1", "t2", "t2"])
        fixations.index = [0, 1, 0, 1]
        found = _by_check(check_data_health(None, fixations))["fixation_overlap"]
        assert found.breakdown == {"overlaps the next fixation": 1}
        assert found.examples[0]["trial_id"] == "t1"

    def test_the_scanpath_notice_leaves_the_new_checks_out(self):
        from scanpath_studio.ui.data_page import (
            serious_health_lines,
        )

        fixations = self._timed([0.0, 0.0, 0.0], [100.0] * 3).assign(
            x=5000.0, canvas_width=1000.0, canvas_height=500.0
        )
        findings = check_data_health(None, fixations)
        assert {f.check for f in findings} == {
            "fixation_overlap",
            "fixation_off_screen",
        }
        assert not serious_health_lines(findings)
