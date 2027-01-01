"""Tests for the headless programmatic API (scanpath_studio.api)."""

import dataclasses
import inspect

import pandas as pd
import plotly.graph_objects as go
import pytest
import streamlit

import scanpath_studio as sps
from scanpath_studio import api
from scanpath_studio.analysis import alignment
from scanpath_studio.dataio import caller_frames
from scanpath_studio.dataio import data as data_module
from scanpath_studio.figures import figure_defaults, figure_style, plots, rail_settings
from scanpath_studio.shared import constants
from scanpath_studio.ui import controls
from tests.synthetic_data import (
    EXPECTED,
    make_synthetic_fixations,
    make_synthetic_words,
)


def _paragraph(frame: pd.DataFrame) -> pd.DataFrame:
    """The Paragraph screen's rows of the demo's multi-screen readings."""
    return frame[frame["screen_id"] == "Paragraph"]


@pytest.fixture(scope="module")
def sample():
    """The bundled demo's Paragraph screens, normalized, loaded once per module.

    Each demo reading spans several screens and an unnamed screen draws the
    first; these tests are about the paragraph, so it is the only screen left.
    """
    words, fixations = sps.load_sample_data(names="canonical")
    return _paragraph(words), _paragraph(fixations)


def test_load_sample_data_is_normalized(sample):
    words, fixations = sample
    for col in ("participant_id", "trial_id", "x", "y", "text"):
        assert col in words.columns
    for col in ("participant_id", "trial_id", "x", "y", "duration_ms"):
        assert col in fixations.columns


def test_top_level_exports():
    for name in (
        "load_scanpath_data",
        "load_sample_data",
        "list_trials",
        "compute_word_metrics",
        "plot_scanpath",
        "animate_scanpath",
        "save_figure",
        "save_figure_layers",
    ):
        assert callable(getattr(sps, name))
    with pytest.raises(AttributeError):
        sps.does_not_exist


def test_list_trials(sample):
    combos = sps.list_trials(*sample)
    assert list(combos.columns) == ["participant_id", "trial_id"]
    assert len(combos) > 1
    assert not combos.duplicated().any()


def test_load_scanpath_data_from_files(tmp_path):
    words_raw, fix_raw = data_module.load_sample_data()
    words_path = tmp_path / "ia.csv"
    fix_path = tmp_path / "fixations.csv"
    words_raw.to_csv(words_path, index=False)
    fix_raw.to_csv(fix_path, index=False)

    words, fixations = sps.load_scanpath_data(words_path, fix_path, names="canonical")
    assert "trial_id" in words.columns
    assert "duration_ms" in fixations.columns


def test_load_scanpath_data_missing_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        sps.load_scanpath_data(
            tmp_path / "nope.csv", tmp_path / "nope2.csv", names="canonical"
        )


def test_load_scanpath_data_resolves_stimulus_images(tmp_path, sample_words_df):
    expected = set()
    for participant in sample_words_df["participant_id"].astype(str).unique():
        image = tmp_path / f"{participant}.png"
        image.write_bytes(b"png")
        expected.add(str(image.resolve()))
    words = sample_words_df.copy()

    normalized, _ = sps.load_scanpath_data(
        words=words,
        image_root=tmp_path,
        image_pattern="{participant_id}.png",
        names="canonical",
    )

    assert set(normalized["image_path"]) == expected


def test_load_scanpath_data_rejects_image_pattern_escape(tmp_path, sample_words_df):
    with pytest.raises(ValueError, match="outside the selected folder"):
        sps.load_scanpath_data(
            words=sample_words_df,
            image_root=tmp_path,
            image_pattern="../{text_id}.png",
            names="canonical",
        )


def test_load_scanpath_data_bad_schema():
    junk = pd.DataFrame({"a": [1], "b": [2]})
    with pytest.raises(ValueError, match="column mapping problems"):
        sps.load_scanpath_data(junk, junk, names="canonical")


# --------------------------------------------------------------------------
# An un-inferrable table has to say WHICH canonical field failed, which column
# names were tried, and what to pass instead.
# --------------------------------------------------------------------------


def test_words_schema_error_names_field_candidates_and_columns():
    words = pd.DataFrame(
        {"subject": ["s1"], "para": [1], "word": ["the"], "start_x": [10]}
    )
    with pytest.raises(ValueError, match="Words column mapping problems") as excinfo:
        sps.load_scanpath_data(words=words, names="canonical")
    message = str(excinfo.value)

    # The canonical field, its schema key, and the exact candidates tried.
    assert "Trial ID (word_schema key 'trial'): no column matched" in message
    assert "Looked for: unique_trial_id, trial_id" in message
    assert "Word ID (word_schema key 'word_id')" in message
    # The either/or box requirement names which keys each convention still needs.
    # `start_x` is a literal `left` candidate (exact pass) *and*, since it is
    # the only column carrying the whole token "x", the whole-token second
    # pass also hands it to `x` — one column resolving two canonical fields,
    # as `top_left_x` can. So only y/width/height and
    # right/top/bottom are left missing from either convention.
    assert (
        "need either (x, y, width, height) or (left, right, top, bottom) — "
        "(x, y, width, height) is missing y, width, height; "
        "(left, right, top, bottom) is missing right, top, bottom." in message
    )
    # What auto-detection *did* find, and the table it was looking at.
    assert (
        "Fields that did resolve: text='word', x='start_x', left='start_x'" in message
    )
    assert (
        "Columns present in the words table (4): subject, para, word, start_x"
        in message
    )
    # A copy-pasteable override that keeps the columns already resolved — the
    # x/y/width/height convention is suggested since it has fewer gaps.
    assert (
        "word_schema={'trial': '<column>', 'word_id': '<column>', "
        "'x': 'start_x', 'y': '<column>', 'width': '<column>', "
        "'height': '<column>'}" in message
    )
    assert "api.propose_schema(df, 'words')" in message


def test_fixations_schema_error_names_field_candidates_and_columns():
    fixations = pd.DataFrame({"participant_id": ["s1"], "fix_dur": [210]})
    with pytest.raises(
        ValueError, match="Fixations column mapping problems"
    ) as excinfo:
        sps.load_scanpath_data(fixations=fixations, names="canonical")
    message = str(excinfo.value)

    assert "Fixations column mapping problems: missing Trial ID;" in message
    # Duration is optional: a predicted scanpath loads without one.
    assert "missing Duration" not in message
    assert (
        "Fixation location (fixation_schema keys): need either (x, y) or (word_id)"
        in message
    )
    assert "Fields that did resolve: participant='participant_id'" in message
    assert "fixation_schema={'trial': '<column>'" in message


def test_schema_error_truncates_a_wide_table():
    wide = pd.DataFrame({f"col{i}": [0] for i in range(45)})
    with pytest.raises(ValueError, match="Words column mapping problems") as excinfo:
        sps.load_scanpath_data(words=wide, names="canonical")
    message = str(excinfo.value)
    assert "Columns present in the words table (45): col0, " in message
    assert "col39, … (+5 more)" in message
    assert "col40" not in message


