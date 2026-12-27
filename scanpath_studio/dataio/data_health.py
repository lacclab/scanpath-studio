"""Values that parsed as numbers but cannot be what they claim to be.

The load already reports cells that are not numbers at all
(`data.numeric_parse_issues`) and trial ids that merge several readings
(`data.diagnose_trial_identity`). A value can pass both and still be unusable:
a fixation lasting −40 ms, a gaze position at infinity or a million pixels
off the screen, a word box with no width. Nothing here changes or drops a row —
each check counts the rows, names the columns they came from, shows a few, and
says what the app does with them, so the researcher can decide.

Pure (no Streamlit): the 🗂️ Data page draws :func:`check_data_health` through a
cached wrapper, and `api.check_data_health` returns the same findings as a table.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any, cast

import numpy as np
import pandas as pd

from ..figures.figure_style import DRAWABLE_PX_LIMIT
from .data import DURATION_MISSING, synthesized_onset_mask
from .multipart import SCREEN_ID

#: How many offending rows a finding quotes.
EXAMPLE_ROWS = 3

#: The identity a quoted example row is shown with, when the table has it.
_EXAMPLE_KEYS = ("participant_id", "trial_id", SCREEN_ID)


@dataclass(frozen=True)
class HealthFinding:
    """One check that found rows: how many, where, and what happens to them."""

    check: str
    table: str
    title: str
    columns: tuple[str, ...]
    rows: int
    total_rows: int
    trials: int
    breakdown: dict[str, int] = field(default_factory=dict)
    examples: tuple[dict[str, Any], ...] = ()
    consequence: str = ""
    #: ``"warning"``, or ``"note"`` for what is ordinary in such data (raw-gaze
    #: samples whose only gap is a missing position: blinks, track loss; a
    #: fixations table recorded by word, with no position on any row).
    severity: str = "warning"

    def to_record(self) -> dict[str, Any]:
        """A flat row for a table (`api.check_data_health`)."""
        return {
            "table": self.table,
            "check": self.check,
            "problem": self.title,
            "columns": ", ".join(self.columns),
            "rows": self.rows,
            "of_rows": self.total_rows,
            "trials": self.trials,
            "severity": self.severity,
            "breakdown": ", ".join(f"{n:,} {k}" for k, n in self.breakdown.items()),
            "what_happens": self.consequence,
            "examples": list(self.examples),
        }

    def to_json_record(self) -> dict[str, Any]:
        """Keep missing cells and signed infinity distinguishable in a JSON report."""

        def cell(value: object) -> object:
            if pd.isna(value):
                return None
            if isinstance(value, (float, np.floating)) and np.isinf(value):
                return "Infinity" if value > 0 else "-Infinity"
            return value

        record = self.to_record()
        record["examples"] = [
            {key: cell(value) for key, value in row.items()} for row in self.examples
        ]
        return record


@dataclass(frozen=True)
class _Check:
    key: str
    table: str
    title: str
    topic: str
    columns: tuple[str, ...]
    #: ``frame → {label: mask}``; the finding's rows are their union.
    masks: Callable[[pd.DataFrame], dict[str, pd.Series]]
    consequence: str


def _number(frame: pd.DataFrame, column: str) -> pd.Series:
    return pd.to_numeric(frame[column], errors="coerce").astype(float)


def _duration_masks(frame: pd.DataFrame) -> dict[str, pd.Series]:
    duration = _number(frame, "duration_ms")
    zero = (duration == 0) & ~_cut_at_recording_end(frame, duration)
    masks = {"negative": duration < 0, "zero": zero}
    if DURATION_MISSING in frame:
        missing = frame[DURATION_MISSING].fillna(False).astype(bool)
        masks["zero"] &= ~missing
        masks["missing"] = missing
    return masks


def _cut_at_recording_end(frame: pd.DataFrame, duration: pd.Series) -> pd.Series:
    """Fixations that begin as their screen's recording ends.

    A fixation report clips each fixation to the recording period, so one that
    starts on the period's last millisecond is kept at 0 ms. It is recognised
    by its onset: no fixation of the same reading (and screen) ends after it,
    and some fixation there lasts longer than 0 ms. On a screen whose every
    duration is 0 ms the durations themselves are in doubt, so nothing there is
    recognised; nor is a fixation whose duration was blank,
    nor anything without measured onsets or reading keys.
    """
    keys = [c for c in ("participant_id", "trial_id", SCREEN_ID) if c in frame]
    if "timestamp_ms" not in frame or not {"participant_id", "trial_id"} <= set(keys):
        return pd.Series(False, index=frame.index)
    onset = _number(frame, "timestamp_ms")
    # A made-up onset (the reading order) is no clock, and a blank duration
    # loaded as 0 ms was never measured.
    measured = ~synthesized_onset_mask(frame)
    if DURATION_MISSING in frame:
        measured &= ~frame[DURATION_MISSING].fillna(False).astype(bool)
    groups = [frame[k] for k in keys]
    last_end = (
        (onset + duration.clip(lower=0)).groupby(groups, dropna=False).transform("max")
    )
    timed = (duration > 0).groupby(groups, dropna=False).transform("any")
    return measured & onset.notna() & np.isfinite(onset) & (onset >= last_end) & timed


def _timing_masks(frame: pd.DataFrame) -> dict[str, pd.Series]:
    duration, onset = _number(frame, "duration_ms"), _number(frame, "timestamp_ms")
    return {
        "infinite duration": cast("pd.Series", np.isinf(duration)),
        "infinite onset": cast("pd.Series", np.isinf(onset)),
    }


def _canvas_masks(frame: pd.DataFrame) -> dict[str, pd.Series]:
    width, height = _number(frame, "canvas_width"), _number(frame, "canvas_height")
    infinite = np.isinf(width) | np.isinf(height)
    return {
        "infinite": infinite,
        "0 or less": ((width <= 0) | (height <= 0)) & ~infinite,
    }


def _too_far(*values: pd.Series) -> pd.Series:
    """Finite, but beyond `DRAWABLE_PX_LIMIT`: on no screen, and not drawable."""
    out = pd.Series(False, index=values[0].index)
    for v in values:
        out |= (v.abs() > DRAWABLE_PX_LIMIT) & ~np.isinf(v)
    return out


def _position_masks(frame: pd.DataFrame) -> dict[str, pd.Series]:
    xs, ys = _number(frame, "x"), _number(frame, "y")
    infinite = np.isinf(xs) | np.isinf(ys)
    return {
        "infinite": infinite,
        "too far off the screen": _too_far(xs, ys) & ~infinite,
        "missing": (xs.isna() | ys.isna()) & ~infinite,
    }


def _box_masks(frame: pd.DataFrame) -> dict[str, pd.Series]:
    width, height = _number(frame, "width"), _number(frame, "height")
    xs, ys = _number(frame, "x"), _number(frame, "y")
    return {
        "width ≤ 0": width <= 0,
        "height ≤ 0": height <= 0,
        "infinite size": np.isinf(width) | np.isinf(height),
        "infinite position": np.isinf(xs) | np.isinf(ys),
        "too far off the screen": _too_far(xs, ys, width, height),
    }


#: How far a fixation may run into the next one's onset before it counts as an
#: overlap: a report that writes a fixation's end as its last sample's time
#: still puts it a millisecond past.
OVERLAP_TOLERANCE_MS = 1.0
#: The checks the Scanpath view's notice leaves out: they report only on the
#: Data page and through `check_data_health`.
REPORT_ONLY_CHECKS = frozenset({"fixation_overlap", "fixation_off_screen"})
#: How far past the screen's edge, as a share of its width or height, a
#: fixation may sit before it counts as off the screen: calibration drift
#: puts some just outside.
OFF_SCREEN_MARGIN = 0.1


def _overlap_masks(frame: pd.DataFrame) -> dict[str, pd.Series]:
    """Fixations of one reading, screen and eye, in onset order, that share
    their onset with another or end after the next one starts. Only measured
    onsets: a made-up one (the reading order) is no clock. Works by position,
    so a frame that repeats index labels is read as it is."""
    n = len(frame)
    shared, overlaps = np.zeros(n, bool), np.zeros(n, bool)
    keys = [c for c in ("participant_id", "trial_id", SCREEN_ID, "eye") if c in frame]
    if {"participant_id", "trial_id"} <= set(keys):
        onset = _number(frame, "timestamp_ms").to_numpy()
        duration = _number(frame, "duration_ms").clip(lower=0).to_numpy()
        timed = np.flatnonzero(
            ~synthesized_onset_mask(frame).to_numpy(dtype=bool) & np.isfinite(onset)
        )
        group = (
            frame[keys].iloc[timed].groupby(keys, dropna=False, sort=False).ngroup()
        ).to_numpy()
        # Sorted by group, then onset: neighbours in one group are consecutive.
        # Two stable argsorts beat one lexsort several times over on a large table.
        by_onset = np.argsort(onset[timed], kind="stable")
        rank = by_onset[np.argsort(group[by_onset], kind="stable")]
        order, gid = timed[rank], group[rank]
        start, end = onset[order], onset[order] + duration[order]
        same = gid[1:] == gid[:-1]
        tie = same & (start[1:] == start[:-1])
        late = same & ~tie & (end[:-1] - start[1:] > OVERLAP_TOLERANCE_MS)
        shared[order[1:][tie]] = True
        shared[order[:-1][tie]] = True
        overlaps[order[:-1][late]] = True
        overlaps &= ~shared
    return {
        "shares its onset": pd.Series(shared, index=frame.index),
        "overlaps the next fixation": pd.Series(overlaps, index=frame.index),
    }


def _off_screen_masks(frame: pd.DataFrame) -> dict[str, pd.Series]:
    """Finite fixations beyond `OFF_SCREEN_MARGIN` of their usable screen;
    one too far to draw at all is `_position_masks`' to report."""
    xs, ys = _number(frame, "x"), _number(frame, "y")
    width, height = _number(frame, "canvas_width"), _number(frame, "canvas_height")
    usable = np.isfinite(width) & np.isfinite(height) & (width > 0) & (height > 0)
    drawable = np.isfinite(xs) & np.isfinite(ys) & ~_too_far(xs, ys)
    dx, dy = width * OFF_SCREEN_MARGIN, height * OFF_SCREEN_MARGIN
    outside = (xs < -dx) | (xs > width + dx) | (ys < -dy) | (ys > height + dy)
    return {"off the screen": usable & drawable & outside}


