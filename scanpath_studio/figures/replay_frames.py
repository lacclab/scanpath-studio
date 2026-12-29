"""Represent a replay by its completed traces and each reading's fixation onsets."""

from __future__ import annotations

import hashlib
import math
from bisect import bisect_left, bisect_right
from typing import TYPE_CHECKING, Any, cast

import numpy as np
import pandas as pd

from ..dataio.multipart import SCREEN_ID
from ..shared import js_assets
from . import overlay
from .figure_style import DEFAULT_FADE_OPACITY, DEFAULT_GROW_START, DRAWABLE_PX_LIMIT

if TYPE_CHECKING:
    from collections.abc import Sequence

# Private layout keys shared by the player, publication editor and movie exports.
READINGS = "scanpath_fixation_steps"
COMPACT = "_scanpath_terminal_frame"

#: The corners of the polygon that draws the gaze spotlight's circle.
SPOTLIGHT_POINTS = 60


class NoWordPlaybackError(ValueError):
    """No visible interval remains in a replay of words alone."""


def require_word_playback(readings: list[dict[str, Any]]) -> None:
    # Playback uses the last fixation at each onset. Manual stepping can
    # still visit earlier ties, but those words never appear during playback.
    if not any(
        box is not None
        and duration is not None
        and duration > 0
        and (i + 1 == len(run["times"]) or run["times"][i] < run["times"][i + 1])
        for run in readings
        for i, (box, duration) in enumerate(
            zip(run.get("word_boxes", ()), run["durations"])
        )
    ):
        raise NoWordPlaybackError(
            "No fixation with a known duration matches a visible word here. "
            "Turn on Fixations or Saccades, or choose another reading."
        )


def timed_samples(samples: pd.DataFrame | None) -> pd.DataFrame | None:
    """Screen positions with recorded times, in stable playback order."""
    fields = ["timestamp_ms", "x", "y"]
    if samples is None or not set(fields) <= set(samples):
        return None
    if "_gaze_time_bounds" in samples.attrs and "_valid_until_ms" in samples:
        return (
            samples
            if len(samples) or samples.attrs.get("_gaze_missing_steps", (b"",))[0]
            else None
        )
    values = samples[fields].apply(pd.to_numeric, errors="coerce")
    values = values.loc[np.isfinite(values["timestamp_ms"])]
    if not values["timestamp_ms"].is_monotonic_increasing:
        values = values.sort_values("timestamp_ms", kind="stable")
    # A position expires at the next observation (which may be a blink) or
    # after three sampling periods of silence. Keep this before dropping blinks.
    times = values["timestamp_ms"].to_numpy(dtype=float)
    if not len(times):
        return None
    intervals = np.diff(times)
    periods = intervals[intervals > 0]
    # With only one timestamp we know the position at that instant alone.
    lifetime = 3 * float(np.median(periods)) if len(periods) else 0.0
    expiry = times + lifetime if lifetime else np.nextafter(times, np.inf)
    until = np.minimum(np.r_[times[1:], np.inf], expiry)
    valid = cast("pd.DataFrame", np.isfinite(values[["x", "y"]])).all(axis=1) & (
        values[["x", "y"]].abs() <= DRAWABLE_PX_LIMIT
    ).all(axis=1)
    result = values.assign(_valid_until_ms=until).loc[valid]
    result.attrs["_gaze_time_bounds"] = (float(times[0]), float(times[-1]))
    # The compact sample table drops identifiers, even during tracking loss.
    result.attrs["_gaze_screen"] = SCREEN_ID in samples
    result.attrs["_gaze_identity"] = overlay.identity((None, samples.iloc[:1]))
    # Only missing observations need a second index. Immutable buffers stay
    # cheap when pandas copies attrs onto a trial slice or the legend trace.
    missing = np.flatnonzero(~valid.to_numpy(dtype=bool))
    if missing.size:
        _set_missing_steps(result, missing, times[missing])
    return result