def test_words_schema_rejects_a_column_the_table_does_not_have():
    """A typo'd explicit mapping is an error naming the closest column, never
    *silently ignored* — even when the table has a literal `unique_trial_id`
    column to fall back on."""
    words_raw, fix_raw = data_module.load_sample_data()
    assert "unique_trial_id" in words_raw.columns  # a column a fallback could key on
    schema = api.propose_schema(words_raw, "words")
    schema["trial"] = "TRIAL_LABEL"  # a plausible-looking EyeLink name that isn't there
    with pytest.raises(ValueError, match="Words schema maps 1 column name") as excinfo:
        sps.load_scanpath_data(
            words=words_raw, fixations=fix_raw, word_schema=schema, names="canonical"
        )
    message = str(excinfo.value)
    assert "Words schema maps 1 column name the words table doesn't have" in message
    assert "word_schema['trial'] = 'TRIAL_LABEL': no such column" in message
    assert "closest: 'IA_LABEL'" in message
    assert (
        f"Columns present in the words table ({len(words_raw.columns)}): participant_id"
        in message
    )
    assert "api.propose_schema(table, 'words')" in message


def test_fixations_schema_rejects_mapped_columns_and_reports_every_one():
    """Two bad keys → both named, not a bare KeyError."""
    _, fix_raw = data_module.load_sample_data()
    schema = api.propose_schema(fix_raw, "fixations")
    schema["x"] = "GAZE_X"
    schema["y"] = "GAZE_Y"
    with pytest.raises(
        ValueError, match="Fixations schema maps 2 column names"
    ) as excinfo:
        sps.load_scanpath_data(
            fixations=fix_raw, fixation_schema=schema, names="canonical"
        )
    message = str(excinfo.value)
    assert "maps 2 column names the fixations table doesn't have" in message
    assert "fixation_schema['x'] = 'GAZE_X': no such column" in message
    assert "fixation_schema['y'] = 'GAZE_Y': no such column" in message


def test_schema_column_check_accepts_a_composite_trial_mapping():
    """A multi-column (composite) trial id is a list — every element is checked,
    and a valid one loads."""
    words_raw, fix_raw = data_module.load_sample_data()
    schema = api.propose_schema(words_raw, "words")
    schema["trial"] = ["participant_id", "TRIAL_INDEX"]
    # Both tables take the same composite, so each screen's words and fixations
    # name one reading.
    fixation_schema = api.propose_schema(fix_raw, "fixations")
    fixation_schema["trial"] = ["participant_id", "TRIAL_INDEX"]
    words, _fixations = sps.load_scanpath_data(
        words=words_raw,
        fixations=fix_raw,
        word_schema=schema,
        fixation_schema=fixation_schema,
        names="canonical",
    )
    # The demo's reader ids hold a `_` ("l37_273"), escaped inside the
    # composite so it cannot be mistaken for the separator (`data.compose_id`).
    first = str(words_raw["participant_id"].iloc[0])
    assert words["trial_id"].iloc[0].startswith(first.replace("_", "\\_") + "_")
    schema["trial"] = ["participant_id", "TRIAL_NUMBER"]
    with pytest.raises(ValueError, match="Words schema maps 1 column name") as excinfo:
        sps.load_scanpath_data(words=words_raw, word_schema=schema, names="canonical")
    assert "word_schema['trial'] = 'TRIAL_NUMBER': no such column" in str(excinfo.value)


def test_explicit_schema_error_points_at_the_mapping_not_at_detection():
    """With a caller-supplied schema nothing was auto-detected, so the message
    must not claim a column search failed."""
    words_raw, _ = data_module.load_sample_data()
    with pytest.raises(ValueError, match="Words column mapping problems") as excinfo:
        sps.load_scanpath_data(
            words=words_raw,
            word_schema={
                "word_id": "IA_ID",
                "left": "IA_LEFT",
                "right": "IA_RIGHT",
                "top": "IA_TOP",
                "bottom": "IA_BOTTOM",
            },
            names="canonical",
        )
    message = str(excinfo.value)
    assert "Words column mapping problems: missing Trial ID" in message
    assert "Missing from the word_schema you passed:" in message
    assert (
        "Trial ID (word_schema key 'trial'): not set in the word_schema you passed. "
        "Auto-detection (used when word_schema is omitted) looks for: "
        "unique_trial_id, trial_id" in message
    )
    assert "no column matched" not in message
    assert "Fields the word_schema does set: word_id='IA_ID'" in message
    assert "An explicit word_schema replaces auto-detection wholesale" in message


def test_propose_schema_is_the_documented_repair_path():
    """The mapping the error points at actually loads the renamed table."""
    words_raw, fix_raw = data_module.load_sample_data()
    # Renamed to something with no candidate token at all (not "aoi_number" —
    # the whole-token second pass would auto-detect that one via the token
    # "aoi", which is itself a Word ID candidate; see
    # TestPickColumnPrefixSuffixSecondPass in test_data.py).
    renamed = words_raw.rename(columns={"IA_ID": "internal_id"})
    # `IA_ID` was the only Word ID candidate present, so detection fails…
    with pytest.raises(ValueError, match="missing Word ID"):
        sps.load_scanpath_data(words=renamed, fixations=fix_raw, names="canonical")

    schema = api.propose_schema(renamed, "words")
    assert schema["word_id"] is None
    assert schema["trial"] == "unique_trial_id"
    assert schema["left"] == "IA_LEFT"
    schema["word_id"] = "internal_id"
    words, fixations = sps.load_scanpath_data(
        words=renamed, fixations=fix_raw, word_schema=schema, names="canonical"
    )
    assert "word_id" in words.columns
    assert not sps.list_trials(words, fixations).empty


def test_propose_schema_reads_files_and_rejects_unknown_kind(tmp_path):
    words_raw, _ = data_module.load_sample_data()
    path = tmp_path / "ia.csv"
    words_raw.head(20).to_csv(path, index=False)
    assert api.propose_schema(path, "words")["text"] == "IA_LABEL"
    with pytest.raises(ValueError, match="Unknown kind 'word'"):
        api.propose_schema(path, "word")


def test_plotting_rejects_unnormalized_input(sample):
    words, fixations = sample
    with pytest.raises(TypeError, match="must be the normalized pandas DataFrame"):
        sps.list_trials("ia.csv", fixations)
    raw = words.rename(columns={"participant_id": "pid"})
    with pytest.raises(ValueError, match="words frame is not normalized") as excinfo:
        sps.plot_scanpath(raw, fixations)
    message = str(excinfo.value)
    assert "words frame is not normalized" in message
    assert "missing the canonical column(s) participant_id" in message
    assert "load_scanpath_data" in message


def test_plot_scanpath_returns_figure(sample):
    words, fixations = sample
    pid, tid = sps.list_trials(words, fixations).iloc[0]
    trial_words, trial_fixations = data_module.filter_data(
        words, fixations, {"participants": [pid], "trials": [tid]}
    )
    fig = sps.plot_scanpath(
        words, fixations, pid, tid, canvas_size=(2560, 1440), show_word_boxes=True
    )
    assert isinstance(fig, go.Figure)
    # One box shape per word of the trial, plus the plot-border rect — and the
    # duration-size key's reference circles, one per labelled duration.
    key = [a for a in fig.layout.annotations if a.name == "duration_size_key"]
    assert len(fig.layout.shapes) == len(trial_words) + 1 + len(key)
    # One marker per fixation, drawn at the fixation coordinates.
    markers = [t for t in fig.data if t.mode and "markers" in t.mode]
    assert len(markers) == 1
    assert list(markers[0].x) == list(trial_fixations["x"])
    assert list(markers[0].y) == list(trial_fixations["y"])
    # Saccades collapse to ONE trace with None separators (perf contract).
    (saccades,) = [t for t in fig.data if t.name == "saccades"]
    assert len(saccades.x) == 3 * len(trial_fixations) - 3


