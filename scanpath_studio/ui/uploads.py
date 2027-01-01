"""Reading the files a person uploads, and turning a mapped pair into tables.

Each upload is read once per file and read plan (`upload_read_plan`: the
columns the mapping asked for, the delimiter, the archive member), cached by
the file's own bytes, so a rerun that changes nothing reads nothing. The
wizard reads through `read_uploaded_frame`, `uploaded_header` and
`upload_sample` here; the app's `prepare_data` hands the mapped words and
fixations to `normalize_pair`, which `convert_tables` backs.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping, Sequence
from typing import (
    TYPE_CHECKING,
    Any,
    Literal,
    NamedTuple,
    Required,
    TypedDict,
    Unpack,
    cast,
)

import pandas as pd
import streamlit as st

from scanpath_studio.dataio.column_names import ACTIVE_COLUMN_NAMES_KEY, ColumnNames
from scanpath_studio.dataio.data import (
    FIX_OPTIONAL_FIELDS,
    IDENTITY_SCHEMA_FIELDS,
    WORD_OPTIONAL_FIELDS,
    NormalizedPair,
    ReadPlan,
    TableReadError,
    adopt_source,
    check_upload_total,
    frame_cache,
    header_only_error,
    identity_text_plan,
    plan_table_read,
    pop_read_notes,
    propose_fixation_schema,
    propose_word_schema,
    read_table,
    read_table_columns,
    read_table_sample,
    read_tables,
    stamp_source,
    unpacked_bytes,
    upload_exceeds_limit,
    uploaded_files_total_bytes,
    zip_member_split,
)
from scanpath_studio.dataio.data_fields import (
    FIELD,
    TEXT_FORMAT_KEYS,
    Place,
    TableKind,
    TableName,
)
from scanpath_studio.dataio.persistence import is_loopback_url
from scanpath_studio.dataio.source_tables import (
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
from scanpath_studio.dataio.text_files import AUTOMATIC, TextFormat, text_format
from scanpath_studio.shared.constants import (
    BYTES_PER_MB,
    CITATION,
    UPLOAD_FILE_TYPES,
    upload_limit_mb,
)
from scanpath_studio.shared.icons import md_literal
from scanpath_studio.shared.keyword_check import check_keywords
from scanpath_studio.ui import loading
from scanpath_studio.ui.debug_log import timed
from scanpath_studio.ui.upload_ui import say_read_error, say_read_note
from scanpath_studio.ui.widget_model import discard_editor_value

if TYPE_CHECKING:  # pragma: no cover - typing only
    from streamlit.delta_generator import DeltaGenerator
    from streamlit.runtime.uploaded_file_manager import UploadedFile

#: How the last normalized pair's stimulus-level Words table attached to its
#: readings (a ``data.StimulusJoin``, or ``None``), written by `normalize_pair`
#: for the add-dataset wizard. Scratch state, not wire format.
STIMULUS_JOIN_KEY = "_stimulus_join"


#: The columns the last `normalize_pair` changed the values of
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


def normalize_pair(
    words_df: pd.DataFrame,
    word_schema: dict[str, Any] | None,
    fixations_df: pd.DataFrame,
    fixation_schema: dict[str, Any] | None,
    *,
    keeps: tuple[set[Any] | None, set[Any] | None] = (None, None),
) -> Converted:
    """Normalize a *validated* (words, fixations) pair to canonical columns and
    run the cross-frame fixups (``harmonize_frames``): `convert_tables` for a
    source with no raw gaze. A ``None`` schema means that table is absent
    (single-report dataset) → a canonical empty frame, with no names.
    ``keeps`` is the (words, fixations) columns to keep beyond the mapped
    ones. By default, keep all recognized optional fields."""
    keep_words, keep_fix = keeps
    return convert_tables(
        _pair_sources(
            (words_df, word_schema, keep_words),
            (fixations_df, fixation_schema, keep_fix),
        ),
        {"words": word_schema, "fixations": fixation_schema},
    )


def stash_active_mapping(
    table: str, schema: dict[str, Any] | None, names: ColumnNames | None = None
) -> None:
    """Record the schema (field → source column) actually used for ``table``, for
    the Data page's mapping grid (``dataset_editor.render_column_mapping_section``) and the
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


