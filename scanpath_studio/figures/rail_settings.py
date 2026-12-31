"""The rail's settings as the figure builders' keywords.

`controls._collect_viz_settings` gathers what the rail holds, under the rail's
own names and spellings; `build_figure_settings` turns that into the
keywords `plots` and `FigureSettings` take, for the Scanpath view, its
exports, the Comparisons grid and the Share settings file.
`snippet_settings_at_api_defaults` normalizes the
result for Share → Code, which diffs it against the API's defaults.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

import pandas as pd

from ..shared.constants import drift_correction_enabled
from ..shared.session_keys import (
    DESIGN_COLOR_PARAMS,
    DESIGN_FLOAT_PARAMS,
    DESIGN_INT_PARAMS,
    DESIGN_TOGGLE_PARAMS,
    FIXATION_FLAG_TAGS,
    GLOBAL_FIXATION_OPACITY,
    HIGHLIGHT_TAGS,
)
from .figure_fields import (
    BY_NAME,
    COLORBAR_DEFAULTS,
    INDEX_LABEL_OPTIONS,
    choices,
)
from .figure_fields import default as field_default
from .figure_style import (
    BACKGROUND_PRESETS,
    BG_CHOICES,
    BG_CUSTOM_CHOICE,
    COLOR_BARS,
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
    DEFAULT_MARKER_DURATION_RANGE,
    DEFAULT_MARKER_SIZE_SCALE,
    DEFAULT_PLOT_FRAME_COLOR,
    DEFAULT_SACCADE_ARROW_SIZE,
    DEFAULT_SACCADE_WIDTH,
    DEFAULT_SNAP_POSITION,
    DEFAULT_SPOTLIGHT_SHADE,
    DEFAULT_SPOTLIGHT_SIZE,
    DEFAULT_TITLE_FONT_SIZE,
    DEFAULT_TRAIL_LENGTH,
    DEFAULT_WORD_HOVER_MEASURE,
    FIXATION_FLAG_LOOKS,
    LEGEND_ARRANGEMENT_LABELS,
    LEGEND_KINDS,
    SACCADE_CLASS_COLORS,
    SACCADE_CLASS_EDITABLE,
    SACCADE_CLASS_ORDER,
    SACCADE_COLOR,
    SACCADE_DASH_OPTIONS,
    WORD_BOX_COLOR,
    WORD_BOX_FILL_COLOR,
    WORD_BOX_FILL_OPACITY,
    WORD_BOX_LINE_OPACITY,
    WORD_LABEL_COLOR,
    Y_TITLE_POSITIONS,
    canonical_legend_position,
)
from .plots import FigureSettings

#: The rail's design choices that set a figure field of the same name,
#: outside the colour bars' (`COLORBAR_DEFAULTS`).
DESIGN_CHOICE_FIELDS = tuple(
    param
    for group in (
        DESIGN_TOGGLE_PARAMS,
        DESIGN_COLOR_PARAMS,
        DESIGN_INT_PARAMS,
        DESIGN_FLOAT_PARAMS,
    )
    for param in group
    if param in BY_NAME and param not in COLORBAR_DEFAULTS
)


#: How the fixations and words picked by hand are marked.
SELECTION_STYLES = (
    "selected_fixation_symbol",
    "selected_fixation_color",
    "selected_word_style",
    "selected_word_color",
)

#: A chart axis's title, ticks and limits, as the figure options name them.
CHART_AXIS_FIELDS = (
    "x_axis_title",
    "x_tick_step",
    "x_tick_suffix",
    "chart_x_range",
    "y_axis_title",
    "y_axis_title_position",
    "y_tick_step",
    "y_tick_suffix",
    "chart_y_range",
)


#: Figure fields the rail's settings hold under the field's own name and
#: spelling: each is read as it is, or the builders' default when absent.
VIZ_FIELDS = (
    "show_word_boxes",
    "show_fixation_index",
    "show_saccades",
    "show_saccade_arrows",
    "show_heatmap",
    "heatmap_style",
    "heatmap_norm",
    "heatmap_sigma_px",
    "crop_margin",
    "show_coordinate_grid",
    "coordinate_grid_spacing",
    "raw_gaze_color_mode",
    "raw_gaze_color",
    "raw_gaze_marker_size",
    "raw_gaze_opacity",
    "show_raw_gaze_legend",
    "word_box_color",
    "word_box_line_opacity",
    "word_box_fill_color",
    "word_box_fill_opacity",
    "color_by",
    "marker_size_range",
    "marker_size_scale",
    "show_duration_size_legend",
    "legend_layout",
    *INDEX_LABEL_OPTIONS,
    *COLORBAR_DEFAULTS,
    "fixation_color_range",
    "heatmap_color_range",
    "x_range",
    "y_range",
    *CHART_AXIS_FIELDS,
    "fixation_colorscale",
    "heatmap_colorscale",
    "highlight_style",
    "highlight_column",
    "highlight_tags",
    "saccade_color",
    "saccade_width",
    "saccade_opacity",
    "saccade_arrow_position",
    "saccade_color_mode",
    "saccade_type_colors",
    "show_saccade_type_legend",
    "show_color_legend",
    "show_highlight_legend",
    "saccade_types",
    "saccade_render_mode",
    "saccade_source",
    "fixation_snap_to_line",
    "fixation_snap_position",
    "hollow_fixations",
    "fixation_opacity",
    "fixation_color",
    "fixation_symbol",
    "text_color",
    "highlight_text_color",
    "redact_text",
    "color_by_line",
    "fixation_flags",
    "highlight_border_color",
    *SELECTION_STYLES,
    "background_color",
    "font_color",
    "word_hover_measure",
    "word_hover_fields",
    "fixation_hover_fields",
)
_VIZ_DEFAULTS = FigureSettings.defaults(VIZ_FIELDS)


def build_figure_settings(
    viz_settings: dict[str, Any], *, effective_show_raw_gaze: bool
) -> dict[str, Any]:
    """The figure keywords for the rail's ``viz_settings``."""
    metric = viz_settings.get("heatmap_metric")
    return {
        **{name: viz_settings.get(name, _VIZ_DEFAULTS[name]) for name in VIZ_FIELDS},
        # Under the rail's own names or spellings.
        "show_text": viz_settings["show_labels"],
        "show_fixations": viz_settings["show_fix"],
        "show_raw_gaze": effective_show_raw_gaze,
        "heatmap_metric": None if metric == "counts" else metric,
        "saccade_style": SACCADE_DASH_OPTIONS.get(
            viz_settings.get("saccade_style", "Solid"), "solid"
        ),
        "marker_duration_range": tuple(
            viz_settings.get("marker_duration_range", DEFAULT_MARKER_DURATION_RANGE)
        ),
        "illustration_text": str(viz_settings.get("illustration_text", "")),
        "reverse_x_axis": bool(viz_settings.get("reverse_x_axis", False)),
        "reverse_y_axis": bool(viz_settings.get("reverse_y_axis", False)),
        # The app opens on the full monitor; the builders crop to the data.
        "fit_to_monitor": viz_settings.get("fit_to_monitor", True),
        # Optional design choices: unset, each is the builder's own default.
        **{
            key: viz_settings[key]
            for key in DESIGN_CHOICE_FIELDS
            if key in viz_settings
        },
    }


