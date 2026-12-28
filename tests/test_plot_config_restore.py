"""Restoring an uploaded plot config seeds the visualization widgets' state.

Exercises ``app._restore_plot_config`` / ``apply_uploaded_plot_config`` — the
inverse of the config written by ``tabs._render_plot_config_expander`` — covering
the round-trip mapping, data-dependent validation, clamping, and tolerance of a
hand-edited / malformed upload (it should skip bad fields, never crash).
"""

from __future__ import annotations

import pytest

from scanpath_studio.dataio.readings import reading_key

streamlit_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = streamlit_testing.AppTest


# AppTest execs each app function as a standalone script, so anything it needs
# (the fixtures frame below) must be built inline — module-level helpers aren't
# in scope. x/y/duration_ms/pass_index are numeric (axis + color-by options);
# trial_id doubles as unique_trial_id so the none/Trial selection branch runs.
_FIX_COLUMNS = {
    "participant_id": ["p1", "p1", "p2"],
    "trial_id": ["t1", "t2", "t1"],
    "unique_trial_id": ["t1", "t2", "t1"],
    "paragraph_id": ["pA", "pB", "pA"],
    "x": [1.0, 2.0, 3.0],
    "y": [4.0, 5.0, 6.0],
    "duration_ms": [100, 200, 300],
    "pass_index": [1, 1, 2],
}


def _restore_app():
    """Run ``_restore_plot_config`` over the fixed dataset + the seeded config."""
    import pandas as pd
    import streamlit as st

    from scanpath_studio.ui.trial_picker import build_combo_options
    from scanpath_studio.ui.url_state import _restore_plot_config

    fixations = pd.DataFrame(st.session_state["_fix"])
    combos, _, _ = build_combo_options(fixations)
    applied, skipped = _restore_plot_config(
        st.session_state["_config"], combos, fixations
    )
    st.session_state["_applied"] = applied
    st.session_state["_skipped"] = skipped


def _apply_app():
    """Drive ``apply_uploaded_plot_config`` through a fake uploaded file."""
    import pandas as pd
    import streamlit as st

    from scanpath_studio.ui.trial_picker import build_combo_options
    from scanpath_studio.ui.url_state import apply_uploaded_plot_config

    class _FakeUpload:
        def __init__(self, data: bytes):
            self._data = data
            self.name = "cfg.json"
            self.size = len(data)

        def getvalue(self) -> bytes:
            return self._data

    fixations = pd.DataFrame(st.session_state["_fix"])
    combos, _, _ = build_combo_options(fixations)
    st.session_state["plot_config_upload"] = _FakeUpload(st.session_state["_bytes"])
    apply_uploaded_plot_config(combos, fixations)


def _reupload_app():
    """Like ``_apply_app``, but ``_bytes=None`` is a cleared uploader and
    ``_file_id`` names the upload event, as Streamlit's ``UploadedFile`` does."""
    import pandas as pd
    import streamlit as st

    from scanpath_studio.ui.trial_picker import build_combo_options
    from scanpath_studio.ui.url_state import apply_uploaded_plot_config

    class _FakeUpload:
        def __init__(self, data: bytes, file_id: str):
            self._data = data
            self.name = "plot_config.json"
            self.size = len(data)
            self.file_id = file_id

        def getvalue(self) -> bytes:
            return self._data

    fixations = pd.DataFrame(st.session_state["_fix"])
    combos, _, _ = build_combo_options(fixations)
    data = st.session_state["_bytes"]
    st.session_state["plot_config_upload"] = (
        None if data is None else _FakeUpload(data, st.session_state["_file_id"])
    )
    apply_uploaded_plot_config(combos, fixations)


def _rejected_notes_app():
    """`_apply_app` then the notes under the Restore settings box; ``_bytes``
    None is an emptied uploader."""
    import pandas as pd
    import streamlit as st

    from scanpath_studio.ui.tabs import render_settings_file_notes
    from scanpath_studio.ui.trial_picker import build_combo_options
    from scanpath_studio.ui.url_state import apply_uploaded_plot_config

    class _FakeUpload:
        def __init__(self, data: bytes):
            self._data = data
            self.name = "cfg.json"
            self.size = len(data)

        def getvalue(self) -> bytes:
            return self._data

    fixations = pd.DataFrame(st.session_state["_fix"])
    combos, _, _ = build_combo_options(fixations)
    data = st.session_state["_bytes"]
    st.session_state["plot_config_upload"] = None if data is None else _FakeUpload(data)
    apply_uploaded_plot_config(combos, fixations)
    render_settings_file_notes()


def _run(app, **state):
    at = AppTest.from_function(app)
    at.session_state["_fix"] = _FIX_COLUMNS
    for key, value in state.items():
        at.session_state[key] = value
    at.run(timeout=20)
    assert not at.exception, at.exception
    return at


def _full_config() -> dict:
    """A config in the shape ``tabs._render_plot_config_expander`` writes."""
    return {
        "selection": {"participant_id": "p1", "trial_id": "t2"},
        "canvas_px": {"width": 1920, "height": 1080},
        "axes": {"x_field": "x", "y_field": "y"},
        "layers": {
            "words": False,
            "word_labels": True,
            "fixations": True,
            "order_labels": False,
            "saccades": True,
            "saccade_arrows": True,
            "heatmap": False,
            "raw_gaze": False,
            "stimulus_image": True,
            "autoplay": False,
        },
        "coloring": {
            "color_by": "pass_index",
            "heatmap_metric": "counts",
            "heatmap_style": "Smoothed",
            "show_fixation_colorbar": True,
            "fixation_range": [150.0, 250.0],
            "heatmap_color_range": [120.0, 280.0],
            "fixation_colorscale": "Viridis",
            "heatmap_colorscale": "Plasma",
        },
        "sizing": {
            "marker_size_range": [10, 30],
            "fixation_index_font_size": 40,
            "fixation_index_font_color": "#aa0000",
            "fixation_index_position": "below",
            "base_font_size": 28,
        },
    }


