"""Session-state keys that carry an **external contract** — a wire format.

These strings are not local variable names. Each one appears in at least one of
three places that outlive the running process:

* the **deep link / Share URL** (``settings_kinds.LINK_PARAMS`` on the read side,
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

Scalar link fields and their encodings come from ``settings_kinds``. The released
field fixture pins which editor control each parameter restores.
Changing the *meaning* or encoding of an existing key is the same kind of break
as renaming it — take a new key instead.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ..figures.settings_kinds import WireType, released_fields
from .link_names import RENAMED_PARAMS, state_key, with_current_columns

# ---------------------------------------------------------------------------
# Visualization settings — the `global_*` keys the plot rail's widgets own.
# Every one of these round-trips through BOTH the share link and the saved
# config.
# ---------------------------------------------------------------------------
GLOBAL_SHOW_FIXATIONS = "global_show_fixations"
# Snap to line and where on the line.
GLOBAL_FIXATION_SNAP_TO_LINE = "global_fixation_snap_to_line"
# How small a growing fixation starts, and how faint a faded one is.
GLOBAL_GROW_START = "global_grow_start"
GLOBAL_FADE_OPACITY = "global_fade_opacity"
# Raw gaze's own style.
GLOBAL_RAW_GAZE_COLOR_MODE = "global_raw_gaze_color_mode"
GLOBAL_RAW_GAZE_COLOR = "global_raw_gaze_color"
GLOBAL_RAW_GAZE_MARKER_SIZE = "global_raw_gaze_marker_size"
GLOBAL_RAW_GAZE_OPACITY = "global_raw_gaze_opacity"
GLOBAL_SHOW_RAW_GAZE_LEGEND = "global_show_raw_gaze_legend"
# Each colour scale's bar — the fixations', the heatmap's and the raw gaze's —
# has its own switch and style.
GLOBAL_SHOW_FIXATION_COLORBAR = "global_show_fixation_colorbar"
GLOBAL_SHOW_HEATMAP_COLORBAR = "global_show_heatmap_colorbar"
GLOBAL_SHOW_RAW_GAZE_COLORBAR = "global_show_raw_gaze_colorbar"
GLOBAL_PREPROC_MERGE_DISTANCE_CHARS = "global_preproc_merge_distance_chars"
GLOBAL_FIXATION_INDEX_FONT_COLOR = "global_fixation_index_font_color"
GLOBAL_WORD_HOVER_MEASURE = "global_word_hover_measure"
#: The tags the *Tagged* fixation rule and *Tagged words* mark; none is any tag.
FIXATION_FLAG_TAGS = "global_fixclass_tagged_tags"
HIGHLIGHT_TAGS = "global_highlight_tags"
GLOBAL_WORD_HOVER_FIELDS = "global_word_hover_fields"
GLOBAL_FIXATION_HOVER_FIELDS = "global_fixation_hover_fields"
GLOBAL_FIXATION_INDEX_FONT_SIZE = "global_fixation_index_font_size"
# Where the fixation index sits on its marker: above, inside or below.
GLOBAL_FIXATION_INDEX_POSITION = "global_fixation_index_position"
# The saccade lines' and arrows' opacity.
GLOBAL_SACCADE_OPACITY = "global_saccade_opacity"
GLOBAL_FIXATION_OPACITY = "global_fixation_opacity"
# The fixed duration scale: curve (or "relative"), its ms bounds, and its key.
GLOBAL_MARKER_SIZE_SCALE = "global_marker_size_scale"
# Figure → Legends: where each legend sits. One key per legend and
# part, ``global_legend_<kind>_{position,arrangement,size}``, for the kinds in
# `figure_style.LEGEND_KINDS` (spelled out here, as everything in this file is).
LEGEND_KIND_NAMES = ("compare", "saccades", "colors", "size_key", "highlight")
LEGEND_STATE_KEYS = frozenset(
    f"global_legend_{kind}_{part}"
    for kind in LEGEND_KIND_NAMES
    for part in ("position", "arrangement", "size")
)
# Title/caption on the figure.
GLOBAL_SHOW_TITLE = "global_show_title"
GLOBAL_SHOW_CAPTION = "global_show_caption"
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
GLOBAL_RAW_GAZE_COLORBAR_ORIENTATION = "global_raw_gaze_colorbar_orientation"
GLOBAL_RAW_GAZE_COLORBAR_TICKANGLE = "global_raw_gaze_colorbar_tickangle"
GLOBAL_RAW_GAZE_COLORBAR_TICKFONT_SIZE = "global_raw_gaze_colorbar_tickfont_size"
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
GLOBAL_RAW_GAZE_COLORBAR_THICKNESS = "global_raw_gaze_colorbar_thickness"
GLOBAL_RAW_GAZE_COLORBAR_LENGTH_AUTO = "global_raw_gaze_colorbar_length_auto"
GLOBAL_RAW_GAZE_COLORBAR_LENGTH = "global_raw_gaze_colorbar_length"
DESIGN_TOGGLE_PARAMS: Mapping[str, str] = MappingProxyType(
    {
        "heatmap_opacity_auto": GLOBAL_HEATMAP_OPACITY_AUTO,
        "show_plot_frame": GLOBAL_SHOW_PLOT_FRAME,
        "show_credit": GLOBAL_SHOW_CREDIT,
        "fixation_colorbar_length_auto": GLOBAL_FIXATION_COLORBAR_LENGTH_AUTO,
        "heatmap_colorbar_length_auto": GLOBAL_HEATMAP_COLORBAR_LENGTH_AUTO,
        "raw_gaze_colorbar_length_auto": GLOBAL_RAW_GAZE_COLORBAR_LENGTH_AUTO,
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
        "raw_gaze_colorbar_thickness": GLOBAL_RAW_GAZE_COLORBAR_THICKNESS,
    }
)
DESIGN_FLOAT_PARAMS: Mapping[str, str] = MappingProxyType(
    {
        "heatmap_opacity": GLOBAL_HEATMAP_OPACITY,
        "saccade_arrow_size": GLOBAL_SACCADE_ARROW_SIZE,
        "fixation_outline_width": GLOBAL_FIXATION_OUTLINE_WIDTH,
        "anim_grow_start": GLOBAL_GROW_START,
        "anim_fade_opacity": GLOBAL_FADE_OPACITY,
        "fixation_colorbar_length": GLOBAL_FIXATION_COLORBAR_LENGTH,
        "heatmap_colorbar_length": GLOBAL_HEATMAP_COLORBAR_LENGTH,
        "raw_gaze_colorbar_length": GLOBAL_RAW_GAZE_COLORBAR_LENGTH,
    }
)

# --- The recording setup ----------------------------------------------------

# --- Export → Current figure's print size -----------------------------------
# Not `global_*`: the size a file is written at is not part of a design. On the
# link and in the settings file, but only while a width is set.
EXPORT_FIGURE_WIDTH = "export_figure_width"
EXPORT_FIGURE_WIDTH_UNIT = "export_figure_width_unit"
EXPORT_FIGURE_DPI = "export_figure_dpi"

# --- Trial-picker keys a link / config seeds (trial_picker.select_trial owns them) --
# `_SELECTION_PREFIXES` in url_state is ("single",); these are that prefix's
# widget keys, seeded before the picker renders.
SINGLE_SELECT_TRIAL_MODE = "single_select_trial_mode"
#: The picked reading — ``readings.reading_key(participant, trial)``.
SINGLE_TRIAL_ID = "single_trial_id"
#: One-shot: the trial a link or settings file chose, so the per-dataset
#: trial memory never takes it for one carried over (`trial_picker.select_trial`).
SINGLE_TRIAL_CHOSEN = "_single_trial_chosen"
SINGLE_PARTICIPANT = "single_participant"
SINGLE_SLIDER = "single_slider"
SINGLE_ANIMATE = "single_animate"
#: Show the chips above the plot (default on). Hiding keeps the field
#: selection (`trial_chip_fields`), so showing them again restores the row.
SINGLE_SHOW_CHIPS = "single_show_chips"
#: The data panel beside the plot: "Off", or the table it shows ("Fixations",
#: "AOIs"). View chrome, like the chips; on the link as ``data_panel=``.
SINGLE_DATA_PANEL = "single_data_panel"
#: The fields the trial summary above the plot shows, in order: the ✏️
#: menu's *Shown* list (`trial_filters_ui.render_trial_chip_picker`).
TRIAL_SUMMARY_FIELDS = "trial_chip_fields"
#: The fields the open dataset starts with, to tell a chosen list from it.
TRIAL_SUMMARY_SEEDED = "_trial_summary_seeded"
#: Panels per row in the Comparisons grid, and the link param that sets it.
MULTI_N_COLS = "multi_n_cols"
MATCH_COLUMNS_PARAM = "match_columns"
#: Whether the Comparisons grid opens with the selected trial's own panel, and
#: the link param that sets it.
MULTI_SHOW_SELECTED = "multi_show_selected"
MATCH_SELECTED_PARAM = "match_selected"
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
#: The fixations and the words picked in the figure or the data panel, by name
#: (`selection`). An option's name → its key.
SINGLE_SELECTED_FIXATIONS = "single_selected_fixations"
SINGLE_SELECTED_WORDS = "single_selected_words"
SELECTION_STATE_KEYS: Mapping[str, str] = MappingProxyType(
    {
        "selected_fixations": SINGLE_SELECTED_FIXATIONS,
        "selected_words": SINGLE_SELECTED_WORDS,
    }
)
#: Whether exports, the share link, the code and the settings file carry the
#: picked items (Export's and Share's *Include the selection*; on when unset).
EXPORT_SELECTION = "export_selection"
#: The reading the picked items belong to; another one clears them, and with
#: none recorded the next reading drawn keeps them.
SELECTION_READING = "_data_panel_scope"
#: Turned on by a `?compare=` deep link, exactly as `?tab=animation` turns on
#: `single_animate`.
SINGLE_COMPARE_TOGGLE = "single_compare_toggle"
#: How the two scanpaths are arranged — "Overlay" / "Side by side" / "Stacked".
#: On the wire, or a shared comparison would always reopen as Overlay.
SINGLE_COMPARE_LAYOUT = "single_compare_layout"
#: Which reading supplies an overlay's word boxes + text — "Both" / "A" / "B".
#: Two datasets' AOIs coincide only when the text is identical.
SINGLE_COMPARE_STIMULUS = "single_compare_stimulus"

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

# --- Scanpath B's own filters in Compare ------------------------------------
# A's filters are the rail's ordinary ones (`global_fixclass_*`,
# `global_saccade_types`, `single_fix_range`), which is what makes a filter set
# on one trial still apply once a second is brought in. B, C and D have keys of
# their own (`cmp1_*` here, C's and D's from `compare_filter_state_keys`); there
# is no `cmp0_*` copy, which would hand A a second, competing filter. Their
# Highlight marker and colour are A's: what each chooses is *which* fixations,
# not how a flag is drawn.
CMP_B_FIXCLASS_SHORT_MODE = "cmp1_fixclass_short_mode"
CMP_B_FIXCLASS_SHORT_THRESHOLD_MS = "cmp1_fixclass_short_threshold_ms"
CMP_B_FIXCLASS_LONG_MODE = "cmp1_fixclass_long_mode"
CMP_B_FIXCLASS_LONG_THRESHOLD_MS = "cmp1_fixclass_long_threshold_ms"
CMP_B_FIXCLASS_OOB_MODE = "cmp1_fixclass_oob_mode"
CMP_B_FIXCLASS_BLINK_MODE = "cmp1_fixclass_blink_mode"
CMP_B_FIXCLASS_FLAGGED_MODE = "cmp1_fixclass_flagged_mode"
CMP_B_FIXCLASS_TAGGED_MODE = "cmp1_fixclass_tagged_mode"
CMP_B_SACCADE_TYPES = "cmp1_saccade_types"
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
        CMP_B_FIXCLASS_FLAGGED_MODE,
        CMP_B_FIXCLASS_TAGGED_MODE,
        CMP_B_SACCADE_TYPES,
    }
)

#: The link's spelling of the same styles: ``cmp_a_<field>`` for the
#: first scanpath (``cmp0_*``), ``cmp_b_<field>`` for the second (``cmp1_*``),
#: and ``cmp_c_`` / ``cmp_d_`` for C and D (``cmp2_*`` / ``cmp3_*``),
#: ``<field>`` being the saved config's own name for it. The letters rather than
#: the index because that is what every other surface calls the scanpaths —
#: ``style_a`` / ``style_b``, ``--label-a`` / ``--label-b``, ``cmp_stimulus=A|B``.
COMPARE_STYLE_SIDES = (("a", 0), ("b", 1), ("c", 2), ("d", 3))


def compare_style_params(*fields: str) -> dict[str, str]:
    """``{"cmp_a_<field>": "cmp0_<field>", …, "cmp_d_<field>": "cmp3_<field>"}``."""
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
# deep link.
# ---------------------------------------------------------------------------
PARAM_SOURCE = "source"
PARAM_PARTICIPANT = "participant"
PARAM_TRIAL_ID = "trial_id"
PARAM_TAB = "tab"
# The Essentials / Full interface mode (`ui_mode.resolve_mode`). A viewer's own
# preference, so it is read from a link but never written by Share.
PARAM_UI = "ui"
PARAM_PREPARE = "prepare"
# Which version of the default settings a Share link leaves out
# (`link_defaults`).
PARAM_LINK_DEFAULTS = "defaults"
# Opens the Comparisons subtab on this *Match field*: a column as the dataset
# names it, or `same_text` / `same_participant`
# (`comparisons_tab.match_from_link`). Where to look, not a figure setting, so
# the settings file leaves it out.
PARAM_MATCH = "match"
# Beside `match=`: the Comparisons subtab's *View*, `grid` or `overlay`.
PARAM_MATCH_VIEW = "match_view"

# Every public corpus on the deep link.
#
# `?source=corpus` says the data source is one entry of
# `dataset_registry.public_dataset_registry()` — the public corpora, a catalogue that varies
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

# Corpus bookmarks store the section, summary unit, measure key, spread, how
# much of the ranking to show and the text characteristic.
# `corpus_navigation` reads and writes them together when the visible
# destination or its nested profile changes. The session measure holds its key.
CORPUS_SUBTAB = "corpus_subtab"
CORPUS_GROUP_BY = "corpus_group_by"
CORPUS_MEASURE = "corpus_measure"
CORPUS_SPREAD = "corpus_spread"
#: How many texts or participants a summary draws: ``List`` (a page of the
#: ranked list) or ``All`` (every one, side by side).
CORPUS_SHOW = "corpus_show"
#: The characteristic Texts → Text characteristics charts, by its key
#: (`dataset_overview.text_characteristics`).
CORPUS_CHARACTERISTIC = "corpus_characteristic"
URL_BOUND_WIDGET_KEYS = frozenset(
    {
        CORPUS_SUBTAB,
        CORPUS_GROUP_BY,
        CORPUS_MEASURE,
        CORPUS_SPREAD,
        CORPUS_SHOW,
        CORPUS_CHARACTERISTIC,
    }
)


class CorpusSection(StrEnum):
    """The Corpus Analysis sections, by the names ``corpus_subtab`` carries.

    Links, recipes and the guides' steps hold these strings, so a value never
    changes.
    """

    OVERVIEW = "Overview"
    TEXT_CHARACTERISTICS = "Text characteristics"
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
# `url_state.apply_url_preset` seeds.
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
#: Scanpaths C and D (`COMPARE_EXTRA_SLOTS`): ``compare2`` / ``compare3`` name
#: each reading as `compare` names B's, ``cmp2_screen`` / ``cmp3_screen`` its
#: screen and ``cmp2_source`` / ``cmp3_source`` its built-in corpus, as
#: `cmp_screen` and `cmp_source` do B's. A slot with neither is A's dataset.
COMPARE_EXTRA_PARAMS: Mapping[int, Mapping[str, str]] = MappingProxyType(
    {
        slot: MappingProxyType(
            {
                "trial": f"compare{slot}",
                "screen": f"cmp{slot}_screen",
                "source": f"cmp{slot}_source",
            }
        )
        for slot in (2, 3)
    }
)
#: The compare layout and the overlay's stimulus source. Closed
#: vocabularies, so a bad value raises and the reader's "Ignored bad URL param"
#: warning fires rather than the widget wedging on an option it has never heard of.
COMPARE_LAYOUT_PARAM = "cmp_layout"
COMPARE_STIMULUS_PARAM = "cmp_stimulus"
#: Widget key holding the picked comparison dataset (`tabs`/`data_source`).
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
#: The **Eye** filter: every eye (``Both``), or ``L`` / ``R`` of a recording
#: that names each fixation's eye. On the wire as ``eye``.
SINGLE_EYE = "single_eye"
#: *Keep this range across trials*: the fixation window applies to every
#: trial, clamped to each one's length.
SINGLE_FIX_RANGE_ALL_TRIALS = "single_fix_range_all_trials"
#: …on the wire, as "1" and only while it is on (off is the default).
FIX_RANGE_ALL_TRIALS_PARAM = "fix_range_all_trials"
#: Whether a linked replay draws fixations. Share writes ``replay_fixations=0``
#: beside ``show_fixations=0`` when the link opens a replay with the fixations
#: hidden. A link that opens a replay with ``show_fixations=0`` and no
#: ``replay_fixations`` opens it with them shown; ``show_fixations`` then sets
#: the static figure's.
REPLAY_FIXATIONS_PARAM = "replay_fixations"
#: Set while a replay shows fixations only because its static figure has both
#: gaze layers off; leaving the replay switches them off again, unless the
#: user edited the layers meanwhile. A shared link spells it
#: ``show_fixations=0&replay_fixations=1``, a settings file
#: ``replay_only_fixations``.
AUTO_REPLAY_FIXATIONS = "_auto_replay_fixations"
#: Where an arriving `compare=` selection waits until the candidate list exists.
#: The picker's own key holds a *label* built at render time, so a link can't
#: seed it directly — the same problem `PENDING_TRIAL_KEY` solves for A.
PENDING_COMPARE_STATE_KEY = "_pending_compare"
#: ``{part of a link: what the link said there}`` for the parts a link hands
#: over once per session (`url_state._link_handed_over`).
LINK_HANDED_OVER_STATE_KEY = "_link_handed_over"
#: A link's ``match=``, read once: ``{"value": …}`` until the Comparisons subtab
#: checks it against the dataset's *Match* options, which marks it ``done`` (and
#: ``rejected`` when it names none of them).
MATCH_LINK_STATE_KEY = "_match_link"
#: How Share → Link spells the *Match field* the Comparisons subtab last showed.
#: Set while that subtab is drawn and dropped when another one (Share aside)
#: opens, so a link carries ``match=`` only when shared from Comparisons.
MATCH_SHARE_STATE_KEY = "_match_share"
#: B's own screen navigator, seeded by `cmp_screen=` and by the ``screen_id``
#: of a settings file's first ``selection.compared`` reading.
SINGLE_COMPARE_SCREEN_ID = "single_compare_screen_id"
#: Scanpath A's screen of a multipart trial (`tabs._render_screen_navigator`).
SINGLE_SCREEN_ID = "single_screen_id"
#: True while the app shows a sample data answer screen on its original image,
#: False once the reader changed that themselves (`ui.original_screen`).
ORIGINAL_SCREEN_SHOWN = "_original_screen_shown"
#: How many scanpaths Compare draws after B (0 to 2): C, then D.
COMPARE_EXTRA_COUNT = "single_compare_extra_count"
#: Compare's slots after B, numbered as the ``cmp{idx}_*`` styles are: 2 is C,
#: 3 is D.
COMPARE_EXTRA_SLOTS = (2, 3)


def compare_extra_key(slot: int, part: str) -> str:
    """Scanpath ``slot``'s (C's or D's) own ``part``: its ``dataset`` (a
    *Compare with* name), its ``trial`` (``url_state.compare_value``) or its
    ``screen_id`` (its screen navigator's)."""
    return f"single_compare{slot}_{part}"


def compare_extra_filter_prefix(slot: int) -> str:
    """Scanpath ``slot``'s (C's or D's) trial-filter namespace, as ``cmp`` is
    B's (`trial_filters_ui.FILTER_PREFIXES`): ``cmp2`` or ``cmp3``. Its
    filter widgets are ``cmp2filter_*``; nothing of it is wire format."""
    return f"cmp{slot}"


#: Every session key Compare's slots after B keep: a link and a settings file
#: write them, so their names are wire format.
COMPARE_EXTRA_STATE_KEYS = frozenset(
    {
        COMPARE_EXTRA_COUNT,
        *(
            compare_extra_key(slot, part)
            for slot in COMPARE_EXTRA_SLOTS
            for part in ("dataset", "trial", "screen_id")
        ),
    }
)


def compare_filter_state_keys(slot: int) -> frozenset[str]:
    """Scanpath ``slot``'s own filter keys — B's (1), C's (2) or D's (3):
    each flag's mode and threshold, and its saccade types, the rail's
    ``global_fixclass_*`` / ``global_saccade_types`` for that scanpath."""
    return frozenset(
        key.replace("cmp1_", f"cmp{slot}_", 1) for key in COMPARE_B_FILTER_STATE_KEYS
    )


#: C's and D's own filters, as `COMPARE_B_FILTER_STATE_KEYS` holds B's.
COMPARE_EXTRA_FILTER_STATE_KEYS = frozenset(
    key for slot in COMPARE_EXTRA_SLOTS for key in compare_filter_state_keys(slot)
)
#: C's and D's fixation-index windows, as `SINGLE_COMPARE_FIX_RANGE` is B's,
#: each with the ``_user_set`` flag its slider sets on a drag.
COMPARE_EXTRA_FIX_RANGES: Mapping[int, str] = MappingProxyType(
    {slot: compare_extra_key(slot, "fix_range") for slot in COMPARE_EXTRA_SLOTS}
)
#: …on the wire: ``fixation_index_range_c`` / ``fixation_index_range_d``, as
#: ``fixation_index_range_b`` is B's, beside the ``compare2`` / ``compare3``
#: naming the reading they index into.
COMPARE_EXTRA_FIX_RANGE_PARAMS: Mapping[int, str] = MappingProxyType(
    {2: "fixation_index_range_c", 3: "fixation_index_range_d"}
)


# ---------------------------------------------------------------------------
# Frozen groupings — `url_key -> session_state key`, one mapping per encoding.
# The GROUP a param sits in is part of the wire format too: it decides how the
# value is written into the URL and coerced back out ("1"/"0", str, int, float,
# "lo,hi"). Moving a param between groups changes the encoding, so the contract
# test pins the groups separately rather than one flat set.
# ---------------------------------------------------------------------------
# The app reads released names as editor keys. The codec derives the scalar
# fields from the figure registry and supplies the editor-only controls.
SHARE_TOGGLE_PARAMS = released_fields(WireType.TOGGLE)
SHARE_VALUE_PARAMS = released_fields(WireType.VALUE)
SHARE_INT_PARAMS = released_fields(WireType.INT)
SHARE_FLOAT_PARAMS = released_fields(WireType.FLOAT)
SHARE_INT_RANGE_PARAMS = released_fields(WireType.INT_RANGE)
SHARE_FLOAT_RANGE_PARAMS = released_fields(WireType.FLOAT_RANGE)


# Every viz-setting param, in every encoding — the settings half of a link.
SHARE_PARAMS: Mapping[str, str] = MappingProxyType(
    {
        **SHARE_TOGGLE_PARAMS,
        **SHARE_VALUE_PARAMS,
        "word_hover_fields_json": GLOBAL_WORD_HOVER_FIELDS,
        "fixation_hover_fields_json": GLOBAL_FIXATION_HOVER_FIELDS,
        "trial_summary_fields_json": TRIAL_SUMMARY_FIELDS,
        **SHARE_INT_PARAMS,
        **SHARE_FLOAT_PARAMS,
        **SHARE_INT_RANGE_PARAMS,
        **SHARE_FLOAT_RANGE_PARAMS,
    }
)

# Params `apply_url_preset` / `apply_url_trial_selection` accept but that are
# not viz settings (the data source + which trial to land on).
URL_SELECTION_PARAMS = frozenset(
    {
        PARAM_SOURCE,
        PARAM_PARTICIPANT,
        PARAM_TRIAL_ID,
        PARAM_TAB,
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
        *(
            param
            for params in COMPARE_EXTRA_PARAMS.values()
            for param in params.values()
        ),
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
        name: SHARE_PARAMS[name]
        for name in (
            "canvas_width",
            "canvas_height",
            "base_font_size",
            "monitor_width_mm",
            "viewing_distance_mm",
            "display_dpi",
            "stimulus_font_pt",
            "use_stimulus_font_pt",
        )
    }
)
COMPARE_B_FILTER_PARAMS: Mapping[str, str] = MappingProxyType(
    {
        name: key
        for name, key in SHARE_PARAMS.items()
        if key in COMPARE_B_FILTER_STATE_KEYS
    }
)
EXPORT_PARAMS: Mapping[str, str] = MappingProxyType(
    {name: key for name, key in SHARE_PARAMS.items() if key.startswith("export_")}
)
COMPARE_STYLE_PARAMS: Mapping[str, str] = MappingProxyType(
    {
        name: key
        for name, key in SHARE_PARAMS.items()
        if key.startswith(tuple(f"cmp{idx}_" for _side, idx in COMPARE_STYLE_SIDES))
    }
)
#: C's and D's styles on the link, by slot (`COMPARE_EXTRA_SLOTS`): each
#: travels only beside the ``compare2`` / ``compare3`` naming its reading.
COMPARE_EXTRA_STYLE_PARAMS: Mapping[int, frozenset[str]] = MappingProxyType(
    {
        slot: frozenset(
            name
            for name, key in COMPARE_STYLE_PARAMS.items()
            if key.startswith(f"cmp{slot}_")
        )
        for slot in COMPARE_EXTRA_SLOTS
    }
)

# Session keys `app.main`'s `?source=` dispatch writes when a link names a data
# source. Separate from `URL_SEEDED_STATE_KEYS` because they are seeded there,
# after `apply_url_preset` has returned the token — see PARAM_CORPUS above.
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
        PARAM_LINK_DEFAULTS,
        PARAM_MATCH,
        PARAM_MATCH_VIEW,
        "word_hover_fields_json",
        "fixation_hover_fields_json",
        "trial_summary_fields_json",
        # Beside a `match=` only (`url_state._build_share_query`).
        MATCH_COLUMNS_PARAM,
        MATCH_SELECTED_PARAM,
        *LEGEND_PARAMS,
        SETUP_PROVENANCE_PARAM,
        COMPARE_PARAM,
        COMPARE_SOURCE_PARAM,
        COMPARE_CORPUS_PARAM,
        COMPARE_DATASET_PARAM,
        COMPARE_DATASET_ID_PARAM,
        COMPARE_DATASET_DIGEST_PARAM,
        COMPARE_SCREEN_PARAM,
        *(
            param
            for params in COMPARE_EXTRA_PARAMS.values()
            for param in params.values()
        ),
        PARAM_CORPUS,
        PARAM_DATASET,
        PARAM_DATASET_DIGEST,
        PARAM_DATASET_ID,
        FIX_RANGE_PARAM,
        FIX_RANGE_ALL_TRIALS_PARAM,
        COMPARE_FIX_RANGE_PARAM,
        *COMPARE_EXTRA_FIX_RANGE_PARAMS.values(),
        REPLAY_FIXATIONS_PARAM,
        *SETUP_PARAMS,
        *COMPARE_STYLE_PARAMS,
        *EXPORT_PARAMS,
    }
)

