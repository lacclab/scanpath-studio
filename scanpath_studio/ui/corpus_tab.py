"""The Corpus Analysis page: the filtered pool's readings compared across
texts, participants and groups.

Its destinations are the Overview (one summary per text or participant), Per
text (one text's words across its readers), Per sentence (behind the
experimental flag), Per participant (one reader beside the others) and Groups
(one group on its own, or two compared). Each view's table downloads as a tidy
CSV with a recipe beside it, recording the dataset, the trial filters, the pool
and the view's choices.

`app` draws the page through `render_corpus_analysis_tab`, under the pool bar
`analysis_pool.render_analysis_pool_bar` draws.
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import html
import json
from collections.abc import (
    Callable,
    Generator,
    Hashable,
    Iterable,
    Mapping,
    Sequence,
)
from contextvars import ContextVar
from dataclasses import dataclass, replace
from functools import partial
from typing import (
    TYPE_CHECKING,
    Any,
    Generic,
    Literal,
    NamedTuple,
    TypeVar,
    assert_never,
    cast,
)

import numpy as np
import pandas as pd
import streamlit as st

from scanpath_studio.analysis.aggregation import (
    COMPUTED_FEATURES,
    DATASET_COLUMN,
    MEASURES,
    NO_SPREAD,
    PROFILE_SPREADS,
    RATE_SERIES,
    READING_TIME_ESTIMATED,
    GroupResolution,
    GroupSpec,
    Measure,
    apply_group,
    available_features,
    available_measures,
    cohort_word_profile,
    distinct_group_labels,
    effective_spread,
    ensure_fixation_enrichment,
    group_mask,
    group_mean_difference,
    group_word_difference,
    landing_positions,
    measure_values,
    metric_by_trial_index,
    metric_over_time,
    on_reading_key,
    paired_group_summary,
    per_participant_trend,
    per_reader_word_measure,
    pooled_word_measure_vs_feature,
    progressive_regressive_counts,
    reader_means,
    reader_summary_table,
    reader_vs_cohort_values,
    reading_word_contributions,
    resolve_group_spec,
    saccade_vs_duration,
    stimulus_layouts,
    text_read_counts,
    trial_summary_table,
    two_group_cohort_profiles,
    two_group_values,
    two_group_word_profiles,
    within_reader_contrast,
    word_box_aggregate,
    word_measure_vs_feature,
    word_rate_profile,
    word_version_options,
)
from scanpath_studio.analysis.analysis_recipe import (
    OVERLAID_PROFILES_VIEW,
    REPLAYABLE_VIEWS,
    analysis_choices,
    build_analysis_recipe,
    group_definition,
    recipe_file_name,
    result_counts,
)
from scanpath_studio.analysis.computations import measure_description, measure_entry
from scanpath_studio.analysis.measures import with_saccade_geometry
from scanpath_studio.dataio import metadata as _metadata_mod
from scanpath_studio.dataio.column_names import (
    ColumnNames,
    active_all,
    active_figure_labels,
    as_written,
    stored_source_recipe,
)
from scanpath_studio.dataio.data import (
    AOI_TRIAL_ID,
    TEXT_ID_MAPPED,
    UNFIXATED_BLANK_MEASURES,
    FrameKey,
    assign_derived,
    carries_mapped_text,
    derive_trial_index,
    distinct_key_codes,
    forget_frame_cache,
    frame_cache,
    frame_fingerprint,
    has_explicit_trial_index,
    hashable_key,
    recorded_fixations,
    set_digest,
    text_column,
    timestamps_synthesized,
    trial_filter_conflict_note,
    trial_keys,
    trial_order_label,
)
from scanpath_studio.dataio.multipart import (
    SCREEN_ID,
    SCREEN_INDEX,
    has_screen_identity,
    screens_in_order,
)
from scanpath_studio.figures.corpus_code import Chart, stimulus_options
from scanpath_studio.figures.corpus_figures import make_distribution_figure
from scanpath_studio.figures.corpus_style import MAX_TITLE_CHARS
from scanpath_studio.figures.figure_fields import (
    COLORBAR_DEFAULTS,
    INDEX_LABEL_OPTIONS,
)
from scanpath_studio.figures.figure_fields import default as field_default
from scanpath_studio.figures.figure_style import (
    CHART_FONT_FAMILY,
    DEFAULT_FIXATION_COLOR,
    DEFAULT_HEATMAP_COLORSCALE,
    DEFAULT_LINE_SPACING,
    DEFAULT_MARKER_SIZE_RANGE,
    PLOTLY_CONFIG,
    SACCADE_COLOR,
    WORD_LABEL_COLOR,
)
from scanpath_studio.shared import progress
from scanpath_studio.shared.constants import (
    SAMPLE_DATA_NAME,
    computed_measures_enabled,
    plural,
    upload_limit_mb,
)
from scanpath_studio.shared.icons import ICONS, md_literal
from scanpath_studio.shared.session_keys import (
    CORPUS_MEASURE,
    SINGLE_TRIAL_ID,
    CorpusSection,
)
from scanpath_studio.ui import (
    context_menu,
    corpus_characteristics,
    corpus_code_ui,
    corpus_navigation,
    corpus_overview,
    loading,
)
from scanpath_studio.ui.controls import corpus_style_controls
from scanpath_studio.ui.corpus_datasets import render_compared_datasets
from scanpath_studio.ui.corpus_layout_ui import chart_layout
from scanpath_studio.ui.data_page import (
    column_label_config,
)
from scanpath_studio.ui.dataset_editor import (
    active_stored_dataset,
)
from scanpath_studio.ui.rail_form import drop_stale, drop_stale_multi
from scanpath_studio.ui.tabs import (
    figure_alt,
    panel_figure,
    render_true_scale_chart,
)
from scanpath_studio.ui.trial_filters_ui import field_help, text_field_and_frame
from scanpath_studio.ui.trial_picker import (
    split_reading_key,
)
from scanpath_studio.ui.widget_model import (
    ModelMenu,
    dataset_owner,
    edit_model,
)

if TYPE_CHECKING:
    from types import ModuleType

    import plotly.graph_objects as go
    from streamlit.delta_generator import DeltaGenerator


# --- Cached analysis wrappers ------------------------------------------------
# Each wraps a pure ``aggregation`` helper with ``@st.cache_data`` keyed on a
# cheap frame *fingerprint* (``fkey``) + hashable scalars (the measure key,
# aggregation/spread, flags), mirroring the existing cached-aggregation pattern.
# The Per text tables take theirs as two tuples: where the table is read
# (`_TextKey`) and how it combines the measure (`_MeasureKey`). Frames pass
# un-hashed (underscore args). Group views feed a pre-filtered frame, so its
# fingerprint keys a separate cache entry automatically.


#: The readings of one word version: each ``(participant_id, trial_id)``.
_Readings = tuple[tuple[Hashable, ...], ...]


class _TextKey(NamedTuple):
    """Where a Per text table is read, as its cache key: the text (its column
    and id), the words' fingerprint, the screen, and the word version's index.
    The version's readings pass unhashed beside it, so a key that names no
    index goes with no readings (`_TextScope.where` builds both)."""

    text_col: str
    text_id: Hashable
    fkey: object
    screen: Hashable | None = None
    version_index: int | None = None


class _MeasureKey(NamedTuple):
    """How a Per text table combines its measure, as its cache key: the
    measure's key in `MEASURES`, the aggregate, the z-scoring and the
    spread. A table that reads no spread (or no z-scoring) is passed the
    default, so its cache does not split on a choice it ignores."""

    mkey: str
    agg: str
    normalize: bool = False
    spread: str = "SD"


@dataclass(frozen=True)
class _MeasureChoice:
    """A view's measure and how its values combine."""

    measure: Measure
    agg: str
    normalize: bool = False

    def choices(self) -> dict[str, Any]:
        return {
            "measure": self.measure,
            "aggregation": self.agg,
            "normalize": self.normalize,
        }

    def key(self, spread: str = "SD") -> _MeasureKey:
        """These choices, and ``spread``, as a cached table's key."""
        return _MeasureKey(self.measure.key, self.agg, self.normalize, spread)


@st.cache_data(show_spinner=False)
def _c_per_reader_word(
    _words: pd.DataFrame,
    where: _TextKey,
    how: _MeasureKey,
    _version: _Readings | None = None,
    *,
    keep_missing: bool = False,
) -> pd.DataFrame:
    return per_reader_word_measure(
        _words,
        where.text_col,
        where.text_id,
        MEASURES[how.mkey],
        agg=how.agg,
        normalize=how.normalize,
        screen_id=where.screen,
        version=_version,
        keep_missing=keep_missing,
    )


@st.cache_data(show_spinner=False)
def _c_cohort_profile(
    _words: pd.DataFrame,
    where: _TextKey,
    how: _MeasureKey,
    min_readers: int,
    _version: _Readings | None = None,
) -> pd.DataFrame:
    return cohort_word_profile(
        _words,
        where.text_col,
        where.text_id,
        MEASURES[how.mkey],
        agg=how.agg,
        spread=how.spread,
        normalize=how.normalize,
        min_readers=min_readers,
        screen_id=where.screen,
        version=_version,
    )


@st.cache_data(show_spinner=False)
def _c_stimulus_layouts(
    _words: pd.DataFrame, where: _TextKey, _version: _Readings | None = None
) -> dict[Hashable, list[Hashable]]:
    return stimulus_layouts(
        _words, where.text_col, where.text_id, where.screen, _version
    )


@st.cache_data(show_spinner=False)
def _c_word_versions(_words: pd.DataFrame, where: _TextKey) -> dict[str, _Readings]:
    return word_version_options(_words, where.text_col, where.text_id, where.screen)


@st.cache_data(show_spinner=False)
def _c_word_box_aggregate(
    _words: pd.DataFrame,
    where: _TextKey,
    how: _MeasureKey,
    readings: tuple[Hashable, ...] | None = None,
    _version: _Readings | None = None,
) -> pd.DataFrame:
    return word_box_aggregate(
        _words,
        where.text_col,
        where.text_id,
        MEASURES[how.mkey],
        agg=how.agg,
        screen_id=where.screen,
        readings=readings,
        version=_version,
    )


@st.cache_data(show_spinner=False)
def _c_word_feature(
    _words: pd.DataFrame,
    where: _TextKey,
    how: _MeasureKey,
    feature_col: str,
    _version: _Readings | None = None,
) -> pd.DataFrame:
    return word_measure_vs_feature(
        _words,
        where.text_col,
        where.text_id,
        MEASURES[how.mkey],
        feature_col,
        agg=how.agg,
        normalize=how.normalize,
        screen_id=where.screen,
        version=_version,
    )


@st.cache_data(show_spinner=False, max_entries=8)
def _c_pooled_word_feature(
    _words: pd.DataFrame,
    fkey: object,  # the cache's key for the frame, not read
    text_col: str,
    how: _MeasureKey,
    feature_col: str,
    screen: str | None,
) -> pd.DataFrame:
    del fkey
    progress.report()  # A miss: real work.
    return pooled_word_measure_vs_feature(
        _words,
        text_col,
        MEASURES[how.mkey],
        feature_col,
        agg=how.agg,
        normalize=how.normalize,
        screen_id=screen,
    )


@st.cache_data(show_spinner=False)
def _c_word_rate(
    _words: pd.DataFrame,
    where: _TextKey,
    min_readers: int,
    _version: _Readings | None = None,
) -> pd.DataFrame:
    return word_rate_profile(
        _words,
        where.text_col,
        where.text_id,
        min_readers=min_readers,
        screen_id=where.screen,
        version=_version,
    )


_TEXT_RATE_COLUMNS = (
    "participant_id",
    "trial_id",
    SCREEN_ID,
    SCREEN_INDEX,
    "word_id",
    "text",
    "first_pass_skip_flag",
    "regression_in_flag",
)


@st.cache_data(show_spinner=False, max_entries=4)
def _c_text_measured_words(
    _words: pd.DataFrame,
    _fix: pd.DataFrame,
    text_col: str,
    text_id: object,
    fwkey: object,
    ffkey: object,
) -> pd.DataFrame:
    """One text's words with the skip and regression flags the app computes
    from the fixations (`data.measured_words`): what Per text's rates read
    when the dataset brought no flags, with the computed measures turned on.

    Every word of the text's readings is measured, not only the text's: a
    reading can hold several texts, and a fixation on another text's word
    must stay on a word, or it would end a run and drop the regressions that
    start there. The result then keeps the text's rows and only the columns
    the rate profile reads, so an entry stays small."""
    from scanpath_studio.dataio.data import measured_words

    progress.report()  # A miss: real work.
    del fwkey, ffkey  # the cache's key for the two frames, not read
    in_text = (_words[text_col].astype(str) == str(text_id)).to_numpy()
    keys = [c for c in ("participant_id", "trial_id") if c in _words and c in _fix]
    if not keys or not in_text.any() or _fix.empty:
        kept = [c for c in (*_TEXT_RATE_COLUMNS, text_col) if c in _words.columns]
        text_words = _words.loc[in_text, list(dict.fromkeys(kept))]
        assert isinstance(text_words, pd.DataFrame)
        return text_words
    # Raw values, as the measures group them.
    readings = pd.MultiIndex.from_frame(_words.loc[in_text, keys].drop_duplicates())
    in_readings = pd.MultiIndex.from_frame(_words[keys]).isin(readings)
    measured = measured_words(
        _words.loc[in_readings],
        _fix.loc[pd.MultiIndex.from_frame(_fix[keys]).isin(readings)],
    )
    # `measured_words` keeps the words' row order and leaves out `text_col`,
    # so the text's rows are found by position and the column put back.
    text_rows = in_text[in_readings]
    out = measured.loc[
        text_rows, [c for c in _TEXT_RATE_COLUMNS if c in measured.columns]
    ].copy()
    out[text_col] = _words.loc[in_text, text_col].to_numpy()
    assert isinstance(out, pd.DataFrame)
    return out