#: What a per-screen screen size the figure cannot use does, on either table.
_CANVAS_CONSEQUENCE = (
    "These rows stay in your tables and exports. Each screen needs "
    "consistent, finite, positive dimensions. If its size is invalid or "
    "inconsistent, the figure uses Recording setup instead. The API and CLI "
    "use the supplied screen size, or estimate one from the data."
)


#: The checks, in the order they are reported. Each consequence is what the
#: app does with those rows: none of them is removed from a table.
CHECKS: tuple[_Check, ...] = (
    _Check(
        "fixation_duration",
        "fixations",
        "Fixations lasting 0 ms or less",
        "fixation durations",
        ("duration_ms",),
        _duration_masks,
        (
            "These rows stay in your tables and exports. Their durations, including"
            " negative values, are included in totals such as reading time and dwell "
            "time. The plot uses the smallest marker size for them. Blank or "
            "unreadable durations also load as 0 ms. A 0 ms fixation that starts "
            "as its screen's recording ends is not counted: the fixation report "
            "cuts it short there."
        ),
    ),
    _Check(
        "fixation_timing",
        "fixations",
        "Fixations with an infinite duration or onset",
        "fixation timing",
        ("duration_ms", "timestamp_ms"),
        _timing_masks,
        "They stay in every table and export. An infinite duration makes every "
        "sum it enters infinite (reading time, dwell). The figure draws it at the "
        "smallest marker size and the replay counts it as 0 ms. A fixation with "
        "an infinite onset is drawn last, and its trial's replay is timed by "
        "fixation durations instead of onsets.",
    ),
    _Check(
        "fixation_position",
        "fixations",
        "Fixations with no usable position",
        "fixation positions",
        ("x", "y"),
        _position_masks,
        "They stay in every table and export. The plot leaves out their markers "
        "and the saccades to and from them. A position is missing when neither "
        "the data nor the fixated word's box gives one, and too far off the "
        "screen when it is beyond a million pixels.",
    ),
    _Check(
        "raw_gaze_position",
        "raw_gaze",
        "Raw-gaze samples with no usable position",
        "gaze sample positions",
        ("x", "y"),
        _position_masks,
        "Their timestamps and other recorded fields stay in the table and its "
        "export. A sample needs both coordinates to appear on the spatial plot. "
        "Missing positions are common during blinks or tracking loss.",
    ),
    _Check(
        "fixation_overlap",
        "fixations",
        "Fixations that overlap in time",
        "fixation timing",
        ("duration_ms", "timestamp_ms"),
        _overlap_masks,
        "They stay in every table and export, and their durations count in "
        "every total. The plot and replay order fixations by onset, so two that "
        "share one are drawn in no fixed order. Fixations of different eyes are "
        "compared only when there is no eye column. Overlapping fixations often "
        "mean both eyes were reported, or a fixation report was joined twice.",
    ),
    _Check(
        "fixation_off_screen",
        "fixations",
        "Fixations off the screen",
        "fixation positions",
        ("x", "y", "canvas_width", "canvas_height"),
        _off_screen_masks,
        "They stay in every table and export. The figure's default full-screen "
        "view leaves them outside the drawn area; cropping the view to the data "
        "shows them. Where word ids come from positions, one that lands in no "
        "word box counts toward no word. Off the screen means more than a tenth "
        "of the screen's width or height past its edge, checked only where the "
        "fixations carry their screen's size.",
    ),
    _Check(
        "word_box_size",
        "words",
        "Word boxes with no area or no usable position",
        "word boxes",
        ("x", "y", "width", "height"),
        _box_masks,
        "They stay in every table and export. A box with no area contains no "
        "fixation, so a fixation reaches that word only through a word id in the "
        "data. The box draws as a line or not at all. A box with an infinite "
        "size or position, or one beyond a million pixels, is left out of the "
        "figure.",
    ),
    _Check(
        "word_canvas",
        "words",
        "Word rows with an unusable screen size",
        "screen dimensions",
        ("canvas_width", "canvas_height"),
        _canvas_masks,
        _CANVAS_CONSEQUENCE,
    ),
    _Check(
        "fixation_canvas",
        "fixations",
        "Fixations with an unusable screen size",
        "screen dimensions",
        ("canvas_width", "canvas_height"),
        _canvas_masks,
        _CANVAS_CONSEQUENCE,
    ),
)


