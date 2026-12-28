"""Canonical identity and validation for trials made of ordered screens.

Single-screen data identifies one coordinate space with
``(participant_id, trial_id)``.  Multipart trials retain that logical parent
identity and add ``screen_id`` plus a 1-based ``screen_index`` on every row.
This module is deliberately pandas-only so ingestion, measures, UI, API, CLI,
and export can share the exact same boundary rules without importing Streamlit.
"""

from __future__ import annotations

import warnings
from collections.abc import Mapping, Sequence
from graphlib import CycleError, TopologicalSorter
from itertools import pairwise
from typing import Any, NamedTuple, cast

import numpy as np
import pandas as pd

PARENT_KEY = ("participant_id", "trial_id")
SCREEN_ID = "screen_id"
SCREEN_INDEX = "screen_index"
PART_KEY = (*PARENT_KEY, SCREEN_ID)
SCREEN_TIMESTAMP = "screen_timestamp_ms"
SCREEN_FIXATION_ID = "screen_fixation_id"
CANVAS_WIDTH = "canvas_width"
CANVAS_HEIGHT = "canvas_height"
#: True on the rows of a screen that shows other screens of the same trial
#: together, so its fixations, words and samples are theirs again.
COMBINED_SCREEN = "combined_screen"


class DatasetCanvas(NamedTuple):
    """A dataset-wide size used when the chosen screen has no dimensions."""

    width: int
    height: int

    def for_screen(
        self, screen: str | None, *tables: pd.DataFrame | None
    ) -> tuple[int, int]:
        if screen is not None:
            for table in tables:
                if table is not None and (size := screen_canvas_size(table)):
                    return size
        return self.width, self.height


def has_screen_identity(frame: pd.DataFrame | None) -> bool:
    """Whether ``frame`` carries canonical screen identity."""
    return bool(frame is not None and SCREEN_ID in frame.columns)


def grouping_columns(frame: pd.DataFrame, *, include_word: bool = False) -> list[str]:
    """Identity columns for a scientific operation on ``frame``.

    Single-screen frames keep the parent key. Multipart frames add
    ``screen_id`` so assignment, saccades, runs, passes, and measures can never
    connect two coordinate spaces accidentally.
    """
    keys = [column for column in PARENT_KEY if column in frame.columns]
    if has_screen_identity(frame):
        keys.append(SCREEN_ID)
    if include_word and "word_id" in frame.columns:
        keys.append("word_id")
    return keys


def combined_rows(frame: pd.DataFrame) -> pd.Series:
    """Which rows of ``frame`` are on a combined screen (`COMBINED_SCREEN`)."""
    if COMBINED_SCREEN not in frame.columns:
        return pd.Series(False, index=frame.index)
    return frame[COMBINED_SCREEN].fillna(False).astype(bool)


def counted_once(frame: pd.DataFrame) -> pd.DataFrame:
    """``frame`` without its combined screens, for whatever adds a trial's
    screens up: their fixations and words are on the separate screens too.
    ``frame`` itself when it has none, or nothing else: a selection of combined
    screens alone counts nothing twice."""
    if COMBINED_SCREEN not in frame.columns:
        return frame
    combined = combined_rows(frame)
    return frame.loc[~combined] if combined.any() and not combined.all() else frame


def screens_in_order(screens: pd.Series, places: pd.Series) -> list[str]:
    """The distinct ``screens`` in reading order, from each row's ``places``
    (its ``screen_index``): by the earliest place a reader had a screen at, then
    by the latest, then by id. Readers who saw fewer screens reach the later ones
    sooner, so the latest place decides between screens that share an earliest."""
    numbers = pd.to_numeric(places, errors="coerce")
    spans = numbers.groupby(screens).agg(["min", "max"])
    return list(spans.sort_index().sort_values(["min", "max"], kind="stable").index)


def _parent_columns(frame: pd.DataFrame) -> list[str]:
    missing = [column for column in PARENT_KEY if column not in frame.columns]
    if missing:
        raise ValueError(
            "Multipart identity needs canonical parent columns: " + ", ".join(missing)
        )
    return list(PARENT_KEY)


