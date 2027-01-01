"""The Data page's panels on the current dataset: the Overview's counts and
averages, the Tables of the recordings and the Participants, Trials and Texts
tables, the Data checks, and the experimental derived tables.

The Scanpath view reads `render_data_health_notice` from here; nothing here
reads the view's module, so the import runs one way."""

from __future__ import annotations

import io
from collections.abc import (
    Hashable,
    Iterable,
    Mapping,
    Sequence,
)
from typing import (
    TYPE_CHECKING,
    Any,
)

import pandas as pd
import streamlit as st

from scanpath_studio.analysis.aggregation import (
    MEASURES,
)
from scanpath_studio.dataio import metadata as _metadata_mod
from scanpath_studio.dataio.column_names import EMPTY as EMPTY_NAMES
from scanpath_studio.dataio.column_names import (
    ColumnNames,
)
from scanpath_studio.dataio.column_names import active as active_column_names
from scanpath_studio.dataio.data import (
    PLACEHOLDER_PARTICIPANTS,
    FrameKey,
    brought_reading_measures,
    forget_frame_cache,
    frame_cache,
    frame_fingerprint,
    participant_placeholders,
    shareable_frame,
)
from scanpath_studio.dataio.dataset_overview import (
    STIMULUS_VERSIONS_COLUMN,
    Recordings,
    dataset_statistics,
    ids_from_data,
    stimuli_table,
    text_screens,
)
from scanpath_studio.dataio.multipart import COMBINED_SCREEN, SCREEN_ID, combined_rows
from scanpath_studio.figures import chart_axes
from scanpath_studio.shared.constants import (
    DATA_INSPECTION_KEY,
    DATA_RUN_SHEETS_KEY,
    data_checks_enabled,
    derived_analysis_tables_enabled,
    plural,
    preprocessing_enabled,
    upload_limit_mb,
)
from scanpath_studio.shared.icons import ICONS, md_literal
from scanpath_studio.ui.analysis_pool import (
    render_data_scope,
)
from scanpath_studio.ui.trial_filters_ui import chosen_eye, metadata_readings

if TYPE_CHECKING:
    import pyarrow as pa
    from streamlit.delta_generator import DeltaGenerator

    from scanpath_studio.dataio.data_health import HealthFinding
    from scanpath_studio.dataio.metadata import MetadataTable


def column_label_config(
    columns: Iterable[Hashable], names: ColumnNames
) -> dict[str, Any]:
    """Header labels for a table of canonical columns.

    The user's own names, and the app's columns marked, for every column whose
    label differs from its name. The frame itself stays canonical, so sorting
    and the lazy stream are untouched.
    """
    labels = names.option_labels(list(columns))
    return {
        column: st.column_config.Column(label=label)
        for column, label in labels.items()
        if label != str(column)
    }


def _render_raw_table(
    df: pd.DataFrame, caption: str | None = None, *, table: str | None = None
) -> None:
    """Render one of the raw Data Inspection tables, whole.

    ``lazy=True``: Streamlit keeps the frame on the app server and streams only
    the rows in view, so the user scrolls and sorts across the *whole* corpus,
    and a rerun does not ship the visible page to the browser again. Passed
    explicitly rather than left to the default: the default only kicks in above
    150 000 rows, and these are exactly the frames worth streaming well below
    that.

    There is deliberately no download button here: these are the *raw* frames,
    which carry passthrough columns like ``image_path`` that hold an absolute
    local path. Bulk export is the supported way out, and it strips those at its
    single chokepoint (``export.strip_local_paths``).
    """
    from streamlit.dataframe_util import convert_pandas_df_to_arrow_table

    names = active_column_names(st.session_state, table) if table else EMPTY_NAMES

    def display_source() -> tuple[pa.Table | pd.DataFrame, list[str]]:
        shown = shareable_frame(df, table=table)
        hidden = names.redundant_aliases(shown)
        order = [c for c in shown.columns if c not in hidden]
        # A lazy grid serves slices, but first needs the entire frame in Arrow
        # with a physical index. Keep that conversion for the three recordings.
        source = (
            convert_pandas_df_to_arrow_table(shown, preserve_index=True)
            if table
            else shown
        )
        return source, order

    if table:
        source, order = frame_cache(
            f"data_table_display_{table}",
            (frame_fingerprint(df), tuple(sorted(names.entries.items()))),
            display_source,
        )
    else:
        source, order = display_source()
    st.dataframe(
        source,
        hide_index=True,
        width="stretch",
        lazy=True,
        column_order=order,
        column_config=column_label_config(order, names),
    )
    if caption:
        st.caption(caption)


# Display order also determines the links at the top of Tables.
_RECORDING_TABLES = {
    "fixations": ("Fixations", "One row per fixation, with its position and duration."),
    "words": (
        "Words",
        "One row per word area, with its position and any supplied reading measures.",
    ),
    "raw_gaze": (
        "Raw gaze samples",
        "One row per eye-tracker sample, including samples with missing positions.",
    ),
}

# The sentence the Texts and Stimuli tables' caption adds when they have the
# column naming the screens readers saw differently.
STIMULUS_VERSIONS_NOTE = (
    "Each distinct set of word IDs and spellings appears with its readers. "
    "A missing word counts as a separate version."
)