# The exact key set of `settings_kinds.LINK_PARAMS` — every param a deep link can
# carry that presets a widget.
URL_PRESET_PARAMS = frozenset(SHARE_PARAMS)

# The exact param set `_build_share_query` emits for a fully-populated session
# on a shareable source.
SHARE_QUERY_PARAMS = (
    frozenset(SHARE_PARAMS) | URL_SELECTION_PARAMS
) - URL_OPTIONAL_PARAMS

# Session keys a deep link seeds beyond the viz settings: the trial picker and
# `_deeplink_participant`, the one-shot capture the OneStop shard fast-path
# keys off.
URL_SEEDED_STATE_KEYS = frozenset(
    {
        SINGLE_SELECT_TRIAL_MODE,
        SINGLE_PARTICIPANT,
        SINGLE_ANIMATE,
        SINGLE_COMPARE_TOGGLE,
        COMPARE_SOURCE_STATE_KEY,
        # Not a widget key — a one-shot handoff the compare picker consumes once
        # its candidate labels exist. Pinned because a deep link writes it, so a
        # rename here silently breaks `?compare=`.
        PENDING_COMPARE_STATE_KEY,
        # Which of the link's one-time parts this session has taken.
        LINK_HANDED_OVER_STATE_KEY,
        DEEPLINK_PARTICIPANT,
        # The one-shot "leave these alone" handoff to the source snap.
        LINK_SETUP_STATE_KEY,
        # `?match=`, waiting for the Comparisons subtab to check it.
        MATCH_LINK_STATE_KEY,
        # `?compare2=` / `?compare3=`: scanpaths C and D.
        *COMPARE_EXTRA_STATE_KEYS,
    }
)

