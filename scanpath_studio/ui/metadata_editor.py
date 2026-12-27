"""Participant, trial and text metadata controls for Data Management and the import wizard."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextlib import nullcontext
from typing import TYPE_CHECKING

import pandas as pd
import streamlit as st

from ..dataio import metadata as md
from ..dataio.data import (
    TableReadError,
    explain_read_error,
    header_only_error,
    pop_read_notes,
    read_table,
    read_table_columns,
    trial_id_series,
    trial_mapping_columns,
)
from ..shared.constants import UPLOAD_FILE_TYPES, plural, upload_limit_mb
from ..shared.icons import ICONS, md_literal
from .fields import row_label
from .upload_ui import say_read_error, say_read_note
from .uploads import admit_upload, upload_refused
from .widget_model import ModelMenu, commit_pending_choice

if TYPE_CHECKING:
    from streamlit.delta_generator import DeltaGenerator
    from streamlit.runtime.uploaded_file_manager import UploadedFile


def _clear_metadata(grain: md.Grain) -> None:
    """Forget the previous upload and the field choices made for its columns."""
    md.forget_grain(st.session_state, md.Grain(grain))


def _on_metadata_file_change(grain: md.Grain, widget: str) -> None:
    """Detach only when the user removes the last file from the uploader."""
    if not st.session_state.get(widget):
        _clear_metadata(grain)


def _attached_metadata_note(
    host: DeltaGenerator, attached: md.MetadataTable, *, grain: md.Grain
) -> None:
    """Offer a detach action when the table outlives the file picker."""
    scope = ""
    if grain is md.Grain.TRIAL:
        scope = (
            "Matched by participant and trial ID. "
            if attached.keyed_by_participant
            else "Matched by trial ID for all participants. "
        )
    host.caption(
        f"**{md_literal(attached.source_name)}** · {plural(len(attached.fields), 'field')}. "
        f"{scope}Upload the file again to change its ID column or fields."
    )
    host.button(
        "✕ Detach",
        key=f"{grain}_metadata_detach_restored",
        on_click=_clear_metadata,
        args=(grain,),
        help="Remove this table. Its fields leave the filters, the trial summary "
        "and trial sorting.",
    )


class _MetadataReadError(Exception):
    """One of a metadata table's files could not be read; names which, in the
    words every upload box uses (`say_read_error`)."""

    def __init__(self, name: str, cause: Exception) -> None:
        self.name = name
        self.cause = cause
        super().__init__(explain_read_error(name, cause).sentence())

    def say(self) -> None:
        """The message, where the metadata table's uploader is."""
        say_read_error(st, self.name, self.cause)


def _metadata_upload_signature(uploads: Sequence[UploadedFile]) -> tuple[object, ...]:
    """What a metadata uploader holds, by each file's `file_id` — not its name
    and size: a corrected file of the same name and length must be read again
    (as in `controls._uploaded_image_data_uri`)."""
    return tuple(
        getattr(upload, "file_id", None) or (upload.name, getattr(upload, "size", None))
        for upload in uploads
    )


def _metadata_upload_name(uploads: Sequence[UploadedFile]) -> str:
    """The files a metadata table was read from, for its "from **X**" captions."""
    first = str(uploads[0].name)
    if len(uploads) == 1:
        return first
    return f"{first} + {plural(len(uploads) - 1, 'more file')}"