_ENTITY_TABLES = {
    "participant": (
        "Participants",
        "One row per participant, with counts from their recordings.",
    ),
    "trial": (
        "Trials",
        "One row per participant and trial, with counts from that reading.",
    ),
    "text": (
        "Texts",
        "One row per text. Passages are assembled from the words when "
        "available, with the mean of each word feature over the words counted.",
    ),
}


DATA_TABLE_KEYS = (*_RECORDING_TABLES, *_ENTITY_TABLES)
_EMPTY_RECORDING = {
    "fixations": "This dataset has no fixations. Scanpath Studio does not infer fixations from raw gaze.",
    "words": "This dataset has no word areas. The Words table supplies their positions and sizes.",
    "raw_gaze": "This dataset has no raw gaze samples. Fixations and raw gaze are separate tables.",
}


@st.cache_data(show_spinner=False)
def _ids_from_data(
    kind: str,
    _words: pd.DataFrame,
    _fixations: pd.DataFrame,
    cache_key: Hashable,
    _raw_gaze: pd.DataFrame | None = None,
    screen: str | None = None,
) -> pd.DataFrame:
    """`dataset_overview.ids_from_data` for the Participants, Trials and Texts
    tables, cached on ``cache_key`` (the kind and the frames' fingerprints)
    and the Texts table's ``screen``; the frames themselves are passed
    un-hashed."""
    return ids_from_data(
        kind,
        Recordings(_words, _fixations, _raw_gaze),
        metadata_readings(_words, _fixations, _raw_gaze),
        lambda texts: _build_stimuli_table_cached(
            _words, cache_key, _reading_texts=texts, screen=screen
        ),
    )


#: The Texts table's screen picker: every screen of a text, or one of them.
TEXTS_SCREEN_KEY = "data_texts_screen"
_ALL_SCREENS = "All screens"


def _texts_screen(words: pd.DataFrame) -> str | None:
    """The screen the Texts table is limited to, from its picker, drawn when
    the texts have more than one screen; ``None`` for every screen."""
    screens = frame_cache(
        "data_text_screens", frame_fingerprint(words), lambda: text_screens(words)
    )
    if len(screens) < 2:
        return None
    if st.session_state.get(TEXTS_SCREEN_KEY) not in (None, _ALL_SCREENS, *screens):
        # A screen of another dataset: back to every screen.
        del st.session_state[TEXTS_SCREEN_KEY]
    choice = st.selectbox(
        "Screen",
        [_ALL_SCREENS, *screens],
        key=TEXTS_SCREEN_KEY,
        width=320,
        help="Count and average one screen of each text, such as its passage "
        "without the question after it.",
    )
    return None if choice == _ALL_SCREENS else choice


def _table_heading(key: str, label: str) -> None:
    row = st.container(horizontal=True, vertical_alignment="center")
    row.subheader(label, anchor=f"data-table-{key}", width="stretch")
    if key != "fixations":
        row.markdown("[Table index ↑](#data-table-index)", width="content")


def _table_links() -> None:
    with st.container(
        key="data_table_links", horizontal=True, vertical_alignment="center"
    ):
        st.subheader("Table index", anchor="data-table-index", width="content")
        for group, tables in (
            ("Recordings", _RECORDING_TABLES),
            ("Study details", _ENTITY_TABLES),
        ):
            links = " · ".join(
                f"[{label}](#data-table-{key})" for key, (label, _) in tables.items()
            )
            st.markdown(f"**{group}** — {links}", width="content")


def _has_unnamed_rows(derived: pd.DataFrame, recordings: Recordings) -> bool:
    """A supplied participant ID can have the same spelling as a placeholder."""
    ids = set(derived["Participant ID"])
    if ids.isdisjoint(PLACEHOLDER_PARTICIPANTS):
        return False
    frames = tuple(frame for frame in recordings if frame is not None)
    placeholders = frame_cache(
        "data_table_placeholders",
        tuple(frame_fingerprint(frame) for frame in frames),
        lambda: participant_placeholders(*frames),
    )
    return not ids.isdisjoint(placeholders)


def _render_raw_metadata_tab(
    kind: str,
    attached: MetadataTable | None,
    recordings: Recordings,
    *,
    filtered: bool,
) -> None:
    """Show the supplied metadata file, or summarize the IDs in the recordings."""
    words, fixations, raw_gaze = recordings
    label, description = _ENTITY_TABLES[kind]
    if attached is not None and not attached.frame.empty:
        note = f"From **{md_literal(attached.source_name)}**. One row per {kind}."
        if filtered:
            note += " This file includes all rows, regardless of the Scanpath filters."
        st.caption(f"{plural(len(attached.frame), 'row')} · {note}")
        _render_raw_table(attached.frame)
        return
    derived = _ids_from_data(
        kind,
        words,
        fixations,
        _raw_gaze=raw_gaze,
        cache_key=(
            kind,
            *(frame_fingerprint(frame) for frame in (words, fixations, raw_gaze)),
        ),
        screen=_texts_screen(words) if kind == "text" else None,
    )
    if derived.empty:
        st.caption(
            f"No {label.lower()} in the selected trials."
            if filtered
            else f"No {label.lower()} found."
        )
        return
    if kind == "participant" and _has_unnamed_rows(derived, recordings):
        description = "Rows without participant IDs are grouped together. The participant count is unknown."
    if STIMULUS_VERSIONS_COLUMN in derived.columns:
        description += " " + STIMULUS_VERSIONS_NOTE
    st.caption(f"{plural(len(derived), 'row')} · {description}")
    names = active_column_names(st.session_state, "fixations")
    st.dataframe(
        derived,
        hide_index=True,
        width="stretch",
        lazy=True,
        column_config=column_label_config(derived.columns, names),
    )


