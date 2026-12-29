"""The portable figure settings in a saved view and their released spellings."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

from ..shared.documents import Document, DocumentFormat, decode, version_of
from ..shared.link_names import (
    RENAMED_OPTIONS,
    RENAMED_STYLE_KEYS,
    renamed,
    state_key,
    with_current_columns,
)
from ..shared.session_keys import (
    DESIGN_COLOR_PARAMS,
    DESIGN_FLOAT_PARAMS,
    DESIGN_INT_PARAMS,
    DESIGN_TOGGLE_PARAMS,
    PLOT_CONFIG_SCHEMA_VERSION,
)
from .compared_readings import join_compared
from .figure_fields import COLORBAR_DEFAULTS
from .figure_mode import Mode
from .view_request import LINK_ALIASES

_MODE_NAMES = frozenset(mode.value for mode in Mode)


def _fields(names: str, **aliases: str) -> dict[str, str]:
    return {**{name: name for name in names.split()}, **aliases}


# The section and key on the left are the schema 1–10 setting; one that a file
# holds under a former name (`RENAMED_OPTIONS`) is renamed first. Each current
# name identifies just one value, including the fixed values kept behind Auto.
_SECTIONS = {
    "axes": _fields(
        "x_field y_field coordinate_grid_auto coordinate_grid_spacing crop_margin_auto "
        "x_range y_range x_axis_title show_x_axis_title x_tick_step x_tick_suffix "
        "chart_x_range y_axis_title show_y_axis_title y_axis_title_position "
        "y_tick_step y_tick_suffix chart_y_range",
        reverse_x="reverse_x_axis",
        reverse_y="reverse_y_axis",
        coordinate_grid="show_coordinate_grid",
        crop_margin_px="crop_margin",
    ),
    "layers": _fields(
        "autoplay grow_fixations fade_fixations",
        words="show_word_boxes",
        word_labels="show_text",
        stimulus="show_stimulus",
        fixations="show_fixations",
        order_labels="show_fixation_index",
        saccades="show_saccades",
        saccade_arrows="show_saccade_arrows",
        heatmap="show_heatmap",
        raw_gaze="show_raw_gaze",
        stimulus_image="show_stimulus_image",
        full_monitor="fit_to_monitor",
    ),
    "illustration": _fields(
        "",
        label_mode="illustration_label",
        text="illustration_text",
        reasons="illustration_reasons",
    ),
    "animation": _fields(
        "playback_speed gaze_history gaze_trail_ms gaze_hold gaze_fade highlight_current_word "
        "trail_fixations trail_length gaze_spotlight spotlight_size spotlight_shade "
        "estimate_onsets fixation_gap_ms",
        grid_step_ms="anim_grid_step_ms",
        max_frames="anim_max_frames",
    ),
    "coloring": {
        **_fields(
            "color_by color_by_line heatmap_metric heatmap_style heatmap_sigma_auto heatmap_sigma_px "
            "heatmap_norm heatmap_color_range fixation_colorscale heatmap_colorscale saccade_color "
            "saccade_style saccade_width saccade_opacity saccade_color_mode show_saccade_type_legend "
            "show_color_legend show_highlight_legend saccade_type_colors saccade_types "
            "saccade_render_mode saccade_source saccade_arrow_position fixation_snap_to_line fixation_snap_position drift_correction "
            "drift_connectors hollow_fixations fixation_opacity fixation_color fixation_symbol "
            "palette stimulus_image_offset_x stimulus_image_offset_y stimulus_image_scale "
            "stimulus_image_opacity",
            fixation_range="fixation_color_range",
        ),
        **{name: name for name in COLORBAR_DEFAULTS},
    },
    "sizing": _fields(
        "marker_size_range marker_size_scale marker_duration_range show_duration_size_legend "
        "fixation_index_font_size fixation_index_font_color fixation_index_position base_font_size"
    ),
    "text": _fields(
        "scale_text_to_boxes line_spacing font_family text_color font_color redact_text "
        "word_hover_fields fixation_hover_fields word_hover_measure"
    ),
    "labels": _fields("show_title show_caption title_pattern caption_pattern"),
    "highlighting": _fields(
        "highlight_style highlight_column highlight_tags fixation_flags highlight_text_color "
        "background_color highlight_border_color selected_fixation_symbol "
        "selected_fixation_color selected_word_style selected_word_color"
    ),
    "design": {
        name: LINK_ALIASES.get(name, name)
        for group in (
            DESIGN_COLOR_PARAMS,
            DESIGN_FLOAT_PARAMS,
            DESIGN_INT_PARAMS,
            DESIGN_TOGGLE_PARAMS,
        )
        for name in group
    },
    "word_boxes": _fields(
        "",
        color="word_box_color",
        fill_color="word_box_fill_color",
        line_opacity="word_box_line_opacity",
        fill_opacity="word_box_fill_opacity",
    ),
    "raw_gaze": _fields(
        "",
        color_mode="raw_gaze_color_mode",
        color="raw_gaze_color",
        marker_size="raw_gaze_marker_size",
        opacity="raw_gaze_opacity",
        legend="show_raw_gaze_legend",
    ),
    "compare_view": _fields(
        "", layout="layout", stimulus="compare_stimulus", legend="show_legend"
    ),
}

#: Each released section of a settings file: its keys → the option each holds.
SECTIONS: Mapping[str, Mapping[str, str]] = MappingProxyType(_SECTIONS)

PORTABLE_FIELDS = frozenset(
    name for names in _SECTIONS.values() for name in names.values()
)


# Released layer names restore through the same field-to-editor mapping as links.
LAYER_STATE_KEYS = {old: state_key(name) for old, name in _SECTIONS["layers"].items()}


# These design controls retain the number in the editor even when the figure
# uses an automatic length. Both values can occur in a released file.
_RETAINED_DESIGN = _SECTIONS["design"].keys() & _SECTIONS["coloring"].keys()


def _pack_section(
    document: Document,
    section: str,
    names: dict[str, str],
    options: Document,
    retained: Document,
) -> None:
    values = document.get(section)
    if not isinstance(values, dict) or not values:
        return
    values = renamed(values, RENAMED_OPTIONS)
    remainder = values.copy()
    for old, name in names.items():
        if old in values:
            target = (
                retained if section == "design" and old in _RETAINED_DESIGN else options
            )
            target[name] = remainder.pop(old)
    if remainder:
        document[section] = remainder
    else:
        del document[section]


def pack_settings(config: Document) -> Document:
    """Move the released section keys into the view request's flat settings."""
    document = config.copy()
    # These names first carried settings in schema 11. An older file cannot
    # opt into the new format by happening to contain one of them.
    for key in ("settings", "editor_values", "mode_details", "replay_only_fixations"):
        document.pop(key, None)
    if isinstance(document.get("mode"), str):
        document.pop("mode")
    options: Document = {}
    retained: Document = {}
    for section, names in _SECTIONS.items():
        _pack_section(document, section, names, options, retained)
    if "legends" in document:
        options["legend_layout"] = document.pop("legends")
    # The old editor applied its design fields last. Store that active
    # value in the request even when a hand-written file disagreed with it.
    options.update(
        {
            name: value
            for name, value in retained.items()
            if not options.get(f"{name}_auto")
        }
    )
    if options:
        document["settings"] = options
    if retained:
        document["editor_values"] = retained
    mode = config.get("mode")
    if isinstance(mode, dict) and all(
        isinstance(mode.get(key), bool) for key in ("animate", "compare")
    ):
        document["mode"] = Mode.from_flags(
            animate=mode["animate"], compare=mode["compare"]
        ).value
        other = {
            k: v
            for k, v in mode.items()
            if k not in {"animate", "compare", "_replay_only_fixations"}
        }
        if other:
            document["mode_details"] = other
        if mode.get("_replay_only_fixations") is True:
            document["replay_only_fixations"] = True
    return document