# File types accepted by every upload box. ``zip`` covers single-member
# archives wrapping any of the others (e.g. ``data.csv.zip``). ``txt`` is the
# tab-separated report many exporters write; a text file's delimiter
# is read off its header line, and an ``.xls`` that is really text (EyeLink
# Data Viewer's "Excel" export) is read as text.
UPLOAD_TYPES = list(UPLOAD_FILE_TYPES)


def _files(
    uploaded: UploadedFile | Sequence[UploadedFile], *, multi: bool
) -> list[UploadedFile]:
    """An upload box's files: a multi-file box's list, or its one file."""
    if multi:
        return list(cast("Sequence[UploadedFile]", uploaded))
    return [cast("UploadedFile", uploaded)]


def _uploaded_file_key(uploaded: UploadedFile) -> tuple[Any, ...]:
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
    _uploaded: UploadedFile,
    file_key: tuple[Any, ...],  # noqa: ARG001 — the cache key
    kind: TableName | None = None,
    chosen: tuple[Any, ...] = (),
    text_column: str | None = None,
    identity: tuple[Any, ...] = (),
    *,
    form: TextFormat = AUTOMATIC,
) -> pd.DataFrame:
    try:
        _uploaded.seek(0)
    except Exception:
        pass
    if kind is None:
        return stamp_source(read_table(_uploaded, text_format=form))
    if kind == "raw_gaze":
        # Every column, ``identity`` as text (`_upload_read`).
        return stamp_source(
            read_table(_uploaded, plan=ReadPlan(identity=identity), text_format=form)
        )
    # Parse only the columns the mapping, the registry and the user's
    # own picks need. `kind` and `chosen` are part of the cache key, so naming
    # a new column simply re-reads the file under the new plan. `kind` also
    # picks a mixed zip's members.
    header = read_table_columns(_uploaded, kind=kind, text_format=form)
    plan = upload_read_plan(
        header, kind, chosen=chosen, text_column=text_column, identity=identity
    )
    return stamp_source(read_table(_uploaded, plan=plan, kind=kind, text_format=form))


@st.cache_data(
    show_spinner="Reading uploaded data…", show_time=True, max_entries=_UPLOAD_READS
)
def _read_uploaded_tables_cached(
    _uploaded_list: Sequence[UploadedFile],
    file_keys: tuple[tuple[Any, ...], ...],  # noqa: ARG001 — the cache key
    kind: TableName | None = None,
    chosen: tuple[Any, ...] = (),
    text_column: str | None = None,
    identity: tuple[Any, ...] = (),
    *,
    form: TextFormat = AUTOMATIC,
) -> pd.DataFrame:
    for f in _uploaded_list:
        try:
            f.seek(0)
        except Exception:
            pass
    plan_for = None
    if kind is not None:

        def plan_for(header: Sequence[Any]) -> ReadPlan:
            return upload_read_plan(
                header, kind, chosen=chosen, text_column=text_column, identity=identity
            )

    return stamp_source(
        read_tables(
            list(_uploaded_list), plan_for=plan_for, kind=kind, text_format=form
        )
    )


#: Session keys naming a source column the user has picked: every mapping
#: dropdown (``col_map_<table>_<field>``) and the wizard's per-table
#: extra-keeps pickers (``wizard_keep_<prefix>``). A composite trial id stores
#: a *list*, so both shapes are read.
_CHOSEN_COLUMN_KEYS = ("col_map_", "wizard_keep_")


def _columns_chosen_in_state(
    state: Mapping[Any, Any], header: Iterable[Any]
) -> set[Any]:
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
    header: Iterable[Any],
    kind: TableName,
    *,
    chosen: Iterable[Any] = (),
    text_column: str | None = None,
    identity: Iterable[Any] = (),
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
    propose = propose_word_schema if kind == "words" else propose_fixation_schema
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


