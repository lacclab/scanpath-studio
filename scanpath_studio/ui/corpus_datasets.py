"""Corpus Analysis' other datasets: the Groups' *Compare with datasets* picker.

The datasets picked here join the open dataset's pool for the Groups
destination only, stacked by `aggregation.combine_datasets`: each row names
its dataset in ``dataset``, a field the groups split or filter by like any
other. Adding a dataset splits the groups by it, the open dataset against the
one added, so a comparison of two datasets is one pick away. Each added
dataset has filters of its own (readers, texts, its trial fields), which
narrow its readings before they join the pool; the open dataset's are the
page's trial filters.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

import pandas as pd
import streamlit as st

from ..analysis.aggregation import DATASET_COLUMN, combine_datasets, narrow_dataset
from ..dataio.data import (
    choose_eye,
    distinct_key_codes,
    forget_frame_cache,
    frame_cache,
    frame_fingerprint,
    text_column,
)
from ..shared import progress
from ..shared.constants import plural
from ..shared.icons import ICONS, md_literal
from . import loading
from .data_source import (
    corpus_dataset_frames,
    current_dataset_token,
    secondary_dataset_options,
    stored_filter_fields,
)
from .dataset_registry import dataset_display_name
from .rail_form import drop_stale_multi
from .trial_filters_ui import DEFAULT_FILTER_FIELDS, numeric_column_bounds
from .widget_model import edit_model

if TYPE_CHECKING:
    from streamlit.delta_generator import DeltaGenerator

#: The datasets picked to compare with the open one (dataset tokens).
COMPARED_DATASETS_KEY = "corpus_compared_datasets"
#: The picks the last run drew, so the change callback can tell which was added.
_DRAWN_KEY = "_corpus_compared_drawn"
#: The `frame_cache` slots holding the stacked pool and the other datasets'
#: tables, let go once no dataset is compared.
POOL_SLOT = "corpus_compared_pool"
SOURCE_SLOT = "corpus_compared_source"
#: The `frame_cache` slots holding each added dataset's filter choices: this
#: name and the dataset's digest (`_options_slot`).
_OPTIONS_SLOT = "corpus_compared_filter_options"
#: The *Define groups by* choice a split by dataset is made under.
_SPLIT = "Split a field"
#: Every added dataset's filter widgets are keyed under this prefix and a
#: digest of the dataset's token, so two datasets never share a filter.
_FILTER_PREFIX = "corpus_cds_"
#: A field with more values than this is not offered as a value picker.
_MAX_VALUES = 400


@dataclass(frozen=True)
class _Field:
    """One filter of an added dataset: a value picker (``values``), or a
    range for a numeric field (``bounds``)."""

    column: str
    values: tuple[Any, ...] = ()
    #: Whole numbers for a whole-numbered field, so its slider steps in 1s.
    bounds: tuple[float, float] | None = None


@dataclass(frozen=True, eq=False)
class ComparedPool:
    """The open dataset's pool with the picked datasets beside it.

    ``datasets`` names each dataset in the pool, the open one first, as a
    recipe records it: its name (the ``dataset`` value its rows carry), its
    token (``source``), and for one of the user's own datasets the stored
    entry a recipe reads its import mapping from (``entry``).
    """

    words: pd.DataFrame
    fixations: pd.DataFrame
    datasets: tuple[Mapping[str, Any], ...]


def _choices(current: str | None) -> dict[str, str]:
    """``token → name`` of every dataset this session can read beside the
    open one without a download."""
    return {
        token: dataset_display_name(token)
        for token, ready, _why in secondary_dataset_options(exclude=current)
        if ready
    }


def _group_by_dataset() -> None:
    """Split the groups by dataset once one is added: the open dataset as
    group A, the one added as group B (or the one group, when Groups
    compares none). Removing the last one clears a split by dataset, whose
    field is gone with it."""
    state = st.session_state
    picked = list(state.get(COMPARED_DATASETS_KEY) or [])
    added = [token for token in picked if token not in (state.get(_DRAWN_KEY) or [])]
    current = current_dataset_token(state)
    if added and current:
        other = dataset_display_name(added[-1])
        for prefix in ("cmp", "pgrp"):
            state[f"{prefix}_mode"] = _SPLIT
            state[f"{prefix}_field"] = DATASET_COLUMN
        state["cmp_a"] = [dataset_display_name(current)]
        state["cmp_b"] = [other]
        state["pgrp_g"] = [other]
        return
    if not picked:
        for prefix, values in (("cmp", ("cmp_a", "cmp_b")), ("pgrp", ("pgrp_g",))):
            if state.get(f"{prefix}_field") == DATASET_COLUMN:
                state.pop(f"{prefix}_field", None)
                for key in values:
                    state.pop(key, None)


@dataclass(frozen=True)
class _Options:
    """What an added dataset's filters offer, and how many readings it has."""

    readers: tuple[str, ...]
    text_column: str | None
    texts: tuple[Any, ...]
    fields: tuple[_Field, ...]
    readings: int