def _read_metadata_uploads(
    uploads: list[UploadedFile],
    grain: md.Grain | str = md.Grain.PARTICIPANT,
    mapping: Sequence[str] = (),
) -> pd.DataFrame:
    """Every file uploaded for one metadata table, stacked into one table.

    A table split across files (one per session, one per lab) reads as one:
    columns line up by name, and a column a file lacks is empty for its rows.
    The same reader turning up in two files is what the builders already
    handle — combined when the rows agree, dropped and reported when not.
    """
    grain = md.Grain(grain)
    try:
        admit_upload(md.upload_key(grain), uploads)
    except TableReadError as exc:
        raise _MetadataReadError(exc.name, exc) from exc
    headers = []
    for upload in uploads:
        try:
            headers.append(read_table_columns(upload))
        except Exception as exc:
            raise _MetadataReadError(upload.name, exc) from exc
    # The picker sees the stacked table: protect its chosen ID in every file,
    # even when the files put their columns in a different order.
    columns = list(dict.fromkeys(column for header in headers for column in header))
    identity = grain.read_plan(mapping)(columns).identity
    if grain is md.Grain.PARTICIPANT and not identity:
        identity = tuple(columns[:1])
    plan_for = grain.read_plan(identity)
    frames = []
    notes: list[str] = []
    for upload, header in zip(uploads, headers, strict=True):
        try:
            frame = read_table(upload, plan=plan_for(header))
        except Exception as exc:  # unreadable file — the caller names it
            raise _MetadataReadError(upload.name, exc) from exc
        if frame.empty and len(frame.columns):
            # Attached, it would join nothing and say nothing.
            error = header_only_error(upload.name)
            raise _MetadataReadError(upload.name, error) from error
        frames.append(frame)
        notes += pop_read_notes(frame)
    raw = (
        frames[0]
        if len(frames) == 1
        else pd.concat(frames, ignore_index=True, sort=False)
    )
    raw.attrs["metadata_id_mapping"] = identity
    raw.attrs["metadata_read_notes"] = notes
    return raw


def _uploaded_metadata_frame(
    grain: md.Grain, uploads: list[UploadedFile]
) -> pd.DataFrame | None:
    """Read the submitted files with the current ID mapping before a preview or Save."""
    signature = _metadata_upload_signature(uploads)
    previous = st.session_state.get(grain.file_key)
    new_files = previous != signature
    mapping = (
        tuple(trial_mapping_columns(st.session_state.get(grain.id_column_key) or ()))
        if not new_files
        else ()
    )
    # Re-read a selected reader ID as text so e.g. 01 and 1 stay distinct.
    if grain is md.Grain.TRIAL and not new_files:
        participant = st.session_state.get(md.TRIAL_PARTICIPANT_KEY)
        if participant and participant not in mapping:
            mapping = (*mapping, participant)
    raw = st.session_state.get(grain.raw_key)
    if (
        new_files
        or not isinstance(raw, pd.DataFrame)
        or raw.attrs.get("metadata_id_mapping") != mapping
    ):
        try:
            raw = _read_metadata_uploads(uploads, grain, mapping)
        except _MetadataReadError as exc:
            # A file with no room left leaves the attached table as it was.
            if not upload_refused(md.upload_key(grain)):
                _clear_metadata(grain)
            exc.say()
            return None
        st.session_state[grain.raw_key] = raw
    if new_files:
        # Mapping can stop until the user picks an ID in the new table.
        # No field from the preceding attachment should remain active then.
        st.session_state.pop(grain.session_key, None)
        if not isinstance(previous, tuple) or not set(previous).intersection(signature):
            st.session_state.pop(grain.keep_fields_key, None)
        st.session_state[grain.file_key] = signature
        st.session_state[grain.name_key] = _metadata_upload_name(uploads)
        st.session_state.pop(grain.id_column_key, None)
        if grain is md.Grain.TRIAL:
            st.session_state.pop(md.TRIAL_PARTICIPANT_KEY, None)

    return raw