def upload_header(
    uploaded: UploadedFile | Sequence[UploadedFile],
    *,
    multi: bool,
    kind: TableName | None = None,
    form: TextFormat = AUTOMATIC,
) -> list[str]:
    """Every column name across an upload, in first-seen order.

    The *union*, not the first file's: one upload is commonly one file per
    participant, and an export can gain or lose a column between them
    (``read_tables``: "fields absent from a file become NaN"). Resolving the
    user's chosen columns against only the first header would silently drop a
    column that lives in a later file, and the mapping dropdowns would not
    offer it at all.
    """
    sources = _files(uploaded, multi=multi)
    header: list[str] = []
    for source in sources:
        columns = _upload_columns_cached(
            source, _uploaded_file_key(source), _cache_kind(kind), form
        )
        header.extend(c for c in columns if c not in header)
    return header


def _cache_kind(kind: TableName | None) -> TableName | None:
    """``kind`` as its plain name: Streamlit hashes a `TableKind` member and
    its name to different cache keys."""
    return None if kind is None else cast("TableName", str(kind))


@st.cache_data(show_spinner=False, max_entries=64)
def _upload_columns_cached(
    _uploaded: UploadedFile,
    file_key: tuple[Any, ...],  # noqa: ARG001 — the cache key
    kind: TableName | None = None,
    form: TextFormat = AUTOMATIC,
) -> list[str]:
    """One uploaded file's column names, read once per file (the header pass).

    Archives may need to decompress a member to inspect its schema. Keep that
    work, and the workbook header pass, off subsequent mapping reruns.
    """
    return read_table_columns(_uploaded, kind=kind, text_format=form)


@st.cache_data(show_spinner=False, max_entries=64)
def _zip_split_cached(
    _uploaded: UploadedFile,
    file_key: tuple[Any, ...],  # noqa: ARG001 — the cache key
    kind: TableName | None,
    form: TextFormat = AUTOMATIC,
) -> str:
    """The note an upload row shows when its zip mixes fixation and
    interest-area reports: which members it used, which it left out.
    Empty for anything else."""
    try:
        return zip_member_split(_uploaded, kind, text_format=form).message()
    except Exception:  # the read itself reports an unreadable archive
        return ""


@st.cache_data(show_spinner=False, max_entries=32)
def _upload_sample_cached(
    _uploaded: UploadedFile,
    file_key: tuple[Any, ...],  # noqa: ARG001 — the cache key
    kind: TableName | None,
    form: TextFormat = AUTOMATIC,
) -> pd.DataFrame:
    """The first rows of one upload, every column parsed."""
    return read_table_sample(_uploaded, kind=kind, text_format=form)


def upload_sample(state_prefix: str, kind: TableName | None) -> pd.DataFrame:
    """A sample of the first file uploaded under ``state_prefix`` — what the
    wizard judges a column the planned read left out by. Empty without one."""
    uploaded = st.session_state.get(f"{state_prefix}_upload")
    files = uploaded if isinstance(uploaded, (list, tuple)) else [uploaded]
    first = next((f for f in files if f is not None), None)
    if first is None or not hasattr(first, "read"):
        return pd.DataFrame()
    return _upload_sample_cached(
        first,
        _uploaded_file_key(first),
        _cache_kind(kind),
        upload_text_format(state_prefix),
    )


def upload_zip_notes(
    uploaded: UploadedFile | Sequence[UploadedFile] | None,
    kind: TableName | None,
    form: TextFormat = AUTOMATIC,
) -> list[str]:
    """One note per zip in an upload that left members out for ``kind``."""
    if kind is None or not uploaded:
        return []
    files = _files(uploaded, multi=isinstance(uploaded, (list, tuple)))
    notes = []
    for f in files:
        if str(getattr(f, "name", "")).lower().endswith(".zip"):
            note = _zip_split_cached(f, _uploaded_file_key(f), _cache_kind(kind), form)
            if note:
                notes.append(note)
    return notes


