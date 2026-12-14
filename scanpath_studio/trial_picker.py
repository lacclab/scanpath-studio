"""The trial picker: the readings a pool offers, how each is labelled, sorted
and stepped through, and the comparison options beside it.

What needs no session (slicing one trial out of a frame, reading keys, trial
labels, the cross-dataset comparison frames, per-trial statistics) is in
`readings`.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Hashable, Iterable, Mapping, MutableMapping
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Any, SupportsFloat, cast

import numpy as np
import pandas as pd
import streamlit as st

from . import progress, ui_mode
from .annotations import current_dataset as annotations_dataset
from .annotations import get_entry, store_for_prefix
from .column_names import COMPUTED_SUFFIX, active_all
from .constants import SELECTOR_ROW_GRID, SELECTOR_ROW_TRIO, SELECTOR_SCREEN_TRACK
from .data import (
    TEXT_ID_COLUMNS,
    TEXT_ID_MAPPED,
    assign_fingerprint,
    distinct_key_codes,
    frame_fingerprint,
    names_readings,
    text_column,
)
from .fields import labeled
from .icons import spoken
from .readings import (
    SAME_PARTICIPANT_MARKER,
    SAME_TEXT_MARKER,
    allocate_label,
    combo_reading_keys,
    compare_option_label,
    reading_key,
    reading_order,
    readings_by_trial,
    resolve_reading,
    split_reading_key,
    trial_display_label,
    trial_id_help,
    trial_id_layout,
)
from .session_keys import COMPARE_IDENTITY_STATE_KEY
from .styles import widen_menu
from .widget_model import ModelMenu, commit_pending_choice, dataset_owner

if TYPE_CHECKING:
    from types import ModuleType

    from pandas.api.typing import DataFrameGroupBy
    from streamlit.delta_generator import DeltaGenerator

    from .annotations import Entry, Key

# Annotation markers shown beside a trial in the pickers. Independent of
# the same-text/same-participant markers and of each other — a trial can
# carry any combination, so they compose. ★ favorite · 🏷️ tagged · 📝 noted.
FAVORITE_MARKER = "★"
TAGGED_MARKER = "🏷️"
NOTE_MARKER = "📝"


def annotation_markers(
    participant_id: object,
    trial_id: object,
    *,
    store: Mapping[Key, Entry] | None = None,
) -> str:
    """Composable annotation markers (★ favorite · 🏷️ tagged · 📝 noted) for a
    trial, or ``""`` when it carries no annotations. Reads the session store —
    the open dataset's — or ``store``, another dataset's."""
    if participant_id is None or trial_id is None:
        return ""
    entry = (
        get_entry(str(participant_id), str(trial_id))
        if store is None
        else store.get((str(participant_id), str(trial_id))) or {}
    )
    marks = ""
    if entry.get("star"):
        marks += FAVORITE_MARKER
    if entry.get("tags"):
        marks += TAGGED_MARKER
    if str(entry.get("note") or "").strip():
        marks += NOTE_MARKER
    return marks


# -----------------------------------------------------------------------------
# Trial combo building
# -----------------------------------------------------------------------------

#: The identity columns `build_combo_options` reads off a frame (besides any
#: composite-trial components) — all `combo_source` has to carry.
_COMBO_ID_COLUMNS = (
    "participant_id",
    "trial_id",
    "unique_trial_id",
    "unique_text_id",
    "text_id",
    "unique_paragraph_id",
    "paragraph_id",
    "TRIAL_INDEX",
    "trial_index",
    TEXT_ID_MAPPED,
)


def combo_source(
    fixations: pd.DataFrame,
    words: pd.DataFrame,
    raw_gaze: pd.DataFrame | None = None,
    *,
    composite_cols: tuple[str, ...] | None = None,
) -> pd.DataFrame:
    """The frame the trial picker's combos are built from.

    **Every trial any table has** — `data.trial_pool`'s rule, which the
    API's `list_trials`, the CLI and the export share: the fixations' trials,
    then the trials only the words table has, then those only the raw gaze has.
    So a trial with words but no fixations is pickable in a dataset that has
    fixations for others, and the picker lists what the API lists. A trial a
    table lacks draws without that layer. A stimulus-level words table not yet
    broadcast onto the readings adds none (`data.names_readings`).

    Returns the first non-empty frame itself whenever the others add no trial
    (the common case), so `build_combo_options` keys its cache on that frame
    itself. Otherwise it returns a small frame of identity rows —
    the first frame's, in their order, then each other table's own trials' —
    which is all `build_combo_options` reads. ``composite_cols`` are the
    composite trial id's component columns, the open dataset's when left out.
    """
    tables = [f for f in (fixations, words, raw_gaze) if f is not None and not f.empty]
    if not tables:
        return raw_gaze if raw_gaze is not None else pd.DataFrame()
    primary, others = tables[0], tuple(f for f in tables[1:] if names_readings(f))
    if not others:
        return primary
    if composite_cols is None:
        composite_cols = tuple(
            cast("list[str]", st.session_state.get("_composite_trial_columns") or [])
        )
    cache_key = (frame_fingerprint(primary), *map(frame_fingerprint, others))
    combined = _combo_source_union(primary, others, composite_cols, cache_key=cache_key)
    if combined is None:
        return primary
    # A fresh copy per call (`st.cache_data`): named by its inputs, so
    # `build_combo_options` keys on it without hashing it every rerun.
    assign_fingerprint(combined, ("combo_source", cache_key, composite_cols))
    return combined


@st.cache_data(show_spinner=False, max_entries=16)
def _combo_source_union(
    _primary: pd.DataFrame,
    _others: tuple[pd.DataFrame, ...],
    composite_cols: tuple[str, ...],
    cache_key: Hashable,
) -> pd.DataFrame | None:
    """`combo_source`'s identity rows, or ``None`` when no other table adds a
    trial."""
    del cache_key  # explicit hash input for the underscore-prefixed frames
    progress.report()
    # The common answer — the other tables add nothing — is one lookup over
    # each table's distinct readings (`distinct_key_codes`, remembered for the
    # app's frames, so a table the filters or a group already keyed costs
    # nothing).
    # Only a table that does add trials is deduplicated on every identity
    # column (three full scans at 5M samples cost ~0.8 s).
    known = distinct_key_codes(_primary)[1]
    adding = []
    for other in _others:
        extra = distinct_key_codes(other)[1].difference(known, sort=False)
        if len(extra):
            adding.append((other, set(extra)))
            known = known.union(extra, sort=False)
    if not adding:
        return None
    wanted = list(dict.fromkeys([*_COMBO_ID_COLUMNS, *composite_cols]))
    rows = _primary[[c for c in wanted if c in _primary.columns]].drop_duplicates()
    parts = [rows]
    for other, extra in adding:
        other_rows = other[[c for c in wanted if c in other.columns]].drop_duplicates()
        index = pd.MultiIndex.from_arrays(
            [
                other_rows["participant_id"].astype(str),
                other_rows["trial_id"].astype(str),
            ]
        )
        other_rows = other_rows[index.isin(extra)].copy()
        # The picker keys on the primary frame's trial and text columns; a row
        # that lacks one takes its own trial id / text id, which is what those
        # columns mean for a normalized frame (`data.normalize`).
        if "unique_trial_id" in rows.columns and "unique_trial_id" not in other_rows:
            other_rows["unique_trial_id"] = other_rows["trial_id"]
        for text_col in ("unique_text_id", "text_id", "unique_paragraph_id"):
            if text_col in rows.columns and text_col not in other_rows.columns:
                other_rows[text_col] = other_rows.get("text_id", other_rows["trial_id"])
        parts.append(other_rows)
    return pd.concat(parts, ignore_index=True)


def build_combo_options(
    fixations: pd.DataFrame,
) -> tuple[pd.DataFrame, list[str], dict[str, tuple[str, str]]]:
    """Build participant/trial/text combinations for selection UI.

    Returns:
        Tuple of (combos DataFrame, label list, label-to-combo mapping).

    Cached on a cheap fingerprint of the frame + the composite-trial columns, so
    the full-frame ``drop_duplicates`` + label build don't re-run on every rerun
    (e.g. selecting a different trial). The session-state read happens here, in
    the un-cached wrapper, and is threaded into the cached core as an argument.
    """
    composite_cols = tuple(st.session_state.get("_composite_trial_columns") or [])
    return build_combo_options_for(fixations, composite_cols)


def build_combo_options_for(
    fixations: pd.DataFrame,
    composite_cols: tuple[str, ...] = (),
) -> tuple[pd.DataFrame, list[str], dict[str, tuple[str, str]]]:
    """`build_combo_options` for a frame that is **not** the active dataset.

    A comparison source has its own composite-trial columns, so the
    session-state read in `build_combo_options` would answer for the wrong
    dataset. Everything else — the cache key, the cached core — is shared.
    """
    composite_cols = tuple(composite_cols or ())
    return _build_combo_options_cached(
        fixations,
        composite_cols,
        cache_key=(frame_fingerprint(fixations), composite_cols),
    )


def _combo_columns(
    fixations: pd.DataFrame,
    trial_col: str,
    text_col: str | None,
    composite_cols: tuple[str, ...],
) -> list[str]:
    """The columns that identify a reading and ride along with it: the
    participant, the trial id, the text column, then the optional ones the
    frame carries, each once."""
    combo_cols = ["participant_id", trial_col]
    if text_col is not None and text_col not in combo_cols:
        combo_cols.append(text_col)
    # The text-mapped flag rides along, so a view reading texts off the
    # combos (`data.text_column`) knows a trial-id fallback for what it is.
    for col in [
        "unique_trial_id",
        "unique_text_id",
        "TRIAL_INDEX",
        "trial_index",
        TEXT_ID_MAPPED,
    ]:
        if col in fixations.columns and col not in combo_cols:
            combo_cols.append(col)
    # Carry the composite trial id's component columns through, so the pickers
    # can spell a composite id out part by part (`trial_id_layout`).
    for col in composite_cols:
        if col in fixations.columns and col not in combo_cols:
            combo_cols.append(col)
    return combo_cols


def _combo_sort_columns(combos: pd.DataFrame) -> list[str]:
    """The combos' sort order: participant, then the trial index the frame
    carries (``TRIAL_INDEX`` before ``trial_index``), then the trial id."""
    sort_cols = ["participant_id"]
    if "TRIAL_INDEX" in combos.columns:
        sort_cols.append("TRIAL_INDEX")
    elif "trial_index" in combos.columns:
        sort_cols.append("trial_index")
    sort_cols.append("trial_id")
    return sort_cols


# The dataset card lists this step.
@st.cache_data(show_spinner=False)
def _build_combo_options_cached(
    _fixations: pd.DataFrame,
    composite_cols: tuple[str, ...],
    cache_key: Hashable,
) -> tuple[pd.DataFrame, list[str], dict[str, tuple[str, str]]]:
    del cache_key  # explicit hash input for the underscore-prefixed frame
    progress.report()  # a miss: real work, so a gated card over it may show
    fixations = _fixations
    trial_col = (
        "unique_trial_id" if "unique_trial_id" in fixations.columns else "trial_id"
    )
    # The text/passage column is optional. Normalized frames carry a text_id (it
    # falls back to trial_id when no text is mapped), but a frame may arrive with
    # only the source name (e.g. unique_paragraph_id — the text id's older name,
    # which can also be a composite-trial component). Detect it via the same
    # priority list normalization uses, and *copy* it to text_id rather than
    # renaming so a shared composite component column survives for the picker.
    text_col = next((c for c in TEXT_ID_COLUMNS if c in fixations.columns), None)
    combo_cols = _combo_columns(fixations, trial_col, text_col, composite_cols)

    # Preserve each trial's first appearance before the participant/id sort,
    # so the ⇅ menu's data order reconstructs source-file order exactly.
    combos = fixations[combo_cols].drop_duplicates().copy()
    combos["_data_order"] = np.arange(len(combos), dtype=int)
    combos = combos.rename(columns={trial_col: "trial_id"})
    if "text_id" not in combos.columns:
        combos["text_id"] = (
            combos[text_col] if text_col is not None else combos["trial_id"]
        )
    if trial_col == "unique_trial_id" and "unique_trial_id" not in combos.columns:
        combos["unique_trial_id"] = combos["trial_id"]
    if text_col == "unique_text_id" and "unique_text_id" not in combos.columns:
        combos["unique_text_id"] = combos["text_id"]
    combos = combos.sort_values(_combo_sort_columns(combos))

    combo_labels = [
        f"{row.participant_id} / {row.trial_id} · {row.text_id}"
        for row in combos.itertuples()
    ]
    label_to_combo = dict(
        zip(
            combo_labels,
            cast(
                "Iterable[tuple[str, str]]",
                combos[["participant_id", "trial_id"]].itertuples(
                    index=False, name=None
                ),
            ),
        )
    )
    return combos, combo_labels, label_to_combo


# -----------------------------------------------------------------------------
# Trial selection UI
# -----------------------------------------------------------------------------


# Sorting the trial pool.
#
# In data order alone, finding "the slowest reader", "the one with the most
# fixations" or "the trials this reader got wrong" would mean scrolling the
# whole list. These build a sort key per trial from three sources:
# computed per-trial stats, reader/text properties, and any trial-level column
# the dataset carries. Pure and frame-driven, so they're testable without the UI.
TRIAL_SORT_DEFAULT = "Trial ID"
#: The order the trials appear in the data — the picker's default when
#: the combos carry it. ``Trial ID`` (sorted by id, so ``1, 10, 100, 2`` for
#: numeric ids) stays in the menu as a choice.
TRIAL_SORT_DATA_ORDER = "Data order"
# Computed stat label → (frame it needs, how to aggregate it per trial).
# "fixations" / "words" name which frame the aggregation runs on.
# These are the app's, not columns of the dataset, so they say so and are
# listed after the dataset's own columns.
_TRIAL_SORT_STATS = {
    "Fixation count (computed)": ("fixations", "size"),
    "Total fixation time, s (computed)": ("fixations", "duration_sum_s"),
    "Mean fixation duration, ms (computed)": ("fixations", "duration_mean"),
    "Word count (computed)": ("words", "size"),
    "First timestamp (computed)": ("fixations", "timestamp_min"),
}
# Columns worth offering as a sort key when the dataset carries them, in the
# order they're shown. Reader properties first, then text, then behaviour.
_TRIAL_SORT_PREFERRED_COLS = (
    "participant_id",
    "reader_group",
    "text_id",
    "unique_text_id",
    "paragraph_id",
    "text_language",
    "condition",
    "difficulty_level",
    "question_preview",
    "repeated_reading_trial",
    "is_correct",
    "genre",
    "session",
    "pp_age",
    "pp_gender",
    "TRIAL_INDEX",
    "trial_index",
)

# Event/geometry fields can occasionally be constant by accident (for example a
# one-fixation trial), but that does not make them trial metadata. Keep them out
# of the generic metadata tail; computed timing/count keys above are the useful
# sortable representation of those event columns.
_TRIAL_SORT_EXCLUDED_COLS = {
    "trial_id",
    "unique_trial_id",
    "word",
    "token",
    "text",
    "sentence",
    "question",
    "answer",
    "response",
    "x",
    "y",
    "x_start",
    "x_end",
    "y_start",
    "y_end",
    "xmin",
    "xmax",
    "ymin",
    "ymax",
    "width",
    "height",
    "timestamp",
    "timestamp_ms",
    "duration",
    "duration_ms",
    "order_in_trial",
    "fixation_index",
    "word_index",
    "word_id",
    "ia_id",
    "char_index",
    "line_index",
    "source_file",
}
_TRIAL_SORT_PRIVATE_NAME_PARTS = (
    "path",
    "filepath",
    "filename",
    "directory",
    "folder",
    "url",
    "uri",
)
_TRIAL_SORT_GEOMETRY_SUFFIXES = (
    "_x",
    "_y",
    "_xmin",
    "_xmax",
    "_ymin",
    "_ymax",
    "_x_start",
    "_x_end",
    "_y_start",
    "_y_end",
    "_width",
    "_height",
)


def _trial_sort_column_allowed(column: object) -> bool:
    """Whether ``column`` can be discovered as generic trial metadata."""
    name = str(column)
    lower = name.lower()
    if name.startswith("_") or lower in _TRIAL_SORT_EXCLUDED_COLS:
        return False
    if lower.endswith(_TRIAL_SORT_GEOMETRY_SUFFIXES):
        return False
    return not any(part in lower for part in _TRIAL_SORT_PRIVATE_NAME_PARTS)


def _effective_trial_field(
    frame: pd.DataFrame | None, trial_field: str, picker_ids: set[str]
) -> str | None:
    """Find the frame column that names the picker's effective trial ids."""
    if frame is None or frame.empty:
        return None
    for field in (trial_field, "unique_trial_id", "trial_id"):
        if field not in frame.columns:
            continue
        values = set(frame[field].dropna().astype(str).unique())
        if values & picker_ids:
            return field
    return None


