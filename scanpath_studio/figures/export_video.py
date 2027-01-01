"""One reading's replay video in an export bundle, as GIF or MP4.

`export` slices the reading, resolves its settings and owns the browser; this
module builds the replay those settings describe and says in words why a
reading has none. The clip itself is `animation_export.export_animation`'s, the
one the app's **Export** → **Current figure** writes.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pandas as pd

from ..analysis.measures import missing_onsets_text
from ..dataio.data import in_fixation_order
from .animation_export import (
    ClipSettingsError,
    export_animation,
    served_to_other_machines,
)
from .export_status import SettingsFailure
from .plots import (
    MissingOnsetsError,
    add_illustration_label,
    animation_clip_frame_ms,
    discard_flagged_fixations,
    make_scanpath_animation,
)
from .replay_frames import timed_samples

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

    import plotly.graph_objects as go

    from .animation_export import DrawFrame, ProgressCallback
    from .figure_fields import FigureSettings


#: How long the videos of one bundle may take on a server other people use, by
#: `estimated_seconds`: a bundle holds the server's drawing browser until it is
#: done, and their exports wait for it.
SHARED_SERVER_MINUTES = 15


def bundle_minutes_limit() -> int | None:
    """How many minutes the videos of one bundle may take here, ``None`` for any
    number: on one's own computer nobody else waits."""
    return SHARED_SERVER_MINUTES if served_to_other_machines() else None


def estimated_seconds(frames: int, formats: Collection[str], scale: float) -> float:
    """Roughly how long a bundle takes to draw ``frames`` images for each of
    ``formats``. The time grows with the image's pixels, and a GIF also needs its
    colors reduced."""
    pixels = scale**2
    each = {"mp4": 0.07 + 0.05 * pixels, "gif": 0.07 + 0.09 * pixels}
    return frames * sum(each[fmt] for fmt in formats)


def build_replay(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame,
    settings: FigureSettings,
    reasons: Sequence[str],
) -> go.Figure:
    """The replay of one reading, with its Illustration label.

    Raises :class:`SettingsFailure` for a reading these settings can't replay:
    it would fail the same way on a second try."""
    samples = timed_samples(raw_gaze) if settings.show_raw_gaze else None
    if fixations.empty and samples is None:
        raise SettingsFailure("There are no fixations to replay here.")
    if samples is None and not _follows_fixations(settings, spotlight=True):
        raise SettingsFailure(
            "Fixations and saccades are both hidden, so there is nothing to replay."
        )
    try:
        fig = make_scanpath_animation(
            words,
            fixations,
            settings=settings,
            compact=True,
            raw_gaze=samples,
        )
    except MissingOnsetsError as exc:
        raise SettingsFailure(
            f"{exc.reason} To replay them at estimated start times, open this trial, "
            "turn on Playback and Estimate missing (estimate_onsets in code), and "
            "export again."
        ) from exc
    except ValueError as exc:
        raise SettingsFailure(str(exc)) from exc
    if animation_clip_frame_ms(fig) is None:
        raise SettingsFailure(
            "The recorded times here span no time, so there is nothing to replay."
        )
    return add_illustration_label(fig, reasons, text=settings.illustration_text)


def _follows_fixations(settings: FigureSettings, *, spotlight: bool) -> bool:
    """Whether the replay shows the fixations in any way: their marks, the
    saccades, the outline of the word being read or, where ``spotlight`` says it
    follows them and not the gaze samples, the spotlight."""
    outlines_word = (
        settings.highlight_current_word
        and settings.show_text
        and not settings.redact_text
    )
    return (
        settings.show_fixations
        or settings.show_saccades
        or (spotlight and settings.gaze_spotlight)
        or outlines_word
    )


def estimated_times_note(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame,
    settings: FigureSettings,
) -> str:
    """What the replay of ``fixations`` estimates, for the bundle's inventory;
    ``""`` when every start time it uses was recorded."""
    if fixations.empty or not settings.estimate_onsets:
        return ""
    samples = timed_samples(raw_gaze) if settings.show_raw_gaze else None
    if not _follows_fixations(settings, spotlight=samples is None):
        return ""
    # A hidden fixation is not replayed, so its start time is not estimated.
    played = discard_flagged_fixations(fixations, words, settings.fixation_flags)
    missing = missing_onsets_text([in_fixation_order(played)])
    return f"{missing}, so this video plays estimated ones" if missing else ""


def render_video(
    fig: go.Figure,
    fmt: str,
    *,
    scale: float,
    max_frames: int | None,
    draw: DrawFrame,
    on_frame: ProgressCallback,
) -> bytes:
    """``fig``'s clip, drawn with the bundle's own browser."""
    try:
        return export_animation(
            fig,
            fmt=fmt,
            scale=scale,
            max_frames=max_frames,
            progress_callback=on_frame,
            draw=draw,
        )
    except ClipSettingsError as exc:
        raise SettingsFailure(str(exc)) from exc
