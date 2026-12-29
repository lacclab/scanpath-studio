"""Pin the session-state / URL **wire format**.

A ``st.session_state`` key that a deep link seeds, the Share button emits, or a
saved config restores is not a variable name — it is a contract with links
and files that already exist in the world. Renaming one is silent: the link
still opens and the config still restores, they just quietly lose the setting.

So the contract is frozen twice — as named constants + frozen groupings in
:mod:`scanpath_studio.shared.session_keys`, and here, where the frozen literals are
compared against what ``url_state`` **actually** does today. Both directions
fail loudly:

* a key that *disappeared* from the code → an old link/config just broke;
* a key that is *new* in the code and unpinned → it becomes wire format the
  moment it ships, so it has to be added to ``session_keys`` deliberately.

The three behavioural tests drive the real entry points (``apply_url_preset``,
``_build_share_query``, ``_restore_plot_config``) rather than re-reading the
tables, so a change in how a table is *consumed* is caught too.
"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qs

import pytest

from scanpath_studio.dataio import persistence
from scanpath_studio.shared import session_keys as sk
from scanpath_studio.shared.link_names import RENAMED_PARAMS
from scanpath_studio.ui import controls
from tests.conftest import editor_key

streamlit_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = streamlit_testing.AppTest


# A fixations frame with numeric x/y/duration/pass_index (so the colour-by and
# axis fields in the saved config validate) and a trial_id that doubles as
# unique_trial_id (so the config's `selection` block resolves). Built inline in
# the AppTest functions below — they exec as standalone scripts.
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

_BROKE_LINKS = (
    "This is a wire-format break: every share link and saved config already out "
    "there carries the old name, and neither fails loudly — the setting is just "
    "silently dropped. If the removal is deliberate, remove it from "
    "scanpath_studio/shared/session_keys.py in the same commit (and consider keeping a "
    "legacy alias in `view_request.LINK_ALIASES`)."
)
_UNPINNED = (
    "It becomes part of the wire format the moment it ships, so pin it "
    "consciously: add the constant + put it in the matching frozen grouping in "
    "scanpath_studio/shared/session_keys.py."
)


def _assert_frozen(actual: set, frozen: frozenset, *, what: str, where: str) -> None:
    """Compare a live key set against the frozen one, failing on either drift."""
    problems = []
    missing = sorted(frozen - set(actual))
    if missing:
        problems.append(
            f"{what} pinned in session_keys but gone from {where}: {missing}\n{_BROKE_LINKS}"
        )
    added = sorted(set(actual) - frozen)
    if added:
        problems.append(
            f"{what} present in {where} but not pinned: {added}\n{_UNPINNED}"
        )
    assert not problems, "\n\n".join(problems)


# ---------------------------------------------------------------------------
# Static pins — the tables themselves
# ---------------------------------------------------------------------------
def test_url_preset_params_match_frozen_list():
    """Every ``?param=`` a deep link can carry is pinned (and only those)."""
    from scanpath_studio.figures.settings_kinds import LINK_PARAMS

    _assert_frozen(
        set(LINK_PARAMS),
        sk.URL_PRESET_PARAMS,
        what="URL deep-link params",
        where="settings_kinds.LINK_PARAMS",
    )


def test_url_preset_state_keys_match_frozen_list():
    """And every session key those params write is pinned."""
    _assert_frozen(
        set(_url_preset_targets()),
        frozenset(sk.SHARE_PARAMS.values()),
        what="session keys seeded by a deep link",
        where="settings_kinds.LINK_PARAMS",
    )


def _url_preset_targets():
    from scanpath_studio.figures.settings_kinds import LINK_PARAMS

    return list(LINK_PARAMS.values())


@pytest.mark.parametrize(
    "group",
    [
        "SHARE_TOGGLE_PARAMS",
        "SHARE_VALUE_PARAMS",
        "SHARE_INT_PARAMS",
        "SHARE_FLOAT_PARAMS",
        "SHARE_INT_RANGE_PARAMS",
        "SHARE_FLOAT_RANGE_PARAMS",
    ],
)
def test_share_param_groups_match_frozen_mappings(group):
    """Each share group is pinned param-by-param, including its wiring.

    The group a param lives in *is* wire format — it decides the encoding
    ("1"/"0" vs str vs "lo,hi") — so the groups are pinned separately, and the
    param → session-key mapping is compared as a whole (a rewiring that keeps
    both names alive would round-trip the wrong value).
    """
    fields = _released_fields()[group.removeprefix("SHARE_").removesuffix("_PARAMS")]
    assert dict(getattr(sk, group)) == fields


def _released_fields() -> dict[str, dict[str, str]]:
    """Each released parameter, by encoding, with the editor control it restores.

    The fixture records the control each parameter restored when it was
    released. A control renamed since is expected under its new name, and only
    when ``session_keys.LEGACY_SESSION_KEYS`` maps the old name to it, which is
    what lets a saved design or recovery cache holding the old name restore. A
    parameter renamed since is expected under the name ``link_names.RENAMED_PARAMS``
    gives, which is what opens a link holding the old one.
    """
    released = Path(__file__).with_name("fixtures") / "released_link_fields.json"
    groups = json.loads(released.read_text())
    return {
        kind: {
            RENAMED_PARAMS.get(param, param): sk.LEGACY_SESSION_KEYS.get(key, (key,))[0]
            for param, key in fields.items()
        }
        for kind, fields in groups.items()
    }


def test_each_renamed_key_moves_to_a_current_control():
    """An old name is read back only under a name the recovery cache restores,
    and the app no longer uses the old one itself."""
    current = sk.LINK_STATE_KEYS | set(controls._VIZ_WIDGET_DEFAULTS)
    for old, new in sk.LEGACY_SESSION_KEYS.items():
        assert old not in current, old
        assert set(new) <= persistence._SESSION_KEYS, (old, new)


def test_url_bounded_state_keys_frozen():
    """The clamped (slider/number_input-backed) deep-link targets are pinned.

    A key that drops out of ``BOUNDS`` stops being clamped, and a
    hand-crafted out-of-range link then crashes the widget on render.
    """
    from scanpath_studio.figures.settings_kinds import BOUNDS

    groups = _released_fields()
    numeric = {
        key
        for kind in ("INT", "FLOAT", "INT_RANGE", "FLOAT_RANGE")
        for key in groups[kind].values()
    }
    # Data and the playback-speed choices supply these limits at runtime, and
    # an axis range may reach past the screen.
    data_or_choice = {
        "global_fixation_color_range",
        "global_heatmap_color_range",
        "global_x_range",
        "global_y_range",
        "global_chart_x_range",
        "global_chart_y_range",
        "single_compare_fix_range",
        "single_compare2_fix_range",
        "single_compare3_fix_range",
        "single_fix_range",
        "single_playback_speed",
    }
    _assert_frozen(
        set(BOUNDS),
        frozenset(numeric - data_or_choice),
        what="URL-clamped session keys",
        where="settings_kinds.BOUNDS",
    )


def test_plot_config_layer_keys_frozen():
    """The saved config's ``layers`` block uses its own names — pin both sides."""
    from scanpath_studio.figures.settings_document import LAYER_STATE_KEYS

    assert LAYER_STATE_KEYS == {
        "words": "global_show_word_boxes",
        "word_labels": "global_show_text",
        "stimulus": "global_show_stimulus",
        "fixations": "global_show_fixations",
        "order_labels": "global_show_fixation_index",
        "saccades": "global_show_saccades",
        "saccade_arrows": "global_show_saccade_arrows",
        "heatmap": "global_show_heatmap",
        "raw_gaze": "global_show_raw_gaze",
        "stimulus_image": "global_show_stimulus_image",
        "full_monitor": "global_fit_to_monitor",
        "autoplay": "global_autoplay",
        "grow_fixations": "global_grow_fixations",
        "fade_fixations": "global_fade_fixations",
    }


