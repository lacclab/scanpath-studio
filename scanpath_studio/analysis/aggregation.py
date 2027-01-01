"""Pure aggregation helpers for the Corpus Analysis subtabs.

Headless (no Streamlit), so they're unit-testable. They turn the filtered
words / fixations frames into the small summary tables the plot builders draw:
the per-trial-index trend and per-text read counts first. The heavy work is
plain pandas groupby; the tabs cache the results with ``@st.cache_data``.

The lower block backs the question-oriented analysis sections — *per text*
(one text, many readers), *per reader* (one reader, many trials), *per group*
(a cohort), and *group comparison* (two cohorts). Every section reads a single
`data_fields.Measure` (the shared measure picker, :data:`MEASURES`), an
aggregation (mean/median/sum) and a spread (SD/IQR/SEM/bootstrap CI), and may
z-score within reader — see :func:`aggregate_value`, :func:`spread_bounds`,
:func:`add_normalized_column`.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Collection, Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, cast

import numpy as np
import pandas as pd

from ..dataio.data_fields import MEASURES, Measure, TableKind
from ..dataio.multipart import (
    COMBINED_SCREEN,
    PART_KEY,
    SCREEN_ID,
    SCREEN_INDEX,
    combined_rows,
    counted_once,
    grouping_columns,
    has_screen_identity,
    screens_in_order,
)
from ..shared.constants import WORD_KEY
from .measures import classify_saccades, word_visits


def metric_by_trial_index(
    frame: pd.DataFrame, metric: str, *, agg: str = "mean"
) -> pd.DataFrame:
    """Average of ``metric`` per trial index across all trials.

    ``frame`` must carry a ``trial_index`` column (see
    :func:`data.derive_trial_index`) and the ``metric`` column. Each trial
    contributes its own per-trial aggregate (``agg``), then those are averaged
    within each trial index. Returns ``DataFrame[trial_index, value, sem,
    n_trials]`` sorted by trial index.
    """
    cols = {"participant_id", "trial_id", "trial_index", metric}
    if frame.empty or not cols <= set(frame.columns):
        return pd.DataFrame(columns=["trial_index", "value", "sem", "n_trials"])
    df = frame[["participant_id", "trial_id", "trial_index"]].copy()
    df["_m"] = _trend_values(frame, metric)
    df = df.dropna(subset=["trial_index", "_m"])
    if df.empty:
        return pd.DataFrame(columns=["trial_index", "value", "sem", "n_trials"])
    per_trial = (
        df.groupby(["participant_id", "trial_id", "trial_index"])["_m"]
        .agg(agg)
        .reset_index()
    )
    out = (
        per_trial.groupby("trial_index")["_m"]
        .agg(["mean", "sem", "count"])
        .reset_index()
    )
    out.columns = ["trial_index", "value", "sem", "n_trials"]
    out["sem"] = out["sem"].fillna(0.0)
    return out.sort_values("trial_index").reset_index(drop=True)


def text_read_counts(words: pd.DataFrame, text_col: str) -> pd.DataFrame:
    """Per-text participant counts: ``DataFrame[text, n_participants]`` sorted
    by count desc — used to populate the per-text heatmap picker and annotate
    sample sizes."""
    if words.empty or text_col not in words.columns or "participant_id" not in words:
        return pd.DataFrame(columns=["text", "n_participants"])
    counts = words.groupby(text_col)["participant_id"].nunique().reset_index()
    counts.columns = ["text", "n_participants"]
    return counts.sort_values("n_participants", ascending=False).reset_index(drop=True)


# =============================================================================
# Question-oriented analysis sections
# =============================================================================
#
# Everything below is pure pandas/numpy feeding ``plots.make_*`` builders, one
# tidy DataFrame per view. The shared cross-cutting controls — measure picker,
# aggregation/spread, within-reader normalization, and the min-observations
# guard — are expressed here so the figures and the CSV downloads all read the
# same numbers.


# Bundled per-word linguistic features. label → (column, is_categorical).
LINGUISTIC_FEATURES: dict[str, tuple[str, bool]] = {
    "GPT-2 surprisal": ("gpt2_surprisal", False),
    "Word frequency (wordfreq)": ("wordfreq_frequency", False),
    "Word length": ("word_length", False),
    "Word length (letters)": ("word_letters", False),
    "Part of speech": ("universal_pos", True),
}


def available_measures(
    words: pd.DataFrame, fixations: pd.DataFrame | None, *, per_word_only: bool = False
) -> list[Measure]:
    """The measures whose backing column is actually present in the data."""
    out: list[Measure] = []
    for m in MEASURES.values():
        if per_word_only and not m.per_word:
            continue
        frame = words if m.frame == TableKind.WORDS else fixations
        if frame is not None and m.column in getattr(frame, "columns", []):
            out.append(m)
    return out


def word_letters(text: pd.Series) -> pd.Series:
    """The letters in each word: its alphabetic characters, in any script,
    with punctuation, digits and combining marks not counted. Blank where the
    word has no letter (a blank cell, a number, a dash), which has no length
    in letters to plot."""
    words = text.astype("string")

    def letters(word: object) -> float:
        count = sum(ch.isalpha() for ch in word) if isinstance(word, str) else 0
        return float(count) if count else float("nan")

    # A text repeats its words once per reader: count each spelling once.
    unique = pd.unique(words.dropna())
    counts = {word: letters(word) for word in unique}
    return words.map(counts).astype("float64")


#: The features the app computes from the Words table: column → (the column
#: it reads, how). A dataset's own column of the same name wins. A dataset's
#: ``word_length`` usually counts punctuation too, so the count of letters is
#: a feature of its own.
COMPUTED_FEATURES: dict[str, tuple[str, Callable[[pd.Series], pd.Series]]] = {
    "word_letters": ("text", word_letters),
}


def feature_available(words: pd.DataFrame, column: str) -> bool:
    """Whether ``words`` brings the feature ``column`` or the column the app
    computes it from."""
    if column in words.columns:
        return True
    source = COMPUTED_FEATURES.get(column)
    return source is not None and source[0] in words.columns


def with_feature(words: pd.DataFrame, column: str) -> pd.DataFrame:
    """``words`` with the feature ``column``: the dataset's own when it has
    one, else computed (`COMPUTED_FEATURES`)."""
    if column in words.columns or column not in COMPUTED_FEATURES:
        return words
    source, compute = COMPUTED_FEATURES[column]
    if source not in words.columns:
        return words
    return words.assign(**{column: compute(words[source])})


def available_features(words: pd.DataFrame) -> dict[str, tuple[str, bool]]:
    """Linguistic features in this words frame, or computed from it."""
    if words is None or words.empty:
        return {}
    return {
        label: spec
        for label, spec in LINGUISTIC_FEATURES.items()
        if feature_available(words, spec[0])
    }


# --- Aggregation + spread primitives ----------------------------------------

_AGG_FUNCS = {"mean": np.nanmean, "median": np.nanmedian, "sum": np.nansum}


def aggregate_value(values: np.ndarray, agg: str = "mean") -> float:
    """Collapse ``values`` to a single number under ``agg`` (mean/median/sum)."""
    arr = np.asarray(values, dtype="float64")
    arr = arr[np.isfinite(arr)]
    if arr.size == 0:
        return float("nan")
    return float(_AGG_FUNCS.get(agg, np.nanmean)(arr))


def bootstrap_ci(
    values: np.ndarray,
    *,
    agg: str = "mean",
    n_boot: int = 1000,
    ci: float = 95.0,
    seed: int = 0,
) -> tuple[float, float]:
    """Percentile bootstrap CI of the ``agg`` statistic (a spread option)."""
    arr = np.asarray(values, dtype="float64")
    arr = arr[np.isfinite(arr)]
    if arr.size < 2:
        v = aggregate_value(arr, agg)
        return (v, v)
    rng = np.random.default_rng(seed)
    # Draw in the same row-major order for every batch size. Bound the
    # temporary observation and index arrays even for large groups.
    batch_size = max(1, 100_000 // arr.size)
    stats = np.empty(n_boot)
    reduce = _AGG_FUNCS.get(agg, np.nanmean)
    for start in range(0, n_boot, batch_size):
        stop = min(start + batch_size, n_boot)
        idx = rng.integers(0, arr.size, size=(stop - start, arr.size))
        stats[start:stop] = reduce(arr[idx], axis=1)
    lo = float(np.percentile(stats, (100.0 - ci) / 2.0))
    hi = float(np.percentile(stats, 100.0 - (100.0 - ci) / 2.0))
    return (lo, hi)


#: The *Spread* or *Error bars* choice that draws neither band nor error bars.
NO_SPREAD = "None"
#: What a word profile can draw around each word's value.
PROFILE_SPREADS = ("SD", "SEM", "IQR", "Bootstrap CI", NO_SPREAD)
#: Spreads that describe individual values, which cannot bracket a total.
_VALUE_SPREADS = ("SD", "SEM", "IQR")


def effective_spread(spread: str, agg: str | None) -> str:
    """The interval drawn around the selected aggregate."""
    return "Bootstrap CI" if agg == "sum" and spread in _VALUE_SPREADS else spread


def spread_bounds(
    values: np.ndarray, center: float, spread: str, *, agg: str = "mean"
) -> tuple[float, float]:
    """``(lo, hi)`` band for ``values`` around ``center`` under ``spread``.

    ``SD`` → ±1 std · ``SEM`` → ±std/√n · ``IQR`` → 25th/75th percentiles ·
    ``Bootstrap CI`` → 95 % percentile bootstrap of the aggregate. With
    ``agg="sum"`` every spread is the bootstrap interval of the sum, since the
    spread of the individual values says nothing about where a total lies.
    """
    arr = np.asarray(values, dtype="float64")
    arr = arr[np.isfinite(arr)]
    if arr.size == 0 or np.isnan(center):
        return (center, center)
    spread = effective_spread(spread, agg)
    if spread == "IQR":
        return (float(np.percentile(arr, 25)), float(np.percentile(arr, 75)))
    if spread == "Bootstrap CI":
        return bootstrap_ci(arr, agg=agg)
    sd = float(np.std(arr, ddof=1)) if arr.size > 1 else 0.0
    half = sd / float(np.sqrt(arr.size)) if spread == "SEM" else sd
    return (center - half, center + half)


def add_normalized_column(
    frame: pd.DataFrame,
    col: str,
    *,
    by: str = "participant_id",
    out_col: str | None = None,
) -> pd.DataFrame:
    """Return ``frame`` with ``col`` z-scored within each ``by`` group.

    Slow and fast readers then compare on *shape*, not absolute level. Groups of
    one (or zero variance) map to 0. ``out_col`` defaults to overwriting ``col``.
    """
    out = frame.copy()
    out_col = out_col or col
    vals = pd.to_numeric(out[col], errors="coerce")
    if by in out.columns:
        grp = vals.groupby(out[by])
        mean = grp.transform("mean")
        std = grp.transform("std")
    else:
        mean = vals.mean()
        std = vals.std()
    z = (
        (vals - mean) / std.replace(0, np.nan)
        if hasattr(std, "replace")
        else ((vals - mean) / (std or np.nan))
    )
    # `fillna(0.0)` alone conflates two different undefined-z cases: a
    # zero-variance or singleton group (where 0 *is* the group mean, so 0 is
    # right) and a genuinely missing observation, which would re-enter the
    # distribution as an exactly-average data point. Keep the first, restore NaN
    # for the second — so normalizing doesn't change how many observations there
    # are.
    out[out_col] = z.fillna(0.0).where(vals.notna())
    return out


#: Sentinel for "every screen" — only :func:`text_screen_options` passes it, to
#: enumerate the screens *before* one has been picked. It is deliberately not
#: part of the public helpers' contract: pooling across screens mixes words
#: that only share an id (see :func:`_text_subset`), so there is no
#: user-reachable way to it.
_ALL_SCREENS = object()


def text_screen_options(
    frame: pd.DataFrame, text_col: str, text_id: object
) -> list[str]:
    """The screens one text is spread over, in reading order.

    Empty for a single-screen dataset — which is every corpus without
    screen identity, so callers can treat "no options" as "there is nothing to
    pick". Ordered by ``screen_index`` when present (`multipart.screens_in_order`;
    MultiplEYE ranks it by first fixation onset, i.e. the order the reader
    actually went through the pages), else by first appearance.
    """
    if frame is None or frame.empty or not has_screen_identity(frame):
        return []
    sub = _text_subset(frame, text_col, text_id, screen_id=_ALL_SCREENS)
    if sub.empty:
        return []
    if SCREEN_INDEX in sub.columns:
        return screens_in_order(sub[SCREEN_ID].astype(str), sub[SCREEN_INDEX])
    return [str(value) for value in sub[SCREEN_ID].astype(str).unique()]


#: ``version=`` for every reading of the text, whatever words each saw.
ALL_READINGS = object()
_READING = ["participant_id", "trial_id"]


#: A group spec: each column, or tuple of columns (`READING_KEY`), mapped to
#: the values a reading must have there. Its keys are `Any`: callers key specs
#: by column names, by tuples, or both, and a `Mapping`'s key type is
#: invariant, so a `dict[str, ...]` is not a `Mapping[str | tuple, ...]`.
GroupSpec = Mapping[Any, Any]

#: One reading: its ``(participant_id, trial_id)``.
_Reading = tuple[Hashable, ...]


def _text_subset(
    frame: pd.DataFrame,
    text_col: str,
    text_id: object,
    screen_id: object = None,
    version: object = None,
) -> pd.DataFrame:
    """One text's rows, scoped to **one screen** when the frame has screens,
    and to **one word version** when its readers saw different words.

    ``word_id`` is unique only *within* a screen (which is why
    :func:`multipart.grouping_columns` appends ``screen_id``), so a per-text
    aggregation keyed on ``(text_id, word_id)`` would pool page 1's word 0 with
    page 2's — and, on MultiplEYE, with each comprehension-question screen's
    first word as well.

    ``screen_id=None`` therefore does **not** mean "all screens": on a frame with
    screen identity it scopes to the *first* screen in reading order, so a caller
    that names no screen gets a coherent single-screen answer rather than a
    silently pooled one. Frames without screen identity ignore the argument
    entirely, which is every dataset that is not multipart.

    A word id is one word only among readers who saw the same words: an answer
    order drawn per reader, or feedback on the reader's own answer, puts
    another word under it. ``version`` names the readings of one
    :func:`word_versions` entry; ``None`` scopes to the version most readings
    saw, and :data:`ALL_READINGS` keeps every reading.
    """
    sub = _text_screen_rows(frame, text_col, text_id, screen_id)
    if version is ALL_READINGS or screen_id is _ALL_SCREENS:
        return sub
    if version is None:
        versions = _word_versions(sub)
        if not versions:
            return sub
        version = versions[0]
    if not set(_READING) <= set(sub.columns):
        return sub
    return sub[
        pd.MultiIndex.from_frame(sub[_READING]).isin(
            list(cast("tuple[_Reading, ...]", version))
        )
    ]


def _text_screen_rows(
    frame: pd.DataFrame, text_col: str, text_id: object, screen_id: object = None
) -> pd.DataFrame:
    """One text's rows on one screen (see :func:`_text_subset`)."""
    if frame is None or frame.empty:
        return pd.DataFrame()
    sub = frame
    if text_col and text_col in sub.columns:
        sub = sub[sub[text_col].astype(str) == str(text_id)]
    if screen_id is _ALL_SCREENS or not has_screen_identity(sub) or sub.empty:
        return sub
    screens = sub[SCREEN_ID].astype(str)
    if screen_id is None:
        wanted = _first_screen(sub, screens)
        if wanted is None:
            return sub
    else:
        wanted = str(screen_id)
    return sub[screens == wanted]