@st.cache_data(show_spinner="Building stimuli list…", show_time=True)
def _build_stimuli_table_cached(
    _words: pd.DataFrame,
    cache_key: Hashable,
    *,
    _reading_texts: pd.DataFrame | None = None,
    screen: str | None = None,
) -> pd.DataFrame:
    """`dataset_overview.stimuli_table`, cached on a cheap content fingerprint
    of the words frame (the frame itself is passed un-hashed via the underscore
    arg) so a rerun that doesn't change the data reuses the result."""
    del cache_key  # Only the cache reads it.
    return stimuli_table(_words, reading_texts=_reading_texts, screen=screen)


def _render_data_provenance() -> None:
    """Show a 'source / cohort / date / file mtime' banner above the Raw Data
    sub-tabs so reviewers can verify which OneStop export they're looking at.

    Only renders when ONESTOP_DATA_DIR is set (i.e. the OneStop local export is
    the active data source). For uploads / bundled demo, falls through silently.
    """
    from datetime import datetime

    from ..dataio.data import onestop_data_provenance

    # Honour the deep-link participant so the per-pid shard's mtime is shown.
    pid = st.session_state.get("single_participant")
    info = onestop_data_provenance(participant=pid)
    if not info:
        return

    def _fmt_mtime(ts: float | None) -> str:
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S") if ts else "—"

    cols = st.columns(4)
    cols[0].metric("Source", info.get("source", "—"))
    cols[1].metric("Cohort", info.get("cohort", "—"))
    cols[2].metric("Date", info.get("date", "—"))
    cols[3].metric("File last modified", _fmt_mtime(info.get("ia_shard_mtime")))

    with st.expander("Data provenance — full paths"):
        st.caption(f"`ONESTOP_DATA_DIR = {info.get('data_dir', '?')}`")
        st.caption(
            f"loaded from: **{info.get('loaded_from', '?')}**"
            + (f"  ·  participant `{pid}`" if pid else "")
        )
        if "ia_shard" in info:
            st.caption(
                f"IA file: `{info['ia_shard']}`  "
                f"·  modified `{_fmt_mtime(info.get('ia_shard_mtime'))}`"
            )
        if "fix_shard" in info:
            st.caption(
                f"Fixations file: `{info['fix_shard']}`  "
                f"·  modified `{_fmt_mtime(info.get('fix_shard_mtime'))}`"
            )


def _render_word_reading_measures(words: pd.DataFrame) -> None:
    measures = brought_reading_measures(words)
    if measures:
        labels = {m.column: m.label for m in MEASURES.values()}
        with st.expander(f"Reading measures in the Words table ({len(measures)})"):
            st.markdown("\n".join(f"- {labels[column]}" for column in measures))


@st.cache_data(show_spinner=False, max_entries=12)
def _combined_screen_note(_frame: pd.DataFrame, fingerprint: FrameKey) -> str:
    """Explain the difference from Overview for the displayed selection.

    Match multipart.counted_once without copying a raw-gaze table just to
    count its rows. A selection of combined screens alone has no repeats.
    """
    del fingerprint  # Only the cache reads it.
    mask = combined_rows(_frame)
    repeated = int(mask.sum())
    if not 0 < repeated < len(_frame):
        return ""
    screens = "combined screens"
    if SCREEN_ID in _frame and _frame.loc[mask, SCREEN_ID].eq("QA").all():
        screens = "combined question-and-answer screens"
    return (
        f"Overview counts {plural(len(_frame) - repeated, 'row')}. "
        f"The {screens} repeat {plural(repeated, 'row')} from the separate screens."
    )