def _metadata_upload(
    grain: md.Grain, help_text: str, upload_host: DeltaGenerator | None
) -> pd.DataFrame | None:
    """Read a metadata upload once and show its preview beside the mapping controls."""
    host = st.container() if upload_host is None else upload_host
    title = f"{grain.capitalize()} metadata table (optional)"
    row_label(
        host,
        title if upload_host is None else f"{grain.capitalize()}s",
        help_text,
        emphasis=True,
    )
    widget = md.upload_key(grain)
    uploads = host.file_uploader(
        title,
        type=list(UPLOAD_FILE_TYPES),
        key=widget,
        on_change=_on_metadata_file_change,
        args=(grain, widget),
        accept_multiple_files=True,
        help=help_text,
        label_visibility="collapsed",
        max_upload_size=upload_limit_mb(),
    )
    if not uploads:
        attached = st.session_state.get(grain.session_key)
        if attached is not None:
            _attached_metadata_note(host, attached, grain=grain)
        return None

    raw = _uploaded_metadata_frame(grain, uploads)
    if raw is None or raw.empty:
        return None
    stats = host.container(key=f"wiz_upload_stats_{grain}_metadata")
    preview = stats.popover(
        "Preview the first rows",
        icon=ICONS["preview"],
        width="content",
        wrap=True,
        help="Preview — first rows",
        key=f"iconpop_preview_{grain}_metadata",
    )
    preview.caption("First rows:")
    preview.dataframe(raw.head(), width="stretch", hide_index=True)
    counts = stats.container(key=f"wiz_upload_counts_{grain}_metadata")
    counts.caption(plural(len(raw), "row"))
    counts.caption(plural(len(raw.columns), "column"))
    for note in raw.attrs.get("metadata_read_notes", ()):
        say_read_note(host, note)
    return raw


def render_metadata_section(
    grain: md.Grain,
    readings: pd.DataFrame | None,
    *,
    host: DeltaGenerator | None = None,
    live_join: bool = True,
    upload_host: DeltaGenerator | None = None,
) -> None:
    """Attach one grain's metadata table and report the join.

    Nothing is guessed: the key column is offered pre-filled but overridable,
    and the join result is reported before the fields go anywhere. ``readings``
    are the loaded records the join is measured against
    (:meth:`metadata.Grain.loaded_keys`).

    The participant table is keyed by one column. The trial and text tables'
    id pickers are multiselects, exactly like the uploaded data's own Trial ID
    mapping: pick one column, or several to build a unique id on the fly
    (joined with "_" via :func:`data.trial_id_series`).

    A trial table describes all readings of a trial ID unless the user
    supplies a participant column as well. In that case the two IDs
    together identify a reading.

    ``live_join=False`` is the wizard's: it defers matching until the dataset
    is saved (:func:`commit_deferred_metadata`). When supplied,
    ``upload_host`` holds the file picker and preview beside the mappings.
    """
    with host if host is not None else nullcontext():
        _metadata_body(
            md.Grain(grain), readings, upload_host=upload_host, live_join=live_join
        )


def _metadata_body(
    grain: md.Grain,
    readings: pd.DataFrame | None,
    *,
    upload_host: DeltaGenerator | None,
    live_join: bool,
) -> None:
    # The description rides the uploader's own title as a tooltip —
    # descriptive prose on this page is hover-only — in the same
    # dotted-underline format the mapping fields use (`row_label`),
    # rather than Streamlit's own label + native (~1s) help tooltip.
    help_text = (
        f"One row per {grain}, with a {grain}-id column. Its columns work like "
        "fields in the data, in filters, the trial summary, trial sorting, "
        "inspection and export. CSV, TSV, Parquet, Excel or R data; several files are "
        "stacked into one table."
    )
    raw = _metadata_upload(grain, help_text, upload_host)
    if raw is None:
        return
    # Two slots, filled below, so the section reads as **one line** once the
    # table is in: the key pickers, then the verdict. Reserved in this order
    # because Streamlit's creation order is screen order and the pickers have
    # to run before the join they decide.
    key_host = st.container()
    status_host = st.container()
    id_columns = _id_column_picker(key_host, raw, grain)
    if not id_columns:
        status_host.warning(
            f"Pick a {grain.capitalize()} ID column above. It is required to join "
            "this table to the data.",
            icon=ICONS["warning"],
        )
        return
    # Which non-id columns actually become fields — right under the id
    # picker. How many are selected is in that picker's own label (see
    # `_metadata_keep_picker`).
    participant = (
        _trial_participant_picker(key_host, raw) if grain is md.Grain.TRIAL else None
    )
    identity = _identity_columns(id_columns, participant)
    kept = _metadata_keep_picker(key_host, raw, identity, grain=grain)
    if not live_join:
        # The wizard doesn't have a finished dataset to join against yet,
        # and a join report against a *provisional* reader pool (still
        # changing as identity mapping is worked out) would read as noise, or
        # worse — a wrong verdict. Nothing is matched or attached here;
        # `commit_deferred_metadata` does that once "✅ Add dataset" is clicked.
        return
    attached = grain.build(
        raw[[*identity, *kept]],
        id_columns,
        participant_column=participant,
        source_name=str(st.session_state.get(grain.name_key) or f"{grain} table"),
        keys=grain.loaded_keys(readings),
    )
    st.session_state[grain.session_key] = attached

    report = attached.report
    if not attached.fields:
        status_host.warning(
            "No fields kept. Pick at least one field above, or remove the "
            "uploaded file to detach this table.",
            icon=ICONS["warning"],
        )
        return
    if report.is_clean or report.matched:
        # One small combined line — the distinct-id count (independent of
        # the join) and the join result together.
        parts = _join_status_parts(
            _metadata_id_count(raw, id_columns, participant), report
        )
        parts.append(_combined_rows_note(report))
        status_host.caption(" · ".join(p for p in parts if p))
    else:
        # Zero matches is a silent trap (see `_render_key_mismatch`): the
        # fields attach, appear everywhere, and read as missing everywhere.
        # Loud on purpose — unlike the line above, this stays a real alert.
        with status_host:
            _render_key_mismatch(attached, report, grain)


