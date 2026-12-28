"""Tests for app.py utility functions."""

import json
from urllib.parse import parse_qs, urlsplit

import pandas as pd
import pytest

from scanpath_studio.dataio.data import compute_canvas_size
from scanpath_studio.dataio.readings import compute_trial_stats, reading_key
from scanpath_studio.shared.constants import HEBREW_SAMPLE_CHOICE
from scanpath_studio.ui import app as app_module
from scanpath_studio.ui import dataset_registry, uploads
from scanpath_studio.ui.app import (
    DEMO_CHOICE,
    UPLOAD_CHOICE,
)
from scanpath_studio.ui.trial_picker import (
    build_combo_options,
    build_comparison_options,
)
from scanpath_studio.ui.url_state import (
    _build_share_query,
    apply_url_preset,
    apply_url_trial_selection,
)


class TestBuildComboOptions:
    """Tests for build_combo_options function."""

    def test_build_combo_options_basic(self):
        fixations = pd.DataFrame(
            {
                "participant_id": ["p1", "p1", "p2"],
                "trial_id": ["t1", "t2", "t1"],
                "text_id": ["para1", "para1", "para1"],
            }
        )
        combos, labels, label_to_combo = build_combo_options(fixations)
        assert len(combos) == 3
        assert len(labels) == 3
        assert len(label_to_combo) == 3
        assert "participant_id" in combos.columns
        assert "trial_id" in combos.columns
        assert "text_id" in combos.columns

    def test_build_combo_options_with_unique_ids(self):
        fixations = pd.DataFrame(
            {
                "participant_id": ["p1", "p1"],
                "trial_id": ["t1", "t1"],
                "unique_trial_id": ["ut1", "ut1"],
                "unique_text_id": ["up1", "up1"],
            }
        )
        combos, _labels, _label_to_combo = build_combo_options(fixations)
        assert "unique_trial_id" in combos.columns or "trial_id" in combos.columns

    def test_build_combo_options_with_trial_index(self):
        fixations = pd.DataFrame(
            {
                "participant_id": ["p1", "p1"],
                "trial_id": ["t1", "t2"],
                "text_id": ["para1", "para1"],
                "TRIAL_INDEX": [1, 2],
            }
        )
        combos, _labels, _label_to_combo = build_combo_options(fixations)
        assert len(combos) == 2


class TestComputeCanvasSize:
    """Tests for compute_canvas_size."""

    def test_canvas_size_uses_data_extent(
        self, normalized_words_df, normalized_fixations_df
    ):
        width, height = compute_canvas_size(
            normalized_words_df, normalized_fixations_df
        )
        # The fixture has words extending to x=350, y=100 — expect width≥350
        assert width >= 350
        assert height >= 100

    def test_canvas_size_floor(self):
        empty = pd.DataFrame()
        width, height = compute_canvas_size(empty, empty)
        assert width >= 100
        assert height >= 100


class TestComputeTrialStats:
    """Tests for compute_trial_stats function."""

    def test_compute_trial_stats_basic(
        self, normalized_words_df, normalized_fixations_df
    ):
        stats = compute_trial_stats(normalized_words_df, normalized_fixations_df)
        assert "total_reading_time_ms" in stats
        assert "total_reading_time_s" in stats
        assert "word_count" in stats
        assert "fixation_count" in stats
        assert stats["word_count"] == len(normalized_words_df)
        assert stats["fixation_count"] == len(normalized_fixations_df)

    def test_compute_trial_stats_with_dwell_time(self):
        words = pd.DataFrame(
            {
                "participant_id": ["p1"],
                "trial_id": ["t1"],
                "trial_dwell_time_ms": [5000],
            }
        )
        fixations = pd.DataFrame(
            {
                "participant_id": ["p1", "p1"],
                "trial_id": ["t1", "t1"],
                "duration_ms": [200, 250],
            }
        )
        stats = compute_trial_stats(words, fixations)
        assert stats["total_reading_time_ms"] == 5000

    def test_compute_trial_stats_empty_fixations(self, normalized_words_df):
        empty_fixations = pd.DataFrame()
        stats = compute_trial_stats(normalized_words_df, empty_fixations)
        assert stats["fixation_count"] == 0
        assert stats["total_reading_time_ms"] == 0