def test_plot_scanpath_overrides(sample):
    words, fixations = sample
    pid, tid = sps.list_trials(words, fixations).iloc[0]
    default_fig = sps.plot_scanpath(words, fixations, pid, tid)
    fig = sps.plot_scanpath(
        words,
        fixations,
        pid,
        tid,
        show_word_boxes=True,
        show_heatmap=True,
        heatmap_metric="counts",
    )
    assert isinstance(fig, go.Figure)
    # Word boxes drawn: one shape per word on top of the default's (the
    # default is the app's Scanpath design, which has none).
    assert len(fig.layout.shapes) > len(default_fig.layout.shapes or ())


def test_plot_scanpath_saccade_color_by_type(sample):
    # Headless "By type" mode splits the saccades into legended class
    # sub-traces (the classification runs inside make_scanpath_figure, so no
    # pipeline pre-enrichment is needed).
    words, fixations = sample
    pid, tid = sps.list_trials(words, fixations).iloc[0]
    fig = sps.plot_scanpath(
        words, fixations, pid, tid, show_heatmap=False, saccade_color_mode="By type"
    )
    by_type = [t for t in fig.data if t.legendgroup == "saccade_type"]
    assert len(by_type) >= 2
    assert not [t for t in fig.data if t.name == "saccades"]


def test_plot_scanpath_heatmap_log_norm(sample):
    # Log normalization remaps the word-box heatmap tints vs linear.
    words, fixations = sample
    pid, tid = sps.list_trials(words, fixations).iloc[0]

    def box_colors(norm):
        fig = sps.plot_scanpath(
            words,
            fixations,
            pid,
            tid,
            show_fixations=False,
            show_saccades=False,
            show_heatmap=True,
            heatmap_norm=norm,
        )
        return [s.fillcolor for s in fig.layout.shapes if s.layer == "below"]

    lin, log = box_colors("Linear"), box_colors("Log")
    assert lin and lin != log


def test_plot_scanpath_snap_fixations(sample):
    # Snapping moves the fixation markers onto their lines (fewer distinct
    # y — one per text line — than the raw gaze scatter), and only up or down.
    words, fixations = sample
    pid, tid = sps.list_trials(words, fixations).iloc[0]

    def markers(snap, **position):
        fig = sps.plot_scanpath(
            words,
            fixations,
            pid,
            tid,
            show_heatmap=False,
            fixation_snap_to_line=snap,
            **position,
        )
        m = [t for t in fig.data if t.mode and "markers" in t.mode]
        return list(m[0].x), list(m[0].y)

    (raw_x, raw_y), (snap_x, snap_y) = markers(False), markers(True)
    assert len(set(snap_y)) < len(set(raw_y))
    assert snap_x == raw_x
    # From -0.5 (the line's top edge) to 0 (its middle) every fixation moves
    # down (y grows downward on screen), and still not sideways.
    mid_x, mid_y = markers(True, fixation_snap_position=0.0)
    assert mid_x == raw_x
    assert all(b > a for a, b in zip(snap_y, mid_y))


def test_plot_scanpath_axis_field_override(sample):
    # x_field/y_field must not collide with the explicitly passed kwargs and
    # raise "got multiple values for keyword argument".
    words, fixations = sample
    pid, tid = sps.list_trials(words, fixations).iloc[0]
    _, trial_fixations = data_module.filter_data(
        words, fixations, {"participants": [pid], "trials": [tid]}
    )
    fig = sps.plot_scanpath(
        words, fixations, pid, tid, x_field="order_in_trial", show_heatmap=False
    )
    (markers,) = [t for t in fig.data if t.mode and "markers" in t.mode]
    # The markers are plotted against the fixation index, not the gaze x.
    assert list(markers.x) == list(trial_fixations["order_in_trial"])
    assert list(markers.y) == list(trial_fixations["y"])


def test_plot_scanpath_filters_raw_gaze(sample):
    # raw_gaze is filtered to the trial: forwarded unfiltered, it would overlay
    # gaze points from every other trial on the single-trial figure.
    words, fixations = sample
    combos = sps.list_trials(words, fixations)
    pid, tid = combos.iloc[0]
    other_pid, other_tid = combos.iloc[1]
    raw_gaze = pd.DataFrame(
        {
            "participant_id": [pid, pid, other_pid],
            "trial_id": [tid, tid, other_tid],
            # A multi-screen reading draws only the samples of its screen.
            "screen_id": ["Paragraph"] * 3,
            "x": [100.0, 110.0, 5000.0],
            "y": [100.0, 105.0, 5000.0],
            "timestamp_ms": [0, 1, 0],
        }
    )
    fig = sps.plot_scanpath(words, fixations, pid, tid, raw_gaze=raw_gaze)
    raw_traces = [t for t in fig.data if t.name == "Raw gaze"]
    assert raw_traces and len(raw_traces[0].x) == 2


def _fifth_to_twelfth(trial_fixations: pd.DataFrame) -> tuple[int, int]:
    """The ``fixation_index_range`` of a screen's 5th to 12th fixation.

    ``order_in_trial`` counts across the reading's screens, so the paragraph's
    first fixation follows those of the screens before it."""
    first = int(trial_fixations["order_in_trial"].min())
    return first + 4, first + 11


def test_plot_scanpath_fixation_index_range_windows_the_trial(sample):
    """Headless: draw only fixations start..end (1-based, inclusive)."""
    words, fixations = sample
    pid, tid = sps.list_trials(words, fixations).iloc[0]
    _, trial_fixations = data_module.filter_data(
        words, fixations, {"participants": [pid], "trials": [tid]}
    )
    window_range = _fifth_to_twelfth(trial_fixations)
    fig = sps.plot_scanpath(
        words,
        fixations,
        pid,
        tid,
        show_heatmap=False,
        fixation_index_range=window_range,
    )
    (markers,) = [t for t in fig.data if t.mode and "markers" in t.mode]
    window = trial_fixations[trial_fixations["order_in_trial"].between(*window_range)]
    assert len(window) == 8  # both bounds inclusive
    assert list(markers.x) == list(window["x"])
    assert list(markers.y) == list(window["y"])


def test_animate_scanpath_fixation_index_range_windows_the_replay(sample):
    words, fixations = sample
    pid, tid = sps.list_trials(words, fixations).iloc[0]
    _, trial_fixations = data_module.filter_data(
        words, fixations, {"participants": [pid], "trials": [tid]}
    )
    window_range = _fifth_to_twelfth(trial_fixations)
    fig = sps.animate_scanpath(
        words, fixations, pid, tid, fixation_index_range=window_range
    )
    assert len(fig.frames[-1].data[0].x) == 8


def test_non_realtime_animation_is_labeled_as_an_illustration(sample):
    words, fixations = sample
    pid, tid = sps.list_trials(words, fixations).iloc[0]

    fast = sps.animate_scanpath(words, fixations, pid, tid, playback_speed=2.0)
    assert fast.layout.meta["illustration"] is True
    assert "playback speed ×2" in fast.layout.meta["illustration_reasons"]

    realtime = sps.animate_scanpath(words, fixations, pid, tid, playback_speed=1.0)
    assert not (realtime.layout.meta or {}).get("illustration", False)


