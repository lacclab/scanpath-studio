from __future__ import annotations

import html
import math
from collections.abc import Callable, Generator, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass, replace
from functools import partial
from typing import (
    TYPE_CHECKING,
    Any,
    Literal,
    NamedTuple,
    Required,
    TypedDict,
    Unpack,
    cast,
)

import numpy as np
import pandas as pd
import streamlit as st
from plotly.colors import get_colorscale
from streamlit.errors import StreamlitAPIException
from streamlit_sortables import sort_items

from . import chart_axes as charts
from . import column_names as cn
from . import dialogs, presets
from . import trial_filters as tf
from .alignment import OPTIONS as ALIGN_OPTIONS
from .alignment import method_label as align_method_label
from .annotations import has_screen_annotations, known_tags
from .constants import (
    DEMO_CHOICE,
    RAW_GAZE_LINK_FOR_KEY,
    RAW_GAZE_SEEDED_FOR_KEY,
    RAW_GAZE_SNAP_RESTORE_KEY,
    WORD_KEY,
    carries_recorded_saccades,
    drift_correction_enabled,
    upload_limit_mb,
)
from .crash_report import guarded
from .data import (
    INTERNAL_COLUMNS,
    NUMERIC_SCHEMA_FIELDS,
    coerce_bool_or_na,
    frame_fingerprint,
    mapping_value_preview,
    text_column,
    time_unit_ms,
    time_value_preview,
    user_columns,
    wrong_column_note,
)
from .data_fields import (
    ALL_UNIT_KEYS,
    ALTERNATIVES,
    BOX_ROW,
    FIELD,
    FORM_ORDER,
    TIME_UNITS,
    UNIT_SUFFIX,
    Place,
    TableKind,
    keys_placed,
    unit_key,
)
from .data_source import current_dataset_name
from .documents import DocumentError
from .export import (
    DEFAULT_CAPTION_PATTERN,
    DEFAULT_TITLE_PATTERN,
    pattern_error,
    pattern_fields,
    render_pattern,
)
from .fields import (
    LABEL_GAP,
    NARROW_LABEL_W,
    labeled,
    plain,
    row,
    row_label,
    tooltip,
)
from .figure_fields import INDEX_LABEL_OPTIONS, choice, choices
from .figure_fields import bounds as field_bounds
from .figure_fields import default as field_default
from .figure_mode import Mode
from .figure_style import (
    BACKGROUND_PRESETS,
    BG_CHOICES,
    BG_CUSTOM_CHOICE,
    CAPTION_FONT_SIZE_BOUNDS,
    COLORBAR_LENGTH_BOUNDS,
    COLORBAR_THICKNESS_BOUNDS,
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
    DEFAULT_FIXATION_HOVER_FIELDS,
    DEFAULT_FIXATION_OPACITY,
    DEFAULT_FIXATION_OUTLINE_COLOR,
    DEFAULT_FIXATION_OUTLINE_WIDTH,
    DEFAULT_FIXATION_SYMBOL,
    DEFAULT_GRID_FONT_SIZE,
    DEFAULT_GROW_START,
    DEFAULT_HEATMAP_COLORSCALE,
    DEFAULT_HEATMAP_OPACITY,
    DEFAULT_HEATMAP_SIGMA_PX,
    DEFAULT_MARKER_DURATION_RANGE,
    DEFAULT_MARKER_SIZE_RANGE,
    DEFAULT_MARKER_SIZE_SCALE,
    DEFAULT_PALETTE,
    DEFAULT_PLOT_FRAME_COLOR,
    DEFAULT_SACCADE_ARROW_SIZE,
    DEFAULT_SACCADE_OPACITY,
    DEFAULT_SACCADE_WIDTH,
    DEFAULT_SNAP_POSITION,
    DEFAULT_TITLE_FONT_SIZE,
    DEFAULT_WORD_HOVER_MEASURE,
    FIXATION_FLAG_CATEGORIES,
    FIXATION_FLAG_MARKERS,
    FIXATION_FLAG_MODES,
    FIXATION_FLAG_THRESHOLD_BOUNDS,
    FIXATION_OUTLINE_WIDTH_BOUNDS,
    FIXATION_SYMBOLS,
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
    OUT_OF_TEXT_COLOR,
    PALETTES,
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
    SELF_SCALED_HEATMAP_STYLES,
    SNAP_POSITION_BOUNDS,
    STIMULUS_IMAGE_OFFSET_BOUNDS,
    TITLE_FONT_SIZE_BOUNDS,
    UNIFORM_COLOR_FIELD,
    WORD_BOX_COLOR,
    WORD_BOX_FILL_COLOR,
    WORD_BOX_FILL_OPACITY,
    WORD_BOX_LINE_OPACITY,
    WORD_LABEL_COLOR,
    canonical_legend_position,
    compare_palette_color,
    default_word_hover_fields,
    palette_tile_key,
)
from .icons import ICONS, icon_html, icons_to_html, md_literal, spoken
from .keyword_check import check_keywords
from .measures import has_durations
from .plot_navigation import detail_section, render_setting_finder
from .session_keys import (
    AUTO_REPLAY_FIXATIONS,
    COMPARE_EXTRA_COUNT,
    COMPARE_EXTRA_FIX_RANGES,
    COMPARE_EXTRA_SLOTS,
    COMPARE_IDENTITY_STATE_KEY,
    COMPARE_SOURCE_STATE_KEY,
    GLOBAL_FIXATION_OPACITY,
    GLOBAL_ORDER_FONT_COLOR,
    GLOBAL_ORDER_FONT_SIZE,
    GLOBAL_ORDER_LABEL_POSITION,
    GLOBAL_SACCADE_OPACITY,
    LEGEND_PARAMS,
    SHARE_FLOAT_RANGE_PARAMS,
    SINGLE_ANIMATE,
    SINGLE_COMPARE_FIX_RANGE,
    SINGLE_COMPARE_TOGGLE,
    SINGLE_PLAYBACK_SPEED,
    URL_PRESET_PARAMS,
    compare_extra_key,
)
from .session_keys import DESIGN_PRESETS as _DESIGN_PRESETS_WIRE_KEY
from .ui_mode import (
    ADVANCED,
    advanced_only,
    current_mode,
    render_more_popover,
    simple_only,
)
from .view_request import LINK_ALIASES
from .viz_history import Design, PlotHistory
from .widget_model import (
    ModelMenu,
    begin_widget_render,
    dataset_owner,
    edit_model,
    retire_model_editor,
)

if TYPE_CHECKING:
    from streamlit.delta_generator import DeltaGenerator
    from streamlit.elements.lib.mutable_expander_container import ExpanderContainer
    from streamlit.elements.lib.mutable_popover_container import PopoverContainer

NONE_OPTION = "(none)"


# --- the rail's `label | field` grid ------------------------------------------
# Every control in the Scanpath rail puts its title in a column to the LEFT of
# its field rather than above it: a row is one line instead of two, and a
# section reads as a compact form rather than a long scroll.
#
# Built from per-row `st.columns` (`fields.row`), not CSS on Streamlit's own
# widget-label DOM, so the split cannot leak outside the rows we build and does
# not ride on internal test ids a Streamlit re-skin can move. The widget keeps
# its real `label` and `help`, merely collapsed, so the accessible name,
# `AppTest` lookups and the wire format are untouched; the title column shows
# the label, with the help on its hover tooltip rather than a `?` icon.
#
# ONE label width for a whole section rather than a width per row: titles
# lining up down a section — and across sections — is most of what makes it
# read as a form. A title too long for the column truncates, and shows in full
# on hover. `st.checkbox` and `st.toggle`, whose label already sits beside the
# box, keep their native one-line shape.

#: `st`'s own functions are its main DeltaGenerator's, which draw into the
#: container of the innermost `with` block.
_HERE = cast("DeltaGenerator", st)

#: A slider's line and a range's: the slider keeps a 5 : 1.5 proportion against
#: each box you type an exact value into.
_SLIDER_W = (5.0, 1.5)
_RANGE_W = (5.0, 1.5, 1.5)


class _CheckboxArgs(TypedDict, total=False):
    """What `Form.check` hands its checkbox besides its label and greying.

    A model editor supplies the value for a saved setting. A derived checkbox
    supplies its displayed value and commits the choice through its callback.
    """

    key: Required[str]
    on_change: Callable[[], None]
    value: bool


@dataclass(frozen=True)
class Form:
    """The rail's ``label | field`` grid: the title column's share of a row,
    and the reason every control in it is greyed while a layer is off.

    One form is current at a time (:func:`_form`): :func:`_popover_rows`
    narrows the title column for a popover's rows and :func:`_layer_off` sets
    ``gate``. Every row says why on its title's or caption's tooltip; `field`,
    `check` and the slider helpers also grey their widget, while a widget drawn
    into a column `row` or `sub` returns takes ``disabled=form.grey(...)[0]``.
    Greying never rewrites a stored value, since a disabled widget keeps its key.
    """

    #: Tuned for the ~28rem popover body (`styles.get_app_css` pins
    #: `stPopoverBody`), where these rows live: ~160px of title at the
    #: default — about 23 characters at the rail's 0.92rem — and the field
    #: wide enough for a multiselect's chips, or a slider and its box.
    label_w: float = NARROW_LABEL_W
    gate: str | None = None

    def grey(self, disabled: bool, help: str | None) -> tuple[bool, str | None]:
        """Fold the gate into one control's ``disabled`` and ``help``."""
        if self.gate is None:
            return disabled, help
        return True, _gated_help(help, self.gate)

    def row(
        self, title: str, help: str | None = None, *, split: Sequence[float] = (1.0,)
    ) -> list[DeltaGenerator]:
        """``title | field…``: the field columns, sharing the line by ``split``."""
        return row(
            _HERE,
            title,
            self.grey(False, help)[1],
            label_width=self.label_w,
            split=split,
        )

    def sub(
        self,
        caption: str | None,
        help: str | None = None,
        *,
        section: str | None = None,
        section_help: str | None = None,
        section_share: float = 0.45,
    ) -> DeltaGenerator:
        """One row of a titled group of rows; return the column for its field.

        The title column is split in two: the group's title (``section``, on its
        first row only) and this row's short, quieter caption, so a run of
        related controls reads as one setting without a full title per row; the
        fields still line up with the plain rows around them. ``section_share``
        is the group title's part of the column. A ``None`` caption leaves its
        cell empty. A title too long to share the column goes on its own line
        instead (`heading`).
        """
        section_w = self.label_w * section_share
        section_col, caption_col, field = _HERE.columns(
            [section_w, self.label_w - section_w, 1.0 - self.label_w],
            gap=LABEL_GAP,
            vertical_alignment="center",
        )
        if section is not None:
            row_label(section_col, section, self.grey(False, section_help)[1])
        if caption:
            row_label(caption_col, caption, self.grey(False, help)[1], muted=True)
        return field

    def heading(self, title: str, help: str | None = None) -> Form:
        """A group's title on a line of its own, above rows drawn with `sub`.

        For a title too long to share the label column with its first row's
        caption ("Scanpath B" beside "Color" would be cut to "Scanpat…").
        Returns the form, so ``form.heading(title).sub(caption)`` reads as the
        group's first row.
        """
        row_label(_HERE, title, self.grey(False, help)[1])
        return self

    def check(
        self,
        title: str,
        help: str | None = None,
        *,
        label: str = "Show",
        split: Sequence[float] = (0.26, 0.74),
        disabled: bool = False,
        editor: ModelMenu | None = None,
        **checkbox: Unpack[_CheckboxArgs],
    ) -> tuple[bool, *tuple[DeltaGenerator, ...]]:
        """``title | ☑ label | rest…``: the box's value, then the rest's columns.

        A checkbox that says what it does, and the rest of the line for what it
        governs — which the caller greys while it is off rather than hiding it.
        The help goes on the title, so the row carries no ``?`` icon.
        """
        box, *rest = self.row(title, help, split=split)
        draw = partial(editor.draw, box.checkbox) if editor else box.checkbox
        on = draw(label, disabled=self.grey(disabled, None)[0], **checkbox)
        return on, *rest

    def field(
        self,
        kind: str,
        label: str,
        *,
        host: DeltaGenerator = _HERE,
        help: str | None = None,
        disabled: bool = False,
        **widget,
    ):
        """One widget as a ``title | widget`` row (`fields.labeled`); its value."""
        disabled, help = self.grey(disabled, help)
        return labeled(
            host,
            kind,
            label,
            help=help,
            disabled=disabled,
            label_width=self.label_w,
            **widget,
        )


#: The rail's own rows: the default title column, nothing greyed. Frozen, so
#: sharing it as the context default is safe.
_RAIL_FORM = Form()

#: Not a module global: Streamlit runs each session's script on its own thread,
#: and a rebound global would reach another session's rail.
_FORM: ContextVar[Form] = ContextVar("rail_form", default=_RAIL_FORM)

#: The rail popovers' title column: with titles kept short, this much of the
#: ~28rem body holds the longest of them ("Fixation index", "Direction arrows")
#: and brings every field closer to its title than the default split does.
_POPOVER_LABEL_W = 0.3


def _form() -> Form:
    """The form the row being drawn now belongs to."""
    return _FORM.get()


@contextmanager
def _using(form: Form) -> Generator[Form]:
    """Draw the rows inside on ``form``."""
    token = _FORM.set(form)
    try:
        yield form
    finally:
        _FORM.reset(token)


def _split(host: DeltaGenerator, *weights: float) -> list[DeltaGenerator]:
    """A row's field split into columns by relative weight."""
    return host.columns(weights, gap=LABEL_GAP, vertical_alignment="center")


@contextmanager
def _popover_rows(slug: str) -> Generator[Form]:
    """Lay a rail popover's rows out as a form.

    The popovers' title column (`_POPOVER_LABEL_W`) and a keyed container,
    ``rail_rows_<slug>``, that `styles.py` spaces the rows of apart — the same
    for every popover.
    """
    with (
        _using(replace(_form(), label_w=_POPOVER_LABEL_W)) as form,
        st.container(key=f"rail_rows_{slug}"),
    ):
        yield form


def plot_popover_on_change() -> Literal["ignore", "rerun"]:
    """Track open menus when a search or a history action needs to update them."""
    return (
        "rerun"
        if st.session_state.get("_plot_history_used")
        or st.session_state.get("_plot_finder_used")
        else "ignore"
    )


#: `label | field | note` for one column-mapping row. Its own triple rather
#: than the rail `Form`'s: the mapping renders full-width on the 🗂️ Data
#: page and inside the upload wizard, not in the rail's ~28rem popover, so there
#: is room for the "✨ auto-detected …" note beside the field instead of under it.
_MAPPING_ROW_W = (0.24, 0.40, 0.36)

#: `label | ✨` on a grid cell's first line, with the select on its second.
#: Stacking is what makes a packed theme read as two rows — every field
#: name on one line, every control on the next — instead of as a ragged
#: run of label-field pairs. The flag is one glyph and takes only what it needs.
_GRID_LABEL_W = (0.85, 0.15)


#: Shown in a select with nothing chosen. The select has a real empty state
#: rather than a `"(none)"` *option*, so this is placeholder text, not a value
#: anyone can pick.
_UNMAPPED_PLACEHOLDER = "Not mapped"


def _rail_names() -> cn.ColumnNames:
    """The open dataset's own column names, for the rail's column pickers.

    The fixations table's, then the words table's for the word-level fields
    (surprisal, frequency …) carried onto fixations. The pickers' values stay
    canonical — only what they show changes."""
    return cn.active_all(st.session_state)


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


def _shadow_stem(widget_key: str) -> str:
    """The name a `shadow_widget_key` key was made from (``_{name}__w{n}``),
    or ``widget_key`` itself when it is not one."""
    name, sep, generation = widget_key.rpartition("__w")
    if sep and name.startswith("_") and generation.isdigit():
        return name[1:]
    return widget_key


def _shadow_key_missing(*keys: str) -> bool:
    """True when a number box's shadow key is not in session state.

    An ``on_change`` callback runs *before* the script that would (re)create the
    widget, and Streamlit drops a widget's key at the end of any run in which it
    did not render. Several of these boxes are conditional — the heatmap
    colour-range pair only renders when the current trial/metric has data — so a
    change queued while a slow rerun was still in flight can reach a callback
    whose own key no longer exists, where reading it would raise ``KeyError``
    mid-rerun.

    A missing shadow key means there is no user edit left to apply: the canonical
    key still holds the last committed value, and the box re-seeds from it the
    next time it renders. So the callback becomes a no-op rather than a crash.
    """
    return any(k not in st.session_state for k in keys)


_INT_NUMBER_FORMATS = frozenset({"%d", "%u", "%i"})


def _number_box_format(fmt: str | None, *values) -> str | None:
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
    return host if isinstance(host, Sequence) else _split(host, *weights)


def _numeric_slider(
    host: DeltaGenerator | Sequence[DeltaGenerator],
    label: str,
    *,
    key: str,
    min_value,
    max_value,
    step=None,
    slider_format: str | None = None,
    number_format: str | None = None,
    help: str | None = None,
    disabled: bool = False,
    on_change=None,
    label_visibility: Literal["visible", "collapsed"] = "collapsed",
    value=None,
    editor: ModelMenu | None = None,
) -> None:
    """A single-value slider plus a number box bound to the same setting.

    ``host`` is the row's field, split ``slider | box`` (`_SLIDER_W`), or those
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
    disabled, help = _form().grey(disabled, help)  # greyed while the layer is off
    num_key = f"{key}__num"
    if value is not None:
        # A shadow (`shadow_widget_key(seed=False)`): both halves take ``value``
        # as their own default and hand a change to ``on_change(new_value)``;
        # neither is seeded through session state (see `shadow_widget_key`).
        # The box is a shadow of its own, so it moves to a fresh key showing
        # the new value after a drag.
        num_key = shadow_widget_key(f"{_shadow_stem(key)}__num", value, seed=False)

        def _from(widget_key: str):
            def call() -> None:
                if _shadow_key_missing(widget_key):
                    return
                if on_change is not None:
                    on_change(st.session_state[widget_key])

            return call

        slider_change, apply_num = _from(key), _from(num_key)
    else:
        editor = editor or ModelMenu(key, paired=True)
        slider_change = apply_num = on_change
    shown = {} if value is None else {"value": value}
    slider_col, num_col = _slider_columns(host, _SLIDER_W)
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
    min_value,
    max_value,
    step=None,
    slider_format: str | None = None,
    number_format: str | None = None,
    help: str | None = None,
    disabled: bool = False,
    on_change=None,
    number_bounds: tuple[Any, ...] | None = None,
    value: tuple[Any, ...] | None = None,
    owner: tuple[object, ...] | None = None,
) -> None:
    """A two-handle range slider plus min/max number boxes, all on one line.

    ``host`` is as in `_numeric_slider`, split ``slider | min | max``
    (`_RANGE_W`).

    ``value`` draws it as a shadow (`shadow_widget_key(seed=False)`), as in
    `_numeric_slider`: all three take ``value`` as their own default, nothing is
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
    disabled, help = _form().grey(disabled, help)  # greyed while the layer is off
    lo_key, hi_key = f"{key}__num_lo", f"{key}__num_hi"
    editor = ModelMenu(key, owner=owner, paired=True) if value is None else None
    slider_change = on_change
    defaults: dict[str, Any] = {key: {}, lo_key: {}, hi_key: {}}
    if value is not None:
        # Each box a shadow of its own endpoint, so a drag moves it to a fresh
        # key showing the new one.
        stem = _shadow_stem(key)
        lo_key = shadow_widget_key(f"{stem}__num_lo", value[0], seed=False)
        hi_key = shadow_widget_key(f"{stem}__num_hi", value[1], seed=False)
        defaults = {
            key: {"value": tuple(value)},
            lo_key: {"value": value[0]},
            hi_key: {"value": value[1]},
        }

        def slider_change() -> None:
            if _shadow_key_missing(key):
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

    slider_col, lo_col, hi_col = _slider_columns(host, _RANGE_W)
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
# figure builders accept as `background_image` (plots._image_to_data_uri passes a
# `data:` URI straight through).
_UPLOAD_IMAGE_MIME = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
}


def _uploaded_image_data_uri(uploaded) -> str | None:
    """Base64 ``data:`` URI for a Streamlit ``UploadedFile`` image, or ``None``.

    Cached in session state keyed by the file's id so a multi-MB screenshot is
    encoded once, not on every rerun."""
    if uploaded is None:
        return None
    import base64

    cache = st.session_state.get("_stimulus_image_upload_cache")
    if isinstance(cache, dict) and cache.get("id") == uploaded.file_id:
        return cache.get("uri")
    ext = (uploaded.name.rsplit(".", 1)[-1] if "." in uploaded.name else "").lower()
    mime = _UPLOAD_IMAGE_MIME.get(ext, "image/png")
    uri = f"data:{mime};base64," + base64.b64encode(uploaded.getvalue()).decode("ascii")
    st.session_state["_stimulus_image_upload_cache"] = {
        "id": uploaded.file_id,
        "uri": uri,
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
        modes.append("**Animation**")
    if mode.compares and not in_compare:
        modes.append("**Compare**")
    if not modes:
        return False, ""
    return True, (
        f"{ICONS['warning']} Not used in "
        + " / ".join(modes)
        + " mode. Your value is kept."
    )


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


def _gated_help(base: str | None, reason: str | None) -> str | None:
    """Prefix ``reason`` (from :func:`_mode_gate`) onto a control's help text."""
    if not reason:
        return base
    return f"{reason}\n\n{base}" if base else reason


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
        f"{ICONS['warning']} **{label}** is off. Turn the layer on to change "
        "this. Your settings are kept."
    )
    with _using(replace(_form(), gate=text)):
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
    "global_show_words": False,
    "global_show_word_labels": True,
    "global_redact_text": False,
    # The 📄 Stimulus section's own master switch — on by default, so a fresh
    # session shows the reading text (the image layer is off by default).
    "global_show_stimulus": True,
    "global_show_fixations": True,
    "global_show_order": False,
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
    "global_saccade_type_legend": True,
    "global_show_color_legend": True,
    "global_show_highlight_legend": True,
    # The fixed duration scale: one mapping of duration to marker size for every
    # figure (√ by default — area grows with duration). Configs and links saved
    # without it are read as "relative", so they still draw as saved.
    "global_marker_size_scale": DEFAULT_MARKER_SIZE_SCALE,
    "global_marker_size_range": DEFAULT_MARKER_SIZE_RANGE,
    "global_marker_duration_range": DEFAULT_MARKER_DURATION_RANGE,
    "global_color_by": UNIFORM_COLOR_FIELD,
    "global_duration_size_legend": DEFAULT_DURATION_SIZE_LEGEND,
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
    "global_saccade_classes": list(SACCADE_CLASS_ORDER),
    # "Linear reading" mode: draw saccades as upward arcs (`Arc`) instead of
    # straight connectors, and/or snap each fixation up or down onto its
    # text line, at a position on it in line heights.
    "global_saccade_render_mode": "Straight",
    # Draw the derived saccades (consecutive fixations) or the recorded ones.
    "global_saccade_source": "Derived",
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
    "global_grow_fixations": False,
    "global_fade_fixations": False,
    "global_grow_start": DEFAULT_GROW_START,
    "global_fade_opacity": DEFAULT_FADE_OPACITY,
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
    # crop placement is available via the CLI / headless API (background_image_*).
    "global_background_image_opacity": 1.0,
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
    "global_critical_span_style": "None",
    "global_span_border_color": "#000000",
    # Fixation classification (viz-only). SHORT / LONG / OUTSIDE-THE-TEXT / BLINK
    # each get a mode (Off | Highlight | Hide); Highlight overlays a marker in
    # the chosen symbol+colour, Hide hides them from the plot only (reading
    # measures and export tables are untouched). Short/long thresholds in ms
    # follow eyekit's discard_short (~80) / discard_long (~800).
    "global_fixclass_short_mode": "Off",
    "global_fixclass_short_threshold_ms": 80,
    "global_fixclass_short_symbol": "triangle-up-open",
    "global_fixclass_short_color": "#ff7f0e",
    "global_fixclass_long_mode": "Off",
    "global_fixclass_long_threshold_ms": 800,
    "global_fixclass_long_symbol": "square-open",
    "global_fixclass_long_color": "#9467bd",
    "global_fixclass_oob_mode": "Off",
    "global_fixclass_oob_symbol": "x",
    "global_fixclass_oob_color": OUT_OF_TEXT_COLOR,
    "global_fixclass_blink_mode": "Off",
    "global_fixclass_blink_symbol": "diamond-open",
    "global_fixclass_blink_color": "#17becf",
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
    # Colour-bar styling, one set per bar (fixations, heatmap).
    **{
        f"global_{bar}_colorbar_{name}": default
        for bar in ("fixation", "heatmap")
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


def _available_fixation_rules(
    fixations: pd.DataFrame | None, *, has_words: bool
) -> set[str]:
    """Flag rules whose source fields are available for this reading."""
    if fixations is not None and fixations.empty:
        return set()
    unavailable = set()
    if fixations is not None:
        if not {"blink", "is_blink", "blink_before", "blink_after"}.intersection(
            fixations
        ):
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
    return set(FIXATION_FLAG_CATEGORIES) - unavailable


def _render_fixation_cleaning(
    *,
    available: set[str],
    disabled: bool = False,
    prefix: str = "global",
    comparing: bool = False,
    show_markers: bool = True,
    secondary_available: set[str] | None = None,
) -> None:
    """Show the four fixation rules, with marker styling shared by A and B."""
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
    row_label(
        head[2], "Cutoff (ms)", "Shorter than or longer than this duration.", muted=True
    )
    layer_disabled, _ = _form().grey(disabled, None)
    for category, spec in FIXATION_FLAG_CATEGORIES.items():
        label = spec.label
        rule_disabled = layer_disabled or category not in available
        cols = st.columns(rule_widths, gap=LABEL_GAP, vertical_alignment="center")
        row_label(cols[0], label, spec.help)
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

    if prefix != "global":
        if any(
            ss.get(f"{prefix}_fixclass_{cat}_mode") == "Highlight"
            for cat in FIXATION_FLAG_CATEGORIES
        ):
            st.caption("Reading A’s highlight markers apply to every reading.")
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


def _collect_fixation_flags(prefix: str = "global") -> dict[str, Any]:
    """Build the ``fixation_flags`` dict the figure builder consumes from the
    ``global_fixclass_*`` session keys. One entry per category; ``oob`` and
    ``blink`` have no threshold.

    ``prefix="cmp1"`` is scanpath B's set — its own modes and thresholds,
    A's markers and colours (see ``_render_fixation_cleaning``) — and
    ``"cmp2"`` / ``"cmp3"`` C's and D's."""
    ss = st.session_state
    return {
        "short": {
            "mode": ss.get(f"{prefix}_fixclass_short_mode", "Off"),
            "threshold_ms": float(
                ss.get(f"{prefix}_fixclass_short_threshold_ms") or 80
            ),
            "symbol": ss.get("global_fixclass_short_symbol") or "triangle-up-open",
            "color": ss.get("global_fixclass_short_color") or "#ff7f0e",
        },
        "long": {
            "mode": ss.get(f"{prefix}_fixclass_long_mode", "Off"),
            "threshold_ms": float(
                ss.get(f"{prefix}_fixclass_long_threshold_ms") or 800
            ),
            "symbol": ss.get("global_fixclass_long_symbol") or "square-open",
            "color": ss.get("global_fixclass_long_color") or "#9467bd",
        },
        "oob": {
            "mode": ss.get(f"{prefix}_fixclass_oob_mode", "Off"),
            "symbol": ss.get("global_fixclass_oob_symbol") or "x",
            "color": ss.get("global_fixclass_oob_color") or OUT_OF_TEXT_COLOR,
        },
        "blink": {
            "mode": ss.get(f"{prefix}_fixclass_blink_mode", "Off"),
            "symbol": ss.get("global_fixclass_blink_symbol") or "diamond-open",
            "color": ss.get("global_fixclass_blink_color") or "#17becf",
        },
    }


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


def _mark_active_plot_filters(status, windowed: bool, prefix: str = "global") -> None:
    """Either reading can mark the shared filter row after its window is resolved."""
    if status is not None and (
        windowed
        or _fixation_filter_badge(prefix)
        or _saccade_filter_badge(f"{prefix}_saccade_classes")
    ):
        status.caption("Active", width="content")


def _saccade_filter_badge(key: str = "global_saccade_classes") -> str:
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
_DESIGN_SAVE_MODE_KEY = "design_save_mode"
#: `[name | ✏️ | 🗑️]` — the shared column split, so the rename field lands
#: exactly where the name it replaces was.
_DESIGN_ROW_W = (0.62, 0.19, 0.19)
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
    clean = " ".join(str(name).split())[:60]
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
    clean = " ".join(str(new).split())[:60]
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


def _render_design_file_row(host, saved: dict[str, dict[str, Any]]) -> None:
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


def _toggle_design_editor(name: str) -> None:
    """✏️ opens the inline editor for one design, and closes any other."""
    current = st.session_state.get(_DESIGN_EDIT_KEY)
    st.session_state[_DESIGN_EDIT_KEY] = None if current == name else name


def _forget_raw_gaze_default(ss) -> None:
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


_PLOT_LINK_PARAMS = URL_PRESET_PARAMS | set(LEGEND_PARAMS) | set(LINK_ALIASES.values())


def _drop_linked_view_params() -> None:
    """Take a deep link's view params off the URL once a design is chosen.

    ``url_state._apply_url_preset`` re-applies them at the top of every rerun,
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
    _apply_view_preset_state(ss, name, saved)
    ss.update(kept)


def _apply_view_preset_state(ss, name: str, saved: dict[str, Any]) -> None:
    """The body of `_apply_view_preset`: write the chosen design's state."""
    ss.pop(_QUICK_VIEW_DRIFTED_FROM, None)
    forget_set_aside_values(ss)
    current = ss.get(_QUICK_VIEW_SELECTION_KEY)
    if current == _CUSTOM_VIEW:
        ss[_QUICK_VIEW_CUSTOM_STATE] = _capture_quick_view_state()
    ss.pop(AUTO_REPLAY_FIXATIONS, None)

    if name in saved:
        preset = presets.Preset.saved(saved[name], _VIZ_WIDGET_DEFAULTS)
        selection = _design_selection(name)
    elif name == _CUSTOM_VIEW:
        snapshot = ss.get(_QUICK_VIEW_CUSTOM_STATE)
        preset = presets.Preset.custom(snapshot) if isinstance(snapshot, dict) else None
        selection = _CUSTOM_VIEW
    else:
        preset = presets.Preset.view(name, _VIZ_WIDGET_DEFAULTS)
        selection = name
        _forget_raw_gaze_default(ss)

    if preset is not None:
        preset.apply(ss)
        _drop_linked_view_params()
    if selection != _CUSTOM_VIEW:
        ss.pop("_canvas_seeded_for", None)
        ss.pop("_palette_picked", None)
        ss.pop(_PRE_ILLUSTRATION_STATE, None)
        if name not in saved or "global_font_family" not in saved[name]:
            ss.pop("_font_seeded_for", None)

    ss[_QUICK_VIEW_SELECTION_KEY] = selection
    # Capture the baseline once the rerun restores data-dependent defaults.
    ss.pop(_QUICK_VIEW_APPLIED_STATE, None)


def _render_saved_designs(host) -> None:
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
                "No saved presets yet. Set up the figure, then "
                f"click {ICONS['save']} to save them here. You can then apply them "
                "to any trial in one click."
            )
        for name in saved:
            # One bordered container per design, so a design reads as one object
            # rather than as three buttons that happen to be adjacent.
            row = st.container(border=True, key=f"design_row_{name}")
            if st.session_state.get(_DESIGN_EDIT_KEY) == name:
                _render_design_rename(row, name)
                continue
            cells = row.columns(_DESIGN_ROW_W, vertical_alignment="center")
            cells[0].button(
                name,
                key=f"design_apply_{name}",
                type="primary" if active == name else "tertiary",
                width="stretch",
                help=f"Apply “{name}”.",
                on_click=_apply_view_preset,
                args=(name,),
            )
            # Material icons rather than emoji: emoji render at whatever size and
            # baseline the platform font decides, which sits them high and unaligned
            # in their buttons. `spoken` names each icon for screen readers.
            cells[1].button(
                spoken(f"Rename preset {name}"),
                icon=ICONS["edit"],
                wrap=True,
                key=f"design_edit_{name}",
                type="tertiary",
                width="stretch",
                help="Rename this preset.",
                on_click=_toggle_design_editor,
                args=(name,),
            )
            cells[2].button(
                spoken(f"Delete preset {name}"),
                icon=ICONS["delete"],
                wrap=True,
                key=f"design_delete_{name}",
                type="tertiary",
                width="stretch",
                help="Delete this preset.",
                on_click=_ask_delete_design,
                args=(name,),
            )
        _render_design_file_row(st, saved)
    shell.button(
        spoken("Save the plot settings as a preset"),
        icon=ICONS["save"],
        wrap=True,
        key="design_save",
        help="Save the plot settings on screen now as a named preset.",
        on_click=_ask_save_design,
    )
    match dialogs.armed():
        case dialogs.SavePreset():
            _design_save_dialog()
        case dialogs.DeletePreset(name=name) if name in saved:
            _design_delete_dialog(name)