def word_versions(
    words: pd.DataFrame, text_col: str, text_id: object, screen_id: object = None
) -> list[tuple[_Reading, ...]]:
    """The readings of one text's screen, grouped by the words they saw.

    A missing word, a changed spelling or a word under a different ID
    makes a separate version. Each entry holds its (participant, trial)
    readings. The version with most readings comes first, ties by the
    first reading. No choices are needed if they all saw the same words.
    """
    return _word_versions(_text_screen_rows(words, text_col, text_id, screen_id))


def mark_word_positions(rows: pd.DataFrame, reading: list[str]) -> None:
    """Mark the words shown in a passage, ranking words without IDs in place.

    Display and analysis compare the same positions. Blank spellings show
    no word. A different box for the same word is a layout choice.
    """
    rows["_word"] = rows["text"].astype("string").str.strip().replace({"": pd.NA})
    if "word_id" in rows:
        if WORD_KEY in rows:
            # The numbered place of a text key can change with input order.
            # Keep it for sorting, but compare the key itself across readings.
            rows["_numeric_id"] = rows["word_id"].where(rows[WORD_KEY].isna())
        rows["_blank_rank"] = _blank_id_ranks(rows, reading)


def word_position_columns(rows: pd.DataFrame) -> list[str]:
    """The supplied ID or the rank of a word with no supplied ID."""
    if WORD_KEY in rows:
        return [WORD_KEY, "_numeric_id", "_blank_rank"]
    return ["word_id", "_blank_rank"]


def _blank_id_ranks(sub: pd.DataFrame, reading: list[str]) -> np.ndarray:
    """Each shown word's place among its reading's words that have no id.

    A blank word id stays blank: it names no word, so two words without one
    are two words, not one listed twice. Each shown word (``_word``) whose id
    is missing gets its rank within its ``reading`` (the unit and reading
    columns) by line, then top to bottom, left to right, then word, 0, 1, …;
    every other row gets -1. ``y`` comes before ``x`` because ``line_idx`` is
    often one value for every row of an IA export. Without positions the word
    itself decides, so the order never depends on the order of the rows. The
    rank tells such words apart where a word id would; a row listed twice
    (same place, same word) keeps one rank, as a word id listed twice is one
    word.
    """
    rank = np.full(len(sub), -1, dtype=int)
    blank = (sub["word_id"].isna() & sub["_word"].notna()).to_numpy()
    if WORD_KEY in sub:
        blank = blank & sub[WORD_KEY].isna().to_numpy()
    if not blank.any():
        return rank
    rows = sub.loc[blank, reading].copy()
    order = [c for c in ("line_idx", "y", "x") if c in sub.columns]
    for column in order:
        rows[f"_by_{column}"] = pd.to_numeric(sub.loc[blank, column], errors="coerce")
    rows["_by_word"] = sub.loc[blank, "_word"]
    rows["_row"] = np.flatnonzero(blank)
    by = [*(f"_by_{c}" for c in order), "_by_word"]
    rows = rows.sort_values(by, kind="stable", na_position="last")
    new = (~rows.duplicated(subset=[*reading, *by])).astype(int)
    ranks = (
        new.groupby([rows[c] for c in reading], sort=False, dropna=False).cumsum() - 1
    )
    rank[rows["_row"].to_numpy()] = ranks.to_numpy()
    return rank


def word_set_keys(rows: pd.DataFrame, reading_id: np.ndarray) -> list[bytes]:
    """A local key for each reading's exact set of displayed words.

    Use the first shown spelling of each position, just as the passage
    does. Assign an integer per distinct (position, spelling) and sort
    each reading's integers to compare sets independently of row order.
    A reading with only blank spellings gets the empty set.
    """
    positions = word_position_columns(rows)
    visible = rows[[*positions, "_word"]].assign(_reading=reading_id)
    once = visible.dropna(subset=["_word"]).drop_duplicates(["_reading", *positions])
    tokens = (
        once.groupby([*positions, "_word"], sort=False, dropna=False)
        .ngroup()
        .to_numpy(dtype="int64")
    )
    groups = once["_reading"].to_numpy()
    ordered = tokens[np.lexsort((tokens, groups))]
    ends = np.cumsum(np.bincount(groups, minlength=int(reading_id.max()) + 1))
    return [part.tobytes() for part in np.split(ordered, ends[:-1])]


def _version_rows(sub: pd.DataFrame) -> pd.DataFrame:
    if sub.empty or not {*_READING, "word_id", "text"} <= set(sub.columns):
        return pd.DataFrame()
    cols = [*_READING, "word_id", WORD_KEY, "text", "line_idx", "x", "y"]
    rows = sub[[c for c in cols if c in sub]].copy()
    mark_word_positions(rows, _READING)
    return rows


def _group_word_versions(
    rows: pd.DataFrame, *, include_single: bool = False
) -> list[tuple[_Reading, ...]]:
    if rows.empty:
        return []
    ids = rows.groupby(_READING, sort=False, dropna=False).ngroup().to_numpy()
    keys = word_set_keys(rows, ids)
    readings = rows[_READING].drop_duplicates().itertuples(index=False, name=None)
    groups: dict[bytes, list[_Reading]] = {}
    for reading, key in zip(readings, keys, strict=True):
        groups.setdefault(key, []).append(reading)
    if not include_single and len(groups) == 1:
        return []
    return sorted((tuple(group) for group in groups.values()), key=len, reverse=True)


def _word_versions(sub: pd.DataFrame) -> list[tuple[_Reading, ...]]:
    return _group_word_versions(_version_rows(sub))


def word_version_options(
    words: pd.DataFrame,
    text_col: str,
    text_id: object,
    screen_id: object = None,
    *,
    include_single: bool = False,
) -> dict[str, tuple[_Reading, ...]]:
    """Name each exact word set by its content, independent of the readers.

    A recipe may be replayed after other versions disappear. In that case
    check even a sole version against the requested content.
    """
    rows = _version_rows(_text_screen_rows(words, text_col, text_id, screen_id))
    versions = _group_word_versions(rows, include_single=include_single)
    if not versions:
        return {}
    from ..dataio.data import stable_id

    # One reading has the entire set. Rank unnumbered words separately
    # so they cannot collide with an ID supplied by a reader.
    examples = {version[0]: i for i, version in enumerate(versions)}
    keep = pd.MultiIndex.from_frame(rows[_READING]).isin(list(examples))
    fields = [*_READING, *word_position_columns(rows)]
    visible = (
        rows.loc[keep, [*fields, "_word"]]
        .dropna(subset=["_word"])
        .drop_duplicates(fields)
    )
    if WORD_KEY not in visible:
        visible = visible.rename(columns={"word_id": "_numeric_id"}).assign(
            **{WORD_KEY: None}
        )
    visible["_numeric_id"] = stable_id(visible["_numeric_id"])
    fields = [*_READING, WORD_KEY, "_numeric_id", "_blank_rank", "_word"]
    content: list[list[tuple[str, str]]] = [[] for _ in versions]
    keyed: list[list[tuple[str, str, str]]] = [[] for _ in versions]
    unnamed: list[list[tuple[None, int, str]]] = [[] for _ in versions]
    for participant, trial, key, number, rank, word in visible[fields].itertuples(
        index=False, name=None
    ):
        index = examples[(participant, trial)]
        if pd.notna(key):
            keyed[index].append((WORD_KEY, str(key), word))
        elif rank == -1:
            content[index].append((number, word))
        else:
            unnamed[index].append((None, rank, word))
    return {
        hashlib.sha256(
            json.dumps(
                [*sorted(content[i]), *sorted(keyed[i]), *sorted(unnamed[i])]
            ).encode()
        ).hexdigest(): version
        for i, version in enumerate(versions)
    }


def _first_screen(sub: pd.DataFrame, screens: pd.Series) -> str | None:
    """The first screen of ``sub`` in reading order (`multipart.screens_in_order`),
    else the first seen."""
    if (
        SCREEN_INDEX in sub.columns
        and pd.to_numeric(sub[SCREEN_INDEX], errors="coerce").notna().any()
    ):
        return screens_in_order(screens.astype(str), sub[SCREEN_INDEX])[0]
    return str(screens.iloc[0]) if len(screens) else None


def shared_word_values(frame: pd.DataFrame, measure: Measure) -> pd.Series | None:
    """Rows whose value was supplied for a shared stimulus, before any reading."""
    return _shared_column_values(frame, measure.column) if measure.per_word else None


def _shared_column_values(frame: pd.DataFrame, column: str) -> pd.Series | None:
    from ..dataio.data import AOI_TRIAL_ID

    if AOI_TRIAL_ID not in frame:
        return None
    shared = frame[AOI_TRIAL_ID].notna()
    source = f"{column}_source"
    if source in frame:
        shared &= ~frame[source].eq("computed").fillna(False)
    return shared


def _measure_series(frame: pd.DataFrame, measure: Measure) -> pd.Series:
    """One reading's own finite observations, keeping recorded zeroes."""
    values = pd.to_numeric(frame[measure.column], errors="coerce")
    if measure.is_rate:
        values = values.astype("float64")
    if measure.unfixated_blank and "n_fixations" in frame:
        unfixated = pd.to_numeric(frame["n_fixations"], errors="coerce").eq(0)
        values = values.mask(unfixated.fillna(False))
    shared = shared_word_values(frame, measure)
    if shared is not None:
        values = values.mask(shared)
    return values.where(np.isfinite(values))


def _trend_values(frame: pd.DataFrame, metric: str) -> pd.Series:
    """Read a named measure by the same rules as the table it summarizes."""
    for measure in MEASURES.values():
        if measure.column == metric:
            return _measure_series(frame, measure)
    values = pd.to_numeric(frame[metric], errors="coerce")
    return values.where(np.isfinite(values))


def _overview_statistics(units: pd.Series, field: str, spread: str) -> pd.DataFrame:
    """Summarize independent contributors, leaving SD blank for a single value."""
    groups = units.groupby(level=field)
    if spread == "SD":
        # Recipes verify the exact CSV. Square before summing so a fused
        # multiply-add cannot change the last digit of the sample SD.
        mean = groups.mean()
        delta = units.sub(mean, level=field)
        squares = (delta * delta).groupby(level=field).sum(min_count=2)
        sd = np.sqrt(squares / (groups.count() - 1))
        return pd.DataFrame({"value": mean, "sd": sd})
    if spread == "Range":
        return cast("pd.DataFrame", groups.agg(value="mean", lo="min", hi="max"))
    if spread == NO_SPREAD:
        return groups.mean().to_frame("value")
    raise ValueError("Choose Range, SD or None for the overview spread.")