def test_plot_config_schema_version_pinned():
    """The config schema version is pinned, and the migration chain is complete."""
    from scanpath_studio.figures.settings_document import MIGRATIONS
    from scanpath_studio.ui.url_state import PLOT_CONFIG_SCHEMA

    assert PLOT_CONFIG_SCHEMA == sk.PLOT_CONFIG_SCHEMA_VERSION, (
        f"PLOT_CONFIG_SCHEMA moved to {PLOT_CONFIG_SCHEMA} but session_keys still "
        f"pins {sk.PLOT_CONFIG_SCHEMA_VERSION}. Bumping the schema means the "
        "saved-config layout changed: register the migration in "
        "settings_document.MIGRATIONS, update PLOT_CONFIG_SCHEMA_VERSION here, and "
        "re-check the frozen key sets below."
    )
    gaps = [
        v for v in range(min(MIGRATIONS), PLOT_CONFIG_SCHEMA) if v not in MIGRATIONS
    ]
    assert not gaps, (
        f"no migration registered from config schema {gaps} — a config saved by "
        "an older build can't be walked forward and loses its settings."
    )


def test_annotation_store_key_matches_annotations_module():
    """The annotations store key is the one annotations.py owns."""
    from scanpath_studio.dataio.annotations import ANNOTATIONS_STATE_KEY

    assert sk.TRIAL_ANNOTATIONS == ANNOTATIONS_STATE_KEY


def test_design_presets_key_matches_controls_module():
    """The design library travels in the recovery cache."""
    from scanpath_studio.dataio.persistence import _SESSION_KEYS
    from scanpath_studio.ui.controls import DESIGN_PRESETS_KEY

    assert sk.DESIGN_PRESETS == DESIGN_PRESETS_KEY
    assert sk.DESIGN_PRESETS in _SESSION_KEYS, (
        "the design library dropped out of the cache manifest — the user's "
        "saved designs would stop surviving a restart"
    )


def test_ui_mode_spellings_pinned():
    """The Essentials / Full mode's link param, session key and cookie name."""
    assert sk.PARAM_UI == "ui"
    assert sk.UI_MODE == "ui_mode"
    assert sk.UI_MODE_COOKIE == "sps_ui_mode"


def test_ui_param_is_never_shared():
    """The mode is the viewer's own choice: a Share link must not carry it."""
    assert sk.PARAM_UI not in sk.SHARE_QUERY_PARAMS
    assert sk.PARAM_UI not in sk.URL_PRESET_PARAMS
    assert sk.PARAM_UI not in sk.URL_SELECTION_PARAMS


def test_selection_prefix_pinned():
    """The trial-picker key prefix a link seeds is itself wire format."""
    from scanpath_studio.ui.url_state import _SELECTION_PREFIXES

    assert _SELECTION_PREFIXES == ("single",), (
        "the trial-picker key prefix changed — every `?participant=` "
        "link seeds `<prefix>_*` keys before the widget exists, so a renamed "
        "prefix silently stops landing on the linked trial."
    )
    for key in (
        sk.SINGLE_SELECT_TRIAL_MODE,
        sk.SINGLE_TRIAL_ID,
        sk.SINGLE_PARTICIPANT,
        sk.SINGLE_SLIDER,
        sk.SINGLE_ANIMATE,
    ):
        assert key.startswith(_SELECTION_PREFIXES[0] + "_")


