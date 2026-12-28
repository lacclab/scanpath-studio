"""Coordinates shared by fixation charts and their raw-gaze layer."""

from __future__ import annotations

from typing import cast

import numpy as np
import pandas as pd

from ..analysis.measures import assign_fixations_to_words, needs_word_assignment
from ..dataio.data import (
    PER_TRIAL_CACHE_ENTRIES,
    assign_derived,
    frame_fingerprint,
    synthesized_onset_mask,
    with_near_blink,
)
from ..dataio.multipart import grouping_columns
from ..shared import lazy_streamlit
from ..shared.constants import SAMPLE_INDEX
from .figure_style import DRAWABLE_PX_LIMIT

# This axis is computed on a complete reading, before selecting a screen or window.
ELAPSED = "@elapsed_seconds"
ELAPSED_LABEL = "Time since first trial fixation (s)"
GAZE_OVER_TIME = (ELAPSED, "x")
#: The number of the word a fixation or a gaze sample is on.
WORD_NUMBER = "word_id"
AXIS_LAYOUTS = {
    "Screen X and Y": ("x", "y"),
    "Horizontal position over time": GAZE_OVER_TIME,
    "Vertical position over time": (ELAPSED, "y"),
    "Word number over time": (ELAPSED, WORD_NUMBER),
    "Horizontal position by fixation index": ("order_in_trial", "x"),
    "Vertical position by fixation index": ("order_in_trial", "y"),
    "Duration by fixation index": ("order_in_trial", "duration_ms"),
    "Elapsed time by fixation index": ("order_in_trial", ELAPSED),
    "Fixation index by word number": (WORD_NUMBER, "order_in_trial"),
}
POSITION_FIELDS = ("x", "y")
CLOCK_FIELDS = ("timestamp_ms", ELAPSED)
#: The fields a sample is recorded with. `WORD_NUMBER` is an axis for samples too,
#: worked out from the word boxes (`with_sample_words`).
SAMPLE_FIELDS = (
    *POSITION_FIELDS,
    "timestamp_ms",
    SAMPLE_INDEX,
    "pupil_area",
    "pupil_diameter",
)


# Recognized fields whose units are specified by the normalized schema.
COMPARISON_FIELDS = frozenset(
    (
        *POSITION_FIELDS,
        *CLOCK_FIELDS,
        "order_in_trial",
        "order_in_screen",
        "duration_ms",
        "fixation_id",
        SAMPLE_INDEX,
    )
)


_ORIGIN = "_sps_first_recorded_onset_ms"
SCREEN_START = "_sps_screen_start_ms"


def event_keys(order: pd.Series) -> list[str]:
    """A point's identity within a reading, independent of its table position.

    The normalizer gives each fixation its own number. For caller-supplied
    numbers that repeat, count occurrences in reading order before hiding
    points. Coordinates can change under alignment, so are not identifiers.
    """
    counts: dict[str, int] = {}
    keys = []
    for value in pd.to_numeric(order, errors="coerce"):
        label = str(int(value)) if pd.notna(value) and np.isfinite(value) else ""
        counts[label] = counts.get(label, 0) + 1
        keys.append(f"{label}:{counts[label]}")
    return keys


def recorded_onsets(fixations: pd.DataFrame) -> pd.Series:
    """Read only finite, measured onsets, preserving row alignment."""
    onset = pd.to_numeric(fixations["timestamp_ms"], errors="coerce")
    return onset.mask(synthesized_onset_mask(fixations))


def has_clock(fixations: pd.DataFrame) -> bool:
    return "timestamp_ms" in fixations and bool(
        recorded_onsets(fixations).notna().any()
    )


def origin_ms(fixations: pd.DataFrame) -> float:
    if _ORIGIN in fixations.attrs:
        return cast("float", fixations.attrs[_ORIGIN])
    if "timestamp_ms" not in fixations:
        return np.nan
    return cast("float", recorded_onsets(fixations).min())


