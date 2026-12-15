"""Readings: one trial sliced out of a frame, the key a picker stores for it,
how its id and label are written for people, and the frames a cross-dataset
comparison reads.

Streamlit-free, so the API, the CLI and the export bundle slice and name a
reading exactly as the app's trial picker does (`trial_picker`), without a UI
runtime.
"""

from __future__ import annotations

import re
import threading
import weakref
from collections import deque
from collections.abc import Collection, Iterable
from typing import TYPE_CHECKING, Any, cast

import numpy as np
import pandas as pd

from .data import (
    READING_KEY_COLUMNS,
    TEXT_ID_COLUMNS,
    TEXT_ID_MAPPED,
    Assigned,
    assign_derived,
    distinct_key_codes,
    first_reading_rows,
    frame_fingerprint,
    frames_held,
    names_readings,
    stable_id,
)

if TYPE_CHECKING:
    from pandas.api.typing import DataFrameGroupBy

_TRIAL_INDICES: dict[int, Any] = {}
_TRIAL_INDEX_LOCK = threading.Lock()
#: Entries whose source frame was collected, as ``(identity, ref)``. A weakref
#: callback can run during garbage collection while this thread holds the
#: lock, so it only queues here (``deque.append`` is atomic) and code holding
#: the lock drops them.
_RELEASED_INDICES: deque[Any] = deque()


def _drop_released_indices() -> None:
    """Remove collected frames' entries; call with `_TRIAL_INDEX_LOCK` held."""
    while _RELEASED_INDICES:
        identity, ref = _RELEASED_INDICES.popleft()
        if _TRIAL_INDICES.get(identity, (None,))[0] is ref:
            del _TRIAL_INDICES[identity]


def _trial_positions(frame: pd.DataFrame) -> dict[tuple[str, str], np.ndarray]:
    """Share a read-only position index for the lifetime of its source frame.

    Frames with the same assigned fingerprint hold the same rows in the same
    order, so they share one index too — each session's copy of the demo's
    samples (`data.normalized_sample_raw_gaze`) reads the first one's.
    """
    identity = id(frame)
    fingerprint = frame_fingerprint(frame)
    positions: dict[tuple[str, str], np.ndarray] | None = None
    with _TRIAL_INDEX_LOCK:
        _drop_released_indices()
        cached = _TRIAL_INDICES.get(identity)
        if cached is not None and cached[0]() is frame and cached[1] == fingerprint:
            return cached[2]
        if isinstance(fingerprint, Assigned):
            positions = next(
                (
                    entry[2]
                    for entry in tuple(_TRIAL_INDICES.values())
                    if entry[1] == fingerprint and entry[0]() is not None
                ),
                None,
            )

    def release(ref: weakref.ref[pd.DataFrame]) -> None:
        _RELEASED_INDICES.append((identity, ref))

    if positions is None:
        grouped = frame.groupby(["participant_id", "trial_id"], sort=False).indices
        positions = {}
        for key, idx in grouped.items():
            participant, trial = cast("tuple[object, object]", key)
            positions[(str(participant), str(trial))] = np.asarray(idx)
    with _TRIAL_INDEX_LOCK:
        _drop_released_indices()
        _TRIAL_INDICES[identity] = weakref.ref(frame, release), fingerprint, positions
    return positions


def extract_trial(
    frame: pd.DataFrame, participant_id: object, trial_id: object
) -> pd.DataFrame:
    """Rows of one (participant, trial) in source order, via the cached index.

    Slice contiguous rows so Arrow can reuse their buffers. Gathering the
    same rows by integer position can copy whole chunks of a string column.
    The slice is named by its source and reading (`assign_derived`): it is a
    new object on every rerun, and a 1 kHz recording's trial is tens of
    thousands of samples to hash for each cache key it feeds.
    """
    if frame is None or getattr(frame, "empty", True):
        return frame
    key = (str(participant_id), str(trial_id))
    # Held, so a caller's own frame is hashed once here, not again for the name.
    with frames_held(frame):
        pos = _trial_positions(frame).get(key)
        if pos is None or len(pos) == 0:
            return frame.iloc[0:0]
        # Group positions are unique and in source order.
        start, stop = pos[0], pos[-1] + 1
        rows = frame.iloc[start:stop] if stop - start == len(pos) else frame.iloc[pos]
        assign_derived(rows, "extract_trial", frame, key)
    return rows