# ---------------------------------------------------------------------------
# Behavioural pins — the real read/write paths
# ---------------------------------------------------------------------------
def _deep_link_app():
    """Apply a deep link carrying *every* pinned param; record what it seeded."""
    import streamlit as st

    from scanpath_studio.ui.url_state import apply_url_preset

    before = set(st.session_state.keys())
    st.session_state["_source"] = apply_url_preset()
    st.session_state["_seeded"] = sorted(
        set(st.session_state.keys()) - before - {"_source", "_seeded"}
    )


def test_deep_link_seeds_frozen_state_keys():
    """Opening a maximal deep link seeds exactly the pinned session keys."""
    query = {
        sk.PARAM_SOURCE: "onestop_ordinary",
        sk.PARAM_PARTICIPANT: "p1",
        sk.PARAM_TRIAL_ID: "t1",
        sk.PARAM_TAB: "animation",
        # Both halves are needed: the reader requires `<pid>:<trial>`,
        # and without them the two keys they seed (`single_compare_toggle`,
        # `cmp_dataset`) would never appear here — leaving the frozen-key
        # assertion below vacuous for them.
        sk.COMPARE_PARAM: "p2:t2",
        sk.COMPARE_SOURCE_PARAM: "synthetic",
        # Scanpaths C and D, each with its screen and source.
        **{
            names[part]: value
            for slot, reading in zip(sk.COMPARE_EXTRA_SLOTS, ("p1:t2", "p2:t1"))
            for part, value in (
                ("trial", reading),
                ("screen", "1"),
                ("source", "synthetic"),
            )
            for names in (sk.COMPARE_EXTRA_PARAMS[slot],)
        },
        # Parked for the Comparisons subtab (`MATCH_LINK_STATE_KEY`).
        sk.PARAM_MATCH: "same_text",
    }
    # Plausible values per encoding — a bad one would be dropped with a warning
    # (asserted empty below), which would hide a missing key. A param whose
    # reader validates against a closed domain needs its own real value here.
    validated = {
        "align_algorithm": "Warp",
        # The reading-class filter parses against a closed set of class
        # names, so a placeholder would be rejected with a warning.
        "saccade_types": "forward,regression",
        # Both are `st.segmented_control` options, so both readers
        # validate against the control's exact spellings. The layout is given in
        # its hyphenated CLI form on purpose — the parser accepts both, and a
        # link built from a `--compare-layout` value must survive the round trip.
        sk.COMPARE_LAYOUT_PARAM: "side-by-side",
        sk.COMPARE_STIMULUS_PARAM: "B",
        # The data panel reads its menu's spellings, in any case.
        "data_panel": "aois",
        "eye": "R",
    }
    # Colours are read as `#rrggbb` only, so a placeholder is rejected.
    from scanpath_studio.figures.settings_kinds import LINK_PARAMS, SETTINGS, Color

    validated.update(
        {
            param: "#123456"
            for param, key in LINK_PARAMS.items()
            if isinstance(SETTINGS[key], Color)
        }
    )
    # These figure settings are closed vocabularies too.
    validated["fixation_colorbar_orientation"] = "Horizontal"
    validated["heatmap_style"] = "Smoothed"
    validated["heatmap_colorbar_orientation"] = "Horizontal"
    validated["raw_gaze_colorbar_orientation"] = "Horizontal"
    validated["gaze_history"] = "trail"
    validated["marker_size_scale"] = "linear"
    validated["fixation_index_position"] = "inside"
    for category in ("short", "long", "oob", "blink", "flagged", "tagged"):
        validated[f"fixclass_{category}_mode"] = "Hide"
        validated[f"fixclass_{category}_symbol"] = "x"
        # B's flag modes, the same closed vocabulary.
        for side in "bcd":
            validated[f"cmp_{side}_fixclass_{category}_mode"] = "Hide"
    for side in "bcd":
        validated[f"cmp_{side}_saccade_types"] = "forward,regression"
    # The print width's unit.
    validated["export_width_unit"] = "in"
    # The rest of the closed vocabularies: each control's own option.
    validated.update(
        {
            "bg_choice": "White",
            "highlight_style": "Underline",
            "fixation_symbol": "square",
            "heatmap_metric": "duration_ms",
            "heatmap_norm": "Log",
            "illustration_label": "Auto",
            "palette": "Print / grayscale",
            "preproc_short_policy": "Merge",
            "raw_gaze_color_mode": "One color",
            "saccade_color_mode": "By type",
            "saccade_render_mode": "Arc",
            "saccade_source": "Recorded",
            "saccade_arrow_position": "End",
            "saccade_style": "Dashed",
            "selected_fixation_symbol": "square-open",
            "selected_word_style": "Underline",
            "y_axis_title_position": "above",
        }
    )
    # A per-scanpath line style is the selectbox's own label.
    validated.update(
        {p: "Dash-dot" for p in sk.COMPARE_STYLE_PARAMS if p.endswith("_style")}
    )
    for param in sk.SHARE_TOGGLE_PARAMS:
        query[param] = "1"
    for param in sk.SHARE_VALUE_PARAMS:
        query[param] = validated.get(
            param, "Blues" if "colorscale" in param else "Default"
        )
    # Each number inside its control's range: one outside it is clamped with
    # a notice, which would fail the empty-warnings check below.
    from scanpath_studio.figures.settings_kinds import clamp

    for param in sk.SHARE_INT_PARAMS:
        query[param] = str(clamp(LINK_PARAMS[param], 50))
    for param in sk.SHARE_FLOAT_PARAMS:
        query[param] = str(clamp(LINK_PARAMS[param], 1.0))
    for param in (*sk.SHARE_INT_RANGE_PARAMS, *sk.SHARE_FLOAT_RANGE_PARAMS):
        lo, hi = clamp(LINK_PARAMS[param], (5, 10))
        query[param] = f"{lo},{max(hi, lo + 1)}"

    at = AppTest.from_function(_deep_link_app)
    for param, value in query.items():
        at.query_params[param] = value
    at.run(timeout=30)
    assert not at.exception, at.exception
    assert [w.value for w in at.warning] == [], (
        "a pinned URL param no longer parses — see the warning text above"
    )
    assert at.session_state["_source"] == "onestop_ordinary"

    _assert_frozen(
        set(at.session_state["_seeded"]),
        frozenset(sk.SHARE_PARAMS.values()) | sk.URL_SEEDED_STATE_KEYS,
        what="session keys a deep link seeds",
        where="url_state.apply_url_preset()",
    )