class TestBuildComparisonOptions:
    """Tests for build_comparison_options function."""

    def test_same_text_and_same_participant_lead(self):
        combos = pd.DataFrame(
            {
                "participant_id": ["p1", "p1", "p2"],
                "trial_id": ["t1", "t2", "t1"],
                "text_id": ["para1", "para1", "para1"],
            }
        )
        options = build_comparison_options(
            combos, "p1", "t1", "para1", include_primary=False
        )
        # (participant, trial, label, markers). p1/t2 is same participant AND same
        # text → both markers, sorts first; p2/t1 is same text only → 📄.
        assert [(o[0], o[1]) for o in options] == [("p1", "t2"), ("p2", "t1")]
        assert "📄" in options[0][3] and "👤" in options[0][3]
        assert options[1][3] == "📄"
        assert options[0][2].endswith("t2")  # label shows the trial id

    def test_same_text_leads_the_rest(self):
        combos = pd.DataFrame(
            {
                "participant_id": ["p1", "p2", "p3"],
                "trial_id": ["t1", "t1", "t1"],
                "text_id": ["para1", "para1", "para2"],
            }
        )
        options = build_comparison_options(
            combos, "p1", "t1", "para1", include_primary=False
        )
        # Same-text (📄) trial leads, then the different-text one (no marker).
        assert [(o[0], o[1]) for o in options] == [("p2", "t1"), ("p3", "t1")]
        assert options[0][3] == "📄"
        assert options[1][3] == ""

    def test_include_primary_false_leaves_the_primary_out(self):
        combos = pd.DataFrame(
            {
                "participant_id": ["p1", "p2"],
                "trial_id": ["t1", "t1"],
                "text_id": ["para1", "para2"],
            }
        )
        options = build_comparison_options(
            combos, "p1", "t1", None, include_primary=False
        )
        # Asked for "anything else", the primary trial is left out, and the
        # other trial shares neither text nor reader, so it carries no marker.
        assert options == [("p2", "t1", "t1", "")]

    def test_build_comparison_options_with_unique_text_id(self):
        # unique_text_id, when present, decides "same text" over text_id: p2
        # shares it under another text_id, p3 shares only the text_id.
        combos = pd.DataFrame(
            {
                "participant_id": ["p1", "p2", "p3"],
                "trial_id": ["t1", "t1", "t1"],
                "unique_text_id": ["up1", "up1", "up2"],
                "text_id": ["para1", "para2", "para1"],
            }
        )
        options = build_comparison_options(combos, "p1", "t1", "up1")
        # The selected trial stays in the pool (include_primary), first.
        assert [(o[0], o[1], o[3]) for o in options] == [
            ("p1", "t1", "📄👤"),
            ("p2", "t1", "📄"),
            ("p3", "t1", ""),
        ]


class _FakeSt:
    """Minimal stand-in for the ``streamlit`` module used by the Share helpers.

    ``_build_share_query`` / ``apply_url_trial_selection`` only touch
    ``st.session_state`` and ``st.query_params`` (both dict-like), so swapping the
    module-level ``st`` for this lets us unit-test the link logic without a
    running Streamlit script.
    """

    def __init__(self):
        self.session_state = {}
        self.query_params = {}
        self.warnings: list[str] = []

    def warning(self, *args, **kwargs):  # recorded, so a test can assert on it
        self.warnings.append(" ".join(str(arg) for arg in args))


@pytest.fixture
def fake_st(monkeypatch):
    fake = _FakeSt()
    # The share/deep-link helpers live in url_state; patch its module-level
    # `st` (and app's and the dataset registry's, for the callers there) so the
    # link logic runs headless.
    from scanpath_studio.ui import url_state as url_state_module

    monkeypatch.setattr(app_module, "st", fake)
    monkeypatch.setattr(dataset_registry, "st", fake)
    monkeypatch.setattr(url_state_module, "st", fake)
    return fake


@pytest.mark.parametrize("width, expected_height", [(1920, 480), (1200, 750)])
def test_named_drawing_keeps_gaze_and_respects_screen_edits(
    fake_st, width, expected_height
):
    from scanpath_studio.figures.authoring import (
        authoring_json,
        layout_text,
        sample_draft,
    )

    text, layout, events = sample_draft()
    original_gaze = pd.DataFrame({"x": [17]})
    setup = {"canvas_width": width, "canvas_height": 480, "monitor_width_mm": 470}
    updated = pd.DataFrame({"duration_ms": [430]})
    fake_st.session_state.update(
        {
            "data_source_choice": "Class example",
            "_datasets": {
                "Class example": {
                    "words": layout_text(text, **layout),
                    "authoring": authoring_json(text, events, layout=layout),
                    "raw_gaze": original_gaze,
                    "setup": setup,
                }
            },
        }
    )
    app_module._save_authored_dataset(
        "unused copy name",
        {
            "words": pd.DataFrame(),
            "fixations": updated,
            "authoring": "new",
            "setup": {**setup, "canvas_width": 1200, "canvas_height": 750},
        },
    )
    saved = fake_st.session_state["_datasets"]["Class example"]
    assert saved["raw_gaze"] is original_gaze
    assert saved["setup"] == {**setup, "canvas_height": expected_height}
    assert saved["fixations"] is updated and saved["authoring"] == "new"


@pytest.mark.parametrize(
    "requested", ["Hand-drawn sample", "Hand-drawn sample (Hebrew)", "My scanpath"]
)
def test_drawing_saved_under_a_sample_name_is_marked_saved(fake_st, requested):
    fake_st.session_state["data_source_choice"] = HEBREW_SAMPLE_CHOICE
    app_module._save_authored_dataset(
        requested, {"words": pd.DataFrame(), "fixations": pd.DataFrame()}
    )
    assert list(fake_st.session_state["_datasets"]) == [f"{requested} (saved)"]


def _assert_full_viz_panel_query(parsed):
    """Assert the share query carries every Visualization-panel setting."""
    assert parsed["hollow_fixations"] == ["1"]
    assert parsed["show_saccade_arrows"] == ["1"]
    assert parsed["saccade_style"] == ["Dashed"]
    assert parsed["saccade_color"] == ["#123456"]
    assert parsed["saccade_width"] == ["4.5"]
    assert parsed["saccade_color_mode"] == ["By type"]
    assert parsed["saccade_color_regression"] == ["#010203"]
    assert parsed["saccade_render_mode"] == ["Arc"]
    assert parsed["fixation_snap_to_line"] == ["1"]
    assert parsed["fixation_snap_position"] == ["0.25"]
    assert parsed["autoplay"] == ["0"]
    assert parsed["stimulus_image_opacity"] == ["0.5"]
    assert parsed["text_color"] == ["#0a0b0c"]
    assert parsed["highlight_text_color"] == ["#fedcba"]
    assert parsed["color_by"] == ["duration_ms"]
    assert parsed["heatmap_style"] == ["Smoothed"]
    assert parsed["heatmap_norm"] == ["Log"]
    assert parsed["marker_size_range"] == ["10,30"]
    assert parsed["fixation_index_font_size"] == ["18"]
    assert parsed["fixation_index_position"] == ["inside"]
    assert parsed["line_spacing"] == ["2.5"]
    assert parsed["scale_text_to_boxes"] == ["0"]


