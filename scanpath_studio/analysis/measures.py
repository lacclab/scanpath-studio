"""Compute reading measures from fixations and word bounding boxes.

Definitions follow standard reading-research conventions (Rayner 1998;
Inhoff & Radach 1998). All measures are per (participant, trial[, screen],
word). When a column already exists on the words dataframe (e.g. pre-aggregated
EyeLink IA metrics) it is preserved; we only compute values that are not
present.

Canonical output columns added to words:
- first_fixation_duration_ms  — FFD: duration of the first fixation on this word
- first_pass_gaze_duration_ms — FPRT / gaze duration (the word's first run)
- regression_path_duration_ms — RPD / go-past time
- total_fixation_duration_ms  — TFD / dwell
- n_fixations                 — fixation count
- first_pass_skip_flag        — True if no first-pass fixation
- total_skip_flag             — True if never fixated, in any pass
- regression_in_flag          — True if any later fixation returned here
- regression_out_flag         — True if a first-pass regression left this word
- first_fix_x, first_fix_y    — landing position of the first fixation on the word

The fixations dataframe is also enriched with:
- word_id            — the data's own when it has one, else bbox containment
- saccade_amplitude  — pixel distance from the previous fixation in the trial.
                       Always pixels: EyeLink's degree-valued
                       NEXT_SAC_AMPLITUDE / PREVIOUS_SAC_AMPLITUDE keep their
                       own `*_deg` names rather than sharing this one.
- progression        — 1 if the next fixation moves to a later word, -1 if earlier, 0 otherwise
- is_regression      — True if this fixation lands on a word earlier than the
                       running maximum word reached in the trial
"""

from __future__ import annotations

import itertools
import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any, cast

import numpy as np
import pandas as pd

from ..dataio.data_fields import TOTAL_SKIP, UNFIXATED_BLANK_MEASURES
from ..dataio.multipart import grouping_columns

#: How many points `assign_word_ids_single` tests against the boxes at once: a
#: reading's gaze samples can be hundreds of thousands.
_POINTS_PER_BLOCK = 20_000


def assign_word_ids_single(
    fix_chunk: pd.DataFrame,
    word_chunk: pd.DataFrame,
) -> np.ndarray:
    """Vectorized fixation→word_id assignment for a single trial's frames.

    Tests every fixation in ``fix_chunk`` against every word box in
    ``word_chunk`` (no participant/trial grouping — the caller is responsible
    for slicing to one trial, or for passing frames whose ids deliberately
    don't match, as the model scanpaths do). A fixation outside every box gets
    NaN: there is no snapping to a nearby word.

    Returns a float array aligned to ``fix_chunk`` rows (NaN = out of text).
    """
    bounds, owners = word_box_rectangles(word_chunk)
    wids = word_chunk["word_id"].to_numpy()[owners]

    fx = pd.to_numeric(fix_chunk["x"], errors="coerce").to_numpy(dtype=float)
    fy = pd.to_numeric(fix_chunk["y"], errors="coerce").to_numpy(dtype=float)

    word_idx = np.full(len(fx), -1)
    for start in range(0, len(fx), _POINTS_PER_BLOCK):
        block = slice(start, start + _POINTS_PER_BLOCK)
        in_box = word_box_contains(fx[block, None], fy[block, None], bounds)
        word_idx[block] = np.where(in_box.any(axis=1), in_box.argmax(axis=1), -1)
    return np.where(word_idx >= 0, wids[np.clip(word_idx, 0, None)], np.nan)


# --- Tiling layouts: boxes that carry the following space --------------------
# Interest areas are defined by the *experiment*, not by the tracker — EyeLink
# Data Viewer just measures against whatever rectangles the IAS file gives it —
# and a stimulus generator that tiles a monospaced line hands every box the
# whole following inter-word space as trailing padding. On the bundled demo
# every box is exactly ``(n_chars + 1) × advance`` px wide, so the inter-word
# space is part of a word's box, and a fixation on it belongs to that word, as
# it does in EyeLink's own reports.
#
# **The boxes are used exactly as the experiment defined them.** Pulling every
# tiling boundary back half a space, to the middle of the whitespace,
# reassigns fixations relative to EyeLink's own
# interest-area assignment, which is the one the corpus' IA_* measures were
# computed from: a reading measure has to be computed against the interest
# areas the study reported.
#
# What the layout's shape is still needed for is *inside* a word. A tiling box
# is one advance wider than its glyph run, so `word_char_advance` divides by
# ``len(text) + 1`` there, and `word_glyph_span` says where the letters start,
# for landing positions — assumed to be the box's left edge. (OneStop's own
# screens centre each box on its word, half a space either side, so the drawn
# word label sits at the box centre.) `word_box_space_px` only
# reports a padding width when the layout really looks like "tiling boxes with
# one trailing space"; glyph-tight AOIs (PoTeC, MultiplEYE) read 0.0.
_TILING_GAP_TOL_PX = 1.0
# Box widths are integers in the exports, so `(n_chars + 1) × advance` is only
# met to within a pixel of rounding; and a stray token (a stripped-out glyph, a
# joined punctuation mark) shouldn't disqualify an otherwise regular layout.
_ADVANCE_RESIDUAL_TOL_PX = 1.5
_ADVANCE_MIN_AGREEMENT = 0.95


def _sample_trial_words(words: pd.DataFrame) -> pd.DataFrame:
    """One trial's words — the layout is a property of the corpus, not a trial.

    Necessary as well as cheap: every trial is drawn at the same screen
    positions, so clustering lines across a whole corpus would merge different
    trials' words into one "line" and read their interleaved x as gaps.
    """
    keys = grouping_columns(words)
    if not keys:
        return words
    first = words[keys].iloc[0]
    mask = pd.Series(True, index=words.index)
    for key in keys:
        mask &= words[key] == first[key]
    return words[mask]


def word_box_space_px(words: pd.DataFrame) -> float:
    """Width of the trailing inter-word padding baked into each box, or ``0.0``.

    Non-zero only for a monospaced, *tiling* layout whose boxes are consistently
    ``(n_chars + 1)`` advances wide — the shape that carries the whole space as
    trailing padding. Anything else (glyph-tight AOIs, proportional fonts,
    missing text) reports 0.0, i.e. "every box is its glyph run".

    It never moves a box edge: it only tells the within-word accessors
    — :func:`word_char_advance` and :func:`word_glyph_span` — how many character
    cells a box holds.
    """
    needed = {"x", "width", "text"}
    if words is None or words.empty or not needed <= set(words.columns):
        return 0.0
    sample = _sample_trial_words(words)
    x = pd.to_numeric(sample["x"], errors="coerce")
    width = pd.to_numeric(sample["width"], errors="coerce")
    chars = sample["text"].astype(str).str.len()
    ok = x.notna() & width.notna() & (chars > 0) & (width > 0)
    if ok.sum() < 3:
        return 0.0
    # One advance per character plus exactly one for the trailing space.
    advance = float((width[ok] / (chars[ok] + 1)).median())
    if advance <= 0:
        return 0.0
    residual = (width[ok] - (chars[ok] + 1) * advance).abs()
    if (residual <= _ADVANCE_RESIDUAL_TOL_PX).mean() < _ADVANCE_MIN_AGREEMENT:
        return 0.0  # not monospaced-with-one-trailing-space
    # And the boxes must actually tile: a layout with real gaps is glyph-tight,
    # so its boundaries already sit in the whitespace.
    lines = cluster_word_lines(sample)
    for _, line_words in sample[ok].groupby(lines[ok], sort=False):
        ordered = line_words.sort_values("x")
        if len(ordered) < 2:
            continue
        left = pd.to_numeric(ordered["x"], errors="coerce").to_numpy()
        right = left + pd.to_numeric(ordered["width"], errors="coerce").to_numpy()
        gaps = left[1:] - right[:-1]
        if len(gaps) and np.nanmax(np.abs(gaps)) > _TILING_GAP_TOL_PX:
            return 0.0
    return advance


