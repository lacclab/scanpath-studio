"""The trial filters narrowing a pool, as one typed value (`TrialFilters`)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import cached_property
from typing import Literal, TypedDict, assert_never

from .data import set_digest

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