def _is_missing_scalar(value: object) -> bool:
    try:
        missing = pd.isna(value)
    except (TypeError, ValueError):
        return False
    return bool(missing) if isinstance(missing, (bool, np.bool_)) else False


def _same_sort_value(left: object, right: object) -> bool:
    """Scalar equality for reconciling the words and fixations tables."""
    if _is_missing_scalar(left) or _is_missing_scalar(right):
        # Partial missingness is not a conflict; the table carrying a value wins.
        return True
    try:
        equal = left == right
    except (TypeError, ValueError):
        return False
    return bool(equal) if isinstance(equal, (bool, np.bool_)) else False


def _looks_like_free_text(series: pd.Series) -> bool:
    """Reject prose-like cells while retaining ordinary categorical metadata."""
    values = [str(v).strip() for v in series if not _is_missing_scalar(v)]
    return bool(values) and any(len(v) > 200 or len(v.split()) > 24 for v in values)


def _by_reading(values: pd.Series, by_trial: dict[str, list[str]] | None) -> pd.Series:
    """``values`` — indexed by ``(participant_id, trial id)`` pairs, or by trial
    ids alone for a table with no readers — re-indexed by reading key.

    A trial id alone gives its value to every reading of it in the pool
    (``by_trial``); without a pool it keeps the trial id."""
    if isinstance(values.index, pd.MultiIndex):
        keys = [reading_key(p, t) for p, t in values.index]
        return values.set_axis(pd.Index(keys, dtype=object))
    trials = values.index.astype(str)
    if by_trial is None:
        return values.set_axis(trials)
    spread = [
        (pos, key)
        for pos, trial in enumerate(trials)
        for key in by_trial.get(trial, ())
    ]
    return values.iloc[[pos for pos, _ in spread]].set_axis(
        pd.Index([key for _, key in spread], dtype=object)
    )