@pytest.mark.timeout(60)
class TestPlotConfigRestore:
    def test_round_trip_sets_all_widget_state(self):
        ss = _run(_restore_app, _config=_full_config()).session_state
        # layers
        assert ss["global_show_word_boxes"] is False
        assert ss["global_show_heatmap"] is False
        assert ss["global_show_saccade_arrows"] is True
        assert ss["global_show_fixation_index"] is False
        assert ss["global_show_stimulus_image"] is True  # round-trips like raw_gaze
        assert ss["global_autoplay"] is False  # autoplay round-trips
        # coloring
        assert ss["global_heatmap_style"] == "Smoothed"
        assert ss["global_color_by"] == "pass_index"
        assert ss["global_heatmap_metric"] == "counts"
        assert ss["global_show_fixation_colorbar"] is True
        assert ss["global_fixation_colorscale"] == "Viridis"
        assert ss["global_heatmap_colorscale"] == "Plasma"
        assert ss["global_fixation_color_range"] == (150.0, 250.0)
        assert ss["global_heatmap_color_range"] == (120.0, 280.0)
        # sizing
        assert ss["global_marker_size_range"] == (10, 30)
        assert ss["global_fixation_index_font_size"] == 40
        assert ss["global_fixation_index_font_color"] == "#aa0000"
        assert ss["global_fixation_index_position"] == "below"
        assert ss["global_base_font_size"] == 28
        # canvas / axes
        assert ss["global_canvas_width"] == 1920
        assert ss["global_canvas_height"] == 1080
        assert ss["global_x_field"] == "x"
        assert ss["global_y_field"] == "y"
        # selection: single_trial_id holds the reading's option value
        assert ss["single_select_trial_mode"] == "Trial"
        assert ss["single_trial_id"] == reading_key("p1", "t2")
        assert ss["_skipped"] == []

    def test_a_settings_file_leaves_the_column_mapping_alone(self):
        """The mapping belongs to ✏️ Edit dataset → Download setup file, not to
        this file.

        An old session backup may still carry one; restoring it as a settings
        file must not re-map the open dataset under the user.
        """
        config = _full_config()
        config["column_mapping"] = {"col_map_fix_x": "CURRENT_FIX_X"}
        ss = _run(_restore_app, _config=config).session_state
        assert "col_map_fix_x" not in ss

    def test_restores_text_highlighting_but_not_annotations(self):
        # A settings file carries text sizing and highlighting, which re-apply —
        # and annotations, which do not (they are 🗂️ Data → Annotations' own
        # file).
        config = dict(_full_config())
        config["schema"] = 10
        config["coloring"] = dict(
            config["coloring"],
            color_by="line",  # synthetic opt
            heatmap_norm="Log",
            stimulus_image_opacity=0.4,
            stimulus_image_offset_x=25.0,
            stimulus_image_offset_y=-40.0,
            stimulus_image_scale=1.5,
            saccade_render_mode="Arc",
            fixation_snap_to_line=True,
            saccade_style="Dashed",
            saccade_width=4.0,
            saccade_color_mode="By type",
            show_saccade_type_legend=False,
            saccade_type_colors={"regression": "#010203"},
            hollow_fixations=True,
            fixation_colorbar_orientation="Horizontal",
            heatmap_colorbar_orientation="Horizontal",
            fixation_colorbar_tickangle=45,
            heatmap_colorbar_tickangle=45,
            fixation_colorbar_tickfont_size=14,
            heatmap_colorbar_tickfont_size=14,
        )
        config["text"] = {
            "scale_text_to_boxes": False,
            "line_spacing": 2.5,
            "font_family": "Courier New",
            "text_color": "#010203",
        }
        config["highlighting"] = {
            "highlight_style": "Mark border",
            "fixation_flags": {
                "short": {
                    "mode": "Hide",
                    "threshold_ms": 70,
                    "symbol": "triangle-up-open",
                    "color": "#ff7f0e",
                },
                "long": {
                    "mode": "Off",
                    "threshold_ms": 900,
                    "symbol": "square-open",
                    "color": "#9467bd",
                },
                "oob": {"mode": "Highlight", "symbol": "star", "color": "#d62728"},
            },
            "highlight_text_color": "#fedcba",
            "background_color": "#222222",
            "highlight_border_color": "#0a0b0c",
        }
        config["compare"] = [
            {
                "fixation_color": "#111111",
                "saccade_color": "#222222",
                "saccade_style": "Dotted",
                "saccade_width": 3.5,
                "marker_size_range": [6, 18],
                "hollow_fixations": True,
            },
            {
                "fixation_color": "#333333",
                "saccade_color": "#444444",
                "saccade_style": "Solid",
                "saccade_width": 1.5,
                "marker_size_range": [9, 21],
                "hollow_fixations": False,
            },
        ]
        config["annotations"] = [
            {
                "participant_id": "p1",
                "trial_id": "t2",
                "star": True,
                "tags": ["Review"],
                "note": "hi",
            }
        ]
        ss = _run(_restore_app, _config=config).session_state
        assert ss["global_color_by"] == "line"  # "line" is a valid option
        assert ss["global_heatmap_norm"] == "Log"
        assert ss["global_scale_text_to_boxes"] is False
        assert ss["global_line_spacing"] == 2.5
        assert ss["global_font_family"] == "Courier New"
        assert ss["global_highlight_style"] == "Mark border"
        assert ss["global_fixclass_oob_mode"] == "Highlight"
        assert ss["global_fixclass_short_mode"] == "Hide"
        assert ss["global_fixclass_short_threshold_ms"] == 70
        assert ss["global_saccade_style"] == "Dashed"
        assert ss["global_saccade_width"] == 4.0
        assert ss["global_saccade_render_mode"] == "Arc"
        assert ss["global_fixation_snap_to_line"] is True
        assert ss["global_stimulus_image_opacity"] == 0.4
        assert ss["global_stimulus_image_offset_x"] == 25.0
        assert ss["global_stimulus_image_offset_y"] == -40.0
        assert ss["global_stimulus_image_scale"] == 1.5
        assert ss["global_saccade_color_mode"] == "By type"
        assert ss["global_show_saccade_type_legend"] is False
        assert ss["global_saccade_color_regression"] == "#010203"
        assert ss["global_hollow_fixations"] is True
        assert ss["global_text_color"] == "#010203"
        assert ss["global_highlight_text_color"] == "#fedcba"
        assert ss["global_bg_choice"] == "Custom…"
        assert ss["global_bg_custom"] == "#222222"
        # Colorbar, symbol and span-border settings round-trip.
        assert ss["global_fixation_colorbar_orientation"] == "Horizontal"
        assert ss["global_fixation_colorbar_tickangle"] == 45
        assert ss["global_fixation_colorbar_tickfont_size"] == 14
        assert ss["global_fixclass_oob_symbol"] == "star"
        assert ss["global_highlight_border_color"] == "#0a0b0c"
        # Per-scanpath comparison styling round-trips (raw widget values).
        assert ss["cmp0_fixation_color"] == "#111111"
        assert ss["cmp0_saccade_color"] == "#222222"
        assert ss["cmp0_saccade_style"] == "Dotted"
        assert ss["cmp0_saccade_width"] == 3.5
        assert ss["cmp0_marker_size_range"] == (6, 18)
        assert ss["cmp0_hollow_fixations"] is True
        assert ss["cmp1_fixation_color"] == "#333333"
        assert ss["cmp1_saccade_style"] == "Solid"
        assert ss["cmp1_saccade_width"] == 1.5
        assert ss["cmp1_hollow_fixations"] is False
        assert "trial_annotations" not in ss

    def test_invalid_fields_are_skipped_not_applied(self):
        config = {
            "coloring": {"color_by": "does_not_exist", "heatmap_style": "Bogus"},
            "axes": {"x_field": "nope", "y_field": "y"},
            "selection": {"participant_id": "p9", "trial_id": "missing"},
        }
        ss = _run(_restore_app, _config=config).session_state
        assert "global_color_by" not in ss
        assert "global_heatmap_style" not in ss
        assert "global_x_field" not in ss
        assert ss["global_y_field"] == "y"  # the valid one still applies
        skipped = ss["_skipped"]
        for label in ("color-by field", "heatmap style", "X axis field"):
            assert label in skipped
        assert (
            "trial selection (participant p9's trial missing isn't in the "
            "filtered trials)" in skipped
        )

    @pytest.mark.parametrize(
        ("selection", "trial", "reason"),
        [
            # A supplied reader is binding: p9 is not in the pool, and p1/p2's
            # trial `t1` is not a stand-in for p9's.
            ({"participant_id": "p9", "trial_id": "t1"}, None, "participant p9's"),
            # No reader named and only one reader has `t2`: that reading.
            ({"trial_id": "t2"}, reading_key("p1", "t2"), None),
            (
                {"participant_id": "", "trial_id": "t2"},
                reading_key("p1", "t2"),
                None,
            ),
            # No reader named, and two readers have `t1`: reported, not guessed.
            ({"trial_id": "t1"}, None, "belongs to 2 participants"),
            # Named, the second reader of a shared id is that reader's.
            (
                {"participant_id": "p2", "trial_id": "t1"},
                reading_key("p2", "t1"),
                None,
            ),
        ],
    )
    def test_a_selection_restores_only_the_reading_it_names(
        self, selection, trial, reason
    ):
        ss = _run(_restore_app, _config={"selection": selection}).session_state
        if trial is None:
            assert "single_trial_id" not in ss
            assert any(
                item.startswith("trial selection (") and reason in item
                for item in ss["_skipped"]
            ), ss["_skipped"]
        else:
            assert ss["single_trial_id"] == trial
            assert ss["_skipped"] == []

    def test_numeric_values_are_clamped_to_widget_bounds(self):
        config = {
            "canvas_px": {"width": 99999, "height": 1},
            "sizing": {"marker_size_range": [1, 99], "base_font_size": 999},
        }
        ss = _run(_restore_app, _config=config).session_state
        assert ss["global_canvas_width"] == 10000
        assert ss["global_canvas_height"] == 100
        assert ss["global_marker_size_range"] == (4, 40)
        assert ss["global_base_font_size"] == 72

    def test_malformed_numeric_fields_skipped_without_crashing(self):
        # int("abc") / int(None) must skip the field, never raise and surface
        # a Streamlit error page.
        config = {
            "layers": {"words": False},
            "coloring": {"heatmap_style": "Smoothed", "fixation_range": ["lo", 9]},
            "canvas_px": {"width": "abc", "height": None},
            "sizing": {"base_font_size": "huge", "marker_size_range": ["x", 30]},
        }
        ss = _run(_restore_app, _config=config).session_state  # must not raise
        # good fields still applied
        assert ss["global_show_word_boxes"] is False
        assert ss["global_heatmap_style"] == "Smoothed"
        # malformed numerics skipped, not applied
        for key in (
            "global_canvas_width",
            "global_canvas_height",
            "global_base_font_size",
            "global_marker_size_range",
            "global_fixation_color_range",
        ):
            assert key not in ss
        for label in (
            "canvas width",
            "canvas height",
            "figure font size",
            "marker size range",
            "fixation color range",
        ):
            assert label in ss["_skipped"]

    def test_malformed_sections_are_tolerated(self):
        # Sections of the wrong type must coerce to empty, not crash.
        config = {
            "layers": "nope",
            "coloring": [1, 2],
            "sizing": 5,
            "canvas_px": None,
            "axes": "x",
            "selection": [],
        }
        ss = _run(_restore_app, _config=config).session_state  # must not raise
        assert ss["_applied"] == 0


