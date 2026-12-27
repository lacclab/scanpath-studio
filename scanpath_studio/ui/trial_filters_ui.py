"""The trial-filter panel and the summary chips: who, what text, which
condition and which annotations narrow a pool, and the trial-level fields a
chip can show.

The filters are drawn in the rail (scanpath A, and B with the ``cmp``
prefix), read back by every view as a `TrialFilters`, kept per dataset in the
``_trial_filters_raw`` mirror, and recorded in the Corpus Analysis recipe.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import partial
from typing import TYPE_CHECKING, Any, NamedTuple, Required, TypedDict, Unpack, cast

import numpy as np
import pandas as pd
import streamlit as st
from streamlit_sortables import sort_items

from ..dataio import column_names as cn
from ..dataio import trial_filters as tf
from ..dataio.annotations import has_screen_annotations, known_tags
from ..dataio.data import (
    INTERNAL_COLUMNS,
    binocular_eyes,
    coerce_bool_or_na,
    eye_rows_cached,
    frame_fingerprint,
    text_column,
)
from ..dataio.dataset_store import COMPARE_PREFIX_SOURCES
from ..dataio.readings import single_valued_columns
from ..figures import link_defaults
from ..shared.constants import BOTH_EYES, DEMO_CHOICE
from ..shared.icons import ICONS, spoken
from ..shared.keyword_check import check_keywords
from ..shared.session_keys import (
    COMPARE_EXTRA_SLOTS,
    SINGLE_EYE,
    TRIAL_SUMMARY_SEEDED,
    compare_extra_filter_prefix,
)
from .rail_form import current_form, drop_stale_multi, rail_column_names
from .widget_model import ModelMenu, edit_model

if TYPE_CHECKING:
    from streamlit.delta_generator import DeltaGenerator

    from ..dataio.metadata import MetadataField, MetadataTable


# Cached option-list scans for the trial-filter panel. These run on every
# rerun to populate the multiselects; caching them on a cheap frame fingerprint
# keeps them off the hot path on large corpora (full-column unique() scans).
@st.cache_data(show_spinner=False)
def _participant_options(
    _words: pd.DataFrame,
    _fixations: pd.DataFrame,
    cache_key: tuple[Any, ...],  # noqa: ARG001 — the cache key
) -> list[str]:
    return sorted(
        set(_words["participant_id"].dropna().astype(str))
        | set(_fixations["participant_id"].dropna().astype(str))
    )


@st.cache_data(show_spinner=False)
def _column_unique_strs(
    _df: pd.DataFrame,
    column: str,
    cache_key: tuple[Any, ...],  # noqa: ARG001 — the cache key
) -> list[str]:
    if column not in _df.columns:
        return []
    # Drop missing values, including the literal "nan" a string-coerced optional
    # field leaves for NaN (e.g. ET2 readers with no recorded gender) — a "nan"
    # filter option would be meaningless.
    values = _df[column].dropna().astype(str).unique()
    return sorted(v for v in values if v.strip().lower() not in ("nan", "none", "<na>"))


@st.cache_data(show_spinner=False)
def numeric_column_bounds(
    _df: pd.DataFrame,
    column: str,
    cache_key: tuple[Any, ...],  # noqa: ARG001 — the cache key
) -> tuple[int, int, int] | tuple[float, float, int] | None:
    """``(lo, hi, distinct)`` over a column's **finite** values, or ``None``.

    The range slider needs finite bounds and at least two distinct values — a
    one-option range control is the same family as the single-option
    ``st.select_slider`` that throws ``RangeError`` in the browser. ``None`` here
    means "render no slider", not "render a degenerate one". Infinities are
    dropped along with NaN: one ``inf`` would otherwise pin the whole slider.

    A full-column scan, hence the cache — keyed on the frame fingerprint by the
    caller, exactly like ``_column_unique_strs``.
    """
    if column not in _df.columns:
        return None
    values = pd.to_numeric(_df[column], errors="coerce")
    finite = values[np.isfinite(values)] if len(values) else values
    if finite.empty:
        return None
    distinct = int(finite.nunique())
    if distinct < 2:
        return None
    lo, hi = finite.min(), finite.max()
    # A whole-numbered column gets whole-numbered bounds, so the slider steps in
    # 1s and reads "3 – 17" rather than "3.00 – 17.00". Streamlit picks int vs
    # float behaviour from the *type* of min_value/max_value, so the decision has
    # to be made here, on the data. `%` on a float that happens to be whole (an
    # int column with NaNs is float64) counts as whole — the point is the values,
    # not the dtype pandas landed on.
    if bool((finite % 1 == 0).all()):
        return int(lo), int(hi), distinct
    return float(lo), float(hi), distinct


@st.cache_data(show_spinner=False)
def _trials_missing_column(
    _df: pd.DataFrame,
    column: str,
    cache_key: tuple[Any, ...],  # noqa: ARG001 — the cache key
) -> int:
    """How many trials carry no numeric value for ``column``.

    Counted in *trials*, not rows, because that is the unit the filter keeps or
    drops — and it is what makes the "kept anyway" caption honest.
    """
    if column not in _df.columns or "trial_id" not in _df.columns:
        return 0
    keys = (
        ["participant_id", "trial_id"]
        if "participant_id" in _df.columns
        else ["trial_id"]
    )
    values = pd.to_numeric(_df[column], errors="coerce")
    usable = pd.DataFrame({"_v": np.isfinite(values)})
    for k in keys:
        usable[k] = _df[k].astype(str).to_numpy()
    per_trial = usable.groupby(keys, dropna=False)["_v"].any()
    return int((~per_trial).sum())


@st.cache_data(show_spinner=False)
def _column_present_bools(
    _df: pd.DataFrame,
    column: str,
    cache_key: tuple[Any, ...],  # noqa: ARG001 — the cache key
) -> frozenset[Any]:
    if column not in _df.columns:
        return frozenset()
    # Callers pass only bool-dtype columns today (a string "True"/"False"
    # column takes the categorical path); read by meaning anyway, never by
    # truthiness, so a future caller can't hide a class.
    flags = coerce_bool_or_na(pd.Series(_df[column])).dropna()
    return frozenset(bool(v) for v in flags.unique())


def _filter_owner(prefix: str) -> tuple[Any, ...]:
    """Whose filters ``prefix``'s widgets edit: the active dataset, and for a
    compared scanpath the dataset its own picker names (B's, C's or D's), so
    a widget drawn for another dataset is retired."""
    state = st.session_state
    source_key = COMPARE_PREFIX_SOURCES.get(prefix)
    return state.get("_filters_for"), state.get(source_key) if source_key else None


def _filter_editor(prefix: str) -> ModelMenu:
    return ModelMenu(owner=partial(_filter_owner, prefix))


@dataclass(frozen=True)
class _FilterPanel:
    """Where a filter panel draws, the pool its keys belong to (``prefix``), and
    what each of its widgets calls on change (the panel's recompute)."""

    host: DeltaGenerator
    prefix: str = ""
    on_change: Callable[[], None] | None = None


class _BoolChoice(NamedTuple):
    """A boolean column's filter: the column, what its two values are called,
    and the widget key holding the chosen ones."""

    col: str
    true_label: str
    false_label: str
    key: str


def _bool_metadata_filter(
    panel: _FilterPanel,
    choice: _BoolChoice,
    df: pd.DataFrame,
    label: str,
    help: str | None = None,
) -> None:
    """Render a friendly multiselect for a boolean metadata column.

    Rendering only — the narrowing value is derived from the widget key by
    ``_compute_trial_filters``. Renders nothing when the column is absent or has
    fewer than two classes."""
    col = choice.col
    if col not in df.columns:
        return
    present = _column_present_bools(df, col, cache_key=(frame_fingerprint(df), col))
    label_to_val = {choice.true_label: True, choice.false_label: False}
    options = [lbl for lbl, val in label_to_val.items() if val in present]
    if len(options) < 2:
        return
    _seed_filter_widget(choice.key, options, prefix=panel.prefix)
    current_form().field(
        "multiselect",
        label,
        host=panel.host,
        editor=_filter_editor(panel.prefix),
        vocabulary=tuple(options),
        options=options,
        placeholder="All values",
        key=choice.key,
        on_change=panel.on_change,
        help=help or None,
    )


def _bool_filter_narrowing(choice: _BoolChoice, df: pd.DataFrame) -> set[Any] | None:
    """The set of raw bool values to keep for a boolean metadata column, read
    from its widget key — or None when absent / fewer than two classes / the user
    kept everything (no narrowing). The read-side twin of ``_bool_metadata_filter``."""
    col, true_label, false_label, key = choice
    if col not in df.columns:
        return None
    present = _column_present_bools(df, col, cache_key=(frame_fingerprint(df), col))
    label_to_val = {true_label: True, false_label: False}
    options = [lbl for lbl, val in label_to_val.items() if val in present]
    if len(options) < 2:
        return None
    chosen = st.session_state.get(key)
    if not chosen or set(chosen) == set(options):
        return None
    vals = {label_to_val[c] for c in chosen if c in label_to_val}
    return vals or None


# What the two values of a well-known boolean condition column mean. A filter's
# *title* is the dataset's own name for its column (`trial_filter_labels`);
# these name its values, and any other boolean column reads Yes / No.
_FILTER_FIELD_LABELS = {
    "question_preview": {"true": "Hunting", "false": "Gathering"},
    "repeated_reading_trial": {"true": "Repeated", "false": "First"},
    "is_correct": {"true": "Correct", "false": "Incorrect"},
}


def _bool_labels(col: str) -> tuple[str, str]:
    """What a boolean column's filter calls its true and its false value."""
    spec = _FILTER_FIELD_LABELS.get(col, {})
    return spec.get("true", "Yes"), spec.get("false", "No")


# Built-in sources (no wizard) auto-offer these known trial-level conditions when
# present; the Upload source uses the fields the user chose in the wizard.
DEFAULT_FILTER_FIELDS = [
    "question_preview",
    "difficulty_level",
    "repeated_reading_trial",
    "is_correct",
    # Without it the offered set is all-categorical, and no bundled or public
    # corpus would get a range slider. Presentation order is
    # the one numeric trial-level field that is both universal (EyeLink writes it
    # on every export) and worth filtering on — it is how you exclude the start
    # or the tail of a session when you suspect practice or fatigue effects.
    "TRIAL_INDEX",
    # MultiplEYE facets (present only when that corpus is loaded).
    "genre",
    "session",
    "is_practice",
    # A study's design, as the example study states it on every row.
    "reader_group",
    "condition",
    "text_language",
]


#: Every filter-layer namespace in the app. ``""`` is the main trial pool;
#: ``"cmp"`` is compare mode's scanpath B, ``"cmp2"`` and ``"cmp3"`` its C and
#: D. The empty prefix's clear-sweep uses this to know which keys are *not*
#: its own — without it, "Clear all filters" on A would wipe B too, since
#: ``"filter_"`` is a prefix of ``"cmpfilter_"``. Register a new instance
#: here, not just at its call site.
FILTER_PREFIXES: tuple[str, ...] = (
    "",
    "cmp",
    *(compare_extra_filter_prefix(slot) for slot in COMPARE_EXTRA_SLOTS),
)

#: What `move_trial_filters` leaves under a prefix's derived filters: not a
#: `TrialFilters`, so `read_trial_filters` derives them again from the moved
#: widget values on its next read.
_DERIVE_AGAIN = "derive again"


def read_trial_filters(
    prefix: str = "",
    frames: tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame | None] | None = None,
    *,
    fields: Sequence[str] | None = None,
) -> tf.TrialFilters:
    """The trial filters to apply this run.

    ``prefix`` scopes the whole filter layer to one instance. The
    default ``""`` is the main pool; compare mode's scanpath **B** renders with
    ``prefix="cmp"``
    so it can be narrowed on *its own* dataset's columns, which A's filters may
    not even have.

    Computed last run by ``render_trial_filters`` and stashed in a *plain*
    session_state value (not a widget key), so it survives runs where the filter
    panel itself isn't rendered — e.g. when a non-Scanpath view is active on the
    top nav. ``main()`` reads this *before* the tab renders, so filtering
    stays global across every view. A value of another class under that key
    (one a reloaded module left behind) is derived again from ``frames``, the
    ``(words, fixations, raw_gaze)`` the panel filters, and stashed; without
    them it reads as no filter. `move_trial_filters` leaves such a value
    behind on purpose.
    """
    key = f"{prefix}_trial_filters"
    stored = st.session_state.get(key)
    if isinstance(stored, tf.TrialFilters):
        return stored
    if stored is None or frames is None:
        return tf.TrialFilters()
    st.session_state[key] = derived = _compute_trial_filters(
        *frames, prefix=prefix, fields=fields
    )
    return derived


def clear_trial_filters(prefix: str = "") -> None:
    """Reset every trial filter to "no constraint" (the one-click escape).

    All of them — the Narrow-by multiselects, the More-popover condition filters,
    and the annotation filters — live under the ``filter_`` key prefix, so
    dropping those keys is the whole reset: each widget re-seeds to its own empty
    default (an empty multiselect means *no* narrowing) on the next render. The
    derived results and the cross-view mirror are cleared with them so the same
    run already sees an unfiltered pool.

    Safe to call as a button ``on_click``: callbacks run before the rerun
    instantiates the widgets, so removing their keys doesn't trip Streamlit's
    "set after instantiation" guard.
    """
    for key in _own_filter_keys(prefix):
        del st.session_state[key]
    if not prefix:
        # The Eye filter narrows the main pool too.
        st.session_state[SINGLE_EYE] = BOTH_EYES
    st.session_state.pop(f"{prefix}_trial_filters", None)
    st.session_state.pop(f"{prefix}_trial_filters_raw", None)


def move_trial_filters(source: str, target: str) -> None:
    """Hand prefix ``source``'s filters to ``target``, whose own are dropped
    and ``source`` left with none: a Compare slot taking the place of the one
    after it. The next read of ``target``'s filters derives them again from
    the moved values, so the same run applies them. Safe as a button
    ``on_click``, as :func:`clear_trial_filters` is."""
    clear_trial_filters(target)
    state = st.session_state

    def renamed(key: str) -> str:
        return target + key[len(source) :]

    moved = _own_filter_keys(source)
    for key in moved:
        state[renamed(str(key))] = state.pop(key)
    raw = state.pop(f"{source}_trial_filters_raw", None)
    if raw:
        state[f"{target}_trial_filters_raw"] = {
            renamed(key) if key.startswith(f"{source}filter_") else key: value
            for key, value in raw.items()
        }
    if moved or raw:
        state[f"{target}_trial_filters"] = _DERIVE_AGAIN
    state.pop(f"{source}_trial_filters", None)


#: The Narrow-by filters :func:`narrow_to` can set, by what they narrow to.
NARROW_FILTERS = {"participant": "filter_participants", "text": "filter_text_id"}


def narrow_to(what: str, value: str, prefix: str = "") -> None:
    """Narrow the trial pool to one participant or one text (``what``), as
    picking ``value`` alone in its **Narrow by** filter does; the other filters
    stay. The next read derives the filters again, so the same run applies it."""
    keep_only(NARROW_FILTERS[what], value, prefix)


def keep_only(filter_name: str, value: str, prefix: str = "") -> None:
    """Set the trial filter ``filter_name`` (``filter_<column>``) to keep
    ``value`` alone; the other filters stay. The next read derives the filters
    again, so the same run applies it."""
    _keep_values(filter_name, [value], prefix)


def _keep_values(filter_name: str, values: list[str], prefix: str) -> None:
    key = f"{prefix}{filter_name}"
    state = st.session_state
    state[key] = list(values)
    raw_key = f"{prefix}_trial_filters_raw"
    state[raw_key] = {**(state.get(raw_key) or {}), key: list(values)}
    state[f"{prefix}_trial_filters"] = _DERIVE_AGAIN


def narrow_options(
    what: str, words: pd.DataFrame, fixations: pd.DataFrame
) -> list[str]:
    """The values the ``what`` Narrow-by filter offers over ``words`` and
    ``fixations`` (the frames `analysis_pool.pool_filter_frames` gives), as
    its multiselect lists them."""
    if what == "participant":
        return _participant_options(
            words,
            fixations,
            cache_key=(frame_fingerprint(words), frame_fingerprint(fixations)),
        )
    text_field, text_frame = text_field_and_frame(words, fixations)
    if text_field is None:
        return []
    return _column_unique_strs(
        text_frame, text_field, cache_key=(frame_fingerprint(text_frame), text_field)
    )


def leave_out(what: str, value: str, options: list[str], prefix: str = "") -> bool:
    """Narrow the trial pool to every participant or text (``what``) it keeps
    but ``value``, as unpicking ``value`` in its **Narrow by** filter does; the
    other filters stay. ``options`` are the filter's values (`narrow_options`),
    which an unnarrowed filter keeps all of. Leaves the filter as it is, and
    returns ``False``, when ``value`` is not in the pool or is all it keeps."""
    kept = narrowed_to(what, prefix) or options
    rest = [v for v in kept if v != value]
    if not rest or len(rest) == len(kept):
        return False
    _keep_values(NARROW_FILTERS[what], rest, prefix)
    return True


def narrowed_to(what: str, prefix: str = "") -> list[Any]:
    """The values the ``what`` Narrow-by filter keeps (empty: all)."""
    return list(st.session_state.get(f"{prefix}{NARROW_FILTERS[what]}") or [])


def filter_value_of(
    col: str, words: pd.DataFrame, fixations: pd.DataFrame
) -> str | None:
    """The trial's ``col`` as its trial filter's options spell it (a boolean
    one by its label, *Correct* or *Yes*); ``None`` for a column with no
    filter or a number range. ``words`` and ``fixations`` are the trial's."""
    frame = words if col in words.columns else fixations
    if col not in frame.columns or col not in _filter_fields_for(words, fixations):
        return None
    values = frame[col].dropna()
    if values.empty:
        return None
    if pd.api.types.is_bool_dtype(values):
        true_label, false_label = _bool_labels(col)
        return true_label if bool(values.iloc[0]) else false_label
    if pd.api.types.is_numeric_dtype(values):
        return None
    return str(values.iloc[0])


def filter_has_a_choice(col: str, words: pd.DataFrame, fixations: pd.DataFrame) -> bool:
    """Whether ``col``'s by-value trial filter is drawn over ``words`` and
    ``fixations`` (the frames `analysis_pool.pool_filter_frames` gives): one
    with a single value to pick would keep every trial."""
    frame = words if col in words.columns else fixations
    if col not in frame.columns:
        return False
    cache_key = (frame_fingerprint(frame), col)
    if pd.api.types.is_bool_dtype(frame[col]):
        return len(_column_present_bools(frame, col, cache_key=cache_key)) > 1
    return len(_column_unique_strs(frame, col, cache_key=cache_key)) > 1


def copy_trial_filters(source: str, target: str) -> None:
    """Give prefix ``target`` the same trial filters as ``source``, whose own
    stay; ``target``'s own are dropped. For a pool over the same columns (a
    compared scanpath of the same dataset). The next read derives them again."""
    clear_trial_filters(target)
    state = st.session_state

    def renamed(key: str) -> str:
        return target + key[len(source) :]

    copied = _own_filter_keys(source)
    for key in copied:
        state[renamed(str(key))] = state[key]
    raw = state.get(f"{source}_trial_filters_raw")
    if raw:
        state[f"{target}_trial_filters_raw"] = {
            renamed(key) if key.startswith(f"{source}filter_") else key: value
            for key, value in raw.items()
        }
    if copied or raw:
        state[f"{target}_trial_filters"] = _DERIVE_AGAIN


#: Bumped when code (not a drag) changes the summary fields, so the sortable
#: buckets remount on them: the component hands back the order of its last
#: drag otherwise, which would put the field back.
CHIP_SORT_GENERATION = "_trial_chip_sort_gen"


def set_summary_fields(fields: list[str]) -> None:
    """Show ``fields`` as the trial summary, and redraw the ✏️ buckets on them."""
    state = st.session_state
    state["trial_chip_fields"] = fields
    state[CHIP_SORT_GENERATION] = int(state.get(CHIP_SORT_GENERATION, 0)) + 1


#: Stable container for the trial funnel and its active-filter indicator.
FILTER_POPOVER_KEY = "iconpop_filter_trials"


def _own_filter_keys(prefix: str) -> list[Any]:
    """Filter widget keys belonging to ``prefix`` and to no *longer* prefix.

    A prefix-blind sweep would be wrong with two filter sets: ``"filter_"`` is
    a prefix of ``"cmpfilter_"``, so clearing A's filters would silently wipe
    B's as well.
    Matching forwards is not enough — the empty prefix has to explicitly skip
    keys carrying a known namespace.
    """
    own = f"{prefix}filter_"
    foreign = tuple(f"{p}filter_" for p in FILTER_PREFIXES if p and p != prefix)
    return [
        k
        for k in list(st.session_state)
        if str(k).startswith(own) and not (prefix == "" and str(k).startswith(foreign))
    ]


def clear_trial_filter(
    *keys: str,
    prefix: str = "",
    frames: tuple[Any, ...] | None = None,
    fields: Sequence[str] | None = None,
) -> None:
    """Reset *one* trial filter — the same mechanism as the reset-all.

    Deleting the widget's key is the correct reset for every filter shape here,
    because each re-seeds to its own "no constraint" default on the next render:
    an empty multiselect for a category, unchecked for Favorites. Safe as a button ``on_click`` for the same reason
    :func:`clear_trial_filters` is.

    Only ``keys`` leave the ``_trial_filters_raw`` mirror. The
    empty-pool panel, the one caller, replaces the view and its filter funnel,
    so on that run Streamlit has dropped every filter widget's key and the
    mirror is all that remembers the *other* filters; dropping it whole would
    clear them all. With ``frames`` (the ``(words, fixations)`` the funnel filters)
    the survivors are seeded back into their widget keys and the result is
    re-derived, so the next run applies them instead of one run later.
    """
    raw_key = f"{prefix}_trial_filters_raw"
    mirror = dict(st.session_state.get(raw_key) or {})
    # A range's *Keep unknown values* choice is part of that filter, so it
    # goes with it.
    for key in (*keys, *(keep_unknown_key(k) for k in keys)):
        st.session_state.pop(key, None)
        mirror.pop(key, None)
    st.session_state[raw_key] = mirror
    if frames is None:
        st.session_state.pop(f"{prefix}_trial_filters", None)
        return
    for key, value in mirror.items():
        st.session_state.setdefault(key, value)
    st.session_state[f"{prefix}_trial_filters"] = _compute_trial_filters(
        *frames, prefix=prefix, fields=fields
    )


def has_active_trial_filters(prefix: str = "") -> bool:
    """Whether any trial filter is currently narrowing the pool."""
    return bool(read_trial_filters(prefix).filters)


#: The titles of the filters whose session key is not
#: ``filter_<column>``; every other one is titled by its column.
_FILTER_KEY_LABELS = {
    "filter_participants": "Participant",
    "filter_text_id": "Text",
    "filter_favorites": "Starred trials only",
    "filter_req_tags": "With any of these tags",
    "filter_exc_tags": "Excluding tags",
}


#: Each grain's metadata-filter key stem (:func:`metadata_filter_key`).
_METADATA_FILTER_STEM = {
    "participant": "filter_meta_",
    "trial": "filter_trialmeta_",
    "text": "filter_textmeta_",
}


#: The same stems, longest first so ``filter_meta_`` cannot claim a
#: ``filter_metadata_…`` column.
_METADATA_FILTER_STEMS = tuple(
    sorted(_METADATA_FILTER_STEM.values(), key=len, reverse=True)
)


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float, np.integer, np.floating)) and not isinstance(
        value, (bool, np.bool_)
    )