def upload_text_format(state_prefix: str) -> TextFormat:
    """How the text files in the upload box ``state_prefix`` are written, as
    its *File format* settings say. Raises ``ValueError`` for a setting, as a
    setup file may hold one, that names no format."""
    return text_format(
        {key: st.session_state.get(f"{state_prefix}_{key}") for key in TEXT_FORMAT_KEYS}
    )


def forget_removed_file_format(state_prefix: str, *, holds_files: bool) -> None:
    """Drop the *File format* settings of a box whose files were all removed:
    they describe those files, not the next ones. Settings a setup filled in
    before any file was added stay."""
    marker = f"_{state_prefix}_held_files"
    if holds_files:
        st.session_state[marker] = True
    elif st.session_state.pop(marker, False):
        for key in TEXT_FORMAT_KEYS:
            discard_editor_value(f"{state_prefix}_{key}")


def uploaded_header(state_prefix: str) -> list[Any]:
    """The full column list of the table uploaded under ``state_prefix``.

    The planned read narrows the columns an upload *parses*, never the column
    names offered: the mapping dropdowns and the wizard's extra-fields pickers
    still offer every column in the file, and naming one adds it to the plan.
    Empty when nothing is uploaded, or on a path that reads the table whole.
    """
    return list(st.session_state.get(f"{state_prefix}_header") or [])


class UploadBox(TypedDict, total=False):
    """`read_uploaded_frame`'s keywords."""

    #: The box's label, which is also its accessible name.
    uploader_label: Required[str]
    #: The box's help text.
    upload_help: Required[str]
    #: The box's session keys' prefix (``<prefix>_upload``, ``<prefix>_header``).
    state_prefix: Required[str]
    #: Does the box take several files, read as one table?
    multi: Required[bool]
    #: Where the box is drawn; a new container when left out.
    container: DeltaGenerator | None
    #: The table the box reads, which plans its read.
    kind: TableName | None
    #: Read a Raw gaze table: every column, its identity columns as text.
    raw_gaze: bool
    #: ``"collapsed"`` lets a caller draw its own title above the box.
    label_visibility: Literal["visible", "hidden", "collapsed"]
    #: Where a refused file or a large-upload warning is said.
    messages: DeltaGenerator | None


#: The keywords every upload box names.
_UPLOAD_BOX_REQUIRED = ("uploader_label", "upload_help", "state_prefix", "multi")


def read_uploaded_frame(**box: Unpack[UploadBox]) -> pd.DataFrame:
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
    check_keywords(box, UploadBox, _UPLOAD_BOX_REQUIRED, "read_uploaded_frame")
    state_prefix, multi = box["state_prefix"], box["multi"]
    kind = box.get("kind")
    container = box.get("container")
    host = container if container is not None else st.container()
    messages = box.get("messages")
    messages = messages if messages is not None else host
    uploaded = host.file_uploader(
        box["uploader_label"],
        type=UPLOAD_TYPES,
        accept_multiple_files=multi,
        key=f"{state_prefix}_upload",
        help=box["upload_help"],
        label_visibility=box.get("label_visibility", "visible"),
        max_upload_size=upload_limit_mb(),
    )
    forget_removed_file_format(state_prefix, holds_files=bool(uploaded))
    if not uploaded:
        return pd.DataFrame()
    files = _files(uploaded, multi=multi)
    try:
        admit_upload(f"{state_prefix}_upload", files)
    except TableReadError as exc:
        # Before the size warning: ticking *Load it anyway* can't help here.
        st.session_state.pop(f"{state_prefix}_header", None)
        say_read_error(messages, exc.name, exc)
        return pd.DataFrame()
    if _large_upload_declined(uploaded, messages, state_prefix):
        return pd.DataFrame()
    # A file the readers refuse — an empty file, a corrupt archive or
    # workbook — is the user's to fix, so it is said in the box
    # that took it, the way the metadata uploaders do, instead of a
    # traceback over the whole page.
    try:
        _warn_of_mapping_drift(files, state_prefix, kind, messages)
        # The header pass is cheap and its answer is what both the plan and
        # the wizard's column pickers are built from, so it happens first and
        # is stashed for `uploaded_header`.
        frame = _read_upload(
            uploaded,
            state_prefix,
            multi=multi,
            kind=kind,
            raw_gaze=box.get("raw_gaze", False),
        )
    except Exception as exc:  # unreadable file — say so, keep the page
        logging.getLogger(__name__).warning(
            "Could not read upload %s", state_prefix, exc_info=True
        )
        st.session_state.pop(f"{state_prefix}_header", None)
        names = ", ".join(str(getattr(f, "name", "the file")) for f in files)
        say_read_error(messages, names, exc)
        return pd.DataFrame()
    # This upload's own fingerprint ID, before the wizard derives anything from it.
    adopt_source(frame)
    _say_read_notes(frame, files, messages)
    return frame