def _share_query_app():
    """Populate every shared setting, then build the Share link."""
    import streamlit as st

    from scanpath_studio.shared.constants import ONESTOP_REGIME_CHOICES
    from scanpath_studio.shared.session_keys import (
        SELECTION_STATE_KEYS,
        SHARE_FLOAT_PARAMS,
        SHARE_FLOAT_RANGE_PARAMS,
        SHARE_INT_PARAMS,
        SHARE_INT_RANGE_PARAMS,
        SHARE_TOGGLE_PARAMS,
        SHARE_VALUE_PARAMS,
        SINGLE_ANIMATE,
    )
    from scanpath_studio.ui.url_state import _build_share_query

    for key in SHARE_TOGGLE_PARAMS.values():
        st.session_state[key] = True
    for key in SHARE_VALUE_PARAMS.values():
        st.session_state[key] = "zz"
    for key in SHARE_INT_PARAMS.values():
        st.session_state[key] = 50
    for key in SHARE_FLOAT_PARAMS.values():
        st.session_state[key] = 1.0
    for key in (*SHARE_INT_RANGE_PARAMS.values(), *SHARE_FLOAT_RANGE_PARAMS.values()):
        st.session_state[key] = (5, 10)
    # `cmp_layout` / `cmp_stimulus` describe a comparison, so they are
    # emitted only when one is being shared. Without a `compare` entry here the
    # frozen-param assertion below would report them as "gone from
    # `_build_share_query`" — and, worse, a future genuine removal would be
    # indistinguishable from this harness simply not comparing anything.
    st.session_state["_share_selection"] = {
        "participant_id": "p1",
        "trial_id": "t1",
        "compare": {"participant_id": "p2", "trial_id": "t2"},
    }
    st.session_state[SINGLE_ANIMATE] = True
    for picked in SELECTION_STATE_KEYS.values():
        st.session_state[picked] = ["2"]

    query, caveats = _build_share_query(ONESTOP_REGIME_CHOICES["ordinary"])
    st.session_state["_query"] = query
    st.session_state["_caveats"] = caveats


def test_v2_writes_the_published_figure_names():
    from scanpath_studio.figures.view_request import encode_link

    names = {
        "snap_fixations": "fixation_snap_to_line",
        "snap_position": "fixation_snap_position",
        "coordinate_grid": "show_coordinate_grid",
        "reverse_x": "reverse_x_axis",
        "reverse_y": "reverse_y_axis",
        "show_labels": "show_text",
        "anim_autoplay": "autoplay",
        "anim_grow_fixations": "grow_fixations",
        "anim_fade_fixations": "fade_fixations",
        "anim_grow_start": "grow_start",
        "anim_fade_opacity": "fade_opacity",
        "fix_range": "fixation_index_range",
        "cmp_b_fix_range": "fixation_index_range_b",
    }
    written = parse_qs(encode_link({name: str(i) for i, name in enumerate(names)}))
    assert written == {
        "v": ["2"],
        **{name: [str(i)] for i, name in enumerate(names.values())},
    }


def test_share_link_emits_frozen_params():
    """The Share button emits exactly the pinned params — the write side.

    Read (``apply_url_preset``) and write (``_build_share_query``) are separate
    code paths over the same tables, so both are driven: a param emitted but no
    longer parsed (or vice versa) is a one-way link.
    """
    at = AppTest.from_function(_share_query_app)
    at.run(timeout=30)
    assert not at.exception, at.exception
    assert at.session_state["_caveats"] == []

    from scanpath_studio.figures.view_request import link_params

    query = {k: v[0] for k, v in parse_qs(at.session_state["_query"]).items()}
    assert query["v"] == "2"
    emitted = set(link_params(query)) - {"v"}
    # `URL_OPTIONAL_PARAMS` are emitted only when there is something to say —
    # `setup_prov` is absent for a shareable source that declares no monitor
    # (Authoring, Synthetic) — so they are compared separately from the set every
    # fully-populated session emits.
    _assert_frozen(
        emitted - sk.URL_OPTIONAL_PARAMS,
        sk.SHARE_QUERY_PARAMS,
        what="params the Share link emits",
        where="url_state._build_share_query()",
    )
    accepted = sk.URL_PRESET_PARAMS | sk.URL_SELECTION_PARAMS | sk.URL_OPTIONAL_PARAMS
    assert emitted <= accepted, (
        "the Share link emits a param the deep-link reader doesn't parse: "
        f"{sorted(emitted - accepted)}"
    )