def describe_filter_keys(
    keys: Iterable[str],
    values: Mapping[str, Any],
    label_for: Callable[[str], str],
    prefix: str = "",
) -> list[dict[str, Any]]:
    """One ``{"field", "values" | "range"}`` entry per filter that narrows.

    Pure: ``values`` maps a key to its widget value and ``label_for`` titles it.
    A key whose value no longer narrows (an emptied multiselect) is skipped, so
    the list says exactly what is constraining the pool. A range is a
    two-number tuple, or a two-number list under a range or metadata key —
    a categorical multiselect also holds a list. ``Starred trials only`` has
    neither values nor range: it is on or absent.

    A range also says what happens to the records with no value —
    ``"unknown": "kept"`` or ``"excluded"``, from its *Keep unknown values*
    choice (``values`` holds it under :func:`keep_unknown_key`). A constant
    field has no range to slide, so its entry is only ``"unknown":
    "excluded"``: that choice is the whole filter.
    """
    items: list[dict[str, Any]] = []
    for key in keys:
        value = values.get(key)
        bare = key[len(prefix) :] if prefix and key.startswith(prefix) else key
        if bare == "filter_favorites":
            if value:
                items.append({"field": label_for(key)})
            continue
        unknown = "excluded" if values.get(keep_unknown_key(key)) is False else "kept"
        ranged = isinstance(value, tuple) or (
            isinstance(value, list)
            and (bare.endswith("_range") or bare.startswith(_METADATA_FILTER_STEMS))
        )
        if ranged and len(value) == 2 and all(_is_number(v) for v in value):
            items.append(
                {
                    "field": label_for(key),
                    "range": [float(value[0]), float(value[1])],
                    "unknown": unknown,
                }
            )
            continue
        if value is None and unknown == "excluded":
            items.append({"field": label_for(key), "unknown": unknown})
            continue
        if isinstance(value, (list, tuple, set)) and value:
            items.append({"field": label_for(key), "values": [str(v) for v in value]})
    return items


