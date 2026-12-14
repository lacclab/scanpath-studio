"""Figure presets and the settings a saved design carries."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, MutableMapping
from copy import deepcopy
from dataclasses import dataclass

from . import chart_axes as charts
from .documents import DocumentFormat, decode, envelope, loads
from .figure_style import (
    MAX_COMPARE_SCANPATHS,
    SACCADE_CLASS_EDITABLE,
    SACCADE_DASH_OPTIONS,
    comparison_palette_style,
    palette_settings,
)
from .session_keys import (
    COMPARE_B_FILTER_STATE_KEYS,
    COMPARE_EXTRA_FILTER_STATE_KEYS,
    COMPARE_EXTRA_FIX_RANGES,
    SINGLE_COMPARE_FIX_RANGE,
    SINGLE_COMPARE_LAYOUT,
    SINGLE_COMPARE_STIMULUS,
    SINGLE_COMPARE_TOGGLE,
    SINGLE_PLAYBACK_SPEED,
    compare_state_keys,
    rename_legacy_keys,
)


#: Widget keys a design preset must not carry, even though they are `global_*`.
#: `st.file_uploader` refuses to have its key assigned from session state at
#: all, so snapshotting one and writing it back raises
#: `StreamlitValueAssignmentNotAllowedError` and takes the whole page down —
#: e.g. a Custom view captured with a stimulus image attached. The `_upload`
#: suffix is the same convention `url_state._seed_column_mapping` excludes by.
def is_global_setting(key: object) -> bool:
    name = str(key)
    return name.startswith("global_") and not name.endswith("_upload")


#: The fixation-index windows — one per scanpath, each a value
#: plus the flag that says it was *chosen* rather than the slider's own
#: auto-default. They are filters, so a design owns them; see
#: `_capture_quick_view_state` for how they are recorded.
FIX_WINDOWS = (
    ("single_fix_range", "single_fix_range_user_set"),
    (SINGLE_COMPARE_FIX_RANGE, f"{SINGLE_COMPARE_FIX_RANGE}_user_set"),
    *((key, f"{key}_user_set") for key in COMPARE_EXTRA_FIX_RANGES.values()),
)
FIX_WINDOW_KEYS = frozenset(key for pair in FIX_WINDOWS for key in pair)
_FIX_WINDOW_ALL_TRIALS_KEY = "single_fix_range_all_trials"

#: Plot controls that are not `global_*` — the rest of what the rail, the Compare
#: view and the replay let you set: each scanpath's own styling (`cmp{0..3}_*`),
#: B's, C's and D's filters (`cmp1_fixclass_*`, `cmp1_saccade_classes`, …), whether
#: Compare is on and how it lays out, the fixation windows and the replay speed.
#: Only the stimulus-image upload stays out, and that is `is_global_setting`'s.
DESIGN_EXTRA_KEYS = (
    compare_state_keys(0)
    | compare_state_keys(1)
    | compare_state_keys(2)
    | compare_state_keys(3)
    | COMPARE_B_FILTER_STATE_KEYS
    | COMPARE_EXTRA_FILTER_STATE_KEYS
    | {
        SINGLE_COMPARE_TOGGLE,
        SINGLE_COMPARE_LAYOUT,
        SINGLE_COMPARE_STIMULUS,
        SINGLE_PLAYBACK_SPEED,
        _FIX_WINDOW_ALL_TRIALS_KEY,
    }
    | FIX_WINDOW_KEYS
)


def is_design_key(key: object) -> bool:
    """Whether a session key is a plot setting a design records and restores."""
    return is_global_setting(key) or str(key) in DESIGN_EXTRA_KEYS


SCANPATH_SETTINGS: dict[str, object] = {
    "global_show_fixations": True,
    "global_show_saccades": True,
    "global_show_saccade_arrows": False,
    "global_show_word_labels": True,
    "global_show_stimulus": True,
    "global_show_order": False,
    "global_show_heatmap": False,
    "global_show_words": False,
    "global_show_raw_gaze": False,
}

VIEW_SETTINGS: dict[str, dict[str, object]] = {
    "scanpath": SCANPATH_SETTINGS,
    "heatmap": {
        "global_show_heatmap": True,
        "global_show_word_labels": True,
        "global_show_stimulus": True,
        "global_show_fixations": False,
        "global_show_saccades": False,
        "global_show_order": False,
        "global_show_words": False,
        "global_show_raw_gaze": False,
        # The word colours are the whole figure; a highlighted span
        # would read as part of the map.
        "global_critical_span_style": "None",
    },
    "illustration": {
        **SCANPATH_SETTINGS,
        "global_saccade_render_mode": "Arc",
        "global_fixation_snap_to_line": True,
        "global_saccade_color_mode": "One color",
        "global_fixation_opacity": 1.0,
    },
    "gaze_over_time": {
        "global_x_field": charts.GAZE_OVER_TIME[0],
        "global_y_field": charts.GAZE_OVER_TIME[1],
        "global_show_fixations": True,
        # Duration is already drawn to scale along the time axis. Keep its
        # onset marker small enough to see the end of a short fixation.
        "global_marker_size_range": (4, 4),
    },
    "reading_order": {
        **SCANPATH_SETTINGS,
        "global_show_order": True,
        "global_show_saccade_arrows": True,
    },
    "everything": {
        **SCANPATH_SETTINGS,
        "global_show_words": True,
        "global_show_saccade_arrows": True,
        "global_show_heatmap": True,
    },
}


# Palette setting name → the session key it writes. A palette is applied
# by writing the *ordinary* colour keys, so nothing downstream has to know
# palettes exist — the per-element pickers, the deep link, the settings file,
# the CLI and the API all keep carrying plain colours.
_PALETTE_STATE_KEYS = {
    "fixation_color": "global_fixation_color",
    "fixation_colorscale": "global_fixation_colorscale",
    "heatmap_colorscale": "global_heatmap_colorscale",
    "saccade_color": "global_saccade_color",
    "word_label_color": "global_text_color",
    "highlight_text_color": "global_highlight_text_color",
}


def palette_state(name: str, *, include_compare: bool = False) -> dict[str, object]:
    """A palette’s shared colours, plus its per-scanpath styles when applying it."""
    settings = palette_settings(name)
    state: dict[str, object] = {
        state_key: settings[setting]
        for setting, state_key in _PALETTE_STATE_KEYS.items()
        if setting in settings
    }
    for cls_name, color in settings.get("saccade_class_colors", {}).items():
        if cls_name in SACCADE_CLASS_EDITABLE:
            state[f"global_saccade_color_{cls_name}"] = color
    if include_compare:
        labels = {dash: label for label, dash in SACCADE_DASH_OPTIONS.items()}
        for idx in range(MAX_COMPARE_SCANPATHS):
            for key, value in comparison_palette_style(name, idx).items():
                state[f"cmp{idx}_{key}"] = (
                    labels[value] if key == "saccade_style" else value
                )
    return state


@dataclass(frozen=True)
class Preset:
    """Values to write, and the scope to replace before writing them.

    A palette overlays colours. A stock view replaces global settings, while
    a saved design or Custom snapshot can also own per-reading settings.
    """

    values: Mapping[str, object]
    owns: Callable[[object], bool] | None = None

    @classmethod
    def view(cls, name: str, defaults: Mapping[str, object]) -> Preset:
        values = {
            key: value for key, value in defaults.items() if is_global_setting(key)
        }
        values.update(VIEW_SETTINGS[name])
        for side in range(MAX_COMPARE_SCANPATHS):
            values[f"cmp{side}_marker_size_range"] = values["global_marker_size_range"]
        return cls(values, is_global_setting)

    @classmethod
    def saved(
        cls, settings: Mapping[str, object], defaults: Mapping[str, object]
    ) -> Preset:
        # The recovery cache and older sessions also supply designs.
        clean, _ = sanitize_design(settings)
        values = {key: value for key, value in defaults.items() if is_design_key(key)}
        return cls({**values, **clean}, is_design_key)

    @classmethod
    def custom(cls, snapshot: Mapping[str, object]) -> Preset:
        return cls(_design_values(snapshot), is_design_key)

    @classmethod
    def palette(cls, name: str) -> Preset:
        return cls(palette_state(name, include_compare=True))

    def apply(self, state: MutableMapping[str, object]) -> None:
        if self.owns is not None:
            for key in list(state):
                if self.owns(key):
                    del state[key]
        for key, value in self.values.items():
            state[key] = deepcopy(value)


#: The saved-design file: `{"kind": DESIGNS_FILE_KIND, "designs": {…}}` — the
#: portable copy of the library, written by *Export* and read by *Import* in
#: My presets.
DESIGNS_FILE_KIND = "scanpath_studio_designs"
DESIGNS_FILE_SCHEMA = 2


def _design_values(values: Mapping[str, object]) -> dict[str, object]:
    """The keys of a saved design that a design can hold (`is_design_key`)."""
    return {str(key): value for key, value in values.items() if is_design_key(key)}


#: A file from a newer version is read for the settings this version knows;
#: one from an older schema, or with none, is refused.
DESIGNS_FILE = DocumentFormat(
    name="presets file",
    version=DESIGNS_FILE_SCHEMA,
    not_this="not a Scanpath Studio presets file",
    kind=DESIGNS_FILE_KIND,
    newer_note=(
        "The file is from a newer version. This version applies the settings it recognizes"
    ),
    older_note="Export the presets again from v0.48 or later.",
)


def designs_to_json(designs: Mapping[str, Mapping[str, object]]) -> str:
    """Serialize a design library to the Export file (pure — no Streamlit)."""
    from scanpath_studio import __version__

    body = {"designs": {name: dict(values) for name, values in designs.items()}}
    return json.dumps(envelope(DESIGNS_FILE, body, app=__version__), indent=2)


def sanitize_design(
    values: Mapping[str, object],
) -> tuple[dict[str, object], list[str]]:
    """A design's settings as they may be applied, and the keys that were not.

    Keeps the keys :func:`is_design_key` names, each through the typed,
    bounded rule a link or the recovery cache is read with
    (``settings_kinds.sanitize_session_value``): numbers clamped to their widget's
    bounds, colours ``#rrggbb``, switches booleans, choices from their
    vocabulary. A value that fails is left out and its key returned, so one bad
    setting never reaches a widget or ``_collect_viz_settings``.
    """
    from .settings_kinds import sanitize_session_value

    clean: dict[str, object] = {}
    skipped: list[str] = []
    for key, value in values.items():
        key = str(key)
        if not is_design_key(key):
            continue
        try:
            clean[key] = sanitize_session_value(key, value)
        except (TypeError, ValueError, OverflowError):
            skipped.append(key)
    return clean, skipped


def designs_from_json(
    text: str, *, report: list[str] | None = None
) -> dict[str, dict[str, object]]:
    """Parse an Export file into ``{name: settings}`` (pure — no Streamlit).

    Keeps only what a design can hold — the keys :func:`is_design_key` names,
    as `_apply_view_preset` applies them, each validated by
    :func:`sanitize_design`. Names are preserved across versions. What was
    left out is appended to ``report`` as one line per design (and one for a
    file written by a newer version). Raises ``ValueError`` for anything that
    is not a designs file, nesting too deep for `json.loads` to read
    included. The file may come from someone else, so its figure text loses
    any markup, as a settings file's and a link's does.
    """
    from .settings_kinds import SETTINGS, Text, strip_markup

    try:
        document = loads(text)
    except RecursionError:
        raise ValueError("the JSON is nested too deeply to read") from None
    return {
        name: {
            key: strip_markup(value) if isinstance(SETTINGS.get(key), Text) else value
            for key, value in design.items()
        }
        for name, design in read_designs(document, report=report).items()
    }


def read_designs(
    document: object, *, report: list[str] | None = None
) -> dict[str, dict[str, object]]:
    """Read the library the import file or recovery cache holds."""
    notes = report if report is not None else []
    raw = decode(DESIGNS_FILE, document, notes).get("designs")
    if not isinstance(raw, dict):
        raise ValueError("the file contains no saved designs")
    designs: dict[str, dict[str, object]] = {}
    for name, values in raw.items():
        clean = " ".join(str(name).split())[:60]
        if not clean or not isinstance(values, dict):
            if clean:
                notes.append(f"{clean}: not a design, skipped")
            continue
        # A design saved before a key was renamed holds the old name.
        design, skipped = sanitize_design(rename_legacy_keys(_design_values(values)))
        designs[clean] = design
        if skipped:
            notes.append(
                f"{clean}: skipped {len(skipped)} invalid setting"
                + ("" if len(skipped) == 1 else "s")
            )
    return designs