def render_data_tables(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame,
    *,
    scope: str | None,
    show_filter_reset: bool = True,
    whole_dataset: tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame],
) -> None:
    """Show all six tables together with direct links to their headings."""
    _table_links()
    render_data_scope(
        scope, key="data_scope_tables", show_filter_reset=show_filter_reset
    )
    all_words, all_fixations, all_gaze = whole_dataset
    recordings = {
        "fixations": (fixations, all_fixations),
        "words": (words, all_words),
        "raw_gaze": (raw_gaze, all_gaze),
    }
    for key, (label, description) in _RECORDING_TABLES.items():
        frame, whole = recordings[key]
        with st.container(key=f"data_table_{key}"):
            _table_heading(key, label)
            if key == "words":
                _render_word_reading_measures(frame)
            if frame.empty:
                if whole.empty:
                    forget_frame_cache(f"data_table_display_{key}")
                st.caption(
                    "No rows match the Scanpath filters."
                    if not whole.empty
                    else _EMPTY_RECORDING[key]
                )
                continue
            count = plural(len(whole), "row")
            if len(frame) != len(whole):
                count = f"{len(frame):,} of {count}"
            caption = f"{count} · {description}"
            if COMBINED_SCREEN in frame:
                note = _combined_screen_note(frame, frame_fingerprint(frame))
                if note:
                    caption += f"  \n{note}"
            st.caption(caption)
            _render_raw_table(frame, table=key)
    attachments = map(_metadata_mod.active, _metadata_mod.Grain)
    for (key, (label, _)), attached in zip(
        _ENTITY_TABLES.items(), attachments, strict=True
    ):
        with st.container(key=f"data_table_{key}"):
            _table_heading(key, label)
            _render_raw_metadata_tab(
                key,
                attached,
                Recordings(words, fixations, raw_gaze),
                filtered=bool(scope),
            )
    if derived_analysis_tables_enabled():
        _render_derived_tables(words, fixations, raw_gaze)


@st.cache_data(show_spinner="Computing dataset statistics…", show_time=True)
def _dataset_statistics(
    _words: pd.DataFrame,
    _fixations: pd.DataFrame,
    _raw_gaze: pd.DataFrame,
    cache_key: Hashable,
) -> dict[str, Any]:
    """`dataset_overview.dataset_statistics`, cached on ``cache_key``."""
    del cache_key  # Only the cache reads it.
    return dataset_statistics(_words, _fixations, _raw_gaze)


@st.cache_data(show_spinner="Building the derived analysis tables…", show_time=True)
def _c_derived_tables(
    _words: pd.DataFrame,
    _fixations: pd.DataFrame,
    _raw_gaze: pd.DataFrame,
    words_fingerprint: FrameKey,
    fixations_fingerprint: FrameKey,
    raw_gaze_fingerprint: FrameKey,
    pixels_per_degree_value: float | None,
) -> dict[str, Any]:
    """The seven derived tables (stimuli, sentences, saccades, trial summary,
    participant summary, characters, cleaning report), built once per dataset.

    Reopening the derived tables reuses their results while the three frames
    and the recording setup's pixels-per-degree value agree.
    """
    from scanpath_studio.analysis.aggregation import derived_tables

    del fixations_fingerprint, raw_gaze_fingerprint  # Only the cache reads them.
    derived = derived_tables(
        _words,
        _fixations,
        raw_gaze=_raw_gaze,
        pixels_per_degree=pixels_per_degree_value,
    )
    return {
        "Stimuli": _build_stimuli_table_cached(_words, words_fingerprint),
        "Sentences": derived["sentence_measures"],
        "Saccades": derived["saccades"],
        "Trial summary": derived["trial_summary"],
        "Participant summary": derived["reader_summary"],
        "Characters": derived["characters"],
        "Cleaning report": derived["cleaning_qa"],
    }


def _format_spread_number(value: object, *, decimals: int = 2) -> str:
    """One spread figure, as a reader would write it.

    Whole numbers lose their decimals — "12 trials per participant" is the fact,
    and "12.00" spends three characters saying the data is not fractional. A
    missing value is an em dash rather than ``nan``: the row exists because the
    metric does, and an empty source frame is not a number.
    """
    if value is None or not isinstance(value, (int, float)) or pd.isna(value):
        return "—"
    number = float(value)
    if abs(number - round(number)) < 0.005:
        return f"{round(number):,}"
    return f"{number:,.{decimals}f}"


def _format_spread_mean(value: object) -> str:
    """The headline figure on a spread metric — rounded.

    All three metrics count things (trials, fixations, words), so "133.71
    fixations per trial" spends two decimals on a precision the quantity does
    not have. Below 10 one decimal is kept: a mean of 0.4 rounded to 0 reads as
    "none", which is a different claim.
    """
    if value is None or not isinstance(value, (int, float)) or pd.isna(value):
        return "—"
    number = float(value)
    if abs(number) < 10 and abs(number - round(number)) >= 0.005:
        return f"{number:,.1f}"
    return f"{round(number):,}"


def _spread_help(row: dict[Any, Any]) -> str | None:
    """The spread behind one mean, for that metric's own ❔.

    On the card's hover rather than its face: the mean is what the row is read
    for, and the standard deviation and range are the follow-up question. Also
    where the caveat lives — the statistics describe what the current filters
    left, not the whole dataset.
    """
    std = _format_spread_number(row.get("Std"))
    low = _format_spread_number(row.get("Min"), decimals=0)
    high = _format_spread_number(row.get("Max"), decimals=0)
    pieces = []
    if std not in ("—", "0"):
        pieces.append(f"± {std} SD")
    if low != high and "—" not in (low, high):
        pieces.append(f"range {low}–{high}")
    spread = " · ".join(pieces) if pieces else "Same count in each group"
    grouping = {
        "Trials per participant": "Includes participants with a selected trial.",
        "Fixations per trial": "Includes trials with fixation rows.",
        "Words per trial": "Includes trials with word rows.",
        "Gaze samples per trial": "Includes trials with gaze samples.",
    }
    return f"{spread}. {grouping[row['Metric']]}"


