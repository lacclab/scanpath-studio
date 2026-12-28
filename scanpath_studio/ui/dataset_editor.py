"""✏️ Edit dataset: the column mapping of a stored or built-in dataset, its
tables added or re-read from the kept files, the census and preview of what a
changed mapping does, the recording setup, and Save.

`app` opens and closes the screen and draws it through
`render_column_mapping_section`; nothing here reads the view modules."""

from __future__ import annotations

import html
import json
import logging
import warnings
from collections.abc import (
    Callable,
    Collection,
    Hashable,
    Iterable,
    Mapping,
    Sequence,
)
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from functools import partial
from typing import (
    TYPE_CHECKING,
    Any,
    NamedTuple,
    TypeVar,
)

import pandas as pd
import streamlit as st

from scanpath_studio.dataio.column_names import (
    CONVERTED,
    MAPPED,
    YOURS,
    ColumnNames,
    is_multipleye_entry,
    source_schema,
    stored_source_recipe,
)
from scanpath_studio.dataio.data import (
    IDENTITY_SCHEMA_FIELDS,
    READING_MEASURE_KEYS,
    SOURCE_FILE_COLUMN,
    FrameKey,
    ReadPlan,
    StimulusJoinWarning,
    aggregate_char_boxes,
    assign_fingerprint,
    compute_canvas_size,
    declared_screen_size,
    distinct_key_codes,
    drop_internal_columns,
    empty_fixations_frame,
    empty_words_frame,
    forget_frame_cache,
    frame_cache,
    frame_fingerprint,
    harmonize_frames_reporting,
    hashable_key,
    identity_text_plan,
    normalize,
    note_reading_texts,
    pop_read_notes,
    propose_fixation_schema,
    propose_raw_gaze_schema,
    propose_word_schema,
    read_tables,
    remap_normalized_frame,
    repeat_bases,
    schema_source_columns,
    screen_fractions,
    trial_id_series,
    trial_identity_scope,
    trial_identity_warning,
    trial_mapping_columns,
    unplaced_fixations_issue,
    user_columns,
    validate_fixation_schema,
    validate_raw_gaze_schema,
    validate_word_schema,
    verbatim_text_plan,
    vouch_for_frames,
)
from scanpath_studio.dataio.data_fields import (
    ALTERNATIVES,
    BROUGHT_MEASURES,
    FIELD,
    ROW_WORD_ORDER,
    SCREEN_SIZE_KEY,
    TABLE_SETTING_KEYS,
    UNIT_KEYS,
    TableKind,
    TableName,
    column_fields,
    unit_key,
)
from scanpath_studio.dataio.item_annotations import KINDS
from scanpath_studio.dataio.mapping_document import MappingDocument
from scanpath_studio.dataio.multipart import (
    ScreenGapWarning,
    screen_gap_warnings,
)
from scanpath_studio.dataio.source_tables import (
    AGGREGATE_STEP,
    HEAD_ROWS,
    KEPT_UPLOAD_KEY,
    Converted,
    DamagedCopy,
    KeptFile,
    KeptTable,
    KeptUpload,
    SourceTable,
    SourceTables,
    convert,
    file_columns,
    kept_upload,
    new_token,
    pack_files,
    plan_key,
    read_as_text,
    read_kept,
    read_kept_table,
    stored_entry,
)
from scanpath_studio.dataio.table_cleaning import mapped_without_codes
from scanpath_studio.dataio.text_files import TextFormat, format_settings
from scanpath_studio.shared import progress
from scanpath_studio.shared.constants import (
    DATA_PAGE_DIVIDER_GAP,
    DATASET_EDITOR_OPEN_KEY,
    FOCUS_MAPPING_KEY,
    SETUP_OVERRIDE_FOR_KEY,
    TRIAL_IDENTITY_FULL_KEY,
    UPLOAD_FILE_TYPES,
    WIZARD_FOOTER_DIVIDER_GAP,
    WORD_KEY,
    plural,
    upload_limit_mb,
)
from scanpath_studio.shared.icons import ICONS, md_literal
from scanpath_studio.shared.session_keys import (
    SETUP_PROVENANCE_STATE_KEY,
)
from scanpath_studio.ui import dialogs, loading, table_options_ui
from scanpath_studio.ui.dataset_registry import dataset_display_name
from scanpath_studio.ui.fields import (
    switch,
    title_parts,
)
from scanpath_studio.ui.mapping_ui import (
    FIX_FIELD_SPECS,
    RAW_GAZE_FIELD_SPECS,
    TOUCHED_FIELDS_KEY,
    WORD_FIELD_SPECS,
    column_mapping_in_state,
    column_mapping_ui,
    field_head,
    mapping_choices,
    mapping_sources,
    render_mapping_copy,
    time_unit_picker,
)
from scanpath_studio.ui.styles import mapping_menu_css
from scanpath_studio.ui.upload_ui import say_read_error, say_read_note
from scanpath_studio.ui.uploads import (
    admit_upload,
    forget_removed_file_format,
    upload_refused,
    upload_text_format,
)
from scanpath_studio.ui.widget_model import (
    discard_editor_value,
)

if TYPE_CHECKING:
    from contextlib import AbstractContextManager
    from types import ModuleType

    from streamlit.delta_generator import DeltaGenerator
    from streamlit.runtime.uploaded_file_manager import UploadedFile

    from scanpath_studio.dataio.experimental_setup import SetupSnapshot


_LOGGER = logging.getLogger(__name__)

# Field labels for the column-mapping summary, per source table, in its row
# order. The summary names the box's x/y plainly; the form adds "(top-left)"
# to tell them apart from the Edges.
_WORD_MAPPING_LABELS = {
    key: {"x": "Box x", "y": "Box y"}.get(key, FIELD[TableKind.WORDS, key].label)
    for key in (
        "participant",
        "trial",
        "word_id",
        "word_order",
        "text",
        "text_id",
        "line",
        "left",
        "right",
        "top",
        "bottom",
        "x",
        "y",
        "width",
        "height",
    )
}
_FIX_MAPPING_LABELS = {
    key: FIELD[TableKind.FIXATIONS, key].label
    for key in (
        "participant",
        "trial",
        "x",
        "y",
        "duration",
        "timestamp",
        "fixation_id",
        "text_id",
        "word_id",
    )
}
_RAW_GAZE_MAPPING_LABELS = {spec["key"]: spec["label"] for spec in RAW_GAZE_FIELD_SPECS}
_MAPPING_TABLES = [
    ("Words (interest areas)", "words", _WORD_MAPPING_LABELS),
    ("Fixations", "fixations", _FIX_MAPPING_LABELS),
    ("Raw gaze", "raw_gaze", _RAW_GAZE_MAPPING_LABELS),
]


def _column_mapping_rows(mapping: dict[str, Any]) -> list[dict[str, Any]]:
    """Flatten the stashed per-table schemas into one ``Table / Field / Mapped
    column`` row list, dropping unmapped fields and joining composite trial ids."""
    rows: list[dict[str, Any]] = []
    for table_label, schema_key, labels in _MAPPING_TABLES:
        schema = mapping.get(schema_key)
        if not schema:
            continue
        for field_key, label in labels.items():
            col = schema.get(field_key)
            if col is None:
                continue
            if field_key == "word_order" and col == ROW_WORD_ORDER:
                col = "Row order"
            elif isinstance(col, (list, tuple)):
                col = " + ".join(str(c) for c in col)
            rows.append(
                {"Table": table_label, "Field": label, "Mapped column": str(col)}
            )
    return rows


def _render_readonly_mapping_grid(rows: list[dict[str, Any]]) -> None:
    """Show a built-in source mapping in the add-dataset screen's field grid.

    Built-in mappings cannot be edited, but presenting them as label-over-value
    cells keeps the same visual grammar as the editable setup and remap screens.
    """
    tables: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        tables.setdefault(str(row["Table"]), []).append(row)
    for table, fields in tables.items():
        st.markdown(
            f'<div class="sps-readonly-map-table">{html.escape(table)}</div>',
            unsafe_allow_html=True,
        )
        for start in range(0, len(fields), 4):
            chunk = fields[start : start + 4]
            cells = st.columns(4, gap="small")
            for cell, row in zip(cells, chunk):
                field = html.escape(str(row["Field"]))
                value = html.escape(str(row["Mapped column"]))
                cell.markdown(
                    '<div class="sps-readonly-map-cell">'
                    f'<div class="sps-readonly-map-label">{field}</div>'
                    f'<div class="sps-readonly-map-value">{value}</div>'
                    "</div>",
                    unsafe_allow_html=True,
                )


# Field-key → canonical post-normalization column for each table. The remap
# editor seeds from these (the normalized frame's columns ARE these names) so it
# opens showing the current mapping. The word box always seeds x/y/width/height
# because normalization converts edge coordinates to origin+size.
_WORD_REMAP_CANON = {
    "participant": "participant_id",
    "trial": "trial_id",
    "word_id": "word_id",
    "word_order": "word_order",
    "text": "text",
    "text_id": "text_id",
    "line": "line_idx",
    "x": "x",
    "y": "y",
    "width": "width",
    "height": "height",
    # Each reading measure is stored under its canonical column.
    **{m.schema_key: m.column for m in BROUGHT_MEASURES},
}
_FIX_REMAP_CANON = {
    "participant": "participant_id",
    "trial": "trial_id",
    "x": "x",
    "y": "y",
    "duration": "duration_ms",
    "timestamp": "timestamp_ms",
    "fixation_id": "fixation_id",
    "text_id": "text_id",
    "word_id": "word_id",
    "landing_letter": "landing_letter",
    "landing_offset": "landing_offset_px",
}
_RAW_GAZE_REMAP_CANON = {
    "participant": "participant_id",
    "trial": "trial_id",
    "x": "x",
    "y": "y",
    "timestamp": "timestamp_ms",
    "text": "text",
    **{
        key: key
        for key in (
            "text_id",
            "word_id",
            "screen_id",
            "screen_index",
            "canvas_width",
            "canvas_height",
            "pupil_area",
            "pupil_diameter",
            "eye",
        )
    },
}
# (table_key, label, field_specs, canonical-map) for the editable remap form.
_REMAP_TABLES = [
    ("words", "Words (interest areas)", WORD_FIELD_SPECS, _WORD_REMAP_CANON),
    ("fixations", "Fixations", FIX_FIELD_SPECS, _FIX_REMAP_CANON),
    ("raw_gaze", "Raw gaze", RAW_GAZE_FIELD_SPECS, _RAW_GAZE_REMAP_CANON),
]
# Validators keyed by table — checked before a remap is applied.
_REMAP_VALIDATORS = {
    "words": validate_word_schema,
    "fixations": validate_fixation_schema,
    "raw_gaze": validate_raw_gaze_schema,
}


def active_stored_dataset() -> tuple[Any, ...] | None:
    """``(name, entry)`` for the active source when it's a stored upload, else
    ``None`` — gates the editable remap form to stored datasets only. The
    entry is the one the editor works on (`_editor_entry`)."""
    name = st.session_state.get("data_source_choice")
    entry = st.session_state.get("_datasets", {}).get(name)
    return (name, _editor_entry(str(name), entry)) if entry is not None else None


#: ``{dataset: copy signature}`` for the datasets whose copy of their files
#: could not be read this session for a reason that may pass — memory, a busy
#: disk: the editor works on their stored frames until the page is reloaded, and
#: the entry keeps its copy (`_drop_unreadable_copy`).
_KEPT_SET_ASIDE_KEY = "_kept_upload_set_aside"


def _copy_set_aside(name: str, entry: dict[str, Any]) -> bool:
    """Whether ``entry``'s copy of its files is set aside this session."""
    kept = kept_upload(entry)
    aside = st.session_state.get(_KEPT_SET_ASIDE_KEY) or {}
    return kept is not None and bool(aside.get(name) == kept.signature())


def _editor_entry(name: str, entry: dict[str, Any]) -> dict[str, Any]:
    """The stored dataset ``name``, ``entry``, as ✏️ Edit dataset works on it:
    without its copy of its files while that is set aside (`_copy_set_aside`)."""
    if _copy_set_aside(name, entry):
        return {k: v for k, v in entry.items() if k != KEPT_UPLOAD_KEY}
    return entry


def _remap_proposed(
    schema: dict[str, Any] | None,
    frame_columns: Iterable[Hashable],
    canon: dict[str, Any],
) -> dict[str, Any]:
    """Seed the remap editor from the stored schema: each field the dataset had
    mapped → its canonical column (present in the now-normalized frame), else
    ``None``. The word box (canon ``_WORD_REMAP_CANON``) always seeds its four
    geometry keys since normalize collapses any edge format to x/y/width/height."""
    cols = set(frame_columns)
    schema = schema or {}
    is_word_box = canon is _WORD_REMAP_CANON
    proposed: dict[str, Any] = {}
    for key, canonical in canon.items():
        if key == "word_order" and schema.get(key) == ROW_WORD_ORDER:
            proposed[key] = ROW_WORD_ORDER
        elif canonical not in cols:
            proposed[key] = None
        elif is_word_box and key in _BOX_ORIGIN_KEYS:
            proposed[key] = canonical
        elif key in READING_MEASURE_KEYS:
            # A stored measure column is what the dataset brought, even in a
            # dataset saved before measures had a mapping of their own.
            proposed[key] = canonical
        elif key == "text_id":
            # text_id always exists post-normalization (falls back to trial_id);
            # always seed it so a remap preserves text grouping instead of
            # collapsing every reading of a text into its own trial_id.
            proposed[key] = canonical
        elif key == "word_id" and schema.get(key) and WORD_KEY in cols:
            # Text Word IDs: the ids themselves, which the save numbers and
            # matches again, never the numbers the load gave them.
            proposed[key] = WORD_KEY
        else:
            proposed[key] = canonical if schema.get(key) else None
    return proposed


#: What a ✅ Save changes warned about (some readings found no word boxes,
#: or some screens have word boxes but no fixations), shown under the success
#: line on the screen the save returns to. Not a `_remap_*` key: those are
#: cleared when the save ends.
STIMULUS_JOIN_NOTICE_KEY = "_stimulus_join_notice"


_Built = TypeVar("_Built")