# The trial picker names a *reading*, ``(participant_id, trial_id)``. Many
# datasets give every reader the same Trial IDs, and a picker keyed on the id
# alone would offer only the first reader's reading of each — and open that one
# under a link that named the second. So its options, its state
# (``{prefix}_trial_id``), its sort keys, its per-dataset memory and what a link
# seeds are all reading keys; only the labels are written for people.

#: Between the participant and the trial id in a reading key. A control
#: character, so no id a dataset writes holds it, and a value without it is a
#: trial id alone — what an older recovery cache holds in ``{prefix}_trial_id``
#: — resolved only when it names one reading.
READING_KEY_SEP = "\x1f"


def reading_key(participant_id: object, trial_id: object) -> str:
    """The trial picker's value for one reading."""
    return f"{participant_id}{READING_KEY_SEP}{trial_id}"


def split_reading_key(value: object) -> tuple[str | None, str | None]:
    """``(participant_id, trial_id)`` from a picker value: ``(None, trial_id)``
    for a trial id alone, ``(None, None)`` for none."""
    if value is None:
        return None, None
    participant, sep, trial = str(value).partition(READING_KEY_SEP)
    return (participant, trial) if sep else (None, participant)


def reading_order(value: object) -> tuple[str, str]:
    """Where a picker value sorts in *Trial ID* order: by its trial id, then its
    participant — a trial id alone sorts by the id."""
    # Inlined rather than through `split_reading_key`: a sort calls it once per
    # trial in the pool, every rerun.
    participant, sep, trial = str(value).partition(READING_KEY_SEP)
    return (trial, participant) if sep else (participant, "")


def readings_by_trial(keys: Iterable[str]) -> dict[str, list[str]]:
    """The reading keys of each trial id among ``keys``."""
    by_trial: dict[str, list[str]] = {}
    for key in keys:
        trial = str(key).partition(READING_KEY_SEP)
        by_trial.setdefault(trial[2] if trial[1] else trial[0], []).append(key)
    return by_trial


def resolve_reading(
    value: object, keys: Collection[str], by_trial: dict[str, list[str]]
) -> tuple[str | None, list[str]]:
    """The reading key among ``keys`` that ``value`` names, and the readings a
    trial id alone could mean when it names more than one.

    A reading key names itself, or nothing once its reading has left the pool.
    A trial id alone names the one reading of that id — and none when several
    readers have it: ``(None, [their keys])``, so the caller can say so rather
    than pick one of them."""
    if value is None:
        return None, []
    if value in keys:
        return cast("str", value), []
    participant, trial = split_reading_key(value)
    if participant is not None:
        return None, []
    matches = by_trial.get(str(trial), [])
    if len(matches) == 1:
        return matches[0], []
    return None, list(matches)


def combo_reading_keys(combos: pd.DataFrame, trial_field: str) -> pd.Series:
    """Each ``combos`` row's reading key, aligned with its index."""
    if combos is None or combos.empty or trial_field not in combos.columns:
        return pd.Series(dtype=object)
    return (
        combos["participant_id"].astype(str)
        + READING_KEY_SEP
        + combos[trial_field].astype(str)
    )


def trial_display_label(trial_id: object) -> str:
    """Human-readable label for a trial id in the pickers.

    A per-page trial id reads cleanly — ``Lit_Alchemist_4__page_07`` →
    ``Lit_Alchemist_4 · page 7`` (the id stays zero-padded so it sorts
    numerically; only the display drops the padding). Any other id passes
    through unchanged, so this is a no-op for every corpus that does not name
    its trials by page."""
    text = str(trial_id)
    stim, sep, page = text.rpartition("__page_")
    if sep and page.isdigit():
        return f"{stim} · page {int(page)}"
    return text