def _filter_key(token: str, field: str) -> str:
    digest = hashlib.sha1(token.encode(), usedforsecurity=False).hexdigest()[:10]
    return f"{_FILTER_PREFIX}{digest}_{field}"


def _let_go(drawn: Collection[str], picked: Collection[str]) -> None:
    """Drop the filters and filter choices of every dataset no longer added:
    one added again starts unfiltered. ``drawn`` are the datasets the last
    run had added."""
    for token in set(drawn) - set(picked):
        forget_frame_cache(_options_slot(token))
    kept = tuple(_filter_key(token, "") for token in picked)
    state = st.session_state
    for key in [
        k
        for k in list(state)
        if isinstance(k, str)
        and k.startswith(_FILTER_PREFIX)
        and not k.startswith(kept)
    ]:
        del state[key]


def _filter_fields(
    words: pd.DataFrame, fixations: pd.DataFrame, entry: Mapping[str, Any] | None
) -> tuple[_Field, ...]:
    """The fields an added dataset can be filtered by, besides its readers
    and texts: the trial fields its import chose, else the built-in ones it
    carries. A numeric field is a range over its finite values
    (`trial_filters_ui.numeric_column_bounds`); another one a value picker,
    when it has between two and `_MAX_VALUES` values."""
    declared = stored_filter_fields(entry) if entry is not None else None
    fields = []
    for column in DEFAULT_FILTER_FIELDS if declared is None else declared:
        frame = fixations if column in fixations else words
        if column not in frame or column == DATASET_COLUMN:
            continue
        values = frame[column]
        if pd.api.types.is_numeric_dtype(values) and not pd.api.types.is_bool_dtype(
            values
        ):
            bounds = numeric_column_bounds(
                frame, column, cache_key=(frame_fingerprint(frame), column)
            )
            if bounds is not None:
                fields.append(_Field(column, bounds=(bounds[0], bounds[1])))
            continue
        if picker := _values(values):
            fields.append(_Field(column, values=picker))
    return tuple(fields)


def _values(column: pd.Series) -> tuple[Any, ...]:
    """A field's values for a picker, as Python values (a recipe writes them
    as they are); none for a field with one value or over `_MAX_VALUES`."""
    unique = pd.Series(column.dropna().unique())
    if not 2 <= len(unique) <= _MAX_VALUES:
        return ()
    return tuple(sorted(unique.tolist(), key=str))


def _readers(*frames: pd.DataFrame) -> tuple[str, ...]:
    ids: set[str] = set()
    for frame in frames:
        if "participant_id" in frame:
            ids.update(map(str, frame["participant_id"].dropna().unique()))
    return tuple(sorted(ids))


def _options_slot(token: str) -> str:
    return _OPTIONS_SLOT + _filter_key(token, "").removeprefix(_FILTER_PREFIX)


def _filter_options(
    token: str,
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    entry: Mapping[str, Any] | None,
) -> _Options:
    """An added dataset's readers, its text column and texts, its other
    fields (`_filter_fields`) and its readings, read once per table."""

    def build() -> _Options:
        progress.report()  # a miss is work: the card may show
        column = text_column(fixations) or text_column(words)
        frame = fixations if column is not None and column in fixations else words
        return _Options(
            readers=_readers(words, fixations),
            text_column=column,
            texts=_values(frame[column]) if column is not None else (),
            fields=_filter_fields(words, fixations, entry),
            readings=_readings(words, fixations),
        )

    declared = stored_filter_fields(entry) if entry is not None else None
    key = (frame_fingerprint(words), frame_fingerprint(fixations), declared)
    # One slot per dataset, so no number of added datasets evicts another's.
    return frame_cache(_options_slot(token), key, build)


