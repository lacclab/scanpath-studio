"""The scalar fields of a view link and the editor controls they restore."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

from .column_names import encode_field_list
from .figure_fields import FIELDS, Context, Field, Number, Pair, Switch

# Published spellings that differ from the figure builders' option names.
# The app applies either spelling to the same control.
LINK_ALIASES = {
    "cmp_layout": "layout",
    "cmp_stimulus": "compare_stimulus",
    "show_compare_legend": "show_legend",
    "align_connectors": "drift_connectors",
    "align_algorithm": "drift_correction",
    "snap_fixations": "fixation_snap_to_line",
    "snap_position": "fixation_snap_position",
    "coordinate_grid": "show_coordinate_grid",
    "reverse_x": "reverse_x_axis",
    "reverse_y": "reverse_y_axis",
    "show_labels": "show_word_labels",
    "anim_autoplay": "autoplay",
    "anim_grow_fixations": "grow_fixations",
    "anim_fade_fixations": "fade_fixations",
    "anim_grow_start": "grow_start",
    "anim_fade_opacity": "fade_opacity",
    "stimulus_image_opacity": "background_image_opacity",
    "heatmap_color_range": "heatmap_range",
    "fix_range": "fix_index_range",
    "cmp_b_fix_range": "fix_index_range_b",
}


class WireType(StrEnum):
    TOGGLE = "toggle"
    VALUE = "value"
    INT = "int"
    FLOAT = "float"
    INT_RANGE = "int_range"
    FLOAT_RANGE = "float_range"


@dataclass(frozen=True)
class LinkField:
    name: str
    released: str
    state_key: str
    kind: WireType

    def encode(self, value: object) -> tuple[str, str] | None:
        """Encode a present editor value, including an explicitly disabled layer."""
        key = self.released
        match self.kind:
            case WireType.TOGGLE:
                return key, "1" if value else "0"
            case WireType.INT_RANGE | WireType.FLOAT_RANGE:
                return (
                    (key, f"{value[0]},{value[1]}")
                    if isinstance(value, (tuple, list)) and len(value) == 2
                    else None
                )
            case WireType.VALUE | WireType.INT:
                if isinstance(value, (tuple, list)):
                    if key in ("word_hover_fields", "fixation_hover_fields"):
                        fields, as_json = encode_field_list(value)
                        return f"{key}_json" if as_json else key, fields
                    return key, ",".join(map(str, value))
                if value == "":
                    return None
        return None if value is None else (key, str(value))


# These are composite settings, data supplied by the caller, or drawing
# results. Compound settings such as fixation flags have individual controls.
_WITHOUT_SCALAR_CONTROL = {
    "background_color",
    "background_image",
    "background_image_b",
    "background_image_origin",
    "background_image_origin_b",
    "background_image_size",
    "background_image_size_b",
    "canvas_b",
    "color_by_line",
    "color_categories",
    "column_labels",
    "compare_stimulus",
    "connector_y",
    "fixation_flags",
    "fixation_flags_b",
    "illustration_reasons",
    "label_a",
    "label_b",
    "layout",
    "legend_layout",
    "saccade_class_colors",
    "show_connectors",
    "show_legend",
    "style_a",
    "style_b",
    "trial_labels",
    "word_heatmap_col",
    "word_heatmap_title",
}
# A field's editor control is `global_<name>`, or `cmp0_<name>` / `cmp1_<name>`
# for one scanpath's style. These controls keep a key outside `global_*`: a
# stock view and Reset put every `global_*` key back to its default
# (`presets.Preset.view`, `controls.reset_viz_settings`), and the recovery cache
# keeps them all (`session_keys.PLOT_CONFIG_STATE_KEYS`).
_NOT_GLOBAL = {
    # How Compare and the replay show a design: a stock view and Reset keep them.
    "layout": "single_compare_layout",
    "compare_stimulus": "single_compare_stimulus",
    "playback_speed": "single_playback_speed",
    # The trial summary above the plot is view chrome: Reset keeps it.
    "show_chips": "single_show_chips",
    # So is the data panel beside it: closed, or the table it shows.
    "data_panel": "single_data_panel",
    # A window belongs to its reading, so the recovery cache leaves it out.
    "fix_index_range": "single_fix_range",
    "fix_index_range_b": "single_compare_fix_range",
    # It goes with the window, which a stock view keeps.
    "fix_range_all_trials": "single_fix_range_all_trials",
    # The print size is not part of a design (`presets.is_design_key`).
    "export_dpi": "export_figure_dpi",
    "export_width": "export_figure_width",
    "export_width_unit": "export_figure_width_unit",
}


def _wire_type(option: Field) -> WireType:
    match option:
        case Switch():
            return WireType.TOGGLE
        case Context() if option.name != "font_family":
            return WireType.INT
        case Number(integer=whole):
            return (
                WireType.INT
                if whole or option.name == "anim_grid_step_ms"
                else WireType.FLOAT
            )
        case Pair(integer=whole):
            return (
                WireType.INT_RANGE
                if whole or option.name == "marker_duration_range"
                else WireType.FLOAT_RANGE
            )
        case _:
            return WireType.VALUE


# These control the editor, the recording setup, the export, or one part of
# a compound option. Their encodings are independent of the figure builders.
def _side_controls(names: str) -> tuple[str, ...]:
    return tuple(f"cmp_{side}_{name}" for side in ("a", "b") for name in names.split())


_CATEGORIES = ("short", "long", "oob", "blink")
_THRESHOLDS = tuple(f"fixclass_{kind}_threshold_ms" for kind in ("short", "long"))
_EDITOR_FIELDS = {
    WireType.TOGGLE: (
        "heatmap_opacity_auto",
        "fixation_colorbar_length_auto",
        "heatmap_colorbar_length_auto",
        "show_stimulus",
        "align_connectors",
        "heatmap_sigma_auto",
        "show_title",
        "show_caption",
        "coordinate_grid_auto",
        "crop_margin_auto",
        "preproc_enabled",
        "preproc_blink_adjacent",
        "show_compare_legend",
        "use_stimulus_font_pt",
        "show_chips",
        "fix_range_all_trials",
        *_side_controls("hollow"),
    ),
    WireType.VALUE: (
        "export_width_unit",
        "align_algorithm",
        "palette",
        "bg_choice",
        "bg_custom",
        "illustration_label",
        "preproc_short_policy",
        "title_pattern",
        "caption_pattern",
        "cmp_layout",
        "cmp_stimulus",
        "data_panel",
        *(
            f"saccade_color_{kind}"
            for kind in ("forward", "skip", "refixation", "return_sweep", "regression")
        ),
        *(
            f"fixclass_{kind}_{part}"
            for kind in _CATEGORIES
            for part in ("mode", "symbol", "color")
        ),
        *_side_controls(
            "fix_color saccade_color saccade_style label_pattern box_color box_fill_color raw_gaze_color heatmap_colorscale"
        ),
        "cmp_b_saccade_classes",
        *(f"cmp_b_fixclass_{kind}_mode" for kind in _CATEGORIES),
    ),
    WireType.INT: (
        "export_dpi",
        *_THRESHOLDS,
        *(f"cmp_b_{key}" for key in _THRESHOLDS),
    ),
    WireType.FLOAT: (
        "export_width",
        "preproc_short_threshold_ms",
        "preproc_merge_distance_chars",
        "stimulus_image_offset_x",
        "stimulus_image_offset_y",
        "stimulus_image_scale",
        "monitor_width_mm",
        "viewing_distance_mm",
        "display_dpi",
        "stimulus_font_pt",
        *_side_controls("saccade_width opacity box_line_opacity box_fill_opacity"),
    ),
    WireType.INT_RANGE: (
        "fix_index_range",
        "fix_index_range_b",
        *_side_controls("marker_size_range"),
    ),
}


def _state_key(name: str) -> str:
    if name.startswith(("cmp_a_", "cmp_b_")):
        return ("cmp0_" if name.startswith("cmp_a_") else "cmp1_") + name[6:]
    return _NOT_GLOBAL.get(name, f"global_{name}")


def _fields() -> tuple[LinkField, ...]:
    old_names = {name: old for old, name in LINK_ALIASES.items()}
    figure = (
        (option.name, _wire_type(option))
        for option in FIELDS
        if option.name not in _WITHOUT_SCALAR_CONTROL
    )
    editor = (
        (LINK_ALIASES.get(name, name), kind)
        for kind, names in _EDITOR_FIELDS.items()
        for name in names
    )
    return tuple(
        LinkField(name, old_names.get(name, name), _state_key(name), kind)
        for name, kind in (*figure, *editor)
    )


LINK_FIELDS = _fields()


def released_fields(kind: WireType) -> Mapping[str, str]:
    """The released parameters of one encoding, mapped to their editor controls."""
    return MappingProxyType(
        {field.released: field.state_key for field in LINK_FIELDS if field.kind is kind}
    )
