"""Regressions where the selected screen and its whole reading differ."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from scanpath_studio import api
from scanpath_studio.analysis.aggregation import MEASURES, cohort_word_profile
from scanpath_studio.dataio import data
from scanpath_studio.figures import chart_axes, overlay, plots
from scanpath_studio.figures.corpus_figures import make_word_profile_figure
from scanpath_studio.ui import data_panel, tabs
from scanpath_studio.ui.viz_history import Design, Edit
from tests.test_api_compare import _fixations, _words


@pytest.mark.parametrize(
    ("column", "value", "reason"),
    [
        ("screen_id", "Questions", "Different screens"),
        ("text", "new", "Different words"),
        ("x", 125.0, "Different word positions"),
        ("text_id", "other", "Different texts"),
    ],
)
def test_shared_stimulus_caveat_survives_rendering(column, value, reason):
    a, b = ("a", "1"), ("b", "2")
    left, right = (_words(*key).assign(screen_id="Paragraph") for key in (a, b))
    if column in {"screen_id", "text_id"}:
        right[column] = value
    else:
        right.loc[0, column] = value
    for table in (left, right):
        table["text"] = table["text"].astype("category")
    fa, fb = (_fixations(*key) for key in (a, b))
    if column in {"screen_id", "text_id"}:
        fa[column] = left[column]
        fb[column] = right[column]
    settings = {"canvas_width": 800, "canvas_height": 600, "base_font_size": 14}
    replay = plots.make_scanpath_animation(
        left, fa, words_b=right, fixations_b=fb, settings=settings
    )
    assert reason in replay.layout.annotations[-1].text
    assert "Word layer from A" in replay.layout.annotations[-1].text
    assert reason in replay.to_html(include_plotlyjs=False)
    words, fix = pd.concat([left, right]), pd.concat([fa, fb])
    shared = plots.make_comparison_figure(
        words, fix, a, b, settings=settings, layout="overlay", compare_stimulus="b"
    )
    assert reason in shared.layout.annotations[-1].text
    assert "Word layer from B" in shared.layout.annotations[-1].text
    split = plots.make_comparison_figure(
        words, fix, a, b, settings=settings, layout="side_by_side"
    )
    assert reason not in split.to_json()


def test_matching_words_ignore_measurements_and_input_order():
    a = _words("a", "1")
    b = _words("b", "2").iloc[::-1].assign(duration_ms=720)
    assert overlay.mismatch([(a, None), (b, None)]) is None


def test_missing_word_text_matches_only_another_missing_value():
    a, b = _words("a", "1"), _words("b", "2")
    for frame in (a, b):
        frame["text"] = frame["text"].astype("string")
        frame.loc[0, "text"] = pd.NA
    assert overlay.mismatch([(a, None), (b, None)]) is None
    b.loc[0, "text"] = "the"
    assert overlay.mismatch([(a, None), (b, None)]) == "Different words"


def test_heatmap_reference_and_custom_background_are_independent_of_overlay_text():
    pages = [(_words("a", "1"), None), (_words("b", "2", x0=400), None)]
    settings = plots.FigureSettings(
        canvas_width=800,
        canvas_height=600,
        base_font_size=14,
        show_words=False,
        show_word_labels=False,
        show_heatmap=True,
        compare_stimulus="b",
        background_image="data:image/png;base64,abc",
    )
    note = overlay.warning(pages, settings, replay=False)
    assert "Heatmap boxes from A" in note and "Word layer" not in note
    assert "Custom background" in note and "from B" not in note
    file_page = settings.with_overrides(background_image="a.png")
    assert "Background from B" not in overlay.warning(pages, file_page, replay=False)


def test_raw_gaze_only_comparison_warns_on_different_screens():
    samples = _fixations("p", "t").assign(
        screen_id="Paragraph", canvas_width=800, canvas_height=600
    )
    other = samples.assign(screen_id="Questions")
    replay = api.animate_scanpath(raw_gaze=samples, raw_gaze_b=other, dataset_b="Other")
    note = replay.layout.annotations[-1].text
    assert "Different screens" in note and "Word layer" not in note
    assert "Paragraph" not in note and "Questions" not in note


def test_window_clock_agrees_with_the_api_and_has_its_own_cache_key():
    fix = _fixations("p", "t")
    words = _words("p", "t")
    window = tabs._slice_fix_range(fix, (2, 3))
    assert tabs._figure_input_key(words, window, {}) != tabs._figure_input_key(
        words, fix.iloc[1:], {}
    )
    replay = api.animate_scanpath(
        words,
        fix,
        participant="p",
        trial="t",
        fix_index_range=(2, 3),
        canvas_size=(800, 600),
    )
    assert replay.layout.sliders[0].currentvalue.prefix == "Window time "


def test_multipart_onset_survives_a_later_window():
    fix = _fixations("p", "t").assign(
        timestamp_ms=[63.0, 5835.0, 6085.0], screen_id=["Title", "Body", "Body"]
    )
    body = chart_axes.with_origin(fix).iloc[1:]
    table = data_panel.fixation_table(body, pd.DataFrame())
    assert table["Screen (ms)"].tolist() == [0, 250]
    assert table["Trial (ms)"].tolist() == [5772, 6022]
    assert table["Recorded timestamp (ms)"].tolist() == [5835, 6085]
    window = tabs._slice_fix_range(body, (3, 3))
    detail = data_panel._detail(
        data_panel.PANEL_FIXATIONS,
        data_panel.fixation_table(window, pd.DataFrame()),
        [0],
    )
    assert "250 ms on this screen" in detail and "6,022 ms into the trial" in detail
    assert plots.animation_timeline_summary([body], 1)["time_scope"] == "Screen"
    assert plots.animation_timeline_summary([window], 1)["time_scope"] == "Window"


def test_replay_uses_trial_for_single_screen_and_names_a_mixed_clock():
    fix = _fixations("p", "1")
    gaze = fix[["x", "y", "timestamp_ms"]].copy()
    gaze["timestamp_ms"] -= 25
    assert (
        plots.animation_timeline_summary([], 1, raw_gaze_list=[gaze])["time_scope"]
        == "Trial"
    )
    assert (
        plots.animation_timeline_summary([fix], 1, raw_gaze_list=[gaze])["time_scope"]
        == "Replay"
    )


def test_position_counts_include_only_matching_word_fallbacks():
    fix = _fixations("p", "t").assign(x=np.nan, word_id=[0, 1, 17])
    assert (
        data.position_summary(fix) == "3 fixations imported · 0 have usable positions"
    )
    filled = data.fill_fixation_xy_from_words(fix, _words("p", "t"))
    assert (
        data.position_summary(filled)
        == "3 fixations imported · 2 have usable positions"
    )
    assert data.position_summary(filled.iloc[:2]) is None
    assert len(filled) == 3


def test_measured_zero_and_unavailable_spread_have_different_exports():
    words = pd.concat([_words("a", "1"), _words("b", "2")]).assign(
        total_fixation_duration_ms=120.0
    )
    for count in (1, 2):
        profile = cohort_word_profile(
            words.iloc[: 3 * count], "text_id", "t1", MEASURES["tfd"]
        )
        assert profile["n"].eq(count).all()
        fig = make_word_profile_figure(
            {"All": profile},
            measure_label="Total",
            canvas_width=800,
            base_font_size=14,
            font_family="Arial",
        )
        assert fig.data[-1].y[0] == 120
        assert list(fig.data[-1].text) == [count] * 3
        if count == 1:
            assert profile[["lo", "hi"]].isna().all().all()
            assert "spread unavailable" in fig.layout.title.text
            assert not any(t.fill for t in fig.data)
        else:
            assert profile[["lo", "hi"]].eq(120).all().all()
            assert "SD band" in fig.layout.title.text


def test_history_uses_names_in_both_directions():
    before = {"global_x_field": "order_in_trial", "global_y_field": chart_axes.ELAPSED}
    after = {"global_x_field": chart_axes.ELAPSED, "global_y_field": "x"}
    change = Edit(
        before, after, (Design("custom"), Design("gaze_over_time")), (False, False)
    )
    assert (
        change.action_label(redo=False)
        == "Undo Gaze over time, restore Elapsed time by fixation index"
    )
    assert change.action_label(redo=True) == "Redo Gaze over time"
    axis = Edit(
        {"global_x_field": chart_axes.ELAPSED},
        {"global_x_field": "x"},
        (Design(), Design()),
        (False, False),
    )
    assert chart_axes.ELAPSED_LABEL in axis.action_label(redo=False)