def test_fixation_index_range_rejects_a_window_that_selects_nothing(sample):
    words, fixations = sample
    pid, tid = sps.list_trials(words, fixations).iloc[0]
    _, trial_fixations = data_module.filter_data(
        words, fixations, {"participants": [pid], "trials": [tid]}
    )
    n = len(trial_fixations)
    first = int(trial_fixations["order_in_trial"].min())
    last = int(trial_fixations["order_in_trial"].max())
    with pytest.raises(ValueError, match="selects no fixations") as excinfo:
        sps.plot_scanpath(
            words, fixations, pid, tid, fixation_index_range=(last + 1, last + 10)
        )
    assert f"has {n} fixations (order_in_trial {first}–{last})" in str(excinfo.value)
    with pytest.raises(ValueError, match="start 12 is after end 5"):
        sps.plot_scanpath(words, fixations, pid, tid, fixation_index_range=(12, 5))
    with pytest.raises(ValueError, match=r"must be a \(start, end\) pair"):
        sps.plot_scanpath(words, fixations, pid, tid, fixation_index_range=20)


@pytest.mark.parametrize(
    "bad",
    [(0, 3), (1.5, 3), (True, 3), (1, float("inf")), ("1.0000000000000000001", 3)],
)
def test_fixation_window_requires_positive_whole_indices(sample, bad):
    from scanpath_studio.figures import view_links
    from scanpath_studio.figures.settings_kinds import read_link_value
    from scanpath_studio.shared.session_keys import (
        COMPARE_FIX_RANGE_PARAM,
        FIX_RANGE_PARAM,
    )

    words, fixations = sample
    pid, tid = sps.list_trials(words, fixations).iloc[0]
    with pytest.raises(ValueError, match="fixation_index_range"):
        sps.plot_scanpath(words, fixations, pid, tid, fixation_index_range=bad)
    with pytest.raises(ValueError, match="fixation_index_range"):
        view_links._fixation_index_range(bad)
    for param in (FIX_RANGE_PARAM, COMPARE_FIX_RANGE_PARAM):
        with pytest.raises(ValueError, match="fixation_index_range"):
            read_link_value(param, ",".join(map(str, bad)))


def test_full_decimal_window_draws_the_original_without_a_subset_label(sample):
    words, fixations = sample
    pid, tid = sps.list_trials(words, fixations).iloc[0]
    _, reading = data_module.filter_data(
        words, fixations, {"participants": [pid], "trials": [tid]}
    )
    order = reading["order_in_trial"]
    full = (f"{bound}.0" for bound in (int(order.min()), int(order.max())))
    figure = sps.plot_scanpath(words, fixations, pid, tid, fixation_index_range=full)
    assert "fixation subset" not in (figure.layout.meta or {}).get(
        "illustration_reasons", []
    )
    original = sps.plot_scanpath(words, fixations, pid, tid)
    assert figure.to_json() == original.to_json()


def test_plot_scanpath_rejects_unnormalized_raw_gaze(sample):
    words, fixations = sample
    pid, tid = sps.list_trials(words, fixations).iloc[0]
    raw = pd.DataFrame({"pid": [pid], "x": [1.0], "y": [2.0]})
    with pytest.raises(ValueError, match="raw_gaze frame is not normalized"):
        sps.plot_scanpath(words, fixations, pid, tid, raw_gaze=raw)


def test_an_unset_fixation_opacity_draws_the_default_in_both_builders(sample):
    """``fixation_opacity=None`` is the option's default in the static figure
    and in the replay alike."""
    from scanpath_studio.figures.figure_style import DEFAULT_FIXATION_OPACITY

    words, fixations = sample
    pid, tid = sps.list_trials(words, fixations).iloc[0]
    static = sps.plot_scanpath(words, fixations, pid, tid, fixation_opacity=None)
    replay = sps.animate_scanpath(words, fixations, pid, tid, fixation_opacity=None)
    drawn = [
        trace.marker.opacity
        for figure in (static, replay)
        for trace in figure.data
        if trace.name in ("Fixations", "Scanpath A")
    ]
    assert drawn == [DEFAULT_FIXATION_OPACITY] * 2


def test_animate_scanpath_rejects_static_only_options(sample):
    # Static-only keys raise a clear ValueError, not an opaque TypeError.
    # (color_by is not one — the replay honours it like the static figure;
    # the heatmap overlay is static-only.)
    words, fixations = sample
    pid, tid = sps.list_trials(words, fixations).iloc[0]
    with pytest.raises(ValueError, match="does not support"):
        sps.animate_scanpath(words, fixations, pid, tid, show_heatmap=True)


#: The replay has no heatmap.
_REPLAY_DRAWS_NOT = {
    "show_heatmap_colorbar": False,
    "heatmap_colorbar_length": 0.5,
    "heatmap_colorbar_orientation": "Horizontal",
    "heatmap_colorbar_thickness": 10,
    "heatmap_colorbar_tickangle": 45,
    "heatmap_colorbar_tickfont_size": 9,
}


@pytest.mark.parametrize("option", sorted(_REPLAY_DRAWS_NOT))
def test_animate_scanpath_rejects_the_style_of_layers_it_does_not_draw(sample, option):
    """An option that would change nothing in the replay is refused by name,
    and is not listed among the replay's options."""
    words, fixations = sample
    pid, tid = sps.list_trials(words, fixations).iloc[0]
    assert option not in sps.figure_options("animation")
    with pytest.raises(ValueError, match=f"does not support: {option}"):
        sps.animate_scanpath(
            words, fixations, pid, tid, **{option: _REPLAY_DRAWS_NOT[option]}
        )


def test_resolve_trial_default_first(sample):
    words, fixations = sample
    combos = sps.list_trials(words, fixations)
    pid, tid = caller_frames.resolve_trial(
        words, fixations, None, None, default_first=True
    )
    assert (pid, tid) == tuple(combos.iloc[0])
    # default_first never excuses a nonexistent id.
    with pytest.raises(ValueError, match="No trial matches"):
        caller_frames.resolve_trial(
            words, fixations, None, "no_such_trial", default_first=True
        )


def test_dir_lists_lazy_exports():
    assert "plot_scanpath" in dir(sps)


def test_plot_scanpath_ambiguous_raises(sample):
    with pytest.raises(ValueError, match="Ambiguous"):
        sps.plot_scanpath(*sample)


def test_plot_scanpath_unknown_trial_raises(sample):
    with pytest.raises(ValueError, match="No trial matches"):
        sps.plot_scanpath(*sample, participant="nobody", trial="nothing")


def test_unknown_participant_message_lists_ids_and_close_matches(sample):
    words, fixations = sample
    pid = str(sps.list_trials(words, fixations)["participant_id"].iloc[0])
    with pytest.raises(ValueError, match="No trial matches") as excinfo:
        sps.plot_scanpath(words, fixations, participant=pid.upper() + "x")
    message = str(excinfo.value)
    assert "that participant id is not in the data" in message
    assert f"Available: {pid!r}" in message
    assert f"Closest: {pid!r}" in message