def fixation_window(fixations: pd.DataFrame, lo: int, hi: int) -> pd.DataFrame:
    """Keep the screen origin when a replay starts inside the reading, and which
    fixations are near a blink when the blink is outside the window."""
    inside = fixations["order_in_trial"].between(lo, hi)
    if not inside.all():
        fixations = with_near_blink(fixations)
    window = fixations[inside]
    if len(window) < len(fixations) and "timestamp_ms" in fixations:
        window.attrs[SCREEN_START] = recorded_onsets(fixations).min()
        # The same rows can form a complete reading with a different clock.
        assign_derived(window, "fixation_window", fixations, (lo, hi))
    return window


def with_origin(fixations: pd.DataFrame) -> pd.DataFrame:
    """Keep the complete reading's time origin through screen and window selection."""
    view = fixations.copy(deep=False)
    view.attrs[_ORIGIN] = origin_ms(fixations)
    assign_derived(view, "reading_time_origin", fixations)
    return view


#: What numbers a sample: its reading, screen and eye, where the table has them.
_SAMPLE_GROUPS = ("participant_id", "trial_id", "screen_id", "eye")


def with_sample_index(samples: pd.DataFrame | None) -> pd.DataFrame | None:
    """``samples`` with each one's ``sample_index`` for a chart axis.

    Samples imported without a clock already carry it. Otherwise each sample
    is numbered 1, 2, … within its reading, screen and eye, in the order it
    was recorded: by its timestamp, a tie or a missing one keeping table order.
    Every sample is counted, including those without a gaze position."""
    if samples is None or samples.empty or SAMPLE_INDEX in samples:
        return samples
    if "timestamp_ms" in samples:
        clock = pd.to_numeric(samples["timestamp_ms"], errors="coerce").to_numpy(
            dtype=float
        )
        order = np.argsort(clock, kind="stable")  # missing times sort last
    else:
        order = np.arange(len(samples))
    recorded = samples.iloc[order]
    keys = [key for key in _SAMPLE_GROUPS if key in recorded]
    counts = (
        recorded.groupby(keys, sort=False, dropna=False).cumcount().to_numpy() + 1
        if keys
        else np.arange(1, len(recorded) + 1)
    )
    number = np.empty(len(samples), dtype=np.int64)
    number[order] = counts
    return samples.assign(**{SAMPLE_INDEX: number})


def placeable_on_words(rows: pd.DataFrame, words: pd.DataFrame | None) -> bool:
    """Whether ``words`` has boxes on the screen that ``rows`` have positions on."""
    keys = grouping_columns(rows)
    return (
        words is not None
        and bool(keys)
        and all(field in rows for field in POSITION_FIELDS)
        and keys == grouping_columns(words)
        and has_word_boxes(words)
    )


def fixations_need_words(fixations: pd.DataFrame, words: pd.DataFrame | None) -> bool:
    """Whether `with_fixation_words` puts any of ``fixations`` on a word."""
    return (
        not fixations.empty
        and bool(needs_word_assignment(fixations).any())
        and placeable_on_words(fixations, words)
    )


@lazy_streamlit.cache_data(show_spinner=False, max_entries=PER_TRIAL_CACHE_ENTRIES)
def _fixation_words(
    _fixations: pd.DataFrame,
    _words: pd.DataFrame,
    cache_key: tuple[object, object],  # noqa: ARG001 — the cache key
) -> np.ndarray:
    """The word number of each row of `with_fixation_words`. ``cache_key`` is
    both frames' `data.frame_fingerprint`."""
    placed = assign_fixations_to_words(_fixations, _words)[WORD_NUMBER]
    return pd.to_numeric(placed, errors="coerce").to_numpy(dtype=float)