def _render_spread_cards(spread: pd.DataFrame) -> None:
    if spread is None or spread.empty:
        return
    with st.container(key="data_averages"):
        st.markdown("#### Averages")
        grid = st.grid(3, min_column_width=184, gap="small")
        for row in spread.to_dict("records"):
            grid.metric(
                row["Metric"], _format_spread_mean(row["Mean"]), help=_spread_help(row)
            )


def _inspect_table(table: str) -> None:
    st.session_state["_data_table_target"] = table
    st.session_state[DATA_INSPECTION_KEY] = "Tables"


#: The Participants card's hover text when the data names no participants.
_UNNAMED_PARTICIPANTS_HELP = (
    "The data has no participant column, so its readers can't be told apart."
)


def render_dataset_summary(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame,
    *,
    scope: str | None,
    show_filter_reset: bool = True,
) -> None:
    """Overview of the selected trials, their typical size and their source tables."""
    stats = _dataset_statistics(
        words,
        fixations,
        raw_gaze,
        cache_key=tuple(
            frame_fingerprint(frame) for frame in (words, fixations, raw_gaze)
        ),
    )
    render_data_scope(
        scope, key="data_scope_stats", show_filter_reset=show_filter_reset
    )
    omitted = fixations.attrs.get("omitted_screens") if fixations is not None else None
    if omitted:
        with st.expander(f"Screens left out of this dataset ({len(omitted):,})"):
            st.dataframe(
                pd.DataFrame(
                    omitted, columns=["Participant", "Trial", "Screen", "Missing table"]
                ),
                hide_index=True,
            )

    with st.container(key="data_totals"):
        size = st.grid(3, min_column_width=272, gap="small")
        for table, (label, _) in _ENTITY_TABLES.items():
            plural_key = f"{table}s"
            value = stats[f"n_{plural_key}"]
            card = size.container(
                border=True, horizontal=True, vertical_alignment="center"
            )
            card.metric(
                label,
                "Unknown" if value is None else f"{value:,}",
                icon=ICONS[plural_key],
                help=_UNNAMED_PARTICIPANTS_HELP if value is None else None,
            )
            card.button(
                f"View {label.lower()}",
                key=f"data_inspect_{table}",
                on_click=_inspect_table,
                args=(table,),
                size="small",
                wrap=True,
            )
    _render_spread_cards(stats["stats_df"])
    with st.container(key="data_recording_tables"):
        st.markdown("#### Eye-tracking data")
        with st.container(key="data_recording_header"):
            st.markdown("**Table** :gray[Rows] :gray[Trials with data]")
        for table, (label, _) in _RECORDING_TABLES.items():
            rows, covered = stats["recordings"][table]
            coverage = (
                f"{covered:,} of {stats['n_trials']:,}" if stats["n_trials"] else "—"
            )
            st.button(
                f"**{label}** :gray[{rows:,}] :gray[{coverage}]",
                type="tertiary",
                width="stretch",
                key=f"data_inspect_{table}",
                on_click=_inspect_table,
                args=(table,),
                help=f"Open the {label} table",
            )
        missing = stats["fixations_without_words"]
        if missing and stats["recordings"]["words"][1]:
            st.caption(f"{plural(missing, 'trial')} with fixations but no word rows.")
        if stats["n_combined_screens"]:
            st.caption(
                f"{plural(stats['n_combined_screens'], 'combined screen')} not counted "
                "here: their fixations and words are on the separate screens too."
            )
    if stats["screen_error"]:
        st.warning(stats["screen_error"])
    elif not stats["parts"].empty:
        with st.expander(f"Trial screens ({len(stats['parts']):,})"):
            st.caption("One row per screen within a participant’s trial.")
            st.dataframe(stats["parts"], hide_index=True, width="stretch")
    _render_data_provenance()


@st.cache_data(show_spinner=False, max_entries=8)
def _c_data_health(
    _words: pd.DataFrame | None,
    _fixations: pd.DataFrame | None,
    _raw_gaze: pd.DataFrame | None,
    key: Hashable,
) -> list[HealthFinding]:
    """`data_health.check_data_health`, once per dataset (keyed on fingerprints)."""
    from ..dataio.data_health import check_data_health

    del key  # Only the cache reads it.
    return check_data_health(_words, _fixations, _raw_gaze)


#: How a health finding names the rows of each table.
_HEALTH_ROW_NOUN = {"fixations": "fixation", "words": "word", "raw_gaze": "raw-gaze"}

#: A data check is worth a notice on the Scanpath view when it flags more
#: than this share of its table's rows. A few 0 ms fixations or a missing
#: position are ordinary in a recording, and stay on the Data page; most of a
#: table flagged is a column mapped to the wrong field or a broken export.
SERIOUS_HEALTH_SHARE = 0.5


