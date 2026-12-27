"""Gaze samples and fixations on a word-number axis.

A gaze sample is on the word whose box it falls in, and so is a fixation the data
gives no word. Outside every box a row is on none and is not drawn, never moved to
a nearby word.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from scanpath_studio import api, cli
from scanpath_studio.dataio.synthetic import example_import_tables
from scanpath_studio.figures import chart_axes
from scanpath_studio.figures.plots import FigureSettings, make_scanpath_figure
from scanpath_studio.shared.constants import EXAMPLE_CHOICE
from scanpath_studio.shared.session_keys import COMPARE_EXTRA_COUNT
from scanpath_studio.ui import comparisons_tab, controls
from scanpath_studio.ui.tabs import _DrawnReading, _off_words_note, subtab_labels_for
from tests.conftest import APP_SCRIPT, editor_key

ON_WORDS = ("timestamp_ms", "word_id")


@pytest.fixture
def words() -> pd.DataFrame:
    """Three words on one line, with a gap between the second and the third."""
    return pd.DataFrame(
        {
            "participant_id": "p",
            "trial_id": "t",
            "word_id": [4.0, 5.0, 6.0],
            "text": ["one", "two", "three"],
            "x": [100.0, 150.0, 250.0],
            "y": 50.0,
            "width": [50.0, 50.0, 60.0],
            "height": 20.0,
        }
    )


@pytest.fixture
def samples() -> pd.DataFrame:
    """In word 4, on the edge words 4 and 5 share, in the gap, in word 6,
    below the line, and lost."""
    return pd.DataFrame(
        {
            "participant_id": "p",
            "trial_id": "t",
            "x": [110.0, 150.0, 220.0, 300.0, 110.0, np.nan],
            "y": [60.0, 60.0, 60.0, 60.0, 90.0, np.nan],
            "timestamp_ms": [0.0, 2.0, 4.0, 6.0, 8.0, 10.0],
        }
    )


EXPECTED = [4.0, 5.0, np.nan, 6.0, np.nan, np.nan]


def _raw(fig):
    return next((t for t in fig.data if t.name == "Raw gaze"), None)


def test_a_sample_is_on_the_box_it_falls_in_or_on_no_word(words, samples):
    placed = chart_axes.with_sample_words(samples, words)
    np.testing.assert_array_equal(placed["word_id"], EXPECTED)
    assert "word_id" not in samples


@pytest.mark.parametrize(
    "own",
    [
        # Counting from another start, and naming words by text.
        [5.0, 6.0, np.nan, 7.0, 5.0, np.nan],
        ["one", "two", None, "three", "one", None],
    ],
)
def test_a_word_id_the_samples_were_recorded_with_is_not_read(words, samples, own):
    placed = chart_axes.with_sample_words(samples.assign(word_id=own), words)
    np.testing.assert_array_equal(placed["word_id"], EXPECTED)


def test_samples_with_text_word_ids_are_charted_under_redacted_text(words, samples):
    fig = api.plot_scanpath(
        words,
        raw_gaze=samples.assign(word_id=["one", "two", None, "three", "one", None]),
        x_field="timestamp_ms",
        y_field="word_id",
        redact_text=True,
    )
    np.testing.assert_array_equal(_raw(fig).y, EXPECTED)


def test_rows_with_repeated_labels_are_placed_one_by_one(words, samples):
    repeated = samples.set_axis([0, 0, 1, 1, 0, 2])
    for placed in (
        chart_axes.with_sample_words(repeated, words),
        chart_axes.with_fixation_words(repeated, words),
    ):
        np.testing.assert_array_equal(placed["word_id"], EXPECTED)
        assert list(placed.index) == list(repeated.index)


def test_a_fixation_keeps_the_word_the_data_gives_it(words, samples):
    own = samples.assign(word_id=[6.0, np.nan, 5.0, 4.0, 4.0, np.nan])
    assert chart_axes.with_fixation_words(own, words) is own


def test_samples_without_boxes_have_no_word_axis(words, samples):
    own = samples.assign(word_id=4.0)
    bare = words.assign(width=np.nan)
    for none in (words.iloc[:0], bare):
        assert "word_id" not in chart_axes.with_sample_words(own, none)
        assert not chart_axes.raw_axes_available(ON_WORDS, own, none)
        assert not chart_axes.drawable_raw_samples(ON_WORDS, own, None, none)


def test_a_script_is_warned_when_samples_have_no_word_boxes(words, samples):
    with pytest.warns(UserWarning, match="no word boxes for its samples"):
        api.plot_scanpath(
            words.assign(width=np.nan),
            raw_gaze=samples,
            x_field="timestamp_ms",
            y_field="word_id",
        )


def test_samples_are_drawable_when_any_of_them_is_on_a_word(words, samples):
    assert chart_axes.drawable_raw_samples(ON_WORDS, samples, None, words)
    off = samples.iloc[[2, 4, 5]]
    assert not chart_axes.drawable_raw_samples(ON_WORDS, off, None, words)
    # The one sample on a word can come after any number that are on none.
    late = pd.concat([*[off] * 1500, samples.iloc[[0]]], ignore_index=True)
    assert chart_axes.drawable_raw_samples(ON_WORDS, late, None, words)


def test_placing_many_points_does_not_depend_on_the_block(words, samples, monkeypatch):
    from scanpath_studio.analysis import measures

    monkeypatch.setattr(measures, "_POINTS_PER_BLOCK", 2)
    np.testing.assert_array_equal(
        measures.assign_word_ids_single(samples, words), EXPECTED
    )


def test_plot_scanpath_charts_samples_recorded_without_fixations(words, samples):
    fig = api.plot_scanpath(
        words, raw_gaze=samples, x_field="timestamp_ms", y_field="word_id"
    )
    trace = _raw(fig)
    assert list(trace.x) == list(samples["timestamp_ms"])
    np.testing.assert_array_equal(trace.y, EXPECTED)
    assert float(fig.layout.yaxis.dtick).is_integer()
    assert "Word #: %{y}<br>" in trace.hovertemplate


def test_fixations_imported_without_word_ids_are_placed_by_the_same_rule():
    words, fixations = api.load_scanpath_data(
        *example_import_tables(), names="canonical"
    )
    assert fixations["word_id"].isna().all()
    samples = fixations[["participant_id", "trial_id", "x", "y", "timestamp_ms"]]
    fig = api.plot_scanpath(
        words, fixations, raw_gaze=samples, x_field="order_in_trial", y_field="word_id"
    )
    drawn = next(t for t in fig.data if t.name == "Fixations")
    assert np.isfinite(np.asarray(drawn.y, dtype=float)).any()
    chart = api.plot_scanpath(
        words, fixations, raw_gaze=samples, x_field="timestamp_ms", y_field="word_id"
    )
    fixation_words = next(t for t in chart.data if t.name == "Fixations").y
    np.testing.assert_array_equal(_raw(chart).y, fixation_words)
    assert chart_axes.drawable_fixations(("order_in_trial", "word_id"), fixations) is (
        False
    )
    assert chart_axes.drawable_fixations(
        ("order_in_trial", "word_id"), fixations, words
    )


TRIAL = ("l37_273", "l37_273_2_2_2_Adv")
OTHER = ("l7_183", "l7_183_2_2_2_Adv")


@pytest.fixture(scope="module")
def demo():
    words, fixations = api.load_sample_data(names="canonical")
    return words, fixations, api.load_sample_raw_gaze(names="canonical")


def test_samples_agree_with_the_trackers_word_during_each_fixation(demo):
    """The sample data's fixations carry the tracker's own word. The samples
    recorded during a fixation are, mostly, on that word."""
    words, fixations, raw = demo

    def reading(frame):
        return frame[
            (frame.participant_id == TRIAL[0])
            & (frame.trial_id == TRIAL[1])
            & (frame.screen_id == "Paragraph")
        ]

    samples = chart_axes.with_sample_words(reading(raw), reading(words))
    agree = []
    for fixation in reading(fixations).dropna(subset=["word_id"]).itertuples():
        during = samples.timestamp_ms.between(
            fixation.timestamp_ms, fixation.timestamp_ms + fixation.duration_ms
        )
        agree.append(samples.word_id[during].median() == fixation.word_id)
    assert len(agree) > 50
    assert np.mean(agree) > 0.9


def test_the_comparison_places_each_readings_samples_on_its_own_words(demo):
    words, fixations, raw = demo
    fig = api.compare_scanpaths(
        words,
        fixations,
        TRIAL,
        OTHER,
        raw_gaze=raw,
        screen="Paragraph",
        screen_b="Paragraph",
        x_field=chart_axes.ELAPSED,
        y_field="word_id",
    )
    clouds = [t for t in fig.data if (t.name or "").endswith("raw gaze")]
    assert len(clouds) == 2
    assert all(np.isfinite(np.asarray(t.y, dtype=float)).sum() > 100 for t in clouds)


def test_render_charts_samples_by_word_number(monkeypatch):
    figures = []
    monkeypatch.setattr(api, "save_figure", lambda fig, path, **_: figures.append(fig))
    cli.main(
        [
            *("render", "--sample", "--sample-raw-gaze", "-p", TRIAL[0]),
            *("-t", TRIAL[1], "--screen", "Paragraph", "-o", "unused.png"),
            *("--x-field", chart_axes.ELAPSED, "--y-field", "word_id"),
        ]
    )
    assert np.isfinite(np.asarray(_raw(figures[0]).y, dtype=float)).sum() > 1000


def test_the_word_axis_is_offered_only_where_samples_can_have_a_word(words, samples):
    empty = pd.DataFrame()
    assert "word_id" in controls.numeric_field_options(empty, samples, words)
    assert "word_id" not in controls.numeric_field_options(empty, samples, None)
    bare = words.assign(width=np.nan)
    assert "word_id" not in controls.numeric_field_options(empty, samples, bare)


def test_the_app_charts_samples_by_word_from_the_menu_and_from_a_link():
    at = AppTest.from_file(APP_SCRIPT, default_timeout=60)
    at.query_params.update(participant=TRIAL[0], trial_id=TRIAL[1], screen="Paragraph")
    at.run()
    at.selectbox(key="_plot_axis_preset").set_value(
        "Word number over recorded time"
    ).run()
    assert not at.exception
    assert at.session_state["global_show_raw_gaze"]
    assert at.selectbox(key=editor_key(at, "global_y_field")).value == "word_id"
    said = [c.value for c in at.caption]
    assert (
        "Each gaze sample is on the word whose box it falls in. "
        "Those outside every word box are not drawn." in said
    )
    # 38 of the screen's samples are off the text or lost; the rest are drawn.
    assert "38 of 18,583 gaze samples are on no word and are not drawn." in said

    link = AppTest.from_file(APP_SCRIPT, default_timeout=60)
    link.query_params.update(
        screen="Paragraph",
        x_field=chart_axes.ELAPSED,
        y_field="word_id",
        show_raw_gaze="1",
    )
    link.run()
    assert not link.exception
    assert link.selectbox(key="_plot_axis_preset").value == "Word number over time"
    assert not link.toggle(key=editor_key(link, "global_show_raw_gaze")).disabled


def _example(**state) -> AppTest:
    """The example study, whose tables carry no Word ID, by word number."""
    at = AppTest.from_file(APP_SCRIPT, default_timeout=60)
    at.session_state["data_source_choice"] = EXAMPLE_CHOICE
    at.session_state["single_animate"] = False
    at.session_state["global_x_field"] = "timestamp_ms"
    at.session_state["global_y_field"] = "word_id"
    at.session_state["global_show_raw_gaze"] = True
    for key, value in state.items():
        at.session_state[key] = value
    at.run()
    assert not at.exception
    return at


@pytest.mark.parametrize(
    "state", [{}, {"single_compare_toggle": True, COMPARE_EXTRA_COUNT: 1}]
)
def test_the_app_says_which_fixations_and_samples_it_put_on_words(state):
    said = [c.value for c in _example(**state).caption]
    assert (
        "Each fixation without a Word ID and each gaze sample is on the word whose "
        "box it falls in. Those outside every word box are not drawn." in said
    )
    assert any(
        "gaze samples" in c and c.endswith("are on no word and are not drawn.")
        for c in said
    )


def test_the_comparisons_tab_places_fixations_as_the_main_plot_does(monkeypatch):
    drawn = []
    panel_figure = comparisons_tab.panel_figure

    def record(words, fixations, options):
        drawn.append((options["y_field"], fixations["word_id"]))
        return panel_figure(words, fixations, options)

    monkeypatch.setattr(comparisons_tab, "panel_figure", record)
    subtab = next(
        label
        for label in subtab_labels_for(simple=False, line_assignment=False)
        if label.endswith("Comparisons")
    )
    _example(single_subtab=subtab)
    assert drawn
    assert all(field == "word_id" and ids.notna().any() for field, ids in drawn)


def _settings(x_field: str) -> FigureSettings:
    return FigureSettings(
        canvas_width=400,
        canvas_height=100,
        base_font_size=12,
        x_field=x_field,
        y_field="word_id",
        show_raw_gaze=True,
    )


def test_the_count_includes_a_reading_with_every_sample_off_the_words(words, samples):
    """B's samples miss every word, so the figure has no trace of them."""
    off = samples.assign(y=400.0)
    fig = make_scanpath_figure(
        words, pd.DataFrame(), settings=_settings("timestamp_ms"), raw_gaze=samples
    )
    drawn = [
        _DrawnReading(words, pd.DataFrame(), rows) for rows in (samples, off, None)
    ]
    assert (
        _off_words_note(fig, _settings("timestamp_ms"), drawn)
        == "9 of 12 gaze samples are on no word and are not drawn."
    )


def test_the_count_leaves_out_fixations_the_other_axis_cannot_place(words, samples):
    pupils = samples.assign(pupil_area=900.0)
    fixations = samples.assign(order_in_trial=range(1, 7), duration_ms=200.0)
    settings = _settings("pupil_area")
    fig = make_scanpath_figure(words, fixations, settings=settings, raw_gaze=pupils)
    note = _off_words_note(fig, settings, [_DrawnReading(words, fixations, pupils)])
    assert note == "3 of 6 gaze samples are on no word and are not drawn."


def test_the_caption_leaves_out_fixations_the_other_axis_cannot_place():
    at = _example(global_x_field="pupil_area")
    said = [c.value for c in at.caption]
    assert (
        "Each gaze sample is on the word whose box it falls in. "
        "Those outside every word box are not drawn." in said
    )