def test_unknown_trial_within_participant_names_the_participant(sample):
    words, fixations = sample
    pid, tid = sps.list_trials(words, fixations).iloc[0]
    with pytest.raises(ValueError, match="No trial matches") as excinfo:
        sps.plot_scanpath(words, fixations, participant=pid, trial="no_such_trial")
    message = str(excinfo.value)
    assert f"participant {str(pid)!r} has " in message
    assert "none of them 'no_such_trial'" in message
    assert f"Available: {str(tid)!r}" in message


def test_ambiguous_message_says_which_argument_is_missing(sample):
    words, fixations = sample
    combos = sps.list_trials(words, fixations)
    pid = combos["participant_id"].iloc[0]
    n_for_pid = int((combos["participant_id"] == pid).sum())
    with pytest.raises(ValueError, match="Ambiguous selection") as excinfo:
        sps.plot_scanpath(words, fixations, participant=pid)
    message = str(excinfo.value)
    assert f"Ambiguous selection: {n_for_pid} trials match" in message
    assert f"Participant {str(pid)!r} has {n_for_pid} trials — pass trial= too." in (
        message
    )
    assert f"lists all {len(combos)} trials" in message


def test_plot_scanpath_unknown_option_suggests_the_real_one(sample):
    words, fixations = sample
    pid, tid = sps.list_trials(words, fixations).iloc[0]
    with pytest.raises(TypeError) as excinfo:
        sps.plot_scanpath(words, fixations, pid, tid, show_saccade=True)
    message = str(excinfo.value)
    assert "plot_scanpath() got an unexpected keyword argument" in message
    assert "'show_saccade' (did you mean 'show_saccades'" in message
    assert "figure_options()" in message


def test_figure_options_cover_every_builder_keyword():
    """`figure_options` is the parameter reference — it must be complete."""
    static = api.figure_options()
    assert set(static) == set(figure_defaults.STATIC_FIGURE_PARAMS)
    assert static["show_heatmap"] is False  # the app's Scanpath design
    assert static["show_word_boxes"] is False  # overrides the builder's True
    assert static["heatmap_style"] == "Word boxes"  # builder default, no override
    animation = api.figure_options("animation")
    assert set(animation) == set(figure_defaults.ANIMATION_FIGURE_PARAMS)
    # The animation builder has no heatmap; the static one has no second scanpath.
    assert "show_heatmap" not in animation
    assert "fixations_b" in animation
    with pytest.raises(ValueError, match="Unknown kind 'gif'"):
        api.figure_options("gif")


def test_figure_options_returns_independent_mutable_defaults():
    options = api.figure_options()
    options["word_hover_fields"].append("caller_only")

    assert "caller_only" not in api.figure_options()["word_hover_fields"]
    assert "caller_only" not in api.CANONICAL_FIGURE_DEFAULTS["word_hover_fields"]


def test_figure_settings_validate_and_override_without_mutating():
    settings = plots.FigureSettings.from_mapping(
        {
            "canvas_width": 800,
            "canvas_height": 600,
            "base_font_size": 18,
            "show_saccades": False,
            "fixation_color": "#123456",
        }
    )
    changed = settings.with_overrides(show_saccades=True)

    assert settings.show_saccades is False
    assert changed.show_saccades is True
    assert changed.fixation_color == "#123456"
    with pytest.raises(TypeError, match="Unknown figure setting"):
        settings.with_overrides(show_saccade=True)


def test_the_animation_builder_takes_the_two_scanpath_options():
    """The co-animation's overlay extras are animation-only options. (The docs'
    option table is generated from `figure_options()`, so it needs no test of
    its own; see tests/test_docs_support.py.)"""
    static = set(api.figure_options())
    animation = set(api.figure_options("animation"))
    assert {"words_b", "fixations_b", "label_a", "label_b", "show_legend"} <= (
        animation - static
    )


def test_canonical_defaults_supply_every_required_builder_argument():
    """The public builder exposes one settings seam, not rendering parameters."""
    signature = inspect.signature(plots.make_scanpath_figure)
    assert list(signature.parameters) == [
        "words",
        "fixations",
        "settings",
        "raw_gaze",
        "overrides",
    ]
    required_settings = {
        field.name
        for field in dataclasses.fields(plots.FigureSettings)
        if field.default is dataclasses.MISSING
    }
    assert required_settings == {"canvas_width", "canvas_height", "base_font_size"}


def _app_figure_defaults(words, fixations, monkeypatch):
    """The figure kwargs the app builds for a fresh session.

    ``_seed_viz_state`` / ``_collect_viz_settings`` / ``build_figure_settings``
    are pure, so the app's own defaults can be resolved headlessly with a plain
    dict standing in for ``st.session_state``."""
    monkeypatch.setattr(streamlit, "session_state", {})
    # The sample is the bundled demo, the one dataset the app seeds a highlight
    # on.
    streamlit.session_state["data_source_choice"] = constants.DEMO_CHOICE
    controls._seed_viz_state(fixations, words)
    viz = controls._collect_viz_settings(fixations, words)
    settings = rail_settings.build_figure_settings(
        viz, effective_show_raw_gaze=viz["show_raw_gaze"]
    )
    # tabs.py passes these four outside build_figure_settings: the axis fields
    # from viz_settings, and the text-sizing pair from the Experimental-setup
    # canvas controls (app.render_canvas_controls, which needs a widget
    # host — these are its `setdefault` values).
    settings["x_field"] = viz["x_field"]
    settings["y_field"] = viz["y_field"]
    settings["line_spacing"] = float(figure_style.DEFAULT_LINE_SPACING)
    settings["scale_text_to_boxes"] = True
    return settings


def test_the_rail_carries_every_figure_field_it_hands_on(sample, monkeypatch):
    """`build_figure_settings` draws the builders' default for a field the
    rail's settings lack, so the rail has to carry each of them."""
    words, fixations = sample
    monkeypatch.setattr(streamlit, "session_state", {})
    controls._seed_viz_state(fixations, words)
    viz = controls._collect_viz_settings(fixations, words)
    assert set(rail_settings.VIZ_FIELDS) <= set(viz)


def test_headless_defaults_match_the_app_for_every_non_layer_option(
    sample, monkeypatch
):
    """Exhaustively: a bare `plot_scanpath` renders what the app renders,
    option for option, layers included."""
    words, fixations = sample
    pid, tid = sps.list_trials(words, fixations).iloc[0]
    trial_words, trial_fixations = data_module.filter_data(
        words, fixations, {"participants": [pid], "trials": [tid]}
    )
    app_settings = _app_figure_defaults(trial_words, trial_fixations, monkeypatch)
    headless = api._figure_kwargs({})
    headless.setdefault("show_raw_gaze", False)

    builder_defaults = plots.FigureSettings.defaults(
        figure_defaults.STATIC_FIGURE_PARAMS
    )

    def effective(settings, key):
        """What the builder actually sees: the setting, or its signature default."""
        if key in settings:
            return settings[key]
        return builder_defaults.get(key)

    # Two settings the app spells out and the API leaves to the builder, which
    # fills in the very same values — assert the equivalence instead of the
    # literal objects.
    assert all(
        cat["mode"] == "Off" for cat in app_settings["fixation_flags"].values()
    )  # ≡ fixation_flags=None
    assert app_settings["saccade_type_colors"] == {
        name: figure_style.SACCADE_CLASS_COLORS[name]
        for name in app_settings["saccade_type_colors"]
    }  # ≡ saccade_type_colors=None (plots merges over SACCADE_CLASS_COLORS)
    # The app's Highlight words switch starts off ("None"); the API leaves the
    # style at "Mark text" and highlights nothing by naming no column. With no
    # column on either side the style marks nothing.
    assert app_settings["highlight_style"] == "None"
    assert effective(app_settings, "highlight_column") is None
    assert effective(headless, "highlight_column") is None
    equivalent = {"fixation_flags", "saccade_type_colors", "highlight_style"}

    differing = {
        key
        for key in figure_defaults.STATIC_FIGURE_PARAMS - equivalent
        if effective(app_settings, key) != effective(headless, key)
    }
    # No difference at all — the headless default is the app's Scanpath
    # design, layers included.
    assert differing == set()


