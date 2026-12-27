"""A share link carries the recording setup and Compare's styles.

The canvas, the base font, the physical monitor geometry and the per-scanpath
Compare styles ride the link as well as the saved config — but only when they
say something the recipient's own session would not, so a link to the demo does
not restate the demo's 2560x1440, and the styles only beside the comparison
they describe.

Two things make that more than a table entry, and both are pinned here: the
elision (``url_state._link_defaults``), and the source snap in
``app.seed_canvas_state``, which on a recipient's first run must not overwrite a
linked canvas with the corpus' own monitor before a widget ever shows it.
"""

from __future__ import annotations

from dataclasses import replace
from urllib.parse import parse_qs

import pytest

from scanpath_studio.figures.compared_readings import ComparedReading
from scanpath_studio.shared import session_keys as sk
from tests.conftest import APP_SCRIPT

streamlit_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = streamlit_testing.AppTest

#: The recording setup, every value off its default (and the DPI off the value
#: the canvas and physical width would derive: 1920 / (520 / 25.4) = 93.78).
SETUP_SENT = {
    "global_canvas_width": 1920,
    "global_canvas_height": 1080,
    "global_base_font_size": 20,
    "global_monitor_width_mm": 520.0,
    "global_viewing_distance_mm": 650.0,
    "global_display_dpi": 110.0,
    "global_stimulus_font_pt": 14.0,
    "global_use_stimulus_font_pt": True,
}

#: Both scanpaths' styles, every value off its default.
STYLES_SENT = {
    "cmp0_fixation_color": "#aa0000",
    "cmp0_saccade_color": "#00aa00",
    "cmp0_saccade_style": "Dash-dot",
    "cmp0_saccade_width": 3.5,
    "cmp0_marker_size_range": (6, 18),
    "cmp0_fixation_opacity": 0.4,
    "cmp0_hollow_fixations": True,
    "cmp0_label_pattern": "A: {trial_id}",
    "cmp0_word_box_color": "#cc6600",
    "cmp0_word_box_fill_color": "#ccee00",
    "cmp0_word_box_line_opacity": 0.6,
    "cmp0_word_box_fill_opacity": 0.0,
    "cmp0_raw_gaze_color": "#ee0011",
    "cmp0_heatmap_colorscale": "Blues",
    "cmp1_fixation_color": "#0000aa",
    "cmp1_saccade_color": "#aa00aa",
    "cmp1_saccade_style": "Dotted",
    "cmp1_saccade_width": 1.5,
    "cmp1_marker_size_range": (5, 30),
    "cmp1_fixation_opacity": 0.9,
    "cmp1_hollow_fixations": True,
    "cmp1_label_pattern": "B: {participant_id}",
    "cmp1_word_box_color": "#6600cc",
    "cmp1_word_box_fill_color": "#00eecc",
    "cmp1_word_box_line_opacity": 0.25,
    "cmp1_word_box_fill_opacity": 0.4,
    "cmp1_raw_gaze_color": "#1100ee",
    "cmp1_heatmap_colorscale": "Greens",
    # B's own filters ride the same group.
    "cmp1_fixclass_short_mode": "Hide",
    "cmp1_fixclass_short_threshold_ms": 90,
    "cmp1_fixclass_long_mode": "Highlight",
    "cmp1_fixclass_long_threshold_ms": 900,
    "cmp1_fixclass_oob_mode": "Hide",
    "cmp1_fixclass_blink_mode": "Highlight",
    "cmp1_fixclass_flagged_mode": "Hide",
    "cmp1_fixclass_tagged_mode": "Highlight",
    "cmp1_saccade_types": ["forward", "regression"],
    # C's and D's styles, beside the `compare2` / `compare3` naming them.
    "cmp2_fixation_color": "#118800",
    "cmp2_saccade_color": "#881100",
    "cmp2_saccade_style": "Dashed",
    "cmp2_saccade_width": 2.5,
    "cmp2_marker_size_range": (7, 21),
    "cmp2_fixation_opacity": 0.3,
    "cmp2_hollow_fixations": True,
    "cmp2_label_pattern": "C: {trial_id}",
    "cmp2_word_box_color": "#223344",
    "cmp2_word_box_fill_color": "#445566",
    "cmp2_word_box_line_opacity": 0.5,
    "cmp2_word_box_fill_opacity": 0.2,
    "cmp2_raw_gaze_color": "#667788",
    "cmp2_heatmap_colorscale": "Reds",
    "cmp3_fixation_color": "#008811",
    "cmp3_saccade_color": "#110088",
    "cmp3_saccade_style": "Dotted",
    "cmp3_saccade_width": 4.0,
    "cmp3_marker_size_range": (8, 22),
    "cmp3_fixation_opacity": 0.6,
    "cmp3_hollow_fixations": True,
    "cmp3_label_pattern": "D: {participant_id}",
    "cmp3_word_box_color": "#998877",
    "cmp3_word_box_fill_color": "#776655",
    "cmp3_word_box_line_opacity": 0.75,
    "cmp3_word_box_fill_opacity": 0.1,
    "cmp3_raw_gaze_color": "#554433",
    "cmp3_heatmap_colorscale": "Purples",
    # …and their own filters.
    **{
        key: value
        for side in ("cmp2", "cmp3")
        for key, value in (
            (f"{side}_fixclass_short_mode", "Highlight"),
            (f"{side}_fixclass_short_threshold_ms", 100),
            (f"{side}_fixclass_long_mode", "Hide"),
            (f"{side}_fixclass_long_threshold_ms", 700),
            (f"{side}_fixclass_oob_mode", "Highlight"),
            (f"{side}_fixclass_blink_mode", "Hide"),
            (f"{side}_fixclass_flagged_mode", "Highlight"),
            (f"{side}_fixclass_tagged_mode", "Hide"),
            (f"{side}_saccade_types", ["regression"]),
        )
    },
}