def _render_filters(
    host: DeltaGenerator,
    token: str,
    name: str,
    tables: tuple[pd.DataFrame, pd.DataFrame],
    entry: Mapping[str, Any] | None,
) -> tuple[dict[str, Any], int]:
    """Draw one added dataset's filters in ``host`` and return them as a
    recipe's ``selection`` (`aggregation.narrow_dataset`), empty while none
    narrows it, with the dataset's number of readings."""
    options = _filter_options(token, *tables, entry)
    box = host.expander(f"Filter {name}", icon=ICONS["trial_filter"])
    selection: dict[str, Any] = {}
    if readers := _pick(box, token, "participants", "Participants", options.readers):
        selection["participants"] = readers
    conditions = {}
    pickers = (
        [("Texts", options.text_column, options.texts)] if options.text_column else []
    )
    pickers += [
        (_label(f.column), f.column, f.values) for f in options.fields if not f.bounds
    ]
    for label, column, values in pickers:
        if picked := _pick(box, token, str(column), label, values):
            conditions[str(column)] = picked
    ranges = {}
    for f in options.fields:
        if f.bounds and (chosen := _range(box, token, f.column, f.bounds)):
            ranges[f.column] = chosen
    if conditions:
        selection["conditions"] = conditions
    if ranges:
        selection["ranges"] = ranges
    return selection, options.readings


def _label(column: str) -> str:
    return column.replace("_", " ").capitalize()


def _pick(
    box: DeltaGenerator, token: str, column: str, label: str, values: tuple[Any, ...]
) -> list[Any]:
    """One value picker of an added dataset's filters; its picks in the
    values' order, so a recipe and the pool's key don't depend on the order
    they were picked in. None while it keeps every value."""
    if len(values) < 2:
        return []
    key = _filter_key(token, column)
    drop_stale_multi(key, list(values))
    picked = edit_model(
        box.multiselect,
        label,
        options=list(values),
        vocabulary=values,
        key=key,
        placeholder="All",
        format_func=str,
    )
    chosen = set(picked)
    return [value for value in values if value in chosen]


def _range(
    box: DeltaGenerator, token: str, column: str, bounds: tuple[float, float]
) -> list[float]:
    """One range of an added dataset's filters, a stored one clamped to the
    field's values; empty while it spans them all."""
    low, high = bounds
    key = _filter_key(token, column)
    stored = st.session_state.get(key)
    if isinstance(stored, (tuple, list)) and len(stored) == 2:
        kind = type(low)
        st.session_state[key] = tuple(
            kind(min(max(value, low), high)) for value in stored
        )
    # A range's value is a pair, which the slider's overloads don't say.
    chosen = cast(
        "tuple[float, float]",
        edit_model(
            box.slider,
            _label(column),
            min_value=low,
            max_value=high,
            value=bounds,
            key=key,
        ),
    )
    return [] if tuple(chosen) == bounds else list(chosen)


def _readings(words: pd.DataFrame, fixations: pd.DataFrame | None) -> int:
    """How many readings a dataset's tables hold, in either table."""
    keys = None
    for frame in (words, fixations):
        if frame is None or not {"participant_id", "trial_id"} <= set(frame):
            continue
        found = distinct_key_codes(frame, ("participant_id", "trial_id"))[1]
        keys = found if keys is None else keys.union(found, sort=False)
    return 0 if keys is None else len(keys)


def _combine(
    tables: Mapping[str, tuple[pd.DataFrame, pd.DataFrame]],
    selections: Mapping[str, Mapping[str, Any]],
    eye: str | None,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, int]]:
    """The pool of ``tables``, each other dataset narrowed to its
    ``selections`` and read with its fixations of ``eye`` (the open
    dataset's pool has its filters and eye applied already), and how many
    readings of each filtered dataset it kept."""
    progress.report()  # a miss is work: the card may show
    primary, *others = tables
    narrowed = {primary: tables[primary]}
    kept: dict[str, int] = {}
    for name in others:
        words, fixations = tables[name]
        fixations = choose_eye(fixations, eye)
        if selection := selections.get(name):
            narrowed[name] = narrow_dataset(words, fixations, selection)
            kept[name] = _readings(*narrowed[name])
        else:
            narrowed[name] = (words, fixations)
    return (*combine_datasets(narrowed), kept)