def editor_sections(document: Document, *, released: bool = False) -> Document:
    """Read the settings through the same field validators as a released file."""
    config = document.copy()
    options = config.pop("settings", {})
    retained = config.pop("editor_values", {})
    if isinstance(options, Mapping):
        if not released:
            # Manual lengths and thicknesses draw the figure. A retained length
            # supplies the control's number only while the figure uses Auto.
            retained = {
                **(retained if isinstance(retained, Mapping) else {}),
                **{
                    name: options[name]
                    for name in _RETAINED_DESIGN
                    if options.get(name) is not None and not options.get(f"{name}_auto")
                },
            }
        for section, names in _SECTIONS.items():
            values = {}
            for old, name in names.items():
                source = (
                    retained
                    if section == "design" and old in _RETAINED_DESIGN
                    else options
                )
                if isinstance(source, Mapping) and name in source:
                    values[old] = source[name]
            if values:
                existing = config.get(section)
                config[section] = {
                    **(existing if isinstance(existing, dict) else {}),
                    **values,
                }
        if "legend_layout" in options:
            config["legends"] = options["legend_layout"]
    mode = config.get("mode")
    if isinstance(mode, str) and mode in _MODE_NAMES:
        requested = Mode(mode)
        details = config.pop("mode_details", None)
        flags = {
            **(details if isinstance(details, dict) else {}),
            "animate": requested.animates,
            "compare": requested.compares,
        }
        if config.pop("replay_only_fixations", False) is True:
            flags["_replay_only_fixations"] = True
        config["mode"] = flags
    return config


