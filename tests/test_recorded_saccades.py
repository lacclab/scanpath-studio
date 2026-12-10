"""Recorded saccades: the tracker's own saccade events, beside the derived ones.

A fixation carries the recorded saccade that leaves it (`next_saccade_*`, Data
Viewer's ``NEXT_SAC_*``). The EyeLink import fills them from the ESACC lines;
``saccade_source="Recorded"`` draws them from their own start to end point, and
the saccade table holds them beside the values derived from the fixation pair.
"""

from __future__ import annotations

import warnings

import numpy as np
import pandas as pd
import pytest

from scanpath_studio import api, eyelink
from scanpath_studio.constants import RECORDED_SACCADE_COLUMNS
from scanpath_studio.data import normalize
from scanpath_studio.data_fields import TableKind
from scanpath_studio.preprocessing import saccade_table
from tests.conftest import infer_fix_schema
from tests.eyelink_fixtures import write_experiment

_WORDS = pd.DataFrame(
    {
        "participant_id": "p",
        "trial_id": "t",
        "word_id": [1, 2, 3],
        "text": ["The", "cat", "sat"],
        "x": [100, 200, 300],
        "y": [150, 150, 150],
        "width": [100, 100, 100],
        "height": [100, 100, 100],
    }
)


def _fixations(**recorded) -> pd.DataFrame:
    """Three fixations left to right; the first two leave a recorded saccade
    that starts 5 px past their centre and lands 5 px short of the next."""
    frame = pd.DataFrame(
        {
            "participant_id": "p",
            "trial_id": "t",
            "fixation_id": [1, 2, 3],
            "x": [120.0, 250.0, 350.0],
            "y": [200.0, 201.0, 199.0],
            "duration_ms": [200, 250, 200],
            "timestamp_ms": [0, 210, 470],
            "NEXT_SAC_START_X": [125.0, 255.0, np.nan],
            "NEXT_SAC_START_Y": [190.0, 195.0, np.nan],
            "NEXT_SAC_END_X": [245.0, 345.0, np.nan],
            "NEXT_SAC_END_Y": [205.0, 190.0, np.nan],
            "NEXT_SAC_DURATION": [10, 12, np.nan],
            "NEXT_SAC_AMPLITUDE": [1.5, 1.2, np.nan],
            "NEXT_SAC_PEAK_VELOCITY": [300.0, 250.0, np.nan],
        }
    )
    return frame.assign(**recorded)


def _plot(fixations: pd.DataFrame, **options):
    words, fixations = api.load_scanpath_data(_WORDS, fixations)
    return api.plot_scanpath(words, fixations, "p", "t", **options)


def _plain() -> pd.DataFrame:
    """The fixations without recorded saccades."""
    frame = _fixations()
    return frame[[c for c in frame if not c.startswith("NEXT_SAC")]]


def _lines(fig) -> list:
    return [list(zip(t.x, t.y)) for t in fig.data if t.name == "saccades"]


def test_data_viewer_columns_normalize_to_the_recorded_saccade():
    fixations = _fixations()
    frame = normalize(TableKind.FIXATIONS, fixations, infer_fix_schema(fixations)).frame
    for column in (*RECORDED_SACCADE_COLUMNS, "next_saccade_amplitude_deg"):
        assert column in frame, column
    assert frame["next_saccade_start_x"].tolist()[:2] == [125.0, 255.0]
    assert frame["next_saccade_peak_velocity_deg_s"].tolist()[:2] == [300.0, 250.0]


def test_recorded_draws_each_saccade_from_its_own_start_to_its_end():
    derived = _plot(_fixations(), saccade_source="Derived")
    recorded = _plot(_fixations(), saccade_source="Recorded")
    assert _lines(derived) == [
        [(120.0, 200.0), (250.0, 201.0), (None, None)]
        + [(250.0, 201.0), (350.0, 199.0), (None, None)]
    ]
    # The last fixation leaves no saccade, so two lines, as derived.
    assert _lines(recorded) == [
        [(125.0, 190.0), (245.0, 205.0), (None, None)]
        + [(255.0, 195.0), (345.0, 190.0), (None, None)]
    ]