def replay_settings(viz_settings: Mapping[str, Any]) -> dict[str, Any]:
    """The rail's *Playback settings* as `FigureSettings` names them: what one
    reading's replay takes beside the figure's own options
    (`figure_defaults.REPLAY_ONLY_PARAMS`)."""
    read = viz_settings.get
    return {
        "gaze_history": read("gaze_history", "current"),
        "gaze_trail_ms": read("gaze_trail_ms", 250),
        "gaze_hold": read("gaze_hold", False),
        "gaze_fade": read("gaze_fade", False),
        "highlight_current_word": bool(read("highlight_current_word")),
        "grow_fixations": bool(read("anim_grow_fixations")),
        "fade_fixations": bool(read("anim_fade_fixations")),
        "grow_start": float(read("anim_grow_start", DEFAULT_GROW_START)),
        "fade_opacity": float(read("anim_fade_opacity", DEFAULT_FADE_OPACITY)),
        "trail_fixations": bool(read("trail_fixations")),
        "trail_length": int(read("trail_length", DEFAULT_TRAIL_LENGTH)),
        "gaze_spotlight": bool(read("gaze_spotlight")),
        "spotlight_size": float(read("spotlight_size", DEFAULT_SPOTLIGHT_SIZE)),
        "spotlight_shade": float(read("spotlight_shade", DEFAULT_SPOTLIGHT_SHADE)),
        "estimate_onsets": bool(read("estimate_onsets")),
        "fixation_gap_ms": int(read("fixation_gap_ms", DEFAULT_FIXATION_GAP_MS)),
        "anim_grid_step_ms": read("anim_grid_step_ms"),
        "anim_max_frames": read("anim_max_frames"),
    }