def word_box_bounds(
    words: pd.DataFrame,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """``(x0, y0, x1, y1)`` interest-area edges, exactly as the data defines them.

    **The** accessor for word-box geometry: anything that tests a point against a
    box or draws one goes through here — fixation→word assignment, the in-text
    flag, the drawn outlines, the word heatmaps, the critical-span frame, drift
    correction and the model scanpaths — so there is one definition of where a
    word's interest area is. It is ``x .. x + width`` by ``y .. y + height``,
    the experiment's own rectangles. On a tiling corpus that includes
    the space after the word, which is what EyeLink's reports assume.

    Pure: it reads ``x``/``y``/``width``/``height`` and returns arrays.

    **Not** the frame for a position *inside* a word: a tiling box's right-hand
    cell is a space, so letters are counted from ``x`` in
    :func:`word_char_advance` units, and :func:`word_glyph_span` says where the
    glyphs are.
    """
    if words is None or words.empty:
        # A column-less empty frame is a legitimate "no words" input.
        empty = np.empty(0, dtype=float)
        return empty, empty.copy(), empty.copy(), empty.copy()
    x = pd.to_numeric(words["x"], errors="coerce").to_numpy(dtype=float)
    y = pd.to_numeric(words["y"], errors="coerce").to_numpy(dtype=float)
    w = pd.to_numeric(words["width"], errors="coerce").to_numpy(dtype=float)
    h = pd.to_numeric(words["height"], errors="coerce").to_numpy(dtype=float)
    return x, y, x + w, y + h


def _is_rectangle_list(value: object) -> bool:
    return isinstance(value, str) and bool(value)


def word_box_rectangles(
    words: pd.DataFrame,
) -> tuple[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray], np.ndarray]:
    """Flatten disjoint rectangles and return their zero-based word row positions.

    Character groups with a gap or a line break carry their actual rectangles
    alongside the enclosing word box. Ordinary tables need no expansion.
    """
    bounds = word_box_bounds(words)
    positions = np.arange(len(bounds[0]))
    if words is None or "word_rectangles" not in words or words.empty:
        return bounds, positions
    # Character tables give almost every word an empty value here, so skip
    # the per-row loop unless some word really has several rectangles.
    listed = words["word_rectangles"].dropna()
    if not listed.map(_is_rectangle_list).any():
        return bounds, positions
    parts = np.column_stack(bounds)
    expanded: list[np.ndarray] = []
    counts = np.ones(len(positions), dtype=int)
    for index, value in enumerate(words["word_rectangles"]):
        row = parts[index : index + 1]
        if isinstance(value, str) and value:
            try:
                boxes = np.asarray(json.loads(value), dtype=float)
            except (ValueError, TypeError, OverflowError, RecursionError):
                boxes = np.empty((0, 4))
            if (
                boxes.ndim == 2
                and boxes.shape[1] == 4
                and len(boxes)
                and np.isfinite(boxes).all()
                and (boxes[:, 2:] > boxes[:, :2]).all()
                and np.allclose(boxes[:, :2].min(axis=0), row[0, :2], rtol=0)
                and np.allclose(boxes[:, 2:].max(axis=0), row[0, 2:], rtol=0)
            ):
                row = boxes
        expanded.append(row)
        counts[index] = len(row)
    x0, y0, x1, y1 = np.concatenate(expanded).T
    return (x0, y0, x1, y1), np.repeat(positions, counts)


def word_box_contains(
    px: np.ndarray,
    py: np.ndarray,
    bounds: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray],
) -> np.ndarray:
    """Is each point inside each box? **The** containment rule, broadcasting.

    Half-open — ``x0 <= x < x1`` and ``y0 <= y < y1`` — so a box ``width`` px
    wide holds exactly ``width`` pixel columns, and a point on the edge two
    tiling boxes share belongs to the box that *starts* there: the word to the
    right, the line below.
    Assignment, the out-of-text flag and the word heatmap all test with this,
    so a fixation is counted towards exactly one word.
    """
    x0, y0, x1, y1 = bounds
    return (px >= x0) & (px < x1) & (py >= y0) & (py < y1)


def word_char_advance(
    words: pd.DataFrame,
    *,
    layout: pd.DataFrame | None = None,
    chars: np.ndarray | None = None,
) -> np.ndarray:
    """Width of one character in each word, in px — the *within-word* scale.

    **The** accessor for anything that measures a position *inside* a word in
    letters (initial landing position, a saccade's launch/landing letter), the
    way :func:`word_box_bounds` is the accessor for the boundary between words.

    ``width / len(text)`` is wrong on a tiling corpus: it divides a box that is
    ``len(text) + 1`` advances wide by ``len(text)``, so every letter would read
    ~``(n+1)/n`` too wide and every landing position that far into the word.
    :func:`word_box_space_px`'s detection sets the denominator instead —
    ``width / (len(text) + 1)`` for a tiling layout, ``width / len(text)`` for
    a glyph-tight one.

    The *origin* of a within-word position is the word's ``x``, which on every
    layout this app recognises is both where the box starts and where the first
    glyph does. On a tiling box the last cell, ``[x + n × advance, x + width)``,
    is the space after the word — letter ``n + 1`` of the interest area.

    Pass ``layout`` — the full trial — when ``words`` is a *subset* (a
    highlighted span, one word): tiling is a property of the whole line, and a
    subset's holes read as glyph-tight gaps.

    ``chars`` lets a caller that already counted the characters hand them in —
    ``.astype(str).str.len()`` is a Python-level pass over the frame, and
    :func:`word_glyph_span` needs the same counts for the glyph run.
    """
    if words is None or words.empty or not {"width", "text"} <= set(words.columns):
        # NaN, never `np.empty` — that returns *uninitialized* floats, and a
        # garbage positive one passes the `isfinite and > 0` guard at the call
        # site and lands a silently wrong landing position in a cached frame.
        return np.full(0 if words is None else len(words), np.nan, dtype=float)
    width = pd.to_numeric(words["width"], errors="coerce").to_numpy(dtype=float)
    counts = word_char_counts(words) if chars is None else chars
    padded = word_box_space_px(words if layout is None else layout) > 0
    return width / (counts + (1.0 if padded else 0.0))


def word_char_counts(words: pd.DataFrame) -> np.ndarray:
    """Characters per word, floor 1 — the companion of :func:`word_char_advance`."""
    return words["text"].astype(str).str.len().clip(lower=1).to_numpy(dtype=float)