def _assert_full_viz_panel_restored(ss):
    """Assert the session state restored from the full Visualization-panel link."""
    assert ss["global_show_word_boxes"] is False
    assert ss["global_hollow_fixations"] is True
    assert ss["global_show_saccade_arrows"] is True
    assert ss["global_saccade_style"] == "Dashed"
    assert ss["global_saccade_color"] == "#123456"
    assert ss["global_saccade_width"] == 4.5
    assert ss["global_saccade_color_mode"] == "By type"
    assert ss["global_saccade_color_regression"] == "#010203"
    assert ss["global_saccade_render_mode"] == "Arc"
    assert ss["global_fixation_snap_to_line"] is True
    assert ss["global_fixation_snap_position"] == 0.25
    assert ss["global_autoplay"] is False
    assert ss["global_stimulus_image_opacity"] == 0.5
    assert ss["global_text_color"] == "#0a0b0c"
    assert ss["global_highlight_text_color"] == "#fedcba"
    assert ss["global_color_by"] == "duration_ms"
    assert ss["global_heatmap_style"] == "Smoothed"
    assert ss["global_heatmap_norm"] == "Log"
    assert ss["global_marker_size_range"] == (10, 30)
    assert ss["global_fixation_index_font_size"] == 18
    assert ss["global_fixation_index_position"] == "inside"
    assert ss["global_line_spacing"] == 2.5
    assert ss["global_scale_text_to_boxes"] is False