def _restore_config_app():
    """Restore a complete, fully-valid saved config; record what it wrote."""
    import pandas as pd
    import streamlit as st

    from scanpath_studio.figures.figure_style import SACCADE_CLASS_EDITABLE
    from scanpath_studio.figures.settings_document import LAYER_STATE_KEYS
    from scanpath_studio.ui.controls import color_field_options, numeric_field_options
    from scanpath_studio.ui.trial_picker import build_combo_options
    from scanpath_studio.ui.url_state import (
        _restore_plot_config,
        apply_pending_preprocessing,
    )

    fixations = pd.DataFrame(st.session_state["_fix"])
    combos, _, _ = build_combo_options(fixations)
    color_by = color_field_options(fixations)[0]
    numeric = numeric_field_options(fixations)
    flag = {"mode": "Highlight", "threshold_ms": 80, "symbol": "x", "color": "#ff0000"}
    compare_entry = {
        "fixation_color": "#111111",
        "saccade_color": "#222222",
        "saccade_style": "Solid",
        "saccade_width": 2.0,
        "marker_size_range": [4, 10],
        "hollow_fixations": True,
        "fixation_opacity": 0.5,
        "label_pattern": "{participant_id} · {trial_id}",
        "word_box_color": "#333333",
        "word_box_fill_color": "#444444",
        "word_box_line_opacity": 0.6,
        "word_box_fill_opacity": 0.3,
        "raw_gaze_color": "#555555",
        "heatmap_colorscale": "Blues",
    }
    config = {
        "schema": st.session_state["_schema"],
        "column_mapping": {"col_map_fix_participant": "participant_id"},
        "layers": {key: True for key in LAYER_STATE_KEYS},
        "coloring": {
            "palette": "Default (colorblind-safe)",
            "color_by": color_by,
            "heatmap_style": "Word boxes",
            "heatmap_norm": "Linear",
            "heatmap_metric": "duration_ms",
            "show_fixation_colorbar": True,
            "show_heatmap_colorbar": True,
            "show_raw_gaze_colorbar": True,
            "fixation_colorscale": "Blues",
            "heatmap_colorscale": "Greens",
            "fixation_range": [0, 1],
            "heatmap_color_range": [0, 1],
            "saccade_color": "#112233",
            "saccade_style": "Solid",
            "saccade_width": 2.0,
            "saccade_opacity": 0.5,
            "saccade_render_mode": "Arc",
            "saccade_source": "Recorded",
            "saccade_arrow_position": "End",
            "saccade_color_mode": "One color",
            "show_saccade_type_legend": True,
            "show_color_legend": True,
            "show_highlight_legend": True,
            "saccade_type_colors": {c: "#445566" for c in SACCADE_CLASS_EDITABLE},
            # The reading-class filter — a real subset, since the reader
            # validates the names against the classes this build knows.
            "saccade_types": ["forward", "regression"],
            "fixation_snap_to_line": True,
            "fixation_snap_position": 0.25,
            "drift_correction": "Warp",
            "drift_connectors": True,
            "fixation_symbol": "circle",
            "fixation_color": "#778899",
            "hollow_fixations": True,
            "fixation_opacity": 0.8,
            "stimulus_image_opacity": 0.5,
            "stimulus_image_offset_x": 1.0,
            "stimulus_image_offset_y": 2.0,
            "stimulus_image_scale": 1.5,
            "fixation_colorbar_orientation": "Vertical",
            "fixation_colorbar_tickangle": 10,
            "fixation_colorbar_tickfont_size": 12,
            "heatmap_colorbar_orientation": "Horizontal",
            "heatmap_colorbar_tickangle": -10,
            "heatmap_colorbar_tickfont_size": 14,
            "raw_gaze_colorbar_orientation": "Horizontal",
            "raw_gaze_colorbar_tickangle": 20,
            "raw_gaze_colorbar_tickfont_size": 11,
        },
        "sizing": {
            "marker_size_range": [4, 10],
            "marker_size_scale": "log",
            "marker_duration_range": [80, 900],
            "show_duration_size_legend": False,
            "fixation_index_font_size": 12,
            "fixation_index_font_color": "#000000",
            "fixation_index_position": "below",
            "base_font_size": 14,
        },
        "animation": {
            "grid_step_ms": 100,
            "max_frames": 360,
            "playback_speed": 2.0,
            "gaze_history": "all",
            "gaze_trail_ms": 333,
            "gaze_hold": True,
            "gaze_fade": True,
            "highlight_current_word": True,
            "trail_fixations": True,
            "trail_length": 5,
            "gaze_spotlight": True,
            "spotlight_size": 0.3,
            "spotlight_shade": 0.5,
            "estimate_onsets": True,
            "fixation_gap_ms": 30,
        },
        # Figure → Legends: every legend, as the writer saves them.
        "legends": {
            "compare": {
                "position": "left-outside",
                "arrangement": "stacked",
                "size": 14,
            },
            "saccades": {
                "position": "right-outside",
                "arrangement": "auto",
                "size": None,
            },
            "colors": {
                "position": "bottom-left-outside",
                "arrangement": "side-by-side",
            },
            "size_key": {"position": "top-left-inside", "arrangement": "stacked"},
            "highlight": {"position": "bottom-center-outside", "size": 13},
        },
        # Export → Current figure's print size.
        "export": {"width": 180.0, "unit": "mm", "dpi": 600},
        "canvas_px": {"width": 1000, "height": 800},
        "axes": {
            "x_field": numeric[0],
            "y_field": numeric[1],
            "reverse_x": True,
            "reverse_y": True,
            "coordinate_grid": True,
            "coordinate_grid_auto": False,
            "coordinate_grid_spacing": 250.0,
            "crop_margin_auto": False,
            "crop_margin_px": 40.0,
            "x_range": [100.0, 900.0],
            "y_range": [50.0, 600.0],
            "x_axis_title": "Time",
            "show_x_axis_title": True,
            "x_tick_step": 1.0,
            "x_tick_suffix": " s",
            "chart_x_range": [0.0, 3.0],
            "y_axis_title": "Position (px)",
            "show_y_axis_title": True,
            "y_axis_title_position": "above",
            "y_tick_step": 200.0,
            "y_tick_suffix": "",
            "chart_y_range": [300.0, 900.0],
        },
        "text": {
            "scale_text_to_boxes": True,
            "line_spacing": 3.0,
            "font_family": "Arial",
            "text_color": "#010203",
            "font_color": "#111111",
            "redact_text": True,
        },
        "highlighting": {
            "highlight_style": "Mark text",
            "highlight_column": "is_in_aspan",
            "fixation_flags": {
                "short": flag,
                "long": flag,
                "oob": flag,
                "blink": flag,
                "flagged": flag,
                "tagged": {**flag, "tags": ["Target"]},
            },
            "highlight_tags": ["Review"],
            "highlight_text_color": "#123456",
            # Deliberately NOT a BACKGROUND_PRESETS value, so the custom-colour
            # branch runs and both background keys are exercised.
            "background_color": "#abcdef",
            "highlight_border_color": "#000000",
            "selected_fixation_symbol": "square-open",
            "selected_fixation_color": "#009e73",
            "selected_word_style": "Underline",
            "selected_word_color": "#009e73",
        },
        "labels": {
            "show_title": True,
            "show_caption": True,
            "title_pattern": "{participant_id} · {trial_id}",
            "caption_pattern": "{text_id} · {n_fixations} fixations",
        },
        # Raw gaze's own style (`available`/`points` are read-only).
        "raw_gaze": {
            "color_mode": "One color",
            "color": "#445566",
            "marker_size": 6.0,
            "opacity": 0.4,
            "legend": True,
        },
        "word_boxes": {
            "color": "#112233",
            "line_opacity": 0.6,
            "fill_color": "#445566",
            "fill_opacity": 0.2,
        },
        # B's entry carries B's own filters too.
        "compare": [
            compare_entry,
            {
                **compare_entry,
                "fixation_flags": {
                    "short": {"mode": "Hide", "threshold_ms": 90},
                    "long": {"mode": "Highlight", "threshold_ms": 900},
                    "oob": {"mode": "Hide"},
                    "blink": {"mode": "Off"},
                    "flagged": {"mode": "Hide"},
                    "tagged": {"mode": "Highlight"},
                },
                "saccade_types": ["forward", "regression"],
            },
            # C's and D's styles, and their own filters.
            *(
                {
                    **compare_entry,
                    "fixation_flags": {
                        "short": {"mode": "Hide", "threshold_ms": 90},
                        "long": {"mode": "Highlight", "threshold_ms": 900},
                        "oob": {"mode": "Hide"},
                        "blink": {"mode": "Off"},
                        "flagged": {"mode": "Hide"},
                        "tagged": {"mode": "Highlight"},
                    },
                    "saccade_types": ["forward"],
                }
                for _ in range(2)
            ),
        ],
        # The compare *view*, distinct from the per-scanpath styling
        # list above. Both fields are validated against the segmented controls'
        # options, so placeholders would be skipped rather than written.
        "compare_view": {"layout": "Stacked", "stimulus": "A", "legend": True},
        "selection": {
            "participant_id": "p1",
            "trial_id": "t1",
            "fixation_window": [2, 4],
            "window_all_trials": False,
            "selected_fixations": ["2"],
            "selected_words": ["3"],
            # Scanpaths B, C and D, each with a screen.
            "compared": [
                {
                    "participant_id": "p2",
                    "trial_id": "t1",
                    "screen_id": "2",
                    "fixation_window": [3, 5],
                },
                {
                    "participant_id": "p1",
                    "trial_id": "t2",
                    "screen_id": "1",
                    "fixation_window": [2, 3],
                },
                {
                    "participant_id": "p2",
                    "trial_id": "t1",
                    "screen_id": "1",
                    "fixation_window": [1, 2],
                },
            ],
        },
        "mode": {"animate": True, "compare": True},
        # The finer design choices.
        "design": {
            "heatmap_opacity_auto": False,
            "heatmap_opacity": 0.8,
            "title_font_size": 28,
            "caption_font_size": 16,
            "caption_color": "#222222",
            "show_plot_frame": False,
            "show_credit": True,
            "plot_frame_color": "#999999",
            "saccade_arrow_size": 18.0,
            "anim_grow_start": 0.4,
            "anim_fade_opacity": 0.5,
            "fixation_outline_width": 1.5,
            "fixation_outline_color": "#336699",
            "coordinate_grid_font_size": 12,
            **{
                f"{bar}_colorbar_{name}": value
                for bar in ("fixation", "heatmap", "raw_gaze")
                for name, value in (
                    ("thickness", 20),
                    ("length_auto", False),
                    ("length", 0.5),
                )
            },
        },
        "annotations": [],
    }
    config["experimental_setup"] = {
        "monitor_width_mm": 597,
        "viewing_distance_mm": 800,
        "display_dpi": 96,
        "stimulus_font_pt": 12,
        "use_stimulus_font_pt": False,
    }
    config["illustration"] = {"label_mode": "Auto", "text": ""}
    config["preprocessing"] = {
        "enabled": False,
        "discard_blink_adjacent": True,
        "short_policy": "Off",
        "short_threshold_ms": 80,
        "merge_distance_chars": 1.0,
    }
    config["text"].update(word_hover_fields=[], fixation_hover_fields=[])
    config["coloring"].update(heatmap_sigma_auto=True, heatmap_sigma_px=20)
    if config["schema"] == 11:
        from scanpath_studio.figures.settings_document import pack_settings

        config = pack_settings(config)
    before = set(st.session_state.keys())
    applied, skipped = _restore_plot_config(config, combos, fixations)
    # With the Preprocessing panel shown its keys are staged for the next run,
    # which applies them before those widgets render; do that step here too.
    apply_pending_preprocessing()
    st.session_state["_written"] = sorted(
        set(st.session_state.keys()) - before - {"_written", "_applied", "_skipped"}
    )
    st.session_state["_applied"] = applied
    st.session_state["_skipped"] = skipped


