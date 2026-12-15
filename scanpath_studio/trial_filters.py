"""The trial filters narrowing a pool, as one typed value (`TrialFilters`)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any, Literal, TypedDict, assert_never

import pandas as pd

from .annotations import Entry, Key, select_keys
from .data import (
    assign_derived,
    empty_words_frame,
    filter_frame_to_keys,
    filter_to_keys_cached,
    filter_trials,
    forget_frame_cache,
    frame_cache,
    frame_fingerprint,
    hashable_key,
    raw_gaze_in_pool,
    raw_gaze_trial_keys,
    select_trials_cached,
    set_digest,
    trial_keys,
)

#: A reading: ``(participant_id, trial_id)``.
Reading = tuple[str, str]
#: A value a membership filter keeps: a condition's text, or a boolean
#: condition's raw value.
Value = str | bool


@dataclass(frozen=True)
class Participants:
    """Keep these readers' readings; no reading at all when ``readers`` is empty.

    ``picked`` is the participant picker's own choice, ``None`` when it keeps
    everyone. With ``by_metadata`` the participant metadata table narrows the
    readers too, to the ones both keep, in the dataset's order.
    """

    readers: tuple[str, ...]
    widget_keys: tuple[str, ...]
    picked: tuple[str, ...] | None = None
    by_metadata: bool = False


@dataclass(frozen=True)
class Membership:
    """Keep the readings whose ``column`` holds one of ``allowed``: a condition
    filter, or the text picker on the text column."""

    column: str
    allowed: frozenset[Value]
    widget_keys: tuple[str, ...]


@dataclass(frozen=True)
class Range:
    """Keep the readings whose ``column`` lies in ``[low, high]``. A reading with
    no value there is kept unless ``keep_unknown`` is off."""

    column: str
    low: float
    high: float
    keep_unknown: bool
    widget_keys: tuple[str, ...]


@dataclass(frozen=True)
class Readings:
    """Keep only these readings, the ones the ``grains`` metadata tables allow."""

    readings: frozenset[Reading]
    grains: tuple[str, ...]
    widget_keys: tuple[str, ...]


@dataclass(frozen=True)
class Annotation:
    """A star or tag filter, by its `annotations.filter_keys` keyword: keep the
    readings starred as a whole trial, or keep or leave out those whose
    whole-trial tags include any of ``tags``."""

    keyword: Literal["favorites_only", "required_tags", "excluded_tags"]
    tags: tuple[str, ...]
    widget_keys: tuple[str, ...]


Filter = Participants | Membership | Range | Readings | Annotation

#: What `data.select_trials` takes: ``(participants, metadata, ranges,
#: drop_unknown)``.
SelectParams = tuple[
    list[str] | None,
    dict[str, set[Value]],
    dict[str, tuple[float, float]],
    tuple[str, ...],
]


class AnnotationKeywords(TypedDict, total=False):
    favorites_only: bool
    required_tags: list[str]
    excluded_tags: list[str]


@dataclass(frozen=True)
class TrialFilters:
    """Every filter narrowing one pool, in the panel's order; none narrows nothing."""

    filters: tuple[Filter, ...] = ()
    #: The main pool's filters as an analysis recipe replays them (its
    #: ``selection``); ``None`` for B's pool and when nothing narrows.
    recipe: Mapping[str, object] | None = field(default=None, compare=False)

    @property
    def widget_keys(self) -> list[str]:
        """The widget keys behind every filter, once each, in the panel's order."""
        return list(dict.fromkeys(k for f in self.filters for k in f.widget_keys))

    def select_params(self) -> SelectParams:
        """What `data.select_trials` takes of these filters, as plain values a
        cache key can hold."""
        participants = None
        metadata: dict[str, set[Value]] = {}
        ranges: dict[str, tuple[float, float]] = {}
        drop_unknown: list[str] = []
        for f in self.filters:
            match f:
                case Participants(readers=readers):
                    participants = list(readers)
                case Membership(column=column, allowed=allowed):
                    metadata[column] = set(allowed)
                case Range(column=column, low=low, high=high, keep_unknown=keep):
                    ranges[column] = (low, high)
                    if not keep:
                        drop_unknown.append(column)
                case Readings() | Annotation():
                    pass
                case _:
                    assert_never(f)
        return participants, metadata, ranges, tuple(drop_unknown)

    @property
    def readings(self) -> frozenset[Reading] | None:
        """The readings the metadata tables keep; ``None`` when no table narrows."""
        return next((f.readings for f in self.filters if isinstance(f, Readings)), None)

    @cached_property
    def readings_digest(self) -> str | None:
        """`data.set_digest` of `readings`, worked out once per value: the set
        can be the whole corpus, and several cache keys name it each run."""
        return None if self.readings is None else set_digest(self.readings)

    @property
    def annotations(self) -> AnnotationKeywords:
        """The star and tag filters that are on; empty when none is."""
        keywords = AnnotationKeywords()
        for f in self.filters:
            match f:
                case Annotation(keyword="favorites_only"):
                    keywords["favorites_only"] = True
                case Annotation(keyword="required_tags" | "excluded_tags" as keyword):
                    keywords[keyword] = list(f.tags)
        return keywords