@pytest.mark.timeout(60)
class TestApplyUploadedPlotConfig:
    def test_valid_upload_applies_and_records_skips(self):
        import json

        data = json.dumps(
            {"layers": {"heatmap": False}, "axes": {"x_field": "bogus"}}
        ).encode("utf-8-sig")
        ss = _run(_apply_app, _bytes=data).session_state
        assert ss["global_show_heatmap"] is False
        assert ss["_plot_config_skipped"] == ["X axis field"]

    def test_malformed_json_does_not_crash(self):
        ss = _run(_apply_app, _bytes=b"{not valid json").session_state
        # nothing applied, no widget state written, no exception
        assert "global_show_heatmap" not in ss

    def test_non_object_json_does_not_crash(self):
        ss = _run(_apply_app, _bytes=b"[1, 2, 3]").session_state
        assert "global_show_heatmap" not in ss

    def test_a_schema_that_is_not_a_number_is_named_as_not_a_settings_file(self):
        data = b'{"schema": "banana", "layers": {"heatmap": false}}'
        at = _run(_apply_app, _bytes=data)
        assert "global_show_heatmap" not in at.session_state
        assert [t.value for t in at.toast] == ["That file isn't a settings file."]

    def test_a_rejected_file_says_why_under_the_box_until_it_is_removed(self):
        """The toast fades and shows far from the box, so the reason stays
        under Restore settings while the rejected file is in it."""
        from scanpath_studio.ui.url_state import PLOT_CONFIG_REJECTED_KEY

        at = AppTest.from_function(_rejected_notes_app)
        at.session_state["_fix"] = _FIX_COLUMNS
        at.session_state["_bytes"] = b"not json"
        at.run(timeout=20)
        assert not at.exception, at.exception
        message = "That file isn't a settings file."
        assert at.session_state[PLOT_CONFIG_REJECTED_KEY] == (
            f"{message} Nothing was changed."
        )
        assert [w.value for w in at.warning] == [
            f"{message} Nothing was changed. Remove the file or choose another."
        ]
        # An ordinary rerun keeps it; removing the file clears it.
        at.run(timeout=20)
        assert len(at.warning) == 1
        at.session_state["_bytes"] = None
        at.run(timeout=20)
        assert not at.warning
        assert PLOT_CONFIG_REJECTED_KEY not in at.session_state

    def test_a_file_with_no_known_setting_is_rejected_the_same_way(self):
        from scanpath_studio.ui.url_state import PLOT_CONFIG_REJECTED_KEY

        ss = _run(_apply_app, _bytes=b'{"hello": 1}').session_state
        assert ss[PLOT_CONFIG_REJECTED_KEY] == (
            "The settings file had no recognized settings. Nothing was changed."
        )

    def test_a_file_from_before_schema_10_is_refused_as_older(self):
        data = b'{"schema": 9, "layers": {"heatmap": false}}'
        at = _run(_apply_app, _bytes=data)
        assert "global_show_heatmap" not in at.session_state
        assert [t.value for t in at.toast] == [
            "This settings file was saved by an older version of Scanpath "
            "Studio, which this version can no longer read. Save it again from "
            "v0.48 or later, or set the options by hand."
        ]

    def test_a_same_size_replacement_and_a_reupload_both_apply(self):
        """Deduped by upload identity, not name + size: a revised file of the
        same length applies, an ordinary rerun keeps a manual edit, and
        clearing then re-choosing the original applies it again."""
        import json

        def cfg(color: str) -> bytes:
            return json.dumps({"coloring": {"fixation_color": color}}).encode()

        at = AppTest.from_function(_reupload_app)
        at.session_state["_fix"] = _FIX_COLUMNS
        at.session_state["_bytes"] = cfg("#111111")
        at.session_state["_file_id"] = "upload-1"
        at.run(timeout=20)
        assert at.session_state["global_fixation_color"] == "#111111"

        # Same name, same byte count, different colour → applies.
        at.session_state["_bytes"] = cfg("#222222")
        at.session_state["_file_id"] = "upload-2"
        at.run(timeout=20)
        assert at.session_state["global_fixation_color"] == "#222222"

        # A manual edit survives ordinary reruns with the file still there.
        at.session_state["global_fixation_color"] = "#333333"
        at.run(timeout=20)
        assert at.session_state["global_fixation_color"] == "#333333"

        # Clear the uploader, then choose the original again → applies.
        at.session_state["_bytes"] = None
        at.run(timeout=20)
        assert "_plot_config_last_import" not in at.session_state
        at.session_state["_bytes"] = cfg("#111111")
        at.session_state["_file_id"] = "upload-3"
        at.run(timeout=20)
        assert not at.exception, at.exception
        assert at.session_state["global_fixation_color"] == "#111111"

    def test_reuploading_the_same_file_without_clearing_applies_again(self):
        import json

        data = json.dumps({"coloring": {"fixation_color": "#111111"}}).encode()
        at = AppTest.from_function(_reupload_app)
        at.session_state["_fix"] = _FIX_COLUMNS
        at.session_state["_bytes"] = data
        at.session_state["_file_id"] = "upload-1"
        at.run(timeout=20)
        at.session_state["global_fixation_color"] = "#333333"
        at.session_state["_file_id"] = "upload-2"  # a fresh upload event
        at.run(timeout=20)
        assert at.session_state["global_fixation_color"] == "#111111"