@pytest.mark.parametrize("schema", [10, sk.PLOT_CONFIG_SCHEMA_VERSION])
def test_saved_config_restore_writes_frozen_state_keys(schema):
    """A complete saved config restores exactly the pinned session keys.

    Drives the reader with every field the writer emits, all valid, so nothing
    is skipped: what lands in ``session_state`` is the saved-config contract.
    """
    at = AppTest.from_function(_restore_config_app)
    at.session_state["_fix"] = _FIX_COLUMNS
    at.session_state["_schema"] = schema
    at.run(timeout=30)
    assert not at.exception, at.exception
    assert at.session_state["_skipped"] == [], (
        "a field of the current saved-config format was rejected by its own "
        "reader — the writer and reader disagree about the format"
    )

    written = set(at.session_state["_written"])
    mapping_keys = {k for k in written if k.startswith(sk.COLUMN_MAPPING_PREFIX)}
    # A settings file does not re-map the dataset — the mapping is ✏️ Edit
    # dataset → Download setup file's file — even when an old one carries it.
    assert mapping_keys == set(), sorted(mapping_keys)

    expected = (
        sk.PLOT_CONFIG_STATE_KEYS
        | sk.PLOT_CONFIG_OTHER_STATE_KEYS
        | sk.compare_state_keys(0)
        | sk.compare_state_keys(1)
        | sk.compare_state_keys(2)
        | sk.compare_state_keys(3)
    )
    _assert_frozen(
        written - mapping_keys,
        expected,
        what="session keys a saved config restores",
        where="url_state._restore_plot_config()",
    )