#: The `frame_cache` slots the annotation filter keeps its copies of the pool in.
ANNOTATION_FILTER_SLOTS = (
    "annotation_filter_readings",
    "annotation_filter",
    "raw_gaze_annotations",
)

POOL_FILTER_SLOTS = (
    "trial_filters",
    "trial_metadata_filter",
    *ANNOTATION_FILTER_SLOTS,
    "raw_gaze_narrowed",
    "raw_gaze_pool",
)


def _narrowed_raw_gaze(
    raw_gaze: pd.DataFrame,
    filters: TrialFilters,
    *,
    by_condition: bool,
    slot: str = "raw_gaze_narrowed",
) -> pd.DataFrame:
    """The samples table narrowed by the trial filters that apply to it.

    The participant filter always, the condition filters only ``by_condition``
    (a raw-gaze-only dataset), and the trial-metadata readings. With no filter
    set it is ``raw_gaze`` itself; otherwise it is built once per filter change
    in a `frame_cache` and the same object is handed back on every rerun after
    that, rather than re-masking every sample each time. ``slot`` is the
    `frame_cache` slot the copy is kept in: scanpath B narrows its own samples
    in one of its own, so A's and B's do not evict each other."""
    participants, metadata, ranges, drop_unknown = filters.select_params()
    if not by_condition:
        metadata, ranges, drop_unknown = {}, {}, ()
    readings = filters.readings
    if raw_gaze.empty:
        forget_frame_cache(slot)
        return raw_gaze
    if participants is None and not metadata and not ranges and readings is None:
        forget_frame_cache(slot)
        return raw_gaze

    def _build() -> pd.DataFrame:
        _, narrowed = filter_trials(
            _EMPTY_WORDS,
            raw_gaze,
            participants=participants,
            metadata=metadata,
            ranges=ranges,
            drop_unknown=drop_unknown,
        )
        if readings is not None:
            narrowed = filter_frame_to_keys(narrowed, readings)
        return narrowed

    key = (
        frame_fingerprint(raw_gaze),
        hashable_key(participants),
        hashable_key(metadata),
        hashable_key(ranges),
        filters.readings_digest,
        hashable_key(drop_unknown),
    )
    return frame_cache(slot, key, _build)


#: The words frame `filter_trials` is handed beside the samples — built once.
_EMPTY_WORDS = empty_words_frame()