def test_the_demo_is_drawn_on_its_recorded_screen():
    """`plot_scanpath` on `load_sample_data()` frames uses the demo's
    2560×1440 screen, as `render --sample` does, not an estimate."""
    words, fixations = sps.load_sample_data()
    pid, tid = sps.list_trials(words, fixations).iloc[0]
    fig = sps.plot_scanpath(words, fixations, pid, tid)
    assert tuple(fig.layout.xaxis.range) == (0, 2560)
    assert tuple(fig.layout.yaxis.range) == (1440, 0)
    # A slice keeps it (pandas carries `attrs` through filtering).
    one = fixations[fixations.iloc[:, 0] == fixations.iloc[0, 0]]
    assert api._recorded_screen(one) == (2560, 1440)


def test_fit_to_monitor_default_frames_the_whole_canvas(sample):
    words, fixations = sample
    pid, tid = sps.list_trials(words, fixations).iloc[0]
    fig = sps.plot_scanpath(
        words, fixations, pid, tid, canvas_size=(2560, 1440), show_heatmap=False
    )
    assert tuple(fig.layout.xaxis.range) == (0, 2560)
    assert tuple(fig.layout.yaxis.range) == (1440, 0)
    cropped = sps.plot_scanpath(
        words,
        fixations,
        pid,
        tid,
        canvas_size=(2560, 1440),
        show_heatmap=False,
        fit_to_monitor=False,
    )
    assert cropped.layout.xaxis.range[0] > 0


def test_animation_shares_the_static_defaults(sample):
    """The replay is the same picture in motion — same opacity, framing, colour."""
    words, fixations = sample
    pid, tid = sps.list_trials(words, fixations).iloc[0]
    anim = sps.animate_scanpath(
        words, fixations, pid, tid, canvas_size=(2560, 1440), show_fixation_index=False
    )
    assert tuple(anim.layout.xaxis.range) == (0, 2560)
    trail = [t for t in anim.data if t.name == "Scanpath A"]
    assert trail and trail[0].marker.opacity == pytest.approx(
        api.CANONICAL_FIGURE_DEFAULTS["fixation_opacity"]
    )


def test_plot_scanpath_drift_correction_snaps_to_line_centers(sample):
    # Parity: the API applies the same drift correction as the app's control.
    words, fixations = sample
    pid, tid = sps.list_trials(words, fixations).iloc[0]
    trial_words, _ = data_module.filter_data(
        words, fixations, {"participants": [pid], "trials": [tid]}
    )
    centers = set(alignment.line_centers(trial_words))

    def marker_ys(**kwargs):
        fig = sps.plot_scanpath(
            words, fixations, pid, tid, show_heatmap=False, **kwargs
        )
        return [
            float(y)
            for trace in fig.data
            if trace.mode and "markers" in trace.mode
            for y in trace.y
            if y is not None
        ]

    raw = marker_ys()
    corrected = marker_ys(drift_correction="cluster")
    assert not set(raw) <= centers  # raw gaze sits off the line centers
    assert set(corrected) <= centers
    assert len(corrected) == len(raw)


def test_plot_scanpath_drift_connectors_and_slice_algorithm(sample):
    words, fixations = sample
    pid, tid = sps.list_trials(words, fixations).iloc[0]
    fig = sps.plot_scanpath(
        words,
        fixations,
        pid,
        tid,
        show_heatmap=False,
        drift_correction="attach",
        drift_connectors=True,
    )
    assert [t for t in fig.data if t.name == "drift"]
    sliced = sps.plot_scanpath(words, fixations, pid, tid, drift_correction="slice")
    assert sliced.data


def test_animate_scanpath_returns_frames(sample):
    words, fixations = sample
    pid, tid = sps.list_trials(words, fixations).iloc[0]
    _, trial_fixations = data_module.filter_data(
        words, fixations, {"participants": [pid], "trials": [tid]}
    )
    fig = sps.animate_scanpath(words, fixations, pid, tid, canvas_size=(2560, 1440))
    assert isinstance(fig, go.Figure)
    assert len(fig.frames) > 1
    # The replay ends on the complete scanpath: the last frame's trail holds
    # every fixation of the trial, in order.
    trail = fig.frames[-1].data[0]
    assert list(trail.x) == list(trial_fixations["x"])
    assert list(trail.y) == list(trial_fixations["y"])


def test_animate_scanpath_autoplay_saves_the_player(sample, tmp_path):
    # The saved HTML replays on the wall-clock player, and autoplay (on by
    # default) is the flag that player reads on load.
    words, fixations = sample
    pid, tid = sps.list_trials(words, fixations).iloc[0]
    fig = sps.animate_scanpath(words, fixations, pid, tid, canvas_size=(2560, 1440))
    html = sps.save_figure(fig, tmp_path / "auto.html").read_text(encoding="utf-8")
    assert "plotly_buttonclicked" in html  # the player, taking over ▶ Play
    assert '"scanpath_autoplay":true' in html
    # Plotly's own auto_play stays off: it would run at its default frame time.
    assert "Plotly.animate('" not in html


def test_animate_scanpath_no_autoplay_saves_paused(sample, tmp_path):
    # autoplay=False → the HTML opens paused; the player is still there,
    # because ▶ Play needs its clock either way.
    words, fixations = sample
    pid, tid = sps.list_trials(words, fixations).iloc[0]
    fig = sps.animate_scanpath(
        words, fixations, pid, tid, canvas_size=(2560, 1440), autoplay=False
    )
    html = sps.save_figure(fig, tmp_path / "paused.html").read_text(encoding="utf-8")
    assert "plotly_buttonclicked" in html
    assert '"scanpath_autoplay":false' in html
    assert "Plotly.animate('" not in html


def test_compute_word_metrics_matches_the_hand_traced_trial():
    """Every measure the API returns on the synthetic ground-truth trial, against
    the values hand-traced in scanpath_studio/dataio/synthetic.py."""
    words = make_synthetic_words()
    fixations = make_synthetic_fixations()
    metrics = sps.compute_word_metrics(words, fixations).set_index("word_id")
    for column in (
        "first_fixation_duration_ms",
        "first_pass_gaze_duration_ms",
        "regression_path_duration_ms",
        "total_fixation_duration_ms",
        "n_fixations",
        "first_pass_skip_flag",
        "regression_in_flag",
        "regression_out_flag",
    ):
        actual = {int(k): v for k, v in metrics[column].items()}
        assert actual == pytest.approx(EXPECTED[column]), column
    assert len(metrics) == len(words)