#: C and D on the selection a link names them from.
EXTRAS_SELECTION = [
    ComparedReading("p3", "t3", slot=2),
    ComparedReading("p4", "t4", slot=3),
]

SENT = {**SETUP_SENT, **STYLES_SENT}


def test_the_new_params_are_exactly_the_saved_config_only_keys():
    """The setup and style params are exactly the saved config's keys: none is
    left behind, and nothing else gets the default-elision treatment by
    accident."""
    assert set(sk.SETUP_PARAMS.values()) == set(SETUP_SENT)
    assert set(sk.COMPARE_STYLE_PARAMS.values()) == set(STYLES_SENT)
    assert set(sk.COMPARE_STYLE_PARAMS.values()) == (
        sk.compare_state_keys(0)
        | sk.compare_state_keys(1)
        | sk.compare_state_keys(2)
        | sk.compare_state_keys(3)
        | sk.COMPARE_B_FILTER_STATE_KEYS
        | sk.COMPARE_EXTRA_FILTER_STATE_KEYS
    )


def test_the_snap_protected_keys_are_the_ones_the_snap_writes():
    """The reader names these to `seed_canvas_state`; a snap key it does not
    know would still overwrite a linked value on the recipient's first run."""
    from scanpath_studio.shared.constants import SETUP_OVERRIDE_SESSION_KEYS
    from scanpath_studio.ui import dataset_setup, url_state

    assert url_state._SOURCE_SNAPPED_KEYS == {
        "global_canvas_width",
        "global_canvas_height",
        *dataset_setup.FONT_SNAP_KEYS,
        # A recording setup the recipient saved for the dataset applies on
        # the same first seeding.
        *SETUP_OVERRIDE_SESSION_KEYS,
    }


# ---------------------------------------------------------------------------
# The writer into the reader
# ---------------------------------------------------------------------------
def _round_trip_app():
    """Build a link from `_sent`, clear the state, read the link back."""
    from urllib.parse import parse_qs as _parse_qs

    import streamlit as st

    from scanpath_studio.ui.url_state import _build_share_query, apply_url_preset

    sent = st.session_state["_sent"]
    for key, value in sent.items():
        st.session_state[key] = value
    st.session_state["_share_selection"] = {
        "participant_id": "p1",
        "trial_id": "t1",
        "compare": {"participant_id": "p2", "trial_id": "t2"},
        "compare_extras": st.session_state["_extras"],
    }
    query, _ = _build_share_query(st.session_state["_choice"])
    st.session_state["_query"] = query
    for key in sent:
        del st.session_state[key]

    st.query_params.clear()
    for key, values in _parse_qs(query).items():
        st.query_params[key] = values[0]
    apply_url_preset()
    st.session_state["_got"] = {key: st.session_state.get(key) for key in sent}