def active_filter_items(
    words: pd.DataFrame, fixations: pd.DataFrame, *, prefix: str = ""
) -> list[dict[str, Any]]:
    """What is narrowing the pool this run, one entry per filter.

    Read from the filters ``app.main`` filtered with (``read_trial_filters``),
    so the list always matches the counts beside it, and named by the widget
    keys each filter carries. The values are the widgets', falling back to
    the ``_trial_filters_raw`` mirror on a run where the panel has not drawn
    them yet — the labels the user picked, not the raw booleans a condition
    filter resolves to.
    """
    keys = read_trial_filters(prefix).widget_keys
    if not keys:
        return []
    values = dict(st.session_state.get(f"{prefix}_trial_filters_raw") or {})
    live = [*keys, *(keep_unknown_key(k) for k in keys)]
    values.update({k: st.session_state[k] for k in live if k in st.session_state})
    names = rail_column_names()
    labels = trial_filter_labels(words, fixations, names=names)

    def label_for(key: str) -> str:
        from scanpath_studio.dataio import metadata as md

        bare = key[len(prefix) :] if prefix and key.startswith(prefix) else key
        if bare in _FILTER_KEY_LABELS:
            return _FILTER_KEY_LABELS[bare]
        for stem in _METADATA_FILTER_STEMS:
            if bare.startswith(stem):
                return md.field_label(bare[len(stem) :])
        col = bare.removeprefix("filter_")
        if col.endswith("_range") and col.removesuffix("_range") in labels:
            col = col.removesuffix("_range")
        return labels.get(col) or names.field_label(col)

    return describe_filter_keys(keys, values, label_for, prefix)


def format_filter_item(item: dict[str, Any], *, max_values: int = 3) -> str:
    """``Participant: p1, p2`` / ``Trial index: 3–10`` / ``Starred trials only``.

    A filter that leaves out the records with no value says so:
    ``Score: 80–100 (unknown values excluded)``.
    """
    excluded = item.get("unknown") == "excluded"
    if "range" in item:
        lo, hi = item["range"]
        text = f"{item['field']}: {lo:,.10g}–{hi:,.10g}"
        return f"{text} (unknown values excluded)" if excluded else text
    if excluded and not item.get("values"):
        return f"{item['field']}: unknown values excluded"
    values = list(item.get("values") or ())
    if not values:
        return str(item["field"])
    shown = ", ".join(values[:max_values])
    if len(values) > max_values:
        shown += f" +{len(values) - max_values} more"
    return f"{item['field']}: {shown}"


# --- Trial summary chips (the "Field = Value" strip above the plot) ----------
# Sensible default chips: trial identity + the common OneStop conditions + the
# computed trial-level summary stats. The "@"-prefixed keys are virtual fields
# computed per trial in
# `tabs._render_trial_condition_chips` (see SUMMARY_CHIP_FIELDS).
_CHIP_DEFAULT_CONDITIONS = [
    "difficulty_level",
    "question_preview",
    "repeated_reading_trial",
    "is_correct",
    # MultiplEYE facets + reader metadata (present only for that corpus).
    "genre",
    "session",
    "pp_age",
    "pp_gender",
    # A study's design (the example study's).
    "reader_group",
    "condition",
]


# Virtual chip fields → label. These are computed per trial (not data columns)
# and always trial-level.
SUMMARY_CHIP_FIELDS = {
    # The sum of the fixation durations (or the recorded dwell time),
    # not the time spent on the trial — that is the next chip. The key says
    # "reading time" because saved chip lists carry that name.
    "@reading_time_s": "Total fixation time (s)",
    "@trial_duration_s": "Trial duration (s)",
    "@word_count": "Number of words",
    "@fixation_count": "Number of fixations",
    "@in_text_fixations": "Fixations in word boxes",
    # A raw-gaze trial's own headline number. Written only for a trial
    # that has samples (`tabs._summary_rows`), so a dataset without raw gaze
    # never shows it.
    "@gaze_sample_count": "Number of gaze samples",
}


#: What each summary chip counts, as its tooltip.
SUMMARY_CHIP_HELP = {
    "@reading_time_s": "The trial's recorded dwell time if the data has one, "
    "otherwise the sum of its fixation durations.",
    "@trial_duration_s": "From the first fixation's onset to the last fixation's "
    "end, saccades included. Shown only when the data has fixation onsets.",
}


#: …and the ones shown by default. The other two (word count, in-text count)
#: are offered in *Available* like any other field: every summary chip on the
#: strip would crowd out the conditions beside them. Word count is a property
#: of the text rather than of the reading, and the in-text count only means
#: something when you are already chasing a geometry problem.
#:
#: A summary chip is drawn only for a number the trial has, so a trial with
#: fixations and no samples shows no gaze-sample chip, and a raw-gaze-only
#: trial — whose reading time and fixation count were never measured and are
#: left out — shows the one count it has.
_CHIP_DEFAULT_SUMMARY = (
    "@reading_time_s",
    "@trial_duration_s",
    "@fixation_count",
    "@gaze_sample_count",
)
#: The fields the trial summary shows after the reading's own. A Share link
#: that leaves the fields out stands for these as they were when it was made
#: (`link_defaults`).
DEFAULT_SUMMARY_FIELDS = (*_CHIP_DEFAULT_CONDITIONS, *_CHIP_DEFAULT_SUMMARY)


def _trial_level_columns(words: pd.DataFrame, fixations: pd.DataFrame) -> set[Any]:
    """Fields holding one value per reading in each table carrying them."""
    keys = ["participant_id", "trial_id"]
    possible: set[str] = set()
    varying: set[str] = set()
    for frame in (words, fixations):
        if frame is None or frame.empty or not set(keys) <= set(frame):
            continue
        possible.update(frame.columns)
        # Reject event-level columns on a small prefix before grouping full
        # corpora. Confirm every survivor across all readings, as for sorting.
        candidates = list(frame.columns.difference(keys, sort=False))
        if len(frame) > 1024:
            first = frame.iloc[:1024].groupby(keys, sort=False, dropna=False)
            candidates = single_valued_columns(first, candidates)
        grouped = frame.groupby(keys, sort=False, dropna=False)
        kept = single_valued_columns(grouped, candidates)
        varying.update(set(frame.columns).difference(keys, kept))
    return possible - varying


def _chip_field_options(
    words: pd.DataFrame, fixations: pd.DataFrame, trial_level: set[Any]
) -> list[str]:
    """Pickable chip fields: participant + a text id + the data's *trial-level*
    columns + the computed summary fields. Non-trial-level columns (per-word /
    per-fixation) are intentionally excluded — a single chip value for them would
    be misleading."""
    cols: list[str] = []

    def add(c: str) -> None:
        # One chip per role — `unique_trial_id` beside `trial_id` would
        # be a second "Trial", told apart only by an internal name.
        role = cn.ROLE_LABELS.get(c)
        if role is not None and any(cn.ROLE_LABELS.get(x) == role for x in cols):
            return
        if c and c not in cols:
            cols.append(c)

    if "participant_id" in words.columns or "participant_id" in fixations.columns:
        add("participant_id")
    add(text_column(words) or "")
    for c in list(words.columns) + list(fixations.columns):
        if c in trial_level and c not in INTERNAL_COLUMNS:
            add(c)
    # Metadata at every grain is constant within a trial — a reader's, a
    # trial's or a text's attribute does not vary inside one reading — so it
    # belongs in this list on exactly the same terms as a trial-level recorded
    # column, with no allowlist of its own.
    for grain in _METADATA_FILTER_STEM:
        for field in metadata_fields(grain):
            add(field.name)
    cols.extend(SUMMARY_CHIP_FIELDS)
    return cols