def corpus_overview(
    words: pd.DataFrame,
    measure: Measure,
    group_by: str | None,
    *,
    spread: str = "Range",
) -> pd.DataFrame:
    """Mean and observed range or sample SD by text or participant, or with
    ``spread="None"`` the mean alone.

    Each reading contributes its mean over finite word values across its screens.
    For a text, repeated readings are averaged within participant before taking
    the mean and spread across participants. For a participant, the spread is
    across readings. Sample SD needs at least two contributing values.
    Shared stimulus copies do not represent observations.
    Text comparisons require recorded text IDs. Groups with only missing
    values keep their row and counts.
    """
    from ..dataio.data import TEXT_ID_MAPPED, text_column

    if group_by not in ("text", "participant"):
        raise ValueError("Choose text or participant for the corpus overview.")
    # Rows without a mapped Text ID are left out below, with their own
    # message when none is mapped.
    field = (
        text_column(words, trial_fallback=True)
        if group_by == "text"
        else "participant_id"
    )
    if not measure.per_word or measure.column not in words:
        raise ValueError("The overview needs a mapped word-level measure.")
    if field is None or not {field, "participant_id", "trial_id"} <= set(words):
        raise ValueError(
            f"The Words table lacks the reading IDs needed to summarize by {group_by}."
        )
    keys = list(dict.fromkeys([field, "participant_id", "trial_id"]))
    eligible = None
    if group_by == "text" and TEXT_ID_MAPPED in words:
        mapped = words[TEXT_ID_MAPPED].fillna(False)
        if not mapped.all():
            if not mapped.any():
                raise ValueError(
                    "Comparing texts requires a mapped Text ID in the Words table."
                )
            eligible = mapped
    shared = shared_word_values(words, measure)
    if shared is not None:
        eligible = ~shared if eligible is None else eligible & ~shared
    if eligible is not None:
        columns = words.columns.intersection([*keys, measure.column, "n_fixations"])
        words = words.loc[eligible, columns]
    readings = (
        _measure_series(words, measure)
        .groupby([words[key] for key in keys])
        .agg(["mean", "count", "size"])
    )
    counts = readings.groupby(level=field).agg(
        n_readings=("mean", "count"),
        n_values=("count", "sum"),
        n_word_rows=("size", "sum"),
    )
    units = readings["mean"]
    if group_by == "text":
        units = units.groupby(level=[field, "participant_id"]).mean()
        counts["n_participants"] = units.groupby(level=field).count()
    summary = _overview_statistics(units, field, spread)
    return (
        summary.join(counts)
        .sort_values("value", ascending=False, kind="stable")
        .reset_index()
    )


# --- Per text: one text, many readers ----------------------------------------


def reading_word_contributions(
    words: pd.DataFrame,
    text_col: str,
    text_id: object,
    measure: Measure,
    *,
    normalize: bool = False,
    screen_id: object = None,
    version: object = None,
) -> pd.DataFrame:
    """Each recorded observation on the chosen screen, including missing values.

    Duplicate source rows remain distinct observations. Each finite value
    contributes to its reader's aggregate, then each reader counts once.
    """
    sub = _text_subset(words, text_col, text_id, screen_id, version)
    return _word_observations(sub, measure, normalize=normalize, include_source=True)


def _word_observations(
    sub: pd.DataFrame,
    measure: Measure,
    *,
    normalize: bool,
    include_source: bool = False,
) -> pd.DataFrame:
    """Normalized word values with the identifying columns needed by their consumer."""
    fields = (
        ("participant_id", "trial_id", SCREEN_ID, "word_id", "text")
        if include_source
        else ("participant_id", "word_id", "text")
    )
    if include_source:
        shared = shared_word_values(sub, measure)
        if shared is not None:
            sub = sub.loc[~shared]
    if sub.empty or not {"participant_id", "word_id", measure.column} <= set(sub):
        columns = [c for c in fields if c != SCREEN_ID or c in sub]
        return pd.DataFrame(
            columns=[*columns, *(["source_value"] if include_source else []), "value"]
        ).rename(columns={"text": "word_text"})
    rows = sub[[c for c in fields if c in sub]].rename(columns={"text": "word_text"})
    if include_source:
        rows["source_value"] = sub[measure.column].to_numpy()
    rows["value"] = _measure_series(sub, measure).to_numpy()
    rows = rows.dropna(subset=["word_id"])
    if normalize and not measure.is_rate:
        rows = add_normalized_column(rows, "value")
    return rows


def per_reader_word_measure(
    words: pd.DataFrame,
    text_col: str,
    text_id: object,
    measure: Measure,
    *,
    agg: str = "mean",
    normalize: bool = False,
    screen_id: object = None,
    version: object = None,
    keep_missing: bool = False,
) -> pd.DataFrame:
    """Tidy ``[participant_id, word_id, value, word_text]`` for one text.

    One row per (reader, word). ``agg`` collapses any repeated readings; values
    are optionally z-scored within reader first. ``screen_id`` picks the
    screen on a multipart text and ``version`` the word version — see
    :func:`_text_subset` for why there is no "all screens". For a heatmap,
    keep missing cells so even a word skipped by everyone has a column.
    """
    sub = _text_subset(words, text_col, text_id, screen_id, version)
    return _reader_word_aggregate(
        sub, measure, agg, normalize=normalize, keep_missing=keep_missing
    )


def _reader_word_aggregate(
    sub: pd.DataFrame,
    measure: Measure,
    agg: str,
    *,
    normalize: bool = False,
    keep_missing: bool = False,
) -> pd.DataFrame:
    df = _word_observations(sub, measure, normalize=normalize)
    if not keep_missing:
        df = df.dropna(subset=["value"])
    if df.empty:
        return pd.DataFrame(columns=["participant_id", "word_id", "value", "word_text"])
    grouped = df.groupby(["participant_id", "word_id"])
    values = grouped["value"]
    # An all-missing sum is unknown. A recorded zero still contributes.
    out = (values.sum(min_count=1) if agg == "sum" else values.agg(agg)).to_frame()
    if "word_text" in df.columns:
        out["word_text"] = grouped["word_text"].first()
    return out.reset_index()


MIN_SPREAD_READERS = 2


def cohort_word_profile(
    words: pd.DataFrame,
    text_col: str,
    text_id: object,
    measure: Measure,
    *,
    agg: str = "mean",
    spread: str = "SD",
    normalize: bool = False,
    min_readers: int = 1,
    spread_min_readers: int = MIN_SPREAD_READERS,
    screen_id: object = None,
    version: object = None,
) -> pd.DataFrame:
    """Per-word cohort centre + spread band across readers.

    Returns ``[word_id, value, lo, hi, n, enough, word_text]`` where ``value`` is
    the ``agg`` across readers of each reader's per-word value, ``lo``/``hi`` the
    ``spread`` band, ``n`` the contributing reader count and ``enough`` the
    min-readers guard. ``spread="None"`` leaves ``lo``/``hi`` out. Readers are pooled within one word version
    (``version``, see :func:`_text_subset`), so a word's value and text are
    one word's.
    """
    sub = _text_subset(words, text_col, text_id, screen_id, version)
    per = _reader_word_aggregate(sub, measure, agg, normalize=normalize)
    band = [] if spread == NO_SPREAD else ["lo", "hi"]
    cols = ["word_id", "value", *band, "n", "enough", "word_text"]
    if "word_id" not in sub or measure.column not in sub:
        return pd.DataFrame(columns=cols)
    rows = []
    # A word with no finite observation still occupies a position in the figure.
    catalog = (
        sub.dropna(subset=["word_id"]).drop_duplicates("word_id").set_index("word_id")
    )
    texts = catalog.get("text", pd.Series(dtype=str))
    for wid, grp in per.groupby("word_id"):
        vals = grp["value"].to_numpy()
        center = aggregate_value(vals, agg)
        # A single reader has no between-reader spread. Reproducing a saved
        # table uses the threshold recorded by its recipe.
        lo, hi = (
            spread_bounds(vals, center, spread, agg=agg)
            if band and np.isfinite(vals).sum() >= spread_min_readers
            else (np.nan, np.nan)
        )
        rows.append(
            {
                "word_id": wid,
                "value": center,
                "lo": lo,
                "hi": hi,
                "n": int(np.sum(~np.isnan(vals))),
                "enough": int(np.sum(~np.isnan(vals))) >= min_readers,
                "word_text": texts.get(wid, ""),
            }
        )
    for wid in catalog.index.difference(per["word_id"].unique()):
        rows.append(
            dict(
                word_id=wid,
                value=np.nan,
                lo=np.nan,
                hi=np.nan,
                n=0,
                enough=False,
                word_text=texts.get(wid, ""),
            )
        )
    return (
        pd.DataFrame(rows, columns=cols).sort_values("word_id").reset_index(drop=True)
    )


def stimulus_layouts(
    words: pd.DataFrame,
    text_col: str,
    text_id: object,
    screen_id: object = None,
    version: object = None,
) -> dict[Hashable, list[Hashable]]:
    """Readings sharing word IDs, text and placement to within one screen pixel,
    among every reading, or among those of one word ``version``
    (see :func:`_text_subset`)."""
    version = ALL_READINGS if version is None else version
    sub = _text_subset(words, text_col, text_id, screen_id, version)
    if not {"participant_id", "trial_id", "word_id"} <= set(sub) or sub.empty:
        return {}
    coordinates = [c for c in ("x", "y", "width", "height") if c in sub]
    exemplars = {}
    members: dict[Hashable, list[Hashable]] = {}
    for key, reading in sub.groupby(["participant_id", "trial_id"], sort=True):
        reading = reading.dropna(subset=["word_id"]).sort_values(
            "word_id", kind="stable"
        )
        ids = tuple(reading["word_id"])
        text = (
            tuple(reading["text"].astype("string").fillna(""))
            if "text" in reading
            else ()
        )
        boxes = reading[coordinates].to_numpy(dtype=float, na_value=np.nan)
        family = exemplars.setdefault((ids, text), [])
        for rep, layout in family:
            if np.allclose(layout, boxes, atol=1, rtol=0, equal_nan=True):
                members[rep].append(key)
                break
        else:
            family.append((key, boxes))
            members[key] = [key]
    return members


#: What `word_box_aggregate` keeps of a word: its box, its text, and how the
#: stimulus drew it, so the tint's text stands where the Scanpath view's does.
_DRAWN_WORD_COLUMNS = (
    "x",
    "y",
    "width",
    "height",
    "text",
    "line_idx",
    "stimulus_font_px",
    "stimulus_font_family",
    "stimulus_font_weight",
    "stimulus_baseline_px",
    "stimulus_center_px",
)


def word_box_aggregate(
    words: pd.DataFrame,
    text_col: str,
    text_id: object,
    measure: Measure,
    *,
    agg: str = "mean",
    screen_id: object = None,
    readings: Collection[Hashable] | None = None,
    version: object = None,
) -> pd.DataFrame:
    """One-row-per-word frame: word-box geometry + a ``value`` column = the
    ``measure`` aggregated across readers (the stimulus tint).

    Carries what draws the word (`_DRAWN_WORD_COLUMNS`) + a synthetic
    participant/trial so it feeds straight into ``plots.make_scanpath_figure``'s
    words-only path. One screen only: the boxes are measured against
    their own screen's origin, so two screens' geometry would draw on top of each
    other however the values were keyed. ``readings`` picks the readings of
    one stimulus layout (:func:`stimulus_layouts`), which saw one word
    version; without them ``version`` picks it (see :func:`_text_subset`).
    """
    if readings is not None and version is None:
        version = ALL_READINGS
    sub = _text_subset(words, text_col, text_id, screen_id, version)
    if readings is not None:
        sub = sub[
            pd.MultiIndex.from_frame(sub[["participant_id", "trial_id"]]).isin(
                cast("Collection[_Reading]", readings)
            )
        ]
        # Stable exemplar when readings differ only by subpixel rounding.
        sub = sub.sort_values(["participant_id", "trial_id"], kind="stable")
    if sub.empty or "word_id" not in sub.columns or measure.column not in sub.columns:
        return pd.DataFrame()
    geom_cols = [c for c in _DRAWN_WORD_COLUMNS if c in sub.columns]
    if not geom_cols:
        return pd.DataFrame()
    per_reader = _reader_word_aggregate(sub, measure, agg)
    out = sub.groupby("word_id")[geom_cols].first()
    out["value"] = per_reader.groupby("word_id")["value"].agg(agg)
    # A stimulus value can still tint its own box where no reading
    # contributes a measurement. Count each source box once.
    shared = shared_word_values(sub, measure)
    if shared is not None and shared.any():
        from ..dataio.data import AOI_TRIAL_ID

        boxes = sub.loc[shared].drop_duplicates([AOI_TRIAL_ID, "word_id"])
        values = _measure_series(boxes.drop(columns=AOI_TRIAL_ID), measure)
        tint = (
            boxes.assign(_value=values)
            .dropna(subset=["_value"])
            .groupby("word_id")["_value"]
            .agg(agg)
        )
        out["value"] = out["value"].fillna(tint)
    out = out.reset_index()
    out["participant_id"] = "aggregate"
    out["trial_id"] = str(text_id)
    return out


def word_measure_vs_feature(
    words: pd.DataFrame,
    text_col: str,
    text_id: object,
    measure: Measure,
    feature_col: str,
    *,
    agg: str = "mean",
    normalize: bool = False,
    screen_id: object = None,
    version: object = None,
) -> pd.DataFrame:
    """Per-word ``[word_id, value, feature, word_text]`` for a measure vs a
    bundled linguistic feature. ``value`` is the cross-reader aggregate;
    ``feature`` is the per-word feature (constant across readers), computed
    when the table has none of its own (`with_feature`)."""
    per = per_reader_word_measure(
        words,
        text_col,
        text_id,
        measure,
        agg=agg,
        normalize=normalize,
        screen_id=screen_id,
        version=version,
    )
    sub = with_feature(
        _text_subset(words, text_col, text_id, screen_id, version), feature_col
    )
    if per.empty or feature_col not in sub.columns:
        return pd.DataFrame(columns=["word_id", "value", "feature", "word_text"])
    center_agg = {"value": ("value", lambda s: aggregate_value(s.to_numpy(), agg))}
    if "word_text" in per.columns:
        # Gate on column presence — never synthesize a count under this name.
        center_agg["word_text"] = ("word_text", "first")
    center = per.groupby("word_id").agg(**center_agg).reset_index()
    feat = sub.groupby("word_id")[feature_col].first().rename("feature").reset_index()
    out = center.merge(feat, on="word_id", how="left")
    return out.dropna(subset=["value"]).reset_index(drop=True)