def _round_trip(sent: dict, choice: str | None = None):
    from scanpath_studio.shared.constants import DEMO_CHOICE

    at = AppTest.from_function(_round_trip_app)
    at.session_state["_sent"] = sent
    at.session_state["_choice"] = choice or DEMO_CHOICE
    at.session_state["_extras"] = EXTRAS_SELECTION
    at.run(timeout=60)
    assert not at.exception, at.exception
    assert [w.value for w in at.warning] == []
    return at


def test_every_setting_survives_the_link():
    at = _round_trip(SENT)
    assert at.session_state["_got"] == SENT
    emitted = set(parse_qs(at.session_state["_query"]))
    assert set(sk.SETUP_PARAMS) | set(sk.COMPARE_STYLE_PARAMS) <= emitted


def test_the_params_are_spelled_by_side():
    """`cmp_a_*` is the first scanpath and `cmp_b_*` the second, as `style_a` /
    `--label-a` / `cmp_stimulus=A` name them everywhere else."""
    at = _round_trip(SENT)
    emitted = parse_qs(at.session_state["_query"])
    assert emitted["cmp_a_fixation_color"] == ["#aa0000"]
    assert emitted["cmp_b_fixation_color"] == ["#0000aa"]
    assert emitted["canvas_width"] == ["1920"]
    assert emitted["cmp_a_marker_size_range"] == ["6,18"]


def _defaults_app():
    """Seed the setup + styles exactly as a fresh demo session does, then link."""
    import streamlit as st

    from scanpath_studio.ui.controls import compare_style_defaults
    from scanpath_studio.ui.dataset_setup import SETUP_DEFAULTS
    from scanpath_studio.ui.url_state import _build_share_query

    for key, value in {**SETUP_DEFAULTS, **compare_style_defaults()}.items():
        st.session_state[key] = value
    st.session_state["global_canvas_width"] = 2560
    st.session_state["global_canvas_height"] = 1440
    # What `seed_canvas_state` pins: the DPI the canvas and width imply.
    st.session_state["global_display_dpi"] = round(2560 / (597.0 / 25.4), 2)
    st.session_state["_share_selection"] = {
        "participant_id": "p1",
        "trial_id": "t1",
        "compare": st.session_state.get("_compare"),
    }
    query, _ = _build_share_query(st.session_state["_choice"])
    st.session_state["_query"] = query


def _emitted_defaults(choice: str, compare: dict | None = None) -> set:
    at = AppTest.from_function(_defaults_app)
    at.session_state["_choice"] = choice
    at.session_state["_compare"] = compare
    at.run(timeout=60)
    assert not at.exception, at.exception
    emitted = set(parse_qs(at.session_state["_query"]))
    return emitted & (set(sk.SETUP_PARAMS) | set(sk.COMPARE_STYLE_PARAMS))


def test_a_setting_at_its_default_stays_off_the_link():
    from scanpath_studio.shared.constants import DEMO_CHOICE

    compare = {"participant_id": "p2", "trial_id": "t2"}
    assert _emitted_defaults(DEMO_CHOICE, compare) == set()


def test_a_source_that_declares_no_screen_always_carries_its_canvas():
    """The synthetic trial's canvas is estimated from the data, which the link
    writer does not have — so there is no default to leave off against."""
    from scanpath_studio.shared.constants import SYNTHETIC_CHOICE

    assert _emitted_defaults(SYNTHETIC_CHOICE) == {"canvas_width", "canvas_height"}


def _own_setup_app():
    """The demo with a recording setup the sender saved for it, applied."""
    import streamlit as st

    from scanpath_studio.dataio.experimental_setup import Provenance, SetupSnapshot
    from scanpath_studio.shared.constants import DEMO_CHOICE
    from scanpath_studio.ui.dataset_setup import (
        apply_setup_override,
        save_dataset_setup_override,
    )
    from scanpath_studio.ui.url_state import _build_share_query

    own = SetupSnapshot(
        canvas_width=1920,
        canvas_height=1080,
        monitor_width_mm=520.0,
        geometry_provenance=Provenance.MEASURED,
    )
    save_dataset_setup_override(DEMO_CHOICE, own.to_dict())
    apply_setup_override(DEMO_CHOICE, own)
    st.session_state["_share_selection"] = {"participant_id": "p1"}
    st.session_state["_query"] = _build_share_query(DEMO_CHOICE)[0]