def render_compared_datasets(
    host: DeltaGenerator,
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    *,
    primary: tuple[str, str] | None = None,
    eye: str | None = None,
) -> ComparedPool | None:
    """Draw the *Compare with datasets* picker in ``host`` (the groups
    editor) and return the pool with the picked datasets, or ``None`` while
    none is picked or none can be read.

    ``words`` and ``fixations`` are the open dataset's pool, trial filters
    applied, and ``primary`` its ``(name, token)`` as the page's recipes
    record it; the other datasets come in narrowed by their own filters
    (drawn here too), read with the pool's ``eye``.
    """
    state = st.session_state
    current = current_dataset_token(state)
    choices = _choices(current)
    drop_stale_multi(COMPARED_DATASETS_KEY, list(choices))
    picked = edit_model(
        host.multiselect,
        "Compare with datasets",
        options=list(choices),
        vocabulary=tuple(choices.items()),
        format_func=lambda token: choices.get(token, str(token)),
        key=COMPARED_DATASETS_KEY,
        placeholder="Only this dataset",
        on_change=_group_by_dataset,
        help="Add other datasets to the groups' pool. Each row then has a "
        "**Dataset** field to split the groups by, or to narrow a group to.",
    )
    _let_go(state.get(_DRAWN_KEY) or (), picked)
    state[_DRAWN_KEY] = list(picked)
    if primary is None and current is not None:
        primary = (dataset_display_name(current), current)
    if not picked or primary is None:
        forget_frame_cache(POOL_SLOT)
        forget_frame_cache(SOURCE_SLOT)
        return None
    with loading.card(
        st.empty(),
        key="corpus_compared_datasets_card",
        title="Adding the datasets",
        reveal_on_work=True,
    ):
        pool = _pool(
            host, (words, fixations), primary, picked=picked, choices=choices, eye=eye
        )
    if pool is not None:
        host.caption(
            "Groups offer the measures every dataset carries. Another dataset's "
            "participants read *dataset · participant*. The open dataset's "
            "filters are the page's **Edit filters**."
        )
    return pool


def _pool(
    host: DeltaGenerator,
    pool: tuple[pd.DataFrame, pd.DataFrame],
    primary: tuple[str, str],
    *,
    picked: list[str],
    choices: Mapping[str, str],
    eye: str | None,
) -> ComparedPool | None:
    """`render_compared_datasets`' pool: the picked datasets read, each
    narrowed by its own filters (drawn here), and stacked beside the open
    one's, or ``None`` when none can be."""
    name, token = primary
    tables: dict[str, tuple[pd.DataFrame, pd.DataFrame]] = {name: pool}
    datasets: list[Mapping[str, Any]] = [{"name": name, "source": token}]
    selections: dict[str, dict[str, Any]] = {}
    totals: dict[str, int] = {}
    for token in picked:
        name = choices.get(token, token)
        if name in tables:
            host.warning(
                f"Two datasets are named {md_literal(name)}. Rename one in "
                "Data Management to compare them."
            )
            continue
        loaded = corpus_dataset_frames(token)
        if loaded is None:
            host.warning(
                f"{md_literal(name)} can't be compared here: it has no Words "
                "table, or its files are not on this computer."
            )
            continue
        other_words, other_fixations, entry = loaded
        tables[name] = (other_words, other_fixations)
        selection, totals[name] = _render_filters(
            host, token, name, (other_words, other_fixations), entry
        )
        dataset = {"name": name, "source": token, "entry": entry}
        if selection:
            selections[name] = selection
            dataset["selection"] = selection
        datasets.append(dataset)
    if len(tables) < 2:
        return None
    key = (
        eye,
        *(
            (name, frame_fingerprint(w), frame_fingerprint(f))
            for name, (w, f) in tables.items()
        ),
        json.dumps(selections, sort_keys=True, default=str),
    )
    combined_words, combined_fixations, kept = frame_cache(
        POOL_SLOT, key, lambda: _combine(tables, selections, eye)
    )
    for name, n_kept in kept.items():
        if n_kept:
            host.caption(
                f"{ICONS['trial_filter']} **{md_literal(name)}**: "
                f"{n_kept:,} of {plural(totals[name], 'reading')} kept by its filters."
            )
        else:
            host.warning(
                f"The filters of {md_literal(name)} keep none of its readings. "
                "Clear one to compare it."
            )
    return ComparedPool(combined_words, combined_fixations, tuple(datasets))
