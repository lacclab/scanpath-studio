from __future__ import annotations

import hashlib
import html
import math
from collections.abc import (
    Callable,
    Collection,
    Generator,
    Iterable,
    Mapping,
    MutableMapping,
    Sequence,
)
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, replace
from functools import partial
from typing import (
    TYPE_CHECKING,
    Any,
    Literal,
    NamedTuple,
    cast,
)

import numpy as np
import pandas as pd
import streamlit as st
from plotly.colors import get_colorscale
from streamlit.errors import StreamlitAPIException

from ..analysis.alignment import OPTIONS as ALIGN_OPTIONS
from ..analysis.alignment import method_label as align_method_label
from ..analysis.measures import has_durations
from ..dataio import column_names as cn
from ..dataio.annotation_highlights import (
    annotated_with,
    readable_rules,
    word_highlight_drawn,
)
from ..dataio.annotations import known_item_tags
from ..dataio.data import (
    BLINK_COLUMNS,
    frame_fingerprint,
)
from ..dataio.item_annotations import (
    ANNOTATED_COLUMNS,
    FLAGGED_COLUMN,
    TAGS_COLUMN,
    WORDS,
    own_columns,
)
from ..figures import chart_axes as charts
from ..figures import presets, rail_settings
from ..figures.export import (
    DEFAULT_CAPTION_PATTERN,
    DEFAULT_TITLE_PATTERN,
    pattern_error,
    pattern_fields,
    render_pattern,
)
from ..figures.figure_fields import INDEX_LABEL_OPTIONS, choice, drawn_in
from ..figures.figure_fields import bounds as field_bounds
from ..figures.figure_fields import default as field_default
from ..figures.figure_mode import Mode
from ..figures.figure_style import (
    ANNOTATED_WORDS,
    BG_CHOICES,
    CAPTION_FONT_SIZE_BOUNDS,
    COLOR_BARS,
    COLORBAR_LENGTH_BOUNDS,
    COLORBAR_THICKNESS_BOUNDS,
    COLORSCALE_NOTES,
    COLORSCALES,
    COMPARE_FIXATION_OPACITY,
    COMPARE_SIDE_LETTERS,
    CROP_MARGIN_BOUNDS,
    CUSTOM_PALETTE,
    DEFAULT_BACKGROUND_COLOR,
    DEFAULT_CAPTION_COLOR,
    DEFAULT_CAPTION_FONT_SIZE,
    DEFAULT_COLORBAR_LENGTH,
    DEFAULT_COLORBAR_THICKNESS,
    DEFAULT_CROP_MARGIN_PX,
    DEFAULT_DURATION_SIZE_LEGEND,
    DEFAULT_FADE_OPACITY,
    DEFAULT_FIXATION_COLOR,
    DEFAULT_FIXATION_COLORSCALE,
    DEFAULT_FIXATION_GAP_MS,
    DEFAULT_FIXATION_HOVER_FIELDS,
    DEFAULT_FIXATION_OPACITY,
    DEFAULT_FIXATION_OUTLINE_COLOR,
    DEFAULT_FIXATION_OUTLINE_WIDTH,
    DEFAULT_FIXATION_SYMBOL,
    DEFAULT_FONT_COLOR,
    DEFAULT_GRID_FONT_SIZE,
    DEFAULT_GROW_START,
    DEFAULT_HEATMAP_COLORSCALE,
    DEFAULT_HEATMAP_OPACITY,
    DEFAULT_HEATMAP_SIGMA_PX,
    DEFAULT_LINE_SPACING,
    DEFAULT_MARKER_DURATION_RANGE,
    DEFAULT_MARKER_SIZE_RANGE,
    DEFAULT_MARKER_SIZE_SCALE,
    DEFAULT_PALETTE,
    DEFAULT_PLOT_FRAME_COLOR,
    DEFAULT_SACCADE_ARROW_SIZE,
    DEFAULT_SACCADE_OPACITY,
    DEFAULT_SACCADE_WIDTH,
    DEFAULT_SNAP_POSITION,
    DEFAULT_SPOTLIGHT_SHADE,
    DEFAULT_SPOTLIGHT_SIZE,
    DEFAULT_TITLE_FONT_SIZE,
    DEFAULT_TRAIL_LENGTH,
    DEFAULT_WORD_HOVER_MEASURE,
    FIXATION_FLAG_CATEGORIES,
    FIXATION_FLAG_LOOKS,
    FIXATION_FLAG_MARKERS,
    FIXATION_FLAG_MODES,
    FIXATION_FLAG_THRESHOLD_BOUNDS,
    FIXATION_OUTLINE_WIDTH_BOUNDS,
    FIXATION_SYMBOLS,
    FONT_FAMILY,
    GRID_FONT_SIZE_BOUNDS,
    HEATMAP_OPACITY_BOUNDS,
    HEATMAP_SIGMA_BOUNDS,
    HIGHLIGHTED_TEXT_COLOR,
    LEGEND_ARRANGEMENT_LABELS,
    LEGEND_KIND_LABELS,
    LEGEND_KINDS,
    LEGEND_POSITION_LABELS,
    MARKER_DURATION_BOUNDS,
    MARKER_SIZE_SCALES,
    MAX_COMPARE_SCANPATHS,
    NO_SACCADE_TYPES,
    ORDER_FONT_SIZE_BOUNDS,
    PALETTES,
    RAW_GAZE_COLOR_MODES,
    SACCADE_ARROW_SIZE_BOUNDS,
    SACCADE_CLASS_COLORS,
    SACCADE_CLASS_EDITABLE,
    SACCADE_CLASS_LABELS,
    SACCADE_CLASS_ORDER,
    SACCADE_COLOR,
    SACCADE_COLOR_MODES,
    SACCADE_DASH_OPTIONS,
    SACCADE_DIRECTION_CLASSES,
    SACCADE_WIDTH_BOUNDS,
    SELECTED_WORD_STYLES,
    SNAP_POSITION_BOUNDS,
    STIMULUS_IMAGE_OFFSET_BOUNDS,
    TICK_STEP_BOUNDS,
    TITLE_FONT_SIZE_BOUNDS,
    UNIFORM_COLOR_FIELD,
    WORD_BOX_COLOR,
    WORD_BOX_FILL_COLOR,
    WORD_BOX_FILL_OPACITY,
    WORD_BOX_LINE_OPACITY,
    WORD_LABEL_COLOR,
    Y_TITLE_POSITIONS,
    background_state,
    compare_palette_color,
    default_word_hover_fields,
    palette_tile_key,
)
from ..figures.plots import highlighted_words
from ..figures.rail_settings import SELECTION_STYLES, resolved_background_color
from ..shared.constants import (
    DEMO_CHOICE,
    RAW_GAZE_LINK_FOR_KEY,
    RAW_GAZE_SEEDED_FOR_KEY,
    RAW_GAZE_SNAP_RESTORE_KEY,
    WORD_KEY,
    carries_recorded_saccades,
    drift_correction_enabled,
    upload_limit_mb,
)
from ..shared.documents import DocumentError
from ..shared.icons import ICONS, icons_to_html, md_literal, spoken
from ..shared.link_names import LINK_ALIASES, RENAMED_PARAMS, link_spellings
from ..shared.session_keys import (
    AUTO_REPLAY_FIXATIONS,
    COMPARE_EXTRA_COUNT,
    COMPARE_EXTRA_FIX_RANGES,
    COMPARE_EXTRA_SLOTS,
    COMPARE_IDENTITY_STATE_KEY,
    COMPARE_SOURCE_STATE_KEY,
    FIXATION_FLAG_TAGS,
    GLOBAL_FIXATION_INDEX_FONT_COLOR,
    GLOBAL_FIXATION_INDEX_FONT_SIZE,
    GLOBAL_FIXATION_INDEX_POSITION,
    GLOBAL_FIXATION_OPACITY,
    GLOBAL_SACCADE_OPACITY,
    HIGHLIGHT_TAGS,
    LEGEND_PARAMS,
    ORIGINAL_SCREEN_SHOWN,
    PARAM_LINK_DEFAULTS,
    SHARE_FLOAT_RANGE_PARAMS,
    SINGLE_ANIMATE,
    SINGLE_COMPARE_FIX_RANGE,
    SINGLE_COMPARE_TOGGLE,
    SINGLE_PLAYBACK_SPEED,
    URL_PRESET_PARAMS,
    compare_extra_key,
)
from ..shared.session_keys import DESIGN_PRESETS as _DESIGN_PRESETS_WIRE_KEY
from . import context_menu, dialogs, original_screen
from .crash_report import guarded
from .data_panel import select_aois
from .data_source import (
    ImageTarget,
    current_dataset_name,
    image_target,
    uploaded_stimulus,
)
from .fields import (
    LABEL_GAP,
    row_label,
)
from .phrases_ui import render_phrase
from .plot_navigation import detail_section, render_setting_finder
from .rail_form import (
    POPOVER_LABEL_W,
    RANGE_W,
    SLIDER_W,
    Form,
    current_form,
    drop_stale,
    drop_stale_multi,
    gated_help,
    plot_popover_on_change,
    popover_rows,
    rail_column_names,
    split_row,
    using_form,
)
from .ui_mode import (
    ADVANCED,
    advanced_only,
    current_mode,
    render_more_popover,
    simple_only,
    switch_to_full,
)
from .viz_history import Design, Edit, PlotHistory
from .widget_model import (
    ModelMenu,
    begin_widget_render,
    edit_model,
    retire_model_editor,
    shadow_key_missing,
    shadow_stem,
    shadow_widget_key,
)

if TYPE_CHECKING:
    from types import ModuleType

    from streamlit.delta_generator import DeltaGenerator
    from streamlit.elements.lib.mutable_expander_container import ExpanderContainer
    from streamlit.elements.lib.mutable_popover_container import PopoverContainer
    from streamlit.runtime.uploaded_file_manager import UploadedFile

    from ..dataio.data import FrameKey


# --- sliders you can also type an exact value into ----------------------------
# A slider is the right control for "sweep until it looks right", but it can't be
# set to a precise value — awkward when a figure has to match a spec (marker size
# 12, opacity 0.65, line width 1.5). These wrappers pair each slider with a
# number box.
#
# Each widget edits one plain setting. A scalar uses a slider and a number
# box; a range adds a box for each endpoint. Each widget reads back the model
# when a link, design, history action or sibling changes its value.
#
# In shadow mode (``value=``) neither is seeded: the slider and each box are
# drawn under `shadow_widget_key` names of their own, and each moves to a fresh
# key when the value changes without it — the boxes after a drag, the slider
# after a typed value — since Streamlit ignores a new ``value=`` under a key
# it already holds.


_INT_NUMBER_FORMATS = frozenset({"%d", "%u", "%i"})


def _number_box_format(fmt: str | None, *values: object) -> str | None:
    """Adapt a slider's ``format`` for the number box beside it.

    ``st.number_input`` renders a yellow "value below has type float, but format
    %d displays as integer" warning above itself when an integer format meets a
    float value — and the colour-range sliders pass float bounds on purpose (so a
    restored config clamps into another dataset's range) while wanting whole
    numbers on screen. ``"%.0f"`` shows the same digits without the warning.
    """
    if fmt in _INT_NUMBER_FORMATS and any(isinstance(v, float) for v in values):
        return "%.0f"
    return fmt


def _slider_columns(
    host: DeltaGenerator | Sequence[DeltaGenerator], weights: Sequence[float]
) -> Sequence[DeltaGenerator]:
    """A slider's columns: ``host`` split by ``weights``, or ``host`` itself when
    it is already the columns (`Form.row`'s, beside the slider's title)."""
    if isinstance(host, Sequence):
        return cast("Sequence[DeltaGenerator]", host)
    return split_row(host, *weights)


def numeric_slider(
    host: DeltaGenerator | Sequence[DeltaGenerator],
    label: str,
    *,
    key: str,
    min_value: float,
    max_value: float,
    step: float | None = None,
    slider_format: str | None = None,
    number_format: str | None = None,
    help: str | None = None,
    disabled: bool = False,
    on_change: Callable[..., None] | None = None,
    label_visibility: Literal["visible", "collapsed"] = "collapsed",
    value: float | None = None,
    editor: ModelMenu | None = None,
) -> None:
    """A single-value slider plus a number box bound to the same setting.

    ``host`` is the row's field, split ``slider | box`` (`SLIDER_W`), or those
    two columns already made. The box is narrow: it holds the number you type,
    so the CSS drops its +/- steppers and caps its width, and the slider keeps
    most of the line.

    ``number_format`` defaults to ``slider_format``; pass it separately when the
    slider's format carries a unit suffix (``"%.1f px"``), which ``number_input``
    does not accept.

    ``disabled`` greys BOTH halves without touching the canonical key —
    a disabled Streamlit widget still owns and keeps its value, so a mode toggle
    never rewrites a deep-linked / restored setting.
    """
    # Greyed while the layer is off.
    disabled, help = current_form().grey(disabled, help)
    num_key = f"{key}__num"
    if value is not None:
        # A shadow (`shadow_widget_key(seed=False)`): both halves take ``value``
        # as their own default and hand a change to ``on_change(new_value)``;
        # neither is seeded through session state (see `shadow_widget_key`).
        # The box is a shadow of its own, so it moves to a fresh key showing
        # the new value after a drag.
        num_key = shadow_widget_key(f"{shadow_stem(key)}__num", value, seed=False)

        def _from(widget_key: str) -> Callable[[], None]:
            def call() -> None:
                if shadow_key_missing(widget_key):
                    return
                if on_change is not None:
                    on_change(st.session_state[widget_key])

            return call

        slider_change, apply_num = _from(key), _from(num_key)
    else:
        editor = editor or ModelMenu(key, paired=True)
        slider_change = apply_num = on_change
    shown: dict[str, Any] = {} if value is None else {"value": value}
    slider_col, num_col = _slider_columns(host, SLIDER_W)
    slider = partial(editor.draw, slider_col.slider) if editor else slider_col.slider
    number = (
        partial(editor.draw, num_col.number_input, key=(key, "__num"))
        if editor
        else partial(num_col.number_input, key=num_key)
    )
    slider(
        label,
        min_value=min_value,
        max_value=max_value,
        step=step,
        format=slider_format,
        key=key,
        help=help,
        disabled=disabled,
        on_change=slider_change,
        label_visibility=label_visibility,
        **shown,
    )
    number(
        label,
        min_value=min_value,
        max_value=max_value,
        step=step,
        **shown,
        format=_number_box_format(
            number_format if number_format is not None else slider_format,
            min_value,
            max_value,
            step,
            st.session_state.get(key if editor else num_key),
        ),
        on_change=apply_num,
        label_visibility="collapsed",
        disabled=disabled,
    )


def _range_slider(
    host: DeltaGenerator | Sequence[DeltaGenerator],
    label: str,
    *,
    key: str,
    min_value: float,
    max_value: float,
    step: float | None = None,
    slider_format: str | None = None,
    number_format: str | None = None,
    help: str | None = None,
    disabled: bool = False,
    on_change: Callable[..., None] | None = None,
    number_bounds: tuple[Any, ...] | None = None,
    value: tuple[Any, ...] | None = None,
    owner: tuple[object, ...] | None = None,
) -> None:
    """A two-handle range slider plus min/max number boxes, all on one line.

    ``host`` is as in `numeric_slider`, split ``slider | min | max``
    (`RANGE_W`).

    ``value`` draws it as a shadow (`shadow_widget_key(seed=False)`), as in
    `numeric_slider`: all three take ``value`` as their own default, nothing is
    seeded through session state, and a change reaches ``on_change(new_range)``.

    ``number_bounds`` bounds the two number boxes when it differs from the
    slider's (``None`` on either side = unbounded); a typed value outside the
    slider's span is then the caller's to make room for on the next run, as
    `_render_color_range` does by widening the slider to the stored range.

    The boxes are deliberately small — they hold a number, not a sentence — so
    the slider still gets most of the row. A min typed above the max is swapped
    rather than rejected. ``disabled`` greys all three without changing the
    stored range.
    """
    # Greyed while the layer is off.
    disabled, help = current_form().grey(disabled, help)
    lo_key, hi_key = f"{key}__num_lo", f"{key}__num_hi"
    editor = ModelMenu(key, owner=owner, paired=True) if value is None else None
    slider_change = on_change
    defaults: dict[str, Any] = {key: {}, lo_key: {}, hi_key: {}}
    if value is not None:
        # Each box a shadow of its own endpoint, so a drag moves it to a fresh
        # key showing the new one.
        stem = shadow_stem(key)
        lo_key = shadow_widget_key(f"{stem}__num_lo", value[0], seed=False)
        hi_key = shadow_widget_key(f"{stem}__num_hi", value[1], seed=False)
        defaults = {
            key: {"value": tuple(value)},
            lo_key: {"value": value[0]},
            hi_key: {"value": value[1]},
        }

        def slider_change() -> None:
            if shadow_key_missing(key):
                return
            if on_change is not None:
                on_change(tuple(st.session_state[key]))

        def _apply() -> None:
            # A box not yet sent by the browser still shows its default.
            lo = st.session_state.get(lo_key, value[0])
            hi = st.session_state.get(hi_key, value[1])
            if on_change is not None:
                on_change((min(lo, hi), max(lo, hi)))

    else:
        _apply = on_change

    slider_col, lo_col, hi_col = _slider_columns(host, RANGE_W)
    slider = partial(editor.draw, slider_col.slider) if editor else slider_col.slider
    slider(
        label,
        min_value=min_value,
        max_value=max_value,
        step=step,
        format=slider_format,
        key=key,
        help=help,
        disabled=disabled,
        on_change=slider_change,
        label_visibility="collapsed",
        **defaults[key],
    )
    fmt = number_format if number_format is not None else slider_format
    num_min, num_max = (
        number_bounds if number_bounds is not None else (min_value, max_value)
    )
    for col, num_key, side in ((lo_col, lo_key, "min"), (hi_col, hi_key, "max")):
        number = (
            partial(
                editor.draw,
                col.number_input,
                key=(key, f"__num_{'lo' if side == 'min' else 'hi'}"),
            )
            if editor
            else partial(col.number_input, key=num_key)
        )
        number(
            f"{label} ({side})",
            min_value=num_min,
            max_value=num_max,
            step=step,
            format=_number_box_format(
                fmt,
                min_value,
                max_value,
                step,
                st.session_state.get(num_key, defaults[num_key].get("value")),
            ),
            on_change=_apply,
            label_visibility="collapsed",
            disabled=disabled,
            **defaults[num_key],
        )


# MIME by extension for a user-uploaded stimulus image → a `data:` URI the
# figure builders accept as `stimulus_image` (plots._image_to_data_uri passes a
# `data:` URI straight through).
_UPLOAD_IMAGE_MIME = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
}


def _uploaded_image_data_uri(
    uploaded: UploadedFile | None, target: ImageTarget | None
) -> str | None:
    """Base64 ``data:`` URI for a Streamlit ``UploadedFile`` image, or ``None``.

    Cached in session state keyed by the file's id so a multi-MB screenshot is
    encoded once, not on every rerun."""
    if uploaded is None:
        st.session_state.pop("_stimulus_image_upload_cache", None)
        return None
    import base64

    cache = st.session_state.get("_stimulus_image_upload_cache")
    if isinstance(cache, dict) and cache.get("id") == uploaded.file_id:
        return cast("str | None", cache.get("uri"))
    ext = (uploaded.name.rsplit(".", 1)[-1] if "." in uploaded.name else "").lower()
    mime = _UPLOAD_IMAGE_MIME.get(ext, "image/png")
    uri = f"data:{mime};base64," + base64.b64encode(uploaded.getvalue()).decode("ascii")
    st.session_state["_stimulus_image_upload_cache"] = {
        "id": uploaded.file_id,
        "uri": uri,
        "target": target,
    }
    return uri


# --- which rail controls actually apply in Animate / Compare ------------------
# One rail feeds the static, animation, and comparison renderers, but some layers
# do not exist in every mode. Each affected control therefore declares which
# render paths consume it. Unsupported controls stay visible but disabled so the
# reason is discoverable, and their stored values survive mode switches, deep
# links, and restored configs. Keep these gates in step with each field's
# views in `figure_fields.FIELDS`.


def _mode_gate(
    mode: Mode,
    *,
    in_animation: bool = True,
    in_compare: bool = True,
) -> tuple[bool, str]:
    """``(disabled, reason)`` for a control, given which paths honour it.

    ``in_animation`` / ``in_compare`` state whether the corresponding builder
    actually consumes the setting. The reason string is prefixed onto the
    control's ``help`` so the tooltip explains the greying instead of leaving
    the user guessing."""
    modes = []
    if mode.animates and not in_animation:
        modes.append("**Replay**")
    if mode.compares and not in_compare:
        modes.append("**Compare**")
    if not modes:
        return False, ""
    return True, (f"{ICONS['warning']} Not used in " + " / ".join(modes) + " mode.")


def _compared_have_durations(
    fixations: pd.DataFrame, compare_meta: Mapping[str, Any] | None
) -> bool:
    """Whether the drawn scanpaths all have durations: the heatmap of a pair
    counts fixations when either side has none, so one scale serves both."""
    if not has_durations(fixations):
        return False
    other = (compare_meta or {}).get("fixations")
    if not isinstance(other, pd.DataFrame) or other.empty:
        return True
    return has_durations(other)


# --- a layer's settings stay readable while the layer is off -----------------
# A layer's controls always render, so its ▾ is never an empty popover; while
# the layer is off they are greyed, because they change something nothing is
# drawing. Same rule as `_mode_gate`: disabling never rewrites the stored
# value, since a disabled Streamlit widget keeps its key.


@contextmanager
def _layer_off(
    label: str, *, off: bool, reason: str | None = None, caption: bool = True
) -> Generator[None]:
    """Grey every rail control rendered inside, while ``off`` (`Form.gate`).

    ``label`` names the layer's toggle, so the reason reads as an instruction
    ("Turn **👁️ Fixations** on…") rather than a bare refusal. In nested use the
    inner block's reason wins until it closes.
    ``reason`` replaces that instruction when switching the layer on would not
    help — a trial with no fixations for the layer to draw.
    ``caption=False`` greys without writing the reason again, where the section
    already said it once.
    """
    if not off:
        yield
        return
    text = reason or (
        f"{ICONS['warning']} **{label}** is off. Turn the layer on to change this."
    )
    with using_form(replace(current_form(), gate=text)):
        if caption:
            st.caption(text)
        yield


# Static defaults for the keyed visualization widgets that the settings-file
# restore (`url_state._restore_plot_config`) can set. Seeded into session_state
# so those widgets render WITHOUT a `value=`/`index=` argument — that keeps their
# key programmatically settable without Streamlit's "default value but also set
# via Session State API" warning. Data-dependent defaults (color-by / axis
# fields / sizing / canvas) are seeded locally where they're computed.
_VIZ_WIDGET_DEFAULTS = {
    # First-load layers default to the *core scanpath* only — fixations, saccades
    # and the reading text — so a new user lands on a legible picture instead of
    # seven stacked encodings. The bounding-box grid and the density heatmap are
    # analytical overlays, off by default and one click (or one design preset) away.
    "global_x_field": "x",
    "global_y_field": "y",
    "global_reverse_x_axis": False,
    "global_reverse_y_axis": False,
    # A chart axis's title (blank: the field's name) and ticks; a tick step
    # is None while Auto, and a range is absent until one is chosen.
    "global_show_x_axis_title": True,
    "global_show_y_axis_title": True,
    "global_x_axis_title": "",
    "global_y_axis_title": "",
    "global_y_axis_title_position": "side",
    "global_x_tick_suffix": "",
    "global_y_tick_suffix": "",
    "global_x_tick_step": None,
    "global_y_tick_step": None,
    "global_font_color": DEFAULT_FONT_COLOR,
    "global_show_word_boxes": False,
    "global_show_text": True,
    "global_redact_text": False,
    # The 📄 Stimulus section's own master switch — on by default, so a fresh
    # session shows the reading text (the image layer is off by default).
    "global_show_stimulus": True,
    "global_show_fixations": True,
    "global_show_fixation_index": False,
    "global_show_saccades": True,
    "global_show_saccade_arrows": False,
    "global_saccade_color": SACCADE_COLOR,
    "global_saccade_style": "Solid",
    "global_saccade_width": DEFAULT_SACCADE_WIDTH,
    # The saccade lines' and arrows' opacity — fully opaque by default.
    GLOBAL_SACCADE_OPACITY: DEFAULT_SACCADE_OPACITY,
    # Colour saccades uniformly, or by reading type (forward / skip /
    # refixation / return sweep / regression). "By type" splits the saccade trace
    # into one colour per class with a small legend; the five class colours are
    # each restorable, so seed them here.
    "global_saccade_color_mode": "One color",
    # Show the saccade-type colour key on the plot (default on). Optional,
    # like the other legends.
    "global_show_saccade_type_legend": True,
    "global_show_color_legend": True,
    "global_show_highlight_legend": True,
    # The fixed duration scale: one mapping of duration to marker size for every
    # figure (√ by default — area grows with duration). Configs and links saved
    # without it are read as "relative", so they still draw as saved.
    "global_marker_size_scale": DEFAULT_MARKER_SIZE_SCALE,
    "global_marker_size_range": DEFAULT_MARKER_SIZE_RANGE,
    "global_marker_duration_range": DEFAULT_MARKER_DURATION_RANGE,
    "global_color_by": UNIFORM_COLOR_FIELD,
    "global_show_duration_size_legend": DEFAULT_DURATION_SIZE_LEGEND,
    # 📐 Figure → Legends: where each legend sits (Auto = the builder's
    # own placement). Size None = the figure's own text size.
    **{
        f"global_legend_{kind}_{part}": default
        for kind in LEGEND_KINDS
        for part, default in (
            ("position", "auto"),
            ("arrangement", "auto"),
            ("size", None),
        )
    },
    "global_saccade_color_forward": SACCADE_CLASS_COLORS["forward"],
    "global_saccade_color_skip": SACCADE_CLASS_COLORS["skip"],
    "global_saccade_color_refixation": SACCADE_CLASS_COLORS["refixation"],
    "global_saccade_color_return_sweep": SACCADE_CLASS_COLORS["return_sweep"],
    "global_saccade_color_regression": SACCADE_CLASS_COLORS["regression"],
    # The saccade *filter* — which reading classes are drawn at all. The
    # same `measures.classify_saccades` split the colour mode above uses, applied
    # as visibility instead of hue ("show me only the regressions"). Default is
    # every class, which the figure builder treats as "no filter" and short-
    # circuits, so the common case pays nothing.
    "global_saccade_types": list(SACCADE_CLASS_ORDER),
    # "Linear reading" mode: draw saccades as upward arcs (`Arc`) instead of
    # straight connectors, and/or snap each fixation up or down onto its
    # text line, at a position on it in line heights.
    "global_saccade_render_mode": "Straight",
    # Draw the derived saccades (consecutive fixations) or the recorded ones.
    "global_saccade_source": "Derived",
    # Where on its saccade each direction arrow sits.
    "global_saccade_arrow_position": "Middle",
    "global_fixation_snap_to_line": False,
    "global_fixation_snap_position": DEFAULT_SNAP_POSITION,
    "global_illustration_label": "Auto",
    "global_illustration_text": "",
    # Autoplay the animated replay on load (default on). The toggle lives
    # in the Animate ⚙ Playback popover (tabs.render_single_trial_tab); the replay
    # player starts it at the configured speed (plots.animation_player_post_script).
    "global_autoplay": True,
    # The replay's current fixation grows over its duration; earlier ones fade.
    "global_gaze_history": "current",
    "global_gaze_trail_ms": 250,
    "global_gaze_hold": False,
    "global_gaze_fade": False,
    "global_highlight_current_word": False,
    "global_grow_fixations": False,
    "global_fade_fixations": False,
    "global_grow_start": DEFAULT_GROW_START,
    "global_fade_opacity": DEFAULT_FADE_OPACITY,
    # Only the last few fixations before the current one stay drawn.
    "global_trail_fixations": False,
    "global_trail_length": DEFAULT_TRAIL_LENGTH,
    # All but a circle round the current gaze is shaded.
    "global_gaze_spotlight": False,
    "global_spotlight_size": DEFAULT_SPOTLIGHT_SIZE,
    "global_spotlight_shade": DEFAULT_SPOTLIGHT_SHADE,
    # Whether a replay may estimate missing start times, and the pause it then
    # leaves between fixations no recorded one places.
    "global_estimate_onsets": False,
    "global_fixation_gap_ms": DEFAULT_FIXATION_GAP_MS,
    # The animation frame grid. Step = smoothness; max frames = the ceiling that
    # keeps a long reading's GIF/MP4 bounded (it coarsens the step, and the popover
    # says so).
    "global_anim_grid_step_ms": 100,
    "global_anim_max_frames": 360,
    # Fixation marker alpha. Default 0.7 so overlapping fixations show
    # through (the classic translucent scanpath look); drag to 1.0 for fully
    # opaque markers. `global_hollow_fixations` has no widget; it is kept so saved
    # configs / deep links that carry it still render hollow.
    GLOBAL_FIXATION_OPACITY: DEFAULT_FIXATION_OPACITY,
    "global_hollow_fixations": False,
    # The flat colour every fixation wears when "Color fixations by" is
    # "(uniform)" — the default, since marker size already encodes duration.
    "global_fixation_color": DEFAULT_FIXATION_COLOR,
    # Fixation marker shape. A second encoding channel that, unlike hue,
    # survives greyscale printing.
    "global_fixation_symbol": DEFAULT_FIXATION_SYMBOL,
    # The active colour palette. A preset, not a rendering mode — picking
    # one writes the individual colour keys below, so every per-element picker
    # still overrides it and every surface carries the resulting colours.
    "global_palette": DEFAULT_PALETTE,
    # In-place vertical drift-correction. "Off" = raw fixations; otherwise
    # one of alignment.ALGORITHMS (title-cased in the UI) snaps each fixation to
    # its assigned text line. `align_connectors` draws faint original→corrected
    # connector lines.
    "global_drift_correction": "Off",
    "global_drift_connectors": False,
    "global_highlight_text_color": HIGHLIGHTED_TEXT_COLOR,
    "global_show_heatmap": False,
    "global_heatmap_sigma_auto": True,
    "global_heatmap_sigma_px": DEFAULT_HEATMAP_SIGMA_PX,
    "global_show_raw_gaze": False,
    # Raw gaze's own style.
    "global_raw_gaze_color_mode": "By time",
    "global_raw_gaze_color": "#888888",
    "global_raw_gaze_marker_size": 4.0,
    "global_raw_gaze_opacity": 0.6,
    "global_show_raw_gaze_legend": False,
    # ⬚ Word boxes' own style.
    "global_word_box_color": WORD_BOX_COLOR,
    "global_word_box_line_opacity": WORD_BOX_LINE_OPACITY,
    "global_word_box_fill_color": WORD_BOX_FILL_COLOR,
    "global_word_box_fill_opacity": WORD_BOX_FILL_OPACITY,
    "global_show_stimulus_image": False,
    # Image-based stimuli. Opacity dims a busy stimulus image so the AOIs /
    # scanpath read over it (round-trips in Share / the settings file, since it also
    # applies to dataset images). A user-uploaded image (session-only — an uploaded
    # image can't ride a deep link) is stretched to fill the monitor; precise
    # crop placement is available via the CLI / headless API (stimulus_image_*).
    "global_stimulus_image_opacity": 1.0,
    # Manual image alignment — nudge the image origin (px) and scale its
    # size so it lines up with the text boxes / fixations when the data's frame
    # doesn't match the image. Applies to dataset + uploaded images alike.
    "global_stimulus_image_offset_x": 0.0,
    "global_stimulus_image_offset_y": 0.0,
    "global_stimulus_image_scale": 1.0,
    "global_heatmap_style": "Word boxes",
    "global_heatmap_metric": "duration_ms",
    # Heatmap colour-scaling. "Linear" maps colour straight to the value;
    # "Log" maps to log1p(value), compressing heavy-tailed dwell times so a few
    # very-hot words don't wash out the rest.
    "global_heatmap_norm": "Linear",
    "global_show_fixation_colorbar": True,
    "global_show_heatmap_colorbar": True,
    "global_show_raw_gaze_colorbar": True,
    # Frame the view to the whole presentation monitor (scanpath sits at its true
    # on-screen position) rather than cropping to the data extent. Default on.
    "global_fit_to_monitor": True,
    # Optional monitor-pixel coordinate grid. Auto chooses a stable
    # 1/2/5×10ⁿ interval from the visible range; the stored manual value remains
    # available while Auto is on so switching back does not lose it.
    "global_show_coordinate_grid": False,
    "global_coordinate_grid_auto": True,
    # Crop to data's margin — automatic until a number is chosen.
    "global_crop_margin_auto": True,
    "global_crop_margin": DEFAULT_CROP_MARGIN_PX,
    "global_coordinate_grid_spacing": 100.0,
    **{f"global_{name}": field_default(name) for name in INDEX_LABEL_OPTIONS},
    "global_fixation_colorscale": DEFAULT_FIXATION_COLORSCALE,
    "global_heatmap_colorscale": DEFAULT_HEATMAP_COLORSCALE,
    # Restorable by the settings file too, so seed here (no inline
    # value=/index=) to avoid Streamlit's "default value but also set via
    # Session State API" warning when a restore pre-sets them.
    "global_highlight_style": "None",
    "global_highlight_border_color": "#000000",
    # The marks of the fixations and words picked by hand.
    **{f"global_{name}": field_default(name) for name in SELECTION_STYLES},
    # Fixation classification (viz-only). SHORT / LONG / OUTSIDE-THE-TEXT / BLINK
    # each get a mode (Off | Highlight | Hide); Highlight overlays a marker in
    # the chosen symbol+colour, Hide hides them from the plot only (reading
    # measures and export tables are untouched). Short/long thresholds in ms
    # follow eyekit's discard_short (~80) / discard_long (~800).
    **{
        f"global_fixclass_{category}_{part}": value
        for category, (symbol, color) in FIXATION_FLAG_LOOKS.items()
        for part, value in (("mode", "Off"), ("symbol", symbol), ("color", color))
    },
    "global_fixclass_short_threshold_ms": 80,
    "global_fixclass_long_threshold_ms": 800,
    # The tags *Tagged* fixations and words are marked by; none is any tag.
    FIXATION_FLAG_TAGS: [],
    HIGHLIGHT_TAGS: [],
    # Single-trial fixation-index window (start, end over `order_in_trial`)
    # for the main scanpath plot. `None` = full trial; the real bounds depend on
    # the selected trial's fixation count, so `_render_fix_range_slider`
    # resolves/clamps the concrete range at render time.
    "single_fix_range": None,
    # Whether that window survives a trial change. Off = the window belongs to
    # the trial it was drawn on (switching trials shows the whole new trial); on
    # = re-apply it to every trial, clamped to each one's length. Pinned here so
    # it re-syncs when its popover first mounts on a later run.
    "single_fix_range_all_trials": False,
    # Show the A/B legend on a two-trial comparison. On by default: the legend is
    # what names A and B on the figure.
    "global_show_legend": True,
    # Reading measure shown in the word hover tooltip. "Off" (None) hides
    # the measure line; any canonical measure column name shows it.
    "global_word_hover_measure": DEFAULT_WORD_HOVER_MEASURE,
    # Colour-bar styling, one set per bar.
    **{
        f"global_{bar}_colorbar_{name}": default
        for bar in COLOR_BARS
        for name, default in (
            ("orientation", "Vertical"),
            ("tickangle", 0),
            ("tickfont_size", 12),
            # The bar's own size; its length is automatic until a
            # fraction is chosen.
            ("thickness", DEFAULT_COLORBAR_THICKNESS),
            ("length_auto", True),
            ("length", DEFAULT_COLORBAR_LENGTH),
        )
    },
    # Title/caption on the figure (📐 Figure). Off by default;
    # the two patterns are only meaningful while the toggle is on — see
    # `_collect_viz_settings`, which reports them empty otherwise.
    "global_show_title": False,
    "global_show_caption": False,
    "global_show_credit": False,
    "global_title_pattern": "",
    "global_caption_pattern": "",
    # How the title and caption are written.
    "global_title_font_size": DEFAULT_TITLE_FONT_SIZE,
    "global_caption_font_size": DEFAULT_CAPTION_FONT_SIZE,
    "global_caption_color": DEFAULT_CAPTION_COLOR,
    # The static figure's border round the plot area.
    "global_show_plot_frame": True,
    "global_plot_frame_color": DEFAULT_PLOT_FRAME_COLOR,
    # The coordinate grid's tick labels, in px.
    "global_coordinate_grid_font_size": DEFAULT_GRID_FONT_SIZE,
    # The heatmap's opacity — each style's own until a value is chosen.
    "global_heatmap_opacity_auto": True,
    "global_heatmap_opacity": DEFAULT_HEATMAP_OPACITY,
    # The saccades' arrowheads, and the fixation markers' outline.
    "global_saccade_arrow_size": DEFAULT_SACCADE_ARROW_SIZE,
    "global_fixation_outline_width": DEFAULT_FIXATION_OUTLINE_WIDTH,
    "global_fixation_outline_color": DEFAULT_FIXATION_OUTLINE_COLOR,
}


#: Why a rule on annotated fixations can't be chosen.
_NO_ANNOTATED = {
    "flagged": "Flag a fixation first: right-click it in the figure.",
    "tagged": "Tag a fixation first: right-click it in the figure.",
}
_FOREIGN_ANNOTATIONS = (
    "This scanpath is from another dataset, whose annotations are not read here."
)


def _available_fixation_rules(
    fixations: pd.DataFrame | None, *, has_words: bool, foreign: bool = False
) -> set[str]:
    """Flag rules whose source fields are available for this reading, and those
    on the dataset's annotated fixations. ``foreign`` is a compared reading
    from another dataset, whose annotations are not read."""
    if fixations is not None and fixations.empty:
        return set()
    unavailable = set()
    if fixations is not None:
        if not BLINK_COLUMNS.intersection(fixations.columns):
            unavailable.add("blink")
        if (
            "duration_ms" not in fixations
            or not np.isfinite(
                pd.to_numeric(fixations["duration_ms"], errors="coerce")
            ).any()
        ):
            unavailable.update(("short", "long"))
    if not has_words:
        unavailable.add("oob")
    unavailable |= ANNOTATED_COLUMNS.keys() - readable_rules(fixations, foreign=foreign)
    return set(FIXATION_FLAG_CATEGORIES) - unavailable


def _render_fixation_cleaning(
    *,
    available: set[str],
    disabled: bool = False,
    prefix: str = "global",
    comparing: bool = False,
    show_markers: bool = True,
    secondary_available: set[str] | None = None,
    selection_gate: str | None = None,
    foreign: bool = False,
) -> None:
    """Show the fixation rules and the fixations picked by hand, with
    marker styling shared by A and B. ``selection_gate`` is why this view marks
    no picked fixation, if it doesn't. ``foreign`` is a compared reading from
    another dataset."""
    ss = st.session_state
    # Separating the marker styles leaves enough room to show each rule and
    # its threshold even in the narrower comparison tabs.
    rule_widths = (0.36, 0.34, 0.30)
    head = st.columns(rule_widths, gap=LABEL_GAP, vertical_alignment="center")
    row_label(head[0], "Fixation rule", muted=True)
    row_label(
        head[1],
        "Action",
        "Show keeps the usual marker. Highlight changes its appearance. Hide removes "
        "the marker and skips it in replay and fixation-index sequences. Spatial "
        "saccade lines and static heatmaps still use the fixation.",
        muted=True,
    )
    if prefix == "global":
        row_label(
            head[2],
            "Cutoff (ms) or tags",
            "Shorter than or longer than this duration, or tagged with one of these "
            "tags. No tag chosen is any tag.",
            muted=True,
        )
    else:
        row_label(
            head[2],
            "Cutoff (ms)",
            "Shorter than or longer than this duration.",
            muted=True,
        )
    unmarked = ANNOTATED_COLUMNS.keys() - available
    layer_disabled, _ = current_form().grey(disabled, None)
    for category, spec in FIXATION_FLAG_CATEGORIES.items():
        label = spec.label
        rule_disabled = layer_disabled or category not in available
        cols = st.columns(rule_widths, gap=LABEL_GAP, vertical_alignment="center")
        reason = None
        if category in unmarked:
            reason = _FOREIGN_ANNOTATIONS if foreign else _NO_ANNOTATED[category]
        row_label(cols[0], label, gated_help(spec.help, reason))
        mode = edit_model(
            cols[1].selectbox,
            f"{label} fixations",
            options=FIXATION_FLAG_MODES,
            format_func=lambda value: "Show" if value == "Off" else value,
            key=f"{prefix}_fixclass_{category}_mode",
            disabled=rule_disabled,
            label_visibility="collapsed",
        )
        if spec.has_threshold:
            edit_model(
                cols[2].number_input,
                f"{label} threshold (ms)",
                min_value=FIXATION_FLAG_THRESHOLD_BOUNDS[0],
                max_value=FIXATION_FLAG_THRESHOLD_BOUNDS[1],
                step=10,
                key=f"{prefix}_fixclass_{category}_threshold_ms",
                disabled=rule_disabled or mode == "Off",
                label_visibility="collapsed",
            )
        elif category == "tagged" and prefix == "global":
            _tag_picker(
                cols[2], FIXATION_FLAG_TAGS, disabled=rule_disabled or mode == "Off"
            )

    if prefix != "global":
        if any(
            ss.get(f"{prefix}_fixclass_{cat}_mode") == "Highlight"
            for cat in FIXATION_FLAG_CATEGORIES
        ):
            st.caption("Reading A’s highlight markers and tags apply to every reading.")
        return

    with detail_section("Highlight markers", key="plot_detail_highlight_markers"):
        if comparing:
            st.caption("Each marker applies to the same rule in both readings.")
        head = st.columns(rule_widths, gap=LABEL_GAP, vertical_alignment="center")
        row_label(head[0], "Fixation rule", muted=True)
        row_label(head[1], "Shape", muted=True)
        row_label(head[2], "Color", muted=True)
        for category, spec in FIXATION_FLAG_CATEGORIES.items():
            active = (
                (
                    show_markers
                    and not layer_disabled
                    and category in available
                    and ss.get(f"global_fixclass_{category}_mode") == "Highlight"
                )
                or (
                    secondary_available is not None
                    and category in secondary_available
                    and ss.get(f"cmp1_fixclass_{category}_mode") == "Highlight"
                )
                or any(
                    ss.get(f"cmp{idx}_fixclass_{category}_mode") == "Highlight"
                    for idx, _name in shown_compare_scanpaths()[2:]
                )
            )
            cols = st.columns(rule_widths, gap=LABEL_GAP, vertical_alignment="center")
            row_label(cols[0], spec.label, spec.help)
            edit_model(
                cols[1].selectbox,
                f"{spec.label} marker",
                options=list(FIXATION_FLAG_MARKERS),
                format_func=FIXATION_FLAG_MARKERS.__getitem__,
                key=f"global_fixclass_{category}_symbol",
                disabled=not active,
                label_visibility="collapsed",
            )
            edit_model(
                cols[2].color_picker,
                f"{spec.label} color",
                key=f"global_fixclass_{category}_color",
                disabled=not active,
                label_visibility="collapsed",
            )
        cols = st.columns(rule_widths, gap=LABEL_GAP, vertical_alignment="center")
        row_label(
            cols[0],
            "Selected",
            gated_help(
                "The fixations you pick in the figure or the data panel.",
                selection_gate,
            ),
        )
        edit_model(
            cols[1].selectbox,
            "Selected marker",
            options=list(FIXATION_FLAG_MARKERS),
            format_func=FIXATION_FLAG_MARKERS.__getitem__,
            key="global_selected_fixation_symbol",
            disabled=selection_gate is not None,
            label_visibility="collapsed",
        )
        edit_model(
            cols[2].color_picker,
            "Selected color",
            key="global_selected_fixation_color",
            disabled=selection_gate is not None,
            label_visibility="collapsed",
        )


def _tag_picker(host: DeltaGenerator, key: str, *, disabled: bool) -> None:
    """Which tags a *Tagged* highlight marks: none chosen is any tag."""
    chosen = st.session_state.get(key) or []
    edit_model(
        host.multiselect,
        "Tags to mark" if key == FIXATION_FLAG_TAGS else "Word tags to mark",
        options=sorted({*known_item_tags(), *chosen}),
        key=key,
        placeholder="Any tag",
        disabled=disabled,
        label_visibility="collapsed",
    )


def _selection_gate(facts: _RailFacts) -> str | None:
    """Why the figure on screen marks no item picked by hand, if it doesn't."""
    if facts.mode is Mode.STATIC:
        return None
    return "Selected items are marked on a single still figure."


def _fixation_filter_badge(prefix: str = "global") -> str:
    """Compact badge summarising the active fixation filters."""
    active = [
        st.session_state.get(f"{prefix}_fixclass_{name}_mode", "Off")
        for name in FIXATION_FLAG_CATEGORIES
    ]
    n_active = sum(mode != "Off" for mode in active)
    n_hidden = sum(mode == "Hide" for mode in active)
    if not n_active:
        return ""
    detail = f"{n_active} on"
    if n_hidden:
        detail += f", {n_hidden} hiding"
    return f" · {detail}"


def _mark_active_plot_filters(
    status: DeltaGenerator | None, *, windowed: bool, prefix: str = "global"
) -> None:
    """Either reading can mark the shared filter row after its window is resolved."""
    if status is not None and (
        windowed
        or _fixation_filter_badge(prefix)
        or _saccade_filter_badge(f"{prefix}_saccade_types")
    ):
        status.caption("Active", width="content")


def _saccade_filter_badge(key: str = "global_saccade_types") -> str:
    """Compact badge summarising the saccade reading-class filter.

    Mirrors :func:`_fixation_filter_badge` — an active filter must be visible
    without opening the popover, or a figure missing half its saccades reads as
    a data problem. Empty (or a full selection) means no filter, so no badge.
    """
    selected = st.session_state.get(key)
    if selected == [NO_SACCADE_TYPES]:
        return " · no types"
    if not selected:
        return ""
    hidden = [cls for cls in SACCADE_CLASS_ORDER if cls not in set(selected)]
    if not hidden:
        return ""
    if len(hidden) == len(SACCADE_CLASS_ORDER) - 1:
        # One class left standing — name it; "5 hidden" says much less than
        # "regression only" when that is the whole point of the figure.
        kept = next(c for c in SACCADE_CLASS_ORDER if c not in set(hidden))
        return f" · {SACCADE_CLASS_LABELS[kept].lower()} only"
    return f" · {len(hidden)} types hidden"


# Quick-view presets: one click starts from the app's visualization defaults and
# then applies the focused layer/style overrides below. A named view is therefore
# deterministic: returning to Scanpath cannot keep a colour, size, filter or
# geometry edit made in Custom. The persistent Custom tile owns that hand-tuned
# state and restores it exactly when selected again.
_PRE_ILLUSTRATION_STATE = "_quick_view_pre_illustration"
_QUICK_VIEW_SELECTION_KEY = "_quick_view_selection"
_QUICK_VIEW_CUSTOM_STATE = "_quick_view_custom_state"
_QUICK_VIEW_APPLIED_STATE = "_quick_view_applied_state"
#: The design a drift to Custom left, and its baseline: ``(selection, state)``.
#: While the highlight reads Custom, settings that come back to that baseline
#: (Compare switched on and off again) put the design's highlight back.
_QUICK_VIEW_DRIFTED_FROM = "_quick_view_drifted_from"
_CUSTOM_VIEW = "custom"

#: The user's own saved designs: ``{name: {global_key: value}}``.
#: The built-ins are *code*; these are data, which can be kept,
#: compared and come back to.
DESIGN_PRESETS_KEY = _DESIGN_PRESETS_WIRE_KEY
#: Which saved design the ✏️ button has open for editing, if any.
_DESIGN_EDIT_KEY = "_design_preset_editing"
#: The 💾 dialog's two ways of saving, and the radio that picks between them.
_SAVE_MODE_NEW = "new"
_SAVE_MODE_REPLACE = "replace"
#: The longest name a saved design keeps.
_DESIGN_NAME_CHARS = 60
_DESIGN_SAVE_MODE_KEY = "design_save_mode"
#: `[name | ✏️ | 🗑️]` — the shared column split, so the rename field lands
#: exactly where the name it replaces was.
_DESIGN_ROW_W = (0.62, 0.19, 0.19)
_DESIGN_ROW_PREFIX = "design_row_"
#: A saved preset's row: its name, then its ⋯ menu.
_DESIGN_ITEM_W = (0.78, 0.22)
#: A selection of `design:<name>`, kept in the same slot as the built-ins so
#: `_active_quick_view`'s drift detection applies to saved designs too —
#: touch any control and the highlight drops, exactly as for a built-in.
_DESIGN_SELECTION_PREFIX = "design:"


def design_presets() -> dict[str, dict[str, Any]]:
    """The user's saved designs, newest last. Always a dict."""
    stored = st.session_state.get(DESIGN_PRESETS_KEY)
    return stored if isinstance(stored, dict) else {}


def _design_selection(name: str) -> str:
    return f"{_DESIGN_SELECTION_PREFIX}{name}"


def selected_design_name() -> str | None:
    """The saved design currently applied, or ``None``."""
    selected = st.session_state.get(_QUICK_VIEW_SELECTION_KEY)
    if isinstance(selected, str) and selected.startswith(_DESIGN_SELECTION_PREFIX):
        return selected[len(_DESIGN_SELECTION_PREFIX) :]
    return None


def save_design_preset(name: str) -> str | None:
    """Store the live plot settings under ``name``. Returns the name taken.

    An existing name is **overwritten**, which is what the ✏️ editor's *Update
    to current settings* means; the caller is what distinguishes saving a new
    design from updating one, because only it knows which the user asked for.
    """
    clean = " ".join(str(name).split())[:_DESIGN_NAME_CHARS]
    if not clean:
        return None
    presets = dict(design_presets())
    presets[clean] = _capture_quick_view_state()
    st.session_state[DESIGN_PRESETS_KEY] = presets
    st.session_state[_QUICK_VIEW_SELECTION_KEY] = _design_selection(clean)
    st.session_state.pop(_QUICK_VIEW_DRIFTED_FROM, None)
    # Pop rather than snapshot, exactly as `_apply_view_preset` does. Saving runs
    # inside the dialog's fragment frame, where popovers that are open have their
    # `*__num` slider twins in session_state; those keys are collected the moment
    # the popover closes, so a baseline taken here would read as drift on the
    # next full run and drop the highlight off the design just saved. Letting
    # `_active_quick_view` take the baseline puts it in the same frame as
    # the comparison.
    st.session_state.pop(_QUICK_VIEW_APPLIED_STATE, None)
    return clean


def rename_design_preset(old: str, new: str) -> str | None:
    """Rename a saved design in place, keeping its position in the list."""
    clean = " ".join(str(new).split())[:_DESIGN_NAME_CHARS]
    presets = design_presets()
    if not clean or old not in presets or clean == old:
        return None
    st.session_state[DESIGN_PRESETS_KEY] = {
        (clean if key == old else key): value for key, value in presets.items()
    }
    if selected_design_name() == old:
        st.session_state[_QUICK_VIEW_SELECTION_KEY] = _design_selection(clean)
    return clean


def delete_design_preset(name: str) -> None:
    """Forget a saved design. The live plot settings are left exactly as they are.

    Deleting the design you are *looking at* must not change the figure — the
    settings are already applied and are the user's own. Only the highlight
    goes, which `_active_quick_view` handles by falling through to Custom.
    """
    presets = dict(design_presets())
    presets.pop(name, None)
    st.session_state[DESIGN_PRESETS_KEY] = presets
    if selected_design_name() == name:
        st.session_state[_QUICK_VIEW_SELECTION_KEY] = _CUSTOM_VIEW
    if st.session_state.get(_DESIGN_EDIT_KEY) == name:
        st.session_state.pop(_DESIGN_EDIT_KEY, None)


_DESIGN_IMPORT_KEY = "design_import_upload"
_DESIGN_IMPORT_NOTE_KEY = "_design_import_note"


def _import_designs() -> None:
    """``on_change`` of the Import uploader: merge the file into the library.

    A design with the same name is **replaced** — the file is the newer copy
    of it — and every other design the user has stays.
    """
    uploaded = st.session_state.get(_DESIGN_IMPORT_KEY)
    if uploaded is None:
        return
    report: list[str] = []
    try:
        incoming = presets.designs_from_json(
            uploaded.getvalue().decode("utf-8"), report=report
        )
    except (ValueError, UnicodeDecodeError) as exc:
        # A file from an older version says so; anything else is not one.
        st.session_state[_DESIGN_IMPORT_NOTE_KEY] = "error:" + (
            str(exc)
            if isinstance(exc, DocumentError) and exc.older
            else "Choose a file saved with **My presets** → **Export**."
        )
        return
    st.session_state[DESIGN_PRESETS_KEY] = {**design_presets(), **incoming}
    count = len(incoming)
    note = f"Imported {count} preset{'' if count == 1 else 's'}."
    if report:
        note = f"warning:{note} " + "; ".join(report) + "."
    st.session_state[_DESIGN_IMPORT_NOTE_KEY] = note


def _render_design_file_row(
    host: DeltaGenerator | ModuleType, saved: dict[str, dict[str, Any]]
) -> None:
    """*Export* / *Import* under the design list."""
    note = st.session_state.pop(_DESIGN_IMPORT_NOTE_KEY, None)
    if note and note.startswith("error:"):
        host.error(note.removeprefix("error:"), icon=ICONS["error"])
    elif note and note.startswith("warning:"):
        host.warning(note.removeprefix("warning:"), icon=ICONS["warning"])
    elif note:
        host.success(note, icon=ICONS["confirm"])
    # The two share the row's width, so the row ends where the design
    # cards above it do instead of leaving a gap on the right.
    row = host.container(horizontal=True, gap="xsmall", key="design_file_row")
    row.download_button(
        "Export",
        icon=ICONS["download"],
        data=presets.designs_to_json(saved),
        file_name="scanpath_studio_designs.json",
        mime="application/json",
        key="design_export",
        disabled=not saved,
        width="stretch",
        help="Download your saved presets as a JSON file, to use on another "
        "computer or share.",
    )
    with row.popover("Import", icon=ICONS["upload"], width="stretch"):
        st.file_uploader(
            "Saved presets file (JSON)",
            type=["json"],
            key=_DESIGN_IMPORT_KEY,
            on_change=_import_designs,
            max_upload_size=upload_limit_mb(),
        )
        st.caption(
            "Import a file from **My presets** → **Export**. A preset with the same "
            "name replaces the saved copy."
        )


def _design_more_menu(
    host: DeltaGenerator, name: str, saved: dict[str, dict[str, Any]]
) -> None:
    """A saved preset's ⋯: what its right-click menu offers, and *Export this
    preset*, which downloads it as a designs file of its own."""
    digest = design_row_key(name).removeprefix(_DESIGN_ROW_PREFIX)
    # Material icons rather than emoji: emoji render at whatever size and
    # baseline the platform font decides, which sits them high and unaligned
    # in their buttons. The label names the icon for screen readers; the
    # ``iconpop_`` key has `styles.py` clip it off screen.
    with (
        host.popover(
            f"More for preset {name}",
            icon=ICONS["more"],
            key=f"iconpop_design_more_{digest}",
            width="stretch",
            help="Apply, update, rename, duplicate, export or delete this preset.",
        ),
        st.container(key=f"design_more_rows_{digest}"),
    ):
        for item in context_menu.tidy(_design_items(name)):
            if item is None:
                st.divider()
                continue
            if item.action == "delete":
                # Export sits with the other keep-it actions, above Delete.
                st.download_button(
                    "Export this preset",
                    data=partial(presets.designs_to_json, {name: saved.get(name, {})}),
                    file_name=f"{_file_stem(name)}.json",
                    mime="application/json",
                    key=f"design_more_export_{digest}",
                    type="tertiary",
                    width="stretch",
                    on_click="ignore",
                )
            st.button(
                item.label,
                key=f"design_more_{item.action}_{digest}",
                type="tertiary",
                width="stretch",
                on_click=cast("Callable[[], None]", item.run),
            )


def _file_stem(name: str) -> str:
    """A preset's name as a file name: letters, digits, ``-`` and ``_``."""
    stem = "".join(c if c.isalnum() or c in "-_" else "_" for c in name).strip("_")
    return f"scanpath_studio_preset_{stem or 'preset'}"


def _toggle_design_editor(name: str) -> None:
    """✏️ opens the inline editor for one design, and closes any other."""
    current = st.session_state.get(_DESIGN_EDIT_KEY)
    st.session_state[_DESIGN_EDIT_KEY] = None if current == name else name


def _forget_raw_gaze_default(ss: MutableMapping[Any, Any]) -> None:
    """Let the next run decide the raw-gaze layer for the open dataset again.

    A named design or *Reset* puts the view back to the defaults, and on a
    dataset whose only gaze is samples the default is **on** — a preset whose
    name says nothing about raw gaze must not leave that dataset a blank plot.
    Clearing the record (and the stashed pre-snap value, which the reset has
    just made stale) is what lets `app.seed_raw_gaze_default` apply it."""
    ss.pop(RAW_GAZE_SEEDED_FOR_KEY, None)
    ss.pop(RAW_GAZE_SNAP_RESTORE_KEY, None)
    # …and the link's claim: both callers take the link's view params off the
    # URL, so the dataset is decided afresh rather than left on the link's off.
    ss.pop(RAW_GAZE_LINK_FOR_KEY, None)


_PLOT_LINK_PARAMS = (
    URL_PRESET_PARAMS
    | set(LEGEND_PARAMS)
    | set(LINK_ALIASES.values())
    | set(RENAMED_PARAMS)
    | {PARAM_LINK_DEFAULTS}
)


def _drop_linked_view_params() -> None:
    """Take a deep link's view params off the URL once a design is chosen.

    ``url_state.apply_url_preset`` re-applies them at the top of every rerun,
    as ``setdefault`` — so any key the chosen design leaves unset is refilled
    from the link. Every design leaves some unset; an *auto* colour range is one
    of them (absent means auto), so a design saved on auto would come back
    showing the link's range. Selection/source params are not in
    ``URL_PRESET_PARAMS`` and stay.
    """
    for param in st.query_params.keys() & _PLOT_LINK_PARAMS:
        del st.query_params[param]


def _apply_view_preset(
    name: str, *, keep: tuple[str, ...] = (), built_in: bool = False
) -> None:
    """Apply one deterministic named view, or restore the Custom snapshot.

    Runs as a button ``on_click`` callback, i.e. *before* the next rerun
    instantiates the layer checkboxes — so writing their ``global_show_*`` keys
    here is picked up cleanly (no "set after widget instantiated" warning).

    Named views always begin from ``_VIZ_WIDGET_DEFAULTS``. Existing dynamic
    ``global_*`` values are cleared so the next app rerun can re-seed dataset-
    dependent canvas/field defaults. Custom is the only view that preserves
    manual edits; leaving it snapshots the complete live design state (``presets.is_design_key``).
    """
    # A library from an older version can already have a new tile's name.
    saved = {} if built_in else design_presets()
    if name not in {*presets.VIEW_SETTINGS, _CUSTOM_VIEW, *saved}:
        raise ValueError(f"Unknown design preset: {name}")

    ss = st.session_state
    kept = {key: ss[key] for key in keep if key in ss}
    on_original_screen = original_screen.is_shown()
    if name in presets.VIEW_SETTINGS and _dataset_text_color() is not None:
        # The view brings back the dataset's background, and its text with it.
        kept.pop("global_text_color", None)
    _apply_view_preset_state(ss, name, saved)
    ss.update(kept)
    if on_original_screen:
        original_screen.keep_through_design()


def _apply_view_preset_state(
    ss: MutableMapping[Any, Any], name: str, saved: dict[str, Any]
) -> None:
    """The body of `_apply_view_preset`: write the chosen design's state."""
    ss.pop(_QUICK_VIEW_DRIFTED_FROM, None)
    forget_set_aside_values(ss)
    current = ss.get(_QUICK_VIEW_SELECTION_KEY)
    if current == _CUSTOM_VIEW:
        ss[_QUICK_VIEW_CUSTOM_STATE] = _capture_custom_figure()
    ss.pop(AUTO_REPLAY_FIXATIONS, None)

    if name in saved:
        preset = presets.Preset.saved(saved[name], _VIZ_WIDGET_DEFAULTS)
        selection = _design_selection(name)
    elif name == _CUSTOM_VIEW:
        snapshot = _kept_custom_figure()
        preset = None if snapshot is None else presets.Preset.custom(snapshot)
        selection = _CUSTOM_VIEW
    else:
        preset = presets.Preset.view(name, _VIZ_WIDGET_DEFAULTS)
        selection = name
        _forget_raw_gaze_default(ss)

    if preset is not None:
        held: Collection[str] = ()
        if name in saved:
            # A preset is a look: the figure stays on the screen it has.
            screen = _figure_screen(ss)
            preset = replace(preset, values={**preset.values, **screen})
            held = {*saved[name], *screen}
        elif name == _CUSTOM_VIEW:
            held = preset.values.keys()
        preset.apply(ss)
        _drop_linked_view_params()
        _reapply_dataset_setup(held)
    if selection != _CUSTOM_VIEW:
        ss.pop("_palette_picked", None)
        ss.pop(_PRE_ILLUSTRATION_STATE, None)

    ss[_QUICK_VIEW_SELECTION_KEY] = selection
    # Capture the baseline once the rerun restores data-dependent defaults.
    ss.pop(_QUICK_VIEW_APPLIED_STATE, None)


def _reapply_dataset_setup(held: Collection[str] = ()) -> None:
    from scanpath_studio.ui.dataset_setup import reapply_dataset_setup

    reapply_dataset_setup(held)


def _figure_screen(ss: Mapping[Any, Any]) -> dict[str, object]:
    """The screen the figure is drawn on now (`dataset_setup.SCREEN_KEYS`)."""
    from scanpath_studio.ui.dataset_setup import SCREEN_KEYS

    return {key: ss[key] for key in SCREEN_KEYS if key in ss}


def _dataset_text_color() -> str | None:
    from scanpath_studio.ui.dataset_setup import dataset_text_color

    return dataset_text_color()


def _palette_state(
    name: str, text_color: str | None, *, include_compare: bool = False
) -> dict[str, object]:
    """What palette ``name`` sets on the open dataset: its colors, but the text
    stays in ``text_color``, the one the dataset's setup records
    (`_dataset_text_color`), since the palette's black may be unreadable on the
    dataset's background."""
    state = presets.palette_state(name, include_compare=include_compare)
    if text_color is not None:
        state["global_text_color"] = text_color
    return state


def _render_saved_designs(host: DeltaGenerator) -> None:
    """The user's own designs: save, apply, rename, delete.

    Its foot is *Export* / *Import*: the library's portable file.

    The list is an expander, because it grows and the rail is narrow — and
    because it is the *built-ins* above that should stay one click away. The 💾
    button is drawn **into the expander's own title bar** (`.st-key-design_shell`
    is the positioning context; the CSS lives in `styles.py`) rather than in a
    column beside it: a column would take a fifth of the rail's width away from
    the list underneath for a single icon, and the header row's right-hand side
    is empty space Streamlit is not using. Saving stays on screen whether the
    list is open or shut, which is the point.
    """
    saved = design_presets()
    active = selected_design_name()
    label = (
        f"{ICONS['designs']} My presets ({len(saved)})"
        if saved
        else f"{ICONS['designs']} My presets"
    )
    shell = host.container(key="design_shell")
    with shell.expander(label, expanded=bool(st.session_state.get(_DESIGN_EDIT_KEY))):
        if not saved:
            st.caption(
                f"Set up a figure, then click {ICONS['save']} to save its "
                "settings here. Select a saved preset to reuse it on another "
                "trial."
            )
        for name in saved:
            # One bordered container per design, so a design reads as one object
            # rather than as three buttons that happen to be adjacent.
            row = st.container(border=True, key=design_row_key(name))
            if st.session_state.get(_DESIGN_EDIT_KEY) == name:
                _render_design_rename(row, name)
                continue
            cells = row.columns(_DESIGN_ITEM_W, vertical_alignment="center")
            cells[0].button(
                name,
                key=f"design_apply_{name}",
                type="primary" if active == name else "tertiary",
                width="stretch",
                help=f"Apply “{name}”. Right-click or open ⋯ to update, rename or "
                "delete it.",
                on_click=_apply_view_preset,
                args=(name,),
            )
            _design_more_menu(cells[1], name, saved)
        _render_design_file_row(st, saved)
    shell.button(
        spoken("Save the plot settings as a preset"),
        icon=ICONS["save"],
        wrap=True,
        key="design_save",
        help="Save these plot settings to use on other trials.",
        on_click=_ask_save_design,
    )
    match dialogs.armed():
        case dialogs.SavePreset():
            _design_save_dialog()
        case dialogs.CustomPreset():
            _custom_preset_dialog()
        case dialogs.DeletePreset(name=name) if name in saved:
            _design_delete_dialog(name)


def _ask_save_design() -> None:
    """💾 arms the name-it dialog; it opens beside the button."""
    dialogs.arm(dialogs.SavePreset())
    st.session_state[_DESIGN_SAVE_MODE_KEY] = _SAVE_MODE_NEW


def _ask_replace_design(name: str) -> None:
    """Open the save dialog set to replace ``name``, with its warning that the
    old settings can't be recovered."""
    dialogs.arm(dialogs.SavePreset())
    st.session_state[_DESIGN_SAVE_MODE_KEY] = _SAVE_MODE_REPLACE
    st.session_state[_DESIGN_REPLACE_TARGET_KEY] = name


def _ask_delete_design(name: str) -> None:
    """🗑️ arms the confirmation instead of deleting.

    A design is a handful of choices the user made and cannot get back by
    undoing anything, so it gets the same confirm step ♻️ Reset
    has — and for the same reason, an `on_click` that only arms it, because
    a callback may not open a dialog.
    """
    dialogs.arm(dialogs.DeletePreset(name))
    st.session_state.pop(_DESIGN_EDIT_KEY, None)


@st.dialog("Delete this preset?", on_dismiss=dialogs.close)
@guarded()
def _design_delete_dialog(name: str) -> None:
    """Confirm forgetting one saved design."""
    st.caption(
        f"**{name}** will be deleted. The plot on screen keeps its current settings."
    )
    yes, no = st.columns(2, gap="small")
    if yes.button(
        f"{ICONS['delete']} Delete it",
        key="design_delete_confirm",
        type="primary",
        width="stretch",
    ):
        delete_design_preset(name)
        dialogs.close()
        st.rerun(scope="app")
    if no.button("Cancel", key="design_delete_cancel", width="stretch"):
        dialogs.close()
        st.rerun(scope="app")


#: The 💾 dialog's name field and its *replace* pick — the draft that closing
#: the dialog, by any way, discards.
_DESIGN_NEW_NAME_KEY = "design_new_name"
_DESIGN_REPLACE_TARGET_KEY = "design_replace_target"
#: The name the 💾 dialog offers, so saving needs no naming at all.
_DEFAULT_DESIGN_NAME = "My preset {n}"


def next_design_name(taken: Iterable[str]) -> str:
    """The first of "My preset 1", "My preset 2", … that no design in
    ``taken`` is called — a number freed by a delete is offered again."""
    taken = set(taken)
    n = 1
    while _DEFAULT_DESIGN_NAME.format(n=n) in taken:
        n += 1
    return _DEFAULT_DESIGN_NAME.format(n=n)


def _close_design_save_dialog() -> None:
    """Close the modal and drop its draft. Also its ``on_dismiss``, so ✕ and
    Esc discard the draft exactly as *Cancel* does."""
    dialogs.close()
    st.session_state.pop(_DESIGN_NEW_NAME_KEY, None)
    st.session_state.pop(_DESIGN_REPLACE_TARGET_KEY, None)


@st.dialog("Save current preset", on_dismiss=_close_design_save_dialog)
@guarded()
def _design_save_dialog() -> None:
    """Name the settings on screen and keep them.

    A **form**, so ⏎ is the same as clicking 💾 Save: Streamlit routes Enter to
    the form's *first* submit button, which is why Save is written before Cancel
    and why it is never `disabled` (a disabled first button turns Enter off for
    the whole form — an empty name is caught below instead).

    The name field is **not** ``required``: in a form, a required field
    blocks *every* submit button until it has a value — Cancel included, so an
    emptied name would leave the dialog with no way out but ✕. A blank name
    is refused on Save instead, server-side.

    Opened from `dialogs.SavePreset` rather than the button's return value, and
    closed with an explicit ``scope="app"`` rerun, for the same reason as
    `_reset_viz_confirmation_dialog`: a dialog body is a fragment.
    """
    saved = design_presets()
    mode = _SAVE_MODE_NEW
    if saved:
        # Outside the form on purpose. A form batches its widgets and does not
        # rerun until it is submitted, so a radio *inside* one cannot change
        # what the form shows — the choice has to be made where it can.
        mode = st.radio(
            "Save the settings on screen as",
            options=(_SAVE_MODE_NEW, _SAVE_MODE_REPLACE),
            format_func=lambda choice: (
                "A new preset"
                if choice == _SAVE_MODE_NEW
                else "A replacement for one I saved"
            ),
            key=_DESIGN_SAVE_MODE_KEY,
        )
    with st.form("design_save_form", border=False):
        if mode == _SAVE_MODE_REPLACE:
            name = st.selectbox(
                "Preset to replace",
                options=list(saved),
                key=_DESIGN_REPLACE_TARGET_KEY,
            )
            st.warning(
                "Saving will replace this preset with the current plot "
                "settings. You can’t undo this change.",
                icon=ICONS["warning"],
            )
        else:
            # Filled with the next free "My preset N": saving needs no
            # name thought up, and typing over it is one select-all away.
            # `setdefault`, so a name being typed survives the radio's rerun.
            st.session_state.setdefault(_DESIGN_NEW_NAME_KEY, next_design_name(saved))
            name = st.text_input(
                "Preset name",
                key=_DESIGN_NEW_NAME_KEY,
                placeholder="e.g. Paper figure",
                help="Saves every plot setting on screen: layers, colors, "
                "filters and figure. The screen stays each dataset's own.",
            )
        row = st.columns(2, gap="small")
        save = row[0].form_submit_button(
            f"{ICONS['save']} Save",
            key="design_save_go",
            type="primary",
            width="stretch",
        )
        cancel = row[1].form_submit_button(
            "Cancel", key="design_save_cancel", width="stretch"
        )
    if cancel:
        _close_design_save_dialog()
        st.rerun(scope="app")
    if save:
        if not save_design_preset(name or ""):
            st.error("Give the preset a name first.")
        else:
            _close_design_save_dialog()
            st.rerun(scope="app")


@st.dialog("Custom preset", on_dismiss=dialogs.close)
@guarded()
def _custom_preset_dialog() -> None:
    """🛠️ Custom, clicked with no figure of its own to bring back: what it
    holds, and the way to the settings that make one.

    Its buttons act on their return value and rerun the app, for the same
    reason as `_reset_viz_confirmation_dialog`: a dialog body is a fragment.
    """
    full = current_mode() == ADVANCED
    lit = st.session_state.get(_QUICK_VIEW_SELECTION_KEY) == _CUSTOM_VIEW
    where = "under **Customize**" if full else "in **Full** mode"
    if lit:
        st.markdown(
            "This figure is your **Custom** preset, the settings you changed "
            f"yourself. Change it further {where}. It stays as you leave it, "
            "and this tile brings it back after you try another preset."
        )
    else:
        st.markdown(
            "**Custom** holds a figure you set up yourself. Change any plot "
            f"setting {where} and this tile lights up. After you try another "
            "preset, this tile brings your settings back."
        )
    if lit and full:
        st.caption("To keep it for later sessions, save it as a preset.")
    row = st.container(horizontal=True, gap="small")
    if row.button(
        "Show the settings" if full else "Switch to Full",
        key="custom_preset_show",
        icon=ICONS["plot_controls"],
        type="primary",
    ):
        show_plot_settings()
        dialogs.close()
        st.rerun(scope="app")
    if (
        lit
        and full
        and row.button("Save as a preset", key="custom_preset_save", icon=ICONS["save"])
    ):
        _ask_save_design()
        st.rerun(scope="app")
    if row.button("Close", key="custom_preset_close"):
        dialogs.close()
        st.rerun(scope="app")


def show_plot_settings() -> None:
    """Open the rail's Customize section, in Full, and scroll the rail to it."""
    if current_mode() != ADVANCED:
        switch_to_full()
    if "customize" in folded_sections():
        _set_rail_section("customize", fold=False)
    st.session_state[_SHOW_CUSTOMIZE_KEY] = True


def _render_design_rename(row: DeltaGenerator, name: str) -> None:
    """✏️ turns the card *itself* into the rename field.

    The box sits exactly where the name was and the two icons keep their slots,
    so nothing moves under the cursor and the list does not grow a panel: the
    card is either a design you can apply or a name you are typing.

    A **form**, because ⏎ has to commit — Streamlit routes Enter to the first
    submit button, which is ✓. Both buttons are `on_click` callbacks rather than
    return values, so the row is already drawn in its new state on the rerun the
    submit itself causes; handling the result after the fact would draw the card
    once in the state the user just left.
    """
    with row.form(f"design_rename_form_{name}", border=False):
        cells = st.columns(_DESIGN_ROW_W, vertical_alignment="center")
        cells[0].text_input(
            "Name",
            value=name,
            key=f"design_rename_{name}",
            label_visibility="collapsed",
            required=True,
        )
        # Both need an explicit `key`: a submit button's identity is its label,
        # and these two share the empty one — the icon is not part of it, so
        # without keys the second silently collapses to a 0-height cell.
        # `spoken` names them for screen readers.
        cells[1].form_submit_button(
            spoken("Save the new name"),
            icon=ICONS["confirm"],
            wrap=True,
            key=f"design_rename_go_{name}",
            type="tertiary",
            width="stretch",
            help=f"Rename “{name}”.",
            on_click=_rename_named_design,
            args=(name,),
        )
        cells[2].form_submit_button(
            spoken("Cancel renaming"),
            icon=ICONS["close"],
            wrap=True,
            key=f"design_rename_cancel_{name}",
            type="tertiary",
            width="stretch",
            help="Keep the current name.",
            on_click=_cancel_design_rename,
        )


def _cancel_design_rename() -> None:
    st.session_state.pop(_DESIGN_EDIT_KEY, None)


def _rename_named_design(old: str) -> None:
    """``on_click`` for ✓: read the card's box, then leave edit mode.

    Always leaves it, including when the name is blank or unchanged — ✓ means
    *done*, and ✕ is there for backing out. `rename_design_preset` no-ops on
    both, so neither can lose a design.
    """
    rename_design_preset(old, st.session_state.get(f"design_rename_{old}") or "")
    st.session_state.pop(_DESIGN_EDIT_KEY, None)


def _capture_quick_view_state() -> dict[str, object]:
    """The live plot settings as a design: what the persistent Custom view and
    the saved designs hold. The app's own switch to an answer screen's original
    image belongs to that screen, so it is left out (`original_screen`)."""
    return original_screen.without_original(_live_plot_settings())


def _live_plot_settings() -> dict[str, object]:
    """Snapshot every live plot setting — the `global_*` keys plus `presets.DESIGN_EXTRA_KEYS`.

    Uploader keys are left out (see `presets.is_global_setting`): an `UploadedFile`
    is neither deep-copyable in any useful sense nor assignable back, and the
    image itself is not a *setting* — it survives on its own widget key across
    the view switch regardless.

    A fixation window is recorded only once it has been *chosen*: the slider
    rewrites its auto-default on every render, so snapshotting that would make
    the drift check below fire on a plain trial change. It is applied to
    whichever trial is open, clamped to its length.
    """
    ss = st.session_state
    state: dict[str, object] = {
        str(key): deepcopy(value)
        for key, value in ss.items()
        if presets.is_design_key(key) and str(key) not in presets.FIX_WINDOW_KEYS
    }
    if ss.get(AUTO_REPLAY_FIXATIONS):
        state["global_show_fixations"] = False  # The underlying static design.
    for window_key, user_set_key in presets.FIX_WINDOWS:
        window = ss.get(window_key)
        if (
            ss.get(user_set_key)
            and isinstance(window, (list, tuple))
            and len(window) == 2
        ):
            state[window_key] = tuple(window)
    return state


#: In the kept Custom figure: the dataset it was drawn on, and the setup keys
#: that were that dataset's own (`dataset_setup.setup_keys_of_dataset`).
_CUSTOM_FIGURE_OF = "_custom_figure_of"


def _capture_custom_figure() -> dict[str, Any]:
    """The live plot settings as 🛠️ Custom keeps them: marked with the dataset
    they were set on and with what in them is that dataset's own."""
    from .data_source import current_dataset_token
    from .dataset_setup import setup_keys_of_dataset

    ss = st.session_state
    own = setup_keys_of_dataset(ss, FIGURE_TEXT_DEFAULTS)
    return {
        **_capture_quick_view_state(),
        _CUSTOM_FIGURE_OF: (current_dataset_token(ss), sorted(own)),
    }


def _kept_custom_figure() -> dict[str, Any] | None:
    """The settings 🛠️ Custom brings back on the open dataset, or ``None`` when
    none are kept. On another dataset than they were set on, what was that
    one's own (its screen, and the font and colors nobody changed) is the open
    dataset's instead."""
    from .data_source import current_dataset_token
    from .dataset_setup import opened_values

    ss = st.session_state
    snapshot = ss.get(_QUICK_VIEW_CUSTOM_STATE)
    if not isinstance(snapshot, dict):
        return None
    figure = dict(snapshot)
    dataset, own = figure.pop(_CUSTOM_FIGURE_OF, (None, ()))
    if dataset != current_dataset_token(ss):
        here = {**opened_values(FIGURE_TEXT_DEFAULTS), **_figure_screen(ss)}
        for key in own:
            figure.pop(key, None)
            if key in here:
                figure[key] = here[key]
    return figure


#: `global_*` keys that *mirror* a setting rather than hold one, so
#: they are left out of the drift check below. The highlight-span pair is an
#: older form of `global_highlight_style` that a saved design can still
#: hold; no widget draws it. Each `__num*` key is the typed box beside
#: a slider, registered the first time its popover renders. Neither is anything
#: the user set apart from the canonical key, which the check does compare.
_DRIFT_MIRROR_KEYS = frozenset(
    {"global_highlight_span_on", "global_highlight_span_mode"}
)
#: The highlight styles, in the order the Style control lists them.
_SPAN_STYLES = ("Mark text", "Mark border", "Underline")
#: The style the Style control shows while the highlight is off: the last one
#: in use, so switching the highlight back on keeps it.
_SPAN_STYLE_SHOWN_KEY = "_highlight_span_style_shown"
_NUMERIC_TWIN_SUFFIXES = ("__num", "__num_lo", "__num_hi")
_ABSENT = object()


#: Compare and the replay are ways of *viewing* a design, not part of it:
#: switching one on, or changing how the replay plays, leaves the design's
#: highlight where it is, and every view tile, Custom included, keeps them as
#: they are. (A saved design still records whether Compare was on and the
#: replay speed, so applying it restores them.) See `_is_view_mode_key`.
_VIEW_MODE_KEYS = frozenset(
    {
        SINGLE_COMPARE_TOGGLE,
        SINGLE_ANIMATE,
        SINGLE_PLAYBACK_SPEED,
        # How the replay plays.
        "global_autoplay",
        "global_highlight_current_word",
        "global_grow_fixations",
        "global_fade_fixations",
        "global_grow_start",
        "global_fade_opacity",
        "global_trail_fixations",
        "global_trail_length",
        "global_gaze_spotlight",
        "global_spotlight_size",
        "global_spotlight_shade",
        "global_estimate_onsets",
        "global_fixation_gap_ms",
        "global_anim_quality",
        "global_anim_grid_step_ms",
        "global_anim_max_frames",
    }
)
#: The dataset the applied design's baseline was taken on; see
#: `_active_quick_view`.
_QUICK_VIEW_DATASET = "_quick_view_dataset"


def forget_quick_view_dataset(session: MutableMapping[Any, Any], dataset: str) -> None:
    """Forget that the design baseline was taken on ``dataset`` once it is
    removed, so whatever opens next retakes it. A marker naming no dataset,
    not a missing one: `_active_quick_view` reads a missing marker as "the
    same dataset", which would keep the old baseline and drop the design's
    highlight on the next change."""
    if (session.get(_QUICK_VIEW_DATASET) or (None,))[0] == dataset:
        session[_QUICK_VIEW_DATASET] = (None, None)


def _is_drift_mirror(key: str) -> bool:
    return key in _DRIFT_MIRROR_KEYS or key.endswith(_NUMERIC_TWIN_SUFFIXES)


def _is_view_mode_key(key: object) -> bool:
    """Whether a session key sets how a design is viewed rather than the design
    (`_VIEW_MODE_KEYS`)."""
    return str(key) in _VIEW_MODE_KEYS


def _design_drifted(applied: dict[str, Any], current: dict[str, Any]) -> bool:
    """Whether the plot settings moved off the design that was applied.

    Every design key counts — a named view resets *all* of them to the widget
    defaults, so changing any plot control is a departure from it — except the
    mirrors above and the view-mode keys, which every view tile keeps as they
    are (`_is_view_mode_key`). A key present on only one side is compared
    against its widget default: a control registered late (its popover opened
    after the baseline was taken) at its default value has not been changed,
    while a key with no default (an explicit colour range) appearing *has*.
    """
    for key in applied.keys() | current.keys():
        if _is_drift_mirror(key) or _is_view_mode_key(key):
            continue
        default = _VIZ_WIDGET_DEFAULTS.get(key, _ABSENT)
        if applied.get(key, default) != current.get(key, default):
            return True
    return False


def _drift_to_custom(selected: str, applied: dict[str, Any]) -> str:
    """Drop the highlight to Custom, remembering the design it left."""
    ss = st.session_state
    ss[_QUICK_VIEW_SELECTION_KEY] = _CUSTOM_VIEW
    ss[_QUICK_VIEW_CUSTOM_STATE] = _capture_custom_figure()
    ss[_QUICK_VIEW_DRIFTED_FROM] = (selected, applied)
    ss.pop(_QUICK_VIEW_APPLIED_STATE, None)
    return _CUSTOM_VIEW


def _returned_to_design() -> str | None:
    """The design a drift left, once the settings are back on its baseline.

    Changing a setting reads Custom; changing it back restores every setting
    the design had, so the highlight goes back to it rather than staying
    Custom. Only the design that was left is checked —
    an explicit pick (`_apply_view_preset`, a save, Reset) forgets it.
    """
    ss = st.session_state
    drifted = ss.get(_QUICK_VIEW_DRIFTED_FROM)
    if not (isinstance(drifted, tuple) and len(drifted) == 2):
        return None
    name, applied = drifted
    saved = name.removeprefix(_DESIGN_SELECTION_PREFIX)
    still_exists = name in presets.VIEW_SETTINGS or (
        name != saved and saved in design_presets()
    )
    if not still_exists or not isinstance(applied, dict):
        ss.pop(_QUICK_VIEW_DRIFTED_FROM, None)
        return None
    if _design_drifted(applied, _capture_quick_view_state()):
        return None
    ss[_QUICK_VIEW_SELECTION_KEY] = name
    ss[_QUICK_VIEW_APPLIED_STATE] = applied
    ss.pop(_QUICK_VIEW_DRIFTED_FROM, None)
    return cast("str | None", name)


def forget_design_selection(state: MutableMapping[Any, Any]) -> None:
    """Recognize a restored figure from its settings when the rail next draws."""
    for key in (
        _QUICK_VIEW_SELECTION_KEY,
        _QUICK_VIEW_APPLIED_STATE,
        _QUICK_VIEW_DRIFTED_FROM,
    ):
        state.pop(key, None)


#: The figure's text and background defaults: constants, unlike the canvas
#: size and the screen `app.seed_canvas_state` resolves from the dataset.
FIGURE_TEXT_DEFAULTS: dict[str, Any] = {
    "global_scale_text_to_boxes": True,
    "global_line_spacing": float(DEFAULT_LINE_SPACING),
    "global_font_family": FONT_FAMILY,
    "global_text_color": WORD_LABEL_COLOR,
    "global_bg_choice": BG_CHOICES[0],
    # No widget owns this key (the swatch is a shadow of it), so it is
    # pinned here: without this a custom background is lost the first time
    # the user opens Corpus Analysis and the choice falls back to a preset.
    "global_bg_custom": DEFAULT_BACKGROUND_COLOR,
}


def fresh_settings(palette: str | None = None) -> dict[str, object]:
    """What a session that has changed nothing holds for the figure settings, as
    ``{session key: value}``: the rail's defaults under ``palette``'s colours, and
    what the app itself chose for this dataset."""
    fresh: dict[str, object] = {
        **_VIZ_WIDGET_DEFAULTS,
        **FIGURE_TEXT_DEFAULTS,
        "single_playback_speed": 1.0,
        "global_word_hover_fields": default_word_hover_fields(),
        "global_fixation_hover_fields": list(DEFAULT_FIXATION_HOVER_FIELDS),
    }
    if palette in PALETTES:
        fresh.update(presets.palette_state(palette))
        fresh["global_palette"] = DEFAULT_PALETTE
    if seeded := st.session_state.get(_HIGHLIGHT_SEEDED_KEY):
        fresh["global_highlight_column"] = seeded
    # A dataset of gaze samples alone opens with them shown.
    if isinstance(st.session_state.get(RAW_GAZE_SNAP_RESTORE_KEY), dict):
        fresh[_RAW_GAZE_LAYER] = True
    return fresh


def _initial_plot_design(current: dict[str, Any]) -> str:
    """Recognize the same stock figure on first visit, Share link or file restore."""
    ss = st.session_state
    palette = _active_palette()
    if palette is None:
        return _CUSTOM_VIEW
    defaults = {
        **_VIZ_WIDGET_DEFAULTS,
        **_palette_state(palette, _dataset_text_color(), include_compare=True),
        "global_x_field": "x",
        "global_y_field": "y",
    }
    # Samples-only datasets seed Raw gaze on as part of their stock scanpath.
    raw_default = isinstance(ss.get(RAW_GAZE_SNAP_RESTORE_KEY), dict) and ss.get(
        _RAW_GAZE_LAYER
    )
    for name in ("scanpath", "heatmap", "illustration", "gaze_over_time"):
        expected = {**defaults, **presets.VIEW_SETTINGS[name]}
        if raw_default:
            expected[_RAW_GAZE_LAYER] = True
        if all(
            _palette_match_key(value) == _palette_match_key(expected[key])
            for key, value in current.items()
            if key in expected
            and key != "global_palette"
            and not _is_view_mode_key(key)
            and not _is_drift_mirror(key)
        ):
            return name
    return _CUSTOM_VIEW


def retake_design_baseline() -> None:
    """Have the highlighted design preset retake its baseline on this run, as
    it does on a dataset switch (`_active_quick_view`): the settings it
    compares were just seeded afresh, which is not a departure from it."""
    st.session_state[_QUICK_VIEW_DATASET] = None


def _retake_baseline_on_dataset_switch() -> None:
    """Retake the highlighted design's baseline when another dataset opened.

    Another dataset re-seeds its own canvas size, highlight column and hover
    fields. That is the design meeting new data, not a departure from it, so a
    design that was in force stays highlighted: its baseline is retaken on the
    new dataset (the seeds have run by now).
    """
    ss = st.session_state
    from .data_source import current_dataset_token

    # The stored source choice is the concrete public corpus. A stale
    # public picker cannot move a design to another dataset.
    dataset = (current_dataset_token(ss), None)
    if ss.get(_QUICK_VIEW_DATASET, dataset) != dataset and isinstance(
        ss.get(_QUICK_VIEW_APPLIED_STATE), dict
    ):
        ss[_QUICK_VIEW_APPLIED_STATE] = _capture_quick_view_state()
    ss[_QUICK_VIEW_DATASET] = dataset


def _applied_design_highlight(selected: str) -> str:
    """The highlight for the applied design ``selected``: itself, or 🛠️ Custom
    once a plot setting drifted from its baseline (taken now when none is
    recorded)."""
    ss = st.session_state
    applied = ss.get(_QUICK_VIEW_APPLIED_STATE)
    if not isinstance(applied, dict):
        ss[_QUICK_VIEW_APPLIED_STATE] = _capture_quick_view_state()
        return selected
    if _design_drifted(applied, _capture_quick_view_state()):
        return _drift_to_custom(selected, applied)
    return selected


def _seed_quick_view_selection() -> str:
    """Highlight the design the current settings match, or 🛠️ Custom, when no
    valid selection is recorded; returns it."""
    ss = st.session_state
    current = _capture_quick_view_state()
    selected = _initial_plot_design(current)
    ss[_QUICK_VIEW_SELECTION_KEY] = selected
    if selected == _CUSTOM_VIEW:
        ss[_QUICK_VIEW_CUSTOM_STATE] = _capture_custom_figure()
    else:
        ss[_QUICK_VIEW_APPLIED_STATE] = current
    return selected


def _active_quick_view() -> str:
    """Keep the design-preset highlight in step with manual plot-control edits.

    Only a change to a plot setting drops the highlight to 🛠️ Custom; see
    `_design_drifted` for what is not one (narrowing the trial pool, for one).
    """
    ss = st.session_state
    selected = ss.get(_QUICK_VIEW_SELECTION_KEY)
    _retake_baseline_on_dataset_switch()
    # A `design:<name>` selection is valid while that design still
    # exists, and from here on is treated exactly like a built-in — including
    # the drift check below, so editing any control drops the highlight.
    if selected_design_name() in design_presets():
        return _applied_design_highlight(str(selected))
    if selected not in {*presets.VIEW_SETTINGS, _CUSTOM_VIEW}:
        return _seed_quick_view_selection()

    if selected == _CUSTOM_VIEW:
        returned = _returned_to_design()
        if returned is not None:
            return returned
        ss[_QUICK_VIEW_CUSTOM_STATE] = _capture_custom_figure()
        return _CUSTOM_VIEW

    return _applied_design_highlight(str(selected))


#: The static presets, after the Replay tile.
_VIEW_TILES = {
    "scanpath": (
        "Scanpath",
        "preset_scanpath",
        "Fixations and saccades over the text.",
    ),
    "heatmap": (
        "Heatmap",
        "heatmap",
        "Each word box colored by the total time spent on it (ms), with "
        "nothing else drawn.",
    ),
    "illustration": (
        "Illustration",
        "illustration",
        "A clean schematic: fixations snapped onto their lines, arced "
        "saccades, one saccade color, opaque markers.",
    ),
    "gaze_over_time": (
        "Gaze over time",
        "gaze_over_time",
        "Plot horizontal fixation position against seconds since the first fixation. "
        "The line stays flat for each fixation’s duration, then jumps to the next.",
    ),
    _CUSTOM_VIEW: (
        "Custom",
        "preset_custom",
        "Return to the figure you set up yourself, or see where to set one up.",
    ),
}


def static_plot_view(*, comparing: bool = False) -> str | None:
    """The displayed kind of static figure, independently of its palette or styling."""
    ss = st.session_state
    axes = ss.get("global_x_field", "x"), ss.get("global_y_field", "y")
    if not comparing and axes != ("x", "y"):
        return None
    if ss.get("global_show_heatmap") and not ss.get("global_show_fixations", True):
        return "heatmap"
    if (
        not comparing
        and ss.get("global_fixation_snap_to_line")
        and ss.get("global_saccade_render_mode") == "Arc"
    ):
        return "illustration"
    if (
        ss.get("global_show_fixations", True)
        or ss.get("global_show_saccades", True)
        or ss.get("global_show_raw_gaze")
    ):
        return "scanpath"
    return None


def clear_replay_layer_restore() -> None:
    """Keep the newly chosen layers when leaving the replay."""
    st.session_state.pop(AUTO_REPLAY_FIXATIONS, None)


def leave_animation() -> None:
    """Return to the static layers, including a view with both gaze layers off."""
    ss = st.session_state
    if ss.pop(AUTO_REPLAY_FIXATIONS, False):
        ss["global_show_fixations"] = False
    ss[SINGLE_ANIMATE] = False


def on_animation_change() -> None:
    """Give a replay a gaze layer when its static figure shows neither one."""
    ss = st.session_state
    if not ss[SINGLE_ANIMATE]:
        leave_animation()
    elif not (
        replay_draws_events() or spotlight_on() or ss.get("global_show_raw_gaze")
    ):
        ss["global_show_fixations"] = True
        ss[AUTO_REPLAY_FIXATIONS] = True


#: Designs the replay can't draw (a heatmap, snapped arcs, a time axis): the
#: Replay tile replays the Scanpath design instead.
_STILL_ONLY_VIEWS = frozenset({"heatmap", "illustration", "gaze_over_time"})


def _choose_animation(design: str | None) -> None:
    """Replay the current design: the Scanpath one from a still-only tile,
    otherwise (Scanpath, Custom, a saved preset) as it is, whatever its layers.

    A saved design has no tile of its own in the grid, so while it replays the
    lit Replay tile is the way back to its still figure. Any other lit
    Replay tile stays on: a static tile ends the replay."""
    if st.session_state.get(SINGLE_ANIMATE):
        if selected_design_name() is not None:
            leave_animation()
        return
    if design in _STILL_ONLY_VIEWS:
        _choose_plot_view("scanpath", design)
    st.session_state[SINGLE_ANIMATE] = True
    on_animation_change()


def start_animation() -> None:
    """Replay the figure on screen, as the Replay tile does; a replay
    already on stays on."""
    if not st.session_state.get(SINGLE_ANIMATE):
        _choose_animation(static_plot_view())


def _choose_plot_view(name: str, current: str | None) -> None:
    """A static view ends the replay. Custom brings back its own palette too,
    and opens its dialog when it has no other figure to bring back."""
    if name == _CUSTOM_VIEW and not _custom_figure_differs(current):
        # Leaving the replay of the lit Custom figure is a change of its own.
        replaying_custom = bool(st.session_state.get(SINGLE_ANIMATE)) and (
            current == _CUSTOM_VIEW
        )
        leave_animation()
        if not replaying_custom:
            dialogs.arm(dialogs.CustomPreset())
        return
    leave_animation()
    if name != current:
        keep = tuple(key for key in st.session_state if _is_view_mode_key(key))
        if name != _CUSTOM_VIEW:
            keep += (*_palette_keys(), "_palette_picked")
        _apply_view_preset(name, keep=keep, built_in=True)


def _custom_figure_differs(current: str | None) -> bool:
    """Whether 🛠️ Custom holds a hand-set figure other than ``current``'s.

    Lit, or with no edits kept (none made yet, or the ones kept are what is
    already drawn), it has nothing to bring back, so a click explains instead."""
    snapshot = _kept_custom_figure()
    return (
        current != _CUSTOM_VIEW
        and snapshot is not None
        and _design_drifted(snapshot, _capture_quick_view_state())
    )


#: Set by the Custom dialog's *Show the settings*: the next run scrolls the
#: rail to Customize.
_SHOW_CUSTOMIZE_KEY = "_rail_show_customize"


#: The 🔵 Raw gaze layer's switch, which `app.seed_raw_gaze_default` seeds.
_RAW_GAZE_LAYER = "global_show_raw_gaze"


def _palette_keys() -> frozenset[str]:
    """Every session key a palette writes, and the Palette selector's own."""
    return frozenset(
        {"global_palette"}.union(*(presets.palette_state(name) for name in PALETTES))
    )


def _draw_view_grid(
    grid: DeltaGenerator, *, design: str | None, has_time: bool, comparing: bool
) -> None:
    """Draw the preset tiles, one of them lit: Replay while the replay is on,
    otherwise the static design."""
    replay_on = bool(st.session_state.get(SINGLE_ANIMATE))
    current = None if replay_on else design
    if comparing and not replay_on and static_plot_view() == "illustration":
        current = static_plot_view(comparing=True)
    saved = selected_design_name()
    row = grid.columns(2, gap="small", wrap=False)
    row[0].button(
        "Replay",
        icon=ICONS["animate"],
        key="viz_view_animation",
        type="primary" if replay_on else "secondary",
        width="stretch",
        help=f"Stop the replay and return to “{saved}”."
        if replay_on and saved
        else "Replay the trial to see how gaze changes over time.",
        on_click=_choose_animation,
        args=(design,),
    )
    for index, (name, (label, icon, help_text)) in enumerate(_VIEW_TILES.items(), 1):
        if index % 2 == 0:
            row = grid.columns(2, gap="small", wrap=False)
        reason = _tile_unavailable(name, label, comparing=comparing, has_time=has_time)
        row[index % 2].button(
            label,
            key=f"viz_view_{name}",
            icon=ICONS[icon],
            type="primary" if current == name else "secondary",
            width="stretch",
            disabled=reason is not None,
            help=reason or f"{help_text} Right-click for more.",
            on_click=_choose_plot_view,
            args=(name, design),
        )
    context_menu.render(
        grid,
        [
            _animation_tile_menu(),
            *(
                _tile_menu(name, label, design, comparing=comparing, has_time=has_time)
                for name, (label, _icon, _help) in _VIEW_TILES.items()
            ),
            *(_design_menu(name) for name in design_presets()),
        ],
    )


def _tile_unavailable(
    name: str, label: str, *, comparing: bool, has_time: bool
) -> str | None:
    """Why the ``name`` preset tile can't be used now, or ``None``."""
    if name == "illustration" and comparing:
        return f"Turn off Compare trials to use {label}."
    if name == "gaze_over_time" and not has_time:
        return (
            "Both readings need recorded fixation onsets to compare gaze over time."
            if comparing
            else "This reading needs recorded fixation onsets to plot gaze over time."
        )
    return None


def _save_tile_as_design(name: str, current: str | None) -> None:
    """Apply the ``name`` tile, then ask for a name to save it under."""
    if name not in (current, _CUSTOM_VIEW):
        _choose_plot_view(name, current)
    if current_mode() != ADVANCED:
        switch_to_full()
    _ask_save_design()


def _tile_menu(
    name: str, label: str, current: str | None, *, comparing: bool, has_time: bool
) -> context_menu.Menu:
    """The right-click menu of one preset tile."""
    usable = (
        _tile_unavailable(name, label, comparing=comparing, has_time=has_time) is None
    )
    items: list[context_menu.Item | None] = []
    if usable and name != current:
        items.append(
            context_menu.Item(
                "apply", f"Apply {label}", partial(_choose_plot_view, name, current)
            )
        )
    # Custom is saved only while it is the figure on screen: applying it
    # first would ask about its settings rather than show them.
    if usable and (name != _CUSTOM_VIEW or name == current):
        items.append(
            context_menu.Item(
                "save",
                "Save as my preset…",
                partial(_save_tile_as_design, name, current),
            )
        )
    if name == _CUSTOM_VIEW:
        items.append(
            context_menu.Item("settings", "Show the settings", show_plot_settings)
        )
        # Offered whenever a hand-set figure is kept: comparing it with the
        # figure on screen takes a snapshot of every setting, too dear for
        # every run.
        if current != _CUSTOM_VIEW and isinstance(
            st.session_state.get(_QUICK_VIEW_CUSTOM_STATE), dict
        ):
            items.append(None)
            items.append(
                context_menu.Item(
                    "forget", "Forget my custom figure", forget_custom_figure
                )
            )
    return context_menu.Menu(f"viz_view_{name}", f"{label} preset", items)


def _animation_tile_menu() -> context_menu.Menu:
    """The Replay tile's right-click menu: its Playback settings (speed,
    trail), and the replay's video export."""
    return context_menu.Menu(
        "viz_view_animation",
        "Replay",
        [
            context_menu.settings_item("settings", "Playback settings…", "animation"),
            context_menu.Item("export", "Export video…", _export_video),
        ],
    )


def _export_video() -> None:
    """Start the replay and open Export, where its video is saved."""
    from ..shared.constants import SUBTAB_EXPORT

    start_animation()
    context_menu.open_subtab(SUBTAB_EXPORT)


def forget_custom_figure() -> None:
    """Drop the hand-set figure 🛠️ Custom would bring back; the figure on
    screen stays as it is."""
    st.session_state.pop(_QUICK_VIEW_CUSTOM_STATE, None)


def duplicate_design_preset(name: str) -> str | None:
    """Save a copy of the ``name`` design as "<name> copy" (or "copy 2", …),
    right after it in the list. Returns the copy's name."""
    saved = design_presets()
    if name not in saved:
        return None

    def named(suffix: str) -> str:
        # Within the 60 characters a saved or renamed name keeps.
        return name[: _DESIGN_NAME_CHARS - len(suffix)].rstrip() + suffix

    copy, n = named(" copy"), 2
    while copy in saved:
        copy = named(f" copy {n}")
        n += 1
    out: dict[str, dict[str, Any]] = {}
    for key, value in saved.items():
        out[key] = value
        if key == name:
            out[copy] = deepcopy(value)
    st.session_state[DESIGN_PRESETS_KEY] = out
    return copy


def design_row_key(name: str) -> str:
    """The widget key of the *My presets* row of the design ``name``.

    The browser finds a row by its ``st-key-`` class, which keeps only ASCII
    letters, digits, ``_`` and ``-``, so the name itself can't be the key: "My
    preset" and "My-preset", or two Hebrew names, would share a class and a
    right click could act on the other one. A position can't be either: a pick
    made while a delete or duplicate shifts the rows would land on a neighbour.
    A digest of the name is a valid class, differs per name, and a stale pick
    finds no menu instead of the wrong one.
    """
    digest = hashlib.sha256(name.encode()).hexdigest()[:16]
    return f"{_DESIGN_ROW_PREFIX}{digest}"


def _design_items(name: str) -> list[context_menu.Item | None]:
    """What a saved design's right-click menu and its ⋯ offer, ``None`` a
    divider."""
    return [
        # The preset on screen has nothing to apply.
        None
        if selected_design_name() == name
        else context_menu.Item("apply", "Apply", partial(_apply_view_preset, name)),
        context_menu.Item(
            "update",
            "Update with current settings…",
            partial(_ask_replace_design, name),
        ),
        None,
        context_menu.Item("rename", "Rename…", partial(_toggle_design_editor, name)),
        context_menu.Item(
            "duplicate", "Duplicate", partial(duplicate_design_preset, name)
        ),
        None,
        context_menu.Item("delete", "Delete…", partial(_ask_delete_design, name)),
    ]


def _design_menu(name: str) -> context_menu.Menu:
    """The right-click menu of the saved design ``name`` in *My presets*."""
    return context_menu.Menu(design_row_key(name), name, _design_items(name))


#: The rail's foldable sections, top to bottom.
RAIL_SECTIONS = ("view", "palette", "modes", "customize")
#: The sections this browser has folded away, as a set. Seeded once per session
#: from `RAIL_FOLD_COOKIE`; how the column is laid out, never the figure, so no
#: link, settings file or saved preset carries it.
_RAIL_FOLDED_KEY = "_rail_folded_sections"
#: Set once the reader folds or unfolds a section: only then is the cookie
#: written, so a browser that never touched a chevron keeps no cookie.
_RAIL_FOLD_CHOSEN_KEY = "_rail_fold_chosen"
RAIL_FOLD_COOKIE = "sps_rail_folded"
_RAIL_FOLD_COOKIE_MAX_AGE = 365 * 24 * 60 * 60


def parse_folded_sections(value: object) -> frozenset[str]:
    """The known section names in a ``RAIL_FOLD_COOKIE`` value (``view.modes``);
    anything else in it is ignored."""
    if not isinstance(value, str):
        return frozenset()
    return frozenset(part for part in value.split(".") if part in RAIL_SECTIONS)


def format_folded_sections(folded: Collection[str]) -> str:
    """The ``RAIL_FOLD_COOKIE`` value for ``folded``, in rail order."""
    return ".".join(name for name in RAIL_SECTIONS if name in folded)


def folded_sections() -> frozenset[str]:
    """The sections folded in this session, seeded from the browser's cookie."""
    ss = st.session_state
    if _RAIL_FOLDED_KEY not in ss:
        try:
            cookie = st.context.cookies.get(RAIL_FOLD_COOKIE)
        except Exception:  # no request behind the run (AppTest, bare mode)
            cookie = None
        ss[_RAIL_FOLDED_KEY] = parse_folded_sections(cookie)
    return frozenset(ss[_RAIL_FOLDED_KEY])


def _set_rail_section(name: str, *, fold: bool) -> None:
    folded = set(folded_sections())
    if fold:
        folded.add(name)
    else:
        folded.discard(name)
    st.session_state[_RAIL_FOLDED_KEY] = frozenset(folded)
    st.session_state[_RAIL_FOLD_CHOSEN_KEY] = True


def render_rail_fold_cookie(host: DeltaGenerator | ModuleType) -> None:
    """Keep the folded sections in a year-long cookie for the next visit.

    The container is drawn every run and holds the same-origin script only once
    the reader has used a chevron; the script writes the parent document's
    cookie, the one place a browser-side preference can live without an account.
    """
    box = host.container(key="rail_fold_cookie")
    if not st.session_state.get(_RAIL_FOLD_CHOSEN_KEY):
        return
    from scanpath_studio.ui.html_embed import embed_html_iframe

    with box:
        embed_html_iframe(rail_fold_cookie_script(folded_sections()), height=0)


def _scroll_rail_to_customize(host: DeltaGenerator | ModuleType) -> None:
    """Bring the rail's Customize section into view, once, after the Custom
    dialog's *Show the settings*. The container is drawn every run, so the
    script's coming and going moves nothing else in the rail."""
    box = host.container(key="rail_scroll")
    if not st.session_state.pop(_SHOW_CUSTOMIZE_KEY, False):
        return
    from scanpath_studio.ui.html_embed import (
        embed_html_iframe,
        scroll_to_section_script,
    )

    with box:
        embed_html_iframe(scroll_to_section_script("rail_customize_section"), height=0)


def rail_fold_cookie_script(folded: Collection[str]) -> str:
    """A same-origin script that keeps ``folded`` in a year-long cookie. Only
    known section names reach it, so the value needs no escaping."""
    value = format_folded_sections(folded)
    return (
        "<script>window.parent.document.cookie = "
        f'"{RAIL_FOLD_COOKIE}={value}; max-age={_RAIL_FOLD_COOKIE_MAX_AGE}; '
        'path=/; SameSite=Lax";</script>'
    )


def rail_section(
    host: DeltaGenerator | ModuleType, name: str, title: str, current: str = ""
) -> DeltaGenerator:
    """A rail section's label with a fold chevron, and the body under it.

    The body is always drawn and only hidden by CSS while folded, so its
    widgets keep their place and state; the folded label names the current
    pick, so the choice stays readable with the tiles away. While a guide runs
    every section shows, since its steps point into them; what is stored is
    left as it is.
    """
    state = st.session_state
    guiding = state.get("tutorial_active") or state.get("tour_mode") == "spotlight"
    folded = name in folded_sections() and not guiding
    # A module host (``st``) types its containers as ``Any``.
    section = cast("DeltaGenerator", host.container(key=f"rail_{name}_section"))
    head = section.container(
        key=f"rail_{name}_head{'_folded' if folded else ''}",
        horizontal=True,
        vertical_alignment="center",
        gap=None,
    )
    shown = f"{title} · {html.escape(current)}" if folded and current else title
    head.markdown(
        f'<div class="sps-control-label">{shown}</div>',
        unsafe_allow_html=True,
        width="content",
    )
    head.button(
        spoken(f"{'Show' if folded else 'Hide'} {title}"),
        key=f"rail_{name}_fold",
        icon=ICONS["menu_arrow" if folded else "menu_arrow_up"],
        type="tertiary",
        help=f"{'Show' if folded else 'Hide'} {title}.",
        on_click=_set_rail_section,
        args=(name,),
        kwargs={"fold": not folded},
    )
    return section.container(key=f"rail_{name}_body")


def _folded_preset_label(design: str | None) -> str:
    """What the folded Presets line names: a saved preset by its own name, a
    built-in tile by its label, and *Replay* while the replay is on (with
    the design's name when it isn't the Scanpath one)."""
    label = (
        selected_design_name()
        or _VIEW_TILES.get(design or _CUSTOM_VIEW, ("Custom",))[0]
    )
    if not st.session_state.get(SINGLE_ANIMATE):
        return label
    return "Replay" if design == "scanpath" else f"{label} + Replay"


def modes_summary() -> str:
    """What the folded Modes line names: the modes switched on, or *Off*."""
    on = [
        label
        for key, label in (
            (SINGLE_COMPARE_TOGGLE, "Compare"),
            (SINGLE_ANIMATE, "Playback"),
        )
        if st.session_state.get(key)
    ]
    return " + ".join(on) or "Off"


def _palette_tile_label(name: str) -> str:
    return {
        DEFAULT_PALETTE: "Colorblind-safe",
        "Print / grayscale": "Grayscale",
    }.get(name, name)


def _render_view_controls(
    host: DeltaGenerator | ModuleType, *, has_time: bool, slots: dict[str, Any] | None
) -> None:
    """Render the shared views, playback switch and palette at the top of the rail."""
    design = _active_quick_view()
    st.session_state["_custom_plot_in_use"] = (
        design == _CUSTOM_VIEW or design not in _VIEW_TILES
    )
    render_rail_fold_cookie(host)
    _scroll_rail_to_customize(host)
    view_body = rail_section(
        host,
        "view",
        "Presets",
        _folded_preset_label(design),
    )
    draw = partial(
        _draw_view_grid,
        view_body.container(key="tour_grp_views"),
        design=design,
        has_time=has_time,
    )
    if slots is None:
        draw(comparing=bool(st.session_state.get(SINGLE_COMPARE_TOGGLE)))
    else:
        # Wait for the comparison picker to resolve B, including another dataset.
        slots["view_tiles"] = draw
    _render_saved_designs(advanced_only(view_body, "rail_designs"))
    palette = _active_palette() or CUSTOM_PALETTE
    st.session_state["global_palette"] = palette
    palette_body = rail_section(
        host, "palette", "Palette", _palette_tile_label(palette)
    )
    grid = palette_body.container(key="rail_palette_tiles")
    names = list(PALETTES)
    if palette == CUSTOM_PALETTE:
        names.append(CUSTOM_PALETTE)
    row = []  # every even index, the first included, starts a row of two
    for index, name in enumerate(names):
        if index % 2 == 0:
            row = grid.columns(2, gap="small", wrap=False)
        label = _palette_tile_label(name)
        row[index % 2].button(
            f"{label} {spoken('selected')}" if name == palette else label,
            key=palette_tile_key(name),
            icon=ICONS["designs"] if name == CUSTOM_PALETTE else None,
            type="primary" if name == palette else "secondary",
            width="stretch",
            help=PALETTES[name]["description"]
            if name in PALETTES
            else "Your current colors.",
            on_click=_on_palette_change,
            args=(name,),
        )


def apply_palette(name: str) -> None:
    """Apply a palette by writing its colours into ``session_state``.

    Runs as a widget ``on_change`` callback — i.e. before the next rerun
    instantiates the colour pickers — so writing their keys here is picked up
    cleanly, exactly like ``_apply_view_preset``. Deliberately does *not* touch
    the background colour: that's a canvas/Experimental-Setup choice the user
    makes for their output medium, not part of the mark palette.

    ``CUSTOM_PALETTE`` is a no-op: it names the *absence* of a palette, so
    re-selecting it must not overwrite the colours the user just set by hand.
    """
    if name == CUSTOM_PALETTE:
        return
    preset = presets.Preset(
        _palette_state(name, _dataset_text_color(), include_compare=True)
    )
    ss = st.session_state
    preset.apply(cast("MutableMapping[str, object]", ss))
    # Picking colours on a stock view preserves the previous Custom snapshot.
    baseline = ss.get(_QUICK_VIEW_APPLIED_STATE)
    if ss.get(_QUICK_VIEW_SELECTION_KEY) in presets.VIEW_SETTINGS and isinstance(
        baseline, dict
    ):
        ss[_QUICK_VIEW_APPLIED_STATE] = {
            **baseline,
            **preset.values,
            "global_palette": name,
        }


def _palette_match_key(value: object) -> object:
    """Compare design values across JSON arrays, slider tuples and colour picker hex."""
    if isinstance(value, (tuple, list)):
        return tuple(_palette_match_key(item) for item in value)
    return value.lower() if isinstance(value, str) and value.startswith("#") else value


_PALETTE_STYLE_KEYS = tuple(
    sorted(
        {
            key
            for name in PALETTES
            for key in presets.palette_state(name, include_compare=True)
        }
    )
)


def _palette_style() -> tuple[Any, ...]:
    """All settings the palette picker would replace, including custom colours."""
    return tuple(
        _palette_match_key(st.session_state.get(key)) for key in _PALETTE_STYLE_KEYS
    )


def _active_palette() -> str | None:
    """Which palette the live colour keys match, or ``None`` once customized.

    A palette is one-way (it writes the ordinary colour keys and never reads
    them back), so without this the selector would keep reading
    "Default (colorblind-safe)" after the user has hand-edited one of its colours —
    naming a property the figure no longer has.
    """
    ss = st.session_state
    text_color = _dataset_text_color()
    for name in PALETTES:
        wanted = _palette_state(name, text_color)
        if all(
            _palette_match_key(ss.get(key)) == _palette_match_key(value)
            for key, value in wanted.items()
        ):
            return name
    return None


def _on_palette_change(name: str | None = None) -> None:
    if name is not None:
        st.session_state["global_palette"] = name
    name = cast("str | None", st.session_state.get("global_palette")) or DEFAULT_PALETTE
    if name != CUSTOM_PALETTE:
        # What "Custom" is a departure *from*, for the caption below.
        st.session_state["_palette_picked"] = name
    apply_palette(name)


# Field-option helpers — shared by the rail's selectors and the plot-config
# restore path (`url_state._restore_plot_config`) so both agree on what's valid for
# the current data.
#: Numeric fixation columns 'Color fixations by' never offers on its own:
#: identifiers and on-screen geometry, which say *which* fixation or *where* —
#: the figure already shows both — not something about it.
_COLOR_BY_EXCLUDED = frozenset(
    {
        "participant_id",
        "trial_id",
        "text_id",
        "screen_id",
        "screen_index",
        "fixation_id",
        "screen_fixation_id",
        "x",
        "y",
        "canvas_width",
        "canvas_height",
        "text",
        "image_path",
        WORD_KEY,
    }
)


def color_field_options(trial_fixations: pd.DataFrame) -> list[str]:
    """Columns offered in the 'Color fixations by' selector — the familiar fields
    in a preferred order, then the dataset's numeric and categorical columns, falling back
    to ``['duration_ms']``."""
    preferred_color_fields = [
        "duration_ms",
        "pass_index",
        "eye",
        "saccade_type",
        "saccade_amplitude",
        # EyeLink's own amplitudes, in degrees, kept distinct from the
        # pixel one above (and from each other — outgoing vs incoming saccade).
        "next_saccade_amplitude_deg",
        "prev_saccade_amplitude_deg",
        "word_id",
        "timestamp_ms",
        "is_regression",
        "progression",
        "gpt2_surprisal",
        "wordfreq_frequency",
        "subtlex_frequency",
        "universal_pos",
        "ptb_pos",
    ]
    fields = [f for f in preferred_color_fields if f in trial_fixations.columns]
    # The dataset can also supply a numeric measure or a categorical factor
    # such as condition. Identity, geometry and raw word text stay out.
    fields += [
        col
        for col in own_columns(trial_fixations)
        if col not in fields
        and col not in _COLOR_BY_EXCLUDED
        and (
            pd.api.types.is_numeric_dtype(trial_fixations[col])
            or pd.api.types.is_string_dtype(trial_fixations[col].dtype)
            or isinstance(trial_fixations[col].dtype, pd.CategoricalDtype)
        )
        and not pd.api.types.is_bool_dtype(trial_fixations[col])
    ]
    fields = fields or ["duration_ms"]
    # `(uniform)` leads and is the default: marker *size* already encodes
    # duration, so mapping duration to hue as well spends the colour channel on a
    # variable that's already shown. Colour-by is then an opt-in for a *second*
    # variable. "line" is likewise synthetic (not a real column): colour each
    # fixation by the text line it lands on, inferred from word geometry.
    return [UNIFORM_COLOR_FIELD] + fields + ["line"]


def hover_field_options(
    frame: pd.DataFrame | None, *, words: bool = False
) -> list[str]:
    """Scalar columns that can be added to a hover tooltip.

    Read off the columns, never the rows: a trial with no fixations still has
    the dataset's columns, and answering ``[]`` for it would make
    `_seed_viz_state` drop the user's hover picks as stale, for good, the moment
    a filter landed on one.
    """
    if frame is None:
        return []
    preferred = (
        [
            *default_word_hover_fields(),
            "first_fixation_duration_ms",
            "first_pass_gaze_duration_ms",
            "regression_path_duration_ms",
            "n_fixations",
        ]
        if words
        else [
            *DEFAULT_FIXATION_HOVER_FIELDS,
            "timestamp_ms",
            "pass_index",
            "eye",
            "saccade_type",
            "saccade_amplitude",
        ]
    )
    available = own_columns(frame)
    if words and {"x", "y", "height"} <= set(frame.columns):
        available.append("line_idx")  # geometry-derived in plots._word_label_hover
    result: list[str] = []
    for column in [*preferred, *available]:
        if column in available and column != "image_path" and column not in result:
            result.append(column)
    return result


def selected_hover_text(
    words: pd.DataFrame | None,
    fixations: pd.DataFrame,
    word_fields: Iterable[str] | None,
    fixation_fields: Iterable[str] | None,
) -> list[str]:
    """Selected text-valued tooltip columns that remain visible after masking.
    A dataset with no words table has no word fields to show."""
    selected = []
    for table, frame, fields in (
        ("Words", words, word_fields),
        ("Fixations", fixations, fixation_fields),
    ):
        if frame is None:
            continue
        names = cn.active(st.session_state, table.lower())
        for field in fields or ():
            if (
                field not in frame
                or field == WORD_KEY
                or (table == "Words" and field == "text")
            ):
                continue
            if not pd.api.types.is_numeric_dtype(frame[field]):
                selected.append(f"{table} · {names.label(field)}")
    return selected


@st.cache_data(show_spinner=False, max_entries=32)
def _axis_clock_available(
    _fixations: pd.DataFrame,
    cache_key: tuple[Any, ...],  # noqa: ARG001 — the cache key
) -> bool:
    return charts.has_clock(_fixations)


def numeric_field_options(
    trial_fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame | None = None,
    words: pd.DataFrame | None = None,
) -> list[str]:
    """Chart axes available across the fixations and recorded samples.

    ``words`` are the words the samples can be placed on, for the word-number
    axis of samples recorded without fixations."""
    fields: list[str] = [
        col
        for col in own_columns(trial_fixations)
        if col != charts.ELAPSED and pd.api.types.is_numeric_dtype(trial_fixations[col])
    ]
    if _axis_clock_available(trial_fixations, frame_fingerprint(trial_fixations)):
        fields.append(charts.ELAPSED)
    elif "timestamp_ms" in fields:
        fields.remove("timestamp_ms")
    if raw_gaze is not None and not raw_gaze.empty:
        if trial_fixations.empty:
            fields = []
        fields.extend(
            f for f in charts.SAMPLE_FIELDS if f in raw_gaze and f not in fields
        )
        # Samples recorded with a clock are numbered when the chart is drawn
        # (`chart_axes.with_sample_index`), so the sample number is always an axis.
        if charts.SAMPLE_INDEX not in fields:
            fields.append(charts.SAMPLE_INDEX)
        if charts.WORD_NUMBER not in fields and charts.placeable_on_words(
            raw_gaze, words
        ):
            fields.append(charts.WORD_NUMBER)
    return fields


# Word columns that look like a per-word boolean flag the user might want to
# highlight on the text (the OneStop answer/distractor spans first, then any
# other boolean column).
_PREFERRED_HIGHLIGHT_FIELDS = ["is_in_aspan", "is_in_dspan"]

#: The highlight column the app seeded itself, as opposed to one the user
#: picked: a seeded pick is re-derived when the dataset changes.
_HIGHLIGHT_SEEDED_KEY = "_global_highlight_column_seeded"


def highlight_column_options(words: pd.DataFrame | None) -> list[str]:
    """Boolean word columns offered in the 'Highlight words by' selector.

    The OneStop answer/distractor spans lead, followed by any other boolean
    column in the words frame, then the flagged and the tagged words while the
    dataset has any. Empty when there's nothing to highlight."""
    if words is None or words.empty:
        return []
    cols = [c for c in _PREFERRED_HIGHLIGHT_FIELDS if c in words.columns]
    for col in own_columns(words):
        if col not in cols and pd.api.types.is_bool_dtype(words[col]):
            cols.append(col)
    annotated = annotated_with(WORDS)
    for col, kind in ((FLAGGED_COLUMN, "flagged"), (TAGS_COLUMN, "tagged")):
        if kind in annotated or col in words.columns:
            cols.append(col)
    return cols


#: The rail's choices of a dataset's own columns (colour by, the highlight
#: column, the hover fields) held while the current data lacks them, by session
#: key: ``{"held": value, "fallback": what the control shows instead}``. A trip
#: to another dataset and back keeps the choice (`_hold_unavailable`); a choice
#: made in between, a reset, a design or a settings file replaces it
#: (`forget_set_aside_values`).
_SET_ASIDE_KEY = "_set_aside_values"


def forget_set_aside_values(session: MutableMapping[Any, Any] | None = None) -> None:
    """Forget every held choice: what was just applied decides the rail."""
    (st.session_state if session is None else session).pop(_SET_ASIDE_KEY, None)


def _hold_unavailable(
    state_key: str, options: list[Any], held: dict[str, Any], *, multi: bool = False
) -> None:
    """`drop_stale` (or `drop_stale_multi`) for one of the rail's column
    choices: bring back a value held earlier that ``options`` offer again, then
    drop what they don't, noting it in ``held`` for `_set_aside`."""
    _bring_back(state_key, options, multi=multi)
    before = deepcopy(st.session_state.get(state_key))
    (drop_stale_multi if multi else drop_stale)(state_key, options)
    if before is not None and st.session_state.get(state_key) != before:
        held[state_key] = before


def _set_aside(held: dict[str, Any]) -> None:
    """Hold what `_hold_unavailable` dropped, each with the fallback seeding has
    put in its place by now — the value a later choice is told apart from."""
    if not held:
        return
    ss = st.session_state
    aside = ss.setdefault(_SET_ASIDE_KEY, {})
    for state_key, value in held.items():
        aside[state_key] = {"held": value, "fallback": deepcopy(ss.get(state_key))}


def _bring_back(state_key: str, options: list[Any], *, multi: bool) -> None:
    """Restore a held value once ``options`` offer it again, while the control
    still shows its fallback; anything else there is a newer choice, and the
    held value is forgotten."""
    ss = st.session_state
    aside = ss.get(_SET_ASIDE_KEY) or {}
    entry = aside.get(state_key)
    if entry is None:
        return
    current = ss.get(state_key)
    if current != entry["fallback"]:
        aside.pop(state_key, None)
        return
    held = entry["held"]
    if multi:
        restored = [item for item in held if item in options]
        if restored != current:
            ss[state_key] = restored
            entry["fallback"] = list(restored)
        if len(restored) == len(held):
            aside.pop(state_key, None)
    elif held in options:
        ss[state_key] = held
        aside.pop(state_key, None)


# --- a colour range is *auto* until the user sets one -------------------------
# `api.plot_scanpath` leaves `fixation_color_range` / `heatmap_color_range` at `None`,
# and every builder then scales the figure to its own trial (a comparison, to A
# and B together).
#
# The canonical `global_*` key therefore means **explicit**: it is present only
# when a range was chosen — dragged or typed here, un-ticking *Auto*, or
# arriving on a Share link / saved config / saved design — and `None` reaches
# the builders otherwise, i.e. the API's rule, not a copy of it. The slider is
# a shadow instead (`_render_color_range`), showing the canonical value or
# (auto) the dataset span it is bounded by, so rendering it never pins a number into
# every link, config and bulk export. (Seeding the canonical key with the
# dataset's span would put the app's heatmap on the dataset's longest single
# fixation while the headless one used the trial's own per-word values.) The
# link's generic range sweep emits only a key that is present, and the config
# writer writes the figure's `None`.
_COLOR_RANGE_URL_PARAMS = {
    state_key: param for param, state_key in SHARE_FLOAT_RANGE_PARAMS.items()
}


def _color_range_view_key(state_key: str) -> str:
    """The shadow name of ``state_key``'s range slider (`shadow_widget_key`)."""
    return f"{state_key.removeprefix('global_')}_view"


def _color_range_auto_key(state_key: str) -> str:
    """The shadow name of ``state_key``'s *Auto* checkbox (`shadow_widget_key`)."""
    return f"{state_key.removeprefix('global_')}_auto"


def forget_color_range(state_key: str) -> None:
    """Put one colour range back to auto — per trial, like the API.

    Also drops the link param that may have set it: `url_state.apply_url_preset`
    re-seeds from `st.query_params` at the top of every rerun, so on a page
    opened from a Share link the range would otherwise come straight back.
    """
    st.session_state.pop(state_key, None)
    param = _COLOR_RANGE_URL_PARAMS.get(state_key)
    if param is not None:
        for spelling in link_spellings(param):
            st.query_params.pop(spelling, None)


def pin_word_heatmap_range(bounds: tuple[float, float]) -> None:
    """Use the current color bar's limits on subsequent readings. The rail's
    range and *Auto* are shadows of the setting, so they follow it."""
    st.session_state["global_heatmap_color_range"] = bounds


#: The reading's grain, in the order a per-word dwell groups by: one word of one
#: screen of one reading (the screen only on multipart data).
_WORD_DWELL_KEYS = ("participant_id", "trial_id", "screen_id", "word_id")


def heatmap_value_bounds(
    fixations: pd.DataFrame | None,
    words: pd.DataFrame | None,
    *,
    counts: bool = False,
) -> tuple[float, float] | None:
    """The span of the values a duration-weighted word-box heatmap maps, in ms.

    Single and comparison heatmaps sum durations by the fixation's assigned
    word. Refixations and rereading can push a word's dwell past the longest
    individual fixation. These suggested slider bounds use assignments
    available across the pool. Either endpoint can also be typed.

    Without a ``word_id`` the upper bound is a reading's whole dwell (no word
    can hold more); words-only data (no fixations) maps its own
    ``total_fixation_duration_ms``, as the figure's fallback does. ``None``
    when there is nothing to map. One groupby over the pool, cached on its
    fingerprint by :func:`_heatmap_value_bounds_cached`.

    ``counts`` gives the span of fixations per word instead (per reading
    without a ``word_id``); the words-only fallback has no counts to give.
    """
    if counts:
        return _fixation_count_bounds(fixations)
    if (
        fixations is not None
        and not fixations.empty
        and "duration_ms" in fixations.columns
    ):
        return _fixation_dwell_bounds(fixations)
    if words is not None and "total_fixation_duration_ms" in words.columns:
        values = pd.to_numeric(words["total_fixation_duration_ms"], errors="coerce")
        values = values[(values > 0) & np.isfinite(values)]
        if not values.empty:
            return float(values.min()), float(values.max())
    return None


def _fixation_count_bounds(
    fixations: pd.DataFrame | None,
) -> tuple[float, float] | None:
    """1 to the most fixations on one word (on one reading without a
    ``word_id``); ``None`` without fixations."""
    if fixations is None or fixations.empty:
        return None
    keys = [k for k in _WORD_DWELL_KEYS if k in fixations.columns]
    if "word_id" in keys and fixations["word_id"].notna().any():
        per_word = (
            fixations[fixations["word_id"].notna()]
            .groupby(keys, dropna=False, sort=False)
            .size()
        )
    else:
        per_word = fixations.groupby(
            [k for k in keys if k != "word_id"] or [np.zeros(len(fixations))],
            dropna=False,
            sort=False,
        ).size()
    return (1.0, float(per_word.max())) if len(per_word) else None


def _fixation_dwell_bounds(fixations: pd.DataFrame) -> tuple[float, float] | None:
    """The span of per-word dwell in ms over fixations that carry durations;
    when no word holds a positive dwell, the shortest fixation to a reading's
    whole dwell. ``None`` when no duration is positive."""
    duration = pd.to_numeric(fixations["duration_ms"], errors="coerce")
    duration = duration.where(np.isfinite(duration))
    keys = [k for k in _WORD_DWELL_KEYS if k in fixations.columns]
    if "word_id" in keys and fixations["word_id"].notna().any():
        frame = fixations[keys].assign(_d=duration)
        frame = frame[frame["word_id"].notna()]
        dwell = frame.groupby(keys, dropna=False, sort=False)["_d"].sum()
        values = dwell[(dwell > 0) & np.isfinite(dwell)]
        if not values.empty:
            return float(values.min()), float(values.max())
    positive = duration[duration > 0]
    if positive.empty:
        return None
    reading = [k for k in _WORD_DWELL_KEYS[:3] if k in fixations.columns]
    if reading:
        per_reading = positive.groupby(
            [fixations.loc[positive.index, k] for k in reading], dropna=False
        ).sum()
        upper = float(per_reading.max())
    else:
        upper = float(positive.sum())
    return float(positive.min()), upper


def _heatmap_bounds_for_rail(
    fixations: pd.DataFrame | None,
    words: pd.DataFrame | None,
    *,
    counts: bool = False,
) -> tuple[float, float] | None:
    """:func:`heatmap_value_bounds`, cached on the frames it actually reads.

    The words table is read only when the fixations carry no durations (the
    words-only fallback), so only then does it — and its fingerprint — enter
    the cache key; otherwise a change to the words cannot change the answer.
    """
    from scanpath_studio.dataio.data import frame_fingerprint

    words_used = (
        fixations is None or fixations.empty or "duration_ms" not in fixations.columns
    )
    if not words_used:
        words = None
    return _heatmap_value_bounds_cached(
        fixations,
        words,
        counts=counts,
        cache_key=(
            frame_fingerprint(fixations),
            None if words is None else frame_fingerprint(words),
        ),
    )


def _smoothed_bounds_for_rail(
    fixations: pd.DataFrame,
    words: pd.DataFrame | None,
    samples: pd.DataFrame | None,
    *,
    counts: bool,
) -> tuple[float, float] | None:
    """0 to the peak of the Smoothed heatmap of one trial's ``fixations``,
    ``words`` and shown raw gaze ``samples`` at the rail's blur, or ``None``
    when it draws none."""
    if fixations.empty:
        return None
    peak = _smoothed_peak_cached(
        fixations,
        words,
        samples,
        metric="counts" if counts else "duration_ms",
        sigma_px=rail_settings.heatmap_sigma_px(st.session_state),
        cache_key=tuple(
            None if frame is None else frame_fingerprint(frame)
            for frame in (fixations, words, samples)
        ),
    )
    return None if peak is None else (0.0, peak)


@st.cache_data(show_spinner=False, max_entries=8)
def _smoothed_peak_cached(
    _fixations: pd.DataFrame,
    _words: pd.DataFrame | None,
    _samples: pd.DataFrame | None,
    *,
    metric: str,
    sigma_px: float | None,
    cache_key: tuple[Any, ...],  # noqa: ARG001 — the cache key
) -> float | None:
    from scanpath_studio.figures.plots import smoothed_heatmap_peak

    return smoothed_heatmap_peak(
        _fixations, _words, _samples, metric=metric, sigma_px=sigma_px
    )


def _cheap_heatmap_bounds(
    fixations: pd.DataFrame | None, *, counts: bool = False
) -> tuple[float, float] | None:
    """Placeholder bounds for the greyed range while the heatmap is off.

    The shortest and longest single fixation — one vectorised pass and no
    groupby — or ``None`` when there is none (the range is then not drawn).
    The heatmap's own bounds (:func:`_heatmap_bounds_for_rail`)
    replace them once it is shown. For ``counts``, 1 to the fixation count.
    """
    if counts:
        n = 0 if fixations is None else len(fixations)
        return (1.0, float(n)) if n else None
    if (
        fixations is not None
        and not fixations.empty
        and "duration_ms" in fixations.columns
    ):
        duration = pd.to_numeric(fixations["duration_ms"], errors="coerce")
        duration = duration.where(np.isfinite(duration))
        duration = duration[duration > 0]
        if not duration.empty:
            return float(duration.min()), float(duration.max())
    return None


@st.cache_data(show_spinner=False, max_entries=8)
def _heatmap_value_bounds_cached(
    _fixations: pd.DataFrame | None,
    _words: pd.DataFrame | None,
    *,
    counts: bool,
    cache_key: tuple[Any, ...],  # noqa: ARG001 — the cache key
) -> tuple[float, float] | None:
    return heatmap_value_bounds(_fixations, _words, counts=counts)


def _render_color_range(
    host: DeltaGenerator,
    label: str,
    state_key: str,
    lo: float,
    hi: float,
    *,
    disabled: bool,
    reason: str,
    help: str | None = None,
    slider_format: str = "%d",
    number_format: str = "%d",
    step: float = 1.0,
    auto_text: str | None = None,
    distinct_ends: bool = False,
) -> None:
    """*Auto* checkbox + the ``[lo, hi]``-bounded range slider, in ``host``.

    ``auto_text`` says what *Auto* does, on the row's tooltip; a colour
    range's by default. ``distinct_ends`` ignores an edit that brings the two
    ends together, which an axis range can't draw.

    ``slider_format`` labels the handles, e.g. ``"%d ms"`` for a range in ms;
    the number boxes beside it keep a bare number.

    While the range is auto the slider sits at its full bounds and *Auto* is
    ticked; the figure is scaled to the trial, not to those bounds. Dragging the
    slider or typing a bound makes the range explicit (and un-ticks *Auto*), as
    does un-ticking *Auto* itself, which pins the bounds on screen — a
    dataset-wide scale, one click away. An explicit range is sticky across
    trials until *Auto* is ticked again.

    ``[lo, hi]`` is the span the data suggests. An explicit range is drawn —
    and reaches the figure — exactly as stored, never clamped to it: the
    slider's bounds widen to hold its endpoints when no remaining observation
    reaches them (a filter removed the trial with the extreme value, or the
    range came on a link built on other data), and the number boxes take any
    endpoint, beyond the observed span too.
    """
    ss = st.session_state
    explicit = rail_settings.explicit_pair(ss.get(state_key))
    if explicit is None:
        ss.pop(state_key, None)  # a malformed value is not a range
    else:
        lo = min(lo, float(math.floor(explicit[0])))
        hi = max(hi, float(math.ceil(explicit[1])))
        hi = hi if hi > lo else lo + 1.0
    shown = (
        (float(explicit[0]), float(explicit[1]))
        if explicit is not None
        else (float(lo), float(hi))
    )
    # Shadows (`shadow_widget_key`): *Auto* and the range show the setting and
    # write it only from their own callbacks. A change made elsewhere (a
    # settings file, a link, another trial's span) moves them to fresh keys,
    # so a closed menu's last-shown values have nowhere to land.
    view_key = shadow_widget_key(_color_range_view_key(state_key), shown, seed=False)
    auto_key = shadow_widget_key(
        _color_range_auto_key(state_key), explicit is None, seed=False
    )

    def _commit_view(view: object) -> None:
        if isinstance(view, (tuple, list)) and len(view) == 2:
            lo, hi = float(min(view)), float(max(view))
            if not (distinct_ends and lo == hi):
                ss[state_key] = (lo, hi)

    def _toggle_auto() -> None:
        if shadow_key_missing(auto_key):
            return
        if ss[auto_key]:
            forget_color_range(state_key)
        else:
            _commit_view(shown)

    auto_text = auto_text or (
        "Auto (default): the range fits each trial's values; in Compare, A and "
        "B share one range. Off: the same range applies to every trial. Dragging "
        "the range turns Auto off."
    )
    # *Auto* sits on the range's own line, ahead of the slider. Its
    # explanation joins the row title's tooltip: a `?` icon beside it would
    # squeeze "Auto" to "A…".
    auto_col, *range_cols = split_row(host, 2.2, *RANGE_W)
    auto_col.checkbox(
        "Auto",
        value=explicit is None,
        key=auto_key,
        on_change=_toggle_auto,
        disabled=current_form().grey(disabled, None)[0],
    )
    _range_slider(
        range_cols,
        label,
        key=view_key,
        min_value=lo,
        max_value=hi,
        step=step,
        slider_format=slider_format,
        number_format=number_format,
        disabled=disabled,
        on_change=_commit_view,
        help=gated_help(f"{help} {auto_text}" if help else auto_text, reason),
        # Any endpoint can be typed: the slider spans the data, but a common
        # scale often reaches past this pool's largest value.
        number_bounds=(None, None),
        value=shown,
    )


def _colorscale_label(name: str) -> str:
    """``Turbo (rainbow)``: a scale's name, tagged when it doesn't suit amounts."""
    note = COLORSCALE_NOTES.get(name)
    return f"{name} ({note[0]})" if note else name


def _colorscale_caution(host: DeltaGenerator, name: str | None) -> None:
    """Under a scale's menu: why the picked one doesn't suit amounts, if so."""
    if name in COLORSCALE_NOTES:
        host.caption(f":material/warning: {COLORSCALE_NOTES[name][1]}")


def _colorscale_picker(
    host: DeltaGenerator,
    label: str,
    key: str,
    *,
    disabled: bool,
    help_text: str | None,
    follow: str | None = None,
) -> None:
    """Commit a scale before the view and palette are inferred on the next run."""
    shown = st.session_state.get(key) or follow
    supported = shown in COLORSCALES
    displayed = shown if supported else COLORSCALES[0]
    pick_key = shadow_widget_key(f"{key}_pick", displayed, seed=False)

    def apply_scale() -> None:
        live = st.session_state.get(key)
        if follow is not None and not live:
            live = (
                st.session_state.get("global_heatmap_colorscale")
                or DEFAULT_HEATMAP_COLORSCALE
            )
        if disabled or shadow_key_missing(pick_key) or live != shown:
            return
        picked = st.session_state[pick_key]
        if picked != displayed:
            st.session_state[key] = "" if picked == follow else picked

    host.selectbox(
        label,
        COLORSCALES,
        key=pick_key,
        index=COLORSCALES.index(displayed),
        format_func=_colorscale_label,
        on_change=apply_scale,
        disabled=disabled,
        help=help_text,
        label_visibility="collapsed",
    )
    if not disabled and supported:
        stops = ", ".join(
            f"{color} {position * 100:g}%" for position, color in get_colorscale(shown)
        )
        host.html(
            f'<div role="img" aria-label="{shown} color scale, low to high" '
            'style="height:0.35rem;border-radius:2px;border:1px solid #80808066;'
            f'background:linear-gradient(to right,{stops})"></div>'
        )
        _colorscale_caution(host, shown)


#: The help on the duration-scale rows — shared with nothing else, but long
#: enough that the row code reads better without it inline.
_SCALE_HELP = (
    "Square root, Linear and Logarithmic use the duration limits below. "
    "Relative uses the shortest and longest fixations in this figure, so sizes "
    "can vary across figures."
)
_DURATION_BOUNDS_HELP = (
    "Durations at or below the lower limit get the smallest marker. Those at or "
    "above the upper limit get the largest. Relative ignores these limits."
)


def _render_duration_scale_rows() -> None:
    """The fixed duration scale: curve, duration bounds and the size key.

    One scale for both scanpaths of a comparison too (only the size *range* is
    per scanpath there), so none of the three carries Compare's gate. The bounds
    and the key are greyed, never hidden, on the relative scale.
    """
    form = current_form()
    scale_dis, scale_help = form.grey(False, _SCALE_HELP)
    # Keyless, like the colorscale picker: a keyed selectbox first painted in a
    # closed popover shows its first option rather than the seeded value — and a
    # link or settings file can seed any of them.
    options = list(MARKER_SIZE_SCALES)
    current = st.session_state.get("global_marker_size_scale")
    st.session_state["global_marker_size_scale"] = form.sub(
        "Scale", _SCALE_HELP
    ).selectbox(
        "Duration scale",
        options=options,
        index=options.index(current) if current in options else 0,
        format_func=lambda s: MARKER_SIZE_SCALES[s],
        disabled=scale_dis,
        help=scale_help,
        label_visibility="collapsed",
    )
    relative = st.session_state["global_marker_size_scale"] == "relative"
    _range_slider(
        form.sub("Durations", _DURATION_BOUNDS_HELP),
        "Durations (ms)",
        key="global_marker_duration_range",
        min_value=MARKER_DURATION_BOUNDS[0],
        max_value=MARKER_DURATION_BOUNDS[1],
        step=10,
        disabled=relative,
        slider_format="%d ms",
        number_format="%d",
        help=_DURATION_BOUNDS_HELP,
    )


#: "A" and "B", as the ⚖️ Compare popover's *Label A* / *Label B* and the
#: figure's A/B legend name them.
_COMPARE_SCANPATHS = (
    (0, "Scanpath A"),
    (1, "Scanpath B"),
    (2, "Scanpath C"),
    (3, "Scanpath D"),
)


def shown_compare_scanpaths() -> tuple[tuple[int, str], ...]:
    """A and B, then each of C and D that Compare has a row for: the
    scanpaths whose own styles the layer menus show."""
    try:
        extra = int(st.session_state.get(COMPARE_EXTRA_COUNT) or 0)
    except (TypeError, ValueError):
        extra = 0
    return _COMPARE_SCANPATHS[: 2 + max(0, min(extra, len(_COMPARE_SCANPATHS) - 2))]


def render_pattern_help(
    host: DeltaGenerator | ModuleType, fields: dict[str, Any]
) -> None:
    """The one place the ``{field}`` vocabulary is spelled out.

    Three surfaces speak this little language — the figure title/caption, the
    Compare A/B legend labels, and the bulk-export file-naming pattern — so a
    user needs one place to learn that ``{participant_id}`` is a thing.
    Rendered as a collapsed expander: it is reference material, not a
    control, and the rail is narrow.
    """
    if not fields:
        return
    from ..figures.export import TABLE_PATTERN_LABELS

    # `{table.field}` names are listed under their table's heading,
    # after the plain list, which they are kept out of.
    grouped: dict[str, list[str]] = {}
    plain = []
    for name in fields:
        table, dot, _rest = str(name).partition(".")
        if dot and table in TABLE_PATTERN_LABELS:
            grouped.setdefault(table, []).append(name)
        else:
            plain.append(name)
    sections = [
        f"**{TABLE_PATTERN_LABELS[table]}**\n\n"
        + "\n".join(f"- `{{{name}}}`" for name in sorted(grouped[table]))
        for table in TABLE_PATTERN_LABELS
        if table in grouped
    ]
    with host.expander("Available fields", expanded=False):
        st.markdown(
            "Use a field in braces to insert the trial's value. The list includes "
            "IDs, counts and table fields with one value per trial, written as "
            "`{table.field}`. Fields that vary within a trial, such as word "
            "surprisal, are not available.\n\n"
            + "\n".join(f"- `{{{name}}}`" for name in sorted(plain))
            + "".join(f"\n\n{section}" for section in sections)
            + "\n\nOther text appears exactly as you type it."
        )


def _trial_rows(
    frame: pd.DataFrame | None, trial_fixations: pd.DataFrame
) -> pd.DataFrame:
    """``frame``'s rows for the trial ``trial_fixations`` holds.

    Cached on the frame's fingerprint and the trial: ``frame`` is the filtered
    corpus, and slicing it by string ids is a full scan the rail would otherwise
    repeat on every rerun while *Title* or *Caption* is on."""
    if frame is None or frame.empty or trial_fixations.empty:
        return pd.DataFrame()
    ids = tuple(
        (column, str(trial_fixations[column].iloc[0]))
        for column in ("participant_id", "trial_id")
        if column in frame.columns and column in trial_fixations.columns
    )
    return _c_trial_rows(frame, frame_fingerprint(frame), ids)


@st.cache_data(show_spinner=False, max_entries=8)
def _c_trial_rows(
    _frame: pd.DataFrame,
    fingerprint: FrameKey,  # noqa: ARG001 — the cache key
    ids: tuple[Any, ...],
) -> pd.DataFrame:
    mask = pd.Series(True, index=_frame.index)
    for column, value in ids:
        mask &= _frame[column].astype(str) == value
    return cast("pd.DataFrame", _frame[mask])


def _selected_metadata_rows(trial_fixations: pd.DataFrame | None) -> dict[str, Any]:
    """The attached metadata tables' rows for the trial ``trial_fixations`` is
    — enough to name every field, whichever trial it is."""
    from ..dataio import metadata as md

    ids = {}
    if trial_fixations is not None and not trial_fixations.empty:
        for column in ("participant_id", "trial_id", "text_id"):
            if column in trial_fixations.columns:
                ids[column] = str(trial_fixations[column].iloc[0])
    return md.pattern_rows(
        ids.get("participant_id"), ids.get("trial_id"), ids.get("text_id")
    )


def render_pattern_input(
    host: DeltaGenerator | ModuleType,
    label: str,
    key: str,
    fields: dict[str, Any],
    *,
    help: str | None = None,
    placeholder: str | None = None,
    label_left: bool = False,
    editor: ModelMenu | None = None,
    disabled: bool = False,
    label_visibility: str = "visible",
    preview: bool = True,
) -> str:
    """A pattern text box with live validation and a rendered preview.

    Returns the pattern, or ``""`` when it names a field that does not exist —
    an invalid pattern must not reach a figure or a filename, and the error says
    which placeholder is wrong (see ``export.pattern_error``).

    ``placeholder`` is what an *empty* box falls back to, printed greyed inside
    the box itself. These boxes default to empty, so what you get if you type
    nothing is the one thing you need to know before typing — it should not
    need a hover to find.

    Pass it **only** where an empty box really does produce that string. The
    Compare A/B labels qualify (empty → the auto ``participant · trial``); the
    figure title/caption do not (empty → no title at all), and a placeholder
    there would promise the opposite of what happens.

    ``label_left`` opts into the ``label | field`` row (the rail's
    Title/Caption boxes). The error and the preview still span the full width
    below the row — they are the box's *output*, not a second field.

    ``disabled`` greys the box without touching its key (the Compare
    settings menu while Compare is off) — the same "your value is kept" contract
    as :func:`numeric_slider`. The error and preview still render, because they
    describe the pattern that *is* stored, not one being typed.
    """
    if label_left:
        current_form().field(
            "text_input",
            label,
            # `Form.field` draws through `fields.labeled`, which takes ``st`` too.
            host=cast("DeltaGenerator", host),
            key=key,
            editor=ModelMenu(),
            help=help,
            placeholder=placeholder,
            disabled=disabled,
        )
    elif editor is not None:
        editor.draw(
            host.text_input,
            label,
            key=key,
            help=help,
            placeholder=placeholder,
            disabled=disabled,
            label_visibility=label_visibility,
        )
    else:
        edit_model(
            host.text_input,
            label,
            key=key,
            help=help,
            placeholder=placeholder,
            disabled=disabled,
            label_visibility=label_visibility,
        )
    value = st.session_state.get(key, "")
    if not value or not preview:
        # `preview=False` (a switched-off title) asks nothing of ``fields``,
        # whose values are computed on demand.
        return ""
    error = pattern_error(value, fields)
    if error:
        host.error(error)
        return ""
    host.caption(f"{label} preview — **{render_pattern(value, fields)}**")
    return cast("str", value)


def seed_default(key: str, default: object) -> None:
    """Seed ``key``'s default if it has none yet. Never overwrites.

    Controls read the model when they mount. A link, settings file or history
    edit can change that value while its widget is closed.

    A **list** default is copied on the way in: ``_VIZ_WIDGET_DEFAULTS`` is a
    module-level table, so seeding a multiselect (``global_saccade_types``)
    with the list object itself would hand session state a live alias of the
    default, and one in-place edit anywhere would change it for the rest of the
    process.
    """
    if key in st.session_state:
        return
    try:
        st.session_state[key] = list(default) if isinstance(default, list) else default
    except StreamlitAPIException:
        # The key belongs to a widget already created this run (⚙ Compare
        # options / ⚙ Playback render in tabs.py before the rail). It is already
        # carrying its value, so there is nothing to seed.
        pass


def compare_style_defaults() -> dict[str, Any]:
    """Every per-scanpath comparison styling key → the value a session seeds.

    One table for the seeding below and for the share link, which leaves a
    style off the link while it still equals this (`url_state._link_defaults`).
    An empty label pattern uses the automatic trial label. Colour and opacity
    overrides stay absent until chosen: ``cmp{idx}_word_box_color`` follows the
    scanpath's own colour, and
    ``cmp{idx}_word_box_fill_color``, its absence being "the figure's fill", and
    ``cmp{idx}_raw_gaze_color``, its absence being "the scanpath's own colour",
    and ``cmp{idx}_heatmap_colorscale``, "the figure's colour scale".
    """
    defaults: dict[str, Any] = {}
    for idx, _ in _COMPARE_SCANPATHS:
        defaults.update(
            {
                f"cmp{idx}_fixation_color": compare_palette_color(idx),
                f"cmp{idx}_saccade_color": compare_palette_color(idx),
                f"cmp{idx}_saccade_style": "Solid",
                f"cmp{idx}_saccade_width": DEFAULT_SACCADE_WIDTH,
                f"cmp{idx}_marker_size_range": DEFAULT_MARKER_SIZE_RANGE,
                # Per-scanpath marker alpha. Default 0.7 matches the single-trial
                # default so overlapping fixations show through. `cmp{idx}_hollow_fixations`
                # has no widget: the palette (Print / grayscale draws B hollow),
                # a link or a settings file sets it.
                f"cmp{idx}_fixation_opacity": COMPARE_FIXATION_OPACITY,
                f"cmp{idx}_hollow_fixations": False,
                f"cmp{idx}_label_pattern": "",
                # The word-box outline; empty follows `cmp{idx}_fixation_color`.
                f"cmp{idx}_word_box_color": "",
                # The word-box fill; empty follows `global_word_box_fill_color`.
                f"cmp{idx}_word_box_fill_color": "",
                # The word-box outline's and fill's opacity; absent follows the
                # figure's `global_word_box_{line,fill}_opacity`.
                f"cmp{idx}_word_box_line_opacity": None,
                f"cmp{idx}_word_box_fill_opacity": None,
                # The raw-gaze samples; empty follows `cmp{idx}_fixation_color`.
                f"cmp{idx}_raw_gaze_color": "",
                # The heatmap's colour scale; empty follows the figure's.
                f"cmp{idx}_heatmap_colorscale": "",
            }
        )
    # B's, C's and D's own filters (A's are the rail's ordinary ones).
    for idx in range(1, MAX_COMPARE_SCANPATHS):
        defaults.update(
            {
                f"cmp{idx}_saccade_types": list(SACCADE_CLASS_ORDER),
                **{
                    f"cmp{idx}_fixclass_{cat}_mode": "Off"
                    for cat in FIXATION_FLAG_CATEGORIES
                },
                f"cmp{idx}_fixclass_short_threshold_ms": 80,
                f"cmp{idx}_fixclass_long_threshold_ms": 800,
            }
        )
    return defaults


def _seed_compare_styles() -> None:
    """Seed the per-scanpath comparison styling keys (so the collected dicts have
    values even when the relevant layer popover isn't open this run).

    The layer editors read the same values when their popovers open. C and D
    start in the current palette's colours for their letters, as A and B do
    once a palette is picked (`presets.palette_state`).
    """
    from scanpath_studio.figures.presets import palette_state

    palette = str(st.session_state.get("global_palette") or DEFAULT_PALETTE)
    for key, value in palette_state(palette, include_compare=True).items():
        if key.startswith(("cmp2_", "cmp3_")):
            seed_default(key, value)
    for key, default in compare_style_defaults().items():
        if not key.endswith(
            (
                "_word_box_color",
                "_word_box_fill_color",
                "_word_box_line_opacity",
                "_word_box_fill_opacity",
                "_raw_gaze_color",
                "_heatmap_colorscale",
            )
        ):
            seed_default(key, default)


def _render_compare_fix_styles(*, uniform: bool = True) -> None:
    """The fixation styling of scanpath B, then of C and D when Compare draws
    them, rendered in the Fixations popover straight under the *Marker*
    group — which, in Compare, is scanpath A's (its colour, size and opacity
    rows write A's ``cmp0_*`` keys).

    The scanpath's name as the group title and a caption per row
    (`Form.sub`). The widgets keep the prefixed label as their accessible name;
    only the visible text is shortened. With a colour-by column the markers are
    filled by it, so the scanpath's colour is captioned as their *Outline*."""
    for idx, name in shown_compare_scanpaths()[1:]:
        _render_compare_fix_group(idx, name, uniform=uniform)


def _render_compare_fix_group(idx: int, name: str, *, uniform: bool) -> None:
    """One scanpath's group of fixation rows: colour, size and opacity."""
    caption = "Color" if uniform else "Outline"
    _compare_fixation_color_picker(
        current_form()
        .heading(name, _COMPARE_SCANPATH_HELP[idx])
        .sub(caption, None if uniform else _COMPARE_OUTLINE_HELP),
        idx,
    )
    _compare_size_slider(
        idx,
        "This scanpath's smallest and largest marker diameter, in px.",
    )
    _compare_opacity_slider(idx)


_COMPARE_OUTLINE_HELP = (
    "The color-by column fills the markers, so this color outlines them."
)


def _compare_fixation_color_picker(host: DeltaGenerator, idx: int) -> None:
    """One scanpath's flat fixation colour, ``cmp{idx}_fixation_color``."""
    disabled, _ = current_form().grey(False, None)
    edit_model(
        host.color_picker,
        f"{_COMPARE_SCANPATHS[idx][1]} — fixation color",
        key=f"cmp{idx}_fixation_color",
        disabled=disabled,
        label_visibility="collapsed",
    )


def _compare_size_slider(idx: int, help: str) -> None:
    """One scanpath's marker size range, ``cmp{idx}_marker_size_range``."""
    _range_slider(
        current_form().sub("Size", help),
        f"{_COMPARE_SCANPATHS[idx][1]} — marker size range",
        key=f"cmp{idx}_marker_size_range",
        min_value=4,
        max_value=40,
        help=help,
    )


def _compare_opacity_slider(idx: int) -> None:
    """One scanpath's marker opacity, ``cmp{idx}_fixation_opacity``."""
    numeric_slider(
        current_form().sub("Opacity"),
        f"{_COMPARE_SCANPATHS[idx][1]} — opacity",
        key=f"cmp{idx}_fixation_opacity",
        min_value=field_bounds("fixation_opacity")[0],
        max_value=field_bounds("fixation_opacity")[1],
        step=0.05,
        slider_format="%.2f",
        help="Marker opacity for this scanpath (1.0 = fully opaque).",
    )


#: The tooltip already leads with the group's title ("Scanpath A — …"), so
#: these start at what follows it.
_COMPARE_SCANPATH_HELP = {
    0: "The selected trial.",
    1: "The trial it is compared with.",
    2: "The third reading.",
    3: "The fourth reading.",
}


def _compare_saccade_color_picker(host: DeltaGenerator, idx: int) -> None:
    """One scanpath's saccade colour, ``cmp{idx}_saccade_color``."""
    disabled, _ = current_form().grey(False, None)
    edit_model(
        host.color_picker,
        f"{_COMPARE_SCANPATHS[idx][1]} — saccade color",
        key=f"cmp{idx}_saccade_color",
        disabled=disabled,
        label_visibility="collapsed",
    )


_SACCADE_DASH_LABELS = {
    "Solid": "━━━━ Solid",
    "Dashed": "━ ━ ━ Dashed",
    "Dotted": "······ Dotted",
    "Dash-dot": "━·━·━ Dash-dot",
}


def _compare_saccade_line_rows(idx: int) -> None:
    """One scanpath's saccade *Style* and *Width* rows (``cmp{idx}_saccade_*``)."""
    name = _COMPARE_SCANPATHS[idx][1]
    form = current_form()
    disabled, _ = form.grey(False, None)
    edit_model(
        form.sub("Style").selectbox,
        f"{name} — line style",
        options=list(SACCADE_DASH_OPTIONS.keys()),
        format_func=_SACCADE_DASH_LABELS.__getitem__,
        key=f"cmp{idx}_saccade_style",
        disabled=disabled,
        label_visibility="collapsed",
    )
    numeric_slider(
        form.sub("Width"),
        f"{name} — line width",
        key=f"cmp{idx}_saccade_width",
        min_value=SACCADE_WIDTH_BOUNDS[0],
        max_value=SACCADE_WIDTH_BOUNDS[1],
        step=0.5,
        slider_format="%.1f px",
        number_format="%.1f",
    )


def _render_compare_saccade_styles() -> None:
    """The saccade styling of scanpath B, then of C and D when Compare draws
    them, rendered in the Saccades popover under scanpath A's group — the
    popover's *Line* group, retitled in Compare, whose colour, style and width
    rows write A's ``cmp0_*`` keys. Laid out like
    :func:`_render_compare_fix_styles`."""
    for idx, name in shown_compare_scanpaths()[1:]:
        _compare_saccade_color_picker(
            current_form().heading(name, _COMPARE_SCANPATH_HELP[idx]).sub("Color"),
            idx,
        )
        _compare_saccade_line_rows(idx)


def _render_heatmap_blur_row(
    fixations: pd.DataFrame,
    words: pd.DataFrame | None,
    samples: pd.DataFrame | None,
    *,
    disabled: bool,
    reason: str | None,
) -> None:
    """``Blur | ☑ Auto | σ px``: the Smoothed heatmap's Gaussian σ.

    The box always shows the σ in use: on Auto, the one the figure computes
    from this trial's ``fixations``, ``words`` and shown raw gaze ``samples``
    (`plots.interpolated_sigma_px`, greyed); off, the fixed one,
    ``global_heatmap_sigma_px``. It is a shadow of that key, so Auto's value is
    never written over the user's own."""
    from scanpath_studio.figures.plots import heatmap_data_extent, interpolated_sigma_px

    auto, rest = current_form().check(
        "Blur",
        gated_help(
            "Smoothed only: the Gaussian blur's σ, in px. Auto: 2% of the "
            "larger span of fixations, word boxes and shown raw gaze, at least 8 px.",
            reason,
        ),
        label="Auto",
        key="global_heatmap_sigma_auto",
        editor=ModelMenu(),
        disabled=disabled,
    )
    view_key = "_heatmap_sigma_view"
    if auto:
        extent = heatmap_data_extent(fixations, words, samples)
        if extent is None:
            shown = DEFAULT_HEATMAP_SIGMA_PX
        else:
            x_min, x_max, y_min, y_max = extent
            shown = interpolated_sigma_px(x_max - x_min, y_max - y_min)
    else:
        shown = st.session_state.get(
            "global_heatmap_sigma_px", DEFAULT_HEATMAP_SIGMA_PX
        )
    st.session_state[view_key] = round(float(shown), 1)

    def _apply() -> None:
        if shadow_key_missing(view_key):
            return
        st.session_state["global_heatmap_sigma_px"] = float(st.session_state[view_key])

    box_col, unit_col = split_row(rest, 0.75, 0.25)
    box_col.number_input(
        "Blur σ (px)",
        min_value=HEATMAP_SIGMA_BOUNDS[0],
        max_value=HEATMAP_SIGMA_BOUNDS[1],
        step=1.0,
        format="%.1f",
        key=view_key,
        on_change=_apply,
        disabled=current_form().grey(disabled or auto, None)[0],
        label_visibility="collapsed",
    )
    row_label(unit_col, "px", muted=True)


def _render_colorbar_rows(bar: str, *, disabled: bool, reason: str | None) -> None:
    """One colour scale's bar: ``Color bar | ☑ Show | orientation``, then the
    tick labels' angle and size — for ``bar``, one of the `COLOR_BARS`.

    Each bar has its own keys, so they can be styled apart. ``disabled`` greys all four (the scale itself is idle) without
    touching a stored value."""
    form = current_form()
    shown, rest = form.check(
        "Color bar",
        gated_help(
            "The scale's legend: right of the plot (Vertical) or below it "
            "(Horizontal).",
            reason,
        ),
        key=f"global_show_{bar}_colorbar",
        editor=ModelMenu(),
        disabled=disabled,
    )
    idle = disabled or not shown
    edit_model(
        rest.radio,
        "Color bar orientation",
        options=choice(f"{bar}_colorbar_orientation").values,
        horizontal=True,
        key=f"global_{bar}_colorbar_orientation",
        disabled=current_form().grey(idle, None)[0],
        label_visibility="collapsed",
    )
    angle_help = gated_help("Tick-label angle, in degrees.", reason)
    numeric_slider(
        form.sub("Angle", angle_help),
        "Tick label angle",
        key=f"global_{bar}_colorbar_tickangle",
        min_value=-90,
        max_value=90,
        step=15,
        disabled=idle,
        help=angle_help,
    )
    size_help = gated_help("Tick-label size, in px.", reason)
    numeric_slider(
        form.sub("Size", size_help),
        "Tick label size",
        key=f"global_{bar}_colorbar_tickfont_size",
        min_value=6,
        max_value=20,
        disabled=idle,
        help=size_help,
    )
    # The bar's own size — its thickness in px,
    # and its length as a fraction of the plot's side (Auto: a third of the
    # height upright, 0.6 of the width lying down).
    thickness_help = gated_help("How thick the bar is, in px. Default 14.", reason)
    numeric_slider(
        form.sub("Thickness", thickness_help),
        "Color bar thickness",
        key=f"global_{bar}_colorbar_thickness",
        min_value=COLORBAR_THICKNESS_BOUNDS[0],
        max_value=COLORBAR_THICKNESS_BOUNDS[1],
        disabled=idle,
        help=thickness_help,
    )
    length_help = gated_help(
        "How long the bar is, as a share of the plot's side. Auto: a third of "
        "its height when vertical, 0.6 of its width when horizontal.",
        reason,
    )
    auto_col, length_col = split_row(form.sub("Length", length_help), 0.4, 0.6)
    auto_length = edit_model(
        auto_col.checkbox,
        "Auto",
        key=f"global_{bar}_colorbar_length_auto",
        disabled=current_form().grey(idle, None)[0],
        help=length_help,
    )
    edit_model(
        length_col.number_input,
        "Color bar length",
        min_value=COLORBAR_LENGTH_BOUNDS[0],
        max_value=COLORBAR_LENGTH_BOUNDS[1],
        step=0.05,
        format="%.2f",
        key=f"global_{bar}_colorbar_length",
        disabled=current_form().grey(idle or auto_length, None)[0],
        label_visibility="collapsed",
    )


def _render_marker_outline_row(
    *, comparing: bool, identity_outline: bool = False
) -> None:
    """``Outline | width px | colour`` under 👁️ Fixations."""
    outline_help = (
        "Width in px (0 draws none) and color of the ring around each filled "
        "marker. Hollow markers are outlined in the marker color."
        + (" Shared by both scanpaths." if comparing else "")
    )
    form = current_form()
    width_col, unit_col, color_col = split_row(
        form.sub("Outline", outline_help), 0.5, 0.16, 0.34
    )
    # Greyed with the rest of 👁️ Fixations while the section is off.
    off = form.grey(identity_outline, None)[0]
    edit_model(
        width_col.number_input,
        "Marker outline width",
        min_value=FIXATION_OUTLINE_WIDTH_BOUNDS[0],
        max_value=FIXATION_OUTLINE_WIDTH_BOUNDS[1],
        step=0.25,
        format="%.2f",
        key="global_fixation_outline_width",
        disabled=off,
        help=outline_help,
        label_visibility="collapsed",
    )
    row_label(unit_col, "px", muted=True)
    edit_model(
        color_col.color_picker,
        "Marker outline color",
        key="global_fixation_outline_color",
        disabled=off or st.session_state["global_fixation_outline_width"] == 0,
        label_visibility="collapsed",
    )


#: ``colour | opacity slider + box`` inside one ⬚ Word boxes row: the swatch
#: takes only what it needs and the opacity fills the rest of the line.
_COLOR_OPACITY_W = (1.0, 4.5)


def _box_opacity(
    host: DeltaGenerator,
    *,
    key: str,
    label: str,
    help: str,
) -> None:
    """One ⬚ Word boxes opacity (outline or fill), drawn beside its colour.
    ``key`` is ``global_<option>``, and the slider spans the option's whole
    range."""
    lo, hi = field_bounds(key.removeprefix("global_"))
    numeric_slider(
        host,
        label,
        key=key,
        min_value=lo,
        max_value=hi,
        step=0.01,
        number_format="%.2f",
        help=help,
    )


_LINE_OPACITY_HELP = "Outline opacity; 0 hides it."
_FILL_OPACITY_HELP = "How strongly the fill shows; 0 draws outlines only."

#: The fill is drawn at its own opacity, 0.05 by default — a tint, under
#: which a picked colour barely shows. So picking a fill colour while the
#: opacity is below `_FILL_SHOWS_FROM` raises it to `_FILL_PICKED_OPACITY`,
#: still light enough for the text, fixations and image to read through.
_FILL_SHOWS_FROM = 0.15
_FILL_PICKED_OPACITY = 0.2
_FILL_PICK_NOTE = (
    f"Picking a color raises an opacity below {_FILL_SHOWS_FROM:.2f} to "
    f"{_FILL_PICKED_OPACITY:.2f} so the color shows."
)


def _show_picked_fill(key: str = "global_word_box_fill_opacity") -> None:
    """Make the fill visible when its previous opacity would hide the chosen color."""
    try:
        opacity = float(
            cast("float | str", st.session_state.get(key))
            if st.session_state.get(key) is not None
            else st.session_state.get(
                "global_word_box_fill_opacity", WORD_BOX_FILL_OPACITY
            )
        )
    except (TypeError, ValueError):
        opacity = WORD_BOX_FILL_OPACITY
    if opacity < _FILL_SHOWS_FROM:
        st.session_state[key] = _FILL_PICKED_OPACITY


def _compare_follow_color_picker(
    host: DeltaGenerator,
    idx: int,
    part: str,
    *,
    follow: str,
    help: str,
    what: str,
    disabled: bool = False,
) -> None:
    """One scanpath's ``part`` colour, ``cmp{idx}_{part}_color`` — the word-box
    outline (``"word_box"``), its fill (``"word_box_fill"``) or the raw-gaze samples
    (``"raw_gaze"``); ``what`` names it in the widget's label.

    The picker is a shadow of that key: it shows the colour actually drawn —
    ``follow`` until one is picked — and only a pick writes the override, so an
    untouched colour keeps following ``follow`` when that changes. Picking
    ``follow`` itself again goes back to following it."""
    key = f"cmp{idx}_{part}_color"
    shown = st.session_state.get(key) or follow
    pick_key = shadow_widget_key(f"{key}_pick", shown, seed=False)

    def _apply() -> None:
        if shadow_key_missing(pick_key):
            return
        picked = st.session_state[pick_key]
        st.session_state[key] = "" if picked.lower() == follow.lower() else picked
        if part == "word_box_fill":
            _show_picked_fill(f"cmp{idx}_word_box_fill_opacity")

    disabled, tip = current_form().grey(disabled, help)
    host.color_picker(
        f"{_COMPARE_SCANPATHS[idx][1]} — {what} color",
        value=shown,
        key=pick_key,
        on_change=_apply,
        disabled=disabled,
        help=tip,
        label_visibility="collapsed",
    )


def _compare_fixation_color(idx: int) -> str:
    """The fixation colour one scanpath wears in Compare."""
    return cast(
        "str",
        st.session_state.get(f"cmp{idx}_fixation_color") or compare_palette_color(idx),
    )


def _compare_follow_opacity(
    host: DeltaGenerator, idx: int, part: str, *, label: str, help: str
) -> None:
    """One scanpath's word-box ``part`` opacity (``"line"`` / ``"fill"``),
    ``cmp{idx}_word_box_{part}_opacity``.

    A shadow like `_compare_follow_color_picker`: the slider shows the opacity
    drawn — the figure's ``global_word_box_{part}_opacity`` until one is set
    here — and only a change writes the override; setting the figure's value
    again goes back to following it."""
    key = f"cmp{idx}_word_box_{part}_opacity"
    defaults = {"line": WORD_BOX_LINE_OPACITY, "fill": WORD_BOX_FILL_OPACITY}
    follow = float(
        st.session_state.get(f"global_word_box_{part}_opacity", defaults[part])
    )
    own = st.session_state.get(key)
    shown = float(own) if own is not None else follow
    pick_key = shadow_widget_key(f"{key}_pick", shown, seed=False)

    def _apply(picked: float) -> None:
        picked = float(picked)
        if abs(picked - follow) < 1e-9:
            st.session_state.pop(key, None)
        else:
            st.session_state[key] = picked

    lo, hi = field_bounds(f"word_box_{part}_opacity")
    numeric_slider(
        host,
        f"{_COMPARE_SCANPATHS[idx][1]} — {label}",
        key=pick_key,
        min_value=lo,
        max_value=hi,
        step=0.01,
        number_format="%.2f",
        help=help,
        value=shown,
        on_change=_apply,
    )


def _render_compare_box_groups(fill_help: str) -> None:
    """The word boxes per scanpath, for the static comparison — laid out like
    the Fixations popover's Compare groups: scanpath A's group (its *Line* and
    *Fill* rows) where the *Box* group is, then scanpath B's.

    Each reading's boxes are outlined in its own colour — its fixation colour
    until one is picked here, so A and B stay apart by default — and filled in
    its own, the figure's fill until one is picked. Each row's opacity is that
    scanpath's too, the figure's until one is set."""
    figure_fill = (
        st.session_state.get("global_word_box_fill_color") or WORD_BOX_FILL_COLOR
    )
    form = current_form()
    for idx, name in shown_compare_scanpaths():
        line_help = f"{name}'s word-box outline color. Defaults to its fixation color."
        line_col, line_opacity_col = split_row(
            form.heading(
                name,
                _COMPARE_SCANPATH_HELP[idx]
                + (
                    " Line and fill colors and opacities are set per scanpath."
                    if idx == 0
                    else ""
                ),
            ).sub("Line", line_help),
            *_COLOR_OPACITY_W,
        )
        _compare_follow_color_picker(
            line_col,
            idx,
            "word_box",
            follow=_compare_fixation_color(idx),
            help=line_help,
            what="word box line",
        )
        this_fill_help = f"{name}'s word-box fill color. {fill_help}"
        fill_col, fill_opacity_col = split_row(
            form.sub("Fill", this_fill_help), *_COLOR_OPACITY_W
        )
        _compare_follow_color_picker(
            fill_col,
            idx,
            "word_box_fill",
            follow=figure_fill,
            help=this_fill_help,
            what="word box fill",
        )
        # Each reading's own outline and fill opacity.
        _compare_follow_opacity(
            line_opacity_col,
            idx,
            "line",
            label="word box line opacity",
            help=f"{name}'s outline opacity; 0 hides it. Defaults to the figure's.",
        )
        _compare_follow_opacity(
            fill_opacity_col,
            idx,
            "fill",
            label="word box fill opacity",
            help=f"{name}'s fill opacity; 0 draws outlines only. Defaults to "
            "the figure's.",
        )


def _compare_heatmap_colorscale_row(
    idx: int, *, disabled: bool, reason: str | None
) -> None:
    """One scanpath's group title and heatmap *Colors* row, for the comparison:
    ``cmp{idx}_heatmap_colorscale``, the figure's colour scale until one is
    picked. The metric, scaling and range above are shared, so A and B stay on
    one scale; two different colour scales get a colour bar each.

    Only a pick writes an override. Picking the figure's scale restores
    inheritance, including later palette changes."""
    name = _COMPARE_SCANPATHS[idx][1]
    key = f"cmp{idx}_heatmap_colorscale"
    follow = (
        st.session_state.get("global_heatmap_colorscale") or DEFAULT_HEATMAP_COLORSCALE
    )
    form = current_form()
    help_text = gated_help(
        f"{name}'s heatmap color scale, on the range both share. Defaults to "
        "the figure's.",
        reason,
    )
    disabled, tip = form.grey(disabled, help_text)
    field = form.heading(
        name,
        _COMPARE_SCANPATH_HELP[idx]
        + (
            " The color scale is set per scanpath; the rest is shared."
            if idx == 0
            else ""
        ),
    ).sub("Colors", help_text)
    _colorscale_picker(
        field,
        f"{name} — heatmap colors",
        key,
        disabled=disabled,
        help_text=tip,
        follow=follow,
    )


def _compare_raw_gaze_color_row(idx: int, *, disabled: bool) -> None:
    """One scanpath's group title and raw-gaze *Color* row, for the comparison:
    its samples' colour, ``cmp{idx}_raw_gaze_color`` — its fixation colour
    until one is picked. Scanpath A's group goes on with the shared *Size* and
    *Opacity* rows."""
    name = _COMPARE_SCANPATHS[idx][1]
    help_text = f"{name}'s raw-gaze sample color. Defaults to its fixation color."
    _compare_follow_color_picker(
        current_form()
        .heading(
            name,
            _COMPARE_SCANPATH_HELP[idx]
            + (
                " Color is set per scanpath; size and opacity are shared."
                if idx == 0
                else ""
            ),
        )
        .sub("Color", help_text),
        idx,
        "raw_gaze",
        follow=_compare_fixation_color(idx),
        help=help_text,
        what="raw gaze",
        disabled=disabled,
    )


def collect_compare_styles() -> tuple[dict[str, Any], dict[str, Any]]:
    """Build the ``(style_a, style_b)`` dicts the comparison figure consumes from
    the ``cmp{idx}_*`` session keys (rendered under each layer's popover)."""
    style_a, style_b = _compare_style(0), _compare_style(1)
    # B draws under its own filters. A's style names none, so the
    # builders give A the figure's — the rail's ordinary filters.
    style_b.update(compare_b_filters())
    return style_a, style_b


def collect_extra_compare_styles(count: int) -> tuple[dict[str, Any], ...]:
    """The styles of the first ``count`` scanpaths after B (C, then D), as
    `collect_compare_styles` builds B's: each under its own filters."""
    return tuple(
        {**_compare_style(idx), **compare_filters(idx)} for idx in range(2, 2 + count)
    )


def _compare_style(idx: int) -> dict[str, Any]:
    """Scanpath ``idx``'s style dict, from its ``cmp{idx}_*`` session keys."""
    default_color = compare_palette_color(idx)
    return dict(
        # `or default_color` so a falsy ("" / None) value can never escape
        # as a colour (defensive against the color-picker black desync).
        fixation_color=st.session_state.get(f"cmp{idx}_fixation_color")
        or default_color,
        saccade_color=(
            st.session_state.get(f"cmp{idx}_saccade_color") or default_color
        ),
        saccade_style=SACCADE_DASH_OPTIONS.get(
            st.session_state.get(f"cmp{idx}_saccade_style", "Solid"), "solid"
        ),
        saccade_width=float(
            st.session_state.get(f"cmp{idx}_saccade_width", DEFAULT_SACCADE_WIDTH)
        ),
        marker_size_range=tuple(
            st.session_state.get(
                f"cmp{idx}_marker_size_range", DEFAULT_MARKER_SIZE_RANGE
            )
        ),
        hollow_fixations=bool(
            st.session_state.get(f"cmp{idx}_hollow_fixations", False)
        ),
        fixation_opacity=float(st.session_state.get(f"cmp{idx}_fixation_opacity", 1.0)),
        # None (no override) is dropped by the builder, which then
        # outlines the boxes in `fixation_color`.
        word_box_color=st.session_state.get(f"cmp{idx}_word_box_color") or None,
        # Likewise: None fills with the figure's `word_box_fill_color`.
        word_box_fill_color=(
            st.session_state.get(f"cmp{idx}_word_box_fill_color") or None
        ),
        # None (absent) draws at the figure's word-box opacities.
        word_box_line_opacity=st.session_state.get(f"cmp{idx}_word_box_line_opacity"),
        word_box_fill_opacity=st.session_state.get(f"cmp{idx}_word_box_fill_opacity"),
        # None colours the samples in `fixation_color`.
        raw_gaze_color=(st.session_state.get(f"cmp{idx}_raw_gaze_color") or None),
        # None draws the heatmap in the figure's colour scale.
        heatmap_colorscale=(
            st.session_state.get(f"cmp{idx}_heatmap_colorscale") or None
        ),
    )


def _remove_empty_saccade_filter(key: str) -> None:
    selected = st.session_state[key]
    if NO_SACCADE_TYPES in selected and len(selected) > 1:
        st.session_state[key] = [cls for cls in selected if cls != NO_SACCADE_TYPES]


def _saccade_picker(key: str) -> dict[str, Any]:
    """A saved figure can hide every type on one side of a comparison."""
    if NO_SACCADE_TYPES in (st.session_state.get(key) or ()):
        return dict(
            key=key,
            options=[*SACCADE_CLASS_ORDER, NO_SACCADE_TYPES],
            format_func=lambda cls: SACCADE_CLASS_LABELS.get(cls, "No types"),
            on_change=partial(_remove_empty_saccade_filter, key),
        )
    return dict(
        key=key,
        options=SACCADE_CLASS_ORDER,
        format_func=SACCADE_CLASS_LABELS.__getitem__,
    )


def compare_b_filters() -> dict[str, Any]:
    """Scanpath B's filters, as the comparison builders read them off its style
    — ``plots.COMPARE_FILTER_STYLE_KEYS``."""
    return compare_filters(1)


def compare_filters(slot: int) -> dict[str, Any]:
    """Scanpath ``slot``'s own filters — B's (1), C's (2) or D's (3) — as the
    comparison builders read them off its style."""
    return dict(
        fixation_flags=rail_settings.fixation_flags(st.session_state, f"cmp{slot}"),
        saccade_types=rail_settings.ordered_saccade_types(
            st.session_state, f"cmp{slot}_saccade_types"
        ),
    )


def compare_window_keys(slot: int) -> tuple[str, str]:
    """Scanpath ``slot``'s fixation window and the key that remembers which
    reading it was sized for (`prepare_fix_range`'s ``trial_state_key``)."""
    if slot == 1:
        return SINGLE_COMPARE_FIX_RANGE, "_compare_fix_range_trial"
    return COMPARE_EXTRA_FIX_RANGES[slot], f"_compare{slot}_fix_range_trial"


def render_compare_filters(
    host: DeltaGenerator | None,
    compare_fixations: pd.DataFrame | None,
    *,
    mode: Mode,
    bounds: tuple[int, int] | None,
    status: DeltaGenerator | None = None,
    words: pd.DataFrame | None = None,
    slot: int = 1,
    foreign: bool = False,
) -> None:
    """One later scanpath's tab of the Filters & highlights section: B's
    (``slot`` 1), C's (2) or D's (3).

    Rendered into that reading’s tab in Filters & highlights after the rail,
    because the reading is picked (and its fixations loaded) below it. The
    same three filters A has: the fixation-index window, the short / long /
    outside-the-text / blink flags, and which saccade classes are drawn. Every
    value rides the reading's own keys (``cmp{slot}_*`` —
    ``session_keys.compare_filter_state_keys`` — and its window,
    ``single_compare_fix_range`` for B), so the readings are filtered apart.
    ``foreign`` is a reading from another dataset.
    """
    if host is None:
        return
    prefix = f"cmp{slot}"
    letter = COMPARE_SIDE_LETTERS[slot]
    window_key, trial_state_key = compare_window_keys(slot)
    ss = st.session_state
    axes = ss.get("global_x_field", "x"), ss.get("global_y_field", "y")
    chart = not mode.animates and axes != ("x", "y")
    drawable = not chart or charts.drawable_fixations(axes, compare_fixations, words)
    markers = bool(ss.get("global_show_fixations", True)) and drawable
    lines = ss.get("global_show_saccades", True) and drawable
    window_active = (
        markers
        or lines
        or (not chart and not mode.animates and ss.get("global_show_heatmap"))
    )
    with host:
        with (
            _rail_subsection(
                st,
                f"{ICONS['fixations']} Fixations{_fixation_filter_badge(prefix)}",
                first=True,
            ),
            popover_rows(f"filter_fix_{letter.lower()}"),
        ):
            with _layer_off("Fixation index range", off=not window_active):
                windowed = _draw_fix_range_slider(
                    bounds,
                    window_key=window_key,
                    all_trials_key=None,
                    owner=(
                        _plot_history_owner(ss),
                        ss.get(COMPARE_SOURCE_STATE_KEY)
                        if slot == 1
                        else ss.get(compare_extra_key(slot, "dataset")),
                        ss.get(trial_state_key),
                    ),
                )
            _mark_active_plot_filters(status, windowed=windowed, prefix=prefix)
            _render_fixation_cleaning(
                prefix=prefix,
                available=_available_fixation_rules(
                    compare_fixations,
                    has_words=words is None or charts.has_word_boxes(words),
                    foreign=foreign,
                ),
                foreign=foreign,
                show_markers=markers,
                disabled=not (markers or ((mode.animates or chart) and lines)),
            )
        _cls_dis, _cls_reason = _saccade_filter_gate(mode)
        with (
            _rail_subsection(
                st,
                f"{ICONS['saccades']} Saccades"
                f"{_saccade_filter_badge(f'{prefix}_saccade_types')}",
                note=_cls_reason,
            ),
            popover_rows(f"filter_sac_{letter.lower()}") as form,
        ):
            form.field(
                "multiselect",
                f"Show saccade types · {letter}",
                display="Types",
                **_saccade_picker(f"{prefix}_saccade_types"),
                editor=ModelMenu(),
                disabled=_cls_dis or chart or not lines,
                help=gated_help(
                    f"The saccade classes scanpath {letter} draws. An empty list "
                    "draws all.",
                    _cls_reason,
                ),
            )


def _fix_range_bounds(fixations: pd.DataFrame | None) -> tuple[int, int]:
    """Lowest and highest fixation index in ``fixations`` (``(0, 0)`` when none).

    Both bounds come from the *displayed* frame, which is what makes the slider
    correct on a multipart trial: ``order_in_trial`` there is the PARENT-GLOBAL
    index, so a later screen runs e.g. 509-578, not 1-70. Assuming a floor of 1
    would both put indices the screen does not contain inside the slider's
    reach and leave the untouched default ``(1, max)`` unequal to the frame's
    own range, stamping every screen after the first with the Illustration
    "fixation subset" disclosure.
    """
    from ..dataio.readings import fixation_range

    return fixation_range(fixations) or (0, 0)


def _fix_range_trial_key(fixations: pd.DataFrame | None) -> tuple[Any, ...] | None:
    """Identity of the trial the window slider is sizing, or ``None`` if unclear.

    Used only to notice a *trial change*; a frame that isn't a single trial (or
    carries no identity columns) returns ``None``, which is treated as "don't
    reset" so an ambiguous frame never silently drops the user's window.
    """
    if fixations is None or fixations.empty:
        return None
    parts = []
    # A multipart trial's screens are separate readings sharing one
    # parent-global index axis, so "fixations 5-20" means as little across two
    # screens as it does across two trials -- the screen is part of the identity.
    for col in ("participant_id", "trial_id", "screen_id"):
        if col not in fixations.columns:
            continue
        values = fixations[col].dropna().unique()
        if len(values) != 1:
            return None
        parts.append(str(values[0]))
    return tuple(parts) or None


def prepare_fix_range(
    fixations: pd.DataFrame | None,
    *,
    window_key: str = "single_fix_range",
    trial_state_key: str = "_fix_range_trial",
    all_trials_key: str | None = "single_fix_range_all_trials",
) -> tuple[int, int] | None:
    """Resolve the fixation window before its editor and the figure read it.

    The slider value persists across trial changes (which shift the bounds), so
    it is seeded/clamped via session_state *only* (no ``value=`` arg) to stay
    inside ``[min_fix, max_fix]`` — a stored out-of-range value would otherwise
    raise. **Both** bounds come from the displayed frame: on a multipart
    trial ``order_in_trial`` is parent-global, so a later screen runs 509-578 and
    a hard-coded floor of 1 would offer indices that screen does not hold and
    leave the untouched default unequal to the frame's full range — which the
    Illustration policy reads as a deliberate "fixation subset".
    This is the single fixation-index control for the app; the Comparisons subtab
    deliberately has none of its own. A frame with fewer than two
    fixations can't host a range slider (a one-value slider throws in the
    browser), so the window is cleared to ``None`` (the full, unsliced trial).

    **Scope.** A window is per-trial by default: picking another trial shows all
    of that trial's fixations again, because a range like "fixations 5–20" rarely
    means the same thing on a different reading. A multipart trial's *screens*
    count as different readings here too. The *Keep this range across trials*
    checkbox opts into the sticky behaviour (the window is re-applied to every
    trial, clamped to each one's length).

    The settings file and a Share link restore the window and its all-trials
    scope. A CLI command or API call addresses one reading and only carries
    its window.

    ``single_fix_range`` itself reaches all four surfaces: the
    ``?fix_range=lo,hi`` link param, ``render --fixation-index-range`` and ``api``'s
    ``fixation_index_range``. The link carries it
    only when the ``single_fix_range_user_set`` flag above says the window was
    *chosen* — see the ``FIX_RANGE_PARAM`` block in
    ``url_state._build_share_query`` — because the untouched default is the
    trial's own full range and would otherwise re-window every recipient.

    The link and file writers use ``single_fix_range_user_set`` to distinguish
    a chosen window from the trial's full range. Restoring a saved window also
    restores that distinction.
    """
    if fixations is None:
        return None
    # The same slider serves scanpath B under its own keys; B's window is
    # always per-trial because B's trial moves with its own picker.
    user_key = f"{window_key}_user_set"
    min_fix, max_fix = _fix_range_bounds(fixations)
    if max_fix < 1 or min_fix >= max_fix:
        # Nothing meaningful to window — clear any stale stored range so the
        # plot isn't filtered by a window the slider can no longer show. The
        # `min_fix >= max_fix` half is the single-fixation frame: a one-value
        # range slider throws in the browser, and on a multipart screen that
        # frame's lone index is 509, not 1.
        if st.session_state.get(window_key) is not None:
            st.session_state[window_key] = None
        st.session_state[user_key] = False
        return (min_fix, max_fix) if max_fix >= 1 else None
    # Notice a trial change *before* resolving the stored window: in per-trial
    # mode, un-freezing the window is what makes the `user_set is False` branch
    # below expand it to the new trial's full range.
    all_trials = bool(all_trials_key and st.session_state.get(all_trials_key, False))
    trial_key = _fix_range_trial_key(fixations)
    if trial_key is not None:
        previous = st.session_state.get(trial_state_key)
        st.session_state[trial_state_key] = trial_key
        if previous is not None and previous != trial_key and not all_trials:
            st.session_state[user_key] = False
    stored = st.session_state.get(window_key)
    user_set = st.session_state.get(user_key)

    def _reset_to_full() -> None:
        st.session_state[window_key] = (min_fix, max_fix)

    if stored is None:
        _reset_to_full()
        st.session_state[user_key] = False
    elif user_set is False:
        # An untouched auto-default follows the selected trial and always
        # expands to its full range — which is the frame's OWN range, floor
        # included, so that an untouched window equals the full range on a later
        # multipart screen too and no Illustration disclosure fires.
        _reset_to_full()
    elif isinstance(stored, (tuple, list)) and len(stored) == 2:
        # A value supplied before this widget first renders (test seam, restored
        # session, or a deep link) is explicit and should be preserved.
        st.session_state.setdefault(user_key, True)
        lo = max(min_fix, min(int(stored[0]), max_fix))
        hi = max(lo, min(int(stored[1]), max_fix))
        st.session_state[window_key] = (lo, hi)
    else:
        _reset_to_full()
        st.session_state[user_key] = False

    return (min_fix, max_fix)


def _render_fix_range_slider(
    fixations: pd.DataFrame | None,
    *,
    window_key: str = "single_fix_range",
    trial_state_key: str = "_fix_range_trial",
    all_trials_key: str | None = "single_fix_range_all_trials",
) -> bool:
    bounds = prepare_fix_range(
        fixations,
        window_key=window_key,
        trial_state_key=trial_state_key,
        all_trials_key=all_trials_key,
    )
    return _draw_fix_range_slider(
        bounds,
        window_key=window_key,
        all_trials_key=all_trials_key,
        owner=(
            _plot_history_owner(st.session_state),
            st.session_state.get(trial_state_key),
        ),
    )


#: Each later reading's window slider, named by its letter.
_FIX_RANGE_LABELS = {
    SINGLE_COMPARE_FIX_RANGE: "B fixation index range",
    **{
        key: f"{COMPARE_SIDE_LETTERS[slot]} fixation index range"
        for slot, key in COMPARE_EXTRA_FIX_RANGES.items()
    },
}


def _draw_fix_range_slider(
    bounds: tuple[int, int] | None,
    *,
    window_key: str,
    all_trials_key: str | None,
    owner: tuple[object, ...],
) -> bool:
    if bounds is None or bounds[0] >= bounds[1]:
        retire_model_editor(window_key)
        return False
    min_fix, max_fix = bounds
    user_key = f"{window_key}_user_set"
    window = tuple(st.session_state[window_key])

    def _mark_fix_range_user_set() -> None:
        st.session_state[user_key] = True

    help_text = "Choose the first and last fixation to draw from this reading."
    _range_slider(
        current_form().row("Index range", help_text, split=RANGE_W),
        _FIX_RANGE_LABELS.get(window_key, "Fixation index range"),
        key=window_key,
        owner=owner,
        min_value=min_fix,
        max_value=max_fix,
        on_change=_mark_fix_range_user_set,
        help=help_text,
    )
    if all_trials_key:
        all_trials_disabled, _ = current_form().grey(False, None)
        edit_model(
            st.checkbox,
            "Keep this range across trials",
            key=all_trials_key,
            disabled=all_trials_disabled,
        )
    return window != (min_fix, max_fix)


def _seed_viz_state(
    trial_fixations: pd.DataFrame,
    words: pd.DataFrame | None,
    raw_gaze: pd.DataFrame | None = None,
) -> tuple[list[str], list[str], list[str]]:
    """Seed every viz widget's session_state default (pure — renders nothing).

    Both ``render_plot_controls`` (which renders the widgets) and
    ``viz_settings_from_state`` (the non-rendering reader used by the Corpus view
    and the settings file) call this first, so the controls and their
    consumers agree. The values belong to the model, so the app can also read
    them after the rail renders or while its controls are closed. Returns
    ``(color_fields, numeric_fields, highlight_options)`` for the caller to reuse.
    """
    for _key, _default in _VIZ_WIDGET_DEFAULTS.items():
        seed_default(_key, _default)
    _seed_compare_styles()

    # Column choices the current data lacks, set aside at the end of seeding.
    held: dict[str, Any] = {}
    color_fields = color_field_options(trial_fixations)
    _hold_unavailable("global_color_by", color_fields, held)
    # One flat colour by default — see `color_field_options`.
    seed_default("global_color_by", UNIFORM_COLOR_FIELD)

    numeric_fields = numeric_field_options(trial_fixations, raw_gaze, words)
    if numeric_fields:
        ss = st.session_state
        axes = (ss.get("global_x_field"), ss.get("global_y_field"))
        if any(
            key in ss and ss[key] not in numeric_fields
            for key in ("global_x_field", "global_y_field")
        ):
            # The two fields make one chart. Falling back one field at a time
            # would plot the other against a default it was never paired
            # with, such as horizontal position against itself.
            ss.pop("global_x_field", None)
            ss.pop("global_y_field", None)
            if (
                axes == charts.GAZE_OVER_TIME
                and ss.get(_QUICK_VIEW_SELECTION_KEY) == "gaze_over_time"
            ):
                forget_design_selection(ss)
        x_default = "x" if "x" in numeric_fields else numeric_fields[0]
        y_default = (
            "y"
            if "y" in numeric_fields
            else numeric_fields[min(1, len(numeric_fields) - 1)]
        )
        seed_default("global_x_field", x_default)
        seed_default("global_y_field", y_default)

    # Highlight-column default + stale-clear run every time (even when the Text
    # styling popover isn't rendered this run) so a restored config on data with
    # no boolean columns can't carry a dangling pick.
    highlight_options = highlight_column_options(words)
    _hold_unavailable("global_highlight_column", highlight_options, held)
    # A column the app seeded is re-derived for each dataset; only the user's own
    # pick survives a switch. Only the bundled demo is seeded (its answer span),
    # so ticking **Highlight words** there marks it at once; the switch itself
    # starts off on every dataset. Any other dataset gets no column, rather than
    # whichever yes/no column came first (IA_SKIP on EyeLink data).
    ss = st.session_state
    seeded = (
        "is_in_aspan"
        if "is_in_aspan" in highlight_options
        and st.session_state.get("data_source_choice") == DEMO_CHOICE
        else None
    )
    current = ss.get("global_highlight_column")
    if current not in (None, seeded) and current == ss.get(_HIGHLIGHT_SEEDED_KEY):
        ss.pop("global_highlight_column", None)
    if seeded is not None:
        if "global_highlight_column" not in ss:
            ss[_HIGHLIGHT_SEEDED_KEY] = seeded
        seed_default("global_highlight_column", seeded)

    # Arbitrary multi-field word/fixation hover. The older one-measure
    # key remains as a fallback for old links/configs, but new surfaces write the
    # explicit lists.
    word_hover_options = hover_field_options(words, words=True)
    fix_hover_options = hover_field_options(trial_fixations)
    _hold_unavailable("global_word_hover_fields", word_hover_options, held, multi=True)
    _hold_unavailable(
        "global_fixation_hover_fields", fix_hover_options, held, multi=True
    )
    if "global_word_hover_fields" not in st.session_state:
        legacy = st.session_state.get(
            "global_word_hover_measure", DEFAULT_WORD_HOVER_MEASURE
        )
        default_word_hover = default_word_hover_fields(legacy)
        seed_default(
            "global_word_hover_fields",
            [field for field in default_word_hover if field in word_hover_options],
        )
    if "global_fixation_hover_fields" not in st.session_state:
        seed_default(
            "global_fixation_hover_fields",
            [
                field
                for field in DEFAULT_FIXATION_HOVER_FIELDS
                if field in fix_hover_options
            ],
        )
    _set_aside(held)
    return color_fields, numeric_fields, highlight_options


#: Each Legends row's *Show*: the session key of that legend's own switch.
_LEGEND_SHOW_KEYS = {
    "compare": "global_show_legend",
    "saccades": "global_show_saccade_type_legend",
    "colors": "global_show_color_legend",
    "size_key": "global_show_duration_size_legend",
    "highlight": "global_show_highlight_legend",
}


def _legends_drawn(
    *,
    show_fix: bool,
    show_saccades: bool,
    mode: Mode,
    numeric_fields: Sequence[str] | None,
    chart_axes: bool = False,
    raw_available: bool = True,
) -> list[str]:
    """The legend kinds the current figure can draw, in table order.

    Compare's A/B labels only while comparing; the saccade-type key only on the
    static figure, with saccades coloured by type; the fixation colours with a
    categorical *Color by* (or by line), a *Highlight* filter (A's or, in
    Compare, B's) or raw gaze; the size key with fixations on a fixed scale;
    the text-highlight note while word highlights are visible on a spatial figure.
    """
    ss = st.session_state
    color_by = ss.get("global_color_by")
    categorical = (
        bool(color_by)
        and color_by != UNIFORM_COLOR_FIELD
        and (color_by == "line" or color_by not in set(numeric_fields or ()))
    )
    prefixes = (
        ("global", *(f"cmp{idx}" for idx, _name in shown_compare_scanpaths()[1:]))
        if mode.compares
        else ("global",)
    )
    highlighted = any(
        ss.get(f"{prefix}_fixclass_{category}_mode") == "Highlight"
        for prefix in prefixes
        for category in FIXATION_FLAG_CATEGORIES
    )
    raw_gaze = raw_available and bool(ss.get("global_show_raw_gaze"))
    kinds = {
        "compare": mode.compares and (show_fix or raw_gaze or mode.animates),
        "saccades": show_saccades
        and not (mode.animates or mode.compares or chart_axes)
        and ss.get("global_saccade_color_mode") == "By type",
        "colors": (show_fix and (categorical or highlighted))
        or (raw_gaze and not mode.compares),
        "size_key": show_fix
        and (ss.get("global_marker_size_scale") or DEFAULT_MARKER_SIZE_SCALE)
        != "relative",
        "highlight": not chart_axes
        and bool(ss.get("global_highlight_column"))
        and word_highlight_drawn(ss),
    }
    return [kind for kind in LEGEND_KINDS if kinds[kind]]


#: What each Legends row places (📐 Figure → Legends).
_LEGEND_ROW_HELP = {
    "compare": "Identifies readings A and B. Edit their labels in Compare trials.",
    "saccades": "Identifies each color when saccades are colored by type.",
    "colors": "Identifies fixation color categories, highlighted fixations and raw gaze.",
    "size_key": "Shows the fixation duration in milliseconds for each reference marker size.",
    "highlight": "Names the highlighted words. This legend has a single entry.",
}


#: The shadow behind the background swatch. The swatch always shows the
#: colour the figure is drawn on (a preset's, or the custom one), so picking a
#: colour in it simply applies it; only that pick writes the two wire keys.
_BG_SWATCH_KEY = "rail_bg_swatch"


def _hover_fields_picker(
    editor: ModelMenu,
    label: str,
    model_key: str,
    options: list[str],
    names: cn.ColumnNames,
    *,
    disabled: bool,
) -> None:
    options = cast("list[str]", names.sort_options(options))
    labels = names.option_labels(options, roles=True)
    editor.draw(
        st.multiselect,
        f"Fields on a {label}",
        key=model_key,
        options=options,
        format_func=labels.__getitem__,
        vocabulary=tuple(labels.items()),
        disabled=disabled,
        help=(
            "Choose what appears when you hover over a fixation. If selected, "
            "fixation number, duration and word appear first. Other fields follow "
            "in the order you choose."
            if label == "fixation"
            else "Choose what appears when you hover over a word. Fields appear "
            "in the order you choose."
        ),
    )


def _apply_background_swatch(widget_key: str) -> None:
    """A colour picked in the swatch becomes the background.

    A colour that is a preset's selects that preset; any other is stored as
    the custom colour and selects *Custom…* in the preset control beside it."""
    if shadow_key_missing(widget_key):
        return
    st.session_state.update(background_state(str(st.session_state[widget_key])))


def background_swatch(
    host: DeltaGenerator,
    *,
    label: str,
    disabled: bool = False,
    **kwargs: Any,  # noqa: ANN401 — passed through to `st.color_picker`
) -> str:
    """The background's colour box: it shows the colour in use, and a colour
    picked in it is applied at once.

    It is a shadow (`shadow_widget_key`), derived every run from the wire keys,
    so links, settings files and presets move it and only a pick writes them."""
    color = resolved_background_color(st.session_state)
    widget_key = shadow_widget_key(_BG_SWATCH_KEY, color, seed=False)
    return host.color_picker(
        label,
        value=color,
        key=widget_key,
        on_change=_apply_background_swatch,
        args=(widget_key,),
        disabled=disabled,
        **kwargs,
    )


def render_plot_background(host: DeltaGenerator | ModuleType) -> None:
    """The figure-wide background preset and its editable color swatch."""
    preset, swatch = host.columns([2, 1], gap=LABEL_GAP, vertical_alignment="bottom")
    edit_model(
        preset.selectbox,
        "Plot background",
        options=BG_CHOICES,
        key="global_bg_choice",
    )
    background_swatch(swatch, label="Background color")


def _collect_viz_settings(
    trial_fixations: pd.DataFrame,
    words: pd.DataFrame | None,
    *,
    highlight_options: list[str] | None = None,
) -> dict[str, Any]:
    """Resolve the rail's current settings for both rendered and hidden views."""
    options = (
        highlight_column_options(words)
        if highlight_options is None
        else highlight_options
    )
    return rail_settings.resolve_settings(
        st.session_state,
        trial_fixations,
        highlight_options=options,
        palette=_active_palette(),
    )


def viz_settings_from_state(
    trial_fixations: pd.DataFrame,
    words: pd.DataFrame | None = None,
    raw_gaze: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """Resolve the viz-settings dict from session_state WITHOUT rendering widgets.

    Used by the views that consume the settings but don't host the controls — the
    Corpus Analysis figures and the settings file — so they stay in sync
    with the scanpath rail (which renders the actual widgets via
    ``render_plot_controls``) on whatever the user last set.
    """
    _, _, highlight_options = _seed_viz_state(trial_fixations, words, raw_gaze)
    return _collect_viz_settings(
        trial_fixations, words, highlight_options=highlight_options
    )


def corpus_style_controls(
    trial_fixations: pd.DataFrame,
    *,
    words: pd.DataFrame | None = None,
    raw_gaze: pd.DataFrame | None = None,
    host: DeltaGenerator | None = None,
    canvas_renderer: Callable[..., None] | None = None,
) -> dict[str, Any]:
    """Focused, shared-key styling controls for Corpus Analysis.

    Corpus figures intentionally expose only the palette channels they consume;
    the single-scanpath layer controls remain in the Scanpath rail. Because these
    widgets write the same ``global_*`` keys, Share/config restore, the CLI
    palette, and headless builder parameters stay one contract.

    ``canvas_renderer`` renders the canvas / text panel here too. The
    corpus figures are drawn true-to-scale from exactly those values — monitor
    size, fonts, line spacing, background — so the view that consumes them needs
    a way to change them.
    """
    _seed_viz_state(trial_fixations, words, raw_gaze)
    target = host or st
    with target.popover(
        "Figure style",
        icon=ICONS["designs"],
        key="corpus_figure_style",
        width="content",
    ) as style_panel:
        active = _active_palette()
        options = list(PALETTES) if active else [CUSTOM_PALETTE, *PALETTES]
        shown = active or CUSTOM_PALETTE
        st.session_state["global_palette"] = shown
        ModelMenu(owner=_palette_style).draw(
            st.selectbox,
            "Palette",
            options=options,
            key="global_palette",
            on_change=_on_palette_change,
            help="Changing the palette here also changes the colors in the Scanpath "
            "View. Saved presets and Share links include the palette.",
        )
        columns = st.columns(2)
        edit_model(
            columns[0].color_picker,
            "Primary series",
            key="global_fixation_color",
            help="Set the color for the first group or profile. This also sets the "
            "fixation color in the Scanpath View.",
        )
        edit_model(
            columns[1].color_picker,
            "Secondary series",
            key="global_saccade_color",
            help="Set the color for the second group. This also sets the saccade "
            "color in the Scanpath View.",
        )
        edit_model(
            st.selectbox,
            "Heatmap color scale",
            options=COLORSCALES,
            format_func=_colorscale_label,
            key="global_heatmap_colorscale",
            help="Used by word matrices and stimulus heatmaps.",
        )
        _colorscale_caution(
            style_panel, st.session_state.get("global_heatmap_colorscale")
        )
        if canvas_renderer is not None:
            canvas_renderer(style_panel)
    return viz_settings_from_state(trial_fixations, words=words, raw_gaze=raw_gaze)


#: What an unavailable layer switch says during replay.
_ANIMATE_GREYS = {
    "heatmap": "Turn off Playback to use the heatmap.",
    "saccade_types": "Turn off Playback to filter saccades by type.",
}


def _saccade_filter_gate(mode: Mode) -> tuple[bool, str]:
    disabled = not drawn_in(("saccade_types",), mode)
    return disabled, _ANIMATE_GREYS["saccade_types"] if disabled else ""


def _greyed_help(*reasons: tuple[bool, str]) -> str | None:
    """A rail switch's hover text: why it is greyed, or nothing while it is live.

    The first applicable reason wins. A trial with nothing to draw stays
    greyed whatever the mode.
    """
    return next((text for holds, text in reasons if holds), None)


def _plot_menu(
    host: DeltaGenerator, label: str, *, icon: str, slug: str, lazy: bool = False
) -> PopoverContainer:
    """A named settings button. Its stable key also tracks edits after Undo.

    A ``lazy`` menu tracks whether it is open, for `_menu_drawn` and
    `_details_drawn`.
    """
    return host.popover(
        label,
        icon=icon,
        key=f"plot_menu_{slug}",
        type="tertiary",
        width="stretch",
        on_change="rerun" if lazy else plot_popover_on_change(),
    )


def _menu_drawn(menu: PopoverContainer) -> bool:
    """Whether a lazy menu draws its first rows this run.

    Full mode draws them open or closed, so a menu opens with those rows in
    place rather than filling in when the rerun its click starts comes back.
    Its heaviest collapsed detail sections are gated by `_details_drawn`
    instead: they hold most of its widgets, and they arrive with that rerun,
    before one can be expanded. Essentials hides the editor, so a menu there
    draws only while open.
    """
    return bool(menu.open) or current_mode() == ADVANCED


def _details_drawn(menu: PopoverContainer, section: ExpanderContainer) -> bool:
    """Whether a menu's collapsed detail section draws its rows this run.

    While the menu is open, or while the section is expanded: a section left
    expanded is still expanded when the menu opens again, so its rows must
    already be there. ``section`` comes from ``detail_section(track=True)``.
    """
    return bool(menu.open or section.open)


#: Each layer row of the rail: its settings menu's slug, its name, and the
#: ``global_show_*`` switch it carries, top to bottom.
RAIL_LAYERS = (
    ("fix", "Fixations", "global_show_fixations"),
    ("sac", "Saccades", "global_show_saccades"),
    ("stim", "Stimulus", "global_show_stimulus"),
    ("boxes", "Word boxes", "global_show_word_boxes"),
    ("heatmap", "Heatmap", "global_show_heatmap"),
    ("rawgaze", "Raw gaze", "global_show_raw_gaze"),
)
#: Whether each layer switch (by key) is greyed on this run, for the menus
#: that switch layers from elsewhere (the figure's, the layer rows').
LAYER_GATES_KEY = "_rail_layer_gates"
#: The right-click menus of the layer rows.
LAYER_MENU_KEY = "context_menu_layers"


def layer_live(visibility_key: str) -> bool:
    """Whether the rail lets the ``visibility_key`` layer be switched now."""
    gates = st.session_state.get(LAYER_GATES_KEY) or {}
    return visibility_key in gates and not gates[visibility_key]


def show_only_layer(visibility_key: str) -> None:
    """Switch on the ``visibility_key`` layer and every other live one off."""
    state = st.session_state
    for _slug, _label, key in RAIL_LAYERS:
        if key == visibility_key or layer_live(key):
            state[key] = key == visibility_key


def _layer_menu(slug: str, label: str, visibility_key: str) -> context_menu.Menu:
    """The right-click menu of one layer row."""
    items: list[context_menu.Item | None] = [
        context_menu.settings_item("settings", f"{label} settings…", slug)
    ]
    if layer_live(visibility_key):
        items.append(
            context_menu.Item(
                "only", f"Show only {label}", partial(show_only_layer, visibility_key)
            )
        )
    return context_menu.Menu(f"plot_layer_{slug}", label, items)


def _layer_row(
    host: DeltaGenerator,
    label: str,
    *,
    icon: str,
    slug: str,
    visibility_key: str,
    disabled: bool,
    help: str | None,
    note: str | None = "",
    on_change: Callable[[], None] | None = None,
) -> tuple[bool, PopoverContainer]:
    """Open a layer's settings by name, or change visibility with its switch."""
    gates = st.session_state.setdefault(LAYER_GATES_KEY, {})
    gates[visibility_key] = disabled
    row = host.container(
        horizontal=True,
        wrap=False,
        vertical_alignment="center",
        gap="xsmall",
        key=f"plot_layer_{slug}",
    )
    menu = _plot_menu(row, label, icon=icon, slug=slug, lazy=True)
    shown = edit_model(
        row.toggle,
        label,
        key=visibility_key,
        disabled=disabled,
        help=help,
        on_change=on_change,
    )
    if note:
        menu.caption(note)
    return shown, menu


def _rail_subsection(
    host: DeltaGenerator | ModuleType,
    label: str,
    *,
    note: str = "",
    first: bool = False,
) -> DeltaGenerator:
    """A named block inside the rail's Filters & highlights section.

    Scanpath A and B each have their own fixation and saccade filters.

    ``note`` renders under the label — a block has no trigger, so the sentence a
    popover carried as a tooltip (what the filter does, and why it is inert in
    Animate or Compare) goes here instead.

    ``first`` marks the block that opens its popover: it draws no rule above
    its label, since the popover's own edge is the boundary there.
    """
    # A line opening with `<div` is a raw HTML block, where the label's
    # `ICONS` shortcode would print as text.
    first_class = " sps-rail-subhead-first" if first else ""
    host.markdown(
        f'<div class="sps-rail-subhead{first_class}">{icons_to_html(label)}</div>',
        unsafe_allow_html=True,
    )
    box = cast("DeltaGenerator", host.container())
    if note:
        box.caption(note)
    return box


@st.dialog("Reset visualization?", on_dismiss=dialogs.close)
@guarded()
def _reset_viz_confirmation_dialog() -> None:
    """The modal body. Opened by ``render_viz_reset``.

    Handled by the button's *return value*, not ``on_click`` (see the module
    note on ``reset_viz_settings`` for why that function itself still runs as
    a bare call rather than a callback here: the confirm click executes inside
    the dialog's own fragment rerun, a different script frame from the one
    that instantiates the rail's ``global_*`` widgets, so deleting their keys
    here hits none of the "set after instantiation" ordering that forces
    ``on_click`` on the *un-confirmed* button next door).
    """
    st.caption(
        "Reset all plot settings, including Filters & highlights? You’ll keep "
        "your selected trial, trial filters, data, annotations and saved "
        "presets."
    )
    yes, no = st.columns(2)
    if yes.button(
        f"{ICONS['reset']} Reset plot",
        key="reset_viz_confirm",
        type="primary",
        width="stretch",
    ):
        reset_viz_settings()
        dialogs.close()
        st.rerun(scope="app")
    if no.button("Cancel", key="reset_viz_cancel", width="stretch"):
        dialogs.close()
        st.rerun(scope="app")


_PLOT_HISTORY = "_plot_edit_history"


def _plot_history_owner(session: MutableMapping[Any, Any]) -> str:
    from ..dataio.dataset_identity import dataset_share_id
    from .data_source import current_dataset_token

    token = current_dataset_token(session) or ""
    return dataset_share_id(session, token) or token


def _record_plot_edit() -> PlotHistory:
    """Observe the settings that the rail has finished rendering on this run."""
    ss = st.session_state
    dataset = _plot_history_owner(ss)
    history = ss.get(_PLOT_HISTORY)
    if history is None or history.dataset != dataset:
        history = ss[_PLOT_HISTORY] = PlotHistory(dataset)
    settings = {
        key: value
        for key, value in _live_plot_settings().items()
        if not _is_drift_mirror(key)
    }
    settings["single_animate"] = bool(ss.get("single_animate"))
    if ss.get(AUTO_REPLAY_FIXATIONS):
        settings["global_show_fixations"] = True  # Undo restores the displayed replay.
        settings[AUTO_REPLAY_FIXATIONS] = True
    if (switched := ss.get(ORIGINAL_SCREEN_SHOWN)) is not None:
        # Whose the image is goes with it, so an undone image is still the app's.
        settings[ORIGINAL_SCREEN_SHOWN] = switched
    # Presets and Reset remove their incoming URL options. Record only those
    # plot parameters so undoing a change leaves the address's reading intact.
    for param in st.query_params:
        if param in _PLOT_LINK_PARAMS:
            settings[f"?{param}"] = st.query_params[param]
    selected = ss.get(_QUICK_VIEW_SELECTION_KEY)
    design = Design(
        selected,
        ss.get(_QUICK_VIEW_CUSTOM_STATE) if selected != _CUSTOM_VIEW else None,
        ss.get(_QUICK_VIEW_DRIFTED_FROM),
    )
    readings = (
        (ss.get("single_trial_id"), ss.get("single_screen_id")),
        (
            ss.get(COMPARE_SOURCE_STATE_KEY),
            ss.get(COMPARE_IDENTITY_STATE_KEY),
            ss.get("single_compare_screen_id"),
        ),
        # C and D, each of whose windows belongs to its own reading.
        *(
            tuple(
                ss.get(compare_extra_key(slot, part))
                for part in ("dataset", "trial", "screen_id")
            )
            for slot in COMPARE_EXTRA_SLOTS
        ),
    )
    history.observe(settings, design, readings)
    # Keep the transient Custom slot in step with the new reading too.
    if history.design.custom is not design.custom:
        ss[_QUICK_VIEW_CUSTOM_STATE] = history.design.custom
    if history.design.drifted_from != design.drifted_from:
        ss[_QUICK_VIEW_DRIFTED_FROM] = history.design.drifted_from
    return cast("PlotHistory", history)


def _step_plot_history(*, redo: bool) -> None:
    ss = st.session_state
    history = ss.get(_PLOT_HISTORY)
    if history is None or history.dataset != _plot_history_owner(ss):
        return
    step = history.step(redo=redo)
    if step is None:
        return
    # Changing tracking mode changes a popover's widget identity. Keep it
    # stable after the first history click so reopening a panel stays open.
    ss["_plot_history_used"] = True
    keys, values, design = step
    _restore_history_query_params(keys, values)
    for key in keys:
        if key in values:
            ss[key] = deepcopy(values[key])
        else:
            ss.pop(key, None)
    for window, user_set in presets.FIX_WINDOWS:
        if window in keys:
            ss[user_set] = window in values
    _restore_history_design(design)
    ss.pop(_QUICK_VIEW_APPLIED_STATE, None)


def _restore_history_query_params(keys: set[Any], values: dict[str, Any]) -> None:
    """Put the URL parameters a history step names (keys starting ``?``) back
    as they were, and take them out of ``keys``."""
    for key in tuple(keys):
        if key.startswith("?"):
            param = key[1:]
            if key in values:
                st.query_params[param] = values[key]
            else:
                st.query_params.pop(param, None)
            keys.remove(key)


def _restore_history_design(design: Design) -> None:
    """Put the design highlight, its Custom slot and its drift source back as
    a history step recorded them."""
    ss = st.session_state
    for key, value in (
        (_QUICK_VIEW_SELECTION_KEY, design.selection),
        (_QUICK_VIEW_CUSTOM_STATE, design.custom),
        (_QUICK_VIEW_DRIFTED_FROM, design.drifted_from),
    ):
        if value is not None:
            ss[key] = deepcopy(value)
        else:
            ss.pop(key, None)


HISTORY_MENU_KEY = "context_menu_history"
#: How many steps back (or forward) the Undo and Redo menus list.
_HISTORY_MENU_STEPS = 10


def _jump_plot_history(steps: int, *, redo: bool) -> None:
    """Undo (or redo) ``steps`` plot changes at once."""
    for _ in range(steps):
        _step_plot_history(redo=redo)


def _history_menu(action: str, stack: Sequence[Edit]) -> context_menu.Menu:
    """The Undo or Redo button's right-click menu: its last steps, newest
    first, each going back (or forward) to just before that change."""
    redo = action == "Redo"
    shown = list(reversed(stack))[:_HISTORY_MENU_STEPS]
    items: list[context_menu.Item | None] = [
        context_menu.Item(
            f"{action.lower()}_{count}",
            edit.action_label(redo=redo) + (f" · {count} steps" if count > 1 else ""),
            partial(_jump_plot_history, count, redo=redo),
        )
        for count, edit in enumerate(shown, start=1)
    ]
    return context_menu.Menu(f"viz_{action.lower()}", f"{action} history", items)


def render_viz_reset(host: DeltaGenerator) -> None:
    """Undo, redo, or reset the plot from the foot of the rail."""
    history = _record_plot_edit()
    row = host.container(horizontal=True, gap="xsmall", key="plot_history_actions")
    menus: list[context_menu.Menu] = []
    for action, stack in (("Undo", history.past), ("Redo", history.future)):
        label = stack[-1].action_label(redo=action == "Redo") if stack else action
        row.button(
            spoken(label),
            icon=ICONS[action.lower()],
            key=f"viz_{action.lower()}",
            help=label if stack else f"No plot change to {action.lower()}.",
            disabled=not stack,
            width="stretch",
            on_click=_step_plot_history,
            kwargs={"redo": action == "Redo"},
        )
        if len(stack) > 1:
            menus.append(_history_menu(action, stack))
    context_menu.render(host, menus, key=HISTORY_MENU_KEY)
    row.button(
        f"{ICONS['reset']} Reset",
        key="reset_viz_settings_btn",
        help="Restore the default plot settings. You’ll be asked to confirm first.",
        on_click=dialogs.arm,
        args=(dialogs.ResetPlot(),),
    )
    if isinstance(dialogs.armed(), dialogs.ResetPlot):
        _reset_viz_confirmation_dialog()


def _render_saccade_source(form: Form, *, disabled: bool, reason: str) -> None:
    """The Saccades menu's *Source* row: derived or recorded saccades. Shown
    only for fixations that carry recorded ones."""
    text = gated_help(
        "**Derived**: each saccade runs from one fixation to the next. "
        "**Recorded**: the tracker's own saccades, from their recorded start to "
        "their recorded end point.",
        reason,
    )
    source_disabled, source_help = form.grey(disabled, text)
    edit_model(
        form.sub("Source", text).segmented_control,
        "Saccade source",
        options=choice("saccade_source").values,
        key="global_saccade_source",
        disabled=source_disabled,
        help=source_help,
        label_visibility="collapsed",
    )


def _draw_grid_popover(
    *, chart_axes: bool, chart_reason: str, grid: PopoverContainer
) -> None:
    """The Grid popover: gridlines, their spacing and labels."""
    # Keep the native disclosures mounted between visits so they remember
    # expansion locally.
    with grid, popover_rows("grid"):
        primary = st.container()
        grid_details = detail_section(
            "Grid spacing and labels", key="plot_detail_grid_spacing"
        )
        if _menu_drawn(grid):
            with primary:
                editor = ModelMenu("plot_menu_grid")
                if chart_axes:
                    st.caption(
                        "The coordinate grid marks screen pixels. Choose **Screen X and Y** under **Axes** to show it."
                    )
                show_coordinate_grid = editor.draw(
                    st.checkbox,
                    "Show coordinate grid",
                    key="global_show_coordinate_grid",
                    disabled=chart_axes,
                    help=gated_help(
                        "Mark horizontal and vertical positions in screen pixels.",
                        chart_reason,
                    ),
                )
                grid_off = chart_axes or not show_coordinate_grid
                automatic_grid = editor.draw(
                    grid_details.checkbox,
                    "Set spacing automatically",
                    key="global_coordinate_grid_auto",
                    disabled=grid_off,
                )
                editor.draw(
                    grid_details.number_input,
                    "Distance between grid lines (px)",
                    min_value=10.0,
                    max_value=5000.0,
                    step=10.0,
                    key="global_coordinate_grid_spacing",
                    disabled=grid_off or automatic_grid,
                )
                # Stacked, its label above it like the box's above: no title column.
                numeric_slider(
                    grid_details.columns(SLIDER_W, vertical_alignment="bottom"),
                    "Grid label size (px)",
                    key="global_coordinate_grid_font_size",
                    editor=editor,
                    min_value=GRID_FONT_SIZE_BOUNDS[0],
                    max_value=GRID_FONT_SIZE_BOUNDS[1],
                    disabled=grid_off,
                    label_visibility="visible",
                )


def _draw_hover_popover(
    hover: PopoverContainer,
    *,
    trial_fixations: pd.DataFrame,
    words: pd.DataFrame | None,
    fixation_off: bool,
    word_off: bool,
) -> None:
    """The Hover fields popover: which fields a fixation's and a word's hover
    show, drawn when `_menu_drawn` says so."""
    if _menu_drawn(hover):
        with hover, popover_rows("hover"):
            editor = ModelMenu("plot_menu_hover")
            _hover_fields_picker(
                editor,
                "fixation",
                "global_fixation_hover_fields",
                hover_field_options(trial_fixations),
                rail_column_names(),
                disabled=fixation_off,
            )
            _hover_fields_picker(
                editor,
                "word",
                "global_word_hover_fields",
                hover_field_options(words, words=True),
                cn.active(st.session_state, "words"),
                disabled=word_off,
            )
            if st.session_state.get("global_redact_text"):
                selected = selected_hover_text(
                    words,
                    trial_fixations,
                    st.session_state.get("global_word_hover_fields"),
                    st.session_state.get("global_fixation_hover_fields"),
                )
                if selected:
                    st.caption(
                        "These fields can still show text in saved HTML, even "
                        "with words masked. Deselect them above to leave them "
                        "out of tooltips."
                    )
                    st.text(", ".join(selected))


def _draw_legends_popover(
    legends: PopoverContainer,
    *,
    mode: Mode,
    legends_drawn: Callable[[], list[str]],
) -> None:
    """The Legends popover. It offers each legend while the figure can draw
    it (``legends_drawn``, asked only when `_menu_drawn` says so), including
    when that legend's own visibility switch is off."""
    with legends, popover_rows("legends"):
        primary = st.container()
        drawn = legends_drawn() if _menu_drawn(legends) else []
        layout = (
            detail_section(
                "Legend position and style",
                key="plot_detail_legend_layout",
            )
            if drawn or not _menu_drawn(legends)
            else None
        )
        if _menu_drawn(legends):
            with primary:
                editor = ModelMenu("plot_menu_legends")
                if drawn:
                    st.markdown("**Show on the figure**")
                else:
                    st.caption(
                        "The current layers have no legend. You can add one by coloring "
                        "fixations by a category or choosing a fixed marker-size scale."
                    )
                size_mismatch = mode.compares and tuple(
                    st.session_state.get(
                        "cmp0_marker_size_range", DEFAULT_MARKER_SIZE_RANGE
                    )
                ) != tuple(
                    st.session_state.get(
                        "cmp1_marker_size_range", DEFAULT_MARKER_SIZE_RANGE
                    )
                )
                for kind in drawn:
                    editor.draw(
                        st.checkbox,
                        LEGEND_KIND_LABELS[kind],
                        key=_LEGEND_SHOW_KEYS[kind],
                        disabled=kind == "size_key" and size_mismatch,
                        help="Both readings need the same marker size range for one size key."
                        if kind == "size_key" and size_mismatch
                        else _LEGEND_ROW_HELP[kind],
                    )
                if layout is not None:
                    for kind in drawn:
                        label = LEGEND_KIND_LABELS[kind]
                        shown = st.session_state[_LEGEND_SHOW_KEYS[kind]] and not (
                            kind == "size_key" and size_mismatch
                        )
                        pos_key = f"global_legend_{kind}_position"
                        editor.draw(
                            layout.selectbox,
                            f"{label} legend position",
                            disabled=not shown,
                            options=list(LEGEND_POSITION_LABELS),
                            format_func=LEGEND_POSITION_LABELS.__getitem__,
                            key=pos_key,
                            help="An outside position makes room at the edge. An inside position places the legend over the plot.",
                        )
                        editor.draw(
                            layout.selectbox,
                            f"{label} legend arrangement",
                            disabled=not shown or kind == "highlight",
                            options=list(LEGEND_ARRANGEMENT_LABELS),
                            format_func=LEGEND_ARRANGEMENT_LABELS.__getitem__,
                            key=f"global_legend_{kind}_arrangement",
                            help="The text highlight has a single entry."
                            if kind == "highlight"
                            else None,
                        )
                        editor.draw(
                            layout.number_input,
                            f"{label} legend text size (px)",
                            disabled=not shown,
                            min_value=6,
                            max_value=72,
                            step=1,
                            key=f"global_legend_{kind}_size",
                            value=None,
                            placeholder="Use figure text size",
                        )


def _prefill_pattern(show_key: str, pattern_key: str, default: str) -> None:
    # Switching one on fills an empty box with a starting pattern, rather
    # than leaving one the user has to know the field syntax to fill. It
    # has to be the switch's callback: `_seed_viz_state` already seeded the
    # pattern to "" this run, so a `setdefault` here would be a no-op.
    if st.session_state.get(show_key) and not st.session_state.get(pattern_key):
        st.session_state[pattern_key] = default


def _draw_labels_popover(
    *,
    fix_range_fixations: pd.DataFrame | None,
    labels: PopoverContainer,
    title_fields: Callable[[dict[str, Any]], dict[str, Any]] | None,
    words: pd.DataFrame | None,
) -> None:
    """The Title & labels popover: the title and caption, text size and color,
    and the illustration label.

    The figure's title and caption are set here, so they show live rather than
    as a setting to find under Export. This is their single source of truth:
    the Export panel's bulk section reads these two patterns back instead of
    keeping its own copy, and the live figure on screen (all three render
    paths) carries the same title and caption a bulk export would produce.
    """
    with labels, popover_rows("labels"):
        primary = st.container()
        text_style = detail_section("Text size and color", key="plot_detail_text_style")
        illustration_note = detail_section(
            "Illustration label",
            key="plot_detail_illustration_label",
        )
        if _menu_drawn(labels):
            with primary:
                editor = ModelMenu("plot_menu_labels")
                # The *selected* trial's frames, not the corpus the rail was
                # handed — its tables name the `{table.field}` fields the boxes validate
                # against and the list shows, and "one value per trial" has to be read
                # off one trial.
                _sel_fix = (
                    fix_range_fixations
                    if fix_range_fixations is not None
                    else pd.DataFrame()
                )
                # Read only while one is shown: with both off, the greyed boxes ask
                # nothing of the fields (`preview=False`), so the default rerun does no
                # title/caption work at all.
                #
                # The fields are the ones the figure itself renders with — the selected
                # trial, its `combos` row and the live settings, from `title_fields` — so
                # the list, the validation and the preview agree with the figure. A
                # stand-in trial without its row would show made-up ids in the preview
                # and refuse fields the figure accepts (`{TRIAL_INDEX}`, a composite id's
                # parts, a reader table's columns) as unknown.
                _title_caption_fields = {}
                if st.session_state.get("global_show_title") or st.session_state.get(
                    "global_show_caption"
                ):
                    if title_fields is not None:
                        _title_caption_fields = title_fields(
                            rail_settings.title_settings(
                                st.session_state, _active_palette()
                            )
                        )
                    else:
                        _participant, _trial = (
                            str(_sel_fix[column].iloc[0])
                            if column in _sel_fix.columns and not _sel_fix.empty
                            else ""
                            for column in ("participant_id", "trial_id")
                        )
                        _title_caption_fields = pattern_fields(
                            _participant,
                            _trial,
                            _trial_rows(words, _sel_fix),
                            _sel_fix,
                            {},
                            dataset_name=current_dataset_name(),
                            metadata_rows=_selected_metadata_rows(_sel_fix),
                            # The field list offers the dataset's own names too.
                            column_names=rail_column_names(),
                        )
                for name, show_key, pattern_key, default, help_text in (
                    (
                        "Title",
                        "global_show_title",
                        "global_title_pattern",
                        DEFAULT_TITLE_PATTERN,
                        "Place a title above the plot. Use {participant_id} or another trial field to fill it in for each reading.",
                    ),
                    (
                        "Caption",
                        "global_show_caption",
                        "global_caption_pattern",
                        DEFAULT_CAPTION_PATTERN,
                        "Place a caption below the plot. It can include values from the current reading.",
                    ),
                ):
                    shown = editor.draw(
                        st.checkbox,
                        f"Show {name.lower()}",
                        key=show_key,
                        on_change=partial(
                            _prefill_pattern, show_key, pattern_key, default
                        ),
                        help=help_text,
                    )
                    render_pattern_input(
                        st,
                        name,
                        pattern_key,
                        _title_caption_fields,
                        disabled=not shown,
                        label_visibility="collapsed",
                        preview=shown,
                        editor=editor,
                    )
                if _title_caption_fields:
                    render_pattern_help(st, _title_caption_fields)
                editor.draw(
                    st.checkbox,
                    "Add “Made with Scanpath Studio” below the plot",
                    key="global_show_credit",
                )
                for name, bounds in (
                    ("title", TITLE_FONT_SIZE_BOUNDS),
                    ("caption", CAPTION_FONT_SIZE_BOUNDS),
                ):
                    editor.draw(
                        text_style.number_input,
                        f"{name.capitalize()} size (px)",
                        min_value=bounds[0],
                        max_value=bounds[1],
                        step=1,
                        key=f"global_{name}_font_size",
                        disabled=not st.session_state[f"global_show_{name}"],
                    )
                editor.draw(
                    text_style.color_picker,
                    "Caption color",
                    key="global_caption_color",
                    disabled=not st.session_state["global_show_caption"],
                )
                label_mode = editor.draw(
                    illustration_note.selectbox,
                    "When to show the label",
                    options=["Auto", "Show", "Hide"],
                    format_func={
                        "Auto": "Automatically",
                        "Show": "Always",
                        "Hide": "Never",
                    }.__getitem__,
                    key="global_illustration_label",
                    help="Automatically labels a figure when a setting changes its data or geometry, such as moving fixations onto a line.",
                )
                editor.draw(
                    illustration_note.text_input,
                    "Label text",
                    key="global_illustration_text",
                    placeholder="Use the automatic explanation",
                    disabled=label_mode == "Hide",
                    help="Leave this empty to show “Illustration” and the reason for the label.",
                )


_SCREEN_HELP = "Choose screen X and Y to draw this layer."
_RAW_AXIS_HELP = "Choose two axes available in the raw samples to show raw gaze."
_REPLAY_LAYER_HELP = (
    "Turn on another layer before hiding this one so the replay stays visible."
)
#: `_mode_gate`'s arguments for a setting only the static figure honours, and
#: for one Compare does not.
_STATIC_ONLY_GATE: dict[str, bool] = dict(in_animation=False, in_compare=False)
_NO_COMPARE_GATE: dict[str, bool] = dict(in_compare=False)


@dataclass(frozen=True, eq=False)
class _RailFacts:
    """What the plot rail's sections read about the reading on screen and the
    figure drawn for it, worked out once a run by `render_plot_controls`."""

    mode: Mode
    #: The chart's X and Y fields; anything but ``("x", "y")`` makes a static
    #: figure a chart rather than the screen.
    fields: tuple[str, str]
    chart_axes: bool
    #: A's fixations, and the selected trial's, which size its index window.
    trial_fixations: pd.DataFrame
    fix_range_fixations: pd.DataFrame | None
    words: pd.DataFrame | None
    trial_words: pd.DataFrame | None
    #: A's raw gaze on this trial, and the samples of the trials shown.
    trial_samples: pd.DataFrame | None
    raw_gaze: pd.DataFrame | None
    #: What the view hands the rail about B, and B's frames while Compare draws B.
    compare_meta: Mapping[str, Any] | None
    secondary: Mapping[str, Any]
    b_fix: pd.DataFrame | None
    b_samples: pd.DataFrame | None
    b_words: pd.DataFrame | None
    #: A or B has fixations; A, or B in Compare, has raw gaze on the trial
    #: shown; the reading has a stimulus image.
    has_fixations: bool
    has_raw_gaze: bool
    has_stimulus_image: bool
    #: A has word boxes, B has, either has.
    primary_words: bool
    b_has_words: bool
    has_words: bool
    #: A's, and B's, fixations can be placed on the chosen axes.
    primary_markers: bool
    secondary_markers: bool
    #: The fixations carry a clock.
    has_time: bool
    #: The replay has raw gaze it can time, and the Raw gaze layer is on.
    timed_gaze: bool
    gaze_on: bool
    #: The fixations carry recorded saccades.
    recorded_saccades: bool
    #: Why the fixation-built controls grey, on a trial with no fixations.
    no_fixations_note: str
    #: What the reading on screen is called: ``"screen"`` when the view shows
    #: one of the trial's screens (its tables carry screen IDs), else ``"trial"``.
    where: str
    color_fields: list[str]
    numeric_fields: list[str]
    highlight_options: list[str]

    @property
    def primary_fix(self) -> pd.DataFrame:
        """A's fixations as its index window counts them."""
        return (
            self.fix_range_fixations
            if self.fix_range_fixations is not None
            else self.trial_fixations
        )

    @property
    def reading_words(self) -> pd.DataFrame | None:
        """The words of A's reading, or the words of every trial shown."""
        return self.trial_words if self.trial_words is not None else self.words

    @property
    def has_markers(self) -> bool:
        return self.primary_markers or self.secondary_markers

    @property
    def sequence(self) -> bool:
        """On a reading chart the Saccades layer joins the fixations in order."""
        return self.chart_axes

    @property
    def fix_axis_help(self) -> str:
        """Why Fixations greys when the trial has fixations but none of them
        can be placed on the chosen axes (a pupil-area chart, say)."""
        return (
            "Both axes must be fields available in the fixations."
            if self.chart_axes
            else "No fixation has a screen position to draw."
        )


class _Layer(NamedTuple):
    """A layer's switch, as this run reads it, and the menu beside it."""

    shown: bool
    menu: PopoverContainer


class _LayerRows(NamedTuple):
    fix: _Layer
    sac: _Layer
    stim: _Layer
    boxes: _Layer
    heatmap: _Layer
    raw: _Layer


class _HeatmapGate(NamedTuple):
    """Why the Heatmap layer greys: a mode that does not draw it, or a trial
    with nothing for it."""

    disabled: bool
    reason: str
    #: The heatmap draws from fixations or from the word boxes' own measures,
    #: so only a trial with neither has nothing for it.
    nothing: bool
    nothing_note: str


class _RawGazeGate(NamedTuple):
    """Why the Raw gaze layer greys: a replay without timed samples, or axes
    none of the trial's samples can be placed on."""

    disabled: bool
    reason: str
    #: Only samples on this trial can fail the axes; whether a trial with
    #: none has anything to draw is the layer row's to decide.
    axis_off: bool


def _heatmap_gate(facts: _RailFacts) -> _HeatmapGate:
    """The Heatmap layer's gate, which its row and its menu share."""
    heat_disabled = not drawn_in(("show_heatmap",), facts.mode)
    heat_reason = _ANIMATE_GREYS["heatmap"] if heat_disabled else ""
    heat_nothing = not facts.has_fixations and not facts.has_words
    heat_nothing_note = (
        f"{ICONS['warning']} This {facts.where} has no fixations and no word boxes."
        + (
            f" Its gaze samples are under {ICONS['raw_gaze']} **Raw gaze**."
            if facts.has_raw_gaze
            else ""
        )
    )
    return _HeatmapGate(heat_disabled, heat_reason, heat_nothing, heat_nothing_note)


def _raw_gaze_gate(facts: _RailFacts) -> _RawGazeGate:
    """The Raw gaze layer's gate, which its row, its menu and the Legends menu
    share."""
    raw_disabled = facts.mode.animates and facts.has_raw_gaze and not facts.timed_gaze
    raw_reason = (
        "Playback needs gaze samples with timestamps and screen coordinates. "
        "Turn off Playback to inspect samples without timing."
        if raw_disabled
        else ""
    )
    raw_axis_off = (
        not facts.mode.animates
        and facts.has_raw_gaze
        and not (
            charts.drawable_raw_samples(
                facts.fields,
                facts.trial_samples,
                facts.primary_fix,
                facts.reading_words,
            )
            or charts.drawable_raw_samples(
                facts.fields, facts.b_samples, facts.b_fix, facts.b_words
            )
        )
    )
    return _RawGazeGate(bool(raw_disabled), raw_reason, bool(raw_axis_off))


def replay_draws_events() -> bool:
    """Whether a replay would draw anything timed by the fixations, apart from
    a gaze spotlight (`spotlight_on`)."""
    ss = st.session_state
    return bool(
        ss.get("global_show_fixations", True)
        or ss.get("global_show_saccades", True)
        or _word_replay_on()
    )


def spotlight_on() -> bool:
    """A gaze spotlight can carry playback on its own: it follows the fixations
    of a reading whose raw gaze samples don't play."""
    return bool(st.session_state.get("global_gaze_spotlight"))


def _word_replay_on() -> bool:
    """A word highlight can carry playback on its own while text is visible."""
    ss = st.session_state
    return bool(
        ss.get("global_highlight_current_word")
        and ss.get("global_show_stimulus", True)
        and ss.get("global_show_text", True)
        and not ss.get("global_redact_text")
    )


def _draw_layer_rows(
    layers: DeltaGenerator,
    facts: _RailFacts,
    heat: _HeatmapGate,
    raw: _RawGazeGate,
) -> _LayerRows:
    """The Layers tab's rows: each layer's menu beside its switch."""
    ss = st.session_state
    carried = facts.has_fixations and (
        (facts.has_words and _word_replay_on()) or spotlight_on()
    )
    needs_path = facts.mode.animates and not facts.gaze_on and not carried
    last_replay_fix = needs_path and not ss.get("global_show_saccades", True)
    last_replay_sac = needs_path and not ss.get("global_show_fixations", True)
    show_fix, fix_grp = _layer_row(
        layers,
        "Fixations",
        icon=ICONS["fixations"],
        slug="fix",
        visibility_key="global_show_fixations",
        on_change=clear_replay_layer_restore,
        disabled=not facts.has_fixations or not facts.has_markers or last_replay_fix,
        help=_greyed_help(
            (not facts.has_fixations, f"This {facts.where} has no fixations."),
            (not facts.has_markers, facts.fix_axis_help),
            (last_replay_fix, _REPLAY_LAYER_HELP),
        ),
    )
    show_saccades, sac_grp = _layer_row(
        layers,
        "Connect fixations in order" if facts.sequence else "Saccades",
        icon=ICONS["saccades"],
        slug="sac",
        visibility_key="global_show_saccades",
        on_change=clear_replay_layer_restore,
        # On a chart the line joins the markers' points, so it needs them.
        disabled=not facts.has_fixations
        or (facts.chart_axes and not facts.has_markers)
        or last_replay_sac,
        help=_greyed_help(
            (not facts.has_fixations, f"This {facts.where} has no fixations."),
            (facts.chart_axes and not facts.has_markers, facts.fix_axis_help),
            (last_replay_sac, _REPLAY_LAYER_HELP),
            (facts.sequence, "Join each reading's fixations in reading order."),
        ),
    )
    # A master switch for the section's layers (text, image), matching
    # Fixations/Saccades. It never touches `global_show_text` /
    # `global_show_stimulus_image` themselves, so each keeps whatever the user
    # set; it only ANDs into the *effective* values `_collect_viz_settings`
    # returns — turning it back on reveals exactly what was configured before,
    # with nothing to restore.
    show_stimulus, stim_grp = _layer_row(
        layers,
        "Stimulus",
        icon=ICONS["stimulus"],
        slug="stim",
        visibility_key="global_show_stimulus",
        disabled=facts.chart_axes,
        help=_SCREEN_HELP if facts.chart_axes else None,
    )
    # Word boxes are a section of their own, with a style (outline + fill) that
    # the Stimulus popover has no room for. Its switch is `global_show_word_boxes`,
    # and the Stimulus master switch does not gate it.
    show_word_boxes, boxes_grp = _layer_row(
        layers,
        "Word boxes",
        icon=ICONS["word_boxes"],
        slug="boxes",
        visibility_key="global_show_word_boxes",
        # No word boxes: the popover body's own `_layer_off` caption says it.
        disabled=not facts.has_words or facts.chart_axes,
        help=_greyed_help(
            (not facts.has_words, f"This {facts.where} has no word boxes."),
            (facts.chart_axes, _SCREEN_HELP),
        ),
    )
    # Heatmap and Raw gaze are peer sections,
    # each with exactly one thing to switch, so each carries its own toggle
    # on the row the way Fixations/Saccades do.
    show_heatmap, heatmap_grp = _layer_row(
        layers,
        "Heatmap",
        icon=ICONS["heatmap"],
        slug="heatmap",
        visibility_key="global_show_heatmap",
        disabled=heat.disabled or heat.nothing or facts.chart_axes,
        help=_greyed_help(
            (facts.chart_axes, _SCREEN_HELP),
            (
                heat.nothing,
                f"This {facts.where} has no fixations and no word boxes.",
            ),
            (heat.disabled, heat.reason),
        ),
    )
    last_replay_raw = bool(
        facts.gaze_on
        and not carried
        and not (facts.has_fixations and (show_fix or show_saccades))
    )
    # The switch is one setting for every trial, so a trial with no samples of
    # its own keeps it live while the dataset has samples elsewhere: switched on
    # elsewhere, it says above the plot that nothing is drawn here, and it can
    # be switched off from here. The gate never reads the switch's own value —
    # greying it in the rerun that turns it off would drop the click.
    raw_nothing = not facts.has_raw_gaze and (
        facts.raw_gaze is None or facts.raw_gaze.empty
    )
    show_raw_gaze, raw_gaze_grp = _layer_row(
        layers,
        "Raw gaze",
        icon=ICONS["raw_gaze"],
        slug="rawgaze",
        visibility_key="global_show_raw_gaze",
        disabled=raw_nothing or raw.disabled or raw.axis_off or last_replay_raw,
        help=_greyed_help(
            (raw.axis_off, _RAW_AXIS_HELP),
            (raw_nothing, "No raw gaze samples in the trials shown."),
            (raw.disabled, raw.reason),
            (last_replay_raw, _REPLAY_LAYER_HELP),
        ),
        note=gated_help(
            ""
            if facts.has_raw_gaze
            else f"{ICONS['warning']} No raw gaze samples to show.",
            raw.reason,
        ),
    )
    context_menu.render(
        layers,
        [_layer_menu(*layer) for layer in RAIL_LAYERS],
        key=LAYER_MENU_KEY,
    )
    return _LayerRows(
        _Layer(show_fix, fix_grp),
        _Layer(show_saccades, sac_grp),
        _Layer(show_stimulus, stim_grp),
        _Layer(show_word_boxes, boxes_grp),
        _Layer(show_heatmap, heatmap_grp),
        _Layer(show_raw_gaze, raw_gaze_grp),
    )


class _FilterSlots(NamedTuple):
    """Where Filters & highlights draws A's fixation and saccade filters, and
    the status beside its button."""

    status: DeltaGenerator
    fixations: DeltaGenerator
    saccades: DeltaGenerator


def _draw_filter_menu(
    layers: DeltaGenerator, facts: _RailFacts, slots: dict[str, Any] | None
) -> _FilterSlots:
    """The Filters & highlights menu, with a tab per reading in Compare, whose
    B, C and D tabs the view fills (``slots``)."""
    filter_row = layers.container(
        horizontal=True,
        wrap=False,
        vertical_alignment="center",
        gap="xsmall",
        key="plot_filter_row",
    )
    filter_grp = _plot_menu(
        filter_row, "Filters & highlights", icon=ICONS["plot_filter"], slug="filter"
    )
    # A stateful popover's label is part of its identity. Keep the live status
    # beside the button so editing a filter leaves the menu open.
    filter_status = filter_row.empty()
    if facts.no_fixations_note:
        filter_grp.caption(facts.no_fixations_note)
    filter_grp.caption(
        "Filter or highlight fixations and saccades here. The trial list stays the "
        "same."
    )
    if (facts.mode.compares or facts.compare_meta is not None) and slots is not None:
        # Keep the window available when it excludes all of B's fixations.
        # C and D get a tab each while Compare has a row for them.
        shown = shown_compare_scanpaths()
        reading_a, reading_b, *later = filter_grp.tabs(
            [f"Reading {COMPARE_SIDE_LETTERS[idx]}" for idx, _name in shown],
            key="plot_filter_readings",
            on_change="rerun"
            if st.session_state.get("_plot_finder_used")
            else "ignore",
        )
        slots["compare_filter"] = reading_b
        for (idx, _name), tab in zip(shown[2:], later, strict=True):
            slots[f"compare_filter_{idx}"] = tab
        slots["compare_filter_status"] = filter_status
    else:
        reading_a = filter_grp
    filter_fix_slot = reading_a.container()
    filter_sac_slot = reading_a.container()
    return _FilterSlots(filter_status, filter_fix_slot, filter_sac_slot)


class _FixationPicks(NamedTuple):
    """What the Fixations menu's detail sections read off its first rows."""

    color_by: str | None
    #: The column the markers are coloured by is numeric.
    numeric_color: bool
    show_fixation_index: bool
    #: Whether the mode draws the colour mapping, and why not.
    metric_disabled: bool
    metric_reason: str


def _draw_fixations_menu(facts: _RailFacts, layer: _Layer) -> None:
    """The Fixations menu: the markers' colour, size, opacity and index, then
    their shape, duration scale, colour range and position."""
    # Every title in this popover is short, so its label column is
    # narrower than the rail's, bringing the fields closer to their titles; the
    # keyed container is what `styles.py` spaces the rows apart by.
    with (
        layer.menu,
        _layer_off(
            f"{ICONS['fixations']} Fixations",
            off=not layer.shown or not facts.has_fixations or not facts.has_markers,
            reason=facts.no_fixations_note
            or (None if facts.has_markers else facts.fix_axis_help),
        ),
        popover_rows("fix") as form,
    ):
        primary = st.container()
        fix_marker = detail_section(
            "Marker appearance", key="plot_detail_fix_marker", track=True
        )
        fix_duration = detail_section(
            "Size by duration", key="plot_detail_fix_duration", track=True
        )
        fixation_colors = detail_section(
            "Color range and color bar", key="plot_detail_fix_colors", track=True
        )
        fix_position = detail_section(
            "Position on the text", key="plot_detail_fix_position", track=True
        )
        if _menu_drawn(layer.menu):
            with primary:
                picks = _draw_fixation_marker_rows(form, facts)
            if _details_drawn(layer.menu, fix_marker):
                with fix_marker:
                    _draw_fixation_shape_rows(form, facts, picks)
            if _details_drawn(layer.menu, fix_duration):
                with fix_duration:
                    _render_duration_scale_rows()
            if _details_drawn(layer.menu, fixation_colors):
                with fixation_colors:
                    _draw_fixation_color_range_rows(form, facts, picks)
            if _details_drawn(layer.menu, fix_position):
                with fix_position:
                    _draw_fixation_position_rows(form, facts)


def _draw_fixation_marker_rows(form: Form, facts: _RailFacts) -> _FixationPicks:
    """The Fixations menu's first rows: Color, Size, Opacity and Fixation index."""
    color_by, metric_disabled, metric_reason = _draw_fixation_color_rows(form, facts)
    numeric_color = color_by in facts.trial_fixations and pd.api.types.is_numeric_dtype(
        facts.trial_fixations[color_by]
    )
    _draw_fixation_size_rows(form, facts, uniform=color_by == UNIFORM_COLOR_FIELD)
    show_fixation_index = _draw_fixation_index_rows(form, facts)
    return _FixationPicks(
        color_by,
        bool(numeric_color),
        show_fixation_index,
        metric_disabled,
        metric_reason,
    )


def _draw_fixation_color_rows(
    form: Form, facts: _RailFacts
) -> tuple[str | None, bool, str]:
    """The fixations' Color row (and A's outline in Compare): the field the
    markers are coloured by, and whether the mode draws that mapping, and why
    not."""
    # The metric that maps to fixation HUE — applies on every render path.
    # In Compare and the co-animation (Animate + Compare) the chosen values
    # — numeric, a category, or the text line — fill both scanpaths'
    # markers on one shared scale / one shared category→colour mapping,
    # and each scanpath's flat colour becomes its marker outline.
    metric_disabled, metric_reason = _mode_gate(facts.mode)
    by_text = gated_help(
        "Choose one color, a numeric field for a color scale, or a category "
        "for a separate color per group. Both readings use the same mapping in Compare.",
        metric_reason,
    )
    by_disabled, by_help = form.grey(metric_disabled, by_text)
    # In Compare this group *is* scanpath A's: its colour, size and opacity
    # rows write A's `cmp0_*` keys (the figure-wide ones are inert there),
    # and scanpath B's group follows it. Shape and the duration scale stay
    # shared by both.
    by_col, style_col = split_row(
        (
            form.heading(
                _COMPARE_SCANPATHS[0][1],
                _COMPARE_SCANPATH_HELP[0] + " Color, size and opacity "
                "are set per scanpath; shape and duration scale are shared.",
            ).sub("Color", by_text)
            if facts.mode.compares
            else form.sub(
                "Color",
                by_text,
                section="Marker",
                section_help="How fixation markers are drawn.",
            )
        ),
        0.6,
        0.4,
    )
    # The dataset's own names, its columns before the app's.
    rail_names = rail_column_names()
    color_labels = rail_names.option_labels(
        facts.color_fields,
        {
            UNIFORM_COLOR_FIELD: "One color",
            "line": "Text line" + cn.COMPUTED_SUFFIX,
        },
        roles=True,
    )
    color_by = edit_model(
        by_col.selectbox,
        "Color fixations by",
        # "line" is no column of either table, so it is placed by hand,
        # after the app's own fields like the computed field it is.
        options=rail_names.sort_options(
            [f for f in facts.color_fields if f != "line"],
            first=(UNIFORM_COLOR_FIELD,),
        )
        + (["line"] if "line" in facts.color_fields else []),
        format_func=color_labels.__getitem__,
        key="global_color_by",
        vocabulary=tuple(color_labels.items()),
        # A chosen colour range is in the units of the column it was
        # chosen for, so picking another column puts it back to auto rather
        # than clamping ms into, say, surprisal's (often one-value) span.
        on_change=partial(forget_color_range, "global_fixation_color_range"),
        disabled=by_disabled,
        help=by_help,
        label_visibility="collapsed",
    )
    if color_by == UNIFORM_COLOR_FIELD and facts.mode.compares:
        _compare_fixation_color_picker(style_col, 0)
    elif color_by == UNIFORM_COLOR_FIELD:
        _dis, _reason = _mode_gate(facts.mode, **_NO_COMPARE_GATE)
        _dis, _tip = form.grey(
            _dis,
            gated_help("The color of every fixation marker.", _reason),
        )
        edit_model(
            style_col.color_picker,
            "Fixation color",
            key="global_fixation_color",
            disabled=_dis,
            help=_tip,
            label_visibility="collapsed",
        )
    else:
        # 'line' and a categorical column are drawn from a discrete
        # palette, so the colorscale is idle for them — greyed, not hidden.
        discrete = color_by == "line" or (
            color_by in facts.trial_fixations.columns
            and not pd.api.types.is_numeric_dtype(facts.trial_fixations[color_by])
        )
        _dis, _tip = form.grey(
            metric_disabled or discrete,
            gated_help(
                "The color scale for a numeric column. Not used for **Text line** or "
                "a categorical column.",
                metric_reason,
            ),
        )
        _colorscale_picker(
            style_col,
            "Colorscale",
            "global_fixation_colorscale",
            disabled=_dis,
            help_text=_tip,
        )
    if facts.mode.compares and color_by != UNIFORM_COLOR_FIELD:
        # A column fills the markers, so A's colour is their outline.
        _compare_fixation_color_picker(form.sub("Outline", _COMPARE_OUTLINE_HELP), 0)
    return color_by, metric_disabled, metric_reason


def _draw_fixation_size_rows(form: Form, facts: _RailFacts, *, uniform: bool) -> None:
    """The fixations' Size and Opacity rows, A's in Compare, with B's group
    after them. ``uniform``: the markers are one colour."""
    # Size / opacity are per-scanpath in Compare (`cmp*_marker_size_range`
    # / `cmp*_fixation_opacity` override these there), so they carry its gate.
    _dis, _reason = _mode_gate(facts.mode, **_NO_COMPARE_GATE)
    size_text = "Smallest and largest marker diameter, in px."
    if facts.mode.compares:
        _compare_size_slider(0, size_text)
    else:
        size_help = gated_help(size_text, _reason)
        _range_slider(
            form.sub("Size", size_help),
            "Size",
            key="global_marker_size_range",
            min_value=4,
            max_value=40,
            disabled=_dis,
            help=size_help,
        )
    if facts.mode.compares:
        _compare_opacity_slider(0)
        # Scanpath B's group, straight under A's.
        _render_compare_fix_styles(uniform=uniform)
    else:
        opac_help = gated_help(
            "Marker opacity; lower it to see overlapping fixations.",
            _reason,
        )
        numeric_slider(
            form.sub("Opacity", opac_help),
            "Opacity",
            key=GLOBAL_FIXATION_OPACITY,
            min_value=field_bounds("fixation_opacity")[0],
            max_value=field_bounds("fixation_opacity")[1],
            step=0.05,
            slider_format="%.2f",
            disabled=_dis,
            help=opac_help,
        )


def _draw_fixation_index_rows(form: Form, facts: _RailFacts) -> bool:
    """The Fixation index row: whether each fixation is numbered."""
    # The checkbox says what it does ("Show") and the number box is
    # captioned, so the row reads without hovering.
    show_fixation_index, color_col, size_cap_col, size_col = form.check(
        "Fixation index",
        "Number each fixation by its order in the trial.",
        key="global_show_fixation_index",
        editor=ModelMenu(),
        split=(0.26, 0.2, 0.18, 0.36),
    )
    # In Compare (and in a dual animation) the index labels are tinted to
    # each scanpath's own colour, so the global colour is inert there.
    _dis, _reason = _mode_gate(facts.mode, **_NO_COMPARE_GATE)
    _dis, _tip = form.grey(
        _dis or not show_fixation_index,
        gated_help("Fixation-index label color.", _reason),
    )
    edit_model(
        color_col.color_picker,
        "Index label color",
        key=GLOBAL_FIXATION_INDEX_FONT_COLOR,
        disabled=_dis,
        help=_tip,
        label_visibility="collapsed",
    )
    _dis, _tip = form.grey(
        not show_fixation_index,
        "Index label size, in px.",
    )
    row_label(size_cap_col, "Size", muted=True)
    ModelMenu().draw(
        size_col.number_input,
        "Index label size",
        key=(GLOBAL_FIXATION_INDEX_FONT_SIZE, "__num_px"),
        min_value=ORDER_FONT_SIZE_BOUNDS[0],
        max_value=ORDER_FONT_SIZE_BOUNDS[1],
        step=1,
        disabled=_dis,
        help=_tip,
        label_visibility="collapsed",
    )
    return show_fixation_index


def _draw_fixation_shape_rows(
    form: Form, facts: _RailFacts, picks: _FixationPicks
) -> None:
    """Marker appearance: shape, outline and where the index number sits."""
    # Shape survives greyscale printing where hue doesn't, and it is a
    # true global — the one marker property Compare does NOT override
    # per scanpath.
    shape_text = (
        "Marker shape. Applies to every figure, and to both scanpaths in Compare."
    )
    shape_dis, shape_help = form.grey(False, shape_text)
    edit_model(
        form.sub("Shape", shape_text).selectbox,
        "Marker shape",
        options=list(FIXATION_SYMBOLS),
        format_func=lambda s: FIXATION_SYMBOLS[s],
        key="global_fixation_symbol",
        disabled=shape_dis,
        help=shape_help,
        label_visibility="collapsed",
    )
    # The outline round each filled marker — one for every figure, both
    # scanpaths of a comparison included. A hollow marker's ring is its
    # colour.
    if facts.mode.compares:
        # Cross-dataset colouring falls back to uniform if the field
        # is absent or has different types in the two readings.
        shared_fill = picks.color_by not in (
            None,
            UNIFORM_COLOR_FIELD,
            "line",
        ) and (
            picks.color_by in facts.primary_fix
            and facts.b_fix is not None
            and picks.color_by in facts.b_fix
            and pd.api.types.is_numeric_dtype(facts.primary_fix[picks.color_by])
            == pd.api.types.is_numeric_dtype(facts.b_fix[picks.color_by])
        )
        fixed_outline = all(
            not drawable
            or shared_fill
            or (picks.color_by == "line" and boxes)
            or st.session_state.get(f"cmp{idx}_hollow_fixations")
            for idx, (drawable, boxes) in enumerate(
                (
                    (facts.primary_markers, facts.primary_words),
                    (facts.secondary_markers, facts.b_has_words),
                )
            )
        )
    else:
        fixed_outline = bool(st.session_state.get("global_hollow_fixations"))
    _render_marker_outline_row(
        comparing=facts.mode.compares, identity_outline=fixed_outline
    )
    position_text = "Put each index number above its fixation, inside it, or below it."
    _dis, _tip = form.grey(not picks.show_fixation_index, position_text)
    edit_model(
        form.row("Number position", position_text)[0].segmented_control,
        "Index label position",
        options=choice("fixation_index_position").values,
        format_func=str.capitalize,
        key=GLOBAL_FIXATION_INDEX_POSITION,
        disabled=_dis,
        help=_tip,
        label_visibility="collapsed",
    )


def _draw_fixation_color_range_rows(
    form: Form, facts: _RailFacts, picks: _FixationPicks
) -> None:
    """Color range and color bar, for a numeric colour mapping."""
    if picks.numeric_color:
        values = facts.trial_fixations[picks.color_by]
        finite = values[np.isfinite(values)]
        if finite.empty:
            st.caption(
                "This reading has no usable values for the color range. Choose "
                "another field or One color."
            )
        else:
            cmin, cmax = float(finite.min()), float(finite.max())
            explicit = rail_settings.explicit_pair(
                st.session_state.get("global_fixation_color_range")
            )
            fractional = any(v % 1 for v in (cmin, cmax, *(explicit or ())))
            range_help = "The values at the two ends of the color scale."
            _render_color_range(
                form.sub("Range", range_help),
                "Fixation color range",
                "global_fixation_color_range",
                cmin,
                cmax if cmax > cmin else cmin + 1.0,
                step=0.01 if fractional else 1.0,
                slider_format="%.3g" if fractional else "%d",
                number_format="%.6g" if fractional else "%d",
                disabled=picks.metric_disabled,
                reason=picks.metric_reason,
                help=range_help,
            )
    if picks.color_by == UNIFORM_COLOR_FIELD:
        bar_idle = f"{ICONS['warning']} No color bar: the markers are one color."
    elif not picks.numeric_color:
        bar_idle = (
            f"{ICONS['warning']} No color bar for **Text line** or a categorical "
            f"color. Its legend is in {ICONS['figure']} **Figure** "
            f"→ **Legends** → **{LEGEND_KIND_LABELS['colors']}**."
        )
    else:
        bar_idle = ""
    _render_colorbar_rows(
        "fixation",
        disabled=picks.metric_disabled or bool(bar_idle),
        reason=picks.metric_reason or bar_idle,
    )


def _draw_fixation_position_rows(form: Form, facts: _RailFacts) -> None:
    """Position on the text: snapping onto the line, and drift correction."""
    static_disabled, static_reason = _mode_gate(facts.mode, **_STATIC_ONLY_GATE)
    snap_disabled = static_disabled or facts.chart_axes or not facts.primary_words
    snap_reason = _SCREEN_HELP if facts.chart_axes else static_reason
    snapped, _ = form.check(
        "Snap",
        gated_help(
            "Move each fixation up or down onto its text line, keeping its "
            "x. It goes to its word's line, or else the nearest line.",
            snap_reason,
        ),
        label="To line",
        split=(0.4, 0.6),
        key="global_fixation_snap_to_line",
        editor=ModelMenu(),
        disabled=snap_disabled,
    )
    position_help = gated_help(
        "Where on its line a snapped fixation sits, in line heights: 0 is "
        "the middle, −0.5 the top edge, 0.5 the bottom edge.",
        snap_reason,
    )
    numeric_slider(
        form.sub("Position", position_help),
        "Snap position",
        key="global_fixation_snap_position",
        min_value=SNAP_POSITION_BOUNDS[0],
        max_value=SNAP_POSITION_BOUNDS[1],
        step=0.05,
        slider_format="%.2f",
        disabled=snap_disabled or not snapped,
        help=position_help,
    )
    # Not fully integrated, so hidden unless SCANPATH_EXPERIMENTAL
    # is set. The keys keep their defaults ("Off"), so nothing downstream
    # needs a second gate to render correctly.
    if drift_correction_enabled():
        align_algo = form.field(
            "selectbox",
            "Drift correction",
            options=ALIGN_OPTIONS,
            format_func=align_method_label,
            key="global_drift_correction",
            editor=ModelMenu(),
            help="Move each fixation vertically onto the text line an "
            "algorithm assigns it to (Carr et al., 2021). Off keeps the "
            "recorded positions. Compare the algorithms in "
            f"{ICONS['line_assignment']} Line assignment.",
        )
        if align_algo != "Off":
            form.field(
                "checkbox",
                "Show drift connectors",
                key="global_drift_connectors",
                editor=ModelMenu(),
                disabled=static_disabled
                or facts.chart_axes
                or not facts.primary_words
                or st.session_state.get("global_drift_correction", "Off") == "Off",
                help=gated_help(
                    "A faint line from each fixation's recorded position to "
                    "its corrected one.",
                    static_reason,
                ),
            )


def _draw_fixation_filters(
    slot: DeltaGenerator, facts: _RailFacts, rows: _LayerRows, status: DeltaGenerator
) -> None:
    """A's fixation filters: the index window and the cleaning rules."""
    with (
        _rail_subsection(
            slot,
            f"{ICONS['fixations']} Fixations{_fixation_filter_badge()}",
            first=True,
        ),
        popover_rows("filter_fix"),
    ):
        line_visible = rows.sac.shown and (
            not facts.chart_axes or facts.primary_markers
        )
        show_markers = rows.fix.shown and facts.primary_markers
        window_active = (
            show_markers
            or line_visible
            or (not facts.chart_axes and not facts.mode.animates and rows.heatmap.shown)
        )
        with _layer_off(
            "Fixation index range",
            off=not window_active or not facts.has_fixations,
            reason="Show a layer that uses fixations to adjust the index range.",
        ):
            windowed = _render_fix_range_slider(facts.fix_range_fixations)
        _mark_active_plot_filters(status, windowed=windowed)
        _render_fixation_cleaning(
            disabled=not facts.has_fixations
            or not (
                show_markers
                or ((facts.mode.animates or facts.sequence) and line_visible)
            ),
            available=_available_fixation_rules(
                facts.primary_fix, has_words=facts.primary_words
            ),
            comparing=facts.mode.compares,
            show_markers=show_markers,
            secondary_available=_available_fixation_rules(
                facts.b_fix,
                has_words=facts.b_has_words,
                foreign=bool(facts.secondary.get("dataset")),
            )
            if rows.fix.shown and facts.secondary_markers
            else None,
            selection_gate=_selection_gate(facts),
        )


class _SaccadePicks(NamedTuple):
    """What the Saccades menu's detail section reads off its first rows."""

    #: Whether reading-class colours and arcs are drawn here, and why not.
    class_disabled: bool
    class_reason: str
    arrows_on: bool


def _draw_saccades_menu(facts: _RailFacts, layer: _Layer) -> None:
    """The Saccades menu: their colour, width and arrows, then the line's
    style, opacity, shape and arrowheads."""
    # Each scanpath can use its own colour, width, and dash in Compare.
    with (
        layer.menu,
        _layer_off(
            f"{ICONS['saccades']} Saccades",
            off=not layer.shown
            or not facts.has_fixations
            or (facts.chart_axes and not facts.has_markers),
            reason=facts.no_fixations_note
            or (
                facts.fix_axis_help
                if facts.chart_axes and not facts.has_markers
                else None
            ),
        ),
        popover_rows("sac") as form,
    ):
        primary = st.container()
        sac_line = detail_section(
            "Line and arrow appearance", key="plot_detail_sac_line", track=True
        )
        if _menu_drawn(layer.menu):
            with primary:
                picks = _draw_saccade_line_rows(form, facts)
            if _details_drawn(layer.menu, sac_line):
                with sac_line:
                    _draw_saccade_style_rows(form, facts, picks)


def _draw_saccade_line_rows(form: Form, facts: _RailFacts) -> _SaccadePicks:
    """The Saccades menu's first rows: Source, Color, Width and Direction arrows."""
    # Uniform colour, the two-way forward-vs-regression
    # split, or the full reading-class breakdown. Reading-class colouring
    # is a `make_scanpath_figure` feature — the animation draws one
    # uniform saccade colour and the comparison overlay one colour per
    # scanpath — so the mode picker greys out in both.
    class_disabled, class_reason = _mode_gate(facts.mode, **_STATIC_ONLY_GATE)
    if facts.sequence:
        class_disabled, class_reason = (
            True,
            "Saccade classes and arcs use screen coordinates.",
        )
    if facts.recorded_saccades:
        # Honoured by the static figure and Compare, not the replay.
        source_disabled, source_reason = _mode_gate(facts.mode, in_animation=False)
        if facts.sequence:
            source_disabled, source_reason = class_disabled, class_reason
        _render_saccade_source(form, disabled=source_disabled, reason=source_reason)
    _draw_saccade_color_rows(form, facts, (class_disabled, class_reason))
    if facts.mode.compares:
        _compare_saccade_line_rows(0)
    else:
        _dis, _reason = _mode_gate(facts.mode, **_NO_COMPARE_GATE)
        width_help = gated_help("Thickness of the saccade lines. Default 2.", _reason)
        numeric_slider(
            form.sub("Width", width_help),
            "Saccade line width",
            key="global_saccade_width",
            min_value=SACCADE_WIDTH_BOUNDS[0],
            max_value=SACCADE_WIDTH_BOUNDS[1],
            step=0.5,
            slider_format="%.1f px",
            number_format="%.1f",
            disabled=_dis,
            help=width_help,
        )
    if facts.mode.compares:
        _render_compare_saccade_styles()
    # `make_scanpath_animation` has an arrow layer of its own (each
    # arrowhead un-masks with the saccade it belongs to), so direction
    # arrows reach all three builders.
    arrows_on, _ = form.check(
        "Direction arrows",
        _SCREEN_HELP
        if facts.sequence
        else "An arrowhead on each saccade, pointing in the gaze direction.",
        key="global_show_saccade_arrows",
        editor=ModelMenu(),
        disabled=facts.sequence,
    )
    return _SaccadePicks(class_disabled, class_reason, arrows_on)


def _draw_saccade_color_rows(
    form: Form, facts: _RailFacts, class_gate: tuple[bool, str]
) -> None:
    """The saccades' Color row: one colour, two, or one per reading class.
    ``class_gate``: whether reading-class colours are drawn here, and why not."""
    class_disabled, class_reason = class_gate
    # The single uniform colour, style and width: honoured by the static
    # figure and the animation; Compare paints each scanpath in its own
    # colour and style instead (see `_render_compare_saccade_styles`).
    _dis, _reason = _mode_gate(facts.mode, **_NO_COMPARE_GATE)
    mode_text = gated_help(
        "One color: all saccades alike. Forward / regression: two colors. By type: "
        "forward, skip, refixation, return sweep and regression.",
        class_reason,
    )
    mode_disabled, mode_help = form.grey(class_disabled, mode_text)
    # In Compare this group *is* scanpath A's, as the Fixations popover's
    # *Marker* group is: its colour, style and width rows write A's
    # `cmp0_*` keys, and scanpath B's group follows the shared Shape row.
    mode_col, swatch_col = split_row(
        (
            form.heading(
                _COMPARE_SCANPATHS[0][1],
                _COMPARE_SCANPATH_HELP[0] + " Color, style and width are "
                "set per scanpath; opacity, shape and direction arrows "
                "are shared.",
            ).sub("Color", mode_text)
            if facts.mode.compares
            else form.sub(
                "Color",
                mode_text,
                section="Line",
                section_help="The line connects visible fixations in reading order."
                if facts.sequence
                else "How saccades are drawn.",
            )
        ),
        0.6,
        0.4,
    )
    color_mode = edit_model(
        mode_col.selectbox,
        "Saccade color",
        options=SACCADE_COLOR_MODES,
        key="global_saccade_color_mode",
        disabled=mode_disabled,
        help=mode_help,
        label_visibility="collapsed",
    )
    # In Animate / Compare the class breakdown never draws, so the slot
    # keeps the uniform swatch rather than showing five dead class ones.
    if facts.mode.compares:
        _compare_saccade_color_picker(swatch_col, 0)
    elif color_mode == "One color" or class_disabled:
        swatch_disabled, swatch_help = form.grey(
            _dis,
            gated_help("Color of the saccade lines and direction arrows.", _reason),
        )
        edit_model(
            swatch_col.color_picker,
            "Line color",
            key="global_saccade_color",
            disabled=swatch_disabled,
            help=swatch_help,
            label_visibility="collapsed",
        )
    else:
        _draw_saccade_class_swatches(form, color_mode)


def _draw_saccade_class_swatches(form: Form, color_mode: str | None) -> None:
    """A colour picker for each reading class ``color_mode`` draws with."""
    # The two-way mode reuses the same class colours, so only
    # the pickers it actually draws with, three to a row.
    classes = (
        list(SACCADE_DIRECTION_CLASSES)
        if color_mode == "Forward / regression"
        else list(SACCADE_CLASS_EDITABLE)
    )
    classes_help = (
        "Saccades grouped by where they land relative to the fixation they leave."
        if color_mode == "By type"
        else "Skips, refixations and return sweeps count as forward; "
        "saccades that start or land off the text are *Off the text*."
    )
    swatch_disabled, _ = form.grey(False, None)
    for start in range(0, len(classes), 3):
        row = form.sub("Types" if start == 0 else None, classes_help)
        for col, cls_name in zip(
            row.columns(3, gap=LABEL_GAP), classes[start : start + 3]
        ):
            edit_model(
                col.color_picker,
                SACCADE_CLASS_LABELS[cls_name],
                key=f"global_saccade_color_{cls_name}",
                disabled=swatch_disabled,
            )


def _draw_saccade_style_rows(
    form: Form, facts: _RailFacts, picks: _SaccadePicks
) -> None:
    """Line and arrow appearance: style, opacity, shape and arrowhead size."""
    _dis, _reason = _mode_gate(facts.mode, **_NO_COMPARE_GATE)
    if not facts.mode.compares:
        if st.session_state.get("global_saccade_style") not in SACCADE_DASH_OPTIONS:
            st.session_state["global_saccade_style"] = "Solid"
        style_text = gated_help(
            "Stroke style for the line connecting fixations.", _reason
        )
        style_disabled, style_help = form.grey(_dis, style_text)
        edit_model(
            form.sub("Style", style_text).selectbox,
            "Saccade line style",
            options=list(SACCADE_DASH_OPTIONS.keys()),
            format_func=_SACCADE_DASH_LABELS.__getitem__,
            key="global_saccade_style",
            disabled=style_disabled,
            help=style_help,
            label_visibility="collapsed",
        )
    # One opacity for the lines and their arrows, on every figure —
    # in Compare and the co-animation both scanpaths share it, as they
    # share Shape below (their own colour, style and width tell them apart).
    opacity_text = (
        "Opacity of the saccade lines and direction arrows; lower it to bring "
        "the fixations forward."
        + (" Shared by both scanpaths." if facts.mode.compares else "")
    )
    numeric_slider(
        form.sub("Opacity", opacity_text),
        "Saccade opacity",
        key=GLOBAL_SACCADE_OPACITY,
        min_value=field_bounds("saccade_opacity")[0],
        max_value=field_bounds("saccade_opacity")[1],
        step=0.05,
        slider_format="%.2f",
        help=opacity_text,
    )
    # "Linear reading" schematic — arched saccades. Its paired
    # control, Snap to line, is under Fixations because it moves
    # fixations. Arcs are a `make_scanpath_figure` feature.
    shape_text = gated_help(
        "Straight lines, or upward **arcs** over the text. Arcs pair "
        f"well with {ICONS['fixations']} Fixations → **Position on the text** → **Snap** → "
        "**To line**.",
        picks.class_reason,
    )
    shape_disabled, shape_help = form.grey(picks.class_disabled, shape_text)
    edit_model(
        form.sub("Shape", shape_text).segmented_control,
        "Line shape",
        options=choice("saccade_render_mode").values,
        format_func={
            "Straight": "─ Straight",
            "Arc": "⌒ Arc",
        }.__getitem__,
        key="global_saccade_render_mode",
        disabled=shape_disabled,
        help=shape_help,
        label_visibility="collapsed",
    )
    # The arrowheads' place on the saccade, and their size.
    arrows_drawn = picks.arrows_on and not facts.sequence
    position_text = (
        "**Middle** of each saccade, or its **End**, touching the fixation it lands on."
        if picks.arrows_on
        else f"{ICONS['warning']} Used only with **Direction arrows** on."
    )
    position_disabled, position_help = form.grey(not arrows_drawn, position_text)
    edit_model(
        form.sub("Position", position_text, section="Arrows").segmented_control,
        "Arrowhead position",
        options=choice("saccade_arrow_position").values,
        key="global_saccade_arrow_position",
        disabled=position_disabled,
        help=position_help,
        label_visibility="collapsed",
    )
    arrow_help = (
        "The arrowheads' size, in px. Default 12."
        if picks.arrows_on
        else f"{ICONS['warning']} Used only with **Direction arrows** on."
    )
    numeric_slider(
        form.sub("Size", arrow_help),
        "Arrowhead size",
        key="global_saccade_arrow_size",
        min_value=SACCADE_ARROW_SIZE_BOUNDS[0],
        max_value=SACCADE_ARROW_SIZE_BOUNDS[1],
        step=1.0,
        slider_format="%.0f",
        disabled=not arrows_drawn,
        help=arrow_help,
    )


def _draw_saccade_filters(
    slot: DeltaGenerator, facts: _RailFacts, *, shown: bool
) -> None:
    """A's saccade filter: which reading classes are drawn at all."""
    # The saccade *filter* block, the counterpart to `_draw_fixation_filters` —
    # which reading classes are drawn at all, as opposed to what colour they are
    # drawn in. "Show only the regressions" is the figure a reading paper asks
    # for. The static and comparison builders honour it (Compare per scanpath);
    # the animation has no classification to filter on, so the picker greys out
    # there rather than silently dropping the filter (see `RENDER_PATHS.md`).
    _cls_dis, _cls_reason = _saccade_filter_gate(facts.mode)
    with (
        _rail_subsection(
            slot,
            f"{ICONS['saccades']} Saccades{_saccade_filter_badge()}",
            note=_cls_reason,
        ),
        _layer_off(
            f"{ICONS['saccades']} Saccades",
            off=facts.chart_axes or not shown or not facts.has_fixations,
            reason=(
                "Choose screen X and Y to filter saccades by type."
                if facts.chart_axes
                else facts.no_fixations_note or None
            ),
            caption=facts.has_fixations,
        ),
        popover_rows("filter_sac") as form,
    ):
        form.field(
            "multiselect",
            "Show saccade types",
            display="Types",
            **_saccade_picker("global_saccade_types"),
            editor=ModelMenu(),
            disabled=_cls_dis,
            help=gated_help(
                "Draw only saccades of these types (*Off the text*: starts or lands "
                "outside every word box). Empty draws all.",
                _cls_reason,
            ),
        )


class _StimulusText(NamedTuple):
    """The Text switch as the Stimulus menu reads it, and where the canvas
    panel's typography rows go (``None`` while Text appearance is not drawn)."""

    show_labels: bool
    text_slot: DeltaGenerator | None


def _draw_stimulus_menu(facts: _RailFacts, layer: _Layer) -> _StimulusText:
    """The Stimulus menu: Text and Redact, then text appearance, word
    highlights and the stimulus image."""
    # Preserve the stimulus preferences while the selected view hides that layer.
    show_labels = bool(st.session_state.get("global_show_text", True))
    stim_text_slot = None
    with (
        layer.menu,
        _layer_off(
            "Stimulus",
            off=facts.chart_axes or not layer.shown,
            reason=_SCREEN_HELP if facts.chart_axes else None,
        ),
        popover_rows("stim") as form,
    ):
        primary = st.container()
        stim_text = detail_section(
            "Text appearance", key="plot_detail_stim_text", track=True
        )
        stim_highlight = detail_section(
            "Word highlights", key="plot_detail_stim_highlight", track=True
        )
        stim_image = detail_section("Stimulus image", key="plot_detail_stim_image")
        if _menu_drawn(layer.menu):
            with primary:
                show_labels, text_rest = form.check(
                    "Text",
                    "Draw the words at their recorded positions. Text appearance starts "
                    "with the font and size from the dataset’s recording setup.",
                    key="global_show_text",
                    disabled=not facts.has_words,
                    editor=ModelMenu(),
                )
                edit_model(
                    text_rest.checkbox,
                    "Redact",
                    key="global_redact_text",
                    disabled=not facts.has_words,
                    help=(
                        "Replace each word with a rounded block and hide its text in tooltips. "
                        "Other selected tooltip columns and the stimulus image can still carry text."
                    ),
                )

            if _details_drawn(layer.menu, stim_text):
                with stim_text:
                    stim_text_slot = st.container(key="rail_rows_stim_text")
            if _details_drawn(layer.menu, stim_highlight):
                with stim_highlight:
                    _draw_word_highlight_rows(form, facts, show_labels=show_labels)
        with stim_image:
            _draw_stimulus_image_rows(form, facts, layer)
    return _StimulusText(show_labels, stim_text_slot)


def _draw_word_highlight_rows(
    form: Form, facts: _RailFacts, *, show_labels: bool
) -> None:
    """Word highlights: mark the words a true/false column flags, and how."""
    # "Highlight a span": the canonical value lives in
    # `global_highlight_style` (the chosen style or "None"),
    # which is what deep links / Share / restore carry. The on/off and
    # the style are shadows of it (`shadow_widget_key`): Undo, a design
    # or a settings file changes it without them, and under fixed keys
    # a closed menu would send back the switch and style it last
    # showed, and their callbacks would write that old style back.
    canonical = st.session_state.get("global_highlight_style", "None")
    if canonical in _SPAN_STYLES:
        st.session_state[_SPAN_STYLE_SHOWN_KEY] = canonical
    span_style = st.session_state.get(_SPAN_STYLE_SHOWN_KEY, _SPAN_STYLES[0])
    on_key = shadow_widget_key("highlight_span_on", canonical != "None", seed=False)
    mode_key = shadow_widget_key("highlight_span_mode", span_style, seed=False)

    def _on_span_toggle() -> None:
        if on_key not in st.session_state:
            return  # the menu was not drawn: no change to apply
        st.session_state["global_highlight_style"] = (
            span_style if st.session_state[on_key] else "None"
        )

    def _on_span_mode() -> None:
        if mode_key not in st.session_state:
            return
        chosen = st.session_state[mode_key]
        st.session_state[_SPAN_STYLE_SHOWN_KEY] = chosen
        st.session_state["global_highlight_style"] = chosen

    span_on, span_rest = form.check(
        "Highlight words",
        "Mark the words where the chosen true/false column is true "
        "(e.g. a target span).",
        key=on_key,
        value=canonical != "None",
        disabled=not facts.has_words or not facts.highlight_options,
        on_change=_on_span_toggle,
    )
    span_off_disabled, _ = form.grey(
        not span_on or not facts.has_words or not facts.highlight_options, None
    )
    if facts.highlight_options:
        highlight_labels = cn.active(st.session_state, "words").option_labels(
            facts.highlight_options
        ) | {
            column: name.capitalize()
            for column, name in ANNOTATED_WORDS.items()
            if column in facts.highlight_options
        }
        # Nothing is seeded outside the demo, and an unseeded
        # selectbox would otherwise pick its first option itself.
        unseeded: dict[str, Any] = (
            {} if "global_highlight_column" in st.session_state else {"index": None}
        )
        edit_model(
            span_rest.selectbox,
            "Highlight words by",
            options=facts.highlight_options,
            format_func=highlight_labels.__getitem__,
            key="global_highlight_column",
            vocabulary=tuple(highlight_labels.items()),
            disabled=span_off_disabled,
            label_visibility="collapsed",
            placeholder="Choose a column",
            **unseeded,
        )
        if st.session_state.get("global_highlight_column") == TAGS_COLUMN:
            _tag_picker(
                form.sub("Tags", "Mark the words with one of these tags, or any tag."),
                HIGHLIGHT_TAGS,
                disabled=span_off_disabled,
            )
    style_help = (
        "**Mark text** colors the span's words (needs **Text** on). "
        "**Mark border** outlines the span. **Underline** draws a line beneath each marked word in its text color (needs **Text** on)."
    )
    mode_col, span_color_col = split_row(form.sub("Style", style_help), 0.75, 0.25)
    span_mode = mode_col.radio(
        "Style",
        options=list(_SPAN_STYLES),
        index=_SPAN_STYLES.index(span_style),
        horizontal=True,
        key=mode_key,
        on_change=_on_span_mode,
        disabled=span_off_disabled,
        label_visibility="collapsed",
    )
    highlight_style = span_mode if span_on else "None"
    st.session_state["global_highlight_style"] = highlight_style
    if span_mode == "Mark border":
        edit_model(
            span_color_col.color_picker,
            "Border color",
            key="global_highlight_border_color",
            disabled=span_off_disabled,
            help=gated_help(
                "Color of the span outline (used with **Mark border**).",
                "",
            ),
            label_visibility="collapsed",
        )
    elif span_mode == "Mark text":
        edit_model(
            span_color_col.color_picker,
            "Highlighted text color",
            key="global_highlight_text_color",
            disabled=span_off_disabled or not show_labels,
            label_visibility="collapsed",
        )
    _draw_selected_word_rows(form, facts)
    _draw_phrase_rows(facts.trial_words, span_on=span_on)


def _draw_selected_word_rows(form: Form, facts: _RailFacts) -> None:
    """How the words picked by hand are marked."""
    gate = _selection_gate(facts)
    disabled, _ = form.grey(gate is not None or not facts.primary_words, None)
    style_col, color_col = form.row(
        "Selected",
        gated_help("The words you pick in the figure or the data panel.", gate),
        split=(0.75, 0.25),
    )
    edit_model(
        style_col.selectbox,
        "Selected word style",
        options=list(SELECTED_WORD_STYLES),
        key="global_selected_word_style",
        disabled=disabled,
        label_visibility="collapsed",
    )
    edit_model(
        color_col.color_picker,
        "Selected word color",
        key="global_selected_word_color",
        disabled=disabled,
        label_visibility="collapsed",
    )


def _draw_phrase_rows(words: pd.DataFrame | None, *, span_on: bool) -> None:
    """Use the same per-word mask as the plot, scoped to the visible passage."""
    if words is not None and not words.empty:
        column = st.session_state.get("global_highlight_column")
        marked = highlighted_words(words, column, st.session_state.get(HIGHLIGHT_TAGS))
        if span_on and marked is not None:
            rows = marked.to_numpy(dtype=bool).nonzero()[0].tolist()
            st.button(
                "Select highlighted AOIs",
                on_click=select_aois,
                args=(rows,),
                disabled=not rows,
                key="span_select_aois",
            )
        render_phrase(words, select_aois, in_rail=True)


def _replace_uploaded_image(target: ImageTarget | None) -> None:
    """A file and navigation can arrive together. Use the uploader's original target."""
    _uploaded_image_data_uri(
        st.session_state.get("global_stimulus_image_upload"), target
    )


def _draw_stimulus_image_rows(form: Form, facts: _RailFacts, layer: _Layer) -> None:
    """Stimulus image: the Image switch, the upload, and the image's placement."""
    uploaded_img = st.session_state.get("global_stimulus_image_upload")
    target = (
        image_target() if uploaded_img is not None or _menu_drawn(layer.menu) else None
    )
    _uploaded_image_data_uri(uploaded_img, target)
    replacement = uploaded_stimulus()
    upload_uri = replacement[1] if replacement and replacement[0] == target else None
    st.session_state["_stimulus_image_upload_uri"] = upload_uri
    can_show_image = facts.has_stimulus_image or upload_uri is not None
    toggle_slot = st.container()
    if _menu_drawn(layer.menu):
        with toggle_slot:
            # `stimulus_image*` are parameters of all three builders — the
            # comparison figure places one `layout.image` per panel in the split
            # layouts — so the whole image group is live in every mode.
            form.check(
                "Image",
                "The stimulus page behind the scanpath: the dataset's image, "
                "or one you upload."
                + ("" if can_show_image else " Upload one below to switch it on."),
                key="global_show_stimulus_image",
                editor=ModelMenu(),
                disabled=not can_show_image,
            )
    # An uploader cannot restore its selected file after Streamlit
    # unmounts it. Keep a populated uploader mounted until removal.
    if _menu_drawn(layer.menu) or uploaded_img is not None:
        form.sub(
            "File",
            "Upload a screenshot for this reader, trial and screen. It replaces "
            "the dataset's image here and in the export bundle. Use Offset and "
            "Scale to align it. Share links leave the file out.",
        ).file_uploader(
            "Upload a stimulus image",
            type=["png", "jpg", "jpeg", "gif", "webp"],
            key="global_stimulus_image_upload",
            on_change=_replace_uploaded_image,
            args=(target,),
            disabled=facts.chart_axes or not layer.shown,
            max_upload_size=upload_limit_mb(),
            label_visibility="collapsed",
        )
    if _menu_drawn(layer.menu):
        if uploaded_img is not None and upload_uri is None:
            st.caption(
                "The uploaded file belongs to another reading or screen. Choose a file here to replace that upload."
            )
        elif not can_show_image and st.session_state.get("global_show_stimulus_image"):
            st.caption(
                "No readable stimulus image for this screen. Upload a screenshot or check the dataset’s image folder."
            )
    # The placement rows need an image to place: with none loaded they
    # could never come alive, so they wait for one rather than sit greyed.
    # Loaded but switched off, they grey.
    if _menu_drawn(layer.menu) and can_show_image:
        _draw_image_placement_rows(form, facts, stimulus_shown=layer.shown)


def _draw_image_placement_rows(
    form: Form, facts: _RailFacts, *, stimulus_shown: bool
) -> None:
    """The stimulus image's opacity, offset and scale."""
    image_idle = (
        facts.chart_axes
        or not stimulus_shown
        or not st.session_state.get("global_show_stimulus_image")
    )
    opacity_help = "Image opacity."
    numeric_slider(
        form.sub("Opacity", opacity_help),
        "Image opacity",
        key="global_stimulus_image_opacity",
        min_value=0.1,
        max_value=1.0,
        step=0.05,
        number_format="%.2f",
        disabled=image_idle,
        help=opacity_help,
    )
    # Manual alignment. When the data's coordinates don't match the
    # image exactly, nudge it (X/Y px) and scale it to line it up with the
    # word boxes and fixations. Dataset and uploaded images alike.
    offset = form.sub(
        "Offset",
        "Shift the image right (X) and down (Y), in px, to align it with the text.",
    )
    x_cap, x_col, y_cap, y_col = split_row(offset, 0.1, 0.4, 0.1, 0.4)
    row_label(x_cap, "X", muted=True)
    edit_model(
        x_col.number_input,
        "Image X offset (px)",
        min_value=STIMULUS_IMAGE_OFFSET_BOUNDS[0],
        max_value=STIMULUS_IMAGE_OFFSET_BOUNDS[1],
        step=5.0,
        key="global_stimulus_image_offset_x",
        disabled=image_idle,
        label_visibility="collapsed",
    )
    row_label(y_cap, "Y", muted=True)
    edit_model(
        y_col.number_input,
        "Image Y offset (px)",
        min_value=STIMULUS_IMAGE_OFFSET_BOUNDS[0],
        max_value=STIMULUS_IMAGE_OFFSET_BOUNDS[1],
        step=5.0,
        key="global_stimulus_image_offset_y",
        disabled=image_idle,
        label_visibility="collapsed",
    )
    scale_help = "Scale the image so its text matches the word boxes (1 = no scaling)."
    numeric_slider(
        form.sub("Scale", scale_help),
        "Image scale",
        key="global_stimulus_image_scale",
        min_value=0.25,
        max_value=3.0,
        step=0.05,
        number_format="%.2f",
        disabled=image_idle,
        help=scale_help,
    )


class _HeatmapPicks(NamedTuple):
    """What the Heatmap menu's detail sections read off its first rows."""

    #: The fixations have no durations, so the heatmap counts them.
    untimed: bool
    metric: str | None
    style: str | None
    #: A's fixations have screen positions, which Smoothed needs.
    has_positions: bool


def _draw_heatmap_menu(facts: _RailFacts, layer: _Layer, gate: _HeatmapGate) -> None:
    """The Heatmap menu: measure, colours, style and opacity, then smoothing,
    scale and range, and the color bar."""
    # Compare shares a numeric range. Overlay splits each box into A/B halves,
    # while side-by-side and stacked layouts tint each reading's full boxes.
    with (
        layer.menu,
        _layer_off(
            f"{ICONS['heatmap']} Heatmap",
            off=facts.chart_axes or gate.disabled or not layer.shown or gate.nothing,
            reason=_SCREEN_HELP
            if facts.chart_axes
            else gate.nothing_note
            if gate.nothing
            else gate.reason or None,
        ),
        popover_rows("heatmap") as form,
    ):
        primary = st.container()
        heat_scale = detail_section(
            "Smoothing and scale", key="plot_detail_heat_scale", track=True
        )
        heat_bar = detail_section("Color bar", key="plot_detail_heat_bar", track=True)
        if _menu_drawn(layer.menu):
            with primary:
                picks = _draw_heatmap_measure_rows(form, facts, gate)
            if _details_drawn(layer.menu, heat_scale):
                with heat_scale:
                    _draw_heatmap_scale_rows(form, facts, gate, picks)
                    _draw_heatmap_range_rows(
                        form, facts, gate, picks, shown=layer.shown
                    )
            if _details_drawn(layer.menu, heat_bar):
                with heat_bar:
                    _render_colorbar_rows(
                        "heatmap", disabled=gate.disabled, reason=gate.reason
                    )


def _draw_heatmap_measure_rows(
    form: Form, facts: _RailFacts, gate: _HeatmapGate
) -> _HeatmapPicks:
    """The Heatmap menu's first rows: Measure, Colors, Draw as and Opacity."""
    # Fixations without durations have no dwell to add: the
    # figure counts them, and the menu says so instead of offering
    # a choice it would ignore.
    untimed = facts.has_fixations and not _compared_have_durations(
        facts.fix_range_fixations
        if facts.fix_range_fixations is not None
        else facts.trial_fixations,
        facts.compare_meta if facts.mode.compares else None,
    )
    metric_text = gated_help(
        "These fixations have no durations, so the heatmap counts them."
        if untimed
        else "Dwell time adds fixation durations. Fixation count gives each fixation equal weight.",
        gate.reason,
    )
    metric_disabled_h, metric_help = form.grey(gate.disabled, metric_text)
    (metric_col,) = form.row("Measure", metric_text)
    metric_labels = rail_column_names().option_labels(
        ["duration_ms", "counts"], {"counts": "Fixation count"}, roles=True
    )
    heatmap_metric = edit_model(
        metric_col.selectbox,
        "Metric",
        options=["duration_ms", "counts"],
        format_func=metric_labels.__getitem__,
        key="global_heatmap_metric",
        # A pinned range is in the old metric's units: back to auto.
        on_change=partial(forget_color_range, "global_heatmap_color_range"),
        disabled=metric_disabled_h or untimed,
        help=metric_help,
        label_visibility="collapsed",
    )
    if not facts.mode.compares:
        scale_text = gated_help("Color scale for the heatmap.", gate.reason)
        _, scale_help = form.grey(gate.disabled, scale_text)
        _colorscale_picker(
            form.row("Colors", scale_text)[0],
            "Colors",
            "global_heatmap_colorscale",
            disabled=metric_disabled_h,
            help_text=scale_help,
        )

    if facts.mode.compares:
        # The per-scanpath groups, after the rows both share.
        for idx, _ in shown_compare_scanpaths():
            _compare_heatmap_colorscale_row(
                idx, disabled=gate.disabled, reason=gate.reason
            )
    # A selectbox rather than a radio: long options do not fit one line
    # beside a title, and a wrapped radio reads as two settings.
    has_positions = charts.drawable_fixations(("x", "y"), facts.primary_fix)
    style_text = gated_help(
        "Word boxes: color each word box by its fixations. Smoothed: "
        "each fixation spread out with a Gaussian (see Blur). Compare always "
        "uses word boxes.",
        "Comparison heatmaps use split word boxes."
        if facts.mode.compares
        else gate.reason,
    )
    style_disabled, style_help = form.grey(
        gate.disabled or facts.mode.compares or not has_positions, style_text
    )
    heat_style = edit_model(
        form.row("Draw as", style_text)[0].selectbox,
        "Style",
        options=choice("heatmap_style").values,
        key=(
            "_effective_word_box_heatmap"
            if (facts.mode.compares or not has_positions)
            and st.session_state.get("global_heatmap_style") == "Smoothed"
            else "global_heatmap_style"
        ),
        disabled=style_disabled,
        help=style_help,
        label_visibility="collapsed",
    )
    _draw_heatmap_opacity_row(form, facts, gate)
    return _HeatmapPicks(untimed, heatmap_metric, heat_style, has_positions)


def _draw_heatmap_opacity_row(
    form: Form, facts: _RailFacts, gate: _HeatmapGate
) -> None:
    """The heatmap's one opacity; Auto keeps each style's own."""
    opacity_help = gated_help(
        "Heatmap opacity. Auto: 0.5 for Word boxes (0.35 for a trial with "
        "no word boxes) and 0.45 for Smoothed. Untick to set one value "
        "for both styles."
        + (" Shared by both scanpaths." if facts.mode.compares else ""),
        gate.reason,
    )
    auto_col, opacity_col = split_row(form.row("Opacity", opacity_help)[0], 0.4, 0.6)
    auto_opacity = edit_model(
        auto_col.checkbox,
        "Auto",
        key="global_heatmap_opacity_auto",
        disabled=form.grey(gate.disabled, None)[0],
        help=opacity_help,
    )
    edit_model(
        opacity_col.number_input,
        "Heatmap opacity",
        min_value=HEATMAP_OPACITY_BOUNDS[0],
        max_value=HEATMAP_OPACITY_BOUNDS[1],
        step=0.05,
        format="%.2f",
        key="global_heatmap_opacity",
        disabled=form.grey(gate.disabled or auto_opacity, None)[0],
        label_visibility="collapsed",
    )


def _drawn_samples(facts: _RailFacts) -> pd.DataFrame | None:
    """The raw gaze the static figure draws, while its layer is on."""
    return facts.trial_samples if st.session_state.get("global_show_raw_gaze") else None


def _draw_heatmap_scale_rows(
    form: Form, facts: _RailFacts, gate: _HeatmapGate, picks: _HeatmapPicks
) -> None:
    """Smoothing and scale: the blur, and linear or log scaling."""
    _render_heatmap_blur_row(
        facts.primary_fix,
        facts.trial_words,
        _drawn_samples(facts),
        disabled=gate.disabled
        or facts.mode.compares
        or not picks.has_positions
        or picks.style != "Smoothed",
        reason="Comparison heatmaps use split word boxes."
        if facts.mode.compares
        else gate.reason,
    )
    norm_text = gated_help(
        "Linear: color follows the value. Log: color follows its logarithm, so a "
        "few high values don't wash out the rest.",
        gate.reason,
    )
    norm_disabled, norm_help = form.grey(gate.disabled, norm_text)
    # `required`, so it can never be deselected: an empty segmented
    # control would read "nothing" while the figure draws Linear (the
    # collector's fallback).
    edit_model(
        form.sub("Scale", norm_text).segmented_control,
        "Scaling",
        options=choice("heatmap_norm").values,
        required=True,
        key="global_heatmap_norm",
        disabled=norm_disabled,
        help=norm_help,
        label_visibility="collapsed",
    )


def _draw_heatmap_range_rows(
    form: Form,
    facts: _RailFacts,
    gate: _HeatmapGate,
    picks: _HeatmapPicks,
    *,
    shown: bool,
) -> None:
    """The heatmap's colour range, bounded by what a word box maps, or by the
    Smoothed heatmap's peak. ``shown``: the Heatmap layer is on."""
    # A word box maps its summed dwell, which refixations take past the longest
    # single fixation, and neighbouring fixations add up in a Smoothed heatmap.
    # Both are worked out only while the heatmap is shown; switched off, the
    # greyed range is drawn from the single-fixation span instead.
    counts = picks.metric == "counts" or picks.untimed
    smoothed = (
        picks.style == "Smoothed" and picks.has_positions and not facts.mode.compares
    )
    if not shown:
        heat_bounds = _cheap_heatmap_bounds(facts.trial_fixations, counts=counts)
    elif smoothed:
        # Its own trial's, as the figure draws it: the pool's readings would
        # add up to one heatmap.
        heat_bounds = _smoothed_bounds_for_rail(
            facts.primary_fix, facts.trial_words, _drawn_samples(facts), counts=counts
        )
    else:
        heat_bounds = _heatmap_bounds_for_rail(
            facts.trial_fixations, facts.words, counts=counts
        )
    if heat_bounds is not None:
        # The scale starts at 0 (an empty word), as the figure's auto does.
        hmin = 0.0
        hmax = float(math.ceil(heat_bounds[1]))
        hmax_eff = hmax if hmax > hmin else hmin + 1.0
        measure = "Fixations per word" if counts else "Word dwell time (ms)"
        if smoothed:
            measure = (
                "Smoothed fixation count" if counts else "Smoothed dwell time (ms)"
            )
        range_text = (
            f"{measure} at the two ends of the color scale. Auto runs from 0 to "
            "the trial's highest value. You can type values beyond the slider's "
            "range."
        )
        # A smoothed count is a sum of parts of fixations, often a small one.
        parts = smoothed and counts
        # Auto (per trial, like the API) until a range is chosen.
        _render_color_range(
            form.sub("Range", range_text),
            "Color range",
            "global_heatmap_color_range",
            hmin,
            hmax_eff,
            disabled=gate.disabled,
            reason=gate.reason,
            help=range_text,
            slider_format="%.1f" if parts else "%d" if counts else "%d ms",
            number_format="%.1f" if parts else "%d",
            step=0.1 if parts else 1.0,
        )

    elif (
        shown
        and not counts
        and facts.trial_fixations is not None
        and not facts.trial_fixations.empty
    ):
        st.caption(
            "The heatmap needs at least one positive dwell time to set the "
            "range. Check the fixation durations for this reading."
        )


def _draw_raw_gaze_menu(facts: _RailFacts, layer: _Layer, gate: _RawGazeGate) -> None:
    """The Raw gaze menu: dot size, opacity and legend, then the samples'
    colours."""
    with (
        layer.menu,
        _layer_off(
            f"{ICONS['raw_gaze']} Raw gaze",
            off=not layer.shown or gate.axis_off,
            reason=_RAW_AXIS_HELP if gate.axis_off else None,
        ),
        popover_rows("rawgaze") as form,
    ):
        primary = st.container()
        sample_color = gaze_bar = None
        if not facts.mode.compares:
            sample_color = detail_section("Sample color", key="plot_detail_raw_color")
            gaze_bar = detail_section(
                "Color bar", key="plot_detail_raw_bar", track=True
            )
        if _menu_drawn(layer.menu):
            with primary:
                size_help = "Diameter of each raw-gaze sample dot, in px."
                numeric_slider(
                    form.row("Dot size", size_help)[0],
                    "Marker size",
                    key="global_raw_gaze_marker_size",
                    min_value=1.0,
                    max_value=12.0,
                    step=0.5,
                    disabled=gate.disabled,
                    help=size_help,
                )
                opacity_help = "Sample opacity; lower it to see dense clusters."
                numeric_slider(
                    form.row("Opacity", opacity_help)[0],
                    "Opacity",
                    key="global_raw_gaze_opacity",
                    min_value=0.1,
                    max_value=1.0,
                    step=0.05,
                    number_format="%.2f",
                    disabled=gate.disabled,
                    help=opacity_help,
                )
                legend_off, legend_reason = _mode_gate(facts.mode, in_compare=False)
                form.check(
                    "Legend",
                    gated_help(
                        "Name the samples in the plot's legend. Compare names "
                        "each reading's samples with its Legend switch.",
                        legend_reason,
                    ),
                    key="global_show_raw_gaze_legend",
                    editor=ModelMenu(),
                    disabled=gate.disabled or legend_off,
                )

                _draw_raw_gaze_color_rows(form, facts, gate, sample_color)
            if gaze_bar is not None and _details_drawn(layer.menu, gaze_bar):
                with gaze_bar:
                    _draw_raw_gaze_bar_rows(facts, gate)


def _raw_gaze_on_scale(facts: _RailFacts) -> bool:
    """Whether the samples run along a colour scale: *By time*, on samples with
    a clock or an order to run along."""
    if st.session_state.get("global_raw_gaze_color_mode") == "One color":
        return False
    return facts.trial_samples is None or not {
        "timestamp_ms",
        "sample_index",
    }.isdisjoint(facts.trial_samples)


def _draw_raw_gaze_bar_rows(facts: _RailFacts, gate: _RawGazeGate) -> None:
    """The samples' colour bar, greyed where it would show no scale, or one
    that an axis shows already."""
    fields = ("x", "y") if facts.mode.animates else facts.fields
    if gate.disabled:
        reason = gate.reason
    elif not _raw_gaze_on_scale(facts):
        reason = "Samples in one color have no color scale. Set Color to By time."
    elif charts.ordered_axis(fields):
        reason = "An axis of the plot already shows the samples' time or order."
    else:
        reason = ""
    _render_colorbar_rows("raw_gaze", disabled=bool(reason), reason=reason or None)


def _draw_raw_gaze_color_rows(
    form: Form,
    facts: _RailFacts,
    gate: _RawGazeGate,
    sample_color: ExpanderContainer | None,
) -> None:
    """Each reading's sample colour in Compare, or the Sample color section."""
    if sample_color is None:
        for idx, _ in shown_compare_scanpaths():
            # C's and D's samples load below the rail, so their
            # rows are gated on the layer alone.
            _compare_raw_gaze_color_row(
                idx,
                disabled=gate.disabled
                or (
                    idx < 2
                    and not charts.drawable_raw_samples(
                        ("x", "y") if facts.mode.animates else facts.fields,
                        (facts.trial_samples, facts.b_samples)[idx],
                        (facts.primary_fix, facts.b_fix)[idx],
                        (facts.reading_words, facts.b_words)[idx],
                    )
                ),
            )
    else:
        with sample_color:
            mode_text = gated_help(
                "By time: samples run along a color scale by recorded time, or by "
                "sample order when they have no timestamps. One color: every "
                "sample alike.",
                gate.reason,
            )
            mode_disabled, mode_help = form.grey(gate.disabled, mode_text)
            mode_col, swatch_col = split_row(form.sub("Color", mode_text), 0.6, 0.4)
            edit_model(
                mode_col.selectbox,
                "Raw gaze color",
                options=RAW_GAZE_COLOR_MODES,
                key="global_raw_gaze_color_mode",
                disabled=mode_disabled,
                help=mode_help,
                label_visibility="collapsed",
            )
            # Samples with neither a clock nor an order have no scale to run
            # along, so they are drawn in this color in either mode.
            on_scale = _raw_gaze_on_scale(facts)
            color_disabled, color_help = form.grey(
                gate.disabled,
                gated_help(
                    "The color of every sample in One color, and of samples with "
                    "neither timestamps nor a sample order.",
                    gate.reason,
                ),
            )
            edit_model(
                swatch_col.color_picker,
                "Color",
                key="global_raw_gaze_color",
                disabled=color_disabled or on_scale,
                help=color_help,
                label_visibility="collapsed",
            )


def _draw_word_boxes_menu(facts: _RailFacts, layer: _Layer) -> None:
    """The Word boxes menu: the boxes' outline and fill, each reading's in a
    static comparison."""
    # A static comparison outlines and fills each reading's boxes in its own colours.
    with (
        layer.menu,
        _layer_off(
            f"{ICONS['word_boxes']} Word boxes",
            off=facts.chart_axes or not layer.shown or not facts.has_words,
            reason=_SCREEN_HELP
            if facts.chart_axes
            else None
            if facts.has_words
            else f"{ICONS['warning']} This {facts.where} has no word boxes to draw.",
        ),
        popover_rows("boxes") as form,
    ):
        if _menu_drawn(layer.menu):
            color_heading, opacity_heading = form.sub(None).columns(
                _COLOR_OPACITY_W, gap=LABEL_GAP
            )
            row_label(color_heading, "Color", muted=True)
            row_label(opacity_heading, "Opacity", muted=True)
            fill_text = (
                "Keep the opacity low so the text, fixations and image under the "
                f"boxes stay visible; 0 draws outlines only. {_FILL_PICK_NOTE}"
            )
            if facts.mode.compares and not facts.mode.animates:
                _render_compare_box_groups(
                    "Defaults to the figure's fill color. " + fill_text
                )
            else:
                line_text = "Color of each word box's outline."
                line_disabled, line_help = form.grey(False, line_text)
                color_col, opacity_col = split_row(
                    form.row("Outline", line_text)[0], *_COLOR_OPACITY_W
                )
                edit_model(
                    color_col.color_picker,
                    "Line color",
                    key="global_word_box_color",
                    disabled=line_disabled,
                    help=line_help,
                    label_visibility="collapsed",
                )
                _box_opacity(
                    opacity_col,
                    key="global_word_box_line_opacity",
                    label="Line opacity",
                    help=_LINE_OPACITY_HELP,
                )
                fill_tip = (
                    "Fill color of each box, at the opacity beside it. " + fill_text
                )
                fill_disabled, fill_help = form.grey(False, fill_tip)
                color_col, opacity_col = split_row(
                    form.row("Fill", fill_tip)[0], *_COLOR_OPACITY_W
                )
                edit_model(
                    color_col.color_picker,
                    "Fill color",
                    key="global_word_box_fill_color",
                    on_change=_show_picked_fill,
                    disabled=fill_disabled,
                    help=fill_help,
                    label_visibility="collapsed",
                )
                _box_opacity(
                    opacity_col,
                    key="global_word_box_fill_opacity",
                    label="Fill opacity",
                    help=_FILL_OPACITY_HELP,
                )


def _draw_screen_menu(
    menu: PopoverContainer, facts: _RailFacts, chart_reason: str
) -> DeltaGenerator:
    """Screen & framing: crop, border and background, and their details.
    Returns where the canvas panel puts its screen rows."""
    with menu, popover_rows("screen"):
        if facts.chart_axes:
            st.caption(
                "To crop the screen, set an axis range or draw a border, choose "
                "**Screen X and Y** under **Axes**."
            )
        # The box reads "crop", the wire key "fit to monitor" — its inverse. The
        # box is a shadow re-seeded from the key every run, so links, configs and
        # presets that set the key move it, and only a click writes the key.
        crop_key = "_rail_crop_to_data"
        st.session_state[crop_key] = not st.session_state.get(
            "global_fit_to_monitor", True
        )

        def _apply_crop() -> None:
            if shadow_key_missing(crop_key):
                return
            st.session_state["global_fit_to_monitor"] = not st.session_state[crop_key]

        cropping = st.checkbox(
            "Crop to data",
            key=crop_key,
            on_change=_apply_crop,
            disabled=facts.chart_axes,
            help=gated_help(
                "Zoom in on the fixations and word boxes. Turn this off to show the whole screen.",
                chart_reason,
            ),
        )
        _draw_axis_limit_rows(facts, chart_reason)
        frame_shown = edit_model(
            st.checkbox,
            "Show plot border",
            key="global_show_plot_frame",
            disabled=facts.chart_axes,
            help=gated_help("Draw a thin border around the plot area.", chart_reason),
        )
        render_plot_background(st)
        framing_style = detail_section(
            "Margins and border color", key="plot_detail_frame_style"
        )
        automatic_margin = edit_model(
            framing_style.checkbox,
            "Set crop margin automatically",
            key="global_crop_margin_auto",
            disabled=facts.chart_axes or not cropping,
            help=gated_help(
                "Leave 5% of the reading’s extent around it, with a minimum of 20 pixels.",
                chart_reason,
            ),
        )
        edit_model(
            framing_style.number_input,
            "Crop margin (px)",
            min_value=CROP_MARGIN_BOUNDS[0],
            max_value=CROP_MARGIN_BOUNDS[1],
            step=10.0,
            key="global_crop_margin",
            disabled=facts.chart_axes or not cropping or automatic_margin,
        )
        edit_model(
            framing_style.color_picker,
            "Border color",
            key="global_plot_frame_color",
            disabled=facts.chart_axes or not frame_shown,
        )
        screen_rows = st.container(key="rail_rows_fig_screen_canvas")
    return screen_rows


def _draw_axis_limit_rows(facts: _RailFacts, chart_reason: str) -> None:
    """*Axis range*: each screen axis's own limits, or Auto (the full
    screen or the crop to the data). The title has a line of its own, so each
    axis's row has the popover's width for its range and its two ends."""
    form = current_form()
    ss = st.session_state
    auto_text = (
        "Auto (default): the axis follows Crop to data, showing the whole "
        "screen or the data with its margin. Off: the axis shows exactly this "
        "range, in screen pixels, on every trial. Dragging the range or typing "
        "an end turns Auto off."
    )
    form.heading(
        "Axis range (px)",
        gated_help(
            "Set the part of the screen each axis shows yourself, instead of "
            "following Crop to data.",
            chart_reason if facts.chart_axes else None,
        ),
    )
    for axis, extent, help_text in (
        (
            "x",
            ss.get("global_canvas_width"),
            "The part of the screen to show, left to right, in pixels.",
        ),
        (
            "y",
            ss.get("global_canvas_height"),
            "The part of the screen to show, top to bottom, in pixels.",
        ),
    ):
        # The slider spans the screen; the boxes take any end, past it too.
        size = (
            float(extent)
            if isinstance(extent, (int, float))
            and not isinstance(extent, bool)
            and extent > 0
            else 1000.0
        )
        caption, field = split_row(st.container(), 0.6, 9.4)
        row_label(caption, axis.upper(), form.grey(False, help_text)[1], muted=True)
        _render_color_range(
            field,
            f"{axis.upper()} axis range",
            f"global_{axis}_range",
            0.0,
            size,
            disabled=facts.chart_axes,
            reason=chart_reason,
            help=help_text,
            auto_text=auto_text,
            distinct_ends=True,
        )


def _axis_presets(
    facts: _RailFacts,
) -> tuple[dict[str, tuple[str, str]], dict[str, tuple[str, str]], bool]:
    """The Axis layout shortcuts, those that chart the raw samples, and whether
    the samples carry recorded times."""
    presets = charts.AXIS_LAYOUTS.copy()
    # A tracker can timestamp its samples even when it recorded no
    # fixation onsets. Only the fixation clock supplies elapsed seconds.
    samples = facts.trial_samples if facts.trial_samples is not None else facts.raw_gaze
    has_sample_time = charts.drawable_raw_samples(
        ("timestamp_ms", "timestamp_ms"), samples
    )
    clock = "timestamp_ms" if has_sample_time else "sample_index"
    sample_presets = {}
    if samples is not None and not samples.empty and clock in samples:
        along = "over recorded time" if has_sample_time else "by sample number"
        for field, label in (
            ("x", "Horizontal gaze position"),
            ("y", "Vertical gaze position"),
            ("pupil_area", "Pupil area"),
            ("pupil_diameter", "Pupil diameter"),
            (charts.WORD_NUMBER, "Word number"),
        ):
            if (
                charts.placeable_on_words(samples, facts.reading_words)
                if field == charts.WORD_NUMBER
                else field in samples
            ):
                sample_presets[f"{label} {along}"] = (clock, field)
    presets.update(sample_presets)
    return presets, sample_presets, has_sample_time


def _reading_fields(facts: _RailFacts, *, has_sample_time: bool) -> set[str]:
    """The fields the axes can chart for every reading drawn."""
    reading_fields = {
        field
        for field in facts.numeric_fields
        if field not in charts.CLOCK_FIELDS
        or facts.has_time
        or (field == "timestamp_ms" and has_sample_time)
    }
    if facts.mode.compares and facts.b_fix is not None:
        reading_fields.intersection_update(
            numeric_field_options(facts.b_fix, facts.b_samples, facts.b_words)
        )
        if facts.secondary.get("dataset"):
            reading_fields.intersection_update(charts.COMPARISON_FIELDS)
            if any(field not in reading_fields for field in facts.fields):
                st.caption(
                    "These saved axes use dataset-specific fields. Check their units or choose a shared preset."
                )
    return reading_fields


def _draw_axes_tab(axes: DeltaGenerator, facts: _RailFacts, *, raw_shown: bool) -> None:
    """The Axes tab: the Axis layout shortcut, each axis's field, and reversing
    an axis. ``raw_shown``: the Raw gaze layer is on."""
    with axes:
        axis_disabled, axis_help = current_form().grey(
            facts.mode.animates,
            "A replay uses screen coordinates. Choose a static view to edit the axes."
            if facts.mode.animates
            else "Choose screen X and Y for the stimulus view, or select two numeric fields.",
        )
        presets, sample_presets, has_sample_time = _axis_presets(facts)
        reading_fields = _reading_fields(facts, has_sample_time=has_sample_time)
        available = {
            name: pair
            for name, pair in presets.items()
            if all(field in reading_fields for field in pair)
        }
        current = next(
            (
                name
                for name, pair in available.items()
                if pair == facts.fields and (name not in sample_presets or raw_shown)
            ),
            None,
        )
        picker_key = "_plot_axis_preset"

        def apply_axis_preset() -> None:
            choice = st.session_state[picker_key]
            if choice in available:
                (
                    st.session_state["global_x_field"],
                    st.session_state["global_y_field"],
                ) = available[choice]
                if choice in sample_presets:
                    st.session_state["global_show_raw_gaze"] = True

        # The field pair is the saved setting. Reflect manual edits, links and
        # Undo in the shortcut picker on the same run.
        st.session_state[picker_key] = current
        if axis_disabled:
            st.caption(axis_help)
        st.selectbox(
            "Axis layout",
            list(available),
            key=picker_key,
            placeholder="Custom axes",
            on_change=apply_axis_preset,
            disabled=axis_disabled,
            help=axis_help,
        )
        _draw_axis_field_rows(
            facts,
            reading_fields,
            axis_gate=(axis_disabled, axis_help),
            preset=current,
        )
        if note := _placed_on_words_note(facts, raw_shown=raw_shown):
            st.caption(note)
    _draw_axis_text_popover(
        _plot_menu(
            axes, "Titles and ticks", icon=ICONS["labels"], slug="axis_text", lazy=True
        ),
        facts,
    )


def _placed_on_words_note(facts: _RailFacts, *, raw_shown: bool) -> str:
    """What a word-number axis puts on words by position rather than by the
    data's own answer; ``""`` when that is nothing."""
    if not facts.chart_axes or charts.WORD_NUMBER not in facts.fields:
        return ""
    fixations = st.session_state.get("global_show_fixations", True) and any(
        drawn and rows is not None and charts.fixations_need_words(rows, words)
        for drawn, rows, words in (
            (facts.primary_markers, facts.primary_fix, facts.reading_words),
            (facts.secondary_markers, facts.b_fix, facts.b_words),
        )
    )
    samples = raw_shown and any(
        charts.raw_axes_available(facts.fields, rows, words)
        for rows, words in (
            (facts.trial_samples, facts.reading_words),
            (facts.b_samples, facts.b_words),
        )
    )
    placed = [
        name
        for name, shown in (
            ("fixation without a Word ID", fixations),
            ("gaze sample", samples),
        )
        if shown
    ]
    if not placed:
        return ""
    return (
        f"Each {' and each '.join(placed)} is on the word whose box it falls in. "
        "Those outside every word box are not drawn."
    )


def _draw_axis_field_rows(
    facts: _RailFacts,
    reading_fields: set[str],
    *,
    axis_gate: tuple[bool, str | None],
    preset: str | None,
) -> None:
    """Choose axis fields, Reverse each axis, and what the axes chart.
    ``axis_gate``: whether the axes are greyed and why; ``preset``: the Axis
    layout shortcut the fields match, if any."""
    axis_disabled, axis_help = axis_gate
    axis_labels = rail_column_names().option_labels(facts.numeric_fields, roles=True)
    axis_labels[charts.ELAPSED] = charts.ELAPSED_LABEL
    custom_fields = detail_section("Choose axis fields", key="plot_detail_axis_fields")
    for axis, direction in (("x", "Horizontal"), ("y", "Vertical")):
        field_key = f"global_{axis}_field"
        axis_options = [
            field
            for field in facts.numeric_fields
            if field in reading_fields or field == st.session_state[field_key]
        ]
        edit_model(
            custom_fields.selectbox,
            f"{direction} axis ({axis.upper()})",
            options=axis_options,
            format_func=axis_labels.__getitem__,
            key=field_key,
            vocabulary=tuple((field, axis_labels[field]) for field in axis_options),
            disabled=axis_disabled,
            help=axis_help
            if axis_disabled
            else "Elapsed time counts seconds since the first recorded fixation onset of the entire trial, including earlier screens.",
        )
    reverse_reason = (
        axis_help
        if axis_disabled
        else "The screen view keeps the stimulus as it was shown. Choose a chart under **Axis layout** to reverse an axis."
    )
    for axis, direction, usual in (
        ("x", "horizontal", "Run the axis right to left."),
        (
            "y",
            "vertical",
            "Flip the axis: what runs bottom to top runs top to bottom, and the other way round.",
        ),
    ):
        edit_model(
            st.checkbox,
            f"Reverse {direction} axis",
            key=f"global_reverse_{axis}_axis",
            disabled=axis_disabled or not facts.chart_axes,
            help=gated_help(
                usual,
                "" if facts.chart_axes and not axis_disabled else reverse_reason,
            ),
        )
    if facts.chart_axes and preset is None:
        st.caption(
            f"{md_literal(axis_labels[facts.fields[1]])} by {md_literal(axis_labels[facts.fields[0]])}"
        )
    if facts.chart_axes and facts.fields == ("order_in_trial", "order_in_trial"):
        st.caption(
            "Both axes show fixation order. Choose Duration or Word ID on one axis to see how it changes over the reading."
        )


def _chart_extent(facts: _RailFacts, field: str) -> tuple[float, float]:
    """The span of ``field`` over the reading's fixations, or its samples for
    a sample field, for a chart axis's range slider; ``(0, 1)`` when nothing
    has it."""
    on_fixations = not facts.trial_fixations.empty and (
        field == charts.ELAPSED or field in facts.trial_fixations
    )
    fixations, samples = charts.comparison_coordinates(
        facts.trial_fixations,
        None if on_fixations else facts.trial_samples,
        (field, field),
        facts.reading_words,
    )
    frame = fixations if on_fixations else samples
    if frame is None or field not in frame:
        return (0.0, 1.0)
    values = pd.to_numeric(frame[field], errors="coerce").to_numpy(dtype=float)
    values = values[np.isfinite(values)]
    if not len(values):
        return (0.0, 1.0)
    lo, hi = float(math.floor(values.min())), float(math.ceil(values.max()))
    return (lo, hi if hi > lo else lo + 1.0)


def _draw_axis_text_popover(menu: PopoverContainer, facts: _RailFacts) -> None:
    """The *Titles and ticks* menu: each chart axis's title, where the
    vertical one goes, its tick step and suffix, and its range. Greyed for
    the screen view and the replay, which have no chart axes."""
    if not _menu_drawn(menu):
        return
    disabled = facts.mode.animates or not facts.chart_axes
    reason = (
        "A replay uses screen coordinates. Choose a static view to edit the axes."
        if facts.mode.animates
        else "The screen view has no axis titles or ticks. Choose a chart under "
        "**Axis layout** to set them."
    )
    axis_labels = rail_column_names().option_labels(facts.numeric_fields, roles=True)
    axis_labels[charts.ELAPSED] = charts.ELAPSED_LABEL
    form = current_form()
    ss = st.session_state
    with menu, popover_rows("axis_text"):
        editor = ModelMenu("plot_menu_axis_text")
        editor.draw(
            st.color_picker,
            "Axis and legend text color",
            key="global_font_color",
            help="The figure's own text: a chart's axis titles and tick labels, "
            "legends and color bars. The reading text and the coordinate "
            "grid keep their own colors.",
        )
        if disabled:
            st.caption(reason)
        for axis, direction, field in (
            ("x", "Horizontal", facts.fields[0]),
            ("y", "Vertical", facts.fields[1]),
        ):
            form.heading(f"{direction} axis")
            shown = editor.draw(
                st.checkbox,
                f"Show {direction.lower()} axis title",
                key=f"global_show_{axis}_axis_title",
                disabled=disabled,
            )
            editor.draw(
                st.text_input,
                f"{direction} axis title",
                key=f"global_{axis}_axis_title",
                placeholder=axis_labels.get(field, field),
                disabled=disabled or not shown,
                help="Blank: the field's name.",
            )
            if axis == "y":
                editor.draw(
                    st.selectbox,
                    "Vertical title position",
                    options=list(Y_TITLE_POSITIONS),
                    format_func={
                        "side": "Beside the axis",
                        "above": "Above the plot",
                    }.get,
                    key="global_y_axis_title_position",
                    disabled=disabled or not shown,
                    help="Above the plot: one line, left-aligned over the tick "
                    "labels, for a title longer than a short chart is tall.",
                )
            step_col, suffix_col = split_row(st.container(), 0.5, 0.5)
            editor.draw(
                step_col.number_input,
                "Tick step",
                min_value=TICK_STEP_BOUNDS[0],
                max_value=TICK_STEP_BOUNDS[1],
                format="%g",
                placeholder="Auto",
                key=f"global_{axis}_tick_step",
                disabled=disabled,
                help="The distance between two ticks, in the axis's units. "
                "Blank: chosen for you.",
            )
            editor.draw(
                suffix_col.text_input,
                "Tick suffix",
                key=f"global_{axis}_tick_suffix",
                placeholder="e.g. ' s'",
                disabled=disabled,
                help="Text after each tick label, such as a unit.",
            )
            lo, hi = _chart_extent(facts, field) if not disabled else (0.0, 1.0)
            pair = rail_settings.explicit_pair(ss.get(f"global_chart_{axis}_range"))
            whole = hi - lo > 10 and (
                pair is None or all(float(end).is_integer() for end in pair)
            )
            caption, row = split_row(st.container(), 1.2, 8.8)
            row_label(caption, "Range", muted=True)
            _render_color_range(
                row,
                f"{direction} axis range",
                f"global_chart_{axis}_range",
                lo,
                hi,
                disabled=disabled,
                reason=reason,
                help="The part of the axis to show, in its units.",
                auto_text="Auto (default): the axis fits what is drawn on each "
                "trial. Off: it shows exactly this range on every trial. "
                "Dragging the range or typing an end turns Auto off.",
                distinct_ends=True,
                step=1.0 if whole else 0.01,
                slider_format="%d" if whole else "%.2f",
                number_format="%d" if whole else "%.2f",
            )


def _rail_facts(
    *,
    mode: Mode,
    trial_fixations: pd.DataFrame,
    fix_range_fixations: pd.DataFrame | None,
    words: pd.DataFrame | None,
    trial_words: pd.DataFrame | None = None,
    trial_samples: pd.DataFrame | None,
    raw_gaze: pd.DataFrame | None,
    compare_meta: dict[str, Any] | None,
    secondary: dict[str, Any],
    has_fixations: bool,
    has_raw_gaze: bool,
    has_stimulus_image: bool,
    has_words: bool,
    has_time: bool,
    timed_gaze_available: bool | None,
    on_screen: bool,
    color_fields: list[str],
    numeric_fields: list[str],
    highlight_options: list[str],
) -> _RailFacts:
    """What the rail's sections read about the reading on screen and the figure
    drawn for it. A replay with every layer off turns 👁️ Fixations back on."""
    fields = (
        st.session_state.get("global_x_field", "x"),
        st.session_state.get("global_y_field", "y"),
    )
    chart_axes = not mode.animates and fields != ("x", "y")
    primary_fix = (
        fix_range_fixations if fix_range_fixations is not None else trial_fixations
    )
    b_fix = secondary.get("fixations")
    b_words = secondary.get("words")
    b_samples = secondary.get("raw_gaze")
    primary_words = has_words
    b_has_words = charts.has_word_boxes(b_words)
    primary_markers = has_fixations and (
        (not chart_axes and mode.animates)
        or charts.drawable_fixations(
            fields, primary_fix, trial_words if trial_words is not None else words
        )
    )
    secondary_markers = (
        b_fix is not None
        and not b_fix.empty
        and (not chart_axes or charts.drawable_fixations(fields, b_fix, b_words))
    )
    has_fixations = has_fixations or (b_fix is not None and not b_fix.empty)
    # A trial with no fixations (raw gaze only, or words only) has nothing for
    # the fixation-built controls to act on — Fixations, Saccades, Filters &
    # highlights and its index window — and the samples are never turned into
    # fixations, so they grey with that reason, keeping their values for the
    # next trial that has fixations.
    where = "screen" if on_screen else "trial"
    no_fixations_note = (
        ""
        if has_fixations
        else f"{ICONS['warning']} This {where} has no fixations."
        + (
            f" Its gaze samples are under {ICONS['raw_gaze']} **Raw gaze**."
            if has_raw_gaze
            else ""
        )
    )
    from ..figures.replay_frames import timed_samples

    ss = st.session_state
    if mode.animates and timed_gaze_available is None:
        timed_gaze_available = any(
            timed_samples(frame) is not None for frame in (trial_samples, b_samples)
        )
    timed_gaze = mode.animates and timed_gaze_available
    gaze_on = timed_gaze and ss.get("global_show_raw_gaze")
    if mode.animates and not (
        ss.get("global_show_fixations", True)
        or ss.get("global_show_saccades", True)
        or gaze_on
        or (
            has_fixations
            and (
                ((primary_words or b_has_words) and _word_replay_on()) or spotlight_on()
            )
        )
    ):
        ss["global_show_fixations"] = True
        ss[AUTO_REPLAY_FIXATIONS] = True
    return _RailFacts(
        mode=mode,
        fields=fields,
        chart_axes=chart_axes,
        trial_fixations=trial_fixations,
        fix_range_fixations=fix_range_fixations,
        words=words,
        trial_words=trial_words,
        trial_samples=trial_samples,
        raw_gaze=raw_gaze,
        compare_meta=compare_meta,
        secondary=secondary,
        b_fix=b_fix,
        b_samples=b_samples,
        b_words=b_words,
        has_fixations=has_fixations,
        has_raw_gaze=has_raw_gaze,
        has_stimulus_image=has_stimulus_image,
        primary_words=primary_words,
        b_has_words=b_has_words,
        has_words=primary_words or b_has_words,
        primary_markers=primary_markers,
        secondary_markers=secondary_markers,
        has_time=has_time,
        timed_gaze=bool(timed_gaze),
        gaze_on=bool(gaze_on),
        # The Saccades menu offers recorded saccades only when the fixations carry them.
        recorded_saccades=carries_recorded_saccades(trial_fixations)
        or carries_recorded_saccades(b_fix),
        no_fixations_note=no_fixations_note,
        where=where,
        color_fields=color_fields,
        numeric_fields=numeric_fields,
        highlight_options=highlight_options,
    )


def render_plot_controls(
    trial_fixations: pd.DataFrame,
    *,
    host: DeltaGenerator | None = None,
    view_host: DeltaGenerator | None = None,
    has_raw_gaze: bool = False,
    timed_gaze_available: bool | None = None,
    has_stimulus_image: bool = False,
    trial_samples: pd.DataFrame | None = None,
    compare_meta: dict[str, Any] | None = None,
    raw_gaze: pd.DataFrame | None = None,
    words: pd.DataFrame | None = None,
    fix_range_fixations: pd.DataFrame | None = None,
    trial_words: pd.DataFrame | None = None,
    canvas_renderer: Callable[..., None] | None = None,
    slots: dict[str, Any] | None = None,
    has_fixations: bool = True,
    has_words: bool = True,
    title_fields: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    mode: Mode | None = None,
    on_screen: bool = False,
) -> dict[str, Any]:
    """Render the visualization controls and return the resolved settings dict.

    Full adds three editing tabs after the view and palette controls. Layers
    pairs each settings menu with its visibility switch. Axes selects the chart
    coordinates. Figure groups framing, labels, hover fields and legends.

    ``canvas_renderer`` is an optional callable rendering the canvas / text
    panel (``app.render_canvas_controls``): its screen rows into 🖥️ Screen &
    framing and its typography into 📄 Stimulus → Text, so the figure's fonts,
    text colour and background sit beside the other visual controls; when it is
    ``None`` (the wizard, the non-rendering readers) nothing is drawn there and
    the panel keeps its own home.

    ``host`` is the container to render into — the app passes the scanpath rail
    (``tabs.render_single_trial_tab``); ``None`` renders in place. The returned
    dict is built by
    ``_collect_viz_settings`` (shared with ``viz_settings_from_state``) so the
    rendered controls and the non-rendering readers can't drift.

    ``fix_range_fixations`` is the *selected trial's* fixations, used only to size
    the fixation-index window slider (its max is that trial's fixation
    count). When omitted, the slider isn't rendered (e.g. the non-rendering
    Corpus reader, which never windows).

    ``title_fields`` maps the settings dict to the ``{field}`` values the
    figure's title and caption render with (`tabs._title_caption_fields` for
    the selected trial), so the *Available fields* list, the validation and the
    preview are the figure's. Without it they are read off the selected
    trial's fixations alone.

    ``view_host`` reserves space for the shared controls above comparison and
    animation settings. ``mode`` follows the figure drawn for this trial.
    ``on_screen`` says the view shows one of the trial's screens (its tables
    carry screen IDs), so a greyed control says what *this screen* lacks rather
    than the trial.
    """
    # Seed every widget's default before any widget renders (see `seed_default`).
    begin_widget_render(
        "plot_menu_grid",
        "plot_menu_axis_text",
        "plot_menu_labels",
        "plot_menu_legends",
        "plot_menu_hover",
    )
    color_fields, numeric_fields, highlight_options = _seed_viz_state(
        trial_fixations, words, raw_gaze
    )
    if not numeric_fields:
        st.error(
            "The fixations have no numeric columns to plot. Check the fixation "
            "mapping on the Data Management page."
        )
        st.stop()

    rail = host if host is not None else st

    if mode is None:
        mode = Mode.requested(cast("Mapping[str, object]", st.session_state))
    secondary = compare_meta if mode.compares and compare_meta is not None else {}
    has_time = charts.ELAPSED in numeric_fields and (
        fix_range_fixations is None or charts.has_clock(fix_range_fixations)
    )
    _render_view_controls(
        view_host if view_host is not None else rail,
        has_time=has_time
        and (not compare_meta or charts.has_clock(compare_meta["fixations"])),
        slots=slots,
    )
    viz = rail_section(
        rail.container(key="tour_grp_viz_controls"), "customize", "Customize"
    )
    render_more_popover(simple_only(viz, "rail_more"), "rail", label="More options")
    editor = advanced_only(viz, "plot_editor")
    render_setting_finder(editor)
    layers, axes, figure = editor.tabs(
        ["Layers", "Axes", "Figure"],
        key="plot_editor_tabs",
        on_change="rerun" if st.session_state.get("_plot_finder_used") else "ignore",
    )
    facts = _rail_facts(
        mode=mode,
        trial_fixations=trial_fixations,
        fix_range_fixations=fix_range_fixations,
        words=words,
        trial_words=trial_words,
        trial_samples=trial_samples,
        raw_gaze=raw_gaze,
        compare_meta=compare_meta,
        secondary=secondary,
        has_fixations=has_fixations,
        has_raw_gaze=has_raw_gaze,
        has_stimulus_image=has_stimulus_image,
        has_words=has_words,
        has_time=has_time,
        timed_gaze_available=timed_gaze_available,
        on_screen=on_screen,
        color_fields=color_fields,
        numeric_fields=numeric_fields,
        highlight_options=highlight_options,
    )
    chart_axes = facts.chart_axes
    heat_gate = _heatmap_gate(facts)
    raw_gate = _raw_gaze_gate(facts)
    rows = _draw_layer_rows(layers, facts, heat_gate, raw_gate)
    filter_slots = _draw_filter_menu(layers, facts, slots)
    _draw_fixations_menu(facts, rows.fix)
    _draw_fixation_filters(filter_slots.fixations, facts, rows, filter_slots.status)
    _draw_saccades_menu(facts, rows.sac)
    _draw_saccade_filters(filter_slots.saccades, facts, shown=rows.sac.shown)
    show_labels, stim_text_slot = _draw_stimulus_menu(facts, rows.stim)
    _draw_heatmap_menu(facts, rows.heatmap, heat_gate)
    _draw_raw_gaze_menu(facts, rows.raw, raw_gate)
    _draw_word_boxes_menu(facts, rows.boxes)

    # The chart fields sit directly on Axes. Each group of figure properties
    # opens a full-width menu over the plot, including on a narrow screen.
    screen_group = _plot_menu(
        figure, "Screen & framing", icon=ICONS["screen"], slug="screen"
    )
    labels = _plot_menu(
        figure, "Title & labels", icon=ICONS["labels"], slug="labels", lazy=True
    )
    hover = _plot_menu(
        figure, "Hover fields", icon=ICONS["hover"], slug="hover", lazy=True
    )
    legends = _plot_menu(
        figure, "Legends", icon=ICONS["legend"], slug="legends", lazy=True
    )
    # The static figure takes any X / Y field, but only screen x / y is a
    # screen. On other axes it draws a plain chart of the fixations, so the
    # framing and the grid have nothing to act on: they grey, saying why.
    # (Animate and Compare always plot x / y, whatever the fields say.)
    chart_reason = (
        "Choose **Screen X and Y** under **Axes** to use this setting."
        if chart_axes
        else ""
    )
    screen_rows = _draw_screen_menu(screen_group, facts, chart_reason)
    if canvas_renderer is not None and stim_text_slot is not None:
        # The typography rows are greyed while *Text* is off
        # (`text_disabled`), at the popovers' label width. They belong to
        # 📄 Stimulus → Text and must never fall back into this one.
        with using_form(replace(current_form(), label_w=POPOVER_LABEL_W)):
            canvas_renderer(
                screen_rows,
                text_host=stim_text_slot,
                text_disabled=chart_axes
                or not (rows.stim.shown and show_labels and facts.has_words),
            )

    _draw_axes_tab(axes, facts, raw_shown=rows.raw.shown)

    grid = _plot_menu(
        axes, "Coordinate grid", icon=ICONS["axes"], slug="grid", lazy=True
    )
    _draw_grid_popover(chart_axes=chart_axes, chart_reason=chart_reason, grid=grid)

    _draw_labels_popover(
        fix_range_fixations=fix_range_fixations,
        labels=labels,
        title_fields=title_fields,
        words=words,
    )

    _draw_hover_popover(
        hover,
        trial_fixations=trial_fixations,
        words=words,
        fixation_off=not (rows.fix.shown and facts.has_markers),
        word_off=chart_axes
        or not (rows.stim.shown and show_labels and facts.has_words),
    )
    _draw_legends_popover(
        legends,
        mode=mode,
        legends_drawn=partial(
            _legends_drawn,
            show_fix=rows.fix.shown and facts.has_markers,
            show_saccades=rows.sac.shown,
            mode=mode,
            numeric_fields=numeric_fields,
            chart_axes=chart_axes,
            raw_available=has_raw_gaze and not raw_gate.axis_off,
        ),
    )

    # Build the dict from session_state so it matches viz_settings_from_state
    # exactly; then fill in the per-scanpath comparison styling, shown only when
    # the Compare toggle (rail plot-controls section) is on, so all styling sits here.
    settings = _collect_viz_settings(
        trial_fixations, words, highlight_options=highlight_options
    )
    # The per-scanpath comparison styling is rendered inline under each layer's
    # popover (Fixation / Saccade) above; here we just collect it from the keys.
    if st.session_state.get("single_compare_toggle"):
        settings["compare_style_a"], settings["compare_style_b"] = (
            collect_compare_styles()
        )
        settings["compare_styles_extra"] = collect_extra_compare_styles(
            len(shown_compare_scanpaths()) - 2
        )
    return settings


def reset_viz_settings() -> None:
    """Put every visualization setting back to the app's defaults.

    The mechanism is ``trial_filters_ui.clear_trial_filters``' — delete the widget keys and let
    each control re-seed from ``_VIZ_WIDGET_DEFAULTS`` (plus the data-dependent
    defaults `_seed_viz_state` computes) on the next render — so it must run as a
    button ``on_click``: callbacks run before the rerun instantiates the widgets,
    which is what keeps deleting their keys clear of Streamlit's "set after
    instantiation" guard.

    The key set is the honest inventory of what *visualization settings* means:
    every ``global_*`` key, the per-scanpath compare styles
    (``session_keys.compare_state_keys``), and the fixation-window pair the rail
    owns. ``session_keys.PLOT_CONFIG_STATE_KEYS`` is folded in so a setting that
    is restorable-but-not-currently-rendered is reset too. Deliberately NOT
    touched: the trial selection, the annotations (user-authored content, not a
    setting), the column mapping, and the data source.

    Deep links re-apply: ``url_state.apply_url_preset`` seeds from
    ``st.query_params`` at the top of every rerun, so on a page opened from a
    Share link, deleting the keys alone would let the link reinstate itself on
    the very next run. The viz params are stripped from the query string here;
    the selection params (source / participant / trial) are left, so a reset
    keeps you on the trial you were looking at.
    """
    from ..shared import session_keys as _sk

    keys = set(_sk.PLOT_CONFIG_STATE_KEYS)
    for idx in range(MAX_COMPARE_SCANPATHS):
        keys |= set(_sk.compare_state_keys(idx))
    # B's, C's and D's own filters and windows.
    keys |= set(_sk.COMPARE_B_FILTER_STATE_KEYS) | {
        _sk.SINGLE_COMPARE_FIX_RANGE,
        f"{_sk.SINGLE_COMPARE_FIX_RANGE}_user_set",
    }
    keys |= set(_sk.COMPARE_EXTRA_FILTER_STATE_KEYS)
    for window_key in _sk.COMPARE_EXTRA_FIX_RANGES.values():
        keys |= {window_key, f"{window_key}_user_set"}
    keys |= {k for k in st.session_state if str(k).startswith("global_")}
    keys |= {
        "single_fix_range",
        "single_fix_range_all_trials",
        _PRE_ILLUSTRATION_STATE,
        AUTO_REPLAY_FIXATIONS,
        _QUICK_VIEW_SELECTION_KEY,
        _QUICK_VIEW_CUSTOM_STATE,
        _QUICK_VIEW_APPLIED_STATE,
        _QUICK_VIEW_DRIFTED_FROM,
    }
    # `DESIGN_PRESETS_KEY` is deliberately NOT in that set. Reset puts
    # the *view* back to defaults; the user's saved designs are a library, not
    # a view, and losing them to a reset button would be the kind of undoless
    # deletion nothing here offers.
    keys.add(_sk.ORIGINAL_SCREEN_SHOWN)
    for key in keys:
        st.session_state.pop(key, None)
    original_screen.settle(st.session_state.get(_sk.SINGLE_SCREEN_ID))
    # The screen, font and colors go back to the dataset's own.
    _reapply_dataset_setup()
    st.session_state.pop("_palette_picked", None)
    # The highlight's style comes back to the first one, as on a fresh start.
    st.session_state.pop(_SPAN_STYLE_SHOWN_KEY, None)
    st.session_state.pop(_PRE_ILLUSTRATION_STATE, None)
    forget_set_aside_values()
    # And the raw-gaze layer's dataset default, the same way.
    _forget_raw_gaze_default(st.session_state)
    _drop_linked_view_params()