def _setup_prov_round_trip_app():
    """Emit `setup_prov` for a corpus that declares a monitor, then read it back."""
    from urllib.parse import parse_qs as _parse_qs

    import streamlit as st

    from scanpath_studio.shared.constants import ONESTOP_REGIME_CHOICES
    from scanpath_studio.ui.url_state import _build_share_query, apply_url_preset

    st.session_state["_share_selection"] = {"participant_id": "p1", "trial_id": "t1"}
    query, _ = _build_share_query(ONESTOP_REGIME_CHOICES["ordinary"])
    st.session_state["_query"] = query

    # Feed the emitted params straight back through the reader.
    st.query_params.clear()
    for key, values in _parse_qs(query).items():
        st.query_params[key] = values[0]
    apply_url_preset()


def test_setup_provenance_round_trips_through_the_share_link():
    """A link carries the recording setup's *values*; without the badge the
    recipient cannot tell a monitor the sender measured from one the app
    assumed on their behalf."""
    at = AppTest.from_function(_setup_prov_round_trip_app)
    at.run(timeout=30)
    assert not at.exception, at.exception

    emitted = parse_qs(at.session_state["_query"])
    assert emitted[sk.SETUP_PROVENANCE_PARAM] == [
        "screen:measured,geom:assumed,text:measured"
    ]
    # The reader parks the parsed badge for the UI.
    assert at.session_state[sk.SETUP_PROVENANCE_STATE_KEY] == {
        "screen": "measured",
        "geometry": "assumed",
        "text": "measured",
    }


def _compare_share_round_trip_app():
    """Emit the comparison selection, then read it back."""
    from urllib.parse import parse_qs as _parse_qs

    import streamlit as st

    from scanpath_studio.shared.constants import DEMO_CHOICE, SYNTHETIC_CHOICE
    from scanpath_studio.ui.url_state import _build_share_query, apply_url_preset

    st.session_state["_share_selection"] = {
        "participant_id": "p1",
        "trial_id": "t1",
        "compare": {
            "participant_id": "p2",
            "trial_id": "t2",
            "source": SYNTHETIC_CHOICE,
            "screen_id": "page_2",
        },
    }
    query, caveats = _build_share_query(DEMO_CHOICE)
    st.session_state["_query"] = query
    st.session_state["_caveats"] = caveats

    st.query_params.clear()
    for key, values in _parse_qs(query).items():
        st.query_params[key] = values[0]
    apply_url_preset()


def test_compare_selection_round_trips_through_the_share_link():
    """A `cmp_source` naming B's corpus without naming B's trial would restore
    nothing, so the pair travels together."""
    at = AppTest.from_function(_compare_share_round_trip_app)
    at.run(timeout=30)
    assert not at.exception, at.exception

    emitted = parse_qs(at.session_state["_query"])
    assert emitted[sk.COMPARE_PARAM] == ["p2:t2"]
    assert emitted[sk.COMPARE_SOURCE_PARAM] == ["synthetic"]
    # The reader turns Compare on and parks B for the picker, which is the only
    # place the candidate *labels* exist.
    assert at.session_state["single_compare_toggle"] is True
    assert at.session_state[sk.PENDING_COMPARE_STATE_KEY] == {
        "participant_id": "p2",
        "trial_id": "t2",
    }
    assert at.session_state[sk.COMPARE_SOURCE_STATE_KEY] == "Synthetic test trial"
    # B's own screen travels too, into B's own navigator.
    assert emitted[sk.COMPARE_SCREEN_PARAM] == ["page_2"]
    assert at.session_state["single_compare_screen_id"] == "page_2"


