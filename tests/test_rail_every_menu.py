"""The plot rail with every menu and detail section open, in every mode.

Each case drives the real rail (`controls.render_plot_controls`) under AppTest
with each ``plot_menu_*`` popover and ``plot_detail_*`` section open, so every
row the rail can draw is drawn at least once: a slice of the rail that reads a
name it was not handed fails here, whatever mode it draws in. What it returns
is the dict `viz_settings_from_state` reads off the same session, outside
Compare (where the rail adds the per-scanpath styles).

Set ``SCANPATH_RAIL_SNAPSHOT`` to a folder to write each case's rendered tree
there, one element per line with its widget ids reduced to their keys, then
the settings it returned. Two
checkouts' folders diff to nothing when a change to the rail only moves code.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest

from scanpath_studio.figure_mode import Mode

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest

#: The menus and detail sections the cases open; each run opens the ones the
#: last run drew, until a run draws none it has not opened.
OPEN_PREFIXES = ("plot_menu_", "plot_detail_")

#: Session values, and the keyword arguments each case calls the rail with
#: (besides the trial's frames, which every case passes). ``b`` hands the rail
#: scanpath B; ``gaze`` hands it A's timed raw gaze (and B's); ``saccades``
#: gives the fixations recorded saccades; ``canvas`` hands it a canvas panel;
#: a ``mode`` of ``None`` leaves the rail to read it off the two switches.
CASES: dict[str, dict] = {
    "static": {},
    "static_numeric": {
        "state": {
            "global_color_by": "duration_ms",
            "global_show_order": True,
            "global_fixation_snap_to_line": True,
            "global_show_heatmap": True,
            "global_hollow_fixations": True,
            "global_saccade_style": "Dashed",
            "global_saccade_color_mode": "By type",
            "global_highlight_column": "flag",
            "global_critical_span_style": "Mark border",
        },
    },
    "static_recorded_saccades": {
        "saccades": True,
        "state": {
            "global_saccade_color_mode": "Forward / regression",
            "global_highlight_column": "flag",
            "global_critical_span_style": "Underline",
        },
    },
    "static_line": {
        "state": {
            "global_color_by": "line",
            "global_show_heatmap": True,
            "global_heatmap_style": "Word boxes",
        },
        "kwargs": {"has_stimulus_image": True},
    },
    "static_canvas": {"canvas": True},
    "chart_axes": {
        "state": {"global_x_field": "duration_ms", "global_y_field": "pupil_size"},
    },
    "chart_order_axes": {
        "state": {
            "global_x_field": "order_in_trial",
            "global_y_field": "order_in_trial",
        },
    },
    "no_fixations": {
        "gaze": True,
        "kwargs": {"has_fixations": False, "has_raw_gaze": True},
        "state": {"global_show_raw_gaze": True},
    },
    "comparison": {
        "mode": Mode.COMPARISON,
        "b": True,
        "state": {"single_compare_toggle": True},
    },
    "comparison_four": {
        "mode": Mode.COMPARISON,
        "b": True,
        "saccades": True,
        "state": {
            "single_compare_toggle": True,
            "single_compare_extra_count": 2,
            "global_saccade_color_mode": "By type",
            "global_x_field": "duration_ms",
            "global_y_field": "pupil_size",
        },
    },
    "requested_comparison": {
        "mode": None,
        "b": True,
        "state": {"single_compare_toggle": True},
    },
    "comparison_numeric": {
        "mode": Mode.COMPARISON,
        "b": True,
        "state": {
            "single_compare_toggle": True,
            "global_color_by": "duration_ms",
            "global_show_order": True,
        },
    },
    "comparison_line": {
        "mode": Mode.COMPARISON,
        "b": True,
        "state": {
            "single_compare_toggle": True,
            "global_color_by": "line",
            "cmp1_hollow": True,
        },
    },
    "replay": {
        "mode": Mode.REPLAY,
        "gaze": True,
        "kwargs": {"has_raw_gaze": True},
        "state": {"global_show_raw_gaze": True},
    },
    "replay_no_layers": {
        "mode": Mode.REPLAY,
        "state": {"global_show_fixations": False, "global_show_saccades": False},
    },
    "co_replay": {
        "mode": Mode.CO_REPLAY,
        "b": True,
        "gaze": True,
        "kwargs": {"has_raw_gaze": True},
        "state": {"single_compare_toggle": True, "single_animate": True},
    },
}


def _gaze(participant: str):
    import pandas as pd

    return pd.DataFrame(
        {
            "participant_id": [participant] * 4,
            "trial_id": ["t"] * 4,
            "text_id": ["text"] * 4,
            "x": [110.0, 112.0, 208.0, 121.0],
            "y": [110.0, 111.0, 109.0, 161.0],
            "timestamp_ms": [0.0, 4.0, 8.0, 12.0],
        }
    )


def _rail_app():
    import streamlit as st

    from scanpath_studio import controls
    from scanpath_studio.figure_mode import Mode
    from tests.test_rail_every_menu import CASES, _gaze
    from tests.test_rail_mode_choices import _pair

    case = CASES[st.session_state["_case"]]
    words, fixations, (words_b, fixations_b) = _pair()
    words = words[words["participant_id"] == "p"]
    fixations = fixations[fixations["participant_id"] == "p"].copy()
    if case.get("saccades"):
        for frame in (fixations, fixations_b):
            frame["next_saccade_start_x"] = frame["x"] + 2
            frame["next_saccade_start_y"] = frame["y"]
            frame["next_saccade_end_x"] = frame["x"].shift(-1) - 2
            frame["next_saccade_end_y"] = frame["y"].shift(-1)
    kwargs = dict(case.get("kwargs", {}))
    if case.get("b"):
        kwargs["compare_meta"] = {
            "fixations": fixations_b,
            "words": words_b,
            "raw_gaze": _gaze("q") if case.get("gaze") else None,
            "dataset": "Demo",
        }
        kwargs["slots"] = {}
    if case.get("gaze"):
        kwargs["trial_samples"] = kwargs["raw_gaze"] = _gaze("p")
        kwargs["timed_gaze_available"] = True
    if case.get("canvas"):

        def canvas_renderer(rows, *, text_host, text_disabled):
            rows.number_input("Canvas width", value=800, key="_canvas_width")
            text_host.toggle("Text off", value=text_disabled, key="_canvas_text")

        kwargs["canvas_renderer"] = canvas_renderer
    st.session_state["_viz"] = controls.render_plot_controls(
        fixations,
        words=words,
        fix_range_fixations=fixations,
        mode=case.get("mode", Mode.STATIC),
        **kwargs,
    )
    st.session_state["_read"] = controls.viz_settings_from_state(
        fixations, words, kwargs.get("raw_gaze")
    )


def _nodes(node) -> list:
    out = [node]
    for child in getattr(node, "children", {}).values():
        out.extend(_nodes(child))
    return out


def _open_everything(name: str) -> AppTest:
    at = AppTest.from_function(_rail_app)
    at.session_state["_case"] = name
    at.session_state["ui_mode"] = "full"
    for key, value in CASES[name].get("state", {}).items():
        at.session_state[key] = value
    opened: set[str] = set()
    while True:
        at.run(timeout=120)
        assert not at.exception, at.exception
        drawn = {
            key
            for key in (getattr(n, "key", None) for n in _nodes(at._tree))
            if key and key.startswith(OPEN_PREFIXES)
        }
        if drawn <= opened:
            return at
        for key in drawn - opened:
            at.session_state[key] = True
        opened |= drawn


#: A widget id is ``$$ID-<hash of its arguments>-<key>``, a model widget's key
#: carries a hash of its vocabulary and a run counter, and a download names its
#: file by a hash of what it holds; these vary between processes and with how
#: many runs a case took, not with the rail.
_WIDGET_ID = re.compile(r"\$\$ID-[0-9a-f]+-")
_KEY_SUFFIX = re.compile(r"_-?[0-9a-f]{10,16}_(?:mount_)?\d+")
_MEDIA_FILE = re.compile(r"/media/[0-9a-f]+\.")


def _snapshot(at: AppTest) -> str:
    from google.protobuf import json_format

    lines = []
    for node in _nodes(at._tree)[1:]:
        proto = getattr(node, "proto", None)
        fields = json_format.MessageToDict(proto) if proto is not None else {}
        line = f"{type(node).__name__} {json.dumps(fields, sort_keys=True)}"
        line = _MEDIA_FILE.sub("/media/#.", _WIDGET_ID.sub("", line))
        lines.append(_KEY_SUFFIX.sub("_#", line))
    return "\n".join(lines) + "\n"


@pytest.mark.parametrize("name", list(CASES))
def test_every_menu_draws_in_every_mode(name):
    at = _open_everything(name)
    viz = at.session_state["_viz"]
    mode = CASES[name].get("mode", Mode.STATIC)
    if not (mode or Mode.requested(CASES[name].get("state", {}))).compares:
        assert viz == at.session_state["_read"]
    if folder := os.environ.get("SCANPATH_RAIL_SNAPSHOT"):
        Path(folder).mkdir(parents=True, exist_ok=True)
        returned = json.dumps(viz, sort_keys=True, default=repr, indent=1)
        (Path(folder) / f"{name}.txt").write_text(_snapshot(at) + returned)
