"""The names a link uses: released param spellings, and the session key each
option's editor control is held under."""

from __future__ import annotations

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
_FROM_STATE_KEY = {key: name for name, key in _NOT_GLOBAL.items()}


def state_key(name: str) -> str:
    """The session key of the editor control for option or param ``name``."""
    if name.startswith(("cmp_a_", "cmp_b_")):
        return ("cmp0_" if name.startswith("cmp_a_") else "cmp1_") + name[6:]
    return _NOT_GLOBAL.get(name, f"global_{name}")


def option_name(key: str) -> str:
    """The option or param a session key's control sets: `state_key` reversed."""
    if key.startswith(("cmp0_", "cmp1_")):
        return ("cmp_a_" if key.startswith("cmp0_") else "cmp_b_") + key[5:]
    return _FROM_STATE_KEY.get(key, key.removeprefix("global_"))