class TestBuildShareQuery:
    """The Share button's deep-link builder (inverse of the URL preset parser)."""

    @pytest.mark.parametrize("use_palette_styles", [True, False])
    def test_print_comparison_round_trips_both_readers_styles(
        self, fake_st, use_palette_styles
    ):
        from scanpath_studio.figures.compared_readings import ComparedReading
        from scanpath_studio.figures.presets import palette_state
        from scanpath_studio.ui.controls import compare_style_defaults

        palette = "Print / grayscale"
        styles = palette_state(palette, include_compare=True)
        fake_st.session_state.update(styles, global_palette=palette)
        if not use_palette_styles:
            fake_st.session_state.update(compare_style_defaults())
        fake_st.session_state["_share_selection"] = {
            "participant_id": "a",
            "trial_id": "1",
            "compare": {"participant_id": "b", "trial_id": "2"},
            # C and D too, whose styles ride beside the readings they name.
            "compare_extras": [
                ComparedReading("c", "3", slot=2),
                ComparedReading("d", "4", slot=3),
            ],
        }
        expected = {k: fake_st.session_state[k] for k in styles if k.startswith("cmp")}
        query, _ = _build_share_query(DEMO_CHOICE)
        fake_st.query_params = {k: v[0] for k, v in parse_qs(query).items()}
        fake_st.session_state.clear()
        apply_url_preset()
        for key, value in expected.items():
            assert fake_st.session_state[key] == value

    def test_renamed_drawing_shares_its_display_name_and_portable_draft(self, fake_st):
        from scanpath_studio.figures.authoring import authoring_json, sample_draft
        from scanpath_studio.shared.constants import DATASET_ALIASES_KEY
        from scanpath_studio.ui.url_state import _snippet_source

        text, layout, events = sample_draft()
        key = "original-name"
        fake_st.session_state.update(
            {
                "_datasets": {
                    key: {"authoring": authoring_json(text, events, layout=layout)}
                },
                DATASET_ALIASES_KEY: {key: "Class example"},
            }
        )
        query, notes = _build_share_query(key)
        params = parse_qs(query)
        assert params["dataset"] == ["Class example"]
        assert params["dataset_id"] and params["dataset_digest"]
        assert "**Class example**" in notes[0]
        assert _snippet_source(key).options["path"] == "Class-example.json"

    @pytest.mark.parametrize(
        ("source", "token"),
        [
            ("Hand-drawn sample", "manual_sample"),
            (HEBREW_SAMPLE_CHOICE, "manual_sample_he"),
        ],
    )
    def test_manual_sample_link_is_scoped_to_the_sample(self, fake_st, source, token):
        from scanpath_studio.figures.authoring import (
            DEFAULT_LAYOUT,
            default_events,
            layout_text,
        )

        private = default_events(layout_text("Private draft"))
        fake_st.session_state["author_text"] = "Private draft"
        fake_st.session_state["_manual_scanpath_drafts"] = {
            app_module.AUTHOR_CHOICE: ("Private draft", dict(DEFAULT_LAYOUT), private)
        }
        query, _ = _build_share_query(source)
        params = parse_qs(query)
        assert params["source"] == [token]
        assert "author_text" not in params and "author_events" not in params
        sample = default_events(layout_text("Sample"))
        layout = {**DEFAULT_LAYOUT, "right_to_left": 1}
        fake_st.session_state["_manual_scanpath_drafts"] = {
            source: ("Sample", layout, sample)
        }
        query, _ = _build_share_query(source)
        fake_st.query_params = {k: v[0] for k, v in parse_qs(query).items()}
        fake_st.session_state.clear()
        assert apply_url_preset() == token
        text, restored_layout, events = fake_st.session_state[
            "_manual_scanpath_drafts"
        ][source]
        assert (text, restored_layout) == ("Sample", layout)
        assert events.to_dict("records") == sample.to_dict("records")

    def test_demo_source_selection_and_toggles(self, fake_st):
        fake_st.session_state = {
            "_share_selection": {"participant_id": "p1", "trial_id": "t3"},
            "global_show_saccades": True,
            "global_show_heatmap": False,
            "global_fixation_colorscale": "Viridis",
            "single_animate": True,
        }
        query, caveats = _build_share_query(DEMO_CHOICE)
        parsed = parse_qs(query)
        assert parsed["source"] == ["demo"]
        assert parsed["participant"] == ["p1"]
        assert parsed["trial_id"] == ["t3"]
        # A layer left ON is shared as 1, a layer turned OFF as 0 (not dropped).
        assert parsed["show_saccades"] == ["1"]
        assert parsed["show_heatmap"] == ["0"]
        assert parsed["fixation_colorscale"] == ["Viridis"]
        assert parsed["tab"] == ["animation"]
        assert caveats == []

    @pytest.mark.parametrize(
        ("participant", "trial", "screen"),
        [
            ("p2", "t2", None),
            ("cohort:reader-7", "passage:trial-2", "page:1"),
            ("a\\b:", "50% & co/ü", "s 1"),
        ],
    )
    def test_compared_ids_round_trip_whatever_they_hold(
        self, fake_st, participant, trial, screen
    ):
        """B's ids travel in one `compare=` value, so a colon inside one must
        not move the split."""
        from scanpath_studio.ui.url_state import PENDING_COMPARE_STATE_KEY

        compare = {"participant_id": participant, "trial_id": trial}
        fake_st.session_state = {
            "_share_selection": {
                "participant_id": "p1",
                "trial_id": "t1",
                "compare": {**compare, "screen_id": screen},
            },
        }
        query, _ = _build_share_query(DEMO_CHOICE)
        fake_st.session_state = {}
        fake_st.query_params = {k: v[0] for k, v in parse_qs(query).items()}
        apply_url_preset()
        assert fake_st.session_state[PENDING_COMPARE_STATE_KEY] == compare
        assert fake_st.session_state.get("single_compare_screen_id") == screen

    def test_an_older_compare_link_still_restores(self, fake_st):
        from scanpath_studio.ui.url_state import PENDING_COMPARE_STATE_KEY

        fake_st.query_params = {"compare": "p2:t2"}
        apply_url_preset()
        assert fake_st.session_state[PENDING_COMPARE_STATE_KEY] == {
            "participant_id": "p2",
            "trial_id": "t2",
        }

    def test_uploaded_source_warns_and_omits_source(self, fake_st):
        fake_st.session_state = {
            "_share_selection": {"participant_id": "p1", "trial_id": "t1"},
        }
        query, caveats = _build_share_query(UPLOAD_CHOICE)
        parsed = parse_qs(query)
        # An uploaded dataset can't be rebuilt from a URL — no source param, and
        # the user is warned, but the selection/settings still go in the link.
        assert "source" not in parsed
        assert parsed["trial_id"] == ["t1"]
        assert len(caveats) == 1

    def test_no_selection_yields_settings_only(self, fake_st):
        fake_st.session_state = {"global_show_word_boxes": True}
        query, _ = _build_share_query(DEMO_CHOICE)
        parsed = parse_qs(query)
        assert "participant" not in parsed
        assert "trial_id" not in parsed
        assert parsed["show_word_boxes"] == ["1"]

    def test_serializes_full_viz_panel_and_round_trips(self, fake_st):
        # The whole Visualization-controls panel must travel in the link (not just
        # a handful of toggles) and survive a build → apply round-trip.
        fake_st.session_state = {
            "_share_selection": {"participant_id": "p1", "trial_id": "t3"},
            "global_show_word_boxes": False,
            "global_hollow_fixations": True,
            "global_show_saccade_arrows": True,
            "global_saccade_style": "Dashed",
            "global_saccade_color": "#123456",
            "global_saccade_width": 4.5,
            "global_saccade_color_mode": "By type",
            "global_saccade_color_regression": "#010203",
            "global_saccade_render_mode": "Arc",
            "global_fixation_snap_to_line": True,
            "global_fixation_snap_position": 0.25,
            "global_autoplay": False,
            "global_stimulus_image_opacity": 0.5,
            "global_text_color": "#0a0b0c",
            "global_highlight_text_color": "#fedcba",
            "global_color_by": "duration_ms",
            "global_heatmap_style": "Smoothed",
            "global_heatmap_norm": "Log",
            "global_marker_size_range": (10, 30),
            "global_fixation_index_font_size": 18,
            "global_fixation_index_position": "inside",
            "global_line_spacing": 2.5,
            "global_scale_text_to_boxes": False,
        }
        query, _ = _build_share_query(DEMO_CHOICE)
        parsed = parse_qs(query)
        _assert_full_viz_panel_query(parsed)

        # Apply the same link into a fresh session → settings restored.
        fake_st.session_state = {}
        fake_st.query_params = {k: v[0] for k, v in parsed.items()}
        apply_url_preset()
        ss = fake_st.session_state
        _assert_full_viz_panel_restored(ss)

    def test_links_skip_invalid_figure_values_and_clamp_widget_limits(self, fake_st):
        fake_st.query_params = {
            "marker_size_range": "1,99",  # widget bounds [4, 40]
            "line_spacing": "999",  # bounds [1.0, 10.0]
            "saccade_width": "99",  # bounds [0.5, 10.0]
            "fixation_index_font_size": "1000",  # bounds [6, 72]
        }
        apply_url_preset()
        ss = fake_st.session_state
        assert ss["global_marker_size_range"] == (4, 40)
        assert ss["global_line_spacing"] == 10.0
        assert "global_saccade_width" not in ss
        assert ss["global_fixation_index_font_size"] == 72

    def test_malformed_range_url_value_is_skipped(self, fake_st):
        # Malformed range params are caught and skipped (no crash, key not set).
        fake_st.query_params = {
            "marker_size_range": "notarange",
            "fixation_color_range": "10",  # only one value
        }
        apply_url_preset()  # must not raise
        ss = fake_st.session_state
        assert "global_marker_size_range" not in ss
        assert "global_fixation_color_range" not in ss

    def test_animation_frame_grid_round_trips(self, fake_st):
        # A link that says "look at this replay" has to
        # reproduce the same smoothness, so the grid rides the URL.
        fake_st.session_state = {
            "_share_selection": {"participant_id": "p1", "trial_id": "t1"},
            "global_anim_grid_step_ms": 250,
            "global_anim_max_frames": 120,
        }
        query, _ = _build_share_query(DEMO_CHOICE)
        parsed = parse_qs(query)
        assert parsed["anim_grid_step_ms"] == ["250"]
        assert parsed["anim_max_frames"] == ["120"]

        fake_st.session_state = {}
        fake_st.query_params = {k: v[0] for k, v in parsed.items()}
        apply_url_preset()
        assert fake_st.session_state["global_anim_grid_step_ms"] == 250
        assert fake_st.session_state["global_anim_max_frames"] == 120

    def test_an_out_of_range_frame_grid_link_is_clamped(self, fake_st):
        # A hand-crafted link must not hand the widget a value outside its range
        # — Streamlit raises when session state falls outside a slider's bounds.
        fake_st.query_params = {
            "anim_grid_step_ms": "99999",
            "anim_max_frames": "1",
        }
        apply_url_preset()
        assert fake_st.session_state["global_anim_grid_step_ms"] == 500
        assert fake_st.session_state["global_anim_max_frames"] == 30

    def test_a_onestop_regime_shares_as_its_own_token(self, fake_st):
        # Each OneStop regime is its own dataset and its own token.
        from scanpath_studio.shared.constants import ONESTOP_REGIME_CHOICES

        fake_st.session_state = {
            "_share_selection": {"participant_id": "p1", "trial_id": "t1"},
        }
        query, _ = _build_share_query(ONESTOP_REGIME_CHOICES["repeated"])
        parsed = parse_qs(query)
        assert parsed["source"] == ["onestop_repeated"]

        fake_st.session_state = {}
        fake_st.query_params = {k: v[0] for k, v in parsed.items()}
        assert apply_url_preset() == "onestop_repeated"

    def test_authored_link_restores_the_text_and_events_together(self, fake_st):
        events = [{"word_id": 2, "x": 123, "y": 45, "duration_ms": 456}]
        fake_st.query_params = {
            "source": "author",
            "author_text": "alpha beta",
            "author_events": json.dumps(events),
        }
        assert apply_url_preset() == "author"
        ss = fake_st.session_state
        text, _, restored = ss["_manual_scanpath_drafts"][app_module.AUTHOR_CHOICE]
        assert text == "alpha beta"
        assert restored[list(events[0])].to_dict("records") == events
        # Normalized on the way in: the stable id/order a link may omit.
        assert restored[["fixation_id", "order_in_trial"]].to_dict("records") == [
            {"fixation_id": 1, "order_in_trial": 1}
        ]

    @pytest.mark.parametrize(
        "raw",
        [
            '[{"x":100},1]',  # mixed list
            "[1, 2]",  # scalars
            "42",  # a scalar, not a list
            '{"x": 100}',  # an object, not a list
            "[{",  # malformed JSON
            '[{"x": [1, 2]}]',  # non-scalar value
            '[{"x": {"a": 1}}]',  # nested object
            '[{"colour": "red"}]',  # an object that names no event field
        ],
    )
    def test_malformed_authored_events_warn_and_keep_text(self, fake_st, raw):
        fake_st.query_params = {
            "source": "author",
            "author_text": "alpha beta",
            "author_events": raw,
        }
        assert apply_url_preset() == "author"
        ss = fake_st.session_state
        assert (
            ss["_manual_scanpath_drafts"][app_module.AUTHOR_CHOICE][0] == "alpha beta"
        )
        assert any("unreadable authored scanpath" in str(w) for w in fake_st.warnings)