def _compare_share_unshareable_app():
    """A stale selection naming a removed source cannot be shared."""
    import streamlit as st

    from scanpath_studio.shared.constants import DEMO_CHOICE
    from scanpath_studio.ui.url_state import _build_share_query

    st.session_state["_share_selection"] = {
        "participant_id": "p1",
        "trial_id": "t1",
        "compare": {
            "participant_id": "p2",
            "trial_id": "t2",
            "source": "My upload",
        },
    }
    query, caveats = _build_share_query(DEMO_CHOICE)
    st.session_state["_query"] = query
    st.session_state["_caveats"] = caveats


def test_an_unshareable_compare_source_is_declared_not_dropped():
    at = AppTest.from_function(_compare_share_unshareable_app)
    at.run(timeout=30)
    assert not at.exception, at.exception

    emitted = parse_qs(at.session_state["_query"])
    # Neither half is emitted — a `compare=` without its `cmp_source` would land
    # the recipient on a trial id looked up in the *wrong* corpus.
    assert sk.COMPARE_PARAM not in emitted
    assert sk.COMPARE_SOURCE_PARAM not in emitted
    assert sk.COMPARE_DATASET_PARAM not in emitted
    assert sk.COMPARE_DATASET_ID_PARAM not in emitted
    assert any("My upload" in caveat for caveat in at.session_state["_caveats"])


def test_b_dataset_reference_params_are_pinned():
    params = {
        sk.COMPARE_DATASET_PARAM,
        sk.COMPARE_DATASET_ID_PARAM,
        sk.COMPARE_DATASET_DIGEST_PARAM,
        sk.COMPARE_CORPUS_PARAM,
    }
    assert params == {
        "cmp_dataset",
        "cmp_dataset_id",
        "cmp_dataset_digest",
        "cmp_corpus",
    }
    assert params <= sk.URL_SELECTION_PARAMS
    assert params <= sk.URL_OPTIONAL_PARAMS


def test_match_param_is_pinned():
    """The Comparisons subtab's *Match field*: navigation, written only from
    that subtab, so a link may lack it and the settings file never has it."""
    assert sk.PARAM_MATCH == "match"
    assert sk.PARAM_MATCH in sk.URL_SELECTION_PARAMS
    assert sk.PARAM_MATCH in sk.URL_OPTIONAL_PARAMS
    assert sk.PARAM_MATCH not in sk.SHARE_PARAMS
    assert sk.MATCH_LINK_STATE_KEY == "_match_link"
    assert sk.MATCH_LINK_STATE_KEY in sk.URL_SEEDED_STATE_KEYS


def test_fixation_window_scope_param_is_pinned():
    """*Keep this range across trials* on the link: a switch, written only
    while on, so a link may lack it."""
    assert sk.SHARE_TOGGLE_PARAMS["fix_range_all_trials"] == (
        "single_fix_range_all_trials"
    )
    assert "fix_range_all_trials" in sk.URL_OPTIONAL_PARAMS


def test_corpus_bookmark_keys_and_sections_frozen():
    # Existing links and tutorial steps still use the published section names.
    assert sk.URL_BOUND_WIDGET_KEYS == {
        "corpus_subtab",
        "corpus_group_by",
        "corpus_measure",
        "corpus_spread",
        "corpus_show",
        "corpus_characteristic",
    }
    assert tuple(sk.CorpusSection) == (
        "Overview",
        "Text characteristics",
        "Per text",
        "Per sentence",
        "Per participant",
        "Groups",
    )


def test_every_corpus_section_has_a_view():
    from scanpath_studio.ui import corpus_tab

    assert set(corpus_tab._SECTION_VIEWS) == set(sk.CorpusSection)


def _groups_definition_app():
    """The Groups subtab's toggle + group definition, drawn only while
    `_groups_open` — the way only the open Corpus subtab is drawn."""
    import pandas as pd
    import streamlit as st

    from scanpath_studio.ui import corpus_tab

    if not st.session_state.get("_groups_open", True):
        st.write("Per text")
        return
    frame = pd.DataFrame(
        {
            "participant_id": ["p1", "p2", "p3", "p4"],
            "difficulty_level": ["Adv", "Ele", "Adv", "Ele"],
        }
    )
    if corpus_tab._groups_compare_toggle():
        corpus_tab._render_group_definition(frame, frame, key="cmp", two_groups=True)


def test_the_groups_setup_survives_another_subtab():
    """Leaving Groups for another Corpus subtab and back keeps both the
    Compare toggle and the group definitions."""
    at = AppTest.from_function(_groups_definition_app)
    at.run(timeout=30)
    at.toggle(key=editor_key(at, "groups_compare")).set_value(True).run(timeout=30)
    at.multiselect(key=editor_key(at, "cmp_b")).set_value(["Adv", "Ele"]).run(
        timeout=30
    )
    assert not at.exception, at.exception
    at.session_state["_groups_open"] = False
    at.run(timeout=30)
    at.session_state["_groups_open"] = True
    at.run(timeout=30)
    assert not at.exception, at.exception
    assert at.toggle(key=editor_key(at, "groups_compare")).value is True
    assert at.multiselect(key=editor_key(at, "cmp_b")).value == ["Adv", "Ele"]


def test_replay_fixations_param_is_pinned():
    """A replay link with fixations hidden says so explicitly; one without
    this param was written before it existed and reopens with fixations."""
    assert sk.REPLAY_FIXATIONS_PARAM == "replay_fixations"
    assert "replay_fixations" in sk.URL_OPTIONAL_PARAMS