class _Admitted(NamedTuple):
    """A file let in under the server's upload limit (`admit_upload`)."""

    #: What it counts as. A zip of several reports goes into the box of each
    #: table it holds, which reads its own part, so the same zip counts once.
    counts_as: object
    #: Its unzipped size.
    size: int


#: The files let in, by upload box and then by file. Scratch state.
_ADMITTED_KEY = "_admitted_uploads"


def _file_identity(upload: object) -> object:
    """Which upload this is, by Streamlit's id for it."""
    return getattr(upload, "file_id", None) or (
        getattr(upload, "name", None),
        getattr(upload, "size", None),
    )


def _box_files(box_key: str) -> list[object]:
    held = st.session_state.get(box_key)
    return list(held) if isinstance(held, (list, tuple)) else [held]


def _admission(upload: object) -> _Admitted:
    name = str(getattr(upload, "name", ""))
    zipped = name.lower().endswith(".zip")
    return _Admitted(
        (name, getattr(upload, "size", None)) if zipped else _file_identity(upload),
        unpacked_bytes(upload),
    )


def admit_upload(box_key: str, files: Sequence[object]) -> None:
    """Let ``files`` in under the server's upload limit, which every box on the
    screen shares, or raise the ``TableReadError`` that says they don't fit.

    First come, first served: a file once let in keeps its room for as long as
    its box holds it, whatever is added or removed beside it, and files that
    were refused take none. Nothing happens on a server with no limit of its
    own."""
    if upload_limit_mb() is None:
        return
    admitted: dict[str, dict[object, _Admitted]] = {}
    for key, entries in st.session_state.get(_ADMITTED_KEY, {}).items():
        held = set(map(_file_identity, _box_files(key)))
        admitted[key] = {file: e for file, e in entries.items() if file in held}
    st.session_state[_ADMITTED_KEY] = admitted
    mine = admitted.setdefault(box_key, {})
    if all(_file_identity(f) in mine for f in files):
        return
    entries = {_file_identity(f): _admission(f) for f in files}
    others = {
        entry.counts_as: entry.size
        for key, box in admitted.items()
        if key != box_key
        for entry in box.values()
    }
    for entry in entries.values():
        others.pop(entry.counts_as, None)
    check_upload_total(files, held=sum(others.values()))
    admitted[box_key] = entries


def upload_refused(box_key: str) -> bool:
    """Whether `admit_upload` turned away any of the files in ``box_key``, and
    so the box."""
    if upload_limit_mb() is None:
        return False
    admitted = st.session_state.get(_ADMITTED_KEY, {}).get(box_key, {})
    return any(_file_identity(f) not in admitted for f in _box_files(box_key))


def _large_for_host(uploaded: UploadedFile | Sequence[UploadedFile]) -> bool:
    """Whether an upload is read only once the user opts in to it."""
    # The address first: on a local run no zip is opened for its size.
    return not is_loopback_url(str(st.context.url or "")) and upload_exceeds_limit(
        uploaded
    )


