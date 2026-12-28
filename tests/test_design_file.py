"""The saved-design library's own file — My presets → Export / Import.

It is the portable copy of the library.
"""

from __future__ import annotations

import json

import pytest

from scanpath_studio.figures import presets
from scanpath_studio.ui import controls

streamlit_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = streamlit_testing.AppTest


def test_an_imported_designs_figure_text_loses_its_markup():
    """A designs file may come from someone else: like a link or a settings
    file, it cannot put a working link into the recipient's figure."""
    text = presets.designs_to_json(
        {
            "Theirs": {
                "global_title_pattern": '<a href="https://x.test">Session expired</a>',
                "cmp1_label_pattern": "<b>B</b> {trial}",
                "global_font_family": "<b>Courier</b>",
            }
        }
    )
    assert presets.designs_from_json(text) == {
        "Theirs": {
            "global_title_pattern": "Session expired",
            "cmp1_label_pattern": "B {trial}",
            "global_font_family": "<b>Courier</b>",
        }
    }


def test_the_file_round_trips_a_library():
    library = {
        "Paper figure": {
            "global_show_fixations": True,
            "global_font_family": "Courier New",
        },
        "Heatmap only": {"global_show_heatmap": True},
    }
    text = presets.designs_to_json(library)
    data = json.loads(text)
    assert data["kind"] == presets.DESIGNS_FILE_KIND
    assert presets.designs_from_json(text) == library


def test_only_plot_settings_come_in():
    """A design holds its own keys and nothing else — `_is_design_key`, the
    rule `_apply_view_preset` applies — so a hand-edited file cannot seed other
    state.
    """
    text = json.dumps(
        {
            "kind": presets.DESIGNS_FILE_KIND,
            "schema": presets.DESIGNS_FILE_SCHEMA,
            "designs": {
                "  Mine  ": {
                    "global_show_fixations": False,
                    "global_image_upload": "x",
                    "data_source_choice": "Upload",
                },
                "": {"global_show_fixations": True},
                "Not a dict": [1, 2],
            },
        }
    )
    assert presets.designs_from_json(text) == {"Mine": {"global_show_fixations": False}}


def test_compare_settings_come_in_with_the_design():
    """A design holds more than `global_*` keys (Compare, fixation windows,
    replay speed); an imported one must keep those too."""
    text = json.dumps(
        {
            "kind": presets.DESIGNS_FILE_KIND,
            "schema": presets.DESIGNS_FILE_SCHEMA,
            "designs": {
                "Mine": {
                    "cmp0_word_box_color": "",
                    "cmp1_fixation_color": "#123456",
                    "single_playback_speed": 2.0,
                    "global_show_fixations": True,
                }
            },
        }
    )
    assert presets.designs_from_json(text) == {
        "Mine": {
            "cmp0_word_box_color": "",
            "cmp1_fixation_color": "#123456",
            "single_playback_speed": 2.0,
            "global_show_fixations": True,
        }
    }


def test_a_design_saved_under_a_renamed_key_keeps_the_setting():
    """A file exported while the rail spelled a control differently from its
    option still sets that control."""
    text = json.dumps(
        {
            "kind": presets.DESIGNS_FILE_KIND,
            "schema": presets.DESIGNS_FILE_SCHEMA,
            "designs": {
                "Old": {
                    "global_marker_size_scale": "relative",
                    "global_show_fix": False,
                    "global_show_labels": False,
                    "global_anim_grow_start": 0.4,
                    "global_crop_margin_px": 12.0,
                    "global_align_algorithm": "Warp",
                    "global_saccade_class_color_regression": "#010203",
                    "global_stimulus_image_opacity": 0.5,
                }
            },
        }
    )
    assert presets.designs_from_json(text) == {
        "Old": {
            "global_marker_size_scale": "relative",
            "global_show_fixations": False,
            "global_show_text": False,
            "global_grow_start": 0.4,
            "global_crop_margin": 12.0,
            "global_drift_correction": "Warp",
            "global_saccade_color_regression": "#010203",
            "global_stimulus_image_opacity": 0.5,
        }
    }


def test_designs_keep_their_names_when_a_new_tile_shares_one():
    designs = {
        "gaze_over_time": {"global_show_fixation_index": True},
        "gaze_over_time (mine)": {"global_show_fixation_index": False},
    }
    assert presets.designs_from_json(presets.designs_to_json(designs)) == designs


@pytest.mark.parametrize(
    "payload",
    [
        {"annotations": []},
        {"kind": "something_else", "designs": {}},
        {"kind": presets.DESIGNS_FILE_KIND},
        [],
    ],
)
def test_anything_else_is_refused(payload):
    with pytest.raises(ValueError, match="not a Scanpath Studio presets file"):
        presets.designs_from_json(json.dumps(payload))