def _ask_save_design() -> None:
    """💾 arms the name-it dialog; it opens beside the button."""
    dialogs.arm(dialogs.SavePreset())
    st.session_state[_DESIGN_SAVE_MODE_KEY] = _SAVE_MODE_NEW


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


def next_design_name(taken) -> str:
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
                "The chosen preset is **overwritten** with the settings on "
                "screen. Its old settings can't be recovered.",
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
                "filters, figure and canvas.",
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


def _render_design_rename(row, name: str) -> None:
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
    """Snapshot every live plot setting for the persistent Custom view and for
    saved designs — the `global_*` keys plus `presets.DESIGN_EXTRA_KEYS`.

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
    state = {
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


#: `global_*` keys that *mirror* a setting rather than hold one, so
#: they are left out of the drift check below. The highlight-span pair is an
#: older form of `global_critical_span_style` that a saved design can still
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
        "global_grow_fixations",
        "global_fade_fixations",
        "global_grow_start",
        "global_fade_opacity",
        "global_anim_quality",
        "global_anim_grid_step_ms",
        "global_anim_max_frames",
    }
)
#: The dataset the applied design's baseline was taken on; see
#: `_active_quick_view`.
_QUICK_VIEW_DATASET = "_quick_view_dataset"


def forget_quick_view_dataset(session, dataset: str) -> None:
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
    ss[_QUICK_VIEW_CUSTOM_STATE] = _capture_quick_view_state()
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
    return name


def forget_design_selection(state) -> None:
    """Recognize a restored figure from its settings when the rail next draws."""
    for key in (
        _QUICK_VIEW_SELECTION_KEY,
        _QUICK_VIEW_APPLIED_STATE,
        _QUICK_VIEW_DRIFTED_FROM,
    ):
        state.pop(key, None)


def _initial_plot_design(current: dict[str, Any]) -> str:
    """Recognize the same stock figure on first visit, Share link or file restore."""
    ss = st.session_state
    palette = _active_palette()
    if palette is None:
        return _CUSTOM_VIEW
    defaults = {
        **_VIZ_WIDGET_DEFAULTS,
        **presets.palette_state(palette, include_compare=True),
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


def _active_quick_view() -> str:
    """Keep the design-preset highlight in step with manual plot-control edits.

    Only a change to a plot setting drops the highlight to 🛠️ Custom; see
    `_design_drifted` for what is not one (narrowing the trial pool, for one).
    """
    ss = st.session_state
    selected = ss.get(_QUICK_VIEW_SELECTION_KEY)
    # Another dataset re-seeds its own canvas size, highlight column
    # and hover fields. That is the design meeting new data, not a departure
    # from it, so a design that was in force stays highlighted: its baseline is
    # retaken on the new dataset (the seeds have run by now).
    dataset = (ss.get("data_source_choice"), ss.get("public_dataset_choice"))
    if ss.get(_QUICK_VIEW_DATASET, dataset) != dataset and isinstance(
        ss.get(_QUICK_VIEW_APPLIED_STATE), dict
    ):
        ss[_QUICK_VIEW_APPLIED_STATE] = _capture_quick_view_state()
    ss[_QUICK_VIEW_DATASET] = dataset
    # A `design:<name>` selection is valid while that design still
    # exists, and from here on is treated exactly like a built-in — including
    # the drift check below, so editing any control drops the highlight.
    if selected_design_name() in design_presets():
        applied = ss.get(_QUICK_VIEW_APPLIED_STATE)
        if not isinstance(applied, dict):
            ss[_QUICK_VIEW_APPLIED_STATE] = _capture_quick_view_state()
            return str(selected)
        if _design_drifted(applied, _capture_quick_view_state()):
            return _drift_to_custom(str(selected), applied)
        return str(selected)
    if selected not in {*presets.VIEW_SETTINGS, _CUSTOM_VIEW}:
        current = _capture_quick_view_state()
        selected = _initial_plot_design(current)
        ss[_QUICK_VIEW_SELECTION_KEY] = selected
        if selected == _CUSTOM_VIEW:
            ss[_QUICK_VIEW_CUSTOM_STATE] = current
        else:
            ss[_QUICK_VIEW_APPLIED_STATE] = current
        return selected

    if selected == _CUSTOM_VIEW:
        returned = _returned_to_design()
        if returned is not None:
            return returned
        ss[_QUICK_VIEW_CUSTOM_STATE] = _capture_quick_view_state()
        return _CUSTOM_VIEW

    applied = ss.get(_QUICK_VIEW_APPLIED_STATE)
    if not isinstance(applied, dict):
        ss[_QUICK_VIEW_APPLIED_STATE] = _capture_quick_view_state()
        return str(selected)
    if _design_drifted(applied, _capture_quick_view_state()):
        return _drift_to_custom(str(selected), applied)
    return str(selected)


#: The static presets follow the Animation tile.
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
        "Each horizontal bar spans one fixation’s duration.",
    ),
    _CUSTOM_VIEW: (
        "Custom",
        "preset_custom",
        "Return to your last custom figure, or start one from the current settings.",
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
    """Keep the newly chosen layers when leaving Animation."""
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
        ss.get("global_show_fixations", True)
        or ss.get("global_show_saccades", True)
        or ss.get("global_show_raw_gaze")
    ):
        ss["global_show_fixations"] = True
        ss[AUTO_REPLAY_FIXATIONS] = True


def _toggle_animation_from_tile() -> None:
    st.session_state[SINGLE_ANIMATE] = not st.session_state.get(SINGLE_ANIMATE, False)
    on_animation_change()


def _choose_plot_view(name: str, current: str | None) -> None:
    """A static view ends the replay. Custom brings back its own palette too."""
    leave_animation()
    if name != current:
        keep = tuple(key for key in st.session_state if _is_view_mode_key(key))
        if name != _CUSTOM_VIEW:
            keep += (*_palette_keys(), "_palette_picked")
        _apply_view_preset(name, keep=keep, built_in=True)


#: The 🔵 Raw gaze layer's switch, which `app.seed_raw_gaze_default` seeds.
_RAW_GAZE_LAYER = "global_show_raw_gaze"


def _palette_keys() -> frozenset[str]:
    """Every session key a palette writes, and the Palette selector's own."""
    return frozenset(
        {"global_palette"}.union(*(presets.palette_state(name) for name in PALETTES))
    )


def _draw_view_grid(
    grid, *, design: str | None, has_time: bool, comparing: bool
) -> None:
    """Keep the selected static design visible alongside the Animation tile."""
    current = design
    if comparing and static_plot_view() == "illustration":
        current = static_plot_view(comparing=True)
    row = grid.columns(2, gap="small", wrap=False)
    replay_on = bool(st.session_state.get(SINGLE_ANIMATE))
    row[0].button(
        f"Animation {spoken('on' if replay_on else 'off')}",
        icon=ICONS["animate"],
        key="viz_view_animation",
        type="primary" if replay_on else "secondary",
        width="stretch",
        help="Switch between the replay and the current static view.",
        on_click=_toggle_animation_from_tile,
    )
    for index, (name, (label, icon, help_text)) in enumerate(_VIEW_TILES.items(), 1):
        if index % 2 == 0:
            row = grid.columns(2, gap="small", wrap=False)
        reason = None
        if name == "illustration" and comparing:
            reason = f"Turn off Compare trials to use {label}."
        elif name == "gaze_over_time" and not has_time:
            reason = (
                "Both readings need recorded fixation onsets to compare gaze over time."
                if comparing
                else "This reading needs recorded fixation onsets to plot gaze over time."
            )
        row[index % 2].button(
            label,
            key=f"viz_view_{name}",
            icon=ICONS[icon],
            type="primary" if current == name else "secondary",
            width="stretch",
            disabled=reason is not None,
            help=reason or help_text,
            on_click=_choose_plot_view,
            args=(name, design),
        )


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


def format_folded_sections(folded) -> str:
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


def _set_rail_section(name: str, fold: bool) -> None:
    folded = set(folded_sections())
    if fold:
        folded.add(name)
    else:
        folded.discard(name)
    st.session_state[_RAIL_FOLDED_KEY] = frozenset(folded)
    st.session_state[_RAIL_FOLD_CHOSEN_KEY] = True


def render_rail_fold_cookie(host) -> None:
    """Keep the folded sections in a year-long cookie for the next visit.

    The container is drawn every run and holds the same-origin script only once
    the reader has used a chevron; the script writes the parent document's
    cookie, the one place a browser-side preference can live without an account.
    """
    box = host.container(key="rail_fold_cookie")
    if not st.session_state.get(_RAIL_FOLD_CHOSEN_KEY):
        return
    from scanpath_studio.html_embed import embed_html_iframe

    with box:
        embed_html_iframe(rail_fold_cookie_script(folded_sections()), height=0)


def rail_fold_cookie_script(folded) -> str:
    """A same-origin script that keeps ``folded`` in a year-long cookie. Only
    known section names reach it, so the value needs no escaping."""
    value = format_folded_sections(folded)
    return (
        "<script>window.parent.document.cookie = "
        f'"{RAIL_FOLD_COOKIE}={value}; max-age={_RAIL_FOLD_COOKIE_MAX_AGE}; '
        'path=/; SameSite=Lax";</script>'
    )


def rail_section(host, name: str, title: str, current: str = ""):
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
    section = host.container(key=f"rail_{name}_section")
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
        args=(name, not folded),
    )
    return section.container(key=f"rail_{name}_body")


def _folded_preset_label(design: str | None) -> str:
    """What the folded Presets line names: a saved preset by its own name, a
    built-in tile by its label, and ``+ Animation`` while the replay is on."""
    label = (
        selected_design_name()
        or _VIEW_TILES.get(design or _CUSTOM_VIEW, ("Custom",))[0]
    )
    if st.session_state.get(SINGLE_ANIMATE):
        label = f"{label} + Animation"
    return label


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
    host, *, has_time: bool, slots: dict[str, Any] | None
) -> None:
    """Render the shared views, playback switch and palette at the top of the rail."""
    design = _active_quick_view()
    st.session_state["_custom_plot_in_use"] = (
        design == _CUSTOM_VIEW or design not in _VIEW_TILES
    )
    render_rail_fold_cookie(host)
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
    preset = presets.Preset.palette(name)
    ss = st.session_state
    preset.apply(ss)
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


def _palette_match_key(value):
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
    for name in PALETTES:
        wanted = presets.palette_state(name)
        if all(
            _palette_match_key(ss.get(key)) == _palette_match_key(value)
            for key, value in wanted.items()
        ):
            return name
    return None


def _on_palette_change(name: str | None = None) -> None:
    if name is not None:
        st.session_state["global_palette"] = name
    name = st.session_state.get("global_palette") or DEFAULT_PALETTE
    if name != CUSTOM_PALETTE:
        # What "Custom" is a departure *from*, for the caption below.
        st.session_state["_palette_picked"] = name
    apply_palette(name)


# Word-box geometry is one rectangle in two interchangeable encodings. The
# mapping UI shows a format picker plus four fields instead of all eight at once;
# both encodings normalize to canonical x/y/width/height in
# ``data.normalize``, so the returned schema still carries all eight keys.
BOX_FORMAT_EDGES = "Edges"
BOX_FORMAT_ORIGIN = "Origin + size"
_WORD_BOX = ALTERNATIVES[TableKind.WORDS]
_BOX_SUBFIELDS: dict[str, list[tuple[Any, ...]]] = {
    fmt: [(key, FIELD[TableKind.WORDS, key].label) for key in _WORD_BOX.groups[group]]
    for fmt, group in ((BOX_FORMAT_EDGES, "edges"), (BOX_FORMAT_ORIGIN, "origin"))
}
_ALL_BOX_KEYS = [key for fields in _BOX_SUBFIELDS.values() for key, _ in fields]

#: The word-box row: `Word box * + format radio | four coordinate
#: selects`. The head is wide enough for the title and both radio options
#: without wrapping (a wrapped radio would push the selects beside it out of
#: line with every other row on the page); the four selects split the rest
#: evenly.
_BOX_ROW_W = (0.26, 0.185, 0.185, 0.185, 0.185)


def _default_box_format(proposed: dict[str, str | None]) -> str:
    """Which box encoding to show first, from what auto-detect found.

    Prefer the format with the most recognized fields. Edges wins a tie."""
    return max(
        _BOX_SUBFIELDS,
        key=lambda fmt: sum(bool(proposed.get(k)) for k, _ in _BOX_SUBFIELDS[fmt]),
    )


# The groups the mapping form draws apart (`data_fields.Place`), and the
# per-screen fields it resolves from auto-detection without drawing a row.
_ADVANCED_MAPPING_KEYS = keys_placed(Place.ADVANCED)
_MEASURE_MAPPING_KEYS = keys_placed(Place.MEASURE)
_HIDDEN_MAPPING_KEYS = keys_placed(Place.RESOLVED)


def _form_spec(table: TableKind, key: str) -> dict[str, Any]:
    """One row of the mapping form, as `column_mapping_ui` reads it."""
    if key == BOX_ROW:
        return {
            "key": BOX_ROW,
            "kind": "box",
            "label": _WORD_BOX.label,
            "required": True,
            "help": _WORD_BOX.help,
        }
    entry = FIELD[table, key]
    spec = {
        "key": key,
        "label": entry.label,
        "required": entry.required is not None,
        "help": entry.help,
    }
    return {**spec, "multi": True} if entry.multi else spec


WORD_FIELD_SPECS: list[dict[str, Any]] = [
    _form_spec(TableKind.WORDS, key) for key in FORM_ORDER[TableKind.WORDS]
]
FIX_FIELD_SPECS: list[dict[str, Any]] = [
    _form_spec(TableKind.FIXATIONS, key) for key in FORM_ORDER[TableKind.FIXATIONS]
]
RAW_GAZE_FIELD_SPECS: list[dict[str, Any]] = [
    _form_spec(TableKind.RAW_GAZE, key) for key in FORM_ORDER[TableKind.RAW_GAZE]
]


class _Picks(NamedTuple):
    """How a mapping's choices are made: drawn as widgets, or read from state.

    ``pick(field_key, label, help)`` chooses one column, ``box_format(spec)``
    the word box's coordinate format, ``multi(spec, default, label)`` the
    columns of a multi-column field, and ``unit(field_key)`` a mapped time
    column's declared unit.
    """

    pick: Callable[[str, str, str | None], str | None]
    box_format: Callable[[dict[str, Any]], str]
    multi: Callable[[dict[str, Any], object, str], list[str]]
    unit: Callable[[str], str | None]


def _assemble_mapping(
    field_specs: list[dict[str, Any]],
    proposed: dict[str, str | None],
    only_keys: list[str] | None,
    picks: _Picks,
) -> dict[str, str | None]:
    """Build the schema dict, deferring every *choice* to ``picks``.

    The **shape** of a mapping — which keys exist, that a ``kind: "box"`` field
    expands into all eight box keys with the inactive four set to ``None``, that
    a ``multi`` field collapses to a plain string when exactly one column is
    picked — is defined once, here; :func:`column_mapping_ui` supplies the
    choices by rendering widgets.
    """
    mapping: dict[str, str | None] = {}
    for spec in field_specs:
        key = spec["key"]
        # When ``only_keys`` is given, handle just that subset (the wizard
        # renders fields in grouped, ordered steps).
        if only_keys is not None and key not in only_keys:
            continue
        default = proposed.get(key)
        # Resolved from auto-detection, never offered as a row.
        if key in _HIDDEN_MAPPING_KEYS:
            mapping[key] = default
            continue
        label = spec["label"] + (" *" if spec.get("required") else "")
        if spec.get("kind") == "box":
            fmt = picks.box_format(spec)
            # Always emit all eight box keys; only the active format's four
            # get a column, the rest stay None.
            mapping.update({box_key: None for box_key in _ALL_BOX_KEYS})
            for sub_key, sub_label in _BOX_SUBFIELDS[fmt]:
                # The four coordinates *are* the required Word box, so
                # each carries the `*` its parent does. A star on the group
                # heading alone would read as one optional-looking row
                # of four beneath a required title.
                sub_star = " *" if spec.get("required") else ""
                mapping[sub_key] = picks.pick(sub_key, sub_label + sub_star, None)
            continue
        if spec.get("multi"):
            chosen_cols = picks.multi(spec, default, label)
            if not chosen_cols:
                mapping[key] = None
            elif len(chosen_cols) == 1:
                mapping[key] = chosen_cols[0]
            else:
                mapping[key] = list(chosen_cols)
            continue
        mapping[key] = picks.pick(key, label, spec.get("help"))
        if mapping[key] and unit_key(key) in ALL_UNIT_KEYS:
            # A mapped time column's declared unit — None reads it from the
            # header — returned even when None, so clearing a saved one clears it.
            mapping[unit_key(key)] = picks.unit(key)
    return mapping


#: Set once the user has pressed **✅ Add dataset** on a wizard that still has a
#: required field unmapped. Until then a blank required field is simply *not
#: filled in yet* — colouring it red on arrival would paint a fresh upload with
#: errors before the user has done anything wrong.
ADD_ATTEMPTED_KEY = "_wizard_add_attempted"

#: The field's state is a **tint on the select itself**, not a dot and a
#: sentence beside it, which would be longer than the control it describes.
#: Low-alpha rgba so it tints whatever the active theme paints underneath
#: rather than assuming a light background. Only the two states that need
#: acting on are tinted: a mapping the user chose is simply *filled*. `user`
#: keeps its own name in `_field_state` — it is what moves a field **out** of
#: amber once someone picks — but has no colour of its own.
_FIELD_TINT = {
    "auto": "rgba(234, 179, 8, 0.16)",
    "missing": "rgba(239, 68, 68, 0.20)",
    # A numeric field mapped to a column that is mostly not numbers.
    "invalid": "rgba(239, 68, 68, 0.20)",
}


#: Fields the user has actually interacted with this session. Deliberately ONE
#: key, and deliberately *outside* the `col_map_` namespace:
#: `wizard._collect_column_mapping` sweeps every `col_map_*` key into the saved
#: config, so a per-field marker named that way would travel in users' configs
#: as if it were part of the mapping.
TOUCHED_FIELDS_KEY = "_mapping_touched_fields"


def _mark_field_touched(state_key: str) -> None:
    """Record that the user moved this field (the select's ``on_change``).

    What separates *auto-detected and left alone* from *the user chose this* —
    which are the same value, and different claims. Picking the detected column
    by hand is an approval, and should read as one.
    """
    st.session_state.setdefault(TOUCHED_FIELDS_KEY, set()).add(state_key)


class _FieldClaim(NamedTuple):
    """What one mapping row's state is decided from: the column chosen, the
    one detection proposed, and who has acted on the row."""

    chosen: object
    default: object
    is_required: bool
    attempted: bool
    touched: bool


def _field_state(claim: _FieldClaim, detected_label: str) -> tuple[str, str]:
    """``(state, hover)`` for one mapping row.

    ``state`` keys `_FIELD_TINT`: **user** they chose it, **auto** detection
    found it and nobody has touched it, **missing** it is required and still
    empty *after* an add was attempted (before that, empty is simply not filled
    in yet). ``""`` is the neutral, untinted row.

    Two rules, both about who decided:

    * **Choosing a value is an approval**, even when it is the value detection
      already proposed — so a touched field leaves amber. Amber means "nobody
      has looked at this yet", which stops being true the moment they pick.
    * **Clearing a detected field goes neutral**, not amber: the ✕ is a decision
      that this column is *not* the one, and leaving it amber would keep
      flagging a suggestion the user has just rejected. It stays red only when
      the field is required and an add has been attempted, because then it is
      genuinely blocking.

    ``hover`` is the ✨ icon's tooltip, and the only place the detected column
    name is written: inline, the name would run past the width of the control
    it annotates, and it is looked at once.
    """
    if claim.chosen in (None, NONE_OPTION):
        return _unmapped_field_state(claim, detected_label)
    return _mapped_field_state(claim, detected_label)


def _unmapped_field_state(claim: _FieldClaim, detected_label: str) -> tuple[str, str]:
    """`_field_state` for a row with no column."""
    if claim.is_required and claim.attempted:
        return "missing", "required — pick a column"
    if claim.default:
        return "", f"{detected_label} `{claim.default}` · not used"
    return "", ""


def _mapped_field_state(claim: _FieldClaim, detected_label: str) -> tuple[str, str]:
    """`_field_state` for a row holding a column."""
    chosen, default = claim.chosen, claim.default
    if claim.touched:
        if default and chosen != default:
            return "user", f"{detected_label} `{default}` · overridden"
        return "user", f"{detected_label} `{default}` · confirmed" if default else ""
    if default and chosen == default:
        return "auto", f"{detected_label} `{default}`"
    if default:
        return "user", f"{detected_label} `{default}` · overridden"
    return "user", ""


#: Marker key recording which table a stored mapping was made for.
#:
#: The prefix, not a suffix, and deliberately outside ``col_map_*``:
#: `wizard._collect_column_mapping` sweeps **every** `col_map_*` key that does not
#: end in `_upload` into the saved config, so a marker named
#: ``col_map_fix__mapped_columns`` would travel in one — come back from JSON as a
#: *list* rather than the tuple it was written as, never compare equal to the
#: signature again, and so clear the mapping on the first run after every
#: restore. It describes this session's widget state, not the mapping, and has
#: no business in a file that opens on another machine.
def _mapped_columns_key(state_key_prefix: str) -> str:
    """Session key holding the ``(dataset, columns)`` ``state_key_prefix`` maps."""
    return f"_mapped_columns_{state_key_prefix}"


def upload_file_ids(prefix: str) -> tuple[Any, ...]:
    """The current upload, including a replacement sent with a picker edit."""
    files = st.session_state.get(f"{prefix}_upload") or ()
    uploads = files if isinstance(files, (list, tuple)) else (files,)
    return tuple(getattr(f, "file_id", None) for f in uploads)


def mapping_editor(prefix: str) -> ModelMenu:
    """Scope a column picker to the table and files it was drawn for."""
    return ModelMenu(
        owner=lambda: (
            *dataset_owner(_mapped_columns_key(prefix)),
            upload_file_ids(prefix),
        )
    )


def claim_mapping(state_key_prefix: str, dataset: object) -> None:
    """Record that ``state_key_prefix``'s keys now describe ``dataset``.

    For a writer that seeds mapping keys for a table nobody has read yet — the
    wizard starting a fresh dataset, a setup restored into it. The columns are
    left unknown, so that dataset's first sighting counts as the *same* dataset
    (the stale-only rule of :func:`forget_mapping_for_other_table` keeps every
    pick its table can honour), while any other dataset that meets the keys
    first — the demo, after ✕ Cancel — drops them. Without it the marker would
    still name whatever those keys used to
    describe, and the new table would clear exactly what was just restored.
    """
    st.session_state[_mapped_columns_key(state_key_prefix)] = (dataset, None)


def _mapping_state_keys(
    state_key_prefix: str, field_specs: list[dict[str, Any]]
) -> list[str]:
    """Every session key the mapping widgets for ``field_specs`` write."""
    keys: list[str] = []
    for spec in field_specs:
        if spec.get("kind") == "box":
            keys.append(f"{state_key_prefix}_box_format")
            keys.extend(f"{state_key_prefix}_{box_key}" for box_key in _ALL_BOX_KEYS)
            continue
        keys.append(f"{state_key_prefix}_{spec['key']}")
        if unit_key(spec["key"]) in ALL_UNIT_KEYS:
            keys.append(f"{state_key_prefix}_{unit_key(spec['key'])}")
    return keys


def forget_mapping_for_other_table(
    df: pd.DataFrame,
    state_key_prefix: str,
    field_specs: list[dict[str, Any]],
    *,
    dataset: object = None,
) -> None:
    """Drop a stored mapping that was made for a *different* table.

    A mapping widget owns its key once it has rendered, and a key that exists
    beats the ``index=`` computed from auto-detection — that is what makes a
    user's override stick. But the app switches data sources in place, so the
    same keys outlive the table they describe: a field left at ``(none)`` for
    one table would stay ``(none)`` on the next even though auto-detection found
    the column there, and the user would have to set a field the app had already
    detected.

    The discriminator is the **column universe**, not the data: a new file with
    the same headers is the case where keeping the mapping is the whole point,
    while different headers mean this mapping was never about this table. The
    first sighting of a prefix only *records* the signature — it must not clear,
    or it would wipe the ``col_map_*`` keys a deep link or a restored config
    seeds before any widget renders (``url_state._seed_column_mapping``).

    Even then it clears only what has gone stale — a pick naming a column the new
    table still has survives. That is not tidiness: the wizard *grows* its own
    frame mid-flow (``_wizard_filename_derive`` appends ``file_part_N``), so a
    signature change is routine there and dropping the whole mapping would reset
    steps the user had already filled in. What gets cleared is a field left at
    ``(none)`` or pointing at a column that is gone — in both cases there is no
    user choice to lose, and auto-detection deserves another go.

    **The column universe alone is not the table.** Two datasets that
    share an AOI file have identical headers by construction, so under a
    columns-only signature the second would silently inherit every pick made for
    the first — with nothing cleared or said, because every pick still names
    a real column. ``dataset`` is the caller's identity for the data the
    mapping describes (the source key on the 🗂️ Data page, the add-dataset
    wizard's own), and a change of dataset drops **every** pick, however valid
    it still looks: a choice made for one dataset is not a choice for another.
    The same-dataset rules above still apply, so the wizard growing its own
    frame keeps what was filled in. A caller seeding keys *for* a dataset whose
    table has not been read yet stamps it first with :func:`claim_mapping`.
    """
    columns_seen = tuple(str(column) for column in df.columns)
    signature = (dataset, columns_seen)
    marker = _mapped_columns_key(state_key_prefix)
    previous = st.session_state.get(marker)
    st.session_state[marker] = signature
    if not (isinstance(previous, tuple) and len(previous) == 2):
        return  # first sighting: record only
    if previous == signature:
        return
    keys = _mapping_state_keys(state_key_prefix, field_specs)
    if previous[0] != dataset:
        for key in keys:
            st.session_state.pop(key, None)
            st.session_state.get(TOUCHED_FIELDS_KEY, set()).discard(key)
        # The stashed upload header is the other dataset's file too, and
        # `_mapping_options` offers it ahead of this table's own columns: left
        # behind, it would blank every pick this table's columns could honour.
        st.session_state.pop(f"{state_key_prefix}_header", None)
        return
    columns = set(columns_seen)
    for key in keys:
        stored = st.session_state.get(key)
        if isinstance(stored, str) and stored != NONE_OPTION and stored in columns:
            continue
        # A declared unit goes with its column: kept while that column is.
        if (
            key.endswith(UNIT_SUFFIX)
            and stored in TIME_UNITS
            and str(st.session_state.get(key.removesuffix(UNIT_SUFFIX))) in columns
        ):
            continue
        # The multi-capable Trial ID. Keep a composite whose every component
        # survived; a partial one is not a mapping the user can have meant.
        if (
            isinstance(stored, (list, tuple))
            and stored
            and all(column in columns for column in stored)
        ):
            continue
        # The box *format* is a property of the table (which four columns it
        # has), not a preference, so it is re-derived from the new proposal.
        st.session_state.pop(key, None)
        # The approval goes with the answer it approved: a field
        # re-proposed for a different table has not been confirmed by anyone.
        st.session_state.get(TOUCHED_FIELDS_KEY, set()).discard(key)


def _mapping_options(df: pd.DataFrame, state_key_prefix: str) -> list[Any]:
    """The columns a mapping field may name.

    The file's full header, not `df.columns`: the planned read narrows `df` to
    only the columns it decided to *parse* (auto-detect + the optional-field
    registry + whatever a `col_map_*` key already names, session-wide), so a
    column nobody has named yet is never in it. And since those `col_map_*`
    keys have no dataset scoping, re-uploading the same file for a *second*
    dataset would narrow the read to exactly what was kept last time, as if the
    picker *remembered* which fields to hide. `uploads.read_uploaded_frame` stashes
    the file's real header the moment it reads it, independent of what the plan
    parsed. Empty outside an upload context (the 🗂️ Data page's remap editor has
    no raw file to ask, and offers only what survived the original import by
    design) — fall back to the parsed frame there.
    """
    full_header = st.session_state.get(f"{state_key_prefix}_header")
    return list(full_header) if full_header else user_columns(df)


#: A time unit's name, by its milliseconds per unit (`data.time_unit_ms`).
_TIME_UNIT_NAMES = {
    1000.0: "seconds",
    1.0: "milliseconds",
    1e-3: "microseconds",
    1e-6: "nanoseconds",
}


#: A time column's unit choices: ``None`` reads it from the header.
_UNIT_OPTIONS: tuple[str | None, ...] = (None, *TIME_UNITS)


def _seed_unit_key(state_key: str, default: object) -> None:
    """:func:`_seed_select_key` for a time unit, whose stored spelling may be
    upper case (`"S"`), which every reader takes as its lower-case unit."""
    if default:
        default = str(default).lower()
    stored = st.session_state.get(state_key)
    if isinstance(stored, str) and stored.lower() != stored:
        st.session_state[state_key] = stored.lower()
    _seed_select_key(state_key, default, list(_UNIT_OPTIONS))


def _seed_select_key(state_key: str, default: object, options: list[Any]) -> None:
    """Settle one single-column field's key before it is read.

    Absent key -> seed from auto-detection. Present but holding something this
    table cannot offer -> blank it: that is an old `"(none)"` from a saved
    config, or a column a new upload does not have, and Streamlit raises on a
    stored value outside `options`. Present and already None -> left alone,
    because that is the user having cleared it on purpose.
    """
    if state_key in st.session_state:
        stored = st.session_state[state_key]
        if stored is not None and stored not in options:
            st.session_state[state_key] = None
    else:
        st.session_state[state_key] = default if default in options else None


def _seed_box_format_key(fmt_key: str, proposed: dict[str, Any]) -> None:
    """Seed the word box's format via session state (no `index=`), so it
    survives reruns and never fights a default arg.

    A stored value that is not a format (a hand-edited or older cache) is
    reset to the first, as the format radio itself resets one."""
    if fmt_key not in st.session_state:
        st.session_state[fmt_key] = _default_box_format(proposed)
    elif st.session_state[fmt_key] not in _BOX_SUBFIELDS:
        st.session_state[fmt_key] = next(iter(_BOX_SUBFIELDS))


