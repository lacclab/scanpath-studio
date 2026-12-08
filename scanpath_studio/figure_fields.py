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
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import MISSING, dataclass, field, fields, replace
from types import MappingProxyType
from typing import Any, Literal, SupportsFloat, assert_never

from .constants import (
    DEFAULT_CAPTION_COLOR,
    DEFAULT_CAPTION_FONT_SIZE,
    DEFAULT_COLORBAR_THICKNESS,
    DEFAULT_DURATION_SIZE_LEGEND,
    DEFAULT_FADE_OPACITY,
    DEFAULT_FIXATION_COLOR,
    DEFAULT_FIXATION_COLORSCALE,
    DEFAULT_FIXATION_OPACITY,
    DEFAULT_FIXATION_OUTLINE_COLOR,
    DEFAULT_FIXATION_OUTLINE_WIDTH,
    DEFAULT_FIXATION_SYMBOL,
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
    DEFAULT_SNAP_POSITION,
    DEFAULT_TITLE_FONT_SIZE,
    FIXATION_SYMBOLS,
    FONT_FAMILY,
    HIGHLIGHTED_TEXT_COLOR,
    MARKER_SIZE_SCALES,
    ORDER_LABEL_POSITIONS,
    SACCADE_COLOR,
    SACCADE_COLOR_MODES,
    SACCADE_DASH_OPTIONS,
    UNIFORM_COLOR_FIELD,
    WORD_BOX_COLOR,
    WORD_BOX_FILL_COLOR,
    WORD_BOX_FILL_OPACITY,
    WORD_BOX_LINE_OPACITY,
    WORD_LABEL_COLOR,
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
    show_words: bool = True
    #: The word boxes' outline colour at ``word_box_line_opacity``, and their
    #: fill — a colour drawn at ``word_box_fill_opacity``. A comparison outlines
    #: each reading's boxes in its scanpath's ``box_color`` style (its fixation
    #: colour by default) instead, so ``word_box_color`` is static/replay only;
    #: the line opacity applies to every outline.
    word_box_color: str = WORD_BOX_COLOR
    word_box_line_opacity: float = WORD_BOX_LINE_OPACITY
    word_box_fill_color: str = WORD_BOX_FILL_COLOR
    word_box_fill_opacity: float = WORD_BOX_FILL_OPACITY
    show_word_labels: bool = True
    show_fixations: bool = True
    show_order: bool = True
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
    #: ``constants.MARKER_SIZE_SCALES``. The fixed scales ("sqrt", "linear",
    #: "log") map ``marker_duration_range`` (ms) onto it for every figure, so
    #: equal durations draw at equal sizes across trials, comparison sides,
    #: replays and exports; "relative" spans each figure's own durations.
    marker_size_scale: str = DEFAULT_MARKER_SIZE_SCALE
    marker_duration_range: tuple[float, float] = DEFAULT_MARKER_DURATION_RANGE
    #: A few reference circles labelled in ms, drawn under a fixed scale.
    duration_size_legend: bool = DEFAULT_DURATION_SIZE_LEGEND
    #: Where each legend sits, as ``{kind: {"position", "arrangement", "size"}}``
    #: for the kinds in ``LEGEND_KINDS``. A kind left out, or set to "auto"
    #: throughout, is drawn in its default place; whether it is drawn at all is
    #: still its own layer's switch. See :func:`normalize_legend_layout`.
    legend_layout: dict[str, dict[str, object]] | None = None
    order_font_size: int | None = DEFAULT_ORDER_FONT_SIZE
    order_font_color: str = DEFAULT_ORDER_FONT_COLOR
    #: Where the index number sits on its fixation: "above", "inside" or
    #: "below" (``constants.ORDER_LABEL_POSITIONS``).
    order_label_position: str = DEFAULT_ORDER_LABEL_POSITION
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
    heatmap_range: tuple[float, float] | None = None
    fixation_colorscale: str = DEFAULT_FIXATION_COLORSCALE
    heatmap_colorscale: str = DEFAULT_HEATMAP_COLORSCALE
    show_raw_gaze: bool = False
    raw_gaze_color: str = "#888888"
    raw_gaze_marker_size: float = 4.0
    raw_gaze_opacity: float = 0.6
    critical_span_style: str = "Mark text"
    highlight_column: str | None = None
    saccade_color: str = SACCADE_COLOR
    saccade_style: str = "solid"
    saccade_width: float = DEFAULT_SACCADE_WIDTH
    #: The saccade lines' and direction arrows' opacity, one value for
    #: the whole figure (both scanpaths in Compare and the co-animation).
    saccade_opacity: float = DEFAULT_SACCADE_OPACITY
    #: The direction arrowheads' size, in px.
    saccade_arrow_size: float = DEFAULT_SACCADE_ARROW_SIZE
    saccade_color_mode: str = "One color"
    saccade_class_colors: dict[str, str] | None = None
    saccade_type_legend: bool = True
    #: The legend of a categorical ``color_by`` (and the Highlight entries,
    #: raw gaze) — Figure → Legends → Fixation colors → Show.
    show_color_legend: bool = True
    #: The note naming the highlighted words (``highlight_column``) —
    #: Figure → Legends → Text highlight → Show.
    show_highlight_legend: bool = True
    saccade_classes: Iterable[str] | None = None
    saccade_render_mode: str = "Straight"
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
    color_by_line: bool = False
    fixation_flags: dict[str, dict[str, object]] | None = None
    #: Scanpath B's own flags in a co-animation (Animate + Compare);
    #: ``None`` gives B the same ``fixation_flags`` as A.
    fixation_flags_b: dict[str, dict[str, object]] | None = None
    span_border_color: str = "#000000"
    line_spacing: float = DEFAULT_LINE_SPACING
    scale_text_to_boxes: bool = True
    background_image: str | None = None
    background_image_size: tuple[float, float] | None = None
    background_image_origin: tuple[float, float] | None = None
    background_image_opacity: float = 1.0
    #: Draw each reading's own stimulus page: the ``image_path`` on its rows,
    #: at its ``image_x`` / ``image_y`` (`reading_stimulus_image`). Fills only
    #: an empty ``background_image`` (and a split comparison's
    #: ``background_image_b``); an image given explicitly wins. The app places
    #: the page itself, behind its rule on what its server may read, and never
    #: sets this.
    show_stimulus_image: bool = False
    fit_to_monitor: bool = False
    #: The margin, in screen px, around the data when the view is
    #: cropped to it (``fit_to_monitor`` off). ``None`` is the automatic one:
    #: 5% of the data's extent on each axis, at least ``CANVAS_PAD_MIN_PX``.
    crop_margin: float | None = None
    #: The static figure's border round the plot area.
    show_plot_frame: bool = True
    plot_frame_color: str = DEFAULT_PLOT_FRAME_COLOR
    show_coordinate_grid: bool = False
    coordinate_grid_spacing: float | None = None
    #: The grid's tick labels, in px.
    coordinate_grid_font_size: int = DEFAULT_GRID_FONT_SIZE
    word_heatmap_col: str | None = None
    word_heatmap_title: str | None = None
    word_hover_measure: str | None = "total_fixation_duration_ms"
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
    background_image_b: str | None = None
    background_image_size_b: tuple[float, float] | None = None
    background_image_origin_b: tuple[float, float] | None = None
    # Which reading supplies the stimulus layer (word boxes + labels) on an
    # OVERLAY: "both" (the default), "a", or "b". Two datasets' AOIs coincide
    # only when the text is identical, so an overlay across corpora can
    # otherwise stack two offset sets of rectangles. Split layouts ignore it —
    # each panel owns its own stimulus, and hiding one panel's boxes would just
    # leave a blank half.
    compare_stimulus: str = "both"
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

    @classmethod
    def from_mapping(
        cls,
        settings: FigureSettings | Mapping[str, Any] | None = None,
        /,
        **overrides: object,
    ) -> FigureSettings:
        """Build settings from another instance or a plain option mapping."""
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


#: A figure's views: one scanpath drawn still or replayed, two compared still
#: or replayed together.
View = Literal["static", "comparison", "replay", "co_replay"]
#: The three builders: `make_scanpath_figure`, `make_comparison_figure` and
#: `make_scanpath_animation` (which draws both replays).
Builder = Literal["static", "comparison", "animation"]

EVERYWHERE: frozenset[View] = frozenset({"static", "comparison", "replay", "co_replay"})
#: The still figures; the replay draws no heatmap, raw gaze or chart axes.
STILL: frozenset[View] = frozenset({"static", "comparison"})
STATIC_ONLY: frozenset[View] = frozenset({"static"})
REPLAY: frozenset[View] = frozenset({"replay", "co_replay"})
#: One scanpath's styles, which each scanpath's own style replaces in a
#: comparison and a co-replay (`STYLE_KEYS_FOR_TWO_SCANPATHS`).
ONE_SCANPATH: frozenset[View] = frozenset({"static", "replay"})
#: The word boxes' outline colour, which a still comparison draws in each
#: scanpath's own style instead.
NOT_STILL_COMPARISON: frozenset[View] = frozenset({"static", "replay", "co_replay"})
COMPARISON_ONLY: frozenset[View] = frozenset({"comparison"})
TWO_SCANPATHS: frozenset[View] = frozenset({"comparison", "co_replay"})
CO_REPLAY: frozenset[View] = frozenset({"co_replay"})
#: Set by the caller from the data and accepted by no builder as a keyword.
NOWHERE: frozenset[View] = frozenset()

_NO_ALIASES: Mapping[str, str] = MappingProxyType({})


@dataclass(frozen=True, kw_only=True)
class _Field:
    name: str = field(kw_only=False)
    views: frozenset[View] = EVERYWHERE
    #: What the option does: the help of the flag `cli` generates from this
    #: entry, and `api.figure_options`' description of an option no
    #: ``render`` flag sets. The rest are described by their flag's help.
    help: str = ""
    #: The value name of the flag `cli` generates from this entry.
    metavar: str | None = None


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
    aliases: Mapping[str, str] = _NO_ALIASES


@dataclass(frozen=True, kw_only=True)
class Column(_Field):
    """The name of a column of the data."""


@dataclass(frozen=True, kw_only=True)
class Text(_Field):
    """Free text: a label, a file path, a Plotly colour scale's name."""


@dataclass(frozen=True, kw_only=True)
class Pair(_Field):
    """Two numbers: a range, a size or a position."""


@dataclass(frozen=True, kw_only=True)
class Many(_Field):
    """A list of names."""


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
_COLORBAR_ORIENTATIONS = ("Vertical", "Horizontal")

#: In `FigureSettings`' order; `tests/test_figure_fields.py` holds the two
#: equal.
FIELDS: tuple[Field, ...] = (
    Context("canvas_width"),
    Context("canvas_height"),
    Context("base_font_size"),
    Context("font_family"),
    Column("x_field", views=STILL),
    Column("y_field", views=STILL),
    Switch("reverse_x_axis", views=STILL),
    Switch("reverse_y_axis", views=STILL),
    Switch("show_words"),
    Color("word_box_color", views=NOT_STILL_COMPARISON),
    Number("word_box_line_opacity", bounds=_OPACITY),
    Color("word_box_fill_color"),
    Number("word_box_fill_opacity", bounds=_OPACITY),
    Switch("show_word_labels"),
    Switch("show_fixations"),
    Switch("show_order"),
    Switch("show_saccades"),
    Switch("show_heatmap", views=STILL),
    Column("color_by"),
    Column("heatmap_metric", views=STILL),
    Switch("show_saccade_arrows"),
    Choice("heatmap_style", values=("Word boxes", "Smoothed"), views=STATIC_ONLY),
    Choice("heatmap_norm", values=("Linear", "Log"), views=STILL),
    Number("heatmap_opacity", bounds=_OPACITY, views=STILL),
    Number("heatmap_sigma_px", views=STATIC_ONLY),
    Pair("marker_size_range"),
    Choice("marker_size_scale", values=tuple(MARKER_SIZE_SCALES)),
    Pair("marker_duration_range"),
    Switch("duration_size_legend"),
    Composite("legend_layout"),
    Number(
        "order_font_size",
        integer=True,
        help=f"Size of the fixation index numbers (default: {DEFAULT_ORDER_FONT_SIZE}).",
        metavar="PX",
    ),
    Color(
        "order_font_color",
        views=ONE_SCANPATH,
        help="Color of the fixation index numbers for a single scanpath "
        f"(default: {DEFAULT_ORDER_FONT_COLOR}).",
        metavar="COLOR",
    ),
    Choice(
        "order_label_position",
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
    Switch("show_fixation_colorbar"),
    Choice("fixation_colorbar_orientation", values=_COLORBAR_ORIENTATIONS),
    Number("fixation_colorbar_tickangle", integer=True),
    Number("fixation_colorbar_tickfont_size", integer=True),
    Number("fixation_colorbar_thickness", integer=True),
    Number("fixation_colorbar_length"),
    Switch("show_heatmap_colorbar", views=STILL),
    Choice("heatmap_colorbar_orientation", values=_COLORBAR_ORIENTATIONS, views=STILL),
    Number("heatmap_colorbar_tickangle", integer=True, views=STILL),
    Number("heatmap_colorbar_tickfont_size", integer=True, views=STILL),
    Number("heatmap_colorbar_thickness", integer=True, views=STILL),
    Number("heatmap_colorbar_length", views=STILL),
    Pair("fixation_color_range"),
    Pair("heatmap_range", views=STILL),
    Text("fixation_colorscale"),
    Text("heatmap_colorscale", views=STILL),
    Switch("show_raw_gaze", views=STILL),
    Color("raw_gaze_color", views=STATIC_ONLY),
    Number("raw_gaze_marker_size", views=STILL),
    Number("raw_gaze_opacity", bounds=_OPACITY, views=STILL),
    Choice(
        "critical_span_style", values=("Mark text", "Mark border", "Underline", "None")
    ),
    Column("highlight_column"),
    Color("saccade_color", views=ONE_SCANPATH),
    Choice(
        "saccade_style",
        values=tuple(SACCADE_DASH_OPTIONS.values()),
        aliases={
            "".join(ch for ch in label.casefold() if ch.isalnum()): value
            for label, value in SACCADE_DASH_OPTIONS.items()
        },
        views=ONE_SCANPATH,
    ),
    Number("saccade_width", views=ONE_SCANPATH),
    Number(
        "saccade_opacity",
        bounds=_OPACITY,
        help="Opacity of saccade lines and arrows, 0–1 "
        f"(default: {DEFAULT_SACCADE_OPACITY:g}).",
        metavar="O",
    ),
    Number("saccade_arrow_size"),
    Choice(
        "saccade_color_mode",
        values=SACCADE_COLOR_MODES,
        aliases={
            "type": "By type",
            "direction": "Forward / regression",
            "bydirection": "Forward / regression",
        },
        views=STATIC_ONLY,
    ),
    Composite("saccade_class_colors", views=STATIC_ONLY),
    Switch("saccade_type_legend", views=STATIC_ONLY),
    Switch("show_color_legend"),
    Switch("show_highlight_legend"),
    Many("saccade_classes", views=STILL),
    Choice(
        "saccade_render_mode",
        values=("Straight", "Arc"),
        aliases={"arcs": "Arc"},
        views=STATIC_ONLY,
    ),
    Switch("fixation_snap_to_line", views=STATIC_ONLY),
    Number("fixation_snap_position", views=STATIC_ONLY),
    Switch("hollow_fixations", views=ONE_SCANPATH),
    Number(
        "fixation_opacity",
        bounds=_OPACITY,
        views=ONE_SCANPATH,
        help=f"Opacity of fixation markers, 0–1 (default: {DEFAULT_FIXATION_OPACITY:g}).",
        metavar="O",
    ),
    Number("fixation_outline_width"),
    Color("fixation_outline_color"),
    Color("fixation_color", views=ONE_SCANPATH),
    Choice("fixation_symbol", values=tuple(FIXATION_SYMBOLS)),
    Color("text_color"),
    Color("highlight_text_color"),
    Switch("redact_text"),
    Color("background_color"),
    Switch("color_by_line"),
    Composite("fixation_flags"),
    Composite("fixation_flags_b", views=CO_REPLAY),
    Color("span_border_color"),
    Number("line_spacing"),
    Switch("scale_text_to_boxes"),
    Text("background_image"),
    Pair("background_image_size"),
    Pair("background_image_origin"),
    Number("background_image_opacity", bounds=_OPACITY),
    Switch("show_stimulus_image"),
    Switch("fit_to_monitor"),
    Number("crop_margin"),
    Switch("show_plot_frame"),
    Color("plot_frame_color"),
    Switch("show_coordinate_grid"),
    Number("coordinate_grid_spacing"),
    Number("coordinate_grid_font_size", integer=True),
    Column("word_heatmap_col", views=STATIC_ONLY),
    Text("word_heatmap_title", views=STATIC_ONLY),
    Column("word_hover_measure"),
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
    Text("illustration_text"),
    Number("title_font_size", integer=True),
    Number("caption_font_size", integer=True),
    Color("caption_color"),
    Switch("show_credit"),
    Number("playback_speed", views=REPLAY),
    Switch("grow_fixations", views=REPLAY),
    Switch("fade_fixations", views=REPLAY),
    Number("grow_start", bounds=(0.05, 1.0), views=REPLAY),
    Number("fade_opacity", bounds=_OPACITY, views=REPLAY),
    Text("label_a", views=CO_REPLAY),
    Text("label_b", views=CO_REPLAY),
    Switch("show_legend", views=TWO_SCANPATHS),
    Switch("autoplay", views=REPLAY),
    Number("anim_grid_step_ms", views=REPLAY),
    Number("anim_max_frames", integer=True, views=REPLAY),
    Context("trial_labels", views=COMPARISON_ONLY),
    Choice(
        "layout",
        values=("overlay", "side_by_side", "stacked"),
        views=COMPARISON_ONLY,
    ),
    Composite("style_a", views=TWO_SCANPATHS),
    Composite("style_b", views=TWO_SCANPATHS),
    Context("canvas_b", views=COMPARISON_ONLY),
    Text("background_image_b", views=COMPARISON_ONLY),
    Pair("background_image_size_b", views=COMPARISON_ONLY),
    Pair("background_image_origin_b", views=COMPARISON_ONLY),
    Choice("compare_stimulus", values=("both", "a", "b"), views=TWO_SCANPATHS),
    Context("column_labels", views=NOWHERE),
    Context("color_categories", views=NOWHERE),
)

BY_NAME: Mapping[str, Field] = MappingProxyType({f.name: f for f in FIELDS})

#: A replay of two scanpaths takes the second one's tables as keywords too.
_SECOND_SCANPATH_DATA: Mapping[str, frozenset[View]] = MappingProxyType(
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
        "order_font_color": "fix_color",
        "fixation_color": "fix_color",
        "fixation_opacity": "opacity",
        "hollow_fixations": "hollow",
        "saccade_color": "saccade_color",
        "saccade_style": "saccade_style",
        "saccade_width": "saccade_width",
    }
)
#: The style keys a still comparison draws in its layers rather than its
#: scanpaths' markers.
STATIC_COMPARISON_LAYER_STYLES = frozenset(
    {
        "box_color",
        "box_fill_color",
        "box_line_opacity",
        "box_fill_opacity",
        "raw_gaze_color",
        "heatmap_colorscale",
    }
)
#: The ``style_a`` / ``style_b`` keys read as a field's value.
STYLE_KEY_FIELDS: Mapping[str, str] = MappingProxyType(
    {
        "opacity": "fixation_opacity",
        "box_line_opacity": "word_box_line_opacity",
        "box_fill_opacity": "word_box_fill_opacity",
    }
)


#: The fixation index numbers' options, styling the Order layer.
INDEX_LABEL_OPTIONS = ("order_font_size", "order_font_color", "order_label_position")
#: The fixation markers' and the saccades' opacity.
MARK_OPACITIES = ("fixation_opacity", "saccade_opacity")
#: The two colour bars' settings (fixations', heatmap's) and their defaults —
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


def _builder_views(builder: Builder) -> frozenset[View]:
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


def _views(name: str) -> frozenset[View]:
    field = BY_NAME.get(name)
    return field.views if field else _SECOND_SCANPATH_DATA.get(name, EVERYWHERE)


def drawn_in(names: Iterable[str], view: View) -> set[str]:
    """The ``names`` — fields, or the second scanpath's tables — that change a
    figure in ``view``."""
    return {name for name in names if view in _views(name)}


def second_scanpath_only(name: str) -> bool:
    """Whether ``name`` changes a replay only when it has a second scanpath."""
    views = _views(name)
    return "co_replay" in views and "replay" not in views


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
    """What the option ``name`` does, as its entry words it; empty for an
    option its ``render`` flag's help describes instead."""
    option = BY_NAME.get(name)
    return option.help if option else _SECOND_SCANPATH_HELP[name]


def choice_key(value: object) -> str:
    """``value`` without case, spaces or punctuation: how a choice is matched."""
    return "".join(ch for ch in str(value).casefold() if ch.isalnum())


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


def _as_float(value: object) -> float:
    if not isinstance(value, SupportsFloat | str):
        return float("nan")
    try:
        return float(value)
    except (ValueError, OverflowError):
        return float("nan")


def _parse_number(label: str, lo: float, hi: float, value: object) -> float:
    number = _as_float(value)
    if not lo <= number <= hi:
        raise ValueError(f"{label}: expected {lo:g} to {hi:g}, got {value!r}")
    return number


def _parse_as(name: str, label: str, value: object) -> object:
    match BY_NAME.get(name):
        case Choice() as option:
            return _parse_choice(option, label, value)
        case Number(bounds=(lo, hi)) if value is not None:
            return _parse_number(label, lo, hi, value)
        case _:
            return value


def parse(name: str, value: object) -> object:
    """``value`` for the field ``name``, spelt as the builders compare it: a
    choice in any spelling, a number checked against its bounds. Any other
    field's value is returned as it is; ``ValueError`` for one that is out of
    range or none of the choices. ``critical_span_style=None`` is "None"."""
    return _parse_as(name, name, value)


def parse_text(name: str, text: str) -> object:
    """``text`` from a command line for the field ``name``: a number field's
    text read as a finite number, a whole one as ``int``, then `parse`d."""
    option = BY_NAME.get(name)
    if not isinstance(option, Number):
        return parse(name, text)
    number = _as_float(text)
    if not math.isfinite(number):
        raise ValueError(f"{name}: expected a number, got {text!r}")
    if number % 1 == 0:
        return parse(name, int(number))
    if option.integer:
        raise ValueError(f"{name}: expected a whole number, got {text!r}")
    return parse(name, number)


def parse_style(side: str, style: Mapping[str, object]) -> dict[str, object]:
    """One scanpath's style (``side`` is ``style_a`` or ``style_b``), each key
    read as the field it stands for; an error names the side and the key."""
    return {
        key: _parse_as(STYLE_KEY_FIELDS.get(key, key), f"{side} {key}", value)
        for key, value in style.items()
    }


def parse_all(options: Mapping[str, object]) -> dict[str, object]:
    """``options`` read by `parse`, ``style_a`` / ``style_b``'s keys too."""
    out = {name: parse(name, value) for name, value in options.items()}
    for side in ("style_a", "style_b"):
        style = out.get(side)
        if isinstance(style, Mapping):
            out[side] = parse_style(side, style)
    return out
