"""The rail's settings as the figure builders' keywords.

`controls._collect_viz_settings` gathers what the rail holds, under the rail's
own names and spellings; `build_figure_settings` turns that into the
keywords `plots` and `FigureSettings` take, for the Scanpath view, its
exports, the Comparisons grid and the Share settings file.
`snippet_settings_at_api_defaults` normalizes the
result for Share → Code, which diffs it against the API's defaults.
"""

from __future__ import annotations

from typing import Any

from scanpath_studio.figure_fields import (
    BY_NAME,
    COLORBAR_DEFAULTS,
    INDEX_LABEL_OPTIONS,
)
from scanpath_studio.figure_style import (
    DEFAULT_MARKER_DURATION_RANGE,
    SACCADE_CLASS_COLORS,
    SACCADE_DASH_OPTIONS,
)
from scanpath_studio.plots import FigureSettings
from scanpath_studio.session_keys import (
    DESIGN_COLOR_PARAMS,
    DESIGN_FLOAT_PARAMS,
    DESIGN_INT_PARAMS,
    DESIGN_TOGGLE_PARAMS,
)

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


#: Figure fields the rail's settings hold under the field's own name and
#: spelling: each is read as it is, or the builders' default when absent.
VIZ_FIELDS = (
    "show_words",
    "show_order",
    "show_saccades",
    "show_saccade_arrows",
    "show_heatmap",
    "heatmap_style",
    "heatmap_norm",
    "heatmap_sigma_px",
    "crop_margin",
    "show_coordinate_grid",
    "coordinate_grid_spacing",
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
    "duration_size_legend",
    "legend_layout",
    *INDEX_LABEL_OPTIONS,
    *COLORBAR_DEFAULTS,
    "fixation_color_range",
    "heatmap_range",
    "fixation_colorscale",
    "heatmap_colorscale",
    "critical_span_style",
    "highlight_column",
    "saccade_color",
    "saccade_width",
    "saccade_opacity",
    "saccade_color_mode",
    "saccade_class_colors",
    "saccade_type_legend",
    "show_color_legend",
    "show_highlight_legend",
    "saccade_classes",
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
    "span_border_color",
    "background_color",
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
        "show_word_labels": viz_settings["show_labels"],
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


def snippet_settings_at_api_defaults(settings: dict[str, Any]) -> dict[str, Any]:
    """Settings the rail materializes in full, normalized to the API's default.

    ``api.figure_options`` reports ``None`` for ``fixation_flags`` and
    ``saccade_class_colors``, while ``controls._collect_viz_settings`` always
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
    colors = out.get("saccade_class_colors")
    if isinstance(colors, dict) and all(
        str(colors.get(name, default)).lower() == str(default).lower()
        for name, default in SACCADE_CLASS_COLORS.items()
    ):
        out["saccade_class_colors"] = None
    return out