def _seed_multi_key(state_key: str, default: object, df: pd.DataFrame) -> list[str]:
    """Settle a multi-column field's key; returns the auto-detected columns.

    A source may *declare* a composite id (PoTeC's reader + text). Seeded via
    session state instead of `default=` so the stale-column reset below never
    fights a default arg. A new upload changes the column universe — silently
    keeping stale picks would leave the field empty (`_seed_select_key` blanks
    a stale value itself; a multiselect would not), so unknown columns are
    dropped, falling back to the auto-proposal when nothing survives.
    """
    parts = default if isinstance(default, (list, tuple)) else [default]
    proposed_default = [c for c in parts if c is not None and c in df.columns]
    stored = st.session_state.get(state_key)
    if stored is None:
        st.session_state[state_key] = proposed_default
    else:
        valid = [c for c in stored if c in df.columns]
        if len(valid) != len(stored):
            st.session_state[state_key] = valid or proposed_default
    return proposed_default


def column_mapping_from_state(
    df: pd.DataFrame,
    state_key_prefix: str,
    field_specs: list[dict[str, Any]],
    proposed: dict[str, str | None],
    *,
    dataset: object = None,
) -> dict[str, str | None]:
    """The mapping :func:`column_mapping_ui` returns, without drawing it.

    For a run where the panels are not on screen. The keys are settled exactly
    as the widgets settle them (the same seeding, the same stale-pick clearing,
    the same dataset scoping), so opening the panels later shows what this
    returned, and a mapping made in the panels keeps applying while they are
    closed because the panels edit the same plain session values.
    """
    forget_mapping_for_other_table(df, state_key_prefix, field_specs, dataset=dataset)
    options = _mapping_options(df, state_key_prefix)

    def _pick(field_key: str, _label: str, _help: str | None) -> str | None:
        state_key = f"{state_key_prefix}_{field_key}"
        _seed_select_key(state_key, proposed.get(field_key), options)
        chosen = st.session_state[state_key]
        return None if chosen in (None, NONE_OPTION) else chosen

    def _pick_box_format(_spec: dict[str, Any]) -> str:
        fmt_key = f"{state_key_prefix}_box_format"
        _seed_box_format_key(fmt_key, proposed)
        return st.session_state[fmt_key]

    def _pick_multi(spec: dict[str, Any], default: object, _label: str) -> list[str]:
        state_key = f"{state_key_prefix}_{spec['key']}"
        _seed_multi_key(state_key, default, df)
        return list(st.session_state[state_key])

    def _pick_unit(field_key: str) -> str | None:
        state_key = f"{state_key_prefix}_{unit_key(field_key)}"
        _seed_unit_key(state_key, proposed.get(unit_key(field_key)))
        unit = st.session_state[state_key]
        return unit if isinstance(unit, str) else None

    return _assemble_mapping(
        field_specs,
        proposed,
        None,
        _Picks(_pick, _pick_box_format, _pick_multi, _pick_unit),
    )


def column_mapping_in_state(
    state_key_prefix: str,
    field_specs: list[dict[str, Any]],
    proposed: dict[str, str | None],
) -> dict[str, str | None]:
    """The mapping :func:`column_mapping_ui` returns for the keys as they
    stand, read before the panels draw: a field not drawn yet holds
    ``proposed``. Nothing is seeded, so the panels drawn after it still settle
    their keys themselves."""
    session = st.session_state

    def _pick(field_key: str, _label: str, _help: str | None) -> str | None:
        chosen = session.get(f"{state_key_prefix}_{field_key}", proposed.get(field_key))
        return None if chosen in (None, NONE_OPTION, "") else chosen

    def _pick_box_format(_spec: dict[str, Any]) -> str:
        chosen = session.get(f"{state_key_prefix}_box_format")
        return chosen if chosen in _BOX_SUBFIELDS else _default_box_format(proposed)

    def _pick_multi(spec: dict[str, Any], default: object, _label: str) -> list[str]:
        chosen = session.get(f"{state_key_prefix}_{spec['key']}", default)
        parts = chosen if isinstance(chosen, (list, tuple)) else [chosen]
        return [c for c in parts if c not in (None, NONE_OPTION, "")]

    def _pick_unit(field_key: str) -> str | None:
        key = unit_key(field_key)
        chosen = session.get(f"{state_key_prefix}_{key}", proposed.get(key))
        unit = str(chosen).lower() if chosen else None
        return unit if unit in _UNIT_OPTIONS else None

    return _assemble_mapping(
        field_specs,
        proposed,
        None,
        _Picks(_pick, _pick_box_format, _pick_multi, _pick_unit),
    )


class MappingForm(TypedDict, total=False):
    """The keywords of :func:`column_mapping_ui` after the frame."""

    table_label: Required[str]
    #: Prefix of every session key the form writes.
    state_key_prefix: Required[str]
    field_specs: Required[list[dict[str, Any]]]
    #: Auto-detection's pick per field (or, when editing, the saved mapping).
    proposed: Required[dict[str, str | None]]
    #: Open the expander when there are ``problems`` (default on).
    expand_on_problem: bool
    #: What blocks this table, said above the fields.
    problems: list[str] | None
    container: DeltaGenerator | None
    #: Draw inside an expander (default on).
    use_expander: bool
    #: Draw just these fields, in the caller's own grouping.
    only_keys: list[str] | None
    #: Draw the form's title and lead-in (default on).
    header: bool
    #: What the ✨ hover calls the proposed column (default "auto-detected").
    detected_label: str
    columns_per_row: int
    stack_labels: bool | None
    dataset: object
    #: Display names for the offered columns.
    option_labels: dict[str, Any] | None
    box_format_lock: str | None


_MAPPING_FORM_REQUIRED = ("table_label", "state_key_prefix", "field_specs", "proposed")

#: What each word-box sub-field holds, for the note under an empty one.
_BOX_COORDINATE = {
    "x": "horizontal position",
    "y": "vertical position",
    "width": "width",
    "height": "height",
    "left": "left edge",
    "right": "right edge",
    "top": "top edge",
    "bottom": "bottom edge",
}


def column_mapping_ui(
    df: pd.DataFrame, **form: Unpack[MappingForm]
) -> dict[str, str | None]:
    """Render a column-mapping expander letting users override the inferred mapping.

    Renders into ``container`` — the 🗂️ Data page's mapping slot, or the setup
    wizard's own step. With no container it renders inline, wherever the caller
    already is.

    Returns a mapping {field_key: column_name_or_None}. Fields marked
    ``multi: True`` (Trial ID) render as a multiselect: picking several columns
    yields a list, meaning "build this ID on the fly by joining the columns'
    values" (see ``data.trial_id_series``); a single pick stays a plain string.
    A field marked ``kind: "box"`` (the word box) renders a coordinate-format
    radio plus the four sub-fields for that format, and expands into all eight
    box keys (the four inactive ones set to None) so the returned schema keeps
    its fixed shape.

    ``columns_per_row`` packs several fields onto one line, so a mapping fits
    on a screen and can be checked against itself. The default of 1 is the
    🗂️ Data page's editor: one field per row.

    ``stack_labels`` picks the row shape: label *above* the control (the wizard)
    or ``label | field`` beside it (the Data page). It defaults to
    ``columns_per_row > 1``, which is right for both of those — but a caller
    that renders **one** field into a cell of a row it built itself still wants
    the stacked shape; inferred from the field count, that field's title would
    sit beside it while every neighbour has its title above.

    ``dataset`` names the data this mapping is for, so picks made for one
    dataset never carry into another with the same headers — see
    :func:`forget_mapping_for_other_table`.

    ``box_format_lock`` is the reason the word box can only be *Origin + size*
    here — ✏️ Edit dataset's stored Words table, whose edges were turned into
    a width and a height when it was added. The format radio is then drawn
    disabled with the reason beneath it, and the box maps as origin + size
    whatever it holds; its stored value is never rewritten.
    """
    check_keywords(form, MappingForm, _MAPPING_FORM_REQUIRED, "column_mapping_ui")
    return _MappingFormRun(df, form).render()


def _required_mapping_keys(field_specs: list[dict[str, Any]]) -> set[str]:
    """The fields that *must* be filled, for the row colour.

    A `kind="box"` spec is required under its own key ("box"), but what the
    user actually fills are its four coordinate sub-fields — which are not in
    `field_specs` at all, so without them here `_field_state` would see them as
    optional and leave them neutral after a failed add. Only the active
    format's four ever render, so naming all eight is safe and needs no format
    resolution.
    """
    required = {str(spec["key"]) for spec in field_specs if spec.get("required")}
    if any(spec.get("kind") == "box" and spec.get("required") for spec in field_specs):
        required.update(_ALL_BOX_KEYS)
    return required


def _stacked_head(
    cell: DeltaGenerator, field_label: str, help_text: str | None
) -> DeltaGenerator:
    """A grid cell's title line; returns the flag slot beside the title."""
    head = cell.container()
    label_col, flag_col = head.columns(
        _GRID_LABEL_W, gap=None, vertical_alignment="center"
    )
    row_label(label_col, field_label, help_text)
    return flag_col


def _duration_samples(
    field_col: DeltaGenerator, df: pd.DataFrame, column: str, declared: str | None
) -> None:
    """A couple of the duration column's values, read as milliseconds."""
    samples = (
        time_value_preview(df, column, declared, limit=2)
        if declared
        else mapping_value_preview(
            df, "duration", column, limit=2, show_time_input=True
        )
    )
    if samples:
        field_col.caption(samples)


class _MappingFormRun:
    """One draw of :func:`column_mapping_ui`.

    Holds the form's settings and what its rows fill in as they render: the
    hosts the field groups draw into, the grid cursors, each time field's
    declared unit, and the cells to tint.
    """

    def __init__(self, df: pd.DataFrame, form: MappingForm) -> None:
        self.df = df
        self.form = form
        self.prefix = form["state_key_prefix"]
        self.field_specs = form["field_specs"]
        self.proposed = form["proposed"]
        self.detected_label = form.get("detected_label", "auto-detected")
        self.option_labels = form.get("option_labels")
        self.columns_per_row = form.get("columns_per_row", 1)
        forget_mapping_for_other_table(
            df, self.prefix, self.field_specs, dataset=form.get("dataset")
        )
        self.options = _mapping_options(df, self.prefix)
        # ✏️ Edit dataset offers the stored *canonical* columns; the caller
        # passes the dataset's own names for them. The values stay canonical.
        self.labels = {
            column: (self.option_labels or {}).get(column, column)
            for column in self.options
        }
        self.vocabulary = tuple(self.labels.items())
        self.editor = mapping_editor(self.prefix)
        # Field colour: which rows *must* be filled, and whether the user has
        # already tried to add the dataset (before that, empty is not an error).
        self.required_keys = _required_mapping_keys(self.field_specs)
        self.add_attempted = bool(st.session_state.get(ADD_ATTEMPTED_KEY))
        # Only the Words table has a word box; its x / y are a box's corner.
        self.words_table = any(spec.get("kind") == "box" for spec in self.field_specs)
        stack_labels = form.get("stack_labels")
        self.stacked = (
            self.columns_per_row > 1 if stack_labels is None else stack_labels
        )
        #: state -> the keyed cells in that state, filled as rows render and
        #: emitted as ONE <style> block at the end. Per-row style tags would be
        #: one extra element per field on a page whose whole problem is length.
        self.tint_cells: dict[str, list[str]] = {}
        #: Each time field's declared unit, picked under its column (`_time_unit`).
        self.units: dict[str, str | None] = {}
        # Every row is `label | field`, and the multipart fields and the reading
        # measures sit in groups of their own after the ordinary rows: they are
        # all optional, and meaningless for most datasets. The groups are
        # skipped when the caller asks for a subset (`only_keys`) — that is the
        # wizard, which already groups these fields into its own ordered steps.
        self.group_advanced = form.get("only_keys") is None
        self.hosts: dict[str, DeltaGenerator] = {}
        #: Grid cursor for `columns_per_row > 1`: the current row's columns and
        #: how many of them are used. Reset whenever the host changes, so the
        #: Advanced group never continues a row started by the main one.
        self.grid_cols: Sequence[DeltaGenerator] = []
        self.grid_used = 0
        self.grid_host: DeltaGenerator | None = None
        #: The word box's own row. Reserved by `box_format` and drained by the
        #: four sub-field picks that follow it — a separate cursor from the
        #: grid, because the box is *one* top-level spec that expands into
        #: four, so it cannot borrow the group's `columns_per_row` without
        #: pulling the format radio into a cell meant for a select.
        self.box_cells: list[DeltaGenerator] = []
        self.box_used = 0

    def render(self) -> dict[str, str | None]:
        """Draw the form; return the mapping it holds."""
        form = self.form
        problems = form.get("problems")
        use_expander = form.get("use_expander", True)
        header = form.get("header", True)
        container = form.get("container")
        host = container if container is not None else st.container()
        # Render inside an expander by default; ``use_expander=False`` renders
        # inline, for a caller that already sits in an expander (the collapsed
        # wizard panel) — Streamlit does not nest them.
        section = (
            host.expander(
                f"Column mapping — {form['table_label']}",
                expanded=bool(form.get("expand_on_problem", True) and problems),
            )
            if use_expander
            else host.container()
        )
        with section:
            if not use_expander and header:
                st.markdown(f"**Column mapping — {form['table_label']}**")
            if header:
                st.caption(
                    "Suggested from your file's column names. Check the "
                    "suggestions and change any that need correcting."
                )
            if problems:
                st.warning(
                    "Fix these before the app can use this table: "
                    + "; ".join(problems)
                )
            self._reserve_hosts()
            mapping = _assemble_mapping(
                self.field_specs,
                self.proposed,
                form.get("only_keys"),
                _Picks(
                    self.pick,
                    self.box_format,
                    self.multi,
                    lambda field_key: self.units.get(unit_key(field_key)),
                ),
            )
            _emit_field_tints(self.tint_cells)
        return mapping

    def _reserve_hosts(self) -> None:
        """The main rows' host, then the measures and advanced groups'.

        The hosts are reserved up front, so the two groups sit *after* every
        ordinary row no matter where its fields fall in the spec order
        (Streamlit lays containers out in creation order, and
        `_assemble_mapping` interleaves them).
        """
        self.hosts["main"] = st.container()
        measures_slot = st.container()
        advanced_slot = st.container()
        keys = {spec["key"] for spec in self.field_specs}
        if self.group_advanced and keys & _MEASURE_MAPPING_KEYS:
            self.hosts["measures"] = measures_slot.expander(
                f"{ICONS['settings']} Reading measures",
                expanded=any(self.proposed.get(key) for key in _MEASURE_MAPPING_KEYS),
            )
            self.hosts["measures"].caption(
                "Reading measures from your interest-area report (FFD, TFD, …). "
                "Corpus Analysis uses these values; the app does not compute them."
            )
        if self.group_advanced and keys & _ADVANCED_MAPPING_KEYS:
            # Open when the dataset actually uses one of them, so a multipart
            # corpus does not hide its screen mapping behind a fold.
            in_use = any(self._mapped(key) for key in _ADVANCED_MAPPING_KEYS)
            self.hosts["advanced"] = advanced_slot.expander(
                f"{ICONS['settings']} Screens & AOI blocks — advanced",
                expanded=bool(in_use),
            )
            self.hosts["advanced"].caption(
                "Only for trials that span several screens, or word boxes "
                "numbered in blocks. Leave empty otherwise."
            )

    def _mapped(self, key: str) -> bool:
        """Whether an advanced field is proposed or already holds a column."""
        # `NONE_OPTION` is the literal string the selectbox holds for "not
        # mapped" — truthy, so a bare `or` would keep the group open forever
        # once the widgets had rendered once.
        stored = st.session_state.get(f"{self.prefix}_{key}")
        if stored in (None, NONE_OPTION, ""):
            stored = None
        return bool(self.proposed.get(key) or stored)

    def _host_for(self, field_key: str) -> DeltaGenerator:
        """The container a field's row renders into (main, or Advanced)."""
        if self.group_advanced and field_key in _ADVANCED_MAPPING_KEYS:
            return self.hosts.get("advanced") or self.hosts["main"]
        if self.group_advanced and field_key in _MEASURE_MAPPING_KEYS:
            return self.hosts.get("measures") or self.hosts["main"]
        return self.hosts["main"]

    def _grid_cell(self, host: DeltaGenerator) -> DeltaGenerator:
        """The next free cell in a `columns_per_row`-wide grid."""
        if self.grid_host is not host or self.grid_used >= self.columns_per_row:
            self.grid_cols = host.columns(self.columns_per_row, gap=LABEL_GAP)
            self.grid_used = 0
            self.grid_host = host
        cell = self.grid_cols[self.grid_used]
        self.grid_used += 1
        return cell

    def _row(
        self, field_key: str, field_label: str, help_text: str | None
    ) -> tuple[DeltaGenerator, DeltaGenerator]:
        """Where one field's control and its ✨ flag render.

        Two shapes. **One per row** (the default, and what the 🗂️ Data page's
        editor uses) is the `label | field | note` triple: the flag rides
        beside the control instead of under it, so a row is one line tall.

        **`columns_per_row > 1`** stacks label-over-field inside a
        grid cell instead, because four `label | field` pairs side by side would
        leave nothing but a sliver for each select. The label row reserves its
        own flag column *before* the select renders — the flag depends on the
        value the select returns, and a Streamlit container can be filled after
        later elements are written, which is what makes the order work.
        """
        host = self._host_for(field_key)
        if field_key in _ALL_BOX_KEYS and self.box_used < len(self.box_cells):
            # A box sub-field takes the next cell of the row the box reserved,
            # so the four sit side by side under one heading.
            cell = self.box_cells[self.box_used]
            self.box_used += 1
            return cell, _stacked_head(cell, field_label, help_text)
        if self.stacked:
            # Label over field. Each cell writes its title first and
            # its select second, so across the row the titles line up on one
            # line and the controls on the next — and the select gets the cell's
            # full width instead of splitting it with the label, which is what
            # keeps a long column name legible.
            #
            # `host` itself is the cell when the caller supplied one (a single
            # field dropped into a row it laid out); only a multi-field group
            # cuts its own grid.
            cell = (
                self._grid_cell(host) if self.columns_per_row > 1 else host.container()
            )
            return cell, _stacked_head(cell, field_label, help_text)
        label_col, field_col, note_col = host.columns(
            _MAPPING_ROW_W, gap=LABEL_GAP, vertical_alignment="center"
        )
        row_label(label_col, field_label, help_text)
        return field_col, note_col

    def _time_unit(
        self, field_col: DeltaGenerator, field_key: str, column: str
    ) -> str | None:
        """The unit picked for a time column: ``None`` reads it from the
        header (or the vendor's documented unit), the default."""
        state_key = f"{self.prefix}_{unit_key(field_key)}"
        _seed_unit_key(state_key, self.proposed.get(unit_key(field_key)))
        detected = _TIME_UNIT_NAMES.get(time_unit_ms(column), "milliseconds")
        return self.editor.draw(
            field_col.selectbox,
            "Unit",
            options=list(_UNIT_OPTIONS),
            format_func=lambda unit: (
                f"In {detected} (from the header)"
                if unit is None
                else f"In {TIME_UNITS[unit]}"
            ),
            key=state_key,
            help="The unit this column's times are in. They are read in "
            "milliseconds. By default the unit comes from the header, such as "
            "`dur [s]`, or the tracker's documented unit; otherwise milliseconds.",
            label_visibility="collapsed",
        )

    def pick(
        self, field_key: str, field_label: str, help_text: str | None
    ) -> str | None:
        """One single-column field: its select, notes and ✨ flag."""
        field_col, note_col = self._row(field_key, field_label, help_text)
        # The select goes in its own keyed container so the state tint has
        # something to attach to: Streamlit stamps `.st-key-<key>` on it, and
        # the one <style> block emitted at the end of this mapping lists the
        # cells per state (see `tint_cells`).
        cell_key = f"{self.prefix}_{field_key}_cell"
        field_col = field_col.container(key=cell_key)
        state_key = f"{self.prefix}_{field_key}"
        # The value lives in the KEY and `index` is always None, which
        # is precisely what turns Streamlit's own clear (✕) on — its selectbox
        # sets `clearable=(index is None)`. So the empty state is a real `None`
        # rather than a `"(none)"` sentinel option, and the ✕ sits *inside*
        # the control instead of beside it.
        _seed_select_key(state_key, self.proposed.get(field_key), self.options)
        selected = self.editor.draw(
            field_col.selectbox,
            field_label,
            options=self.options,
            format_func=self.labels.__getitem__,
            vocabulary=self.vocabulary,
            index=None,
            placeholder=_UNMAPPED_PLACEHOLDER,
            key=state_key,
            help=help_text,
            label_visibility="collapsed",
            # Marks the field as *decided by a person*, which is what takes it
            # out of amber even when the value is identical.
            on_change=partial(_mark_field_touched, state_key),
        )
        # A mapping can only reference a column offered by this table's header.
        chosen = selected if selected in self.labels else None
        state, hover = self._flag_state(field_key, chosen, state_key)
        # A numeric field mapped to a column of words is the one mapping
        # mistake that still loads: say so at the field, in red, as well as
        # above ✅ Add dataset.
        wrong_column = wrong_column_caption(
            self.df, field_key, chosen, fixations=not self.words_table
        )
        declared = self._field_notes(field_col, field_key, chosen)
        if wrong_column:
            state = "invalid"
            field_col.caption(f"{ICONS['warning']} {wrong_column}")
        if state:
            self.tint_cells.setdefault(state, []).append(cell_key)
        # The ✨ is a **button** while the row is amber, and pressing it
        # is the approval the select cannot report.
        #
        # Re-picking the value a select already holds fires no `on_change`:
        # Streamlit dedupes it in the frontend and does not even rerun (verified
        # in a browser, not inferred). The value lives in the
        # widget key with `index=None` — which is what makes the ✕ clear work —
        # so the detected column *is* the widget's value, and confirming it by
        # hand is invisible to Python by construction. A one-click confirm in
        # the space the flag already occupies is the only honest way to say "I
        # chose this" for that case.
        _render_field_flag(
            note_col,
            _FieldFlag(
                state=state,
                hover=hover,
                preview=value_preview_tip(self.df, field_key, chosen, declared),
                confirm_label=f"Confirm the detected {field_label} column",
                confirm_help=f"{hover}. Click to confirm this column and clear "
                "the mark.",
                cell_key=cell_key,
                state_key=state_key,
            ),
        )
        # `NONE_OPTION` is still tolerated on the way out: a config restored
        # before this run could have seeded it.
        return None if chosen in (None, NONE_OPTION) else chosen

    def _flag_state(
        self, field_key: str, chosen: str | None, state_key: str
    ) -> tuple[str, str]:
        """`_field_state` for one select, its hover naming the user's column.

        Surfaces what auto-detection found for this field, flags when the user
        has overridden it, and carries the row's colour so its state is
        readable without parsing the sentence. `(none)` gets its own wording,
        so a field detection found but the widget is not using does not read
        like one it is.
        """
        default = self.proposed.get(field_key)
        claim = _FieldClaim(
            chosen=chosen,
            default=default if default in self.df.columns else None,
            is_required=field_key in self.required_keys,
            attempted=self.add_attempted,
            touched=state_key in st.session_state.get(TOUCHED_FIELDS_KEY, ()),
        )
        state, hover = _field_state(claim, self.detected_label)
        if self.option_labels and default and hover:
            # "currently mapped `duration_ms`" names the user's column.
            hover = hover.replace(
                f"`{default}`", f"`{self.option_labels.get(default, default)}`"
            )
        return state, hover

    def _field_notes(
        self, field_col: DeltaGenerator, field_key: str, chosen: str | None
    ) -> str | None:
        """What a select draws under itself; returns a time column's unit."""
        if self.words_table and field_key in _ALL_BOX_KEYS and not chosen:
            field_col.caption(
                f"Choose the {_BOX_COORDINATE[field_key]} column for the Words table."
            )
        declared = None
        if chosen and unit_key(field_key) in ALL_UNIT_KEYS:
            declared = self._time_unit(field_col, field_key, chosen)
            self.units[unit_key(field_key)] = declared
        if field_key == "duration" and chosen:
            _duration_samples(field_col, self.df, chosen, declared)
        return declared

    def box_format(self, spec: dict[str, Any]) -> str:
        """The box's heading, its format radio, and the row its four
        sub-fields will render into.

        The description sits on the heading's hover, like every other
        explanation on this page, and the row is reserved *here*
        because `_assemble_mapping` calls this immediately before picking
        the four sub-fields — so by the time they ask `_row` for a cell,
        there is one waiting.
        """
        fmt_key = f"{self.prefix}_box_format"
        _seed_box_format_key(fmt_key, self.proposed)
        box_host = self.hosts["main"]
        # Title, format radio and the four coordinate selects on **one**
        # line: stacked, they would cost three lines for one field, and the
        # radio would look like a heading for the row beneath rather than
        # the switch that chooses what it holds.
        #
        # The row can be sized before the radio returns because every format
        # in `_BOX_SUBFIELDS` has exactly four sub-fields; only their
        # *names* differ. `_BOX_ROW_W` gives the head enough room for
        # "Word box *" plus both radio options on one line.
        head = box_host
        if self.stacked:
            cells = box_host.columns(_BOX_ROW_W, gap=LABEL_GAP)
            head = cells[0]
            self.box_cells = list(cells[1:])
            self.box_used = 0
        _box_title(head, spec)
        # `st.radio` cannot disable one option, so a locked format
        # disables the whole radio and says why under it.
        lock = self.form.get("box_format_lock")
        chosen = self.editor.draw(
            head.radio,
            "Coordinate format",
            options=list(_BOX_SUBFIELDS),
            key=fmt_key,
            horizontal=True,
            label_visibility="collapsed",
            disabled=lock is not None,
            help=lock,
        )
        if lock is not None:
            head.caption(lock)
            return BOX_FORMAT_ORIGIN
        # A radio with options and no ``index=None`` always has one chosen.
        assert chosen is not None
        return chosen

    def multi(self, spec: dict[str, Any], default: object, label: str) -> list[str]:
        """One multi-column field (an id built from several columns)."""
        state_key = f"{self.prefix}_{spec['key']}"
        proposed_default = _seed_multi_key(state_key, default, self.df)
        field_col, note_col = self._row(spec["key"], label, spec.get("help"))
        # A keyed cell, like `pick`'s, so `_emit_field_tints`
        # has something to colour when this required field is left empty.
        cell_key = f"{self.prefix}_{spec['key']}_cell"
        field_col = field_col.container(key=cell_key)
        chosen_cols = self.editor.draw(
            field_col.multiselect,
            label,
            # The same widened list `pick` uses (`self.options`), not
            # `df.columns` again: Trial ID is the one field every dataset
            # composes, and it is a `multi: True` field precisely so several
            # raw columns can be joined into one id — the composable columns
            # are exactly the ones a narrowed parse is most likely to have
            # left out.
            options=self.options,
            format_func=self.labels.__getitem__,
            vocabulary=self.vocabulary,
            key=state_key,
            help=spec.get("help"),
            label_visibility="collapsed",
            select_all=False,  # an id is a few columns, never all
            on_change=partial(_mark_field_touched, state_key),
        )
        # The same amber / ✨-confirm / red rule the selects get
        # (red when required and empty after an add was attempted).
        state = multi_field_flag(
            note_col,
            state_key=state_key,
            cell_key=cell_key,
            chosen=list(chosen_cols),
            default=proposed_default,
            required=spec["key"] in self.required_keys,
            detected_label=self.detected_label,
            preview=value_preview_tip(self.df, spec["key"], list(chosen_cols)),
        )
        if state:
            self.tint_cells.setdefault(state, []).append(cell_key)
        return list(chosen_cols)


def _box_title(head: DeltaGenerator, spec: dict[str, Any]) -> None:
    """The word box's heading, its description on hover."""
    star = " *" if spec.get("required") else ""
    title = html.escape(plain(spec["label"]) + star)
    if spec.get("help"):
        tip = tooltip(spec["label"], spec["help"])
        head.markdown(
            f'<div class="sps-box-title"><span class="sps-fhelp" '
            f'data-tip="{tip}" aria-label="{tip}">{title}</span></div>',
            unsafe_allow_html=True,
        )
    else:
        head.markdown(
            f'<div class="sps-box-title">{title}</div>',
            unsafe_allow_html=True,
        )


class MultiFieldFlag(TypedDict, total=False):
    """The keywords of :func:`multi_field_flag` after its host."""

    #: The multiselect's session key, which a confirm marks touched.
    state_key: Required[str]
    #: The key of the cell the multiselect sits in, which the tint targets.
    cell_key: Required[str]
    chosen: Required[list[Any]]
    #: The columns detection proposed.
    default: Required[list[Any]]
    required: Required[bool]
    detected_label: str
    #: The picked columns' value preview (`value_preview_tip`).
    preview: str


_MULTI_FIELD_FLAG_REQUIRED = ("state_key", "cell_key", "chosen", "default", "required")


def multi_field_flag(flag_host: DeltaGenerator, **field: Unpack[MultiFieldFlag]) -> str:
    """The ✨ flag of a *multi-column* picker, and its tint state.

    The identity pickers (Trial / Participant / Text ID) are multiselects, not
    single selects (`_MappingFormRun.pick`); this gives them the same rule, so an auto-detected id does
    not read like one somebody has checked: the columns detection proposed,
    untouched, are amber with a ✨ **button** that approves them; picking clears
    the amber; clearing goes neutral (or red once an add is attempted, for a
    required one). Returns the
    `_FIELD_TINT` state for the caller to paint (`mark_cells`)."""
    check_keywords(
        field,
        MultiFieldFlag,
        _MULTI_FIELD_FLAG_REQUIRED,
        "multi_field_flag",
    )
    chosen, default = field["chosen"], field["default"]
    state_key = field["state_key"]
    claim = _FieldClaim(
        chosen=" + ".join(chosen) if chosen else None,
        default=" + ".join(default) if default else None,
        is_required=field["required"],
        attempted=bool(st.session_state.get(ADD_ATTEMPTED_KEY)),
        touched=state_key in st.session_state.get(TOUCHED_FIELDS_KEY, ()),
    )
    state, hover = _field_state(claim, field.get("detected_label", "auto-detected"))
    _render_field_flag(
        flag_host,
        _FieldFlag(
            state=state,
            hover=hover,
            preview=field.get("preview", ""),
            confirm_label="Confirm the detected columns",
            confirm_help=f"{hover}. Click to confirm and clear the mark.",
            cell_key=field["cell_key"],
            state_key=state_key,
        ),
    )
    return state


def wrong_column_caption(
    df: pd.DataFrame, field_key: str, column: object, *, fixations: bool
) -> str:
    """The note drawn under a numeric field whose column is mostly not numbers.

    The same count and advice as the warning above ✅ Add dataset
    (`data.numeric_parse_issues`), at the field to change, from the same
    reading of the column (`data.column_parse`, kept per frame and column).
    ``""`` for a field that is not numeric, an unmapped one, or a column that
    reads as numbers.
    """
    if field_key not in NUMERIC_SCHEMA_FIELDS or not isinstance(column, str):
        return ""
    if column not in df.columns or pd.api.types.is_numeric_dtype(df[column]):
        return ""
    return wrong_column_note(
        df,
        column,
        field_key,
        fixations=fixations,
        fingerprint=frame_fingerprint(df),
    )