def large_upload_waits(files: Sequence[UploadedFile], state_prefix: str) -> bool:
    """Whether a table's files are unread for their size: over the server's
    limit once unzipped, or large with *Load it anyway* not ticked."""
    if upload_refused(f"{state_prefix}_upload"):
        return True
    ticked = st.session_state.get(f"{state_prefix}_load_large") is True
    return not ticked and _large_for_host(files)


def _large_upload_declined(
    uploaded: UploadedFile | Sequence[UploadedFile],
    messages: DeltaGenerator,
    state_prefix: str,
) -> bool:
    """Has the user not (yet) opted in to reading a large upload?

    A large upload parses/normalizes into several in-memory copies that can
    OOM-kill the hosted demo (no traceback). Warn and require an
    explicit opt-in before parsing — but only on the *hosted* demo. Running
    locally there is no such ceiling, and the "Load it anyway" tick would be
    a step between the user and their own data on their own machine. Same
    loopback test the wizard's "run locally" tip uses."""
    if not _large_for_host(uploaded):
        return False
    total = uploaded_files_total_bytes(uploaded)
    sent = sum(
        f.size for f in _files(uploaded, multi=isinstance(uploaded, (list, tuple)))
    )
    unzipped = " unzipped" if total > sent else ""
    messages.warning(
        f"This upload is **{total / BYTES_PER_MB:.0f} MB**{unzipped}. The online demo may run out "
        "of memory while loading a file this large. "
        f"For large corpora, use the [desktop app]({CITATION['desktop_url']}) "
        "or `pip install scanpath-studio`, or upload a subset, such as a few "
        "participants."
    )
    return not messages.checkbox(
        "Load it anyway",
        key=f"{state_prefix}_load_large",
        help=(
            "Try loading this file. Large uploads may exceed the online demo's "
            "available memory."
        ),
    )


#: Every field a person can map, excluding the setup file's widget bookkeeping.
_DRIFT_FIELDS = frozenset(
    field.key
    for field in FIELD.values()
    if field.place not in (Place.RESOLVED, Place.OFF)
)


def _warn_of_mapping_drift(
    files: Sequence[UploadedFile],
    state_prefix: str,
    kind: TableName | None,
    messages: DeltaGenerator,
) -> None:
    """In a wizard restored from a saved column mapping, say which files'
    columns differ from it before their readings are combined."""
    pilot = (st.session_state.get("_wizard_restored_meta") or {}).get(
        "column_mapping", {}
    )
    if not pilot or not st.session_state.get("_show_upload_wizard"):
        return
    from ..dataio.study_checks import compare_file_mapping

    prefix = state_prefix + "_"
    mapping = {
        k.removeprefix(prefix): v
        for k, v in pilot.items()
        if k.startswith(prefix) and k.removeprefix(prefix) in _DRIFT_FIELDS
    }
    differences = []
    for source in files:
        header = _upload_columns_cached(
            source,
            _uploaded_file_key(source),
            _cache_kind(kind),
            upload_text_format(state_prefix),
        )
        differences.extend(compare_file_mapping(source.name, header, mapping))
    if differences:
        messages.warning(
            "These files differ from the saved column mapping. Check the affected fields before combining readings."
        )
        messages.dataframe(
            pd.DataFrame(differences),
            hide_index=True,
            alt="Mapped columns missing from each uploaded file and possible replacements.",
        )


