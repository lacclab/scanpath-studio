"""Every figure mode the builders branch on, built from the bundled demo.

Each case builds one figure through the entry point the app, the CLI or a
script reaches — `api.plot_scanpath`, `api.animate_scanpath`,
`api.compare_scanpaths`, `plots.build_scanpath_replay` and
`plots.make_readings_overlay_figure` — with options picked to walk the
branches of the replay and co-replay builder, the comparison's per-scanpath
trace, the legend placement and the fixation hover. Each asserts the figure
builds.

With ``SCANPATH_SNAPSHOT`` naming a folder, each case also writes its figure as
sorted JSON (floats to ten significant digits), with the replay's packed
frames and frame step where it has them; the folders two checkouts write diff
to nothing when a change only moves code. Run both with the same
``PYTHONHASHSEED`` and in one process (``-p no:xdist``), as
`tests.element_tree` says.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import pytest

import scanpath_studio.api as sps
from scanpath_studio.figures import plots
from tests.element_tree import write_snapshot

#: Two readers of one text, and the same two readers' readings of another.
A = ("l37_273", "l37_273_2_1_3_Adv")
B = ("l7_183", "l7_183_2_1_3_Adv")
C = ("l37_273", "l37_273_2_2_2_Adv")
D = ("l7_183", "l7_183_2_2_2_Adv")
#: A window that keeps a replay's frames few: a case pins a branch, not a
#: length. A's paragraph screen numbers its fixations from 8, B's from 9.
WINDOW = (1, 25)


class Demo:
    """The demo's paragraph screens, one coordinate space per reading."""

    def __init__(self) -> None:
        words, fixations = sps.load_sample_data(names="canonical")
        raw = sps.load_sample_raw_gaze(names="canonical")
        self.words, self.fixations, self.raw = (
            frame[frame["screen_id"] == "Paragraph"].reset_index(drop=True)
            for frame in (words, fixations, raw)
        )

    def reading(self, trial: tuple[str, str]) -> tuple[pd.DataFrame, pd.DataFrame]:
        """One reading's words and fixations."""
        pid, tid = trial

        def rows(frame: pd.DataFrame) -> pd.DataFrame:
            return frame[(frame["participant_id"] == pid) & (frame["trial_id"] == tid)]

        return rows(self.words), rows(self.fixations)

    def with_word_keys(self) -> tuple[pd.DataFrame, pd.DataFrame]:
        """Words and fixations whose Word IDs the data spells as text."""
        words, fixations = self.words.copy(), self.fixations.copy()
        words["word_key"] = "w" + words["word_id"].astype("Int64").astype(str)
        keyed = pd.to_numeric(fixations["word_id"], errors="coerce").astype("Int64")
        fixations["word_key"] = ("w" + keyed.astype(str)).where(keyed.notna())
        return words, fixations

    def with_gaps(self) -> tuple[pd.DataFrame, pd.DataFrame]:
        """Words with no text, and A's fixations with holes: two without a
        Word ID inside the text, one without an index, one without a duration."""
        fixations = self.fixations.copy()
        rows = fixations.index[
            (fixations["participant_id"] == A[0]) & (fixations["trial_id"] == A[1])
        ]
        fixations.loc[rows[0:2], "word_id"] = np.nan
        fixations.loc[rows[2], "order_in_trial"] = np.nan
        fixations.loc[rows[3], "duration_ms"] = np.nan
        return self.words.drop(columns=["text"]), fixations

    def with_shared_word_id(self) -> pd.DataFrame:
        """Words where A's second word repeats the first one's Word ID."""
        words = self.words.copy()
        rows = words.index[
            (words["participant_id"] == A[0]) & (words["trial_id"] == A[1])
        ]
        words.loc[rows[1], "word_id"] = words.loc[rows[0], "word_id"]
        return words

    def with_saccade_types(self) -> pd.DataFrame:
        """Fixations carrying their own saccade class, in a fixed rotation."""
        fixations = self.fixations.copy()
        cycle = ["forward", "regression", "skip", "refixation"]
        fixations["saccade_class"] = [cycle[i % 4] for i in range(len(fixations))]
        return fixations

    def with_blank_metric(self) -> pd.DataFrame:
        """Fixations with a numeric column that holds no value."""
        return self.fixations.assign(blank_metric=np.nan)

    def gaze_blink(self) -> pd.DataFrame:
        """Samples with their times and no position: one long blink."""
        return self.raw.assign(x=np.nan, y=np.nan)

    def gaze_unbroken(self) -> pd.DataFrame:
        """Samples with a position each: no blink to step over."""
        return self.raw.dropna(subset=["x", "y"])

    def b_without(self, column: str) -> dict[str, pd.DataFrame]:
        """B's own frames, its fixations without ``column``."""
        words, fixations = self.reading(B)
        return {"words_b": words, "fixations_b": fixations.drop(columns=[column])}

    def with_recorded_saccades(self) -> pd.DataFrame:
        """Fixations carrying recorded saccades: each leaves its fixation and
        lands a little short of the next one."""
        fixations = self.fixations.copy()
        key = ["participant_id", "trial_id"]
        nxt = fixations.groupby(key, sort=False)[["x", "y"]].shift(-1)
        fixations["next_saccade_start_x"] = fixations["x"] + 2.0
        fixations["next_saccade_start_y"] = fixations["y"] - 1.0
        fixations["next_saccade_end_x"] = nxt["x"] - 3.0
        fixations["next_saccade_end_y"] = nxt["y"] + 1.5
        return fixations