def pooled_word_measure_vs_feature(
    words: pd.DataFrame,
    text_col: str,
    measure: Measure,
    feature_col: str,
    *,
    agg: str = "mean",
    normalize: bool = False,
    screen_id: object = None,
) -> pd.DataFrame:
    """`word_measure_vs_feature` over every text: one row per word of each
    text, ``[text_col, screen_id, word_id, value, feature, word_text]``.

    A word that occurs twice in a text is two rows. ``screen_id`` keeps one
    screen of each text; ``None`` takes all of them. A frame without screens
    has no ``screen_id`` column. Where a screen's readers saw different words,
    it is read from the version most of them saw, as `_text_subset` does for
    one text; ``attrs["readings_left_out"]`` counts the readings of the others.
    ``normalize`` z-scores each participant over all the words kept.
    """
    from ..dataio.data import AOI_TRIAL_ID

    has_screens = has_screen_identity(words)
    where = [text_col, *([SCREEN_ID] if has_screens else [])]
    empty = pd.DataFrame(columns=[*where, "word_id", "value", "feature", "word_text"])
    words = with_feature(
        words[
            words.columns.intersection(
                [
                    *where,
                    "participant_id",
                    "word_id",
                    "trial_id",
                    WORD_KEY,
                    "text",
                    "line_idx",
                    "x",
                    "y",
                    "n_fixations",
                    AOI_TRIAL_ID,
                    measure.column,
                    f"{measure.column}_source",
                    feature_col,
                ]
            )
        ],
        feature_col,
    )
    if not {*where, "participant_id", "word_id", measure.column, feature_col} <= set(
        words
    ):
        return empty
    if has_screens and screen_id is not None:
        words = words.loc[words[SCREEN_ID].astype(str) == str(screen_id)]
    words = words.loc[words[text_col].notna()]
    if words.empty:
        return empty
    words, left_out = _most_read_versions(words, where)
    rows = words.loc[words["word_id"].notna()]
    if rows.empty:
        return empty
    values = _pool_values(rows, measure, normalize=normalize)
    keys = [*where, "word_id"]
    groups = rows.groupby(keys, sort=False, dropna=False, observed=True)
    # Each word as a number: the text columns are compared once, not again
    # for each statistic.
    word = groups.ngroup().rename("word")
    measured = values.notna()
    by_reader = (
        values[measured]
        .groupby([word[measured], rows.loc[measured, "participant_id"]], observed=True)
        .agg(agg)
    )
    first = (~word.duplicated()).to_numpy()
    out = rows.loc[first, keys].set_axis(word[first], axis="index")
    out["value"] = by_reader.groupby(level="word").agg(agg)
    out["feature"] = rows[feature_col].groupby(word).first()
    if "text" in rows:
        out["word_text"] = rows["text"].groupby(word).first()
    out = out.dropna(subset=["value"])
    out = out.sort_values(
        [*where, "word_id"],
        kind="stable",
        key=lambda s: s if s.name == "word_id" else s.astype(str),
    )
    order = [c for c in empty.columns if c in out]
    out = out[order].reset_index(drop=True)
    out.attrs["readings_left_out"] = left_out
    return out


def _group_numbers(rows: pd.DataFrame, by: list[str]) -> np.ndarray:
    """Each row's group by ``by``, numbered in the order the groups come."""
    groups = rows.groupby(by, sort=False, dropna=False, observed=True)
    return groups.ngroup().to_numpy()


def _most_read_versions(
    words: pd.DataFrame, where: list[str]
) -> tuple[pd.DataFrame, int]:
    """``words`` with each text's screen (``where``) cut to the word version
    most of its readings saw, and how many readings that leaves out."""
    if not {*_READING, "text"} <= set(words):
        return words, 0
    by = [*where, *_READING]
    columns = [*by, "word_id", WORD_KEY, "text", "line_idx", "x", "y"]
    rows = words[words.columns.intersection(columns)].copy()
    mark_word_positions(rows, by)
    # Every reading of every text in one pass: a loop over the texts costs
    # several ms for each of them.
    reading = _group_numbers(rows, by)
    first_rows = np.unique(reading, return_index=True)[1]
    readings = pd.DataFrame(
        {
            "screen": _group_numbers(rows, where)[first_rows],
            "version": pd.factorize(np.array(word_set_keys(rows, reading), object))[0],
        }
    )
    # Of two versions read equally often, the first one listed.
    sizes = readings.groupby(["screen", "version"], sort=False).size()
    most_read = (
        sizes.sort_values(ascending=False, kind="stable")
        .reset_index()
        .drop_duplicates("screen")
        .set_index("screen")["version"]
    )
    kept = (readings["version"] == readings["screen"].map(most_read)).to_numpy()
    return words.loc[np.take(kept, reading)], int((~kept).sum())


#: ``(rate, readers behind it, min-readers verdict)`` for each series
#: :func:`word_rate_profile` returns.
RATE_SERIES = (
    ("skip_rate", "n_skip", "enough_skip"),
    ("regression_in_rate", "n_regression_in", "enough_regression_in"),
)
RATE_SERIES_COLUMNS = (
    "skip_rate",
    "regression_in_rate",
    "n_skip",
    "n_regression_in",
    "enough_skip",
    "enough_regression_in",
)


def word_rate_profile(
    words: pd.DataFrame,
    text_col: str,
    text_id: object,
    *,
    min_readers: int = 1,
    screen_id: object = None,
    version: object = None,
) -> pd.DataFrame:
    """Per-word skip / regression-in rates across readers, within one word
    version (see :func:`_text_subset`).

    Returns ``[word_id, skip_rate, regression_in_rate, n_skip, n_regression_in,
    enough_skip, enough_regression_in, word_text]``. Each rate has its own
    denominator: ``n_*`` counts the readers who *reported* that flag for the
    word — a missing flag is no observation, not a "no" — and ``enough_*``
    applies ``min_readers`` to that count alone, since a dataset can record
    skips for every word and regressions only for the ones read in first pass.
    """
    sub = _text_subset(words, text_col, text_id, screen_id, version)
    cols = ["word_id", *RATE_SERIES_COLUMNS, "word_text"]
    if sub.empty or "word_id" not in sub.columns:
        return pd.DataFrame(columns=cols)
    work = sub[["word_id"]].copy()
    for key, dst in (("skip", "skip_rate"), ("reg_in", "regression_in_rate")):
        measure = MEASURES[key]
        work[dst] = (
            _measure_series(sub, measure).to_numpy()
            if measure.column in sub
            else np.nan
        )
    if "text" in sub.columns:
        work["word_text"] = sub["text"].to_numpy()
    # Collapse to one row per (word, reader) FIRST, the way per_reader_word_measure
    # does. Without it `n` counts rows, so a reader who read the text twice counts
    # as two readers and clears a min_readers guard they shouldn't — and the rates
    # below are row-weighted, over-counting whoever re-read.
    if "participant_id" in sub.columns:
        work["participant_id"] = sub["participant_id"].to_numpy()
        text_by_word = (
            work.groupby("word_id")["word_text"].first()
            if "word_text" in work.columns
            else None
        )
        work = work.groupby(["word_id", "participant_id"], as_index=False).mean(
            numeric_only=True
        )
        if text_by_word is not None:
            work["word_text"] = work["word_id"].map(text_by_word)
    grouped = work.groupby("word_id")
    # `count` is the readers with a value: the per-reader mean is NaN only for
    # a reader who reported nothing for that word.
    out = grouped.agg(
        skip_rate=("skip_rate", "mean"),
        regression_in_rate=("regression_in_rate", "mean"),
        n_skip=("skip_rate", "count"),
        n_regression_in=("regression_in_rate", "count"),
    ).reset_index()
    if "word_text" in work.columns:
        out = out.merge(
            grouped["word_text"].first().reset_index(), on="word_id", how="left"
        )
    else:
        out["word_text"] = ""
    for _rate, n, enough in RATE_SERIES:
        out[enough] = out[n] >= max(int(min_readers), 1)
    return out[cols].sort_values("word_id").reset_index(drop=True)


# --- Per reader: one reader, many trials ------------------------------------


def _pool_values(
    frame: pd.DataFrame, measure: Measure, *, normalize: bool
) -> pd.Series:
    """The measure on every row of ``frame``, aligned to its index.

    With ``normalize`` each participant is z-scored once over all of their rows
    in ``frame``. A caller that splits the frame into groups takes the groups
    from this series, so a participant who is in both groups keeps the
    difference between them instead of being centred at 0 in each.
    """
    values = _measure_series(frame, measure)
    if normalize and not measure.is_rate:
        work = pd.DataFrame({"_m": values})
        if "participant_id" in frame.columns:
            work["participant_id"] = frame["participant_id"]
        values = add_normalized_column(work, "_m")["_m"]
    return values


def measure_values(
    frame: pd.DataFrame, measure: Measure, *, normalize: bool = False
) -> np.ndarray:
    """Flat array of a measure's values (for distribution plots)."""
    if frame is None or frame.empty or measure.column not in frame.columns:
        return np.array([], dtype="float64")
    return _pool_values(frame, measure, normalize=normalize).dropna().to_numpy()


def _group_values(
    frame: pd.DataFrame | None,
    measure: Measure,
    specs: Sequence[GroupSpec],
    *,
    normalize: bool,
) -> list[np.ndarray]:
    """A measure's values for each group ``spec``, z-scored over ``frame`` first."""
    if frame is None or frame.empty or measure.column not in frame.columns:
        return [np.array([], dtype="float64") for _ in specs]
    values = _pool_values(frame, measure, normalize=normalize)
    return [
        values[group_mask(frame, spec).to_numpy()].dropna().to_numpy() for spec in specs
    ]


def reader_means(frame: pd.DataFrame, measure: Measure) -> np.ndarray | None:
    """One value per reader — the mean of their observations.

    The unit the Groups summary compares. Every word or fixation of one reader
    is correlated with that reader's others, so pooling the observations
    (``measure_values``) would let one reader's 1 307 words outweigh another
    reader's 200. ``None`` when the frame names no readers, so the caller can
    say it is falling back to observations.
    """
    if frame is None or frame.empty or measure.column not in frame.columns:
        return np.array([], dtype="float64")
    if "participant_id" not in frame.columns:
        return None
    values = pd.Series(_measure_series(frame, measure).to_numpy(), index=frame.index)
    means = values.groupby(frame["participant_id"].astype(str)).mean()
    return means.dropna().to_numpy(dtype="float64")


def reader_vs_cohort_values(
    frame: pd.DataFrame,
    participant_id: object,
    measure: Measure,
    *,
    normalize: bool = False,
) -> dict[str, np.ndarray]:
    """``{"This participant": …, "Cohort": …}`` value arrays for a measure."""
    if frame is None or frame.empty or "participant_id" not in frame.columns:
        return {}
    work = frame[["participant_id"]].assign(_m=_measure_series(frame, measure))
    if normalize and not measure.is_rate:
        work = add_normalized_column(work, "_m")
    is_target = work["participant_id"].astype(str) == str(participant_id)
    out: dict[str, np.ndarray] = {}
    me = work.loc[is_target, "_m"].dropna().to_numpy()
    others = work.loc[~is_target, "_m"].dropna().to_numpy()
    if me.size:
        out["This participant"] = me
    if others.size:
        out["Cohort"] = others
    return out


#: How a summary's reading time was measured (`reading_time_source`).
READING_TIME_RECORDED = "recorded"
READING_TIME_ESTIMATED = "estimate (summed fixation durations; no timestamps)"


def _finite_observations(frame: pd.DataFrame, column: str) -> pd.Series:
    """A missing measurement cannot contribute to a count, mean or total."""
    if column not in frame:
        return pd.Series(np.nan, index=frame.index)
    values = pd.to_numeric(frame[column], errors="coerce").astype("float64")
    return values.where(np.isfinite(values))


def _trial_reading_time_ms(fixations: pd.DataFrame) -> pd.DataFrame:
    """Per-reading (and per-screen) reading time in ms, and how it was measured.

    Recorded timestamps give the span, last fixation end − first fixation
    start. Without them — no timestamp column, or one normalization numbered
    0, 1, 2, … because the table had no onset (``data.TIMESTAMP_SYNTHESIZED``)
    — it is the sum of the fixations' durations: an estimate that leaves out
    every gap between them, so ``reading_time_source`` says so. A reading with
    only some onsets is summed too."""
    from ..dataio.data import synthesized_onset_mask

    columns = ["reading_time_ms", "reading_time_source"]
    if fixations.empty or not {"participant_id", "trial_id"} <= set(fixations.columns):
        return pd.DataFrame(columns=["participant_id", "trial_id", *columns])
    keys = grouping_columns(fixations)
    df = fixations[keys].copy()
    dur = _finite_observations(fixations, "duration_ms")
    df["_d"] = dur
    df["_synth"] = synthesized_onset_mask(fixations)
    if "timestamp_ms" in fixations.columns:
        ts = pd.to_numeric(fixations["timestamp_ms"], errors="coerce")
        df["_start"] = ts
        df["_end"] = ts + dur
    else:
        df["_start"] = df["_end"] = np.nan
    grp = df.groupby(keys)
    estimated = grp["_synth"].any()
    # A measured span needs the last fixation's end. A sum requires every
    # duration, including those in the middle of a reading.
    df["_unknown_end"] = df["_start"].eq(grp["_start"].transform("max")) & dur.isna()
    span = (grp["_end"].max() - grp["_start"].min()).mask(grp["_unknown_end"].any())
    summed = grp["_d"].sum(min_count=1).where(grp["_d"].count() == grp.size())
    out = pd.DataFrame(
        {
            "reading_time_ms": summed.where(estimated, span),
            "reading_time_source": np.where(
                estimated, READING_TIME_ESTIMATED, READING_TIME_RECORDED
            ),
        }
    )
    return out.reset_index()