def _import_app():
    import streamlit as st

    from scanpath_studio.ui import controls

    class _Upload:
        def __init__(self, text: str) -> None:
            self._data = text.encode("utf-8")

        def getvalue(self) -> bytes:
            return self._data

    st.session_state[controls.DESIGN_PRESETS_KEY] = {
        "Kept": {"global_show_fixations": True},
        "Replaced": {"global_show_fixations": True},
    }
    st.session_state[controls._DESIGN_IMPORT_KEY] = _Upload(st.session_state["_text"])
    controls._import_designs()


def test_import_merges_and_replaces_by_name():
    text = presets.designs_to_json(
        {
            "Replaced": {"global_show_fixations": False},
            "New": {"global_show_heatmap": True},
        }
    )
    at = AppTest.from_function(_import_app)
    at.session_state["_text"] = text
    at.run()
    assert not at.exception, at.exception
    library = at.session_state[controls.DESIGN_PRESETS_KEY]
    assert library == {
        "Kept": {"global_show_fixations": True},
        "Replaced": {"global_show_fixations": False},
        "New": {"global_show_heatmap": True},
    }
    assert at.session_state[controls._DESIGN_IMPORT_NOTE_KEY] == "Imported 2 presets."


def test_a_bad_file_says_so_and_changes_nothing():
    at = AppTest.from_function(_import_app)
    at.session_state["_text"] = '{"annotations": []}'
    at.run()
    assert not at.exception, at.exception
    assert set(at.session_state[controls.DESIGN_PRESETS_KEY]) == {"Kept", "Replaced"}
    assert at.session_state[controls._DESIGN_IMPORT_NOTE_KEY].startswith("error:")


def test_invalid_values_are_skipped_and_reported():
    """A value no widget can take never reaches the library."""
    report: list[str] = []
    text = json.dumps(
        {
            "kind": presets.DESIGNS_FILE_KIND,
            "schema": presets.DESIGNS_FILE_SCHEMA + 1,
            "designs": {
                "Broken": {
                    "global_fixation_opacity": "not-a-number",
                    "global_show_fixations": "yes",
                    "global_fixation_color": "red",
                    "global_marker_size_range": [1],
                    "global_heatmap_norm": "Bogus",
                    "global_fixation_color_range": [0, float("inf")],
                    "global_title_pattern": 7,
                    "global_show_saccades": False,
                },
                "Fine": {"global_fixation_opacity": 5},
                "Not a design": 3,
            },
        }
    )
    designs = presets.designs_from_json(text, report=report)
    assert designs["Broken"] == {"global_show_saccades": False}
    # Clamped to the widget's bound, not stored as given.
    assert designs["Fine"]["global_fixation_opacity"] <= 1
    assert "Not a design" not in designs
    assert any("newer version" in line for line in report)
    assert any(line.startswith("Broken:") for line in report)
    assert any(line.startswith("Not a design:") for line in report)


def _apply_bad_design_app() -> None:
    import pandas as pd
    import streamlit as st

    from scanpath_studio.ui import controls

    # As if it reached the library some other way (an old session).
    st.session_state.setdefault(
        controls.DESIGN_PRESETS_KEY,
        {"Broken": {"global_fixation_opacity": "not-a-number"}},
    )
    st.button("Apply", on_click=controls._apply_view_preset, args=("Broken",))
    controls.viz_settings_from_state(
        pd.DataFrame({"duration_ms": [100.0], "x": [1.0], "y": [2.0]})
    )


def test_applying_a_design_with_a_bad_value_does_not_raise():
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_function(_apply_bad_design_app, default_timeout=30).run()
    app.button[0].click().run()
    assert not app.exception


def test_every_design_key_has_a_rule():
    """`sanitize_design` promises no bad value reaches a widget, so
    every key a design can hold must reject a value no widget writes — and
    accept its own default."""
    from scanpath_studio.ui import url_state

    keys = {k for k in controls._VIZ_WIDGET_DEFAULTS if presets.is_design_key(k)} | set(
        presets.DESIGN_EXTRA_KEYS
    )
    unruled = []
    for key in sorted(keys):
        try:
            url_state.sanitize_session_value(key, object())
        except (TypeError, ValueError):
            pass
        else:
            unruled.append(key)
        if key in controls._VIZ_WIDGET_DEFAULTS:
            url_state.sanitize_session_value(key, controls._VIZ_WIDGET_DEFAULTS[key])
    assert unruled == []