def test_compute_word_metrics_keeps_precomputed_ia_measures(sample):
    """On an EyeLink IA export the pre-aggregated columns win (no recompute)."""
    words, fixations = sample
    metrics = sps.compute_word_metrics(words, fixations)
    assert len(metrics) == len(words)
    merged = metrics.merge(
        words[["participant_id", "trial_id", "word_id", "total_fixation_duration_ms"]],
        on=["participant_id", "trial_id", "word_id"],
        suffixes=("", "_source"),
    )
    pd.testing.assert_series_equal(
        merged["total_fixation_duration_ms"],
        merged["total_fixation_duration_ms_source"],
        check_names=False,
    )


def test_preprocess_data_disabled_preserves_input_objects(sample):
    words, fixations = sample
    returned_words, returned_fixations, qa = sps.preprocess_data(words, fixations)
    assert returned_words is words
    assert returned_fixations is fixations
    assert qa.empty


def test_analysis_tables_exposes_complete_family(sample):
    words, fixations = sample
    tables = sps.analysis_tables(words, fixations)
    assert {
        "fixations",
        "saccades",
        "word_measures",
        "sentence_measures",
        "trial_summary",
        "reader_summary",
        "characters",
        "cleaning_qa",
    } == set(tables)
    assert not tables["saccades"].empty
    assert not tables["trial_summary"].empty


def test_analysis_tables_computes_no_reading_measures(sample):
    """`word_measures` is the words table as it came — the
    measures the dataset brought — and a words table with none leaves it out."""
    from scanpath_studio.dataio.data import READING_MEASURE_COLUMNS
    from tests.conftest import demo_text_slice

    words, fixations = demo_text_slice(*sample)
    assert sps.analysis_tables(words, fixations)["word_measures"] is words
    bare = words.drop(columns=[c for c in READING_MEASURE_COLUMNS if c in words])
    assert "word_measures" not in sps.analysis_tables(bare, fixations)


@pytest.mark.parametrize("brought", [True, False])
def test_analysis_tables_summaries_match_the_data_page(sample, brought):
    """`analysis_tables`, `trial_summary` / `reader_summary` and the Data
    page build the same summaries, from the per-word measures (brought or
    computed): a words table that brought no measures still gives each reader
    a skip and a regression-in rate, and question accuracy is kept."""
    from scanpath_studio.dataio.data import READING_MEASURE_COLUMNS, frame_fingerprint
    from scanpath_studio.ui.data_page import (
        _c_derived_tables,
    )
    from tests.conftest import demo_text_slice

    words, fixations = demo_text_slice(*sample)
    if not brought:
        words = words.drop(columns=[c for c in READING_MEASURE_COLUMNS if c in words])
    tables = sps.analysis_tables(words, fixations)
    page = _c_derived_tables(
        words,
        fixations,
        pd.DataFrame(),
        frame_fingerprint(words),
        frame_fingerprint(fixations),
        None,
        None,
    )
    readers = tables["reader_summary"]
    assert {"skip_rate", "regression_in_rate", "comprehension_accuracy"} <= set(readers)
    assert "question_correct" in tables["trial_summary"]
    for name, label in (
        ("sentence_measures", "Sentences"),
        ("trial_summary", "Trial summary"),
        ("reader_summary", "Participant summary"),
    ):
        pd.testing.assert_frame_equal(
            pd.DataFrame(tables[name]), pd.DataFrame(page[label])
        )
    pd.testing.assert_frame_equal(
        pd.DataFrame(sps.reader_summary(words, fixations)), pd.DataFrame(readers)
    )
    pd.testing.assert_frame_equal(
        pd.DataFrame(sps.trial_summary(words, fixations)),
        pd.DataFrame(tables["trial_summary"]),
    )


def test_save_figure_html(sample, tmp_path):
    words, fixations = sample
    pid, tid = sps.list_trials(words, fixations).iloc[0]
    fig = sps.plot_scanpath(words, fixations, pid, tid)
    out = sps.save_figure(fig, tmp_path / "fig.html")
    assert out.is_file()
    assert out.stat().st_size > 0


def test_save_figure_bad_extension(sample, tmp_path):
    fig = go.Figure()
    with pytest.raises(ValueError, match=r"written as \.html.*not '\.docx'"):
        sps.save_figure(fig, tmp_path / "fig.docx")


def test_save_figure_refuses_a_static_figure_as_a_replay(tmp_path):
    with pytest.raises(ValueError, match="this figure has no frames"):
        sps.save_figure(go.Figure(), tmp_path / "fig.gif")
    assert not (tmp_path / "fig.gif").exists()


def test_save_figure_refuses_frames_without_a_replay_clock(tmp_path):
    fig = go.Figure(go.Scatter(x=[0], y=[0]), frames=[go.Frame(data=[go.Scatter()])])
    with pytest.raises(ValueError, match="build it with animate_scanpath"):
        sps.save_figure(fig, tmp_path / "fig.mp4")
    assert not (tmp_path / "fig.mp4").exists()


def test_save_figure_forwards_size(tmp_path, monkeypatch):
    """A size enlarges the whole figure: the layout stays, the scale follows."""
    captured = {}
    fig = go.Figure(layout={"width": 960, "height": 540})

    def raster(_figure, *, fmt, **kwargs):
        assert fmt == "png"
        captured.update(kwargs)
        return b"raster"

    monkeypatch.setattr(
        "scanpath_studio.figures.export.render_static_figure_bytes", raster
    )
    sps.save_figure(fig, tmp_path / "fig.png")
    assert captured == {"scale": 2, "width": 960, "height": 540}
    sps.save_figure(fig, tmp_path / "fig.png", width=1920, height=1080)
    assert captured == {"scale": 2, "width": 960, "height": 540}
    sps.save_figure(fig, tmp_path / "fig.png", width=480, scale=3)
    assert captured == {"scale": 1.5, "width": 960, "height": 540}
    # Of another shape, the figure keeps its size against the text in it.
    sps.save_figure(fig, tmp_path / "fig.png", width=1920, height=1200)
    assert captured == {"scale": 2, "width": 960, "height": 600}


def test_save_figure_reports_installed_renderer_readiness_separately(
    tmp_path, monkeypatch
):
    import kaleido
    import plotly.graph_objects as go

    from scanpath_studio.figures import animation_export

    destination = tmp_path / "figure.svg"
    monkeypatch.setattr(animation_export, "chrome_available", lambda: False)
    with pytest.raises(RuntimeError) as missing:
        sps.save_figure(go.Figure(), destination)
    assert animation_export.CHROME_INSTALL_HINT in str(missing.value)
    monkeypatch.setattr(animation_export, "chrome_available", lambda: True)
    monkeypatch.setattr(animation_export, "chromium_browser_path", lambda: "installed")
    monkeypatch.setattr(kaleido, "start_sync_server", lambda **_: None)
    monkeypatch.setattr(kaleido, "stop_sync_server", lambda **_: None)

    def not_ready(*_):
        raise RuntimeError("ReferenceError: kaleido_scopes is not defined")

    monkeypatch.setattr(animation_export, "warm_calc_fig", not_ready)
    with pytest.raises(RuntimeError, match="scripts were ready") as installed:
        sps.save_figure(go.Figure(), destination)
    assert "install Chrome" not in str(installed.value)
    assert not list(tmp_path.iterdir())


