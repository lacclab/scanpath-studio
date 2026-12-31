"""Session-local undo and redo for edits to the Scanpath plot."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..shared.link_names import link_spellings
from ..shared.session_keys import (
    COMPARE_EXTRA_FIX_RANGE_PARAMS,
    COMPARE_EXTRA_FIX_RANGES,
    COMPARE_FIX_RANGE_PARAM,
    FIX_RANGE_PARAM,
    ORIGINAL_SCREEN_SHOWN,
    SINGLE_COMPARE_FIX_RANGE,
    SINGLE_FIX_RANGE,
)

_LIMIT = 30
#: Each reading's window and its link param, A to D, in the order the
#: history's readings are recorded.
_WINDOW_QUERY = {
    SINGLE_FIX_RANGE: FIX_RANGE_PARAM,
    SINGLE_COMPARE_FIX_RANGE: COMPARE_FIX_RANGE_PARAM,
    **{
        window: COMPARE_EXTRA_FIX_RANGE_PARAMS[slot]
        for slot, window in COMPARE_EXTRA_FIX_RANGES.items()
    },
}


@dataclass(frozen=True)
class Design:
    selection: str | None = None
    custom: dict[str, Any] | None = None
    drifted_from: tuple[Any, ...] | None = None

    def without_window(self, window: str) -> Design:
        def prune(settings: dict[str, Any] | None) -> dict[str, Any] | None:
            if not settings or window not in settings:
                return settings
            if window == SINGLE_FIX_RANGE and settings.get(
                "single_fix_range_all_trials"
            ):
                return settings
            return {k: v for k, v in settings.items() if k != window}

        custom = prune(self.custom)
        drift = self.drifted_from
        if drift:
            drift = (drift[0], prune(drift[1]))
        return Design(self.selection, custom, drift)


@dataclass
class Edit:
    """Only changed settings. A missing key on one side means automatic."""

    before: dict[str, Any]
    after: dict[str, Any]
    designs: tuple[Design, Design]
    all_trials: tuple[bool, bool]

    def forget_window(self, window: str) -> None:
        """Remove window edits, including their link and Custom copies, on a reading change."""
        param = _WINDOW_QUERY[window]
        for side, all_trials in zip(
            (self.before, self.after), self.all_trials, strict=True
        ):
            if window != SINGLE_FIX_RANGE or not all_trials:
                side.pop(window, None)
                for spelling in link_spellings(param):
                    side.pop(f"?{spelling}", None)
        before, after = self.designs
        self.designs = (before.without_window(window), after.without_window(window))

    def _layout_label(
        self, action: str, target: dict[str, Any], *, redo: bool
    ) -> str | None:
        from ..figures import chart_axes

        previous, applied = (d.selection for d in self.designs)
        destination = applied if redo else previous
        preset = applied if applied not in {previous, "custom"} else None

        def display(value: str) -> str:
            if value.startswith("design:"):
                return value.removeprefix("design:")
            return value.replace("_", " ").capitalize()

        axes = tuple(target.get(f"global_{axis}_field") for axis in ("x", "y"))
        layout = next(
            (label for label, pair in chart_axes.AXIS_LAYOUTS.items() if pair == axes),
            None,
        )
        if preset or layout:
            name = display(preset) if preset else "axis layout"
            if redo and preset:
                return f"{action} {name}"
            restore = (
                layout
                if (not destination or destination == "custom" or not preset)
                else display(destination)
            )
            return f"{action} {name}, restore {restore or 'custom plot'}"
        return None

    @staticmethod
    def _value_label(key: str, value: object) -> str:
        from ..figures import chart_axes

        if value is None:
            restored = "automatic"
        elif key in {"global_x_field", "global_y_field"}:
            restored = {
                chart_axes.ELAPSED: chart_axes.ELAPSED_LABEL,
                "order_in_trial": "fixation index",
                "timestamp_ms": "recorded time (ms)",
                "duration_ms": "duration (ms)",
                "word_id": "word number",
                "x": "horizontal position",
                "y": "vertical position",
            }.get(str(value), str(value))
        elif isinstance(value, bool):
            restored = "on" if value else "off"
        elif key.endswith("_opacity") and isinstance(value, (float, int)):
            restored = f"{value:.0%}"
        elif isinstance(value, (tuple, list)) and 0 < len(value) <= 3:
            restored = " to ".join(map(str, value))
        elif isinstance(value, (dict, tuple, list)):
            restored = ""
        else:
            restored = str(value)
        return restored

    def action_label(self, *, redo: bool) -> str:
        """Describe the first restored control and how many others move with it."""
        action = "Redo" if redo else "Undo"

        target = self.after if redo else self.before
        if label := self._layout_label(action, target, redo=redo):
            return label
        changed = dict.fromkeys([*self.before, *self.after])
        changed.pop(ORIGINAL_SCREEN_SHOWN, None)  # Not a setting of its own.
        keys = [key for key in changed if not key.startswith("?")] or list(changed)
        if not keys:
            return f"{action} plot change"
        key = keys[0]
        name = {
            "global_show_fixation_index": "fixation index labels",
            "global_fixation_opacity": "marker opacity",
            "global_show_fixations": "fixation visibility",
            "global_show_saccades": "saccade visibility",
            "global_show_heatmap": "heatmap visibility",
            "global_show_legend": "compare legend visibility",
            "global_heatmap_color_range": "heatmap color range",
            "global_stimulus_image_opacity": "stimulus image opacity",
            "global_grow_start": "replay start size",
            "global_fade_opacity": "replay faded opacity",
            "global_trail_fixations": "replay trail",
            "global_trail_length": "replay trail length",
            "global_gaze_spotlight": "gaze spotlight",
            "global_spotlight_size": "spotlight size",
            "global_spotlight_shade": "spotlight shade",
            "global_estimate_onsets": "estimated start times",
            "global_fixation_gap_ms": "fixation gap",
            "global_x_range": "horizontal axis range",
            "global_y_range": "vertical axis range",
            "global_chart_x_range": "horizontal chart axis range",
            "global_chart_y_range": "vertical chart axis range",
            "global_x_field": "horizontal axis",
            "global_y_field": "vertical axis",
        }.get(key) or (
            key.removeprefix("?")
            .removeprefix("global_")
            .removeprefix("single_")
            .replace("_", " ")
        )
        for i, side in enumerate("ABCD"):
            name = name.replace(f"cmp{i} ", f"scanpath {side} ")
        restored = self._value_label(key, target.get(key))
        label = f"{action} {name} change"
        if restored and len(restored) <= 60:
            label += f", restore {restored}"
        if len(keys) > 1:
            label += f", and {len(keys) - 1} other setting" + (
                "s" if len(keys) > 2 else ""
            )
        return label


@dataclass
class PlotHistory:
    dataset: str
    past: list[Edit] = field(default_factory=list)
    future: list[Edit] = field(default_factory=list)
    settings: dict[str, Any] | None = None
    design: Design = field(default_factory=Design)
    readings: tuple[Any, ...] = ()
    restoring: bool = False

    def observe(
        self, settings: dict[str, Any], design: Design, readings: tuple[Any, ...]
    ) -> None:
        """Record one rendered edit. Moving to another reading only changes the baseline."""
        comparison_changed = self.settings is not None and (
            self.settings.get("single_compare_toggle")
            != settings.get("single_compare_toggle")
        )
        moved = self.settings is not None and self.readings != readings
        if (
            self.settings is not None
            and (not moved or comparison_changed)
            and not self.restoring
            and self.settings != settings
        ):
            before = {
                k: v
                for k, v in self.settings.items()
                if k not in settings or settings[k] != v
            }
            after = {
                k: v
                for k, v in settings.items()
                if k not in self.settings or self.settings[k] != v
            }
            scopes = (
                bool(self.settings.get("single_fix_range_all_trials")),
                bool(settings.get("single_fix_range_all_trials")),
            )
            self.past.append(Edit(before, after, (self.design, design), scopes))
            del self.past[:-_LIMIT]
            self.future.clear()
        if moved:
            # Toggling Compare can also change a reading on this run. Keep
            # the toggle as an edit, but never take a local range with it.
            for old, new, window in zip(
                self.readings, readings, _WINDOW_QUERY, strict=True
            ):
                if old != new:
                    design = design.without_window(window)
                    for stack in (self.past, self.future):
                        for edit in stack:
                            edit.forget_window(window)
                        stack[:] = [edit for edit in stack if edit.before or edit.after]
        self.settings, self.design, self.readings = settings, design, readings
        self.restoring = False

    def step(self, *, redo: bool) -> tuple[set[Any], dict[str, Any], Design] | None:
        source, destination = (
            (self.future, self.past) if redo else (self.past, self.future)
        )
        if not source:
            return None
        edit = source.pop()
        destination.append(edit)
        self.restoring = True
        return (
            edit.before.keys() | edit.after.keys(),
            edit.after if redo else edit.before,
            edit.designs[int(redo)],
        )
