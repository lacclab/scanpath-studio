"""Tab rendering functions for the Scanpath Studio app."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import html
import json
import logging
import os
import pickle
import re
import zlib
from collections.abc import (
    Callable,
    Hashable,
    Iterable,
    Mapping,
    Sequence,
)
from copy import deepcopy
from dataclasses import dataclass, replace
from dataclasses import fields as dataclass_fields
from functools import partial
from typing import (
    TYPE_CHECKING,
    Any,
    NamedTuple,
    assert_never,
    cast,
)

import numpy as np
import pandas as pd
import plotly.io as pio
import streamlit as st

from scanpath_studio.analysis import alignment
from scanpath_studio.analysis.illustration import (
    illustration_reasons,
    resolve_label_reasons,
)
from scanpath_studio.analysis.preprocessing import annotate_report, report_row
from scanpath_studio.dataio import metadata as _metadata_mod
from scanpath_studio.dataio.column_names import (
    ColumnNames,
    across_tables,
    active_all,
    active_figure_labels,
)
from scanpath_studio.dataio.column_names import active as active_column_names
from scanpath_studio.dataio.data import (
    TEXT_ID_COLUMNS,
    FrameKey,
    assign_derived,
    coerce_bool_or_na,
    declared_font_family,
    empty_fixations_frame,
    empty_words_frame,
    forget_frame_cache,
    frame_cache,
    frame_fingerprint,
    in_fixation_order,
    position_summary,
    synthesized_onset_mask,
    text_column,
    timestamps_synthesized,
    with_onset_provenance,
)
from scanpath_studio.dataio.data import (
    display_mask as _flag_mask,
)
from scanpath_studio.dataio.dataset_overview import (
    screen_catalog_status,
)
from scanpath_studio.dataio.experimental_setup import Provenance
from scanpath_studio.dataio.multipart import (
    SCREEN_ID,
    extract_part,
    screen_canvas_size,
    screen_rows,
)
from scanpath_studio.dataio.phrases import Phrase
from scanpath_studio.dataio.readings import (
    COMPARE_DATASET_SEP,
    SAME_PARTICIPANT_MARKER,
    SAME_TEXT_MARKER,
    TRIAL_ID_PART_SEPARATOR,
    align_compare_columns,
    align_compare_frames,
    comparison_frame,
    comparison_rows,
    compute_trial_stats,
    extract_trial,
    fixation_range,
    friendly_trial_label,
    qualified_participant,
    qualify_for_compare,
    reading_key,
    split_reading_key,
    trial_id_help,
    trial_id_layout,
    trial_id_shown,
)
from scanpath_studio.dataio.selection import included_selection
from scanpath_studio.dataio.trial_filters import (
    POOL_FILTER_SLOTS,
    TrialFilters,
    narrow_pool,
)
from scanpath_studio.figures import chart_axes, overlay, replay_frames
from scanpath_studio.figures.animation_export import (
    CHROME_INSTALL_HINT,
    EXPORT_FRAME_CAP,
    RENDER_S_PER_FRAME,
    RENDER_START_S,
    AnimationBudgetError,
    AnimationExportError,
    chrome_available,
    clip_frame_count,
    export_animation,
    mime_for,
)
from scanpath_studio.figures.code_snippet import (
    SNIPPET_STATE_KEY,
    UNPUBLISHED_SETTINGS,
)
from scanpath_studio.figures.compared_readings import (
    SHARED_EXTRAS,
    ComparedReading,
    ReadingFiles,
    shared_extras,
)
from scanpath_studio.figures.export import (
    DEFAULT_PRINT_DPI,
    HTML_SELF_CONTAINED_KEY,
    MAX_RASTER_PIXELS,
    annotate_figure,
    figure_text_style,
    html_plotlyjs,
    pattern_fields,
    print_scale,
    reading_label,
    render_pattern,
    render_static_figure_bytes,
    render_tiff,
)
from scanpath_studio.figures.export_status import (
    EXPORTER_VERSION,
    ExportStatus,
    export_signature,
)
from scanpath_studio.figures.figure_defaults import figure_options
from scanpath_studio.figures.figure_fields import (
    COLORBAR_DEFAULTS,
    STATIC_COMPARISON_LAYER_STYLES,
    accepted,
)
from scanpath_studio.figures.figure_fields import bounds as field_bounds
from scanpath_studio.figures.figure_fields import parse as parse_field
from scanpath_studio.figures.figure_mode import Mode
from scanpath_studio.figures.figure_style import (
    COMPARE_SIDE_LETTERS,
    DEFAULT_FIXATION_GAP_MS,
    DEFAULT_LINE_SPACING,
    DEFAULT_MARKER_SIZE_RANGE,
    DEFAULT_PALETTE,
    DEFAULT_SACCADE_WIDTH,
    DEFAULT_SNAP_POSITION,
    DEFAULT_SPOTLIGHT_SHADE,
    DEFAULT_SPOTLIGHT_SIZE,
    DEFAULT_TRAIL_LENGTH,
    FIXATION_GLYPH_SYMBOLS,
    PLAYBACK_SPEED_OPTIONS,
    PLOTLY_CONFIG,
    UNIFORM_COLOR_FIELD,
    compare_palette_color,
)
from scanpath_studio.figures.file_citation import (
    png_text_chunks,
    stamp_html,
    svg_metadata,
)
from scanpath_studio.figures.plots import (
    ARC_HEADROOM_META,
    COMPARE_FILTER_STYLE_KEYS,
    SPOTLIGHT_NAME,
    TEXT_STYLE_FIELDS,
    FigureSettings,
    add_illustration_label,
    animation_clip_frame_ms,
    animation_timeline_summary,
    apply_legend_layout,
    build_scanpath_replay,
    category_vocabulary,
    discard_flagged_fixations,
    make_comparison_figure,
    make_scanpath_figure,
    maybe_add_duration_key,
    normalize_legend_layout,
    place_stimulus_image,
    reading_stimulus_image,
    replay_figure,
    replay_page,
    replay_page_box,
    replay_saccade_opacity,
    replay_size_key_range,
    set_replay_clock,
    spotlight_fill,
    stimulus_image_settings,
    tagged_trace_layer,
)
from scanpath_studio.figures.rail_settings import (
    build_figure_settings,
    replay_settings,
    snippet_settings_at_api_defaults,
)
from scanpath_studio.figures.view_request import Comparison, ViewRequest
from scanpath_studio.shared import progress
from scanpath_studio.shared.constants import (
    DATA_PANEL_CLOSED_CLASS,
    DEMO_CHOICE,
    GENERATED_SOURCES,
    SELECTOR_ROW_GRID,
    SELECTOR_SCREEN_TRACK,
    SUBTAB_ANNOTATIONS,
    SUBTAB_COMPARISONS,
    SUBTAB_EXPORT,
    SUBTAB_LINE_ASSIGNMENT,
    SUBTAB_MORE,
    SUBTAB_SHARE,
    SUBTAB_STIMULUS,
    drift_correction_enabled,
    plural,
    upload_limit_mb,
)
from scanpath_studio.shared.icons import ICONS, icon_html, md_literal, spoken
from scanpath_studio.shared.session_keys import (
    COMPARE_EXTRA_COUNT,
    COMPARE_EXTRA_SLOTS,
    COMPARE_IDENTITY_STATE_KEY,
    EMPTY_VIEW_SEEDED_KEY,
    EXPORT_FIGURE_DPI,
    EXPORT_FIGURE_WIDTH,
    EXPORT_FIGURE_WIDTH_UNIT,
    MATCH_LINK_STATE_KEY,
    MATCH_SHARE_STATE_KEY,
    ORIGINAL_SCREEN_SHOWN,
    PENDING_COMPARE_STATE_KEY,
    PLOT_CONFIG_STATE_KEYS,
    SINGLE_ANIMATE,
    SINGLE_COMPARE_LAYOUT,
    SINGLE_COMPARE_SCREEN_ID,
    SINGLE_COMPARE_STIMULUS,
    SINGLE_COMPARE_TOGGLE,
    SINGLE_EYE,
    SINGLE_SCREEN_ID,
    SINGLE_SHOW_CHIPS,
    SINGLE_TRIAL_ID,
    TRIAL_SUMMARY_FIELDS,
    compare_extra_filter_prefix,
    compare_extra_key,
    compare_filter_state_keys,
    compare_state_keys,
)
from scanpath_studio.ui import (
    context_menu,
    data_panel,
    item_annotations_ui,
    loading,
    ui_mode,
)
from scanpath_studio.ui.analysis_pool import (
    funnel_state_css,
    pool_filter_frames,
    render_filter_scope,
    render_pool_filters,
)
from scanpath_studio.ui.annotations_ui import (
    render_trial_annotations,
    render_trial_menu,
)
from scanpath_studio.ui.comprehension import parse_comprehension_questions
from scanpath_studio.ui.controls import (
    collect_compare_styles,
    compare_b_filters,
    compare_filters,
    compare_window_keys,
    leave_animation,
    modes_summary,
    numeric_slider,
    on_animation_change,
    pin_word_heatmap_range,
    prepare_fix_range,
    rail_section,
    render_compare_filters,
    render_pattern_help,
    render_pattern_input,
    render_plot_controls,
    render_viz_reset,
    replay_draws_events,
    retake_design_baseline,
    shadow_key_missing,
    shadow_widget_key,
    shown_compare_scanpaths,
    spotlight_on,
    static_plot_view,
    viz_settings_from_state,
)
from scanpath_studio.ui.data_page import (
    figure_draws_positions,
    render_data_health_notice,
)
from scanpath_studio.ui.data_source import (
    COMPARE_SOURCE_KEY,
    COMPARE_SOURCE_RESOLVED_KEY,
    THIS_DATASET,
    SecondaryDataset,
    compare_extra_resolved_key,
    current_dataset_name,
    current_dataset_token,
    load_secondary_dataset,
    sample_data_stands_in,
    secondary_dataset_options,
    snapshot_for,
)
from scanpath_studio.ui.debug_log import timed
from scanpath_studio.ui.fields import (
    LABEL_GAP,
    PANEL_LABEL_W,
    labeled,
    panel_field,
    row_label,
)
from scanpath_studio.ui.html_embed import embed_html_iframe, plotlyjs_script
from scanpath_studio.ui.phrases_ui import marked_words, render_phrase
from scanpath_studio.ui.plot_navigation import detail_section
from scanpath_studio.ui.rail_form import (
    SLIDER_W,
    Form,
    current_form,
    gated_help,
    plot_popover_on_change,
    popover_rows,
    split_row,
)
from scanpath_studio.ui.styles import widen_menu
from scanpath_studio.ui.trial_filters_ui import (
    FILTER_POPOVER_KEY,
    SUMMARY_CHIP_FIELDS,
    chip_field_label,
    clear_trial_filters,
    copy_trial_filters,
    dataset_eyes,
    eye_chosen,
    field_help,
    filter_has_a_choice,
    filter_value_of,
    has_active_trial_filters,
    keep_only,
    move_trial_filters,
    read_trial_filters,
    render_narrow_by,
    render_trial_chip_picker,
    render_trial_filters,
    set_summary_fields,
    text_field_and_frame,
)
from scanpath_studio.ui.trial_picker import (
    COMPARE_OPTIONS_SNAPSHOT_KEY,
    COMPARE_STEP_LINK_KEY,
    COMPARE_TRIAL_KEY,
    TRIAL_SORT_DATA_ORDER,
    TRIAL_SORT_DEFAULT,
    at_list_end,
    build_combo_options_for,
    build_comparison_options,
    combo_source,
    commit_trial_choices,
    compare_step_linked,
    picker_key,
    reading_owner,
    remember_compare_identity,
    render_empty_trial_row,
    row_tail,
    select_trial,
    solo_row_columns,
    sort_trial_options,
    step_menus,
    step_within,
    trial_options_snapshot_key,
    trial_slider_labels,
    trial_sort_is_set,
    trial_sort_keys,
)
from scanpath_studio.ui.widget_model import (
    ModelMenu,
    commit_pending_choice,
    edit_model,
    retire_model_editor,
    submitted_choice,
)

from ..dataio.annotation_highlights import with_annotated_rows, without_idle_rules
from ..dataio.annotations import store_for_prefix
from ..dataio.data import trial_filter_conflict_note
from ..dataio.item_annotations import own_columns
from . import export_ui, original_screen, publication_ui

if TYPE_CHECKING:
    from types import ModuleType

    import plotly.graph_objects as go
    from streamlit.components.v2.types import ComponentRenderer
    from streamlit.delta_generator import DeltaGenerator
    from streamlit.elements.lib.mutable_expander_container import ExpanderContainer
    from streamlit.elements.lib.mutable_tab_container import TabContainer

    from scanpath_studio.dataio.experimental_setup import SetupSnapshot


_LOGGER = logging.getLogger(__name__)

# -----------------------------------------------------------------------------
# Single Trial Tab
# -----------------------------------------------------------------------------


def _safe_filename(text: object) -> str:
    return "".join(c if c.isalnum() or c in "-_." else "_" for c in str(text))


def _step_screen(key_prefix: str, options: tuple[str, ...], delta: int) -> None:
    """Move the multipart navigator without touching the parent trial picker."""
    if not options:
        return
    id_key = f"{key_prefix}_screen_id"
    commit_pending_choice(id_key)
    current = str(st.session_state.get(id_key, options[0]))
    position = options.index(current) if current in options else 0
    st.session_state[id_key] = options[max(0, min(len(options) - 1, position + delta))]
    _screen_moved(key_prefix)


def _screen_moved(key_prefix: str) -> None:
    """Fit the stimulus to the screen the main scanpath is on now."""
    if key_prefix == "single":
        original_screen.settle(st.session_state.get(SINGLE_SCREEN_ID))


def _demo_opening_screen(key_prefix: str) -> str | None:
    """The screen a bundled-demo reading opens on, or ``None`` elsewhere.

    The demo keeps every screen a reader saw, from the article's title to the
    answer feedback; it opens on the paragraph, the screen the reading is about
    and the one a link naming no screen opens (`settings_document.DEMO_UNNAMED_SCREEN`).
    ``key_prefix`` is the reading's, as `_render_screen_navigator` takes it. B,
    C and D are of A's dataset unless their own picker names another."""
    from scanpath_studio.figures.settings_document import DEMO_UNNAMED_SCREEN
    from scanpath_studio.shared.session_keys import DATA_SOURCE_CHOICE

    source = st.session_state.get(DATA_SOURCE_CHOICE)
    if key_prefix == "single_compare":
        source = _compare_source_name() or source
    elif slot := {"single_compare2": 2, "single_compare3": 3}.get(key_prefix):
        chosen = st.session_state.get(compare_extra_key(slot, "dataset"))
        source = source if chosen in (None, "", THIS_DATASET) else chosen
    return DEMO_UNNAMED_SCREEN if source == DEMO_CHOICE else None


def _screen_label(key_prefix: str) -> str:
    """A screen navigator's label: whose screen it picks, B's to D's in
    Compare, else A's plain "Screen"."""
    letter = {"single_compare": "B", "single_compare2": "C", "single_compare3": "D"}
    return f"Screen {letter[key_prefix]}" if key_prefix in letter else "Screen"


def _render_screen_navigator(
    catalog: pd.DataFrame,
    *,
    key_prefix: str = "single",
    host: DeltaGenerator | ModuleType | None = None,
) -> str | None:
    """Pick/step navigator for one logical multipart trial.

    A compact cell at the trial row's right end — ``host`` is that cell,
    reserved by ``trial_picker.select_trial``'s ``trailing_renderer`` — so the screens
    do not cost the plot a row per scanpath. A trial has few screens, with
    short names, so a narrow dropdown + ◀ ▶ is enough, and the dropdown's menu
    opens wider than the control (`styles.py`), so the names are still read in
    full.

    ``key_prefix`` (default ``"single"``, A's own) gives scanpath B in Compare
    mode its own independent navigator (``"single_compare"``) over its own
    multipart trial.
    """
    host = st if host is None else host
    id_key = f"{key_prefix}_screen_id"
    if catalog.empty:
        # A linked B still waiting for its dataset keeps the screen it names.
        if id_key != SINGLE_COMPARE_SCREEN_ID or not _compared_reading_waits():
            st.session_state.pop(id_key, None)
        _screen_moved(key_prefix)
        return None
    options = tuple(catalog[SCREEN_ID].astype(str))
    current = st.session_state.get(id_key)
    if current not in options:
        opening = _demo_opening_screen(key_prefix)
        st.session_state[id_key] = opening if opening in options else options[0]
        _screen_moved(key_prefix)
    elif st.session_state.get(ORIGINAL_SCREEN_SHOWN):
        # Another dataset can have a screen of the same name.
        _screen_moved(key_prefix)
    labels = {
        str(
            row.screen_id
        ): f"{int(cast('int', row.screen_index))}/{len(catalog)} · {row.screen_id}"
        for row in catalog.itertuples()
    }
    position = options.index(str(st.session_state[id_key]))
    cell = host.container(
        key=f"{key_prefix}_screen_cell",
        horizontal=True,
        vertical_alignment="bottom",
        gap="small",
    )

    def owner() -> tuple[Any, ...]:
        slot = key_prefix.removeprefix("single_compare")
        if slot.isdigit():
            return (
                *reading_owner(),
                submitted_choice(compare_extra_key(int(slot), "dataset"), ""),
                submitted_choice(compare_extra_key(int(slot), "trial"), "", "__slider"),
            )
        if key_prefix == "single_compare":
            return (
                *reading_owner(),
                st.session_state.get(_COMPARE_IDENTITY_KEY),
                submitted_choice(COMPARE_SOURCE_KEY, ""),
                submitted_choice("single_compare_trial", "", "__slider"),
            )
        return (*reading_owner(), submitted_choice(SINGLE_TRIAL_ID, "", "__slider"))

    selected = ModelMenu(owner=owner).draw(
        cell.container(key=id_key).selectbox,
        f"**{_screen_label(key_prefix)}**",
        options=options,
        vocabulary=tuple(labels.items()),
        key=id_key,
        on_change=partial(_screen_moved, key_prefix),
        format_func=labels.__getitem__,
        help="Which screen of this trial to draw. The trial stays selected.",
    )
    # Narrow, but its menu opens as wide as the longest screen name.
    widen_menu(id_key, labels.values())
    # Both steps in ONE keyed `railbtn_*` container, so they take the pill
    # shape and 3px spacing of the ◀ ▶ ⇅ cluster beside them.
    trail = cell.container(key=f"railbtn_{key_prefix}_screen_trail", width="content")
    # `spoken` names the glyph buttons for screen readers.
    trail.button(
        f"◀ {spoken('Previous screen')}",
        wrap=True,
        key=f"{key_prefix}_screen_previous",
        help="Previous screen of this trial",
        disabled=position == 0,
        on_click=_step_screen,
        args=(key_prefix, options, -1),
    )
    trail.button(
        f"▶ {spoken('Next screen')}",
        wrap=True,
        key=f"{key_prefix}_screen_next",
        help="Next screen of this trial",
        disabled=position == len(options) - 1,
        on_click=_step_screen,
        args=(key_prefix, options, 1),
    )
    return str(selected)


def _embed_html_iframe(
    html: str, *, height: int, alt: str | None = None, focusable: bool = False
) -> None:
    """Local alias for the shared iframe helper."""
    embed_html_iframe(html, height=height, alt=alt, focusable=focusable)


def figure_alt(fig: go.Figure, fallback: str) -> str:
    """The alt text of a rendered figure: its title as plain text, else ``fallback``.

    A figure whose title the user switched off still gets a description, which
    is what ``fallback`` names."""
    title = getattr(getattr(fig.layout, "title", None), "text", None)
    return _plain_title(title) or fallback


def _plural_count(label: str, n: int) -> str:
    """``n`` (thousands-separated) and ``label``, plural unless ``n`` is 1."""
    return f"{n:,} {label}{'' if n == 1 else 's'}"


def _trace_coordinates(values: object) -> np.ndarray:
    """A trace's x or y values as floats, unparseable ones NaN."""
    # The Streamlit cache can restore Plotly's typed-array encoding where
    # a freshly built figure holds an ndarray.
    if isinstance(values, dict) and "bdata" in values:
        return np.frombuffer(base64.b64decode(values["bdata"]), dtype=values["dtype"])
    return pd.to_numeric(np.asarray(values), errors="coerce")


def _shown_marks(figure: go.Figure) -> dict[str, int]:
    """How many fixations and raw-gaze samples the figure places, by trace name."""
    shown: dict[str, int] = {}
    for trace in figure.data:
        if (
            trace.name in ("Fixations", "Raw gaze")
            and trace.x is not None
            and trace.y is not None
        ):
            xs, ys = _trace_coordinates(trace.x), _trace_coordinates(trace.y)
            shown[trace.name] = int(np.count_nonzero(np.isfinite(xs) & np.isfinite(ys)))
    return shown


def _scanpath_alt(
    participant: str, text: str, n_fixations: int, figure: go.Figure | None = None
) -> str:
    """Describe marks that the current layers and axes actually place on the figure."""
    name = f"Scanpath of participant {participant} on text {text}"
    if figure is None:
        return f"{name}: {_plural_count('fixation', n_fixations)}"
    axes = [
        getattr(getattr(figure.layout, axis).title, "text", None)
        for axis in ("xaxis", "yaxis")
    ]
    if all(axes):
        name = f"{_plain_title(axes[1])} by {_plain_title(axes[0])} for participant {participant} on text {text}"
    shown = _shown_marks(figure)
    points = shown.get("Fixations", 0)
    if not n_fixations:
        fixation_text = "no fixations recorded"
    elif points == n_fixations:
        fixation_text = _plural_count("fixation", points)
    else:
        fixation_text = (
            f"{_plural_count('fixation', points)} shown of {n_fixations:,} recorded"
        )
    details = []
    if samples := shown.get("Raw gaze"):
        details.append(_plural_count("raw gaze sample", samples))
    details.append(fixation_text)
    return f"{name}: {', '.join(details)}"


def _plain_title(title: str | None) -> str:
    """A Plotly title as words for a screen reader: ``<br>`` / ``<sup>``
    markup and entities removed."""
    text = re.sub(r"<br\s*/?>", " — ", str(title or ""), flags=re.IGNORECASE)
    # Strip the figure's markup before decoding literal IDs such as &lt;A&gt;.
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", text)).split())


# Plotly's own zoom only rescales the *axes*, so the word boxes and saccades
# spread apart while the fixation markers, label font and line widths stay
# pinned at the screen-pixel sizes they were built with — the plot stops being
# true to scale the moment you zoom. These modebar buttons are therefore
# removed and `dragmode` is switched off (in the template below), and
# magnification is done by scaling the whole rendered block instead, exactly
# like the fit-to-column transform `render_true_scale_chart` applies.
_NATIVE_ZOOM_BUTTONS = (
    "zoom2d",
    "pan2d",
    "zoomIn2d",
    "zoomOut2d",
    "autoScale2d",
    "resetScale2d",
)

# Box and lasso select pick rows in the data panel (`data_panel`), which links
# only to the Scanpath view's static figure. On any other figure they would
# just dim the unselected points, so those drop them.
_SELECT_BUTTONS = ("select2d", "lasso2d")
#: The Scanpath view's static figure: the one the data panel links to.
DATA_PANEL_PLOT_KEY = "single"

_ZOOM_MAX = 8.0

_TRUE_SCALE_TEMPLATE = """
<style>
  /* The frame is the figure's height + 12px; the browser's default 8px
     body margin, top and bottom, would make the page 4px taller than that,
     so a figure drawn at full size would scroll by 4px.
     The frame's own document never scrolls: the script sizes the frame to the
     figure, and a zoomed figure pans inside `fit-…`. With always-on
     scrollbars, a scrollbar here would take 15px off the width the figure is
     fitted to, the refit figure would no longer overflow, the scrollbar would
     go, and the figure would flip between the two sizes for good. */
  html, body { margin: 0; overflow: hidden; }
  /* A placeholder at the figure's size while plotly.js loads and the
     figure draws — seconds for a big replay. It fades in only after 300 ms, so
     a small figure never flickers, and goes on Plotly's first draw. Ahead of
     the markup on purpose: the figure (megabytes for a replay) sits between
     the placeholder and the script, and a rule parsed after it would leave
     the placeholder unstyled — invisible — for exactly that wait. */
  @keyframes sps-skel-in { to { opacity: 1; } }
  @keyframes sps-skel-pulse { 50% { opacity: 0.55; } }
  #skel-__KEY__ { position: absolute; inset: 0; z-index: 4; pointer-events: none;
    opacity: 0; border-radius: 8px; background: rgba(128, 128, 128, 0.10);
    animation: sps-skel-in .2s ease .3s forwards,
               sps-skel-pulse 1.6s ease-in-out .5s infinite; }
  @media (prefers-reduced-motion: reduce) {
    #skel-__KEY__ { animation: sps-skel-in .01s linear .3s forwards; } }
</style>
<div id="wrap-__KEY__" style="position:relative;width:100%;">
  __TRANSPORT__
  <div id="fit-__KEY__" style="width:100%;overflow:hidden;position:relative;">
    <div id="skel-__KEY__" aria-hidden="true"></div>
    <div id="size-__KEY__" style="width:__W__px;height:__H__px;">
      <div id="box-__KEY__" style="width:__W__px;height:__H__px;
           transform-origin:top left;">__PLOT__</div>
    </div>
  </div>
  __TOOLBAR__
</div>
<script>
(function() {
  var W = __W__, H = __H__, ZMAX = __ZMAX__, ZOOMABLE = __ZOOMABLE__;
  var GROW = __GROW__, FIT = __FIT__, FIT_MIN = __FIT_MIN__;
  // The px at the figure's top that fitting the window leaves out: room for
  // Arc saccades above the screen, which grows the figure downward instead.
  var FIT_H = H - __HEADROOM__;
  // The space between the figure's frame and the subtab bar under it.
  var BAR_GAP = 12;
  // A replay's toolbar (`plots.REPLAY_TOOLBAR_PX`) sits above the figure, at
  // its own size: the figure is fitted to what is left under it.
  var BAR = __BAR__;
  var transport = document.getElementById("truescale-__KEY__-transport");
  var outer = document.getElementById("fit-__KEY__");
  var size = document.getElementById("size-__KEY__");
  var box = document.getElementById("box-__KEY__");
  var label = document.getElementById("zoomlabel-__KEY__");
  var wrap = document.getElementById("wrap-__KEY__");
  var zoom = 1, base = 1;
  // Fullscreen state. Declared up here because `baseScale` branches on
  // it, and `render()` runs before the fullscreen wiring below.
  var fsOn = false, fsSavedStyle = null, fsSavedZoom = 1, fsSavedOverflow = null;

  // The width the figure is fitted to. Read off `wrap`, which never scrolls:
  // a zoomed `fit-…` box scrolls, and with always-on scrollbars its own
  // scrollbar would take 15px off its `clientWidth` and refit the figure.
  function columnWidth() { return wrap.clientWidth || outer.clientWidth; }
  function baseScale() {
    var avail = columnWidth() || W;
    // Fullscreen fits *both* dimensions and is allowed above 1x — the
    // point of it is to use the screen, and on a large monitor the fit-to-width
    // rule below would leave the figure at true size in the middle of it. Still
    // the one uniform transform, so the aspect ratio holds and boxes, markers,
    // strokes and text keep the same relationship to each other they have at 1x.
    if (fsOn) {
      var availH = (window.innerHeight || H) - 8 - BAR;
      return Math.min(avail / W, availH / H);
    }
    // Hiding the rail explicitly asks to use the full width. The normal
    // height cap can otherwise leave the picture exactly the same size.
    if (FIT && window.frameElement) {
      var workspace = window.frameElement.closest(".st-key-scanpath_workspace");
      var browse = workspace && workspace.querySelector(".sps-browse[open]");
      if (browse && browse.getClientRects().length) { return avail / W; }
    }
    return __SCALE_JS__;
  }
  // How tall the figure may grow above true size: most of the browser
  // window's height, so a figure scaled up to its column still fits on
  // screen. Never below 1 — the height only ever limits growing. A figure
  // that `FIT`s the window takes `fitRoom()` instead, for all of it but its
  // headroom (`FIT_H`).
  function growCap() {
    var vh = 0;
    try { vh = window.parent.innerHeight; } catch (e) { vh = 0; }
    var room = FIT ? fitRoom(vh) - BAR : 0;
    if (room > 0) { return Math.max(room, Math.min(FIT_MIN, FIT_H)) / FIT_H; }
    return Math.max(1, ((vh || H) * 0.85 - BAR) / H);
  }
  // The Scanpath view's figure (`fit_window`): the height left between its
  // top and the window's bottom once the subtab bar under it (Annotations …
  // Export) is kept in view — so the bar is on screen without scrolling.
  // Measured from the page's top, not the viewport's, so scrolling never
  // resizes it. Only the bar's own height counts, not where it is now: what
  // comes and goes between the two (a note, a heatmap's button) pushes the
  // bar down instead of shrinking the figure, and a figure drawn before the
  // page below it has its size from the start. It may go below true size
  // (as fitting the column's width already does), but not under `FIT_MIN`
  // px. 0 when there is nothing to measure.
  function fitRoom(vh) {
    var fr = null;
    try { fr = window.frameElement; } catch (e) { fr = null; }
    if (!fr || !vh) { return 0; }
    var doc = fr.ownerDocument, box = fr.getBoundingClientRect();
    var scrolled = 0;
    for (var p = fr.parentElement; p; p = p.parentElement) {
      scrolled += p.scrollTop || 0;
    }
    var bar = doc.querySelector('.st-key-tour_grp_subtabs [role="tablist"]');
    var below = ((bar && bar.getBoundingClientRect().height) || 40) + BAR_GAP;
    return vh - (box.top + scrolled) - below - 12 - 16;
  }
  // The frame follows the figure's fitted height, so a figure scaled down
  // leaves no band below it and one scaled up is not cut off. Not in
  // fullscreen, which owns the frame's box.
  function fitFrame() {
    if (!GROW || fsOn) { return; }
    var fr = null;
    try { fr = window.frameElement; } catch (e) { fr = null; }
    if (!fr) { return; }
    var want = Math.round(H * base) + 12 + BAR + "px";
    if (fr.style.height !== want) { fr.style.height = want; }
    // Streamlit sizes the frame's element container from the height it was
    // embedded at; it has to follow, or the frame spills over what is below.
    var holder = fr.parentElement;
    if (holder && holder.getAttribute("data-testid") === "stElementContainer" &&
        holder.style.height !== want) {
      holder.style.height = want;
    }
  }
  // One uniform transform for fit x zoom: boxes, fixations, labels and stroke
  // widths all magnify together, so the figure stays true to scale.
  function render() {
    if (transport) { BAR = transport.offsetHeight; }
    base = baseScale();
    var s = base * zoom;
    box.style.transform = "scale(" + s + ")";
    size.style.width = Math.round(W * s) + "px";
    size.style.height = Math.round(H * s) + "px";
    // Centred in its column; a zoomed figure wider than the column starts
    // at its left edge, so the scroll reaches all of it.
    var left = Math.max(0, Math.round((columnWidth() - W * s) / 2));
    size.style.marginLeft = left + "px";
    var fitLeft = Math.max(0, Math.round((columnWidth() - W * base) / 2));
    var zb = wrap && wrap.querySelector("[data-toolbar]");
    if (zb && !(transport && transport.contains(zb))) {
      zb.style.left = fitLeft + 4 + "px";
    }
    // The toolbar spans the fitted figure, whatever the zoom.
    if (transport) {
      transport.style.marginLeft = fitLeft + "px";
      transport.style.width = Math.min(columnWidth(), Math.round(W * base)) + "px";
      insetToolbar(fitLeft);
    }
    outer.style.height = Math.round(H * base) + "px";
    fitFrame();
    outer.style.overflow = zoom > 1.001 ? "auto" : "hidden";
    outer.style.cursor = zoom > 1.001 ? "grab" : "";
    if (label) { label.textContent = Math.round(zoom * 100) + "%"; }
  }
  // The buttons the page lays over this frame's top-left corner
  // (`tabs._figure_tools`): the toolbar row starts after them, so a replay's
  // ▶ is never under them. Only a row level with this frame's top counts.
  function figureTools() {
    try {
      return window.frameElement.ownerDocument.querySelector(".__TOOLS__");
    } catch (e) { return null; }
  }
  function insetToolbar(fitLeft) {
    var tools = figureTools(), right = 0, fr = null;
    try { fr = window.frameElement; } catch (e) { fr = null; }
    if (tools && fr) {
      var top = fr.getBoundingClientRect();
      tools.querySelectorAll("button").forEach(function(b) {
        var r = b.getBoundingClientRect();
        if (r.width && Math.abs(r.top - top.top) < BAR && r.left < top.right) {
          right = Math.max(right, r.right - top.left);
        }
      });
    }
    var pad = right ? Math.max(0, Math.ceil(right) + 6 - fitLeft) + "px" : "";
    if (transport.style.paddingLeft !== pad) {
      transport.style.boxSizing = "border-box";
      transport.style.paddingLeft = pad;
    }
  }
  // Zoom about a viewport-relative anchor so the point under the cursor (or the
  // centre, for the buttons) stays put.
  function setZoom(next, ax, ay) {
    next = Math.min(ZMAX, Math.max(1, next));
    if (Math.abs(next - zoom) < 1e-6) { return; }
    var prev = base * zoom;
    zoom = next;
    render();
    var ratio = (base * zoom) / prev;
    if (ax === undefined) { ax = outer.clientWidth / 2; ay = outer.clientHeight / 2; }
    outer.scrollLeft = (outer.scrollLeft + ax) * ratio - ax;
    outer.scrollTop = (outer.scrollTop + ay) * ratio - ay;
  }
  render();
  if (transport && window.ResizeObserver) {
    new ResizeObserver(render).observe(transport);
  }
  window.addEventListener("resize", render);
  // The column's width is the frame's own, but the height cap is the browser
  // window's, which can change without this frame resizing.
  // Removed when this document goes: the parent page outlives every figure a
  // rerun swaps into the frame, and would otherwise keep each one alive.
  if (GROW) {
    try {
      window.parent.addEventListener("resize", render);
      // A fitted figure also follows the page above and below it — a notice
      // appearing, the chips hidden — which moves it without a resize.
      if (FIT && window.ResizeObserver && window.frameElement) {
        var queued = false;
        var watch = new ResizeObserver(function() {
          if (queued) { return; }
          queued = true;
          requestAnimationFrame(function() { queued = false; render(); });
        });
        // `stMain` scrolls, so its own box keeps the window's size; the
        // block inside it is what grows when something above appears.
        var main = window.frameElement.closest('[data-testid="stMain"]');
        watch.observe(main || window.frameElement.ownerDocument.body);
        var content = main && main.querySelector('[data-testid="stMainBlockContainer"]');
        if (content) { watch.observe(content); }
        // A button added over the corner, which moves nothing else.
        var tools = figureTools();
        if (tools) { watch.observe(tools); }
        window.addEventListener("pagehide", function() { watch.disconnect(); });
      }
      window.addEventListener("pagehide", function() {
        try { window.parent.removeEventListener("resize", render); } catch (e) {}
      });
    } catch (e) {}
  }
  setTimeout(render, 150);

  (function dropSkeleton() {
    var sk = document.getElementById("skel-__KEY__");
    if (!sk) { return; }
    var gd = document.getElementById("truescale-__KEY__");
    if (!gd || !gd._fullLayout) { setTimeout(dropSkeleton, 60); return; }
    sk.parentNode.removeChild(sk);
    // Tell the Streamlit page this figure has drawn: a trial change's card
    // waits for it (`loading.PLOT_DRAWN_EVENT`).
    try {
      window.parent.dispatchEvent(new window.parent.CustomEvent(
        "__DRAWN_EVENT__", { detail: window.frameElement }));
    } catch (e) {}
  })();

  if (!ZOOMABLE) { return; }

  // Trackpad pinch arrives as ctrl+wheel, so this covers pinch and Ctrl/Cmd +
  // scroll. A plain wheel is left alone: it scrolls (i.e. pans) the zoomed plot.
  outer.addEventListener("wheel", function(e) {
    if (!e.ctrlKey && !e.metaKey) { return; }
    e.preventDefault();
    var r = outer.getBoundingClientRect();
    setZoom(zoom * Math.exp(-e.deltaY * 0.0025), e.clientX - r.left, e.clientY - r.top);
  }, {passive: false});

  // Drag to pan once zoomed. Capture phase, because Plotly's drag layer sits on
  // top; the click is only swallowed once the pointer actually moves, so the
  // modebar and hover still work. While box or lasso select is the drag
  // mode, the drag draws the shape instead.
  var panning = false, moved = false, sx = 0, sy = 0, sl = 0, st = 0;
  function selecting() {
    var gd = outer.querySelector(".js-plotly-plot");
    var mode = gd && gd._fullLayout && gd._fullLayout.dragmode;
    return mode === "select" || mode === "lasso";
  }
  outer.addEventListener("mousedown", function(e) {
    if (zoom <= 1.001 || e.button !== 0 || selecting()) { return; }
    panning = true; moved = false;
    sx = e.clientX; sy = e.clientY; sl = outer.scrollLeft; st = outer.scrollTop;
  }, true);
  document.addEventListener("mousemove", function(e) {
    if (!panning) { return; }
    var dx = e.clientX - sx, dy = e.clientY - sy;
    if (!moved && Math.abs(dx) + Math.abs(dy) < 3) { return; }
    moved = true;
    e.preventDefault();
    outer.style.cursor = "grabbing";
    outer.scrollLeft = sl - dx;
    outer.scrollTop = st - dy;
  }, true);
  document.addEventListener("mouseup", function() {
    panning = false;
    outer.style.cursor = zoom > 1.001 ? "grab" : "";
  }, true);

  function on(id, fn) {
    var el = document.getElementById(id + "-__KEY__");
    if (el) { el.addEventListener("click", fn); }
  }
  on("zoomin", function() { setZoom(zoom * 1.25); });
  on("zoomout", function() { setZoom(zoom / 1.25); });
  on("zoomreset", function() {
    zoom = 1; render(); outer.scrollLeft = 0; outer.scrollTop = 0;
  });

  // --- Fullscreen ---------------------------------------------------------
  // The plot lives in a same-origin iframe whose height Streamlit fixes, so
  // *the iframe element* is what has to grow — the figure alone cannot escape
  // it. Two ways up, tried in order: the real Fullscreen API on the frame, and
  // a fixed overlay for when a permissions policy blocks it (`st.iframe`
  // exposes no `allowfullscreen`, so that is a live possibility rather than a
  // theoretical one). Both leave the inside identical, so only `enter`/`exit`
  // differ; `applyFs` is the single place the view changes.
  var fsBtn = document.getElementById("fsbtn-__KEY__");

  function frameEl() { try { return window.frameElement; } catch (e) { return null; } }
  function parentDoc() { try { return window.parent.document; } catch (e) { return null; } }
  function nativeFs() {
    var pd = parentDoc();
    var fr = frameEl();
    return !!(pd && fr && pd.fullscreenElement === fr);
  }

  function applyFs(on) {
    if (fsOn === on) { return; }
    fsOn = on;
    // Zoom is reset on the way in and restored on the way out: "expand the
    // complete figure to the available screen" means the whole figure, and a
    // 3x zoom multiplied by the larger fullscreen fit would not be that.
    if (on) { fsSavedZoom = zoom; zoom = 1; } else { zoom = fsSavedZoom; }
    var b = document.body;
    b.style.margin = on ? "0" : "";
    b.style.height = on ? "100vh" : "";
    b.style.display = on ? "flex" : "";
    b.style.alignItems = on ? "center" : "";
    b.style.background = on ? "#fff" : "";
    if (wrap) { wrap.style.width = "100%"; }
    if (fsBtn) {
      fsBtn.innerHTML = on ? "&#10005;" : "&#9974;";
      fsBtn.title = on ? "Exit fullscreen (Esc)" : "Fullscreen";
    }
    render();
    outer.scrollLeft = 0; outer.scrollTop = 0;
    // Belt and braces, the way the initial mount already does it: the frame's
    // new box is not guaranteed to be laid out by the time the `render()` above
    // measures it, and a stale width fits the figure to the wrong viewport.
    if (window.requestAnimationFrame) { window.requestAnimationFrame(render); }
    setTimeout(render, 150);
  }

  function overlayOn(fr) {
    if (fsOn) { return; }
    var pd = parentDoc();
    fr.style.cssText = "position:fixed;top:0;left:0;width:100vw;height:100vh;" +
      "z-index:2147483647;border:0;background:#fff;";
    if (pd && pd.body) {
      fsSavedOverflow = pd.body.style.overflow;
      pd.body.style.overflow = "hidden";
    }
    applyFs(true);
  }

  function overlayOff(fr) {
    fr.setAttribute("style", fsSavedStyle || "");
    var pd = parentDoc();
    if (pd && pd.body && fsSavedOverflow !== null) {
      pd.body.style.overflow = fsSavedOverflow;
      fsSavedOverflow = null;
    }
    applyFs(false);
  }

  function toggleFs() {
    var fr = frameEl();
    if (!fr) { return; }
    var pd = parentDoc();
    if (fsOn) {
      if (nativeFs() && pd.exitFullscreen) { pd.exitFullscreen(); }
      else { overlayOff(fr); }
      return;
    }
    fsSavedStyle = fr.getAttribute("style") || "";
    var req = fr.requestFullscreen || fr.webkitRequestFullscreen;
    if (!req) { overlayOn(fr); return; }
    try {
      var p = req.call(fr);
      if (p && p.catch) { p.catch(function() { overlayOn(fr); }); }
    } catch (e) { overlayOn(fr); return; }
    // A permissions policy can refuse *silently* rather than rejecting, which
    // would otherwise leave the button looking broken. If nothing happened by
    // the next few frames, take the overlay instead.
    setTimeout(function() { if (!fsOn && !nativeFs()) { overlayOn(fr); } }, 400);
  }

  if (fsBtn) { fsBtn.addEventListener("click", toggleFs); }

  // Native fullscreen is exited by Escape, the browser's own control, or our
  // button — all of which surface here, so the view follows the browser rather
  // than our idea of it.
  (function watchNative() {
    var pd = parentDoc();
    if (!pd) { return; }
    pd.addEventListener("fullscreenchange", function() {
      if (nativeFs()) { applyFs(true); }
      else if (fsOn && fsSavedStyle !== null) {
        var fr = frameEl();
        if (fr) { fr.setAttribute("style", fsSavedStyle); }
        applyFs(false);
      }
    });
  })();

  // The overlay has no browser-supplied Escape, so it needs its own — on both
  // documents, because focus may sit either side of the frame boundary.
  function onEsc(e) {
    if (e.key !== "Escape" || !fsOn || nativeFs()) { return; }
    var fr = frameEl();
    if (fr) { overlayOff(fr); }
  }
  document.addEventListener("keydown", onEsc);
  (function() {
    var pd = parentDoc();
    if (pd) { pd.addEventListener("keydown", onEsc); }
  })();

  // Switch off Plotly's own drag interactions so a drag on the plot pans this
  // block instead of box-zooming the axes (which would break the sizing).
  (function killNativeZoom() {
    var gd = document.getElementById("truescale-__KEY__");
    if (!window.Plotly || !gd || !gd._fullLayout) { setTimeout(killNativeZoom, 100); return; }
    window.Plotly.relayout(gd, {dragmode: false});
  })();
})();
</script>
"""

#: Where the zoom buttons sit: over the plot's top-left corner, or at the end
#: of a replay's toolbar row (`_true_scale_html`).
_ZOOM_TOOLBAR_FLOAT = "position:absolute;top:4px;left:4px;z-index:5;"
_ZOOM_TOOLBAR_IN_ROW = "order:99;flex:none;margin-left:auto;"

_ZOOM_TOOLBAR = """
  <div id="zoombar-__KEY__" data-toolbar style="position:absolute;top:4px;left:4px;z-index:5;
       display:flex;gap:2px;align-items:center;padding:2px 4px;
       font:11px/1.6 system-ui,sans-serif;color:#444;
       background:rgba(255,255,255,0.88);border:1px solid #ddd;border-radius:4px;">
    <button id="zoomout-__KEY__" title="Zoom out" aria-label="Zoom out" style="__BTN__">&minus;</button>
    <span id="zoomlabel-__KEY__" style="min-width:34px;text-align:center;">100%</span>
    <button id="zoomin-__KEY__" title="Zoom in" aria-label="Zoom in" style="__BTN__">+</button>
    <button id="zoomreset-__KEY__" title="Reset zoom" aria-label="Reset zoom" style="__BTN__">&#8635;</button>
    <button id="fsbtn-__KEY__" title="Fullscreen" aria-label="Fullscreen" style="__BTN__">&#9974;</button>
  </div>
"""

_ZOOM_BUTTON_CSS = (
    "border:1px solid #ddd;background:#fff;border-radius:3px;cursor:pointer;"
    "width:24px;height:24px;line-height:1;padding:0;color:#444;font-size:12px;"
)


def _true_scale_html(
    plot_html: str,
    *,
    key: str,
    width: int,
    height: int,
    max_height: int | None,
    zoomable: bool,
    fit_window: bool = False,
    toolbar: int = 0,
    headroom: int = 0,
) -> tuple[str, int]:
    """Wrap a fixed-size Plotly div in the fit-to-column (+ zoom) transform.

    Pure so the embed markup is testable without a Streamlit run. Returns the
    HTML and the iframe height to reserve for it.

    ``fit_window`` (an uncapped figure only) sizes it to the window's height
    left under its top, keeping the subtab bar below it on screen (`fitRoom`).
    The ``headroom`` px at the figure's top (room for Arc saccades above the
    screen) are left out of that height, so the arcs grow the figure downward
    rather than shrink it: it keeps the width and scale of the same screen
    drawn without them.

    ``toolbar`` is the height in px of a replay's toolbar
    (`plots.replay_page_box`): a slot that tall goes above the figure, outside
    the transform, for the replay player to draw it in — at its own size,
    neither scaled nor zoomed with the figure.
    """
    # Static figures also need a row clear of the axes and title.
    toolbar = max(int(toolbar or 0), 32 if zoomable else 0)
    if max_height is not None:
        scale_js = f"Math.min(1, avail / W, {int(max_height)} / H)"
        iframe_height = int(max_height) + 12 + toolbar
    else:
        # Fills the column's width — above true size too, while it still fits
        # the window's height (`growCap`); the script sizes the frame to match.
        scale_js = "Math.min(avail / W, growCap())"
        iframe_height = height + 12 + toolbar
    zoom_toolbar = (
        _ZOOM_TOOLBAR.replace("__BTN__", _ZOOM_BUTTON_CSS).replace("__KEY__", key)
        if zoomable
        else ""
    )
    transport = ""
    if toolbar:
        # The zoom buttons end the replay's toolbar row instead of floating
        # over the plot's top-left corner, where a title or legend sits.
        # `order` keeps them last whenever the player adds its controls.
        transport = (
            f'<div id="{_true_scale_plot_id(key)}-transport" '
            f'style="height:{toolbar}px;display:flex;align-items:center;">'
            + zoom_toolbar.replace(_ZOOM_TOOLBAR_FLOAT, _ZOOM_TOOLBAR_IN_ROW)
            + "</div>"
        )
        zoom_toolbar = ""
    # The plot goes in last, so the other substitutions scan the template, not a
    # replay's megabytes of JSON — and cannot rewrite a placeholder-like string
    # inside the figure.
    html = (
        _TRUE_SCALE_TEMPLATE.replace("__TOOLBAR__", zoom_toolbar)
        .replace("__TRANSPORT__", transport)
        .replace("__BAR__", str(toolbar))
        .replace("__SCALE_JS__", scale_js)
        .replace("__ZOOMABLE__", "true" if zoomable else "false")
        .replace("__GROW__", "true" if max_height is None else "false")
        .replace("__FIT__", "true" if fit_window and max_height is None else "false")
        .replace("__FIT_MIN__", str(_FIT_WINDOW_MIN_PX))
        .replace("__HEADROOM__", str(max(0, int(headroom))))
        .replace("__ZMAX__", str(_ZOOM_MAX))
        .replace("__TOOLS__", f"st-key-{FIGURE_TOOLS_KEY}")
        .replace("__W__", str(int(width)))
        .replace("__H__", str(int(height)))
        .replace("__KEY__", key)
        .replace("__DRAWN_EVENT__", loading.PLOT_DRAWN_EVENT)
        .replace("__PLOT__", plot_html)
    )
    return html, iframe_height


#: The shortest a `fit_window` figure is drawn, in px: under this, fitting the
#: subtab bar on screen would cost the plot more than a scroll does.
_FIT_WINDOW_MIN_PX = 420

#: The current figure's PNG — the Export subtab's and the plot camera's — is
#: raster, so it renders at 3× to stay crisp; SVG and PDF are vector and stay at
#: 1×. The bundles keep their own PNG-scale control.
PNG_EXPORT_SCALE = 3


def _true_scale_plot_id(key: str) -> str:
    """The Plotly graph div's id inside a `render_true_scale_chart` iframe."""
    return f"truescale-{key}"


def render_true_scale_chart(
    fig: go.Figure,
    *,
    key: str,
    max_height: int | None = None,
    download_name: str | None = None,
    alt: str | None = None,
    fit_window: bool = False,
) -> None:
    """Display a spatial figure true-to-scale, fitted to the column width.

    ``st.plotly_chart`` pins the chart width to the column but keeps the layout
    height, re-laying-out the plot to an unknown scale — which breaks the
    data→pixel sizing the word labels were computed for (text over/under fills
    the boxes). Instead we render the figure at its exact pixel size, then scale
    that whole block *uniformly* with a CSS transform so it fills the column
    width. A uniform transform keeps boxes, fixations and text locked at one true
    scale (unlike a Plotly re-layout, which leaves the font fixed), so the plot
    stays faithful to the experiment at any column width — and never needs
    horizontal scrolling. It is centred in the column, and grows above true
    size to fill the column's width while it still fits the browser window's
    height, so a wide monitor's extra room is used. Uniform scaling keeps every
    proportion, so a larger figure is still faithful to the experiment's layout.

    ``fit_window`` — the Scanpath view's own figure (single, comparison,
    replay) — sizes it instead to the window's height left under its top once
    the subtab bar below it is kept on screen, so Export is a click away
    without scrolling; down to `_FIT_WINDOW_MIN_PX`, below which it scrolls.
    Arc saccades' room above the screen (`plots.ARC_HEADROOM_META`) is left
    out of that height: it grows the figure past the room, pushing the bar
    down, rather than drawing the screen smaller.

    **Zoom** rides on the same transform: the fit scale is multiplied by a
    zoom factor (1×–8×) driven by the small toolbar, Ctrl/Cmd + wheel and
    trackpad pinch, with drag-to-pan inside a fixed-height viewport. Plotly's own
    zoom/pan is removed from the modebar and ``dragmode`` is switched off,
    because an axis re-layout leaves markers, fonts and line widths at their
    original pixel sizes — the thing this whole function exists to avoid. Zoom is
    view-only: it never touches the figure, so exports and Share are unaffected.

    ``max_height`` caps the rendered (scaled) height in px — used for the small
    multiples in the *Comparisons* grid, where the figure should also
    shrink to fit a fixed cell height (whichever of width/height binds), and the
    iframe is sized to that cap so panels don't leave a tall band of whitespace.
    Those panels stay zoom-free.

    The modebar's camera saves at the figure's own size and
    `PNG_EXPORT_SCALE` instead of Plotly's 1×, and as ``download_name``.png
    when given — the Scanpath view's figures pass the Export subtab's file name,
    so the camera saves the same PNG. The others keep Plotly's ``newplot.png``.

    ``alt`` names the figure for assistive technology, in place of
    its title; a zoomable figure is also a Tab stop, so the keyboard reaches it
    and its zoom buttons.
    """
    zoomable = max_height is None
    width, height, toolbar = replay_page_box(fig)
    _render_true_scale_plot(
        _true_scale_plot_html(
            fig,
            key=key,
            download_name=download_name,
            zoomable=zoomable,
        ),
        key=key,
        width=width,
        height=height,
        max_height=max_height,
        zoomable=zoomable,
        alt=alt or figure_alt(fig, "Scanpath figure"),
        fit_window=fit_window,
        toolbar=toolbar,
        headroom=_arc_headroom_px(fig) if fit_window else 0,
    )


def _arc_headroom_px(fig: go.Figure) -> int:
    """The px of ``fig``'s height its Arc saccades add above the screen
    (`plots.ARC_HEADROOM_META`), 0 for any other figure."""
    meta = fig.layout.meta
    value = meta.get(ARC_HEADROOM_META) if isinstance(meta, dict) else None
    return int(value) if isinstance(value, int | float) else 0


def _true_scale_plot_html(
    fig: go.Figure,
    *,
    key: str,
    download_name: str | None = None,
    zoomable: bool = True,
    figure_dict: dict[str, Any] | None = None,
) -> str:
    """The figure's own markup for `render_true_scale_chart`: div, config, player.

    The figure the data panel links to (key `DATA_PANEL_PLOT_KEY`) keeps the
    modebar's box and lasso select, which `data_panel` turns into picked rows;
    every other figure drops them.

    Everything but plotly.js itself, which `_render_true_scale_plot` loads on
    every run — so this string is what a replay's cached view keeps.
    ``figure_dict`` is ``fig.to_dict()`` when the caller already has it; it is
    serialized as is, skipping the deep copy `to_html` would make of ``fig``
    (2 s at 2,000 frames). The markup is byte-identical either way.

    The browser reconstructs each displayed replay frame on demand from the
    compact page written by `plots.replay_page`.
    """
    width, height, _toolbar = replay_page_box(
        fig if figure_dict is None else figure_dict
    )
    # An animated replay plays on the wall-clock player, never on Plotly's own
    # queue, which rounds every frame up to whole display ticks (Fine at ×1 would
    # run 25 % slow). The player also starts it on load when autoplay is on, and
    # reads the packed frames on demand. `None` for a static figure.
    page = replay_page(fig if figure_dict is None else figure_dict)
    player_script = None
    if page is not None:
        figure_dict, player_script = page
    config: dict[str, Any] = {
        **PLOTLY_CONFIG,
        "responsive": False,
        "displaylogo": False,
        "toImageButtonOptions": {
            "format": "png",
            "width": width,
            "height": height,
            "scale": PNG_EXPORT_SCALE,
        },
    }
    if download_name:
        config["toImageButtonOptions"]["filename"] = download_name
    config["modeBarButtonsToRemove"] = [
        *(() if key == DATA_PANEL_PLOT_KEY else _SELECT_BUTTONS),
        *(_NATIVE_ZOOM_BUTTONS if zoomable else ()),
    ]
    return cast(
        "str",
        pio.to_html(
            fig if figure_dict is None else figure_dict,
            validate=figure_dict is None,
            include_plotlyjs=False,
            full_html=False,
            config=config,
            div_id=_true_scale_plot_id(key),
            # to_html defaults to auto_play=True, which auto-runs an animated figure on
            # load at Plotly's default frame duration (ignoring the configured playback
            # speed). Start paused so the replay only plays — at the right speed — on
            # the player's clock, by autoplay or ▶ Play. No effect on static figures.
            auto_play=False,
            post_script=player_script,
        ),
    )


def _render_true_scale_plot(
    plot_html: str,
    *,
    key: str,
    width: int,
    height: int,
    max_height: int | None = None,
    zoomable: bool = True,
    alt: str | None = None,
    fit_window: bool = False,
    toolbar: int = 0,
    headroom: int = 0,
) -> None:
    """Embed `_true_scale_plot_html`'s markup in the true-scale iframe.

    ``width`` / ``height`` are the figure's on the page, ``toolbar`` its
    replay toolbar's height (`plots.replay_page_box`) and ``headroom`` the px
    at its top that fitting the window leaves out (`_true_scale_html`)."""
    # The installed plotly's own plotly.min.js, served by this app's server —
    # not cdn.plot.ly, so the figure draws offline too.
    html, iframe_height = _true_scale_html(
        plotlyjs_script() + plot_html,
        key=key,
        width=width,
        height=height,
        max_height=max_height,
        zoomable=zoomable,
        fit_window=fit_window,
        toolbar=toolbar,
        headroom=headroom,
    )
    # Iframe height = full true height (or the cap); the script trims the
    # visible block to the scaled height. A zoomable figure is a Tab stop; the
    # small multiples (`max_height`) stay out of the tab order.
    _embed_html_iframe(html, height=iframe_height, alt=alt, focusable=zoomable)
    # The next figure under this key holds its area at this size.
    loading.record_plot_size(key, width, iframe_height)


def _named_text_id(fixations: pd.DataFrame, words: pd.DataFrame) -> str | None:
    """`metadata.trial_text_id` of one reading, or ``None`` when neither table
    names a text: a trial-id fallback is no text (`data.text_column`)."""
    if text_column(fixations) is None and text_column(words) is None:
        return None
    return _metadata_mod.trial_text_id(fixations, words)


def _different_texts_note(
    text_a: str | None, text_b: str | None, *, word_axis: bool = False
) -> str | None:
    """The warning for an **overlay** of readings of two **different texts**.

    ``None`` when they match, or when either side's text id is unknown — a
    dataset without a text column must not be nagged about something it cannot
    answer.

    A split layout gives each reading its own stimulus. An overlay can put
    a fixation from one reading on a word from another.

    ``word_axis`` is an overlay on a reading chart with a word-id axis, which
    draws no boxes but puts word *n* of one text on word *n* of the other.
    """
    if not text_a or not text_b or str(text_a) == str(text_b):
        return None
    if word_axis:
        return (
            f"**A** reads `{text_a}` and **B** reads `{text_b}`. An overlay puts "
            "both on one word axis, so word *n* of one text sits on word *n* of "
            "the other. Separate panels show each reading individually."
        )
    return (
        f"**A** reads `{text_a}` and **B** reads `{text_b}`. "
        "Using one set of word boxes for both can put a fixation on the wrong word."
    )


_MIME_FOR_FORMAT = {
    "PNG": "image/png",
    "SVG": "image/svg+xml",
    "PDF": "application/pdf",
    "TIFF": "image/tiff",
    "HTML": "text/html",
}


#: The formats Plotly.js can save from the figure the browser has already
#: drawn (`Plotly.toImage`, what the modebar's camera does). PDF is not one of
#: them, so it stays on Kaleido.
_BROWSER_IMAGE_FORMATS = ("PNG", "SVG")

_IMAGE_DOWNLOAD_HTML = """
<button type="button" class="sps-image-download"></button>
<div class="sps-image-download-note" role="status"></div>
"""

# Streamlit's secondary button, redrawn from the `--st-*` theme variables so it
# sits beside the st.download_button it replaces for PDF/HTML without a seam.
_IMAGE_DOWNLOAD_CSS = """
:host { display: block; font-family: var(--st-font); }
.sps-image-download {
  display: inline-flex; align-items: center; justify-content: center;
  min-height: 2.5rem; margin: 0; padding: 0.25rem 0.75rem;
  font-family: inherit; font-size: 0.875rem;
  font-weight: var(--st-base-font-weight); line-height: 1.6;
  color: var(--st-text-color); background: var(--st-background-color);
  /* Streamlit lifts a secondary button 2.5 points of lightness off the page,
     which only shows in a dark theme; white stays white. */
  background: hsl(from var(--st-background-color) h s min(l + 2.5, 100));
  border: 1px solid var(--st-border-color); border-radius: var(--st-button-radius);
  cursor: pointer; -webkit-user-select: none; user-select: none;
}
.sps-image-download:hover { border-color: var(--st-primary-color);
  color: var(--st-primary-color); }
.sps-image-download:active { border-color: var(--st-primary-color);
  background: var(--st-primary-color); color: #fff; }
.sps-image-download:focus-visible { outline: none; border-color: var(--st-primary-color);
  box-shadow: 0 0 0 0.2rem color-mix(in srgb, var(--st-primary-color) 50%, transparent); }
.sps-image-download:disabled { cursor: progress; opacity: 0.6; }
.sps-image-download-note { margin-top: 0.35rem; font-size: 0.875rem;
  color: var(--st-red-text-color); }
.sps-image-download-note:empty { display: none; }
"""

_IMAGE_DOWNLOAD_JS = r"""
export default function (component) {
  const { data, parentElement } = component;
  const button = parentElement.querySelector('.sps-image-download');
  const note = parentElement.querySelector('.sps-image-download-note');
  button.textContent = data.label;
  note.textContent = '';

  // `render_true_scale_chart` draws the figure in a same-origin srcdoc
  // iframe whose graph div has a known id, next to that iframe's own Plotly.
  const findPlot = () => {
    for (const frame of document.querySelectorAll('iframe')) {
      try {  // a cross-origin frame (an extension's, a host's) throws here
        const gd = frame.contentDocument && frame.contentDocument.getElementById(data.plot_id);
        const Plotly = gd && frame.contentWindow.Plotly;
        if (Plotly) return { Plotly, gd };
      } catch (err) { /* not ours */ }
    }
    return null;
  };

  // A print width's dpi goes into the PNG header (a `pHYs` chunk after IHDR),
  // as `export.set_png_dpi` does headless, so a layout program places the file
  // at its print size. The pixels are untouched.
  const crc32 = (bytes) => {
    let c = ~0;
    for (const b of bytes) {
      c ^= b;
      for (let k = 0; k < 8; k++) c = (c >>> 1) ^ (0xEDB88320 & -(c & 1));
    }
    return ~c >>> 0;
  };
  const afterHeader = (png, chunk) => {
    const at = 33;  // signature (8) + IHDR (25)
    const out = new Uint8Array(png.length + chunk.length);
    out.set(png.subarray(0, at));
    out.set(chunk, at);
    out.set(png.subarray(at), at + chunk.length);
    return out;
  };
  const withDpi = (png, dpi) => {
    if (!dpi) return png;
    const chunk = new Uint8Array(21);
    const view = new DataView(chunk.buffer);
    const ppm = Math.round(dpi / 0.0254);
    view.setUint32(0, 9);
    chunk.set([0x70, 0x48, 0x59, 0x73], 4);  // "pHYs"
    view.setUint32(8, ppm);
    view.setUint32(12, ppm);
    chunk[16] = 1;  // pixels per metre
    view.setUint32(17, crc32(chunk.subarray(4, 17)));
    return afterHeader(png, chunk);
  };
  // The citation, as `file_citation` writes it into every file the server
  // draws: PNG text chunks and an SVG <metadata> element, built in Python and
  // spliced in as they are.
  const fromBase64 = (text) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0));
  const withCitation = (png) =>
    data.png_citation ? afterHeader(png, fromBase64(data.png_citation)) : png;
  const svgWithCitation = (svg) => data.svg_citation
    ? svg.replace(/<svg\b[^>]*>/, (root) => root + data.svg_citation)
    : svg;

  // Reassigned, not added: Streamlit reuses the component across reruns.
  button.onclick = async () => {
    const plot = findPlot();
    if (!plot) {
      note.textContent = 'The figure is still being drawn. Try again in a moment.';
      return;
    }
    button.disabled = true;
    note.textContent = '';
    try {
      // `imageDataOnly` hands back the SVG markup or the PNG's base64 rather
      // than a data URL, so neither is percent-encoded only to be decoded again.
      // With the selection marked, when exports include it (`data_panel`).
      const marks = window.__spsDataLink;
      const figure = marks && marks.marked ? marks.marked(plot.gd) : plot.gd;
      const image = await plot.Plotly.toImage(figure, {
        format: data.format, width: data.width, height: data.height, scale: data.scale,
        imageDataOnly: true,
      });
      const blob = data.format === 'svg'
        ? new Blob([svgWithCitation(image)], { type: 'image/svg+xml;charset=utf-8' })
        : new Blob([withCitation(withDpi(fromBase64(image), data.dpi))],
                   { type: 'image/png' });
      const href = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = href;
      link.download = data.filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(href), 60000);
    } catch (err) {
      note.textContent = `Couldn't save the ${data.format.toUpperCase()} (${(err && err.message) || err}). Try again, or choose HTML.`;
    } finally {
      button.disabled = false;
    }
  };
}
"""


def _image_download_component() -> ComponentRenderer:
    """Register once per script run (the v2 registry is run-scoped in AppTest)."""
    return st.components.v2.component(
        "scanpath_image_download",
        html=_IMAGE_DOWNLOAD_HTML,
        css=_IMAGE_DOWNLOAD_CSS,
        js=_IMAGE_DOWNLOAD_JS,
    )


def _print_size_setting() -> dict[str, Any]:
    """Export → Current figure's print size: ``width`` (``None``
    for the screen size), its ``unit`` and ``dpi`` — the settings file's
    ``export`` section, read by `url_state._restore_plot_config`."""
    ss = st.session_state
    width = ss.get(EXPORT_FIGURE_WIDTH)
    return {
        "width": float(width) if width else None,
        "unit": ss.get(EXPORT_FIGURE_WIDTH_UNIT) or "mm",
        "dpi": int(ss.get(EXPORT_FIGURE_DPI) or DEFAULT_PRINT_DPI),
    }


def _png_scale(figure_width: int) -> float:
    """The PNG's ``scale``: the print width at its dpi, else the screen size at
    `PNG_EXPORT_SCALE`."""
    size = _print_size_setting()
    if not size["width"]:
        return PNG_EXPORT_SCALE
    return print_scale(figure_width, size["width"], size["unit"], size["dpi"])


def _render_print_size() -> None:
    """Width (mm or in) + DPI for PNG or TIFF. A blank width writes the figure at
    three times its screen size."""
    ss = st.session_state
    ss.setdefault(EXPORT_FIGURE_WIDTH, None)
    ss.setdefault(EXPORT_FIGURE_WIDTH_UNIT, "mm")
    ss.setdefault(EXPORT_FIGURE_DPI, DEFAULT_PRINT_DPI)
    label_col, field_col = st.columns(
        [PANEL_LABEL_W, 1.0 - PANEL_LABEL_W], gap=LABEL_GAP, vertical_alignment="center"
    )
    width_help = (
        "The image's print width. Leave it blank for three times the size on screen."
    )
    row_label(label_col, "Width", width_help)
    width_col, unit_col = field_col.columns([3, 2], vertical_alignment="center")
    edit_model(
        width_col.number_input,
        "Width",
        value=None,
        min_value=1.0,
        max_value=2000.0,
        step=1.0,
        placeholder=f"{PNG_EXPORT_SCALE}× screen size",
        key=EXPORT_FIGURE_WIDTH,
        help=width_help,
        label_visibility="collapsed",
    )
    edit_model(
        unit_col.segmented_control,
        "Width unit",
        options=["mm", "in"],
        key=EXPORT_FIGURE_WIDTH_UNIT,
        label_visibility="collapsed",
    )
    if not ss.get(EXPORT_FIGURE_WIDTH_UNIT):
        ss[EXPORT_FIGURE_WIDTH_UNIT] = "mm"  # a deselected segment
    panel_field(
        st,
        "number_input",
        "DPI",
        min_value=50,
        max_value=2400,
        step=50,
        model_key=EXPORT_FIGURE_DPI,
        disabled=not ss.get(EXPORT_FIGURE_WIDTH),
        help="Set a print width to choose the image resolution in pixels per inch.",
    )


def _render_save_plot_button(
    fig: go.Figure,
    *,
    canvas_width: int,
    canvas_height: int,
    slug: str,
    key_prefix: str,
    plot_key: str = "single",
) -> None:
    """Download the currently displayed figure in one click.

    PNG and SVG are saved by the browser from the plot already on screen
    (``plot_key`` names its `render_true_scale_chart`), the way the modebar's
    camera saves one — instantly, and with no Chrome needed on the server. The
    image is the reader's browser's own drawing of the figure, so it is what they
    see; it can differ from Kaleido's (the API, the CLI and the bundles) wherever
    the fonts differ, or the browser is not Chromium-based.

    PDF, TIFF and HTML use a `st.download_button` whose ``data`` is a callable
    (`_figure_download_data`), which Streamlit runs only when the button is
    pressed — on a worker thread, with a spinner on the button — rather than on
    every rerun.
    Width/height come from the figure's own layout so stacked / multi-panel
    figures save at their on-screen size.
    """
    if fig is None:
        return
    file_stem = f"scanpath_{_safe_filename(slug)}"
    # `label | field` rows: this is a full-width subtab, so there is room for
    # the label column.
    fmt = panel_field(
        st,
        "segmented_control",
        "Download format",
        options=["PNG", "SVG", "PDF", "TIFF", "HTML"],
        default="PNG",
        required=True,
        model_key=f"{key_prefix}_save_format",
        help="PNG and TIFF are pixel images. SVG and PDF keep lines sharp when resized. "
        "HTML keeps the plot interactive. PDF and TIFF require Chrome, Chromium or Edge.",
    )

    fig_width = int(fig.layout.width or canvas_width)
    fig_height = int(fig.layout.height or canvas_height)
    if fmt in ("PNG", "TIFF"):
        size, dimensions = st.columns([3, 2], vertical_alignment="top")
        with size.expander("Print size and resolution"):
            _render_print_size()
        scale = _png_scale(fig_width)
        dimensions.caption(
            f"{fmt} · {round(fig_width * scale):,} × {round(fig_height * scale):,} px"
        )
    if fmt in _BROWSER_IMAGE_FORMATS:
        _image_download_component()(
            key=f"{key_prefix}_save_image",
            data={
                "plot_id": _true_scale_plot_id(plot_key),
                "format": fmt.lower(),
                "filename": f"{file_stem}.{fmt.lower()}",
                "width": fig_width,
                "height": fig_height,
                "scale": _png_scale(fig_width) if fmt == "PNG" else 1,
                # Only a set print width has a dpi to record.
                "dpi": _print_size_setting()["dpi"]
                if fmt == "PNG" and _print_size_setting()["width"]
                else None,
                "label": f"⬇ Download {fmt}",
                # The citation every server-drawn file carries, for the browser
                # to write into this one (`file_citation`).
                "png_citation": base64.b64encode(png_text_chunks()).decode()
                if fmt == "PNG"
                else None,
                "svg_citation": svg_metadata() if fmt == "SVG" else None,
            },
            height="content",
        )
        return

    # Pre-flight: a render that fails on the worker thread can only
    # surface as Streamlit's generic "Failed to generate file for download" —
    # nothing it raises reaches the page — so the one failure we can predict is
    # said up front, with the fix and the browser-free HTML fallback.
    if fmt == "HTML":
        _render_html_files_choice()
    if (
        fmt == "TIFF"
        and fig_width * fig_height * _png_scale(fig_width) ** 2 > MAX_RASTER_PIXELS
    ):
        st.warning(
            "Use a smaller print width or DPI for TIFF, or choose SVG.",
            icon=ICONS["warning"],
        )
        return
    no_browser = fmt in ("PDF", "TIFF") and not chrome_available()
    if no_browser:
        st.warning(
            f"{fmt} export needs Chrome, Chromium or Edge, and none was found. "
            "Choose **PNG**, **SVG** or **HTML** instead; they don't need it.",
            icon=ICONS["warning"],
        )
    st.download_button(
        f"⬇ Download {fmt}",
        data=_figure_download_data(
            fig,
            fmt,
            canvas_width=canvas_width,
            canvas_height=canvas_height,
            self_contained=_html_self_contained(),
        ),
        file_name=f"{file_stem}.{fmt.lower()}",
        mime=_MIME_FOR_FORMAT[fmt],
        key=f"{key_prefix}_save_button",
        # Downloading changes nothing on the page, so it needn't rerun the app.
        on_click="ignore",
        disabled=no_browser,
        help=None
        if fmt == "HTML"
        else f"Draws the {fmt} with Chrome when you click (the first export can "
        "take a few seconds). If it fails, choose **PNG**, **SVG** or **HTML**.",
    )


def _html_self_contained() -> bool:
    """The current figure's *Self-contained HTML* choice
    (`_render_html_files_choice`)."""
    return bool(st.session_state.get(HTML_SELF_CONTAINED_KEY, False))


def _render_html_files_choice() -> None:
    """The current figure's (or replay's) HTML: embed the Plotly library, or
    load it from cdn.plot.ly when the file is opened. Drawn only while HTML is
    the chosen format; the export bundle asks its own (`render_export_options`).
    The scripted surfaces (`save_figure`, `render -o figure.html`) always embed
    it."""
    panel_field(
        st,
        "checkbox",
        "Self-contained HTML (opens offline, larger file)",
        display="Self-contained HTML",
        value=False,
        model_key=HTML_SELF_CONTAINED_KEY,
        help=(
            "Include the plotting library so this HTML file opens offline (adds about"
            " 4.8 MB). Otherwise, an internet connection is needed when you open the "
            "file."
        ),
    )


def _figure_download_data(
    fig: go.Figure,
    fmt: str,
    *,
    canvas_width: int,
    canvas_height: int,
    self_contained: bool = False,
) -> Callable[[], str | bytes]:
    """The zero-argument callable `st.download_button` runs on click."""
    if fmt == "HTML":

        def page() -> str:
            return stamp_html(
                fig.to_html(
                    include_plotlyjs=html_plotlyjs(self_contained=self_contained),
                    full_html=True,
                    config={**PLOTLY_CONFIG},
                )
            )

        return page
    if fmt == "TIFF":
        # The download worker has no session. Capture the print settings now.
        size = _print_size_setting()
        width = int(fig.layout.width or canvas_width)
        return partial(
            render_tiff,
            fig,
            width=width,
            height=int(fig.layout.height or canvas_height),
            scale=_png_scale(width),
            dpi=size["dpi"] if size["width"] else None,
        )
    return partial(
        render_static_figure_bytes,
        fig,
        fmt=fmt.lower(),
        width=int(fig.layout.width or canvas_width),
        height=int(fig.layout.height or canvas_height),
        scale=PNG_EXPORT_SCALE if fmt == "PNG" else 1,
    )


def _animation_html(
    fig: go.Figure | dict[str, Any], *, self_contained: bool = False
) -> str:
    """The animation as a standalone HTML page, as `api.save_figure` writes it.

    It replays on the same wall-clock player as the live embed, which also
    autoplays it at the configured speed when asked; Plotly's own
    ``auto_play`` stays off, since it ignores ``frame_duration``. The frames
    travel packed and are rebuilt in the browser. ``fig`` may also be a
    figure's ``to_dict()`` (a replay's cached view), serialized as is.
    ``self_contained`` embeds the Plotly library ahead of the player's script,
    as `api.save_figure` does, so the page replays offline.
    """
    options = dict(
        include_plotlyjs=html_plotlyjs(self_contained=self_contained),
        full_html=True,
        auto_play=False,
        config={**PLOTLY_CONFIG},
    )
    page = replay_page(fig)
    if page is not None:
        # The frames travel packed; the script rebuilds them, then plays.
        figure_dict, script = page
        html = pio.to_html(figure_dict, validate=False, post_script=script, **options)
    else:
        html = pio.to_html(fig, validate=not isinstance(fig, dict), **options)
    return stamp_html(html)


def _render_html_clip_download(replay: _ReplayView, *, file_stem: str) -> None:
    """The replay's interactive HTML download, built when it is clicked."""
    _render_html_files_choice()
    # Built on click, not per rerun — a long replay's HTML runs to
    # megabytes and about a second to serialize.
    st.download_button(
        "⬇ Download HTML",
        data=partial(_replay_page_html, replay, self_contained=_html_self_contained()),
        file_name=f"{file_stem}.html",
        mime="text/html",
        key="anim_export_html",
        on_click="ignore",
        # A saved file has no app server to load plotly.js from, so it embeds
        # it or loads it from the CDN — the *Self-contained HTML* choice just
        # above.
        help="An HTML file you can open in any browser, with the Play button "
        "and slider. Tick *Self-contained HTML* above to open it offline.",
    )


def _clip_frame_cap(n_frames: int) -> int | None:
    """The clip's frame cap: offered past `EXPORT_FRAME_CAP` frames, None when
    not offered or unticked."""
    # The label column is one ellipsized line, so the sentence this checkbox used
    # as its label becomes its hover and the column carries the short name.
    if n_frames > EXPORT_FRAME_CAP and panel_field(
        st,
        "checkbox",
        f"Limit to {EXPORT_FRAME_CAP} frames for a faster render",
        display="Frame cap",
        value=True,
        model_key="anim_export_limit",
        help=f"Render at most {EXPORT_FRAME_CAP} frames, so the export is quicker. "
        "The clip lasts as long as before; each kept frame is held a little "
        "longer.",
    ):
        return EXPORT_FRAME_CAP
    return None


def _render_clip_note(
    n_frames: int, *, clip_s: float, render_frames: int, fmt: str
) -> None:
    """The clip's frame count, length and render-time estimate."""
    est_s = render_frames * RENDER_S_PER_FRAME + RENDER_START_S
    note = f"{n_frames} frames · clip ≈ {clip_s:.1f}s · ~{est_s:.0f}s to render"
    if render_frames != n_frames:
        note += f" ({render_frames} frames rendered)"
    st.caption(note)
    if fmt == "GIF":
        st.caption(
            "GIF files are large for long readings. Choose MP4 or a lower "
            "resolution for a smaller file."
        )


def _clip_progress_caption(status: ExportStatus) -> str:
    elapsed = f" · {status.elapsed_s:.1f}s" if status.elapsed_s else ""
    return f"Rendering frame {status.completed}/{status.total}{elapsed}"


class _ClipRender(NamedTuple):
    """One GIF/MP4 render's choices and the signature its bytes are cached under."""

    fmt: str
    frame_ms: float | None
    scale: float
    max_frames: int | None
    sig: str


def _render_clip(
    replay: _ReplayView, clip: _ClipRender, slot: DeltaGenerator
) -> dict[str, Any] | None:
    """Render and cache the clip, returning None if the export failed."""
    slot.status("Preparing replay export…")
    progress = export_ui.ExportIndicator(slot, _clip_progress_caption)
    fmt = clip.fmt
    try:
        data = export_animation(
            replay_figure(replay.figure_dict()),
            fmt=fmt.lower(),
            frame_duration_ms=clip.frame_ms,
            scale=float(clip.scale),
            max_frames=clip.max_frames,
            status_callback=progress.update,
        )
    except AnimationExportError as exc:
        # An over-budget GIF is refused before Chrome starts, and its
        # message already says what to change — the browser advice would not.
        slot.warning(
            f"Could not render {fmt}: {exc}"
            if isinstance(exc, AnimationBudgetError)
            else f"Could not render {fmt}: {exc}\n\n"
            "GIF and MP4 are drawn frame by frame with Chrome, Chromium or "
            "Edge. If one is installed and this still fails, choose **HTML** "
            "above, which doesn't need Chrome."
        )
        st.session_state.pop("_anim_export_cache", None)
        return None
    cache = {"sig": clip.sig, "data": data, "elapsed_s": progress.elapsed_s}
    st.session_state["_anim_export_cache"] = cache
    return cache


def _render_clip_download(
    data: bytes, *, fmt: str, file_stem: str, elapsed_s: float
) -> None:
    """The rendered clip's ready note and download button."""
    size = len(data)
    size_label = (
        f"{size / 1_048_576:.1f} MB" if size >= 1_048_576 else f"{size / 1024:.0f} KB"
    )
    elapsed = f" · exported in {elapsed_s:.1f}s" if elapsed_s else ""
    st.success(f"{fmt} ready · {size_label}{elapsed}")
    st.download_button(
        f"⬇ Download {fmt} ({size_label})",
        data=data,
        file_name=f"{file_stem}.{fmt.lower()}",
        mime=mime_for(fmt.lower()),
        key="anim_export_download",
    )


def _render_animation_export(replay: _ReplayView, *, file_stem: str) -> None:
    """Export the animated scanpath as interactive HTML or a rasterized GIF/MP4.

    HTML is one click (no browser needed to generate, keeps interactivity). GIF and
    MP4 rasterize every frame through Kaleido (headless Chrome) — too slow to run on
    every rerun — so they follow a Render-then-download pattern, with a progress
    bar and a result cached in session state so the download button survives
    reruns (and a re-render isn't needed unless an option changes). The clip
    lasts what the on-screen replay does — the quoted playback time, spread evenly
    over its frames (fewer of them when the replay is faster than the format can
    show).

    A rerun reads only the cached view's frame count, clip length, size
    and signature; the figure itself is unpickled — 9 s at 2,000 frames — by the
    click that exports it.
    """
    n_frames = replay.n_frames
    fmt = panel_field(
        st,
        "segmented_control",
        "Download format",
        options=["HTML", "GIF", "MP4"],
        default="HTML",
        required=True,
        model_key="anim_export_format",
        help=(
            "HTML opens in your browser with interactive playback controls. GIF and "
            "MP4 are clips for slides and talks; creating them requires Chrome, "
            "Chromium or Edge. MP4 usually produces smaller files than GIF."
        ),
    )

    if fmt == "HTML":
        st.caption(
            "HTML keeps the playback controls. Choose GIF or MP4 for a clip to use in slides."
        )
        _render_html_clip_download(replay, file_stem=file_stem)
        return

    if n_frames == 0:
        st.info("This replay has no frames, so there is nothing to export.")
        return

    # Pre-flight: GIF/MP4 need Chrome — warn before the user waits on a
    # render that can only fail, and point at the fix + the browser-free HTML.
    if not chrome_available():
        st.warning(
            f"{fmt} export can't run here. {CHROME_INSTALL_HINT}", icon=ICONS["warning"]
        )

    # The figure's own clock, so the clip lasts exactly what its replay
    # does — also when the Hide flags drop fixations, which the builder does.
    frame_ms = cast("float", replay.clip_frame_ms)
    clip_s = frame_ms * n_frames / 1000.0

    scale = panel_field(
        st,
        "select_slider",
        "Resolution",
        options=[0.5, 0.75, 1.0, 1.5, 2.0],
        value=1.0,
        format_func=lambda s: f"{s:g}×",
        model_key="anim_export_scale",
        help=(
            "At 1×, the export matches the on-screen size. Lower values make smaller "
            "files and export faster; higher values make sharper images and larger "
            "files."
        ),
    )

    max_frames = _clip_frame_cap(n_frames)

    # A replay faster than the format can show renders fewer frames.
    render_frames = clip_frame_count(n_frames, frame_ms, fmt, max_frames)
    _render_clip_note(n_frames, clip_s=clip_s, render_frames=render_frames, fmt=fmt)

    # Re-render only when an output-affecting input changes; otherwise reuse the
    # cached bytes so the download button persists across reruns. The replay's
    # signature covers every visual choice that feeds the clip — trial, playback
    # speed, saccades/order/marker-size/background, true-to-scale text, labels —
    # so toggling any of them invalidates a stale render instead of serving the
    # previous bytes. It is built from those inputs, not from the figure's JSON,
    # which costs 12 s to write at 2,000 frames. `scale`/`max_frames`
    # are export-only (not in the figure), so they're keyed separately.
    sig = export_signature(
        replay.signature,
        fmt=fmt,
        width=replay.width,
        height=replay.height,
        scale=float(scale),
        exporter_version=(
            f"{EXPORTER_VERSION}:animation:{file_stem}:{max_frames}:{frame_ms:.12g}"
        ),
    )
    cache = st.session_state.get("_anim_export_cache")
    if cache and cache.get("sig") != sig:
        st.session_state.pop("_anim_export_cache", None)
        cache = None

    render = st.button(
        f"Render {fmt}",
        key="anim_export_generate",
        help="Draws each frame with Chrome; the download appears once it's ready.",
    )
    # A new render replaces the previous clip's ready note and download together.
    slot = st.empty()
    if render:
        cache = _render_clip(
            replay, _ClipRender(fmt, frame_ms, float(scale), max_frames, sig), slot
        )

    if cache and cache.get("sig") == sig:
        with slot.container():
            _render_clip_download(
                cache["data"],
                fmt=fmt,
                file_stem=file_stem,
                elapsed_s=cache.get("elapsed_s", 0.0),
            )


def _fix_window_note(
    window_a: Sequence[int] | None,
    full_a: Sequence[int] | None,
    window_b: Sequence[int] | None = None,
    full_b: Sequence[int] | None = None,
    *,
    essentials: bool = False,
) -> str:
    """Say so when an index window hides some of a trial's fixations.

    The window lives in the Filters & highlights popover, out of sight, so without
    this a figure missing most of its fixations would give no hint why.
    ``window_b`` / ``full_b`` only while comparing.
    """

    def _cut(window: Sequence[int] | None, full: Sequence[int] | None) -> str | None:
        if window is None or full is None or tuple(window) == tuple(full):
            return None
        lo, hi = (int(v) for v in window)
        shown = f"fixation {lo}" if lo == hi else f"fixations {lo}–{hi}"
        return f"{shown} of {int(full[0])}–{int(full[1])}"

    a, b = _cut(window_a, full_a), _cut(window_b, full_b)
    if not a and not b:
        return ""
    if b is None:
        what = f"Showing only {a}" if window_b is None else f"Scanpath A shows {a}"
    elif a is None:
        what = f"Scanpath B shows {b}"
    else:
        what = f"Scanpath A shows {a}, and B shows {b}"
    action = "Switch to Full to change it" if essentials else "Change it"
    return f"{what}. {action} with **Index range** in Filters & highlights."


def _slice_fix_range(
    fix: pd.DataFrame, fix_range: Sequence[int] | None
) -> pd.DataFrame:
    """Keep only fixations whose 1-based ``order_in_trial`` is within ``fix_range``.

    ``fix_range`` is the single-trial fixation-index window — a
    ``(start, end)`` tuple, or ``None`` for the full trial. Applied only to the
    frame feeding the figure / animation / comparison builders (and thus the
    Current-figure export, which round-trips the on-screen figure), so the chips,
    panels and bulk multi-trial export keep the complete trial. A ``None`` window
    or a frame without ``order_in_trial`` returns the very same frame **object**,
    like `_drift_corrected`'s no-op path — the caller passes the result straight
    to the builders, so identity is what keeps the untouched default free of a
    boolean-mask copy and its cache keys byte-identical.

    The **untouched slider** is a `None` window here only because the call site
    tests it against the trial's own full range first; do not re-derive that
    range in here. `render_single_trial_tab` already computes it as
    ``full_fix_range`` — from the *unsliced* frame, which is also what the Share
    link's writer publishes — and a length-based shortcut would be wrong anyway:
    on a multipart trial ``order_in_trial`` is parent-global, so a later screen
    runs 509-578 and its full window does not start at 1."""
    if (
        isinstance(fix_range, (tuple, list))
        and len(fix_range) == 2
        and fix is not None
        and not fix.empty
        and "order_in_trial" in fix.columns
    ):
        lo, hi = fix_range
        return chart_axes.fixation_window(fix, lo, hi)
    return fix


def _drift_corrected(
    fix: pd.DataFrame, words: pd.DataFrame, algorithm: str | None
) -> pd.DataFrame:
    """Vertical drift correction for one scanpath, or a true no-op.

    Returns the very same frame **object** whenever no algorithm is selected
    (``None`` / ``"Off"`` — the default), or when there is nothing to correct
    (empty fixations or empty words). That identity matters: the caller uses
    ``result is fix`` to tell "corrected" from "untouched", and it guarantees the
    default path costs nothing and leaves every figure / cache key byte-identical.

    Otherwise :func:`alignment.correct` snaps each fixation's ``y`` to its
    assigned text line and a *copy* comes back — ``fix`` is never mutated, so the
    raw frame stays available for the connector layer and the panels."""
    if (
        not algorithm
        or str(algorithm) == "Off"
        or fix is None
        or fix.empty
        or words is None
        or words.empty
    ):
        return fix
    corrected, _ = alignment.correct(fix, words, method=str(algorithm).lower())
    return corrected


def _publish_snippet_state(
    mode: Mode,
    figure_settings: dict[str, Any],
    viz_settings: dict[str, Any],
    *,
    participant: str,
    trial: str,
    screen: str | None,
    canvas: tuple[int, int],
    base_font_size: int,
    font_family: str,
    title: str,
    caption: str,
    playback_speed: float,
    compare: Comparison | None,
    declared_font_family: str | None = None,
    full_fix_range: tuple[int, int] | None = None,
    fixation_index_range_b: tuple[int, int] | None = None,
    own_pages: dict[str, Any] | None = None,
) -> None:
    """Park the state the Share subtab's code snippet is written from.

    Published from the render path rather than re-read from the widgets, so the
    snippet is a serializer over the **figure's own input** — the same reason
    `_share_selection` is written here and not rebuilt inside the Share panel.
    A separate emitter reading `session_state` a second time could drift from
    the figure.

    ``full_fix_range`` is the trial's own ``(first, last)`` fixation index, and
    is what tells the fixation-index window apart from *no window*: the slider
    defaults to the whole trial the instant there are two fixations, so without
    it an untouched figure would publish ``fixation_index_range=(1, 154)`` and both
    code forms would write a window nobody had chosen.

    ``own_pages`` is each reading's own stimulus page by image slot, so
    a page drawn unmoved is written as ``show_stimulus_image=True``; the
    branches that draw B's page add it (`_amend_snippet_own_pages`).
    """
    window = viz_settings.get("fixation_index_range")
    if window and full_fix_range and tuple(window) == tuple(full_fix_range):
        window = None
    st.session_state[SNIPPET_STATE_KEY] = ViewRequest(
        mode=mode,
        settings=snippet_settings_at_api_defaults(figure_settings),
        participant=str(participant),
        trial=str(trial),
        screen=None if screen is None else str(screen),
        canvas=(int(canvas[0]), int(canvas[1])),
        base_font_size=int(base_font_size),
        font_family=str(font_family),
        declared_font_family=declared_font_family,
        title=title,
        caption=caption,
        fixation_index_range=window,
        eye=st.session_state.get(SINGLE_EYE) if eye_chosen() else None,
        fixation_index_range_b=fixation_index_range_b if compare is not None else None,
        # "Off" is the rail's word for no correction; the API's is None.
        drift_correction=(
            None
            if str(viz_settings.get("align_algorithm", "Off")) == "Off"
            else str(viz_settings["align_algorithm"])
        ),
        drift_connectors=bool(viz_settings.get("align_connectors")),
        # The rail's choice, not the reasons it resolved to: `illustration_reasons`
        # is derived, so a snippet that carried only that would re-derive at
        # "auto" and disagree with a figure whose disclosure was forced on/off.
        illustration_label=str(viz_settings.get("illustration_label", "Auto")).lower(),
        playback_speed=float(playback_speed or 1.0),
        autoplay=bool(viz_settings.get("anim_autoplay", True)),
        compare=compare,
        own_pages=dict(own_pages or {}),
    )


def _amend_snippet_own_pages(pages: dict[str, Any]) -> None:
    """Record the own page of each image slot a branch fills with B's:
    a split comparison's ``"_b"``, and ``""`` when an overlay or co-animation
    draws B's text — see `_publish_snippet_state`."""
    state = st.session_state.get(SNIPPET_STATE_KEY)
    if state is None:
        return
    st.session_state[SNIPPET_STATE_KEY] = replace(
        state, own_pages={**state.own_pages, **pages}
    )


def _amend_snippet_settings(settings: FigureSettings) -> None:
    """Correct the published snippet's settings to the ones the figure used.

    `_publish_snippet_state` runs above the three render branches and carries
    `build_figure_settings`'s dict, but each branch then layers its own
    `with_overrides(...)` on top — the comparison's per-scanpath `style_a` /
    `style_b` / `show_legend` / `trial_labels`, the animation's frame budget —
    and *those* are what the figure is actually built from. `figure_kwargs`
    skips any key the published dict never carried, so without this the snippet
    would silently reproduce them at their defaults: a Compare figure
    hand-coloured in the rail would come back in the stock palette.

    Only keys the chosen builder accepts are merged, so this cannot widen the
    published dict into something `api` would reject. That `name in known`
    clause is also what keeps `words_b` / `fixations_b` out: they are
    `figure_options("animation")` entries but not ``FigureSettings`` fields, so
    without it every rerun of a two-reading animation would park two full trial
    frames in session state.

    The merge is normalized through :func:`snippet_settings_at_api_defaults`
    for the same reason the publish is — the built ``FigureSettings`` carries
    the *materialized* `fixation_flags` / `saccade_type_colors`, so without it
    this step would put straight back what the publish had just normalized away.
    ``UNPUBLISHED_SETTINGS`` is dropped for the mirror-image reason:
    `connector_y` is a builder keyword *and* a ``FigureSettings``
    field, so it passes both filters above, but it is one float per fixation
    that `code_snippet` is guaranteed never to emit.
    """
    state = st.session_state.get(SNIPPET_STATE_KEY)
    if state is None:
        return
    known = {field.name for field in dataclass_fields(type(settings))}
    merged = {
        name: value
        for name, value in state.settings.items()
        if name not in UNPUBLISHED_SETTINGS
    }
    merged.update(
        {
            name: getattr(settings, name)
            for name in figure_options(state.mode.builder)
            if name in known and name not in UNPUBLISHED_SETTINGS
        }
    )
    st.session_state[SNIPPET_STATE_KEY] = replace(
        state, settings=snippet_settings_at_api_defaults(merged)
    )


def _amend_snippet_title_caption(
    title: str, caption: str, *, replay_frames: int = 0
) -> None:
    """Correct the published snippet's title/caption to what the figure carries.

    `_publish_snippet_state` runs *above* the three render branches (so a trial
    that draws nothing still gets a snippet), but the branches render the
    pattern against different context — the comparison path passes a
    `compare_row` and the unsliced trial, the animation path passes no
    `combo_row`. Rendering it once, context-free, would give a snippet whose
    `title=` disagrees with the figure — `{participant_id_b}` resolves to `""` in
    Compare mode. `_apply_title_caption` is the one place that knows the final
    text, so it hands it back here.
    """
    state = st.session_state.get(SNIPPET_STATE_KEY)
    if state is None:
        return
    st.session_state[SNIPPET_STATE_KEY] = replace(
        state, title=title, caption=caption, replay_frames=replay_frames
    )


def _amend_snippet_extra_labels(
    metas: Sequence[dict[str, Any]], labels: Sequence[str | None]
) -> None:
    """Give the published snippet C's and D's legend names as the figure
    drew them."""
    state = st.session_state.get(SNIPPET_STATE_KEY)
    if state is None or state.compare is None:
        return
    named = dict(zip((_extra_index(meta) for meta in metas), labels, strict=True))
    extras = tuple(
        replace(reading, label=named.get(reading.slot, reading.label))
        for reading in state.compare.extras
    )
    st.session_state[SNIPPET_STATE_KEY] = replace(
        state, compare=replace(state.compare, extras=extras)
    )


def _amend_snippet_compare_labels(labels: tuple[str, str]) -> None:
    """Correct the published snippet's trace labels to the figure's own.

    The third of the three amenders, and it exists for `_amend_snippet_settings`'s
    reason applied to a value that one cannot carry: the labels are resolved in
    `_render_comparison_figure`, *below* `_publish_snippet_state`, because
    `cmp{idx}_label_pattern` is rendered against each side's own trial
    frames. `compare_scanpaths` takes them as a named `labels=` parameter rather
    than a loose keyword, so `figure_defaults.COMPARISON_FIGURE_PARAMS` subtracts them and
    the settings merge can never see them — without this, a comparison the user
    labelled by hand in the rail would reproduce under the builder's auto labels.
    """
    state = st.session_state.get(SNIPPET_STATE_KEY)
    if state is None or state.compare is None:
        return
    st.session_state[SNIPPET_STATE_KEY] = replace(
        state, compare=replace(state.compare, labels=(str(labels[0]), str(labels[1])))
    )


#: Build inputs that name an image file the figure embeds (`plots._image_to_data_uri`).
_IMAGE_PATH_INPUTS = frozenset(
    {"stimulus_image", "stimulus_image_b", "stimulus_images_extra"}
)


def _file_version(path: str) -> tuple[int, int, int, int] | None:
    """The file at ``path`` as of now, or ``None`` when there is none: what
    tells a file replaced at the same path apart. The inode changes when a new
    file is renamed over the old one, and the change time on every write,
    including a copy that keeps the old modification time and size."""
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _page_key(value: object) -> object:
    """A page path as a figure key holds it: with the file's version, so a
    page re-exported at the same path is a new key. C's and D's pages come as a
    tuple of them."""
    if isinstance(value, (list, tuple)):
        return tuple(_page_key(item) for item in value)
    if isinstance(value, str) and not value.startswith("data:"):
        return (value, _file_version(value))
    return value


def _figure_input_key(
    words: pd.DataFrame, fixations: pd.DataFrame, build_kwargs: dict[str, Any]
) -> tuple[Any, ...]:
    """Complete, hashable cache key for a single-trial scanpath figure.

    Auto-derived from *all* build inputs — the frame fingerprints plus every
    kwarg — so changing any setting busts the cache. Deriving it mechanically
    (rather than listing settings by hand) means it can't drift out of sync with
    the figure builder and show a stale plot."""
    parts = [
        ("__words__", frame_fingerprint(words)),
        ("__fixations__", frame_fingerprint(fixations)),
    ]
    for k in sorted(build_kwargs):
        v = build_kwargs[k]
        if k in _IMAGE_PATH_INPUTS:
            # The figure embeds the page's bytes, so a page re-exported over
            # the old one at the same path must build a new figure.
            parts.append((k, _page_key(v)))
        elif isinstance(v, pd.DataFrame):
            parts.append((k, frame_fingerprint(v)))
            if "_gaze_time_bounds" in v.attrs:
                parts.append((k, v.attrs["_gaze_time_bounds"]))
                parts.append((k, v.attrs.get("_gaze_screen", False)))
                parts.append((k, v.attrs.get("_gaze_identity")))
                # Tracking-loss timestamps may differ even for identical coordinates.
                parts.append((k, v.attrs.get("_gaze_missing_digest")))
        elif isinstance(v, dict):
            # `repr`, not `str`: `{1: …}` and `{"1": …}` must not share a key.
            parts.append((k, tuple(sorted((repr(a), repr(b)) for a, b in v.items()))))
        elif isinstance(v, (list, tuple)):
            parts.append((k, tuple(_key_entry(item) for item in v)))
        else:
            parts.append((k, _key_entry(v)))
    return tuple(parts)


def _key_entry(value: object) -> object:
    """One value of a figure key, hashable: a frame by its fingerprint, a
    dict by its sorted items (C's and D's frames and styles sit in tuples)."""
    if isinstance(value, pd.DataFrame):
        return frame_fingerprint(value)
    if isinstance(value, dict):
        return tuple(sorted((repr(a), repr(b)) for a, b in value.items()))
    try:
        hash(value)
    except TypeError:
        return str(value)
    return value


@st.cache_data(show_spinner=False, max_entries=16)
def _c_category_vocabulary(
    column: str,
    _fixations: pd.DataFrame | None,
    _fixations_b: pd.DataFrame | None,
    frame_keys: tuple[FrameKey | None, ...],  # noqa: ARG001 — the cache key
) -> tuple[str, ...] | None:
    """`plots.category_vocabulary`, cached on the frames' fingerprints."""
    return category_vocabulary(column, _fixations, _fixations_b)


def _dataset_color_categories(
    color_by: str | None,
    fixations: pd.DataFrame | None,
    fixations_b: pd.DataFrame | None = None,
) -> tuple[str, ...] | None:
    """`FigureSettings.color_categories` for a figure coloured by ``color_by``:
    every label it takes in the whole dataset's ``fixations`` — unfiltered, so a
    trial filter moves no colour — and in a second dataset's for Compare."""
    if not color_by or color_by in (UNIFORM_COLOR_FIELD, "line"):
        return None
    return _c_category_vocabulary(
        str(color_by),
        fixations,
        fixations_b,
        tuple(
            None if frame is None else frame_fingerprint(frame)
            for frame in (fixations, fixations_b)
        ),
    )


@st.cache_data(show_spinner=False, max_entries=32)
def _cached_scanpath_figure(
    _words: pd.DataFrame,
    _fixations: pd.DataFrame,
    _settings: FigureSettings,
    _raw_gaze: pd.DataFrame | None,
    fig_key: tuple[Any, ...],  # noqa: ARG001 — the cache key
) -> go.Figure:
    """Build + cache a static single-trial scanpath figure.

    Frames and settings are passed un-hashed; ``fig_key`` (from
    ``_figure_input_key``) is the cache key, so a rerun with the same trial and
    settings reuses the figure instead of rebuilding all its traces/shapes.
    The cache is shared by every session of the server, so it keeps the most
    recent 32 figures, not every trial and setting ever drawn."""
    # The single most expensive thing a rerun can do, and invisible from
    # outside — a cache hit and a miss look identical on screen. The line only
    # appears on a miss, which is what makes it worth reading.
    with timed(
        "build scanpath figure (cache miss)",
        words=len(_words),
        fixations=len(_fixations),
    ):
        return make_scanpath_figure(
            _words, _fixations, settings=_settings, raw_gaze=_raw_gaze
        )


def _comparison_figure_key(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    settings: FigureSettings,
    raw_gaze: pd.DataFrame | None,
    trials: tuple[Any, ...],
) -> tuple[Any, ...]:
    """Cache key for a comparison figure: both readings' frames, the two
    trials, the samples, and every field of its settings. Every field, not the
    comparison's own options: its layout, both styles, B's screen and page and
    the per-render overrides all live in the settings."""
    inputs = {
        field.name: getattr(settings, field.name)
        for field in dataclass_fields(settings)
    }
    return _figure_input_key(
        words, fixations, {**inputs, "raw_gaze": raw_gaze, "trials": trials}
    )


@st.cache_data(show_spinner=False, max_entries=8)
def _cached_comparison_figure(
    _words: pd.DataFrame,
    _fixations: pd.DataFrame,
    _trials: tuple[Any, ...],
    _settings: FigureSettings,
    _raw_gaze: pd.DataFrame | None,
    fig_key: tuple[Any, ...],  # noqa: ARG001 — the cache key
) -> go.Figure:
    """Build + cache a comparison figure, as `_cached_scanpath_figure` does for
    the static one, so a click that changes nothing in it reuses it."""
    with timed(
        "build comparison figure (cache miss)",
        words=len(_words),
        fixations=len(_fixations),
    ):
        return make_comparison_figure(
            _words,
            _fixations,
            _trials[0],
            _trials[1],
            extra_trials=_trials[2:],
            settings=_settings,
            raw_gaze=_raw_gaze,
        )


@st.cache_data(show_spinner=False, max_entries=48)
def _cached_panel_figure(
    _words: pd.DataFrame,
    _fixations: pd.DataFrame,
    _options: dict[str, Any],
    fig_key: tuple[Any, ...],  # noqa: ARG001 — the cache key
) -> go.Figure:
    """Build + cache one panel of a grid of readings, or Per text's measure on
    the stimulus, as `_cached_scanpath_figure` does for the main figure.
    Enough entries for a few pages of `_GEN_PAGE_SIZE` panels, so paging back
    draws nothing new."""
    with timed(
        "build panel figure (cache miss)",
        words=len(_words),
        fixations=len(_fixations),
    ):
        return make_scanpath_figure(_words, _fixations, **_options)


def panel_figure(
    words: pd.DataFrame, fixations: pd.DataFrame, options: dict[str, Any]
) -> go.Figure:
    """A grid panel's static figure, keyed on its frames and every option."""
    return _cached_panel_figure(
        words,
        fixations,
        options,
        fig_key=_figure_input_key(words, fixations, options),
    )


@st.cache_data(show_spinner=False, max_entries=8)
def _cached_scanpath_animation(
    _words: pd.DataFrame,
    _fixations: pd.DataFrame,
    _settings: FigureSettings,
    _fixations_b: pd.DataFrame | None,
    _words_b: pd.DataFrame | None,
    anim_key: tuple[Any, ...],  # noqa: ARG001 — the cache key
    _raw_gaze: pd.DataFrame | None = None,
    _raw_gaze_b: pd.DataFrame | None = None,
    _fixations_extra: tuple[pd.DataFrame, ...] = (),
    _words_extra: tuple[pd.DataFrame, ...] = (),
) -> tuple[go.Figure, float]:
    """Build + cache the animated scanpath, as ``_cached_scanpath_figure`` does
    for the static one. Returns ``(figure, frame_step_ms)``.

    The compact player stores a trace template and its reading timeline.
    ``anim_key`` is every
    ``FigureSettings`` field plus both scanpaths' fingerprints, so any change that
    reaches the builder still rebuilds — except the playback speed, autoplay and
    the Illustration reasons, which the caller fixes before building:
    the frames depend on none of them, and `set_replay_clock` stamps the real
    speed and autoplay onto the copy each hit returns.
    """
    with timed(
        "build scanpath animation (cache miss)",
        words=len(_words),
        fixations=len(_fixations),
    ):
        return build_scanpath_replay(
            _words,
            _fixations,
            settings=_settings,
            compact=True,
            raw_gaze=_raw_gaze,
            raw_gaze_b=_raw_gaze_b,
            fixations_b=_fixations_b,
            words_b=_words_b,
            fixations_extra=_fixations_extra,
            words_extra=_words_extra,
        )


@dataclass(frozen=True)
class _ReplayView:
    """A replay as a rerun shows it, cheap to take out of the cache.

    A cached `go.Figure` would be unpickled on every hit — plotly re-validates
    every frame, 9 s at 2,000 frames — and `to_html` would then write it into
    the page again, 12 s more. This keeps the embed's markup and
    the finished figure as compressed bytes. Its sole frame holds the final
    coordinates and styles. The HTML player reconstructs each frame using the
    recorded onsets, and a movie requests the complete figure on demand.
    ``signature`` names the clip that figure exports to.
    """

    plot_html_z: bytes
    figure_z: bytes
    width: int
    height: int
    n_frames: int
    #: The figure's height on its page and its toolbar's (`plots.replay_page_box`).
    plot_height: int
    toolbar: int
    clip_frame_ms: float | None
    signature: str

    @classmethod
    def from_figure(
        cls,
        fig: go.Figure,
        *,
        plot_key: str,
        download_name: str | None,
        signature: str,
    ) -> _ReplayView:
        figure_dict = fig.to_dict()
        plot_html = _true_scale_plot_html(
            fig, key=plot_key, download_name=download_name, figure_dict=figure_dict
        )
        _width, plot_height, toolbar = replay_page_box(figure_dict)
        return cls(
            plot_html_z=zlib.compress(plot_html.encode("utf-8"), 1),
            figure_z=zlib.compress(
                pickle.dumps(figure_dict, pickle.HIGHEST_PROTOCOL), 1
            ),
            width=int(fig.layout.width or 900),
            height=int(fig.layout.height or 600),
            n_frames=len((fig.layout.meta or {}).get("scanpath_frame_times_ms", ())),
            plot_height=plot_height,
            toolbar=toolbar,
            clip_frame_ms=animation_clip_frame_ms(fig),
            signature=signature,
        )

    @property
    def plot_html(self) -> str:
        """The embed's markup, as `_true_scale_plot_html` wrote it."""
        return zlib.decompress(self.plot_html_z).decode("utf-8")

    def figure_dict(self) -> dict[str, Any]:
        """The finished replay's ``to_dict()``, unpickled afresh."""
        return pickle.loads(zlib.decompress(self.figure_z))

    def figure(self) -> go.Figure:
        """The finished replay as a figure, every frame expanded — for an
        export, never a rerun."""
        return replay_figure(replay_frames.expand_figure(self.figure_dict()))


@st.cache_data(show_spinner=False, max_entries=8)
def _cached_replay_view(
    clip_inputs: tuple[Hashable, ...],
    *,
    autoplay: bool,  # noqa: ARG001 — the cache key
    plot_key: str,
    download_name: str,
    _finished_figure: Callable[[], Any],
) -> _ReplayView | str:
    """The replay's `_ReplayView`, keyed on everything in the figure.

    ``clip_inputs`` is all that goes into a GIF/MP4 of it — the replay cache's
    own key (its frames), the playback speed, the Illustration reasons, the
    preprocessing report, the title and caption — and it names the clip
    (``signature``). ``autoplay`` reaches only the player, and ``plot_key`` /
    ``download_name`` only the embed; they are here to key the markup. On a miss
    ``_finished_figure`` builds the figure, through the replay cache; a hit
    never touches that cache, whose every hit unpickles the whole figure.
    Entries are small: the view is compressed. No spinner — the plot's loading
    card covers the build.
    """
    try:
        figure = _finished_figure()
    except replay_frames.NoWordPlaybackError as exc:
        # An unavailable words-only replay is as stable as a drawable one.
        return str(exc)
    return _ReplayView.from_figure(
        figure,
        plot_key=plot_key,
        download_name=download_name,
        signature=hashlib.sha256(repr(clip_inputs).encode("utf-8")).hexdigest(),
    )


def _replay_page_html(replay: _ReplayView, *, self_contained: bool = False) -> str:
    """The replay's standalone HTML page: `st.download_button` calls this on click.

    Written from the view's dict, so the click never builds a figure.
    """
    return _animation_html(replay.figure_dict(), self_contained=self_contained)


_CMP_SORT_DEFAULT = "Same text, then same participant"


def _order_compare_options(
    options: list[Any],
    choice: str,
    sort_keys: dict[str, pd.Series],
    *,
    descending: bool = False,
) -> list[Any]:
    """Sort comparison candidates with the main trial picker's vocabulary.

    The comparison-specific default preserves ``build_comparison_options``'s
    relation priority: same text, then same participant, then everything else.
    Every other choice comes from ``trial_picker.trial_sort_keys``, alongside its
    normal ``Trial ID`` default.
    """
    if choice == _CMP_SORT_DEFAULT or len(options) < 2:
        return options
    key_series = None if choice == TRIAL_SORT_DEFAULT else sort_keys.get(choice)
    # Per reading, as the sort keys are: two readers' trials of one id
    # each take their own value.
    keys = [reading_key(option[0], option[1]) for option in options]
    ordered = sort_trial_options(
        keys,
        key_series,
        descending=descending if key_series is not None else False,
    )
    rank = {key: idx for idx, key in enumerate(ordered)}
    return [
        option for _, option in sorted(zip(keys, options), key=lambda p: rank[p[0]])
    ]


#: Scanpath B remembered as ``(participant_id, trial_id)``. The picker's
#: own key holds a *label*, which is rebuilt relative to A every run, so it is
#: not a stable name for a trial — see ``_render_compare_selector``.
_COMPARE_IDENTITY_KEY = COMPARE_IDENTITY_STATE_KEY

#: The trial-filter popover's trigger, on A's row and on B's. A funnel,
#: because the control filters the list rather than searching it; Unicode has
#: no funnel emoji, so this is Streamlit's Material icon.
_FILTER_ICON = ICONS["trial_filter"]

#: Key prefix for scanpath B's own filter set. Must be one of
#: ``trial_filters_ui.FILTER_PREFIXES``: that registry is what stops A's
#: "Clear filters" sweeping B's keys along with its own.
_COMPARE_FILTER_PREFIX = "cmp"


def _compare_source_name() -> str | None:
    """The picked comparison dataset, or ``None`` for "This dataset".

    Read straight from the widget key rather than from a loaded source, because
    the rail's ⚙️ Compare options popover renders *before* the picker runs and
    still has to gate the Overlay layout.
    """
    chosen = st.session_state.get(COMPARE_SOURCE_KEY)
    return None if not chosen or chosen == THIS_DATASET else str(chosen)


_COMPARE_SOURCE_RESOLVED_KEY = COMPARE_SOURCE_RESOLVED_KEY


def _compare_source_choices() -> tuple[list[str], dict[str, bool], dict[str, str]]:
    """The **Compare with** options: every dataset scanpath B could come from.

    B's controls are one line, and a line
    has to know how many candidate trials B has before it can pick its grid —
    which means resolving the dataset *before* any of the row's widgets render,
    the same order ``app.main`` resolves A's pool in.

    As in **Select dataset**, a public corpus is offered once its files are
    here, or while scanpath B, C or D is drawn from it (its files deleted since
    it was picked, say), so a pick is never dropped. A link to one that is not
    here says so as it opens (`url_state`).
    """
    picked = {
        st.session_state.get(COMPARE_SOURCE_KEY),
        *(
            st.session_state.get(compare_extra_key(slot, "dataset"))
            for slot in COMPARE_EXTRA_SLOTS
        ),
    }
    options = [
        (name, ready, why)
        for name, ready, why in secondary_dataset_options(
            exclude=current_dataset_token()
        )
        if ready or name in picked
    ]
    ready_by_name = {name: ready for name, ready, _ in options}
    reason_by_name = {name: why for name, _, why in options}
    names = [THIS_DATASET, *(name for name, _, _ in options)]
    if st.session_state.get(COMPARE_SOURCE_KEY) not in names:
        st.session_state[COMPARE_SOURCE_KEY] = THIS_DATASET
    return names, ready_by_name, reason_by_name


def _cancel_compare_source(task_key: tuple[Any, ...]) -> None:
    """Cancel on B's dataset card — compare within A's dataset again."""
    progress.cancel(task_key)
    st.session_state[COMPARE_SOURCE_KEY] = THIS_DATASET
    _forget_waiting_reading()


#: The task Compare's B card was last opened for, held while B's
#: dataset loads and dropped once the card's block completes — the replay's
#: `ANIM_TASK_KEY`, for B. An ``_sps_*`` internal: never on the wire, never in
#: the recovery cache.
COMPARE_TASK_KEY = "_sps_compare_task"


def _claim_compare_task(task_key: tuple[Any, ...]) -> None:
    """Cancel the load a run started for another dataset as B, then remember
    this one's.

    Two corpora never load at once for B either, as for A: once B is another
    dataset, the first is a load nobody is waiting for. The same key — B's own
    load still under way — joins it.
    """
    previous = st.session_state.get(COMPARE_TASK_KEY)
    if previous is not None and tuple(previous) != task_key:
        progress.cancel(tuple(previous))
    st.session_state[COMPARE_TASK_KEY] = task_key


def _dataset_label(token: str) -> str:
    """A dataset as its picker names it (Select Dataset's name)."""
    from scanpath_studio.ui.dataset_registry import dataset_display_name

    return dataset_display_name(token)


def _abandon_compare_task() -> None:
    """This run loads no second dataset for B — "This dataset", a corpus not
    set up yet, or Compare off: stop the one an earlier run left loading
    rather than let it run on for nothing on screen. Compare within
    <A>, the card's own Cancel, cancels its load itself (`_cancel_compare_source`).
    """
    previous = st.session_state.pop(COMPARE_TASK_KEY, None)
    if previous is not None:
        progress.cancel(tuple(previous))


def _release_compare_task(task_key: tuple[Any, ...]) -> None:
    """B's dataset is loaded: nothing of it is left to cancel.

    Only its own key is dropped — a later run may already have claimed another.
    """
    if st.session_state.get(COMPARE_TASK_KEY) == task_key:
        st.session_state.pop(COMPARE_TASK_KEY, None)


def _resolve_compare_source(
    ready_by_name: dict[str, bool],
    reason_by_name: dict[str, str],
    *,
    loading_slot: DeltaGenerator | None = None,
) -> tuple[SecondaryDataset | None, str]:
    """Load scanpath B's full dataset for its filter controls.

    Returns ``(source, notice)``. ``source`` is ``None`` for "This dataset" —
    where B comes out of A's pool — and also for a source
    that is offered but not loadable (a public corpus whose location has never
    been set), in which case ``notice`` says why: silently falling back would
    look like the picker was ignored.

    ``loading_slot`` gives B's own load a card, with a Cancel back to
    "This dataset" — the compare picker is a selectbox in the middle of the plot
    column, so ``None`` (the default) still loads B plain, with no card and no
    way to cancel it. With a card, the load is remembered while it runs
    (`COMPARE_TASK_KEY`), so picking another dataset for B mid-load — or one
    that loads nothing: "This dataset", a corpus not set up yet — stops it.
    """
    chosen = str(st.session_state.get(COMPARE_SOURCE_KEY) or THIS_DATASET)
    if chosen == THIS_DATASET:
        _abandon_compare_task()
        return None, ""
    if not ready_by_name.get(chosen, False):
        _abandon_compare_task()
        _forget_compare_narrowing()
        return None, f"{ICONS['warning']} {reason_by_name.get(chosen, '')}"
    if loading_slot is None:
        source = load_secondary_dataset(chosen)
    else:
        task_key = ("compare_dataset", loading.session_id(), chosen)
        _claim_compare_task(task_key)
        with loading.card(
            loading_slot,
            # This card's own key — deliberately not `COMPARE_SOURCE_KEY`
            # ("cmp_dataset"), which names the picker's persisted widget key.
            key="compare_dataset",
            title=f"Loading {_dataset_label(chosen)} for scanpath B",
            task_key=task_key,
            cancel=loading.Cancel(
                f"Compare within {md_literal(current_dataset_name())}",
                _cancel_compare_source,
                args=(task_key,),
            ),
            # B is resolved on every run with Compare on — a cache hit,
            # slow only in its checks on a big corpus — so the card waits for
            # one of its builds to report a miss.
            reveal_on_work=True,
        ):
            source = load_secondary_dataset(chosen)
        _release_compare_task(task_key)
    if source is None:
        _forget_compare_narrowing()
        return (
            None,
            f"{ICONS['warning']} Couldn't load **{md_literal(_dataset_label(chosen))}** "
            "for scanpath B.",
        )
    return source, ""


def _compare_pool(
    source: SecondaryDataset,
    chosen: str,
    *,
    prefix: str = _COMPARE_FILTER_PREFIX,
    resolved_key: str = _COMPARE_SOURCE_RESOLVED_KEY,
) -> SecondaryDataset:
    """Apply a compared scanpath's filters (B's by default; ``prefix`` and
    ``resolved_key`` name C's or D's) to the complete source. A dataset switch
    discards the previous dataset's selection before the popover seeds the
    new one."""
    filters = read_trial_filters(
        prefix,
        (
            *pool_filter_frames(source.words, source.fixations, source.raw_gaze),
            source.raw_gaze,
        ),
        fields=source.filter_fields,
    )
    if st.session_state.get(resolved_key) != chosen:
        filters = TrialFilters()
    st.session_state[resolved_key] = chosen
    return _narrow_secondary(source, filters, prefix)


def _offer_demo_download(
    host: DeltaGenerator, chosen: str, ready: dict[str, bool], *, key: str
) -> None:
    """Under a compare picker set to the demo before its sample data is here,
    the download that makes it ready (`dataset_registry.sample_data_download_button`)."""
    if chosen != DEMO_CHOICE or ready.get(chosen, True):
        return
    from scanpath_studio.ui.dataset_registry import sample_data_download_button

    sample_data_download_button(host, key=key)


def _compared_reading_waits() -> bool:
    """Whether a reading asked for as scanpath B is not on screen yet."""
    return PENDING_COMPARE_STATE_KEY in st.session_state


def _forget_waiting_reading() -> None:
    """Another dataset picked for B: the reading waiting for the last one is
    no longer wanted."""
    st.session_state.pop(PENDING_COMPARE_STATE_KEY, None)


def _render_compare_dataset_cell(
    host: DeltaGenerator, names: list[str], ready_by_name: dict[str, bool]
) -> None:
    """The **Compare with** selectbox — B's line's leading cell.

    Sits under A's dataset picker, on the same grid track, so the two control
    lines read down the page as *which dataset → which trial → scrub → act*.
    """
    labels = {
        token: _dataset_label(token)
        if ready_by_name.get(token, True)
        else f"{_dataset_label(token)} (needs setup)"
        for token in names
        if token != THIS_DATASET
    }
    same_label = "This dataset"
    if same_label in labels.values():
        same_label = "Same dataset as A"
        index = 2
        while same_label in labels.values():
            same_label = f"Same dataset as A ({index})"
            index += 1
    labels[THIS_DATASET] = same_label

    ModelMenu(owner=reading_owner).draw(
        host.container(key=COMPARE_SOURCE_KEY).selectbox,
        "Dataset B",
        options=names,
        vocabulary=tuple(labels.items()),
        key=COMPARE_SOURCE_KEY,
        on_change=_forget_waiting_reading,
        # Streamlit has no per-option disabling, so an unready corpus is marked
        # in the label and explains itself below once picked — offered but
        # honest, rather than absent and mysterious.
        format_func=labels.__getitem__,
        help="The dataset scanpath B comes from. A trial from another dataset is "
        "drawn on that dataset's screen.",
    )
    widen_menu(COMPARE_SOURCE_KEY, [labels[name] for name in names])


def _compare_label_display(
    label: str, trial_id: str, markers: str, id_display: dict[str, str]
) -> str:
    """A *Compare to* option as shown: its trial id spelled out part by part.

    The option's value stays ``build_comparison_options``' label (the widget key
    holds it), so only the id inside it is swapped for its display form.
    """
    prefix = f"{markers} " if markers else ""
    shown = id_display.get(trial_id)
    if not shown or not label.startswith(prefix + trial_id):
        return label
    # The marks follow the trial, so a narrow picker cuts the marks,
    # not the id.
    rest = label[len(prefix) + len(trial_id) :]
    return f"{shown}{rest} {markers}" if markers else shown + rest


def _render_compare_filters(
    host: DeltaGenerator,
    source: SecondaryDataset,
    *,
    prefix: str = _COMPARE_FILTER_PREFIX,
    letter: str = "B",
) -> None:
    """Every way to narrow a compared scanpath's pool, behind one funnel — A's
    popover, for B (or, with ``prefix`` and ``letter``, for C or D).

    The narrow-by row and its **More** filters sit behind the one icon that
    closes the scanpath's line, so every line ends in the same cluster. The
    widgets carry ``prefix`` (``cmp`` for B).
    """
    suffix = "" if prefix == _COMPARE_FILTER_PREFIX else prefix.removeprefix("cmp")
    pop = host.popover(
        f"Filter scanpath {letter}'s trials",
        icon=_FILTER_ICON,
        width="content",
        help=f"Filter scanpath {letter}'s trials",
        key=f"iconpop_filter_compare{suffix}",
    )
    box = pop.container(key=f"{prefix}_narrow_by")
    box.caption(
        f"Filter the trials of **{md_literal(_dataset_label(source.name))}**. "
        f"These apply to scanpath {letter} only."
    )
    # Offered from the frames B's pool is narrowed by, as A's panel is: a
    # raw-gaze-only B's readers and trials are in its samples.
    words, fixations = pool_filter_frames(
        source.words, source.fixations, source.raw_gaze
    )
    render_narrow_by(
        words,
        fixations,
        source.raw_gaze,
        prefix=prefix,
        fields=source.filter_fields,
        text_host=box,
        part_host=box,
    )
    render_trial_filters(
        words,
        fixations,
        source.raw_gaze,
        prefix=prefix,
        fields=source.filter_fields,
        host=box,
        names=across_tables(source.column_names),
    )


def _narrowing_slots(prefix: str = _COMPARE_FILTER_PREFIX) -> tuple[str, ...]:
    """The `frame_cache` slots `_narrow_secondary` keeps its copies of one
    compared scanpath's pool in: B's (``cmp``), C's or D's."""
    return tuple(f"{prefix}_{name}" for name in POOL_FILTER_SLOTS)


#: The `frame_cache` slots `_narrow_secondary` keeps its copies of B's pool in.
COMPARE_NARROWING_SLOTS = _narrowing_slots()


def _forget_compare_narrowing(prefix: str = _COMPARE_FILTER_PREFIX) -> None:
    """Drop one compared scanpath's narrowed copies of its pool once nothing
    narrows it: Compare is off, its slot is gone, or its dataset did not
    load."""
    for slot in _narrowing_slots(prefix):
        forget_frame_cache(slot)


def _narrow_secondary(
    source: SecondaryDataset,
    filters: TrialFilters,
    prefix: str = _COMPARE_FILTER_PREFIX,
) -> SecondaryDataset:
    """Apply the shared reading filters with one compared scanpath's store and
    cache slots: B's, or with ``prefix`` C's or D's."""
    selected = narrow_pool(
        source.words,
        source.fixations,
        source.raw_gaze,
        filters,
        annotations=store_for_prefix(prefix) if filters.annotations else {},
        slot_prefix=f"{prefix}_",
    )
    words, fixations = selected.words, selected.fixations
    samples = None if selected.raw_gaze.empty else selected.raw_gaze
    if (
        fixations is source.fixations
        and words is source.words
        and samples is source.raw_gaze
        and not selected.conflicts
    ):
        return source
    pool = combo_source(
        fixations, words, samples, composite_cols=source.composite_trial_columns
    )
    # Filtered to nothing: no table is left to read the identity columns off,
    # so the empty fixations frame, which has them, lists no reading.
    combos, _, _ = build_combo_options_for(
        fixations if pool.empty else pool, source.composite_trial_columns
    )
    return replace(
        source,
        words=words,
        fixations=fixations,
        raw_gaze=samples,
        combos=combos,
        filter_conflicts=selected.conflicts,
    )


def _add_compare_extra() -> None:
    """**Add scanpath** — one more slot after B, C then D."""
    st.session_state[COMPARE_EXTRA_COUNT] = min(
        _extra_count() + 1, len(COMPARE_EXTRA_SLOTS)
    )


def _slot_settings_keys(slot: int) -> list[str]:
    """The session keys a compared scanpath (1 is B, 2 C, 3 D) owns besides
    its reading and trial filters, in the same order for every slot: its
    ``cmp{slot}_*`` styles and fixation filters, its fixation window with the
    window's flags, its sort and the dataset its filters last applied to."""
    window, window_trial = compare_window_keys(slot)
    sort_menu = _B_SORT_MENU if slot == 1 else _extra_sort_menu(slot)
    return [
        *sorted(compare_state_keys(slot) | compare_filter_state_keys(slot)),
        window,
        f"{window}_user_set",
        window_trial,
        sort_menu.order,
        sort_menu.descending,
        _COMPARE_SOURCE_RESOLVED_KEY if slot == 1 else compare_extra_resolved_key(slot),
    ]


def _extra_slot_keys(slot: int) -> list[str]:
    """Every session key a slot after B owns but its trial filters
    (`move_trial_filters`): its reading, then `_slot_settings_keys`."""
    return [
        *(compare_extra_key(slot, part) for part in ("dataset", "trial", "screen_id")),
        *_slot_settings_keys(slot),
    ]


def _remove_compare_extra(position: int) -> None:
    """Drop slot ``position`` (0 is C); D moves up to C when C goes, with its
    own styles, filters and window. The emptied slot's styles re-seed from the
    palette on the next run."""
    state = st.session_state
    count = _extra_count()
    for later in range(position, count - 1):
        sources = _extra_slot_keys(COMPARE_EXTRA_SLOTS[later + 1])
        targets = _extra_slot_keys(COMPARE_EXTRA_SLOTS[later])
        for source, target in zip(sources, targets, strict=True):
            if source in state:
                state[target] = state[source]
            else:
                state.pop(target, None)
        move_trial_filters(
            compare_extra_filter_prefix(COMPARE_EXTRA_SLOTS[later + 1]),
            compare_extra_filter_prefix(COMPARE_EXTRA_SLOTS[later]),
        )
    last = COMPARE_EXTRA_SLOTS[count - 1]
    for key in _extra_slot_keys(last):
        state.pop(key, None)
    clear_trial_filters(compare_extra_filter_prefix(last))
    _forget_compare_narrowing(compare_extra_filter_prefix(last))
    state[COMPARE_EXTRA_COUNT] = max(count - 1, 0)


def _remove_compare_b() -> None:
    """B's ✕. With C drawn, C becomes B, with its dataset, reading, screen,
    styles, filters, window and sort, and D becomes C; with B alone, Compare
    turns off."""
    from scanpath_studio.figures.compared_readings import parse_compare_value

    state = st.session_state
    if not _extra_count():
        state[SINGLE_COMPARE_TOGGLE] = False
        return
    slot = COMPARE_EXTRA_SLOTS[0]
    state[COMPARE_SOURCE_KEY] = state.get(
        compare_extra_key(slot, "dataset"), THIS_DATASET
    )
    ids = parse_compare_value(state.get(compare_extra_key(slot, "trial")) or "")
    if ids is not None:
        # B's picker holds a label; the reading lands by its ids, as a link's.
        state[PENDING_COMPARE_STATE_KEY] = {
            "participant_id": ids[0],
            "trial_id": ids[1],
        }
        state[_COMPARE_IDENTITY_KEY] = tuple(ids)
    else:
        # No reading to hand over: B's default, not the old B's reading.
        state.pop(_COMPARE_IDENTITY_KEY, None)
    # B's picker holds a label of the old pool; the identity decides.
    state.pop(COMPARE_TRIAL_KEY, None)
    pairs = [
        (SINGLE_COMPARE_SCREEN_ID, compare_extra_key(slot, "screen_id")),
        *zip(_slot_settings_keys(1), _slot_settings_keys(slot), strict=True),
    ]
    for target, source in pairs:
        if source in state:
            state[target] = state[source]
        else:
            state.pop(target, None)
    move_trial_filters(compare_extra_filter_prefix(slot), _COMPARE_FILTER_PREFIX)
    _remove_compare_extra(0)


#: The right-click menus of the compared scanpaths' trial pickers.
COMPARE_MENU_KEY = "context_menu_compare"


def _compared_ids(slot: int) -> tuple[str, str] | None:
    """The reading compared scanpath ``slot`` (1 is B) shows, as its picker
    holds it now."""
    from scanpath_studio.figures.compared_readings import parse_compare_value

    state = st.session_state
    if slot != 1:
        return parse_compare_value(state.get(compare_extra_key(slot, "trial")) or "")
    current = state.get(COMPARE_TRIAL_KEY)
    for label, participant, trial in state.get(COMPARE_OPTIONS_SNAPSHOT_KEY) or ():
        if label == current:
            return str(participant), str(trial)
    identity = state.get(_COMPARE_IDENTITY_KEY)
    if not identity or len(identity) != 2:
        return None
    return str(identity[0]), str(identity[1])


def _show_as_a(slot: int, *, swap: bool) -> None:
    """Show compared scanpath ``slot``'s reading as scanpath A. ``swap`` hands
    A's reading to that slot; otherwise Compare turns off. A reading A's
    filters leave out clears them, so A can show it."""
    from scanpath_studio.figures.compared_readings import compare_value

    state = st.session_state
    ids = _compared_ids(slot)
    if ids is None:
        return
    pick = picker_key("single")
    a_ids = split_reading_key(state.get(pick))
    value = reading_key(*ids)
    if value not in (state.get(trial_options_snapshot_key("single")) or []):
        clear_trial_filters()
    commit_trial_choices(pick)
    state[pick] = value
    if not swap:
        state[SINGLE_COMPARE_TOGGLE] = False
        return
    if a_ids[0] is None or a_ids[1] is None:
        return
    if slot == 1:
        state[PENDING_COMPARE_STATE_KEY] = {
            "participant_id": a_ids[0],
            "trial_id": a_ids[1],
        }
        state[_COMPARE_IDENTITY_KEY] = (a_ids[0], a_ids[1])
        state.pop(COMPARE_TRIAL_KEY, None)
    else:
        state[compare_extra_key(slot, "trial")] = compare_value(*a_ids)


def _same_dataset(slot: int) -> bool:
    """Whether compared scanpath ``slot`` (1 is B) reads A's own dataset."""
    key = COMPARE_SOURCE_KEY if slot == 1 else compare_extra_key(slot, "dataset")
    return bool(st.session_state.get(key, THIS_DATASET) == THIS_DATASET)


#: The comparison figure's right-click menu.
COMPARE_FIGURE_MENU_KEY = "context_menu_compare_figure"


def compare_figure_menu(
    *, drawn_b: bool, drawn_extras: Sequence[tuple[str, str]]
) -> context_menu.Menu:
    """The comparison figure's menu: over a compared scanpath's panel, what
    its trial-picker menu offers (`compare_row_menu`); anywhere, copy the
    figure as an image.

    The figure letters its panels in drawing order: B when ``drawn_b``, then
    C, D for ``drawn_extras`` (each a participant and trial). A panel is
    given the slot whose picker holds that reading, and no items when none
    does, so an item never acts on a reading the panel doesn't show.
    """
    panels: list[tuple[str, int]] = [("B", 1)] if drawn_b else []
    extra_slots = {_compared_ids(slot): slot for slot in COMPARE_EXTRA_SLOTS}
    for position, reading in enumerate(drawn_extras):
        slot = extra_slots.get((str(reading[0]), str(reading[1])))
        if slot is not None:
            panels.append((COMPARE_SIDE_LETTERS[2 + position], slot))
    items: list[context_menu.Item | None] = []
    for letter, slot in panels:
        row = compare_row_menu(slot, same_dataset=_same_dataset(slot))
        items += [
            None
            if item is None
            else item._replace(action=f"{letter}_{item.action}", panel=letter)
            for item in row.items
        ]
        items.append(None)
    items.append(
        context_menu.Item(
            "copy_image", "Copy figure as image", lambda: None, copy_chart="image"
        )
    )
    return context_menu.Menu(
        f"#{_true_scale_plot_id('compare')}",
        "Comparison",
        items,
        panel_title="Scanpath {panel}",
    )


def compare_row_menu(slot: int, *, same_dataset: bool) -> context_menu.Menu:
    """Compared scanpath ``slot``'s trial-picker menu (1 is B): show it as A,
    swap it with A, give it A's filters, or remove it. The first three only
    for a reading of A's own dataset."""
    letter = COMPARE_SIDE_LETTERS[slot]
    prefix = _COMPARE_FILTER_PREFIX if slot == 1 else compare_extra_filter_prefix(slot)
    remove = (
        _remove_compare_b
        if slot == 1
        else partial(_remove_compare_extra, COMPARE_EXTRA_SLOTS.index(slot))
    )
    key = COMPARE_TRIAL_KEY if slot == 1 else compare_extra_key(slot, "trial")
    return context_menu.Menu(
        key,
        f"Scanpath {letter}",
        [
            *(
                [
                    context_menu.Item(
                        "swap", "Swap with A", partial(_show_as_a, slot, swap=True)
                    ),
                    context_menu.Item(
                        "alone",
                        "Open it alone",
                        partial(_show_as_a, slot, swap=False),
                    ),
                    context_menu.Item(
                        "filters",
                        "Use A’s trial filters",
                        partial(copy_trial_filters, "", prefix),
                    ),
                ]
                if same_dataset
                else []
            ),
            None,
            context_menu.Item("remove", f"Remove scanpath {letter}", remove),
        ],
    )


def _extra_count() -> int:
    """How many slots after B Compare draws, 0 to 2, whatever the state holds."""
    try:
        count = int(st.session_state.get(COMPARE_EXTRA_COUNT) or 0)
    except (TypeError, ValueError):
        count = 0
    return max(0, min(count, len(COMPARE_EXTRA_SLOTS)))


def _this_dataset_pool(
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    combos: pd.DataFrame,
    raw_gaze: pd.DataFrame | None,
) -> SecondaryDataset:
    """Scanpath A's whole dataset, before A's filters, as the pool a compared
    scanpath with *This dataset* picked is narrowed from: with A's filter
    fields, composite trial ids and column names, so its own filters and sort
    menu offer what A's do."""
    name = str(current_dataset_token() or THIS_DATASET)
    words = pd.DataFrame() if words is None else words
    fixations = pd.DataFrame() if fixations is None else fixations
    state = st.session_state
    return SecondaryDataset(
        name=name,
        words=words,
        fixations=fixations,
        combos=combos,
        setup=snapshot_for(name, words, fixations),
        composite_trial_columns=tuple(state.get("_composite_trial_columns") or ()),
        filter_fields=tuple(fields)
        if (fields := state.get("wizard_filter_fields")) is not None
        else None,
        raw_gaze=raw_gaze if raw_gaze is not None and not raw_gaze.empty else None,
        column_names={
            table: active_column_names(state, table)
            for table in ("fixations", "words", "raw_gaze")
        },
    )


@dataclass(frozen=True)
class _ExtraContext:
    """What Compare's slots after B read: scanpath A's dataset before A's
    filters (a slot of "This dataset" draws from it; built only when one
    does), the datasets loaded this run by name (B's among them), the readings
    already drawn (A, then B) and what `_build_compare_meta` needs of A."""

    this_dataset: Callable[[], SecondaryDataset]
    loaded: dict[str, SecondaryDataset]
    selected: tuple[str, str, str | None]
    taken: tuple[tuple[str, str], ...]
    dataset_canvas: tuple[int, int] | None
    elapsed_axis: bool
    #: A's row has a screen cell, so every row keeps one.
    screen_track: bool


@dataclass(frozen=True)
class _SlotSources:
    """The datasets a slot after B can pick, as `_compare_source_choices`
    gives them: their names, which are ready, and why the others are not."""

    names: list[str]
    ready: dict[str, bool]
    reasons: dict[str, str]


def _render_compare_extras(context: _ExtraContext) -> list[dict[str, Any]]:
    """Compare's scanpaths after B: a row each under B's, laid out as B's
    (`_render_compare_extra`), and **Add scanpath** while fewer than two.

    A slot picks any dataset B could come from and any of its readings, under
    trial filters and a sort of its own. Returns each drawn slot's
    `_build_compare_meta` result, with its ``letter``."""
    count = _extra_count()
    metas: list[dict[str, Any]] = []
    if count:
        sources = _SlotSources(*_compare_source_choices())
        for position in range(count):
            meta = _render_compare_extra(context, position, sources)
            if meta is not None:
                metas.append(meta)
                # A later slot starts on a reading not drawn yet.
                context = replace(
                    context,
                    taken=(*context.taken, (meta["raw_participant"], meta["trial"])),
                )
    if count < len(COMPARE_EXTRA_SLOTS):
        letter = COMPARE_SIDE_LETTERS[count + 2]
        st.button(
            f"Add scanpath {letter}",
            icon=ICONS["add"],
            key="compare_extra_add",
            on_click=_add_compare_extra,
            help="Compare up to four scanpaths. Each one after B picks its own "
            "dataset and reading.",
        )
    return metas


def _extra_pool(
    context: _ExtraContext,
    chosen: str,
    sources: _SlotSources,
    *,
    letter: str,
    host: DeltaGenerator,
) -> tuple[SecondaryDataset | None, SecondaryDataset | None, str]:
    """``(pool, source, problem)`` for a slot of dataset ``chosen``: A's
    dataset with no source, a loaded dataset as both, or no pool and why —
    a slot never falls back to A's dataset behind a picker naming another."""
    if chosen == THIS_DATASET:
        return context.this_dataset(), None, ""
    label = md_literal(_dataset_label(chosen))
    if not sources.ready.get(chosen, False):
        reason = sources.reasons.get(chosen) or f"**{label}** isn't set up here."
        return None, None, f"{ICONS['warning']} {reason}"
    source = context.loaded.get(chosen)
    if source is None:
        with loading.card(
            host.empty(),
            key=f"compare_extra_dataset_{letter}",
            title=f"Loading {_dataset_label(chosen)} for scanpath {letter}",
            # Cached after the first load, so the card shows only for one.
            reveal_on_work=True,
        ):
            source = load_secondary_dataset(chosen)
        if source is None:
            return (
                None,
                None,
                f"{ICONS['warning']} Couldn't load **{label}** for scanpath {letter}.",
            )
        context.loaded[chosen] = source
    return source, source, ""


def _render_compare_extra(
    context: _ExtraContext, position: int, sources: _SlotSources
) -> dict[str, Any] | None:
    """One slot after B (``position`` 0 is C): its row, and its reading's
    `_build_compare_meta`, or ``None`` when it has none to draw.

    The row is B's: ``[Dataset C] [Trial C] [scrub slider] [◀ ▶ ⇅ filter ✕]``
    on A's grid, its screen navigator before ⇅ when there are screens. The
    slot's filters (``cmp2`` / ``cmp3``, `compare_extra_filter_prefix`) and
    sort narrow and order its own picker, and nothing else. The pickers edit
    plain session values (`ModelMenu`), so a slot keeps its reading through
    runs that do not draw it."""
    slot = COMPARE_EXTRA_SLOTS[position]
    letter = COMPARE_SIDE_LETTERS[slot]
    dataset_key = compare_extra_key(slot, "dataset")
    if st.session_state.get(dataset_key) not in sources.names:
        st.session_state[dataset_key] = THIS_DATASET
    chosen = str(st.session_state[dataset_key])
    # Loaded before the row is laid out: how many readings the slot offers
    # decides whether its row has a slider. A load's card shows above the row.
    full, source, problem = _extra_pool(
        context, chosen, sources, letter=letter, host=st.container()
    )
    pool = _extra_narrowed(full, slot, chosen)
    options = (
        build_comparison_options(
            pool.combos,
            *context.selected,
            cross_dataset=source is not None,
            store_prefix=compare_extra_filter_prefix(slot),
        )
        if pool is not None
        else []
    )
    screen_hosts: dict[str, DeltaGenerator] = {}
    layout = _compare_row_layout(
        f"single_compare{slot}",
        len(options),
        lambda host: screen_hosts.update(
            screen=host.container(key=f"compare{slot}_screen_picker")
        ),
        screen_track=context.screen_track or _has_screens(full),
    )
    _render_extra_dataset_cell(layout.lead, slot, sources)
    if full is not None:
        _render_compare_filters(
            layout.cluster.container(key=f"railbtn_single_compare{slot}_filter"),
            full,
            prefix=compare_extra_filter_prefix(slot),
            letter=letter,
        )
    layout.cluster.container(key=f"railbtn_single_compare{slot}_remove").button(
        spoken(f"Remove scanpath {letter}"),
        icon=ICONS["close"],
        key=f"compare_extra_remove_{slot}",
        type="tertiary",
        on_click=_remove_compare_extra,
        args=(position,),
        help=f"Remove scanpath {letter}.",
    )
    context_menu.render(
        layout.cluster,
        [compare_row_menu(slot, same_dataset=_same_dataset(slot))],
        key=f"{COMPARE_MENU_KEY}{slot}",
    )
    sel = layout.cells.sel_col
    if full is None or pool is None:
        sel.caption(problem)
        _offer_demo_download(
            sel, chosen, sources.ready, key=f"compare_extra_{slot}_sample_data"
        )
        return None
    if not _extra_has_options(pool, full, options, letter=letter, host=sel):
        return None
    ids = _render_extra_trial_picker(
        context, slot, _sort_extra_options(pool, source, options, slot, layout.cells)
    )
    if ids is None:
        return None
    return _extra_meta(
        context,
        _ExtraReading(slot, ids, pool, source),
        screen_hosts.get("screen", layout.cluster),
    )


def _extra_narrowed(
    full: SecondaryDataset | None, slot: int, chosen: str
) -> SecondaryDataset | None:
    """Slot ``slot``'s pool under its own filters, or ``None`` when its
    dataset is not here (and nothing of it is kept narrowed)."""
    prefix = compare_extra_filter_prefix(slot)
    if full is None:
        _forget_compare_narrowing(prefix)
        return None
    return _compare_pool(
        full, chosen, prefix=prefix, resolved_key=compare_extra_resolved_key(slot)
    )


def _has_screens(dataset: SecondaryDataset | None) -> bool:
    """Whether any of ``dataset``'s tables names screens."""
    if dataset is None:
        return False
    return any(
        frame is not None and SCREEN_ID in frame.columns
        for frame in (dataset.words, dataset.fixations, dataset.raw_gaze)
    )


def _render_extra_dataset_cell(
    host: DeltaGenerator, slot: int, sources: _SlotSources
) -> None:
    """C's or D's *Dataset* picker, its row's leading cell."""
    dataset_key = compare_extra_key(slot, "dataset")
    dataset_labels = {
        token: _dataset_label(token)
        if sources.ready.get(token, True)
        else f"{_dataset_label(token)} (needs setup)"
        for token in sources.names
        if token != THIS_DATASET
    }
    dataset_labels[THIS_DATASET] = "This dataset"
    letter = COMPARE_SIDE_LETTERS[slot]
    ModelMenu(owner=reading_owner).draw(
        host.container(key=dataset_key).selectbox,
        f"Dataset {letter}",
        options=sources.names,
        vocabulary=tuple(dataset_labels.items()),
        key=dataset_key,
        format_func=dataset_labels.__getitem__,
        help=f"The dataset scanpath {letter} comes from.",
    )
    widen_menu(dataset_key, [dataset_labels[name] for name in sources.names])


def _extra_has_options(
    pool: SecondaryDataset,
    full: SecondaryDataset,
    options: list[tuple[str, str, str, str]],
    *,
    letter: str,
    host: DeltaGenerator,
) -> bool:
    """Whether a slot has readings to pick; says why not, and names a filter
    its dataset cannot apply, as B's row does."""
    if pool.filter_conflicts:
        st.warning(
            trial_filter_conflict_note(
                pool.filter_conflicts,
                across_tables(pool.column_names).label,
                subject=f"the filter for scanpath {letter} "
                f"({md_literal(_dataset_label(pool.name))})",
            ),
            icon=ICONS["warning"],
        )
    if options:
        return True
    host.caption(
        f"{ICONS['warning']} No trials match scanpath {letter}'s filters."
        if pool is not full
        else f"{ICONS['warning']} No readings to pick."
    )
    return False


class _ExtraOptions(NamedTuple):
    """A slot's readings in the order its ⇅ menu picks, the editor its
    pickers draw with, and the row cells they draw in."""

    options: list[tuple[str, str, str, str]]
    editor: ModelMenu
    cells: _CompareRowCells
    pool: SecondaryDataset


def _sort_extra_options(
    pool: SecondaryDataset,
    source: SecondaryDataset | None,
    options: list[tuple[str, str, str, str]],
    slot: int,
    cells: _CompareRowCells,
) -> _ExtraOptions:
    """C's or D's readings ordered by its own ⇅ menu, which offers B's
    choices; a pool of one has no menu."""
    dataset_key = compare_extra_key(slot, "dataset")
    editor = ModelMenu(
        owner=lambda: (*reading_owner(), submitted_choice(dataset_key, ""))
    )
    if cells.sort_col is not None:
        sort_keys = trial_sort_keys(
            pool.combos,
            "trial_id",
            words=pool.words,
            fixations=pool.fixations,
            label_of=(
                across_tables(source.column_names)
                if source is not None
                else active_all(st.session_state)
            ).label,
        )
        order_choice, descending = _render_compare_sort_menu(
            cells.sort_col,
            [_CMP_SORT_DEFAULT, TRIAL_SORT_DEFAULT, *sort_keys],
            sort_keys,
            editor,
            _extra_sort_menu(slot),
        )
        options = cast(
            "list[tuple[str, str, str, str]]",
            _order_compare_options(
                options, order_choice, sort_keys, descending=descending
            ),
        )
    return _ExtraOptions(options, editor, cells, pool)


def _render_extra_trial_picker(
    context: _ExtraContext, slot: int, listed: _ExtraOptions
) -> tuple[str, str] | None:
    """C's or D's *Trial* picker, and its scrub slider and ◀ ▶ for a pool of
    several readings. Returns the reading it selects."""
    from scanpath_studio.figures.compared_readings import (
        compare_value,
        parse_compare_value,
    )

    state = st.session_state
    letter = COMPARE_SIDE_LETTERS[slot]
    options = listed.options
    values = [compare_value(pid, tid) for pid, tid, _label, _markers in options]
    # Each trial id spelled out part by part, as A's and B's pickers show it.
    id_display, id_part_names = trial_id_layout(
        listed.pool.combos, composite_cols=listed.pool.composite_trial_columns
    )
    labels = {
        value: _compare_label_display(label, str(tid), markers, id_display)
        for value, (_pid, tid, label, markers) in zip(values, options, strict=True)
    }
    trial_key = compare_extra_key(slot, "trial")
    saved = state.get(trial_key)
    if saved not in labels:
        taken = {compare_value(*ids) for ids in context.taken}
        state[trial_key] = next((v for v in values if v not in taken), values[0])
        missing = parse_compare_value(saved) if saved else None
        if missing is not None:
            st.caption(
                f"{ICONS['warning']} Scanpath {letter}'s reading "
                f"{md_literal(' · '.join(missing))} isn't among its trials, so "
                "it shows another."
            )
    listed.editor.draw(
        listed.cells.sel_col.container(key=trial_key).selectbox,
        f"Trial {letter}",
        options=values,
        vocabulary=tuple(labels.items()),
        key=trial_key,
        format_func=labels.__getitem__,
        help=" ".join(
            filter(
                None,
                (
                    f"Scanpath {letter}'s reading. {SAME_TEXT_MARKER} the same "
                    f"text as the selected trial · {SAME_PARTICIPANT_MARKER} the "
                    "same participant. ★ starred · 🏷️ tagged · 📝 has notes.",
                    trial_id_help(id_part_names),
                ),
            )
        ),
    )
    widen_menu(trial_key, list(labels.values()))
    if len(values) > 1:
        previews = {
            value: id_display.get(str(tid), str(tid))
            for value, (_pid, tid, _label, _markers) in zip(
                values, options, strict=True
            )
        }
        _render_extra_steps(listed, slot, values, previews)
    return parse_compare_value(state[trial_key])


def _step_extra_trial(values: list[str], trial_key: str, delta: int) -> None:
    """C's or D's ◀ / ▶: one reading earlier or later in the list as shown,
    with a pick sent in the same packet applied first."""
    commit_pending_choice(trial_key)
    commit_pending_choice(trial_key, "__slider")
    step_within(values, trial_key, delta)


def _render_extra_steps(
    listed: _ExtraOptions, slot: int, values: list[str], previews: dict[str, str]
) -> None:
    """C's or D's scrub slider and ◀ ▶, as B's: they move that scanpath only."""
    letter = COMPARE_SIDE_LETTERS[slot]
    trial_key = compare_extra_key(slot, "trial")
    current_idx = values.index(st.session_state[trial_key])
    slider_labels = trial_slider_labels(values, current_idx, previews)
    with cast("DeltaGenerator", listed.cells.slider_col):
        listed.editor.draw(
            st.container(key=f"single_compare{slot}_pos").select_slider,
            f"Scanpath {letter} position",
            vocabulary=tuple(previews.items()),
            options=values,
            key=(trial_key, "__slider"),
            label_visibility="collapsed",
            format_func=lambda value: slider_labels.get(value, value),
            help=f"Move through the {len(values)} trials scanpath {letter} can show.",
        )
    step_col = cast("DeltaGenerator", listed.cells.step_col)
    step_col.button(
        f"◀ {spoken(f'Previous trial for scanpath {letter}')}",
        wrap=True,
        key=f"single_compare{slot}_prev",
        on_click=_step_extra_trial,
        args=(values, trial_key, -1),
        disabled=current_idx == 0,
        help=f"Previous trial for scanpath {letter}.",
    )
    step_col.button(
        f"▶ {spoken(f'Next trial for scanpath {letter}')}",
        wrap=True,
        key=f"single_compare{slot}_next",
        on_click=_step_extra_trial,
        args=(values, trial_key, 1),
        disabled=current_idx == len(values) - 1,
        help=f"Next trial for scanpath {letter}.",
    )


class _ExtraReading(NamedTuple):
    """The reading a slot after B draws, and the pool it comes from."""

    slot: int
    ids: tuple[str, str]
    #: The slot's own filtered pool.
    pool: SecondaryDataset
    #: Its dataset, when it is not A's.
    source: SecondaryDataset | None


def _extra_meta(
    context: _ExtraContext, reading: _ExtraReading, screen_host: DeltaGenerator
) -> dict[str, Any] | None:
    """A slot's screen navigator, drawn in ``screen_host``, and its reading's
    `_build_compare_meta`."""
    slot, (participant, trial), pool, source = reading
    samples = pool.raw_gaze
    screens, _error = screen_catalog_status(
        extract_trial(pool.words, participant, trial),
        extract_trial(pool.fixations, participant, trial),
        extract_trial(samples, participant, trial)
        if samples is not None and SCREEN_ID in samples
        else None,
    )
    screen = _render_screen_navigator(
        screens, key_prefix=f"single_compare{slot}", host=screen_host
    )
    pid_a, tid_a, _text_a = context.selected
    meta = _build_compare_meta(
        pool.words,
        pool.fixations,
        pid_a,
        tid_a,
        participant,
        compare_trial=trial,
        compare_screen=screen,
        source=source,
        raw_gaze=pool.raw_gaze,
        dataset_canvas=context.dataset_canvas,
        screen_canvas=screen_canvas_size(screen_rows(screens, screen))
        if screen is not None
        else None,
        elapsed_axis=context.elapsed_axis,
    )
    if meta is not None:
        meta["letter"] = COMPARE_SIDE_LETTERS[slot]
        meta["screen_id"] = screen
        # Its dataset's column map, for its row of the chip table.
        meta["column_names"] = (
            across_tables(source.column_names) if source is not None else None
        )
        # A dataset of samples alone, which a recipe loads without tables.
        meta["samples_only"] = bool(
            source is not None and pool.words.empty and pool.fixations.empty
        )
    return meta


@dataclass(frozen=True, eq=False)
class _SelectorFrames:
    """A's frames as B's selector reads them: A's filtered pool, and the
    whole dataset's before A's filters."""

    combos: pd.DataFrame
    words: pd.DataFrame | None
    fixations: pd.DataFrame | None
    combos_all: pd.DataFrame | None
    words_all: pd.DataFrame | None
    fixations_all: pd.DataFrame | None
    raw_gaze_all: pd.DataFrame | None


@dataclass(frozen=True, eq=False)
class _BCandidates:
    """B's candidate readings, and the dataset and frames they come from."""

    #: B's dataset when it is not A's.
    source: SecondaryDataset | None
    #: B's own filtered pool, from which the selected trial is extracted.
    pool: SecondaryDataset | None
    #: The dataset B's filters narrow: B's own, or A's whole dataset.
    filter_source: SecondaryDataset | None
    options: list[tuple[str, str, str, str]]
    combos: pd.DataFrame
    words: pd.DataFrame | None
    fixations: pd.DataFrame | None


def _compare_candidates(
    filter_source: SecondaryDataset | None,
    selected: tuple[str, str, str | None],
    frames: _SelectorFrames,
) -> _BCandidates:
    """B's candidates: from B's own dataset, none while the dataset asked for
    is unavailable, or from A's whole dataset under B's own filters."""
    selected_participant, selected_trial, selected_text = selected
    if filter_source is not None:
        source = _compare_pool(filter_source, filter_source.name)
        # B's pool is its own dataset, narrowed by its own filters, and
        # nothing about A applies to it.
        options = build_comparison_options(
            source.combos,
            selected_participant,
            selected_trial,
            selected_text,
            cross_dataset=True,
        )
        return _BCandidates(
            source,
            source,
            filter_source,
            options,
            source.combos,
            source.words,
            source.fixations,
        )
    if str(st.session_state.get(COMPARE_SOURCE_KEY) or THIS_DATASET) != THIS_DATASET:
        # The requested external source is unavailable. Keep its picker and
        # notice on screen, but never fall back to trials from the active
        # dataset — that would make a failed dataset choice look successful.
        return _BCandidates(
            None, None, None, [], frames.combos, frames.words, frames.fixations
        )
    return _this_dataset_candidates(selected, frames)


def _this_dataset_candidates(
    selected: tuple[str, str, str | None], frames: _SelectorFrames
) -> _BCandidates:
    """B's candidates from A's own dataset, narrowed by B's filters only."""
    selected_participant, selected_trial, selected_text = selected
    # "This dataset" still gets an independent B filter. Build it from the
    # unfiltered frames (A's filters must not constrain B), then keep the
    # returned ``source`` as None so every downstream same-dataset geometry
    # and annotation path remains unchanged.
    full_words = frames.words_all if frames.words_all is not None else frames.words
    full_fixations = (
        frames.fixations_all if frames.fixations_all is not None else frames.fixations
    )
    full_combos = frames.combos_all if frames.combos_all is not None else frames.combos
    filter_source = _this_dataset_pool(
        full_words, full_fixations, full_combos, frames.raw_gaze_all
    )
    narrowed = _compare_pool(filter_source, THIS_DATASET)
    options = build_comparison_options(
        narrowed.combos, selected_participant, selected_trial, selected_text
    )
    return _BCandidates(
        None,
        narrowed,
        filter_source,
        options,
        narrowed.combos,
        narrowed.words,
        narrowed.fixations,
    )


class _CompareRowCells(NamedTuple):
    """B's row: the trial cell, and the slider, step and sort cells a pool of
    more than one candidate gets."""

    sel_col: DeltaGenerator
    slider_col: DeltaGenerator | None
    step_col: DeltaGenerator | None
    sort_col: DeltaGenerator | None


def _render_compare_row(
    cands: _BCandidates,
    choices: tuple[list[str], dict[str, bool]],
    *,
    screen_cells: dict[str, Any] | None,
    screen_track: bool,
) -> _CompareRowCells:
    """B's row of cells, with its dataset picker and filters drawn.

    ``choices`` are the dataset picker's names and whether each is ready."""
    names, ready_by_name = choices
    # Any multipart trial is a valid B candidate, whatever screen A has
    # selected: B chooses its own screen from its own navigator (rendered once
    # it's chosen), which is what narrows it to one coordinate space.
    # ONE row for scanpath B, the mirror of A's above it:
    # `[Dataset B] [Trial B] [scrub slider] [◀ ▶ ⇅ filter]` on the same
    # `SELECTOR_ROW_GRID`. The dataset keeps a track of its own and does not
    # shrink — the label is what tells two compared corpora apart — and a
    # one-candidate pool drops the slider exactly as A's row does
    # (`st.select_slider` throws on a single option).
    #
    # Built BEFORE the "no candidates" notice below, so the dataset picker and
    # the filters that emptied the pool are still on screen to undo it.
    n = len(cands.options)
    screen_track = screen_track or any(
        frame is not None and SCREEN_ID in frame.columns
        for frame in (
            cands.words,
            cands.fixations,
            cands.source.raw_gaze if cands.source else None,
        )
    )

    def _reserve(host: DeltaGenerator) -> None:
        if screen_cells is not None:
            screen_cells["b"] = host.container(key="tour_grp_compare_screen_picker")

    layout = _compare_row_layout(
        "single_compare", n, _reserve, screen_track=screen_track
    )
    _render_compare_dataset_cell(layout.lead, names, ready_by_name)
    # B always has its own filter set. For "This dataset" it starts from the
    # unfiltered active frames, so narrowing B never changes scanpath A.
    if cands.filter_source is not None:
        _render_compare_filters(
            layout.cluster.container(key="railbtn_single_compare_filter"),
            cands.filter_source,
        )
    layout.cluster.container(key="railbtn_single_compare_remove").button(
        spoken("Remove scanpath B"),
        icon=ICONS["close"],
        key="compare_remove_b",
        type="tertiary",
        on_click=_remove_compare_b,
        help="Remove scanpath B. C and D move up; with B alone, Compare turns off.",
    )
    context_menu.render(
        layout.cluster,
        [compare_row_menu(1, same_dataset=_same_dataset(1))],
        key=COMPARE_MENU_KEY,
    )
    return layout.cells


class _CompareRowLayout(NamedTuple):
    """A compared scanpath's row: its dataset cell, the trial, slider, step
    and sort cells (`_CompareRowCells`), and the cluster its menus end in."""

    lead: DeltaGenerator
    cells: _CompareRowCells
    cluster: DeltaGenerator


def _compare_row_layout(
    key_prefix: str,
    n: int,
    reserve: Callable[[DeltaGenerator], None],
    *,
    screen_track: bool,
) -> _CompareRowLayout:
    """Lay out a compared scanpath's row on A's grid, for a pool of ``n``
    candidates: ``[Dataset] [Trial] [scrub slider] [◀ ▶ ⇅ filter]``, with a
    screen cell at the end when ``screen_track``, which ``reserve`` is handed.
    A pool of one drops the slider and the steps, as A's row does."""
    slider_col = step_col = sort_col = None
    if n > 1:
        extra_track = [SELECTOR_SCREEN_TRACK] if screen_track else []
        lead_col, sel_col, slider_col, trail_col, *extra = st.columns(
            SELECTOR_ROW_GRID + extra_track, vertical_alignment="bottom"
        )
        # The ◀ ▶ stay beside the slider. Sort and filter follow the screen
        # navigator when present, otherwise they share the ◀ ▶ cluster.
        trail = trail_col.container(
            key=f"railbtn_{key_prefix}_trail{'_steps' if extra else ''}"
        )
        cluster = row_tail(extra[0], key_prefix, reserve) if extra else trail
        step_col = trail.container(key=f"railbtn_{key_prefix}_step")
        sort_col = cluster.container(key=f"railbtn_{key_prefix}_sort")
    else:
        lead_col, sel_col, cluster = solo_row_columns(
            st, key_prefix, reserve if screen_track else None
        )
        if not screen_track:
            cluster = cluster.container(key=f"railbtn_{key_prefix}_trail")
    return _CompareRowLayout(
        lead_col, _CompareRowCells(sel_col, slider_col, step_col, sort_col), cluster
    )


def _render_compare_notices(
    cands: _BCandidates, source_notice: str, ready_by_name: dict[str, bool]
) -> bool:
    """The dataset's notice under B's row and, when B has no candidates,
    why. Returns whether B has candidates."""
    if (pool := cands.pool) is not None and pool.filter_conflicts:
        st.warning(
            trial_filter_conflict_note(
                pool.filter_conflicts,
                across_tables(pool.column_names).label,
                subject=f"the filter for scanpath B ({md_literal(_dataset_label(pool.name))})",
            ),
            icon=ICONS["warning"],
        )
    if source_notice:
        notice = st.container()
        notice.caption(source_notice)
        _offer_demo_download(
            notice,
            str(st.session_state.get(COMPARE_SOURCE_KEY)),
            ready_by_name,
            key="compare_sample_data",
        )
    if cands.options:
        return True
    if source_notice:
        pass
    elif cands.source is not None:
        st.info(
            f"No trials in **{md_literal(_dataset_label(cands.source.name))}** match "
            "B's filters."
        )
    else:
        st.info("No trials match scanpath B's filters.")
    return False


def _sort_compare_options(
    cands: _BCandidates, sort_col: DeltaGenerator | None
) -> tuple[list[tuple[str, str, str, str]], ModelMenu]:
    """B's candidates in the order its ⇅ menu picks, and the editor B's
    trial pickers draw with."""
    source = cands.source
    options = cands.options
    sort_keys = trial_sort_keys(
        cands.combos,
        "trial_id",
        words=cands.words,
        fixations=cands.fixations,
        label_of=(
            across_tables(source.column_names)
            if source is not None
            else active_all(st.session_state)
        ).label,
    )
    sort_options = [_CMP_SORT_DEFAULT, TRIAL_SORT_DEFAULT, *sort_keys]

    editor = ModelMenu(
        owner=lambda: (*reading_owner(), submitted_choice(COMPARE_SOURCE_KEY, ""))
    )
    if sort_col is not None:
        order_choice, sort_desc = _render_compare_sort_menu(
            sort_col, sort_options, sort_keys, editor
        )
        options = _order_compare_options(
            options,
            order_choice,
            sort_keys,
            descending=sort_desc,
        )
    return cast("list[tuple[str, str, str, str]]", options), editor


class _SortMenuKeys(NamedTuple):
    """Where a compared scanpath's ⇅ menu keeps its choice; what follows
    ``iconpop_sort_compare`` in its popover's key; and whose trials it sorts,
    for its name."""

    order: str
    descending: str
    suffix: str
    whose: str


#: B's ⇅ menu.
_B_SORT_MENU = _SortMenuKeys(
    "single_compare_order", "single_compare_sort_desc", "", "the comparison"
)


def _extra_sort_menu(slot: int) -> _SortMenuKeys:
    """C's or D's ⇅ menu."""
    return _SortMenuKeys(
        compare_extra_key(slot, "order"),
        compare_extra_key(slot, "sort_desc"),
        str(slot),
        f"scanpath {COMPARE_SIDE_LETTERS[slot]}'s",
    )


def _render_compare_sort_menu(
    sort_col: DeltaGenerator,
    sort_options: list[str],
    sort_keys: dict[str, pd.Series],
    editor: ModelMenu,
    menu: _SortMenuKeys = _B_SORT_MENU,
) -> tuple[str, bool]:
    """A compared scanpath's ⇅ menu, B's unless ``menu`` names C's or D's.
    Returns what the list is ordered by, which linking can override for B (see
    below), and whether it descends."""
    if st.session_state.get(menu.order) not in sort_options:
        st.session_state[menu.order] = _CMP_SORT_DEFAULT
    # Named for screen readers; `styles.py` draws ⇅ alone.
    with sort_col.popover(
        f"Sort {menu.whose} trials",
        width="content",
        wrap=True,
        help=f"Sort {menu.whose} trials",
        key=f"iconpop_sort_compare{menu.suffix}",
    ):
        sort_choice = current_form().field(
            "selectbox",
            "Sort trials by",
            options=sort_options,
            key=menu.order,
            editor=editor,
            vocabulary=tuple(sort_options),
            help="The default keeps related trials together: same text, then "
            "the same participant, then all remaining trials. Other choices "
            "match the main trial picker's sort menu.",
        )
        sort_desc = current_form().field(
            "checkbox",
            "Descending",
            key=menu.descending,
            editor=editor,
            disabled=sort_choice in {_CMP_SORT_DEFAULT, TRIAL_SORT_DEFAULT},
        )
        # The default order is computed *relative to A* — 📄 same-text
        # candidates lead — so the moment A crosses into another text, B's
        # whole pool re-ranks and its position readout leaps (10/23 → 22/23)
        # even though the linked step landed on exactly the right trial.
        # Walking two trials in lockstep only means anything against a track
        # that holds still, so linking pins the order for as long as it is on,
        # to the order A walks by default — data order when the pool carries
        # it, else Trial ID. Resolved into a local, never written back to the
        # widget key: the user's chosen sort must survive un-linking (the same
        # don't-rewrite-a-gated-setting rule as `controls._mode_gate`).
        if (
            menu == _B_SORT_MENU
            and compare_step_linked()
            and sort_choice == _CMP_SORT_DEFAULT
        ):
            order_choice = (
                TRIAL_SORT_DATA_ORDER
                if TRIAL_SORT_DATA_ORDER in sort_keys
                else TRIAL_SORT_DEFAULT
            )
            st.caption(
                f"Sorted by **{order_choice}** while *Step A and B together* "
                "is on, so B keeps its place in the list when A changes text."
            )
        else:
            order_choice = sort_choice
    return cast("tuple[str, bool]", (order_choice, sort_desc))


class _CompareLabels(NamedTuple):
    """B's candidates by their picker labels."""

    labels: list[str]
    label_to_trial: dict[str, tuple[str, str]]
    #: Each label's trial id, spelled out part by part.
    label_to_id: dict[str, str]
    label_display: dict[str, str]
    id_part_names: Any
    identity_to_label: dict[tuple[str, ...], str]


def _compare_labels(
    options: list[tuple[str, str, str, str]], cands: _BCandidates
) -> _CompareLabels:
    """The labels B's picker lists, and what each one names."""
    filter_source = cands.filter_source
    labels = [opt[2] for opt in options]
    label_to_trial = {opt[2]: (opt[0], opt[1]) for opt in options}
    # B's trial ids spelled out part by part, as A's picker shows them.
    composite_b = (
        filter_source.composite_trial_columns if filter_source is not None else ()
    )
    id_display, id_part_names = trial_id_layout(
        cands.combos, composite_cols=composite_b
    )
    label_to_id = {opt[2]: id_display.get(str(opt[1]), str(opt[1])) for opt in options}
    label_display = {
        opt[2]: _compare_label_display(opt[2], str(opt[1]), opt[3], id_display)
        for opt in options
    }
    identity_to_label: dict[tuple[str, ...], str] = {
        (str(opt[0]), str(opt[1])): opt[2] for opt in options
    }
    return _CompareLabels(
        labels,
        label_to_trial,
        label_to_id,
        label_display,
        id_part_names,
        identity_to_label,
    )


def _apply_pending_compare(
    identity_to_label: dict[tuple[str, ...], str], sel_key: str, *, wait: bool = False
) -> None:
    """Point B's picker at the reading a link or settings file names.

    ``wait``: the listed trials stand in for a dataset that isn't here yet, so
    a reading they don't have waits for it."""
    # A `?compare=<pid>:<trial>` deep link parks its ids in
    # `apply_url_preset`; the labels only exist here, so this is where it lands.
    # Consumed once, and only when the pool can actually answer it — a request
    # for a trial the current filters exclude is dropped rather than left to
    # re-point the picker after some later filter change.
    pending = st.session_state.get(PENDING_COMPARE_STATE_KEY)
    if not isinstance(pending, dict):
        return
    wanted = (str(pending.get("participant_id")), str(pending.get("trial_id")))
    if wait and wanted not in identity_to_label:
        return
    st.session_state.pop(PENDING_COMPARE_STATE_KEY, None)
    if wanted in identity_to_label:
        st.session_state[_COMPARE_IDENTITY_KEY] = wanted
        st.session_state[sel_key] = identity_to_label[wanted]
    else:
        # A link or settings file named a B this pool cannot answer — say
        # so, rather than let the default candidate pass for the pair.
        st.warning(
            f"Couldn't restore scanpath B: participant {wanted[0]}'s trial "
            f"{wanted[1]} is not among B's trials. Showing another trial "
            "instead.",
            icon=ICONS["warning"],
        )


def _remembered_compare_identity(
    current: str | None, label_to_trial: dict[str, tuple[str, str]]
) -> tuple[str, ...] | None:
    """The B reading last chosen, by its identity, read through the labels as
    last displayed when the picker's label now names another reading."""
    remembered = st.session_state.get(_COMPARE_IDENTITY_KEY)
    if isinstance(remembered, list):  # as the recovery cache stores it
        remembered = tuple(str(v) for v in remembered)
    if (
        current in label_to_trial
        and isinstance(remembered, tuple)
        and label_to_trial[current] != remembered
    ):
        # An explicit model write selects the label as last displayed. If A
        # reassigned the same label on this run, it still names the previous B.
        for label, participant, trial in st.session_state.get(
            COMPARE_OPTIONS_SNAPSHOT_KEY, ()
        ):
            if label == current:
                remembered = (participant, trial)
                break
    return cast("tuple[str, ...] | None", remembered)


def _settle_compare_choice(
    lab: _CompareLabels,
    options: list[tuple[str, str, str, str]],
    *,
    primary: tuple[str, str],
    cross_dataset: bool,
    sel_key: str,
) -> str:
    """The label B's picker selects, written to its key with B's identity.
    ``primary`` is A's reading; ``cross_dataset``: B is of another dataset."""
    label_to_trial = lab.label_to_trial
    # The same label can name a different participant when A changes text.
    # Selections and step buttons record B's identity while the old labels still apply.
    current = st.session_state.get(sel_key)
    lost_identity = None
    # A's own trial is in B's list, so the two readouts count the same
    # trials — but it is never the *default*: a fresh B is the first candidate
    # that is not A. Only a user's pick (or a link) lands B on A itself.
    default_label = next(
        (
            opt[2]
            for opt in options
            if cross_dataset or (str(opt[0]), str(opt[1])) != primary
        ),
        lab.labels[0],
    )
    remembered = _remembered_compare_identity(current, label_to_trial)
    if isinstance(remembered, tuple) and remembered in lab.identity_to_label:
        current = lab.identity_to_label[remembered]
    elif current not in label_to_trial or remembered is not None:
        if current is not None:
            lost_identity = remembered
        current = default_label
    st.session_state[sel_key] = current
    st.session_state[_COMPARE_IDENTITY_KEY] = tuple(
        str(v) for v in label_to_trial[current]
    )
    if lost_identity is not None:
        st.caption(
            f"`{lost_identity[1]}` is no longer among B's trials. "
            "Showing another trial instead."
        )
    return cast("str", current)


def _publish_compare_options(
    options: list[tuple[str, str, str, str]], sel_key: str
) -> None:
    """Publish B's candidates as rendered, for the next run to read its
    labels by."""
    # Publish the candidates as rendered — label plus identity, because
    # the labels are rebuilt relative to A and only the identity survives A moving.
    snapshot = [(opt[2], str(opt[0]), str(opt[1])) for opt in options]
    if snapshot != st.session_state.get(COMPARE_OPTIONS_SNAPSHOT_KEY):
        # A rerun can stop between publishing the new meanings and drawing B.
        retire_model_editor(sel_key)
    st.session_state[COMPARE_OPTIONS_SNAPSHOT_KEY] = snapshot


def _render_compare_trial_select(
    sel_col: DeltaGenerator, lab: _CompareLabels, editor: ModelMenu, sel_key: str
) -> str | None:
    """B's *Trial B* picker. Returns the label it selects."""
    label_display = lab.label_display
    # The label is shown, like A's *Select trial*, so its help "?" is there.
    selected_compare_label = editor.draw(
        sel_col.container(key=sel_key).selectbox,
        "Trial B",
        vocabulary=tuple(label_display.items()),
        on_change=remember_compare_identity,
        options=lab.labels,
        key=sel_key,
        format_func=lambda v: label_display.get(v, v),
        help=" ".join(
            filter(
                None,
                (
                    f"{SAME_TEXT_MARKER} the same text as the selected trial · "
                    f"{SAME_PARTICIPANT_MARKER} the same participant. "
                    "★ starred · 🏷️ tagged · 📝 has notes.",
                    trial_id_help(lab.id_part_names),
                ),
            )
        ),
    )
    widen_menu(sel_key, [label_display.get(v, v) for v in lab.labels])
    return selected_compare_label


def _render_compare_steps(
    cells: _CompareRowCells,
    lab: _CompareLabels,
    editor: ModelMenu,
    *,
    current: str,
    sel_key: str,
) -> None:
    """B's scrub slider and ◀ ▶ steps, for a pool of more than one candidate;
    linked, the steps move A too."""
    labels = lab.labels
    label_to_id = lab.label_to_id
    n = len(labels)

    def _step_compare(delta: int) -> None:
        commit_trial_choices(SINGLE_TRIAL_ID)
        new_pos = step_within(labels, sel_key, delta)
        if new_pos is not None:
            remember_compare_identity()
        # The link works in both directions — B's ◀ ▶ move A too.
        # A's ids are stable (they don't depend on B), so this steps A's
        # canonical key straight from the list its picker last rendered.
        if compare_step_linked():
            step_within(
                st.session_state.get(trial_options_snapshot_key("single")) or [],
                "single_trial_id",
                delta,
            )

    current_idx = labels.index(current)
    slider_labels = trial_slider_labels(labels, current_idx, label_to_id)
    with cast("DeltaGenerator", cells.slider_col):
        editor.draw(
            st.container(key="single_compare_pos").select_slider,
            "Compare position",
            vocabulary=tuple(label_to_id.items()),
            options=labels,
            key=(sel_key, "__slider"),
            on_change=remember_compare_identity,
            label_visibility="collapsed",
            format_func=lambda value: slider_labels.get(value, value),
            help=f"Move through the {n} trials scanpath B can show.",
        )
    # Mirror of the main picker — linked, a button dies only when
    # *both* lists have run out.
    linked = compare_step_linked()
    primary_options = (
        st.session_state.get(trial_options_snapshot_key("single")) or []
        if linked
        else []
    )
    step_help = (
        " With *Step A and B together* on, this also steps scanpath A."
        if linked
        else ""
    )
    step_col = cast("DeltaGenerator", cells.step_col)
    step_col.button(
        f"◀ {spoken('Previous comparison trial')}",
        wrap=True,
        key="single_compare_prev",
        on_click=_step_compare,
        args=(-1,),
        disabled=current_idx == 0
        and (not linked or at_list_end(primary_options, "single_trial_id", -1)),
        help="Previous trial for scanpath B (Shift + Left arrow)." + step_help,
    )
    step_col.button(
        f"▶ {spoken('Next comparison trial')}",
        wrap=True,
        key="single_compare_next",
        on_click=_step_compare,
        args=(1,),
        disabled=current_idx == n - 1
        and (not linked or at_list_end(primary_options, "single_trial_id", 1)),
        help="Next trial for scanpath B (Shift + Right arrow)." + step_help,
    )


def _render_compare_selector(
    combos: pd.DataFrame,
    selected_participant: str,
    selected_trial: str,
    selected_text: str | None,
    *,
    fixations_filtered: pd.DataFrame | None = None,
    words_filtered: pd.DataFrame | None = None,
    combos_all: pd.DataFrame | None = None,
    words_all: pd.DataFrame | None = None,
    fixations_all: pd.DataFrame | None = None,
    loading_slot: DeltaGenerator | None = None,
    screen_cells: dict[str, Any] | None = None,
    screen_track: bool = False,
    raw_gaze_all: pd.DataFrame | None = None,
) -> tuple[
    str | None,
    str | None,
    SecondaryDataset | None,
    SecondaryDataset | None,
]:
    """The compare-trial (B) selector, rendered above the chips.

    Mirrors the main trial picker: a ``selectbox`` showing the trial id (+ 📄/👤
    markers) and a ``select_slider`` showing the position and previewing other
    IDs while dragging, plus ◀ ▶ step buttons and a sort picker. The sort picker uses
    the main trial picker's generated choices; only its default differs, keeping
    same-text trials first, then same-participant trials, then the rest. The
    overlay layout + A/B-legend config live in the rail's **⚙️ Compare** popover
    (under the Compare toggle).

    A *dataset* picker leads the row: B may come from a different
    corpus entirely, in which case the candidate pool, the narrow-by filters and
    the screen geometry are all that dataset's own. Returns
    ``(participant, trial, source, pool)`` — ``source`` is ``None`` for the
    same-dataset case, while ``pool`` always carries the independently filtered
    B frames from which the selected trial must be extracted.

    B's row is A's row — ``[Dataset B] [Trial B] [scrub slider] [◀ ▶ ⇅ filter]``
    on the same ``SELECTOR_ROW_GRID``. The dataset is therefore resolved from
    session state *before* the row is drawn (``_resolve_compare_source``), since
    how many candidates B has is what decides whether the row has a slider.

    ``loading_slot`` is threaded straight through to
    ``_resolve_compare_source`` so B's own load gets a card + Cancel there.

    The row ends in a screen cell — stored as ``screen_cells["b"]`` for B's
    screen navigator — when B's pool has screens or ``screen_track`` asks for
    one (A's row has one, so the two rows keep the same tracks).

    ``raw_gaze_all`` is A's dataset's samples before A's filters: with
    "This dataset" B's pool is narrowed from them too, so a reading only the
    samples have is offered for B as it is for A.
    """
    names, ready_by_name, reason_by_name = _compare_source_choices()
    filter_source, source_notice = _resolve_compare_source(
        ready_by_name, reason_by_name, loading_slot=loading_slot
    )
    cands = _compare_candidates(
        filter_source,
        (selected_participant, selected_trial, selected_text),
        _SelectorFrames(
            combos,
            words_filtered,
            fixations_filtered,
            combos_all,
            words_all,
            fixations_all,
            raw_gaze_all,
        ),
    )
    cells = _render_compare_row(
        cands,
        (names, ready_by_name),
        screen_cells=screen_cells,
        screen_track=screen_track,
    )
    if not _render_compare_notices(cands, source_notice, ready_by_name):
        return None, None, None, None

    options, editor = _sort_compare_options(cands, cells.sort_col)
    lab = _compare_labels(options, cands)
    sel_key = "single_compare_trial"
    _apply_pending_compare(
        lab.identity_to_label,
        sel_key,
        wait=cands.source is None and sample_data_stands_in(st.session_state),
    )
    current = _settle_compare_choice(
        lab,
        options,
        primary=(str(selected_participant), str(selected_trial)),
        cross_dataset=cands.source is not None,
        sel_key=sel_key,
    )
    _publish_compare_options(options, sel_key)

    selected_compare_label = _render_compare_trial_select(
        cells.sel_col, lab, editor, sel_key
    )
    if len(cands.options) > 1:
        _render_compare_steps(cells, lab, editor, current=current, sel_key=sel_key)

    if selected_compare_label:
        return (*lab.label_to_trial[selected_compare_label], cands.source, cands.pool)
    return None, None, None, None


_CRITICAL_SPAN_BG = "#FCE7F3"  # light pink — critical-span words
_DISTRACTOR_SPAN_BG = "#E5E7EB"  # light grey — distractor-span words
# These highlight backgrounds are always light (they mirror the light stimulus),
# so pin a dark text color too — otherwise the inherited theme text color goes
# light in dark mode and the highlighted text is unreadable (light-on-light).
_HIGHLIGHT_TEXT_COLOR = "#212529"

# Fixed span colours for the known OneStop span columns; other span columns
# cycle through a palette, so the panel works on arbitrary datasets. A field
# is *named* by the dataset's own name for its column (`_field_label`).
_KNOWN_SPAN_BG = {"is_in_aspan": _CRITICAL_SPAN_BG, "is_in_dspan": _DISTRACTOR_SPAN_BG}
# Light backgrounds for any further detected span columns (cycled).
_SPAN_BG_PALETTE = ["#FEF3C7", "#DBEAFE", "#DCFCE7", "#FAE8FF", "#FFE4E6"]
# Substrings that mark a per-word boolean column as a highlightable span, and a
# trial-level column as question/answer content. Dataset-agnostic by design.
_SPAN_NAME_HINTS = ("span", "highlight", "critical", "target", "aoi_of_interest")
_QA_NAME_HINTS = (
    "question",
    "answer",
    "correct",
    "response",
    "prompt",
    "title",
    "instruction",
    "context",
    "heading",
    "subtitle",
)


def _field_label(col: str) -> str:
    """A stimulus / context field's name: the dataset's own for it."""
    return active_all(st.session_state).field_label(col)


def _is_boolish(series: pd.Series) -> bool:
    """True when a column holds only boolean-like values (per-word span flags).

    Accepts real booleans, numeric 0/1, and the string spellings ``True/False``.
    Deliberately excludes string ``"0"``/``"1"`` so a string-typed id column that
    happens to contain only ``"0"``/``"1"`` isn't mistaken for a span flag."""
    if pd.api.types.is_bool_dtype(series):
        return True
    vals = set(series.dropna().unique())
    return bool(vals) and vals <= {
        True,
        False,
        "True",
        "False",
        "true",
        "false",
    }


def _detect_span_columns(trial_words: pd.DataFrame) -> list[str]:
    """Per-word boolean columns that mark a highlightable span (generic).

    Known OneStop spans (``is_in_aspan``/``is_in_dspan``) come first so they keep
    their fixed colours; any further span-like boolean columns follow.
    """
    detected: list[str] = [
        c
        for c in own_columns(trial_words)
        if any(h in c.lower() for h in _SPAN_NAME_HINTS)
        and _is_boolish(trial_words[c])
        and bool(_flag_mask(trial_words[c]).any())
    ]
    known = [c for c in ("is_in_aspan", "is_in_dspan") if c in detected]
    rest = [c for c in detected if c not in known]
    return known + rest


def _detect_question_columns(trial_words: pd.DataFrame) -> list[str]:
    """Trial-level columns holding useful stimulus context.

    Matches columns whose name reads as question/answer/correct/… but excludes
    span-named columns and **per-word-varying boolean** columns: a boolean that
    differs across the trial's words (e.g. a per-word ``response`` mask) is
    span-like data, not a trial-level field, and rendering its first value as
    ``"Response: True"`` would be misleading. A *constant* boolean (e.g.
    ``is_correct``) is a legitimate trial-level field and is kept. Also excludes
    plain numeric columns: an automatically detected context field is
    text or boolean, so
    an unrelated numeric column that merely matches a name hint — e.g. a
    ``response_time_ms`` timing column on a generic upload — would otherwise
    render as a bogus "Response time ms: 120" line.
    """
    out: list[str] = []
    for c in own_columns(trial_words):
        lc = c.lower()
        if c == "comprehension_questions":
            continue  # structured JSON, rendered by _render_comprehension_questions
        if not any(h in lc for h in _QA_NAME_HINTS) or _is_boolish_span(c):
            continue
        col = trial_words[c]
        boolish = _is_boolish(col)
        if boolish and col.dropna().nunique() > 1:
            continue  # per-word-varying boolean → not a trial-level Q&A field
        if not boolish and pd.api.types.is_numeric_dtype(col):
            continue  # a timing/count/id column, not question/answer text
        out.append(c)
    return out


#: Columns the Stimulus & context field picker never offers: the
#: stimulus text itself, word geometry, and the identity columns the trial chips
#: above the plot already carry.
_STIMULUS_FIELD_EXCLUDE = frozenset(
    {
        "text",
        "word_id",
        "line_idx",
        "x",
        "y",
        "width",
        "height",
        "participant_id",
        "trial_id",
        "text_id",
        "comprehension_questions",
    }
)
#: Session keys behind the picker. UI-only in the four-surface sense — they
#: choose what a *panel* lists, not anything a figure renders, so there is nothing
#: for the deep link / CLI / headless API to carry.
_STIMULUS_SPAN_KEY = "stimulus_span_fields"
_STIMULUS_QA_KEY = "stimulus_qa_fields"
_STIMULUS_SIG_KEY = "_stimulus_fields_signature"


@st.cache_data(show_spinner=False)
def _c_stimulus_field_candidates(
    _trial_words: pd.DataFrame,
    cache_key: tuple[Any, ...],  # noqa: ARG001 — the cache key
) -> tuple[list[str], list[str]]:
    """Cached :func:`_stimulus_field_candidates` (house `_c_*` convention).

    The scan is per-column `dropna().nunique()`, which on a wide schema (OneStop
    ships ~60 columns) costs ~5 ms — small in isolation, but this panel renders
    on *every* rerun of the Scanpath view regardless of which subtab is showing,
    so uncached it would cost ~15× what the two name-hint detectors do.
    Keyed on the frame fingerprint like every other `_c_*` wrapper, so an edited
    or re-uploaded corpus re-derives.
    """
    return _stimulus_field_candidates(_trial_words)


def _stimulus_field_candidates(
    trial_words: pd.DataFrame,
) -> tuple[list[str], list[str]]:
    """(span candidates, Q&A candidates) the picker may offer for this trial.

    Wider than what :func:`_detect_span_columns` / :func:`_detect_question_columns`
    pick automatically, and deliberately so — auto-detection has to be
    conservative (a name hint alone would pick a `response_time_ms` column), but
    once the user is choosing explicitly the right pool is *everything shaped
    like* a span or a trial-level field, name hints aside.

    The split is by shape, not by name, and it turns on whether a column *varies
    across the trial's words*: a boolean that changes word to word marks a span,
    a boolean that is constant is a trial-level fact (``is_correct``) and belongs
    with the Q&A fields, exactly as :func:`_detect_question_columns` already
    treats it. Constant non-boolean columns are Q&A candidates too, numeric ones
    included — auto-detection refuses to guess at a numeric, but a deliberately
    picked timing column is a legitimate thing to want on screen.
    """
    spans: list[str] = []
    qa: list[str] = []
    for col in own_columns(trial_words):
        if col in _STIMULUS_FIELD_EXCLUDE:
            continue
        series = trial_words[col]
        varies = series.dropna().nunique() > 1
        if _is_boolish(series) and bool(_flag_mask(series).any()):
            (spans if varies else qa).append(col)
        elif not varies:
            qa.append(col)
    return spans, qa


def _stimulus_fields(
    trial_words: pd.DataFrame,
) -> tuple[list[str], list[str], list[str], list[str]]:
    """The span + Q&A columns to render, honouring the user's picks.

    Auto-detection stays the *default*; the picker only overrides it. The stored
    choice is re-seeded whenever the dataset changes shape — switching to another
    corpus should go back to what that corpus auto-detects, rather than leaving
    the panel empty because none of the previous dataset's columns exist — but is
    left alone otherwise, so stepping through trials doesn't undo a choice.

    Returns ``(spans, qa)`` and also the option pools, so the picker beside it
    doesn't scan the frame a second time.
    """
    span_options, qa_options = _c_stimulus_field_candidates(
        trial_words, frame_fingerprint(trial_words)
    )
    # The signature is the *column set*, not the derived option pools. Those are
    # computed from this trial's slice, so a trial whose critical span happens to
    # be empty classifies that column differently — and keying the re-seed on
    # them would silently reset the user's picks on that trial, which is the
    # opposite of what the paragraph above promises.
    signature = tuple(map(str, own_columns(trial_words)))
    if (
        st.session_state.get(_STIMULUS_SIG_KEY) != signature
        or _STIMULUS_SPAN_KEY not in st.session_state
        or _STIMULUS_QA_KEY not in st.session_state
    ):
        st.session_state[_STIMULUS_SIG_KEY] = signature
        st.session_state[_STIMULUS_SPAN_KEY] = _detect_span_columns(trial_words)
        st.session_state[_STIMULUS_QA_KEY] = _detect_question_columns(trial_words)
    spans: list[str] = [
        c for c in st.session_state.get(_STIMULUS_SPAN_KEY, []) if c in span_options
    ]
    qa: list[str] = [
        c for c in st.session_state.get(_STIMULUS_QA_KEY, []) if c in qa_options
    ]
    return spans, qa, span_options, qa_options


def _restore_stimulus_fields() -> None:
    """Let the next run detect both field lists from the current reading."""
    st.session_state.pop(_STIMULUS_SIG_KEY, None)


def _render_stimulus_field_picker(
    host: DeltaGenerator, span_options: list[str], qa_options: list[str]
) -> None:
    """The ⚙️ Fields popover: which columns this panel highlights and lists.

    Name hints alone make the panel generic only when the column *names*
    cooperate — a corpus whose critical span is called `focus_region`, or whose
    question column is `q_text`, would get nothing. This is the escape hatch:
    name hints pick the defaults, and anything they miss (or wrongly include) is
    one click away.

    Takes the option pools rather than the frame: `_stimulus_fields` has already
    derived them for this run, and re-deriving here would scan the words frame a
    second time on every rerun.
    """
    if not span_options and not qa_options:
        return
    with host.popover(f"{ICONS['settings']} Fields", width="content"):
        st.caption(
            "Choose which words to highlight and which details to show below the passage. "
            "These choices affect only this panel."
        )
        if span_options:
            labeled(
                st,
                "multiselect",
                "Highlighted spans",
                options=span_options,
                format_func=_field_label,
                key=_STIMULUS_SPAN_KEY,
                editor=ModelMenu(),
                vocabulary=tuple((c, _field_label(c)) for c in span_options),
                help="Choose true/false word columns. Each column highlights "
                "its matching words in the text and adds a summary below.",
            )
        if qa_options:
            labeled(
                st,
                "multiselect",
                "Context fields",
                options=qa_options,
                format_func=_field_label,
                key=_STIMULUS_QA_KEY,
                editor=ModelMenu(),
                vocabulary=tuple((c, _field_label(c)) for c in qa_options),
                help="Choose fields with one value for the reading, such as a title, question or answer.",
            )
        st.button(
            "Restore detected fields",
            key="restore_stimulus_fields",
            on_click=_restore_stimulus_fields,
            help="Replace both selections with the fields detected by name for this reading.",
        )


_ANSWER_YES_COLOR = "#198754"
_ANSWER_NO_COLOR = "#dc3545"


def _literal(value: object) -> str:
    """A dataset value as literal text inside the panel's app-owned HTML.

    Interpolated into Markdown, a question, answer or context value such as
    ``![x](https://host/pixel)`` would fetch a remote image, and ``**answer**``
    would come out bold. Escaped into an HTML block they are inert —
    Markdown, Streamlit's ``:colour[…]`` / emoji / LaTeX syntax and tags all
    show as the characters they are. Line breaks become ``<br>``: a blank line
    would end the HTML block and hand the rest back to the Markdown parser.
    """
    text = html.escape(str(value)).replace("\r\n", "\n").replace("\r", "\n")
    return text.replace("\n", "<br>")


def _context_block_html(lines: list[str]) -> str:
    """The Stimulus & context fields as one block, a line per field."""
    body = "".join(f'<div class="sps-context-line">{line}</div>' for line in lines)
    return f'<div class="sps-context" style="line-height:1.6">{body}</div>'


def _field_label_html(col: str) -> str:
    """``<b>name:</b>`` for a context field, with its description as a tooltip."""
    tip = field_help(col, active_all(st.session_state))
    title = f' title="{html.escape(tip)}"' if tip else ""
    return f"<b{title}>{_literal(_field_label(col))}:</b>"


def _context_html(body: str) -> None:
    """One app-owned line of the Stimulus & context panel (values `_literal`)."""
    st.markdown(f'<div class="sps-context-line">{body}</div>', unsafe_allow_html=True)


def _answer_mark(*, value: bool, yes: str, no: str) -> str:
    color, text = (_ANSWER_YES_COLOR, yes) if value else (_ANSWER_NO_COLOR, no)
    return f'<span style="color:{color};">{text}</span>'


def _render_comprehension_questions(trial_words: pd.DataFrame) -> None:
    """Render structured comprehension questions for the trial's stimulus.

    Parses the ``comprehension_questions`` JSON column (MultiplEYE) into a list of
    questions, each with the target (✓ reference answer) and distractors. The
    corpus records no per-reader answer, so the target is shown as the key only —
    not as a 'selected'/'correct' result. No-op when the column is absent or
    empty; records it cannot read are skipped with one warning
    (:func:`parse_comprehension_questions`)."""
    raw = _first_str(trial_words, "comprehension_questions")
    if not raw:
        return
    questions, skipped = parse_comprehension_questions(raw)
    if skipped:
        st.warning(
            f"{plural(skipped, 'comprehension question record')} in this trial's "
            f"{md_literal(_field_label('comprehension_questions'))} could not be read "
            "and " + ("is" if skipped == 1 else "are") + " not shown.",
            icon=ICONS["warning"],
        )
    if not questions:
        return
    _context_html("<b>Comprehension questions</b>")
    for q in questions:
        head = f"<b>Q{_literal(q.number)}</b>"
        if q.condition:
            head += f" · <i>{_literal(q.condition)}</i>"
        options = []
        if q.target:
            options.append(f"<li>✓ {_literal(q.target)}</li>")
        options += [f"<li>{_literal(d)}</li>" for d in q.distractors]
        listed = f'<ul style="margin:0.2rem 0 0.6rem;">{"".join(options)}</ul>'
        _context_html(f"{head}: {_literal(q.question)}" + (listed if options else ""))


def _is_boolish_span(col: str) -> bool:
    """A name that reads as a span flag rather than a Q&A text field."""
    return any(h in col.lower() for h in _SPAN_NAME_HINTS)


def _span_bg_for(col: str, idx: int) -> str:
    """Background colour for a span column (fixed for OneStop, palette otherwise)."""
    if col in _KNOWN_SPAN_BG:
        return _KNOWN_SPAN_BG[col]
    return _SPAN_BG_PALETTE[idx % len(_SPAN_BG_PALETTE)]


def _ordered_words(trial_words: pd.DataFrame) -> pd.DataFrame:
    """Return trial_words sorted into reading order."""
    for col in ("word_id", "IA_ID"):
        if col in trial_words.columns:
            return trial_words.sort_values(col)
    return trial_words


def _render_paragraph_with_spans(
    trial_words: pd.DataFrame,
    span_bg: dict[str, Any] | None = None,
    *,
    phrase: Phrase | None = None,
) -> None:
    """Render the stimulus text with each detected span column highlighted.

    ``span_bg`` maps a per-word boolean span column → its highlight background
    (e.g. ``is_in_aspan`` → pink). When omitted, span columns are auto-detected.
    Falls back to plain text when no span columns are present, so it works on any
    dataset, not just OneStop."""
    if "text" not in trial_words.columns or trial_words.empty:
        return
    ordered = _ordered_words(trial_words)
    if span_bg is None:
        cols = _detect_span_columns(ordered)
        span_bg = {c: _span_bg_for(c, i) for i, c in enumerate(cols)}
    # Even with no span the text goes through the escaped HTML path: `st.write`
    # would read a word as Markdown.
    active = [c for c in span_bg if c in ordered.columns]
    texts = ordered["text"].fillna("").astype(str).tolist()
    masks = {c: _flag_mask(ordered[c]).tolist() for c in active}
    parts: list[str] = []
    for i, raw_word in enumerate(texts):
        word = html.escape(raw_word)
        if phrase and phrase.start <= i <= phrase.end:
            word = f'<u style="text-underline-offset:3px;text-decoration-thickness:3px">{word}</u>'
        bg = ""
        for col in active:  # first matching span wins (known spans listed first)
            if masks[col][i]:
                bg = span_bg[col]
                break
        if bg:
            parts.append(
                f'<span style="background-color:{bg};color:{_HIGHLIGHT_TEXT_COLOR};'
                f'padding:0 2px;border-radius:2px;">{word}</span>'
            )
        else:
            parts.append(word)
    html_body = " ".join(parts)
    st.markdown(
        f'<div style="line-height:1.6;">{html_body}</div>',
        unsafe_allow_html=True,
    )


def _span_text(trial_words: pd.DataFrame, mask_col: str) -> str:
    """Return the joined text of words where mask_col is True."""
    if mask_col not in trial_words.columns or "text" not in trial_words.columns:
        return ""
    ordered = _ordered_words(trial_words)
    mask = _flag_mask(ordered[mask_col])
    return " ".join(
        cast("list[str]", ordered.loc[mask, "text"].fillna("").astype(str).tolist())
    )


def _first_str(df: pd.DataFrame, col: str) -> str | None:
    """First non-null value of ``col`` as a string, or None."""
    if col in df.columns:
        vals = df[col].dropna()
        if not vals.empty:
            return str(vals.iloc[0])
    return None


def _reading_stimulus_image(
    words: pd.DataFrame, fixations: pd.DataFrame, source: str | None = None
) -> tuple[str, tuple[int, int], tuple[float, float]] | None:
    """One reading's own stimulus page: ``(path, size, origin)``, or ``None``.

    `plots.reading_stimulus_image` — the resolver the headless
    ``show_stimulus_image`` uses too — vetted by `_servable_image_path`.
    ``source`` names the dataset the rows come from (``None``: the active one).
    """
    return reading_stimulus_image(
        words, fixations, allow=lambda path: _servable_image_path(path, source)
    )


def _servable_image_path(path: str | None, source: str | None = None) -> str | None:
    """``path`` if the server may read it into a figure, else ``None``.

    The stimulus layer reads the file off the *server's* disk and sends it to the
    browser as a data URI. On a local run that is the user's own disk, so any
    path goes. With local file access off (``SCANPATH_LOCAL_FS=0``, a shared
    deployment) an **uploaded** dataset's ``image_path`` is only a column someone
    typed — the image-folder step that fills it legitimately needs local access —
    so honouring it would let an upload read any PNG on the server. Paths the app
    resolved itself (the bundled demo, a server-side corpus) are unaffected.
    ``source`` is the dataset the path came from (``None``: the active one) —
    a comparison's B can come from another.
    """
    if not path:
        return None
    from scanpath_studio.ui.dataset_registry import local_filesystem_enabled

    if local_filesystem_enabled():
        return path
    from scanpath_studio.shared.constants import UPLOAD_CHOICE

    if source is None:
        source = current_dataset_token()
    if source == UPLOAD_CHOICE or source in (st.session_state.get("_datasets") or {}):
        return None
    return path


def _first_bool(df: pd.DataFrame, col: str) -> bool | None:
    """First non-null value of ``col`` as a bool, or None when absent, empty or
    not a true/false spelling (:func:`data.coerce_bool_or_na` — ``"False"`` is
    false)."""
    if col in df.columns:
        vals = df[col].dropna()
        if not vals.empty:
            flag = coerce_bool_or_na(vals.iloc[:1]).iloc[0]
            return None if pd.isna(flag) else bool(flag)
    return None


def _span_fixated_note(
    trial_words: pd.DataFrame,
    trial_fixations: pd.DataFrame | None,
    mask_col: str,
) -> str:
    """Inline HTML note: was the span fixated, and for how long?

    Counts fixations falling inside any of the span's word boxes — a quick
    "did the reader actually look at the answer?" check tying the scanpath to
    comprehension. Returns "" when fixations or the span column are absent."""
    if (
        trial_fixations is None
        or trial_fixations.empty
        or mask_col not in trial_words.columns
    ):
        return ""
    span_words = trial_words[_flag_mask(trial_words[mask_col])]
    if span_words.empty:
        return ""
    from scanpath_studio.analysis.measures import (
        fixation_in_text_mask,
        total_fixation_ms,
    )

    mask = fixation_in_text_mask(trial_fixations, span_words)
    n = int(mask.sum())
    if n == 0:
        return ' <span style="color:#dc3545;">— not fixated</span>'
    dwell = total_fixation_ms(trial_fixations.loc[mask])
    fixed = plural(n, "fixation") + (f", {dwell:.0f} ms" if pd.notna(dwell) else "")
    return f' <span style="color:#198754;">— {fixed}</span>'


def _render_paragraph_panel(
    trial_words: pd.DataFrame,
    *,
    trial_fixations: pd.DataFrame | None = None,
    reading_words: pd.DataFrame | None = None,
    expanded: bool = True,
    bare: bool = False,
) -> None:
    """Render the stimulus-text + questions panel, generically.

    Detects the dataset's text-span columns (any boolean per-word column whose
    name reads as a span/highlight) and question/answer columns (any trial-level
    column whose name reads as question/answer/correct), so it works on any
    corpus — not just OneStop. Known OneStop columns keep their friendly labels
    and span colours. Each span is annotated
    with whether it was fixated when ``trial_fixations`` is given. Skips silently
    when no word text is available. ``bare=True`` drops the expander wrapper so
    the panel can sit directly inside a subtab.

    ``reading_words`` is the whole reading when ``trial_words`` is one screen
    of it. Which columns the panel offers and picks by default is decided on
    the whole reading, so a screen none of whose words is in a span (a title)
    neither drops the reader's span choice nor leaves the later screens without
    one."""
    if "text" not in trial_words.columns or trial_words.empty:
        if bare:
            # The subtab is on screen, so an empty body reads as broken.
            # The stimulus comes from the Words table — a raw-gaze-only or a
            # fixations-only trial has none.
            st.caption(
                f"{ICONS['info']} No stimulus text for this selection. Try another "
                "trial or check the text column in the Words table."
            )
        return
    # The name-hint detection supplies the defaults; the ⚙️ Fields popover
    # is what lets a corpus whose columns are named differently use the panel.
    span_cols, qa_cols, span_options, qa_options = _stimulus_fields(
        trial_words if reading_words is None or reading_words.empty else reading_words
    )
    span_bg = {c: _span_bg_for(c, i) for i, c in enumerate(span_cols)}

    container = (
        st.container() if bare else st.expander("Stimulus & context", expanded=expanded)
    )
    with container:
        phrase_col, picker_col = st.columns([9, 1.4], vertical_alignment="top")
        _render_stimulus_field_picker(picker_col, span_options, qa_options)
        with phrase_col:
            phrase = (
                render_phrase(trial_words, data_panel.select_aois) if bare else None
            )
        _render_paragraph_with_spans(trial_words, span_bg, phrase=phrase)

        spans = _span_lines(trial_words, trial_fixations, span_cols, span_bg)
        if spans:
            st.markdown("#### Highlighted spans")
            st.markdown(_context_block_html(spans), unsafe_allow_html=True)

        # MultiplEYE structured comprehension questions (target + distractors).
        _render_comprehension_questions(trial_words)
        if lines := _qa_lines(trial_words, qa_cols):
            st.markdown("#### Context")
            st.markdown(_context_block_html(lines), unsafe_allow_html=True)


def _qa_lines(trial_words: pd.DataFrame, qa_cols: list[str]) -> list[str]:
    """The trial's question and answer fields, as the context block's lines."""
    # Trial context fields, generically. Keep OneStop's combined
    # "selected X · ✓ correct" answer line when both columns are present.
    # Every value goes in as literal text (`_literal`); only the labels,
    # marks and layout around it are the app's own markup. Every line goes
    # into ONE block — one element per line draws the lines on top of each
    # other.
    lines: list[str] = []
    question_cols = [c for c in qa_cols if "question" in c.lower()]
    for col in question_cols:
        val = _first_str(trial_words, col)
        if val:
            lines.append(f"{_field_label_html(col)} {_literal(val)}")

    rendered = set(question_cols)
    if "selected_answer" in qa_cols and "is_correct" in qa_cols:
        lines.extend(_answer_line(trial_words))
        rendered.update({"selected_answer", "is_correct"})

    # Any remaining detected answer/correct columns, rendered generically.
    for col in qa_cols:
        if col in rendered:
            continue
        label = f"{_field_label_html(col)} "
        bval = _first_bool(trial_words, col) if "correct" in col.lower() else None
        if bval is not None:
            lines.append(label + _answer_mark(value=bval, yes="✓ yes", no="✗ no"))
        else:
            val = _first_str(trial_words, col)
            if val:
                lines.append(label + _literal(val))
    return lines


def _answer_line(trial_words: pd.DataFrame) -> list[str]:
    """OneStop's "selected X · ✓ correct" answer line, when either is given."""
    answer_val = _first_str(trial_words, "selected_answer")
    correct = _first_bool(trial_words, "is_correct")
    if not (answer_val or correct is not None):
        return []
    bits = []
    if answer_val:
        bits.append(f"selected <b>{_literal(answer_val)}</b>")
    if correct is not None:
        bits.append(_answer_mark(value=correct, yes="✓ correct", no="✗ incorrect"))
    return ["<b>Answer:</b> " + " · ".join(bits)]


def _span_lines(
    trial_words: pd.DataFrame,
    trial_fixations: pd.DataFrame | None,
    span_cols: list[str],
    span_bg: dict[str, str],
) -> list[str]:
    """Each highlighted span's text and, with fixations, whether it was
    fixated, as the context block's lines."""
    lines: list[str] = []
    for col in span_cols:
        span_str = _span_text(trial_words, col)
        if not span_str:
            continue
        note = _span_fixated_note(trial_words, trial_fixations, col)
        lines.append(_span_summary_html(col, span_str, span_bg[col], note))
    return lines


def _span_summary_html(col: str, span_str: str, bg: str, note: str) -> str:
    """Markup for one "<span label>: <span text>" line in the stimulus panel.

    Split out of ``_render_paragraph_panel`` so the escaping is testable without
    a Streamlit runtime. Both data-derived values — the column name and the
    stimulus text joined out of the words table — are HTML-escaped: this
    goes through ``unsafe_allow_html=True`` and Streamlit's markdown path runs
    no sanitizer, so a corpus containing markup would otherwise inject it into
    the page. ``note`` is tool-generated markup and ``bg`` comes from the fixed
    ``_SPAN_BG_PALETTE``, so both stay raw.
    """
    return (
        f'<span style="background-color:{bg};'
        f'color:{_HIGHLIGHT_TEXT_COLOR};padding:0 4px;border-radius:2px;">'
        f"{_field_label_html(col)}</span> "
        f"{html.escape(span_str)}{note}"
    )


def _in_text_fixation_value(
    trial_words: pd.DataFrame, trial_fixations: pd.DataFrame
) -> str | None:
    """Concise "in / total" count of fixations that landed inside a word box.

    A compact value for the trial summary table. Returns None when there's
    nothing to count."""
    if trial_words.empty or trial_fixations.empty:
        return None
    from scanpath_studio.analysis.measures import fixation_in_text_mask

    mask = fixation_in_text_mask(trial_fixations, trial_words)
    n_total = len(mask)
    if n_total == 0:
        return None
    n_in = int(mask.sum())
    return f"{n_in} / {n_total}"


def _raw_gaze_missing_note(
    *,
    shown: bool,
    trial_has_raw_gaze: bool,
    comparing: bool = False,
    compare_has_raw_gaze: bool = False,
    screen: bool = False,
) -> str:
    """The warning for a 🔵 Raw gaze switch with nothing to draw, or ``""``.

    A comparison draws each reading's samples, so it names the reading
    that has none — and says nothing when both have some.

    Outside Compare it says the samples are missing *here* — the switch
    is live because the dataset has samples, on other trials or screens — so
    the layer does not look broken. ``screen`` names a multipart trial's screen.
    """
    if not shown:
        return ""
    if not comparing:
        where = "screen" if screen else "trial"
        return "" if trial_has_raw_gaze else f"No raw-gaze samples on this {where}."
    if trial_has_raw_gaze and compare_has_raw_gaze:
        return ""
    if not (trial_has_raw_gaze or compare_has_raw_gaze):
        return "Raw gaze not available for either trial."
    return f"Raw gaze not available for scanpath {'B' if trial_has_raw_gaze else 'A'}."


def _no_fixations_note(
    *,
    trial_has_fixations: bool,
    trial_has_raw_gaze: bool,
    raw_gaze_shown: bool,
    animate_requested: bool,
    compare_requested: bool,
    drawable_samples: bool = True,
    screen: bool = False,
) -> str:
    """What a trial with no fixations shows, and what it cannot.

    Said with the plot, because the rail alone can only grey a control: a
    raw-gaze-only trial draws its samples as recorded and nothing else of the
    scanpath, and "nothing is detected from the samples" is the fact that
    explains every greyed control at once. ``""`` for a trial with fixations,
    and for a words-only trial that asked for neither mode (its figure is its
    text, and nothing is missing from it that the rail does not already say).
    ``screen`` says the view shows one of the trial's screens, which can lack
    fixations while the trial's other screens have them.
    """
    if trial_has_fixations:
        return ""
    where = "screen" if screen else "trial"
    resolved = ""
    if animate_requested:
        resolved = " Playback needs a visible raw gaze layer with timestamped screen positions."
    if compare_requested:
        resolved += " Compare needs a second reading to draw."
    if not trial_has_raw_gaze:
        return (
            f"{ICONS['info']} This {where} has no fixations.{resolved}"
            if resolved
            else ""
        )
    shown = (
        "Its gaze samples are drawn as recorded."
        if raw_gaze_shown
        else f"Turn on {ICONS['raw_gaze']} **Raw gaze** to draw its gaze samples."
    )
    if not drawable_samples:
        shown = "None of its gaze samples have usable values on both selected axes."
    return (
        f"{ICONS['info']} **Raw gaze only.** There are no fixations "
        f"{'on this screen' if screen else 'in this trial'}. {shown} "
        ""
        "Scanpath Studio does not detect fixations from gaze samples."
        f"{resolved}"
    )


def _full_screen_note(
    viz_settings: dict[str, Any], canvas_width: float, canvas_height: float
) -> str:
    """The caption under a figure that shows part of the screen, cropped to
    its data or to its own axis ranges, else ``""``: what is shown, and where
    to see all of it."""
    limits = [(axis, viz_settings.get(f"{axis}_range")) for axis in ("x", "y")]
    set_limits = [(axis, pair) for axis, pair in limits if pair is not None]
    if not set_limits and viz_settings.get("fit_to_monitor", True):
        return ""
    try:
        width, height = int(canvas_width), int(canvas_height)
    except (TypeError, ValueError):
        return ""
    if width <= 0 or height <= 0:
        return ""
    if set_limits:
        shown = ", ".join(
            f"{axis.upper()} {pair[0]:g}–{pair[1]:g} px" for axis, pair in set_limits
        )
        return (
            f"Axis range set: {shown}. The full screen is {width}×{height}; set "
            "**Figure → Screen & framing → Axis range** back to Auto to follow "
            "the screen or the crop."
        )
    return (
        f"Cropped to the data. The full screen is {width}×{height}; turn off "
        "**Figure → Screen & framing → Crop to data** to show all of it."
    )


def _trial_duration_ms(trial_fixations: pd.DataFrame) -> float | None:
    """First fixation onset to last fixation offset, in ms — the span the
    replay's *Trial time* runs over.

    ``None`` unless the data recorded the onsets — the replay's own rule,
    `measures.fixation_clock`. A table with no onset column (PoTeC) is numbered
    0, 1, 2, … by normalization, and that span read as milliseconds would be a
    "trial" of a second beside a minute of fixations; laying the fixations end
    to end instead would only repeat *Total fixation time*."""
    from scanpath_studio.analysis.measures import fixation_clock

    if not {"timestamp_ms", "duration_ms"} <= set(trial_fixations.columns):
        return None
    ordered = in_fixation_order(trial_fixations)
    onsets, recorded = fixation_clock(ordered)
    if not recorded:
        return None
    duration = pd.to_numeric(ordered["duration_ms"], errors="coerce").to_numpy(
        dtype=float, na_value=np.nan
    )
    if not len(onsets) or not np.isfinite(duration[onsets == onsets[-1]]).all():
        return None
    return float(np.nanmax(onsets + duration))


def _duration_label(fixations: pd.DataFrame) -> str:
    if SCREEN_ID in fixations and fixations[SCREEN_ID].nunique() == 1:
        return "Screen duration (s)"
    return SUMMARY_CHIP_FIELDS["@trial_duration_s"]


def _summary_rows(
    trial_words: pd.DataFrame,
    trial_fixations: pd.DataFrame,
    trial_raw_gaze: pd.DataFrame | None = None,
    *,
    gaze_samples: int | None = None,
) -> list[dict[str, Any]]:
    """Field/Value rows summarising a trial — totals + in-text fixation count.

    ``gaze_samples`` is the sample count when the caller has the count but not
    the samples — Compare's B, whose count is cached; it stands in for
    ``len(trial_raw_gaze)``.

    Part of the metadata table, so a trial's headline numbers live in one place.

    **A row is written only for a number that was measured** — otherwise a
    raw-gaze-only trial would read "Total fixation time (s) = 0.0 · Number of
    fixations = 0", two measured zeros for two things nobody measured, and a
    words-only one the same.
    Reading time needs a recorded dwell time or fixations to sum, the word count
    a words table, the fixation count fixations; a row with nothing behind it is
    left out, and the chip table skips a field with no row. The sample count is
    a raw-gaze trial's own headline number, so it is a row whenever the trial
    has samples."""
    stats = compute_trial_stats(trial_words, trial_fixations)
    has_words = trial_words is not None and not trial_words.empty
    has_fixations = trial_fixations is not None and not trial_fixations.empty
    recorded_dwell = (
        has_words
        and "trial_dwell_time_ms" in trial_words.columns
        and bool(
            pd.to_numeric(trial_words["trial_dwell_time_ms"], errors="coerce")
            .notna()
            .any()
        )
    )
    rows = []
    if (recorded_dwell or has_fixations) and pd.notna(stats["total_reading_time_s"]):
        rows.append(
            {
                "Field": SUMMARY_CHIP_FIELDS["@reading_time_s"],
                "Value": f"{stats['total_reading_time_s']:.1f}",
            }
        )
    duration_ms = _trial_duration_ms(trial_fixations) if has_fixations else None
    if duration_ms is not None:
        rows.append(
            {
                "Field": _duration_label(trial_fixations),
                "Value": f"{duration_ms / 1000:.1f}",
            }
        )
    if has_words:
        rows.append({"Field": "Number of words", "Value": f"{stats['word_count']:,}"})
    if has_fixations:
        rows.append(
            {"Field": "Number of fixations", "Value": f"{stats['fixation_count']:,}"}
        )
    in_text = _in_text_fixation_value(trial_words, trial_fixations)
    if in_text is not None:
        rows.append({"Field": "Fixations in word boxes", "Value": in_text})
    if gaze_samples is None and trial_raw_gaze is not None:
        gaze_samples = len(trial_raw_gaze)
    if gaze_samples:
        rows.append(
            {
                "Field": SUMMARY_CHIP_FIELDS["@gaze_sample_count"],
                "Value": f"{gaze_samples:,}",
            }
        )
    return rows


# Row-wise palette for the trial-metadata table. Picked light so the text
# stays readable. `is_correct` keeps the row background neutral but tints
# the value text green/red — a background there would clash with the
# ✓ / ✗ color.
_DIFFICULTY_COLORS = {"ele": "#d4edda", "adv": "#fff3cd"}
_REPEAT_COLOR = "#cfe2ff"  # light blue — clearly distinct from the Ele/Adv tints
_PREVIEW_COLOR = "#DBEAFE"  # light blue — Hunting/preview trials


def _build_studio_config(
    *,
    selected_participant: str,
    selected_trial: str,
    canvas_width: int,
    canvas_height: int,
    x_field: str,
    y_field: str,
    figure_settings: dict[str, Any],
    viz_settings: dict[str, Any],
    base_font_size: int,
    trial_raw_gaze: pd.DataFrame,
    font_family: str,
    data_source: str | None,
    app_version: str,
    exported_at: str,
    compare_styles: list[Any] | None = None,
) -> dict[str, Any]:
    """Build Share's settings file using the bundle's serializer."""
    from scanpath_studio.figures.plot_config import build_plot_config
    from scanpath_studio.ui.dataset_setup import active_setup_snapshot

    snapshot = active_setup_snapshot()
    return build_plot_config(
        ViewRequest(
            mode=Mode.requested(cast("Mapping[str, object]", st.session_state)),
            participant=selected_participant,
            trial=selected_trial,
            screen=str(st.session_state["single_screen_id"])
            if st.session_state.get("single_screen_id") not in (None, "")
            else None,
            canvas=(canvas_width, canvas_height),
            base_font_size=base_font_size,
            font_family=font_family,
            settings={
                **viz_settings,
                "fit_to_monitor": True,
                **figure_settings,
                "x_field": x_field,
                "y_field": y_field,
            },
            autoplay=bool(viz_settings.get("anim_autoplay", True)),
            playback_speed=float(
                st.session_state.get("single_playback_speed", 1.0) or 1.0
            ),
            illustration_label=viz_settings.get("illustration_label", "Auto"),
            drift_correction=viz_settings.get("align_algorithm"),
            drift_connectors=bool(viz_settings.get("align_connectors")),
        ),
        viz_settings=viz_settings,
        gaze_points=len(trial_raw_gaze),
        data_source=_dataset_label(data_source) if data_source else None,
        app_version=app_version,
        exported_at=exported_at,
        compare_styles=compare_styles,
        state=st.session_state,
        setup_provenance=(
            {
                "provenance": {g: str(p) for g, p in snapshot.provenance.items()},
                "viewing_distance_provenance": snapshot.viewing_distance_provenance,
            }
            if snapshot is not None
            else None
        ),
        print_size=_print_size_setting(),
    )


def _drawn_filters(viz_settings: dict[str, Any], slot: int) -> dict[str, Any]:
    """Compared scanpath ``slot``'s own filters as the figure has them, without
    the rules `_drop_idle_rules` turned off."""
    filters = compare_filters(slot)
    styles = [
        viz_settings.get("compare_style_b"),
        *(viz_settings.get("compare_styles_extra") or ()),
    ]
    drawn = styles[slot - 1] if slot <= len(styles) else None
    if drawn:
        filters["fixation_flags"] = drawn["fixation_flags"]
    return filters


def _current_figure_config(
    selected_participant: str,
    selected_trial: str,
    canvas_width: int,
    canvas_height: int,
    *,
    x_field: str,
    y_field: str,
    figure_settings: dict[str, Any],
    viz_settings: dict[str, Any],
    base_font_size: int,
    trial_raw_gaze: pd.DataFrame,
    font_family: str,
) -> dict[str, Any]:
    """The current figure and both readers' styles for Share and manuscript proofs."""
    from datetime import datetime

    from scanpath_studio import __version__

    # Per-scanpath comparison styling (cmp{idx}_* widget keys, seeded by
    # controls._seed_compare_styles). Save the RAW values so they restore 1:1 —
    # the saccade style stays the friendly label ("Solid"), not the resolved dash.
    # A and B always, then each C or D the file names after B in
    # ``selection.compared``, in that order, so entry 3 styles the file's
    # first one after B even when that is D;
    # without drawn extras, every row Compare shows.
    extras = shared_extras(st.session_state)
    indices = (
        [0, 1, *(reading.slot for reading in extras)]
        if extras
        else [idx for idx, _name in shown_compare_scanpaths()]
    )
    compare_styles = [
        {
            "fixation_color": st.session_state.get(f"cmp{idx}_fixation_color"),
            "saccade_color": st.session_state.get(f"cmp{idx}_saccade_color"),
            "saccade_style": st.session_state.get(f"cmp{idx}_saccade_style", "Solid"),
            "saccade_width": float(
                st.session_state.get(f"cmp{idx}_saccade_width", DEFAULT_SACCADE_WIDTH)
            ),
            "marker_size_range": [
                int(s)
                for s in st.session_state.get(
                    f"cmp{idx}_marker_size_range", DEFAULT_MARKER_SIZE_RANGE
                )
            ],
            "hollow_fixations": bool(
                st.session_state.get(f"cmp{idx}_hollow_fixations", False)
            ),
            "fixation_opacity": float(
                st.session_state.get(f"cmp{idx}_fixation_opacity", 1.0)
            ),
            # The A/B legend label override ("" = the auto label).
            "label_pattern": st.session_state.get(f"cmp{idx}_label_pattern") or "",
            # The word-box outline override ("" = the scanpath's colour).
            "word_box_color": st.session_state.get(f"cmp{idx}_word_box_color") or "",
            # The word-box fill override ("" = the figure's fill).
            "word_box_fill_color": st.session_state.get(f"cmp{idx}_word_box_fill_color")
            or "",
            # The word-box opacities (None = the figure's).
            "word_box_line_opacity": st.session_state.get(
                f"cmp{idx}_word_box_line_opacity"
            ),
            "word_box_fill_opacity": st.session_state.get(
                f"cmp{idx}_word_box_fill_opacity"
            ),
            # The raw-gaze colour override ("" = the scanpath's colour).
            "raw_gaze_color": st.session_state.get(f"cmp{idx}_raw_gaze_color") or "",
            # The heatmap colour-scale override ("" = the figure's).
            "heatmap_colorscale": st.session_state.get(f"cmp{idx}_heatmap_colorscale")
            or "",
        }
        for idx in indices
    ]
    for idx, style in zip(indices[1:], compare_styles[1:], strict=True):
        style.update(_drawn_filters(viz_settings, idx))
    config = _build_studio_config(
        selected_participant=selected_participant,
        selected_trial=selected_trial,
        canvas_width=canvas_width,
        canvas_height=canvas_height,
        x_field=x_field,
        y_field=y_field,
        figure_settings=figure_settings,
        viz_settings=viz_settings,
        base_font_size=base_font_size,
        trial_raw_gaze=trial_raw_gaze,
        font_family=font_family,
        data_source=current_dataset_token(),
        app_version=__version__,
        exported_at=datetime.now().isoformat(timespec="seconds"),
        compare_styles=compare_styles,
    )

    # A requested overlay may draw two panels, or only A if B has no
    # visible fixations. Keep what the user saw alongside the editor switches.
    view = st.session_state.get(SNIPPET_STATE_KEY)
    if isinstance(view, ViewRequest) and (
        view.participant,
        view.trial,
        view.screen,
    ) == (
        str(selected_participant),
        str(selected_trial),
        config["selection"].get("screen_id"),
    ):
        labels = view.compare.labels if view.compare else None
        if view.mode is Mode.CO_REPLAY and view.compare:
            labels = (view.settings["label_a"], view.settings["label_b"])
        extra_labels = (
            [reading.label for reading in view.compare.extras] if (view.compare) else []
        )
        config["figure_text"] = {
            "title": view.title,
            "caption": view.caption,
            **({"labels": list(labels)} if labels else {}),
            # C's and D's, in the order the selection lists them.
            **({"extra_labels": extra_labels} if any(extra_labels) else {}),
        }
        actual: dict[str, object] = {}
        if view.screen is not None and view.canvas:
            actual["canvas_px"] = {"width": view.canvas[0], "height": view.canvas[1]}
        if view.mode.value != config["mode"]:
            actual["mode"] = view.mode.value
        if other := view.compare:
            if other.layout != parse_field(
                "layout", config["settings"].get("layout", "overlay")
            ):
                actual["layout"] = other.layout
            if other.compare_stimulus != config["settings"].get(
                "compare_stimulus", "both"
            ):
                actual["compare_stimulus"] = other.compare_stimulus
        if actual:
            config["rendered_view"] = actual
    return config


def render_settings_file(
    selected_participant: str,
    selected_trial: str,
    canvas_width: int,
    canvas_height: int,
    *,
    x_field: str,
    y_field: str,
    figure_settings: dict[str, Any],
    viz_settings: dict[str, Any],
    base_font_size: int,
    trial_raw_gaze: pd.DataFrame,
    font_family: str,
) -> None:
    """Read or download the current figure settings, and restore a saved file."""
    plot_config = _current_figure_config(
        selected_participant,
        selected_trial,
        canvas_width,
        canvas_height,
        x_field=x_field,
        y_field=y_field,
        figure_settings=figure_settings,
        viz_settings=viz_settings,
        base_font_size=base_font_size,
        trial_raw_gaze=trial_raw_gaze,
        font_family=font_family,
    )
    # The file's boundary, as `_build_studio_config` draws it — the
    # Corpus Analysis tutorial explains the excluded choices at more length.
    save, restore = st.columns(2, gap="medium")
    save.markdown("**Save this view**")
    save.caption(
        "The JSON file includes the figure settings, recording setup and trial selection. "
        "It leaves out the data, column mapping, annotations, trial filters and cohort definitions."
    )
    contents = json.dumps(plot_config, indent=2)
    save.download_button(
        "Download settings",
        icon=ICONS["download"],
        data=contents,
        file_name="scanpath_studio_settings.json",
        mime="application/json",
        key="plot_config_download",
    )
    save.markdown("**Settings preview**")
    save.code(contents, language="json", height=240)
    restore.markdown(
        "**Restore settings**",
        help="Settings that do not match the loaded data are skipped and listed here.",
    )
    restore.caption(
        "Open the matching dataset first. Uploading a settings file applies it immediately."
    )
    restore.file_uploader(
        "Restore settings",
        label_visibility="collapsed",
        type=["json"],
        key="plot_config_upload",
        max_upload_size=upload_limit_mb(),
    )
    with restore:
        render_settings_file_notes()


def render_settings_file_notes() -> None:
    """Under the Restore settings box: why the file wasn't applied, or which
    of its settings were skipped."""
    from scanpath_studio.ui.url_state import PLOT_CONFIG_REJECTED_KEY

    if rejected := st.session_state.get(PLOT_CONFIG_REJECTED_KEY):
        st.warning(
            f"{rejected} Remove the file or choose another.",
            icon=ICONS["warning"],
        )
    skipped = st.session_state.get("_plot_config_skipped")
    if skipped:
        st.caption(
            f"{ICONS['warning']} Not applied (no match in the current data): "
            + ", ".join(skipped)
            + "."
        )


#: Separator between a dataset name and a participant id in the *throwaway*
#: compare frames. Chosen to be visible in a label and absent from real ids;
#: it never reaches an annotation key, an export slug or a deep link.
#: Defined in `readings.py`; aliased here for this module's call sites.
_COMPARE_DATASET_SEP = COMPARE_DATASET_SEP

#: Metric names that are safe across any two corpora: canonical
#: fixation columns every normalized frame carries, plus the synthetic choices
#: that are not columns at all (``line``, ``counts``, and the uniform colour).
_CROSS_DATASET_SAFE_METRICS = frozenset(
    {
        "line",
        "counts",
        "duration_ms",
        "order_in_trial",
        "timestamp_ms",
        UNIFORM_COLOR_FIELD,
    }
)


def _compare_setups(
    compare_meta: dict[str, Any] | None,
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    canvas_width: int,
    canvas_height: int,
) -> tuple[bool, str]:
    """May A and B be drawn in one coordinate space? Plus the reason.

    Within one dataset, compare the selected screens' own sizes. A public
    corpus that supplies a common canvas for several lab setups also needs
    a warning when two readings of that corpus are compared.

    For a cross-dataset pair both snapshots go through
    `data_source.snapshot_for`, deliberately: A's live ``global_*`` canvas
    keys describe whichever dataset is active, so resolving A one way and B
    another would report different provenance for the *same* corpus depending on
    which side of the comparison it landed on — and the predicate gates on
    provenance, so the overlay would be legal one way round and illegal the
    other.

    A's canvas is then overridden with the one actually being rendered: the
    rail's 🖥️ Screen & geometry panel can override it, and the gate has to test
    the figure that is drawn, not the one the corpus declares.
    """
    from scanpath_studio.dataio.experimental_setup import (
        SetupSnapshot,
        setups_comparable,
    )

    if not compare_meta:
        return True, ""
    if not compare_meta.get("dataset"):
        canvas_b = compare_meta.get("canvas")
        canvas_a = (int(canvas_width), int(canvas_height))
        if canvas_b is None or tuple(canvas_b) == canvas_a:
            return _shared_canvas_note(canvas_a, words, fixations)
        return setups_comparable(
            SetupSnapshot(canvas_width=canvas_a[0], canvas_height=canvas_a[1]),
            SetupSnapshot(
                canvas_width=int(canvas_b[0]), canvas_height=int(canvas_b[1])
            ),
        )
    side = compare_meta.get("letter", "B")
    setup_b = compare_meta.get("setup")
    if setup_b is None:
        # Why, not what happens next — like `setups_comparable`'s reason.
        return False, (
            f"Scanpath {side}'s dataset doesn't record its screen, so there's no way "
            "to tell whether the two trials share screen coordinates."
        )
    active = str(current_dataset_token() or "")
    setup_a = replace(
        snapshot_for(active, words, fixations),
        canvas_width=int(canvas_width),
        canvas_height=int(canvas_height),
    )
    return setups_comparable(setup_a, setup_b, side=side)


def _shared_canvas_note(
    canvas: tuple[int, int], words: pd.DataFrame, fixations: pd.DataFrame
) -> tuple[bool, str]:
    """Two readings of one corpus may have been recorded in different labs."""
    from scanpath_studio.dataio.corpora import find_dataset

    active = current_dataset_token()
    if active and (found := find_dataset(active)) and found[0].screen_assumed:
        setup = snapshot_for(active, words, fixations)
        if setup.screen_provenance is Provenance.ASSUMED:
            return True, (
                f"The {canvas[0]}×{canvas[1]} canvas is a default. Check that both "
                "recordings used the same screen size before comparing positions."
            )
    return True, ""


# These three live in `readings.py`: the app, `api.compare_scanpaths` and
# `cli.render --compare-*` all build cross-dataset comparison frames, and the
# participant-namespacing rule must have exactly one definition. The private
# names are aliases for this module's call sites and its tests.
_qualify_for_compare = qualify_for_compare
_qualified_participant = qualified_participant
_align_compare_columns = align_compare_columns


def _compare_raw_gaze(
    raw_gaze: pd.DataFrame | None,
    participant: str,
    trial: str,
    screen: str | None,
) -> pd.DataFrame:
    """B's raw-gaze samples, cut to its trial and, when one is chosen, its screen
    (empty when there are none)."""
    compare_raw = pd.DataFrame()
    if raw_gaze is None or raw_gaze.empty:
        return compare_raw
    compare_raw = extract_trial(raw_gaze, participant, trial)
    if screen is None:
        return compare_raw
    reading_raw = compare_raw
    compare_raw = (
        extract_part(reading_raw, participant, trial, screen)
        if SCREEN_ID in reading_raw.columns
        # No screen identity: hidden rather than concatenated across
        # screens, as A's are.
        else pd.DataFrame()
    )
    # Named like A's screen, so its samples are not hashed per rerun.
    assign_derived(compare_raw, "screen_rows", reading_raw, str(screen))
    return compare_raw


def _compare_column_labels(
    selected: tuple[str, str],
    compare: tuple[str, str],
    *,
    source: SecondaryDataset | None,
    primary_dataset: str | None,
) -> tuple[str, str]:
    """A's and B's chip-table column headers, from (participant, trial) pairs."""
    selected_participant, selected_trial = selected
    compare_participant, compare_trial = compare
    # Short, distinct column headers: participant ids when comparing different
    # participants (the common same-text case), else the trial ids — the long
    # ids otherwise overflow the narrow panel. Across datasets the two readers
    # are never the same person, so the dataset name is the distinguishing half.
    #
    # Across datasets that qualifier goes on **both** labels: B's name comes
    # free with the *Compare with* pick while A's source is implicit, so
    # labelling only B would read as though one panel had a corpus and the
    # other did not. Same-dataset comparisons — the common case — stay bare
    # on both sides: repeating one corpus name twice says nothing.
    if source is not None:
        label_primary = str(selected_participant)
        if primary_dataset:
            label_primary = (
                f"{primary_dataset}{_COMPARE_DATASET_SEP}{selected_participant}"
            )
        label_compare = (
            f"{_dataset_label(source.name)}{_COMPARE_DATASET_SEP}{compare_participant}"
        )
    elif str(selected_participant) != str(compare_participant):
        label_primary = str(selected_participant)
        label_compare = str(compare_participant)
    else:
        label_primary = str(selected_trial)
        label_compare = str(compare_trial)
    return label_primary, label_compare


def _compare_screen_setup(
    frames: tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame],
    source: SecondaryDataset | None,
    *,
    screen_canvas: tuple[int, int] | None,
    dataset_canvas: tuple[int, int] | None,
) -> tuple[SetupSnapshot | None, tuple[int, int] | None]:
    """B's setup (a second dataset's only) and canvas, from B's words, fixations
    and raw gaze as its corpus has them."""
    compare_words, compare_fix, compare_raw = frames
    setup_b = source.setup if source is not None else None
    canvas_b = (
        screen_canvas_size(compare_words)
        or screen_canvas_size(compare_fix)
        or screen_canvas_size(compare_raw)
        or screen_canvas
    )
    if canvas_b is not None and setup_b is not None:
        setup_b = replace(setup_b, canvas_width=canvas_b[0], canvas_height=canvas_b[1])
    if canvas_b is None:
        if setup_b is not None:
            canvas_b = setup_b.canvas
        elif source is None and dataset_canvas is not None:
            canvas_b = (int(dataset_canvas[0]), int(dataset_canvas[1]))
    return setup_b, canvas_b


def _build_compare_meta(
    words_filtered: pd.DataFrame,
    fixations_filtered: pd.DataFrame,
    selected_participant: str,
    selected_trial: str,
    compare_participant: str | None,
    *,
    compare_trial: str | None,
    compare_screen: str | None = None,
    source: SecondaryDataset | None = None,
    primary_dataset: str | None = None,
    raw_gaze: pd.DataFrame | None = None,
    include_raw_gaze: bool = True,
    dataset_canvas: tuple[int, int] | None = None,
    screen_canvas: tuple[int, int] | None = None,
    elapsed_axis: bool = False,
) -> dict[str, Any] | None:
    """Build the second trial's words/fixations + column labels for the
    Compare's chip table, or None when no comparison is active.

    ``"canvas"`` in the result is B's own screen: the selected screen's canvas
    when B's rows carry one, else its dataset's — ``source.setup`` for a second
    dataset, ``dataset_canvas`` (A's dataset canvas, before any per-screen
    override) for this one. One dataset can hold screens of different sizes, so
    dataset identity alone never makes B's screen A's. A second dataset's
    ``"setup"`` carries the same canvas.

    ``primary_dataset`` is A's own corpus name: a cross-dataset
    comparison names *both* sides, since naming only B
    reads as though A had no corpus at all.

    ``source`` makes B come out of a *different* dataset: the trial is
    extracted from that source's frames, namespaced by `_qualify_for_compare`,
    and the returned dict carries the qualified participant plus B's own
    ``dataset`` / ``text_id`` / ``setup`` — the last three because everything
    downstream would otherwise look them up in **A's** combos and geometry.

    ``compare_screen`` is **B's own** chosen screen id — from its own
    navigator, scoped to its own multipart trial — never A's, so it means the
    same thing whatever ``source`` is. A cross-dataset multipart B is cut to
    one screen too, never extracted whole with every one of its screens
    concatenated into one frame, since each is its own coordinate space.

    ``raw_gaze`` is A's dataset's samples; B's are cut from it, or from
    ``source.raw_gaze`` when B is foreign, to the same trial and screen, and
    returned under ``"raw_gaze"`` (empty when B has none) keyed as B's figure
    frames are. ``include_raw_gaze=False`` skips them, ``source``'s included.
    """
    if compare_participant is None or compare_trial is None:
        return None
    if source is not None:
        words_filtered, fixations_filtered = source.words, source.fixations
        raw_gaze = source.raw_gaze if include_raw_gaze else None
    compare_raw = _compare_raw_gaze(
        raw_gaze, compare_participant, compare_trial, compare_screen
    )
    compare_words = extract_trial(words_filtered, compare_participant, compare_trial)
    compare_fix = extract_trial(fixations_filtered, compare_participant, compare_trial)
    compare_fix = with_onset_provenance(compare_fix)
    if elapsed_axis:
        compare_fix = chart_axes.with_origin(compare_fix)
    if source is None:
        compare_words, compare_fix = with_annotated_rows(
            compare_words, compare_fix, (compare_participant, compare_trial)
        )
    if compare_screen is not None:
        compare_words = screen_rows(compare_words, compare_screen)
        compare_fix = screen_rows(compare_fix, compare_screen)
        if compare_words.empty and compare_fix.empty and compare_raw.empty:
            return None
    label_primary, label_compare = _compare_column_labels(
        (selected_participant, selected_trial),
        (compare_participant, compare_trial),
        source=source,
        primary_dataset=primary_dataset,
    )
    # B's screen, read before the participant ids are namespaced (they don't
    # touch the canvas columns, but this is B's data as its corpus has it).
    setup_b, canvas_b = _compare_screen_setup(
        (compare_words, compare_fix, compare_raw),
        source,
        screen_canvas=screen_canvas,
        dataset_canvas=dataset_canvas,
    )
    figure_participant = compare_participant
    if source is not None:
        compare_words = _qualify_for_compare(compare_words, source.name)
        compare_fix = _qualify_for_compare(compare_fix, source.name)
        compare_raw = _qualify_for_compare(compare_raw, source.name)
        figure_participant = _qualified_participant(source.name, compare_participant)
    return {
        "words": compare_words,
        "fixations": compare_fix,
        "raw_gaze": compare_raw,
        "label_primary": label_primary,
        "label_compare": label_compare,
        # The id to slice the *merged* compare frames by — namespaced when B is
        # foreign. `raw_participant` is the real one, for export slugs, share
        # links and anything else that must name the reader as the corpus does.
        "participant": figure_participant,
        "raw_participant": compare_participant,
        "trial": compare_trial,
        "dataset": source.name if source is not None else None,
        "setup": setup_b,
        "canvas": canvas_b,
        "text_id": (
            _first_text_id(compare_words, compare_fix) if source is not None else None
        ),
    }


def _first_text_id(*frames: pd.DataFrame) -> str | None:
    """A single trial's text id, for a trial A's combos can't answer for.

    The first of ``frames`` that has one gives it: a dataset without a words
    table carries its text ids on the fixations."""
    for frame in frames:
        col = text_column(frame)
        if col is None or frame.empty:
            continue
        value = frame[col].iloc[0]
        if pd.notna(value):
            return str(value)
    return None


# Default playback speed — real time, so the replay a user first sees runs at
# the pace the reading was actually recorded at, and matches what the headless
# API / CLI produce by default (`api.animate_scanpath(playback_speed=1.0)`).
# The Playback popover's speed slider goes ×0.25 – ×8 from here.
_ANIM_DEFAULT_SPEED = 1.0
_ANIM_QUALITY_PRESETS = {
    # Fast enough for trial browsing and compact GIF/MP4 drafts.
    "Coarse": (300, 120),
    # The grid a fresh session, the API and `render` start on
    # (`global_anim_grid_step_ms` / `global_anim_max_frames`'s defaults), named
    # so a first look at the menu does not find *Custom* already picked.
    "Standard": (100, 360),
    # High-fidelity review/export: noticeably smoother than the 100 ms grid.
    "Fine": (40, 900),
}
#: A Playback-settings checkbox row with nothing beside the box: its label takes
#: the field, with the end of the line left empty.
_ANIM_CHECK_W = (0.76, 0.24)
#: A row with a box's amount: ``☑ label | slider | number box``, and the same
#: line with one field after the box.
_ANIM_AMOUNT_W = (0.45, 0.34, 0.21)
_ANIM_PAIR_W = (0.45, 0.55)
#: The same line with a caption before that field.
_ANIM_CAPTIONED_W = (0.45, 0.2, 0.35)


def _timed_trial_samples(samples: pd.DataFrame, side: str) -> pd.DataFrame | None:
    return frame_cache(
        f"replay_samples_{side}",
        frame_fingerprint(samples),
        lambda: replay_frames.timed_samples(samples),
    )


def _windowed_gaze(
    samples: pd.DataFrame | None,
    raw: pd.DataFrame | None,
    fixations: pd.DataFrame,
    side: str,
) -> pd.DataFrame | None:
    """The timed rows for the selected fixation window, including tracking loss."""
    if samples is None:
        return None
    return frame_cache(
        f"replay_window_samples_{side}",
        (frame_fingerprint(raw), frame_fingerprint(fixations)),
        lambda: replay_frames.samples_in_fixation_window(samples, fixations),
    )


def _render_anim_info(
    timing_host: DeltaGenerator,
    frames_host: DeltaGenerator,
    trial_fixations: pd.DataFrame,
    fixations_b: pd.DataFrame | None,
    *,
    selected_participant: str,
    selected_trial: str,
    compare_participant: str | None,
    compare_trial: str | None,
    playback_speed: float,
    grid_step_ms: float | None = None,
    max_frames: int | None = None,
    raw_gaze: pd.DataFrame | None = None,
    raw_gaze_b: pd.DataFrame | None = None,
    fixation_gap_ms: float = 0,
    show_events: bool = True,
) -> float:
    """Write the replay's timing and frame count into the Playback settings.

    The duration sits beside the playback controls. The frame count and
    effective interval follow the smoothness preset.
    Returns the playback duration in ms."""
    dual = fixations_b is not None and (not fixations_b.empty or raw_gaze_b is not None)
    if not show_events:
        trial_fixations = trial_fixations.iloc[:0]
        if dual:
            fixations_b = fixations_b.iloc[:0]
    summary = animation_timeline_summary(
        [trial_fixations, fixations_b],
        playback_speed,
        grid_step_ms=grid_step_ms,
        max_frames=max_frames,
        raw_gaze_list=[raw_gaze, raw_gaze_b],
        fixation_gap_ms=fixation_gap_ms,
    )
    playback_ms = summary["playback_ms"]
    if dual:
        span = _replay_span_text(
            {
                "A": animation_timeline_summary(
                    [trial_fixations],
                    1.0,
                    raw_gaze_list=[raw_gaze],
                    fixation_gap_ms=fixation_gap_ms,
                ),
                "B": animation_timeline_summary(
                    [fixations_b],
                    1.0,
                    raw_gaze_list=[raw_gaze_b],
                    fixation_gap_ms=fixation_gap_ms,
                ),
            }
        )
    else:
        span = _replay_span_text({"": summary})
    timing_host.caption(f"{span} · Playback {playback_ms / 1000:.1f} s")
    if dual and (compare_participant, compare_trial) == (
        selected_participant,
        selected_trial,
    ):
        timing_host.caption(
            f"{ICONS['warning']} Scanpath B is the same trial as scanpath A."
        )
    # State what the chosen grid actually produced — otherwise the frame cap
    # coarsening the step is invisible and the setting feels arbitrary — and
    # say which control decided it, in the controls' own numbers, so the
    # result never reads as contradicting them.
    grid = (
        f"**{summary['n_frames']}** frames, one every "
        f"{summary['step_ms']:.0f} ms of reading."
    )
    if summary["coarsened"]:
        grid += (
            f" The {summary['max_frames']}-frame limit widened the spacing "
            f"from {summary['requested_step_ms']:.0f} ms."
        )
    frames_host.caption(grid)
    return cast("float", playback_ms)


#: What a replay's span is called: the trial's duration only when the
#: data recorded every fixation onset, and an estimate of it otherwise.
_REPLAY_SPAN_NAMES = {True: "Trial", False: "Estimated time", None: "Replay span"}
_NO_ONSETS_NOTE = "no onset times, so fixations play back to back"


def _estimated_span_note(part: dict[str, Any]) -> str:
    """How the onsets behind an estimated span were filled in."""
    if part["n_estimated"] < part["n_fixations"]:
        return f"{part['n_estimated']} of {part['n_fixations']} onset times estimated"
    if not part["end_to_end"]:
        return "no onset times, so the gaps are the ones you set"
    if part["recorded_clock"] is None:
        return "fixations play back to back from the first sample"
    return _NO_ONSETS_NOTE


def _replay_span_text(parts: dict[str, dict[str, Any]]) -> str:
    """The Playback settings' Duration row, before its playback time, from one
    `animation_timeline_summary` per scanpath keyed by its label — ``{"": s}``
    for one replay, ``{"A": a, "B": b}`` for a co-animation — each span named
    for what it measured."""
    recorded = {label: part["recorded_clock"] for label, part in parts.items()}

    def span(label: str) -> str:
        return f"{parts[label]['reading_span_ms'] / 1000:.1f} s"

    labels = {
        label: part.get("time_scope", "Trial")
        if recorded[label]
        else _REPLAY_SPAN_NAMES[recorded[label]]
        for label, part in parts.items()
    }
    if len(set(labels.values())) > 1:
        # A mix (two datasets): each side's span under its own name.
        return " · ".join(
            f"**{label}** {labels[label].lower()} {span(label)}" for label in recorded
        )
    rec = next(iter(recorded.values()))
    scope = next(iter(labels.values()))
    if list(parts) == [""]:
        text = f"{scope} {span('')}"
    else:
        text = f"{scope} " + " · ".join(f"**{label}** {span(label)}" for label in parts)
    if rec:
        return text
    notes = {label: _estimated_span_note(part) for label, part in parts.items()}
    if len(set(notes.values())) == 1:
        return f"{text} ({next(iter(notes.values()))})"
    return f"{text} ({'; '.join(f'{label}: {note}' for label, note in notes.items())})"


def _replay_uses_gap(fixations: pd.DataFrame | None) -> bool:
    """Whether the *Fixation gap* places any of this reading's fixations."""
    from scanpath_studio.analysis.measures import reading_clock

    return (
        fixations is not None
        and timestamps_synthesized(fixations)
        and reading_clock(in_fixation_order(fixations)).uses_gap
    )


class _EstimatedReadings(NamedTuple):
    """The letters of the readings whose timing the replay estimates, by why."""

    untimed: list[str]
    #: Some start times, but out of order, so none is used.
    disordered: list[str]
    #: ``(letter, fixations without a start time, all of them)``.
    partly: list[tuple[str, int, int]]
    #: One of the first two has no durations either.
    paced: bool


def _estimated_readings(
    readings: Sequence[pd.DataFrame | None],
) -> _EstimatedReadings:
    from scanpath_studio.analysis.measures import has_durations, reading_clock

    found = _EstimatedReadings([], [], [], paced=False)
    for letter, fixations in zip("ABCD", readings):
        if fixations is None or not timestamps_synthesized(fixations):
            continue
        missing = int((~reading_clock(in_fixation_order(fixations)).recorded).sum())
        if missing < len(fixations):
            found.partly.append((letter, missing, len(fixations)))
            continue
        unknown = synthesized_onset_mask(fixations).all()
        (found.untimed if unknown else found.disordered).append(letter)
        found = found._replace(paced=found.paced or not has_durations(fixations))
    return found


def _estimate_prompt(readings: Sequence[pd.DataFrame | None]) -> str:
    """What a replay lacks, asked before it plays an estimated start time."""
    from scanpath_studio.analysis.measures import missing_onsets_text

    known = [in_fixation_order(f) for f in readings if f is not None and not f.empty]
    lacks = missing_onsets_text(known)
    if not lacks:
        return ""
    if all(synthesized_onset_mask(f).all() for f in known):
        lacks = (
            f"{'These trials have' if len(known) > 1 else 'This trial has'} "
            "no recorded fixation start times"
        )
    return f"{lacks}, so a replay needs estimated ones. Your data does not change."


def _allow_estimated_onsets() -> None:
    st.session_state["global_estimate_onsets"] = True


def _render_estimate_prompt(ctx: _ViewContext) -> None:
    """Ask, above the still figure, whether the replay may estimate."""
    if not ctx.compare.estimate_prompt:
        return
    banner = ctx.selection.layout.plot_notes_slot.container(
        key="estimate_onsets_prompt",
        horizontal=True,
        horizontal_alignment="right",
        vertical_alignment="center",
        gap="small",
    )
    banner.warning(ctx.compare.estimate_prompt, icon=ICONS["warning"])
    banner.button(
        "Replay with estimated times",
        key="allow_estimated_onsets",
        on_click=_allow_estimated_onsets,
    )


def _replay_timing_note(
    readings: Sequence[pd.DataFrame | None], gap_ms: int, *, essentials: bool = False
) -> str:
    """Say so when a replay's timing is estimated, and how: the note under it.

    ``readings`` are the fixations each scanpath plays, A first. Empty when
    every one has its recorded onsets."""
    from scanpath_studio.analysis.measures import NOMINAL_FIXATION_MS

    several = sum(f is not None and not f.empty for f in readings) > 1
    untimed, disordered, partly, paced = _estimated_readings(readings)

    def who(letters: list[str]) -> str:
        if not several:
            return "This reading has"
        if len(letters) == 1:
            return f"Scanpath {letters[0]} has"
        return f"Scanpaths {', '.join(letters[:-1])} and {letters[-1]} have"

    layout = (
        f"the replay leaves {gap_ms} ms between fixations"
        if gap_ms
        else "fixations play back to back"
    )
    sentences = []
    if untimed:
        sentences.append(f"{who(untimed)} no fixation start times, so {layout}.")
    if disordered:
        sentences.append(
            f"{who(disordered)} fixation start times that are incomplete and out "
            f"of order, so {layout}."
        )
    if sentences and not gap_ms:
        action = "Switch to Full to set" if essentials else "Set"
        sentences.append(
            f"{action} the **Gap** beside Start times in Playback settings."
        )
    if paced:
        sentences.append(
            f"Without durations, each fixation plays for {NOMINAL_FIXATION_MS:.0f} ms."
        )
    if partly:
        counts = " and ".join(
            f"{missing} of {total} fixations"
            + (f" in scanpath {letter}" if several else "")
            for letter, missing, total in partly
        )
        sentences.append(
            f"{counts} have no start time. The replay estimates "
            "it from the durations and the recorded start times."
        )
    return " ".join(sentences)


def _apply_preprocessing_caption(fig: go.Figure, participant: str, trial: str) -> None:
    """Put the cleaning provenance on-screen, in exports, and in metadata."""
    annotate_report(fig, _preprocessing_report_row(participant, trial))


def _preprocessing_report_row(participant: str, trial: str) -> dict[str, Any] | None:
    """This trial's preprocessing report, or ``None`` when there is none."""
    return report_row(st.session_state.get("_preprocessing_report"), participant, trial)


def _combo_row(
    combos: pd.DataFrame, participant: str, trial: str
) -> dict[Any, Any] | None:
    """One trial's `combos` row as a plain dict, or None when the pool lacks it.

    The single definition of this mask: ~3.9 ms per scan of a full-OneStop-grain
    `combos` (~60k rows), on every widget toggle — including rail toggles that
    otherwise hit `_cached_scanpath_figure` and draw nothing new.

    Call it through `render_single_trial_tab`'s memoizing closure rather than
    directly, so the scan happens **once and only when something asks**: the
    consumer is the title/caption pattern, which is unset by default and whose
    renderer early-returns before ever looking at the row.
    """
    if combos is None or combos.empty:
        return None
    match = combos[
        (combos["participant_id"] == participant) & (combos["trial_id"] == trial)
    ]
    return match.iloc[0].to_dict() if not match.empty else None


def _rendered_title_caption(
    viz_settings: dict[str, Any],
    trial_words: pd.DataFrame,
    trial_fixations: pd.DataFrame,
    participant: str,
    trial: str,
    *,
    combo_row: dict[str, Any] | Callable[[], dict[str, Any] | None] | None = None,
    dataset_name: str | None = None,
    compare_row: dict[str, Any] | None = None,
) -> tuple[str, str]:
    """The rail's title/caption **patterns rendered against this trial**.

    Split out of `_apply_title_caption` because the reproduction snippet has
    to pass the same literal strings to `api.plot_scanpath(title=…, caption=…)`
    that the figure on screen carries, and `plot_scanpath` takes literal text
    rather than the rail's `{trial_id}` pattern. Rendering it twice from the
    pattern could let the two drift apart."""
    title_pattern = viz_settings.get("title_pattern") or ""
    caption_pattern = viz_settings.get("caption_pattern") or ""
    if not title_pattern and not caption_pattern:
        return "", ""
    # `combo_row` may be a thunk, and it is resolved *here* — past the early
    # return above, which fires on the default (neither pattern set). The row
    # costs a mask over the whole `combos` frame; built eagerly as an argument
    # to this call it would cost that on every rerun, for a function that
    # usually returns before reading it.
    fields = _title_caption_fields(
        viz_settings,
        trial_words,
        trial_fixations,
        participant,
        trial,
        combo_row=combo_row,
        dataset_name=dataset_name,
        compare_row=compare_row,
    )
    return (
        render_pattern(title_pattern, fields) if title_pattern else "",
        render_pattern(caption_pattern, fields) if caption_pattern else "",
    )


def _title_caption_fields(
    viz_settings: dict[str, Any],
    trial_words: pd.DataFrame,
    trial_fixations: pd.DataFrame,
    participant: str,
    trial: str,
    *,
    combo_row: dict[str, Any] | Callable[[], dict[str, Any] | None] | None = None,
    dataset_name: str | None = None,
    compare_row: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Every ``{field}`` the figure's title / caption can name, with this
    trial's values — what `_rendered_title_caption` renders with, and
    what the rail's *Available fields* list, validation and preview show."""
    if combo_row is not None and not isinstance(combo_row, dict):
        combo_row = combo_row()
    settings_summary_input = {
        "show_word_boxes": viz_settings.get("show_word_boxes", False),
        "show_text": viz_settings.get("show_labels", True),
        "show_fixations": viz_settings.get("show_fix", True),
        "show_saccades": viz_settings.get("show_saccades", True),
        "show_heatmap": viz_settings.get("show_heatmap", False),
        "show_raw_gaze": viz_settings.get("caption_raw_gaze", False),
        "color_by": viz_settings.get("color_by"),
        "palette": viz_settings.get("palette"),
    }
    return pattern_fields(
        participant,
        trial,
        trial_words,
        trial_fixations,
        settings_summary_input,
        combo_row=combo_row,
        # The name the dataset picker shows. `_shown_dataset_name()` is the
        # session default so the three in-app render paths (static,
        # animation, compare) all get it without each remembering to.
        dataset_name=_shown_dataset_name() if dataset_name is None else dataset_name,
        compare_row=compare_row,
        # The dataset's own column names (`{CURRENT_FIX_DURATION}`) as well
        # as the canonical ones (`{duration_ms}`).
        column_names=active_all(st.session_state),
        # `{trials.font_size}` and the other tables' fields.
        metadata_rows=_metadata_mod.pattern_rows(
            participant, trial, (combo_row or {}).get("text_id")
        ),
    )


def _apply_title_caption(
    fig: go.Figure,
    viz_settings: dict[str, Any],
    trial_words: pd.DataFrame,
    trial_fixations: pd.DataFrame,
    participant: str,
    *,
    trial: str,
    combo_row: dict[str, Any] | Callable[[], dict[str, Any] | None] | None = None,
    dataset_name: str | None = None,
    compare_row: dict[str, Any] | None = None,
) -> None:
    """Stamp the rail's title/caption pattern onto ``fig``.

    Reuses the export's pattern language (`export.pattern_fields`/`render_pattern`/
    `annotate_figure`) but against the trial on screen, so all three render
    paths — static, animation, compare — carry the same title/caption a bulk
    export would produce for this trial. The rail control is the single source
    of truth: `viz_settings["title_pattern"]`/`["caption_pattern"]` come from
    `controls._collect_viz_settings`, and the Export panel's bulk section reads
    the same two keys rather than keeping its own copy.

    Reads straight from `viz_settings` (`.get()`, tolerant of a minimal dict)
    rather than `build_figure_settings`'s translated figure keywords — the
    `{settings}` placeholder only needs a handful of them, and the
    animation/comparison call sites don't otherwise need a full figure-builder
    settings dict at all."""
    title, caption = _rendered_title_caption(
        viz_settings,
        trial_words,
        trial_fixations,
        participant,
        trial,
        combo_row=combo_row,
        dataset_name=dataset_name,
        compare_row=compare_row,
    )
    # The snippet's `title=` / `caption=` must be *this* text, rendered
    # with this branch's frames / combo_row / compare_row — see
    # `_amend_snippet_title_caption`. Amended even when both are empty, so a
    # branch that renders to nothing clears the pre-published pair.
    _amend_snippet_title_caption(title, caption)
    if not title and not caption and not viz_settings.get("show_credit"):
        return
    annotate_figure(
        fig, title=title, caption=caption, **figure_text_style(viz_settings)
    )


#: The auto A/B legend label, written in the pattern language. Kept as
#: the pattern rather than the rendered text so the *same* string can be shown
#: as the Label A/B placeholder — an empty box and this pattern produce the same
#: label, which is exactly what the placeholder promises.
DEFAULT_COMPARE_LABEL_PATTERN = "{participant_id} · {trial_id}"


def _resolve_compare_label(
    idx: int,
    participant: str | None,
    trial: str | None,
    trial_words: pd.DataFrame | None,
    trial_fixations: pd.DataFrame | None,
    *,
    dataset_name: str = "",
) -> str:
    """The A/B legend label for compare scanpath ``idx`` (0 or 1).

    An explicit ``cmp{idx}_label_pattern`` (⚙️ Compare options popover,
    export-style pattern + preview) overrides the plain ``participant · trial``
    default; empty (the common case) falls through to it unchanged."""
    pattern = st.session_state.get(f"cmp{idx}_label_pattern") or ""
    return reading_label(
        pattern,
        participant,
        trial,
        trial_words,
        trial_fixations,
        dataset_name=dataset_name or (_shown_dataset_name() if pattern else ""),
    )


def _render_compare_reading_labels(
    host: ExpanderContainer, readings: list[tuple[Any, ...]], *, disabled: bool
) -> None:
    """Preview each label using the values from its own reading and dataset.

    ``readings`` are ``(idx, participant, trial, words, fixations, dataset)``,
    ``idx`` 0 for A to 3 for D."""
    with host, popover_rows("compare_labels"):
        st.caption(
            "These labels title the panels in split layouts and identify the readings "
            "in the comparison legend when it is shown."
        )
        available = {}
        for idx, participant, trial, words, fixations, dataset_name in readings:
            fields = (
                pattern_fields(
                    participant, trial, words, fixations, {}, dataset_name=dataset_name
                )
                if host.open
                and participant is not None
                and trial is not None
                and words is not None
                else {}
            )
            render_pattern_input(
                st,
                f"Label {COMPARE_SIDE_LETTERS[idx]}",
                f"cmp{idx}_label_pattern",
                fields,
                placeholder=DEFAULT_COMPARE_LABEL_PATTERN,
                help="Leave empty to use the automatic label.",
                label_left=True,
                disabled=disabled,
                preview=bool(fields),
            )
            available.update(fields)
        render_pattern_help(st, available)


def _shown_dataset_name(token: str | None = None) -> str:
    """``{dataset_name}`` in a figure: the name Select Dataset shows,
    not the stored token — a renamed or public dataset reads the same."""
    from scanpath_studio.ui.dataset_registry import dataset_display_name

    return dataset_display_name(token) if token else current_dataset_name()


def _compare_dataset_name(compare_meta: dict[str, Any] | None) -> str:
    """The dataset scanpath B is drawn from.

    B can come from a second corpus, and `compare_meta["dataset"]`
    carries its name when it does; a same-dataset comparison leaves it unset and
    both sides are the picker's current source.
    """
    return _shown_dataset_name((compare_meta or {}).get("dataset"))


def _cancel_animation(task_key: tuple[Any, ...]) -> None:
    """Cancel on the animation card — back to the static plot."""
    progress.cancel(task_key)
    leave_animation()


#: The replay task this session's card was last opened for, held while
#: its build runs and dropped once the card's block completes. An ``_sps_*``
#: internal: never on the wire, never in the recovery cache.
ANIM_TASK_KEY = "_sps_anim_task"


def _animation_task_key(
    participant: str,
    trial: str,
    screen: str | None = None,
    *,
    compare: tuple[Any, ...] | None = None,
    inputs: Hashable | None = None,
) -> tuple[Any, ...]:
    """The replay's task key: what it is a replay *of* — its frames.

    Keyed by the session alone, a run that stepped to another trial mid-build
    would join the old build's task — two frame loops' counts interleaved on one
    card while the obsolete build ran on beside the new one at half the speed.
    A multipart replay covers one screen, so the screen is part of it (``None``
    for a trial with one); ``compare`` is B's ``(participant, trial, screen)``
    for a co-replay, and is passed only then — B steps through its own screens.
    ``inputs`` is the replay's input key (`_ReplayPlan.key`), so a
    setting that changes the frames — marker size, colours, saccades, the
    fixation flags or window, drift correction … — is another replay too,
    while the speed and autoplay, which the frames are built without, are not.
    """

    def _identity(who: object, what: object, where: object) -> tuple[Any, ...]:
        return (str(who), str(what), None if where is None else str(where))

    key = ("anim", loading.session_id(), *_identity(participant, trial, screen))
    if compare is not None:
        key += _identity(*compare)
    if inputs is not None:
        key += (inputs,)
    return key


def _claim_animation_task(task_key: tuple[Any, ...]) -> None:
    """Cancel the replay a run was building of other frames, then remember
    this one's.

    Another trial, screen or B, or a setting that changes the frames: that
    build is of a replay no longer wanted. The same key — nothing changed but
    the speed or autoplay, say — joins the build under way, which is exactly
    the one this run wants.
    """
    previous = st.session_state.get(ANIM_TASK_KEY)
    if previous is not None and tuple(previous) != task_key:
        progress.cancel(tuple(previous))
    st.session_state[ANIM_TASK_KEY] = task_key


def _abandon_animation_task() -> None:
    """This Scanpath run builds no replay: stop the one an earlier run left
    building — a static view selected mid-build, or
    a trial with nothing to animate — rather than let a replay of frames no
    longer wanted run on beside this run's figure. Show static plot cancels
    its build itself (`_cancel_animation`). A run on another view never gets
    here: a replay left building there lands in the cache for the way back."""
    previous = st.session_state.pop(ANIM_TASK_KEY, None)
    if previous is not None:
        progress.cancel(tuple(previous))


def _release_animation_task(task_key: tuple[Any, ...]) -> None:
    """This run's replay is built: nothing of it is left to cancel.

    Only its own key is dropped — a later run may already have claimed another.
    """
    if st.session_state.get(ANIM_TASK_KEY) == task_key:
        st.session_state.pop(ANIM_TASK_KEY, None)


#: The raw gaze keys a co-replay never reads: its samples take one flat color
#: per scanpath, so they have no color bar, and its own legend names them.
_DUAL_UNREAD_RAW_GAZE = {
    "show_raw_gaze_legend": False,
    **{name: value for name, value in COLORBAR_DEFAULTS.items() if "raw_gaze" in name},
    "show_raw_gaze_colorbar": False,
}
# The figure-wide marker and saccade look a co-animation never reads (each
# scanpath draws in its own style), at the builder's defaults.
_DUAL_UNREAD_STYLE = {
    field.name: field.default
    for field in dataclass_fields(FigureSettings)
    if field.name
    in {
        "fixation_color",
        "fixation_opacity",
        "hollow_fixations",
        "marker_size_range",
        "fixation_index_font_color",
        "raw_gaze_color",
        "raw_gaze_color_mode",
        "saccade_color",
        "saccade_style",
        "saccade_width",
    }
}


def _replay_style(style: dict[str, Any] | None) -> dict[str, Any] | None:
    """A per-scanpath comparison style as the co-animation takes it: its look
    only, without the filters (`COMPARE_FILTER_STYLE_KEYS`) `_plan_replay`
    hands the replay another way, and without `word_box_color` / `word_box_fill_color` /
    the box opacities / `heatmap_colorscale` — the replay
    draws one set of boxes
    in the figure's colours and no heatmap, so they would only split
    the cache key."""
    if not style:
        return None
    return {
        k: v
        for k, v in style.items()
        if k not in COMPARE_FILTER_STYLE_KEYS
        and k not in STATIC_COMPARISON_LAYER_STYLES
    }


def _render_extra_filters(
    rail_slots: dict[str, Any], metas: Sequence[dict[str, Any]], mode: Mode
) -> None:
    """C's and D's tabs of Filters & highlights: each drawn reading's own
    window and filters, or a note where its row draws nothing."""
    drawn = {_extra_index(meta): meta for meta in metas}
    for slot in COMPARE_EXTRA_SLOTS:
        host = rail_slots.get(f"compare_filter_{slot}")
        if host is None:
            continue
        meta = drawn.get(slot)
        if meta is None:
            host.caption(
                f"Choose scanpath {COMPARE_SIDE_LETTERS[slot]}'s reading above "
                "the plot to filter its fixations."
            )
            continue
        render_compare_filters(
            host,
            meta["all_fixations"],
            bounds=meta["full_fix_range"],
            mode=mode,
            status=rail_slots.get("compare_filter_status"),
            words=meta["words"],
            slot=slot,
            foreign=bool(meta["dataset"]),
        )


def _window_extra(meta: dict[str, Any]) -> None:
    """Resolve a slot's own fixation window against its reading, as B's is,
    and keep only the window in ``meta["fixations"]``. The whole reading
    stays in ``meta["all_fixations"]`` for its filter tab, its window's bounds
    in ``meta["full_fix_range"]`` and the window itself, when it cuts, in
    ``meta["fix_window"]``."""
    window_key, trial_key = compare_window_keys(_extra_index(meta))
    fixations = meta["fixations"]
    full = prepare_fix_range(
        fixations,
        window_key=window_key,
        trial_state_key=trial_key,
        all_trials_key=None,
    )
    window = st.session_state.get(window_key)
    meta["all_fixations"] = fixations
    meta["full_fix_range"] = full
    meta["fix_window"] = None
    if full is not None and window is not None and tuple(window) != full:
        meta["fixations"] = _slice_fix_range(fixations, window)
        meta["fix_window"] = tuple(int(v) for v in window)


class _ReplayExtra(NamedTuple):
    """A reading after B as the co-animation takes it."""

    words: pd.DataFrame
    fixations: pd.DataFrame
    label: str
    #: Its own look, as `_replay_style` gives it.
    style: dict[str, Any]
    #: Its own fixation flags, which the replay takes apart from its look.
    fixation_flags: dict[str, Any] | None


def _extra_index(meta: dict[str, Any]) -> int:
    """The scanpath index (2 for C, 3 for D) of a slot's `_build_compare_meta`,
    the index its ``cmp{idx}_*`` keys are under."""
    return COMPARE_SIDE_LETTERS.index(meta["letter"])


def _extra_style(
    styles: Sequence[dict[str, Any]] | None, meta: dict[str, Any]
) -> dict[str, Any]:
    """The rail's style for the reading ``meta`` names, from the
    ``compare_styles_extra`` the viz settings collected (C's first)."""
    position = _extra_index(meta) - 2
    styles = styles or ()
    return dict(styles[position]) if position < len(styles) else {}


def _replay_extras(
    metas: Sequence[dict[str, Any]],
    align_algorithm: str,
    styles: Sequence[dict[str, Any]] | None = None,
) -> tuple[_ReplayExtra, ...]:
    """The readings after B as the co-animation takes them: each one's words,
    its fixations drift-corrected as B's are, its legend label and its look
    (``styles``, the rail's ``compare_styles_extra``). A reading without
    fixations has nothing to replay and is left out."""
    extras: list[_ReplayExtra] = []
    labels: list[str | None] = []
    for meta in metas:
        fixations = meta["fixations"]
        if fixations is None or fixations.empty:
            labels.append(None)
            continue
        fixations = _drift_corrected(fixations, meta["words"], align_algorithm)
        label = _resolve_compare_label(
            _extra_index(meta),
            meta["raw_participant"],
            meta["trial"],
            meta["words"],
            fixations,
            dataset_name=_compare_dataset_name(meta),
        )
        own = _extra_style(styles, meta)
        extras.append(
            _ReplayExtra(
                meta["words"],
                fixations,
                label,
                _replay_style(own) or {},
                own.get("fixation_flags"),
            )
        )
        labels.append(label)
    _amend_snippet_extra_labels(metas, labels)
    return tuple(extras)


@dataclass(frozen=True)
class _ReplayPlan:
    """What one replay is built from, worked out before its card opens.

    ``settings`` carries the real clock — speed and autoplay — for the player
    and the snippet; ``frame_settings`` is the same with the clock fixed,
    which with B's frames makes ``inputs``, and ``key`` is their
    fingerprint: the replay cache's key, and the part of the replay's task key
    (`_animation_task_key`'s ``inputs``) that names its frames.
    """

    settings: FigureSettings
    frame_settings: FigureSettings
    inputs: dict[str, Any]
    key: tuple[Any, ...]


#: Design choices the replay's frames never read, at their defaults in
#: the frame key (`_plan_replay`).
_REPLAY_UNREAD_DESIGN = FigureSettings.defaults(
    (
        "heatmap_opacity",
        "heatmap_colorbar_thickness",
        "heatmap_colorbar_length",
        *TEXT_STYLE_FIELDS,
    )
)


def _plan_replay(
    trial_words: pd.DataFrame,
    trial_fixations: pd.DataFrame,
    words_b: pd.DataFrame | None,
    fixations_b: pd.DataFrame | None,
    *,
    selected_participant: str,
    selected_trial: str,
    compare_participant: str | None,
    compare_trial: str | None,
    settings: FigureSettings,
    viz_settings: dict[str, Any],
    playback_speed: float,
    raw_gaze: pd.DataFrame | None = None,
    raw_gaze_b: pd.DataFrame | None = None,
    drift_corrected: bool = False,
    dataset_name_b: str = "",
    extras: Sequence[_ReplayExtra] = (),
) -> _ReplayPlan:
    """The replay's `_ReplayPlan` — drawing nothing, so the call site can run it
    before the card opens: the replay's task is keyed by its frames.
    `_build_and_render_animation` builds from exactly this plan, so the key the
    task was named by and the key the frames are cached under are one value.

    ``trial_fixations`` / ``fixations_b`` arrive already drift-corrected (the
    caller applies it once for all three render paths); ``drift_corrected``
    just says so, so the single replay can force colour-by-line the way the static
    figure does. There is no connector layer here — see the note at the hoist.

    ``extras`` are the readings after B (C, D), co-animated with A and B,
    each in its own style."""
    dual = fixations_b is not None and (not fixations_b.empty or raw_gaze_b is not None)
    extras = tuple(extras) if dual else ()
    # Read only where it places a fixation: any other replay's key and frames
    # don't change with it.
    replayed = (
        trial_fixations,
        *((fixations_b,) if dual else ()),
        *(extra.fixations for extra in extras),
    )
    uses_gap = any(_replay_uses_gap(f) for f in replayed)
    # The reading-time / playback info renders in the rail's Playback settings
    # (see `_render_anim_info`), not here.
    animation_settings = settings.with_overrides(
        playback_speed=playback_speed,
        # Drift correction colours the replay by assigned line, exactly as the
        # static figure does once an algorithm is picked. Not the co-animation:
        # it colours like the comparison figure, which keeps the rail's choice.
        color_by_line=bool(settings.color_by_line or (drift_corrected and not dual)),
        show_legend=viz_settings.get("show_compare_legend", True),
        label_a=(
            _resolve_compare_label(
                0, selected_participant, selected_trial, trial_words, trial_fixations
            )
            if dual
            else "Scanpath A"
        ),
        label_b=(
            _resolve_compare_label(
                1,
                compare_participant,
                compare_trial,
                words_b,
                fixations_b,
                dataset_name=dataset_name_b,
            )
            if dual
            else "Scanpath B"
        ),
        autoplay=viz_settings.get("anim_autoplay", True),
        **replay_settings(viz_settings),
        # The co-animation wears the rail's per-scanpath styles, as the static
        # comparison does. Their filters are left behind: B's flags already
        # reach the replay as `fixation_flags_b`, and the replay has no
        # saccade-class filter — so they would only split the cache key.
        style_a=_replay_style(viz_settings.get("compare_style_a")) if dual else None,
        style_b=_replay_style(viz_settings.get("compare_style_b")) if dual else None,
        labels_extra=tuple(extra.label for extra in extras),
        styles_extra=tuple(extra.style for extra in extras),
        fixation_flags_extra=tuple(extra.fixation_flags for extra in extras),
    )
    # The frames depend on neither the speed nor autoplay, nor on the
    # Illustration reasons (the builder never reads them — but a non-1× speed
    # is one, so they change with it). Build and key the replay on fixed
    # values, then stamp the real speed and autoplay onto the copy the cache
    # hands back, so moving the speed slider rebuilds no frame.
    frame_settings = animation_settings.with_overrides(
        playback_speed=1.0,
        autoplay=True,
        illustration_reasons=None,
        # Stamped after the frames, by `finished_figure`; the view keys on it.
        illustration_text="",
        # The duration-size key is layout only — no frame draws it — so it is
        # stamped onto the cached replay in `finished_figure`, and toggling it
        # costs no frame rebuild.
        show_duration_size_legend=False,
        # Where the legends sit is layout only too: applied to the finished
        # figure in `finished_figure`, so moving a legend rebuilds no frame.
        legend_layout=None,
        # So is the saccades' opacity — a trace attribute no frame
        # restates — stamped in `finished_figure`, so dragging it rebuilds no
        # frame. And the replay never reads the static figure's Snap to line.
        saccade_opacity=1.0,
        fixation_snap_to_line=False,
        fixation_snap_position=DEFAULT_SNAP_POSITION,
        # Nor does it read the static figure's frame or the heatmap's
        # opacity, and the title/caption styling is applied to the finished
        # figure (`annotate_figure`) — pinned, so changing one rebuilds no frame.
        **_REPLAY_UNREAD_DESIGN,
        # B's flags only matter to a replay that draws B — the same rule
        # as `fixations_b` below, so a lone replay's key never carries them.
        **({} if dual else {"fixation_flags_b": None}),
        # The trail's length is read only while the trail is on.
        **(
            {}
            if animation_settings.trail_fixations
            else {"trail_length": DEFAULT_TRAIL_LENGTH}
        ),
        # So is the spotlight's size.
        **(
            {}
            if animation_settings.gaze_spotlight
            else {"spotlight_size": DEFAULT_SPOTLIGHT_SIZE}
        ),
        # The shade's strength is a trace attribute, stamped in
        # `finished_figure` like the saccades' opacity.
        spotlight_shade=DEFAULT_SPOTLIGHT_SHADE,
        **({} if uses_gap else {"fixation_gap_ms": DEFAULT_FIXATION_GAP_MS}),
        **(
            {}
            if any(timestamps_synthesized(f) for f in replayed)
            else {"estimate_onsets": False}
        ),
        # Two readings name their samples with `show_legend` instead.
        **(_DUAL_UNREAD_RAW_GAZE if dual else {}),
        # A co-animation wears `style_a` / `style_b` (the rail always fills
        # every key), so the figure-wide look is never read — pinned, it can't
        # split the key over a value last set in another mode.
        **(
            _DUAL_UNREAD_STYLE
            if dual and animation_settings.style_a and animation_settings.style_b
            else {}
        ),
    )
    anim_inputs = {
        field.name: getattr(frame_settings, field.name)
        for field in dataclass_fields(frame_settings)
    }
    anim_inputs["fixations_b"] = fixations_b if dual else None
    anim_inputs["words_b"] = words_b if dual else None
    anim_inputs["words_extra"] = tuple(extra.words for extra in extras)
    anim_inputs["fixations_extra"] = tuple(extra.fixations for extra in extras)
    if settings.show_raw_gaze:
        if raw_gaze is not None:
            anim_inputs["raw_gaze"] = raw_gaze
        if raw_gaze_b is not None:
            anim_inputs["raw_gaze_b"] = raw_gaze_b
    return _ReplayPlan(
        settings=animation_settings,
        frame_settings=frame_settings,
        inputs=anim_inputs,
        key=_figure_input_key(trial_words, trial_fixations, anim_inputs),
    )


def _build_and_render_animation(
    trial_words: pd.DataFrame,
    trial_fixations: pd.DataFrame,
    selected_participant: str,
    selected_trial: str,
    *,
    compare_participant: str | None,
    compare_trial: str | None,
    viz_settings: dict[str, Any],
    plan: _ReplayPlan,
    dataset_name_b: str = "",
) -> tuple[_ReplayView | None, str, str]:
    """Build + render the animation figure (single or dual co-animation) in the
    main column. Returns ``(view, save_slug, file_stem)`` — the replay's
    `_ReplayView`, whose ``figure()`` is the finished figure.

    ``plan`` is `_plan_replay`'s for these same frames, worked out before the
    card opens because the replay's task is keyed by it — so the key
    the task carries and the key the build uses are one derivation. B's words
    reach the build through ``plan.inputs``."""
    dual = plan.inputs["fixations_b"] is not None
    animation_settings = plan.settings
    frame_settings = plan.frame_settings
    anim_inputs = plan.inputs
    anim_key = plan.key
    _amend_snippet_settings(animation_settings)
    playback_speed = animation_settings.playback_speed
    autoplay = animation_settings.autoplay
    reasons = viz_settings.get("illustration_reasons")
    preprocessing = _preprocessing_report_row(selected_participant, selected_trial)
    # Rendered on every run, since the snippet takes this text
    # even when the figure comes out of the cache.
    title, caption = _rendered_title_caption(
        viz_settings,
        trial_words,
        trial_fixations,
        selected_participant,
        selected_trial,
        compare_row=(
            {
                "dataset_name": dataset_name_b or _shown_dataset_name(),
                "participant_id": compare_participant,
                "trial_id": compare_trial,
            }
            if dual
            else None
        ),
    )
    if dual:
        save_slug = (
            f"{selected_participant}__{selected_trial}__vs__"
            f"{compare_participant}__{compare_trial}"
        )
        file_stem = (
            f"replay_{_safe_filename(selected_participant)}__"
            f"{_safe_filename(selected_trial)}__vs__"
            f"{_safe_filename(compare_participant)}__"
            f"{_safe_filename(compare_trial)}"
        )
    else:
        save_slug = f"{selected_participant}__{selected_trial}"
        file_stem = (
            f"replay_{_safe_filename(selected_participant)}__"
            f"{_safe_filename(selected_trial)}"
        )
    plot_key = "single_anim"
    # The camera saves whichever frame is on screen, hence the `_frame` suffix.
    download_name = f"{file_stem}_frame"

    def finished_figure() -> go.Figure:
        fig, frame_step_ms = _cached_scanpath_animation(
            trial_words,
            trial_fixations,
            frame_settings,
            anim_inputs["fixations_b"],
            anim_inputs["words_b"],
            anim_key=anim_key,
            _raw_gaze=anim_inputs.get("raw_gaze"),
            _raw_gaze_b=anim_inputs.get("raw_gaze_b"),
            _fixations_extra=anim_inputs["fixations_extra"],
            _words_extra=anim_inputs["words_extra"],
        )
        # The frames exist; what is left is the player — the clock, the
        # labels and the 10 MB of markup `_ReplayView.from_figure` writes.
        progress.step_to(1)
        set_replay_clock(
            fig, frame_step_ms, playback_speed=playback_speed, autoplay=autoplay
        )
        apply_legend_layout(
            fig,
            animation_settings.legend_layout,
            comparing=dual,
            show_colors=animation_settings.show_color_legend,
            show_highlight=animation_settings.show_highlight_legend,
        )
        add_illustration_label(
            fig, reasons, text=viz_settings.get("illustration_text", "")
        )
        # The frames were built at full opacity (`_plan_replay`).
        fig.update_traces(
            opacity=replay_saccade_opacity(animation_settings),
            selector=dict(meta="saccades"),
        )
        fig.update_traces(
            fillcolor=spotlight_fill(animation_settings),
            selector=dict(name=SPOTLIGHT_NAME),
        )
        # A co-animation whose two size ranges differ has no one key.
        key_range = replay_size_key_range(
            animation_settings, trial_fixations, anim_inputs["fixations_b"]
        )
        if key_range is not None:
            maybe_add_duration_key(
                fig,
                animation_settings,
                key_range,
                trial_fixations,
                anim_inputs["fixations_b"],
            )
        annotate_report(fig, preprocessing)
        if title or caption or viz_settings.get("show_credit"):
            annotate_figure(
                fig, title=title, caption=caption, **figure_text_style(viz_settings)
            )
        return fig

    # What goes into the clip — everything in the figure but autoplay,
    # which a GIF/MP4 does not carry — keys the view and names the export.
    clip_inputs = (
        anim_key,
        float(playback_speed),
        tuple(reasons or ()),
        str(viz_settings.get("illustration_text", "")),
        tuple(sorted((str(k), repr(v)) for k, v in (preprocessing or {}).items())),
        title,
        caption,
        bool(animation_settings.show_duration_size_legend),
        # Not in `anim_key` (the frames never read it), so the view keys on it.
        repr(normalize_legend_layout(animation_settings.legend_layout)),
        float(animation_settings.saccade_opacity),
        float(animation_settings.spotlight_shade),
        # The title/caption styling is pinned out of `anim_key` and
        # stamped in `finished_figure`, so the view keys on it.
        tuple(figure_text_style(viz_settings).items()),
    )
    view = _cached_replay_view(
        clip_inputs,
        autoplay=bool(autoplay),
        plot_key=plot_key,
        download_name=download_name,
        _finished_figure=finished_figure,
    )
    if isinstance(view, str):
        st.info(view)
        return None, save_slug, file_stem
    _amend_snippet_title_caption(title, caption, replay_frames=view.n_frames)
    _render_true_scale_plot(
        view.plot_html,
        key=plot_key,
        width=view.width,
        height=view.plot_height,
        alt=": ".join(filter(None, ("Animated scanpath replay", _plain_title(title)))),
        fit_window=True,
        toolbar=view.toolbar,
    )
    return view, save_slug, file_stem


def subtab_labels_for(*, simple: bool, line_assignment: bool) -> list[str]:
    """The per-trial subtab bar's labels, in order, for the interface mode.

    Essentials keeps what a first-time viewer reaches for (the current figure's
    export and Share) plus a ＋ More list of what Full adds. Full adds
    📐 Line assignment only while ``line_assignment`` (drift correction) is
    offered. Dataset inspection is on the 🗂️ **Data** page, not this bar.
    """
    if simple:
        return [SUBTAB_EXPORT, SUBTAB_SHARE, SUBTAB_MORE]
    labels = [SUBTAB_ANNOTATIONS, SUBTAB_STIMULUS, SUBTAB_COMPARISONS]
    if line_assignment:
        labels.append(SUBTAB_LINE_ASSIGNMENT)
    return labels + [SUBTAB_EXPORT, SUBTAB_SHARE]


_CHIP_NEUTRAL_BG = "#EEF2F7"


def _metadata_ids(
    grain: _metadata_mod.Grain,
    participant: str | None,
    frames: tuple[pd.DataFrame | None, pd.DataFrame | None, pd.DataFrame | None],
) -> tuple[object, ...]:
    """The ids a ``grain``'s metadata table is looked up by for one trial, from
    its (words, fixations, raw gaze) rows."""
    trial_words, trial_fixations, trial_raw_gaze = frames
    match grain:
        case _metadata_mod.Grain.PARTICIPANT:
            ids = (participant,)
        case _metadata_mod.Grain.TRIAL:
            trial = _first_value(
                "trial_id", trial_words, trial_fixations, trial_raw_gaze
            )
            ids = (participant, trial)
        case _metadata_mod.Grain.TEXT:
            ids = (
                _metadata_mod.trial_text_id(
                    trial_fixations, trial_words, trial_raw_gaze
                ),
            )
        case _:
            assert_never(grain)
    return ids


def _metadata_chip_value(
    col: str,
    participant: str | None,
    frames: tuple[pd.DataFrame | None, pd.DataFrame | None, pd.DataFrame | None],
) -> object:
    """``col``'s value in the first attached metadata table that names it and
    has this trial's row, or None."""
    for grain in _metadata_mod.Grain:
        attached = _metadata_mod.active(grain)
        if attached is None or col not in attached.names:
            continue
        ids = _metadata_ids(grain, participant, frames)
        if ids[-1] is None:
            continue
        value = attached.values_for(*ids).get(col)
        if value is not None and not pd.isna(value):
            return value
    return None


def _chip_value_and_uniqueness(
    col: str,
    trial_words: pd.DataFrame | None,
    trial_fixations: pd.DataFrame | None,
    participant: str | None,
    trial_raw_gaze: pd.DataFrame | None = None,
) -> tuple[object, bool]:
    """``(value, is_trial_level)`` for ``col`` in the trial.

    ``value`` is the first non-null (words first, then fixations);
    ``participant_id`` resolves to the selected participant. ``is_trial_level`` is
    False when the column varies *within* this trial (so the single chip value is
    misleading) — a cheap ``nunique`` on the trial's own (small) rows, used only to
    warn. ``participant_id`` is trivially trial-level. Returns ``(None, True)``
    when nothing resolves."""
    if col == "participant_id":
        return (participant or None, True)
    for src in (trial_words, trial_fixations):
        if src is None or src.empty or col not in src.columns:
            continue
        series = src[col]
        non_null = series.dropna()
        if non_null.empty:
            # An empty column is not an answer: returning here would let a
            # recorded column that happens to be blank for this trial *block*
            # the attached metadata below, and a field the user had just added
            # to the chips would render nothing, with nothing on screen to say
            # why.
            continue
        return (non_null.iloc[0], int(series.nunique(dropna=True)) <= 1)
    # Not a recorded column — try the attached metadata tables, on the frames'
    # own identity: the trial id and the text id come off this trial's rows,
    # the text id by the same recording identity the join report used. A
    # reader's, trial's or text's attribute is constant within a trial by
    # construction, so it never earns the ⚠️ "varies within this trial" flag.
    # Checked *after* the frames, so a real column of the same name always wins.
    value = _metadata_chip_value(
        col, participant, (trial_words, trial_fixations, trial_raw_gaze)
    )
    if value is not None:
        return (value, True)
    return (None, True)


def _first_value(col: str, *frames: pd.DataFrame | None) -> object:
    """First non-null ``col`` across ``frames``, or ``None``."""
    for src in frames:
        if src is not None and not src.empty and col in src.columns:
            non_null = src[col].dropna()
            if not non_null.empty:
                return non_null.iloc[0]
    return None


def _chip_color(col: str, value_str: str) -> str:
    """Background for a chip.

    A user-picked colour (any field, any dataset — set via the ✏️ Edit
    chips popover's **Chip colours** section, `trial_chip_colors`) wins over
    everything below. Absent that, known OneStop conditions keep their
    metadata-table colour; everything else is neutral.
    """
    override = (st.session_state.get("trial_chip_colors") or {}).get(col)
    if override:
        return cast("str", override)
    return _condition_color(col, value_str.lower()) or _CHIP_NEUTRAL_BG


def _condition_color(col: str, v: str) -> str | None:
    """A known OneStop condition's metadata-table colour for the lower-cased
    value ``v``, or None."""
    if col == "difficulty_level":
        for prefix, color in _DIFFICULTY_COLORS.items():
            if v.startswith(prefix):
                return color
    elif col == "question_preview" and v in ("true", "1"):
        return _PREVIEW_COLOR
    elif col == "repeated_reading_trial" and v in ("true", "1"):
        return _REPEAT_COLOR
    elif col == "is_correct":
        if v in ("true", "1"):
            return "#d4edda"
        if v in ("false", "0"):
            return "#f8d7da"
    return None


@dataclass(frozen=True)
class ChipEntry:
    """One chip's facts, before they are drawn as a chip or a table cell.

    ``label`` and ``value`` are plain text — escaped where they are drawn.
    ``trial_level`` is False for a column that varies within the trial (drawn
    with the warning mark); ``color`` is the chip's background (`_chip_color`).
    """

    col: str
    label: str
    value: str
    trial_level: bool = True
    color: str = _CHIP_NEUTRAL_BG
    tip: str = ""  # the header's tooltip: description, source column


def _trial_chip_entries(
    trial_words: pd.DataFrame,
    trial_fixations: pd.DataFrame,
    participant: str | None,
    fields: Sequence[str] | None,
    *,
    trial_raw_gaze: pd.DataFrame | None = None,
    gaze_samples: int | None = None,
    names: ColumnNames | None = None,
) -> list[ChipEntry]:
    """The chips one trial gets for ``fields``, in order, with nothing to show
    dropped — what the chip table draws, for one reading or two.

    ``gaze_samples`` is `_summary_rows`' count in place of the samples.
    ``names`` labels the fields: the open dataset's map by default,
    the reading's own dataset's for Compare's B."""
    if names is None:
        names = active_all(st.session_state)
    entries: list[ChipEntry] = []
    # Computed once, and only if a summary chip is shown.
    summary_lookup: dict[str, Any] | None = None
    for col in fields or []:
        # Virtual summary fields (reading time / counts) — always trial-level,
        # computed once from `_summary_rows` rather than read off a column.
        if col in SUMMARY_CHIP_FIELDS:
            if summary_lookup is None:
                summary_lookup = {
                    r["Field"]: r["Value"]
                    for r in _summary_rows(
                        trial_words,
                        trial_fixations,
                        trial_raw_gaze,
                        gaze_samples=gaze_samples,
                    )
                }
            label = (
                _duration_label(trial_fixations)
                if col == "@trial_duration_s"
                else SUMMARY_CHIP_FIELDS[col]
            )
            value = summary_lookup.get(label)
            if value in (None, ""):
                # Not measured for this trial: no fixations to count, no
                # words to count, no word boxes for "Fixations in word boxes".
                continue
            entries.append(
                ChipEntry(
                    col,
                    label,
                    str(value),
                    trial_level=True,
                    color=_chip_color(col, str(value)),
                    tip=field_help(col, names),
                )
            )
            continue
        value, trial_level = _chip_value_and_uniqueness(
            col, trial_words, trial_fixations, participant, trial_raw_gaze
        )
        if value is None:
            continue
        value_str = str(value)
        # Skip empty / missing values (a "string" optional field coerces NaN to
        # the literal "nan", e.g. ET2 readers with no recorded gender).
        if value_str.strip().lower() in ("", "nan", "none", "<na>"):
            continue
        entries.append(
            ChipEntry(
                col,
                chip_field_label(col, names),
                value_str,
                bool(trial_level),
                _chip_color(col, value_str),
                field_help(col, names),
            )
        )
    return entries


def _is_number(value: str) -> bool:
    """Whether a chip value reads as a number — ``2,233`` included."""
    try:
        float(value.replace(",", ""))
    except ValueError:
        return False
    return True


def _chip_cell(
    entry: ChipEntry | None, *, extra: str = "", menu: str | None = None
) -> str:
    """One chip-table cell: the value in its chip's tint, ``–`` for a side that
    lacks it; ``extra`` is the cell's own classes and ``menu`` the right-click
    menu it opens (`context_menu.Menu` ``@<menu>``)."""
    classes = [extra] if extra else []
    if entry is None:
        classes.append("sps-ct-missing")
        body = "–"
    else:
        body = html.escape(entry.value)
        if entry.color != _CHIP_NEUTRAL_BG:
            # A pill around the value, not a filled cell: a whole tinted cell
            # glares in a dark theme. Chip tints are always light, so the
            # text is pinned dark, as on a chip.
            body = (
                f'<span class="sps-ct-tint" style="background:'
                f'{html.escape(entry.color)};color:#212529">{body}</span>'
            )
        if not entry.trial_level:
            body = f"{icon_html('warning')} {body}"
    class_attr = f' class="{" ".join(classes)}"' if classes else ""
    if menu is not None:
        class_attr += f' data-sps-menu="{html.escape(menu)}"'
    return f"<td{class_attr}>{body}</td>"


def chip_menu_name(col: str) -> str:
    """The right-click menu name of the single trial's ``col`` chip."""
    return f"chip:{col}"


def _chip_row_label(name: str | None, color: str | None) -> str:
    """A chip-table row's label: the reading's colour dot and its name."""
    dot = (
        f'<span class="sps-ct-dot" style="background:{html.escape(color)}"></span>'
        if color
        else ""
    )
    return f'<th scope="row" class="sps-ct-side">{dot}{html.escape(name or "")}</th>'


def _label_mixed_durations(sides: list[dict[str, ChipEntry]]) -> None:
    key = "@trial_duration_s"
    if len({side[key].label for side in sides if key in side}) > 1:
        for side in sides:
            if entry := side.get(key):
                scope = entry.label.split()[0].lower()
                side[key] = replace(
                    entry, label="Duration (s)", value=f"{entry.value} ({scope})"
                )


def _chip_table_html(
    *sides: tuple[str | None, str | None, list[ChipEntry]],
    order: Sequence[str],
    menus: bool = False,
    names_title: str | None = None,
) -> str:
    """The chips above the plot as a table: one column per field, one row per
    reading — Compare's table (A, B, then C and D) and, with one row, the
    single trial's.

    ``sides`` is ``(name, colour, entries)`` per row — A first. A side with no
    name gets no row label: the single trial's one row has nothing to tell apart,
    so it has no label column at all. ``order`` is the column order (the ✏️ chip
    order; Compare puts Trial ID first); a field that no side has gets no
    column. Deliberately *not* differences first: the columns would reshuffle
    every time ◀ ▶ steps to a trial that differs elsewhere.

    With two rows, a value both share is written in each row in a quieter
    weight, so what differs is what stands out. (Not once, in a cell spanning
    both rows: that reads as B's cell left blank.) A value one
    side lacks reads ``–``. Each value keeps its chip's tint, as a pill — the
    built-in condition colours and the ones picked in ✏️ — and a column
    whose values are all numbers is right-aligned so they line up.

    ``names_title`` heads the row labels, when they need saying what they are.

    Built as one line of HTML: `st.markdown` would read an indented line as code.
    """
    by_side = [{e.col: e for e in entries} for _name, _color, entries in sides]
    _label_mixed_durations(by_side)
    columns = [col for col in order if any(col in side for side in by_side)]

    numeric = {
        col: all(_is_number(side[col].value) for side in by_side if col in side)
        for col in columns
    }
    labelled = any(name for name, _color, _entries in sides)
    shared = {
        col: len(sides) > 1
        and all(col in side for side in by_side)
        and len({side[col].value for side in by_side}) == 1
        for col in columns
    }
    num_class = ' class="sps-ct-num"'

    def header(col: str) -> str:
        entry = next(side[col] for side in by_side if col in side)
        tip = f' title="{html.escape(entry.tip)}"' if entry.tip else ""
        return (
            f'<th scope="col"{num_class if numeric[col] else ""}{tip}>'
            f"{html.escape(entry.label)}</th>"
        )

    head = "".join(header(col) for col in columns)
    rows = []
    for (name, color, _entries), side in zip(sides, by_side):
        cells = []
        for col in columns:
            num = "sps-ct-num" if numeric[col] else ""
            if not shared[col]:
                cells.append(
                    _chip_cell(
                        side.get(col),
                        extra=num,
                        menu=chip_menu_name(col) if menus else None,
                    )
                )
            else:
                # Any side's warning mark says the shared value varies somewhere.
                entry = side[col]
                if any(not s[col].trial_level for s in by_side):
                    entry = replace(entry, trial_level=False)
                cells.append(
                    _chip_cell(
                        entry, extra=" ".join(filter(None, (num, "sps-ct-same")))
                    )
                )
        label = _chip_row_label(name, color) if labelled else ""
        rows.append(f"<tr>{label}{''.join(cells)}</tr>")
    corner = ""
    if labelled:
        corner = (
            f'<th scope="col" class="sps-ct-corner">{html.escape(names_title)}</th>'
            if names_title
            else '<td class="sps-ct-corner"></td>'
        )
    return (
        '<div class="sps-chip-table-wrap"><table class="sps-chip-table">'
        f"<thead><tr>{corner}{head}</tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


#: The Trial ID column Compare's table can lead with — not a chip field, so
#: it cannot collide with one (the ``trial_id`` field itself is left out there).
_TRIAL_ID_COLUMN = "@trial_id_shown"


@dataclass(frozen=True)
class ChipReading:
    """One row of a chip table — Compare's, or the Comparisons subtab's: a
    reading's own rows and its ids.

    ``raw_gaze`` is the reading's samples when the caller already holds them
    (A, C and D); ``gaze_samples`` is just their count (B —
    `_c_gaze_sample_count`)."""

    words: pd.DataFrame
    fixations: pd.DataFrame
    participant: str | None
    # `readings.trial_id_shown` — the id as the pickers show it; Compare's table
    # leads with it, the Comparisons subtab's rows are named instead.
    trial_shown: str = ""
    raw_gaze: pd.DataFrame | None = None
    gaze_samples: int | None = None
    names: ColumnNames | None = None  # its dataset's map, else the open one

    def entries(self, fields: Sequence[str] | None) -> list[ChipEntry]:
        """This reading's chips for ``fields`` (`_trial_chip_entries`)."""
        return _trial_chip_entries(
            self.words,
            self.fixations,
            self.participant,
            fields,
            trial_raw_gaze=self.raw_gaze,
            gaze_samples=self.gaze_samples,
            names=self.names,
        )


@st.cache_data(show_spinner=False, max_entries=256)
def _c_gaze_sample_count(
    _raw_gaze: pd.DataFrame,
    cache_key: tuple[Any, ...],  # noqa: ARG001 — the cache key
    participant: str | None,
    trial: str | None,
    screen: str | None,
) -> int | None:
    """How many samples B has, for its gaze-sample chip in Compare.

    Cached as a number, so a rerun neither re-cuts B's samples nor unpickles
    the trial index (a frame cached here would be). ``cache_key`` is
    ``frame_fingerprint(_raw_gaze)``. ``None`` when there are none to count — a
    multipart B whose samples carry no screen id included, which A's own
    extraction hides rather than counting every screen's samples as one.
    """
    frame = extract_trial(_raw_gaze, participant, trial)
    if screen is not None:
        if SCREEN_ID not in frame.columns:
            return None
        frame = extract_part(frame, participant, trial, screen)
    return len(frame) or None


def _trial_id_repeats_fields(trial_id: str, entries: list[ChipEntry]) -> bool:
    """Only omit an automatic ID exactly spelled out by the visible fields."""
    values = {e.col: e.value for e in entries if e.trial_level}
    if "participant_id" not in values or "trial_id" in values:
        return False
    return any(
        trial_id
        == TRIAL_ID_PART_SEPARATOR.join((values["participant_id"], values[col]))
        for col in TEXT_ID_COLUMNS
        if col in values
    )


def _render_compare_chip_table(
    fields: Sequence[str] | None,
    *,
    a: ChipReading,
    b: ChipReading,
    extras: Sequence[tuple[int, ChipReading]] = (),
) -> None:
    """Draw Compare mode's table — the chips of every reading drawn, A and B
    and then C and D (``extras``, each with its scanpath index).

    Each row is named in its scanpath's colour."""
    style_a, style_b = collect_compare_styles()
    colors = [
        style_a.get("fixation_color") or compare_palette_color(0),
        style_b.get("fixation_color") or compare_palette_color(1),
    ]
    names = ["A", "B"]
    readings_shown = [a, b]
    for idx, reading in extras:
        colors.append(
            st.session_state.get(f"cmp{idx}_fixation_color")
            or compare_palette_color(idx)
        )
        names.append(COMPARE_SIDE_LETTERS[idx])
        readings_shown.append(reading)
    rows = [reading.entries(fields) for reading in readings_shown]
    # Keep the whole column if even one ID adds information, e.g. a repeat.
    if not all(
        _trial_id_repeats_fields(reading.trial_shown, entries)
        for reading, entries in zip(readings_shown, rows, strict=True)
    ):
        for reading, entries in zip(readings_shown, rows, strict=True):
            entries.append(ChipEntry(_TRIAL_ID_COLUMN, "Trial ID", reading.trial_shown))
    sides = [
        (name, color, [e for e in entries if e.col != "trial_id"])
        for name, color, entries in zip(names, colors, rows, strict=True)
    ]
    st.markdown(
        _chip_table_html(*sides, order=[_TRIAL_ID_COLUMN, *(fields or [])]),
        unsafe_allow_html=True,
    )


def render_matches_chip_table(
    fields: Sequence[str] | None,
    rows: list[tuple[str, ChipReading]],
    colors: list[str] | None = None,
    names_title: str | None = None,
) -> None:
    """The Comparisons subtab's chip table: the selected trial and each
    match on the page, one row each, named as their panels are, under the
    fields the ✏️ chips menu picked — the table above the plot, one row per
    reading, so the matches compare down each column and a value they all
    share is written quieter.

    ``colors`` names each row in its reading's colour, as the overlay draws it.
    ``names_title`` heads the names."""
    row_colors: Sequence[str | None] = colors or [None] * len(rows)
    sides = [
        (label, color, reading.entries(fields))
        for (label, reading), color in zip(rows, row_colors)
    ]
    if any(entries for _label, _color, entries in sides):
        st.markdown(
            _chip_table_html(*sides, order=list(fields or []), names_title=names_title),
            unsafe_allow_html=True,
        )


def match_gaze_samples(raw_gaze: pd.DataFrame | None, fix: pd.DataFrame) -> int | None:
    """How many samples a Comparisons match has, on the screen it is drawn on
    — its gaze-sample chip, cached like Compare's B."""
    if raw_gaze is None or raw_gaze.empty or fix.empty:
        return None
    first = fix.iloc[0]
    screen = str(first[SCREEN_ID]) if SCREEN_ID in fix.columns else None
    return _c_gaze_sample_count(
        raw_gaze,
        frame_fingerprint(raw_gaze),
        first["participant_id"],
        first["trial_id"],
        screen,
    )


def _render_trial_condition_chips(
    trial_words: pd.DataFrame,
    trial_fixations: pd.DataFrame,
    participant: str | None,
    fields: Sequence[str] | None,
    *,
    trial_raw_gaze: pd.DataFrame | None = None,
) -> list[ChipEntry]:
    """Render the chips above the plot — the trial's identity and experiment
    conditions, so "what am I looking at" is answered at a glance. They are a
    one-row table, a column per field.

    ``fields`` is the configurable list of fields to surface (the ✏️ Edit chips
    popover). A data column that varies within the trial is shown (first value)
    but flagged with ⚠️.

    **The computed summary stats are chips too** — reading time and the counts
    are picked, ordered and coloured in the ✏️ popover like every other field,
    so the two numbers most often wanted (total reading time, fixation count)
    cost no extra click.

    It is drawn as `_chip_table_html`'s one-row table — the format of Compare's
    table, so the two modes read alike. Returns the chips drawn."""
    entries = _trial_chip_entries(
        trial_words,
        trial_fixations,
        participant,
        fields,
        trial_raw_gaze=trial_raw_gaze,
    )
    if entries:
        st.markdown(
            _chip_table_html(
                (None, None, entries), order=list(fields or []), menus=True
            ),
            unsafe_allow_html=True,
        )
    return entries


def _render_chip_menu(
    host: DeltaGenerator, words: pd.DataFrame, fixations: pd.DataFrame
) -> None:
    """The ✏️ chips menu at the end of A's trial row: show or hide the chips
    above the plot, and pick and order their fields.

    Hiding keeps ``trial_chip_fields``, so showing them again restores the same
    row; it applies to Compare's table too."""
    st.session_state.setdefault(SINGLE_SHOW_CHIPS, True)
    # Named for screen readers; `styles.py` clips the name, so the
    # pencil is still all that is drawn.
    with host.popover(
        "Trial summary above the plot",
        icon=ICONS["edit"],
        help="Show or hide the trial summary above the plot, and choose and "
        "reorder its fields.",
        width="content",
        wrap=True,
        key="iconpop_chip_fields",
    ):
        edit_model(
            st.container(key=SINGLE_SHOW_CHIPS).toggle,
            "Show the trial summary above the plot",
            key=SINGLE_SHOW_CHIPS,
            help="Hide it to give the plot more room. The fields you picked are kept.",
        )
        render_trial_chip_picker(words, fixations, host=st.container())


@dataclass(frozen=True)
class _PlaybackFacts:
    """What the **Playback settings** menu needs to know about the reading."""

    #: The view is a replay; while it is static the menu's fields are greyed.
    animate: bool
    #: Why the fields are greyed, shown at the top of the menu ("" while live).
    gate: str
    #: Either reading's timed gaze samples, when its raw gaze replays.
    timed: tuple[pd.DataFrame | None, pd.DataFrame | None]
    #: A has raw gaze, or B has gaze with a clock, so *Gaze history* applies.
    has_gaze_clock: bool
    #: The Raw gaze layer is on.
    raw_gaze_shown: bool
    #: Why the fixation marks can't grow or fade ("" when they can).
    marks_reason: str
    word_reason: str = ""
    #: The *Fixation gap* places a fixation in the replay.
    uses_gap: bool = False
    #: Some fixation of the replay has no recorded start time, and whether the
    #: replay waits for the reader to allow an estimate.
    lacks_onsets: bool = False
    awaits_estimate: bool = False


def _replay_marks_reason(
    *, trial_has_fixations: bool, compare_meta: dict[str, Any] | None
) -> str:
    """Why the replay's fixations can't grow or fade, or "" when they can."""
    if not trial_has_fixations and not (
        compare_meta and not compare_meta["fixations"].empty
    ):
        return "This replay has no fixations."
    if not st.session_state.get("global_show_fixations", True):
        return "Turn on **Fixations** to use this."
    if st.session_state.get("global_fixation_symbol") in FIXATION_GLYPH_SYMBOLS:
        return "A glyph shape (♥) neither grows nor fades."
    return ""


def _render_playback_settings(
    menu: DeltaGenerator, facts: _PlaybackFacts
) -> tuple[Any, DeltaGenerator | None, DeltaGenerator | None]:
    """The **Playback settings** menu beside the Playback switch.

    Returns the chosen playback speed and the two slots the replay fills once
    its frames are built: its timing note and its frame count (both ``None``
    while the view is static).
    """
    anim_disabled = not facts.animate
    with menu, popover_rows("animation", label_w=0.23) as form:
        st.session_state.setdefault("single_playback_speed", _ANIM_DEFAULT_SPEED)
        if facts.gate:
            st.caption(facts.gate)
        speed_col, autoplay_col = form.row(
            "Speed",
            "At ×1 one second of reading time takes one second to play. "
            "**Autoplay** starts the replay when you open the reading.",
            split=(0.68, 0.32),
        )
        playback_speed = ModelMenu().draw(
            speed_col.select_slider,
            "Playback speed",
            options=PLAYBACK_SPEED_OPTIONS,
            format_func=lambda x: f"×{x:g}",
            key="single_playback_speed",
            disabled=anim_disabled,
            label_visibility="collapsed",
        )
        ModelMenu().draw(
            autoplay_col.checkbox,
            "Autoplay",
            key="global_autoplay",
            disabled=anim_disabled,
        )
        # The duration depends on both readings when comparing.
        anim_timing_slot = st.container() if facts.animate else None
        _playback_current_rows(form, facts)
        _playback_earlier_rows(form, facts)
        _playback_gaze_rows(form, facts)
        form.group("Timing", "playback_timing")
        _playback_start_time_row(form, facts)
        anim_frames_slot = _playback_frame_rows(form, facts)
    return playback_speed, anim_timing_slot, anim_frames_slot


def _playback_slider(
    cells: Sequence[DeltaGenerator],
    label: str,
    field: str,
    help: str,
    *,
    disabled: bool,
) -> None:
    """The slider and number box of the figure setting ``field``."""
    low, high = field_bounds(field)
    numeric_slider(
        cells,
        label,
        key=f"global_{field}",
        min_value=low,
        max_value=high,
        step=0.01 if field == "spotlight_size" else 0.05,
        slider_format="%.2f",
        disabled=disabled,
        help=help,
    )


def _playback_current_rows(form: Form, facts: _PlaybackFacts) -> None:
    """What makes the current gaze stand out: the spotlight, the current word
    and a fixation that grows. Each box shares its row with its amount, greyed
    while the box is off."""
    ss = st.session_state
    anim_disabled = not facts.animate
    form.group("Current gaze", "playback_current")
    _, *shade_cells = form.check(
        "Spotlight",
        "Keep a circle around the current gaze clear and shade the rest of the "
        "screen. It follows the raw gaze point while **Raw gaze** is shown, "
        "otherwise the current fixation. The slider sets how dark the rest gets: "
        "0 leaves it as it is, 1 is black.",
        label="Shade the rest",
        split=_ANIM_AMOUNT_W,
        key="global_gaze_spotlight",
        editor=ModelMenu(),
        disabled=anim_disabled,
    )
    spotlight_off = not ss.get("global_gaze_spotlight")
    _playback_slider(
        shade_cells,
        "Shade",
        "spotlight_shade",
        "How dark the rest of the screen gets.",
        disabled=anim_disabled or spotlight_off,
    )
    size_help = "The circle's width as a share of the screen's width." + (
        " Used only with **Shade the rest** on." if spotlight_off else ""
    )
    _, *size_cells = split_row(form.indented("Size", size_help), *_ANIM_AMOUNT_W)
    _playback_slider(
        size_cells,
        "Spotlight size",
        "spotlight_size",
        size_help,
        disabled=anim_disabled or spotlight_off,
    )
    form.check(
        "Word",
        "Highlight the assigned word until the fixation ends. Gaps and "
        "unassigned fixations have no highlight."
        + (f" {facts.word_reason}" if facts.word_reason else ""),
        label="Highlight",
        split=_ANIM_CHECK_W,
        key="global_highlight_current_word",
        editor=ModelMenu(),
        disabled=anim_disabled or bool(facts.word_reason),
    )
    # Growing restyles the markers, so it does nothing while fixations are
    # hidden or drawn as a glyph (♥, a text layer).
    marks_reason = facts.marks_reason
    _, *start_cells = form.check(
        "Fixation",
        "The current fixation starts small and reaches its full size when its "
        "duration has passed. The slider sets the share of its full size it "
        "starts at." + (f" {marks_reason}" if marks_reason else ""),
        label="Grow from size",
        split=_ANIM_AMOUNT_W,
        key="global_grow_fixations",
        editor=ModelMenu(),
        disabled=anim_disabled or bool(marks_reason),
    )
    _playback_slider(
        start_cells,
        "Start size",
        "grow_start",
        "The share of its full size a fixation starts at: 0.15 starts at 15 %.",
        disabled=anim_disabled
        or bool(marks_reason)
        or not ss.get("global_grow_fixations"),
    )


def _playback_earlier_rows(form: Form, facts: _PlaybackFacts) -> None:
    """Fading the fixations before the current one, and keeping only the last
    few. Each box shares its row with its amount, greyed while the box is off."""
    ss = st.session_state
    anim_disabled = not facts.animate
    marks_reason = facts.marks_reason
    form.group("Earlier fixations", "playback_earlier")
    _, *fade_cells = form.check(
        "Fade",
        "Draw the fixations before the current one, their numbers and the "
        "saccades faded, so the current fixation stands out. The slider sets the "
        "share of their opacity they keep: 0 hides them, 1 leaves them as they "
        "are." + (f" {marks_reason}" if marks_reason else ""),
        label="Draw at opacity",
        split=_ANIM_AMOUNT_W,
        key="global_fade_fixations",
        editor=ModelMenu(),
        disabled=anim_disabled or bool(marks_reason),
    )
    _playback_slider(
        fade_cells,
        "Faded opacity",
        "fade_opacity",
        "The share of its opacity what has faded keeps.",
        disabled=anim_disabled
        or bool(marks_reason)
        or not ss.get("global_fade_fixations"),
    )
    # A trail hides markers and saccades rather than restyling them, so it
    # works with a glyph shape and with the saccades alone.
    _, kept_col = form.check(
        "Trail",
        "Keep only the last few fixations before the current one, with their "
        "numbers and the saccades between them. Older ones disappear. 0 keeps "
        "only the current one.",
        label="Keep only the last",
        split=_ANIM_PAIR_W,
        key="global_trail_fixations",
        editor=ModelMenu(),
        disabled=anim_disabled,
    )
    low, high = field_bounds("trail_length")
    ModelMenu().draw(
        kept_col.number_input,
        "Fixations kept",
        min_value=low,
        max_value=high,
        step=1,
        key="global_trail_length",
        disabled=anim_disabled or not ss.get("global_trail_fixations"),
        label_visibility="collapsed",
    )


def _playback_gaze_rows(form: Form, facts: _PlaybackFacts) -> None:
    """Which gaze samples show, and the settings that go with that choice,
    greyed for the choices they don't affect."""
    untimed = all(timed is None for timed in facts.timed)
    gaze_disabled = (
        not facts.animate
        or not facts.has_gaze_clock
        or not facts.raw_gaze_shown
        or untimed
    )
    if not facts.has_gaze_clock:
        gaze_reason = "This reading has no raw gaze. "
    elif not facts.raw_gaze_shown:
        gaze_reason = "Turn on **Raw gaze** to use this. "
    elif facts.animate and untimed:
        gaze_reason = "These samples have no recorded times. "
    else:
        gaze_reason = ""
    gaze_modes = {
        "current": "Current point",
        "trail": "Trail",
        "all": "Full history",
    }
    form.group("Raw gaze", "playback_gaze")
    mode_col, trail_label, trail_col = form.row(
        "Show",
        gaze_reason
        + "Show the latest measured point, a moving time window, or all points "
        "reached so far. **Trail (ms)** sets the window's length in milliseconds "
        "of recording time; playback speed and frame spacing do not change it.",
        split=_ANIM_CAPTIONED_W,
    )
    row_label(trail_label, "Trail (ms)", muted=True)
    gaze_mode = ModelMenu().draw(
        mode_col.selectbox,
        "Gaze history",
        options=list(gaze_modes),
        format_func=gaze_modes.get,
        key="global_gaze_history",
        disabled=gaze_disabled,
        label_visibility="collapsed",
    )
    st.session_state.setdefault("global_gaze_trail_ms", 250)
    ModelMenu().draw(
        trail_col.number_input,
        "Trail length (ms)",
        min_value=1,
        max_value=60000,
        step=1,
        key="global_gaze_trail_ms",
        disabled=gaze_disabled or gaze_mode != "trail",
        label_visibility="collapsed",
    )
    _, fade_col = form.check(
        "Samples",
        gaze_reason
        + "**Hold last point** keeps the last measured position of the **Current "
        "point** visible during a blink or a gap. With this off, the point "
        "disappears at an invalid sample or after three typical sampling "
        "intervals. **Fade by age** reduces the opacity of a trail's or a full "
        "history's older points, down to one fifth of the layer opacity.",
        label="Hold last point",
        split=_ANIM_PAIR_W,
        key="global_gaze_hold",
        editor=ModelMenu(),
        disabled=gaze_disabled or gaze_mode != "current",
    )
    ModelMenu().draw(
        fade_col.checkbox,
        "Fade by age",
        key="global_gaze_fade",
        disabled=gaze_disabled or gaze_mode == "current",
    )
    if (
        not gaze_disabled
        and gaze_mode != "current"
        and any(g is not None and len(g) > 2000 for g in facts.timed)
    ):
        st.caption(
            "The player’s Sampled preview can speed up long trails. Exports use every visible sample."
        )


def _playback_start_time_row(form: Form, facts: _PlaybackFacts) -> None:
    """Allowing estimated start times, for a replay that lacks some, and the
    pause between fixations where one places them."""
    anim_disabled = not facts.animate
    if not facts.lacks_onsets:
        reason = " Every fixation here has a recorded start time."
    elif not facts.uses_gap and not facts.awaits_estimate:
        reason = " The recorded start times already place every fixation here."
    else:
        reason = ""
    _, gap_label, gap_col = form.check(
        "Start times",
        "Play fixations without a recorded start time at one estimated from "
        "the durations and the recorded start times. Off, a trial that lacks "
        "any is not replayed. Your data does not change. The gap is the pause "
        "between two estimated fixations when the data has no start times to "
        "place them by; 0 plays them back to back." + reason,
        label="Estimate missing",
        split=_ANIM_CAPTIONED_W,
        key="global_estimate_onsets",
        editor=ModelMenu(),
        disabled=not facts.lacks_onsets
        or (anim_disabled and not facts.awaits_estimate),
    )
    row_label(gap_label, "Gap (ms)", muted=True)
    low, high = field_bounds("fixation_gap_ms")
    ModelMenu().draw(
        gap_col.number_input,
        "Fixation gap (ms)",
        min_value=low,
        max_value=high,
        step=5,
        key="global_fixation_gap_ms",
        disabled=anim_disabled or not facts.uses_gap,
        label_visibility="collapsed",
    )


def _playback_frame_rows(form: Form, facts: _PlaybackFacts) -> DeltaGenerator | None:
    """*Smoothness* and its *Frame timing*; returns the slot for the frame count."""
    anim_disabled = not facts.animate

    # The frame grid is a real tradeoff — smoothness against frame
    # count, which is what export size and render time are made of —
    # so the user sets it, and `_render_anim_info` says when the
    # frame limit coarsened it.
    def _apply_anim_quality(widget_key: str) -> None:
        if shadow_key_missing(widget_key):
            return  # the menu was not drawn: no pick to apply
        quality = st.session_state[widget_key]
        st.session_state["global_anim_quality"] = quality
        if quality == "Custom":
            st.session_state["plot_detail_frame_timing"] = True
        elif quality in _ANIM_QUALITY_PRESETS:
            interval, limit = _ANIM_QUALITY_PRESETS[quality]
            st.session_state["global_anim_grid_step_ms"] = interval
            st.session_state["global_anim_max_frames"] = limit

    current_grid = (
        int(st.session_state.get("global_anim_grid_step_ms", 100)),
        int(st.session_state.get("global_anim_max_frames", 360)),
    )
    matched_quality = next(
        (
            name
            for name, values in _ANIM_QUALITY_PRESETS.items()
            if values == current_grid
        ),
        None,
    )
    # Picking Custom on the smoothness control has to be
    # "sticky" even while the grid still equals a preset
    # exactly (the state right after switching, before
    # either slider is touched) — otherwise this re-inference
    # would snap it straight back to that preset's name. Only
    # infer a preset when the mode isn't already Custom; a
    # grid matching no preset is unambiguous either way.
    previous_quality = st.session_state.get("global_anim_quality")
    if matched_quality is None:
        st.session_state["global_anim_quality"] = "Custom"
    elif previous_quality != "Custom":
        st.session_state["global_anim_quality"] = matched_quality
    presets_help = " ".join(
        f"{name} uses a {step} ms interval with up to {cap} frames."
        for name, (step, cap) in _ANIM_QUALITY_PRESETS.items()
    )
    # A shadow of the quality worked out above: Undo, Reset, a
    # design or a settings file changes the grid, and with it the
    # quality, without this control. Under one fixed key, a closed
    # menu would send its last-shown quality back, and the callback
    # would apply that preset's grid over the change.
    quality_options = [*_ANIM_QUALITY_PRESETS, "Custom"]
    quality = st.session_state["global_anim_quality"]
    quality_key = shadow_widget_key("anim_quality", quality, seed=False)
    form.field(
        "selectbox",
        "Replay smoothness",
        display="Smoothness",
        options=quality_options,
        index=quality_options.index(quality),
        key=quality_key,
        on_change=_apply_anim_quality,
        args=(quality_key,),
        disabled=anim_disabled,
        help="More frames give smoother motion and take longer to build. "
        + presets_help,
    )
    anim_frames_slot = st.container() if facts.animate else None

    def _mark_anim_quality_custom() -> None:
        st.session_state["global_anim_quality"] = "Custom"

    # Both values remain mounted inside the disclosure, including
    # when a preset changes them or a settings file restores them.
    with detail_section(
        "Frame timing",
        key="plot_detail_frame_timing",
        expanded=st.session_state["global_anim_quality"] == "Custom",
        track=True,
    ):
        interval_help = "Milliseconds of reading time between frames."
        numeric_slider(
            form.row("Frame interval", interval_help, split=SLIDER_W),
            "Frame interval",
            key="global_anim_grid_step_ms",
            min_value=20,
            max_value=500,
            step=10,
            slider_format="%d ms",
            number_format="%d",
            on_change=_mark_anim_quality_custom,
            disabled=anim_disabled,
            help=interval_help,
        )
        limit_help = "Longer readings use a wider frame interval to fit this limit."
        numeric_slider(
            form.row("Frame limit", limit_help, split=SLIDER_W),
            "Frame limit",
            key="global_anim_max_frames",
            min_value=30,
            max_value=2000,
            step=10,
            slider_format="%d frames",
            number_format="%d",
            on_change=_mark_anim_quality_custom,
            disabled=anim_disabled,
            help=limit_help,
        )
    return anim_frames_slot


def _render_compare_mode(
    compare_host: DeltaGenerator, facts: _ModesFacts
) -> ExpanderContainer:
    """The **Compare trials** switch and its **Compare settings** menu.

    A reading to compare is the selected trial's (or screen's) fixations, or
    gaze samples that replay. Returns the menu's *Reading labels* section,
    which the plot stage fills once it knows both readings.
    """
    animate = facts.animate
    compare_requested = facts.compare_requested
    comparing = facts.comparing
    has_reading = facts.has_fixations or facts.samples_play
    with compare_host.container(
        horizontal=True,
        wrap=False,
        vertical_alignment="center",
        gap=None,
        key="split_mode_compare",
    ):
        # This key is wire format (`?compare=` turns it on), so it
        # is seeded rather than given a `value=`: an explicit default fights
        # the deep link the same way it would fight a restored config.
        compare_unavailable = (
            not animate
            and not st.session_state[SINGLE_COMPARE_TOGGLE]
            and static_plot_view() == "illustration"
        )
        if compare_unavailable:
            # On returning to an illustration, disabling the widget would
            # discard the just-received click that switched comparison off.
            st.session_state[SINGLE_COMPARE_TOGGLE] = False
        edit_model(
            st.container(key=SINGLE_COMPARE_TOGGLE, width="content").toggle,
            f"{ICONS['compare']} Compare trials",
            key=SINGLE_COMPARE_TOGGLE,
            wrap=True,
            disabled=compare_unavailable,
            help="Choose Scanpath, Replay or Heatmap to compare trials."
            if compare_unavailable
            else "Add a second scanpath to the figure, overlaid or in a separate panel.",
        )
        cmp_disabled = not comparing
        if not compare_requested:
            cmp_gate = f"{ICONS['warning']} Turn on **Compare trials** to change these."
        elif not has_reading:
            cmp_gate = (
                f"{ICONS['warning']} This {facts.where} has no fixations to compare."
            )
        elif not comparing:
            cmp_gate = f"{ICONS['warning']} Choose a second reading above the plot."
        else:
            cmp_gate = ""
        with (
            st.popover(
                "Compare settings",
                width="content",
                key="split_mode_compare_popover",
                on_change=plot_popover_on_change(),
                help="Compare settings. "
                + (
                    "Replay scanpath B in step with A."
                    if animate
                    else "Overlay another trial's scanpath or view them side by side."
                ),
            ),
            popover_rows("compare") as form,
        ):
            # Animate does not hide this block: hidden, it would read
            # as "Compare has almost no settings" and hide one control
            # (Stimulus from) that a co-replay honours perfectly
            # well. Same contract as the two ▾ triggers
            # themselves: what a mode offers stays on screen, and only
            # what genuinely does not apply goes grey, with the reason
            # in its tooltip.
            if cmp_gate:
                st.caption(cmp_gate)
            layout_gate = cmp_gate or (
                f"{ICONS['warning']} An animated comparison is always an overlay."
                if animate
                else ""
            )
            # Seed so the control shows "Overlay" selected by default
            # (`render_single_trial_tab` reads this key to resolve compare_layout).
            st.session_state.setdefault(SINGLE_COMPARE_LAYOUT, "Overlay")
            chart_fields = (
                st.session_state.get("global_x_field", "x"),
                st.session_state.get("global_y_field", "y"),
            )
            chart_layout = not animate and chart_fields != ("x", "y")
            # The three segments need the room a narrower title column
            # leaves; at the popovers' width they wrap.
            replace(form, label_w=0.2).field(
                "segmented_control",
                "Layout",
                options=["Overlay", "Side by side", "Stacked"],
                required=True,
                format_func=lambda value: (
                    "Top & bottom" if value == "Stacked" else value
                ),
                width="stretch",
                key=SINGLE_COMPARE_LAYOUT,
                editor=ModelMenu(),
                disabled=cmp_disabled or animate,
                help=gated_help(
                    "Overlay both scanpaths, or give each its own panel.",
                    layout_gate,
                ),
            )
            # "Resolve, don't rewrite": the stored layout is untouched
            # while Animate holds the figure on overlay, so say where
            # the user's own choice went instead of letting a greyed
            # control show a layout the plot isn't in.
            stored_layout = st.session_state.get(SINGLE_COMPARE_LAYOUT)
            if animate and stored_layout != "Overlay":
                st.caption(
                    "Overlaid in **Replay**. Your layout "
                    "comes back when you turn it off."
                )
            # Overlay pools both trials into one axis range, so
            # across datasets an overlay with a screen-position axis
            # is allowed only when both were recorded on the same
            # screen size. This note
            # stays generic. The caption under the
            # figure has the specific answer, and the resolve happens
            # there too, *without* rewriting the key, so a
            # same-dataset pair gets the user's Overlay back.
            # A reading chart draws no word boxes, so only a screen
            # overlay has a stimulus to choose.
            overlaid = animate or (stored_layout == "Overlay" and not chart_layout)
            screen_gated = overlaid or (
                stored_layout == "Overlay" and chart_axes.in_screen_pixels(chart_fields)
            )
            if _compare_source_name() is not None and screen_gated:
                st.caption(
                    "Across datasets, Overlay needs both to be recorded on "
                    "the same screen size."
                )
            # Two datasets' AOIs coincide only when the text
            # is identical, so an overlay can otherwise stack two
            # offset sets of rectangles. Overlay-only — each panel of
            # a split layout owns its own stimulus, and dropping one
            # would just blank half the figure, so there it greys. A
            # co-replay *is* an overlay, and `make_scanpath_animation`
            # reads `compare_stimulus` (it is what stops a
            # cross-dataset replay running B's trace over A's text),
            # so this one is live under Animate rather than greyed.
            st.session_state.setdefault(SINGLE_COMPARE_STIMULUS, "Both")
            form.field(
                "segmented_control",
                "Stimulus from",
                display="Replay text (Both uses A)" if animate else "Overlay text",
                options=["Both", "A", "B"],
                key=SINGLE_COMPARE_STIMULUS,
                editor=ModelMenu(),
                disabled=cmp_disabled or not overlaid,
                help=gated_help(
                    "Which trial's word boxes and text an overlay draws."
                    + (
                        " A replay draws one stimulus layer, so **Both** means A's."
                        if animate
                        else ""
                    ),
                    cmp_gate,
                ),
            )
            form.check(
                "Trial arrows",
                "Move each trial picker by one reading when you use the arrows.",
                label="Step A and B together",
                split=(0.9, 0.1),
                key=COMPARE_STEP_LINK_KEY,
                editor=ModelMenu(),
                disabled=cmp_disabled,
            )
            # Both label previews use the fixation windows selected below.
            compare_labels = detail_section(
                "Reading labels", key="plot_detail_compare_labels", track=True
            )
    return compare_labels


@dataclass(frozen=True)
class _StaticReading:
    """The selected reading as the static figure draws it."""

    participant: str
    trial: str
    #: The screen being drawn, or ``None`` for a whole trial.
    screen: str | None
    words: pd.DataFrame
    #: Every fixation of the trial, or of the screen drawn, for the alt text.
    fixations: pd.DataFrame
    #: The fixations in the selected index window, before drift correction.
    window_fixations: pd.DataFrame
    #: The fixations the figure draws: the window, drift corrected when it is on.
    plot_fixations: pd.DataFrame
    #: Drift correction moved ``plot_fixations`` off ``window_fixations``.
    drift_corrected: bool
    raw_gaze: pd.DataFrame | None


@dataclass(frozen=True)
class _StaticView:
    """How the static figure is drawn and where it goes."""

    settings: FigureSettings
    viz_settings: dict[str, Any]
    canvas: tuple[int, int]
    save_slug: str
    combo_row: Callable[[], dict[str, Any] | None]
    #: The card that covers the plot while it draws.
    loading_slot: DeltaGenerator


def _static_settings(reading: _StaticReading, view: _StaticView) -> FigureSettings:
    """The settings the static figure on screen is built from.

    The corrected frame (``plot_fixations``) is built by the caller and shared
    with the animation and comparison paths. Only the static figure can colour
    by line *and* draw the faint original→corrected connectors, so those two
    overrides are derived here. The corrected frame's snapped y already busts
    the figure cache; the extra kwargs keep the key varying when only the
    algorithm or the connectors change.
    """
    extra_settings: dict[str, Any] = {}
    if reading.drift_corrected:
        extra_settings["color_by_line"] = True
        if view.viz_settings.get("align_connectors"):
            extra_settings["show_connectors"] = True
            extra_settings["connector_y"] = tuple(
                pd.to_numeric(reading.window_fixations["y"], errors="coerce")
            )
    return view.settings.with_overrides(**extra_settings)


def _titled_static_figure(
    reading: _StaticReading, view: _StaticView, settings: FigureSettings
) -> go.Figure:
    """The static figure of ``settings`` with its title and caption."""
    fig = _cached_static_figure(reading, settings)
    _apply_preprocessing_caption(fig, reading.participant, reading.trial)
    _apply_title_caption(
        fig,
        view.viz_settings,
        reading.words,
        reading.plot_fixations,
        reading.participant,
        trial=reading.trial,
        combo_row=view.combo_row,
    )
    return fig


def _exported_static_figure(
    reading: _StaticReading, view: _StaticView
) -> go.Figure | None:
    """The static figure with the picked items marked in it, for Export;
    ``None`` when exports leave them out. On screen the page marks them over the
    figure (`data_panel`), so that picking one redraws nothing."""
    picked = included_selection(st.session_state)
    if not picked:
        return None
    settings = _static_settings(reading, view).with_overrides(**picked)
    return _titled_static_figure(reading, view, settings)


def _render_static_scanpath(reading: _StaticReading, view: _StaticView) -> go.Figure:
    """Draw the static Scanpath figure and the notes under it; returns it."""
    static_settings = _static_settings(reading, view)
    _amend_snippet_settings(
        static_settings.with_overrides(**included_selection(st.session_state))
    )
    canvas_width, canvas_height = view.canvas
    with loading.card(
        view.loading_slot,
        key="single",
        title="Drawing the scanpath",
        size=loading.plot_size("single", canvas_width, canvas_height),
    ):
        displayed_fig = _titled_static_figure(reading, view, static_settings)
        render_true_scale_chart(
            displayed_fig,
            key=DATA_PANEL_PLOT_KEY,
            download_name=f"scanpath_{_safe_filename(view.save_slug)}",
            alt=_scanpath_alt(
                reading.participant,
                _metadata_mod.trial_text_id(reading.plot_fixations, reading.words)
                or reading.trial,
                len(reading.fixations),
                displayed_fig,
            ),
            fit_window=True,
        )
    _offer_heatmap_range_pin(displayed_fig, static_settings)
    note = _full_screen_note(view.viz_settings, canvas_width, canvas_height)
    if note and (static_settings.x_field, static_settings.y_field) == ("x", "y"):
        st.caption(note)
    if note := _off_words_note(
        displayed_fig,
        static_settings,
        [_DrawnReading(reading.words, reading.plot_fixations, reading.raw_gaze)],
    ):
        st.caption(note)
    return displayed_fig


class _DrawnReading(NamedTuple):
    """One reading's tables as a figure was handed them."""

    words: pd.DataFrame
    fixations: pd.DataFrame
    samples: pd.DataFrame | None


def _off_words_note(
    fig: go.Figure, settings: FigureSettings, readings: Iterable[_DrawnReading]
) -> str:
    """How many gaze samples and fixations of ``readings`` a word-number axis
    leaves out of ``fig``, having no word to put them on; ``""`` when it draws
    every one. A layer the chart's other axis can't place isn't counted."""
    fields = (settings.x_field, settings.y_field)
    word = chart_axes.WORD_NUMBER
    if word not in fields:
        return ""
    axis, other = ("x", fields[1]) if fields[0] == word else ("y", fields[0])
    samples = fixations = fixations_off = 0
    for reading in readings:
        if settings.show_raw_gaze and chart_axes.drawable_raw_samples(
            (other, other), reading.samples, reading.fixations
        ):
            samples += len(cast("pd.DataFrame", reading.samples))
        placed = chart_axes.with_fixation_words(reading.fixations, reading.words)
        if (
            settings.show_fixations
            and word in placed
            and chart_axes.drawable_fixations((other, other), placed)
        ):
            fixations += len(placed)
            fixations_off += int(placed[word].isna().sum())
    # A reading with no sample on a word has no trace, so the samples left out
    # are those that no trace draws.
    samples_on = sum(
        int(np.isfinite(_trace_coordinates(getattr(trace, axis)).astype(float)).sum())
        for trace in fig.data
        if tagged_trace_layer(trace) == "raw_gaze" and getattr(trace, axis) is not None
    )
    counts = [
        f"{off:,} of {total:,} {name}"
        for name, off, total in (
            ("gaze samples", samples - samples_on, samples),
            ("fixations", fixations_off, fixations),
        )
        if off > 0
    ]
    if not counts:
        return ""
    return f"{' and '.join(counts)} are on no word and are not drawn."


def _cached_static_figure(
    reading: _StaticReading, static_settings: FigureSettings
) -> go.Figure:
    """The static figure, built through the figure cache."""
    build_inputs = static_settings.for_builder(accepted("static"))
    # The builder never reads the title/caption styling —
    # `_apply_title_caption` stamps it on the copy after the cache —
    # so it keys no rebuild.
    for name in TEXT_STYLE_FIELDS:
        build_inputs.pop(name, None)
    # Nor does it read how items picked by hand are marked while it marks none.
    for item, style in (("fixation", "symbol"), ("word", "style")):
        if not build_inputs.get(f"selected_{item}s"):
            build_inputs.pop(f"selected_{item}_{style}", None)
            build_inputs.pop(f"selected_{item}_color", None)
    build_inputs["raw_gaze"] = reading.raw_gaze
    if chart_axes.ELAPSED in (static_settings.x_field, static_settings.y_field):
        origin = chart_axes.origin_ms(reading.plot_fixations)
        build_inputs["reading_origin_ms"] = None if pd.isna(origin) else origin
    # Not options, but the figure's text and its category colours.
    build_inputs["column_labels"] = static_settings.column_labels
    build_inputs["color_categories"] = static_settings.color_categories
    return _cached_scanpath_figure(
        reading.words,
        reading.plot_fixations,
        static_settings,
        reading.raw_gaze,
        fig_key=_figure_input_key(reading.words, reading.plot_fixations, build_inputs),
    )


def _offer_heatmap_range_pin(fig: go.Figure, static_settings: FigureSettings) -> None:
    """Offer to keep a heatmap's automatic range for other trials.

    Under the figure, not above it: a button that comes with the heatmap
    would push the figure down as the heatmap is switched on."""
    if (
        not static_settings.show_heatmap
        or static_settings.heatmap_color_range is not None
    ):
        return
    for trace in fig.data:
        meta = trace.meta if isinstance(trace.meta, dict) else {}
        if bounds := (
            meta.get("word_heatmap_range") or meta.get("smoothed_heatmap_range")
        ):
            st.button(
                "Use this heatmap range for other trials",
                key="pin_word_heatmap_range",
                on_click=pin_word_heatmap_range,
                args=(tuple(bounds),),
                help="Keep the values at the two ends of this figure’s color scale as the fixed range.",
            )
            break


@dataclass(frozen=True)
class _ReplayReadings:
    """The readings the Scanpath view replays: A, and B in a co-replay."""

    #: ``Mode.REPLAY`` replays A alone, ``Mode.CO_REPLAY`` A and B together.
    mode: Mode
    participant: str
    trial: str
    screen: str | None
    words: pd.DataFrame
    #: Every fixation of A's trial (or screen), for the different-texts note.
    fixations: pd.DataFrame
    #: The fixations A's replay draws: its window, drift corrected when on.
    plot_fixations: pd.DataFrame
    #: A's and B's timed gaze samples, when their raw gaze replays.
    timed: tuple[pd.DataFrame | None, pd.DataFrame | None]
    #: B's reading (its frames, dataset and own page), while comparing.
    compare_meta: dict[str, Any] | None
    #: Every fixation of B's trial, for the note when B has none.
    compare_fix: pd.DataFrame
    #: B's fixations in its window, drift corrected when on.
    plot_compare_fix: pd.DataFrame
    compare_participant: str | None
    compare_trial: str | None
    compare_screen: str | None
    #: C and D, the readings beyond B.
    extra_metas: list[dict[str, Any]]
    #: Whose stimulus the comparison draws: "a", "b" or "both".
    compare_stimulus: str
    #: Compare trials is on with a second reading picked.
    comparing: bool
    #: The pair can share one screen, and why not when it can't.
    comparable: bool
    setup_note: str


@dataclass(frozen=True)
class _ReplayBuild:
    """How the replay is built and where it goes."""

    settings: FigureSettings
    viz_settings: dict[str, Any]
    playback_speed: float
    drift_corrected: bool
    align_algorithm: str
    canvas: tuple[int, int]
    #: The card that covers the plot while the frames build.
    loading_slot: DeltaGenerator


def _render_replay(
    readings: _ReplayReadings, view: _ReplayBuild
) -> tuple[Any, str, str]:
    """Build and draw the Scanpath view's replay, then say what a comparison
    could not replay or that its texts differ. Returns the player's view, the save slug and the file
    stem the animation's exports use."""
    co_replay = readings.mode is Mode.CO_REPLAY
    replay_inputs = (
        readings.words,
        readings.plot_fixations,
        readings.compare_meta["words"] if co_replay and readings.compare_meta else None,
        readings.plot_compare_fix if co_replay else None,
        readings.participant,
        readings.trial,
        readings.compare_participant,
        readings.compare_trial,
    )
    dataset_name_b = _compare_dataset_name(readings.compare_meta)
    # Planned before the card opens, since the replay's task is keyed by its
    # frames — a setting that changes them cancels the build under way — and
    # the build below uses this very plan.
    replay = _plan_replay(
        *replay_inputs[:4],
        selected_participant=readings.participant,
        selected_trial=readings.trial,
        compare_participant=readings.compare_participant,
        compare_trial=readings.compare_trial,
        settings=_replay_settings(readings, view),
        raw_gaze=readings.timed[0],
        raw_gaze_b=readings.timed[1] if co_replay else None,
        viz_settings=view.viz_settings,
        playback_speed=view.playback_speed,
        drift_corrected=view.drift_corrected,
        dataset_name_b=dataset_name_b,
        extras=_replay_extras(
            readings.extra_metas,
            view.align_algorithm,
            view.viz_settings.get("compare_styles_extra"),
        )
        if co_replay
        else (),
    )
    anim_task = _animation_task_key(
        readings.participant,
        readings.trial,
        readings.screen,
        compare=(
            (
                readings.compare_participant,
                readings.compare_trial,
                readings.compare_screen,
            )
            if co_replay
            else None
        ),
        inputs=replay.key,
    )
    _claim_animation_task(anim_task)
    canvas_width, canvas_height = view.canvas
    with loading.card(
        view.loading_slot,
        key="single_anim",
        title="Building the replay",
        steps=("Building frames", "Preparing the player"),
        size=loading.plot_size(
            "single_anim", canvas_width, canvas_height, animation=True
        ),
        task_key=anim_task,
        cancel=loading.Cancel("Show static plot", _cancel_animation, args=(anim_task,)),
    ):
        drawn = _build_and_render_animation(
            # Every frame but B's, which `replay` carries.
            *replay_inputs[:2],
            *replay_inputs[4:6],
            compare_participant=readings.compare_participant,
            compare_trial=readings.compare_trial,
            viz_settings=view.viz_settings,
            plan=replay,
            dataset_name_b=dataset_name_b,
        )
    _release_animation_task(anim_task)
    _replay_compare_note(readings)
    return drawn


def _replay_settings(readings: _ReplayReadings, view: _ReplayBuild) -> FigureSettings:
    """The replay's settings: a co-replay of B's stimulus puts its one page
    under the text it draws."""
    if readings.mode is not Mode.CO_REPLAY or readings.compare_stimulus != "b":
        return view.settings
    settings = view.settings.with_overrides(
        **_page_under_text_b(view.settings, view.viz_settings, readings.compare_meta)
    )
    _amend_snippet_own_pages(
        {"": _own_page_b(view.viz_settings, readings.compare_meta)}
    )
    return settings


def _replay_compare_note(readings: _ReplayReadings) -> None:
    """Say what a comparison's replay leaves out, or that its texts differ."""
    if readings.comparing and not readings.comparable:
        # The replay has no split layout and shows A alone, so that is what it
        # says; the gate's reason (`setup_note`) says only why the pair cannot
        # share a screen.
        st.warning(
            "An animated comparison needs all its trials on the same "
            f"screen. {readings.setup_note} Only scanpath A is replayed.",
            icon=ICONS["warning"],
        )
    elif readings.comparing and readings.mode is Mode.CO_REPLAY and readings.setup_note:
        st.warning(readings.setup_note, icon=ICONS["warning"])
    elif readings.comparing and readings.mode is not Mode.CO_REPLAY:
        st.warning(
            "Scanpath B has no fixations or visible timed samples here, so only scanpath A is replayed."
            if readings.compare_fix.empty
            else "Scanpath B’s index range contains no fixations. Only scanpath A is replayed."
        )


@dataclass(frozen=True)
class _ChipsInput:
    """The reading the condition chips describe and, while comparing, B."""

    participant: str
    trial: str
    #: The words, fixations and samples of the screen drawn.
    words: pd.DataFrame
    fixations: pd.DataFrame
    trial_raw_gaze: pd.DataFrame
    #: The dataset's samples after A's filters, and before them.
    raw_gaze: pd.DataFrame | None
    raw_gaze_all: pd.DataFrame | None
    #: The words and fixations the trial filters are offered from.
    filter_frames: tuple[pd.DataFrame, pd.DataFrame]
    comparing: bool
    compare_meta: dict[str, Any] | None
    #: Scanpaths C and D, as `_render_compare_extra` builds them.
    extra_metas: Sequence[dict[str, Any]]
    compare_participant: str | None
    compare_trial: str | None
    compare_screen: str | None
    #: B's own dataset, when it is not A's.
    data_source: SecondaryDataset | None


def _render_reading_chips(chips: _ChipsInput) -> None:
    """The condition chips above the plot: A's row, or one table of every
    reading drawn while comparing."""
    # The ✏️ menu that picks the fields — and hides the row — ends A's
    # trial row (`_render_chip_menu`), right above the table's top-right
    # corner, so the table has the plot's whole width.
    chip_fields = st.session_state.get("trial_chip_fields") or []
    drawn: list[ChipEntry] = []
    if st.session_state.get(SINGLE_SHOW_CHIPS, True):
        if chips.comparing and chips.compare_meta:
            # B's gaze-sample count, only while that chip is shown. A
            # cross-dataset B counts its own dataset's samples; otherwise
            # read off the *unfiltered* samples: B's pool
            # ignores A's filters, so A's `raw_gaze` can lack B.
            b_samples = (
                chips.data_source.raw_gaze
                if chips.data_source is not None
                else chips.raw_gaze
                if chips.raw_gaze_all is None
                else chips.raw_gaze_all
            )
            b_gaze_samples = (
                _c_gaze_sample_count(
                    b_samples,
                    frame_fingerprint(b_samples),
                    chips.compare_participant,
                    chips.compare_trial,
                    chips.compare_screen,
                )
                if "@gaze_sample_count" in chip_fields
                and b_samples is not None
                and not b_samples.empty
                else None
            )
            _render_compare_chip_table(
                chip_fields,
                a=ChipReading(
                    words=chips.words,
                    fixations=chips.fixations,
                    raw_gaze=chips.trial_raw_gaze,
                    participant=chips.participant,
                    trial_shown=trial_id_shown(
                        chips.trial,
                        chips.fixations,
                        chips.words,
                        composite_cols=st.session_state.get("_composite_trial_columns")
                        or (),
                    ),
                ),
                b=ChipReading(
                    words=chips.compare_meta["words"],
                    fixations=chips.compare_meta["fixations"],
                    gaze_samples=b_gaze_samples,
                    participant=chips.compare_participant,
                    names=(
                        across_tables(chips.data_source.column_names)
                        if chips.data_source is not None
                        else None
                    ),
                    trial_shown=trial_id_shown(
                        chips.compare_trial,
                        chips.compare_meta["fixations"],
                        chips.compare_meta["words"],
                        participant_id=chips.compare_meta.get("raw_participant"),
                    ),
                ),
                extras=[
                    (_extra_index(meta), _extra_chip_reading(meta))
                    for meta in chips.extra_metas
                ],
            )
        else:
            drawn = _render_trial_condition_chips(
                chips.words,
                chips.fixations,
                chips.participant,
                chip_fields,
                trial_raw_gaze=chips.trial_raw_gaze,
            )
    context_menu.render(
        st.container(),
        [
            _chip_menu(entry, chips.words, chips.fixations, chips.filter_frames)
            for entry in drawn
        ],
        key=CHIP_MENU_KEY,
    )


#: The right-click menus of the single trial's summary chips.
CHIP_MENU_KEY = "context_menu_chips"


def _chip_menu(
    entry: ChipEntry,
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    filter_frames: tuple[pd.DataFrame, pd.DataFrame],
) -> context_menu.Menu:
    """One summary chip's right-click menu: keep only the trials with its
    value (while the dataset has another one), copy the value, or hide the
    field. ``words`` and ``fixations`` are the trial's."""
    value = filter_value_of(entry.col, words, fixations) if entry.trial_level else None
    # Reads the whole dataset's column, so only for a field the filter lists.
    if value is not None and not filter_has_a_choice(entry.col, *filter_frames):
        value = None
    return context_menu.Menu(
        f"@{chip_menu_name(entry.col)}",
        entry.label,
        [
            context_menu.Item(
                "only",
                f"Show only trials with {entry.label} = {entry.value}",
                partial(keep_only, f"filter_{entry.col}", value),
            )
            if value is not None
            else None,
            context_menu.copy_item("copy", "Copy value", entry.value),
            None,
            context_menu.Item(
                "hide", "Hide this field", partial(_hide_chip, entry.col)
            ),
        ],
    )


def _hide_chip(col: str) -> None:
    """Take ``col`` off the trial summary; ✏️ adds it back."""
    fields = st.session_state.get(TRIAL_SUMMARY_FIELDS) or []
    set_summary_fields([f for f in fields if f != col])


def _extra_chip_reading(meta: dict[str, Any]) -> ChipReading:
    """Scanpath C's or D's row of Compare's chip table."""
    samples = meta["raw_gaze"]
    return ChipReading(
        words=meta["words"],
        fixations=meta["fixations"],
        raw_gaze=samples if samples is not None and not samples.empty else None,
        participant=meta["raw_participant"],
        names=meta.get("column_names"),
        trial_shown=trial_id_shown(
            meta["trial"],
            meta["fixations"],
            meta["words"],
            participant_id=meta["raw_participant"],
        ),
    )


def _render_subtab_bar() -> tuple[bool, dict[str, TabContainer]]:
    """Draw the Scanpath view's subtab bar, and a ``?match=`` link's note
    above it, and settle which subtab is open (``single_subtab``) before the
    caller draws the bodies. Returns whether Essentials is on and each
    subtab of this mode by its label."""
    simple = ui_mode.is_simple()
    subtab_labels = subtab_labels_for(
        simple=simple, line_assignment=drift_correction_enabled()
    )
    # A link's `?match=` opens Comparisons until the subtab has read it;
    # Essentials, which has no Comparisons, says where it is instead.
    match_link = st.session_state.get(MATCH_LINK_STATE_KEY)
    match_waiting = (
        bool(match_link) and match_link.get("open", True) and not match_link.get("done")
    )
    if match_waiting and not simple:
        st.session_state["single_subtab"] = SUBTAB_COMPARISONS
    link_note = st.container()
    if match_waiting and simple:
        link_note.info(
            "This link opens the Comparisons subtab, which only Full shows. "
            "Switch to Full to see it."
        )
    # The bar's identity includes its labels, so a mode switch makes it a
    # new widget that would start on its first tab. Writing the selection
    # back before the bar is created carries it over, and a subtab the mode
    # lacks (a switch to Essentials from Comparisons, a tutorial step naming
    # one) falls back to the mode's first.
    if "single_subtab" in st.session_state:
        held = st.session_state["single_subtab"]
        st.session_state["single_subtab"] = (
            held if held in subtab_labels else subtab_labels[0]
        )
    _subtabs = st.tabs(
        subtab_labels,
        # A plain `st.tabs` executes EVERY tab's body on every run — only the
        # display is client-side — so the four expensive panels the caller draws would be
        # rebuilt on every rail tweak whether or not the user ever opened
        # them: 42% of a rerun on the bundled demo, and it scales with corpus
        # size.
        #
        # Keyed tabs fix that: with a `key` and `on_change="rerun"`, each tab
        # object exposes `.open`, so a body can be rendered only when its tab
        # is the selected one. The trade is that switching tabs costs a rerun
        # instead of being instant — worth it at ~0.3s, and the tab the user
        # is actually looking at is the one that stays fast.
        key="single_subtab",
        on_change="rerun",
    )
    by_label = dict(zip(subtab_labels, _subtabs))
    # Share → Link carries the Match field only when shared from Comparisons.
    if st.session_state.get("single_subtab") not in (
        SUBTAB_COMPARISONS,
        SUBTAB_SHARE,
    ):
        st.session_state.pop(MATCH_SHARE_STATE_KEY, None)
    return simple, by_label


def _render_trial_filters(
    host: DeltaGenerator,
    words_all: pd.DataFrame,
    fixations_all: pd.DataFrame,
    raw_gaze_all: pd.DataFrame | None,
    combos: pd.DataFrame,
) -> None:
    """Every way to narrow the pool, behind one funnel, and the chips' menu.

    The funnel and the chips' menu are each their own Full-only
    container, so each stays a direct child of the ``railbtn_*``
    cluster and lays out as the cluster's other cells do. In Essentials
    they stay in the page, hidden, with their values, and a ＋ More
    list takes the cell."""
    funnel = ui_mode.advanced_only(host, "trial_filters")
    pop = funnel.popover(
        "Filter the trial list",
        icon=_FILTER_ICON,
        width="content",
        help="Select the whole readings available in the trial list.",
        key=FILTER_POPOVER_KEY,
    )
    box = pop.container(key="tour_grp_narrow_by")
    box.caption(
        "Select whole readings. Each selected reading keeps all of its fixations"
        + (", of the eye chosen here." if dataset_eyes() else ".")
    )
    render_pool_filters(box, words_all, fixations_all, raw_gaze_all)
    # After the filters, so the dot reflects this run's edits.
    funnel.html(funnel_state_css(active=has_active_trial_filters() or eye_chosen()))
    # The chips' menu ends A's cluster (◀ ▶ ⇅ 🔎 ✏️), right above the chip
    # table's top-right corner, where it stays while the table is hidden.
    # Drawn here, before the table reads `trial_chip_fields`, so an edit
    # applies the same run.
    _render_chip_menu(
        ui_mode.advanced_only(host, "chip_fields"), words_all, fixations_all
    )
    ui_mode.render_more_popover(
        ui_mode.simple_only(host, "picker_more"),
        "picker",
        multiple_trials=len(combos) > 1,
    )


class _PlotLayout(NamedTuple):
    """The Scanpath view's slots below the trial row, in screen order."""

    compare_slot: DeltaGenerator
    chips_slot: DeltaGenerator
    #: The data panel's column, while the panel is open.
    data_panel_slot: DeltaGenerator | None
    #: The row above the open panel's table, which the table switch goes in.
    data_panel_head: DeltaGenerator | None
    plot_notes_slot: DeltaGenerator
    plot_slot: DeltaGenerator
    plot_loading_slot: DeltaGenerator
    #: Notes on the figure that come and go with the trial or an option, under
    #: it so the figure keeps its place (and its size: `fitRoom`).
    figure_notes_slot: DeltaGenerator
    subtabs_slot: DeltaGenerator


#: The data panel's button over the figure area's top-left corner: over the
#: empty left end of the row the zoom buttons sit in, above the figure
#: (`styles.py`, and `_TRUE_SCALE_TEMPLATE`'s ``insetToolbar``, which keeps a
#: replay's ▶ clear of it).
FIGURE_TOOLS_KEY = "figure_tools"


def _figure_tools(host: DeltaGenerator) -> DeltaGenerator:
    """The row over the figure area's top-left corner, which takes no
    height."""
    return host.container(
        key=FIGURE_TOOLS_KEY,
        horizontal=True,
        width="content",
        gap="small",
        vertical_alignment="center",
    )


def _reserve_plot_layout(host: DeltaGenerator) -> _PlotLayout:
    """Reserve, in ``host``, the slots the Scanpath view fills once the reading
    is resolved, and draw the data panel's button into its place."""
    # Slots filled once the selection is resolved (chips need the trial).
    #
    # Creation order *is* screen order, so these reservations are the whole
    # layout: **both control lines first, then the chips** (control A ·
    # control B · chips), so the A and B selectors sit together rather than
    # a strip apart. The chips of every reading are one table in
    # `chips_slot`, its rows named in each scanpath's colour.
    # Keyed containers double as welcome-tour spotlight targets.
    compare_slot = host.container(key="tour_grp_compare_picker")
    # Full-only: Essentials hides the trial summary table (the wrapper is
    # drawn either way, so the figure keeps its position).
    chips_slot = ui_mode.advanced_only(host, ui_mode.TRIAL_CHIPS).container(
        key="tour_grp_chips"
    )
    figure_area: Any = host.container(key="scanpath_figure_area")
    # Notes about the figure that come *before* it sit above the panel and
    # the stage, so the figure is always the stage's second child and a
    # figure already on screen stays put while the next one is built.
    plot_notes_slot = figure_area.container()
    # The data panel's button sits at the figure area's top-left corner, open
    # or closed, always in the same place in the page, so a click neither
    # moves it nor leaves a copy of it behind while the panel is drawn: over
    # the figure's toolbar row while the panel is closed, and before the
    # open panel's table switch.
    data_panel.render_toggle(_figure_tools(figure_area))
    # The panel's column is always there, hidden while the panel is closed
    # (`styles.py`), so opening it resizes the figure beside it rather than
    # drawing the figure again in a new place.
    panel_col, figure_col = figure_area.columns(
        [1.35, 2.65], gap="small", vertical_alignment="top"
    )
    data_panel_slot = data_panel_head = None
    if data_panel.panel_table() is not None:
        data_panel_head = panel_col.container(
            key="data_panel_head",
            horizontal=True,
            gap="small",
            vertical_alignment="center",
        )
        # Filled once the reading is resolved. A plain container, not an
        # `st.empty`: a placeholder drawn first would replace the panel on
        # every rerun, remounting the table (losing its scroll) and the link.
        data_panel_slot = panel_col.container(key="data_panel")
    else:
        panel_col.html(f'<span class="{DATA_PANEL_CLOSED_CLASS}" hidden></span>')
    with figure_col:
        plot_slot = st.container(key="tour_grp_plot")
        # The stage's first child: the size box + loading card (styles.py).
        plot_loading_slot = plot_slot.empty()
        figure_notes_slot = st.container(key="figure_notes")

    # Keep the panels immediately below the plot even when the controls
    # extend farther down the right side.
    subtabs_slot = host.container(key="tour_grp_subtabs")
    return _PlotLayout(
        compare_slot,
        chips_slot,
        data_panel_slot,
        data_panel_head,
        plot_notes_slot,
        plot_slot,
        plot_loading_slot,
        figure_notes_slot,
        subtabs_slot,
    )


@dataclass(frozen=True)
class _ModesFacts:
    """What the rail's Modes section reads about the reading on screen."""

    #: The view is a replay, and the Playback switch asks for one.
    animate: bool
    animate_requested: bool
    #: A's and B's timed gaze samples, when their raw gaze replays.
    timed: tuple[pd.DataFrame | None, pd.DataFrame | None]
    #: A has raw gaze; B's gaze carries a clock.
    has_raw_gaze: bool
    b_has_clock: bool
    #: The Raw gaze layer is on.
    raw_gaze_shown: bool
    has_fixations: bool
    #: A's timed raw gaze can drive a replay.
    samples_play: bool
    compare_meta: dict[str, Any] | None
    #: Compare is switched on, and B has resolved to a reading.
    compare_requested: bool
    comparing: bool
    has_words: bool = False
    #: The *Fixation gap* places a fixation in one of the readings.
    uses_gap: bool = False
    #: See `_PlaybackFacts`.
    lacks_onsets: bool = False
    awaits_estimate: bool = False
    #: ``"screen"`` when the view shows one of the trial's screens, else ``"trial"``.
    where: str = "trial"


class _ModesRow(NamedTuple):
    """What the Modes section hands the figure: the playback speed and the
    slots the replay fills, and the Compare menu's *Reading labels* section,
    which the plot stage fills later."""

    playback_speed: Any
    anim_timing_slot: DeltaGenerator | None
    anim_frames_slot: DeltaGenerator | None
    compare_labels: ExpanderContainer


def _word_playback_reason(facts: _ModesFacts) -> str:
    """Explain why there is no word to highlight without clearing the choice."""
    ss = st.session_state
    if not facts.has_words:
        return "This reading has no word boxes."
    if not facts.has_fixations and not (
        facts.compare_meta and not facts.compare_meta["fixations"].empty
    ):
        return "This replay has no fixations."
    if ss.get("global_redact_text"):
        return "Text is redacted."
    if not ss.get("global_show_stimulus", True) or not ss.get("global_show_text", True):
        return "Turn on the stimulus and word labels."
    return ""


def _render_modes_section(modes: DeltaGenerator, facts: _ModesFacts) -> _ModesRow:
    """The rail's Modes section: Compare above Playback and its settings menu.
    Compare's slot is reserved first, and filled after Playback is drawn."""
    compare_host = modes.container(key="rail_compare")
    anim_gate = (
        ""
        if facts.animate
        else f"{ICONS['warning']} Playback needs a start time for every fixation. Turn on **Estimate missing** below."
        if facts.awaits_estimate
        else f"{ICONS['warning']} Playback needs fixations or a visible raw gaze layer with recorded timestamps."
        if facts.animate_requested
        else f"{ICONS['warning']} Turn on **Playback** to change these settings."
    )
    animation_row = ui_mode.advanced_only(modes, "rail_animation").container(
        horizontal=True,
        wrap=False,
        vertical_alignment="center",
        gap=None,
        key="split_mode_animation",
    )
    edit_model(
        animation_row.container(key=SINGLE_ANIMATE, width="content").toggle,
        f"{ICONS['animate']} Playback",
        key=SINGLE_ANIMATE,
        wrap=True,
        on_change=on_animation_change,
        help="Switch between the replay and the current static view.",
    )
    animation_settings = animation_row.popover(
        "Playback settings",
        width="content",
        key="plot_menu_animation",
        on_change=plot_popover_on_change(),
        help="Playback settings. Adjust speed, autoplay and frame timing.",
    )
    playback_speed, anim_timing_slot, anim_frames_slot = _render_playback_settings(
        animation_settings,
        _PlaybackFacts(
            animate=facts.animate,
            gate=anim_gate,
            timed=facts.timed,
            has_gaze_clock=facts.has_raw_gaze or facts.b_has_clock,
            raw_gaze_shown=facts.raw_gaze_shown,
            word_reason=_word_playback_reason(facts),
            uses_gap=facts.uses_gap,
            lacks_onsets=facts.lacks_onsets,
            awaits_estimate=facts.awaits_estimate,
            marks_reason=_replay_marks_reason(
                trial_has_fixations=facts.has_fixations,
                compare_meta=facts.compare_meta,
            ),
        ),
    )
    compare_labels = _render_compare_mode(compare_host, facts)
    return _ModesRow(playback_speed, anim_timing_slot, anim_frames_slot, compare_labels)


def render_scanpath_view_without_data(
    *,
    data_source_renderer: Callable[[DeltaGenerator], None],
    figure_renderer: Callable[[DeltaGenerator], None],
) -> None:
    """The Scanpath view while no dataset is open: the page as it is with one
    — the picker row, the Plot controls rail and, while Playback is on, the
    transport bar — with ``figure_renderer`` drawn where the figure stands.

    Nothing here reads a dataset. The rail is drawn from the canonical empty
    tables, so its presets and palette work and carry over to the first
    dataset opened; the trial picker, the screen navigator, their steps, the
    sort and filters, and the transport bar are drawn disabled; the subtab bar
    is the mode's own, each subtab saying what it needs. What shows a reading
    is left out: the trial's chips. The figure's text defaults are the
    caller's to seed (`app` pins them).

    What the rail seeds here from the empty tables (a hover list with no
    measures in it, say) is recorded, so the first run with a dataset seeds
    it afresh from the dataset (`forget_empty_view_defaults`).
    """
    before = set(st.session_state.keys())
    try:
        _render_scanpath_view_without_data(data_source_renderer, figure_renderer)
    finally:
        seeded = st.session_state.setdefault(EMPTY_VIEW_SEEDED_KEY, {})
        # Plot settings only, the keys a session saves and a link carries;
        # the design preset follows them (`retake_design_baseline`).
        for key in (set(st.session_state.keys()) - before) & PLOT_CONFIG_STATE_KEYS:
            seeded.setdefault(key, deepcopy(st.session_state[key]))


def forget_empty_view_defaults() -> None:
    """On a run with a dataset, drop what the empty view seeded and nobody has
    changed since, so the rail seeds it from this dataset as a fresh session
    would. A value changed while the view was empty (a palette picked) is a
    choice, and stays."""
    seeded = st.session_state.pop(EMPTY_VIEW_SEEDED_KEY, None)
    if not seeded:
        return
    for key, value in seeded.items():
        if key in st.session_state and _same_value(st.session_state[key], value):
            del st.session_state[key]
    retake_design_baseline()


def _same_value(left: object, right: object) -> bool:
    """Equal, reading a tuple as the list the saved session gives it back as."""

    def plain(value: object) -> object:
        if isinstance(value, tuple | list):
            return [plain(item) for item in value]
        return value

    try:
        return bool(plain(left) == plain(right))
    except (TypeError, ValueError):
        return False


def _render_scanpath_view_without_data(
    data_source_renderer: Callable[[DeltaGenerator], None],
    figure_renderer: Callable[[DeltaGenerator], None],
) -> None:
    fixations, words = empty_fixations_frame(), empty_words_frame()
    # Seeded before any control draws, as the run with a dataset seeds them
    # before its view: a Playback slider drawn unseeded would write its
    # minimum into the setting.
    viz_settings_from_state(fixations, words=words)
    with st.container(key="scanpath_workspace"):
        plot_col, rail_col = st.columns([4, 1], gap="large")
    with rail_col:
        rail = st.container(key="scanpath_rail")
    with plot_col:
        with st.container(key="tour_grp_trial_picker"):
            render_empty_trial_row(
                "single",
                leading_renderer=data_source_renderer,
                filter_renderer=_render_idle_trial_filters,
                screen_renderer=_render_idle_screen_navigator,
            )
        if st.session_state.setdefault(SINGLE_ANIMATE, False):
            _render_idle_transport(st.container(key="no_dataset_transport"))
        _render_idle_figure_tools(_figure_tools(plot_col))
        figure_renderer(
            st.container(
                key="no_dataset_figure",
                border=True,
                vertical_alignment="center",
                horizontal_alignment="center",
            )
        )
        _render_idle_subtabs(st.container(key="tour_grp_subtabs"))
    rail_slots: dict[str, Any] = {}
    with rail:
        with st.container(key="plot_controls_header"):
            st.markdown(f"## {ICONS['plot_controls']} Plot controls")
        view_host = rail.container(key="rail_view_controls")
        modes = rail_section(
            rail.container(key="tour_grp_view_modes"),
            "modes",
            "Modes",
            modes_summary(),
        )
        with modes:
            _render_modes_section(
                modes,
                _ModesFacts(
                    animate=False,
                    animate_requested=bool(st.session_state.get(SINGLE_ANIMATE)),
                    timed=(None, None),
                    has_raw_gaze=False,
                    b_has_clock=False,
                    raw_gaze_shown=bool(st.session_state.get("global_show_raw_gaze")),
                    has_fixations=False,
                    samples_play=False,
                    compare_meta=None,
                    compare_requested=bool(
                        st.session_state.setdefault(SINGLE_COMPARE_TOGGLE, False)
                    ),
                    comparing=False,
                ),
            )
        render_plot_controls(
            fixations,
            host=rail,
            view_host=view_host,
            slots=rail_slots,
            has_fixations=False,
            has_words=False,
            words=words,
            mode=Mode.from_flags(animate=False, compare=False),
        )
    rail_slots["view_tiles"](comparing=False)


def _render_idle_screen_navigator(host: DeltaGenerator) -> None:
    """The trial row's screen cell with no dataset open: the Screen dropdown
    and its ◀ ▶, disabled, in the cell and containers `_render_screen_navigator`
    draws, so the row keeps the layout of a trial with screens. Its keys are
    its own: nothing here writes the screen a link reads (``single_screen_id``)."""
    cell = host.container(key="no_dataset_screen_picker").container(
        key="single_no_dataset_screen_cell",
        horizontal=True,
        vertical_alignment="bottom",
        gap="small",
    )
    cell.container(key="single_no_dataset_screen_id").selectbox(
        f"**{_screen_label('single')}**",
        [],
        index=None,
        placeholder="–",
        key="single_no_dataset_screen",
        disabled=True,
        help="Open a dataset to pick a screen of a trial with several.",
    )
    trail = cell.container(
        key="railbtn_single_no_dataset_screen_trail", width="content"
    )
    for glyph, name, step in (
        ("◀", "Previous screen", "previous"),
        ("▶", "Next screen", "next"),
    ):
        trail.button(
            f"{glyph} {spoken(name)}",
            wrap=True,
            key=f"single_no_dataset_screen_{step}",
            disabled=True,
        )


def _render_idle_trial_filters(host: DeltaGenerator) -> None:
    """The trial row's filter cell with no dataset open: the 🔎 filters, the
    ✏️ trial summary menu and Essentials' ＋ More, each where
    `_render_trial_filters` draws it, disabled and under a key of its own."""
    ui_mode.advanced_only(host, "trial_filters").popover(
        "Filter the trial list",
        icon=_FILTER_ICON,
        width="content",
        help="Open a dataset to filter its trials.",
        disabled=True,
        key="iconpop_no_dataset_filter_trials",
    )
    ui_mode.advanced_only(host, "chip_fields").popover(
        "Trial summary above the plot",
        icon=ICONS["edit"],
        width="content",
        wrap=True,
        help="Open a dataset to choose the trial summary’s fields.",
        disabled=True,
        key="iconpop_no_dataset_chip_fields",
    )
    ui_mode.simple_only(host, "picker_more").popover(
        "More",
        icon=ICONS["add"],
        width="content",
        help="Open a dataset to see what Full adds to the trial list.",
        disabled=True,
        key="iconpop_more_no_dataset_picker",
    )


def _render_idle_figure_tools(host: DeltaGenerator) -> None:
    """The data panel's button over the figure's corner with no dataset
    open, disabled and under a key of its own."""
    host.button(
        spoken("Show the data panel"),
        icon=ICONS["data_panel_open"],
        key="no_dataset_data_panel_toggle",
        help="Open a dataset to see a trial’s fixations and areas of interest "
        "beside the plot.",
        disabled=True,
    )


#: What each subtab says while no dataset is open, by its label. Essentials'
#: ＋ More needs no reading and draws its list.
_IDLE_SUBTAB_NOTES = {
    SUBTAB_ANNOTATIONS: "Open a dataset to annotate its trials.",
    SUBTAB_STIMULUS: "Open a dataset to see a trial’s text and context.",
    SUBTAB_COMPARISONS: "Open a dataset to compare a trial with others.",
    SUBTAB_LINE_ASSIGNMENT: "Open a dataset to compare its line assignments.",
    SUBTAB_EXPORT: "Open a dataset to export.",
    SUBTAB_SHARE: "Open a dataset to share.",
}


def _render_idle_subtabs(host: DeltaGenerator) -> None:
    """The subtab bar under the figure with no dataset open: the mode's
    subtabs, each saying it needs a dataset; Export still opens the saved
    figures. Its own key, so the subtab open here is not the one the view with
    a dataset opens on (``single_subtab``)."""
    labels = subtab_labels_for(
        simple=ui_mode.is_simple(), line_assignment=drift_correction_enabled()
    )
    tabs = host.tabs(labels, key="single_no_dataset_subtab", on_change="rerun")
    for label, tab in zip(labels, tabs, strict=True):
        if not tab.open:
            continue
        if label == SUBTAB_MORE:
            ui_mode.render_more_list(tab, "subtabs", idle=True)
            continue
        tab.caption(_IDLE_SUBTAB_NOTES[label])
        if label == SUBTAB_EXPORT:
            with tab:
                publication_ui.render_saved()


def _render_idle_transport(host: DeltaGenerator) -> None:
    """The replay's transport bar with nothing to play: Play, Pause and
    Restart disabled, and an empty time line."""
    row = host.container(horizontal=True, vertical_alignment="center", gap="small")
    for label, name in (
        ("▶ Play", "play"),
        ("⏸ Pause", "pause"),
        ("⟲ Restart", "restart"),
    ):
        row.button(label, key=f"no_dataset_{name}", disabled=True, type="secondary")
    row.progress(0)
    row.caption("Trial time – s", width="content")


@dataclass(frozen=True, eq=False)
class _ViewFrames:
    """The Scanpath view's tables: those A's trial filters leave, and the whole
    dataset's (the filtered ones when the view is handed none), which B's
    *This dataset* pool and the Export subtab's whole-dataset scope read."""

    words: pd.DataFrame
    fixations: pd.DataFrame
    combos: pd.DataFrame
    raw_gaze: pd.DataFrame | None
    words_all: pd.DataFrame
    fixations_all: pd.DataFrame
    combos_all: pd.DataFrame
    raw_gaze_all: pd.DataFrame | None


@dataclass(frozen=True, eq=False)
class _CompareRow:
    """Where Compare's rows draw, and what they read about A's reading."""

    layout: _PlotLayout
    #: The trial row's screen cells (B's under ``"b"``), and whether the
    #: dataset has screens at all.
    screen_cells: dict[str, Any]
    has_screens: bool
    #: A's participant, trial and text.
    selected: tuple[str, str, str | None]
    dataset_canvas: tuple[int, int]
    elapsed_axis: bool


class _CompareSelection(NamedTuple):
    """Scanpath B as its row resolves it, then C's and D's readings."""

    participant: str | None
    trial: str | None
    data_source: SecondaryDataset | None
    #: B's own filtered pool (its dataset's, for *This dataset* too), else
    #: the frames A draws from.
    words_pool: pd.DataFrame
    fixations_pool: pd.DataFrame
    screen: str | None
    screen_canvas: tuple[int, int] | None
    screen_error: str
    extra_metas: list[dict[str, Any]]


def _resolve_compare_selection(
    frames: _ViewFrames, row: _CompareRow, *, active: bool
) -> _CompareSelection:
    """Compare's rows: B's reading, pool and screen, then C and D. ``active``:
    Compare is on and A has something to compare."""
    if not active:
        # Compare off loads no second dataset — stop the one an
        # earlier run left loading for B — and keeps no copy of B's pool.
        _abandon_compare_task()
        for prefix in (
            _COMPARE_FILTER_PREFIX,
            *map(compare_extra_filter_prefix, COMPARE_EXTRA_SLOTS),
        ):
            _forget_compare_narrowing(prefix)
        return _CompareSelection(
            None, None, None, frames.words, frames.fixations, None, None, "", []
        )
    b = _select_reading_b(frames, row)
    participant, trial = b.participant, b.trial
    if participant is None or trial is None:
        return b
    with row.layout.compare_slot:
        extra_metas = _select_compare_extras(
            frames, row, (participant, trial), b.data_source
        )
    return b._replace(extra_metas=extra_metas)


def _select_reading_b(frames: _ViewFrames, row: _CompareRow) -> _CompareSelection:
    """B's row: its dataset and reading, and its own screen navigator."""
    selected_participant, selected_trial, selected_text = row.selected
    with row.layout.compare_slot:
        compare_participant, compare_trial, data_source, compare_pool = (
            _render_compare_selector(
                frames.combos,
                selected_participant,
                selected_trial,
                selected_text,
                # Lets the selector order candidates by the main
                # picker's own sort keys (fixation count, reading time, …).
                fixations_filtered=frames.fixations,
                words_filtered=frames.words,
                combos_all=frames.combos_all,
                words_all=frames.words_all,
                fixations_all=frames.fixations_all,
                loading_slot=row.layout.plot_loading_slot,
                screen_cells=row.screen_cells,
                screen_track=row.has_screens,
                raw_gaze_all=frames.raw_gaze_all,
            )
        )
    # B's own screen navigator, at the end of B's own row — built from
    # B's own trial (not A's), so B can pick any of its own screens
    # independently of whichever one A has selected.
    # `compare_words_pool`/`compare_fixations_pool` (which
    # `_build_compare_meta` reads too) are B's own filtered pool
    # (`compare_pool`, for "This dataset" too), else the frames A draws
    # from when the selector returns no pool.
    compare_words_pool = (
        compare_pool.words if compare_pool is not None else frames.words
    )
    compare_fixations_pool = (
        compare_pool.fixations if compare_pool is not None else frames.fixations
    )
    compare_screen_error = ""
    if compare_participant is not None and compare_trial is not None:
        compare_parent_words = extract_trial(
            compare_words_pool, compare_participant, compare_trial
        )
        compare_parent_fixations = extract_trial(
            compare_fixations_pool, compare_participant, compare_trial
        )
        compare_samples = (
            data_source.raw_gaze
            if data_source is not None
            else frames.raw_gaze_all
            if frames.raw_gaze_all is not None
            else frames.raw_gaze
        )
        compare_screens, compare_screen_error = screen_catalog_status(
            compare_parent_words,
            compare_parent_fixations,
            extract_trial(compare_samples, compare_participant, compare_trial)
            if compare_samples is not None and SCREEN_ID in compare_samples
            else None,
        )
        if compare_screen_error:
            row.layout.plot_notes_slot.warning(compare_screen_error)
            compare_participant = compare_trial = None
    else:
        compare_screens = pd.DataFrame()
    selected_compare_screen = _render_screen_navigator(
        compare_screens, key_prefix="single_compare", host=row.screen_cells.get("b")
    )
    compare_screen_canvas = None
    if selected_compare_screen is not None:
        compare_screen_canvas = screen_canvas_size(
            screen_rows(compare_screens, selected_compare_screen)
        )
    return _CompareSelection(
        compare_participant,
        compare_trial,
        data_source,
        compare_words_pool,
        compare_fixations_pool,
        selected_compare_screen,
        compare_screen_canvas,
        compare_screen_error,
        [],
    )


def _select_compare_extras(
    frames: _ViewFrames,
    row: _CompareRow,
    reading_b: tuple[str, str],
    data_source: SecondaryDataset | None,
) -> list[dict[str, Any]]:
    """C's and D's rows, under B's, and **Add scanpath**. ``reading_b``: B's
    participant and trial; ``data_source``: B's dataset, unless it is A's."""
    selected_participant, selected_trial, _ = row.selected
    return _render_compare_extras(
        _ExtraContext(
            this_dataset=partial(
                _this_dataset_pool,
                frames.words_all,
                frames.fixations_all,
                frames.combos_all,
                frames.raw_gaze_all
                if frames.raw_gaze_all is not None
                else frames.raw_gaze,
            ),
            # B's dataset, already loaded, for a slot naming it.
            loaded={data_source.name: data_source} if data_source is not None else {},
            selected=row.selected,
            taken=((selected_participant, selected_trial), reading_b),
            dataset_canvas=row.dataset_canvas,
            elapsed_axis=row.elapsed_axis,
            screen_track=row.has_screens,
        )
    )


def _compare_setups_all(
    compare_meta: dict[str, Any] | None,
    extra_metas: list[dict[str, Any]],
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    canvas: tuple[int, int],
) -> tuple[bool, str]:
    """`_compare_setups` for B, then for C and D, which must share A's screen too.

    The first of C and D that can't be overlaid names itself in the note.
    """
    comparable, note = _compare_setups(compare_meta, words, fixations, *canvas)
    for extra_meta in extra_metas if compare_meta is not None else ():
        # C and D share A's screen as B does, or none of them is overlaid.
        extra_comparable, extra_note = _compare_setups(
            extra_meta, words, fixations, *canvas
        )
        if comparable and not extra_comparable:
            return False, f"Scanpath {extra_meta['letter']}: {extra_note}"
        if comparable and extra_note and extra_note not in note:
            note = f"{note} {extra_note}".strip()
    return comparable, note


class _ReadingBWindow(NamedTuple):
    """B's fixations, before and after its fixation window, and what B can show."""

    compare_fix: pd.DataFrame
    fig_compare_fix: pd.DataFrame
    timed_b: pd.DataFrame | None
    b_has_clock: bool
    can_filter_b: bool
    full_b: tuple[int, int] | None
    window_b: Any


def _own_window(fixations: pd.DataFrame) -> pd.DataFrame:
    """A's fixations within its fixation window, before the rail draws it."""
    full = prepare_fix_range(fixations)
    window = st.session_state.get("single_fix_range")
    if window is None or tuple(window) == full:
        return fixations
    return _slice_fix_range(fixations, window)


def _samples_fill_window(trial: _TrialFacts, fixations: pd.DataFrame) -> bool:
    """Whether A's samples still play once cut to its window's ``fixations``:
    fixations without start times say nothing about which samples to keep."""
    if not trial.samples_play or len(fixations) == len(trial.reading.fixations):
        return trial.samples_play
    cut = _windowed_gaze(trial.timed_a, trial.reading.raw_gaze, fixations, "a")
    return cut is not None


def _window_reading_b(
    compare_meta: dict[str, Any] | None,
    extra_metas: list[dict[str, Any]],
    *,
    comparable: bool,
    animate: bool,
    raw_shown: bool,
) -> _ReadingBWindow:
    """Resolve B's fixation window (and C's and D's) before the rail draws it."""
    if compare_meta is None:
        empty = pd.DataFrame()
        return _ReadingBWindow(
            empty,
            empty,
            None,
            b_has_clock=False,
            can_filter_b=False,
            full_b=None,
            window_b=None,
        )
    compare_raw = compare_meta["raw_gaze"]
    timed_b = _timed_trial_samples(compare_raw, "b") if animate and raw_shown else None
    b_has_clock = not compare_raw.empty and "timestamp_ms" in compare_raw
    compare_fix = compare_meta["fixations"]
    can_filter_b = not animate or (
        comparable and (not compare_fix.empty or b_has_clock)
    )
    fig_compare_fix = compare_fix
    full_b = prepare_fix_range(
        compare_fix,
        window_key="single_compare_fix_range",
        trial_state_key="_compare_fix_range_trial",
        all_trials_key=None,
    )
    window_b = st.session_state.get("single_compare_fix_range")
    if window_b is not None and tuple(window_b) != full_b:
        fig_compare_fix = _slice_fix_range(compare_fix, window_b)
        if animate:
            timed_b = _windowed_gaze(timed_b, compare_raw, fig_compare_fix, "b")
    for extra_meta in extra_metas:
        _window_extra(extra_meta)
    return _ReadingBWindow(
        compare_fix,
        fig_compare_fix,
        timed_b,
        b_has_clock,
        can_filter_b,
        full_b,
        window_b,
    )


class _ReadingA(NamedTuple):
    """Scanpath A's trial, cut to the screen its navigator picks."""

    #: The whole trial's words, every screen's, for the Stimulus subtab.
    parent_words: pd.DataFrame
    words: pd.DataFrame
    fixations: pd.DataFrame
    raw_gaze: pd.DataFrame
    screen: str | None
    #: The screen's own canvas when it has one, else the dataset's.
    canvas: tuple[int, int]
    elapsed_axis: bool


def _cut_to_screen(
    parents: tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame],
    screen: str,
    notes_slot: DeltaGenerator,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, tuple[int, int] | None]:
    """A's rows on one screen, and that screen's canvas when it declares one."""
    parent_words, parent_fixations, parent_raw_gaze = parents
    words = screen_rows(parent_words, screen)
    fixations = screen_rows(parent_fixations, screen)
    raw_gaze = screen_rows(parent_raw_gaze, screen)
    # Named like the reading's slice, so its samples are not hashed per rerun.
    assign_derived(raw_gaze, "screen_rows", parent_raw_gaze, str(screen))
    for label, parent in (
        ("Words", parent_words),
        ("Fixations", parent_fixations),
        ("Raw gaze", parent_raw_gaze),
    ):
        if not parent.empty and SCREEN_ID not in parent:
            notes_slot.warning(
                f"{label} has no Screen ID. Its rows cannot be placed on this screen."
            )
    st.session_state["_share_selection"]["screen_id"] = screen
    canvas = (
        screen_canvas_size(words)
        or screen_canvas_size(fixations)
        or screen_canvas_size(raw_gaze)
    )
    return words, fixations, raw_gaze, canvas


def _resolve_reading_a(
    frames: _ViewFrames,
    reading: tuple[str, str],
    slots: tuple[Any, Any],
    canvas: tuple[int, int],
) -> _ReadingA | None:
    """A's trial rows and screen, or None once a screen error is shown.

    ``slots`` are the plot's notes slot and the trial row's screen cell.
    """
    participant, trial = reading
    notes_slot, screen_slot = slots
    parent_words = extract_trial(frames.words, participant, trial)
    parent_fixations = with_onset_provenance(
        extract_trial(frames.fixations, participant, trial)
    )
    elapsed_axis = chart_axes.ELAPSED in (
        st.session_state.get("global_x_field"),
        st.session_state.get("global_y_field"),
    )
    if elapsed_axis or SCREEN_ID in parent_fixations:
        parent_fixations = chart_axes.with_origin(parent_fixations)
    parent_raw_gaze = pd.DataFrame()
    if frames.raw_gaze is not None and not frames.raw_gaze.empty:
        parent_raw_gaze = extract_trial(frames.raw_gaze, participant, trial)
    parent_words, parent_fixations = with_annotated_rows(
        parent_words, parent_fixations, (participant, trial)
    )
    screens, screen_error = screen_catalog_status(
        parent_words, parent_fixations, parent_raw_gaze
    )
    if screen_error:
        notes_slot.warning(screen_error)
        return None
    selected_screen = _render_screen_navigator(screens, host=screen_slot)
    from .annotations_ui import render_disputed_note

    render_disputed_note(notes_slot, participant, trial, selected_screen)
    if selected_screen is None:
        return _ReadingA(
            parent_words,
            parent_words,
            parent_fixations,
            parent_raw_gaze,
            None,
            canvas,
            elapsed_axis,
        )
    words, fixations, raw_gaze, screen_canvas = _cut_to_screen(
        (parent_words, parent_fixations, parent_raw_gaze), selected_screen, notes_slot
    )
    return _ReadingA(
        parent_words,
        words,
        fixations,
        raw_gaze,
        selected_screen,
        canvas if screen_canvas is None else screen_canvas,
        elapsed_axis,
    )


def _publish_share_compared(
    share_selection: dict[str, Any],
    compare_meta: dict[str, Any] | None,
    extra_metas: list[dict[str, Any]],
    screen_b: str | None,
) -> None:
    """Name B, C and D in the Share link's selection, or drop them.

    Always by their *real* ids, never the namespaced ones: a link names
    readers as their own corpus does. ``source`` is None for a same-dataset
    comparison.
    """
    if compare_meta is not None:
        from ..dataio.dataset_identity import dataset_share_id

        source = cast("str | None", compare_meta.get("dataset"))
        source_id = dataset_share_id(st.session_state, source) if source else None
        share_selection["compare"] = {
            "participant_id": compare_meta["raw_participant"],
            "trial_id": compare_meta["trial"],
            "source": source,
            **(
                {"canvas_px": {"width": int(canvas[0]), "height": int(canvas[1])}}
                if source and (canvas := compare_meta.get("canvas"))
                else {}
            ),
            **(
                {"source_id": source_id, "source_name": _dataset_label(source)}
                if source and source_id
                else {}
            ),
            # B's own screen (`cmp_screen=`), from its own navigator.
            "screen_id": screen_b,
        }
    else:
        share_selection.pop("compare", None)
    if compare_meta is not None and extra_metas:
        # C and D, as B: their real ids, dataset and screen.
        share_selection[SHARED_EXTRAS] = [
            ComparedReading(
                participant=str(meta["raw_participant"]),
                trial=str(meta["trial"]),
                screen=meta.get("screen_id") or None,
                dataset=meta.get("dataset") or None,
                # Another dataset's screen, which the file states as B's.
                canvas=(int(canvas[0]), int(canvas[1]))
                if meta.get("dataset") and (canvas := meta.get("canvas")) is not None
                else None,
                # Its window's bounds, which the link and the file test a
                # chosen window against, as `compare_full_fix_range` is B's.
                full_window=(
                    (int(full[0]), int(full[1]))
                    if (full := meta.get("full_fix_range"))
                    else None
                ),
                # Whose ``cmp{slot}_*`` settings and window it draws with:
                # D keeps its own when C has no reading to draw.
                slot=_extra_index(meta),
            )
            for meta in extra_metas
        ]
    else:
        share_selection.pop(SHARED_EXTRAS, None)


class _SnippetCompareView(NamedTuple):
    """How the view draws B, for the snippet's `Comparison`."""

    screen_b: str | None
    layout: str
    stimulus: str
    chart_comparison: bool
    raw_gaze_b: pd.DataFrame
    #: Whether A's own dataset has raw gaze to load.
    primary_raw_gaze: bool
    data_source: SecondaryDataset | None


def _snippet_screen_provenance(setup: SetupSnapshot | None) -> Provenance:
    """A screen with no recorded or saved setup is estimated from the data."""
    return setup.screen_provenance if setup else Provenance.ESTIMATED


def _snippet_compare_target(
    compare_meta: dict[str, Any],
    extra_metas: list[dict[str, Any]],
    viz_settings: dict[str, Any],
    view: _SnippetCompareView,
) -> Comparison:
    """B, then C and D, as the reproduction snippet names them."""
    from scanpath_studio.ui.dataset_setup import active_setup_snapshot

    other_dataset = bool(compare_meta.get("dataset"))
    return Comparison(
        primary_screen_provenance=_snippet_screen_provenance(active_setup_snapshot()),
        b=ComparedReading(
            # The real ids, never the namespaced ones — a snippet names
            # readers the way their own corpus does, as
            # `_publish_share_compared` does.
            participant=str(compare_meta["raw_participant"]),
            trial=str(compare_meta["trial"]),
            # B's own screen, from its own navigator (`screen_b=`).
            screen=view.screen_b,
            dataset=_dataset_label(compare_meta["dataset"]) if other_dataset else None,
            # B's own screen size, which a second dataset's snippet states
            # (`setup_b=` / `--compare-canvas`).
            canvas=(
                tuple(compare_meta["setup"].canvas)
                if other_dataset and compare_meta.get("setup") is not None
                else None
            ),
            files=_second_dataset_files(compare_meta, view)
            if other_dataset
            else ReadingFiles(),
            # A B of A's dataset only its samples have is found in them.
            found_in_samples=bool(
                not other_dataset
                and compare_meta["words"].empty
                and compare_meta["fixations"].empty
                and not compare_meta["raw_gaze"].empty
            ),
        ),
        # C and D with their own screens, styles and windows, and, from
        # another dataset, its screen and how a recipe loads it, as B's.
        extras=tuple(
            ComparedReading(
                participant=str(meta["raw_participant"]),
                trial=str(meta["trial"]),
                screen=meta.get("screen_id") or None,
                dataset=_dataset_label(meta["dataset"])
                if meta.get("dataset")
                else None,
                canvas=tuple(meta["setup"].canvas)
                if meta.get("dataset") and meta.get("setup") is not None
                else None,
                window=meta.get("fix_window"),
                slot=_extra_index(meta),
                style=_extra_style(viz_settings.get("compare_styles_extra"), meta),
                files=_extra_dataset_files(meta)
                if meta.get("dataset")
                else ReadingFiles(),
            )
            for meta in extra_metas
        ),
        palette=str(st.session_state.get("global_palette") or DEFAULT_PALETTE)
        if extra_metas
        else None,
        layout=view.layout,
        # Only a screen overlay draws word boxes to choose between.
        compare_stimulus=view.stimulus
        if view.layout == "overlay" and not view.chart_comparison
        else "both",
        primary_raw_gaze=view.primary_raw_gaze,
    )


def _second_dataset_files(
    compare_meta: dict[str, Any], view: _SnippetCompareView
) -> ReadingFiles:
    """How the snippet loads a B of a second dataset: an uploaded B's column
    mapping and ``derive=`` rules, so the recipe reads B's files as the app
    did, and what its add did that the recipe cannot repeat. Its files have no
    path the app can name, so the snippet loads placeholders, samples
    included."""
    from scanpath_studio.ui.url_state import second_dataset_load

    return replace(
        second_dataset_load(compare_meta["dataset"]),
        screen_provenance=_snippet_screen_provenance(compare_meta.get("setup")),
        raw_gaze=() if not view.raw_gaze_b.empty else None,
        samples_only=bool(
            view.data_source is not None
            and view.data_source.fixations.empty
            and view.data_source.words.empty
        ),
    )


def _extra_dataset_files(meta: dict[str, Any]) -> ReadingFiles:
    """How the snippet loads a C or D of another dataset, as
    `_second_dataset_files` loads B: placeholders read with its mapping."""
    from scanpath_studio.ui.url_state import second_dataset_load

    raw_gaze = meta.get("raw_gaze")
    return replace(
        second_dataset_load(meta["dataset"], letter=meta["letter"]),
        screen_provenance=_snippet_screen_provenance(meta.get("setup")),
        raw_gaze=() if raw_gaze is not None and not raw_gaze.empty else None,
        samples_only=bool(meta.get("samples_only")),
    )


@dataclass(frozen=True, eq=False)
class _TabInputs:
    """What the Scanpath view is handed: its frames, the screen it draws on
    and the app's renderers."""

    frames: _ViewFrames
    #: The dataset's canvas, before a multipart screen's own replaces it — a
    #: same-dataset B on a screen with no canvas of its own is drawn on this.
    dataset_canvas: tuple[int, int]
    base_font_size: int
    font_family: str
    line_spacing: float
    scale_text_to_boxes: bool
    share_renderer: Callable[[bool], None] | None
    #: Renders the data-source picker into the picker row's first cell.
    data_source_renderer: Callable[[DeltaGenerator], None] | None
    canvas_renderer: Callable[[Any], None] | None
    render_position_actions: Callable[[], None]


class _Selection(NamedTuple):
    """The trial row's reading and the view's slots, reserved before the
    reading resolves."""

    #: A's participant, trial and text, as the trial picker resolves them.
    reading: tuple[str | None, str | None, str | None]
    rail: DeltaGenerator
    #: Rail containers filled after the rail itself (B's filters).
    rail_slots: dict[str, Any]
    #: The trial row's screen cells (B's under ``"b"``).
    screen_cells: dict[str, Any]
    has_screens: bool
    layout: _PlotLayout


def _render_selection(inputs: _TabInputs) -> _Selection:
    """The view's plot and rail columns, the trial row, the slots below it,
    and the dataset's health notice."""
    frames = inputs.frames
    data_source_renderer = inputs.data_source_renderer
    # --- Plot (left) + control rail (right) -----------------------------------
    # Columns FIRST so the rail starts at the very top, beside the selection —
    # built for the everything-beside-the-plot workflow. The selection menus +
    # chips + plot + per-trial subtabs live in the left column. The narrow rail's
    # column sticks and scrolls on its own (styles.py), as tall as the room
    # under the page's top band, so a long rail never pushes the subtabs away
    # from the figure.
    with st.container(key="scanpath_workspace"):
        plot_col, rail_col = st.columns([4, 1], gap="large")
    # Rail containers filled after the rail itself (B's filters).
    rail_slots: dict[str, Any] = {}
    with rail_col:
        # A sibling of the rail keeps focus when the controls disappear. The
        # native disclosure resizes the existing plot without a Streamlit rerun.
        with st.container(key="rail_disclosure"):
            st.html(
                '<details class="sps-browse"><summary>'
                '<i aria-hidden="true"></i><span>Hide<span> controls</span></span>'
                "<span>Show<span> controls</span></span>"
                "</summary></details>",
                width="content",
            )
        rail = st.container(key="scanpath_rail")

    with plot_col:
        # Everything is on the picker row below: the dataset, the trial, the
        # scrubber, ◀ ▶ ⇅ and a filter popover, which holds the Text /
        # Participant multiselects beside the condition/annotation filters, so
        # there is one place that narrows the pool.
        #
        # `tour_grp_data_source` and `tour_grp_narrow_by` are sibling spotlight
        # targets: the row's lead cell and the filter popover's body.
        def _render_dataset_cell(host: DeltaGenerator) -> None:
            # No wrapper container here: `app.render_data_source_picker` makes
            # its own `tour_grp_data_source`, and a second one is a duplicate key.
            if data_source_renderer is not None:
                data_source_renderer(host)

        # A dataset with screens gets the screen navigator at the trial row's
        # right end; the cell is reserved now and filled once the trial (and so
        # its screens) is resolved below.
        has_screens = any(
            frame is not None and SCREEN_ID in frame.columns
            for frame in (frames.words, frames.fixations, frames.raw_gaze)
        )
        screen_cells: dict[str, Any] = {}

        def _reserve_screen_cell(host: DeltaGenerator) -> None:
            screen_cells["a"] = host.container(key="tour_grp_screen_picker")

        # Trial picker (its own row of columns): selectbox + slider + ◀ ▶.
        with st.container(key="tour_grp_trial_picker"):
            reading = select_trial(
                frames.combos,
                key_prefix="single",
                leading_renderer=_render_dataset_cell,
                filter_renderer=lambda host: _render_trial_filters(
                    host,
                    frames.words_all,
                    frames.fixations_all,
                    frames.raw_gaze_all,
                    frames.combos,
                ),
                trailing_renderer=_reserve_screen_cell if has_screens else None,
                # The frames `combos` was built from, so the ⇅ sort
                # popover can offer computed keys (fixation count, reading
                # time) alongside the reader / text / condition columns.
                words=frames.words,
                fixations=frames.fixations,
            )
        # The picker's right-click menu: drawn every run, hidden.
        render_trial_menu(
            st.container(),
            picker_key("single"),
            reading[0],
            reading[1],
            # Only a dataset with texts has a Text filter to narrow by.
            text=reading[2]
            if text_field_and_frame(frames.words, frames.fixations)[0] is not None
            else None,
            steps=step_menus("single"),
        )
        # Drawn every run (empty when nothing filters), so turning a filter on
        # or off keeps the elements below at the same place in the tree and the
        # figure is not redrawn.
        render_filter_scope(
            st.container(key="trial_filter_scope"),
            frames.combos,
            frames.combos_all,
            frames.words_all,
            frames.fixations_all,
        )
        layout = _reserve_plot_layout(plot_col)

    # A dataset that fails its data checks badly (most fixations at 0 ms, most
    # positions missing) still draws a plausible figure; say so above it.
    render_data_health_notice(
        layout.plot_notes_slot,
        frames.words_all,
        frames.fixations_all,
        frames.raw_gaze_all,
        positions_drawn=figure_draws_positions(st.session_state),
    )
    return _Selection(reading, rail, rail_slots, screen_cells, has_screens, layout)


@dataclass(frozen=True, eq=False)
class _TrialFacts:
    """A's reading as the view draws it, and what the switches above it ask."""

    reading: _ReadingA
    has_raw_gaze: bool
    has_fixations: bool
    #: The Raw gaze layer is switched on.
    raw_shown: bool
    animate_requested: bool
    #: A's timed samples, when the replay plays its raw gaze.
    timed_a: pd.DataFrame | None
    #: A's timed raw gaze can drive a replay.
    samples_play: bool
    #: Stimulus-page background image (MultiplEYE): the trial's (screen's) own.
    image: tuple[str, tuple[int, int], tuple[float, float]] | None


def _trial_facts(
    reading_a: _ReadingA, on_reading_selected: Callable[[bool], None] | None
) -> _TrialFacts:
    """What the view reads off A's reading; tells ``on_reading_selected``
    whether the reading has something to draw."""
    trial_raw_gaze = reading_a.raw_gaze
    trial_has_raw_gaze = not trial_raw_gaze.empty
    trial_has_fixations = not reading_a.fixations.empty
    global_raw_toggle = bool(st.session_state.get("global_show_raw_gaze"))
    animate_requested = st.session_state.setdefault(SINGLE_ANIMATE, False)
    timed_a = (
        _timed_trial_samples(trial_raw_gaze, "a")
        if animate_requested and global_raw_toggle
        else None
    )
    samples_play = global_raw_toggle and timed_a is not None
    if on_reading_selected is not None:
        on_reading_selected(
            trial_has_fixations
            or (global_raw_toggle and "timestamp_ms" in trial_raw_gaze)
        )
    return _TrialFacts(
        reading_a,
        trial_has_raw_gaze,
        trial_has_fixations,
        global_raw_toggle,
        animate_requested,
        timed_a,
        samples_play,
        _reading_stimulus_image(reading_a.words, reading_a.fixations),
    )


@dataclass(frozen=True, eq=False)
class _CompareFacts:
    """Compare's readings as the view resolves them, and the view's mode."""

    #: The view is a replay: Playback is on and A has something to replay.
    animate: bool
    compare_requested: bool
    selection: _CompareSelection
    meta: dict[str, Any] | None
    #: Whether B (and C and D) can be overlaid on A's screen, and why not.
    comparable: bool
    setup_note: str
    window: _ReadingBWindow
    mode: Mode
    #: Why the view shows no replay until the reader allows estimated start
    #: times ("" when it needs none, or they are allowed).
    estimate_prompt: str = ""

    @property
    def comparing(self) -> bool:
        """B resolved to a reading."""
        return self.meta is not None


def _resolve_compare(
    inputs: _TabInputs,
    selection: _Selection,
    selected: tuple[str, str, str | None],
    trial: _TrialFacts,
) -> _CompareFacts:
    """B's row and reading, then C's and D's, their fixation windows, and the
    mode the view draws in."""
    frames = inputs.frames
    reading = trial.reading
    selected_participant, selected_trial, _ = selected
    # The editor and the figure use the same comparison. B's picker resolves
    # its own dataset, trial filters and screen, including when A and B are the
    # same reading or B's filters leave no trial. Its row was reserved above.
    animate = trial.animate_requested and (trial.has_fixations or trial.samples_play)
    compare_requested = st.session_state.setdefault(SINGLE_COMPARE_TOGGLE, False)
    b = _resolve_compare_selection(
        frames,
        _CompareRow(
            selection.layout,
            selection.screen_cells,
            selection.has_screens,
            selected,
            inputs.dataset_canvas,
            reading.elapsed_axis,
        ),
        active=bool(compare_requested and (trial.has_fixations or animate)),
    )

    compare_meta = _build_compare_meta(
        b.words_pool,
        b.fixations_pool,
        selected_participant,
        selected_trial,
        b.participant,
        compare_trial=b.trial,
        compare_screen=b.screen,
        source=b.data_source,
        # A's corpus, so a cross-dataset pair names both sides.
        primary_dataset=current_dataset_name(),
        # B's picker can select a reading outside A's filters.
        raw_gaze=frames.raw_gaze
        if frames.raw_gaze_all is None
        else frames.raw_gaze_all,
        dataset_canvas=inputs.dataset_canvas,
        screen_canvas=b.screen_canvas,
        elapsed_axis=reading.elapsed_axis,
    )
    comparable, setup_note = _compare_setups_all(
        compare_meta,
        b.extra_metas,
        reading.words,
        reading.fixations,
        reading.canvas,
    )
    window = _window_reading_b(
        compare_meta,
        b.extra_metas,
        comparable=comparable,
        animate=animate,
        raw_shown=trial.raw_shown,
    )
    replays_b = window.can_filter_b and (
        not window.fig_compare_fix.empty
        or (trial.raw_shown and window.timed_b is not None)
    )
    samples_play = trial.samples_play or (
        trial.raw_shown and replays_b and window.timed_b is not None
    )
    # With nothing else to play, the rail turns the fixations on. A spotlight
    # alone reads those of the readings whose samples don't play.
    events_play = replay_draws_events() or not samples_play
    own_fixations = _own_window(reading.fixations)
    timed_by_fixations = [
        frame
        for frame, sampled in [
            (own_fixations, _samples_fill_window(trial, own_fixations)),
            *(
                [
                    (
                        window.fig_compare_fix,
                        trial.raw_shown and window.timed_b is not None,
                    ),
                    *((m["fixations"], False) for m in b.extra_metas),
                ]
                if replays_b
                else []
            ),
        ]
        if events_play or (spotlight_on() and not sampled)
    ]
    estimate_prompt = (
        _estimate_prompt(timed_by_fixations)
        if animate and not st.session_state.get("global_estimate_onsets")
        else ""
    )
    if estimate_prompt:
        # The still figure stands in, and compares what the still view would.
        animate = False
        window = window._replace(
            timed_b=None, can_filter_b=window.can_filter_b or compare_meta is not None
        )
    mode = Mode.from_flags(
        animate=bool(animate),
        compare=replays_b if animate else window.can_filter_b,
    )
    return _CompareFacts(
        animate,
        compare_requested,
        b,
        compare_meta,
        comparable,
        setup_note,
        window,
        mode,
        estimate_prompt,
    )


@dataclass(frozen=True, eq=False)
class _ViewContext:
    """The Scanpath view's resolved readings, which every section after the
    trial row reads."""

    inputs: _TabInputs
    selection: _Selection
    #: A's participant, trial and text.
    selected: tuple[str, str, str | None]
    trial: _TrialFacts
    compare: _CompareFacts


class _RailResult(NamedTuple):
    """What the rail hands the figure: the Modes section's speed and slots,
    the visualization settings, A's ``combos`` row and the reset footer."""

    modes: _ModesRow
    viz_settings: dict[str, Any]
    combo_row: Callable[[], dict[str, Any] | None]
    footer: DeltaGenerator


def _combo_row_thunk(
    combos: pd.DataFrame, participant: str, trial: str
) -> Callable[[], dict[str, Any] | None]:
    """The selected trial's ``combos`` row, looked up on the first call only."""
    memo: list[Any] = []

    def primary_combo_row() -> dict[str, Any] | None:
        if not memo:
            memo.append(_combo_row(combos, participant, trial))
        return memo[0]

    return primary_combo_row


def _render_view_rail(ctx: _ViewContext) -> _RailResult:
    """The rail: the Plot controls heading, Modes, the visualization controls,
    and the slot for Undo, Redo and Reset at its foot."""
    rail = ctx.selection.rail
    frames = ctx.inputs.frames
    trial, cmp = ctx.trial, ctx.compare
    reading = trial.reading
    trial_words, trial_fixations, trial_raw_gaze = (
        reading.words,
        reading.fixations,
        reading.raw_gaze,
    )
    selected_participant, selected_trial, _ = ctx.selected
    compare_meta = cmp.meta
    can_filter_b = cmp.window.can_filter_b
    timed_b = cmp.window.timed_b
    # Render the rail (plot controls) before the figure so it sees the
    # resolved Animate / Compare / viz settings; its right-side position is fixed
    # by the column split regardless of render order.
    with rail:
        # Modes, presets, palette and layers are one control system, under one
        # heading. The scoped reset sits at the foot of the rail (see the end of
        # this block), not beside the heading: the rail is ~150px wide inside,
        # which is not enough for a heading and a trigger side by side at any
        # ordinary window size.
        with st.container(key="plot_controls_header"):
            st.markdown(f"## {ICONS['plot_controls']} Plot controls")
        # Reserve the first block before resolving the detailed controls. Its
        # tiles need the defaults seeded by render_plot_controls further below.
        view_host = rail.container(key="rail_view_controls")
        modes = rail_section(
            rail.container(key="tour_grp_view_modes"),
            "modes",
            "Modes",
            modes_summary(),
        )
        with modes:
            modes_row = _render_modes_section(
                modes,
                _ModesFacts(
                    animate=cmp.animate,
                    animate_requested=trial.animate_requested,
                    timed=(trial.timed_a, timed_b),
                    has_raw_gaze=trial.has_raw_gaze,
                    b_has_clock=cmp.window.b_has_clock,
                    raw_gaze_shown=trial.raw_shown,
                    has_fixations=trial.has_fixations,
                    has_words=chart_axes.has_word_boxes(
                        compare_meta["words"]
                        if cmp.mode is Mode.CO_REPLAY
                        and compare_meta is not None
                        and st.session_state.get(SINGLE_COMPARE_STIMULUS) == "B"
                        else trial_words
                    ),
                    samples_play=trial.samples_play,
                    uses_gap=any(
                        _replay_uses_gap(f)
                        for f in _replayed_fixations(
                            cmp, reading.fixations, cmp.window.fig_compare_fix
                        )
                    ),
                    lacks_onsets=any(
                        timestamps_synthesized(f)
                        for f in _replayed_fixations(
                            cmp, reading.fixations, cmp.window.fig_compare_fix
                        )
                    )
                    or bool(cmp.estimate_prompt),
                    awaits_estimate=bool(cmp.estimate_prompt),
                    compare_meta=compare_meta,
                    compare_requested=cmp.compare_requested,
                    comparing=cmp.comparing,
                    where="screen" if reading.screen is not None else "trial",
                ),
            )
        # The selected trial's `combos` row, masked at most **once**
        # per rerun and only if something asks — the rail's title / caption
        # fields, the snippet publish, the static branch's
        # `_apply_title_caption` and two inside `_render_comparison_figure`.
        # Its only consumer is the title/caption pattern, unset by default,
        # whose renderers early-return before reading the row, so the thunk
        # keeps the default path free of the scan (~3.9 ms on a 60k-row
        # `combos`, on every widget toggle).
        primary_combo_row = _combo_row_thunk(
            frames.combos, selected_participant, selected_trial
        )

        # The visualization controls render into this rail (host=rail) so they
        # sit beside the plot they drive.
        viz_settings = render_plot_controls(
            frames.fixations,
            host=rail,
            view_host=view_host,
            # B's fixation window is rendered into its tab after the rail.
            slots=ctx.selection.rail_slots,
            has_raw_gaze=trial.has_raw_gaze
            or (
                can_filter_b
                and compare_meta is not None
                and not compare_meta["raw_gaze"].empty
            ),
            compare_meta=compare_meta if can_filter_b else None,
            has_stimulus_image=trial.image is not None,
            has_fixations=trial.has_fixations,
            timed_gaze_available=(
                trial.timed_a is not None or (can_filter_b and timed_b is not None)
                if trial.raw_shown
                else (trial.has_raw_gaze and "timestamp_ms" in trial_raw_gaze)
                or (can_filter_b and cmp.window.b_has_clock)
            ),
            has_words=chart_axes.has_word_boxes(trial_words),
            on_screen=reading.screen is not None,
            words=frames.words,
            trial_words=trial_words,
            # The selected trial's fixations size the fixation-index window
            # slider (its max is this trial's fixation count).
            fix_range_fixations=trial_fixations,
            trial_samples=trial_raw_gaze,
            raw_gaze=frames.raw_gaze,
            # The canvas / text panel (monitor geometry, fonts, text colour,
            # background) renders inside the rail's group order. `app.main`
            # passes it in already bound to the frames + data source, since
            # those are app-side concerns.
            canvas_renderer=ctx.inputs.canvas_renderer,
            # The title / caption fields the figure renders with — its
            # fixations within the fixation window, as `{n_fixations}` counts.
            title_fields=lambda settings: _title_caption_fields(
                {
                    **settings,
                    "caption_raw_gaze": bool(settings.get("show_raw_gaze"))
                    and chart_axes.drawable_raw_samples(
                        (
                            settings.get("x_field") or "x",
                            settings.get("y_field") or "y",
                        ),
                        trial_raw_gaze,
                        trial_fixations,
                        trial_words,
                    ),
                },
                trial_words,
                _slice_fix_range(trial_fixations, settings.get("fixation_index_range")),
                selected_participant,
                selected_trial,
                combo_row=primary_combo_row,
            ),
            # A trial without fixations draws its static view.
            mode=cmp.mode,
        )
        # Undo, Redo and Reset close the rail, below every control they
        # reach, rather than sharing the heading row. Last in creation order,
        # they land at the foot of the rail's own scroll area, in both modes.
        plot_footer = rail.container(key="plot_reset_footer")
    return _RailResult(modes_row, viz_settings, primary_combo_row, plot_footer)


def _render_hidden_settings_note(
    ctx: _ViewContext, viz_settings: dict[str, Any]
) -> None:
    """Say, in Essentials, which settings Full sets are shaping the figure."""
    frames = ctx.inputs.frames
    # Essentials hides the controls that Full sets, but they keep shaping the
    # figure; say which are in play. Under the figure, since a preset or a
    # sort brings it and takes it away, and that must not move the figure.
    # The container is drawn on every run, in both modes and empty when there
    # is nothing to say, so the notes after it never change position.
    ui_mode.render_hidden_settings_note(
        ctx.selection.layout.figure_notes_slot.container(),
        ui_mode.hidden_settings_reasons(
            narrowed=len(frames.combos) < len(frames.combos_all),
            sorted_=trial_sort_is_set("single"),
            comparing=ctx.compare.comparing,
            custom_view=st.session_state.get("_custom_plot_in_use", False),
            axes=(viz_settings.get("x_field", "x"), viz_settings.get("y_field", "y"))
            if not ctx.compare.animate
            else ("x", "y"),
        )
        if ui_mode.is_simple()
        else [],
    )


class _FigureBase(NamedTuple):
    """The figure's requested layout, its axes and its settings, as the rail
    leaves them."""

    requested_layout: str
    fields: tuple[str, str]
    effective_show_raw_gaze: bool
    figure_settings: dict[str, Any]
    figure_raw_gaze: pd.DataFrame | None
    x_field: str
    y_field: str


def _figure_base(ctx: _ViewContext, viz_settings: dict[str, Any]) -> _FigureBase:
    """The figure's settings from the rail's, with A's stimulus page and the
    text's true-to-scale sizing."""
    animate = ctx.compare.animate
    trial = ctx.trial
    reading = trial.reading
    # A co-animation always overlays the readings on one clock. The static
    # layout is resolved against both screens below.
    if animate:
        requested_layout = "overlay"
    else:
        requested_layout = {
            "Overlay": "overlay",
            "Side by side": "side_by_side",
            "Stacked": "stacked",
        }.get(st.session_state.get(SINGLE_COMPARE_LAYOUT), "overlay")
    fields = (viz_settings.get("x_field", "x"), viz_settings.get("y_field", "y"))
    if animate:
        fields = ("x", "y")
    effective_show_raw_gaze = trial.raw_shown and (
        trial.timed_a is not None
        if animate
        else chart_axes.raw_axes_available(fields, reading.raw_gaze, reading.words)
    )
    figure_settings = build_figure_settings(
        viz_settings, effective_show_raw_gaze=effective_show_raw_gaze
    )
    figure_raw_gaze = reading.raw_gaze if trial.has_raw_gaze else None
    figure_settings.update(
        stimulus_image_settings(viz_settings, reading.canvas, trial.image)
    )
    # Carried into both the live figure and the bulk export so exported plots are
    # sized identically to what's on screen (true-to-scale reading text).
    figure_settings["line_spacing"] = ctx.inputs.line_spacing
    figure_settings["scale_text_to_boxes"] = ctx.inputs.scale_text_to_boxes
    return _FigureBase(
        requested_layout,
        fields,
        effective_show_raw_gaze,
        figure_settings,
        figure_raw_gaze,
        viz_settings["x_field"],
        viz_settings["y_field"],
    )


class _ComparePlan(NamedTuple):
    """How the figure draws B: its samples, its figure id, the layout and the
    stimulus."""

    raw_gaze: pd.DataFrame
    shows_raw_gaze: bool
    #: B's *figure* id: the namespaced one the merged frames carry.
    figure_participant: Any
    cross_dataset: bool
    layout: str
    #: A comparison on chart axes rather than the screen's.
    chart_comparison: bool
    stimulus: str


def _plan_compare(
    ctx: _ViewContext, rail: _RailResult, base: _FigureBase
) -> _ComparePlan:
    """B's samples, layout and stimulus, with B published for the Share link
    and B's filters drawn in the rail."""
    cmp, trial = ctx.compare, ctx.trial
    reading = trial.reading
    compare_meta = cmp.meta
    animate = cmp.animate
    fields = base.fields
    # Compare draws raw gaze too — each reading's own samples, so the
    # layer is on when either reading has some.
    compare_raw_gaze = (
        compare_meta["raw_gaze"] if compare_meta is not None else pd.DataFrame()
    )
    compare_shows_raw_gaze = bool(
        cmp.comparing
        and trial.raw_shown
        and (
            (
                trial.samples_play
                or (cmp.window.timed_b is not None and cmp.mode.compares)
            )
            if animate
            else (
                trial.has_raw_gaze
                or not compare_raw_gaze.empty
                or any(not m["raw_gaze"].empty for m in cmp.selection.extra_metas)
            )
        )
    )
    rail.viz_settings["caption_raw_gaze"] = trial.raw_shown and (
        chart_axes.drawable_raw_samples(
            fields,
            trial.timed_a if animate else reading.raw_gaze,
            reading.fixations,
            reading.words,
        )
        or (
            compare_shows_raw_gaze
            and compare_meta is not None
            and chart_axes.drawable_raw_samples(
                fields,
                compare_raw_gaze,
                compare_meta["fixations"],
                compare_meta["words"],
            )
        )
    )
    if compare_shows_raw_gaze:
        base.figure_settings["show_raw_gaze"] = True
    # Publish B to D for the Share link, alongside A above.
    share_selection = st.session_state.get("_share_selection")
    if isinstance(share_selection, dict):
        _publish_share_compared(
            share_selection,
            compare_meta,
            cmp.selection.extra_metas,
            cmp.selection.screen,
        )
    # A cross-dataset legend may qualify B's reader name for display.
    figure_compare_participant = (
        compare_meta["participant"] if compare_meta else cmp.selection.participant
    )
    cross_dataset = bool(compare_meta and compare_meta.get("dataset"))
    _render_b_filters(ctx, rail.footer)
    # Resolve, don't rewrite: `single_compare_layout` is left alone,
    # so switching back to a same-dataset pair restores the user's Overlay.
    compare_layout = base.requested_layout
    chart_comparison = cmp.comparing and not animate and fields != ("x", "y")
    # Screens of different sizes refuse an overlay only where an axis is in
    # screen pixels; a chart of indices, durations or clocks overlays on any.
    screen_refused = not cmp.comparable and (
        not chart_comparison or chart_axes.in_screen_pixels(fields)
    )
    if compare_layout == "overlay" and screen_refused:
        compare_layout = "side_by_side"
    # Widget label -> the wire/settings vocabulary the builders take.
    compare_stimulus = {"Both": "both", "A": "a", "B": "b"}.get(
        str(st.session_state.get(SINGLE_COMPARE_STIMULUS) or "Both"), "both"
    )
    return _ComparePlan(
        compare_raw_gaze,
        compare_shows_raw_gaze,
        figure_compare_participant,
        cross_dataset,
        compare_layout,
        chart_comparison,
        compare_stimulus,
    )


def _render_b_filters(ctx: _ViewContext, footer: DeltaGenerator) -> None:
    """B's, C's and D's fixation filters in their rail tabs, then Undo, Redo
    and Reset in the rail's ``footer``."""
    rail_slots = ctx.selection.rail_slots
    cmp = ctx.compare
    window = cmp.window
    # B's picker and frames are now resolved, so its filter tab can show
    # the fixation range for the reading actually on screen.
    if window.can_filter_b:
        render_compare_filters(
            rail_slots.get("compare_filter"),
            window.compare_fix,
            bounds=window.full_b,
            mode=cmp.mode,
            status=rail_slots.get("compare_filter_status"),
            words=cast("dict[str, Any]", cmp.meta)["words"],
            foreign=bool(cast("dict[str, Any]", cmp.meta)["dataset"]),
        )
    elif "compare_filter" in rail_slots:
        rail_slots["compare_filter"].caption(
            "Choose a second reading above the plot to filter its fixations."
        )
    _render_extra_filters(
        rail_slots, cmp.selection.extra_metas if window.can_filter_b else [], cmp.mode
    )
    # Record the completed edit after both readings and their fixation windows
    # have resolved, in the slot already placed at the foot of the rail.
    render_viz_reset(footer)


class _FixWindow(NamedTuple):
    """A's fixation window and the fixations it leaves, and B's window as the
    snippet states it."""

    fix_range: Any
    #: The trial's own ``(first, last)`` fixation index.
    full_fix_range: tuple[int, int] | None
    windowed: bool
    fixations: pd.DataFrame
    snippet_window_b: tuple[int, int] | None
    #: A's timed samples, cut to the window when a replay is windowed.
    timed_a: pd.DataFrame | None


def _window_fixations(ctx: _ViewContext, viz_settings: dict[str, Any]) -> _FixWindow:
    """A's fixations within its fixation window, with A's and B's full ranges
    published for the Share link."""
    reading = ctx.trial.reading
    trial_fixations = reading.fixations
    # Fixation-index window: the frames that feed the figure / animation
    # are sliced to the chosen range; the full frames still drive the chips,
    # panels and exports. A None range leaves the frames untouched.
    fix_range = viz_settings.get("fixation_index_range")
    # The trial's own ``(first, last)`` fixation index. Computed *above* the
    # slice rather than after it (a) so the untouched slider — which sits at
    # exactly this range — skips the mask entirely, and (b) because the Share
    # link's writer needs what "the whole trial" is before it can tell a real
    # window from the slider's default. Published rather than re-derived in
    # `url_state`, because *this* is the frame the slider was bounded by: on a
    # multipart trial ``order_in_trial`` is parent-global, so a later screen's
    # full range starts at 509, not 1, and a second derivation from the
    # unsliced trial would disagree.
    full_fix_range = fixation_range(trial_fixations)
    if full_fix_range is not None:
        selection = st.session_state.get("_share_selection")
        if isinstance(selection, dict):
            selection["full_fix_range"] = full_fix_range
    windowed = fix_range is not None and (
        full_fix_range is None or tuple(fix_range) != full_fix_range
    )
    fig_fixations = _slice_fix_range(trial_fixations, fix_range if windowed else None)
    # `fix_range` is A's own window: its bounds and default both come from A's
    # fixation count (`controls._render_fix_range_slider`). B is never windowed
    # by A's control: the window defaults to `(1, len(A's fixations))` the
    # instant A has ≥2 fixations, so slicing B by it would silently drop the
    # trailing fixations of any B with MORE fixations than A, whether or not
    # the slider was ever touched.
    #
    # B has a window of its own (`single_compare_fix_range`), bounded by
    # B's fixations and applied on exactly A's terms — its full range published
    # beside A's, so the Share link can tell a real window from the default.
    snippet_window_b = _snippet_window_b(ctx.compare.window, windowed=windowed)
    timed_a = ctx.trial.timed_a
    if ctx.compare.animate and windowed and len(fig_fixations) < len(trial_fixations):
        timed_a = _windowed_gaze(timed_a, reading.raw_gaze, fig_fixations, "a")
    return _FixWindow(
        fix_range, full_fix_range, windowed, fig_fixations, snippet_window_b, timed_a
    )


def _snippet_window_b(
    window: _ReadingBWindow, *, windowed: bool
) -> tuple[int, int] | None:
    """B's fixation window as the snippet states it, with B's full range
    published for the Share link. ``windowed``: A's window is narrowed."""
    full_b, window_b = window.full_b, window.window_b
    if full_b is None:
        return None
    selection = st.session_state.get("_share_selection")
    if isinstance(selection, dict):
        selection["compare_full_fix_range"] = full_b
    if window_b is not None and tuple(window_b) != full_b:
        return cast("tuple[int, int]", tuple(int(v) for v in window_b))
    if windowed:
        return full_b
    return None


def _illustrated_settings(
    ctx: _ViewContext,
    rail: _RailResult,
    base: _FigureBase,
    window: _FixWindow,
    plan: _ComparePlan,
) -> FigureSettings:
    """The settings the figure builders draw with, the illustration label's
    reasons set on them and on the view's settings."""
    cmp = ctx.compare
    mode = cmp.mode
    inputs = ctx.inputs
    reading = ctx.trial.reading
    canvas_width, canvas_height = reading.canvas
    viz_settings, figure_settings = rail.viz_settings, base.figure_settings
    data_source = cmp.selection.data_source
    # The dual animation takes B's flags as a setting (the static comparison
    # reads them off B's style); set only while comparing, so a single-trial
    # figure's cache key is unchanged.
    if mode.compares:
        style_b = viz_settings.get("compare_style_b") or compare_b_filters()
        figure_settings["fixation_flags_b"] = style_b["fixation_flags"]
    source_names = [current_dataset_token()]
    if mode.compares and data_source is not None:
        source_names.append(data_source.name)
    extras = cmp.selection.extra_metas if mode.compares else ()
    source_names.extend(meta.get("dataset") for meta in extras if meta.get("dataset"))
    detected_reasons = illustration_reasons(
        {
            **viz_settings,
            # The layers as the figure draws them, under the builders'
            # names — the snap and the arcs count only on a layer that is on.
            "show_fixations": figure_settings["show_fixations"],
            "show_saccades": figure_settings["show_saccades"],
            "playback_speed": rail.modes.playback_speed if cmp.animate else 1.0,
        },
        # …and only on the static figure, the one that draws them.
        static=not (cmp.animate or cmp.comparing),
        data_source=st.session_state.get("_active_data_source"),
        synthetic=any(
            source in GENERATED_SOURCES
            or st.session_state.get("_datasets", {}).get(source, {}).get("authoring")
            for source in source_names
        ),
        fixation_index_range=window.fix_range,
        full_fixation_range=window.full_fix_range,
        # B's own flags and window disclose as A's do.
        fixation_flags_b=figure_settings.get("fixation_flags_b"),
        fixation_index_range_b=cmp.window.window_b if mode.compares else None,
        full_fixation_range_b=cmp.window.full_b if mode.compares else None,
        extra_filters=[
            (
                _extra_style(viz_settings.get("compare_styles_extra"), meta).get(
                    "fixation_flags"
                ),
                meta.get("fix_window"),
                meta.get("full_fix_range"),
            )
            for meta in extras
            if not meta["fixations"].empty
        ],
    )
    label_reasons = resolve_label_reasons(
        viz_settings.get("illustration_label", "Auto"), detected_reasons
    )
    viz_settings["illustration_reasons"] = label_reasons
    figure_settings["illustration_reasons"] = label_reasons
    # No label drawn: the text is a no-op, so it must not bust the figure cache.
    if not label_reasons:
        figure_settings["illustration_text"] = ""
    render_settings = FigureSettings.from_mapping(
        figure_settings,
        canvas_width=int(canvas_width),
        canvas_height=int(canvas_height),
        base_font_size=int(inputs.base_font_size),
        font_family=inputs.font_family,
        x_field=base.x_field,
        y_field=base.y_field,
        # The dual animation draws ONE stimulus layer, so "B" is what
        # stops a cross-dataset co-animation running B's trace over A's text.
        # The comparison branch re-applies this through `with_overrides`.
        compare_stimulus=plan.stimulus,
        # The figure's text names columns as the dataset does. A's
        # names, Compare included — the rail that picks the columns is A's.
        column_labels=active_figure_labels(
            st.session_state,
            words=reading.words.columns,
            fixations=reading.fixations.columns,
            raw_gaze=reading.raw_gaze.columns,
        ),
        # A category's colour comes from every label in the dataset — both
        # datasets' for a cross-dataset Compare — so it is the same in every
        # trial, the replay, Compare and the bulk export.
        color_categories=_dataset_color_categories(
            figure_settings.get("color_by"),
            inputs.frames.fixations_all,
            data_source.fixations
            if cmp.comparing and plan.cross_dataset and data_source is not None
            else None,
        ),
    )
    return render_settings


class _Drift(NamedTuple):
    """A's and B's fixations as the figure draws them, drift-corrected when
    the rail asks."""

    align_algorithm: Any
    plot_fixations: pd.DataFrame
    #: A's fixations were corrected (``Off`` hands the same frame back).
    corrected: bool
    plot_compare_fix: pd.DataFrame


def _correct_drift(
    ctx: _ViewContext, viz_settings: dict[str, Any], window: _FixWindow
) -> _Drift:
    """A's windowed fixations, and B's, corrected by the rail's algorithm."""
    cmp = ctx.compare
    # Drift correction — hoisted ABOVE the render-mode split, so the two
    # Drift-correction controls apply on ALL THREE paths. Each scanpath is
    # corrected against its OWN words frame, on the already-windowed fixations
    # (so the algorithm sees exactly what is drawn). What each builder can then
    # do with it:
    #   • static     — snapped y + colour-by-line + optional original→corrected
    #                  connectors (it is the only builder with a connector layer);
    #   • animation  — snapped y + colour-by-line on the single replay. No
    #                  connectors: the replay reveals one growing trail, and a
    #                  full-length static "original position" layer standing there
    #                  from frame zero would misread as part of the scanpath.
    #   • comparison — snapped y for both scanpaths; correction does not force
    #                  colour-by-line there (the rail's choice stands) and there
    #                  is no connector layer, so correction is the whole of it.
    # "Off" (the default) is a genuine no-op — `_drift_corrected` hands back the
    # same frame object, so no path changes and no figure cache entry is busted.
    align_algorithm = viz_settings.get("align_algorithm", "Off")
    plot_fixations = _drift_corrected(
        window.fixations, ctx.trial.reading.words, align_algorithm
    )
    drift_corrected_primary = plot_fixations is not window.fixations
    plot_compare_fix = cmp.window.fig_compare_fix
    if cmp.comparing and cmp.meta is not None:
        plot_compare_fix = _drift_corrected(
            cmp.window.fig_compare_fix, cmp.meta["words"], align_algorithm
        )
    return _Drift(
        align_algorithm, plot_fixations, drift_corrected_primary, plot_compare_fix
    )


def _render_view_reading_labels(
    ctx: _ViewContext, labels: ExpanderContainer, drift: _Drift
) -> None:
    """The Compare menu's *Reading labels*, previewed on each reading shown."""
    cmp = ctx.compare
    compare_meta = cmp.meta
    comparing = cmp.comparing
    selected_participant, selected_trial, _ = ctx.selected
    reading = ctx.trial.reading
    _render_compare_reading_labels(
        labels,
        [
            (
                0,
                selected_participant,
                selected_trial,
                reading.words,
                drift.plot_fixations,
                current_dataset_name(),
            ),
            (
                1,
                compare_meta["raw_participant"] if compare_meta is not None else None,
                cmp.selection.trial,
                compare_meta["words"] if compare_meta is not None else None,
                drift.plot_compare_fix,
                _compare_dataset_name(compare_meta),
            ),
            *(
                (
                    _extra_index(meta),
                    meta["raw_participant"],
                    meta["trial"],
                    meta["words"],
                    meta["fixations"],
                    _compare_dataset_name(meta),
                )
                for meta in (cmp.selection.extra_metas if comparing else ())
            ),
        ],
        disabled=not comparing,
    )


class _CompareFrames(NamedTuple):
    """The frames the comparison figure slices each reading from."""

    words: pd.DataFrame
    fixations: pd.DataFrame
    raw_gaze: pd.DataFrame | None
    #: The numeric fixation columns two datasets share, across datasets.
    shared_numeric: frozenset[str] | None


def _merged_compare_frames(
    ctx: _ViewContext,
    plan: _ComparePlan,
    drift: _Drift,
    fields: tuple[str, str],
) -> _CompareFrames:
    """A's and B's (and C's and D's) frames, merged for the comparison figure;
    A's own when not comparing."""
    reading = ctx.trial.reading
    cmp = ctx.compare
    compare_meta = cmp.meta
    plot_fixations, plot_compare_fix = drift.plot_fixations, drift.plot_compare_fix
    if not (cmp.comparing and compare_meta is not None):
        return _CompareFrames(reading.words, plot_fixations, None, None)
    extras = cmp.selection.extra_metas
    words = [reading.words, compare_meta["words"], *(meta["words"] for meta in extras)]
    events = [
        plot_fixations,
        plot_compare_fix,
        *(
            _drift_corrected(meta["fixations"], meta["words"], drift.align_algorithm)
            for meta in extras
        ),
    ]
    samples = [reading.raw_gaze, plan.raw_gaze, *(m["raw_gaze"] for m in extras)]
    projected = [
        chart_axes.comparison_coordinates(fix, raw, fields)
        for fix, raw in zip(events, samples, strict=True)
    ]
    fixations = [fix for fix, _ in projected]
    # Check availability before stacking. An all-null column inserted to
    # align one dataset with another does not make the field available.
    shared = None
    if plan.cross_dataset or any(m.get("dataset") for m in extras):
        _, shared = align_compare_frames(*fixations)
    raw_gaze = None
    if plan.shows_raw_gaze:
        raw_gaze = comparison_frame(
            *(raw if raw is not None else pd.DataFrame() for _, raw in projected)
        )
        # Keep gaps in the sequence in the cache key too. A lone sample
        # layer on C must not be reused for the same rows on D.
        assign_derived(
            raw_gaze,
            "comparison_raw_gaze",
            tuple(frame for frame in (*samples, *events) if frame is not None),
            (
                fields,
                tuple(frame is not None for frame in samples),
                tuple(
                    None if pd.isna(origin) else float(origin)
                    for origin in map(chart_axes.origin_ms, events)
                ),
            ),
        )
    # Fingerprint the inputs too. The same stacked values may have come
    # from a missing column on one path or a supplied, entirely blank one.
    stacked_words = comparison_frame(*words)
    stacked_fixations = comparison_frame(*fixations)
    assign_derived(stacked_words, "comparison_words", tuple(words))
    assign_derived(stacked_fixations, "comparison_fixations", tuple(fixations))
    return _CompareFrames(stacked_words, stacked_fixations, raw_gaze, shared)


@dataclass(frozen=True, eq=False)
class _FigurePlan:
    """The figure as the view resolves it, for the sections that publish and
    draw it."""

    base: _FigureBase
    compare: _ComparePlan
    window: _FixWindow
    drift: _Drift
    frames: _CompareFrames
    settings: FigureSettings


def _rules_read(style: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
    """A compared scanpath's ``style`` without the annotation rules its reading
    has nothing for."""
    flags = without_idle_rules(
        style["fixation_flags"], meta["fixations"], foreign=bool(meta["dataset"])
    )
    return {**style, "fixation_flags": flags}


def _drop_idle_rules(ctx: _ViewContext, viz_settings: dict[str, Any]) -> None:
    """Turn off, for each scanpath, the annotation rules it has nothing for
    (`without_idle_rules`)."""
    viz_settings["fixation_flags"] = without_idle_rules(
        viz_settings["fixation_flags"], ctx.trial.reading.fixations
    )
    meta_b = ctx.compare.meta
    if meta_b is not None and "compare_style_b" in viz_settings:
        viz_settings["compare_style_b"] = _rules_read(
            viz_settings["compare_style_b"], meta_b
        )
    styles: list[dict[str, Any]] = [*(viz_settings.get("compare_styles_extra") or ())]
    for meta in ctx.compare.selection.extra_metas:
        position = _extra_index(meta) - 2
        if position < len(styles):
            styles[position] = _rules_read(styles[position], meta)
    if styles:
        viz_settings["compare_styles_extra"] = tuple(styles)


def _plan_figure(ctx: _ViewContext, rail: _RailResult) -> _FigurePlan | None:
    """Everything the figure is drawn from, or None when a conflicting screen
    mapping blocks it."""
    viz_settings = rail.viz_settings
    _drop_idle_rules(ctx, viz_settings)
    base = _figure_base(ctx, viz_settings)

    ctx.selection.rail_slots["view_tiles"](comparing=ctx.compare.comparing)
    # A conflicting screen mapping blocks the figure. Keep the controls and
    # B's picker available so the user can leave Compare or select another B.
    if ctx.compare.selection.screen_error:
        return None
    plan = _plan_compare(ctx, rail, base)
    window = _window_fixations(ctx, viz_settings)
    data_panel.bind_selection(
        _panel_scope(ctx, window), ctx.trial.reading.words, window.fixations
    )
    render_settings = _illustrated_settings(ctx, rail, base, window, plan)
    drift = _correct_drift(ctx, viz_settings, window)
    _render_view_reading_labels(ctx, rail.modes.compare_labels, drift)
    return _FigurePlan(
        base,
        plan,
        window,
        drift,
        _merged_compare_frames(ctx, plan, drift, base.fields),
        render_settings,
    )


def _render_view_chips(ctx: _ViewContext) -> None:
    """The chips above the plot, one table for every reading shown."""
    frames = ctx.inputs.frames
    reading = ctx.trial.reading
    cmp = ctx.compare
    selected_participant, selected_trial, _ = ctx.selected
    # Condition chips above the plot — configurable via the ✏️ Edit chips picker
    # (`trial_chip_fields`); one column per chosen field. When comparing, both
    # readings share one table, which puts B's value directly under A's
    # rather than at another offset on another line.
    with ctx.selection.layout.chips_slot:
        _render_reading_chips(
            _ChipsInput(
                participant=selected_participant,
                trial=selected_trial,
                words=reading.words,
                fixations=reading.fixations,
                trial_raw_gaze=reading.raw_gaze,
                raw_gaze=frames.raw_gaze,
                raw_gaze_all=frames.raw_gaze_all,
                filter_frames=pool_filter_frames(
                    frames.words_all, frames.fixations_all, frames.raw_gaze_all
                ),
                comparing=cmp.comparing,
                compare_meta=cmp.meta,
                extra_metas=cmp.selection.extra_metas if cmp.comparing else (),
                compare_participant=cmp.selection.participant,
                compare_trial=cmp.selection.trial,
                compare_screen=cmp.selection.screen,
                data_source=cmp.selection.data_source,
            )
        )


def _publish_view_snippet(
    ctx: _ViewContext, rail: _RailResult, figure: _FigurePlan
) -> None:
    """Publish the state the Share subtab writes its reproduction snippet from."""
    cmp = ctx.compare
    compare_meta = cmp.meta
    inputs = ctx.inputs
    trial = ctx.trial
    reading = trial.reading
    selected_participant, selected_trial, _ = ctx.selected
    viz_settings = rail.viz_settings
    raw_gaze = inputs.frames.raw_gaze
    # Publish the state the 🔗 Share subtab writes its reproduction
    # snippet from — the same `figure_settings` the builders below consume,
    # the same title/caption text `_apply_title_caption` will stamp on. Kept
    # above the three render branches so it is written whichever one draws,
    # and so an empty-fixations trial (which draws nothing) still has a
    # snippet for the settings on the rail.
    # The selected trial's `combos` row, masked at most **once** per rerun
    # and only if something asks. Four call sites want it — the snippet
    # publish just below, the static branch's `_apply_title_caption`, and two
    # inside `_render_comparison_figure` — at ~3.9 ms a mask on a 60k-row
    # `combos`, on every widget toggle. Its only
    # consumer is the title/caption pattern, unset by default, whose renderer
    # early-returns before reading the row, so the thunk is what keeps the
    # default path free of the scan entirely rather than merely down to one.
    _snippet_title, _snippet_caption = _rendered_title_caption(
        viz_settings,
        reading.words,
        figure.drift.plot_fixations,
        selected_participant,
        selected_trial,
        combo_row=rail.combo_row,
        # Every branch that draws overwrites this pair through
        # `_amend_snippet_title_caption`, so what is rendered here only survives
        # on the one path that draws nothing: animation on a trial with no
        # fixations. That path can still be *comparing*, and a `{…_b}`
        # placeholder left blank there is the same drift the amend exists to
        # stop — so B is named here too.
        compare_row=(
            {
                "dataset_name": _compare_dataset_name(compare_meta),
                "participant_id": compare_meta["raw_participant"],
                "trial_id": compare_meta["trial"],
            }
            if cmp.comparing and compare_meta is not None
            else None
        ),
    )
    _publish_snippet_state(
        cmp.mode,
        figure.base.figure_settings,
        viz_settings,
        participant=selected_participant,
        trial=selected_trial,
        screen=reading.screen,
        canvas=reading.canvas,
        base_font_size=inputs.base_font_size,
        font_family=inputs.font_family,
        declared_font_family=declared_font_family(reading.words),
        title=_snippet_title,
        caption=_snippet_caption,
        playback_speed=rail.modes.playback_speed,
        full_fix_range=figure.window.full_fix_range,
        fixation_index_range_b=figure.window.snippet_window_b,
        own_pages={"": trial.image} if trial.image is not None else None,
        compare=(
            _snippet_compare_target(
                compare_meta,
                cmp.selection.extra_metas,
                viz_settings,
                _SnippetCompareView(
                    screen_b=cmp.selection.screen,
                    layout=figure.compare.layout,
                    stimulus=figure.compare.stimulus,
                    chart_comparison=figure.compare.chart_comparison,
                    raw_gaze_b=figure.compare.raw_gaze,
                    primary_raw_gaze=raw_gaze is not None and not raw_gaze.empty,
                    data_source=cmp.selection.data_source,
                ),
            )
            # An animation names B only when it co-animates B. Where it falls
            # back to A alone (B empty, or two screens), a snippet naming B
            # — `trial_b=` / `--compare-participant` — would draw what the app doesn't.
            if cmp.mode.compares and compare_meta is not None
            else None
        ),
    )


def _render_view_anim_info(
    ctx: _ViewContext, rail: _RailResult, figure: _FigurePlan
) -> None:
    """The replay's timing and frame count, in their slots inside the rail's
    Animate popover."""
    cmp = ctx.compare
    trial = ctx.trial
    viz_settings = rail.viz_settings
    anim_timing_slot = rail.modes.anim_timing_slot
    anim_frames_slot = rail.modes.anim_frames_slot
    selected_participant, selected_trial, _ = ctx.selected
    if cmp.animate and anim_timing_slot is not None and anim_frames_slot is not None:
        # Quote the same timeline the replay draws. The animation
        # builder drops Hide-mode fixation classes internally; apply the
        # shared classifier here too so the info cannot count hidden rows.
        info_fixations = discard_flagged_fixations(
            figure.window.fixations,
            trial.reading.words,
            viz_settings.get("fixation_flags"),
        )
        info_compare_fix = (
            discard_flagged_fixations(
                cmp.window.fig_compare_fix,
                cast("dict[str, Any]", cmp.meta)["words"],
                figure.base.figure_settings.get("fixation_flags_b"),
            )
            if cmp.mode is Mode.CO_REPLAY
            else None
        )
        gap_ms = int(viz_settings.get("fixation_gap_ms", DEFAULT_FIXATION_GAP_MS))
        show_events = (
            figure.settings.show_fixations
            or figure.settings.show_saccades
            or bool(
                viz_settings.get("highlight_current_word")
                and figure.settings.show_text
                and not figure.settings.redact_text
            )
        )
        if not show_events and viz_settings.get("gaze_spotlight"):
            # A spotlight alone plays the fixations only where no samples do.
            show_events = True
            if trial.raw_shown and figure.window.timed_a is not None:
                info_fixations = info_fixations.iloc[:0]
            if (
                trial.raw_shown
                and info_compare_fix is not None
                and cmp.window.timed_b is not None
            ):
                info_compare_fix = info_compare_fix.iloc[:0]
        timing_note = _replay_timing_note(
            _replayed_fixations(cmp, info_fixations, info_compare_fix),
            gap_ms,
            essentials=ui_mode.is_simple(),
        )
        if show_events and timing_note:
            ctx.selection.layout.figure_notes_slot.caption(timing_note)
        _render_anim_info(
            anim_timing_slot,
            anim_frames_slot,
            info_fixations,
            info_compare_fix,
            selected_participant=selected_participant,
            selected_trial=selected_trial,
            compare_participant=cmp.selection.participant,
            compare_trial=cmp.selection.trial,
            playback_speed=rail.modes.playback_speed,
            grid_step_ms=viz_settings.get("anim_grid_step_ms"),
            max_frames=viz_settings.get("anim_max_frames"),
            fixation_gap_ms=gap_ms,
            raw_gaze=figure.window.timed_a if trial.raw_shown else None,
            raw_gaze_b=cmp.window.timed_b
            if trial.raw_shown and cmp.mode is Mode.CO_REPLAY
            else None,
            show_events=show_events,
        )


def _replayed_fixations(
    cmp: _CompareFacts, primary: pd.DataFrame, second: pd.DataFrame | None
) -> list[pd.DataFrame | None]:
    """The fixations each scanpath of the replay plays, A's (``primary``) and
    B's (``second``) first."""
    if cmp.mode is not Mode.CO_REPLAY:
        return [primary]
    return [
        primary,
        second,
        *(meta["fixations"] for meta in cmp.selection.extra_metas),
    ]


def _show_separate_panels() -> None:
    leave_animation()
    st.session_state[SINGLE_COMPARE_LAYOUT] = "Side by side"


def _overlay_warning(ctx: _ViewContext, figure: _FigurePlan) -> None:
    cmp = ctx.compare
    replay = cmp.mode is Mode.CO_REPLAY
    fields = figure.base.fields
    if cmp.meta is None or not (
        replay
        or (
            cmp.mode is Mode.COMPARISON
            and figure.compare.layout == "overlay"
            and (fields == ("x", "y") or "word_id" in fields)
        )
    ):
        return
    reading = ctx.trial.reading
    pages = [
        (reading.words, reading.fixations),
        *((m["words"], m["fixations"]) for m in (cmp.meta, *cmp.selection.extra_metas)),
    ]
    word_axis = not replay and "word_id" in fields
    reason = overlay.mismatch(
        pages,
        word_axis=word_axis,
        samples=(figure.window.timed_a, cmp.window.timed_b)
        if replay and ctx.trial.raw_shown
        else (),
    )
    if reason:
        note = overlay.warning_text(
            reason,
            pages,
            figure.settings.with_overrides(compare_stimulus=figure.compare.stimulus),
            replay=replay,
            word_axis=word_axis,
        )
        host = ctx.selection.layout.plot_notes_slot
        if reason is overlay.Mismatch.TEXTS:
            detail = _different_texts_note(
                _named_text_id(reading.fixations, reading.words),
                _named_text_id(cmp.meta["fixations"], cmp.meta["words"]),
                word_axis=word_axis,
            )
            if detail:
                note = detail if word_axis else f"{note} {detail}"
        banner = host.container(
            key="overlay_warning",
            horizontal=True,
            horizontal_alignment="right",
            vertical_alignment="center",
            gap="small",
        )
        banner.warning(note, icon=ICONS["warning"])
        banner.button(
            "Stop playback and show side by side" if replay else "Show side by side",
            key="separate_mismatched_readings",
            on_click=_show_separate_panels,
        )


def _render_plot_notes(ctx: _ViewContext, figure: _FigurePlan) -> None:
    """The notes on the figure: raw gaze it cannot draw, a reading without
    fixations, and the fixation windows, under it; and two readings that
    can't share one plot, above it."""
    trial, cmp = ctx.trial, ctx.compare
    reading = trial.reading
    raw_gaze = ctx.inputs.frames.raw_gaze
    notes = ctx.selection.layout.figure_notes_slot
    _overlay_warning(ctx, figure)
    _render_estimate_prompt(ctx)
    compare_raw_gaze = figure.compare.raw_gaze
    window = figure.window
    any_samples = (
        trial.has_raw_gaze
        or (raw_gaze is not None and not raw_gaze.empty)
        or (cmp.comparing and not compare_raw_gaze.empty)
    )
    raw_gaze_missing = _raw_gaze_missing_note(
        shown=trial.raw_shown and any_samples,
        trial_has_raw_gaze=trial.has_raw_gaze,
        comparing=cmp.mode.compares,
        compare_has_raw_gaze=not compare_raw_gaze.empty,
        screen=reading.screen is not None,
    )
    if (
        trial.animate_requested
        and trial.raw_shown
        and trial.has_raw_gaze
        and window.timed_a is None
    ):
        notes.caption(
            "Raw gaze playback needs samples with recorded timestamps and screen coordinates."
        )
    if raw_gaze_missing:
        notes.warning(raw_gaze_missing, icon=ICONS["warning"])
    no_fixations_note = _no_fixations_note(
        trial_has_fixations=trial.has_fixations,
        trial_has_raw_gaze=trial.has_raw_gaze,
        raw_gaze_shown=figure.base.effective_show_raw_gaze,
        drawable_samples=trial.has_fixations
        or chart_axes.drawable_raw_samples(
            figure.base.fields, reading.raw_gaze, reading.fixations, reading.words
        ),
        animate_requested=trial.animate_requested
        and not cmp.animate
        and not cmp.estimate_prompt,
        compare_requested=cmp.compare_requested and not cmp.mode.compares,
        screen=reading.screen is not None,
    )
    if no_fixations_note:
        notes.caption(no_fixations_note)
    window_note = _fix_window_note(
        window.fix_range if window.windowed else None,
        window.full_fix_range,
        cmp.window.window_b if cmp.comparing else None,
        cmp.window.full_b,
        essentials=ui_mode.is_simple(),
    )
    if window_note:
        notes.info(window_note, icon=ICONS["plot_filter"])


class _DrawnFigure(NamedTuple):
    """What the plot stage drew, for the Export subtab."""

    fig: go.Figure | None
    #: Which `render_true_scale_chart` drew it — the Export subtab's PNG
    #: and SVG are saved from that plot in the browser.
    plot_key: str
    save_slug: str
    file_stem: str | None
    replay: Any
    #: The figure as exports draw it, when that is not the one on screen
    #: (`_exported_static_figure`).
    exported: Callable[[], go.Figure | None] = lambda: None


def _no_spatial_data(ctx: _ViewContext, figure: _FigurePlan) -> bool:
    reading = ctx.trial.reading
    return (
        not ctx.compare.mode.compares
        and (ctx.compare.mode.animates or figure.base.fields == ("x", "y"))
        and not figure.window.fixations.empty
        and not chart_axes.drawable_fixations(("x", "y"), figure.window.fixations)
        and not chart_axes.has_word_boxes(reading.words)
        and not (
            figure.base.effective_show_raw_gaze
            and chart_axes.drawable_raw_samples(
                ("x", "y"),
                figure.window.timed_a
                if ctx.compare.mode.animates
                else reading.raw_gaze,
            )
        )
        and not figure.settings.stimulus_image
    )


def _draw_view_figure(
    ctx: _ViewContext, rail: _RailResult, figure: _FigurePlan
) -> _DrawnFigure:
    """The plot stage: the notes above it, then the replay, the comparison
    or the static figure."""
    cmp = ctx.compare
    mode = cmp.mode
    trial = ctx.trial
    reading = trial.reading
    layout = ctx.selection.layout
    selected_participant, selected_trial, _ = ctx.selected
    displayed_fig = None
    displayed_plot_key = "single"
    save_slug = f"{selected_participant}__{selected_trial}"
    anim_file_stem = None
    anim_view = None
    exported: Callable[[], go.Figure | None] = lambda: None
    with layout.plot_slot:
        if not cmp.animate:
            _abandon_animation_task()
        _render_plot_notes(ctx, figure)
        if _no_spatial_data(ctx, figure):
            _abandon_animation_task()
            st.container(key="no_positions_notice").warning(
                f"{position_summary(figure.window.fixations, imported=False)}. This selection has no screen positions to plot. You can still inspect the rows or chart duration by fixation index."
            )
            ctx.inputs.render_position_actions()
            return _DrawnFigure(None, "single", save_slug, None, None)
        if mode.animates:
            anim_view, save_slug, anim_file_stem = _render_replay(
                _ReplayReadings(
                    mode=mode,
                    participant=selected_participant,
                    trial=selected_trial,
                    screen=reading.screen,
                    words=reading.words,
                    fixations=reading.fixations,
                    plot_fixations=figure.drift.plot_fixations,
                    timed=(figure.window.timed_a, cmp.window.timed_b),
                    compare_meta=cmp.meta,
                    compare_fix=cmp.window.compare_fix,
                    plot_compare_fix=figure.drift.plot_compare_fix,
                    compare_participant=cmp.selection.participant,
                    compare_trial=cmp.selection.trial,
                    compare_screen=cmp.selection.screen,
                    extra_metas=cmp.selection.extra_metas,
                    compare_stimulus=figure.compare.stimulus,
                    comparing=cmp.comparing,
                    comparable=cmp.comparable,
                    setup_note=cmp.setup_note,
                ),
                _ReplayBuild(
                    settings=figure.settings,
                    viz_settings=rail.viz_settings,
                    playback_speed=rail.modes.playback_speed,
                    drift_corrected=figure.drift.corrected,
                    align_algorithm=figure.drift.align_algorithm,
                    canvas=reading.canvas,
                    loading_slot=layout.plot_loading_slot,
                ),
            )
        elif mode is Mode.COMPARISON:
            save_slug = (
                f"{selected_participant}__{selected_trial}__vs__"
                f"{cmp.selection.participant}__{cmp.selection.trial}"
            )
            displayed_plot_key = "compare"
            displayed_fig = _draw_view_comparison(ctx, rail, figure, save_slug)
        else:
            static = _StaticReading(
                participant=selected_participant,
                trial=selected_trial,
                screen=reading.screen,
                words=reading.words,
                fixations=reading.fixations,
                window_fixations=figure.window.fixations,
                plot_fixations=figure.drift.plot_fixations,
                drift_corrected=figure.drift.corrected,
                raw_gaze=figure.base.figure_raw_gaze,
            )
            view = _StaticView(
                settings=figure.settings,
                viz_settings=rail.viz_settings,
                canvas=reading.canvas,
                save_slug=save_slug,
                combo_row=rail.combo_row,
                loading_slot=layout.plot_loading_slot,
            )
            displayed_fig = _render_static_scanpath(static, view)
            exported = partial(_exported_static_figure, static, view)
    return _DrawnFigure(
        displayed_fig,
        displayed_plot_key,
        save_slug,
        anim_file_stem,
        anim_view,
        exported,
    )


def _draw_view_comparison(
    ctx: _ViewContext, rail: _RailResult, figure: _FigurePlan, save_slug: str
) -> go.Figure:
    """The static comparison, under its loading card."""
    cmp = ctx.compare
    canvas_width, canvas_height = ctx.trial.reading.canvas
    selected_participant, selected_trial, selected_text = ctx.selected
    plan = figure.compare
    with loading.card(
        ctx.selection.layout.plot_loading_slot,
        key="compare",
        title="Drawing the comparison",
        size=loading.plot_size("compare", canvas_width, canvas_height),
    ):
        return _render_comparison_figure(
            ctx.inputs.frames.combos,
            figure.frames.words,
            figure.frames.fixations,
            selected_participant,
            selected_trial,
            selected_text=selected_text,
            # B is resolved whenever the comparison draws.
            compare_participant=cast("str", cmp.selection.participant),
            compare_trial=cast("str", cmp.selection.trial),
            settings=figure.settings,
            viz_settings=rail.viz_settings,
            layout=plan.layout,
            compare_stimulus=plan.stimulus,
            compare_meta=cmp.meta,
            shared_numeric=figure.frames.shared_numeric,
            # The gate says why the pair cannot overlay; that it
            # is drawn side by side instead is this surface's own
            # resolve.
            setup_note=(
                f"{cmp.setup_note} They are shown side by side instead."
                if plan.layout != figure.base.requested_layout
                else cmp.setup_note
            ),
            primary_combo_row=rail.combo_row,
            download_name=f"scanpath_{_safe_filename(save_slug)}",
            figure_participant_b=plan.figure_participant,
            raw_gaze=figure.frames.raw_gaze,
            extra_metas=cmp.selection.extra_metas,
        )


def _panel_scope(
    ctx: _ViewContext, window: _FixWindow | None = None
) -> tuple[object, ...]:
    """The reading the data panel's selection belongs to, and its window."""
    selected_participant, selected_trial, _ = ctx.selected
    return (
        current_dataset_token(),
        selected_participant,
        selected_trial,
        ctx.trial.reading.screen,
        window.fix_range if window is not None and window.windowed else None,
    )


def _render_view_data_panel(ctx: _ViewContext, figure: _FigurePlan) -> None:
    """The data panel beside the figure, or the link that opens it."""
    mode = ctx.compare.mode
    reading = ctx.trial.reading
    layout = ctx.selection.layout
    data_panel_slot = layout.data_panel_slot
    window = figure.window
    plot_fixations = figure.drift.plot_fixations
    spatial = figure.base.fields == ("x", "y")
    linkable = mode is Mode.STATIC and not _no_spatial_data(ctx, figure)
    marks = None
    if (
        linkable
        and spatial
        and not ui_mode.is_simple()
        and figure.settings.show_text
        and not figure.settings.redact_text
        and (marked := marked_words(reading.words)) is not None
    ):
        marks = data_panel.aoi_boxes(marked)
    link = data_panel.FigureLink(
        plot_id=_true_scale_plot_id(DATA_PANEL_PLOT_KEY) if linkable else None,
        spatial=spatial,
        marks=marks,
        styles=data_panel.selection_styles(figure.settings),
        note=None
        if mode is Mode.STATIC
        else "Select rows here. To highlight them in the figure, use a single static plot.",
    )
    scope = _panel_scope(ctx, window)
    if data_panel_slot is None:
        # Under the figure: it draws nothing, but the still figure has it and
        # a replay doesn't, and above the figure its block would move the
        # figure between the two.
        data_panel.render_closed_link(
            layout.figure_notes_slot, reading.words, plot_fixations, link, scope
        )
    else:
        data_panel.render_panel(
            data_panel_slot,
            reading.words,
            plot_fixations if linkable else window.fixations,
            link,
            scope,
            head=layout.data_panel_head,
        )
    item_annotations_ui.render_dialog(ctx.inputs.frames.words_all)


def _render_view_subtabs(
    ctx: _ViewContext, viz_settings: dict[str, Any], drawn: _DrawnFigure
) -> None:
    """The subtab bar under the figure and the open subtab's panel."""
    # Per-trial panels sit directly BELOW the plot, in the next row's left
    # column. The chips above the plot carry the trial's identity, conditions
    # and summary stats (configurable via the ✏️ chip editor).
    # The reserved keyed slot is the welcome-tour spotlight target.
    with ctx.selection.layout.subtabs_slot:
        simple, by_label = _render_subtab_bar()
        tab_export = by_label[SUBTAB_EXPORT]
        tab_share = by_label[SUBTAB_SHARE]
        tab_more = by_label.get(SUBTAB_MORE)
    _render_reading_subtabs(ctx, viz_settings, by_label)

    # Keep the shortcut's initial expansion constant while editing the scope.
    # Changing the default on the next rerun folds the panel in the browser.
    if simple or not tab_export.open:
        st.session_state.pop("publication_bundle", None)
    with tab_export:
        # Only the selected tab's body runs (see the st.tabs call).
        # Nothing to render when closed — a hidden panel is not on screen.
        if tab_export.open:
            with st.container(key="tutorial_export"):
                _render_view_export(ctx, viz_settings, drawn, include_bundle=not simple)

    # The Share subtab. app.main passes the renderer (it owns the
    # deep-link builder + data source). Keyed wrapper → the spotlight
    # target for the publication-figure tutorial.
    with tab_share, st.container(key="tutorial_share"):
        share_renderer = ctx.inputs.share_renderer
        if share_renderer is not None:
            # Whether the subtab is on screen. The Link keeps being
            # built every run (its query is read back through session state),
            # but an added dataset's digest and File's settings file are only
            # worth building when visible.
            share_renderer(cast("bool", tab_share.open))
        else:
            st.caption("Sharing is unavailable in this context.")

    # Essentials mode's last subtab: what Full adds below the plot.
    if tab_more is not None and tab_more.open:
        ui_mode.render_more_list(tab_more, "subtabs")


def _render_reading_subtabs(
    ctx: _ViewContext, viz_settings: dict[str, Any], by_label: dict[str, TabContainer]
) -> None:
    """The Annotations, Stimulus, Comparisons and Line assignment subtabs,
    each drawn only while open; Essentials has none of them."""
    tab_annot = by_label.get(SUBTAB_ANNOTATIONS)
    tab_stim = by_label.get(SUBTAB_STIMULUS)
    tab_compare = by_label.get(SUBTAB_COMPARISONS)
    tab_align = by_label.get(SUBTAB_LINE_ASSIGNMENT)
    from scanpath_studio.ui.comparisons_tab import (
        ComparisonPool,
        PanelScreen,
        SelectedReading,
        render_alignment_comparison_tab,
        render_multiple_comparison_tab,
    )

    inputs = ctx.inputs
    frames = inputs.frames
    reading = ctx.trial.reading
    canvas_width, canvas_height = reading.canvas
    selected_participant, selected_trial, _ = ctx.selected
    # The screen the Comparisons and Line assignment panels are drawn on.
    panel_screen = PanelScreen(
        canvas_width,
        canvas_height,
        inputs.base_font_size,
        inputs.font_family,
        inputs.line_spacing,
        inputs.scale_text_to_boxes,
    )
    # Annotations, Stimulus and Comparisons are absent entirely in Essentials mode.
    if tab_annot is not None:
        with tab_annot, st.container(key="tutorial_annotations"):
            render_trial_annotations(
                selected_participant,
                selected_trial,
                screen_id=reading.screen,
                bare=True,
            )
    if tab_stim is not None:
        with tab_stim:
            # Gated like the other keyed tabs — a hidden panel does no work,
            # and a trial whose context it cannot render costs only this tab.
            if tab_stim.open:
                _render_paragraph_panel(
                    reading.words,
                    trial_fixations=reading.fixations,
                    reading_words=reading.parent_words,
                    bare=True,
                )
    with tab_compare if tab_compare is not None else contextlib.nullcontext():
        # Only the selected tab's body runs (see the st.tabs call).
        # Nothing to render when closed — a hidden panel is not on screen.
        if tab_compare is not None and tab_compare.open:
            # The chosen column selects other trials with the same value
            # as the main trial. A text field yields other readings of that text;
            # another field can intentionally cross texts.
            with st.container(key="tutorial_comparisons"):
                render_multiple_comparison_tab(
                    SelectedReading(
                        selected_participant,
                        selected_trial,
                        reading.words,
                        reading.fixations,
                        reading.raw_gaze,
                    ),
                    ComparisonPool(frames.words, frames.fixations, frames.raw_gaze),
                    screen=panel_screen,
                    viz_settings=viz_settings,
                    color_categories=_dataset_color_categories(
                        viz_settings.get("color_by"), frames.fixations_all
                    ),
                )
        else:
            # Closed, the subtab keeps no copy of its matches.
            forget_frame_cache("comparison_matches")

    # Absent entirely while drift correction is gated off.
    with tab_align if tab_align is not None else contextlib.nullcontext():
        # Only the selected tab's body runs (see the st.tabs call).
        # Nothing to render when closed — a hidden panel is not on screen.
        if tab_align is not None and tab_align.open:
            # The drift-correction algorithm comparison grid, on the same
            # selected trial, in a subtab of its own.
            render_alignment_comparison_tab(
                reading.words,
                reading.fixations,
                screen=panel_screen,
                viz_settings=viz_settings,
            )


def _render_view_export(
    ctx: _ViewContext,
    viz_settings: dict[str, Any],
    drawn: _DrawnFigure,
    *,
    include_bundle: bool,
) -> None:
    """The Export subtab's panel, for the figure the plot stage drew."""
    inputs = ctx.inputs
    frames = inputs.frames
    canvas_width, canvas_height = ctx.trial.reading.canvas
    selected_participant, selected_trial, _ = ctx.selected

    filtered = export_ui.ExportPool(
        frames.combos,
        frames.words,
        frames.fixations,
        frames.raw_gaze if frames.raw_gaze is not None else pd.DataFrame(),
    )

    def figure_settings() -> dict[str, Any]:
        return _current_figure_config(
            selected_participant,
            selected_trial,
            canvas_width,
            canvas_height,
            x_field=viz_settings.get("x_field", "x"),
            y_field=viz_settings.get("y_field", "y"),
            figure_settings=build_figure_settings(
                viz_settings,
                effective_show_raw_gaze=bool(viz_settings.get("show_raw_gaze")),
            ),
            viz_settings=viz_settings,
            base_font_size=inputs.base_font_size,
            trial_raw_gaze=filtered.raw_gaze,
            font_family=inputs.font_family,
        )

    exported = drawn.exported()
    fig = drawn.fig if exported is None else exported

    def save() -> None:
        if ctx.compare.animate and drawn.replay is not None:
            _render_animation_export(
                drawn.replay, file_stem=drawn.file_stem or "replay"
            )
        elif fig is not None:
            _render_save_plot_button(
                fig,
                canvas_width=int(canvas_width),
                canvas_height=int(canvas_height),
                slug=drawn.save_slug,
                key_prefix="single",
                plot_key=drawn.plot_key,
            )

    reading = f"Participant {selected_participant} · Trial {selected_trial}"
    current = export_ui.CurrentFigure(
        figure=fig,
        animate=ctx.compare.animate,
        replay=drawn.replay,
        title=figure_alt(fig, reading) if fig is not None else reading,
        plot_id=_true_scale_plot_id(drawn.plot_key),
        settings_for=figure_settings,
        save=save,
        print_size=_print_size_setting,
    )
    editing = export_ui.render_current(current, filtered, viz_settings)
    if not include_bundle:
        ui_mode.render_export_pointer(st)
        return
    whole = export_ui.ExportPool(
        frames.combos_all,
        frames.words_all,
        frames.fixations_all,
        frames.raw_gaze_all if frames.raw_gaze_all is not None else filtered.raw_gaze,
    )

    def spec_for() -> export_ui.BundleSpec:
        settings = export_ui.bundle_figure_settings(
            viz_settings,
            line_spacing=inputs.line_spacing,
            scale_text_to_boxes=inputs.scale_text_to_boxes,
        )
        return export_ui.BundleSpec(
            canvas_width=int(canvas_width),
            canvas_height=int(canvas_height),
            base_font_size=int(inputs.base_font_size),
            font_family=inputs.font_family,
            x_field=viz_settings["x_field"],
            y_field=viz_settings["y_field"],
            figure_settings=settings,
            metadata=export_ui.bundle_metadata(settings),
            color_categories=_dataset_color_categories(
                settings.get("color_by"), whole.fixations
            ),
            stimulus_image_resolver=_reading_stimulus_image,
            replay_settings=export_ui.bundle_replay_settings(viz_settings),
        )

    export_ui.render_bundle(
        filtered,
        whole,
        editing=editing,
        animate=ctx.compare.animate,
        selected=(selected_participant, selected_trial),
        spec_for=spec_for,
    )


def render_single_trial_tab(
    words_filtered: pd.DataFrame,
    fixations_filtered: pd.DataFrame,
    combos: pd.DataFrame,
    *,
    canvas_width: int,
    canvas_height: int,
    base_font_size: int,
    font_family: str,
    raw_gaze: pd.DataFrame | None = None,
    line_spacing: float = DEFAULT_LINE_SPACING,
    scale_text_to_boxes: bool = True,
    combos_all: pd.DataFrame | None = None,
    words_all: pd.DataFrame | None = None,
    fixations_all: pd.DataFrame | None = None,
    raw_gaze_all: pd.DataFrame | None = None,
    share_renderer: Callable[[bool], None] | None = None,
    # Renders the data-source picker into the picker row's first cell.
    # Passed by ``app.main`` (which owns the source list + wizard hooks).
    data_source_renderer: Callable[[DeltaGenerator], None] | None = None,
    canvas_renderer: Callable[[Any], None] | None = None,
    render_position_actions: Callable[[], None],
    on_reading_selected: Callable[[bool], None] | None = None,
) -> None:
    """Render the main Scanpath Visualization screen (static + animated).

    Layout, with the plot and its panels beside the full-height controls:

    1. A compact **selection bar** above the plot — the dataset picker, the
       trial picker and a filter popover on one row, with the trial's
       experiment-condition chips below it (the trial's "what am I looking at"
       at a glance).
    2. A **plot + right rail** split: the scanpath plot on the left, and a control
       rail on the right carrying the **view modes** (Animate / Compare) and the
       **visualization controls** (``controls.render_plot_controls``, rendered
       here with ``host=``).
    3. A plot-width **subtab bar** directly below it: 📝 Annotations ·
       📄 Stimulus & context · 🔬 Comparisons · 📤 Export · 🔗 Share. Export
       (``_render_export_panel``) holds the current figure and the bulk export;
       Share builds the deep link via ``share_renderer`` (passed by
       ``app.main``) and is **Link · Code · File** — File is the settings file.
       The dataset inspection lives on the 🗂️ Data page.

    ``combos_all`` / ``words_all`` / ``fixations_all`` are the unfiltered frames
    the Export subtab's bulk section uses for its "whole dataset" scope; they
    fall back to the filtered frames when not supplied.
    """
    if combos_all is None:
        combos_all = combos
    if words_all is None:
        words_all = words_filtered
    if fixations_all is None:
        fixations_all = fixations_filtered
    inputs = _TabInputs(
        _ViewFrames(
            words_filtered,
            fixations_filtered,
            combos,
            raw_gaze,
            words_all,
            fixations_all,
            combos_all,
            raw_gaze_all,
        ),
        dataset_canvas=(int(canvas_width), int(canvas_height)),
        base_font_size=base_font_size,
        font_family=font_family,
        line_spacing=line_spacing,
        scale_text_to_boxes=scale_text_to_boxes,
        share_renderer=share_renderer,
        data_source_renderer=data_source_renderer,
        canvas_renderer=canvas_renderer,
        render_position_actions=render_position_actions,
    )
    selection = _render_selection(inputs)
    selected_participant, selected_trial, selected_text = selection.reading
    if not (selected_participant and selected_trial):
        if on_reading_selected is not None:
            on_reading_selected(False)
        return

    # Remember the resolved selection so the Share subtab can build a deep link
    # back to exactly this trial (`url_state._build_share_query` reads it).
    st.session_state["_share_selection"] = {
        "participant_id": selected_participant,
        "trial_id": selected_trial,
    }

    reading_a = _resolve_reading_a(
        inputs.frames,
        (selected_participant, selected_trial),
        (selection.layout.plot_notes_slot, selection.screen_cells.get("a")),
        (canvas_width, canvas_height),
    )
    if reading_a is None:
        return
    selected = (selected_participant, selected_trial, selected_text)
    trial = _trial_facts(reading_a, on_reading_selected)
    ctx = _ViewContext(
        inputs,
        selection,
        selected,
        trial,
        _resolve_compare(inputs, selection, selected, trial),
    )
    data_panel.pick_requested_word(_panel_scope(ctx), reading_a.words)
    rail = _render_view_rail(ctx)
    _render_hidden_settings_note(ctx, rail.viz_settings)
    figure = _plan_figure(ctx, rail)
    if figure is None:
        return
    _render_view_chips(ctx)
    _publish_view_snippet(ctx, rail, figure)
    _render_view_anim_info(ctx, rail, figure)
    drawn = _draw_view_figure(ctx, rail, figure)
    _render_view_data_panel(ctx, figure)
    _render_view_subtabs(ctx, rail.viz_settings, drawn)


def _comparison_image_b(
    settings: FigureSettings,
    viz_settings: dict[str, Any],
    compare_meta: dict[str, Any] | None,
    *,
    same_page: bool,
) -> dict[str, Any]:
    """B's own stimulus page for a split comparison's B panel.

    Resolved from B's own trial and screen — never inherited from A because the
    two readings share a dataset, which says nothing about whether they share a
    page. A B without an image of its own gets none, so its panel stays blank
    rather than showing A's page.

    The one shared image is an **uploaded** one, and only on ``same_page`` — B
    reads the same text on the same screen of the same dataset as A. An upload
    stands in for A's page (it is stretched over A's screen), so it is B's page
    exactly then. Otherwise B shows its own dataset image, or none.

    The manual nudge (offset / scale) corrects one dataset's coordinate frame
    against its images, so it applies to a same-dataset B and not to another
    dataset's.
    """
    none = {
        "stimulus_image_b": None,
        "stimulus_image_size_b": None,
        "stimulus_image_origin_b": None,
    }
    layer_on = bool(viz_settings.get("show_stimulus_image")) or (
        settings.stimulus_image is not None
    )
    if not compare_meta or not layer_on:
        return none
    if viz_settings.get("stimulus_image_upload_uri") and same_page:
        if settings.stimulus_image is None:
            return none
        return {
            "stimulus_image_b": settings.stimulus_image,
            "stimulus_image_size_b": settings.stimulus_image_size,
            "stimulus_image_origin_b": settings.stimulus_image_origin,
        }
    dataset = compare_meta.get("dataset")
    own = _reading_stimulus_image(
        compare_meta.get("words", pd.DataFrame()),
        compare_meta.get("fixations", pd.DataFrame()),
        source=dataset,
    )
    if own is None:
        return none
    path, size, origin = place_stimulus_image(own, {} if dataset else viz_settings)
    return {
        "stimulus_image_b": path,
        "stimulus_image_size_b": size,
        "stimulus_image_origin_b": origin,
    }


def _page_under_text_b(
    settings: FigureSettings,
    viz_settings: dict[str, Any],
    compare_meta: dict[str, Any] | None,
) -> dict[str, Any]:
    """The page an overlay or co-animation draws under B's text
    (``compare_stimulus="b"``): B's own, nudged as `_comparison_image_b`
    nudges it, or none. Never A's, which is a picture of another text; an
    uploaded image is the user's explicit choice and stays, as an explicit
    ``stimulus_image`` does in `api.compare_scanpaths`."""
    if viz_settings.get("stimulus_image_upload_uri"):
        return {}
    image_b = _comparison_image_b(settings, viz_settings, compare_meta, same_page=False)
    return {key.removesuffix("_b"): value for key, value in image_b.items()}


def _own_page_b(
    viz_settings: dict[str, Any], compare_meta: dict[str, Any] | None
) -> tuple[str, tuple[int, int], tuple[float, float]] | None:
    """B's own page, unmoved — what `api` would place for it — or ``None``
    while the layer is off, or when B comes from a second dataset: the snippet
    loads that one's tables from placeholders, which hold no page to find
    again, so B's page keeps its path there."""
    if (
        not compare_meta
        or compare_meta.get("dataset")
        or not viz_settings.get("show_stimulus_image")
    ):
        return None
    return _reading_stimulus_image(
        compare_meta.get("words", pd.DataFrame()),
        compare_meta.get("fixations", pd.DataFrame()),
        source=compare_meta.get("dataset"),
    )


@dataclass(frozen=True, eq=False)
class _ComparisonInput:
    """The readings a comparison figure draws: the merged frames, A's and B's
    ids, B's meta and C's and D's."""

    combos: pd.DataFrame
    words: pd.DataFrame
    fixations: pd.DataFrame
    #: A's participant, trial and text.
    selected: tuple[str, str, str | None]
    #: B's participant and trial, as its own dataset names them.
    compare: tuple[str, str]
    compare_meta: dict[str, Any] | None
    #: The id B's rows carry in the merged frames.
    figure_participant_b: str | None
    extra_metas: Sequence[dict[str, Any]]

    @property
    def cross_dataset(self) -> bool:
        """B came from another dataset."""
        return bool(self.compare_meta and self.compare_meta.get("dataset"))

    @property
    def text_field(self) -> str:
        """The ``combos`` column naming each trial's text."""
        return (
            "unique_text_id" if "unique_text_id" in self.combos.columns else "text_id"
        )


@dataclass(frozen=True, eq=False)
class _ComparisonView:
    """How the comparison is drawn: its settings, layout and stimulus, the
    metrics two datasets share, the screens' note, and its samples."""

    settings: FigureSettings
    viz_settings: dict[str, Any]
    layout: str
    compare_stimulus: str
    shared_numeric: frozenset[str] | None
    setup_note: str
    download_name: str
    raw_gaze: pd.DataFrame | None


class _ComparisonLabels(NamedTuple):
    """Each reading's label in the figure, and the text and dataset names the
    labels and notes read."""

    primary: str
    compare: str
    extras: list[str]
    primary_text_id: str | None
    compare_text_id: str | None
    dataset_b: str
    frame_participant_b: str


def _primary_row_thunk(
    primary_combo_row: Callable[[], dict[str, Any] | None] | None,
    combos: pd.DataFrame,
    participant: str,
    trial: str,
) -> Callable[[], dict[str, Any] | None]:
    """A's ``combos`` row: the caller's memo when there is one, else masked
    here on the first call only."""
    _local_memo: list[Any] = []

    def _primary_row() -> dict[str, Any] | None:
        if primary_combo_row is not None:
            return primary_combo_row()
        if not _local_memo:
            _local_memo.append(_combo_row(combos, participant, trial))
        return _local_memo[0]

    return _primary_row


def _combo_text_id(
    inp: _ComparisonInput, participant_id: str, trial_id: str
) -> str | None:
    """A trial's text id, looked up in A's ``combos``."""
    row = _combo_row(inp.combos, participant_id, trial_id)
    value = None if row is None else row.get(inp.text_field)
    return None if value is None else str(value)


def _comparison_labels(
    inp: _ComparisonInput, primary_row: Callable[[], dict[str, Any] | None]
) -> _ComparisonLabels:
    """Each reading's label, from its label pattern when it has one, else
    named by its trial and text; published for the snippet."""
    selected_participant, selected_trial, selected_text = inp.selected
    compare_participant, compare_trial = inp.compare
    compare_meta = inp.compare_meta
    cross_dataset = inp.cross_dataset
    words_filtered, fixations_filtered = inp.words, inp.fixations
    label_pool: set[str] = set()
    primary_text_id = selected_text
    if not primary_text_id:
        row = primary_row()
        value = None if row is None else row.get(inp.text_field)
        primary_text_id = None if value is None else str(value)
    compare_text_id = (
        cast("dict[str, Any]", compare_meta).get("text_id")
        if cross_dataset
        else _combo_text_id(inp, compare_participant, compare_trial)
    )
    primary_label = friendly_trial_label(
        selected_participant, selected_trial, primary_text_id, label_pool
    )
    dataset_b = _compare_dataset_name(compare_meta)
    frame_participant_b = inp.figure_participant_b or compare_participant
    compare_label = friendly_trial_label(
        compare_participant,
        compare_trial,
        compare_text_id,
        label_pool,
        prefix=f"{dataset_b}{_COMPARE_DATASET_SEP}" if cross_dataset else "",
    )
    # An explicit cmp{idx}_label_pattern overrides the auto label above.
    if st.session_state.get("cmp0_label_pattern"):
        primary_label = _resolve_compare_label(
            0,
            selected_participant,
            selected_trial,
            comparison_rows(words_filtered, 0, (selected_participant, selected_trial)),
            comparison_rows(
                fixations_filtered, 0, (selected_participant, selected_trial)
            ),
            dataset_name=current_dataset_name(),
        )
    if st.session_state.get("cmp1_label_pattern"):
        compare_label = _resolve_compare_label(
            1,
            compare_participant,
            compare_trial,
            comparison_rows(words_filtered, 1, (frame_participant_b, compare_trial)),
            comparison_rows(
                fixations_filtered, 1, (frame_participant_b, compare_trial)
            ),
            dataset_name=dataset_b,
        )

    _amend_snippet_compare_labels((primary_label, compare_label))
    extra_labels: list[str] = [
        _resolve_compare_label(
            _extra_index(meta),
            meta["raw_participant"],
            meta["trial"],
            meta["words"],
            meta["fixations"],
            dataset_name=_compare_dataset_name(meta),
        )
        if st.session_state.get(f"cmp{_extra_index(meta)}_label_pattern")
        else friendly_trial_label(
            meta["raw_participant"],
            meta["trial"],
            meta.get("text_id")
            or _combo_text_id(inp, str(meta["raw_participant"]), str(meta["trial"])),
            label_pool,
            prefix=f"{_dataset_label(meta['dataset'])}{_COMPARE_DATASET_SEP}"
            if meta.get("dataset")
            else "",
        )
        for meta in inp.extra_metas
    ]
    _amend_snippet_extra_labels(inp.extra_metas, extra_labels)
    return _ComparisonLabels(
        primary_label,
        compare_label,
        extra_labels,
        primary_text_id,
        compare_text_id,
        dataset_b,
        frame_participant_b,
    )


class _ComparisonOverrides(NamedTuple):
    """The comparison's settings over the view's, the metric a cross-dataset
    pair dropped, and A's and B's canvases."""

    overrides: dict[str, Any]
    dropped_metric: str | None
    canvas_a: tuple[int, int]
    canvas_b: tuple[int, ...] | None


def _comparison_overrides(
    inp: _ComparisonInput, view: _ComparisonView, labels: _ComparisonLabels
) -> _ComparisonOverrides:
    """The settings the comparison draws with over the view's: its labels,
    layout, styles, B's screen and page, and C's and D's."""
    settings, viz_settings = view.settings, view.viz_settings
    compare_meta = inp.compare_meta
    overrides: dict[str, Any] = dict(
        trial_labels=(labels.primary, labels.compare, *labels.extras),
        layout=view.layout,
        compare_stimulus=view.compare_stimulus,
        style_a=viz_settings.get("compare_style_a"),
        style_b=viz_settings.get("compare_style_b"),
        show_legend=viz_settings.get("show_compare_legend", True),
        # Comparison retains its count-vs-duration spelling; the static builder
        # translates "counts" to None internally.
        heatmap_metric=viz_settings.get("heatmap_metric", "duration_ms"),
    )
    dropped_metric = None
    canvas_a = (int(settings.canvas_width), int(settings.canvas_height))
    # B's panel is drawn to B's own screen — its selected screen's canvas,
    # else its dataset's (`_build_compare_meta`). Only the split layouts read
    # it; a screen-axis overlay of two different screens never gets here (the
    # caller resolves it to a split layout), and that holds within one dataset
    # as much as across two. A reading-chart overlay may, and draws no canvas.
    canvas_b = (compare_meta or {}).get("canvas")
    canvas_b = tuple(int(v) for v in canvas_b) if canvas_b is not None else None
    # Always stated, as `api.compare_scanpaths` states it: with no `canvas_b`
    # the builder hands B's panel A's stimulus image, and dataset identity is
    # no reason to think B read A's page. B's own image is resolved next.
    overrides["canvas_b"] = canvas_b or canvas_a
    _apply_comparison_pages(overrides, inp, view, labels)
    if inp.cross_dataset or view.shared_numeric is not None:
        dropped_metric = _drop_unshared_metrics(
            overrides, settings, view.shared_numeric
        )
    if inp.extra_metas:
        overrides["canvases_extra"] = tuple(
            tuple(int(v) for v in meta["canvas"])
            if meta.get("canvas") is not None
            else canvas_a
            for meta in inp.extra_metas
        )
        overrides["styles_extra"] = tuple(
            _extra_style(viz_settings.get("compare_styles_extra"), meta)
            for meta in inp.extra_metas
        )
    return _ComparisonOverrides(overrides, dropped_metric, canvas_a, canvas_b)


def _apply_comparison_pages(
    overrides: dict[str, Any],
    inp: _ComparisonInput,
    view: _ComparisonView,
    labels: _ComparisonLabels,
) -> None:
    """B's own stimulus page, under B's panel of a split layout or under the
    overlay's text when that text is B's."""
    settings, viz_settings = view.settings, view.viz_settings
    compare_meta = inp.compare_meta
    selected_participant, selected_trial, _ = inp.selected
    primary_text_id = labels.primary_text_id
    own_b = _own_page_b(viz_settings, compare_meta)
    if view.layout in {"side_by_side", "stacked"}:
        a_words = comparison_rows(inp.words, 0, (selected_participant, selected_trial))
        b_words = (compare_meta or {}).get("words", pd.DataFrame())
        # B's panel over B's page. Only a split layout draws that slot, so an
        # overlay leaves it empty rather than carry (and quote) a page it hides.
        overrides.update(
            _comparison_image_b(
                settings,
                viz_settings,
                compare_meta,
                same_page=(
                    not inp.cross_dataset
                    and primary_text_id is not None
                    and primary_text_id == labels.compare_text_id
                    and _first_str(a_words, SCREEN_ID) == _first_str(b_words, SCREEN_ID)
                    and overlay.mismatch([(a_words, None), (b_words, None)]) is None
                ),
            )
        )
        _amend_snippet_own_pages({"_b": own_b})
    elif view.compare_stimulus == "b":
        # One page under the overlay's one stimulus layer — B's, since
        # B's text is the one drawn.
        overrides.update(_page_under_text_b(settings, viz_settings, compare_meta))
        _amend_snippet_own_pages({"": own_b})


def _drop_unshared_metrics(
    overrides: dict[str, Any],
    settings: FigureSettings,
    shared_numeric: frozenset[str] | None,
) -> str | None:
    """Drop the colour and heatmap metrics only one dataset ships from a
    cross-dataset comparison; returns the last one dropped."""
    # A metric only one corpus ships would colour one panel and blank
    # the other. Fall back for *this render* — the stored choice is left
    # alone, so a same-dataset pair gets it straight back — and name what
    # was dropped rather than showing half a figure.
    dropped_metric = None

    def _unshared(value: object) -> bool:
        return (
            shared_numeric is not None
            and isinstance(value, str)
            and value not in _CROSS_DATASET_SAFE_METRICS
            and value not in shared_numeric
        )

    if _unshared(settings.color_by):
        dropped_metric = str(settings.color_by)
        overrides["color_by"] = None
    if _unshared(overrides["heatmap_metric"]):
        dropped_metric = str(overrides["heatmap_metric"])
        overrides["heatmap_metric"] = "duration_ms"
    return dropped_metric


def _render_comparison_notes(
    inp: _ComparisonInput,
    view: _ComparisonView,
    resolved: _ComparisonOverrides,
) -> None:
    """What was drawn when a reading lacks fixations or a shared metric."""
    compare_meta = inp.compare_meta
    if compare_meta is not None and compare_meta["fixations"].empty:
        _render_b_drawn_note(compare_meta, view.raw_gaze)
    _render_screen_sizes_note(inp, view, resolved)
    if resolved.dropped_metric:
        st.caption(
            f"{ICONS['warning']} **{active_all(st.session_state).field_label(resolved.dropped_metric)}** "
            "isn't in every dataset, so this comparison is drawn without it. "
            "Your choice is kept for same-dataset comparisons."
        )


def _render_b_drawn_note(
    compare_meta: dict[str, Any], raw_gaze: pd.DataFrame | None
) -> None:
    """Say what the figure draws of a B without fixations."""
    # B's reading is listed because its words or samples have it; the
    # note names what of it the figure draws.
    drawn = [
        name
        for name, shown in (
            ("word boxes", not compare_meta["words"].empty),
            (
                "samples",
                raw_gaze is not None and not compare_meta["raw_gaze"].empty,
            ),
        )
        if shown
    ]
    st.caption(
        f"{ICONS['info']} Scanpath B has no fixations on this "
        f"{'screen' if compare_meta.get('screen_id') else 'trial'}, so "
        + (
            f"only its {' and '.join(drawn)} are drawn."
            if drawn
            else "nothing of it is drawn."
        )
    )


def _render_screen_sizes_note(
    inp: _ComparisonInput, view: _ComparisonView, resolved: _ComparisonOverrides
) -> None:
    """Name both screens under a screen-axis comparison of two datasets, or
    of two screen sizes in one."""
    settings, setup_note = view.settings, view.setup_note
    canvas_a, canvas_b = resolved.canvas_a, resolved.canvas_b
    if (settings.x_field, settings.y_field) != ("x", "y"):
        return
    # A caution can come from C or D even when A and B share a dataset.
    if view.layout == "overlay" and setup_note:
        st.warning(setup_note, icon=ICONS["warning"])
    if inp.cross_dataset:
        # The one thing a cross-dataset figure must never be is silent
        # about its own geometry. Each panel is true-to-scale on its *own*
        # monitor, so a box twice the size of the one beside it may be the same
        # physical size — naming both screens is what keeps that readable.
        active = md_literal(current_dataset_name() or "this dataset")
        other = md_literal(_compare_dataset_name(inp.compare_meta))
        if canvas_b is None:
            canvas_b = canvas_a
        if view.layout == "overlay":
            # A cross-dataset pair only reaches the overlay on equal
            # canvases, so the caption states the ground it stands on. When
            # `setup_note` is non-empty the canvases matched but at least one
            # corpus never *recorded* a screen — the overlay is still drawn (the
            # user usually knows the two displays matched even when the data
            # can't say so), and the caveat is raised to a warning rather than
            # buried in the caption, because it qualifies what the figure means.
            st.caption(
                f"Overlaying {active} and {other}, both at "
                f"{canvas_a[0]}×{canvas_a[1]}. Positions are compared in screen "
                "pixels, without rescaling."
            )
        elif tuple(canvas_a) != tuple(canvas_b):
            st.caption(
                "Each panel is drawn at its dataset's screen size: "
                f"{active} {canvas_a[0]}×{canvas_a[1]}, "
                f"{other} {canvas_b[0]}×{canvas_b[1]}. "
                "Sizes are not comparable across panels."
                + (f" {setup_note}" if setup_note else "")
            )
        else:
            st.caption(
                f"Comparing {active} and {other} on "
                f"{canvas_a[0]}×{canvas_a[1]} canvases."
                + (f" {setup_note}" if setup_note else "")
            )
    elif canvas_b is not None and canvas_b != canvas_a:
        # One dataset, two screen sizes: each panel is drawn to its own screen,
        # and `setup_note` says why an Overlay could not be drawn.
        st.caption(
            "Each panel is drawn at its trial's screen size: "
            f"A {canvas_a[0]}×{canvas_a[1]}, B {canvas_b[0]}×{canvas_b[1]}. "
            "Sizes are not comparable across panels."
            + (f" {setup_note}" if setup_note else "")
        )
    elif view.layout != "overlay" and setup_note:
        st.caption(setup_note)


def _render_comparison_figure(
    combos: pd.DataFrame,
    words_filtered: pd.DataFrame,
    fixations_filtered: pd.DataFrame,
    selected_participant: str,
    selected_trial: str,
    *,
    selected_text: str | None,
    compare_participant: str,
    compare_trial: str,
    settings: FigureSettings,
    viz_settings: dict[str, Any],
    layout: str = "overlay",
    compare_stimulus: str = "both",
    compare_meta: dict[str, Any] | None = None,
    shared_numeric: frozenset[str] | None = None,
    setup_note: str = "",
    primary_combo_row: Callable[[], dict[str, Any] | None] | None = None,
    download_name: str = "scanpath",
    figure_participant_b: str | None = None,
    raw_gaze: pd.DataFrame | None = None,
    extra_metas: Sequence[dict[str, Any]] = (),
) -> go.Figure:
    """Render comparison figure for two trials, or up to four with
    ``extra_metas`` (`_render_compare_extras`, merged into the frames by
    `_merged_compare_frames`).

    ``raw_gaze`` is both readings' samples, keyed like the merged
    frames, or ``None`` when the layer is off or neither reading has any.

    ``figure_participant_b`` is the id B's rows carry in the merged
    frames. Prepared comparisons select by slot even when multiple paths
    have the same reader name and trial ID.

    ``fixations_filtered`` carries both scanpaths, already resolved by the
    caller: each scanpath's own fixation-index window is applied upstream, and
    A's never cuts B — a window sized to A's own fixation count must never
    silently truncate a B with more fixations than A. Shared visual choices,
    canvas geometry, and the stimulus image arrive in ``settings``.

    ``fixations_filtered`` may already carry drift-corrected ``y`` values —
    correction happens once, upstream of the render-mode split.

    When ``compare_meta`` names a ``dataset``, B came from a different
    corpus. Its text id then comes from ``compare_meta`` rather than a lookup in
    A's ``combos`` (which cannot know a foreign trial), B's panel is drawn to B's
    own monitor (``canvas_b``), and a caption below the figure says so —
    panel sizes are not comparable when the two screens differ. ``shared_numeric``
    is the metric intersection of the two corpora; a ``color_by`` absent from one
    side would colour one panel and blank the other, so it is dropped with a note.

    ``setup_note`` is `experimental_setup.setups_comparable`'s
    sentence about the two screens — either why the pair could not be overlaid
    (plus, when an Overlay was asked for, that it is shown side by side instead
    — the caller's sentence), or, on an overlay that *was* allowed, the
    caveat that the matching canvas is a shared default rather than a recorded
    screen. Empty when neither applies.
    It surfaces where the user is looking (a warning under an overlay, appended
    to the caption under a split layout) rather than only in the rail's
    popover.

    ``primary_combo_row`` is the caller's memoized thunk for A's `combos` row
    (built by `_combo_row_thunk`) — passed in rather than
    re-masked here, so the scan runs at most once per rerun. It is optional only
    so this function stays callable on its own; without it the row is masked
    locally."""
    inp = _ComparisonInput(
        combos,
        words_filtered,
        fixations_filtered,
        (selected_participant, selected_trial, selected_text),
        (compare_participant, compare_trial),
        compare_meta,
        figure_participant_b,
        extra_metas,
    )
    view = _ComparisonView(
        settings,
        viz_settings,
        layout,
        compare_stimulus,
        shared_numeric,
        setup_note,
        download_name,
        raw_gaze,
    )
    # A's row, from the caller's memo when there is one: both of this
    # function's consumers — A's text id and `_apply_title_caption` at the
    # end — read the same row. B's row is a different trial and is
    # looked up.
    primary_row = _primary_row_thunk(
        primary_combo_row, combos, selected_participant, selected_trial
    )
    labels = _comparison_labels(inp, primary_row)
    resolved = _comparison_overrides(inp, view, labels)
    comparison_settings = settings.with_overrides(**resolved.overrides)
    _amend_snippet_settings(comparison_settings)
    trials = (
        (selected_participant, selected_trial),
        (labels.frame_participant_b, compare_trial),
        *((meta["participant"], meta["trial"]) for meta in extra_metas),
    )
    fig_compare = _cached_comparison_figure(
        words_filtered,
        fixations_filtered,
        trials,
        comparison_settings,
        raw_gaze,
        fig_key=_comparison_figure_key(
            words_filtered, fixations_filtered, comparison_settings, raw_gaze, trials
        ),
    )
    add_illustration_label(
        fig_compare,
        viz_settings.get("illustration_reasons"),
        text=viz_settings.get("illustration_text", ""),
    )
    _apply_preprocessing_caption(fig_compare, selected_participant, selected_trial)
    _apply_title_caption(
        fig_compare,
        viz_settings,
        comparison_rows(words_filtered, 0, (selected_participant, selected_trial)),
        comparison_rows(fixations_filtered, 0, (selected_participant, selected_trial)),
        selected_participant,
        trial=selected_trial,
        combo_row=primary_row,
        # Two readings in one figure, so `{dataset_name_b}` and friends
        # have a value to resolve against.
        compare_row={
            "dataset_name": labels.dataset_b,
            "participant_id": compare_participant,
            "trial_id": compare_trial,
            "text_id": labels.compare_text_id,
        },
    )
    render_true_scale_chart(
        fig_compare, key="compare", download_name=download_name, fit_window=True
    )
    # In a container hidden like the menu (`context_menu_*`), so nothing under
    # the figure gains a gap.
    context_menu.render(
        st.container(key=f"{COMPARE_FIGURE_MENU_KEY}_host"),
        [
            compare_figure_menu(
                drawn_b=compare_meta is not None,
                drawn_extras=[
                    (meta["participant"], meta["trial"]) for meta in extra_metas
                ],
            )
        ],
        key=COMPARE_FIGURE_MENU_KEY,
    )
    _render_comparison_notes(inp, view, resolved)
    if note := _off_words_note(
        fig_compare,
        settings,
        (
            _DrawnReading(
                comparison_rows(words_filtered, slot, trial),
                comparison_rows(fixations_filtered, slot, trial),
                None if raw_gaze is None else comparison_rows(raw_gaze, slot, trial),
            )
            for slot, trial in enumerate(trials)
        ),
    ):
        st.caption(note)
    return fig_compare