@pytest.fixture(scope="module")
def demo() -> Demo:
    return Demo()


Built = tuple[go.Figure, dict[str, Any]]


def _replay(
    demo: Demo, trial=A, *, frames=None, paged: bool = False, **options
) -> Built:
    """`api.animate_scanpath` on the demo, or on ``frames`` (words, fixations);
    with ``paged``, the HTML page's packed frames too."""
    options.setdefault("fixation_index_range", WINDOW)
    words, fixations = frames or (demo.words, demo.fixations)
    fig = sps.animate_scanpath(words, fixations, *trial, **options)
    return fig, _paged(fig) if paged else {}


def _replay_with_gaze(demo: Demo, **options) -> Built:
    return _replay(demo, raw_gaze=demo.raw, **options)


def _paged(fig: go.Figure) -> dict[str, Any]:
    """The replay's HTML page: its frames packed as deltas, and the player."""
    page = plots.replay_page(fig)
    assert page is not None
    figure, script = page
    return {"page_layout": figure["layout"], "page_script": script}


def _co_replay(demo: Demo, trial_b=B, **options) -> Built:
    options.setdefault("fixation_index_range_b", WINDOW)
    return _replay(demo, trial_b=trial_b, **options)


def _extras(*trials, **fields) -> list[sps.CompareScanpath]:
    return [
        sps.CompareScanpath(trial=trial, fixation_index_range=WINDOW, **fields)
        for trial in trials
    ]


def _builder(demo: Demo, readings, *, last: int = WINDOW[1], **options) -> Built:
    """`plots.build_scanpath_replay`, as the app's Animate view calls it,
    keeping the frame step it returns. Each reading keeps its first ``last``
    fixations; one given as ``None`` is C's text with no fixations."""
    frames = []
    for trial in readings:
        words, fixations = demo.reading(trial or C)
        frames.append((words, fixations.iloc[: last if trial else 0]))
    (words, fixations), *others = frames
    settings = plots.FigureSettings(
        canvas_width=2560, canvas_height=1440, base_font_size=16, **options
    )
    kwargs: dict[str, Any] = {}
    if others:
        kwargs.update(words_b=others[0][0], fixations_b=others[0][1])
        kwargs.update(
            words_extra=[w for w, _f in others[1:]],
            fixations_extra=[f for _w, f in others[1:]],
        )
    fig, step = plots.build_scanpath_replay(
        words, fixations, settings=settings, **kwargs
    )
    return fig, {"frame_step_ms": step}


def _static(demo: Demo, trial=A, *, frames=None, **options) -> Built:
    """`api.plot_scanpath` on the demo, or on ``frames`` (words, fixations)."""
    words, fixations = frames or (demo.words, demo.fixations)
    return sps.plot_scanpath(words, fixations, *trial, **options), {}