def _set_missing_steps(
    samples: pd.DataFrame, indices: np.ndarray, times: np.ndarray
) -> None:
    """Keep the blink rows for stepping and a small identity for the replay cache."""
    if not len(indices):
        samples.attrs.pop("_gaze_missing_steps", None)
        samples.attrs.pop("_gaze_missing_digest", None)
        return
    slots = indices.astype(np.int64, copy=False).tobytes()
    stamps = times.tobytes()
    samples.attrs["_gaze_missing_steps"] = (slots, stamps)
    digest = hashlib.blake2b(slots, digest_size=16)
    digest.update(stamps)
    samples.attrs["_gaze_missing_digest"] = digest.digest()


def missing_steps(samples: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """Ordinals and recorded timestamps for observations without screen coordinates."""
    indices, times = samples.attrs.get("_gaze_missing_steps", (b"", b""))
    return np.frombuffer(indices, dtype=np.int64), np.frombuffer(
        times, dtype=np.float64
    )


def samples_in_fixation_window(
    samples: pd.DataFrame | None, fixations: pd.DataFrame
) -> pd.DataFrame | None:
    """Samples inside the selected fixations' recorded time span."""
    from ..dataio.data import timestamps_synthesized

    if samples is None or "timestamp_ms" not in samples:
        return samples
    if fixations.empty or timestamps_synthesized(fixations):
        return None
    onsets = fixations["timestamp_ms"]
    end = (onsets + fixations["duration_ms"].fillna(0)).max()
    start = onsets.min()
    samples = timed_samples(samples)
    if samples is None:
        return None
    stamps = samples["timestamp_ms"]
    first_valid = stamps.searchsorted(start)
    window = samples.iloc[first_valid : stamps.searchsorted(end, side="right")]
    first, last = samples.attrs["_gaze_time_bounds"]
    window.attrs["_gaze_time_bounds"] = (max(start, first), min(end, last))
    if "_gaze_missing_steps" in samples.attrs:
        indices, times = missing_steps(samples)
        left, right = times.searchsorted(start), times.searchsorted(end, side="right")
        skipped = left + first_valid
        _set_missing_steps(window, indices[left:right] - skipped, times[left:right])
    return timed_samples(window)


def sample_clocks(
    specs: list[dict[str, Any]],
    samples_by_side: Sequence[pd.DataFrame | None],
    *,
    bounds_only: bool = False,
) -> list[dict[str, Any]]:
    """Align each reading's samples and recorded fixations to one local origin.

    A reading with any recorded onset is placed by it. In a reading without
    one, the first fixation and the first sample both start at zero.
    """
    fixes = {s["side"]: s for s in specs}
    clocks = []
    for side, samples in enumerate(samples_by_side):
        if samples is None:
            continue
        origin, last = samples.attrs["_gaze_time_bounds"]
        spec = fixes.get(side)
        if spec is not None and spec["start_ms"] is not None:
            first_fix = spec["start_ms"]
            origin = min(origin, first_fix)
            spec["onsets"] = spec["onsets"] + (first_fix - origin)
            spec["end"] += first_fix - origin
        clocks.append(
            dict(
                side=side,
                times=()
                if bounds_only
                else samples["timestamp_ms"].to_numpy(dtype=float) - origin,
                origin=origin,
                end=float(last - origin),
                recorded_clock=True,
            )
        )
    return clocks


def word_regions(
    words: pd.DataFrame,
) -> dict[Any, tuple[str, float, float, float, float]]:
    """Word identity and box on one screen. Never guess among duplicate IDs."""
    from ..analysis.measures import word_box_bounds

    if words.empty or not {"word_id", "text", "x", "y", "width", "height"} <= set(
        words
    ):
        return {}
    valid = words.dropna(subset=["word_id", "text"]).drop_duplicates(
        "word_id", keep=False
    )
    left, top, right, bottom = word_box_bounds(valid)
    usable = (
        (right > left)
        & (bottom > top)
        & (np.abs([left, top, right, bottom]) <= DRAWABLE_PX_LIMIT).all(axis=0)
    )
    return {
        key: (str(text), float(x0), float(y0), float(x1), float(y1))
        for key, text, x0, y0, x1, y1, ok in zip(
            valid["word_id"], valid["text"], left, top, right, bottom, usable
        )
        if ok and str(text).strip()
    }


def reading(
    spec: dict[str, Any],
    slots: dict[int, int],
    *,
    redact: bool,
    comparing: bool,
    grow: bool = False,
    fade: bool = False,
    order_colors: tuple[str, str] | None = None,
    grow_start: float = DEFAULT_GROW_START,
    fade_opacity: float = DEFAULT_FADE_OPACITY,
    trail: int | None = None,
) -> dict[str, Any]:
    """Trace positions and recorded details for stepping through one reading.

    ``trail`` keeps only that many fixations before the current one drawn,
    with the saccades and arrowheads between them; ``None`` keeps them all."""
    from ..analysis.measures import assign_fixations_to_words

    words = spec.get("assignment_words", spec.get("words"))
    assigned_words = []
    word_track: dict[str, Any] = {}
    if (
        not redact
        and words is not None
        and {"word_id", "text"} <= set(words)
        and len(words)
    ):
        ids = assign_fixations_to_words(spec["ordered"], words)["word_id"]
        labels = (
            words.dropna(subset=["word_id"])
            .drop_duplicates("word_id", keep=False)
            .set_index("word_id")["text"]
        )
        assigned_words = ids.map(labels).fillna("").astype(str).tolist()
        if "idx_word" in spec:
            boxes = spec["word_boxes"]
            word_track = {
                "word_slot": slots[spec["idx_word"]],
                "word_boxes": [boxes.get(key) for key in ids],
            }
    prefix = [
        *spec["idx_trails"],
        spec["idx_order"],
        *spec["idx_flags"],
    ]
    run = {
        **word_track,
        "label": spec["label"] if comparing else "",
        "times": spec["onsets"].tolist(),
        "durations": [
            None if pd.isna(d) else float(d)
            for d in pd.to_numeric(spec["ordered"]["duration_ms"], errors="coerce")
        ],
        "ids": spec["order_text"],
        "words": assigned_words,
        "recorded": spec["recorded_flags"],
        "points": [slots[idx] for idx in prefix if idx is not None],
        "saccades": slots.get(spec["idx_sac"]),
        "arrows": slots.get(spec["idx_arrow"]),
        "segments": spec["arrow_seg"],
        "current": slots.get(spec["idx_curr"]),
        "sizes": (spec["sizes"] + 8).tolist() if spec["idx_curr"] is not None else [],
    }
    if trail is not None:
        run["trail_length"] = int(trail)
    # Only a replay that grows or fades carries these keys; one that does
    # neither carries none of them. The flag highlights grow and fade with the
    # markers they ring.
    if grow or fade:
        run["trails"] = [
            slots[idx]
            for idx in [*spec["idx_trails"], *spec["idx_flags"]]
            if slots.get(idx) is not None
        ]
        run["grow"] = bool(grow)
        run["fade"] = bool(fade)
        run["grow_start"] = float(grow_start)
        run["fade_opacity"] = float(fade_opacity)
    # The fixation numbers fade with their markers: ``(faded, full)`` colours.
    if fade and order_colors and slots.get(spec["idx_order"]) is not None:
        run["order"] = slots[spec["idx_order"]]
        run["order_colors"] = list(order_colors)
    return run


def growth(run: dict[str, Any], i: int, time_ms: float) -> float:
    """How far fixation ``i`` has grown at ``time_ms``: its elapsed share of its
    own duration, from the run's ``grow_start`` to 1."""
    duration = run["durations"][i] if i < len(run["durations"]) else None
    if not duration or duration <= 0:
        return 1.0
    start = run.get("grow_start", DEFAULT_GROW_START)
    return min(1.0, max(start, (time_ms - run["times"][i]) / duration))


def _restyle_trail(
    trace: dict[str, Any], i: int, frac: float, *, fade: float | None
) -> dict[str, Any]:
    """The trail with fixation ``i`` grown to ``frac`` of its size and, with a
    ``fade`` share, every earlier fixation at that share of its opacity. One
    size for every point (a flag highlight's) is spread to one per point. A
    glyph trail's text layers carry no marker size and are left as they are."""
    marker = trace.get("marker") or {}
    sizes = marker.get("size")
    if isinstance(sizes, int | float) and not isinstance(sizes, bool):
        sizes = [sizes] * len(trace["x"])
    if not isinstance(sizes, list):
        return trace
    changes: dict[str, Any] = {}
    if frac < 1.0:
        sizes = list(sizes)
        sizes[i] = sizes[i] * frac
        changes["size"] = sizes
    if fade is not None:
        opacity = marker.get("opacity")
        # A native replay's final frame already faded all but its last point.
        if isinstance(opacity, list):
            opacity = opacity[-1] if opacity else None
        full = 1.0 if opacity is None else float(opacity)
        changes["opacity"] = [full * fade] * i + [full] * (len(sizes) - i)
    if not changes:
        return trace
    return {**trace, "marker": {**marker, **changes}}


def _style_reached_fixations(
    data: list[dict[str, Any]],
    terminal: dict[str, Any],
    run: dict[str, Any],
    count: int,
    time_ms: float,
) -> None:
    """Style the revealed trail and move the current-fixation marker."""
    frac = growth(run, count - 1, time_ms) if run.get("grow") else 1.0
    for slot in run.get("trails", ()):
        data[slot] = _restyle_trail(
            data[slot],
            count - 1,
            frac,
            fade=run["fade_opacity"] if run["fade"] else None,
        )
    if run.get("order") is not None:
        trace = data[run["order"]]
        faded, full = run["order_colors"]
        colors = [faded] * (count - 1) + [full] * (len(trace["x"]) - count + 1)
        data[run["order"]] = {
            **trace,
            "textfont": {**(trace.get("textfont") or {}), "color": colors},
        }
    if run["current"] is None:
        return
    source = terminal["data"][run["points"][0]]
    current = data[run["current"]]
    data[run["current"]] = {
        **current,
        "x": [source["x"][count - 1]],
        "y": [source["y"][count - 1]],
        "marker": {
            **current["marker"],
            "size": [(run["sizes"][count - 1] - 8) * frac + 8],
        },
    }


def _sample_frame(run: dict[str, Any], time_ms: float) -> dict[str, Any]:
    times = run["sample_times"]
    end = bisect_right(times, time_ms)
    mode = run.get("history", "interval")
    if mode == "current":
        start = max(0, end - 1)
        if end and not run["hold"] and time_ms >= run["valid_until"][start]:
            start = end
    elif mode == "all":
        start = 0
    else:
        span = run["interval"]
        start = bisect_right(times, time_ms - span) if span else 0
    stamps = run["timestamps"][start:end]
    trace = dict(
        type="scatter", x=run["x"][start:end], y=run["y"][start:end], customdata=stamps
    )
    marker = {}
    if run["time_color"]:
        marker["color"] = stamps
    if end and mode != "current" and run.get("fade"):
        span = run["interval"] if mode == "trail" else max(time_ms - times[0], 1)
        marker["opacity"] = [
            run["opacity"] * (1 - 0.8 * min(1, (time_ms - t) / span))
            for t in times[start:end]
        ]
    if marker:
        trace["marker"] = marker
    return trace


def _active_box(run: dict[str, Any], i: int, time_ms: float) -> Sequence[float] | None:
    if i < 0 or "word_slot" not in run:
        return None
    duration = run["durations"][i]
    if duration and time_ms < run["times"][i] + duration:
        return cast("Sequence[float] | None", run["word_boxes"][i])
    return None


def spotlight(
    slot: int, box: tuple[float, float, float, float], radius: float
) -> dict[str, Any]:
    """What a frame needs to draw the gaze spotlight in trace ``slot``: the
    shaded ``box`` (left, top, right, bottom), the circle's ``radius`` and its
    outline on a unit circle.

    The outline is stored so that the browser places its points with
    arithmetic alone and draws exactly the frames Python does. It runs against
    the box's own direction, which makes it a hole in the filled shape."""
    turns = [2 * math.pi * k / SPOTLIGHT_POINTS for k in range(SPOTLIGHT_POINTS)]
    ring = [[round(math.cos(t), 6), round(-math.sin(t), 6)] for t in turns]
    return {
        "slot": slot,
        "box": [_tenth(v) for v in box],
        "radius": float(radius),
        "ring": [*ring, ring[0]],
    }


def _tenth(value: float) -> float:
    """``value`` to a tenth of a screen px, rounded as the browser's copy does."""
    return math.floor(value * 10 + 0.5) / 10


def _gaze_position(run: dict[str, Any], time_ms: float) -> tuple[float, float] | None:
    """Where a reading that carries a spotlight looks at ``time_ms``: its last
    fixation reached, or its raw gaze point until that expires."""
    if "sample_times" in run:
        i = bisect_right(run["sample_times"], time_ms) - 1
        until = run.get("valid_until")
        if i < 0 or (until is not None and time_ms >= until[i]):
            return None
        x, y = run["x"][i], run["y"][i]
    else:
        i = bisect_right(run["times"], time_ms) - 1
        if i < 0:
            return None
        x, y = run["gaze"][0][i], run["gaze"][1][i]
    if x is None or y is None or not (math.isfinite(x) and math.isfinite(y)):
        return None
    return _tenth(x), _tenth(y)


def _shade_around(
    light: dict[str, Any], gazes: list[tuple[float, float]]
) -> dict[str, list[float | None]]:
    """The outline of the shaded box with a circle left out round each gaze."""
    left, top, right, bottom = light["box"]
    xs: list[float | None] = [left, right, right, left, left]
    ys: list[float | None] = [top, top, bottom, bottom, top]
    for i, (cx, cy) in enumerate(gazes):
        if (cx, cy) in gazes[:i]:
            continue
        xs.append(None)
        ys.append(None)
        edges = (left - cx, top - cy, right - cx, bottom - cy)
        others = [(ox - cx, oy - cy) for ox, oy in gazes if (ox, oy) != (cx, cy)]
        for ux, uy in light["ring"]:
            px, py = _circle_point(
                light["radius"] * ux, light["radius"] * uy, edges, others
            )
            xs.append(_tenth(min(right, max(left, cx + px))))
            ys.append(_tenth(min(bottom, max(top, cy + py))))
    return {"x": xs, "y": ys}


def _circle_point(
    px: float,
    py: float,
    edges: tuple[float, float, float, float],
    others: list[tuple[float, float]],
) -> tuple[float, float]:
    """Where a point of a circle goes, all measured from the circle's center.

    Circles that overlap are cut where they meet, on the line halfway between
    their centers, so that together they leave out their union: a point past
    that line moves straight back onto it. Where several lines or the edge of the
    screen cross, that can leave it past another one, and it is then drawn in
    towards its center."""
    left, top, right, bottom = edges
    px, py = min(right, max(left, px)), min(bottom, max(top, py))
    for dx, dy in others:
        past = (px * dx + py * dy) / (dx * dx + dy * dy) - 0.5
        if past > 0:
            px, py = px - past * dx, py - past * dy
    scale = 1.0
    for dx, dy in others:
        along = (px * dx + py * dy) / (dx * dx + dy * dy)
        if along > 0.5:
            scale = min(scale, 0.5 / along)
    for p, low, high in ((px, left, right), (py, top, bottom)):
        if p > high >= 0:
            scale = min(scale, high / p)
        elif p < low <= 0:
            scale = min(scale, low / p)
    return scale * px, scale * py


def _move_spotlight(
    data: list[dict[str, Any]], readings: list[dict[str, Any]], time_ms: float
) -> None:
    """Shade all but the readings' current gazes, or everything while no gaze
    is known (before the first fixation, in a blink)."""
    followed = [run for run in readings if "spotlight" in run]
    if not followed:
        return
    light = followed[0]["spotlight"]
    gazes = [_gaze_position(run, time_ms) for run in followed]
    shade = _shade_around(light, [gaze for gaze in gazes if gaze is not None])
    data[light["slot"]] = {**data[light["slot"]], **shade}


def movie_shows_a_word(readings: list[dict[str, Any]], times: list[float]) -> bool:
    """Does at least one movie frame land inside an assigned fixation?"""
    return any(
        _active_box(run, bisect_right(run["times"], ms) - 1, ms)
        for run in readings
        if "word_slot" in run
        for ms in times
    )


def _move_word_outline(
    data: list[dict[str, Any]], run: dict[str, Any], i: int, time_ms: float
) -> None:
    """The assigned word is active on [onset, end), even on an exact step."""
    if "word_slot" not in run:
        return
    slot = run["word_slot"]
    if bounds := _active_box(run, i, time_ms):
        x0, y0, x1, y1 = bounds
        data[slot] = {
            **data[slot],
            "x": [x0, x1, x1, x0, x0],
            "y": [y0, y0, y1, y1, y0],
        }
    else:
        data[slot] = {**data[slot], "x": [None] * 5, "y": [None] * 5}


def at_time(
    terminal: dict[str, Any], readings: list[dict[str, Any]], time_ms: float, name: str
) -> dict[str, Any]:
    """Reveal only the coordinates reached by this time, retaining every trace style."""
    if not terminal.get("data"):
        return {**terminal, "name": name}
    data = terminal["data"].copy()

    def reveal(slot: int, count: int, start: int = 0) -> None:
        trace = data[slot]
        data[slot] = {
            **trace,
            **{
                axis: [None] * start
                + trace[axis][start:count]
                + [None] * (len(trace[axis]) - max(count, start))
                for axis in ("x", "y")
            },
        }

    _move_spotlight(data, readings, time_ms)
    for run in readings:
        if "sample_times" in run:
            data[run["sample_slot"]] = _sample_frame(run, time_ms)
            continue
        count = bisect_right(run["times"], time_ms)
        _move_word_outline(data, run, count - 1, time_ms)
        # The first fixation still drawn: a trail drops the older ones, with
        # the saccades that leave them.
        first = max(0, count - 1 - run["trail_length"]) if "trail_length" in run else 0
        for slot in run["points"]:
            reveal(slot, count, first)
        if run["saccades"] is not None:
            reveal(run["saccades"], 3 * max(0, count - 1), 3 * first)
        if run["arrows"] is not None:
            reveal(
                run["arrows"],
                bisect_right(run["segments"], count - 2),
                bisect_left(run["segments"], first),
            )
        if count == 0:
            if run["current"] is not None:
                reveal(run["current"], 0)
            continue
        _style_reached_fixations(data, terminal, run, count, time_ms)
    return {"name": name, "traces": terminal["traces"], "data": data}


def expand_figure(figure: dict[str, Any]) -> dict[str, Any]:
    """Materialize every native Plotly frame from a compact replay."""
    layout = figure.get("layout", {})
    meta = layout.get("meta") or {}
    if not meta.get(COMPACT):
        return figure
    terminal = figure["frames"][0]
    meta = dict(meta)
    del meta[COMPACT]
    return {
        **figure,
        "layout": {**layout, "meta": meta},
        "frames": [
            at_time(terminal, meta[READINGS], ms, str(i))
            for i, ms in enumerate(meta["scanpath_frame_times_ms"])
        ],
    }


# The browser's copy of `at_time`: the frame reader of a compact replay page
# and the player's fixation steps. Its output is checked trace for trace
# against the public Plotly figure.
FRAME_AT_JS = js_assets.read("replay/frame_at_time.js")