def _set_screen_ids(out: pd.DataFrame, *, has_id: bool) -> None:
    """Write canonical string ``screen_id`` values into ``out`` in place."""
    if not has_id:
        numeric_index = pd.to_numeric(out[SCREEN_INDEX], errors="coerce")
        if numeric_index.isna().any():
            raise ValueError(
                "`screen_index` (screen order) has blank or non-numeric cells."
            )
        out[SCREEN_ID] = numeric_index.astype(int).astype(str)
        return
    # `stable_id`, not a plain `.astype(str)`: a whole-number screen_id
    # reads as float64 the moment any OTHER row anywhere in that column is
    # missing, so one report's `"1"` becomes another's `"1.0"` and
    # `validate_matching_parts` below finds no screen in common even though
    # both sides recorded the same one.
    # Imported locally — `data.py` imports from this module, so a
    # module-level import would cycle.
    from .data import stable_id

    ids = stable_id(out[SCREEN_ID])
    out[SCREEN_ID] = ids.where(out[SCREEN_ID].notna() & ids.ne(""))


def _set_screen_index(
    out: pd.DataFrame, parents: list[str], *, has_index: bool
) -> None:
    """Write a validated 1-based ``screen_index`` into ``out`` in place.

    Without a recorded index, screens are numbered by first appearance within
    each parent."""
    if not has_index:
        distinct = (
            out[parents + [SCREEN_ID]].dropna(subset=[SCREEN_ID]).drop_duplicates()
        )
        distinct[SCREEN_INDEX] = distinct.groupby(parents, sort=False).cumcount() + 1
        keys = parents + [SCREEN_ID]
        out[SCREEN_INDEX] = (
            out[keys]
            .merge(distinct, on=keys, how="left", sort=False)[SCREEN_INDEX]
            .to_numpy()
        )
        return
    numeric_index = pd.to_numeric(out[SCREEN_INDEX], errors="coerce")
    assigned = out[SCREEN_ID].notna()
    if numeric_index[assigned].isna().any() or (numeric_index[assigned] <= 0).any():
        raise ValueError("`screen_index` (screen order) must count from 1.")
    if (numeric_index[assigned] % 1 != 0).any():
        raise ValueError("`screen_index` (screen order) must be whole numbers.")
    out[SCREEN_INDEX] = (
        numeric_index.astype(int)
        if assigned.all()
        else numeric_index.where(assigned).astype("Int64")
    )


def _check_screen_index_one_to_one(out: pd.DataFrame, parents: list[str]) -> None:
    """Raise unless ``screen_id`` and ``screen_index`` pair one-to-one per parent."""
    pairs = (
        out[parents + [SCREEN_ID, SCREEN_INDEX]]
        .dropna(subset=[SCREEN_ID])
        .drop_duplicates()
    )
    if pairs.duplicated(parents + [SCREEN_ID], keep=False).any():
        raise ValueError("Within a trial, one Screen ID has two `screen_index` values.")
    if pairs.duplicated(parents + [SCREEN_INDEX], keep=False).any():
        raise ValueError("Within a trial, two Screen IDs share one `screen_index`.")


def _normalize_canvas_columns(out: pd.DataFrame) -> None:
    """Coerce canvas sizes to numbers in place.

    Raises unless each size is positive and constant within a screen."""
    for column in (CANVAS_WIDTH, CANVAS_HEIGHT):
        if column not in out.columns:
            continue
        values = pd.to_numeric(out[column], errors="coerce")
        if values.notna().any() and (values.dropna() <= 0).any():
            raise ValueError(f"{_FIELD_LABELS[column]} must be positive.")
        out[column] = values
        counts = out.groupby(list(PART_KEY), dropna=False)[column].nunique(dropna=True)
        if (counts > 1).any():
            raise ValueError(f"{_FIELD_LABELS[column]} changes within one screen.")