def test_a_saved_setup_for_a_built_in_dataset_travels_on_the_link():
    """The recipient has none of the sender's own setup for the demo, so the
    link elides against what the demo itself declares, and its badge says how
    the sender's setup is known."""
    at = AppTest.from_function(_own_setup_app)
    at.run(timeout=60)
    assert not at.exception, at.exception
    emitted = parse_qs(at.session_state["_query"])
    assert emitted["canvas_width"] == ["1920"]
    assert emitted["canvas_height"] == ["1080"]
    assert emitted["monitor_width_mm"] == ["520.0"]
    assert "geom:measured" in emitted[sk.SETUP_PROVENANCE_PARAM][0]


def _no_compare_app():
    import streamlit as st

    from scanpath_studio.shared.constants import DEMO_CHOICE
    from scanpath_studio.ui.url_state import _build_share_query

    for key, value in st.session_state["_sent"].items():
        st.session_state[key] = value
    st.session_state["_share_selection"] = {"participant_id": "p1"}
    st.session_state["_query"] = _build_share_query(DEMO_CHOICE)[0]


def test_the_styles_travel_only_with_a_comparison():
    """Like `cmp_layout`: without `compare=` they restore nothing, and the
    widgets keep them in session state long after Compare was switched off."""
    from scanpath_studio.shared.constants import DEMO_CHOICE

    at = AppTest.from_function(_round_trip_app)
    at.session_state["_sent"] = STYLES_SENT
    at.session_state["_choice"] = DEMO_CHOICE
    at.session_state["_extras"] = EXTRAS_SELECTION
    at.run(timeout=60)
    assert set(sk.COMPARE_STYLE_PARAMS) <= set(parse_qs(at.session_state["_query"]))

    at = AppTest.from_function(_no_compare_app)
    at.session_state["_sent"] = STYLES_SENT
    at.run(timeout=60)
    assert not at.exception, at.exception
    emitted = set(parse_qs(at.session_state["_query"]))
    assert not emitted & set(sk.COMPARE_STYLE_PARAMS)


def test_c_and_d_styles_travel_only_with_their_reading():
    """C's styles ride beside the ``compare2`` naming C, and not without it:
    a link with no D carries none of D's styles."""
    from scanpath_studio.shared.constants import DEMO_CHOICE

    at = AppTest.from_function(_round_trip_app)
    at.session_state["_sent"] = STYLES_SENT
    at.session_state["_choice"] = DEMO_CHOICE
    at.session_state["_extras"] = EXTRAS_SELECTION[:1]
    at.run(timeout=60)
    assert not at.exception, at.exception
    emitted = set(parse_qs(at.session_state["_query"]))
    assert "compare2" in emitted and "compare3" not in emitted
    assert sk.COMPARE_EXTRA_STYLE_PARAMS[2] <= emitted
    assert not emitted & sk.COMPARE_EXTRA_STYLE_PARAMS[3]
    assert at.session_state["_got"]["cmp2_fixation_color"] == "#118800"


def test_d_keeps_its_own_settings_when_the_link_leaves_c_out():
    """A C the link cannot name is left out and D moves up to ``compare2``;
    D's own styles, filters and window move up with it, and C's stay home."""
    from scanpath_studio.shared.constants import DEMO_CHOICE

    at = AppTest.from_function(_round_trip_app)
    at.session_state["_sent"] = {
        **STYLES_SENT,
        "single_compare2_fix_range": [1, 2],
        "single_compare2_fix_range_user_set": True,
        "single_compare3_fix_range": [3, 5],
        "single_compare3_fix_range_user_set": True,
    }
    at.session_state["_choice"] = DEMO_CHOICE
    at.session_state["_extras"] = [
        replace(EXTRAS_SELECTION[0], dataset="some-upload"),
        replace(EXTRAS_SELECTION[1], full_window=(1, 9)),
    ]
    at.run(timeout=60)
    assert not at.exception, at.exception
    query = {
        key: values[0] for key, values in parse_qs(at.session_state["_query"]).items()
    }
    assert query["compare2"] == "p4:t4" and "compare3" not in query
    assert query["cmp_c_fixation_color"] == STYLES_SENT["cmp3_fixation_color"]
    assert query["cmp_c_saccade_style"] == STYLES_SENT["cmp3_saccade_style"]
    assert query["fixation_index_range_c"] == "3,5"
    assert not set(query) & sk.COMPARE_EXTRA_STYLE_PARAMS[3]
    assert "fixation_index_range_d" not in query
    got = at.session_state["_got"]
    assert got["cmp2_fixation_color"] == STYLES_SENT["cmp3_fixation_color"]
    assert tuple(got["single_compare2_fix_range"]) == (3, 5)