def snippet_settings_at_api_defaults(settings: dict[str, Any]) -> dict[str, Any]:
    """Settings the rail materializes in full, normalized to the API's default.

    ``api.figure_options`` reports ``None`` for ``fixation_flags`` and
    ``saccade_type_colors``, while ``controls._collect_viz_settings`` always
    builds the full dict — four categories at *Off*, the stock class palette. The
    snippet diffs against the API's defaults, so without this an **untouched**
    figure would look changed in both, and the snippet would write two dicts
    nobody had asked for.

    Normalized here, at the snippet's own seam, rather than in
    ``_collect_viz_settings``: the builders read ``fixation_flags or {}`` and
    fall back to ``SACCADE_CLASS_COLORS``, so the two spellings draw the same
    figure — but only the snippet has a reason to prefer one.
    """
    out = dict(settings)
    flags = out.get("fixation_flags")
    if isinstance(flags, dict) and all(
        str((spec or {}).get("mode", "Off")) == "Off" for spec in flags.values()
    ):
        out["fixation_flags"] = None
    colors = out.get("saccade_type_colors")
    if isinstance(colors, dict) and all(
        str(colors.get(name, default)).lower() == str(default).lower()
        for name, default in SACCADE_CLASS_COLORS.items()
    ):
        out["saccade_type_colors"] = None
    return out


def fixation_flags(ss: Mapping[Any, Any], prefix: str = "global") -> dict[str, Any]:
    """Build the ``fixation_flags`` dict the figure builder consumes from the
    ``global_fixclass_*`` session keys. One entry per category; only ``short``
    and ``long`` have a threshold, and only ``tagged`` has tags.

    ``prefix="cmp1"`` is scanpath B's set — its own modes and thresholds,
    A's markers, colours and tags (see ``_render_fixation_cleaning``) — and
    ``"cmp2"`` / ``"cmp3"`` C's and D's."""
    flags: dict[str, Any] = {}
    for category, (symbol, color) in FIXATION_FLAG_LOOKS.items():
        flags[category] = {
            "mode": ss.get(f"{prefix}_fixclass_{category}_mode", "Off"),
            "symbol": ss.get(f"global_fixclass_{category}_symbol") or symbol,
            "color": ss.get(f"global_fixclass_{category}_color") or color,
        }
    for category, threshold in (("short", 80), ("long", 800)):
        flags[category]["threshold_ms"] = float(
            ss.get(f"{prefix}_fixclass_{category}_threshold_ms") or threshold
        )
    flags["tagged"]["tags"] = list(ss.get(FIXATION_FLAG_TAGS) or [])
    return flags


def ordered_saccade_types(ss: Mapping[Any, Any], key: str) -> list[str]:
    """A saccade-class multiselect's value in ``SACCADE_CLASS_ORDER`` —
    a cleared one reads as every class, i.e. no filter."""
    chosen = set(ss.get(key) or SACCADE_CLASS_ORDER)
    return [cls_name for cls_name in SACCADE_CLASS_ORDER if cls_name in chosen]


def heatmap_sigma_px(ss: Mapping[Any, Any]) -> float | None:
    """The Smoothed heatmap's blur σ in px; ``None`` on *Auto*."""
    if ss.get("global_heatmap_sigma_auto", True):
        return None
    return float(ss.get("global_heatmap_sigma_px", DEFAULT_HEATMAP_SIGMA_PX))