def _trial_level_columns_from_frame(
    frame: pd.DataFrame | None,
    trial_field: str,
    picker_ids: set[str],
    participants: set[str],
    by_trial: dict[str, list[str]] | None = None,
) -> dict[str, pd.Series]:
    """Discover one scalar value per active reading directly from one source
    table, as a Series indexed by reading key — what ``sort_trial_options``
    consumes.

    Grouped per reading (participant and trial id), so readers who share a
    Trial ID each keep their own value — merged, the column would be dropped
    whenever they disagreed. A table with no participant column
    gives each trial id's value to every reading of it (``by_trial``).
    """
    identity = _effective_trial_field(frame, trial_field, picker_ids)
    if frame is None or frame.empty or identity is None:
        return {}

    scoped = frame
    if participants and "participant_id" in scoped.columns:
        scoped = scoped[scoped["participant_id"].astype(str).isin(participants)]
    scoped = scoped[scoped[identity].astype(str).isin(picker_ids)]
    if scoped.empty:
        return {}

    group_cols = [identity]
    if "participant_id" in scoped.columns and identity != "participant_id":
        group_cols.insert(0, "participant_id")
    grouped = scoped.groupby(group_cols, sort=False, dropna=False)
    kept = _single_valued_columns(
        grouped,
        [
            col
            for col in scoped.columns
            if col != identity and _trial_sort_column_allowed(col)
        ],
    )
    progress.report()
    # Each reading's first row, in the groups' order. A kept column holds one
    # value per reading, so that row's cell is it — a missing cell included,
    # which `GroupBy.first` would skip; `infer_objects` gives an object column
    # the dtype a per-group aggregation would.
    firsts = scoped.drop_duplicates(subset=group_cols).set_index(group_cols, drop=False)
    discovered: dict[str, pd.Series] = {}
    for col in kept:
        values = firsts[col] if col in group_cols else firsts[col].infer_objects()
        series = _by_reading(values, by_trial)
        if series.dropna().empty or _looks_like_free_text(series):
            continue
        discovered[str(col)] = series
    return discovered


def _single_valued_columns(
    grouped: DataFrameGroupBy[Any, Any], columns: list[str]
) -> list[str]:
    """The ``columns`` with at most one value in every group, a missing cell
    counting as a value. One pass over all of them; nested/list-like event
    payloads fail it, and are then left out one column at a time."""
    if not columns:
        return []
    try:
        counts = grouped[columns].nunique(dropna=False)
        return [col for col in columns if not (counts[col] > 1).any()]
    except (TypeError, ValueError):
        pass
    kept = []
    for col in columns:
        try:
            if not (grouped[col].nunique(dropna=False) > 1).any():
                kept.append(col)
        except (TypeError, ValueError):
            continue
    return kept


def _merge_trial_level_sources(
    sources: Iterable[dict[str, pd.Series]],
) -> dict[str, pd.Series]:
    """Merge compatible metadata sources; omit cross-table disagreements."""
    by_column: dict[str, list[pd.Series]] = {}
    for source in sources:
        for col, series in source.items():
            by_column.setdefault(col, []).append(series)

    merged: dict[str, pd.Series] = {}
    for col, series_list in by_column.items():
        combined = pd.Series(dtype=object)
        conflict = False
        for series in series_list:
            current = series.copy()
            current.index = current.index.astype(str)
            for trial_id in combined.index.intersection(current.index):
                if not _same_sort_value(combined[trial_id], current[trial_id]):
                    conflict = True
                    break
            if conflict:
                break
            # pandas warns when concatenation/combine_first has to infer a
            # dtype from an empty object Series. The first real source needs no
            # merge at all; starting from it also preserves its native dtype.
            combined = current if combined.empty else combined.combine_first(current)
        if not conflict and not combined.empty:
            merged[col] = combined
    return merged


@st.cache_data(show_spinner=False, max_entries=16)
def _trial_level_sort_columns_cached(
    _combos: pd.DataFrame,
    _words: pd.DataFrame | None,
    _fixations: pd.DataFrame | None,
    trial_field: str,
    cache_key: Hashable,
) -> dict[str, pd.Series]:
    """Cached metadata discovery over the participant-scoped picker frames."""
    del cache_key  # explicit hash input for the underscore-prefixed frames
    progress.report()  # a miss: real work, so a gated card over it may show
    if _combos is None or _combos.empty or trial_field not in _combos.columns:
        return {}
    picker_ids = set(_combos[trial_field].dropna().astype(str).unique())
    participants = (
        set(_combos["participant_id"].dropna().astype(str).unique())
        if "participant_id" in _combos.columns
        else set()
    )
    by_trial = _pool_readings(_combos, trial_field)
    return _merge_trial_level_sources(
        _trial_level_columns_from_frame(
            frame, trial_field, picker_ids, participants, by_trial
        )
        for frame in (_combos, _words, _fixations)
    )


def _pool_readings(
    combos: pd.DataFrame | None, trial_field: str
) -> dict[str, list[str]] | None:
    """The reading keys of each trial id in ``combos`` (``None`` without a pool)."""
    if combos is None or combos.empty or "participant_id" not in combos.columns:
        return None
    return readings_by_trial(combo_reading_keys(combos, trial_field).unique())


def _per_reading_stats(
    frame: pd.DataFrame | None,
    trial_field: str,
    hows: Iterable[str],
    by_trial: dict[str, list[str]] | None = None,
) -> dict[str, pd.Series]:
    """Each computed stat in ``hows`` per reading, as a Series indexed by
    reading key — per participant and trial id, so two readers who share a
    Trial ID are not counted as one trial. A table with no participant
    column gives each trial id's stat to every reading of it (``by_trial``).

    One group-by serves them all: the frame is corpus-sized, and grouping it
    once per stat would cost more than the stats themselves."""
    if frame is None or frame.empty or trial_field not in frame.columns:
        return {}
    group_cols = [
        *(["participant_id"] if "participant_id" in frame.columns else []),
        trial_field,
    ]
    grouped = frame.groupby([frame[c].astype(str) for c in group_cols], sort=False)
    stats: dict[str, pd.Series] = {}
    for how in hows:
        if how == "size":
            stat = grouped.size().astype(float)
        elif how == "timestamp_min":
            if "timestamp_ms" not in frame.columns:
                continue
            stat = pd.to_numeric(grouped["timestamp_ms"].min(), errors="coerce").astype(
                float
            )
        elif "duration_ms" not in frame.columns:
            continue
        else:
            durations = grouped["duration_ms"].agg("sum" if "sum" in how else "mean")
            stat = (
                (durations / 1000.0) if how.endswith("_s") else durations.astype(float)
            )
        stats[how] = _by_reading(stat, by_trial)
    return stats


def trial_sort_keys(
    combos: pd.DataFrame,
    trial_field: str,
    *,
    words: pd.DataFrame | None = None,
    fixations: pd.DataFrame | None = None,
    label_of: Callable[[str], str] = str,
) -> dict[str, pd.Series]:
    """Available sort keys: label → Series indexed by reading key
    (:func:`reading_key` — one value per participant's trial).

    The dataset's own trial-level columns come first, each under ``label_of``
    (the dataset's own name — `ColumnNames.label`), then the statistics
    Scanpath Studio computes per trial, marked as computed.

    Offers a computed stat only when the frame it needs is present, and a column
    only when it is actually trial-level in the active participant-scoped words,
    fixations, or combo frame. This deliberately discovers metadata before the
    lossy combo projection can discard it.
    """
    keys: dict[str, pd.Series] = {}
    # This rank was captured before build_combo_options' canonical sort.
    if (
        combos is not None
        and not combos.empty
        and trial_field in combos.columns
        and "_data_order" in combos.columns
    ):
        deduped = combos.drop_duplicates(subset=["participant_id", trial_field])
        keys[TRIAL_SORT_DATA_ORDER] = pd.Series(
            deduped["_data_order"].to_numpy(),
            index=combo_reading_keys(deduped, trial_field).to_numpy(),
        )
    has_combos = (
        combos is not None and not combos.empty and trial_field in combos.columns
    )
    # One key for both caches below: the pool is hashed once a run, not twice.
    frames_key = (
        frame_fingerprint(combos) if has_combos else None,
        frame_fingerprint(words),
        frame_fingerprint(fixations),
        trial_field,
    )
    if has_combos:
        discovered = _trial_level_sort_columns_cached(
            combos, words, fixations, trial_field, cache_key=frames_key
        )
        ordered_cols = [c for c in _TRIAL_SORT_PREFERRED_COLS if c in discovered]
        ordered_cols.extend(
            sorted(set(discovered) - set(ordered_cols), key=str.casefold)
        )
        labelled = [(col, label_of(col)) for col in ordered_cols if col != trial_field]
        # The dataset's own columns first, then the ones the app made.
        labelled.sort(key=lambda pair: pair[1].endswith(COMPUTED_SUFFIX))
        for col, label in labelled:
            series = discovered[col]
            if label in keys:
                # An alias read from the same column sorts the same way: once.
                if keys[label].equals(series):
                    continue
                label = f"{label} ({col})"
            elif label in (TRIAL_SORT_DEFAULT, TRIAL_SORT_DATA_ORDER):
                # A column the dataset itself calls "Trial ID" is not the menu's.
                label = f"{label} ({col})"
            keys[label] = series
    keys.update(
        _trial_sort_stats_cached(
            combos if has_combos else None,
            words,
            fixations,
            trial_field,
            cache_key=frames_key,
        )
    )
    return keys