def test_a_moved_d_keeps_its_default_colour():
    """D in its own default colour, moved up to C, still arrives in D's
    colour: the recipient would otherwise seed C's."""
    from scanpath_studio.shared.constants import DEMO_CHOICE
    from scanpath_studio.ui.controls import compare_style_defaults

    defaults = compare_style_defaults()
    at = AppTest.from_function(_round_trip_app)
    at.session_state["_sent"] = {
        **STYLES_SENT,
        "cmp3_fixation_color": defaults["cmp3_fixation_color"],
    }
    at.session_state["_choice"] = DEMO_CHOICE
    at.session_state["_extras"] = [
        replace(EXTRAS_SELECTION[0], dataset="some-upload"),
        EXTRAS_SELECTION[1],
    ]
    at.run(timeout=60)
    assert not at.exception, at.exception
    assert defaults["cmp3_fixation_color"] != defaults["cmp2_fixation_color"]
    query = parse_qs(at.session_state["_query"])
    assert query["cmp_c_fixation_color"] == [defaults["cmp3_fixation_color"]]
    assert (
        at.session_state["_got"]["cmp2_fixation_color"]
        == defaults["cmp3_fixation_color"]
    )


# ---------------------------------------------------------------------------
# A hand-edited link
# ---------------------------------------------------------------------------
def _link_app():
    import streamlit as st

    from scanpath_studio.ui.url_state import apply_url_preset

    apply_url_preset()
    keys = st.session_state["_keys"]
    st.session_state["_seeded"] = {key: st.session_state.get(key) for key in keys}


def _open_link(**params):
    at = AppTest.from_function(_link_app)
    at.session_state["_keys"] = list(SENT)
    for key, value in params.items():
        at.query_params[key] = value
    at.run(timeout=30)
    assert not at.exception, at.exception
    return at


def test_setup_controls_clamp_and_comparison_styles_reject_invalid_links():

    at = _open_link(
        canvas_width="50",
        canvas_height="99999",
        base_font_size="200",
        monitor_width_mm="5",
        viewing_distance_mm="99999",
        display_dpi="5000",
        stimulus_font_pt="1",
        cmp_a_fixation_opacity="3",
        cmp_a_saccade_width="99",
        cmp_b_marker_size_range="1,99",
    )
    warned = [w.value for w in at.warning]
    assert len(warned) == 10, warned
    assert sum("outside the control's range" in w for w in warned) == 8
    assert any("invalid cmp_a_fixation_opacity=3" in w for w in warned)
    assert any("invalid cmp_a_saccade_width=99" in w for w in warned)
    seeded = at.session_state["_seeded"]
    assert seeded["global_canvas_width"] == 100
    assert seeded["global_canvas_height"] == 10000
    assert seeded["global_base_font_size"] == 72
    assert seeded["global_monitor_width_mm"] == 100.0
    assert seeded["global_viewing_distance_mm"] == 3000.0
    assert seeded["global_display_dpi"] == 1000.0
    assert seeded["global_stimulus_font_pt"] == 4.0
    assert seeded["cmp0_fixation_opacity"] is None
    assert seeded["cmp0_saccade_width"] is None
    assert seeded["cmp1_marker_size_range"] == (4, 40)


@pytest.mark.parametrize(
    ("param", "value"),
    [
        ("cmp_a_saccade_style", "Wavy"),  # not one of the selectbox's labels
        ("cmp_b_fixation_color", "zzz"),
        ("cmp_a_saccade_color", "red"),  # the pickers only ever hold #rrggbb
        ("canvas_width", "wide"),
    ],
)
def test_a_value_the_widget_refuses_is_ignored_with_a_warning(param, value):
    at = _open_link(**{param: value})
    assert any(f"invalid {param}=" in w.value for w in at.warning), [
        w.value for w in at.warning
    ]