def axis_limits(ss: Mapping[str, Any]) -> dict[str, tuple[float, float] | None]:
    """The screen view's ``x_range`` / ``y_range``: each axis's stored limits,
    or ``None`` while it is Auto. A pair with no width is no limit. Kept on
    chart axes, as the crop is: the builders draw a chart from its own
    values, and the limits come back with the screen axes."""
    limits: dict[str, tuple[float, float] | None] = {}
    for name in ("x_range", "y_range"):
        pair = explicit_pair(ss.get(f"global_{name}"))
        limits[name] = pair if pair is not None and pair[0] < pair[1] else None
    return limits


def chart_axis_text(ss: Mapping[str, Any]) -> dict[str, Any]:
    """A chart axis's title, ticks and limits from the rail's keys.

    A title is ``""`` while its switch is off, else the text typed, or
    ``None`` (the field's name) while the box is blank or only spaces. A blank step is
    Plotly's own, and a range with no width is no range."""
    text: dict[str, Any] = {}
    for axis in ("x", "y"):
        typed = str(ss.get(f"global_{axis}_axis_title") or "").strip()
        shown = bool(ss.get(f"global_show_{axis}_axis_title", True))
        step = ss.get(f"global_{axis}_tick_step")
        pair = explicit_pair(ss.get(f"global_chart_{axis}_range"))
        text |= {
            f"{axis}_axis_title": (typed or None) if shown else "",
            f"{axis}_tick_step": float(step)
            if isinstance(step, (int, float))
            and not isinstance(step, bool)
            and step > 0
            else None,
            f"{axis}_tick_suffix": str(ss.get(f"global_{axis}_tick_suffix") or ""),
            f"chart_{axis}_range": pair
            if pair is not None and pair[0] < pair[1]
            else None,
        }
    position = ss.get("global_y_axis_title_position")
    text["y_axis_title_position"] = (
        position if position in Y_TITLE_POSITIONS else "side"
    )
    return text


def explicit_pair(val: object) -> tuple[Any, ...] | None:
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


def resolved_background_color(state: Mapping[Any, Any]) -> str:
    """The figure's background colour from ``global_bg_choice`` /
    ``global_bg_custom``: a preset's colour, or the custom one."""
    choice = state.get("global_bg_choice", BG_CHOICES[0])
    if choice == BG_CUSTOM_CHOICE:
        return str(state.get("global_bg_custom") or DEFAULT_BACKGROUND_COLOR)
    return BACKGROUND_PRESETS.get(choice, BACKGROUND_PRESETS[BG_CHOICES[0]])


def _collect_legend_layout(ss: Mapping[Any, Any]) -> dict[str, Any] | None:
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


def title_settings(ss: Mapping[Any, Any], palette: str | None) -> dict[str, Any]:
    """What the title / caption fields read of the settings: the layer
    switches and colour choices `{settings}` names, and the fixation window
    `{n_fixations}` counts within — straight from session state, gated as
    `_collect_viz_settings` gates them, without its pass over the whole pool."""
    from .compared_readings import window_pair

    return {
        "show_word_boxes": bool(ss.get("global_show_word_boxes")),
        "show_raw_gaze": bool(ss.get("global_show_raw_gaze")),
        "x_field": ss.get("global_x_field", "x"),
        "y_field": ss.get("global_y_field", "y"),
        "show_labels": bool(ss.get("global_show_stimulus", True))
        and bool(ss.get("global_show_text")),
        "show_fix": bool(ss.get("global_show_fixations")),
        "show_saccades": bool(ss.get("global_show_saccades")),
        "show_heatmap": bool(ss.get("global_show_heatmap")),
        "color_by": ss.get("global_color_by"),
        "palette": palette or CUSTOM_PALETTE,
        "fixation_index_range": window_pair(ss.get("single_fix_range")),
    }