# ---------------------------------------------------------------------------
# 🔗 Share → Settings file (the settings file) and the Download setup file
# ---------------------------------------------------------------------------
# The JSON schema version stamped by both writers and understood by the reader.
# Bumping it in url_state without registering a migration (or without updating
# this constant) is the failure the contract test catches.
PLOT_CONFIG_SCHEMA_VERSION = 13

# A released link's single hover measure migrates to the ordered field list.
# Files save that list; legend placement uses three editor controls per legend.
PLOT_CONFIG_STATE_KEYS = LEGEND_STATE_KEYS | frozenset(
    key
    for key in SHARE_PARAMS.values()
    if key.startswith("global_") and key != GLOBAL_WORD_HOVER_MEASURE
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
        *SELECTION_STATE_KEYS.values(),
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
        # B's filters, from the config's second `compare` entry, and C's and
        # D's from its third and fourth.
        *COMPARE_B_FILTER_STATE_KEYS,
        *COMPARE_EXTRA_FILTER_STATE_KEYS,
        # C's and D's windows, from the selection's `compared` readings.
        *COMPARE_EXTRA_FIX_RANGES.values(),
        *(f"{key}_user_set" for key in COMPARE_EXTRA_FIX_RANGES.values()),
        # Schema 6 — the figure mode, and scanpath B by identity: its dataset,
        # its screen, and the one-shot request B's picker resolves (the same
        # handoff a `?compare=` link uses).
        SINGLE_ANIMATE,
        SINGLE_COMPARE_TOGGLE,
        COMPARE_SOURCE_STATE_KEY,
        PENDING_COMPARE_STATE_KEY,
        SINGLE_COMPARE_SCREEN_ID,
        # Scanpaths C and D, from the selection's `compared` readings.
        *COMPARE_EXTRA_STATE_KEYS,
        # The config's `export` section.
        EXPORT_FIGURE_WIDTH,
        EXPORT_FIGURE_WIDTH_UNIT,
        EXPORT_FIGURE_DPI,
    }
)


