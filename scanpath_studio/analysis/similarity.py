"""Scanpath similarity metrics for comparing scanpaths over the same text.

The reference use case is the 🔬 **Comparisons** subtab: score how close each
matching reading of the same text is to the selected scanpath.

Currently one metric is implemented for real:

- **NLD** — Normalized Levenshtein Distance on the area-of-interest (word-ID)
  sequence. The underlying edit distance is Levenshtein's (Levenshtein, 1966,
  *Binary codes capable of correcting deletions, insertions, and reversals*,
  Soviet Physics Doklady 10:707–710): the minimal number of insertions, deletions
  and substitutions to turn one word-index sequence into the other. Each scanpath
  is reduced to the ordered list of word indices its fixations land on (each
  fixation's own recorded word/AOI label when present, otherwise the word box
  it falls in); NLD divides that edit
  distance by the longer sequence's length, so it sits in ``[0, 1]`` (0 =
  identical, 1 = maximally different). Lower is better. Eyettention (Deng et al.,
  2023) uses this same ``NLD = LD / max(|S|, |T|)`` as its scanpath-similarity
  metric and likewise cites Levenshtein (1966) for the edit distance.

Three further metrics are registered as **labeled placeholders** (``fn=None``)
so the comparison table is laid out and ready for ScanMatch / MultiMatch /
Scasim (etc.) to be dropped in later — they currently render as "—".

The module is deliberately pure (no Streamlit, no plotting) so the metrics can
be unit-tested against the hand-traced :mod:`scanpath_studio.dataio.synthetic` trial.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, TypeVar

import numpy as np
import pandas as pd

from .measures import (
    assign_word_ids_single,
    fixation_clock,
    needs_word_assignment,
)

# -----------------------------------------------------------------------------
# Edit distance
# -----------------------------------------------------------------------------


def levenshtein(a: Sequence[object], b: Sequence[object]) -> int:
    """Levenshtein (edit) distance between two sequences of hashable items.

    Classic two-row dynamic program, O(len(a) * len(b)) time and O(len(b))
    space. Scanpaths are tens-to-low-hundreds of fixations long, so this is
    plenty fast.
    """
    n, m = len(a), len(b)
    if n == 0:
        return m
    if m == 0:
        return n
    prev = list(range(m + 1))
    cur = [0] * (m + 1)
    for i in range(1, n + 1):
        cur[0] = i
        ai = a[i - 1]
        for j in range(1, m + 1):
            cost = 0 if ai == b[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
        prev, cur = cur, prev
    return prev[m]


def normalized_levenshtein(a: Sequence[object], b: Sequence[object]) -> float:
    """NLD in ``[0, 1]``: edit distance divided by the longer sequence's length.

    Two empty sequences are treated as identical (0.0); one empty and one
    non-empty are maximally different (1.0, since the distance equals the
    non-empty length).
    """
    denom = max(len(a), len(b))
    if denom == 0:
        return 0.0
    return levenshtein(a, b) / float(denom)


# -----------------------------------------------------------------------------
# Fixation -> word (AOI) sequence
# -----------------------------------------------------------------------------


def assign_single_trial_word_ids(
    fixations: pd.DataFrame,
    words: pd.DataFrame,
) -> np.ndarray:
    """Word id for every fixation via bounding-box containment, single trial.

    Thin wrapper over :func:`scanpath_studio.analysis.measures.assign_word_ids_single`
    that does **not** group by ``participant_id`` / ``trial_id`` — the generated
    model scanpaths carry synthetic ids (e.g. ``"Model 1"``) that don't match the
    real trial's, so the grouped :func:`measures.assign_fixations_to_words` would
    find no matching word boxes and return all-NaN. Here every fixation is tested
    against the one ``words`` frame passed in. A fixation outside every box gets
    NaN.

    Returns a float array aligned to ``fixations`` rows (NaN = out of text).
    """
    if fixations.empty or words.empty:
        return np.full(len(fixations), np.nan)
    return assign_word_ids_single(fixations, words)


def _ordered_fixations(fixations: pd.DataFrame) -> pd.DataFrame:
    """Follow the same sequence as measures and replay."""
    from ..dataio.data import in_fixation_order

    return in_fixation_order(fixations)


def ordered_word_ids(
    fixations: pd.DataFrame,
    words: pd.DataFrame,
) -> np.ndarray:
    """Per-fixation word id in reading order; NaN where out of text.

    When the fixations carry word ids (the corpus AOI label, or — for generated
    scanpaths — the word each was drawn over) they are used as given, blanks
    included; only fixations with none at all are mapped geometrically via
    :func:`assign_single_trial_word_ids`.
    """
    ordered = _ordered_fixations(fixations)
    if ordered.empty or words.empty:
        return np.array([], dtype=float)
    if "word_id" not in ordered:
        return assign_single_trial_word_ids(ordered, words)
    existing = pd.to_numeric(ordered["word_id"], errors="coerce").to_numpy(
        dtype=float, copy=True
    )
    need = needs_word_assignment(ordered)
    if need.any():
        existing[need.to_numpy()] = assign_single_trial_word_ids(
            ordered.loc[need], words
        )
    return existing


def aoi_sequence(
    fixations: pd.DataFrame,
    words: pd.DataFrame,
) -> list[int]:
    """Temporal sequence of fixated word ids (out-of-text fixations dropped).

    Fixations are read in ``timestamp_ms`` order when that column is present
    (it always is after normalization), so the sequence reflects reading order.
    """
    word_ids = ordered_word_ids(fixations, words)
    return [int(w) for w in word_ids if pd.notna(w)]


# -----------------------------------------------------------------------------
# Metric registry
# -----------------------------------------------------------------------------


@dataclass(frozen=True)
class ScanpathMetric:
    """One column of the similarity table.

    ``fn`` maps ``(reference_ctx, generated_ctx)`` to a float; both contexts are
    the dicts built by :func:`_context` (precomputed AOI sequence + the raw
    frames). ``fn=None`` marks a placeholder — the column is shown but no value
    is computed yet.
    """

    key: str
    label: str
    description: str
    lower_is_better: bool
    fn: Callable[[dict[str, Any], dict[str, Any]], float] | None


def _nld_metric(reference: dict[str, Any], generated: dict[str, Any]) -> float:
    return normalized_levenshtein(reference["aoi"], generated["aoi"])


# Metric 1 is real (NLD); 2-4 are placeholders with the standard scanpath
# metrics they're earmarked for, so plugging in a real implementation is just
# swapping ``fn=None`` for the function.
METRICS: list[ScanpathMetric] = [
    ScanpathMetric(
        key="nld",
        label="NLD",
        description=(
            "Normalized Levenshtein distance between the two sequences of "
            "fixated words (AOIs): the edit distance (Levenshtein 1966) divided "
            "by the longer sequence's length, as in Eyettention (Deng et al. "
            "2023). 0 = identical, 1 = completely different. Lower is more "
            "similar."
        ),
        lower_is_better=True,
        fn=_nld_metric,
    ),
    ScanpathMetric(
        key="scanmatch",
        label="ScanMatch",
        description=(
            "Placeholder — ScanMatch (Cristino et al. 2010): Needleman–Wunsch "
            "alignment with a spatial substitution matrix. Not yet computed."
        ),
        lower_is_better=False,
        fn=None,
    ),
    ScanpathMetric(
        key="multimatch",
        label="MultiMatch",
        description=(
            "Placeholder — MultiMatch (Dewhurst et al. 2012): vector, direction, "
            "length, position and duration sub-scores. Not yet computed."
        ),
        lower_is_better=False,
        fn=None,
    ),
    ScanpathMetric(
        key="scasim",
        label="Scasim",
        description=(
            "Placeholder — Scasim (von der Malsburg & Vasishth 2011): a "
            "saccade-sensitive, duration-aware similarity. Not yet computed."
        ),
        lower_is_better=True,
        fn=None,
    ),
]


def _context(fixations: pd.DataFrame, words: pd.DataFrame) -> dict[str, Any]:
    """Precompute the per-scanpath inputs the metric functions share."""
    return {
        "fix": fixations,
        "words": words,
        "aoi": aoi_sequence(fixations, words),
    }


#: A match's name: any hashable, such as a ``(participant_id, trial_id)`` reading.
_Name = TypeVar("_Name", bound=Hashable)


def compute_similarity_table(
    reference_fixations: pd.DataFrame,
    model_fixations: Mapping[_Name, pd.DataFrame],
    words: pd.DataFrame,
) -> pd.DataFrame:
    """Score every model scanpath against the reference, one row per model.

    Args:
        reference_fixations: the real scanpath's fixations (single trial).
        model_fixations: ordered ``{model_name: fixations_df}``.
        words: the shared word boxes (the real trial's words).

    Returns:
        DataFrame with a ``Model`` column plus one column per metric label.
        Placeholder metrics are filled with ``NaN``; a metric that raises is
        also recorded as ``NaN`` rather than aborting the whole table.
    """
    reference_ctx = _context(reference_fixations, words)
    rows = []
    for name, fix in model_fixations.items():
        generated_ctx = _context(fix, words)
        row: dict[str, object] = {"Model": name}
        for metric in METRICS:
            if metric.fn is None:
                row[metric.label] = np.nan
                continue
            try:
                row[metric.label] = float(metric.fn(reference_ctx, generated_ctx))
            except Exception:
                row[metric.label] = np.nan
        rows.append(row)
    columns = ["Model"] + [m.label for m in METRICS]
    return pd.DataFrame(rows, columns=columns)


# -----------------------------------------------------------------------------
# Cumulative metric curves (for the Comparisons convergence plots)
# -----------------------------------------------------------------------------


def _eval_indices(n: int, max_points: int) -> list[int]:
    """Up to ``max_points`` prefix lengths in 1..n (all of them when n is small),
    always including 1 and n. Keeps the convergence sweep fast on long trials."""
    if n <= 0:
        return []
    if n <= max_points:
        return list(range(1, n + 1))
    return sorted({round(v) for v in np.linspace(1, n, max_points)})


def nld_by_fixation_index(
    reference_fixations: pd.DataFrame,
    model_fixations: pd.DataFrame,
    words: pd.DataFrame,
    *,
    max_points: int = 80,
) -> tuple[list[int], list[float]]:
    """NLD between the first-*k*-fixations prefixes of the two scanpaths, vs k.

    For each prefix length k the reference and model are each truncated to their
    first k fixations (reading order) and scored. Returns ``(ks, nlds)``; for
    long scanpaths the k axis is subsampled to ``max_points`` evenly spaced
    values (kept exhaustive when the scanpath is short).
    """
    ref_w = ordered_word_ids(reference_fixations, words)
    mod_w = ordered_word_ids(model_fixations, words)
    n = max(len(ref_w), len(mod_w))
    ks = _eval_indices(n, max_points)
    nlds = []
    for k in ks:
        ref_seq = [int(w) for w in ref_w[:k] if pd.notna(w)]
        mod_seq = [int(w) for w in mod_w[:k] if pd.notna(w)]
        nlds.append(normalized_levenshtein(ref_seq, mod_seq))
    return ks, nlds


def _recorded_onsets(fixations: pd.DataFrame) -> np.ndarray | None:
    """Fixation onset times (ms) from the first fixation, in reading order.

    ``None`` when any of them is not recorded: a score is never worked out
    from an estimated time."""
    onsets, recorded = fixation_clock(_ordered_fixations(fixations))
    return onsets if recorded else None


def has_recorded_onsets(fixations: pd.DataFrame) -> bool:
    """Whether :func:`nld_by_time` can place every fixation of this reading."""
    return _recorded_onsets(fixations) is not None


def nld_by_time(
    reference_fixations: pd.DataFrame,
    model_fixations: pd.DataFrame,
    words: pd.DataFrame,
    *,
    max_points: int = 80,
) -> tuple[list[float], list[float]]:
    """NLD between the prefixes up to elapsed reading time t, vs t in seconds.

    Both scanpaths are rebased to their first fixation; at each sample time the
    reference and model are truncated to the fixations whose onset ≤ t and
    scored. Sample times are the union of both scanpaths' fixation onsets
    (subsampled to ``max_points`` for long readings). Returns ``(t_seconds,
    nlds)``, both empty unless both scanpaths have every onset recorded.
    """
    # ordered_word_ids and _recorded_onsets each order by timestamp_ms internally
    # (stable sort), so their outputs stay row-aligned without a pre-sort here.
    ref_w = ordered_word_ids(reference_fixations, words)
    mod_w = ordered_word_ids(model_fixations, words)
    ref_on = _recorded_onsets(reference_fixations)
    mod_on = _recorded_onsets(model_fixations)
    if ref_on is None or mod_on is None:
        return [], []
    times = sorted({float(t) for t in (*ref_on, *mod_on)})
    if len(times) > max_points:
        picks = np.linspace(0, len(times) - 1, max_points)
        times = sorted({times[round(i)] for i in picks})
    xs: list[float] = []
    nlds: list[float] = []
    for t in times:
        ref_seq = [int(w) for w, o in zip(ref_w, ref_on) if o <= t and pd.notna(w)]
        mod_seq = [int(w) for w, o in zip(mod_w, mod_on) if o <= t and pd.notna(w)]
        xs.append(t / 1000.0)
        nlds.append(normalized_levenshtein(ref_seq, mod_seq))
    return xs, nlds