def _compare(demo: Demo, trial_b=B, *, frames=None, **options) -> Built:
    """`api.compare_scanpaths` of A and ``trial_b``, on the demo or ``frames``."""
    words, fixations = frames or (demo.words, demo.fixations)
    return sps.compare_scanpaths(words, fixations, A, trial_b, **options), {}


def _readings_overlay(demo: Demo, *, empty: bool = False, **options) -> Built:
    """The Comparisons overlay of A, B and C — C's frame emptied with
    ``empty``, as the app holds the place of a reading it cannot draw."""
    words, _fixations = demo.reading(A)
    readings = [
        (f"{pid} · {tid}", demo.reading((pid, tid))[1]) for pid, tid in (A, B, C)
    ]
    if empty:
        readings[-1] = (readings[-1][0], readings[-1][1].iloc[:0])
    fig = plots.make_readings_overlay_figure(
        words,
        readings,
        canvas_width=2560,
        canvas_height=1440,
        base_font_size=16,
        **options,
    )
    return fig, {}


FLAGS = {
    "short": {"mode": "Hide", "threshold_ms": 90},
    "long": {"mode": "Highlight", "threshold_ms": 200, "marker": "star"},
    "oob": {"mode": "Highlight", "marker": "x"},
}
STYLE_A = {
    "fixation_color": "#00aa00",
    "marker_size_range": (4, 12),
    "fixation_opacity": 0.4,
    "hollow_fixations": True,
    "saccade_color": "#112233",
    "saccade_style": "dot",
    "saccade_width": 1.5,
}
STYLE_B = {
    "fixation_color": "#aa00aa",
    "marker_size_range": (10, 30),
    "fixation_opacity": 0.9,
    "saccade_color": "#445566",
    "saccade_style": "dash",
    "saccade_width": 4.0,
}
LEGENDS_OUTSIDE = {
    "compare": {"position": "bottom-center-outside", "arrangement": "side-by-side"},
    "saccades": {"position": "left-outside", "arrangement": "stacked", "size": 14},
    "colors": {"position": "top-left-outside", "size": 11},
    "size_key": {"position": "bottom-right-outside", "arrangement": "stacked"},
    "highlight": {"position": "top-center-outside", "size": 13},
}
LEGENDS_INSIDE = {
    "compare": {"position": "top-left-inside", "arrangement": "stacked", "size": 15},
    "colors": {"position": "right-inside"},
    "size_key": {"position": "bottom-left-inside", "arrangement": "side-by-side"},
    "highlight": {"position": "bottom-right-inside"},
}

