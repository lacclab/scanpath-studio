"""Detection policy for schematic/altered scanpath labels."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from .constants import AUTHOR_CHOICE, MANUAL_SAMPLE_CHOICES, SYNTHETIC_CHOICE

#: The reason recorded when *Show* labels a figure nothing was detected on; the
#: figure draws "Illustration" alone for it.
MANUAL_LABEL_REASON = "manual label"


def illustration_reasons(
    settings: dict[str, Any],
    *,
    data_source: str | None = None,
    fix_index_range: Sequence[int] | None = None,
    full_fixation_range: Sequence[int] | None = None,
    synthetic: bool = False,
    fixation_flags_b: dict[str, Any] | None = None,
    fix_index_range_b: Sequence[int] | None = None,
    full_fixation_range_b: Sequence[int] | None = None,
    extra_filters: Sequence[
        tuple[dict[str, Any] | None, Sequence[int] | None, Sequence[int] | None]
    ] = (),
    static: bool = True,
) -> list[str]:
    """Return visible, substantive transformations; ignore cosmetic styling.

    Snap to line and arced saccades count only where they change what is
    drawn — on the static figure (``static``; the replay and the comparison
    draw neither) and while the layer each one moves is on: the snap moves the
    fixations (``show_fixations``), the arcs the saccades (``show_saccades``).
    Either layer off, the setting is kept but inert.

    In Compare, scanpath B has filters of its own — ``fixation_flags_b`` and a
    window ``fix_index_range_b`` against B's ``full_fixation_range_b`` — and
    either one alters the figure as much as A's does, so it discloses the same
    way. Scanpaths C and D give theirs in ``extra_filters``, one
    ``(fixation_flags, fix_index_range, full_fixation_range)`` each.

    Raw gaze is never a reason. The samples are drawn as recorded — nothing in
    the app derives fixations (or anything else) from them — so a figure of
    raw gaze alone is the least transformed figure there is."""
    spatial_static = static and (
        settings.get("x_field", "x"),
        settings.get("y_field", "y"),
    ) == ("x", "y")
    reasons: list[str] = []
    if (
        spatial_static
        and settings.get("show_fixations", True)
        and settings.get("fixation_snap_to_line")
    ):
        reasons.append("fixations snapped to lines")
    if (
        spatial_static
        and settings.get("show_saccades", True)
        and settings.get("saccade_render_mode") == "Arc"
    ):
        reasons.append("schematic saccade arcs")
    algorithm = settings.get("align_algorithm", "Off")
    if algorithm and algorithm != "Off":
        reasons.append(f"drift correction: {algorithm}")
    flag_sets = [
        settings.get("fixation_flags") or {},
        fixation_flags_b or {},
        *((flags or {}) for flags, _window, _full in extra_filters),
    ]
    if any(
        (value or {}).get("mode") == "Hide"
        for flags in flag_sets
        for value in flags.values()
    ):
        reasons.append("flagged fixations hidden")
    windows = [
        (fix_index_range, full_fixation_range),
        (fix_index_range_b, full_fixation_range_b),
        *((window, full) for _flags, window, full in extra_filters),
    ]
    if any(
        window is not None and full is not None and tuple(window) != tuple(full)
        for window, full in windows
    ):
        reasons.append("fixation subset")
    # The app's own made-up sources only, never a user's dataset whose name
    # happens to contain "synthetic" or "author".
    if synthetic or data_source in (
        SYNTHETIC_CHOICE,
        AUTHOR_CHOICE,
        *MANUAL_SAMPLE_CHOICES,
    ):
        reasons.append("synthetic data")
    playback_speed = settings.get("playback_speed", 1.0)
    try:
        playback_speed = float(playback_speed)
    except (TypeError, ValueError):
        playback_speed = 1.0
    if not math.isclose(playback_speed, 1.0):
        reasons.append(f"playback speed ×{playback_speed:g}")
    return reasons


def resolve_label_reasons(mode: str, reasons: Sequence[str]) -> list[str]:
    """Apply the Auto / Show / Hide manual override contract."""
    if mode == "Hide":
        return []
    if mode == "Show" and not reasons:
        return [MANUAL_LABEL_REASON]
    return list(reasons)
