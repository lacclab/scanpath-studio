"""A comparison path is an appearance, even when every visible label collides."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from scanpath_studio import api
from scanpath_studio.dataio import synthetic
from scanpath_studio.dataio.readings import comparison_frame, comparison_rows
from scanpath_studio.figures import plots


@pytest.mark.parametrize("layout", ["overlay", "side_by_side", "stacked"])
def test_a_literal_reader_id_cannot_contaminate_another_appearance(layout):
    words, fixations = synthetic.load_synthetic_data()
    trial = fixations["trial_id"].iloc[0]
    a, b = ("P", trial), ("P · C", trial)

    def pair(frame):
        return pd.concat(
            [
                frame.assign(participant_id=a[0]),
                frame.assign(
                    participant_id=b[0], x=frame.x + (1000 if frame is fixations else 0)
                ),
            ],
            ignore_index=True,
        )

    figure = api.compare_scanpaths(
        pair(words),
        pair(fixations),
        a,
        b,
        extra_scanpaths=[a, b],
        show_saccades=False,
        layout=layout,
    )
    markers = [t for t in figure.data if "markers" in str(t.mode)]
    count = len(fixations)
    assert [(len(t.x), sum(float(x) > 900 for x in t.x)) for t in markers] == [
        (count, 0),
        (count, count),
        (count, 0),
        (count, count),
    ]
    assert [t.meta["publication_reading"] for t in markers] == list("ABCD")


def test_unavailable_layer_and_missing_column_survive_stacking():
    a = pd.DataFrame({"_scanpath_track": [4, 4], "x": [1, 2]}, index=[1, 1])
    b = pd.DataFrame()
    c = a.assign(word_id=np.nan)
    stacked = comparison_frame(a, b, c)
    for slot, original in enumerate([a, b, c]):
        actual = comparison_rows(stacked, slot, ("P", "T"))
        if original.empty:
            assert actual.empty and not len(actual.columns)
        else:
            pd.testing.assert_frame_equal(actual, original.reset_index(drop=True))


@pytest.mark.parametrize("scale", ["relative", "sqrt", "linear", "log"])
def test_one_missing_duration_gets_neutral_marker_size(scale):
    words, fixations = synthetic.load_synthetic_data()
    fixations.loc[fixations.index[1], "duration_ms"] = np.nan
    a = str(fixations.participant_id.iloc[0]), str(fixations.trial_id.iloc[0])
    figure = api.compare_scanpaths(
        words,
        fixations,
        a,
        a,
        marker_size_scale=scale,
        marker_size_range=(10, 30),
        show_saccades=False,
    )
    markers = [t for t in figure.data if "markers" in str(t.mode)]
    assert len(markers) == 2
    for trace in markers:
        assert np.isfinite(trace.marker.size).all()
        assert trace.marker.size[1] == 20


def test_dataset_qualification_cannot_claim_a_literal_reader():
    words, fixations = synthetic.load_synthetic_data()
    trial = fixations.trial_id.iloc[0]
    figure = api.compare_scanpaths(
        words.assign(participant_id="Study · P"),
        fixations.assign(participant_id="Study · P"),
        ("Study · P", trial),
        ("P", trial),
        words_b=words.assign(participant_id="P"),
        fixations_b=fixations.assign(participant_id="P", x=fixations.x + 1000),
        dataset_b="Study",
        layout="side_by_side",
        show_saccades=False,
    )
    markers = [trace for trace in figure.data if "markers" in str(trace.mode)]
    assert [list(trace.x) for trace in markers] == [
        list(fixations.x),
        list(fixations.x + 1000),
    ]


def test_only_a_real_cut_on_any_path_discloses_a_subset():
    words, fixations = synthetic.load_synthetic_data()
    a = str(fixations.participant_id.iloc[0]), str(fixations.trial_id.iloc[0])

    def comparison(window):
        return api.compare_scanpaths(
            words,
            fixations,
            a,
            a,
            extra_scanpaths=[api.CompareScanpath(trial=a, fixation_index_range=window)],
            show_saccades=False,
        )

    short = comparison((2, 3))
    assert [len(t.x) for t in short.data if "markers" in str(t.mode)] == [9, 9, 2]
    assert "fixation subset" in short.layout.meta["illustration_reasons"]
    assert "fixation subset" not in (comparison((1, 100)).layout.meta or {}).get(
        "illustration_reasons", []
    )


def test_multipart_guard_includes_the_later_slots():
    words, fixations = synthetic.load_synthetic_data()
    a = str(fixations.participant_id.iloc[0]), str(fixations.trial_id.iloc[0])
    extra = fixations.assign(screen_id=["first", *(["second"] * (len(fixations) - 1))])
    with pytest.raises(ValueError, match="Scanpath C .* spans 2 screens"):
        plots.make_comparison_figure(
            comparison_frame(words, words, words),
            comparison_frame(fixations, fixations, extra),
            a,
            a,
            extra_trials=[a],
        )