def _examples(
    frame: pd.DataFrame, mask: pd.Series, columns: Iterable[str], n: int
) -> tuple[Any, ...]:
    keys = [c for c in _EXAMPLE_KEYS if c in frame.columns]
    shown = frame.loc[mask, [*keys, *columns]].head(n)
    return tuple(shown.to_dict("records"))


def affected_rows(frame: pd.DataFrame, finding: HealthFinding) -> pd.DataFrame:
    """All affected rows of one check, using the same predicates as its totals."""
    check = next((c for c in CHECKS if c.key == finding.check), None)
    if check is None or not set(check.columns) <= set(frame):
        return frame.iloc[:0]
    masks = check.masks(frame).values()
    any_mask = cast("Callable[[list[np.ndarray]], np.ndarray]", np.logical_or.reduce)
    selected = any_mask([m.fillna(False).to_numpy(dtype=bool) for m in masks])
    columns = dict.fromkeys(
        (*_EXAMPLE_KEYS, "source_file", "fixation_id", "word_id", *check.columns)
    )
    return frame.loc[selected, [c for c in columns if c in frame]].reset_index(
        drop=True
    )


def applicable_checks(frames: dict[str, Any]) -> list[_Check]:
    """Checks for which the dataset supplies rows and all required columns."""
    return [
        check
        for check in CHECKS
        if (frame := frames.get(check.table)) is not None
        and not frame.empty
        and all(column in frame for column in check.columns)
    ]