class TestExplicitReaderIsBinding:
    """A named reader is never swapped for another reader's same-named trial."""

    _COMBOS = pd.DataFrame(
        {"participant_id": ["other-reader"], "trial_id": ["trial-1"]}
    )

    def test_a_filtered_out_reader_is_not_substituted(self, fake_st):
        from scanpath_studio.ui.url_state import _restore_selection

        selection = {"participant_id": "requested-reader", "trial_id": "trial-1"}
        assert _restore_selection(selection, self._COMBOS) is False
        assert "single_trial_id" not in fake_st.session_state

    def test_a_participant_free_request_takes_a_unique_trial(self, fake_st):
        from scanpath_studio.ui.url_state import _restore_selection

        assert _restore_selection({"trial_id": "trial-1"}, self._COMBOS) is True
        assert fake_st.session_state["single_trial_id"] == reading_key(
            "other-reader", "trial-1"
        )

    def test_the_in_app_open_says_why_it_could_not_navigate(self, fake_st):
        from scanpath_studio.ui.url_state import (
            PENDING_TRIAL_KEY,
            apply_pending_trial_selection,
        )

        fake_st.session_state[PENDING_TRIAL_KEY] = {
            "participant_id": "requested-reader",
            "trial_id": "trial-1",
            "screen_id": None,
        }
        miss = apply_pending_trial_selection(self._COMBOS)
        assert miss is not None
        assert miss.message == (
            "Couldn't open that trial: participant requested-reader's trial "
            "trial-1 isn't in the filtered trials."
        )
        assert PENDING_TRIAL_KEY not in fake_st.session_state
        assert "single_trial_id" not in fake_st.session_state

    def test_the_in_app_open_still_opens_a_reading_in_the_pool(self, fake_st):
        from scanpath_studio.ui.url_state import (
            PENDING_TRIAL_KEY,
            apply_pending_trial_selection,
        )

        fake_st.session_state[PENDING_TRIAL_KEY] = {
            "participant_id": "other-reader",
            "trial_id": "trial-1",
            "screen_id": None,
        }
        assert apply_pending_trial_selection(self._COMBOS) is None
        assert fake_st.session_state["single_trial_id"] == reading_key(
            "other-reader", "trial-1"
        )