#: name → what it builds. Each reaches the branch its name says.
CASES: dict[str, Callable[[Demo], Built]] = {
    # --- the lone replay -------------------------------------------------
    "replay_default": lambda d: _replay(d),
    "replay_full_length_order_arrows_words": lambda d: _replay(
        d,
        fixation_index_range=None,
        show_fixation_index=True,
        show_saccade_arrows=True,
        show_word_boxes=True,
        fixation_index_position="below",
    ),
    "replay_saccades_only": lambda d: _replay(d, show_fixations=False),
    "replay_raw_gaze_current": lambda d: _replay_with_gaze(
        d, show_raw_gaze_legend=True
    ),
    "replay_raw_gaze_trail_hold_fade": lambda d: _replay_with_gaze(
        d, gaze_history="trail", gaze_trail_ms=120, gaze_hold=True, gaze_fade=True
    ),
    "replay_raw_gaze_all_auto_compact": lambda d: _replay_with_gaze(
        d, fixation_index_range=None, gaze_history="all"
    ),
    "replay_samples_only": lambda d: _replay_with_gaze(
        d, show_fixations=False, show_saccades=False, gaze_history="all"
    ),
    "replay_color_numeric_colorbar": lambda d: _replay(
        d, color_by="duration_ms", fixation_colorscale="Viridis"
    ),
    "replay_color_numeric_horizontal_pinned": lambda d: _replay(
        d,
        color_by="duration_ms",
        fixation_color_range=(100, 400),
        fixation_colorbar_orientation="Horizontal",
        fixation_colorbar_length=0.5,
    ),
    "replay_color_numeric_no_colorbar": lambda d: _replay(
        d, color_by="duration_ms", show_fixation_colorbar=False
    ),
    "replay_color_categorical_legend_moved": lambda d: _replay(
        d,
        color_by="saccade_type",
        legend_layout={"colors": {"position": "bottom-center-outside", "size": 12}},
    ),
    "replay_color_by_line_hidden_legend": lambda d: _replay(
        d, color_by_line=True, show_color_legend=False
    ),
    "replay_uniform_color_fade_grow_order": lambda d: _replay(
        d,
        fixation_color="#aa3300",
        fade_fixations=True,
        fade_opacity=0.2,
        grow_fixations=True,
        show_fixation_index=True,
        fixation_index_font_color="#3355ff",
        hollow_fixations=True,
    ),
    "replay_glyph_numeric": lambda d: _replay(
        d, fixation_symbol="heart", color_by="duration_ms", show_fixation_index=True
    ),
    "replay_flags_and_highlight_underline": lambda d: _replay(
        d,
        fixation_flags=FLAGS,
        highlight_column="is_in_aspan",
        highlight_style="Underline",
        legend_layout={"highlight": {"position": "top-right-outside"}},
    ),
    "replay_span_border_grid_no_frame": lambda d: _replay(
        d,
        highlight_column="is_in_aspan",
        highlight_style="Mark border",
        show_coordinate_grid=True,
        show_plot_frame=False,
        show_duration_size_legend=True,
    ),
    "replay_hover_word_and_other_fields": lambda d: _replay(
        d, fixation_hover_fields=["word_id", "x", "timestamp_ms", "saccade_type"]
    ),
    "replay_hover_no_fields": lambda d: _replay(d, fixation_hover_fields=[]),
    "replay_compact_title_speed": lambda d: _replay(
        d,
        paged=True,
        compact=True,
        playback_speed=2.0,
        autoplay=False,
        title="Pinned title",
        caption="Pinned caption",
    ),
    "replay_paged_frames": lambda d: _replay_with_gaze(
        d, paged=True, show_fixation_index=True, color_by="duration_ms"
    ),
    "replay_builder_grid_step": lambda d: _builder(
        d, [A], anim_grid_step_ms=40, anim_max_frames=60, show_saccade_arrows=True
    ),
    "replay_builder_single_fixation_arrows": lambda d: _builder(
        d, [A], last=1, show_saccade_arrows=True
    ),
    "replay_builder_unknown_color_column": lambda d: _builder(
        d, [A], color_by="not_a_column"
    ),
    "replay_raw_gaze_blink_only": lambda d: _replay(d, raw_gaze=d.gaze_blink()),
    "replay_raw_gaze_unbroken_trail": lambda d: _replay(
        d, raw_gaze=d.gaze_unbroken(), gaze_history="trail"
    ),
    "replay_estimated_clock": lambda d: _replay(
        d,
        frames=(d.words, d.fixations.assign(_timestamp_synthesized=True)),
        estimate_onsets=True,
    ),
    "replay_no_saccades_flag_without_hits": lambda d: _replay(
        d,
        show_saccades=False,
        fixation_flags={"long": {"mode": "Highlight", "threshold_ms": 60000}},
    ),
    # --- the co-replay ---------------------------------------------------
    "coreplay2_default": lambda d: _co_replay(d),
    "coreplay2_styles_raw_gaze_labels": lambda d: _co_replay(
        d,
        raw_gaze=d.raw,
        style_a=STYLE_A,
        style_b=STYLE_B,
        label_a="Reader one",
        label_b="Reader two",
        show_fixation_index=True,
    ),
    "coreplay2_color_numeric": lambda d: _co_replay(
        d, color_by="duration_ms", fixation_colorbar_orientation="Horizontal"
    ),
    "coreplay2_color_categorical": lambda d: _co_replay(
        d, color_by="saccade_type", legend_layout=LEGENDS_INSIDE
    ),
    "coreplay2_color_by_line_legends_outside": lambda d: _co_replay(
        d,
        color_by_line=True,
        legend_layout=LEGENDS_OUTSIDE,
        show_duration_size_legend=True,
    ),
    "coreplay2_glyph_saccade_arrows": lambda d: _co_replay(
        d, fixation_symbol="heart", show_saccade_arrows=True
    ),
    "coreplay2_flags_own_b_stimulus_b": lambda d: _co_replay(
        d,
        trial_b=C,
        compare_stimulus="b",
        fixation_flags={"short": {"mode": "Hide", "threshold_ms": 120}},
        fixation_flags_b={"long": {"mode": "Highlight", "threshold_ms": 300}},
    ),
    "coreplay2_saccades_only_no_legend": lambda d: _co_replay(
        d, show_fixations=False, show_legend=False, raw_gaze=d.raw
    ),
    "coreplay3_no_legend_numeric": lambda d: _co_replay(
        d,
        extra_scanpaths=_extras(C),
        show_legend=False,
        color_by="duration_ms",
    ),
    "coreplay4_legend_below": lambda d: _co_replay(
        d,
        extra_scanpaths=_extras(C, D, style={"saccade_style": "dashdot"}),
        show_fixation_index=True,
    ),
    "coreplay4_builder_categorical": lambda d: _builder(
        d, [A, B, C, D], color_by="saccade_type", show_saccade_arrows=True
    ),
    "coreplay3_builder_stimulus_of_empty_c": lambda d: _builder(
        d, [A, B, None], compare_stimulus="c"
    ),
    "coreplay2_redacted_text": lambda d: _co_replay(
        d, redact_text=True, show_fixation_index=True
    ),
    "coreplay2_b_without_the_category": lambda d: _co_replay(
        d, **d.b_without("saccade_type"), color_by="saccade_type"
    ),
    "coreplay2_b_without_the_metric": lambda d: _co_replay(
        d,
        **d.b_without("next_saccade_amplitude_deg"),
        color_by="next_saccade_amplitude_deg",
    ),
    "coreplay2_metric_without_values": lambda d: _co_replay(
        d, frames=(d.words, d.with_blank_metric()), color_by="blank_metric"
    ),
    # --- the static figure -----------------------------------------------
    "static_legends_outside_by_type": lambda d: _static(
        d,
        color_by="saccade_type",
        saccade_color_mode="By type",
        highlight_column="is_in_aspan",
        legend_layout=LEGENDS_OUTSIDE,
        show_duration_size_legend=True,
    ),
    "static_legends_inside_hidden_keys": lambda d: _static(
        d,
        color_by_line=True,
        saccade_color_mode="Forward / regression",
        highlight_column="is_in_aspan",
        legend_layout=LEGENDS_INSIDE,
        show_color_legend=False,
        show_highlight_legend=False,
        show_duration_size_legend=True,
    ),
    "static_drift_correction_connectors": lambda d: _static(
        d, drift_correction="cluster", drift_connectors=True, show_fixation_index=True
    ),
    "static_chart_axes_window": lambda d: _static(
        d,
        x_field="order_in_trial",
        y_field="x",
        fixation_index_range=(10, 40),
        reverse_y_axis=True,
    ),
    "static_hover_text_word_ids": lambda d: _static(
        d, fixation_hover_fields=["order_in_trial", "word_id", "y"]
    ),
    "static_hover_duration_only": lambda d: _static(
        d, fixation_hover_fields=["duration_ms"]
    ),
    "static_hover_shared_word_id": lambda d: _static(
        d, frames=(d.with_shared_word_id(), d.fixations)
    ),
    "static_hover_gaps_no_text": lambda d: _static(
        d,
        frames=d.with_gaps(),
        fixation_hover_fields=["order_in_trial", "duration_ms", "word_id"],
    ),
    # --- the comparison --------------------------------------------------
    "compare_overlay_default": lambda d: _compare(d),
    "compare_own_saccade_class_column": lambda d: _compare(
        d,
        frames=(d.words, d.with_saccade_types()),
        show_saccade_arrows=True,
        style_a={"saccade_types": ["forward", "skip"]},
    ),
    "compare_b_all_hidden_highlight_without_hits": lambda d: _compare(
        d,
        style_a={
            "fixation_flags": {"long": {"mode": "Highlight", "threshold_ms": 60000}}
        },
        style_b={"fixation_flags": {"short": {"mode": "Hide", "threshold_ms": 60000}}},
    ),
    "compare_chart_axes_lines_only": lambda d: _compare(
        d, x_field="order_in_trial", y_field="x", show_fixations=False
    ),
    "compare_glyph_without_order_stacked": lambda d: _compare(
        d, layout="stacked", fixation_symbol="heart", color_by="saccade_type"
    ),
    "compare_overlay_numeric_glyph_order": lambda d: _compare(
        d, color_by="duration_ms", fixation_symbol="heart", show_fixation_index=True
    ),
    "compare_overlay_categorical_filters": lambda d: _compare(
        d,
        color_by="saccade_type",
        show_saccade_arrows=True,
        style_a={**STYLE_A, "fixation_flags": FLAGS},
        style_b={**STYLE_B, "saccade_types": ["forward", "regression"]},
        legend_layout=LEGENDS_INSIDE,
    ),
    "compare_side_by_side_raw_gaze": lambda d: _compare(
        d,
        layout="side_by_side",
        raw_gaze=d.raw,
        legend_layout={"compare": {"position": "bottom-center-outside"}},
        fixation_hover_fields=["word_id"],
    ),
    "compare_stacked_lines_only": lambda d: _compare(
        d,
        layout="stacked",
        show_fixations=False,
        show_saccade_arrows=True,
        style_b={"saccade_types": []},
    ),
    "compare_chart_axes": lambda d: _compare(
        d, x_field="order_in_trial", y_field="duration_ms", color_by="duration_ms"
    ),
    "compare_four_legends_outside": lambda d: _compare(
        d,
        extra_scanpaths=[C, D],
        legend_layout=LEGENDS_OUTSIDE,
        show_duration_size_legend=True,
        fixation_index_range=WINDOW,
    ),
    "compare_four_wrapped_legend": lambda d: _compare(
        d,
        extra_scanpaths=[C, D],
        legend_layout={
            "compare": {
                "position": "top-center-outside",
                "arrangement": "side-by-side",
                "size": 40,
            }
        },
    ),
    "compare_recorded_saccades_classes": lambda d: _compare(
        d,
        frames=(d.words, d.with_recorded_saccades()),
        saccade_source="Recorded",
        show_saccade_arrows=True,
        style_a={"saccade_types": ["forward", "skip"]},
    ),
    "compare_text_word_ids_hover": lambda d: _compare(
        d, frames=d.with_word_keys(), fixation_hover_fields=["word_id"]
    ),
    "readings_overlay_numeric_colorbar": lambda d: _readings_overlay(
        d, color_by="duration_ms", show_saccade_arrows=True
    ),
    "readings_overlay_lines_horizontal_bar": lambda d: _readings_overlay(
        d,
        color_by="duration_ms",
        fixation_colorbar_orientation="Horizontal",
        show_fixations=False,
        legend_layout={"compare": {"position": "right-outside", "size": 10}},
    ),
    "readings_overlay_empty_reading": lambda d: _readings_overlay(d, empty=True),
}