def _say_read_notes(
    frame: pd.DataFrame, files: Sequence[UploadedFile], messages: DeltaGenerator
) -> None:
    """What the read noticed: the worksheet it took, its own notes, and a
    table with a header and no rows."""
    named = str(getattr(files[0], "name", "the file")) if len(files) == 1 else ""
    if sheet := frame.attrs.get("source_worksheet"):
        messages.caption(f"Read worksheet {md_literal(str(sheet))}.")
    for note in pop_read_notes(frame):
        say_read_note(messages, note, named)
    if frame.empty and len(frame.columns):
        # Readable, so no error; but with no rows the table counts as not
        # uploaded, and the footer's reason for a disabled ✅ Add dataset
        # points back here.
        names = ", ".join(str(getattr(f, "name", "the file")) for f in files)
        messages.warning(
            header_only_error(names).sentence(f"**{names}**")
            + " To remove the file, click the ✕ next to its name."
        )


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
    uploaded: UploadedFile | Sequence[UploadedFile],
    state_prefix: str,
    *,
    multi: bool,
    kind: TableName | None,
    raw_gaze: bool = False,
) -> _UploadRead:
    """What the upload box ``state_prefix`` reads its files for now."""
    form = upload_text_format(state_prefix)
    if raw_gaze:
        # The ids picked and those auto-detection proposes, resolved here, so
        # fields that come to hold the proposals read nothing again.
        header = upload_header(uploaded, multi=False, kind=kind, form=form)
        proposed = identity_text_plan(header, kind="raw_gaze").identity
        picked = _picked_columns(state_prefix, IDENTITY_SCHEMA_FIELDS, header)
        return _UploadRead([], (), None, tuple(sorted({*proposed, *picked})))
    if kind is None:
        return _UploadRead([], (), None, ())
    header = upload_header(uploaded, multi=multi, kind=kind, form=form)
    # The word-text column the user mapped by hand (the mapping widget's own
    # key) is the one to read verbatim, not the proposed one.
    picked = st.session_state.get(f"{state_prefix}_text")
    fields = IDENTITY_SCHEMA_FIELDS
    if st.session_state.get("col_map_words_word_order"):
        fields = (*fields, "word_id")
    return _UploadRead(
        header,
        tuple(sorted(_columns_chosen_in_state(st.session_state, header))),
        picked
        if kind == "words" and isinstance(picked, str) and picked in header
        else None,
        # Likewise the id columns picked by hand, read as text so a
        # zero-padded id keeps its zeros.
        _picked_columns(state_prefix, fields, header),
    )


def upload_text_columns(
    uploaded: UploadedFile | Sequence[UploadedFile],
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
    files = _files(uploaded, multi=multi)
    form = upload_text_format(state_prefix)
    return read_as_text(
        upload_read_plan(
            _upload_columns_cached(f, _uploaded_file_key(f), _cache_kind(kind), form),
            kind,
            chosen=read.chosen,
            text_column=read.text_column,
            identity=read.identity,
        )
        for f in files
    )


def _read_upload(
    uploaded: UploadedFile | Sequence[UploadedFile],
    state_prefix: str,
    *,
    multi: bool,
    kind: TableName | None,
    raw_gaze: bool = False,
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
    files = _files(uploaded, multi=multi)
    form = upload_text_format(state_prefix)
    if raw_gaze:
        return _read_uploaded_table_cached(
            files[0],
            _uploaded_file_key(files[0]),
            kind="raw_gaze",
            identity=identity,
            form=form,
        )
    if multi:
        return _read_uploaded_tables_cached(
            files,
            tuple(_uploaded_file_key(f) for f in files),
            kind=kind,
            chosen=chosen,
            text_column=text_column,
            identity=identity,
            form=form,
        )
    return _read_uploaded_table_cached(
        files[0],
        _uploaded_file_key(files[0]),
        kind=kind,
        chosen=chosen,
        text_column=text_column,
        identity=identity,
        form=form,
    )


def _picked_columns(
    state_prefix: str, fields: Iterable[str], header: Iterable[Any]
) -> tuple[Any, ...]:
    """The header columns the mapping widgets for ``fields`` currently name."""
    columns = set(header)
    picked: list[Any] = []
    for name in fields:
        value = st.session_state.get(f"{state_prefix}_{name}")
        values = value if isinstance(value, (list, tuple)) else [value]
        picked += [v for v in values if isinstance(v, str) and v in columns]
    return tuple(sorted(set(picked)))