def _metadata_editor(grain: md.Grain) -> ModelMenu:
    return ModelMenu(
        owner=lambda: (
            _metadata_upload_signature(
                st.session_state.get(md.upload_key(grain)) or ()
            ),
            st.session_state.get("data_source_choice"),
        )
    )


def _selected_id_columns(
    grain: md.Grain, raw: pd.DataFrame, columns: list[str]
) -> str | list[str]:
    """Keep valid choices, or use the same ID defaults when a new file arrives with Save."""
    selected = st.session_state.get(grain.id_column_key)
    inferred = grain.infer_id_column(raw)
    if grain is md.Grain.PARTICIPANT:
        return (
            selected
            if isinstance(selected, str) and selected in columns
            else inferred or columns[0]
        )
    valid: list[str] = (
        [c for c in selected if isinstance(c, str) and c in columns]
        if isinstance(selected, list)
        else []
    )
    return valid or ([inferred] if inferred in columns else [])


def _id_column_picker(
    host: DeltaGenerator, raw: pd.DataFrame, grain: md.Grain
) -> str | list[str] | None:
    """The metadata table's id column(s), pre-filled from its header.

    One column for a participant table; one or several, combined like the
    data's own Trial ID mapping, for a trial or text table.
    """
    columns = [str(column) for column in raw.columns]
    key = grain.id_column_key
    st.session_state[key] = _selected_id_columns(grain, raw, columns)
    editor = _metadata_editor(grain)
    if grain is md.Grain.PARTICIPANT:
        return editor.draw(
            host.selectbox,
            "Participant ID column *",
            options=columns,
            vocabulary=tuple(columns),
            key=key,
            help="The column holding the participant id, used to join this table "
            "to your data. Required.",
        )
    label = f"{grain.capitalize()} ID column *"
    row_label(
        host,
        label,
        f"The column holding this table's {grain} id, or several columns "
        f"combined as in the data's {grain.capitalize()} ID mapping. "
        "Required to join the table to the data.",
    )
    return editor.draw(
        host.multiselect,
        label,
        options=columns,
        vocabulary=tuple(columns),
        key=key,
        select_all=False,  # an id is a few columns, never all
        label_visibility="collapsed",
    )


def _trial_participant_picker(host: DeltaGenerator, raw: pd.DataFrame) -> str | None:
    """Let a row apply to one participant's trial or to everyone with that trial ID."""
    label = "Participant ID for this trial (optional)"
    row_label(
        host,
        label,
        "Choose a column if each row describes one participant's trial. "
        "Leave blank to apply each row to everyone with that trial ID.",
    )
    columns = list(raw.columns)
    return _metadata_editor(md.Grain.TRIAL).draw(
        host.selectbox,
        label,
        options=columns,
        index=None,
        placeholder="All participants with this trial ID",
        vocabulary=tuple(columns),
        key=md.TRIAL_PARTICIPANT_KEY,
        label_visibility="collapsed",
    )