def test_save_figure_layers_one_file_per_layer(sample, tmp_path, monkeypatch):
    # Split into per-layer files named <layer>.<fmt>. Stub save_figure to
    # avoid Kaleido/Chrome — we're checking the split + naming, not the render.
    from pathlib import Path

    words, fixations = sample
    pid, tid = sps.list_trials(words, fixations).iloc[0]
    fig = sps.plot_scanpath(
        words, fixations, pid, tid, show_heatmap=True, show_word_boxes=True
    )

    def fake_save(f, path, **kw):
        Path(path).write_text("x", encoding="utf-8")
        return Path(path)

    monkeypatch.setattr(api, "save_figure", fake_save)
    written = api.save_figure_layers(fig, tmp_path / "layers", fmt="svg")
    # Every layer a full scanpath draws is present, each its own file.
    assert {"word_boxes", "fixations", "saccades", "labels", "frame"} <= set(written)
    for layer, path in written.items():
        assert path.name == f"{layer}.svg"
        assert path.is_file()


# ---------------------------------------------------------------------------
# An option naming a column that isn't there raises
# ---------------------------------------------------------------------------
_DEMO_TRIAL = ("l37_273", "l37_273_2_1_1_Ele")


@pytest.mark.parametrize("builder", ["plot_scanpath", "animate_scanpath"])
def test_a_misspelled_color_by_column_raises_with_the_closest(builder):
    """The builder looks the column up and draws a flat colour when it is not
    there, so without this check `color_by="duraton_ms"` would render without
    a word."""
    words, fixations = api.load_sample_data(names="canonical")
    with pytest.raises(ValueError, match="duraton_ms.*Closest: 'duration_ms'"):
        getattr(api, builder)(words, fixations, *_DEMO_TRIAL, color_by="duraton_ms")


def test_a_misspelled_highlight_column_raises():
    words, fixations = api.load_sample_data(names="canonical")
    with pytest.raises(ValueError, match="highlight_column='is_in_aspn'.*is_in_aspan"):
        api.plot_scanpath(words, fixations, *_DEMO_TRIAL, highlight_column="is_in_aspn")


def test_a_comparison_checks_the_column_across_both_readings():
    words, fixations = api.load_sample_data(names="canonical")
    with pytest.raises(ValueError, match="color_by='nosuch'"):
        api.compare_scanpaths(
            words,
            fixations,
            _DEMO_TRIAL,
            ("l7_183", "l7_183_2_1_1_Ele"),
            color_by="nosuch",
        )


def test_the_synthetic_color_by_values_and_the_default_span_are_accepted():
    """`uniform` / `line` are not columns, and the default `is_in_aspan` span
    column is skipped quietly on data that has none — only a *named* column
    that is missing is an error."""
    words, fixations = api.load_sample_data(names="canonical")
    for value in ("(uniform)", "line", "duration_ms"):
        api.plot_scanpath(words, fixations, *_DEMO_TRIAL, color_by=value)
    api.plot_scanpath(words.drop(columns=["is_in_aspan"]), fixations, *_DEMO_TRIAL)
    api.plot_scanpath(words, fixations, *_DEMO_TRIAL, highlight_column=None)


@pytest.mark.parametrize("builder", ["plot_scanpath", "animate_scanpath"])
def test_color_by_line_draws_what_color_by_line_true_draws(builder):
    """`"line"` is the app's own spelling of colouring by text line — the
    *Color fixations by* select offers it and a share link carries
    `color_by=line` — so `color_by="line"` reaches the builders' line branch,
    like `color_by_line=True`, rather than drawing one flat colour."""
    words, fixations = api.load_sample_data(names="canonical")
    build = getattr(api, builder)
    by_value = build(words, fixations, *_DEMO_TRIAL, color_by="line")
    by_flag = build(words, fixations, *_DEMO_TRIAL, color_by_line=True)
    names = [trace.name for trace in by_value.data]
    assert names == [trace.name for trace in by_flag.data]
    assert "Line 1" in names


# ---------------------------------------------------------------------------
# What the docs say is importable from the package root is
# ---------------------------------------------------------------------------
def test_every_documented_api_function_is_importable_from_the_root():
    """docs/api.md: "All functions below are importable from `scanpath_studio`"
    — so every function it lists must be."""
    import re
    from pathlib import Path

    import scanpath_studio as sps
    from scripts.docs_support import expand_corpus_loaders

    page = Path(__file__).resolve().parents[1] / "docs" / "api.md"
    documented = re.findall(
        r"^::: scanpath_studio\.(?:\w+\.)+(\w+)$",
        expand_corpus_loaders(page.read_text(encoding="utf-8")),
        re.MULTILINE,
    )
    assert documented
    missing = [name for name in documented if not hasattr(sps, name)]
    assert missing == []


@pytest.mark.parametrize("name", ["load_text_metadata", "propose_schema"])
def test_the_headless_helpers_are_root_exports(name):
    import scanpath_studio as sps

    assert name in sps.__all__
    assert callable(getattr(sps, name))


def test_a_failed_layer_export_leaves_no_empty_folder(tmp_path, monkeypatch):
    """With no Chrome, Kaleido fails on the first layer — and the folder the
    call had just created must not stay behind, empty."""
    words, fixations = api.load_sample_data(names="canonical")
    fig = api.plot_scanpath(words, fixations, "l37_273", "l37_273_2_1_1_Ele")

    def no_chrome(*_args, **_kwargs):
        raise RuntimeError("Static .png export failed: no Chrome")

    monkeypatch.setattr(api, "save_figure", no_chrome)
    target = tmp_path / "nested" / "out_layers"
    with pytest.raises(RuntimeError, match="no Chrome"):
        api.save_figure_layers(fig, target, fmt="png")
    assert not target.exists()
    assert not (tmp_path / "nested").exists()


@pytest.mark.parametrize(
    "spelling",
    ["print", "Print / grayscale", "PRINT / GRAYSCALE", "grayscale"],
)
def test_a_palette_is_found_by_any_of_its_names(spelling):
    """A palette is found by its name (US spelling) or short name, any case."""
    from scanpath_studio.api import resolve_palette
    from scanpath_studio.figures.figure_style import PALETTES

    name = resolve_palette(spelling)
    assert name in PALETTES and "print" in name.lower()
    assert resolve_palette("default") == "Default (colorblind-safe)"


def test_a_canvas_size_string_is_refused(sample):
    words, fixations = sample
    with pytest.raises(ValueError, match=r"\(width, height\) pair"):
        sps.plot_scanpath(words, fixations, canvas_size="1920x1080")


def test_an_unknown_schema_key_is_named_with_its_field():
    fixations = pd.DataFrame({"p": [1], "t": [1], "X": [1.0], "Y": [2.0], "d": [100]})
    with pytest.raises(
        ValueError, match="Fixations column mapping problems"
    ) as excinfo:
        api.load_scanpath_data(
            words=None,
            fixations=fixations,
            fixation_schema={
                "participant": "p",
                "trial": "t",
                "x_pos": "X",
                "y": "Y",
                "duration": "d",
            },
        )
    message = str(excinfo.value)
    assert "not a field: 'x_pos' — did you mean 'x'?" in message
    assert "x_pos='X'" not in message