class TestApplyUrlTrialSelection:
    """The ``?trial_id=`` deep link → trial-picker seeding (applied once)."""

    def _combos(self):
        return pd.DataFrame(
            {
                "participant_id": ["p1", "p1", "p2"],
                "trial_id": ["t1", "t2", "t3"],
            }
        )

    def test_lands_on_exact_trial_id(self, fake_st):
        fake_st.query_params = {"participant": "p1", "trial_id": "t2"}
        apply_url_trial_selection(self._combos())
        assert fake_st.session_state["single_select_trial_mode"] == "Trial"
        assert fake_st.session_state["single_trial_id"] == reading_key("p1", "t2")
        assert fake_st.session_state["_url_trial_applied"] is True

    def test_seeds_every_selection_prefix(self, fake_st):
        # The Scanpath ("single") picker is seeded from the link. Comparisons
        # reuse that same selection, so there's no second "multi" picker to
        # seed — _SELECTION_PREFIXES is just ("single",).
        fake_st.query_params = {"trial_id": "t2"}
        apply_url_trial_selection(self._combos())
        assert fake_st.session_state["single_trial_id"] == reading_key("p1", "t2")
        assert "multi_trial_id" not in fake_st.session_state

    def test_trial_id_alone_without_participant(self, fake_st):
        # A ?trial_id= link with no ?participant= must still land on the trial.
        fake_st.query_params = {"trial_id": "t3"}
        apply_url_trial_selection(self._combos())
        assert fake_st.session_state["single_trial_id"] == reading_key("p2", "t3")
        assert fake_st.session_state["_url_trial_applied"] is True

    def test_noop_without_trial_id(self, fake_st):
        fake_st.query_params = {}
        apply_url_trial_selection(self._combos())
        assert "single_trial_id" not in fake_st.session_state

    def test_an_empty_pool_does_not_burn_guard(self, fake_st):
        # `combos` still loading (empty) must NOT stamp the once-flag, so a later
        # rerun (e.g. once an async shard finishes loading) can still land it.
        fake_st.query_params = {"trial_id": "t2"}
        assert apply_url_trial_selection(pd.DataFrame()) is None
        assert "single_trial_id" not in fake_st.session_state
        assert "_url_trial_applied" not in fake_st.session_state

    def test_a_miss_is_reported_and_consumed(self, fake_st):
        # The pool answered "not here": say why, and never retry — a retry would
        # jump the picker when a filter change brings the reader back.
        fake_st.query_params = {"participant": "p9", "trial_id": "t1"}
        miss = apply_url_trial_selection(self._combos())
        assert miss is not None
        assert miss.message == (
            "The link's trial couldn't be opened: participant p9's trial t1 "
            "isn't in the filtered trials."
        )
        assert "single_trial_id" not in fake_st.session_state
        assert fake_st.session_state["_url_trial_applied"] is True
        assert apply_url_trial_selection(self._combos()) is None

    @pytest.mark.parametrize(
        ("participant", "trial", "reason", "hidden"),
        [
            (
                "p9",
                "t1",
                "participant p9's trial t1 is hidden by the trial filters",
                True,
            ),
            ("p1", "t9", "this dataset has no trial t9 for participant p1", False),
            (None, "t9", "this dataset has no trial t9", False),
            (None, "t4", "trial t4 is hidden by the trial filters", True),
            (
                None,
                "t5",
                "trial t5 belongs to 2 participants and no participant is given",
                False,
            ),
        ],
    )
    def test_a_miss_says_whether_the_filters_hide_the_reading(
        self, fake_st, participant, trial, reason, hidden
    ):
        fake_st.query_params = {"trial_id": trial}
        if participant:
            fake_st.query_params["participant"] = participant
        everything = pd.DataFrame(
            {
                "participant_id": ["p1", "p9", "p3", "p1", "p9"],
                "trial_id": ["t1", "t1", "t4", "t5", "t5"],
            }
        )
        miss = apply_url_trial_selection(self._combos(), lambda: everything)
        assert miss is not None
        assert miss.message == f"The link's trial couldn't be opened: {reason}."
        assert (miss.hidden is not None) is hidden
        if hidden:
            assert miss.hidden["trial_id"] == trial

    def test_a_hidden_readings_picked_items_wait_with_it(self, fake_st):
        fake_st.query_params = {
            "participant": "p9",
            "trial_id": "t1",
            "selected_fixations": "2",
        }
        picks = {"single_selected_fixations": ["2"]}
        fake_st.session_state.update(picks)
        everything = pd.DataFrame({"participant_id": ["p9"], "trial_id": ["t1"]})
        miss = apply_url_trial_selection(self._combos(), lambda: everything)
        assert miss is not None and miss.hidden is not None
        assert miss.hidden["picked_items"] == picks
        assert not picks.keys() & fake_st.session_state.keys()

    def test_an_ambiguous_participant_free_trial_is_reported(self, fake_st):
        fake_st.query_params = {"trial_id": "t1"}
        combos = pd.DataFrame({"participant_id": ["p1", "p2"], "trial_id": ["t1"] * 2})
        miss = apply_url_trial_selection(combos)
        assert miss is not None and "belongs to 2 participants" in miss.message
        assert miss.hidden is None
        assert "single_trial_id" not in fake_st.session_state

    def test_applies_only_once(self, fake_st):
        # Once applied, a later rerun must not re-seed the picker (so the user's
        # in-app navigation after following the link sticks).
        fake_st.query_params = {"trial_id": "t2"}
        fake_st.session_state = {"_url_trial_applied": True, "single_trial_id": "t9"}
        apply_url_trial_selection(self._combos())
        assert fake_st.session_state["single_trial_id"] == "t9"

    def test_a_link_naming_the_second_reader_of_a_shared_id_seeds_that_reading(
        self, fake_st
    ):
        """The picker's key names the reading, not the id both share."""
        fake_st.query_params = {"participant": "p2", "trial_id": "t1"}
        combos = pd.DataFrame({"participant_id": ["p1", "p2"], "trial_id": ["t1"] * 2})
        assert apply_url_trial_selection(combos) is None
        assert fake_st.session_state["single_trial_id"] == reading_key("p2", "t1")
        assert fake_st.session_state["_single_trial_chosen"] == reading_key("p2", "t1")