@st.cache_data(show_spinner=False, max_entries=16)
def _trial_sort_stats_cached(
    _combos: pd.DataFrame | None,
    _words: pd.DataFrame | None,
    _fixations: pd.DataFrame | None,
    trial_field: str,
    cache_key: Hashable,
) -> dict[str, pd.Series]:
    """The computed sort keys (fixation count, reading time …), label → Series.

    Each is a group-by over the whole fixation or word table, ~0.25 s a rerun
    at OneStop scale for numbers that change only with the trial pool."""
    del cache_key  # explicit hash input for the underscore-prefixed frames
    picker_ids = (
        set(_combos[trial_field].dropna().astype(str).unique())
        if _combos is not None
        else set()
    )
    by_trial = _pool_readings(_combos, trial_field)
    hows_by_frame: dict[str, list[str]] = {}
    for which, how in _TRIAL_SORT_STATS.values():
        hows_by_frame.setdefault(which, []).append(how)
    per_frame: dict[str, dict[str, pd.Series]] = {}
    for which, hows in hows_by_frame.items():
        frame = _fixations if which == "fixations" else _words
        field = _effective_trial_field(frame, trial_field, picker_ids)
        per_frame[which] = _per_reading_stats(
            frame, field or trial_field, hows, by_trial
        )
    stats: dict[str, pd.Series] = {}
    for label, (which, how) in _TRIAL_SORT_STATS.items():
        series = per_frame[which].get(how)
        if series is not None and not series.empty:
            stats[label] = series
    return stats


def sort_trial_options(
    options: list[str],
    key_series: pd.Series | None,
    *,
    descending: bool = False,
) -> list[str]:
    """Order ``options`` (reading keys, or trial ids) by ``key_series``, ties
    broken by id (:func:`reading_order`: trial id, then participant).

    Trials the key doesn't cover sort last regardless of direction — an unranked
    trial is missing information, not an extreme value, so it shouldn't lead.
    """
    if key_series is None or key_series.empty:
        return sorted(options, key=reading_order)
    lookup = _series_lookup(key_series)
    ranked = [o for o in options if o in lookup and pd.notna(lookup[o])]
    ranked_set = set(ranked)
    unranked = sorted((o for o in options if o not in ranked_set), key=reading_order)
    ranked.sort(
        key=lambda o: (_sort_scalar(lookup[o]), reading_order(o)), reverse=descending
    )
    return ranked + unranked


def _series_lookup(series: pd.Series) -> dict[str, Any]:
    """``series`` as a dict — through lists, which on a pandas-3 string index
    is several times faster than ``Series.to_dict``; the picker builds one for
    every trial in the pool on every rerun."""
    return dict(zip(series.index.tolist(), series.tolist()))


def _sort_scalar(value: object) -> tuple[int, float | str]:
    """A comparable key for a cell that may be numeric, boolean or text."""
    if isinstance(value, bool):
        return (0, float(value))
    try:
        # Text that does not parse as a number raises, and sorts as text.
        return (0, float(cast("SupportsFloat | str", value)))
    except (TypeError, ValueError):
        return (1, str(value))


def format_sort_value(value: object) -> str:
    """A sort key's value, short enough to ride along in a picker option.

    Sorting the pool is only useful if you can *see* what you sorted by — an
    ordering with the ordering key hidden just looks shuffled. Integers keep a
    thousands separator, floats get one decimal, booleans read Yes/No.
    """
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return "—"
    if isinstance(value, (bool, np.bool_)):
        return "Yes" if value else "No"
    if isinstance(value, (int, float, np.integer, np.floating)):
        number = float(value)
        return f"{number:,.0f}" if number == int(number) else f"{number:,.1f}"
    return str(value)


def trial_sort_default_key(key_prefix: str) -> str:
    """Session key holding the sort option the picker offers first (its default)."""
    return f"_{key_prefix}_trial_sort_default"


def trial_sort_is_set(key_prefix: str) -> bool:
    """Whether the trial list is in an order other than the picker's default.

    Reads what the ⇅ popover last stored: true for any other key and for Data
    order reversed, false before the popover has run. Descending has no effect
    on Trial ID order, which the popover returns unsorted.
    """
    default = st.session_state.get(trial_sort_default_key(key_prefix))
    if default is None:
        return False
    choice = cast("str", st.session_state.get(f"{key_prefix}_trial_sort", default))
    if choice != default:
        return True
    return choice != TRIAL_SORT_DEFAULT and bool(
        st.session_state.get(f"{key_prefix}_trial_sort_desc")
    )


def _render_trial_sort_popover(
    host: DeltaGenerator,
    combos: pd.DataFrame,
    trial_field: str,
    key_prefix: str,
    *,
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
) -> tuple[pd.Series | None, bool, str]:
    """The ⇅ sort control beside the trial picker.

    Lives in a popover rather than inline: the picker row is already a selectbox,
    a slider and two step buttons wide, and sorting is a "set it once" choice, not
    a per-trial one. Returns ``(key_series, descending, choice)`` for
    :func:`sort_trial_options` — ``(None, False, TRIAL_SORT_DEFAULT)`` for
    *Trial ID* order. The chosen key's *name* comes back too, because the picker
    labels the ordering it's showing.
    """
    keys = trial_sort_keys(
        combos,
        trial_field,
        words=words,
        fixations=fixations,
        label_of=active_all(st.session_state).label,
    )
    if not keys:
        return None, False, TRIAL_SORT_DEFAULT
    # Data order leads and is the default; Trial ID follows it.
    default = TRIAL_SORT_DATA_ORDER if TRIAL_SORT_DATA_ORDER in keys else None
    options = [
        *([default] if default else []),
        TRIAL_SORT_DEFAULT,
        *(k for k in keys if k != default),
    ]
    state_key = f"{key_prefix}_trial_sort"
    if st.session_state.get(state_key) not in options:
        st.session_state[state_key] = options[0]
    st.session_state[trial_sort_default_key(key_prefix)] = options[0]
    # Named for screen readers; `styles.py` draws ⇅ alone.
    with host.popover(
        "Sort the trial list",
        width="content",
        wrap=True,
        help="Sort the trial list",
        key=f"iconpop_sort_trial_{key_prefix}",
    ):
        editor = ModelMenu(owner=reading_owner)
        choice = labeled(
            st.container(key=state_key),
            "selectbox",
            "Sort trials by",
            editor=editor,
            vocabulary=tuple(options),
            options=options,
            key=state_key,
            help="Sort the trial list by a statistic or by a participant, text "
            "or condition property.",
        )
        descending = labeled(
            st,
            "checkbox",
            "Descending",
            editor=editor,
            key=f"{key_prefix}_trial_sort_desc",
            help="Reverse the order.",
        )
    if choice == TRIAL_SORT_DEFAULT:
        return None, False, TRIAL_SORT_DEFAULT
    return keys[choice], bool(descending), choice


# --- One ◀ ▶ that advances both compared trials -------------------------------
# The two pickers are built in different modules (A here, B in `tabs.py`), so the
# linked step is a callback on one side writing the *other* side's selection. It
# needs the other list, which is why each picker publishes what it just rendered.
# Both directions clamp independently: a side that has run out simply stays put
# while the other keeps stepping.

#: The ⚙️ Compare options checkbox that arms the link. UI-only — a navigation
#: control, not a render setting, so it is deliberately not on the share link or
#: in a saved config.
COMPARE_STEP_LINK_KEY = "single_compare_step_linked"

#: Scanpath B's canonical selection (a *label*; see the snapshot note below).
COMPARE_TRIAL_KEY = "single_compare_trial"

#: What the *Compare To* picker last rendered: ``(label, participant, trial)``
#: per candidate, in display order.
COMPARE_OPTIONS_SNAPSHOT_KEY = "_compare_options_snapshot"


def trial_options_snapshot_key(key_prefix: str) -> str:
    """Session key holding the trial picker's options as it last rendered them."""
    return f"_{key_prefix}_trial_options" if key_prefix else "_trial_options"


def compare_step_linked() -> bool:
    """True when ◀ ▶ should advance scanpath A **and** B.

    Both halves matter: the checkbox only exists while compare mode is on, and
    Streamlit drops an unrendered widget's key, so a stale ``True`` must not
    quietly steer the main picker once the user has left compare mode.
    """
    return bool(
        st.session_state.get("single_compare_toggle")
        and st.session_state.get(COMPARE_STEP_LINK_KEY)
    )