def unique_field_labels(
    columns: Iterable[str], label_of: Callable[[str], str]
) -> dict[str, str]:
    """``{column: label}`` with every label distinct, in ``columns``' order.

    Two columns can share a label — `text_id` and `unique_text_id` read from
    one column of the user's file — so the first keeps its label and each later
    one adds its column name: "PARAGRAPH (unique_text_id)". The ✏️ chip editor
    needs this to stay invertible; the trial filters use it so two sliders over
    different
    columns never carry the same title.
    """
    labels: dict[str, str] = {}
    taken: set[str] = set()
    for column in columns:
        if column in labels:
            continue
        base = label_of(column)
        label = base if base not in taken else f"{base} ({column})"
        taken.add(label)
        labels[column] = label
    return labels


def chip_field_label(col: str, names: cn.ColumnNames | None = None) -> str:
    """What a chip field is called, on the chip and in ✏️ Edit chips alike.

    A summary statistic keeps the app's name (`SUMMARY_CHIP_FIELDS`); a data
    column is shown under the dataset's own name. ``names`` is the
    map to read, the open dataset's by default (Compare's B passes its own).
    """
    if col in SUMMARY_CHIP_FIELDS:
        return SUMMARY_CHIP_FIELDS[col]
    return (names if names is not None else rail_column_names()).field_label(col)


def field_help(col: str, names: cn.ColumnNames | None = None) -> str:
    """The tooltip beside a field's name: the bundled demo's
    description of its own column, and a role's source column
    ("from RECORDING_SESSION_LABEL"). ``""`` when there is neither."""
    if col in SUMMARY_CHIP_FIELDS:
        return SUMMARY_CHIP_HELP.get(col, "")
    names = names if names is not None else rail_column_names()
    note = (
        cn.DEMO_COLUMN_NOTES.get(col, "")
        if st.session_state.get("data_source_choice") == DEMO_CHOICE
        else ""
    )
    source = names.source_tooltip(col)
    if source:
        source = source[:1].upper() + source[1:] + "."
    return " ".join(part for part in (note, source) if part)


def _default_chip_fields(
    available: list[str], text_col: str | None, fields: Sequence[str] | None = None
) -> list[str]:
    """The chips a reading opens with: its participant, its text when the
    dataset names texts (``text_col``, `data.text_column`), the common
    conditions and the summary fields."""
    wanted = (
        ["participant_id"]
        + ([text_col] if text_col else [])
        + list(DEFAULT_SUMMARY_FIELDS if fields is None else fields)
    )
    return [f for f in wanted if f in available]


def render_trial_chip_picker(
    words: pd.DataFrame, fixations: pd.DataFrame, host: DeltaGenerator
) -> None:
    """Render the inline **Edit chips** control: choose which ``Field = Value``
    chips appear above the scanpath and **drag to reorder** them.

    Two drag buckets — *Shown* (in display order) and *Available* — via
    ``streamlit_sortables.sort_items``: drag a field between buckets to show / hide
    it, and within *Shown* to reorder. The resulting order is written to the plain
    session key ``trial_chip_fields`` (read by ``tabs._render_trial_condition_chips``).

    Only *trial-level* fields are offered (constant within a trial) plus the
    computed summary stats, so a chip never shows a per-word column whose single
    value would mislead. Check every reading and cache the result by the two
    frames' fingerprints. Refresh clears this cache for chips and range filters.
    The initial selection includes participant, text, common conditions and summaries."""
    # The field universe also depends on the attached participant table, so it
    # is part of the signature — attaching or detaching a table changes what the
    # picker offers, and without this the component would keep a drag order
    # built from the old set.
    signature = (
        tuple(words.columns),
        tuple(fixations.columns),
        *(
            tuple(field.name for field in metadata_fields(grain))
            for grain in _METADATA_FILTER_STEM
        ),
    )
    available = _chip_field_options(
        words, fixations, cached_trial_level_columns(words, fixations)
    )
    if not available:
        return

    # Display labels must be unique to stay invertible: two fields can share a
    # name (`text_id` and `unique_text_id` read from one column), so disambiguate.
    names = rail_column_names()
    key_to_label = unique_field_labels(
        available, lambda col: chip_field_label(col, names)
    )
    label_to_key = {label: key for key, label in key_to_label.items()}

    # Current selection/order, pruned to what's available + seeded once.
    if "trial_chip_fields" in st.session_state:
        st.session_state["trial_chip_fields"] = [
            f for f in st.session_state["trial_chip_fields"] if f in available
        ]
    seeded = _default_chip_fields(available, text_column(words))
    st.session_state[TRIAL_SUMMARY_SEEDED] = seeded
    if "trial_chip_fields" not in st.session_state:
        linked = link_defaults.summary_fields(st.query_params)
        st.session_state["trial_chip_fields"] = _default_chip_fields(
            available, text_column(words), linked
        )
    selected = list(st.session_state["trial_chip_fields"])
    hidden = [k for k in available if k not in selected]

    host.caption(
        "Drag fields between **Shown** and **Available**, and reorder within "
        "**Shown**. Shown fields appear in the trial summary above the "
        "scanpath; set their colors below the list."
    )
    buckets = [
        {
            "header": "Shown · drag to reorder",
            "items": [key_to_label[k] for k in selected],
        },
        {"header": "Available", "items": [key_to_label[k] for k in hidden]},
    ]
    with host:
        # Key varies with the field universe so the component re-mounts (rather than
        # keeping a stale drag order) when the dataset / columns change, and
        # with the labels — the component hands back the labels it holds, so
        # one renamed by ✏️ Edit dataset → Save would otherwise drop its chip.
        result = sort_items(
            buckets,
            multi_containers=True,
            direction="vertical",
            key="trial_chip_sort_"
            f"{abs(hash((signature, tuple(key_to_label.items()))))}"
            f"_{st.session_state.get(CHIP_SORT_GENERATION, 0)}",
        )
    shown_labels = result[0]["items"] if result else []
    st.session_state["trial_chip_fields"] = [
        label_to_key[lbl] for lbl in shown_labels if lbl in label_to_key
    ]
    host.button(
        f"{ICONS['refresh']} Refresh fields",
        key="trial_chip_refresh",
        help=(
            "Refresh the list of fields with one value per trial. Use this if fields "
            "are missing or the list does not match the current data."
        ),
        on_click=lambda: st.session_state.pop("_trial_level_cache", None),
    )

    # Per-chip colour: any dataset's condition chips can be highlighted.
    # `#EEF2F7` must match `tabs._CHIP_NEUTRAL_BG`: a chip at it has no
    # override. The ✕ beside a highlighted chip puts it back there, so
    # nobody has to pick that exact gray by hand.
    _neutral = "#EEF2F7"
    shown_now = st.session_state["trial_chip_fields"]
    if shown_now:
        host.caption("Field colors: an optional highlight for each shown field.")
        colors = dict(st.session_state.get("trial_chip_colors") or {})
        generations = dict(st.session_state.get("_trial_chip_color_gen") or {})

        def _reset_to_gray(field: str) -> None:
            # A fresh key gives the field a new picker, drawn at the default
            # gray, which the loop below reads as "no highlight". Writing the
            # old key would not hold: the picker sits in a popover, and the
            # browser would send its old color back.
            stored = dict(st.session_state.get("trial_chip_colors") or {})
            stored.pop(field, None)
            st.session_state["trial_chip_colors"] = stored
            gens = dict(st.session_state.get("_trial_chip_color_gen") or {})
            gens[field] = gens.get(field, 0) + 1
            st.session_state["_trial_chip_color_gen"] = gens

        for key in shown_now:
            label_col, swatch_col, clear_col = host.columns(
                [3, 1, 1], vertical_alignment="center"
            )
            label_col.caption(key_to_label[key])
            generation = generations.get(key, 0)
            widget_key = f"trial_chip_color_{key}" + (
                f"_{generation}" if generation else ""
            )
            # The stored color is the picker's value on every run, never only
            # the first. The menu's pickers mount in the browser only when it
            # opens, and one the browser has not shown yet mounts at the value
            # sent as its default and sends that back on the next rerun.
            # Without `value=`, that default is Streamlit's black. Nothing
            # writes this key, so the value never meets a Session State write.
            picked = swatch_col.color_picker(
                key_to_label[key],
                value=colors.get(key) or _neutral,
                key=widget_key,
                label_visibility="collapsed",
                help="Highlight this field in a color.",
            )
            if picked.lower() == _neutral.lower():
                colors.pop(key, None)
            else:
                colors[key] = picked
            clear_col.button(
                spoken(f"Reset the color of {key_to_label[key]}"),
                icon=ICONS["close"],
                key=f"trial_chip_color_clear_{key}",
                help="Back to the default gray.",
                disabled=key not in colors,
                on_click=_reset_to_gray,
                args=(key,),
            )
        st.session_state["trial_chip_colors"] = colors


def _seed_filter_widget(
    key: str, options: list[Any], *, prefix: str, all_means_any: bool = True
) -> None:
    """Show an unrestricted category as empty, including a restored full list.

    Tags are different. Selecting all tags under "With any of these tags" still
    excludes untagged trials. Excluding all tags keeps only those trials.
    """
    state = st.session_state
    if key in state:
        drop_stale_multi(key, options)
    if key not in state:
        mirror = state.get(f"{prefix}_trial_filters_raw", {})
        allowed = set(options)
        state[key] = [v for v in mirror.get(key, ()) if v in allowed]
    chosen = state[key]
    if (
        all_means_any
        and chosen
        and len(chosen) >= len(options)
        and len(set(chosen)) == len(options)
    ):
        state[key] = []


def _seed_range_widget(col: str, lo: float, hi: float, *, prefix: str = "") -> None:
    """Pre-seed a range slider from the persistent mirror, clamped to the column.

    The range twin of :func:`_seed_filter_widget`, and it needs its own because
    the stored value is a *pair*, not a list of options to intersect. A stored
    range outside the current column's extent (a dataset switch, or a filter that
    shrank the pool) is clamped rather than dropped, so the slider never renders
    a value Streamlit would reject.

    The seeded pair keeps ``lo``/``hi``'s own type: Streamlit reads int-vs-float
    slider behaviour off the values, so seeding ``(0.0, 10.0)`` for an integer
    column would put it back on decimal steps.
    """
    cast = int if isinstance(lo, int) and isinstance(hi, int) else float
    key = _range_filter_key(col, prefix)

    def _clamped(pair: Sequence[float]) -> tuple[Any, ...]:
        return (
            cast(min(max(pair[0], lo), hi)),
            cast(min(max(pair[1], lo), hi)),
        )

    if key in st.session_state:
        stored = st.session_state[key]
        if isinstance(stored, (tuple, list)) and len(stored) == 2:
            st.session_state[key] = _clamped(stored)
            return
    mirror = st.session_state.get(f"{prefix}_trial_filters_raw", {})
    stored = mirror.get(key)
    if isinstance(stored, (tuple, list)) and len(stored) == 2:
        st.session_state[key] = _clamped(stored)
    else:
        st.session_state[key] = (lo, hi)