def test_build_studio_config_includes_provenance_and_round_trips():
    """The settings-file builder records provenance (app version, data source)
    and is JSON-serializable. It carries the figure only — no
    annotations, column mapping, metadata tables or saved designs."""
    import json

    import pandas as pd

    from scanpath_studio.ui.tabs import _build_studio_config

    figure_settings = {
        "show_word_boxes": True,
        "show_text": True,
        "show_fixations": True,
        "show_fixation_index": False,
        "show_saccades": True,
        "show_saccade_arrows": True,
        "show_heatmap": False,
        "show_raw_gaze": False,
        "color_by": "line",
        "heatmap_style": "Word boxes",
        "heatmap_norm": "Log",
        "show_fixation_colorbar": False,
        "show_heatmap_colorbar": True,
        "fixation_color_range": None,
        "heatmap_color_range": None,
        "fixation_colorscale": "Blues",
        "heatmap_colorscale": "Oranges",
        "marker_size_range": (8, 24),
        "fixation_index_font_size": 14,
        "fixation_index_font_color": "#111111",
        "scale_text_to_boxes": True,
        "line_spacing": 3.0,
        "highlight_style": "Mark border",
        "fixation_flags": {
            "short": {"mode": "Off", "threshold_ms": 80},
            "long": {"mode": "Off", "threshold_ms": 800},
            "oob": {"mode": "Highlight", "symbol": "star", "color": "#d62728"},
        },
        "highlight_text_color": "#fedcba",
        "background_color": "#222222",
        "text_color": "#010203",
        "saccade_color": "#6f42c1",
        "highlight_border_color": "#0a0b0c",
        "fixation_colorbar_orientation": "Horizontal",
        "fixation_colorbar_tickangle": 30,
        "fixation_colorbar_tickfont_size": 14,
        "heatmap_colorbar_orientation": "Vertical",
        "heatmap_colorbar_tickangle": -45,
        "heatmap_colorbar_tickfont_size": 9,
    }
    compare_styles = [
        {
            "fixation_color": "#111111",
            "saccade_color": "#222222",
            "saccade_style": "Dotted",
            "marker_size_range": [6, 18],
            "hollow_fixations": True,
        },
        {
            "fixation_color": "#333333",
            "saccade_color": "#444444",
            "saccade_style": "Solid",
            "marker_size_range": [9, 21],
            "hollow_fixations": False,
        },
    ]
    cfg = _build_studio_config(
        selected_participant="p1",
        selected_trial="t1",
        canvas_width=2560,
        canvas_height=1440,
        x_field="x",
        y_field="y",
        figure_settings=figure_settings,
        viz_settings={
            "heatmap_metric": "duration_ms",
            "saccade_style": "Dotted",
            "saccade_width": 6.0,
            "saccade_color_mode": "By type",
            "saccade_type_colors": {"regression": "#010203"},
            "saccade_render_mode": "Arc",
            "fixation_snap_to_line": True,
            "fixation_snap_position": 0.25,
            "hollow_fixations": True,
        },
        base_font_size=16,
        trial_raw_gaze=pd.DataFrame(),
        font_family="Courier New",
        data_source="Use bundled demo",
        app_version="9.9.9",
        exported_at="2026-06-15T12:00:00",
        compare_styles=compare_styles,
    )
    # The writer stamps the single-source-of-truth schema constant, so
    # writer + reader can't drift when the version is bumped.
    from scanpath_studio.ui.url_state import PLOT_CONFIG_SCHEMA

    assert cfg["schema"] == PLOT_CONFIG_SCHEMA
    assert cfg["app"] == {"name": "Scanpath Studio", "version": "9.9.9"}
    assert cfg["exported_at"] == "2026-06-15T12:00:00"
    assert cfg["data_source"] == "Use bundled demo"
    assert cfg["selection"] == {
        "participant_id": "p1",
        "trial_id": "t1",
        "fixation_window": None,
        "window_all_trials": False,
        "selected_fixations": None,
        "selected_words": None,
    }
    assert cfg["settings"]["color_by"] == "line"
    assert cfg["settings"]["heatmap_norm"] == "Log"
    assert cfg["settings"]["saccade_style"] == "Dotted"
    assert cfg["settings"]["saccade_width"] == 6.0
    assert cfg["settings"]["saccade_color_mode"] == "By type"
    assert cfg["settings"]["saccade_type_colors"]["regression"] == "#010203"
    assert cfg["settings"]["saccade_render_mode"] == "Arc"
    assert cfg["settings"]["fixation_snap_to_line"] is True
    assert cfg["settings"]["fixation_snap_position"] == 0.25
    assert cfg["settings"]["hollow_fixations"] is True
    assert cfg["settings"]["font_family"] == "Courier New"
    assert cfg["settings"]["text_color"] == "#010203"
    assert cfg["settings"]["highlight_text_color"] == "#fedcba"
    assert cfg["settings"]["background_color"] == "#222222"
    # Colorbar / symbol / span-border settings + per-scanpath comparison
    # styling must be captured too.
    assert cfg["settings"]["fixation_colorbar_orientation"] == "Horizontal"
    assert cfg["settings"]["fixation_colorbar_tickangle"] == 30
    assert cfg["settings"]["fixation_colorbar_tickfont_size"] == 14
    assert cfg["settings"]["show_fixation_colorbar"] is False
    assert cfg["settings"]["show_heatmap_colorbar"] is True
    assert cfg["settings"]["heatmap_colorbar_tickangle"] == -45
    assert cfg["settings"]["fixation_flags"]["oob"] == {
        "mode": "Highlight",
        "symbol": "star",
        "color": "#d62728",
    }
    assert cfg["settings"]["highlight_border_color"] == "#0a0b0c"
    assert cfg["compare"][0]["fixation_color"] == "#111111"
    assert cfg["compare"][0]["hollow_fixations"] is True
    assert cfg["compare"][1]["saccade_style"] == "Solid"
    for gone in (
        "annotations",
        "column_mapping",
        "participant_metadata",
        "trial_metadata",
        "text_metadata",
        "design_presets",
    ):
        assert gone not in cfg, gone
    json.dumps(cfg)  # must be JSON-serializable