def resolve_settings(
    ss: Mapping[Any, Any],
    trial_fixations: pd.DataFrame,
    *,
    highlight_options: list[str],
    palette: str | None,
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
    summary = title_settings(ss, palette)
    show_stimulus = bool(ss.get("global_show_stimulus", True))
    color_by = summary["color_by"]
    # Fixation colour range only applies when fixations are shown AND coloured by
    # a numeric column with a valid spread — mirror the widget's gate. A range
    # the user never set is ABSENT, not seeded, so `None` reaches the
    # builders and each trial is scaled to its own values — the API's own rule.
    fixation_color_range = None
    if (
        summary["show_fix"]
        and color_by in trial_fixations.columns
        and pd.api.types.is_numeric_dtype(trial_fixations[color_by])
    ):
        cmin, cmax = trial_fixations[color_by].min(), trial_fixations[color_by].max()
        if pd.notna(cmin) and pd.notna(cmax):
            # Passed through as stored, not clamped to this pool's span: a
            # pinned scale must not move when a filter narrows the pool.
            fixation_color_range = explicit_pair(ss.get("global_fixation_color_range"))

    # The range is in the active metric's units. Changing metrics clears it.
    heatmap_color_range = None
    if summary["show_heatmap"] and ss.get("global_heatmap_metric") in (
        "duration_ms",
        "counts",
    ):
        heatmap_color_range = explicit_pair(ss.get("global_heatmap_color_range"))

    highlight_style = ss.get("global_highlight_style", "None")
    span_drawable = (
        summary["show_labels"] and highlight_style in ("Mark text", "Underline")
    ) or (show_stimulus and highlight_style == "Mark border")
    highlight_column = None
    if span_drawable and highlight_options:
        candidate = ss.get("global_highlight_column")
        highlight_column = candidate if candidate in highlight_options else None

    # Background colour comes from 📄 Stimulus → Text's Color row (read here so
    # it flows into the figure via viz_settings).
    background_color = resolved_background_color(ss)

    return dict(
        **summary,
        word_box_color=ss.get("global_word_box_color") or WORD_BOX_COLOR,
        word_box_line_opacity=float(
            ss.get("global_word_box_line_opacity", WORD_BOX_LINE_OPACITY)
        ),
        word_box_fill_color=ss.get("global_word_box_fill_color") or WORD_BOX_FILL_COLOR,
        word_box_fill_opacity=float(
            ss.get("global_word_box_fill_opacity", WORD_BOX_FILL_OPACITY)
        ),
        show_fixation_index=bool(ss.get("global_show_fixation_index")),
        # Arrows are a saccade sub-layer: never report them on when saccades off.
        show_saccade_arrows=bool(ss.get("global_show_saccade_arrows"))
        and summary["show_saccades"],
        # `or default` (not get-default) so a segmented_control deselect → None
        # falls back instead of propagating None into the figure builders.
        heatmap_style=ss.get("global_heatmap_style") or "Word boxes",
        heatmap_norm=ss.get("global_heatmap_norm") or "Linear",
        heatmap_sigma_px=heatmap_sigma_px(ss),
        # Raw gaze's own style.
        raw_gaze_color_mode=ss.get("global_raw_gaze_color_mode") or "By time",
        raw_gaze_color=ss.get("global_raw_gaze_color") or "#888888",
        raw_gaze_marker_size=float(ss.get("global_raw_gaze_marker_size", 4.0)),
        raw_gaze_opacity=float(ss.get("global_raw_gaze_opacity", 0.6)),
        show_raw_gaze_legend=bool(ss.get("global_show_raw_gaze_legend", False)),
        show_stimulus_image=show_stimulus
        and bool(ss.get("global_show_stimulus_image")),
        # Image-stimulus opacity (applies to dataset + uploaded images) and
        # the uploaded image's data URI (session-only; set by render_plot_controls).
        stimulus_image_opacity=float(ss.get("global_stimulus_image_opacity", 1.0)),
        stimulus_image_upload_uri=ss.get("_stimulus_image_upload_uri"),
        # Manual image alignment (origin nudge + size scale).
        stimulus_image_offset_x=float(ss.get("global_stimulus_image_offset_x", 0.0)),
        stimulus_image_offset_y=float(ss.get("global_stimulus_image_offset_y", 0.0)),
        stimulus_image_scale=float(ss.get("global_stimulus_image_scale", 1.0)),
        heatmap_metric=ss.get("global_heatmap_metric") or "duration_ms",
        reverse_x_axis=bool(ss.get("global_reverse_x_axis", False)),
        reverse_y_axis=bool(ss.get("global_reverse_y_axis", False)),
        marker_size_range=tuple(ss.get("global_marker_size_range", (8, 24))),
        marker_size_scale=(
            ss.get("global_marker_size_scale") or DEFAULT_MARKER_SIZE_SCALE
        ),
        marker_duration_range=tuple(
            ss.get("global_marker_duration_range") or DEFAULT_MARKER_DURATION_RANGE
        ),
        show_duration_size_legend=bool(
            ss.get("global_show_duration_size_legend", DEFAULT_DURATION_SIZE_LEGEND)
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
            for bar in COLOR_BARS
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
        heatmap_color_range=heatmap_color_range,
        **axis_limits(ss),
        **chart_axis_text(ss),
        fixation_colorscale=ss.get("global_fixation_colorscale")
        or DEFAULT_FIXATION_COLORSCALE,
        heatmap_colorscale=ss.get("global_heatmap_colorscale")
        or DEFAULT_HEATMAP_COLORSCALE,
        highlight_style=highlight_style,
        highlight_column=highlight_column,
        highlight_tags=list(ss.get(HIGHLIGHT_TAGS) or []) or None,
        saccade_color=ss.get("global_saccade_color", SACCADE_COLOR),
        saccade_style=ss.get("global_saccade_style") or "Solid",
        saccade_width=float(ss.get("global_saccade_width") or DEFAULT_SACCADE_WIDTH),
        saccade_opacity=float(ss.get("global_saccade_opacity", 1.0)),
        # Colour-by-reading-type mode + the per-class palette + optional
        # colour-key legend.
        saccade_color_mode=ss.get("global_saccade_color_mode") or "One color",
        show_saccade_type_legend=bool(ss.get("global_show_saccade_type_legend", True)),
        show_color_legend=bool(ss.get("global_show_color_legend", True)),
        show_highlight_legend=bool(ss.get("global_show_highlight_legend", True)),
        saccade_type_colors={
            cls_name: ss.get(
                f"global_saccade_color_{cls_name}", SACCADE_CLASS_COLORS[cls_name]
            )
            for cls_name in SACCADE_CLASS_EDITABLE
        },
        saccade_types=ordered_saccade_types(ss, "global_saccade_types"),
        # Linear-reading mode (arced saccades + snap to line).
        saccade_render_mode=ss.get("global_saccade_render_mode") or "Straight",
        saccade_source=ss.get("global_saccade_source") or "Derived",
        saccade_arrow_position=ss.get("global_saccade_arrow_position") or "Middle",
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
        highlight_current_word=bool(ss.get("global_highlight_current_word", False)),
        anim_grow_fixations=bool(ss.get("global_grow_fixations")),
        anim_fade_fixations=bool(ss.get("global_fade_fixations")),
        anim_grow_start=float(ss.get("global_grow_start", DEFAULT_GROW_START)),
        anim_fade_opacity=float(ss.get("global_fade_opacity", DEFAULT_FADE_OPACITY)),
        trail_fixations=bool(ss.get("global_trail_fixations")),
        trail_length=int(ss.get("global_trail_length", DEFAULT_TRAIL_LENGTH)),
        gaze_spotlight=bool(ss.get("global_gaze_spotlight")),
        spotlight_size=float(ss.get("global_spotlight_size", DEFAULT_SPOTLIGHT_SIZE)),
        spotlight_shade=float(
            ss.get("global_spotlight_shade", DEFAULT_SPOTLIGHT_SHADE)
        ),
        estimate_onsets=bool(ss.get("global_estimate_onsets")),
        fixation_gap_ms=int(ss.get("global_fixation_gap_ms", DEFAULT_FIXATION_GAP_MS)),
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
        highlight_text_color=ss.get("global_highlight_text_color"),
        text_color=ss.get("global_text_color", WORD_LABEL_COLOR),
        font_color=ss.get("global_font_color") or DEFAULT_FONT_COLOR,
        redact_text=bool(ss.get("global_redact_text")),
        color_by_line=color_by == "line",
        # Fixation classification + compare-overlay legend.
        fixation_flags=fixation_flags(ss),
        show_compare_legend=bool(ss.get("global_show_legend")),
        highlight_border_color=ss.get("global_highlight_border_color", "#000000"),
        **{
            name: ss.get(f"global_{name}") or field_default(name)
            for name in SELECTION_STYLES
        },
        **{
            key: value
            for bar in COLOR_BARS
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