def with_fixation_words(
    fixations: pd.DataFrame, words: pd.DataFrame | None
) -> pd.DataFrame:
    """One reading's fixations with the word each is on, for a chart axis.

    A word the data gives is used as it is, a blank included. A fixation the
    data gives no word is on the word whose box it falls in, as the reading
    measures place it (`measures.assign_fixations_to_words`), and outside every
    box it has none. ``fixations`` themselves when none needs a word."""
    if words is None or not fixations_need_words(fixations, words):
        return fixations
    key = (frame_fingerprint(fixations), frame_fingerprint(words))
    return fixations.assign(**{WORD_NUMBER: _fixation_words(fixations, words, key)})


def with_sample_words(
    samples: pd.DataFrame, words: pd.DataFrame | None
) -> pd.DataFrame:
    """One reading's gaze samples with the word each is on, for a chart axis.

    That is always the word whose box the sample falls in, by the rule that
    places a fixation; outside every box a sample has none and is never moved
    to a nearby word. A Word ID the samples were recorded with is not read
    here: the load matches only the fixations' IDs to the words' numbers, so
    a sample's can count from another start or name words by text. Without
    word boxes there is no word number, and the column is left out."""
    if samples.empty or not placeable_on_words(samples, words):
        return samples.drop(columns=WORD_NUMBER, errors="ignore")
    return assign_fixations_to_words(
        samples, cast("pd.DataFrame", words), overwrite=True
    )


def comparison_coordinates(
    fixations: pd.DataFrame,
    samples: pd.DataFrame | None,
    fields: tuple[str, str],
    words: pd.DataFrame | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame | None]:
    """Materialize what the chart's axes compute from one reading: its recorded
    clock, before its rows are combined with another's, and with the reading's
    own ``words`` the word each row is on."""
    if SAMPLE_INDEX in fields:
        samples = with_sample_index(samples)
    if WORD_NUMBER in fields and words is not None:
        fixations = with_fixation_words(fixations, words)
        if samples is not None:
            samples = with_sample_words(samples, words)
    if not any(field in CLOCK_FIELDS for field in fields):
        return fixations, samples
    if ELAPSED in fields and ELAPSED in fixations:
        # Already projected before concatenation, when the parent origin was available.
        return fixations, samples
    origin = origin_ms(fixations)
    if "timestamp_ms" in fixations:
        onsets = recorded_onsets(fixations)
        fixations = fixations.assign(timestamp_ms=onsets)
        if ELAPSED in fields:
            fixations[ELAPSED] = (onsets - origin) / 1000
    if ELAPSED in fields and samples is not None and "timestamp_ms" in samples:
        samples = samples.assign(**{ELAPSED: (samples["timestamp_ms"] - origin) / 1000})
    return fixations, samples


def ordered_axis(fields: tuple[str, str]) -> bool:
    """Whether an axis is the samples' own time or order."""
    return any(field in (*CLOCK_FIELDS, SAMPLE_INDEX) for field in fields)


def has_word_boxes(words: pd.DataFrame | None) -> bool:
    """Whether any word has a drawable rectangle in recorded screen coordinates."""
    fields = ("x", "y", "width", "height")
    if words is None or words.empty or not all(f in words for f in fields):
        return False

    def valid(values: np.ndarray) -> np.ndarray:
        return (np.abs(values) <= DRAWABLE_PX_LIMIT).all(axis=-1) & (
            values[..., 2:] > 0
        ).all(axis=-1)

    boxes = words.loc[:, list(fields)]
    if valid(pd.to_numeric(boxes.iloc[0], errors="coerce").to_numpy(dtype=float)):
        return True
    return bool(
        valid(boxes.apply(pd.to_numeric, errors="coerce").to_numpy(dtype=float)).any()
    )