def _collect_mapping_app():
    """Seed session_state like an active upload, then collect the mapping."""
    import streamlit as st

    from scanpath_studio.ui.wizard import _collect_column_mapping

    class _FakeUpload:
        name = "data.csv.zip"

    # Real mapping selections.
    st.session_state["col_map_fix_x"] = "CURRENT_FIX_X"
    st.session_state["col_map_words_box_format"] = "edges"
    # File-uploader widgets share the col_map_* prefix — must NOT be collected.
    st.session_state["col_map_fix_upload"] = [_FakeUpload()]
    st.session_state["col_map_words_upload"] = _FakeUpload()
    st.session_state["col_map_raw_gaze_upload"] = None
    # Unrelated key — also excluded.
    st.session_state["other_key"] = "ignored"
    st.session_state["_mapping"] = _collect_column_mapping()


def test_collect_column_mapping_excludes_uploader_widgets():
    """The mapping sweep must drop the upload boxes' file_uploader widgets, whose
    UploadedFile values aren't JSON-serializable (Save & restore download
    would crash with an active upload)."""
    import json

    at = AppTest.from_function(_collect_mapping_app)
    at.run()
    assert not at.exception
    mapping = at.session_state["_mapping"]
    assert mapping == {
        "col_map_fix_x": "CURRENT_FIX_X",
        "col_map_words_box_format": "edges",
    }
    json.dumps(mapping)  # must be JSON-serializable