def reading_owner() -> tuple[object, ...]:
    """The source of a reading, including a dataset pick in the current browser message."""
    state = st.session_state
    return (
        *dataset_owner(),
        state.get("_pending_source_choice") or state.get("data_source_picker"),
    )


def remember_compare_identity() -> None:
    """Record the reading behind the submitted label before A can relabel B's choices."""
    current = st.session_state.get(COMPARE_TRIAL_KEY)
    for label, participant, trial in st.session_state.get(
        COMPARE_OPTIONS_SNAPSHOT_KEY, ()
    ):
        if label == current:
            st.session_state[COMPARE_IDENTITY_STATE_KEY] = (participant, trial)
            return


def commit_trial_choices(primary: str) -> None:
    """Apply choices sent with a step button before advancing either reading."""
    # B's choices are relative to A. Read them before A's selection changes.
    before = st.session_state.get(COMPARE_TRIAL_KEY)
    commit_pending_choice(COMPARE_TRIAL_KEY)
    commit_pending_choice(COMPARE_TRIAL_KEY, "__slider")
    if st.session_state.get(COMPARE_TRIAL_KEY) != before:
        remember_compare_identity()
    commit_pending_choice(primary)
    commit_pending_choice(primary, "__slider")


def step_within(options: list[str], state_key: str, delta: int) -> int | None:
    """Move ``state_key``'s selection ``delta`` places within ``options``.

    Clamped to the ends, and clamped *independently* of any other picker — the
    linked step is "advance both", not "keep them aligned": the two pools have
    different sizes (B has its own filters, and a cross-dataset B is another
    corpus entirely), so their indices carry no shared meaning.

    Returns the new index, or ``None`` when there was nothing to step.
    """
    opts = list(options or [])
    if not opts:
        return None
    try:
        pos = opts.index(st.session_state.get(state_key))
    except ValueError:
        pos = 0
    new_pos = max(0, min(pos + delta, len(opts) - 1))
    st.session_state[state_key] = opts[new_pos]
    return new_pos


def at_list_end(options: list[str], state_key: str, delta: int) -> bool:
    """True when ``state_key``'s selection cannot move ``delta`` within ``options``.

    Used to decide whether a step button is dead. An unknown list answers
    **False** so the button stays live: a click that turns out to be a no-op is a
    better failure than a button greyed out while the other side could still move.
    """
    opts = list(options or [])
    if not opts:
        return False
    try:
        pos = opts.index(st.session_state.get(state_key))
    except ValueError:
        return False
    return not (0 <= pos + delta < len(opts))


def step_linked_compare(delta: int) -> None:
    """Advance scanpath **B** by ``delta``, resolved against the list A last saw.

    Written as an *identity* rather than an index or a label, because both are
    unstable across this step: ``build_comparison_options`` builds B's pool
    relative to A (📄 same-text first, then 👤 same-participant), so once A
    moves, B's list is re-ordered *and* re-labelled — the same trial can gain or
    lose its 📄 marker. Parking the identity in the same
    pending slot the ``?compare=`` deep link uses lets the rebuilt picker re-find
    the trial the user was actually looking at.
    """
    from .session_keys import PENDING_COMPARE_STATE_KEY

    snapshot = list(st.session_state.get(COMPARE_OPTIONS_SNAPSHOT_KEY) or [])
    if not snapshot:
        return
    labels = [row[0] for row in snapshot]
    try:
        pos = labels.index(st.session_state.get(COMPARE_TRIAL_KEY))
    except ValueError:
        pos = 0
    _, participant, trial = snapshot[max(0, min(pos + delta, len(snapshot) - 1))]
    st.session_state[PENDING_COMPARE_STATE_KEY] = {
        "participant_id": participant,
        "trial_id": trial,
    }


#: ``{"<key prefix>|<dataset>": trial id}``: the trial each
#: dataset's picker was last on.
_TRIAL_BY_DATASET_KEY = "_trial_by_dataset"


def forget_trial_memory(session: MutableMapping[Any, Any], dataset: str) -> None:
    """Drop the readings each picker remembers for ``dataset`` once it is
    removed. A picker last drawn on ``dataset`` also lets go of the reading it
    holds, so a dataset that later takes the name opens on its own first trial
    rather than on one of the removed dataset's readings."""
    remembered = session.get(_TRIAL_BY_DATASET_KEY) or {}
    if any(key.partition("|")[2] == dataset for key in remembered):
        session[_TRIAL_BY_DATASET_KEY] = {
            key: value
            for key, value in remembered.items()
            if key.partition("|")[2] != dataset
        }
    notes = f"{_TRIAL_BY_DATASET_KEY}_"
    for key in [k for k in list(session.keys()) if str(k).startswith(notes)]:
        if session.get(key) == dataset:
            prefix = str(key)[len(notes) :]
            session.pop(key, None)
            session.pop(f"{prefix}_trial_id", None)
            session.pop(f"{prefix}_trial_pos", None)


def row_tail(
    column: DeltaGenerator,
    key_prefix: str,
    reserve_screen_cell: Callable[[DeltaGenerator], None],
) -> DeltaGenerator:
    """Lay out a selector row's last cell: the screen navigator, then the menus.

    ``reserve_screen_cell`` is handed the cell's container to keep a slot for
    the screen navigator (filled once the trial is resolved). Returns the
    ``railbtn_*`` cluster after it, where the row's ⇅ 🔎 ✏️ go — at the row's
    right end, while ◀ ▶ stay beside the slider they step.
    """
    tail = column.container(
        key=f"{key_prefix}_row_tail",
        horizontal=True,
        vertical_alignment="bottom",
        gap="small",
    )
    reserve_screen_cell(tail)
    return tail.container(key=f"railbtn_{key_prefix}_menus", width="content")


#: The key prefix of the main trial picker. Compare's B picker has its own, and
#: Essentials keeps that one whole so a compared pair can still be navigated.
_MAIN_PICKER_PREFIX = "single"


def _advanced_part(host: DeltaGenerator, name: str, key_prefix: str) -> DeltaGenerator:
    """``host``, or a Full-only container in it for the main picker.

    Essentials hides the container with CSS, so what it holds is still drawn and
    keeps its value. Any other picker (Compare's B) gets ``host`` itself.
    """
    if key_prefix != _MAIN_PICKER_PREFIX:
        return host
    return ui_mode.advanced_only(host, name)


def _reading_pool(
    combos: pd.DataFrame, trial_field: str
) -> tuple[pd.DataFrame, dict[str, int], list[str], dict[str, list[str]]]:
    """The pool's readings, one row each; each reading key's row position;
    the keys in reading order; and the keys under each trial id.

    Stops the run with a warning when no reading is left to pick.
    """
    # One option per *reading*, never one per trial id: cut to the first reader
    # of each id, a dataset that gives every reader the same Trial IDs would
    # offer one reader's readings alone.
    available_trials = combos.dropna(subset=[trial_field]).drop_duplicates(
        subset=["participant_id", trial_field]
    )
    # Reading key → its row's position in `available_trials`.
    keys = combo_reading_keys(available_trials, trial_field)
    position = dict(zip(cast("list[str]", keys.tolist()), range(len(keys))))
    trial_options = sorted(position, key=reading_order)
    if not trial_options:
        st.warning(
            "No trials match the filters. Clear one, or use ✕ Clear all filters."
        )
        st.stop()
    return available_trials, position, trial_options, readings_by_trial(trial_options)


def _base_option_labels(
    available_trials: pd.DataFrame,
    trial_field: str,
    trial_options: list[str],
    by_trial: dict[str, list[str]],
) -> tuple[dict[str, str], dict[str, tuple[str, str]], tuple[str, ...]]:
    """Each reading's label, unique across the pool; its ``(participant,
    trial)``; and the names of the trial id's parts, for the picker's help."""
    # Each id shown part by part, and the help says what the parts are.
    id_display, id_part_names = trial_id_layout(
        available_trials,
        trial_field,
        composite_cols=st.session_state.get("_composite_trial_columns") or (),
    )
    # The browser names the picked option by its label, so no two may share
    # one: a Trial ID several readers have adds the reader, as *Trial B* does.
    # Allocated in id order, so the labels do not change with the ⇅ order.
    base_labels: dict[str, str] = {}
    reading_of: dict[str, tuple[str, str]] = {}
    used_labels: set[str] = set()
    for key in trial_options:
        participant, trial = reading_of[key] = cast(
            "tuple[str, str]", split_reading_key(key)
        )
        shown = id_display.get(trial) or trial_display_label(trial)
        if len(by_trial[trial]) > 1:
            shown = f"{shown} [{participant}]"
        base_labels[key] = allocate_label(shown, f"{shown} [{trial}]", used_labels)
    return base_labels, reading_of, id_part_names


