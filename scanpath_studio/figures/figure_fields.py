"""The figure's settings (`FigureSettings`) and each field described once: the
kind of value it takes and the views it changes.

Each field is one variant of a tagged union (`Field`), and a surface that
treats options differently by kind does so with one ``match``. What the
surfaces need is read from it: which options each builder accepts
(`accepted`), which ones change a given view (`drawn_in`), the choices and
their spellings (`parse`).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import MISSING, dataclass, field, fields, replace
from decimal import Decimal, InvalidOperation
from types import MappingProxyType
from typing import Any, Literal, SupportsFloat, assert_never, cast

from ..dataio.selection import picked_names
from ..shared.link_names import RENAMED_STYLE_KEYS
from .figure_mode import Builder, Mode
from .figure_style import (
    CAPTION_FONT_SIZE_BOUNDS,
    COLORBAR_LENGTH_BOUNDS,
    COLORBAR_THICKNESS_BOUNDS,
    DEFAULT_CAPTION_COLOR,
    DEFAULT_CAPTION_FONT_SIZE,
    DEFAULT_COLORBAR_THICKNESS,
    DEFAULT_DURATION_SIZE_LEGEND,
    DEFAULT_FADE_OPACITY,
    DEFAULT_FIXATION_COLOR,
    DEFAULT_FIXATION_COLORSCALE,
    DEFAULT_FIXATION_GAP_MS,
    DEFAULT_FIXATION_OPACITY,
    DEFAULT_FIXATION_OUTLINE_COLOR,
    DEFAULT_FIXATION_OUTLINE_WIDTH,
    DEFAULT_FIXATION_SYMBOL,
    DEFAULT_FONT_COLOR,
    DEFAULT_GRID_FONT_SIZE,
    DEFAULT_GROW_START,
    DEFAULT_HEATMAP_COLORSCALE,
    DEFAULT_LINE_SPACING,
    DEFAULT_MARKER_DURATION_RANGE,
    DEFAULT_MARKER_SIZE_RANGE,
    DEFAULT_MARKER_SIZE_SCALE,
    DEFAULT_ORDER_FONT_COLOR,
    DEFAULT_ORDER_FONT_SIZE,
    DEFAULT_ORDER_LABEL_POSITION,
    DEFAULT_PLOT_FRAME_COLOR,
    DEFAULT_SACCADE_ARROW_SIZE,
    DEFAULT_SACCADE_OPACITY,
    DEFAULT_SACCADE_WIDTH,
    DEFAULT_SELECTED_WORD_STYLE,
    DEFAULT_SELECTION_COLOR,
    DEFAULT_SELECTION_SYMBOL,
    DEFAULT_SNAP_POSITION,
    DEFAULT_SPOTLIGHT_SHADE,
    DEFAULT_SPOTLIGHT_SIZE,
    DEFAULT_TITLE_FONT_SIZE,
    DEFAULT_TRAIL_LENGTH,
    DEFAULT_WORD_HOVER_MEASURE,
    FIXATION_FLAG_MARKERS,
    FIXATION_GAP_BOUNDS,
    FIXATION_OUTLINE_WIDTH_BOUNDS,
    FIXATION_SYMBOLS,
    FONT_FAMILY,
    GRID_FONT_SIZE_BOUNDS,
    HEATMAP_OPACITY_BOUNDS,
    HIGHLIGHTED_TEXT_COLOR,
    MARKER_SIZE_SCALES,
    ORDER_LABEL_POSITIONS,
    RAW_GAZE_COLOR_MODES,
    SACCADE_ARROW_SIZE_BOUNDS,
    SACCADE_COLOR,
    SACCADE_COLOR_MODES,
    SACCADE_DASH_OPTIONS,
    SACCADE_SOURCES,
    SACCADE_WIDTH_BOUNDS,
    SELECTED_WORD_STYLES,
    SPOTLIGHT_SIZE_BOUNDS,
    TICK_STEP_BOUNDS,
    TITLE_FONT_SIZE_BOUNDS,
    TRAIL_LENGTH_BOUNDS,
    UNIFORM_COLOR_FIELD,
    WORD_BOX_COLOR,
    WORD_BOX_FILL_COLOR,
    WORD_BOX_FILL_OPACITY,
    WORD_BOX_LINE_OPACITY,
    WORD_LABEL_COLOR,
    Y_TITLE_POSITIONS,
)


@dataclass(frozen=True)
class FigureSettings:
    """Immutable rendering settings shared by every scanpath figure builder.

    The app, headless API, CLI, and exporters all hand the three builders this
    one rendering contract rather than parallel keyword lists.  Builder-specific
    fields live together deliberately: switching between static, animated, and
    comparison views must preserve the common visual choices without another
    translation layer.

    ``canvas_width``, ``canvas_height``, and ``base_font_size`` are the only
    context-dependent required values.  Everything else has the builder's
    default and may be changed with :meth:`with_overrides`.
    """

    canvas_width: int
    canvas_height: int
    base_font_size: int
    font_family: str = FONT_FAMILY
    x_field: str = "x"
    y_field: str = "y"
    #: Run a chart axis the other way from its usual direction (left to right,
    #: bottom to top; screen Y top to bottom). Chart axes only: the screen
    #: view always draws the stimulus as it was shown.
    reverse_x_axis: bool = False
    reverse_y_axis: bool = False
    #: A chart axis's title (``None`` names the axis's field, ``""`` hides
    #: it), the distance between two ticks in the axis's units (``None`` lets
    #: Plotly choose), the text after each tick label (``" s"``) and the
    #: axis's limits in its units (``None`` fits what is drawn; a reversed
    #: axis keeps running high to low between them). Chart axes only.
    x_axis_title: str | None = None
    x_tick_step: float | None = None
    x_tick_suffix: str = ""
    chart_x_range: tuple[float, float] | None = None
    y_axis_title: str | None = None
    #: The y title rotated beside the tick labels (``"side"``) or as one line
    #: above the plot, left-aligned over them (``"above"``).
    y_axis_title_position: str = "side"
    y_tick_step: float | None = None
    y_tick_suffix: str = ""
    chart_y_range: tuple[float, float] | None = None
    show_word_boxes: bool = True
    #: The word boxes' outline colour at ``word_box_line_opacity``, and their
    #: fill — a colour drawn at ``word_box_fill_opacity``. A comparison outlines
    #: each reading's boxes in its scanpath's ``word_box_color`` style (its fixation
    #: colour by default) instead, so ``word_box_color`` is static/replay only;
    #: the line opacity applies to every outline.
    word_box_color: str = WORD_BOX_COLOR
    word_box_line_opacity: float = WORD_BOX_LINE_OPACITY
    word_box_fill_color: str = WORD_BOX_FILL_COLOR
    word_box_fill_opacity: float = WORD_BOX_FILL_OPACITY
    show_text: bool = True
    show_fixations: bool = True
    show_fixation_index: bool = True
    show_saccades: bool = True
    show_heatmap: bool = False
    color_by: str | None = UNIFORM_COLOR_FIELD
    heatmap_metric: str | None = None
    show_saccade_arrows: bool = False
    heatmap_style: str = "Word boxes"
    heatmap_norm: str = "Linear"
    #: The heatmap's opacity; ``None`` keeps each style's own
    #: (`heatmap_style_opacity`).
    heatmap_opacity: float | None = None
    #: The Smoothed heatmap's Gaussian σ in px; ``None`` picks it from the
    #: data (`interpolated_sigma_px`).
    heatmap_sigma_px: float | None = None
    marker_size_range: tuple[int, int] = DEFAULT_MARKER_SIZE_RANGE
    #: How duration maps onto ``marker_size_range`` — one of
    #: ``figure_style.MARKER_SIZE_SCALES``. The fixed scales ("sqrt", "linear",
    #: "log") map ``marker_duration_range`` (ms) onto it for every figure, so
    #: equal durations draw at equal sizes across trials, comparison sides,
    #: replays and exports; "relative" spans each figure's own durations.
    marker_size_scale: str = DEFAULT_MARKER_SIZE_SCALE
    marker_duration_range: tuple[float, float] = DEFAULT_MARKER_DURATION_RANGE
    #: A few reference circles labelled in ms, drawn under a fixed scale.
    show_duration_size_legend: bool = DEFAULT_DURATION_SIZE_LEGEND
    #: Where each legend sits, as ``{kind: {"position", "arrangement", "size"}}``
    #: for the kinds in ``LEGEND_KINDS``. A kind left out, or set to "auto"
    #: throughout, is drawn in its default place; whether it is drawn at all is
    #: still its own layer's switch. See :func:`normalize_legend_layout`.
    legend_layout: dict[str, dict[str, object]] | None = None
    fixation_index_font_size: int | None = DEFAULT_ORDER_FONT_SIZE
    fixation_index_font_color: str = DEFAULT_ORDER_FONT_COLOR
    #: Where the index number sits on its fixation: "above", "inside" or
    #: "below" (``figure_style.ORDER_LABEL_POSITIONS``).
    fixation_index_position: str = DEFAULT_ORDER_LABEL_POSITION
    #: Each colour scale's bar has its own switch and style: the fixations'
    #: (a numeric ``color_by``) and the heatmap's.
    show_fixation_colorbar: bool = True
    fixation_colorbar_orientation: str = "Vertical"
    fixation_colorbar_tickangle: int = 0
    fixation_colorbar_tickfont_size: int = 12
    #: The bar's thickness in px, and its length as a fraction of the
    #: plot's side (``None``: a third of the height upright, 0.6 of the width
    #: lying down).
    fixation_colorbar_thickness: int = DEFAULT_COLORBAR_THICKNESS
    fixation_colorbar_length: float | None = None
    show_heatmap_colorbar: bool = True
    heatmap_colorbar_orientation: str = "Vertical"
    heatmap_colorbar_tickangle: int = 0
    heatmap_colorbar_tickfont_size: int = 12
    heatmap_colorbar_thickness: int = DEFAULT_COLORBAR_THICKNESS
    heatmap_colorbar_length: float | None = None
    fixation_color_range: tuple[float, float] | None = None
    heatmap_color_range: tuple[float, float] | None = None
    fixation_colorscale: str = DEFAULT_FIXATION_COLORSCALE
    heatmap_colorscale: str = DEFAULT_HEATMAP_COLORSCALE
    show_raw_gaze: bool = False
    #: "By time" falls back to ``raw_gaze_color`` for samples with neither a
    #: clock nor an order.
    raw_gaze_color_mode: str = "By time"
    raw_gaze_color: str = "#888888"
    raw_gaze_marker_size: float = 4.0
    raw_gaze_opacity: float = 0.6
    show_raw_gaze_legend: bool = False
    #: The colour bar of samples coloured "By time", which a plot with a time
    #: or sample axis leaves out.
    show_raw_gaze_colorbar: bool = True
    raw_gaze_colorbar_orientation: str = "Vertical"
    raw_gaze_colorbar_tickangle: int = 0
    raw_gaze_colorbar_tickfont_size: int = 12
    raw_gaze_colorbar_thickness: int = DEFAULT_COLORBAR_THICKNESS
    raw_gaze_colorbar_length: float | None = None
    highlight_style: str = "Mark text"
    highlight_column: str | None = None
    #: The tags ``highlight_column="annotation_tags"`` marks; none is any tag.
    highlight_tags: Sequence[str] | None = None
    saccade_color: str = SACCADE_COLOR
    saccade_style: str = "solid"
    saccade_width: float = DEFAULT_SACCADE_WIDTH
    #: The saccade lines' and direction arrows' opacity, one value for
    #: the whole figure (both scanpaths in Compare and the co-animation).
    saccade_opacity: float = DEFAULT_SACCADE_OPACITY
    #: The direction arrowheads' size, in px.
    saccade_arrow_size: float = DEFAULT_SACCADE_ARROW_SIZE
    #: Where on its saccade each arrowhead sits: at the middle, or at the end,
    #: its tip touching the marker of the fixation the saccade lands on.
    saccade_arrow_position: str = "Middle"
    saccade_color_mode: str = "One color"
    saccade_type_colors: dict[str, str] | None = None
    show_saccade_type_legend: bool = True
    #: The legend of a categorical ``color_by`` (and the Highlight entries,
    #: raw gaze) — Figure → Legends → Fixation colors → Show.
    show_color_legend: bool = True
    #: The note naming the highlighted words (``highlight_column``) —
    #: Figure → Legends → Text highlight → Show.
    show_highlight_legend: bool = True
    saccade_types: Iterable[str] | None = None
    saccade_render_mode: str = "Straight"
    #: Where the saccade lines run: between consecutive fixations
    #: ("Derived"), or from each recorded saccade's own start to its end
    #: ("Recorded", when the fixations carry `RECORDED_SACCADE_ENDS`; else as
    #: derived).
    saccade_source: str = "Derived"
    #: Move each fixation vertically onto its text line (it keeps its
    #: x), ``fixation_snap_position`` line heights from the line's middle.
    #: The static figure only, and only while ``show_fixations`` is on.
    fixation_snap_to_line: bool = False
    fixation_snap_position: float = DEFAULT_SNAP_POSITION
    hollow_fixations: bool = False
    #: The rail's, the link's and the API's default too.
    fixation_opacity: float = DEFAULT_FIXATION_OPACITY
    #: The outline round each filled fixation marker (0 draws none). A
    #: hollow marker's ring and a comparison's metric-coloured ring are their
    #: scanpath's colour, so they keep their own.
    fixation_outline_width: float = DEFAULT_FIXATION_OUTLINE_WIDTH
    fixation_outline_color: str = DEFAULT_FIXATION_OUTLINE_COLOR
    fixation_color: str | None = DEFAULT_FIXATION_COLOR
    fixation_symbol: str = DEFAULT_FIXATION_SYMBOL
    text_color: str = WORD_LABEL_COLOR
    highlight_text_color: str = HIGHLIGHTED_TEXT_COLOR
    #: Draw each word as a rounded block over its letters instead of the word,
    #: and mask its text in every hover (`redact_word_text`), so the figure
    #: carries the layout of the text but none of its words.
    redact_text: bool = False
    background_color: str | None = None
    #: The figure's own text: a chart's axis titles and tick labels, legends
    #: and colour bars. Word labels, fixation numbers and the coordinate grid
    #: keep their own colours.
    font_color: str = DEFAULT_FONT_COLOR
    color_by_line: bool = False
    fixation_flags: dict[str, dict[str, object]] | None = None
    #: Scanpath B's own flags in a co-animation (Animate + Compare);
    #: ``None`` gives B the same ``fixation_flags`` as A.
    fixation_flags_b: dict[str, dict[str, object]] | None = None
    highlight_border_color: str = "#000000"
    #: The fixations and words picked by hand (`selection`), marked on the
    #: still figure in a style of their own.
    selected_fixations: Sequence[str] | None = None
    selected_fixation_symbol: str = DEFAULT_SELECTION_SYMBOL
    selected_fixation_color: str = DEFAULT_SELECTION_COLOR
    selected_words: Sequence[str] | None = None
    selected_word_style: str = DEFAULT_SELECTED_WORD_STYLE
    selected_word_color: str = DEFAULT_SELECTION_COLOR
    line_spacing: float = DEFAULT_LINE_SPACING
    scale_text_to_boxes: bool = True
    stimulus_image: str | None = None
    stimulus_image_size: tuple[float, float] | None = None
    stimulus_image_origin: tuple[float, float] | None = None
    stimulus_image_opacity: float = 1.0
    #: Draw each reading's own stimulus page: the ``image_path`` on its rows,
    #: at its ``image_x`` / ``image_y`` (`reading_stimulus_image`). Fills only
    #: an empty ``stimulus_image`` (and a split comparison's
    #: ``stimulus_image_b``); an image given explicitly wins. The app places
    #: the page itself, behind its rule on what its server may read, and never
    #: sets this.
    show_stimulus_image: bool = False
    fit_to_monitor: bool = False
    #: The margin, in screen px, around the data when the view is
    #: cropped to it (``fit_to_monitor`` off). ``None`` is the automatic one:
    #: 5% of the data's extent on each axis, at least ``CANVAS_PAD_MIN_PX``.
    crop_margin: float | None = None
    #: The screen view's axis limits, in screen px: ``(left, right)`` and
    #: ``(top, bottom)``. Either replaces that axis's range, whether the view
    #: shows the full screen or crops to the data; ``None`` leaves it to them.
    #: Chart axes (another ``x_field`` / ``y_field``) ignore both.
    x_range: tuple[float, float] | None = None
    y_range: tuple[float, float] | None = None
    #: The static figure's border round the plot area.
    show_plot_frame: bool = True
    plot_frame_color: str = DEFAULT_PLOT_FRAME_COLOR
    show_coordinate_grid: bool = False
    coordinate_grid_spacing: float | None = None
    #: The grid's tick labels, in px.
    coordinate_grid_font_size: int = DEFAULT_GRID_FONT_SIZE
    heatmap_column: str | None = None
    heatmap_title: str | None = None
    word_hover_measure: str | None = DEFAULT_WORD_HOVER_MEASURE
    word_hover_fields: Sequence[str] | None = None
    fixation_hover_fields: Sequence[str] | None = None
    show_connectors: bool = False
    connector_y: Sequence[float] | None = None
    illustration_reasons: Sequence[str] | None = None
    #: The Illustration label's text; empty writes "Illustration · <reasons>".
    illustration_text: str = ""
    #: How the export title and caption are written
    #: (`export.annotate_figure`); they draw only when a title / caption is set.
    title_font_size: int = DEFAULT_TITLE_FONT_SIZE
    caption_font_size: int = DEFAULT_CAPTION_FONT_SIZE
    caption_color: str = DEFAULT_CAPTION_COLOR
    #: A small "Made with Scanpath Studio" line under the plot, for a
    #: figure that travels without its caption (`export.annotate_figure`).
    show_credit: bool = False
    playback_speed: float = 1.0
    gaze_history: str = "current"
    gaze_trail_ms: int = 250
    gaze_hold: bool = False
    gaze_fade: bool = False
    #: Replay only. Follow the assigned word for the duration of each fixation.
    highlight_current_word: bool = False
    #: Replay only: the current fixation's marker grows from small to its full
    #: duration size over the fixation's own duration.
    grow_fixations: bool = False
    #: Replay only: every fixation before the current one, its number and the
    #: saccades are drawn faded.
    fade_fixations: bool = False
    #: The share of its full size a growing fixation starts at.
    grow_start: float = DEFAULT_GROW_START
    #: The share of its opacity a faded fixation, number or saccade keeps.
    fade_opacity: float = DEFAULT_FADE_OPACITY
    #: Replay only: of the fixations before the current one, only the last
    #: ``trail_length`` stay drawn, with their numbers and the saccades
    #: between them; the older ones disappear.
    trail_fixations: bool = False
    trail_length: int = DEFAULT_TRAIL_LENGTH
    #: Replay only: shade the screen at the opacity ``spotlight_shade``, except
    #: a circle ``spotlight_size`` of the screen's width across round the
    #: current gaze (the raw gaze point when samples play, else the current
    #: fixation).
    gaze_spotlight: bool = False
    spotlight_size: float = DEFAULT_SPOTLIGHT_SIZE
    spotlight_shade: float = DEFAULT_SPOTLIGHT_SHADE
    #: Replay only: play fixations without a recorded start time at an
    #: estimated one. Off, a reading that lacks any is not replayed.
    estimate_onsets: bool = False
    #: Replay only: the pause between two fixations when the data records no
    #: start time to place them by. Recorded start times never move.
    fixation_gap_ms: int = DEFAULT_FIXATION_GAP_MS
    label_a: str = "Scanpath A"
    label_b: str = "Scanpath B"
    show_legend: bool = False
    autoplay: bool = True
    anim_grid_step_ms: float | None = None
    anim_max_frames: int | None = None
    trial_labels: tuple[str, str] | None = None
    layout: str = "overlay"
    style_a: dict[str, object] | None = None
    style_b: dict[str, object] | None = None
    # Scanpath B's own screen, honoured *only* by `_split_comparison`'s
    # `_split_geometry` / `_split_panel_images` (side-by-side / stacked).
    # `None` means "the same screen as A", which is every same-dataset
    # comparison. Overlay never needs these: a cross-dataset pair may overlay
    # only when both screens are equal, so there is no second canvas for it to
    # reconcile.
    canvas_b: tuple[int, int] | None = None
    stimulus_image_b: str | None = None
    stimulus_image_size_b: tuple[float, float] | None = None
    stimulus_image_origin_b: tuple[float, float] | None = None
    # Which reading supplies the stimulus layer (word boxes + labels) on an
    # OVERLAY: "both" (the default), "a", or "b". Two datasets' AOIs coincide
    # only when the text is identical, so an overlay across corpora can
    # otherwise stack two offset sets of rectangles. Split layouts ignore it —
    # each panel owns its own stimulus, and hiding one panel's boxes would just
    # leave a blank half.
    compare_stimulus: str = "both"
    #: The scanpaths after B (C, then D), each sequence aligned by position:
    #: entry ``i`` is scanpath ``i + 2``'s, read as its B counterpart is.
    #: ``labels_extra`` names a co-animation's trails (``label_b``),
    #: ``styles_extra`` styles each (``style_b``), ``canvases_extra`` /
    #: ``stimulus_images_extra`` (``(path, size, origin)``) give a split
    #: layout's panel its own screen and page (``canvas_b`` /
    #: ``stimulus_image*_b``), and ``fixation_flags_extra`` filters a
    #: co-animation's trail (``fixation_flags_b``). A missing entry is unset.
    labels_extra: tuple[str, ...] = ()
    styles_extra: tuple[dict[str, object] | None, ...] = ()
    canvases_extra: tuple[tuple[int, int] | None, ...] = ()
    stimulus_images_extra: tuple[
        tuple[str | None, tuple[float, float] | None, tuple[float, float] | None]
        | None,
        ...,
    ] = ()
    fixation_flags_extra: tuple[dict[str, dict[str, object]] | None, ...] = ()
    # The dataset's own names for the columns the figure's text names
    # (hover rows, colour-bar and legend titles, non-spatial axis titles),
    # canonical column → label. Built by the caller (`tabs`); not a figure
    # option, so no option set, link or `render` flag carries it.
    column_labels: dict[str, str] | None = None
    #: Every label a categorical ``color_by`` column takes across the dataset
    #: (`category_vocabulary`). The category colours are assigned over all of
    #: them, so a category keeps its colour from figure to figure; ``None``
    #: assigns them over the figure's own labels. Derived from the data by the
    #: caller, not a figure option, so no option set, link, settings file or
    #: `render` flag carries it.
    color_categories: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        """Read every value by `parse_all`, however the settings were built:
        a choice in any spelling is stored as the builders compare it, and a
        value out of range or none of the choices raises ``ValueError`` here,
        naming the field. Reading a value already read changes nothing."""
        given = {field.name: getattr(self, field.name) for field in fields(self)}
        for name, value in parse_all(given).items():
            if value is not given[name]:
                object.__setattr__(self, name, value)

    @classmethod
    def from_mapping(
        cls,
        settings: FigureSettings | Mapping[str, Any] | None = None,
        /,
        **overrides: object,
    ) -> FigureSettings:
        """Build settings from another instance or a plain option mapping
        (each value read as `__post_init__` reads it)."""
        valid = {field.name for field in fields(cls)}
        unknown = sorted(set(overrides) - valid)
        if isinstance(settings, FigureSettings):
            if unknown:
                raise TypeError(f"Unknown figure settings: {', '.join(unknown)}")
            return replace(settings, **overrides) if overrides else settings
        values = dict(settings or {})
        unknown = sorted((set(values) | set(overrides)) - valid)
        if unknown:
            raise TypeError(f"Unknown figure settings: {', '.join(unknown)}")
        values.update(overrides)
        return cls(**values)

    def with_overrides(self, **overrides: object) -> FigureSettings:
        """Return a copy with the named settings replaced."""
        return self.from_mapping(self, **overrides)

    def for_builder(self, names: Iterable[str]) -> dict[str, Any]:
        """Return just the fields consumed by one concrete renderer."""
        return {name: getattr(self, name) for name in names}

    @classmethod
    def defaults(cls, names: Iterable[str]) -> dict[str, Any]:
        """Return dataclass defaults for the requested non-context fields."""
        defaults: dict[str, Any] = {}
        by_name = {field.name: field for field in fields(cls)}
        for name in names:
            field = by_name.get(name)
            if field is None:
                continue
            if field.default is not MISSING:
                defaults[name] = field.default
        return defaults


EVERYWHERE: frozenset[Mode] = frozenset(Mode)
#: The still figures; the replay draws no heatmap or chart axes.
STILL: frozenset[Mode] = frozenset({Mode.STATIC, Mode.COMPARISON})
STATIC_ONLY: frozenset[Mode] = frozenset({Mode.STATIC})
REPLAY: frozenset[Mode] = frozenset({Mode.REPLAY, Mode.CO_REPLAY})
#: One scanpath's styles, which each scanpath's own style replaces in a
#: comparison and a co-replay (`STYLE_KEYS_FOR_TWO_SCANPATHS`).
ONE_SCANPATH: frozenset[Mode] = frozenset({Mode.STATIC, Mode.REPLAY})
#: The word boxes' outline colour, which a still comparison draws in each
#: scanpath's own style instead.
NOT_STILL_COMPARISON: frozenset[Mode] = frozenset(
    {Mode.STATIC, Mode.REPLAY, Mode.CO_REPLAY}
)
COMPARISON_ONLY: frozenset[Mode] = frozenset({Mode.COMPARISON})
TWO_SCANPATHS: frozenset[Mode] = frozenset({Mode.COMPARISON, Mode.CO_REPLAY})
CO_REPLAY: frozenset[Mode] = frozenset({Mode.CO_REPLAY})
#: Set by the caller from the data and accepted by no builder as a keyword.
NOWHERE: frozenset[Mode] = frozenset()

_NO_ALIASES: Mapping[str, str] = MappingProxyType({})


@dataclass(frozen=True, kw_only=True)
class _Field:
    name: str = field(kw_only=False)
    views: frozenset[Mode] = EVERYWHERE
    #: What the option does: the help of the flag `cli` generates from this
    #: entry (argparse's, so a literal ``%`` is ``%%``), and
    #: `api.figure_options`' description of an option no ``render`` flag
    #: sets. The rest are described by their flag's help.
    help: str = ""
    #: The value name of the flag `cli` generates from this entry; a pair
    #: names each of its two values.
    metavar: str | tuple[str, str] | None = None
    #: Released spellings of that flag, which it also takes, listed before
    #: its own. A switch's spellings are `cli`'s ``--no-`` pair alone.
    flags: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class Switch(_Field):
    """On or off."""


@dataclass(frozen=True, kw_only=True)
class Number(_Field):
    """A number; with ``bounds``, the hard limits `parse` holds it to (an
    opacity's 0–1), not a control's range."""

    bounds: tuple[float, float] | None = None
    #: A command line takes a whole number only.
    integer: bool = False


@dataclass(frozen=True, kw_only=True)
class Color(_Field):
    """A CSS colour."""


@dataclass(frozen=True, kw_only=True)
class Choice(_Field):
    """One of ``values``, read in any case and spacing, or by an alias."""

    values: tuple[str, ...]
    aliases: Mapping[str, str] = field(default_factory=lambda: _NO_ALIASES)


@dataclass(frozen=True, kw_only=True)
class Column(_Field):
    """The name of a column of the data."""


@dataclass(frozen=True, kw_only=True)
class Text(_Field):
    """Free text: a label, a file path, a Plotly colour scale's name."""


@dataclass(frozen=True, kw_only=True)
class Pair(_Field):
    """Two numbers: a range, a size or a position."""

    #: A command line takes whole numbers only.
    integer: bool = False
    #: Two different finite numbers, read as a ``(low, high)`` pair of floats
    #: in whichever order they are given.
    ordered: bool = False


@dataclass(frozen=True, kw_only=True)
class Many(_Field):
    """A list of names. ``picked``: of fixations or words picked by hand
    (`selection.picked_names`)."""

    picked: bool = False


@dataclass(frozen=True, kw_only=True)
class Composite(_Field):
    """A mapping with keys of its own (legend placement, flag styles, a
    scanpath's style)."""


@dataclass(frozen=True, kw_only=True)
class Context(_Field):
    """Not an option: the canvas, the font and what the caller derives from
    the data."""


Field = (
    Switch | Number | Color | Choice | Column | Text | Pair | Many | Composite | Context
)

_OPACITY = (0.0, 1.0)
_GROW_START = (0.05, 1.0)
_COLORBAR_ORIENTATIONS = ("Vertical", "Horizontal")


def _chart_axis_text(axis: str, direction: str) -> tuple[Field, ...]:
    """A chart axis's title, ticks and limits (``axis`` ``"x"`` or ``"y"``)."""
    chart = f"a static chart's {direction} axis"
    position = (
        (
            Choice(
                "y_axis_title_position",
                values=Y_TITLE_POSITIONS,
                views=STILL,
                help=f"The title of {chart}: rotated beside the tick labels "
                "(side, default) or as one line above the plot (above).",
            ),
        )
        if axis == "y"
        else ()
    )
    return (
        Text(
            f"{axis}_axis_title",
            views=STILL,
            help=f"The title of {chart}, instead of its field's name ('' hides it).",
            metavar="TEXT",
        ),
        *position,
        Number(
            f"{axis}_tick_step",
            bounds=TICK_STEP_BOUNDS,
            views=STILL,
            help=f"The distance between two ticks on {chart}, in the axis's "
            "units (default: automatic).",
            metavar="STEP",
        ),
        Text(
            f"{axis}_tick_suffix",
            views=STILL,
            help=f"Text after each tick label on {chart}, e.g. ' s'.",
            metavar="TEXT",
        ),
        Pair(
            f"chart_{axis}_range",
            ordered=True,
            views=STILL,
            help=f"Show {chart} from LOW to HIGH, in the axis's units, instead "
            "of fitting what is drawn.",
            metavar=("LOW", "HIGH"),
        ),
    )


def _colorbar_style(bar: str, views: frozenset[Mode]) -> tuple[Field, ...]:
    """The style of one of the `COLOR_BARS`."""
    title = f"{bar.replace('_', ' ').capitalize()} color bar:"
    return (
        Choice(
            f"{bar}_colorbar_orientation",
            values=_COLORBAR_ORIENTATIONS,
            views=views,
            help=f"{title} beside the plot (vertical, default) or below it.",
        ),
        Number(
            f"{bar}_colorbar_tickangle",
            bounds=(-90, 90),
            integer=True,
            views=views,
            help=f"{title} tick-label angle, -90–90 (default: 0).",
            metavar="DEG",
        ),
        Number(
            f"{bar}_colorbar_tickfont_size",
            integer=True,
            views=views,
            help=f"{title} tick-label size (default: 12).",
            metavar="PX",
        ),
        Number(
            f"{bar}_colorbar_thickness",
            bounds=COLORBAR_THICKNESS_BOUNDS,
            integer=True,
            views=views,
            help=f"{title} thickness, 4–40 px (default: 14).",
            metavar="PX",
        ),
        Number(
            f"{bar}_colorbar_length",
            bounds=COLORBAR_LENGTH_BOUNDS,
            views=views,
            help=f"{title} length as a share of the plot's side, 0.1–1.0 "
            "(default: a third of its height upright, 0.6 of its width lying down).",
            metavar="F",
        ),
    )


#: In `FigureSettings`' order; `tests/test_figure_fields.py` holds the two
#: equal.
FIELDS: tuple[Field, ...] = (
    Context("canvas_width"),
    Context("canvas_height"),
    Context("base_font_size"),
    Context("font_family"),
    Column(
        "x_field",
        views=STILL,
        help="Horizontal axis of the static chart (default: x). Choose a numeric "
        "fixation field, @elapsed_seconds from the first recorded fixation, or a "
        "raw sample field such as timestamp_ms, sample_index, pupil_area or "
        "pupil_diameter. word_id places both fixations and raw samples by word "
        "number: a raw sample, or a fixation without a Word ID, is on the word "
        "whose box it falls in.",
        metavar="FIELD",
    ),
    Column(
        "y_field",
        views=STILL,
        help="Vertical axis of the static chart (default: y). Takes the same fields "
        "as --x-field.",
        metavar="FIELD",
    ),
    Switch(
        "reverse_x_axis",
        views=STILL,
        help="Reverse the horizontal axis of a static chart.",
    ),
    Switch(
        "reverse_y_axis",
        views=STILL,
        help="Reverse the vertical axis of a static chart.",
    ),
    *_chart_axis_text("x", "horizontal"),
    *_chart_axis_text("y", "vertical"),
    Switch("show_word_boxes", help="Draw the word boxes."),
    Color(
        "word_box_color",
        views=NOT_STILL_COMPARISON,
        help="Word-box outline color (default: #6c757d). In a comparison, each "
        "scanpath's boxes are outlined in its color instead.",
        metavar="COLOR",
    ),
    Number(
        "word_box_line_opacity",
        bounds=_OPACITY,
        help="Word-box outline opacity, 0–1; 0 draws the fill only (default: 1). "
        "Below 1 the outline color must be #rrggbb, #rgb or rgb(r, g, b).",
        metavar="O",
    ),
    Color(
        "word_box_fill_color",
        help="Word-box fill color, drawn at --word-box-fill-opacity: #rrggbb, "
        "#rgb or rgb(r, g, b) (default: #646464).",
        metavar="COLOR",
    ),
    Number(
        "word_box_fill_opacity",
        bounds=_OPACITY,
        help="Word-box fill opacity, 0–1; 0 draws outlines only (default: 0.05).",
        metavar="O",
    ),
    Switch("show_text", help="Draw the stimulus text."),
    Switch("show_fixations", help="Draw the fixations."),
    Switch("show_fixation_index", help="Number the fixations in reading order."),
    Switch("show_saccades", help="Draw the saccades."),
    Switch("show_heatmap", views=STILL, help="Draw the heatmap."),
    Column(
        "color_by",
        help="Fixations table column to color the fixations by, e.g. duration_ms, "
        "or 'line' for each fixation's text line (same as --color-by-line). "
        f"Default: '{UNIFORM_COLOR_FIELD}', one color, since marker size already "
        "shows duration.",
        metavar="FIELD",
    ),
    Column("heatmap_metric", views=STILL),
    Switch("show_saccade_arrows", help="Draw an arrowhead on each saccade."),
    Choice(
        "heatmap_style",
        values=("Word boxes", "Smoothed"),
        views=STATIC_ONLY,
        help="Heatmap style: word-boxes tints each word box, smoothed blurs the "
        "fixations (default: word-boxes).",
    ),
    Choice(
        "heatmap_norm",
        values=("Linear", "Log"),
        views=STILL,
        help="Heatmap color scaling: linear (default) or log. Log keeps a few "
        "words with long dwell times from washing out the rest.",
    ),
    Number(
        "heatmap_opacity",
        bounds=HEATMAP_OPACITY_BOUNDS,
        views=STILL,
        help="Heatmap opacity, 0.05–1.0 (default: 0.5 for word-boxes, or 0.35 for "
        "a trial with no word boxes; 0.45 for smoothed).",
        metavar="O",
    ),
    Number(
        "heatmap_sigma_px",
        views=STATIC_ONLY,
        flags=("--heatmap-sigma",),
        metavar="PX",
        help="Blur of --heatmap-style smoothed, as a Gaussian σ in px "
        "(default: 2%% of the data's larger span, at least 8 px).",
    ),
    Pair(
        "marker_size_range",
        integer=True,
        help="Smallest and largest fixation marker size in px, e.g. 4 12 "
        "(default: 8 24). A smaller range suits thumbnails.",
        metavar=("MIN", "MAX"),
    ),
    Choice(
        "marker_size_scale",
        values=tuple(MARKER_SIZE_SCALES),
        help="How duration sets marker size (default: sqrt). sqrt, linear and log "
        "map --marker-duration-range onto --marker-size-range, so a duration gets "
        "the same size in every trial, comparison and replay. With sqrt, marker "
        "area grows with duration. relative stretches each figure from its "
        "shortest to its longest fixation.",
    ),
    Pair(
        "marker_duration_range",
        help="The durations in ms that get the smallest and largest marker "
        "(default: 50 600). Shorter and longer fixations are clamped to them. Not "
        "used by --marker-size-scale relative.",
        metavar=("LO", "HI"),
    ),
    Switch(
        "show_duration_size_legend",
        help="Draw reference circles labeled in milliseconds for the sqrt, linear or log fixation size scale.",
    ),
    Composite("legend_layout"),
    Number(
        "fixation_index_font_size",
        integer=True,
        help=f"Size of the fixation index numbers (default: {DEFAULT_ORDER_FONT_SIZE}).",
        metavar="PX",
    ),
    Color(
        "fixation_index_font_color",
        views=ONE_SCANPATH,
        help="Color of the fixation index numbers for a single scanpath "
        f"(default: {DEFAULT_ORDER_FONT_COLOR}).",
        metavar="COLOR",
    ),
    Choice(
        "fixation_index_position",
        values=tuple(ORDER_LABEL_POSITIONS),
        aliases={
            "top": "above",
            "center": "inside",
            "middle": "inside",
            "bottom": "below",
        },
        help="Where each fixation index number sits on its fixation "
        f"(default: {DEFAULT_ORDER_LABEL_POSITION}).",
    ),
    Switch(
        "show_fixation_colorbar", help="Draw the color bar for numeric fixation colors."
    ),
    *_colorbar_style("fixation", EVERYWHERE),
    Switch("show_heatmap_colorbar", views=STILL, help="Draw the heatmap color bar."),
    *_colorbar_style("heatmap", STILL),
    Pair(
        "fixation_color_range",
        help="Fix the --color-by color scale to LO..HI instead of the trial's "
        "range, so several figures share one scale.",
        metavar=("LO", "HI"),
    ),
    Pair(
        "heatmap_color_range",
        views=STILL,
        help="Fix the heatmap's color scale to LO..HI instead of the trial's range.",
        metavar=("LO", "HI"),
    ),
    Text(
        "fixation_colorscale",
        help="Color scale for --color-by, e.g. Viridis (default: "
        f"{DEFAULT_FIXATION_COLORSCALE}).",
        metavar="NAME",
    ),
    Text(
        "heatmap_colorscale",
        views=STILL,
        help=f"Heatmap color scale, e.g. Greens (default: {DEFAULT_HEATMAP_COLORSCALE}).",
        metavar="NAME",
    ),
    Switch("show_raw_gaze"),
    Choice(
        "raw_gaze_color_mode",
        values=RAW_GAZE_COLOR_MODES,
        aliases={"time": "By time", "one": "One color"},
        views=ONE_SCANPATH,
        help="Color raw gaze samples by recorded time (sample order without "
        "timestamps), or all in --raw-gaze-color (default: by-time). In a "
        "comparison, each scanpath's samples are drawn in its color instead.",
    ),
    Color(
        "raw_gaze_color",
        views=ONE_SCANPATH,
        help="Raw gaze sample color for --raw-gaze-color-mode one-color, and for "
        "samples with neither timestamps nor an order (default: #888888). In a "
        "comparison, each scanpath's samples are drawn in its color instead.",
        metavar="COLOR",
    ),
    Number(
        "raw_gaze_marker_size",
        bounds=(1.0, 12.0),
        help="Raw gaze sample size, 1–12 px (default: 4).",
        metavar="PX",
    ),
    Number(
        "raw_gaze_opacity",
        bounds=(0.1, 1.0),
        help="Raw gaze sample opacity, 0.1–1.0 (default: 0.6).",
        metavar="O",
    ),
    Switch(
        "show_raw_gaze_legend",
        views=ONE_SCANPATH,
        help="Name the raw gaze samples in the legend (default: off).",
    ),
    Switch(
        "show_raw_gaze_colorbar",
        views=ONE_SCANPATH,
        help="Draw the color bar of raw gaze samples colored by time.",
    ),
    *_colorbar_style("raw_gaze", ONE_SCANPATH),
    Choice(
        "highlight_style",
        values=("Mark text", "Mark border", "Underline", "None"),
        help="How the --highlight-column words are marked: mark-text recolors "
        "them, mark-border outlines their boxes, underline underlines each word, "
        "none hides the marks (default: mark-text).",
    ),
    Column("highlight_column"),
    Many(
        "highlight_tags",
        help="With --highlight-column annotation_tags, mark only the words with "
        "one of these tags: Target,Review (default: any tag).",
    ),
    Color(
        "saccade_color",
        views=ONE_SCANPATH,
        help="Saccade line and arrow color, as hex or a CSS name (default: "
        f"{SACCADE_COLOR}).",
        metavar="COLOR",
    ),
    Choice(
        "saccade_style",
        values=tuple(SACCADE_DASH_OPTIONS.values()),
        aliases={
            "".join(ch for ch in label.casefold() if ch.isalnum()): value
            for label, value in SACCADE_DASH_OPTIONS.items()
        },
        views=ONE_SCANPATH,
        help="Saccade line dash style (default: solid).",
    ),
    Number(
        "saccade_width",
        bounds=SACCADE_WIDTH_BOUNDS,
        views=ONE_SCANPATH,
        help="Saccade line width in px, "
        f"{SACCADE_WIDTH_BOUNDS[0]:g}–{SACCADE_WIDTH_BOUNDS[1]:g} "
        f"(default: {DEFAULT_SACCADE_WIDTH:g}).",
        metavar="PX",
    ),
    Number(
        "saccade_opacity",
        bounds=_OPACITY,
        help="Opacity of saccade lines and arrows, 0–1 "
        f"(default: {DEFAULT_SACCADE_OPACITY:g}).",
        metavar="O",
    ),
    Number(
        "saccade_arrow_size",
        bounds=SACCADE_ARROW_SIZE_BOUNDS,
        help="Size of the --saccade-arrows arrowheads, 4–40 px (default: 12).",
        metavar="PX",
    ),
    Choice(
        "saccade_arrow_position",
        values=("Middle", "End"),
        help="Where the --saccade-arrows arrowheads sit: at the middle of each "
        "saccade (default), or at its end, touching the fixation it lands on.",
    ),
    Choice(
        "saccade_color_mode",
        values=SACCADE_COLOR_MODES,
        aliases={
            "type": "By type",
            "direction": "Forward / regression",
            "bydirection": "Forward / regression",
        },
        views=STATIC_ONLY,
        help="Color saccades uniformly, by direction, or by reading type.",
    ),
    Composite("saccade_type_colors", views=STATIC_ONLY),
    Switch(
        "show_saccade_type_legend",
        views=STATIC_ONLY,
        help="Draw the Saccade types legend when saccades are colored by reading type.",
    ),
    Switch(
        "show_color_legend",
        help="Draw the legend for categorical fixation colors and highlighted fixations.",
    ),
    Switch(
        "show_highlight_legend", help="Draw the legend naming the highlighted words."
    ),
    Many("saccade_types", views=STILL),
    Choice(
        "saccade_render_mode",
        values=("Straight", "Arc"),
        aliases={"arcs": "Arc"},
        views=STATIC_ONLY,
        help="Draw saccades as straight segments or upward arcs.",
    ),
    Choice(
        "saccade_source",
        values=SACCADE_SOURCES,
        aliases={"fixations": "Derived", "tracker": "Recorded", "events": "Recorded"},
        views=STILL,
        help="Draw each saccade between consecutive fixations (Derived, the "
        "default), or the tracker's recorded saccades, from their recorded "
        "start to end point, when the fixations carry them (Recorded).",
    ),
    Switch(
        "fixation_snap_to_line",
        views=STATIC_ONLY,
        help="Move each fixation vertically to its word's line, or the nearest line. The snap position sets its height on that line.",
    ),
    Number(
        "fixation_snap_position",
        views=STATIC_ONLY,
        flags=("--snap-position",),
        metavar="LINES",
        help="Where on its line a snapped fixation sits, in line heights from the "
        "line's middle: 0 centers it, -0.5 is the top edge, 0.5 the bottom edge "
        f"(default: {DEFAULT_SNAP_POSITION:g}). Used with --snap-fixations.",
    ),
    Switch(
        "hollow_fixations",
        views=ONE_SCANPATH,
        help="Draw the fixations as outlines instead of filled markers.",
    ),
    Number(
        "fixation_opacity",
        bounds=_OPACITY,
        views=ONE_SCANPATH,
        help=f"Opacity of fixation markers, 0–1 (default: {DEFAULT_FIXATION_OPACITY:g}).",
        metavar="O",
    ),
    Number(
        "fixation_outline_width",
        bounds=FIXATION_OUTLINE_WIDTH_BOUNDS,
        help="Outline width around each filled fixation marker, 0–5 px; 0 draws "
        "none (default: 0.5).",
        metavar="PX",
    ),
    Color(
        "fixation_outline_color",
        help="Color of that outline (default: #111111).",
        metavar="COLOR",
    ),
    Color(
        "fixation_color",
        views=ONE_SCANPATH,
        help=f"Fixation color when --color-by is '{UNIFORM_COLOR_FIELD}' "
        f"(default: {DEFAULT_FIXATION_COLOR}).",
        metavar="COLOR",
    ),
    Choice(
        "fixation_symbol",
        values=tuple(FIXATION_SYMBOLS),
        help="Fixation marker shape. Unlike color, shape survives a grayscale "
        f"print (default: {DEFAULT_FIXATION_SYMBOL}).",
    ),
    Color(
        "text_color",
        help="Stimulus text color (default: #000000).",
        metavar="COLOR",
    ),
    Color(
        "highlight_text_color",
        help="Color of the --highlight-column words under --highlight-style "
        "mark-text (default: #D55E00).",
        metavar="COLOR",
    ),
    Switch(
        "redact_text",
        help="Replace each word with a rounded block in the text color and hide its "
        "text in tooltips. Preserves the text layout while concealing the words "
        "(the app's Text → Redact).",
    ),
    Color(
        "background_color",
        help="Plot background color (default: #ffffff).",
        metavar="COLOR",
    ),
    Color(
        "font_color",
        help="Color of the figure's own text: a chart's axis titles and tick "
        "labels, legends and color bars "
        f"(default: {DEFAULT_FONT_COLOR}, with black legends; light on a dark "
        "background).",
        metavar="COLOR",
    ),
    Switch(
        "color_by_line",
        help="Color each fixation by the text line it lands on, with the lines "
        "found from the word boxes. Overrides --color-by. Same as --color-by line.",
    ),
    Composite("fixation_flags"),
    Composite("fixation_flags_b", views=CO_REPLAY),
    Color(
        "highlight_border_color",
        help="Box color under --highlight-style mark-border (default: #000000).",
        metavar="COLOR",
    ),
    Many(
        "selected_fixations",
        views=STATIC_ONLY,
        picked=True,
        help="Mark these fixations, named by their index in the trial: "
        "26,33 marks the 26th and the 33rd. In a trial that repeats an index, "
        "26:2 is the second fixation 26.",
    ),
    Choice(
        "selected_fixation_symbol",
        views=STATIC_ONLY,
        values=tuple(FIXATION_FLAG_MARKERS),
        help="Shape drawn around the --selected-fixations; x and star are drawn on "
        f"their centers (default: {DEFAULT_SELECTION_SYMBOL}).",
    ),
    Color(
        "selected_fixation_color",
        views=STATIC_ONLY,
        help="Color of the --selected-fixations' marks "
        f"(default: {DEFAULT_SELECTION_COLOR}).",
        metavar="COLOR",
    ),
    Many(
        "selected_words",
        views=STATIC_ONLY,
        picked=True,
        help="Mark these words, named by their Word ID: 2,4.",
    ),
    Choice(
        "selected_word_style",
        views=STATIC_ONLY,
        values=SELECTED_WORD_STYLES,
        help="How the --selected-words are marked: shade-box tints and outlines "
        "their boxes, mark-text recolors them, mark-border outlines their boxes, "
        "underline draws a line under them (default: shade-box).",
    ),
    Color(
        "selected_word_color",
        views=STATIC_ONLY,
        help=f"Color of the --selected-words' marks (default: {DEFAULT_SELECTION_COLOR}).",
        metavar="COLOR",
    ),
    Number(
        "line_spacing",
        help="Line spacing, in font sizes: the text's font size is the distance "
        "between lines ÷ N (default: 3, a blank line above and below).",
        metavar="N",
    ),
    Switch(
        "scale_text_to_boxes",
        help="Scale the stimulus text to its recorded word boxes. Turn this off to draw it at the base font size.",
    ),
    Text("stimulus_image"),
    Pair("stimulus_image_size"),
    Pair("stimulus_image_origin"),
    Number(
        "stimulus_image_opacity",
        bounds=(0.1, 1.0),
        metavar="O",
        help="Stimulus image opacity, 0.1–1.0 (default: 1.0 = opaque). Lower it "
        "so the fixations, saccades and word boxes stand out on a busy image.",
    ),
    Switch(
        "show_stimulus_image",
        help="Draw each trial's stimulus image under the scanpath, from the "
        "image_path column of its rows, placed at image_x / image_y. --image-root "
        "fills that column, and --sample ships its images. --stimulus-image takes "
        "precedence.",
    ),
    Switch(
        "fit_to_monitor",
        help="Frame the plot on the full screen. Turn this off to crop to the data.",
    ),
    Number(
        "crop_margin",
        help="The margin around the data, in screen px, when cropping to it "
        "(default: 5%% of the data's extent, at least 20 px). Implies "
        "--crop-to-data.",
        metavar="PX",
    ),
    Pair(
        "x_range",
        ordered=True,
        help="Show the screen from LEFT to RIGHT px across, instead of the full "
        "screen or the crop to the data. Screen axes only.",
        metavar=("LEFT", "RIGHT"),
    ),
    Pair(
        "y_range",
        ordered=True,
        help="Show the screen from TOP to BOTTOM px down, instead of the full "
        "screen or the crop to the data. Screen axes only.",
        metavar=("TOP", "BOTTOM"),
    ),
    Switch("show_plot_frame", help="Draw the border around the plot area."),
    Color(
        "plot_frame_color",
        help="Color of the border around the plot area (default: #000000).",
        metavar="COLOR",
    ),
    Switch(
        "show_coordinate_grid", help="Draw a grid in screen pixels over the scanpath."
    ),
    Number(
        "coordinate_grid_spacing",
        help="The grid's major spacing in px. Implies --coordinate-grid. Leave it "
        "out for an automatic spacing of 1, 2 or 5 × 10ⁿ px.",
        metavar="PX",
    ),
    Number(
        "coordinate_grid_font_size",
        bounds=GRID_FONT_SIZE_BOUNDS,
        integer=True,
        help="Size of the coordinate grid's labels, 6–36 px (default: 18).",
        metavar="PX",
    ),
    Column(
        "heatmap_column",
        views=STATIC_ONLY,
        help="With --heatmap, for a dataset with no fixations: tint each word box "
        "by this numeric Words table column, e.g. gpt2_surprisal, instead of its "
        "total fixation duration.",
        metavar="COLUMN",
    ),
    Text(
        "heatmap_title",
        views=STATIC_ONLY,
        help="Color-bar title for --heatmap-column (default: Value).",
        metavar="TEXT",
    ),
    Column(
        "word_hover_measure",
        metavar="FIELD",
        help="The reading measure a word's hover shows (default: "
        "total_fixation_duration_ms; '' for none).",
    ),
    Many("word_hover_fields"),
    Many("fixation_hover_fields"),
    Switch(
        "show_connectors",
        views=STATIC_ONLY,
        help="Draw a line from each fixation's recorded height to its corrected "
        "one. Set by `plot_scanpath(drift_connectors=True)`.",
    ),
    Context(
        "connector_y",
        views=STATIC_ONLY,
        help="The recorded heights those lines start from. Set by `plot_scanpath`.",
    ),
    Context(
        "illustration_reasons",
        views=STILL,
        help="Why the figure is labeled an illustration. The builder works it out "
        "from `illustration_label`. Pass it only to word the label yourself.",
    ),
    Text(
        "illustration_text",
        help='The Illustration label\'s text (default: "Illustration · <reasons>").',
        metavar="TEXT",
    ),
    Number(
        "title_font_size",
        integer=True,
        bounds=TITLE_FONT_SIZE_BOUNDS,
        flags=("--title-size",),
        metavar="PX",
        help="Size of the title's text, 8–48 px (default: 20).",
    ),
    Number(
        "caption_font_size",
        integer=True,
        bounds=CAPTION_FONT_SIZE_BOUNDS,
        flags=("--caption-size",),
        metavar="PX",
        help="Size of the caption's text, 6–36 px (default: 13).",
    ),
    Color(
        "caption_color",
        help="Color of the --caption text (default: #555555).",
        metavar="COLOR",
    ),
    Switch(
        "show_credit",
        help="Draw a small 'Made with Scanpath Studio' line below the plot.",
    ),
    Number("playback_speed", views=REPLAY),
    Choice(
        "gaze_history",
        values=("current", "trail", "all"),
        views=REPLAY,
        help="Raw gaze during replay: current point, timed trail, or all samples so far.",
    ),
    Number(
        "gaze_trail_ms",
        bounds=(1, 60000),
        integer=True,
        views=REPLAY,
        help="Length of the raw gaze trail in milliseconds of recording time.",
        metavar="MS",
    ),
    Switch(
        "gaze_hold",
        views=REPLAY,
        help="Hold the last current gaze point through missing samples.",
    ),
    Switch(
        "gaze_fade",
        views=REPLAY,
        help="Fade older raw gaze samples in a trail or full history.",
    ),
    Switch(
        "highlight_current_word",
        views=REPLAY,
        help="Highlight the word assigned to each fixation during playback. "
        "The highlight clears when the fixation ends.",
    ),
    Switch(
        "grow_fixations",
        views=REPLAY,
        help="With --animate: the current fixation starts small and reaches its "
        "full size when its duration has passed.",
    ),
    Switch(
        "fade_fixations",
        views=REPLAY,
        help="With --animate: draw the fixations before the current one, their "
        "numbers and the saccades faded.",
    ),
    Number(
        "grow_start",
        bounds=_GROW_START,
        views=REPLAY,
        help="With --grow-fixations: the share of its full size a fixation starts "
        f"at, {_GROW_START[0]:g}–{_GROW_START[1]:g} "
        f"(default: {DEFAULT_GROW_START:g}).",
        metavar="SHARE",
    ),
    Number(
        "fade_opacity",
        bounds=_OPACITY,
        views=REPLAY,
        help="With --fade-fixations: the share of its opacity what has faded "
        f"keeps, {_OPACITY[0]:g}–{_OPACITY[1]:g} "
        f"(default: {DEFAULT_FADE_OPACITY:g}).",
        metavar="SHARE",
    ),
    Switch(
        "trail_fixations",
        views=REPLAY,
        help="With --animate: keep only the last --trail-length fixations before "
        "the current one, with their numbers and saccades; older ones disappear.",
    ),
    Number(
        "trail_length",
        bounds=TRAIL_LENGTH_BOUNDS,
        integer=True,
        views=REPLAY,
        help="With --trail-fixations: how many fixations before the current one "
        f"stay drawn, {TRAIL_LENGTH_BOUNDS[0]}–{TRAIL_LENGTH_BOUNDS[1]} "
        f"(default: {DEFAULT_TRAIL_LENGTH}; 0 keeps only the current one).",
        metavar="N",
    ),
    Switch(
        "gaze_spotlight",
        views=REPLAY,
        help="With --animate: shade the screen except a circle around the current "
        "gaze (the raw gaze point with --raw-gaze, else the current fixation).",
    ),
    Number(
        "spotlight_size",
        bounds=SPOTLIGHT_SIZE_BOUNDS,
        views=REPLAY,
        help="With --gaze-spotlight: the circle's width as a share of the screen's, "
        f"{SPOTLIGHT_SIZE_BOUNDS[0]:g}–{SPOTLIGHT_SIZE_BOUNDS[1]:g} "
        f"(default: {DEFAULT_SPOTLIGHT_SIZE:g}).",
        metavar="SHARE",
    ),
    Number(
        "spotlight_shade",
        bounds=_OPACITY,
        views=REPLAY,
        help="With --gaze-spotlight: how dark the rest of the screen gets, "
        f"{_OPACITY[0]:g}–{_OPACITY[1]:g} "
        f"(default: {DEFAULT_SPOTLIGHT_SHADE:g}; 1 is black).",
        metavar="SHARE",
    ),
    Switch(
        "estimate_onsets",
        views=REPLAY,
        help="With --animate: play fixations that have no recorded start time at "
        "one estimated from the durations and the recorded start times. Without "
        "it, a reading that lacks any start time is not replayed.",
    ),
    Number(
        "fixation_gap_ms",
        bounds=FIXATION_GAP_BOUNDS,
        integer=True,
        views=REPLAY,
        help="With --estimate-onsets: the pause between two fixations when the data has "
        "no start times to place them by, "
        f"{FIXATION_GAP_BOUNDS[0]}–{FIXATION_GAP_BOUNDS[1]} ms (default: "
        f"{DEFAULT_FIXATION_GAP_MS}, back to back). Recorded start times stay "
        "as they are.",
        metavar="MS",
    ),
    Text("label_a", views=CO_REPLAY),
    Text("label_b", views=CO_REPLAY),
    Switch("show_legend", views=TWO_SCANPATHS),
    Switch("autoplay", views=REPLAY),
    Number(
        "anim_grid_step_ms",
        views=REPLAY,
        help="With --animate: one frame per MS of reading time (default: 100). A "
        "smaller step is smoother and makes a larger file.",
        metavar="MS",
    ),
    Number(
        "anim_max_frames",
        integer=True,
        views=REPLAY,
        help="With --animate: at most N frames (default: 360). A trial too long "
        "for that many at --anim-grid-step-ms gets a wider step.",
        metavar="N",
    ),
    Context("trial_labels", views=COMPARISON_ONLY),
    Choice(
        "layout",
        values=("overlay", "side_by_side", "stacked"),
        views=COMPARISON_ONLY,
    ),
    Composite("style_a", views=TWO_SCANPATHS),
    Composite("style_b", views=TWO_SCANPATHS),
    Context("canvas_b", views=COMPARISON_ONLY),
    Text("stimulus_image_b", views=COMPARISON_ONLY),
    Pair("stimulus_image_size_b", views=COMPARISON_ONLY),
    Pair("stimulus_image_origin_b", views=COMPARISON_ONLY),
    Choice(
        "compare_stimulus", values=("both", "a", "b", "c", "d"), views=TWO_SCANPATHS
    ),
    Context("labels_extra", views=CO_REPLAY),
    Context("styles_extra", views=TWO_SCANPATHS),
    Context("canvases_extra", views=COMPARISON_ONLY),
    Context("stimulus_images_extra", views=COMPARISON_ONLY),
    Context("fixation_flags_extra", views=CO_REPLAY),
    Context("column_labels", views=NOWHERE),
    Context("color_categories", views=NOWHERE),
)

BY_NAME: Mapping[str, Field] = MappingProxyType({f.name: f for f in FIELDS})

#: A replay of two scanpaths takes the second one's tables as keywords too.
_SECOND_SCANPATH_DATA: Mapping[str, frozenset[Mode]] = MappingProxyType(
    {"words_b": TWO_SCANPATHS, "fixations_b": TWO_SCANPATHS}
)
_SECOND_SCANPATH_HELP: Mapping[str, str] = MappingProxyType(
    {
        "words_b": "Scanpath B's Words table when it comes from a second dataset.",
        "fixations_b": "Scanpath B's Fixations table when it comes from a second "
        "dataset.",
    }
)

#: The figure option each two-scanpath style key stands in for: in a
#: comparison and a co-replay each scanpath draws these from its own style
#: (``style_a`` / ``style_b``).
STYLE_KEYS_FOR_TWO_SCANPATHS: Mapping[str, str] = MappingProxyType(
    {
        "fixation_index_font_color": "fixation_color",
        "fixation_color": "fixation_color",
        "fixation_opacity": "fixation_opacity",
        "hollow_fixations": "hollow_fixations",
        "saccade_color": "saccade_color",
        "saccade_style": "saccade_style",
        "saccade_width": "saccade_width",
    }
)
#: The style keys a still comparison draws in its layers rather than its
#: scanpaths' markers.
STATIC_COMPARISON_LAYER_STYLES = frozenset(
    {
        "word_box_color",
        "word_box_fill_color",
        "word_box_line_opacity",
        "word_box_fill_opacity",
        "heatmap_colorscale",
    }
)
#: The fixation index numbers' options, styling the Order layer.
INDEX_LABEL_OPTIONS = (
    "fixation_index_font_size",
    "fixation_index_font_color",
    "fixation_index_position",
)
#: The fixation markers' and the saccades' opacity.
MARK_OPACITIES = ("fixation_opacity", "saccade_opacity")
#: The colour bars' settings (`COLOR_BARS`) and their defaults —
#: the one list the app's settings dicts and saved config copy them by.
COLORBAR_DEFAULTS: Mapping[str, Any] = MappingProxyType(
    FigureSettings.defaults(
        option.name
        for option in FIELDS
        if option.name.endswith("_colorbar") or "_colorbar_" in option.name
    )
)


def default(name: str) -> object:
    """The builders' default for the field ``name``."""
    return FigureSettings.defaults([name])[name]


def bounds(name: str) -> tuple[float, float]:
    """The range of the number option ``name``; ``TypeError`` if it has none."""
    match BY_NAME[name]:
        case Number(bounds=(lo, hi)):
            return lo, hi
        case other:
            raise TypeError(f"{name} ({type(other).__name__}) has no bounds")


def choice(name: str) -> Choice:
    """The choice option ``name``; ``TypeError`` for any other field."""
    match BY_NAME[name]:
        case Choice() as option:
            return option
        case other:
            raise TypeError(f"{name} is a {type(other).__name__}, not a Choice")


def _builder_views(builder: Builder) -> frozenset[Mode]:
    match builder:
        case "static":
            return STATIC_ONLY
        case "comparison":
            # A comparison takes every still option, the ones it doesn't draw
            # included, so an option set for one scanpath is never refused.
            return STILL
        case "animation":
            return REPLAY
        case _:
            assert_never(builder)


def accepted(builder: Builder) -> tuple[str, ...]:
    """The fields ``builder`` takes as keywords, in `FigureSettings`' order."""
    views = _builder_views(builder)
    return tuple(f.name for f in FIELDS if f.views & views)


def _views(name: str) -> frozenset[Mode]:
    field = BY_NAME.get(name)
    return field.views if field else _SECOND_SCANPATH_DATA.get(name, EVERYWHERE)


def drawn_in(names: Iterable[str], view: Mode) -> set[str]:
    """The ``names`` — fields, or the second scanpath's tables — that change a
    figure in ``view``."""
    return {name for name in names if view in _views(name)}


def second_scanpath_only(name: str) -> bool:
    """Whether ``name`` changes a replay only when it has a second scanpath."""
    views = _views(name)
    return Mode.CO_REPLAY in views and Mode.REPLAY not in views


def choices(name: str) -> tuple[str, ...] | None:
    """The values a choice option takes; ``None`` for any other field."""
    match BY_NAME.get(name):
        case Choice(values=values):
            return values
        case _:
            return None


def limits(name: str) -> tuple[float, float] | None:
    """The bounds of the number option ``name``; ``None`` for any other field
    or a number without them."""
    match BY_NAME.get(name):
        case Number(bounds=(lo, hi)):
            return lo, hi
        case _:
            return None


#: The name `api.figure_options` gives each kind of field.
_VALUE_TYPES: Mapping[type[_Field], str] = MappingProxyType(
    {
        Switch: "switch",
        Number: "number",
        Color: "color",
        Choice: "choice",
        Column: "column",
        Text: "text",
        Pair: "pair",
        Many: "names",
        Composite: "mapping",
        Context: "context",
    }
)


def value_type(name: str) -> str:
    """The kind of value the option ``name`` takes: its field's kind
    (``"switch"``, ``"choice"``, …), ``"integer"`` for a whole number, and
    ``"table"`` for the second scanpath's tables."""
    option = BY_NAME.get(name)
    if option is None:
        if name not in _SECOND_SCANPATH_DATA:
            raise KeyError(name)
        return "table"
    if isinstance(option, Number) and option.integer:
        return "integer"
    return _VALUE_TYPES[type(option)]


def help_text(name: str) -> str:
    """What the option ``name`` does, as its entry words it: the help of the
    flag generated from it, or the description of an option no flag sets;
    empty for an option a hand-written flag's help describes."""
    option = BY_NAME.get(name)
    return option.help if option else _SECOND_SCANPATH_HELP[name]


def choice_key(value: object) -> str:
    """``value`` without case, spaces or punctuation: how a choice is matched."""
    return "".join(ch for ch in str(value).casefold() if ch.isalnum())


def cli_choice(value: object) -> str:
    """A choice as a command line spells it: lower case, words joined by
    hyphens (``Word boxes`` → ``word-boxes``, ``side_by_side`` →
    ``side-by-side``)."""
    return str(value).lower().replace(" / ", " ").replace(" ", "-").replace("_", "-")


def _parse_choice(option: Choice, label: str, value: object) -> str:
    if value is None and "None" in option.values:
        return "None"
    key = choice_key(value)
    for choice in option.values:
        if choice_key(choice) == key:
            return choice
    alias = option.aliases.get(key)
    if alias is not None:
        return alias
    raise ValueError(
        f"Unknown {label} {value!r}; choose one of {', '.join(option.values)}."
    )


ComparisonWindow = tuple[int, int] | Literal["all"]


def comparison_window(value: object) -> ComparisonWindow | None:
    """B's own fixation window, including a full reading beside a cropped A."""
    if isinstance(value, str) and value == "all":
        return "all"
    return fixation_window(value) if value is not None else None


def fixation_window(value: object, *, order_bounds: bool = False) -> tuple[int, int]:
    """Two inclusive, one-based fixation indices in the parent reading."""
    if isinstance(value, (str, bytes)) or not isinstance(value, Iterable):
        raise ValueError(
            f"fixation_index_range must be a (start, end) pair, got {value!r}."
        )
    try:
        start, end = value
    except ValueError as exc:
        raise ValueError(
            f"fixation_index_range must be a (start, end) pair, got {value!r}."
        ) from exc

    def index(bound: object) -> int:
        try:
            number = Decimal(str(bound))
            if not math.isfinite(number) or number != number.to_integral_value():
                raise ValueError
            return int(number)
        except (InvalidOperation, ValueError, OverflowError) as exc:
            raise ValueError(
                f"fixation_index_range bounds must be integers, got {value!r}."
            ) from exc

    lo, hi = index(start), index(end)
    if lo < 1 or hi < 1:
        raise ValueError(
            f"fixation_index_range needs 1 <= start <= end (1-based), got {value!r}."
        )
    if lo > hi:
        if order_bounds:
            return hi, lo
        raise ValueError(
            f"fixation_index_range={value!r} is empty: start {lo} is after end {hi}."
        )
    return lo, hi


def _as_float(value: object) -> float:
    if not isinstance(value, SupportsFloat | str):
        return float("nan")
    try:
        return float(value)
    except (ValueError, OverflowError):
        return float("nan")


def _in_bounds(label: str, lo: float, hi: float, number: float, given: object) -> float:
    """``number`` if it lies in ``lo``–``hi``; else a ``ValueError`` quoting
    the value as it was ``given``."""
    if not lo <= number <= hi:
        raise ValueError(f"{label}: expected {lo:g} to {hi:g}, got {given!r}")
    return number


def _parse_as(name: str, label: str, value: object) -> object:
    match BY_NAME.get(name):
        case Many(picked=True):
            return picked_names(value) or None
        case Many() if isinstance(value, Iterator):
            # An export and its reproduction both need to read these names.
            return list(value)
        case Choice() as option:
            return _parse_choice(option, label, value)
        case Number(integer=whole, bounds=(lo, hi)) if value is not None:
            number = _in_bounds(label, lo, hi, _as_float(value), value)
            return int(number) if whole and number % 1 == 0 else number
        case Pair(ordered=True) if value is not None:
            return _ordered_pair(label, value)
        case _:
            return value


def _ordered_pair(label: str, value: object) -> tuple[float, float]:
    """Two different finite numbers as a sorted ``(low, high)``."""
    if isinstance(value, (str, bytes)) or not isinstance(value, Iterable):
        raise ValueError(f"{label}: expected two numbers, got {value!r}")
    items = list(value)
    if len(items) != 2:
        raise ValueError(f"{label}: expected two numbers, got {value!r}")
    a, b = (_as_float(item) for item in items)
    if not (math.isfinite(a) and math.isfinite(b)) or a == b:
        raise ValueError(f"{label}: expected two different numbers, got {value!r}")
    return (min(a, b), max(a, b))


def parse(name: str, value: object) -> object:
    """``value`` for the field ``name``, spelt as the builders compare it: a
    choice in any spelling, a number checked against its bounds. Any other
    field's value is returned as it is; ``ValueError`` for one that is out of
    range or none of the choices. ``highlight_style=None`` is "None"."""
    return _parse_as(name, name, value)


def _read_number(name: str, text: str, *, whole: bool) -> int | float:
    number = _as_float(text)
    if not math.isfinite(number):
        raise ValueError(f"{name}: expected a number, got {text!r}")
    if not whole:
        return number
    if number % 1:
        raise ValueError(f"{name}: expected a whole number, got {text!r}")
    return int(number)


def parse_text(name: str, text: str) -> object:
    """``text`` from a command line for the field ``name``: a number field's,
    or one of a pair's two numbers, read as a finite number (an ``int`` for a
    whole-number field) and held to the field's bounds; any other field's
    `parse`d. A refused number's error quotes ``text``."""
    match BY_NAME.get(name):
        case Number(integer=whole, bounds=(lo, hi)):
            return _in_bounds(name, lo, hi, _read_number(name, text, whole=whole), text)
        case Number(integer=whole) | Pair(integer=whole):
            return _read_number(name, text, whole=whole)
        case _:
            return parse(name, text)


def parse_style(side: str, style: Mapping[str, object]) -> dict[str, object]:
    """One scanpath's style (``side`` is ``style_a`` or ``style_b``), each key
    read as the field of that name; an error names the side and the key. A key's
    former name is refused, since a builder would draw as if it were not there."""
    for key in style:
        if key in RENAMED_STYLE_KEYS:
            raise ValueError(f"{side}: {key!r} is now {RENAMED_STYLE_KEYS[key]!r}.")
    return {key: _parse_as(key, f"{side} {key}", value) for key, value in style.items()}


def parse_all(options: Mapping[str, object]) -> dict[str, Any]:
    """``options`` read by `parse`, ``style_a`` / ``style_b``'s keys too."""
    out = {name: parse(name, value) for name, value in options.items()}
    for side in ("style_a", "style_b"):
        style = out.get(side)
        if isinstance(style, Mapping):
            out[side] = parse_style(side, style)
    if out.get("styles_extra"):
        out["styles_extra"] = tuple(
            parse_style(f"extra_scanpaths[{position}].style", style)
            if isinstance(style, Mapping)
            else style
            for position, style in enumerate(
                cast("Sequence[object]", out["styles_extra"])
            )
        )
    return out