def normalize_screen_identity(frame: pd.DataFrame) -> pd.DataFrame:
    """Normalize/validate screen columns, preserving single-screen frame shape.

    ``screen_id`` alone is enough: order is derived from first appearance
    within each logical trial. ``screen_index`` alone is also accepted and its
    string value becomes the id. When both are supplied, the mapping must be
    one-to-one inside a parent. Canvas dimensions, when supplied, must be
    positive and constant within a screen.
    """
    has_id = SCREEN_ID in frame.columns
    has_index = SCREEN_INDEX in frame.columns
    if not has_id and not has_index:
        return frame

    parents = _parent_columns(frame)
    out = frame.copy()
    _set_screen_ids(out, has_id=has_id)
    _set_screen_index(out, parents, has_index=has_index)
    _check_screen_index_one_to_one(out, parents)
    _normalize_canvas_columns(out)
    return out


#: What a user calls each screen column in a message (the add screen's names).
_FIELD_LABELS = {
    SCREEN_INDEX: "Screen number",
    CANVAS_WIDTH: "Screen canvas width",
    CANVAS_HEIGHT: "Screen canvas height",
}


def _screens(parts: list[Any]) -> str:
    """Up to three ``(participant, trial, screen)`` keys, as ``p01/3/page_2``."""
    return ", ".join("/".join(str(v) for v in part) for part in parts[:3])


def _merge_screen_order(
    hints: pd.DataFrame, recorded: dict[str, int]
) -> dict[str, int]:
    """Fit partial screen sequences together while preserving recorded ordinals."""
    graph = {s: set() for s in hints[SCREEN_ID].unique()}
    sequences = [sorted(recorded, key=recorded.__getitem__)]
    for _, rows in hints.groupby("_source", sort=False):
        sequences.append(
            rows.sort_values("_order_hint")[SCREEN_ID].drop_duplicates().tolist()
        )
    # A file can list the same pages in another order. Give recorded ordinals
    # first choice, then the most complete table's order. Compatible partial
    # sequences contribute their before/after relationships.
    order = list(graph)
    for sequence in sequences:
        proposed = {s: set(before) for s, before in graph.items()}
        for before, after in pairwise(sequence):
            proposed[after].add(before)
        try:
            order = list(TopologicalSorter(proposed).static_order())
        except CycleError:
            continue
        graph = proposed
    # Reserve early slots for predecessors of a recorded page. Otherwise an
    # unrelated page can take the only available slot before that page.
    deadlines = {screen: recorded.get(screen, np.inf) for screen in order}
    for screen in reversed(order):
        for before in graph[screen]:
            deadlines[before] = min(deadlines[before], deadlines[screen] - 1)
    order.sort(key=deadlines.__getitem__)
    numbers = recorded.copy()
    occupied = set(recorded.values())
    next_number = 1
    for screen in order:
        if screen in recorded:
            next_number = max(next_number, recorded[screen] + 1)
        else:
            while next_number in occupied:
                next_number += 1
            numbers[screen] = next_number
            next_number += 1
    return numbers


#: Per-screen fields that every table recording them must agree on.
_CATALOG_METADATA = (SCREEN_INDEX, CANVAS_WIDTH, CANVAS_HEIGHT, "text_id")