def check_data_health(
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    raw_gaze: pd.DataFrame | None = None,
    *,
    examples: int = EXAMPLE_ROWS,
) -> list[HealthFinding]:
    """Run every check on the normalized tables; return the ones that found rows.

    Reads the canonical columns (``duration_ms``, ``x``/``y``, ``width``/
    ``height``) and changes nothing. A table without a check's columns is not
    checked. Each finding names its rows, the trials they fall in (by
    participant and trial), a breakdown by kind, ``examples`` rows with their
    identity, and what the app does with them.
    """
    frames = {"words": words, "fixations": fixations, "raw_gaze": raw_gaze}
    findings: list[HealthFinding] = []
    for check in applicable_checks(frames):
        frame = frames[check.table]
        assert frame is not None  # applicable_checks keeps only tables given
        masks = {k: m.fillna(False) for k, m in check.masks(frame).items()}
        union = pd.Series(False, index=frame.index)
        for mask in masks.values():
            union |= mask
        rows = int(union.sum())
        if not rows:
            continue
        trial_keys = [c for c in ("participant_id", "trial_id") if c in frame.columns]
        trials = (
            len(frame.loc[union, trial_keys].drop_duplicates()) if trial_keys else 0
        )
        breakdown = {k: int(m.sum()) for k, m in masks.items() if m.any()}
        ordinary = _ordinary_gap(check.key, breakdown, len(frame), words)
        findings.append(
            HealthFinding(
                check=check.key,
                table=check.table,
                title=check.title,
                columns=check.columns,
                rows=rows,
                total_rows=len(frame),
                trials=trials,
                breakdown=breakdown,
                examples=_examples(frame, union, check.columns, examples),
                consequence=check.consequence,
                severity="note" if ordinary else "warning",
            )
        )
    return findings


def _ordinary_gap(
    check: str, breakdown: dict[str, int], total: int, words: pd.DataFrame | None
) -> bool:
    """Whether a position finding is ordinary for such data, not a fault.

    Raw-gaze samples whose only gap is a missing position are blinks and track
    loss. A fixations table where no row has a position and no Words table
    gives one was recorded by word, not by pixel: the corpus has no positions,
    and the reading charts draw it without them.
    """
    if set(breakdown) != {"missing"}:
        return False
    if check == "raw_gaze_position":
        return True
    no_boxes = words is None or words.empty
    return check == "fixation_position" and no_boxes and breakdown["missing"] == total


def findings_frame(findings: list[HealthFinding]) -> pd.DataFrame:
    """The findings as one row each (empty, with the columns, when none)."""
    columns = list(HealthFinding("", "", "", (), 0, 0, 0).to_record())
    return pd.DataFrame([f.to_record() for f in findings], columns=columns)