def test_sparse_current_file_preserves_unmentioned_edits_and_uses_its_active_colorbar():
    at = _run(
        _restore_app,
        _config={
            "schema": 11,
            "settings": {
                "reverse_x_axis": True,
                "fixation_colorbar_length_auto": False,
                "fixation_colorbar_length": 0.4,
                "fixation_colorbar_thickness": 24,
                "saccade_style": [],
                "raw_gaze_color": "#d01020",
            },
            "editor_values": {
                "fixation_colorbar_length": 0.8,
                "fixation_colorbar_thickness": 11,
            },
        },
        global_illustration_label="Show",
        global_title_pattern="Saved title",
    )
    state = at.session_state
    assert state["global_reverse_x_axis"] is True
    assert state["global_illustration_label"] == "Show"
    assert state["global_title_pattern"] == "Saved title"
    assert state["global_fixation_colorbar_length"] == 0.4
    assert state["global_fixation_colorbar_thickness"] == 24
    assert state["global_raw_gaze_color"] == "#d01020"
    assert "saccade line style" in state["_skipped"]


def test_serializing_a_migration_preserves_the_active_legacy_colorbar():
    from scanpath_studio.figures.settings_document import read_document

    old = {
        "schema": 10,
        "coloring": {"fixation_colorbar_length": 0.4},
        "design": {
            "fixation_colorbar_length_auto": False,
            "fixation_colorbar_length": 0.8,
        },
    }
    restored = _run(_restore_app, _config=old)
    migrated = _run(_restore_app, _config=read_document(old))
    assert restored.session_state["global_fixation_colorbar_length"] == 0.8
    assert migrated.session_state["global_fixation_colorbar_length"] == 0.8


def test_current_canvas_only_changes_the_requested_dimension():
    at = _run(
        _restore_app,
        _config={"schema": 11, "canvas_px": {"width": 600}},
        global_illustration_label="Show",
        global_monitor_width_mm=500.0,
    )
    assert at.session_state["global_canvas_width"] == 600
    assert at.session_state["global_illustration_label"] == "Show"
    assert at.session_state["global_monitor_width_mm"] == 500.0


def test_a_released_file_cannot_opt_into_current_keys_by_accident():
    at = _run(
        _restore_app,
        _config={"schema": 10, "mode": "replay", "settings": {"show_fixations": False}},
        single_animate=False,
        global_show_fixations=True,
    )
    assert at.session_state["single_animate"] is False
    assert at.session_state["global_show_fixations"] is True


class TestConfigMigration:
    """The Save & restore JSON is versioned. A schema-10 upload is upgraded
    to the current schema before its fields are read, an older one is refused,
    and a newer one restores best-effort with a warning. These exercise the
    pure migration core directly (no Streamlit runtime) plus end-to-end
    restores."""

    def test_a_file_without_a_schema_reads_as_schema_10(self):
        from scanpath_studio.ui.url_state import (
            PLOT_CONFIG_SCHEMA,
            _migrate_plot_config,
        )

        plot = {"layers": {"words": False}}
        migrated, note = _migrate_plot_config(plot)
        assert note is None
        assert migrated["schema"] == PLOT_CONFIG_SCHEMA
        assert migrated["layers"] == {"words": False}
        assert (migrated, note) == _migrate_plot_config({"schema": 10, **plot})

    @pytest.mark.parametrize("schema", [9, 1, 0, -3])
    def test_a_file_from_before_schema_10_is_refused(self, schema):
        from scanpath_studio.shared.documents import DocumentError
        from scanpath_studio.ui.url_state import _migrate_plot_config

        with pytest.raises(DocumentError, match="older version") as refused:
            _migrate_plot_config({"schema": schema, "layers": {"words": False}})
        assert refused.value.older and not refused.value.newer

    @pytest.mark.parametrize("write", [str, float])
    def test_a_schema_written_as_digits_or_a_float_is_that_schema(self, write):
        # A current file whose schema was written as digits or a float goes
        # through no migration, so 5 -> 6 does not drop its mode section.
        from scanpath_studio.ui.url_state import (
            PLOT_CONFIG_SCHEMA,
            _migrate_plot_config,
        )

        config = {"schema": write(PLOT_CONFIG_SCHEMA), "mode": {"animate": True}}
        migrated, note = _migrate_plot_config(config)
        assert note is None
        assert migrated == {"schema": PLOT_CONFIG_SCHEMA, "mode": {"animate": True}}

    @pytest.mark.parametrize(
        "schema",
        [None, "banana", True, 2.5, float("inf"), float("-inf"), float("nan")],
    )
    def test_a_schema_that_is_not_a_whole_number_is_refused(self, schema):
        # json.loads accepts the Infinity / NaN literals too.
        from scanpath_studio.shared.documents import DocumentError
        from scanpath_studio.ui.url_state import _migrate_plot_config

        with pytest.raises(DocumentError, match="isn't a settings file"):
            _migrate_plot_config({"schema": schema, "layers": {}})

    def test_migrate_deep_copies_nested_sections(self):
        # The migration contract is pure dict->dict: editing a nested section of
        # the returned config must not touch the caller's input dict.
        from scanpath_studio.ui.url_state import _migrate_plot_config

        original = {"layers": {"words": False}, "coloring": {"color_by": "line"}}
        migrated, _ = _migrate_plot_config(original)
        assert migrated["layers"] is not original["layers"]
        migrated["layers"]["words"] = True
        migrated["coloring"]["color_by"] = "pass_index"
        assert original["layers"]["words"] is False  # input untouched
        assert original["coloring"]["color_by"] == "line"

    def test_migrate_newer_schema_warns_and_preserves(self):
        from scanpath_studio.ui.url_state import _migrate_plot_config

        migrated, note = _migrate_plot_config(
            {"schema": 999, "layers": {"words": True}, "future_only": 1}
        )
        assert note is not None and "newer version" in note
        # Best-effort: content is untouched (the reader ignores unknown keys).
        assert migrated["layers"] == {"words": True}
        assert migrated["future_only"] == 1

    def test_a_config_without_a_schema_restores_end_to_end(self):
        # A hand-written file (no `schema` key) applies its plot settings.
        config = _full_config()
        assert "schema" not in config
        ss = _run(_restore_app, _config=config).session_state
        assert ss["global_show_word_boxes"] is False
        assert ss["global_color_by"] == "pass_index"
        assert ss["_applied"] > 0

    def test_newer_config_restores_known_fields_end_to_end(self):
        config = dict(_full_config())
        config["schema"] = 999
        config["some_future_section"] = {"unknown": True}
        at = _run(_restore_app, _config=config)
        ss = at.session_state
        # Known fields still applied despite the newer schema; unknown ignored.
        assert ss["global_color_by"] == "pass_index"
        assert ss["_applied"] > 0
        # ...and the user is warned their config is from a newer build (this pins
        # the note -> st.toast wiring in _restore_plot_config, not just the return).
        assert any("newer version" in t.value for t in at.toast)

    def test_a_current_config_fires_no_migration_warning(self):
        # The common case must NOT nag the user.
        at = _run(_restore_app, _config=_full_config())
        assert not any("newer version" in t.value for t in at.toast)