def _first_present(frame: pd.DataFrame, columns: Sequence[str]) -> object:
    """First non-null value from the first available column."""
    if frame is None or frame.empty:
        return None
    for column in columns:
        if column not in frame.columns:
            continue
        values = frame[column].dropna()
        if not values.empty:
            return values.iloc[0]
    return None


def _as_accuracy(value: object) -> float | None:
    """Coerce common correctness encodings to 0/1 without guessing blanks."""
    if value is None or pd.isna(value):
        return None
    if isinstance(value, (bool, np.bool_)):
        return float(value)
    if isinstance(value, (int, float, np.integer, np.floating)):
        return float(bool(value))
    text = str(value).strip().lower()
    if text in {"true", "t", "yes", "y", "correct", "1"}:
        return 1.0
    if text in {"false", "f", "no", "n", "incorrect", "0"}:
        return 0.0
    return None


def _run_summary(fixations: pd.DataFrame, n_words: int) -> dict[str, float]:
    """Run/refixation and first-pass/rereading stats for one ordered trial.

    A run is a contiguous visit to one word. The first run on each word belongs
    to first pass; later visits are rereading. This works on normalized streams
    without requiring a corpus-specific ``pass_index`` convention.
    """
    if fixations.empty or "word_id" not in fixations.columns:
        return {}
    from ..dataio.data import in_fixation_order

    fx = in_fixation_order(fixations)
    word = pd.to_numeric(fx["word_id"], errors="coerce").astype("float64")
    valid = word.notna()
    if not bool(valid.any()):
        return {}
    run_id = word_visits(word)
    visits = pd.DataFrame(
        {
            "word_id": word.to_numpy(),
            "run_id": run_id.to_numpy(),
            "duration_ms": _finite_observations(fx, "duration_ms").to_numpy(),
        },
        index=fx.index,
    ).loc[valid]
    runs = (
        visits.groupby(["word_id", "run_id"], sort=False)
        .agg(
            duration_ms=("duration_ms", "sum"),
            n_fixations=("duration_ms", "size"),
            timed=("duration_ms", "count"),
        )
        .reset_index()
    )
    runs.loc[runs["n_fixations"] != runs["timed"], "duration_ms"] = np.nan
    runs["visit_index"] = runs.groupby("word_id", sort=False).cumcount()
    first = runs["visit_index"] == 0
    denominator = n_words or int(runs["word_id"].nunique())
    # A reading without durations has run counts, but no times to add up.
    timed = bool(visits["duration_ms"].notna().any())
    return {
        "nrun": len(runs),
        "first_pass_ms": float(runs.loc[first, "duration_ms"].sum(skipna=False))
        if timed
        else np.nan,
        "rereading_ms": float(runs.loc[~first, "duration_ms"].sum(skipna=False))
        if timed
        else np.nan,
        "refixation_rate": float(
            (runs.loc[first, "n_fixations"] > 1).sum() / denominator
        )
        if denominator
        else np.nan,
    }


def trial_summary_table(words: pd.DataFrame, fixations: pd.DataFrame) -> pd.DataFrame:
    """One export-ready summary row per trial screen (per trial on single-screen data).

    Includes the standard reading totals plus run-derived refixation and
    first-pass/rereading measures. Missing source concepts stay absent/NaN
    rather than being silently invented (for example blink count). A combined
    screen has a row of its own, marked ``combined_screen``, since its
    fixations are in the separate screens' rows too.
    """
    source = fixations if fixations is not None and not fixations.empty else words
    key_columns = grouping_columns(source)
    rows = [
        _trial_summary_row(
            dict(zip(key_columns, identity)), words, fixations, key_columns
        )
        for identity in _trial_identities(key_columns, words, fixations)
    ]
    return pd.DataFrame(rows)


def _trial_identities(
    key_columns: list[str], words: pd.DataFrame, fixations: pd.DataFrame
) -> list[tuple[str, ...]]:
    """Each trial screen's ``key_columns`` values, as text, in the order the
    fixations and then the words first show them."""
    keys: list[tuple[str, ...]] = []
    for frame in (fixations, words):
        if frame is None or frame.empty or not set(key_columns) <= set(frame.columns):
            continue
        pairs = frame[key_columns].drop_duplicates()
        keys.extend(tuple(str(value) for value in row) for row in pairs.to_numpy())
    return list(dict.fromkeys(keys))


def _trial_slice(
    frame: pd.DataFrame | None, key_columns: list[str], selected: dict[str, str]
) -> pd.DataFrame:
    """``frame``'s rows whose ``key_columns`` read as ``selected``; an empty
    frame when it has none of them or lacks a key column."""
    if frame is None or frame.empty or not set(key_columns) <= set(frame.columns):
        return pd.DataFrame()
    mask = pd.Series(True, index=frame.index)
    for column, value in selected.items():
        mask &= frame[column].astype(str) == value
    return frame[mask]


def _trial_summary_row(
    selected: dict[str, str],
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    key_columns: list[str],
) -> dict[str, Any]:
    """`trial_summary_table`'s row for the trial screen ``selected`` names."""
    fx = _trial_slice(fixations, key_columns, selected)
    wd = _trial_slice(words, key_columns, selected)
    row: dict[str, Any] = dict(selected)
    text_id = _first_present(wd if not wd.empty else fx, ("text_id", "unique_text_id"))
    if text_id is not None:
        row["text_id"] = text_id
    for frame in (fx, wd):
        if COMBINED_SCREEN in frame.columns:
            row[COMBINED_SCREEN] = bool(combined_rows(frame).any())
            break
    n_words = (
        int(wd["word_id"].nunique()) if not wd.empty and "word_id" in wd.columns else 0
    )
    row["n_words"] = n_words
    if not fx.empty and "excluded" in fx.columns:
        fx = fx.loc[~fx["excluded"].fillna(False).astype(bool)]
    if not fx.empty:
        row.update(_trial_fixation_summary(fx, wd, n_words))
    if not wd.empty:
        row.update(_trial_word_rates(wd))
    if "regression_in_rate" not in row and "regression_rate" in row:
        row["regression_in_rate"] = row["regression_rate"]
        row["n_regression_in"] = row["n_regression_flags"]
    reading_ms = row.get("reading_time_ms")
    if n_words and reading_ms and reading_ms > 0:
        row["wpm"] = float(n_words / (reading_ms / 60000.0))
    # From the words where they carry it; the per-word measures keep no
    # trial columns, so a measured words table leaves it to the fixations.
    accuracy = ("is_correct", "question_correct")
    has_accuracy = not wd.empty and any(c in wd.columns for c in accuracy)
    correct = _as_accuracy(_first_present(wd if has_accuracy else fx, accuracy))
    if correct is not None:
        row["question_correct"] = correct
    return row


def _fixation_means(fx: pd.DataFrame) -> dict[str, float]:
    """Means and their own denominators, for a reader or one trial screen."""
    out: dict[str, float] = {"n_fixations": len(fx)}
    for column, result, count in (
        ("duration_ms", "mean_fixation_ms", "n_timed_fixations"),
        ("saccade_amplitude", "mean_saccade_px", "n_saccade_amplitudes"),
        ("is_regression", "regression_rate", "n_regression_flags"),
    ):
        if column not in fx:
            continue
        values = _finite_observations(fx, column)
        out[count] = int(values.count())
        out[result] = float(values.mean())
        if column == "duration_ms":
            out["total_fixation_ms"] = float(values.sum(skipna=False))
    return out


def _trial_fixation_summary(
    fx: pd.DataFrame, wd: pd.DataFrame, n_words: int
) -> dict[str, Any]:
    """One trial screen's fixation measures: counts, durations, saccades,
    regressions, reading time, runs and blinks, for those its columns carry."""
    out: dict[str, Any] = _fixation_means(fx)
    out.update(_trial_saccade_summary(fx, wd))
    reading = _trial_reading_time_ms(fx)
    if not reading.empty:
        out["reading_time_ms"] = float(reading.iloc[0]["reading_time_ms"])
        out["reading_time_source"] = reading.iloc[0]["reading_time_source"]
    out.update(_run_summary(fx, n_words))
    out.update(_trial_blink_count(fx))
    return out


def _trial_saccade_summary(fx: pd.DataFrame, wd: pd.DataFrame) -> dict[str, float]:
    """One trial screen's mean saccade amplitude and mean forward saccade
    amplitude; empty when its fixations carry no amplitude."""
    out: dict[str, float] = {}
    amplitude = _finite_observations(fx, "saccade_amplitude")
    if not amplitude.notna().any():
        return out
    regression = (
        pd.to_numeric(
            fx.get("is_regression", pd.Series(False, index=fx.index)),
            errors="coerce",
        )
        .fillna(0)
        .astype(bool)
    )
    # "forward" is not simply "not a regression" — the sweep
    # back to the start of the next line advances in reading order
    # but is a line-length leftward jump, and counting it would put
    # the demo's mean forward saccade at 270 px instead of 172.
    # `saccade_amplitude` is the saccade *into* each fixation, while
    # `classify_saccades` labels the one *out of* it, hence the shift.
    progressive = ~regression
    # A sweep is a line change, so it needs the boxes' geometry; a
    # words table without it keeps the plain progressive split.
    if not wd.empty and {"y", "height"} <= set(wd.columns):
        from ..dataio.data import in_fixation_order

        order = in_fixation_order(fx).index
        outgoing = classify_saccades(fx, wd).reindex(order)
        incoming = pd.Series(outgoing.shift(1).to_numpy(), index=order).reindex(
            fx.index
        )
        progressive &= incoming.ne("return_sweep")
    forward = amplitude[progressive]
    if forward.notna().any():
        out["n_forward_saccades"] = int(forward.count())
        out["mean_forward_saccade_px"] = float(forward.mean())
    return out


def _trial_blink_count(fx: pd.DataFrame) -> dict[str, float | int]:
    """One trial screen's ``blink_count``: the largest recorded count, else the
    fixations flagged ``is_blink``; empty when it carries neither."""
    if "blink_count" in fx.columns:
        blink = pd.to_numeric(fx["blink_count"], errors="coerce").dropna()
        return {} if blink.empty else {"blink_count": float(blink.max())}
    if "is_blink" in fx.columns:
        return {
            "blink_count": int(
                pd.to_numeric(fx["is_blink"], errors="coerce")
                .fillna(0)
                .astype(bool)
                .sum()
            )
        }
    return {}


def _trial_word_rates(wd: pd.DataFrame) -> dict[str, float]:
    """One trial screen's skip and incoming-regression rates, for the flags its
    words carry."""
    out: dict[str, float] = {}
    for key, rate, count in (
        ("skip", "skip_rate", "n_skip"),
        ("reg_in", "regression_in_rate", "n_regression_in"),
    ):
        measure = MEASURES[key]
        if measure.column in wd:
            values = _measure_series(wd, measure)
            out[count] = int(values.count())
            out[rate] = float(values.mean())
    return out


def reader_summary(
    words: pd.DataFrame, fixations: pd.DataFrame, participant_id: object
) -> dict[str, float | str]:
    """Compact reading-profile stats for one reader.

    WPM, mean fixation duration, fixation count, regression rate, skip rate,
    mean saccade amplitude, trial count — computed from whatever columns exist.
    Each fixation and word counts once (`multipart.counted_once`).
    """
    return _summary_row(counted_once(words), counted_once(fixations), participant_id)


def _reader_trials(trial_summary: pd.DataFrame, pid: str) -> pd.DataFrame:
    """``pid``'s rows of a `trial_summary_table`: the same rows, in the same
    order, as that table built from ``pid``'s rows of its tables alone, since
    each row is computed from its own trial only."""
    if trial_summary.empty or "participant_id" not in trial_summary.columns:
        return pd.DataFrame()
    return trial_summary.loc[trial_summary["participant_id"].astype(str) == str(pid)]


def _summary_row(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    pid: object,
    *,
    trial_summary: pd.DataFrame | None = None,
) -> dict[str, float | str]:
    out: dict[str, float | str] = {"participant_id": str(pid)}
    fx = (
        fixations[fixations["participant_id"].astype(str) == str(pid)]
        if not fixations.empty and "participant_id" in fixations.columns
        else pd.DataFrame()
    )
    wd = (
        words[words["participant_id"].astype(str) == str(pid)]
        if not words.empty and "participant_id" in words.columns
        else pd.DataFrame()
    )
    if not fx.empty:
        out["n_trials"] = (
            int(fx.groupby(["participant_id", "trial_id"]).ngroups)
            if {"participant_id", "trial_id"} <= set(fx.columns)
            else 0
        )
        out.update(_fixation_means(fx))
        rt = _trial_reading_time_ms(fx)
        total_ms = float(
            pd.to_numeric(rt["reading_time_ms"], errors="coerce").sum(skipna=False)
        )
        # A word is identified by its screen too — MultiplEYE restarts
        # `word_id` on every page, so (trial, word) alone would fold a trial's
        # pages onto each other and under-count the words read per minute.
        n_words = (
            int(wd.groupby(grouping_columns(wd, include_word=True)).ngroups)
            if not wd.empty and {"trial_id", "word_id"} <= set(wd.columns)
            else 0
        )
        if total_ms > 0 and n_words:
            out["wpm"] = float(n_words / (total_ms / 60000.0))
            out["reading_time_source"] = (
                READING_TIME_ESTIMATED
                if (rt["reading_time_source"] == READING_TIME_ESTIMATED).any()
                else READING_TIME_RECORDED
            )
        trials = (
            trial_summary_table(wd, fx)
            if trial_summary is None
            else _reader_trials(trial_summary, str(pid))
        )
        if not trials.empty:
            out.update(_reader_trial_totals(trials))
    if not wd.empty and "first_pass_skip_flag" in wd.columns:
        skip = _measure_series(wd, MEASURES["skip"])
        out["n_skip"] = int(skip.count())
        out["skip_rate"] = float(skip.mean())
    return out


