"""The portable figure settings in a saved view and their released spellings."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .documents import Document, DocumentFormat, decode, version_of
from .figure_fields import COLORBAR_DEFAULTS
from .figure_mode import Mode
from .figure_style import LEGACY_MARKER_SIZE_SCALE
from .link_fields import LINK_FIELDS
from .session_keys import (
    DESIGN_COLOR_PARAMS,
    DESIGN_FLOAT_PARAMS,
    DESIGN_INT_PARAMS,
    DESIGN_TOGGLE_PARAMS,
    PLOT_CONFIG_SCHEMA_VERSION,
)
from .view_request import LINK_ALIASES

_MODE_NAMES = frozenset(mode.value for mode in Mode)


def _fields(names: str, **aliases: str) -> dict[str, str]:
    return {**{name: name for name in names.split()}, **aliases}


# The section and key on the left are the schema 1–10 setting. Each current
# name identifies just one value, including the fixed values kept behind Auto.
_SECTIONS = {
    "axes": _fields(
        "x_field y_field coordinate_grid_auto coordinate_grid_spacing crop_margin_auto",
        reverse_x="reverse_x_axis",
        reverse_y="reverse_y_axis",
        coordinate_grid="show_coordinate_grid",
        crop_margin_px="crop_margin",
    ),
    "layers": _fields(
        "autoplay grow_fixations fade_fixations",
        words="show_words",
        word_labels="show_word_labels",
        stimulus="show_stimulus",
        fixations="show_fixations",
        order_labels="show_order",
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
        "playback_speed gaze_history gaze_trail_ms gaze_hold gaze_fade",
        grid_step_ms="anim_grid_step_ms",
        max_frames="anim_max_frames",
    ),
    "coloring": {
        **_fields(
            "color_by color_by_line heatmap_metric heatmap_style heatmap_sigma_auto heatmap_sigma_px "
            "heatmap_norm heatmap_range fixation_colorscale heatmap_colorscale saccade_color "
            "saccade_style saccade_width saccade_opacity saccade_color_mode saccade_type_legend "
            "show_color_legend show_highlight_legend saccade_class_colors saccade_classes "
            "saccade_render_mode fixation_snap_to_line fixation_snap_position drift_correction "
            "drift_connectors hollow_fixations fixation_opacity fixation_color fixation_symbol "
            "palette stimulus_image_offset_x stimulus_image_offset_y stimulus_image_scale",
            fixation_range="fixation_color_range",
            stimulus_image_opacity="background_image_opacity",
        ),
        **{name: name for name in COLORBAR_DEFAULTS},
    },
    "sizing": _fields(
        "marker_size_range marker_size_scale marker_duration_range duration_size_legend "
        "order_font_size order_font_color order_label_position base_font_size"
    ),
    "text": _fields(
        "scale_text_to_boxes line_spacing font_family text_color redact_text "
        "word_hover_fields fixation_hover_fields word_hover_measure"
    ),
    "labels": _fields("show_title show_caption title_pattern caption_pattern"),
    "highlighting": _fields(
        "critical_span_style highlight_column fixation_flags highlight_text_color "
        "background_color span_border_color"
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
        color="raw_gaze_color",
        marker_size="raw_gaze_marker_size",
        opacity="raw_gaze_opacity",
        legend="show_raw_gaze_legend",
    ),
    "compare_view": _fields(
        "", layout="layout", stimulus="compare_stimulus", legend="show_legend"
    ),
}

PORTABLE_FIELDS = frozenset(
    name for names in _SECTIONS.values() for name in names.values()
)


# Released layer names restore through the same field-to-editor mapping as links.
_LAYER_KEYS = {field.name: field.state_key for field in LINK_FIELDS}
LAYER_STATE_KEYS = {old: _LAYER_KEYS[name] for old, name in _SECTIONS["layers"].items()}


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
#: that carries only annotations (or only a design library). Their presence is
#: what licenses the reader — and the 2→3 migration — to fill in defaults for
#: sections an older build did not write.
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


def _migrate_config_2_to_3(config: Document) -> Document:
    """Upgrade to the optional coordinate-grid axes fields.

    Stamp explicit defaults so a v1/v2 file restores the complete current
    settings contract without changing its rendered result — but only a file
    that *has* plot settings. An annotations-only backup
    (``{"schema": 2, "annotations": [...]}``) must not come out of this with an
    ``axes`` section: the reader would take it for a full plot config and pin
    the defaults of every section it lacks, so restoring notes would reset the
    grid, illustration label, preprocessing and title to factory settings.
    """
    migrated = dict(config)
    if "axes" in config and not isinstance(config.get("axes"), dict):
        return migrated
    if not has_plot_section(config):
        return migrated
    previous = config.get("axes")
    axes = previous.copy() if isinstance(previous, dict) else {}
    axes.setdefault("coordinate_grid", False)
    axes.setdefault("coordinate_grid_auto", True)
    axes.setdefault("coordinate_grid_spacing", 100.0)
    migrated["axes"] = axes
    return migrated


def _migrate_config_4_to_5(config: Document) -> Document:
    """Keep an older figure on the scale it was drawn with.

    Before schema 5 every figure sized its markers relative to its own
    shortest and longest fixation; the default is a fixed duration scale.
    Stamping ``marker_size_scale: "relative"`` makes an old file restore the
    figure it saved rather than silently resizing it. Only a file with plot
    settings is touched — an annotations-only backup gains no ``sizing``
    section (the same rule as in the 2→3 step).
    """
    migrated = dict(config)
    if not has_plot_section(config):
        return migrated
    if "sizing" in config and not isinstance(config.get("sizing"), dict):
        return migrated
    previous = config.get("sizing")
    sizing = previous.copy() if isinstance(previous, dict) else {}
    sizing.setdefault("marker_size_scale", LEGACY_MARKER_SIZE_SCALE)
    migrated["sizing"] = sizing
    return migrated


def _migrate_config_5_to_6(config: Document) -> Document:
    """Schema 6 *added* the figure mode and scanpath B; nothing to translate.

    A schema-5 file never recorded whether it was saved in Animate or Compare,
    nor which reading B was — so it gets no ``mode`` section here, and the
    reader leaves the current mode alone rather than guessing a comparison the
    file cannot name. Only a schema-6 file's explicit ``mode`` (including an
    explicit static one) moves the switches.
    """
    migrated = dict(config)
    migrated.pop("mode", None)
    selection = migrated.get("selection")
    if isinstance(selection, dict) and "compare" in selection:
        migrated["selection"] = {k: v for k, v in selection.items() if k != "compare"}
    return migrated


def _migrate_config_6_to_7(config: Document) -> Document:
    """Schema 7 split two shared settings: the fixations and the heatmap each
    got their own colour bar (`coloring.show_colorbars` / `colorbar_*` →
    `show_{bar}_colorbar` / `{bar}_colorbar_*`), and title and caption their
    own switch (`labels.show_title_caption` → `show_title` + `show_caption`).
    Each old value now sets both."""
    migrated = dict(config)
    coloring = migrated.get("coloring")
    if isinstance(coloring, dict):
        coloring = dict(coloring)
        if "show_colorbars" in coloring:
            value = coloring.pop("show_colorbars")
            for bar in ("fixation", "heatmap"):
                coloring.setdefault(f"show_{bar}_colorbar", value)
        for name in ("orientation", "tickangle", "tickfont_size"):
            if f"colorbar_{name}" in coloring:
                value = coloring.pop(f"colorbar_{name}")
                for bar in ("fixation", "heatmap"):
                    coloring.setdefault(f"{bar}_colorbar_{name}", value)
        migrated["coloring"] = coloring
    labels = migrated.get("labels")
    if isinstance(labels, dict) and "show_title_caption" in labels:
        labels = dict(labels)
        value = labels.pop("show_title_caption")
        labels.setdefault("show_title", value)
        labels.setdefault("show_caption", value)
        migrated["labels"] = labels
    return migrated


def _migrate_config_7_to_8(config: Document) -> Document:
    """Read "Snap above words" as Snap to line. The old switch moved a
    fixation onto its word, sideways too; Snap to line moves it only up or
    down, onto its line, and draws it where the old one did vertically by
    default (its position, absent here, falls back to that). Without this an
    old file that snapped would restore unsnapped, silently."""
    migrated = dict(config)
    coloring = migrated.get("coloring")
    if isinstance(coloring, dict) and "fixation_snap_to_word" in coloring:
        coloring = dict(coloring)
        coloring.setdefault(
            "fixation_snap_to_line", coloring.pop("fixation_snap_to_word")
        )
        migrated["coloring"] = coloring
    return migrated


def _migrate_config_9_to_10(config: Document) -> Document:
    """Draw a saved replay's fixations. A replay drew them whatever the
    Fixation switch said, so a file that saved a replay with the switch off
    showed them; read as saved, it would open an empty replay, or saccades
    alone. Fixation windows and their scope are left alone.

    As with an old link, the fixations are on for the replay only: the
    in-memory ``mode`` marks it, and leaving the replay hides them again."""
    migrated = dict(config)
    mode, layers = migrated.get("mode"), migrated.get("layers")
    if (
        isinstance(mode, dict)
        and mode.get("animate") is True
        and isinstance(layers, dict)
        and "fixations" in layers
        and not layers["fixations"]
    ):
        migrated["layers"] = {**layers, "fixations": True}
        migrated["mode"] = {**mode, REPLAY_ONLY_FIXATIONS: True}
    return migrated


#: Set by `_migrate_config_9_to_10` on the migrated (never saved) config.
REPLAY_ONLY_FIXATIONS = "_replay_only_fixations"


# version N -> callable that upgrades an N config to N+1, keyed by the
# *source* version; `SETTINGS_FILE` runs them in order.
MIGRATIONS = {
    # Schema 2 only added sections; the reader keeps the default of one absent.
    1: dict,
    2: _migrate_config_2_to_3,
    # Schema 4 only dropped sections; the reader ignores keys it does not know.
    3: dict,
    4: _migrate_config_4_to_5,
    5: _migrate_config_5_to_6,
    6: _migrate_config_6_to_7,
    7: _migrate_config_7_to_8,
    # Without an upload ID, a saved name still resolves by its original store key.
    8: dict,
    9: _migrate_config_9_to_10,
    10: pack_settings,
}

#: Schema 1 predates the ``schema`` key, so a file without one, or with one
#: below 1, is read as schema 1. A file from a newer version restores
#: best-effort: the reader ignores the keys it does not know.
SETTINGS_FILE = DocumentFormat(
    name="settings file",
    version=PLOT_CONFIG_SCHEMA_VERSION,
    not_this="That file isn't a settings file.",
    migrations=tuple(MIGRATIONS[n] for n in range(1, PLOT_CONFIG_SCHEMA_VERSION)),
    missing=1,
    newer_note=(
        "This settings file was saved by a newer version of Scanpath Studio. "
        "Settings this version doesn't recognize were ignored."
    ),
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
    from .data import load_sample_data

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