def _harmonize_noting_join(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    rewrites: list[Any] | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """``harmonize_frames``, keeping its ``StimulusJoinWarning`` and
    ``ScreenGapWarning`` for the page (`_noting_join`). The columns whose values it changed (``data.Rewrite``)
    go into ``rewrites``."""
    words, fixations, _join, changed = _noting_join(
        lambda: harmonize_frames_reporting(words, fixations)
    )
    if rewrites is not None:
        rewrites.extend(changed)
    return words, fixations


def _noting_join(build: Callable[[], _Built]) -> _Built:
    """``build()``, keeping a ``StimulusJoinWarning`` or ``ScreenGapWarning``
    it raises for the page.

    ✅ Save changes reruns as soon as it saves, so a warning would only reach
    the server's terminal; this parks its text under
    ``STIMULUS_JOIN_NOTICE_KEY`` for the next run instead. Any other warning
    is re-raised as it was."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        result = build()
    notices = []
    for record in caught:
        if issubclass(record.category, (StimulusJoinWarning, ScreenGapWarning)):
            notices.append(str(record.message))
        else:
            warnings.warn_explicit(
                record.message, record.category, record.filename, record.lineno
            )
    if notices:
        st.session_state[STIMULUS_JOIN_NOTICE_KEY] = notices
    return result


def _reading_keys(frame: object, columns: Iterable[str]) -> set[Any]:
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        return set()
    if not set(columns) <= set(frame.columns):
        return set()
    # Deduplicated before the text conversion: a raw-gaze table is samples.
    rows = frame[list(columns)].drop_duplicates().dropna().astype(str)
    return set(map(tuple, rows.to_numpy()))


def raw_gaze_identity_problem(
    raw_gaze: pd.DataFrame, entry: dict[str, Any]
) -> str | None:
    """Why a raw-gaze table cannot join this dataset, or ``None`` if it can.

    Samples are drawn under the scanpath of the reading — participant + trial,
    and the screen on a multipart dataset — they share, so a table that shares
    none with the dataset's fixations (else its word boxes) would attach and
    then never appear. Said before Save commits it, naming the fields to check.
    """
    parent = ["participant_id", "trial_id"]
    for table_key in ("fixations", "words"):
        frame = entry.get(table_key)
        if isinstance(frame, pd.DataFrame) and not frame.empty:
            break
    else:
        return None
    if not _reading_keys(raw_gaze, parent) & _reading_keys(frame, parent):
        return (
            "None of its trials match this dataset's: no sample has a "
            "participant and trial that appear in the "
            f"{TABLE_LABELS[table_key].split()[0]} table. Check that "
            "**Participant ID** and **Trial ID** name the same participants and "
            "trials, spelled the same way."
        )
    gaze_screens = (
        "screen_id" in raw_gaze.columns and raw_gaze["screen_id"].notna().any()
    )
    data_screens = "screen_id" in frame.columns and frame["screen_id"].notna().any()
    if gaze_screens and not data_screens:
        return (
            "It maps a **Screen ID**, but this dataset has no screens. Clear "
            "Screen ID, or add the dataset again with its screens mapped."
        )
    if gaze_screens and not (
        _reading_keys(raw_gaze, [*parent, "screen_id"])
        & _reading_keys(frame, [*parent, "screen_id"])
    ):
        return (
            "Its trials match, but none of its screens do. Check that "
            "**Screen ID** names the same screens as the dataset's."
        )
    return None


#: Set by ✅ Save changes' click to the dataset it saves; the save itself runs
#: at the foot of the editor (`render_dataset_editor_footer`, and
#: `app._render_builtin_editor_footer` for a built-in source). Dropped whenever
#: the editor is not on screen (`app.main`), so a request never outlives it.
REMAP_SAVE_KEY = "_remap_save_requested"


def request_remap_save(name: str) -> None:
    """✅ Save changes' ``on_click``. A callback runs before the page is drawn,
    when the mapping and setup captured are the previous run's, so a field
    changed in the same message as the click would be lost; the save waits
    for the foot of the editor, by which point this run has read every field.

    A click that lands after the editor closed (a second click while the
    first save reloads the dataset) records nothing."""
    if st.session_state.get(DATASET_EDITOR_OPEN_KEY):
        st.session_state[REMAP_SAVE_KEY] = name


def _apply_remap() -> None:
    """Re-derive the active stored dataset's frames under the edited mapping and
    overwrite the entry in place, once ✅ Save changes has asked for it.

    Reads the per-table schemas captured during render in
    ``_remap_pending_schemas`` and validates each present table. A dataset that
    kept its tables as uploaded is converted from them again
    (`_converted_entry`); one stored without them is re-derived from its
    normalized frames (`_remapped_entry`). ``app.main``'s stored-dataset branch
    then re-publishes the new frames + mapping on the rerun that
    follows."""
    st.session_state.pop(STIMULUS_JOIN_NOTICE_KEY, None)
    active = active_stored_dataset()
    if active is None:
        return
    name, stored = active
    added = _remap_added_tables(name)
    pending = _with_dataset_screen(
        name, stored, st.session_state.get("_remap_pending_schemas") or {}, added
    )
    problems = _remap_problems(stored, pending, added)
    if problems:
        st.session_state["_remap_problems"] = problems
        return
    st.session_state.pop("_remap_problems", None)
    new_entry = _remap_new_entry(name, stored, pending, added)
    if new_entry is None:
        return
    setup_payload = st.session_state.get("_remap_pending_setup")
    if isinstance(setup_payload, dict):
        new_entry["setup"] = dict(setup_payload)
    # A table the save made is known by its content, hashed the first time
    # it is asked for: a later Save that makes the same table again then hits
    # every cache this one filled. One it kept keeps its name.
    vouch_for_frames(
        tuple(new_entry.get(k) for k in ("words", "fixations", "raw_gaze"))
    )
    st.session_state["_datasets"][name] = new_entry
    if isinstance(setup_payload, dict):
        from scanpath_studio.ui.dataset_setup import (
            apply_dataset_values,
            upload_setup_values,
        )

        # The saved setup shows at once when the figure holds this dataset's;
        # another dataset's figure is left alone, and this one's applies when
        # it is next opened (`app.seed_canvas_state`).
        if st.session_state.get(SETUP_OVERRIDE_FOR_KEY) == name and (
            values := upload_setup_values(name)
        ):
            apply_dataset_values(name, values)
    from scanpath_studio.ui.app import commit_editor_staging

    commit_editor_staging(name)
    requested = str(st.session_state.get(EDITOR_NAME_FIELD_KEY) or "").strip()
    if requested:
        from scanpath_studio.ui.wizard import rename_dataset

        rename_dataset(name, requested)
    st.session_state["_remap_applied"] = name
    # Saving *is* the moment the Trial ID mapping is decided, so ask for the
    # trial-identity check's verdict on the frames this just re-derived.
    # `app.main` computes the report on the next run anyway; this only asks
    # it to be *said* — see `app._show_loaded_dialog`.
    dialogs.arm(dialogs.MappingSaved(name))
    _end_remap_edit()


def _remap_added_tables(name: str) -> list[str]:
    """Tables uploaded on this screen because the dataset had none.

    Validated on the same terms as the rest, and blocking Save the same way:
    an incomplete mapping for a table being added must not attach half of it.
    """
    return [
        table_key
        for table_key in (st.session_state.get("_remap_added_tables") or [])
        if isinstance(
            st.session_state.get(_added_raw_key(name, table_key)), pd.DataFrame
        )
    ]


def _remap_problems(
    stored: dict[str, Any], pending: dict[str, Any], added: list[str]
) -> dict[str, Any]:
    """What blocks Save, per table: each present or added table's mapping
    checked by its validator."""
    problems: dict[str, Any] = {}
    for table_key in ("words", "fixations", "raw_gaze"):
        frame = stored.get(table_key)
        present = frame is not None and not frame.empty
        if (not present and table_key not in added) or table_key not in pending:
            continue
        probs = _REMAP_VALIDATORS[table_key](pending[table_key])
        if probs:
            problems[table_key] = probs
    return problems


def _remap_new_entry(
    name: str, stored: dict[str, Any], pending: dict[str, Any], added: list[str]
) -> dict[str, Any] | None:
    """The dataset's entry under the edited mapping, or None when it can't be
    made (the reason is already on screen)."""
    kept = kept_upload(stored)
    real = st.session_state["_datasets"][name]
    if not added and _saved_as_it_is(name, real, stored, pending):
        # Nothing the frames are made from changed: they stay the same
        # objects, and so does the copy, set aside or not, so the recovery
        # cache writes none of them again and nothing is made from them again.
        return dict(real)
    if kept is None:
        return _remapped_entry(name, stored, pending, added)
    return _converted_entry(name, stored, kept, pending, added)


def _end_remap_edit() -> None:
    """Close the editor after a Save, leaving only the success line."""
    # Saving is the end of the edit, so it returns to 📂 Available
    # datasets the way ✅ Add dataset returns from the add screen. The success
    # line travels with it (`_remap_applied`, read above the dataset table);
    # printing it here would put it on a screen the user is leaving.
    #
    # Every `_remap_*` scratch key goes too. They describe an edit session:
    # what was uploaded but not yet attached, what was typed but not yet saved,
    # and what blocked the last attempt. Left behind, they would be read as the
    # *next* edit's starting point — of a different dataset, in the worst case.
    for key in [k for k in st.session_state if str(k).startswith("_remap_")]:
        if key != "_remap_applied":
            st.session_state.pop(key, None)
    discard_editor_widgets()
    discard_editor_value(EDITOR_NAME_FIELD_KEY)
    # And the "use the current estimate" choice, which belongs to it.
    for key in [k for k in st.session_state if str(k).endswith("_setup_reestimate")]:
        st.session_state.pop(key, None)
    st.session_state.pop(DATASET_EDITOR_OPEN_KEY, None)
    st.session_state.pop(FOCUS_MAPPING_KEY, None)


def _added_table_into(
    entry: dict[str, Any],
    kind: TableKind,
    raw: pd.DataFrame,
    schema: dict[str, Any],
    rewrites: list[Any],
) -> ColumnNames | None:
    """Normalize a table added on ✏️ Edit dataset and write it into ``entry``,
    matched to the tables there (raw gaze checked against them), returning its
    own column names. ``None`` once ``_remap_problems`` says why the raw gaze
    matches none of the readings. A pipeline failure raises."""
    if kind is TableKind.RAW_GAZE:
        fresh, names = normalize(kind, raw, schema)
        if problem := raw_gaze_identity_problem(fresh, entry):
            st.session_state["_remap_problems"] = {"raw_gaze": [problem]}
            return None
        entry["raw_gaze"] = fresh
        return names
    if kind is TableKind.WORDS:
        words, names = normalize(kind, raw, schema)
        fixations = entry.get("fixations")
        if not isinstance(fixations, pd.DataFrame) or fixations.empty:
            fixations = empty_fixations_frame()
    else:
        fixations, names = normalize(kind, raw, schema)
        words = entry.get("words")
        if not isinstance(words, pd.DataFrame) or words.empty:
            words = empty_words_frame()
    entry["words"], entry["fixations"] = _harmonize_noting_join(
        words, fixations, rewrites
    )
    return names


def _harmonize_remapped(
    entry: dict[str, Any], pending: dict[str, Any], rewrites: list[Any]
) -> bool:
    """Match the tables ✅ Save changes remapped to each other, in ``entry``.
    ``False`` once ``_remap_problems`` says why they cannot be."""
    before = entry.get("words")
    if "words" in pending and isinstance(before, pd.DataFrame) and not before.empty:
        fixations = entry.get("fixations")
        has_fixations = isinstance(fixations, pd.DataFrame) and not fixations.empty
        try:
            words, fixations = _harmonize_noting_join(
                before,
                fixations if has_fixations else empty_fixations_frame(),
                rewrites,
            )
        except Exception as exc:
            # Reported, not raised, which would cut the page off at the
            # editor's foot — e.g. a changed Trial/Screen pick whose parts no longer match the stored
            # fixations (`validate_matching_parts`).
            from scanpath_studio.ui.uploads import mapping_failure_problem

            st.session_state["_remap_problems"] = {
                "words": [mapping_failure_problem(exc)]
            }
            return False
        # A stimulus-level table no reading can use never gets here: the
        # broadcast raises `StimulusJoinError` above, so the stored
        # boxes are never overwritten by nothing.
        entry["words"] = words
        if has_fixations:
            entry["fixations"] = fixations
    elif "fixations" in pending:
        # No Words table to harmonize with, so the refusal `harmonize_frames`
        # makes is made here: fixations whose only position is a text Word ID
        # have nothing to place them, and saving them would draw nothing.
        fixations = entry.get("fixations")
        if isinstance(fixations, pd.DataFrame) and (
            problem := unplaced_fixations_issue(empty_words_frame(), fixations)
        ):
            from scanpath_studio.ui.uploads import MAPPING_FAILURE_LEAD

            st.session_state["_remap_problems"] = {
                "fixations": [f"{MAPPING_FAILURE_LEAD}: {problem}"]
            }
            return False
    return True


def _saved_as_it_is(
    name: str, real: dict[str, Any], stored: dict[str, Any], pending: dict[str, Any]
) -> bool:
    """Whether ✅ Save changes leaves the frames of ``real``, a dataset that
    kept a copy of its files, as they are: the character-box switch as it was,
    and every field as saved — over the copy, the saved mapping; over the
    stored frames (``stored``, while the copy is set aside), the columns the
    editor started from (`_remap_proposed`). A table added is the caller's
    to check."""
    kept = kept_upload(real)
    if kept is None or _aggregating(name, real) != kept.aggregate_char_boxes:
        return False
    schemas = real.get("schemas") or {}
    if kept_upload(stored) is not None:
        return _edited_schemas(real, pending) == schemas
    starts = {
        table: _remap_proposed(schemas.get(table), frame.columns, canon)
        for table, _label, _specs, canon in _REMAP_TABLES
        if table in pending and isinstance(frame := real.get(table), pd.DataFrame)
    }
    return all(_over_saved(start, pending[t]) == start for t, start in starts.items())


def _saved_names(
    names: dict[str, Any], rewrites: list[Any], entry: dict[str, Any]
) -> dict[str, Any]:
    """Each table's saved column names: ``names`` with this save's ``rewrites``
    applied, and the fixations' Text ID noting whether ``entry``'s fixations
    took their texts from the Words table."""
    saved = {
        table: ColumnNames.from_payload(payload).with_rewrites(table, rewrites)
        for table, payload in names.items()
    }
    fixations = entry.get("fixations")
    if "fixations" in saved and isinstance(fixations, pd.DataFrame):
        saved["fixations"] = note_reading_texts(saved["fixations"], fixations)
    return {table: table_names.to_payload() for table, table_names in saved.items()}


def _with_dataset_screen(
    name: str, stored: dict[str, Any], pending: dict[str, Any], added: list[str]
) -> dict[str, Any]:
    """``pending`` with the dataset's screen, as the editor's *Recording
    setup* gives it, for each Fixations or Raw gaze table whose positions are
    fractions of the screen: one stored with a screen size, or one added here
    that holds fractions. No picker edits it; a changed screen scales the
    positions to it (`_rescaled`), as ➕ Add dataset scales them."""
    from scanpath_studio.dataio.experimental_setup import SetupSnapshot

    payload = st.session_state.get("_remap_pending_setup")
    if not isinstance(payload, dict):
        payload = stored.get("setup") or {}
    setup = SetupSnapshot.from_dict(payload, fallback=SetupSnapshot())
    size = f"{int(setup.canvas_width)}x{int(setup.canvas_height)}"
    saved = stored.get("schemas") or {}
    out = dict(pending)
    for table_key in ("fixations", "raw_gaze"):
        schema = out.get(table_key)
        if not isinstance(schema, dict):
            continue
        if table_key in added:
            raw = st.session_state.get(_added_raw_key(name, table_key))
            fractional = isinstance(raw, pd.DataFrame) and (
                screen_fractions(
                    mapped_without_codes(TableKind(table_key), raw, schema, ("x", "y")),
                    schema,
                )
                is not None
            )
        else:
            fractional = SCREEN_SIZE_KEY in (saved.get(table_key) or {})
        if fractional:
            out[table_key] = {**schema, SCREEN_SIZE_KEY: size}
    return out


def _rescaled(
    frame: pd.DataFrame, before: Mapping[str, Any] | None, after: Mapping[str, Any]
) -> pd.DataFrame:
    """``frame``'s positions, scaled to the screen of ``before``, scaled to
    the screen of ``after`` instead."""
    old, new = declared_screen_size(before), declared_screen_size(after)
    if old is None or new is None or old == new:
        return frame
    frame = frame.copy()
    frame["x"] = frame["x"] * (new[0] / old[0])
    frame["y"] = frame["y"] * (new[1] / old[1])
    return frame


def _remapped_entry(
    name: str, stored: dict[str, Any], pending: dict[str, Any], added: list[str]
) -> dict[str, Any] | None:
    """The entry ✅ Save changes stores for a dataset stored without its tables
    as uploaded: its normalized frames re-derived under the edited mapping
    (``data.remap_normalized_frame``), and any table added on this screen
    normalized and matched to them. ``None`` once ``_remap_problems`` says why
    the mapping cannot be saved."""
    new_entry = dict(stored)
    new_schemas = dict(stored.get("schemas") or {})
    # The save maps fields onto the stored frame's *canonical* columns; read
    # through the dataset's earlier record, the column-name map keeps the
    # user's names (built from `schemas` alone it would be the identity).
    new_names = dict(stored.get("column_names") or {})
    # Which stored trial ids are repeats of which, so a dataset
    # stored before the join recorded provenance folds a repeat's copy of the
    # boxes back into the trial it copied (`data.repeat_bases`).
    repeat_of = repeat_bases(stored.get("fixations"))
    # The columns the fixups below change the values of.
    rewrites: list[Any] = []
    # Share → Code's record of how a script loads this dataset's files: a
    # remap is restated in the files' own names, an added table is its own.
    recipe = stored_source_recipe(stored)
    recipe_schemas = dict(recipe.get("schemas") or {})
    unresolved = dict(recipe.get("unresolved") or {})
    steps = list(recipe.get("steps") or [])
    for table_key in ("words", "fixations", "raw_gaze"):
        frame = stored.get(table_key)
        if frame is None or frame.empty or table_key not in pending:
            continue
        schema = pending[table_key]
        try:
            remapped = remap_normalized_frame(
                frame,
                schema,
                kind=table_key,
                repeat_of=repeat_of,
                stored_schema=(stored.get("schemas") or {}).get(table_key),
            )
        except Exception as exc:
            # A complete mapping the data does not fit (a Screen ID that maps
            # to two screen orders in one trial, say). Reported on the screen
            # like the added tables' failures below, never raised, which would
            # cut the page off at the editor's foot; nothing is saved —
            # `new_entry` is only written back at the end, so the tables
            # remapped before this one stay as they were too — and the draft
            # stays open to be corrected.
            from scanpath_studio.ui.uploads import mapping_failure_problem

            st.session_state["_remap_problems"] = {
                table_key: [mapping_failure_problem(exc)]
            }
            return None
        new_entry[table_key] = _rescaled(
            remapped.frame, (stored.get("schemas") or {}).get(table_key), schema
        )
        earlier = ColumnNames.from_payload(new_names.get(table_key))
        recipe_schemas[table_key], missing = source_schema(schema, earlier)
        new_schemas[table_key], recipe_schemas[table_key] = _kept_read_settings(
            schema,
            recipe_schemas[table_key],
            (stored.get("schemas") or {}).get(table_key),
            (recipe.get("schemas") or {}).get(table_key),
        )
        unresolved[table_key] = list(missing)
        new_names[table_key] = (
            remapped.names.through(earlier)
            # A field the edit cleared left the frame; its name goes with it.
            .restricted_to(remapped.frame.columns)
            .to_payload()
        )
    # …then the added ones, which are *raw*: they take the same normalization
    # the add-dataset screen runs, and then `harmonize_frames` — the
    # cross-frame fixups (id dtypes, the word-id offset, AoI-only
    # fixations placed at word-box centres) are exactly what makes a half
    # uploaded today line up with a half uploaded weeks ago. Both halves are
    # written back, because harmonizing can change either.
    harmonized = False
    # Raw gaze last, so it is matched against the fixations and boxes this save
    # ends with, including a table added beside it.
    for table_key in sorted(added, key=lambda key: key == "raw_gaze"):
        raw = st.session_state.get(_added_raw_key(name, table_key))
        if raw is None or raw.empty or table_key not in pending:
            continue
        schema = pending[table_key]
        try:
            if table_key == "words" and st.session_state.get(aggregate_key(name)):
                # The add screen's aggregation, on the add-a-table path. Runs
                # on the RAW frame before normalization, which is the only
                # point it can: normalization expects one row per box.
                raw = aggregate_char_boxes(raw, schema)
                steps.append("aggregate_char_boxes")
            added_names = _added_table_into(
                new_entry, TableKind(table_key), raw, schema, rewrites
            )
            if added_names is None:
                return None
            harmonized = harmonized or table_key != "raw_gaze"
        except Exception as exc:
            # The mapping is complete but the pipeline rejects the combination
            # (`uploads.mapping_failure_problem` names the usual causes). Reported
            # like any other blocker rather than raised: this runs at the
            # editor's foot, where an exception is a red traceback over the page.
            from scanpath_studio.ui.uploads import mapping_failure_problem

            st.session_state["_remap_problems"] = {
                table_key: [mapping_failure_problem(exc)]
            }
            return None
        new_schemas[table_key] = schema
        recipe_schemas[table_key] = dict(schema)
        unresolved.pop(table_key, None)
        # An added table is raw: its names are its own.
        new_names[table_key] = added_names.to_payload()
    # The same cross-frame fixups for the tables this save *remapped*. A
    # remapped Words table with no Participant comes back stimulus-level (the
    # first reader's copy of each trial, on the "" placeholder reader), and
    # only `harmonize_frames` broadcasts it back onto the readers in the
    # fixations; without it no trial would find its word boxes, so every
    # scanpath would lose its AOIs and its text the moment ✅ Save changes is
    # pressed — which is what attaching a metadata table on this screen asks
    # for. Idempotent on frames that were already harmonized, so the ordinary
    # per-reader case saves them unchanged. After the added tables,
    # not before: a table added above has *already* been harmonized with these,
    # and harmonizing a stimulus-level words frame against the empty fixations
    # of a words-only dataset first would stamp it with the synthetic reader and
    # leave nothing for the added fixations to broadcast onto.
    if not harmonized and not _harmonize_remapped(new_entry, pending, rewrites):
        return None
    new_entry["schemas"] = new_schemas
    new_entry["column_names"] = _saved_names(new_names, rewrites, new_entry)
    new_entry["source_recipe"] = {
        **recipe,
        "schemas": recipe_schemas,
        "steps": list(dict.fromkeys(steps)),
        "unresolved": {t: f for t, f in unresolved.items() if f},
    }
    # Recompute the composite trial components from the new trial mapping so the
    # trial chips stay in sync (mirrors the wizard finalize).
    new_entry["composite_trial_columns"] = _remapped_trial_parts(new_schemas)
    return new_entry


def _reading_settings(schema: Mapping[str, Any] | None) -> dict[str, Any]:
    """How ``schema`` says its table's files are read and cleaned."""
    return {k: v for k, v in (schema or {}).items() if k in TABLE_SETTING_KEYS}


def _kept_read_settings(
    schema: dict[str, Any],
    recipe_schema: dict[str, Any] | None,
    stored_schema: dict[str, Any] | None,
    stored_recipe: dict[str, Any] | None,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """``schema`` and its ``recipe_schema`` with the *Event type* the dataset
    was loaded with, when the edit left it blank, and with how its files were
    read and cleaned (`data_fields.TABLE_SETTING_KEYS`).

    The stored frame holds only the rows that mapping kept, and not its
    column, so the edit cannot show it; it still applies, and a script
    reading the files (Share → Code) needs it to read the same rows."""
    settings = _reading_settings(stored_schema)
    schema = {**schema, **settings}
    if recipe_schema is not None:
        recipe_schema = {**recipe_schema, **settings}
    applied = (stored_schema or {}).get("event_type")
    if schema.get("event_type") or not applied:
        return schema, recipe_schema
    source = (stored_recipe or {}).get("event_type") or applied
    recipe = None if recipe_schema is None else {**recipe_schema, "event_type": source}
    return {**schema, "event_type": applied}, recipe


def _remapped_trial_parts(schemas: dict[str, Any]) -> list[Any]:
    """The columns a Trial ID built from several columns joins under
    ``schemas`` — the fixations' mapping first — or none."""
    trial_schema = next(
        (
            schemas[t].get("trial")
            for t in ("fixations", "words", "raw_gaze")
            if schemas.get(t) and schemas[t].get("trial")
        ),
        None,
    )
    parts = trial_mapping_columns(trial_schema) if trial_schema else []
    return parts if len(parts) > 1 else []


#: The `_remap_problems` key of a mapping the conversion rejects: it is the
#: dataset's, not one table's, so the footer names no table for it.
_DATASET_PROBLEM = "dataset"


def _converted_entry(
    name: str,
    stored: dict[str, Any],
    kept: KeptUpload,
    pending: dict[str, Any],
    added: list[str],
) -> dict[str, Any] | None:
    """The entry ✅ Save changes stores for a dataset that kept a copy of its
    files: the copy, with any table added on this screen, read again for the
    edited mapping and converted the way ➕ Add dataset converts an upload —
    the dataset adding the same files with this mapping gives. ``None`` once
    ``_remap_problems`` says why the mapping cannot be saved.

    The copy itself is kept as it is, the same object, unless a table was
    added or the character-box switch changed, so the recovery cache never
    writes its files again. A table added from files that cannot be copied
    leaves the dataset without one. With no table added, the conversion the
    preview counted from is the one stored (`_kept_conversion`).

    A copy that cannot be read saves nothing, and the editor goes on from the
    dataset's stored frames (`_drop_unreadable_copy`).
    """
    schemas = _edited_schemas(stored, pending)
    copy: KeptUpload | None = kept.with_aggregate(aggregate=_aggregating(name, stored))
    converting = copy
    added_tables = {}
    for table_key in added:
        kind = TableKind(table_key)
        # Converted as this screen read it; its files join the copy.
        added_tables[kind] = SourceTable(
            st.session_state[_added_raw_key(name, table_key)]
        )
        files = _added_kept_table(name, kind)
        copy = copy.with_table(kind, files) if copy and files else None
    try:
        result = _noting_join(
            lambda: (
                _converted_copy(
                    stored, converting, schemas, _copy_reader(), added_tables
                )
                if added_tables
                else _kept_conversion(stored, converting, schemas)
            )
        )
    except _UnreadableCopy as exc:  # an unreadable copy never costs the dataset
        _LOGGER.warning(
            "Could not read the files dataset %r was added from", name, exc_info=True
        )
        _drop_unreadable_copy(name, stored, exc, saving=True)
        return None
    except Exception as exc:
        # A complete mapping the data does not fit, reported on the screen
        # rather than raised, which would cut the page off at the editor's
        # foot; nothing is saved, and the draft stays open to be corrected.
        from scanpath_studio.ui.uploads import mapping_failure_problem

        st.session_state["_remap_problems"] = {
            _DATASET_PROBLEM: [mapping_failure_problem(exc)]
        }
        return None
    # Said again from the result, for a conversion the preview made: its
    # warnings went by then, when nothing was being saved.
    notices = []
    if result.join is not None and result.join.needs_warning:
        notices.append(result.join.describe())
    notices += [
        str(said)
        for said in screen_gap_warnings(
            result.words,
            result.fixations,
            words_noted=result.join is not None and bool(result.join.unmatched),
        )
    ]
    if notices:
        st.session_state[STIMULUS_JOIN_NOTICE_KEY] = notices
    if "raw_gaze" in added and (
        problem := raw_gaze_identity_problem(
            result.raw_gaze, {"words": result.words, "fixations": result.fixations}
        )
    ):
        st.session_state["_remap_problems"] = {"raw_gaze": [problem]}
        return None
    # A conversion of the copy carries the tables it converted.
    assert result.sources is not None
    entry = {**stored, **stored_entry(result.sources, schemas, result, copy)}
    if _gaze_as_stored(stored, converting, schemas):
        entry = _with_gaze_as_stored(entry, stored)
    if copy is None:
        entry.pop(KEPT_UPLOAD_KEY, None)
    return entry


def _added_kept_table(name: str, table_key: TableName) -> KeptTable | None:
    """A copy of the files uploaded on this screen for a table the dataset
    lacked, read as that upload box reads them; ``None`` without their bytes."""
    uploads = st.session_state.get(f"remap_add_upload_{name}_{table_key}") or []
    if not uploads or not all(hasattr(f, "getvalue") for f in uploads):
        return None
    read_kind = table_key if table_key in ("words", "fixations") else None
    files = [KeptFile(str(f.name), f.getvalue()) for f in uploads]
    form = upload_text_format(f"remap_{name}_{table_key}_add")
    return KeptTable(
        token=new_token(),
        columns=file_columns(files, read_kind, form),
        # `_render_missing_table_uploads` reads even one file as several.
        multi=True,
        read_kind=read_kind,
        # What the upload box read as text, each file planned over its header.
        as_text=read_as_text(
            _added_table_plan(name, table_key, file_columns((f,), read_kind, form))
            for f in files
        ),
        files=pack_files(files),
    )


#: Where the editor keeps what it made from a dataset's copy of its files:
#: each table's first rows, read for the edited mapping and the one in force
#: (`_kept_head`); the dataset converted under the edited mapping
#: (`_kept_conversion`); the reading keys of the one converted under the
#: mapping in force (`_kept_keys_in_force`); the counts made from them
#: (`_kept_census`); and the screen *Estimate from my data* measured
#: (`_editor_canvas_estimate`). The files are read in full only for the last
#: four, and never kept. The heads and the counts go when the edit leaves the
#: screen (`forget_kept_reads`); the keys and the screen stay for its return,
#: and go with the rest when the edit ends (`discard_editor_widgets`).
_KEPT_HEAD_SLOT = "kept_upload_head_{}"
_KEPT_PREVIEW_SLOT = "kept_upload_preview"
_KEPT_KEYS_SLOT = "kept_upload_keys_in_force"
_KEPT_CENSUS_SLOT = "kept_upload_census"
_KEPT_ESTIMATE_SLOT = "kept_upload_estimate"
#: The detected mapping of a table being added, by table.
_ADDED_PROPOSAL_SLOT = "added_table_proposal_{}"


class _UnreadableCopy(Exception):
    """A dataset's copy of its files did not read; ``__cause__`` says why."""


def _read_copy(
    table: KeptTable, kind: TableKind, schema: dict[str, Any], *, head: bool = False
) -> SourceTable:
    """`source_tables.read_kept_table`, its failure raised as `_UnreadableCopy`
    — told apart from a mapping the files do not fit."""
    try:
        return read_kept_table(table, kind, schema, head=head)
    except Exception as exc:  # whatever stops the read, the copy did not read
        raise _UnreadableCopy from exc


def _copy_reader() -> Callable[[KeptTable, TableKind, dict[str, Any]], SourceTable]:
    """A reader of a dataset's copy of its files in full (`_read_copy`) that
    reads a table once for a plan (`_read_key`) while it is held: the mapping
    in force and the edited one share what they read alike. Each read
    reports, which shows the loading card around it (`_copy_card`)."""
    reads: dict[Hashable, SourceTable] = {}

    def read(table: KeptTable, kind: TableKind, schema: dict[str, Any]) -> SourceTable:
        key = _read_key(table, kind, schema)
        if key not in reads:
            progress.report(detail=TABLE_LABELS.get(str(kind), str(kind)))
            reads[key] = _read_copy(table, kind, schema)
        return reads[key]

    return read


def _read_key(table: KeptTable, kind: TableKind, schema: dict[str, Any]) -> Hashable:
    """What a read of ``table`` for ``schema`` is told apart by: its files and
    its plan (`source_tables.plan_key`)."""
    return (table.token, kind, plan_key(table, kind, schema))


def _kept_head(
    table: KeptTable, kind: TableKind, schema: dict[str, Any]
) -> SourceTable:
    """The first rows of ``kind``'s files read for ``schema``
    (`source_tables.read_kept_table`'s head), kept while the editor is open:
    what its fields and the preview's rows read, for the edited mapping and
    the one in force. A read reports, which shows the loading card around it
    (`_copy_card`): a zip, a workbook or a Parquet, Feather or R data
    file is decompressed whole."""

    def read() -> SourceTable:
        progress.report(detail=TABLE_LABELS.get(str(kind), str(kind)))
        return _read_copy(table, kind, schema, head=True)

    return frame_cache(
        _KEPT_HEAD_SLOT.format(kind),
        _read_key(table, kind, schema),
        read,
        # The one in force, the edited one and the one picked before it.
        keep=3,
    )


def forget_kept_reads() -> None:
    """Drop the first rows the editor read from a dataset's copy of its files,
    the counts made from it and the mappings detected for added tables, once
    the edit ends or leaves the screen. The
    request for the counts goes too when the dataset kept a copy, so coming
    back does not read its files again unasked; the counts of one without a
    copy come back from the cache."""
    for kind in TableKind:
        forget_frame_cache(_KEPT_HEAD_SLOT.format(kind))
        forget_frame_cache(_ADDED_PROPOSAL_SLOT.format(kind))
    active = active_stored_dataset()
    _forget_counts(request=active is not None and kept_upload(active[1]) is not None)


def _forget_counts(*, request: bool = True) -> None:
    """Drop the counts the preview made, the conversion they were made from,
    and, with ``request``, the request for them."""
    if request:
        st.session_state.pop(_PREVIEW_CENSUS_KEY, None)
    forget_frame_cache(_KEPT_PREVIEW_SLOT)
    forget_frame_cache(_KEPT_CENSUS_SLOT)


def _copy_card(
    key: str, title: str, slot: DeltaGenerator | None = None
) -> AbstractContextManager[loading.Card]:
    """A loading card over work on a dataset's copy of its files, in ``slot``
    (a new one where it is called). It shows only once a read or a conversion
    has to run (``reveal_on_work``): on a cache hit it never appears."""
    return loading.card(
        slot if slot is not None else st.empty(),
        key=key,
        title=title,
        reveal_on_work=True,
    )


def _edited_schemas(stored: dict[str, Any], pending: dict[str, Any]) -> dict[str, Any]:
    """The dataset's mapping with the editor's fields over it, table by
    table (`_over_saved`)."""
    saved = stored.get("schemas") or {}
    return {
        **saved,
        **{table: _over_saved(saved.get(table), p) for table, p in pending.items()},
    }


def _over_saved(saved: dict[str, Any] | None, fields: dict[str, Any]) -> dict[str, Any]:
    """A table's saved mapping with the editor's ``fields`` over it: a key no
    field draws (the order of the screens, say) keeps its saved value, and an
    empty field the saved mapping never named stays unnamed, so a mapping
    saved untouched is the one saved before."""
    saved = saved or {}
    return {
        **saved,
        **{k: v for k, v in fields.items() if v is not None or k in saved},
    }


def _aggregating(name: str, stored: dict[str, Any]) -> bool:
    """Whether ✅ Save changes merges the Words table's character boxes: the
    editor's switch, which starts from how the dataset was added."""
    kept = kept_upload(stored)
    added_with = kept is not None and kept.aggregate_char_boxes
    return bool(st.session_state.get(aggregate_key(name), added_with))


#: The editor's field grid: the **same blocks the add-dataset screen
#: draws**: one block per table, read off `wizard.MAP_LINES` line by
#: line — its identity line first (what a row *is*: trial, reader, text,
#: screen), then the table's own fields — so the two screens' lines are the
#: same lines, at the same widths, to the pixel.
#:
#: ``(label, widths, fields, extra)`` per rendered line, ``fields`` being
#: ``("<table>", "<field>")`` pairs and ``extra`` naming a non-mapping control
#: that belongs under that line (the AOI block's char-aggregation
#: question, under the word box as on the add screen). A blank label continues
#: the block above it.
#:
#: Whatever a table's specs carry beyond these still lands under a trailing
#: *More fields* fold, so a field can never be dropped by this list falling
#: behind ``*_FIELD_SPECS``. ``shown`` names, per table slug, the fields of
#: `wizard.MORE_FIELD_LINES` that join their table's lines.
def _edit_rows(shown: Mapping[str, Collection[str]] | None = None) -> tuple[Any, ...]:
    from scanpath_studio.ui.wizard import (
        MAP_ROW_W,
        MEASURE_ROW_W,
        MEASURE_ROWS,
        META_ROW_W,
        map_lines,
    )

    def block(table: str, slug: str) -> tuple[Any, ...]:
        return tuple(
            (
                TABLE_LABELS[table] if index == 0 else "",
                META_ROW_W if keys == ("box",) else MAP_ROW_W,
                tuple((table, key) for key in keys),
                "aggregate" if keys == ("box",) else "",
            )
            for index, keys in enumerate(map_lines(slug, (shown or {}).get(slug, ())))
        )

    return (
        *block("fixations", "fix"),
        *block("words", "words"),
        # The reading measures, on the same two lines the add screen
        # gives them. Part of the AOI block, so no block gap above them.
        *(
            (
                "Reading measures" if line == 0 else "",
                MEASURE_ROW_W,
                tuple(("words", key) for key in keys),
                "measures",
            )
            for line, keys in enumerate(MEASURE_ROWS)
        ),
        *block("raw_gaze", "raw_gaze"),
    )


#: The trailing *More* line's grid: a name column and five equal cells.
_EDIT_ROW_W = (0.10, 0.18, 0.18, 0.18, 0.18, 0.18)

#: What each table is called down the editor's left-hand name column.
TABLE_LABELS = {
    "fixations": "Fixations",
    "words": "Words (interest areas)",
    "raw_gaze": "Raw gaze",
}


#: The tables a stored dataset can be *missing* and later gain. A dataset
#: added from fixations alone is a complete dataset (the app draws a scanpath
#: with no text), and so is one added from word boxes alone (it draws a
#: heatmap from pre-aggregated measures); this gives either one its other
#: half without adding the whole dataset again. ``propose`` is
#: the auto-detect the add screen runs on a fresh upload.
_ADDABLE_TABLES = (
    (
        "fixations",
        "Add a fixations table",
        "Fixation table files, such as a tracker's fixation report",
        propose_fixation_schema,
    ),
    (
        "words",
        "Add a Words (interest areas) table",
        "Word table files, such as a tracker's interest-area report",
        propose_word_schema,
    ),
    # The samples, for a dataset added from its
    # fixation / AOI reports before they were exported.
    (
        "raw_gaze",
        "Add a raw gaze table",
        "Raw gaze sample files",
        propose_raw_gaze_schema,
    ),
)


#: Each addable table's auto-detect, by table.
_ADDABLE_PROPOSERS = {key: propose for key, _h, _p, propose in _ADDABLE_TABLES}


def _added_raw_key(name: str, table_key: str) -> str:
    return f"_remap_add_raw_{name}_{table_key}"


def _render_missing_table_uploads(
    name: str,
    stored: dict[str, Any],
    *,
    host: DeltaGenerator | ModuleType | None = None,
) -> dict[str, Any]:
    """Uploaders for the tables this dataset has none of.

    Returns ``{table_key: raw_frame}`` for whatever has been uploaded, which
    :func:`_render_remap_fields` then maps with the *same* fields as a table
    that was there all along — the point being that adding the missing half
    is the same screen, not a second flow.

    The frame lives in session state rather than being re-read per rerun: an
    ``st.file_uploader`` hands back the same bytes on every run, and this page
    reruns on every keystroke in the mapping below it.
    """
    added: dict[str, Any] = {}
    host = host if host is not None else st
    for table_key, headline, prompt, _propose in _ADDABLE_TABLES:
        frame = stored.get(table_key)
        if isinstance(frame, pd.DataFrame) and not frame.empty:
            continue
        raw_key = _added_raw_key(name, table_key)
        box_key = f"remap_add_upload_{name}_{table_key}"
        box = host.container(border=True)
        box.markdown(f"**{headline}**")
        box.caption(
            "This dataset was added without one. Upload the file and map it "
            f"below. **{ICONS['confirm']} Save changes** adds it to the dataset."
        )
        uploads = box.file_uploader(
            prompt,
            type=list(UPLOAD_FILE_TYPES),
            accept_multiple_files=True,
            key=box_key,
            max_upload_size=upload_limit_mb(),
        )
        signature_key = f"_remap_add_file_{name}_{table_key}"
        prefix = f"remap_{name}_{table_key}_add"
        forget_removed_file_format(prefix, holds_files=bool(uploads))
        if not uploads:
            # Clearing the uploader clears what it produced, or Save would
            # attach a table the user has just taken off the screen.
            st.session_state.pop(raw_key, None)
            st.session_state.pop(signature_key, None)
            continue
        # The files, and the columns read as literal text: a new Trial or text
        # pick can change those, and a value pandas has already turned into a
        # number or a missing cell cannot be recovered by a later mapping — so
        # the file is read again then, and only then (not when a pick names a
        # column that is already read as text, nor when the fields first seed
        # themselves with what auto-detection proposed).
        files = tuple(
            getattr(upload, "file_id", None)
            or (upload.name, getattr(upload, "size", None))
            for upload in uploads
        )
        form = upload_text_format(prefix)
        held = st.session_state.get(signature_key)
        current = st.session_state.get(raw_key)
        stale = not (
            isinstance(held, tuple)
            and held[0] == (files, form)
            and isinstance(current, pd.DataFrame)
            and held[1] == _literal_columns(name, table_key, current.columns)
        )
        if stale:
            try:
                admit_upload(box_key, uploads)
                fresh = read_tables(
                    list(uploads),
                    plan_for=lambda header, table_key=table_key: _added_table_plan(
                        name, table_key, header
                    ),
                    # A zip of both EyeLink reports, read for one.
                    kind=table_key if table_key in ("words", "fixations") else None,
                    text_format=form,
                )
                literal = _literal_columns(name, table_key, fresh.columns)
                # Named by what decides re-reading it, so the per-rerun
                # fingerprints (the editor's *Estimate from my data* above all)
                # never hash a table that can run to millions of rows.
                assign_fingerprint(
                    fresh, ("editor-added", name, table_key, files, form, literal)
                )
                st.session_state[raw_key] = fresh
                notes = pop_read_notes(fresh)
                st.session_state[signature_key] = ((files, form), literal, notes)
            except Exception as exc:  # unreadable file — say so, keep the page
                st.session_state.pop(raw_key, None)
                say_read_error(box, ", ".join(f.name for f in uploads), exc)
                # A zip refused for its size is not opened for a preview.
                refused = upload_refused(box_key)
                _added_file_format(
                    box, prefix, table_key, uploads, None if refused else form
                )
                continue
        raw = st.session_state.get(raw_key)
        if isinstance(raw, pd.DataFrame) and not raw.empty:
            box.caption(f"{len(raw):,} rows · {plural(len(raw.columns), 'column')}.")
            for note in st.session_state[signature_key][2]:
                say_read_note(box, note)
            _added_file_format(box, prefix, table_key, uploads, form)
            table_options_ui.file_format_hints(
                box, prefix, uploads, columns=list(raw.columns), form=form
            )
            added[table_key] = raw
    return added


def _added_file_format(
    box: DeltaGenerator,
    prefix: str,
    table_key: TableName,
    files: Sequence[UploadedFile],
    form: TextFormat | None,
) -> None:
    """The *File format* menu of a table being added."""
    table_options_ui.file_format_menu(
        box,
        prefix,
        files,
        kind=None if table_key == "raw_gaze" else table_key,
        form=form,
    )


#: The mapping fields whose source columns are read as literal text: the ids
#: (`007` stays `007`) and the word text (`NA` stays a word).
_LITERAL_READ_FIELDS = (*IDENTITY_SCHEMA_FIELDS, "text", "word_id", "word_order")


def _added_table_picks(name: str, table_key: str) -> tuple[tuple[str, object], ...]:
    """What the user has picked so far for the literal-text fields of a table
    being added — the part of its mapping the file's read depends on."""
    prefix = f"remap_{name}_{table_key}_add"
    picks = []
    for field in _LITERAL_READ_FIELDS:
        key = f"{prefix}_{field}"
        if key in st.session_state:
            value = st.session_state[key]
            if isinstance(value, (list, tuple)):
                value = tuple(str(item) for item in value)
            picks.append((field, value))
    return tuple(picks)


def _added_table_plan(
    name: str, table_key: TableName, header: Iterable[Hashable]
) -> ReadPlan:
    """How to read a table being added on ✏️ Edit dataset — as the add screen does.

    The ids as text and the word text verbatim, decided before pandas infers
    anything (`data.verbatim_text_plan` / `identity_text_plan`): the columns
    the user has picked for those fields, else the ones auto-detection would
    propose from the header. Every column is still read — the editor decides
    what to keep only once the table is mapped.
    """
    names = [str(column) for column in header]
    schema: dict[str, Any] = dict(
        _ADDABLE_PROPOSERS[table_key](pd.DataFrame(columns=names))
    )
    for field, value in _added_table_picks(name, table_key):
        schema[field] = list(value) if isinstance(value, tuple) else value
    if table_key == "words":
        return verbatim_text_plan(names, schema)
    order = st.session_state.get(
        f"remap_{name}_words_word_order"
    ) or st.session_state.get(f"remap_{name}_words_add_word_order")
    return identity_text_plan(
        names, schema, kind=table_key, word_schema={"word_order": order}
    )


def _literal_columns(
    name: str, table_key: TableName, header: Iterable[Hashable]
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The columns `_added_table_plan` reads as literal text, for ``header``."""
    plan = _added_table_plan(name, table_key, header)
    return (tuple(sorted(plan.verbatim)), tuple(sorted(plan.identity)))


def aggregate_key(name: str) -> str:
    """Session key of the editor's char-AOI aggregation toggle."""
    return f"remap_{name}_aggregate_char_boxes"


def _render_aggregate_toggle(name: str, stored: dict[str, Any], *, live: bool) -> None:
    """The add screen's third AOI line, on the edit screen.

    Live while the Words table is read from its file — one being **added**, or
    the one a dataset kept as uploaded, where it starts as the dataset was
    added (`_aggregating`): aggregation collapses raw character rows into one
    box per word. A Words table stored only normalized has no character rows
    left, so the honest answer for one is "upload the file again", not a toggle
    that would quietly do nothing. Rendered either way so the block keeps the
    add screen's shape, and disabled says which case you are in.
    """
    key = aggregate_key(name)
    if live and key not in st.session_state:
        st.session_state[key] = _aggregating(name, stored)
    switch(
        st,
        "toggle",
        "Merge character boxes into word boxes",
        key=key,
        disabled=not live,
        # Read only by Save changes (`_apply_remap`), so a toggle needs no rerun.
        on_change="ignore",
        help="For Words tables with one row per *character*, as in some "
        "CJK corpora. Merges each word's characters (grouped by the Trial and "
        "Word ids above) into one bounding box."
        if live
        else "Applies only to a Words table being added. This one was stored "
        "with one box per row. To merge character rows, add the dataset again "
        "with this on.",
    )


#: Why ✏️ Edit dataset's *Word box* format is fixed for a stored Words table.
STORED_BOX_FORMAT_REASON = (
    "Word boxes are stored as position + size. Edges were converted when the "
    "dataset was added."
)


def box_edges_note(stored: dict[str, Any]) -> str | None:
    """What ✏️ Edit dataset says under *Word box* when the dataset was added
    with each box's edges (EyeLink's ``IA_LEFT`` … ``IA_BOTTOM``).

    The editor maps the *stored* frame, which holds every box as its top-left
    corner and size — the edges were turned into a width and a height when the
    dataset was added, and are not columns of it any more. So the box shows as
    *Origin + size* here whatever the add screen showed; this says which
    edges it came from, so the two screens do not seem to disagree. ``None``
    when the box was read as x/y/width/height to begin with.
    """
    names = ColumnNames.from_payload((stored.get("column_names") or {}).get("words"))
    restated, _unresolved = source_schema({key: key for key in _BOX_ORIGIN_KEYS}, names)
    edges = [(restated or {}).get(side) for side in _BOX_EDGE_KEYS]
    if not all(isinstance(edge, str) for edge in edges):
        return None
    left, right, top, bottom = edges
    return (
        f"Added from each box's edges ({left}, {right}, {top}, {bottom}). It is "
        "stored, and edited here, as its top-left corner and size: Box width is "
        f"{right} − {left}, Box height {bottom} − {top}."
    )


def _render_remap_fields(
    name: str,
    stored: dict[str, Any],
    composite: list[Any],
    added: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The stored dataset's mapping, laid out the way add-dataset lays it out.

    The editor looks like the add-dataset page: the controls are the same ones —
    ``mapping_ui.column_mapping_ui`` builds both screens — and so is the shape:
    rows named down a narrow left column (Fixations · AOI · Raw gaze), one field
    per cell, each title stacked over its select.

    The widget keys stay ``remap_<dataset>_<table>_*``. They are the editor's own
    namespace, and borrowing the wizard's ``col_map_*`` keys would make an open
    wizard and an open editor overwrite each other's answers.
    """
    # A dataset that kept a copy of its files is mapped over them, in the
    # files' own column names, every column there; one stored without it over
    # its normalized frames' canonical columns.
    with _copy_card(
        "remap_kept_heads",
        f"Reading the files {dataset_display_name(name)} was added from",
    ):
        uploaded = _kept_frames(name, stored)
    grid = _RemapGrid()
    _stored_tables_into(grid, name, stored, composite, uploaded)
    normalized = set(grid.frames) - set(uploaded)
    grid.detected_labels.update(dict.fromkeys(grid.frames, "currently mapped"))
    added = added or {}
    _added_tables_into(grid, name, added)
    # A normalized table's columns are canonical; offer them by the
    # dataset's own names. A table read from its file is raw — its names are
    # its own.
    stored_names = stored.get("column_names") or {}
    for table_key in normalized:
        grid.stored_labels[table_key] = ColumnNames.from_payload(
            stored_names.get(table_key)
        ).option_labels(user_columns(grid.frames[table_key]))
    grid.normalized.update(normalized)
    _render_mapping_copy(name, grid, stored_names)
    pending, seen = _draw_edit_rows(grid, name, stored)
    _draw_leftover_fields(grid, pending, seen)
    # What `_apply_remap` has to treat differently: these frames are raw, so
    # they are *normalized* rather than remapped. Recorded here, where the
    # mapping rows are drawn, rather than read from the uploader there: its
    # state answers a subtly different question ("is a file attached") than
    # this one ("was it mapped on the screen the user just pressed Save on").
    st.session_state["_remap_added_tables"] = sorted(added)
    return pending


@dataclass(frozen=True)
class _RemapGrid:
    """What the editor's mapping grid draws, per table: the frame mapped over,
    the proposal its selects start from, their widget-key prefix and specs,
    how a proposal is labelled, and the dataset's own names for its columns."""

    frames: dict[str, pd.DataFrame] = dataclass_field(default_factory=dict)
    proposals: dict[str, dict[str, Any]] = dataclass_field(default_factory=dict)
    prefixes: dict[str, str] = dataclass_field(default_factory=dict)
    specs_by_table: dict[str, list[dict[str, Any]]] = dataclass_field(
        default_factory=dict
    )
    detected_labels: dict[str, str] = dataclass_field(default_factory=dict)
    stored_labels: dict[str, dict[str, str]] = dataclass_field(default_factory=dict)
    #: The tables mapped over their normalized frames, not over their files.
    normalized: set[str] = dataclass_field(default_factory=set)
    #: The tables being added, whose proposal is a fresh auto-detect.
    added: set[str] = dataclass_field(default_factory=set)


class _MappingTarget(NamedTuple):
    """A table's menu choices, without retaining the frame in the callback."""

    prefix: str
    columns: Collection[str]
    names: ColumnNames | None  # Only a normalized table has internal names.

    def file_columns(self) -> dict[str, list[str]]:
        """Match original headers, independent of unit notes or disambiguated labels."""
        if self.names is None:
            return {c: [c] for c in self.columns}
        result: dict[str, list[str]] = {}
        for column in self.columns:
            entry = self.names.source(column)
            if self.names.kind_of(column) == YOURS:
                result.setdefault(column, []).append(column)
            elif (
                entry and entry.kind in (MAPPED, CONVERTED) and len(entry.sources) == 1
            ):
                result.setdefault(entry.sources[0], []).append(column)
        return result


def _copy_table_mapping(
    kind: TableKind, schema: dict[str, Any], target: _MappingTarget
) -> tuple[dict[str, Any], list[str]]:
    """Match complete fields by file name, never part of a composite ID."""
    columns = target.file_columns()
    canon = next(c for table, _, _, c in _REMAP_TABLES if table == kind)
    matched: dict[str, Any] = {}
    skipped = []
    for key, value in column_fields(schema).items():
        field = FIELD.get((kind, key))
        if not field:
            continue
        if not value:
            matched[key] = None
            continue
        parts = list(value) if isinstance(value, (list, tuple)) else [value]
        if (len(parts) > 1 and not field.multi) or any(c not in columns for c in parts):
            skipped.append(f"{field.label} ({' + '.join(map(str, parts))})")
            continue
        # Trial and Text ID can come from the same column. Only Trial ID
        # carries the suffix that distinguishes repeated readings.
        preferred = canon.get(key)
        mapped = [
            preferred if preferred in columns[c] else columns[c][0] for c in parts
        ]
        matched[key] = mapped if field.multi else mapped[0]
        unit = unit_key(key)
        # A converted time column on a stored frame is already in milliseconds.
        if unit in schema and (
            target.names is None or target.names.kind_of(mapped[0]) != CONVERTED
        ):
            matched[unit] = schema[unit]
    if target.names is None:
        # Over the files themselves, what cleaned the other dataset's rows
        # cleans these; how its files were written says nothing of these.
        matched.update(table_options_ui.cleaning_settings(schema))
    if kind is TableKind.WORDS:
        _match_word_box(schema, matched, skipped, normalized=target.names is not None)
    if not any(matched.values()):
        return {}, skipped
    picks = mapping_choices(kind, matched, wizard=False)
    return {**picks, **table_options_ui.cleaning_settings(matched)}, skipped


def _match_word_box(
    schema: dict[str, Any],
    matched: dict[str, Any],
    skipped: list[str],
    *,
    normalized: bool,
) -> None:
    """Never switch coordinate formats with only part of a rectangle."""
    edges = any(schema.get(key) for key in _BOX_EDGE_KEYS)
    keys = _BOX_EDGE_KEYS if edges else _BOX_ORIGIN_KEYS
    if edges and normalized:
        skipped.append("Word box (only origin and size are available)")
    elif all(matched.get(key) for key in keys):
        return
    for key in (*_BOX_EDGE_KEYS, *_BOX_ORIGIN_KEYS):
        matched.pop(key, None)


def _copy_editor_mapping(targets: dict[str, _MappingTarget]) -> None:
    """Seed the draft before the next read, so newly selected IDs are read as text."""
    source = st.session_state["remap_copy_from"]
    stored = st.session_state["_datasets"][source]
    schemas = stored_source_recipe(stored).get("schemas") or {}
    copied = []
    notes = []
    for table, target in targets.items():
        schema = schemas.get(table)
        if not schema:
            notes.append(f"No {TABLE_LABELS[table]} mapping in the source dataset.")
            continue
        picks, skipped = _copy_table_mapping(TableKind(table), schema, target)
        if picks:
            copied.append(TABLE_LABELS[table])
            for key, value in picks.items():
                # Retire the field's old control so a late edit cannot
                # overwrite the copied choice, even if its value was unchanged.
                model_key = f"{target.prefix}_{key}"
                discard_editor_value(model_key)
                st.session_state[model_key] = value
        if skipped:
            notes.append(
                f"Could not match {TABLE_LABELS[table]} fields "
                f"{md_literal(', '.join(skipped))}. Check these fields below."
            )
    st.session_state["_remap_copy_result"] = (
        dataset_display_name(source),
        copied,
        notes,
    )


def _render_mapping_copy(
    name: str, grid: _RemapGrid, stored_names: dict[str, Any]
) -> None:
    sources = mapping_sources(exclude=name)
    if not sources:
        return
    targets = {
        table: _MappingTarget(
            prefix,
            st.session_state.get(f"{prefix}_header")
            or user_columns(grid.frames[table]),
            ColumnNames.from_payload(stored_names.get(table))
            if table in grid.normalized
            else None,
        )
        for table, prefix in grid.prefixes.items()
    }
    row = st.container(horizontal=True, vertical_alignment="center", gap="small")
    row.markdown("Copy from", width="content")
    render_mapping_copy(
        row,
        sources,
        prefix="remap",
        on_copy=partial(_copy_editor_mapping, targets),
    )
    result = st.session_state.get("_remap_copy_result")
    if result:
        source, copied, notes = result
        if copied:
            st.caption(
                f"Copied the {', '.join(copied)} mapping from **{md_literal(source)}**. "
                "Review the fields below before saving."
            )
        for note in notes:
            st.warning(note)


def _stored_tables_into(
    grid: _RemapGrid,
    name: str,
    stored: dict[str, Any],
    composite: list[Any],
    uploaded: dict[str, tuple[pd.DataFrame, list[Any]]],
) -> None:
    """The dataset's own tables, each over its kept file if it has one."""
    schemas = stored.get("schemas") or {}
    for table_key, _label, specs, canon in _REMAP_TABLES:
        frame = stored.get(table_key)
        if frame is None or getattr(frame, "empty", True):
            continue
        grid.specs_by_table[table_key] = specs
        grid.prefixes[table_key] = f"remap_{name}_{table_key}"
        if table_key in uploaded:
            frame, header = uploaded[table_key]
            grid.frames[table_key] = frame
            # Every column of the files is offered (`mapping_ui._mapping_options`).
            st.session_state[f"{grid.prefixes[table_key]}_header"] = header
            grid.proposals[table_key] = dict(schemas.get(table_key) or {})
        else:
            # Bookkeeping columns are never a field to map.
            grid.frames[table_key] = drop_internal_columns(frame)
            grid.proposals[table_key] = _remap_proposed(
                schemas.get(table_key), frame.columns, canon
            )
        # Composite trial id: the saved mapping is the preserved component
        # columns, so the multiselect starts from them and reads as unchanged.
        # Initial-seed only — never fight later user edits.
        if composite and all(c in frame.columns for c in composite):
            grid.proposals[table_key]["trial"] = list(composite)
            trial_key = f"{grid.prefixes[table_key]}_trial"
            if trial_key not in st.session_state:
                st.session_state[trial_key] = list(composite)


def _added_tables_into(grid: _RemapGrid, name: str, added: dict[str, Any]) -> None:
    """The tables being *added*, in the same grid as the ones already here.

    Two things differ, and only two: its frame is raw rather than normalized,
    so the proposal is a fresh auto-detect and the label says "detected"
    rather than "currently mapped"; and its widget keys carry an `_add`
    suffix, so uploading a table, changing your mind and uploading a
    different one cannot leave a select pointing at a column the new file
    does not have.
    """
    for table_key, _headline, _prompt, propose in _ADDABLE_TABLES:
        raw = added.get(table_key)
        if raw is None or raw.empty:
            continue
        specs = next(sp for key, _l, sp, _c in _REMAP_TABLES if key == table_key)
        grid.frames[table_key] = raw
        grid.specs_by_table[table_key] = specs
        grid.prefixes[table_key] = f"remap_{name}_{table_key}_add"
        # Detection reads cells as well as names, and the grid is drawn on
        # every rerun: the proposal is kept for as long as the upload is.
        grid.proposals[table_key] = dict(
            frame_cache(
                _ADDED_PROPOSAL_SLOT.format(table_key),
                frame_fingerprint(raw),
                partial(propose, raw),
            )
        )
        grid.detected_labels[table_key] = "detected"
        grid.added.add(table_key)


def _remap_cell(
    grid: _RemapGrid, host: DeltaGenerator, table_key: str, field: str
) -> dict[str, Any]:
    """One field's select, in its own grid cell."""
    return column_mapping_ui(
        grid.frames[table_key],
        table_label="",
        state_key_prefix=grid.prefixes[table_key],
        field_specs=grid.specs_by_table[table_key],
        proposed=grid.proposals[table_key],
        # What blocked the last Save is listed once per table above
        # ✅ Save changes (`render_dataset_editor_footer`); handed to every
        # one-field cell here, it would print the same warning in each of them.
        problems=None,
        container=host,
        use_expander=False,
        only_keys=[field],
        header=False,
        columns_per_row=1,
        stack_labels=True,
        # The unit is set under *More fields* (`_draw_leftover_fields`).
        unit_picker=False,
        # For a table already in the dataset `proposed` is its saved
        # mapping, not a fresh auto-detect — say so. A table being added
        # *is* auto-detected.
        detected_label=grid.detected_labels.get(table_key, "currently mapped"),
        # Its saved mapping is not a guess to check, so it draws plain; the
        # columns of a table being added were guessed just now, and stay amber.
        saved_mapping=None if table_key in grid.added else grid.proposals[table_key],
        option_labels=grid.stored_labels.get(table_key),
        # A normalized Words table holds x/y/width/height only, so its box
        # cannot be mapped as edges; one read from its file still can.
        box_format_lock=STORED_BOX_FORMAT_REASON
        if table_key == "words" and table_key in grid.normalized
        else None,
    )


def _draw_edit_rows(
    grid: _RemapGrid, name: str, stored: dict[str, Any]
) -> tuple[dict[str, Any], set[Any]]:
    """The add screen's mapping lines (`_edit_rows`), each with the fields
    its tables have; returns the pending mapping and the fields drawn."""
    from scanpath_studio.ui.wizard import more_fields_shown

    frames = grid.frames
    pending: dict[str, Any] = {table: {} for table in frames}
    seen: set[Any] = set()
    drawn: set[Any] = set()
    shown = {
        "fix": more_fields_shown(
            "fix", grid.prefixes["fixations"], grid.proposals["fixations"]
        )
        if "fixations" in frames
        else frozenset()
    }
    for label, widths, fields, extra in _edit_rows(shown):
        live = [
            (table, field)
            for table, field in fields
            if table in frames
            and any(spec["key"] == field for spec in grid.specs_by_table[table])
        ]
        if not live:
            continue
        # A hairline between blocks, as on the add screen — a block is one
        # table read across two lines, and without the gap the six rows read as
        # one long grid whose left-hand names label the wrong things.
        if label and drawn and extra != "measures":
            st.markdown('<div class="sps-wiz-blockgap"></div>', unsafe_allow_html=True)
        drawn.add(label or "-")
        # The line's whole grid, filled from the left, so a line with fewer
        # fields keeps its cells under the ones above it.
        # Top-aligned: every title line is one height (`mapping_ui.field_head`),
        # so the selects line up and a caption under one hangs below it.
        row = st.columns(list(widths), gap="small", vertical_alignment="top")
        title, subtitle = title_parts(label)
        sub = f'<span class="sps-flabel-sub">{subtitle}</span>' if subtitle else ""
        row[0].markdown(
            f'<div class="sps-id-row-name sps-geo-row-name">{title}{sub}</div>',
            unsafe_allow_html=True,
        )
        for cell, (table, field) in zip(row[1:], live):
            pending[table].update(_remap_cell(grid, cell, table, field))
            seen.add((table, field))
        if extra == "aggregate" and "words" in frames:
            if "words" in grid.normalized:
                note = box_edges_note(stored)
                if note:
                    st.caption(f"{ICONS['info']} {note}")
            _render_aggregate_toggle(name, stored, live="words" not in grid.normalized)
    return pending, seen


def _draw_leftover_fields(
    grid: _RemapGrid, pending: dict[str, Any], seen: set[Any]
) -> None:
    """Every field the mapping lines do not name.

    A field added to the specs since, or one this editor never grouped, still
    has to render, or applying the mapping would silently drop it. ONE *More*
    heading for the whole leftover group, with each table's own line named
    after the table — "More" down the left of every such line would read as
    three headings for one idea on a three-table dataset.
    """
    leftovers = [
        (
            table,
            [
                spec["key"]
                for spec in grid.specs_by_table[table]
                if (table, spec["key"]) not in seen
            ],
        )
        for table in grid.frames
    ]
    timed = {
        table: [
            (str(spec["key"]), str(spec["label"]).split(" (")[0])
            for spec in grid.specs_by_table[table]
            if unit_key(str(spec["key"])) in UNIT_KEYS[TableKind(table)]
            and isinstance(pending[table].get(spec["key"]), str)
        ]
        for table in grid.frames
    }
    # How a table's rows are cleaned applies to its files, so a table stored
    # without them has nothing left to clean.
    cleaned = {table: 0 if table in grid.normalized else 2 for table in grid.frames}
    leftovers = [
        (table, rest, timed[table])
        for table, rest in leftovers
        if rest or timed[table] or cleaned[table]
    ]
    if not leftovers:
        return
    fold = st.expander("More fields")
    for table, rest, units in leftovers:
        slots = len(rest) + len(units) + cleaned[table]
        rows = [
            fold.columns(_EDIT_ROW_W, gap="small", vertical_alignment="top")
            for _ in range(-(-slots // 5))
        ]
        rows[0][0].markdown(
            f'<div class="sps-id-row-name sps-geo-row-name">{TABLE_LABELS[table]}</div>',
            unsafe_allow_html=True,
        )
        cells = [row[1 + index] for row in rows for index in range(5)]
        for cell, field in zip(cells, rest):
            pending[table].update(_remap_cell(grid, cell, table, field))
        for cell, (field, label) in zip(cells[len(rest) :], units):
            time_unit_picker(
                cell,
                prefix=grid.prefixes[table],
                field_key=field,
                field_label=label,
                column=pending[table][field],
                proposed=grid.proposals[table],
            )
        if cleaned[table]:
            pending[table].update(
                _cleaning_cells(
                    cells[slots - 2 : slots],
                    grid.prefixes[table],
                    grid.proposals[table],
                )
            )
        if table in grid.added:
            # A table already here keeps the format it was added with.
            pending[table].update(
                format_settings(upload_text_format(grid.prefixes[table]))
            )


def _cleaning_cells(
    cells: Sequence[DeltaGenerator], prefix: str, saved: Mapping[str, Any]
) -> dict[str, Any]:
    """A table's *Missing-value codes* and *Remove repeated rows*, starting
    from its ``saved`` mapping; returns the settings they hold."""
    codes, repeated = cells
    table_options_ui.missing_codes_field(codes, prefix, saved)
    field_head(repeated, f"{prefix}_repeated_head", "Repeated rows", None)
    table_options_ui.repeated_rows_box(repeated, prefix, saved)
    return table_options_ui.cleaning_in_state(prefix, saved)


def _kept_frames(
    name: str, stored: dict[str, Any]
) -> dict[str, tuple[pd.DataFrame, list[Any]]]:
    """``{table: (frame, columns)}`` for each table with rows that ``stored``
    kept a copy of the files of: the first rows of the files read for the
    mapping the editor's fields hold now (`_editor_read_schema`, `_kept_head`),
    and the columns to offer — every column of the files, then what the read
    made (the file names, derived columns).

    A copy that cannot be read leaves the dataset to be edited from its
    stored frames (`_drop_unreadable_copy`)."""
    kept = kept_upload(stored)
    if kept is None:
        return {}
    try:
        tables = {
            str(kind): (table, _kept_head(table, kind, schema).frame)
            for kind, table in kept.tables.items()
            if isinstance(held := stored.get(str(kind)), pd.DataFrame)
            and not held.empty
            and (schema := _editor_read_schema(name, stored, kind))
        }
    except Exception as exc:  # an unreadable copy never costs the dataset
        _LOGGER.warning(
            "Could not read the files dataset %r was added from", name, exc_info=True
        )
        _drop_unreadable_copy(name, stored, exc)
        return {}
    return {
        table: (
            frame,
            [*files.columns, *(c for c in frame.columns if c not in files.columns)],
        )
        for table, (files, frame) in tables.items()
    }


#: ``(dataset, sentence)`` once a dataset's copy of its files could not be
#: read (`_drop_unreadable_copy`): the editor says the sentence.
_KEPT_UNREADABLE_KEY = "_remap_kept_unreadable"


def _copy_failure(problem: BaseException | None) -> tuple[str, bool]:
    """Why a dataset's copy of its files could not be read, as the editor
    words it, and whether for good: its files gone from the cache (``None``,
    or ``FileNotFoundError``) or no longer decoding are; anything else — the
    app out of memory, a busy disk — may pass."""
    if isinstance(problem, _UnreadableCopy):
        problem = problem.__cause__
    if problem is None or isinstance(problem, FileNotFoundError):
        return "is no longer in the app's cache", True
    if isinstance(problem, DamagedCopy):
        return "could not be read", True
    if isinstance(problem, MemoryError):
        return "could not be read just now, as the app ran out of memory", False
    return "could not be read just now", False


def _drop_unreadable_copy(
    name: str,
    stored: dict[str, Any],
    problem: BaseException | None,
    *,
    saving: bool = False,
) -> None:
    """Edit ``name`` from its stored frames, and rerun: the fields that named
    the files' columns go, so that they start again from the stored frames'
    own, and the editor says why (`_copy_failure`). A copy whose files are
    gone or damaged is dropped from the dataset; one that may read again is
    set aside until the page is reloaded, the dataset keeping it. A ✅ Save
    changes being carried out (``saving``), or waiting for this run's footer,
    saves nothing, and the editor says that too."""
    reason, for_good = _copy_failure(problem)
    kept = kept_upload(stored)
    if for_good:
        st.session_state["_datasets"][name] = {
            k: v for k, v in stored.items() if k != KEPT_UPLOAD_KEY
        }
    elif kept is not None:
        st.session_state[_KEPT_SET_ASIDE_KEY] = {
            **(st.session_state.get(_KEPT_SET_ASIDE_KEY) or {}),
            name: kept.signature(),
        }
    prefixes = tuple(
        f"{marker}remap_{name}_{kind}"
        for kind in (kept.tables if kept is not None else ())
        for marker in ("", "_mapped_columns_")
    )
    for key in [k for k in st.session_state if str(k).startswith(prefixes)]:
        discard_editor_value(key)
    if touched := st.session_state.get(TOUCHED_FIELDS_KEY):
        st.session_state[TOUCHED_FIELDS_KEY] = {
            key for key in touched if not str(key).startswith(prefixes)
        }
    forget_kept_reads()
    saving = bool(st.session_state.pop(REMAP_SAVE_KEY, None) == name) or saving
    st.session_state[_KEPT_UNREADABLE_KEY] = (
        name,
        f"The copy of the files this dataset was added from {reason}, so "
        + ("the changes were not saved, and " if saving else "")
        + (
            "the dataset is now"
            if for_good
            else "until the page is reloaded the dataset is"
        )
        + " edited from the columns it kept"
        + (": map the fields again, then save." if saving else ".")
        + ("" if for_good else f" {_SET_ASIDE_SAVE}"),
    )
    st.rerun()


#: What saving does to a copy set aside, as the editor says it.
_SET_ASIDE_SAVE = "The dataset keeps the copy unless you save changes before then."


def _editor_read_schema(
    name: str, stored: dict[str, Any], kind: TableKind
) -> dict[str, Any]:
    """The mapping the editor's fields for ``kind`` hold now — the saved one
    where a field has not drawn yet — which its files' first rows are read
    for, so a column picked is read on the next run: the mapping ✅ Save
    changes and the counts read for (`_edited_schemas`)."""
    specs = next(spec for key, _l, spec, _c in _REMAP_TABLES if key == kind)
    saved = (stored.get("schemas") or {}).get(kind) or {}
    return _over_saved(
        saved, column_mapping_in_state(f"remap_{name}_{kind}", specs, saved)
    )


def _pending_canvas_estimate(
    tables: dict[str, Any], pending: dict[str, Any], added: dict[str, Any]
) -> tuple[int, int]:
    """*Estimate from my data* on ✏️ Edit dataset: the screen the data **as it
    will be saved** needs — the pending mapping over ``tables``, the frames the
    editor maps (`_editor_canvas_estimate`), and a table being added in place
    of the one the dataset lacks.

    The stored frames' own ``x``/``y`` are the *old* mapping's; estimating from
    them and saving a new coordinate column beside it would store a screen that
    does not hold the data saved with it. A dataset can only add a table it has
    none of, so each table comes from exactly one place. Reuses the add
    screen's cached estimate (`wizard.c_estimate_canvas`), which projects just
    the mapped geometry columns rather than normalizing anything.
    """
    from scanpath_studio.ui.wizard import c_estimate_canvas

    frames: dict[str, Any] = {}
    for table in ("words", "fixations"):
        frame = added.get(table)
        if not isinstance(frame, pd.DataFrame) or frame.empty:
            frame = tables.get(table)
        if isinstance(frame, pd.DataFrame) and not frame.empty and pending.get(table):
            frames[table] = frame
    words, fixations = frames.get("words"), frames.get("fixations")
    word_schema = pending.get("words") if words is not None else None
    fixation_schema = pending.get("fixations") if fixations is not None else None
    return c_estimate_canvas(
        words,
        word_schema,
        fixations,
        fixation_schema,
        (frame_fingerprint(words), frame_fingerprint(fixations)),
        _screen_geometry({"words": word_schema, "fixations": fixation_schema}),
    )


def _screen_geometry(schemas: dict[str, Any]) -> tuple[Any, ...]:
    """The fields of the Words and Fixations mappings in ``schemas`` that
    the screen estimate reads (`wizard.geometry_key`): what its caches key
    on, so a pick of any other field does not estimate again."""
    from scanpath_studio.ui.wizard import (
        FIX_GEOMETRY_FIELDS,
        WORD_GEOMETRY_FIELDS,
        geometry_key,
    )

    return (
        geometry_key(schemas.get("words"), WORD_GEOMETRY_FIELDS),
        geometry_key(schemas.get("fixations"), FIX_GEOMETRY_FIELDS),
    )


def _editor_canvas_estimate(
    name: str, stored: dict[str, Any], pending: dict[str, Any], added: dict[str, Any]
) -> tuple[int, int]:
    """`_pending_canvas_estimate` over the frames ✏️ Edit dataset maps. A
    dataset that kept a copy of its files is measured from its stored frames
    while the edit maps their geometry as saved and adds no table — they have
    the extent of the data as it will be saved — and otherwise from its files
    read in full, under a loading card. Only the screen is kept, while the
    mapped geometry of Words and Fixations, whichever table it comes from, and
    the tables added hold."""
    kept = kept_upload(stored)
    if kept is None:
        return _pending_canvas_estimate(stored, pending, added)
    schemas, saved = _edited_schemas(stored, pending), stored.get("schemas") or {}
    tables = {
        kind: table
        for kind, table in kept.tables.items()
        if kind in (TableKind.WORDS, TableKind.FIXATIONS) and schemas.get(kind)
    }
    as_saved = not added and _screen_geometry(schemas) == _screen_geometry(saved)

    def estimate() -> tuple[int, int]:
        if as_saved:
            return compute_canvas_size(
                stored.get("words", pd.DataFrame()),
                stored.get("fixations", pd.DataFrame()),
            )
        read = _copy_reader()
        frames = {str(k): read(t, k, schemas[k]).frame for k, t in tables.items()}
        return _pending_canvas_estimate(frames, pending, added)

    key = (
        kept.signature(),
        _screen_geometry(schemas),
        tuple(frame_fingerprint(f) for f in added.values()),
    )
    try:
        with _copy_card(
            "remap_kept_estimate",
            f"Reading the files {dataset_display_name(name)} was added from",
        ):
            return frame_cache(_KEPT_ESTIMATE_SLOT, key, estimate)
    except _UnreadableCopy as exc:  # an unreadable copy never costs the dataset
        _drop_unreadable_copy(name, stored, exc)
        return _pending_canvas_estimate({}, pending, added)


#: The fields the pending-change preview spells out: schema key → the stored
#: frame's canonical column, and whether the field is an id (else a coordinate).
_PREVIEW_CHANGE_FIELDS = (
    ("participant", "participant_id", True),
    ("trial", "trial_id", True),
    ("screen_id", "screen_id", True),
    ("text_id", "text_id", True),
    ("x", "x", False),
    ("y", "y", False),
)
_PREVIEW_FIELD_LABELS = {
    "participant": "Participant ID",
    "trial": "Trial ID",
    "screen_id": "Screen ID",
    "text_id": "Text ID",
    "x": "X",
    "y": "Y",
}


def _pending_field_values(
    frame: pd.DataFrame, key: str, column: str | Sequence[str] | None, *, is_id: bool
) -> pd.Series:
    """What ``column`` gives field ``key`` on ``frame``'s rows, as text."""
    if not column:
        if key == "participant":
            return pd.Series("(one participant)", index=frame.index)
        if key == "text_id":
            # Normalization falls back to the trial id (`data.normalize`).
            return pd.Series("(the trial id)", index=frame.index)
        return pd.Series("(none)", index=frame.index)
    columns = [str(c) for c in trial_mapping_columns(column)]
    if any(c not in frame.columns for c in columns):
        return pd.Series("(none)", index=frame.index)
    if is_id:
        return trial_id_series(frame, column).astype(str)
    values = pd.to_numeric(frame[columns[0]], errors="coerce")
    return values.map(lambda v: "—" if pd.isna(v) else f"{v:,.6g}")


def pending_value_changes(
    frame: pd.DataFrame,
    schema: dict[str, Any],
    *,
    current: dict[str, Any] | None = None,
    current_frame: pd.DataFrame | None = None,
    limit: int = 3,
) -> list[dict[str, Any]]:
    """A few rows of what a pending remap does to ``frame``'s ids and
    coordinates — ``{"field", "now", "after"}`` per changed field, the values
    paired row by row (``now[i]`` becomes ``after[i]``).

    Pure, and cheap: it reads the head of ``frame`` through the mapping in
    force now and through the pending one (the same composition normalization
    uses, `data.trial_id_series`). ``current`` is the mapping in force, over a
    table as uploaded — read for it as ``current_frame``, when ``frame`` was
    read for the pending one, row for row the same files; without it
    ``frame`` is a stored frame, whose canonical columns are what the dataset
    says now. A field whose pending column is the one in force is unchanged
    and left out, so an untouched editor previews nothing.
    """
    head = frame.head(HEAD_ROWS)
    current_head = head if current_frame is None else current_frame.head(HEAD_ROWS)
    rows: list[dict[str, Any]] = []
    for key, canonical, is_id in _PREVIEW_CHANGE_FIELDS:
        if key not in schema:
            continue
        pending = schema.get(key)
        in_force = (
            current.get(key)
            if current is not None
            else canonical
            if canonical in frame.columns
            else None
        )
        if _column_parts(pending) == _column_parts(in_force):
            continue
        now = _pending_field_values(current_head, key, in_force, is_id=is_id)
        after = _pending_field_values(head, key, pending, is_id=is_id)
        if now.equals(after):
            # Another spelling of the same values — a composite Trial ID the
            # editor seeds as its parts, say — changes nothing.
            continue
        pairs = pd.DataFrame({"now": now, "after": after}).drop_duplicates().head(limit)
        rows.append(
            {
                "field": key,
                "now": pairs["now"].tolist(),
                "after": pairs["after"].tolist(),
            }
        )
    return rows


def _column_parts(column: object) -> list[str]:
    """A mapped field's columns, as text; none for an unmapped one."""
    return [str(c) for c in trial_mapping_columns(column)] if column else []


def _pending_keys(
    frame: pd.DataFrame, schema: dict[str, Any], fields: tuple[Any, ...]
) -> pd.DataFrame:
    """``frame``'s id columns as the pending mapping would build them."""
    return pd.DataFrame(
        {
            key: _pending_field_values(frame, key, schema.get(key), is_id=True)
            for key in fields
        }
    )


def _current_keys(frame: pd.DataFrame, fields: tuple[Any, ...]) -> pd.DataFrame:
    """``frame``'s id columns as it holds them, in its canonical columns."""
    canon = {key: column for key, column, _ in _PREVIEW_CHANGE_FIELDS}
    return pd.DataFrame(
        {
            key: (
                frame[canon[key]].astype(str)
                if canon[key] in frame.columns
                else pd.Series("(one participant)", index=frame.index)
            )
            for key in fields
        }
    )


_TRIAL_FIELDS = ("participant", "trial")
_SCREEN_FIELDS = (*_TRIAL_FIELDS, "screen_id")


class _CensusKeys(NamedTuple):
    """One side of a census: the readings' keys, row by row."""

    trials: pd.DataFrame
    #: The keys with each row's screen, for data with screens.
    screens: pd.DataFrame | None
    #: The Trial IDs the word boxes carry, when the readings are fixations.
    boxes: set[Any] | None


def _reading_table(frames: dict[str, Any]) -> tuple[pd.DataFrame | None, str]:
    """The table the readings are counted in — the fixations, else the words."""
    for table in ("fixations", "words"):
        frame = frames.get(table)
        if isinstance(frame, pd.DataFrame) and not frame.empty:
            return frame, table
    return None, ""


def _census_keys(frames: dict[str, Any]) -> _CensusKeys | None:
    """The keys normalized frames hold, in their canonical columns."""
    reading, table = _reading_table(frames)
    if reading is None:
        return None
    words = frames.get("words")
    boxes = (
        set(words["trial_id"].astype(str))
        if table == "fixations"
        and isinstance(words, pd.DataFrame)
        and not words.empty
        and "trial_id" in words.columns
        else None
    )
    return _CensusKeys(
        _current_keys(reading, _TRIAL_FIELDS),
        _current_keys(reading, _SCREEN_FIELDS)
        if "screen_id" in reading.columns
        else None,
        boxes,
    )


def _pending_census_keys(
    frames: dict[str, Any], pending: dict[str, Any], now: _CensusKeys
) -> _CensusKeys:
    """The keys the pending mapping builds over the frames ``now`` was read
    from."""
    reading, table = _reading_table(frames)
    assert reading is not None
    schema = pending.get(table) or {}
    word_schema = pending.get("words") or {}
    return _CensusKeys(
        _pending_keys(reading, schema, _TRIAL_FIELDS),
        _pending_keys(reading, schema, _SCREEN_FIELDS)
        if schema.get("screen_id")
        else None,
        set(_pending_keys(frames["words"], word_schema, ("trial",))["trial"])
        if now.boxes is not None and word_schema
        else now.boxes,
    )


@st.cache_data(show_spinner=False, max_entries=8)
def _c_pending_census(
    _frames: dict[str, Any],
    _metadata: dict[str, Any],
    pending_json: str,
    fingerprints: tuple[FrameKey | None, ...],
) -> list[dict[str, Any]]:
    """``pending_census``, cached on the frames' fingerprints and the mapping."""
    del fingerprints  # Only the cache reads them.
    return pending_census(_frames, json.loads(pending_json), _metadata)


def pending_census(
    frames: dict[str, Any], pending: dict[str, Any], metadata: dict[str, Any]
) -> list[dict[str, Any]]:
    """Counts before and after a pending remap of stored frames —
    ``{"what", "now", "after"}`` (`census_rows`), the pending mapping's keys
    built over the frames' own columns. Reads every row, which is why the
    editor runs it only on request.
    """
    now = _census_keys(frames)
    if now is None:
        return []
    return census_rows(now, _pending_census_keys(frames, pending, now), metadata)


def census_rows(
    now: _CensusKeys, after: _CensusKeys, metadata: dict[str, Any]
) -> list[dict[str, Any]]:
    """Counts before and after a remap — ``{"what", "now", "after"}``.

    Trials (and screens, where the data has them) as each side splits them,
    and whether what hangs off those ids still finds them: the word boxes the
    fixations' trials point at, and an attached participant or trial table.
    """
    rows: list[dict[str, Any]] = [
        {
            "what": "Trials",
            "now": len(now.trials.drop_duplicates()),
            "after": len(after.trials.drop_duplicates()),
        }
    ]
    if now.screens is not None or after.screens is not None:
        rows.append(
            {
                "what": "Screens",
                "now": len(_screen_keys(now).drop_duplicates()),
                "after": len(_screen_keys(after).drop_duplicates()),
            }
        )
    if now.boxes is not None:
        trials_now, trials_after = set(now.trials["trial"]), set(after.trials["trial"])
        boxes_after = now.boxes if after.boxes is None else after.boxes
        rows.append(
            {
                "what": "Trials with word boxes",
                "now": f"{len(trials_now & now.boxes)} of {len(trials_now)}",
                "after": f"{len(trials_after & boxes_after)} of {len(trials_after)}",
            }
        )
    return rows + _metadata_census_rows(now, after, metadata)


def _screen_keys(keys: _CensusKeys) -> pd.DataFrame:
    """A side's screen keys; its trials, for data without screens."""
    return keys.trials if keys.screens is None else keys.screens


def _metadata_census_rows(
    now: _CensusKeys, after: _CensusKeys, metadata: dict[str, Any]
) -> list[dict[str, Any]]:
    """Whether an attached participant or trial table still finds the readers
    and trials."""
    rows = []
    readers = metadata.get("participants")
    if isinstance(readers, pd.DataFrame) and "participant_id" in readers.columns:
        known = set(readers["participant_id"].astype(str))
        before, later = set(now.trials["participant"]), set(after.trials["participant"])
        rows.append(
            {
                "what": "Participants in the participant table",
                "now": f"{len(before & known)} of {len(before)}",
                "after": f"{len(later & known)} of {len(later)}",
            }
        )
    trials = metadata.get("trials")
    if isinstance(trials, pd.DataFrame) and "trial_id" in trials.columns:
        by_reader = "participant_id" in trials.columns
        cols = ["participant", "trial"] if by_reader else ["trial"]
        table_cols = ["participant_id", "trial_id"] if by_reader else ["trial_id"]
        known = set(map(tuple, trials[table_cols].astype(str).to_numpy()))
        before = set(map(tuple, now.trials[cols].to_numpy()))
        later = set(map(tuple, after.trials[cols].to_numpy()))
        rows.append(
            {
                "what": "Trials in the trial table",
                "now": f"{len(before & known)} of {len(before)}",
                "after": f"{len(later & known)} of {len(later)}",
            }
        )
    return rows


#: The editor asked for the pending-change census (a `_remap_*` key, so it ends
#: with the edit).
_PREVIEW_CENSUS_KEY = "_remap_preview_census"


def _reading_pairs(frames: dict[str, Any], pending: dict[str, Any]) -> pd.DataFrame:
    """Each stored frame's reading keys now and under the pending mapping, row
    by row — ``old_``/``new_`` participant and trial — once per pair."""
    transitions = []
    for kind, frame in frames.items():
        if (
            frame is None
            or frame.empty
            or not {"participant_id", "trial_id"} <= set(frame)
        ):
            continue
        old = _current_keys(frame, _TRIAL_FIELDS).reset_index(drop=True)
        schema = {
            "participant": "participant_id",
            "trial": "trial_id",
            **(pending.get(kind) or {}),
        }
        new = _pending_keys(frame, schema, _TRIAL_FIELDS).reset_index(drop=True)
        transitions.append(
            pd.concat(
                [old.add_prefix("old_"), new.add_prefix("new_")], axis=1
            ).drop_duplicates()
        )
    return _distinct_pairs(transitions)


def _distinct_pairs(transitions: list[pd.DataFrame]) -> pd.DataFrame:
    if not transitions:
        return pd.DataFrame()
    return pd.concat(transitions, ignore_index=True).drop_duplicates()


@st.cache_data(show_spinner=False, max_entries=8)
def _c_reading_pairs(_frames: dict[str, Any], key: str) -> pd.DataFrame:
    """``_reading_pairs``, cached on ``key``: the mapping and the frames'
    fingerprints, as JSON."""
    return _reading_pairs(_frames, json.loads(key)["pending"])


def reading_keys(converted: Converted) -> dict[str, pd.DataFrame]:
    """A conversion's reading keys, row by row, by table: the fixations' and
    the raw gaze's — the words' only without fixations, since a Words table
    shared by the readings repeats its rows once per reader."""
    reading = "words" if converted.fixations.empty else "fixations"
    return {
        kind: _current_keys(frame, _TRIAL_FIELDS)
        for kind in (reading, "raw_gaze")
        if {"participant_id", "trial_id"} <= set(frame := getattr(converted, kind))
    }


def converted_reading_pairs(
    now: Mapping[str, pd.DataFrame],
    after: Converted,
    unchanged: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """The reading keys of two conversions of the same files, row by row —
    ``now``'s (`reading_keys`) and ``after``'s: a row normalization keeps
    carries its read row's label in both — and the readings of ``unchanged``,
    a table both convert alike, each paired with itself. A reading whose every
    row the edited mapping leaves out pairs with no key (``NaN``); a row only
    the edited mapping keeps has no pair."""
    transitions = [
        old.add_prefix("old_")
        .join(_current_keys(new, _TRIAL_FIELDS).add_prefix("new_"), how="left")
        .drop_duplicates()
        for kind, old in now.items()
        if {"participant_id", "trial_id"} <= set(new := getattr(after, kind))
    ]
    if unchanged is not None and {"participant_id", "trial_id"} <= set(unchanged):
        held = distinct_key_codes(unchanged)[1].to_frame(index=False)
        held.columns = ["participant", "trial"]
        transitions.append(
            pd.concat([held.add_prefix("old_"), held.add_prefix("new_")], axis=1)
        )
    pairs = _distinct_pairs(transitions)
    if pairs.empty:
        return pairs
    # A reading some of whose rows are kept keeps its reading.
    left_out = pairs["new_participant"].isna() | pairs["new_trial"].isna()
    kept = pd.MultiIndex.from_frame(
        pairs.loc[~left_out, ["old_participant", "old_trial"]]
    )
    old = pd.MultiIndex.from_frame(pairs[["old_participant", "old_trial"]])
    return pairs[~(left_out & old.isin(kept))].reset_index(drop=True)


def _annotation_summary(entry: Mapping[str, Any]) -> str:
    """What a reading's annotation says: its note, else its tags, its star and
    how many fixations and words it marks."""
    said = entry.get("note") or ", ".join(entry.get("tags", []))
    counts = [
        f"{len(marks)} annotated {kind if len(marks) != 1 else kind.removesuffix('s')}"
        for kind in KINDS
        if (marks := entry.get(kind))
    ]
    own = said or ("Favorite" if entry.get("star") else "")
    return " · ".join([*([own] if own else []), *counts])


def reading_changes(pairs: pd.DataFrame, annotations: dict[Any, Any]) -> pd.DataFrame:
    """The reading keys a remap renames, splits or merges — from the distinct
    ``old_``/``new_`` key pairs — with the annotations whose reading no key
    keeps."""
    if pairs.empty:
        return pd.DataFrame()
    old_cols, new_cols = (
        ["old_participant", "old_trial"],
        ["new_participant", "new_trial"],
    )
    pairs = pairs[[*old_cols, *new_cols]]
    outs = pairs.groupby(old_cols).size()
    ins = pairs.groupby(new_cols).size()
    remaining = set(ins.index)
    notes = {}
    for key, entry in annotations.items():
        if key[:2] not in remaining:
            label = "Whole trial" if len(key) == 2 else f"Screen {key[2]}"
            notes.setdefault(key[:2], []).append(
                f"{label} · {_annotation_summary(entry)}"
            )
    changes = []
    for p, t, new_p, new_t in pairs.itertuples(index=False, name=None):
        old, new = (p, t), (new_p, new_t)
        if pd.isna(new_p) or pd.isna(new_t):
            # Every row of the reading is left out (`converted_reading_pairs`).
            changes.append([p, t, "", "", "Left out", "\n".join(notes.get(old, []))])
            continue
        split, merged = outs[old] > 1, ins[new] > 1
        if old != new or split or merged:
            kind = (
                "Split and merged"
                if split and merged
                else "Split"
                if split
                else "Merged"
                if merged
                else "Renamed"
            )
            changes.append([p, t, new_p, new_t, kind, "\n".join(notes.get(old, []))])
    return pd.DataFrame(
        changes,
        columns=[*old_cols, *new_cols, "change", "annotations losing their reading"],
    )


def _render_pending_change_preview(
    name: str, stored: dict[str, Any], pending: dict[str, Any]
) -> None:
    """What ✅ Save changes would do to the ids and coordinates — before it does.

    A changed pick is otherwise only a different column name in its select,
    and its effect (readings merged by a coarser Trial ID, a metadata table
    that no longer finds its readers) shows after the save. Shown only once a
    stored table's id or coordinate mapping differs from what is saved: a few
    rows of now → after (`pending_value_changes`), and on request the counts and
    joins (`pending_census`), which read every row.

    A dataset that kept a copy of its files is previewed over them: a few
    rows through the mapping in force and through the pending one, both in the
    files' own names, and the counts from the dataset converted under each
    (`_kept_census`). One stored without a copy is previewed over its stored
    frames' canonical columns.
    """
    kept = kept_upload(stored)
    names_by_table = (stored.get("column_names") or {}) if kept is None else {}
    changes = _pending_changes(name, stored, pending)
    if not changes:
        _forget_counts()
        return
    box = st.container(border=True, key=f"remap_preview_{name}")
    box.markdown(f"**{ICONS['preview']} What Save changes will do**")
    lines = []
    for table, row in changes:
        names = ColumnNames.from_payload(names_by_table.get(table))
        column = (pending.get(table) or {}).get(row["field"])
        source = (
            " + ".join(names.display(c) for c in trial_mapping_columns(column))
            if column
            else "made by the app"
        )
        pairs = ", ".join(
            f"`{a}` → `{b}`" if a != b else f"`{a}`"
            for a, b in zip(row["now"], row["after"], strict=True)
        )
        lines.append(
            f"- **{TABLE_LABELS[table]} · {_PREVIEW_FIELD_LABELS[row['field']]}** "
            f"from {source}: {pairs}"
        )
    box.markdown("\n".join(lines))
    signature = _editor_signature(pending, {}, aggregate=_aggregating(name, stored))
    if st.session_state.get(_PREVIEW_CENSUS_KEY) != signature:
        # What the last count made is another mapping's.
        _forget_counts()
        box.button(
            f"{ICONS['search']} Count trials and check joins",
            key=f"remap_preview_census_{name}",
            on_click=lambda: st.session_state.__setitem__(
                _PREVIEW_CENSUS_KEY, signature
            ),
            help="Count the trials and screens this mapping makes, and check "
            "that the word boxes and any attached participant or trial table "
            "still find them. Reads every row.",
        )
        return
    counted = _preview_census(name, stored, kept, pending, box)
    if counted is None:
        return
    census, pairs = counted
    box.dataframe(
        pd.DataFrame(
            [
                {"": r["what"], "Now": str(r["now"]), "After saving": str(r["after"])}
                for r in census
            ]
        ),
        hide_index=True,
        width="stretch",
    )
    if any(r["what"] == "Trials" and int(r["after"]) < int(r["now"]) for r in census):
        box.warning(
            "This mapping makes fewer trials, so some separate readings would be "
            "merged into one scanpath.",
            icon=ICONS["warning"],
        )
    from ..dataio.annotations import store_for

    affected = reading_changes(pairs, store_for(st.session_state, name))
    if not affected.empty:
        box.caption(
            "Reading IDs after saving this mapping. Existing annotations stay under their original keys."
        )
        box.dataframe(affected, hide_index=True)


def _pending_changes(
    name: str, stored: dict[str, Any], pending: dict[str, Any]
) -> list[tuple[str, dict[str, Any]]]:
    """``(table, row)`` for each id or coordinate the pending mapping reads
    differently (`pending_value_changes`): over the first rows of the files
    read for each mapping, for a dataset that kept a copy of them; else over
    its stored frames."""
    kept = kept_upload(stored)
    current = None if kept is None else stored.get("schemas") or {}
    changes = []
    with _copy_card(
        "remap_kept_heads_preview",
        f"Reading the files {dataset_display_name(name)} was added from",
    ):
        uploaded = _kept_frames(name, stored)
        for table in ("fixations", "words", "raw_gaze"):
            frame = uploaded[table][0] if table in uploaded else stored.get(table)
            schema = pending.get(table)
            if not isinstance(frame, pd.DataFrame) or frame.empty or not schema:
                continue
            in_force = None if current is None else current.get(table) or {}
            changes.extend(
                (table, row)
                for row in pending_value_changes(
                    frame,
                    schema,
                    current=in_force,
                    current_frame=_kept_frame_in_force(
                        kept, TableKind(table), in_force
                    ),
                )
            )
    return changes


def _preview_census(
    name: str,
    stored: dict[str, Any],
    kept: KeptUpload | None,
    pending: dict[str, Any],
    box: DeltaGenerator,
) -> tuple[list[dict[str, Any]], pd.DataFrame] | None:
    """The counts and reading key pairs the preview shows on request, against
    the participant and trial tables attached — ``None`` once ``box`` says why
    the mapping cannot make them."""
    from scanpath_studio.dataio import metadata as md

    participant_table = st.session_state.get(md.SESSION_KEY)
    trial_table = st.session_state.get(md.TRIAL_SESSION_KEY)
    metadata = {
        "participants": getattr(participant_table, "frame", None),
        "trials": getattr(trial_table, "frame", None),
    }
    # Held run after run and never written into (joining or replacing a table
    # makes a new frame), so the census key hashes each once, not every rerun.
    vouch_for_frames(tuple(metadata.values()))
    try:
        if kept is None:
            return _stored_census(stored, pending, metadata)
        with _copy_card(
            "remap_kept_census",
            "Counting trials and checking joins",
            slot=box.empty(),
        ):
            return _kept_census(name, stored, kept, pending, metadata)
    except _UnreadableCopy as exc:  # an unreadable copy never costs the dataset
        _drop_unreadable_copy(name, stored, exc)
        return None
    except Exception as exc:  # a mapping the data does not fit, said in place
        from scanpath_studio.ui.uploads import mapping_failure_problem

        box.error(mapping_failure_problem(exc), icon=ICONS["error"])
        return None


def _kept_frame_in_force(
    kept: KeptUpload | None, kind: TableKind, schema: dict[str, Any] | None
) -> pd.DataFrame | None:
    """The first rows of ``kind``'s files read for the mapping in force, when
    the dataset kept a copy of them: the editor's own read is for the edited
    mapping, which may not read the columns in force."""
    table = kept.tables.get(kind) if kept is not None else None
    if table is None or not schema:
        return None
    return _kept_head(table, kind, schema).frame


def _stored_census(
    stored: dict[str, Any], pending: dict[str, Any], metadata: dict[str, Any]
) -> tuple[list[dict[str, Any]], pd.DataFrame]:
    """The census (`pending_census`) and the reading key pairs
    (`_reading_pairs`) of a dataset stored without a copy of its files, over
    its stored frames — both cached, since the preview reruns with the page."""
    frames = {
        table: frame
        for table in ("words", "fixations")
        if isinstance(frame := stored.get(table), pd.DataFrame)
    }
    pending_json = json.dumps(pending, sort_keys=True, default=str)
    census = _c_pending_census(
        frames,
        metadata,
        pending_json,
        tuple(
            frame_fingerprint(f) if isinstance(f, pd.DataFrame) else None
            for f in (*frames.values(), *metadata.values())
        ),
    )
    readings = {**frames, "raw_gaze": stored.get("raw_gaze")}
    pairs = _c_reading_pairs(
        readings,
        json.dumps(
            {
                "pending": pending,
                "frames": [
                    frame_fingerprint(f) if isinstance(f, pd.DataFrame) else None
                    for f in readings.values()
                ],
            },
            sort_keys=True,
            default=str,
        ),
    )
    return census, pairs


def _kept_census(
    name: str,
    stored: dict[str, Any],
    kept: KeptUpload,
    pending: dict[str, Any],
    metadata: dict[str, Any],
) -> tuple[list[dict[str, Any]], pd.DataFrame]:
    """The census and the reading key pairs of a dataset that kept a copy of
    its files, from the dataset converted from it under the edited mapping:
    its counts against the stored frames', and its readings row by row against
    the copy converted under the mapping in force (`converted_reading_pairs`)
    — so a repeated reading's suffix, a participant the app made up and a Words
    table shared by the readings count as ✅ Save changes would make them.
    Kept while its inputs hold, since the preview reruns with the page.
    Raises `_UnreadableCopy` for a copy that does not read, and what the
    conversion raises.

    The mapping in force is converted again rather than paired from the
    stored frames: the recovery cache stores those without their row labels,
    and the pairs go row by row. Only that conversion's reading keys are kept
    (`_kept_keys_in_force`), and they are taken before the edited mapping's
    conversion is made, so the two are never held at once. Raw gaze the edit
    maps as saved is in neither (`_gaze_as_stored`): its readings pair with
    themselves."""
    schemas = stored.get("schemas") or {}
    edited = _edited_schemas(stored, pending)
    after_kept = kept.with_aggregate(aggregate=_aggregating(name, stored))

    def build() -> tuple[list[dict[str, Any]], pd.DataFrame]:
        read = _copy_reader()
        in_force = _kept_keys_in_force(stored, kept, edited, read)
        after = _kept_conversion(stored, after_kept, edited, read)
        now_keys, after_keys = _census_keys(stored), _census_keys(after._asdict())
        census = (
            census_rows(now_keys, after_keys, metadata)
            if now_keys is not None and after_keys is not None
            else []
        )
        unchanged = after.raw_gaze if _gaze_as_stored(stored, kept, edited) else None
        return census, converted_reading_pairs(in_force, after, unchanged)

    frames = [stored.get(t) for t in ("words", "fixations", "raw_gaze")]
    return frame_cache(
        _KEPT_CENSUS_SLOT,
        (
            kept.signature(),
            after_kept.signature(),
            hashable_key(schemas),
            hashable_key(edited),
            tuple(
                frame_fingerprint(f) if isinstance(f, pd.DataFrame) else None
                for f in (*frames, *metadata.values())
            ),
        ),
        build,
    )


def _kept_conversion(
    stored: dict[str, Any],
    kept: KeptUpload,
    schemas: dict[str, Any],
    read: Callable[[KeptTable, TableKind, dict[str, Any]], SourceTable] | None = None,
) -> Converted:
    """The dataset converted from its copy under the edited mapping
    ``schemas`` (`_converted_copy`), kept while the editor is open: the one
    ✅ Save changes stores."""
    return frame_cache(
        _KEPT_PREVIEW_SLOT,
        (kept.signature(), hashable_key(schemas)),
        lambda: _converted_copy(stored, kept, schemas, read or _copy_reader()),
    )


def _kept_keys_in_force(
    stored: dict[str, Any],
    kept: KeptUpload,
    edited: dict[str, Any],
    read: Callable[[KeptTable, TableKind, dict[str, Any]], SourceTable],
) -> dict[str, pd.DataFrame]:
    """The reading keys (`reading_keys`) of the dataset converted from its
    copy under the mapping in force — but raw gaze the ``edited`` mapping maps
    as saved (`_gaze_as_stored`) — kept while the editor is open; the
    conversion itself goes once they are taken."""
    schemas = stored.get("schemas") or {}
    as_stored = _gaze_as_stored(stored, kept, edited)
    reading = {k: s for k, s in schemas.items() if not (as_stored and k == "raw_gaze")}
    return frame_cache(
        _KEPT_KEYS_SLOT,
        (kept.signature(), hashable_key(reading)),
        lambda: reading_keys(convert(read_kept(kept, reading, read=read), reading)),
    )


def _gaze_as_stored(
    stored: dict[str, Any], kept: KeptUpload, schemas: dict[str, Any]
) -> bool:
    """Whether converting ``kept`` under ``schemas`` gives the raw gaze
    ``stored`` holds: the copy's own raw gaze, mapped as saved. Its conversion
    reads no other table (`source_tables.convert_raw_gaze`), so that raw gaze
    is kept, neither read nor converted again."""
    held = stored.get("raw_gaze")
    return (
        TableKind.RAW_GAZE in kept.tables
        and isinstance(held, pd.DataFrame)
        and not held.empty
        and bool(
            schemas.get("raw_gaze") == (stored.get("schemas") or {}).get("raw_gaze")
        )
    )


def _converted_copy(
    stored: dict[str, Any],
    kept: KeptUpload,
    schemas: dict[str, Any],
    read: Callable[[KeptTable, TableKind, dict[str, Any]], SourceTable],
    added: Mapping[TableKind, SourceTable] | None = None,
) -> Converted:
    """``kept``, with any tables ``added``, converted under ``schemas`` the way
    ➕ Add dataset converts an upload, with the tables converted
    (`Converted.sources`). Raw gaze mapped as saved is the stored one
    (`_gaze_as_stored`), neither read nor converted. Raises `_UnreadableCopy`
    for a copy that does not read, and what the conversion raises."""
    as_stored = _gaze_as_stored(stored, kept, schemas)
    reading = {k: s for k, s in schemas.items() if not (as_stored and k == "raw_gaze")}
    tables = {**read_kept(kept, reading, read=read).tables, **(added or {})}
    sources = SourceTables(tables, aggregate_char_boxes=kept.aggregate_char_boxes)
    result = convert(sources, reading)._replace(sources=sources.without_rows())
    if not as_stored:
        return result
    names = (stored.get("column_names") or {}).get("raw_gaze")
    return result._replace(
        raw_gaze=stored["raw_gaze"],
        names={**result.names, "raw_gaze": ColumnNames.from_payload(names)},
    )


def _with_gaze_as_stored(
    entry: dict[str, Any], stored: dict[str, Any]
) -> dict[str, Any]:
    """``entry`` with what ``stored`` records of its raw gaze, for raw gaze the
    edit maps as saved, which is not read again (`_converted_copy`): the
    columns it left out, and those of its mapping derived from text."""
    mapping = (stored.get("schemas") or {}).get("raw_gaze") or {}
    mapped = {
        str(c)
        for v in column_fields(mapping).values()
        if v
        for c in trial_mapping_columns(v)
    }
    derived = (stored.get("source_recipe") or {}).get("derived") or []
    recipe = entry["source_recipe"]
    return {
        **entry,
        "dropped_columns": {
            **entry["dropped_columns"],
            "raw_gaze": (stored.get("dropped_columns") or {}).get("raw_gaze", []),
        },
        "source_recipe": {
            **recipe,
            "derived": sorted({*recipe["derived"], *mapped.intersection(derived)}),
        },
    }


#: ✏️ Edit dataset's own widget namespace — ``remap_<dataset>_…``: every
#: mapping select, coordinate-format radio, aggregation toggle and table
#: uploader on the screen. Clear the stored draft when the edit finishes.
EDITOR_WIDGET_PREFIX = "remap_"


def discard_editor_widgets() -> None:
    """Forget every answer the editor's widgets hold.

    Run when an edit ends (✕ Cancel, ✅ Save changes) and when a fresh one
    opens: a mapping widget seeds itself from the saved dataset only when its
    key is absent, so a key left behind by a cancelled edit would reopen the
    editor on the abandoned pick — and the dirty baseline, captured from those
    picks, would then call it unchanged. The field-touch marks and the
    column-universe markers that go with those keys go too, and so does the
    Recording setup form's ``edit_*_setup_*`` keys. The add screen's
    ``col_map_*`` keys are a different namespace and are not touched.
    """
    session = st.session_state
    marker = f"_mapped_columns_{EDITOR_WIDGET_PREFIX}"
    for key in [
        k
        for k in list(session)
        if isinstance(k, str)
        and (
            k.startswith((EDITOR_WIDGET_PREFIX, marker))
            # The Recording setup form (`wizard.wizard_setup_step` under
            # ``edit_<dataset>`` / ``edit_src_<token>``) persists its widgets
            # too and seeds them with `setdefault`, so a cancelled setup edit
            # would come back the same way.
            or (k.startswith("edit_") and "_setup_" in k)
        )
    ]:
        discard_editor_value(key)
    touched = session.get(TOUCHED_FIELDS_KEY)
    if touched:
        session[TOUCHED_FIELDS_KEY] = {
            key for key in touched if not str(key).startswith(EDITOR_WIDGET_PREFIX)
        }
    # What the editor read and made from a dataset's copy of its files goes
    # with it.
    forget_kept_reads()
    forget_frame_cache(_KEPT_KEYS_SLOT)
    forget_frame_cache(_KEPT_ESTIMATE_SLOT)


def _render_mapping_source_note(name: str, stored: dict[str, Any]) -> None:
    """Say where the editor's columns come from: a MultiplEYE session set, the
    copy of the files the dataset was added from, or only the columns kept
    when it was added — and why, when a copy could not be read."""
    if is_multipleye_entry(stored):
        st.caption(
            "These tables were created from a MultiplEYE session set. Changes here "
            "apply within the app. Code copied from Share → Code reloads the original"
            " session set."
        )
    elif (kept := kept_upload(stored)) is not None:
        from scanpath_studio.dataio.persistence import copy_unsaved

        if kept.missing_files():
            # Removed from the cache folder since (by another session sharing
            # it, say): said now, before a field draws from a read of them.
            _drop_unreadable_copy(name, stored, None)
        st.caption(
            "Choose which columns contain the IDs, positions and other values the app"
            " needs. Every column of the files the dataset was added from is "
            "available, including those not kept then: the app keeps a copy of "
            "those files with the dataset, which never leaves the app."
            + (
                " The copy could not be saved, so it lasts until the page is reloaded."
                if copy_unsaved(kept)
                else ""
            )
        )
    else:
        unreadable = st.session_state.get(_KEPT_UNREADABLE_KEY)
        if isinstance(unreadable, tuple) and unreadable[0] == name:
            st.warning(unreadable[1], icon=ICONS["warning"])
        elif _copy_set_aside(name, st.session_state["_datasets"].get(name) or {}):
            st.warning(
                "The copy of the files this dataset was added from could not be "
                "read earlier, so until the page is reloaded the dataset is edited "
                f"from the columns it kept. {_SET_ASIDE_SAVE}",
                icon=ICONS["warning"],
            )
        st.caption(
            "Choose which columns contain the IDs, positions and other values the app"
            " needs. Only columns kept during import are available. To use a column "
            "that is missing, remove the dataset and add it again from its files."
        )


def _render_remap_editor(
    name: str,
    stored: dict[str, Any],
    uploads_host: DeltaGenerator | None = None,
    setup_host: DeltaGenerator | None = None,
) -> None:
    """Editable column-mapping form for a stored dataset (the surviving columns).

    Renders one ``column_mapping_ui`` per present table seeded with the current
    mapping, a note listing columns dropped at import, and an Apply button. The
    widget keys are namespaced by dataset name so switching datasets never feeds
    a stale column to a selectbox (which would raise).

    The *Column mapping* heading is the page section's, rendered by
    ``app.main`` above whichever of the three modes applies — this function does
    not title itself. **Recording setup** renders into ``setup_host``, the
    editor's own numbered part, so this function draws mapping and nothing
    else. Without a host the setup renders here, under a ``##### `` heading
    after a rule."""
    stored = _editor_entry(name, stored)
    if _REMAP_BASELINE_KEY not in st.session_state:
        # A fresh edit (the baseline is captured at the end of its first
        # render): start every field from the saved dataset, whatever an
        # earlier edit left in the widgets.
        discard_editor_widgets()
    # The dataset table's ✏️ Edit both opened this dataset and sent the
    # user here, so say so — otherwise the page has silently changed under them
    # and the mapping form is several screens down.
    if st.session_state.pop(FOCUS_MAPPING_KEY, None) == name:
        st.info(
            f"Editing **{md_literal(dataset_display_name(name))}**. Its mapping and saved tables are below."
        )
    _render_mapping_source_note(name, stored)
    # The same wide option lists the add-dataset screen gets — this is
    # the same mapping, in the same shape.
    st.markdown(mapping_menu_css(), unsafe_allow_html=True)
    composite = list(stored.get("composite_trial_columns") or [])
    # Before the grid, because Streamlit's creation order is screen order and
    # a table's fields cannot render above the file they map. It gets a slot of
    # its own at the **top of the page** — the add screen puts every upload
    # above the mapping, and "add the table this dataset is missing" is the
    # same kind of decision. Falls back to here when no slot is passed.
    added = _render_missing_table_uploads(
        name, stored, host=uploads_host if uploads_host is not None else st
    )
    pending: dict[str, Any] = _render_remap_fields(name, stored, composite, added)
    st.session_state["_remap_pending_schemas"] = pending
    _render_pending_change_preview(name, stored, pending)

    # The add and edit flows share the same three-column Recording setup
    # renderer. Editing starts from the saved values and publishes only when
    # Save changes runs, so unfinished edits never leak into the plot.
    from scanpath_studio.dataio.experimental_setup import SetupSnapshot
    from scanpath_studio.ui.wizard import wizard_setup_step

    setup_box = st if setup_host is None else setup_host
    if setup_host is None:
        st.divider(gap=DATA_PAGE_DIVIDER_GAP)
        st.markdown("##### Recording setup")
        st.caption(
            "Screen resolution, monitor dimensions, and the size, font and colors of the "
            "reading text."
        )
    initial_setup = SetupSnapshot.from_dict(
        stored.get("setup") or {}, fallback=SetupSnapshot()
    )
    word_frame = stored.get("words")
    fixation_frame = stored.get("fixations")
    # The add screen offers *Scale to the word boxes* whenever
    # there is a Words table at all (`has_boxes=has_words`), not only when every
    # box column is mapped. This screen has to ask the same thing of **either**
    # source of a Words table: the one already stored, or one sitting in the
    # uploader above and not yet saved — added != {} the moment a table is
    # attached there, well before ✅ Save changes runs, and the option
    # disappearing until after the save would be backwards: it is exactly the
    # setup question you want answered *before* committing to a new table.
    has_boxes = bool(
        (isinstance(word_frame, pd.DataFrame) and not word_frame.empty)
        or (added or {}).get("words") is not None
    )
    setup = wizard_setup_step(
        setup_box,
        word_frame if isinstance(word_frame, pd.DataFrame) else pd.DataFrame(),
        fixation_frame if isinstance(fixation_frame, pd.DataFrame) else pd.DataFrame(),
        has_boxes=has_boxes,
        key_prefix=f"edit_{name}",
        initial=initial_setup,
        publish=False,
        estimate=partial(_editor_canvas_estimate, name, stored, pending, added or {}),
    )
    st.session_state["_remap_pending_setup"] = setup.to_dict()
    # Is there anything to lose by leaving? A table uploaded here is
    # unsaved by definition; otherwise it is whether the mapping or the setup
    # reads differently from the moment the editor opened. Comparing against the
    # *opening* state rather than against the stored entry is what makes an
    # untouched editor read as clean: the seeds the pickers start from are not
    # always spelled the way the saved schema is, and the question ✕ Cancel asks
    # is "did you change anything", not "does this differ from disk".
    signature = _editor_signature(
        pending, setup.to_dict(), aggregate=_aggregating(name, stored)
    )
    baseline = st.session_state.get(_REMAP_BASELINE_KEY)
    if baseline is None:
        st.session_state[_REMAP_BASELINE_KEY] = baseline = signature
    renamed = str(st.session_state.get(EDITOR_NAME_FIELD_KEY) or "").strip()
    st.session_state[REMAP_DIRTY_KEY] = (
        bool(added)
        or signature != baseline
        or (bool(renamed) and renamed != dataset_display_name(name))
    )

    dropped = stored.get("dropped_columns") or {}
    flat = sorted({c for cols in dropped.values() for c in (cols or [])})
    if flat:
        # A popover keeps the (often long) dropped-column list out of the way —
        # zero footprint until opened, then a height-capped, searchable table.
        with st.popover(
            f"{ICONS['warning']} {plural(len(flat), 'column')} dropped at import"
        ):
            st.caption(
                "These columns were not kept when the dataset was added. Map one "
                "above to use it."
                if kept_upload(stored) is not None
                else "These columns were not kept when the dataset was added. Add "
                "the dataset again to keep them."
            )
            st.dataframe(
                pd.DataFrame({"Dropped column": flat}),
                hide_index=True,
                width="stretch",
                height=320,
            )
    # ✅ Save changes is not rendered here: it belongs at the foot of the
    # whole screen the way ✅ Add dataset does — this section is the first of
    # six, so a commit button at its end would sit in the middle of the page.
    # `render_dataset_editor_footer` draws it into a slot `app.main` reserves
    # last.


#: What the editor looked like when it opened, and whether it looks
#: different now. The baseline is captured on the editor's first render (every
#: `_remap_*` key is cleared when it opens or closes, so an absent baseline
#: *means* "just opened") and compared on every render after.
_REMAP_BASELINE_KEY = "_remap_baseline"
REMAP_DIRTY_KEY = "_remap_dirty"
#: ✏️ Edit dataset's **Name** field, swept with the rest of the edit on
#: Cancel and on ✅ Save changes.
EDITOR_NAME_FIELD_KEY = "dataset_editor_name"


def _editor_signature(
    pending: dict[str, Any], setup_payload: dict[str, Any], *, aggregate: bool = False
) -> str:
    """A stable, comparable rendering of everything ✅ Save changes would save:
    the mapping, the setup and whether the character boxes are merged.

    JSON with sorted keys rather than the dicts themselves: a mapping value may
    be a string or a list (a composite trial id), and Streamlit hands those back
    as new objects every run, so identity comparison is useless and `==` on
    nested structures is fragile about list-vs-tuple.
    """
    return json.dumps(
        {"schemas": pending, "setup": setup_payload, "aggregate": aggregate},
        sort_keys=True,
        default=str,
    )


def dataset_editor_is_dirty() -> bool:
    """Whether the open editor holds anything ✅ Save changes has not saved.

    Read by ✕ Cancel, which asks for confirmation only when there is something
    to lose. **Biased towards dirty**: an unknown state (no baseline yet, a
    signature that cannot be built) counts as changed, because a wrong "clean"
    discards work in silence while a wrong "dirty" costs one extra click.
    """
    return bool(st.session_state.get(REMAP_DIRTY_KEY, True)) or bool(
        st.session_state.get(_BUILTIN_SETUP_DIRTY_KEY)
    )


#: A built-in or public dataset's **Recording setup** on ✏️ Edit dataset — the
#: same form an upload gets, saved as the user's own setup for that dataset
#: (`dataset_setup.save_dataset_setup_override`) rather than over the corpus' declared
#: one. ``_remap_*`` keys, so ✕ Cancel and ✅ Save changes sweep them with the
#: rest of the edit: which dataset's form is open (its widgets are forgotten
#: when a new edit opens, so a cancelled answer never comes back), what it
#: holds, what it held when it opened, a pending *Reset to the corpus's
#: setup*, and whether it differs.
_BUILTIN_SETUP_OPEN_KEY = "_remap_builtin_setup_open"
_BUILTIN_SETUP_PENDING_KEY = "_remap_builtin_setup_pending"
_BUILTIN_SETUP_BASELINE_KEY = "_remap_builtin_setup_baseline"
_BUILTIN_SETUP_RESET_KEY = "_remap_builtin_setup_reset"
_BUILTIN_SETUP_DIRTY_KEY = "_remap_builtin_setup_dirty"


def _builtin_setup_prefix(token: str) -> str:
    """The form's widget-key prefix — not ``edit_<name>``, an upload's."""
    return f"edit_src_{token}"


def _forget_builtin_setup_widgets(token: str) -> None:
    prefix = f"{_builtin_setup_prefix(token)}_setup_"
    for key in [k for k in st.session_state if str(k).startswith(prefix)]:
        st.session_state.pop(key, None)


def _reset_builtin_setup(token: str) -> None:
    """*Reset to the corpus's setup*: redraw the form at the corpus' own values.
    Nothing is dropped until ✅ Save changes (`commit_builtin_setup`)."""
    _forget_builtin_setup_widgets(token)
    st.session_state[_BUILTIN_SETUP_RESET_KEY] = token
    st.session_state.pop(_BUILTIN_SETUP_BASELINE_KEY, None)


def _setup_groups_differing(a: SetupSnapshot, b: SetupSnapshot) -> list[str]:
    """The setup groups whose values or provenance differ between two
    snapshots, by their on-screen names."""
    fields = {
        "screen": ("canvas_width", "canvas_height"),
        "geometry": ("monitor_width_mm", "viewing_distance_mm"),
        "text": ("base_font_size", "line_spacing", "scale_text_to_boxes"),
    }
    # The font and the colors have no provenance of their own.
    unmarked = {
        "Font": ("font_family",),
        "Colors": ("text_color", "background_color"),
    }
    from scanpath_studio.dataio.experimental_setup import SETUP_GROUP_LABELS

    return [
        SETUP_GROUP_LABELS[group]
        for group, names in fields.items()
        if a.provenance[group] != b.provenance[group]
        or any(getattr(a, n) != getattr(b, n) for n in names)
    ] + [
        label
        for label, names in unmarked.items()
        if any(getattr(a, n) != getattr(b, n) for n in names)
    ]


def render_builtin_setup_editor(
    token: str,
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    host: DeltaGenerator,
) -> None:
    """Recording setup for a built-in or public dataset, editable.

    The upload's form (`wizard.wizard_setup_step`), started from the setup
    this dataset has now — the user's own, if they saved one, else what the
    corpus declares. ✅ Save changes keeps a changed form as this dataset's own
    setup (`commit_builtin_setup`); ✕ Cancel discards it. The corpus' declared
    values are never rewritten, so *Reset to the corpus's setup* can always go
    back.
    """
    from scanpath_studio.ui.dataset_setup import (
        cached_canvas_size,
        dataset_setup_override,
        source_setup_snapshot,
    )
    from scanpath_studio.ui.wizard import wizard_setup_step

    if st.session_state.get(_BUILTIN_SETUP_OPEN_KEY) != token:
        # A new edit: whatever an earlier, cancelled one typed is not this one.
        _forget_builtin_setup_widgets(token)
        st.session_state.pop(_BUILTIN_SETUP_BASELINE_KEY, None)
        st.session_state.pop(_BUILTIN_SETUP_RESET_KEY, None)
        st.session_state[_BUILTIN_SETUP_OPEN_KEY] = token
    resetting = st.session_state.get(_BUILTIN_SETUP_RESET_KEY) == token
    words = words if isinstance(words, pd.DataFrame) else pd.DataFrame()
    fixations = fixations if isinstance(fixations, pd.DataFrame) else pd.DataFrame()
    source = source_setup_snapshot(token, words, fixations)
    override = None if resetting else dataset_setup_override(token)
    note, action = host.columns([0.78, 0.22], vertical_alignment="center")
    if override is not None:
        changed = _setup_groups_differing(override, source)
        note.caption(
            f"{ICONS['edit']} **Your own setup** for this dataset"
            + (f". You changed: {', '.join(changed)}" if changed else "")
            + ". The corpus's own setup is kept; reset to go back to it."
        )
        action.button(
            f"{ICONS['reset']} Reset to the corpus's setup",
            key=f"{_builtin_setup_prefix(token)}_reset",
            on_click=_reset_builtin_setup,
            args=(token,),
            width="stretch",
            help="Show the setup this corpus declares. Nothing changes until you save.",
        )
    elif resetting:
        note.caption(
            "Showing the setup this corpus declares. Click **Save changes** to "
            "drop your own."
        )
    else:
        note.caption(
            "The setup this corpus declares. Change anything to save your own "
            "for this dataset; you can reset to the corpus's setup later."
        )
    setup = wizard_setup_step(
        host,
        words,
        fixations,
        has_boxes=not words.empty,
        key_prefix=_builtin_setup_prefix(token),
        initial=override or source,
        publish=False,
        estimate=partial(cached_canvas_size, words, fixations),
    )
    payload = setup.to_dict()
    st.session_state[_BUILTIN_SETUP_PENDING_KEY] = {"token": token, "setup": payload}
    signature = _editor_signature({}, payload)
    baseline = st.session_state.get(_BUILTIN_SETUP_BASELINE_KEY)
    if baseline is None:
        st.session_state[_BUILTIN_SETUP_BASELINE_KEY] = baseline = signature
    st.session_state[_BUILTIN_SETUP_DIRTY_KEY] = resetting or signature != baseline


def commit_builtin_setup() -> None:
    """✅ Save changes' half for a built-in dataset's Recording setup.

    A form the user changed becomes the dataset's own setup; a *Reset to source
    setup* left as it was drops it; an untouched form changes nothing — saving
    the mapping must not turn the corpus' declared setup into an override.
    """
    from scanpath_studio.ui.dataset_setup import save_dataset_setup_override

    pending = st.session_state.get(_BUILTIN_SETUP_PENDING_KEY)
    if not isinstance(pending, dict) or not pending.get("token"):
        return
    token, payload = str(pending["token"]), pending.get("setup")
    changed = _editor_signature({}, payload) != st.session_state.get(
        _BUILTIN_SETUP_BASELINE_KEY
    )
    if changed and isinstance(payload, dict):
        save_dataset_setup_override(token, payload)
    elif st.session_state.get(_BUILTIN_SETUP_RESET_KEY) == token:
        save_dataset_setup_override(token, None)


#: Scaffolding *substrings* under those prefixes that are not part of the
#: mapping: the per-cell confirm state (`<field>_cell_confirm`, so this cannot be
#: a suffix test), the uploader itself, and the stashed file header.
EDITOR_KEY_NOISE = ("_cell", "_upload", "_header")


#: Each table's name in a setup-file note.
_SETUP_TABLE_NAMES = {
    "words": "Words table",
    "fixations": "Fixations table",
    "raw_gaze": "Raw gaze table",
}
_BOX_EDGE_KEYS = ALTERNATIVES[TableKind.WORDS].groups["edges"]
_BOX_ORIGIN_KEYS = ALTERNATIVES[TableKind.WORDS].groups["origin"]


def _setup_file_mapping(
    pending: dict[str, Any],
    stored: dict[str, Any],
    *,
    from_files: Collection[str] = (),
    box_formats: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """The editor's pending mapping as the add screen's ``col_map_*`` keys, in
    the **dataset's own files'** column names, plus what the file cannot carry.

    A table the editor maps over its stored frame is mapped onto canonical
    columns (``x``, ``duration_ms``); restated through its column-name map
    (`column_names.source_schema`) each becomes the file column it was read
    from — a seconds column by its own name (the add screen converts it again),
    a composite id as its parts, a box stored as x/y/width/height but read from
    edges as those edges. A column the app *made* (a text id from the trial id)
    is written unmapped, so the add screen makes it again. A field that cannot
    be traced back is left out — the add screen then detects it — and named in
    the notes. A table in ``from_files`` — being *added*, or kept as uploaded —
    is mapped over its file, so its mapping already speaks the file's names;
    the file uses the add screen's widget namespace either way.
    """
    box_formats = box_formats or {}
    names_by_table = stored.get("column_names") or {}
    derived = _derived_text_columns(pending, stored)
    specs = {table: spec for table, _label, spec, _canon in _REMAP_TABLES}
    schemas: dict[str, Any] = {}
    notes: list[str] = []
    for table, field_specs in specs.items():
        schema = pending.get(table)
        if not isinstance(schema, dict):
            continue
        label = _SETUP_TABLE_NAMES[table]
        # How the files were read, which the editor shows but does not map.
        stored_settings = _reading_settings((stored.get("schemas") or {}).get(table))
        if table in from_files:
            source: dict[str, Any] = {**stored_settings, **schema}
        else:
            source, table_notes = _restated_in_file_names(
                label, schema, names_by_table.get(table), field_specs
            )
            notes.extend(table_notes)
            source = {**source, **stored_settings}
        if (
            table == "words"
            and box_formats.get(table)
            and not any(source.get(k) for k in (*_BOX_EDGE_KEYS, *_BOX_ORIGIN_KEYS))
        ):
            source["box_format"] = box_formats[table]
        schemas[table] = source
    document = MappingDocument.from_schemas(schemas)
    for kind, fields in document.tables.items():
        label = _SETUP_TABLE_NAMES[kind]
        from_file_names = {
            col
            for value in fields.values()
            for col in (value if isinstance(value, (tuple, list)) else [value])
            if col in derived
        }
        if from_file_names:
            notes.append(
                f"{label}: {', '.join(sorted(from_file_names))} came from "
                "*Extract IDs from file names or columns*. Set it up again after restoring."
            )
    return document.keys_for_setup(), notes


def _derived_text_columns(pending: dict[str, Any], stored: dict[str, Any]) -> set[str]:
    """The columns made from the files' text: the recipe's, and for a table
    the dataset kept a copy of, any mapped column its files lack (the file
    name itself the add screen makes again)."""
    recipe = stored.get("source_recipe") or {}
    kept = kept_upload(stored)
    return {
        *map(str, recipe.get("derived") or ()),
        *(
            column
            for kind, table in (kept.tables.items() if kept else ())
            for column in schema_source_columns(pending.get(kind) or {})
            if column not in table.columns and column != SOURCE_FILE_COLUMN
        ),
    }


def _restated_in_file_names(
    label: str,
    schema: dict[str, Any],
    names_payload: object,
    specs: list[dict[str, Any]],
) -> tuple[dict[str, Any], list[str]]:
    """A canonical-column mapping restated in the files' own names, and a note
    for each field it cannot trace back (left out, for the add screen to
    detect)."""
    notes: list[str] = []
    names = ColumnNames.from_payload(names_payload)
    if not names.entries:
        notes.append(
            f"{label}: this dataset was added before the app recorded "
            "your files' column names, so the setup file uses the app's "
            "field names. Check them after restoring."
        )
    restated, unresolved = source_schema(schema, names)
    source = dict(restated or {})
    for key in unresolved:
        source.pop(key, None)
    if unresolved:
        shown = {s["key"]: s.get("label", s["key"]) for s in specs}
        one = len(unresolved) == 1
        notes.append(
            f"{label}: {', '.join(shown.get(k, k) for k in unresolved)} "
            f"could not be matched to a column in your files and "
            f"{'is' if one else 'are'} left out. Map "
            f"{'it' if one else 'them'} after restoring."
        )
    return source, notes


def _editor_setup_config(name: str) -> dict[str, Any]:
    """The open editor's mapping + recording setup, in the add screen's setup
    format (``wizard._wizard_setup_config``).

    So ⬇️ Download setup file means the same thing on both screens, and a file saved from
    either is restored by the same *Start from → A setup file* uploader — over the
    **original files**, which is why the mapping is written in their column
    names rather than the stored frame's (`_setup_file_mapping`). What a
    restore cannot reproduce is listed under ``column_mapping_notes``, and the
    footer says it beside the button.
    """
    from datetime import datetime

    from scanpath_studio import __version__
    from scanpath_studio.figures.settings_document import SETTINGS_FILE
    from scanpath_studio.shared.documents import envelope

    stored = _editor_entry(
        name, (st.session_state.get("_datasets") or {}).get(name) or {}
    )
    added = set(st.session_state.get("_remap_added_tables") or ())
    kept = kept_upload(stored)
    from_files = added | {str(kind) for kind in (kept.tables if kept else ())}
    mapping, notes = _setup_file_mapping(
        st.session_state.get("_remap_pending_schemas") or {},
        stored,
        from_files=from_files,
        box_formats={
            table: st.session_state.get(
                f"remap_{name}_{table}{'_add' if table in added else ''}_box_format"
            )
            for table in from_files
        },
    )
    setup = st.session_state.get("_remap_pending_setup")
    # The steps the dataset's files went through, so *Start from → A setup
    # file* runs them again; a Words table mapped over its file goes by the
    # editor's switch.
    steps = [
        step
        for step in (stored.get("source_recipe") or {}).get("steps") or ()
        if not ("words" in from_files and step == AGGREGATE_STEP)
    ]
    if "words" in from_files and _aggregating(name, stored):
        steps.append(AGGREGATE_STEP)
    return envelope(
        SETTINGS_FILE,
        {
            "exported_at": datetime.now().isoformat(timespec="seconds"),
            "data_source": dataset_display_name(name),
            "column_mapping": mapping,
            "column_mapping_notes": notes,
            "experimental_setup": dict(setup) if isinstance(setup, dict) else None,
            "steps": list(dict.fromkeys(steps)),
        },
        app=__version__,
    )


def render_dataset_editor_footer(host: DeltaGenerator) -> None:
    """⬇️ Download setup file · ✅ Save changes, at the foot of the ✏️ Edit dataset screen.

    The add screen's footer, for the screen that edits what it created: one
    line, matched widths, the same heavy divider above it, and the same two
    things you do with
    a finished mapping — take it away as JSON, or commit it. See
    ``wizard._wizard_footer``, whose widths this borrows so the two screens'
    last rows line up.

    ✅ Save changes is the one commit, and it is the last thing on the page,
    under everything it commits.

    It also prints what blocked the last attempt. `_apply_remap` records those
    in ``_remap_problems``, which also tint the offending selects; a mapping
    the pipeline *rejected* (rather than one with an empty required field) has
    no cell to tint, so without this line pressing Save would do nothing and
    say nothing.
    """
    import json

    from scanpath_studio.ui.wizard import FOOTER_ROW_W

    active = active_stored_dataset()
    if active is None:
        # A built-in source's editor: its own footer carries out the request.
        return
    name, _stored = active
    if st.session_state.pop(REMAP_SAVE_KEY, None) == name:
        with _copy_card(
            "remap_save",
            f"Saving {dataset_display_name(name)}",
            slot=host.empty(),
        ):
            _apply_remap()
        st.rerun()
    problems = st.session_state.get("_remap_problems") or {}
    box = host.container()
    box.divider(gap=WIZARD_FOOTER_DIVIDER_GAP)
    for table_key, messages in problems.items():
        label = TABLE_LABELS.get(table_key)
        for message in messages:
            box.error(
                f"**{label}** — {message}" if label else message, icon=ICONS["error"]
            )
    row = box.container(key="wizard_footer_row_edit")
    save_col, apply_col, _rest = row.columns(
        FOOTER_ROW_W, gap="small", vertical_alignment="center"
    )
    config = _editor_setup_config(name)
    if is_multipleye_entry(_stored):
        # A session set has no mapping of the user's files to save: whoever
        # loads it adds it again as a MultiplEYE session set.
        apply_col = save_col
    else:
        save_col.download_button(
            f"{ICONS['download']} Download setup file",
            data=json.dumps(config, indent=2),
            file_name="scanpath_studio_setup.json",
            mime="application/json",
            key=f"remap_setup_download_{name}",
            width="stretch",
            help="Save this dataset's column mapping and recording setup to "
            "reuse on similar data, or to send with the files. Whoever loads "
            "them can restore it with *Start from → A setup file* instead of "
            "mapping by hand.",
        )
    apply_col.button(
        # The add-dataset screen's ✅ Add dataset, for the screen that
        # edits one — same shape, same place, same filled blue.
        f"{ICONS['confirm']} Save changes",
        type="primary",
        key=f"remap_apply_{name}",
        on_click=request_remap_save,
        args=(name,),
        width="stretch",
        help="Save every change on this screen and reload the dataset with them.",
    )
    # What a restore over the original files will not reproduce on its own —
    # said before the file is sent, not discovered by whoever restores it.
    if config["column_mapping_notes"] and not is_multipleye_entry(_stored):
        box.caption(
            "**Some of the saved setup needs fixing after restoring.** "
            + " ".join(config["column_mapping_notes"])
        )


def _request_full_identity_scan() -> None:
    """Ask the trial-identity check for its census instead of its sample, from
    the next run.

    A callback rather than an inline handler: ``app.main`` reads the flag near
    the top of the run, well before this section renders, so setting it inline
    would leave the sampled report on screen for one more rerun.
    """
    st.session_state[TRIAL_IDENTITY_FULL_KEY] = True


def render_trial_identity_section() -> None:
    """The evidence behind "this trial id may cover several readings".

    Reads the report ``app.main`` computed on the **unfiltered** frames, so the
    verdict describes the dataset's mapping rather than whatever the current
    filters left. Renders an all-clear as well as a warning — "we checked and
    it's fine" is the more common answer and is worth stating, or the section
    reads as an error box that only appears when something is wrong.

    It is a **section** of the Data page (``app.main`` draws the heading into
    the slot below the column mapping): the verdict answers whether the Trial
    ID mapping is sufficient, and the fix it names is an edit to that mapping,
    so it sits beside the mapping rather than under the counts.
    """
    report = st.session_state.get("_trial_identity_report")
    if not report or not report.get("trials"):
        st.caption("No trials loaded, so there is nothing to check.")
        return
    sampled_from = report.get("sampled_from")
    scope = trial_identity_scope(report)
    unit = "screen" if report.get("parent_trials") is not None else "trial"
    affected = int(report.get("affected_trials") or 0)
    if not affected:
        st.success(
            f"Checked {scope}. No signs of merged readings were found.",
            icon=ICONS["success"],
        )
    elif report.get("copied_rows"):
        st.warning(trial_identity_warning(report), icon=ICONS["warning"])
    else:
        st.warning(
            f"**{affected:,} of {scope} {'looks' if affected == 1 else 'look'} like more than one reading.** "
            "When the Trial ID doesn't fully identify a reading, several readings "
            "are joined into one scanpath, which looks like an ordinary scanpath "
            "with many regressions. Add a column that tells the readings apart "
            "(a session or block id) to the Trial ID mapping on "
            f"{ICONS['edit']} Edit dataset.",
            icon=ICONS["warning"],
        )
    if sampled_from:
        st.caption(
            "Choose **Check every trial** to check the whole dataset and get "
            "a complete count."
        )
        st.button(
            f"{ICONS['search']} Check every trial",
            key="trial_identity_full_scan_btn",
            on_click=_request_full_identity_scan,
            help=f"Run the check on all {int(sampled_from):,} trials. It is "
            "slower, and the result is kept for the rest of this session.",
        )
    rows = [
        {
            "Check": "Duplicated word rows",
            "Count": int(report.get("duplicate_word_rows") or 0),
            "What it means": f"A word box appears more than once in the same {unit}. "
            f"Each word should have one row per {unit}.",
        },
        {
            "Check": f"{unit.capitalize()}s with a repeated fixation ID",
            "Count": int(report.get("repeated_fixation_id_trials") or 0),
            "What it means": f"Two fixations in one {unit} share an ID. This "
            "check needs no word boxes.",
        },
        {
            "Check": f"{unit.capitalize()}s whose clock runs backwards",
            "Count": int(report.get("backwards_clock_trials") or 0),
            "What it means": f"The timestamp jumps back within a {unit}, which usually "
            "means a second recording started.",
        },
    ]
    # The verdict above is the answer and stays open; the three signals
    # behind it are evidence, and open by default only when they are the
    # explanation for a warning the user is already reading.
    multi = report.get("multi_valued_columns") or {}
    with st.expander("What was checked", expanded=bool(affected)):
        st.dataframe(rows, hide_index=True, width="stretch")
        if multi:
            st.markdown(
                f"**Columns that should be constant within a {unit} but aren't.** "
                "Each may tell apart readings that the Trial ID merges."
            )
            st.dataframe(
                [
                    {
                        "Column": col,
                        f"{unit.capitalize()}s with more than one value": count,
                    }
                    for col, count in multi.items()
                ],
                hide_index=True,
                width="stretch",
            )
        st.caption(
            "Checked before any trial filters are applied. Trials with "
            "several screens are checked screen by screen, since word ids restart "
            "on each screen."
        )


def render_column_mapping_section(
    *,
    editor_rendered: bool = False,
    uploads_host: DeltaGenerator | None = None,
    setup_host: DeltaGenerator | None = None,
    words: pd.DataFrame | None = None,
    fixations: pd.DataFrame | None = None,
) -> None:
    """The body of the Data page's **Column mapping** section.

    One section, three modes — a *presentation* merge, not a code merge. Two
    editors side by side on one page would read as a bug, but underneath they
    genuinely are two code paths: before normalization there are no canonical
    frames to remap, and after it there is no raw table to map from.

    * ``editor_rendered`` — mode **A**: the pre-normalization
      ``mapping_ui.column_mapping_ui`` panels belong to this section, drawn into
      it by ``app.prepare_data`` (a raw source with ``allow_override``) while
      ✏️ Edit dataset is open, so all that is left to add is the
      recording-setup note.
    * A stored uploaded dataset — mode **B**: the post-normalization
      ``_render_remap_editor``, offering only the columns that survived import.
    * Anything else — mode **C**: a read-only table built from the schemas the
      loaders stash under ``st.session_state['_active_column_mapping']``.

    The heading belongs to the page, not to any one mode — ``app.main`` renders
    it into a slot reserved above all three.

    ``setup_host`` is where the **Recording setup** block draws. All
    three modes end in one — editable in mode B, a read-only provenance summary
    in A and C — and on the ✏️ Edit dataset screen that block is a numbered part
    of its own, the way it is on the add screen, rather than a ``##### `` heading
    trailing the mapping form. Passed straight through, ``None`` included: a
    callee with no host renders inline under its own heading, and
    normalizing it to ``st`` here would silently drop that heading for every
    caller.

    In mode A the Recording setup is editable too while ✏️ Edit dataset is
    open (`render_builtin_setup_editor`, which reads ``words`` / ``fixations``
    for *Estimate from my data*): the demo and the public corpora have the
    editor's ✅ Save changes, and a declared setup can still be wrong for how
    someone uses the data — an assumed physical size, most often.
    """
    if editor_rendered:
        # The editable built-in mapping uses the same compact field grid as
        # Add dataset; widen its option menus just as the wizard does.
        st.markdown(mapping_menu_css(), unsafe_allow_html=True)
        token = str(st.session_state.get("data_source_choice") or "")
        if (
            setup_host is not None
            and token
            and st.session_state.get(DATASET_EDITOR_OPEN_KEY)
        ):
            render_builtin_setup_editor(token, words, fixations, setup_host)
        else:
            _render_setup_provenance_note(host=setup_host)
        return
    active = active_stored_dataset()
    if active is not None:
        _render_remap_editor(*active, uploads_host=uploads_host, setup_host=setup_host)
        return
    mapping = st.session_state.get("_active_column_mapping") or {}
    rows = _column_mapping_rows(mapping)
    if not rows:
        st.info("No column mapping available for the current dataset.")
    else:
        _render_readonly_mapping_grid(rows)
        st.caption("Which of the dataset's columns fills each field the app reads.")
    # Not behind a `return` in that branch: the recording setup is a
    # *different* question from the mapping and a numbered part of its own —
    # leaving it undrawn would strand its headline over an empty body.
    _render_setup_provenance_note(host=setup_host)


def _render_setup_provenance_note(host: DeltaGenerator | None = None) -> None:
    """How this dataset's recording setup is known.

    Data Inspection is where someone checks what the app did with their data, so
    it is where an *assumed* monitor has to be visible rather than inferred from
    a plausible-looking number elsewhere in the UI.

    ``host`` is the ✏️ Edit dataset screen's own **Recording setup**
    part. A caller that supplies one has already titled the block, so the
    ``##### `` heading is dropped rather than repeated under the part's headline;
    without one this renders inline, heading and all.
    """
    from scanpath_studio.dataio.experimental_setup import (
        SETUP_GROUP_LABELS,
        SETUP_GROUPS,
        Provenance,
    )
    from scanpath_studio.ui.dataset_setup import active_setup_snapshot

    # No host means "render inline", which is where the heading belongs; a
    # caller that hands one over has already titled the block itself.
    box = st if host is None else host
    snapshot = active_setup_snapshot()
    if snapshot is None:
        # Nothing to say — an uploaded dataset carries the wizard's snapshot and
        # a corpus that declares a monitor reports it, so this is a source that
        # claims neither (the synthetic trial). Inline that is silence.
        # Given a host it is not: this is the body of a *numbered* part, and a
        # headline standing over nothing reads as a section that failed to
        # render — the very thing contiguous numbering exists to prevent. So say
        # which of the two it is.
        if host is not None:
            box.caption(
                "This dataset doesn't state the screen it was recorded on, "
                "so none is assumed. Set it in "
                f"**{ICONS['figure']} Figure → {ICONS['screen']} Screen & framing** on the Scanpath "
                "view, or add the dataset yourself to record it here."
            )
        return
    if host is None:
        box.markdown("##### Recording setup")
    values = {
        "screen": f"{snapshot.canvas_width} × {snapshot.canvas_height} px",
        "geometry": (
            "—"
            if snapshot.geometry_provenance is Provenance.SKIPPED
            else f"{snapshot.monitor_width_mm:.0f} mm wide"
        ),
        "text": (
            "scaled to word boxes"
            if snapshot.scale_text_to_boxes
            else f"{snapshot.base_font_size} px · {snapshot.font_family}"
        ),
    }
    if snapshot.text_color or snapshot.background_color:
        values["text"] += (
            f" · {snapshot.text_color or 'black'} on "
            f"{snapshot.background_color or 'white'}"
        )
    for cell, group in zip(box.columns(3, gap="medium"), SETUP_GROUPS):
        label = html.escape(SETUP_GROUP_LABELS[group])
        value = html.escape(values[group])
        provenance = html.escape(
            str(snapshot.provenance[group] or "not answered").capitalize()
        )
        cell.markdown(
            '<div class="sps-readonly-map-cell">'
            f'<div class="sps-readonly-map-label">{label}</div>'
            f'<div class="sps-readonly-map-value">{value}</div>'
            f'<div class="sps-readonly-map-note">{provenance}</div>'
            "</div>",
            unsafe_allow_html=True,
        )
    if snapshot.px_per_degree is not None:
        estimate = "Estimated " if snapshot.measured_px_per_degree is None else ""
        box.caption(
            f"{estimate}{snapshot.px_per_degree:.2f} px per degree using a {snapshot.monitor_width_mm:g} mm "
            f"monitor width ({snapshot.geometry_provenance}) and a {snapshot.viewing_distance_mm:g} mm "
            f"viewing distance ({snapshot.viewing_distance_provenance or 'measurement status unknown'})."
        )
    _render_arrived_provenance_note(snapshot, host=box)


def _render_arrived_provenance_note(
    snapshot: SetupSnapshot, *, host: DeltaGenerator | ModuleType | None = None
) -> None:
    """What the *sender* of a deep link said about their own setup.

    The `setup_prov` badge exists because a link carries the setup's **values**
    already: without it a recipient cannot tell a monitor the sender measured
    from one the app assumed on their behalf. That only works if it is *shown* —
    the table above is derived from the recipient's own source, so without this
    the arriving badge would be parsed, parked, and never read by anything.

    Shown only where it disagrees with what this session resolved; when the two
    agree it is noise.
    """
    from scanpath_studio.dataio.experimental_setup import (
        SETUP_GROUP_LABELS,
        SETUP_GROUPS,
    )

    arrived = st.session_state.get(SETUP_PROVENANCE_STATE_KEY)
    if not isinstance(arrived, dict) or not arrived:
        return
    differing = [
        f"{SETUP_GROUP_LABELS[group]}: **{str(arrived[group]).capitalize()}**"
        for group in SETUP_GROUPS
        if group in arrived and arrived[group] != str(snapshot.provenance[group])
    ]
    if not differing:
        return
    (st if host is None else host).caption(
        "The link you opened was shared from a setup recorded differently ("
        + " · ".join(differing)
        + "). The table above shows the setup of the dataset open here."
    )