def _reader_trial_totals(trials: pd.DataFrame) -> dict[str, float]:
    """A reader's totals over the rows of `trial_summary_table`, then the means
    of its per-trial rates, for the columns the rows carry values in."""
    out: dict[str, float] = {}
    for column in (
        "blink_count",
        "nrun",
        "first_pass_ms",
        "rereading_ms",
        "n_question_correct",
    ):
        source = "question_correct" if column == "n_question_correct" else column
        if source in trials.columns:
            values = pd.to_numeric(trials[source], errors="coerce")
            if column in ("first_pass_ms", "rereading_ms"):
                # A missing time cannot make a reader's total shorter.
                out[column] = float(values.sum(skipna=False))
            elif values.notna().any():
                out[column] = float(values.sum())
    for column in (
        "mean_forward_saccade_px",
        "refixation_rate",
        "regression_in_rate",
        "comprehension_accuracy",
    ):
        source = "question_correct" if column == "comprehension_accuracy" else column
        if source in trials.columns:
            values = pd.to_numeric(trials[source], errors="coerce").dropna()
            if not values.empty:
                out[column] = float(values.mean())
                out[f"n_{column}_trials"] = len(values)
    return out


def cohort_summary_table(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    *,
    participants: Sequence[Any] | None = None,
    trial_summary: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """One summary row per reader.

    ``trial_summary`` is `trial_summary_table` of these same ``words`` and
    ``fixations``, when the caller has built it already: each reader's trial
    totals are read from it instead of summarized again. Each fixation and
    word counts once: a combined screen's rows are left out.
    """
    words, fixations = (
        frame if frame is None else counted_once(frame) for frame in (words, fixations)
    )
    if trial_summary is not None:
        trial_summary = counted_once(trial_summary)
    pids: list[Any] = []
    for frame in (fixations, words):
        if frame is not None and not frame.empty and "participant_id" in frame.columns:
            pids = list(pd.unique(frame["participant_id"].astype(str)))
            break
    if participants is not None:
        keep = {str(p) for p in participants}
        pids = [p for p in pids if p in keep]
    if not pids:
        return pd.DataFrame()
    rows = [
        _summary_row(words, fixations, p, trial_summary=trial_summary) for p in pids
    ]
    return pd.DataFrame(rows)


def reader_summary_table(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    *,
    participants: Sequence[Any] | None = None,
    trial_summary: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """First-class per-reader summary table.

    The public name for :func:`cohort_summary_table`.
    """
    return cohort_summary_table(
        words, fixations, participants=participants, trial_summary=trial_summary
    )


def summary_inputs(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    *,
    cache_measures: bool = True,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """``(measured words, analysis fixations)`` the derived tables are built
    from: the per-word measures (`data.compute_word_metrics`: the ones the
    words brought, the rest computed) and the fixations assigned to words,
    with runs and saccades. Either is passed through as given when the other
    table is empty. ``cache_measures=False`` leaves the measures out of
    `compute_word_metrics`' per-trial cache, for a caller that caches a whole
    corpus' result itself."""
    from ..dataio.data import compute_word_metrics, measured_words
    from .measures import assign_fixations_to_words, enrich_fixations

    if fixations.empty or words.empty:
        return words, fixations
    measure = compute_word_metrics if cache_measures else measured_words
    return (
        measure(words, fixations),
        enrich_fixations(assign_fixations_to_words(fixations, words)),
    )


def derived_tables(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    *,
    raw_gaze: pd.DataFrame | None = None,
    pixels_per_degree: float | None = None,
    short_policy: str = "Off",
    reader_summary: bool = True,
) -> dict[str, pd.DataFrame]:
    """The derived analysis tables, one builder for every surface: the 🗂️ Data
    page, ``api.analysis_tables`` / ``scanpath-studio analyze`` and the Export
    bundle's analysis family.

    Returns ``fixations`` (assigned to words, with runs and saccades),
    ``saccades``, ``sentence_measures``, ``trial_summary``, ``reader_summary``
    (left out with ``reader_summary=False``, for a caller that totals it over
    more trials than these), ``characters`` and ``cleaning_qa``. The sentence
    and summary tables are built from :func:`summary_inputs`, so a summary has
    its skip and regression rates whether or not the dataset brought them.
    """
    from .preprocessing import (
        character_grid,
        cleaning_report,
        saccade_table,
        sentence_measures,
    )

    measured, analysis_fixations = summary_inputs(words, fixations)
    enriched = analysis_fixations is not fixations
    # Built once: the reader summary totals the same per-trial rows.
    trial_summary = trial_summary_table(measured, analysis_fixations)
    tables = {
        "fixations": analysis_fixations,
        "saccades": saccade_table(
            analysis_fixations,
            pixels_per_degree=pixels_per_degree,
            raw_gaze=raw_gaze,
            words=words,
        ),
        "sentence_measures": sentence_measures(
            measured, analysis_fixations, runs_numbered=enriched
        ),
        "trial_summary": trial_summary,
        "reader_summary": reader_summary_table(
            measured, analysis_fixations, trial_summary=trial_summary
        )
        if reader_summary
        else None,
        "characters": character_grid(words),
        "cleaning_qa": cleaning_report(analysis_fixations, short_policy=short_policy),
    }
    return {
        name: _with_combined_flag(table, words, fixations)
        for name, table in tables.items()
        if table is not None
    }


def _with_combined_flag(table: pd.DataFrame, *sources: pd.DataFrame) -> pd.DataFrame:
    """``table``, one with a row per screen, saying which are combined screens
    (`multipart.COMBINED_SCREEN`) when ``sources`` do, so that whoever adds its
    rows up can leave them out."""
    marked = [f for f in sources if COMBINED_SCREEN in f.columns and not f.empty]
    keys = list(PART_KEY)
    if not marked or COMBINED_SCREEN in table or not set(keys) <= set(table.columns):
        return table
    combined = pd.concat([f.loc[combined_rows(f), keys] for f in marked])
    parts = pd.MultiIndex.from_frame(combined.astype(str))
    own = pd.MultiIndex.from_frame(table[keys].astype(str))
    return table.assign(**{COMBINED_SCREEN: own.isin(parts)})


def metric_over_time(
    fixations: pd.DataFrame,
    measure: Measure,
    *,
    participant_id: object = None,
    by: str = "order_in_trial",
) -> pd.DataFrame:
    """Mean of a per-fixation measure vs within-trial index.

    Returns ``[x, value, sem, n]``. ``by`` is ``order_in_trial`` (default) or
    ``timestamp_ms``. Filtered to ``participant_id`` when given.
    """
    if (
        fixations.empty
        or measure.column not in fixations.columns
        or by not in fixations
    ):
        return pd.DataFrame(columns=["x", "value", "sem", "n"])
    fx = fixations
    if participant_id is not None and "participant_id" in fx.columns:
        fx = fx[fx["participant_id"].astype(str) == str(participant_id)]
    df = pd.DataFrame(
        {
            "x": pd.to_numeric(fx[by], errors="coerce"),
            "_m": _measure_series(fx, measure).to_numpy(),
        }
    ).dropna()
    if df.empty:
        return pd.DataFrame(columns=["x", "value", "sem", "n"])
    out = df.groupby("x")["_m"].agg(["mean", "sem", "count"]).reset_index()
    out.columns = ["x", "value", "sem", "n"]
    out["sem"] = out["sem"].fillna(0.0)
    return out.sort_values("x").reset_index(drop=True)


def saccade_vs_duration(
    fixations: pd.DataFrame, *, participant_id: object = None
) -> pd.DataFrame:
    """``[duration_ms, saccade_amplitude]`` rows for the oculomotor scatter."""
    need = {"duration_ms", "saccade_amplitude"}
    if fixations.empty or not need <= set(fixations.columns):
        return pd.DataFrame(columns=["duration_ms", "saccade_amplitude"])
    fx = fixations
    if participant_id is not None and "participant_id" in fx.columns:
        fx = fx[fx["participant_id"].astype(str) == str(participant_id)]
    out = pd.DataFrame(
        {
            "duration_ms": _finite_observations(fx, "duration_ms"),
            "saccade_amplitude": _finite_observations(fx, "saccade_amplitude"),
        }
    ).dropna()
    return out.reset_index(drop=True)


def progressive_regressive_counts(
    fixations: pd.DataFrame, *, participant_id: object = None
) -> pd.DataFrame:
    """Per-trial progressive / regressive saccade counts + share.

    Returns ``[trial_id, progressive, regressive, regression_share]``.
    """
    cols = ["trial_id", "progressive", "regressive", "regression_share"]
    if (
        fixations.empty
        or "is_regression" not in fixations.columns
        or "trial_id" not in fixations.columns
    ):
        return pd.DataFrame(columns=cols)
    fx = fixations
    if participant_id is not None and "participant_id" in fx.columns:
        fx = fx[fx["participant_id"].astype(str) == str(participant_id)]
    if fx.empty:
        return pd.DataFrame(columns=cols)
    reg = pd.to_numeric(fx["is_regression"], errors="coerce").fillna(0).astype(bool)
    df = pd.DataFrame({"trial_id": fx["trial_id"].to_numpy(), "_reg": reg.to_numpy()})
    out = df.groupby("trial_id")["_reg"].agg(["sum", "size"]).reset_index()
    out.columns = ["trial_id", "regressive", "_total"]
    out["progressive"] = out["_total"] - out["regressive"]
    out["regression_share"] = out["regressive"] / out["_total"].replace(0, np.nan)
    return out[cols].sort_values("trial_id").reset_index(drop=True)


def ensure_fixation_enrichment(fixations: pd.DataFrame) -> pd.DataFrame:
    """Add ``is_regression`` / ``saccade_amplitude`` to ``fixations`` if missing.

    The pre-aggregated OneStop path keeps the EyeLink IA measures on *words* and
    never enriches the fixation stream, so derived per-fixation columns
    aren't there. When ``word_id`` is present we run the same native enrichment
    (``measures.enrich_fixations``) the computed path uses; otherwise the frame
    is returned unchanged. Cheap and idempotent.
    """
    if fixations is None or fixations.empty:
        return fixations
    if "is_regression" in fixations.columns or "word_id" not in fixations.columns:
        return fixations
    try:
        from .measures import enrich_fixations

        return enrich_fixations(fixations)
    except Exception:  # pragma: no cover - defensive
        return fixations


def _individual_landings(words: pd.DataFrame | None) -> pd.DataFrame:
    """Positions observed on readings, excluding those supplied for a stimulus."""
    if words is None or "first_fix_x" not in words:
        return pd.DataFrame()
    shared = _shared_column_values(words, "first_fix_x")
    return words if shared is None else words[~shared]


def landing_positions(
    words: pd.DataFrame,
    fixations: pd.DataFrame | None = None,
    *,
    participant_id: object = None,
    as_fraction: bool = True,
) -> np.ndarray:
    """Within-word landing positions of the first fixation on each word.

    Prefers the pre-computed ``first_fix_x`` on ``words``. When that's absent —
    the pre-aggregated OneStop path — it derives the landing from ``fixations``:
    the earliest fixation on each ``(participant, trial[, screen], word)``,
    joined to the word box. Returns the landing as a *fraction of the word's
    interest area* by default, else the px distance from where the word starts.

    The fraction is ``(x_fix − x) / width`` — 0 at the box's leading edge, 1 at
    its trailing edge — over the experiment's own box. It is the same
    quantity as ``initial_landing_position``, in different units: that letter
    position minus one, over the box's ``width / advance`` character cells. On a
    glyph-tight corpus the box *is* the glyph run, so 0 is the first letter's
    edge and 1 the last's. On a tiling corpus the box's last cell is the space
    after the word, so the glyphs fill ``[0, n / (n + 1))`` and a first fixation
    on that space — which belongs to this word, as in EyeLink's report — reads
    between ``n / (n + 1)`` and 1 rather than being clipped onto 1.0. Right-to-left
    words are mirrored the
    way the letter position is: counted from where the glyphs end.

    Not clipped: a first fixation the word got although it lies outside the box
    horizontally (an imported ``word_id``)
    reads below 0 or above 1, rather than piling onto an edge it did not land on.
    """
    from .measures import word_glyph_span

    wd = _individual_landings(words)
    if not wd.empty:
        if participant_id is not None and "participant_id" in wd.columns:
            wd = wd[wd["participant_id"].astype(str) == str(participant_id)]
        ffx = pd.to_numeric(wd["first_fix_x"], errors="coerce")
        starts, runs = word_glyph_span(wd, layout=words)
        left = pd.Series(starts, index=wd.index)
        run = pd.Series(runs, index=wd.index)
        width = pd.to_numeric(wd["width"], errors="coerce")
        dist = ffx - left
        if "right_to_left" in wd.columns:
            rtl = wd["right_to_left"].fillna(False).astype(bool)
            dist = dist.where(~rtl, run - dist)
        mask = ffx.notna() & left.notna() & width.notna() & (width > 0)
        if "first_pass_skip_flag" in wd.columns:
            mask &= ~_measure_series(wd, MEASURES["skip"]).fillna(0).astype(bool)
        dist = dist[mask]
        width = width[mask]
    elif (
        fixations is not None
        and not fixations.empty
        and {"word_id", "x"} <= set(fixations.columns)
        and words is not None
        and {"word_id", "x", "width"} <= set(words.columns)
    ):
        fx = fixations
        if participant_id is not None and "participant_id" in fx.columns:
            fx = fx[fx["participant_id"].astype(str) == str(participant_id)]
        if fx.empty:
            return np.array([], dtype="float64")
        from ..dataio.data import in_fixation_order, landing_fixations

        # Normalized events already have a separate order per reading. For
        # caller-supplied rows without it, use the clock only if complete.
        ordered = (
            fx.sort_values("order_in_trial", kind="stable")
            if "order_in_trial" in fx
            else in_fixation_order(fx)
        )
        keys = grouping_columns(fx, include_word=True)
        first = ordered.dropna(subset=["word_id"]).drop_duplicates(keys, keep="first")
        first = landing_fixations(first)[keys + ["x"]].rename(columns={"x": "_fx"})
        box_keys = [k for k in keys if k in words.columns]
        extra = ["right_to_left"] if "right_to_left" in words else []
        # Dedup to one row per word *first*, then measure. `words` here is the
        # whole filtered corpus — one row per word per reader — so measuring first
        # would compute the glyph run for every repetition of every box. `layout=`
        # is what makes that safe: tiling detection still sees the full frame, which it
        # has to, since a deduped subset's holes read as glyph-tight gaps.
        # `text` rides along because the glyph run is counted from it — without
        # it an RTL landing would be mirrored across the padded box instead.
        text_col = ["text"] if "text" in words.columns else []
        box = words[box_keys + ["x", "width", *text_col, *extra]].drop_duplicates(
            box_keys
        )
        starts, runs = word_glyph_span(box, layout=words)
        box = box.assign(_left=starts, _run=runs)
        merged = first.merge(box, on=box_keys, how="inner")
        left = pd.to_numeric(merged["_left"], errors="coerce")
        run = pd.to_numeric(merged["_run"], errors="coerce")
        width = pd.to_numeric(merged["width"], errors="coerce")
        dist = pd.to_numeric(merged["_fx"], errors="coerce") - left
        if "right_to_left" in merged:
            rtl = merged["right_to_left"].fillna(False).astype(bool)
            dist = dist.where(~rtl, run - dist)
        ok = dist.notna() & width.notna() & (width > 0)
        dist, width = dist[ok], width[ok]
    else:
        return np.array([], dtype="float64")
    if as_fraction:
        return (dist / width).dropna().to_numpy()
    return dist.dropna().to_numpy()


def per_participant_trend(
    frame: pd.DataFrame, metric: str, *, agg: str = "mean"
) -> pd.DataFrame:
    """Per-participant per-trial-index trend (the faint per-reader lines behind
    :func:`metric_by_trial_index`).

    Returns ``[participant_id, trial_index, value]``.
    """
    cols = {"participant_id", "trial_id", "trial_index", metric}
    if frame.empty or not cols <= set(frame.columns):
        return pd.DataFrame(columns=["participant_id", "trial_index", "value"])
    df = frame[["participant_id", "trial_id", "trial_index"]].copy()
    df["_m"] = _trend_values(frame, metric)
    df = df.dropna(subset=["trial_index", "_m"])
    per_trial = (
        df.groupby(["participant_id", "trial_id", "trial_index"])["_m"]
        .agg(agg)
        .reset_index()
    )
    out = (
        per_trial.groupby(["participant_id", "trial_index"])["_m"].mean().reset_index()
    )
    out.columns = ["participant_id", "trial_index", "value"]
    return out.sort_values(["participant_id", "trial_index"]).reset_index(drop=True)


# --- Datasets compared in one pool ------------------------------------------

#: The column naming the dataset each row of a combined pool came from
#: (:func:`combine_datasets`): a field the groups can split or filter by.
DATASET_COLUMN = "dataset"

#: One dataset's tables, as :func:`combine_datasets` takes them.
DatasetTables = tuple[pd.DataFrame, pd.DataFrame | None]


def combine_datasets(
    datasets: Mapping[str, DatasetTables],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Several datasets' Words and Fixations tables as one pool to group.

    ``datasets`` maps each dataset's name to its normalized ``(words,
    fixations)``; the first is the pool's own dataset. Every row gets the
    name in :data:`DATASET_COLUMN` (replacing a column of that name), so a
    group is a dataset, or a dataset narrowed by its own fields. A combined
    screen's rows are left out (`multipart.counted_once`).

    The datasets' readers are different people even when two studies use
    the same IDs, so the other datasets' participant IDs are qualified with
    their dataset's name (``"<dataset> · <participant>"``, the namespacing
    Compare uses); the first keeps its own, which its metadata, annotations
    and trial filters are keyed by. Text IDs are kept, so a text two datasets
    share is one text: a dataset that lacks a more specific text column the
    other has (``unique_text_id``) fills it from its own text column.

    A reading measure is offered only when every dataset carries it, so its
    column is dropped where one dataset lacks it: one group would otherwise
    read empty beside the other.
    """
    if not datasets:
        raise ValueError("Name at least one dataset to combine.")
    names = [str(name) for name in datasets]
    if any(not name.strip() for name in names) or len(set(names)) != len(names):
        raise ValueError("Each combined dataset needs its own, non-blank name.")
    from ..dataio.data import empty_fixations_frame

    tables = [
        (
            str(name),
            counted_once(words),
            empty_fixations_frame() if fix is None else counted_once(fix),
        )
        for name, (words, fix) in datasets.items()
    ]
    words = _combined_table([(n, w) for n, w, _ in tables], TableKind.WORDS)
    fixations = _combined_table([(n, f) for n, _, f in tables], TableKind.FIXATIONS)
    return words, fixations


#: What a compared dataset's filters can hold, as a recipe records them in
#: its ``selection``: readers, values of trial-level fields, numeric ranges.
DATASET_SELECTION_KEYS = ("participants", "conditions", "ranges")


def narrow_dataset(
    words: pd.DataFrame,
    fixations: pd.DataFrame | None,
    selection: Mapping[str, Any] | None,
) -> DatasetTables:
    """One dataset's tables narrowed to ``selection``'s readings, before
    :func:`combine_datasets` stacks them.

    ``selection`` holds ``participants`` (the dataset's own IDs),
    ``conditions`` (``{field: [values]}``, a reading kept when its value is
    one of them) and ``ranges`` (``{field: [low, high]}``, inclusive); each
    keeps whole readings (`data.select_trials`), so a reading's words and
    fixations stay together. An empty or absent selection keeps everything.
    """
    if not selection:
        return words, fixations
    if unknown := set(selection) - set(DATASET_SELECTION_KEYS):
        raise ValueError(
            f"Unsupported dataset filter: {', '.join(sorted(map(str, unknown)))}."
        )
    from ..dataio.data import empty_fixations_frame, filter_trials

    fix = empty_fixations_frame() if fixations is None else fixations
    participants = selection.get("participants")
    conditions = {
        str(name): set(values)
        for name, values in (selection.get("conditions") or {}).items()
    }
    ranges = {
        str(name): (float(bounds[0]), float(bounds[1]))
        for name, bounds in (selection.get("ranges") or {}).items()
    }
    if missing := (set(conditions) | set(ranges)) - {*words.columns, *fix.columns}:
        raise ValueError(
            f"The dataset has no field {', '.join(sorted(missing))} to filter by."
        )
    words, fix = filter_trials(
        words,
        fix,
        participants=None if participants is None else {str(p) for p in participants},
        metadata=conditions or None,
        ranges=ranges or None,
    )
    return words, (None if fixations is None else fix)


def _combined_table(
    frames: Sequence[tuple[str, pd.DataFrame]], kind: TableKind
) -> pd.DataFrame:
    """One table kind of :func:`combine_datasets`, its datasets stacked."""
    from ..dataio.data import TEXT_ID_COLUMNS, stable_id, text_column
    from ..dataio.readings import COMPARE_DATASET_SEP, align_compare_frames

    present = [frame for _, frame in frames if not frame.empty]
    # A dataset with no rows of this table carries none of its measures.
    shared = set.intersection(
        *(set() if frame.empty else set(frame.columns) for _, frame in frames)
    )
    unshared_measures = {
        m.column for m in MEASURES.values() if m.frame == kind
    } - shared
    text_columns = [c for c in TEXT_ID_COLUMNS if any(c in frame for frame in present)]
    parts = []
    for index, (name, frame) in enumerate(frames):
        if frame.empty:
            continue
        part = frame.drop(columns=list(unshared_measures & set(frame.columns)))
        part[DATASET_COLUMN] = name
        if index and "participant_id" in part:
            part["participant_id"] = (
                name + COMPARE_DATASET_SEP + stable_id(part["participant_id"])
            )
        own = text_column(frame)
        for column in text_columns:
            if column not in part and own is not None:
                part[column] = frame[own]
        parts.append(part)
    if not parts:
        empty = frames[0][1].iloc[:0].copy()
        empty[DATASET_COLUMN] = pd.Series(dtype="string")
        return empty
    aligned, _ = align_compare_frames(*parts)
    combined = pd.concat(aligned, ignore_index=True)
    combined.attrs = {}
    # A few names over every row of the pool.
    combined[DATASET_COLUMN] = combined[DATASET_COLUMN].astype("category")
    return combined


# --- Groups + group comparison ----------------------------------------------


def group_mask(frame: pd.DataFrame, spec: GroupSpec) -> pd.Series:
    """Boolean row mask for a group ``spec`` = ``{column: [allowed values]}``.

    Columns are AND-ed; within a column the row matches any listed value
    (compared as strings). Unifies both group-definition modes: a *field split*
    is two specs over the same column with disjoint values, while *independent
    filter sets* are specs with several columns. An omitted field is
    unrestricted, so an empty spec selects all rows.
    A field explicitly constrained to an empty set selects no rows.

    A key may also be a **tuple of columns**, whose values are tuples: a
    composite key the row must match as a whole (a trial-metadata
    cohort is a set of ``(participant_id, trial_id)`` readings, which two
    independent column constraints cannot express: reader p1's trial t1 and
    reader p2's trial t2 are not p1's t2).

    A column the frame does not carry selects **nothing** on it: were it to
    constrain nothing, a group defined on a field of the Words table would take
    every fixation, and both groups of a comparison would pool the same ones. A
    spec over fields of either table is resolved to readings first
    (:func:`resolve_group_spec`), and those every table carries.
    """
    if frame is None or frame.empty:
        return pd.Series([], dtype=bool)
    mask = pd.Series(True, index=frame.index)
    for col, vals in (spec or {}).items():
        if vals is None:
            continue
        if not vals or not set(_spec_columns(col)) <= set(frame.columns):
            return pd.Series(False, index=frame.index)
        if isinstance(col, tuple):
            mask &= _composite_mask(frame, col, vals)
        else:
            allowed = {str(v) for v in vals}
            mask &= frame[col].astype(str).isin(allowed)
    return mask


def _spec_columns(column: Hashable) -> tuple[Any, ...]:
    """A spec key's columns — one, or a composite key's several."""
    return column if isinstance(column, tuple) else (column,)


#: The reading key every table carries — the composite a group's fields
#: resolve to (trial-metadata cohorts use it too).
READING_KEY = ("participant_id", "trial_id")


@dataclass(frozen=True)
class GroupResolution:
    """A group spec resolved to readings — see :func:`resolve_group_spec`.

    ``spec`` constrains only the reading key, so :func:`group_mask` selects the
    same readings from every table. ``missing`` names the fields neither table
    carries: the group cannot be formed (and ``spec`` selects nothing).
    ``conflicts`` maps a field to the readings the two tables disagree on,
    which the group leaves out.
    """

    spec: dict[Any, Any]
    missing: tuple[Any, ...] = ()
    conflicts: Mapping[str, Any] = field(default_factory=dict)

    @property
    def available(self) -> bool:
        return not self.missing


def resolve_group_spec(
    spec: GroupSpec | None,
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
) -> GroupResolution:
    """``spec``'s field constraints as the ``(participant_id, trial_id)`` readings
    they select, decided across both tables.

    A field may be on the Words table only, the Fixations table only, or both;
    each is decided per reading from the tables that carry it — the trial
    filters' rule (`data.select_readings`): a reading the tables disagree on is
    left out, one no table has a value for is not in the group. Constraints on
    the reading key itself (a participant pick, a trial-metadata cohort's
    readings) stay as they
    are; the field constraints become one more set of readings, intersected
    with any already there. A spec with no field constraint comes back as is.
    """
    spec = {c: v for c, v in (spec or {}).items() if v is not None}
    fields = {c: v for c, v in spec.items() if not on_reading_key(c)}
    resolved = {c: v for c, v in spec.items() if on_reading_key(c)}
    if not fields:
        return GroupResolution(resolved, (), {})
    tables = [f for f in (words, fixations) if f is not None and not f.empty]
    missing = tuple(
        c for c in fields if not any(set(_spec_columns(c)) <= set(f) for f in tables)
    )
    if missing or not all(fields.values()):
        return GroupResolution({READING_KEY: []}, missing)
    # Imported here: `data` carries the app's Streamlit caches, which this
    # module keeps out of its own import (the resolver itself is pure pandas).
    from ..dataio.data import select_readings

    selection = select_readings(words, fixations, fields)
    readings = set(selection.kept) if selection is not None else set()
    conflicts = dict(selection.conflicts) if selection is not None else {}
    if READING_KEY in resolved:
        readings &= {tuple(str(p) for p in v) for v in resolved[READING_KEY]}
    resolved[READING_KEY] = sorted(readings)
    return GroupResolution(resolved, (), conflicts)


def on_reading_key(column: Hashable) -> bool:
    """Whether a spec column is (part of) the reading key, which every table
    carries — so it needs no resolving."""
    return set(_spec_columns(column)) <= set(READING_KEY)


def _composite_mask(
    frame: pd.DataFrame, columns: tuple[Any, ...], values: Iterable[Any]
) -> np.ndarray:
    """Rows whose ``columns`` match one of ``values`` (tuples) as a whole.

    Matched per distinct key rather than per row: the frame's rows are codes
    into its distinct keys (`data.distinct_key_codes`, remembered across
    reruns for the app's frames), so a mask is one lookup per key — a cohort of resolved
    readings is matched several times a rerun, and a row-level
    ``MultiIndex.isin`` against thousands of readings costs ~140 ms per million
    rows each time.
    """
    # Imported here, as in `resolve_group_spec`: `data` carries the app's caches.
    from ..dataio.data import distinct_key_codes

    codes, keys = distinct_key_codes(frame, columns)
    if len(columns) == 1:
        allowed = {str(v[0]) if isinstance(v, tuple) else str(v) for v in values}
    else:
        allowed = {tuple(str(part) for part in v) for v in values}
    return keys.isin(allowed)[codes]


def apply_group(frame: pd.DataFrame, spec: GroupSpec) -> pd.DataFrame:
    """``frame`` rows selected by ``spec`` (see :func:`group_mask`)."""
    if frame is None or frame.empty:
        return frame
    return frame[group_mask(frame, spec)]


def _shared_screen(
    words: pd.DataFrame, text_col: str, text_id: object, screen_id: object
) -> object:
    """The one screen both cohorts of a word comparison describe.

    Resolved on the frame *before* it is split: left to each cohort,
    :func:`_text_subset` would pick each one's own first screen, so a cohort that
    never saw page 1 would compare its page 2 against the other's page 1, word id
    for word id. A cohort without the chosen screen contributes nothing.
    """
    if screen_id is not None:
        return screen_id
    options = text_screen_options(words, text_col, text_id)
    return options[0] if options else None


def two_group_rows(
    words: pd.DataFrame,
    spec_a: Mapping[str, Sequence[object]],
    spec_b: Mapping[str, Sequence[object]],
) -> pd.DataFrame:
    """The rows of either cohort of a two-group comparison: what its text,
    screen and word version are chosen from, in the app and on replay."""
    if words.empty:
        return words
    return words[group_mask(words, spec_a) | group_mask(words, spec_b)]


def _shared_version(
    words: pd.DataFrame,
    text_col: str,
    text_id: object,
    screen_id: object,
    version: object,
    *,
    specs: tuple[GroupSpec, GroupSpec],
) -> object:
    """The one word version both cohorts of a word comparison describe,
    resolved over both cohorts' rows before the split, as
    :func:`_shared_screen` resolves the screen: each cohort's own most-read
    version could be another, and a version only readers outside both
    cohorts saw would leave them nothing."""
    if version is not None:
        return version
    versions = word_versions(
        two_group_rows(words, *specs), text_col, text_id, screen_id
    )
    return versions[0] if versions else ALL_READINGS


def distinct_group_labels(label_a: str, label_b: str) -> tuple[str, str]:
    """The two cohorts' labels, told apart when they read the same.

    The charts key their series by label, so two cohorts both named "Control"
    would become one, B's values replacing A's without a word. Equal labels get a
    visible ``(A)`` / ``(B)``.
    """
    if str(label_a).strip() == str(label_b).strip():
        return f"{label_a} (A)", f"{label_b} (B)"
    return label_a, label_b


def two_group_values(
    frame: pd.DataFrame,
    measure: Measure,
    spec_a: GroupSpec,
    spec_b: GroupSpec,
    *,
    label_a: str = "Group A",
    label_b: str = "Group B",
    normalize: bool = False,
) -> dict[str, np.ndarray]:
    """``{label_a: values, label_b: values}`` for overlaid distributions.

    With ``normalize`` the z-scores are taken over each participant's rows in
    the whole ``frame`` before the groups are split (:func:`_pool_values`).
    """
    label_a, label_b = distinct_group_labels(label_a, label_b)
    out: dict[str, np.ndarray] = {}
    a, b = _group_values(frame, measure, (spec_a, spec_b), normalize=normalize)
    if a.size:
        out[label_a] = a
    if b.size:
        out[label_b] = b
    return out


def group_word_difference(
    words: pd.DataFrame,
    text_col: str,
    text_id: object,
    measure: Measure,
    *,
    spec_a: GroupSpec,
    spec_b: GroupSpec,
    agg: str = "mean",
    min_readers: int = 1,
    screen_id: object = None,
    version: object = None,
) -> pd.DataFrame:
    """Per-word A−B difference profile for one text.

    On multipart data both cohorts describe ``screen_id`` — the text's first
    screen when it is ``None`` — and both one word ``version``. Returns
    ``[word_id, a, b, diff, n_a, n_b, enough, word_text]``.
    """
    cols = ["word_id", "a", "b", "diff", "n_a", "n_b", "enough", "word_text"]
    screen_id = _shared_screen(words, text_col, text_id, screen_id)
    version = _shared_version(
        words, text_col, text_id, screen_id, version, specs=(spec_a, spec_b)
    )
    pa = cohort_word_profile(
        apply_group(words, spec_a),
        text_col,
        text_id,
        measure,
        agg=agg,
        min_readers=min_readers,
        screen_id=screen_id,
        version=version,
    )
    pb = cohort_word_profile(
        apply_group(words, spec_b),
        text_col,
        text_id,
        measure,
        agg=agg,
        min_readers=min_readers,
        screen_id=screen_id,
        version=version,
    )
    if pa.empty and pb.empty:
        return pd.DataFrame(columns=cols)
    a = pa[["word_id", "value", "n", "word_text"]].rename(
        columns={"value": "a", "n": "n_a"}
    )
    b = pb[["word_id", "value", "n", "word_text"]].rename(
        columns={"value": "b", "n": "n_b", "word_text": "word_text_b"}
    )
    out = a.merge(b, on="word_id", how="outer")
    out["diff"] = out["a"] - out["b"]
    other_text = out.pop("word_text_b").replace("", np.nan)
    text = out["word_text"].replace("", np.nan)
    disagreements = text.notna() & other_text.notna() & text.ne(other_text)
    out["word_text"] = text.fillna(other_text).fillna("")
    if disagreements.any():
        # Keep both source labels visible in the downloaded difference table.
        out["word_text_b"] = other_text.where(disagreements)
        cols.append("word_text_b")
    out["n_a"] = out["n_a"].fillna(0).astype(int)
    out["n_b"] = out["n_b"].fillna(0).astype(int)
    out["enough"] = (out["n_a"] >= min_readers) & (out["n_b"] >= min_readers)
    return out[cols].sort_values("word_id").reset_index(drop=True)


def two_group_cohort_profiles(
    words: pd.DataFrame,
    text_col: str,
    text_id: object,
    measure: Measure,
    *,
    spec_a: GroupSpec,
    spec_b: GroupSpec,
    agg: str = "mean",
    spread: str = "SD",
    min_readers: int = 1,
    label_a: str = "Group A",
    label_b: str = "Group B",
    screen_id: object = None,
    version: object = None,
) -> pd.DataFrame:
    """Both cohorts' word profiles on one text, for overlaid word profiles.

    Long ``[group, word_id, value, lo, hi, n, enough, word_text]``: each
    cohort's :func:`cohort_word_profile` of one screen and one word version,
    chosen over both cohorts as in :func:`group_word_difference`, under its
    label. ``spread="None"`` leaves ``lo``/``hi`` out."""
    label_a, label_b = distinct_group_labels(label_a, label_b)
    band = [] if spread == NO_SPREAD else ["lo", "hi"]
    cols = ["group", "word_id", "value", *band, "n", "enough", "word_text"]
    screen_id = _shared_screen(words, text_col, text_id, screen_id)
    version = _shared_version(
        words, text_col, text_id, screen_id, version, specs=(spec_a, spec_b)
    )
    frames = [
        cohort_word_profile(
            apply_group(words, spec),
            text_col,
            text_id,
            measure,
            agg=agg,
            spread=spread,
            min_readers=min_readers,
            screen_id=screen_id,
            version=version,
        ).assign(group=label)
        for spec, label in ((spec_a, label_a), (spec_b, label_b))
    ]
    frames = [frame for frame in frames if not frame.empty]
    if not frames:
        return pd.DataFrame(columns=cols)
    return pd.concat(frames, ignore_index=True)[cols]


def two_group_word_profiles(
    words: pd.DataFrame,
    text_col: str,
    text_id: object,
    measure: Measure,
    *,
    spec_a: GroupSpec,
    spec_b: GroupSpec,
    agg: str = "mean",
    label_a: str = "Group A",
    label_b: str = "Group B",
    screen_id: object = None,
    version: object = None,
) -> pd.DataFrame:
    """Long ``[group, word_id, value]`` for the stacked two-group heatmap.

    Both cohorts describe one screen and one word version, as in
    :func:`group_word_difference`."""
    label_a, label_b = distinct_group_labels(label_a, label_b)
    screen_id = _shared_screen(words, text_col, text_id, screen_id)
    version = _shared_version(
        words, text_col, text_id, screen_id, version, specs=(spec_a, spec_b)
    )
    frames = []
    for spec, label in ((spec_a, label_a), (spec_b, label_b)):
        prof = cohort_word_profile(
            apply_group(words, spec),
            text_col,
            text_id,
            measure,
            agg=agg,
            screen_id=screen_id,
            version=version,
        )
        if not prof.empty:
            frames.append(prof[["word_id", "value"]].assign(group=label))
    if not frames:
        return pd.DataFrame(columns=["group", "word_id", "value"])
    return pd.concat(frames, ignore_index=True)[["group", "word_id", "value"]]


def paired_group_summary(
    frame: pd.DataFrame,
    measures: Sequence[Measure],
    spec_a: GroupSpec,
    spec_b: GroupSpec,
    *,
    agg: str = "mean",
    label_a: str = "Group A",
    label_b: str = "Group B",
    words: pd.DataFrame | None = None,
    fixations: pd.DataFrame | None = None,
    normalize: bool = False,
) -> pd.DataFrame:
    """Per-measure group summaries for the paired bars.

    Returns ``[measure, group, value, n_observations]``: ``value`` is ``agg``
    over every word or fixation of the group pooled across participants, and
    ``n_observations`` counts those pooled values. No error bars: a spread
    over pooled words from the same few participants reads as a precision the
    data does not have. ``measures`` may mix word- and
    fixation-level measures; pass ``words``/``fixations`` so each reads its
    backing frame (``frame`` is the fallback) — and then each group is
    resolved to readings across the two (:func:`resolve_group_spec`),
    so a field one table lacks narrows the other's measures too.
    """
    label_a, label_b = distinct_group_labels(label_a, label_b)
    if words is not None or fixations is not None:
        spec_a = resolve_group_spec(spec_a, words, fixations).spec
        spec_b = resolve_group_spec(spec_b, words, fixations).spec
    rows = []
    for m in measures:
        src = (
            (words if m.frame == TableKind.WORDS else fixations)
            if (words is not None or fixations is not None)
            else frame
        )
        if src is None:
            continue
        groups = _group_values(src, m, (spec_a, spec_b), normalize=normalize)
        for vals, label in zip(groups, (label_a, label_b), strict=True):
            rows.append(
                {
                    "measure": m.label,
                    "group": label,
                    "value": aggregate_value(vals, agg),
                    "n_observations": int(vals.size),
                }
            )
    return pd.DataFrame(rows, columns=["measure", "group", "value", "n_observations"])


def within_reader_contrast(
    group_a: pd.DataFrame,
    group_b: pd.DataFrame,
    measure: Measure,
    *,
    participants: Collection[str] | None = None,
) -> pd.DataFrame:
    """One mean per reader and condition, with a difference only for complete pairs."""

    def means(frame: pd.DataFrame) -> pd.Series:
        if frame.empty or not {"participant_id", measure.column} <= set(frame):
            return pd.Series(dtype=float, index=pd.Index([], name="participant_id"))
        return _measure_series(frame, measure).groupby(frame["participant_id"]).mean()

    out = pd.concat(
        [means(group_a).rename("value_a"), means(group_b).rename("value_b")], axis=1
    )
    if participants is not None:
        out = out.reindex(pd.Index(sorted(participants), name="participant_id"))
    out["difference_a_minus_b"] = out["value_a"] - out["value_b"]
    return out.sort_index().reset_index()


def group_mean_difference(
    values_a: np.ndarray,
    values_b: np.ndarray,
) -> dict[str, object]:
    """Descriptive two-group summary: the means, their difference, and Cohen's *d*.

    Returns ``mean_a``, ``mean_b``, ``n_a``, ``n_b``, ``mean_diff`` and
    ``cohen_d`` (pooled-SD standardized difference). Purely descriptive — no
    significance test. ``cohen_d`` assumes two separate sets of values; the
    caller decides whether to show it (the Groups view does not when the same
    readers are in both groups).
    """
    a = np.asarray(values_a, dtype="float64")
    a = a[~np.isnan(a)]
    b = np.asarray(values_b, dtype="float64")
    b = b[~np.isnan(b)]
    out: dict[str, object] = {
        "mean_a": float(np.mean(a)) if a.size else float("nan"),
        "mean_b": float(np.mean(b)) if b.size else float("nan"),
        "n_a": int(a.size),
        "n_b": int(b.size),
        "cohen_d": float("nan"),
    }
    out["mean_diff"] = out["mean_a"] - out["mean_b"]
    if a.size < 2 or b.size < 2:
        return out
    # Pooled-SD Cohen's d.
    va, vb = np.var(a, ddof=1), np.var(b, ddof=1)
    pooled = np.sqrt(((a.size - 1) * va + (b.size - 1) * vb) / (a.size + b.size - 2))
    # NaN (not 0.0) when pooled SD is 0 but the means differ — 0.0 would falsely
    # read as "no effect" next to a non-zero mean difference. Matches the n<2 /
    # empty-input sentinels above.
    out["cohen_d"] = (
        float((np.mean(a) - np.mean(b)) / pooled) if pooled > 0 else float("nan")
    )
    return out
