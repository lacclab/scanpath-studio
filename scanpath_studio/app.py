"""Scanpath Studio Streamlit app.

This is the main entry point for the Streamlit application that visualizes
eye-tracking scanpaths over text.

Architecture:
    - Entry point: main() function configures Streamlit and orchestrates the UI
    - Data flow: CSV upload → schema inference → normalization → filtering → plotting
    - UI structure: a top navigation bar over three views (🗺️ Scanpath,
      📊 Corpus Analysis, 🗂️ Data Management)

Data Pipeline:
    1. Load raw CSVs (words + fixations + optional raw gaze)
    2. Infer schema via candidate column matching
    3. Normalize to canonical column names
    4. Apply participant/trial/text filters
    5. Build trial combinations for selection
    6. Render visualizations with user-controlled settings

Usage:
    # Development mode (watch for changes):
    $ streamlit run scanpath_studio/app.py

    # Package mode:
    $ python -m scanpath_studio
    # or
    $ scanpath-studio
"""

from __future__ import annotations

import base64
import contextlib
import copy
import functools
import hashlib
import html
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple, assert_never, cast

import pandas as pd
import streamlit as st
from streamlit import runtime

# Allow running via `streamlit run scanpath_studio/app.py` by adding the
# repository root to sys.path when executed as a script instead of a package.
if __package__ is None or __package__ == "":
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))

from scanpath_studio import (
    data_source,
    dataset_credit,
    dataset_table,
    dialogs,
    loading,
    page_scripts,
    progress,
    sample_store,
    ui_mode,
    wizard_shell,
    wizard_watch,
)
from scanpath_studio import metadata as metadata_mod
from scanpath_studio import trial_filters as tf
from scanpath_studio import updates as update_check
from scanpath_studio.analysis_pool import (
    AnalysisPool,
    data_scope_text,
    pool_filter_frames,
    render_analysis_pool_bar,
)
from scanpath_studio.annotations import ANNOTATIONS_STATE_KEY, filter_keys
from scanpath_studio.annotations_ui import render_dataset_annotations
from scanpath_studio.build_info import (
    DEV_APP_URL,
    STABLE_APP_URL,
    BuildInfo,
    build_info,
)
from scanpath_studio.column_names import (
    ACTIVE_COLUMN_NAMES_KEY,
    ColumnNames,
    active_all,
)
from scanpath_studio.column_names import active as active_names
from scanpath_studio.constants import (
    _VIEW_CORPUS,
    _VIEW_SCANPATH,
    AUTHOR_CHOICE,
    BUILTIN_SHOWN_NAMES,
    CITATION,
    DATA_CURRENT,
    DATA_EDITOR_KEY,
    DATA_EDITOR_OFFSCREEN_KEY,
    DATA_INSPECTION_KEY,
    DATA_LIBRARY,
    DATA_OVERVIEW_KEY,
    DATA_PAGE_KEY,
    DATA_PAGE_OFFSCREEN_KEY,
    DATA_STORAGE,
    DATA_WORKSPACE_KEY,
    DATA_WORKSPACE_LAST,
    DATA_WORKSPACE_REQUEST,
    DATASET_ALIASES_KEY,
    DATASET_COUNTS_STORE_KEY,
    DATASET_DESCRIPTIONS_KEY,
    DATASET_EDITOR_OPEN_KEY,
    DATASET_NAME_MAX_CHARS,
    DATASET_SETUP_OVERRIDES_KEY,
    DATASET_STIMULUS_IMAGES_KEY,
    DEFAULT_STIMULUS_IMAGE_PATTERN,
    DEMO_CHOICE,
    DOWNLOAD_DIR_ENV,
    DOWNLOAD_DIR_KEY,
    EXAMPLE_CHOICE,
    FOCUS_MAPPING_KEY,
    HEBREW_SAMPLE_CHOICE,
    MANUAL_SAMPLE_CHOICE,
    MANUAL_SAMPLE_CHOICES,
    NO_DATASET_CHOICE,
    ONESTOP_CHOICE,
    ONESTOP_PUBLIC_DEFAULT_DIR,
    ONESTOP_REGIME_CHOICES,
    ONESTOP_REGIME_LABELS,
    ONESTOP_REGIME_SOURCE_TOKENS,
    POTEC_CHOICE,
    POTEC_DEFAULT_DIR,
    PUBLIC_DATASETS_CHOICE,
    RAW_GAZE_LINK_FOR_KEY,
    RAW_GAZE_SEEDED_FOR_KEY,
    RAW_GAZE_SNAP_RESTORE_KEY,
    SETUP_OVERRIDE_FOR_KEY,
    SETUP_OVERRIDE_RESTORE_KEY,
    SETUP_OVERRIDE_SESSION_KEYS,
    SYNTHETIC_CHOICE,
    TRIAL_IDENTITY_FULL_KEY,
    UPLOAD_CHOICE,
    UPLOAD_FILE_TYPES,
    VIEW_DATA,
    WIZARD_FOOTER_DIVIDER_GAP,
    WIZARD_STAY_KEY,
    data_checks_enabled,
    plural,
    preprocessing_enabled,
    upload_limit_mb,
)
from scanpath_studio.controls import (
    BG_CHOICES,
    FIX_FIELD_SPECS,
    RAW_GAZE_FIELD_SPECS,
    WORD_FIELD_SPECS,
    _form,
    _pin,
    _shadow_key_missing,
    _split,
    clear_trial_filter,
    clear_trial_filters,
    column_mapping_from_state,
    column_mapping_ui,
    has_active_trial_filters,
    metadata_readings,
    read_trial_filters,
    render_plot_background,
    shadow_widget_key,
    unique_field_labels,
    viz_settings_from_state,
)
from scanpath_studio.corpus_tab import (
    CorpusContext,
    CorpusPage,
    render_corpus_analysis_tab,
)
from scanpath_studio.crash_report import guarded
from scanpath_studio.data import (
    FIX_OPTIONAL_FIELDS,
    IDENTITY_SCHEMA_FIELDS,
    PLACEHOLDER_PARTICIPANTS,
    TRIAL_IDENTITY_SAMPLE,
    WORD_OPTIONAL_FIELDS,
    FrameKey,
    NormalizedPair,
    ReadPlan,
    adopt_source,
    assign_derived,
    assign_new,
    clear_frame_cache,
    compute_canvas_size,
    count_trials,
    dataset_part_catalog,
    default_filters,
    diagnose_filters,
    diagnose_trial_identity,
    empty_fixations_frame,
    empty_words_frame,
    filter_data,
    filter_frame_to_keys,
    filter_to_keys,
    filter_to_keys_cached,
    filter_trials,
    forget_frame_cache,
    frame_cache,
    frame_fingerprint,
    hashable_key,
    header_only_error,
    identity_text_plan,
    load_sample_data,
    match_stimulus_images,
    normalize,
    normalized_example_raw_gaze,
    normalized_sample_raw_gaze,
    onestop_data_dir,
    onestop_full_bundle_exists,
    plan_table_read,
    pop_read_notes,
    preprocess_fixation_stage,
    propose_fix_schema,
    propose_raw_gaze_schema,
    propose_word_schema,
    raw_gaze_in_pool,
    raw_gaze_trial_keys,
    read_table,
    read_table_columns,
    read_table_sample,
    read_tables,
    select_trials_cached,
    set_digest,
    stamp_source,
    stimulus_image_source,
    text_ids,
    trial_filter_conflict_note,
    trial_identity_warning,
    trial_keys,
    upload_exceeds_limit,
    uploaded_files_total_bytes,
    validate_fix_schema,
    validate_raw_gaze_schema,
    validate_word_schema,
    zip_member_split,
)
from scanpath_studio.data_fields import TableKind, TableName
from scanpath_studio.dataset_table import (
    CORPUS_ROW_PREFIX,
    DATASET_COUNT_FIELDS,
    CatalogueEntry,
    DatasetRow,
)
from scanpath_studio.datasets import (
    POTEC_FIX_SCHEMA,
    POTEC_MONITOR,
    POTEC_WORD_SCHEMA,
    onestop_download_bytes,
)
from scanpath_studio.debug_log import (
    _debug_dialog,
    debug_enabled,
    install_log_capture,
    log_state_change,
    seed_debug_mode,
    timed,
)
from scanpath_studio.easter_egg import render_easter_egg
from scanpath_studio.empty_start import (
    SAMPLE_DOWNLOAD_ASKED_KEY,
    opens_empty,
    render_no_dataset_note,
    render_open_recordings,
)
from scanpath_studio.experimental_setup import (
    FONT_CHOICES,
    FONT_PT_RANGE,
    FONT_PX_RANGE,
    OTHER_FONT,
    Provenance,
    SetupSnapshot,
    font_choice,
    font_choice_css,
    font_other_text,
    font_size_px,
    stimulus_font_css,
)
from scanpath_studio.feedback import _feedback_dialog
from scanpath_studio.fields import row_label
from scanpath_studio.figure_style import (
    DEFAULT_BACKGROUND_COLOR,
    DEFAULT_FIGURE_SIZE,
    DEFAULT_LINE_SPACING,
    FONT_FAMILY,
    WORD_LABEL_COLOR,
)
from scanpath_studio.html_embed import embed_html_iframe
from scanpath_studio.icons import ICONS, icon_html, md_literal, spoken
from scanpath_studio.menu import (
    render_nav,
    render_top_menu,
    view_label,
)
from scanpath_studio.metadata_editor import render_metadata_section
from scanpath_studio.multipart import screen_rows
from scanpath_studio.persistence import (
    PERSIST_ENV_VAR,
    SAVE_CONFLICT_KEY,
    SAVE_FAILED_KEY,
    cache_failure,
    cache_status,
    clear_local_state,
    clear_saved_work,
    consume_restore_skipped,
    counts_key,
    discard_failed_dataset,
    discard_failed_metadata,
    failed_datasets,
    failed_metadata,
    human_size,
    is_loopback_url,
    local_state_restored,
    persistence_enabled,
    persistence_paused,
    restore_local_state,
    restored_from_cache,
    restored_summary,
    retry_cache_restore,
    retry_failed_datasets,
    retry_failed_metadata,
    save_local_state,
    server_bound_to_loopback,
    session_was_restored,
)
from scanpath_studio.session_keys import (
    COLUMN_MAPPING_PREFIX,
    PARAM_CORPUS,
    PARAM_DATASET,
    PARAM_DATASET_DIGEST,
    PARAM_DATASET_ID,
    SINGLE_TRIAL_ID,
)
from scanpath_studio.source_tables import (
    Converted,
    Schemas,
    SourceTable,
    SourceTables,
    composite_trial_parts,
    convert_pair,
    convert_raw_gaze,
    converted,
    read_as_text,
)
from scanpath_studio.styles import compact_css, get_app_css, widen_menu
from scanpath_studio.tabs import (
    _EDITOR_KEY_NOISE,
    _REMAP_DIRTY_KEY,
    _TABLE_LABELS,
    EDITOR_NAME_FIELD_KEY,
    REMAP_SAVE_KEY,
    STIMULUS_JOIN_NOTICE_KEY,
    _render_column_mapping_section,
    build_figure_settings,
    commit_builtin_setup,
    dataset_editor_is_dirty,
    discard_editor_widgets,
    forget_empty_view_defaults,
    forget_kept_reads,
    render_data_health,
    render_data_tables,
    render_dataset_editor_footer,
    render_dataset_summary,
    render_scanpath_view_without_data,
    render_settings_file,
    render_single_trial_tab,
    render_trial_identity_section,
    request_remap_save,
)
from scanpath_studio.tour import (
    build_tutorial_context,
    maybe_show_tutorial_library,
    maybe_show_welcome_tour,
    render_spotlight_tour,
    render_use_case_tutorial,
    restore_sample_on_rerun,
    sample_replay_outside_scanpath,
    stash_tutorial_context,
)

# NOTE: ``scanpath_studio.wizard`` is imported lazily inside the two functions
# that use it (resolve_data_source, main), not here. wizard does
# ``from . import app`` at module top, so a top-level import here forms a cycle:
# under ``streamlit run app.py`` the script isn't registered as
# ``scanpath_studio.app``, so wizard's ``from . import app`` re-imports app fresh,
# re-entering this import while wizard is still half-loaded → ImportError.
# Deferring it lets app finish loading before wizard is ever imported.
from scanpath_studio.trial_picker import (
    build_combo_options,
    combo_source,
    extract_trial,
    reading_key,
    split_reading_key,
    trial_id_layout,
)
from scanpath_studio.upload_ui import say_read_error
from scanpath_studio.url_state import (
    AUTHORING_LINK_SOURCES,
    BUILTIN_LINK_SOURCES,
    CORPUS_SOURCE_TOKEN,
    _apply_pending_trial_selection,
    _apply_uploaded_plot_config,
    _apply_url_preset,
    _apply_url_trial_selection,
    _go_data,
    _go_scanpath,
    _render_share_body,
    apply_pending_preprocessing,
    corpus_choice_for_slug,
    link_dataset_notice,
    link_sets,
    link_setup_keys_for,
    resolve_link_compare_source,
    resolve_link_dataset,
    scope_link_setup,
)

from .dataset_identity import dataset_share_id, unique_name
from .widget_model import (
    ModelMenu,
    commit_deferred_edits,
    dataset_owner,
    discard_editor_value,
    edit_model,
    widget_render,
)

try:
    # The desktop app's own *Update & restart* ships with the desktop bundle
    # alone, as a top-level module beside its launcher. A pip install, a
    # checkout and the hosted demo have none, and no install it could update.
    import desktop_update
except ModuleNotFoundError as exc:
    # Only its own absence: a dependency missing inside it still fails loudly.
    if exc.name != "desktop_update":
        raise
    desktop_update = None

if TYPE_CHECKING:  # pragma: no cover - typing only
    from desktop_update import Install, UpdateResult
    from streamlit.delta_generator import DeltaGenerator
    from streamlit.runtime.uploaded_file_manager import UploadedFile


def public_datasets_enabled() -> bool:
    """Whether the "Public datasets" source (PoTeC, OneStop) is offered.

    Enabled by default; set ``SCANPATH_PUBLIC_DATASETS=0`` (or ``false`` / ``no``)
    to hide it. Read at call time so tests can toggle the env var."""
    raw = os.environ.get("SCANPATH_PUBLIC_DATASETS", "").strip().lower()
    return raw not in ("0", "false", "no")


def _cookies() -> dict[str, Any]:
    """The browser's cookies, or none where there is no request (AppTest, bare mode)."""
    try:
        return dict(st.context.cookies)
    except Exception:
        return {}


def configure_page() -> None:
    """Streamlit page config, custom CSS and the page's listener scripts.

    No ``initial_sidebar_state``: nothing writes to ``st.sidebar`` (see
    :mod:`scanpath_studio.menu`), so Streamlit renders no sidebar chrome to
    collapse.
    """
    st.set_page_config(
        page_title="Scanpath Studio - Visualization of Eye Movements in Reading",
        # The favicon is an emoji on purpose: Streamlit draws an emoji
        # page icon as an inline SVG, but turns a `:material/…:` one into a
        # fonts.gstatic.com URL — a request to Google on every page load, and no
        # icon at all offline or in the desktop bundle.
        page_icon="👀",
        menu_items={"Get help": build_info().docs_url},
        layout="wide",
    )
    st.html(_app_stylesheet())
    # Seeded here, not later in the run: the stylesheet below hides one mode's
    # containers, so it needs the mode on the very first run.
    ui_mode.seed_mode(st.session_state, st.query_params, _cookies())
    st.html(ui_mode.mode_css(ui_mode.current_mode()))
    page_scripts.render()


#: The app's wordmark, shown in Streamlit's own header. Inside the
#: package so it ships with a pip install — see `pyproject.toml`'s
#: `package-data`, and `desktop/scanpath_studio.spec` for the frozen build.
LOGO_PATH = Path(__file__).parent / "assets" / "scanpath_studio_title_logo.png"
#: The same wordmark with light text, for the dark theme. Both are
#: transparent, so neither theme draws a tile behind them.
LOGO_DARK_PATH = LOGO_PATH.with_name("scanpath_studio_title_logo_dark.png")
#: The wordmark's height in the header, in CSS pixels; Streamlit caps it to fit.
_LOGO_HEIGHT_PX = 44


@functools.cache
def _app_stylesheet() -> str:
    """The app stylesheet as sent: compacted, for a style-only `st.html`.

    Not a markdown block: Streamlit applies a markdown block's raw HTML only
    once its own HTML renderer has loaded and parsed the whole block, which on
    a slow connection left the first screen unstyled for seconds. Built once
    per process — the sheet depends on nothing but module constants, and
    compacting it costs ~10 ms, on every rerun otherwise.
    """
    return compact_css(get_app_css())


@functools.cache
def _logo_theme_css() -> str:
    """CSS that swaps the header wordmark for its dark variant in dark mode.

    ``st.logo`` takes one image, and the server cannot tell the theme reliably
    (``st.context.theme`` is wrong on first load and right after a switch). So
    the swap happens in CSS: ``light-dark()`` follows the theme Streamlit puts
    on the page, instantly; a browser without image support in ``light-dark()``
    drops that line and falls back to the OS preference.
    """
    if not (LOGO_PATH.is_file() and LOGO_DARK_PATH.is_file()):
        return ""

    def _uri(path: Path) -> str:
        return (
            "url(data:image/png;base64,"
            + base64.b64encode(path.read_bytes()).decode()
            + ")"
        )

    light, dark = _uri(LOGO_PATH), _uri(LOGO_DARK_PATH)
    sel = 'img[data-testid="stHeaderLogo"]'
    return (
        "<style>"
        f"@media (prefers-color-scheme: dark) {{ {sel} {{ content: {dark}; }} }}"
        f"{sel} {{ content: light-dark({light}, {dark}); }}"
        "</style>"
    )


def build_marker_css(commit: str) -> str:
    """A style-only `st.html` naming the build's commit as ``--sps-commit`` on
    the page root, for the post-deploy canary to read. Nothing is drawn: a
    style-only `st.html` goes to Streamlit's event container, not a block."""
    safe = "".join(c for c in commit if c in "0123456789abcdef")
    return f'<style>:root {{ --sps-commit: "{safe}"; }}</style>'


def render_build_marker() -> None:
    """Name the running build's commit in the page, every run (`build_marker_css`)."""
    st.html(build_marker_css(build_info().commit))


def render_app_logo() -> None:
    """Put the wordmark in the top-left of Streamlit's header.

    ``st.logo`` is the only way into that strip: the nav is drawn there by
    Streamlit itself (``st.navigation(position="top")``), and the page body,
    a row below, cannot reach up into it.

    Must run **before** the nav, and is cheap enough to run on every rerun.
    Falls back silently to nothing when the file is missing: a wordmark is
    chrome, and an editable checkout that has not been reinstalled should still
    open rather than raise on a decoration.
    """
    if not LOGO_PATH.is_file():
        logging.getLogger(__name__).warning(
            "App logo not found at %s; header left bare.", LOGO_PATH
        )
        return
    # The named sizes top out at 32 px, small beside the top nav's links; the
    # PNG is cropped tight, so the pixel height is the mark's own height.
    st.logo(str(LOGO_PATH), size=_LOGO_HEIGHT_PX, link=build_info().docs_url)
    if css := _logo_theme_css():
        # A style-only `st.html` goes to Streamlit's event container: no block.
        st.html(css)


# Base URL for the DiLi Lab (UZH) people pages — three co-author links hang off
# it, so it's factored out rather than repeated in the About markdown.
_DILI = "https://www.cl.uzh.ch/en/research-groups/digital-linguistics/people"


# Human labels for the trial-filter groups, used by the empty-pool report.
_FILTER_GROUP_LABELS = {
    "participants": "Participant",
    "favorites_only": "★ Favorites only",
    "required_tags": "With any of these tags",
    "excluded_tags": "Excluding tags",
}

#: One filter applied alone to ``(words, fixations)``.
_FilterApply = Callable[[pd.DataFrame, pd.DataFrame], tuple[pd.DataFrame, pd.DataFrame]]
#: An empty-pool diagnosis step: ``(label, apply, widget keys)``.
_FilterStep = tuple[str, _FilterApply, tuple[str, ...]]


def _filter_diagnosis_steps(trial_filters: tf.TrialFilters) -> list[_FilterStep]:
    """``(label, apply, keys)`` for :func:`data.diagnose_filters` — one per
    active trial filter, each applying only itself, with the widget keys that
    clear it.

    Condition filters get one step each (named by the column) rather than being
    lumped together, since "which of my six narrowings emptied this?" is exactly
    the question the report has to answer.
    """
    # Each kind together, the condition filters before the ranges; otherwise
    # in the panel's order.
    filters = sorted(
        trial_filters.filters,
        key=lambda f: (
            not isinstance(f, tf.Participants | tf.Membership),
            not isinstance(f, tf.Range),
        ),
    )
    # Each filter goes by the dataset's own name for its column, as the filter
    # panel titles it, and no two share a label.
    names = unique_field_labels(
        [f.column for f in filters if isinstance(f, tf.Membership | tf.Range)],
        active_all(st.session_state).label,
    )
    return [(*_diagnosis_step(f, names), f.widget_keys) for f in filters]


def _diagnosis_step(f: tf.Filter, names: dict[str, str]) -> tuple[str, _FilterApply]:
    """``(label, apply)`` for one filter of :func:`_filter_diagnosis_steps`."""
    match f:
        case tf.Participants(readers=readers, by_metadata=by_metadata):
            label = f"{_FILTER_GROUP_LABELS['participants']} ({len(readers)} selected)"
            # The participant metadata table narrows this same filter, so the
            # step names it rather than blaming the picker alone.
            if by_metadata:
                label = (
                    f"{label} + by participant"
                    if st.session_state.get("filter_participants")
                    else "By participant"
                )
            return label, lambda w, fx: filter_trials(w, fx, participants=list(readers))
        case tf.Membership(column=column, allowed=allowed):
            label = f"{names[column]} = {', '.join(sorted(map(str, allowed))[:4])}"
            if len(allowed) > 4:
                label += ", …"
            return label, lambda w, fx: filter_trials(
                w, fx, metadata={column: set(allowed)}
            )
        case tf.Range(column=column, low=low, high=high, keep_unknown=keep):
            label = f"{names[column]} between {low:,.10g} and {high:,.10g}"
            if not keep:
                label += " (unknown values excluded)"
            return label, lambda w, fx: filter_trials(
                w,
                fx,
                ranges={column: (low, high)},
                drop_unknown=None if keep else (column,),
            )
        case tf.Readings(readings=readings, grains=grains):
            return f"By {' and '.join(grains)} metadata", lambda w, fx: filter_to_keys(
                w, fx, readings
            )
        case tf.Annotation(keyword=keyword, tags=tags):
            label = ": ".join(
                filter(None, (_FILTER_GROUP_LABELS[keyword], ", ".join(tags)))
            )
            return label, _annotation_step(f)
        case _:
            assert_never(f)


def _annotation_step(f: tf.Annotation) -> _FilterApply:
    """A star or tag filter applied alone, to the readings either frame has."""
    keywords = tf.TrialFilters((f,)).annotations

    def _apply(w: pd.DataFrame, fx: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
        present = trial_keys(w) | trial_keys(fx)
        return filter_to_keys(w, fx, set(filter_keys(list(present), **keywords)))

    return _apply


@st.cache_data(show_spinner=False, max_entries=4)
def _c_inclusion_report(_words, _fixes, _samples, _kept, _steps, cache_key):
    """`study_checks.inclusion_report` once per pool, filter set and kept readings.

    ``cache_key`` (:func:`_inclusion_cache_key`) names everything the report
    reads; the frames, the kept readings and the step closures are not hashed.
    """
    from .study_checks import inclusion_report

    w, f = pool_filter_frames(_words, _fixes, _samples)
    # Samples-only readings beside the main tables have unknown conditions.
    # Supply their IDs to the same predicates that decide the normal pool.
    samples = (
        set()
        if _samples is None or _samples.empty
        else raw_gaze_trial_keys(_samples, cache_key=cache_key[0][2])
    )
    extra = samples - trial_keys(w) - trial_keys(f)
    if extra:
        extra_ids = pd.DataFrame(sorted(extra), columns=["participant_id", "trial_id"])
        w = pd.concat([w, extra_ids], ignore_index=True)
    return inclusion_report(w, f, _kept, _steps)


def _inclusion_cache_key(
    frames: tuple[pd.DataFrame | None, ...],
    kept: set[tf.Reading],
    filters: tf.TrialFilters,
    steps: list[_FilterStep],
) -> tuple[object, ...]:
    """What the inclusion report depends on, cheap enough to build every rerun.

    The tables by fingerprint; each step by its label and the filter values it
    decides on (an annotation filter also by the stars and tags it reads); and
    the kept readings. The two reading sets go in as exact, order-free digests
    (`data.set_digest`).
    """
    annotations = None
    if filters.annotations:
        store = st.session_state.get(ANNOTATIONS_STATE_KEY) or {}
        annotations = set_digest(
            (
                key,
                bool(entry.get("star")),
                tuple(sorted(map(str, entry.get("tags") or ()))),
            )
            for key, entry in store.items()
        )
    return (
        tuple(frame_fingerprint(df) for df in frames),
        tuple(label for label, _, _ in steps),
        hashable_key(filters.select_params()),
        filters.readings_digest,
        hashable_key(filters.annotations),
        annotations,
        set_digest(kept),
    )


def _render_inclusion_report(
    words, fixes, samples, selected_readings, filters: tf.TrialFilters
) -> None:
    panel = st.expander(
        "Study inclusion and exclusions", key="study_inclusion", on_change="rerun"
    )
    if not panel.open:
        return
    kept = trial_keys(selected_readings)
    steps = _filter_diagnosis_steps(filters)
    summary, detail = _c_inclusion_report(
        words,
        fixes,
        samples,
        kept,
        steps,
        _inclusion_cache_key((words, fixes, samples), kept, filters, steps),
    )
    panel.dataframe(summary, hide_index=True)
    # The CSVs are written when a download is clicked, not on every rerun.
    panel.download_button(
        "Download inclusion counts",
        data=lambda: summary.to_csv(index=False),
        file_name="inclusion_counts.csv",
        mime="text/csv",
        on_click="ignore",
    )
    panel.download_button(
        "Download readings and exclusion reasons",
        data=lambda: detail.to_csv(index=False),
        file_name="reading_exclusions.csv",
        mime="text/csv",
        on_click="ignore",
    )


def _render_empty_after_filtering(
    words_all: pd.DataFrame,
    fixations_all: pd.DataFrame,
    trial_filters: tf.TrialFilters,
    filter_frames: tuple[Any, ...],
) -> None:
    """Say *which* filter emptied the pool, and offer a way out.

    This measures each active filter against the unfiltered dataset, names the
    one(s) that leave nothing on their own (or reports the combination when each
    is individually fine), and offers to clear **that filter alone** as well as
    all of them, so the user does not have to bisect their filters by hand.

    Rendered as one bordered panel, so the diagnosis reads as belonging to the
    message above it.
    """
    total = count_trials(words_all, fixations_all)
    if not has_active_trial_filters():
        # Nothing is filtering, so the dataset itself is empty — a different
        # problem, and telling the user to loosen filters would be a wild goose
        # chase.
        with st.container(border=True, key="empty_state_panel"):
            st.markdown("#### This dataset has no trials to show")
            st.markdown(
                "Open another dataset, or check this one's column mapping "
                f"under {ICONS['view_data']} **Data Management → Edit dataset**."
            )
        return

    report = diagnose_filters(
        words_all, fixations_all, _filter_diagnosis_steps(trial_filters)
    )
    culprits = [row for row in report if row["empties"]]
    with st.container(border=True, key="empty_state_panel"):
        st.markdown(
            f"#### No trials match your filters\n"
            f"**{plural(total, 'trial')}** before filtering; **0** after filtering."
        )
        rows = culprits or report
        if culprits:
            st.markdown(
                "This filter alone leaves no trials:"
                if len(culprits) == 1
                else "Each of these filters alone leaves no trials:"
            )
        elif report:
            st.markdown(
                "Each filter alone keeps some trials. Their **combination** "
                "leaves none:"
            )
        for i, row in enumerate(rows):
            text_col, clear_col = st.columns([5, 1], vertical_alignment="center")
            kept = "" if row["empties"] else f" (keeps {row['kept']:,} of {total:,})"
            text_col.markdown(f"{row['label']}{kept}")
            if row["keys"]:
                clear_col.button(
                    "Clear",
                    key=f"clear_one_filter_{i}",
                    on_click=clear_trial_filter,
                    args=tuple(row["keys"]),
                    # The funnel is not drawn beside this panel, so the other
                    # filters are re-derived from the frames it filters.
                    kwargs={"frames": filter_frames},
                    help=f"Clear only this filter: {row['label']}.",
                    width="stretch",
                )
        st.button(
            "✕ Clear all filters",
            key="clear_all_trial_filters",
            type="primary",
            on_click=clear_trial_filters,
            help="Reset every trial filter.",
        )


#: The kinds `persistence.restored_summary` counts, in the order the
#: *Saved work* section lists them, with their singular/plural nouns.
_RESTORED_KIND_NOUNS = (
    ("datasets", "dataset", "datasets"),
    ("annotations", "annotation", "annotations"),
    ("designs", "design", "designs"),
    ("metadata", "metadata table", "metadata tables"),
)


def _restored_recap(session=None) -> str:
    """What came back from the recovery cache, as a phrase for the toast.

    "2 datasets and 3 annotations" — only the kinds that actually restored, so
    the sentence never pads itself with the zeros the panel legitimately shows.
    Falls back to "your last session" if it is somehow called with nothing to
    report, which keeps the toast a sentence rather than a hole.
    """
    summary = restored_summary(st.session_state if session is None else session)
    parts = [
        f"{summary[key]:,} {singular if summary[key] == 1 else plural}"
        for key, singular, plural in _RESTORED_KIND_NOUNS
        if summary.get(key)
    ]
    if not parts:
        return "your last session"
    if len(parts) == 1:
        return parts[0]
    return f"{', '.join(parts[:-1])} and {parts[-1]}"


def _pick_download_folder() -> None:
    """📁 beside the Download folder box: a native picker, applied next run."""
    chosen = _pick_directory_dialog()
    if chosen:
        st.session_state[f"{DOWNLOAD_DIR_KEY}_picked"] = chosen
    else:
        st.session_state[f"{DOWNLOAD_DIR_KEY}_no_picker"] = True


def _render_download_folder_section(host) -> None:
    """🗂️ Data Management → Saved work → **Download folder**.

    One folder for every ⬇ Download, so a user chooses where the corpora go once
    rather than per dataset — the per-dataset Data directory box still
    overrides it. Blank means the default (the checkout's ``data/``, or the
    per-user data home: ``%LOCALAPPDATA%`` on Windows). Not drawn where the app
    may not touch local folders — there the server's configuration decides.
    """
    if not local_filesystem_enabled():
        return
    picked = st.session_state.pop(f"{DOWNLOAD_DIR_KEY}_picked", None)
    if picked:
        st.session_state[DOWNLOAD_DIR_KEY] = picked
    st.session_state.setdefault(DOWNLOAD_DIR_KEY, "")
    host = host.expander("Download folder", key="data_download_folder")
    host.caption(
        "New downloads go here unless you choose a folder for a particular dataset. Clear the field to use the default."
    )
    text_col, browse_col = host.columns([4, 1])
    edit_model(
        text_col.text_input,
        "Download folder",
        key=DOWNLOAD_DIR_KEY,
        placeholder=str(_default_download_folder()),
        label_visibility="collapsed",
    )
    browse_col.button(
        # Named for screen readers; the folder icon is all that shows.
        f"{ICONS['folder']} {spoken('Choose the download folder')}",
        wrap=True,
        key=f"{DOWNLOAD_DIR_KEY}_browse",
        help="Browse for a folder",
        on_click=_pick_download_folder,
    )
    if st.session_state.pop(f"{DOWNLOAD_DIR_KEY}_no_picker", False):
        host.caption("Enter or paste the folder path.")


def _retry_cached_datasets() -> None:
    """``on_click``: read the held-back cached datasets again."""
    retry_failed_datasets(st.session_state)


def _remove_cached_dataset(name: str) -> None:
    """``on_click``: delete one held-back dataset's entry and files from the cache."""
    discard_failed_dataset(st.session_state, name)


def _retry_cached_metadata() -> None:
    """``on_click``: read the held-back metadata tables again."""
    retry_failed_metadata(st.session_state)


def _remove_cached_metadata() -> None:
    """``on_click``: delete the held-back metadata tables' stored copy."""
    discard_failed_metadata(st.session_state)


def _retry_unreadable_cache(app_url: str) -> None:
    """``on_click``: try the whole cache again, as a reload would."""
    retry_cache_restore(st.session_state, app_url)


def _clear_unreadable_cache() -> None:
    """``on_click``: delete a cache that cannot be read; saving resumes."""
    clear_local_state(st.session_state)


def render_cache_recovery_notice(host, app_url: str, *, key: str) -> bool:
    """What of the recovery cache this session could not restore, with actions.

    Drawn where the recovery notices go (the page's notices) and again in
    🗂️ Data → *Saved work*, with ``key`` keeping the two sets of
    buttons apart. Two cases, never the third — a cache that is absent, or was
    cleared on purpose, is not a failure and says nothing:

    - **a dataset** whose files are missing or unreadable. The rest restored;
      this one is held back, and kept in the cache — every save writes it back
      as it was — so **Retry** can read it once its file is back, and **Remove
      saved copy** deletes it.
    - **the cache as a whole** (a manifest that cannot be read). Saving is
      paused so this session cannot replace it; **Retry** reads it again and
      **Delete saved data** deletes it, after which saving resumes.

    The metadata tables' file is held back the same way as a dataset: kept as
    it is until **Retry** reads it or **Remove saved copy** deletes that copy
    alone.

    Returns whether anything was drawn.
    """
    failure = cache_failure(st.session_state)
    failed = failed_datasets(st.session_state)
    metadata_failure = failed_metadata(st.session_state)
    if not failure and not failed and metadata_failure is None:
        return False
    box = host.container(border=True)
    if failure:
        box.warning(
            f"What was saved on this computer couldn't be read: {failure}. "
            "Nothing was restored. Saving is paused so the saved copy is not "
            "overwritten.",
            icon=ICONS["warning"],
        )
        row = box.container(horizontal=True)
        row.button(
            "Retry",
            icon=ICONS["refresh"],
            key=f"{key}_retry_cache",
            on_click=_retry_unreadable_cache,
            args=(app_url,),
        )
        row.button(
            "Delete saved data",
            icon=ICONS["delete"],
            key=f"{key}_clear_cache",
            on_click=_clear_unreadable_cache,
            help="Permanently delete everything saved on this computer. Saving "
            "resumes.",
        )
        return True
    if metadata_failure is not None:
        box.warning(
            "The metadata tables saved on this computer couldn't be restored: "
            f"{metadata_failure}. The saved copy is kept until you retry or "
            "remove it. Tables you attach meanwhile are not saved.",
            icon=ICONS["warning"],
        )
        row = box.container(horizontal=True)
        row.button(
            "Retry",
            icon=ICONS["refresh"],
            key=f"{key}_retry_metadata",
            on_click=_retry_cached_metadata,
        )
        row.button(
            "Remove saved copy",
            icon=ICONS["delete"],
            key=f"{key}_remove_metadata",
            on_click=_remove_cached_metadata,
            help="Delete the stored metadata tables. Datasets and annotations "
            "are kept.",
        )
    if not failed:
        return True
    box.warning(
        f"{plural(len(failed), 'dataset')} saved on this computer couldn't be "
        "restored. Everything else came back. "
        f"{'They stay' if len(failed) != 1 else 'It stays'} saved until you retry "
        f"or remove {'them' if len(failed) != 1 else 'it'}.",
        icon=ICONS["warning"],
    )
    for index, (name, reason) in enumerate(sorted(failed.items())):
        row = box.container(horizontal=True, vertical_alignment="center")
        row.markdown(f"**{md_literal(dataset_display_name(name))}**: {reason}")
        row.button(
            "Retry",
            icon=ICONS["refresh"],
            key=f"{key}_retry_{index}",
            on_click=_retry_cached_datasets,
        )
        row.button(
            "Remove saved copy",
            icon=ICONS["delete"],
            key=f"{key}_remove_{index}",
            on_click=_remove_cached_dataset,
            args=(name,),
            help="Delete this dataset's stored copy. Its annotations are kept.",
        )
    return True


@dataclass(frozen=True)
class DownloadedDataset:
    """A public corpus whose files are on this computer."""

    choice: str  # its registry label
    name: str  # as the source picker shows it
    folder: str
    #: Its files no other listed download uses — what deleting it removes.
    own: tuple[Path, ...]
    #: Its files another listed download uses too, kept while that one is.
    shared: tuple[Path, ...]


def _files_bytes(paths) -> int:
    total = 0
    for path in paths:
        with contextlib.suppress(OSError):
            total += path.stat().st_size
    return total


def downloaded_public_datasets() -> list[DownloadedDataset]:
    """The public corpora whose files are on this computer.

    Every downloadable registry entry whose ``files_present`` check passes,
    with the files its download wrote (``download_files``) — never the rest of
    its folder, which may hold anything else the user keeps there. The OneStop
    regimes read the same all-regimes reports, so a file two listed corpora use
    is ``shared`` by both and owned by neither.

    Empty where the app may not touch local folders — the files there are the
    server's, not this computer's. Path stats only, never a read.
    """
    if not local_filesystem_enabled():
        return []
    registry = public_dataset_registry()
    found = []
    for choice, spec in registry.items():
        present, files = spec.get("files_present"), spec.get("download_files")
        if not spec.get("downloadable") or present is None or files is None:
            continue
        try:
            if not present():
                continue
            found.append((choice, str(spec["folder"]()), set(files())))
        except _MANIFEST_ERRORS:
            continue
    rows = []
    for choice, folder, files in found:
        others = set().union(*(f for c, _, f in found if c != choice))
        rows.append(
            DownloadedDataset(
                choice=choice,
                name=picker_name_for(choice, registry),
                folder=folder,
                own=tuple(sorted(files - others)),
                shared=tuple(sorted(files & others)),
            )
        )
    return rows


#: What :func:`_delete_download` did — ``(name, bytes freed, error)`` — for the
#: run after it to say.
DOWNLOAD_DELETED_KEY = "_download_deleted"


def _delete_download(choice: str) -> None:
    """The delete dialog's **Delete**: the files that download alone wrote.

    Looked up again rather than taken from the dialog's run, so a file another
    download has come to share since is kept."""
    from scanpath_studio import datasets

    row = next((r for r in downloaded_public_datasets() if r.choice == choice), None)
    if row is None:
        st.session_state[DOWNLOAD_DELETED_KEY] = (choice, 0, "it is not here")
        return
    try:
        freed = datasets.remove_downloaded_files(row.folder, row.own)
    except (OSError, ValueError) as exc:
        st.session_state[DOWNLOAD_DELETED_KEY] = (row.name, 0, str(exc))
        return
    finally:
        # Even a deletion that failed part way may have removed some files.
        _forget_files_present()
    st.session_state[DOWNLOAD_DELETED_KEY] = (row.name, freed, "")


def _announce_download_deleted() -> None:
    done = st.session_state.pop(DOWNLOAD_DELETED_KEY, None)
    if not done:
        return
    name, freed, error = done
    if error:
        st.toast(
            f"Couldn't delete the downloaded {name}: {error}.", icon=ICONS["warning"]
        )
    else:
        st.toast(
            f"Deleted the downloaded {name} ({human_size(freed)}).",
            icon=ICONS["delete"],
        )


@st.dialog(f"{ICONS['delete']} Delete the download?")
@guarded()
def _delete_download_dialog(choice: str) -> None:
    """Confirm deleting one downloaded corpus, saying what goes and what stays."""
    # **Delete** reruns only this dialog, and its files are gone by then, so
    # check for it before looking the corpus up: the whole page reruns, which
    # closes the dialog and announces what was freed.
    if st.session_state.get(DOWNLOAD_DELETED_KEY):
        st.rerun()
    row = next((r for r in downloaded_public_datasets() if r.choice == choice), None)
    if row is None:
        st.markdown("This dataset is no longer on this computer.")
        return
    st.markdown(
        f"This deletes {plural(len(row.own), 'file')} of **{md_literal(row.name)}** "
        f"({human_size(_files_bytes(row.own))}) from `{row.folder}`."
    )
    if row.shared:
        st.markdown(
            f"{plural(len(row.shared), 'file')} "
            f"({human_size(_files_bytes(row.shared))}) are also used by other "
            "downloaded datasets and will be kept."
        )
    st.caption(
        "Anything else in the folder is not touched. You can download it again "
        "from **Dataset library**. There is no undo."
    )
    cancel, confirm = st.columns(2)
    if cancel.button("Cancel", key="saved_here_delete_cancel", width="stretch"):
        st.rerun()
    confirm.button(
        "Delete",
        icon=ICONS["delete"],
        type="primary",
        key="saved_here_delete_confirm",
        width="stretch",
        on_click=_delete_download,
        args=(choice,),
    )


def show_dataset_library() -> None:
    """Open the Dataset library, which checks every corpus' files once as it
    opens: files deleted outside the app, or fetched by another tab, show."""
    _forget_files_present()
    st.session_state[DATA_WORKSPACE_REQUEST] = DATA_LIBRARY


def _on_data_workspace_change() -> None:
    """Data Management's tabs: switching to the Dataset library checks every
    corpus' files again, as opening it from a button does."""
    if st.session_state.get(DATA_WORKSPACE_KEY) == DATA_LIBRARY:
        _forget_files_present()


def open_public_dataset_library() -> None:
    """+ → **Open a public dataset**: the Dataset library, showing the public
    datasets only, wherever the menu was opened."""
    _forget_files_present()
    st.session_state[DATASET_KIND_FILTER_KEY] = [_DATASET_KIND_LABELS["🌐"]]
    st.session_state[DATASET_SEARCH_KEY] = ""
    st.session_state[DATA_WORKSPACE_REQUEST] = DATA_LIBRARY
    st.session_state["main_nav"] = VIEW_DATA


def _public_dataset_button(key: str) -> None:
    """The + menu's **Open a public dataset**, where public datasets are offered."""
    if not (public_datasets_enabled() and public_dataset_registry()):
        return
    st.button(
        "Open a public dataset",
        icon=ICONS["public"],
        key=key,
        help="Browse the public eye-tracking corpora in the Dataset library.",
        on_click=open_public_dataset_library,
        width="stretch",
    )
    # The list is short and growing: say so, so the entry doesn't read as a
    # full catalogue. Counted as the Dataset library's rows are.
    corpora = len(public_catalogue())
    count = "One corpus" if corpora == 1 else f"{corpora} corpora"
    st.caption(f":gray-badge[Beta] {count} so far. More are being added.")


def _render_downloads(host) -> None:
    """The files installed for public datasets have their own location and lifetime."""
    downloads = downloaded_public_datasets()
    host.subheader("Dataset downloads", anchor=False)
    if not downloads:
        host.caption(
            "No public datasets downloaded here yet. Open the library to choose one."
        )
    for index, row in enumerate(downloads):
        line = host.container(horizontal=True, vertical_alignment="center")
        info = line.container(width="stretch")
        info.markdown(f"**{md_literal(row.name)}**")
        size = human_size(_files_bytes(row.own))
        if row.shared:
            size += f" plus {human_size(_files_bytes(row.shared))} shared with other datasets"
        info.caption(f"{size} · `{row.folder}`")
        line.button(
            f"{ICONS['delete']} {spoken(f'Delete the downloaded {row.name}')}",
            key=f"saved_here_delete_{index}",
            help="Delete this download",
            on_click=dialogs.arm,
            args=(dialogs.DeleteDownload(row.choice),),
        )
    host.button(
        "Browse dataset library",
        key="storage_browse_library",
        on_click=show_dataset_library,
    )
    _render_download_folder_section(host)


def _render_saved_here_section(app_url: str, host) -> None:
    """Show what will reopen next time, separately from the public datasets on disk."""
    from . import publication_ui

    with host.container():
        publication_ui.render(key="saved")
    status = cache_status(url=app_url)
    _announce_download_deleted()
    local_files = local_filesystem_enabled()
    layout = host.grid(2, min_column_width=320, gap="medium") if local_files else host
    session = layout.container(
        border=True,
        key="storage_session",
        height="stretch" if local_files else "content",
    )
    if local_files:
        _render_downloads(
            layout.container(border=True, key="storage_downloads", height="stretch")
        )
    session.subheader("Your session", anchor=False)
    if not status["enabled"]:
        off = status["override"] == "off"
        session.markdown(
            "**Automatic saving is off.**"
            if off
            else "**This session ends when you close or refresh the tab.**"
        )
        if off:
            session.caption(
                "Closing or refreshing the tab clears the work in this session."
            )
        session.caption(
            "To keep your work, keep the files you imported and download anything you want to reuse."
        )
        session.markdown(
            "Download favorites, tags and notes under **Current dataset → Annotations**. "
            "For figure settings, use **Scanpath → Share → Settings file**."
        )
        if off:
            session.expander("How to enable saving").caption(
                f"Restart the local app without `--no-persist` or `{PERSIST_ENV_VAR}=0`."
            )
        return
    failure = cache_failure(st.session_state)
    if st.session_state.get(SAVE_CONFLICT_KEY):
        session.warning(
            "This tab has unsaved changes. The details below describe the saved copy.",
            icon=ICONS["warning"],
        )
    elif st.session_state.get(SAVE_FAILED_KEY):
        session.warning(
            "The latest changes could not be saved. Keep this tab open and check the session folder and available disk space.",
            icon=ICONS["warning"],
        )
    elif persistence_paused(st.session_state):
        if not failure:
            session.warning(
                "Automatic saving is paused. Reload to try reopening the saved session.",
                icon=ICONS["warning"],
            )
    elif status["exists"] and not status["readable"]:
        if not failure:
            session.warning(
                "The saved session could not be read. It may be incomplete or from another app version.",
                icon=ICONS["warning"],
            )
    else:
        location = "this computer" if server_bound_to_loopback() else "this server"
        session.markdown(
            f"**Automatic saving is on.** Your work reopens on {location}."
        )
        session.caption(
            "The app saves datasets you add, annotations, designs, and your view and plot settings."
        )
    if restored_from_cache(st.session_state):
        session.caption("Your previous session was restored.")
    render_cache_recovery_notice(session, app_url, key="saved_here_recovery")
    readable = status["exists"] and status["readable"]
    if readable:
        for entry in status["datasets"]:
            session.markdown(
                f"**{md_literal(entry['name'])}** · {human_size(int(entry.get('bytes') or 0))}"
            )
        counts = [
            plural(int(status[name]), unit)
            for name, unit in (
                ("annotations", "annotation"),
                ("designs", "design"),
                ("metadata", "metadata table"),
            )
            if status.get(name)
        ]
        if counts:
            session.caption(" · ".join(counts))
    elif not status["exists"] and not st.session_state.get(SAVE_FAILED_KEY):
        session.caption("Your first saved session will appear here.")
    details = session.expander("Saved session details")
    details.caption(f"Session folder · `{status['directory']}`")
    if status["exists"]:
        details.caption(f"Space used · {human_size(status['bytes'])}")
        if not failure:
            details.button(
                "Clear saved session…",
                icon=ICONS["delete"],
                key="saved_here_clear",
                help="Review what will be deleted before clearing your session.",
                on_click=dialogs.arm,
                args=(dialogs.ClearSaved(),),
            )


#: Set by :func:`_clear_and_start_over` on the emptied session, so the first run
#: of the fresh start says what happened.
STARTED_OVER_KEY = "_started_over"
#: Starting over keeps the sample invitation dismissed and remembers the viewer's
#: Essentials or Full choice until the browser next sends its updated cookie.
_KEPT_ON_START_OVER = (
    "_tour_dismissed",
    "tour_seen",
    ui_mode.CHOSEN_KEY,
    ui_mode.COOKIE_MODE_KEY,
)


def _clear_and_start_over() -> None:
    """*Clear saved session…* → Delete: the files, then the session.

    A callback, so it runs before anything else in the rerun. The link's
    parameters go too, or they would seed the fresh session again."""
    kept = {
        k: st.session_state[k] for k in _KEPT_ON_START_OVER if k in st.session_state
    }
    clear_saved_work(st.session_state)
    st.session_state.update(kept)
    st.session_state[STARTED_OVER_KEY] = True
    st.query_params.clear()


def announce_start_over() -> None:
    """Say, once, that the app started over after *Clear saved session…*."""
    if st.session_state.pop(STARTED_OVER_KEY, False):
        st.toast(
            "Cleared what was saved on this computer. The app started over.",
            icon=ICONS["recovery"],
        )


def saved_items(status: dict[str, Any]) -> list[str]:
    """What *Clear saved session…* deletes, one line each."""
    names = [str(entry["name"]) for entry in status.get("datasets") or []]
    names += [str(entry["name"]) for entry in status.get("damaged") or []]
    items = []
    if names:
        listed = ", ".join(f"`{name}`" for name in names)
        items.append(f"{plural(len(names), 'dataset')} you added: {listed}")
    if status.get("annotations"):
        items.append(plural(int(status["annotations"]), "annotation"))
    if status.get("designs"):
        items.append(f"{plural(int(status['designs']), 'saved design')}")
    if status.get("metadata"):
        items.append(plural(int(status["metadata"]), "metadata table"))
    items.append("the view, trial and plot settings you left")
    return items


@st.dialog(f"{ICONS['delete']} Clear saved session?")
@guarded()
def _clear_saved_dialog(app_url: str) -> None:
    """Confirm *Clear saved session…*, listing what it deletes."""
    st.markdown(
        "This deletes from this computer:\n\n"
        + "\n".join(f"- {item}" for item in saved_items(cache_status(url=app_url)))
    )
    st.caption(
        "The app then starts over, as on a first visit. Your original files are "
        "not touched"
        + (
            ", and neither are the public datasets you downloaded"
            if downloaded_public_datasets()
            else ""
        )
        + ". There is no undo."
    )
    cancel, confirm = st.columns(2)
    if cancel.button("Cancel", key="saved_here_clear_cancel", width="stretch"):
        st.rerun()
    # A callback, so the delete happens before anything else in the rerun
    # (the nav may rerun the script before this dialog is reached again).
    confirm.button(
        "Delete",
        icon=ICONS["delete"],
        type="primary",
        key="saved_here_clear_confirm",
        width="stretch",
        on_click=_clear_and_start_over,
    )
    if st.session_state.get(STARTED_OVER_KEY):
        st.rerun()  # the whole page, which closes this dialog


#: The last *Check for updates* answer, shown under the button until the
#: dialog is opened again. A plain session key, not in the recovery cache's
#: allowlist, so it is never written to disk.
_UPDATE_CHECK_KEY = "_about_update_check"


def _show_page_dialog(app_url: str) -> None:
    """Open the `dialogs.PageDialog` a click armed, before the data and figures
    load. It opens once: closing it, or any later full run, puts it away."""
    dialog = dialogs.armed()
    if not isinstance(dialog, dialogs.PageDialog):
        return
    dialogs.close()
    match dialog:
        case dialogs.About():
            st.session_state.pop(_UPDATE_CHECK_KEY, None)
            _about_dialog()
        case dialogs.Feedback():
            _feedback_dialog()
        case dialogs.Debug():
            _debug_dialog()
        case dialogs.DeleteDownload(choice=choice):
            _delete_download_dialog(choice)
        case dialogs.ClearSaved():
            _clear_saved_dialog(app_url)
        case _:
            assert_never(dialog)


def _about_privacy_line(
    *, local: bool, saving: bool, paused: bool = False, unsaved: bool = False
) -> str:
    """Where this instance processes uploads and whether it saves a recovery copy."""
    if local:
        where = "Your files are processed on this computer."
        saved = "Your work is saved here until you clear it."
    else:
        where = "Your uploads are processed on this server."
        saved = "The server keeps a recovery copy."
    if not saving:
        saved = "The app keeps no recovery copy."
    elif paused:
        saved = "Recovery saving is paused for this session."
    elif unsaved:
        saved = "Your latest changes haven’t been saved."
    return f"{where} {saved}"


@st.dialog(f"{ICONS['about']} About Scanpath Studio", width="medium")
@guarded()
def _about_dialog() -> None:
    """Project information, the software citation and details of this installation."""
    from scanpath_studio.citation import software_apa, software_bibtex

    info = build_info()
    with st.container(gap=None):
        st.markdown("Plot and replay eye movements over the text a participant read.")
        release = f"v{info.release}"
        if info.version != info.release:
            release = f"Based on {release}"
        st.caption(f"{info.channel.title()} · {release}")
        render_easter_egg()
    last = desktop_update.last_result() if desktop_update is not None else None
    if last is not None:
        _render_last_update(last, info.version)

    project, citation, details = st.tabs(
        ["Project", "Citation", "App details"], key="about_sections"
    )
    with project:
        st.markdown("Developed at the Technion and the University of Zurich.")
        with st.expander("Project team"):
            st.markdown(f"""
[Omer Shubi](https://omershubi.github.io/),
[Maya Grossman](https://www.linkedin.com/in/maya-grossman-32b547292/),
[Keren Gruteke Klein](https://kerengruteke.github.io/),
[Deborah N. Jakobi]({_DILI}/lab-members/jakobi.html),
[Ella Lion](https://ella-lion.github.io/),
[Carlson Büth]({_DILI}/lab-members/bueth.html),
[David R. Reich]({_DILI}/lab-members/reich.html),
[Lena Jäger]({_DILI}/group-leader/jaeger.html), and
[Yevgeni Berzak](https://dds.technion.ac.il/people/academic-staff/yevgeni-berzak/).
""")
        st.markdown(
            f"[Documentation]({info.docs_url}) · [Source code]({CITATION['url']})"
        )
        st.caption("Built with AI assistance. Cross-check results before publishing.")

    with citation:
        st.markdown(software_apa())
        with st.expander("BibTeX"):
            st.code(software_bibtex(), language="bibtex", wrap_lines=True)

    with details:
        privacy = _about_privacy_line(
            local=server_bound_to_loopback(),
            saving=persistence_enabled(str(st.context.url or "")),
            paused=persistence_paused(st.session_state),
            unsaved=bool(
                st.session_state.get(SAVE_FAILED_KEY)
                or st.session_state.get(SAVE_CONFLICT_KEY)
            ),
        )
        st.markdown(
            f"**Your data**  \n{privacy} [Privacy details]({info.docs_url}about/#privacy)"
        )
        st.markdown(
            f"**Versions**  \n[What's new in {info.channel.title()}]({info.docs_url}whats-new/)"
            f" · [Stable app]({STABLE_APP_URL}) · [Dev app]({DEV_APP_URL})"
        )
        _render_build_and_updates(info)
        with st.container(horizontal=True):
            if st.button(
                "Troubleshooting & feedback",
                icon=ICONS["faq"],
                key="about_open_feedback",
            ):
                dialogs.arm(dialogs.Feedback())
                st.rerun()
            if st.button(
                "Debug",
                icon=ICONS["debug"],
                key="about_open_debug",
                help="Open the debug log and a snapshot of what's loaded.",
            ):
                dialogs.arm(dialogs.Debug())
                st.rerun()


def _update_check_offered() -> bool:
    """*Check for updates* only where updating means something — a local
    run or the desktop app, i.e. a server on loopback alone. The hosted demo
    runs the `stable` branch, and its visitors have nothing to update."""
    return server_bound_to_loopback()


@st.cache_data(ttl=600, show_spinner=False)
def _latest_release_cached() -> update_check.Release:
    """GitHub's latest release, kept ten minutes: a second click, or a second
    session on this machine, doesn't spend another of the 60 anonymous requests
    an hour. A failure raises, and `st.cache_data` keeps no failed result."""
    return update_check.latest_release()


#: How long About goes on saying how the last update ended.
LAST_UPDATE_SHOWN_S = 7 * 24 * 3600
#: Why a copy without the desktop updater can't update itself: what
#: ``desktop_update.refusal`` says outside the desktop app.
NO_DESKTOP_UPDATER = "Only the desktop app can update itself."


def _render_last_update(last: UpdateResult, current: str) -> None:
    """The outcome the update helper left behind, across the restart.

    Said only of the build that is running: a record that names neither
    ``current`` version — a later install by hand — says nothing, and neither
    does one older than ``LAST_UPDATE_SHOWN_S``.
    """
    if last.at is not None and time.time() - last.at > LAST_UPDATE_SHOWN_S:
        return
    because = f": {last.reason}" if last.reason else ""
    if last.status == "updated":
        if last.version == current:
            st.caption(f"Updated from v{last.previous}.")
    elif last.previous == current:
        # This build is the one that stayed.
        st.warning(
            f"The update to v{last.version} didn't go through{because}. "
            f"This is still v{last.previous}.",
            icon=ICONS["warning"],
        )
    elif last.version == current:
        # A double failure kept the new version's files in place.
        st.warning(
            f"The update to v{last.version} didn't finish cleanly{because}. If "
            f"something misbehaves, download v{last.version} again from the "
            "release page.",
            icon=ICONS["warning"],
        )


def _render_build_and_updates(info: BuildInfo) -> None:
    """Which build this is, and — on a local run — *Check for updates*."""
    if info.version != info.release:
        st.caption(f"Build `{info.version}`", help=info.describe())
    if not _update_check_offered():
        return
    if st.button(
        "Check for updates",
        icon=ICONS["update"],
        key="about_check_updates",
        help="Asks GitHub for the latest release. The app checks only when you click.",
    ):
        # One opaque request of at most 5 s inside a dialog: a spinner, not a
        # loading card.
        with st.spinner("Asking GitHub…"):  # noqa: TID251
            st.session_state[_UPDATE_CHECK_KEY] = update_check.check_for_updates(
                latest=_latest_release_cached
            )
    result = st.session_state.get(_UPDATE_CHECK_KEY)
    if result is not None:
        _render_update_result(result)


def _render_update_result(result: update_check.UpdateCheck) -> None:
    """One *Check for updates* answer: the sentence, then what to do about it."""
    if result.status == "up_to_date":
        st.success(result.message, icon=ICONS["success"])
        return
    if result.status == "ahead":
        st.info(result.message, icon=ICONS["info"])
        return
    if result.status == "error":
        st.warning(result.message, icon=ICONS["warning"])
        return
    st.info(result.message, icon=ICONS["update"])
    if result.install_kind == "desktop":
        _render_desktop_update(result)
    elif result.command:
        st.code(result.command, language="bash")
        st.caption("Then restart the app.")
    if result.latest is not None:
        st.markdown(f"[What's new in v{result.latest.version}]({result.latest.url}) ↗")


def _render_desktop_update(result: update_check.UpdateCheck) -> None:
    """**Update & restart** when this app can update itself, and the
    download either way — beside the button, or instead of it with the reason."""
    if desktop_update is None:
        install, reason = None, NO_DESKTOP_UPDATER
    else:
        install = desktop_update.current_install()
        reason = desktop_update.refusal(result, install)
    clicked = False
    if reason is None:
        clicked = st.button(
            "Update & restart",
            type="primary",
            icon=ICONS["update"],
            key="about_update_restart",
            help="Downloads the new version, checks and tests it, then restarts "
            "into it. Your datasets and settings come back with it.",
        )
    else:
        st.caption(reason)
    if result.download is not None:
        label = (
            "Download instead"
            if reason is None
            else f"Download {result.download.name} ({human_size(result.download.size)})"
        )
        st.link_button(label, result.download.url, icon=ICONS["download"])
    if clicked and install is not None:  # offered only when nothing refused it
        _run_desktop_update(result, install)


def _stop_desktop_update(task_key: tuple[Any, ...]) -> None:
    """Cancel on the update card — the download stops at its next chunk."""
    progress.cancel(task_key)


def _run_desktop_update(result: update_check.UpdateCheck, install: Install) -> None:
    """Download, check and test under a card, then hand over to the helper and quit."""
    if desktop_update is None:  # only the desktop bundle offers Update & restart
        return
    # Offered only when refusal() returned None, which needs a latest release.
    assert result.latest is not None
    task_key = ("desktop_update", loading.session_id())
    try:
        with loading.card(
            st.empty(),
            key="desktop_update",
            title=f"Updating to v{result.latest.version}",
            steps=desktop_update.STEPS,
            step_list=True,
            task_key=task_key,
            cancel=loading.Cancel(
                "Cancel update", _stop_desktop_update, args=(task_key,)
            ),
        ):
            plan = desktop_update.prepare(result, install)
            # Its handshake (up to HANDSHAKE_TIMEOUT_S) is the card's last
            # step, Restarting, and Cancel still stops it there.
            desktop_update.start_swap(plan)
            # At once: the helper is waiting for this process to quit, and a
            # rerun (a click on Cancel, now too late) would stop this script
            # at its next Streamlit call, before a later exit_soon.
            desktop_update.exit_soon()
    except desktop_update.UpdateFailed as error:
        message = str(error)
        if "nothing was changed" not in message.lower():
            message += " Nothing was changed."
        st.error(message, icon=ICONS["error"])
        return
    st.success(
        f"Restarting into v{plan.version}. A new window opens when it's ready, "
        "which can take a minute or two on Windows. You can close this one.",
        icon=ICONS["update"],
    )


# --- Public-dataset access UI (directory + expected files + download) --------
# Shared by the per-corpus loaders below. Each corpus shows the on-disk layout
# it expects (so a user who already downloaded the data knows what to drop
# where) and a found-vs-missing status; downloadable corpora also get a Download
# button. Every loader reads the whole corpus; the global **Narrow by** trial
# filters scope it.

_POTEC_STRUCTURE_MD = """\
**Expected layout**: a clone of
[DiLi-Lab/PoTeC](https://github.com/DiLi-Lab/PoTeC) with its data files, or a
folder that **Download** fills:
```
<dir>/
├─ eyetracking_data/
│  └─ scanpaths/              # per-trial fixation TSVs (or fixations/)
│     └─ *.tsv
└─ stimuli/
   ├─ word_aoi_texts/         # word boxes, one file per text
   │  └─ word_aoi_<text>.tsv   (texts b0–b5, p0–p5)
   └─ aoi_texts/              # character AOIs, one file per text
      └─ <text>.ias
```
"""


def _onestop_structure_md(regime: str) -> str:
    """Expected-files note for one OneStop regime's dataset."""
    from scanpath_studio import datasets

    listing = "\n".join(
        f"├─ {datasets._onestop_report_path(Path('<dir>'), kind, regime, part).name}"
        for part in datasets.onestop_regime_parts(regime)
        for kind in ("ia", "fixations")
    )
    return f"""\
**Expected files**: this dataset's OSF reports, two per screen, directly in
the folder or fetched by **Download**. Only the *Paragraph* reports are
published per reading regime. The other screens' reports are shared by the four
OneStop datasets, and the app reads only this dataset's part of them:
```
<dir>/
{listing}
```
"""


def _project_root() -> Path:
    """Where the *relative* data dirs (``data/OneStop`` etc.) resolve.

    Used to anchor the relative default data dirs and relative user-entered
    paths, so the "found vs. download" status resolves regardless of the
    process cwd (the server may run from anywhere). Computed from this module's
    location, not ``os.getcwd()``.

    That location is only a *project* in a source checkout. In an installed
    copy the folder above the package is ``site-packages`` (or the desktop
    bundle's ``_internal/``), where ⬇ Download would write the corpora into the
    environment — orphaned by ``pip uninstall``, lost with the venv, refused on
    a read-only install. There they resolve under a per-user data directory
    instead (``SCANPATH_STUDIO_DATA_HOME`` overrides it).
    """
    checkout = Path(__file__).resolve().parent.parent
    if (checkout / "pyproject.toml").is_file():
        return checkout
    return sample_store.user_data_home()


def _default_download_folder() -> Path:
    """Where downloads go when nobody chose: ``SCANPATH_STUDIO_DOWNLOAD_DIR``,
    else ``data/`` under :func:`_project_root`."""
    configured = os.environ.get(DOWNLOAD_DIR_ENV, "").strip()
    if configured:
        return Path(_resolve_data_dir(configured))
    return (_project_root() / "data").resolve()


def download_folder() -> Path:
    """The folder every downloadable corpus goes into, one subfolder each.

    The 🗂️ Data page's *Download folder* (a blank box means the default), else
    :func:`_default_download_folder`. A relative entry anchors like a Data
    directory does, and ``SCANPATH_DATA_ROOT`` confines it the same way."""
    chosen = local_folder_setting(DOWNLOAD_DIR_KEY)
    if chosen:
        return Path(_resolve_data_dir(chosen))
    return _default_download_folder()


def _download_target(default_dir: str) -> str:
    """A downloadable corpus' default Data directory under :func:`download_folder`.

    The built-in defaults are ``data/<corpus>``; that ``data/`` is the download
    folder, so ``data/PoTeC`` becomes ``<folder>/PoTeC``. Anything else (an
    absolute path a test or a deployment pinned) is left as it is."""
    rel = Path(default_dir)
    if not default_dir or rel.is_absolute() or rel.parts[:1] != ("data",):
        return default_dir
    return str(download_folder().joinpath(*rel.parts[1:]))


# The corpus **Data directory** box takes a free-text path from the browser,
# stats it, reports the result back into the page, and — via ⬇ Download —
# writes into it. On a local run that's just a file picker. On anything another
# person can reach it's a path-existence oracle plus an arbitrary-directory
# write, and the app has no authentication on any deployment.
#
# With `SCANPATH_LOCAL_FS` unset, local folder access follows the server's bind
# address — on for a server that
# listens on loopback only (`scanpath-studio run`, the desktop app), off for one
# other machines can reach (a bare `streamlit run`, a hosted demo), the same rule
# as the recovery cache. `SCANPATH_LOCAL_FS=1` turns it on for a trusted lab
# server and `=0` forces it off. Off hides the path box, the folder picker and
# the download button; `SCANPATH_DATA_ROOT` then supplies the corpus location
# server-side. Setting `SCANPATH_DATA_ROOT` alone is also useful locally: it
# confines every entered path to that subtree.
LOCAL_FS_ENV = "SCANPATH_LOCAL_FS"
_LOCAL_FS_ON = frozenset({"1", "true", "yes", "on"})
_LOCAL_FS_OFF = frozenset({"0", "false", "no", "off"})
DATA_ROOT_ENV = "SCANPATH_DATA_ROOT"


def local_filesystem_enabled() -> bool:
    """Whether the user may point the app at an arbitrary local directory.

    ``SCANPATH_LOCAL_FS`` set to ``1``/``true``/``yes``/``on`` or
    ``0``/``false``/``no``/``off`` decides. Otherwise, inside a Streamlit server,
    it is on only when that server listens on loopback alone
    (:func:`persistence.server_bound_to_loopback`) — so a hosted
    deployment is safe without remembering to set anything — and outside one
    (the API, the CLI) it is on. Read at call time so tests can toggle it."""
    raw = os.environ.get(LOCAL_FS_ENV, "").strip().lower()
    if raw in _LOCAL_FS_ON:
        return True
    if raw in _LOCAL_FS_OFF:
        return False
    return server_bound_to_loopback() if runtime.exists() else True


def data_root() -> Path | None:
    """The configured allow-root for corpus paths, or ``None`` if unset."""
    raw = os.environ.get(DATA_ROOT_ENV, "").strip()
    return Path(raw).expanduser().resolve() if raw else None


def local_folder_setting(key: str, default: str = "") -> str:
    """A folder committed by a local editor. A hosted session cannot supply one."""
    if not local_filesystem_enabled():
        return ""
    folder = st.session_state.get(key, default)
    return folder.strip() if isinstance(folder, str) and "\x00" not in folder else ""


def active_stimulus_folder() -> tuple[str, str] | None:
    """``(folder, pattern)``: the local folder the open dataset's stimulus pages
    are matched from, or ``None``. The Share subtab's code snippet
    hands it to `api.attach_stimulus_images`, so a snippet that writes
    ``show_stimulus_image=True`` finds the same pages. The dataset is
    the one `_run_app` attaches images for — the demo while it stands in for a
    missing corpus. A machine-local path, so ``None`` wherever local folders
    are not the user's own."""
    if not local_filesystem_enabled():
        return None
    owner = (
        DEMO_CHOICE
        if st.session_state.get(_PLACEHOLDER_SHOWN_KEY)
        else st.session_state.get("data_source_choice")
    )
    source = dataset_stimulus_images(owner)
    return (source["folder"], source["pattern"]) if source else None


def _resolve_data_dir(root: str) -> str:
    """Resolve a possibly-relative data dir against the project root.

    Absolute paths (and ``~``) are used verbatim; a relative path is joined to
    the project root so it resolves no matter where the server was launched from
    (otherwise a cwd other than the repo root reads as "No data found"). A blank
    stays blank (the loader then shows its missing-data note).

    When ``SCANPATH_DATA_ROOT`` is set, the result is confined to that subtree:
    a path resolving outside it — including via ``..`` or a symlink, since
    the comparison is on the *resolved* path — collapses to the root itself
    rather than being passed through to a stat or a download."""
    text = (root or "").strip()
    if not text:
        return text
    expanded = Path(text).expanduser()
    # Unchanged when no allow-root is configured: absolute paths pass through
    # verbatim (resolving them would rewrite a symlinked data dir in the "Found
    # in `…`" line), relative ones anchor to the project root.
    literal = expanded if expanded.is_absolute() else (_project_root() / expanded)
    allow_root = data_root()
    if allow_root is None:
        return str(literal if expanded.is_absolute() else literal.resolve())
    # The containment test is on the *resolved* path, so `..` and symlinks are
    # caught rather than string-matched.
    if not literal.resolve().is_relative_to(allow_root):
        return str(allow_root)
    return str(literal)


#: How long a 📁 click may wait for the user to pick a folder.
_FOLDER_PICKER_TIMEOUT_S = 600

_MACOS_PICKER = 'POSIX path of (choose folder with prompt "Choose a folder")'
# STA + a TopMost owner form, or the dialog opens behind the browser; UTF-8 so a
# folder name outside the console's code page comes back intact.
_WINDOWS_PICKER = (
    "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
    "Add-Type -AssemblyName System.Windows.Forms; "
    "$d = New-Object System.Windows.Forms.FolderBrowserDialog; "
    "$o = New-Object System.Windows.Forms.Form -Property @{TopMost = $true}; "
    "if ($d.ShowDialog($o) -eq 'OK') { [Console]::Out.Write($d.SelectedPath) }"
)
_TK_PICKER = (
    "import tkinter as tk; from tkinter import filedialog; "
    "r = tk.Tk(); r.withdraw(); r.wm_attributes('-topmost', 1); "
    "print(filedialog.askdirectory() or '', end='')"
)


def _folder_picker_command() -> list[str] | None:
    """The command that shows this OS's folder dialog and prints the pick.

    The dialog runs in a child process. In-process tkinter would run on
    Streamlit's script thread, and macOS refuses to open a window off the main
    thread — it aborts the whole server (``NSWindow should only be instantiated
    on the main thread``), so one 📁 click would take the app down. A child has
    its own main thread, and whatever it does cannot reach the server. The
    OS's own dialog comes first; tkinter is the fallback for a Linux desktop
    without zenity or kdialog, and never in the desktop bundle, which ships no
    tkinter and whose ``sys.executable`` is the app itself. ``None`` when there
    is none."""
    if sys.platform == "darwin":
        return ["osascript", "-e", _MACOS_PICKER] if shutil.which("osascript") else None
    if sys.platform == "win32":
        shell = shutil.which("powershell") or shutil.which("pwsh")
        if shell:
            return [shell, "-NoProfile", "-STA", "-Command", _WINDOWS_PICKER]
    elif shutil.which("zenity"):
        return ["zenity", "--file-selection", "--directory"]
    elif shutil.which("kdialog"):
        return ["kdialog", "--getexistingdirectory"]
    if getattr(sys, "frozen", False):
        return None
    return [sys.executable, "-c", _TK_PICKER]


def _pick_directory_dialog() -> str | None:
    """Open a native folder picker and return the chosen path, or None.

    Only works when the app runs on a machine with a display (a locally-run
    app). Returns None — and never raises — on a headless host, with no dialog
    to run, or on a cancelled dialog, so the text input stays the portable
    fallback. The dialog is a child process (:func:`_folder_picker_command`);
    this blocks until it closes.

    Refuses outright on a shared deployment. Degrading to None on a headless
    host is not enough — on a host that *does* have a display, a remote
    visitor clicking 📁 pops a modal dialog on the server's own desktop and blocks
    the thread until someone there dismisses it."""
    if not local_filesystem_enabled():
        return None
    command = _folder_picker_command()
    if command is None:
        return None
    try:
        done = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_FOLDER_PICKER_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    # A cancel exits non-zero (osascript, zenity, kdialog) or prints nothing.
    chosen = done.stdout.strip() if done.returncode == 0 else ""
    # osascript's POSIX path ends in "/"; keep a bare root as it is.
    return (chosen.rstrip("/\\") or chosen) if chosen else None


def _dataset_dir_input(
    cfg, *, default_dir: str, dir_help: str, structure_md: str, key_prefix: str
) -> str:
    """Data-location input + a native **Browse…** button + an Expected-files note.

    Returns the *resolved* directory (relative paths anchored to the project
    root, so the found/download status is correct regardless of cwd). A
    "📁 Browse…" button opens a native folder dialog when available (local app)
    and writes the pick back into the text input; it's silently skipped on a
    headless host, where the text box is the only control."""
    dir_key = f"{key_prefix}_dir"
    # On a shared deployment the path box is a path-existence oracle, so it
    # isn't rendered at all — the location comes from the server's environment.
    if not local_filesystem_enabled():
        configured = _dataset_folder(key_prefix, default_dir)
        cfg.caption(
            f"Reading from the server's configured data location: `{configured}`"
        )
        with cfg.expander("Expected files", expanded=False):
            st.markdown(structure_md)
        return configured
    # A prior Browse pick is applied before the widget instantiates (assigning a
    # widget-backed key inline after render is unreliable — see the source picker).
    picked = st.session_state.pop(f"{dir_key}_picked", None)
    if picked:
        st.session_state[dir_key] = picked
    # A box still showing the default it was given follows a new
    # Download folder; one the user edited keeps what they typed.
    seeded_key = f"{dir_key}_default"
    seeded = st.session_state.get(seeded_key)
    if (
        seeded is not None
        and seeded != default_dir
        and st.session_state.get(dir_key) == seeded
    ):
        st.session_state[dir_key] = default_dir
    st.session_state[seeded_key] = default_dir
    # Seeded rather than `value=`-ed: the two writes above go through session
    # state, and passing both makes Streamlit warn.
    st.session_state.setdefault(dir_key, default_dir)
    text_col, browse_col = cfg.columns([4, 1])
    edit_model(
        text_col.text_input,
        "Data directory",
        help=dir_help,
        key=dir_key,
    )
    # Vertical-align the button with the input (past its label).
    browse_col.markdown("<div style='height:1.7em'></div>", unsafe_allow_html=True)
    if browse_col.button(
        # Named for screen readers; the folder icon is all that shows.
        f"{ICONS['folder']} {spoken('Choose the data folder')}",
        wrap=True,
        key=f"{key_prefix}_browse",
        help="Browse for a folder",
    ):
        chosen = _pick_directory_dialog()
        if chosen:
            st.session_state[f"{dir_key}_picked"] = chosen
            st.rerun()
        else:
            cfg.caption("Enter or paste the folder path.")
    resolved = _dataset_folder(key_prefix, default_dir)
    # A relative entry such as the default `data/PoTeC` resolves against the
    # checkout, or in an installed copy against the per-user data home — on
    # Windows `%LOCALAPPDATA%`, a folder the box never names, so a finished
    # download would look lost. Name the folder it actually means.
    if resolved and resolved != st.session_state[dir_key]:
        cfg.caption(f"Full path: `{resolved}`")
    with cfg.expander("Expected files", expanded=False):
        st.markdown(structure_md)
    return resolved


def _dataset_folder(key_prefix: str, default_dir: str) -> str:
    """The folder :func:`_dataset_dir_input` would resolve, without drawing it.

    The dataset table states every row's status, and a corpus that is not open
    has no loader running to draw its location box. This reads the same state
    the box keeps — a typed path, else the default, which a box still showing
    its old seeded default follows — and resolves it the same way, so the row
    and the loader can never disagree about where the files are.
    """
    if not local_filesystem_enabled():
        return str(data_root()) if data_root() else _resolve_data_dir(default_dir)
    dir_key = f"{key_prefix}_dir"
    typed = local_folder_setting(dir_key, default_dir)
    if typed == st.session_state.get(f"{dir_key}_default"):
        typed = default_dir
    return _resolve_data_dir(typed)


def _potec_folder() -> str:
    return _dataset_folder("potec", _download_target(POTEC_DEFAULT_DIR))


def _onestop_public_folder() -> str:
    """The OSF OneStop folder, which every regime's dataset shares."""
    return _dataset_folder(
        "onestop_public", _download_target(ONESTOP_PUBLIC_DEFAULT_DIR)
    )


def _potec_files_present() -> bool:
    from scanpath_studio import datasets

    return datasets.potec_present(_potec_folder())


def _onestop_files_present(regime: str) -> bool:
    from scanpath_studio import datasets

    root = _onestop_public_folder()
    parts = datasets.onestop_regime_parts(regime)
    return datasets.onestop_present(root, regime=regime, parts=parts)


def _potec_download_files() -> list[Path]:
    from scanpath_studio import datasets

    return datasets.potec_files(_potec_folder())


def _onestop_download_files(regime: str) -> list[Path]:
    from scanpath_studio import datasets

    parts = datasets.onestop_regime_parts(regime)
    return datasets.onestop_files(_onestop_public_folder(), regime=regime, parts=parts)


# Session slot describing a data source the user selected but that
# isn't available locally. Written by `_dataset_access_status` (and the bundle
# sources) on the run it happens, read + cleared by `_render_dataset_unavailable`
# in the main area — and dropped at the start of every full run, so a
# run that returns early never passes it on. Kept out of the loader return
# value so the loaders can keep falling back to the demo corpus and the app
# stays usable.
_UNAVAILABLE_KEY = "_dataset_unavailable"
#: The added dataset a `?dataset=` link opened, so it is opened once.
_LINK_DATASET_OPENED_KEY = "_link_dataset_opened"
#: Whether this run is showing the demo *in place of* the selected
#: corpus. Cleared at the start of every full run and set with the note above
#: (which is consumed before the dataset table draws), so it describes this run
#: on every path, early returns included; a fragment rerun of the table reads
#: the last full run's answer. The table reads it so the demo's rows are never
#: counted as that corpus' "loaded" figures.
_PLACEHOLDER_SHOWN_KEY = "_dataset_placeholder_shown"
#: The corpus the bundled demo last stood in for. While it does, that
#: corpus' annotations are filed under the demo's name: the trials on screen are
#: the demo's, so a star made on them is the demo's, and must not wait under a
#: corpus whose own trials (once it is set up) merely share their ids.
_ANNOTATIONS_STANDIN_KEY = "_annotations_standin_for"
#: The missing-corpus note of a corpus this server can't fetch, kept after the
#: picker has switched to the demo (`_switch_missing_corpus_to_demo`). Unlike
#: `_UNAVAILABLE_KEY` it outlives its run: it is shown while the demo stays
#: open, and dropped when it is dismissed or another dataset is opened.
_UNAVAILABLE_CARRIED_KEY = "_dataset_unavailable_carried"


def annotations_owner(dataset: str) -> str:
    """The dataset whose annotations ``dataset``'s screen shows."""
    if st.session_state.get(_ANNOTATIONS_STANDIN_KEY) == dataset:
        return DEMO_CHOICE
    return dataset


def _annotations_dataset(token: str) -> str:
    """The dataset the annotation store belongs to now, else ``token``."""
    import scanpath_studio.annotations as _annotations

    return _annotations.current_dataset(st.session_state) or token


def _file_annotations_under_shown_dataset(dataset: str) -> None:
    """After the load: point the annotation store at what is actually shown.

    ``annotations.activate_dataset`` runs before the load, when nobody knows
    yet whether ``dataset`` is on disk; the loader then reports the demo
    standing in (:data:`_PLACEHOLDER_SHOWN_KEY`). Remembering which corpus it
    stood in for lets the next run's first activation pick the demo straight
    away — one swap, not a swap and back on every run.
    """
    import scanpath_studio.annotations as _annotations

    if st.session_state.get(_PLACEHOLDER_SHOWN_KEY):
        st.session_state[_ANNOTATIONS_STANDIN_KEY] = dataset
        _annotations.activate_dataset(st.session_state, DEMO_CHOICE, adopt=False)
    elif st.session_state.get(_ANNOTATIONS_STANDIN_KEY) == dataset:
        st.session_state.pop(_ANNOTATIONS_STANDIN_KEY, None)
        _annotations.activate_dataset(st.session_state, dataset, adopt=False)
    # Only now is it known which dataset is shown, so only now may it adopt an
    # old cache's unassigned entries — which are on a built-in or public
    # corpus' trials, since every restored upload was already asked for its own.
    _annotations.adopt_unassigned(st.session_state)


def _note_dataset_unavailable(
    *,
    label: str,
    reason: str,
    action: str,
    root: str | None = None,
    size_hint: str = "",
    download: Callable[[str], None] | None = None,
    key_prefix: str = "",
    switch_to_demo: bool = False,
    offline_hint: str = "",
) -> None:
    """Record that ``label`` couldn't be loaded, for the main-area empty state.

    ``switch_to_demo``: nothing can be done about it from here (this server
    doesn't download), so rather than leave the corpus selected over the demo's
    trials, the run switches the picker to the demo itself
    (`_switch_missing_corpus_to_demo`).

    ``offline_hint``: what to do when the download fails, in place of the
    generic advice to copy the files into the folder the panel names.
    """
    st.session_state[_PLACEHOLDER_SHOWN_KEY] = True
    st.session_state[_UNAVAILABLE_KEY] = dict(
        label=label,
        reason=reason,
        action=action,
        root=root,
        size_hint=size_hint,
        download=download,
        key_prefix=key_prefix,
        switch_to_demo=switch_to_demo,
        offline_hint=offline_hint,
    )


def _nothing_to_stand_in() -> bool:
    """Whether this run's dataset is missing and the sample data is too, so
    the missing-dataset panel already says why there is nothing to show."""
    return bool(
        st.session_state.get(_PLACEHOLDER_SHOWN_KEY)
        and sample_store.sample_folder() is None
    )


def _switch_missing_corpus_to_demo() -> None:
    """Open the demo in place of a corpus this server can't fetch, and rerun.

    Left selected, the corpus' name (say, PoTeC) would sit above the demo's
    trials, with no way to get PoTeC here. Showing the demo *as* the demo keeps
    the picker, the figure's screen and the counts honest, and the note says
    why it switched (`_UNAVAILABLE_CARRIED_KEY`).
    """
    note = st.session_state.get(_UNAVAILABLE_KEY)
    if not (note and note.get("switch_to_demo")):
        return
    st.session_state[_UNAVAILABLE_CARRIED_KEY] = note
    st.session_state["_pending_source_choice"] = DEMO_CHOICE
    st.rerun()


def _dismiss_carried_unavailable_note() -> None:
    st.session_state.pop(_UNAVAILABLE_CARRIED_KEY, None)


def _stop_download(task_key: tuple[Any, ...]) -> None:
    """Stop on a download card — the transfer ends at its next chunk."""
    progress.cancel(task_key)


def _download_with_card(
    slot: DeltaGenerator,
    download: Callable[[str], None],
    root: str,
    *,
    label: str,
    key: str,
) -> None:
    """Run ``download(root)`` under a card with a Stop button."""
    task_key = ("download", loading.session_id(), key)
    with loading.card(
        slot,
        key=f"download_{key}",
        title=f"Downloading {label}",
        task_key=task_key,
        cancel=loading.Cancel("Stop download", _stop_download, args=(task_key,)),
    ):
        try:
            download(root)
        finally:
            # Finished or stopped part way, the folder holds other files now.
            _forget_files_present()


def _download_now(fetch: Callable[[], None], *, offline: str) -> str:
    """Act on a ⬇ Download now click: run ``fetch`` (`_download_with_card`),
    then rerun, so the next run reads the files. When the download fails,
    return the message to show in its place: the error, and ``offline``, what
    to do without the network."""
    # The download is a wait of its own. Take the dataset card and the
    # skeleton down first, or they hide the button and its card while
    # describing a step that isn't what is running.
    loading.release_page()
    try:
        fetch()
    except (OSError, ValueError) as exc:
        return f"Download failed: {exc}\n\nOffline? {offline}"
    st.rerun()


def _stand_in_sentence(*, elsewhere: bool) -> str:
    """How the unavailable-dataset panel's first sentence ends: what is on
    screen in the dataset's place, ``elsewhere`` when the picker switched to
    the sample data for a corpus this server doesn't fetch."""
    if sample_store.sample_folder() is None:
        # Nothing stands in: the sample data is not on this computer either.
        return "."
    if elsewhere:
        return ", so the sample data is open in its place."
    return ". The app is **showing the sample data** for now."


def _render_dataset_unavailable() -> None:
    """A first-class "this corpus isn't here yet" state in the main area.

    When a download-on-demand corpus' files aren't present, the loaders quietly
    fall back to the bundled demo, so without this the plot would show *demo*
    scanpaths as though the choice had taken effect, with only a line in the
    data-location panel to say otherwise. This names the dataset, says what's
    missing and how big the download is, offers the action inline, and states
    plainly that the demo is what's on screen meanwhile
    (`_stand_in_sentence`).
    """
    note = st.session_state.pop(_UNAVAILABLE_KEY, None)
    # Asked for from Open your recordings: the download starts on its own.
    asked = bool(st.session_state.pop(SAMPLE_DOWNLOAD_ASKED_KEY, False))
    switched = False
    if not note:
        # A corpus this server can't fetch already switched the picker to the
        # demo; its note stays while the demo does.
        note = st.session_state.get(_UNAVAILABLE_CARRIED_KEY)
        if note and st.session_state.get("data_source_choice") != DEMO_CHOICE:
            st.session_state.pop(_UNAVAILABLE_CARRIED_KEY, None)
            note = None
        switched = bool(note)
    if not note:
        return
    download = note["download"]
    size = f" · {note['size_hint']}" if note["size_hint"] else ""
    reason = f"{note['reason'][:1].upper()}{note['reason'][1:].rstrip('.')}"
    # One panel, not a banner, a caption, a paragraph and a button stacked in
    # three type colours and three backgrounds: it is a single message. A
    # corpus that opens elsewhere is a fact about this server, not something to
    # fix, so its panel is neutral rather than amber.
    elsewhere = bool(note.get("switch_to_demo"))
    panel_key = "dataset_elsewhere_panel" if elsewhere else "dataset_unavailable_panel"
    with st.container(border=True, key=panel_key):
        if elsewhere:
            # A server that downloads nothing: where the corpus does open, said
            # as a fact rather than as something gone wrong.
            st.markdown(
                f"#### {ICONS['desktop']} {note['label']} opens in the desktop app\n"
                f"{reason}{_stand_in_sentence(elsewhere=True)}"
            )
        else:
            st.markdown(
                f"#### {ICONS['missing_bundle']} {note['label']} isn't here yet\n"
                f"{reason}{_stand_in_sentence(elsewhere=False)}"
            )
        details = [f"{note['action'].rstrip('.')}{size}"]
        if note["root"]:
            # Say where a download will land, not only where it looked.
            verb = "Downloads to" if download is not None else "Looking in"
            details.append(f"{verb} `{note['root']}`")
        st.markdown("\n".join(f"- {line}" for line in details))
        if switched:
            st.button(
                "Dismiss",
                key="dataset_unavailable_dismiss",
                on_click=_dismiss_carried_unavailable_note,
            )
        if download is None:
            return
        clicked = st.button(
            "⬇ Download now",
            key=f"{note['key_prefix']}_download_main",
            type="primary",
        )
        download_slot = st.empty()
        if clicked or (asked and note["key_prefix"] == "sample_data"):
            st.error(
                _download_now(
                    partial(
                        _download_with_card,
                        download_slot,
                        download,
                        note["root"],
                        label=note["label"],
                        key=f"{note['key_prefix']}_main",
                    ),
                    offline=note.get("offline_hint")
                    or "Download the files on another computer and copy them "
                    "into the folder named above.",
                )
            )


def _dataset_access_status(
    cfg,
    *,
    root: str,
    present: bool,
    download: Callable[[str], None],
    size_hint: str = "",
    key_prefix: str = "",
    label: str = "This dataset",
) -> bool:
    """Found / missing status + a **Download** button.

    Returns ``True`` when the corpus is present on disk (ready to load). When
    it's missing, renders a Download button that fetches the files with
    ``download`` then reruns — the next run loads from disk with no
    re-download, and an already-downloaded corpus never re-checks the network.

    A missing corpus is also recorded for the main-area empty state: the
    data-location line alone is easy to miss when the plot keeps rendering demo
    data.
    """
    if present:
        cfg.success(f"Found in `{root}`")
        return True
    cfg.info(
        f"Not downloaded yet{f' ({size_hint})' if size_hint else ''}. "
        f"**Download** saves it to `{root}`."
    )
    # Fetching writes tens-to-hundreds of MB into a browser-supplied path. On
    # a shared deployment that's a remote visitor filling the server's disk, so
    # the corpus has to be placed by whoever runs it.
    if not local_filesystem_enabled():
        cfg.caption(
            "This server doesn't download datasets. Open it in the desktop app "
            "or a pip install, where it downloads in one click. If you run this "
            "server yourself, put the corpus in its data location, or start it "
            "with `SCANPATH_LOCAL_FS=1` on a trusted network."
        )
        _note_dataset_unavailable(
            label=label,
            reason="this server doesn't download datasets.",
            action=f"[Install Scanpath Studio ↗]({_install_url()}) to open it on "
            "your computer, where it downloads once, in one click",
            switch_to_demo=True,
        )
        return False
    _note_dataset_unavailable(
        label=label,
        reason="it hasn't been downloaded yet.",
        action="Download it once; later loads read it from disk",
        root=root,
        size_hint=size_hint,
        download=download,
        key_prefix=key_prefix,
    )
    clicked = cfg.button("⬇ Download", key=f"{key_prefix}_download", type="primary")
    download_slot = cfg.empty()
    if clicked:
        # As for the main area's ⬇ Download now — the dataset card must
        # not cover the download with a step that isn't what is running.
        loading.release_page()
        try:
            _download_with_card(
                download_slot, download, root, label=label, key=key_prefix
            )
        except (OSError, ValueError) as exc:
            cfg.error(f"Download failed: {exc}. Check your connection and retry.")
            return False
        st.rerun()
    return False


def _load_potec_source(location_host=None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Location controls + loader for the PoTeC corpus data source.

    PoTeC can't be loaded through the generic Upload flow (trial/word ids live
    in filenames, fixation coordinates come from a separate character-AoI
    file), so this dedicated source wraps ``datasets.potec_raw_frames``. The
    returned raw frames go through the same normalization as an upload, so the
    Column-mapping panels still appear and stay overridable. The whole
    corpus loads — narrow it with the **Narrow by** trial filters.

    ``location_host`` is the data-location sub-slot (a plain container when
    called without one).
    """
    from scanpath_studio import datasets

    loc = location_host if location_host is not None else st.container()
    root = _dataset_dir_input(
        loc,
        default_dir=_download_target(POTEC_DEFAULT_DIR),
        dir_help="The folder that holds the PoTeC files, or that **Download** "
        "fills. A clone of github.com/DiLi-Lab/PoTeC works.",
        structure_md=_POTEC_STRUCTURE_MD,
        key_prefix="potec",
    )
    present = datasets.potec_present(root)
    _remember_files_present(POTEC_CHOICE, root, present=present)
    ready = _dataset_access_status(
        loc,
        root=root,
        present=present,
        download=datasets.download_potec,
        size_hint=_POTEC_DOWNLOAD_SIZE,
        key_prefix="potec",
        label=POTEC_CHOICE,
    )
    if not ready:
        return load_sample_data()
    try:
        return data_source.editable_public_frames(
            data_source.Public(POTEC_CHOICE), root
        )
    except (FileNotFoundError, ValueError, OSError) as exc:
        loc.error(
            f"Couldn't load PoTeC from `{root}`: {exc}. Check it holds the "
            "**Expected files**."
        )
        return pd.DataFrame(), pd.DataFrame()


def _load_onestop_regime_source(
    location_host=None, *, regime: str
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Loader for one OneStop regime's dataset — every part, from OSF.

    Each reading regime is its own entry in the dataset table, so there are no
    source options to pick: the regime is the dataset, and it holds all of that
    regime's parts (`datasets.onestop_regime_parts`), each part its own trial.
    The reports are the public OSF release, downloaded once into one folder the
    four regimes share (the parts other than Paragraph are the same files for
    all of them). They share the bundled demo's schema, so the raw frames go
    through the normal normalization pipeline and the Column-mapping panels
    still appear. Distinct from the env-var "OneStop (local export)" source.

    ``location_host`` is the data-location sub-slot.
    """
    from scanpath_studio import datasets

    loc = location_host if location_host is not None else st.container()
    parts = datasets.onestop_regime_parts(regime)
    root = _dataset_dir_input(
        loc,
        # Under the one Download folder every public corpus shares.
        default_dir=_download_target(ONESTOP_PUBLIC_DEFAULT_DIR),
        dir_help="The folder to download the OneStop reports into. They stay "
        "there, so only the first load downloads them. The four OneStop datasets "
        "can share it.",
        structure_md=_onestop_structure_md(regime),
        key_prefix="onestop_public",
    )
    present = datasets.onestop_present(root, regime=regime, parts=parts)
    _remember_files_present(ONESTOP_REGIME_CHOICES[regime], root, present=present)
    ready = _dataset_access_status(
        loc,
        root=root,
        present=present,
        download=lambda r: datasets.download_onestop(r, regime=regime, parts=parts),
        size_hint=f"{2 * len(parts)} OSF reports, hundreds of MB each",
        # Per regime: two regimes' Download buttons must not share a key.
        key_prefix=f"onestop_{regime}",
        label=picker_name_for(ONESTOP_REGIME_CHOICES[regime]),
    )
    if not ready:
        return load_sample_data()
    try:
        return data_source.editable_public_frames(
            data_source.Public(ONESTOP_REGIME_CHOICES[regime]), root
        )
    except (FileNotFoundError, ValueError, OSError) as exc:
        loc.error(
            f"Couldn't load OneStop from `{root}`: {exc}. Check it holds the "
            "**Expected files**."
        )
        return pd.DataFrame(), pd.DataFrame()


# A `files_present` check that trips over a malformed file must degrade to "not
# here", not crash the app: `KeyError` is in here because it escapes the usual IO
# triple.
_MANIFEST_ERRORS = (FileNotFoundError, ValueError, OSError, KeyError)


def picker_name_for(choice: str, registry: dict[str, Any] | None = None) -> str:
    """Exactly the name the **Data source** picker renders for ``choice``.

    Anything that tells a user to "select X" must quote this, not the registry
    key. The two differ: the picker shows the entry's `short`, so *"PoTeC —
    Potsdam Textbook Corpus"* is offered as *"PoTeC"*, and a built-in source
    by its `BUILTIN_SHOWN_NAMES` entry (the demo as *"Sample data"*). A remedy
    naming a string that appears nowhere in the list is worse than no remedy —
    the reader hunts for it and concludes the app is broken.

    Pass ``registry`` when formatting a list of options, so one run formats
    every option against **one** snapshot. Re-resolving per option lets an
    option's rendered text change underneath a widget mid-run, and Streamlit
    finds the selected value's formatted form no longer among its own options.
    """
    spec = (registry if registry is not None else public_dataset_registry()).get(choice)
    if spec is None:
        return BUILTIN_SHOWN_NAMES.get(choice, choice)
    return str(spec.get("short") or choice)


# Registry behind the "Public datasets" source: label → loader (renders its own
# data-location controls and returns raw, pre-normalization frames), the corpus'
# presentation-monitor size (canvas default for true-to-scale rendering; None to
# estimate from data extents), and a little presentation metadata (a short name
# for the picker, plus language / size / description / home link shown as a
# caption). To add a corpus: write a loader in datasets.py, wrap it in a
# `_load_*_source` function above, and add one entry here — the
# searchable picker scales as the catalogue grows.

#: A regime dataset's ``?source=`` token → its registry label.
ONESTOP_REGIME_TOKEN_CHOICES = {
    token: ONESTOP_REGIME_CHOICES[regime]
    for regime, token in ONESTOP_REGIME_SOURCE_TOKENS.items()
}

#: What each OneStop regime's dataset says about itself.
_ONESTOP_REGIME_DESCRIPTIONS = {
    "ordinary": "native English speakers reading Guardian articles for "
    "comprehension, without seeing the question first.",
    "information_seeking": "native English speakers reading Guardian articles "
    "after seeing the question they will answer.",
    "repeated": "native English speakers reading a paragraph for the second "
    "time, without seeing the question first.",
    "information_seeking_repeated": "native English speakers reading a "
    "paragraph for the second time, after seeing the question.",
}


#: Each regime's figures, counted from the reports at the OSF version
#: `datasets` pins, through this app's own load (every part, as the regime's
#: dataset loads them) and `_dataset_counts`. The corpus
#: publishes figures for the whole release only, so these are measured, not
#: quoted; the pin is what makes them stay true. A regime not listed has not been
#: counted yet and fills in once it is opened. Recount after a pipeline change
#: that moves trials, texts or screens.
_ONESTOP_REGIME_COUNTS: dict[str, dict[str, int]] = {
    "ordinary": {
        "Participants": 180,
        "Texts": 330,
        "Trials": 10078,
        "Screens": 52369,
        "Words": 2096092,
        "Fixations": 2085412,
    },
    "information_seeking": {
        "Participants": 180,
        "Texts": 330,
        "Trials": 10080,
        "Screens": 62459,
        "Words": 2191989,
        "Fixations": 1944158,
    },
    "repeated": {
        "Participants": 180,
        "Texts": 324,
        "Trials": 1944,
        "Screens": 10080,
        "Words": 399394,
        "Fixations": 296202,
    },
    "information_seeking_repeated": {
        "Participants": 180,
        "Texts": 324,
        "Trials": 1944,
        "Screens": 12023,
        "Words": 416956,
        "Fixations": 260190,
    },
}


def _onestop_regime_entry(regime: str) -> dict[str, Any]:
    """The registry entry for one OneStop regime's dataset.

    ``published_counts`` are this regime's own, measured
    (:data:`_ONESTOP_REGIME_COUNTS`) — never the whole release's, which no single
    regime holds.
    """
    label = ONESTOP_REGIME_LABELS[regime]
    counts = _ONESTOP_REGIME_COUNTS.get(regime)
    extra = (
        dict(
            published_counts=counts,
            published_counts_source=(
                "Counted from the OSF reports at the version this release pins, "
                "by this app's own load of every part of the regime."
            ),
        )
        if counts
        else {}
    )
    return dict(
        **extra,
        loader=partial(_load_onestop_regime_source, regime=regime),
        # One of OneStop's datasets, listed as one corpus in the library.
        family="onestop",
        variant=label,
        # The dataset table's Status, for a row that is not open.
        files_present=partial(_onestop_files_present, regime),
        # Where those files are, and which they are: *Saved work*
        # lists the download and can delete it.
        folder=_onestop_public_folder,
        download_files=partial(_onestop_download_files, regime),
        downloadable=True,
        # OneStop presentation monitor (full-screen px coords). Sourced from
        # Berzak et al. 2025, Sci Data 12:1995, Methods → Apparatus, which
        # states the Dell U2715H at 2560 px × 1440 px over a 597 mm × 336 mm
        # display area.
        monitor=(2560, 1440),
        # Distinct per regime: `short` is the stable identifier a Share link's
        # corpus slug and the code snippet are derived from.
        short=f"OneStop · {label}",
        onestop_regime=regime,
        language="English (L1)",
        size=f"{label} · all screens, from the OSF release",
        description=f"OneStop Eye Movements, {label.lower()}: "
        f"{_ONESTOP_REGIME_DESCRIPTIONS[regime]}",
        link="https://github.com/lacclab/OneStop-Eye-Movements",
    )


#: Corpora published as several datasets, one per variant. A registry entry
#: joins one by naming it as its ``family``, with its ``variant`` label. The
#: Dataset library and the docs list the corpus once, and the library asks for
#: the variant when it is opened; everywhere else (the picker, links, settings
#: files, annotations) each variant is a dataset of its own.
#: ``published_counts`` holds what does not add up over the variants;
#: `dataset_table.catalogue_entries` sums the rest.
PUBLIC_DATASET_FAMILIES: dict[str, dict[str, object]] = {
    "onestop": dict(
        name="OneStop Eye Movements",
        short="OneStop",
        variant_kind="reading regime",
        language="English (L1)",
        link="https://github.com/lacclab/OneStop-Eye-Movements",
        license="CC BY 4.0 (texts: CC BY-SA 4.0)",
        provides="Fixations, word boxes, per-word reading measures and "
        "linguistic annotations, for every screen of a trial. One dataset per "
        "reading regime: " + ", ".join(ONESTOP_REGIME_LABELS.values()) + ".",
        download_size=human_size(onestop_download_bytes(ONESTOP_REGIME_CHOICES)),
        published_counts={"Participants": 360, "Texts": 330},
        published_counts_source=(
            "Participants from the OneStop paper (Berzak et al. 2025). Texts are "
            "the 330 each first-reading regime covers. Trials and fixations add "
            "up the four reading regimes' own counts."
        ),
    ),
}

#: PoTeC's files on disk once downloaded: the OSF archive, extracted, and the
#: AOI files from its repository.
_POTEC_DOWNLOAD_SIZE = "~45 MB"


PUBLIC_DATASET_REGISTRY: dict[str, Any] = {
    POTEC_CHOICE: dict(
        loader=_load_potec_source,
        files_present=_potec_files_present,  # the dataset table's Status
        folder=_potec_folder,  # where those files are
        download_files=_potec_download_files,  # and which they are
        downloadable=True,
        download_size=_POTEC_DOWNLOAD_SIZE,
        provides="Fixations and word boxes. Fixation positions are "
        "reconstructed from the character each fixation landed on.",
        # The schema `load_potec` uses, so the app's Trial ID is the headless
        # one: reader + text, not the text name every reader shares.
        declared_schemas=(POTEC_WORD_SCHEMA, POTEC_FIX_SCHEMA),
        monitor=POTEC_MONITOR,
        short="PoTeC",
        language="German",
        size="75 participants · 12 texts",
        description="Potsdam Textbook Corpus: German experts and novices "
        "reading biology and physics textbook passages.",
        link="https://github.com/DiLi-Lab/PoTeC",
        # What the row shows before anyone opens it.
        published_counts={
            "Participants": 75,
            "Texts": 12,
            "Trials": 900,
            "Words": 142125,
            "Fixations": 404420,
        },
        published_counts_source=(
            "PoTeC's README for participants, texts and trials. Words and "
            "fixations were measured from the released corpus."
        ),
        # Word boxes come from the corpus' own `.ias` character files, but the
        # release discards the recorded screen (x, y) — `datasets._potec_fixations`
        # places each fixation at the centre of the character it names. That is
        # the one provenance fact that changes how a figure is read, so it is
        # the one said on the Data page.
        reading_note="Fixation positions are reconstructed, not recorded: "
        "PoTeC's release keeps no screen coordinates, so each fixation is drawn "
        "at the center of the character it landed on.",
    ),
    # One dataset per reading regime, each holding every part.
    **{
        ONESTOP_REGIME_CHOICES[regime]: _onestop_regime_entry(regime)
        for regime in ONESTOP_REGIME_CHOICES
    },
}


#: The same presentation metadata for the sources that are **not** registry
#: entries — the packaged demo, the synthetic trial, the authoring canvas — so
#: the Data page can answer the same questions about every dataset.
#: Uploads are absent on purpose: nothing here knows anything about them that
#: their own row does not already show.
_BUILTIN_DATASET_ABOUT: dict[str, dict[str, Any]] = {
    DEMO_CHOICE: dict(
        language="English (L1)",
        # The subset `python -m scanpath_studio.update_sample_data` writes. A
        # test recounts these numbers from the files, as it does the counts
        # below.
        description="24 readings by 2 native English speakers of the same 12 "
        "paragraphs from 2 Guardian articles, with fixations, word boxes, "
        "stimulus images and 1,000 Hz raw gaze for every screen, a subset of "
        "OneStop Eye Movements.",
        link="https://github.com/lacclab/OneStop-Eye-Movements",
        # This corpus is pinned with the package (`sample_store`), so its
        # figures are checked against the files themselves — the tests
        # recount them, so regenerating the subset fails a test rather than
        # quietly leaving a stale number in the table.
        published_counts={
            "Participants": 2,
            "Texts": 12,
            "Trials": 24,
            "Screens": 124,
            "Words": 4004,
            "Fixations": 3020,
            "Gaze points": 640_441,
        },
        published_counts_source=(
            "Counted from the files bundled with this release of the package."
        ),
        reading_note="Each reading keeps every screen the reader saw, from the "
        "article's title to the answer feedback, each with the experiment's own "
        "stimulus image. Raw gaze comes from the EyeLink recordings for every "
        "screen. Gaps mark samples without a recorded position.",
    ),
    EXAMPLE_CHOICE: dict(
        language="English, Hebrew",
        # Written by `python -m scanpath_studio.example_study`.
        description="Generated readings by six fictional readers, three with "
        "English as their first language (L1) and three with English as their "
        "second (L2), of three short English texts and one Hebrew text, read "
        "for comprehension or skimmed.",
        published_counts={
            "Participants": 6,
            "Texts": 4,
            "Trials": 24,
            "Screens": 48,
            "Words": 1434,
            "Fixations": 1247,
            "Gaze points": 152_314,
        },
        published_counts_source=(
            "Counted from the files bundled with this release of the package."
        ),
        reading_note="Nothing in it was recorded: the app generates every "
        "fixation and gaze sample, for trying the app out, so it shows no real "
        "person's eye movements. Every trial has a passage screen and a question "
        "screen, with gaze sampled at 500 Hz; one reading (p01, ferry) has a "
        "blink and one (p05, maps) drifts down the screen.",
    ),
    ONESTOP_CHOICE: dict(
        language="English (L1)",
        description="OneStop Eye Movements (native English speakers reading "
        "Guardian articles), read from the lab export at `$ONESTOP_DATA_DIR`.",
        link="https://github.com/lacclab/OneStop-Eye-Movements",
        # Seeded from the *public* release, because that is the only
        # figure that can be known before the export on this machine is read.
        # A lab export is a superset — it carries cohorts the public release
        # does not — so this row is the one where loading more than was
        # published is expected rather than alarming; the ⚠️ is then saying
        # "your export is bigger than the public corpus", which is true.
        published_counts={"Participants": 360},
        published_counts_source=(
            "The public release's figure (Berzak et al. 2025). A lab export can "
            "hold more, such as the L2 cohort, which is not in the public "
            "release. Treat this as a minimum."
        ),
    ),
    MANUAL_SAMPLE_CHOICE: dict(
        language="English",
        description="A scanpath drawn by hand over a short English text, "
        "yours to edit.",
    ),
    HEBREW_SAMPLE_CHOICE: dict(
        language="Hebrew",
        description="An editable right-to-left scanpath over a short Hebrew text.",
    ),
    SYNTHETIC_CHOICE: dict(
        language="English",
        description="A hand-built six-word English trial, for checking what a "
        "plot option does.",
        published_counts={
            "Participants": 1,
            "Texts": 1,
            "Trials": 1,
            "Words": 6,
            "Fixations": 9,
        },
        published_counts_source=(
            "Set by how the trial is built: six words on two lines and nine "
            "fixations, one of them outside the text."
        ),
    ),
    AUTHOR_CHOICE: dict(
        description="Type a text and place fixations on it yourself, for "
        "figures that illustrate a pattern rather than report a recording.",
    ),
}


def dataset_about(token: str, registry: dict[str, Any] | None = None) -> dict[str, Any]:
    """What the dataset table knows about one row beyond its counts.

    One lookup for both halves of the catalogue — a public corpus' registry
    entry and the packaged sources' table above — so neither the table's row nor
    the open dataset's section has to care which kind of dataset it is.
    ``language`` feeds the table's filter; ``description``, ``link`` and
    ``reading_note`` are the lines under *What's in the dataset*. Returns ``{}``
    for an upload, which is the honest answer: nothing here knows anything about
    it that its own row does not already show.
    """
    spec = (registry if registry is not None else public_dataset_registry()).get(token)
    if spec:
        # `published_counts` is a dict living in the registry, so it is copied
        # on the way out — everything else here is an immutable string, and a
        # caller that edited this one in place would be editing the catalogue.
        return {
            key: dict(spec[key]) if key == "published_counts" else spec[key]
            for key in (
                "language",
                "description",
                "link",
                "reading_note",
                # The published figures ride this same lookup rather
                # than a second one, so a public corpus and a packaged source
                # answer for themselves the same way — and an upload answers
                # `{}`.
                "published_counts",
                "published_counts_source",
            )
            if spec.get(key)
        }
    about = dict(_BUILTIN_DATASET_ABOUT.get(token) or {})
    if "published_counts" in about:
        about["published_counts"] = dict(about["published_counts"])
    return about


def public_dataset_registry() -> dict[str, Any]:
    """Every public corpus on offer.

    `PUBLIC_DATASET_REGISTRY` is the literal home of the built-in corpora, and
    every consumer calls this instead of reading the dict.
    """
    return dict(PUBLIC_DATASET_REGISTRY)


def public_catalogue(
    registry: Mapping[str, Mapping[str, object]] | None = None,
) -> list[CatalogueEntry]:
    """The public corpora, one entry each: what the Dataset library lists as
    rows and the docs' *Public datasets* table as lines."""
    return dataset_table.catalogue_entries(
        public_dataset_registry() if registry is None else registry,
        PUBLIC_DATASET_FAMILIES,
    )


def _library_corpus(token: str) -> CatalogueEntry | None:
    """The corpus a library row stands for, when ``token`` is a corpus row's."""
    if not token.startswith(CORPUS_ROW_PREFIX):
        return None
    return next((e for e in public_catalogue() if e.token == token), None)


def _load_public_dataset(
    chosen: str, description_host=None, location_host=None
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Dispatch for a "Public datasets" source.

    The corpus is chosen in the flat source picker and rides
    ``public_dataset_choice``. The selected corpus' compact language · size
    caption and home link render into ``description_host``, under the editable
    description; the loader's data-location controls render into
    ``location_host``. Returns raw, pre-normalization frames.
    """
    spec = public_dataset_registry()[chosen]
    desc = description_host if description_host is not None else st.container()
    facts = " · ".join(f for f in (spec.get("language"), spec.get("size")) if f)
    if facts:
        desc.caption(facts)
    if spec.get("link"):
        desc.markdown(f"[Home page ↗]({spec['link']})")
    return spec["loader"](location_host)


def _public_dataset_monitor(data_choice: str) -> tuple[int, int] | None:
    """The selected public corpus' real monitor size, or None.

    None when another data source is active, or when the selected dataset
    doesn't declare a monitor (canvas then defaults to data extents)."""
    if data_choice != PUBLIC_DATASETS_CHOICE:
        return None
    spec = public_dataset_registry().get(
        st.session_state.get("public_dataset_choice", "")
    )
    return spec.get("monitor") if spec else None


#: The recording-setup values a fresh session pins before anything declares
#: otherwise (`seed_canvas_state`'s `defaults`). The canvas is absent because it
#: is the source's own (`resolve_source_monitor`), and the DPI because it is
#: derived from the canvas and the physical width. The share link reads the
#: same table to leave a setting off while it still equals it
#: (`url_state._link_defaults`).
SETUP_DEFAULTS = {
    "global_monitor_width_mm": 597.0,
    "global_viewing_distance_mm": 800.0,
    "global_base_font_size": 16,
    "global_stimulus_font_pt": 12.0,
    "global_use_stimulus_font_pt": False,
}

#: The font controls a declared stimulus typeface overwrites, and where
#: `seed_canvas_state` parks their pre-snap values so leaving that corpus can put
#: them back. All are wire format (share link + saved config), which is why
#: leaking one across a source switch outlives the session that caused it. The
#: base size is not one: it is the axis, legend and hover text, the user's own.
_FONT_SNAP_KEYS = (
    "global_font_family",
    "global_scale_text_to_boxes",
    "global_use_stimulus_font_pt",
)
_FONT_SNAP_RESTORE_KEY = "_font_snap_restore"

#: The raw-gaze layer's per-dataset default follows the font snap's
#: shape: `constants.RAW_GAZE_SEEDED_FOR_KEY` records the dataset it was
#: last decided for, and `constants.RAW_GAZE_SNAP_RESTORE_KEY` the value it
#: overwrote, so leaving that dataset can put it back. Both are recovery-cache
#: session keys (`persistence._SESSION_KEYS`), so a relaunch onto the same
#: dataset does not decide again over the user's own choice.
_RAW_GAZE_LAYER_KEY = "global_show_raw_gaze"
#: `RAW_GAZE_LINK_FOR_KEY` once the link's visit is over — not None, so the
#: same link, still on the URL, cannot claim another dataset.
_RAW_GAZE_LINK_SPENT = "\x00spent"


def narrowed_raw_gaze(
    raw_gaze: pd.DataFrame,
    filters: tf.TrialFilters,
    *,
    by_condition: bool,
    slot: str = "raw_gaze_narrowed",
) -> pd.DataFrame:
    """The samples table narrowed by the trial filters that apply to it.

    The participant filter always, the condition filters only ``by_condition``
    (a raw-gaze-only dataset), and the trial-metadata readings. With no filter
    set it is ``raw_gaze`` itself; otherwise it is built once per filter change
    in a `frame_cache` and the same object is handed back on every rerun after
    that, rather than re-masking every sample each time. ``slot`` is the
    `frame_cache` slot the copy is kept in: scanpath B narrows its own samples
    in one of its own, so A's and B's do not evict each other."""
    participants, metadata, ranges, drop_unknown = filters.select_params()
    if not by_condition:
        metadata, ranges, drop_unknown = {}, {}, ()
    readings = filters.readings
    if raw_gaze is None or raw_gaze.empty:
        return raw_gaze
    if participants is None and not metadata and not ranges and readings is None:
        forget_frame_cache(slot)
        return raw_gaze

    def _build() -> pd.DataFrame:
        _, narrowed = filter_trials(
            _EMPTY_WORDS,
            raw_gaze,
            participants=participants,
            metadata=metadata,
            ranges=ranges,
            drop_unknown=drop_unknown,
        )
        if readings is not None:
            narrowed = filter_frame_to_keys(narrowed, readings)
        return narrowed

    key = (
        frame_fingerprint(raw_gaze),
        hashable_key(participants),
        hashable_key(metadata),
        hashable_key(ranges),
        filters.readings_digest,
        hashable_key(drop_unknown),
    )
    return frame_cache(slot, key, _build)


#: The words frame `filter_trials` is handed beside the samples — built once.
_EMPTY_WORDS = empty_words_frame()


def seed_raw_gaze_default(
    session,
    source_key: tuple[Any, ...],
    *,
    samples_only: bool,
    link_names_layer: Callable[[], bool] | bool = False,
) -> None:
    """Turn the 🔵 Raw gaze layer on for a dataset whose only gaze is samples.

    The layer defaults off, which would open a dataset with raw gaze and no
    fixations as a blank plot — the only data it has, hidden. So the
    default is **the dataset's**, not the app's: opening a dataset that has raw
    gaze and no fixations (``samples_only``, decided on the unfiltered frames)
    turns the layer on; opening any other dataset leaves it where it was.

    It is decided **once per dataset** (``source_key``, `seed_canvas_state`'s
    key), the way the canvas and font snaps are, which is what lets an explicit
    choice win: switching the layer off on that dataset sticks for as long as it
    stays open, because nothing decides again until the dataset changes. The
    value it overwrote is kept and put back on the way out, so the fixation
    dataset opened next keeps whatever the user had there rather than inheriting
    the raw-gaze one's.

    A share link that named the layer (``link_names_layer``, a callable so it
    is asked only when a decision is due) is the sender's explicit choice **for
    the dataset it was opened on** — the first one decided while the link is on
    the URL (`constants.RAW_GAZE_LINK_FOR_KEY`). There the link's value stands:
    nothing is stashed, and a stash an earlier visit left (the recovery cache
    keeps it) is dropped rather than written back over the link. Another
    raw-gaze-only dataset the user opens afterwards gets its own default.

    A built-in design preset or *Reset* forgets the decision
    (`controls._forget_raw_gaze_default`), so they come back to the dataset's
    default rather than the factory one — a raw-gaze-only dataset with the layer
    off shows no gaze whatever the preset's name. A saved design does not: it is
    the user's own record, its raw-gaze switch included.
    """
    token = "\x1f".join(str(part) for part in source_key)
    if session.get(RAW_GAZE_SEEDED_FOR_KEY) == token:
        return
    link_for = session.get(RAW_GAZE_LINK_FOR_KEY)
    if link_for is None and (
        link_names_layer() if callable(link_names_layer) else link_names_layer
    ):
        link_for = session[RAW_GAZE_LINK_FOR_KEY] = token
    elif link_for is not None and link_for != token:
        # A link is one visit: the first other dataset decided spends it, so
        # coming back to the linked dataset later is an ordinary visit — its
        # value would otherwise drop the stash the dataset in between made.
        link_for = session[RAW_GAZE_LINK_FOR_KEY] = _RAW_GAZE_LINK_SPENT
    from_link = link_for == token
    if from_link:
        # The link's value overwrote nothing, and a stash from before the link
        # must not overwrite it either.
        session.pop(RAW_GAZE_SNAP_RESTORE_KEY, None)
    elif samples_only:
        if RAW_GAZE_SNAP_RESTORE_KEY not in session:
            # Stashed on the first of a run of raw-gaze datasets only, so
            # raw-gaze → raw-gaze → fixations restores the pre-raw-gaze value.
            # `None` = absent: leaving restores the factory default.
            session[RAW_GAZE_SNAP_RESTORE_KEY] = {
                "value": session.get(_RAW_GAZE_LAYER_KEY)
            }
        session[_RAW_GAZE_LAYER_KEY] = True
    else:
        stashed = session.get(RAW_GAZE_SNAP_RESTORE_KEY)
        if isinstance(stashed, dict):
            session.pop(RAW_GAZE_SNAP_RESTORE_KEY, None)
            prior = stashed.get("value")
            if prior is None:
                session.pop(_RAW_GAZE_LAYER_KEY, None)
            else:
                session[_RAW_GAZE_LAYER_KEY] = bool(prior)
    session[RAW_GAZE_SEEDED_FOR_KEY] = token


def _dataset_font(words: pd.DataFrame) -> tuple[float | None, str | None]:
    """The stimulus typeface ``(font_px, css_family)`` a dataset declares, or
    ``(None, None)``.

    A dataset can carry ``stimulus_font_px`` / ``stimulus_font_family`` (the
    font size + family its stimuli were rendered with) on every word; the app
    snaps its font controls to them so the reading text matches the stimulus
    exactly."""
    if words is None or words.empty or "stimulus_font_px" not in words.columns:
        return None, None
    px = pd.to_numeric(words["stimulus_font_px"], errors="coerce").dropna()
    if px.empty:
        return None, None
    family = None
    if "stimulus_font_family" in words.columns:
        fams = words["stimulus_font_family"].dropna().astype(str)
        fams = fams[fams.str.strip() != ""]
        family = fams.iloc[0] if not fams.empty else None
    return float(px.iloc[0]), family


def _stimulus_font_install_hint(
    css_family: str | None,
) -> tuple[str, str | None] | None:
    """``(primary font name, download URL)`` for a stimulus font's CSS stack.

    The overlaid reading text only matches the stimulus image when the exact
    experiment font is installed (we don't bundle it) — the browser otherwise
    falls back per-script, so CJK lands but the half-width Latin in a CJK font
    drifts (URLs/digits render too wide). Returns the human-readable family name
    (first quoted entry of the stack) + a best-effort download link, or None when
    the stack names no specific (quoted) family — a bare CSS generic like
    ``monospace`` has nothing to install. A commercial font Google Fonts does
    not carry (`_UNLINKED_FONTS`) is named with no link."""
    if not css_family:
        return None
    match = re.search(r"'([^']+)'", css_family)
    if match is None:
        return None
    name = match.group(1)
    if name.lower() in _UNLINKED_FONTS:
        return name, None
    # Best-effort source: the experiment fonts are from Google's Noto project.
    url = (
        "https://github.com/notofonts/noto-cjk"
        if "cjk" in name.lower() or "noto" in name.lower()
        else f"https://fonts.google.com/?query={name.replace(' ', '+')}"
    )
    return name, url


#: Commercial fonts that come with an operating system or Office, not from
#: Google Fonts, so a search link there would find nothing.
_UNLINKED_FONTS = frozenset(
    name.lower()
    for name in (
        "Lucida Sans Typewriter",
        "Lucida Console",
        "Courier New",
        "Consolas",
        "Menlo",
        "Monaco",
        "Calibri",
        "Arial",
        "Helvetica",
        "Verdana",
        "Times New Roman",
        "Georgia",
    )
)


@st.cache_data(show_spinner=False)
def _cached_words_join_nothing(
    _words: pd.DataFrame, _fixations: pd.DataFrame, cache_key
) -> bool:
    """Whether a loaded words table shares no (participant, trial) with the
    fixations — memoized, since it dedups both whole frames."""
    if _fixations.empty:
        return False
    return not trial_keys(_words) & trial_keys(_fixations)


#: Said once per page, in the notices strip, while it holds.
WORDS_JOIN_NOTHING_WARNING = (
    f"{ICONS['warning']} **No fixation has word boxes.** A Words table was loaded, but none "
    "of its participant and trial pairs appear in the fixations, so trials draw "
    "without their text or word-level measures. This usually means the **Trial "
    "ID** or **Participant ID** mapping picks different trials in the two "
    "tables, for example a mapping copied from another dataset with the same "
    f"columns. Check those two rows under {ICONS['view_data']} **Data Management → "
    "Edit dataset**."
)


@st.cache_data(show_spinner=False)
def _cached_trial_identity_report(
    _words: pd.DataFrame, _fixations: pd.DataFrame, cache_key, sample_trials=None
) -> dict[str, Any]:
    """The trial-identity diagnosis, memoized on the two frames' fingerprints.

    It groups the whole corpus by trial several times over, so it must not run
    on every rerun — but it also must not be skipped, since the failure it
    catches is invisible in the figure. On a corpus larger than
    ``sample_trials`` it screens a deterministic sample instead (4.23 s → 1.15 s
    on full OneStop); the 🗂️ Data page's *Check every trial* button asks for the
    census by passing ``None``, and lands on its own cache entry.
    """
    # Only a miss gets here — the report is what shows the gated
    # dataset card for the census's seconds.
    progress.report()
    return diagnose_trial_identity(_words, _fixations, sample_trials=sample_trials)


def load_words_and_fixations(
    source: data_source.Demo
    | data_source.Example
    | data_source.Synthetic
    | data_source.Public
    | data_source.ServerBundle,
    participant: str | None = None,
    *,
    description_host=None,
    location_host=None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Load a built-in source, drawing the main view's location controls and notices."""
    if isinstance(source, data_source.Public):
        return _load_public_dataset(source.label, description_host, location_host)
    if isinstance(source, data_source.ServerBundle):
        words, fixations = source.load(participant)
        if words.empty or fixations.empty:
            _note_dataset_unavailable(
                label=ONESTOP_CHOICE,
                reason=(
                    "`$ONESTOP_DATA_DIR` isn't set."
                    if onestop_data_dir() is None
                    else "the export files aren't in `$ONESTOP_DATA_DIR`."
                ),
                action="Set the `ONESTOP_DATA_DIR` environment variable to a "
                "OneStop export folder and restart the app, or open a **OneStop · "
                "…** dataset to download the reports.",
                root=str(onestop_data_dir() or ""),
            )
            return load_sample_data()
        return words, fixations
    if isinstance(source, data_source.Demo) and sample_store.sample_folder() is None:
        _offer_sample_data()
    return source.load()


def _sample_data_missing(data_choice: str) -> bool:
    """Whether ``data_choice`` is the sample data and its files aren't on this
    computer yet."""
    return data_choice == DEMO_CHOICE and sample_store.sample_folder() is None


def _render_sample_download_panel(host: DeltaGenerator) -> None:
    """The sample data's download (`_render_dataset_unavailable`), in ``host``:
    the frame where the figure or the charts would stand."""
    with host:
        _render_dataset_unavailable()


def _download_sample_data(_root: str) -> None:
    """⬇ Download for the sample data, which has one folder of its own."""
    from scanpath_studio import datasets

    datasets.download_sample_data()


def _offer_sample_data() -> None:
    """Say the sample data isn't downloaded yet, for the main area's offer to
    download it (`_render_dataset_unavailable`); the demo meanwhile loads as
    two empty tables.

    Never downloads by itself: a link, a saved session or a Dataset library
    row opens it, and the page must not wait on the network to draw.
    """
    # A machine-local path, shown only where local folders are the user's own.
    root = str(sample_store.download_folder()) if local_filesystem_enabled() else None
    _note_dataset_unavailable(
        label=dataset_display_name(DEMO_CHOICE),
        reason="the sample data hasn't been downloaded yet.",
        action="Download it once; later loads read it from this computer",
        root=root,
        size_hint=f"{sample_store.ARCHIVE_SIZE / 1e6:.1f} MB",
        download=_download_sample_data,
        key_prefix="sample_data",
        offline_hint=_sample_data_offline_hint(named_above=root is not None),
    )


def _sample_data_offline_hint(*, named_above: bool) -> str:
    """How to put the sample data in place by hand when its download fails.

    The folder is the one ``named_above`` on screen, else spelled out where
    local folders are the user's own. The files may sit in it directly or in
    the one folder an unzip tool makes for the archive
    (`sample_store.sample_folder` reads either).
    """
    folder = f"the `{sample_store.ARCHIVE_TAG}` folder in the download folder"
    if named_above:
        folder = f"the `{sample_store.ARCHIVE_TAG}` folder named above"
    elif local_filesystem_enabled():
        folder = f"`{sample_store.download_folder()}`"
    return (
        f"Download {sample_store.ARCHIVE_URL} on another computer, then unzip "
        f"it into {folder}."
    )


def sample_data_download_button(host: DeltaGenerator, *, key: str) -> None:
    """⬇ Download now for the sample data, under a control that offers the
    demo while another dataset is open (Compare's scanpath B and the ones
    after it). The main area's download (`_download_now`): its rerun finds
    the demo ready, with the open dataset and the control's choice kept."""
    clicked = host.button(
        "⬇ Download now",
        key=f"{key}_download",
        help="Download the sample data "
        f"({sample_store.ARCHIVE_SIZE / 1e6:.1f} MB) once; later loads read it "
        "from this computer.",
    )
    slot = host.empty()
    if clicked:
        host.error(
            _download_now(
                partial(
                    _download_with_card,
                    slot,
                    _download_sample_data,
                    "",
                    label=dataset_display_name(DEMO_CHOICE),
                    key=key,
                ),
                offline=_sample_data_offline_hint(named_above=False),
            )
        )


def _schema_key(schema: dict[str, Any] | None) -> tuple[Any, ...] | None:
    """Hashable, stable representation of a column-mapping schema dict.

    Values may be strings, ``None``, or a list of column names (composite trial
    id). Used as part of the normalization cache key so an override that changes
    the mapping (without changing the raw frame) correctly busts the cache.
    """
    if schema is None:
        return None
    return tuple(
        (k, tuple(v) if isinstance(v, list) else v) for k, v in sorted(schema.items())
    )


#: How the last normalized pair's stimulus-level Words table attached to its
#: readings (a ``data.StimulusJoin``, or ``None``), written by `_normalize_pair`
#: for the add-dataset wizard. Scratch state, not wire format.
STIMULUS_JOIN_KEY = "_stimulus_join"

#: The columns the last `_normalize_pair` changed the values of
#: (``data.Rewrite``s), for the add-dataset wizard's Word ID warnings. Scratch
#: state, cleared with the map each load.
HARMONIZE_REWRITES_KEY = "_harmonize_rewrites"


#: One table of a (words, fixations) pair: its frame, its mapping (``None``
#: for a table the source lacks) and the columns it keeps.
_PairTable = tuple[pd.DataFrame, dict[str, Any] | None, set[Any] | None]


def _pair_sources(words: _PairTable, fixations: _PairTable) -> SourceTables:
    """A (words, fixations) pair as the tables `source_tables.convert` reads;
    a ``None`` schema leaves its table out."""
    return SourceTables(
        {
            kind: SourceTable(frame, None if keep is None else frozenset(keep))
            for kind, (frame, schema, keep) in (
                (TableKind.WORDS, words),
                (TableKind.FIXATIONS, fixations),
            )
            if schema is not None
        }
    )


def _convert_pair_logged(sources: SourceTables, schemas: Schemas) -> NormalizedPair:
    """`source_tables.convert_pair`, timed in the log. Logged because a cache
    *miss* is exactly what a "why was that slow?" question is about, and a hit
    is silent — the line only appears when the work actually ran."""
    rows = {table: len(frame) for table, frame in sources.frames().items()}
    with timed(
        "normalize + harmonize (cache miss)",
        word_rows=rows.get("words", 0),
        fixation_rows=rows.get("fixations", 0),
    ):
        return convert_pair(sources, schemas)


#: The `frame_cache` slot `convert_tables` keeps the raw gaze converted in.
RAW_GAZE_SLOT = "normalized_raw_gaze"


def convert_tables(sources: SourceTables, schemas: Schemas) -> Converted:
    """A dataset's tables converted to its frames (`source_tables.convert`),
    cached, with the bookkeeping the views and the add-dataset wizard read.

    Cached through ``frame_cache`` on a cheap key — the tables'
    fingerprints, the mappings and the kept columns
    (`SourceTables.cache_key`) — so a trial change, which re-runs the script
    over byte-identical tables, skips re-normalizing the whole corpus, while
    changing the kept columns correctly busts it. The raw gaze is cached apart
    from the (words, fixations) pair, so a change to one never converts the
    other again. Deliberately **not**
    ``@st.cache_data``: that would hand out a deep copy on every hit, ~0.69 s
    and ~0.7 GB of churn per rerun at OneStop scale for frames the app never
    writes to (audited by tests/test_frame_immutability.py), and keeping both
    caches would hold the corpus twice. `frame_cache` keeps one and returns the
    object itself, which is why `clear_computation_cache` clears it too.

    Records the composite Trial ID's parts (when it is built from several
    columns) so the trial picker and chips can show the joined id part by part.
    """
    st.session_state["_composite_trial_columns"] = (
        composite_trial_parts(schemas) or None
    )
    rows = {table: len(frame) for table, frame in sources.frames().items()}
    # The spinner says how much data is being normalized, because on a real
    # corpus this is a ~20 s wait and "Normalizing data…" gives no sense of
    # whether that is expected. It sits *outside* the cache: a spinner's exit
    # is a yield point, and inside `build` an abandoned run would raise there
    # and throw the finished normalization away. `st.spinner` shows only after
    # 0.5 s, so a cache hit still never flashes it, and `loading.spinner` stays
    # silent under the dataset card, which lists normalization as a step.
    with loading.spinner(
        f"Mapping {rows.get('words', 0):,} word rows and "
        f"{rows.get('fixations', 0):,} fixations…"
    ):
        pair = frame_cache(
            "normalized_pair",
            sources.cache_key(schemas, (TableKind.WORDS, TableKind.FIXATIONS)),
            lambda: _convert_pair_logged(sources, schemas),
            # The dataset before this one stays normalized, so
            # switching back to it is instant.
            keep=2,
        )
        # Without a mapped Raw gaze table there is nothing to convert, and
        # its slot keeps the last dataset's that had one.
        raw_gaze = (
            frame_cache(
                RAW_GAZE_SLOT,
                sources.cache_key(schemas, (TableKind.RAW_GAZE,)),
                lambda: convert_raw_gaze(sources, schemas),
            )
            if TableKind.RAW_GAZE in sources.tables and schemas.get(TableKind.RAW_GAZE)
            else None
        )
    # Which key a stimulus-level Words table joined through, for the
    # add-dataset wizard to say — written on a cache hit too, so it always
    # describes these tables.
    st.session_state[STIMULUS_JOIN_KEY] = pair.join
    st.session_state[HARMONIZE_REWRITES_KEY] = pair.rewrites
    return converted(pair, raw_gaze)


def _normalize_pair(
    words_df: pd.DataFrame,
    word_schema: dict[str, Any] | None,
    fixations_df: pd.DataFrame,
    fix_schema: dict[str, Any] | None,
    keep_words: set[Any] | None = None,
    keep_fix: set[Any] | None = None,
) -> Converted:
    """Normalize a *validated* (words, fixations) pair to canonical columns and
    run the cross-frame fixups (``harmonize_frames``): `convert_tables` for a
    source with no raw gaze. A ``None`` schema means that table is absent
    (single-report dataset) → a canonical empty frame, with no names."""
    return convert_tables(
        _pair_sources(
            (words_df, word_schema, keep_words), (fixations_df, fix_schema, keep_fix)
        ),
        {"words": word_schema, "fixations": fix_schema},
    )


def _reset_active_mapping() -> None:
    """Clear the stashed column mapping at the start of each data load, so a new
    source doesn't inherit the previous one's mapping in the Data Inspection tab."""
    st.session_state["_active_column_mapping"] = {}
    st.session_state[ACTIVE_COLUMN_NAMES_KEY] = {}
    st.session_state.pop(HARMONIZE_REWRITES_KEY, None)


def _stash_active_mapping(
    table: str, schema: dict[str, Any] | None, names: ColumnNames | None = None
) -> None:
    """Record the schema (field → source column) actually used for ``table``, for
    the Data page's mapping grid (``tabs._render_column_mapping_section``) and the
    Share → Code replay. ``table`` is one of ``"words" / "fixations" / "raw_gaze"``.

    Also records the table's column-name map: ``names``, what normalization
    read each column from (or what a stored dataset holds). ``None``: the
    table's map is dropped, never left stale."""
    mapping = st.session_state.setdefault("_active_column_mapping", {})
    mapping[table] = dict(schema) if schema else None
    stash = st.session_state.setdefault(ACTIVE_COLUMN_NAMES_KEY, {})
    if names is None:
        stash.pop(table, None)
    else:
        stash[table] = names.to_payload()


def active_column_names(table: str) -> ColumnNames:
    """The open dataset's column-name map for ``table``."""
    return active_names(st.session_state, table)


#: Lead of the ``problems`` entry a **rejected** mapping produces, as opposed to
#: an **incomplete** one. ``_render_unmapped_view`` branches on it to say the
#: right thing, so keep the two in step.
MAPPING_FAILURE_LEAD = "This column mapping doesn't work with this data"


def mapping_failure_problem(exc: Exception) -> str:
    """Turn a normalization failure into one more recovery ``problems`` entry.

    Everything the normalize → harmonize pipeline raises is a statement about
    the column mapping in force — a ``multipart`` identity rule (screen id in
    only one report, orphan screens, a conflicting canvas), a non-numeric
    coordinate column, a duplicated trial key. None of them is a reason to stop
    rendering, and letting one propagate is actively a trap: the panels that
    would fix the mapping are written *during* the run that dies, and the Data
    page they live on is hidden while another view is active — so the user
    would be left with a traceback and nothing to click, even on a mapping the
    app auto-detected itself.

    The exception is logged with its traceback (🐛 Debug panel + terminal) and
    handed back as a string, so the existing incomplete-mapping recovery path —
    raw tables, still-editable mapping panels, off-page signpost — carries it.
    """
    logging.getLogger("scanpath_studio").exception(
        "Normalizing with the current column mapping failed."
    )
    if not isinstance(exc, ValueError):
        # A KeyError or pandas TypeError reads as a bare repr (``'x'``); the
        # traceback is in the log above.
        return (
            f"{MAPPING_FAILURE_LEAD}: a mapped column holds values the app "
            "can't read (details in Help → About & citation → App details → Debug)"
        )
    return f"{MAPPING_FAILURE_LEAD}: {exc}"


def reset_column_mapping() -> None:
    """Drop every ``col_map_*`` key, so the mapping falls back to auto-detection.

    Used both when the monitor-defining source changes (a mapping is keyed to
    the columns it was made for) and as the escape hatch under a rejected
    mapping. Safe from an ``on_click`` callback: it runs before the script that
    re-creates the widgets.
    """
    for key in [
        k
        for k in list(st.session_state)
        if isinstance(k, str) and k.startswith(COLUMN_MAPPING_PREFIX)
    ]:
        del st.session_state[key]


#: A built-in source (the demo, a public corpus) maps its columns with the
#: `col_map_*` panels themselves, which apply as they change. While ✏️ Edit
#: dataset is open they are a draft instead, like an upload's editor: the
#: dataset keeps the mapping it had when the editor opened (held here, with the
#: `col_map_*` keys that produced it) until ✅ Save changes adopts the draft, and
#: ✕ Cancel puts the keys back.
BUILTIN_MAPPING_HELD_KEY = "_builtin_mapping_held"
#: The panels' current picks, ``{"words": schema, "fixations": schema}``,
#: written by `prepare_data` on every run of a source that has them, drawn or
#: read from their keys.
BUILTIN_MAPPING_PENDING_KEY = "_builtin_mapping_pending"
#: Set by ✅ Save changes for the success line on the screen it returns to.
BUILTIN_MAPPING_SAVED_KEY = "_builtin_mapping_saved"
#: ✕ Cancel's restore, parked for the next run to apply before the panels draw:
#: the Leave confirmation is a dialog, whose click runs inside the dialog's own
#: rerun rather than ahead of the page's widgets.
BUILTIN_MAPPING_RESTORE_KEY = "_builtin_mapping_restore"
#: The panels a built-in source draws (`prepare_data`). Only their field
#: values are held: not the per-cell confirm buttons (`*_cell_confirm`, whose
#: value Streamlit refuses to have set), the add wizard's `*_upload` files or
#: its stashed `*_header` — the scaffolding `tabs._EDITOR_KEY_NOISE` names.
_BUILTIN_PANEL_PREFIXES = ("col_map_words_", "col_map_fix_")


def _is_builtin_panel_key(key) -> bool:
    return (
        isinstance(key, str)
        and key.startswith(_BUILTIN_PANEL_PREFIXES)
        and not any(noise in key for noise in _EDITOR_KEY_NOISE)
    )


def _mapping_signature(schemas: dict[str, Any] | None) -> str:
    """A comparable rendering of a ``{"words", "fixations"}`` mapping — lists
    (a composite Trial ID) come back from the widgets as new objects."""
    return json.dumps(schemas or {}, sort_keys=True, default=str)


def held_builtin_mapping(source_key) -> dict[str, Any] | None:
    """The mapping a built-in source keeps while its editor is open, or None."""
    held = st.session_state.get(BUILTIN_MAPPING_HELD_KEY)
    if not held or held.get("source") != source_key:
        return None
    return held.get("schemas")


def hold_builtin_mapping(source_key) -> None:
    """Record the mapping this run applied, and the keys behind it, as what an
    editor opened on the next run starts from and what its ✕ Cancel restores."""
    st.session_state[BUILTIN_MAPPING_HELD_KEY] = {
        "source": source_key,
        "schemas": copy.deepcopy(st.session_state.get(BUILTIN_MAPPING_PENDING_KEY)),
        "keys": {
            key: copy.deepcopy(value)
            for key, value in st.session_state.items()
            if _is_builtin_panel_key(key)
        },
    }


def builtin_mapping_is_dirty(source_key) -> bool:
    """Whether the open editor's mapping panels differ from the held mapping."""
    held = held_builtin_mapping(source_key)
    if held is None:
        return False
    return _mapping_signature(
        st.session_state.get(BUILTIN_MAPPING_PENDING_KEY)
    ) != _mapping_signature(held)


def _discard_builtin_mapping_edit() -> None:
    """Ask the next run to put the panels back as they were when the editor
    opened (`restore_builtin_mapping`)."""
    held = st.session_state.pop(BUILTIN_MAPPING_HELD_KEY, None)
    if held:
        st.session_state[BUILTIN_MAPPING_RESTORE_KEY] = held


def restore_builtin_mapping(source_key) -> None:
    """Apply a parked ✕ Cancel to ``source_key``'s panels, before they draw.

    A restore parked for another source is dropped: its keys describe columns
    this source does not have."""
    held = st.session_state.pop(BUILTIN_MAPPING_RESTORE_KEY, None)
    if not held or held.get("source") != source_key:
        return
    saved = held.get("keys") or {}
    for key in [k for k in list(st.session_state) if _is_builtin_panel_key(k)]:
        if key not in saved:
            del st.session_state[key]
    for key, value in saved.items():
        st.session_state[key] = value


def _save_builtin_mapping(mapping: bool = True) -> None:
    """✅ Save changes for a built-in source: adopt the draft mapping, name,
    description and metadata tables. Run from `_render_builtin_editor_footer`.

    A draft that leaves a required field empty is refused here, with the
    reasons shown above the button, rather than applied and then failing.
    ``mapping=False`` is a source with no mapping panels to adopt."""
    pending = (
        (st.session_state.get(BUILTIN_MAPPING_PENDING_KEY) or {}) if mapping else {}
    )
    problems: dict[str, Any] = {}
    for table_key, validate in (
        ("words", validate_word_schema),
        ("fixations", validate_fix_schema),
    ):
        schema = pending.get(table_key)
        if schema is not None and (found := validate(schema)):
            problems[table_key] = found
    if problems:
        st.session_state["_remap_problems"] = problems
        return
    # Dropped first, so closing the editor does not restore the held keys.
    st.session_state.pop(BUILTIN_MAPPING_HELD_KEY, None)
    # …and the Recording setup, before closing sweeps the form's state away.
    commit_builtin_setup()
    saved = str(st.session_state.get("data_source_choice") or "")
    commit_editor_staging(saved)
    _close_dataset_editor()
    st.session_state[BUILTIN_MAPPING_SAVED_KEY] = saved


def _render_builtin_editor_footer(host, *, mapping: bool = True) -> None:
    """✅ Save changes at the foot of a built-in source's ✏️ Edit dataset screen,
    and the save itself once the button has asked for it (`request_remap_save`),
    after every field above has been read in this run.

    `tabs.render_dataset_editor_footer`'s row, for a dataset with no stored
    entry: the same divider, the same blockers, the button in the same column.
    There is no ⬇️ Download setup file beside it — the corpus' own loader is the setup.
    ``mapping=False``: a source with no mapping panels, whose Save holds the
    name, description and metadata tables.
    """
    from scanpath_studio.wizard import _FOOTER_ROW_W

    source = str(st.session_state.get("data_source_choice") or "")
    if st.session_state.pop(REMAP_SAVE_KEY, None) == source:
        _save_builtin_mapping(mapping)
        st.rerun()
    box = host.container()
    box.divider(gap=WIZARD_FOOTER_DIVIDER_GAP)
    for table_key, messages in (st.session_state.get("_remap_problems") or {}).items():
        label = _TABLE_LABELS.get(table_key, table_key)
        for message in messages:
            box.error(f"**{label}**: {message}", icon=ICONS["error"])
    row = box.container(key="wizard_footer_row_edit")
    _setup_col, apply_col, _rest = row.columns(
        _FOOTER_ROW_W, gap="small", vertical_alignment="center"
    )
    apply_col.button(
        f"{ICONS['confirm']} Save changes",
        type="primary",
        key="builtin_mapping_save",
        on_click=request_remap_save,
        args=(source,),
        width="stretch",
        help="Save the name, description, column mapping, recording setup and "
        "metadata tables above."
        if mapping
        else "Save the name, description and metadata tables above.",
    )


#: Label + tooltip of the off-page signpost's "known-good state" button.
DEMO_RESET_LABEL = f"{ICONS['demo']} Load the sample data"
DEMO_RESET_HELP = (
    "Switches to the sample data and re-detects its column mapping. Your "
    "uploaded datasets stay in the list."
)


def load_bundled_demo() -> None:
    """``on_click``: return to the bundled demo with a freshly detected mapping.

    The one button that reaches a known-good state from anywhere, for a session
    wedged on a dataset it cannot normalize. Three things together, because any
    two of them leave a way to stay stuck: the source switch (through the
    pre-widget ``_pending_source_choice`` seam — assigning the picker's value
    inline is reconciled away by the browser), leaving the wizard the way its
    own ✕ Cancel does, and dropping the column mapping — which a source *change*
    already does, but the wedged source is often the demo itself, and then
    nothing would change without this.
    """
    st.session_state["_pending_source_choice"] = DEMO_CHOICE
    st.session_state["_show_upload_wizard"] = False
    st.session_state["setup_complete"] = True
    dialogs.close(dialogs.LeaveSetup)
    st.session_state.pop(WIZARD_STAY_KEY, None)
    restore_setup_before_wizard()
    reset_column_mapping()


def clear_computation_cache() -> None:
    """``on_click``: drop every ``@st.cache_data`` entry for this process.

    Used after deleting a dataset so derived values cannot retain its frames.
    It does not touch the recovery cache or live session state, except for
    the remembered dataset counts, which are derived too.
    """
    st.cache_data.clear()
    # The normalized frames live in `frame_cache`, not `st.cache_data`,
    # so clearing only the latter would leave the deleted dataset's frames
    # behind — which is exactly what this function exists to prevent.
    clear_frame_cache()
    forget_dataset_counts()


def _apply_declared_schema(
    proposed: dict[str, Any], declared: dict[str, Any] | None
) -> dict[str, Any]:
    """Auto-detection, overridden by whatever the source *declares* it knows.

    Auto-detection guesses a mapping from column names, which is right for an
    upload and wrong for a corpus whose schema is a published contract. The
    declared mapping wins for every field it names — including a field it names
    as ``None``, which is a positive statement that the source has no such
    column and is what clears a leftover the detector would otherwise seize on.
    Fields the source says nothing about keep their detected value, so optional
    passthroughs (linguistic features, EyeLink measures) still arrive.
    """
    if not declared:
        return proposed
    return {**proposed, **declared}


def declared_schemas_for(
    data_choice: str,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """The ``(word, fix)`` schemas the selected source publishes, or ``(None, None)``.

    A corpus whose identity is a published contract declares its schema on its
    registry entry (``declared_schemas``): PoTeC's Trial ID is the reader *and*
    the text, which no column name says and detection would guess as the text
    alone.
    """
    if data_choice != PUBLIC_DATASETS_CHOICE:
        return None, None
    # The corpus isn't here and the demo stands in for it: its frames are the
    # demo's, which the corpus' schema does not describe.
    if st.session_state.get(_PLACEHOLDER_SHOWN_KEY):
        return None, None
    spec = public_dataset_registry().get(
        st.session_state.get("public_dataset_choice", "")
    )
    if spec and spec.get("declared_schemas"):
        word_schema, fix_schema = spec["declared_schemas"]
        return dict(word_schema), dict(fix_schema)
    return None, None


def _proposed_schema(kind: TableName, frame: pd.DataFrame) -> dict[str, Any]:
    """The auto-detected mapping for one raw table, worked out once per table.

    Detection reads values, not only names — a box column is ruled out when no
    cell parses as a number — so on a corpus-sized table it costs ~1.4 s
    (OneStop's IA report). The answer depends on nothing but the table, and
    `prepare_data` asks again on every rerun, so it is kept per table under the
    table's fingerprint. A copy is handed out: callers layer their own fields on.
    """
    propose = propose_word_schema if kind == "words" else propose_fix_schema
    return dict(
        frame_cache(
            f"proposed_{kind}_schema",
            frame_fingerprint(frame),
            lambda: propose(frame),
            # As the normalized pair keeps two, so going back to the
            # previous dataset doesn't detect its columns again.
            keep=2,
        )
    )


def prepare_data(
    words_df: pd.DataFrame,
    fixations_df: pd.DataFrame,
    allow_override: bool,
    mapping_host=None,
    declared_word_schema: dict[str, Any] | None = None,
    declared_fix_schema: dict[str, Any] | None = None,
    mapping_dataset: object = None,
    held_schemas: dict[str, Any] | None = None,
    render_mapping: bool = True,
) -> tuple[pd.DataFrame, pd.DataFrame, list[Any]]:
    """Infer schemas and normalize incoming dataframes to canonical column names.

    When ``allow_override`` is True, the user's picks in the mapping panels
    (pre-filled with auto-detection) decide each field. Otherwise just
    auto-detect.

    ``render_mapping`` says whether those panels are drawn this run. They are
    only on screen while ✏️ Edit dataset is open, so every other run reads the
    same picks from session state (`controls.column_mapping_from_state`)
    instead of building sixty-odd hidden selectboxes.

    Returns ``(words_norm, fixations_norm, problems)``. ``problems`` is a list
    of human-readable strings; when it's non-empty the column mapping isn't
    usable yet (a required field is unmapped) — the normalized frames come back
    empty and the caller shows the raw uploaded data so the user can pick the
    right columns, rather than the whole app halting and hiding the very data
    needed to decide the mapping.

    Either frame may arrive empty (single-report datasets: only an IA report,
    or only a fixation report) — the missing side becomes a canonical empty
    frame and its mapping UI is skipped. Cross-frame fixups (stimulus-level
    words broadcast across participants, AOI-only fixations placed at word-box
    centers) run at the end via ``harmonize_frames``.

    ``mapping_dataset`` identifies the source these tables came from, so a
    column pick made for another dataset — the add-dataset wizard shares these
    ``col_map_*`` keys — is dropped rather than inherited because the headers
    happen to match (``controls.forget_mapping_for_other_table``).

    ``held_schemas`` (``{"words": …, "fixations": …}``) is the mapping the
    dataset keeps while ✏️ Edit dataset is open: the panels' picks (drawn, or
    read from their keys on another view) are published as the draft
    (``BUILTIN_MAPPING_PENDING_KEY``),
    but the frames are normalized under the held mapping until ✅ Save changes.
    """
    has_words = not words_df.empty
    has_fixations = not fixations_df.empty
    word_schema = None
    fix_schema = None
    problems: list[Any] = []
    pending: dict[str, Any] = {}

    if has_words:
        word_proposed = _apply_declared_schema(
            _proposed_schema("words", words_df), declared_word_schema
        )
        if allow_override and not render_mapping:
            word_schema = column_mapping_from_state(
                words_df,
                "col_map_words",
                WORD_FIELD_SPECS,
                word_proposed,
                dataset=mapping_dataset,
            )
        elif allow_override:
            word_schema = column_mapping_ui(
                words_df,
                table_label="Words (interest areas)",
                state_key_prefix="col_map_words",
                field_specs=WORD_FIELD_SPECS,
                proposed=word_proposed,
                problems=validate_word_schema(word_proposed),
                container=mapping_host,
                # The host is a section of the ✏️ Edit dataset screen — render
                # the panel inline with its own bold header, not in an expander.
                use_expander=False,
                # Match the add-dataset screen's compact field grid instead of
                # stretching every mapping across a full row.
                columns_per_row=4,
                stack_labels=True,
                dataset=mapping_dataset,
            )
        if allow_override:
            pending["words"] = word_schema
            if held_schemas and held_schemas.get("words") is not None:
                word_schema = held_schemas["words"]
        else:
            word_schema = word_proposed
        word_problems = validate_word_schema(word_schema)
        if word_problems:
            problems.append("Words table: " + "; ".join(word_problems))

    if has_fixations:
        fix_proposed = _apply_declared_schema(
            _proposed_schema("fixations", fixations_df), declared_fix_schema
        )
        if allow_override and not render_mapping:
            fix_schema = column_mapping_from_state(
                fixations_df,
                "col_map_fix",
                FIX_FIELD_SPECS,
                fix_proposed,
                dataset=mapping_dataset,
            )
        elif allow_override:
            fix_schema = column_mapping_ui(
                fixations_df,
                table_label="Fixations",
                state_key_prefix="col_map_fix",
                field_specs=FIX_FIELD_SPECS,
                proposed=fix_proposed,
                problems=validate_fix_schema(fix_proposed),
                container=mapping_host,
                use_expander=False,
                columns_per_row=4,
                stack_labels=True,
                dataset=mapping_dataset,
            )
        if allow_override:
            pending["fixations"] = fix_schema
            if held_schemas and held_schemas.get("fixations") is not None:
                fix_schema = held_schemas["fixations"]
        else:
            fix_schema = fix_proposed
        fix_problems = validate_fix_schema(fix_schema)
        if fix_problems:
            problems.append("Fixations: " + "; ".join(fix_problems))

    if allow_override:
        st.session_state[BUILTIN_MAPPING_PENDING_KEY] = pending

    if problems:
        # Mapping not ready — let the caller surface the raw data instead of
        # plotting. Clear any stale composite-trial state so the picker doesn't
        # reference columns from a previous, valid dataset.
        st.session_state["_composite_trial_columns"] = None
        return empty_words_frame(), empty_fixations_frame(), problems

    # Record the mapping actually used so the Data Inspection tab can show it.
    schemas = {
        "words": word_schema if has_words else None,
        "fixations": fix_schema if has_fixations else None,
    }
    for table, schema in schemas.items():
        _stash_active_mapping(table, schema)

    try:
        pair = _normalize_pair(words_df, word_schema, fixations_df, fix_schema)
    except Exception as exc:
        # A mapping the pipeline *rejects* recovers the same way as one that is
        # merely incomplete. See `mapping_failure_problem`.
        st.session_state["_composite_trial_columns"] = None
        return (
            empty_words_frame(),
            empty_fixations_frame(),
            [mapping_failure_problem(exc)],
        )
    # And what each column was read from, which normalization has now said.
    for table, schema in schemas.items():
        _stash_active_mapping(table, schema, pair.names.get(table))
    return pair.words, pair.fixations, problems


def _render_raw_preview(label: str, df: pd.DataFrame) -> None:
    """Show one uploaded table's columns + a sample so the user can map it."""
    if df is None or df.empty:
        return
    st.markdown(
        f"#### {label} — {plural(len(df), 'row')} × {plural(df.shape[1], 'column')}"
    )
    st.caption("Columns: " + ", ".join(str(c) for c in df.columns))
    st.dataframe(df.head(200), width="stretch", height=320)


def _render_unmapped_view(
    raw_words_df: pd.DataFrame,
    raw_fixations_df: pd.DataFrame,
    problems: list[Any],
) -> None:
    """Show the raw uploaded data while the column mapping isn't usable.

    Two different failures land here, and they need different words. A mapping
    that is **incomplete** asks the user to fill a field in; one the pipeline
    **rejected** (``MAPPING_FAILURE_LEAD``) already names what is wrong with the
    combination they have — so it gets the error, the reason, and a one-click
    way back to the auto-detected mapping, for when the offending pick came from
    a restored session and editing the panel field by field is a scavenger hunt.

    Either way the uploaded tables (unmodified) are shown below, so the user can
    inspect column names and values while choosing.
    """
    rejected = [p for p in problems if p.startswith(MAPPING_FAILURE_LEAD)]
    if rejected:
        for problem in rejected:
            st.error(problem, icon=ICONS["error"])
        st.caption(
            "Change that field in **2 · Data tables & column mapping** above, "
            "or reset to the auto-detected mapping."
        )
        st.button(
            f"{ICONS['undo']} Reset to the auto-detected mapping",
            key="reset_column_mapping",
            on_click=reset_column_mapping,
        )
    else:
        st.warning(
            "**Finish the column mapping to draw scanpaths.** Map the missing "
            "fields in **2 · Data tables & column mapping** above. The raw data "
            "below can help you choose. "
            "Still needed:\n\n" + "\n".join(f"- {p}" for p in problems)
        )
    if (raw_words_df is None or raw_words_df.empty) and (
        raw_fixations_df is None or raw_fixations_df.empty
    ):
        st.info("No data loaded yet.")
    _render_raw_preview("Words (interest areas)", raw_words_df)
    _render_raw_preview("Fixations", raw_fixations_df)


def _render_dataset_load_failure(name: str, problems: list[Any]) -> None:
    """Say on the Data overview that the dataset didn't load, and why.

    :func:`_render_unmapped_view` draws into the ✏️ Edit dataset screen, which
    is hidden until it is opened — so a corpus the pipeline rejected would
    leave the overview with a "Not loaded" row and no other trace. This is the
    overview's half: the
    dataset's name, the reason, and the two ways on — the editor that can fix
    the mapping, or back to the demo.
    """
    rejected = [p for p in problems if p.startswith(MAPPING_FAILURE_LEAD)]
    name = md_literal(name)
    with st.container(border=True, key="dataset_load_failure_panel"):
        if rejected:
            for problem in rejected:
                reason = problem.removeprefix(MAPPING_FAILURE_LEAD).lstrip(": ")
                st.error(
                    f"**{name} didn't load.** Its column mapping doesn't fit: {reason}",
                    icon=ICONS["error"],
                )
        else:
            st.warning(
                f"**{name} isn't loaded yet.** Its column mapping is "
                "incomplete:\n\n" + "\n".join(f"- {p}" for p in problems)
            )
        edit, demo = st.columns(2)
        edit.button(
            f"{ICONS['edit']} Edit dataset",
            key="dataset_load_failure_edit",
            on_click=_open_mapping_editor,
            type="primary",
            width="stretch",
        )
        demo.button(
            DEMO_RESET_LABEL,
            key="dataset_load_failure_demo",
            on_click=load_bundled_demo,
            width="stretch",
            help=DEMO_RESET_HELP,
        )


def _refresh_participant_metadata(participants) -> None:
    """Re-report an attached participant table against the loaded readers.

    The table outlives a data-source switch (it is session state, like the
    annotations), so the join it was validated against can go stale the moment
    a different corpus loads. Recomputing the report — not the fields — keeps
    "no row for these readers" honest without asking the user to re-upload.
    """
    from scanpath_studio import metadata as md

    attached = st.session_state.get(md.SESSION_KEY)
    if attached is None:
        return
    st.session_state[md.SESSION_KEY] = md.rejoin(attached, participants)


def _render_offpage_setup_notice(data_view: bool) -> None:
    """Point at the **Data** page when setup is unfinished and we're elsewhere.

    An unfinished dataset (a wizard mid-flight, or a required column still
    unmapped) leaves the analysis views with nothing to draw — `main` returns
    before them. The setup UI lives on a page that is rendered but hidden, so
    rather than leave a blank screen, say where it is and offer one click to
    get there.

    Deliberately *not* a forced `switch_to_view`: bouncing the user back every
    run would make the other two views unreachable until the mapping is fixed,
    and that is a worse trap than an empty page with a signpost.

    The second button is the way out that does **not** go through the page:
    finishing the setup is the right answer when the dataset is nearly there,
    but a dataset the pipeline rejects can leave the user with nothing to plot
    and no appetite for the mapping — and the source picker itself lives on the
    page they'd rather not visit. See :func:`load_bundled_demo`.
    """
    if data_view:
        return
    st.info(
        "**This dataset isn't set up yet**, so there's nothing to plot. "
        f"Finish it on the {ICONS['view_data']} **Data Management** page, or start over from the sample data.",
        icon=ICONS["view_data"],
    )
    finish, demo = st.columns(2)
    finish.button(
        f"{ICONS['view_data']} Go to Data Management",
        on_click=_go_data,
        type="primary",
        width="stretch",
        key="offpage_go_to_setup",
    )
    demo.button(
        DEMO_RESET_LABEL,
        on_click=load_bundled_demo,
        width="stretch",
        key="offpage_load_demo",
        help=DEMO_RESET_HELP,
    )


# File types accepted by every upload box. ``zip`` covers single-member
# archives wrapping any of the others (e.g. ``data.csv.zip``). ``txt`` is the
# tab-separated report many exporters write; a text file's delimiter
# is read off its header line, and an ``.xls`` that is really text (EyeLink
# Data Viewer's "Excel" export) is read as text.
_UPLOAD_TYPES = list(UPLOAD_FILE_TYPES)


def _uploaded_file_key(uploaded) -> tuple[Any, ...]:
    """Stable cache key for an uploaded file across reruns.

    ``st.file_uploader`` keeps the same ``UploadedFile`` (and ``file_id``) for a
    given upload until it's replaced, so keying on it lets us parse the file
    *once* instead of on every rerun."""
    return (
        getattr(uploaded, "file_id", None),
        getattr(uploaded, "name", None),
        getattr(uploaded, "size", None),
    )


#: The reads the upload caches keep. They are shared by every session of the
#: app: enough for each upload box's current read and the one before a pick
#: that widened it, in several sessions at once, without keeping every read a
#: long-running app ever made.
_UPLOAD_READS = 16


@st.cache_data(
    show_spinner="Reading uploaded data…", show_time=True, max_entries=_UPLOAD_READS
)
def _read_uploaded_table_cached(
    _uploaded, file_key, kind=None, chosen=(), text_column=None, identity=()
) -> pd.DataFrame:
    try:
        _uploaded.seek(0)
    except Exception:
        pass
    if kind is None:
        return stamp_source(read_table(_uploaded))
    if kind == "raw_gaze":
        # Every column, ``identity`` as text (`_upload_read`).
        return stamp_source(read_table(_uploaded, plan=ReadPlan(identity=identity)))
    # Parse only the columns the mapping, the registry and the user's
    # own picks need. `kind` and `chosen` are part of the cache key, so naming
    # a new column simply re-reads the file under the new plan. `kind` also
    # picks a mixed zip's members.
    header = read_table_columns(_uploaded, kind=kind)
    plan = upload_read_plan(
        header, kind, chosen=chosen, text_column=text_column, identity=identity
    )
    return stamp_source(read_table(_uploaded, plan=plan, kind=kind))


@st.cache_data(
    show_spinner="Reading uploaded data…", show_time=True, max_entries=_UPLOAD_READS
)
def _read_uploaded_tables_cached(
    _uploaded_list, file_keys, kind=None, chosen=(), text_column=None, identity=()
) -> pd.DataFrame:
    for f in _uploaded_list:
        try:
            f.seek(0)
        except Exception:
            pass
    plan_for = None
    if kind is not None:

        def plan_for(header):
            return upload_read_plan(
                header, kind, chosen=chosen, text_column=text_column, identity=identity
            )

    return stamp_source(read_tables(list(_uploaded_list), plan_for=plan_for, kind=kind))


#: Session keys naming a source column the user has picked: every mapping
#: dropdown (``col_map_<table>_<field>``) and the wizard's per-table
#: extra-keeps pickers (``wizard_keep_<prefix>``). A composite trial id stores
#: a *list*, so both shapes are read.
_CHOSEN_COLUMN_KEYS = ("col_map_", "wizard_keep_")


def _columns_chosen_in_state(state, header) -> set[Any]:
    """Source columns of ``header`` the user has already named.

    Swept out of session state rather than read field by field: the mapping
    keys are per-table *and* per-field, and a composite trial id stores a list,
    so matching names against the header is both simpler and robust to a key
    this function has never heard of. Names belonging to the *other* upload box
    — or left over from a previous dataset — aren't columns of this table, so
    the header filter drops them.
    """
    columns = set(header)
    chosen: set[Any] = set()
    for key, value in state.items():
        if not str(key).startswith(_CHOSEN_COLUMN_KEYS):
            continue
        values = value if isinstance(value, (list, tuple, set)) else [value]
        chosen.update(v for v in values if isinstance(v, str) and v in columns)
    return chosen


def upload_read_plan(
    header, kind: TableName, *, chosen=(), text_column: str | None = None, identity=()
) -> ReadPlan:
    """Plan an uploaded table's read from its header.

    The mapping is auto-proposed from the column names, so the plan exists
    before the user has touched anything; ``chosen`` folds back in the columns
    they *have* named, which is what keeps a hand-picked mapping or a kept extra
    from being dropped. A column named later simply changes the plan, and the
    read runs again against the new one. ``text_column`` is the user's own
    word-text pick, read verbatim in place of the proposed one, and
    ``identity`` their own id-column picks, read as text.
    """
    propose = propose_word_schema if kind == "words" else propose_fix_schema
    registry = WORD_OPTIONAL_FIELDS if kind == "words" else FIX_OPTIONAL_FIELDS
    names = list(header)
    return plan_table_read(
        names,
        propose(pd.DataFrame(columns=names)),
        registry,
        keep_columns=set(chosen),
        text_column=text_column,
        identity_columns=identity,
    )


def _upload_header(
    uploaded, *, multi: bool, kind: TableName | None = None
) -> list[str]:
    """Every column name across an upload, in first-seen order.

    The *union*, not the first file's: one upload is commonly one file per
    participant, and an export can gain or lose a column between them
    (``read_tables``: "fields absent from a file become NaN"). Resolving the
    user's chosen columns against only the first header would silently drop a
    column that lives in a later file, and the mapping dropdowns would not
    offer it at all.
    """
    sources = list(uploaded) if multi else [uploaded]
    header: list[str] = []
    for source in sources:
        columns = _upload_columns_cached(
            source, _uploaded_file_key(source), _cache_kind(kind)
        )
        header.extend(c for c in columns if c not in header)
    return header


def _cache_kind(kind: TableName | None) -> TableName | None:
    """``kind`` as its plain name: Streamlit hashes a `TableKind` member and
    its name to different cache keys."""
    return None if kind is None else cast("TableName", str(kind))


@st.cache_data(show_spinner=False, max_entries=64)
def _upload_columns_cached(
    _uploaded, file_key, kind: TableName | None = None
) -> list[str]:
    """One uploaded file's column names, read once per file (the header pass).

    Archives may need to decompress a member to inspect its schema. Keep that
    work, and the workbook header pass, off subsequent mapping reruns.
    """
    return read_table_columns(_uploaded, kind=kind)


@st.cache_data(show_spinner=False, max_entries=64)
def _zip_split_cached(_uploaded, file_key, kind: TableName | None) -> str:
    """The note an upload row shows when its zip mixes fixation and
    interest-area reports: which members it used, which it left out.
    Empty for anything else."""
    try:
        return zip_member_split(_uploaded, kind).message()
    except Exception:  # the read itself reports an unreadable archive
        return ""


@st.cache_data(show_spinner=False, max_entries=32)
def _upload_sample_cached(_uploaded, file_key, kind: TableName | None) -> pd.DataFrame:
    """The first rows of one upload, every column parsed."""
    return read_table_sample(_uploaded, kind=kind)


def upload_sample(state_prefix: str, kind: TableName | None) -> pd.DataFrame:
    """A sample of the first file uploaded under ``state_prefix`` — what the
    wizard judges a column the planned read left out by. Empty without one."""
    uploaded = st.session_state.get(f"{state_prefix}_upload")
    files = uploaded if isinstance(uploaded, (list, tuple)) else [uploaded]
    first = next((f for f in files if f is not None), None)
    if first is None or not hasattr(first, "read"):
        return pd.DataFrame()
    return _upload_sample_cached(first, _uploaded_file_key(first), _cache_kind(kind))


def upload_zip_notes(uploaded, kind: TableName | None) -> list[str]:
    """One note per zip in an upload that left members out for ``kind``."""
    if kind is None or not uploaded:
        return []
    files = uploaded if isinstance(uploaded, (list, tuple)) else [uploaded]
    notes = []
    for f in files:
        if str(getattr(f, "name", "")).lower().endswith(".zip"):
            note = _zip_split_cached(f, _uploaded_file_key(f), _cache_kind(kind))
            if note:
                notes.append(note)
    return notes


def _uploaded_header(state_prefix: str) -> list[Any]:
    """The full column list of the table uploaded under ``state_prefix``.

    The planned read narrows the columns an upload *parses*, never the column
    names offered: the mapping dropdowns and the wizard's extra-fields pickers
    still offer every column in the file, and naming one adds it to the plan.
    Empty when nothing is uploaded, or on a path that reads the table whole.
    """
    return list(st.session_state.get(f"{state_prefix}_header") or [])


def _read_uploaded_frame(
    *,
    uploader_label: str,
    upload_help: str,
    state_prefix: str,
    multi: bool,
    container=None,
    kind: TableName | None = None,
    raw_gaze: bool = False,
    label_visibility: str = "visible",
    messages=None,
) -> pd.DataFrame:
    """Render one upload box and return its (concatenated) frame.

    Renders into ``container`` — the setup wizard's own step, or the 🗂️ Data
    page's upload slot. Empty frame when nothing is
    uploaded. The file parse is cached on the upload's identity (see
    ``_uploaded_file_key``) so a large uploaded table is read once, not re-parsed
    on every rerun. Isolated from the mapping render so tests can inject frames
    without a real upload (AppTest can't drive ``st.file_uploader``).

    ``label_visibility="collapsed"`` lets a caller draw its own title
    above the box — e.g. via ``fields.row_label``'s dotted-underline
    hover format, matching the mapping steps' field titles — instead of
    Streamlit's own label + native (~1s) help tooltip. The widget still gets the
    real ``uploader_label``/``upload_help`` as its accessible name and help; only
    where they are drawn changes.

    ``messages`` is where a file the readers refuse, or a large-upload warning,
    is said — the add screen's wide side of the row. Drawn in the uploader's own
    narrow column, an error would push the file chip, and with it the ✕ that
    removes the file, out of sight.

    ``raw_gaze`` reads a Raw gaze table: every column, its identity columns as
    text (`_read_upload`).
    """
    host = container if container is not None else st.container()
    messages = messages if messages is not None else host
    uploaded = host.file_uploader(
        uploader_label,
        type=_UPLOAD_TYPES,
        accept_multiple_files=multi,
        key=f"{state_prefix}_upload",
        help=upload_help,
        label_visibility=label_visibility,
        max_upload_size=upload_limit_mb(),
    )
    if not uploaded:
        return pd.DataFrame()
    # A large upload parses/normalizes into several in-memory copies that can
    # OOM-kill the ~1 GB hosted demo (no traceback). Warn and require an
    # explicit opt-in before parsing — but only on the *hosted* demo. Running
    # locally there is no such ceiling, and the "Load it anyway" tick would be
    # a step between the user and their own data on their own machine. Same
    # loopback test the wizard's "run locally" tip uses.
    if upload_exceeds_limit(uploaded) and not is_loopback_url(
        str(st.context.url or "")
    ):
        mb = uploaded_files_total_bytes(uploaded) / (1024 * 1024)
        messages.warning(
            f"This upload is **{mb:.0f} MB**. The online demo may run out "
            "of memory while loading a file this large. "
            f"For large corpora, use the [desktop app]({CITATION['desktop_url']}) "
            "or `pip install scanpath-studio`, or upload a subset, such as a few "
            "participants."
        )
        if not messages.checkbox(
            "Load it anyway",
            key=f"{state_prefix}_load_large",
            help=(
                "Try loading this file. Large uploads may exceed the online demo's "
                "available memory."
            ),
        ):
            return pd.DataFrame()
    # The header pass is cheap and its answer is what both the plan and the
    # wizard's column pickers are built from, so it happens first and is
    # stashed for `_uploaded_header`. `chosen` is sorted into a tuple because it
    # rides in the cache key.
    # A file the readers refuse — an empty file, a corrupt archive or
    # workbook — is the user's to fix, so it is said in the box
    # that took it, the way the metadata uploaders do, instead of a
    # traceback over the whole page.
    try:
        pilot = (st.session_state.get("_wizard_restored_meta") or {}).get(
            "column_mapping", {}
        )
        sources = list(uploaded) if multi else [uploaded]
        if pilot and st.session_state.get("_show_upload_wizard"):
            from .study_checks import compare_file_mapping

            prefix = state_prefix + "_"
            fields = {
                "participant",
                "trial",
                "text_id",
                "screen_id",
                "word_id",
                "duration",
                "timestamp",
                "text",
                "x",
                "y",
                "width",
                "height",
                "left",
                "right",
                "top",
                "bottom",
            }
            mapping = {
                k.removeprefix(prefix): v
                for k, v in pilot.items()
                if k.startswith(prefix)
                and (
                    k.removeprefix(prefix) in fields
                    or k.removeprefix(prefix).startswith("measure_")
                )
            }
            differences = []
            for source in sources:
                header = _upload_columns_cached(
                    source, _uploaded_file_key(source), _cache_kind(kind)
                )
                differences.extend(compare_file_mapping(source.name, header, mapping))
            if differences:
                messages.warning(
                    "These files differ from the saved column mapping. Check the affected fields before combining readings."
                )
                messages.dataframe(pd.DataFrame(differences), hide_index=True)
        frame = _read_upload(
            uploaded, state_prefix, multi=multi, kind=kind, raw_gaze=raw_gaze
        )
    except Exception as exc:  # unreadable file — say so, keep the page
        logging.getLogger(__name__).warning(
            "Could not read upload %s", state_prefix, exc_info=True
        )
        st.session_state.pop(f"{state_prefix}_header", None)
        files = uploaded if multi else [uploaded]
        names = ", ".join(str(getattr(f, "name", "the file")) for f in files)
        say_read_error(messages, names, exc)
        return pd.DataFrame()
    # This upload's own fingerprint ID, before the wizard derives anything from it.
    adopt_source(frame)
    files = uploaded if multi else [uploaded]
    named = str(getattr(files[0], "name", "the file")) if len(files) == 1 else ""
    if sheet := frame.attrs.get("source_worksheet"):
        messages.caption(f"Read worksheet {md_literal(str(sheet))}.")
    for note in pop_read_notes(frame):
        messages.warning(f"**{named}**: {note}" if named else note)
    if frame.empty and len(frame.columns):
        # Readable, so no error; but with no rows the table counts as not
        # uploaded, and the footer's reason for a disabled ✅ Add dataset
        # points back here.
        names = ", ".join(str(getattr(f, "name", "the file")) for f in files)
        messages.warning(
            header_only_error(names).sentence(f"**{names}**")
            + " To remove the file, click the ✕ next to its name."
        )
    return frame


class _UploadRead(NamedTuple):
    """What one upload box's read is planned from (`upload_read_plan`): the
    files' header, and the columns the user named, picked as the word text and
    picked as ids. A Raw gaze table's has no header — its fields offer the
    frame's own columns — and ``identity`` is every column read as text."""

    header: list[Any]
    chosen: tuple[Any, ...]
    text_column: str | None
    identity: tuple[Any, ...]


def _upload_read(
    uploaded: UploadedFile | list[UploadedFile],
    state_prefix: str,
    *,
    multi: bool,
    kind: TableName | None,
    raw_gaze: bool = False,
) -> _UploadRead:
    """What the upload box ``state_prefix`` reads its files for now."""
    if raw_gaze:
        # The ids picked and those auto-detection proposes, resolved here, so
        # fields that come to hold the proposals read nothing again.
        header = _upload_header(uploaded, multi=False, kind=kind)
        proposed = identity_text_plan(header, kind="raw_gaze").identity
        picked = _picked_columns(state_prefix, IDENTITY_SCHEMA_FIELDS, header)
        return _UploadRead([], (), None, tuple(sorted({*proposed, *picked})))
    if kind is None:
        return _UploadRead([], (), None, ())
    header = _upload_header(uploaded, multi=multi, kind=kind)
    # The word-text column the user mapped by hand (the mapping widget's own
    # key) is the one to read verbatim, not the proposed one.
    picked = st.session_state.get(f"{state_prefix}_text")
    return _UploadRead(
        header,
        tuple(sorted(_columns_chosen_in_state(st.session_state, header))),
        picked
        if kind == "words" and isinstance(picked, str) and picked in header
        else None,
        # Likewise the id columns picked by hand, read as text so a
        # zero-padded id keeps its zeros.
        _picked_columns(state_prefix, IDENTITY_SCHEMA_FIELDS, header),
    )


def upload_text_columns(
    uploaded: UploadedFile | list[UploadedFile],
    state_prefix: str,
    *,
    multi: bool,
    kind: TableName | None,
    raw_gaze: bool = False,
) -> frozenset[str]:
    """The columns the upload box ``state_prefix`` reads as text — its ids and
    its word text — over every file's own header, as a copy of the files
    records them (`source_tables.KeptTable.as_text`)."""
    read = _upload_read(
        uploaded, state_prefix, multi=multi, kind=kind, raw_gaze=raw_gaze
    )
    if raw_gaze or kind is None:
        return frozenset(read.identity)
    files = list(uploaded) if multi else [uploaded]
    return read_as_text(
        upload_read_plan(
            _upload_columns_cached(f, _uploaded_file_key(f), _cache_kind(kind)),
            kind,
            chosen=read.chosen,
            text_column=read.text_column,
            identity=read.identity,
        )
        for f in files
    )


def _read_upload(
    uploaded, state_prefix: str, *, multi: bool, kind, raw_gaze: bool = False
) -> pd.DataFrame:
    """The header pass and the (cached) planned read behind one upload box.

    A Raw gaze table (``raw_gaze``) is read whole, its identity columns —
    those picked, and those auto-detection proposes — as text, as
    ``api.load_raw_gaze`` reads one: a zero-padded id keeps its zeros, so its
    samples find the readings they belong to."""
    read = _upload_read(
        uploaded, state_prefix, multi=multi, kind=kind, raw_gaze=raw_gaze
    )
    header, chosen, text_column, identity = read
    st.session_state[f"{state_prefix}_header"] = header
    if raw_gaze:
        return _read_uploaded_table_cached(
            uploaded, _uploaded_file_key(uploaded), kind="raw_gaze", identity=identity
        )
    if multi:
        return _read_uploaded_tables_cached(
            uploaded,
            tuple(_uploaded_file_key(f) for f in uploaded),
            kind=kind,
            chosen=chosen,
            text_column=text_column,
            identity=identity,
        )
    return _read_uploaded_table_cached(
        uploaded,
        _uploaded_file_key(uploaded),
        kind=kind,
        chosen=chosen,
        text_column=text_column,
        identity=identity,
    )


def _picked_columns(state_prefix: str, fields, header) -> tuple[Any, ...]:
    """The header columns the mapping widgets for ``fields`` currently name."""
    columns = set(header)
    picked: list[Any] = []
    for name in fields:
        value = st.session_state.get(f"{state_prefix}_{name}")
        values = value if isinstance(value, (list, tuple)) else [value]
        picked += [v for v in values if isinstance(v, str) and v in columns]
    return tuple(sorted(set(picked)))


#: The built-in datasets that ship raw gaze, by what a warning calls them.
_BUNDLED_RAW_GAZE = {DEMO_CHOICE: "sample data", EXAMPLE_CHOICE: "example study"}


def load_raw_gaze_data(data_choice: str, *, host=None, notices=None) -> pd.DataFrame:
    """Load and normalize optional raw gaze data (millisecond-level eye positions).

    Raw gaze data provides finer temporal resolution than fixation-level data
    and enables overlay visualizations showing continuous gaze paths.

    Args:
        data_choice: The selected data source (e.g. ``DEMO_CHOICE`` loads the
            bundled sample gaze; other built-in sources have none). The Upload
            source and stored datasets carry their own raw gaze, so ``main``
            doesn't call this for them.
        host: Where the optional uploader + its column mapping render — the
            *Data location* section of the 🗂️ Data page.
        notices: Where the "raw gaze ignored" warnings render. Deliberately the
            strip under the menu bar, not ``host``: a warning on a page the user
            isn't looking at is invisible, and that strip is on every page.

    Returns:
        Normalized raw gaze DataFrame with canonical columns, or empty DataFrame
        if not available or schema inference fails

    Canonical Columns (raw gaze):
        participant_id, trial_id, x, y, timestamp_ms (optional: text)

    UI Effects:
        - Renders an optional file uploader (+ its column mapping) for sources
          other than the bundled demo
        - Shows a warning if the schema can't be inferred or the mapping is
          incomplete
    """
    raw_gaze_df = pd.DataFrame()
    cfg = host if host is not None else st.container()
    warn = notices if notices is not None else st.container()

    if data_choice in (SYNTHETIC_CHOICE, PUBLIC_DATASETS_CHOICE):
        # The synthetic trial and the public report loaders have no raw-gaze table;
        # skip the uploader entirely.
        return raw_gaze_df

    # Raw gaze is recorded at up to 1000 Hz, so a real table is millions of
    # rows — re-reading and re-normalizing it on every rerun would cost ~1.4 s
    # per click at 1M rows. `frame_cache` keeps the result while its inputs
    # hold and hands back the same object, as for the corpus.
    if data_choice in _BUNDLED_RAW_GAZE:
        name = _BUNDLED_RAW_GAZE[data_choice]
        raw_gaze_df, raw_gaze_schema, raw_gaze_names = (
            normalized_sample_raw_gaze()
            if data_choice == DEMO_CHOICE
            else normalized_example_raw_gaze()
        )
        if raw_gaze_schema:
            _stash_active_mapping("raw_gaze", raw_gaze_schema, raw_gaze_names)
        elif raw_gaze_names is not None:
            warn.warning(f"The {name}'s raw-gaze samples couldn't be read.")
    else:
        uploaded_raw_gaze = cfg.file_uploader(
            "Raw gaze table (optional)",
            type=["csv", "parquet", "feather", "zip"],
            help=(
                "One row per gaze sample: participant, trial, x, y and, if "
                "recorded, a timestamp."
            ),
            max_upload_size=upload_limit_mb(),
        )
        if uploaded_raw_gaze:
            upload_key = (uploaded_raw_gaze.file_id, uploaded_raw_gaze.size)
            try:
                raw_gaze_df = frame_cache(
                    "raw_gaze_upload",
                    upload_key,
                    lambda: read_table(uploaded_raw_gaze),
                )
            except Exception as exc:  # unreadable file — say so, keep the page
                say_read_error(cfg, uploaded_raw_gaze.name, exc)
                return pd.DataFrame()
            proposed = propose_raw_gaze_schema(raw_gaze_df)
            initial_problems = validate_raw_gaze_schema(proposed)
            with cfg:
                raw_gaze_schema = column_mapping_ui(
                    raw_gaze_df,
                    table_label="Raw gaze",
                    state_key_prefix="col_map_raw_gaze",
                    field_specs=RAW_GAZE_FIELD_SPECS,
                    proposed=proposed,
                    problems=initial_problems,
                    # The same source key `main` scopes the tables by.
                    dataset=(
                        data_choice,
                        st.session_state.get("public_dataset_choice"),
                    ),
                )
            problems = validate_raw_gaze_schema(raw_gaze_schema)
            if problems:
                warn.warning("Raw gaze ignored: " + "; ".join(problems))
                raw_gaze_df = pd.DataFrame()
            else:
                source = raw_gaze_df
                raw_gaze_df, raw_gaze_names = frame_cache(
                    "raw_gaze",
                    (upload_key, _schema_key(raw_gaze_schema)),
                    lambda: normalize(TableKind.RAW_GAZE, source, raw_gaze_schema),
                )
                _stash_active_mapping("raw_gaze", raw_gaze_schema, raw_gaze_names)

    return raw_gaze_df


# -----------------------------------------------------------------------------
# Data-source resolution, the dataset picker and the dataset table
# -----------------------------------------------------------------------------


#: Every built-in token :func:`resolve_data_source` can select (the picker's,
#: and the one for no dataset open), whatever this run's gates — the ones a user's dataset may never be named
#: (:func:`reserved_source_names`). A name that shadows one gives the picker a
#: duplicate option, hijacks the built-in's load branch, and shares its
#: metadata tables and annotations.
BUILTIN_SOURCE_CHOICES = (
    ONESTOP_CHOICE,
    DEMO_CHOICE,
    EXAMPLE_CHOICE,
    *MANUAL_SAMPLE_CHOICES,
    SYNTHETIC_CHOICE,
    AUTHOR_CHOICE,
    UPLOAD_CHOICE,
    PUBLIC_DATASETS_CHOICE,
    NO_DATASET_CHOICE,
)


def reserved_source_names() -> frozenset[str]:
    """Every built-in data-source label: the fixed tokens and every corpus."""
    return frozenset(
        (
            *BUILTIN_SOURCE_CHOICES,
            *BUILTIN_SHOWN_NAMES.values(),
            *public_dataset_registry(),
        )
    )


def resolve_data_source() -> str:
    """Resolve the active data source (renders no picker widget).

    Returns the selected source: ``DEMO_CHOICE`` ("Bundled demo"), a stored
    uploaded dataset's name, ``ONESTOP_CHOICE`` / ``PUBLIC_DATASETS_CHOICE`` when
    available, ``SYNTHETIC_CHOICE``, or ``UPLOAD_CHOICE``
    while the "➕ Add data" wizard is active, or ``NO_DATASET_CHOICE`` while no
    dataset is open (`_healed_choice`). Switching to a stored dataset reloads
    it from session (no re-upload). Manual authoring is opened by the + menu;
    its draft joins the list once opened, including through an old deep link.

    The *visible* picker (:func:`render_data_source_picker`) renders inside the
    view, long after the data is loaded, so this function runs at the top of
    ``main`` as the resolver: it applies the pre-widget
    ``_pending_source_choice`` seam, heals a stale selection, and publishes the
    entry list the picker renders from (``_data_source_entries``), the one
    the Dataset library lists (`DATASET_LIBRARY_ENTRIES_KEY`) and the public
    corpora's statuses (`DATA_SOURCE_STATUS_KEY`). A public corpus is on the
    picker's list only while its files are here or it is selected, and so is
    the sample data; a hand-drawn sample only while it is selected
    (`_listed_only_while_selected`).
    ``data_source_choice`` is the canonical key (``?source=…`` deep links and
    the wizard's finalize / cancel path both write it).
    """
    # Apply a programmatic source switch (the wizard's finalize / Cancel, or the
    # main-view picker's on_change) BEFORE anything reads data_source_choice. It
    # rides a plain key, not a widget value, so the browser never reconciles it
    # away — assigning data_source_choice inline and rerunning is unreliable
    # because the widget's frontend value can overwrite it on the rerun (works in
    # AppTest, not in a real browser). Callbacks run before the script body, so a
    # pick made in the tab still takes effect on the very next run.
    pending = st.session_state.pop("_pending_source_choice", None)
    if pending is not None:
        st.session_state["data_source_choice"] = pending
        # A real source was chosen (finalize / cancel) → leave the wizard.
        st.session_state["_show_upload_wizard"] = False

    # The upload wizard is tracked by a plain flag, not by parking UPLOAD_CHOICE
    # in the radio key (which Streamlit would garbage-collect mid-wizard — see
    # enter_add_data_wizard). ``data_source_choice == UPLOAD_CHOICE`` is
    # honoured too, so AppTests and `?source=upload` deep links can open the
    # wizard directly. While it's open the wizard owns the page.
    if (
        st.session_state.get("_show_upload_wizard")
        or st.session_state.get("data_source_choice") == UPLOAD_CHOICE
    ):
        # ✕ Cancel rides the wizard's sticky bar, the one row that stays on
        # screen. It is rendered by `wizard._render_data_setup` (and leads to
        # `leave_add_data_wizard` below); nothing is drawn here, because this
        # function runs *before* the wizard and a container reserved now would
        # belong to the previous run.
        return UPLOAD_CHOICE

    # One **flat** source picker. Every source is a single entry tagged by
    # kind — 🧪 demo · ✏️ manual · 🔒 private (your uploads + local env
    # bundles) · 🌐 public. `data_source_choice` is the canonical key, but for
    # a public corpus the entry's token IS the registry label; the return value
    # resolves it back to PUBLIC_DATASETS_CHOICE (+ public_dataset_choice) so
    # every corpus shares one load path.
    uploaded = list(st.session_state.get("_datasets", {}).keys())
    entries: list[str] = []
    kinds: dict[str, str] = {}
    if onestop_data_dir() is not None:
        entries.append(ONESTOP_CHOICE)
        kinds[ONESTOP_CHOICE] = "🔒"
    for builtin in (EXAMPLE_CHOICE, DEMO_CHOICE):
        entries.append(builtin)
        kinds[builtin] = "🧪"
    for sample in _hand_drawn_samples_listed():
        entries.append(sample)
        kinds[sample] = "✏️"
    if (
        debug_enabled()
        or st.session_state.get("data_source_choice") == SYNTHETIC_CHOICE
    ):
        entries.append(SYNTHETIC_CHOICE)
        kinds[SYNTHETIC_CHOICE] = "🧪"
    if st.session_state.get(
        "data_source_choice"
    ) == AUTHOR_CHOICE or AUTHOR_CHOICE in st.session_state.get(
        "_manual_scanpath_drafts", {}
    ):
        entries.append(AUTHOR_CHOICE)
        kinds[AUTHOR_CHOICE] = "✏️"
    for name in uploaded:
        entries.append(name)
        kinds[name] = (
            "✏️" if st.session_state["_datasets"][name].get("authoring") else "🔒"
        )
    # Every public corpus is its own 🌐 dataset. Resolved once and reused below so
    # the whole run agrees on one snapshot of the registry.
    registry = public_dataset_registry() if public_datasets_enabled() else {}
    library, statuses = _list_public_datasets(registry, entries, kinds)
    entries = _drop_unselected(entries, _listed_only_while_selected())
    # Removing an app-owned/public source means removing it from this session's
    # available list, not deleting packaged files or a public corpus. Keep the
    # stable token intact for links and loader dispatch; the ordinary stale-
    # selection healing below moves away from a source that was just hidden.
    hidden = set(st.session_state.get(HIDDEN_DATASETS_KEY) or [])
    entries = [token for token in entries if token not in hidden]
    library = [token for token in library if token not in hidden]
    kinds = {token: kind for token, kind in kinds.items() if token in library}
    if not entries:
        # Never strand the app without a loadable source. This can only happen
        # after the user has removed every row one by one in the same session.
        fallback = _builtin_default()
        hidden.discard(fallback)
        st.session_state[HIDDEN_DATASETS_KEY] = sorted(hidden)
        entries = [fallback]
        library = [fallback, *library]
        kinds[fallback] = "🧪"

    # Heal a stale/invalid selection (e.g. a removed dataset) so the picker never
    # errors on an option that is no longer in the list.
    stale = str(st.session_state.get("data_source_choice") or "")
    if stale not in entries:
        st.session_state["data_source_choice"] = _healed_choice(stale, entries)
    choice = st.session_state["data_source_choice"]

    # Publish what the main-view picker renders from. It runs inside the tab,
    # after this; recomputing the list there would duplicate the registry /
    # stored-dataset logic above (and could disagree with the healed selection).
    st.session_state["_data_source_entries"] = entries
    st.session_state[DATASET_LIBRARY_ENTRIES_KEY] = library
    st.session_state["_data_source_kinds"] = kinds
    st.session_state["_data_source_uploaded"] = uploaded
    st.session_state[DATA_SOURCE_STATUS_KEY] = statuses

    # Resolve a public-corpus token back to the canonical PUBLIC_DATASETS_CHOICE so
    # every downstream consumer (load dispatch, monitor, filter/col-map reset keys)
    # sees one token; the chosen corpus rides public_dataset_choice.
    if choice in registry:
        st.session_state["public_dataset_choice"] = choice
        return PUBLIC_DATASETS_CHOICE
    return choice


def _drop_unselected(entries: list[str], only_selected: set[str]) -> list[str]:
    """``entries`` without those of ``only_selected`` that are not the
    selected dataset."""
    selected = st.session_state.get("data_source_choice")
    return [
        token for token in entries if token not in only_selected or token == selected
    ]


def _hand_drawn_samples_listed() -> list[str]:
    """The hand-drawn samples on the dataset lists: one while it is open (an
    old link) or holds an edit of this session's. Drawing starts from an
    Example study reading instead."""
    drafts = st.session_state.get("_manual_scanpath_drafts", {})
    selected = st.session_state.get("data_source_choice")
    return [
        sample
        for sample in MANUAL_SAMPLE_CHOICES
        if sample == selected or sample in drafts
    ]


def _listed_only_while_selected() -> set[str]:
    """The datasets Select dataset lists only while one is the selected
    dataset (a link, a Dataset library row or a restored session), as it does
    a public corpus not on this computer: the hand-drawn samples, and the
    sample data until its files are here. The Dataset library lists the
    sample data with its Download status, and a hand-drawn sample only while
    it is open or holds an edit (`resolve_data_source`)."""
    only_selected = set(MANUAL_SAMPLE_CHOICES)
    if not _sample_data_listed():
        only_selected.add(DEMO_CHOICE)
    return only_selected


def _sample_data_listed() -> bool:
    """Whether the sample data's files are here, as the session last found
    them (`_files_present`): asked on every run, so it never stats the folder
    again until a download or the Dataset library asks afresh."""
    return _files_present(DEMO_CHOICE, _BUILTIN_DATASET_FILES[DEMO_CHOICE]) is not False


def _builtin_default() -> str:
    """The built-in dataset a session falls back on: the sample data once it
    is on this computer, else the example study."""
    return DEMO_CHOICE if _sample_data_listed() else EXAMPLE_CHOICE


def fallback_source() -> str:
    """Where leaving something with no source to go back to lands: what a
    fresh session opens — no dataset on the user's own computer
    (`empty_start.opens_empty`), else the default dataset (`_default_source`)
    among those the picker last listed."""
    if opens_empty():
        return NO_DATASET_CHOICE
    entries: list[str] = list(st.session_state.get("_data_source_entries") or ())
    return _default_source(entries) if entries else _builtin_default()


def _healed_choice(stale: str, entries: list[str]) -> str:
    """What a selection the picker does not list becomes.

    On the user's own computer (`empty_start.opens_empty`) a session with
    nothing selected opens with no dataset, unless a link brought it, and a
    selection that is gone (a removed dataset, one that did not restore)
    closes rather than opening an example in its place. Elsewhere, and for a
    link, the default dataset opens (`_default_source`).
    """
    if opens_empty() and (stale or not ui_mode.has_link_params(st.query_params)):
        return NO_DATASET_CHOICE
    return _default_source(entries)


def _default_source(entries: list[str]) -> str:
    """The dataset a session without a selection opens on: the server's
    OneStop bundle, else the sample data once it is on this computer, else the
    example study, else the first one listed. The example study is listed
    above the sample data without being the default while both are here."""
    defaults = (ONESTOP_CHOICE, DEMO_CHOICE, EXAMPLE_CHOICE)
    return next((token for token in defaults if token in entries), entries[0])


def _list_public_datasets(
    registry: Mapping[str, Mapping[str, Any]],
    entries: list[str],
    kinds: dict[str, str],
) -> tuple[list[str], dict[str, str]]:
    """Add the public corpora to the picker's ``entries`` and ``kinds``, and
    return the Dataset library's list — ``entries`` with every public corpus —
    and each corpus' **Status** (`_files_status`).

    The picker lists only the corpora whose files are on this computer, and
    the one that is selected (a link, a library row or a restored session can
    open one that isn't), so a dataset that would only show the demo in its
    place is never offered. A bare `PUBLIC_DATASETS_CHOICE` selection (old
    saved state or deep link) resolves to the concrete corpus token first, so
    it lands on the right entry, falling back to the first public corpus (not
    the demo) when no corpus was remembered.
    """
    if (
        registry
        and st.session_state.get("data_source_choice") == PUBLIC_DATASETS_CHOICE
    ):
        corpus = st.session_state.get("public_dataset_choice")
        st.session_state["data_source_choice"] = (
            corpus if corpus in registry else next(iter(registry))
        )
    selected = st.session_state.get("data_source_choice")
    library = list(entries)
    statuses = {label: _files_status(label, spec) for label, spec in registry.items()}
    for label in registry:
        library.append(label)
        kinds[label] = "🌐"
        if label == selected or not statuses[label]:
            entries.append(label)
    return library, statuses


def _on_data_source_pick() -> None:
    """Route the main-view picker's choice through the pre-widget seam.

    An ``on_change`` callback: it runs before the rerun's script body, so
    ``resolve_data_source`` — which pops ``_pending_source_choice`` at the
    top of ``main`` — applies the new source on the *same* run that renders it.
    The picker rides its own widget key (``data_source_picker``) rather than
    writing ``data_source_choice`` directly, so a deep link / saved config can
    keep assigning the canonical key without the widget reconciling it away.
    """
    picked = st.session_state.get("data_source_picker")
    if picked:
        if picked == AUTHOR_CHOICE:
            _remember_authoring_return()
        st.session_state["_pending_source_choice"] = picked


def _remember_authoring_return() -> None:
    source = st.session_state.get("data_source_choice") or fallback_source()
    if source not in (AUTHOR_CHOICE, *MANUAL_SAMPLE_CHOICES):
        st.session_state["_author_return_source"] = source


#: The authoring source whose editor is open. ``AUTHOR_CHOICE`` is always an
#: editor; the synthetic sample is a dataset that is *shown* like any other until
#: its ✏️ Edit button arms this key. It is dropped as soon as another source is
#: active, so coming back to the sample shows it rather than reopening the editor.
_AUTHOR_EDITING_KEY = "_author_editing"


def _authoring_editor_open(data_choice: str) -> bool:
    """Whether ``data_choice`` renders the authoring editor instead of a view."""
    return data_choice == AUTHOR_CHOICE or bool(
        st.session_state.get(_AUTHOR_EDITING_KEY) == data_choice
        and (data_choice in MANUAL_SAMPLE_CHOICES or _stored_authoring(data_choice))
    )


def _stored_authoring(name: str) -> str | None:
    return st.session_state.get("_datasets", {}).get(name, {}).get("authoring")


def _edit_authored_scanpath(token: str) -> None:
    """Open an authored dataset on its drawing canvas."""
    st.session_state[_AUTHOR_EDITING_KEY] = token
    st.session_state["main_nav"] = _VIEW_SCANPATH


def _manual_sample_document(
    source: str,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """The synthetic sample's ``(words, events, layout)``, drawn from its draft.

    The seed text until it has been edited, the draft afterwards — the same
    document the editor shows, so viewing the sample never needs the editor.
    """
    from scanpath_studio.authoring import DEFAULT_LAYOUT, layout_text, sample_draft

    draft = st.session_state.get("_manual_scanpath_drafts", {}).get(source)
    if draft is None:
        draft = sample_draft(source)
    text, layout, events = draft
    layout = {**DEFAULT_LAYOUT, **layout}
    return layout_text(text, **layout), events, layout


def _manual_sample_frames(source: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The synthetic sample's words and fixations (see `_manual_sample_document`)."""
    from scanpath_studio.authoring import authored_fixations

    words, events, _layout = _manual_sample_document(source)
    return words, authored_fixations(words, events)


def _manual_sample_canvas(source: str) -> tuple[int, int]:
    """The canvas the authoring editor draws the sample on, as a figure size.

    The sample declares its own screen: without it the figure inherits the
    previous source's (the demo's 2560 × 1440) and six words sit in a corner.
    """
    from scanpath_studio.authoring import canvas_size

    words, _events, layout = _manual_sample_document(source)

    return canvas_size(words, layout)


def _cancel_authoring() -> None:
    if source := st.session_state.get(_AUTHOR_EDITING_KEY):
        if _stored_authoring(source):
            _forget_author_draft(source)
        st.session_state.pop(_AUTHOR_EDITING_KEY, None)
        st.session_state["main_nav"] = _VIEW_SCANPATH
        return
    st.session_state["_pending_source_choice"] = (
        st.session_state.get("_author_return_source") or fallback_source()
    )
    st.session_state["main_nav"] = _VIEW_SCANPATH


#: ``{source: {fixation_id: (word_id, word)}}`` — target words a stimulus edit
#: left out of date (`authoring.stale_target_words`). Flagged on the editor,
#: never rewritten.
_AUTHOR_STALE_TARGETS_KEY = "_author_stale_targets"
#: What the downloaded draft file is called — the name Share → Code's
#: snippet reads it by (`url_state._snippet_source`).
AUTHORING_FILE_NAME = "scanpath.json"


def _forget_author_draft(source: str) -> None:
    discard_editor_value(f"author_dataset_name_{source}")
    for key in (
        "_manual_scanpath_drafts",
        "_author_history",
        "_author_draft_flags",
        _AUTHOR_STALE_TARGETS_KEY,
        "_author_saved_base",
    ):
        st.session_state.get(key, {}).pop(source, None)


def _load_author_draft(
    source: str, draft: tuple[Any, ...], stale: dict[str, Any] | None = None
) -> None:
    """Put ``draft`` — ``(text, layout, events)`` — on the authoring screen.

    Written before the widgets render (a callback), and the table remounts from
    the new events rather than replaying its old edits over them."""
    text, layout, events = draft
    st.session_state["author_text"] = text
    st.session_state["_author_layout"] = dict(layout)
    st.session_state["author_right_to_left"] = bool(layout.get("right_to_left"))
    st.session_state["_authored_events_frame"] = events.copy()
    st.session_state["_author_text_for_events"] = text
    st.session_state["_author_selected_fixation"] = None
    st.session_state["_author_events_editor_revision"] = (
        int(st.session_state.get("_author_events_editor_revision", 0)) + 1
    )
    st.session_state.setdefault(_AUTHOR_STALE_TARGETS_KEY, {})[source] = dict(
        stale or {}
    )


def _step_author_history(source: str, redo: bool = False) -> None:
    undo, forward = st.session_state["_author_history"][source]
    before, after = (forward, undo) if redo else (undo, forward)
    if before:
        drafts = st.session_state["_manual_scanpath_drafts"]
        flags = st.session_state.setdefault("_author_draft_flags", {})
        after.append((drafts[source], flags.get(source, {})))
        drafts[source], flags[source] = before.pop()
        _load_author_draft(source, drafts[source], flags[source])


def _upload_author_draft(source: str) -> None:
    from scanpath_studio.authoring import parse_authoring_document

    uploaded = st.session_state.get(f"author_restore_upload_{source}")
    st.session_state.pop("_author_upload_error", None)
    if uploaded is None:
        return
    try:
        document = parse_authoring_document(uploaded.getvalue().decode("utf-8"))
    except (ValueError, OverflowError) as exc:
        st.session_state["_author_upload_error"] = str(exc)
        return
    _load_author_draft(source, (document.text, document.layout, document.events))


def _reset_author_fixations(source: str, words: pd.DataFrame) -> None:
    """Replace the fixations with one per word — the explicit regeneration.

    Undo restores the draft it replaces."""
    from scanpath_studio.authoring import default_events

    st.session_state["_authored_events_frame"] = default_events(words)
    st.session_state["_author_selected_fixation"] = None
    st.session_state["_author_events_editor_revision"] = (
        int(st.session_state.get("_author_events_editor_revision", 0)) + 1
    )
    st.session_state.setdefault(_AUTHOR_STALE_TARGETS_KEY, {}).pop(source, None)


def _save_authored_dataset(
    requested: str, payload: dict[str, Any], *, as_copy: bool = False
) -> None:
    from scanpath_studio.authoring import canvas_size, parse_authoring_document
    from scanpath_studio.wizard import _new_dataset_token, _safe_dataset_name

    requested = (requested or "My saved scanpath").strip()
    if requested in (
        AUTHOR_CHOICE,
        *MANUAL_SAMPLE_CHOICES,
        *MANUAL_SAMPLE_CHOICES.values(),
    ):
        requested += " (saved)"
    source = st.session_state.get("data_source_choice")
    stored = st.session_state.setdefault("_datasets", {})
    assign_new(tuple(payload.get(k) for k in ("words", "fixations")), "drawing")
    if _stored_authoring(source) and not as_copy:
        name = source
        previous = stored[name]
        changes = {k: payload[k] for k in ("words", "fixations", "authoring")}
        # Follow the new drawing's dimensions if the screen still matches the
        # old drawing. Keep any independently configured screen or other table.
        if not previous.get("setup"):
            changes["setup"] = payload["setup"]
        else:
            screen = SetupSnapshot.from_dict(previous["setup"]).canvas
            if screen != SetupSnapshot.from_dict(payload["setup"]).canvas:
                original = parse_authoring_document(previous["authoring"])
                if screen == canvas_size(previous["words"], original.layout):
                    changes["setup"] = payload["setup"]
        stored[name] = {**previous, **changes}
    else:
        name = _new_dataset_token(_safe_dataset_name(requested))
        stored[name] = payload
    dataset_share_id(st.session_state, name)
    if source in MANUAL_SAMPLE_CHOICES:
        discard_editor_value(f"author_dataset_name_{source}")
    else:
        _forget_author_draft(source)
        for key in ("_author_text_for_events", "_authored_events_frame", "author_text"):
            st.session_state.pop(key, None)
    st.session_state.pop(_AUTHOR_EDITING_KEY, None)
    # The draft's annotations and attached tables were made on the scanpath
    # being saved, so they become the saved dataset's, and the next draft
    # starts without them. The name is safe, so it holds none of its own.
    if st.session_state.get("data_source_choice") == AUTHOR_CHOICE:
        import scanpath_studio.annotations as _annotations
        from scanpath_studio import metadata as _metadata

        _annotations.rename_dataset(st.session_state, AUTHOR_CHOICE, name)
        _metadata.rename_dataset(st.session_state, AUTHOR_CHOICE, name)
    st.session_state["_pending_source_choice"] = name
    st.session_state["main_nav"] = _VIEW_SCANPATH
    st.session_state["setup_complete"] = True


def _example_reading_choice() -> tuple[str, str]:
    """The Example study reading to draw: the one selected in the Scanpath
    View, else the study's first."""
    from scanpath_studio.authoring import example_readings

    readings = example_readings()
    participant, trial = split_reading_key(st.session_state.get(SINGLE_TRIAL_ID))
    if (str(participant), str(trial)) in readings:
        return str(participant), str(trial)
    return readings[0]


def _draw_example_reading() -> None:
    """**Draw this reading**: the drawing editor, holding the selected Example
    study reading. The draft it replaces is a step back in the editor's Undo."""
    from scanpath_studio.authoring import example_reading_draft

    drafts = st.session_state.setdefault("_manual_scanpath_drafts", {})
    if (previous := drafts.get(AUTHOR_CHOICE)) is not None:
        flags = st.session_state.get("_author_draft_flags", {}).get(AUTHOR_CHOICE, {})
        undo, redo = st.session_state.setdefault("_author_history", {}).setdefault(
            AUTHOR_CHOICE, ([], [])
        )
        undo.append((previous, flags))
        # As the editor records a step: a new step ends the redo trail.
        redo.clear()
        del undo[:-30]
    drafts[AUTHOR_CHOICE] = example_reading_draft(*_example_reading_choice())
    st.session_state.get("_author_draft_flags", {}).pop(AUTHOR_CHOICE, None)
    # The editor loads the draft when it next opens.
    st.session_state.pop("_author_editor_source", None)
    enter_manual_dataset()


def _start_author_from_example(source: str) -> None:
    """**Use this reading** in the drawing editor: the chosen Example study
    reading replaces the draft, which Undo brings back."""
    from scanpath_studio.authoring import example_reading_draft

    chosen = st.session_state.get(f"author_example_reading_{source}")
    if not chosen:
        return
    participant, trial = split_reading_key(chosen)
    _load_author_draft(source, example_reading_draft(str(participant), str(trial)))


def enter_manual_dataset() -> None:
    """Open (or resume) the manual editor through the ordinary source switch."""
    _remember_authoring_return()
    hidden = list(st.session_state.get(HIDDEN_DATASETS_KEY) or [])
    if AUTHOR_CHOICE in hidden:
        hidden.remove(AUTHOR_CHOICE)
        st.session_state[HIDDEN_DATASETS_KEY] = hidden
    st.session_state["_pending_source_choice"] = AUTHOR_CHOICE
    st.session_state["main_nav"] = _VIEW_SCANPATH


def leave_add_data_wizard() -> None:
    """Abandon the add-dataset wizard and go back to the previous source.

    Reached from the wizard's ✕ Cancel, through its leave prompt
    (:func:`discard_and_leave_wizard`). Writes through the pre-widget
    ``_pending_source_choice`` seam
    (assigning the picker's value inline is reconciled away by the browser), so
    it is safe as an ``on_click``.
    """
    st.session_state["_pending_source_choice"] = (
        st.session_state.get("_prev_source") or fallback_source()
    )
    st.session_state["_show_upload_wizard"] = False
    st.session_state["setup_complete"] = True
    restore_setup_before_wizard()


def stay_in_wizard(destination: str) -> None:
    """Dismiss the wizard's leave prompt and carry on setting the dataset up.

    Records *which* view was declined rather than just clearing the prompt: the
    nav is still sitting on that view (nothing here navigates — see the note in
    ``main``), so a bare clear would re-raise the same question on the next
    rerun. Clicking a different view asks again, which is right.
    """
    dialogs.close()
    st.session_state[WIZARD_STAY_KEY] = destination


def discard_and_leave_wizard(destination: str) -> None:
    """Abandon the half-built dataset and let the trip finish.

    :func:`leave_add_data_wizard` restores the source the wizard was opened
    *from*. For a **nav-triggered** prompt nothing here needs to navigate: the
    nav has been sitting on the requested view the whole time the prompt was
    up, so closing the wizard is all it takes for the next run to render it.

    That does not hold for ✕ Cancel, whose prompt always names 🗂️ Data as the
    destination regardless of where the nav actually is — click Corpus
    Analysis, click Keep setting up, then Cancel, and the nav is still on
    Corpus Analysis throughout; closing the wizard alone would leave it there
    instead of on Data as promised. Requesting the recorded destination
    through the same ``main_nav`` seam :func:`url_state._go_data` and friends
    use is a no-op for the nav-triggered case (the router is already sitting
    on it, so this just re-affirms the same value) and is what actually moves
    it for Cancel's fixed one.
    """
    dialogs.close()
    st.session_state.pop(WIZARD_STAY_KEY, None)
    leave_add_data_wizard()
    st.session_state["main_nav"] = destination


def render_data_source_picker(host=None) -> None:
    """Render the dataset picker, its + creation menu and the Tables button.

    The menu sits between the dataset and trial selectors; the button opens
    the Data Management page on the dataset's tables. Creation goes
    through the manual editor or the file wizard.
    """
    from scanpath_studio.wizard import enter_add_data_wizard

    entries = list(st.session_state.get("_data_source_entries") or [])
    if not entries:
        return
    kinds: dict[str, str] = dict(st.session_state.get("_data_source_kinds") or {})
    uploaded = list(st.session_state.get("_data_source_uploaded") or [])

    registry = public_dataset_registry()

    def _entry_label(token: str) -> str:
        # Reads the `registry` snapshot resolved just above rather than calling
        # `public_dataset_registry()` per token, so one run formats its options
        # against one snapshot.
        tag = kinds.get(token, "")
        if token in registry:
            # `picker_name_for` is the single definition of what this list shows
            # — the entry's `short`. Anything that tells the user to "select X"
            # reads it too, so the two cannot drift. The snapshot is passed in
            # for the reason above.
            name = dataset_display_name(token, registry)
        elif token in uploaded:
            name = f"{dataset_display_name(token, registry)} (yours)"
        else:
            name = dataset_display_name(token, registry)
        return f"{tag} {name}".strip()

    # Keyed wrapper → stable `.st-key-…` selector for the spotlight tour.
    box = (host if host is not None else st).container(
        key="tour_grp_data_source",
        horizontal=True,
        vertical_alignment="bottom",
        gap="xsmall",
        wrap=False,
    )
    # Mirror the canonical key onto the widget key before it instantiates, so a
    # deep link / restore / wizard finalize shows up in the picker.
    current = st.session_state.get("data_source_choice")
    if current in entries:
        st.session_state["data_source_picker"] = current
    # With no dataset open the picker shows its placeholder, and picking any
    # entry opens it. Its value is set to None rather than dropped: a dropped
    # key leaves the browser showing the dataset just closed.
    empty = current == NO_DATASET_CHOICE
    if empty:
        st.session_state["data_source_picker"] = None
    box.selectbox(
        "Select dataset",
        entries,
        index=None if empty else 0,
        placeholder="No dataset open",
        format_func=_entry_label,
        key="data_source_picker",
        on_change=_on_data_source_pick,
    )
    # The menu opens as wide as the longest dataset name.
    widen_menu("data_source_picker", [_entry_label(entry) for entry in entries])
    # The help icon sits in the label row, right-aligned over +, not beside the
    # label: the bottom-aligned row keeps + level with the picker, so the icon
    # lands on the label's line.
    add_col = box.container(width="content", horizontal_alignment="right", gap=None)
    add_col.markdown(
        "",
        width="content",
        help=(
            "The dataset the app is showing. Use + to draw a scanpath, import "
            "files or open a public dataset. Rename datasets, or remove ones you "
            f"added, on the {ICONS['view_data']} Data Management page."
        ),
    )
    # Named for screen readers; `styles.py` clips the name, so + is
    # still all that is drawn.
    with add_col.popover(
        "Add dataset",
        icon=ICONS["add"],
        help="Add dataset",
        wrap=True,
        key="add_dataset_menu",
    ):
        st.button(
            "Draw a scanpath",
            icon=ICONS["author"],
            key="add_manual_dataset_btn",
            help="Write a text and place its fixations, or resume your manual scanpath.",
            on_click=enter_manual_dataset,
            width="stretch",
        )
        st.button(
            "Import files",
            icon=ICONS["upload"],
            key="import_dataset_btn",
            help="Add your Fixations and Words (interest areas) tables.",
            on_click=enter_add_data_wizard,
            width="stretch",
        )
        _public_dataset_button("open_public_dataset_btn")
    # Icon-only: `spoken` names it for screen readers and is clipped from view.
    box.button(
        spoken("Open the data tables"),
        icon=ICONS["data_tables"],
        key="open_data_tables_btn",
        help="Open this dataset's tables (fixations, words, raw gaze and "
        f"metadata) on the {ICONS['view_data']} Data Management page.",
        on_click=open_dataset_panel,
        args=("Tables",),
        disabled=empty,
    )


#: Each dataset kind's word in the table, keyed by the picker's glyph,
#: and the Material Symbol the table draws beside it (the picker keeps its emoji,
#: since a selectbox option is plain text).
_DATASET_KIND_LABELS = {
    "🧪": "Sample",
    "✏️": "Hand-drawn",
    "🔒": "Private",
    "🌐": "Public",
}
_DATASET_KIND_ICONS = {
    "Sample": ICONS["demo"],
    "Hand-drawn": ICONS["author"],
    "Private": ICONS["private"],
    "Public": ICONS["public"],
}

HIDDEN_DATASETS_KEY = "_hidden_dataset_tokens"
#: Every dataset the Dataset library lists, in order — the picker's
#: `_data_source_entries` and the public corpora not on this computer.
#: Published by `resolve_data_source`.
DATASET_LIBRARY_ENTRIES_KEY = "_dataset_library_entries"
#: Each public corpus' **Status** by token (`_files_status`), published by
#: `resolve_data_source`: the picker's list follows it, and the Dataset
#: library's rows read it instead of checking the files again.
DATA_SOURCE_STATUS_KEY = "_data_source_status"
#: Whether each public corpus' files are here, by ``(token, folder)``
#: (`_files_present`). Kept for the session: a changed **Data directory** is a
#: folder not asked about yet, a download, a deleted download or a visit to
#: the Dataset library drops every answer (`_forget_files_present`), and the
#: open corpus' loader writes the answer its own check gives on every run
#: (`_remember_files_present`).
FILES_PRESENT_KEY = "_sps_public_files_present"


def dataset_display_name(token: str, registry: dict[str, Any] | None = None) -> str:
    """User-facing dataset name without changing the source's stable token."""
    alias = (st.session_state.get(DATASET_ALIASES_KEY) or {}).get(token)
    if alias:
        return str(alias)
    registry = public_dataset_registry() if registry is None else registry
    return picker_name_for(token, registry)


# `DATASET_COUNT_FIELDS` — the table's count columns and the only names a
# catalogue entry may publish under — lives in `dataset_table`.


@dataclass(frozen=True)
class DatasetRowCounts:
    """What one row of the dataset table puts in its count columns.

    ``source`` says which of the two the row is showing — ``"loaded"`` (counted
    from rows this session holds) or ``"published"`` (the figures the corpus'
    own documentation states) — and it is one or the other, never a mixture:
    back-filling a measured row's gaps from the catalogue would make it read as
    one set of measurements while being two.

    ``differences`` is the check this type exists for. It holds every field
    both sides know and disagree on, as ``(published, loaded)``.
    """

    counts: Mapping[str, int | None]
    source: str
    differences: Mapping[str, tuple[int, int]]

    @property
    def exceeds_published(self) -> tuple[str, ...]:
        """Fields where **more** was loaded than the catalogue publishes.

        The one unambiguous signal that a published figure is wrong: a session
        cannot hold more of a corpus than the corpus has. The opposite — loading
        less — is the ordinary case (one OneStop regime, one part, a filtered
        export) and says nothing at all, which is why it is not flagged.
        """
        return tuple(
            field
            for field, (published, loaded) in self.differences.items()
            if loaded > published
        )


def dataset_row_counts(
    *,
    measured: Mapping[str, int | None] | None,
    published: Mapping[str, int] | None,
) -> DatasetRowCounts:
    """Resolve one row's counts from what was measured and what is published.

    ``measured`` is `remembered_dataset_counts`' answer, which is ``{}`` for a
    dataset the session has never held frames for and can carry ``None`` for a
    field that does not apply (no raw gaze, single-screen trials). A dict of
    nothing but ``None`` is *unknown*, not zero, and so does not count as a
    measurement.
    """
    measured = {k: v for k, v in (measured or {}).items() if v is not None}
    published = dict(published or {})
    if not measured:
        return DatasetRowCounts(published, "published" if published else "", {})
    differences = {
        field: (published[field], measured[field])
        for field in DATASET_COUNT_FIELDS
        if field in published
        and field in measured
        and published[field] != measured[field]
    }
    return DatasetRowCounts(measured, "loaded", differences)


def _counts_store() -> dict[str, Any]:
    store = st.session_state.get(DATASET_COUNTS_STORE_KEY)
    if not isinstance(store, dict):
        store = {}
        st.session_state[DATASET_COUNTS_STORE_KEY] = store
    return store


def _counts_key(
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    raw_gaze: pd.DataFrame | None,
) -> list[Any]:
    """What these frames' counts are remembered under (`persistence.counts_key`)."""
    return counts_key(frame_fingerprint(f) for f in (words, fixations, raw_gaze))


def remembered_dataset_counts(
    token: str,
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    raw_gaze: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """This dataset's headline counts, computed at most once per version of it.

    Three cases, in order:

    1. **Frames in memory** (the open dataset, and every stored upload) — the
       counts are keyed on the frames' fingerprints and the build
       (`_counts_key`), so a remembered entry is reused only while it still
       describes *these* rows. A remap, a re-upload, any other edit or another
       version of the app changes the key and the counts are recomputed.
    2. **Frames not loaded, but counted before** — the remembered row is shown.
       This is the case remembering is for: a public corpus you opened last
       week does not cost minutes to list.
    3. **Never counted** — blank. Nothing is read from disk to fill a table.

    The store is pruned by :func:`forget_dataset_counts` when a dataset leaves
    the session, and cleared with the recovery cache.
    """
    store = _counts_store()
    entry = store.get(token)
    if words is None and fixations is None and raw_gaze is None:
        counts = entry.get("counts") if isinstance(entry, dict) else None
        return dict(counts) if isinstance(counts, dict) else {}
    key = _counts_key(words, fixations, raw_gaze)
    if isinstance(entry, dict) and entry.get("key") == key:
        return dict(entry.get("counts") or {})
    counts = _dataset_counts(words, fixations, raw_gaze, json.dumps(key))
    store[token] = {"key": key, "counts": dict(counts)}
    return dict(counts)


def forget_dataset_counts(keep: set[Any] | None = None) -> None:
    """Drop remembered counts for datasets that are no longer listed.

    ``keep=None`` forgets all of them — used by recovery-cache clearing and by
    the dataset-removal cache invalidation path.
    """
    store = _counts_store()
    for token in [t for t in store if keep is None or t not in keep]:
        store.pop(token, None)


@st.cache_data(show_spinner=False)
def _dataset_counts(
    _words: pd.DataFrame,
    _fixations: pd.DataFrame,
    _raw_gaze: pd.DataFrame,
    key,
) -> dict[str, Any]:
    """Cheap headline counts for every field in the dataset summary row.

    A few distinct-id unions and lengths — cheap on purpose: anything needing
    the measures pipeline would make *listing* the datasets as expensive as
    opening them. Cached on the frames' fingerprints (``key``), since this runs
    for every listed dataset on every rerun of the page.

    **``key`` has no leading underscore, and that is the whole point.**
    ``@st.cache_data`` skips underscore-prefixed arguments when it builds its
    cache key — that is how the frames are passed without being hashed — so an
    underscored fingerprint would be skipped too: the cache would hold exactly
    *one* entry, and every dataset after the first would be served the first
    one's counts.
    """

    words = _words if _words is not None else pd.DataFrame()
    fixations = _fixations if _fixations is not None else pd.DataFrame()
    raw_gaze = _raw_gaze if _raw_gaze is not None else pd.DataFrame()
    frames = (fixations, words, raw_gaze)

    def _union_unique(column: str, placeholders: frozenset[Any] = frozenset()):
        values = set()
        found = False
        for frame in frames:
            if frame is None or frame.empty or column not in frame.columns:
                continue
            found = True
            values.update(frame[column].dropna().astype(str).tolist())
        values -= placeholders
        return (len(values) or None) if found else None

    # A count must not take the page down. `part_catalog` validates as
    # it counts and raises on screen metadata that disagrees across tables —
    # which is worth reporting where the figure is built, not by blanking the
    # whole 🗂️ Data page (and with it the way to switch to another dataset).
    try:
        screens = len(dataset_part_catalog(words, fixations, raw_gaze)) or None
    except ValueError as exc:
        logging.getLogger(__name__).warning("Screen count unavailable: %s", exc)
        screens = None
    # A trial is a **(participant, trial_id) pair** — the row the trial picker
    # lists, since `trial_picker.build_combo_options` de-duplicates on exactly that —
    # not a distinct `trial_id`. The two coincide only where a corpus numbers
    # its trials globally. PoTeC names them after the text, so all 75 readers
    # share the same twelve ids and counting ids would report **12 trials** for
    # a corpus whose own README says 900 (75 participants × 12 texts). It is
    # also the cheaper count: a union of ids would materialize every trial id
    # in the frame as a Python string (2.4 M of them on OneStop) to de-duplicate
    # what `drop_duplicates` has already reduced to a few thousand rows.
    trials = (
        len(trial_keys(words) | trial_keys(fixations) | trial_keys(raw_gaze)) or None
    )
    return {
        # The ids the loader fills in when a dataset names no participants
        # are not readers: such a dataset's count is unknown, not 1.
        "Participants": _union_unique("participant_id", PLACEHOLDER_PARTICIPANTS),
        # From every table that names a text, not the words alone.
        "Texts": len(text_ids(words, fixations, raw_gaze)) or None,
        "Trials": trials,
        "Screens": screens,
        "Words": len(words) or None,
        "Fixations": len(fixations) or None,
        "Gaze points": len(raw_gaze) or None,
    }


def _select_dataset(name: str) -> None:
    """Switch to a dataset from the dataset table, as the picker's callback does.

    Goes through the same ``_pending_source_choice`` seam the rename and the
    wizard finalize use: ``data_source_choice`` is a widget key elsewhere, so
    this is the one way an assignment lands before the widgets instantiate.
    """
    if name == AUTHOR_CHOICE:
        _remember_authoring_return()
    st.session_state["_pending_source_choice"] = name
    st.session_state["data_source_choice"] = name


@st.dialog("Remove this dataset?", on_dismiss=dialogs.close)
@guarded()
def _delete_confirmation_dialog(
    token: str, *, uploaded: set[str], available: list[str]
) -> None:
    """The confirm step between 🗑 Remove and the dataset going away.

    Deleting an upload drops its frames, its mapping and its annotations from
    the session with no undo, and the button that starts it sits on a row that
    opens the dataset when clicked anywhere else — so the click arms
    `dialogs.RemoveDataset`, and this asks. A modal rather than a block under
    the table: on a long list, a block below it can be off-screen from the row
    that asked.

    Handled by the button's *return value*, not ``on_click`` — an
    ``st.dialog`` body is a fragment, so an ``on_click`` callback here would
    rerun only the dialog: the deletion would happen, but ``main()`` would not
    re-execute, so the modal would sit there looking inert.
    ``st.rerun(scope="app")`` both closes the modal and re-renders the page
    underneath (``tour.py``'s ``_tutorial_library_dialog`` does the same).
    """
    owned = token in uploaded
    if owned:
        # The count is the dataset's own annotations, which it alone holds, so
        # the warning names exactly what is removed.
        from scanpath_studio.wizard import upload_annotations

        count = len(upload_annotations(token))
        taken = (
            f", column mapping and its {count:,} annotation{'' if count == 1 else 's'}"
            if count
            else " and column mapping"
        )
        st.warning(
            f"Remove **{md_literal(dataset_display_name(token))}**? Its tables{taken} are "
            "deleted from the app and from what is saved on this computer. This "
            "can't be undone."
        )
        if count:
            st.caption(
                "To keep the annotations, open it and **Export** them from "
                "**Annotations** first."
            )
    else:
        st.caption(
            f"Remove **{md_literal(dataset_display_name(token))}** from the dataset "
            "list for "
            "this session? Its data files are not deleted."
        )
    remaining = [entry for entry in available if entry != token]
    yes, no = st.columns(2)
    if yes.button(
        "Remove",
        key="dataset_delete_confirm",
        type="primary",
        width="stretch",
        disabled=not remaining,
    ):
        dialogs.close()
        if owned:
            # Local import, like `enter_add_data_wizard` above: `wizard`
            # imports `app` back, so it cannot be imported at module load.
            from scanpath_studio.wizard import _remove_dataset

            _remove_dataset(token)
        else:
            hidden = set(st.session_state.get(HIDDEN_DATASETS_KEY) or [])
            hidden.add(token)
            st.session_state[HIDDEN_DATASETS_KEY] = sorted(hidden)
            if st.session_state.get("data_source_choice") == token:
                st.session_state["_pending_source_choice"] = remaining[0]
        st.rerun(scope="app")
    if not remaining:
        st.caption("At least one dataset must remain available.")
    if no.button(
        "Keep it",
        key="dataset_delete_cancel",
        width="stretch",
    ):
        dialogs.close()
        st.rerun(scope="app")


def _unique_dataset_alias(requested: str, token: str, tokens: list[str]) -> str:
    """A non-empty display name that does not duplicate another table row."""
    base = requested.strip()[:DATASET_NAME_MAX_CHARS].rstrip()
    base = base or dataset_display_name(token)
    return unique_name(
        base,
        (dataset_display_name(other) for other in tokens if other != token),
        max_chars=DATASET_NAME_MAX_CHARS,
    )


def _overview_sentence(text: str) -> tuple[str, str]:
    """Split a dataset description into its opening sentence and the rest.

    The 🗂️ Data page shows the first sentence as the overview under "What's in
    this dataset".

    A boundary inside a `code span` does not count. A description can end on a
    module path (``python -m scanpath_studio.update_sample_data``), and cutting
    one at its first dot reads as a typo rather than as a summary.
    """
    body = str(text or "").strip()
    in_code = False
    for index, char in enumerate(body):
        if char == "`":
            in_code = not in_code
            continue
        if char not in ".!?" or in_code:
            continue
        rest = body[index + 1 :]
        if not rest.strip():
            break
        # A real boundary: whitespace, then something that starts a sentence.
        if rest[:1].isspace() and rest.lstrip()[:1].isupper():
            return body[: index + 1], rest.strip()
    return body, ""


def dataset_description(
    token: str, registry: dict[str, Any] | None = None
) -> tuple[str, bool]:
    """The dataset's description, and whether the user wrote it.

    The user's own text (`DATASET_DESCRIPTIONS_KEY`, from the add wizard or
    ✏️ Edit dataset) wins, and the catalogue's (`dataset_about`) is the
    fallback. An empty string the user saved counts as theirs: they cleared it.
    """
    own = st.session_state.get(DATASET_DESCRIPTIONS_KEY) or {}
    if token in own:
        return str(own[token]), True
    return str(dataset_about(token, registry).get("description") or ""), False


def set_dataset_description(token: str, text: str) -> None:
    """Store ``text`` as the dataset's own description."""
    own = dict(st.session_state.get(DATASET_DESCRIPTIONS_KEY) or {})
    own[token] = str(text or "").strip()
    st.session_state[DATASET_DESCRIPTIONS_KEY] = own


def _description_field_key(token: str) -> str:
    return f"dataset_description_{_dataset_row_slug(token)}"


def _description_draft(token: str) -> str | None:
    """The description typed on the open editor, if it differs from the saved
    one (``None`` when it does not, or the field has not drawn)."""
    key = _description_field_key(token)
    if key not in st.session_state:
        return None
    text = str(st.session_state.get(key) or "").strip()
    return None if text == dataset_description(token)[0].strip() else text


def _credit_prefix(token: str) -> str:
    return f"dataset_credit_{_dataset_row_slug(token)}"


def _credit_draft(token: str) -> dict[str, Any] | None:
    prefix = _credit_prefix(token)
    if f"{prefix}_title" not in st.session_state:
        return None
    values = dataset_credit.form_credit(st.session_state, prefix)
    saved = (st.session_state.get(dataset_credit.STORE_KEY) or {}).get(token, {})
    return values if values != saved else None


def render_description_field(host, token: str) -> None:
    """✏️ Edit dataset's **Description** — the sentence under its name.

    Held, like everything else on the screen, until ✅ Save changes
    (`commit_editor_staging`); ✕ Cancel drops it with the rest of the edit.
    The catalogue's own text is only adopted as the user's when they change it.
    """
    key = _description_field_key(token)
    if key not in st.session_state:
        st.session_state[key] = dataset_description(token)[0]
    help_text = (
        f"Shown under the dataset's name on the {ICONS['view_data']} Data "
        f"Management page. Saved with **{ICONS['confirm']} Save changes**."
    )
    # The title carries its help as the dotted underline, not a `?` icon.
    row_label(host, "Description", help_text)
    ModelMenu(owner=_editor_owner).draw(
        host.text_area,
        "Description",
        key=key,
        placeholder="What the dataset is: its participants, texts and language.",
        help=help_text,
        label_visibility="collapsed",
        height=80,
        # Read only by Save changes / Cancel, so typing needs no rerun.
        on_change="ignore",
    )


def dataset_stimulus_images(token: str | None) -> dict[str, str] | None:
    """The folder of stimulus images ``token`` was pointed at, as
    ``{"folder", "pattern"}``, or ``None`` when it has none.

    Saved by the add screen and ✏️ Edit dataset (`DATASET_STIMULUS_IMAGES_KEY`)
    for any kind of dataset, so opening a dataset brings its own images and
    no other dataset's.
    """
    if not token:
        return None
    own = st.session_state.get(DATASET_STIMULUS_IMAGES_KEY) or {}
    return stimulus_image_source(own.get(token))


def set_dataset_stimulus_images(token: str, folder: str, pattern: str) -> None:
    """Store ``folder`` + ``pattern`` as ``token``'s stimulus images; a blank
    folder forgets them."""
    own = dict(st.session_state.get(DATASET_STIMULUS_IMAGES_KEY) or {})
    source = stimulus_image_source({"folder": folder, "pattern": pattern})
    if source is None:
        own.pop(token, None)
    else:
        own[token] = source
    st.session_state[DATASET_STIMULUS_IMAGES_KEY] = own


def _stimulus_field_keys(token: str) -> tuple[str, str]:
    slug = _dataset_row_slug(token)
    return f"dataset_stimulus_folder_{slug}", f"dataset_stimulus_pattern_{slug}"


def _stimulus_images_draft(token: str) -> dict[str, str] | None:
    """The folder and pattern typed on the open editor, as the source they
    would save (``{}`` for none), if they differ from what is saved — ``None``
    when they do not, or the fields have not drawn."""
    folder_key, pattern_key = _stimulus_field_keys(token)
    if folder_key not in st.session_state:
        return None
    typed = stimulus_image_source(
        {
            "folder": st.session_state.get(folder_key),
            "pattern": st.session_state.get(pattern_key),
        }
    )
    if typed == dataset_stimulus_images(token):
        return None
    return typed or {}


def render_stimulus_images_fields(
    host, folder_key: str, pattern_key: str, *, saved: dict[str, Any] | None = None
) -> tuple[str, str]:
    """*Stimulus images*' two fields — the folder and the filename pattern —
    seeded from ``saved`` (a dataset's stored source) the first time they draw.

    The add screen and ✏️ Edit dataset ask the same question, so they draw it
    the same way; returns what is typed now.
    """
    if folder_key not in st.session_state:
        st.session_state[folder_key] = (saved or {}).get("folder", "")
    if pattern_key not in st.session_state:
        st.session_state[pattern_key] = (saved or {}).get(
            "pattern", DEFAULT_STIMULUS_IMAGE_PATTERN
        )
    # Each title carries its help as the dotted underline, as every other
    # field on these screens does, not a `?` icon.
    folder_help = (
        "A folder on this computer with one screenshot per text or trial, drawn "
        "under the scanpath. Saved with the dataset. Share links don't include it."
    )
    row_label(host, "Image folder", folder_help)
    ModelMenu(owner=_editor_owner).draw(
        host.text_input,
        "Image folder",
        key=folder_key,
        placeholder="/path/to/stimulus-images",
        help=folder_help,
        label_visibility="collapsed",
    )
    pattern_help = (
        "Use the app's field names in braces: {text_id}, {trial_id} or "
        "{participant_id}. Subfolders work too."
    )
    row_label(host, "Filename pattern", pattern_help)
    pattern = ModelMenu(owner=_editor_owner).draw(
        host.text_input,
        "Filename pattern",
        key=pattern_key,
        help=pattern_help,
        label_visibility="collapsed",
    )
    return local_folder_setting(folder_key), str(pattern or "").strip()


class StimulusImages(NamedTuple):
    """A dataset's frames with its stimulus images attached: how many
    rows its folder found an image for, or why the pattern was refused."""

    words: pd.DataFrame | None
    fixations: pd.DataFrame | None
    found: int = 0
    problem: str | None = None


def _attach_stimulus_images(
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    folder: str,
    pattern: str,
) -> StimulusImages:
    """The frames with what ``folder`` + ``pattern`` find, or the frames
    themselves when it finds nothing — so nothing downstream is rebuilt for a
    folder that is empty, missing or unplugged — and why not, when the
    pattern is refused."""
    progress.report()  # a gated loading card shows for this build
    try:
        matches = [
            match_stimulus_images(frame, folder, pattern)
            for frame in (words, fixations)
        ]
    except ValueError as exc:
        return StimulusImages(words, fixations, 0, str(exc))
    found = sum(match.found for match in matches)
    if not found:
        return StimulusImages(words, fixations)
    out = tuple(
        match.apply(frame) if match.found else frame
        for frame, match in zip((words, fixations), matches, strict=True)
    )
    # Named by what was found, not by when the folder last changed: a stray
    # file in it re-checks the folder without making every cache downstream
    # miss, and two checks that find the same files give the same frames.
    assign_derived(
        out,
        "stimulus_images",
        (words, fixations),
        (folder, pattern, tuple(match.signature for match in matches)),
    )
    return StimulusImages(*out, found, None)


def _stimulus_folder_stamp(folder: str) -> int | None:
    """When ``folder`` last changed, so a file added to it is found on the
    next run (the resolution is cached by it)."""
    try:
        return Path(folder).expanduser().stat().st_mtime_ns
    except OSError:
        return None


def _stimulus_images_cached(
    slot: str,
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    folder: str,
    pattern: str,
    *,
    keep: int = 1,
) -> StimulusImages:
    """`_attach_stimulus_images`, kept per frames + folder + pattern.

    The folder's own timestamp is in the key, so an image added to it is found
    on the next run (one added inside a subfolder waits for a restart or
    another change). A refused pattern is kept too, with its reason, rather
    than tried again on every run.
    """
    key = (
        frame_fingerprint(words),
        frame_fingerprint(fixations),
        folder,
        pattern,
        _stimulus_folder_stamp(folder),
    )
    return frame_cache(
        slot,
        key,
        lambda: _attach_stimulus_images(words, fixations, folder, pattern),
        keep=keep,
    )


def with_dataset_stimulus_images(
    token: str | None,
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    *,
    slot: str = "stimulus_images",
) -> StimulusImages:
    """``words`` and ``fixations`` with ``token``'s own stimulus images
    attached, or as they are when it has none.

    The open dataset's (`slot` ``"stimulus_images"``, two kept so switching
    back is instant, as for the normalized frames) and Compare's B's
    (``"cmp_stimulus_images"``) each have a slot of their own, or the two would
    evict each other on every run.
    """
    if not local_filesystem_enabled():
        return StimulusImages(words, fixations)
    source = dataset_stimulus_images(token)
    if source is None:
        return StimulusImages(words, fixations)
    return _stimulus_images_cached(
        slot,
        words,
        fixations,
        source["folder"],
        source["pattern"],
        keep=2 if slot == "stimulus_images" else 1,
    )


def render_stimulus_images_preview(
    host,
    folder: str,
    pattern: str,
    frames: tuple[pd.DataFrame | None, pd.DataFrame | None],
    *,
    saved: StimulusImages | None = None,
) -> None:
    """How many rows of ``frames`` the folder and pattern find an image for,
    or why they cannot be used.

    ``saved`` is the open dataset's own resolution when the fields show what
    is saved — its count, without looking again. Otherwise the count is kept
    per frames + folder + pattern, so typing elsewhere on the screen does not
    probe the folder again.
    """
    if not local_filesystem_enabled():
        return
    source = stimulus_image_source({"folder": folder, "pattern": pattern})
    if source is None:
        return
    if not Path(source["folder"]).expanduser().is_dir():
        host.caption(f"{ICONS['warning']} There is no folder at this path.")
        return
    result = saved or _stimulus_images_cached(
        "stimulus_images_preview", *frames, source["folder"], source["pattern"]
    )
    if result.problem:
        host.error(f"Couldn't use this folder or pattern: {result.problem}")
        return
    host.caption(f"Found an image in this folder for {plural(result.found, 'row')}.")


def _render_dataset_overview(token: str, *, registry: dict[str, Any]) -> None:
    """The open dataset in a sentence, and its home page.

    Only what a new reader can use: the description (its first sentence,
    unless the user wrote it), the corpus' home page on the same line, and —
    only where it changes how a figure is read — one ``reading_note`` (PoTeC's
    reconstructed positions, the demo's raw-gaze coverage, the example study's
    generated readings). Maintainer provenance, such as how each published
    figure was counted, stays out; the table's count headers say whether a
    row's numbers are published or loaded.

    Editing it is the ✏️ on the dataset's row.
    """
    about = dataset_about(token, registry)
    text, own = dataset_description(token, registry)
    overview = text if own else _overview_sentence(text)[0]
    line = st.container(
        key="dataset_overview_line",
        horizontal=True,
        vertical_alignment="center",
        gap="small",
    )
    if link := about.get("link"):
        overview = f"{overview} [Home page ↗]({link})".strip()
    if overview:
        line.caption(overview, width="content")
    if st.session_state.get(_PLACEHOLDER_SHOWN_KEY):
        st.info(
            "The figures, tables and annotations shown here belong to the sample data."
        )
        about = dataset_about(DEMO_CHOICE, registry)
    if note := about.get("reading_note"):
        st.caption(f"{ICONS['info']} {note}")


@st.cache_data(show_spinner=False)
def _c_annotation_trials(_combos: pd.DataFrame, key) -> frozenset[tuple[str, str]]:
    """The ``(participant, trial)`` pairs of ``_combos``, as strings.

    Cached on the frame's fingerprint (``key``): the Data page asks on every
    rerun — a row ticked in the Annotations table is one — and the answer only
    changes with the dataset.
    """
    if not {"participant_id", "trial_id"} <= set(_combos.columns):
        return frozenset()
    pairs = _combos[["participant_id", "trial_id"]].drop_duplicates()
    return frozenset(
        zip(pairs["participant_id"].astype(str), pairs["trial_id"].astype(str))
    )


def _annotation_trials(combos: pd.DataFrame | None) -> frozenset[tuple[str, str]]:
    """The open dataset's ``(participant, trial)`` pairs, for its Annotations tab."""
    if combos is None or combos.empty:
        return frozenset()
    return _c_annotation_trials(combos, frame_fingerprint(combos))


@st.cache_data(show_spinner=False)
def _c_annotation_trial_labels(
    _combos: pd.DataFrame, key, composite_cols: tuple[str, ...]
) -> dict[str, str]:
    """Each trial as the trial picker writes it, cached on the frame's
    fingerprint (``key``): a Python loop over every trial, asked on every rerun
    of the Data page."""
    return trial_id_layout(_combos, composite_cols=composite_cols)[0]


def _annotation_trial_labels(combos: pd.DataFrame | None) -> dict[str, str] | None:
    """The open dataset's trial labels, for its Annotations tab."""
    if combos is None:
        return None
    composite = tuple(st.session_state.get("_composite_trial_columns") or ())
    return _c_annotation_trial_labels(combos, frame_fingerprint(combos), composite)


def render_dataset_inspection_head(token: str) -> None:
    """Identify the selected dataset and keep its actions with its name."""
    registry = public_dataset_registry()
    name = dataset_table.short_name(dataset_display_name(token, registry))
    with st.container(border=True, key="data_identity"):
        row = st.container(horizontal=True, vertical_alignment="center")
        row.subheader(md_literal(name), anchor=False, width="stretch")
        actions = row.container(horizontal=True, width="content", gap="xsmall")
        drawing = token in MANUAL_SAMPLE_CHOICES or _stored_authoring(token)
        actions.button(
            "Edit drawing" if drawing else "Edit dataset",
            icon=ICONS["edit"],
            key="data_edit_current",
            on_click=_edit_open_dataset,
            args=(token,),
        )
        if token == EXAMPLE_CHOICE:
            actions.button(
                "Draw this reading",
                icon=ICONS["author"],
                key="data_draw_example_reading",
                on_click=_draw_example_reading,
                help="Open the selected reading's passage in the drawing editor, "
                "to change its text or move its fixations. Saving makes a "
                "dataset of your own; the Example study stays as it is.",
            )
        if _stored_authoring(token):
            actions.button(
                "Dataset settings",
                key="author_dataset_settings",
                on_click=_edit_open_dataset,
                args=(token,),
                kwargs={"settings_only": True},
            )
        actions.button(
            "Open in Scanpath View",
            icon=ICONS["view_scanpath"],
            key="data_open_in_scanpath",
            on_click=_go_scanpath,
            help=f"Show **{md_literal(name)}** in the Scanpath View.",
        )
        _render_dataset_overview(token, registry=registry)


def _render_current_dataset(
    token: str,
    *,
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame,
    words_all: pd.DataFrame,
    fixations_all: pd.DataFrame,
    raw_gaze_all: pd.DataFrame,
    combos: pd.DataFrame,
    combos_all: pd.DataFrame,
) -> None:
    """Render the selected task with the trial pool it describes."""
    render_dataset_inspection_head(token)
    with st.container(key="tutorial_data_inspection"):
        panels = ["Overview", "Tables", "Data checks", "Annotations"]
        if not data_checks_enabled():
            panels.remove("Data checks")
        # A panel this build does not offer (Data checks, restored from a
        # session that had the experimental flag on) opens on the Overview.
        if st.session_state.get(DATA_INSPECTION_KEY) not in panels:
            st.session_state[DATA_INSPECTION_KEY] = "Overview"
        panel = edit_model(
            st.segmented_control,
            "Inspect dataset",
            options=panels,
            vocabulary=tuple(panels),
            required=True,
            label_visibility="collapsed",
            key=DATA_INSPECTION_KEY,
        )
        if panel == "Data checks":
            render_data_health(
                words_all,
                fixations_all,
                raw_gaze_all,
                filtered=has_active_trial_filters(),
                dataset=_annotations_dataset(token),
            )
        elif panel == "Annotations":
            render_dataset_annotations(
                _annotation_trials(combos_all),
                open_trials=_annotation_trials(combos),
                trial_labels=_annotation_trial_labels(combos_all),
                dataset_name=dataset_display_name(_annotations_dataset(token)),
            )
        else:
            scope = data_scope_text(combos, combos_all, words_all, fixations_all)
            if panel == "Tables":
                render_data_tables(
                    words,
                    fixations,
                    raw_gaze,
                    scope=scope,
                    whole_dataset=(words_all, fixations_all, raw_gaze_all),
                )
                target = st.session_state.pop("_data_table_target", None)
                if target in ("fixations", "words", "raw_gaze"):
                    embed_html_iframe(
                        _scroll_to_section_script(f"data_table_{target}"), height=0
                    )
            else:
                render_dataset_summary(
                    words,
                    fixations,
                    raw_gaze,
                    scope=scope,
                )


def _builtin_name_draft(token: str) -> str | None:
    """The name typed for a dataset that is not an upload, if it is a new one."""
    if EDITOR_NAME_FIELD_KEY not in st.session_state:
        return None
    requested = str(st.session_state.get(EDITOR_NAME_FIELD_KEY) or "").strip()
    if not requested or requested == dataset_display_name(token):
        return None
    return requested


def _apply_builtin_name(token: str) -> None:
    """✅ Save changes' rename of a dataset that is not an upload.

    A built-in or public source's token is a load-path identifier (deep links,
    loader dispatch), so its name is a display alias — nothing to re-key.
    """
    requested = _builtin_name_draft(token)
    if requested is None:
        return
    tokens = list(
        st.session_state.get(DATASET_LIBRARY_ENTRIES_KEY)
        or st.session_state.get("_data_source_entries")
        or []
    )
    final = _unique_dataset_alias(requested, token, tokens)
    aliases = dict(st.session_state.get(DATASET_ALIASES_KEY) or {})
    aliases[token] = final
    st.session_state[DATASET_ALIASES_KEY] = aliases


def _editor_owner() -> tuple[Any, ...]:
    state = st.session_state
    return state.get("data_source_choice"), (state.get(_EDITOR_SNAPSHOT_KEY) or {}).get(
        "token"
    )


def render_name_field(host, token: str) -> None:
    """✏️ Edit dataset's **Name**.

    Applied by ✅ Save changes with the rest of the edit, and an unsaved change
    until then. The editor stores the label under the dataset’s immutable key.
    """
    st.session_state.setdefault(EDITOR_NAME_FIELD_KEY, dataset_display_name(token))
    help_text = (
        "Shown in the list of datasets and the dataset picker. Saved with "
        f"**{ICONS['confirm']} Save changes**."
    )
    row_label(host, "Name", help_text)
    ModelMenu(owner=_editor_owner).draw(
        host.text_input,
        "Name",
        key=EDITOR_NAME_FIELD_KEY,
        required=True,
        max_chars=DATASET_NAME_MAX_CHARS,
        on_change="ignore",
        help=help_text,
        label_visibility="collapsed",
    )


def _open_mapping_editor() -> None:
    """Raise ✏️ Edit dataset on the open dataset, focused on its mapping."""
    token = str(st.session_state.get("data_source_choice") or "")
    if token:
        st.session_state[FOCUS_MAPPING_KEY] = token
    st.session_state[DATASET_EDITOR_OPEN_KEY] = True
    st.session_state[DATA_WORKSPACE_REQUEST] = DATA_CURRENT
    st.session_state[_EDITOR_SCROLL_KEY] = True


def dataset_added_message(
    name: str, words: pd.DataFrame, fixations: pd.DataFrame
) -> str:
    """The toast ✅ Add dataset ends with: "**Dataset 1** added:
    24 trials, 2 participants." The counts are left out when there are none
    (a raw-gaze-only dataset counts its trials elsewhere)."""
    readers: set[Any] = set()
    for frame in (words, fixations):
        if frame is not None and "participant_id" in frame.columns:
            readers |= set(frame["participant_id"].dropna().astype(str))
    readers.discard("")  # a stimulus-level word table's placeholder
    trials = count_trials(words, fixations)
    head = f"**{md_literal(name)}** added"
    if not trials:
        return f"{head}."
    return f"{head}: {plural(trials, 'trial')}, {plural(len(readers), 'participant')}."


def _show_loaded_dialog(
    dialog: dialogs.LoadedDialog,
    warning: str | None,
    words: pd.DataFrame,
    fixations: pd.DataFrame,
) -> None:
    """What ✅ Add dataset or ✅ Save changes asked to hear once the dataset
    loaded: the Trial ID verdict, when it has something to say, and after an
    add, what came in with the next step — a dialog with Open in Scanpath View
    / Add another. The verdict takes the run's one dialog; the counts then go
    to a toast, and **Open in Scanpath View** above the list is the way on."""
    match dialog:
        case dialogs.MappingSaved():
            if warning:
                _trial_identity_alert_dialog("edit", warning)
        case dialogs.DatasetAdded(token=token):
            message = dataset_added_message(
                dataset_display_name(token), words, fixations
            )
            if warning:
                _trial_identity_alert_dialog("add", warning)
                st.toast(message, icon=ICONS["success"])
            else:
                _dataset_added_dialog(message)
        case _:
            assert_never(dialog)


@st.dialog(f"{ICONS['warning']} Check the Trial ID mapping")
@guarded()
def _trial_identity_alert_dialog(asked_by: str, warning: str) -> None:
    """The trial-identity check's verdict, raised where the Trial ID was just chosen.

    Opened by ``main`` on the run *after* ✅ Add dataset or ✅ Save changes, from
    the report those buttons' frames produced — so the check runs on the finished
    dataset (it is the sampled one, which is what keeps it cheap enough
    to sit in the commit path at all) rather than as a permanent page-wide
    banner about a decision made twice.

    Two answers, and both are real: **keep it** for a corpus where several
    readings of one text genuinely are one trial, and **edit the mapping** for
    the far commoner case where a column was simply left out of the Trial ID.
    Buttons are handled by their return value, never ``on_click`` — a dialog
    body is a fragment (see ``_leave_dataset_editor_dialog``).
    """
    st.warning(warning, icon=ICONS["warning"])
    st.caption(
        "A Trial ID that doesn't identify a single reading merges several "
        "readings into one scanpath. It still draws, and looks like an ordinary "
        "scanpath with many regressions. Details are under "
        f"{ICONS['view_data']} Data Management → **Edit dataset** → **Trial "
        "identity**."
    )
    edit_col, keep_col = st.columns(2, gap="small")
    if edit_col.button(
        f"{ICONS['edit']} Edit the mapping",
        key="trial_identity_alert_edit",
        type="primary",
        width="stretch",
        help=f"Open {ICONS['edit']} Edit dataset at the Trial ID mapping.",
    ):
        _open_mapping_editor()
        st.rerun(scope="app")
    if keep_col.button(
        "Keep it as is",
        key="trial_identity_alert_keep",
        width="stretch",
        help=f"Dismiss. Nothing changes. The check's result stays under "
        f"{ICONS['view_data']} Data Management → Edit dataset → Trial identity.",
    ):
        st.rerun(scope="app")
    if asked_by == "add":
        st.caption(
            "Checked automatically because the dataset was just added. The "
            f"dataset is in the {ICONS['view_data']} Data Management list either way."
        )


@st.dialog(f"{ICONS['success']} Dataset added")
@guarded()
def _dataset_added_dialog(message: str) -> None:
    """✅ Add dataset's next step: open the new dataset, or add another.

    Raised once by ``main`` on the run after ✅ Add dataset, once the new
    dataset's frames are loaded, so ``message`` carries its counts. Closing it
    keeps the user on the current dataset, where **Open in Scanpath View**
    opens the figure later. Buttons are handled by their return
    value, never ``on_click`` — a dialog body is a fragment (see
    ``_leave_dataset_editor_dialog``).
    """
    st.markdown(message)
    open_col, again_col = st.columns(2, gap="small")
    if open_col.button(
        f"{ICONS['view_scanpath']} Open in Scanpath View",
        key="dataset_added_open",
        type="primary",
        width="stretch",
        help="Show the new dataset's first trial in the Scanpath View.",
    ):
        _go_scanpath()
        st.rerun(scope="app")
    if again_col.button(
        f"{ICONS['add']} Add another",
        key="dataset_added_again",
        width="stretch",
        help="Open Import files again for the next dataset.",
    ):
        from scanpath_studio.wizard import enter_add_data_wizard

        enter_add_data_wizard()
        st.rerun(scope="app")
    st.caption(
        f"Close this to stay on {ICONS['view_data']} Data Management. "
        "Choose **Open in Scanpath View** to open it later."
    )


#: Scroll to the editor header once when the editor is opened.
_EDITOR_SCROLL_KEY = "_dataset_editor_scroll"

#: Bring a keyed section's top under the app's header — in its own scroller,
#: never by `scrollIntoView` (which moves the document; see `tour.py`). Waits
#: while Streamlit is still laying the section out, then keeps its top in place
#: for a second, because the page above it is still settling and a single
#: scroll lands wherever the layout happened to be at that moment.
_SCROLL_TO_SECTION_TEMPLATE = """<script>
(function () {
  const doc = window.parent.document;
  const win = doc.defaultView;
  // Layout can keep moving after the first alignment. A new click, scroll or
  // navigation belongs to the reader, including a link to a different table.
  const controller = new win.AbortController();
  const stop = () => controller.abort();
  const events = {capture: true, passive: true, signal: controller.signal};
  for (const type of ["pointerdown", "keydown", "wheel", "click", "hashchange"]) {
    win.addEventListener(type, stop, events);
  }
  window.addEventListener("pagehide", stop, {once: true});
  let tries = 0, aligned = 0;
  (function attempt() {
    if (controller.signal.aborted) return;
    const el = doc.querySelector(".st-key-__SECTION_KEY__");
    const r = el && el.getBoundingClientRect();
    if (!r || r.height === 0) {
      if (++tries < 20) setTimeout(attempt, 150);
      else stop();
      return;
    }
    for (let box = el.parentElement; box; box = box.parentElement) {
      const cs = win.getComputedStyle(box);
      if (/(auto|scroll|overlay)/.test(cs.overflowY)
          && box.scrollHeight > box.clientHeight + 4) {
        const b = box.getBoundingClientRect();
        box.scrollTop += r.top - b.top - 56;
        break;
      }
    }
    if (++aligned < 8) setTimeout(attempt, 150);
    else stop();
  })();
})();
</script>"""


def _scroll_to_section_script(key: str) -> str:
    """The script that brings the container keyed ``key`` to the top."""
    return _SCROLL_TO_SECTION_TEMPLATE.replace("__SECTION_KEY__", key)


#: The ✏️ Edit dataset screen, brought down to once when it opens.
_SCROLL_TO_EDITOR_SCRIPT = _scroll_to_section_script("data_dataset_editor")


#: ✏️ Edit dataset's record of the metadata tables as the edit found them.
#: The three metadata sections are the add screen's, and attach a table as its
#: file is read — so rather than stage them, the editor notes what was attached
#: when it opened, ✕ Cancel puts that back, and ✅ Save changes keeps what is
#: there. Taken by `hold_editor_staging` on the editor's first run.
_EDITOR_SNAPSHOT_KEY = "_dataset_editor_snapshot"
#: ✕ Cancel's metadata restore, parked for the next run to apply before the
#: metadata sections draw (`apply_editor_restore`) — the Leave confirmation is
#: a dialog, whose click runs after the page's widgets.
_EDITOR_RESTORE_KEY = "_dataset_editor_restore"


def _metadata_grain_state(grain: metadata_mod.Grain) -> dict[str, Any]:
    """One metadata grain's attached table and the read behind it."""
    table = st.session_state.get(grain.session_key)
    frame = getattr(table, "frame", None)
    # Its content, not its identity: the sections rebuild the table every run.
    # Small (one row per reader, trial or text), so hashing it is cheap.
    digest = None
    if isinstance(frame, pd.DataFrame):
        try:
            cells = pd.util.hash_pandas_object(frame, index=False).to_numpy().tobytes()
        except (TypeError, ValueError):  # unhashable cells — hash their text
            cells = frame.to_csv(index=False).encode("utf-8")
        digest = (tuple(map(str, frame.columns)), hashlib.sha256(cells).hexdigest())
    return {
        "table": table,
        "raw": st.session_state.get(grain.raw_key),
        "file": st.session_state.get(grain.file_key),
        "name": st.session_state.get(grain.name_key),
        "content": digest,
    }


def _metadata_grains_changed(snapshot: dict[str, Any]) -> list[metadata_mod.Grain]:
    """The grains whose attached table differs from the editor's snapshot."""
    changed = []
    for name, before in (snapshot.get("grains") or {}).items():
        grain = metadata_mod.Grain(name)
        now = _metadata_grain_state(grain)
        if (
            (now["table"] is None) != (before["table"] is None)
            or now["raw"] is not before["raw"]
            or now["file"] != before["file"]
            or now["content"] != before["content"]
        ):
            changed.append(grain)
    return changed


def hold_editor_staging(token: str) -> None:
    """Note the metadata tables as this edit finds them (once per edit)."""
    held = st.session_state.get(_EDITOR_SNAPSHOT_KEY)
    if isinstance(held, dict) and held.get("token") == token:
        return
    st.session_state[_EDITOR_SNAPSHOT_KEY] = {
        "token": token,
        "owner": st.session_state.get(metadata_mod.OWNER_KEY),
        "grains": {grain: _metadata_grain_state(grain) for grain in metadata_mod.Grain},
    }


def editor_staging_dirty() -> bool:
    """Whether the open editor's name, description, stimulus images or
    metadata tables differ from what it opened on — the part of an edit
    `tabs.dataset_editor_is_dirty` does not see."""
    snapshot = st.session_state.get(_EDITOR_SNAPSHOT_KEY)
    if not isinstance(snapshot, dict):
        return False
    token = str(snapshot.get("token") or "")
    commit_deferred_edits(*_stimulus_field_keys(token))
    return bool(
        _description_draft(token) is not None
        or _credit_draft(token) is not None
        or _stimulus_images_draft(token) is not None
        or _builtin_name_draft(token) is not None
        or _metadata_grains_changed(snapshot)
    )


def _editor_is_dirty() -> bool:
    """Whether ✕ Cancel would lose anything: the mapping, setup and
    uploads (`tabs.dataset_editor_is_dirty`), or the name, description,
    stimulus images and metadata tables."""
    return dataset_editor_is_dirty() or editor_staging_dirty()


def commit_editor_staging(token: str) -> None:
    """✅ Save changes' share of the edit: the description, the stimulus
    images, a built-in's name, and the metadata tables as they now stand.

    Both the upload editor and the built-in dataset editor call this after
    validating the pending changes.
    """
    commit_deferred_edits(*_stimulus_field_keys(token))
    if (credit := _credit_draft(token)) is not None:
        dataset_credit.save_credit(st.session_state, token, credit)
    if (text := _description_draft(token)) is not None:
        set_dataset_description(token, text)
    if (images := _stimulus_images_draft(token)) is not None:
        set_dataset_stimulus_images(
            token, images.get("folder", ""), images.get("pattern", "")
        )
    if token not in (st.session_state.get("_datasets") or {}):
        _apply_builtin_name(token)
    _drop_editor_drafts()
    # Kept, not restored: what is attached now is what was saved.
    st.session_state.pop(_EDITOR_SNAPSHOT_KEY, None)


def _drop_editor_drafts() -> None:
    """Drop the description and stimulus-image fields the editor typed into,
    so the next edit seeds them from what is saved."""
    for key in [
        k
        for k in list(st.session_state)
        if isinstance(k, str)
        and k.startswith(
            ("dataset_description_", "dataset_credit_", "dataset_stimulus_")
        )
    ]:
        discard_editor_value(key)


def apply_editor_restore() -> None:
    """Put back the metadata tables a cancelled edit changed (`_EDITOR_RESTORE_KEY`).

    Runs before `metadata.activate_dataset` and before the sections draw, so
    the tables go back to the dataset they were taken from. A table the edit
    replaced or detached returns as a *restored* one — its file is no longer in
    the uploader, so it is re-attached the way the recovery cache re-attaches
    a table (`metadata.mark_restored`) rather than read again.
    """
    snapshot = st.session_state.pop(_EDITOR_RESTORE_KEY, None)
    if not isinstance(snapshot, dict):
        return
    if snapshot.get("owner") != st.session_state.get(metadata_mod.OWNER_KEY):
        return
    changed = _metadata_grains_changed(snapshot)
    if changed:
        # The uploader still holds the cancelled edit's file in the browser.
        metadata_mod.reset_uploads(st.session_state)
    for grain in changed:
        before = snapshot["grains"][grain]
        metadata_mod.forget_grain(st.session_state, grain)
        if before["table"] is None:
            continue
        metadata_mod.mark_restored(st.session_state, before["table"])
        if before["name"] is not None:
            st.session_state[grain.name_key] = before["name"]


def _close_dataset_editor() -> None:
    """``on_click`` for the editor's way out — back to the current dataset."""
    st.session_state.pop(DATASET_EDITOR_OPEN_KEY, None)
    st.session_state.pop(FOCUS_MAPPING_KEY, None)
    dialogs.close(dialogs.LeaveEditor)
    # Anything typed into the editor and not saved goes with it — including a
    # table uploaded to fill a missing half, which is only a *pending* attach
    # until ✅ Save changes runs.
    for key in [k for k in st.session_state if str(k).startswith("_remap_")]:
        st.session_state.pop(key, None)
    # …and the mapping widgets' own answers, which outlive the screen.
    discard_editor_widgets()
    discard_editor_value(EDITOR_NAME_FIELD_KEY)
    # "Use the current estimate" is a choice for one editing session.
    for key in [k for k in st.session_state if str(k).endswith("_setup_reestimate")]:
        st.session_state.pop(key, None)
    # A built-in source's unsaved mapping goes too (✅ Save changes has already
    # dropped what it would restore).
    _discard_builtin_mapping_edit()
    # The name and description typed into it, and the metadata tables it
    # changed (✅ Save changes has already dropped the snapshot it would
    # restore them from).
    _discard_editor_staging()


def _discard_editor_staging() -> None:
    """Drop the editor's drafts; park its metadata restore."""
    _drop_editor_drafts()
    snapshot = st.session_state.pop(_EDITOR_SNAPSHOT_KEY, None)
    if isinstance(snapshot, dict) and _metadata_grains_changed(snapshot):
        st.session_state[_EDITOR_RESTORE_KEY] = snapshot


def _ask_leave_dataset_editor() -> None:
    """✕ Cancel: confirm only when there is something to lose.

    An editor nobody has typed into is a screen you are simply leaving, and a
    modal asking whether you are sure is friction for a decision with no
    consequence. `tabs.dataset_editor_is_dirty` answers the question and errs
    towards *dirty*, so the confirmation is skipped only when the mapping, the
    recording setup and the uploads are all exactly as the editor opened.
    """
    if not _editor_is_dirty():
        _close_dataset_editor()
        return
    dialogs.arm(dialogs.LeaveEditor())


def open_dataset_panel(panel: str) -> None:
    """Open an inspection panel, confirming first if it would discard an editor draft."""
    _go_data()
    if st.session_state.get(DATASET_EDITOR_OPEN_KEY):
        if _editor_is_dirty():
            dialogs.arm(dialogs.LeaveEditor(panel=panel))
            return
        _close_dataset_editor()
    st.session_state[DATA_INSPECTION_KEY] = panel


def _dismiss_leave_dataset_editor() -> None:
    st.session_state[DATA_WORKSPACE_REQUEST] = DATA_CURRENT
    dialogs.close()


def _leave_dataset_editor(leave: dialogs.LeaveEditor) -> None:
    """✕ Leave: drop the edit, then open the panel or the dataset ``leave``
    asked for, if any — with its editor raised when the row's ✏️ asked."""
    _close_dataset_editor()
    if leave.panel:
        st.session_state[DATA_INSPECTION_KEY] = leave.panel
    if leave.target:
        # Through the pre-widget seam only: this runs from a button's return
        # value, after the picker has instantiated in this run.
        st.session_state["_pending_source_choice"] = leave.target
        st.session_state[DATA_WORKSPACE_REQUEST] = DATA_CURRENT
        st.session_state[DATA_INSPECTION_KEY] = "Overview"
        if leave.edit:
            _edit_open_dataset(leave.target)


@st.dialog("Leave without saving?", on_dismiss=_dismiss_leave_dataset_editor)
@guarded()
def _leave_dataset_editor_dialog(leave: dialogs.LeaveEditor) -> None:
    """Confirm discarding an in-progress edit — the add screen's ✕ Cancel.

    The add screen confirms (`wizard._leave_prompt_dialog`) because leaving it
    throws away an upload, and so does this one: a *table* uploaded here waits
    on Save, like every other edit on the screen.

    **Both buttons are handled by their return value, never by
    ``on_click``.**
    A dialog body is a fragment, so a callback in here would rerun *the
    dialog* only — ✕ Leave would pop the editor's open flag and then sit there
    with the modal still up, and the next click ("Keep editing") would run the
    whole-app rerun that finally acts on it: the screen would leave on *Keep
    editing* and do nothing on *Leave*. Same as ``_delete_confirmation_dialog``.
    """
    st.caption(
        "Changes you already saved are kept. Unsaved edits are discarded: the "
        "name and description, the mapping, the recording setup, the metadata "
        "tables, and any table you uploaded here."
    )
    leave_col, stay_col = st.columns(2, gap="small")
    if leave_col.button(
        "✕ Leave",
        key="dataset_editor_leave_confirm",
        type="primary",
        width="stretch",
    ):
        _leave_dataset_editor(leave)
        st.rerun(scope="app")
    if stay_col.button(
        "Keep editing", key="dataset_editor_leave_cancel", width="stretch"
    ):
        _dismiss_leave_dataset_editor()
        st.rerun(scope="app")


def _render_dataset_editor_bar(host, data_choice: str) -> None:
    """The ✏️ Edit dataset screen's sticky header.

    Deliberately the add-dataset screen's bar, down to the CSS class: the two
    screens ask the same questions of the same dataset — one before it exists
    and one after. The only difference is the title, which names the dataset;
    the way out is the add screen's ✕ Cancel, with the same confirmation,
    because a table uploaded here to fill a missing half is pending until
    ✅ Save changes runs and leaving would drop it in silence.
    """
    name = dataset_display_name(
        str(st.session_state.get("data_source_choice") or data_choice)
    )
    bar = host.container(key="dataset_editor_bar")
    actions = bar.container(horizontal=True, vertical_alignment="center")
    actions.markdown(
        f'<div class="sps-wiz-title">{icon_html("edit")} Edit {html.escape(name)}</div>',
        unsafe_allow_html=True,
    )
    actions.button(
        "✕ Cancel",
        key="dataset_editor_close",
        on_click=_ask_leave_dataset_editor,
        help="Leave the editor. Saved changes are kept. Unsaved ones are "
        "discarded after you confirm.",
    )
    if isinstance(leave := dialogs.armed(), dialogs.LeaveEditor):
        _leave_dataset_editor_dialog(leave)
    if st.session_state.pop(_EDITOR_SCROLL_KEY, False):
        with bar:
            embed_html_iframe(_SCROLL_TO_EDITOR_SCRIPT, height=0)


#: Set by a row action that genuinely changes what the app is showing
#: (opening a dataset, opening the editor), read at the top of the table
#: fragment. A widget callback may not call ``st.rerun``, and a *fragment* rerun
#: would redraw the table alone while the page under it still showed the old
#: dataset — so the callback asks and the fragment body does it.
_TABLE_NEEDS_APP_RERUN = "_dataset_table_needs_app_rerun"


#: The table's inspection seam: `dataset_table.row_record` per row, in
#: list order, rewritten every time the table draws.
DATASET_TABLE_ROWS_KEY = "_dataset_table_rows_current"
#: ``(column, descending)`` or absent (the list's own order). Plain state, not a
#: widget: it is written by the header buttons' callbacks.
_DATASET_TABLE_SORT_KEY = "_dataset_table_sort"
DATASET_SEARCH_KEY = "dataset_table_search"
DATASET_KIND_FILTER_KEY = "dataset_table_kinds"
_DATASET_SORTABLE = ("Kind", "Dataset", *DATASET_COUNT_FIELDS, "Status")
#: Cell widths, in px, shared by the header and every row so the columns line
#: up. The name takes whatever is left (`width="stretch"`, with a CSS minimum).
_DATASET_KIND_W = 92
#: The name has a width of its own, so Status sits right after it and
#: the free space goes between Status and the counts (`head.space("stretch")`).
_DATASET_NAME_W = 280
_DATASET_COUNT_W = 96
_DATASET_STATUS_W = 196  # fits the "Opens in the desktop app" badge
#: ✏️ Edit and 🗑 Remove, each an icon of `_DATASET_ICON_W`.
_DATASET_ICON_W = 32
_DATASET_ACTIONS_W = 72


def _dataset_row_slug(token: str) -> str:
    """A key-safe, stable id for one dataset's row widgets.

    Tokens are display names (spaces, punctuation, em dashes), and a widget key
    is also a CSS class, so the row's keys use a digest of the token instead —
    the same on every run and after any sort, which is what makes a click land
    on the dataset it was drawn for.
    """
    return hashlib.sha1(token.encode("utf-8")).hexdigest()[:12]


def _dataset_table_rows(
    *,
    active: str | None,
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    raw_gaze: pd.DataFrame | None,
) -> list[DatasetRow]:
    """One `DatasetRow` per listed dataset, in the order they are offered.

    A corpus published as several datasets is one row (`_corpus_row`), where
    its first variant is listed.
    """
    entries = list(
        st.session_state.get(DATASET_LIBRARY_ENTRIES_KEY)
        or st.session_state.get("_data_source_entries")
        or []
    )
    kinds = dict(st.session_state.get("_data_source_kinds") or {})
    uploaded = set(st.session_state.get("_data_source_uploaded") or [])
    stored_uploads = dict(st.session_state.get("_datasets") or {})
    registry = public_dataset_registry()
    # A dataset that has left the list takes its remembered counts with
    # it — deleted, renamed, or a public corpus whose location was unset.
    forget_dataset_counts(keep={t for t in entries if t != UPLOAD_CHOICE})
    # The open corpus is not on disk and the demo is standing in for it: its
    # frames are the demo's, so they are not counted for it. An entry
    # remembered under its name *from these very frames* is dropped; counts
    # remembered from a load of the real corpus have other fingerprints and
    # are kept.
    placeholder = bool(st.session_state.get(_PLACEHOLDER_SHOWN_KEY))
    if placeholder and active:
        store = _counts_store()
        entry = store.get(active)
        stand_in = _counts_key(words, fixations, raw_gaze)
        if isinstance(entry, dict) and entry.get("key") == stand_in:
            store.pop(active, None)
    corpora = {
        member: corpus
        for corpus in public_catalogue(registry)
        if corpus.token.startswith(CORPUS_ROW_PREFIX)
        for member in corpus.members
    }
    rows: list[DatasetRow] = []
    for token in entries:
        if token in (UPLOAD_CHOICE, AUTHOR_CHOICE):
            continue  # creation flows have their own buttons by the heading
        if (corpus := corpora.get(token)) is not None:
            if corpus.token not in {row.token for row in rows}:
                rows.append(
                    _corpus_row(
                        corpus,
                        [m for m in corpus.members if m in entries],
                        active=active if not placeholder else None,
                        stood_in_for=active if placeholder else None,
                        order=len(rows),
                    )
                )
            continue
        # Counted once per version of a dataset and remembered, so a
        # row keeps its numbers without the frames being in memory. A corpus
        # nobody has opened yet is never loaded to fill its row.
        if token == active:
            frames = (None, None, None) if placeholder else (words, fixations, raw_gaze)
        else:
            frames = _row_frames(token, stored_uploads)
        about = dataset_about(token, registry)
        measured = remembered_dataset_counts(token, *frames)
        # A row that has never been opened shows the figures the corpus
        # publishes; the moment it is loaded, what loaded takes over.
        row_counts = dataset_row_counts(
            measured=measured, published=about.get("published_counts")
        )
        kind = _DATASET_KIND_LABELS.get(kinds.get(token, ""), "")
        if not kind and token in uploaded:
            kind = "Private"
        rows.append(
            DatasetRow(
                token=token,
                name=dataset_display_name(token, registry),
                kind=kind,
                language=str(about.get("language") or ""),
                source=row_counts.source,
                counts=dict(row_counts.counts),
                exceeds_published=row_counts.exceeds_published,
                active=token == active,
                measured=bool(measured),
                status=_dataset_status(
                    token, stood_in_for=token == active and placeholder
                ),
                # In memory: the open dataset, a stored upload, or one this
                # session already read (its loader's cache holds it).
                loaded=(token == active and not placeholder)
                or token in stored_uploads
                or token in st.session_state.get(LOADED_THIS_SESSION_KEY, ()),
                order=len(rows),
            )
        )
    return rows


def _sample_data_present() -> bool:
    return sample_store.sample_folder() is not None


#: The bundled datasets whose files may not be on this computer yet, with the
#: registry's status hooks (`_files_status`): the sample data downloads on
#: first use in an installed copy.
_BUILTIN_DATASET_FILES: dict[str, dict[str, Any]] = {
    DEMO_CHOICE: dict(files_present=_sample_data_present, downloadable=True),
}


_RowFrames = tuple[pd.DataFrame | None, pd.DataFrame | None, pd.DataFrame | None]


def _row_frames(
    token: str, stored_uploads: Mapping[str, Mapping[str, object]]
) -> _RowFrames:
    """The ``(words, fixations, raw_gaze)`` a dataset that is not open is
    counted from: a stored upload's, the manual sample's, else none."""
    if token in stored_uploads:
        entry = stored_uploads.get(token) or {}
        frames = (entry.get(name) for name in ("words", "fixations", "raw_gaze"))
        words, fixations, raw_gaze = (
            frame if isinstance(frame, pd.DataFrame) else None for frame in frames
        )
        return words, fixations, raw_gaze
    if token in MANUAL_SAMPLE_CHOICES:
        # Built from the session's draft, not read from disk, so it is as
        # cheap to count as to open — and nothing else would ever count it
        # on a server with no recovery cache. Its frames change with each
        # edit, so it publishes no figures and is counted here instead.
        return (*_manual_sample_frames(token), None)
    return None, None, None


def _corpus_row(
    corpus: CatalogueEntry,
    members: list[str],
    *,
    active: str | None,
    stood_in_for: str | None,
    order: int,
) -> DatasetRow:
    """The one row of a corpus published as several datasets (``members``).

    It shows what the corpus publishes, is current while one of its variants
    is open (``active``; ``stood_in_for`` while the demo stands in for one),
    and is here when any variant's files are. A search finds it by its
    variants' labels and their datasets' names too.
    """
    statuses = [_dataset_status(m, stood_in_for=m == stood_in_for) for m in members]
    read = st.session_state.get(LOADED_THIS_SESSION_KEY, ())
    labels = corpus.variant_labels
    search_names = dict.fromkeys(
        name
        for m in members
        for name in (labels.get(m, ""), dataset_display_name(m))
        if name
    )
    return DatasetRow(
        token=corpus.token,
        name=corpus.short,
        kind=_DATASET_KIND_LABELS["🌐"],
        language=corpus.language,
        source="published" if corpus.counts else "",
        counts=dict(corpus.counts),
        active=bool({active, stood_in_for} & set(members)),
        status="" if "" in statuses else next(iter(statuses), ""),
        loaded=any(m == active or m in read for m in members),
        order=order,
        members=tuple(members),
        current=next((m for m in members if m in (active, stood_in_for)), ""),
        search_names=tuple(search_names),
    )


def _dataset_status(token: str, *, stood_in_for: bool = False) -> str:
    """One row's **Status** — ``""`` (here) or what is missing.

    Asked the same way of every row, open or not: a public corpus says what
    `_files_status` found, as the resolver published it this run
    (`DATA_SOURCE_STATUS_KEY`), so a row never checks the files again. Bundled
    datasets and stored uploads have nothing to check and are always here. The
    open row whose loader fell back to the demo (``stood_in_for``) is not here
    either, whatever its files say.
    """
    statuses = st.session_state.get(DATA_SOURCE_STATUS_KEY) or {}
    if token in statuses:
        status = str(statuses[token])
    else:
        spec = public_dataset_registry().get(token) or _BUILTIN_DATASET_FILES.get(token)
        status = _files_status(token, spec)
    if stood_in_for:
        return status or dataset_table.NEEDS_SETUP
    return status


def _files_status(token: str, spec: Mapping[str, Any] | None) -> str:
    """``token``'s **Status** by its files alone — ``""`` when they are here.

    A corpus with files on disk has a ``files_present`` check in its registry
    entry (`_files_present`), and a missing set reads *Not downloaded* where
    the app can fetch it and *Needs setup* where it cannot. A server other
    machines reach fetches nothing and takes no folder, so there a missing set
    reads *Opens in the desktop app*.
    """
    if _files_present(token, spec or {}) is not False:
        return ""
    if token in _BUILTIN_DATASET_FILES:
        # Downloaded into a folder of its own, which any server can fetch.
        return dataset_table.NOT_DOWNLOADED
    if not local_filesystem_enabled():
        return dataset_table.OPENS_IN_DESKTOP
    if (spec or {}).get("downloadable"):
        return dataset_table.NOT_DOWNLOADED
    return dataset_table.NEEDS_SETUP


def _files_present(token: str, spec: Mapping[str, Any]) -> bool | None:
    """Whether ``token``'s files are here, by its registry entry's
    ``files_present`` check — path stats only, never a read — or ``None`` for
    a dataset with no files to check.

    Asked once per session and folder (`FILES_PRESENT_KEY`): the resolver asks
    after every corpus on every rerun, and on a network share each check is
    many round trips.
    """
    check = spec.get("files_present")
    if check is None:
        return None
    memo = _files_present_memo()
    key = (token, _corpus_folder(spec))
    if key not in memo:
        try:
            memo[key] = bool(check())
        except _MANIFEST_ERRORS:
            memo[key] = False
    return memo[key]


def _corpus_folder(spec: Mapping[str, Any]) -> str:
    """The folder a registry entry's files are looked for in, ``""`` if none."""
    folder = spec.get("folder")
    if not callable(folder):
        return ""
    try:
        return str(folder())
    except _MANIFEST_ERRORS:
        return ""


def _files_present_memo() -> dict[tuple[str, str], bool]:
    memo = st.session_state.get(FILES_PRESENT_KEY)
    if isinstance(memo, dict):
        return cast("dict[tuple[str, str], bool]", memo)
    fresh: dict[tuple[str, str], bool] = {}
    st.session_state[FILES_PRESENT_KEY] = fresh
    return fresh


def _remember_files_present(token: str, folder: str, *, present: bool) -> None:
    """Keep what the open corpus' loader found in its folder this run, for the
    picker and the rows that ask after it — the one check made on every run,
    so files put there by hand show as soon as the corpus is opened."""
    present = bool(present)
    memo = _files_present_memo()
    if memo.get((token, folder)) is present:
        return
    memo[(token, folder)] = present
    statuses = st.session_state.get(DATA_SOURCE_STATUS_KEY)
    if isinstance(statuses, dict) and token in statuses:
        spec = public_dataset_registry().get(token)
        st.session_state[DATA_SOURCE_STATUS_KEY] = {
            **statuses,
            token: _files_status(token, spec),
        }


def _forget_files_present() -> None:
    """Ask every corpus' files again: a download or a deletion changed them,
    or the Dataset library is being opened, which lists what is here now.

    Compare's dataset options are asked again too, so a corpus is offered as
    B, C or D exactly when **Select dataset** offers it.
    """
    st.session_state.pop(FILES_PRESENT_KEY, None)
    data_source.forget_public_readiness()


def _unreachable_here(token: str) -> bool:
    """Whether ``token`` is a corpus this deployment can neither find nor fetch.

    The hosted demo (any server other machines can reach, `local_filesystem_enabled`)
    downloads nothing and takes no folder, so a corpus whose files are not
    already on it can never open there. A corpus row is unreachable when every
    one of its variants is.
    """
    if local_filesystem_enabled():
        return False
    corpus = _library_corpus(token)
    members = corpus.members if corpus is not None else (token,)
    return all(_dataset_status(m) == dataset_table.OPENS_IN_DESKTOP for m in members)


def _install_url() -> str:
    """The docs' install page, on the channel this build's Help links use."""
    return f"{build_info().docs_url}install/"


@st.dialog(f"{ICONS['desktop']} Opens in the desktop app", on_dismiss=dialogs.close)
@guarded()
def _unreachable_dataset_dialog(token: str) -> None:
    """Why a public corpus does not open here, and where it does, in one line:
    one the app downloads, or one read from a folder the user points it at.

    Handled by the button's return value, as in `_delete_confirmation_dialog`:
    a dialog body is a fragment.
    """
    corpus = _library_corpus(token)
    members = corpus.members if corpus is not None else (token,)
    name = md_literal(
        corpus.short if corpus is not None else dataset_display_name(token)
    )
    registry = public_dataset_registry()
    if all((registry.get(m) or {}).get("downloadable") for m in members):
        why = (
            f"This server doesn't download datasets. **{name}** downloads once, "
            "in one click, in the desktop app or a pip install."
        )
    else:
        why = (
            f"**{name}** is read from a folder on the computer running the app, "
            "and this server can't be pointed at one. It opens in the desktop "
            "app or a pip install."
        )
    st.markdown(f"{why} [Install Scanpath Studio ↗]({_install_url()})")
    if st.button("OK", key="dataset_unreachable_ok", type="primary"):
        dialogs.close()
        st.rerun(scope="app")


def _variant_status(token: str, current: str) -> str:
    """What the variant chooser says beside one variant: open, here or not."""
    if token == current:
        return "Current"
    status = _dataset_status(token)
    if status:
        return status
    read = st.session_state.get(LOADED_THIS_SESSION_KEY, ())
    return dataset_table.LOADED if token in read else dataset_table.AVAILABLE


@st.dialog("Choose a dataset", on_dismiss=dialogs.close)
@guarded()
def _choose_variant_dialog(choice: dialogs.ChooseVariant) -> None:
    """A corpus row's variants, one button each, to open (or edit) one.

    The variants are datasets of their own — each with its own name in the
    picker, link token, settings and annotations — so choosing one opens it as
    its own row would. Handled by the button's return value: a dialog body is
    a fragment.
    """
    corpus = _library_corpus(choice.token)
    if corpus is None:
        dialogs.close()
        return
    listed = set(st.session_state.get(DATASET_LIBRARY_ENTRIES_KEY) or ())
    current = str(st.session_state.get("data_source_choice") or "")
    about = public_dataset_registry()
    st.markdown(
        f"**{md_literal(corpus.name)}** is one dataset per "
        f"{corpus.variant_kind}. Choose the one to {'edit' if choice.edit else 'open'}."
    )
    for member in corpus.members:
        if member not in listed:
            continue
        line = st.container(
            key=f"variant_{_dataset_row_slug(member)}",
            horizontal=True,
            vertical_alignment="center",
        )
        clicked = line.button(
            md_literal(dataset_display_name(member)),
            key=f"variant_open_{_dataset_row_slug(member)}",
            width="stretch",
            help=str((about.get(member) or {}).get("description") or ""),
        )
        line.markdown(
            f'<span class="sps-ds-status">{_variant_status(member, current)}</span>',
            unsafe_allow_html=True,
            width=_DATASET_STATUS_W,
        )
        if clicked:
            dialogs.close()
            (_edit_dataset_row if choice.edit else _open_dataset_row)(member)
            # This rerun is the app's; the table's own request for one is spent.
            st.session_state.pop(_TABLE_NEEDS_APP_RERUN, None)
            st.rerun(scope="app")


def _open_corpus_row(token: str, *, edit: bool = False) -> None:
    """A corpus row opens its variant chooser — or, where none of its variants
    can open, says where they do."""
    if _unreachable_here(token):
        dialogs.arm(dialogs.UnreachableDataset(token))
        return
    dialogs.arm(dialogs.ChooseVariant(token, edit=edit))


def _open_dataset_row(token: str) -> None:
    """A click anywhere on a dataset's row opens it.

    Selecting another dataset closes its editor. Unsaved changes trigger
    the same confirmation as Cancel.
    """
    if token.startswith(CORPUS_ROW_PREFIX):
        _open_corpus_row(token)
        return
    if token == st.session_state.get("data_source_choice"):
        st.session_state[DATA_WORKSPACE_REQUEST] = DATA_CURRENT
        st.session_state[_TABLE_NEEDS_APP_RERUN] = True
        return
    if _unreachable_here(token):
        # Opening it would only show the demo in its place, under a note
        # saying the files are missing. Say so before anything changes.
        dialogs.arm(dialogs.UnreachableDataset(token))
        return
    st.session_state[_TABLE_NEEDS_APP_RERUN] = True
    if st.session_state.get(DATASET_EDITOR_OPEN_KEY):
        if _editor_is_dirty():
            dialogs.arm(dialogs.LeaveEditor(target=token))
            return
        _close_dataset_editor()
    _select_dataset(token)
    st.session_state[DATA_WORKSPACE_REQUEST] = DATA_CURRENT
    st.session_state[DATA_INSPECTION_KEY] = "Overview"


def _edit_open_dataset(token: str, *, settings_only: bool = False) -> None:
    """✏️ **Edit dataset**, under the open dataset's overview.

    Raises ✏️ Edit dataset on it — the description, the column mapping, the
    recording setup, the source's options and location, the identity check and
    the metadata tables are all on that screen. `FOCUS_MAPPING_KEY` rides along
    for the mapping editor's "editing <name>". The manual sample has no mapping
    to edit: its editor is the authoring canvas.
    """
    if not settings_only and (
        token in MANUAL_SAMPLE_CHOICES or _stored_authoring(token)
    ):
        _edit_authored_scanpath(token)
        return
    if not st.session_state.get(DATASET_EDITOR_OPEN_KEY):
        # The Name and Description fields (and the stimulus-image fields)
        # are seeded on open; whatever an editor left behind without Cancel or
        # Save (a switch of dataset, say) is not this edit's. An edit already
        # open keeps its drafts.
        discard_editor_value(EDITOR_NAME_FIELD_KEY)
        _drop_editor_drafts()
    st.session_state[FOCUS_MAPPING_KEY] = token
    st.session_state[DATASET_EDITOR_OPEN_KEY] = True
    st.session_state[DATA_WORKSPACE_REQUEST] = DATA_CURRENT
    st.session_state[_EDITOR_SCROLL_KEY] = True


def _edit_dataset_row(token: str) -> None:
    """✏️ on a row of 📂 Available datasets: open that dataset, editor raised.

    The editor edits the open dataset, so another row is opened first, the way
    a click on it would (`_open_dataset_row`) — the unreachable-dataset note
    and the open editor's *Leave without saving?* included. When that prompt
    is up, ✕ Leave raises the editor on this dataset (`dialogs.LeaveEditor.edit`).
    A corpus row edits its open variant, or asks which one to open and edit.
    """
    if token.startswith(CORPUS_ROW_PREFIX):
        current = st.session_state.get("data_source_choice")
        corpus = _library_corpus(token)
        if corpus is None or current not in corpus.members:
            _open_corpus_row(token, edit=True)
            return
        token = str(current)
    st.session_state[_TABLE_NEEDS_APP_RERUN] = True
    if token != st.session_state.get("data_source_choice"):
        _open_dataset_row(token)
        if dialogs.armed() == dialogs.UnreachableDataset(token):
            return
        if dialogs.armed() == dialogs.LeaveEditor(target=token):
            dialogs.arm(dialogs.LeaveEditor(target=token, edit=True))
            return
    _edit_open_dataset(token)


def _cycle_dataset_sort(column: str) -> None:
    current = st.session_state.get(_DATASET_TABLE_SORT_KEY)
    current = tuple(current) if isinstance(current, tuple | list) else None
    st.session_state[_DATASET_TABLE_SORT_KEY] = dataset_table.next_sort(current, column)


def _render_dataset_table_tools(box, rows: list[DatasetRow]) -> list[DatasetRow]:
    """Search the library by name and narrow it to one or more dataset kinds."""
    tools = box.container(
        key="dataset_table_tools",
        horizontal=True,
        vertical_alignment="center",
        gap="small",
    )
    query = edit_model(
        tools.text_input,
        "Search datasets",
        key=DATASET_SEARCH_KEY,
        placeholder="Search by name",
        icon=ICONS["search"],
        label_visibility="collapsed",
        width=240,
    )
    kinds = sorted(
        {row.kind for row in rows if row.kind},
        key=dataset_table.KIND_ORDER.index,
    )
    picked_kinds = (
        edit_model(
            tools.pills,
            "Kind",
            options=kinds,
            vocabulary=tuple(kinds),
            selection_mode="multi",
            key=DATASET_KIND_FILTER_KEY,
            label_visibility="collapsed",
        )
        if len(kinds) > 1
        else []
    )
    shown = dataset_table.filter_rows(rows, query=query or "", kinds=picked_kinds or ())
    box.caption(
        f"{len(shown)} of {plural(len(rows), 'dataset')}"
        if query or picked_kinds
        else plural(len(rows), "dataset")
    )
    return shown


def _render_dataset_table_head(grid, sort) -> None:
    """The header line — each sortable column's name is its sort button."""
    head = grid.container(
        key="dsrow_head",
        horizontal=True,
        vertical_alignment="center",
        gap="small",
        wrap=False,
    )

    def _sort_button(cell, column: str, help_text: str) -> None:
        icon = None
        if sort and sort[0] == column:
            icon = ICONS["sort_desc"] if sort[1] else ICONS["sort_asc"]
        cell.button(
            column,
            key=f"dataset_sort_{_field_slug(column)}",
            type="tertiary",
            icon=icon,
            icon_position="right",
            on_click=_cycle_dataset_sort,
            args=(column,),
            help=help_text,
        )

    _sort_button(
        head.container(key="dsh_kind", width=_DATASET_KIND_W),
        "Kind",
        "Sort by kind: Sample, Hand-drawn, Private, Public.",
    )
    _sort_button(
        head.container(key="dsh_name", width=_DATASET_NAME_W),
        "Dataset",
        "Sort by name. Click a row to open that dataset.",
    )
    _sort_button(
        head.container(key="dsh_status", width=_DATASET_STATUS_W),
        "Status",
        " ".join(
            f"**{label}**: {text}"
            for label, text in dataset_table.STATUS_EXPLANATIONS.items()
        ),
    )
    head.space("stretch")
    gaps = " ".join(
        f"**{label}**: {dataset_table.GAP_EXPLANATIONS[label]}"
        for label in (
            dataset_table.NOT_LOADED,
            dataset_table.NOT_REPORTED,
            dataset_table.NOT_APPLICABLE,
            dataset_table.UNKNOWN,
        )
    )
    for count_field in dataset_table.TABLE_COUNT_FIELDS:
        cell = head.container(
            key=f"dsh_{_field_slug(count_field)}",
            width=_DATASET_COUNT_W,
            horizontal=True,
            horizontal_alignment="right",
        )
        _sort_button(
            cell,
            count_field,
            f"Sort by {count_field.lower()}, largest first. Datasets without a "
            f"count always sort last.\n\n{dataset_table.COUNTS_EXPLANATION}"
            f"\n\n{gaps}",
        )
    # The actions column has no title: its one button says what it does. The
    # cell is still drawn — an empty container is not — so the columns line up.
    head.container(key="dsh_actions", width=_DATASET_ACTIONS_W).markdown(
        '<span aria-hidden="true">&nbsp;</span>', unsafe_allow_html=True
    )


def _field_slug(count_field: str) -> str:
    return count_field.lower().replace(" ", "_")


def _dataset_count_cell_html(row: DatasetRow, count_field: str) -> str:
    """One count cell: the grouped number, or its reason in a muted voice,
    with why on hover (`DatasetRow.gap_explanation`)."""
    value = row.value(count_field)
    if value is not None:
        return f'<span class="sps-ds-num">{dataset_table.format_count(value)}</span>'
    why = html.escape(row.gap_explanation(count_field), quote=True)
    return (
        f'<span class="sps-ds-num sps-ds-gap"><span class="sps-ds-why" title="{why}">'
        f"{html.escape(row.gap(count_field))}</span></span>"
    )


def _render_dataset_table_row(grid, row: DatasetRow) -> None:
    """One dataset's line of the table.

    The whole line opens the dataset: its first child is a button stretched
    over the row by CSS (`styles.py`), and the cells drawn above it
    let a click through, except the one holding **Remove** — drawn for the
    datasets you added only.
    """
    slug = _dataset_row_slug(row.token)
    # The name is the user's own text: drawn literally, never as markdown, and
    # a long one shortened in the help text (the cell clamps it with CSS and
    # carries the whole name as its tooltip).
    named = md_literal(row.name)
    short = md_literal(dataset_table.short_name(row.name))
    line = grid.container(
        # The open row's key carries `current`, which is what the tint keys on.
        key=f"dsrow_current_{slug}" if row.active else f"dsrow_{slug}",
        horizontal=True,
        vertical_alignment="center",
        gap="small",
        wrap=False,
    )
    line.button(
        f"Open {named}",
        key=f"dataset_open_{slug}",
        type="tertiary",
        on_click=_open_dataset_row,
        args=(row.token,),
    )
    kind = line.container(key=f"dsc_kind_{slug}", width=_DATASET_KIND_W)
    if row.kind:
        kind.markdown(f"{_DATASET_KIND_ICONS[row.kind]} {row.kind}")

    name = line.container(
        key=f"dsc_name_{slug}",
        width=_DATASET_NAME_W,
        horizontal=True,
        vertical_alignment="center",
        gap="xsmall",
        wrap=True,
    )
    mobile_status = (
        f'<span class="sps-ds-mobile-status">{html.escape(row.status)}</span>'
        if row.status
        else ""
    )
    name.markdown(
        f'<span class="sps-ds-name" title="{html.escape(row.name)}">{named}</span>{mobile_status}',
        unsafe_allow_html=True,
        width="content",
    )
    if row.active:
        # A word, not only a colour: the badge says it, the tint repeats it. A
        # corpus row names which of its datasets is the open one.
        corpus = _library_corpus(row.token)
        variant = corpus.variant_labels.get(row.current) if corpus else None
        name.badge(
            f"Current: {variant}" if variant else "Current",
            icon=ICONS["current"],
            color="blue",
        )
    if row.exceeds_published:
        # The discrepancy warning — rare, and the one thing on a row that says
        # a number elsewhere is wrong.
        name.badge(
            "Exceeds published counts",
            icon=ICONS["warning"],
            color="orange",
            help="This session loaded **more** than the published figure for "
            f"{', '.join(row.exceeds_published)}. A lab export can hold more "
            "than the public release. If this is the public release, the "
            "published figure is out of date.",
        )

    status = line.container(key=f"dsc_status_{slug}", width=_DATASET_STATUS_W)
    if row.status in dataset_table.NEUTRAL_STATUSES:
        # A public dataset not fetched yet: a state, not a problem.
        status.badge(row.status, color="gray")
    elif row.status:
        # Files it expects are missing before the dataset can open.
        status.badge(row.status, icon=ICONS["warning"], color="orange")
    else:
        status.markdown(
            f'<span class="sps-ds-status">{row.status_label}</span>',
            unsafe_allow_html=True,
        )

    line.space("stretch")
    for count_field in dataset_table.TABLE_COUNT_FIELDS:
        cell = line.container(
            key=f"dsc_{_field_slug(count_field)}_{slug}", width=_DATASET_COUNT_W
        )
        cell.markdown(
            _dataset_count_cell_html(row, count_field), unsafe_allow_html=True
        )

    actions = line.container(
        key=f"dsc_actions_{slug}",
        width=_DATASET_ACTIONS_W,
        horizontal=True,
        horizontal_alignment="right",
        vertical_alignment="center",
        gap="xsmall",
    )
    # Every dataset can be edited — its name, description, setup and
    # metadata; the hand-drawn sample on its authoring canvas.
    actions.button(
        f"Edit {named}",
        icon=ICONS["edit"],
        key=f"dataset_row_edit_{slug}",
        type="tertiary",
        on_click=_edit_dataset_row,
        args=(row.token,),
        help=_dataset_edit_help(row, short),
    )
    # Only a dataset you added can be removed. For the demo, a public corpus
    # or a local bundle, Remove could only hide the row for the rest of the
    # session, with nothing to bring it back, so they offer none. Edit keeps
    # the cell drawn, so the columns still line up; the spacer holds Remove's
    # place so every row's Edit sits in one column.
    if row.token not in set(st.session_state.get("_data_source_uploaded") or []):
        actions.container(key=f"dsc_noremove_{slug}", width=_DATASET_ICON_W).markdown(
            '<span aria-hidden="true">&nbsp;</span>', unsafe_allow_html=True
        )
        return
    actions.button(
        f"Remove {named}",
        icon=ICONS["delete"],
        key=f"dataset_row_remove_{slug}",
        type="tertiary",
        on_click=dialogs.arm,
        args=(dialogs.RemoveDataset(row.token),),
        help=f"Delete {short}, its tables and annotations, after a "
        "confirmation. Your original files are not touched.",
    )


def _dataset_edit_help(row: DatasetRow, short: str) -> str:
    """The hover text of a row's ✏️."""
    if row.token in MANUAL_SAMPLE_CHOICES or _stored_authoring(row.token):
        return (
            "Open the editor to change the text, drag fixations, or edit their timing."
        )
    if row.members and not row.current:
        return (
            f"Choose one of {short}'s datasets, then edit its name, description, "
            "column mapping, recording setup, location and metadata tables."
        )
    return (
        f"Edit {short}: its name, description, column mapping, "
        "recording setup, location and metadata tables."
    )


#: Where a new public dataset is suggested: an issue from its template.
SUGGEST_DATASET_URL = (
    "https://github.com/lacclab/scanpath-studio/issues/new"
    "?template=dataset_suggestion.md"
)


def dataset_table_scope_note(*, filtered: bool, stand_in_for: str | None) -> str | None:
    """The library caption when Overview counts something else
    — a trial-filtered pool, or the bundled demo standing in for
    ``stand_in_for``, a corpus that isn't on disk. ``None`` when the row and
    Stats count the same thing.
    """
    if stand_in_for:
        return (
            f"Rows count whole datasets. {stand_in_for} isn't loaded, so Overview "
            "counts the sample data shown in its place"
            + (", narrowed by the trial filters." if filtered else ".")
        )
    if filtered:
        return (
            "Whole datasets, before the trial filters. Overview counts the "
            "filtered trials."
        )
    return None


@st.fragment
@guarded()
def render_dataset_table(
    host=None,
    *,
    active: str | None = None,
    words: pd.DataFrame | None = None,
    fixations: pd.DataFrame | None = None,
    raw_gaze: pd.DataFrame | None = None,
    scope_note: str | None = None,
    visible: bool = True,
) -> None:
    """List datasets with whole-dataset counts and actions keyed to each row.

    Published or remembered counts keep unopened datasets in the library
    without reading their files. Refresh the open dataset's counts even
    when the library is closed. The filter, sort and row widgets only appear
    when the library is visible.
    """
    # Remove only opens a dialog, which costs a *fragment* rerun, not a
    # whole-app one. Opening a dataset asks for the app rerun here, because a
    # callback may not.
    if st.session_state.pop(_TABLE_NEEDS_APP_RERUN, False):
        st.rerun(scope="app")
    rows = _dataset_table_rows(
        active=active, words=words, fixations=fixations, raw_gaze=raw_gaze
    )
    # Inspection seam (tests, the debug panel): what each row says, by value.
    st.session_state[DATASET_TABLE_ROWS_KEY] = [
        dataset_table.row_record(row) for row in rows
    ]
    if not rows or not visible:
        return
    uploaded = set(st.session_state.get("_data_source_uploaded") or [])
    tokens = [row.token for row in rows]
    box = (host if host is not None else st).container(key="dataset_table")

    shown = _render_dataset_table_tools(box, rows)
    sort = st.session_state.get(_DATASET_TABLE_SORT_KEY)
    if not (
        isinstance(sort, tuple | list)
        and len(sort) == 2
        and sort[0] in _DATASET_SORTABLE
    ):
        sort = None
    grid = box.container(key="dataset_table_grid")
    _render_dataset_table_head(grid, sort)
    ordered = dataset_table.sort_rows(
        shown, sort[0] if sort else None, descending=bool(sort and sort[1])
    )
    for row in ordered:
        _render_dataset_table_row(grid, row)
    if not ordered:
        box.caption("No dataset matches the search and filters.")
    if any(row.kind == _DATASET_KIND_LABELS["🌐"] for row in ordered):
        box.container(key="dataset_table_more_public").caption(
            "More public datasets are being added. "
            f"[Suggest one ↗]({SUGGEST_DATASET_URL})"
        )
    if scope_note:
        box.container(key="dataset_table_scope").caption(
            f"{ICONS['trial_filter']} {scope_note}"
        )

    _open_table_dialog(tokens, uploaded)
    if note := st.session_state.pop("_dataset_table_note", None):
        box.success(note)


def _open_table_dialog(tokens: list[str], uploaded: set[str]) -> None:
    """Open the armed `dialogs.TableDialog`, if any, from inside the table's
    fragment, or close one whose row left the table meanwhile."""
    match dialogs.armed():
        case dialogs.RemoveDataset(token=token) if token in tokens:
            _delete_confirmation_dialog(token, uploaded=uploaded, available=tokens)
        case dialogs.UnreachableDataset(token=token):
            _unreachable_dataset_dialog(token)
        case dialogs.ChooseVariant(token=token) as choice if token in tokens:
            _choose_variant_dialog(choice)
        case dialogs.RemoveDataset() | dialogs.ChooseVariant():
            dialogs.close()


def resolve_source_monitor(
    data_choice: str | None,
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    *,
    own_setup: bool = True,
) -> tuple[int, int, bool]:
    """The presentation monitor for a data source: ``(width, height, authoritative)``.

    The one source → monitor table, shared by `seed_canvas_state` and the setup
    snapshots. `authoritative` means the source declares a real presentation
    monitor, so the canvas should snap to it rather than to data-derived extents
    (which undershoot, because text rarely fills the screen).

    A **stored upload** answers for itself when it recorded a setup snapshot;
    otherwise switching to one would leave the canvas on the *previous*
    source's monitor.

    ``words`` / ``fixations`` are read by the **last** branch alone, which
    estimates a canvas from data extents when nothing else declared one. Pass
    ``None`` for both to say "don't estimate": the answer degrades to
    `DEFAULT_FIGURE_SIZE`, still non-authoritative, and the row scan is skipped.
    Only a caller that will discard a non-authoritative size may do that.

    A built-in or public dataset whose recording setup the user saved on
    ✏️ Edit dataset answers with that screen, authoritatively — it is this
    dataset's setup now (`dataset_setup_override`). ``own_setup=False`` asks
    for what the source itself declares instead: the share link's elision
    (`url_state._link_defaults`) needs what a *recipient* resolves, and the
    recipient has no override.
    """
    if own_setup and (
        override := dataset_setup_override(setup_override_token(data_choice))
    ):
        return override.canvas_width, override.canvas_height, True
    # OneStop local export + bundled demo share the same experimental setup
    # (Dell U2715H, 2560x1440) — cited once at `figure_style.DEFAULT_FIGURE_SIZE`.
    if data_choice in (ONESTOP_CHOICE, DEMO_CHOICE):
        return 2560, 1440, True
    if data_choice == EXAMPLE_CHOICE:
        from .example_study import SCREEN_SIZE

        return SCREEN_SIZE[0], SCREEN_SIZE[1], True
    if data_choice in MANUAL_SAMPLE_CHOICES:
        return (*_manual_sample_canvas(data_choice), True)
    if (monitor := _public_dataset_monitor(data_choice)) is not None:
        return monitor[0], monitor[1], True
    # A public corpus reached by its own registry *label* rather than through the
    # `Public datasets` picker still declares a monitor — `_public_dataset_monitor`
    # only answers for `PUBLIC_DATASETS_CHOICE`, but `data_source_choice` holds the
    # label (the flat picker) and `data_source` names B by label too.
    # `active_setup_snapshot` compensates the same way; without this fallback a
    # public corpus would fall through to `compute_canvas_size` and report its
    # rounded data extents as an ESTIMATED canvas — which `setups_comparable`,
    # gating the overlay on the canvas, would refuse to overlay with its own
    # declared screen, and which would scan the whole corpus per rerun.
    if declared := (public_dataset_registry().get(data_choice) or {}).get("monitor"):
        return int(declared[0]), int(declared[1]), True
    stored = (st.session_state.get("_datasets") or {}).get(data_choice)
    if isinstance(stored, dict) and isinstance(stored.get("setup"), dict):
        snapshot = SetupSnapshot.from_dict(stored["setup"], fallback=SetupSnapshot())
        # Authoritative only when the screen was actually *known*: an assumed or
        # estimated canvas must not snap over a canvas the user has since tuned.
        return (
            snapshot.canvas_width,
            snapshot.canvas_height,
            snapshot.screen_provenance is Provenance.MEASURED,
        )
    if data_choice is None or data_choice == UPLOAD_CHOICE:
        # Uploaded data (the setup wizard passes data_choice=None) defaults to a
        # common 1440p monitor until the Recording-setup step says otherwise.
        return DEFAULT_FIGURE_SIZE[0], DEFAULT_FIGURE_SIZE[1], False
    derived_w, derived_h = compute_canvas_size(words, fixations)
    return derived_w, derived_h, False


def capture_setup_snapshot(
    provenance: Mapping[str, Provenance] | None = None,
) -> SetupSnapshot:
    """The resolved ``global_*`` geometry as a `SetupSnapshot`.

    Reads the same keys `seed_canvas_state` resolves, so there is no second list
    of key names to keep in sync. ``provenance`` overrides the per-group
    provenance — the wizard passes what the user answered; a built-in corpus that
    declares its own monitor passes ``MEASURED``.
    """
    ss = st.session_state
    base = SetupSnapshot()
    groups = dict(base.provenance)
    groups.update(provenance or {})
    return SetupSnapshot(
        canvas_width=int(ss.get("global_canvas_width", base.canvas_width)),
        canvas_height=int(ss.get("global_canvas_height", base.canvas_height)),
        monitor_width_mm=float(
            ss.get("global_monitor_width_mm", base.monitor_width_mm)
        ),
        viewing_distance_mm=float(
            ss.get("global_viewing_distance_mm", base.viewing_distance_mm)
        ),
        base_font_size=int(ss.get("global_base_font_size", base.base_font_size)),
        font_family=str(ss.get("global_font_family", base.font_family)),
        line_spacing=float(ss.get("global_line_spacing", base.line_spacing)),
        scale_text_to_boxes=bool(
            ss.get("global_scale_text_to_boxes", base.scale_text_to_boxes)
        ),
        screen_provenance=groups["screen"],
        geometry_provenance=groups["geometry"],
        text_provenance=groups["text"],
    )


def setup_override_token(data_choice: str | None) -> str | None:
    """The dataset a recording-setup override is filed under: the public
    corpus' label behind ``PUBLIC_DATASETS_CHOICE``, else the choice itself."""
    if data_choice == PUBLIC_DATASETS_CHOICE:
        return st.session_state.get("public_dataset_choice") or None
    return data_choice


def dataset_setup_override(token: str | None) -> SetupSnapshot | None:
    """The recording setup the user saved for a built-in or public dataset, or
    ``None`` when they saved none (the corpus' own declaration stands).

    An upload's setup lives on its own ``_datasets`` entry, so a name that is an
    upload never answers here, even if an override was once filed under it.
    """
    if not token or token in (st.session_state.get("_datasets") or {}):
        return None
    payload = (st.session_state.get(DATASET_SETUP_OVERRIDES_KEY) or {}).get(token)
    if not isinstance(payload, dict):
        return None
    return SetupSnapshot.from_dict(payload, fallback=SetupSnapshot())


def setup_override_session_values(snapshot: SetupSnapshot) -> dict[str, Any]:
    """The ``global_*`` values a saved setup puts on the figure — the keys the
    add flow publishes, plus the DPI those imply."""
    return {
        "global_canvas_width": int(snapshot.canvas_width),
        "global_canvas_height": int(snapshot.canvas_height),
        "global_monitor_width_mm": float(snapshot.monitor_width_mm),
        "global_viewing_distance_mm": float(snapshot.viewing_distance_mm),
        "global_display_dpi": round(
            float(snapshot.canvas_width) / (float(snapshot.monitor_width_mm) / 25.4),
            2,
        ),
        "global_base_font_size": int(snapshot.base_font_size),
        # The setup's size is in px, so the figure's point size is off.
        "global_use_stimulus_font_pt": False,
        "global_font_family": str(snapshot.font_family),
        "global_line_spacing": float(snapshot.line_spacing),
        "global_scale_text_to_boxes": bool(snapshot.scale_text_to_boxes),
    }


def _restore_setup_override_stash() -> None:
    """Put back what the ``global_*`` keys held before an override was applied."""
    st.session_state.pop(SETUP_OVERRIDE_FOR_KEY, None)
    stashed = st.session_state.pop(SETUP_OVERRIDE_RESTORE_KEY, None)
    for key, value in (stashed or {}).items():
        if value is None:
            st.session_state.pop(key, None)
        else:
            st.session_state[key] = value


def _apply_setup_override(
    token: str, snapshot: SetupSnapshot, skip: frozenset[Any] = frozenset()
) -> None:
    """Write ``snapshot`` onto the figure as ``token``'s setup, remembering what
    it replaced. ``skip`` — keys a share link just seeded, which win."""
    _apply_dataset_values(token, setup_override_session_values(snapshot), skip)


def _apply_dataset_values(
    token: str, values: Mapping[str, Any], skip: frozenset[Any] = frozenset()
) -> None:
    """Write ``values`` (``global_*`` setup keys) onto the figure as dataset
    ``token``'s own, remembering what they replaced so leaving it puts that
    back (`_restore_setup_override_stash`)."""
    if st.session_state.get(SETUP_OVERRIDE_FOR_KEY) != token:
        # The first override of a run of them keeps the pre-override state.
        st.session_state.setdefault(
            SETUP_OVERRIDE_RESTORE_KEY,
            {key: None if key in skip else st.session_state.get(key) for key in values},
        )
    for key, value in values.items():
        if key not in skip:
            st.session_state[key] = value
    st.session_state[SETUP_OVERRIDE_FOR_KEY] = token


def upload_setup_values(name: str | None) -> dict[str, Any] | None:
    """The ``global_*`` values an added dataset's recording setup puts on the
    figure, or ``None`` when ``name`` is no added dataset.

    Only what its setup records: the screen, the physical size (unless it was
    skipped) and the text sizing each when stored. The typeface always — one
    set up before the add screen's *Font* question, or answered *I don't know*,
    has the default font.
    """
    stored = (st.session_state.get("_datasets") or {}).get(name) if name else None
    if not isinstance(stored, dict):
        return None
    setup = stored.get("setup") if isinstance(stored.get("setup"), dict) else {}
    snapshot = SetupSnapshot.from_dict(setup, fallback=SetupSnapshot())
    keys = {"global_font_family"}
    if {"canvas_width", "canvas_height"} <= setup.keys():
        keys |= {"global_canvas_width", "global_canvas_height"}
    if {"monitor_width_mm", "viewing_distance_mm"} <= setup.keys() and (
        snapshot.geometry_provenance is not Provenance.SKIPPED
    ):
        keys |= {
            "global_monitor_width_mm",
            "global_viewing_distance_mm",
            "global_display_dpi",
        }
    if {"base_font_size", "line_spacing", "scale_text_to_boxes"} & setup.keys():
        keys |= {
            "global_base_font_size",
            "global_use_stimulus_font_pt",
            "global_line_spacing",
            "global_scale_text_to_boxes",
        }
    return {
        key: value
        for key, value in setup_override_session_values(snapshot).items()
        if key in keys
    }


#: What the figure's setup keys held when ➕ Add dataset was opened. The add
#: screen publishes the answers the user chooses onto those shared keys as they
#: are given; leaving it — adding the dataset or cancelling — puts these back,
#: so the answers stay with the new dataset and never reach the one it was
#: opened over.
WIZARD_SETUP_BEFORE_KEY = "_wizard_setup_before"


def remember_setup_before_wizard() -> None:
    """Note the figure's setup keys as ➕ Add dataset opens."""
    st.session_state[WIZARD_SETUP_BEFORE_KEY] = {
        key: st.session_state.get(key) for key in SETUP_OVERRIDE_SESSION_KEYS
    }


def restore_setup_before_wizard() -> None:
    """Put back the setup keys the add screen found (`remember_setup_before_wizard`)."""
    before = st.session_state.pop(WIZARD_SETUP_BEFORE_KEY, None)
    for key, value in (before or {}).items():
        if value is None:
            st.session_state.pop(key, None)
        else:
            st.session_state[key] = value


def save_dataset_setup_override(token: str, payload: dict[str, Any] | None) -> None:
    """✅ Save changes for a built-in or public dataset's Recording setup.

    ``payload`` (a ``SetupSnapshot.to_dict()``) becomes the dataset's own setup
    and applies to the figure at once, as an upload's saved setup does;
    ``None`` drops it — *Reset to the corpus's setup* — and puts back what the figure
    showed before it, so the corpus' declared screen snaps in again. Only this
    dataset's entry changes: another dataset's override is never touched.
    """
    overrides = dict(st.session_state.get(DATASET_SETUP_OVERRIDES_KEY) or {})
    if payload is None:
        overrides.pop(token, None)
        st.session_state[DATASET_SETUP_OVERRIDES_KEY] = overrides
        if st.session_state.get(SETUP_OVERRIDE_FOR_KEY) == token:
            _restore_setup_override_stash()
        # Re-snap the canvas to what the source itself declares.
        st.session_state.pop("_canvas_seeded_for", None)
        return
    snapshot = SetupSnapshot.from_dict(payload, fallback=SetupSnapshot())
    overrides[token] = snapshot.to_dict()
    st.session_state[DATASET_SETUP_OVERRIDES_KEY] = overrides
    _apply_setup_override(token, snapshot)


def _declared_setup_snapshot(choice: str | None) -> SetupSnapshot | None:
    """What a built-in source itself declares (``active_setup_snapshot``'s
    answer without an override), or ``None`` when it declares nothing."""
    declared = (
        choice in (ONESTOP_CHOICE, DEMO_CHOICE, EXAMPLE_CHOICE)
        or _public_dataset_monitor(choice) is not None
        # A public corpus reached by its own label rather than through the
        # `Public datasets` picker still declares a monitor in the registry.
        or bool((public_dataset_registry().get(choice) or {}).get("monitor"))
    )
    if not declared:
        return None
    snapshot = capture_setup_snapshot(
        {
            # The corpus declares its presentation monitor, so the screen is
            # measured. The physical size / viewing distance are *not* — no
            # registry entry records them, so they stay honestly "assumed".
            "screen": Provenance.MEASURED,
            "geometry": Provenance.ASSUMED,
            "text": Provenance.MEASURED,
        }
    )
    token = setup_override_token(choice)
    if token and st.session_state.get(SETUP_OVERRIDE_FOR_KEY) == token:
        # The live keys hold this dataset's override: the source's own values
        # are the ones it replaced, and its screen the one it declares.
        stashed = st.session_state.get(SETUP_OVERRIDE_RESTORE_KEY) or {}
        width, height, _ = resolve_source_monitor(choice, None, None, own_setup=False)
        fields = {"canvas_width": int(width), "canvas_height": int(height)}
        for key, name, cast in (
            ("global_monitor_width_mm", "monitor_width_mm", float),
            ("global_viewing_distance_mm", "viewing_distance_mm", float),
            ("global_base_font_size", "base_font_size", int),
            ("global_font_family", "font_family", str),
            ("global_line_spacing", "line_spacing", float),
            ("global_scale_text_to_boxes", "scale_text_to_boxes", bool),
        ):
            value = stashed.get(key)
            fields[name] = (
                cast(value) if value is not None else getattr(SetupSnapshot(), name)
            )
        snapshot = replace(snapshot, **fields)
    return snapshot


@st.cache_data(show_spinner=False, max_entries=8)
def _c_canvas_size(
    _words, _fixations, fingerprints: tuple[FrameKey, ...]
) -> tuple[int, int]:
    """`compute_canvas_size`, cached on the frames' fingerprints."""
    return compute_canvas_size(_words, _fixations)


def cached_canvas_size(
    words: pd.DataFrame | None, fixations: pd.DataFrame | None
) -> tuple[int, int]:
    """The data-extent screen estimate, without rescanning every row per rerun
    — ✏️ Edit dataset asks it on every render while its form is open."""
    return _c_canvas_size(
        words, fixations, (frame_fingerprint(words), frame_fingerprint(fixations))
    )


def source_setup_snapshot(
    data_choice: str | None,
    words: pd.DataFrame | None = None,
    fixations: pd.DataFrame | None = None,
) -> SetupSnapshot:
    """A built-in or public dataset's setup **as its source states it** — what
    ✏️ Edit dataset's *Reset to the corpus's setup* returns to.

    A corpus that declares its monitor reports it as measured; one that does
    not gets the extent of its data, estimated, as `data_source.snapshot_for`
    does.
    """
    declared = _declared_setup_snapshot(data_choice)
    if declared is not None:
        return declared
    width, height, authoritative = resolve_source_monitor(
        data_choice, None, None, own_setup=False
    )
    if not authoritative and (words is not None or fixations is not None):
        width, height = cached_canvas_size(words, fixations)
    return SetupSnapshot(
        canvas_width=int(width),
        canvas_height=int(height),
        screen_provenance=(
            Provenance.MEASURED if authoritative else Provenance.ESTIMATED
        ),
        geometry_provenance=Provenance.ASSUMED,
        text_provenance=Provenance.ASSUMED,
    )


def active_setup_snapshot(
    data_choice: str | None = None,
) -> SetupSnapshot | None:
    """A source's recorded setup, or ``None`` when it has none.

    A stored upload carries the snapshot the wizard captured; a built-in or
    public dataset whose setup the user saved on ✏️ Edit dataset reports that
    (`dataset_setup_override`); a built-in corpus that declares a monitor
    reports it as ``MEASURED``; anything else has nothing to say, and saying
    nothing is the honest answer (a caller must not print "assumed 2560x1440"
    for a corpus that never claimed one).

    ``data_choice`` defaults to the active source, but callers that already know
    which source they are describing — `_build_share_query` is handed one —
    should pass it rather than re-reading session state.
    """
    choice = (
        data_choice
        if data_choice is not None
        else st.session_state.get("data_source_choice")
    )
    stored = (st.session_state.get("_datasets") or {}).get(choice)
    if isinstance(stored, dict) and isinstance(stored.get("setup"), dict):
        return SetupSnapshot.from_dict(stored["setup"], fallback=SetupSnapshot())
    if (override := dataset_setup_override(setup_override_token(choice))) is not None:
        return override
    if (declared := _declared_setup_snapshot(choice)) is not None:
        return declared
    payload = st.session_state.get("_wizard_setup_snapshot")
    if isinstance(payload, dict):
        return SetupSnapshot.from_dict(payload, fallback=SetupSnapshot())
    return None


#: The figure's text and background defaults: constants, unlike the canvas
#: size and the screen `seed_canvas_state` resolves from the dataset.
_FIGURE_TEXT_DEFAULTS: dict[str, Any] = {
    "global_scale_text_to_boxes": True,
    "global_line_spacing": float(DEFAULT_LINE_SPACING),
    "global_font_family": FONT_FAMILY,
    "global_text_color": WORD_LABEL_COLOR,
    "global_bg_choice": BG_CHOICES[0],
    # No widget owns this key (the swatch is a shadow of it), so it is
    # pinned here: without this a custom background is lost the first time
    # the user opens Corpus Analysis and the choice falls back to a preset.
    "global_bg_custom": DEFAULT_BACKGROUND_COLOR,
}


def seed_canvas_state(
    words_filtered: pd.DataFrame,
    fixations_filtered: pd.DataFrame,
    data_choice: str | None = None,
) -> tuple[int, int, int, str, float, bool]:
    """Resolve the canvas / typography settings without rendering any widget.

    The canvas / text panel (`render_canvas_controls`) renders in the Scanpath
    rail, inside `tabs.render_single_trial_tab`, i.e. *after* `main` has to
    know the canvas size and font in order to build `viz_settings` and dispatch
    a view — and the Corpus view has no rail at all. This function does every
    session-state write the panel needs (source-driven monitor/font snapping and
    the default seeding), then reads the resolved values back out, so both
    callers agree and neither has to render to learn them.

    Returns:
        Tuple of (canvas_width, canvas_height, base_font_size, font_family,
        line_spacing, scale_text_to_boxes). The text-sizing pair keeps the reading
        text true-to-scale: see `plots._word_label_font_px`.
    """
    # OneStop local export + bundled demo share the same experimental setup
    # (Dell U2715H, 2560x1440 — cited at `figure_style.DEFAULT_FIGURE_SIZE`).
    # Data-derived extents undershoot — text only fills part of the screen — so
    # hard-default to the real monitor here.
    # ``monitor_is_authoritative`` = the source declares a real presentation
    # monitor (OneStop/demo or a public-dataset registry entry), so the canvas
    # should snap to it rather than to data-derived extents.
    #
    # The frames are withheld once the canvas keys exist, because that is the
    # only thing they are read for. `resolve_source_monitor`'s last-resort
    # branch scans every row of both to *estimate* a canvas from data extents —
    # tens of milliseconds per rerun on a full corpus — and a source that needs
    # estimating is by definition not authoritative, so the number it returns
    # reaches only `defaults` below, where `_pin` is a setdefault and `_resolved`
    # prefers the stored key. First run derives it; every rerun after that would
    # pay for a value it throws away. `tabs._compare_setups` withholds the same
    # scan from B's side for the same reason.
    # Two lookups: listing the session state copies every key in it, each rerun.
    canvas_seeded = (
        "global_canvas_width" in st.session_state
        and "global_canvas_height" in st.session_state
    )
    # The source's own screen: a recording setup the user saved for it is
    # applied after these snaps (below), so what it replaces — and puts back on
    # leaving — is the source's canvas, not its own.
    default_canvas_w, default_canvas_h, monitor_is_authoritative = (
        resolve_source_monitor(
            data_choice,
            None if canvas_seeded else words_filtered,
            None if canvas_seeded else fixations_filtered,
            own_setup=False,
        )
    )
    canvas_width = min(max(default_canvas_w, 100), 10000)
    canvas_height = min(max(default_canvas_h, 100), 10000)
    # Seed the data-derived defaults so the inputs render without a `value=`
    # argument — that keeps the keys assignable by the plot-config restore
    # (url_state._restore_plot_config) without Streamlit's "default value but also set
    # via Session State API" warning.
    #
    # For a source with an authoritative monitor, snap the canvas to it whenever
    # that source *changes* (selecting a public dataset, switching PoTeC↔OneStop,
    # or a public dataset whose registered monitor was updated): a plain
    # ``setdefault`` would let a previously-seeded canvas stick, so a returning
    # session would keep the old monitor and render the corpus off-scale. Manual
    # canvas edits and plot-config restores within the same source are preserved
    # (the key is unchanged, so the snap doesn't re-fire).
    #
    # `public_dataset_choice` is a correct per-corpus key on its own: every
    # corpus is its own registry entry.
    #
    # Except where a share link has just said otherwise. A link seeds
    # these keys before this first run gets here, and carries the canvas / font
    # only when the sender's differs from the corpus', so snapping over them
    # would undo exactly the part of the link that was worth sending. The link
    # names what it seeded *and for which source*; the first seeding consumes
    # that, and honours it only for the linked source — a link that fell back to
    # another corpus, or a first run that never got this far, must not leave the
    # next source opened without its own monitor.
    source_key = (data_choice, st.session_state.get("public_dataset_choice"))
    from_link = link_setup_keys_for(source_key)
    # A recording setup the user saved for a built-in or public dataset is that
    # dataset's alone: leaving it puts back what the figure held before — first,
    # so the snaps below then answer for the next source as they always have.
    override_token = setup_override_token(data_choice)
    applied_for = st.session_state.get(SETUP_OVERRIDE_FOR_KEY)
    if applied_for is not None and applied_for != override_token:
        _restore_setup_override_stash()
    if monitor_is_authoritative and st.session_state.get("_canvas_seeded_for") != (
        source_key
    ):
        for key, value in (
            ("global_canvas_width", canvas_width),
            ("global_canvas_height", canvas_height),
        ):
            if key not in from_link:
                st.session_state[key] = value
        st.session_state["_canvas_seeded_for"] = source_key
    # The canvas pair itself is pinned with the rest of the defaults below.

    # Authoritative reading font: a dataset can carry its stimulus font size +
    # family on the words. Snap the font controls to it when the source
    # changes (same gate as the canvas), so the reading text renders in the
    # typeface the stimulus images were drawn with, and "scale text to boxes"
    # on, under which the labels take the declared size itself. Manual edits
    # within a source stick (the key is unchanged, so the snap doesn't
    # re-fire); a returning source re-snaps to the known font.
    #
    # **And the snap is undone on the way out.** Otherwise a source that
    # declares no typeface simply inherits the previous corpus': PoTeC → the
    # demo → PoTeC would come back in Lucida Sans Typewriter, with nothing on
    # screen saying why, for the rest of the session (and into the recovery
    # cache, and into any link or config saved from it).
    #
    # The general shape, worth stating because the other two source-switch snaps
    # in this file share it: a snap writes **session**-scoped state to express a
    # **source**-scoped fact. That only stays consistent if every source answers
    # the question. The canvas one does (`resolve_source_monitor` always returns
    # a canvas) and so is self-correcting by luck rather than by design; this one
    # cannot, because most corpora ship no typeface — so it has to remember what
    # it overwrote and put it back.
    #
    # Restoring the *stashed* values rather than the factory defaults is what
    # keeps a hand-tuned font across a detour: tune PoTeC, look at the demo,
    # come back, and your own font is still there. Stashed
    # only on the **first** snap of a run of them, so one font-declaring corpus →
    # another → PoTeC restores the state before the first and not the first's.
    # A list once it has been through the recovery cache's JSON.
    font_seeded_for = st.session_state.get("_font_seeded_for")
    if isinstance(font_seeded_for, list):
        font_seeded_for = tuple(font_seeded_for)
    if font_seeded_for != source_key:
        # Read only when the snap can fire: on a font-declaring corpus it is a
        # numeric parse over every word row, and every other run discards it.
        font_px, font_css = _dataset_font(words_filtered)
        if font_px is not None:
            # A value a link seeded is this source's own, not something to put
            # back on the way out — so it is stashed as absent, and leaving the
            # corpus restores the factory value rather than the corpus' font.
            st.session_state.setdefault(
                _FONT_SNAP_RESTORE_KEY,
                {
                    key: None if key in from_link else st.session_state.get(key)
                    for key in _FONT_SNAP_KEYS
                },
            )
            # The base size is left alone: it is the axis, legend and hover
            # text, and the labels take the declared size under "scale text
            # to boxes", which is turned on for them.
            snapped = {
                "global_scale_text_to_boxes": True,
                # The size is in px — a point size left on would replace it.
                "global_use_stimulus_font_pt": False,
            }
            if font_css:
                snapped["global_font_family"] = font_css
            for key, value in snapped.items():
                if key not in from_link:
                    st.session_state[key] = value
        elif (
            stashed := st.session_state.pop(_FONT_SNAP_RESTORE_KEY, None)
        ) is not None:
            for key, value in stashed.items():
                if value is None:
                    # Absent before the snap — drop it so the `defaults` pin a
                    # few lines down restores the factory value this same run,
                    # rather than freezing whatever the last corpus left.
                    st.session_state.pop(key, None)
                else:
                    st.session_state[key] = value
        # Not in the `font_px is None` + never-snapped case: a fresh session, a
        # deep link or a restored config may have set these keys deliberately,
        # and nothing has overwritten them, so there is nothing to undo.
        st.session_state["_font_seeded_for"] = source_key

    # …and entering a dataset with a saved setup applies it, after the canvas
    # and font snaps so it is what the figure shows. Once per visit: a value
    # tuned on the rail afterwards stays until the dataset is left.
    if (
        override_token
        and st.session_state.get(SETUP_OVERRIDE_FOR_KEY) != override_token
        and (override := dataset_setup_override(override_token)) is not None
    ):
        _apply_setup_override(override_token, override, frozenset(from_link))
    # An added dataset's recording setup is its own in the same way: entering
    # it draws it on the screen, and with the text, it was set up with, and
    # leaving it puts back what the figure had — or every dataset opened after
    # it, the demo included, would inherit that screen and text sizing.
    elif (
        override_token
        and st.session_state.get(SETUP_OVERRIDE_FOR_KEY) != override_token
        and (values := upload_setup_values(override_token)) is not None
    ):
        _apply_dataset_values(override_token, values, frozenset(from_link))

    # The figure also needs these defaults when its settings panel is closed.
    # Typography controls edit the plain values below; navigating between
    # Scanpath and Corpus keeps the same canvas and typeface.
    ss = st.session_state
    if ss.get("global_bg_choice") not in BG_CHOICES:
        ss.pop("global_bg_choice", None)
    # One table drives both the pin and the read-back. `_pin` swallows the
    # StreamlitAPIException raised when a key's widget was already built earlier
    # in the run, so a pinned key is *not* guaranteed to land — every read below
    # therefore goes through `_resolved`, never `ss[...]`, or a swallowed write
    # would surface as a KeyError that takes the whole app down.
    defaults = {
        "global_canvas_width": canvas_width,
        "global_canvas_height": canvas_height,
        **SETUP_DEFAULTS,
        **_FIGURE_TEXT_DEFAULTS,
    }

    def _resolved(key):
        return ss.get(key, defaults[key])

    for key, default in defaults.items():
        _pin(key, default)
    # Derived from the two above it, so it is pinned after them.
    _pin(
        "global_display_dpi",
        round(
            float(_resolved("global_canvas_width"))
            / (float(_resolved("global_monitor_width_mm")) / 25.4),
            2,
        ),
    )
    # Point-specified stimulus typography converts to px through the DPI above.
    # The rendering path recomputes this from its own widget values (which is
    # what makes an edit apply the same run); this keeps the non-rendering
    # callers on the same number.
    if not _resolved("global_scale_text_to_boxes") and _resolved(
        "global_use_stimulus_font_pt"
    ):
        ss["global_base_font_size"] = font_size_px(
            float(_resolved("global_stimulus_font_pt")),
            "pt",
            font_dpi(data_choice),
        )
    return (
        int(_resolved("global_canvas_width")),
        int(_resolved("global_canvas_height")),
        int(_resolved("global_base_font_size")),
        str(_resolved("global_font_family")),
        float(_resolved("global_line_spacing")),
        bool(_resolved("global_scale_text_to_boxes")),
    )


def font_dpi(data_choice: str | None = None) -> float | None:
    """The DPI a point size converts through on the figure.

    The dataset's — or ``None`` when its Recording setup has no physical size,
    where a point size is read as pixels, exactly as that screen reads it: a
    DPI derived from the default monitor width would be a guess."""
    snapshot = active_setup_snapshot(data_choice)
    if snapshot is not None and snapshot.geometry_provenance is Provenance.SKIPPED:
        return None
    return float(st.session_state.get("global_display_dpi", 96.0))


#: The Font row's two shadows of `global_font_family` (the choice, and the
#: typed font of *Other font…*), derived every run (`controls.shadow_widget_key`,
#: safe inside a popover). The flag keeps *Other font…* chosen while its box is
#: still to be filled in; the font they were derived from tells a pick here
#: from a change made elsewhere (a link, a settings file, a dataset's own
#: font).
_FONT_CHOICE_KEY = "rail_font_choice"
_FONT_OTHER_KEY = "rail_font_other"
_FONT_OTHER_OPEN_KEY = "_rail_font_other_open"
_FONT_SEEDED_FROM_KEY = "_rail_font_seeded_from"


def _apply_font_choice(widget_key: str) -> None:
    """A font picked in the list becomes the text's font; *Other font…* waits for
    the font to be typed in the box beside it."""
    if _shadow_key_missing(widget_key):
        return
    choice = st.session_state[widget_key]
    st.session_state[_FONT_OTHER_OPEN_KEY] = choice == OTHER_FONT
    if choice != OTHER_FONT:
        st.session_state["global_font_family"] = font_choice_css(choice)


def _apply_font_other(widget_key: str) -> None:
    """A font typed under *Other font…*: a name (drawn with a monospace fallback)
    or a whole CSS font stack."""
    if _shadow_key_missing(widget_key):
        return
    st.session_state["global_font_family"] = stimulus_font_css(
        st.session_state[widget_key]
    )


def _font_rows(choice_host, other_host, *, disabled: bool, **kwargs) -> str:
    """The font list and the box for *Other font…*, over `global_font_family`.

    The list is the Recording setup's (`experimental_setup.FONT_CHOICES`), so
    the dataset's font and the figure's are picked from the same names. The box
    is greyed, not hidden, unless *Other font…* is chosen. Returns the font drawn.
    """
    ss = st.session_state
    css = str(ss.get("global_font_family") or FONT_FAMILY)
    if ss.get(_FONT_SEEDED_FROM_KEY) != css:
        ss[_FONT_OTHER_OPEN_KEY] = False
        ss[_FONT_SEEDED_FROM_KEY] = css
    choice = OTHER_FONT if ss.get(_FONT_OTHER_OPEN_KEY) else font_choice(css)
    # Each takes its value as its own default (`shadow_widget_key`'s
    # ``seed=False``), so it mounts right inside a popover that was closed.
    choice_key = shadow_widget_key(_FONT_CHOICE_KEY, choice, seed=False)
    other_text = font_other_text(css) if choice == OTHER_FONT else ""
    other_key = shadow_widget_key(_FONT_OTHER_KEY, other_text, seed=False)
    choice_host.selectbox(
        "Text font",
        FONT_CHOICES,
        index=list(FONT_CHOICES).index(choice),
        key=choice_key,
        on_change=_apply_font_choice,
        args=(choice_key,),
        disabled=disabled,
        **kwargs,
    )
    other_host.text_input(
        "Other font",
        value=other_text,
        key=other_key,
        on_change=_apply_font_other,
        args=(other_key,),
        placeholder="Font name or CSS stack",
        disabled=disabled or choice != OTHER_FONT,
        **kwargs,
    )
    return css


#: The help both forms give the line spacing.
_LINE_SPACING_HELP = (
    "The distance between lines, in font sizes. The font size is that distance "
    "÷ this value (3 leaves a blank line above and below)."
)


def _rail_text_rows(
    host,
    *,
    seeded: tuple[Any, ...],
    font_dpi: float | None,
    words_filtered: pd.DataFrame,
    font_css,
    disabled: bool,
    section: str | None,
) -> tuple[int, str, float, bool]:
    """The rail's typography rows, under 📄 Stimulus → *Text*.

    Four captioned rows (`Form.sub`):

    * *Fit* — **Fit to word boxes** and the line spacing it divides the
      distance between lines by (greyed while it is off);
    * *Size* — the unit (px / pt) and the size. While the text is fitted to the
      boxes the size is the axis, legend and fallback text's, in px, so the unit
      greys; otherwise it is the reading text's, and a size in points is
      converted with the dataset's DPI (px = pt × DPI ÷ 72), or read as pixels
      when the dataset's Recording setup has no physical size;
    * *Font* — the font, from the Recording setup's list, and a box for any
      other font (greyed unless *Other font…* is chosen);
    * *Color* — the colour of the reading text.

    The words, fonts, units and ranges are the Recording setup's (🗂️ Data
    → ✏️ Edit dataset), which sets the dataset's own typography; these rows
    start from it and change only how the figure draws it.

    ``disabled`` greys the word-only controls. The base font still applies to the figure.
    Returns ``(base_font_size, font_family, line_spacing, scale_text_to_boxes)``.
    """
    off_reason = (
        f"{ICONS['warning']} **Text** is off. Turn it on to change this. Your "
        "settings are kept while it is off."
        if disabled
        else ""
    )

    def tip(text: str) -> str:
        return f"{off_reason}\n\n{text}" if off_reason else text

    form = _form()
    with host:
        fit = form.sub(
            "Fit",
            tip(
                "**Fit to word boxes**: size the text from the word boxes. "
                "Spacing: "
                + _LINE_SPACING_HELP[0].lower()
                + _LINE_SPACING_HELP[1:]
                + " Off: the size below."
            ),
            section=section,
            section_help="How the reading text is drawn. It starts from the "
            "dataset's Recording setup. Changes here affect only this figure.",
        )
        fit_col, spacing_cap_col, spacing_col = _split(fit, 0.55, 0.2, 0.25)
        scale_text_to_boxes = edit_model(
            fit_col.checkbox,
            "Fit to word boxes",
            key="global_scale_text_to_boxes",
            disabled=disabled,
        )
        row_label(spacing_cap_col, "Spacing", muted=True)
        line_spacing = edit_model(
            spacing_col.number_input,
            "Line spacing",
            min_value=1.0,
            max_value=10.0,
            step=0.5,
            key="global_line_spacing",
            disabled=disabled or not scale_text_to_boxes,
            label_visibility="collapsed",
        )

        size = form.sub(
            "Size",
            "Fitted: the size of the axis and legend text. Not fitted: the "
            "reading text's too, in px or pt (px = pt × DPI ÷ 72). Without a "
            "monitor width in the Recording setup, pt is read as px.",
        )
        unit_col, size_col, note_col = _split(size, 0.36, 0.34, 0.3)
        edit_model(
            unit_col.segmented_control,
            "Font unit",
            options=[False, True],
            format_func=lambda use_pt: "pt" if use_pt else "px",
            key="global_use_stimulus_font_pt",
            disabled=scale_text_to_boxes,
            label_visibility="collapsed",
        )
        if not scale_text_to_boxes and st.session_state["global_use_stimulus_font_pt"]:
            stimulus_font_pt = edit_model(
                size_col.number_input,
                "Font size (pt)",
                min_value=FONT_PT_RANGE[0],
                max_value=FONT_PT_RANGE[1],
                step=0.5,
                key="global_stimulus_font_pt",
                label_visibility="collapsed",
            )
            st.session_state["global_base_font_size"] = font_size_px(
                stimulus_font_pt, "pt", font_dpi
            )
            base_font_size = int(st.session_state["global_base_font_size"])
            row_label(note_col, f"= {base_font_size} px", muted=True)
        else:
            base_font_size = edit_model(
                size_col.number_input,
                "Plot font size (px)" if scale_text_to_boxes else "Font size (px)",
                min_value=FONT_PX_RANGE[0],
                max_value=FONT_PX_RANGE[1],
                step=1,
                key="global_base_font_size",
                label_visibility="collapsed",
            )

        font = form.sub(
            "Font",
            "The reading text's font, from the Recording setup's list. A "
            "listed font that isn't installed falls back to its family. "
            "**Multilingual (Noto Sans)** covers CJK, Hebrew and Arabic. "
            "**Other font…** takes a font name or a CSS font stack.",
        )
        family_col, other_col = _split(font, 0.62, 0.38)
        font_family = _font_rows(
            family_col, other_col, disabled=False, label_visibility="collapsed"
        )

        edit_model(
            st.color_picker,
            "Text color",
            key="global_text_color",
            disabled=disabled,
        )

        if "right_to_left" in words_filtered and words_filtered["right_to_left"].any():
            st.caption(
                "↔ Right-to-left script detected. The browser lays out the labels."
            )
        hint = _stimulus_font_install_hint(font_css)
        if hint is not None:
            font_name, font_url = hint
            get_it = (
                f"[download]({font_url}) and install it" if font_url else "install it"
            )
            st.caption(
                f"{ICONS['info']} This corpus was rendered in **{font_name}**, "
                "which isn't bundled. To make the overlaid text match the "
                f"stimulus image, {get_it}, then "
                "reload. Without it, labels can drift, especially URLs and Latin "
                "text. Or turn on the stimulus **Image** to see the original text."
            )
    line_spacing_value = (
        float(line_spacing)
        if line_spacing is not None
        else float(st.session_state.get("global_line_spacing", seeded[4]))
    )
    return (
        int(base_font_size),
        str(font_family),
        line_spacing_value,
        bool(scale_text_to_boxes),
    )


def render_canvas_controls(
    words_filtered: pd.DataFrame,
    fixations_filtered: pd.DataFrame,
    data_choice: str | None = None,
    slot=None,
    text_host=None,
    render_text: bool = True,
    text_disabled: bool = False,
    text_section: str | None = None,
) -> tuple[int, int, int, str, float, bool]:
    """Render the Scanpath rail's typography rows and resolve the canvas.

    ``seed_canvas_state`` resolves geometry for every caller from the dataset's
    Recording setup. Its monitor dimensions and viewing distance feed the
    saccade amplitude and stimulus font conversions, including for shared plots.

    Scanpath places the typography in ``text_host`` under Stimulus → Text and
    uses ``text_disabled`` when the layer is off. Corpus Analysis places both
    the background and typography in its figure-style panel (``slot``), where
    ``text_section`` supplies a heading for the typography controls.

    Returns:
        Tuple of (canvas_width, canvas_height, base_font_size, font_family,
        line_spacing, scale_text_to_boxes).
    """
    seeded = seed_canvas_state(words_filtered, fixations_filtered, data_choice)
    canvas_width, canvas_height = int(seeded[0]), int(seeded[1])

    # Text can be switched off while the caller still needs the resolved
    # canvas; it then has no text container, so return before the typography
    # rows. Do not move them into the Figure popover as a fallback: they belong
    # to Stimulus → Text, and the typography model keeps its values while hidden.
    if not render_text:
        return (
            canvas_width,
            canvas_height,
            int(seeded[2]),
            str(seeded[3]),
            float(seeded[4]),
            bool(seeded[5]),
        )

    _, font_css = _dataset_font(words_filtered)
    if text_host is None:
        text_host = slot if slot is not None else st.container()
        # Corpus Analysis groups all figure styling in this panel.
        # Scanpath draws this control in Figure → Screen & framing.
        render_plot_background(text_host)
    # The DPI is read only while a point size is drawn (its widgets' values
    # are already this run's): the default rerun asks nothing of the setup.
    ss = st.session_state
    points = not ss.get("global_scale_text_to_boxes", True) and ss.get(
        "global_use_stimulus_font_pt"
    )
    base_font_size, font_family, line_spacing, scale_text_to_boxes = _rail_text_rows(
        text_host,
        seeded=seeded,
        font_dpi=font_dpi(data_choice) if points else None,
        words_filtered=words_filtered,
        font_css=font_css,
        disabled=text_disabled,
        section=text_section,
    )
    return (
        canvas_width,
        canvas_height,
        int(base_font_size),
        font_family,
        float(line_spacing),
        bool(scale_text_to_boxes),
    )


# -----------------------------------------------------------------------------
# The authoring editor, preprocessing, and per-source state
# -----------------------------------------------------------------------------


def _render_example_reading_starter(source: str) -> None:
    """Pick an Example study reading to draw on: its passage, laid out as the
    reader saw it, with their fixations."""
    from scanpath_studio.authoring import example_readings

    readings = {
        reading_key(participant, trial): f"{trial} [{participant}]"
        for participant, trial in example_readings()
    }
    key = f"author_example_reading_{source}"
    st.session_state.setdefault(key, next(iter(readings)))
    row = st.container(horizontal=True, vertical_alignment="bottom")
    row.selectbox(
        "Reading",
        list(readings),
        format_func=readings.__getitem__,
        key=key,
    )
    row.button(
        "Use this reading",
        key=f"author_use_example_reading_{source}",
        on_click=_start_author_from_example,
        args=(source,),
        help="Replace the text and the fixations with this reading's passage. "
        "Undo brings your draft back.",
    )


def _render_authoring_source() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Standalone editor whose result joins the ordinary plot/export pipeline."""
    from scanpath_studio.authoring import (
        DEFAULT_LAYOUT,
        apply_authoring_event,
        authored_fixations,
        authoring_json,
        canvas_size,
        default_events,
        draft_filename,
        event_problems,
        layout_problems,
        layout_text,
        parse_authoring_document,
        reconcile_event_table,
        sample_draft,
        stale_target_words,
        unresolved_targets,
        unusable_event_rows,
    )
    from scanpath_studio.authoring_component import render_authoring_canvas

    source = st.session_state.get("data_source_choice", AUTHOR_CHOICE)
    drafts = st.session_state.setdefault("_manual_scanpath_drafts", {})
    previous = st.session_state.get("_author_editor_source")
    if previous != source:
        saved = _stored_authoring(source)
        draft = drafts.get(source)
        saved_base = st.session_state.setdefault("_author_saved_base", {})
        reload_saved = saved and (draft is None or saved_base.get(source) != saved)
        if reload_saved:
            saved_base[source] = saved
            restored = parse_authoring_document(saved)
            draft = (restored.text, restored.layout, restored.events)
            drafts[source] = draft
            st.session_state.setdefault("_author_history", {}).pop(source, None)
        elif draft is None and source in MANUAL_SAMPLE_CHOICES:
            draft = sample_draft(source)
        elif draft is None:
            draft = ("", dict(DEFAULT_LAYOUT), default_events(pd.DataFrame()))
        flags = (
            {}
            if reload_saved
            else st.session_state.get("_author_draft_flags", {}).get(source)
        )
        _load_author_draft(source, draft, flags)
        st.session_state.pop("_author_upload_error", None)
        st.session_state["_author_editor_source"] = source
    named = bool(_stored_authoring(source))
    display_name = dataset_display_name(source)
    header = st.container(horizontal=True, vertical_alignment="center")
    title = "Draw a scanpath"
    if named or source in MANUAL_SAMPLE_CHOICES:
        title = f"Edit {display_name}"
    header.subheader(f"{ICONS['author']} {title}")
    header.button(
        "Cancel" if named else "Back",
        key="cancel_authoring",
        on_click=_cancel_authoring,
        help="Return to the scanpath. This draft stays in the session."
        if not named
        else "Discard edits to this drawing.",
    )
    with st.expander("Load a saved draft"):
        st.file_uploader(
            "Draft file (JSON)",
            type=["json"],
            key=f"author_restore_upload_{source}",
            max_upload_size=upload_limit_mb(),
            on_change=_upload_author_draft,
            args=(source,),
        )
    with st.expander("Start from an Example study reading"):
        _render_example_reading_starter(source)
    if error := st.session_state.get("_author_upload_error"):
        st.error(f"Couldn't restore this file: {error}")
    st.session_state.setdefault("author_text", "")
    editor = ModelMenu(
        owner=partial(
            dataset_owner, "_author_editor_source", "_author_events_editor_revision"
        )
    )
    text = editor.draw(
        st.text_area,
        "Stimulus text",
        key="author_text",
        placeholder="Type or paste the passage you want to draw on.",
        height=100,
    )
    layout = {**DEFAULT_LAYOUT, **st.session_state.get("_author_layout", {})}
    st.session_state.setdefault(
        "author_right_to_left", bool(layout.get("right_to_left"))
    )
    layout["right_to_left"] = int(
        editor.draw(
            st.checkbox,
            "Right-to-left text",
            key="author_right_to_left",
            help="Lay words out from right to left. Existing X/Y coordinates stay where you placed them.",
        )
    )
    st.session_state["_author_layout"] = layout
    words = layout_text(text, **layout)
    tools = st.container(horizontal=True, vertical_alignment="center")
    tools.button(
        "Reset to one fixation per word",
        key=f"author_reset_fixations_{source}",
        disabled=words.empty,
        on_click=_reset_author_fixations,
        args=(source, words),
        help="Place one 220 ms fixation at the center of each word.",
    )
    with st.expander("Word boxes", expanded=False):
        if words.empty:
            st.info(
                "Enter stimulus text to create word boxes. An empty canvas also works."
            )
        else:
            line_count = int(words["line_idx"].max()) + 1
            st.caption(
                f"{plural(len(words), 'word')} across {plural(line_count, 'line')}. "
                "Words are numbered from 1, lines from 0. Blank lines are kept."
            )
            st.dataframe(
                words[["text", "word_id", "line_idx", "x", "y", "width", "height"]],
                hide_index=True,
                width="stretch",
                column_config={
                    "text": "Word",
                    "word_id": "Word number",
                    "line_idx": "Line",
                    "x": "X (px)",
                    "y": "Y (px)",
                    "width": "Width (px)",
                    "height": "Height (px)",
                },
            )
    for problem in layout_problems(
        words, canvas_width=layout["canvas_width"], margin=layout["margin"]
    ):
        st.warning(problem)

    events_text = st.session_state.get("_author_text_for_events")
    if events_text is None:
        # A fresh editor: one fixation per word to start from.
        st.session_state.setdefault("_authored_events_frame", default_events(words))
        st.session_state.setdefault("_author_events_editor_revision", 0)
        st.session_state["_author_text_for_events"] = text
    elif events_text != text:
        # Editing the text keeps every authored fixation — id, X/Y, order and
        # duration. Only a target word can go out of date, and that is flagged
        # below rather than regenerated. The current table is the base for the
        # flag: `_authored_events_frame` lags behind the table's own edits.
        previous_draft = drafts.get(source)
        current = previous_draft[2] if previous_draft else None
        stale = st.session_state.setdefault(_AUTHOR_STALE_TARGETS_KEY, {}).setdefault(
            source, {}
        )
        found = stale_target_words(layout_text(events_text, **layout), words, current)
        # An entry already flagged keeps the word it named first, so undoing
        # the edit (or fixing it in two steps) resolves it.
        for fixation_id, entry in found.items():
            stale.setdefault(fixation_id, entry)
        st.session_state["_author_text_for_events"] = text
    seed = st.session_state.get("_authored_events_frame", default_events(words))
    last_word = int(words["word_id"].max()) if not words.empty else 1
    canvas_panel = st.container()
    fixation_table = st.expander("Fixation table", expanded=False)
    fixation_table.caption(
        "One row per fixation. **Fixation id** stays fixed, and **Order** sets "
        "the reading sequence. X/Y place the marker in screen pixels. **Target "
        f"word** (1–{last_word}) is optional and separate from X/Y. A row with "
        "blank X/Y is placed at its target word's center."
    )
    # The editor's own key holds the edits as a delta against `seed`, so
    # `seed` must stay the STABLE base — it is reseeded only when the stimulus
    # text changes or a file is restored. Writing the returned frame back into it
    # applies that delta twice, and after a row deletion leaves a gapped index,
    # which `num_rows="dynamic"` cannot add rows to: from there edits land on the
    # wrong rows and rows disappear. Read the edits from the return value only.
    editor_revision = int(st.session_state.get("_author_events_editor_revision", 0))
    events = fixation_table.data_editor(
        seed,
        key=f"author_events_editor_{editor_revision}",
        num_rows="dynamic",
        hide_index=True,
        column_config={
            "fixation_id": st.column_config.NumberColumn(
                "Fixation id",
                disabled=True,
                help="The fixation's fixed number, shared by the canvas and this table.",
            ),
            "order_in_trial": st.column_config.NumberColumn(
                "Order",
                min_value=1,
                step=1,
                help="Reading order. Each fixation needs a unique whole number.",
            ),
            "word_id": st.column_config.NumberColumn(
                "Target word (optional)",
                min_value=1,
                max_value=last_word,
                step=1,
                help=(
                    "Optional: the word this fixation belongs to, counting from 1. "
                    "It does not move the marker."
                ),
            ),
            "x": st.column_config.NumberColumn(
                "X (px)",
                help="Horizontal screen coordinate; independent of target word.",
            ),
            "y": st.column_config.NumberColumn(
                "Y (px)", help="Vertical screen coordinate; independent of target word."
            ),
            "duration_ms": st.column_config.NumberColumn(
                "Duration (ms)",
                min_value=1,
                help="How long the fixation lasts. It also sets the marker size.",
            ),
        },
        width="stretch",
    )
    selected = st.session_state.get("_author_selected_fixation")
    try:
        effective_events, selected = reconcile_event_table(events, selected)
    except ValueError as exc:
        st.error(
            f"Fix the Fixation table before these edits can be drawn or saved: {exc}"
        )
        effective_events, selected = reconcile_event_table(seed, selected)
        events_valid = False
    else:
        events_valid = True
    st.session_state["_author_selected_fixation"] = selected

    for problem in event_problems(words, events):
        if not problem.startswith(("Fixation id", "Order")):
            st.warning(problem)
    dropped = unusable_event_rows(words, events)
    if dropped:
        st.caption(
            "Rows with no X/Y and no valid target word aren't drawn. They block "
            "**Save dataset**."
        )
    stale_entries = st.session_state.get(_AUTHOR_STALE_TARGETS_KEY, {}).get(source, {})
    stale = unresolved_targets(stale_entries, words, effective_events)
    if stale_entries and len(stale) < len(stale_entries):
        # Resolved ones (target changed, fixation deleted, text put back) go.
        st.session_state[_AUTHOR_STALE_TARGETS_KEY][source] = {
            fixation_id: stale_entries[fixation_id] for fixation_id in stale
        }
    if stale:
        listed = ", ".join(
            f"fixation {fixation_id} → word {word_id}"
            for fixation_id, word_id in sorted(stale.items())[:8]
        )
        more = f" (+{len(stale) - 8} more)" if len(stale) > 8 else ""
        st.warning(
            f"The text edit changed or removed the target word of "
            f"{len(stale)} {'fixation' if len(stale) == 1 else 'fixations'}: "
            f"{listed}{more}. Their position, timing and order are unchanged. "
            "Set each **Target word** in the Fixation table, or clear them.",
            icon=ICONS["warning"],
        )
        if st.button("Clear those target words", key=f"author_clear_stale_{source}"):
            cleared = effective_events.copy()
            mask = cleared["fixation_id"].map(int).isin(stale)
            cleared["word_id"] = cleared["word_id"].astype(object)
            cleared.loc[mask, "word_id"] = None
            st.session_state["_authored_events_frame"] = cleared
            st.session_state["_author_events_editor_revision"] = editor_revision + 1
            st.session_state[_AUTHOR_STALE_TARGETS_KEY].pop(source, None)
            st.rerun()

    fixations = authored_fixations(words, effective_events)
    _, canvas_height = canvas_size(words, layout)
    with canvas_panel:
        canvas_event = render_authoring_canvas(
            words,
            fixations,
            canvas_width=layout["canvas_width"],
            canvas_height=canvas_height,
            selected_fixation_id=selected,
            revision=editor_revision,
            editable=events_valid,
            source=source,
            right_to_left=bool(layout["right_to_left"]),
        )
    if canvas_event:
        try:
            updated, selected = apply_authoring_event(
                effective_events,
                canvas_event,
                selected_fixation_id=selected,
            )
        except ValueError as exc:
            st.error(f"That canvas edit couldn't be applied: {exc}")
        else:
            st.session_state["_authored_events_frame"] = updated
            st.session_state["_author_selected_fixation"] = selected
            # A data editor's browser delta is keyed against the frame it first
            # mounted with. Give canvas-authored data a fresh key so the visible
            # table mounts from the new coordinates instead of retaining its old
            # client-side base (the same invariant as the table's stable
            # `seed` above, in the other direction).
            st.session_state["_author_events_editor_revision"] = editor_revision + 1
            st.rerun()

    name_key = f"author_dataset_name_{source}"
    requested_name = ModelMenu(
        owner=partial(dataset_owner, "_author_editor_source")
    ).draw(
        st.text_input,
        "Name for a copy" if named else "Dataset name",
        value=f"{display_name} (copy)"
        if named
        else f"{display_name} (edited)"
        if source in MANUAL_SAMPLE_CHOICES
        else "My saved scanpath",
        key=name_key,
        required=True,
        max_chars=DATASET_NAME_MAX_CHARS,
        on_change="ignore",
    )
    draft = (text, dict(layout), effective_events.copy())
    last = drafts.get(source)
    undo, redo = st.session_state.setdefault("_author_history", {}).setdefault(
        source, ([], [])
    )
    if events_valid:
        if last is not None and (last[:2] != draft[:2] or not last[2].equals(draft[2])):
            undo.append(
                (last, st.session_state.get("_author_draft_flags", {}).get(source, {}))
            )
            del undo[:-30]
            redo.clear()
        drafts[source] = draft
        st.session_state.setdefault("_author_draft_flags", {})[source] = dict(
            st.session_state.get(_AUTHOR_STALE_TARGETS_KEY, {}).get(source, {})
        )
    can_save = events_valid and not fixations.empty and not dropped
    actions = st.container(horizontal=True, vertical_alignment="center")
    save = actions.button(
        "Save changes" if named else "Save dataset",
        icon=ICONS["save"],
        key=f"save_authored_dataset_{source}_{editor_revision}",
        type="primary",
        disabled=not can_save,
    )
    as_copy = named and actions.button(
        "Save as copy",
        key=f"copy_authored_dataset_{source}_{editor_revision}",
        disabled=not can_save,
    )
    document = authoring_json(text, effective_events, layout=layout)
    if can_save and (save or as_copy):
        setup = SetupSnapshot.from_dict(
            st.session_state.get("_datasets", {}).get(source, {}).get("setup") or {},
            fallback=SetupSnapshot(),
        )
        setup = replace(
            setup,
            canvas_width=layout["canvas_width"],
            canvas_height=canvas_height,
            screen_provenance=Provenance.MEASURED,
        )
        _save_authored_dataset(
            requested_name,
            {
                "words": words,
                "fixations": fixations,
                "raw_gaze": pd.DataFrame(),
                "authoring": document,
                "setup": setup.to_dict(),
            },
            as_copy=as_copy,
        )
        st.rerun()
    actions.download_button(
        "Download draft (JSON)",
        data=document,
        file_name=draft_filename(display_name) if named else AUTHORING_FILE_NAME,
        mime="application/json",
        icon=ICONS["download"],
        key=f"author_download_{source}",
        on_click="ignore",
        disabled=not events_valid,
        help=(
            "The editable draft: text, layout, and every fixation with its id, "
            "position, order and duration. Load it again with **Load a saved "
            "draft**, or in a script with `load_authored_scanpath`."
        ),
    )
    tools.button(
        "Undo",
        icon=ICONS["undo"],
        disabled=not undo,
        on_click=_step_author_history,
        args=(source,),
    )
    tools.button(
        "Redo", disabled=not redo, on_click=_step_author_history, args=(source, True)
    )
    return words, fixations


#: A link or saved config can seed these preprocessing settings before the controls mount.
#: Keep in sync with the fallbacks in `url_state._restore_plot_config` and
#: `tabs._build_studio_config`.
_PREPROC_DEFAULTS: dict[str, Any] = {
    "global_preproc_enabled": False,
    "global_preproc_short_policy": "Off",
    "global_preproc_short_threshold_ms": 80.0,
    "global_preproc_merge_distance_chars": 1.0,
    "global_preproc_blink_adjacent": True,
}

#: What `_preprocessing_settings` answers while the feature is hidden:
#: the shape every caller expects, with the pipeline off. Mirrors
#: ``_PREPROC_DEFAULTS`` in values, but keyed the way the settings dict is.
_PREPROC_SETTINGS_OFF = {
    "enabled": False,
    "short_policy": "Off",
    "short_threshold_ms": 80.0,
    "merge_distance_chars": 1.0,
    "discard_blink_adjacent": True,
}


def _preprocessing_settings(host=None) -> dict[str, Any]:
    """Render the preprocessing controls and return their cache-key-safe settings.

    ``host`` is the 🧹 Preprocessing section of the Data page. Renders
    bare into it — the section heading is the page's, written into the slot above
    these widgets by ``main``.

    It belongs on the page rather than in the Scanpath rail because
    ``app._preprocessing_settings`` reshapes the frames
    *every* view reads, including Corpus Analysis, which has no rail: a
    dataset-wide control must not be unreachable from one of the views it
    changes.

    While the feature is held back (``constants.preprocessing_enabled``, the
    ``SCANPATH_EXPERIMENTAL`` gate), nothing renders
    and the returned settings are the "off" ones — whatever session state holds.
    A saved config or share link from a build that *did* show the panel carries
    `global_preproc_*` values, and honouring them would run a pipeline with no
    control anywhere to see it, undo it, or explain the changed numbers. They are
    ignored rather than cleared, so re-enabling the panel finds them intact.
    """
    if not preprocessing_enabled():
        return dict(_PREPROC_SETTINGS_OFF)
    apply_pending_preprocessing()
    for key, default in _PREPROC_DEFAULTS.items():
        st.session_state.setdefault(key, default)
    with host if host is not None else st.container():
        enabled = edit_model(
            st.toggle,
            "Enable preprocessing",
            key="global_preproc_enabled",
            help="Off by default. Excluded rows stay in the data, marked with "
            "the reason.",
        )
        policy = edit_model(
            st.selectbox,
            "Short fixations",
            options=["Off", "Merge", "Merge then discard", "Discard"],
            key="global_preproc_short_policy",
            disabled=not enabled,
        )
        threshold = edit_model(
            st.number_input,
            "Short-fixation threshold (ms)",
            min_value=1.0,
            max_value=500.0,
            key="global_preproc_short_threshold_ms",
            disabled=not enabled or policy == "Off",
        )
        distance = edit_model(
            st.number_input,
            "Merge distance (characters)",
            min_value=0.25,
            max_value=10.0,
            step=0.25,
            key="global_preproc_merge_distance_chars",
            disabled=not enabled or "Merge" not in policy,
        )
        blink = edit_model(
            st.toggle,
            "Exclude blink-adjacent fixations",
            key="global_preproc_blink_adjacent",
            disabled=not enabled,
        )
        if st.button("Recompute preprocessing", disabled=not enabled):
            st.cache_data.clear()
        return {
            "enabled": enabled,
            "short_policy": policy,
            "short_threshold_ms": threshold,
            "merge_distance_chars": distance,
            "discard_blink_adjacent": blink,
        }


def _activate_data_source(data_choice: str, *, preproc_host=None) -> dict[str, Any]:
    """Reset source-scoped state and return the active preprocessing settings.

    ``preproc_host`` is the 🧹 Preprocessing section of the Data page.
    """
    st.session_state["_active_data_source"] = data_choice
    if st.session_state.get(_AUTHOR_EDITING_KEY) != data_choice:
        st.session_state.pop(_AUTHOR_EDITING_KEY, None)
    if not _authoring_editor_open(data_choice):
        st.session_state.pop("_author_editor_source", None)
    preprocessing = _preprocessing_settings(preproc_host)
    if st.session_state.get("_share_selection_source") != data_choice:
        st.session_state.pop("_share_selection", None)
        st.session_state["_share_selection_source"] = data_choice

    # The trial-filter stash is keyed per *corpus*: a filter narrowed to a value
    # only one corpus has (a text id, a reader) must not ride into the next one,
    # where no trial can satisfy it and nothing says why the pool went empty.
    # `public_dataset_choice` alone is enough for that: every corpus is its own
    # registry entry.
    source_key = (data_choice, st.session_state.get("public_dataset_choice"))
    if st.session_state.get("_filters_for") == source_key:
        return preprocessing

    previous = st.session_state.get("_filters_for")
    stash = st.session_state.setdefault("_filter_stash", {})
    if previous is not None:
        stash[previous] = dict(st.session_state.get("_trial_filters_raw", {}))
    stale_keys = [
        key
        for key in st.session_state
        if isinstance(key, str) and key.startswith("filter_")
    ]
    for key in stale_keys:
        del st.session_state[key]
    st.session_state.pop("_trial_filters", None)
    restored = stash.get(source_key)
    st.session_state["_trial_filters_raw"] = dict(restored) if restored else {}
    st.session_state["_filters_for"] = source_key
    return preprocessing


def forget_source_state(session, token: str) -> None:
    """Drop what this module keeps for the dataset ``token`` once it is removed.

    Its stashed trial filters, the marker that its filters are the live ones
    (left in place, the next switch would stash them under ``token`` again),
    its *Loaded* status and the share selection resolved on it. A dataset that
    later takes the same token, as the wizard's next "Dataset 1" does, starts
    without them.
    """
    stash = session.get("_filter_stash") or {}
    if any(key[0] == token for key in stash):
        session["_filter_stash"] = {k: v for k, v in stash.items() if k[0] != token}
    if (session.get("_filters_for") or (None,))[0] == token:
        session.pop("_filters_for", None)
    loaded = session.get(LOADED_THIS_SESSION_KEY)
    if loaded and token in loaded:
        session[LOADED_THIS_SESSION_KEY] = set(loaded) - {token}
    if session.get("_share_selection_source") == token:
        session.pop("_share_selection", None)
        session.pop("_share_selection_source", None)
    if session.get(LAST_LOADED_SOURCE_KEY) == token:
        session.pop(LAST_LOADED_SOURCE_KEY, None)


#: The last dataset a run left on screen — where Cancel goes back to
#: (`_remember_open_dataset`). Not the wizard's `_prev_source`, which only
#: records where leaving the add-dataset wizard returns to.
LAST_LOADED_SOURCE_KEY = "_sps_last_loaded_source"
#: Every dataset this session has had on screen — the table's *Loaded* status.
#: Session-only on purpose: the remembered counts outlive a restart, the
#: loaders' caches do not.
LOADED_THIS_SESSION_KEY = "_sps_loaded_this_session"
#: The dataset task this session's pipeline is running, set when the
#: card opens and cleared when it ends; found still set by the next run, it
#: means that run was abandoned mid-load.
DATASET_TASK_KEY = "_sps_dataset_task"
#: Set by Cancel on the dataset card, read once by the next run's notice.
CANCELLED_LOAD_KEY = "_sps_cancelled_load"


def _dataset_cancel(token: str, task_key: tuple[Any, ...]) -> loading.Cancel | None:
    """The dataset card's Cancel: only for a load the user started — cold, or
    by switching away from what was already on screen.

    The last dataset a run left on screen (`_remember_open_dataset`)
    is where Cancel goes back to, but a rerun of **that same dataset** (a filter
    change, a re-normalization, a slow step on ✏️ Edit dataset) must offer none
    at all — there is nothing the user asked to leave, and clicking it would
    abandon the dataset they are looking at. The Bundled demo is the fallback
    only when no dataset has been on screen yet this session, never back to
    `token` itself either way — or, where a fresh session opens with no
    dataset (`empty_start.opens_empty`), no dataset: Cancel closes the load.

    `back` must also be a dataset this run can actually open —
    `resolve_data_source` heals a stale/hidden/removed selection to
    `_default_source` (out of `_data_source_entries`, before this runs), so a
    button still reading "Back to <back>" could silently reopen something else.
    The last dataset on screen may be one the picker lists only while it is
    open (`_listed_only_while_selected`), which left the list as `token`
    replaced it: it can still be gone back to unless it was removed. Falls
    back to the demo when it is offered and isn't `token`, else no Cancel.
    """
    last = st.session_state.get(LAST_LOADED_SOURCE_KEY)
    if last == token:
        return None
    if not last and opens_empty():
        return loading.Cancel(
            "Cancel",
            _cancel_dataset_load,
            args=(task_key, token, dataset_display_name(token), NO_DATASET_CHOICE),
        )
    back = last or DEMO_CHOICE
    if back == token:
        return None
    entries = st.session_state.get("_data_source_entries") or ()
    if not (back in entries or (back == last and _reopenable(back))):
        if DEMO_CHOICE not in entries or DEMO_CHOICE == token:
            return None
        back = DEMO_CHOICE
    return loading.Cancel(
        f"Back to {md_literal(dataset_display_name(back))}",
        _cancel_dataset_load,
        args=(task_key, token, dataset_display_name(token), back),
    )


def _reopenable(token: str) -> bool:
    """Whether ``token`` is a dataset the picker lists only while it is open,
    and was not removed: opening it again lists it again."""
    hidden = st.session_state.get(HIDDEN_DATASETS_KEY) or ()
    return token in _listed_only_while_selected() and token not in hidden


def _cancel_dataset_load(
    task_key: tuple[Any, ...], token: str, name: str, back: str
) -> None:
    """Cancel on the dataset card — stop the load, reopen ``back``."""
    progress.cancel(task_key)
    st.session_state["_pending_source_choice"] = back
    st.session_state[CANCELLED_LOAD_KEY] = {"token": token, "name": name}


def _retry_load(token: str) -> None:
    st.session_state["_pending_source_choice"] = token


def _render_cancelled_load_notice(host) -> None:
    """The "Stopped loading X · Try again" banner, once, where the notices go.

    The note is popped as it is drawn, so any rerun clears it; the ✕ is that
    rerun on purpose, for a reader who wants it gone without doing anything
    else first.
    """
    note = st.session_state.pop(CANCELLED_LOAD_KEY, None)
    if not note:
        return
    row = host.container(
        key="sps_cancelled_notice",
        horizontal=True,
        vertical_alignment="center",
        gap="small",
    )
    # As wide as its words, so Try again sits beside them, not across the page.
    row.markdown(
        f"{ICONS['info']} Stopped loading **{md_literal(note['name'])}**.",
        width="content",
    )
    row.button(
        "Try again",
        key="sps_try_again",
        icon=ICONS["refresh"],
        on_click=_retry_load,
        args=(note["token"],),
    )
    row.space("stretch")
    row.button(
        spoken("Dismiss"),
        key="sps_cancelled_notice_close",
        icon=ICONS["close"],
        help="Dismiss",
        type="tertiary",
    )


#: ``"show"`` once the first upload lands on a deployment that keeps
#: nothing, ``"dismissed"`` once the user closes the reminder — which keeps it
#: down for the rest of the session, later uploads included. UI-only, so it is
#: not wire format and no link or saved file carries it.
BACKUP_REMINDER_KEY = "_sps_backup_reminder"

#: Where the docs list what to download, and from where, to keep your work.
BACKUP_GUIDE_URL = (
    f"{build_info().docs_url}guides/scanpath-visualization/#back-up-your-work"
)


def arm_backup_reminder() -> None:
    """Ask for the backup reminder after an upload, where nothing is saved.

    Called when the wizard's ✅ Add dataset stores a dataset. *Saved work*
    says the same thing under 🗂️ Data Management → Saved work, where a hosted user
    working in Scanpath may never look — so the first upload, the moment there
    is something to lose, says it in the notices strip on every view.
    """
    if st.session_state.get(BACKUP_REMINDER_KEY) == "dismissed":
        return
    if persistence_enabled(str(st.context.url or "")):
        return
    st.session_state[BACKUP_REMINDER_KEY] = "show"


def _dismiss_backup_reminder() -> None:
    st.session_state[BACKUP_REMINDER_KEY] = "dismissed"


def _render_backup_reminder(host, active_view: str) -> None:
    """The dismissible "nothing is saved here" reminder, in the notices."""
    if st.session_state.get(BACKUP_REMINDER_KEY) != "show":
        return
    box = host.container(key="sps_backup_reminder", border=True)
    box.markdown(
        f"{ICONS['warning']} **This server saves nothing.** Refreshing or "
        "closing the tab loses your datasets, annotations and designs. "
        f"[How to keep copies of your work ↗]({BACKUP_GUIDE_URL})"
    )
    row = box.container(horizontal=True, gap="small")
    if active_view != VIEW_DATA:
        row.button(
            "Go to Data Management",
            key="sps_backup_reminder_go",
            icon=ICONS["view_data"],
            on_click=_go_data,
        )
    row.button(
        "Dismiss",
        key="sps_backup_reminder_dismiss",
        icon=ICONS["close"],
        on_click=_dismiss_backup_reminder,
    )


def _open_dataset_card(
    page: loading.Page,
    data_choice: str,
    *,
    view: str,
    view_switched: bool,
    finalizing: bool,
) -> loading.Card | None:
    """This run's dataset card, or ``None`` when there is no load to wait on.

    A switch to ``view`` opens the task-less "Opening <view>" card at once,
    titled for the view and without steps, **only when no load was already in
    flight** (``in_flight`` below): the dataset is loaded already, so the
    skeleton is what answers the click, and each switch's task is its own
    (never joined by a load's task, nor joining one — nor a later switch to the
    same view, which must never join a stale one either). A view
    switch that instead lands on an in-flight load — the previous run's, or one
    a dataset pick in the same click just started — opens the ordinary dataset
    card instead (steps, Cancel, the explicit `task_key`, so it joins that
    load), revealed at once rather than task-less: a load's own progress and
    Cancel must never be hidden behind the view-switch skeleton. `DATASET_TASK_KEY`
    still names the dataset's either way — a view switch in the middle of a
    load is not "another dataset".

    **In flight** means a live, unfinished task still holds the key
    (`progress.running`), not just that the key is set: a run that ended by
    ``st.stop()``, an exception or ``st.rerun()`` mid-pipeline leaves
    `DATASET_TASK_KEY` behind with nothing computing it, and a view switch after
    that would otherwise show a load's card — steps, Cancel, revealed at once —
    for no load at all.

    A run that finds *another* dataset's task still marked running
    under `DATASET_TASK_KEY` was started by picking this one mid-load (directly,
    or via Cancel) — the user changed their mind, so the abandoned load is
    cancelled here, at its next checkpoint, instead of competing for the CPU.
    Checked before the early return below too: switching to Upload or Author
    mid-load cancels a load left running just the same, and that branch has no
    load of its own to name `DATASET_TASK_KEY` after, so it clears the key
    rather than replacing it.

    **The load card is gated** (``reveal_on_work``): it opens on every run, and
    a plain rerun — every build a cache hit — can outlast the delay on a big
    corpus, re-hashing the frames each hit hands back; shown, it would blank
    the view to the skeleton on every widget touch. So it shows only once one of
    its builds has reported, i.e. missed. ``reveal_now`` still shows it at once.

    **A rerun of the dataset on screen is an update:** "Updating <dataset>",
    with no Cancel, no "last load" hint and no duration recorded — a filter
    change's re-run is not how long the dataset takes to open.
    """
    if data_choice in (UPLOAD_CHOICE, NO_DATASET_CHOICE) or _authoring_editor_open(
        data_choice
    ):
        previous = st.session_state.pop(DATASET_TASK_KEY, None)
        if previous is not None:
            progress.cancel(tuple(previous))
        return None
    token = str(st.session_state.get("data_source_choice") or data_choice)
    session = loading.session_id()
    task_key = ("dataset", session, token)
    previous = st.session_state.get(DATASET_TASK_KEY)
    in_flight = previous is not None and progress.running(tuple(previous))
    if previous is not None and tuple(previous) != task_key:
        progress.cancel(tuple(previous))
    st.session_state[DATASET_TASK_KEY] = task_key
    if view_switched and not in_flight:
        return page.open_card(
            title=f"Opening {view_label(view)}",
            reveal_now=True,
        )
    stored = data_choice in st.session_state.get("_datasets", {})
    steps = (
        ("Building the trial list",)
        if stored
        else ("Reading files", "Mapping columns", "Building the trial list")
    )
    # The dataset already on screen, run again — a filter change on a
    # big corpus, a re-normalization — is an update, not a load: titled so, with
    # no "last load" hint and no duration of its own, since an update's time
    # must never stand in for how long the dataset took to open. (It offers no
    # Cancel either — `_dataset_cancel` applies the same test.) A dataset
    # just added is always a load: the wizard, not a dataset, was on screen.
    updating = not finalizing and st.session_state.get(LAST_LOADED_SOURCE_KEY) == token
    return page.open_card(
        title=f"{'Updating' if updating else 'Loading'} {dataset_display_name(token)}",
        steps=steps,
        cancel=_dataset_cancel(token, task_key),
        task_key=task_key,
        duration_key=None if updating else ("dataset", token),
        reveal_now=finalizing or view_switched,
        reveal_on_work=True,
    )


def _tab_open(tab: DeltaGenerator) -> bool:
    """Whether Data Management's ``tab`` is the one selected: a tab drawn
    with ``on_change`` says so, and `st.tabs` types its tabs as plain
    containers."""
    return bool(getattr(tab, "open", False))


def _render_without_dataset(
    view: DeltaGenerator | None,
    *,
    corpus: bool,
    current: DeltaGenerator | None,
    library: DeltaGenerator | None,
    library_open: bool,
) -> None:
    """The page while no dataset is open (`NO_DATASET_CHOICE`), or while the
    sample data is selected but not downloaded yet.

    The Scanpath and Corpus Analysis views keep their page in ``view`` — the
    dataset picker, and on Scanpath the trial row and the Plot controls rail —
    with **Open your recordings**, or the sample data's download, where the
    figure or the charts stand;
    Data Management's ``current`` says no dataset is open, and its ``library``
    lists every dataset to open. An editor left open has nothing to edit, so
    it closes.
    """
    if st.session_state.get(DATASET_EDITOR_OPEN_KEY):
        _close_dataset_editor()
    panel = render_open_recordings
    if _sample_data_missing(str(st.session_state.get("data_source_choice"))):
        _offer_sample_data()
        panel = _render_sample_download_panel
    if view is not None:
        with view:
            if corpus:
                _render_corpus_view_without_data(panel)
            else:
                # The rail's presets and palette compare these, which a
                # dataset's canvas seeds (`seed_canvas_state`) once one opens.
                for key, default in _FIGURE_TEXT_DEFAULTS.items():
                    _pin(key, default)
                render_scanpath_view_without_data(
                    data_source_renderer=render_data_source_picker,
                    figure_renderer=panel,
                )
    if current is not None:
        render_no_dataset_note(current)
    if library is not None:
        with library:
            render_dataset_table(active=None, visible=library_open)


def _remember_open_dataset(data_choice: str) -> None:
    """The dataset this run leaves on screen is where Cancel goes back to.

    Recorded on every path that leaves a dataset showing, not only a finished
    pipeline: the ✏️ Author editor (which opens no card), a dataset whose
    mapping still needs fixing, one whose filters left no trials — "Back to"
    must name the dataset you had open, not one further back. Never for the
    add-dataset wizard (``UPLOAD_CHOICE``), which shows no dataset and has its
    own way back (`_prev_source`). The value is the dataset card's own token.
    """
    if data_choice == UPLOAD_CHOICE:
        return
    token = str(st.session_state.get("data_source_choice") or data_choice)
    st.session_state[LAST_LOADED_SOURCE_KEY] = token
    st.session_state.setdefault(LOADED_THIS_SESSION_KEY, set()).add(token)


def _finish_dataset_card(card: loading.Card | None, data_choice: str) -> None:
    """The pipeline finished — every step ✓, the skeleton left up — and
    the dataset is on screen (`_remember_open_dataset`), card or none."""
    if card is not None:
        card.finish()
        card.close(keep=True)
        st.session_state.pop(DATASET_TASK_KEY, None)
    _remember_open_dataset(data_choice)


def main() -> None:
    """Main application entry point: one script run, inside a loading scope.

    ``loading.run_scope`` guarantees that no loading card's timer thread
    outlives the run that started it — whether the run ends normally, returns
    early, raises, or is abandoned by a click — and ends a run whose work was
    cancelled as a stopped one, which keeps the state of the widgets it never
    reached. The run itself is `_run_app`.
    """
    with (
        loading.run_scope(),
        widget_render("single_fix_range", "single_compare_fix_range"),
    ):
        _run_app()


#: The `frame_cache` slots the annotation filter keeps its copies of the pool in.
ANNOTATION_FILTER_SLOTS = (
    "annotation_filter_readings",
    "annotation_filter",
    "raw_gaze_annotations",
)


def _linked_source_choice(
    url_source: str | None, private_choice: str | None, page_notices: DeltaGenerator
) -> str | None:
    """The dataset a link's ``?source=`` opens, or ``None`` when it opens none
    here. A built-in or corpus entry is seeded as the picker's choice unless
    the session already has one.

    A built-in source token seeds its entry; ``upload`` opens the import
    screen instead. A private dataset matched by the link is reopened once per
    dataset, with a note when the link could not check its tables.
    """
    if url_source == "upload":
        _open_upload_link()
        return None
    if url_source == CORPUS_SOURCE_TOKEN:
        return _corpus_link_choice(page_notices)
    token_choice = _source_token_choice(url_source)
    if token_choice is not None:
        return _seed_source_choice(token_choice)
    if private_choice is not None:
        _open_private_link(private_choice, page_notices)
    return private_choice


def _seed_source_choice(choice: str) -> str:
    """Seed the picker with ``choice`` unless the session already holds one,
    and return the session's choice."""
    return cast("str", st.session_state.setdefault("data_source_choice", choice))


def _source_token_choice(url_source: str | None) -> str | None:
    """The picker entry a built-in ``?source=`` token names, if this build
    offers it."""
    if url_source == "onestop" and onestop_data_dir() is not None:
        return ONESTOP_CHOICE
    if url_source in BUILTIN_LINK_SOURCES:
        return BUILTIN_LINK_SOURCES[url_source]
    if url_source in AUTHORING_LINK_SOURCES:
        return AUTHORING_LINK_SOURCES[url_source]
    if url_source in ONESTOP_REGIME_TOKEN_CHOICES and public_datasets_enabled():
        # One public OneStop dataset per regime, each its own token.
        return ONESTOP_REGIME_TOKEN_CHOICES[url_source]
    return None


def _corpus_link_choice(page_notices: DeltaGenerator) -> str | None:
    """The public corpus ``?source=corpus&corpus=<slug>`` names.

    The slug names ONE entry of `public_dataset_registry()`. Writing the
    registry label into `data_source_choice` is all the picker's healing path
    needs: it accepts the label as an entry and collapses it back to
    PUBLIC_DATASETS_CHOICE, re-stashing it on `public_dataset_choice` itself.
    Seeding that key here as well would be a second copy of the same answer —
    and a `setdefault` of it is dead anyway, since a recovery-cached value (the
    only case where seeding could matter) is exactly what `setdefault` won't
    replace.

    The resolution is gated on the feature flag, but the *message* is not: a
    build with public datasets switched off can't open the corpus either, and
    saying nothing at all would leave the recipient with a link that silently
    did nothing.
    """
    slug = str(st.query_params.get(PARAM_CORPUS) or "")
    corpus_choice = corpus_choice_for_slug(slug) if public_datasets_enabled() else None
    if corpus_choice:
        return _seed_source_choice(corpus_choice)
    if slug:
        # A corpus this app does not offer. Say which corpus was named and
        # leave the picker exactly where it was — never wedge it, and never
        # silently open a different corpus.
        page_notices.warning(
            f"This link opens the dataset `{slug}`, which isn't available "
            "here. The link's view settings still apply to whatever you open."
        )
    return None


def _open_upload_link() -> None:
    """``?source=upload`` opens the import screen, once per session."""
    if "_show_upload_wizard" not in st.session_state:
        st.session_state["_show_upload_wizard"] = True
        st.session_state["main_nav"] = VIEW_DATA
        # Keep a direct import link from showing the sample invitation
        # when the viewer later opens Scanpath.
        st.session_state["tour_seen"] = True


def _open_private_link(private_choice: str, page_notices: DeltaGenerator) -> None:
    """Reopen the private dataset a link matched, once per dataset, and say
    when the link could not check its recording tables."""
    if st.session_state.get(_LINK_DATASET_OPENED_KEY) != private_choice:
        st.session_state[_LINK_DATASET_OPENED_KEY] = private_choice
        st.session_state["_pending_source_choice"] = private_choice
    if not st.query_params.get(PARAM_DATASET_DIGEST) and private_choice in (
        st.session_state.get("_pending_source_choice"),
        st.session_state.get("data_source_choice"),
    ):
        name = md_literal(dataset_display_name(private_choice))
        match = (
            f"This link opened **{name}** without checking the recording tables."
            if st.query_params.get(PARAM_DATASET_ID)
            else f"This link matched **{name}** by name alone."
        )
        page_notices.info(f"{match} Check that you have the sender’s data.")


@dataclass(frozen=True)
class _ViewInputs:
    """What the Corpus and Scanpath views draw from: the dataset's frames,
    whole and filtered, the screen and text layout, and the callbacks the
    Scanpath rail draws into."""

    data_choice: str
    words_all: pd.DataFrame
    fixations_all: pd.DataFrame
    raw_gaze_all: pd.DataFrame
    words_filtered: pd.DataFrame
    fixations_filtered: pd.DataFrame
    raw_gaze_filtered: pd.DataFrame
    combos: pd.DataFrame
    combos_all: pd.DataFrame
    trial_filters: tf.TrialFilters
    viz_settings: dict[str, Any]
    canvas_width: int
    canvas_height: int
    base_font_size: int
    font_family: str
    line_spacing: float
    scale_text_to_boxes: bool
    canvas_renderer: Callable[..., None]
    mapping_editor_rendered: bool
    #: Opens the task guides once a reading is chosen, given whether it has
    #: fixations.
    on_reading_selected: Callable[[bool], None]


def _render_corpus_view_without_data(
    panel: Callable[[DeltaGenerator], None] = render_open_recordings,
) -> None:
    """Corpus Analysis while no dataset is open: its dataset row, with
    ``panel`` (**Open your recordings**, or the sample data's download) where
    the charts stand. The pool bar,
    the measure picker and the chart tabs all read a dataset, so they wait for
    one."""
    dataset_row = st.container(
        horizontal=True, vertical_alignment="bottom", gap="small"
    )
    render_data_source_picker(host=dataset_row.container(width=400))
    panel(
        st.container(
            key="no_dataset_charts",
            border=True,
            vertical_alignment="center",
            horizontal_alignment="center",
        )
    )


def _render_corpus_view(view: _ViewInputs) -> None:
    """The Corpus Analysis view, with its dataset picker and pool bar."""
    # Corpus Analysis has no trial-picker row, so the dataset picker
    # gets its own compact row at the top of the page — it stays
    # reachable on every analysis view.
    dataset_row = st.container(
        horizontal=True, vertical_alignment="bottom", gap="small"
    )
    render_data_source_picker(host=dataset_row.container(width=400))
    # The pool the analysis reads — and the filters behind it —
    # beside the dataset, where Scanpath keeps its own filter funnel.
    pool = render_analysis_pool_bar(
        dataset_row,
        AnalysisPool(
            words_all=view.words_all,
            fixations_all=view.fixations_all,
            raw_gaze_all=view.raw_gaze_all,
            combos=view.combos,
            combos_all=view.combos_all,
        ),
        show_inclusion=lambda: _render_inclusion_report(
            view.words_all,
            view.fixations_all,
            view.raw_gaze_all,
            view.combos,
            view.trial_filters,
        ),
    )
    # What each table's recipe shares — the dataset by the name
    # the picker shows (and its stable token), and the pool above.
    source_token = str(st.session_state.get("data_source_choice") or view.data_choice)
    recipe_context = {
        **pool,
        "dataset": {
            "name": dataset_display_name(source_token),
            "source": source_token,
        },
    }
    with st.container(key="tutorial_corpus_analysis"):
        render_corpus_analysis_tab(
            CorpusContext(
                words=view.words_filtered,
                fixations=view.fixations_filtered,
                viz_settings=view.viz_settings,
                canvas_width=view.canvas_width,
                canvas_height=view.canvas_height,
                base_font_size=view.base_font_size,
                font_family=view.font_family,
                line_spacing=view.line_spacing,
                scale_text_to_boxes=view.scale_text_to_boxes,
            ),
            CorpusPage(
                dataset_words=view.words_all,
                raw_gaze=view.raw_gaze_filtered,
                has_raw_gaze=not view.raw_gaze_filtered.empty,
                canvas_renderer=view.canvas_renderer,
                recipe_context=recipe_context,
                can_remap_builtin=view.mapping_editor_rendered,
            ),
        )


def _render_share_settings_file(view: _ViewInputs) -> None:
    """🔗 Share → Settings file: the settings file of the figure on screen.

    Resolved only when the Settings file section is drawn — the trial from
    ``_share_selection`` (written by the Scanpath view before its
    subtabs), the figure settings from the rail's live keys.
    """
    live = viz_settings_from_state(
        view.fixations_filtered,
        words=view.words_filtered,
        raw_gaze=view.raw_gaze_filtered,
    )
    selection = st.session_state.get("_share_selection") or {}
    pid = str(selection.get("participant_id") or "")
    trial = str(selection.get("trial_id") or "")
    screen = selection.get("screen_id")
    # Slice the indexed trial before filtering sample-level screen IDs.
    trial_raw_gaze = (
        extract_trial(view.raw_gaze_filtered, pid, trial)
        if pid and trial and not view.raw_gaze_filtered.empty
        else pd.DataFrame()
    )
    trial_raw_gaze = screen_rows(trial_raw_gaze, screen)
    figure_settings = build_figure_settings(live, not trial_raw_gaze.empty)
    figure_settings["raw_gaze"] = trial_raw_gaze if not trial_raw_gaze.empty else None
    figure_settings["line_spacing"] = view.line_spacing
    figure_settings["scale_text_to_boxes"] = view.scale_text_to_boxes
    render_settings_file(
        pid,
        trial,
        view.canvas_width,
        view.canvas_height,
        live["x_field"],
        live["y_field"],
        figure_settings,
        live,
        view.base_font_size,
        trial_raw_gaze,
        font_family=view.font_family,
    )


def _render_scanpath_view(view: _ViewInputs) -> None:
    """The Scanpath view: one reading's figure, its rail and its subtabs."""
    # The Scanpath view renders the viz controls itself (right rail) and
    # writes the global_* keys. Share is a subtab of this view — passed in as
    # a renderer so the page owns its subtab bar — and its Settings file section
    # re-reads those keys when it draws, which is after the rail has.
    render_single_trial_tab(
        view.words_filtered,
        view.fixations_filtered,
        view.combos,
        canvas_width=view.canvas_width,
        canvas_height=view.canvas_height,
        base_font_size=view.base_font_size,
        font_family=view.font_family,
        raw_gaze=view.raw_gaze_filtered,
        line_spacing=view.line_spacing,
        scale_text_to_boxes=view.scale_text_to_boxes,
        combos_all=view.combos_all,
        words_all=view.words_all,
        fixations_all=view.fixations_all,
        raw_gaze_all=view.raw_gaze_all,
        share_renderer=lambda visible: _render_share_body(
            view.data_choice,
            settings_file=lambda: _render_share_settings_file(view),
            visible=visible,
        ),
        data_source_renderer=render_data_source_picker,
        canvas_renderer=view.canvas_renderer,
        on_reading_selected=view.on_reading_selected,
    )


@dataclass(frozen=True)
class _BuiltinLoad:
    """What loading a built-in source needs from the run."""

    data_choice: str
    #: The dataset the page files annotations under (`annotations_owner`).
    dataset_owner: str
    #: A deep link's participant, for a source that loads one reader at a time.
    participant: str | None
    #: A public dataset's caption draws here.
    description_slot: DeltaGenerator
    #: A public dataset's data-location controls draw here.
    data_location_slot: DeltaGenerator
    #: The Data page's Column mapping section, drawn while ✏️ Edit dataset is open.
    mapping_body_slot: DeltaGenerator
    dataset_card: loading.Card | None
    data_view: bool
    editing: bool


class _BuiltinTables(NamedTuple):
    """A built-in source's tables as read and as normalized."""

    raw_words: pd.DataFrame
    raw_fixations: pd.DataFrame
    words: pd.DataFrame
    fixations: pd.DataFrame
    problems: list[Any]
    #: Whether the page's Column mapping section decides this source's mapping.
    mapping_editor_rendered: bool


def _load_builtin_source(
    source: data_source.Demo
    | data_source.Example
    | data_source.Synthetic
    | data_source.Public
    | data_source.ServerBundle,
    load: _BuiltinLoad,
) -> _BuiltinTables:
    """Load a built-in source (demo, example, synthetic, OneStop, public) and
    normalize it with its auto-detected or declared mapping."""
    # Built-in sources (demo / example / synthetic / OneStop / public) auto-detect
    # their mapping, so they skip the wizard entirely. Drop any wizard filter
    # fields left over from a prior upload so the funnel falls back to the
    # built-in default conditions for these sources.
    st.session_state.pop("wizard_filter_fields", None)
    # Re-propose the column mapping when the monitor-defining source changes.
    # The `col_map_*` widget keys persist across reruns, so a previous corpus'
    # mapping sticks to the next one — e.g. PoTeC maps Trial → `text_id`, and
    # a next corpus that *also* has a `text_id` column would not be caught by
    # the stale-column reset (which only fires when a mapped column
    # vanishes), so its own `trial_id` would be ignored and its trials
    # collapsed into one per text. Clearing on source change lets each
    # corpus auto-detect its own mapping; same-source reruns (and restores)
    # keep their keys. Mirrors the canvas re-seed in seed_canvas_state.
    source_key = (load.data_choice, st.session_state.get("public_dataset_choice"))
    if st.session_state.get("_colmap_seeded_for") != source_key:
        reset_column_mapping()
        st.session_state["_colmap_seeded_for"] = source_key
    restore_builtin_mapping(source_key)
    raw_words_df, raw_fixations_df = load_words_and_fixations(
        source,
        participant=load.participant,
        # A public dataset renders its caption / data-location controls
        # into these reserved sub-slots.
        description_host=load.description_slot,
        location_host=load.data_location_slot,
    )
    # The loader's own ID for these tables, so the normalization
    # below is keyed on which load they came from rather than re-hashed.
    adopt_source(raw_words_df, raw_fixations_df)
    # A corpus this server can't fetch: open the demo as itself instead.
    _switch_missing_corpus_to_demo()
    # The demo may have stood in for a corpus that isn't here.
    _file_annotations_under_shown_dataset(load.dataset_owner)
    if load.dataset_card is not None and len(load.dataset_card.steps) == 3:
        if st.session_state.get(_UNAVAILABLE_KEY):
            # The corpus isn't here, so the rows just read are the
            # bundled demo's stand-in — not counts for the corpus the card
            # names. The step moves on under its plain label.
            load.dataset_card.step(1)
        else:
            load.dataset_card.step(
                1,
                f"Mapping {len(raw_words_df):,} word rows and "
                f"{len(raw_fixations_df):,} fixations",
            )
    declared_word_schema, declared_fix_schema = declared_schemas_for(load.data_choice)
    mapping_editor_rendered = load.data_choice in (PUBLIC_DATASETS_CHOICE, DEMO_CHOICE)
    words_df, fixations_df, mapping_problems = prepare_data(
        raw_words_df,
        raw_fixations_df,
        # Show the Column-mapping panels for public datasets AND the Bundled
        # Demo so the re-mapping capability is discoverable on the
        # default first-load source; pre-filled with auto-detection, so an
        # untouched mapping normalizes identically.
        allow_override=mapping_editor_rendered,
        # Mode A of the Data page's one Column mapping section, drawn only
        # while ✏️ Edit dataset shows it; every other run reads the same
        # picks from their keys.
        mapping_host=load.mapping_body_slot,
        render_mapping=load.data_view and load.editing,
        # A corpus that publishes its schema starts from it, not from
        # auto-detection. The panels stay editable — this only changes what
        # they start at.
        declared_word_schema=declared_word_schema,
        declared_fix_schema=declared_fix_schema,
        # The add-dataset wizard writes these same `col_map_*` keys
        # and its field widgets persist, so coming back here from it would
        # otherwise inherit its picks whenever the headers match.
        mapping_dataset=source_key,
        # While ✏️ Edit dataset is open the panels are a draft and the
        # dataset keeps its mapping until ✅ Save changes.
        held_schemas=(
            held_builtin_mapping(source_key)
            if load.editing and mapping_editor_rendered
            else None
        ),
    )
    if mapping_editor_rendered:
        if load.editing:
            st.session_state[_REMAP_DIRTY_KEY] = builtin_mapping_is_dirty(source_key)
        else:
            hold_builtin_mapping(source_key)
    return _BuiltinTables(
        raw_words_df,
        raw_fixations_df,
        words_df,
        fixations_df,
        mapping_problems,
        mapping_editor_rendered=mapping_editor_rendered,
    )


def _render_editor_stimulus_images(
    images_body: DeltaGenerator,
    images_token: str,
    images_unresolved: tuple[pd.DataFrame | None, pd.DataFrame | None],
    *,
    stimulus_images: StimulusImages,
    images_owner: str,
) -> None:
    """✏️ Edit dataset's stimulus images part: the folder and pattern fields
    for the dataset ``images_token`` names, and what they find."""
    folder_key, pattern_key = _stimulus_field_keys(images_token)
    saved_images = dataset_stimulus_images(images_token)
    folder, pattern = render_stimulus_images_fields(
        images_body, folder_key, pattern_key, saved=saved_images
    )
    typed = stimulus_image_source({"folder": folder, "pattern": pattern})
    # What is saved was already looked up for the figures; a draft
    # is tried on the frames as they came, before any folder.
    render_stimulus_images_preview(
        images_body,
        folder,
        pattern,
        images_unresolved,
        saved=stimulus_images
        if typed == saved_images and images_owner == images_token
        else None,
    )


def _render_editor_metadata(metadata_keys: pd.DataFrame | None) -> None:
    """✏️ Edit dataset's Metadata part: a section per grain, checked against
    the readings ``metadata_keys`` lists."""
    # Share the import wizard's metadata controls and validate attachments
    # against the whole dataset, regardless of the trial filters.
    from scanpath_studio.fields import row_label
    from scanpath_studio.wizard import _META_ROW_W

    meta_heading_row = st.columns([_META_ROW_W[0], 1 - _META_ROW_W[0]], gap="small")
    row_label(
        meta_heading_row[0].container(key="wiz_map_meta_heading_edit"),
        "Metadata",
        "Optional tables with one row per participant, trial or text. "
        "Their columns work like fields in the data: filters, trial "
        "labels, sorting, inspection and export.",
        emphasis=True,
    )
    for grain in metadata_mod.Grain:
        block = st.container(key=f"wiz_map_block_meta_{grain}_edit")
        row = block.columns(_META_ROW_W, gap="small")
        render_metadata_section(
            grain,
            metadata_keys,
            host=row[1],
            upload_host=row[0].container(key=f"wiz_map_upload_meta_{grain}_edit"),
        )
        st.markdown('<div class="sps-wiz-blockgap"></div>', unsafe_allow_html=True)


def _render_editor_footers(
    editor_footer_slot: DeltaGenerator,
    data_choice: str,
    *,
    mapping_editor_rendered: bool,
) -> None:
    """✏️ Edit dataset's commit row, and a built-in source's own Save."""
    render_dataset_editor_footer(editor_footer_slot)
    if mapping_editor_rendered:
        _render_builtin_editor_footer(editor_footer_slot)
    elif str(st.session_state.get("data_source_choice") or "") not in (
        st.session_state.get("_datasets") or {}
    ) and data_choice not in (
        UPLOAD_CHOICE,
        AUTHOR_CHOICE,
        *MANUAL_SAMPLE_CHOICES,
    ):
        # A source with no mapping panels (the synthetic trial, a server
        # bundle) still has a name, a description and metadata tables to
        # save — and they wait for Save like everything else.
        _render_builtin_editor_footer(editor_footer_slot, mapping=False)


def _run_app() -> None:
    """One script run, top to bottom (``main`` wraps it in a loading scope).

    1. Page setup: config and CSS, the URL presets, and the recovery-cache
       restore — under a card of its own until the session has restored.
    2. Chrome: the top nav resolves the active view; then the menu bar, the
       title and the tours and dialogs.
    3. Reserved slots, in screen order: the view area the Scanpath and Corpus
       views render into, then the 🗂️ Data page's overview and editor slots.
    4. The dataset pipeline, under the dataset card: load → normalize →
       filter → the trial list. It returns early, through ``_end_loading``, for
       an open add-dataset wizard, a mapping that can't be satisfied, or a
       filter that empties the pool.
    5. The active view: 🗺️ Scanpath or 📊 Corpus Analysis inside the view
       area, or the Data page's slots filled.
    6. The epilogue: the recovery-cache save, then the Data page's *Saved on
       this computer* section.
    """
    configure_page()
    dialogs.start_run()
    from .publication_ui import apply_pending

    apply_pending()
    st.session_state[_PLACEHOLDER_SHOWN_KEY] = False
    # The missing-corpus note describes the run that wrote it. It is consumed
    # later in that run, but a run that leaves before then — a mapping the demo
    # stand-in can't satisfy, a stopped or abandoned run — would otherwise hand
    # it to the next run, which would show it over another dataset and hide the
    # dataset card's row counts.
    st.session_state.pop(_UNAVAILABLE_KEY, None)
    # Start capturing log records into the in-app debug buffer before any data
    # or plot work runs, so the debug panel sees this run's logs.
    install_log_capture()
    restore_sample_on_rerun()
    announce_start_over()
    # Apply deep-link presets BEFORE any widget renders — see _apply_url_preset
    # for the full URL schema. External tools can deep-link into this app with
    # `?source=...&participant=...&trial_id=...&...` to land on a specific trial
    # with the reviewer's preferred viz settings.
    private_link = bool(
        st.query_params.get(PARAM_DATASET) and not st.query_params.get("source")
    )
    url_source = None if private_link else _apply_url_preset()
    private_choice = None
    checked = False

    def open_private_link() -> bool:
        # Called once the registry is available and before saved settings are
        # restored. Only a matching link takes precedence over the saved view.
        nonlocal checked, private_choice
        if not checked:
            checked = True
            private_choice = resolve_link_dataset(
                (), st.session_state.get("data_source_choice")
            )
            if private_choice is not None:
                _apply_url_preset()
        return private_choice is not None

    # Desktop/localhost installs remember uploaded datasets, annotations,
    # mappings and view settings across browser refreshes and process restarts.
    # Public deployments never opt in implicitly (there is no user identity with
    # which to isolate the cache). URL presets are applied first and therefore
    # win over restored settings; an explicit ?source= also wins over the stored
    # data-source choice.
    app_url = str(st.context.url or "")
    # Restoring large uploads reads their Parquet files before even the
    # title is drawn, so it gets a card of its own at the very top of the page —
    # only while there is something to restore: once the session has had its
    # one attempt the call returns at once, and a card around it would cost
    # every run a timer thread and a task for nothing. Its slot is held on every
    # run either way (one element fewer here would shift the view).
    restore_slot = st.empty()
    restoring = (
        contextlib.nullcontext()
        if local_state_restored(st.session_state)
        else loading.card(
            restore_slot,
            key="restore",
            title="Restoring your datasets from this computer",
        )
    )
    with restoring:
        restored = restore_local_state(
            st.session_state,
            app_url,
            protect_data_source=url_source is not None,
            # A link opens on the view it was made for; only a bare visit
            # resumes the view this machine was on last. The app never writes
            # query parameters itself, so any here came with the link — except
            # `?ui=`, which names the interface mode and no view.
            protect_view=open_private_link
            if private_link
            else ui_mode.has_link_params(st.query_params),
        )
    if private_link:
        open_private_link()  # Also handles a session without a recovery cache.
    # Before any view renders, so a fresh Essentials session opens on the replay:
    # `tabs` seeds `single_animate` later with a `setdefault`, which this wins.
    ui_mode.seed_simple_start(
        st.session_state,
        st.query_params,
        restored=session_was_restored(st.session_state),
    )
    # Streamlit matches a rerun's elements to the last run's by position,
    # so a notice that shows on one run only (the unavailable-link warning below)
    # must not move the page under it — it writes into this container, drawn on
    # every run. The toasts need no slot: `st.toast` draws in Streamlit's event
    # container, outside the page.
    page_notices = st.container()
    # First in the notices, and on every run: the browser side of the
    # add-dataset wizard's guards (`wizard_watch`) must hear each run's state.
    wizard_watch.render(page_notices)
    if restored:
        # Say it once, where the user is looking. Silently repopulating a
        # session reads as "the app kept my data somewhere" without saying where;
        # the toast points at the Data page section that answers that.
        #
        # `restore_local_state` is true only when something the user would
        # *recognise* came back — a dataset, an annotation, a saved design.
        # Every rerun writes the cache, so a session that only ever changed view
        # settings still leaves a manifest, and announcing that as "your last
        # session" would be wrong in the one case where it is most alarming:
        # right after the user cleared the cache by hand. Naming the counts is
        # what makes the claim checkable against the section it points at.
        st.toast(
            f"Recovered {_restored_recap()} from this computer. See {ICONS['view_data']} Data Management → "
            "Saved work → Your session.",
            icon=ICONS["recovery"],
        )
    elif consume_restore_skipped(st.session_state):
        # The last launch that restored the cache never finished, so this
        # one opened without it rather than failing the same way again.
        st.toast(
            "Your last session didn't finish opening, so it wasn't restored this "
            "time. It is still saved on this computer, and saving is paused so it "
            "isn't overwritten. Reload to try again, or delete it with "
            "`scanpath-studio cache --clear`.",
            icon=ICONS["warning"],
            duration="long",
        )
    # A cache that is there but did not all come back says so on every run
    # until it is retried or removed — never silently, and never by replacing
    # it (the held-back parts are kept by every save).
    render_cache_recovery_notice(page_notices, app_url, key="cache_recovery")
    linked_choice = _linked_source_choice(url_source, private_choice, page_notices)
    if notice := link_dataset_notice(st.session_state.get("data_source_choice")):
        page_notices.warning(notice, icon=ICONS["warning"])
    if notice := resolve_link_compare_source(
        linked_choice or st.session_state.get("data_source_choice")
    ):
        page_notices.warning(notice, icon=ICONS["warning"])
    # The canvas / font a link seeded belong to the source it names.
    # Scope their protection from the source snap to that source — or drop it
    # when the link named none this app can open, so the fallback source still
    # snaps to its own monitor rather than wearing another corpus' canvas.
    scope_link_setup(linked_choice)

    # Chrome first, page heading second: Streamlit's native top nav, then the
    # settings menu bar, then the title.
    #
    # AFTER `restore_local_state`, deliberately: `render_nav` resolves the active
    # view and writes `main_nav`, so running it earlier would pin the view to the
    # router's default before the recovery cache could restore the one the user
    # was last on. BEFORE any data loading, equally deliberately: the loaders'
    # directory inputs, download buttons and column-mapping panels render into
    # slots by `host=`, so those slots have to exist first — reserve, then fill.
    seed_debug_mode()  # an old ?debug=1 link pre-arms the Debug toggle
    # Before the nav — `st.logo` writes into the same header strip
    # `st.navigation` draws into, and has to be there when it renders.
    render_app_logo()
    render_build_marker()
    # Active top-level view, resolved BEFORE `render_top_menu` so the wizard
    # hold-override below can land before that call rather than after it.
    active_view = render_nav()

    # Navigating away mid-wizard would land the user on the *half-built*
    # dataset: `resolve_data_source` reports `UPLOAD_CHOICE` for the whole
    # run while the wizard is open, whatever the view, so `main` would return
    # early with "this dataset isn't set up yet" over a session that still
    # holds every finished dataset — which reads as data loss.
    #
    # While the wizard is open the 🗂️ Data page is what renders, wherever the nav
    # says the user is — and the wizard asks whether to discard. It has to keep
    # rendering until the user answers, so the uploaders still hold their files.
    #
    # Deliberately **no navigation of our own** — not a `switch_to_view`, not a
    # `main_nav` write. Both end in `st.switch_page`, which aborts the run where
    # it is called, and an aborted run renders no wizard: the fix would destroy
    # exactly what it exists to protect. So the nav highlight is simply allowed to
    # sit on the view the user picked while the page under it asks the question,
    # and *Discard* then needs no navigation at all — the router is already there.
    #
    # Resolved here, before `render_top_menu`, and handed in as
    # `active_view=`, so everything drawn after it agrees on the view.
    if st.session_state.get("_show_upload_wizard"):
        if (
            active_view != VIEW_DATA
            and st.session_state.get(WIZARD_STAY_KEY) != active_view
        ):
            dialogs.arm(dialogs.LeaveSetup(active_view))
        else:
            dialogs.close(dialogs.LeaveSetup)
        active_view = VIEW_DATA
    # A reconnect that landed on a new session lost the wizard's uploads.
    wizard_watch.render_lost_notice(page_notices, on_data_view=active_view == VIEW_DATA)

    notices = render_top_menu(active_view=active_view)
    _render_cancelled_load_notice(notices)
    _render_backup_reminder(notices, active_view)

    tutorial_context: dict[str, object] = {"n_trials": 0}
    task_help_requested = isinstance(dialogs.armed(), dialogs.TaskGuides) or bool(
        st.session_state.get("tutorial_active")
    )

    def _render_guides(
        context: dict[str, object], selected_has_fixations: bool = False
    ) -> None:
        # Serve task help from this run's selection, including on a direct
        # Help link, an unfinished import or an empty filter result.
        context["wizard_open"] = wizard_owns_page
        context["selected_has_fixations"] = selected_has_fixations
        stash_tutorial_context(context)
        with task_help_slot:
            # Nothing to tour while no dataset is open: the offer waits.
            maybe_show_welcome_tour(active_view, offer=data_choice != NO_DATASET_CHOICE)
            render_spotlight_tour()
            render_use_case_tutorial()
            maybe_show_tutorial_library()

    def _finish_page(guide_context: dict[str, object] | None = None) -> None:
        """The run's last UI, once, on whichever path ``main`` leaves by.

        🗂️ Data → *Saved work* reports what **this run** just
        persisted, so it has to come after `save_local_state` — which most
        early returns never reach. Each of them calls this instead, and the epilogue
        calls it for the ordinary path, so exactly one runs per script run.
        That is what keeps its widgets single.

        Only the Saved work tab renders these controls.
        """
        if guide_context is not None:
            _render_guides(guide_context)
        if conflict := st.session_state.get(SAVE_CONFLICT_KEY):
            page_notices.warning(conflict, icon=ICONS["warning"])
        if workspace_open and storage_page.open:
            _render_saved_here_section(app_url, saved_here_slot)

    # Reserve a single position for invitations, guides and dialogs before the
    # figure loads. Opening or closing one must not shift the entire view.
    with st.container():
        task_help_slot = st.container()
        _show_page_dialog(app_url)

    # `active_view` was already resolved above (including the wizard
    # hold-override — see the note there); the dispatch below reuses it.

    # The Scanpath and Corpus views render inside one reserved area.
    # Its first child is the page slot: `loading.Page` fills it with a skeleton
    # of the view and the dataset card while a load is slow, and CSS hides the
    # rest of the area meanwhile — the previous page, or the new one being laid
    # out under it. A view switch shows that view's skeleton at once. The slot
    # is recreated empty on every run, so nothing it held can outlive the run.
    view_area = st.container(key=loading.VIEW_AREA_KEY)
    view_first_slot = view_area.empty()
    # Reserved right after the page slot — creation order is screen
    # order, so this is always the view area's second child — and given to the
    # conditional notices below (`view_notices`) so the view's own blocks after
    # them keep their place whether or not a notice draws this run.
    view_notices_slot = view_area.container()
    if active_view == VIEW_DATA:
        # The Data page draws outside the area, so on that view it only
        # ever holds what the previous view left there — until this run ends,
        # the old page, above the new one. This marker hides it (styles.py) for
        # the whole run; it is not the page card's, which the Data page outlives.
        view_first_slot.markdown(
            '<span class="sps-view-hidden" aria-hidden="true"></span>',
            unsafe_allow_html=True,
        )
    view_switched = st.session_state.get("_last_rendered_view") not in (
        None,
        active_view,
    )
    st.session_state["_last_rendered_view"] = active_view

    # The **Data** page ("Data Management"): one place for everything about the
    # dataset itself.
    #
    # The page is built on EVERY run and merely hidden when another view is
    # active (`DATA_PAGE_OFFSCREEN_KEY` → `display: none` in styles.py). That is
    # not laziness: the slots below are filled by the loaders' directory input
    # and ⬇ Download button, both of which *drive* the load on
    # every rerun — and Streamlit drops the key of a widget that did not
    # render. Rendering-then-hiding keeps every loader's every-run semantics
    # without splitting each into a render/resolve pair. The one exception is
    # the built-in sources' column-mapping panels, sixty-odd selectboxes and a
    # sixth of every rerun's bytes: they are split that way
    # (`controls.column_mapping_from_state`) and drawn only while ✏️ Edit
    # dataset shows them.
    #
    # The source controls feed the loader even off the Data page. Reserve
    # their editor slots on every run. The workspace navigation itself is
    # only mounted on the Data page, and the import wizard takes its place.
    data_view = active_view == VIEW_DATA
    setup_page = st.container(
        key=DATA_PAGE_KEY if data_view else DATA_PAGE_OFFSCREEN_KEY
    )
    wizard_owns_page = bool(st.session_state.get("_show_upload_wizard"))
    editing = (
        bool(st.session_state.get(DATASET_EDITOR_OPEN_KEY)) and not wizard_owns_page
    )
    if not (data_view and editing):
        # ✅ Save changes is carried out at the editor's foot; with the editor
        # off screen, a request left by a late click is dropped, never kept
        # for the next time it opens. What it read from a dataset's copy of
        # its files goes too: it is read again when the editor is back.
        st.session_state.pop(REMAP_SAVE_KEY, None)
        forget_kept_reads()
    workspace_open = data_view and not wizard_owns_page
    add_dataset_slot = None
    if workspace_open:
        requested_section = st.session_state.pop(DATA_WORKSPACE_REQUEST, None)
        if isinstance(added := dialogs.armed(), dialogs.DatasetAdded) and (
            added.token
            == (
                st.session_state.get("_pending_source_choice")
                or st.session_state.get("data_source_choice")
            )
        ):
            requested_section = DATA_CURRENT
            st.session_state[DATA_INSPECTION_KEY] = "Overview"
        if requested_section is not None:
            st.session_state[DATA_WORKSPACE_KEY] = requested_section
        title = setup_page.container(horizontal=True, vertical_alignment="center")
        title.header("Data Management", anchor=False, width="stretch")
        if not editing:
            add_dataset_slot = title.container(key="data_page_add", width="content")
        if st.session_state.get(DATA_WORKSPACE_KEY) == "Storage":
            st.session_state[DATA_WORKSPACE_KEY] = DATA_STORAGE
        current_page, library_page, storage_page = setup_page.tabs(
            [DATA_CURRENT, DATA_LIBRARY, DATA_STORAGE],
            key=DATA_WORKSPACE_KEY,
            on_change=_on_data_workspace_change,
        )
        st.session_state[DATA_WORKSPACE_LAST] = st.session_state[DATA_WORKSPACE_KEY]
    else:
        current_page = library_page = storage_page = setup_page
    data_page_slot = current_page.empty()
    data_notices_slot = current_page.container()
    overview_page = current_page.container(key=DATA_OVERVIEW_KEY)
    editor_page = current_page.container(
        key=DATA_EDITOR_KEY if editing else DATA_EDITOR_OFFSCREEN_KEY
    )
    dataset_table_slot = library_page.container(key="tutorial_available_datasets")
    # The editor's own header bar — the ✏️ Edit dataset screen's title and its
    # way back, filled below once the dataset's display name is known.
    editor_head_slot = editor_page.container()
    # The dataset card's slot on the ✏️ Edit dataset screen, directly
    # under its header bar: opening the editor scrolls the page down to it,
    # so that is where the user is looking.
    editor_loading_slot = editor_page.empty()
    # The editor's sections are the add screen's numbered *parts*, not
    # a `st.divider()` + `st.subheader()` + `st.caption()` stack. `_editor_part`
    # below draws one headline into each of the slots reserved here; the
    # registry, the numbering and the hover note are `wizard_shell.EDITOR_STEPS`.
    #
    # Part 2 (Data tables & column mapping) opens above the public loader's
    # captions because everything down to the metadata tables belongs to it —
    # where the files are, how their columns map, and what is attached to them
    # — exactly as the add screen's part 2 holds every upload and mapping row.
    # Part 1 is the add screen's: Name & description.
    editor_part_name_slot = editor_page.container()
    editor_part_data_slot = editor_page.container()
    description_slot = editor_page.container()
    data_location_slot = editor_page.container()
    # "Add the AOI/fixations table this dataset was created without"
    # is an *upload*, and the add screen puts every upload above the mapping.
    # Reserved here so it renders there; filled from `_render_remap_editor`,
    # which runs much later (creation order is screen order, so the two need
    # not agree).
    editor_uploads_slot = editor_page.container()
    # The add-dataset wizard takes the whole page, so its slot is the page's,
    # not either screen's.
    setup_wizard_slot = setup_page.container()
    setup_body_slot = overview_page.container()
    # Saved state is reported after this run's persistence write.
    saved_here_slot = storage_page.container(key="data_saved_here")
    # The one-run script that brings the page back to its top after ✅ Add
    # dataset. A slot of its own, last on the page and held on every run, so
    # the script coming and going moves nothing above it.
    page_scroll_slot = overview_page.empty()
    # Keyed → the stable `.st-key-…` selectors the "Load and verify a dataset"
    # tutorial spotlights, alongside its siblings below.
    column_mapping_slot = editor_page.container(key="tutorial_column_mapping")
    mapping_body_slot = column_mapping_slot.container()
    # Raw tables for a dataset whose mapping is still broken. Its own slot,
    # *below* the mapping editor, which is the control that fixes them.
    unmapped_slot = editor_page.container()
    # The participant/trial/text metadata tables. After the mapping (they join
    # on the reader id the mapping just settled), and *inside* the mapping's
    # part with it, under their own small **Metadata** heading, which is
    # exactly where the add screen puts the same three uploaders.
    setup_metadata_slot = editor_page.container(key="tutorial_participant_metadata")
    # Recording setup is the add screen's part 3, so it is the editor's
    # own numbered part too rather than a `##### ` heading buried at the end of
    # the mapping form. Filled from `tabs._render_column_mapping_section`, which
    # is handed this slot: it is the same renderer either way, only re-hosted.
    setup_recording_slot = editor_page.container(key="tutorial_recording_setup")
    # Local stimulus-image paths: the add screen's part 4, so the editor's
    # part 4 too. The two screens share their first four parts, and only the
    # questions that need the finished dataset come after.
    setup_stimulus_slot = editor_page.container(key="tutorial_stimulus_images")
    # The trial-identity verdict is its own section, not an item inside
    # "What's in this dataset". It carries a *verdict* — sometimes a warning —
    # and the fix it names is a change to the Trial ID mapping, so it belongs
    # at the same level as the thing it judges rather than buried under the
    # counts.
    # Keyed → the `.st-key-…` selector the "Load and verify a dataset" tutorial
    # spotlights, alongside its siblings above and below.
    setup_identity_slot = editor_page.container(key="tutorial_trial_identity")
    setup_preproc_slot = editor_page.container(key="tutorial_preprocessing")
    # The editor's own foot: ✅ Save changes, under everything it
    # saves, the way ✅ Add dataset sits under the whole add screen. Reserved
    # last so it lands after preprocessing; filled at the end of the run.
    editor_footer_slot = editor_page.container(key="dataset_editor_footer")

    # Which of the editor's six parts are on screen this run, and so what each
    # one is numbered. Two are conditional (stimulus images need a local
    # filesystem; preprocessing is behind the experimental flag), and a screen
    # reading 1 · 2 · 3 · 5 looks like a section that failed to render rather
    # than one that does not apply here.
    _editor_shown = {"edit_name", "edit_data", "edit_setup", "edit_identity"}
    if local_filesystem_enabled():
        _editor_shown.add("edit_stimulus")
    if preprocessing_enabled():
        _editor_shown.add("edit_preproc")
    editor_parts = wizard_shell.numbered(wizard_shell.EDITOR_STEPS, _editor_shown)

    def _editor_part(host, step_id: str):
        """One numbered editor part's headline; returns the body to fill.

        The add screen's `wizard_shell.part`, verbatim — same chip, same rule
        above it, same hover note — so the two screens read as one screen before
        and after the dataset exists.
        """
        step = editor_parts[step_id]
        return wizard_shell.part(host, step, note=step.caption)

    # Data source selection. Only the *resolution* happens here (it must
    # precede the load); the picker itself renders in the Scanpath and Corpus
    # views.
    from scanpath_studio.wizard import enter_add_data_wizard

    data_choice = resolve_data_source()
    # The metadata tables belong to a dataset. Swap the selected one's
    # onto the session keys every consumer reads (`metadata.active()` & co.),
    # filing the previous dataset's away. Keyed by the concrete canonical choice
    # the dataset table uses, not `data_choice` — every public corpus loads
    # through one category token, and they must not share a table. The add
    # wizard's dataset has no name yet, so it gets the pending slot.
    # So do the annotations, swapped by the same key.
    import scanpath_studio.annotations as _annotations
    from scanpath_studio import metadata as _metadata

    _dataset_owner = (
        _metadata.PENDING_DATASET
        if data_choice == UPLOAD_CHOICE
        else str(st.session_state.get("data_source_choice") or data_choice)
    )
    # A cancelled edit's metadata tables go back first, to the dataset they
    # were taken from, before the swap below files them away.
    apply_editor_restore()
    _metadata.activate_dataset(st.session_state, _dataset_owner)
    # Adoption of an old cache's unassigned entries waits for the load, which
    # says what is really shown (`_file_annotations_under_shown_dataset`).
    _annotations.activate_dataset(
        st.session_state, annotations_owner(_dataset_owner), adopt=False
    )
    # This run's page — the slot the skeleton and the dataset card draw
    # into while a load is slow: the view area's first child on Scanpath and
    # Corpus Analysis; on the Data page, the slot above the table, or the one
    # under the ✏️ Edit dataset header while the editor is open.
    if not data_view:
        page_slot = view_first_slot
    elif editing:
        page_slot = editor_loading_slot
    else:
        page_slot = data_page_slot
    page = loading.page(
        page_slot,
        view="data"
        if data_view
        else "corpus"
        if active_view == _VIEW_CORPUS
        else "scanpath",
        plot_height=loading.recorded_plot_height("single", 480),
    )
    if data_view and add_dataset_slot is not None and data_choice != UPLOAD_CHOICE:
        # The Data page's way in to the add-dataset wizard and the manual
        # editor (the Scanpath picker's + menu is the other). `on_click`
        # callbacks, not inline handlers: they reassign `data_source_choice`,
        # which only lands before the widgets instantiate.
        with add_dataset_slot.popover(
            "Add dataset", icon=ICONS["add"], type="primary", key="data_add_menu"
        ):
            st.button(
                "Draw a scanpath",
                icon=ICONS["author"],
                key="create_manual_scanpath_btn",
                on_click=enter_manual_dataset,
                help="Write a text and place its fixations by hand. Saved "
                "scanpaths join the list of datasets.",
                width="stretch",
            )
            st.button(
                "Import files",
                icon=ICONS["upload"],
                key="add_data_btn",
                on_click=enter_add_data_wizard,
                help="Add your Fixations and Words (interest areas) tables.",
                width="stretch",
            )
            _public_dataset_button("data_open_public_dataset_btn")
    sample_missing = _sample_data_missing(data_choice) and not data_view
    if data_choice == NO_DATASET_CHOICE or sample_missing:
        # The view with no dataset in it; the run ends here. The sample data
        # not downloaded yet is the same page, with its download panel where
        # Open your recordings stands.
        _render_without_dataset(
            None if data_view else view_area,
            corpus=active_view == _VIEW_CORPUS,
            current=setup_body_slot
            if workspace_open and _tab_open(current_page)
            else None,
            library=dataset_table_slot if workspace_open else None,
            library_open=workspace_open and _tab_open(library_page),
        )
        _open_dataset_card(
            page, data_choice, view=active_view, view_switched=False, finalizing=False
        )
        page.release()
        # What changes while no dataset is open (a dataset removed, a page
        # switched) is saved as on any run; the selection itself is not.
        save_local_state(st.session_state, app_url)
        _finish_page(tutorial_context)
        return
    forget_empty_view_defaults()
    if data_view and editing:
        editor_name_body = _editor_part(editor_part_name_slot, "edit_name")
        _render_dataset_editor_bar(editor_head_slot, data_choice)
        # The description is edited here, with the rest of the
        # dataset, at the top of part 1 (the add screen asks for it beside the
        # name). The public loader's own caption lands under it, in this slot.
        editing_token = str(st.session_state.get("data_source_choice") or data_choice)
        hold_editor_staging(editing_token)
        render_name_field(editor_name_body, editing_token)
        render_description_field(editor_name_body, editing_token)
        if editing_token in (st.session_state.get("_datasets") or {}):
            dataset_credit.credit_fields(
                editor_name_body,
                st.session_state,
                _credit_prefix(editing_token),
                (st.session_state.get(dataset_credit.STORE_KEY) or {}).get(
                    editing_token
                ),
            )
    # The section is held back behind the experimental flag — heading, caption
    # and controls all come from behind the same gate, so the page has no gap
    # where a hidden stage would be.
    if data_view and editing and preprocessing_enabled():
        _editor_part(setup_preproc_slot, "edit_preproc")

    preproc_settings = _activate_data_source(
        data_choice, preproc_host=setup_preproc_slot
    )
    # One card over the dataset pipeline, drawn in the page slot. Right after
    # ✅ Add dataset it is shown at once.
    dataset_card = _open_dataset_card(
        page,
        data_choice,
        view=active_view,
        view_switched=view_switched,
        finalizing=bool(st.session_state.pop("_wizard_finalizing", False)),
    )

    def _end_loading(*, showing_dataset: bool = True) -> None:
        """Take the dataset card and the page skeleton down on an early return.

        Every early return (the wizard, a mapping that can't be satisfied, a
        filter that empties the pool) has to, or the loading card stays above
        the real content until the next click — on the very page the warning
        has just sent the user to.

        ``showing_dataset``: the run leaves the dataset on screen — a mapping
        still to fix, a filter that emptied the pool — so it is where Cancel
        goes back to; the add-dataset wizard's return shows none.
        """
        if dataset_card is not None:
            dataset_card.close()
        st.session_state.pop(DATASET_TASK_KEY, None)
        page.release()
        if showing_dataset:
            _remember_open_dataset(data_choice)

    def _render_datasets_table(
        words, fixations, raw_gaze, *, scope_note: str | None = None
    ) -> None:
        """Record dataset counts and render the library when selected.

        Drawn on the early returns too, not only after a successful load: a
        dataset whose mapping can't be satisfied — or a filter that empties the
        pool — must still leave the table, which is the way to switch to
        another dataset.
        """
        if not data_view or wizard_owns_page:
            return
        # ✅ Save changes closes the editor, so its success line
        # belongs here, on the screen it returns to.
        saved = st.session_state.pop("_remap_applied", None)
        join_notices = st.session_state.pop(STIMULUS_JOIN_NOTICE_KEY, None)
        builtin_saved = st.session_state.pop(BUILTIN_MAPPING_SAVED_KEY, None)
        if builtin_saved is not None:
            data_notices_slot.success(
                f"**{md_literal(dataset_display_name(str(builtin_saved)))}** "
                "updated. "
                "Your changes are saved.",
                icon=ICONS["success"],
            )
        if saved:
            data_notices_slot.success(
                f"**{md_literal(dataset_display_name(str(saved)))}** updated. "
                "The mapping, "
                "recording setup and any table you added are saved.",
                icon=ICONS["success"],
            )
            # A save whose word boxes reached only some readings, or that left
            # screens without fixations, says so here — its warning was raised
            # in the run that saved, which reran before drawing anything.
            for notice in join_notices or []:
                data_notices_slot.warning(notice, icon=ICONS["warning"])
        # Rendered *inside* the slot rather than handed it: the table is a
        # fragment, and a fragment rerun may only draw widgets into its own
        # containers.
        with dataset_table_slot:
            render_dataset_table(
                # Public corpora load through the shared category token,
                # while the table rows use concrete registry labels. Preserve
                # that concrete canonical selection so the active row and its
                # remembered counts are keyed to the row the user can revisit.
                active=str(st.session_state.get("data_source_choice") or data_choice),
                words=words,
                fixations=fixations,
                raw_gaze=raw_gaze,
                scope_note=scope_note,
                visible=library_page.open,
            )

    # (The source-config group — description · options · data location ·
    # column mapping — is the ✏️ Edit dataset screen reserved above. Monitor
    # framing, fonts, text colour and plot background are figure settings, and
    # render in the Scanpath rail beside the layers they restyle.)

    # What the pipeline draws on its way to the view belongs *above* it —
    # the ✏️ Author editor (the view's input), the data-quality warning and
    # the missing-corpus panel (notes on it). The Scanpath and Corpus
    # views render inside `view_area`, created before all of this, so on those
    # views these go into it too (after the page slot, so they wait under a
    # skeleton with the rest of the new page); the Data page draws them in
    # place. `view_notices_slot` is its own container, held
    # on every run, so the view's blocks below it keep their place whether or
    # not a notice draws this run.
    view_notices = data_notices_slot if data_view else view_notices_slot

    # Load + map core data. The **Upload** source renders each table as an
    # [upload box → mapping] group on the 🗂️ Data page (words, fixations, raw gaze) and
    # normalizes inline; every other source auto-detects (or, for public datasets,
    # renders standalone mapping panels) via prepare_data. Keep the raw frames
    # around so we can show them if the mapping isn't ready.
    #
    # Decide which participant (if any) the OneStop loader should fast-path to.
    #   1. A URL deep link (?participant=) → load just that pid's shard (embedded
    #      review use case); captured once so the live selector can't change it.
    #   2. Otherwise, if the full CSV bundle exists → load the whole corpus once
    #      (participant=None) and let in-app participant switching just *filter*
    #      it — so changing participant is instant instead of re-invoking the
    #      loader on every change.
    #   3. Shards-only setup with no full bundle → fall back to lazy per-pid
    #      loading driven by the selector (the ~60 GB corpus can't be held whole).
    deeplink_pid = st.session_state.get("_deeplink_participant")
    if deeplink_pid:
        deep_link_pid = deeplink_pid
    elif data_choice == ONESTOP_CHOICE and not onestop_full_bundle_exists():
        deep_link_pid = st.session_state.get("single_participant")
    else:
        deep_link_pid = None
    raw_gaze_df: pd.DataFrame | None = None
    # Is the open source one whose mapping the editable pre-normalization
    # panels decide, in the page's Column mapping section? (Mode A — see the
    # dispatch below. They are drawn only while ✏️ Edit dataset is open.)
    mapping_editor_rendered = False
    # Start each load with a clean column-mapping stash; each branch below
    # records the schema it used for the Data page's mapping section.
    _reset_active_mapping()
    source = (
        data_source.source_for(
            data_choice, authoring=_authoring_editor_open(data_choice)
        )
        or data_source.Demo()
    )
    if isinstance(source, data_source.Upload):
        # The add-dataset wizard is the **Data page's add-a-dataset mode** —
        # adding a dataset *is* setup. It owns the page while active: there is
        # nothing for the other views to draw until it finishes, so `main`
        # returns here. `enter_add_data_wizard` requests the Data view when
        # the ➕ button is clicked, so the user is already here.
        wizard_active = not st.session_state.get("setup_complete", False)
        with setup_wizard_slot:
            setup = source.load(active=wizard_active)
        words_df, fixations_df = setup.words, setup.fixations
        raw_gaze_df = setup.raw_gaze
        raw_words_df, raw_fixations_df = setup.raw_words, setup.raw_fixations
        mapping_problems = setup.problems
        if wizard_active:
            _render_offpage_setup_notice(data_view)
            _finish_page(tutorial_context)
            _end_loading(showing_dataset=False)
            return
    elif isinstance(source, data_source.ManualSample):
        # The example is shown like any stored dataset; ✏️ Edit opens its editor.
        words_df, fixations_df = source.load()
        raw_words_df, raw_fixations_df = words_df, fixations_df
        raw_gaze_df = pd.DataFrame()
        mapping_problems = []
    elif isinstance(source, data_source.Authored):
        with view_notices:
            words_df, fixations_df = source.load()
        if active_view == _VIEW_SCANPATH:
            # The authoring canvas is this screen's visualization.
            _finish_page(tutorial_context)
            _end_loading()
            return
        raw_words_df, raw_fixations_df = words_df, fixations_df
        raw_gaze_df = pd.DataFrame()
        mapping_problems = []
    elif isinstance(source, data_source.Stored):
        stored = source.load()
        words_df, fixations_df = stored["words"], stored["fixations"]
        raw_gaze_df = stored["raw_gaze"]
        raw_words_df, raw_fixations_df = words_df, fixations_df
        mapping_problems = []
        # Re-publish this dataset's chosen filter fields so the trial-filter
        # funnel offers the same dynamic conditions.
        st.session_state["wizard_filter_fields"] = list(stored.get("filter_fields", []))
        # Restore the composite trial-id components (session-only state) so the
        # trial picker and chips show the joined id part by part — every other
        # load path sets this, but the stored branch doesn't re-normalize.
        # Without it the picker would inherit whatever source was loaded last.
        composite = list(stored.get("composite_trial_columns") or [])
        st.session_state["_composite_trial_columns"] = composite or None
        # Re-publish the stored column mapping so the Data Inspection tab shows
        # how this dataset's columns were mapped (the wizard isn't re-run here).
        # And its column-name map, which only the stored entry holds —
        # the raw tables it was built from are gone.
        stored_names = stored.get("column_names") or {}
        for table, schema in (stored.get("schemas") or {}).items():
            _stash_active_mapping(
                table,
                schema,
                names=ColumnNames.from_payload(stored_names[table])
                if table in stored_names
                else None,
            )
    else:
        builtin = _load_builtin_source(
            source,
            _BuiltinLoad(
                data_choice=data_choice,
                dataset_owner=_dataset_owner,
                participant=deep_link_pid,
                description_slot=description_slot,
                data_location_slot=data_location_slot,
                mapping_body_slot=mapping_body_slot,
                dataset_card=dataset_card,
                data_view=data_view,
                editing=editing,
            ),
        )
        raw_words_df, raw_fixations_df = builtin.raw_words, builtin.raw_fixations
        words_df, fixations_df = builtin.words, builtin.fixations
        mapping_problems = builtin.problems
        mapping_editor_rendered = builtin.mapping_editor_rendered
    if not mapping_editor_rendered:
        # Another kind of source is open: no built-in snapshot may be restored
        # over the mapping keys it (or the add wizard) shares.
        st.session_state.pop(BUILTIN_MAPPING_HELD_KEY, None)
        st.session_state.pop(BUILTIN_MAPPING_RESTORE_KEY, None)
    if mapping_problems:
        # A required column is still unmapped. Rather than halt the whole app
        # (which would hide the data the user needs to choose the mapping), show the
        # raw tables on the Data page, right under the still-editable Column
        # mapping section — and, from any other view, say where that page is.
        with unmapped_slot:
            _render_unmapped_view(raw_words_df, raw_fixations_df, mapping_problems)
        # Give the reader a way into the editor from the current dataset.
        if workspace_open and current_page.open and not editing:
            with setup_body_slot:
                _render_dataset_load_failure(
                    dataset_display_name(_dataset_owner), mapping_problems
                )
        # The mapping panels on ✏️ Edit dataset are a draft until ✅ Save
        # changes, and the dataset keeps the mapping that cannot load — so the
        # editor needs its Save here too, or a field fixed there never applies.
        if data_view and editing and mapping_editor_rendered:
            _render_builtin_editor_footer(editor_footer_slot)
        _render_offpage_setup_notice(data_view)
        _finish_page(tutorial_context)
        _render_datasets_table(None, None, None)
        _end_loading()
        return

    # Local/desktop users can attach stimulus screenshots without adding an
    # image_path column to their data, from the folder saved with the open
    # dataset (the add screen's and ✏️ Edit dataset's *Stimulus
    # images*), resolved before filtering and plotting so every view draws it.
    # It stays out of public deployments and share links because it is
    # machine-local filesystem information; the same resolver is available
    # through the API and CLI for reproducible headless renders.
    # The demo standing in for a missing corpus draws the demo's own folder,
    # not the corpus' (the annotations follow the same rule).
    images_owner = (
        DEMO_CHOICE if st.session_state.get(_PLACEHOLDER_SHOWN_KEY) else _dataset_owner
    )
    images_unresolved = (words_df, fixations_df)
    stimulus_images = StimulusImages(words_df, fixations_df)
    if local_filesystem_enabled():
        stimulus_images = with_dataset_stimulus_images(
            images_owner, words_df, fixations_df
        )
        words_df, fixations_df = stimulus_images.words, stimulus_images.fixations
    # Without a mapping problem, every source has loaded both tables.
    assert words_df is not None and fixations_df is not None

    # Optional raw gaze: the Upload source already mapped + normalized it above;
    # every other source loads it here (bundled demo sample, OneStop uploader).
    if raw_gaze_df is None:
        raw_gaze_df = load_raw_gaze_data(
            data_choice, host=data_location_slot, notices=notices
        )

    if preproc_settings["enabled"]:
        fixations_df, preproc_report = preprocess_fixation_stage(
            words_df, fixations_df, preproc_settings
        )
        st.session_state["_preprocessing_report"] = preproc_report
        st.session_state["_preprocessing_settings"] = dict(preproc_settings)
        suspicious = (
            preproc_report[
                preproc_report["suspicious_word_load"].fillna(False).astype(bool)
            ]
            if "suspicious_word_load" in preproc_report
            else preproc_report.iloc[0:0]
        )
        if not suspicious.empty:
            with view_notices:
                st.warning(
                    f"Data quality: {plural(len(suspicious), 'trial')} put at least 12 "
                    "fixations on one word. Check stimulus alignment or line "
                    "assignment."
                )
    else:
        st.session_state["_preprocessing_report"] = pd.DataFrame()
        st.session_state["_preprocessing_settings"] = dict(preproc_settings)

    # If the selected corpus isn't on disk, say so here — in the main
    # area, where the (demo) plot the user is actually looking at is — rather than
    # leaving it to a line on the 🗂️ Data page they may never open.
    with view_notices:
        _render_dataset_unavailable()

    # Whole-dataset frames, captured BEFORE the trial-filter funnel —
    # exporting the whole dataset from the Export subtab uses these,
    # ignoring the current filters.
    words_all, fixations_all = words_df, fixations_df
    raw_gaze_all = raw_gaze_df
    metadata_keys = None
    if (
        data_view
        or metadata_mod.active(metadata_mod.Grain.PARTICIPANT) is not None
        or metadata_mod.active(metadata_mod.Grain.TEXT) is not None
    ):
        metadata_keys = metadata_readings(words_all, fixations_all, raw_gaze_all)
        _refresh_participant_metadata(metadata_mod.participant_ids(metadata_keys))

    # The dataset is loaded and normalized — one line saying *what*, and
    # only when it changes. A rerun re-executes all of this, so an unconditional
    # log here would print on every widget touch anywhere in the app.
    log_state_change(
        "dataset",
        (str(data_choice), len(words_all), len(fixations_all)),
        "Dataset ready",
        source=data_choice,
        words=len(words_all),
        fixations=len(fixations_all),
    )

    # Does one `trial_id` actually cover several readings? A Trial ID mapping
    # that under-specifies concatenates them, and the figure renders as an
    # ordinary scanpath with a lot of regressions — nothing looks wrong. Run on
    # the *unfiltered* frames: this is a property of the mapping, not of the
    # current filter. The full evidence is under ✏️ Edit dataset → Trial
    # identity; the verdict is raised once, below.
    # Screen a sample by default; the Data page's "Check every trial"
    # button sets this flag, which is what asks for the full census.
    identity_sample = (
        None if st.session_state.get(TRIAL_IDENTITY_FULL_KEY) else TRIAL_IDENTITY_SAMPLE
    )
    identity_report = _cached_trial_identity_report(
        words_all,
        fixations_all,
        cache_key=(frame_fingerprint(words_all), frame_fingerprint(fixations_all)),
        sample_trials=identity_sample,
    )
    st.session_state["_trial_identity_report"] = identity_report
    identity_warning = trial_identity_warning(identity_report)
    # An empty (or unjoinable) words frame beside healthy fixations is
    # a legitimate *fixations-only* dataset only when no words table was loaded
    # at all — otherwise it is a mapping that joins on nothing, and the figure
    # just draws without text. A warning, not an error: the fixations are still
    # worth drawing, but the silence has to go.
    if (st.session_state.get("_active_column_mapping") or {}).get(
        "words"
    ) and _cached_words_join_nothing(
        words_all,
        fixations_all,
        cache_key=(frame_fingerprint(words_all), frame_fingerprint(fixations_all)),
    ):
        notices.warning(WORDS_JOIN_NOTHING_WARNING)
    # The verdict is raised **once, where the mapping was chosen** — right after
    # ✅ Add dataset or ✅ Save changes — rather than as a page-wide banner
    # standing above every view for as long as the dataset is loaded. Both flows
    # arm a `dialogs.LoadedDialog`; the report they are asking about is the one
    # just computed above, on the frames those buttons produced.
    # A check whose dataset is no longer the open one says nothing: the frames
    # and the verdict here are the open dataset's.
    if isinstance(asked := dialogs.armed(), dialogs.LoadedDialog):
        dialogs.close()
        if asked.token == data_choice:
            _show_loaded_dialog(asked, identity_warning, words_all, fixations_all)
        # The wizard leaves the page scrolled to wherever its footer was —
        # the bottom of the overview. Bring the list of datasets, the new one
        # now Current in it, back to the top.
        if asked == dialogs.DatasetAdded(data_choice) and data_view:
            with page_scroll_slot:
                embed_html_iframe(
                    _scroll_to_section_script(DATA_OVERVIEW_KEY), height=0
                )

    # Trial-level filtering / grouping: narrow by participant, by condition
    # (Hunting/Gathering, difficulty, first/repeated reading, correctness), and by
    # annotation state (favorites / tags) before anything downstream sees the
    # data. The controls live in the views' filter panel
    # (`analysis_pool.render_pool_filters` → render_trial_filters); here we just read
    # the last selection from session_state so filtering stays global across
    # every view.
    if dataset_card is not None and dataset_card.steps:
        dataset_card.step(len(dataset_card.steps) - 1)  # Building the trial list
    filter_frames = (
        *pool_filter_frames(words_all, fixations_all, raw_gaze_all),
        raw_gaze_all,
    )
    trial_filters = read_trial_filters(frames=filter_frames)
    # Each narrowing below makes new frames every rerun while a filter
    # is on. `assign_derived` names them by their inputs and settings, so the
    # caches downstream are keyed without hashing the whole pool each time.
    pool = (words_df, fixations_df)
    selected = select_trials_cached(
        words_df, fixations_df, trial_filters, slot="trial_filters"
    )
    words_df, fixations_df = selected.words, selected.fixations
    assign_derived(
        (words_df, fixations_df),
        "filter_trials",
        pool,
        trial_filters.select_params(),
    )
    if selected.conflicts:
        # A reading whose two tables disagree about a filtered field is
        # left out of the pool, never decided for one table — and said so.
        notices.warning(
            trial_filter_conflict_note(
                selected.conflicts, active_all(st.session_state).label
            ),
            icon=ICONS["warning"],
        )
    # A trial-grain metadata narrowing is already `(participant_id, trial_id)`
    # keys, so it applies through `filter_to_keys` rather than `filter_trials`
    # — the table is never broadcast onto the frames, the metadata tables' rule
    # at every grain. `None` means no constraint; an empty set legitimately
    # narrows to nothing.
    # The samples table is narrowed by participant like the other two —
    # narrowing it only through them (the participant and trial lists the
    # filtered words/fixations still hold, below) would do nothing on a
    # raw-gaze-only dataset. The condition filters reach it only when it is the
    # dataset's only table — they are offered from its own columns then
    # (`tabs.render_single_trial_tab` → `_render_filters`); beside fixations
    # they name *their* columns, and a raw-gaze column of the same name (a
    # `text_id` that merely mirrors the trial id) means something else.
    raw_gaze_df = narrowed_raw_gaze(
        raw_gaze_df,
        trial_filters,
        by_condition=words_all.empty and fixations_all.empty,
    )
    words_df, fixations_df = filter_to_keys_cached(
        words_df,
        fixations_df,
        trial_filters.readings,
        slot="trial_metadata_filter",
        digest=trial_filters.readings_digest,
    )
    # The raw-gaze samples table has to travel through the same annotation
    # filter as words + fixations, or a sample row for an unstarred trial
    # survives "⭐ Favorites only" — which would also keep the all-three-empty
    # guard below from ever firing, leaving the empty-pool panel unreachable.
    raw_gaze_scoped = raw_gaze_df
    if trial_filters.annotations and not (
        fixations_df.empty and words_df.empty and raw_gaze_scoped.empty
    ):
        # Trials live in fixations normally; for words-only datasets the words
        # frame carries them, and for raw-gaze-only ones the samples table —
        # union all three so every frame's trials get judged by the filter.
        sample_key = frame_fingerprint(raw_gaze_df)
        sample_trials = raw_gaze_trial_keys(raw_gaze_df, cache_key=sample_key)
        # Both steps read every row of both frames, so each is kept until its
        # inputs change: a click elsewhere must not mask the corpus again.
        pool_key = (frame_fingerprint(words_df), frame_fingerprint(fixations_df))
        present_keys = frame_cache(
            "annotation_filter_readings",
            (*pool_key, sample_key),
            lambda: trial_keys(words_df) | trial_keys(fixations_df) | sample_trials,
        )
        kept = set(filter_keys(list(present_keys), **trial_filters.annotations))
        kept_digest = set_digest(kept)  # once: the set can be the whole corpus
        words_df, fixations_df = filter_to_keys_cached(
            words_df, fixations_df, kept, slot="annotation_filter", digest=kept_digest
        )
        if not sample_trials.issubset(kept):
            raw_gaze_scoped = frame_cache(
                "raw_gaze_annotations",
                (sample_key, kept_digest),
                lambda: filter_frame_to_keys(raw_gaze_df, kept),
            )
        else:
            # Every sample's reading is kept: no copy of the samples to hold.
            forget_frame_cache("raw_gaze_annotations")
    else:
        # The filtered copies of the pool are not kept once the filter is off.
        for slot in ANNOTATION_FILTER_SLOTS:
            forget_frame_cache(slot)

    # Apply filters (participant/trial/text selection). For a raw-gaze-only
    # dataset (no words/fixations) derive the participant/trial options from the
    # raw gaze so it isn't filtered away (filter_raw_gaze drops on empty lists).
    filters = default_filters(
        words_df, fixations_df if not fixations_df.empty else raw_gaze_scoped
    )
    words_filtered, fixations_filtered = filter_data(words_df, fixations_df, filters)
    assign_derived(
        (words_filtered, fixations_filtered),
        "filter_data",
        (words_df, fixations_df),
        filters,
    )

    # The samples of the trials in the pool — and of every trial only the raw
    # gaze has, which no filter on the other two tables can speak for (keeping
    # only the participants and trials those tables list would drop a
    # samples-only trial from any dataset with fixations).
    if not raw_gaze_scoped.empty:
        raw_gaze_filtered = raw_gaze_in_pool(
            raw_gaze_scoped,
            words_all,
            fixations_all,
            words_filtered,
            fixations_filtered,
            # A trial only the samples have has no value for a condition
            # the other two tables decided, so a category leaves it out.
            keep_unknown=selected.selection is None or selected.selection.keeps_unknown,
        )
        if raw_gaze_filtered.empty:
            # Informational, not an error: the loaded raw-gaze samples just
            # don't cover any trial in the current filter (raw gaze typically
            # exists for only a subset of trials). The overlay is optional.
            notices.caption(
                f"{ICONS['info']} The loaded raw gaze ({len(raw_gaze_all):,} rows) doesn't "
                "overlap the current trial filter, so the raw-gaze overlay is "
                "unavailable."
            )
    else:
        raw_gaze_filtered = pd.DataFrame()

    # Check for empty data after filtering. A single empty frame is fine
    # (words-only / fixations-only / raw-gaze-only datasets); all empty means the
    # filters removed everything.
    empty_pool = (
        words_filtered.empty and fixations_filtered.empty and raw_gaze_filtered.empty
    )
    if empty_pool:
        if (
            data_choice == AUTHOR_CHOICE
            and active_view == _VIEW_CORPUS
            and words_all.empty
            and fixations_all.empty
        ):
            render_data_source_picker(host=view_notices)
            view_notices.info(
                "The drawing is empty. Choose another dataset or add fixations on the Scanpath page."
            )
        elif not _nothing_to_stand_in():
            with view_notices:
                _render_empty_after_filtering(
                    words_all, fixations_all, trial_filters, filter_frames
                )
                _render_inclusion_report(
                    words_all, fixations_all, raw_gaze_all, None, trial_filters
                )
        dataset_has_rows = any(
            not frame.empty for frame in (words_all, fixations_all, raw_gaze_all)
        )
        if not data_view or not dataset_has_rows:
            if task_help_requested and dataset_has_rows:
                before_filters, _, _ = build_combo_options(
                    combo_source(fixations_all, words_all, raw_gaze_all)
                )
                tutorial_context["unfiltered"] = build_tutorial_context(
                    words_all, fixations_all, before_filters
                )
            _finish_page(tutorial_context)
            _render_datasets_table(words_all, fixations_all, raw_gaze_all)
            _end_loading()
            return

    # Build trial combinations for selection UI — from fixations normally, then
    # words (words-only datasets), then raw gaze (raw-gaze-only datasets), plus
    # any trial only the raw gaze has (`trial_picker.combo_source`).
    if empty_pool:
        # A dataset can still be inspected and edited when the plot has no trials.
        combos = pd.DataFrame(columns=["participant_id", "trial_id", "text_id"])
    else:
        combos, _, _ = build_combo_options(
            combo_source(fixations_filtered, words_filtered, raw_gaze_filtered)
        )
    # The *one* place the metadata tables are joined onto anything.
    # `combos` is one row per trial (tens to thousands), so this is a cheap
    # projection rather than a broadcast across every fixation
    # — and it is enough: trial sorting, the trial labels and everything else
    # downstream discovers its columns from this frame, with no allowlist to
    # extend per surface.
    combos = metadata_mod.joined_trials(
        combos,
        {grain: metadata_mod.active(grain) for grain in metadata_mod.Grain},
        metadata_keys,
    )

    # Land a shared/deep link on its exact `?trial_id=` (once) now that combos
    # exist — see _apply_url_trial_selection. Runs before the rail/tab widgets
    # render so the seeded selection is picked up as their initial value.
    # A link the pool cannot answer — its reader filtered out, or a trial id
    # several readers share with none named — is reported, and not retried.
    if missed_link := _apply_url_trial_selection(combos):
        notices.warning(missed_link, icon=ICONS["warning"])
    # Same hop, from inside the app: a "go to this trial" button in a Corpus
    # Analysis table parks its request in a callback (before combos exist) and
    # it is applied here — see url_state.request_trial.
    # A reading the pool cannot answer — its reader filtered out, say — is
    # reported, never replaced by another reader's trial of the same name.
    if missed := _apply_pending_trial_selection(combos):
        notices.warning(missed, icon=ICONS["warning"])

    # Restore settings from an uploaded settings file BEFORE the rail widgets
    # render, so they pick up the saved values (see _apply_url_preset for the
    # same preset-then-render mechanism). The uploader is 🔗 Share → Settings file's; its
    # file persists across reruns.
    _apply_uploaded_plot_config(combos, fixations_filtered, raw_gaze_filtered)

    # Canvas and visualization controls (the Scanpath rail). For a dataset whose
    # only gaze is samples, size the canvas from the gaze extent and turn the
    # raw-gaze layer on — it's the only gaze layer there, so the plot would
    # otherwise show no gaze at all. Decided once per dataset, on the
    # unfiltered frames; a link that names the layer decides it instead.
    raw_gaze_source_key = (data_choice, st.session_state.get("public_dataset_choice"))
    seed_raw_gaze_default(
        st.session_state,
        raw_gaze_source_key,
        samples_only=fixations_all.empty and not raw_gaze_all.empty,
        link_names_layer=lambda: link_sets(_RAW_GAZE_LAYER_KEY),
    )
    # The monitor/font/background panel lives in the Scanpath rail, so it is
    # *resolved* here (no widgets) and *rendered* later,
    # inside the rail, via the `canvas_renderer` below. Resolving first is what
    # keeps the Corpus view — which has no rail — on the same canvas + typography.
    canvas_geometry_frame = (
        fixations_filtered if not fixations_filtered.empty else raw_gaze_filtered
    )
    # The demo standing in for a missing corpus is drawn on the demo's screen:
    # its text runs past the corpus' (PoTeC's 1680×1050 would cut it off).
    canvas_choice = (
        DEMO_CHOICE if st.session_state.get(_PLACEHOLDER_SHOWN_KEY) else data_choice
    )
    (
        canvas_width,
        canvas_height,
        base_font_size,
        font_family,
        line_spacing,
        scale_text_to_boxes,
    ) = seed_canvas_state(words_filtered, canvas_geometry_frame, canvas_choice)

    def canvas_renderer(
        slot,
        text_host=None,
        *,
        render_text: bool = True,
        text_disabled: bool = False,
    ) -> None:
        """Render the canvas/text controls into the rail, in two places.

        The panel is split between two sections: the screen half into
        ``slot`` (📐 Figure) and the typography half into ``text_host``
        (📄 Stimulus → Text). One call, so each widget is created exactly once.
        With no ``text_host`` (the Corpus style panel) the typography rows are
        titled *Text* themselves, since no *Text* row precedes them there.
        """
        render_canvas_controls(
            words_filtered,
            canvas_geometry_frame,
            canvas_choice,
            slot=slot,
            text_host=text_host,
            render_text=render_text,
            text_disabled=text_disabled,
            text_section=None if text_host is not None else "Text",
        )

    # The visualization controls live in the Scanpath screen's right-hand rail
    # (tabs.render_single_trial_tab renders them via
    # controls.render_plot_controls with host=rail). The other views — and
    # 🔗 Share → Settings file — need the resolved settings, so read them from
    # session_state without rendering any widgets; the rail's widgets are the
    # source of truth and write the same keys.
    viz_settings = viz_settings_from_state(
        fixations_filtered,
        words=words_filtered,
        raw_gaze=raw_gaze_filtered,
    )

    # Whole-dataset combos (the Export subtab's *All*, and what the pool lines
    # count against), mirroring how `combos` is built from the filtered frames.
    combos_all, _, _ = build_combo_options(
        combo_source(fixations_all, words_all, raw_gaze_all)
    )

    tutorial_context = {"n_trials": len(combos)}
    if task_help_requested:
        tutorial_context = build_tutorial_context(
            words_filtered, fixations_filtered, combos
        )
        if len(combos) != len(combos_all):
            tutorial_context["unfiltered"] = build_tutorial_context(
                words_all, fixations_all, combos_all
            )
    if active_view != _VIEW_SCANPATH:
        sample_requested = (
            isinstance(dialogs.armed(), dialogs.TaskGuides)
            or st.session_state.get("tour_mode") == "spotlight"
        )
        _render_guides(
            tutorial_context,
            sample_requested
            and data_choice == DEMO_CHOICE
            and sample_replay_outside_scanpath(
                words_filtered, fixations_filtered, combos
            ),
        )

    # The load is done; the skeleton stays until the view has drawn its
    # controls and its first slow region opens (see `loading.card`).
    _finish_dataset_card(dataset_card, data_choice)

    # Dispatch the active view (top nav). Only one view body renders per run
    # — the nav persists the selection across reruns. render_single_trial_tab
    # writes _share_selection, which 🔗 Share → Settings file reads for the trial it
    # records.
    # The three things a log reader wants to correlate a slow rerun with
    # — which view, which trial, how narrow the pool is. One line each, only on
    # change (see `log_state_change`).
    log_state_change("view", active_view, "View", view=active_view)
    log_state_change(
        "filters",
        (len(words_filtered), len(fixations_filtered), len(combos)),
        "Filters applied",
        trials=len(combos),
        words=len(words_filtered),
        fixations=len(fixations_filtered),
    )

    view = _ViewInputs(
        data_choice=data_choice,
        # Typed as possibly missing where they are loaded, but already read
        # as frames above, where `combos_all` is built from them.
        words_all=cast("pd.DataFrame", words_all),
        fixations_all=cast("pd.DataFrame", fixations_all),
        raw_gaze_all=raw_gaze_all,
        words_filtered=words_filtered,
        fixations_filtered=fixations_filtered,
        raw_gaze_filtered=raw_gaze_filtered,
        combos=combos,
        combos_all=combos_all,
        trial_filters=trial_filters,
        viz_settings=viz_settings,
        canvas_width=canvas_width,
        canvas_height=canvas_height,
        base_font_size=base_font_size,
        font_family=font_family,
        line_spacing=line_spacing,
        scale_text_to_boxes=scale_text_to_boxes,
        canvas_renderer=canvas_renderer,
        mapping_editor_rendered=mapping_editor_rendered,
        on_reading_selected=lambda has_fixations: _render_guides(
            tutorial_context, has_fixations
        ),
    )
    if data_view:
        loading.release_page()
        # Library rows describe entire datasets. The current dataset's
        # overview describes the recordings left by the trial filters.
        trials_filtered = has_active_trial_filters()
        _render_datasets_table(
            words_all,
            fixations_all,
            raw_gaze_all,
            scope_note=dataset_table_scope_note(
                filtered=trials_filtered,
                stand_in_for=(
                    md_literal(
                        dataset_display_name(
                            str(
                                st.session_state.get("data_source_choice")
                                or data_choice
                            )
                        )
                    )
                    if st.session_state.get(_PLACEHOLDER_SHOWN_KEY)
                    else None
                ),
            ),
        )
        if editing:
            _editor_part(editor_part_data_slot, "edit_data")
            # Recording setup renders into its own numbered part rather than
            # trailing the mapping form. Same renderer, same state, different host.
            recording_body = _editor_part(setup_recording_slot, "edit_setup")
            with mapping_body_slot:
                _render_column_mapping_section(
                    editor_rendered=mapping_editor_rendered,
                    uploads_host=editor_uploads_slot,
                    setup_host=recording_body,
                    words=words_all,
                    fixations=fixations_all,
                )
            if local_filesystem_enabled():
                _render_editor_stimulus_images(
                    _editor_part(setup_stimulus_slot, "edit_stimulus"),
                    str(st.session_state.get("data_source_choice") or data_choice),
                    images_unresolved,
                    stimulus_images=stimulus_images,
                    images_owner=images_owner,
                )
            with _editor_part(setup_identity_slot, "edit_identity"):
                render_trial_identity_section()
            with setup_metadata_slot:
                _render_editor_metadata(metadata_keys)
            # And the screen's one commit at its foot, in the slot
            # reserved after every section it saves.
            _render_editor_footers(
                editor_footer_slot,
                data_choice,
                mapping_editor_rendered=mapping_editor_rendered,
            )
        if workspace_open and current_page.open and not editing:
            with setup_body_slot:
                _render_current_dataset(
                    _dataset_owner,
                    words=words_filtered,
                    fixations=fixations_filtered,
                    raw_gaze=raw_gaze_filtered,
                    words_all=words_all,
                    fixations_all=fixations_all,
                    raw_gaze_all=raw_gaze_all,
                    combos=combos,
                    combos_all=combos_all,
                )
    elif active_view == _VIEW_CORPUS:
        with view_area:
            _render_corpus_view(view)
    else:
        with view_area:
            _render_scanpath_view(view)

    # A view that never reached a slow region (no trial selected, an
    # empty view) still takes the skeleton down.
    loading.release_page()

    # Persist after all view/menu widgets have written their current values.
    # The helper fingerprints the session and is a no-op on unchanged reruns.
    save_local_state(st.session_state, app_url)
    # …then draw *Saved work*, so it reports the write that just
    # happened rather than the previous run's.
    _finish_page()


if __name__ == "__main__":
    from scanpath_studio.crash_report import run_app

    run_app()