def compare_state_keys(index: int) -> frozenset[Any]:
    """The `cmp{index}_*` session keys one `compare` config entry restores."""
    return frozenset(
        f"cmp{index}_{key.removeprefix('cmp0_')}"
        for key in COMPARE_STYLE_PARAMS.values()
        if key.startswith("cmp0_")
    )


#: The editor values in a link. Separate selection parameters identify the reading.
LINK_STATE_KEYS = frozenset(SHARE_PARAMS.values()) | LEGEND_STATE_KEYS

#: Every session key the 🔗 Share → Settings file restores.
SETTINGS_FILE_STATE_KEYS = (
    PLOT_CONFIG_STATE_KEYS
    | PLOT_CONFIG_OTHER_STATE_KEYS
    | compare_state_keys(0)
    | compare_state_keys(1)
    | compare_state_keys(2)
    | compare_state_keys(3)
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
        SINGLE_DATA_PANEL: (
            "The data panel beside the plot is view chrome, not part of the "
            "figure the file restores; the recovery cache keeps it."
        ),
        TRIAL_SUMMARY_FIELDS: (
            "The trial summary's fields name the dataset's own columns, and the "
            "summary is view chrome above the plot; the recovery cache keeps them."
        ),
        MULTI_N_COLS: (
            "The Comparisons grid's columns lay out the page, not the figure the "
            "file restores; the recovery cache keeps them."
        ),
        MULTI_SHOW_SELECTED: (
            "Whether the Comparisons grid includes the selected trial lays out "
            "the page, not the figure the file restores; the recovery cache "
            "keeps it."
        ),
        SINGLE_EYE: (
            "Which eye the data is read from is a choice about the data, like "
            "the trial filters, which the file does not hold either: a file "
            "styles any data. Links and the recovery cache keep it."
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
        # A reading's window keeps a key of its own (`single_…`) whatever its
        # option is called.
        **{
            state_key(old): (state_key(name),)
            for old, name in RENAMED_PARAMS.items()
            if state_key(name) in LINK_STATE_KEYS
            and state_key(name).startswith(("global_", "cmp"))
        },
        # Rail keys once spelled differently from their option's name.
        "global_anim_autoplay": ("global_autoplay",),
        "global_anim_grow_fixations": ("global_grow_fixations",),
        "global_anim_fade_fixations": ("global_fade_fixations",),
        "global_anim_grow_start": (GLOBAL_GROW_START,),
        "global_anim_fade_opacity": (GLOBAL_FADE_OPACITY,),
        "global_show_fix": (GLOBAL_SHOW_FIXATIONS,),
        "global_show_labels": ("global_show_text",),
        "global_crop_margin_px": ("global_crop_margin",),
        "global_align_algorithm": ("global_drift_correction",),
        "global_align_connectors": ("global_drift_connectors",),
        "global_show_compare_legend": ("global_show_legend",),
        "global_saccade_class_color_forward": ("global_saccade_color_forward",),
        "global_saccade_class_color_skip": ("global_saccade_color_skip",),
        "global_saccade_class_color_refixation": ("global_saccade_color_refixation",),
        "global_saccade_class_color_return_sweep": (
            "global_saccade_color_return_sweep",
        ),
        "global_saccade_class_color_regression": ("global_saccade_color_regression",),
    }
)


def rename_legacy_keys(values: Mapping[str, Any]) -> dict[str, Any]:
    """``values`` (a recovery-cache session or a saved design) with each renamed
    key moved to what it now sets, and each words column a setting names under
    its current name; a new key already there wins. Returns a copy."""
    out = with_current_columns(values)
    for old, new_keys in LEGACY_SESSION_KEYS.items():
        if old in out:
            value = out.pop(old)
            for new in new_keys:
                out.setdefault(new, value)
    return out


#: The plot settings the empty Scanpath view seeded, by key, with the value it
#: seeded (`tabs.render_scanpath_view_without_data`); the first run with a
#: dataset seeds those still unchanged afresh. Saved with the session, as the
#: settings are: a relaunch while still empty restores both.
EMPTY_VIEW_SEEDED_KEY = "_empty_view_seeded"
