"""The trial filters narrowing a pool, as one typed value.

`controls.read_trial_filters` returns the `TrialFilters` the filter panel last
derived for a pool: the app's, or Compare's scanpath B under the ``cmp``
prefix. Each `Filter` is one constraint the panel sets, and carries the widget
keys that set it, so clearing one filter and describing the pool read them off
the filter. Session state only: no link, settings file or cache holds it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TypedDict, assert_never

#: A reading: ``(participant_id, trial_id)``.
Reading = tuple[str, str]
#: A value a membership filter keeps: a condition's text, or a boolean
#: condition's raw value.
Value = str | bool


@dataclass(frozen=True)
class Participants:
    """Keep these readers' readings; no reading at all when ``readers`` is empty.

    The participant picker and the participant metadata table narrow together,
    to the readers both keep, in the dataset's order once the table takes part
    (``by_metadata``).
    """

    readers: tuple[str, ...]
    widget_keys: tuple[str, ...]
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
    """Keep only these readings: the ones the trial and text metadata tables
    allow. ``grains`` names the tables that narrow."""

    readings: frozenset[Reading]
    grains: tuple[str, ...]
    widget_keys: tuple[str, ...]


@dataclass(frozen=True)
class FavoritesOnly:
    """Keep the readings starred as a whole trial."""

    widget_keys: tuple[str, ...]


@dataclass(frozen=True)
class RequiredTags:
    """Keep the readings whose whole-trial tags include any of ``tags``."""

    tags: tuple[str, ...]
    widget_keys: tuple[str, ...]


@dataclass(frozen=True)
class ExcludedTags:
    """Leave out the readings whose whole-trial tags include any of ``tags``."""

    tags: tuple[str, ...]
    widget_keys: tuple[str, ...]


Filter = (
    Participants
    | Membership
    | Range
    | Readings
    | FavoritesOnly
    | RequiredTags
    | ExcludedTags
)

#: What `data.select_trials` takes: ``(participants, metadata, ranges,
#: drop_unknown)``.
SelectParams = tuple[
    list[str] | None,
    dict[str, set[Value]],
    dict[str, tuple[float, float]],
    tuple[str, ...],
]


class AnnotationKeywords(TypedDict, total=False):
    """`annotations.filter_keys`' keywords for the star and tag filters."""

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
                case Readings() | FavoritesOnly() | RequiredTags() | ExcludedTags():
                    pass
                case _:
                    assert_never(f)
        return participants, metadata, ranges, tuple(drop_unknown)

    @property
    def readings(self) -> frozenset[Reading] | None:
        """The readings the metadata tables keep; ``None`` when no table narrows."""
        kept = [f.readings for f in self.filters if isinstance(f, Readings)]
        return kept[0] if kept else None

    @property
    def annotations(self) -> AnnotationKeywords:
        """The star and tag filters that are on; empty when none is."""
        keywords = AnnotationKeywords()
        for f in self.filters:
            if isinstance(f, FavoritesOnly):
                keywords["favorites_only"] = True
            elif isinstance(f, RequiredTags):
                keywords["required_tags"] = list(f.tags)
            elif isinstance(f, ExcludedTags):
                keywords["excluded_tags"] = list(f.tags)
        return keywords