def test_a_line_style_is_matched_case_blind():
    at = _open_link(cmp_a_saccade_style="dash-dot", cmp_b_saccade_style="DOTTED")
    seeded = at.session_state["_seeded"]
    assert seeded["cmp0_saccade_style"] == "Dash-dot"
    assert seeded["cmp1_saccade_style"] == "Dotted"


def test_a_linked_legend_label_is_text_not_markup():
    """A linked legend label is text, as a linked title and caption are."""
    at = _open_link(cmp_a_label_pattern='<a href="https://x.example">A</a> {trial_id}')
    assert at.session_state["_seeded"]["cmp0_label_pattern"] == "A {trial_id}"


# ---------------------------------------------------------------------------
# The source snap
# ---------------------------------------------------------------------------
def _seed_app():
    """Run `seed_canvas_state` for the demo over words that declare a font."""
    import pandas as pd
    import streamlit as st

    from scanpath_studio.shared.constants import DEMO_CHOICE
    from scanpath_studio.shared.session_keys import LINK_SETUP_STATE_KEY
    from scanpath_studio.ui.app import seed_canvas_state

    words = pd.DataFrame(
        {"x": [10.0], "y": [10.0], "stimulus_font_px": [30.0]},
    )
    st.session_state["_resolved"] = seed_canvas_state(
        words, pd.DataFrame(), DEMO_CHOICE
    )
    st.session_state["_marker_left"] = LINK_SETUP_STATE_KEY in st.session_state


def _seed(**session):
    at = AppTest.from_function(_seed_app)
    for key, value in session.items():
        at.session_state[key] = value
    at.run(timeout=30)
    assert not at.exception, at.exception
    return at


def test_the_source_snap_overwrites_an_unlinked_canvas_and_font():
    """The control: without the link's word, the demo's monitor wins — which is
    the snap doing its job for a source switch. The base size is the axis and
    legend text, the user's own, which a declared typeface leaves alone."""
    at = _seed(
        global_canvas_width=1920, global_canvas_height=1080, global_base_font_size=20
    )
    width, height, font = at.session_state["_resolved"][:3]
    assert (width, height, font) == (2560, 1440, 20)


def test_a_linked_canvas_and_font_survive_the_source_snap():
    """A demo link that carries 1920x1080 opens at 1920x1080: the canvas seeded
    from the link is not snapped to the demo's 2560x1440 monitor on the first
    run, before any widget shows it."""
    at = _seed(
        global_canvas_width=1920,
        global_canvas_height=1080,
        global_base_font_size=20,
        **{
            sk.LINK_SETUP_STATE_KEY: {
                "keys": [
                    "global_base_font_size",
                    "global_canvas_height",
                    "global_canvas_width",
                ],
                "choice": "Bundled demo",
            }
        },
    )
    width, height, font = at.session_state["_resolved"][:3]
    assert (width, height, font) == (1920, 1080, 20)
    # One-shot: consumed by the first seeding, so a later source switch snaps.
    assert at.session_state["_marker_left"] is False


def test_the_reader_names_what_it_seeded_for_the_snap():
    at = _open_link(canvas_width="1920", base_font_size="20", show_word_boxes="1")
    marker = at.session_state[sk.LINK_SETUP_STATE_KEY]
    assert marker["keys"] == ["global_base_font_size", "global_canvas_width"]
    # Unscoped until `app.main` knows which source the link resolved to.
    assert marker["choice"] is None


def test_a_link_to_another_source_leaves_this_ones_snap_alone():
    """The link fell back (a corpus the recipient doesn't have), or its first
    run returned early and the user then opened something else: the marker
    names another source, so the demo still snaps to its own monitor — and the
    marker is spent, so no later source skips its snap either."""
    at = _seed(
        global_canvas_width=1920,
        global_canvas_height=1080,
        **{
            sk.LINK_SETUP_STATE_KEY: {
                "keys": ["global_canvas_height", "global_canvas_width"],
                "choice": "PoTeC — some other corpus",
            }
        },
    )
    assert at.session_state["_resolved"][:2] == (2560, 1440)
    assert at.session_state["_marker_left"] is False


def test_an_unscoped_marker_protects_nothing():
    """`scope_link_setup` never ran — nothing says which source it was for."""
    at = _seed(
        global_canvas_width=1920,
        global_canvas_height=1080,
        **{
            sk.LINK_SETUP_STATE_KEY: {
                "keys": ["global_canvas_height", "global_canvas_width"],
                "choice": None,
            }
        },
    )
    assert at.session_state["_resolved"][:2] == (2560, 1440)