def drawable_fixations(
    fields: tuple[str, str],
    fixations: pd.DataFrame | None,
    words: pd.DataFrame | None = None,
) -> bool:
    """Can this reading place a fixation on both selected axes?

    ``words`` are the reading's, for fixations on a word-number axis that the
    data gives no word."""
    if fixations is None or fixations.empty:
        return False
    if WORD_NUMBER in fields and words is not None:
        fixations = with_fixation_words(fixations, words)
    axes = []
    for field in fields:
        if field in CLOCK_FIELDS and ELAPSED not in fixations:
            if "timestamp_ms" not in fixations:
                return False
            values = recorded_onsets(fixations)
        elif field in fixations:
            values = pd.to_numeric(fixations[field], errors="coerce")
        else:
            return False
        valid = np.isfinite(values)
        if field in POSITION_FIELDS:
            valid &= values.abs() <= DRAWABLE_PX_LIMIT
        axes.append(valid)
    return bool((axes[0] & axes[1]).any())


def position_chart(fields: tuple[str, str], along: str) -> bool:
    return along in fields and in_screen_pixels(fields)


def in_screen_pixels(fields: tuple[str, str]) -> bool:
    """Does either axis place a fixation in screen pixels?

    Only such an axis needs the two readings of an overlay on screens of one
    size; an index, a duration or a clock means the same on any screen."""
    return any(field in POSITION_FIELDS for field in fields)


def raw_axes_available(
    fields: tuple[str, str],
    raw: pd.DataFrame | None,
    words: pd.DataFrame | None = None,
) -> bool:
    """Whether the samples have both fields, or what they are computed from.

    A word number is computed from the reading's ``words``; leave them out for
    samples that `with_sample_words` has placed."""
    if raw is None or raw.empty:
        return False

    def available(field: str) -> bool:
        if field == ELAPSED:
            return "timestamp_ms" in raw
        if field == WORD_NUMBER:
            return field in raw if words is None else placeable_on_words(raw, words)
        return field in SAMPLE_FIELDS and field in raw

    return all(map(available, fields))


#: How many samples `_sample_on_a_word` places first: a recording of reading
#: nearly always has one on a word among them.
_FIRST_SAMPLES = 2000


@lazy_streamlit.cache_data(show_spinner=False, max_entries=PER_TRIAL_CACHE_ENTRIES)
def _sample_on_a_word(
    _raw: pd.DataFrame,
    _words: pd.DataFrame,
    fields: tuple[str, str],
    cache_key: tuple[object, object],  # noqa: ARG001 — the cache key
) -> bool:
    """`drawable_raw_samples` on a word-number axis, whose no has to place
    every sample. ``cache_key`` is both frames' `data.frame_fingerprint`."""
    return any(
        drawable_raw_samples(fields, with_sample_words(part, _words))
        for part in (_raw.iloc[:_FIRST_SAMPLES], _raw.iloc[_FIRST_SAMPLES:])
    )


def drawable_raw_samples(
    fields: tuple[str, str],
    raw: pd.DataFrame | None,
    fixations: pd.DataFrame | None = None,
    words: pd.DataFrame | None = None,
) -> bool:
    """Whether the figure can place at least one sample on these axes.

    ``words`` as in `raw_axes_available`."""
    if raw is None or not raw_axes_available(fields, raw, words):
        return False
    if ELAPSED in fields and (
        fixations is None or not np.isfinite(origin_ms(fixations))
    ):
        return False
    x, y = ("timestamp_ms" if field == ELAPSED else field for field in fields)
    if WORD_NUMBER in fields and words is not None:
        key = (frame_fingerprint(raw), frame_fingerprint(words))
        return _sample_on_a_word(raw, words, (x, y), key)
    x_limit, y_limit = (
        DRAWABLE_PX_LIMIT if field in POSITION_FIELDS else np.inf for field in fields
    )
    # Normalized recordings usually answer from their first sample.
    first = pd.to_numeric([raw[x].iat[0], raw[y].iat[0]], errors="coerce")
    if np.isfinite(first).all() and (np.abs(first) <= (x_limit, y_limit)).all():
        return True
    xs, ys = (pd.to_numeric(raw[c], errors="coerce") for c in (x, y))
    return bool(
        (
            np.isfinite(xs)
            & np.isfinite(ys)
            & xs.abs().le(x_limit)
            & ys.abs().le(y_limit)
        ).any()
    )