@dataclass
class _OptionLabels:
    """The trial picker's option labels: each reading's base label, then its
    annotation badges, then its sort value while the pool is sorted."""

    base: dict[str, str]
    reading_of: dict[str, tuple[str, str]]
    position: dict[str, int]
    by_trial: dict[str, list[str]]
    #: Read once: a picker lists every trial in the pool, and going through the
    #: session for each one costs ~0.3 s a rerun at OneStop scale.
    store: Mapping[Key, Entry]
    #: Filled once the ⇅ popover has rendered, so an active ordering is
    #: *visible* in the picker itself rather than only inside the popover.
    sort_values: dict[str, str]
    #: Every label made once, when the order is final: Streamlit formats each
    #: option more than once a run, and the slider's twice over.
    made: dict[str, str]

    def label(self, value: str) -> str:
        """``value``'s label, made afresh."""
        key = (
            value
            if value in self.reading_of
            else resolve_reading(value, self.position, self.by_trial)[0]
        )
        if key is None:
            return trial_display_label(value)
        participant, trial = self.reading_of[key]
        marks = annotation_markers(participant, trial, store=self.store)
        base = self.base[key]
        # The badges follow the trial, so a narrow picker cuts the badges
        # rather than the trial.
        label = f"{base} {marks}" if marks else base
        shown = self.sort_values.get(key)
        return f"{label}  ·  {shown}" if shown else label

    def formatted(self, value: str) -> str:
        """``value``'s label: the one made with the final order, else afresh."""
        label = self.made.get(value)
        return self.label(value) if label is None else label


def _resolve_current_reading(
    key_prefix: str,
    trial_id_key: str,
    trial_options: list[str],
    position: dict[str, int],
    by_trial: dict[str, list[str]],
) -> tuple[str, bool, dict[str, str | None], str | None]:
    """The reading the picker opens on, written back to ``trial_id_key``.

    Returns it, whether it was seeded (no reading was chosen, so the pool's
    first stands in), the readings each picker and dataset were last on, and
    the dataset open now.
    """
    raw_value = st.session_state.get(trial_id_key)
    # The trial each dataset was last on, so switching away and back returns
    # to it rather than to the first trial.
    dataset = annotations_dataset(st.session_state)
    remembered = cast(
        "dict[str, str | None]",
        st.session_state.setdefault(_TRIAL_BY_DATASET_KEY, {}),
    )
    last_dataset_key = f"{_TRIAL_BY_DATASET_KEY}_{key_prefix}"
    previous = st.session_state.get(last_dataset_key, dataset)
    st.session_state[last_dataset_key] = dataset
    # A reading key names its reading; a trial id alone names it only when one
    # reader has that id — never the first of several.
    current_label = resolve_reading(raw_value, position, by_trial)[0]
    # A trial carried over from the dataset left behind is not a choice; one a
    # link or a restored settings file put there with the switch is.
    chosen = resolve_reading(
        st.session_state.pop(f"_{key_prefix}_trial_chosen", None), position, by_trial
    )[0]
    carried = (
        previous != dataset
        and current_label != chosen
        and current_label == remembered.get(f"{key_prefix}|{previous}")
    )
    back_to = remembered.get(f"{key_prefix}|{dataset}")
    if carried or current_label is None:
        current_label = back_to if back_to in position else None
    # Seeded rather than chosen: re-seeded to the *sorted* list's first trial
    # once the ⇅ order is known (data order's first, not the id's).
    seeded = current_label is None
    if current_label is None:
        current_label = trial_options[0]
    st.session_state[trial_id_key] = current_label
    return current_label, seeded, remembered, dataset


def _draw_stepping_row(
    host: DeltaGenerator | ModuleType,
    key_prefix: str,
    *,
    leading_renderer: Callable[[DeltaGenerator], None] | None,
    filter_renderer: Callable[[DeltaGenerator], None] | None,
    trailing_renderer: Callable[[DeltaGenerator], None] | None,
) -> tuple[DeltaGenerator, DeltaGenerator, DeltaGenerator, DeltaGenerator]:
    """Lay out the picker row of a pool of several trials, filling the
    dataset cell and 🔎. Returns the selectbox's, the slider's, the ◀ ▶ and
    the ⇅ cells, for the caller to fill."""
    # ONE row for everything: [dataset] [trial] [slider] [◀ ▶ ⇅ 🔎]. The
    # trial filters live in the 🔎 popover at the end of this row. The
    # dataset picker keeps its width on purpose (you may be comparing two
    # datasets, and the label is what tells them apart) — the slider gives
    # up the room instead, and the filter is an icon, which is what makes
    # six controls fit.
    #
    # The three triggers share ONE trailing column as a `railbtn_*` cluster,
    # which styles.py packs right at a uniform 3px spacing. A column each
    # would put a full gutter between them, so a prev/next *pair* would not
    # read as a pair.
    lead_col, sel_col, slider_col, trail_col, *extra = cast(
        "list[DeltaGenerator]",
        host.columns(
            SELECTOR_ROW_GRID + ([SELECTOR_SCREEN_TRACK] if trailing_renderer else []),
            vertical_alignment="bottom",
        ),
    )
    if leading_renderer is not None:
        leading_renderer(lead_col)
    menus = (
        row_tail(extra[0], key_prefix, trailing_renderer)
        if trailing_renderer is not None
        else None
    )
    trail = trail_col.container(
        key=f"railbtn_{key_prefix}_trail{'_steps' if menus else ''}"
    )
    # Created in display order (◀ ▶ then ⇅) but filled out of order: the sort
    # popover has to render first, because the order it returns is what the
    # selectbox, the slider and the ◀ ▶ steps all walk. With a screen cell,
    # ⇅ 🔎 ✏️ close the row after it, and ◀ ▶ stay by the slider.
    step_col = trail.container(key=f"railbtn_{key_prefix}_step")
    cluster = trail if menus is None else menus
    sort_col = cluster.container(key=f"railbtn_{key_prefix}_sort")
    filter_col = cluster.container(key=f"railbtn_{key_prefix}_filter")
    # Filled by the caller, which owns the filter widgets — but created here,
    # in display order, so 🔎 lands after ⇅ in the cluster.
    if filter_renderer is not None:
        filter_renderer(filter_col)
    return sel_col, slider_col, step_col, sort_col


def _draw_solo_row(
    host: DeltaGenerator | ModuleType,
    key_prefix: str,
    *,
    leading_renderer: Callable[[DeltaGenerator], None] | None,
    filter_renderer: Callable[[DeltaGenerator], None] | None,
    trailing_renderer: Callable[[DeltaGenerator], None] | None,
) -> DeltaGenerator:
    """Lay out the picker row of a one-trial pool, filling the dataset cell
    and 🔎. Returns the selectbox's cell."""
    # A one-trial pool has no slider (`st.select_slider` throws on a single
    # option) and nothing to step through, but it still needs the dataset
    # picker and the filters: a pool of one is *usually the result of a
    # filter*, so this is exactly when the user reaches for them.
    lead_col, sel_col, trail_col, *extra = cast(
        "list[DeltaGenerator]",
        host.columns(
            SELECTOR_ROW_TRIO + ([SELECTOR_SCREEN_TRACK] if trailing_renderer else []),
            vertical_alignment="bottom",
        ),
    )
    if leading_renderer is not None:
        leading_renderer(lead_col)
    menus = (
        row_tail(extra[0], key_prefix, trailing_renderer)
        if trailing_renderer is not None
        else None
    )
    if filter_renderer is not None:
        filter_renderer(
            (trail_col if menus is None else menus).container(
                key=f"railbtn_{key_prefix}_filter_solo"
            )
        )
    return sel_col


def _sort_trial_pool(
    sort_col: DeltaGenerator,
    combos: pd.DataFrame,
    trial_field: str,
    key_prefix: str,
    trial_options: list[str],
    *,
    sort_values: dict[str, str],
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
) -> tuple[list[str], str] | None:
    """Draw the ⇅ popover and order the pool by its choice.

    Returns the ordered pool and the picker's label, which names an ordering
    other than the default; ``None`` while the pool is unsorted. Fills
    ``sort_values`` with each option's sort value for its label.
    """
    # Each of the three step/sort triggers goes in a `railbtn_*` container
    # so styles.py can give the whole cluster above the plot one button
    # shape, matching the pill-shaped labelled buttons on the rows above
    # and below.
    sort_key, sort_desc, sort_choice = _render_trial_sort_popover(
        _advanced_part(sort_col, ui_mode.TRIAL_SORT, key_prefix),
        combos,
        trial_field,
        key_prefix,
        words=words,
        fixations=fixations,
    )
    if sort_key is None:
        return None
    trial_options = sort_trial_options(trial_options, sort_key, descending=sort_desc)
    # Data order is the default and its values are bare ranks,
    # so it carries no per-option value and names itself only reversed.
    if sort_choice != TRIAL_SORT_DATA_ORDER:
        lookup = _series_lookup(sort_key)
        sort_values.update(
            {opt: format_sort_value(lookup.get(opt)) for opt in trial_options}
        )
    picker_label = "Select trial"
    if sort_choice != TRIAL_SORT_DATA_ORDER or sort_desc:
        picker_label = f"Select trial  ·  by {sort_choice} {'↓' if sort_desc else '↑'}"
    return trial_options, picker_label


def _step_trial(trial_options: list[str], trial_id_key: str, delta: int) -> None:
    """◀ / ▶ : move the canonical selection one trial earlier/later."""
    commit_trial_choices(trial_id_key)
    step_within(trial_options, trial_id_key, delta)
    # While the link is armed, the same ±1 also moves scanpath B.
    if compare_step_linked():
        step_linked_compare(delta)