# --- What the saved config and the recovery cache must not leave out --------


def _minimal_figure_settings(**extra) -> dict:
    """The keys `_build_studio_config` indexes without a default."""
    return {
        "show_word_boxes": True,
        "show_text": True,
        "show_fixations": True,
        "show_fixation_index": True,
        "show_saccades": True,
        "show_heatmap": False,
        "show_raw_gaze": False,
        "color_by": "duration_ms",
        "show_fixation_colorbar": False,
        "show_heatmap_colorbar": True,
        "fixation_color_range": None,
        "heatmap_color_range": None,
        "fixation_colorscale": "Blues",
        "heatmap_colorscale": "Greens",
        "marker_size_range": (8, 24),
        "fixation_index_font_size": 12,
        "fixation_index_font_color": "#000000",
        **extra,
    }


def _build_config_app():
    import pandas as pd
    import streamlit as st

    from scanpath_studio.ui.tabs import _build_studio_config
    from scanpath_studio.ui.url_state import _restore_plot_config

    config = _build_studio_config(
        selected_participant="p1",
        selected_trial="t1",
        canvas_width=1000,
        canvas_height=800,
        x_field="x",
        y_field="y",
        figure_settings=st.session_state["_figure_settings"],
        viz_settings=st.session_state["_viz_settings"],
        base_font_size=14,
        trial_raw_gaze=pd.DataFrame(),
        font_family="Arial",
        data_source="demo",
        app_version="0.0.0",
        exported_at="2026-09-23T00:00:00",
    )
    st.session_state["_config"] = config
    for key in st.session_state["_clear"]:
        st.session_state.pop(key, None)
    _, skipped = _restore_plot_config(config, pd.DataFrame(), pd.DataFrame())
    st.session_state["_skipped"] = skipped


@pytest.mark.timeout(60)
class TestSavedStateCoverage:
    def test_compared_upload_restores_by_id_after_its_name_changes(self):
        from scanpath_studio.dataio.dataset_identity import DATASET_IDS_KEY
        from scanpath_studio.shared.constants import DATASET_ALIASES_KEY

        identifier = "24" * 16
        at = _run(
            _build_config_app,
            _figure_settings=_minimal_figure_settings(),
            _viz_settings={"heatmap_metric": "duration_ms"},
            _clear=["cmp_dataset"],
            _datasets={"store-key": {}, "other": {}},
            _share_selection={
                "compare": {
                    "participant_id": "r",
                    "trial_id": "reading",
                    "source": "store-key",
                    "source_name": "Study",
                    "source_id": identifier,
                }
            },
            single_compare_toggle=True,
            **{
                DATASET_IDS_KEY: {"store-key": identifier},
                DATASET_ALIASES_KEY: {"store-key": "Renamed study", "other": "Study"},
            },
        )
        saved = at.session_state["_config"]["selection"]["compared"][0]
        assert saved["source"] == "Study"
        assert saved["source_id"] == identifier
        assert at.session_state["cmp_dataset"] == "store-key"

    def test_the_raw_gaze_layer_is_saved_as_its_switch(self):
        """Saving on a trial without raw gaze records the layer's switch, not
        the figure's *effective* value (switch AND samples), which reads off."""
        from scanpath_studio.shared.session_keys import SINGLE_PLAYBACK_SPEED

        at = _run(
            _build_config_app,
            _figure_settings=_minimal_figure_settings(show_raw_gaze=False),
            _viz_settings={"heatmap_metric": "duration_ms", "show_raw_gaze": True},
            _clear=[SINGLE_PLAYBACK_SPEED],
        )
        assert at.session_state["_config"]["settings"]["show_raw_gaze"] is True
        assert at.session_state["global_show_raw_gaze"] is True

    def test_gaze_replay_settings_round_trip_through_the_settings_file(self):
        options = {
            "gaze_history": "trail",
            "gaze_trail_ms": 275,
            "gaze_fade": True,
            "gaze_hold": True,
        }
        at = _run(
            _build_config_app,
            _figure_settings=_minimal_figure_settings(**options),
            _viz_settings={"show_raw_gaze": True},
            _clear=[f"global_{key}" for key in options],
            single_animate=True,
        )
        saved = at.session_state["_config"]
        assert saved["mode"] == "replay"
        for name, value in options.items():
            assert saved["settings"][name] == value
            assert at.session_state[f"global_{name}"] == value

    def test_the_file_holds_what_share_file_says_it_does(self):
        """Share → File says the file has the figure settings, recording
        setup and trial selection, and no trial filters, cohorts, annotations,
        column mapping or data — so a filter set in the session stays out."""
        import json

        from scanpath_studio.shared.session_keys import SINGLE_PLAYBACK_SPEED

        at = _run(
            _build_config_app,
            _figure_settings=_minimal_figure_settings(),
            _viz_settings={"heatmap_metric": "duration_ms"},
            _clear=[SINGLE_PLAYBACK_SPEED],
            filter_participants=["reader_in_a_filter"],
            col_map_words_participant="participant_from_a_mapping",
        )
        config = at.session_state["_config"]
        assert {"selection", "experimental_setup", "settings"} <= set(config)
        assert {"show_word_boxes", "color_by"} <= config["settings"].keys()
        text = json.dumps(config, default=str)
        assert "reader_in_a_filter" not in text
        assert "participant_from_a_mapping" not in text
        assert not {"filters", "annotations", "column_mapping", "groups"} & set(config)

    def test_current_file_keeps_replay_only_fixations_temporary(self):
        at = _run(
            _build_config_app,
            _figure_settings=_minimal_figure_settings(show_fixations=True),
            _viz_settings={"heatmap_metric": "duration_ms"},
            _clear=["_auto_replay_fixations"],
            single_animate=True,
            _auto_replay_fixations=True,
        )
        assert at.session_state["_config"]["mode"] == "replay"
        assert at.session_state["_config"]["replay_only_fixations"] is True
        assert at.session_state["_auto_replay_fixations"] is True

    def test_speed_legend_and_blink_flags_round_trip(self):
        from scanpath_studio.shared.session_keys import SINGLE_PLAYBACK_SPEED

        blink = {"mode": "Hide", "symbol": "star", "color": "#123456"}
        at = _run(
            _build_config_app,
            _figure_settings=_minimal_figure_settings(fixation_flags={"blink": blink}),
            _viz_settings={
                "heatmap_metric": "duration_ms",
                "show_compare_legend": True,
            },
            _clear=[SINGLE_PLAYBACK_SPEED, "global_show_legend"],
            **{SINGLE_PLAYBACK_SPEED: 4.0},
        )
        ss = at.session_state
        # Restored onto an empty frame, so only the data-dependent fields skip.
        assert "playback speed" not in ss["_skipped"]
        assert ss["_config"]["settings"]["playback_speed"] == 4.0
        assert ss["_config"]["settings"]["show_legend"] is True
        assert ss[SINGLE_PLAYBACK_SPEED] == 4.0
        assert ss["global_show_legend"] is True
        assert ss["global_fixclass_blink_mode"] == "Hide"
        assert ss["global_fixclass_blink_symbol"] == "star"
        assert ss["global_fixclass_blink_color"] == "#123456"

    def test_a_speed_the_slider_does_not_offer_is_skipped(self):
        at = _run(
            _restore_app,
            _config={"animation": {"playback_speed": 3.3}, "layers": {}},
        )
        assert "playback speed" in at.session_state["_skipped"]
        assert "single_playback_speed" not in at.session_state