def _annotation_scoped(
    words_df: pd.DataFrame,
    fixations_df: pd.DataFrame,
    raw_gaze_df: pd.DataFrame,
    trial_filters: TrialFilters,
    *,
    annotations: dict[Key, Entry],
    prefix: str,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """The three tables narrowed by the annotation filters (favorites, tags).

    The raw-gaze samples table has to travel through the same annotation
    filter as words + fixations, or a sample row for an unstarred trial
    survives "⭐ Favorites only" — which would also keep the all-three-empty
    guard from ever firing, leaving the empty-pool panel unreachable.
    """
    raw_gaze_scoped = raw_gaze_df
    if trial_filters.annotations and not (
        fixations_df.empty and words_df.empty and raw_gaze_scoped.empty
    ):
        # Trials live in fixations normally; for words-only datasets the words
        # frame carries them, and for raw-gaze-only ones the samples table —
        # union all three so every frame's trials get judged by the filter.
        sample_key = frame_fingerprint(raw_gaze_df)
        sample_trials = raw_gaze_trial_keys(raw_gaze_df, cache_key=sample_key)
        # Both steps read every row of both frames, so each is kept until its
        # inputs change: a click elsewhere must not mask the corpus again.
        pool_key = (frame_fingerprint(words_df), frame_fingerprint(fixations_df))
        present_keys = frame_cache(
            prefix + "annotation_filter_readings",
            (*pool_key, sample_key),
            lambda: trial_keys(words_df) | trial_keys(fixations_df) | sample_trials,
        )
        kept = set(
            select_keys(annotations, list(present_keys), **trial_filters.annotations)
        )
        kept_digest = set_digest(kept)  # once: the set can be the whole corpus
        words_df, fixations_df = filter_to_keys_cached(
            words_df,
            fixations_df,
            kept,
            slot=prefix + "annotation_filter",
            digest=kept_digest,
        )
        if not sample_trials.issubset(kept):
            raw_gaze_scoped = frame_cache(
                prefix + "raw_gaze_annotations",
                (sample_key, kept_digest),
                lambda: filter_frame_to_keys(raw_gaze_df, kept),
            )
        else:
            # Every sample's reading is kept: no copy of the samples to hold.
            forget_frame_cache(prefix + "raw_gaze_annotations")
    else:
        # The filtered copies of the pool are not kept once the filter is off.
        for slot in ANNOTATION_FILTER_SLOTS:
            forget_frame_cache(prefix + slot)
    return words_df, fixations_df, raw_gaze_scoped


@dataclass(frozen=True, eq=False)
class FilteredPool:
    """The three tables and diagnostics for the view presenting them."""

    words: pd.DataFrame
    fixations: pd.DataFrame
    raw_gaze: pd.DataFrame
    conflicts: dict[str, Any]
    samples_outside_pool: bool


def narrow_pool(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame | None,
    filters: TrialFilters,
    *,
    annotations: dict[Key, Entry],
    slot_prefix: str = "",
) -> FilteredPool:
    """Apply conditions, metadata and annotations to the same readings on every side.

    Each side owns its annotation store and cache slots. A condition applies
    directly to samples only if they are the sole table. Otherwise the samples
    follow the decision made from the words and fixations.
    """
    selected = select_trials_cached(
        words, fixations, filters, slot=slot_prefix + "trial_filters"
    )
    assign_derived(
        (selected.words, selected.fixations),
        "filter_trials",
        (words, fixations),
        filters.select_params(),
    )
    kept_words, kept_fix = filter_to_keys_cached(
        selected.words,
        selected.fixations,
        filters.readings,
        slot=slot_prefix + "trial_metadata_filter",
        digest=filters.readings_digest,
    )
    samples = _narrowed_raw_gaze(
        raw_gaze if raw_gaze is not None else pd.DataFrame(),
        filters,
        by_condition=words.empty and fixations.empty,
        slot=slot_prefix + "raw_gaze_narrowed",
    )
    kept_words, kept_fix, samples = _annotation_scoped(
        kept_words,
        kept_fix,
        samples,
        filters,
        annotations=annotations,
        prefix=slot_prefix,
    )
    kept_samples = raw_gaze_in_pool(
        samples,
        words,
        fixations,
        kept_words,
        kept_fix,
        keep_unknown=selected.selection is None or selected.selection.keeps_unknown,
        slot=slot_prefix + "raw_gaze_pool",
    )
    return FilteredPool(
        kept_words,
        kept_fix,
        kept_samples,
        selected.conflicts,
        not samples.empty and kept_samples.empty,
    )
