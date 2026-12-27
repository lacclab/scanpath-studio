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
    # A window belongs to its reading, so the recovery cache leaves it out.
    "fix_index_range": "single_fix_range",
    "fix_index_range_b": "single_compare_fix_range",
    "fix_index_range_c": "single_compare2_fix_range",
    "fix_index_range_d": "single_compare3_fix_range",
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
#: Scanpaths A to D: a link names each by its letter, ``cmp_c_fix_color``,
#: and the session by its index, ``cmp2_fix_color``.
_SIDE_LETTERS = "abcd"
_SIDE_PARAMS = tuple(f"cmp_{letter}_" for letter in _SIDE_LETTERS)
_SIDE_KEYS = tuple(f"cmp{idx}_" for idx in range(len(_SIDE_LETTERS)))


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