def test_a_link_whose_source_did_not_resolve_protects_nothing():
    """`scope_link_setup(None)`: an uploaded-dataset link (no `source=`), a
    corpus this machine can't open — the recipient stays on their own source,
    which must snap to its own monitor."""
    from scanpath_studio.shared.constants import DEMO_CHOICE

    for choice, expected in ((None, None), (DEMO_CHOICE, DEMO_CHOICE)):
        at = AppTest.from_function(_scope_app_body)
        at.session_state["_choice"] = choice
        at.query_params["canvas_width"] = "1920"
        at.run(timeout=30)
        assert not at.exception, at.exception
        marker = at.session_state["_marker"]
        assert (marker or {}).get("choice") == expected


def _scope_app_body():
    import streamlit as st

    from scanpath_studio.shared.session_keys import LINK_SETUP_STATE_KEY
    from scanpath_studio.ui.url_state import apply_url_preset, scope_link_setup

    apply_url_preset()
    scope_link_setup(st.session_state["_choice"])
    st.session_state["_marker"] = st.session_state.get(LINK_SETUP_STATE_KEY)


def _boot_link(**params):
    at = AppTest.from_file(APP_SCRIPT, default_timeout=250)
    for key, value in params.items():
        at.query_params[key] = value
    at.run()
    assert not at.exception, [e.message for e in at.exception]
    return at.session_state["_snippet_state"]


@pytest.mark.timeout(600)
@pytest.mark.parametrize(
    "params",
    [
        # A link with no `source=` at all.
        {"canvas_width": "1920", "canvas_height": "1080"},
        # A corpus this app does not offer — the app stays on the demo.
        {
            "source": "corpus",
            "corpus": "nothing-here",
            "canvas_width": "1920",
            "canvas_height": "1080",
        },
    ],
)
def test_a_canvas_for_a_source_the_app_did_not_open_is_not_pinned(params):
    """The demo is 2560x1440; a link's canvas belongs to the source the link
    named, and must not become the demo's because the link fell back to it."""
    assert _boot_link(**params).canvas == (2560, 1440)


def _upload_link_app():
    import streamlit as st

    from scanpath_studio.ui.url_state import _build_share_query

    st.session_state["global_canvas_width"] = 1920
    st.session_state["global_canvas_height"] = 1080
    st.session_state["global_base_font_size"] = 20
    st.session_state["_share_selection"] = {"participant_id": "p1", "trial_id": "t1"}
    st.session_state["_query"] = _build_share_query("My upload")[0]


def test_a_link_that_cannot_name_its_source_carries_no_recording_setup():
    """An uploaded dataset's setup travels in its ⬇️ Download setup file JSON, which the
    link's caveat points at; on the link it would land on another source."""
    at = AppTest.from_function(_upload_link_app)
    at.run(timeout=30)
    assert not at.exception, at.exception
    emitted = set(parse_qs(at.session_state["_query"]))
    assert "source" not in emitted
    assert not emitted & set(sk.SETUP_PARAMS)


def _font_corpus_link_app():
    import streamlit as st

    from scanpath_studio.shared.constants import DEMO_CHOICE
    from scanpath_studio.ui.url_state import _build_share_query

    st.session_state["global_base_font_size"] = 16
    if st.session_state["_snapped"]:
        # What `seed_canvas_state` leaves behind on a font-declaring corpus.
        st.session_state["_font_snap_restore"] = {"global_font_family": None}
    st.session_state["_share_selection"] = {"participant_id": "p1", "trial_id": "t1"}
    st.session_state["_query"] = _build_share_query(DEMO_CHOICE)[0]


@pytest.mark.parametrize(("snapped", "carried"), [(False, False), (True, False)])
def test_the_factory_font_travels_from_a_font_declaring_corpus(snapped, carried):
    """A font-declaring corpus snaps the font family, never the base size, so a
    base size of 16 is the recipient's own too and is left off the link."""
    at = AppTest.from_function(_font_corpus_link_app)
    at.session_state["_snapped"] = snapped
    at.run(timeout=30)
    assert not at.exception, at.exception
    emitted = parse_qs(at.session_state["_query"])
    assert (emitted.get("base_font_size") == ["16"]) is carried