# --- A trial id spelled out part by part --------------------------------------
# A trial id is usually several ids joined with "_" — OneStop's
# `l37_1129_2_2_1_Adv_r1` is reader `l37_1129`, text `2_2_1_Adv`, reading `r1`.
# The pickers show it with " · " between the parts so you can tell where one
# ends, which a plain split on "_" cannot do: the reader id has an underscore of
# its own. So the parts are found from the ids the trial is known to be made of —
# its participant, its text, a composite mapping's columns — and an id that
# matches none of them is shown exactly as it is. Only the display changes: the
# selection, the deep link and every export keep the id itself.
#
# The text id is one part, as it is everywhere else in the app, and a first
# reading (`r0`) is not shown — only a repeated one says which reading it is.

#: What the pickers put between the parts of a trial id.
TRIAL_ID_PART_SEPARATOR = " · "

#: The reading number a first reading carries, which the display leaves
#: out. A OneStop report that mixes both readings composes `_r0` / `_r1`;
#: `data._disambiguate_repeated_readings` leaves a first reading unsuffixed
#: and numbers the next `_r2`.
FIRST_READING = "r0"

_READING_SUFFIX = re.compile(r"_(r\d+)$")


def trial_id_parts(
    trial_id: object,
    *,
    participant_id: object = None,
    text_id: object = None,
    components: list[tuple[str, str]] | None = None,
) -> list[tuple[str, str]]:
    """``(name, value)`` for each part of ``trial_id``, in the order it is written.

    ``components`` (a composite trial mapping's ``(column, value)`` pairs) are the
    answer outright. Otherwise the id is read as ``[<participant>_]<text>[_rN]``.
    An id that shape does not account for entirely is one part,
    ``("trial id", trial_id)``.
    """
    if components:
        return [(str(name), str(value)) for name, value in components]
    tid = str(trial_id)
    whole = [("trial id", tid)]
    pid = "" if participant_id is None else str(participant_id)
    text = "" if text_id is None else str(text_id)
    parts: list[tuple[str, str]] = []
    rest = tid
    if pid and rest.startswith(f"{pid}_"):
        parts.append(("participant", pid))
        rest = rest[len(pid) + 1 :]
    if text and text != tid and (rest == text or rest.startswith(f"{text}_")):
        parts.append(("text", text))
        rest = rest[len(text) + 1 :]
    # Split only an id its parts account for entirely: the text must be in it,
    # and anything after the text a reading number. `synthetic_2line_demo`
    # starts with its reader's id, but is not made of it.
    if not parts or parts[-1][0] == "participant":
        return whole
    if rest:
        if not (rest[:1] == "r" and rest[1:].isdigit()):
            return whole
        parts.append(("reading", rest))
    return parts


