"""The names a link uses: released param spellings, former names, and the
session key each option's editor control is held under."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import TypeVar, cast

_V = TypeVar("_V")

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
    "show_labels": "show_text",
    "anim_autoplay": "autoplay",
    "anim_grow_fixations": "grow_fixations",
    "anim_fade_fixations": "fade_fixations",
    "anim_grow_start": "grow_start",
    "anim_fade_opacity": "fade_opacity",
    "fix_range": "fixation_index_range",
    "cmp_b_fix_range": "fixation_index_range_b",
}

#: Former names of figure options, and the name each has now. Links, settings
#: files, saved designs and the recovery cache still hold them.
RENAMED_OPTIONS: Mapping[str, str] = MappingProxyType(
    {
        "show_words": "show_word_boxes",
        "show_word_labels": "show_text",
        "show_order": "show_fixation_index",
        "order_font_size": "fixation_index_font_size",
        "order_font_color": "fixation_index_font_color",
        "order_label_position": "fixation_index_position",
        "critical_span_style": "highlight_style",
        "span_border_color": "highlight_border_color",
        "background_image_opacity": "stimulus_image_opacity",
        "heatmap_range": "heatmap_color_range",
        "saccade_classes": "saccade_types",
        "saccade_class_colors": "saccade_type_colors",
        "saccade_type_legend": "show_saccade_type_legend",
        "duration_size_legend": "show_duration_size_legend",
        "fix_index_range": "fixation_index_range",
        "fix_index_range_b": "fixation_index_range_b",
        "fix_index_range_c": "fixation_index_range_c",
        "fix_index_range_d": "fixation_index_range_d",
    }
)
#: Former names of figure keywords, for the error that names the current one.
#: The images and the Corpus Analysis heatmap's column are no link's or file's.
RENAMED_KEYWORDS: Mapping[str, str] = MappingProxyType(
    {
        **RENAMED_OPTIONS,
        "background_image": "stimulus_image",
        "background_image_size": "stimulus_image_size",
        "background_image_origin": "stimulus_image_origin",
        "background_image_b": "stimulus_image_b",
        "background_image_size_b": "stimulus_image_size_b",
        "background_image_origin_b": "stimulus_image_origin_b",
        "word_heatmap_col": "heatmap_column",
        "word_heatmap_title": "heatmap_title",
    }
)
#: The same for the keys of one scanpath's style in a comparison.
RENAMED_STYLE_KEYS: Mapping[str, str] = MappingProxyType(
    {
        "fix_color": "fixation_color",
        "opacity": "fixation_opacity",
        "hollow": "hollow_fixations",
        "box_color": "word_box_color",
        "box_fill_color": "word_box_fill_color",
        "box_line_opacity": "word_box_line_opacity",
        "box_fill_opacity": "word_box_fill_opacity",
        "saccade_classes": "saccade_types",
    }
)

#: Former names of ``load_scanpath_data`` arguments. A stored dataset's import
#: steps still name them.
RENAMED_LOADER_OPTIONS: Mapping[str, str] = MappingProxyType(
    {
        "fix_schema": "fixation_schema",
        "trial_parts_manifest": "trial_screens_manifest",
    }
)
#: Former names of words-table columns, and the name each has now. Stored
#: datasets, settings files and exported tables still hold them.
RENAMED_COLUMNS: Mapping[str, str] = MappingProxyType(
    {
        "first_fixation_ms": "first_fixation_duration_ms",
        "skip_flag": "first_pass_skip_flag",
        "number_of_regressions_in": "regression_in_count",
    }
)
#: The options whose value names columns of the words table.
_WORD_COLUMN_OPTIONS = ("word_hover_fields", "word_hover_measure", "highlight_column")
#: The same as an option, a session key and a link param holding JSON.
_WORD_COLUMN_KEYS = frozenset(
    spelling.format(name)
    for name in _WORD_COLUMN_OPTIONS
    for spelling in ("{}", "global_{}", "{}_json")
)


# A field's editor control is `global_<name>`, or `cmp0_<name>` to
# `cmp3_<name>` for one scanpath's style (A to D). These controls keep a key outside `global_*`: a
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
    # And the fields the trial summary shows, in their order.
    "trial_summary_fields": "trial_chip_fields",
    # Panels per row in the Comparisons grid, read beside a `match=`.
    "match_columns": "multi_n_cols",
    # And whether that grid opens with the selected trial's own panel.
    "match_selected": "multi_show_selected",
    # A window belongs to its reading, so the recovery cache leaves it out.
    "fixation_index_range": "single_fix_range",
    "fixation_index_range_b": "single_compare_fix_range",
    "fixation_index_range_c": "single_compare2_fix_range",
    "fixation_index_range_d": "single_compare3_fix_range",
    # So do the fixations and words picked in it.
    "selected_fixations": "single_selected_fixations",
    "selected_words": "single_selected_words",
    # It goes with the window, which a stock view keeps.
    "fix_range_all_trials": "single_fix_range_all_trials",
    # Which eye the data is read from: the data's, not a design's, so a stock
    # view and Reset keep it.
    "eye": "single_eye",
    # The print size is not part of a design (`presets.is_design_key`).
    "export_dpi": "export_figure_dpi",
    "export_width": "export_figure_width",
    "export_width_unit": "export_figure_width_unit",
}
_FROM_STATE_KEY = {key: name for name, key in _NOT_GLOBAL.items()}
#: Scanpaths A to D: a link names each by its letter, ``cmp_c_fixation_color``,
#: and the session by its index, ``cmp2_fixation_color``.
_SIDE_LETTERS = "abcd"
_SIDE_PARAMS = tuple(f"cmp_{letter}_" for letter in _SIDE_LETTERS)
_SIDE_KEYS = tuple(f"cmp{idx}_" for idx in range(len(_SIDE_LETTERS)))


#: Former link params, and the param each is now.
RENAMED_PARAMS: Mapping[str, str] = MappingProxyType(
    {
        **RENAMED_OPTIONS,
        **{
            f"{side}{old}": f"{side}{name}"
            for side in _SIDE_PARAMS
            for old, name in RENAMED_STYLE_KEYS.items()
        },
    }
)


def renamed(values: Mapping[str, _V], names: Mapping[str, str]) -> dict[str, _V]:
    """``values`` with each key in ``names`` under its current name. A current
    name already there wins."""
    out = {key: value for key, value in values.items() if key not in names}
    for old, name in names.items():
        if old in values:
            out.setdefault(name, values[old])
    return out


def _current_column(value: object) -> object:
    """``value`` with each former column name in it as the current one."""
    if isinstance(value, (list, tuple)):
        return type(value)(_current_column(item) for item in value)
    if not isinstance(value, str):
        return value
    if value.startswith("["):
        for old, name in RENAMED_COLUMNS.items():
            value = value.replace(f'"{old}"', f'"{name}"')
    return RENAMED_COLUMNS.get(value, value)


def with_current_columns(values: Mapping[str, _V]) -> dict[str, _V]:
    """``values`` with each words column that a setting in it names under the
    column's current name. The settings may be keyed by option, session key or
    link param."""
    return {
        key: cast("_V", _current_column(value)) if key in _WORD_COLUMN_KEYS else value
        for key, value in values.items()
    }


def link_spellings(param: str) -> frozenset[str]:
    """Every name an address can hold ``param`` under."""
    current = LINK_ALIASES.get(param, param)
    return frozenset(
        {param, current}
        | {old for old, name in RENAMED_PARAMS.items() if name in {param, current}}
    )


def state_key(name: str) -> str:
    """The session key of the editor control for option or param ``name``."""
    if name.startswith(_SIDE_PARAMS):
        return f"cmp{_SIDE_LETTERS.index(name[4])}_{name[6:]}"
    return _NOT_GLOBAL.get(name, f"global_{name}")


def option_name(key: str) -> str:
    """The option or param a session key's control sets: `state_key` reversed."""
    if key.startswith(_SIDE_KEYS):
        return f"cmp_{_SIDE_LETTERS[int(key[3])]}_{key[5:]}"
    return _FROM_STATE_KEY.get(key, key.removeprefix("global_"))