def _filter_fields_for(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    fields: Sequence[str] | None = None,
    *,
    prefix: str = "",
) -> Sequence[str]:
    """Trial-level condition columns to offer as filters (wizard-chosen for an
    upload, else the built-in defaults present in the data)."""
    filter_fields = (
        fields
        if fields is not None or prefix
        else st.session_state.get("wizard_filter_fields")
    )
    if filter_fields is None:
        filter_fields = [
            c
            for c in DEFAULT_FILTER_FIELDS
            if c in words.columns or c in fixations.columns
        ]
    return cast("Sequence[str]", filter_fields)


def cached_trial_level_columns(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> set[Any]:
    """Keep the classifications of both active datasets across reruns."""
    key = (frame_fingerprint(words), frame_fingerprint(fixations))
    cache = st.session_state.setdefault("_trial_level_cache", {})
    if key not in cache:
        if len(cache) >= 4:
            cache.pop(next(iter(cache)))
        cache[key] = _trial_level_columns(words, fixations)
    return cache[key]


def _range_filter_key(col: str, prefix: str = "") -> str:
    """Session key of ``col``'s range slider (prefix-scoped).

    Under the ``filter_`` prefix on purpose: that is what gets it swept by
    *✕ Clear all filters* and kept out of compare-mode B's namespace for free.
    """
    return f"{prefix}filter_{col}_range"


#: The stem a range filter's *Keep unknown values* key carries after
#: ``filter_`` — see :func:`keep_unknown_key`.
_KEEP_UNKNOWN_STEM = "keepunknown_"


def keep_unknown_key(range_key: str) -> str:
    """Session key of the *Keep unknown values* choice beside a range filter.

    ``filter_score_range`` → ``filter_keepunknown_score_range``,
    ``cmpfilter_meta_age`` → ``cmpfilter_keepunknown_meta_age``. Under the
    filter layer's own ``…filter_`` prefix, so *✕ Clear all filters*, the
    ``_trial_filters_raw`` mirror and compare-mode B's namespace treat it as
    one more filter key without being taught about it. A plain session key:
    trial filters travel in no share link or settings file, so it is not a
    wire key either. ``True`` (or absent) keeps the records with no value —
    the default; ``False`` leaves them out.
    """
    head, sep, rest = range_key.partition("filter_")
    if not sep or rest.startswith(_KEEP_UNKNOWN_STEM):
        return range_key
    return f"{head}filter_{_KEEP_UNKNOWN_STEM}{rest}"


def _keeps_unknown(range_key: str, prefix: str = "") -> bool:
    """The *Keep unknown values* choice for ``range_key``, mirror as fallback."""
    key = keep_unknown_key(range_key)
    if key in st.session_state:
        return st.session_state[key] is not False
    mirror = st.session_state.get(f"{prefix}_trial_filters_raw") or {}
    return mirror.get(key, True) is not False


def _render_keep_unknown(
    panel: _FilterPanel, range_key: str, *, unknown: int, noun: str
) -> None:
    """The *Keep unknown values* checkbox under a range, and what it does.

    Drawn only when some record has no value — with none, there is nothing to
    keep or leave out, and the stale choice is dropped so it cannot narrow a
    pool where it means nothing. The caption names how many records it
    concerns, in the unit the filter keeps or drops.
    """
    host, prefix = panel.host, panel.prefix
    key = keep_unknown_key(range_key)
    if unknown <= 0:
        st.session_state.pop(key, None)
        return
    if key not in st.session_state:
        mirror = st.session_state.get(f"{prefix}_trial_filters_raw") or {}
        st.session_state[key] = mirror.get(key, True) is not False
    current_form().field(
        "checkbox",
        "Keep unknown values",
        host=host,
        editor=_filter_editor(prefix),
        key=key,
        on_change=panel.on_change,
        help=f"On: {noun}s with no value are kept whatever the range. "
        f"Off: only {noun}s with a value in the range are kept.",
    )
    plural = f"{unknown:,} {noun}{'s' if unknown != 1 else ''}"
    one = unknown == 1
    verb = "has" if one else "have"
    if st.session_state[key]:
        fate = "and is kept" if one else "and are kept"
    else:
        fate = "and is left out" if one else "and are left out"
    host.caption(f"{plural} {verb} no value {fate}.")


def _render_fixed_value(
    host: DeltaGenerator, label: str, value: float, noun: str
) -> None:
    """A numeric field with one value: shown as that value, not a slider.

    Streamlit refuses a slider whose ends are equal, and there is no range to
    pick anyway.
    """
    host.caption(f"**{label}**: {value:,.10g} for every {noun} that has a value.")


def _numeric_filter_fields(
    words: pd.DataFrame, fixations: pd.DataFrame, offered: Sequence[str] | None = None
) -> dict[str, tuple[Any, ...]]:
    """Which of the offered filter fields render as a *range*, and over what.

    Maps column → ``(frame, lo, hi)``. The set of columns the panel offers does
    **not** grow — this only auto-detects the *dtype* of what
    ``_filter_fields_for`` already returns, so a numeric one renders as a
    two-ended slider instead of a multiselect with one option per distinct float.
    That also bounds the panel's size: a range takes the row the field had anyway.

    A range compares one value per reading. A column that varies within a
    reading (fixation duration, word surprisal) has no single value to compare.
    At least two distinct finite values are needed to choose a range.
    """
    trial_level = cached_trial_level_columns(words, fixations)
    fields: dict[str, tuple[Any, ...]] = {}
    for col in _filter_fields_for(words, fixations, offered):
        if col not in trial_level:
            continue
        frame = words if col in words.columns else fixations
        if col not in frame.columns or pd.api.types.is_bool_dtype(frame[col]):
            continue
        if not pd.api.types.is_numeric_dtype(frame[col]):
            continue
        bounds = numeric_column_bounds(
            frame, col, cache_key=(frame_fingerprint(frame), col)
        )
        if bounds is None:
            continue
        lo, hi, _distinct = bounds
        fields[col] = (frame, lo, hi)
    return fields


def metadata_filter_key(name: str, prefix: str = "", grain: str = "participant") -> str:
    """Session key of a metadata filter, for one grain's field.

    Under the ``filter_`` prefix like every other trial filter, which is what
    gets it swept by *✕ Clear all filters*, mirrored into
    ``_trial_filters_raw``, and kept out of compare-mode B's namespace — all
    for free, rather than by teaching each of those about a new field kind.
    Each grain has its own stem (``filter_meta_``, ``filter_trialmeta_``,
    ``filter_textmeta_``): two tables may legitimately register the *same*
    column name at different grains (a ``session`` column describing readers
    and one describing trials), and a shared stem would collide them onto one
    widget.
    """
    return f"{prefix}{_METADATA_FILTER_STEM[grain]}{name}"


def metadata_fields(grain: str, prefix: str = "") -> tuple[Any, ...]:
    """The fields of the ``grain`` table the filters under ``prefix`` read, or
    ``()`` when there is none: scanpath B's (``cmp``) can come from another
    dataset."""
    from scanpath_studio.dataio import metadata as md

    attached = md.active(md.Grain(grain), prefix)
    return attached.fields if attached is not None else ()


def _render_metadata_range(
    panel: _FilterPanel, field: MetadataField, key: str, summary: tuple[Any, ...]
) -> None:
    """One numeric metadata field's filter, at any of the three grains.

    A slider over the loaded records' values, then *Keep unknown values* when
    some record has none. A field with one value has no range to slide —
    Streamlit refuses a slider whose ends are equal, and the error would stop
    the whole Scanpath view (a one-row trial table, say) — so it is shown as
    that value, and its unknowns choice is the only narrowing it offers.
    ``summary`` is the field's ``(extent, unknown count)``
    (:func:`_metadata_numeric_summary`).
    """
    host, prefix = panel.host, panel.prefix
    extent, unknown = summary
    noun = str(field.grain)
    if extent is None:
        st.session_state.pop(keep_unknown_key(key), None)
        return
    low, high = extent
    if low < high:
        _seed_range_bounds(key, low, high, prefix=prefix)
        _filter_editor(prefix).draw(
            host.slider,
            field.label,
            min_value=low,
            max_value=high,
            key=key,
            on_change=panel.on_change,
            help=f"From your {noun} table ({field.source}). Keep only {noun}s "
            "whose value is in this range.",
        )
    else:
        _render_fixed_value(host, field.label, low, noun)
    _render_keep_unknown(panel, key, unknown=unknown, noun=noun)


def _metadata_range_narrowing(
    attached: MetadataTable, field: MetadataField, key: str, prefix: str
) -> tuple[tuple[float, float], bool] | None:
    """``(range, keep_unknown)`` one numeric metadata field narrows by, or
    ``None`` when it does not narrow.

    It narrows when its slider is off full extent, or when *Keep unknown
    values* is off — then even the full extent (or a constant field's one
    value) leaves out the records with no value.
    """
    extent = _metadata_numeric_summary(attached)[field.name][0]
    if extent is None:
        return None
    keep = _keeps_unknown(key, prefix)
    chosen = st.session_state.get(key)
    if (
        extent[0] < extent[1]
        and isinstance(chosen, (tuple, list))
        and len(chosen) == 2
        and tuple(chosen) != extent
    ):
        return (float(chosen[0]), float(chosen[1])), keep
    if not keep:
        return cast("tuple[float, float]", extent), keep
    return None


def _render_metadata_filters(
    panel: _FilterPanel,
    grain: str,
    frames: tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame | None] | None = None,
) -> None:
    """One control per registered field of ``grain``'s table.

    A reader or text attribute narrows by **reader** or **text**, so these do
    not need the field to exist on the words/fixations frames —
    `_compute_trial_filters` resolves the selection to a set of ids: readers
    it intersects with the participant picker, texts it turns into their
    readings. That is the whole reason a table never has to be broadcast. A trial
    attribute already *is* the grain the pool is keyed on, so its selection
    resolves straight to ``(participant_id, trial_id)`` keys.

    ``frames`` — the ``(words, fixations, raw_gaze)`` of the loaded pool —
    make a trial table's *Keep unknown values* caption count readings; without
    them the count is of the table's own keys.
    """
    from scanpath_studio.dataio import metadata as md

    host, prefix = panel.host, panel.prefix
    grain = md.Grain(grain)
    attached = md.active(grain, prefix)
    if attached is None or not attached.fields:
        return
    keys = pool_key = None
    if grain is md.Grain.TRIAL and frames is not None:

        def keys() -> frozenset[Any]:
            return metadata_reading_keys(*frames)

        pool_key = tuple(frame_fingerprint(f) for f in frames)
    host.markdown(f"**By {grain}**")
    for field in attached.fields:
        key = metadata_filter_key(field.name, prefix, grain)
        if field.is_numeric:
            _render_metadata_range(
                panel,
                field,
                key,
                _metadata_numeric_summary(attached, keys, pool_key)[field.name],
            )
            continue
        options = md.options_for(attached, field.name)
        if len(options) <= 1:
            continue
        _seed_filter_widget(key, options, prefix=prefix)
        current_form().field(
            "multiselect",
            field.label,
            host=host,
            editor=_filter_editor(prefix),
            vocabulary=tuple(options),
            options=options,
            placeholder="All values",
            key=key,
            on_change=panel.on_change,
            help=f"From your {grain} table ({field.source}).",
        )


