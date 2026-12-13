"""The settings-file serializer shared by Share and export bundles."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from .analysis_recipe import jsonable
from .constants import drift_correction_enabled
from .documents import envelope
from .figure_fields import COLORBAR_DEFAULTS
from .figure_mode import Mode
from .figure_style import (
    DEFAULT_CROP_MARGIN_PX,
    DEFAULT_HEATMAP_SIGMA_PX,
    DEFAULT_ORDER_FONT_SIZE,
    DEFAULT_PALETTE,
    SACCADE_CLASS_ORDER,
    SACCADE_DASH_OPTIONS,
)
from .link_names import LINK_ALIASES
from .plots import FigureSettings, normalize_legend_layout
from .preprocessing import DEFAULT_PREPROCESSING
from .session_keys import (
    AUTO_REPLAY_FIXATIONS,
    COMPARE_EXTRA_FIX_RANGES,
    COMPARE_EXTRA_SLOTS,
    DESIGN_COLOR_PARAMS,
    DESIGN_FLOAT_PARAMS,
    DESIGN_INT_PARAMS,
    DESIGN_TOGGLE_PARAMS,
    SINGLE_COMPARE_FIX_RANGE,
    SINGLE_COMPARE_LAYOUT,
    SINGLE_COMPARE_STIMULUS,
    SINGLE_FIX_RANGE,
)
from .settings_document import PORTABLE_FIELDS, SETTINGS_FILE
from .view_request import ViewRequest


def _saved_window(
    state: Mapping[str, Any], key: str, full_key: str
) -> list[int] | None:
    """Only save a deliberate window. Untouched slider bounds describe the data."""
    bounds = state.get(key)
    if (
        not state.get(f"{key}_user_set")
        or not isinstance(bounds, (list, tuple))
        or len(bounds) != 2
    ):
        return None
    full = (state.get("_share_selection") or {}).get(full_key)
    sticky = key == SINGLE_FIX_RANGE and state.get("single_fix_range_all_trials")
    return (
        list(map(int, bounds))
        if sticky or full is None or tuple(bounds) != tuple(full)
        else None
    )


def _saved_extras(state: Mapping[str, Any]) -> list[dict[str, Any]]:
    """C and D as the selection names them, each with its own window when one
    was chosen (`_saved_window`'s rule, against that reading's full range)."""
    extras = (state.get("_share_selection") or {}).get("compare_extras") or ()
    saved = []
    for position, extra in enumerate(extras[: len(COMPARE_EXTRA_SLOTS)]):
        entry = dict(extra)
        slot = entry.pop("slot", None)
        if slot not in COMPARE_EXTRA_SLOTS:
            slot = COMPARE_EXTRA_SLOTS[position]
        key = COMPARE_EXTRA_FIX_RANGES[slot]
        bounds = state.get(key)
        full = extra.get("full_fix_range")
        window = (
            list(map(int, bounds))
            if state.get(f"{key}_user_set")
            and isinstance(bounds, (list, tuple))
            and len(bounds) == 2
            and (full is None or tuple(bounds) != tuple(full))
            else None
        )
        saved.append({**entry, "fixation_window": window})
    return saved


# Save only portable options. Local image paths, row-level arrays and other
# context used by the renderer belong to the selected dataset.
_DESIGN_STATE = {
    LINK_ALIASES.get(name, name): key
    for group in (
        DESIGN_TOGGLE_PARAMS,
        DESIGN_COLOR_PARAMS,
        DESIGN_INT_PARAMS,
        DESIGN_FLOAT_PARAMS,
    )
    for name, key in group.items()
    if name not in COLORBAR_DEFAULTS
}
_FIGURE_DEFAULTS = FigureSettings.defaults(
    sorted(PORTABLE_FIELDS - _DESIGN_STATE.keys())
)


# Editor-only fields without a FigureSettings default.
_EDITOR_DEFAULTS = {
    "palette": DEFAULT_PALETTE,
    "title_pattern": "",
    "caption_pattern": "",
    "stimulus_image_offset_x": 0.0,
    "stimulus_image_offset_y": 0.0,
    "stimulus_image_scale": 1.0,
}


_BUNDLE_DESIGN_DEFAULTS = {
    key: value
    for key, value in FigureSettings.defaults(_DESIGN_STATE).items()
    if value is not None
}
_COLORBAR_STATE = {
    k: v
    for group in (DESIGN_FLOAT_PARAMS, DESIGN_INT_PARAMS)
    for k, v in group.items()
    if k in COLORBAR_DEFAULTS
}


def _editor_choices(viz: Mapping[str, Any], state: Mapping[str, Any]) -> dict[str, Any]:
    """Retain the actual switches and manual numbers behind automatic or hidden layers."""
    return {
        "show_raw_gaze": bool(viz.get("show_raw_gaze", False)),
        "show_stimulus_image": bool(viz.get("show_stimulus_image", False)),
        "show_stimulus": bool(state.get("global_show_stimulus", True)),
        "show_title": bool(state.get("global_show_title", False)),
        "show_caption": bool(state.get("global_show_caption", False)),
        "reverse_x_axis": bool(state.get("global_reverse_x_axis", False)),
        "reverse_y_axis": bool(state.get("global_reverse_y_axis", False)),
        "coordinate_grid_auto": bool(viz.get("coordinate_grid_auto", True)),
        "coordinate_grid_spacing": float(
            state.get("global_coordinate_grid_spacing", 100.0)
        ),
        "crop_margin_auto": bool(state.get("global_crop_margin_auto", True)),
        "crop_margin": float(state.get("global_crop_margin", DEFAULT_CROP_MARGIN_PX)),
        "heatmap_sigma_auto": bool(state.get("global_heatmap_sigma_auto", True)),
        "heatmap_sigma_px": float(
            state.get("global_heatmap_sigma_px", DEFAULT_HEATMAP_SIGMA_PX)
        ),
        "heatmap_metric": viz.get("heatmap_metric", "counts"),
        "grow_fixations": bool(viz.get("anim_grow_fixations", False)),
        "fade_fixations": bool(viz.get("anim_fade_fixations", False)),
        "saccade_style": viz.get("saccade_style", "Solid"),
        "background_image_opacity": float(viz.get("stimulus_image_opacity", 1.0)),
        "layout": state.get(SINGLE_COMPARE_LAYOUT, "Overlay"),
        "compare_stimulus": state.get(SINGLE_COMPARE_STIMULUS, "Both"),
        "show_legend": bool(viz.get("show_compare_legend", True)),
        **{
            name: state[key]
            for name, key in _DESIGN_STATE.items()
            if state.get(key) is not None
        },
    }


def _portable_options(view: ViewRequest, choices: Mapping[str, Any]) -> dict[str, Any]:
    """Project the view onto the file schema, then apply its editor choices."""
    values = {
        name: view.settings.get(name, default)
        for name, default in _FIGURE_DEFAULTS.items()
    }
    values.update(
        base_font_size=view.base_font_size,
        font_family=view.font_family,
        autoplay=view.autoplay,
        playback_speed=view.playback_speed,
        illustration_label=view.illustration_label,
        drift_correction=view.drift_correction or "Off",
        drift_connectors=view.drift_connectors,
        legend_layout=normalize_legend_layout(view.settings.get("legend_layout")),
    )
    for name, default in _EDITOR_DEFAULTS.items():
        values[name] = view.settings.get(name, default)
    values.update(choices)
    values["saccade_classes"] = list(
        SACCADE_CLASS_ORDER
        if values["saccade_classes"] is None
        else values["saccade_classes"]
    )
    values["saccade_class_colors"] = dict(values["saccade_class_colors"] or {})
    values["illustration_reasons"] = list(values["illustration_reasons"] or [])
    values["anim_grid_step_ms"] = int(values["anim_grid_step_ms"] or 100)
    values["anim_max_frames"] = int(values["anim_max_frames"] or 360)
    if values["color_by_line"]:
        values["color_by"] = "line"
    values["order_font_size"] = int(
        values["order_font_size"] or DEFAULT_ORDER_FONT_SIZE
    )
    for name in (
        "marker_size_range",
        "marker_duration_range",
        "fixation_color_range",
        "heatmap_range",
        "word_hover_fields",
        "fixation_hover_fields",
    ):
        if values[name] is not None:
            values[name] = list(values[name])
    return values


def build_plot_config(
    view: ViewRequest,
    *,
    viz_settings: Mapping[str, Any],
    gaze_points: int,
    data_source: str | None,
    app_version: str,
    exported_at: str,
    compare_styles: list[Any] | None = None,
    state: Mapping[Any, Any],
    setup_provenance: dict[str, Any] | None = None,
    print_size: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the 🔗 Share → **File** settings JSON (pure — no Streamlit).

    The full figure configuration (layers, colouring, sizing, text and
    highlighting, canvas, screen geometry, axes, comparison styling, trial
    selection) plus provenance (app version, export date, data source).

    The file describes a figure and nothing else. The annotations, the column
    mapping and the metadata tables each have their own file where they are
    edited — 🗂️ Data → Annotations → *Export*, ✏️ Edit dataset → *Download setup
    file*, and the tables you attached."""
    config = _view_document(
        view,
        _editor_choices(viz_settings, state),
        data_source=data_source,
        app_version=app_version,
        gaze_points=gaze_points,
        comparison=(state.get("_share_selection") or {}).get("compare"),
        comparison_extras=_saved_extras(state),
        window=_saved_window(state, SINGLE_FIX_RANGE, "full_fix_range"),
        window_b=_saved_window(
            state, SINGLE_COMPARE_FIX_RANGE, "compare_full_fix_range"
        ),
        all_trials=bool(state.get("single_fix_range_all_trials")),
        compare_styles=compare_styles,
    )
    return jsonable(
        {
            **config,
            "exported_at": exported_at,
            **(
                {"replay_only_fixations": True}
                if view.mode.animates and state.get(AUTO_REPLAY_FIXATIONS)
                else {}
            ),
            "experimental_setup": {
                "monitor_width_mm": float(state.get("global_monitor_width_mm", 597.0)),
                "viewing_distance_mm": float(
                    state.get("global_viewing_distance_mm", 800.0)
                ),
                "display_dpi": float(state.get("global_display_dpi", 96.0)),
                "stimulus_font_pt": float(state.get("global_stimulus_font_pt", 12.0)),
                "use_stimulus_font_pt": bool(
                    state.get("global_use_stimulus_font_pt", False)
                ),
                # How each group came to be known. Additive, so it needs no
                # migration and PLOT_CONFIG_SCHEMA stays put. Absent when the active
                # source never declared a setup — an omitted key reads as
                # "unknown", which is true; writing "assumed" there would invent a
                # claim.
                **(setup_provenance or {}),
            },
            "preprocessing": {
                name: state.get(
                    f"global_preproc_{name.removeprefix('discard_')}", default
                )
                for name, default in DEFAULT_PREPROCESSING.items()
            },
            "export": (print_size or {}),
            "editor_values": {
                name: state[key]
                for name, key in _COLORBAR_STATE.items()
                if state.get(key) is not None
            },
        }
    )