def word_glyph_span(
    words: pd.DataFrame, *, layout: pd.DataFrame | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """``(start, run)`` — where each word's glyphs begin, and how wide they are.

    Not an interest area: ``agg.landing_positions`` measures a landing (and
    mirrors an RTL one) across it. On a glyph-tight layout the run is the whole
    box; on a tiling one it is ``len(text)`` :func:`word_char_advance` units,
    one advance short of the box, whose last cell is the space after the word.
    It assumes the glyphs start at ``x``. OneStop's experiment screens instead
    centre each tiling box on its word (half a space either side), which is
    why the drawn word label is centred in the box rather than placed on this
    run.

    Falls back to the box ``width`` for a frame with no ``text`` column, where
    there are no letters to count. ``layout`` is as for
    :func:`word_char_advance`.
    """
    if words is None or words.empty:
        empty = np.empty(0, dtype=float)
        return empty, empty.copy()
    start = pd.to_numeric(words["x"], errors="coerce").to_numpy(dtype=float)
    width = pd.to_numeric(words["width"], errors="coerce").to_numpy(dtype=float)
    if "text" not in words.columns:
        return start, width
    chars = word_char_counts(words)
    run = word_char_advance(words, layout=layout, chars=chars) * chars
    return start, np.where(np.isfinite(run) & (run > 0), run, width)


def total_fixation_ms(frame: pd.DataFrame) -> float:
    """Sum the selected durations only when every fixation contributed a time."""
    if frame.empty:
        return 0.0
    if "duration_ms" not in frame:
        return np.nan
    values = pd.to_numeric(frame["duration_ms"], errors="coerce").to_numpy(
        dtype=float, na_value=np.nan
    )
    total = float(values.sum())
    return total if np.isfinite(total) else np.nan


def _order_column(frame: pd.DataFrame) -> list[str]:
    """Use the normalized event order for incomplete clocks."""
    if "timestamp_ms" not in frame:
        return []
    if "order_in_trial" in frame and frame["timestamp_ms"].isna().any():
        return ["order_in_trial"]
    return ["timestamp_ms"]


def needs_word_assignment(fixations: pd.DataFrame) -> pd.Series:
    """A mapped blank is an explicit answer, even in an entirely blank column."""
    from ..dataio.data import FIX_WORD_ID_MAPPED

    if "word_id" not in fixations:
        return pd.Series(True, index=fixations.index)
    missing = fixations["word_id"].isna()
    if FIX_WORD_ID_MAPPED in fixations:
        return missing & ~fixations[FIX_WORD_ID_MAPPED].fillna(False).astype(bool)
    # A public table can carry an explicitly unassigned column, including
    # a column in which every fixation was left unassigned.
    return pd.Series(False, index=fixations.index)


def assign_fixations_to_words(
    fixations: pd.DataFrame,
    words: pd.DataFrame,
    *,
    overwrite: bool = False,
) -> pd.DataFrame:
    """Give each fixation the word it belongs to.

    When the fixations carry a ``word_id`` (the user mapped one, e.g. EyeLink's
    ``CURRENT_FIX_INTEREST_AREA_ID``), it is used exactly as given — a blank
    stays blank, since the data's own "no word" is an answer, not a gap. With
    the ``FIX_WORD_ID_MAPPED`` column, only the blanks it marks True are such
    answers; a blank marked False or left blank there (an id normalization set
    aside) is placed from geometry. Without that column, only a frame without
    a word ID column (or ``overwrite=True``) is assigned from geometry: the word
    box the fixation falls in, else NaN.

    Box edges come from :func:`word_box_bounds` — the experiment's own
    rectangles — so on a tiling corpus a fixation on the space after a
    word is credited to that word, exactly as EyeLink's interest-area report
    credits it.
    """
    if fixations.empty or words.empty:
        return fixations

    # Rows are written by label, and a caller's table can repeat its labels.
    out = fixations.copy()
    out.index = pd.RangeIndex(len(out))
    need_idx = (
        pd.Series(True, index=out.index) if overwrite else needs_word_assignment(out)
    )
    if "word_id" not in out.columns or overwrite:
        out["word_id"] = np.nan

    if not need_idx.any():
        out.index = fixations.index
        return out

    # Per (participant, trial), do a fast vectorized box-test against that
    # trial's words.
    keys = grouping_columns(out)
    if keys != grouping_columns(words):
        raise ValueError(
            "Screen ID is set in only one table; set it in both or neither."
        )
    groups = out[need_idx].groupby(keys, sort=False)
    word_groups = words.groupby(keys, sort=False)

    assignments = pd.Series(np.nan, index=out.index[need_idx], dtype=float)
    for group_key, fix_chunk in groups:
        lookup_key = group_key if len(keys) > 1 else group_key[0]
        try:
            wchunk = word_groups.get_group(lookup_key)
        except KeyError:
            continue
        if wchunk.empty:
            continue
        assignments.loc[fix_chunk.index] = assign_word_ids_single(fix_chunk, wchunk)

    out.loc[need_idx, "word_id"] = assignments
    out.index = fixations.index
    return out


#: The columns `materialize_runs` numbers.
RUN_COLUMNS = (
    "run",
    "linerun",
    "word_runid",
    "word_run",
    "word_run_fix",
    "nrun",
    "reread",
)


def word_visits(word: pd.Series) -> pd.Series:
    """Number each fixation's visit to its word, in the order given: a visit
    is an unbroken stretch of fixations on one word, and a fixation outside
    every word (a blank ``word``) ends the visit and is one of its own.

    The per-word runs (`materialize_runs`), the first-run times
    (`compute_per_word_measures`) and the trial summary's first-pass and
    rereading times all split a reading at these boundaries."""
    word = pd.to_numeric(word, errors="coerce").astype("float64")
    return (word.ne(word.shift()) | word.isna()).cumsum()


def materialize_runs(fixations: pd.DataFrame) -> pd.DataFrame:
    """Add trial run, line run, and per-word visit/pass columns."""
    if fixations.empty:
        return fixations.copy()
    derived = RUN_COLUMNS
    out = fixations.drop(columns=[c for c in derived if c in fixations]).copy()
    if "word_id" not in out:
        out["word_id"] = pd.Series(pd.NA, index=out.index, dtype="Float64")
    excluded = out.get("excluded", pd.Series(False, index=out.index)).fillna(False)
    active = out.loc[~excluded.astype(bool)].copy()
    for column in derived:
        out[column] = pd.NA
    if active.empty:
        return out.sort_index()
    keys = grouping_columns(active)
    order_cols = keys + _order_column(out)
    active = active.sort_values(order_cols, kind="stable")
    group = active.groupby(keys, sort=False, dropna=False) if keys else [((), active)]
    pieces = []
    for _, chunk in group:
        chunk = chunk.copy()
        word = pd.to_numeric(
            chunk.get("word_id", pd.Series(pd.NA, index=chunk.index)),
            errors="coerce",
        )
        line_source = (
            chunk["line_id"]
            if "line_id" in chunk
            else chunk.get("line_idx", pd.Series(pd.NA, index=chunk.index))
        )
        line = pd.to_numeric(line_source, errors="coerce")
        chunk["run"] = (word.diff().fillna(0) < 0).cumsum().astype("Int64") + 1
        chunk["linerun"] = (
            (line.ne(line.shift()) & line.notna()).cumsum().astype("Int64")
        )
        chunk["word_runid"] = word_visits(word).astype("Int64")
        valid = chunk[word.notna()].copy()
        if not valid.empty:
            visits = valid[["word_id", "word_runid"]].drop_duplicates()
            visits["word_run"] = visits.groupby("word_id", sort=False).cumcount() + 1
            lookup = visits.set_index(["word_id", "word_runid"])["word_run"]
            visit_keys = pd.MultiIndex.from_frame(chunk[["word_id", "word_runid"]])
            chunk["word_run"] = lookup.reindex(visit_keys).to_numpy()
            chunk["word_run_fix"] = (
                chunk.groupby(["word_id", "word_runid"], dropna=False).cumcount() + 1
            )
        else:
            chunk["word_run"] = pd.NA
            chunk["word_run_fix"] = pd.NA
        chunk["nrun"] = chunk.groupby("word_id", dropna=False)["word_runid"].transform(
            "nunique"
        )
        chunk["reread"] = pd.to_numeric(chunk["word_run"], errors="coerce").gt(1)
        pieces.append(chunk)
    computed = pd.concat(pieces).sort_index() if pieces else active
    for column in derived:
        out.loc[computed.index, column] = computed[column]
    return out.sort_index()


def with_saccade_geometry(fixations: pd.DataFrame) -> pd.DataFrame:
    """Distances and angles within screens, independent of word assignments."""
    if fixations.empty:
        return fixations
    out = fixations.copy()
    keys = grouping_columns(out)
    out = out.sort_values(keys + _order_column(out), kind="stable")

    from ..dataio.data import recorded_fixations

    # Subtract in floating point. Unsigned screen coordinates can move left
    # or up, and a squared pixel distance can overflow a short integer.
    recorded = recorded_fixations(out).astype({"x": "float64", "y": "float64"})
    g = recorded.groupby(keys, sort=False)
    dx = g["x"].diff()
    dy = g["y"].diff()
    distances = cast("pd.Series", np.sqrt(dx * dx + dy * dy))
    amplitude = out.get("saccade_amplitude", pd.Series(np.nan, index=out.index)).astype(
        "float64"
    )
    out["saccade_amplitude"] = amplitude.where(amplitude.notna(), distances)
    if "saccade_amplitude_source" not in out:
        provenance = np.where(amplitude.notna(), "reported", "endpoints")
        out["saccade_amplitude_source"] = pd.Categorical(provenance)
        out.loc[out["saccade_amplitude"].isna(), "saccade_amplitude_source"] = np.nan
    incoming = np.degrees(np.arctan2(-dy, dx))
    out["angle_incoming"] = incoming
    g = out.groupby(keys, sort=False)
    out["angle_outgoing"] = g["angle_incoming"].shift(-1)
    return out


def enrich_fixations(fixations: pd.DataFrame) -> pd.DataFrame:
    """Add saccade_amplitude, progression, and is_regression to fixations."""
    if fixations.empty:
        return fixations
    out = with_saccade_geometry(fixations)
    g = out.groupby(grouping_columns(out), sort=False)
    next_word = g["word_id"].shift(-1)
    # np.sign of a Series is a Series (a ufunc keeps the index).
    out["progression"] = (
        cast("pd.Series", np.sign(next_word - out["word_id"])).fillna(0).astype(int)
    )

    running_max = g["word_id"].cummax()
    out["is_regression"] = (out["word_id"] < running_max).fillna(False).astype(bool)
    return materialize_runs(out)


def classify_saccades(fixations: pd.DataFrame, words: pd.DataFrame) -> pd.Series:
    """Classify each *outgoing* saccade by its reading type.

    A saccade is the segment from one fixation to the next in reading order; its
    class is stored on the *departing* fixation, so the last fixation of every
    trial (which has no outgoing saccade) is ``None``. Classes follow the classic
    reading schematic:

    - ``refixation`` — lands back on the same word (``word_id`` unchanged),
    - ``regression`` — moves to an earlier line, or backward within a line,
    - ``return_sweep`` — sweeps down to a later line (forward reading),
    - ``forward`` — advances to the next word on the same line,
    - ``skip`` — advances past one or more words on the same line,
    - ``other`` — a real saccade whose endpoints can't be classified (an
      out-of-text fixation with no assigned word).

    Line membership comes from :func:`assign_fixation_lines` (word-box geometry),
    word order from the fixation ``word_id`` assignment. Returns an object Series
    aligned to ``fixations.index`` (pure — no plotting), so both the render path
    (``plots._add_saccade_layer``) and any future analysis can reuse it. Works on
    a single already-sliced trial or a multi-trial frame (grouped by
    participant/trial).
    """
    if fixations.empty:
        return pd.Series([], dtype=object, index=fixations.index)

    keys = grouping_columns(fixations)
    sort_cols = keys + _order_column(fixations)
    order = fixations.sort_values(sort_cols).index if sort_cols else fixations.index

    if "word_id" in fixations.columns:
        word = pd.to_numeric(fixations["word_id"], errors="coerce").reindex(order)
    else:
        word = pd.Series(np.nan, index=order, dtype=float)
    if words is not None and not words.empty:
        line = assign_fixation_lines(fixations, words).reindex(order)
    else:
        line = pd.Series(np.nan, index=order, dtype=float)

    if keys:
        grp = [fixations[k].reindex(order) for k in keys]
        next_word = word.groupby(grp).shift(-1)
        next_line = line.groupby(grp).shift(-1)
        next_pos = pd.Series(np.arange(len(order)), index=order).groupby(grp).shift(-1)
    else:
        next_word = word.shift(-1)
        next_line = line.shift(-1)
        next_pos = pd.Series(np.arange(len(order)), index=order).shift(-1)

    word_arr = word.to_numpy(dtype=float)
    next_word_arr = next_word.to_numpy(dtype=float)
    dw = next_word_arr - word_arr
    dl = (next_line - line).to_numpy(dtype=float)
    has_next = next_pos.notna().to_numpy()
    # A saccade is classifiable only when BOTH endpoints have an assigned word;
    # otherwise the word/line deltas are meaningless (an off-text fixation still
    # gets a *nearest* line, which would spuriously read as a line change).
    both_words = ~np.isnan(word_arr) & ~np.isnan(next_word_arr)
    same_line = np.isnan(dl) | (dl == 0)

    # Priority order: same word first, then line moves, then within-line word moves.
    conds = [
        dw == 0,  # refixation
        dl < 0,  # regression — up to an earlier line
        dl > 0,  # return sweep — down to a later line
        same_line & (dw < 0),  # regression — backward within the line
        same_line & (dw == 1),  # forward
        same_line & (dw >= 2),  # skip
    ]
    choices = [
        "refixation",
        "regression",
        "return_sweep",
        "regression",
        "forward",
        "skip",
    ]
    classed = np.select(conds, choices, default="other").astype(object)
    classed[~both_words] = "other"  # a real saccade, but an endpoint is off-text
    classed[~has_next] = None  # last fixation of a trial: no outgoing saccade
    # dtype=object is load-bearing: pandas 3.0 infers a dedicated `str` dtype for
    # an all-string+None array and coerces the None sentinel to NaN, breaking the
    # "None for the last fixation" contract. Pin object so None survives.
    return pd.Series(classed, index=order, dtype=object).reindex(fixations.index)


#: How long the replay shows a fixation whose reading has no durations at
#: all (a model's predicted scanpath): a typical reading fixation, so the
#: scanpath plays at a reading pace instead of in an instant.
NOMINAL_FIXATION_MS = 250.0


def has_durations(fixations: pd.DataFrame | None) -> bool:
    """Whether any fixation has a duration. A scanpath without any (a model's
    prediction, hand-placed fixations) draws every marker one size, counts
    fixations on its heatmap and paces its replay :data:`NOMINAL_FIXATION_MS`."""
    return (
        fixations is not None
        and "duration_ms" in fixations.columns
        and bool(pd.to_numeric(fixations["duration_ms"], errors="coerce").notna().any())
    )


def paced_durations(ordered_fixations: pd.DataFrame) -> pd.Series:
    """Each fixation's duration on the replay's clock, aligned to its rows.

    A recorded duration as it is. A single gap adds no playback time. A table
    with no duration at all paces every fixation :data:`NOMINAL_FIXATION_MS`
    — a stand-in for timing only, never shown or measured as data."""
    index = ordered_fixations.index
    if "duration_ms" not in ordered_fixations.columns:
        return pd.Series(0.0, index=index)
    dur = pd.to_numeric(ordered_fixations["duration_ms"], errors="coerce")
    if len(dur) and dur.isna().all():
        return pd.Series(NOMINAL_FIXATION_MS, index=index)
    return pd.Series(dur.fillna(0).to_numpy(dtype=float), index=index)


@dataclass(frozen=True)
class FixationClock:
    """When each fixation of one reading starts, on the replay's clock.

    ``onsets`` (ms) count from the reading's first fixation and follow its rows.
    ``recorded`` marks the ones the data gives; the others are estimated."""

    onsets: np.ndarray
    recorded: np.ndarray
    #: Where the clock's zero falls on the data's own clock, or ``None`` when
    #: the data gives no onset to place it by.
    start_ms: float | None
    #: Some onset follows the fixation gap, not the recorded onsets round it.
    uses_gap: bool = False

    @property
    def all_recorded(self) -> bool:
        return bool(len(self.recorded)) and bool(self.recorded.all())


def _onsets_between(start: float, end: float, durations: np.ndarray) -> np.ndarray:
    """Onsets for the fixations between two recorded ones.

    ``durations`` begins with the earlier recorded fixation's. The time the
    durations leave free is shared equally between the pauses. Durations too
    long for the interval are shortened in proportion, so no fixation starts
    after the next recorded one."""
    free = end - start - durations.sum()
    if free >= 0:
        steps = durations + free / len(durations)
    else:
        steps = durations * ((end - start) / durations.sum())
    return np.minimum(start + np.cumsum(steps)[:-1], end)


def reading_clock(
    ordered_fixations: pd.DataFrame, *, fixation_gap_ms: float = 0.0
) -> FixationClock:
    """The clock of one reading, whose rows must already be in reading order.

    A recorded onset stays as it is. A missing one between two recorded ones
    is placed by the durations and the time that is left between them. Before
    the first recorded onset, after the last, or in a reading without any,
    each fixation starts ``fixation_gap_ms`` after the previous one ends (0
    lays them back to back). Recorded onsets that run backwards cannot be
    filled in between, so a reading with gaps in such a clock is laid out as
    if it had none.
    """
    from ..dataio.data import synthesized_onset_mask

    n = len(ordered_fixations)
    if not n:
        return FixationClock(np.array([], dtype=float), np.array([], dtype=bool), None)
    recorded = ~synthesized_onset_mask(ordered_fixations).to_numpy(dtype=bool)
    steps = paced_durations(ordered_fixations).to_numpy(dtype=float)
    laid = np.concatenate(([0.0], np.cumsum(steps + fixation_gap_ms)[:-1]))
    if not recorded.any():
        return FixationClock(laid, recorded, None, uses_gap=n > 1)
    stamps = pd.to_numeric(ordered_fixations["timestamp_ms"], errors="coerce").to_numpy(
        dtype=float
    )
    if recorded.all():
        return FixationClock(stamps - stamps[0], recorded, float(stamps[0]))
    anchors = np.flatnonzero(recorded)
    if (np.diff(stamps[anchors]) < 0).any():
        return FixationClock(laid, np.zeros(n, dtype=bool), None, uses_gap=True)
    first, last = anchors[0], anchors[-1]
    # Before the first recorded onset and after the last: durations and gap.
    onsets = laid - laid[first] + stamps[first]
    onsets[last:] = laid[last:] - laid[last] + stamps[last]
    for left, right in itertools.pairwise(anchors):
        onsets[left] = stamps[left]
        if right > left + 1:
            onsets[left + 1 : right] = _onsets_between(
                stamps[left], stamps[right], steps[left:right]
            )
    return FixationClock(
        onsets - onsets[0],
        recorded,
        float(onsets[0]),
        uses_gap=bool(first > 0 or last < n - 1),
    )


def missing_onsets_text(readings: Iterable[pd.DataFrame]) -> str:
    """What the recorded onsets of ``readings`` leave to estimate, as a clause
    without its full stop; ``""`` when every fixation has one. Rows must be in
    reading order."""
    from ..dataio.data import synthesized_onset_mask

    missing = total = 0
    disordered = False
    for ordered in readings:
        unknown = int(synthesized_onset_mask(ordered).sum())
        missing += unknown
        total += len(ordered)
        disordered |= (
            0 < unknown < len(ordered) and not reading_clock(ordered).recorded.any()
        )
    if not missing:
        return ""
    text = f"{missing} of {total} fixations have no recorded start time"
    return f"{text}, and recorded ones are out of order" if disordered else text


def fixation_clock(ordered_fixations: pd.DataFrame) -> tuple[np.ndarray, bool]:
    """The onsets of :func:`reading_clock`, and whether all are recorded.

    When the flag is ``False`` at least one onset is estimated, so the span
    is not the trial's duration, and nothing may call it one (PoTeC, for one,
    ships no onsets).
    """
    clock = reading_clock(ordered_fixations)
    return clock.onsets, clock.all_recorded


# ---------------------------------------------------------------------------
# Geometry helpers: line clustering, in-text test, fixation -> line.
#
# These power the "highlight out-of-text fixations" and "color fixations by
# line" plot options. They are deliberately pure (no Streamlit, no plotting)
# so they can be unit-tested against a known synthetic layout.
# ---------------------------------------------------------------------------


def _in_any_box(fix_chunk: pd.DataFrame, word_chunk: pd.DataFrame) -> np.ndarray:
    """Boolean array (aligned to fix_chunk order): is each fixation inside any box?"""
    (x0, y0, x1, y1), _ = word_box_rectangles(word_chunk)
    fx = pd.to_numeric(fix_chunk["x"], errors="coerce").to_numpy(dtype=float)
    fy = pd.to_numeric(fix_chunk["y"], errors="coerce").to_numpy(dtype=float)
    result = np.zeros(len(fx), dtype=bool)
    # Bound both dimensions for tall recordings and unusually large word catalogs.
    box_batch = min(len(x0), 4096) or 1
    point_batch = max(1, 262_144 // box_batch)
    for i in range(0, len(fx), point_batch):
        points = slice(i, i + point_batch)
        for j in range(0, len(x0), box_batch):
            boxes = slice(j, j + box_batch)
            result[points] |= word_box_contains(
                fx[points, None],
                fy[points, None],
                (x0[boxes], y0[boxes], x1[boxes], y1[boxes]),
            ).any(axis=1)
    return result


def cluster_word_lines(words: pd.DataFrame, tol_frac: float = 0.5) -> pd.Series:
    """Assign each word a 0-based line id by clustering on vertical position.

    OneStop IA exports rarely carry a real per-word line number (the
    normalized ``line_idx`` is often a constant), so we infer visual lines from
    word-box geometry: words are sorted by vertical center and a new line
    starts whenever the center jumps by more than ``tol_frac`` of the median
    word height. Lines are numbered top-to-bottom starting at 0.

    A word broken across two lines can have one box over both. Its center lies
    between them and would join them into one line, so it is left out of the
    clustering and put on the first line its box covers.

    Returns an int Series aligned to ``words.index`` (empty when ``words`` is
    empty). The figures' line guides, colour-by-line and highlight outlines all
    group words with it.
    """
    if words.empty:
        return pd.Series([], dtype="int64", index=words.index)
    top, height = (
        pd.to_numeric(words[column], errors="coerce")
        .astype("Float64")
        .to_numpy(dtype=float, na_value=np.nan)
        for column in ("y", "height")
    )
    typical_h = float(np.nanmedian(height)) if np.isfinite(height).any() else 1.0
    typical_h = typical_h if typical_h > 0 else 1.0
    center = pd.Series(top + np.nan_to_num(height) / 2.0)
    tolerance = typical_h * tol_frac
    tall = height > 1.5 * typical_h
    # The first and last of the other words' centers that each tall box covers:
    # a box over two lines covers centers further apart than one line's.
    others = center[~tall].dropna().sort_values(kind="stable")
    rows = np.flatnonzero(tall & center.notna().to_numpy())
    first = others.searchsorted(top[rows], side="left")
    last = others.searchsorted(top[rows] + height[rows], side="right") - 1
    covers = last > first
    rows, first, last = rows[covers], first[covers], last[covers]
    span = others.to_numpy()[last] - others.to_numpy()[first]
    broken, neighbor = rows[span > tolerance], others.index[first[span > tolerance]]
    lines = _split_at_gaps(center.drop(broken), tolerance)
    placed = pd.Series(lines[neighbor].to_numpy(), index=broken, dtype=lines.dtype)
    return pd.concat([lines, placed]).sort_index().set_axis(words.index)


def _split_at_gaps(centers: pd.Series, tolerance: float) -> pd.Series:
    """A 0-based line id per center: a new line starts at each gap over
    ``tolerance`` between neighboring centers."""
    order = centers.sort_values(kind="stable")
    return (order.diff().fillna(0) > tolerance).cumsum().astype(int).sort_index()


def _groupwise(
    fixations: pd.DataFrame,
    words: pd.DataFrame,
    fn: Callable[[pd.DataFrame, pd.DataFrame], np.ndarray],
) -> pd.Series:
    """Apply ``fn(fix_chunk, word_chunk)`` per (participant, trial), aligning
    the per-chunk result back onto a Series indexed like ``fixations``.

    Falls back to a single group when the id columns are absent (e.g. the
    figure builders pass already-sliced single-trial frames)."""
    keys = grouping_columns(fixations)
    if not keys or keys != grouping_columns(words):
        return pd.Series(fn(fixations, words), index=fixations.index)
    # The result can be boolean or numeric. Fill by row position so repeated
    # labels in the same reading or on other screens never expand a selection.
    result = np.full(len(fixations), np.nan, dtype=object)
    word_groups = words.groupby(keys, sort=False)
    positional = fixations.set_axis(pd.RangeIndex(len(fixations)))
    for key, chunk in positional.groupby(keys, sort=False):
        try:
            word_chunk = word_groups.get_group(key)
        except KeyError:
            continue
        result[chunk.index] = fn(chunk, word_chunk)
    return pd.Series(result, index=fixations.index)


def fixation_in_text_mask(fixations: pd.DataFrame, words: pd.DataFrame) -> pd.Series:
    """Boolean Series: True where a fixation falls inside any word box.

    "Out-of-text" fixations are simply ``~fixation_in_text_mask(...)``. Works
    on multi-trial frames (grouped by participant/trial) or on a single
    already-sliced trial. Fixations with non-finite coordinates count as
    out-of-text (mask = False)."""
    if fixations.empty:
        return pd.Series([], dtype=bool, index=fixations.index)
    if words.empty:
        return pd.Series(False, index=fixations.index)
    res = _groupwise(fixations, words, _in_any_box)
    return res.where(res.notna(), other=False).astype(bool)


def _lines_of_moved(
    fixations: pd.DataFrame, words: pd.DataFrame, lines: pd.Series
) -> np.ndarray:
    """The line of the word each fixation counts for, where the study corrected
    the fixation (``is_fixation_adjusted``), and NaN for the rest. ``lines``
    is each word's line. All NaN once a drift correction set the lines."""
    if (
        not {"is_fixation_adjusted", "word_id"} <= set(fixations.columns)
        or "word_id" not in words.columns
        or "y_correction" in fixations.columns
    ):
        return np.full(len(fixations), np.nan)
    word_ids = pd.to_numeric(words["word_id"], errors="coerce")
    line_of = pd.Series(lines.to_numpy(dtype=float), index=word_ids)
    line_of = line_of[line_of.index.notna() & ~line_of.index.duplicated()]
    line = pd.to_numeric(fixations["word_id"], errors="coerce").map(line_of)
    moved = fixations["is_fixation_adjusted"].astype("boolean").fillna(False)
    return line.where(moved.astype(bool)).to_numpy(dtype=float)


def assign_fixation_lines(fixations: pd.DataFrame, words: pd.DataFrame) -> pd.Series:
    """Assign each fixation the 0-based line id of the nearest text line.

    Lines are derived from word geometry via :func:`cluster_word_lines`; each
    fixation is mapped to the line whose mean vertical center is closest to the
    fixation's y. A fixation the study corrected
    (``is_fixation_adjusted``) is on its word's line instead, unless a drift
    correction (``y_correction``) has given it a line since. Returns a float
    Series (NaN where unmappable) aligned to ``fixations.index`` so it can be
    used as a categorical color field."""
    if fixations.empty:
        return pd.Series([], dtype="float64", index=fixations.index)
    if words.empty:
        return pd.Series(np.nan, index=fixations.index, dtype="float64")

    def _nearest_line(fix_chunk: pd.DataFrame, word_chunk: pd.DataFrame) -> np.ndarray:
        lines = cluster_word_lines(word_chunk)
        y_center = (
            pd.to_numeric(word_chunk["y"], errors="coerce")
            + pd.to_numeric(word_chunk["height"], errors="coerce").fillna(0) / 2.0
        )
        centers = y_center.groupby(lines).mean()
        line_ids = centers.index.to_numpy(dtype=float)
        line_cy = centers.to_numpy(dtype=float)
        fy = pd.to_numeric(fix_chunk["y"], errors="coerce").to_numpy(dtype=float)
        dist = np.abs(fy[:, None] - line_cy[None, :])
        nearest = np.where(np.isnan(fy), -1, dist.argmin(axis=1))
        result = np.where(nearest >= 0, line_ids[np.clip(nearest, 0, None)], np.nan)
        assigned = _lines_of_moved(fix_chunk, word_chunk, lines)
        return np.where(np.isnan(assigned), result, assigned)

    return pd.to_numeric(_groupwise(fixations, words, _nearest_line), errors="coerce")


#: The computed per-word measures that are times: missing, not 0, on a
#: reading whose fixations have no durations.
_TIME_MEASURES = (
    "_first_fixation_duration_ms",
    "_first_pass_gaze_ms",
    "_regression_path_ms",
    "_total_fixation_ms",
    "_second_pass_duration",
    "_single_fixation_duration",
)


def untimed_readings(fixations: pd.DataFrame) -> pd.DataFrame:
    """The readings whose fixations have no duration at all, as their
    grouping keys — a model's predicted scanpath, or hand-placed fixations."""
    if fixations.empty or "duration_ms" not in fixations.columns:
        return pd.DataFrame()
    keys = grouping_columns(fixations)
    known = pd.to_numeric(fixations["duration_ms"], errors="coerce").notna()
    if known.all():
        # Recorded data, the usual case: no reading can be untimed.
        return pd.DataFrame(columns=keys)
    timed = known.groupby([fixations[k] for k in keys], sort=False).any()
    return pd.DataFrame(timed[~timed].reset_index(), columns=keys)


def blank_untimed(
    table: pd.DataFrame, fixations: pd.DataFrame, columns: Iterable[str]
) -> pd.DataFrame:
    """``table`` with ``columns`` missing on the rows of the readings
    :func:`untimed_readings` names: a sum of no durations is unknown, not 0."""
    untimed = untimed_readings(fixations)
    keys = [k for k in untimed.columns if k in table.columns]
    if untimed.empty or not keys:
        return table
    flags = untimed[keys].drop_duplicates().assign(_untimed=True)
    hit = table[keys].merge(flags, how="left")["_untimed"].notna().to_numpy()
    table = table.copy()
    for col in columns:
        if col in table.columns:
            table.loc[hit, col] = np.nan
    return table


#: The computed per-word measures under their working names, each with the
#: value a word gets when no fixation lands on it.
_UNFIXATED_DEFAULTS: dict[str, Any] = {
    "_first_fixation_duration_ms": np.nan,
    "_first_pass_gaze_ms": np.nan,
    "_regression_path_ms": np.nan,
    "_total_fixation_ms": 0.0,
    "_n_fixations": 0,
    "_first_pass_skip_flag": True,
    "_total_skip_flag": True,
    "_regression_in_flag": False,
    "_regression_out_flag": False,
    "_first_fix_x": np.nan,
    "_first_fix_y": np.nan,
    "_initial_landing_position": np.nan,
    "_initial_landing_distance": np.nan,
    "_regression_in_count": 0,
    "_second_pass_duration": 0.0,
    "_single_fixation_duration": np.nan,
}

#: Each computed measure's working name -> its canonical column.
_CANONICAL_NAMES = {
    "_first_fixation_duration_ms": "first_fixation_duration_ms",
    "_first_pass_gaze_ms": "first_pass_gaze_duration_ms",
    "_regression_path_ms": "regression_path_duration_ms",
    "_total_fixation_ms": "total_fixation_duration_ms",
    "_n_fixations": "n_fixations",
    "_first_pass_skip_flag": "first_pass_skip_flag",
    "_total_skip_flag": TOTAL_SKIP,
    "_regression_in_flag": "regression_in_flag",
    "_regression_out_flag": "regression_out_flag",
    "_first_fix_x": "first_fix_x",
    "_first_fix_y": "first_fix_y",
    "_initial_landing_position": "initial_landing_position",
    "_initial_landing_distance": "initial_landing_distance",
    "_regression_in_count": "regression_in_count",
    "_second_pass_duration": "second_pass_duration_ms",
    "_single_fixation_duration": "single_fixation_duration_ms",
}


@dataclass
class _TrialWalk:
    """One walk of a trial's fixations in time order, and what it found.

    The definitions are EyeLink's IA_* ones, so a computed measure means the
    same as an imported one (imported values take precedence, and the two must
    not disagree about what a column is): validated against the bundled
    OneStop IA report, which EyeLink Data Viewer produced from these fixations.
    """

    #: IA_FIRST_RUN_DWELL_TIME per word.
    first_run: dict[float, float] = field(default_factory=dict)
    #: The words read in first pass (not IA_SKIP).
    first_pass: set[float] = field(default_factory=set)
    regression_path: dict[float, float] = field(default_factory=dict)
    regression_in: set[float] = field(default_factory=set)
    regression_out: set[float] = field(default_factory=set)
    regression_in_count: dict[float, int] = field(default_factory=dict)

    running_max: float = -np.inf
    run_word: float | None = None
    run_duration: float = 0.0
    seen: set[float] = field(default_factory=set)
    go_past_open: dict[float, float] = field(default_factory=dict)
    left_forward: set[float] = field(default_factory=set)
    prev_word: float | None = None

    @classmethod
    def of(cls, trial_chunk: pd.DataFrame) -> _TrialWalk:
        """Walk ``trial_chunk``, sorted by time, off-text fixations included."""
        walk = cls()
        # Only the two columns the walk reads: a row tuple of every column
        # costs more than the walk itself.
        for word_id, duration in zip(
            trial_chunk["word_id"], trial_chunk["duration_ms"], strict=True
        ):
            dur = float(duration)
            if pd.isna(word_id):
                # Outside every box: ends the current run, but opens,
                # extends and closes no go-past window.
                walk._end_run()
                walk.run_word = None
            else:
                walk._fixate(float(word_id), dur)
        walk._end_run()
        # Windows still open at the end: the reader never moved past them.
        walk.regression_path.update(walk.go_past_open)
        return walk

    def _end_run(self) -> None:
        if self.run_word is not None:
            self.first_run.setdefault(self.run_word, self.run_duration)

    def _fixate(self, w: float, dur: float) -> None:
        # First run: the word's first unbroken stretch of fixations,
        # whenever it begins (as IA_FIRST_RUN_DWELL_TIME).
        if self.run_word == w:
            self.run_duration += dur
        else:
            self._end_run()
            self.run_word = w if w not in self.first_run else None
            self.run_duration = dur

        # First pass means entered *before any later word was fixated*. A word
        # first reached by a regression was skipped, which is what IA_SKIP
        # says and what `first_pass_skip_flag` must say.
        if w not in self.seen and w > self.running_max:
            self.first_pass.add(w)

        self._extend_go_past(w, dur)
        self._note_direction(w)
        self.running_max = max(self.running_max, w)
        self.prev_word = w

    def _extend_go_past(self, w: float, dur: float) -> None:
        # Go-past (regression-path) time runs from the word's first fixation
        # until the first fixation on a later word, and EVERY fixation in
        # between counts — a first visit to a skipped earlier word during the
        # regression included. Adding only revisits would drop those and cut
        # RPD short.
        for k in self.go_past_open:
            if w <= k:
                self.go_past_open[k] += dur
        if w not in self.seen:
            self.go_past_open[w] = dur
        for k in [k for k in self.go_past_open if w > k]:
            self.regression_path[k] = self.go_past_open.pop(k)
        self.seen.add(w)

    def _note_direction(self, w: float) -> None:
        prev = self.prev_word
        if prev is None or w == prev:
            return
        if w > prev:
            self.left_forward.add(prev)
            return
        self.regression_in.add(w)
        self.regression_in_count[w] = self.regression_in_count.get(w, 0) + 1
        # A regression *out* is a first-pass event (IA_REGRESSION_OUT) — made
        # from a word read in first pass, before the eyes first left it
        # forwards — not a regression from it at any later time.
        if prev in self.first_pass and prev not in self.left_forward:
            self.regression_out.add(prev)


def _initial_landing(
    target: pd.Series, char_width: float, first_x: float
) -> tuple[float, float]:
    """The first fixation's landing position on the word ``target``, in
    letters from 1, and its distance from the word's centre; missing when the
    word has no letter scale or width."""
    text_len = max(len(str(target.get("text", ""))), 1)
    width = float(pd.to_numeric(target.get("width", np.nan), errors="coerce"))
    if not (np.isfinite(char_width) and char_width > 0 and width > 0):
        return np.nan, np.nan
    # RTL counts from where the glyphs *end* (`x + n × advance`), not from the
    # padded box edge `x + width` — on a tiling layout those are one whole
    # advance apart, so counting from the box edge reads an RTL landing a
    # letter late and disagrees with `aggregation.landing_positions`, which
    # measures across the glyph run on both sides.
    x = float(target["x"])
    if bool(target.get("right_to_left", False)):
        offset = x + text_len * char_width - first_x
    else:
        offset = first_x - x
    # Unclipped. The glyphs span [1, n + 1); on a tiling corpus the box's last
    # cell, [n + 1, n + 2), is the space after the word, which belongs to it,
    # so a first fixation there reads letter n + 1 — the AOI's own last cell —
    # rather than being folded onto letter n.
    position = offset / char_width + 1.0
    # The word's centre is its glyphs' centre, 1 + n / 2 — not (n + 1) / 2,
    # which reads every landing half a letter right of centre, and not the
    # box's centre, which on a tiling box sits half a space further right
    # again.
    return position, position - (1.0 + text_len / 2.0)


def _word_run_eq(fix_chunk: pd.DataFrame, run: int) -> pd.Series:
    """Which of ``fix_chunk``'s fixations belong to the word's ``run``-th
    visit (`materialize_runs`)."""
    return pd.to_numeric(fix_chunk["word_run"], errors="coerce").eq(run)


def _trial_word_measures(
    trial_chunk: pd.DataFrame,
    identity: dict[str, Any],
    first_row: dict[float, int],
    words: pd.DataFrame,
    char_advance: pd.Series,
) -> list[dict[str, Any]]:
    """The computed measures of each word fixated in one trial, as rows keyed
    by ``identity`` and ``word_id``.

    ``first_row`` gives each of the trial's words its first row in ``words``,
    whose letter scale is ``char_advance``."""
    # The walk sees the off-text fixations too — one that lands between two
    # runs must end the first of them, exactly as `materialize_runs` numbers
    # `word_run` (and so second pass). Walking only the in-text rows would glue
    # the two runs into one first pass, and a word's first + second pass would
    # add up to more than its total.
    from ..dataio.data import in_fixation_order

    trial_chunk = in_fixation_order(trial_chunk)
    fix_chunk = trial_chunk.dropna(subset=["word_id"])
    if fix_chunk.empty:
        return []
    # Total / n / first-fixation are per-word aggregations
    grp = fix_chunk.groupby("word_id")
    tot = (
        grp["duration_ms"]
        .sum(min_count=1)
        .where(grp["duration_ms"].count() == grp.size())
    )
    n = grp.size()
    ffd = grp["duration_ms"].first(skipna=False)
    ffx = grp["x"].first(skipna=False)
    ffy = grp["y"].first(skipna=False)
    visits = fix_chunk[_word_run_eq(fix_chunk, 2)].groupby("word_id")["duration_ms"]
    second_pass = visits.sum(min_count=1).where(visits.count() == visits.size())
    first_pass_counts = fix_chunk[_word_run_eq(fix_chunk, 1)].groupby("word_id").size()
    walk = _TrialWalk.of(trial_chunk)

    rows = []
    for w in tot.index:
        landing_position = landing_distance = np.nan
        pos = first_row.get(float(w))
        if pos is not None:
            landing_position, landing_distance = _initial_landing(
                words.iloc[pos],
                float(char_advance.iloc[pos]),
                float(ffx.loc[w]),
            )
        rows.append(
            dict(
                **identity,
                word_id=w,
                _first_fixation_duration_ms=float(ffd.loc[w]),
                _first_pass_gaze_ms=float(walk.first_run.get(w, np.nan)),
                _regression_path_ms=float(walk.regression_path.get(w, np.nan)),
                _total_fixation_ms=float(tot.loc[w]),
                _n_fixations=int(n.loc[w]),
                _first_pass_skip_flag=w not in walk.first_pass,
                _total_skip_flag=False,
                _regression_in_flag=w in walk.regression_in,
                _regression_out_flag=w in walk.regression_out,
                _first_fix_x=float(ffx.loc[w]),
                _first_fix_y=float(ffy.loc[w]),
                _initial_landing_position=landing_position,
                _initial_landing_distance=landing_distance,
                _regression_in_count=int(walk.regression_in_count.get(w, 0)),
                _second_pass_duration=float(second_pass.get(w, 0.0)),
                _single_fixation_duration=(
                    float(ffd.loc[w])
                    if int(first_pass_counts.get(w, 0)) == 1
                    else np.nan
                ),
            )
        )
    return rows


def _per_word_rows(
    analysis_fixations: pd.DataFrame,
    words: pd.DataFrame,
    identity_cols: list[str],
    char_advance: pd.Series,
) -> list[dict[str, Any]]:
    """The computed measures of every fixated word, trial by trial."""
    from ..dataio.data import landing_fixations

    analysis_fixations = landing_fixations(analysis_fixations)
    # Each trial's word rows, found once. Never locate a fixated word by
    # masking the *whole* words frame: one full-frame comparison per fixated
    # word, per identity column, makes this function quadratic in corpus size
    # (1.7 s on the demo, 22 s at 8×).
    word_num = pd.to_numeric(words["word_id"], errors="coerce").to_numpy(dtype=float)
    word_rows: dict[tuple[Any, ...], Iterable[Any]] = {}
    if identity_cols and set(identity_cols) <= set(words.columns):
        grouped = words.groupby(identity_cols, sort=False).indices
        word_rows = {
            (k if isinstance(k, tuple) else (k,)): v for k, v in grouped.items()
        }

    per_word_rows: list[dict[str, Any]] = []
    # Group fixations by trial to walk them in temporal order.
    trial_keys = grouping_columns(analysis_fixations)
    for group_key, trial_chunk in analysis_fixations.groupby(trial_keys, sort=False):
        values = group_key if isinstance(group_key, tuple) else (group_key,)
        first_row: dict[float, int] = {}
        for pos in word_rows.get(tuple(values), ()):
            first_row.setdefault(word_num[pos], pos)
        per_word_rows.extend(
            _trial_word_measures(
                trial_chunk,
                dict(zip(trial_keys, values)),
                first_row,
                words,
                char_advance,
            )
        )
    return per_word_rows


def _fill_computed(
    computed: pd.DataFrame, new_df: pd.DataFrame, key_cols: list[str]
) -> pd.DataFrame:
    """``computed``'s defaults with ``new_df``'s values over them, where it
    has one."""
    # Defaults apply to unfixated words only. A missing time for a
    # fixated word is still unknown even when skipped words get zero.
    updated = computed.merge(new_df, on=key_cols, how="left", suffixes=("_default", ""))
    visited = updated["_n_fixations"].notna()
    for col in new_df.columns:
        if col in key_cols:
            continue
        default_col = f"{col}_default"
        if default_col in updated.columns:
            updated[col] = updated[col].where(visited, updated[default_col])
            updated = updated.drop(columns=default_col)
    return updated


def _adopt_computed(out: pd.DataFrame) -> pd.DataFrame:
    """Give each computed column its canonical name, keeping any value the
    words already had there."""
    from ..dataio.data import AOI_TRIAL_ID

    shared = AOI_TRIAL_ID in out
    for src, dst in _CANONICAL_NAMES.items():
        if src not in out.columns:
            continue
        supplied = out[dst].notna() if dst in out else pd.Series(False, index=out.index)
        filled = ~supplied & out[src].notna()
        if shared or (filled.any() and supplied.any()):
            origin = f"{dst}_source"
            if origin in out:
                name = f"input_{origin}"
                while name in out:
                    name = "input_" + name
                out = out.rename(columns={origin: name})
            out[origin] = pd.Categorical(np.where(supplied, "imported", "computed"))
        out[dst] = out[dst].where(supplied, out[src]) if dst in out else out[src]
        out = out.drop(columns=src)
    return out


def never_fixated(words: pd.DataFrame) -> pd.Series | None:
    """Whether each word was never fixated, by the counts ``words`` carries: a
    fixation count of 0, or where the count is missing a total fixation
    duration of 0. Missing where neither says, ``None`` without either column."""
    known = [
        pd.to_numeric(words[column], errors="coerce").astype("Float64")
        for column in ("n_fixations", "total_fixation_duration_ms")
        if column in words.columns
    ]
    if not known:
        return None
    flags = known[0].eq(0)
    for values in known[1:]:
        flags = flags.fillna(values.eq(0))
    return flags


def _blank_unfixated(out: pd.DataFrame) -> None:
    """Set the measures an unfixated word has none of to missing, and second
    pass to 0 wherever it is known to be, in place."""
    if "n_fixations" not in out.columns:
        return
    # A word nobody fixated has no first fixation, first pass or go-past
    # time — but an imported IA report may say `0` rather than leave the cell
    # empty, and a 0 wins the precedence `_adopt_computed` gives imported
    # values, so every mean would count skipped words as 0-ms fixations.
    # Total time stays 0 on purpose: the word was read past and got no time.
    unfixated = pd.to_numeric(out["n_fixations"], errors="coerce").eq(0)
    for col in UNFIXATED_BLANK_MEASURES:
        if col in out.columns and unfixated.any():
            out[col] = pd.to_numeric(out[col], errors="coerce").mask(unfixated)
    # The mirror image for second pass, whose rule is "fewer than two runs
    # ⇒ 0": an imported IA_SECOND_RUN_DWELL_TIME leaves those cells empty,
    # so its mean would cover only re-read words while the computed one
    # covers every word — one measure, two meanings, depending on the upload.
    if "second_pass_duration_ms" not in out.columns:
        return
    known = pd.to_numeric(out["n_fixations"], errors="coerce").notna()
    if "total_fixation_duration_ms" in out.columns:
        # Every word has a total, 0 when unfixated, unless its reading
        # was never timed (`blank_untimed`).
        known &= pd.to_numeric(
            out["total_fixation_duration_ms"], errors="coerce"
        ).notna()
    second = pd.to_numeric(out["second_pass_duration_ms"], errors="coerce")
    out["second_pass_duration_ms"] = second.mask(known & second.isna(), 0.0)


def _settle_dtypes(out: pd.DataFrame) -> None:
    """The count as a nullable integer and the flags as plain booleans, in
    place."""
    if "n_fixations" in out.columns:
        out["n_fixations"] = (
            pd.to_numeric(out["n_fixations"], errors="coerce").fillna(0).astype("Int64")
        )
    for col in [
        "first_pass_skip_flag",
        TOTAL_SKIP,
        "regression_in_flag",
        "regression_out_flag",
    ]:
        if col in out.columns:
            out[col] = (
                out[col].astype(object).where(out[col].notna(), False).astype(bool)
            )


def compute_per_word_measures(
    fixations: pd.DataFrame, words: pd.DataFrame
) -> pd.DataFrame:
    """Compute canonical reading measures per word.

    Returns a copy of `words` with computed columns added. Existing values on
    `words` (e.g. EyeLink IA metrics) take precedence over computed ones.
    """
    if words.empty:
        return words.copy()
    if TOTAL_SKIP not in words and (never := never_fixated(words)) is not None:
        # A supplied count or total duration decides this before the fixations.
        words = words.assign(**{TOTAL_SKIP: never})

    enriched = (
        enrich_fixations(assign_fixations_to_words(fixations, words))
        if not fixations.empty
        else fixations
    )

    key_cols = grouping_columns(words, include_word=True)
    # The letter scale for the landing measures, resolved once on the
    # whole frame (tiling is a property of the layout, so it must not be
    # re-detected per trial word, which is a subset with holes in it).
    char_advance = pd.Series(word_char_advance(words), index=words.index)
    computed = words[key_cols].drop_duplicates().assign(**_UNFIXATED_DEFAULTS)

    analysis_fixations = enriched
    if "excluded" in enriched.columns:
        analysis_fixations = enriched[~enriched["excluded"].fillna(False).astype(bool)]
    if not analysis_fixations.empty and "word_id" in analysis_fixations.columns:
        identity_cols = grouping_columns(enriched) if not enriched.empty else []
        per_word_rows = _per_word_rows(
            analysis_fixations, words, identity_cols, char_advance
        )
        if per_word_rows:
            computed = _fill_computed(computed, pd.DataFrame(per_word_rows), key_cols)
        computed = blank_untimed(computed, analysis_fixations, _TIME_MEASURES)

    out = _adopt_computed(words.copy().merge(computed, on=key_cols, how="left"))
    _blank_unfixated(out)
    for measure in _CANONICAL_NAMES.values():
        origin = f"{measure}_source"
        if origin in out and (origin not in words or f"input_{origin}" in out):
            out.loc[out[measure].isna(), origin] = np.nan

    # Canonical aliases used elsewhere in the app
    if (
        "first_pass_gaze_duration_ms" in out.columns
        and "gaze_duration_ms" not in out.columns
    ):
        out["gaze_duration_ms"] = out["first_pass_gaze_duration_ms"]
        if "first_pass_gaze_duration_ms_source" in out:
            out["gaze_duration_ms_source"] = out["first_pass_gaze_duration_ms_source"]

    _settle_dtypes(out)
    return out