def _identity_columns(
    id_columns: str | Sequence[str], participant: str | None
) -> list[str]:
    """All mapped key columns, including a trial's optional participant."""
    columns = list(map(str, trial_mapping_columns(id_columns)))
    if participant and participant not in columns:
        return [*columns, participant]
    return columns


def _join_status_parts(id_count: int | None, report: md.JoinReport) -> list[str | None]:
    """A metadata table's join line: what is in it, what matched, and
    what did not — data rows without a table row, ids dropped as conflicting."""
    unmatched = len(report.only_in_data)
    conflicting = len(report.conflicting)
    return [
        f"{id_count:,} in the table" if id_count is not None else None,
        f"{len(report.matched):,} matched",
        f"{unmatched:,} in the data have no row" if unmatched else None,
        f"{conflicting:,} dropped (rows disagree)" if conflicting else None,
    ]


def _combined_rows_note(report: md.JoinReport) -> str | None:
    """``combined 2 compatible duplicate rows`` — or ``None`` when none were.

    Rows that repeat a key without disagreeing are folded into one, each field
    taking the one value they hold (`metadata._merge_duplicates`); the status
    line says so, so a table shorter than its file is not a surprise.
    """
    combined = int(getattr(report, "combined_rows", 0) or 0)
    if not combined:
        return None
    return (
        f"combined {combined:,} compatible duplicate row{'s' if combined != 1 else ''}"
    )


def _render_key_mismatch(
    attached: md.MetadataTable, report: md.JoinReport, grain: md.Grain
) -> None:
    """Nothing joined — say so, and show the two sides' ids.

    Shared by every grain's section: zero matches is the one outcome that
    looks like success everywhere else in the app (the table attaches, its
    fields fill every picker) and is a total failure wherever a value is
    actually read. It names the columns the key was built from, because that is
    what the fix is.

    Quiet when the dataset has contributed **no** keys to match against. In the
    add-dataset wizard the table can be attached before the id column it joins
    on is mapped, and there is nothing wrong with that — shouting "nothing
    matched" at a user on their way to mapping it would be an error message for
    a step they have not reached.
    """
    if not report.only_in_data:
        st.caption(
            "Nothing to join to yet. Map this dataset's id column to see the "
            "report here."
        )
        return
    noun = "reader" if grain is md.Grain.PARTICIPANT else str(grain)
    st.error(
        f"**No {noun} in this dataset matched a row in that table**, keyed by "
        f"{attached.keyed_by}. "
        "Its fields will read as missing until the ids match. Check the column "
        "picked above, or remove the uploaded file to detach the table.\n\n"
        f"In the table: {_id_list(list(report.only_in_table), limit=4)}  \n"
        f"In this dataset: {_id_list(list(report.only_in_data), limit=4)}\n\n"
        "A common cause is a trailing `.0` on one side. The id column was read "
        "as decimals in one file (one blank cell is enough) and as whole "
        "numbers in the other.",
        icon=ICONS["error"],
    )


def _id_list(ids: Sequence[object], limit: int = 6) -> str:
    """``p1, p2, p3 …`` — enough to act on without flooding the page."""
    shown = ", ".join(f"`{value}`" for value in list(ids)[:limit])
    extra = len(ids) - limit
    return f"{shown} +{extra} more" if extra > 0 else shown


def _metadata_id_count(
    raw: pd.DataFrame | None,
    mapping: str | Sequence[str] | None,
    participant: str | None = None,
) -> int | None:
    """Distinct values of a metadata table's own id-column mapping.

    The same immediate "✓ N" feedback the wizard's own Trial ID field gives
    (`wizard._distinct_id_count`) — a sanity check on what the picked column(s)
    actually contain, independent of whether they go on to join anything.
    Reimplemented locally rather than imported: `wizard.py` imports from this
    module, so the reverse import would be a cycle."""
    if raw is None or getattr(raw, "empty", True) or not mapping:
        return None
    cols = trial_mapping_columns(mapping)
    if not cols or not all(c in raw.columns for c in cols):
        return None
    ids = trial_id_series(raw, mapping)
    if participant:
        return len(
            pd.DataFrame({"trial": ids, "reader": raw[participant]})
            .dropna()
            .drop_duplicates()
        )
    return int(ids.nunique())