def test_recorded_without_recorded_saccades_warns_and_draws_the_derived():
    plain = _plain()
    with pytest.warns(UserWarning, match="no recorded saccades"):
        fig = _plot(plain, saccade_source="Recorded")
    assert _lines(fig) == _lines(_plot(plain, saccade_source="Derived"))


def test_by_default_recorded_saccades_are_drawn_when_there_are_any():
    """The default is Recorded, and fixations without recorded saccades draw
    the derived ones without a warning."""
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert _lines(_plot(_fixations()))[0][0] == (125.0, 190.0)
        assert _lines(_plot(_plain()))[0][0] == (120.0, 200.0)


def test_recorded_saccades_move_with_their_fixations_under_snap_to_line():
    """Snap to line moves the markers; each recorded saccade's start moves as
    the fixation it leaves did and its end as the next one did."""
    snapped = dict(fixation_snap_to_line=True, show_saccade_arrows=False)
    derived = _lines(_plot(_fixations(), saccade_source="Derived", **snapped))
    recorded = _lines(_plot(_fixations(), saccade_source="Recorded", **snapped))
    fixation_y = [200.0, 201.0, 199.0]
    snapped_y = [derived[0][0][1], derived[0][1][1], derived[0][4][1]]
    shift = [s - f for s, f in zip(snapped_y, fixation_y)]
    assert recorded[0][0] == (125.0, pytest.approx(190.0 + shift[0]))
    assert recorded[0][1] == (245.0, pytest.approx(205.0 + shift[1]))
    assert recorded[0][4] == (345.0, pytest.approx(190.0 + shift[2]))


def test_recorded_saccades_follow_the_reading_class_filter():
    """A regression is the class of the fixation it leaves, as derived."""
    backwards = _fixations(x=[350.0, 250.0, 120.0])
    kept = _plot(
        backwards,
        saccade_source="Recorded",
        saccade_classes=["forward"],
    )
    assert _lines(kept) == []


def test_saccade_table_holds_the_recorded_saccade_beside_the_derived():
    fixations = normalize(
        TableKind.FIXATIONS, _fixations(), infer_fix_schema(_fixations())
    ).frame
    table = saccade_table(fixations)
    assert table["xs"].tolist() == [120.0, 250.0]
    assert table["recorded_start_x"].tolist() == [125.0, 255.0]
    assert table["recorded_end_y"].tolist() == [205.0, 190.0]
    assert table["recorded_duration_ms"].tolist() == [10, 12]
    assert table["recorded_amplitude_deg"].tolist() == [1.5, 1.2]
    assert table["recorded_peak_velocity_deg_s"].tolist() == [300.0, 250.0]


def test_compare_draws_the_recorded_saccades_too():
    words, fixations = api.load_scanpath_data(_WORDS, _fixations())
    fig = api.compare_scanpaths(
        words, fixations, ("p", "t"), ("p", "t"), show_saccade_arrows=False
    )
    lines = [list(zip(t.x, t.y)) for t in fig.data if t.meta == "saccades"]
    assert lines
    assert all(line[0] == (125.0, 190.0) for line in lines)


def test_saccade_table_without_recorded_saccades_has_no_recorded_columns():
    plain = _plain()
    fixations = normalize(TableKind.FIXATIONS, plain, infer_fix_schema(plain)).frame
    assert not any(c.startswith("recorded_") for c in saccade_table(fixations))


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (
            "ESACC R 1220 1229 10 120.5 200.0 250.5 201.0 1.50 300",
            ("R", 1220, 1229, 10.0, 120.5, 200.0, 250.5, 201.0, 1.5, 300.0),
        ),
        # Around a blink EyeLink writes `.` for what it lost; the resolution
        # columns (`-res`) after the peak velocity are not kept.
        (
            "ESACC L 10 90 81 100.0 50.0 . . . 40 0.03 0.03",
            ("L", 10, 90, 81.0, 100.0, 50.0, np.nan, np.nan, np.nan, 40.0),
        ),
        ("ESACC R 10 20", None),
    ],
)
def test_an_esacc_line_reads_as_one_saccade(line, expected):
    got = eyelink._saccade_event(line.split())
    if expected is None:
        assert got is None
    else:
        np.testing.assert_equal(got, expected)