def _metadata_narrowing(
    grain: str,
    prefix: str,
    recipe: dict[str, Any],
    keys: Callable[[], frozenset[tuple[str, str]]] | None = None,
) -> tuple[set[Any] | None, tuple[str, ...]]:
    """``(ids | None, widget keys)`` for ``grain``'s active metadata filters.

    The ids are reader ids, text ids, or ``(participant_id, trial_id)`` keys —
    as the grain names its records. ``None`` means no constraint; an **empty
    set** means a constraint nothing satisfies. The widget keys are the ones
    that produced it, so the per-filter clear can reset the right controls.
    ``keys`` returns the loaded pool's ``(participant_id, trial_id)`` pairs for
    a trial table, called only when one is attached: it scans every frame, and
    this runs on every rerun. A narrowing filter's predicates land in
    ``recipe`` under the grain's name.
    """
    from scanpath_studio.dataio import metadata as md

    grain = md.Grain(grain)
    attached = md.active(grain, prefix)
    if attached is None or not attached.fields:
        return None, ()
    selections: dict[str, list[Any]] = {}
    ranges: dict[str, tuple[Any, ...]] = {}
    keep_unknown: dict[str, bool] = {}
    widget_keys: list[str] = []
    for field in attached.fields:
        key = metadata_filter_key(field.name, prefix, grain)
        chosen = st.session_state.get(key)
        if field.is_numeric:
            narrowing = _metadata_range_narrowing(attached, field, key, prefix)
            if narrowing is not None:
                ranges[field.name], keep_unknown[field.name] = narrowing
                widget_keys.append(key)
            continue
        options = md.options_for(attached, field.name)
        if chosen and len(chosen) < len(options):
            selections[field.name] = list(chosen)
            widget_keys.append(key)
    if widget_keys:
        recipe[str(grain)] = {
            "values": selections,
            "ranges": ranges,
            "keep_unknown": keep_unknown,
            **_recipe_id_columns(attached),
        }
    return (
        md.matching(
            attached,
            selections,
            ranges,
            keys=keys() if keys is not None else None,
            keep_unknown=keep_unknown,
        ),
        tuple(widget_keys),
    )


def _recipe_id_columns(attached: MetadataTable) -> dict[str, Any]:
    """The id columns an analysis recipe names a metadata table's join by: one
    participant column; the trial or text table's mapping, and the trial
    table's reader column."""
    from scanpath_studio.dataio import metadata as md

    if attached.grain is md.Grain.PARTICIPANT:
        return {"id_column": attached.id_column}
    ids = {"id_column": list(attached.id_columns) or attached.id_column}
    if attached.grain is md.Grain.TRIAL:
        ids["participant_column"] = attached.participant_column
    return ids


def _seed_range_bounds(key: str, low: float, high: float, *, prefix: str) -> None:
    """``_seed_range_widget`` for a key that is not derived from a column name."""

    def _clamped(pair: Sequence[float]) -> tuple[Any, ...]:
        return (min(max(pair[0], low), high), min(max(pair[1], low), high))

    if key in st.session_state:
        stored = st.session_state[key]
        if isinstance(stored, (tuple, list)) and len(stored) == 2:
            st.session_state[key] = _clamped(stored)
            return
    mirror = st.session_state.get(f"{prefix}_trial_filters_raw", {})
    stored = mirror.get(key)
    if isinstance(stored, (tuple, list)) and len(stored) == 2:
        st.session_state[key] = _clamped(stored)
    else:
        st.session_state[key] = (low, high)