def shown_parts(parts: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """The parts the display writes: all but a first reading."""
    return [
        (name, value)
        for name, value in parts
        if not (name == "reading" and value == FIRST_READING)
    ]


def trial_id_display(parts: list[tuple[str, str]]) -> str:
    """A trial id as the pickers show it: its parts, `TRIAL_ID_PART_SEPARATOR`-joined.

    A first reading is left out, and an id that does not split still
    has a trailing reading number set off by the separator, not an underscore.
    """
    parts = shown_parts(parts)
    if len(parts) == 1:
        label = trial_display_label(parts[0][1])
        return _READING_SUFFIX.sub(rf"{TRIAL_ID_PART_SEPARATOR}\1", label)
    return TRIAL_ID_PART_SEPARATOR.join(value for _, value in parts)


def trial_id_layout(
    combos: pd.DataFrame,
    trial_field: str = "trial_id",
    *,
    composite_cols: Iterable[str] = (),
) -> tuple[dict[str, str], tuple[str, ...]]:
    """Display string per trial id in ``combos``, plus the part names they share.

    ``composite_cols`` are the composite trial mapping's columns (carried on
    ``combos``). The part names are the most common shown layout's — what the
    picker's help names — with ``"reading"`` added when any trial shows one, and
    empty when no id splits.
    """
    if combos.empty or trial_field not in combos.columns:
        return {}, ()
    composite = [c for c in composite_cols if c in combos.columns]
    text_field = next(
        (c for c in ("unique_text_id", "text_id") if c in combos.columns), None
    )
    rows = combos.drop_duplicates(subset=[trial_field])
    trial_ids = rows[trial_field].astype(str).to_numpy()
    pids = rows["participant_id"].to_numpy() if "participant_id" in rows else None
    texts = rows[text_field].to_numpy() if text_field else None
    comp_values = (
        rows[composite].apply(stable_id).to_numpy() if len(composite) > 1 else None
    )
    display: dict[str, str] = {}
    layouts: dict[tuple[str, ...], int] = {}
    any_reading = False
    for i, tid in enumerate(trial_ids):
        parts = trial_id_parts(
            tid,
            participant_id=None if pids is None else pids[i],
            text_id=None if texts is None else texts[i],
            components=(
                None
                if comp_values is None
                else list(zip(composite, comp_values[i], strict=True))
            ),
        )
        display[tid] = trial_id_display(parts)
        shown = shown_parts(parts)
        if len(shown) > 1:
            names = tuple(name for name, _ in shown if name != "reading")
            layouts[names] = layouts.get(names, 0) + 1
            any_reading = any_reading or any(name == "reading" for name, _ in shown)
    names = max(layouts, key=layouts.__getitem__) if layouts else ()
    if names and any_reading:
        names = (*names, "reading")
    return display, names


def trial_id_shown(
    trial_id: object,
    *frames: pd.DataFrame | None,
    participant_id: str | None = None,
    composite_cols: Iterable[str] = (),
) -> str:
    """One trial's id as the pickers show it, read off the first of ``frames``
    (that trial's own rows) that has any. ``participant_id`` overrides the
    frame's — a cross-dataset B carries a namespaced one (`qualify_for_compare`)."""
    frame = next((f for f in frames if f is not None and not f.empty), None)
    if frame is None:
        return trial_id_display(trial_id_parts(trial_id))
    row = frame.iloc[:1].copy()
    row["trial_id"] = str(trial_id)
    if participant_id is not None:
        row["participant_id"] = participant_id
    display, _ = trial_id_layout(row, composite_cols=composite_cols)
    return display.get(str(trial_id), str(trial_id))


def trial_id_help(part_names: tuple[str, ...]) -> str:
    """The sentence the pickers' help gives about what a trial id is made of."""
    if not part_names:
        return ""
    sentence = (
        "A trial id is written as its parts, "
        f"**{TRIAL_ID_PART_SEPARATOR.join(part_names)}**."
    )
    if "reading" in part_names:
        sentence += (
            " A repeated reading ends in its number (`r1`, `r2` …); a first"
            " reading has none."
        )
    return sentence


def compute_trial_stats(
    trial_words: pd.DataFrame, trial_fixations: pd.DataFrame
) -> dict[str, float]:
    """Compute summary statistics for a single trial."""
    total_time = None
    if "trial_dwell_time_ms" in trial_words.columns:
        dwell_values = (
            pd.to_numeric(trial_words["trial_dwell_time_ms"], errors="coerce")
            .dropna()
            .unique()
        )
        if len(dwell_values):
            total_time = float(dwell_values[0])
    if total_time is None:
        # No duration at all sums to unknown, not to 0 ms.
        total_time = (
            float(
                pd.to_numeric(trial_fixations["duration_ms"], errors="coerce").sum(
                    min_count=1
                )
            )
            if not trial_fixations.empty
            else 0.0
        )
    return dict(
        total_reading_time_ms=total_time,
        total_reading_time_s=total_time / 1000.0,
        word_count=len(trial_words),
        fixation_count=len(trial_fixations),
    )


def safe_summary(series: pd.Series) -> dict[str, Any]:
    """Compute summary statistics for a series, handling empty data."""
    if series.empty:
        nan_val = float("nan")
        return dict(mean=nan_val, std=nan_val, min=nan_val, max=nan_val, median=nan_val)
    return dict(
        mean=float(series.mean()),
        std=float(series.std(ddof=0)),
        min=float(series.min()),
        max=float(series.max()),
        median=float(series.median()),
    )


# Markers shown beside comparison-trial options.
SAME_TEXT_MARKER = (
    "📄"  # same stimulus text as the primary trial (★ is the favorite marker)
)
SAME_PARTICIPANT_MARKER = "👤"  # same participant as the primary trial


def allocate_label(label: str, qualified: str, used_labels: set[str]) -> str:
    """``label`` if unused, else ``qualified``, else ``qualified (n)`` for the
    first free ``n`` — always a label no earlier option holds (the qualified
    form itself can already be taken, by a trial id that reads like it, and
    the later option would then overwrite the earlier one's identity)."""
    candidate = label if label not in used_labels else qualified
    n = 2
    while candidate in used_labels:
        candidate = f"{qualified} ({n})"
        n += 1
    used_labels.add(candidate)
    return candidate


def compare_option_label(
    participant_id: str,
    trial_id: str,
    markers: str,
    used_labels: set[str],
    *,
    shared: bool = False,
) -> str:
    """Selectbox label for a comparison option: ``"<markers> <trial_id>"``.

    A trial id that several participants share (``shared``) always names the
    participant in brackets, so no one reader of it goes unnamed. Any label
    still taken gets the participant, then a counter, so it stays a unique
    selectbox option / dict key in ``tabs._render_compare_selector``."""
    trial_str = str(trial_id) if trial_id is not None else ""
    prefix = f"{markers} " if markers else ""
    qualified = f"{prefix}{trial_str} [{participant_id}]"
    return allocate_label(
        qualified if shared else f"{prefix}{trial_str}", qualified, used_labels
    )


def friendly_trial_label(
    participant_id: str,
    trial_id: str,
    text_id: str | None,
    existing_labels: set[str],
    prefix: str = "",
) -> str:
    """Create a short, de-duplicated label for comparison dropdowns/legends."""
    trial_str = str(trial_id) if trial_id is not None else ""
    text_str = str(text_id) if text_id is not None else ""
    text_str = text_str.strip()
    trial_contains_text = text_str and text_str.lower() in trial_str.lower()

    qualified = None
    if text_str:
        base = f"{text_str} · {participant_id}"
        if not trial_contains_text:
            base = f"{base} (trial {trial_str})" if trial_str else base
        else:
            # What the trial id says beyond its text and reader (a repeat
            # reading's "_r2", say) is written only when two readings would
            # otherwise share a label: the participant re-read the same text.
            extra = _trial_id_remainder(trial_str, text_str, participant_id)
            if extra:
                qualified = f"{text_str} ({extra}) · {participant_id}"
    else:
        base = f"{trial_str} · {participant_id}" if trial_str else participant_id

    if qualified is None:
        qualified = f"{base} [{trial_str or 'trial'}]"
    return allocate_label(f"{prefix}{base}", f"{prefix}{qualified}", existing_labels)


def _trial_id_remainder(trial_id: str, text_id: str, participant_id: str) -> str:
    """``trial_id`` with its text id and leading participant id taken out —
    ``"r1"`` from ``"l37_1129_2_2_1_Adv_r1"`` — or ``""`` when nothing is left."""
    at = trial_id.lower().find(text_id.lower())
    rest = trial_id[:at] + "_" + trial_id[at + len(text_id) :] if at >= 0 else trial_id
    participant = str(participant_id)
    if participant and rest.lower().startswith(participant.lower()):
        rest = rest[len(participant) :]
    return re.sub(r"[_\-\s]{2,}", "_", rest).strip("_- ")


# --- Cross-dataset comparison frames ------------------------------------------
# These live here, not in tabs.py, because three surfaces build a
# cross-dataset comparison — the app, `api.compare_scanpaths` and
# `cli.render --compare-*` — and the namespacing rule below is the one piece of
# it that must not be re-derived per surface. `tests/test_compare_cross_dataset.py`
# exists because getting it wrong renders a *plausible-looking wrong figure*
# rather than an error.

#: Separator between a dataset name and a participant id in a qualified id.
COMPARE_DATASET_SEP = " · "


def qualify_for_compare(frame: pd.DataFrame, dataset: str) -> pd.DataFrame:
    """A copy of ``frame`` whose ``participant_id`` is namespaced by ``dataset``.

    Two corpora can hold the same ``(participant_id, trial_id)``, and
    `plots.make_comparison_figure` slices its frame by exactly that pair — so an
    unqualified merge would silently render *the wrong scanpath*, or two.

    Only ever applied to the single-trial frames that feed the comparison
    builder. Nothing the annotations, the export slug, the deep link or Corpus
    Analysis reads goes through here: those key on the real ids, and must.
    """
    if frame.empty:
        return frame
    out = frame.copy()
    out.attrs["_comparison_added_dataset"] = "dataset" not in out
    if out.attrs["_comparison_added_dataset"]:
        out["dataset"] = dataset
    out["participant_id"] = (
        dataset + COMPARE_DATASET_SEP + out["participant_id"].astype(str)
    )
    assign_derived(out, "qualify_for_compare", frame, dataset)
    return out


def separate_self_compare(
    frame: pd.DataFrame, participant: str, letter: str = "B"
) -> pd.DataFrame:
    """A copy of B's single-trial ``frame`` renamed apart from A's, or of the
    reading drawn as ``letter`` (C, D) apart from every earlier copy.

    B may be A's own trial. `plots.make_comparison_figure` slices its merged
    frame by ``(participant_id, trial_id)``, so two copies of one trial would hand
    *each* side both copies (and a duplicated index the word-line clustering
    rejects). Giving B's copy `self_compare_participant`'s id keeps the halves
    apart — the same trick `qualify_for_compare` plays across corpora, and just
    as figure-only: labels, lookups, exports and links keep the real id.
    """
    if frame.empty:
        return frame
    return frame.assign(participant_id=self_compare_participant(participant, letter))


def self_compare_participant(participant: str, letter: str = "B") -> str:
    """The id `separate_self_compare` gives the ``letter`` copy of
    ``participant``."""
    return f"{participant}{COMPARE_DATASET_SEP}{letter}"


def qualified_participant(dataset: str, participant: str) -> str:
    """The id `qualify_for_compare` gives ``participant`` inside ``dataset``."""
    return f"{dataset}{COMPARE_DATASET_SEP}{participant}"


def align_compare_columns(
    a: pd.DataFrame, b: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame, frozenset[Any]]:
    """Reindex two frames onto their column **union**, and report shared numerics.

    A bare ``pd.concat`` of frames with disjoint columns warns and churns dtypes
    (int columns become float once the other frame's rows fill in as NaN), which
    matters here because two corpora rarely ship the same measure set. Aligning
    first keeps the concat quiet and the dtypes stable.

    The third element is the columns both frames carry *as the same kind* —
    numeric in both, or categorical in both: what a cross-dataset figure may
    legitimately colour by (categorical too, since Compare colours by a
    category as well). A column present in only one corpus would colour one panel
    and blank the other, and one numeric on one side only would be a scale on
    one panel and a palette on the other.
    """
    union = list(dict.fromkeys([*a.columns, *b.columns]))
    a_aligned = a.reindex(columns=union) if list(a.columns) != union else a
    b_aligned = b.reindex(columns=union) if list(b.columns) != union else b
    shared = frozenset(
        col
        for col in set(a.columns) & set(b.columns)
        if pd.api.types.is_numeric_dtype(a[col])
        == pd.api.types.is_numeric_dtype(b[col])
    )
    return a_aligned, b_aligned, shared


def align_compare_frames(
    *frames: pd.DataFrame,
) -> tuple[list[pd.DataFrame], frozenset[str]]:
    """`align_compare_columns` for any number of readings: every frame on the
    column union, and the columns all of them carry as the same kind."""
    union = list(dict.fromkeys(col for frame in frames for col in frame.columns))
    aligned = [
        frame if list(frame.columns) == union else frame.reindex(columns=union)
        for frame in frames
    ]
    common = set(union)
    for frame in frames:
        common &= set(frame.columns)
    shared = frozenset(
        str(col)
        for col in common
        if len({pd.api.types.is_numeric_dtype(frame[col]) for frame in frames}) == 1
    )
    return aligned, shared


#: The identity columns `reading_rows` reads off a frame (besides any
#: composite-trial components) — all `union_readings` has to carry.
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


def reading_sources(
    fixations: pd.DataFrame, words: pd.DataFrame, raw_gaze: pd.DataFrame | None
) -> tuple[pd.DataFrame, ...]:
    """Tables that name readings, in picker and bundle priority order."""
    return tuple(
        frame for frame in (fixations, words, raw_gaze) if names_readings(frame)
    )


def union_readings(
    primary: pd.DataFrame,
    others: tuple[pd.DataFrame, ...],
    composite_cols: tuple[str, ...],
) -> pd.DataFrame | None:
    """Return a compact union, or None to keep the original primary frame."""
    # The common answer — the other tables add nothing — is one lookup over
    # each table's distinct readings (`distinct_key_codes`, remembered for the
    # app's frames, so a table the filters or a group already keyed costs
    # nothing).
    # Only a table that does add trials is deduplicated on every identity
    # column (three full scans at 5M samples cost ~0.8 s).
    known = distinct_key_codes(primary)[1]
    adding = []
    for other in others:
        extra = distinct_key_codes(other)[1].difference(known, sort=False)
        if len(extra):
            adding.append((other, set(extra)))
            known = known.union(extra, sort=False)
    if not adding:
        return None
    wanted = list(dict.fromkeys([*_COMBO_ID_COLUMNS, *composite_cols]))
    rows = primary[[c for c in wanted if c in primary.columns]].drop_duplicates()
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


def _one_row_per_reading(rows: pd.DataFrame) -> pd.DataFrame:
    """Labels may vary within a reading. Only its normalized IDs define it."""
    from .metadata import recording_keys, unambiguous_readings

    keys = list(READING_KEY_COLUMNS)
    keep = first_reading_rows(rows)
    if keep.all():
        return rows
    # Resolve text disagreements only on the compact, distinct label rows.
    # Keep source order and the first occurrence of the trial's sort fields.
    result = rows[keep].copy()
    # The first recorded text may occur after a different reading's first
    # row. Align by identity, independently of the text candidates' order.
    texts = unambiguous_readings(recording_keys(rows)).set_index(keys)
    wanted = pd.MultiIndex.from_frame(result[keys].astype(str))
    result["text_id"] = texts["text_id"].reindex(wanted).to_numpy()
    if "unique_text_id" in result:
        result["unique_text_id"] = result["text_id"]
    return result


def reading_rows(
    fixations: pd.DataFrame, composite_cols: tuple[str, ...] = ()
) -> pd.DataFrame:
    """One row per reading for the picker and the export plan, in picker order."""
    trial_col = "trial_id" if "trial_id" in fixations.columns else "unique_trial_id"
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
    combos = combos.rename(columns={trial_col: "trial_id"})
    if "text_id" not in combos.columns:
        combos["text_id"] = (
            combos[text_col] if text_col is not None else combos["trial_id"]
        )
    if trial_col == "unique_trial_id" and "unique_trial_id" not in combos.columns:
        combos["unique_trial_id"] = combos["trial_id"]
    if text_col == "unique_text_id" and "unique_text_id" not in combos.columns:
        combos["unique_text_id"] = combos["text_id"]
    combos = _one_row_per_reading(combos)
    combos["_data_order"] = np.arange(len(combos), dtype=int)
    return combos.sort_values(_combo_sort_columns(combos))


def bundle_readings(
    fixations: pd.DataFrame, words: pd.DataFrame, raw_gaze: pd.DataFrame | None
) -> pd.DataFrame:
    """Build the picker’s pool without a session or a cache."""
    frames = reading_sources(fixations, words, raw_gaze)
    if not frames:
        return pd.DataFrame(
            columns=["participant_id", "trial_id", "text_id", "_data_order"]
        )
    primary, *others = frames
    combined = union_readings(primary, tuple(others), ()) if others else None
    return reading_rows(primary if combined is None else combined)


def single_valued_columns(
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


def fixation_range(fixations: pd.DataFrame | None) -> tuple[int, int] | None:
    """The first and last ``order_in_trial`` of a reading's fixations, the
    whole range a fixation window is compared with; ``None`` without any."""
    if (
        fixations is None
        or fixations.empty
        or "order_in_trial" not in fixations.columns
    ):
        return None
    order = pd.to_numeric(fixations["order_in_trial"], errors="coerce").dropna()
    if order.empty:
        return None
    return (int(order.min()), int(order.max()))