def value_preview_tip(
    df: pd.DataFrame | None,
    field_key: str,
    column: str | list[str] | None,
    declared: str | None = None,
) -> str:
    """`data.mapping_value_preview` for a picked column, as a tooltip line;
    ``declared`` is a time column's declared unit."""
    if column in (None, NONE_OPTION, "", []):
        return ""
    preview = (
        time_value_preview(df, column, declared)
        if declared and isinstance(column, str)
        else mapping_value_preview(df, field_key, column)
    )
    return f"Values: {preview}" if preview else ""


class _FieldFlag(NamedTuple):
    """One mapping row's ✨ flag: its state and hover (`_field_state`), the
    value preview, the confirm button's label and help, and the keys of the
    row's cell and its value."""

    state: str
    hover: str
    preview: str
    confirm_label: str
    confirm_help: str
    cell_key: str
    state_key: str


def _render_field_flag(host: DeltaGenerator, flag: _FieldFlag) -> None:
    """A mapping row's ✨ flag and its value preview, in the slot beside it.

    The ✨ is a **button** while the row is amber and an icon whose
    tooltip says what detection found otherwise. The preview — a few of the
    mapped column's values and what the app reads them as — is an icon of its
    own with a hover tooltip, like every other note on this form; on an amber
    row it rides on the confirm button's tooltip instead, which is where the
    eye already is, and keeps the slot one line tall.
    """
    hover, preview = flag.hover, flag.preview
    cell_key = flag.cell_key
    if flag.state == "auto":
        host.button(
            # Named for screen readers; only the ✨ shows.
            f"{ICONS['auto_detected']} {spoken(flag.confirm_label)}",
            wrap=True,
            key=f"{cell_key}_confirm",
            help=flag.confirm_help + (f"\n\n{preview}" if preview else ""),
            on_click=_mark_field_touched,
            args=(flag.state_key,),
        )
        return
    # Icons only, on the rail's CSS hover (`.sps-fhelp`, 120 ms) rather than
    # the browser's ~1 s native one.
    spans = []
    if hover:
        spans.append(
            f'<span class="sps-map-flag sps-fhelp" '
            f'data-tip="{tooltip(hover)}">'
            f"{icon_html('auto_detected')}</span>"
        )
    if preview:
        tip = tooltip(preview)
        spans.append(
            f'<span class="sps-map-flag sps-map-preview sps-fhelp" tabindex="0" '
            f'data-tip="{tip}" aria-label="{tip}">{icon_html("preview")}</span>'
        )
    if spans:
        host.markdown("".join(spans), unsafe_allow_html=True)


def mark_cells(cells_by_state: dict[str, Any]) -> None:
    """Paint mapping cells built outside `column_mapping_ui` —
    ``{state: [cell_key, …]}``, the same states and `<style>` block."""
    _emit_field_tints(
        {
            state: [str(k) for k in keys]
            for state, keys in cells_by_state.items()
            if keys
        }
    )


def _emit_field_tints(tint_cells: dict[str, list[str]]) -> None:
    """One <style> block tinting each mapping cell by its state.

    Written after the rows because a cell's state is only known once its widget
    has returned a value. Targets the box inside the select, not the Streamlit
    wrapper, so the colour lands on the box the user is looking at and not on
    the whole row.
    """
    rules = []
    for state, keys in tint_cells.items():
        tint = _FIELD_TINT.get(state)
        if not tint or not keys:
            continue
        # The painted node, checked against the live DOM: a selectbox
        # and a multiselect have the *same* shape —
        # `[data-testid="stSelectbox"|"stMultiSelect"] > div > div` is the box
        # carrying the background, and everything above it is transparent.
        # `!important` because the theme paints that node through an emotion
        # class that outranks a plain class selector.
        #
        # Don't target `[data-baseweb="select"]`: it matches **nothing** in this
        # Streamlit version. A `stSelectbox` fallback beside it would hide that by
        # tinting selectboxes anyway, while multiselects (Trial ID, the one
        # required one) silently never coloured.
        selector = ", ".join(
            f".st-key-{key} [data-testid='stSelectbox'] > div > div, "
            f".st-key-{key} [data-testid='stMultiSelect'] > div > div"
            for key in keys
        )
        rules.append(f"{selector} {{ background-color: {tint} !important; }}")
    if rules:
        st.markdown(f"<style>{''.join(rules)}</style>", unsafe_allow_html=True)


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
        for col in user_columns(trial_fixations)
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
            "first_fixation_ms",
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
    available = user_columns(frame)
    if words and {"x", "y", "height"} <= set(frame.columns):
        available.append("line_idx")  # geometry-derived in plots._word_label_hover
    result: list[str] = []
    for column in [*preferred, *available]:
        if column in available and column != "image_path" and column not in result:
            result.append(column)
    return result