def _slider_option_label(
    value: str, *, idx_of: Mapping[str, int], n_trials: int, labels: _OptionLabels
) -> str:
    """``index/TOTAL · label``: index first, then the id — the slider doubles
    as the counter, so a separate "Trial X / N" caption is redundant."""
    return f"{idx_of.get(value, 0) + 1}/{n_trials}  ·  {labels.formatted(value)}"


def _draw_trial_steps(
    editor: ModelMenu,
    slider_col: DeltaGenerator,
    step_col: DeltaGenerator,
    current_idx: int,
    *,
    trial_options: list[str],
    labels: _OptionLabels,
    vocabulary: tuple[tuple[str, str], ...],
    key_prefix: str,
    trial_id_key: str,
    slider_key: str,
) -> None:
    """The scrubbing slider and the ◀ ▶ steps of a pool of several trials."""
    n_trials = len(trial_options)
    slider_label = partial(
        _slider_option_label,
        idx_of={opt: i for i, opt in enumerate(trial_options)},
        n_trials=n_trials,
        labels=labels,
    )
    slider_labels = {opt: slider_label(opt) for opt in trial_options}
    with _advanced_part(slider_col, ui_mode.TRIAL_SLIDER, key_prefix):
        editor.draw(
            st.container(key=slider_key).select_slider,
            "Trial",
            vocabulary=vocabulary,
            options=trial_options,
            key=(trial_id_key, "__slider"),
            help=f"Move through the {n_trials} trials. Each shows its "
            "index/total and id, plus the sort value when the list is "
            "sorted. To jump to an id, use the dropdown.",
            label_visibility="collapsed",
            format_func=lambda value: slider_labels.get(value) or slider_label(value),
        )
    # Both step buttons in the keyed container reserved above, which styles.py
    # lays out as a flex ROW (a Streamlit vertical block stacks its children
    # by default).
    # Linked, a button stays live until BOTH sides have run out — a
    # side at the end of its own list just stays put while the other keeps
    # stepping. `at_list_end` answers False for a list it can't see, so the
    # worst case is a click that moves only one scanpath.
    linked = compare_step_linked()
    compare_snapshot = (
        [row[0] for row in (st.session_state.get(COMPARE_OPTIONS_SNAPSHOT_KEY) or [])]
        if linked
        else []
    )
    step_help = " Linked: also steps the compared trial." if linked else ""
    step = partial(_step_trial, trial_options, trial_id_key)
    # `spoken` names the glyph buttons for screen readers.
    step_col.button(
        f"◀ {spoken('Previous trial')}",
        key=f"{key_prefix}_prev_trial" if key_prefix else "prev_trial",
        wrap=True,
        on_click=step,
        args=(-1,),
        disabled=current_idx == 0
        and (not linked or at_list_end(compare_snapshot, COMPARE_TRIAL_KEY, -1)),
        help="Previous trial (Left arrow)." + step_help,
    )
    step_col.button(
        f"▶ {spoken('Next trial')}",
        key=f"{key_prefix}_next_trial" if key_prefix else "next_trial",
        wrap=True,
        on_click=step,
        args=(1,),
        disabled=current_idx == n_trials - 1
        and (not linked or at_list_end(compare_snapshot, COMPARE_TRIAL_KEY, 1)),
        help="Next trial (Right arrow)." + step_help,
    )


def _select_trial_none_mode(
    combos: pd.DataFrame,
    trial_field: str,
    text_field: str,
    key_prefix: str,
    picker_host: DeltaGenerator | None = None,
    *,
    words: pd.DataFrame | None = None,
    fixations: pd.DataFrame | None = None,
    leading_renderer: Callable[[DeltaGenerator], None] | None = None,
    filter_renderer: Callable[[DeltaGenerator], None] | None = None,
    trailing_renderer: Callable[[DeltaGenerator], None] | None = None,
) -> tuple[str | None, str | None, str | None]:
    """The trial picker: **dataset + selectbox + scrubbing slider + ◀ ▶ steps + ⇅
    sort + 🔎 filters**, all on one row. The slider thumb shows ``index/TOTAL · id``
    (index first). The pool is narrowed upstream (the "Narrow by" multiselects +
    the "More" filters), so this just picks one trial from it and orders it.

    Creates its own row of columns, so call it where columns are allowed (the
    Scanpath/Corpus body), not nested inside another column. ``picker_host``
    (when given) is the container to render into; defaults to the current one.
    ``words`` / ``fixations`` (optional) unlock the computed sort keys;
    without them only column-based orderings are offered.

    ``trailing_renderer`` (optional) is handed a slot in one more column at
    the row's right end — the multipart screen navigator, which the caller can
    only draw once the trial is resolved, so it keeps the slot and fills it
    later. The row's ⇅ 🔎 ✏️ then move after it (``row_tail``)."""
    host = picker_host if picker_host is not None else st
    available_trials, position, trial_options, by_trial = _reading_pool(
        combos, trial_field
    )
    base_labels, reading_of, id_part_names = _base_option_labels(
        available_trials, trial_field, trial_options, by_trial
    )
    labels = _OptionLabels(
        base=base_labels,
        reading_of=reading_of,
        position=position,
        by_trial=by_trial,
        store=store_for_prefix(),
        sort_values={},
        made={},
    )

    n_trials = len(trial_options)
    picker_label = "Select trial"
    trial_id_key = f"{key_prefix}_trial_id" if key_prefix else "_trial_picker_selection"
    slider_key = f"{key_prefix}_trial_pos" if key_prefix else "trial_pos"

    # The selectbox (`*_trial_id`) is the canonical selection — the deep-link /
    # Save-&-restore code seeds it (`_restore_selection`). The slider mirrors it
    # and ◀ ▶ step it; all stay in sync via the reading key.
    current_label, seeded, remembered, dataset = _resolve_current_reading(
        key_prefix, trial_id_key, trial_options, position, by_trial
    )

    steps_at = None
    if n_trials > 1:
        sel_col, slider_col, step_col, sort_col = _draw_stepping_row(
            host,
            key_prefix,
            leading_renderer=leading_renderer,
            filter_renderer=filter_renderer,
            trailing_renderer=trailing_renderer,
        )
        # Order the pool *before* the widgets read `trial_options`, so the
        # selectbox, the slider and the ◀ ▶ steps all walk the same order. The
        # canonical selection is a reading key, so re-sorting never changes which
        # trial is selected — only where it sits in the list.
        ordered = _sort_trial_pool(
            sort_col,
            combos,
            trial_field,
            key_prefix,
            trial_options,
            sort_values=labels.sort_values,
            words=words,
            fixations=fixations,
        )
        if ordered is not None:
            trial_options, picker_label = ordered
            if seeded:
                current_label = trial_options[0]
                st.session_state[trial_id_key] = current_label
        steps_at = (slider_col, step_col, trial_options.index(current_label))
    else:
        sel_col = _draw_solo_row(
            host,
            key_prefix,
            leading_renderer=leading_renderer,
            filter_renderer=filter_renderer,
            trailing_renderer=trailing_renderer,
        )

    # Publish the list as rendered (post-sort), so the *Compare To* picker's
    # linked ◀ ▶ can step this picker without rebuilding its ordering.
    st.session_state[trial_options_snapshot_key(key_prefix)] = list(trial_options)
    remembered[f"{key_prefix}|{dataset}"] = current_label
    labels.made.update({opt: labels.label(opt) for opt in trial_options})
    vocabulary = tuple(labels.made.items())
    editor = ModelMenu(owner=reading_owner)

    # The label is shown so its help "?" icon (the type-to-search hint) is visible
    # — a collapsed label hides it.
    selected_trial_label = editor.draw(
        sel_col.container(key=trial_id_key).selectbox,
        picker_label,
        vocabulary=vocabulary,
        options=trial_options,
        key=trial_id_key,
        format_func=labels.formatted,
        help=" ".join(
            filter(
                None,
                (
                    trial_id_help(id_part_names),
                    "Type to narrow the list. ★ favorite · 🏷️ tagged · 📝 has "
                    "notes. When the list is sorted, each option ends with "
                    "that trial's sort value.",
                ),
            )
        ),
    )
    widen_menu(trial_id_key, labels.made.values())

    if steps_at is not None:
        _draw_trial_steps(
            editor,
            *steps_at,
            trial_options=trial_options,
            labels=labels,
            vocabulary=vocabulary,
            key_prefix=key_prefix,
            trial_id_key=trial_id_key,
            slider_key=slider_key,
        )

    selected_key = resolve_reading(selected_trial_label, position, by_trial)[0]
    if selected_key is None:
        return None, None, None

    chosen = available_trials.iloc[position[selected_key]]
    selected_text = str(chosen[text_field]) if text_field in chosen.index else None
    return cast(
        "tuple[str | None, str | None, str | None]",
        (chosen["participant_id"], chosen["trial_id"], selected_text),
    )