def _view_document(
    view: ViewRequest,
    choices: Mapping[str, Any],
    *,
    data_source: str | None,
    app_version: str,
    comparison: Mapping[str, Any] | None,
    compare_styles: list[Any] | None,
    comparison_extras: Sequence[Mapping[str, Any]] = (),
    gaze_points: int = 0,
    window: list[int] | None = None,
    window_b: list[int] | None = None,
    all_trials: bool = False,
) -> dict[str, Any]:
    """Encode the selected readings and portable figure options for either writer."""
    selection: dict[str, Any] = {
        "participant_id": view.participant,
        "trial_id": view.trial,
        "fixation_window": window,
        "window_all_trials": all_trials,
    }
    if view.screen:
        selection["screen_id"] = view.screen
    if (
        view.mode.compares
        and isinstance(comparison, Mapping)
        and comparison.get("trial_id") not in (None, "")
    ):
        screen = comparison.get("screen_id")
        selection["compare"] = {
            "participant_id": str(comparison["participant_id"]),
            "trial_id": str(comparison["trial_id"]),
            "source": comparison.get("source_name") or comparison.get("source") or None,
            "screen_id": str(screen) if screen not in (None, "") else None,
            "fixation_window": window_b,
            **{
                key: comparison[key]
                for key in ("source_id", "canvas_px")
                if comparison.get(key)
            },
        }
        if comparison_extras:
            selection["compare_extras"] = [
                {
                    "participant_id": str(extra["participant_id"]),
                    "trial_id": str(extra["trial_id"]),
                    "source": extra.get("source") or None,
                    "screen_id": str(extra["screen_id"])
                    if extra.get("screen_id") not in (None, "")
                    else None,
                    # Its own window, only when one was chosen.
                    **(
                        {"fixation_window": extra["fixation_window"]}
                        if extra.get("fixation_window")
                        else {}
                    ),
                }
                for extra in comparison_extras
            ]
    return envelope(
        SETTINGS_FILE,
        {
            "data_source": data_source,
            "selection": selection,
            "mode": view.mode.value,
            **(
                {"canvas_px": {"width": view.canvas[0], "height": view.canvas[1]}}
                if view.canvas
                else {}
            ),
            "compare": compare_styles,
            "raw_gaze": {"available": gaze_points > 0, "points": gaze_points},
            "settings": _portable_options(view, choices),
        },
        app=app_version,
    )