def selected_hover_text(
    words: pd.DataFrame | None, fixations: pd.DataFrame, word_fields, fixation_fields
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
def _axis_clock_available(_fixations: pd.DataFrame, cache_key: tuple[Any, ...]) -> bool:
    return charts.has_clock(_fixations)


def numeric_field_options(
    trial_fixations: pd.DataFrame, raw_gaze: pd.DataFrame | None = None
) -> list[str]:
    """Chart axes available across the fixations and recorded samples."""
    fields = [
        col
        for col in user_columns(trial_fixations)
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
    column in the words frame. Empty when there's nothing to highlight."""
    if words is None or words.empty:
        return []
    cols = [c for c in _PREFERRED_HIGHLIGHT_FIELDS if c in words.columns]
    for col in user_columns(words):
        if col not in cols and pd.api.types.is_bool_dtype(words[col]):
            cols.append(col)
    return cols


#: The rail's choices of a dataset's own columns (colour by, the highlight
#: column, the hover fields) held while the current data lacks them, by session
#: key: ``{"held": value, "fallback": what the control shows instead}``. A trip
#: to another dataset and back keeps the choice (`_hold_unavailable`); a choice
#: made in between, a reset, a design or a settings file replaces it
#: (`forget_set_aside_values`).
_SET_ASIDE_KEY = "_set_aside_values"


def forget_set_aside_values(session=None) -> None:
    """Forget every held choice: what was just applied decides the rail."""
    (st.session_state if session is None else session).pop(_SET_ASIDE_KEY, None)


def _hold_unavailable(
    state_key: str, options: list[Any], held: dict[str, Any], *, multi: bool = False
) -> None:
    """`_drop_stale` (or `_drop_stale_multi`) for one of the rail's column
    choices: bring back a value held earlier that ``options`` offer again, then
    drop what they don't, noting it in ``held`` for `_set_aside`."""
    _bring_back(state_key, options, multi=multi)
    before = deepcopy(st.session_state.get(state_key))
    (_drop_stale_multi if multi else _drop_stale)(state_key, options)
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


def _drop_stale(state_key: str, options: list[Any]) -> None:
    """Clear a persisted selectbox value that isn't valid for the current
    ``options`` (e.g. after switching datasets, or restoring a config built on
    different data) so ``st.selectbox`` falls back to its ``index=`` default
    instead of raising."""
    if state_key in st.session_state and st.session_state[state_key] not in options:
        del st.session_state[state_key]


def _drop_stale_multi(state_key: str, options: list[Any]) -> None:
    """Keep only still-valid values in a persisted multiselect list."""
    value = st.session_state.get(state_key)
    if isinstance(value, (list, tuple)):
        allowed = set(options)
        filtered = [item for item in value if item in allowed]
        if list(value) != filtered:
            st.session_state[state_key] = filtered
    elif value is not None:
        st.session_state.pop(state_key, None)


def _explicit_pair(val) -> tuple[Any, ...] | None:
    """A stored ``(min, max)`` as an ordered pair of finite floats, or ``None``
    for a malformed/missing value — WITHOUT touching session_state.

    Shared by the rail's colour-range slider (``_render_color_range``) and
    ``_collect_viz_settings``, so the figure and the slider read one value. It
    is deliberately **not** clamped to the loaded data: an explicit range is
    the user's endpoints, and narrowing the trial pool must not change the
    mapping it pins — clamped to the pool's span, a pinned figure would
    re-scale whenever a filter removed the trial holding its extreme value."""
    if not (isinstance(val, (list, tuple)) and len(val) == 2):
        return None
    try:
        a, b = float(val[0]), float(val[1])
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(a) and math.isfinite(b)):
        return None
    return (min(a, b), max(a, b))


# --- a colour range is *auto* until the user sets one -------------------------
# `api.plot_scanpath` leaves `fixation_color_range` / `heatmap_range` at `None`,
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

    Also drops the link param that may have set it: `url_state._apply_url_preset`
    re-seeds from `st.query_params` at the top of every rerun, so on a page
    opened from a Share link the range would otherwise come straight back.
    """
    st.session_state.pop(state_key, None)
    param = _COLOR_RANGE_URL_PARAMS.get(state_key)
    if param is not None:
        st.query_params.pop(param, None)
        if param in LINK_ALIASES:
            st.query_params.pop(LINK_ALIASES[param], None)


def pin_word_heatmap_range(bounds: tuple[float, float]) -> None:
    """Use the current word-box legend limits on subsequent readings. The rail's
    range and *Auto* are shadows of the setting, so they follow it."""
    st.session_state["global_heatmap_range"] = bounds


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
    if (
        fixations is not None
        and not fixations.empty
        and "duration_ms" in fixations.columns
    ):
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
    if words is not None and "total_fixation_duration_ms" in words.columns:
        values = pd.to_numeric(words["total_fixation_duration_ms"], errors="coerce")
        values = values[(values > 0) & np.isfinite(values)]
        if not values.empty:
            return float(values.min()), float(values.max())
    return None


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
    from scanpath_studio.data import frame_fingerprint

    words_used = (
        fixations is None or fixations.empty or "duration_ms" not in fixations.columns
    )
    if not words_used:
        words = None
    return _heatmap_value_bounds_cached(
        fixations,
        words,
        counts,
        (
            frame_fingerprint(fixations),
            None if words is None else frame_fingerprint(words),
        ),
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
    _fixations: pd.DataFrame | None, _words: pd.DataFrame | None, counts, cache_key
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
) -> None:
    """*Auto* checkbox + the ``[lo, hi]``-bounded range slider, in ``host``.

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
    explicit = _explicit_pair(ss.get(state_key))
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

    def _commit_view(view) -> None:
        if isinstance(view, (tuple, list)) and len(view) == 2:
            ss[state_key] = (float(min(view)), float(max(view)))

    def _toggle_auto() -> None:
        if _shadow_key_missing(auto_key):
            return
        if ss[auto_key]:
            forget_color_range(state_key)
        else:
            _commit_view(shown)

    auto_text = (
        "Auto (default): the range fits each trial's values; in Compare, A and "
        "B share one range. Off: the same range applies to every trial. Dragging "
        "the range turns Auto off."
    )
    # *Auto* sits on the range's own line, ahead of the slider. Its
    # explanation joins the row title's tooltip: a `?` icon beside it would
    # squeeze "Auto" to "A…".
    auto_col, *range_cols = _split(host, 2.2, *_RANGE_W)
    auto_col.checkbox(
        "Auto",
        value=explicit is None,
        key=auto_key,
        on_change=_toggle_auto,
        disabled=_form().grey(disabled, None)[0],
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
        help=_gated_help(f"{help} {auto_text}" if help else auto_text, reason),
        # Any endpoint can be typed: the slider spans the data, but a common
        # scale often reaches past this pool's largest value.
        number_bounds=(None, None),
        value=shown,
    )


def _colorscale_picker(
    host,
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
        if disabled or _shadow_key_missing(pick_key) or live != shown:
            return
        picked = st.session_state[pick_key]
        if picked != displayed:
            st.session_state[key] = "" if picked == follow else picked

    host.selectbox(
        label,
        COLORSCALES,
        key=pick_key,
        index=COLORSCALES.index(displayed),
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


#: The help on the duration-scale rows — shared with nothing else, but long
#: enough that the row code reads better without it inline.
_SCALE_HELP = (
    "How duration sets marker size. √, linear and log use the duration bounds "
    "below, so equal durations get equal sizes in every figure. Relative scales "
    "each figure from its shortest to its longest fixation."
)
_DURATION_BOUNDS_HELP = (
    "The durations (ms) that get the smallest and the largest marker. Unused on "
    "the relative scale."
)


def _render_duration_scale_rows() -> None:
    """The fixed duration scale: curve, duration bounds and the size key.

    One scale for both scanpaths of a comparison too (only the size *range* is
    per scanpath there), so none of the three carries Compare's gate. The bounds
    and the key are greyed, never hidden, on the relative scale.
    """
    form = _form()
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


def render_pattern_help(host, fields: dict[str, Any]) -> None:
    """The one place the ``{field}`` vocabulary is spelled out.

    Three surfaces speak this little language — the figure title/caption, the
    Compare A/B legend labels, and the bulk-export file-naming pattern — so a
    user needs one place to learn that ``{participant_id}`` is a thing.
    Rendered as a collapsed expander: it is reference material, not a
    control, and the rail is narrow.
    """
    if not fields:
        return
    from .export import TABLE_PATTERN_LABELS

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
    _frame: pd.DataFrame, fingerprint, ids: tuple[Any, ...]
) -> pd.DataFrame:
    mask = pd.Series(True, index=_frame.index)
    for column, value in ids:
        mask &= _frame[column].astype(str) == value
    return _frame[mask]


def _selected_metadata_rows(trial_fixations: pd.DataFrame | None) -> dict[str, Any]:
    """The attached metadata tables' rows for the trial ``trial_fixations`` is
    — enough to name every field, whichever trial it is."""
    from . import metadata as md

    ids = {}
    if trial_fixations is not None and not trial_fixations.empty:
        for column in ("participant_id", "trial_id", "text_id"):
            if column in trial_fixations.columns:
                ids[column] = str(trial_fixations[column].iloc[0])
    return md.pattern_rows(
        ids.get("participant_id"), ids.get("trial_id"), ids.get("text_id")
    )


def render_pattern_input(
    host,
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
    as :func:`_numeric_slider`. The error and preview still render, because they
    describe the pattern that *is* stored, not one being typed.
    """
    if label_left:
        _form().field(
            "text_input",
            label,
            host=host,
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
    return value


def _pin(key: str, default) -> None:
    """Seed ``key``'s default if it has none yet. Never overwrites.

    Controls read the model when they mount. A link, settings file or history
    edit can change that value while its widget is closed.

    A **list** default is copied on the way in: ``_VIZ_WIDGET_DEFAULTS`` is a
    module-level table, so seeding a multiselect (``global_saccade_classes``)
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
    overrides stay absent until chosen: ``cmp{idx}_box_color`` follows the
    scanpath's own colour, and
    ``cmp{idx}_box_fill_color``, its absence being "the figure's fill", and
    ``cmp{idx}_raw_gaze_color``, its absence being "the scanpath's own colour",
    and ``cmp{idx}_heatmap_colorscale``, "the figure's colour scale".
    """
    defaults: dict[str, Any] = {}
    for idx, _ in _COMPARE_SCANPATHS:
        defaults.update(
            {
                f"cmp{idx}_fix_color": compare_palette_color(idx),
                f"cmp{idx}_saccade_color": compare_palette_color(idx),
                f"cmp{idx}_saccade_style": "Solid",
                f"cmp{idx}_saccade_width": DEFAULT_SACCADE_WIDTH,
                f"cmp{idx}_marker_size_range": DEFAULT_MARKER_SIZE_RANGE,
                # Per-scanpath marker alpha. Default 0.7 matches the single-trial
                # default so overlapping fixations show through. `cmp{idx}_hollow`
                # has no widget: the palette (Print / grayscale draws B hollow),
                # a link or a settings file sets it.
                f"cmp{idx}_opacity": COMPARE_FIXATION_OPACITY,
                f"cmp{idx}_hollow": False,
                f"cmp{idx}_label_pattern": "",
                # The word-box outline; empty follows `cmp{idx}_fix_color`.
                f"cmp{idx}_box_color": "",
                # The word-box fill; empty follows `global_word_box_fill_color`.
                f"cmp{idx}_box_fill_color": "",
                # The word-box outline's and fill's opacity; absent follows the
                # figure's `global_word_box_{line,fill}_opacity`.
                f"cmp{idx}_box_line_opacity": None,
                f"cmp{idx}_box_fill_opacity": None,
                # The raw-gaze samples; empty follows `cmp{idx}_fix_color`.
                f"cmp{idx}_raw_gaze_color": "",
                # The heatmap's colour scale; empty follows the figure's.
                f"cmp{idx}_heatmap_colorscale": "",
            }
        )
    # B's, C's and D's own filters (A's are the rail's ordinary ones).
    for idx in range(1, MAX_COMPARE_SCANPATHS):
        defaults.update(
            {
                f"cmp{idx}_saccade_classes": list(SACCADE_CLASS_ORDER),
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
    from scanpath_studio.presets import palette_state

    palette = str(st.session_state.get("global_palette") or DEFAULT_PALETTE)
    for key, value in palette_state(palette, include_compare=True).items():
        if key.startswith(("cmp2_", "cmp3_")):
            _pin(key, value)
    for key, default in compare_style_defaults().items():
        if not key.endswith(
            (
                "_box_color",
                "_box_fill_color",
                "_box_line_opacity",
                "_box_fill_opacity",
                "_raw_gaze_color",
                "_heatmap_colorscale",
            )
        ):
            _pin(key, default)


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
    _compare_fix_color_picker(
        _form()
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


def _compare_fix_color_picker(host, idx: int) -> None:
    """One scanpath's flat fixation colour, ``cmp{idx}_fix_color``."""
    disabled, _ = _form().grey(False, None)
    edit_model(
        host.color_picker,
        f"{_COMPARE_SCANPATHS[idx][1]} — fixation color",
        key=f"cmp{idx}_fix_color",
        disabled=disabled,
        label_visibility="collapsed",
    )


def _compare_size_slider(idx: int, help: str) -> None:
    """One scanpath's marker size range, ``cmp{idx}_marker_size_range``."""
    _range_slider(
        _form().sub("Size", help),
        f"{_COMPARE_SCANPATHS[idx][1]} — marker size range",
        key=f"cmp{idx}_marker_size_range",
        min_value=4,
        max_value=40,
        help=help,
    )


def _compare_opacity_slider(idx: int) -> None:
    """One scanpath's marker opacity, ``cmp{idx}_opacity``."""
    _numeric_slider(
        _form().sub("Opacity"),
        f"{_COMPARE_SCANPATHS[idx][1]} — opacity",
        key=f"cmp{idx}_opacity",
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


def _compare_saccade_color_picker(host, idx: int) -> None:
    """One scanpath's saccade colour, ``cmp{idx}_saccade_color``."""
    disabled, _ = _form().grey(False, None)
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
    form = _form()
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
    _numeric_slider(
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
            _form().heading(name, _COMPARE_SCANPATH_HELP[idx]).sub("Color"),
            idx,
        )
        _compare_saccade_line_rows(idx)


def _render_heatmap_blur_row(
    fixations: pd.DataFrame | None,
    words: pd.DataFrame | None,
    *,
    disabled: bool,
    reason: str | None,
) -> None:
    """``Blur | ☑ Auto | σ px``: the Smoothed heatmap's Gaussian σ.

    The box always shows the σ in use: on Auto, the one the figure computes
    from this trial (`plots.interpolated_sigma_px`, greyed); off, the fixed
    one, ``global_heatmap_sigma_px``. It is a shadow of that key, so Auto's
    value is never written over the user's own."""
    from scanpath_studio.plots import _compute_axis_ranges, interpolated_sigma_px

    auto, rest = _form().check(
        "Blur",
        _gated_help(
            "Smoothed only: the Gaussian blur's σ, in px. Auto: 2% of the "
            "larger span of fixations and word boxes, at least 8 px.",
            reason,
        ),
        label="Auto",
        key="global_heatmap_sigma_auto",
        editor=ModelMenu(),
        disabled=disabled,
    )
    view_key = "_heatmap_sigma_view"
    if auto:
        trial_words = (
            _trial_rows(words, fixations)
            if words is not None and fixations is not None
            else None
        )
        *_, x_min, x_max, y_min, y_max = _compute_axis_ranges(
            1,
            1,
            (fixations, "x", "y"),
            word_frames=[] if trial_words is None else [trial_words],
        )
        # The ranges are all known or all None.
        shown = (
            interpolated_sigma_px(x_max - x_min, y_max - y_min)
            if x_min is not None
            and x_max is not None
            and y_min is not None
            and y_max is not None
            else DEFAULT_HEATMAP_SIGMA_PX
        )
    else:
        shown = st.session_state.get(
            "global_heatmap_sigma_px", DEFAULT_HEATMAP_SIGMA_PX
        )
    st.session_state[view_key] = round(float(shown), 1)

    def _apply() -> None:
        if _shadow_key_missing(view_key):
            return
        st.session_state["global_heatmap_sigma_px"] = float(st.session_state[view_key])

    box_col, unit_col = _split(rest, 0.75, 0.25)
    box_col.number_input(
        "Blur σ (px)",
        min_value=HEATMAP_SIGMA_BOUNDS[0],
        max_value=HEATMAP_SIGMA_BOUNDS[1],
        step=1.0,
        format="%.1f",
        key=view_key,
        on_change=_apply,
        disabled=_form().grey(disabled or auto, None)[0],
        label_visibility="collapsed",
    )
    row_label(unit_col, "px", muted=True)


def _render_colorbar_rows(bar: str, *, disabled: bool, reason: str | None) -> None:
    """One colour scale's bar: ``Color bar | ☑ Show | orientation``, then the
    tick labels' angle and size — for ``bar`` ``"fixation"`` or ``"heatmap"``.

    Each bar has its own keys, so the fixations' and the heatmap's can be styled
    apart. ``disabled`` greys all four (the scale itself is idle) without
    touching a stored value."""
    form = _form()
    shown, rest = form.check(
        "Color bar",
        _gated_help(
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
        disabled=_form().grey(idle, None)[0],
        label_visibility="collapsed",
    )
    angle_help = _gated_help("Tick-label angle, in degrees.", reason)
    _numeric_slider(
        form.sub("Angle", angle_help),
        "Tick label angle",
        key=f"global_{bar}_colorbar_tickangle",
        min_value=-90,
        max_value=90,
        step=15,
        disabled=idle,
        help=angle_help,
    )
    size_help = _gated_help("Tick-label size, in px.", reason)
    _numeric_slider(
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
    thickness_help = _gated_help("How thick the bar is, in px. Default 14.", reason)
    _numeric_slider(
        form.sub("Thickness", thickness_help),
        "Color bar thickness",
        key=f"global_{bar}_colorbar_thickness",
        min_value=COLORBAR_THICKNESS_BOUNDS[0],
        max_value=COLORBAR_THICKNESS_BOUNDS[1],
        disabled=idle,
        help=thickness_help,
    )
    length_help = _gated_help(
        "How long the bar is, as a share of the plot's side. Auto: a third of "
        "its height when vertical, 0.6 of its width when horizontal.",
        reason,
    )
    auto_col, length_col = _split(form.sub("Length", length_help), 0.4, 0.6)
    auto_length = edit_model(
        auto_col.checkbox,
        "Auto",
        key=f"global_{bar}_colorbar_length_auto",
        disabled=_form().grey(idle, None)[0],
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
        disabled=_form().grey(idle or auto_length, None)[0],
        label_visibility="collapsed",
    )


def _render_marker_outline_row(
    comparing: bool, *, identity_outline: bool = False
) -> None:
    """``Outline | width px | colour`` under 👁️ Fixations."""
    outline_help = (
        "Width in px (0 draws none) and color of the ring around each filled "
        "marker. Hollow markers are outlined in the marker color."
        + (" Shared by both scanpaths." if comparing else "")
    )
    form = _form()
    width_col, unit_col, color_col = _split(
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
    host,
    *,
    key: str,
    label: str,
    help: str,
) -> None:
    """One ⬚ Word boxes opacity (outline or fill), drawn beside its colour.
    ``key`` is ``global_<option>``, and the slider spans the option's whole
    range."""
    lo, hi = field_bounds(key.removeprefix("global_"))
    _numeric_slider(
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
            st.session_state.get(key)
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
    host,
    idx: int,
    part: str,
    *,
    follow: str,
    help: str,
    what: str,
    disabled: bool = False,
) -> None:
    """One scanpath's ``part`` colour, ``cmp{idx}_{part}_color`` — the word-box
    outline (``"box"``), its fill (``"box_fill"``) or the raw-gaze samples
    (``"raw_gaze"``); ``what`` names it in the widget's label.

    The picker is a shadow of that key: it shows the colour actually drawn —
    ``follow`` until one is picked — and only a pick writes the override, so an
    untouched colour keeps following ``follow`` when that changes. Picking
    ``follow`` itself again goes back to following it."""
    key = f"cmp{idx}_{part}_color"
    shown = st.session_state.get(key) or follow
    pick_key = shadow_widget_key(f"{key}_pick", shown, seed=False)

    def _apply() -> None:
        if _shadow_key_missing(pick_key):
            return
        picked = st.session_state[pick_key]
        st.session_state[key] = "" if picked.lower() == follow.lower() else picked
        if part == "box_fill":
            _show_picked_fill(f"cmp{idx}_box_fill_opacity")

    disabled, tip = _form().grey(disabled, help)
    host.color_picker(
        f"{_COMPARE_SCANPATHS[idx][1]} — {what} color",
        value=shown,
        key=pick_key,
        on_change=_apply,
        disabled=disabled,
        help=tip,
        label_visibility="collapsed",
    )


def _compare_fix_color(idx: int) -> str:
    """The fixation colour one scanpath wears in Compare."""
    return st.session_state.get(f"cmp{idx}_fix_color") or compare_palette_color(idx)


def _compare_follow_opacity(
    host, idx: int, part: str, *, label: str, help: str
) -> None:
    """One scanpath's word-box ``part`` opacity (``"line"`` / ``"fill"``),
    ``cmp{idx}_box_{part}_opacity``.

    A shadow like `_compare_follow_color_picker`: the slider shows the opacity
    drawn — the figure's ``global_word_box_{part}_opacity`` until one is set
    here — and only a change writes the override; setting the figure's value
    again goes back to following it."""
    key = f"cmp{idx}_box_{part}_opacity"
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
    _numeric_slider(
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
    form = _form()
    for idx, name in shown_compare_scanpaths():
        line_help = f"{name}'s word-box outline color. Defaults to its fixation color."
        line_col, line_opacity_col = _split(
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
            "box",
            follow=_compare_fix_color(idx),
            help=line_help,
            what="word box line",
        )
        this_fill_help = f"{name}'s word-box fill color. {fill_help}"
        fill_col, fill_opacity_col = _split(
            form.sub("Fill", this_fill_help), *_COLOR_OPACITY_W
        )
        _compare_follow_color_picker(
            fill_col,
            idx,
            "box_fill",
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
    form = _form()
    help_text = _gated_help(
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
        _form()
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
        follow=_compare_fix_color(idx),
        help=help_text,
        what="raw gaze",
        disabled=disabled,
    )


def _collect_compare_styles() -> tuple[dict[str, Any], dict[str, Any]]:
    """Build the ``(style_a, style_b)`` dicts the comparison figure consumes from
    the ``cmp{idx}_*`` session keys (rendered under each layer's popover)."""
    style_a, style_b = _compare_style(0), _compare_style(1)
    # B draws under its own filters. A's style names none, so the
    # builders give A the figure's — the rail's ordinary filters.
    style_b.update(compare_b_filters())
    return style_a, style_b


def collect_extra_compare_styles(count: int) -> tuple[dict[str, Any], ...]:
    """The styles of the first ``count`` scanpaths after B (C, then D), as
    `_collect_compare_styles` builds B's: each under its own filters."""
    return tuple(
        {**_compare_style(idx), **compare_filters(idx)} for idx in range(2, 2 + count)
    )


def _compare_style(idx: int) -> dict[str, Any]:
    """Scanpath ``idx``'s style dict, from its ``cmp{idx}_*`` session keys."""
    default_color = compare_palette_color(idx)
    return dict(
        # `or default_color` so a falsy ("" / None) value can never escape
        # as a colour (defensive against the color-picker black desync).
        fix_color=st.session_state.get(f"cmp{idx}_fix_color") or default_color,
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
        hollow=bool(st.session_state.get(f"cmp{idx}_hollow", False)),
        opacity=float(st.session_state.get(f"cmp{idx}_opacity", 1.0)),
        # None (no override) is dropped by the builder, which then
        # outlines the boxes in `fix_color`.
        box_color=st.session_state.get(f"cmp{idx}_box_color") or None,
        # Likewise: None fills with the figure's `word_box_fill_color`.
        box_fill_color=(st.session_state.get(f"cmp{idx}_box_fill_color") or None),
        # None (absent) draws at the figure's word-box opacities.
        box_line_opacity=st.session_state.get(f"cmp{idx}_box_line_opacity"),
        box_fill_opacity=st.session_state.get(f"cmp{idx}_box_fill_opacity"),
        # None colours the samples in `fix_color`.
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


def _ordered_saccade_classes(key: str) -> list[str]:
    """A saccade-class multiselect's value in ``SACCADE_CLASS_ORDER`` —
    a cleared one reads as every class, i.e. no filter."""
    chosen = set(st.session_state.get(key) or SACCADE_CLASS_ORDER)
    return [cls_name for cls_name in SACCADE_CLASS_ORDER if cls_name in chosen]


def compare_b_filters() -> dict[str, Any]:
    """Scanpath B's filters, as the comparison builders read them off its style
    — ``plots.COMPARE_FILTER_STYLE_KEYS``."""
    return compare_filters(1)


def compare_filters(slot: int) -> dict[str, Any]:
    """Scanpath ``slot``'s own filters — B's (1), C's (2) or D's (3) — as the
    comparison builders read them off its style."""
    return dict(
        fixation_flags=_collect_fixation_flags(f"cmp{slot}"),
        saccade_classes=_ordered_saccade_classes(f"cmp{slot}_saccade_classes"),
    )


def compare_window_keys(slot: int) -> tuple[str, str]:
    """Scanpath ``slot``'s fixation window and the key that remembers which
    reading it was sized for (`prepare_fix_range`'s ``trial_state_key``)."""
    if slot == 1:
        return SINGLE_COMPARE_FIX_RANGE, "_compare_fix_range_trial"
    return COMPARE_EXTRA_FIX_RANGES[slot], f"_compare{slot}_fix_range_trial"


def render_compare_filters(
    host,
    compare_fixations: pd.DataFrame | None,
    *,
    mode: Mode,
    bounds: tuple[int, int] | None,
    status=None,
    words: pd.DataFrame | None = None,
    slot: int = 1,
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
    """
    if host is None:
        return
    prefix = f"cmp{slot}"
    letter = COMPARE_SIDE_LETTERS[slot]
    window_key, trial_state_key = compare_window_keys(slot)
    ss = st.session_state
    axes = ss.get("global_x_field", "x"), ss.get("global_y_field", "y")
    chart = not mode.animates and axes != ("x", "y")
    drawable = not chart or charts.drawable_fixations(axes, compare_fixations)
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
            _popover_rows(f"filter_fix_{letter.lower()}"),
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
            _mark_active_plot_filters(status, windowed, prefix)
            _render_fixation_cleaning(
                prefix=prefix,
                available=_available_fixation_rules(
                    compare_fixations,
                    has_words=words is None or charts.has_word_boxes(words),
                ),
                show_markers=markers,
                disabled=not (markers or ((mode.animates or chart) and lines)),
            )
        _cls_dis, _cls_reason = _mode_gate(mode, in_animation=False)
        with (
            _rail_subsection(
                st,
                f"{ICONS['saccades']} Saccades"
                f"{_saccade_filter_badge(f'{prefix}_saccade_classes')}",
                note=_cls_reason,
            ),
            _popover_rows(f"filter_sac_{letter.lower()}") as form,
        ):
            form.field(
                "multiselect",
                f"Show saccade types · {letter}",
                display="Types",
                **_saccade_picker(f"{prefix}_saccade_classes"),
                editor=ModelMenu(),
                disabled=_cls_dis or chart or not lines,
                help=_gated_help(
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
    if (
        fixations is None
        or fixations.empty
        or "order_in_trial" not in fixations.columns
    ):
        return (0, 0)
    order = pd.to_numeric(fixations["order_in_trial"], errors="coerce").dropna()
    if order.empty:
        return (0, 0)
    return (int(order.min()), int(order.max()))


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
    ``?fix_range=lo,hi`` link param, ``render --fix-index-range`` and ``api``'s
    ``fix_index_range``. The link carries it
    only when the ``single_fix_range_user_set`` flag above says the window was
    *chosen* — see the ``FIX_RANGE_PARAM`` block in
    ``url_state._build_share_query`` — because the untouched default is the
    trial's own full range and would otherwise re-window every recipient.
    ``tabs._build_studio_config`` does not write one: a saved config is
    restored onto whatever trial is open, where a fixation window means even
    less than it does on a link.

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
        _form().row("Index range", help_text, split=_RANGE_W),
        _FIX_RANGE_LABELS.get(window_key, "Fixation index range"),
        key=window_key,
        owner=owner,
        min_value=min_fix,
        max_value=max_fix,
        on_change=_mark_fix_range_user_set,
        help=help_text,
    )
    if all_trials_key:
        all_trials_disabled, _ = _form().grey(False, None)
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
        _pin(_key, _default)
    _seed_compare_styles()

    # Column choices the current data lacks, set aside at the end of seeding.
    held: dict[str, Any] = {}
    color_fields = color_field_options(trial_fixations)
    _hold_unavailable("global_color_by", color_fields, held)
    # One flat colour by default — see `color_field_options`.
    _pin("global_color_by", UNIFORM_COLOR_FIELD)

    numeric_fields = numeric_field_options(trial_fixations, raw_gaze)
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
        _pin("global_x_field", x_default)
        _pin("global_y_field", y_default)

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
        _pin("global_highlight_column", seeded)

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
        _pin(
            "global_word_hover_fields",
            [field for field in default_word_hover if field in word_hover_options],
        )
    if "global_fixation_hover_fields" not in st.session_state:
        _pin(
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
    "saccades": "global_saccade_type_legend",
    "colors": "global_show_color_legend",
    "size_key": "global_duration_size_legend",
    "highlight": "global_show_highlight_legend",
}


def _legends_drawn(
    *,
    show_fix: bool,
    show_saccades: bool,
    mode: Mode,
    numeric_fields,
    chart_axes=False,
    raw_available=True,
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
        and bool(ss.get("global_show_stimulus", True))
        and (
            (
                ss.get("global_critical_span_style", "None")
                in ("Mark text", "Underline")
                and bool(ss.get("global_show_word_labels", True))
            )
            or (ss.get("global_critical_span_style") == "Mark border")
        ),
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


def _collect_legend_layout(ss) -> dict[str, Any] | None:
    """The legend placements set under 📐 Figure → Legends.

    Only the legends moved off *Auto* are listed; ``None`` when none is, which
    every builder reads as its own default placement. A stale value a link or an old
    config left behind falls back to *Auto* rather than failing the figure.
    """
    layout = {}
    for kind in LEGEND_KINDS:
        position = ss.get(f"global_legend_{kind}_position") or "auto"
        arrangement = ss.get(f"global_legend_{kind}_arrangement") or "auto"
        size = ss.get(f"global_legend_{kind}_size")
        position = canonical_legend_position(position) or "auto"
        if arrangement not in LEGEND_ARRANGEMENT_LABELS:
            arrangement = "auto"
        try:
            size = int(size) if size else None
        except (TypeError, ValueError):
            size = None
        if position != "auto" or arrangement != "auto" or size:
            layout[kind] = {
                "position": position,
                "arrangement": arrangement,
                "size": size,
            }
    return layout or None


#: The shadow behind the background swatch. The swatch always shows the
#: colour the figure is drawn on (a preset's, or the custom one), so picking a
#: colour in it simply applies it; only that pick writes the two wire keys.
_BG_SWATCH_KEY = "rail_bg_swatch"


def shadow_widget_key(name: str, value, *, seed: bool = True) -> str:
    """The key a shadow widget showing ``value`` is drawn under.

    A shadow shows a value derived from wire keys it does not own, and writes
    them only from its own ``on_change``. Inside a popover a browser
    that once showed the widget keeps sending back the value it last showed, so
    a shadow re-seeded under one fixed key could take that stale value for a
    pick and write it back over a change made elsewhere (a link, a settings
    file, a design, another dataset). So, like the fixation window's slider,
    the widget moves to a fresh key whenever ``value`` changed without it: a
    widget the browser has never seen has nothing old to send back. Returns
    the key to draw under; its value is already ``value``.

    ``seed=False`` leaves the fresh key out of session state, and the caller
    passes ``value`` as the widget's own ``value=`` / ``index=``. Prefer it: a
    widget made inside a *closed* popover never receives a value set through
    session state, so the browser mounts it at its built-in default — a colour
    picker's ``#000000`` — and sends that back on the next rerun as if picked
    (the background turning black on a dataset switch). A widget's own default
    is in the element itself, so it mounts right whenever it is opened."""
    ss = st.session_state
    gen_key = f"_{name}_gen"
    generation = int(ss.get(gen_key) or 0)
    widget_key = f"_{name}__w{generation}"
    # Streamlit removes the widget when its menu closes. Keep its last shown
    # value so reopening an unchanged menu can reuse its browser identity.
    last_values = ss.setdefault("_shadow_display_values", {})
    if not generation or ss.get(widget_key, last_values.get(name)) != value:
        ss.pop(widget_key, None)
        generation += 1
        ss[gen_key] = generation
        widget_key = f"_{name}__w{generation}"
    last_values[name] = value
    if seed and widget_key not in ss:
        ss[widget_key] = value
    return widget_key


def _hover_fields_picker(
    editor: ModelMenu,
    label: str,
    model_key: str,
    options: list[str],
    names: cn.ColumnNames,
    *,
    disabled: bool,
) -> None:
    options = names.sort_options(options)
    labels = names.option_labels(options, roles=True)
    editor.draw(
        st.multiselect,
        f"Fields on a {label}",
        key=model_key,
        options=options,
        format_func=labels.__getitem__,
        vocabulary=tuple(labels.items()),
        disabled=disabled,
        help=f"Choose the fields to show when someone points to a {label}. They appear in the order you select them.",
    )


def resolved_background_color(state) -> str:
    """The figure's background colour from ``global_bg_choice`` /
    ``global_bg_custom``: a preset's colour, or the custom one."""
    choice = state.get("global_bg_choice", BG_CHOICES[0])
    if choice == BG_CUSTOM_CHOICE:
        return str(state.get("global_bg_custom") or DEFAULT_BACKGROUND_COLOR)
    return BACKGROUND_PRESETS.get(choice, BACKGROUND_PRESETS[BG_CHOICES[0]])


def _apply_background_swatch(widget_key: str) -> None:
    """A colour picked in the swatch becomes the background.

    A colour that is a preset's selects that preset; any other is stored as
    the custom colour and selects *Custom…* in the preset control beside it."""
    if _shadow_key_missing(widget_key):
        return
    picked = str(st.session_state[widget_key])
    preset = next(
        (
            name
            for name, value in BACKGROUND_PRESETS.items()
            if value.lower() == picked.lower()
        ),
        None,
    )
    if preset is None:
        st.session_state["global_bg_custom"] = picked
    st.session_state["global_bg_choice"] = preset or BG_CUSTOM_CHOICE


def background_swatch(host, *, label: str, disabled: bool = False, **kwargs):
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


def render_plot_background(host) -> None:
    """The figure-wide background preset and its editable color swatch."""
    preset, swatch = host.columns([2, 1], gap=LABEL_GAP, vertical_alignment="bottom")
    edit_model(
        preset.selectbox,
        "Plot background",
        options=BG_CHOICES,
        key="global_bg_choice",
    )
    background_swatch(swatch, label="Background color")


def _title_settings_state() -> dict[str, Any]:
    """What the title / caption fields read of the settings: the layer
    switches and colour choices `{settings}` names, and the fixation window
    `{n_fixations}` counts within — straight from session state, gated as
    `_collect_viz_settings` gates them, without its pass over the whole pool."""
    ss = st.session_state
    window = ss.get("single_fix_range")
    return {
        "show_words": bool(ss.get("global_show_words")),
        "show_raw_gaze": bool(ss.get("global_show_raw_gaze")),
        "x_field": ss.get("global_x_field", "x"),
        "y_field": ss.get("global_y_field", "y"),
        "show_labels": bool(ss.get("global_show_stimulus", True))
        and bool(ss.get("global_show_word_labels")),
        "show_fix": bool(ss.get("global_show_fixations")),
        "show_saccades": bool(ss.get("global_show_saccades")),
        "show_heatmap": bool(ss.get("global_show_heatmap")),
        "color_by": ss.get("global_color_by"),
        "palette": _active_palette() or CUSTOM_PALETTE,
        "fix_index_range": (int(window[0]), int(window[1]))
        if isinstance(window, (tuple, list)) and len(window) == 2
        else None,
    }


def _collect_viz_settings(
    trial_fixations: pd.DataFrame,
    words: pd.DataFrame | None,
    *,
    highlight_options: list[str] | None = None,
) -> dict[str, Any]:
    """Build the viz-settings dict from session_state (pure — renders nothing).

    The single source of truth for the dict the figure builders consume, so the
    rendered controls (``render_plot_controls``) and the non-rendering reader
    (``viz_settings_from_state``) return identical shapes. Conditionally-applied
    fields (colour ranges, the highlight column, saccade arrows) are gated here
    exactly as the widgets gate them, so a stored value for an off layer doesn't
    leak into the figure. ``compare_style_a``/``_b`` are ``None``; the rendering
    path fills them in when the comparison toggle is on.
    """
    ss = st.session_state
    if highlight_options is None:
        highlight_options = highlight_column_options(words)

    show_fix = bool(ss.get("global_show_fixations"))
    show_saccades = bool(ss.get("global_show_saccades"))
    show_heatmap = bool(ss.get("global_show_heatmap"))
    # The 📄 Stimulus section's master switch — ANDed into its two
    # layers' *effective* values below, rather than read by the figure
    # builders directly, so it stays a pure display gate: `global_show_word_labels`/
    # `global_show_stimulus_image` still hold whatever the user configured, for
    # the moment this is turned back on. Word boxes have a section of their
    # own, so this switch does not gate them.
    show_stimulus = bool(ss.get("global_show_stimulus", True))
    show_labels = show_stimulus and bool(ss.get("global_show_word_labels"))
    color_by = ss.get("global_color_by")

    # Fixation colour range only applies when fixations are shown AND coloured by
    # a numeric column with a valid spread — mirror the widget's gate. A range
    # the user never set is ABSENT, not seeded, so `None` reaches the
    # builders and each trial is scaled to its own values — the API's own rule.
    fixation_color_range = None
    if (
        show_fix
        and color_by in trial_fixations.columns
        and pd.api.types.is_numeric_dtype(trial_fixations[color_by])
    ):
        cmin, cmax = trial_fixations[color_by].min(), trial_fixations[color_by].max()
        if pd.notna(cmin) and pd.notna(cmax):
            # Passed through as stored, not clamped to this pool's span: a
            # pinned scale must not move when a filter narrows the pool.
            fixation_color_range = _explicit_pair(ss.get("global_fixation_color_range"))

    # The range is in the active metric's units. Changing metrics clears it.
    heatmap_range = None
    if show_heatmap and ss.get("global_heatmap_metric") in ("duration_ms", "counts"):
        heatmap_range = _explicit_pair(ss.get("global_heatmap_range"))

    # Fixation-index window: a (start, end) tuple over `order_in_trial`,
    # or None for the full trial. Read straight from the slider's session key;
    # the rendering path clamps it to the trial's fixation count, and the
    # non-rendering Corpus reader simply leaves it None (it never windows).
    fix_index_range = None
    _fr = ss.get("single_fix_range")
    if isinstance(_fr, (tuple, list)) and len(_fr) == 2:
        fix_index_range = (int(_fr[0]), int(_fr[1]))

    critical_span_style = ss.get("global_critical_span_style", "None")
    span_drawable = (
        show_labels and critical_span_style in ("Mark text", "Underline")
    ) or (show_stimulus and critical_span_style == "Mark border")
    highlight_column = None
    if span_drawable and highlight_options:
        candidate = ss.get("global_highlight_column")
        highlight_column = candidate if candidate in highlight_options else None

    # Background colour comes from 📄 Stimulus → Text's Color row (read here so
    # it flows into the figure via viz_settings).
    background_color = resolved_background_color(ss)

    return dict(
        show_words=bool(ss.get("global_show_words")),
        word_box_color=ss.get("global_word_box_color") or WORD_BOX_COLOR,
        word_box_line_opacity=float(
            ss.get("global_word_box_line_opacity", WORD_BOX_LINE_OPACITY)
        ),
        word_box_fill_color=ss.get("global_word_box_fill_color") or WORD_BOX_FILL_COLOR,
        word_box_fill_opacity=float(
            ss.get("global_word_box_fill_opacity", WORD_BOX_FILL_OPACITY)
        ),
        show_labels=show_labels,
        show_fix=show_fix,
        show_order=bool(ss.get("global_show_order")),
        show_saccades=show_saccades,
        # Arrows are a saccade sub-layer: never report them on when saccades off.
        show_saccade_arrows=bool(ss.get("global_show_saccade_arrows"))
        and show_saccades,
        show_heatmap=show_heatmap,
        # `or default` (not get-default) so a segmented_control deselect → None
        # falls back instead of propagating None into the figure builders.
        heatmap_style=ss.get("global_heatmap_style") or "Word boxes",
        heatmap_norm=ss.get("global_heatmap_norm") or "Linear",
        heatmap_sigma_px=None
        if ss.get("global_heatmap_sigma_auto", True)
        else float(ss.get("global_heatmap_sigma_px", DEFAULT_HEATMAP_SIGMA_PX)),
        show_raw_gaze=bool(ss.get("global_show_raw_gaze")),
        # Raw gaze's own style.
        raw_gaze_color=ss.get("global_raw_gaze_color") or "#888888",
        raw_gaze_marker_size=float(ss.get("global_raw_gaze_marker_size", 4.0)),
        raw_gaze_opacity=float(ss.get("global_raw_gaze_opacity", 0.6)),
        show_raw_gaze_legend=bool(ss.get("global_show_raw_gaze_legend", False)),
        show_stimulus_image=show_stimulus
        and bool(ss.get("global_show_stimulus_image")),
        # Image-stimulus opacity (applies to dataset + uploaded images) and
        # the uploaded image's data URI (session-only; set by render_plot_controls).
        stimulus_image_opacity=float(ss.get("global_background_image_opacity", 1.0)),
        stimulus_image_upload_uri=ss.get("_stimulus_image_upload_uri"),
        # Manual image alignment (origin nudge + size scale).
        stimulus_image_offset_x=float(ss.get("global_stimulus_image_offset_x", 0.0)),
        stimulus_image_offset_y=float(ss.get("global_stimulus_image_offset_y", 0.0)),
        stimulus_image_scale=float(ss.get("global_stimulus_image_scale", 1.0)),
        color_by=color_by,
        heatmap_metric=ss.get("global_heatmap_metric") or "duration_ms",
        x_field=ss.get("global_x_field"),
        y_field=ss.get("global_y_field"),
        reverse_x_axis=bool(ss.get("global_reverse_x_axis", False)),
        reverse_y_axis=bool(ss.get("global_reverse_y_axis", False)),
        marker_size_range=tuple(ss.get("global_marker_size_range", (8, 24))),
        marker_size_scale=(
            ss.get("global_marker_size_scale") or DEFAULT_MARKER_SIZE_SCALE
        ),
        marker_duration_range=tuple(
            ss.get("global_marker_duration_range") or DEFAULT_MARKER_DURATION_RANGE
        ),
        duration_size_legend=bool(
            ss.get("global_duration_size_legend", DEFAULT_DURATION_SIZE_LEGEND)
        ),
        legend_layout=_collect_legend_layout(ss),
        # A deselected position control stores None and draws at its default.
        **{
            name: (ss.get(f"global_{name}") or field_default(name))
            if choices(name)
            else ss.get(f"global_{name}")
            for name in INDEX_LABEL_OPTIONS
        },
        **{
            f"show_{bar}_colorbar": bool(ss.get(f"global_show_{bar}_colorbar"))
            for bar in ("fixation", "heatmap")
        },
        fit_to_monitor=bool(ss.get("global_fit_to_monitor")),
        # A margin only while cropping; `None` is the automatic one.
        crop_margin_auto=bool(ss.get("global_crop_margin_auto", True)),
        crop_margin=(
            None
            if bool(ss.get("global_fit_to_monitor"))
            or bool(ss.get("global_crop_margin_auto", True))
            else float(ss.get("global_crop_margin", DEFAULT_CROP_MARGIN_PX))
        ),
        show_coordinate_grid=bool(ss.get("global_show_coordinate_grid")),
        coordinate_grid_auto=bool(ss.get("global_coordinate_grid_auto", True)),
        coordinate_grid_spacing=(
            None
            if bool(ss.get("global_coordinate_grid_auto", True))
            else float(ss.get("global_coordinate_grid_spacing", 100.0))
        ),
        fixation_color_range=fixation_color_range,
        heatmap_range=heatmap_range,
        fixation_colorscale=ss.get("global_fixation_colorscale")
        or DEFAULT_FIXATION_COLORSCALE,
        heatmap_colorscale=ss.get("global_heatmap_colorscale")
        or DEFAULT_HEATMAP_COLORSCALE,
        critical_span_style=critical_span_style,
        highlight_column=highlight_column,
        saccade_color=ss.get("global_saccade_color", SACCADE_COLOR),
        saccade_style=ss.get("global_saccade_style") or "Solid",
        saccade_width=float(ss.get("global_saccade_width") or DEFAULT_SACCADE_WIDTH),
        saccade_opacity=float(ss.get("global_saccade_opacity", 1.0)),
        # Colour-by-reading-type mode + the per-class palette + optional
        # colour-key legend.
        saccade_color_mode=ss.get("global_saccade_color_mode") or "One color",
        saccade_type_legend=bool(ss.get("global_saccade_type_legend", True)),
        show_color_legend=bool(ss.get("global_show_color_legend", True)),
        show_highlight_legend=bool(ss.get("global_show_highlight_legend", True)),
        saccade_class_colors={
            cls_name: ss.get(
                f"global_saccade_color_{cls_name}", SACCADE_CLASS_COLORS[cls_name]
            )
            for cls_name in SACCADE_CLASS_EDITABLE
        },
        saccade_classes=_ordered_saccade_classes("global_saccade_classes"),
        # Linear-reading mode (arced saccades + snap to line).
        saccade_render_mode=ss.get("global_saccade_render_mode") or "Straight",
        saccade_source=ss.get("global_saccade_source") or "Derived",
        fixation_snap_to_line=bool(ss.get("global_fixation_snap_to_line")),
        fixation_snap_position=float(
            ss.get("global_fixation_snap_position", DEFAULT_SNAP_POSITION)
        ),
        illustration_label=ss.get("global_illustration_label") or "Auto",
        illustration_text=str(ss.get("global_illustration_text") or ""),
        # Autoplay the animated replay on load (default on).
        anim_autoplay=bool(ss.get("global_autoplay", True)),
        gaze_history=ss.get("global_gaze_history", "current"),
        gaze_trail_ms=int(ss.get("global_gaze_trail_ms", 250)),
        gaze_hold=bool(ss.get("global_gaze_hold", False)),
        gaze_fade=bool(ss.get("global_gaze_fade", False)),
        anim_grow_fixations=bool(ss.get("global_grow_fixations")),
        anim_fade_fixations=bool(ss.get("global_fade_fixations")),
        anim_grow_start=float(ss.get("global_grow_start", DEFAULT_GROW_START)),
        anim_fade_opacity=float(ss.get("global_fade_opacity", DEFAULT_FADE_OPACITY)),
        # The animation frame grid (smoothness vs. frame count).
        anim_grid_step_ms=float(ss.get("global_anim_grid_step_ms", 100) or 100),
        anim_max_frames=int(ss.get("global_anim_max_frames", 360) or 360),
        hollow_fixations=bool(ss.get("global_hollow_fixations")),
        fixation_opacity=float(
            ss.get(GLOBAL_FIXATION_OPACITY, DEFAULT_FIXATION_OPACITY)
        ),
        # Uniform fixation colour + marker shape.
        fixation_color=ss.get("global_fixation_color") or DEFAULT_FIXATION_COLOR,
        fixation_symbol=ss.get("global_fixation_symbol") or DEFAULT_FIXATION_SYMBOL,
        # The active palette name — *derived* from the colour keys above
        # rather than read back from the selector, so a hand-edited figure is
        # reported as `Custom` on every surface instead of carrying a palette
        # name it no longer matches. The colours themselves ride in the
        # individual keys, so `Custom` restores exactly; the name is only there
        # for the picker to come back on the right entry and for export captions.
        palette=_active_palette() or CUSTOM_PALETTE,
        fix_index_range=fix_index_range,
        highlight_text_color=ss.get("global_highlight_text_color"),
        text_color=ss.get("global_text_color", WORD_LABEL_COLOR),
        redact_text=bool(ss.get("global_redact_text")),
        color_by_line=color_by == "line",
        # Fixation classification + compare-overlay legend.
        fixation_flags=_collect_fixation_flags(),
        show_compare_legend=bool(ss.get("global_show_legend")),
        span_border_color=ss.get("global_span_border_color", "#000000"),
        **{
            key: value
            for bar in ("fixation", "heatmap")
            for key, value in (
                (
                    f"{bar}_colorbar_orientation",
                    ss.get(f"global_{bar}_colorbar_orientation") or "Vertical",
                ),
                (
                    f"{bar}_colorbar_tickangle",
                    int(ss.get(f"global_{bar}_colorbar_tickangle") or 0),
                ),
                (
                    f"{bar}_colorbar_tickfont_size",
                    int(ss.get(f"global_{bar}_colorbar_tickfont_size") or 12),
                ),
                # Thickness in px; a length only once Auto is unticked.
                (
                    f"{bar}_colorbar_thickness",
                    int(
                        ss.get(f"global_{bar}_colorbar_thickness")
                        or DEFAULT_COLORBAR_THICKNESS
                    ),
                ),
                (
                    f"{bar}_colorbar_length",
                    None
                    if ss.get(f"global_{bar}_colorbar_length_auto", True)
                    else float(
                        ss.get(f"global_{bar}_colorbar_length")
                        or DEFAULT_COLORBAR_LENGTH
                    ),
                ),
            )
        },
        # The title's and caption's text styling (drawn only with one).
        title_font_size=int(
            ss.get("global_title_font_size") or DEFAULT_TITLE_FONT_SIZE
        ),
        caption_font_size=int(
            ss.get("global_caption_font_size") or DEFAULT_CAPTION_FONT_SIZE
        ),
        caption_color=ss.get("global_caption_color") or DEFAULT_CAPTION_COLOR,
        show_credit=bool(ss.get("global_show_credit", False)),
        show_plot_frame=bool(ss.get("global_show_plot_frame", True)),
        plot_frame_color=ss.get("global_plot_frame_color") or DEFAULT_PLOT_FRAME_COLOR,
        coordinate_grid_font_size=int(
            ss.get("global_coordinate_grid_font_size") or DEFAULT_GRID_FONT_SIZE
        ),
        heatmap_opacity=(
            None
            if ss.get("global_heatmap_opacity_auto", True)
            else float(ss.get("global_heatmap_opacity", DEFAULT_HEATMAP_OPACITY))
        ),
        saccade_arrow_size=float(
            ss.get("global_saccade_arrow_size") or DEFAULT_SACCADE_ARROW_SIZE
        ),
        fixation_outline_width=float(
            ss.get("global_fixation_outline_width", DEFAULT_FIXATION_OUTLINE_WIDTH)
        ),
        fixation_outline_color=ss.get("global_fixation_outline_color")
        or DEFAULT_FIXATION_OUTLINE_COLOR,
        background_color=background_color,
        compare_style_a=None,
        compare_style_b=None,
        word_hover_measure=ss.get(
            "global_word_hover_measure", DEFAULT_WORD_HOVER_MEASURE
        ),
        word_hover_fields=list(ss.get("global_word_hover_fields") or []),
        fixation_hover_fields=list(ss.get("global_fixation_hover_fields") or []),
        # In-place drift correction. `tabs._drift_corrected` applies it once
        # above the render-mode split, so it reaches all three builders; only
        # the connector layer is static-figure-only.
        #
        # Resolved to "Off" while the feature is gated (`drift_correction_enabled`),
        # rather than each consumer gating separately. That is what makes a share
        # link or saved config carrying `align_algorithm=warp` degrade *silently* —
        # the setting is read, then ignored, and nothing downstream can disagree.
        align_algorithm=(
            (ss.get("global_drift_correction") or "Off")
            if drift_correction_enabled()
            else "Off"
        ),
        align_connectors=drift_correction_enabled()
        and bool(ss.get("global_drift_connectors"))
        and (ss.get("global_drift_correction") or "Off") != "Off",
        # Empty when the toggle is off, regardless of stored pattern text,
        # so turning it off can never leave a stale pattern silently applied.
        title_pattern=(
            ss.get("global_title_pattern") or "" if ss.get("global_show_title") else ""
        ),
        caption_pattern=(
            ss.get("global_caption_pattern") or ""
            if ss.get("global_show_caption")
            else ""
        ),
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
    host=None,
    canvas_renderer=None,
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
            help="Same palette as the Scanpath View; designs and Share links keep it.",
        )
        columns = st.columns(2)
        edit_model(
            columns[0].color_picker,
            "Primary series",
            key="global_fixation_color",
            help="First group or profile; also the Scanpath fixation color.",
        )
        edit_model(
            columns[1].color_picker,
            "Secondary series",
            key="global_saccade_color",
            help="Second group; also the Scanpath saccade color.",
        )
        edit_model(
            st.selectbox,
            "Heatmap color scale",
            options=COLORSCALES,
            key="global_heatmap_colorscale",
            help="Used by word matrices and stimulus heatmaps.",
        )
        if canvas_renderer is not None:
            canvas_renderer(style_panel)
    return viz_settings_from_state(trial_fixations, words=words, raw_gaze=raw_gaze)


#: What an unavailable layer switch says during replay.
_ANIMATE_GREYS = {
    "heatmap": "Choose a static view to show the heatmap.",
}


def _greyed_help(*reasons: tuple[bool, str]) -> str | None:
    """A rail switch's hover text: why it is greyed, or nothing while it is live.

    The first applicable reason wins. A trial with nothing to draw stays
    greyed whatever the mode.
    """
    return next((text for holds, text in reasons if holds), None)


def _plot_menu(host, label: str, *, icon: str, slug: str, lazy: bool = False):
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


def _layer_row(
    host,
    label: str,
    *,
    icon: str,
    slug: str,
    visibility_key: str,
    disabled: bool,
    help: str | None,
    note: str | None = "",
    on_change: Callable[[], None] | None = None,
):
    """Open a layer's settings by name, or change visibility with its switch."""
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


def _rail_subsection(host, label: str, *, note: str = "", first: bool = False):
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
    box = host.container()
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
        "Reset every plot setting, Filters & highlights included. Annotations, trial "
        "filters, data and the selected trial are kept."
    )
    yes, no = st.columns(2)
    if yes.button(
        f"{ICONS['reset']} Reset it",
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


def _plot_history_owner(session) -> str:
    from .dataset_identity import dataset_share_id

    token = session.get("data_source_choice", "")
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
        for key, value in _capture_quick_view_state().items()
        if not _is_drift_mirror(key)
    }
    settings["single_animate"] = bool(ss.get("single_animate"))
    if ss.get(AUTO_REPLAY_FIXATIONS):
        settings["global_show_fixations"] = True  # Undo restores the displayed replay.
        settings[AUTO_REPLAY_FIXATIONS] = True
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
    return history


def _step_plot_history(redo: bool) -> None:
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
    for key in tuple(keys):
        if key.startswith("?"):
            param = key[1:]
            if key in values:
                st.query_params[param] = values[key]
            else:
                st.query_params.pop(param, None)
            keys.remove(key)
    for key in keys:
        if key in values:
            ss[key] = deepcopy(values[key])
        else:
            ss.pop(key, None)
    for window, user_set in presets.FIX_WINDOWS:
        if window in keys:
            ss[user_set] = window in values
    for key, value in (
        (_QUICK_VIEW_SELECTION_KEY, design.selection),
        (_QUICK_VIEW_CUSTOM_STATE, design.custom),
        (_QUICK_VIEW_DRIFTED_FROM, design.drifted_from),
    ):
        if value is not None:
            ss[key] = deepcopy(value)
        else:
            ss.pop(key, None)
    ss.pop(_QUICK_VIEW_APPLIED_STATE, None)


def render_viz_reset(host) -> None:
    """Undo, redo, or reset the plot from the foot of the Full rail."""
    history = _record_plot_edit()
    row = host.container(horizontal=True, gap="xsmall", key="plot_history_actions")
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
            args=(action == "Redo",),
        )
    row.button(
        f"{ICONS['reset']} Reset",
        key="reset_viz_settings_btn",
        help="Reset every plot setting, Filters & highlights included. Annotations, "
        "trial filters, data and the selected trial are kept.",
        on_click=dialogs.arm,
        args=(dialogs.ResetPlot(),),
    )
    if isinstance(dialogs.armed(), dialogs.ResetPlot):
        _reset_viz_confirmation_dialog()


def _render_saccade_source(form: Form, *, disabled: bool, reason: str) -> None:
    """The Saccades menu's *Source* row: derived or recorded saccades. Shown
    only for fixations that carry recorded ones."""
    text = _gated_help(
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
    with grid, _popover_rows("grid"):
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
                    help=_gated_help(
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
                _numeric_slider(
                    grid_details.columns(_SLIDER_W, vertical_alignment="bottom"),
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
        with hover, _popover_rows("hover"):
            editor = ModelMenu("plot_menu_hover")
            _hover_fields_picker(
                editor,
                "fixation",
                "global_fixation_hover_fields",
                hover_field_options(trial_fixations),
                _rail_names(),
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
                        "Saved HTML includes these text fields. Remove a selection above to omit it."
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
    with legends, _popover_rows("legends"):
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
    with labels, _popover_rows("labels"):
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
                        _title_caption_fields = title_fields(_title_settings_state())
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
                            column_names=_rail_names(),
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
_RAW_AXIS_HELP = "Both axes must be fields available in the raw samples."
_REPLAY_LAYER_HELP = "Keep one replay layer on. Turn another on first."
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
    #: A's raw gaze on this trial, and the samples of the trials shown.
    trial_samples: pd.DataFrame | None
    raw_gaze: pd.DataFrame | None
    #: What the view hands the rail about B, and B's frames while Compare draws B.
    compare_meta: Mapping[str, Any] | None
    secondary: Mapping[str, Any]
    b_fix: pd.DataFrame | None
    b_samples: pd.DataFrame | None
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
    heat_disabled, heat_reason = _mode_gate(facts.mode, in_animation=False)
    heat_nothing = not facts.has_fixations and not facts.has_words
    heat_nothing_note = (
        f"{ICONS['warning']} This trial has no fixations and no word boxes."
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
        "Playback needs samples with recorded timestamps and screen coordinates."
        if raw_disabled
        else ""
    )
    raw_axis_off = (
        not facts.mode.animates
        and facts.has_raw_gaze
        and not (
            charts.drawable_raw_samples(
                facts.fields, facts.trial_samples, facts.primary_fix
            )
            or charts.drawable_raw_samples(facts.fields, facts.b_samples, facts.b_fix)
        )
    )
    return _RawGazeGate(bool(raw_disabled), raw_reason, bool(raw_axis_off))


def _draw_layer_rows(
    layers: DeltaGenerator,
    facts: _RailFacts,
    heat: _HeatmapGate,
    raw: _RawGazeGate,
) -> _LayerRows:
    """The Layers tab's rows: each layer's menu beside its switch."""
    ss = st.session_state
    last_replay_fix = (
        facts.mode.animates
        and not facts.gaze_on
        and not ss.get("global_show_saccades", True)
    )
    last_replay_sac = (
        facts.mode.animates
        and not facts.gaze_on
        and not ss.get("global_show_fixations", True)
    )
    show_fix, fix_grp = _layer_row(
        layers,
        "Fixations",
        icon=ICONS["fixations"],
        slug="fix",
        visibility_key="global_show_fixations",
        on_change=clear_replay_layer_restore,
        disabled=not facts.has_fixations or not facts.has_markers or last_replay_fix,
        help=_greyed_help(
            (not facts.has_fixations, "This trial has no fixations."),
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
            (not facts.has_fixations, "This trial has no fixations."),
            (facts.chart_axes and not facts.has_markers, facts.fix_axis_help),
            (last_replay_sac, _REPLAY_LAYER_HELP),
            (facts.sequence, "Join each reading's fixations in reading order."),
        ),
    )
    # A master switch for the section's layers (text, image), matching
    # Fixations/Saccades. It never touches `global_show_word_labels` /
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
    # the Stimulus popover has no room for. Its switch is `global_show_words`,
    # and the Stimulus master switch does not gate it.
    show_word_boxes, boxes_grp = _layer_row(
        layers,
        "Word boxes",
        icon=ICONS["word_boxes"],
        slug="boxes",
        visibility_key="global_show_words",
        # No word boxes: the popover body's own `_layer_off` caption says it.
        disabled=not facts.has_words or facts.chart_axes,
        help=_greyed_help(
            (not facts.has_words, "This trial has no word boxes."),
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
            (heat.nothing, "This trial has no fixations and no word boxes."),
            (heat.disabled, _ANIMATE_GREYS["heatmap"]),
        ),
        # Nothing to draw: the popover body's own `_layer_off` caption says it.
        note="" if heat.nothing else heat.reason,
    )
    last_replay_raw = bool(
        facts.gaze_on and not (facts.has_fixations and (show_fix or show_saccades))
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
        note=_gated_help(
            ""
            if facts.has_raw_gaze
            else f"{ICONS['warning']} No raw gaze samples to show.",
            raw.reason,
        ),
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
    filter_grp.caption("Choose which fixations and saccades appear in this figure.")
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
    show_order: bool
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
        _popover_rows("fix") as form,
    ):
        primary = st.container()
        fix_marker = detail_section(
            "Marker appearance", key="plot_detail_fix_marker", track=True
        )
        fix_duration = detail_section(
            "Size by duration", key="plot_detail_fix_duration", track=True
        )
        fix_colors = detail_section(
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
            if _details_drawn(layer.menu, fix_colors):
                with fix_colors:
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
    show_order = _draw_fixation_index_rows(form, facts)
    return _FixationPicks(
        color_by, bool(numeric_color), show_order, metric_disabled, metric_reason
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
    by_text = _gated_help(
        "Choose one color, a numeric field for a color scale, or a category "
        "for a separate color per group. Both readings use the same mapping in Compare.",
        metric_reason,
    )
    by_disabled, by_help = form.grey(metric_disabled, by_text)
    # In Compare this group *is* scanpath A's: its colour, size and opacity
    # rows write A's `cmp0_*` keys (the figure-wide ones are inert there),
    # and scanpath B's group follows it. Shape and the duration scale stay
    # shared by both.
    by_col, style_col = _split(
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
    rail_names = _rail_names()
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
        _compare_fix_color_picker(style_col, 0)
    elif color_by == UNIFORM_COLOR_FIELD:
        _dis, _reason = _mode_gate(facts.mode, **_NO_COMPARE_GATE)
        _dis, _tip = form.grey(
            _dis,
            _gated_help("The color of every fixation marker.", _reason),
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
            _gated_help(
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
        _compare_fix_color_picker(form.sub("Outline", _COMPARE_OUTLINE_HELP), 0)
    return color_by, metric_disabled, metric_reason


def _draw_fixation_size_rows(form: Form, facts: _RailFacts, *, uniform: bool) -> None:
    """The fixations' Size and Opacity rows, A's in Compare, with B's group
    after them. ``uniform``: the markers are one colour."""
    # Size / opacity are per-scanpath in Compare (`cmp*_marker_size_range`
    # / `cmp*_opacity` override these there), so they carry its gate.
    _dis, _reason = _mode_gate(facts.mode, **_NO_COMPARE_GATE)
    size_text = "Smallest and largest marker diameter, in px."
    if facts.mode.compares:
        _compare_size_slider(0, size_text)
    else:
        size_help = _gated_help(size_text, _reason)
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
        opac_help = _gated_help(
            "Marker opacity; lower it to see overlapping fixations.",
            _reason,
        )
        _numeric_slider(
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
    show_order, color_col, size_cap_col, size_col = form.check(
        "Fixation index",
        "Number each fixation by its order in the trial.",
        key="global_show_order",
        editor=ModelMenu(),
        split=(0.26, 0.2, 0.18, 0.36),
    )
    # In Compare (and in a dual animation) the index labels are tinted to
    # each scanpath's own colour, so the global colour is inert there.
    _dis, _reason = _mode_gate(facts.mode, **_NO_COMPARE_GATE)
    _dis, _tip = form.grey(
        _dis or not show_order,
        _gated_help("Fixation-index label color.", _reason),
    )
    edit_model(
        color_col.color_picker,
        "Index label color",
        key=GLOBAL_ORDER_FONT_COLOR,
        disabled=_dis,
        help=_tip,
        label_visibility="collapsed",
    )
    _dis, _tip = form.grey(
        not show_order,
        "Index label size, in px.",
    )
    row_label(size_cap_col, "Size", muted=True)
    ModelMenu().draw(
        size_col.number_input,
        "Index label size",
        key=(GLOBAL_ORDER_FONT_SIZE, "__num_px"),
        min_value=ORDER_FONT_SIZE_BOUNDS[0],
        max_value=ORDER_FONT_SIZE_BOUNDS[1],
        step=1,
        disabled=_dis,
        help=_tip,
        label_visibility="collapsed",
    )
    return show_order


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
            or st.session_state.get(f"cmp{idx}_hollow")
            for idx, (drawable, boxes) in enumerate(
                (
                    (facts.primary_markers, facts.primary_words),
                    (facts.secondary_markers, facts.b_has_words),
                )
            )
        )
    else:
        fixed_outline = bool(st.session_state.get("global_hollow_fixations"))
    _render_marker_outline_row(facts.mode.compares, identity_outline=fixed_outline)
    position_text = "Put each index number above its fixation, inside it, or below it."
    _dis, _tip = form.grey(not picks.show_order, position_text)
    edit_model(
        form.row("Number position", position_text)[0].segmented_control,
        "Index label position",
        options=choice("order_label_position").values,
        format_func=str.capitalize,
        key=GLOBAL_ORDER_LABEL_POSITION,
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
            st.caption("No finite values for the fixation color range.")
        else:
            cmin, cmax = float(finite.min()), float(finite.max())
            explicit = _explicit_pair(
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
        _gated_help(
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
    position_help = _gated_help(
        "Where on its line a snapped fixation sits, in line heights: 0 is "
        "the middle, −0.5 the top edge, 0.5 the bottom edge.",
        snap_reason,
    )
    _numeric_slider(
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
                help=_gated_help(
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
        _popover_rows("filter_fix"),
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
        _mark_active_plot_filters(status, windowed)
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
                facts.b_fix, has_words=facts.b_has_words
            )
            if rows.fix.shown and facts.secondary_markers
            else None,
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
        _popover_rows("sac") as form,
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
        width_help = _gated_help("Thickness of the saccade lines. Default 2.", _reason)
        _numeric_slider(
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
    mode_text = _gated_help(
        "One color: all saccades alike. Forward / regression: two colors. By type: "
        "forward, skip, refixation, return sweep and regression.",
        class_reason,
    )
    mode_disabled, mode_help = form.grey(class_disabled, mode_text)
    # In Compare this group *is* scanpath A's, as the Fixations popover's
    # *Marker* group is: its colour, style and width rows write A's
    # `cmp0_*` keys, and scanpath B's group follows the shared Shape row.
    mode_col, swatch_col = _split(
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
            _gated_help("Color of the saccade lines and direction arrows.", _reason),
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
        style_text = _gated_help(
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
    _numeric_slider(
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
    shape_text = _gated_help(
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
    # The arrowheads' size.
    arrow_help = (
        "The arrowheads' size, in px. Default 12."
        if picks.arrows_on
        else f"{ICONS['warning']} Used only with **Direction arrows** on."
    )
    _numeric_slider(
        form.sub("Arrow size", arrow_help),
        "Arrowhead size",
        key="global_saccade_arrow_size",
        min_value=SACCADE_ARROW_SIZE_BOUNDS[0],
        max_value=SACCADE_ARROW_SIZE_BOUNDS[1],
        step=1.0,
        slider_format="%.0f",
        disabled=facts.sequence or not picks.arrows_on,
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
    _cls_dis, _cls_reason = _mode_gate(facts.mode, in_animation=False)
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
                "Saccade styles apply to screen X and Y."
                if facts.chart_axes
                else facts.no_fixations_note or None
            ),
            caption=facts.has_fixations,
        ),
        _popover_rows("filter_sac") as form,
    ):
        form.field(
            "multiselect",
            "Show saccade types",
            display="Types",
            **_saccade_picker("global_saccade_classes"),
            editor=ModelMenu(),
            disabled=_cls_dis,
            help=_gated_help(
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
    show_labels = bool(st.session_state.get("global_show_word_labels", True))
    stim_text_slot = None
    with (
        layer.menu,
        _layer_off(
            "Stimulus",
            off=facts.chart_axes or not layer.shown,
            reason=_SCREEN_HELP if facts.chart_axes else None,
        ),
        _popover_rows("stim") as form,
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
                    key="global_show_word_labels",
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
    # `global_critical_span_style` (the chosen style or "None"),
    # which is what deep links / Share / restore carry. The on/off and
    # the style are shadows of it (`shadow_widget_key`): Undo, a design
    # or a settings file changes it without them, and under fixed keys
    # a closed menu would send back the switch and style it last
    # showed, and their callbacks would write that old style back.
    canonical = st.session_state.get("global_critical_span_style", "None")
    if canonical in _SPAN_STYLES:
        st.session_state[_SPAN_STYLE_SHOWN_KEY] = canonical
    span_style = st.session_state.get(_SPAN_STYLE_SHOWN_KEY, _SPAN_STYLES[0])
    on_key = shadow_widget_key("highlight_span_on", canonical != "None", seed=False)
    mode_key = shadow_widget_key("highlight_span_mode", span_style, seed=False)

    def _on_span_toggle():
        if on_key not in st.session_state:
            return  # the menu was not drawn: no change to apply
        st.session_state["global_critical_span_style"] = (
            span_style if st.session_state[on_key] else "None"
        )

    def _on_span_mode():
        if mode_key not in st.session_state:
            return
        chosen = st.session_state[mode_key]
        st.session_state[_SPAN_STYLE_SHOWN_KEY] = chosen
        st.session_state["global_critical_span_style"] = chosen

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
        )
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
    style_help = (
        "**Mark text** colors the span's words (needs **Text** on). "
        "**Mark border** outlines the span. **Underline** draws a line beneath each marked word in its text color (needs **Text** on)."
    )
    mode_col, span_color_col = _split(form.sub("Style", style_help), 0.75, 0.25)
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
    critical_span_style = span_mode if span_on else "None"
    st.session_state["global_critical_span_style"] = critical_span_style
    if span_mode == "Mark border":
        edit_model(
            span_color_col.color_picker,
            "Border color",
            key="global_span_border_color",
            disabled=span_off_disabled,
            help=_gated_help(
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


def _draw_stimulus_image_rows(form: Form, facts: _RailFacts, layer: _Layer) -> None:
    """Stimulus image: the Image switch, the upload, and the image's placement."""
    uploaded_img = st.session_state.get("global_stimulus_image_upload")
    upload_uri = _uploaded_image_data_uri(uploaded_img)
    st.session_state["_stimulus_image_upload_uri"] = upload_uri
    can_show_image = facts.has_stimulus_image or upload_uri is not None
    toggle_slot = st.container()
    if _menu_drawn(layer.menu):
        with toggle_slot:
            # `background_image*` are parameters of all three builders — the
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
            "Upload a screenshot of the reading screen. It replaces "
            "the dataset's image and is stretched to fill the monitor; use "
            "Offset and Scale to align it. Not included in Share links.",
        ).file_uploader(
            "Upload a stimulus image",
            type=["png", "jpg", "jpeg", "gif", "webp"],
            key="global_stimulus_image_upload",
            disabled=facts.chart_axes or not layer.shown,
            max_upload_size=upload_limit_mb(),
            label_visibility="collapsed",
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
    _numeric_slider(
        form.sub("Opacity", opacity_help),
        "Image opacity",
        key="global_background_image_opacity",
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
    x_cap, x_col, y_cap, y_col = _split(offset, 0.1, 0.4, 0.1, 0.4)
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
    _numeric_slider(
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
            off=facts.chart_axes or not layer.shown or gate.nothing,
            reason=_SCREEN_HELP
            if facts.chart_axes
            else gate.nothing_note
            if gate.nothing
            else None,
        ),
        _popover_rows("heatmap") as form,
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
    metric_text = _gated_help(
        "These fixations have no durations, so the heatmap counts them."
        if untimed
        else "Dwell time adds fixation durations. Fixation count gives each fixation equal weight.",
        gate.reason,
    )
    metric_disabled_h, metric_help = form.grey(gate.disabled, metric_text)
    (metric_col,) = form.row("Measure", metric_text)
    metric_labels = _rail_names().option_labels(
        ["duration_ms", "counts"], {"counts": "Fixation count"}, roles=True
    )
    heatmap_metric = edit_model(
        metric_col.selectbox,
        "Metric",
        options=["duration_ms", "counts"],
        format_func=metric_labels.__getitem__,
        key="global_heatmap_metric",
        # A pinned range is in the old metric's units: back to auto.
        on_change=partial(forget_color_range, "global_heatmap_range"),
        disabled=metric_disabled_h or untimed,
        help=metric_help,
        label_visibility="collapsed",
    )
    if not facts.mode.compares:
        scale_text = _gated_help("Color scale for the heatmap.", gate.reason)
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
    style_text = _gated_help(
        "Word boxes: color each word box by its fixations. Smoothed: "
        "the fixations blurred with a Gaussian (see Blur), scaled to the "
        "figure's peak. Compare always uses word boxes.",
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
    opacity_help = _gated_help(
        "Heatmap opacity. Auto: 0.5 for Word boxes (0.35 for a trial with "
        "no word boxes) and 0.45 for Smoothed. Untick to set one value "
        "for both styles."
        + (" Shared by both scanpaths." if facts.mode.compares else ""),
        gate.reason,
    )
    auto_col, opacity_col = _split(form.row("Opacity", opacity_help)[0], 0.4, 0.6)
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


def _draw_heatmap_scale_rows(
    form: Form, facts: _RailFacts, gate: _HeatmapGate, picks: _HeatmapPicks
) -> None:
    """Smoothing and scale: the blur, and linear or log scaling."""
    _render_heatmap_blur_row(
        facts.trial_fixations,
        facts.words,
        disabled=gate.disabled
        or facts.mode.compares
        or not picks.has_positions
        or picks.style != "Smoothed",
        reason="Comparison heatmaps use split word boxes."
        if facts.mode.compares
        else gate.reason,
    )
    norm_text = _gated_help(
        "Linear: color follows the value. Log: color follows log(1 + "
        "value), so a few high values don't wash out the rest.",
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
    """The heatmap's colour range, bounded by what a word box maps. ``shown``:
    the Heatmap layer is on."""
    # Bounded by what a word box maps — its summed dwell —
    # not by the longest single fixation, which refixations exceed.
    # The dwell groupby runs only while the heatmap is shown; switched off,
    # the greyed range is drawn from the single-fixation span instead.
    counts = picks.metric == "counts" or picks.untimed
    heat_bounds = (
        _heatmap_bounds_for_rail(facts.trial_fixations, facts.words, counts=counts)
        if shown
        else _cheap_heatmap_bounds(facts.trial_fixations, counts=counts)
    )
    if heat_bounds is not None:
        # The scale starts at 0 (an empty word), as the figure's auto does.
        hmin = 0.0
        hmax = float(math.ceil(heat_bounds[1]))
        hmax_eff = hmax if hmax > hmin else hmin + 1.0
        range_text = ("Fixations per word" if counts else "Word dwell time (ms)") + (
            " at the two ends of the color scale. Auto runs from 0 to the "
            "trial's highest value. You can type values beyond the slider's "
            "range."
        )
        # The smoothed styles scale their density to their own
        # peak, so a range does nothing there — greyed, and kept for Word
        # boxes. Compare always draws word boxes, so it applies again.
        self_scaled = (
            not facts.mode.compares and picks.style in SELF_SCALED_HEATMAP_STYLES
        )
        # Auto (per trial, like the API) until a range is chosen.
        _render_color_range(
            form.sub("Range", range_text),
            "Color range",
            "global_heatmap_range",
            hmin,
            hmax_eff,
            disabled=gate.disabled or self_scaled,
            reason=gate.reason
            or (
                f"{ICONS['warning']} **{picks.style}** is scaled to each "
                "figure's peak, so the range has no effect."
                if self_scaled
                else ""
            ),
            help=range_text,
            slider_format="%d" if counts else "%d ms",
        )

    elif (
        shown
        and not counts
        and facts.trial_fixations is not None
        and not facts.trial_fixations.empty
    ):
        st.caption(
            "No positive finite dwell times are available for the heatmap range."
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
        _popover_rows("rawgaze") as form,
    ):
        primary = st.container()
        sample_color = (
            detail_section("Sample color", key="plot_detail_raw_color")
            if not facts.mode.compares
            else None
        )
        if _menu_drawn(layer.menu):
            with primary:
                size_help = "Diameter of each raw-gaze sample dot, in px."
                _numeric_slider(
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
                _numeric_slider(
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
                    _gated_help(
                        "Name the samples in the plot's legend. Compare names "
                        "each reading's samples with its Legend switch.",
                        legend_reason,
                    ),
                    key="global_show_raw_gaze_legend",
                    editor=ModelMenu(),
                    disabled=gate.disabled or legend_off,
                )

                _draw_raw_gaze_color_rows(form, facts, gate, sample_color)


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
                    )
                ),
            )
    else:
        with sample_color:
            st.caption(
                "A single reading colors samples by recorded time or, when it has no timestamps, by sample order."
            )
            color_text = _gated_help(
                "The flat color for samples that have neither timestamps nor sample order.",
                gate.reason,
            )
            color_disabled, color_help = form.grey(gate.disabled, color_text)
            edit_model(
                form.row("Fallback color", color_text)[0].color_picker,
                "Color",
                key="global_raw_gaze_color",
                disabled=color_disabled
                or facts.trial_samples is None
                or bool(
                    {"timestamp_ms", "sample_index"}.intersection(facts.trial_samples)
                ),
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
            else f"{ICONS['warning']} This trial has no word boxes to draw.",
        ),
        _popover_rows("boxes") as form,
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
                color_col, opacity_col = _split(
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
                color_col, opacity_col = _split(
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
    with menu, _popover_rows("screen"):
        if facts.chart_axes:
            st.caption(
                "To crop the screen or draw a border, choose **Screen X and Y** under **Axes**."
            )
        # The box reads "crop", the wire key "fit to monitor" — its inverse. The
        # box is a shadow re-seeded from the key every run, so links, configs and
        # presets that set the key move it, and only a click writes the key.
        crop_key = "_rail_crop_to_data"
        st.session_state[crop_key] = not st.session_state.get(
            "global_fit_to_monitor", True
        )

        def _apply_crop() -> None:
            if _shadow_key_missing(crop_key):
                return
            st.session_state["global_fit_to_monitor"] = not st.session_state[crop_key]

        cropping = st.checkbox(
            "Crop to data",
            key=crop_key,
            on_change=_apply_crop,
            disabled=facts.chart_axes,
            help=_gated_help(
                "Zoom in on the fixations and word boxes. Turn this off to show the whole screen.",
                chart_reason,
            ),
        )
        frame_shown = edit_model(
            st.checkbox,
            "Show plot border",
            key="global_show_plot_frame",
            disabled=facts.chart_axes,
            help=_gated_help("Draw a thin border around the plot area.", chart_reason),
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
            help=_gated_help(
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


def _axis_presets(
    facts: _RailFacts,
) -> tuple[dict[str, tuple[str, str]], dict[str, tuple[str, str]], bool]:
    """The Axis layout shortcuts, those that chart the raw samples, and whether
    the samples carry recorded times."""
    presets = {
        "Screen X and Y": ("x", "y"),
        "Horizontal position over time": charts.GAZE_OVER_TIME,
        "Vertical position over time": (charts.ELAPSED, "y"),
        "Horizontal position by fixation index": ("order_in_trial", "x"),
        "Vertical position by fixation index": ("order_in_trial", "y"),
        "Duration by fixation index": ("order_in_trial", "duration_ms"),
        "Elapsed time by fixation index": ("order_in_trial", charts.ELAPSED),
        "Fixation index by word number": ("word_id", "order_in_trial"),
    }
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
        ):
            if field in samples:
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
            numeric_field_options(facts.b_fix, facts.b_samples)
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
        axis_disabled, axis_help = _form().grey(
            facts.mode.animates,
            "Animation uses screen coordinates. Choose a static view to edit the axes."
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
    axis_labels = _rail_names().option_labels(facts.numeric_fields, roles=True)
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
            help=axis_help if axis_disabled else None,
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
            help=_gated_help(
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


def render_plot_controls(
    trial_fixations: pd.DataFrame,
    *,
    host=None,
    view_host=None,
    has_raw_gaze: bool = False,
    timed_gaze_available: bool | None = None,
    has_stimulus_image: bool = False,
    trial_samples: pd.DataFrame | None = None,
    compare_meta: dict[str, Any] | None = None,
    raw_gaze: pd.DataFrame | None = None,
    words: pd.DataFrame | None = None,
    fix_range_fixations: pd.DataFrame | None = None,
    canvas_renderer=None,
    slots: dict[str, Any] | None = None,
    has_fixations: bool = True,
    has_words: bool = True,
    title_fields=None,
    mode: Mode | None = None,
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
    """
    # Seed every widget's default before any widget renders (see `_pin`).
    begin_widget_render(
        "plot_menu_grid", "plot_menu_labels", "plot_menu_legends", "plot_menu_hover"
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
        mode = Mode.requested(st.session_state)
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
        or charts.drawable_fixations(fields, primary_fix)
    )
    secondary_markers = (
        b_fix is not None
        and not b_fix.empty
        and (not chart_axes or charts.drawable_fixations(fields, b_fix))
    )
    has_fixations = has_fixations or (b_fix is not None and not b_fix.empty)
    # A trial with no fixations (raw gaze only, or words only) has nothing for
    # the fixation-built controls to act on — Fixations, Saccades, Filters &
    # highlights and its index window — and the samples are never turned into
    # fixations, so they grey with that reason, keeping their values for the
    # next trial that has fixations.
    no_fixations_note = (
        ""
        if has_fixations
        else f"{ICONS['warning']} This trial has no fixations."
        + (
            f" Its gaze samples are under {ICONS['raw_gaze']} **Raw gaze**."
            if has_raw_gaze
            else ""
        )
    )
    from .replay_frames import timed_samples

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
    ):
        ss["global_show_fixations"] = True
        ss[AUTO_REPLAY_FIXATIONS] = True
    facts = _RailFacts(
        mode=mode,
        fields=fields,
        chart_axes=chart_axes,
        trial_fixations=trial_fixations,
        fix_range_fixations=fix_range_fixations,
        words=words,
        trial_samples=trial_samples,
        raw_gaze=raw_gaze,
        compare_meta=compare_meta,
        secondary=secondary,
        b_fix=b_fix,
        b_samples=b_samples,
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
        color_fields=color_fields,
        numeric_fields=numeric_fields,
        highlight_options=highlight_options,
    )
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
        with _using(replace(_form(), label_w=_POPOVER_LABEL_W)):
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
            _collect_compare_styles()
        )
        settings["compare_styles_extra"] = collect_extra_compare_styles(
            len(shown_compare_scanpaths()) - 2
        )
    return settings


# Cached option-list scans for the trial-filter panel. These run on every
# rerun to populate the multiselects; caching them on a cheap frame fingerprint
# keeps them off the hot path on large corpora (full-column unique() scans).
@st.cache_data(show_spinner=False)
def _participant_options(
    _words: pd.DataFrame, _fixations: pd.DataFrame, cache_key
) -> list[str]:
    return sorted(
        set(_words["participant_id"].dropna().astype(str))
        | set(_fixations["participant_id"].dropna().astype(str))
    )


@st.cache_data(show_spinner=False)
def _column_unique_strs(_df: pd.DataFrame, column: str, cache_key) -> list[str]:
    if column not in _df.columns:
        return []
    # Drop missing values, including the literal "nan" a string-coerced optional
    # field leaves for NaN (e.g. ET2 readers with no recorded gender) — a "nan"
    # filter option would be meaningless.
    values = _df[column].dropna().astype(str).unique()
    return sorted(v for v in values if v.strip().lower() not in ("nan", "none", "<na>"))


@st.cache_data(show_spinner=False)
def _numeric_column_bounds(_df: pd.DataFrame, column: str, cache_key):
    """``(lo, hi, distinct)`` over a column's **finite** values, or ``None``.

    The range slider needs finite bounds and at least two distinct values — a
    one-option range control is the same family as the single-option
    ``st.select_slider`` that throws ``RangeError`` in the browser. ``None`` here
    means "render no slider", not "render a degenerate one". Infinities are
    dropped along with NaN: one ``inf`` would otherwise pin the whole slider.

    A full-column scan, hence the cache — keyed on the frame fingerprint by the
    caller, exactly like ``_column_unique_strs``.
    """
    if column not in _df.columns:
        return None
    values = pd.to_numeric(_df[column], errors="coerce")
    finite = values[np.isfinite(values)] if len(values) else values
    if finite.empty:
        return None
    distinct = int(finite.nunique())
    if distinct < 2:
        return None
    lo, hi = finite.min(), finite.max()
    # A whole-numbered column gets whole-numbered bounds, so the slider steps in
    # 1s and reads "3 – 17" rather than "3.00 – 17.00". Streamlit picks int vs
    # float behaviour from the *type* of min_value/max_value, so the decision has
    # to be made here, on the data. `%` on a float that happens to be whole (an
    # int column with NaNs is float64) counts as whole — the point is the values,
    # not the dtype pandas landed on.
    if bool((finite % 1 == 0).all()):
        return int(lo), int(hi), distinct
    return float(lo), float(hi), distinct


@st.cache_data(show_spinner=False)
def _trials_missing_column(_df: pd.DataFrame, column: str, cache_key) -> int:
    """How many trials carry no numeric value for ``column``.

    Counted in *trials*, not rows, because that is the unit the filter keeps or
    drops — and it is what makes the "kept anyway" caption honest.
    """
    if column not in _df.columns or "trial_id" not in _df.columns:
        return 0
    keys = (
        ["participant_id", "trial_id"]
        if "participant_id" in _df.columns
        else ["trial_id"]
    )
    values = pd.to_numeric(_df[column], errors="coerce")
    usable = pd.DataFrame({"_v": np.isfinite(values)})
    for k in keys:
        usable[k] = _df[k].astype(str).to_numpy()
    per_trial = usable.groupby(keys, dropna=False)["_v"].any()
    return int((~per_trial).sum())


@st.cache_data(show_spinner=False)
def _column_present_bools(_df: pd.DataFrame, column: str, cache_key) -> frozenset[Any]:
    if column not in _df.columns:
        return frozenset()
    # Callers pass only bool-dtype columns today (a string "True"/"False"
    # column takes the categorical path); read by meaning anyway, never by
    # truthiness, so a future caller can't hide a class.
    flags = coerce_bool_or_na(pd.Series(_df[column])).dropna()
    return frozenset(bool(v) for v in flags.unique())


def _filter_owner(prefix: str) -> tuple[Any, ...]:
    state = st.session_state
    return state.get("_filters_for"), state.get(
        COMPARE_SOURCE_STATE_KEY
    ) if prefix else None


def _filter_editor(prefix: str) -> ModelMenu:
    return ModelMenu(owner=partial(_filter_owner, prefix))


def _bool_metadata_filter(
    label: str,
    col: str,
    df: pd.DataFrame,
    true_label: str,
    false_label: str,
    key: str,
    host,
    on_change=None,
    prefix: str = "",
    help: str | None = None,
) -> None:
    """Render a friendly multiselect for a boolean metadata column.

    Rendering only — the narrowing value is derived from the widget key by
    ``_compute_trial_filters``. Renders nothing when the column is absent or has
    fewer than two classes."""
    if col not in df.columns:
        return
    present = _column_present_bools(df, col, cache_key=(frame_fingerprint(df), col))
    label_to_val = {true_label: True, false_label: False}
    options = [lbl for lbl, val in label_to_val.items() if val in present]
    if len(options) < 2:
        return
    _seed_filter_widget(key, options, options, prefix=prefix)
    _form().field(
        "multiselect",
        label,
        host=host,
        editor=_filter_editor(prefix),
        vocabulary=tuple(options),
        options=options,
        key=key,
        on_change=on_change,
        help=help or None,
    )


def _bool_filter_narrowing(
    col: str, df: pd.DataFrame, true_label: str, false_label: str, key: str
) -> set[Any] | None:
    """The set of raw bool values to keep for a boolean metadata column, read
    from its widget key — or None when absent / fewer than two classes / the user
    kept everything (no narrowing). The read-side twin of ``_bool_metadata_filter``."""
    if col not in df.columns:
        return None
    present = _column_present_bools(df, col, cache_key=(frame_fingerprint(df), col))
    label_to_val = {true_label: True, false_label: False}
    options = [lbl for lbl, val in label_to_val.items() if val in present]
    if len(options) < 2:
        return None
    chosen = st.session_state.get(key)
    if not chosen or set(chosen) == set(options):
        return None
    vals = {label_to_val[c] for c in chosen if c in label_to_val}
    return vals or None


# What the two values of a well-known boolean condition column mean. A filter's
# *title* is the dataset's own name for its column (`trial_filter_labels`);
# these name its values, and any other boolean column reads Yes / No.
_FILTER_FIELD_LABELS = {
    "question_preview": {"true": "Hunting", "false": "Gathering"},
    "repeated_reading_trial": {"true": "Repeated", "false": "First"},
    "is_correct": {"true": "Correct", "false": "Incorrect"},
}

# Built-in sources (no wizard) auto-offer these known trial-level conditions when
# present; the Upload source uses the fields the user chose in the wizard.
_DEFAULT_FILTER_FIELDS = [
    "question_preview",
    "difficulty_level",
    "repeated_reading_trial",
    "is_correct",
    # Without it the offered set is all-categorical, and no bundled or public
    # corpus would get a range slider. Presentation order is
    # the one numeric trial-level field that is both universal (EyeLink writes it
    # on every export) and worth filtering on — it is how you exclude the start
    # or the tail of a session when you suspect practice or fatigue effects.
    "TRIAL_INDEX",
    # MultiplEYE facets (present only when that corpus is loaded).
    "genre",
    "session",
    "is_practice",
    # A study's design, as the example study states it on every row.
    "reader_group",
    "condition",
    "text_language",
]


#: Every filter-layer namespace in the app. ``""`` is the main trial pool;
#: ``"cmp"`` is compare mode's scanpath B. The empty prefix's
#: clear-sweep uses this to know which keys are *not* its own — without it,
#: "Clear all filters" on A would wipe B too, since ``"filter_"`` is a prefix of
#: ``"cmpfilter_"``. Register a new instance here, not just at its call site.
FILTER_PREFIXES: tuple[Any, ...] = ("", "cmp")


def read_trial_filters(
    prefix: str = "",
    frames: tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame | None] | None = None,
) -> tf.TrialFilters:
    """The trial filters to apply this run.

    ``prefix`` scopes the whole filter layer to one instance. The
    default ``""`` is the main pool; compare mode's scanpath **B** renders with
    ``prefix="cmp"``
    so it can be narrowed on *its own* dataset's columns, which A's filters may
    not even have.

    Computed last run by ``render_trial_filters`` and stashed in a *plain*
    session_state value (not a widget key), so it survives runs where the filter
    panel itself isn't rendered — e.g. when a non-Scanpath view is active on the
    top nav. ``main()`` reads this *before* the tab renders, so filtering
    stays global across every view. A value of another class under that key
    (one a reloaded module left behind) is derived again from ``frames``, the
    ``(words, fixations, raw_gaze)`` the panel filters, and stashed; without
    them it reads as no filter.
    """
    key = f"{prefix}_trial_filters"
    stored = st.session_state.get(key)
    if isinstance(stored, tf.TrialFilters):
        return stored
    if stored is None or frames is None:
        return tf.TrialFilters()
    st.session_state[key] = derived = _compute_trial_filters(*frames, prefix=prefix)
    return derived


def clear_trial_filters(prefix: str = "") -> None:
    """Reset every trial filter to "no constraint" (the one-click escape).

    All of them — the Narrow-by multiselects, the More-popover condition filters,
    and the annotation filters — live under the ``filter_`` key prefix, so
    dropping those keys is the whole reset: each widget re-seeds to its own empty
    default (an empty multiselect means *no* narrowing) on the next render. The
    derived results and the cross-view mirror are cleared with them so the same
    run already sees an unfiltered pool.

    Safe to call as a button ``on_click``: callbacks run before the rerun
    instantiates the widgets, so removing their keys doesn't trip Streamlit's
    "set after instantiation" guard.
    """
    for key in _own_filter_keys(prefix):
        del st.session_state[key]
    st.session_state.pop(f"{prefix}_trial_filters", None)
    st.session_state.pop(f"{prefix}_trial_filters_raw", None)


#: Stable container for the trial funnel and its active-filter indicator.
FILTER_POPOVER_KEY = "iconpop_filter_trials"


def _own_filter_keys(prefix: str) -> list[Any]:
    """Filter widget keys belonging to ``prefix`` and to no *longer* prefix.

    A prefix-blind sweep would be wrong with two filter sets: ``"filter_"`` is
    a prefix of ``"cmpfilter_"``, so clearing A's filters would silently wipe
    B's as well.
    Matching forwards is not enough — the empty prefix has to explicitly skip
    keys carrying a known namespace.
    """
    own = f"{prefix}filter_"
    foreign = tuple(f"{p}filter_" for p in FILTER_PREFIXES if p and p != prefix)
    return [
        k
        for k in list(st.session_state)
        if str(k).startswith(own) and not (prefix == "" and str(k).startswith(foreign))
    ]


def reset_viz_settings() -> None:
    """Put every visualization setting back to the app's defaults.

    The mechanism is ``clear_trial_filters``' — delete the widget keys and let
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

    Deep links re-apply: ``url_state._apply_url_preset`` seeds from
    ``st.query_params`` at the top of every rerun, so on a page opened from a
    Share link, deleting the keys alone would let the link reinstate itself on
    the very next run. The viz params are stripped from the query string here;
    the selection params (source / participant / trial) are left, so a reset
    keeps you on the trial you were looking at.
    """
    from . import session_keys as _sk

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
    for key in keys:
        st.session_state.pop(key, None)
    # Re-seeding is source-driven for these two (see app.seed_canvas_state);
    # dropping the guard makes the canvas / font snap back to the source's
    # authoritative monitor on the next run rather than sticking at the old size.
    st.session_state.pop("_canvas_seeded_for", None)
    st.session_state.pop("_font_seeded_for", None)
    st.session_state.pop("_palette_picked", None)
    # The highlight's style comes back to the first one, as on a fresh start.
    st.session_state.pop(_SPAN_STYLE_SHOWN_KEY, None)
    st.session_state.pop(_PRE_ILLUSTRATION_STATE, None)
    forget_set_aside_values()
    # And the raw-gaze layer's dataset default, the same way.
    _forget_raw_gaze_default(st.session_state)
    _drop_linked_view_params()


def clear_trial_filter(
    *keys: str, prefix: str = "", frames: tuple[Any, ...] | None = None
) -> None:
    """Reset *one* trial filter — the same mechanism as the reset-all.

    Deleting the widget's key is the correct reset for every filter shape here,
    because each re-seeds to its own "no constraint" default on the next render:
    an empty multiselect for Narrow-by, *all* values selected for a condition,
    unchecked for Favorites. Safe as a button ``on_click`` for the same reason
    :func:`clear_trial_filters` is.

    Only ``keys`` leave the ``_trial_filters_raw`` mirror. The
    empty-pool panel, the one caller, replaces the view and its filter funnel,
    so on that run Streamlit has dropped every filter widget's key and the
    mirror is all that remembers the *other* filters; dropping it whole would
    clear them all. With ``frames`` (the ``(words, fixations)`` the funnel filters)
    the survivors are seeded back into their widget keys and the result is
    re-derived, so the next run applies them instead of one run later.
    """
    raw_key = f"{prefix}_trial_filters_raw"
    mirror = dict(st.session_state.get(raw_key) or {})
    # A range's *Keep unknown values* choice is part of that filter, so it
    # goes with it.
    for key in (*keys, *(keep_unknown_key(k) for k in keys)):
        st.session_state.pop(key, None)
        mirror.pop(key, None)
    st.session_state[raw_key] = mirror
    if frames is None:
        st.session_state.pop(f"{prefix}_trial_filters", None)
        return
    for key, value in mirror.items():
        st.session_state.setdefault(key, value)
    st.session_state[f"{prefix}_trial_filters"] = _compute_trial_filters(
        *frames, prefix=prefix
    )


def has_active_trial_filters(prefix: str = "") -> bool:
    """Whether any trial filter is currently narrowing the pool."""
    return bool(read_trial_filters(prefix).filters)


#: The titles of the filters whose session key is not
#: ``filter_<column>``; every other one is titled by its column.
_FILTER_KEY_LABELS = {
    "filter_participants": "Participant",
    "filter_text_id": "Text",
    "filter_favorites": "Favorites only",
    "filter_req_tags": "With any of these tags",
    "filter_exc_tags": "Excluding tags",
}

#: Each grain's metadata-filter key stem (:func:`metadata_filter_key`).
_METADATA_FILTER_STEM = {
    "participant": "filter_meta_",
    "trial": "filter_trialmeta_",
    "text": "filter_textmeta_",
}
#: The same stems, longest first so ``filter_meta_`` cannot claim a
#: ``filter_metadata_…`` column.
_METADATA_FILTER_STEMS = tuple(
    sorted(_METADATA_FILTER_STEM.values(), key=len, reverse=True)
)


def _is_number(value) -> bool:
    return isinstance(value, (int, float, np.integer, np.floating)) and not isinstance(
        value, (bool, np.bool_)
    )


def describe_filter_keys(
    keys, values, label_for: Callable[[str], str], prefix: str = ""
) -> list[dict[str, Any]]:
    """One ``{"field", "values" | "range"}`` entry per filter that narrows.

    Pure: ``values`` maps a key to its widget value and ``label_for`` titles it.
    A key whose value no longer narrows (an emptied multiselect) is skipped, so
    the list says exactly what is constraining the pool. A range is a
    two-number tuple, or a two-number list under a range or metadata key —
    a categorical multiselect also holds a list. ``Favorites only`` has
    neither values nor range: it is on or absent.

    A range also says what happens to the records with no value —
    ``"unknown": "kept"`` or ``"excluded"``, from its *Keep unknown values*
    choice (``values`` holds it under :func:`keep_unknown_key`). A constant
    field has no range to slide, so its entry is only ``"unknown":
    "excluded"``: that choice is the whole filter.
    """
    items: list[dict[str, Any]] = []
    for key in keys:
        value = values.get(key)
        bare = key[len(prefix) :] if prefix and key.startswith(prefix) else key
        if bare == "filter_favorites":
            if value:
                items.append({"field": label_for(key)})
            continue
        unknown = "excluded" if values.get(keep_unknown_key(key)) is False else "kept"
        ranged = isinstance(value, tuple) or (
            isinstance(value, list)
            and (bare.endswith("_range") or bare.startswith(_METADATA_FILTER_STEMS))
        )
        if ranged and len(value) == 2 and all(_is_number(v) for v in value):
            items.append(
                {
                    "field": label_for(key),
                    "range": [float(value[0]), float(value[1])],
                    "unknown": unknown,
                }
            )
            continue
        if value is None and unknown == "excluded":
            items.append({"field": label_for(key), "unknown": unknown})
            continue
        if isinstance(value, (list, tuple, set)) and value:
            items.append({"field": label_for(key), "values": [str(v) for v in value]})
    return items


def active_filter_items(
    words: pd.DataFrame, fixations: pd.DataFrame, *, prefix: str = ""
) -> list[dict[str, Any]]:
    """What is narrowing the pool this run, one entry per filter.

    Read from the filters ``app.main`` filtered with (``read_trial_filters``),
    so the list always matches the counts beside it, and named by the widget
    keys each filter carries. The values are the widgets', falling back to
    the ``_trial_filters_raw`` mirror on a run where the panel has not drawn
    them yet — the labels the user picked, not the raw booleans a condition
    filter resolves to.
    """
    keys = read_trial_filters(prefix).widget_keys
    if not keys:
        return []
    values = dict(st.session_state.get(f"{prefix}_trial_filters_raw") or {})
    live = [*keys, *(keep_unknown_key(k) for k in keys)]
    values.update({k: st.session_state[k] for k in live if k in st.session_state})
    names = _rail_names()
    labels = trial_filter_labels(words, fixations, names=names)

    def label_for(key: str) -> str:
        from scanpath_studio import metadata as md

        bare = key[len(prefix) :] if prefix and key.startswith(prefix) else key
        if bare in _FILTER_KEY_LABELS:
            return _FILTER_KEY_LABELS[bare]
        for stem in _METADATA_FILTER_STEMS:
            if bare.startswith(stem):
                return md.field_label(bare[len(stem) :])
        col = bare.removeprefix("filter_")
        if col.endswith("_range") and col.removesuffix("_range") in labels:
            col = col.removesuffix("_range")
        return labels.get(col) or names.field_label(col)

    return describe_filter_keys(keys, values, label_for, prefix)


def format_filter_item(item: dict[str, Any], *, max_values: int = 3) -> str:
    """``Participant: p1, p2`` / ``Trial index: 3–10`` / ``Favorites only``.

    A filter that leaves out the records with no value says so:
    ``Score: 80–100 (unknown values excluded)``.
    """
    excluded = item.get("unknown") == "excluded"
    if "range" in item:
        lo, hi = item["range"]
        text = f"{item['field']}: {lo:,.10g}–{hi:,.10g}"
        return f"{text} (unknown values excluded)" if excluded else text
    if excluded and not item.get("values"):
        return f"{item['field']}: unknown values excluded"
    values = list(item.get("values") or ())
    if not values:
        return str(item["field"])
    shown = ", ".join(values[:max_values])
    if len(values) > max_values:
        shown += f" +{len(values) - max_values} more"
    return f"{item['field']}: {shown}"


# --- Trial summary chips (the "Field = Value" strip above the plot) ----------
# Sensible default chips: trial identity + the common OneStop conditions + the
# computed trial-level summary stats. The "@"-prefixed keys are virtual fields
# computed per trial in
# `tabs._render_trial_condition_chips` (see SUMMARY_CHIP_FIELDS).
_CHIP_DEFAULT_CONDITIONS = [
    "difficulty_level",
    "question_preview",
    "repeated_reading_trial",
    "is_correct",
    # MultiplEYE facets + reader metadata (present only for that corpus).
    "genre",
    "session",
    "pp_age",
    "pp_gender",
    # A study's design (the example study's).
    "reader_group",
    "condition",
]
# Virtual chip fields → label. These are computed per trial (not data columns)
# and always trial-level.
SUMMARY_CHIP_FIELDS = {
    # The sum of the fixation durations (or the recorded dwell time),
    # not the time spent on the trial — that is the next chip. The key says
    # "reading time" because saved chip lists carry that name.
    "@reading_time_s": "Total fixation time (s)",
    "@trial_duration_s": "Trial duration (s)",
    "@word_count": "Number of words",
    "@fixation_count": "Number of fixations",
    "@in_text_fixations": "Fixations in word boxes",
    # A raw-gaze trial's own headline number. Written only for a trial
    # that has samples (`tabs._summary_rows`), so a dataset without raw gaze
    # never shows it.
    "@gaze_sample_count": "Number of gaze samples",
}
#: What each summary chip counts, as its tooltip.
SUMMARY_CHIP_HELP = {
    "@reading_time_s": "The trial's recorded dwell time if the data has one, "
    "otherwise the sum of its fixation durations.",
    "@trial_duration_s": "From the first fixation's onset to the last fixation's "
    "end, saccades included. Shown only when the data has fixation onsets.",
}
#: …and the ones shown by default. The other two (word count, in-text count)
#: are offered in *Available* like any other field: every summary chip on the
#: strip would crowd out the conditions beside them. Word count is a property
#: of the text rather than of the reading, and the in-text count only means
#: something when you are already chasing a geometry problem.
#:
#: A summary chip is drawn only for a number the trial has, so a trial with
#: fixations and no samples shows no gaze-sample chip, and a raw-gaze-only
#: trial — whose reading time and fixation count were never measured and are
#: left out — shows the one count it has.
_CHIP_DEFAULT_SUMMARY = (
    "@reading_time_s",
    "@trial_duration_s",
    "@fixation_count",
    "@gaze_sample_count",
)


def _trial_level_columns(words: pd.DataFrame, fixations: pd.DataFrame) -> set[Any]:
    """Columns that are constant within a trial (so a single chip value is
    meaningful), sampled from the first trial only — cheap, and trial-level-ness
    is essentially a property of the dataset, not the specific trial. A column
    counts as trial-level when it has ≤1 distinct value within that sample trial.
    """
    level: set[Any] = set()
    src = fixations if (fixations is not None and not fixations.empty) else words
    if (
        src is None
        or src.empty
        or "participant_id" not in src.columns
        or "trial_id" not in src.columns
    ):
        return level
    pid, tid = str(src["participant_id"].iloc[0]), str(src["trial_id"].iloc[0])
    for frame in (words, fixations):
        if (
            frame is None
            or frame.empty
            or "participant_id" not in frame.columns
            or "trial_id" not in frame.columns
        ):
            continue
        sub = frame[
            (frame["participant_id"].astype(str) == pid)
            & (frame["trial_id"].astype(str) == tid)
        ]
        if sub.empty:
            continue
        for col in sub.columns:
            if sub[col].nunique(dropna=True) <= 1:
                level.add(col)
    return level


def _chip_field_options(words, fixations, trial_level: set[Any]) -> list[str]:
    """Pickable chip fields: participant + a text id + the data's *trial-level*
    columns + the computed summary fields. Non-trial-level columns (per-word /
    per-fixation) are intentionally excluded — a single chip value for them would
    be misleading."""
    cols: list[str] = []

    def add(c: str) -> None:
        # One chip per role — `unique_trial_id` beside `trial_id` would
        # be a second "Trial", told apart only by an internal name.
        role = cn.ROLE_LABELS.get(c)
        if role is not None and any(cn.ROLE_LABELS.get(x) == role for x in cols):
            return
        if c and c not in cols:
            cols.append(c)

    if "participant_id" in words.columns or "participant_id" in fixations.columns:
        add("participant_id")
    add(text_column(words) or "")
    for c in list(words.columns) + list(fixations.columns):
        if c in trial_level and c not in INTERNAL_COLUMNS:
            add(c)
    # Metadata at every grain is constant within a trial — a reader's, a
    # trial's or a text's attribute does not vary inside one reading — so it
    # belongs in this list on exactly the same terms as a trial-level recorded
    # column, with no allowlist of its own.
    for grain in _METADATA_FILTER_STEM:
        for field in metadata_fields(grain):
            add(field.name)
    cols.extend(SUMMARY_CHIP_FIELDS)
    return cols


def unique_field_labels(columns, label_of) -> dict[str, str]:
    """``{column: label}`` with every label distinct, in ``columns``' order.

    Two columns can share a label — `text_id` and `unique_text_id` read from
    one column of the user's file — so the first keeps its label and each later
    one adds its column name: "PARAGRAPH (unique_text_id)". The ✏️ chip editor
    needs this to stay invertible; the trial filters use it so two sliders over
    different
    columns never carry the same title.
    """
    labels: dict[str, str] = {}
    taken: set[str] = set()
    for column in columns:
        if column in labels:
            continue
        base = label_of(column)
        label = base if base not in taken else f"{base} ({column})"
        taken.add(label)
        labels[column] = label
    return labels


def chip_field_label(col: str, names: cn.ColumnNames | None = None) -> str:
    """What a chip field is called, on the chip and in ✏️ Edit chips alike.

    A summary statistic keeps the app's name (`SUMMARY_CHIP_FIELDS`); a data
    column is shown under the dataset's own name. ``names`` is the
    map to read, the open dataset's by default (Compare's B passes its own).
    """
    if col in SUMMARY_CHIP_FIELDS:
        return SUMMARY_CHIP_FIELDS[col]
    return (names if names is not None else _rail_names()).field_label(col)


def field_help(col: str, names: cn.ColumnNames | None = None) -> str:
    """The tooltip beside a field's name: the bundled demo's
    description of its own column, and a role's source column
    ("from RECORDING_SESSION_LABEL"). ``""`` when there is neither."""
    if col in SUMMARY_CHIP_FIELDS:
        return SUMMARY_CHIP_HELP.get(col, "")
    names = names if names is not None else _rail_names()
    note = (
        cn.DEMO_COLUMN_NOTES.get(col, "")
        if st.session_state.get("data_source_choice") == DEMO_CHOICE
        else ""
    )
    source = names.source_tooltip(col)
    if source:
        source = source[:1].upper() + source[1:] + "."
    return " ".join(part for part in (note, source) if part)


def _default_chip_fields(available: list[str], text_col: str | None) -> list[str]:
    """The chips a reading opens with: its participant, its text when the
    dataset names texts (``text_col``, `data.text_column`), the common
    conditions and the summary fields."""
    wanted = (
        ["participant_id"]
        + ([text_col] if text_col else [])
        + _CHIP_DEFAULT_CONDITIONS
        + list(_CHIP_DEFAULT_SUMMARY)
    )
    return [f for f in wanted if f in available]


def render_trial_chip_picker(
    words: pd.DataFrame, fixations: pd.DataFrame, host
) -> None:
    """Render the inline **Edit chips** control: choose which ``Field = Value``
    chips appear above the scanpath and **drag to reorder** them.

    Two drag buckets — *Shown* (in display order) and *Available* — via
    ``streamlit_sortables.sort_items``: drag a field between buckets to show / hide
    it, and within *Shown* to reorder. The resulting order is written to the plain
    session key ``trial_chip_fields`` (read by ``tabs._render_trial_condition_chips``).

    Only *trial-level* fields are offered (constant within a trial) plus the
    computed summary stats, so a chip never shows a per-word column whose single
    value would mislead. The trial-level set is computed once (sampling the first
    trial) and cached per column-signature; a **Refresh** button recomputes it.
    Default seeded once (participant + text + common conditions + summary)."""
    # Cached per column-signature (stable across trials / filters within a
    # dataset), recomputed on a dataset/column change or Refresh. Shared with
    # the numeric range filters, which gate on the same answer.
    # The field universe also depends on the attached participant table, so it
    # is part of the signature — attaching or detaching a table changes what the
    # picker offers, and without this the component would keep a drag order
    # built from the old set.
    signature = (
        tuple(words.columns),
        tuple(fixations.columns),
        *(
            tuple(field.name for field in metadata_fields(grain))
            for grain in _METADATA_FILTER_STEM
        ),
    )
    available = _chip_field_options(
        words, fixations, cached_trial_level_columns(words, fixations)
    )
    if not available:
        return

    # Display labels must be unique to stay invertible: two fields can share a
    # name (`text_id` and `unique_text_id` read from one column), so disambiguate.
    names = _rail_names()
    key_to_label = unique_field_labels(
        available, lambda col: chip_field_label(col, names)
    )
    label_to_key = {label: key for key, label in key_to_label.items()}

    # Current selection/order, pruned to what's available + seeded once.
    if "trial_chip_fields" in st.session_state:
        st.session_state["trial_chip_fields"] = [
            f for f in st.session_state["trial_chip_fields"] if f in available
        ]
    st.session_state.setdefault(
        "trial_chip_fields", _default_chip_fields(available, text_column(words))
    )
    selected = list(st.session_state["trial_chip_fields"])
    hidden = [k for k in available if k not in selected]

    host.caption(
        "Drag fields between **Shown** and **Available**, and reorder within "
        "**Shown**. Shown fields appear in the trial summary above the "
        "scanpath; set their colors below the list."
    )
    buckets = [
        {
            "header": "Shown · drag to reorder",
            "items": [key_to_label[k] for k in selected],
        },
        {"header": "Available", "items": [key_to_label[k] for k in hidden]},
    ]
    with host:
        # Key varies with the field universe so the component re-mounts (rather than
        # keeping a stale drag order) when the dataset / columns change, and
        # with the labels — the component hands back the labels it holds, so
        # one renamed by ✏️ Edit dataset → Save would otherwise drop its chip.
        result = sort_items(
            buckets,
            multi_containers=True,
            direction="vertical",
            key="trial_chip_sort_"
            f"{abs(hash((signature, tuple(key_to_label.items()))))}",
        )
    shown_labels = result[0]["items"] if result else []
    st.session_state["trial_chip_fields"] = [
        label_to_key[lbl] for lbl in shown_labels if lbl in label_to_key
    ]
    host.button(
        f"{ICONS['refresh']} Refresh fields",
        key="trial_chip_refresh",
        help=(
            "Refresh the list of fields with one value per trial. Use this if fields "
            "are missing or the list does not match the current data."
        ),
        on_click=lambda: st.session_state.pop("_trial_level_cache", None),
    )

    # Per-chip colour: any dataset's condition chips can be highlighted.
    # `#EEF2F7` must match `tabs._CHIP_NEUTRAL_BG`: a chip at it has no
    # override. The ✕ beside a highlighted chip puts it back there, so
    # nobody has to pick that exact gray by hand.
    _neutral = "#EEF2F7"
    shown_now = st.session_state["trial_chip_fields"]
    if shown_now:
        host.caption("Field colors: an optional highlight for each shown field.")
        colors = dict(st.session_state.get("trial_chip_colors") or {})
        generations = dict(st.session_state.get("_trial_chip_color_gen") or {})

        def _reset_to_gray(field: str) -> None:
            # A fresh key gives the field a new picker, drawn at the default
            # gray, which the loop below reads as "no highlight". Writing the
            # old key would not hold: the picker sits in a popover, and the
            # browser would send its old color back.
            stored = dict(st.session_state.get("trial_chip_colors") or {})
            stored.pop(field, None)
            st.session_state["trial_chip_colors"] = stored
            gens = dict(st.session_state.get("_trial_chip_color_gen") or {})
            gens[field] = gens.get(field, 0) + 1
            st.session_state["_trial_chip_color_gen"] = gens

        for key in shown_now:
            label_col, swatch_col, clear_col = host.columns(
                [3, 1, 1], vertical_alignment="center"
            )
            label_col.caption(key_to_label[key])
            generation = generations.get(key, 0)
            widget_key = f"trial_chip_color_{key}" + (
                f"_{generation}" if generation else ""
            )
            # The stored color is the picker's value on every run, never only
            # the first. The menu's pickers mount in the browser only when it
            # opens, and one the browser has not shown yet mounts at the value
            # sent as its default and sends that back on the next rerun.
            # Without `value=`, that default is Streamlit's black. Nothing
            # writes this key, so the value never meets a Session State write.
            picked = swatch_col.color_picker(
                key_to_label[key],
                value=colors.get(key) or _neutral,
                key=widget_key,
                label_visibility="collapsed",
                help="Highlight this field in a color.",
            )
            if picked.lower() == _neutral.lower():
                colors.pop(key, None)
            else:
                colors[key] = picked
            clear_col.button(
                spoken(f"Reset the color of {key_to_label[key]}"),
                icon=ICONS["close"],
                key=f"trial_chip_color_clear_{key}",
                help="Back to the default gray.",
                disabled=key not in colors,
                on_click=_reset_to_gray,
                args=(key,),
            )
        st.session_state["trial_chip_colors"] = colors


def _seed_filter_widget(
    key: str, options: list[Any], default: list[Any], *, prefix: str = ""
) -> None:
    """Restore a filter selection, keeping values available in the current dataset."""
    state = st.session_state
    if key in state:
        _drop_stale_multi(key, options)
        if key in state:
            return
    mirror = state.get(f"{prefix}_trial_filters_raw", {})
    allowed = set(options)
    kept = [v for v in mirror.get(key, ()) if v in allowed]
    state[key] = kept or list(default)


def _seed_range_widget(col: str, lo, hi, *, prefix: str = "") -> None:
    """Pre-seed a range slider from the persistent mirror, clamped to the column.

    The range twin of :func:`_seed_filter_widget`, and it needs its own because
    the stored value is a *pair*, not a list of options to intersect. A stored
    range outside the current column's extent (a dataset switch, or a filter that
    shrank the pool) is clamped rather than dropped, so the slider never renders
    a value Streamlit would reject.

    The seeded pair keeps ``lo``/``hi``'s own type: Streamlit reads int-vs-float
    slider behaviour off the values, so seeding ``(0.0, 10.0)`` for an integer
    column would put it back on decimal steps.
    """
    cast = int if isinstance(lo, int) and isinstance(hi, int) else float
    key = _range_filter_key(col, prefix)

    def _clamped(pair) -> tuple[Any, ...]:
        return (
            cast(min(max(pair[0], lo), hi)),
            cast(min(max(pair[1], lo), hi)),
        )

    if key in st.session_state:
        stored = st.session_state[key]
        if isinstance(stored, (tuple, list)) and len(stored) == 2:
            st.session_state[key] = _clamped(stored)
            return
    mirror = st.session_state.get(f"{prefix}_trial_filters_raw", {})
    stored = mirror.get(key)
    if isinstance(stored, (tuple, list)) and len(stored) == 2:
        st.session_state[key] = _clamped(stored)
    else:
        st.session_state[key] = (lo, hi)


def _filter_fields_for(words: pd.DataFrame, fixations: pd.DataFrame) -> list[Any]:
    """Trial-level condition columns to offer as filters (wizard-chosen for an
    upload, else the built-in defaults present in the data)."""
    filter_fields = st.session_state.get("wizard_filter_fields")
    if filter_fields is None:
        filter_fields = [
            c
            for c in _DEFAULT_FILTER_FIELDS
            if c in words.columns or c in fixations.columns
        ]
    return filter_fields


def cached_trial_level_columns(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> set[Any]:
    """``_trial_level_columns`` memoized per column-signature for this session.

    Trial-level-ness is a property of the dataset's shape, so the signature is
    the two frames' column tuples — stable across trials and filters. Shared by
    the ✏️ Edit chips picker and the numeric range filters, which need the *same*
    answer: a column that varies inside a trial would filter rows rather than
    trials, silently cutting a scanpath in half.
    """
    signature = (tuple(words.columns), tuple(fixations.columns))
    cache = st.session_state.get("_trial_level_cache")
    if not cache or cache.get("signature") != signature:
        cache = {
            "signature": signature,
            "fields": _trial_level_columns(words, fixations),
        }
        st.session_state["_trial_level_cache"] = cache
    return cache["fields"]


def _range_filter_key(col: str, prefix: str = "") -> str:
    """Session key of ``col``'s range slider (prefix-scoped).

    Under the ``filter_`` prefix on purpose: that is what gets it swept by
    *✕ Clear all filters* and kept out of compare-mode B's namespace for free.
    """
    return f"{prefix}filter_{col}_range"


#: The stem a range filter's *Keep unknown values* key carries after
#: ``filter_`` — see :func:`keep_unknown_key`.
_KEEP_UNKNOWN_STEM = "keepunknown_"


def keep_unknown_key(range_key: str) -> str:
    """Session key of the *Keep unknown values* choice beside a range filter.

    ``filter_score_range`` → ``filter_keepunknown_score_range``,
    ``cmpfilter_meta_age`` → ``cmpfilter_keepunknown_meta_age``. Under the
    filter layer's own ``…filter_`` prefix, so *✕ Clear all filters*, the
    ``_trial_filters_raw`` mirror and compare-mode B's namespace treat it as
    one more filter key without being taught about it. A plain session key:
    trial filters travel in no share link or settings file, so it is not a
    wire key either. ``True`` (or absent) keeps the records with no value —
    the default; ``False`` leaves them out.
    """
    head, sep, rest = range_key.partition("filter_")
    if not sep or rest.startswith(_KEEP_UNKNOWN_STEM):
        return range_key
    return f"{head}filter_{_KEEP_UNKNOWN_STEM}{rest}"


def _keeps_unknown(range_key: str, prefix: str = "") -> bool:
    """The *Keep unknown values* choice for ``range_key``, mirror as fallback."""
    key = keep_unknown_key(range_key)
    if key in st.session_state:
        return st.session_state[key] is not False
    mirror = st.session_state.get(f"{prefix}_trial_filters_raw") or {}
    return mirror.get(key, True) is not False


def _render_keep_unknown(
    host, range_key: str, *, unknown: int, noun: str, prefix: str, on_change
) -> None:
    """The *Keep unknown values* checkbox under a range, and what it does.

    Drawn only when some record has no value — with none, there is nothing to
    keep or leave out, and the stale choice is dropped so it cannot narrow a
    pool where it means nothing. The caption names how many records it
    concerns, in the unit the filter keeps or drops.
    """
    key = keep_unknown_key(range_key)
    if unknown <= 0:
        st.session_state.pop(key, None)
        return
    if key not in st.session_state:
        mirror = st.session_state.get(f"{prefix}_trial_filters_raw") or {}
        st.session_state[key] = mirror.get(key, True) is not False
    _form().field(
        "checkbox",
        "Keep unknown values",
        host=host,
        editor=_filter_editor(prefix),
        key=key,
        on_change=on_change,
        help=f"On: {noun}s with no value are kept whatever the range. "
        f"Off: only {noun}s with a value in the range are kept.",
    )
    plural = f"{unknown:,} {noun}{'s' if unknown != 1 else ''}"
    one = unknown == 1
    verb = "has" if one else "have"
    if st.session_state[key]:
        fate = "and is kept" if one else "and are kept"
    else:
        fate = "and is left out" if one else "and are left out"
    host.caption(f"{plural} {verb} no value {fate}.")


def _render_fixed_value(host, label: str, value: float, noun: str) -> None:
    """A numeric field with one value: shown as that value, not a slider.

    Streamlit refuses a slider whose ends are equal, and there is no range to
    pick anyway.
    """
    host.caption(f"**{label}**: {value:,.10g} for every {noun} that has a value.")


def _numeric_filter_fields(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> dict[str, tuple[Any, ...]]:
    """Which of the offered filter fields render as a *range*, and over what.

    Maps column → ``(frame, lo, hi)``. The set of columns the panel offers does
    **not** grow — this only auto-detects the *dtype* of what
    ``_filter_fields_for`` already returns, so a numeric one renders as a
    two-ended slider instead of a multiselect with one option per distinct float.
    That also bounds the panel's size: a range takes the row the field had anyway.

    Two gates, both load-bearing. **Trial-level**: a column that varies inside a
    trial (fixation duration, word surprisal) would filter *rows*, not trials —
    that is the plot's Filters & highlights territory, not this one. **Two
    distinct finite values**: fewer, and there is no range to pick.
    """
    trial_level = cached_trial_level_columns(words, fixations)
    fields: dict[str, tuple[Any, ...]] = {}
    for col in _filter_fields_for(words, fixations):
        if col not in trial_level:
            continue
        frame = words if col in words.columns else fixations
        if col not in frame.columns or pd.api.types.is_bool_dtype(frame[col]):
            continue
        if not pd.api.types.is_numeric_dtype(frame[col]):
            continue
        bounds = _numeric_column_bounds(
            frame, col, cache_key=(frame_fingerprint(frame), col)
        )
        if bounds is None:
            continue
        lo, hi, _distinct = bounds
        fields[col] = (frame, lo, hi)
    return fields


def metadata_filter_key(name: str, prefix: str = "", grain: str = "participant") -> str:
    """Session key of a metadata filter, for one grain's field.

    Under the ``filter_`` prefix like every other trial filter, which is what
    gets it swept by *✕ Clear all filters*, mirrored into
    ``_trial_filters_raw``, and kept out of compare-mode B's namespace — all
    for free, rather than by teaching each of those about a new field kind.
    Each grain has its own stem (``filter_meta_``, ``filter_trialmeta_``,
    ``filter_textmeta_``): two tables may legitimately register the *same*
    column name at different grains (a ``session`` column describing readers
    and one describing trials), and a shared stem would collide them onto one
    widget.
    """
    return f"{prefix}{_METADATA_FILTER_STEM[grain]}{name}"


def metadata_fields(grain: str, prefix: str = "") -> tuple[Any, ...]:
    """The fields of the ``grain`` table the filters under ``prefix`` read, or
    ``()`` when there is none: scanpath B's (``cmp``) can come from another
    dataset."""
    from scanpath_studio import metadata as md

    attached = md.active(md.Grain(grain), prefix)
    return attached.fields if attached is not None else ()


def _render_metadata_range(
    host, field, key: str, summary: tuple[Any, ...], *, prefix: str, on_change
) -> None:
    """One numeric metadata field's filter, at any of the three grains.

    A slider over the loaded records' values, then *Keep unknown values* when
    some record has none. A field with one value has no range to slide —
    Streamlit refuses a slider whose ends are equal, and the error would stop
    the whole Scanpath view (a one-row trial table, say) — so it is shown as
    that value, and its unknowns choice is the only narrowing it offers.
    ``summary`` is the field's ``(extent, unknown count)``
    (:func:`_metadata_numeric_summary`).
    """
    extent, unknown = summary
    noun = str(field.grain)
    if extent is None:
        st.session_state.pop(keep_unknown_key(key), None)
        return
    low, high = extent
    if low < high:
        _seed_range_bounds(key, low, high, prefix=prefix)
        _filter_editor(prefix).draw(
            host.slider,
            field.label,
            min_value=low,
            max_value=high,
            key=key,
            on_change=on_change,
            help=f"From your {noun} table ({field.source}). Keep only {noun}s "
            "whose value is in this range.",
        )
    else:
        _render_fixed_value(host, field.label, low, noun)
    _render_keep_unknown(
        host, key, unknown=unknown, noun=noun, prefix=prefix, on_change=on_change
    )


def _metadata_range_narrowing(attached, field, key: str, prefix: str):
    """``(range, keep_unknown)`` one numeric metadata field narrows by, or
    ``None`` when it does not narrow.

    It narrows when its slider is off full extent, or when *Keep unknown
    values* is off — then even the full extent (or a constant field's one
    value) leaves out the records with no value.
    """
    extent = _metadata_numeric_summary(attached)[field.name][0]
    if extent is None:
        return None
    keep = _keeps_unknown(key, prefix)
    chosen = st.session_state.get(key)
    if (
        extent[0] < extent[1]
        and isinstance(chosen, (tuple, list))
        and len(chosen) == 2
        and tuple(chosen) != extent
    ):
        return (float(chosen[0]), float(chosen[1])), keep
    if not keep:
        return extent, keep
    return None


def _render_metadata_filters(
    host, grain: str, frames: tuple[Any, ...] | None = None, *, prefix: str, on_change
) -> None:
    """One control per registered field of ``grain``'s table.

    A reader or text attribute narrows by **reader** or **text**, so these do
    not need the field to exist on the words/fixations frames —
    `_compute_trial_filters` resolves the selection to a set of ids: readers
    it intersects with the participant picker, texts it turns into their
    readings. That is the whole reason a table never has to be broadcast. A trial
    attribute already *is* the grain the pool is keyed on, so its selection
    resolves straight to ``(participant_id, trial_id)`` keys.

    ``frames`` — the ``(words, fixations, raw_gaze)`` of the loaded pool —
    make a trial table's *Keep unknown values* caption count readings; without
    them the count is of the table's own keys.
    """
    from scanpath_studio import metadata as md

    grain = md.Grain(grain)
    attached = md.active(grain, prefix)
    if attached is None or not attached.fields:
        return
    keys = pool_key = None
    if grain is md.Grain.TRIAL and frames is not None:

        def keys() -> frozenset[Any]:
            return metadata_reading_keys(*frames)

        pool_key = tuple(frame_fingerprint(f) for f in frames)
    host.markdown(f"**By {grain}**")
    for field in attached.fields:
        key = metadata_filter_key(field.name, prefix, grain)
        if field.is_numeric:
            _render_metadata_range(
                host,
                field,
                key,
                _metadata_numeric_summary(attached, keys, pool_key)[field.name],
                prefix=prefix,
                on_change=on_change,
            )
            continue
        options = md.options_for(attached, field.name)
        if len(options) <= 1:
            continue
        _seed_filter_widget(key, options, options, prefix=prefix)
        _form().field(
            "multiselect",
            field.label,
            host=host,
            editor=_filter_editor(prefix),
            vocabulary=tuple(options),
            options=options,
            key=key,
            on_change=on_change,
            help=f"From your {grain} table ({field.source}).",
        )


def _metadata_narrowing(
    grain: str,
    prefix: str,
    recipe: dict[str, Any],
    keys: Callable[[], frozenset[tuple[str, str]]] | None = None,
) -> tuple[set[Any] | None, tuple[str, ...]]:
    """``(ids | None, widget keys)`` for ``grain``'s active metadata filters.

    The ids are reader ids, text ids, or ``(participant_id, trial_id)`` keys —
    as the grain names its records. ``None`` means no constraint; an **empty
    set** means a constraint nothing satisfies. The widget keys are the ones
    that produced it, so the per-filter clear can reset the right controls.
    ``keys`` returns the loaded pool's ``(participant_id, trial_id)`` pairs for
    a trial table, called only when one is attached: it scans every frame, and
    this runs on every rerun. A narrowing filter's predicates land in
    ``recipe`` under the grain's name.
    """
    from scanpath_studio import metadata as md

    grain = md.Grain(grain)
    attached = md.active(grain, prefix)
    if attached is None or not attached.fields:
        return None, ()
    selections: dict[str, list[Any]] = {}
    ranges: dict[str, tuple[Any, ...]] = {}
    keep_unknown: dict[str, bool] = {}
    widget_keys: list[str] = []
    for field in attached.fields:
        key = metadata_filter_key(field.name, prefix, grain)
        chosen = st.session_state.get(key)
        if field.is_numeric:
            narrowing = _metadata_range_narrowing(attached, field, key, prefix)
            if narrowing is not None:
                ranges[field.name], keep_unknown[field.name] = narrowing
                widget_keys.append(key)
            continue
        options = md.options_for(attached, field.name)
        if chosen and len(chosen) < len(options):
            selections[field.name] = list(chosen)
            widget_keys.append(key)
    if widget_keys:
        recipe[str(grain)] = {
            "values": selections,
            "ranges": ranges,
            "keep_unknown": keep_unknown,
            **_recipe_id_columns(attached),
        }
    return (
        md.matching(
            attached,
            selections,
            ranges,
            keys=keys() if keys is not None else None,
            keep_unknown=keep_unknown,
        ),
        tuple(widget_keys),
    )


def _recipe_id_columns(attached) -> dict[str, Any]:
    """The id columns an analysis recipe names a metadata table's join by: one
    participant column; the trial or text table's mapping, and the trial
    table's reader column."""
    from scanpath_studio import metadata as md

    if attached.grain is md.Grain.PARTICIPANT:
        return {"id_column": attached.id_column}
    ids = {"id_column": list(attached.id_columns) or attached.id_column}
    if attached.grain is md.Grain.TRIAL:
        ids["participant_column"] = attached.participant_column
    return ids


def _seed_range_bounds(key: str, low: float, high: float, *, prefix: str) -> None:
    """``_seed_range_widget`` for a key that is not derived from a column name."""

    def _clamped(pair) -> tuple[Any, ...]:
        return (min(max(pair[0], low), high), min(max(pair[1], low), high))

    if key in st.session_state:
        stored = st.session_state[key]
        if isinstance(stored, (tuple, list)) and len(stored) == 2:
            st.session_state[key] = _clamped(stored)
            return
    mirror = st.session_state.get(f"{prefix}_trial_filters_raw", {})
    stored = mirror.get(key)
    if isinstance(stored, (tuple, list)) and len(stored) == 2:
        st.session_state[key] = _clamped(stored)
    else:
        st.session_state[key] = (low, high)


def metadata_readings(words, fixations, raw_gaze=None) -> pd.DataFrame:
    """Recording identities for these frames, shared by metadata filters and tables."""
    from . import metadata as md
    from .data import frame_cache

    frames = (fixations, words, raw_gaze)
    return frame_cache(
        "metadata_readings"
        if raw_gaze is not None
        else "metadata_readings_without_samples",
        tuple(frame_fingerprint(f) for f in frames),
        lambda: md.recording_keys(*frames),
        keep=2,
    )


def metadata_reading_keys(words, fixations, raw_gaze=None) -> frozenset[Any]:
    """The ``(participant_id, trial_id)`` pairs of :func:`metadata_readings` —
    the pool a trial table's filters resolve against, on every rerun."""
    from . import metadata as md
    from .data import frame_cache

    frames = (fixations, words, raw_gaze)
    return frame_cache(
        "metadata_reading_keys",
        tuple(frame_fingerprint(f) for f in frames),
        lambda: frozenset(md.trial_keys(metadata_readings(words, fixations, raw_gaze))),
        keep=2,
    )


def _metadata_numeric_summary(
    attached,
    keys: Callable[[], set[Any]] | None = None,
    pool_key: tuple[Any, ...] | None = None,
) -> dict[str, Any]:
    """``{field: (extent, unknown count)}`` for an attached metadata table's
    numeric fields — what each range filter is drawn and narrowed from.

    Cached on the table's content (its frame's fingerprint and its join report)
    and, when ``keys`` counts unknowns over the loaded pool, on ``pool_key``:
    the filter panel draws on every rerun, and these are several Python passes
    over the table and the pool per numeric field each time. ``keys`` without a
    ``pool_key`` is called every time, and the pool it returns is the key.
    """
    from scanpath_studio.data import frame_fingerprint

    names = tuple(f.name for f in attached.fields if f.is_numeric)
    table_key = (
        str(attached.grain),
        frame_fingerprint(attached.frame),
        hash(attached.report),
        names,
    )
    if keys is not None and pool_key is None:
        loaded = frozenset(keys())
        keys, pool_key = (lambda: loaded), loaded
    return _c_metadata_numeric_summary(attached, table_key, keys, pool_key)


@st.cache_data(show_spinner=False, max_entries=16)
def _c_metadata_numeric_summary(
    _attached, table_key, _keys, pool_key
) -> dict[str, Any]:
    from scanpath_studio import metadata as md

    loaded = _keys() if _keys is not None else None
    return {
        name: (
            md.numeric_extent(_attached, name),
            md.unknown_count(_attached, name, loaded),
        )
        for name in table_key[-1]
    }


def _compute_trial_filters(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame | None = None,
    *,
    prefix: str = "",
) -> tf.TrialFilters:
    """Derive the filters in force from the live filter-widget values.

    Reads the widget keys (filter_participants / filter_<col> / filter_favorites /
    filter_req_tags / filter_exc_tags) — which Streamlit has already updated on the
    rerun the user changed a filter — so the filter applies on the SAME run. The
    on_change callbacks in ``render_trial_filters`` call this *before* the rerun;
    it also runs at the end of that function for no-change runs. Only narrowing
    selections become filters, in the panel's order.
    """
    # The metadata tables' predicates by grain, for the analysis recipe.
    tables: dict[str, dict[str, object]] = {}
    text_field, text_frame = _text_field_and_frame(words, fixations)
    filters = tf.TrialFilters(
        (
            *_participant_filters(words, fixations, raw_gaze, prefix, tables),
            *_text_filters(text_field, text_frame, prefix),
            *_condition_filters(words, fixations, prefix),
            *_reading_filters(words, fixations, raw_gaze, prefix, tables),
            *_annotation_filters(prefix),
        )
    )
    if prefix or not filters.filters:
        return filters
    return replace(
        filters, recipe=_recipe_selection(filters, tables, text_field, words, fixations)
    )


def _participant_filters(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame | None,
    prefix: str,
    tables: dict[str, dict[str, object]],
) -> Iterator[tf.Filter]:
    """The participant picker's readers, narrowed by the participant metadata
    table.

    A participant-grain metadata constraint *is* a participant constraint, so
    it is part of the same filter rather than a kind every consumer would have
    to learn. Intersection, not replacement: an explicit reader pick still wins
    over the table. Its widget keys go with the picker's, so clearing the filter
    resets the controls that actually caused it.
    """
    from . import metadata as md

    options = _participant_options(
        words,
        fixations,
        cache_key=(frame_fingerprint(words), frame_fingerprint(fixations)),
    )
    sel = st.session_state.get(f"{prefix}filter_participants")
    picked = (
        tuple(sel) if len(options) > 1 and sel and len(sel) < len(options) else None
    )
    by_table, table_keys = _metadata_narrowing("participant", prefix, tables)
    readers = picked
    if by_table is not None:
        keep = by_table if picked is None else by_table & {str(p) for p in picked}
        # In the dataset's own participant order, so the selector list doesn't
        # reshuffle when a metadata filter changes. May legitimately be
        # **empty**: an impossible combination narrows to no reader, which
        # `data.filter_trials` tells apart from "no constraint".
        readers = tuple(
            p
            for p in md.participant_ids(metadata_readings(words, fixations, raw_gaze))
            if p in keep
        )
    if readers is not None:
        keys = (f"{prefix}filter_participants", *table_keys)
        yield tf.Participants(readers, keys, picked, by_metadata=by_table is not None)


def _text_filters(
    text_field: str | None, text_frame: pd.DataFrame, prefix: str
) -> Iterator[tf.Filter]:
    """The "Narrow by → Text" picker, a membership on the text column. The text
    id isn't in the condition list, so it is read here."""
    if text_field is None:
        return
    values = _column_unique_strs(
        text_frame, text_field, cache_key=(frame_fingerprint(text_frame), text_field)
    )
    key = f"{prefix}filter_text_id"
    sel = st.session_state.get(key)
    if sel and len(values) > 1 and len(sel) < len(values):
        yield tf.Membership(text_field, frozenset(sel), (key,))


def _condition_filters(
    words: pd.DataFrame, fixations: pd.DataFrame, prefix: str
) -> Iterator[tf.Filter]:
    """The condition filters that narrow, in the panel's order: a `Range` per
    numeric trial-level column, then a `Membership` per categorical or boolean
    one."""
    # A slider still at full extent is "no filter" and contributes nothing.
    # With *Keep unknown values* off, even the full extent narrows: it leaves
    # out the trials with no value.
    numeric_fields = _numeric_filter_fields(words, fixations)
    for col, (_frame, lo, hi) in numeric_fields.items():
        key = _range_filter_key(col, prefix)
        chosen = st.session_state.get(key)
        keep = _keeps_unknown(key, prefix)
        if isinstance(chosen, (tuple, list)) and len(chosen) == 2:
            sel_lo, sel_hi = float(chosen[0]), float(chosen[1])
        else:
            sel_lo, sel_hi = float(lo), float(hi)
        if not (sel_lo <= lo and sel_hi >= hi and keep):
            yield tf.Range(col, sel_lo, sel_hi, keep, (key,))
    for col in _filter_fields_for(words, fixations):
        frame = words if col in words.columns else fixations
        if col in numeric_fields or col not in frame.columns:
            continue
        key = f"{prefix}filter_{col}"
        if pd.api.types.is_bool_dtype(frame[col]):
            spec = _FILTER_FIELD_LABELS.get(col, {})
            allowed = _bool_filter_narrowing(
                col, frame, spec.get("true", "Yes"), spec.get("false", "No"), key
            )
        else:
            values = _column_unique_strs(
                frame, col, cache_key=(frame_fingerprint(frame), col)
            )
            sel = st.session_state.get(key)
            allowed = (
                sel if sel and len(values) > 1 and len(sel) < len(values) else None
            )
        if allowed is not None:
            yield tf.Membership(col, frozenset(allowed), (key,))


def _reading_filters(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame | None,
    prefix: str,
    tables: dict[str, dict[str, object]],
) -> Iterator[tf.Filter]:
    """The readings the trial and text metadata tables keep, as one filter.

    A trial-grain narrowing already is ``(participant_id, trial_id)`` keys, so
    it narrows readings, not readers (a reader may be kept for one trial and
    dropped for another) nor a column of the frames. It is resolved against the
    loaded pool, so a trial-id-keyed table expands to every reading of that
    trial and a numeric range keeps the trials the table never mentions (the
    range filters' rule, one grain down). A text-grain narrowing keeps the
    readings of the texts it allows.
    """
    from . import metadata as md

    by_trial, trial_widgets = _metadata_narrowing(
        "trial",
        prefix,
        tables,
        lambda: metadata_reading_keys(words, fixations, raw_gaze),
    )
    by_text, text_widgets = _metadata_narrowing("text", prefix, tables)
    readings = by_trial
    if by_text is not None:
        allowed = md.readings_for_texts(
            metadata_readings(words, fixations, raw_gaze), by_text
        )
        if (
            not prefix
            and raw_gaze is not None
            and not raw_gaze.empty
            and not words.empty
        ):
            # A recipe needs the samples if one of its original readings
            # would enter or leave the selection without their text IDs.
            primary = metadata_readings(words, fixations)
            if allowed.intersection(md.trial_keys(primary)) != md.readings_for_texts(
                primary, by_text
            ):
                tables["text"]["requires_raw_gaze"] = True
        readings = allowed if by_trial is None else by_trial & allowed
    if readings is not None:
        grains = tuple(
            grain
            for grain, widgets in (("trial", trial_widgets), ("text", text_widgets))
            if widgets
        )
        yield tf.Readings(frozenset(readings), grains, (*text_widgets, *trial_widgets))


def _annotation_filters(prefix: str) -> Iterator[tf.Filter]:
    ss = st.session_state
    if ss.get(f"{prefix}filter_favorites", False):
        yield tf.Annotation("favorites_only", (), (f"{prefix}filter_favorites",))
    if tags := tuple(ss.get(f"{prefix}filter_req_tags") or ()):
        yield tf.Annotation("required_tags", tags, (f"{prefix}filter_req_tags",))
    if tags := tuple(ss.get(f"{prefix}filter_exc_tags") or ()):
        yield tf.Annotation("excluded_tags", tags, (f"{prefix}filter_exc_tags",))


def _recipe_selection(
    filters: tf.TrialFilters,
    tables: dict[str, dict[str, object]],
    text_field: str | None,
    words: pd.DataFrame,
    fixations: pd.DataFrame,
) -> dict[str, object]:
    """The main pool's filters as an analysis recipe's ``selection``: what
    `analysis_recipe` replays to select the same readings from the tables."""
    _, conditions, ranges, drop_unknown = filters.select_params()
    columns = set(conditions) | set(ranges)
    if "text" in tables:
        tables["text"]["column"] = text_field
        if text_field:
            columns.add(text_field)
    return {
        "participants": next(
            (f.picked for f in filters.filters if isinstance(f, tf.Participants)), None
        ),
        "conditions": conditions,
        "ranges": ranges,
        "drop_unknown": drop_unknown,
        "metadata": tables,
        "word_fields": sorted(columns.intersection(words.columns))
        if not words.empty
        else [],
        "fixation_fields": sorted(columns.intersection(fixations.columns))
        if not fixations.empty
        else [],
        "annotations": filters.annotations,
    }


def _text_field_and_frame(words: pd.DataFrame, fixations: pd.DataFrame):
    """The text/passage id column to narrow by + the frame it lives on (prefer
    fixations, where trials live). ``(None, fixations)`` when no text column.

    The fixations' only when they name texts (`data.text_column`): when their
    ``text_id`` is only the trial-id fallback and the Words table maps a real
    Text ID, the filter is decided from the table with real texts
    (`data.select_trials`), so it offers those.
    """
    for frame in (fixations, words):
        if (field := text_column(frame)) is not None:
            return field, frame
    return None, fixations


def render_narrow_by(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze=None,
    *,
    prefix: str = "",
    text_host=None,
    part_host=None,
) -> None:
    """Inline **Narrow by** multiselects — Text + Participant — that narrow the
    trial pool feeding the picker. They write the same ``filter_*`` keys the
    "More" popover uses and
    recompute via ``_compute_trial_filters``, so narrowing applies the same run.
    Start empty = no narrowing; pick values to narrow."""

    def _apply() -> None:
        st.session_state[f"{prefix}_trial_filters"] = _compute_trial_filters(
            words, fixations, raw_gaze, prefix=prefix
        )

    th = text_host if text_host is not None else st
    ph = part_host if part_host is not None else st

    text_field, text_frame = _text_field_and_frame(words, fixations)
    if text_field is not None:
        text_vals = _column_unique_strs(
            text_frame,
            text_field,
            cache_key=(frame_fingerprint(text_frame), text_field),
        )
        if len(text_vals) > 1:
            _seed_filter_widget(f"{prefix}filter_text_id", text_vals, [], prefix=prefix)
            _filter_editor(prefix).draw(
                th.multiselect,
                "Text",
                options=text_vals,
                vocabulary=tuple(text_vals),
                key=f"{prefix}filter_text_id",
                on_change=_apply,
                placeholder="All texts",
                label_visibility="collapsed",
            )

    parts = _participant_options(
        words,
        fixations,
        cache_key=(frame_fingerprint(words), frame_fingerprint(fixations)),
    )
    if len(parts) > 1:
        _seed_filter_widget(f"{prefix}filter_participants", parts, [], prefix=prefix)
        _filter_editor(prefix).draw(
            ph.multiselect,
            "Participant",
            options=parts,
            vocabulary=tuple(parts),
            key=f"{prefix}filter_participants",
            on_change=_apply,
            placeholder="All participants",
            label_visibility="collapsed",
        )


def trial_filter_labels(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    numeric_fields: dict[str, Any] | None = None,
    *,
    names: cn.ColumnNames | None = None,
) -> dict[str, str]:
    """``{column: title}`` for the trial-filter panel's data-column filters.

    A filter is titled by the dataset's own name for its column
    (``names``, the open dataset's map by default; Compare's B passes its own).
    One label namespace across the range sliders and the multiselects,
    so two filters over different columns never share a title — the ✏️ chip
    editor's rule (`unique_field_labels`).
    """
    if numeric_fields is None:
        numeric_fields = _numeric_filter_fields(words, fixations)
    if names is None:
        names = _rail_names()
    columns = [
        *numeric_fields,
        *(c for c in _filter_fields_for(words, fixations) if c not in numeric_fields),
    ]
    return unique_field_labels(columns, names.field_label)


def render_trial_filters(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze=None,
    *,
    host,
    prefix: str = "",
    names: cn.ColumnNames | None = None,
) -> tf.TrialFilters:
    """Render the trial-filter controls into ``host`` and persist the selections.

    Lets the user narrow the trial pool by participant and by categorical
    condition (Hunting/Gathering, difficulty, first/repeated reading,
    correctness) plus annotation state (favorites / tags). Renders into ``host``
    — e.g. the trial picker's 🔎 funnel popover. The narrowing result is
    derived by ``_compute_trial_filters`` and stashed in session_state
    (`_trial_filters`); each widget's ``on_change`` recomputes it *before* the
    rerun so ``main()``'s ``read_trial_filters`` applies the change on the same
    run. The persisted value also survives runs where this panel isn't rendered
    (a non-Scanpath view on the top nav).
    ``host`` is required, with no default: the app draws no sidebar or other
    fallback container, so a forgotten host would put the panel where nobody
    sees it.
    """

    def _apply() -> None:
        st.session_state[f"{prefix}_trial_filters"] = _compute_trial_filters(
            words, fixations, raw_gaze, prefix=prefix
        )

    # Text + Participant narrowing lives in the inline "Narrow by" row
    # (``render_narrow_by``); this popover holds the condition + annotation filters.
    #
    # A numeric trial-level column gets a two-ended range slider instead
    # of a multiselect over its distinct floats. Rendered first, as extra rows
    # among the categorical ones rather than in a section of their own.
    numeric_fields = _numeric_filter_fields(words, fixations)
    labels = trial_filter_labels(words, fixations, numeric_fields, names=names)
    for col, (frame, lo, hi) in numeric_fields.items():
        label = labels[col]
        _seed_range_widget(col, lo, hi, prefix=prefix)
        _filter_editor(prefix).draw(
            host.slider,
            label,
            min_value=lo,
            max_value=hi,
            key=_range_filter_key(col, prefix),
            on_change=_apply,
            help=" ".join(
                filter(
                    None,
                    (
                        field_help(col, names),
                        "Keep only trials whose value is in this range.",
                    ),
                )
            ),
        )
        # Say how many trials have no value and what happens to them, or the
        # kept-anyway trials look like the range isn't working.
        _render_keep_unknown(
            host,
            _range_filter_key(col, prefix),
            unknown=_trials_missing_column(
                frame, col, cache_key=(frame_fingerprint(frame), col)
            ),
            noun="trial",
            prefix=prefix,
            on_change=_apply,
        )
    for col in _filter_fields_for(words, fixations):
        if col in numeric_fields:
            continue
        frame = words if col in words.columns else fixations
        if col not in frame.columns:
            continue
        spec = _FILTER_FIELD_LABELS.get(col, {})
        label = labels[col]
        if pd.api.types.is_bool_dtype(frame[col]):
            _bool_metadata_filter(
                label,
                col,
                frame,
                spec.get("true", "Yes"),
                spec.get("false", "No"),
                f"{prefix}filter_{col}",
                host,
                prefix=prefix,
                on_change=_apply,
                help=field_help(col, names),
            )
        else:
            values = _column_unique_strs(
                frame, col, cache_key=(frame_fingerprint(frame), col)
            )
            if len(values) > 1:
                _seed_filter_widget(
                    f"{prefix}filter_{col}", values, values, prefix=prefix
                )
                _form().field(
                    "multiselect",
                    label,
                    host=host,
                    editor=_filter_editor(prefix),
                    vocabulary=tuple(values),
                    options=values,
                    key=f"{prefix}filter_{col}",
                    on_change=_apply,
                    help=field_help(col, names) or None,
                )

    for grain in ("participant", "trial", "text"):
        _render_metadata_filters(
            host,
            grain,
            (words, fixations, raw_gaze),
            prefix=prefix,
            on_change=_apply,
        )

    # The annotation filters are trial level: they read the trial's own star
    # and tags, never a screen's (`annotations.select_keys`), so the picker
    # offers trial-level tags only and the panel says where screen ones are.
    host.markdown("**By trial annotation**")
    if f"{prefix}filter_favorites" not in st.session_state:
        st.session_state[f"{prefix}filter_favorites"] = bool(
            st.session_state.get(f"{prefix}_trial_filters_raw", {}).get(
                f"{prefix}filter_favorites", False
            )
        )
    _form().field(
        "checkbox",
        f"{ICONS['favorite']} Favorites only",
        host=host,
        editor=_filter_editor(prefix),
        key=f"{prefix}filter_favorites",
        on_change=_apply,
        help="Keep trials starred as a whole trial. A star on a single screen "
        "does not count.",
    )
    # The tags of the dataset this pool comes from — compare mode's B
    # (the `cmp` prefix) may be another dataset, with tags of its own.
    tags = known_tags(prefix, trial_level=True)
    if tags:
        _seed_filter_widget(f"{prefix}filter_req_tags", tags, [], prefix=prefix)
        _form().field(
            "multiselect",
            "With any of these tags",
            host=host,
            editor=_filter_editor(prefix),
            vocabulary=tuple(tags),
            options=tags,
            key=f"{prefix}filter_req_tags",
            on_change=_apply,
            help="Keep trials whose whole-trial tags include any of these.",
        )
        _seed_filter_widget(f"{prefix}filter_exc_tags", tags, [], prefix=prefix)
        _form().field(
            "multiselect",
            "Excluding tags",
            host=host,
            editor=_filter_editor(prefix),
            vocabulary=tuple(tags),
            options=tags,
            key=f"{prefix}filter_exc_tags",
            on_change=_apply,
            help="Hide trials whose whole-trial tags include any of these, e.g. "
            "'To exclude'.",
        )
    if has_screen_annotations(prefix):
        host.caption(
            "These filters ignore screen annotations. You can find those on "
            f"{ICONS['view_data']} **Data Management → Annotations**."
        )

    # The filter reset has a permanent home at the foot of the panel that sets
    # the filters, so the escape hatch does not wait until you have filtered
    # yourself into nothing (the empty-result diagnostic panel has one too).
    host.divider()
    host.button(
        "✕ Clear all filters",
        key=f"{prefix}clear_all_filters_panel",
        on_click=clear_trial_filters,
        args=(prefix,),
        width="stretch",
        help="Reset every filter in this panel.",
    )

    # Snapshot these selections for per-dataset switching.

    keys = (
        [
            f"{prefix}filter_participants",
            f"{prefix}filter_text_id",
            f"{prefix}filter_req_tags",
            f"{prefix}filter_exc_tags",
        ]
        + [f"{prefix}filter_{c}" for c in _filter_fields_for(words, fixations)]
        + [_range_filter_key(c, prefix) for c in numeric_fields]
        # Mirrored like any other filter, so a metadata narrowing
        # survives a run where the popover didn't render.
        + [
            metadata_filter_key(f.name, prefix, grain)
            for grain in _METADATA_FILTER_STEM
            for f in metadata_fields(grain, prefix)
        ]
    )
    # Each range's *Keep unknown values* choice, for the same reason as the
    # range itself.
    keys += [keep_unknown_key(k) for k in keys]
    st.session_state[f"{prefix}_trial_filters_raw"] = {
        k: st.session_state[k] for k in keys if k in st.session_state
    }
    result = _compute_trial_filters(words, fixations, raw_gaze, prefix=prefix)
    st.session_state[f"{prefix}_trial_filters"] = result
    return result