def render_empty_trial_row(
    key_prefix: str,
    *,
    leading_renderer: Callable[[Any], None],
    filter_renderer: Callable[[Any], None],
    screen_renderer: Callable[[Any], None],
) -> None:
    """The picker row while no dataset is open: the dataset cell, then the
    trial picker, its ◀ ▶ steps and its ⇅ sort drawn disabled, with nothing to
    pick. ``filter_renderer`` fills the cluster's filter cell, as the row with
    a dataset hands it the 🔎 filters; ``screen_renderer`` fills the screen
    cell (`row_tail`) before the menus, as on a trial with screens.

    The same tracks and clusters as the row with a dataset
    (`_select_trial_none_mode`), so the page keeps its layout. Its widgets have
    keys of their own: they never write the trial, the sort or the filters a
    link or the next dataset reads (``{key_prefix}_trial_id``,
    ``{key_prefix}_trial_sort``)."""
    lead_col, sel_col, slider_col, trail_col, screen_col = st.columns(
        [*SELECTOR_ROW_GRID, SELECTOR_SCREEN_TRACK], vertical_alignment="bottom"
    )
    leading_renderer(lead_col)
    menus = row_tail(screen_col, key_prefix, screen_renderer)
    sel_col.selectbox(
        "Select trial",
        [],
        index=None,
        placeholder="No trials",
        key=f"{key_prefix}_no_dataset_trial",
        disabled=True,
        help="Open a dataset to pick one of its trials.",
    )
    _advanced_part(slider_col, ui_mode.TRIAL_SLIDER, key_prefix).slider(
        "Trial",
        key=f"{key_prefix}_no_dataset_trial_pos",
        # No position to show over the thumb.
        format=" ",
        disabled=True,
        label_visibility="collapsed",
    )
    steps = trail_col.container(key=f"railbtn_{key_prefix}_trail_steps").container(
        key=f"railbtn_{key_prefix}_step"
    )
    for glyph, name, step in (
        ("◀", "Previous trial", "prev"),
        ("▶", "Next trial", "next"),
    ):
        steps.button(
            f"{glyph} {spoken(name)}",
            key=f"{key_prefix}_no_dataset_{step}_trial",
            wrap=True,
            disabled=True,
        )
    # Named for screen readers; `styles.py` draws ⇅ alone, as on the live sort.
    _advanced_part(
        menus.container(key=f"railbtn_{key_prefix}_sort"),
        ui_mode.TRIAL_SORT,
        key_prefix,
    ).popover(
        "Sort the trial list",
        width="content",
        wrap=True,
        help="Open a dataset to sort its trials.",
        disabled=True,
        key=f"iconpop_sort_trial_{key_prefix}_no_dataset",
    )
    filter_renderer(menus.container(key=f"railbtn_{key_prefix}_filter"))


def select_trial(
    combos: pd.DataFrame,
    key_prefix: str = "",
    picker_host: DeltaGenerator | None = None,
    *,
    words: pd.DataFrame | None = None,
    fixations: pd.DataFrame | None = None,
    leading_renderer: Callable[[DeltaGenerator], None] | None = None,
    filter_renderer: Callable[[DeltaGenerator], None] | None = None,
    trailing_renderer: Callable[[DeltaGenerator], None] | None = None,
) -> tuple[str | None, str | None, str | None]:
    """Pick a specific trial from the (already-narrowed) pool.

    The pool is narrowed by the inline **Narrow by** Text / Participant
    multiselects + the **More** filters (``trial_filters_ui.render_narrow_by`` /
    ``render_trial_filters``), and this always picks one trial via the same
    selectbox + slider + ◀ ▶ arrows — whatever the Trial ID mapping looks like.

    A composite trial id (built from several mapped columns) gets no picker of
    its own: one would make the *shape of the mapping* visible in the UI, and
    stepping through trials must work the same on every dataset. Participant
    and Text are what **Narrow by** is for; the composite flag only tells the
    chip strip to spell the joined id out (``tabs._render_trial_condition_chips``).

    Each option is a *reading* — :func:`reading_key` of its participant and
    trial id — and so is ``{key_prefix}_trial_id``, the state a link or a settings
    file seeds. Readers who share a Trial ID are each an option, labelled
    ``<id> [<participant>]``.

    ``picker_host`` is the container to render into (defaults to the current one);
    the picker builds its own row of columns, so call it where columns are allowed.

    ``words`` / ``fixations`` (optional) are the frames ``combos`` was built from;
    passing them unlocks the ⇅ sort popover's computed keys (fixation count,
    reading time). Without them the sort still offers the column-based orderings.

    Returns:
        Tuple of (participant_id, trial_id, selected_text).
    """
    if combos.empty:
        st.warning(
            "No trials match the filters. Clear one, or use ✕ Clear all filters."
        )
        st.stop()

    trial_field = (
        "unique_trial_id" if "unique_trial_id" in combos.columns else "trial_id"
    )
    text_field = "unique_text_id" if "unique_text_id" in combos.columns else "text_id"

    participant, trial, text = _select_trial_none_mode(
        combos,
        trial_field,
        text_field,
        key_prefix,
        picker_host=picker_host,
        # The row's lead cell (the dataset picker) and its 🔎 filter
        # popover are filled by the caller, which owns those widgets.
        leading_renderer=leading_renderer,
        filter_renderer=filter_renderer,
        trailing_renderer=trailing_renderer,
        words=words,
        fixations=fixations,
    )

    return participant, trial, text


# -----------------------------------------------------------------------------
# Statistics and metadata
# -----------------------------------------------------------------------------


# -----------------------------------------------------------------------------
# Comparison helpers
# -----------------------------------------------------------------------------


def build_comparison_options(
    combos: pd.DataFrame,
    primary_participant: str,
    primary_trial: str,
    primary_text: str | None,
    *,
    cross_dataset: bool = False,
    include_primary: bool = True,
) -> list[tuple[str, str, str, str]]:
    """Build a prioritized list of comparison-trial options.

    Returns ``(participant_id, trial_id, label, markers)`` tuples, where
    ``markers`` leads with the relation icons ``"📄"`` (same text) / ``"👤"`` (same
    participant) and then the trial's annotation markers ``★`` (favorite) / ``🏷️``
    (tagged) / ``📝`` (noted) when present, and ``label`` is
    ``"<markers> <trial_id>"``. Ordered: same-text (📄) first, then same-participant
    (👤), then the rest. A trial that is BOTH same-text and same-participant sorts
    with the 📄 group (text-matches lead) and shows both markers.

    ``cross_dataset`` says ``combos`` describes a *different*
    dataset, and degrades the three id-based signals that would otherwise lie:
    two corpora do not share readers, so 👤 never fires; a foreign trial's ★ /
    🏷️ / 📝 are read from *its* dataset's annotations, never the active
    dataset's, whose matching-looking ids name other trials; and the
    primary trial is not in this pool, so a
    coincidentally identical ``(participant, trial)`` is a real candidate rather
    than the trial being compared. 📄 survives — a text id that matches across
    corpora is exactly the pairing this feature exists for.

    ``include_primary`` keeps the selected trial itself in the pool, so
    B's picker lists every trial A's does and the two position readouts agree.
    It is only a *candidate*: the picker defaults B to the first trial that is
    not A. Pass ``False`` to ask "is there anything else to compare with?" —
    the question the Compare gate asks.
    """
    text_field = "unique_text_id" if "unique_text_id" in combos.columns else "text_id"
    # A trial-id fallback is no text (`data.text_column`): nothing is 📄.
    names_texts = text_column(combos) is not None
    uniq = combos.drop_duplicates(subset=["participant_id", "trial_id"])

    foreign_store = store_for_prefix("cmp") if cross_dataset else None
    rows: list[dict[str, Any]] = []
    for row in uniq.itertuples():
        if (
            not include_primary
            and not cross_dataset
            and (row.participant_id, row.trial_id)
            == (primary_participant, primary_trial)
        ):
            continue
        text_id = getattr(row, text_field, "")
        same_text = bool(
            names_texts and primary_text and str(text_id) == str(primary_text)
        )
        same_participant = not cross_dataset and bool(
            str(row.participant_id) == str(primary_participant)
        )
        markers = (
            (SAME_TEXT_MARKER if same_text else "")
            + (SAME_PARTICIPANT_MARKER if same_participant else "")
            + annotation_markers(row.participant_id, row.trial_id, store=foreign_store)
        )
        rows.append(
            {
                "participant_id": row.participant_id,
                "trial_id": row.trial_id,
                "same_text": same_text,
                "same_participant": same_participant,
                "markers": markers,
            }
        )

    # 📄 group first, then 👤 group, then the rest. same_text is the primary sort
    # key so a both-📄-👤 trial leads the 📄 group. Stable sort preserves combos
    # order within a group.
    rows.sort(
        key=lambda r: (0 if r["same_text"] else 1, 0 if r["same_participant"] else 1)
    )

    # A trial id listed for several readers names each of them.
    listed = Counter(str(r["trial_id"]) for r in rows)
    shared = {trial for trial, count in listed.items() if count > 1}
    used_labels: set[str] = set()
    options: list[tuple[str, str, str, str]] = []
    for r in rows:
        label = compare_option_label(
            r["participant_id"],
            r["trial_id"],
            r["markers"],
            used_labels,
            shared=str(r["trial_id"]) in shared,
        )
        options.append((r["participant_id"], r["trial_id"], label, r["markers"]))
    return options