def _catalog_candidate(frame: pd.DataFrame | None, source: int) -> pd.DataFrame | None:
    """One table's distinct screens with order and text hints, or ``None``.

    Derived ordinals and unmapped text IDs are blanked so they only fill a
    gap no table recorded; ``_order_hint``/``_text_hint`` keep their values."""
    from .data import SCREEN_ORDER_DERIVED, TEXT_ID_MAPPED

    if frame is None or frame.empty or not has_screen_identity(frame):
        return None
    # Millions of samples can refer to a handful of screens. Validate
    # just their distinct metadata, preserving first appearance.
    columns = [
        *PART_KEY,
        *(
            c
            for c in (*_CATALOG_METADATA, SCREEN_ORDER_DERIVED, TEXT_ID_MAPPED)
            if c in frame
        ),
    ]
    candidate = normalize_screen_identity(frame[columns].drop_duplicates()).dropna(
        subset=[SCREEN_ID]
    )
    if candidate.empty:
        return None
    derived = candidate.get(SCREEN_ORDER_DERIVED, SCREEN_INDEX not in frame)
    candidate["_order_hint"] = candidate[SCREEN_INDEX]
    candidate["_source"] = source
    if isinstance(derived, pd.Series):
        candidate.loc[derived.fillna(False), SCREEN_INDEX] = pd.NA
    elif derived:
        candidate[SCREEN_INDEX] = pd.NA
    candidate["_coverage"] = candidate.groupby(list(PARENT_KEY))[SCREEN_ID].transform(
        "nunique"
    )
    if "text_id" in candidate:
        mapped = candidate.get(
            TEXT_ID_MAPPED, candidate["text_id"].ne(candidate["trial_id"])
        )
        candidate["_text_hint"] = candidate["text_id"]
        candidate["text_id"] = candidate["text_id"].where(mapped)
    else:
        candidate["_text_hint"] = pd.NA
    for column in _CATALOG_METADATA:
        if column not in candidate.columns:
            candidate[column] = pd.NA
    return candidate[
        [
            *PART_KEY,
            *_CATALOG_METADATA,
            "_order_hint",
            "_text_hint",
            "_coverage",
            "_source",
        ]
    ]


def _check_catalog_agrees(combined: pd.DataFrame) -> None:
    """Raise when tables record different values for one screen's metadata."""
    for column in _CATALOG_METADATA:
        conflicts = combined.groupby(list(PART_KEY), dropna=False)[column].nunique(
            dropna=True
        )
        if (conflicts > 1).any():
            # tabs.py matches this text exactly (the screen_index case), so
            # keep its wording.
            raise ValueError(f"Multipart metadata {column!r} conflicts across tables.")


def _renumber_ambiguous_parents(
    catalog: pd.DataFrame,
    combined: pd.DataFrame,
    ambiguous: pd.Series,
    inferred: pd.Series,
) -> None:
    """Renumber, in place, each parent whose screen order the tables leave open."""
    readings = combined.groupby(list(PARENT_KEY), sort=False)
    parents = catalog.groupby(list(PARENT_KEY), sort=False)
    for key in (
        catalog.loc[ambiguous, list(PARENT_KEY)]
        .drop_duplicates()
        .itertuples(index=False, name=None)
    ):
        parent = parents.get_group(key)
        known = parent.loc[~inferred.loc[parent.index]].set_index(SCREEN_ID)[
            SCREEN_INDEX
        ]
        numbers = _merge_screen_order(
            readings.get_group(key), cast("dict[str, int]", known.to_dict())
        )
        catalog.loc[parent.index, SCREEN_INDEX] = parent[SCREEN_ID].map(numbers)


def part_catalog(*frames: pd.DataFrame | None) -> pd.DataFrame:
    """One ordered row per screen across ``frames``.

    Recorded metadata must agree across tables. A derived screen order or
    fallback text ID fills a gap when no table recorded that field.
    """
    rows = [
        candidate
        for source, frame in enumerate(frames)
        if (candidate := _catalog_candidate(frame, source)) is not None
    ]
    if not rows:
        return pd.DataFrame(columns=[*PART_KEY, *_CATALOG_METADATA])

    combined = pd.concat(rows, ignore_index=True)
    _check_catalog_agrees(combined)
    # The most complete table gives the best first-appearance order when a
    # reading supplies no explicit ordinal for a screen.
    combined = combined.sort_values("_coverage", ascending=False, kind="stable")
    grouped = combined.groupby(list(PART_KEY), as_index=False, dropna=False, sort=False)
    catalog = grouped.first()
    catalog["text_id"] = catalog["text_id"].fillna(catalog["_text_hint"])
    inferred = catalog[SCREEN_INDEX].isna()
    catalog[SCREEN_INDEX] = (
        catalog[SCREEN_INDEX].fillna(catalog["_order_hint"]).astype(int)
    )
    ordinal = [*PARENT_KEY, SCREEN_INDEX]
    if catalog.loc[~inferred].duplicated(ordinal).any():
        raise ValueError(
            "Within a trial, two Screen IDs share one recorded `screen_index`."
        )
    hint_counts = cast("pd.DataFrame", grouped["_order_hint"].nunique())
    different_hints = hint_counts["_order_hint"].gt(1)
    ambiguous = catalog.duplicated(ordinal, keep=False) | different_hints
    if ambiguous.any():
        _renumber_ambiguous_parents(catalog, combined, ambiguous, inferred)
    return catalog[[*PART_KEY, *_CATALOG_METADATA]].sort_values(
        [*PARENT_KEY, SCREEN_INDEX, SCREEN_ID], kind="stable", ignore_index=True
    )


