"""The four ways to draw one or two scanpaths."""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from typing import Literal

Builder = Literal["static", "animation", "comparison"]


class Mode(StrEnum):
    STATIC = "static"
    REPLAY = "replay"
    COMPARISON = "comparison"
    CO_REPLAY = "co_replay"

    @property
    def animates(self) -> bool:
        return self in (Mode.REPLAY, Mode.CO_REPLAY)

    @property
    def compares(self) -> bool:
        return self in (Mode.COMPARISON, Mode.CO_REPLAY)

    @property
    def builder(self) -> Builder:
        if self.animates:
            return "animation"
        return "comparison" if self is Mode.COMPARISON else "static"

    @classmethod
    def from_flags(cls, *, animate: bool, compare: bool) -> Mode:
        if animate:
            return cls.CO_REPLAY if compare else cls.REPLAY
        return cls.COMPARISON if compare else cls.STATIC

    @classmethod
    def from_builder(cls, kind: str, *, second_reading: bool = False) -> Mode:
        """Decode the builder named by the public Python API."""
        match kind:
            case "static":
                return cls.STATIC
            case "comparison":
                return cls.COMPARISON
            case "animation":
                return cls.CO_REPLAY if second_reading else cls.REPLAY
            case _:
                raise ValueError(
                    f"Unknown kind {kind!r}; use 'static', 'animation' or 'comparison'."
                )

    @classmethod
    def requested(cls, state: Mapping[str, object]) -> Mode:
        """The mode the two switches request, before resolving either reading."""
        from ..shared.session_keys import SINGLE_ANIMATE, SINGLE_COMPARE_TOGGLE

        return cls.from_flags(
            animate=bool(state.get(SINGLE_ANIMATE)),
            compare=bool(state.get(SINGLE_COMPARE_TOGGLE)),
        )