class TestDatasetFont:
    """`_dataset_font` reads the stimulus typeface a dataset stamps on its words."""

    def test_reads_stamped_font(self):
        words = pd.DataFrame(
            {
                "stimulus_font_px": [28.0, 28.0],
                "stimulus_font_family": ["'Noto Sans Mono CJK SC', monospace"] * 2,
            }
        )
        assert app_module._dataset_font(words) == (
            28.0,
            "'Noto Sans Mono CJK SC', monospace",
        )

    def test_none_when_absent_or_empty(self):
        assert app_module._dataset_font(pd.DataFrame()) == (None, None)
        assert app_module._dataset_font(pd.DataFrame({"x": [1]})) == (None, None)

    def test_px_without_family(self):
        words = pd.DataFrame({"stimulus_font_px": [20.0]})
        assert app_module._dataset_font(words) == (20.0, None)


class TestStimulusFontInstallHint:
    """`_stimulus_font_install_hint` names the font to install + a download link."""

    def test_cjk_font_points_at_noto(self):
        name, url = app_module._stimulus_font_install_hint(
            "'Noto Sans Mono CJK SC', 'Noto Sans CJK SC', monospace"
        )
        assert name == "Noto Sans Mono CJK SC"
        assert "noto-cjk" in url

    def test_other_named_font_links_to_google_fonts(self):
        name, url = app_module._stimulus_font_install_hint("'Courier Prime', monospace")
        assert name == "Courier Prime"
        # The *host*, not a substring: "fonts.google.com" anywhere in the
        # string would also be satisfied by `evil.com/?x=fonts.google.com`,
        # so the substring form asserted less than it looked like it did.
        assert urlsplit(url).hostname == "fonts.google.com"
        assert "Courier+Prime" in url

    def test_no_hint_for_generic_or_missing(self):
        # A bare CSS generic has nothing to install; None stays None.
        assert app_module._stimulus_font_install_hint("monospace") is None
        assert app_module._stimulus_font_install_hint(None) is None
        assert app_module._stimulus_font_install_hint("") is None


