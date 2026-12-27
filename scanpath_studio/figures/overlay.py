"""Check the stimuli before interpreting two readings in one coordinate system."""

from __future__ import annotations

from collections.abc import Sequence
from enum import StrEnum
from typing import cast

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from ..dataio.data import text_column
from ..dataio.metadata import trial_text_id
from ..dataio.multipart import SCREEN_ID
from .figure_fields import FigureSettings

Page = tuple[pd.DataFrame | None, pd.DataFrame | None]


class Mismatch(StrEnum):
    """The reason for an overlay warning, independent of its full sentence."""

    SCREENS = "Different screens"
    TEXTS = "Different texts"
    WORD_COUNTS = "Different word counts"
    WORDS = "Different words"
    WORD_IDS = "Different word IDs"
    POSITIONS = "Different word positions"


def identity(
    page: Page, gaze: pd.DataFrame | None = None
) -> tuple[str | None, str | None]:
    """Use the timed samples' identifiers only when the reading lacks them."""
    words, fix = (frame if frame is not None else pd.DataFrame() for frame in page)
    screen = next(
        (
            str(frame[SCREEN_ID].iloc[0])
            for frame in (words, fix)
            if SCREEN_ID in frame
            and not frame.empty
            and pd.notna(frame[SCREEN_ID].iloc[0])
        ),
        None,
    )
    text = None
    if any(text_column(frame) is not None for frame in (words, fix)):
        text = trial_text_id(fix, words)
    if gaze is not None:
        gaze_screen, gaze_text = cast(
            "tuple[str | None, str | None]",
            gaze.attrs.get("_gaze_identity", (None, None)),
        )
        return screen or gaze_screen, text or gaze_text
    return screen, text


def _different_words(
    a: pd.DataFrame, b: pd.DataFrame, *, spatial: bool
) -> Mismatch | None:
    if len(a) != len(b):
        return Mismatch.WORD_COUNTS
    if "word_id" in a and "word_id" in b:
        a, b = (frame.sort_values("word_id", kind="stable") for frame in (a, b))
    for col in ("word_id", "text"):
        if col in a and col in b:
            left, right = (
                frame[col].astype("object").reset_index(drop=True) for frame in (a, b)
            )
            if not left.where(left.notna(), None).equals(
                right.where(right.notna(), None)
            ):
                return Mismatch.WORDS if col == "text" else Mismatch.WORD_IDS
    if spatial and _positions_differ(a, b):
        return Mismatch.POSITIONS
    return None


def _positions_differ(a: pd.DataFrame, b: pd.DataFrame) -> bool:
    """A matching outer span need not mean matching drawable rectangles."""
    if ("word_rectangles" in a or "word_rectangles" in b) and all(
        {"x", "y", "width", "height"} <= set(frame.columns) for frame in (a, b)
    ):
        from ..analysis.measures import word_box_rectangles

        left, left_rows = word_box_rectangles(a)
        right, right_rows = word_box_rectangles(b)
        return not np.array_equal(left_rows, right_rows) or not np.allclose(
            left, right, rtol=0, atol=1e-6, equal_nan=True
        )
    for col in ("x", "y", "width", "height"):
        if (
            col in a
            and col in b
            and not np.allclose(
                a[col].to_numpy(dtype=float, na_value=np.nan),
                b[col].to_numpy(dtype=float, na_value=np.nan),
                rtol=0,
                atol=1e-6,
                equal_nan=True,
            )
        ):
            return True
    return False


def mismatch(
    pages: Sequence[Page],
    *,
    word_axis: bool = False,
    samples: Sequence[pd.DataFrame | None] = (),
) -> Mismatch | None:
    """Why the layers disagree, without including stimulus text or dataset IDs."""
    identities = [
        identity(page, samples[i] if i < len(samples) else None)
        for i, page in enumerate(pages)
    ]
    reason = None
    for index, label in enumerate((Mismatch.SCREENS, Mismatch.TEXTS)):
        if len({pair[index] for pair in identities if pair[index]}) > 1:
            reason = label
            break
    words = [w for w, _ in pages if w is not None and not w.empty]
    if not reason:
        for other in words[1:]:
            reason = _different_words(words[0], other, spatial=not word_axis)
            if reason:
                break
    return reason


def warning(
    pages: Sequence[Page],
    settings: FigureSettings,
    *,
    replay: bool,
    word_axis: bool = False,
    samples: Sequence[pd.DataFrame | None] = (),
) -> str | None:
    reason = mismatch(pages, word_axis=word_axis, samples=samples)
    if not reason:
        return None
    return warning_text(reason, pages, settings, replay=replay, word_axis=word_axis)


def warning_text(
    reason: Mismatch,
    pages: Sequence[Page],
    settings: FigureSettings,
    *,
    replay: bool,
    word_axis: bool,
) -> str:
    """Describe the layer sources and the consequence of a known mismatch."""
    if word_axis:
        return f"{reason} · Matching word numbers may refer to different words."
    side = (settings.compare_stimulus or "both").upper()
    if side not in tuple("ABCD"[: len(pages)]):
        side = "A" if replay else "all readings"
    sources = []
    if (settings.show_words or settings.show_word_labels) and any(
        words is not None and not words.empty and side in (letter, "all readings")
        for letter, (words, _) in zip("ABCD", pages)
    ):
        sources.append(f"Word layer from {side}")
    if settings.show_heatmap and not replay:
        # The strips share the first reading's available boxes, independently
        # of the word labels selected for the overlay.
        for letter, (words, _) in zip("ABCD", pages):
            if words is not None and not words.empty:
                sources.append(f"Heatmap boxes from {letter}")
                break
    if settings.background_image and settings.background_image.startswith("data:"):
        sources.append("Custom background")
    return " · ".join([reason, *sources, "Compare positions only."])


def caption(fig: go.Figure, note: str | None) -> None:
    """Reserve a footer outside the axes for the same caveat in saved figures."""
    if not note:
        return
    bottom = fig.layout.margin.b or 0
    fig.update_layout(margin_b=bottom + 28, height=(fig.layout.height or 450) + 28)
    fig.add_annotation(
        text=note,
        xref="paper",
        yref="paper",
        x=0.5,
        y=0,
        xanchor="center",
        yanchor="top",
        yshift=-bottom,
        font=dict(size=12, color="#78380c"),
        bgcolor="#fff3d9",
        showarrow=False,
    )