def metadata_readings(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Recording identities for these frames, shared by metadata filters and tables."""
    from ..dataio import metadata as md
    from ..dataio.data import frame_cache

    frames = (fixations, words, raw_gaze)
    return frame_cache(
        "metadata_readings"
        if raw_gaze is not None
        else "metadata_readings_without_samples",
        tuple(frame_fingerprint(f) for f in frames),
        lambda: md.recording_keys(*frames),
        keep=2,
    )


def metadata_reading_keys(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame | None = None,
) -> frozenset[Any]:
    """The ``(participant_id, trial_id)`` pairs of :func:`metadata_readings` —
    the pool a trial table's filters resolve against, on every rerun."""
    from ..dataio import metadata as md
    from ..dataio.data import frame_cache

    frames = (fixations, words, raw_gaze)
    return frame_cache(
        "metadata_reading_keys",
        tuple(frame_fingerprint(f) for f in frames),
        lambda: frozenset(md.trial_keys(metadata_readings(words, fixations, raw_gaze))),
        keep=2,
    )


def _metadata_numeric_summary(
    attached: MetadataTable,
    keys: Callable[[], Iterable[Any]] | None = None,
    pool_key: Hashable | None = None,
) -> dict[str, Any]:
    """``{field: (extent, unknown count)}`` for an attached metadata table's
    numeric fields — what each range filter is drawn and narrowed from.

    Cached on the table's content (its frame's fingerprint and its join report)
    and, when ``keys`` counts unknowns over the loaded pool, on ``pool_key``:
    the filter panel draws on every rerun, and these are several Python passes
    over the table and the pool per numeric field each time. ``keys`` without a
    ``pool_key`` is called every time, and the pool it returns is the key.
    """
    from scanpath_studio.dataio.data import frame_fingerprint

    names = tuple(f.name for f in attached.fields if f.is_numeric)
    table_key = (
        str(attached.grain),
        frame_fingerprint(attached.frame),
        hash(attached.report),
        names,
    )
    if keys is not None and pool_key is None:
        loaded = frozenset(keys())
        keys, pool_key = (lambda: loaded), loaded
    return _c_metadata_numeric_summary(attached, table_key, keys, pool_key)


@st.cache_data(show_spinner=False, max_entries=16)
def _c_metadata_numeric_summary(
    _attached: MetadataTable,
    table_key: tuple[Any, ...],
    _keys: Callable[[], Iterable[Any]] | None,
    pool_key: Hashable | None,  # noqa: ARG001 — the cache key
) -> dict[str, Any]:
    from scanpath_studio.dataio import metadata as md

    loaded = _keys() if _keys is not None else None
    return {
        name: (
            md.numeric_extent(_attached, name),
            md.unknown_count(_attached, name, loaded),
        )
        for name in table_key[-1]
    }


def _compute_trial_filters(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame | None = None,
    *,
    prefix: str = "",
    fields: Sequence[str] | None = None,
) -> tf.TrialFilters:
    """Derive the filters in force from the live filter-widget values.

    Reads the widget keys (filter_participants / filter_<col> / filter_favorites /
    filter_req_tags / filter_exc_tags) — which Streamlit has already updated on the
    rerun the user changed a filter — so the filter applies on the SAME run. The
    on_change callbacks in ``render_trial_filters`` call this *before* the rerun;
    it also runs at the end of that function for no-change runs. Only narrowing
    selections become filters, in the panel's order.
    """
    # The metadata tables' predicates by grain, for the analysis recipe.
    tables: dict[str, dict[str, object]] = {}
    text_field, text_frame = text_field_and_frame(words, fixations)
    filters = tf.TrialFilters(
        (
            *_participant_filters(words, fixations, raw_gaze, prefix, tables),
            *_text_filters(text_field, text_frame, prefix),
            *_condition_filters(
                words,
                fixations,
                prefix,
                _filter_fields_for(words, fixations, fields, prefix=prefix),
            ),
            *_reading_filters(words, fixations, raw_gaze, prefix, tables),
            *_annotation_filters(prefix),
        )
    )
    if prefix or not filters.filters:
        return filters
    return replace(
        filters, recipe=_recipe_selection(filters, tables, text_field, words, fixations)
    )


def _participant_filters(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame | None,
    prefix: str,
    tables: dict[str, dict[str, object]],
) -> Iterator[tf.Filter]:
    """The participant picker's readers, narrowed by the participant metadata
    table.

    A participant-grain metadata constraint *is* a participant constraint, so
    it is part of the same filter rather than a kind every consumer would have
    to learn. Intersection, not replacement: an explicit reader pick still wins
    over the table. Its widget keys go with the picker's, so clearing the filter
    resets the controls that actually caused it.
    """
    from ..dataio import metadata as md

    options = _participant_options(
        words,
        fixations,
        cache_key=(frame_fingerprint(words), frame_fingerprint(fixations)),
    )
    sel = st.session_state.get(f"{prefix}filter_participants")
    picked = (
        tuple(sel) if len(options) > 1 and sel and len(sel) < len(options) else None
    )
    by_table, table_keys = _metadata_narrowing("participant", prefix, tables)
    readers = picked
    if by_table is not None:
        keep = by_table if picked is None else by_table & {str(p) for p in picked}
        # In the dataset's own participant order, so the selector list doesn't
        # reshuffle when a metadata filter changes. May legitimately be
        # **empty**: an impossible combination narrows to no reader, which
        # `data.filter_trials` tells apart from "no constraint".
        readers = tuple(
            p
            for p in md.participant_ids(metadata_readings(words, fixations, raw_gaze))
            if p in keep
        )
    if readers is not None:
        keys = (f"{prefix}filter_participants", *table_keys)
        yield tf.Participants(readers, keys, picked, by_metadata=by_table is not None)


def _text_filters(
    text_field: str | None, text_frame: pd.DataFrame, prefix: str
) -> Iterator[tf.Filter]:
    """The "Narrow by → Text" picker, a membership on the text column. The text
    id isn't in the condition list, so it is read here."""
    if text_field is None:
        return
    values = _column_unique_strs(
        text_frame, text_field, cache_key=(frame_fingerprint(text_frame), text_field)
    )
    key = f"{prefix}filter_text_id"
    sel = st.session_state.get(key)
    if sel and len(values) > 1 and len(sel) < len(values):
        yield tf.Membership(text_field, frozenset(sel), (key,))


def _condition_filters(
    words: pd.DataFrame, fixations: pd.DataFrame, prefix: str, fields: Sequence[str]
) -> Iterator[tf.Filter]:
    """The condition filters that narrow, in the panel's order: a `Range` per
    numeric trial-level column, then a `Membership` per categorical or boolean
    one."""
    # A slider still at full extent is "no filter" and contributes nothing.
    # With *Keep unknown values* off, even the full extent narrows: it leaves
    # out the trials with no value.
    numeric_fields = _numeric_filter_fields(words, fixations, fields)
    for col, (_frame, lo, hi) in numeric_fields.items():
        key = _range_filter_key(col, prefix)
        chosen = st.session_state.get(key)
        keep = _keeps_unknown(key, prefix)
        if isinstance(chosen, (tuple, list)) and len(chosen) == 2:
            sel_lo, sel_hi = float(chosen[0]), float(chosen[1])
        else:
            sel_lo, sel_hi = float(lo), float(hi)
        if not (sel_lo <= lo and sel_hi >= hi and keep):
            yield tf.Range(col, sel_lo, sel_hi, keep, (key,))
    for col in fields:
        frame = words if col in words.columns else fixations
        if col in numeric_fields or col not in frame.columns:
            continue
        key = f"{prefix}filter_{col}"
        if pd.api.types.is_bool_dtype(frame[col]):
            allowed = _bool_filter_narrowing(
                _BoolChoice(col, *_bool_labels(col), key), frame
            )
        else:
            values = _column_unique_strs(
                frame, col, cache_key=(frame_fingerprint(frame), col)
            )
            sel = st.session_state.get(key)
            allowed = (
                sel if sel and len(values) > 1 and len(sel) < len(values) else None
            )
        if allowed is not None:
            yield tf.Membership(col, frozenset(allowed), (key,))


def _reading_filters(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame | None,
    prefix: str,
    tables: dict[str, dict[str, object]],
) -> Iterator[tf.Filter]:
    """The readings the trial and text metadata tables keep, as one filter.

    A trial-grain narrowing already is ``(participant_id, trial_id)`` keys, so
    it narrows readings, not readers (a reader may be kept for one trial and
    dropped for another) nor a column of the frames. It is resolved against the
    loaded pool, so a trial-id-keyed table expands to every reading of that
    trial and a numeric range keeps the trials the table never mentions (the
    range filters' rule, one grain down). A text-grain narrowing keeps the
    readings of the texts it allows.
    """
    from ..dataio import metadata as md

    by_trial, trial_widgets = _metadata_narrowing(
        "trial",
        prefix,
        tables,
        lambda: metadata_reading_keys(words, fixations, raw_gaze),
    )
    by_text, text_widgets = _metadata_narrowing("text", prefix, tables)
    readings = by_trial
    if by_text is not None:
        allowed = md.readings_for_texts(
            metadata_readings(words, fixations, raw_gaze), by_text
        )
        if (
            not prefix
            and raw_gaze is not None
            and not raw_gaze.empty
            and not words.empty
        ):
            # A recipe needs the samples if one of its original readings
            # would enter or leave the selection without their text IDs.
            primary = metadata_readings(words, fixations)
            if allowed.intersection(md.trial_keys(primary)) != md.readings_for_texts(
                primary, by_text
            ):
                tables["text"]["requires_raw_gaze"] = True
        readings = allowed if by_trial is None else by_trial & allowed
    if readings is not None:
        grains = tuple(
            grain
            for grain, widgets in (("trial", trial_widgets), ("text", text_widgets))
            if widgets
        )
        yield tf.Readings(frozenset(readings), grains, (*text_widgets, *trial_widgets))


def _annotation_filters(prefix: str) -> Iterator[tf.Filter]:
    ss = st.session_state
    if ss.get(f"{prefix}filter_favorites", False):
        yield tf.Annotation("favorites_only", (), (f"{prefix}filter_favorites",))
    if tags := tuple(ss.get(f"{prefix}filter_req_tags") or ()):
        yield tf.Annotation("required_tags", tags, (f"{prefix}filter_req_tags",))
    if tags := tuple(ss.get(f"{prefix}filter_exc_tags") or ()):
        yield tf.Annotation("excluded_tags", tags, (f"{prefix}filter_exc_tags",))


def _recipe_selection(
    filters: tf.TrialFilters,
    tables: dict[str, dict[str, object]],
    text_field: str | None,
    words: pd.DataFrame,
    fixations: pd.DataFrame,
) -> dict[str, object]:
    """The main pool's filters as an analysis recipe's ``selection``: what
    `analysis_recipe` replays to select the same readings from the tables."""
    _, conditions, ranges, drop_unknown = filters.select_params()
    columns = set(conditions) | set(ranges)
    if "text" in tables:
        tables["text"]["column"] = text_field
        if text_field:
            columns.add(text_field)
    return {
        "participants": next(
            (f.picked for f in filters.filters if isinstance(f, tf.Participants)), None
        ),
        "conditions": conditions,
        "ranges": ranges,
        "drop_unknown": drop_unknown,
        "metadata": tables,
        "word_fields": sorted(columns.intersection(words.columns))
        if not words.empty
        else [],
        "fixation_fields": sorted(columns.intersection(fixations.columns))
        if not fixations.empty
        else [],
        "annotations": filters.annotations,
    }


def text_field_and_frame(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> tuple[str | None, pd.DataFrame]:
    """The text/passage id column to narrow by + the frame it lives on (prefer
    fixations, where trials live). ``(None, fixations)`` when no text column.

    The fixations' only when they name texts (`data.text_column`): when their
    ``text_id`` is only the trial-id fallback and the Words table maps a real
    Text ID, the filter is decided from the table with real texts
    (`data.select_trials`), so it offers those.
    """
    for frame in (fixations, words):
        if (field := text_column(frame)) is not None:
            return field, frame
    return None, fixations


class NarrowBy(TypedDict, total=False):
    """The keywords of :func:`render_narrow_by` after the frames."""

    #: The pool the filters narrow: ``""`` for scanpath A, ``"cmp"`` for B,
    #: ``"cmp2"`` / ``"cmp3"`` for C and D.
    prefix: str
    fields: Sequence[str] | None
    #: Where the Text and the Participant pickers draw; inline by default.
    text_host: DeltaGenerator | None
    part_host: DeltaGenerator | None


def render_narrow_by(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame | None = None,
    **where: Unpack[NarrowBy],
) -> None:
    """Inline **Narrow by** multiselects — Text + Participant — that narrow the
    trial pool feeding the picker. They write the same ``filter_*`` keys the
    "More" popover uses and
    recompute via ``_compute_trial_filters``, so narrowing applies the same run.
    Start empty = no narrowing; pick values to narrow."""
    check_keywords(where, NarrowBy, (), "render_narrow_by")
    prefix = where.get("prefix", "")
    fields = _filter_fields_for(words, fixations, where.get("fields"), prefix=prefix)
    text_host, part_host = where.get("text_host"), where.get("part_host")

    def _apply() -> None:
        st.session_state[f"{prefix}_trial_filters"] = _compute_trial_filters(
            words, fixations, raw_gaze, prefix=prefix, fields=fields
        )

    th = text_host if text_host is not None else st
    ph = part_host if part_host is not None else st

    text_field, text_frame = text_field_and_frame(words, fixations)
    if text_field is not None:
        text_vals = _column_unique_strs(
            text_frame,
            text_field,
            cache_key=(frame_fingerprint(text_frame), text_field),
        )
        if len(text_vals) > 1:
            _seed_filter_widget(f"{prefix}filter_text_id", text_vals, prefix=prefix)
            _filter_editor(prefix).draw(
                th.multiselect,
                "Text",
                options=text_vals,
                vocabulary=tuple(text_vals),
                key=f"{prefix}filter_text_id",
                on_change=_apply,
                placeholder="All texts",
                label_visibility="collapsed",
            )

    parts = _participant_options(
        words,
        fixations,
        cache_key=(frame_fingerprint(words), frame_fingerprint(fixations)),
    )
    if len(parts) > 1:
        _seed_filter_widget(f"{prefix}filter_participants", parts, prefix=prefix)
        _filter_editor(prefix).draw(
            ph.multiselect,
            "Participant",
            options=parts,
            vocabulary=tuple(parts),
            key=f"{prefix}filter_participants",
            on_change=_apply,
            placeholder="All participants",
            label_visibility="collapsed",
        )


def trial_filter_labels(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    numeric_fields: dict[str, Any] | None = None,
    *,
    names: cn.ColumnNames | None = None,
    fields: Sequence[str] | None = None,
) -> dict[str, str]:
    """``{column: title}`` for the trial-filter panel's data-column filters.

    A filter is titled by the dataset's own name for its column
    (``names``, the open dataset's map by default; Compare's B passes its own).
    One label namespace across the range sliders and the multiselects,
    so two filters over different columns never share a title — the ✏️ chip
    editor's rule (`unique_field_labels`).
    """
    if numeric_fields is None:
        numeric_fields = _numeric_filter_fields(words, fixations, fields)
    if names is None:
        names = rail_column_names()
    columns = [
        *numeric_fields,
        *(
            c
            for c in _filter_fields_for(words, fixations, fields)
            if c not in numeric_fields
        ),
    ]
    return unique_field_labels(columns, names.field_label)


class TrialFilterPanel(TypedDict, total=False):
    """The keywords of :func:`render_trial_filters` after the frames."""

    host: Required[DeltaGenerator]
    #: The pool the filters narrow: ``""`` for scanpath A, ``"cmp"`` for B,
    #: ``"cmp2"`` / ``"cmp3"`` for C and D.
    prefix: str
    fields: Sequence[str] | None
    #: Whose column names title the filters; the open dataset's by default.
    names: cn.ColumnNames | None


def render_trial_filters(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame | None = None,
    **where: Unpack[TrialFilterPanel],
) -> tf.TrialFilters:
    """Render the trial-filter controls into ``host`` and persist the selections.

    Lets the user narrow the trial pool by participant and by categorical
    condition (Hunting/Gathering, difficulty, first/repeated reading,
    correctness) plus annotation state (favorites / tags). Renders into ``host``
    — e.g. the trial picker's 🔎 funnel popover. The narrowing result is
    derived by ``_compute_trial_filters`` and stashed in session_state
    (`_trial_filters`); each widget's ``on_change`` recomputes it *before* the
    rerun so ``main()``'s ``read_trial_filters`` applies the change on the same
    run. The persisted value also survives runs where this panel isn't rendered
    (a non-Scanpath view on the top nav).
    ``host`` is required, with no default: the app draws no sidebar or other
    fallback container, so a forgotten host would put the panel where nobody
    sees it.
    """
    check_keywords(where, TrialFilterPanel, ("host",), "render_trial_filters")
    prefix = where.get("prefix", "")
    fields = _filter_fields_for(words, fixations, where.get("fields"), prefix=prefix)
    names = where.get("names")

    def _apply() -> None:
        st.session_state[f"{prefix}_trial_filters"] = _compute_trial_filters(
            words, fixations, raw_gaze, prefix=prefix, fields=fields
        )

    panel = _FilterPanel(where["host"], prefix, _apply)
    # Text + Participant narrowing lives in the inline "Narrow by" row
    # (``render_narrow_by``); this popover holds the condition + annotation filters.
    #
    # A numeric trial-level column gets a two-ended range slider instead
    # of a multiselect over its distinct floats. Rendered first, as extra rows
    # among the categorical ones rather than in a section of their own.
    numeric_fields = _numeric_filter_fields(words, fixations, fields)
    labels = trial_filter_labels(
        words, fixations, numeric_fields, names=names, fields=fields
    )
    _draw_range_filters(panel, numeric_fields, labels, names)
    _draw_column_filters(panel, (words, fixations), numeric_fields, labels, names)
    for grain in ("participant", "trial", "text"):
        _render_metadata_filters(panel, grain, (words, fixations, raw_gaze))
    _draw_annotation_filters(panel)
    _mirror_filter_selections(prefix, fields, numeric_fields)
    result = _compute_trial_filters(
        words, fixations, raw_gaze, prefix=prefix, fields=fields
    )
    st.session_state[f"{prefix}_trial_filters"] = result
    return result


def _draw_range_filters(
    panel: _FilterPanel,
    numeric_fields: dict[str, tuple[Any, ...]],
    labels: dict[str, str],
    names: cn.ColumnNames | None,
) -> None:
    """A range slider per numeric trial-level column, each with its unknowns."""
    host, prefix = panel.host, panel.prefix
    for col, (frame, lo, hi) in numeric_fields.items():
        label = labels[col]
        _seed_range_widget(col, lo, hi, prefix=prefix)
        _filter_editor(prefix).draw(
            host.slider,
            label,
            min_value=lo,
            max_value=hi,
            key=_range_filter_key(col, prefix),
            on_change=panel.on_change,
            help=" ".join(
                filter(
                    None,
                    (
                        field_help(col, names),
                        "Keep only trials whose value is in this range.",
                    ),
                )
            ),
        )
        # Say how many trials have no value and what happens to them, or the
        # kept-anyway trials look like the range isn't working.
        _render_keep_unknown(
            panel,
            _range_filter_key(col, prefix),
            unknown=_trials_missing_column(
                frame, col, cache_key=(frame_fingerprint(frame), col)
            ),
            noun="trial",
        )


def _draw_column_filters(
    panel: _FilterPanel,
    frames: tuple[pd.DataFrame, pd.DataFrame],
    numeric_fields: dict[str, tuple[Any, ...]],
    labels: dict[str, str],
    names: cn.ColumnNames | None,
) -> None:
    """A multiselect per categorical trial-level column (Yes / No for a
    boolean one)."""
    words, fixations = frames
    host, prefix = panel.host, panel.prefix
    for col, label in labels.items():
        if col in numeric_fields:
            continue
        frame = words if col in words.columns else fixations
        if col not in frame.columns:
            continue
        if pd.api.types.is_bool_dtype(frame[col]):
            _bool_metadata_filter(
                panel,
                _BoolChoice(col, *_bool_labels(col), f"{prefix}filter_{col}"),
                frame,
                label,
                help=field_help(col, names),
            )
            continue
        values = _column_unique_strs(
            frame, col, cache_key=(frame_fingerprint(frame), col)
        )
        if len(values) > 1:
            _seed_filter_widget(f"{prefix}filter_{col}", values, prefix=prefix)
            current_form().field(
                "multiselect",
                label,
                host=host,
                editor=_filter_editor(prefix),
                vocabulary=tuple(values),
                options=values,
                placeholder="All values",
                key=f"{prefix}filter_{col}",
                on_change=panel.on_change,
                help=field_help(col, names) or None,
            )


def _draw_annotation_filters(panel: _FilterPanel) -> None:
    """*Starred trials only* and the tag pickers, then the panel's *Clear all*."""
    host, prefix = panel.host, panel.prefix
    # The annotation filters are trial level: they read the trial's own star
    # and tags, never a screen's (`annotations.select_keys`), so the picker
    # offers trial-level tags only and the panel says where screen ones are.
    host.markdown("**By trial annotation**")
    if f"{prefix}filter_favorites" not in st.session_state:
        st.session_state[f"{prefix}filter_favorites"] = bool(
            st.session_state.get(f"{prefix}_trial_filters_raw", {}).get(
                f"{prefix}filter_favorites", False
            )
        )
    current_form().field(
        "checkbox",
        f"{ICONS['favorite']} Starred trials only",
        host=host,
        editor=_filter_editor(prefix),
        key=f"{prefix}filter_favorites",
        on_change=panel.on_change,
        help="Keep trials starred as a whole trial. A star on a single screen "
        "does not count.",
    )
    # The tags of the dataset this pool comes from — compare mode's B
    # (the `cmp` prefix) may be another dataset, with tags of its own.
    tags = known_tags(prefix, trial_level=True)
    if tags:
        _seed_filter_widget(
            f"{prefix}filter_req_tags", tags, prefix=prefix, all_means_any=False
        )
        current_form().field(
            "multiselect",
            "With any of these tags",
            host=host,
            editor=_filter_editor(prefix),
            vocabulary=tuple(tags),
            options=tags,
            key=f"{prefix}filter_req_tags",
            on_change=panel.on_change,
            help="Keep trials whose whole-trial tags include any of these.",
        )
        _seed_filter_widget(
            f"{prefix}filter_exc_tags", tags, prefix=prefix, all_means_any=False
        )
        current_form().field(
            "multiselect",
            "Excluding tags",
            host=host,
            editor=_filter_editor(prefix),
            vocabulary=tuple(tags),
            options=tags,
            key=f"{prefix}filter_exc_tags",
            on_change=panel.on_change,
            help="Hide trials whose whole-trial tags include any of these, e.g. "
            "'To exclude'.",
        )
    if has_screen_annotations(prefix):
        host.caption(
            "These filters use whole-trial annotations. Find screen stars and notes in "
            f"{ICONS['view_data']} **Data Management → Annotations**."
        )

    # The filter reset has a permanent home at the foot of the panel that sets
    # the filters, so the escape hatch does not wait until you have filtered
    # yourself into nothing (the empty-result diagnostic panel has one too).
    host.divider()
    host.button(
        "✕ Clear all filters",
        key=f"{prefix}clear_all_filters_panel",
        on_click=clear_trial_filters,
        args=(prefix,),
        width="stretch",
        help="Reset every filter in this panel.",
    )


def _mirror_filter_selections(
    prefix: str,
    fields: Sequence[str],
    numeric_fields: dict[str, tuple[Any, ...]],
) -> None:
    """Snapshot these selections for per-dataset switching."""

    keys = (
        [
            f"{prefix}filter_participants",
            f"{prefix}filter_text_id",
            f"{prefix}filter_req_tags",
            f"{prefix}filter_exc_tags",
        ]
        + [f"{prefix}filter_{c}" for c in fields]
        + [_range_filter_key(c, prefix) for c in numeric_fields]
        # Mirrored like any other filter, so a metadata narrowing
        # survives a run where the popover didn't render.
        + [
            metadata_filter_key(f.name, prefix, grain)
            for grain in _METADATA_FILTER_STEM
            for f in metadata_fields(grain, prefix)
        ]
    )
    # Each range's *Keep unknown values* choice, for the same reason as the
    # range itself.
    keys += [keep_unknown_key(k) for k in keys]
    st.session_state[f"{prefix}_trial_filters_raw"] = {
        k: st.session_state[k] for k in keys if k in st.session_state
    }


#: The eyes the open dataset offers to choose from (`binocular_eyes` of its
#: fixations and samples as loaded), kept while the choice narrows the frames
#: the panel sees.
DATASET_EYES_KEY = "_dataset_eyes"
_EYE_LABELS = {BOTH_EYES: "Both", "L": "Left", "R": "Right"}


@st.cache_data(show_spinner=False, max_entries=8)
def _binocular_eyes_cached(
    _frame: pd.DataFrame,
    cache_key: Hashable,  # noqa: ARG001 — the cache key
) -> tuple[str, ...]:
    return binocular_eyes(_frame)


def apply_eye_choice(
    fixations: pd.DataFrame, raw_gaze: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The open dataset's fixations and samples of the eye the **Eye** filter
    chose, for every view; each table that names no such eye is kept whole.

    Records the eyes the dataset offers (`DATASET_EYES_KEY`) first, from the
    tables as loaded, so the filter stays on offer once it has narrowed them.
    A choice the dataset does not offer (another dataset's, or a link's) reads
    every eye."""
    offered: set[str] = set()
    for frame in (fixations, raw_gaze):
        if "eye" in frame.columns:
            offered |= set(
                _binocular_eyes_cached(frame, cache_key=frame_fingerprint(frame))
            )
    # Only the two eyes a link and a settings file can name; another code
    # (``B``, a number) stays under Both.
    offered &= {"L", "R"}
    st.session_state[DATASET_EYES_KEY] = tuple(sorted(offered))
    eye = st.session_state.get(SINGLE_EYE, BOTH_EYES)
    chosen = eye if eye in offered else None
    return (
        eye_rows_cached(fixations, chosen, slot="eye_rows_fixations"),
        eye_rows_cached(raw_gaze, chosen, slot="eye_rows_raw_gaze"),
    )


def dataset_eyes() -> tuple[str, ...]:
    """The eyes the open dataset's **Eye** filter offers: none unless some
    reading has rows of two eyes."""
    eyes = tuple(str(eye) for eye in st.session_state.get(DATASET_EYES_KEY) or ())
    return eyes if len(eyes) > 1 else ()


def chosen_eye() -> str | None:
    """The eye the **Eye** filter keeps of the open dataset, or ``None`` for
    every eye."""
    eye = st.session_state.get(SINGLE_EYE, BOTH_EYES)
    return str(eye) if eye in dataset_eyes() else None


def eye_chosen() -> bool:
    """Whether the **Eye** filter keeps one eye of the open dataset."""
    return chosen_eye() is not None


def eye_filter_item(eye: str) -> dict[str, Any]:
    """The **Eye** filter as one of the active filters (`active_filter_items`)."""
    return {"field": "Eye", "values": [_EYE_LABELS.get(eye, eye)]}


def render_eye_choice(host: DeltaGenerator) -> None:
    """The **Eye** filter, for a dataset with readings recorded with both eyes:
    every view reads the chosen eye's fixations and samples."""
    eyes = dataset_eyes()
    if not eyes:
        return
    options = (BOTH_EYES, *eyes)
    if st.session_state.get(SINGLE_EYE) not in options:
        # Unset (a fresh session) or a value no link writes: every eye.
        st.session_state[SINGLE_EYE] = BOTH_EYES
    edit_model(
        host.segmented_control,
        "Eye",
        options=options,
        format_func=lambda eye: _EYE_LABELS.get(eye, eye),
        key=SINGLE_EYE,
        required=True,
        help="These readings were recorded with both eyes. Choose one to read "
        "its fixations and samples of this dataset in every view, numbered 1, 2, … "
        "again. Both "
        "reads the two eyes as one sequence, in time order.",
    )