def _font_read_app():
    import pandas as pd
    import streamlit as st

    from scanpath_studio.shared.constants import DEMO_CHOICE
    from scanpath_studio.ui import app

    calls = []
    real = app._dataset_font
    app._dataset_font = lambda words: calls.append(1) or real(words)
    try:
        words = pd.DataFrame({"x": [10.0], "y": [10.0], "stimulus_font_px": [30.0]})
        for _ in range(3):
            app.seed_canvas_state(words, pd.DataFrame(), DEMO_CHOICE)
    finally:
        app._dataset_font = real
    st.session_state["_calls"] = len(calls)


def test_the_stimulus_font_is_read_only_when_the_snap_can_fire():
    """A numeric parse over every word row of a font-declaring corpus runs only
    when the snap can fire; every run after the first would discard it."""
    at = AppTest.from_function(_font_read_app)
    at.run(timeout=30)
    assert not at.exception, at.exception
    assert at.session_state["_calls"] == 1


# ---------------------------------------------------------------------------
# The whole app, sender to recipient
# ---------------------------------------------------------------------------
#: What the app test sends: the setup (the point-size font switch left alone —
#: with the text scaled to its boxes it changes nothing on screen, and the rail
#: derives the base font from it otherwise) and both scanpaths' styles.
APP_SENT = {
    **{k: v for k, v in SETUP_SENT.items() if k != "global_use_stimulus_font_pt"},
    **STYLES_SENT,
}


@pytest.mark.timeout(600)
def test_the_whole_app_reopens_the_senders_comparison():
    """Sender → Share link → recipient, through every widget on the way: the
    same session values, the same figure input — and no "not in the link"."""
    sender = AppTest.from_file(APP_SCRIPT, default_timeout=250)
    sender.session_state["single_compare_toggle"] = True
    # C and D too, on the readings their rows start on.
    sender.session_state[sk.COMPARE_EXTRA_COUNT] = 2
    sender.run()
    for key, value in APP_SENT.items():
        sender.session_state[key] = value
    sender.run()
    assert not sender.exception, [e.message for e in sender.exception]
    query, caveats = sender.session_state["_share_query_current"]
    assert caveats == []
    assert {
        "compare2",
        "compare3",
        "cmp_c_fixation_color",
        "cmp_d_fixation_color",
    } <= set(parse_qs(query))
    sent_state = sender.session_state["_snippet_state"]
    assert sent_state.mode.builder == "comparison"

    recipient = AppTest.from_file(APP_SCRIPT, default_timeout=250)
    for key, values in parse_qs(query).items():
        recipient.query_params[key] = values[0]
    recipient.run()
    assert not recipient.exception, [e.message for e in recipient.exception]
    got = {key: recipient.session_state[key] for key in APP_SENT}
    assert got == APP_SENT
    got_state = recipient.session_state["_snippet_state"]
    # The demo declares 2560x1440; the snap must not have undone the link.
    assert got_state.canvas == (1920, 1080)
    assert got_state.base_font_size == 20
    assert got_state.mode.builder == "comparison"
    assert got_state.compare.labels == sent_state.compare.labels
    for key in ("style_a", "style_b", "show_legend", "marker_size_range"):
        assert got_state.settings[key] == sent_state.settings[key], key
    assert got_state == sent_state


def _early_return_app():
    """A link to a corpus whose first run never reached the canvas seeding —
    its load failed, or its mapping was broken — then the user opens the demo."""
    import pandas as pd
    import streamlit as st

    from scanpath_studio.shared.constants import DEMO_CHOICE
    from scanpath_studio.ui.app import seed_canvas_state
    from scanpath_studio.ui.url_state import apply_url_preset, scope_link_setup

    apply_url_preset()
    scope_link_setup("PoTeC — the corpus the link named")
    # (the run returns early here; no `seed_canvas_state`)
    st.session_state["_resolved"] = seed_canvas_state(
        pd.DataFrame(), pd.DataFrame(), DEMO_CHOICE
    )


def test_a_first_run_that_returned_early_does_not_skip_the_next_sources_snap():
    at = AppTest.from_function(_early_return_app)
    at.query_params["canvas_width"] = "1920"
    at.query_params["canvas_height"] = "1080"
    at.run(timeout=30)
    assert not at.exception, at.exception
    assert at.session_state["_resolved"][:2] == (2560, 1440)