def _plain(value: Any) -> Any:
    """``value`` as plain JSON values, floats to ten significant digits."""
    if isinstance(value, np.ndarray):
        value = value.tolist()
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return _plain_scalar(value)


def _plain_scalar(value: Any) -> Any:
    if isinstance(value, np.generic):
        value = value.item()
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return float(f"{value:.10g}") if math.isfinite(value) else repr(value)
    return str(value)


def _private(fig: go.Figure) -> dict[str, Any]:
    """What the builders leave on the figure beside its JSON: the replay's
    recording start and what each legend spot holds."""
    slots = getattr(fig, "_sps_legend_slots", None)
    return {
        "recording_start_ms": getattr(fig, "_scanpath_recording_start_ms", None),
        "legend_slots": None if slots is None else vars(slots),
    }


def figure_text(fig: go.Figure, extra: dict[str, Any]) -> str:
    """The figure and what came with it, as stable text."""
    dump = {"figure": fig.to_plotly_json(), "private": _private(fig), **extra}
    return json.dumps(_plain(dump), sort_keys=True, indent=1, default=str) + "\n"


@pytest.mark.parametrize("name", list(CASES))
def test_figure_mode_builds(demo, name):
    fig, extra = CASES[name](demo)
    assert isinstance(fig, go.Figure)
    assert fig.data
    write_snapshot(f"figure_{name}", figure_text(fig, extra))