def _dataset_health_findings(
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    raw_gaze: pd.DataFrame | None,
) -> list[HealthFinding]:
    """`_c_data_health` under the key the Data page's *Data checks* uses, so
    the Scanpath view and the Data page share one run."""
    return _c_data_health(
        words,
        fixations,
        raw_gaze,
        (
            frame_fingerprint(words),
            frame_fingerprint(fixations),
            frame_fingerprint(raw_gaze),
        ),
    )


def serious_health_lines(findings: Iterable[HealthFinding]) -> list[str]:
    """One line per *warning* finding that flags most of its table's rows
    (`SERIOUS_HEALTH_SHARE`), leaving out the report-only checks
    (`data_health.REPORT_ONLY_CHECKS`)."""
    from ..dataio.data_health import REPORT_ONLY_CHECKS

    lines = []
    for finding in findings:
        if finding.severity != "warning" or not finding.total_rows:
            continue
        if finding.check in REPORT_ONLY_CHECKS:
            continue
        if finding.rows <= SERIOUS_HEALTH_SHARE * finding.total_rows:
            continue
        noun = _HEALTH_ROW_NOUN.get(finding.table, finding.table)
        lines.append(
            f"**{finding.title}**: {finding.rows:,} of {finding.total_rows:,} "
            f"{noun} rows."
        )
    return lines


def figure_draws_positions(state: Mapping[Any, Any]) -> bool:
    """Whether the Scanpath figure places fixations by screen position: the
    replay always does, and a chart does when either axis is screen X or Y."""
    if state.get("single_animate"):
        return True
    return any(
        state.get(key, axis) in chart_axes.POSITION_FIELDS
        for key, axis in (("global_x_field", "x"), ("global_y_field", "y"))
    )


def render_data_health_notice(
    host: DeltaGenerator,
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    raw_gaze: pd.DataFrame | None,
    *,
    positions_drawn: bool = True,
) -> None:
    """A notice on the Scanpath view when the dataset fails a data check badly.

    The figure is drawn either way, and looks plausible: a duration mapped to
    a column of words draws every fixation at the smallest size. So when a
    check flags most of a table (`serious_health_lines`), say so above the
    plot. ``host`` is a slot drawn on every run. Without ``positions_drawn``
    (a chart with no screen axis) the checks on screen positions are left out,
    since that figure draws none.

    The notice is drawn in every build. Only when the Data checks panel is
    offered (`constants.data_checks_enabled`) does it point to 🗂️ Data
    Management → *Data checks*, where the rows are listed.
    """
    findings = _dataset_health_findings(words, fixations, raw_gaze)
    if not positions_drawn:
        findings = [
            f for f in findings if not set(f.columns) & set(chart_axes.POSITION_FIELDS)
        ]
    lines = serious_health_lines(findings)
    if not lines:
        return
    panel = data_checks_enabled()
    box = host.container(key="data_health_notice")
    box.warning(
        "Values in this dataset look wrong and may affect this figure.  \n"
        + "  \n".join(lines)
        + "  \n"
        + ("See **Data Management → Data checks** for the rows. " if panel else "")
        + "If a field is mapped to the wrong column, change it under **Edit "
        "dataset**, or remove the dataset and add its files again.",
        icon=ICONS["warning"],
    )
    if not panel:
        return
    from scanpath_studio.ui.app import open_dataset_panel

    box.button(
        "Open Data checks",
        icon=ICONS["view_data"],
        key="data_health_notice_open",
        on_click=open_dataset_panel,
        args=("Data checks",),
    )


def _attach_run_sheet(dataset: str, widget: str) -> None:
    file = st.session_state.get(widget)
    if file is None:
        return
    try:
        expected = pd.read_csv(
            io.BytesIO(file.getvalue()),
            dtype=str,
            keep_default_na=False,
            encoding="utf-8-sig",
        )
    except (UnicodeError, ValueError) as exc:
        expected = str(exc)
    st.session_state.setdefault(DATA_RUN_SHEETS_KEY, {})[dataset] = (
        file.name,
        expected,
    )


def _render_run_sheet(
    sheet: DeltaGenerator, dataset: str, frames: Mapping[str, pd.DataFrame | None]
) -> None:
    from ..dataio.study_checks import reconcile_run_sheet

    sheets = st.session_state.setdefault(DATA_RUN_SHEETS_KEY, {})
    if dataset not in sheets:
        sheet.markdown(
            "Compare the trials you planned with the ones in this dataset to find missing or unexpected recordings."
        )
        sheet.caption(
            "Use one row per planned trial. Replace the example IDs with the "
            "participant and trial IDs from your study plan."
        )
        template = "participant_id,trial_id\nP01,T01\nP01,T02"
        row = sheet.container(horizontal=True, vertical_alignment="center")
        row.code(template, language="csv")
        row.download_button(
            "Download template (CSV)",
            data=template + "\n",
            file_name="planned_trials.csv",
            mime="text/csv",
            key="planned_trials_template",
            icon=ICONS["download"],
            on_click="ignore",
        )
        widget = f"expected_readings_{dataset}"
        sheet.file_uploader(
            "Planned trials (CSV)",
            type=["csv"],
            key=widget,
            max_upload_size=upload_limit_mb(),
            help="For individual screens, add `screen_id`. For trials you planned to omit, add a reason in `planned_omission`.",
            on_change=_attach_run_sheet,
            args=(dataset, widget),
        )
        return
    name, expected = sheets[dataset]
    row = sheet.container(horizontal=True, vertical_alignment="center")
    row.markdown(md_literal(name), width="stretch")
    row.button(
        "Remove run sheet", key="remove_run_sheet", on_click=sheets.pop, args=(dataset,)
    )
    if isinstance(expected, str):
        sheet.error(f"Couldn’t read this CSV. {expected}")
        return
    try:
        report = reconcile_run_sheet(expected, frames)
    except ValueError as exc:
        sheet.error(str(exc))
        return
    counts = report["status"].value_counts()
    if not counts.empty:
        sheet.caption(
            " · ".join(f"{label} ({count:,})" for label, count in counts.items())
        )
    sheet.dataframe(report, hide_index=True)
    sheet.download_button(
        "Download comparison (CSV)",
        data=report.to_csv(index=False),
        file_name="run_sheet_reconciliation.csv",
        mime="text/csv",
        on_click="ignore",
    )