def render_plot_config(
    settings: Mapping[str, Any],
    *,
    participant: str,
    trial: str,
    canvas_width: int,
    canvas_height: int,
    base_font_size: int,
    font_family: str,
    x_field: str,
    y_field: str,
    screen_id: str | None = None,
    setup: dict[str, Any] | None = None,
    comparison: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Serialize an exported figure in Share's format, including a selected B."""
    from .build_info import build_info

    view = ViewRequest(
        mode=Mode.COMPARISON if comparison is not None else Mode.STATIC,
        participant=participant,
        trial=trial,
        screen=screen_id,
        canvas=(canvas_width, canvas_height),
        base_font_size=base_font_size,
        font_family=font_family,
        settings={**settings, "x_field": x_field, "y_field": y_field},
        illustration_label=settings.get("illustration_label", "Auto"),
        drift_correction=settings.get("align_algorithm"),
        drift_connectors=bool(settings.get("align_connectors")),
        autoplay=settings.get("autoplay", True),
        playback_speed=settings.get("playback_speed", 1.0),
    )
    auto = {
        "coordinate_grid_spacing": ("coordinate_grid_auto", 100.0),
        "heatmap_sigma_px": ("heatmap_sigma_auto", DEFAULT_HEATMAP_SIGMA_PX),
        "crop_margin": ("crop_margin_auto", DEFAULT_CROP_MARGIN_PX),
    }
    choices = {
        **_BUNDLE_DESIGN_DEFAULTS,
        **{
            name: settings[name]
            for name in _DESIGN_STATE
            if settings.get(name) is not None
        },
        "show_stimulus": True,
        "show_stimulus_image": bool(
            settings.get("show_stimulus_image") or settings.get("background_image")
        ),
        "show_title": bool(settings.get("title_pattern")),
        "show_caption": bool(settings.get("caption_pattern")),
        "heatmap_metric": settings.get("heatmap_metric") or "counts",
        "heatmap_opacity_auto": settings.get("heatmap_opacity") is None,
        "saccade_style": next(
            (
                label
                for label, dash in SACCADE_DASH_OPTIONS.items()
                if dash == settings.get("saccade_style")
            ),
            "Solid",
        ),
        "background_image_opacity": settings.get(
            "stimulus_image_opacity", settings.get("background_image_opacity", 1.0)
        ),
        "layout": str(
            settings.get("layout") or settings.get("compare_layout") or "overlay"
        )
        .replace("_", " ")
        .replace("-", " ")
        .capitalize(),
        "compare_stimulus": str(settings.get("compare_stimulus", "both")).capitalize(),
        "show_legend": settings.get("show_legend", True),
        **{
            f"{bar}_colorbar_length_auto": settings.get(f"{bar}_colorbar_length")
            is None
            for bar in ("fixation", "heatmap")
        },
    }
    for name, (flag, manual) in auto.items():
        choices[flag] = settings.get(name) is None
        choices[name] = manual if choices[flag] else settings[name]
    config = _view_document(
        view,
        choices,
        data_source=settings.get("data_source_label", settings.get("data_source")),
        app_version=build_info().version,
        comparison=comparison,
        compare_styles=settings.get("compare_styles")
        if comparison is not None
        else None,
    )
    if not drift_correction_enabled():
        config["settings"].pop("drift_correction")
        config["settings"].pop("drift_connectors")
    preprocessing = settings.get("preprocessing") or {}
    return jsonable(
        {
            **config,
            **({"experimental_setup": setup} if setup is not None else {}),
            "preprocessing": {
                name: preprocessing.get(name, default)
                for name, default in DEFAULT_PREPROCESSING.items()
            },
            "export": {},
            "editor_values": {
                name: config["settings"][name]
                for name in _COLORBAR_STATE
                if config["settings"].get(name) is not None
            },
        }
    )
