"""Session-state keys that carry an **external contract** — a wire format.

These strings are not local variable names. Each one appears in at least one of
three places that outlive the running process:

* the **deep link / Share URL** (``url_state._URL_PRESETS`` on the read side,
  ``url_state._build_share_query`` on the write side) — links live in other
  people's bookmarks, papers, issue trackers and embedded review apps;
* the **settings and setup files** (🔗 Share → Settings file, written by
  ``tabs._build_studio_config`` and read by ``url_state._restore_plot_config``;
  ✏️ Edit dataset → Download setup file, written by ``wizard._wizard_setup_config``) —
  files sit on disk for months;
* the **pre-widget seeding** both of the above rely on: values are written into
  ``st.session_state`` *before* the widget exists, so the key is the only thing
  connecting the stored value to the control it drives.

**Renaming one of these strings breaks existing share links and saved configs,
and nothing fails loudly** — the link still opens, the config still restores,
they just silently drop the setting. That is why they are pinned here and in
``tests/test_session_key_contract.py``: a rename now fails a test instead of a
user's old link.

Scope is deliberately narrow. This module does **not** try to name all
~270 ``session_state`` keys in the app — a key with no external contract is just
a local variable and can be renamed freely. Only the contract keys live here.

Adding a key to the wire format? Add the constant **and** put it in the frozen
grouping below in the same commit; the contract test tells you so by name.
Changing the *meaning* or encoding of an existing key is the same kind of break
as renaming it — take a new key instead.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType

# ---------------------------------------------------------------------------
# Visualization settings — the `global_*` keys the plot rail's widgets own.
# Every one of these round-trips through BOTH the share link and the saved
# config.
# ---------------------------------------------------------------------------
GLOBAL_SHOW_WORDS = "global_show_words"
# The ⬚ Word boxes section's style: outline + its opacity, fill + its opacity.
GLOBAL_WORD_BOX_COLOR = "global_word_box_color"
GLOBAL_WORD_BOX_LINE_OPACITY = "global_word_box_line_opacity"
GLOBAL_WORD_BOX_FILL_COLOR = "global_word_box_fill_color"
GLOBAL_WORD_BOX_FILL_OPACITY = "global_word_box_fill_opacity"
GLOBAL_SHOW_LABELS = "global_show_labels"
# 📄 Stimulus → Text → Redact: a block over each word instead of the word.
GLOBAL_REDACT_TEXT = "global_redact_text"
# The 📄 Stimulus section's master switch.
GLOBAL_SHOW_STIMULUS = "global_show_stimulus"
GLOBAL_SHOW_FIX = "global_show_fix"
GLOBAL_SHOW_ORDER = "global_show_order"
GLOBAL_SHOW_SACCADES = "global_show_saccades"
GLOBAL_SHOW_SACCADE_ARROWS = "global_show_saccade_arrows"
GLOBAL_SACCADE_TYPE_LEGEND = "global_saccade_type_legend"
GLOBAL_SHOW_COLOR_LEGEND = "global_show_color_legend"
#: The note naming the highlighted words (Figure → Legends).
GLOBAL_SHOW_HIGHLIGHT_LEGEND = "global_show_highlight_legend"
# Snap to line and where on the line. The older "Snap above words" key,
# `global_fixation_snap_to_word`, is still read — see `LEGACY_SESSION_KEYS`.
GLOBAL_FIXATION_SNAP_TO_LINE = "global_fixation_snap_to_line"
GLOBAL_FIXATION_SNAP_POSITION = "global_fixation_snap_position"
GLOBAL_ANIM_AUTOPLAY = "global_anim_autoplay"
# The replay's current fixation grows over its duration; earlier ones fade.
GLOBAL_ANIM_GROW_FIXATIONS = "global_anim_grow_fixations"
GLOBAL_ANIM_FADE_FIXATIONS = "global_anim_fade_fixations"
# How small a growing fixation starts, and how faint a faded one is.
GLOBAL_ANIM_GROW_START = "global_anim_grow_start"
GLOBAL_ANIM_FADE_OPACITY = "global_anim_fade_opacity"
GLOBAL_SHOW_HEATMAP = "global_show_heatmap"
GLOBAL_SHOW_RAW_GAZE = "global_show_raw_gaze"
# Raw gaze's own style.
GLOBAL_RAW_GAZE_COLOR = "global_raw_gaze_color"
GLOBAL_RAW_GAZE_MARKER_SIZE = "global_raw_gaze_marker_size"
GLOBAL_RAW_GAZE_OPACITY = "global_raw_gaze_opacity"
# Each colour scale's bar — the fixations' and the heatmap's — has its own
# switch and style.
GLOBAL_SHOW_FIXATION_COLORBAR = "global_show_fixation_colorbar"
GLOBAL_SHOW_HEATMAP_COLORBAR = "global_show_heatmap_colorbar"
GLOBAL_HOLLOW_FIXATIONS = "global_hollow_fixations"
GLOBAL_SCALE_TEXT_TO_BOXES = "global_scale_text_to_boxes"
GLOBAL_COLOR_BY = "global_color_by"
GLOBAL_HEATMAP_STYLE = "global_heatmap_style"
# The Smoothed heatmap's blur: automatic, or a fixed σ in px.
GLOBAL_HEATMAP_SIGMA_AUTO = "global_heatmap_sigma_auto"
GLOBAL_HEATMAP_SIGMA_PX = "global_heatmap_sigma_px"
GLOBAL_HEATMAP_NORM = "global_heatmap_norm"
GLOBAL_HEATMAP_METRIC = "global_heatmap_metric"
GLOBAL_CRITICAL_SPAN_STYLE = "global_critical_span_style"
GLOBAL_HIGHLIGHT_COLUMN = "global_highlight_column"
GLOBAL_X_FIELD = "global_x_field"
GLOBAL_Y_FIELD = "global_y_field"
# Run a chart axis the other way (chart axes only).
GLOBAL_REVERSE_X_AXIS = "global_reverse_x_axis"
GLOBAL_REVERSE_Y_AXIS = "global_reverse_y_axis"
GLOBAL_SACCADE_STYLE = "global_saccade_style"
GLOBAL_SACCADE_RENDER_MODE = "global_saccade_render_mode"
# Vertical drift correction.
GLOBAL_ALIGN_ALGORITHM = "global_align_algorithm"
GLOBAL_ALIGN_CONNECTORS = "global_align_connectors"
GLOBAL_ILLUSTRATION_LABEL = "global_illustration_label"
GLOBAL_ILLUSTRATION_TEXT = "global_illustration_text"
GLOBAL_PREPROC_ENABLED = "global_preproc_enabled"
GLOBAL_PREPROC_BLINK_ADJACENT = "global_preproc_blink_adjacent"
GLOBAL_PREPROC_SHORT_POLICY = "global_preproc_short_policy"
GLOBAL_PREPROC_SHORT_THRESHOLD_MS = "global_preproc_short_threshold_ms"
GLOBAL_PREPROC_MERGE_DISTANCE_CHARS = "global_preproc_merge_distance_chars"
GLOBAL_FIXATION_SYMBOL = "global_fixation_symbol"
GLOBAL_FIXATION_COLOR = "global_fixation_color"
GLOBAL_PALETTE = "global_palette"
GLOBAL_FIXATION_COLORSCALE = "global_fixation_colorscale"
GLOBAL_HEATMAP_COLORSCALE = "global_heatmap_colorscale"
GLOBAL_SACCADE_COLOR = "global_saccade_color"
GLOBAL_SACCADE_COLOR_MODE = "global_saccade_color_mode"
GLOBAL_SACCADE_CLASS_COLOR_FORWARD = "global_saccade_class_color_forward"
GLOBAL_SACCADE_CLASS_COLOR_SKIP = "global_saccade_class_color_skip"
GLOBAL_SACCADE_CLASS_COLOR_REFIXATION = "global_saccade_class_color_refixation"
GLOBAL_SACCADE_CLASS_COLOR_RETURN_SWEEP = "global_saccade_class_color_return_sweep"
GLOBAL_SACCADE_CLASS_COLOR_REGRESSION = "global_saccade_class_color_regression"
# The saccade reading-class *filter* (which classes are drawn at all),
# a list of class names. Wire format because a "regressions only" figure is
# exactly the kind of view a link or a saved config exists to reproduce.
GLOBAL_SACCADE_CLASSES = "global_saccade_classes"
GLOBAL_ORDER_FONT_COLOR = "global_order_font_color"
GLOBAL_TEXT_COLOR = "global_text_color"
GLOBAL_HIGHLIGHT_TEXT_COLOR = "global_highlight_text_color"
GLOBAL_BG_CHOICE = "global_bg_choice"
GLOBAL_BG_CUSTOM = "global_bg_custom"
GLOBAL_FONT_FAMILY = "global_font_family"
GLOBAL_WORD_HOVER_MEASURE = "global_word_hover_measure"
GLOBAL_WORD_HOVER_FIELDS = "global_word_hover_fields"
GLOBAL_FIXATION_HOVER_FIELDS = "global_fixation_hover_fields"
GLOBAL_ORDER_FONT_SIZE = "global_order_font_size"
# Where the fixation index sits on its marker: above, inside or below.
GLOBAL_ORDER_LABEL_POSITION = "global_order_label_position"
GLOBAL_ANIM_GRID_STEP_MS = "global_anim_grid_step_ms"
GLOBAL_ANIM_MAX_FRAMES = "global_anim_max_frames"
GLOBAL_LINE_SPACING = "global_line_spacing"
GLOBAL_SACCADE_WIDTH = "global_saccade_width"
# The saccade lines' and arrows' opacity.
GLOBAL_SACCADE_OPACITY = "global_saccade_opacity"
GLOBAL_FIXATION_OPACITY = "global_fixation_opacity"
GLOBAL_STIMULUS_IMAGE_OPACITY = "global_stimulus_image_opacity"
GLOBAL_STIMULUS_IMAGE_OFFSET_X = "global_stimulus_image_offset_x"
GLOBAL_STIMULUS_IMAGE_OFFSET_Y = "global_stimulus_image_offset_y"
GLOBAL_STIMULUS_IMAGE_SCALE = "global_stimulus_image_scale"
GLOBAL_MARKER_SIZE_RANGE = "global_marker_size_range"
# The fixed duration scale: curve (or "relative"), its ms bounds, and its key.
GLOBAL_MARKER_SIZE_SCALE = "global_marker_size_scale"
GLOBAL_MARKER_DURATION_RANGE = "global_marker_duration_range"
GLOBAL_DURATION_SIZE_LEGEND = "global_duration_size_legend"
# Figure → Legends: where each legend sits. One key per legend and
# part, ``global_legend_<kind>_{position,arrangement,size}``, for the kinds in
# `constants.LEGEND_KINDS` (spelled out here, as everything in this file is).
LEGEND_KIND_NAMES = ("compare", "saccades", "colors", "size_key", "highlight")
LEGEND_STATE_KEYS = frozenset(
    f"global_legend_{kind}_{part}"
    for kind in LEGEND_KIND_NAMES
    for part in ("position", "arrangement", "size")
)
GLOBAL_FIXATION_COLOR_RANGE = "global_fixation_color_range"
GLOBAL_HEATMAP_COLOR_RANGE = "global_heatmap_color_range"
GLOBAL_SHOW_STIMULUS_IMAGE = "global_show_stimulus_image"
GLOBAL_FIT_TO_MONITOR = "global_fit_to_monitor"
# Optional screen-coordinate grid and its automatic/manual interval.
GLOBAL_SHOW_COORDINATE_GRID = "global_show_coordinate_grid"
GLOBAL_COORDINATE_GRID_AUTO = "global_coordinate_grid_auto"
GLOBAL_COORDINATE_GRID_SPACING = "global_coordinate_grid_spacing"
# Crop to data's margin — automatic, or a number of screen px.
GLOBAL_CROP_MARGIN_AUTO = "global_crop_margin_auto"
GLOBAL_CROP_MARGIN_PX = "global_crop_margin_px"
# Title/caption on the figure.
GLOBAL_SHOW_TITLE = "global_show_title"
GLOBAL_SHOW_CAPTION = "global_show_caption"
GLOBAL_TITLE_PATTERN = "global_title_pattern"
GLOBAL_CAPTION_PATTERN = "global_caption_pattern"
# The "Made with Scanpath Studio" credit line under the plot.
GLOBAL_SHOW_CREDIT = "global_show_credit"
# Colour-bar styling, the span border colour, the fixation flags (one
# mode/threshold/symbol/colour group per category; `oob` and `blink` have no
# threshold — geometry and blink tests, not durations) and Compare's A/B legend.
GLOBAL_FIXATION_COLORBAR_ORIENTATION = "global_fixation_colorbar_orientation"
GLOBAL_FIXATION_COLORBAR_TICKANGLE = "global_fixation_colorbar_tickangle"
GLOBAL_FIXATION_COLORBAR_TICKFONT_SIZE = "global_fixation_colorbar_tickfont_size"
GLOBAL_HEATMAP_COLORBAR_ORIENTATION = "global_heatmap_colorbar_orientation"
GLOBAL_HEATMAP_COLORBAR_TICKANGLE = "global_heatmap_colorbar_tickangle"
GLOBAL_HEATMAP_COLORBAR_TICKFONT_SIZE = "global_heatmap_colorbar_tickfont_size"
GLOBAL_SPAN_BORDER_COLOR = "global_span_border_color"
# The finer design choices. Each one's link param is its key without
# `global_` (`DESIGN_*_PARAMS`), and the settings file keeps them by the same
# names in its `design` section.
GLOBAL_HEATMAP_OPACITY_AUTO = "global_heatmap_opacity_auto"
GLOBAL_HEATMAP_OPACITY = "global_heatmap_opacity"
GLOBAL_TITLE_FONT_SIZE = "global_title_font_size"
GLOBAL_CAPTION_FONT_SIZE = "global_caption_font_size"
GLOBAL_CAPTION_COLOR = "global_caption_color"
GLOBAL_SHOW_PLOT_FRAME = "global_show_plot_frame"
GLOBAL_PLOT_FRAME_COLOR = "global_plot_frame_color"
GLOBAL_SACCADE_ARROW_SIZE = "global_saccade_arrow_size"
GLOBAL_FIXATION_OUTLINE_WIDTH = "global_fixation_outline_width"
GLOBAL_FIXATION_OUTLINE_COLOR = "global_fixation_outline_color"
GLOBAL_COORDINATE_GRID_FONT_SIZE = "global_coordinate_grid_font_size"
GLOBAL_FIXATION_COLORBAR_THICKNESS = "global_fixation_colorbar_thickness"
GLOBAL_FIXATION_COLORBAR_LENGTH_AUTO = "global_fixation_colorbar_length_auto"
GLOBAL_FIXATION_COLORBAR_LENGTH = "global_fixation_colorbar_length"
GLOBAL_HEATMAP_COLORBAR_THICKNESS = "global_heatmap_colorbar_thickness"
GLOBAL_HEATMAP_COLORBAR_LENGTH_AUTO = "global_heatmap_colorbar_length_auto"
GLOBAL_HEATMAP_COLORBAR_LENGTH = "global_heatmap_colorbar_length"
DESIGN_TOGGLE_PARAMS: Mapping[str, str] = MappingProxyType(
    {
        "heatmap_opacity_auto": GLOBAL_HEATMAP_OPACITY_AUTO,
        "show_plot_frame": GLOBAL_SHOW_PLOT_FRAME,
        "show_credit": GLOBAL_SHOW_CREDIT,
        "fixation_colorbar_length_auto": GLOBAL_FIXATION_COLORBAR_LENGTH_AUTO,
        "heatmap_colorbar_length_auto": GLOBAL_HEATMAP_COLORBAR_LENGTH_AUTO,
    }
)
DESIGN_COLOR_PARAMS: Mapping[str, str] = MappingProxyType(
    {
        "caption_color": GLOBAL_CAPTION_COLOR,
        "plot_frame_color": GLOBAL_PLOT_FRAME_COLOR,
        "fixation_outline_color": GLOBAL_FIXATION_OUTLINE_COLOR,
    }
)
DESIGN_INT_PARAMS: Mapping[str, str] = MappingProxyType(
    {
        "title_font_size": GLOBAL_TITLE_FONT_SIZE,
        "caption_font_size": GLOBAL_CAPTION_FONT_SIZE,
        "coordinate_grid_font_size": GLOBAL_COORDINATE_GRID_FONT_SIZE,
        "fixation_colorbar_thickness": GLOBAL_FIXATION_COLORBAR_THICKNESS,
        "heatmap_colorbar_thickness": GLOBAL_HEATMAP_COLORBAR_THICKNESS,
    }
)
DESIGN_FLOAT_PARAMS: Mapping[str, str] = MappingProxyType(
    {
        "heatmap_opacity": GLOBAL_HEATMAP_OPACITY,
        "saccade_arrow_size": GLOBAL_SACCADE_ARROW_SIZE,
        "fixation_outline_width": GLOBAL_FIXATION_OUTLINE_WIDTH,
        "anim_grow_start": GLOBAL_ANIM_GROW_START,
        "anim_fade_opacity": GLOBAL_ANIM_FADE_OPACITY,
        "fixation_colorbar_length": GLOBAL_FIXATION_COLORBAR_LENGTH,
        "heatmap_colorbar_length": GLOBAL_HEATMAP_COLORBAR_LENGTH,
    }
)
GLOBAL_FIXCLASS_SHORT_MODE = "global_fixclass_short_mode"
GLOBAL_FIXCLASS_SHORT_THRESHOLD_MS = "global_fixclass_short_threshold_ms"
GLOBAL_FIXCLASS_SHORT_SYMBOL = "global_fixclass_short_symbol"
GLOBAL_FIXCLASS_SHORT_COLOR = "global_fixclass_short_color"
GLOBAL_FIXCLASS_LONG_MODE = "global_fixclass_long_mode"
GLOBAL_FIXCLASS_LONG_THRESHOLD_MS = "global_fixclass_long_threshold_ms"
GLOBAL_FIXCLASS_LONG_SYMBOL = "global_fixclass_long_symbol"
GLOBAL_FIXCLASS_LONG_COLOR = "global_fixclass_long_color"
GLOBAL_FIXCLASS_OOB_MODE = "global_fixclass_oob_mode"
GLOBAL_FIXCLASS_OOB_SYMBOL = "global_fixclass_oob_symbol"
GLOBAL_FIXCLASS_OOB_COLOR = "global_fixclass_oob_color"
GLOBAL_FIXCLASS_BLINK_MODE = "global_fixclass_blink_mode"
GLOBAL_FIXCLASS_BLINK_SYMBOL = "global_fixclass_blink_symbol"
GLOBAL_FIXCLASS_BLINK_COLOR = "global_fixclass_blink_color"
GLOBAL_SHOW_COMPARE_LEGEND = "global_show_compare_legend"

# --- The recording setup ----------------------------------------------------
# On the link, each one is emitted only when it differs from what the
# recipient's own session would resolve for the same source (see
# `URL_OPTIONAL_PARAMS`).
GLOBAL_BASE_FONT_SIZE = "global_base_font_size"
GLOBAL_CANVAS_WIDTH = "global_canvas_width"
GLOBAL_CANVAS_HEIGHT = "global_canvas_height"
GLOBAL_MONITOR_WIDTH_MM = "global_monitor_width_mm"
GLOBAL_VIEWING_DISTANCE_MM = "global_viewing_distance_mm"
GLOBAL_DISPLAY_DPI = "global_display_dpi"
GLOBAL_STIMULUS_FONT_PT = "global_stimulus_font_pt"
GLOBAL_USE_STIMULUS_FONT_PT = "global_use_stimulus_font_pt"

# --- Export → Current figure's print size -----------------------------------
# Not `global_*`: the size a file is written at is not part of a design. On the
# link and in the settings file, but only while a width is set.
EXPORT_FIGURE_WIDTH = "export_figure_width"
EXPORT_FIGURE_WIDTH_UNIT = "export_figure_width_unit"
EXPORT_FIGURE_DPI = "export_figure_dpi"

# --- Trial-picker keys a link / config seeds (utils.select_trial owns them) --
# `_SELECTION_PREFIXES` in url_state is ("single",); these are that prefix's
# widget keys, seeded before the picker renders.
SINGLE_SELECT_TRIAL_MODE = "single_select_trial_mode"
#: The picked reading — ``utils.reading_key(participant, trial)``. A trial id
#: alone (an older recovery cache) still reopens its trial when one reader has
#: it (`url_state._settle_picker_selection`).
SINGLE_TRIAL_ID = "single_trial_id"
#: One-shot: the trial a link or settings file chose, so the per-dataset
#: trial memory never takes it for one carried over (`utils.select_trial`).
SINGLE_TRIAL_CHOSEN = "_single_trial_chosen"
SINGLE_PARTICIPANT = "single_participant"
SINGLE_SLIDER = "single_slider"
SINGLE_ANIMATE = "single_animate"
#: Show the chips above the plot (default on). Hiding keeps the field
#: selection (`trial_chip_fields`), so showing them again restores the row.
SINGLE_SHOW_CHIPS = "single_show_chips"
#: The Comparisons subtab's view: its matches in a grid of panels, or overlaid
#: with the selected trial on one figure.
MULTI_VIEW = "multi_view"
MULTI_VIEW_GRID = "Grid"
MULTI_VIEW_OVERLAY = "Overlay"
#: *View* as a link's ``match_view=`` spells it.
MATCH_VIEW_LINK_VALUES = {"grid": MULTI_VIEW_GRID, "overlay": MULTI_VIEW_OVERLAY}
#: The ⚙ Playback replay speed. Mode-local, like `single_animate`, which is
#: why it is `single_*` rather than `global_*`.
SINGLE_PLAYBACK_SPEED = "single_playback_speed"
#: The fixation-index window, on the link as `?fix_range=lo,hi`.
SINGLE_FIX_RANGE = "single_fix_range"
#: Turned on by a `?compare=` deep link, exactly as `?tab=animation` turns on
#: `single_animate`.
SINGLE_COMPARE_TOGGLE = "single_compare_toggle"
#: How the two scanpaths are arranged — "Overlay" / "Side by side" / "Stacked".
#: On the wire, or a shared comparison would always reopen as Overlay.
SINGLE_COMPARE_LAYOUT = "single_compare_layout"
#: Which reading supplies an overlay's word boxes + text — "Both" / "A" / "B".
#: Two datasets' AOIs coincide only when the text is identical.
SINGLE_COMPARE_STIMULUS = "single_compare_stimulus"

# --- Public-OneStop source options an older deep link carries --------------
# Still seeded, never emitted — see `URL_LEGACY_PARAMS`.
ONESTOP_VARIANT = "onestop_variant"
ONESTOP_REGIME = "onestop_regime"
ONESTOP_PARTS = "onestop_parts"

# --- Infrastructure keys the URL / config paths read or stamp ---------------
DEEPLINK_PARTICIPANT = "_deeplink_participant"
# The per-trial annotation store; owned by annotations.py (pinned equal to it by
# the contract test). Schema 2–3 configs carried it; from schema 4 it travels
# in its own file (🗂️ Data → Annotations) and the recovery cache. It holds the
# selected dataset's store only; the others wait under
# `annotations.DATASET_STORE_KEY`, which is not wire format (never in a link).
TRIAL_ANNOTATIONS = "trial_annotations"
# The user's saved design library, one of the keys the on-device recovery
# cache writes to its manifest, so the designs survive closing the app.
# Schema 2–3 configs carried it under `design_presets`; from schema 4 it has
# its own Export / Import on the saved-designs menu. Owned by controls.py
# (pinned equal to it by the contract test).
DESIGN_PRESETS = "_design_presets"
# The column mapping is seeded key-by-key from a setup file's `column_mapping`
# section (✏️ Edit dataset → Download setup file) and stored the same way in the
# recovery cache; the prefix is the contract, the suffixes are data-dependent.
COLUMN_MAPPING_PREFIX = "col_map_"

# --- Per-scanpath comparison styling (config `compare` list) ----------------
# Templates, not keys: the list index is substituted at read/write time.
CMP_FIX_COLOR = "cmp{idx}_fix_color"
CMP_SACCADE_COLOR = "cmp{idx}_saccade_color"
CMP_SACCADE_STYLE = "cmp{idx}_saccade_style"
CMP_SACCADE_WIDTH = "cmp{idx}_saccade_width"
CMP_MARKER_SIZE_RANGE = "cmp{idx}_marker_size_range"
CMP_HOLLOW = "cmp{idx}_hollow"
CMP_OPACITY = "cmp{idx}_opacity"
# The A/B legend label override ("" = the auto "participant · trial").
CMP_LABEL_PATTERN = "cmp{idx}_label_pattern"
# The word-box outline override ("" = the scanpath's own fixation colour).
CMP_BOX_COLOR = "cmp{idx}_box_color"
# The word-box fill override ("" = the figure's `global_word_box_fill_color`).
CMP_BOX_FILL_COLOR = "cmp{idx}_box_fill_color"
# The word-box outline's / fill's opacity (absent = the figure's).
CMP_BOX_LINE_OPACITY = "cmp{idx}_box_line_opacity"
CMP_BOX_FILL_OPACITY = "cmp{idx}_box_fill_opacity"
# The raw-gaze sample colour override ("" = the scanpath's own fixation colour).
CMP_RAW_GAZE_COLOR = "cmp{idx}_raw_gaze_color"
# The heatmap colour-scale override ("" = the figure's `global_heatmap_colorscale`).
CMP_HEATMAP_COLORSCALE = "cmp{idx}_heatmap_colorscale"

# --- Scanpath B's own filters in Compare ------------------------------------
# A's filters are the rail's ordinary ones (`global_fixclass_*`,
# `global_saccade_classes`, `single_fix_range`), which is what makes a filter set
# on one trial still apply once a second is brought in. Only B has keys of its
# own — B-only on purpose rather than `cmp{idx}_*` templates, since a `cmp0_*`
# copy would hand A a second, competing filter. B's Highlight marker and colour
# are A's: what B chooses is *which* fixations, not how a flag is drawn.
CMP_B_FIXCLASS_SHORT_MODE = "cmp1_fixclass_short_mode"
CMP_B_FIXCLASS_SHORT_THRESHOLD_MS = "cmp1_fixclass_short_threshold_ms"
CMP_B_FIXCLASS_LONG_MODE = "cmp1_fixclass_long_mode"
CMP_B_FIXCLASS_LONG_THRESHOLD_MS = "cmp1_fixclass_long_threshold_ms"
CMP_B_FIXCLASS_OOB_MODE = "cmp1_fixclass_oob_mode"
CMP_B_FIXCLASS_BLINK_MODE = "cmp1_fixclass_blink_mode"
CMP_B_SACCADE_CLASSES = "cmp1_saccade_classes"
#: B's fixation-index window — A's slider, for the second scanpath.
SINGLE_COMPARE_FIX_RANGE = "single_compare_fix_range"
#: …on the wire. Optional, like A's `fix_range`: an untouched window is the
#: trial's own full range, not a setting.
COMPARE_FIX_RANGE_PARAM = "cmp_b_fix_range"
#: The B filter keys a saved config's second `compare` entry restores.
COMPARE_B_FILTER_STATE_KEYS = frozenset(
    {
        CMP_B_FIXCLASS_SHORT_MODE,
        CMP_B_FIXCLASS_SHORT_THRESHOLD_MS,
        CMP_B_FIXCLASS_LONG_MODE,
        CMP_B_FIXCLASS_LONG_THRESHOLD_MS,
        CMP_B_FIXCLASS_OOB_MODE,
        CMP_B_FIXCLASS_BLINK_MODE,
        CMP_B_SACCADE_CLASSES,
    }
)

#: The link's spelling of the same styles: ``cmp_a_<field>`` for the
#: first scanpath (``cmp0_*``) and ``cmp_b_<field>`` for the second (``cmp1_*``),
#: ``<field>`` being the saved config's own name for it. The letters rather than
#: the index because that is what every other surface calls the two scanpaths —
#: ``style_a`` / ``style_b``, ``--label-a`` / ``--label-b``, ``cmp_stimulus=A|B``.
COMPARE_STYLE_SIDES = (("a", 0), ("b", 1))


def _compare_style_params(*fields: str) -> dict[str, str]:
    """``{"cmp_a_<field>": "cmp0_<field>", "cmp_b_<field>": "cmp1_<field>"}``."""
    return {
        f"cmp_{side}_{name}": f"cmp{idx}_{name}"
        for side, idx in COMPARE_STYLE_SIDES
        for name in fields
    }


#: Where a deep link parks the recording-setup keys it seeded, and the
#: source it resolved to (`url_state.scope_link_setup`), so that source's own
#: monitor / typeface snap (`app.seed_canvas_state`) leaves them alone on the
#: recipient's first run instead of overwriting the sender's values with the
#: corpus defaults. A one-shot handoff, not a setting.
LINK_SETUP_STATE_KEY = "_link_setup_keys"

#: The interface mode in force this session ("essentials" / "full"), seeded
#: once from `?ui=` or the cookie by `ui_mode.seed_mode`.
UI_MODE = "ui_mode"
#: The browser cookie that remembers the mode between visits.
UI_MODE_COOKIE = "sps_ui_mode"

# ---------------------------------------------------------------------------
# URL query-parameter names that are NOT viz settings — the selection half of a
# deep link, plus legacy aliases still read from old links.
# ---------------------------------------------------------------------------
PARAM_SOURCE = "source"
PARAM_PARTICIPANT = "participant"
PARAM_TRIAL = "trial"  # slider index (read-only; Share emits `trial_id`)
PARAM_TRIAL_ID = "trial_id"
PARAM_TAB = "tab"
# The Essentials / Full interface mode (`ui_mode.resolve_mode`). A viewer's own
# preference, so it is read from a link but never written by Share.
PARAM_UI = "ui"
PARAM_PREPARE = "prepare"
# Opens the Comparisons subtab on this *Match field*: a column as the dataset
# names it, or `same_text` / `same_participant` (`tabs.match_from_link`). Where
# to look, not a figure setting, so the settings file leaves it out.
PARAM_MATCH = "match"
# Beside `match=`: the Comparisons subtab's *View*, `grid` or `overlay`.
PARAM_MATCH_VIEW = "match_view"
PARAM_ONESTOP_VARIANT = "onestop_variant"
PARAM_ONESTOP_REGIME = "onestop_regime"
PARAM_ONESTOP_PARTS = "onestop_parts"
# Legacy inverse of `show_order`, still parsed so older links keep working.
PARAM_HIDE_FIXATION_NUMBERS = "hide_fixation_numbers"
# The one switch title and caption shared before each got its own; still read
# (it turns both on or off), never written.
PARAM_SHOW_TITLE_CAPTION = "show_title_caption"
# The colour-bar settings the fixations and the heatmap shared before each had
# its own; still read (each sets both bars), never written.
PARAM_LEGACY_COLORBAR = (
    "show_colorbars",
    "colorbar_orientation",
    "colorbar_tickangle",
    "colorbar_tickfont_size",
)

# Every public corpus on the deep link.
#
# `?source=corpus` says the data source is one entry of
# `app.public_dataset_registry()` — the public corpora, a catalogue that varies
# per machine and so cannot have one `?source=` token each. `?corpus=` names
# which, by a slug of the entry's *stable identifier* (its registry `short`) —
# never of its display label, which is copy and will be reworded.
#
# OneStop's regimes keep tokens of their own (`onestop_<regime>`) and are
# emitted in preference to this pair.
PARAM_CORPUS = "corpus"

# A dataset the user added, by its name. Its files can't travel in a
# link, so the name is what lets the recipient's app open it when it holds a
# dataset of that name, and say which dataset is missing when it doesn't —
# rather than apply the view to whatever else is open. Read in `app.main`, like
# `corpus`; emitted only for an added dataset.
PARAM_DATASET = "dataset"
PARAM_DATASET_DIGEST = "dataset_digest"
PARAM_DATASET_ID = "dataset_id"

# Corpus bookmarks store the section, summary unit and displayed measure label.
# `corpus_navigation` reads and writes them together when the visible
# destination or its nested profile changes. The session measure holds its key.
CORPUS_SUBTAB = "corpus_subtab"
CORPUS_GROUP_BY = "corpus_group_by"
CORPUS_MEASURE = "corpus_measure"
URL_BOUND_WIDGET_KEYS = frozenset({CORPUS_SUBTAB, CORPUS_GROUP_BY, CORPUS_MEASURE})


class CorpusSection(StrEnum):
    """The Corpus Analysis sections, by the names ``corpus_subtab`` carries.

    Links, recipes and the guides' steps hold these strings, so a value never
    changes; the order is the page's.
    """

    OVERVIEW = "Overview"
    PER_TEXT = "Per text"
    PER_SENTENCE = "Per sentence"
    PER_PARTICIPANT = "Per participant"
    GROUPS = "Groups"


# Where `?source=` lands. Written by `app.main`'s source dispatch — every
# `?source=` token resolves to `data_source_choice` there, and
# `?source=corpus` adds `public_dataset_choice` (the
# corpus behind the picker's collapse of any registry label to
# `PUBLIC_DATASETS_CHOICE`). Pinned here because a link writes them; they are
# **not** in `URL_SEEDED_STATE_KEYS`, which is specifically what
# `url_state._apply_url_preset` seeds.
DATA_SOURCE_CHOICE = "data_source_choice"
PUBLIC_DATASET_CHOICE = "public_dataset_choice"

# How the recording setup's three groups came to be known,
# as `screen:assumed,geom:skipped,text:measured`. Metadata *about* the settings a
# link already carries — it takes no input and changes no figure, so it stops at
# the UI / link / saved-config / export surfaces and deliberately never becomes a
# `render` flag or a builder argument.
SETUP_PROVENANCE_PARAM = "setup_prov"
# Where the arriving badge is parked for the UI to read. Not itself a *setting*,
# so it is not in PLOT_CONFIG_STATE_KEYS — it describes the values beside it.
SETUP_PROVENANCE_STATE_KEY = "_setup_provenance_arrived"

# The comparison's *second* scanpath.
#
# `compare` is `<participant>:<trial>` — B's real ids, never the `dataset · pid`
# form the compare frames use internally. It is Compare's link representation
# (as `?tab=animation` is Animate's), and it names B's trial: a `cmp_source`
# that named B's corpus without naming B's trial would restore nothing.
#
# A built-in B uses `cmp_source` in the same vocabulary as `source`;
# `cmp_source=corpus` names the catalogue entry by its unique `cmp_corpus` slug. An
# uploaded B carries its displayed name and local ID. With neither source
# reference B belongs to A's dataset.
COMPARE_PARAM = "compare"
COMPARE_SOURCE_PARAM = "cmp_source"
COMPARE_CORPUS_PARAM = "cmp_corpus"
COMPARE_DATASET_PARAM = "cmp_dataset"
COMPARE_DATASET_ID_PARAM = "cmp_dataset_id"
COMPARE_DATASET_DIGEST_PARAM = "cmp_dataset_digest"
#: B's screen of a multipart trial — `screen=` is A's. Emitted only beside
#: `compare=`, and seeded into B's own navigator (`single_compare_screen_id`).
COMPARE_SCREEN_PARAM = "cmp_screen"
#: The compare layout and the overlay's stimulus source. Closed
#: vocabularies, so a bad value raises and the reader's "Ignored bad URL param"
#: warning fires rather than the widget wedging on an option it has never heard of.
COMPARE_LAYOUT_PARAM = "cmp_layout"
COMPARE_STIMULUS_PARAM = "cmp_stimulus"
#: Widget key holding the picked comparison dataset (`tabs`/`compare_source`).
COMPARE_SOURCE_STATE_KEY = "cmp_dataset"
# Upload names are nonempty. The empty option always selects A’s source.
SAME_DATASET = ""
#: Scanpath B remembered as ``(participant_id, trial_id)`` — the picker's
#: own key holds a label rebuilt relative to A, so this is B's stable name. Kept
#: in the recovery cache with ``cmp_dataset``, so a refresh keeps B's trial.
COMPARE_IDENTITY_STATE_KEY = "_compare_selected_identity"
#: The fixation-index window on the wire. Its own constant because two
#: frozen groupings name it: the encoding group
#: (`SHARE_INT_RANGE_PARAMS`) and `URL_OPTIONAL_PARAMS`, which is what says
#: a link may legitimately not carry it.
FIX_RANGE_PARAM = "fix_range"
#: *Keep this range across trials*: the fixation window applies to every
#: trial, clamped to each one's length.
SINGLE_FIX_RANGE_ALL_TRIALS = "single_fix_range_all_trials"
#: …on the wire, as "1" and only while it is on (off is the default).
FIX_RANGE_ALL_TRIALS_PARAM = "fix_range_all_trials"
#: Whether a linked replay draws fixations. Share writes ``replay_fixations=0``
#: beside ``show_fixations=0`` when the link opens a replay with the fixations
#: hidden. A link that opens a replay with ``show_fixations=0`` and no
#: ``replay_fixations`` was shared while a replay always drew fixations, so it
#: opens with them shown; ``show_fixations`` then sets the static figure's.
REPLAY_FIXATIONS_PARAM = "replay_fixations"
#: Where an arriving `compare=` selection waits until the candidate list exists.
#: The picker's own key holds a *label* built at render time, so a link can't
#: seed it directly — the same problem `PENDING_TRIAL_KEY` solves for A.
PENDING_COMPARE_STATE_KEY = "_pending_compare"
#: A link's ``match=``, read once: ``{"value": …}`` until the Comparisons subtab
#: checks it against the dataset's *Match* options, which marks it ``done`` (and
#: ``rejected`` when it names none of them).
MATCH_LINK_STATE_KEY = "_match_link"
#: How Share → Link spells the *Match field* the Comparisons subtab last showed.
#: Set while that subtab is drawn and dropped when another one (Share aside)
#: opens, so a link carries ``match=`` only when shared from Comparisons.
MATCH_SHARE_STATE_KEY = "_match_share"
#: B's own screen navigator, seeded by `cmp_screen=` and by a settings file's
#: `selection.compare.screen_id` (schema 6).
SINGLE_COMPARE_SCREEN_ID = "single_compare_screen_id"
#: Scanpath A's screen of a multipart trial (`tabs._render_screen_navigator`).
SINGLE_SCREEN_ID = "single_screen_id"

# ---------------------------------------------------------------------------
# Frozen groupings — `url_key -> session_state key`, one mapping per encoding.
# The GROUP a param sits in is part of the wire format too: it decides how the
# value is written into the URL and coerced back out ("1"/"0", str, int, float,
# "lo,hi"). Moving a param between groups changes the encoding, so the contract
# test pins the groups separately rather than one flat set.
# ---------------------------------------------------------------------------
# bool -> "1"/"0"
SHARE_TOGGLE_PARAMS: Mapping[str, str] = MappingProxyType(
    {
        **DESIGN_TOGGLE_PARAMS,
        "show_words": GLOBAL_SHOW_WORDS,
        "show_labels": GLOBAL_SHOW_LABELS,
        "redact_text": GLOBAL_REDACT_TEXT,
        "show_stimulus": GLOBAL_SHOW_STIMULUS,
        "show_fixations": GLOBAL_SHOW_FIX,
        "show_order": GLOBAL_SHOW_ORDER,
        "show_saccades": GLOBAL_SHOW_SACCADES,
        "show_saccade_arrows": GLOBAL_SHOW_SACCADE_ARROWS,
        "saccade_type_legend": GLOBAL_SACCADE_TYPE_LEGEND,
        "show_color_legend": GLOBAL_SHOW_COLOR_LEGEND,
        "show_highlight_legend": GLOBAL_SHOW_HIGHLIGHT_LEGEND,
        "duration_size_legend": GLOBAL_DURATION_SIZE_LEGEND,
        "snap_fixations": GLOBAL_FIXATION_SNAP_TO_LINE,
        "align_connectors": GLOBAL_ALIGN_CONNECTORS,
        "anim_autoplay": GLOBAL_ANIM_AUTOPLAY,
        "anim_grow_fixations": GLOBAL_ANIM_GROW_FIXATIONS,
        "anim_fade_fixations": GLOBAL_ANIM_FADE_FIXATIONS,
        "show_heatmap": GLOBAL_SHOW_HEATMAP,
        "show_raw_gaze": GLOBAL_SHOW_RAW_GAZE,
        "show_fixation_colorbar": GLOBAL_SHOW_FIXATION_COLORBAR,
        "show_heatmap_colorbar": GLOBAL_SHOW_HEATMAP_COLORBAR,
        "heatmap_sigma_auto": GLOBAL_HEATMAP_SIGMA_AUTO,
        "hollow_fixations": GLOBAL_HOLLOW_FIXATIONS,
        "scale_text_to_boxes": GLOBAL_SCALE_TEXT_TO_BOXES,
        "show_title": GLOBAL_SHOW_TITLE,
        "show_caption": GLOBAL_SHOW_CAPTION,
        "coordinate_grid": GLOBAL_SHOW_COORDINATE_GRID,
        "coordinate_grid_auto": GLOBAL_COORDINATE_GRID_AUTO,
        "reverse_x": GLOBAL_REVERSE_X_AXIS,
        "reverse_y": GLOBAL_REVERSE_Y_AXIS,
        "crop_margin_auto": GLOBAL_CROP_MARGIN_AUTO,
        "preproc_enabled": GLOBAL_PREPROC_ENABLED,
        "preproc_blink_adjacent": GLOBAL_PREPROC_BLINK_ADJACENT,
        "show_stimulus_image": GLOBAL_SHOW_STIMULUS_IMAGE,
        "fit_to_monitor": GLOBAL_FIT_TO_MONITOR,
        "show_compare_legend": GLOBAL_SHOW_COMPARE_LEGEND,
        # Recording setup, then the per-scanpath compare styles.
        "use_stimulus_font_pt": GLOBAL_USE_STIMULUS_FONT_PT,
        **_compare_style_params("hollow"),
        # The trial chips above the plot.
        "show_chips": SINGLE_SHOW_CHIPS,
        # The fixation window's scope. Optional on the wire (see
        # `URL_OPTIONAL_PARAMS`): only a window kept across trials says so.
        FIX_RANGE_ALL_TRIALS_PARAM: SINGLE_FIX_RANGE_ALL_TRIALS,
    }
)

# string / choice / colour
SHARE_VALUE_PARAMS: Mapping[str, str] = MappingProxyType(
    {
        **DESIGN_COLOR_PARAMS,
        "export_width_unit": EXPORT_FIGURE_WIDTH_UNIT,
        "color_by": GLOBAL_COLOR_BY,
        "heatmap_style": GLOBAL_HEATMAP_STYLE,
        "heatmap_norm": GLOBAL_HEATMAP_NORM,
        "heatmap_metric": GLOBAL_HEATMAP_METRIC,
        "critical_span_style": GLOBAL_CRITICAL_SPAN_STYLE,
        "highlight_column": GLOBAL_HIGHLIGHT_COLUMN,
        "x_field": GLOBAL_X_FIELD,
        "y_field": GLOBAL_Y_FIELD,
        "saccade_style": GLOBAL_SACCADE_STYLE,
        "saccade_render_mode": GLOBAL_SACCADE_RENDER_MODE,
        "marker_size_scale": GLOBAL_MARKER_SIZE_SCALE,
        "order_label_position": GLOBAL_ORDER_LABEL_POSITION,
        "align_algorithm": GLOBAL_ALIGN_ALGORITHM,
        "fixation_symbol": GLOBAL_FIXATION_SYMBOL,
        "fixation_color": GLOBAL_FIXATION_COLOR,
        "palette": GLOBAL_PALETTE,
        "fixation_colorscale": GLOBAL_FIXATION_COLORSCALE,
        "heatmap_colorscale": GLOBAL_HEATMAP_COLORSCALE,
        "saccade_color": GLOBAL_SACCADE_COLOR,
        "raw_gaze_color": GLOBAL_RAW_GAZE_COLOR,
        "word_box_color": GLOBAL_WORD_BOX_COLOR,
        "word_box_fill_color": GLOBAL_WORD_BOX_FILL_COLOR,
        "saccade_color_mode": GLOBAL_SACCADE_COLOR_MODE,
        "saccade_color_forward": GLOBAL_SACCADE_CLASS_COLOR_FORWARD,
        "saccade_color_skip": GLOBAL_SACCADE_CLASS_COLOR_SKIP,
        "saccade_color_refixation": GLOBAL_SACCADE_CLASS_COLOR_REFIXATION,
        "saccade_color_return_sweep": GLOBAL_SACCADE_CLASS_COLOR_RETURN_SWEEP,
        "saccade_color_regression": GLOBAL_SACCADE_CLASS_COLOR_REGRESSION,
        "saccade_classes": GLOBAL_SACCADE_CLASSES,
        "order_font_color": GLOBAL_ORDER_FONT_COLOR,
        "text_color": GLOBAL_TEXT_COLOR,
        "highlight_text_color": GLOBAL_HIGHLIGHT_TEXT_COLOR,
        "bg_choice": GLOBAL_BG_CHOICE,
        "bg_custom": GLOBAL_BG_CUSTOM,
        "font_family": GLOBAL_FONT_FAMILY,
        "word_hover_measure": GLOBAL_WORD_HOVER_MEASURE,
        "word_hover_fields": GLOBAL_WORD_HOVER_FIELDS,
        "fixation_hover_fields": GLOBAL_FIXATION_HOVER_FIELDS,
        "illustration_label": GLOBAL_ILLUSTRATION_LABEL,
        "illustration_text": GLOBAL_ILLUSTRATION_TEXT,
        "preproc_short_policy": GLOBAL_PREPROC_SHORT_POLICY,
        "title_pattern": GLOBAL_TITLE_PATTERN,
        "caption_pattern": GLOBAL_CAPTION_PATTERN,
        # Compare-mode settings rather than viz settings, but they ride
        # the same value encoding, and a compare link that restores neither the
        # layout nor the stimulus source restores the wrong figure.
        COMPARE_LAYOUT_PARAM: SINGLE_COMPARE_LAYOUT,
        COMPARE_STIMULUS_PARAM: SINGLE_COMPARE_STIMULUS,
        # Colour-bar styling, the span border, the fixation flags.
        "fixation_colorbar_orientation": GLOBAL_FIXATION_COLORBAR_ORIENTATION,
        "heatmap_colorbar_orientation": GLOBAL_HEATMAP_COLORBAR_ORIENTATION,
        "span_border_color": GLOBAL_SPAN_BORDER_COLOR,
        "fixclass_short_mode": GLOBAL_FIXCLASS_SHORT_MODE,
        "fixclass_short_symbol": GLOBAL_FIXCLASS_SHORT_SYMBOL,
        "fixclass_short_color": GLOBAL_FIXCLASS_SHORT_COLOR,
        "fixclass_long_mode": GLOBAL_FIXCLASS_LONG_MODE,
        "fixclass_long_symbol": GLOBAL_FIXCLASS_LONG_SYMBOL,
        "fixclass_long_color": GLOBAL_FIXCLASS_LONG_COLOR,
        "fixclass_oob_mode": GLOBAL_FIXCLASS_OOB_MODE,
        "fixclass_oob_symbol": GLOBAL_FIXCLASS_OOB_SYMBOL,
        "fixclass_oob_color": GLOBAL_FIXCLASS_OOB_COLOR,
        "fixclass_blink_mode": GLOBAL_FIXCLASS_BLINK_MODE,
        "fixclass_blink_symbol": GLOBAL_FIXCLASS_BLINK_SYMBOL,
        "fixclass_blink_color": GLOBAL_FIXCLASS_BLINK_COLOR,
        # Per-scanpath compare styles.
        **_compare_style_params(
            "fix_color",
            "saccade_color",
            "saccade_style",
            "label_pattern",
            "box_color",
            "box_fill_color",
            "raw_gaze_color",
            "heatmap_colorscale",
        ),
        # Scanpath B's own filters.
        "cmp_b_saccade_classes": CMP_B_SACCADE_CLASSES,
        "cmp_b_fixclass_short_mode": CMP_B_FIXCLASS_SHORT_MODE,
        "cmp_b_fixclass_long_mode": CMP_B_FIXCLASS_LONG_MODE,
        "cmp_b_fixclass_oob_mode": CMP_B_FIXCLASS_OOB_MODE,
        "cmp_b_fixclass_blink_mode": CMP_B_FIXCLASS_BLINK_MODE,
    }
)

# int
SHARE_INT_PARAMS: Mapping[str, str] = MappingProxyType(
    {
        **DESIGN_INT_PARAMS,
        "export_dpi": EXPORT_FIGURE_DPI,
        "order_font_size": GLOBAL_ORDER_FONT_SIZE,
        "anim_grid_step_ms": GLOBAL_ANIM_GRID_STEP_MS,
        "anim_max_frames": GLOBAL_ANIM_MAX_FRAMES,
        # Colour-bar styling, the fixation-flag thresholds.
        "fixation_colorbar_tickangle": GLOBAL_FIXATION_COLORBAR_TICKANGLE,
        "fixation_colorbar_tickfont_size": GLOBAL_FIXATION_COLORBAR_TICKFONT_SIZE,
        "heatmap_colorbar_tickangle": GLOBAL_HEATMAP_COLORBAR_TICKANGLE,
        "heatmap_colorbar_tickfont_size": GLOBAL_HEATMAP_COLORBAR_TICKFONT_SIZE,
        "fixclass_short_threshold_ms": GLOBAL_FIXCLASS_SHORT_THRESHOLD_MS,
        "fixclass_long_threshold_ms": GLOBAL_FIXCLASS_LONG_THRESHOLD_MS,
        # Recording setup.
        "canvas_width": GLOBAL_CANVAS_WIDTH,
        "canvas_height": GLOBAL_CANVAS_HEIGHT,
        "base_font_size": GLOBAL_BASE_FONT_SIZE,
        # Scanpath B's own filter thresholds.
        "cmp_b_fixclass_short_threshold_ms": CMP_B_FIXCLASS_SHORT_THRESHOLD_MS,
        "cmp_b_fixclass_long_threshold_ms": CMP_B_FIXCLASS_LONG_THRESHOLD_MS,
    }
)

# float
SHARE_FLOAT_PARAMS: Mapping[str, str] = MappingProxyType(
    {
        **DESIGN_FLOAT_PARAMS,
        "export_width": EXPORT_FIGURE_WIDTH,
        "line_spacing": GLOBAL_LINE_SPACING,
        "heatmap_sigma_px": GLOBAL_HEATMAP_SIGMA_PX,
        "preproc_short_threshold_ms": GLOBAL_PREPROC_SHORT_THRESHOLD_MS,
        "preproc_merge_distance_chars": GLOBAL_PREPROC_MERGE_DISTANCE_CHARS,
        "saccade_width": GLOBAL_SACCADE_WIDTH,
        "saccade_opacity": GLOBAL_SACCADE_OPACITY,
        "fixation_opacity": GLOBAL_FIXATION_OPACITY,
        "snap_position": GLOBAL_FIXATION_SNAP_POSITION,
        "stimulus_image_opacity": GLOBAL_STIMULUS_IMAGE_OPACITY,
        "stimulus_image_offset_x": GLOBAL_STIMULUS_IMAGE_OFFSET_X,
        "stimulus_image_offset_y": GLOBAL_STIMULUS_IMAGE_OFFSET_Y,
        "stimulus_image_scale": GLOBAL_STIMULUS_IMAGE_SCALE,
        "coordinate_grid_spacing": GLOBAL_COORDINATE_GRID_SPACING,
        "crop_margin": GLOBAL_CROP_MARGIN_PX,
        "raw_gaze_marker_size": GLOBAL_RAW_GAZE_MARKER_SIZE,
        "raw_gaze_opacity": GLOBAL_RAW_GAZE_OPACITY,
        "word_box_line_opacity": GLOBAL_WORD_BOX_LINE_OPACITY,
        "word_box_fill_opacity": GLOBAL_WORD_BOX_FILL_OPACITY,
        # The replay speed.
        "playback_speed": SINGLE_PLAYBACK_SPEED,
        # Recording setup, then the per-scanpath compare styles.
        "monitor_width_mm": GLOBAL_MONITOR_WIDTH_MM,
        "viewing_distance_mm": GLOBAL_VIEWING_DISTANCE_MM,
        "display_dpi": GLOBAL_DISPLAY_DPI,
        "stimulus_font_pt": GLOBAL_STIMULUS_FONT_PT,
        **_compare_style_params(
            "saccade_width", "opacity", "box_line_opacity", "box_fill_opacity"
        ),
    }
)

# (int, int) -> "lo,hi"
SHARE_INT_RANGE_PARAMS: Mapping[str, str] = MappingProxyType(
    {
        "marker_size_range": GLOBAL_MARKER_SIZE_RANGE,
        "marker_duration_range": GLOBAL_MARKER_DURATION_RANGE,
        # The fixation-index window. Optional on the wire (see
        # `URL_OPTIONAL_PARAMS`): the slider *defaults* to the trial's own full
        # range, so an untouched one is not a setting and must not be stamped
        # onto every link.
        FIX_RANGE_PARAM: SINGLE_FIX_RANGE,
        # Per-scanpath compare styles.
        **_compare_style_params("marker_size_range"),
        # B's window; optional on the same terms as A's.
        COMPARE_FIX_RANGE_PARAM: SINGLE_COMPARE_FIX_RANGE,
    }
)

# (float, float) -> "lo,hi"
SHARE_FLOAT_RANGE_PARAMS: Mapping[str, str] = MappingProxyType(
    {
        "fixation_color_range": GLOBAL_FIXATION_COLOR_RANGE,
        "heatmap_color_range": GLOBAL_HEATMAP_COLOR_RANGE,
    }
)

# Saved-config `layers` key -> session key (the config's own naming,
# deliberately different from the URL params above).
PLOT_CONFIG_LAYER_KEYS: Mapping[str, str] = MappingProxyType(
    {
        "words": GLOBAL_SHOW_WORDS,
        "word_labels": GLOBAL_SHOW_LABELS,
        "stimulus": GLOBAL_SHOW_STIMULUS,
        "fixations": GLOBAL_SHOW_FIX,
        "order_labels": GLOBAL_SHOW_ORDER,
        "saccades": GLOBAL_SHOW_SACCADES,
        "saccade_arrows": GLOBAL_SHOW_SACCADE_ARROWS,
        "heatmap": GLOBAL_SHOW_HEATMAP,
        "raw_gaze": GLOBAL_SHOW_RAW_GAZE,
        "stimulus_image": GLOBAL_SHOW_STIMULUS_IMAGE,
        "full_monitor": GLOBAL_FIT_TO_MONITOR,
        "autoplay": GLOBAL_ANIM_AUTOPLAY,
        "grow_fixations": GLOBAL_ANIM_GROW_FIXATIONS,
        "fade_fixations": GLOBAL_ANIM_FADE_FIXATIONS,
    }
)

# Every viz-setting param, in every encoding — the settings half of a link.
SHARE_PARAMS: Mapping[str, str] = MappingProxyType(
    {
        **SHARE_TOGGLE_PARAMS,
        **SHARE_VALUE_PARAMS,
        "word_hover_fields_json": GLOBAL_WORD_HOVER_FIELDS,
        "fixation_hover_fields_json": GLOBAL_FIXATION_HOVER_FIELDS,
        **SHARE_INT_PARAMS,
        **SHARE_FLOAT_PARAMS,
        **SHARE_INT_RANGE_PARAMS,
        **SHARE_FLOAT_RANGE_PARAMS,
    }
)

# Params `_apply_url_preset` / `_apply_url_trial_selection` accept but that are
# not viz settings (the data source + which trial to land on).
URL_SELECTION_PARAMS = frozenset(
    {
        PARAM_SOURCE,
        PARAM_PARTICIPANT,
        PARAM_TRIAL,
        PARAM_TRIAL_ID,
        PARAM_TAB,
        PARAM_ONESTOP_VARIANT,
        PARAM_ONESTOP_REGIME,
        PARAM_ONESTOP_PARTS,
        PARAM_CORPUS,
        PARAM_DATASET,
        PARAM_DATASET_DIGEST,
        PARAM_DATASET_ID,
        COMPARE_PARAM,
        COMPARE_SOURCE_PARAM,
        COMPARE_CORPUS_PARAM,
        COMPARE_DATASET_PARAM,
        COMPARE_DATASET_ID_PARAM,
        COMPARE_DATASET_DIGEST_PARAM,
        COMPARE_SCREEN_PARAM,
        PARAM_MATCH,
        PARAM_MATCH_VIEW,
    }
)

# The recording setup, and (below) the per-scanpath compare styles. Both
# groups ride the link only when they differ from what the
# recipient's own session would resolve for the same source and trial (so a link
# does not stamp the demo's 2560x1440 onto itself, and does not override a
# corpus' declared monitor with a copy of that same monitor), and the compare
# styles only alongside a `compare=` — they restore nothing without one.
SETUP_PARAMS: Mapping[str, str] = MappingProxyType(
    {
        "canvas_width": GLOBAL_CANVAS_WIDTH,
        "canvas_height": GLOBAL_CANVAS_HEIGHT,
        "base_font_size": GLOBAL_BASE_FONT_SIZE,
        "monitor_width_mm": GLOBAL_MONITOR_WIDTH_MM,
        "viewing_distance_mm": GLOBAL_VIEWING_DISTANCE_MM,
        "display_dpi": GLOBAL_DISPLAY_DPI,
        "stimulus_font_pt": GLOBAL_STIMULUS_FONT_PT,
        "use_stimulus_font_pt": GLOBAL_USE_STIMULUS_FONT_PT,
    }
)
#: B's filters travel on the terms of B's styles: only beside a
#: `compare=`, and only when they differ from a fresh session's.
COMPARE_B_FILTER_PARAMS: Mapping[str, str] = MappingProxyType(
    {
        "cmp_b_saccade_classes": CMP_B_SACCADE_CLASSES,
        "cmp_b_fixclass_short_mode": CMP_B_FIXCLASS_SHORT_MODE,
        "cmp_b_fixclass_short_threshold_ms": CMP_B_FIXCLASS_SHORT_THRESHOLD_MS,
        "cmp_b_fixclass_long_mode": CMP_B_FIXCLASS_LONG_MODE,
        "cmp_b_fixclass_long_threshold_ms": CMP_B_FIXCLASS_LONG_THRESHOLD_MS,
        "cmp_b_fixclass_oob_mode": CMP_B_FIXCLASS_OOB_MODE,
        "cmp_b_fixclass_blink_mode": CMP_B_FIXCLASS_BLINK_MODE,
    }
)
#: Export → Current figure's print size. On the link only while a
#: width is set: without one the PNG is drawn at the screen size, the default.
EXPORT_PARAMS: Mapping[str, str] = MappingProxyType(
    {
        "export_width": EXPORT_FIGURE_WIDTH,
        "export_width_unit": EXPORT_FIGURE_WIDTH_UNIT,
        "export_dpi": EXPORT_FIGURE_DPI,
    }
)
COMPARE_STYLE_PARAMS: Mapping[str, str] = MappingProxyType(
    {
        **_compare_style_params(
            "fix_color",
            "saccade_color",
            "saccade_style",
            "saccade_width",
            "marker_size_range",
            "hollow",
            "opacity",
            "label_pattern",
            "box_color",
            "box_fill_color",
            "box_line_opacity",
            "box_fill_opacity",
            "raw_gaze_color",
            "heatmap_colorscale",
        ),
        **COMPARE_B_FILTER_PARAMS,
    }
)

# Session keys `app.main`'s `?source=` dispatch writes when a link names a data
# source. Separate from `URL_SEEDED_STATE_KEYS` because they are seeded there,
# after `_apply_url_preset` has returned the token — see PARAM_CORPUS above.
URL_SOURCE_STATE_KEYS = frozenset({DATA_SOURCE_CHOICE, PUBLIC_DATASET_CHOICE})

# Params the reader accepts and the writer emits only *when there is something to
# say* — as opposed to `SHARE_QUERY_PARAMS`, which every fully-populated session
# emits. `setup_prov` is absent for a corpus that never declared a recording
# setup, and an absent badge is the honest outcome there: emitting
# "assumed,assumed,assumed" would manufacture a claim the sender never made.
# `corpus` is absent for every source that is not a public corpus, and for
# OneStop's regimes, which travel under tokens of their own. The recording
# setup and the compare styles are here because they are emitted only when they
# differ from the recipient's own defaults — see `SETUP_PARAMS` above.
# Each legend's placement as one param, ``legend_<kind>=SPOT[,ARRANGEMENT][,SIZE]``
# (`plots.parse_legend_spec`, the spelling `render --legend` takes), written only
# for a legend moved off Auto — so they are optional, below.
LEGEND_PARAMS: Mapping[str, str] = MappingProxyType(
    {f"legend_{kind}": kind for kind in LEGEND_KIND_NAMES}
)

URL_OPTIONAL_PARAMS = frozenset(
    {
        PARAM_PREPARE,
        PARAM_MATCH,
        PARAM_MATCH_VIEW,
        "word_hover_fields_json",
        "fixation_hover_fields_json",
        *LEGEND_PARAMS,
        SETUP_PROVENANCE_PARAM,
        COMPARE_PARAM,
        COMPARE_SOURCE_PARAM,
        COMPARE_CORPUS_PARAM,
        COMPARE_DATASET_PARAM,
        COMPARE_DATASET_ID_PARAM,
        COMPARE_DATASET_DIGEST_PARAM,
        COMPARE_SCREEN_PARAM,
        PARAM_CORPUS,
        PARAM_DATASET,
        PARAM_DATASET_DIGEST,
        PARAM_DATASET_ID,
        FIX_RANGE_PARAM,
        FIX_RANGE_ALL_TRIALS_PARAM,
        COMPARE_FIX_RANGE_PARAM,
        REPLAY_FIXATIONS_PARAM,
        *SETUP_PARAMS,
        *COMPARE_STYLE_PARAMS,
        *EXPORT_PARAMS,
    }
)

# Params the reader still accepts from older links, and the writer never
# emits. An older public-OneStop link (`source=onestop_public`) carried its
# variant, regime and parts; each regime is its own dataset with its own
# `?source=` token, holding every part from the public release, so a link has
# nothing to add — but `onestop_public` + `onestop_regime` must keep opening
# the regime it named.
URL_LEGACY_PARAMS = frozenset(
    {
        PARAM_ONESTOP_VARIANT,
        PARAM_ONESTOP_REGIME,
        PARAM_ONESTOP_PARTS,
        PARAM_SHOW_TITLE_CAPTION,
        *PARAM_LEGACY_COLORBAR,
    }
)

# The exact key set of `url_state._URL_PRESETS` — every param a deep link can
# carry that presets a widget.
URL_PRESET_PARAMS = frozenset(SHARE_PARAMS) | {PARAM_HIDE_FIXATION_NUMBERS}

# The exact param set `_build_share_query` emits for a fully-populated session
# on a shareable source. `trial` is absent on purpose: Share writes the
# canonical `trial_id` instead of a slider index.
SHARE_QUERY_PARAMS = (
    (frozenset(SHARE_PARAMS) | (URL_SELECTION_PARAMS - {PARAM_TRIAL}))
    - URL_OPTIONAL_PARAMS
    - URL_LEGACY_PARAMS
)

# Session keys `_URL_BOUNDED` clamps on the way in (a hand-crafted link with an
# out-of-range value would otherwise crash the widget on render).
URL_BOUNDED_STATE_KEYS = frozenset(
    {
        *DESIGN_INT_PARAMS.values(),
        *DESIGN_FLOAT_PARAMS.values(),
        GLOBAL_LINE_SPACING,
        GLOBAL_SACCADE_WIDTH,
        GLOBAL_SACCADE_OPACITY,
        GLOBAL_ORDER_FONT_SIZE,
        GLOBAL_ANIM_GRID_STEP_MS,
        GLOBAL_ANIM_MAX_FRAMES,
        GLOBAL_MARKER_SIZE_RANGE,
        GLOBAL_MARKER_DURATION_RANGE,
        GLOBAL_FIXATION_OPACITY,
        GLOBAL_FIXATION_SNAP_POSITION,
        GLOBAL_STIMULUS_IMAGE_OPACITY,
        GLOBAL_STIMULUS_IMAGE_OFFSET_X,
        GLOBAL_STIMULUS_IMAGE_OFFSET_Y,
        GLOBAL_STIMULUS_IMAGE_SCALE,
        GLOBAL_HEATMAP_SIGMA_PX,
        GLOBAL_PREPROC_SHORT_THRESHOLD_MS,
        GLOBAL_PREPROC_MERGE_DISTANCE_CHARS,
        GLOBAL_COORDINATE_GRID_SPACING,
        GLOBAL_CROP_MARGIN_PX,
        GLOBAL_RAW_GAZE_MARKER_SIZE,
        GLOBAL_RAW_GAZE_OPACITY,
        GLOBAL_WORD_BOX_LINE_OPACITY,
        GLOBAL_WORD_BOX_FILL_OPACITY,
        GLOBAL_FIXATION_COLORBAR_TICKANGLE,
        GLOBAL_FIXATION_COLORBAR_TICKFONT_SIZE,
        GLOBAL_HEATMAP_COLORBAR_TICKANGLE,
        GLOBAL_HEATMAP_COLORBAR_TICKFONT_SIZE,
        GLOBAL_FIXCLASS_SHORT_THRESHOLD_MS,
        GLOBAL_FIXCLASS_LONG_THRESHOLD_MS,
        CMP_B_FIXCLASS_SHORT_THRESHOLD_MS,
        CMP_B_FIXCLASS_LONG_THRESHOLD_MS,
        # The recording setup's numeric keys.
        GLOBAL_CANVAS_WIDTH,
        GLOBAL_CANVAS_HEIGHT,
        GLOBAL_BASE_FONT_SIZE,
        GLOBAL_MONITOR_WIDTH_MM,
        GLOBAL_VIEWING_DISTANCE_MM,
        GLOBAL_DISPLAY_DPI,
        GLOBAL_STIMULUS_FONT_PT,
        # Export print size.
        EXPORT_FIGURE_WIDTH,
        EXPORT_FIGURE_DPI,
        *(
            template.format(idx=idx)
            for template in (
                CMP_SACCADE_WIDTH,
                CMP_MARKER_SIZE_RANGE,
                CMP_OPACITY,
                CMP_BOX_LINE_OPACITY,
                CMP_BOX_FILL_OPACITY,
            )
            for _side, idx in COMPARE_STYLE_SIDES
        ),
    }
)

# Session keys a deep link seeds beyond the viz settings: the trial picker, the
# public-OneStop source options, and `_deeplink_participant`, the one-shot
# capture the OneStop shard fast-path keys off.
URL_SEEDED_STATE_KEYS = frozenset(
    {
        SINGLE_SELECT_TRIAL_MODE,
        SINGLE_PARTICIPANT,
        SINGLE_SLIDER,
        SINGLE_ANIMATE,
        SINGLE_COMPARE_TOGGLE,
        COMPARE_SOURCE_STATE_KEY,
        # Not a widget key — a one-shot handoff the compare picker consumes once
        # its candidate labels exist. Pinned because a deep link writes it, so a
        # rename here silently breaks `?compare=`.
        PENDING_COMPARE_STATE_KEY,
        ONESTOP_VARIANT,
        ONESTOP_REGIME,
        ONESTOP_PARTS,
        DEEPLINK_PARTICIPANT,
        # The one-shot "leave these alone" handoff to the source snap.
        LINK_SETUP_STATE_KEY,
        # `?match=`, waiting for the Comparisons subtab to check it.
        MATCH_LINK_STATE_KEY,
    }
)

# ---------------------------------------------------------------------------
# 🔗 Share → Settings file (the settings file) and the Download setup file
# ---------------------------------------------------------------------------
# The JSON schema version stamped by both writers and understood by the reader.
# Bumping it in url_state without registering a migration (or without updating
# this constant) is the failure the contract test catches.
PLOT_CONFIG_SCHEMA_VERSION = 10

# `cmp{idx}_*` templates the config's `compare` list restores, per entry.
COMPARE_STATE_KEY_TEMPLATES = frozenset(
    {
        CMP_FIX_COLOR,
        CMP_SACCADE_COLOR,
        CMP_SACCADE_STYLE,
        CMP_SACCADE_WIDTH,
        CMP_MARKER_SIZE_RANGE,
        CMP_HOLLOW,
        CMP_OPACITY,
        CMP_LABEL_PATTERN,
        CMP_BOX_COLOR,
        CMP_BOX_FILL_COLOR,
        CMP_BOX_LINE_OPACITY,
        CMP_BOX_FILL_OPACITY,
        CMP_RAW_GAZE_COLOR,
        CMP_HEATMAP_COLORSCALE,
    }
)

# Every `global_*` session key `_restore_plot_config` writes from a complete,
# fully-valid saved config. Anything missing here that the reader writes (or
# vice versa) means the saved-config format moved.
PLOT_CONFIG_STATE_KEYS = frozenset(
    {
        # The `design` section.
        *DESIGN_TOGGLE_PARAMS.values(),
        *DESIGN_COLOR_PARAMS.values(),
        *DESIGN_INT_PARAMS.values(),
        *DESIGN_FLOAT_PARAMS.values(),
        # Figure → Legends.
        *LEGEND_STATE_KEYS,
        # layers
        GLOBAL_SHOW_WORDS,
        GLOBAL_SHOW_LABELS,
        GLOBAL_SHOW_STIMULUS,
        GLOBAL_SHOW_FIX,
        GLOBAL_SHOW_ORDER,
        GLOBAL_SHOW_SACCADES,
        GLOBAL_SHOW_SACCADE_ARROWS,
        GLOBAL_SHOW_HEATMAP,
        GLOBAL_SHOW_RAW_GAZE,
        GLOBAL_SHOW_STIMULUS_IMAGE,
        GLOBAL_FIT_TO_MONITOR,
        GLOBAL_SHOW_COORDINATE_GRID,
        GLOBAL_COORDINATE_GRID_AUTO,
        GLOBAL_COORDINATE_GRID_SPACING,
        GLOBAL_CROP_MARGIN_AUTO,
        GLOBAL_CROP_MARGIN_PX,
        GLOBAL_ANIM_AUTOPLAY,
        GLOBAL_ANIM_GROW_FIXATIONS,
        GLOBAL_ANIM_FADE_FIXATIONS,
        # coloring
        GLOBAL_PALETTE,
        GLOBAL_COLOR_BY,
        GLOBAL_HEATMAP_STYLE,
        GLOBAL_HEATMAP_SIGMA_PX,
        GLOBAL_HEATMAP_SIGMA_AUTO,
        GLOBAL_HEATMAP_NORM,
        GLOBAL_HEATMAP_METRIC,
        GLOBAL_SHOW_FIXATION_COLORBAR,
        GLOBAL_SHOW_HEATMAP_COLORBAR,
        GLOBAL_FIXATION_COLORSCALE,
        GLOBAL_HEATMAP_COLORSCALE,
        GLOBAL_FIXATION_COLOR_RANGE,
        GLOBAL_HEATMAP_COLOR_RANGE,
        GLOBAL_SACCADE_COLOR,
        GLOBAL_SACCADE_STYLE,
        GLOBAL_SACCADE_WIDTH,
        GLOBAL_SACCADE_OPACITY,
        GLOBAL_SACCADE_RENDER_MODE,
        GLOBAL_SACCADE_COLOR_MODE,
        GLOBAL_SACCADE_TYPE_LEGEND,
        GLOBAL_SHOW_COLOR_LEGEND,
        GLOBAL_SHOW_HIGHLIGHT_LEGEND,
        GLOBAL_SACCADE_CLASS_COLOR_FORWARD,
        GLOBAL_SACCADE_CLASS_COLOR_SKIP,
        GLOBAL_SACCADE_CLASS_COLOR_REFIXATION,
        GLOBAL_SACCADE_CLASS_COLOR_RETURN_SWEEP,
        GLOBAL_SACCADE_CLASS_COLOR_REGRESSION,
        GLOBAL_SACCADE_CLASSES,
        GLOBAL_FIXATION_SNAP_TO_LINE,
        GLOBAL_FIXATION_SNAP_POSITION,
        GLOBAL_ALIGN_ALGORITHM,
        GLOBAL_ALIGN_CONNECTORS,
        GLOBAL_ILLUSTRATION_LABEL,
        GLOBAL_ILLUSTRATION_TEXT,
        GLOBAL_PREPROC_ENABLED,
        GLOBAL_PREPROC_BLINK_ADJACENT,
        GLOBAL_PREPROC_SHORT_POLICY,
        GLOBAL_PREPROC_SHORT_THRESHOLD_MS,
        GLOBAL_PREPROC_MERGE_DISTANCE_CHARS,
        GLOBAL_FIXATION_SYMBOL,
        GLOBAL_FIXATION_COLOR,
        GLOBAL_HOLLOW_FIXATIONS,
        GLOBAL_FIXATION_OPACITY,
        GLOBAL_STIMULUS_IMAGE_OPACITY,
        GLOBAL_STIMULUS_IMAGE_OFFSET_X,
        GLOBAL_STIMULUS_IMAGE_OFFSET_Y,
        GLOBAL_STIMULUS_IMAGE_SCALE,
        GLOBAL_FIXATION_COLORBAR_ORIENTATION,
        GLOBAL_FIXATION_COLORBAR_TICKANGLE,
        GLOBAL_FIXATION_COLORBAR_TICKFONT_SIZE,
        GLOBAL_HEATMAP_COLORBAR_ORIENTATION,
        GLOBAL_HEATMAP_COLORBAR_TICKANGLE,
        GLOBAL_HEATMAP_COLORBAR_TICKFONT_SIZE,
        # sizing
        GLOBAL_MARKER_SIZE_RANGE,
        GLOBAL_MARKER_SIZE_SCALE,
        GLOBAL_MARKER_DURATION_RANGE,
        GLOBAL_DURATION_SIZE_LEGEND,
        GLOBAL_ORDER_FONT_SIZE,
        GLOBAL_ORDER_FONT_COLOR,
        GLOBAL_ORDER_LABEL_POSITION,
        GLOBAL_BASE_FONT_SIZE,
        # animation
        GLOBAL_ANIM_GRID_STEP_MS,
        GLOBAL_ANIM_MAX_FRAMES,
        # canvas_px + axes
        GLOBAL_CANVAS_WIDTH,
        GLOBAL_CANVAS_HEIGHT,
        GLOBAL_MONITOR_WIDTH_MM,
        GLOBAL_VIEWING_DISTANCE_MM,
        GLOBAL_DISPLAY_DPI,
        GLOBAL_STIMULUS_FONT_PT,
        GLOBAL_USE_STIMULUS_FONT_PT,
        GLOBAL_X_FIELD,
        GLOBAL_Y_FIELD,
        GLOBAL_REVERSE_X_AXIS,
        GLOBAL_REVERSE_Y_AXIS,
        # text
        GLOBAL_SCALE_TEXT_TO_BOXES,
        GLOBAL_LINE_SPACING,
        GLOBAL_FONT_FAMILY,
        GLOBAL_TEXT_COLOR,
        GLOBAL_REDACT_TEXT,
        GLOBAL_WORD_HOVER_FIELDS,
        GLOBAL_FIXATION_HOVER_FIELDS,
        # highlighting
        GLOBAL_CRITICAL_SPAN_STYLE,
        GLOBAL_HIGHLIGHT_COLUMN,
        GLOBAL_HIGHLIGHT_TEXT_COLOR,
        GLOBAL_BG_CHOICE,
        GLOBAL_BG_CUSTOM,
        GLOBAL_SPAN_BORDER_COLOR,
        GLOBAL_FIXCLASS_SHORT_MODE,
        GLOBAL_FIXCLASS_SHORT_THRESHOLD_MS,
        GLOBAL_FIXCLASS_SHORT_SYMBOL,
        GLOBAL_FIXCLASS_SHORT_COLOR,
        GLOBAL_FIXCLASS_LONG_MODE,
        GLOBAL_FIXCLASS_LONG_THRESHOLD_MS,
        GLOBAL_FIXCLASS_LONG_SYMBOL,
        GLOBAL_FIXCLASS_LONG_COLOR,
        GLOBAL_FIXCLASS_OOB_MODE,
        GLOBAL_FIXCLASS_OOB_SYMBOL,
        GLOBAL_FIXCLASS_OOB_COLOR,
        # The fourth category, blink.
        GLOBAL_FIXCLASS_BLINK_MODE,
        GLOBAL_FIXCLASS_BLINK_SYMBOL,
        GLOBAL_FIXCLASS_BLINK_COLOR,
        # compare_view — a `global_*` key, unlike the view's other two.
        GLOBAL_SHOW_COMPARE_LEGEND,
        # labels
        GLOBAL_SHOW_TITLE,
        GLOBAL_SHOW_CAPTION,
        GLOBAL_TITLE_PATTERN,
        GLOBAL_CAPTION_PATTERN,
        # raw_gaze
        GLOBAL_RAW_GAZE_COLOR,
        GLOBAL_RAW_GAZE_MARKER_SIZE,
        GLOBAL_RAW_GAZE_OPACITY,
        # word_boxes
        GLOBAL_WORD_BOX_COLOR,
        GLOBAL_WORD_BOX_LINE_OPACITY,
        GLOBAL_WORD_BOX_FILL_COLOR,
        GLOBAL_WORD_BOX_FILL_OPACITY,
    }
)

# Non-`global_*` keys the same restore writes: the trial picker (`selection`)
# and the compare view's own settings.
PLOT_CONFIG_OTHER_STATE_KEYS = frozenset(
    {
        SINGLE_SELECT_TRIAL_MODE,
        SINGLE_FIX_RANGE,
        SINGLE_COMPARE_FIX_RANGE,
        "single_fix_range_user_set",
        "single_compare_fix_range_user_set",
        "single_fix_range_all_trials",
        SINGLE_TRIAL_ID,
        SINGLE_TRIAL_CHOSEN,
        # The compare view's own two settings, restored from the
        # config's `compare_view` section. They are not `global_*` keys (compare
        # mode owns them, not the rail), which is why they live here rather than
        # in `PLOT_CONFIG_STATE_KEYS`.
        SINGLE_COMPARE_LAYOUT,
        SINGLE_COMPARE_STIMULUS,
        # The replay speed, restored from the config's `animation`.
        SINGLE_PLAYBACK_SPEED,
        # B's filters, from the config's second `compare` entry.
        *COMPARE_B_FILTER_STATE_KEYS,
        # Schema 6 — the figure mode, and scanpath B by identity: its dataset,
        # its screen, and the one-shot request B's picker resolves (the same
        # handoff a `?compare=` link uses).
        SINGLE_ANIMATE,
        SINGLE_COMPARE_TOGGLE,
        COMPARE_SOURCE_STATE_KEY,
        PENDING_COMPARE_STATE_KEY,
        SINGLE_COMPARE_SCREEN_ID,
        # The config's `export` section.
        EXPORT_FIGURE_WIDTH,
        EXPORT_FIGURE_WIDTH_UNIT,
        EXPORT_FIGURE_DPI,
    }
)


def compare_state_keys(index: int) -> frozenset:
    """The `cmp{index}_*` session keys one `compare` config entry restores."""
    return frozenset(t.format(idx=index) for t in COMPARE_STATE_KEY_TEMPLATES)


#: Every setting a share link carries, as the session keys it writes. The reading
#: and the one-shot handoffs a link also seeds (`URL_SEEDED_STATE_KEYS`) are its
#: navigation, not settings.
LINK_STATE_KEYS = (
    frozenset(SHARE_PARAMS.values())
    | frozenset(SETUP_PARAMS.values())
    | frozenset(EXPORT_PARAMS.values())
    | frozenset(COMPARE_B_FILTER_PARAMS.values())
    | frozenset(COMPARE_STYLE_PARAMS.values())
    | LEGEND_STATE_KEYS
)

#: Every session key the 🔗 Share → Settings file restores.
SETTINGS_FILE_STATE_KEYS = (
    PLOT_CONFIG_STATE_KEYS
    | PLOT_CONFIG_OTHER_STATE_KEYS
    | compare_state_keys(0)
    | compare_state_keys(1)
)

#: Link settings a settings file leaves out, each with the reason. Any other link
#: setting must be in the file: `tests/test_saved_state_contract.py` fails on one
#: the file lacks, so a new link setting gets a file field or an entry here.
NOT_IN_SETTINGS_FILE: Mapping[str, str] = MappingProxyType(
    {
        SINGLE_SHOW_CHIPS: (
            "The trial summary is view chrome above the plot, not part of the "
            "figure the file restores; the recovery cache keeps it."
        ),
        "global_word_hover_measure": (
            "Superseded by global_word_hover_fields, which the file carries: the "
            "app draws word hover from that list, and an old link's single "
            "measure is folded into it when the session is seeded."
        ),
    }
)


#: Session keys that were renamed, each to the keys it now sets. A recovery
#: cache or saved design written before the rename still holds the old name.
LEGACY_SESSION_KEYS: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "global_show_title_caption": (GLOBAL_SHOW_TITLE, GLOBAL_SHOW_CAPTION),
        "global_show_colorbars": (
            GLOBAL_SHOW_FIXATION_COLORBAR,
            GLOBAL_SHOW_HEATMAP_COLORBAR,
        ),
        "global_colorbar_orientation": (
            GLOBAL_FIXATION_COLORBAR_ORIENTATION,
            GLOBAL_HEATMAP_COLORBAR_ORIENTATION,
        ),
        "global_colorbar_tickangle": (
            GLOBAL_FIXATION_COLORBAR_TICKANGLE,
            GLOBAL_HEATMAP_COLORBAR_TICKANGLE,
        ),
        "global_colorbar_tickfont_size": (
            GLOBAL_FIXATION_COLORBAR_TICKFONT_SIZE,
            GLOBAL_HEATMAP_COLORBAR_TICKFONT_SIZE,
        ),
        # "Snap above words", now Snap to line.
        "global_fixation_snap_to_word": (GLOBAL_FIXATION_SNAP_TO_LINE,),
    }
)


def rename_legacy_keys(values: Mapping) -> dict:
    """``values`` (a recovery-cache session or a saved design) with each renamed
    key moved to what it now sets; a new key already there wins. Returns a
    copy."""
    out = dict(values)
    for old, new_keys in LEGACY_SESSION_KEYS.items():
        if old in out:
            value = out.pop(old)
            for new in new_keys:
                out.setdefault(new, value)
    return out


def keep_legacy_marker_scale(values: Mapping) -> dict:
    """``values`` with the relative marker scale stamped in when it predates it.

    Old work keeps its old look. A design or a recovery-cache session saved
    before the fixed duration scale existed holds plot settings but no
    ``GLOBAL_MARKER_SIZE_SCALE``; left alone it would re-render on the new
    default. Anything saved since carries the key (it is seeded with the rest),
    so its absence beside other ``global_*`` keys marks the old kind. A mapping
    with no plot settings at all is returned unchanged. Returns a copy.
    """
    from .constants import LEGACY_MARKER_SIZE_SCALE

    out = dict(values)
    if GLOBAL_MARKER_SIZE_SCALE not in out and any(
        str(key).startswith("global_") for key in out
    ):
        out[GLOBAL_MARKER_SIZE_SCALE] = LEGACY_MARKER_SIZE_SCALE
    return out
