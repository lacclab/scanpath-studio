"""Corpus Analysis' other datasets: the Groups' *Compare with datasets* picker.

The datasets picked here join the open dataset's pool for the Groups
destination only, stacked by `aggregation.combine_datasets`: each row names
its dataset in ``dataset``, a field the groups split or filter by like any
other. Adding a dataset splits the groups by it, the open dataset against the
one added, so a comparison of two datasets is one pick away.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pandas as pd
import streamlit as st

from . import loading, progress
from .aggregation import DATASET_COLUMN, combine_datasets
from .data import choose_eye, forget_frame_cache, frame_cache, frame_fingerprint
from .data_source import (
    corpus_dataset_frames,
    current_dataset_token,
    secondary_dataset_options,
)
from .dataset_registry import dataset_display_name
from .icons import md_literal
from .rail_form import drop_stale_multi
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
#: The *Define groups by* choice a split by dataset is made under.
_SPLIT = "Split a field"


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


def _combine(
    tables: Mapping[str, tuple[pd.DataFrame, pd.DataFrame]], eye: str | None
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The pool of ``tables``, the other datasets' fixations of ``eye`` (the
    open dataset's pool has its eye chosen already)."""
    progress.report()  # a miss is work: the card may show
    primary, *others = tables
    return combine_datasets(
        {
            primary: tables[primary],
            **{
                name: (tables[name][0], choose_eye(tables[name][1], eye))
                for name in others
            },
        }
    )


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
    record it; the other datasets come in whole, read with the pool's
    ``eye``.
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
            "participants read *dataset · participant*."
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
    """`render_compared_datasets`' pool: the picked datasets read and
    stacked beside the open one's, or ``None`` when none can be."""
    name, token = primary
    tables: dict[str, tuple[pd.DataFrame, pd.DataFrame]] = {name: pool}
    datasets: list[Mapping[str, Any]] = [{"name": name, "source": token}]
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
        datasets.append({"name": name, "source": token, "entry": entry})
    if len(tables) < 2:
        return None
    key = (
        eye,
        *(
            (name, frame_fingerprint(w), frame_fingerprint(f))
            for name, (w, f) in tables.items()
        ),
    )
    combined_words, combined_fixations = frame_cache(
        POOL_SLOT, key, lambda: _combine(tables, eye)
    )
    return ComparedPool(combined_words, combined_fixations, tuple(datasets))