#: The sections that make a saved config a *plot* config, as opposed to a file
#: that carries only annotations (or only a design library).
PLOT_SECTIONS = (
    "layers",
    "coloring",
    "sizing",
    "canvas_px",
    "axes",
    "text",
    "highlighting",
)


def has_plot_section(config: Document) -> bool:
    return any(isinstance(config.get(name), dict) for name in PLOT_SECTIONS)


#: Set on a restored config's in-memory ``mode`` (`editor_sections`) when the
#: file's replay drew its fixations for the replay only; never saved.
REPLAY_ONLY_FIXATIONS = "_replay_only_fixations"


def rename_options(config: Document) -> Document:
    """Upgrade a schema 12 settings file: its options, comparison styles and
    word columns under their current names."""
    document = config.copy()
    for part in ("settings", "editor_values"):
        values = document.get(part)
        if isinstance(values, dict):
            document[part] = with_current_columns(renamed(values, RENAMED_OPTIONS))
    styles = document.get("compare")
    if isinstance(styles, list):
        document["compare"] = [
            renamed(style, RENAMED_STYLE_KEYS) if isinstance(style, dict) else style
            for style in styles
        ]
    return document


# version N -> callable that upgrades an N config to N+1, keyed by the
# *source* version; `SETTINGS_FILE` runs them in order.
MIGRATIONS = {10: pack_settings, 11: join_compared, 12: rename_options}

#: Schema 10 is the oldest read: a file without a ``schema`` (a hand-written
#: one) is read as schema 10, and a file with an older one is refused. A file
#: from a newer version restores best-effort: the reader ignores the keys it
#: does not know.
SETTINGS_FILE = DocumentFormat(
    name="settings file",
    version=PLOT_CONFIG_SCHEMA_VERSION,
    not_this="That file isn't a settings file.",
    migrations=tuple(
        MIGRATIONS[n] for n in range(min(MIGRATIONS), PLOT_CONFIG_SCHEMA_VERSION)
    ),
    missing=min(MIGRATIONS),
    newer_note=(
        "This settings file was saved by a newer version of Scanpath Studio. "
        "Settings this version doesn't recognize were ignored."
    ),
    older_note="Save it again from v0.48 or later, or set the options by hand.",
)


def uses_released_sections(payload: Document) -> bool:
    """Files through version 10 stored figure options in sections."""
    return (version_of(SETTINGS_FILE, payload) or 1) <= 10


def read_document(payload: object, notes: list[str] | None = None) -> Document:
    """Read the portable request, migrating released files before use."""
    return decode(SETTINGS_FILE, payload, notes)


DEMO_UNNAMED_SCREEN = "Paragraph"


def _demo_fixations_before_paragraph(selection: dict[str, Any]) -> int:
    """How many fixations the demo reading ``selection`` names has on the
    screens before its paragraph — the shift from a window counted on the
    paragraph alone to one counted over the whole trial."""
    from ..dataio.data import load_sample_data

    _words, fixations = load_sample_data()
    needed = {"participant_id", "unique_trial_id", "part", "screen_index"}
    if fixations.empty or not needed <= set(fixations.columns):
        return 0
    reading = fixations["unique_trial_id"].astype(str).eq(str(selection["trial_id"]))
    if selection.get("participant_id") not in (None, ""):
        reading &= (
            fixations["participant_id"].astype(str).eq(str(selection["participant_id"]))
        )
    screens = fixations.loc[reading, ["part", "screen_index"]]
    paragraph = screens.loc[screens["part"].eq(DEMO_UNNAMED_SCREEN), "screen_index"]
    if paragraph.empty:
        return 0
    return int(screens["screen_index"].lt(paragraph.iloc[0]).sum())


def with_demo_screen(
    selection: dict[str, Any], *, demo: bool
) -> tuple[dict[str, Any], int]:
    """``selection``, opening the paragraph when it is a bundled-demo selection
    that names no screen, and the shift its fixation window takes there.

    Such a selection counts its window on the paragraph alone, and a
    multi-screen trial counts every screen's fixations in one sequence, so the
    window moves by the fixations on the screens before the paragraph. ``demo``
    says whether the selection is in the bundled demo. Any other selection is returned unchanged with no shift."""
    if (
        not demo
        or selection.get("screen_id") not in (None, "")
        or selection.get("trial_id") in (None, "")
    ):
        return selection, 0
    shift = _demo_fixations_before_paragraph(selection)
    moved = {**selection, "screen_id": DEMO_UNNAMED_SCREEN}
    window = selection.get("fixation_window")
    if (
        isinstance(window, list)
        and len(window) == 2
        and all(type(bound) is int for bound in window)
    ):
        moved["fixation_window"] = [window[0] + shift, window[1] + shift]
    return moved, shift