class TestResolveDataDir:
    """`resolve_data_dir` anchors relative data dirs to the project root so the
    found/download status is correct regardless of the process cwd."""

    def test_relative_path_anchored_to_project_root(self):
        resolved = dataset_registry.resolve_data_dir("data/OneStop")
        root = dataset_registry._project_root()
        assert resolved == str((root / "data/OneStop").resolve())
        # Independent of cwd — same result no matter where we're called from.
        import os

        cwd = os.getcwd()
        try:
            os.chdir(os.path.dirname(cwd))
            assert dataset_registry.resolve_data_dir("data/OneStop") == resolved
        finally:
            os.chdir(cwd)

    def test_absolute_path_used_verbatim(self, tmp_path):
        p = str(tmp_path)
        assert dataset_registry.resolve_data_dir(p) == p

    def test_an_installed_copy_anchors_to_a_user_data_home(self, monkeypatch, tmp_path):
        """Installed, the folder above the package is `site-packages`, so data
        dirs anchor to a user data home instead, or ⬇ Download would write
        corpora into the environment. A source checkout is recognised by the
        `pyproject.toml` beside the package."""
        package = tmp_path / "site-packages" / "scanpath_studio"
        package.mkdir(parents=True)
        monkeypatch.setattr(
            dataset_registry, "__file__", str(package / "ui" / "dataset_registry.py")
        )
        monkeypatch.setenv("SCANPATH_STUDIO_DATA_HOME", str(tmp_path / "home"))
        assert dataset_registry.resolve_data_dir("data/OneStop") == str(
            (tmp_path / "home" / "data/OneStop").resolve()
        )
        monkeypatch.delenv("SCANPATH_STUDIO_DATA_HOME")
        monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
        if dataset_registry.os.name != "nt":
            assert (
                dataset_registry._project_root() == tmp_path / "xdg" / "scanpath-studio"
            )
        assert "site-packages" not in str(dataset_registry._project_root())

    def test_a_source_checkout_still_anchors_to_the_repo(self):
        from pathlib import Path

        repo = Path(app_module.__file__).resolve().parents[2]
        assert (repo / "pyproject.toml").is_file()
        assert dataset_registry._project_root() == repo

    def test_blank_stays_blank(self):
        assert dataset_registry.resolve_data_dir("") == ""
        assert dataset_registry.resolve_data_dir("  ") == ""

    def test_user_expansion(self):
        # A leading ~ expands to the home dir (absolute → used verbatim after that).
        from pathlib import Path

        resolved = dataset_registry.resolve_data_dir("~/somewhere")
        assert resolved == str(Path("~/somewhere").expanduser())


@pytest.mark.timeout(180)
@pytest.mark.parametrize("view", ["Scanpath", "Corpus Analysis", "Data"])
def test_every_view_installs_every_page_script_from_one_carrier(view):
    """One zero-height carrier, drawn on every view and every run, holds every
    script the page installs (`page_scripts.always_on`): the LTR locale, the
    tooltip owner, the trial-change card, the keyboard shortcuts and the rest.
    No other frame carries any of them."""
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.shared import constants
    from scanpath_studio.ui import page_scripts
    from tests.conftest import APP_SCRIPT, iframe_sources, pin_view

    views = {
        "Scanpath": constants.VIEW_SCANPATH,
        "Corpus Analysis": constants.VIEW_CORPUS,
        "Data": constants.VIEW_DATA,
    }
    scripts = page_scripts.always_on()
    carrier = page_scripts.carrier_html(scripts)
    at = AppTest.from_file(APP_SCRIPT, default_timeout=150)
    pin_view(at, views[view])
    for _run in range(2):
        at.run()
        assert not at.exception, at.exception
        frames = iframe_sources(at._tree)
        holders = [frame for frame in frames if carrier in frame]
        assert len(holders) == 1
        assert 'body style="margin:0;overflow:hidden"' in holders[0]
        for script in scripts:
            named = [frame for frame in frames if json.dumps(script.id) in frame]
            assert named == holders, script.id


class TestConvertPairReportsItsParts:
    """Normalization reports its three parts (words, fixations, cross-checks),
    so a cancelled normalization has a checkpoint partway through instead of
    only at the very end — on a real corpus this stage alone is a ~20 s wait."""

    def _convert(self) -> None:
        """The app's uncached conversion of a (words, fixations) pair."""
        from scanpath_studio.dataio import data as data_module
        from tests.synthetic_data import make_synthetic_fixations, make_synthetic_words

        words = make_synthetic_words()
        fixations = make_synthetic_fixations()
        word_schema = data_module.propose_word_schema(words)
        fixation_schema = data_module.propose_fixation_schema(fixations)
        uploads._convert_pair_logged(
            uploads._pair_sources(
                (words, word_schema, None), (fixations, fixation_schema, None)
            ),
            {"words": word_schema, "fixations": fixation_schema},
        )

    def test_the_final_snapshot_is_done_equals_total_equals_three(self):
        from scanpath_studio.shared import progress

        with progress.task(("t", "normalize-parts"), title="Normalizing") as task:
            self._convert()
        snap = task.snapshot()
        assert snap.done == snap.total == 3

    def test_cancelling_first_raises_cancelled(self):
        from scanpath_studio.shared import progress

        key = ("t", "normalize-parts-cancel")
        with progress.task(key, title="Normalizing"):
            progress.cancel(key)
            with pytest.raises(progress.Cancelled):
                self._convert()


def test_a_commercial_font_is_named_without_a_link():
    """Google Fonts does not carry OneStop's Lucida Sans Typewriter."""
    name, url = app_module._stimulus_font_install_hint(
        "'Lucida Sans Typewriter', monospace"
    )
    assert name == "Lucida Sans Typewriter"
    assert url is None


def test_upload_caches_get_a_table_kind_as_its_plain_name():
    """Streamlit hashes a `TableKind` member and its name to different keys, so
    the upload caches are always handed the name: one upload, one entry."""
    from scanpath_studio.dataio.data_fields import TableKind
    from scanpath_studio.ui.uploads import _cache_kind

    for kind in (TableKind.WORDS, "words"):
        assert type(_cache_kind(kind)) is str
        assert _cache_kind(kind) == "words"
    assert _cache_kind(None) is None