@pytest.fixture
def _experimental(monkeypatch):
    monkeypatch.setenv("SCANPATH_EXPERIMENTAL", "1")


@pytest.mark.usefixtures("_experimental")
def test_eyelink_import_gives_each_fixation_the_saccade_leaving_it(tmp_path):
    asc = write_experiment(tmp_path)
    t = eyelink.session_tables(asc, image_dir=tmp_path / "images")
    fix = t.fixations
    # Trial 1's first two fixations leave the fixture's two ESACC lines; its
    # third has no saccade before the next fixation, nor has trial 2.
    assert fix["next_saccade_start_x"].tolist()[:2] == [120.5, 250.5]
    assert fix["next_saccade_end_x"].tolist()[:2] == [250.5, 350.0]
    assert fix["next_saccade_end_y"].tolist()[:2] == [201.0, 199.5]
    assert fix["next_saccade_duration_ms"].tolist()[:2] == [10, 10]
    assert fix["next_saccade_amplitude_deg"].tolist()[:2] == [1.5, 1.2]
    assert fix["next_saccade_peak_velocity_deg_s"].tolist()[:2] == [300, 250]
    assert fix["next_saccade_start_x"].iloc[2:].isna().all()


@pytest.mark.usefixtures("_experimental")
def test_a_recording_with_no_saccade_events_carries_no_saccade_columns(tmp_path):
    asc = write_experiment(tmp_path)
    lines = asc.read_text().splitlines()
    asc.write_text("\n".join(x for x in lines if not x.startswith("ESACC")) + "\n")
    t = eyelink.session_tables(asc, image_dir=tmp_path / "images")
    assert not any(c.startswith("next_saccade") for c in t.fixations)


def test_a_reading_whose_recorded_columns_are_empty_draws_the_derived_lines():
    """A study can join sessions with and without saccade events, so a reading
    can carry the columns with nothing in them."""
    empty = _fixations(
        NEXT_SAC_START_X=np.nan,
        NEXT_SAC_START_Y=np.nan,
        NEXT_SAC_END_X=np.nan,
        NEXT_SAC_END_Y=np.nan,
    )
    assert _lines(_plot(empty)) == _lines(_plot(empty, saccade_source="Derived"))


def test_the_saccade_leaving_the_last_fixation_is_not_drawn():
    """It lands on no fixation of the reading, so it has no reading class."""
    last = _fixations(
        NEXT_SAC_START_X=[125.0, 255.0, 355.0],
        NEXT_SAC_START_Y=[190.0, 195.0, 199.0],
        NEXT_SAC_END_X=[245.0, 345.0, 500.0],
        NEXT_SAC_END_Y=[205.0, 190.0, 300.0],
    )
    assert _lines(_plot(last)) == _lines(_plot(_fixations()))


def test_the_illustration_design_draws_marker_to_marker():
    words, fixations = api.load_scanpath_data(_WORDS, _fixations())
    fig = api.plot_scanpath(words, fixations, "p", "t", illustration=True)
    plain = api.plot_scanpath(
        words, fixations, "p", "t", illustration=True, saccade_source="Derived"
    )
    assert _lines(fig) == _lines(plain)


def test_recorded_on_empty_columns_warns_too():
    empty = _fixations(
        NEXT_SAC_START_X=np.nan,
        NEXT_SAC_START_Y=np.nan,
        NEXT_SAC_END_X=np.nan,
        NEXT_SAC_END_Y=np.nan,
    )
    with pytest.warns(UserWarning, match="no recorded saccades"):
        _plot(empty, saccade_source="Recorded")


def test_recorded_on_chart_axes_does_not_warn():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        _plot(
            _plain(),
            saccade_source="Recorded",
            x_field="timestamp_ms",
            y_field="x",
        )