def _extra_fields(
    grain: md.Grain, raw: pd.DataFrame, id_columns: str | Sequence[str]
) -> tuple[list[str], list[str]]:
    ids = set(trial_mapping_columns(id_columns))
    options = [str(column) for column in raw if str(column) not in ids]
    selected = st.session_state.get(grain.keep_fields_key)
    if not isinstance(selected, list):
        return options, list(options)
    available = set(options)
    return options, [column for column in selected if column in available]


def _metadata_keep_picker(
    host: DeltaGenerator,
    raw: pd.DataFrame,
    id_columns: str | Sequence[str],
    *,
    grain: md.Grain,
) -> list[str]:
    """Which of a metadata table's non-id columns to register as fields —
    the metadata-table sibling of the wizard's own per-table "Extra fields to
    keep" picker. Everything not kept here never becomes a field: not
    filterable, not sortable, not a color-by option, not an info chip.
    Defaults to every non-id column, so ignoring this control keeps them all.
    """
    options, kept = _extra_fields(grain, raw, id_columns)
    if not options:
        return []
    key = grain.keep_fields_key
    st.session_state[key] = kept
    n_selected = len(kept)
    row_label(
        host,
        f"Extra fields to keep — {grain} · {n_selected} selected",
        "Columns besides the id. Keep the ones you want to filter, sort or "
        "color trials by, or show in the trial summary. Columns left out are not "
        "added.",
    )
    # No bulk-select buttons, as on the wizard's twin of this row: the
    # multiselect's select-all lives in its dropdown and its ✕ clears, so a
    # pair of buttons would only copy the widget's own controls.
    # `wrap=True`, as on the wizard's pickers — in a column the chips
    # otherwise stay on one row that scrolls sideways.
    return _metadata_editor(grain).draw(
        host.multiselect,
        f"Extra fields to keep — {grain}",
        vocabulary=tuple(options),
        options=options,
        key=key,
        label_visibility="collapsed",
        wrap=True,
    )


def commit_deferred_metadata(payload: Mapping[str, object]) -> None:
    """Attach the wizard's pending uploads to the finalized dataset before its first run."""
    state = st.session_state
    pending = {}
    for grain in md.Grain:
        uploads = state.get(md.upload_key(grain))
        if uploads == [] and grain.file_key in state:
            _clear_metadata(grain)
            continue
        commit_pending_choice(grain.id_column_key)
        if grain is md.Grain.TRIAL:
            commit_pending_choice(md.TRIAL_PARTICIPANT_KEY)
        commit_pending_choice(grain.keep_fields_key)
        raw = (
            _uploaded_metadata_frame(grain, uploads)
            if uploads
            else state.get(grain.raw_key)
        )
        if raw is not None and not raw.empty:
            pending[grain] = raw
    if not pending:
        return
    frames = (payload.get(name) for name in ("fixations", "words", "raw_gaze"))
    readings = md.recording_keys(
        *(frame if isinstance(frame, pd.DataFrame) else None for frame in frames)
    )
    for grain, raw in pending.items():
        id_columns = _selected_id_columns(grain, raw, list(raw.columns))
        participant = (
            state.get(md.TRIAL_PARTICIPANT_KEY) if grain is md.Grain.TRIAL else None
        )
        identity = _identity_columns(id_columns, participant)
        _, kept = _extra_fields(grain, raw, identity)
        if not id_columns or not kept:
            state.pop(grain.session_key, None)
            continue
        state[grain.session_key] = grain.build(
            raw[[*identity, *kept]],
            id_columns,
            participant_column=participant,
            source_name=str(state.get(grain.name_key) or f"{grain} table"),
            keys=grain.loaded_keys(readings),
        )