def render_data_health(
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    raw_gaze: pd.DataFrame | None,
    *,
    filtered: bool = False,
    dataset: str = "",
    open_trials: frozenset[tuple[str, str]] | None = None,
) -> None:
    """Checks on the current dataset for values that parsed but
    cannot be right — a fixation of 0 ms or less, a duration, onset or position
    that is not a finite number, a word box with no area, a per-screen screen
    size that cannot be used (`data_health`).

    Runs on the whole dataset, before the trial filters, cached per dataset, so
    a rerun costs a fingerprint lookup. Each finding names the dataset's own
    columns, counts rows and trials, quotes a few rows and says what
    the app does with them. Nothing is removed or changed.
    """
    from ..dataio.data_health import applicable_checks

    frames = {"words": words, "fixations": fixations, "raw_gaze": raw_gaze}
    checked = list(dict.fromkeys(c.topic for c in applicable_checks(frames)))
    findings = _dataset_health_findings(words, fixations, raw_gaze)
    with st.container(key="dataset_health"):
        results = st.container()
        sheet = st.expander(
            "Compare with planned trials (optional)",
            key="data_run_sheet",
            on_change="rerun",
        )
        if sheet.open:
            _render_run_sheet(sheet, dataset, frames)
    with results:
        st.subheader("Recording quality checks", anchor=False)
        scope = "Checks include all trials and leave the recordings unchanged."
        if eye := chosen_eye():
            eye_name = {"L": "left", "R": "right"}.get(eye, md_literal(eye))
            scope += f" Checks use the {eye_name} eye."
        if (
            fixations is not None
            and not fixations.empty
            and st.session_state.get("_preprocessing_settings", {}).get("enabled")
        ):
            scope += " Checks use preprocessed fixations."
        st.caption(scope)
        if not checked:
            st.info(
                "The available tables have no recording values that these checks can test."
            )
            return
        scope_note = (
            " These checks include trials hidden by the Scanpath filters."
            if filtered
            else ""
        )
        st.caption(
            "Checked "
            + (", ".join(checked[:-1]) + " and " if len(checked) > 1 else "")
            + checked[-1]
            + "."
            + scope_note
        )
        if not findings:
            st.success("No issues found in the values checked.")
            return
        _render_health_findings(findings)
        reviewable = [f for f in findings if f.rows and f.trials]
        review = st.expander(
            "Review affected readings",
            key="data_health_readings",
            on_change="rerun",
        )
        if review.open and reviewable:
            _render_affected_readings(review, reviewable, frames, open_trials)


def _render_health_findings(findings: Sequence[HealthFinding]) -> None:
    """One line per finding, warnings first, then each one's examples."""
    from ..dataio.column_names import active

    lines: dict[str, list[str]] = {"warning": [], "note": []}
    for finding in findings:
        names = active(st.session_state, finding.table)
        columns = ", ".join(f"`{names.label(c)}`" for c in finding.columns)
        kinds = ", ".join(f"{n:,} {k}" for k, n in finding.breakdown.items())
        noun = _HEALTH_ROW_NOUN.get(finding.table, finding.table)
        trials = f"{finding.trials:,} trial" + ("" if finding.trials == 1 else "s")
        lines[finding.severity].append(
            f"**{finding.title}**: {finding.rows:,} of {finding.total_rows:,} "
            f"{noun} rows in {trials} ({kinds}). Columns: {columns}."
        )
    if lines["warning"]:
        st.warning("  \n".join(lines["warning"]), icon=ICONS["warning"])
    if lines["note"]:
        st.caption("  \n".join(lines["note"]))
    with st.expander("Examples and effects on the figure"):
        st.caption(
            "Flagged rows stay in the data. The examples show how each issue affects the figure."
        )
        for finding in findings:
            names = active(st.session_state, finding.table)
            st.markdown(f"**{finding.title}**")
            st.caption(finding.consequence)
            if finding.examples:
                example = pd.DataFrame(list(finding.examples))
                st.dataframe(
                    example.rename(columns=names.label),
                    hide_index=True,
                    width="stretch",
                )