@st.cache_data(show_spinner=False, max_entries=8)
def _c_summary_tables(
    _words: pd.DataFrame, _fix: pd.DataFrame, fwkey: object, ffkey: object
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """``(participant summary, trial summary)`` of a pool, built as the Data
    page's, the Export bundle's and ``analyze``'s are
    (`aggregation.summary_inputs`), so a summary has its computed skip and
    regression rates whether or not the words brought them.

    Only the two tables are kept, a pool's worth of rows each: the measured
    words and fixations they are built from stay out of every cache
    (``cache_measures=False``), since a corpus' worth of them per pool would
    fill memory."""
    from scanpath_studio.analysis.aggregation import summary_inputs

    progress.report()  # A miss: real work, so the gated card may show.
    del fwkey, ffkey  # the cache's key for the two frames, not read
    measured, analysis_fixations = summary_inputs(_words, _fix, cache_measures=False)
    trials = trial_summary_table(measured, analysis_fixations)
    cohort = reader_summary_table(measured, analysis_fixations, trial_summary=trials)
    return cohort, trials


def _corpus_summary_tables(
    words: pd.DataFrame, fixations: pd.DataFrame, *, key: str
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """`_c_summary_tables` of a pool, from the words and fixations as loaded
    (so every subtab shares one cache entry), under a card that shows only
    while a new pool's measures are being worked out."""
    keys = frame_fingerprint(words), frame_fingerprint(fixations)
    with loading.card(
        st.empty(), key=key, title="Summarizing the readings", reveal_on_work=True
    ):
        return _c_summary_tables(words, fixations, *keys)


# Per participant's views, each over one participant's rows of the pool.


@st.cache_data(show_spinner=False, max_entries=32)
def _c_metric_over_time(
    _fix: pd.DataFrame, ffkey: FrameKey, mkey: str, pid: Hashable, by: str
) -> pd.DataFrame:
    del ffkey  # the cache's key for the frame, not read
    return metric_over_time(_fix, MEASURES[mkey], participant_id=pid, by=by)


@st.cache_data(show_spinner=False, max_entries=32)
def _c_saccade_vs_duration(
    _fix: pd.DataFrame, ffkey: FrameKey, pid: Hashable
) -> pd.DataFrame:
    del ffkey  # the cache's key for the frame, not read
    return saccade_vs_duration(_fix, participant_id=pid)


@st.cache_data(show_spinner=False, max_entries=32)
def _c_progression(_fix: pd.DataFrame, ffkey: FrameKey, pid: Hashable) -> pd.DataFrame:
    del ffkey  # the cache's key for the frame, not read
    return progressive_regressive_counts(_fix, participant_id=pid)


@st.cache_data(show_spinner=False, max_entries=32)
def _c_landing_positions(
    _words: pd.DataFrame,
    _fix: pd.DataFrame,
    fwkey: FrameKey,
    ffkey: FrameKey,
    pid: Hashable,
) -> np.ndarray:
    del fwkey, ffkey  # the cache's key for the frames, not read
    return landing_positions(_words, _fix, participant_id=pid)


@st.cache_data(show_spinner=False, max_entries=32)
def _c_participant_rows(
    _frame: pd.DataFrame,
    fkey: FrameKey,
    pid: Hashable,
    *,
    fixation_charts: bool = False,
) -> pd.DataFrame:
    del fkey  # the cache's key for the frame, not read
    part = _frame[_frame["participant_id"].astype(str) == str(pid)]
    if not fixation_charts:
        return part
    # Geometry uses the measured positions. No word assignments or passes are
    # needed, even when the source also happens to carry word or regression IDs.
    if {"x", "y"} <= set(part):
        part = with_saccade_geometry(part)
    return recorded_fixations(part)


@st.cache_data(show_spinner=False, max_entries=4)
def _c_enrich_fix(_fix: pd.DataFrame, ffkey: FrameKey) -> pd.DataFrame:
    del ffkey  # the cache's key for the frame, not read
    return ensure_fixation_enrichment(_fix)


def _enriched_corpus_fixations(
    fixations: pd.DataFrame, words: pd.DataFrame
) -> pd.DataFrame:
    enriched = _c_enrich_fix(fixations, frame_fingerprint(fixations))
    assign_derived(enriched, "enrich_fix", (fixations, words))
    return enriched


@st.cache_data(show_spinner=False)
def _c_trial_keys(_frame: pd.DataFrame, fkey: FrameKey) -> set[Any]:
    """`data.trial_keys`, cached per frame — a trial-metadata group
    needs the loaded readings on every rerun, once per group per frame."""
    del fkey  # the cache's key for the frame, not read
    return trial_keys(_frame)


@st.cache_data(show_spinner=False, max_entries=16)
def _c_group_means(
    _frame: pd.DataFrame,
    mkey: str,
    _readings: Sequence[pd.MultiIndex],
    _specs: Sequence[GroupSpec],
    key: tuple[object, ...],
) -> tuple[np.ndarray, ...]:
    """Group means' two value arrays: one mean per participant, or every value
    when the frame names no participants.

    ``key`` is the frame's fingerprint and what selects each group — its
    readings, or its spec on a frame without the reading key
    (:func:`_group_means_key`).
    """
    del key  # the cache's key for the frame and the groups, not read
    measure = MEASURES[mkey]
    if not _frame.empty and set(_TRIAL_KEY_COLUMNS) <= set(_frame):
        # Each row's already-resolved reading, looked up on the frame's codes.
        codes, reading_keys = distinct_key_codes(_frame, _TRIAL_KEY_COLUMNS)
        masks = [reading_keys.isin(group)[codes] for group in _readings]
    else:
        masks = [group_mask(_frame, spec) for spec in _specs]
    values = reader_means if "participant_id" in _frame else measure_values
    columns = _frame.columns.intersection(
        [
            "participant_id",
            measure.column,
            "n_fixations",
            AOI_TRIAL_ID,
            f"{measure.column}_source",
        ]
    )
    # `reader_means` is ``None`` only for a frame that names no participants.
    return tuple(
        cast("np.ndarray", values(_frame.loc[mask, columns], measure)) for mask in masks
    )


def _group_means_key(
    frame: pd.DataFrame,
    readings: Sequence[pd.MultiIndex],
    specs: Sequence[GroupSpec],
) -> tuple[object, ...]:
    """`_c_group_means`'s key: the readings as exact, order-free digests
    (`data.set_digest`), or the specs when the frame has no reading key to
    look them up by."""
    if not frame.empty and set(_TRIAL_KEY_COLUMNS) <= set(frame):
        groups = tuple(set_digest(group) for group in readings)
    else:
        groups = hashable_key(specs)
    return (frame_fingerprint(frame), groups)


@st.cache_data(show_spinner=False, max_entries=4)
def _c_reader_vs_cohort(
    _frame: pd.DataFrame,
    participant_id: Hashable,
    mkey: str,
    fkey: FrameKey,
    *,
    normalize: bool,
) -> dict[str, np.ndarray]:
    del fkey  # the cache's key for the frame, not read
    return reader_vs_cohort_values(
        _frame, participant_id, MEASURES[mkey], normalize=normalize
    )


# --- Cross-cutting analysis controls -----------------------------------------

_AGG_OPTIONS = ["mean", "median", "sum"]

_SPREAD_OPTIONS = list(PROFILE_SPREADS)


def _pretty_col(col: str) -> str:
    """Friendly label for a raw column id (group-definition pickers).

    A metadata option (``meta:`` / ``trialmeta:`` / ``textmeta:``) is labelled
    with the field's own label and marked with the table it came from — the
    provenances answer different questions ("this trial's condition" vs "this
    reader's language" vs "this text's genre") and a picker that hid the
    difference would invite the wrong one.
    """
    meta = _meta_field(col)
    if meta is not None:
        from scanpath_studio.dataio import metadata as md

        grain, name = meta
        # `metadata.field_label`, not the attached table's own `field.label`:
        # a `format_func` can be called when `md.active` is out of reach (no
        # script run — Streamlit's own widget-state bookkeeping does this), and
        # a label that changes with the caller's context is a label that flickers.
        return f"{_META_GRAIN_MARKS[grain]} {md.field_label(name)}"
    if isinstance(col, tuple):
        return " × ".join(_pretty_col(part) for part in col)
    if col == DATASET_COLUMN:
        return "Dataset"
    # A mapped role is named by its role, as on the Scanpath view; its
    # source column goes in the picker's tooltip (`field_help`).
    return active_all(st.session_state).field_label(col)


#: Which measures a picker offers: every one, the per-word ones, or the
#: per-fixation ones (for a view that plots fixations one by one).
_MeasureOffer = Literal["any", "per word", "fixation"]


def _measure_picker(
    host: DeltaGenerator | ModuleType | None,
    words: pd.DataFrame,
    fixations: pd.DataFrame | None,
    *,
    key: str,
    offer: _MeasureOffer = "any",
) -> Measure | None:
    """The shared measure picker — TFD default, only present columns, the
    measures ``offer`` names."""
    host = host or st
    ms = available_measures(words, fixations, per_word_only=offer == "per word")
    if offer == "fixation":
        ms = [m for m in ms if m.frame == "fixations"]
    if not ms:
        host.info(
            "No reading measures are available for this view. Choose another view "
            "or check the mapped columns in your dataset."
        )
        return None
    labels = {m.label: m.key for m in ms}
    options = list(labels)
    if (
        key in ("cmp_measure", "pgrp_measure")
        and st.session_state.get(key) not in options
    ):
        # A word profile cannot use a fixation measure carried into Groups.
        word_measure = MEASURES.get(st.session_state.get(CORPUS_MEASURE))
        if word_measure is not None and word_measure.label in labels:
            st.session_state[key] = word_measure.label
    drop_stale(key, options)
    default = "Total fixation duration — TFD"
    index = options.index(default) if default in options else 0
    measure = MEASURES[labels[str(st.session_state.get(key) or options[index])]]
    entry = measure_entry(measure.column)
    unit = (entry.unit if entry else "") or measure.unit or "count"
    about = f"{measure_description(measure.column)} Unit: {unit}."
    if measure.column in UNFIXATED_BLANK_MEASURES:
        about += " Words the reader never fixated have no value."
    chosen = corpus_navigation.edit_corpus_option(
        host.selectbox,
        "Reading measure",
        options=options,
        index=index,
        key=key,
        help=about,
    )
    return MEASURES[labels[cast("str", chosen)]]


def _chart_settings(host: DeltaGenerator) -> DeltaGenerator:
    """The chart choice and options for the current detailed analysis."""
    return host.popover("Chart settings", icon=ICONS["settings"], on_change="rerun")


def _plot_kind_select(host: DeltaGenerator, *, key: str) -> str:
    """A distribution view's choice of violin or box."""
    return corpus_navigation.edit_corpus_option(
        host.selectbox,
        "Plot",
        options=["violin", "box"],
        key=key,
        format_func=str.capitalize,
    )


def _aggregate_select(host: DeltaGenerator, *, key: str, help_text: str) -> str:
    """An Aggregate choice; ``help_text`` says which values it combines."""
    return corpus_navigation.edit_corpus_option(
        host.selectbox,
        "Aggregate",
        options=_AGG_OPTIONS,
        format_func=str.capitalize,
        key=key,
        help=help_text,
    )


_TREND_AGG_HELP = (
    "How the measure is combined within each trial (across its words / fixations)."
)


def _measure_frame(
    measure: Measure, words: pd.DataFrame, fixations: pd.DataFrame
) -> pd.DataFrame:
    """The table ``measure``'s values are read from."""
    return fixations if measure.frame == "fixations" else words


def _trend_label(text: str) -> str:
    """Keep user-supplied IDs and group names within the chart title limit."""
    if len(text) > MAX_TITLE_CHARS:
        return text[: MAX_TITLE_CHARS - 1] + "…"
    return text


def _sem_band_choice(host: DeltaGenerator, *, key: str, over: str) -> bool:
    """The *Spread* menu of a trend whose band can only be the SEM ``over``
    what each point averages: whether the band is drawn."""
    spread = corpus_navigation.edit_corpus_option(
        host.selectbox,
        "Spread",
        options=["SEM", NO_SPREAD],
        key=key,
        help="The band drawn around the line: the standard error of the mean "
        f"over {over}. None draws no band.",
    )
    return spread != NO_SPREAD


def _trial_order_trend(
    sub: pd.DataFrame,
    choice: _MeasureChoice,
    *,
    of: object,
    fonts: dict[str, Any],
    readers: bool = False,
    band: bool = True,
) -> tuple[pd.DataFrame, Chart]:
    """``choice``'s measure per trial position in ``sub``, combined by its
    aggregate, and its trend figure, titled for whom (``of``) it describes;
    ``readers`` draws a faint line per participant over it, and without
    ``band`` the table and the figure have no SEM.

    Says so when the trial order is inferred rather than recorded.
    """
    measure, agg = choice.measure, choice.agg
    if not has_explicit_trial_index(sub):
        st.caption(
            f"{ICONS['info']} The data has no trial-order column, so this "
            "order is inferred and may not be the order trials were shown."
        )
    x_label = trial_order_label(sub)
    sub = sub.assign(trial_index=derive_trial_index(sub))
    df = metric_by_trial_index(sub, measure.column, agg=agg)
    if not band:
        df = df.drop(columns="sem")
    plotted = df
    if readers:
        per = per_participant_trend(sub, measure.column, agg=agg)
        plotted = pd.concat([df, per], ignore_index=True)
    return df, Chart(
        plotted,
        kind="trend",
        x_axis_title=_trend_label(x_label),
        measure_label=measure.axis_label,
        chart_title=_trend_label(f"{measure.label} by trial order — {of}"),
        **fonts,
    )


def _identity_table(frame: pd.DataFrame) -> None:
    """``frame`` as a full-width table under the dataset's column labels."""
    st.dataframe(
        frame,
        width="stretch",
        hide_index=True,
        column_config=column_label_config(
            frame.columns, active_all(st.session_state).identity()
        ),
    )


#: Appended to a measure note when the values are z-scored.
_Z_NOTE = " Values are in standard deviations from each participant’s mean."


def _observation(measure: Measure, *, normalize: bool = False) -> str:
    """What one value of a raw-value view (a distribution) is."""
    one = (
        "Each value is one fixation."
        if measure.frame == "fixations"
        else "Each value is one word in one trial."
    )
    return one + (_Z_NOTE if normalize and not measure.is_rate else "")


# What each error-bar choice shows, in one line: SD and IQR describe how the
# values vary, SEM and the bootstrap CI how precisely the center is known.
_SPREAD_NOTES = {
    "SD": "SD: how much the values vary (±1 standard deviation).",
    "SEM": "SEM: how precisely the center is known (SD ÷ √n).",
    "IQR": "IQR: the middle half of the values (25th to 75th percentile).",
    "Bootstrap CI": "Bootstrap CI: a 95% interval for the center, from "
    "resampling the values.",
}


def _spread_note(host: DeltaGenerator, spread: str, agg: str | None = None) -> None:
    """One caption under an error-bar selector saying what the choice shows.

    With Aggregate = sum, SD, SEM and IQR are drawn as a bootstrap interval of
    the sum (`aggregation.spread_bounds`), so the note says that instead."""
    note = _SPREAD_NOTES.get(spread)
    if effective_spread(spread, agg) != spread:
        note = (
            "With Sum, SD, SEM and IQR are drawn as a 95% bootstrap interval "
            "of the sum."
        )
    if note:
        host.caption(note)


def _normalize_toggle(
    host: DeltaGenerator, *, key: str, disabled: bool = False
) -> bool:
    """Z-score-per-participant toggle."""
    enabled = corpus_navigation.edit_corpus_option(
        host.toggle,
        "Z-score per participant",
        key=key,
        disabled=disabled,
        help="Compare patterns relative to each participant’s own average. The app "
        "subtracts their mean from each value and divides by their standard "
        "deviation.",
    )
    return enabled and not disabled


def _min_readers_input(
    host: DeltaGenerator,
    *,
    key: str,
    label: str = "Min participants per word",
    default: int = 1,
) -> int:
    """Min-observations guard."""
    return int(
        corpus_navigation.edit_corpus_option(
            host.number_input,
            label,
            min_value=1,
            max_value=999,
            value=default,
            step=1,
            key=key,
            help="Require this many participants with a value for each word.",
        )
    )


class _TidyTable(NamedTuple):
    """A tidy table's download: its file name, widget key and button label."""

    name: str
    key: str
    label: str = "Download table (CSV)"


def _download_tidy(
    host: DeltaGenerator | ModuleType,
    df: pd.DataFrame | None,
    *,
    name: str,
    key: str,
    recipe: Mapping[str, Any] | None = None,
) -> None:
    """Per-view tidy-table download, with its recipe beside it, in a Download
    results popover (`_render_tidy_downloads`)."""
    if df is None or getattr(df, "empty", True):
        return
    downloads = host.popover(
        "Download results", icon=ICONS["download"], key=f"{key}_downloads"
    )
    _render_tidy_downloads(downloads, df, _TidyTable(name, key), recipe)


def _download_summary(
    host: DeltaGenerator | ModuleType,
    df: pd.DataFrame | None,
    *,
    name: str,
    key: str,
    recipe: Mapping[str, Any] | None = None,
) -> None:
    """The Overview's summary table download, drawn in place: the panel it
    is drawn in already holds the table."""
    if df is None or getattr(df, "empty", True):
        return
    table = _TidyTable(name, key, "Download summary (CSV)")
    _render_tidy_downloads(host, df, table, recipe)


def _render_tidy_downloads(
    downloads: DeltaGenerator | ModuleType,
    df: pd.DataFrame,
    table: _TidyTable,
    recipe: Mapping[str, Any] | None,
) -> None:
    """A tidy table's CSV download, with its recipe beside it.

    ``recipe`` is the view's own choices — the keyword arguments of
    `analysis_recipe.analysis_choices`, plus ``counts`` for what the view
    already counted. The recipe adds the page's dataset, trial filters and pool
    (`_RECIPE_CONTEXT`); outside the page, or with no ``recipe``, the CSV
    downloads alone.
    """
    name, key, label = table
    context = _RECIPE_CONTEXT.get()
    # Written on click, not on every rerun: a words × readers table on a full
    # corpus takes most of a second to serialize. Under the dataset's own
    # names, as on screen — the map is read here, where the session is.
    names = active_all(st.session_state).identity()
    csv = partial(_tidy_csv, df, names)
    button: dict[str, Any] = dict(
        data=csv, file_name=name, mime="text/csv", key=key, on_click="ignore"
    )
    if recipe is None or context is None:
        downloads.download_button(label, **button)
        return
    recipe = dict(recipe)
    counts = result_counts(df, recipe.pop("counts", None))
    compared = recipe.pop(_COMPARED_RECIPE_KEY, ())
    replayable = (context.get("section"), recipe.get("view")) in REPLAYABLE_VIEWS
    result_csv = None
    if compared:
        context: dict[str, Any] = {
            **context,
            _COMPARED_RECIPE_KEY: _compared_entries(compared, replayable=replayable),
        }
    if replayable:
        entry = (st.session_state.get("_datasets") or {}).get(
            context.get("dataset", {}).get("source")
        )
        mapping = st.session_state.get("_active_column_mapping") or {}
        context = {**context, "inputs": _recipe_inputs(entry, mapping)}
        result_csv = csv
        # Record the app's headers even if the runner loads canonical tables.
        counts["headers"] = as_written(df.iloc[:0], names).columns.tolist()
    row = downloads.container(horizontal=True, gap="small")
    row.download_button(label, **button)
    if recipe.get("view") == "Cohort profile":
        from ..dataio.cohort_audit import profile_methods

        row.download_button(
            "Methods draft",
            data=lambda: profile_methods(
                json.loads(_recipe_json(context, recipe, name, counts))
            ),
            file_name="cohort_methods.txt",
            mime="text/plain",
            key=f"{key}_methods",
            on_click="ignore",
        )
    row.download_button(
        "Download recipe (JSON)",
        data=partial(_recipe_json, context, recipe, name, counts, result_csv),
        file_name=recipe_file_name(name),
        mime="application/json",
        key=f"{key}_recipe",
        on_click="ignore",
        help="Reproduce this table with scanpath-studio recipe and the same source files."
        if replayable
        else (
            "A record of the dataset name, trial filters, analysis choices and counts"
            " used for this table"
            + (", with the chart's settings" if "figure" in recipe else "")
            + ". Keep your data separately; the recipe contains no data rows."
        ),
    )


def _compared_entries(
    compared: Iterable[Mapping[str, Any]], *, replayable: bool
) -> list[dict[str, Any]]:
    """The recipe's ``compared_datasets``: each one's name and token, the
    filters that narrowed it (``selection``, when any did), and for a table
    the runner reproduces, how it reads that dataset's files."""
    out: list[dict[str, Any]] = []
    for dataset in compared:
        entry: dict[str, Any] = {"name": dataset["name"], "source": dataset["source"]}
        if dataset.get("selection"):
            entry["selection"] = dataset["selection"]
        if replayable:
            entry["inputs"] = _recipe_inputs(dataset.get("entry"), {})
        out.append(entry)
    return out


def _recipe_inputs(
    entry: Mapping[str, Any] | None, mapping: Mapping[str, Any]
) -> dict[str, Any]:
    """How a recipe's runner reads a dataset's source files: the column
    mapping and file transformations of its stored ``entry``, else
    ``mapping`` (a built-in's). A local session-set path does not travel."""
    inputs = stored_source_recipe(entry) if entry else {"schemas": dict(mapping or {})}
    tables = ("words", "fixations", "raw_gaze")
    schemas = inputs.get("schemas") or {}
    choices = (entry or {}).get("wizard_choices") or {}
    derivations = choices.get("filename_derive") or {}
    keep = (choices.get("keep_and_filter") or {}).get("wizard_keep_extra") or []
    # A dataset added from a script has no import screen's choices: its
    # recipe's own lines are the ones it was derived with.
    derive = inputs.get("derive") or None
    if derivations:
        derive = (
            derivations.get("applied")
            if (derivations.get("widgets") or {}).get("wizard_filename_split", True)
            else None
        )
    return {
        "schemas": {t: schemas[t] for t in tables if schemas.get(t)},
        "steps": inputs.get("steps") or [],
        "derive": derive,
        "keep_columns": keep,
    }


def _tidy_csv(df: pd.DataFrame, names: ColumnNames) -> bytes:
    """A tidy table's CSV, built when its download button is clicked."""
    return (
        as_written(df, names).to_csv(index=False, lineterminator="\n").encode("utf-8")
    )


def _recipe_json(
    context: dict[str, Any],
    recipe: dict[str, Any],
    name: str,
    counts: dict[str, Any],
    result_csv: Callable[[], bytes] | None = None,
) -> str:
    """The recipe file's text, built when the button is clicked.

    ``recipe["groups"]`` holds ``(label, spec)`` pairs, resolved here: a
    trial-metadata cohort's spec lists every matching reading, too many to
    serialize on every rerun. ``recipe["figure"]``, where the view drew a chart
    a recipe redraws, is the chart (`corpus_layout_ui.ChartLayout.figure`).
    """
    from datetime import datetime

    from scanpath_studio import __version__

    recipe = dict(recipe)
    figure = recipe.pop("figure", None)
    if recipe.get("groups"):
        recipe["groups"] = [group_definition(*pair) for pair in recipe["groups"]]
    analysis = analysis_choices(section=context.get("section"), **recipe)
    if result_csv is not None:
        counts = {**counts, "sha256": hashlib.sha256(result_csv()).hexdigest()}

    return json.dumps(
        build_analysis_recipe(
            app_version=__version__,
            dataset=context.get("dataset") or {},
            compared_datasets=context.get(_COMPARED_RECIPE_KEY),
            inputs=context.get("inputs"),
            trial_filters=context.get("trial_filters") or [],
            pool=context.get("pool") or {},
            analysis=analysis,
            selection=context.get("selection")
            if (analysis.get("section"), analysis.get("view")) in REPLAYABLE_VIEWS
            else None,
            table_file=name,
            counts=counts,
            exported_at=datetime.now().isoformat(timespec="seconds"),
            figure=figure,
        ),
        indent=2,
    )


#: Cell text of the "open this trial" button. `st.column_config.ButtonColumn`
#: takes the button's label from the cell *value*, so this is data, not config.
_OPEN_TRIAL_LABEL = f"{ICONS['open']} Open"


def _render_trials_with_open_button(
    trials: pd.DataFrame, participant: str | None, *, key: str, word_id: object = None
) -> None:
    """A trial summary or source table whose rows open the reading.

    Corpus Analysis lists a reader's trials with their numbers; a
    `ButtonColumn` puts the jump to the Scanpath view in the row it belongs to,
    rather than leaving the user to find the id in the picker.

    The click arrives as a *callback*, before the script rebuilds ``combos``, so
    it can't seed the picker itself — it parks the request via
    ``url_state.request_trial`` and ``app.main`` applies it once the trial pool
    exists, the same hop a ``?trial_id=`` deep link takes.
    """
    # The identity columns under the dataset's own names.
    headers = (
        column_label_config(trials.columns, active_all(st.session_state).identity())
        if trials is not None
        else {}
    )
    if trials is None or trials.empty or "trial_id" not in trials.columns:
        st.dataframe(trials, width="stretch", hide_index=True, column_config=headers)
        return
    click_key = f"{key}_open_trial_click"
    # `click["row"]` is a position in the frame we hand to `st.dataframe`, not in
    # whatever order the user has clicked the table's headers into — the same
    # source-position semantics as dataframe *selections*.

    def _open() -> None:
        # Imported at call time, like the PLOT_CONFIG_SCHEMA read above:
        # `url_state` imports nothing from here, and this keeps it that way.
        from scanpath_studio.ui.url_state import request_trial

        click = st.session_state.get(click_key)
        row = click["row"] if click else None
        if row is None or not 0 <= row < len(trials):
            return
        source = trials.iloc[row]
        screen = source.get(SCREEN_ID)
        request_trial(
            source.get("participant_id", participant),
            str(source["trial_id"]),
            screen_id=str(screen) if pd.notna(screen) else None,
            word_id=word_id,
        )

    shown = _with_flag_counts(trials, participant) if word_id is None else trials.copy()
    shown.insert(0, "Open", _OPEN_TRIAL_LABEL)
    st.dataframe(
        shown,
        width="stretch",
        hide_index=True,
        placeholder="" if word_id is not None else None,
        column_config={
            **headers,
            "Open": st.column_config.ButtonColumn(
                "",
                type="tertiary",
                width="small",
                help=(
                    "Open this reading with the selected word highlighted."
                    if word_id is not None
                    else "Show this trial's scanpath in the Scanpath View."
                ),
                on_click=_open,
                key=click_key,
            ),
        },
    )


#: The trial table's column counting the fixations flagged for review.
FLAGGED_COLUMN = "Flagged fixations"


def _with_flag_counts(trials: pd.DataFrame, participant: str | None) -> pd.DataFrame:
    """A copy of ``trials`` with how many fixations each trial has flagged for
    review, when any of them has one. Rows are matched by their own
    ``participant_id`` where the table has it, else by ``participant``."""
    import scanpath_studio.dataio.annotations as ann

    shown = trials.copy()
    counts = ann.flag_counts()
    if not counts:
        return shown
    readers = (
        shown["participant_id"].astype(str)
        if "participant_id" in shown.columns
        else pd.Series(str(participant), index=shown.index)
    )
    flagged = [
        counts.get((reader, str(trial)), 0)
        for reader, trial in zip(readers, shown["trial_id"], strict=True)
    ]
    if any(flagged):
        shown[FLAGGED_COLUMN] = flagged
    return shown


def _apply_min_readers(
    host: DeltaGenerator | ModuleType, df: pd.DataFrame, min_readers: int
) -> pd.DataFrame:
    """Drop under-supported word rows and caption the count."""
    if df is None or df.empty or "enough" not in df.columns or min_readers <= 1:
        return df
    dropped = int((~df["enough"]).sum())
    out = df[df["enough"]]
    if dropped:
        host.caption(
            f"{ICONS['warning']} {plural(dropped, 'word')} hidden: fewer than "
            f"{plural(min_readers, 'participant')} had a value."
        )
    else:
        host.caption(
            f"Every word meets the minimum of {plural(min_readers, 'participant')}."
        )
    return out


_RATE_NAMES = {"skip_rate": "skip rate", "regression_in_rate": "regression-in rate"}


def _apply_rate_min_readers(
    host: DeltaGenerator | ModuleType, df: pd.DataFrame, min_readers: int
) -> pd.DataFrame:
    """The min-readers guard for the per-word rates, one series at a time.

    Each rate has its own readers (`aggregation.word_rate_profile`): a word can
    have a well-supported skip rate and a regression-in rate from one reader.
    A rate below the guard is blanked, not the word, and a word is dropped only
    when neither rate is left; the caption counts each series."""
    if df is None or df.empty:
        return df
    out = df.copy()
    notes = []
    for rate, _n, enough in RATE_SERIES:
        if rate not in out.columns or enough not in out.columns:
            continue
        hidden = ~out[enough] & out[rate].notna()
        out[rate] = out[rate].where(out[enough])
        if min_readers > 1 and hidden.any():
            notes.append(f"{_RATE_NAMES[rate]} for {plural(int(hidden.sum()), 'word')}")
    out = out[out[[r for r, _n, _e in RATE_SERIES]].notna().any(axis=1)]
    if notes:
        host.caption(
            f"{ICONS['warning']} Hidden for having fewer than "
            f"{plural(min_readers, 'participant')}: {'; '.join(notes)}. Each rate "
            "counts only the participants with a value for it."
        )
    return out


# --- Group definition --------------------------------------------------------
# Two modes: *split a field* — pick one categorical
# column and assign its values to A vs B — and *independent filter sets* — a full
# participant/text/condition picker per group. Both reduce to a group ``spec``
# (``{column: [allowed values]}``) consumed by ``aggregation.group_mask``.

_GROUP_SPLIT_CANDIDATES = (
    DATASET_COLUMN,
    "reader_group",
    "condition",
    "text_language",
    "difficulty_level",
    "question_preview",
    "repeated_reading_trial",
    "is_correct",
    "genre",
    "session",
    "pp_gender",
    "participant_id",
)
_FILTER_SET_FIELDS = (
    DATASET_COLUMN,
    "reader_group",
    "condition",
    "text_language",
    "difficulty_level",
    "question_preview",
    "repeated_reading_trial",
    "is_correct",
    "genre",
    "session",
)


#: A group field that lives on an attached metadata table rather than on the
#: word/fixation frames — the participant, trial or text table. One prefix per
#: grain keeps one flat picker while making the provenances impossible to
#: confuse — both in the UI and in the code that has to translate one of them.
#: The participant prefix stays the bare ``meta:``: it is the value an
#: existing ``pgrp_field`` / ``cmp_field`` selectbox holds, and each grain's
#: own prefix mirrors its trial-filter key (``filter_meta_`` / ``filter_trialmeta_`` /
#: ``filter_textmeta_``), so a column name shared by two tables stays two options.
_META_PREFIXES = (
    (_metadata_mod.Grain.PARTICIPANT, "meta:"),
    (_metadata_mod.Grain.TRIAL, "trialmeta:"),
    (_metadata_mod.Grain.TEXT, "textmeta:"),
)
#: The mark `_pretty_col` puts before a metadata field — the `icons.ICONS`
#: concept each table already has (`participant` / `trial_metadata` /
#: `text_metadata`), as the emoji a `format_func`'s plain-text label can carry.
_META_GRAIN_MARKS = {
    _metadata_mod.Grain.PARTICIPANT: "👤",
    _metadata_mod.Grain.TRIAL: "📋",
    _metadata_mod.Grain.TEXT: "📄",
}
#: The spec key a trial-grain cohort resolves to: one reading is a reader *and*
#: a trial, which two independent column constraints cannot say (see
#: `aggregation.group_mask`'s composite keys).
_TRIAL_KEY_COLUMNS = ("participant_id", "trial_id")


def _meta_field(option: object) -> tuple[_metadata_mod.Grain, str] | None:
    """``(grain, field)`` behind a metadata picker option, ``None`` for a column."""
    if not isinstance(option, str):
        return None
    for grain, prefix in _META_PREFIXES:
        if option.startswith(prefix):
            return grain, option[len(prefix) :]
    return None


def _meta_options(grain: _metadata_mod.Grain, name: str) -> list[str]:
    """Distinct values of one attached field, over the *loaded* rows only."""
    return _metadata_mod.options_for(_metadata_mod.active(grain), name)


def _metadata_group_fields() -> list[str]:
    """Prefixed picker options for the attached tables' groupable fields.

    Categorical fields, plus a numeric one with few enough distinct values to
    read as a category (a birth year, a session number). A wide-ranging numeric
    field is a *range* question and belongs in the trial filters, which already
    have the slider for it. Reader fields first, then trial, then text — the
    trial filters' *By reader / By trial / By text* order.
    """
    out = []
    for grain, prefix in _META_PREFIXES:
        table = _metadata_mod.active(grain)
        if table is None or table.frame.empty:
            continue
        for field in table.fields:
            if 2 <= len(_meta_options(grain, field.name)) <= 60:
                out.append(f"{prefix}{field.name}")
    return out


def _both_frame_values(
    words: pd.DataFrame | None, fixations: pd.DataFrame | None, col: str
) -> list[str]:
    """Distinct values of ``col`` — a frame column, or a metadata field."""
    meta = _meta_field(col)
    if meta is not None:
        return _meta_options(*meta)
    frames = [f for f in (fixations, words) if f is not None and col in f.columns]
    if not frames:
        return []

    def choices() -> list[str]:
        vals = set()
        for frame in frames:
            vals.update(frame[col].dropna().astype(str).unique())
        return sorted(vals)

    return frame_cache(
        f"corpus_field_values_{col}",
        tuple(frame_fingerprint(frame) for frame in frames),
        choices,
    )


def _group_text_column(
    words: pd.DataFrame | None, fixations: pd.DataFrame | None
) -> str:
    """The frame column a text-grain cohort narrows — the *By text* filter's.

    `trial_filters_ui.text_field_and_frame`'s order (``unique_text_id`` before
    ``text_id``), which is also the id `trial_picker.build_combo_options` copies into
    ``combos["text_id"]`` and so the one the text table was joined against.
    """
    empty = pd.DataFrame()
    field, _frame = text_field_and_frame(
        words if words is not None else empty,
        fixations if fixations is not None else empty,
    )
    return field or "text_id"


def _group_spec(
    col: str,
    values: Sequence[Hashable],
    words: pd.DataFrame | None = None,
    fixations: pd.DataFrame | None = None,
) -> dict[Any, Any]:
    """One ``{column: values}`` group spec — the metadata translation lives here.

    The rule is that a participant-grain constraint **is** a participant
    constraint: the table is never broadcast onto the word/fixation frames, so a
    group defined on "native language = Hebrew" resolves to the set of readers
    whose row says Hebrew, and the spec `aggregation.group_mask` sees is an
    ordinary ``participant_id`` one. Nothing downstream needs to know.

    The same rule applies one and two grains over, the way the Scanpath
    trial filters do: a **trial** field resolves through
    `metadata.matching` to the ``(participant_id, trial_id)`` readings it
    describes (a composite spec key — a trial-id-keyed table expands to every
    reading of that trial, which is why the loaded keys come from ``words`` /
    ``fixations``), and a **text** field through `metadata.matching` to
    text ids on the *By text* filter's column. Every resolution is an ordinary
    spec entry, so it ANDs with reader-level fields and frame columns alike.

    A cleared picker adds no constraint. A selection with no matches
    contributes an explicit empty allowed set.
    """
    if not values:
        return {}
    meta = _meta_field(col)
    if meta is None:
        return {col: values}
    grain, name = meta
    loaded = None
    match grain:
        case _metadata_mod.Grain.TRIAL:
            column = _TRIAL_KEY_COLUMNS
            loaded = set()
            for frame in (words, fixations):
                if frame is not None and not frame.empty:
                    loaded |= _c_trial_keys(frame, frame_fingerprint(frame))
        case _metadata_mod.Grain.TEXT:
            column = _group_text_column(words, fixations)
        case _metadata_mod.Grain.PARTICIPANT:
            column = "participant_id"
        case _:
            assert_never(grain)
    table = _metadata_mod.active(grain)
    ids = _metadata_mod.matching(table, {name: list(values)}, keys=loaded)
    if ids is None:
        st.warning(
            f"The group field {md_literal(_pretty_col(col))} is unavailable. Clear its filter or reattach the metadata table."
        )
        return {column: []}
    return {column: sorted(ids)}


def _merge_spec(
    spec: dict[Any, Any], column: str | tuple[str, ...], values: Sequence[Hashable]
) -> None:
    """Add one ``column: values`` constraint to ``spec``, intersecting a repeat.

    Two metadata fields (or a metadata field and an explicit pick) can land on
    the same column — two reader fields on ``participant_id``, a text field and
    the *Texts* pick on the text column — so they have to intersect rather than
    the later one overwriting the earlier. An empty intersection is still a constraint.
    """
    if column not in spec:
        spec[column] = values
        return

    def _norm(value: Hashable) -> str | tuple[str, ...]:
        if isinstance(column, tuple):
            return tuple(map(str, cast("tuple[Hashable, ...]", value)))
        return str(value)

    merged = {_norm(v) for v in spec[column]} & {_norm(v) for v in values}
    spec[column] = sorted(merged)


def _group_split_columns(words: pd.DataFrame, fixations: pd.DataFrame) -> list[str]:
    """Categorical fields with 2…60 values in either table or its metadata."""
    text_col = text_column(words) or text_column(fixations)
    candidates = list(_GROUP_SPLIT_CANDIDATES) + ([text_col] if text_col else [])
    out = [
        col
        for col in dict.fromkeys(candidates)
        if 2 <= len(_both_frame_values(words, fixations, col)) <= 60
    ]
    return out + _metadata_group_fields()


def _join_label(values: Sequence[Hashable] | None) -> str:
    vals = [str(v) for v in (values or [])]
    if not vals:
        return ""
    return vals[0] if len(vals) == 1 else f"{vals[0]} +{len(vals) - 1}"


def _group_name(col: str, values: Sequence[Hashable]) -> str:
    """A split group's name: its field and values (a bare ``True`` or ``2``
    names nothing in a legend), or a dataset's own name."""
    joined = _join_label(values)
    if col == DATASET_COLUMN:
        return joined
    return f"{_pretty_col(col)} = {joined}" if joined else ""


def _selected_metadata_fields(key: str) -> list[str]:
    """Keep a detached field editable until its last constraint is cleared."""
    prefix = f"{key}_"
    return [
        str(k).removeprefix(prefix)
        for k in list(st.session_state)
        if str(k).startswith(prefix)
        and _meta_field(str(k).removeprefix(prefix))
        and st.session_state[k]
    ]


def _render_filter_set(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    *,
    key: str,
    default_label: str,
    host: DeltaGenerator | ModuleType,
) -> tuple[dict[Any, Any] | None, str]:
    """One independent group's filter-set picker → ``(spec, label)``."""
    spec = {}
    missing = []
    label = edit_model(
        host.text_input,
        "Group name",
        placeholder=default_label,
        key=f"{key}_label",
    )
    text_col = text_column(fixations) or text_column(words)
    fields = dict.fromkeys(_metadata_group_fields() + _selected_metadata_fields(key))
    for col, pretty in (
        ("participant_id", "Participants"),
        (text_col, "Texts"),
        *[(c, _pretty_col(c)) for c in _FILTER_SET_FIELDS],
        # The attached reader, trial and text tables' fields
        # are offered here too, translated to keys by `_group_spec`.
        *[(c, _pretty_col(c)) for c in fields],
    ):
        if not col:
            continue
        opts = _both_frame_values(words, fixations, col)
        # A smaller trial pool can remove every selected option. Keep those
        # chips so only the user can clear the constraint and include everyone.
        selected = st.session_state.get(f"{key}_{col}", [])
        if not selected and not 2 <= len(opts) <= 400:
            continue
        available = bool(opts)
        if len(opts) > 400:
            opts = []
        opts = list(dict.fromkeys([*opts, *selected]))
        sel = edit_model(
            host.multiselect,
            pretty,
            options=opts,
            vocabulary=tuple(opts),
            key=f"{key}_{col}",
            placeholder="All",
            help=field_help(col, active_all(st.session_state)) or None,
        )
        if sel and not available:
            missing.append(md_literal(pretty))
            continue
        for column, values in _group_spec(col, sel, words, fixations).items():
            _merge_spec(spec, column, values)
    for field in missing:
        st.warning(
            f"The group field {field} is unavailable. Clear its filter for "
            f"**{md_literal(label or default_label)}** or restore the original data."
        )
    return (None if missing else spec), (label or default_label)


def _cohort_reading_keys(
    fixations: pd.DataFrame | None,
    words: pd.DataFrame | None,
    spec: GroupSpec | None = None,
) -> pd.MultiIndex:
    """The readings in the cohort, in either table.

    A reading only one table has is the cohort's too — so an AOI-only dataset's
    cohort does not read "0 readers" beside charts drawn from its readers — and
    a field only one table carries selects the same readers from both. Read off
    the tables' distinct readings (`data.distinct_key_codes`, remembered for
    the app's frames), not their rows, once ``spec`` is resolved to the reading key
    (`_resolve_cohort`).
    """
    readings = None
    for frame in (fixations, words):
        if frame is None or frame.empty or not set(_TRIAL_KEY_COLUMNS) <= set(frame):
            continue
        keys = distinct_key_codes(frame, _TRIAL_KEY_COLUMNS)[1]
        readings = keys if readings is None else readings.union(keys, sort=False)
    if readings is None:
        return pd.MultiIndex.from_arrays([[], []], names=_TRIAL_KEY_COLUMNS)
    if spec:
        mask = np.ones(len(readings), dtype=bool)
        for column, values in _resolve_cohort(spec, words, fixations).spec.items():
            if column == _TRIAL_KEY_COLUMNS:
                mask &= readings.isin({tuple(map(str, v)) for v in values})
            else:  # a participant pick — the one other reading-key constraint
                level = readings.get_level_values(column)
                mask &= level.isin({str(v) for v in values})
        readings = readings[mask]
    # A union of two tables' reading keys is still a (participant, trial) index.
    return cast("pd.MultiIndex", readings)


def _cohort_reader_ids(
    fixations: pd.DataFrame | None,
    words: pd.DataFrame | None,
    spec: GroupSpec | None = None,
) -> set[str]:
    readings = _cohort_reading_keys(fixations, words, spec)
    return set(readings.get_level_values("participant_id"))


def _cohort_readers(
    fixations: pd.DataFrame | None,
    words: pd.DataFrame | None,
    spec: GroupSpec | None = None,
) -> int:
    """How many readers a cohort holds (see ``_cohort_reader_ids``)."""
    return len(_cohort_reader_ids(fixations, words, spec))


def _n_readers(count: int) -> str:
    return plural(count, "participant")


def _render_group_definition(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    *,
    key: str,
    two_groups: bool,
    host: DeltaGenerator | ModuleType | None = None,
) -> tuple[Any, ...]:
    """Return each group's spec and label. An incomplete split has no spec.

    An empty filter set is a complete definition covering all selected trials.
    """
    host = host or st
    mode = edit_model(
        host.radio,
        "Define groups by",
        options=["Split a field", "Independent filter sets"],
        key=f"{key}_mode",
        horizontal=True,
        help="Split a field to group trials by values in one column. Choose "
        "Independent filter sets to combine conditions separately for each "
        "group.",
    )
    if mode == "Split a field":
        return _render_field_split(
            words, fixations, key=key, two_groups=two_groups, host=host
        )
    # Independent filter sets.
    host.caption(
        "Empty filters include all selected trials, even those in the other group."
        if two_groups
        else "Empty filters include all selected trials."
    )
    if two_groups:
        first, second = host.tabs(["Group A", "Group B"])
        sa, la = _render_filter_set(
            words, fixations, key=f"{key}_setA", default_label="Group A", host=first
        )
        sb, lb = _render_filter_set(
            words, fixations, key=f"{key}_setB", default_label="Group B", host=second
        )
        return sa, sb, la, lb
    spec, label = _render_filter_set(
        words, fixations, key=f"{key}_set0", default_label="Group", host=host
    )
    return spec, label


def _render_field_split(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    *,
    key: str,
    two_groups: bool,
    host: DeltaGenerator | ModuleType,
) -> tuple[Any, ...]:
    """`_render_group_definition`'s *Split a field*: groups by the values of
    one field."""
    editor = "Edit groups" if two_groups else "Edit group"
    cols = _group_split_columns(words, fixations)
    if not cols:
        st.info(
            f"No field is available to split for these trials. Open **{editor}** and choose "
            "**Independent filter sets** to define a group using filters."
        )
        return (None, None, "Group A", "Group B") if two_groups else (None, "Group")
    # Leave a detached field selected until the user chooses a replacement.
    picked = st.session_state.get(f"{key}_field")
    options = cols + (
        [picked] if isinstance(picked, str) and picked not in cols else []
    )
    drop_stale(f"{key}_field", options)
    col = edit_model(
        host.selectbox,
        "Field",
        options=options,
        vocabulary=tuple((c, _pretty_col(c)) for c in options),
        key=f"{key}_field",
        format_func=_pretty_col,
        help=field_help(
            cast("str", picked) if picked in cols else cols[0],
            active_all(st.session_state),
        )
        or None,
    )
    if col not in cols:
        st.warning(
            f"The group field {md_literal(_pretty_col(col))} is unavailable for these trials. "
            f"Choose another field under **{editor}** or restore the original data."
        )
        return (None, None, "Group A", "Group B") if two_groups else (None, "Group")
    vals = _both_frame_values(words, fixations, col)
    if two_groups:
        drop_stale_multi(f"{key}_a", vals)
        a = edit_model(
            host.multiselect,
            f"Group A — {_pretty_col(col)}",
            options=vals,
            vocabulary=(col, tuple(vals)),
            default=None if f"{key}_a" in st.session_state else vals[:1],
            key=f"{key}_a",
        )
        rest = [v for v in vals if v not in a]
        drop_stale_multi(f"{key}_b", vals)
        b = edit_model(
            host.multiselect,
            f"Group B — {_pretty_col(col)}",
            options=vals,
            vocabulary=(col, tuple(vals)),
            default=None if f"{key}_b" in st.session_state else rest[:1],
            key=f"{key}_b",
        )
        if not a or not b:
            st.info(
                "Open **Edit groups** and choose at least one value for each group to see the comparison."
            )
            return None, None, "Group A", "Group B"
        return (
            _group_spec(col, a, words, fixations),
            _group_spec(col, b, words, fixations),
            _split_group_label(host, "Group A name", _group_name(col, a), f"{key}_a"),
            _split_group_label(host, "Group B name", _group_name(col, b), f"{key}_b"),
        )
    drop_stale_multi(f"{key}_g", vals)
    sel = edit_model(
        host.multiselect,
        f"Values for {_pretty_col(col)}",
        options=vals,
        vocabulary=(col, tuple(vals)),
        default=None if f"{key}_g" in st.session_state else vals[:1],
        key=f"{key}_g",
    )
    if not sel:
        st.info("Open **Edit group** and choose at least one value to see its results.")
        return None, "Group"
    return (
        _group_spec(col, sel, words, fixations),
        _split_group_label(host, "Group name", _group_name(col, sel), f"{key}_g"),
    )


def _split_group_label(
    host: DeltaGenerator | ModuleType, label: str, automatic: str, key: str
) -> str:
    """A split group's name: the one typed, else its field and values.

    Charts, tables and the recipe carry it; a legend reads *Native* where the
    field and value would read *Reader group = L1*. A name belongs to the
    field and values it was typed for: choosing others clears it."""
    state = st.session_state
    named_for = f"{key}_label_for"
    if state.get(named_for) not in (None, automatic):
        state.pop(f"{key}_label", None)
    state[named_for] = automatic
    name = edit_model(
        host.text_input,
        label,
        placeholder=automatic,
        key=f"{key}_label",
        help="This name appears in charts, tables and recipes. Leave it blank to use "
        "the field and selected values.",
    )
    return str(name).strip() or automatic


def _resolve_cohort(
    spec: GroupSpec | None,
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
) -> GroupResolution:
    """``spec`` resolved to readings (`aggregation.resolve_group_spec`).

    Resolved to readings, a field on the Words table constrains the fixation
    measures too, rather than the words alone. Resolved once per pool
    and group — a `frame_cache` holding A's and B's, so a rerun regroups
    nothing — and the readings stand in for the fields from here on.
    """
    if not any(v and not on_reading_key(c) for c, v in (spec or {}).items()):
        return resolve_group_spec(spec, words, fixations)
    key = (
        frame_fingerprint(words),
        frame_fingerprint(fixations),
        hashable_key(spec),
    )

    def _build() -> GroupResolution:
        progress.report()  # a miss is work: the Corpus card may show
        return resolve_group_spec(spec, words, fixations)

    return frame_cache("cohort_readings", key, _build, keep=3)


def _cohort_unavailable(
    host: DeltaGenerator | ModuleType,
    cohorts: Iterable[tuple[str, GroupResolution]],
) -> bool:
    """Say why a group cannot be formed, and what it leaves out; ``True`` = stop.

    ``cohorts`` are ``(label, GroupResolution)`` pairs. A field neither table
    carries makes the group unavailable rather than everyone; a reading the
    tables disagree on is left out of the group, and said so.
    """
    names = active_all(st.session_state)
    blocked = False
    for label, cohort in cohorts:
        if cohort.missing:
            blocked = True
            fields = ", ".join(_pretty_col(c) for c in cohort.missing)
            host.warning(
                f"**{label}** cannot be formed: {fields} is in neither the Words "
                "nor the Fixations table of the current pool. Pick another field."
            )
        if cohort.conflicts:
            host.warning(
                trial_filter_conflict_note(
                    dict(cohort.conflicts), names.label, subject=f"**{label}**"
                )
            )
    return blocked


def _word_measures_notice(
    *,
    has_aoi_table: bool,
    has_raw_gaze: bool,
    can_remap_builtin: bool,
    has_fixations: bool,
) -> None:
    """Explain how to add word measures, even when fixation charts are available."""
    stored = active_stored_dataset() is not None
    can_map_measures = has_aoi_table and (stored or can_remap_builtin)
    if not has_aoi_table:
        where = (
            "Choose **Add a Words table** to attach it to this dataset."
            if stored
            else "Choose **Add dataset** to import a report that includes one."
        )
        samples = (
            " Raw gaze samples do not include per-word reading measures."
            if has_raw_gaze
            else ""
        )
        st.info(
            f"{ICONS['info']} **This dataset has no Words table.** "
            "For word summaries, add a Words table with per-word measures such as "
            f"total fixation duration.{samples} {where}"
        )
    else:
        where = (
            "Choose **Map reading measures**, then select the column that records "
            "a measure such as first fixation duration in your Words table."
            if can_map_measures
            else f"This dataset is built in. Choose **{SAMPLE_DATA_NAME}** to try word summaries, "
            "or use **Add dataset** to import a Words table with per-word measures."
        )
        st.info(f"{ICONS['info']} **No reading measures are mapped.** {where}")
    if can_map_measures or stored:
        st.button(
            "Map reading measures" if has_aoi_table else "Add a Words table",
            icon=ICONS["edit"] if has_aoi_table else ICONS["add"],
            key="corpus_map_measures",
            on_click=_open_measure_mapping,
        )
    if has_fixations:
        return
    sections = "".join(
        f'<span class="sps-corpus-off-tab">{html.escape(name)}</span>'
        for name in corpus_navigation.destinations()
    )
    st.markdown(
        f'<div class="sps-corpus-off" aria-disabled="true">{sections}</div>',
        unsafe_allow_html=True,
    )


def _open_measure_mapping() -> None:
    """Take the user to ✏️ Edit dataset, where the measures are mapped."""
    from scanpath_studio.ui.app import open_mapping_editor
    from scanpath_studio.ui.url_state import go_data

    open_mapping_editor()
    go_data()


#: What every Corpus Analysis table's recipe shares: the dataset, the
#: trial filters and the pool (set by `render_corpus_analysis_tab`), plus the
#: section being drawn (`_recipe_section`). ``None`` outside the page, where
#: `_render_tidy_downloads` draws the CSV alone.
_RECIPE_CONTEXT: ContextVar[dict[str, Any] | None] = ContextVar(
    "corpus_recipe_context", default=None
)


@contextlib.contextmanager
def _recipe_section(section: str) -> Generator[None]:
    """Name the Corpus Analysis subtab the recipes drawn inside belong to."""
    base = _RECIPE_CONTEXT.get()
    token = _RECIPE_CONTEXT.set(None if base is None else {**base, "section": section})
    try:
        yield
    finally:
        _RECIPE_CONTEXT.reset(token)


@dataclass(frozen=True, eq=False)
class CorpusContext:
    """What every Corpus Analysis section reads.

    The filtered pool, the corpus figure style and the canvas and typography
    the figures are drawn at. The Overview also draws into the page's
    navigation row: its profile button beside the destinations
    (``profile_host``) and its measure picker beside the figure controls
    (``measure_host``), for the summary unit ``group_by``. Groups puts its
    measure picker in the same place.
    """

    words: pd.DataFrame
    fixations: pd.DataFrame
    viz_settings: dict[str, Any]
    canvas_width: int
    canvas_height: int
    base_font_size: int
    font_family: str
    line_spacing: float = DEFAULT_LINE_SPACING
    scale_text_to_boxes: bool = True
    group_by: str = "text"
    profile_host: Any = None
    measure_host: Any = None
    #: Where a view puts its chart's *Chart layout* panel: the page's figure
    #: controls row (`corpus_layout_ui.chart_layout`).
    layout_host: Any = None
    #: The datasets the pool stacks when Groups compares datasets, the open
    #: one first (`corpus_datasets.ComparedPool.datasets`); empty otherwise.
    datasets: tuple[Mapping[str, Any], ...] = ()
    #: The values the pool's **Narrow by** filter offers for ``"participant"``
    #: or ``"text"`` (`analysis_pool.AnalysisPool.narrow_options`), so a view
    #: can leave one out of the pool; ``None`` where there is no pool to narrow.
    pool_options: Callable[[str], list[str]] | None = None

    @property
    def fonts(self) -> dict[str, Any]:
        """The canvas width and typography every corpus chart builder takes.

        A chart is drawn in the app's font, `CHART_FONT_FAMILY`; the
        context's own ``font_family`` field stays the stimulus font, for the
        panels that draw the text itself.
        """
        return {
            "canvas_width": self.canvas_width,
            "base_font_size": self.base_font_size,
            "font_family": CHART_FONT_FAMILY,
        }

    @property
    def colors(self) -> tuple[str, str]:
        """The palette's primary and secondary colours, for one or two series."""
        settings = self.viz_settings
        return cast(
            "tuple[str, str]",
            (
                settings.get("fixation_color", DEFAULT_FIXATION_COLOR),
                settings.get("saccade_color", SACCADE_COLOR),
            ),
        )


@dataclass(frozen=True, eq=False)
class CorpusPage:
    """What the Corpus Analysis page reads beside the pool it analyzes.

    ``dataset_words`` is the Words table before the trial filters (the pool's
    words when ``None``), so an empty pool is told apart from a dataset with no
    word measures. ``recipe_context`` — the dataset, trial filters and pool —
    is what each table's recipe records beside the view's own choices; without
    it the tables download as CSV alone. ``canvas_renderer`` draws the canvas
    and typography panel the chart settings host.
    """

    dataset_words: pd.DataFrame | None = None
    raw_gaze: pd.DataFrame | None = None
    has_raw_gaze: bool = False
    canvas_renderer: Callable[[Any], None] | None = None
    recipe_context: dict[str, Any] | None = None
    can_remap_builtin: bool = False


def render_corpus_analysis_tab(ctx: CorpusContext, page: CorpusPage) -> None:
    """Compare the filtered corpus (``ctx``), then inspect a text, participant
    or group."""
    recipe_context = page.recipe_context
    token = _RECIPE_CONTEXT.set(dict(recipe_context) if recipe_context else None)
    try:
        _render_corpus_analysis_body(ctx, page)
    finally:
        _RECIPE_CONTEXT.reset(token)


def _render_corpus_analysis_body(ctx: CorpusContext, page: CorpusPage) -> None:
    """The body of :func:`render_corpus_analysis_tab`."""
    words = ctx.words
    measures = available_measures(words, None, per_word_only=True)
    if words.empty or not measures:
        _without_word_measures(ctx, page)
        return
    has_text = text_column(words) is not None
    navigation = st.container(
        key="tutorial_corpus_subtabs",
        horizontal=True,
        horizontal_alignment="distribute",
        vertical_alignment="bottom",
        gap="small",
    )
    destinations = navigation.container(
        horizontal=True, vertical_alignment="center", width="content", gap="xsmall"
    )
    section, group_by = corpus_navigation.render_chooser(
        destinations, has_text=has_text, measures=measures
    )
    figure_controls = navigation.container(
        horizontal=True, vertical_alignment="bottom", width="content", gap="xsmall"
    )
    # The whole-corpus summaries, without the notice about participant
    # measurements below: the Overview has its own, and the texts' own
    # properties involve none.
    summary = section in (CorpusSection.OVERVIEW, CorpusSection.TEXT_CHARACTERISTICS)
    # Texts, Participants and Groups are one row of destinations, so their
    # measure picker sits in the same place, beside Figure style.
    measure_host = (
        figure_controls.container(width=245)
        if summary or section == CorpusSection.GROUPS
        else None
    )
    viz_settings = corpus_style_controls(
        ctx.fixations,
        words=words,
        host=figure_controls,
        raw_gaze=page.raw_gaze,
        # This view renders true-to-scale stimulus figures from the
        # canvas / typography settings, so it hosts that panel too — the rail
        # (its other home) doesn't exist here.
        canvas_renderer=page.canvas_renderer,
    )
    corpus_navigation.back_to_summary(destinations, section, has_text=has_text)
    if not summary and AOI_TRIAL_ID in words and words[AOI_TRIAL_ID].notna().any():
        st.info(
            "The Words table includes shared stimulus values. They can tint the stimulus, "
            "but only measurements for individual readings contribute to participant summaries."
        )
    with _recipe_section(section):
        _SECTION_VIEWS[section](
            replace(
                ctx,
                viz_settings=viz_settings,
                group_by=group_by,
                profile_host=destinations,
                measure_host=measure_host,
                layout_host=figure_controls,
            )
        )
    corpus_navigation.update_bookmark(has_text=has_text, measures=measures)


def _without_word_measures(ctx: CorpusContext, page: CorpusPage) -> None:
    """Offer the participant charts independently of the word summary route."""
    dataset_words = ctx.words if page.dataset_words is None else page.dataset_words
    if not ctx.fixations.empty:
        with _recipe_section(CorpusSection.PER_PARTICIPANT):
            _render_fixation_charts(ctx)
    if ctx.words.empty and available_measures(dataset_words, None, per_word_only=True):
        st.info(
            "These trials have no word rows. Open **Edit filters** to include readings with word measures."
        )
    else:
        _word_measures_notice(
            has_aoi_table=not dataset_words.empty,
            has_raw_gaze=page.has_raw_gaze,
            can_remap_builtin=page.can_remap_builtin,
            has_fixations=not ctx.fixations.empty,
        )


def _render_overview(ctx: CorpusContext) -> None:
    """The Overview: one summary per text or participant, linked to its profile."""
    corpus_overview.render_corpus_overview(
        ctx.words,
        group_by=ctx.group_by,
        profile_host=ctx.profile_host,
        measure_host=ctx.measure_host,
        download=_download_summary,
        colors=ctx.colors,
        layout_host=ctx.layout_host,
        pool_options=ctx.pool_options,
        **ctx.fonts,
    )


def _render_text_characteristics(ctx: CorpusContext) -> None:
    """Texts → Text characteristics: each text's own properties."""
    corpus_characteristics.render_text_characteristics(
        ctx.words,
        measure_host=ctx.measure_host,
        layout_host=ctx.layout_host,
        download=_download_summary,
        fonts=ctx.fonts,
        colors=ctx.colors,
        pool_options=ctx.pool_options,
    )


@st.cache_data(
    show_spinner="Computing sentence measures…", show_time=True, max_entries=4
)
def _c_sentence_measures(
    _words: pd.DataFrame, _fix: pd.DataFrame, fwkey: FrameKey, ffkey: FrameKey
) -> pd.DataFrame:
    from scanpath_studio.analysis.aggregation import summary_inputs
    from scanpath_studio.analysis.preprocessing import sentence_measures

    # Derived from the fixations, not the supplied word measures — why the
    # subtab is behind the experimental flag. The inputs stay out of every
    # cache, as in `_c_summary_tables`.
    progress.report()  # A miss: real work.
    del fwkey, ffkey  # the cache's key for the two frames, not read
    measured, analysis_fixations = summary_inputs(_words, _fix, cache_measures=False)
    # `summary_inputs` numbers the runs unless it passed a table through.
    return sentence_measures(
        measured,
        analysis_fixations,
        runs_numbered=not (_words.empty or _fix.empty),
    )


#: Per sentence's measures, in picker order, with what each one says and its
#: unit — the columns of `preprocessing.sentence_measures`.
_SENTENCE_MEASURE_LABELS = {
    "total_dur": "Total fixation duration (ms)",
    "total_n_fixations": "Total fixations",
    "firstpass_dur": "First-pass duration (ms)",
    "firstpass_n_fixations": "First-pass fixations",
    "gopast": "Go-past duration (ms)",
    "gopast_sel": "Selective go-past duration (ms)",
    "firstpass_forward_dur": "First-pass forward reading (ms)",
    "firstpass_forward_n_fixations": "First-pass forward fixations",
    "firstpass_reread_dur": "First-pass rereading (ms)",
    "firstpass_reread_n_fixations": "First-pass rereading fixations",
    "lookback_dur": "Look-back to earlier sentences (ms)",
    "lookback_n_fixations": "Look-back fixations",
    "lookfrom_dur": "Later rereading (ms)",
    "lookfrom_n_fixations": "Later rereading fixations",
    "nrun": "Number of runs",
    "rate_wpm": "Reading rate (words/min)",
    "n_words": "Sentence length (words)",
}


def _render_per_sentence_tab(ctx: CorpusContext) -> None:
    """The Per sentence subtab: one measure per text/sentence, across readers."""
    sentence_table = _c_sentence_measures(
        ctx.words,
        ctx.fixations,
        frame_fingerprint(ctx.words),
        frame_fingerprint(ctx.fixations),
    )
    st.caption(
        "One measure per sentence, combined across participants for each "
        "text and sentence."
    )
    numeric = [
        column for column in _SENTENCE_MEASURE_LABELS if column in sentence_table
    ]
    if sentence_table.empty or not numeric:
        st.info("No sentence-level measures are available for this selection.")
    else:
        controls = st.columns(2)
        drop_stale("sentence_measure", numeric)
        editor = ModelMenu(owner=dataset_owner)
        metric = cast(
            "str",
            editor.draw(
                controls[0].selectbox,
                "Sentence measure",
                options=numeric,
                vocabulary=tuple(numeric),
                format_func=_SENTENCE_MEASURE_LABELS.get,
                key="sentence_measure",
            ),
        )
        aggregate = editor.draw(
            controls[1].selectbox,
            "Aggregate",
            options=["Mean", "Median"],
            key="sentence_aggregate",
        )
        # A sentence is identified within its screen. Sentence ids restart on
        # every screen of a multipart text, so grouping on the text and
        # sentence alone would average different sentences together.
        identity = [
            column
            for column in ("text_id", SCREEN_ID, "sentence_id")
            if column in sentence_table
        ]
        reducer = "mean" if aggregate == "Mean" else "median"
        label = _SENTENCE_MEASURE_LABELS[metric]
        summary = (
            sentence_table.groupby(identity, dropna=False)[metric]
            .agg(reducer)
            .reset_index(name=f"{aggregate} {label[0].lower()}{label[1:]}")
        )
        if SCREEN_ID in identity and SCREEN_INDEX in ctx.words:
            # Screens in reading order, not alphabetically.
            order = screens_in_order(
                ctx.words[SCREEN_ID].astype(str), ctx.words[SCREEN_INDEX]
            )
            summary = (
                summary.assign(_order=summary[SCREEN_ID].astype(str).map(order.index))
                .sort_values(["_order" if c == SCREEN_ID else c for c in identity])
                .drop(columns="_order")
                .reset_index(drop=True)
            )
        # The text and screen ids under the dataset's own names.
        st.dataframe(
            summary,
            hide_index=True,
            width="stretch",
            column_config=column_label_config(identity, active_all(st.session_state)),
        )


# -----------------------------------------------------------------------------
# Question-oriented analysis subtabs
# -----------------------------------------------------------------------------


def _draw_distribution(
    groups: dict[str, np.ndarray],
    *,
    measure_label: str,
    distribution_kind: str,
    colors: Sequence[str],
    fonts: dict[str, Any],
) -> None:
    """Use the existing arrays directly. Only stack them for a download."""
    fig = make_distribution_figure(
        groups,
        metric_label=measure_label,
        kind=distribution_kind,
        colors=colors,
        **fonts,
    )
    _chart(
        fig,
        code=Chart(
            groups,
            kind="distribution",
            measure_label=measure_label,
            distribution_kind=distribution_kind,
            colors=colors,
            **fonts,
        ),
    )


def _draw(chart: Chart) -> go.Figure:
    """Draw the same call that the code panel will reproduce."""
    fig = chart.draw()
    label = (
        chart.options.get("measure_label")
        if chart.options["kind"] == "profile"
        else None
    )
    _chart(fig, measure_label=label, code=chart)
    return fig


def _chart(
    fig: go.Figure,
    *,
    measure_label: str | None = None,
    code: Chart | None = None,
) -> None:
    """Render a non-spatial Plotly figure stretched to the column width."""
    title = figure_alt(fig, "Corpus analysis chart")
    # Profiles name the text on the chart. Include the measure for screen
    # readers and for saved figures, which the publication editor names here.
    if measure_label:
        title = f"{measure_label} · {title}"
    from . import publication_ui

    key = publication_ui.chart_key(fig)
    host = st.container()
    # A chart, no screen coordinates: not one for `render_true_scale_chart`.
    host.plotly_chart(
        fig,
        width="stretch",
        config={**PLOTLY_CONFIG},
        alt=title,
        key=f"corpus_{key}",
    )
    context_menu.render(
        host, [_chart_menu(fig, f"corpus_{key}", key)], key=f"context_menu_{key}"
    )
    context_menu.forget_instances("context_menu_chart_", keep=_CHART_MENUS_KEPT)
    publication_ui.render(fig, title=title, kind="chart", key=key)
    if code is not None:
        corpus_code_ui.render(code, key=key)


#: How many Corpus charts' menus session state keeps: the charts a section
#: draws at once, with room to spare. Each chart's menu is an instance of its
#: own, keyed by what the chart shows, so stepping through readers adds one.
_CHART_MENUS_KEPT = 24


def _value_axis(fig: go.Figure) -> str | None:
    """The axis a point's value is read on, for a chart of dots, lines or bars
    (``"x"`` for horizontal bars); ``None`` for a distribution, whose hover
    names several statistics at once."""
    traces = list(fig.data)
    if not traces or any(t.type not in {"scatter", "scattergl", "bar"} for t in traces):
        return None
    horizontal = all(
        t.type == "bar" and getattr(t, "orientation", None) == "h" for t in traces
    )
    # A dot-and-range chart lists its rows down y by position, named by y's
    # tick labels, and puts the value on x.
    rows_down_y = fig.layout.yaxis.ticktext is not None
    return "x" if horizontal or rows_down_y else "y"


def _chart_menu(fig: go.Figure, chart_key: str, workspace: str) -> context_menu.Menu:
    """A Corpus chart's right-click menu: copy the value under the pointer,
    the chart's data as CSV or the chart as an image, or open its export
    workspace (``workspace``, `publication_ui.render`'s key)."""

    def prepare() -> None:
        st.session_state[f"prepare_figure_{workspace}"] = True

    axis = _value_axis(fig)
    return context_menu.Menu(
        chart_key,
        "This chart",
        [
            context_menu.Item("copy_value", "Copy value", lambda: None, copy_point=axis)
            if axis
            else None,
            None,
            context_menu.Item(
                "copy_csv", "Copy chart data as CSV", lambda: None, copy_chart="csv"
            ),
            context_menu.Item(
                "copy_image", "Copy chart as image", lambda: None, copy_chart="image"
            ),
            context_menu.Item("prepare", "Prepare figure for export…", prepare),
        ],
    )


#: The Scanpath trial whose text Per text last opened on.
_PTEXT_SEEDED_FROM = "_ptext_seeded_from"


def _scanpath_trial_text(words: pd.DataFrame, text_col: str) -> Hashable | None:
    """The text of the trial the Scanpath view shows, while it is new to Per
    text — ``None`` once Per text has opened on it (so a text picked here is
    kept) or when the pool does not hold it."""
    selected = st.session_state.get(SINGLE_TRIAL_ID)
    if selected is None or st.session_state.get(_PTEXT_SEEDED_FROM) == selected:
        return None
    st.session_state[_PTEXT_SEEDED_FROM] = selected
    # A reading key, or a trial id alone, which names no participant.
    participant, trial = split_reading_key(selected)
    for col in ("unique_trial_id", "trial_id"):
        if col in words.columns:
            ids = words[col]
            # Compare as the column stores it; a string copy of a corpus-sized
            # column is only made when the types differ.
            same = ids == trial
            if not same.any():
                same = ids.astype(str) == str(trial)
            same = same.to_numpy().copy()
            if participant is not None and "participant_id" in words.columns:
                # That reader's rows of the id only — read off the rows
                # the id matched, not the whole column.
                rows = np.flatnonzero(same)
                readers = words["participant_id"].iloc[rows].astype(str)
                same[rows] = readers.to_numpy() == participant
            texts = words.loc[same, text_col].dropna().unique()
            if len(texts):
                # A trial id alone that several participants share can name
                # different texts: then it is ambiguous here, so don't guess.
                return cast("Hashable", texts[0]) if len(texts) == 1 else None
    return None


_NO_TEXT_IDS = (
    "These word rows have no text IDs. Map a Text ID or choose another dataset."
)


def _text_picker(
    words: pd.DataFrame,
    *,
    key: str,
    host: DeltaGenerator | ModuleType | None = None,
    label: str = "Text",
    follow_scanpath: bool = False,
) -> tuple[str, Hashable] | None:
    """Pick one text that the readings in scope can identify in common:
    ``(text_col, text_id)``, or ``None`` after saying why there is none.

    ``follow_scanpath`` opens on the text of the trial last viewed in Scanpath,
    when the pool holds it."""
    host = host or st
    text_col = text_column(words, trial_fallback=True)
    if words.empty or "word_id" not in words.columns:
        st.info("These readings have no word rows with word IDs.")
        return None
    if not carries_mapped_text(words):
        host.caption(
            "These IDs come from Trial ID. Map a Text ID in the Words table to match passages across readers."
        )
    if text_col is None:
        st.info(_NO_TEXT_IDS)
        return None
    counts = text_read_counts(words, text_col)
    if not counts.empty:
        labels = {
            f"{row.text}  ({plural(cast('int', row.n_participants), 'participant')})": row.text
            for row in counts.itertuples()
        }
        if follow_scanpath:
            _follow_scanpath_text(words, text_col, labels, key=key)
        drop_stale(key, list(labels))
        chosen = corpus_navigation.edit_corpus_option(
            host.selectbox,
            label,
            options=list(labels),
            key=key,
            owner=corpus_navigation.section_owner,
        )
        text_id = labels[cast("str", chosen)]
    else:
        vals = sorted(words[text_col].dropna().astype(str).unique())
        if not vals:
            st.info(_NO_TEXT_IDS)
            return None
        drop_stale(key, vals)
        text_id = corpus_navigation.edit_corpus_option(
            host.selectbox,
            label,
            options=vals,
            key=key,
            owner=corpus_navigation.section_owner,
        )
    if text_id is None or not _names_a_common_text(words, text_col, text_id):
        return None
    return text_col, cast("Hashable", text_id)


def _follow_scanpath_text(
    words: pd.DataFrame, text_col: str, labels: Mapping[str, object], *, key: str
) -> None:
    """Open `_text_picker` (its options ``labels``) on the text of the trial the
    Scanpath view shows, or on the text an Overview link asked for."""
    current = _scanpath_trial_text(words, text_col)
    current = st.session_state.pop(corpus_overview.PENDING_TEXT, current)
    if current is not None:
        wanted = next((k for k, v in labels.items() if v == current), None)
        if wanted is not None:
            st.session_state[key] = wanted


def _names_a_common_text(words: pd.DataFrame, text_col: str, text_id: object) -> bool:
    """Whether ``text_id`` names one text, saying why not when it doesn't.

    An ID that falls back to the trial ID names a text only for one reading;
    readings sharing it may have read different texts."""
    if TEXT_ID_MAPPED not in words or words[TEXT_ID_MAPPED].fillna(False).all():
        return True
    readings = words.loc[
        words[text_col] == text_id,
        words.columns.intersection([*_TRIAL_KEY_COLUMNS, TEXT_ID_MAPPED]),
    ]
    if (
        not readings[TEXT_ID_MAPPED].fillna(False).all()
        and len(trial_keys(readings)) != 1
    ):
        st.info(
            "These readings share an ID, but their Words table does not identify a common text. "
            "Use **Edit filters** to isolate one reading, or map a **Text ID** to compare readings."
        )
        return False
    return True


def _screen_picker(
    words: pd.DataFrame,
    text: tuple[str, Hashable],
    *,
    key: str,
    text_key: str,
    host: DeltaGenerator | ModuleType | None = None,
) -> Hashable | None:
    """Pick which screen of a multipart text the per-text views describe.

    Returns the chosen ``screen_id``, or ``None`` when the text is a single
    screen — which is every dataset without screen identity, where no
    control renders and the aggregation helpers ignore the argument.

    It has to be a *pick*, not a pooled "all screens": a ``word_id`` is unique
    only within a screen, and the stimulus view draws word **boxes**, which are
    measured against their own screen's origin. Pooling would stack two canvases.
    ``text`` is the ``(text_col, text_id)`` pair `_text_picker` returns.
    """
    options = corpus_overview.profile_screens(words, frame_fingerprint(words), *text)
    if len(options) < 2:
        return options[0] if options else None
    host = host or st
    drop_stale(key, options)
    editor = ModelMenu(owner=partial(dataset_owner, text_key))
    return editor.draw(
        host.selectbox,
        "Screen",
        options=options,
        vocabulary=tuple(options),
        key=key,
        help="Choose one screen at a time. The same Word ID can refer to different "
        "words on different screens.",
    )


def _word_version_picker(
    words: pd.DataFrame, where: _TextKey, *, key: str, parents: tuple[str, ...]
) -> tuple[int | None, _Readings | None, str | None]:
    """Pick which word version of a text's screen (``where``) the per-text
    views pool.

    Returns the index, readings and content ID of the chosen :func:`word_versions` entry, or
    three blanks when every reading saw the same words, where no control
    renders. A word id is one word only among readers who saw the same words
    (an answer order drawn per reader, feedback on the reader's own answer),
    so the views pool one version at a time, the most-read one first.
    """
    by_content = _c_word_versions(words, where)
    if len(by_content) < 2:
        return None, None, None
    versions = list(by_content.values())
    content = list(by_content)
    options = [
        json.dumps([str(where.text_id), str(where.screen), identifier])
        for identifier in content
    ]

    indices = {option: index for index, option in enumerate(options)}

    def label(index: int) -> str:
        readings = versions[index]
        people = list(dict.fromkeys(str(reading[0]) for reading in readings))
        named = ", ".join(people[:3]) + (
            f" +{len(people) - 3}" if len(people) > 3 else ""
        )
        return f"Version {index + 1} · {len(readings)} reading(s) · {named}"

    labels = {option: label(index) for option, index in indices.items()}
    drop_stale(key, [None, *options])
    chosen = ModelMenu(owner=partial(dataset_owner, *parents)).draw(
        st.selectbox,
        "Word version",
        options=options,
        index=None,
        placeholder="Most common version (Version 1)",
        vocabulary=tuple(labels.items()),
        format_func=labels.__getitem__,
        key=key,
        help="Each distinct set of words on this screen is a version. A missing "
        "word, a different spelling or a changed word ID counts. Clear this choice "
        "to follow the most common version as you filter. Choose a version "
        "to keep its wording in the analysis recipe.",
    )
    if chosen is None:
        return 0, versions[0], None
    index = indices[chosen]
    return index, versions[index], content[index]


def _participant_picker(
    words: pd.DataFrame | None,
    fixations: pd.DataFrame,
    *,
    key: str,
    host: DeltaGenerator | ModuleType | None = None,
    label: str = "Participant",
) -> str | None:
    host = host or st
    options = sorted(_cohort_reader_ids(fixations, words))
    if not options:
        return None
    drop_stale(key, options)
    return corpus_navigation.edit_corpus_option(
        host.selectbox,
        label,
        options=options,
        key=key,
        owner=corpus_navigation.section_owner,
    )


def _percentile_among_others(
    cohort: pd.DataFrame | None, participant_id: Hashable, column: str, value: object
) -> tuple[float | None, int]:
    """Where ``value`` falls among the *other* readers' values of ``column``.

    Returns ``(percentile, n)``: the share (0–100) of the other readers with a
    value for this measure whose value is lower, and how many such readers
    there are. The selected reader is left out, so with nobody else to compare
    against the percentile is ``None`` (``n == 0``) rather than a rank against
    themselves.
    """
    if (
        cohort is None
        or column not in getattr(cohort, "columns", [])
        or "participant_id" not in cohort.columns
    ):
        return None, 0
    others = cohort.loc[
        cohort["participant_id"].astype(str) != str(participant_id), column
    ]
    others = pd.to_numeric(others, errors="coerce").dropna()
    if others.empty or value is None or pd.isna(value):
        return None, int(others.size)
    return float((others < value).mean() * 100.0), int(others.size)


def _ordinal(number: int) -> str:
    """``1`` → ``1st``, ``12`` → ``12th``, ``22`` → ``22nd``."""
    if 10 <= number % 100 <= 20:
        return f"{number}th"
    suffix = {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
    return f"{number}{suffix}"


_Scope = TypeVar("_Scope")


@dataclass(frozen=True)
class CorpusView(Generic[_Scope]):
    """One entry of a Corpus Analysis tab's View menu.

    ``name`` is the menu's value: the string the tab's View widget, the recipes
    and the Overview's profile links carry. ``title`` is what the menu shows
    when it differs. A ``computed`` view works its numbers out from the
    fixations, so it is offered only with `computed_measures_enabled`.
    """

    name: str
    render: Callable[[_Scope], None]
    title: str | None = None
    computed: bool = False


def _view_menu(
    host: DeltaGenerator, views: tuple[CorpusView[_Scope], ...], *, key: str
) -> CorpusView[_Scope]:
    """Draw a tab's View menu over the views this build offers; return the chosen one."""
    shown = {v.name: v for v in views if computed_measures_enabled() or not v.computed}
    drop_stale(key, list(shown))
    name = edit_model(
        host.selectbox,
        "View",
        options=list(shown),
        vocabulary=tuple((v.name, v.title) for v in shown.values()),
        key=key,
        format_func=lambda option: shown[option].title or option,
    )
    return shown[cast("str", name)]


@dataclass(frozen=True, eq=False)
class _TextScope:
    """What Per text's views share: the text and screen chosen, and where the
    measure picker (``top[1]``) and the chart settings (``options``) go."""

    ctx: CorpusContext
    view: str
    text_col: str
    text_id: Any
    screen_id: Any
    fkey: Any
    top: list[Any]
    options: Any
    #: The word version chosen (``word_versions``' index and its readings),
    #: or ``None`` where every reading saw the same words.
    version_index: int | None = None
    version: _Readings | None = None
    version_id: str | None = None

    @property
    def where(self) -> _TextKey:
        """The cached tables' key for the text, screen and word version."""
        return _TextKey(
            self.text_col, self.text_id, self.fkey, self.screen_id, self.version_index
        )

    def recipe(self, **choices: object) -> dict[str, Any]:
        """A table's recipe: the view, the text and screen, the word version
        (by content) where readers saw different words, and
        ``choices``."""
        return {
            "view": self.view,
            "text": (self.text_col, self.text_id),
            "screen": self.screen_id,
            **({"word_version": self.version_id} if self.version_id else {}),
            **choices,
        }

    def per_reader_word(
        self, m: _MeasureChoice, *, keep_missing: bool = False
    ) -> pd.DataFrame:
        return _c_per_reader_word(
            self.ctx.words, self.where, m.key(), self.version, keep_missing=keep_missing
        )

    def cohort_profile(
        self, m: _MeasureChoice, spread: str, min_readers: int
    ) -> pd.DataFrame:
        return _c_cohort_profile(
            self.ctx.words, self.where, m.key(spread), min_readers, self.version
        )

    def contributions(self, m: _MeasureChoice) -> pd.DataFrame:
        return reading_word_contributions(
            self.ctx.words,
            self.text_col,
            self.text_id,
            m.measure,
            normalize=m.normalize,
            screen_id=self.screen_id,
            version=self.version,
        )


def _text_measure(
    t: _TextScope, *, per_reader: bool = False, normalizes: bool = True
) -> _MeasureChoice | None:
    """Per text's measure, aggregate and z-score choices, under a caption
    saying what one plotted value is.

    A ``per_reader`` view plots one value per participant and word. Normalization
    is per participant, so a view of one aggregate tint per word
    (``normalizes=False``) disables the toggle rather than show an inert control.
    """
    measure = _measure_picker(
        t.top[1], t.ctx.words, t.ctx.fixations, key="ptext_measure", offer="per word"
    )
    if measure is None:
        return None
    agg = _aggregate_select(
        t.options,
        key="ptext_agg",
        help_text="How values are combined: a participant's repeated trials of "
        "this text, then each word's values across participants.",
    )
    normalize = _normalize_toggle(
        t.options, key="ptext_norm", disabled=measure.is_rate or not normalizes
    )
    # The cohort profile carries the aggregate and spread in its subtitle.
    if t.view == "Cohort profile":
        if normalize:
            st.caption(_Z_NOTE.strip())
    else:
        st.caption(
            f"**{t.view}** · "
            + (
                f"Each value is one participant on one word (the {agg} of their "
                "trials of this text)."
                if per_reader
                else f"Each word's value is the {agg} across its participants."
            )
            + (_Z_NOTE if normalize else ""),
        )
    return _MeasureChoice(measure, agg, normalize)


def _render_text_rates(t: _TextScope) -> None:
    """Skip / regression rate: each word's share of skips and regressions in."""
    words = t.ctx.words
    flags = {"first_pass_skip_flag", "regression_in_flag"}
    computed = not flags & set(words.columns) and computed_measures_enabled()
    fkey: object = t.fkey
    if computed:
        # The summaries elsewhere on the page compute their rates from the
        # fixations; with nothing supplied, this view does the same.
        fkey = (t.fkey, frame_fingerprint(t.ctx.fixations))
        with loading.card(
            st.empty(),
            key="corpus_text_rates",
            title="Measuring the readings",
            reveal_on_work=True,
        ):
            words = _c_text_measured_words(
                words, t.ctx.fixations, t.text_col, t.text_id, *fkey
            )
    if not flags & set(words.columns):
        st.info(
            "The Words table has no skip or regression-in flag mapped. To see a "
            "rate, map the corresponding column or choose a dataset that "
            "includes it."
        )
        return
    rates = [
        name
        for column, name in (
            ("first_pass_skip_flag", "Skip rate"),
            ("regression_in_flag", "Regression-in rate"),
        )
        if column in words
    ]
    t.top[1].markdown(" · ".join(rates))
    min_readers = _min_readers_input(t.options, key="ptext6_min")
    rate = _c_word_rate(words, t.where._replace(fkey=fkey), min_readers, t.version)
    if computed:
        st.caption(
            "Computed from the fixations: the dataset brings no skip or "
            "regression flag of its own."
        )
    rate = _apply_rate_min_readers(st, rate, min_readers)
    _draw(Chart(rate, kind="rates", **t.ctx.fonts))
    _download_tidy(
        st,
        rate,
        name=f"word_rates_{t.text_id}.csv",
        key="dl_ptext6",
        recipe=t.recipe(
            min_readers=min_readers,
            **({"flags": "computed from fixations"} if computed else {}),
        ),
    )


def _render_text_profiles(t: _TextScope) -> None:
    """Per-participant profiles: one small profile per participant."""
    m = _text_measure(t, per_reader=True)
    if m is None:
        return
    overlay = corpus_navigation.edit_corpus_option(
        t.options.checkbox,
        f"Cohort {m.agg}",
        value=True,
        key="ptext1_overlay",
    )
    per = t.per_reader_word(m)
    plotted = per
    if overlay:
        cohort = t.cohort_profile(m, "SD", 1)
        # Keep the entire cohort series, including words at which no reader
        # supplied a value. These rows break the line across missing words.
        if not cohort.empty:
            plotted = pd.concat([per, cohort[["word_id", "value"]]], ignore_index=True)
    _draw(
        Chart(
            plotted,
            kind="readers",
            measure_label=m.measure.value_label(normalize=m.normalize),
            aggregate=m.agg,
            **t.ctx.fonts,
        )
    )
    _download_tidy(
        st,
        per,
        name=f"per_reader_{m.measure.key}_{t.text_id}.csv",
        key="dl_ptext1",
        recipe=t.recipe(**m.choices()),
    )


def _render_text_heatmap(t: _TextScope) -> None:
    """Word × participant heatmap: every participant's value on every word."""
    m = _text_measure(t, per_reader=True)
    if m is None:
        return
    per = t.per_reader_word(m, keep_missing=True)
    _draw(
        Chart(
            per,
            kind="matrix",
            series_col="participant_id",
            row_label=active_all(st.session_state).field_label("participant_id"),
            measure_label=m.measure.value_label(normalize=m.normalize),
            colorscale=t.ctx.viz_settings.get(
                "heatmap_colorscale", DEFAULT_HEATMAP_COLORSCALE
            ),
            **t.ctx.fonts,
        )
    )
    _download_tidy(
        st,
        per,
        name=f"word_reader_{m.measure.key}_{t.text_id}.csv",
        key="dl_ptext2",
        recipe=t.recipe(**m.choices()),
    )


def _profile_subject(text_id: object, screen_id: object | None, word_count: int) -> str:
    """Identify the profiled passage even when the figure leaves the app."""
    subject = f"Text {text_id}"
    if screen_id is not None:
        subject += f" · {screen_id} · {plural(word_count, 'word')}"
    return subject


def _render_text_cohort_profile(t: _TextScope) -> None:
    """Cohort profile: each word's value across participants, with its spread."""
    m = _text_measure(t)
    if m is None:
        return
    measure = m.measure
    spread = corpus_navigation.edit_corpus_option(
        t.options.selectbox,
        "Spread",
        options=_SPREAD_OPTIONS,
        key="ptext3_spread",
        help="The band drawn around each word's value across participants: "
        "SD, SEM, IQR or a 95% bootstrap confidence interval. None draws no band.",
    )
    _spread_note(t.options, spread, m.agg)
    min_readers = _min_readers_input(t.options, key="ptext3_min")
    prof = t.cohort_profile(m, spread, min_readers)
    # For a single reader throughout, the figure explains the missing band.
    if (
        spread != NO_SPREAD
        and not prof.empty
        and prof["n"].eq(1).any()
        and prof["n"].gt(1).any()
    ):
        st.caption(
            "The band compares readers at each word. A word with only one reader has a value but no between-reader spread."
        )
    supported = _apply_min_readers(st, prof, min_readers)
    if not supported.empty:
        supported = supported[supported["enough"]]
    if supported.empty:
        if t.screen_id is not None:
            st.caption(f"{t.screen_id} · {plural(len(prof), 'word')} on this screen")
        if prof.empty:
            st.info(
                "There are no words with Word IDs in this selection. Choose another text or screen."
            )
        elif not prof["n"].gt(0).any():
            st.info(
                f"No word has a recorded value for {measure.label} in this selection. Choose another measure or inspect the readings below."
            )
        else:
            st.info(
                "No word meets **Min participants per word**. Lower it in **Chart settings** or include more readers with **Edit filters**."
            )
    figure = None
    if not supported.empty:
        measure_label = measure.value_label(normalize=m.normalize)
        layout = chart_layout(
            t.ctx.layout_host, key="ptext3", kind="profile", fonts=t.ctx.fonts
        )
        series = f"Cohort ({measure.value_label(normalize=True) if m.normalize and not measure.is_rate else measure.label})"
        fig = _draw(
            Chart(
                prof.assign(series=series),
                kind="profile",
                measure_label=measure_label,
                subject=_profile_subject(t.text_id, t.screen_id, len(prof)),
                spread_label="95% bootstrap CI"
                if effective_spread(spread, m.agg) == "Bootstrap CI"
                else spread,
                aggregate=m.agg,
                colors=t.ctx.colors,
                **layout.fonts,
                **layout.style.to_mapping(),
            )
        )
        figure = layout.figure(
            fig,
            columns=list(supported.columns),
            colors=t.ctx.colors,
            measure_label=measure_label,
        )
    choices = {**m.choices(), "spread": spread, "min_readers": min_readers}
    _download_tidy(
        st,
        supported,
        name=f"cohort_profile_{measure.key}_{t.text_id}.csv",
        key="dl_ptext3",
        recipe=t.recipe(**choices, figure=figure),
    )
    _render_profile_readings(t, m, prof)
    _render_profile_revisions(t, m, supported, choices)


def _render_profile_readings(
    t: _TextScope, m: _MeasureChoice, prof: pd.DataFrame
) -> None:
    """The cohort profile's "Readings behind a word": one word's source values."""
    detail = st.expander(
        "Readings behind a word", key="ptext3_readings", on_change="rerun"
    )
    if not detail.open or prof.empty:
        return
    labels = prof.set_index("word_id")["word_text"].to_dict()
    drop_stale("ptext3_inspect_word", list(labels))
    word = corpus_navigation.edit_corpus_option(
        detail.selectbox,
        "Word to inspect",
        options=list(labels),
        format_func=lambda wid: f"{wid} · {labels[wid]}",
        key="ptext3_inspect_word",
    )
    contributions = t.contributions(m)
    rows = contributions[contributions["word_id"] == word].copy()
    reader_values = t.per_reader_word(m)
    reader_values = reader_values[reader_values["word_id"] == word].set_index(
        "participant_id"
    )["value"]
    rows["reader_value"] = rows["participant_id"].map(reader_values)
    detail.caption(
        f"Source values use {m.measure.unit or 'the recorded scale'}. Reader values combine repeated readings by {m.agg}."
    )
    with detail:
        _render_trials_with_open_button(rows, None, key="ptext3_readings", word_id=word)


def _render_profile_revisions(
    t: _TextScope, m: _MeasureChoice, supported: pd.DataFrame, choices: dict[str, Any]
) -> None:
    """The cohort profile's snapshot, and its comparison with an earlier one."""
    audit = st.expander(
        "Compare profile revisions", key="ptext3_revisions", on_change="rerun"
    )
    if not audit.open:
        return
    from ..dataio.cohort_audit import compare_profiles, profile_snapshot

    context = _RECIPE_CONTEXT.get() or {}
    written = _tidy_csv(supported, active_all(st.session_state).identity())
    choices = analysis_choices(
        text=(t.text_col, t.text_id),
        screen=t.screen_id,
        word_version=t.version_id,
        **choices,
    )
    snapshot = profile_snapshot(
        t.contributions(m),
        supported,
        written,
        {**choices, "filters": context.get("trial_filters", [])},
    )
    audit.caption(
        "This file contains participant and reading IDs, words and individual observations."
    )
    audit.download_button(
        "Download profile snapshot",
        data=json.dumps(snapshot, ensure_ascii=False),
        file_name="cohort_snapshot.json",
        mime="application/json",
        on_click="ignore",
    )
    prior = audit.file_uploader(
        "Earlier profile snapshot",
        type=["json"],
        key="ptext3_earlier",
        max_upload_size=upload_limit_mb(),
    )
    if prior is None:
        return
    try:
        changes, note = compare_profiles(json.loads(prior.getvalue()), snapshot)
    except (UnicodeError, ValueError) as exc:
        audit.error(str(exc))
        return
    audit.caption(note)
    if not changes.empty:
        audit.dataframe(changes, hide_index=True)
    else:
        audit.caption("Reading membership and contributions are identical.")


def _render_text_stimulus(t: _TextScope) -> None:
    """Measure on the stimulus: the text's words tinted by their aggregate value."""
    m = _text_measure(t, normalizes=False)
    if m is None:
        return
    ctx, measure = t.ctx, m.measure
    viz_settings = ctx.viz_settings
    revisions = _c_stimulus_layouts(ctx.words, t.where, t.version)
    chosen = None
    if len(revisions) > 1:
        st.warning(
            "This text's word boxes differ across readings. Choose the layout to include in the figure."
        )
        # A layout chosen for another text or screen names no option here.
        drop_stale("ptext_stimulus_revision", list(revisions))
        chosen = corpus_navigation.edit_corpus_option(
            st.selectbox,
            "Word layout, by representative reading",
            options=list(revisions),
            index=None,
            format_func=lambda k: (
                f"{' / '.join(map(str, k))} · {len(revisions[k])} reading(s)"
            ),
            key="ptext_stimulus_revision",
        )
        if chosen is None:
            return
    agg_words = _c_word_box_aggregate(
        ctx.words,
        t.where,
        _MeasureKey(measure.key, m.agg),
        tuple(revisions[chosen]) if chosen else None,
        t.version,
    )
    if agg_words.empty:
        st.info("This text has no word geometry to tint.")
        return
    # Cached as a grid panel is, keyed on the tinted words and every option,
    # so a rerun that changes neither reuses the figure.
    fonts = dict(
        canvas_width=int(ctx.canvas_width),
        base_font_size=int(ctx.base_font_size),
        font_family=ctx.font_family,
    )
    settings = dict(
        canvas_height=int(ctx.canvas_height),
        column_labels=active_figure_labels(st.session_state, words=agg_words.columns),
        show_text=viz_settings.get("show_labels", True),
        heatmap_norm=viz_settings.get("heatmap_norm", "Linear"),
        marker_size_range=viz_settings.get(
            "marker_size_range", DEFAULT_MARKER_SIZE_RANGE
        ),
        **{
            name: viz_settings.get(name, field_default(name))
            for name in INDEX_LABEL_OPTIONS
        },
        **{
            key: viz_settings.get(key, default)
            for key, default in COLORBAR_DEFAULTS.items()
        },
        heatmap_colorscale=viz_settings.get(
            "heatmap_colorscale", DEFAULT_HEATMAP_COLORSCALE
        ),
        text_color=viz_settings.get("text_color", WORD_LABEL_COLOR),
        redact_text=viz_settings.get("redact_text", False),
        background_color=viz_settings.get("background_color"),
        line_spacing=ctx.line_spacing,
        scale_text_to_boxes=ctx.scale_text_to_boxes,
        fit_to_monitor=viz_settings.get("fit_to_monitor", True),
        crop_margin=viz_settings.get("crop_margin"),
        x_range=viz_settings.get("x_range"),
        y_range=viz_settings.get("y_range"),
    )
    if chosen:
        settings["representative_reading"] = [str(v) for v in chosen]
    fig = panel_figure(
        agg_words, pd.DataFrame(), stimulus_options(measure.axis_label, settings, fonts)
    )
    if chosen:
        fig.update_layout(
            meta={**(fig.layout.meta or {}), "representative_reading": list(chosen)}
        )
        st.caption(
            f"Stimulus layout from {md_literal(str(chosen[0]))} / {md_literal(str(chosen[1]))}."
        )
    render_true_scale_chart(fig, key="ptext_stimulus")
    from . import publication_ui

    publication_ui.render(
        fig,
        title=f"{measure.axis_label} · {t.text_id}",
        kind="chart",
        key="ptext_stimulus",
    )
    corpus_code_ui.render(
        Chart(
            agg_words,
            kind="stimulus",
            measure_label=measure.axis_label,
            stimulus_settings=settings,
            **fonts,
        ),
        key="ptext_stimulus",
    )
    values = agg_words[["word_id", "value"]]
    if chosen:
        values = values.assign(
            representative_participant=chosen[0], representative_trial=chosen[1]
        )
    _download_tidy(
        st,
        values,
        name=f"stimulus_{measure.key}_{t.text_id}.csv",
        key="dl_ptext4",
        recipe=t.recipe(measure=measure, aggregation=m.agg),
    )


#: The lines Measure vs feature draws over its dots, by the menu's names.
_FEATURE_LINE_NAMES = {"trend": "Straight trend", "mean": "Mean", "none": "None"}


def _pooled_feature_words(
    t: _TextScope, m: _MeasureChoice, feature_col: str, host: DeltaGenerator
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Every text's words for Measure vs feature, on the screen picked in
    ``host``, and the choices its recipe records in place of one text's."""
    screen = corpus_characteristics.screen_choice(
        host,
        t.ctx.words,
        key="ptext5_screen",
        help="Keep the words of one screen of each text, such as its passage "
        "without the question after it.",
    )
    with loading.card(
        st.empty(),
        key="corpus_pooled_feature",
        title="Averaging each word across participants",
        reveal_on_work=True,
    ):
        df = _c_pooled_word_feature(
            t.ctx.words, t.fkey, t.text_col, m.key(), feature_col, screen
        )
    texts = int(df[t.text_col].nunique())
    st.caption(
        f"{plural(len(df), 'word')} from {plural(texts, 'text')}. Each dot is one "
        "word in one text."
        + (f" Only the {md_literal(screen)} screens." if screen else "")
        + (
            f" {plural(left_out, 'reading')} of texts whose readers saw different "
            "words are left out: each text shows the words most of them saw."
            if (left_out := df.attrs.get("readings_left_out", 0))
            else ""
        )
    )
    return df, {"view": t.view, "all_texts": t.text_col, "screen": screen}


def _feature_marks(host: DeltaGenerator, df: pd.DataFrame) -> dict[str, Any]:
    """The line over a numeric feature's dots, and whether they are spread
    sideways, as ``plot_corpus_figure``'s keywords."""
    line = corpus_navigation.edit_corpus_option(
        host.selectbox,
        "Line",
        options=list(_FEATURE_LINE_NAMES),
        format_func=_FEATURE_LINE_NAMES.__getitem__,
        key="ptext5_line",
        help="Straight trend: the least-squares line, with Pearson r. Mean: the "
        "mean of the words at each whole number, or in equal steps of the "
        "feature. A step with fewer than 3 words, or 1 in 2,000 of them, has none.",
    )
    values = pd.to_numeric(df["feature"], errors="coerce").dropna()
    whole = not values.empty and bool((values == values.round()).all())
    jitter = corpus_navigation.edit_corpus_option(
        host.toggle,
        "Spread dots sideways",
        key="ptext5_jitter",
        disabled=not whole,
        help="For a feature counted in whole numbers, such as word length: draws "
        "each dot up to 0.3 to either side, so that dots hide each other less. "
        "The line and the values shown on hover stay as recorded.",
    )
    jitter = bool(jitter) and whole
    if jitter:
        st.caption(
            "Dots are spread sideways around each whole number so that they "
            "hide each other less."
        )
    return {"feature_line": line, "feature_jitter": jitter}


def _render_text_feature(t: _TextScope) -> None:
    """Measure vs feature: each word's value against a linguistic feature, in
    one text or in all of them."""
    m = _text_measure(t)
    if m is None:
        return
    feats = available_features(t.ctx.words)
    if not feats:
        st.info(
            "No linguistic features in this dataset: the view reads "
            "`gpt2_surprisal`, `wordfreq_frequency`, `word_length` and "
            "`universal_pos`, and counts each word's letters from its text."
        )
        return
    drop_stale("ptext5_feat", list(feats))
    pickers = st.container(horizontal=True, vertical_alignment="bottom")
    feat_label = corpus_navigation.edit_corpus_option(
        pickers.selectbox,
        "Feature",
        options=list(feats),
        key="ptext5_feat",
        width=280,
    ) or next(iter(feats))
    pooled = (
        corpus_navigation.edit_corpus_option(
            pickers.segmented_control,
            "Words of",
            options=["This text", "All texts"],
            key="ptext5_words",
            default="This text",
            required=True,
            help="All texts puts the words of every text in the selection on one "
            "chart, whichever text is picked above.",
        )
        == "All texts"
    )
    feature_col, categorical = feats[feat_label]
    if feature_col in COMPUTED_FEATURES and feature_col not in t.ctx.words.columns:
        st.caption(
            f"{feat_label} is counted from the words: letters in any script, "
            "without punctuation or digits. A word with no letter, such as a "
            "number, is left out."
        )
    if pooled:
        df, scope = _pooled_feature_words(t, m, feature_col, pickers)
    else:
        df = _c_word_feature(t.ctx.words, t.where, m.key(), feature_col, t.version)
        scope = t.recipe()
    measure_label = m.measure.value_label(normalize=m.normalize)
    drawn = {} if categorical else _feature_marks(t.options, df)
    layout = chart_layout(
        t.ctx.layout_host,
        key="ptext5",
        kind="feature",
        fonts=t.ctx.fonts,
        marks=not categorical,
    )
    fig = _draw(
        Chart(
            df,
            kind="feature",
            measure_label=measure_label,
            feature_label=feat_label,
            categorical=categorical,
            **drawn,
            colors=t.ctx.colors,
            **layout.fonts,
            **layout.style.to_mapping(),
        )
    )
    figure = (
        layout.figure(
            fig,
            columns=list(df.columns),
            colors=t.ctx.colors,
            measure_label=measure_label,
            feature_label=feat_label,
            categorical=categorical,
            **drawn,
        )
        if not df.empty
        else None
    )
    _download_tidy(
        st,
        df,
        name=f"feature_{m.measure.key}_{feature_col}_"
        f"{'all_texts' if pooled else t.text_id}.csv",
        key="dl_ptext5",
        recipe={**scope, **m.choices(), "feature": feat_label, "figure": figure},
    )


#: Per text's views, in menu order.
_TEXT_VIEWS: tuple[CorpusView[_TextScope], ...] = (
    CorpusView("Cohort profile", _render_text_cohort_profile),
    CorpusView("Per-participant profiles", _render_text_profiles),
    CorpusView("Word × participant heatmap", _render_text_heatmap),
    CorpusView("Measure on the stimulus", _render_text_stimulus),
    CorpusView("Measure vs feature", _render_text_feature),
    CorpusView("Skip / regression rate", _render_text_rates),
)


def render_per_text_tab(ctx: CorpusContext) -> None:
    """*What does this text look like?* — one text, many readers."""
    words = ctx.words
    if words.empty or "word_id" not in words.columns:
        st.info("Per-text views need a Words table (word ids + reading measures).")
        return
    fkey = frame_fingerprint(words)
    multipart = has_screen_identity(words)
    top = st.columns(
        [2, 3, 1, 2] if multipart else [2, 3, 2], vertical_alignment="bottom"
    )
    text = _text_picker(words, key="ptext_text", host=top[0], follow_scanpath=True)
    if text is None:
        return
    text_col, text_id = text
    screen_id = (
        _screen_picker(
            words, text, key="ptext_screen", text_key="ptext_text", host=top[2]
        )
        if multipart
        else None
    )
    version_index, version, version_id = _word_version_picker(
        words,
        _TextKey(text_col, text_id, fkey, screen_id),
        key="ptext_word_version",
        parents=("ptext_text", "ptext_screen"),
    )
    options = _chart_settings(top[-1])
    view = _view_menu(options, _TEXT_VIEWS, key="ptext_view")
    view.render(
        _TextScope(
            ctx,
            view.name,
            text_col,
            text_id,
            screen_id,
            fkey,
            top,
            options,
            version_index,
            version,
            version_id,
        )
    )


@dataclass(frozen=True, eq=False)
class _ReaderScope:
    """What Per participant's views share: the participant, and where the
    measure picker (``measure_host``) and the chart settings go."""

    ctx: CorpusContext
    view: str
    pid: Any
    measure_host: Any
    settings: Any
    prepared: pd.DataFrame | None = None

    @functools.cached_property
    def fixations(self) -> pd.DataFrame:
        """The prepared participant rows, or the pool when comparing readers."""
        if self.prepared is not None:
            return self.prepared
        return _enriched_corpus_fixations(self.ctx.fixations, self.ctx.words)

    def recipe(self, **choices: object) -> dict[str, Any]:
        """A table's recipe: the view, the participant and ``choices``."""
        return {"view": self.view, "reader": self.pid, **choices}


def _no_fixations(r: _ReaderScope) -> bool:
    """Whether a view that plots fixations has none in scope, and says so."""
    if r.ctx.fixations.empty:
        st.info("This view needs fixations, and none are in scope.")
    return r.ctx.fixations.empty


def _render_reader_comparison(r: _ReaderScope) -> None:
    """Compare with other participants: this participant's values beside the rest."""
    words, settings = r.ctx.words, r.settings
    measure = _measure_picker(
        r.measure_host, words, r.ctx.fixations, key="prdr_measure"
    )
    if measure is None:
        return
    # A rate is shown as metrics, so the plot kind is read only for a distribution.
    normalize, kind = False, "violin"
    if measure.is_rate:
        st.caption(
            "Each measured word counts once here. The participant summary gives each reading equal weight."
        )
    else:
        kind = _plot_kind_select(settings, key="prdr7_kind")
        normalize = _normalize_toggle(settings, key="prdr7_norm")
        settings.caption(
            "Wider parts of a violin show where more values fall."
            if kind == "violin"
            else "The box covers the middle half of the values. Its center line marks the median."
        )
    frame = r.fixations if measure.frame == "fixations" else words
    groups = _c_reader_vs_cohort(
        frame, r.pid, measure.key, frame_fingerprint(frame), normalize=normalize
    )
    participant = f"Participant {r.pid}"
    if not groups:
        st.info(
            "Nobody in the selected trials has a value for this measure. Choose another measure or change the trial filters."
        )
        return
    if "This participant" not in groups:
        st.info(
            f"{md_literal(participant)} has no recorded values for this measure. Choose another participant to compare."
        )
    elif "Cohort" not in groups:
        st.info(
            "No other participant has a value for this measure in the selected trials. Change the trial filters or choose another measure to compare participants."
        )
    labels = {"This participant": participant, "Cohort": "Other participants"}
    if measure.is_rate:
        for col, (name, values) in zip(
            st.columns(len(groups)), groups.items(), strict=True
        ):
            col.metric(md_literal(labels[name]), f"{values.mean():.1%}")
            col.caption(
                f"{int(np.count_nonzero(values)):,} of {len(values):,} word observations"
            )
        return
    note = _observation(measure, normalize=normalize)
    if "Cohort" in groups:
        note += " Other participants’ values are pooled across their selected readings."
    st.caption(note)
    colors = r.ctx.colors
    _draw_distribution(
        {labels[name]: values for name, values in groups.items()},
        measure_label=measure.value_label(normalize=normalize),
        distribution_kind=kind,
        colors=colors if "This participant" in groups else colors[1:],
        fonts=r.ctx.fonts,
    )


def _render_reading_summary(r: _ReaderScope) -> None:
    """Reading summary: this participant's headline numbers, ranked among the others."""
    pid = r.pid
    cohort, trials = _corpus_summary_tables(
        r.ctx.words, r.ctx.fixations, key="corpus_reader_summary"
    )
    # This participant's headline is their row of the table it is ranked in.
    row = cohort[cohort["participant_id"].astype(str) == str(pid)]
    summary = (
        {
            k: v
            for k, v in row.iloc[0].items()
            if not (pd.api.types.is_scalar(v) and pd.isna(v))
        }
        if not row.empty
        else {}
    )
    speed_estimated = summary.get("reading_time_source") == READING_TIME_ESTIMATED
    if speed_estimated:
        st.caption(
            "This data has no fixation timestamps, so reading speed is "
            "estimated from the summed fixation durations, without the time "
            "between fixations."
        )
    # `st.metric(icon=…)`: six numbers in one row read as an
    # undifferentiated wall; the glyph is what lets you find "the speed one"
    # without reading every label. Chosen to say what the number *is*, not to
    # decorate — speed, duration, count, direction of travel.
    specs = [
        (
            "wpm",
            "Reading speed (estimate)" if speed_estimated else "Reading speed",
            "{:.0f} wpm",
            ICONS["reading_speed"],
        ),
        ("mean_fixation_ms", "Mean fixation", "{:.0f} ms", ICONS["fixation_duration"]),
        ("n_fixations", "Fixations", "{:.0f}", ICONS["fixations"]),
        ("regression_rate", "Regression rate", "{:.0%}", ICONS["regressions"]),
        ("skip_rate", "Skip rate", "{:.0%}", ICONS["skip_rate"]),
        ("mean_saccade_px", "Mean saccade", "{:.1f} px", ICONS["saccade_amplitude"]),
    ]
    present = [s for s in specs if s[0] in summary]
    counts = {
        "mean_fixation_ms": ("n_timed_fixations", "fixation duration"),
        "mean_saccade_px": ("n_saccade_amplitudes", "saccade amplitude"),
        "regression_rate": ("n_regression_flags", "regression flag"),
        "skip_rate": ("n_skip", "skip flag"),
    }
    cols = st.columns(len(present)) if present else []
    for col, (skey, label, fmt, icon) in zip(cols, present):
        value = summary.get(skey)
        pct, n_others = _percentile_among_others(cohort, pid, skey, value)
        help_text = None
        if skey in counts:
            denominator, noun = counts[skey]
            if pd.notna(summary.get(denominator)):
                help_text = f"Based on {plural(int(summary[denominator]), noun)}."
        col.metric(
            label,
            fmt.format(value) if pd.notna(value) else "—",
            help=help_text,
            delta=(
                f"{_ordinal(round(pct))} percentile of {n_others}"
                if pct is not None
                else None
            ),
            delta_color="off",
            icon=icon,
        )
    st.caption(
        f"**Reading summary** · Participant {md_literal(pid)} compared with the others in the selection. "
        "Each percentile shows the percentage of other participants with a "
        "lower value for that measure. The count includes only participants "
        "with a value; no percentile is shown when none are available."
    )
    trials = trials[trials["participant_id"].astype(str) == str(pid)]
    with st.expander("Summary tables", expanded=False):
        reader_table, trial_table = st.tabs(["Participant", "Trials"])
        with reader_table:
            selected_reader = cohort[cohort["participant_id"].astype(str) == str(pid)]
            _identity_table(selected_reader)
            _download_tidy(
                st,
                selected_reader,
                name=f"reader_summary_{pid}.csv",
                key="dl_prdr8_reader",
                recipe=r.recipe(),
            )
        with trial_table:
            _render_trials_with_open_button(trials, pid, key="prdr8")
            _download_tidy(
                st,
                trials,
                name=f"trial_summaries_{pid}.csv",
                key="dl_prdr8_trials",
                recipe=r.recipe(),
            )


def _render_duration_over_time(r: _ReaderScope) -> None:
    """Fixation duration over time: a fixation measure along the trial."""
    if _no_fixations(r):
        return
    fix_e = r.fixations
    measure = _measure_picker(
        r.measure_host, r.ctx.words, fix_e, key="prdr9_measure", offer="fixation"
    )
    if measure is None:
        return
    # Numbered fixations are not a time axis: without recorded onsets
    # `timestamp_ms` is 0, 1, 2, … and only the order is offered.
    x_options = ["order_in_trial"]
    if not timestamps_synthesized(fix_e):
        x_options.append("timestamp_ms")
    if st.session_state.get("prdr9_x") not in (None, *x_options):
        del st.session_state["prdr9_x"]
    names = active_all(st.session_state)
    by = corpus_navigation.edit_corpus_option(
        r.settings.selectbox,
        "X axis",
        options=x_options,
        key="prdr9_x",
        format_func=names.field_label,
    )
    band = _sem_band_choice(
        r.settings, key="prdr9_spread", over="the fixations at each point"
    )
    st.caption(
        "Each point is this participant's mean over the fixations at that "
        "point in their trials" + (", and the band shows ±1 SEM." if band else "."),
    )
    df = _c_metric_over_time(fix_e, frame_fingerprint(fix_e), measure.key, r.pid, by)
    if not band:
        df = df.drop(columns="sem")
    _draw(
        Chart(
            df,
            kind="time",
            x_axis_title=_trend_label(names.field_label(by)),
            measure_label=measure.axis_label,
            chart_title=_trend_label(
                f"{measure.label} over {names.field_label(by)} — {r.pid}"
            ),
            **r.ctx.fonts,
        )
    )
    _download_tidy(
        st,
        df,
        name=f"over_time_{measure.key}_{r.pid}.csv",
        key="dl_prdr9",
        recipe=r.recipe(measure=measure, x_axis=by, spread=None if band else NO_SPREAD),
    )


def _render_saccade_vs_duration(r: _ReaderScope) -> None:
    """Saccade vs fixation duration: each fixation against its incoming saccade."""
    if _no_fixations(r):
        return
    df = _c_saccade_vs_duration(r.fixations, frame_fingerprint(r.fixations), r.pid)
    _draw(Chart(df, kind="density", **r.ctx.fonts))


def _render_progression(r: _ReaderScope) -> None:
    """Progressive vs regressive: the participant's forward and backward moves."""
    df = _c_progression(r.fixations, frame_fingerprint(r.fixations), r.pid)
    if df.empty:
        st.info("This view needs fixations assigned to words to classify regressions.")
        return
    _draw(Chart(df, kind="progression", **r.ctx.fonts))
    _download_tidy(
        st,
        df,
        name=f"progression_{r.pid}.csv",
        key="dl_prdr11",
        recipe=r.recipe(),
    )


def _render_landing_curve(r: _ReaderScope) -> None:
    """Landing-position curve: where in a word the first fixation lands."""
    words, fix_e = r.ctx.words, r.fixations
    vals = _c_landing_positions(
        words, fix_e, frame_fingerprint(words), frame_fingerprint(fix_e), r.pid
    )
    if vals.size == 0:
        st.info(
            "This view needs first-fixation landing positions, which come "
            "from fixation positions and word boxes."
        )
        return
    _draw(Chart(pd.DataFrame({"value": vals}), kind="landing", **r.ctx.fonts))


def _render_reader_trend(r: _ReaderScope) -> None:
    """Per-trial trend: one value per trial, in the order the trials were read."""
    words, fix_e = r.ctx.words, r.fixations
    measure = _measure_picker(r.measure_host, words, fix_e, key="prdr_measure")
    if measure is None:
        return
    agg = _aggregate_select(r.settings, key="prdr13_agg", help_text=_TREND_AGG_HELP)
    st.caption(
        f"Each point is one trial: the {agg} over its "
        f"{'fixations' if measure.frame == 'fixations' else 'words'}.",
    )
    frame = _measure_frame(measure, words, fix_e)
    sub = _c_participant_rows(frame, frame_fingerprint(frame), r.pid)
    df, chart = _trial_order_trend(
        sub, _MeasureChoice(measure, agg), of=r.pid, fonts=r.ctx.fonts
    )
    _draw(chart)
    _download_tidy(
        st,
        df,
        name=f"trend_{measure.key}_{r.pid}.csv",
        key="dl_prdr13",
        recipe=r.recipe(measure=measure, aggregation=agg),
    )


_DURATION_VIEW = CorpusView("Fixation duration over time", _render_duration_over_time)
_SACCADE_VIEW = CorpusView("Saccade vs fixation duration", _render_saccade_vs_duration)


def _render_fixation_charts(ctx: CorpusContext) -> None:
    """No summary to navigate from. Start on a reader with recorded fixations."""
    st.subheader("Participant fixation charts")
    row = st.container(horizontal=True, vertical_alignment="bottom")
    pid = _participant_picker(None, ctx.fixations, key="prdr_pid", host=row)
    if pid is None:
        st.info("No participants with fixations in these trials.")
        return
    # Enrich just this reader, keeping the trial and screen boundaries. An
    # incoming saccade and its duration must be measured on the same row.
    fix = _c_participant_rows(
        ctx.fixations, frame_fingerprint(ctx.fixations), pid, fixation_charts=True
    )
    if "duration_ms" not in fix or not np.isfinite(fix["duration_ms"]).any():
        st.info("This participant has no recorded fixation durations in these trials.")
        return
    paired = (
        "saccade_amplitude" in fix
        and (
            np.isfinite(fix["duration_ms"]) & np.isfinite(fix["saccade_amplitude"])
        ).any()
    )
    if not paired:
        fix = fix.drop(columns="saccade_amplitude", errors="ignore")
    assign_derived(fix, "participant_fixation_charts", ctx.fixations, (pid, paired))
    views = (_DURATION_VIEW, _SACCADE_VIEW) if paired else (_DURATION_VIEW,)
    view = _view_menu(row, views, key="prdr_view")
    measure_host = row.container()
    settings = _chart_settings(row) if view is _DURATION_VIEW else None
    if not paired:
        st.caption(
            "The saccade chart needs an incoming saccade and a duration on the same fixation."
        )
    view.render(_ReaderScope(ctx, view.name, pid, measure_host, settings, fix))


#: Per participant's views, in menu order.
_READER_VIEWS: tuple[CorpusView[_ReaderScope], ...] = (
    CorpusView(
        "Distribution vs cohort",
        _render_reader_comparison,
        title="Compare with other participants",
    ),
    CorpusView("Reading summary", _render_reading_summary, computed=True),
    _DURATION_VIEW,
    _SACCADE_VIEW,
    CorpusView("Progressive vs regressive", _render_progression, computed=True),
    CorpusView("Landing-position curve", _render_landing_curve, computed=True),
    CorpusView("Per-trial trend", _render_reader_trend),
)


def render_per_reader_tab(ctx: CorpusContext) -> None:
    """*What does this participant look like?* — one participant, many
    trials."""
    if ctx.fixations.empty and ctx.words.empty:
        st.info("No data after filtering.")
        return
    # Keyed → the tutorial's "pick the reader, then the view" step.
    top = st.container(key="tutorial_per_reader_view").columns(
        [2, 3, 2], vertical_alignment="bottom"
    )
    pid = _participant_picker(ctx.words, ctx.fixations, key="prdr_pid", host=top[0])
    if pid is None:
        st.info("No participant column found.")
        return
    settings = _chart_settings(top[2])
    view = _view_menu(settings, _READER_VIEWS, key="prdr_view")
    view.render(_ReaderScope(ctx, view.name, pid, top[1], settings))


def _with_compared_datasets(
    ctx: CorpusContext, editor: DeltaGenerator
) -> CorpusContext:
    """``ctx`` with the datasets picked in the groups ``editor`` beside the
    open one (`corpus_datasets.render_compared_datasets`), or as it is while
    none is."""
    context = _RECIPE_CONTEXT.get() or {}
    eye = (context.get("selection") or {}).get("eye")
    # The open dataset as the recipes name it, so a replay stacks it under
    # the name its group A was split on.
    dataset = context.get("dataset") or {}
    name, token = dataset.get("name"), dataset.get("source")
    pool = render_compared_datasets(
        editor,
        ctx.words,
        ctx.fixations,
        primary=(name, token) if name and token else None,
        eye=eye if isinstance(eye, str) else None,
    )
    if pool is None:
        return ctx
    return replace(
        ctx, words=pool.words, fixations=pool.fixations, datasets=pool.datasets
    )


def render_groups_tab(ctx: CorpusContext) -> None:
    """Compare two groups or turn the comparison off to profile the first group."""
    toolbar = st.container(horizontal=True, vertical_alignment="bottom")
    if _groups_compare_toggle(toolbar):
        # The one-group views' kept frames are a copy nothing reads now.
        forget_frame_cache(_ONE_GROUP_SLOT)
        render_group_comparison_tab(ctx, toolbar)
    else:
        render_per_group_tab(ctx, toolbar)


def _groups_compare_toggle(host: DeltaGenerator | None = None) -> bool:
    """Keep the chosen group workflow when visiting another destination."""
    return corpus_navigation.edit_corpus_option(
        (host or st).toggle,
        "Compare two groups",
        value=True,
        key="groups_compare",
        owner=corpus_navigation.section_owner,
        on_change=corpus_overview.keep_first_group,
        help="Turn off to explore the first group on its own.",
    )


#: The key a view's recipe choices carry the compared datasets under, which
#: `_render_tidy_downloads` moves beside the page's own dataset.
_COMPARED_RECIPE_KEY = "compared_datasets"


def _compared_recipe(ctx: CorpusContext) -> dict[str, Any]:
    """The datasets a Groups recipe stacks beside the open one, when any."""
    return {_COMPARED_RECIPE_KEY: ctx.datasets[1:]} if ctx.datasets else {}


@dataclass(frozen=True, eq=False)
class _GroupScope:
    """What the one-group views share: the group's definition (``spec``, for
    the recipes), its words and fixations, and where the measure picker and
    the chart settings go."""

    ctx: CorpusContext
    view: str
    measure_host: Any
    settings: Any
    label: str
    spec: dict[Any, Any]
    words: pd.DataFrame
    fixations: pd.DataFrame
    n_readers: int
    n_fixations: int
    #: The group's fixations before the app's measures are derived from them,
    #: which the summary tables derive their own way (`_c_summary_tables`).
    fixations_as_loaded: pd.DataFrame

    def recipe(self, **choices: object) -> dict[str, Any]:
        """A table's recipe: the view, the group, ``choices`` and its counts."""
        return {
            "view": self.view,
            "groups": [(self.label, self.spec)],
            **choices,
            "counts": {
                "group_readers": self.n_readers,
                "group_fixations": self.n_fixations,
            },
            **_compared_recipe(self.ctx),
        }


def _render_group_distribution(g: _GroupScope) -> None:
    """Distributions: the group's values of one measure."""
    measure = _measure_picker(g.measure_host, g.words, g.fixations, key="pgrp_measure")
    if measure is None:
        return
    kind = _plot_kind_select(g.settings, key="pgrp14_kind")
    normalize = _normalize_toggle(
        g.settings, key="pgrp14_norm", disabled=measure.is_rate
    )
    st.caption(_observation(measure, normalize=normalize))
    frame = _measure_frame(measure, g.words, g.fixations)
    _draw_distribution(
        {g.label: measure_values(frame, measure, normalize=normalize)},
        measure_label=measure.value_label(normalize=normalize),
        distribution_kind=kind,
        colors=g.ctx.colors,
        fonts=g.ctx.fonts,
    )


def _render_group_word_profile(g: _GroupScope) -> None:
    """Word profile: the group's value at each word of one text."""
    words, settings = g.words, g.settings
    text = _text_picker(words, key="pgrp_text")
    if text is None:
        return
    text_col, text_id = text
    measure = _measure_picker(
        g.measure_host, words, g.fixations, key="pgrp_measure", offer="per word"
    )
    if measure is None:
        return
    agg = _aggregate_select(
        settings,
        key="pgrp15_agg",
        help_text="How each word's value is combined across the group's participants.",
    )
    spread = corpus_navigation.edit_corpus_option(
        settings.selectbox,
        "Spread",
        options=_SPREAD_OPTIONS,
        key="pgrp15_spread",
        help="The band drawn around the group's value at each word: SD, SEM, "
        "IQR or a 95% bootstrap confidence interval. None draws no band.",
    )
    _spread_note(settings, spread, agg)
    min_readers = _min_readers_input(settings, key="pgrp15_min")
    # Same single-screen scoping as the Per text views. There is no free column
    # on this row for a picker, so the helper's default (the first screen in
    # reading order) stands and the caption names it — a profile pooled across
    # screens would be keyed on a `word_id` that means a different word per
    # screen.
    screens = corpus_overview.profile_screens(
        words, frame_fingerprint(words), text_col, text_id
    )
    screen = screens[0] if screens else None
    where = _TextKey(text_col, text_id, frame_fingerprint(words), screen)
    index, version, version_id = _word_version_picker(
        words, where, key="pgrp_word_version", parents=("pgrp_text",)
    )
    prof = _c_cohort_profile(
        words,
        where._replace(version_index=index),
        _MeasureKey(measure.key, agg, spread=spread),
        min_readers,
        version,
    )
    if len(screens) > 1:
        st.caption(
            f"This text spans {len(screens)} screens; showing **{screen}**. Word "
            "ids restart on each screen, so a profile across screens would mix "
            "different words."
        )
    supported = _apply_min_readers(st, prof, min_readers)
    _draw(
        Chart(
            prof.assign(series=g.label),
            kind="profile",
            measure_label=measure.axis_label,
            subject=_profile_subject(text_id, screen, len(prof)),
            spread_label=effective_spread(spread, agg),
            aggregate=agg,
            colors=g.ctx.colors,
            **g.ctx.fonts,
        ),
    )
    _download_tidy(
        st,
        supported,
        name=f"group_profile_{measure.key}_{text_id}.csv",
        key="dl_pgrp15",
        recipe=g.recipe(
            text=(text_col, text_id),
            screen=screen,
            word_version=version_id,
            measure=measure,
            aggregation=agg,
            normalize=False,
            spread=spread,
            min_readers=min_readers,
        ),
    )


def _render_group_summary_table(g: _GroupScope) -> None:
    """Participant summary table: the group's participants and trials, one
    summary row each."""
    table, trials = _corpus_summary_tables(
        g.words, g.fixations_as_loaded, key="corpus_group_summary"
    )
    if table.empty:
        st.info("No per-participant summaries for this group.")
        return
    tables = (
        (table, "group_reader_summaries.csv", "dl_pgrp16"),
        (trials, "group_trial_summaries.csv", "dl_pgrp16_trials"),
    )
    for tab, (frame, name, key) in zip(
        st.tabs(["Participants", "Trials"]), tables, strict=True
    ):
        with tab:
            _identity_table(frame)
            _download_tidy(st, frame, name=name, key=key, recipe=g.recipe())


def _render_group_trend(g: _GroupScope) -> None:
    """Group trend: the group's value at each trial position, and optionally
    each participant's."""
    measure = _measure_picker(g.measure_host, g.words, g.fixations, key="pgrp_measure")
    if measure is None:
        return
    agg = _aggregate_select(g.settings, key="pgrp17_agg", help_text=_TREND_AGG_HELP)
    show_readers = corpus_navigation.edit_corpus_option(
        g.settings.checkbox,
        "Show each participant",
        value=False,
        key="pgrp17_readers",
    )
    band = _sem_band_choice(
        g.settings, key="pgrp17_spread", over="the trials at each position"
    )
    st.caption(
        f"Each trial gets the {agg} over its "
        f"{'fixations' if measure.frame == 'fixations' else 'words'}; each "
        "point is the mean of those values over the trials at that position"
        + (", and the band shows ±1 SEM." if band else "."),
    )
    df, chart = _trial_order_trend(
        _measure_frame(measure, g.words, g.fixations),
        _MeasureChoice(measure, agg),
        of=g.label,
        fonts=g.ctx.fonts,
        readers=show_readers,
        band=band,
    )
    _draw(chart)
    _download_tidy(
        st,
        df,
        name=f"group_trend_{measure.key}.csv",
        key="dl_pgrp17",
        recipe=g.recipe(
            measure=measure, aggregation=agg, spread=None if band else NO_SPREAD
        ),
    )


#: Groups' one-group views, in menu order.
_GROUP_VIEWS: tuple[CorpusView[_GroupScope], ...] = (
    CorpusView("Distributions", _render_group_distribution),
    CorpusView("Word profile", _render_group_word_profile),
    CorpusView("Participant summary table", _render_group_summary_table, computed=True),
    CorpusView("Group trend", _render_group_trend),
)


#: The `frame_cache` slot `_one_group_frames` keeps the group's frames in.
_ONE_GROUP_SLOT = "one_group_frames"


def _group_rows(frame: pd.DataFrame, spec: GroupSpec) -> pd.DataFrame:
    """`apply_group`, except that a group of every row is ``frame`` itself, so
    the kept group (`_one_group_frames`) holds no second copy of the pool and
    its enrichment is the one the other corpus views already made."""
    if frame is None or frame.empty:
        return frame
    mask = group_mask(frame, spec)
    return frame if mask.all() else frame[mask]


def _one_group_frames(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    spec: GroupSpec,
    cohort: GroupResolution,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """The group's words, its fixations, and its fixations enriched.

    Kept across reruns while the pool and the group's definition hold (a
    `frame_cache`, as `_resolve_cohort` keeps the readings): `apply_group`
    returns a new full-size copy and `st.cache_data` a new copy of the
    enrichment on every call, and a frame the views have not seen before is
    grouped by reading again (`data.distinct_key_codes` remembers frames by
    identity)."""
    key = (frame_fingerprint(words), frame_fingerprint(fixations), hashable_key(spec))

    def _build() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        progress.report()  # a miss is work: the Corpus card may show
        words_g = _group_rows(words, cohort.spec)
        fix_in = _group_rows(fixations, cohort.spec)
        # Each is named by what made it — both tables, since the group's
        # readings are decided across the two.
        pool = (words, fixations)
        assign_derived(words_g, "apply_group", pool, (0, spec))
        assign_derived(fix_in, "apply_group", pool, (1, spec))
        return words_g, fix_in, _enriched_corpus_fixations(fix_in, words_g)

    return frame_cache(_ONE_GROUP_SLOT, key, _build)


def render_per_group_tab(
    ctx: CorpusContext, toolbar: DeltaGenerator | None = None
) -> None:
    """*What does this group look like?* — a cohort by the active filter.

    The one-group case of the Groups tab (wrapped by ``render_groups_tab``)."""
    words_filtered, fixations_filtered = ctx.words, ctx.fixations
    if fixations_filtered.empty and words_filtered.empty:
        st.info("No data after filtering.")
        forget_frame_cache(_ONE_GROUP_SLOT)
        return
    toolbar = toolbar or st.container(horizontal=True, vertical_alignment="bottom")
    measure_host = ctx.measure_host or toolbar.container()
    editor = toolbar.popover("Edit group", icon=ICONS["edit"], on_change="rerun")
    settings = _chart_settings(toolbar)
    view = _view_menu(settings, _GROUP_VIEWS, key="pgrp_view")
    ctx = _with_compared_datasets(ctx, editor)
    words_filtered, fixations_filtered = ctx.words, ctx.fixations
    spec, label = _render_group_definition(
        words_filtered, fixations_filtered, key="pgrp", two_groups=False, host=editor
    )
    if spec is None:
        forget_frame_cache(_ONE_GROUP_SLOT)
        return
    # The group's fields resolved to readings, so its words and its
    # fixations are the same readings whichever table carries the field.
    cohort = _resolve_cohort(spec, words_filtered, fixations_filtered)
    if _cohort_unavailable(st, [(label, cohort)]):
        forget_frame_cache(_ONE_GROUP_SLOT)
        return
    words_g, fix_in, fix_g = _one_group_frames(
        words_filtered, fixations_filtered, spec, cohort
    )
    n_readers = _cohort_readers(fix_g, words_g)
    n_fix = len(fix_g) if fix_g is not None else 0
    st.caption(
        f"**{view.name}** · {md_literal(label)} · {_n_readers(n_readers)}, {plural(n_fix, 'fixation')} in scope."
    )
    if (words_g is None or words_g.empty) and (fix_g is None or fix_g.empty):
        st.info(
            "No selected trials match this group. Open **Edit group** to change its "
            "criteria or **Edit filters** to include more trials."
        )
        return
    view.render(
        _GroupScope(
            ctx,
            view.name,
            measure_host,
            settings,
            label,
            spec,
            words_g,
            fix_g,
            n_readers,
            n_fix,
            fix_in,
        )
    )


def _fmt_stat(value: float | None, digits: int = 2) -> str:
    """A summary number, with a true minus sign, or an em dash when there is
    none (NaN / None)."""
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return "—"
    return f"{value:.{digits}f}".replace("-", "\N{MINUS SIGN}")


def _group_difference_metric(
    host: DeltaGenerator | ModuleType, label: str, value: float, measure: Measure
) -> None:
    if measure.is_rate:
        host.metric(f"{label} in percentage points", _fmt_stat(value * 100, digits=1))
    else:
        text = _fmt_stat(value)
        host.metric(
            label, f"{text} {measure.unit}" if measure.unit and text != "—" else text
        )


@dataclass(frozen=True, eq=False)
class _GroupsScope:
    """What the two-group views share: each group's definition (``spec_*``,
    for the recipes), the readings it resolved to (``use_*``, ``readings_*``)
    and its participants, and where the measure picker and the chart settings
    go."""

    ctx: CorpusContext
    view: str
    measure_host: Any
    settings: Any
    label_a: str
    label_b: str
    spec_a: dict[Any, Any]
    spec_b: dict[Any, Any]
    use_a: dict[Any, Any]
    use_b: dict[Any, Any]
    readings_a: pd.MultiIndex
    readings_b: pd.MultiIndex
    ids_a: set[Any]
    ids_b: set[Any]

    @property
    def shared(self) -> int:
        """How many participants are in both groups."""
        return len(self.ids_a & self.ids_b)

    @property
    def reader_counts(self) -> dict[str, int]:
        """Each group's participant count, as a recipe records it."""
        return {"group_a_readers": len(self.ids_a), "group_b_readers": len(self.ids_b)}

    def recipe(
        self, *, counts: dict[str, int] | None = None, **choices: object
    ) -> dict[str, Any]:
        """A table's recipe: the view, both groups, ``choices`` and ``counts``
        (each group's participants unless given)."""
        return {
            "view": self.view,
            "groups": [(self.label_a, self.spec_a), (self.label_b, self.spec_b)],
            **choices,
            "counts": self.reader_counts if counts is None else counts,
            **_compared_recipe(self.ctx),
        }


@dataclass(frozen=True, eq=False)
class _GroupsText:
    """A two-group word view's text: the words it is read from, the text,
    screen and word version chosen, and the per-word measure."""

    words: pd.DataFrame
    text_col: str
    text_id: Any
    screen_id: Any
    measure: Measure
    #: The readings of the word version both groups are compared on, or
    #: ``None`` where every reading saw the same words.
    version: _Readings | None = None
    version_id: str | None = None

    def choices(self) -> dict[str, Any]:
        """The text, screen, word version and measure, as a recipe records
        them."""
        return {
            "text": (self.text_col, self.text_id),
            "screen": self.screen_id,
            **({"word_version": self.version_id} if self.version_id else {}),
            "measure": self.measure,
        }


def _two_group_words(g: _GroupsScope) -> pd.DataFrame | None:
    """The pool's words cut to the two groups' readings, so the text and screen
    pickers describe what the groups read. An unrelated reading's fallback ID
    then cannot make theirs ambiguous. ``None``, after saying why, when the
    Words table cannot be split into readings."""
    words = g.ctx.words
    if words.empty or not (g.use_a and g.use_b):
        return words
    if not set(_TRIAL_KEY_COLUMNS) <= set(words):
        st.info(
            "To compare words across groups, map the participant and trial IDs in the Words table."
        )
        return None
    codes, word_readings = distinct_key_codes(words, _TRIAL_KEY_COLUMNS)
    included = word_readings.isin(g.readings_a.union(g.readings_b, sort=False))
    if included.all():
        return words
    scoped = cast("pd.DataFrame", words.loc[included[codes]])
    assign_derived(scoped, "corpus_group_texts", words, (g.use_a, g.use_b))
    return scoped


def _two_group_text(g: _GroupsScope) -> _GroupsText | None:
    """A two-group word view's text, screen and per-word measure pickers."""
    words = _two_group_words(g)
    if words is None:
        return None
    text = _text_picker(words, key="cmp_text")
    if text is None:
        return None
    text_col, text_id = text
    # One screen for both groups, chosen before they are split.
    screen_id = _screen_picker(words, text, key="cmp_screen", text_key="cmp_text")
    # One word version for both groups, as for the screen.
    _index, version, version_id = _word_version_picker(
        words,
        _TextKey(text_col, text_id, frame_fingerprint(words), screen_id),
        key="cmp_word_version",
        parents=("cmp_text", "cmp_screen"),
    )
    _note_unread_text(g, words, text_col, text_id)
    measure = _measure_picker(
        g.measure_host, words, g.ctx.fixations, key="cmp_measure", offer="per word"
    )
    if measure is None:
        return None
    return _GroupsText(
        words, text_col, text_id, screen_id, measure, version, version_id
    )


def _note_unread_text(
    g: _GroupsScope, words: pd.DataFrame, text_col: str, text_id: object
) -> None:
    """Say which group read none of the chosen text, which leaves a word view
    nothing to compare: two datasets' groups, or two conditions, may share
    few texts or none."""
    specs = (g.use_a, g.use_b)

    def _absent() -> tuple[bool, ...]:
        # Matched on the column's distinct values, kept between reruns, not
        # on every row's text.
        codes, texts = distinct_key_codes(words, (text_col,))
        rows = words.loc[texts.isin({str(text_id)})[codes]]
        return tuple(not group_mask(rows, spec).any() for spec in specs)

    key = (
        *_group_means_key(words, (g.readings_a, g.readings_b), specs),
        text_col,
        str(text_id),
    )
    missing = frame_cache("corpus_unread_text", key, _absent)
    # Named after the lookup: a renamed group reads its new name at once.
    absent = [
        md_literal(label)
        for label, gone in zip((g.label_a, g.label_b), missing, strict=True)
        if gone
    ]
    if absent:
        st.info(
            f"No readings of this text in **{' and '.join(absent)}**. "
            "Choose a text with readings in both groups."
        )


def _two_group_measure(g: _GroupsScope) -> Measure | None:
    """The measure picker of a two-group view of the whole pool."""
    return _measure_picker(
        g.measure_host, g.ctx.words, g.ctx.fixations, key="cmp_measure"
    )


def _render_overlaid_distributions(g: _GroupsScope) -> None:
    """Overlaid distributions: both groups' values of one measure."""
    measure = _two_group_measure(g)
    if measure is None:
        return
    kind = _plot_kind_select(g.settings, key="cmp18_kind")
    normalize = _normalize_toggle(
        g.settings, key="cmp18_norm", disabled=measure.is_rate
    )
    st.caption(f"**{g.view}** · {_observation(measure, normalize=normalize)}")
    groups = two_group_values(
        _measure_frame(measure, g.ctx.words, g.ctx.fixations),
        measure,
        g.use_a,
        g.use_b,
        label_a=g.label_a,
        label_b=g.label_b,
        normalize=normalize,
    )
    _draw_distribution(
        groups,
        measure_label=measure.value_label(normalize=normalize),
        distribution_kind=kind,
        colors=g.ctx.colors,
        fonts=g.ctx.fonts,
    )


def _render_difference_profile(g: _GroupsScope) -> None:
    """Difference word profile: group A minus group B at each word of one text."""
    w = _two_group_text(g)
    if w is None:
        return
    measure = w.measure
    agg = _aggregate_select(
        g.settings,
        key="cmp19_agg",
        help_text="How each word's value is combined across each group's "
        "participants, before A−B.",
    )
    min_readers = _min_readers_input(
        g.settings, key="cmp19_min", label="Min participants per group"
    )
    st.caption(
        f"**{g.view}** · Each point is one word: group A's {agg} across its participants "
        "minus group B's.",
    )
    diff = group_word_difference(
        w.words,
        w.text_col,
        w.text_id,
        measure,
        spec_a=g.use_a,
        spec_b=g.use_b,
        agg=agg,
        min_readers=min_readers,
        screen_id=w.screen_id,
        version=w.version,
    )
    if "word_text_b" in diff:
        st.warning(
            "The groups use different word text at one or more word IDs. The CSV includes both labels for those positions."
        )
    diff = _apply_min_readers(st, diff, min_readers)
    layout = chart_layout(
        g.ctx.layout_host, key="cmp19", kind="difference", fonts=g.ctx.fonts
    )
    fig = _draw(
        Chart(
            diff,
            kind="difference",
            measure_label=measure.axis_label,
            group_labels=[g.label_a, g.label_b],
            colors=g.ctx.colors,
            **layout.fonts,
            **layout.style.to_mapping(),
        )
    )
    figure = layout.figure(
        fig,
        columns=list(diff.columns),
        colors=g.ctx.colors,
        measure_label=measure.axis_label,
        group_labels=[g.label_a, g.label_b],
    )
    _download_tidy(
        st,
        diff,
        name=f"difference_{measure.key}_{w.text_id}.csv",
        key="dl_cmp19",
        recipe=g.recipe(
            **w.choices(), aggregation=agg, min_readers=min_readers, figure=figure
        ),
    )


def _render_overlaid_profiles(g: _GroupsScope) -> None:
    """Overlaid word profiles: both groups' value at each word of one text,
    each with its spread band unless *Spread* is None."""
    w = _two_group_text(g)
    if w is None:
        return
    agg = _aggregate_select(
        g.settings,
        key="cmp23_agg",
        help_text="How each word's value is combined across each group's participants.",
    )
    spread = corpus_navigation.edit_corpus_option(
        g.settings.selectbox,
        "Spread",
        options=_SPREAD_OPTIONS,
        key="cmp23_spread",
        help="The band drawn around each group's value at each word: SD, SEM, "
        "IQR or a 95% bootstrap confidence interval. None draws no band.",
    )
    _spread_note(g.settings, spread, agg)
    min_readers = _min_readers_input(
        g.settings, key="cmp23_min", label="Min participants per group"
    )
    st.caption(
        f"**{g.view}** · Each line is one group: the {agg} across its "
        "participants at each word"
        + ("." if spread == NO_SPREAD else ", with its spread band.")
    )
    profiles = two_group_cohort_profiles(
        w.words,
        w.text_col,
        w.text_id,
        w.measure,
        spec_a=g.use_a,
        spec_b=g.use_b,
        agg=agg,
        spread=spread,
        min_readers=min_readers,
        label_a=g.label_a,
        label_b=g.label_b,
        screen_id=w.screen_id,
        version=w.version,
    )
    supported = _apply_min_readers(st, profiles, min_readers)
    supported = supported.loc[supported["enough"].eq(True)]
    if supported.empty:
        st.info(
            "No word has a value in this selection. Choose another text or "
            "measure, or lower **Min participants per group**."
        )
        return
    layout = chart_layout(
        g.ctx.layout_host, key="cmp23", kind="profile", fonts=g.ctx.fonts
    )
    fig = _draw(
        Chart(
            supported,
            kind="profile",
            series_col="group",
            measure_label=w.measure.axis_label,
            subject=_profile_subject(
                w.text_id, w.screen_id, int(supported["word_id"].nunique())
            ),
            spread_label="95% bootstrap CI"
            if effective_spread(spread, agg) == "Bootstrap CI"
            else spread,
            aggregate=agg,
            colors=g.ctx.colors,
            **layout.fonts,
            **layout.style.to_mapping(),
        )
    )
    figure = layout.figure(
        fig,
        columns=list(supported.columns),
        colors=g.ctx.colors,
        measure_label=w.measure.axis_label,
        series_col="group",
    )
    _download_tidy(
        st,
        supported,
        name=f"overlaid_profiles_{w.measure.key}_{w.text_id}.csv",
        key="dl_cmp23",
        recipe=g.recipe(
            **w.choices(),
            aggregation=agg,
            spread=spread,
            min_readers=min_readers,
            figure=figure,
        ),
    )


def _render_summary_bars(g: _GroupsScope) -> None:
    """Side-by-side summary bars: both groups' value of several measures."""
    words, fixations = g.ctx.words, g.ctx.fixations
    all_measures = available_measures(words, fixations)
    labels = {m.label: m.key for m in all_measures}
    default = [m.label for m in all_measures if m.key in ("fix_dur", "sacc_amp", "tfd")]
    # Several measures at once: in the chart settings, where the list can
    # grow, not in the one-measure picker's narrow slot.
    chosen = corpus_navigation.edit_corpus_option(
        g.settings.multiselect,
        "Measures",
        options=list(labels),
        default=default or list(labels)[:3],
        key="cmp20_measures",
    )
    agg = _aggregate_select(
        g.settings,
        key="cmp20_agg",
        help_text="How each measure's values are combined within a group: all its "
        "words or fixations, pooled across participants.",
    )
    # No error bars: a spread over words pooled from the same few
    # participants overstates how precise a bar is.
    st.caption(
        f"**{g.view}** · Each bar is the {agg} of the group's values for that measure, with "
        "its words or fixations pooled across participants."
    )
    measures = [MEASURES[labels[m]] for m in chosen]
    if not measures:
        st.info("Pick at least one measure.")
        return
    df = paired_group_summary(
        fixations,
        measures,
        g.use_a,
        g.use_b,
        agg=agg,
        label_a=g.label_a,
        label_b=g.label_b,
        words=words,
        fixations=fixations,
    )
    _draw(Chart(df, kind="bars", aggregate=agg, **g.ctx.fonts))
    _download_tidy(
        st,
        df,
        name="paired_group_means.csv",
        key="dl_cmp20",
        recipe=g.recipe(measures=measures, aggregation=agg),
    )


def _render_within_contrast(g: _GroupsScope) -> None:
    """Within-participant contrast: each participant's A and B means side by side."""
    measure = _two_group_measure(g)
    if measure is None:
        return
    frame = _measure_frame(measure, g.ctx.words, g.ctx.fixations)
    table = within_reader_contrast(
        apply_group(frame, g.use_a),
        apply_group(frame, g.use_b),
        measure,
        participants=g.ids_a | g.ids_b,
    )
    differences = table["difference_a_minus_b"].dropna()
    st.caption(
        f"**{g.view}** · A = {md_literal(g.label_a)}. B = {md_literal(g.label_b)}. Each cell is one participant’s "
        f"mean for {measure.value_label(normalize=False)}. {len(differences)} complete pairs. "
        f"{table['value_a'].isna().sum()} missing A and {table['value_b'].isna().sum()} missing B."
    )
    if not differences.empty:
        _group_difference_metric(
            st,
            "Mean within-participant difference (A − B)",
            differences.mean(),
            measure,
        )
    if measure.is_rate:
        st.dataframe(
            table.assign(difference_a_minus_b=100 * table["difference_a_minus_b"]),
            hide_index=True,
            column_config={
                "value_a": st.column_config.NumberColumn("Group A", format="percent"),
                "value_b": st.column_config.NumberColumn("Group B", format="percent"),
                "difference_a_minus_b": st.column_config.NumberColumn(
                    "A − B (percentage points)", format="%.1f"
                ),
            },
        )
    else:
        st.dataframe(table, hide_index=True)
    _download_tidy(
        st,
        table,
        name=f"within_participant_{measure.key}.csv",
        key="dl_cmp_within",
        recipe=g.recipe(
            measure=measure,
            aggregation="mean",
            counts={"complete_pairs": len(differences)},
        ),
    )


def _render_group_means(g: _GroupsScope) -> None:
    """Group means & difference: each group's mean and their difference,
    described rather than tested."""
    measure = _two_group_measure(g)
    if measure is None:
        return
    frame = _measure_frame(measure, g.ctx.words, g.ctx.fixations)
    by_reader = "participant_id" in frame
    readings, specs = (g.readings_a, g.readings_b), (g.use_a, g.use_b)
    a, b = _c_group_means(
        frame,
        measure.key,
        readings,
        specs,
        _group_means_key(frame, readings, specs),
    )
    observations = "fixations" if measure.frame == "fixations" else "words"
    observation = (
        f"For each participant, the mean includes all {observations} with a value "
        "across their selected trials. Each participant then counts equally in the group mean."
        if by_reader
        else f"Participant IDs are missing, so the means pool all measured {observations}."
    )
    # Every value is a number: the means and Cohen's d floats, the counts ints.
    res = cast("dict[str, Any]", group_mean_difference(a, b))
    missing = [
        md_literal(label)
        for label, n in ((g.label_a, res["n_a"]), (g.label_b, res["n_b"]))
        if not n
    ]
    if missing:
        st.info(
            f"No recorded values for {measure.label} in {' or '.join(missing)}. Choose another measure or open **Edit groups**."
        )
    unit = "participants" if by_reader else "values"
    n_word = "participant" if by_reader else "observation"
    counted = " with a value" if by_reader else ""

    def _stat(value: float) -> str:
        if measure.is_rate:
            return f"{value:.1%}" if pd.notna(value) else "—"
        text = _fmt_stat(value)
        return f"{text} {measure.unit}" if measure.unit and text != "—" else text

    cols = st.columns(3)
    for col, label, side in zip(cols[:2], (g.label_a, g.label_b), "ab", strict=True):
        col.metric(
            f"{md_literal(label)} mean",
            _stat(res[f"mean_{side}"]),
            delta=f"{plural(res[f'n_{side}'], n_word)}{counted}",
            delta_color="off",
            delta_arrow="off",
        )
    _group_difference_metric(cols[2], "Difference (A − B)", res["mean_diff"], measure)
    table = pd.DataFrame(
        {
            "group": [g.label_a, g.label_b],
            "mean": [res["mean_a"], res["mean_b"]],
            # The chart's bars, so the figure can be drawn again from the file.
            "min": [_value_range(a)[0], _value_range(b)[0]],
            "max": [_value_range(a)[1], _value_range(b)[1]],
            "sd": [_value_spread(a)[0], _value_spread(b)[0]],
            "sem": [_value_spread(a)[1], _value_spread(b)[1]],
            "n": [res["n_a"], res["n_b"]],
            "n_counts": [unit, unit],
        }
    )
    figure = _group_means_chart(g, measure, table, by_reader=by_reader)
    # Cohen's d pools the two groups' spreads as if they were separate
    # samples, so it is shown only when no reader is in both groups.
    show_d = by_reader and not g.shared
    g.settings.metric(
        "Standardized difference",
        _fmt_stat(res["cohen_d"]) if show_d else "—",
        help="Cohen’s d divides the difference by the pooled standard deviation. "
        "It needs two participants per group, separate groups and a nonzero pooled spread.",
    )
    st.caption(observation)
    if not show_d:
        g.settings.caption(
            "The standardized difference is not shown when participants overlap or participant IDs are missing."
        )
    _download_tidy(
        st,
        table,
        name=f"group_means_{measure.key}.csv",
        key="dl_cmp21",
        recipe=g.recipe(
            measure=measure,
            aggregation="mean",
            figure=figure,
            counts={**g.reader_counts, "readers_in_both": g.shared},
        ),
    )


def _value_range(values: np.ndarray) -> tuple[float, float]:
    """The smallest and largest finite value, or NaN for both when none is."""
    finite = np.asarray(values, dtype="float64")
    finite = finite[np.isfinite(finite)]
    if not finite.size:
        return float("nan"), float("nan")
    return float(finite.min()), float(finite.max())


def _value_spread(values: np.ndarray) -> tuple[float, float]:
    """The sample SD of the finite values and the standard error of their
    mean, or NaN for both with fewer than two."""
    finite = np.asarray(values, dtype="float64")
    finite = finite[np.isfinite(finite)]
    if finite.size < 2:
        return float("nan"), float("nan")
    sd = float(finite.std(ddof=1))
    return sd, sd / float(np.sqrt(finite.size))


#: Group means' two charts, as the Chart menu names them.
_MEANS_CHARTS = ["Dots and range", "Bars"]


def _group_means_chart(
    g: _GroupsScope, measure: Measure, table: pd.DataFrame, *, by_reader: bool
) -> dict[str, Any] | None:
    """The two groups' means as dots with their range, like the Texts and
    Participants chart, or as bars with an SEM, an SD or no error
    bar; returns the recipe's ``figure`` entry."""
    bars = (
        corpus_navigation.edit_corpus_option(
            g.settings.selectbox, "Chart", options=_MEANS_CHARTS, key="cmp21_chart"
        )
        == "Bars"
    )
    # Words of one participant resemble each other, so a standard error over
    # pooled words would claim a precision the data does not have.
    spreads = ["SEM", "SD", NO_SPREAD] if by_reader else ["SD", NO_SPREAD]
    drop_stale("cmp21_spread", spreads)
    spread = cast(
        "str",
        corpus_navigation.edit_corpus_option(
            g.settings.selectbox,
            "Error bars",
            options=spreads,
            key="cmp21_spread",
            disabled=not bars,
            help="Bars only. SEM: the standard error of the group mean across its "
            "participants. SD: how much the participants differ from each other. "
            "None: the bars alone.",
        ),
    )
    unit = "participants" if by_reader else "values"
    error_bars = bars and spread != NO_SPREAD
    if error_bars:
        st.caption(f"Bars show means. Error bars show ±1 {spread} across {unit}.")
    elif bars:
        st.caption("Bars show means.")
    else:
        st.caption(f"Dots show means. Lines show the range across {unit}.")
    kind = "means" if bars else "overview"
    names = {"mean": "value", "min": "lo", "max": "hi"}
    if error_bars:
        names[spread.lower()] = "error"
    data = table.rename(columns=names)
    if data["value"].isna().all():
        return None
    layout = chart_layout(
        g.ctx.layout_host, key=f"cmp21_{kind}", kind=kind, fonts=g.ctx.fonts
    )
    options = dict(
        series_col="group",
        measure_label=measure.axis_label,
        as_percent=measure.is_rate,
        **({"spread_label": spread} if error_bars else {}),
    )
    fig = _draw(
        Chart(
            data,
            kind=kind,
            highlight_rank=None if bars else 0,
            colors=g.ctx.colors,
            **options,
            **layout.fonts,
            **layout.style.to_mapping(),
        )
    )
    return layout.figure(
        fig, columns=list(data.columns), colors=g.ctx.colors, **options
    )


def _render_two_group_heatmap(g: _GroupsScope) -> None:
    """Two-group word heatmap: each group's value at each word of one text."""
    w = _two_group_text(g)
    if w is None:
        return
    agg = _aggregate_select(
        g.settings,
        key="cmp22_agg",
        help_text="How each word's value is combined across each group's participants.",
    )
    st.caption(
        f"**{g.view}** · Each cell is one word in one group: the {agg} across that group's "
        "participants.",
    )
    long = two_group_word_profiles(
        w.words,
        w.text_col,
        w.text_id,
        w.measure,
        spec_a=g.use_a,
        spec_b=g.use_b,
        agg=agg,
        label_a=g.label_a,
        label_b=g.label_b,
        screen_id=w.screen_id,
        version=w.version,
    )
    _draw(
        Chart(
            long,
            kind="matrix",
            series_col="group",
            measure_label=w.measure.axis_label,
            group_labels=[g.label_a, g.label_b],
            **g.ctx.fonts,
        )
    )
    _download_tidy(
        st,
        long,
        name=f"two_group_{w.measure.key}_{w.text_id}.csv",
        key="dl_cmp22",
        recipe=g.recipe(**w.choices(), aggregation=agg),
    )


#: Groups' two-group views, in menu order.
_GROUPS_VIEWS: tuple[CorpusView[_GroupsScope], ...] = (
    CorpusView(corpus_overview.GROUP_MEANS_VIEW, _render_group_means),
    CorpusView("Overlaid distributions", _render_overlaid_distributions),
    CorpusView("Difference word profile", _render_difference_profile),
    CorpusView(OVERLAID_PROFILES_VIEW, _render_overlaid_profiles),
    CorpusView("Side-by-side summary bars", _render_summary_bars),
    CorpusView("Within-participant contrast", _render_within_contrast),
    CorpusView("Two-group word heatmap", _render_two_group_heatmap),
)


def render_group_comparison_tab(
    ctx: CorpusContext, toolbar: DeltaGenerator | None = None
) -> None:
    """*How do two groups differ?* — two cohorts side by side."""
    words_filtered, fixations_filtered = ctx.words, ctx.fixations
    if fixations_filtered.empty and words_filtered.empty:
        st.info("No data after filtering.")
        return
    toolbar = toolbar or st.container(horizontal=True, vertical_alignment="bottom")
    measure_host = ctx.measure_host or toolbar.container()
    editor = toolbar.popover("Edit groups", icon=ICONS["edit"], on_change="rerun")
    settings = _chart_settings(toolbar)
    view = _view_menu(settings, _GROUPS_VIEWS, key="cmp_view")
    ctx = _with_compared_datasets(ctx, editor)
    words_filtered, fixations_filtered = ctx.words, ctx.fixations
    spec_a, spec_b, label_a, label_b = _render_group_definition(
        words_filtered, fixations_filtered, key="cmp", two_groups=True, host=editor
    )
    if spec_a is None or spec_b is None:
        return
    # Every chart keys its series by label, so equal labels would merge A
    # into B; from here on both read apart, the caption included.
    label_a, label_b = distinct_group_labels(label_a, label_b)
    # Each group's fields resolved to readings before any measure reads
    # them, so a field the fixations lack does not pool every fixation into
    # both groups. The recipes keep the definitions (`spec_a` / `spec_b`).
    cohort_a = _resolve_cohort(spec_a, words_filtered, fixations_filtered)
    cohort_b = _resolve_cohort(spec_b, words_filtered, fixations_filtered)
    if _cohort_unavailable(st, [(label_a, cohort_a), (label_b, cohort_b)]):
        return
    use_a, use_b = cohort_a.spec, cohort_b.spec
    readings_a = _cohort_reading_keys(fixations_filtered, words_filtered, use_a)
    readings_b = _cohort_reading_keys(fixations_filtered, words_filtered, use_b)
    g = _GroupsScope(
        ctx,
        view.name,
        measure_host,
        settings,
        label_a,
        label_b,
        spec_a,
        spec_b,
        use_a,
        use_b,
        readings_a,
        readings_b,
        set(readings_a.get_level_values("participant_id")),
        set(readings_b.get_level_values("participant_id")),
    )
    if not readings_a.empty and readings_a.equals(readings_b):
        st.info(
            "Both groups contain the same readings. Change a group selection to compare different readings."
        )
    scope_a, scope_b = (
        group if name == group else f"{group} ({md_literal(name)})"
        for group, name in (("Group A", label_a), ("Group B", label_b))
    )
    st.caption(
        f"**{scope_a}**: {_n_readers(len(g.ids_a))} · **{scope_b}**: "
        f"{_n_readers(len(g.ids_b))}"
        + (
            f" · **{g.shared} in both**, so the two groups are not independent."
            if g.shared
            else " · no participant in both."
        )
    )
    view.render(g)


#: Each Corpus Analysis section's view, drawn under its destination.
_SECTION_VIEWS: dict[CorpusSection, Callable[[CorpusContext], None]] = {
    CorpusSection.OVERVIEW: _render_overview,
    CorpusSection.TEXT_CHARACTERISTICS: _render_text_characteristics,
    CorpusSection.PER_TEXT: render_per_text_tab,
    CorpusSection.PER_SENTENCE: _render_per_sentence_tab,
    CorpusSection.PER_PARTICIPANT: render_per_reader_tab,
    CorpusSection.GROUPS: render_groups_tab,
}