class ScreenGapWarning(UserWarning):
    """Some screens are in one table only, and load as they are.

    A ``UserWarning``, so the API and the CLI see it; its own class so the
    add-dataset wizard and ✏️ Edit dataset can show it on the page."""


class ScreensWithoutFixationsWarning(ScreenGapWarning):
    """Some screens have word boxes but no fixations.

    A screen the eye tracker did not record, or one the reader never looked
    at, is a gap in the data, not a mapping mistake: the screen loads with its
    word boxes and an empty fixation layer, as a trial only the Words table has
    does."""


class ScreensWithoutWordsWarning(ScreenGapWarning):
    """Some screens have fixations but no word boxes.

    Word boxes are often made for the passage and not for the question or
    rating screens around it. Such a screen loads with its fixations and no
    words, as a trial only the Fixations table has does."""


#: A screen's ``(participant, trial, screen)`` key.
Part = tuple[Any, ...]


def _parts(frame: pd.DataFrame) -> set[Part]:
    return set(map(tuple, frame[list(PART_KEY)].drop_duplicates().to_numpy()))


def _matching_parts(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> tuple[list[Part], list[Part]] | None:
    """``(screens with no words, screens with no fixations)``, or ``None`` when
    the pair carries no screen identity to compare."""
    if words.empty or fixations.empty:
        return None
    if not has_screen_identity(words) and not has_screen_identity(fixations):
        return None
    if has_screen_identity(words) != has_screen_identity(fixations):
        raise ValueError(
            "Screen ID is set in only one table; set it in both or neither."
        )
    word_parts = _parts(words)
    fixation_parts = _parts(fixations)
    return sorted(fixation_parts - word_parts), sorted(word_parts - fixation_parts)


def screens_without_fixations(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> list[Part]:
    """The ``(participant, trial, screen)`` keys only the Words table has."""
    found = _matching_parts(words, fixations)
    return found[1] if found else []


def _gap_notice(parts: list[Part], *, has: str, lacks: str) -> str:
    """What the load says about ``parts``, screens that have ``has`` in one
    table and no ``lacks`` in the other."""
    count = len(parts)
    more = f" and {count - 3:,} more" if count > 3 else ""
    noun, loads = (
        ("screen has", "It loads with its")
        if count == 1
        else ("screens have", "They load with their")
    )
    return (
        f"{count:,} {noun} {has} but no {lacks} ({_screens(parts)}{more}). "
        f"{loads} {has} and no {lacks}."
    )


def screens_without_fixations_notice(parts: list[Part]) -> str:
    """What the load says about screens with word boxes but no fixations."""
    recorded = "that screen was" if len(parts) == 1 else "those screens were"
    return (
        f"{_gap_notice(parts, has='word boxes', lacks='fixations')} If {recorded} "
        "recorded, check that **Screen ID** names the same screens in both tables."
    )


def screens_without_words_notice(parts: list[Part]) -> str:
    """What the load says about screens with fixations but no word boxes."""
    return (
        f"{_gap_notice(parts, has='fixations', lacks='word boxes')} If the Words "
        "table has their boxes, check that **Screen ID** names the same screens "
        "in both tables."
    )


def screen_gap_warnings(
    words: pd.DataFrame, fixations: pd.DataFrame, *, words_noted: bool = False
) -> list[ScreenGapWarning]:
    """What to say about the screens only one table has.

    ``words_noted`` leaves out the screens without word boxes: a Words table
    shared across readers already counts them where it says how it attached
    (``data.StimulusJoin.describe``)."""
    found = _matching_parts(words, fixations)
    return _gap_warnings(*found, words_noted=words_noted) if found else []


def _gap_warnings(
    without_words: list[Part], without_fixations: list[Part], *, words_noted: bool
) -> list[ScreenGapWarning]:
    said: list[ScreenGapWarning] = []
    if without_words and not words_noted:
        said.append(
            ScreensWithoutWordsWarning(screens_without_words_notice(without_words))
        )
    if without_fixations:
        said.append(
            ScreensWithoutFixationsWarning(
                screens_without_fixations_notice(without_fixations)
            )
        )
    return said


def validate_matching_parts(
    words: pd.DataFrame, fixations: pd.DataFrame, *, words_noted: bool = False
) -> None:
    """Reject two tables that share no screen, and warn about the screens only
    one of them has.

    No shared screen means the two tables' Screen IDs do not line up. Otherwise
    a screen in one table only is a gap in the data, and loads with a
    :class:`ScreenGapWarning` (``words_noted``: :func:`screen_gap_warnings`)."""
    found = _matching_parts(words, fixations)
    if found is None:
        return
    without_words, without_fixations = found
    if without_words and not _parts(words) & _parts(fixations):
        details = [f"no words for {_screens(without_words)}"]
        if without_fixations:
            details.append(f"no fixations for {_screens(without_fixations)}")
        raise ValueError(
            "The Words and Fixations tables have no screen in common: "
            + "; ".join(details)
            + ". Check that Participant ID, Trial ID and Screen ID name the same "
            "screens in both tables."
        )
    for said in _gap_warnings(
        without_words, without_fixations, words_noted=words_noted
    ):
        warnings.warn(said, stacklevel=3)


def extract_part(
    frame: pd.DataFrame,
    participant_id: object,
    trial_id: object,
    screen_id: object | None = None,
) -> pd.DataFrame:
    """Extract one parent trial or one screen without concatenating screens."""
    if frame is None or frame.empty:
        return frame
    mask = (frame["participant_id"].astype(str) == str(participant_id)) & (
        frame["trial_id"].astype(str) == str(trial_id)
    )
    if screen_id is not None:
        if SCREEN_ID not in frame.columns:
            raise ValueError("screen= was supplied for a single-screen dataset.")
        mask &= frame[SCREEN_ID].astype(str) == str(screen_id)
    return frame.loc[mask]


def screen_rows(trial: pd.DataFrame, screen: str | None) -> pd.DataFrame:
    """One screen of an already selected reading. Unassigned rows have no screen."""
    if screen is None or trial.empty:
        return trial
    if SCREEN_ID not in trial:
        return trial.iloc[:0]
    return trial.loc[trial[SCREEN_ID].astype(str).eq(str(screen))]


def _manifest_trials(
    manifest: Mapping[str, Any] | Sequence[Mapping[str, Any]],
) -> list[Any]:
    if isinstance(manifest, Mapping):
        trials = manifest.get("trials", manifest.get("multipart_trials", []))
    else:
        trials = manifest
    if not isinstance(trials, Sequence) or isinstance(trials, (str, bytes)):
        raise ValueError("trial_screens_manifest must contain a 'trials' list.")
    return list(trials)


def _manifest_parent(
    out: pd.DataFrame, trial: object
) -> tuple[pd.Series, Sequence[Any]]:
    """The rows of one manifest trial's parent and the trial's declared parts."""
    if not isinstance(trial, Mapping):
        raise ValueError("Each manifest trial must be an object.")
    pid, tid = trial.get("participant_id"), trial.get("trial_id")
    parts = trial.get("parts", trial.get("screens", []))
    if pid is None or tid is None or not isinstance(parts, Sequence):
        raise ValueError(
            "Each manifest trial needs participant_id, trial_id, and parts."
        )
    parent_mask = (out["participant_id"].astype(str) == str(pid)) & (
        out["trial_id"].astype(str) == str(tid)
    )
    if not parent_mask.any():
        raise ValueError(f"Manifest parent {(str(pid), str(tid))!r} matches no rows.")
    return parent_mask, parts


def _manifest_part_mask(
    part: object, parent_mask: pd.Series, source: pd.DataFrame, kind: str
) -> pd.Series:
    """The parent rows one manifest part's ``kind`` selector picks out."""
    if not isinstance(part, Mapping) or part.get(SCREEN_ID) in (None, ""):
        raise ValueError("Each manifest part needs a non-empty screen_id.")
    selector = part.get(kind)
    if not isinstance(selector, Mapping) or not selector:
        raise ValueError(
            f"Manifest screen {part[SCREEN_ID]!r} needs a {kind} selector."
        )
    mask = parent_mask.copy()
    for column, wanted in selector.items():
        if column not in source.columns:
            raise ValueError(
                f"Manifest {kind} selector names unknown column {column!r}."
            )
        mask &= source[column].eq(wanted)
    if not mask.any():
        raise ValueError(
            f"Manifest screen {part[SCREEN_ID]!r} {kind} selector matches no rows."
        )
    return mask


def _assign_manifest_part(
    out: pd.DataFrame, mask: pd.Series, part: Mapping[str, Any], position: int
) -> None:
    """Write one manifest part's screen identity and canvas size onto ``mask``."""
    out.loc[mask, SCREEN_ID] = str(part[SCREEN_ID])
    out.loc[mask, SCREEN_INDEX] = int(part.get(SCREEN_INDEX, position))
    for column in (CANVAS_WIDTH, CANVAS_HEIGHT):
        if part.get(column) is not None:
            out.loc[mask, column] = part[column]


def apply_trial_screens_manifest(
    normalized: pd.DataFrame,
    source: pd.DataFrame,
    manifest: Mapping[str, Any] | Sequence[Mapping[str, Any]],
    *,
    kind: str,
) -> pd.DataFrame:
    """Attach a nested trial-screens manifest to a normalized report.

    Each part declares ``screen_id``, optional ``screen_index``/canvas size, and
    a source-row selector under ``words`` or ``fixations``. Example::

        {"trials": [{"participant_id": "p1", "trial_id": "t1", "parts": [
          {"screen_id": "intro", "screen_index": 1,
           "words": {"page": "intro"}, "fixations": {"page": "intro"}}
        ]}]}

    Selectors are exact column/value mappings. Overlapping selectors, unmatched
    rows inside a declared parent, duplicate order keys, and unknown columns are
    errors; the function never chooses a first row silently.
    """
    if normalized.empty:
        return normalized
    if kind not in {"words", "fixations"}:
        raise ValueError("kind must be 'words' or 'fixations'.")
    out = normalized.copy()
    assigned = pd.Series(False, index=out.index)
    declared_parent = pd.Series(False, index=out.index)
    for trial in _manifest_trials(manifest):
        parent_mask, parts = _manifest_parent(out, trial)
        declared_parent |= parent_mask
        for position, part in enumerate(parts, start=1):
            mask = _manifest_part_mask(part, parent_mask, source, kind)
            if (assigned & mask).any():
                raise ValueError(
                    f"Manifest screen {part[SCREEN_ID]!r} overlaps another part."
                )
            assigned |= mask
            _assign_manifest_part(out, mask, part, position)
    if (declared_parent & ~assigned).any():
        count = int((declared_parent & ~assigned).sum())
        raise ValueError(
            f"Trial-parts manifest leaves {count} declared-parent row(s) unmatched."
        )
    return normalize_screen_identity(out)


def screen_canvas_size(frame: pd.DataFrame | None) -> tuple[int, int] | None:
    """Per-screen canvas metadata when both dimensions are present.

    ``None`` — the caller's own screen size — unless each dimension holds one
    finite, positive value."""
    if frame is None or frame.empty:
        return None
    values = []
    for column in (CANVAS_WIDTH, CANVAS_HEIGHT):
        if column not in frame.columns:
            return None
        numeric = pd.to_numeric(frame[column], errors="coerce").dropna().unique()
        if len(numeric) != 1 or not np.isfinite(numeric[0]) or numeric[0] <= 0:
            return None
        values.append(int(numeric[0]))
    return values[0], values[1]