def test_the_recovery_cache_keeps_compare_mode_and_the_replay_speed(tmp_path):
    from scanpath_studio.dataio import persistence

    session = {
        "single_compare_toggle": True,
        "single_compare_layout": "Side by side",
        "single_compare_stimulus": "A",
        "single_playback_speed": 2.0,
        "cmp0_fixation_color": "#111111",
        "cmp1_marker_size_range": (6, 18),
        "cmp1_label_pattern": "B!",
    }
    expected = dict(session)
    assert persistence.save_state(session, tmp_path)
    restored: dict = {}
    assert persistence.restore_state(restored, tmp_path)
    assert {key: restored.get(key) for key in expected} == expected


# --- An annotations-only backup changes no view settings ---------------------


@pytest.mark.timeout(60)
def test_restoring_annotations_leaves_the_view_settings_alone():
    """A file of notes alone changes no view setting, and the notes are not
    applied either — the file is a no-op."""
    seeded = {
        "global_show_coordinate_grid": True,
        "global_coordinate_grid_auto": False,
        "global_coordinate_grid_spacing": 250.0,
        "global_illustration_label": "Hide",
        "global_show_title": True,
        "global_title_pattern": "Mine",
    }
    config = {
        "schema": 10,
        "annotations": [{"participant_id": "p1", "trial_id": "t1", "star": True}],
    }
    ss = _run(_restore_app, _config=config, **seeded).session_state
    assert {key: ss[key] for key in seeded} == seeded
    assert ss["_applied"] == 0
    assert "trial_annotations" not in ss


@pytest.mark.parametrize("value", [None, "bad", []])
def test_malformed_released_text_section_preserves_hover_choices(value):
    at = _run(
        _restore_app,
        _config={"schema": 10, "layers": {"words": True}, "text": value},
        global_word_hover_fields=["pupil"],
        global_fixation_hover_fields=["eye"],
    )
    assert at.session_state["global_word_hover_fields"] == ["pupil"]
    assert at.session_state["global_fixation_hover_fields"] == ["eye"]


def test_sparse_file_can_reset_both_tooltip_field_lists():
    at = _run(
        _restore_app,
        _config={
            "schema": 11,
            "settings": {"word_hover_fields": None, "fixation_hover_fields": None},
        },
        global_word_hover_fields=["pupil"],
        global_fixation_hover_fields=["eye"],
    )
    assert at.session_state["global_word_hover_fields"] == [
        "text",
        "word_id",
        "line_idx",
        "total_fixation_duration_ms",
    ]
    assert at.session_state["global_fixation_hover_fields"] == [
        "order_in_trial",
        "duration_ms",
        "word_id",
    ]


def test_restore_empty_class_filters_on_each_reading():
    cfg = {
        "schema": 11,
        "settings": {"saccade_types": []},
        "compare": [{}, {"saccade_types": ["regression"]}],
    }
    at = _run(_restore_app, _config=cfg)
    assert at.session_state["global_saccade_types"] == ["none"]
    assert at.session_state["cmp1_saccade_types"] == ["regression"]
    cfg["settings"]["saccade_types"], cfg["compare"][1]["saccade_types"] = (
        ["forward"],
        [],
    )
    at.session_state["_config"] = cfg
    at.run()
    assert at.session_state["global_saccade_types"] == ["forward"]
    assert at.session_state["cmp1_saccade_types"] == ["none"]


@pytest.mark.parametrize(
    ("window", "expected"),
    [([1.0, 2.0], (1, 2)), ([0, 2], (2, 3)), ([3, 2], (2, 3)), (None, None)],
)
def test_file_restore_reports_bad_windows_and_keeps_the_previous_selection(
    window, expected
):
    config = {
        "schema": 11,
        "mode": "comparison",
        "settings": {},
        "selection": {
            "participant_id": "p1",
            "trial_id": "t2",
            "fixation_window": window,
            "compare": {
                "participant_id": "p1",
                "trial_id": "t1",
                "fixation_window": window,
            },
        },
    }
    at = _run(
        _restore_app,
        _config=config,
        single_fix_range=(2, 3),
        single_compare_fix_range=(2, 3),
    )
    for key in ("single_fix_range", "single_compare_fix_range"):
        assert at.session_state[key] == expected
    assert ("fixation index window" in at.session_state["_skipped"]) == (
        expected == (2, 3)
    )