def _render_affected_readings(
    review: DeltaGenerator,
    reviewable: Sequence[HealthFinding],
    frames: Mapping[str, pd.DataFrame | None],
    open_trials: frozenset[tuple[str, str]] | None,
) -> None:
    """*Review affected readings*: one flagged reading at a time, with
    Previous and Next."""
    from ..dataio.column_names import active
    from ..dataio.data_health import affected_rows

    controls = review.grid(2, min_column_width=260)
    finding = controls.selectbox(
        "Data check",
        reviewable,
        format_func=lambda f: f.title,
        key="health_review_check",
    )
    source = frames[finding.table]
    if source is None:
        return
    rows = affected_rows(source, finding)
    keys = [c for c in ("participant_id", "trial_id", "screen_id") if c in rows]
    if not keys or rows.empty:
        return
    groups = rows.groupby(keys, sort=False, dropna=False).indices
    readings = list(groups)
    key = f"health_review_reading_{finding.check}"
    selected = controls.selectbox(
        " / ".join(c.removesuffix("_id").capitalize() for c in keys),
        readings,
        key=key,
        format_func=lambda reading: (
            " / ".join(map(str, reading))
            if isinstance(reading, tuple)
            else str(reading)
        ),
    )
    index = readings.index(selected)
    affected = rows.iloc[groups[selected]]
    position = f"{index + 1:,} of {len(readings):,}"
    count = plural(len(affected), "flagged row")
    if SCREEN_ID in keys:
        summary = f"Screen {position} across {plural(finding.trials, 'trial')} · {count} on this screen."
    else:
        summary = f"Reading {position} · {count} in this reading."
    review.caption(f"{summary} Values are in the normalized table's units.")

    def move(position: int) -> None:
        st.session_state[key] = readings[position]

    actions = review.container(horizontal=True, gap="small")
    actions.button(
        "Previous affected reading",
        disabled=index == 0,
        on_click=move,
        args=(index - 1,),
    )
    actions.button(
        "Next affected reading",
        disabled=index + 1 == len(readings),
        on_click=move,
        args=(index + 1,),
    )
    if open_trials is not None:
        _open_affected_reading_button(actions, affected, open_trials)
    review.dataframe(
        affected.rename(columns=active(st.session_state, finding.table).label),
        hide_index=True,
    )


def _open_affected_reading_button(
    actions: DeltaGenerator,
    affected: pd.DataFrame,
    open_trials: frozenset[tuple[str, str]],
) -> None:
    from scanpath_studio.ui.url_state import request_trial

    if not {"participant_id", "trial_id"} <= set(affected):
        return
    # Read each column separately so a numeric ID keeps its dtype alongside
    # floating-point positions.
    pair = str(affected["participant_id"].iloc[0]), str(affected["trial_id"].iloc[0])
    screen = affected[SCREEN_ID].iloc[0] if SCREEN_ID in affected else None
    description = "Open the selected reading in Scanpath View"
    if pd.notna(screen):
        description += ", on the affected screen"
    actions.button(
        "Open this reading",
        key="health_open_reading",
        icon=ICONS["view_scanpath"],
        disabled=pair not in open_trials,
        help=(
            description + "."
            if pair in open_trials
            else "This reading is outside the current Scanpath selection. Check the trial filters."
        ),
        on_click=request_trial,
        args=pair,
        kwargs={"screen_id": str(screen) if pd.notna(screen) else None},
    )


def _render_derived_tables(
    words_filtered: pd.DataFrame,
    fixations_filtered: pd.DataFrame,
    raw_gaze_filtered: pd.DataFrame,
) -> None:
    """Build the experimental tables when their disclosure is opened."""
    panel = st.expander(
        "Derived analysis tables", key="data_derived_tables", on_change="rerun"
    )
    if not panel.open:
        return
    with panel:
        from scanpath_studio.ui.dataset_setup import active_setup_snapshot

        # A screen or viewing distance assumed for display cannot establish
        # the visual angle or angular velocity of the recorded movements.
        setup = active_setup_snapshot()
        ppd = setup.measured_px_per_degree if setup is not None else None
        derived = _c_derived_tables(
            words_filtered,
            fixations_filtered,
            raw_gaze_filtered,
            frame_fingerprint(words_filtered),
            frame_fingerprint(fixations_filtered),
            frame_fingerprint(raw_gaze_filtered),
            ppd,
        )
        # *Cleaning report* is the preprocessing pipeline's own provenance table
        # — one row per trial saying what that stage excluded and why — so it
        # is shown only while preprocessing is enabled. The other six are
        # plain analysis tables (some live in `preprocessing.py`); they are
        # unaffected.
        if not preprocessing_enabled():
            derived = {k: v for k, v in derived.items() if k != "Cleaning report"}
        for tab, (label, table) in zip(st.tabs(list(derived)), derived.items()):
            with tab:
                if table.empty:
                    st.caption(
                        f"No {label.lower()} table is available for this selection."
                    )
                else:
                    if STIMULUS_VERSIONS_COLUMN in table.columns:
                        st.caption(STIMULUS_VERSIONS_NOTE)
                    _render_raw_table(table)
