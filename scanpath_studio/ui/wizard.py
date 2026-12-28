"""The Upload / Add-dataset wizard (the main-area guided data-setup flow).

Everything from the upload-table reading UI through the wizard's parts (name →
upload and map each table → recording setup → stimulus images → add) and the
MultiplEYE format, which reads a session set from a folder or from uploaded
files. The app opens the wizard from Data Management.

Reading the uploads and normalizing the mapped pair live in `uploads`, reached
as ``uploads.<name>`` at call time so tests can patch the upload seam
(``uploads.read_uploaded_frame``). The app's own steps (``_render_unmapped_view``,
the dataset lifecycle) are reached as ``app.<name>`` at call time, which avoids
an app⇄wizard import cycle.
"""

from __future__ import annotations

import json
import math
import os
import re
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, NamedTuple, TypeVar, assert_never, cast

import pandas as pd
import streamlit as st

from ..dataio import dataset_credit
from ..dataio.column_names import (
    ColumnNames,
    stored_source_recipe,
)
from ..dataio.data import (
    BLINK_COLUMNS,
    FIX_OPTIONAL_FIELDS,
    READING_MEASURE_KEYS,
    SOURCE_FILE_COLUMN,
    WORD_OPTIONAL_FIELDS,
    FrameKey,
    adopt_source,
    aggregate_char_boxes,
    assign_derived,
    assign_new,
    canvas_geometry_frames,
    categorize_columns,
    compute_canvas_size,
    compute_keep_columns,
    dropped_columns,
    empty_fixations_frame,
    empty_words_frame,
    fixation_word_mapping,
    forget_frame_cache,
    frame_cache,
    frame_fingerprint,
    looks_like_condition,
    mapping_blockers,
    normalization_issues,
    pick_column,
    position_summary,
    propose_fixation_schema,
    propose_raw_gaze_schema,
    propose_word_schema,
    screen_fraction_issues,
    screen_fractions,
    source_file_regex_collisions,
    stamp_source,
    text_word_id_issues,
    trial_id_series,
    trial_keys,
    trial_mapping_columns,
    unnamed_participant_issues,
    word_ids_set_aside,
    words_with_several_boxes,
)
from ..dataio.data_fields import (
    ALTERNATIVES,
    MISSING_CODES_KEY,
    PARTICIPANT_CANDIDATES,
    SCREEN_SIZE_KEY,
    UNIT_KEYS,
    TableKind,
    TableName,
    unit_key,
)
from ..dataio.dataset_identity import (
    dataset_share_id,
    forget_dataset_identity,
    unique_name,
)
from ..dataio.derive_rules import DERIVED_ID_FIELDS, derived_id_fields
from ..dataio.experimental_setup import (
    FONT_CHOICES,
    FONT_PT_RANGE,
    FONT_PX_RANGE,
    FONT_UNITS,
    GENERIC_FONT,
    OTHER_FONT,
    SETUP_GROUP_LABELS,
    SETUP_GROUPS,
    Provenance,
    SetupSnapshot,
    dpi_from_width,
    font_choice,
    font_choice_css,
    font_other_text,
    font_size_px,
)
from ..dataio.mapping_document import MappingDocument
from ..dataio.multipart import (
    screen_gap_warnings,
)
from ..dataio.persistence import is_loopback_url, persistence_enabled
from ..dataio.source_tables import (
    KEPT_UPLOAD_KEY,
    SPLIT_MODE,
    Converted,
    DeriveLine,
    KeptFile,
    KeptTable,
    KeptUpload,
    PackedFile,
    Schemas,
    SourceTable,
    SourceTables,
    derive_line,
    kept_upload,
    new_token,
    pack_files,
    stored_entry,
)
from ..dataio.text_files import format_settings
from ..figures.figure_style import (
    DEFAULT_BACKGROUND_COLOR,
    DEFAULT_FIGURE_SIZE,
    DEFAULT_LINE_SPACING,
    FONT_FAMILY,
    WORD_LABEL_COLOR,
)
from ..figures.settings_document import SETTINGS_FILE
from ..shared import progress
from ..shared.build_info import build_info
from ..shared.constants import (
    CITATION,
    DATA_RUN_SHEETS_KEY,
    DATASET_DESCRIPTIONS_KEY,
    DATASET_NAME_MAX_CHARS,
    DATASET_STIMULUS_IMAGES_KEY,
    VIEW_DATA,
    WIZARD_FOOTER_DIVIDER_GAP,
    WORD_KEY,
    multipleye_format_enabled,
    plural,
    upload_identity,
    upload_limit_label,
    upload_limit_mb,
)
from ..shared.documents import envelope
from ..shared.icons import ICONS, md_literal, spoken
from . import (
    app,
    dataset_registry,
    dataset_setup,
    dialogs,
    loading,
    table_options_ui,
    uploads,
    wizard_shell,
)
from .crash_report import guarded
from .fields import row_label, switch, title_parts, tooltip
from .html_embed import embed_html_iframe
from .mapping_ui import (
    ADD_ATTEMPTED_KEY,
    FIX_FIELD_SPECS,
    NONE_OPTION,
    RAW_GAZE_FIELD_SPECS,
    TOUCHED_FIELDS_KEY,
    UNMAPPED_PLACEHOLDER,
    WORD_FIELD_SPECS,
    claim_mapping,
    column_mapping_ui,
    field_head,
    forget_mapping_for_other_table,
    mapping_choices,
    mapping_editor,
    mapping_sources,
    mark_cells,
    mark_field_touched,
    more_fields_title,
    multi_field_flag,
    render_mapping_copy,
    time_unit_picker,
    upload_file_ids,
    value_preview_tip,
)
from .menu import view_label
from .metadata_editor import commit_deferred_metadata, render_metadata_section
from .styles import mapping_menu_css
from .tour import (
    WIZARD_HELP_KEY,
    render_spotlight_wizard_guide,
    render_wizard_guide_button,
)
from .url_state import seed_column_mapping
from .widget_model import (
    ModelMenu,
    dataset_owner,
    discard_editor_value,
    edit_model,
    submitted_choice,
)

if TYPE_CHECKING:
    from types import ModuleType

    from streamlit.delta_generator import DeltaGenerator
    from streamlit.runtime.uploaded_file_manager import UploadedFile

    from ..dataio.datasets import MultiplEYEScreen

_T = TypeVar("_T")


class UploadResult(NamedTuple):
    """Result of the grouped-upload flow.

    ``words``/``fixations``/``raw_gaze`` are normalized (empty when absent or, for
    words/fixations, when the mapping is incomplete). ``raw_words``/``raw_fixations``
    are the pre-normalization frames shown by ``app._render_unmapped_view`` when
    ``problems`` is non-empty."""

    words: pd.DataFrame
    fixations: pd.DataFrame
    raw_gaze: pd.DataFrame
    raw_words: pd.DataFrame
    raw_fixations: pd.DataFrame
    problems: list[Any]


#: The word table's one name on the add and edit screens; every label and
#: message reads it from here.
WORDS_TABLE_LABEL = "Words (interest areas)"

#: The columns detection proposes for a table's fields, ``None`` for none.
_Proposal = dict[str, str | None]
#: A table's mapping: each field's column, several for a composite ID, or
#: ``None`` when unmapped.
_Schema = dict[str, str | list[str] | None]


@dataclass(frozen=True)
class _TableSpec:
    """What the add screen says and reads for one kind of table."""

    #: ``col_map_<slug>`` names the table's widgets; `MAP_LINES` its lines.
    slug: str
    #: Its name in *Extract IDs* (saved setups name a line's
    #: table by it) and in the messages above ✅ Add dataset.
    title: str
    #: The row's own name, beside its uploader.
    label: str
    upload_label: str
    #: What the row takes, before the formats note.
    upload_help: str
    noun: str
    multi: bool
    #: The report a zip's members are read for (`uploads.upload_zip_notes`).
    read_kind: TableName | None
    #: The line above the row, and what it must map until a file is in.
    caption: str
    needs: str
    #: Its mapping form's rows, as `mapping_ui.column_mapping_ui` reads them.
    field_specs: list[dict[str, str | bool]]
    #: The extra columns it recognizes: ``(source, dest, kind, category)``.
    optional_fields: list[tuple[str, str, str, str]]
    propose: Callable[[pd.DataFrame], _Proposal]

    @property
    def prefix(self) -> str:
        return f"col_map_{self.slug}"

    @property
    def kind(self) -> TableKind:
        return next(kind for kind, spec in _TABLES.items() if spec is self)


#: The three tables, in the store's order (words, fixations, raw gaze).
_TABLES = {
    TableKind.WORDS: _TableSpec(
        slug="words",
        title="Words table",
        label=WORDS_TABLE_LABEL,
        upload_label=f"{WORDS_TABLE_LABEL} table(s)",
        upload_help="One row per word box (an interest-area report). You can "
        "upload several files.",
        noun="word",
        multi=True,
        read_kind="words",
        caption="One row per word with its box, e.g. a tracker's interest-area report.",
        needs="Needs a Trial ID, a Word ID and each word's box.",
        field_specs=WORD_FIELD_SPECS,
        optional_fields=WORD_OPTIONAL_FIELDS,
        propose=propose_word_schema,
    ),
    TableKind.FIXATIONS: _TableSpec(
        slug="fix",
        title="Fixations",
        label="Fixations",
        upload_label="Fixations table(s)",
        upload_help="One row per fixation (a fixation report). You can "
        "upload several files.",
        noun="fixation",
        multi=True,
        read_kind="fixations",
        caption="One row per fixation, e.g. a tracker's fixation report.",
        needs="Needs a Trial ID, a Duration, and X and Y or a Word ID.",
        field_specs=FIX_FIELD_SPECS,
        optional_fields=FIX_OPTIONAL_FIELDS,
        propose=propose_fixation_schema,
    ),
    TableKind.RAW_GAZE: _TableSpec(
        slug="raw_gaze",
        title="Raw gaze",
        label="Raw gaze",
        upload_label="Raw gaze table (optional)",
        # Raw gaze can be the dataset's only table, not just an overlay — and
        # nothing is derived from it, which is worth saying before someone
        # uploads samples expecting fixations back.
        upload_help="Gaze samples (one file), drawn under the fixations or as the "
        "dataset's only table. The app does not detect fixations from it.",
        noun="gaze point",
        multi=False,
        read_kind=None,
        caption="One row per gaze sample, e.g. a tracker's sample report.",
        needs="Needs a Trial ID, X and Y.",
        field_specs=RAW_GAZE_FIELD_SPECS,
        optional_fields=[],
        propose=propose_raw_gaze_schema,
    ),
}
#: The order the add screen draws them in, and *Extract IDs*
#: offers them in.
_SCREEN_ORDER = (TableKind.FIXATIONS, TableKind.WORDS, TableKind.RAW_GAZE)
_KIND_BY_TITLE = {_TABLES[kind].title: kind for kind in _SCREEN_ORDER}
_WIZARD_MAPPING_PREFIXES = tuple(spec.prefix for spec in _TABLES.values())


@dataclass(frozen=True, eq=False)
class TableDraft:
    """One table on the add screen: the frame its upload gave, the mapping
    detection proposes for it, and the mapping drawn for it.

    ``schema`` fills in field by field as the screen draws the table's
    pickers, in the order the stored mapping keeps; a table with no upload
    keeps it empty."""

    kind: TableKind
    raw: pd.DataFrame
    #: Whether the upload gave any rows. Read from the upload and kept when
    #: ``raw`` is replaced: merging character boxes can leave no row, and the
    #: table is still the one uploaded and mapped.
    present: bool
    proposal: _Proposal
    schema: _Schema
    #: The *Extract IDs* lines that made columns of ``raw``.
    derive: tuple[DeriveLine, ...] = ()

    @property
    def spec(self) -> _TableSpec:
        return _TABLES[self.kind]

    def mapping(self) -> _Schema | None:
        """The table's mapping, or ``None`` when it has no upload."""
        return self.schema if self.present else None

    def map_fields(self, host: DeltaGenerator, keys: list[str]) -> None:
        """Draw the pickers for ``keys`` into ``host`` and record their picks."""
        self.schema.update(
            _map_section(
                self.raw,
                self.spec.field_specs,
                self.proposal,
                self.spec.prefix,
                host,
                keys=keys,
            )
        )


@dataclass(frozen=True, eq=False)
class WizardDraft:
    """The add screen's three tables."""

    words: TableDraft
    fixations: TableDraft
    raw_gaze: TableDraft

    def __getitem__(self, kind: TableKind) -> TableDraft:
        match kind:
            case TableKind.WORDS:
                return self.words
            case TableKind.FIXATIONS:
                return self.fixations
            case TableKind.RAW_GAZE:
                return self.raw_gaze
            case _:
                assert_never(kind)

    def __iter__(self) -> Iterator[TableDraft]:
        """The tables in the store's order."""
        return iter((self.words, self.fixations, self.raw_gaze))

    @property
    def core(self) -> list[TableDraft]:
        """Fixations and Words, those with an upload, in screen order: the two
        tables whose identity fields share rows."""
        return [d for d in (self.fixations, self.words) if d.present]

    @property
    def nothing_uploaded(self) -> bool:
        return not any(d.present for d in self)

    def with_table(self, draft: TableDraft) -> WizardDraft:
        match draft.kind:
            case TableKind.WORDS:
                return replace(self, words=draft)
            case TableKind.FIXATIONS:
                return replace(self, fixations=draft)
            case TableKind.RAW_GAZE:
                return replace(self, raw_gaze=draft)
            case _:
                assert_never(draft.kind)

    def with_frames(self, frames: dict[TableKind, pd.DataFrame]) -> WizardDraft:
        """The tables with these frames in place of the ones they hold."""
        draft = self
        for kind, raw in frames.items():
            draft = draft.with_table(replace(draft[kind], raw=raw))
        return draft


@dataclass(frozen=True)
class _TableRows:
    """Where an uploaded table's pickers go, reserved under its upload."""

    block: DeltaGenerator
    #: ``{field: cell}`` over the table's mapping lines (`MAP_LINES`).
    cells: dict[str, DeltaGenerator]
    #: Its *More fields* fold: `MORE_FIELD_LINES`, time units, missing-value
    #: codes.
    more: DeltaGenerator
    #: Its "Extra fields to keep" picker.
    keep: DeltaGenerator
    #: What its rows hold that needs cleaning (`table_options_ui.check_rows`).
    checks: DeltaGenerator
    #: The Words table's two reading-measure lines, and its character-box line.
    measures: tuple[list[DeltaGenerator], ...] = ()
    extra: DeltaGenerator | None = None
    #: The fields of `MORE_FIELD_LINES` drawn on its lines, not in ``more``.
    shown: frozenset[str] = frozenset()


#: The dataset the wizard's `col_map_*` mapping describes. The 🗂️ Data
#: page maps a built-in source under the same keys, keyed by its source, so
#: this identity is what tells the two apart when the headers match: a pick
#: made here never carries back into the demo or a public corpus, and theirs
#: never into a new upload. One constant serves every add-dataset session,
#: because entering the wizard resets its mapping anyway.
WIZARD_MAPPING_DATASET = "add-dataset wizard"
#: The add screen's *Stimulus images* fields (part 4, local installs).
WIZARD_IMAGES_FOLDER_KEY = "wizard_stimulus_folder"
WIZARD_IMAGES_PATTERN_KEY = "wizard_stimulus_pattern"


def upload_types_note() -> str:
    """The formats a table upload takes and the upload limit, as one sentence."""
    # A server that sets its own limit holds a dataset's files to it together.
    scope = "per file" if upload_limit_mb() is None else "per dataset, unzipped"
    return (
        ", ".join(t.upper() for t in uploads.UPLOAD_TYPES)
        + f". Up to {upload_limit_label()} {scope}."
    )


def _reset_wizard_widgets() -> None:
    """Clear the wizard's per-table mapping + keep-field widgets so 'Add data'
    starts a fresh dataset."""
    # From here these keys describe the dataset being added. Its first
    # upload keeps a setup restored before it; ✕ Cancel leaves nothing the demo
    # would adopt as its own.
    for prefix in _WIZARD_MAPPING_PREFIXES:
        claim_mapping(prefix, WIZARD_MAPPING_DATASET)
    for key in [
        k
        for k in list(st.session_state.keys())
        # The per-table keep pickers (`wizard_keep_col_map_words` etc.,
        # plus their Select-all/None button keys) share the "col_map_" table
        # names as a *suffix*, not a prefix — sweep "wizard_keep_" too, or a
        # new dataset would inherit the previous one's keep choices.
        if isinstance(k, str)
        and k.startswith(
            ("col_map_", "wizard_keep_", "wizard_credit_", "wizard_filename_")
        )
    ]:
        discard_editor_value(key)
    for key in (
        "wizard_dataset_name",
        "wizard_dataset_description",
        WIZARD_IMAGES_FOLDER_KEY,
        WIZARD_IMAGES_PATTERN_KEY,
        "wizard_dataset_format",
        "wizard_config_restore",
        _WIZARD_ADD_KEY,
        "_wizard_config_last",
        "_wizard_restored_meta",
        _RESTORE_UNDO_KEY,
        _START_FROM_KEY,
        _COPY_FROM_KEY,
        "_composite_trial_columns",
        "wizard_filter_fields",
        # The MultiplEYE format's own fields, then generic filename-derivation /
        # aggregation.
        "mpe_fix_upload",
        "mpe_aoi_upload",
        "mpe_questions_upload",
        "mpe_participant_upload",
        "mpe_config_upload",
        "wizard_multipleye_from",
        "wizard_multipleye_dir",
        "_wizard_multipleye_setup_applied",
        _FILENAME_DERIVE_MEMO_KEY,
        "_wizard_filename_sources",
        _DERIVED_ID_PROPOSALS_KEY,
        _DERIVED_IDS_FILLED_KEY,
        "wizard_aggregate_char_boxes",
        # A new dataset starts unattempted, so its required fields are
        # blank rather than red until this one is asked to be added — and
        # unconfirmed, so nothing is green until somebody picks it here.
        ADD_ATTEMPTED_KEY,
        TOUCHED_FIELDS_KEY,
        # Recording-setup part. The *mode* radios always reset: a second dataset
        # from the same lab keeps the pre-filled values (`_wizard_setup_recall`,
        # deliberately NOT cleared here) but the user still has to assert that
        # the setup applies to this dataset too.
        *_SETUP_RESTORE_WRITES,
        "_wizard_restored_setup",
        "_wizard_setup_restored_applied",
        "_wizard_problems_last",
    ):
        st.session_state.pop(key, None)


def default_dataset_name() -> str:
    """A unique 'Dataset N' name not already taken by a stored dataset."""
    existing = st.session_state.get("_datasets", {})
    n = len(existing) + 1
    while f"Dataset {n}" in existing:
        n += 1
    return f"Dataset {n}"


def _occupied_dataset_tokens() -> set[str]:
    """Include held-back cache entries and owners of detached annotations or metadata."""
    import scanpath_studio.dataio.annotations as annotations_mod

    from ..dataio import metadata
    from ..dataio.dataset_identity import DATASET_IDS_KEY
    from ..dataio.persistence import failed_datasets

    session = st.session_state
    tokens = set(cast("dict[str, object]", session.get("_datasets") or {})) | set(
        failed_datasets(session)
    )
    tokens.update(session.get(app.DATASET_ALIASES_KEY) or {})
    tokens.update(session.get(DATASET_IDS_KEY) or {})
    tokens.update(annotations_mod.dataset_names(session))
    tokens.update(session.get(metadata.DATASET_STORE_KEY) or {})
    if owner := session.get(metadata.OWNER_KEY):
        tokens.add(owner)
    return tokens


def safe_dataset_name(name: str | None, *, exclude: str | None = None) -> str:
    """Choose a unique display name, including labels held by unavailable datasets."""
    # The fields stop typing at the limit; a name from a setup file is cut to it.
    name = (name or "").strip()[:DATASET_NAME_MAX_CHARS].rstrip()
    name = name or default_dataset_name()
    # Ignoring case, as `persistence.store_dataset` refuses one: a name read
    # back from a file matches a built-in source's in any case.
    if name.casefold() in {n.casefold() for n in app.reserved_source_names()}:
        name = f"{name} (uploaded)"
    aliases = st.session_state.get(app.DATASET_ALIASES_KEY) or {}
    return unique_name(
        name,
        (
            str(aliases.get(key) or key)
            for key in _occupied_dataset_tokens()
            if key != exclude and key is not None
        ),
        max_chars=DATASET_NAME_MAX_CHARS,
    )


def new_dataset_token(label: str) -> str:
    """Allocate an immutable store key, including when a rename freed this label."""
    from uuid import uuid4

    used = _occupied_dataset_tokens()
    if label not in used:
        return label
    token = f"upload-{uuid4().hex}"
    st.session_state[app.DATASET_ALIASES_KEY] = {
        **(st.session_state.get(app.DATASET_ALIASES_KEY) or {}),
        token: label,
    }
    return token


def text_setup_values(snapshot: SetupSnapshot) -> dict[str, Any]:
    """The figure's text-sizing keys a dataset's setup writes.

    The size is the setup's in px, so the figure's own point size is switched
    off with it: left on, `seed_canvas_state` recomputes the size from the
    figure's last point size and the dataset's size never shows."""
    return {
        "global_base_font_size": int(snapshot.base_font_size),
        "global_use_stimulus_font_pt": False,
        "global_line_spacing": float(snapshot.line_spacing),
        "global_scale_text_to_boxes": bool(snapshot.scale_text_to_boxes),
    }


def _finalize_wizard_dataset() -> None:
    """Store the wizard's normalized frames as a named dataset and switch to it.

    Runs from `_wizard_footer` on the run after ✅ Add dataset's click. The
    click is recorded by a callback (`_request_wizard_add`), not read from an
    inline ``if button:``: a real ``st.file_uploader`` in the wizard can
    swallow an inline button click (the click triggers a rerun in which the
    uploader re-renders and the handler is never reached). The frames were
    stashed in ``_wizard_finalize_payload`` earlier in this run, from every
    field on the page.

    **Do not carry this rule into an ``st.dialog`` body — it inverts there.**
    A dialog body is a fragment, so an ``on_click`` inside one reruns the modal
    alone and leaves the page under it untouched; those buttons take their
    *return value* plus an explicit ``st.rerun(scope="app")`` instead. See
    ``app._delete_confirmation_dialog``. The two
    prescriptions are opposite and both correct; what decides is only whether
    the button sits in a dialog/fragment or on an ordinary page beside an
    uploader."""
    app.commit_stimulus_path(WIZARD_IMAGES_FOLDER_KEY, WIZARD_IMAGES_PATTERN_KEY)
    payload = st.session_state.pop("_wizard_finalize_payload", None)
    if payload is None:
        return
    payload = _with_copied_files(payload)
    # The metadata tables' own join is deferred (`live_join=False`) while
    # this dataset is being assembled — do it now, against the
    # pools this dataset actually ends up with. No UI here: a rerun follows
    # at once, and the next run draws the dataset.
    commit_deferred_metadata(payload)
    ds_name = new_dataset_token(
        safe_dataset_name(st.session_state.get("wizard_dataset_name"))
    )
    # The sentence the 🗂️ Data page shows under its name. Kept
    # beside the store, not in its entry (see `DATASET_DESCRIPTIONS_KEY`).
    if description := str(
        st.session_state.get("wizard_dataset_description") or ""
    ).strip():
        descriptions = dict(st.session_state.get(DATASET_DESCRIPTIONS_KEY) or {})
        descriptions[ds_name] = description
        st.session_state[DATASET_DESCRIPTIONS_KEY] = descriptions
    # And the folder of stimulus images part 4 pointed it at, kept the same
    # way and for the same reason.
    if dataset_registry.local_filesystem_enabled():
        app.set_dataset_stimulus_images(
            ds_name,
            str(st.session_state.get(WIZARD_IMAGES_FOLDER_KEY) or ""),
            str(st.session_state.get(WIZARD_IMAGES_PATTERN_KEY) or ""),
        )
    store = st.session_state.setdefault("_datasets", {})
    dataset_credit.save_credit(
        st.session_state,
        ds_name,
        dataset_credit.form_credit(st.session_state, "wizard_credit"),
    )
    # The conversion's cache slot names these tables; one whose build was
    # superseded before it published gets a name of its own.
    assign_new(
        tuple(payload.get(k) for k in ("words", "fixations", "raw_gaze")), "added"
    )
    store[ds_name] = payload
    # The dataset holds its raw gaze now; kept in the wizard's slot too, it
    # would outlive a later edit or removal of the dataset.
    forget_frame_cache(uploads.RAW_GAZE_SLOT)
    dataset_share_id(st.session_state, ds_name)
    # Its recording setup is applied when it opens, on the next run, as every
    # added dataset's is (`app.seed_canvas_state`), and leaving it puts back
    # what the figure held before. What that is excludes the answers this
    # screen published while it was open: those are this dataset's.
    dataset_setup.restore_setup_before_wizard()
    # The tables just attached are this dataset's, not a session-wide slot —
    # hand them over before the switch, so the next run has nothing to swap
    # (and so the dataset this wizard was opened over keeps its own).
    # Likewise its annotations (none yet: nothing is annotated in the wizard,
    # but the store it opened on belongs to another dataset).
    import scanpath_studio.dataio.annotations as _annotations
    from scanpath_studio.dataio import metadata as _metadata

    _metadata.adopt_pending_dataset(st.session_state, ds_name)
    _annotations.adopt_pending_dataset(st.session_state, ds_name)
    # Apply the source switch through the plain pending key that
    # resolve_data_source consumes before the radio instantiates, and
    # leave the wizard.
    st.session_state["_pending_source_choice"] = ds_name
    st.session_state["_show_upload_wizard"] = False
    st.session_state["setup_complete"] = True
    # Flag the transition so main() shows the dataset card at once
    # rather than after its usual delay — otherwise the closed wizard is all the
    # user sees (stale DOM) for the seconds the heavy first render takes.
    st.session_state["_wizard_finalizing"] = True
    # …and ask for the Trial ID verdict on the dataset this just created.
    # It runs as part of the load that is about to happen (`main` already
    # computes the report for the open dataset), so pressing ✅ Add dataset pays
    # for one sampled scan and hears about a Trial ID that under-specifies while
    # the mapping that produced it is still fresh — instead of a page-wide
    # banner it will learn to ignore — and confirm it, with its counts. See
    # `app._show_loaded_dialog`.
    dialogs.arm(dialogs.DatasetAdded(ds_name))
    # On a deployment that saves nothing, the first upload says so.
    app.arm_backup_reminder()


def upload_annotations(name: str) -> list[dict[str, Any]]:
    """The annotations removing upload ``name`` takes with it.

    All of its own: each dataset holds its annotations, so none
    is shared with another dataset that happens to reuse its trial ids — which
    is why the removal confirmation can say how many will go.
    """
    import scanpath_studio.dataio.annotations as annotations_mod

    return annotations_mod.store_to_records(
        annotations_mod.store_for(st.session_state, name)
    )


def remove_session_dataset(name: str) -> None:
    """Remove a previously added dataset (the ✕ button's ``on_click`` callback).

    Pops it from the ``_datasets`` store — with its description, its metadata
    tables and its annotations (`upload_annotations`) — and, if
    it was the selected source,
    switches back to the bundled demo via ``_pending_source_choice`` (applied
    before the radio re-instantiates, like the wizard finalize/cancel switch).

    **Everything the session keeps for it goes too**, through each owning
    module's ``forget_*``: the next upload can take the same token ("Dataset
    1"), and anything left behind would open it filtered, on another
    dataset's reading, or marked Loaded. `tests/test_dataset_lifecycle.py`
    opens, filters, compares and edits a dataset, removes it through the real
    confirmation, and fails on any key that still names it — so a per-dataset
    key those steps create is caught there when it is added.

    **Deleting a dataset drops the computations derived from it.** Every
    figure, table and normalization the app cached for this dataset is dead the
    moment its frames leave the session — keeping them only holds memory and
    leaves stale results one undo-less click away from being attributed to
    whatever takes the name next. ``@st.cache_data`` has no per-key eviction, so
    this is ``app.clear_computation_cache``'s blunt instrument: the survivors are
    recomputed on the next rerun from frames that are still loaded, so nothing
    is lost.
    """
    # Its annotations go with it, as the confirmation says (the dataset's own
    # store, filed under its name).
    import scanpath_studio.dataio.annotations as annotations_mod

    annotations_mod.forget_dataset(st.session_state, name)
    st.session_state.get(DATA_RUN_SHEETS_KEY, {}).pop(name, None)
    store = st.session_state.get("_datasets", {})
    store.pop(name, None)
    forget_dataset_identity(st.session_state, name)
    dataset_credit.save_credit(st.session_state, name, {})
    # And its description, so a new dataset of that name starts without one.
    descriptions = dict(st.session_state.get(DATASET_DESCRIPTIONS_KEY) or {})
    if descriptions.pop(name, None) is not None:
        st.session_state[DATASET_DESCRIPTIONS_KEY] = descriptions
    # And its stimulus-image folder.
    images = dict(st.session_state.get(DATASET_STIMULUS_IMAGES_KEY) or {})
    if images.pop(name, None) is not None:
        st.session_state[DATASET_STIMULUS_IMAGES_KEY] = images
    # Its metadata tables go with it.
    from scanpath_studio.dataio import metadata as _metadata

    _metadata.forget_dataset(st.session_state, name)
    # Its filters, Loaded status, remembered readings, design baseline, data
    # panel selection and place as scanpath B.
    from scanpath_studio.ui import controls, data_panel, data_source, trial_picker

    app.forget_source_state(st.session_state, name)
    data_panel.forget_dataset(st.session_state, name)
    trial_picker.forget_trial_memory(st.session_state, name)
    controls.forget_quick_view_dataset(st.session_state, name)
    data_source.forget_compare_dataset(st.session_state, name)
    if st.session_state.get("data_source_choice") == name:
        # ✏️ Edit dataset, open on it, closes with it, drafts unsaved: left
        # open it would sit on the next dataset holding this one's name and
        # mapping, and ✅ Save changes would apply them there. Nothing of the
        # removed dataset is restored on the way out.
        st.session_state.pop(app.EDITOR_SNAPSHOT_KEY, None)
        app.close_dataset_editor()
        st.session_state["_pending_source_choice"] = app.fallback_source()
    app.clear_computation_cache()


def rename_dataset(token: str, requested: str) -> str | None:
    """Change an upload's display name. Its store key stays valid across restarts.

    The name the dataset already has is kept as it is, even one a built-in
    reserves: ✅ Save changes passes the **Name** field, which starts at that
    name, and a dataset saved as "Sample data" keeps it through an edit."""
    if token not in (st.session_state.get("_datasets") or {}):
        return None
    current = dataset_registry.dataset_display_name(token)
    if requested.strip() == current:
        return None
    label = safe_dataset_name(requested, exclude=token)
    if label == current:
        return None
    st.session_state[app.DATASET_ALIASES_KEY] = {
        **(st.session_state.get(app.DATASET_ALIASES_KEY) or {}),
        token: label,
    }
    return label


@st.dialog("Leave setup?")
@guarded()
def _leave_prompt_dialog(destination: str) -> None:
    """Ask before abandoning a half-built dataset.

    Armed (`dialogs.LeaveSetup`) by ``app.main`` when the user navigates away
    while the wizard is open, and by the wizard's ✕ Cancel: rather than
    switching the app onto the unfinished upload — which would report *"this
    dataset isn't set up yet"* over a session full of finished datasets — the
    view is held here and the question is asked. Either answer closes it
    (`app.stay_in_wizard` / `app.discard_and_leave_wizard`).

    Leaving the wizard unmounts its uploaders and discards their files.

    A dialog rather than a bar inside the wizard: the question is raised by a
    click on the **nav**, at the top of the window, while a bar would appear
    inside a screen the user is already scrolled down in. It also has to
    interrupt — the run that asks it is the run that would otherwise have
    navigated away.

    Handled by the button's *return value*, not `on_click` — an `st.dialog`
    body is a fragment, so an `on_click` callback here would rerun only the
    dialog: it would write the session state fine, but `main()` would not
    re-execute, so the modal would sit there looking inert.
    `st.rerun(scope="app")` both closes the modal and renders the page
    underneath (as in `tour.py`'s `_tutorial_library_dialog`).
    """
    # The header each read stashes (an empty one for raw gaze), and the
    # uploader's own value: the dialog can open on a run before the uploaders
    # render, when that value is not readable yet.
    ss = st.session_state
    uploaded = any(
        f"{prefix}_header" in ss or ss.get(f"{prefix}_upload")
        for prefix in _WIZARD_MAPPING_PREFIXES
    )
    lost = (
        "the files you uploaded won't be kept"
        if uploaded
        else "what you filled in won't be kept"
    )
    st.warning(
        f"**Leave setup and go to {view_label(destination)}?** This dataset isn't "
        f"added yet, so {lost}.",
        icon=ICONS["warning"],
    )
    stay_col, leave_col = st.columns(2)
    if stay_col.button(
        f"{ICONS['undo']} Keep setting up",
        key="wizard_leave_stay",
        width="stretch",
        type="primary",
    ):
        app.stay_in_wizard(destination)
        st.rerun(scope="app")
    if leave_col.button(
        f"{ICONS['delete']} Discard and leave",
        key="wizard_leave_discard",
        width="stretch",
    ):
        app.discard_and_leave_wizard(destination)
        st.rerun(scope="app")


def enter_add_data_wizard() -> None:
    """Open the upload wizard (the "➕ Add data" button's ``on_click`` callback).

    Tracks the wizard in a *plain* ``_show_upload_wizard`` flag rather than
    stuffing ``UPLOAD_CHOICE`` into the ``data_source_choice`` radio key. The
    radio isn't rendered while the wizard is open, and Streamlit garbage-collects
    a not-rendered widget key after a couple of reruns — which would silently
    drop ``data_source_choice`` mid-wizard (more so for a composite trial id,
    which needs more interactions/reruns) and bounce the user back to the main
    app. The flag is never GC'd, and the radio's value stays a real source."""
    st.session_state["_prev_source"] = (
        st.session_state.get("data_source_choice") or app.fallback_source()
    )
    if not st.session_state.get("_show_upload_wizard"):
        dataset_setup.remember_setup_before_wizard()
    st.session_state["_show_upload_wizard"] = True
    st.session_state["setup_complete"] = False
    # A new dataset starts with no metadata tables — not the ones of the
    # dataset the wizard was opened over, and not a previous attempt's — and
    # no annotations.
    import scanpath_studio.dataio.annotations as _annotations
    from scanpath_studio.dataio import metadata as _metadata

    _metadata.begin_pending_dataset(st.session_state)
    _annotations.begin_pending_dataset(st.session_state)
    # The wizard is the 🗂️ Data page's add-a-dataset mode, so take the
    # user there. Written as a *request* (`menu.render_nav` reconciles it on the
    # next run) rather than a `switch_to_view` — this is an `on_click` callback,
    # where Streamlit forbids `st.switch_page`.
    st.session_state["main_nav"] = VIEW_DATA
    _reset_wizard_widgets()


def _map_section(
    raw: pd.DataFrame | None,
    specs: list[dict[str, Any]],
    proposed: _Proposal,
    prefix: str,
    host: DeltaGenerator,
    *,
    keys: list[str] | None,
    per_row: int = 1,
    stacked: bool = True,
) -> dict[str, Any]:
    """Render a subset of a table's mapping fields. Returns that partial mapping.

    ``per_row`` is how many fields share a line — several fixation fields to a
    line is what gets the whole mapping onto one screen. ``stacked`` keeps every
    wizard field's title *above* its control, including a lone field dropped
    into a row the caller laid out; the 🗂️ Data page keeps `label | field` by
    not going through here.

    No ``on_change``: a mapping widget never touches a step's open state (see
    ``wizard_shell``)."""
    if raw is None or getattr(raw, "empty", True):
        return {}
    return column_mapping_ui(
        raw,
        table_label="",
        state_key_prefix=prefix,
        field_specs=specs,
        proposed=proposed,
        container=host,
        use_expander=False,
        only_keys=keys,
        header=False,
        columns_per_row=per_row,
        stack_labels=stacked,
        dataset=WIZARD_MAPPING_DATASET,
        unit_picker=False,
    )


def _default_trial_columns(
    proposed: dict[str, Any], present_cols: Collection[str]
) -> list[Any]:
    """Default trial-id mapping for the wizard, restricted to ``present_cols`` (the
    columns common to every table).

    A *trial* is one reading of one passage, so the default composes the
    participant with the finest passage identifier present (paragraph preferred
    over a coarser text id). When that composite can't be built, prefer a single
    precomputed unique trial id over a redundant composite (e.g. don't pair
    ``unique_trial_id`` with the paragraph id it already encodes)."""
    cols_frame = pd.DataFrame(columns=list(present_cols))
    # Use the canonical candidate lists so non-standard names (reader_id,
    # recording_session_label, …) are matched here too, not just by the schema
    # auto-detect.
    participant = pick_column(cols_frame, PARTICIPANT_CANDIDATES)
    paragraph = pick_column(cols_frame, ["unique_paragraph_id", "paragraph_id"])
    text = pick_column(cols_frame, ["unique_text_id", "text_id"])
    # Finest passage grain first: a paragraph is one trial; a text/article may
    # span several paragraphs.
    passage = paragraph or text
    trial = proposed.get("trial")
    trial_present = bool(trial) and trial in set(present_cols)
    # A precomputed unique trial id that isn't just the passage we'd otherwise
    # compose wins outright (no benefit composing).
    if trial_present and trial not in (paragraph, text):
        return [trial]
    if participant and passage:
        return [participant, passage]
    if paragraph and text:
        return [paragraph, text]
    if trial_present:
        return [trial]
    # No usable composite/trial — fall back to whatever passage component we
    # have (never a lone participant, which isn't a trial), else leave empty so
    # the user picks.
    return list(dict.fromkeys(c for c in (passage,) if c))


# -----------------------------------------------------------------------------
# Cached per-rerun work
#
# The wizard reruns on every keystroke, and each of these — a `nunique` over the
# whole uploaded frame, a full column scan, a re-proposal of the schema — would
# otherwise recompute while the user types in a text box. They are keyed on
# `data.frame_fingerprint` plus the mapping, and most carry a labelled spinner
# so the work is visible rather than felt. Frames pass un-hashed (underscore
# args) per the house convention; the fingerprint is the real key.
# -----------------------------------------------------------------------------


def _mapping_key(mapping: str | Sequence[str] | None) -> tuple[Any, ...]:
    """A hashable cache key for a column mapping (str | list | None)."""
    if mapping is None:
        return ()
    if isinstance(mapping, (list, tuple)):
        return tuple(mapping)
    return (mapping,)


@st.cache_data(show_spinner="Counting trials…")
def _trial_id_values_cached(
    _raw: pd.DataFrame,
    _mapping: str | list[str],
    fingerprint: FrameKey,  # noqa: ARG001 — the cache key
    key: tuple[Any, ...],  # noqa: ARG001 — the cache key
) -> frozenset[Any]:
    return frozenset(trial_id_series(_raw, _mapping).unique())


def _trial_id_values(raw: pd.DataFrame | None, schema: _Schema) -> set[Any] | None:
    """Set of distinct trial-id strings for a raw frame + its trial mapping
    (composite mappings are joined, mirroring ``data.trial_id_series``). ``None``
    when the trial isn't mapped or its columns are absent."""
    return _id_values(raw, schema.get("trial"))


def _id_values(
    raw: pd.DataFrame | None, mapping: str | list[str] | None
) -> set[Any] | None:
    """Distinct values of one identifier mapping (one column or several,
    joined like ``data.trial_id_series``) on a raw frame; ``None`` when it is
    not mapped or its columns are absent."""
    if raw is None or getattr(raw, "empty", True) or not mapping:
        return None
    cols = trial_mapping_columns(mapping)
    if not cols or not all(c in raw.columns for c in cols):
        return None
    return set(
        _trial_id_values_cached(
            raw, mapping, frame_fingerprint(raw), _mapping_key(mapping)
        )
    )


def case_only_matches(
    fixation_ids: set[Any], word_ids: set[Any]
) -> tuple[int, tuple[str, str] | None]:
    """How many of the fixations' ids name a Words-table id only when upper
    and lower case are ignored, with one such pair.

    The tables are joined on exact ids, so these find no word boxes; an id
    either table spells the same is not counted."""
    by_fold: dict[str, str] = {}
    for value in word_ids:
        by_fold.setdefault(str(value).casefold(), str(value))
    exact = {str(value) for value in word_ids}
    count, example = 0, None
    for value in sorted(map(str, fixation_ids)):
        if value in exact:
            continue
        match = by_fold.get(value.casefold())
        if match is not None:
            count += 1
            example = example or (value, match)
    return count, example


def case_only_hint(
    words: TableDraft, fixations: TableDraft, *, lowercase_offered: bool
) -> str | None:
    """The note above ✅ Add dataset when the two tables' Trial IDs (else their
    Text IDs) differ only in upper and lower case (`case_only_matches`).

    ``lowercase_offered`` is whether *Extract IDs* has a regex
    line applied, whose **Lowercase** is then the fix to name."""
    for field, label in (("trial", "Trial ID"), ("text_id", "Text ID")):
        fixation_ids = _id_values(fixations.raw, fixations.schema.get(field))
        word_ids = _id_values(words.raw, words.schema.get(field))
        if not fixation_ids or not word_ids:
            continue
        count, example = case_only_matches(fixation_ids, word_ids)
        if not count or example is None:
            continue
        fix = (
            "Turn on **Lowercase** on each *Extract IDs from file names or columns* line that "
            "makes them, then click **Apply**."
            if lowercase_offered
            else "Make both tables spell them the same way, for example with "
            "*Extract IDs from file names or columns* and its **Lowercase**."
        )
        verb = "matches" if count == 1 else "match"
        return (
            f"{ICONS['warning']} {plural(count, label)} in Fixations {verb} one in the "
            f"Words table only when case is ignored ({example[0]!r} and "
            f"{example[1]!r}). IDs must match exactly. {fix}"
        )
    return None


@st.cache_data(show_spinner="Detecting columns…")
def _c_propose_schema(
    kind: str,
    _raw: pd.DataFrame,
    fingerprint: FrameKey,  # noqa: ARG001 — the cache key
) -> _Proposal:
    return _TABLES[TableKind(kind)].propose(_raw)


def _proposed(draft: TableDraft) -> TableDraft:
    """``draft`` with detection's mapping, once it has an upload."""
    if not draft.present:
        return draft
    proposal = _c_propose_schema(
        draft.kind.value, draft.raw, frame_fingerprint(draft.raw)
    )
    return replace(draft, proposal=proposal)


@st.cache_data(show_spinner="Scanning fields…")
def _c_categorize_columns(
    _raw: pd.DataFrame,
    _schema: dict[str, Any],
    _registry: list[Any],
    fingerprint: FrameKey,  # noqa: ARG001 — the cache key
    key: tuple[Any, ...],  # noqa: ARG001 — the cache key
) -> dict[str, Any]:
    # Only ``fingerprint`` + ``key`` form the cache key; the frame, the mapping
    # dict and the module-level registry table all ride un-hashed.
    return categorize_columns(_raw, _schema, _registry)


@st.cache_data(show_spinner="Aggregating character boxes…")
def _c_aggregate_char_boxes(
    _raw: pd.DataFrame,
    _schema: dict[str, Any],
    fingerprint: FrameKey,  # noqa: ARG001 — the cache key
    key: tuple[Any, ...],  # noqa: ARG001 — the cache key
) -> pd.DataFrame:
    return aggregate_char_boxes(_raw, _schema)


@st.cache_data(show_spinner=False, max_entries=4)
def _c_position_summary(
    _fixations: pd.DataFrame,
    fingerprint: FrameKey,  # noqa: ARG001 — the cache key
) -> str | None:
    return position_summary(_fixations, imported=False)


@st.cache_data(show_spinner=False)
def _c_words_with_several_boxes(
    _raw: pd.DataFrame,
    _schema: dict[str, Any],
    fingerprint: FrameKey,  # noqa: ARG001 — the cache key
    key: tuple[Any, ...],  # noqa: ARG001 — the cache key
) -> int:
    return words_with_several_boxes(_raw, _schema)


def merge_boxes_hint(several: int, *, screen_mapped: bool) -> str:
    """The note under *Merge character boxes into word boxes* when ``several``
    words of the Words table have rows at different positions
    (`data.words_with_several_boxes`). Without a Screen ID, trials over several
    screens look the same, so the note names that cause too."""
    lead = (
        f"{ICONS['tip']} {plural(several, 'word')} "
        f"{'has' if several == 1 else 'have'} rows at different positions, as a "
        "table with one row per character does. Turn this on to merge them into "
        "one box per word."
    )
    if screen_mapped:
        return lead
    return f"{lead} If your trials span several screens, map **Screen ID** instead."


def _readers_do_not_line_up(words: pd.DataFrame, fixations: pd.DataFrame) -> bool:
    """Whether the normalized tables share trial ids but no (participant, trial)
    pair — the reader half of the join is what failed."""
    if words.empty or fixations.empty:
        return False

    def check() -> bool:
        if not set(words["trial_id"]) & set(fixations["trial_id"]):
            return False  # the trial-id warning already says so
        return not trial_keys(words) & trial_keys(fixations)

    key = (frame_fingerprint(words), frame_fingerprint(fixations))
    return frame_cache("wizard_readers_line_up", key, check)


def _screen_gap_notices(
    words: pd.DataFrame, fixations: pd.DataFrame, *, words_noted: bool
) -> list[str]:
    """`multipart.screen_gap_warnings` for the normalized pair, read once per
    pair — the load's own warning fires only on a cache miss, and reaches only
    the terminal."""
    key = (frame_fingerprint(words), frame_fingerprint(fixations), words_noted)
    return frame_cache(
        "wizard_screen_gaps",
        key,
        lambda: [
            str(said)
            for said in screen_gap_warnings(words, fixations, words_noted=words_noted)
        ],
    )


def _text_word_id_issues(words: pd.DataFrame, fixations: pd.DataFrame) -> list[str]:
    """`data.text_word_id_issues` for the normalized pair, read once per pair.

    Whether the load set numeric fixation ids aside comes from its own rewrites
    (`uploads.HARMONIZE_REWRITES_KEY`), so the wizard warns on exactly what the
    load did. Free on numeric Word IDs, which no frame holds as keys."""
    if WORD_KEY not in words.columns and WORD_KEY not in fixations.columns:
        return []
    set_aside = word_ids_set_aside(st.session_state.get(uploads.HARMONIZE_REWRITES_KEY))
    key = (frame_fingerprint(words), frame_fingerprint(fixations), set_aside)
    return frame_cache(
        "wizard_text_word_id_issues",
        key,
        lambda: text_word_id_issues(words, fixations, set_aside=set_aside),
    )


@st.cache_data(show_spinner=False, max_entries=8)
def _c_unnamed_participant_issues(
    _raw: pd.DataFrame,
    _schema: dict[str, Any],
    fingerprint: FrameKey,  # noqa: ARG001 — the cache key
    key: tuple[Any, ...],  # noqa: ARG001 — the cache key
    table: str,
) -> list[str]:
    return unnamed_participant_issues(_raw, _schema, table=table)


@st.cache_data(show_spinner=False, max_entries=8)
def _c_screen_fraction_issues(
    _raw: pd.DataFrame,
    _schema: dict[str, Any],
    fingerprint: FrameKey,  # noqa: ARG001 — the cache key
    key: tuple[Any, ...],  # noqa: ARG001 — the cache key
    table: str,
) -> list[str]:
    return screen_fraction_issues(_raw, _schema, table=table)


@st.cache_data(show_spinner=False, max_entries=8)
def _c_screen_fractions(
    _raw: pd.DataFrame,
    x: object,
    y: object,
    fingerprint: FrameKey,  # noqa: ARG001 — the cache key
) -> bool:
    return screen_fractions(_raw, {"x": x, "y": y}) is not None


def _scale_fractions_to_setup(draft: WizardDraft, setup: SetupSnapshot) -> list[str]:
    """Give each Fixations or Raw gaze table whose positions are fractions of
    the screen the *Recording setup* screen to scale them to, so they land on
    the canvas the figures are drawn on. Returns a *Recording setup* blocker
    when word boxes in pixels need that screen to be the real one."""
    fractional = False
    for d in (draft.fixations, draft.raw_gaze):
        if d.present and _c_screen_fractions(
            d.raw, d.schema.get("x"), d.schema.get("y"), frame_fingerprint(d.raw)
        ):
            fractional = True
            d.schema[SCREEN_SIZE_KEY] = (
                f"{int(setup.canvas_width)}x{int(setup.canvas_height)}"
            )
        else:
            d.schema.pop(SCREEN_SIZE_KEY, None)
    boxes = draft.words.present and ALTERNATIVES[TableKind.WORDS].met_by(
        draft.words.schema
    )
    # Fixations that name each row's screen are scaled to it instead.
    own_canvas = all(
        draft.fixations.schema.get(key) for key in ("canvas_width", "canvas_height")
    )
    if (
        fractional
        and boxes
        and not own_canvas
        and setup.screen_provenance is not Provenance.MEASURED
    ):
        return [
            f"{SETUP_GROUP_LABELS['screen']} (the gaze positions are fractions "
            "of the screen and the word boxes are pixels, so give the "
            f"resolution: {_SCREEN_KNOW})"
        ]
    return []


@st.cache_data(show_spinner=False)
def _c_normalization_issues(
    _raw: pd.DataFrame,
    _schema: dict[str, Any],
    fingerprint: FrameKey,
    key: tuple[Any, ...],  # noqa: ARG001 — the cache key
    table: str,
) -> list[Any]:
    # The fingerprint shares each column's reading with the mapping form's
    # field notes (`data.column_parse`).
    return normalization_issues(
        _raw,
        _schema,
        table=table,
        fixations=table == "Fixations",
        fingerprint=fingerprint,
    )


def _schema_key(schema: dict[str, Any] | None) -> tuple[Any, ...]:
    """A hashable, order-stable projection of a mapping dict for cache keys."""
    if not schema:
        return ()
    return tuple(
        sorted(
            (k, tuple(v) if isinstance(v, (list, tuple)) else v)
            for k, v in schema.items()
        )
    )


#: The mapping fields the screen estimate reads — its cache keys on these alone,
#: so an unrelated pick (the trial id, a kept field) does not re-estimate.
WORD_GEOMETRY_FIELDS = ("left", "right", "top", "bottom", "x", "y", "width", "height")
FIX_GEOMETRY_FIELDS = ("x", "y")


def geometry_key(
    schema: dict[str, Any] | None, fields: tuple[Any, ...]
) -> tuple[Any, ...]:
    # A missing-value code taken for a position would stretch the screen.
    read = (*fields, MISSING_CODES_KEY)
    return _schema_key({k: schema.get(k) for k in read} if schema else None)


@st.cache_data(show_spinner=False)
def c_estimate_canvas(
    _words: pd.DataFrame | None,
    _word_schema: dict[str, Any] | None,
    _fix: pd.DataFrame | None,
    _fixation_schema: dict[str, Any] | None,
    fingerprints: tuple[FrameKey, ...],  # noqa: ARG001 — the cache key
    keys: tuple[Any, ...],  # noqa: ARG001 — the cache key
) -> tuple[int, int]:
    """The screen estimate from the mapped geometry of a raw upload.

    Cached like the other `_c_*` helpers: the wizard reruns on every keystroke,
    and a text-typed coordinate column makes the conversion slow. Returns the
    size alone — returning the projected frames would copy them on every hit.
    """
    return compute_canvas_size(
        *canvas_geometry_frames(_words, _word_schema, _fix, _fixation_schema)
    )


def _render_identity_field(
    field_key: str,
    label: str,
    help_text: str,
    *,
    core: list[TableDraft],
    rows: dict[TableKind, _TableRows],
    default_cols: list[Any],
    required: bool = False,
) -> None:
    """One identifier (trial / participant / text), **one picker per table**.

    Each present table gets its own multiselect, seeded from the same proposal,
    so identical columns are still identical — just visible. The tables are
    listed anyway, so naming the column in each is one pick either way; a
    per-table mode switch would make the common case ("same column, obviously")
    look like a decision while hiding the uncommon one behind a control nobody
    finds.

    Several columns compose an id (joined with ``_``, like the trial id). Writes
    ``schema[field_key]`` (str / list / None) into each draft's schema in
    place; the per-table ``col_map_<tbl>_<field>`` keys are the stored values,
    which is what save/restore and deep links already carry.

    Each picker goes in its table's cell for the field (``rows``) — the caller
    lays the row out, because a theme's fields share one row.
    """

    def _mapping(chosen: Sequence[str] | None) -> str | list[str] | None:
        if not chosen:
            return None
        return chosen[0] if len(chosen) == 1 else list(chosen)

    def _seed(key: str, options: list[Any], fallback: list[Any]) -> None:
        """Seed a multiselect's session value, dropping columns absent from
        ``options`` (a new upload changes the column universe), like
        ``column_mapping_ui`` — so the stale-reset never fights a default arg."""
        stored = st.session_state.get(key)
        if stored is None:
            st.session_state[key] = [c for c in fallback if c in options]
            return
        valid = [c for c in stored if c in options]
        if len(valid) != len(stored):
            st.session_state[key] = valid or [c for c in fallback if c in options]

    tinted: dict[str, list[str]] = {}
    derived = st.session_state.get(_DERIVED_ID_PROPOSALS_KEY) or {}
    for draft in core:
        cell, raw, table_label = (
            rows[draft.kind].cells[field_key],
            draft.raw,
            draft.spec.label,
        )
        key = f"{draft.spec.prefix}_{field_key}"
        # The file's real header, not `raw.columns`: the upload parses
        # only the columns an auto-detect + the optional-field registry +
        # whatever a `col_map_*` key already names decided to keep, and Trial
        # ID / Participant ID / Text ID are exactly the fields a composite
        # mapping is built from — the ones a narrow parse is most likely to
        # have left out. Same fallback as `mapping_ui.column_mapping_ui`: empty
        # outside a real upload (this function also renders for a *stored*
        # dataset's already-normalized frames, which have no header to ask).
        full_header = st.session_state.get(f"{draft.spec.prefix}_header")
        options = list(full_header) if full_header else list(raw.columns)
        # What detection proposes for this table: the shared proposal, else
        # the column derived from text that is detected as this field
        # (`_derived_id_proposals`), which only this table may have.
        detected = [c for c in default_cols if c in options] or [
            c for c in (derived.get(key),) if c in options
        ]
        _seed(key, options, detected)
        # Title on the cell's first line, control on its second, so the row
        # reads as a line of names over a line of pickers. The title carries no
        # table name: the rows are grouped *by* table and each is labelled once
        # at its head, so repeating it on all three fields would say the same
        # thing three times. The title shares its line with the ✨ flag, as a
        # select's does, so an auto-detected id can be seen and confirmed.
        flag_col = field_head(cell, key, label, f"{help_text} ({table_label} table)")
        # A keyed wrapper so an empty *required* picker can be tinted the red
        # every other required field turns after a failed add. These
        # multiselects are the wizard's own — they do not go through
        # `column_mapping_ui`, which tints only the selects it draws.
        cell_key = f"{key}_cell"
        chosen = mapping_editor(draft.spec.prefix).draw(
            cell.container(key=cell_key).multiselect,
            f"{label} — {table_label}",
            vocabulary=tuple(options),
            options=options,
            key=key,
            help=help_text,
            label_visibility="collapsed",
            # Empty, it reads like the single-column fields beside it.
            placeholder=UNMAPPED_PLACEHOLDER,
            # An id is one column or a few, never every column.
            select_all=False,
            on_change=partial(mark_field_touched, key),
        )
        draft.schema[field_key] = _mapping(chosen)
        state = multi_field_flag(
            flag_col,
            state_key=key,
            cell_key=cell_key,
            chosen=list(chosen),
            default=detected,
            required=required,
            preview=value_preview_tip(raw, field_key, list(chosen)),
        )
        if state:
            tinted.setdefault(state, []).append(cell_key)
    mark_cells(tinted)


#: Session key holding the *committed* filename-derive settings
#: (mode/delimiter/pattern/lower). Kept separate from the live widget keys
#: below so editing the delimiter or regex doesn't silently change what is
#: actually derived — only clicking Apply does.
#: A list of one dict per derivation line (➕ Another adds lines; Apply commits
#: all of them at once).
_FILENAME_DERIVE_APPLIED_KEY = "wizard_filename_applied"

#: How many derivation lines are drawn (➕ Another increments it).
# Templates store the count alongside the fields for each visible line.
_FILENAME_DERIVE_LINE_COUNT_KEY = "wizard_filename_line_count"

#: A worked example rather than a blank box — shown as the regex field's own
#: starting value (edit or replace it) and repeated in its help text so the
#: two stay in sync.
_FILENAME_REGEX_EXAMPLE = r"(?P<session>\d+_\w+_ET\d)_.*_(?P<stimulus>.+)_scanpath"

#: Under the upload step's intro on the hosted copy only.
HOSTED_CONNECTION_NOTE = "The hosted demo needs a steady connection for larger files."

#: What each metadata table holds, beside its empty uploader.
META_ROW_CAPTIONS = {
    "participant": "One row per participant, e.g. age, native language, a group.",
    "trial": "One row per trial, e.g. a list, a condition, a comprehension score.",
    "text": "One row per text, e.g. a genre or a difficulty rating.",
}


def _row_note(block: DeltaGenerator, spec: _TableSpec) -> DeltaGenerator:
    """A caption line across the top of an upload row's mapping side, naming
    the export the row takes, returned so later notes for the row — a mixed ZIP's, a
    file the readers refuse — land under it.

    Until a file is in it also says what the table must map (``spec.needs``):
    the space beside an empty uploader would otherwise be blank, and once one
    is the mapping fields say it. Read off the uploader's own state, which
    holds last run's files before it renders.

    Drawn right of the row's name column: that column is an overlay spanning
    the whole block (`styles.py`), so a full-width line would sit under it."""
    note = block.columns(META_ROW_W, gap="small")[1]
    text = spec.caption
    if not st.session_state.get(f"{spec.prefix}_upload"):
        text += f"  \n{spec.needs}"
    note.caption(text)
    return note


#: One shared column-width tuple for every derivation line (Table ·
#: Column · How · pattern · Lowercase · ➕ Another · Apply), so the five
#: shared selectors are pixel-identical whether it's line 0 (which also
#: carries the two buttons) or a later line (which leaves those two slots
#: empty) — same `st.columns` call, same weights, every row.
_DERIVE_LINE_W = (0.14, 0.16, 0.15, 0.24, 0.09, 0.11, 0.11)


#: The last derivation each Apply line made, per table: what it was made from
#: and the frame it gave. A derivation is a pure function of its input frame and
#: its settings, and the add screen reruns on every click — so without this a
#: multi-million-row raw-gaze table would be split (or regex-matched) again on
#: each one. One slot per (table, line), replaced when its input or settings change.
_FILENAME_DERIVE_MEMO_KEY = "_wizard_filename_derive_memo"


def _memo_derive(
    slot: tuple[Any, ...], key: tuple[Any, ...], compute: Callable[[], _T]
) -> _T:
    """``compute()``'s result for ``key``, reused while ``key`` is unchanged.

    ``key`` holds the input frame's fingerprint (`data.frame_fingerprint`, an
    assigned ID for an uploaded table, so looking it up hashes nothing) and the
    settings, so new data or a new pattern always derives afresh.
    """
    memo = st.session_state.setdefault(_FILENAME_DERIVE_MEMO_KEY, {})
    hit = memo.get(slot)
    if hit is not None and hit[0] == key:
        return cast("_T", hit[1])
    result = compute()
    memo[slot] = (key, result)
    return result


def _derive_line_keys(index: int) -> tuple[str, ...]:
    suffix = f"_{index}" if index else ""
    return tuple(
        f"wizard_filename_{name}{suffix}"
        for name in ("table", "column", "mode", "delim", "regex", "regex_lower")
    )


def _derive_widget_keys(count: int) -> list[str]:
    return [
        "wizard_filename_split",
        _FILENAME_DERIVE_LINE_COUNT_KEY,
        *(key for i in range(count) for key in _derive_line_keys(i)),
    ]


def _derivation_owner(table_key: str) -> tuple[Any, ...]:
    table = submitted_choice(table_key, "")
    sources = st.session_state.get("_wizard_filename_sources", {})
    prefix, fingerprint = sources.get(table, ("", None))
    return (*dataset_owner(), table, fingerprint, upload_file_ids(prefix))


class _DeriveLineDraw(NamedTuple):
    """One drawn derivation line: its draft settings and its two button cells."""

    draft: dict[str, Any]
    another_col: DeltaGenerator
    apply_col: DeltaGenerator


def _derive_sources(draft: WizardDraft) -> tuple[dict[str, pd.DataFrame], list[str]]:
    """Every table's frame by title, and the tables a line can pick from.

    Records each uploaded table's prefix and fingerprint for the lines' editors
    (`_derivation_owner`)."""
    # Every table, always — including empty ones — so a line whose
    # saved config named a table that has since lost its upload still has a
    # defined (if inert) frame to look up below, no special-casing needed.
    frames = {_TABLES[kind].title: draft[kind].raw for kind in _SCREEN_ORDER}
    st.session_state["_wizard_filename_sources"] = {
        _TABLES[kind].title: (_TABLES[kind].prefix, frame_fingerprint(draft[kind].raw))
        for kind in _SCREEN_ORDER
        if not draft[kind].raw.empty
    }
    table_options = [label for label, fr in frames.items() if not fr.empty] or [
        "Fixations"
    ]
    return frames, table_options


def _pattern_error(error: re.error) -> str:
    """Lead with a repair. Keep the original diagnostic and its zero-based offset."""
    message = error.msg
    position = f" at character {error.pos + 1}" if error.pos is not None else ""
    if "unterminated subpattern" in message:
        hint = f"Close the group that starts{position} with `)`."
    elif "unterminated character set" in message:
        hint = f"Close the character set that starts{position} with `]`."
    elif "unbalanced parenthesis" in message:
        hint = f"Remove the extra `)`{position} or escape it as `\\)`."
    elif "redefinition of group name" in message:
        hint = "Give each column a different group name."
    elif "group name" in message or "unknown extension" in message:
        hint = "Name the column inside a group, for example `(?P<reader>.+)`."
    else:
        hint = f"Check the filename pattern{position}. Try a named group such as `(?P<reader>.+)`."
    return f"{hint}\n\nPattern error · {md_literal(error)}"


def _derive_regex_input(
    input_col: DeltaGenerator,
    lower_col: DeltaGenerator,
    *,
    keys: tuple[str, str],
    line_editor: ModelMenu,
    errors: DeltaGenerator,
) -> tuple[str, bool]:
    """A regex line's pattern box and its **Lowercase** switch. Returns the
    pattern (``""`` while it does not compile) and the switch."""
    regex_key, lower_key = keys
    pattern = line_editor.draw(
        input_col.text_input,
        "Regex (named groups)",
        value=_FILENAME_REGEX_EXAMPLE,
        key=regex_key,
        label_visibility="collapsed",
        help=f"e.g. `{_FILENAME_REGEX_EXAMPLE}`. Each named group becomes "
        "a column. Edit it to match your filenames.",
    )
    lower = switch(
        lower_col,
        "toggle",
        "Lowercase",
        key=lower_key,
        editor=line_editor,
        help="Lowercase the extracted values so they match across tables "
        "(e.g. CamelCase scanpath names vs lowercase AOI names).",
    )
    if pattern:
        try:
            re.compile(pattern)
        except re.error as exc:
            errors.error(_pattern_error(exc))
            pattern = ""
    # A toggle's value.
    return pattern, cast("bool", lower)


def _draw_derive_line(
    controls_col: DeltaGenerator,
    idx: int,
    *,
    table_options: list[str],
    frames: dict[str, pd.DataFrame],
    editor: ModelMenu,
) -> _DeriveLineDraw:
    """One derivation line: Table · Column · How · pattern · Lowercase, with
    the two button cells it reserves."""
    table_key, column_key, mode_key, delim_key, regex_key, lower_key = (
        _derive_line_keys(idx)
    )

    if st.session_state.get(table_key) not in table_options:
        st.session_state[table_key] = table_options[0]

    (
        table_col,
        col_col,
        mode_col,
        input_col,
        lower_col,
        another_col,
        apply_col,
    ) = controls_col.columns(_DERIVE_LINE_W, gap="small", vertical_alignment="bottom")
    selected_table = editor.draw(
        table_col.selectbox,
        "Table",
        options=table_options,
        vocabulary=tuple(table_options),
        key=table_key,
        label_visibility="collapsed",
        help="Choose the table containing the text you want to extract from.",
    )
    table_frame = frames[selected_table or table_options[0]]
    table_columns = (
        list(table_frame.columns) if not table_frame.empty else [SOURCE_FILE_COLUMN]
    )
    default_column = (
        SOURCE_FILE_COLUMN if SOURCE_FILE_COLUMN in table_columns else table_columns[0]
    )
    if st.session_state.get(column_key) not in table_columns:
        st.session_state[column_key] = default_column

    line_editor = ModelMenu(owner=lambda key=table_key: _derivation_owner(key))
    source_column = line_editor.draw(
        col_col.selectbox,
        "Column",
        options=table_columns,
        vocabulary=tuple(table_columns),
        key=column_key,
        label_visibility="collapsed",
        help="Choose the column containing the IDs. The default, "
        "source_file, contains the uploaded filename.",
    )
    mode = line_editor.draw(
        mode_col.selectbox,
        "How",
        options=["Split on a delimiter", "Extract with a regex"],
        key=mode_key,
        label_visibility="collapsed",
        help="Choose how to extract values from the text.",
    )
    pattern = ""
    lower = False
    delimiter = "_"
    if mode == "Split on a delimiter":
        delimiter = (
            line_editor.draw(
                input_col.text_input,
                "Delimiter",
                value="_",
                key=delim_key,
                max_chars=8,
                label_visibility="collapsed",
                help="The characters to split the text on, e.g. "
                "`reader0_b0_scanpath` → reader0 / b0 / scanpath.",
            )
            or "_"
        )
    else:
        pattern, lower = _derive_regex_input(
            input_col,
            lower_col,
            keys=(regex_key, lower_key),
            line_editor=line_editor,
            errors=controls_col,
        )

    line_draft = {
        "table": selected_table,
        "mode": mode,
        "column": source_column,
        "delimiter": delimiter if mode == "Split on a delimiter" else None,
        "pattern": pattern if mode != "Split on a delimiter" else None,
        "lower": lower,
    }
    return _DeriveLineDraw(line_draft, another_col, apply_col)


def _derive_buttons(
    another_col: DeltaGenerator,
    apply_col: DeltaGenerator,
    *,
    line_count: int,
    drafts: list[dict[str, Any]],
) -> bool:
    """➕ Add line and Apply, in the last line's cells. Returns whether Apply
    was clicked."""
    if another_col.button(
        f"{ICONS['add']} Add line",
        key="wizard_filename_another",
        width="stretch",
        help="Extract values from another column or table, or use another "
        "pattern on the same column.",
    ):
        # `line_count` was already read (and the lines above already drawn
        # with it) before this button was evaluated, so raising it here alone
        # would only take effect on the *next* interaction — a click that
        # visibly does nothing. `st.rerun()` restarts the script now, so
        # the new line appears immediately, same run.
        st.session_state[_FILENAME_DERIVE_LINE_COUNT_KEY] = line_count + 1
        st.rerun()
    return apply_col.button(
        "Apply",
        key="wizard_filename_apply",
        width="stretch",
        disabled=any(
            d["mode"] == "Extract with a regex" and not d["pattern"] for d in drafts
        ),
        help="Create the columns from these patterns, then choose them in the "
        "column mappings below.",
    )


def _regex_line_usable(
    body: DeltaGenerator, target: pd.DataFrame, line_config: DeriveLine
) -> bool:
    """Whether an applied line can derive: a regex line needs a pattern, and
    a group named after an existing column is flagged."""
    if line_config.mode == SPLIT_MODE:
        return True
    if not line_config.pattern:
        return False
    # A group named after an existing column would be skipped (real
    # data wins) — flag it so the user renames the group instead of
    # silently getting the original column.
    collisions = source_file_regex_collisions(target, line_config.pattern)
    if collisions:
        body.warning(
            "These group names already exist as columns, so they were not "
            f"extracted: {', '.join(sorted(collisions))}. Rename the "
            "groups and click Apply again."
        )
    return True


def _publish_derived_columns(
    body: DeltaGenerator,
    target_table: str,
    target: pd.DataFrame,
    *,
    applied_column: str,
    new_cols: list[str],
) -> None:
    """Offer a line's new columns to the table's pickers, and show them."""
    # Publish the derived columns into the table's own header stash.
    # `column_mapping_ui` offers `col_map_<slug>_header` over the live
    # frame's own columns (an upload parses only the columns it needs),
    # which is the *file's* header stashed at upload time — so a
    # column synthesized in memory afterwards, like these, would never
    # show up in the picker below even though the frame carries it.
    header_key = f"{_TABLES[_KIND_BY_TITLE[target_table]].prefix}_header"
    header = list(st.session_state.get(header_key) or target.columns)
    missing = [c for c in new_cols if c not in header]
    if missing:
        st.session_state[header_key] = [*header, *missing]
    body.caption(
        f"Derived from **{target_table} · {applied_column}** "
        "(first rows). Map them as ids below."
    )
    body.dataframe(
        target[[applied_column, *new_cols]].drop_duplicates().head(),
        width="stretch",
        hide_index=True,
    )


def _apply_derive_lines(
    body: DeltaGenerator,
    frames: dict[str, pd.DataFrame],
    applied: list[dict[str, Any]],
) -> tuple[dict[str, list[Any]], dict[str, list[DeriveLine]]]:
    """Derive every applied line's columns into ``frames`` (in place).

    Returns the new columns per table and the lines that made columns per
    table."""
    # Seeded from the ORIGINAL upload, before any config in this pass
    # has run, then grown as each config below claims names for its table —
    # what makes a second split of the same column continue numbering rather
    # than reusing (and silently overwriting) the first split's own columns.
    existing_by_table = {label: set(fr.columns) for label, fr in frames.items()}
    derived_by_table: dict[str, list[Any]] = {}
    # The lines that made columns, per table, for the dataset's copy of its
    # files to make them again (`source_tables.KeptTable.derive`).
    lines_by_table: dict[str, list[DeriveLine]] = {}

    for line, config in enumerate(applied):
        # A column name; a line naming none is skipped just below.
        applied_column = cast("str", config.get("column"))
        target_table = config.get("table")
        if target_table not in frames:
            continue
        target = frames[target_table]
        if target.empty or applied_column not in target.columns:
            continue
        existing = existing_by_table.setdefault(target_table, set())
        line_config = DeriveLine(
            config["mode"],
            applied_column,
            config.get("delimiter"),
            config.get("pattern"),
            bool(config.get("lower")),
        )
        if not _regex_line_usable(body, target, line_config):
            continue
        target, new_cols = _memo_derive(
            (target_table, line),
            (frame_fingerprint(target), line_config, tuple(sorted(existing))),
            partial(derive_line, target, line_config, frozenset(existing)),
        )
        existing.update(new_cols)
        lines_by_table.setdefault(target_table, []).append(line_config)

        frames[target_table] = target
        if new_cols:
            derived_by_table.setdefault(target_table, []).extend(new_cols)
            _publish_derived_columns(
                body,
                target_table,
                target,
                applied_column=applied_column,
                new_cols=new_cols,
            )
    return derived_by_table, lines_by_table


def _wizard_filename_derive(body: DeltaGenerator, draft: WizardDraft) -> WizardDraft:
    """Optional step: derive columns from an uploaded column's own text — the
    captured ``source_file`` by default, or any other column — so identity
    that lives only inside a string (a filename, or a structured value like
    ``question_04111_target``) can be mapped.

    Each line picks its **Table** first, then a **Column** within it:
    Fixations/Words/Raw gaze each carry their own `source_file` (one row per
    upload, not one shared value), so a line derives from exactly the one
    table named, never all three at once. Two modes per line: split into positional
    ``<column>_1``/``<column>_2``/… columns on a delimiter (collision-safe —
    see :func:`split_named_columns`), or extract *named groups* with a
    regex (robust to variable-length parts, e.g. a stimulus name whose length
    varies). ➕ **Another** (beside Apply, on the first line) adds another
    mapping line — the same Table/Column/How/pattern/Lowercase controls, no
    Apply of its own — for when identity has to be pulled from more than one
    place (a session id from Fixations' filename *and* a question id from
    Words' own `page` column, say). Nothing is derived, and nothing becomes
    mappable below, until **Apply**, which commits every line at once — the
    settings here are a draft until then, so retyping a regex mid-thought
    never silently changes the committed columns. Returns the drafts with
    their (possibly augmented) frames so the identifier pickers below see the
    new columns; a no-op while the toggle is off.
    """
    toggle_col, controls_col = body.columns(
        [0.34, 0.66], gap="small", vertical_alignment="center"
    )
    editor = ModelMenu(owner=dataset_owner)
    enabled = switch(
        toggle_col,
        "toggle",
        "Extract IDs from file names or columns",
        key="wizard_filename_split",
        editor=editor,
        help=(
            "Pull IDs, such as a participant or a text, out of the file names "
            "or another text column. Choose a table "
            "and column, then split the values using a delimiter or a regular "
            "expression with named groups. Click Apply to create the columns, "
            "then select them in the mappings below. "
            f"Use {ICONS['add']} Add line to extract from another column."
        ),
    )
    if not enabled:
        st.session_state.pop(_DERIVED_ID_PROPOSALS_KEY, None)
        return draft

    frames, table_options = _derive_sources(draft)

    # One to many lines. Line 0 keeps unsuffixed widget keys
    # (`wizard_filename_column`, not `_0`), as setup files name them; the
    # single-line shape is the common case.
    # `another_col`/`apply_col` are reserved on line 0's own row and filled in
    # *after* every line has been drawn (the reserve-then-fill trick this
    # module uses throughout), since Apply's disabled state depends on every
    # line's draft, not just the first.
    line_count = max(1, int(st.session_state.get(_FILENAME_DERIVE_LINE_COUNT_KEY, 1)))
    another_col = apply_col = None
    drafts: list[dict[str, Any]] = []
    for idx in range(line_count):
        drawn = _draw_derive_line(
            controls_col,
            idx,
            table_options=table_options,
            frames=frames,
            editor=editor,
        )
        drafts.append(drawn.draft)
        another_col, apply_col = drawn.another_col, drawn.apply_col

    # line_count is at least 1 and every line reserves both cells; the last
    # line's get the buttons.
    assert another_col is not None and apply_col is not None
    apply_clicked = _derive_buttons(
        another_col, apply_col, line_count=line_count, drafts=drafts
    )
    if apply_clicked:
        st.session_state[_FILENAME_DERIVE_APPLIED_KEY] = drafts

    applied = st.session_state.get(_FILENAME_DERIVE_APPLIED_KEY)
    if not applied:
        st.session_state.pop(_DERIVED_ID_PROPOSALS_KEY, None)
        return draft
    derived_by_table, lines_by_table = _apply_derive_lines(body, frames, applied)

    proposals = _derived_id_proposals(derived_by_table)
    st.session_state[_DERIVED_ID_PROPOSALS_KEY] = {
        f"{prefix}_{field}": column
        for prefix, fields in proposals.items()
        for field, column in fields.items()
    }
    if apply_clicked:
        _map_derived_ids(proposals)

    draft = draft.with_frames(
        {_KIND_BY_TITLE[title]: frame for title, frame in frames.items()}
    )
    for title, lines in lines_by_table.items():
        kind = _KIND_BY_TITLE[title]
        draft = draft.with_table(replace(draft[kind], derive=tuple(lines)))
    return draft


#: ``{col_map key: column}``: the identity fields the applied derivation's own
#: columns are detected as, by the same candidate names as a file's columns.
#: `_render_identity_field` reads it as the field's detected value, so a picker
#: Apply filled shows the ✨ mark of an auto-detected one, not a choice made by
#: hand.
_DERIVED_ID_PROPOSALS_KEY = "_wizard_derived_id_proposals"


def _regex_derive_applied() -> bool:
    """Whether *Extract IDs* is on with a regex line applied —
    the lines that carry a **Lowercase** switch."""
    if not st.session_state.get("wizard_filename_split"):
        return False
    applied = st.session_state.get(_FILENAME_DERIVE_APPLIED_KEY)
    return isinstance(applied, list) and any(
        isinstance(config, dict) and config.get("mode") == "Extract with a regex"
        for config in applied
    )


def _derived_id_proposals(
    derived_by_table: dict[str, list[Any]],
) -> dict[str, dict[str, str]]:
    """``{col_map prefix: {field: column}}``: the identity fields each table's
    derived columns are detected as.

    Detection looks at the derived columns alone, so only a column the
    derivation made is proposed, and one column fills one field per table.
    """
    proposals: dict[str, dict[str, str]] = {}
    for table, columns in derived_by_table.items():
        if fields := derived_id_fields(map(str, columns)):
            proposals[_TABLES[_KIND_BY_TITLE[table]].prefix] = fields
    return proposals


#: ``{col_map key: column}`` Apply has filled each identity field with
#: (`_map_derived_ids`).
_DERIVED_IDS_FILLED_KEY = "_wizard_derived_ids_filled"


def _map_derived_ids(proposals: dict[str, dict[str, str]]) -> None:
    """Fill each empty identity field Apply's derived columns are detected as.

    Runs on Apply's own run, before the identity pickers are drawn, so writing
    their keys is safe. A field that names a column stays as it is, and a
    column another identity field of the same table already names is not used
    twice. A field cleared after Apply filled it stays clear on the next Apply
    while the same column is proposed: emptying it was the answer.

    Whether a person touched a field (`TOUCHED_FIELDS_KEY`) is no guide here:
    the browser re-sends an identity picker's empty value after a change of
    columns re-checks the mapping, which marks the field touched by itself. A
    field filled here is unmarked, so it shows as detected until confirmed.
    """
    touched = st.session_state.get(TOUCHED_FIELDS_KEY, set())
    filled = st.session_state.setdefault(_DERIVED_IDS_FILLED_KEY, {})
    for prefix, fields in proposals.items():
        in_use = {
            mapped
            for field, _candidates in DERIVED_ID_FIELDS
            for mapped in trial_mapping_columns(
                st.session_state.get(f"{prefix}_{field}") or []
            )
        }
        for field, column in fields.items():
            key = f"{prefix}_{field}"
            if st.session_state.get(key) or column in in_use:
                continue
            if filled.get(key) == column:
                continue
            in_use.add(column)
            filled[key] = column
            touched.discard(key)
            # The Fixations and Words identity pickers are multiselects; Raw
            # gaze maps its Participant and Text ID with one select each.
            single = prefix == "col_map_raw_gaze" and field != "trial"
            st.session_state[key] = column if single else [column]


def _common_columns(core: list[TableDraft]) -> list[str]:
    """The columns every one of ``core`` has, in the first table's order."""
    return [c for c in core[0].raw.columns if all(c in d.raw.columns for d in core)]


#: Each table's name in the warning that their Trial IDs share nothing.
_TRIAL_COUNT_NAMES = {TableKind.FIXATIONS: "Fixations", TableKind.WORDS: "Words"}


def _wizard_trial_step(
    core: list[TableDraft], rows: dict[TableKind, _TableRows]
) -> str | None:
    """Trial-identifier wizard step: one picker per table, plus the per-table
    trial-count check that flags mismatches. Writes each draft's schema in
    place; each table's count is a caption inside its own cell.

    Returns the one thing that is not a count — the warning that the two
    tables' trial ids do not line up at all — for the caller to draw once the
    Participant ID is mapped too: a Words table with no Participant ID is
    stimulus-level and attaches by Text ID when the trial ids differ, and the
    wizard states that join (or refuses it) above Add dataset instead.
    """
    for table in core:
        forget_mapping_for_other_table(
            table.raw,
            table.spec.prefix,
            table.spec.field_specs,
            dataset=WIZARD_MAPPING_DATASET,
        )
    # Detection proposes from the first table on screen (Fixations, when it is in).
    default_trial = _default_trial_columns(core[0].proposal, _common_columns(core))
    _render_identity_field(
        "trial",
        "Trial ID *",
        "Choose the columns that identify one trial for a participant, in the "
        "same order across tables. For example, choose TRIAL_INDEX or session "
        "and trial number. Studio joins columns with `_`. Unique within a participant.",
        core=core,
        rows=rows,
        default_cols=default_trial,
        required=True,
    )

    # Per-table trial-id sets. Equal → one clean count. Differing but overlapping
    # is usually benign (one table simply covers extra trials, e.g. words for a
    # paragraph with no fixations) → emphasise the difference without implying a
    # mapping error. Differing AND disjoint means the ids don't line up at all.
    #
    # The count is a caption under the picker it counts, not a banner: a box
    # per identifier would stack coloured boxes onto a screen whose whole point
    # is that the mapping fits on it, and put the number far from the menu that
    # produces it. Per *table*, too: each cell counts its own
    # column, so a mismatch is read by comparing two numbers side by side rather
    # than by parsing a sentence about it.
    present = {}
    for draft in core:
        values = _trial_id_values(draft.raw, draft.schema)
        if values is not None:
            rows[draft.kind].cells["trial"].caption(
                f"{plural(len(values), 'trial')} found"
            )
            present[_TRIAL_COUNT_NAMES[draft.kind]] = values
    # Only a real problem gets a box, and it renders with the other blockers:
    # directly above **Add dataset**.
    if len(present) > 1 and not set.intersection(*present.values()):
        counts_str = ", ".join(f"{k}: **{len(v):,}**" for k, v in present.items())
        return (
            f"{ICONS['warning']} No trial ids are shared across tables "
            f"({counts_str}). Check that each table's **Trial ID** is the "
            "column that names the same trials."
        )
    return None


@st.cache_data(show_spinner="Counting…")
def _distinct_id_count_cached(
    _raw: pd.DataFrame,
    _mapping: str | list[str],
    fingerprint: FrameKey,  # noqa: ARG001 — the cache key
    key: tuple[Any, ...],  # noqa: ARG001 — the cache key
) -> int:
    return int(trial_id_series(_raw, _mapping).nunique())


def _distinct_id_count(
    raw: pd.DataFrame | None, mapping: str | list[str] | None
) -> int | None:
    """Distinct values of a single-column or composite identifier mapping."""
    if raw is None or getattr(raw, "empty", True) or not mapping:
        return None
    cols = trial_mapping_columns(mapping)
    if not cols or not all(c in raw.columns for c in cols):
        return None
    return _distinct_id_count_cached(
        raw, mapping, frame_fingerprint(raw), _mapping_key(mapping)
    )


def _wizard_participant_text_step(
    field_key: str,
    label: str,
    noun: str,
    help_text: str,
    *,
    core: list[TableDraft],
    rows: dict[TableKind, _TableRows],
) -> None:
    """Optional participant- or text-identifier step: one picker per table,
    then a distinct-value count captioned under **each** table's own picker —
    every present table gets one, the same per-table shape `_wizard_trial_step`
    uses. Writes each draft's schema in place."""
    default = core[0].proposal.get(field_key)
    default_cols = [default] if default in _common_columns(core) else []
    _render_identity_field(
        field_key, label, help_text, core=core, rows=rows, default_cols=default_cols
    )
    for draft in core:
        n = _distinct_id_count(draft.raw, draft.schema.get(field_key))
        if n is not None:
            # Under the picker that produced it, as small text
            # rather than a banner.
            rows[draft.kind].cells[field_key].caption(f"{plural(n, noun)} found")


def _clean_multiselect_state(key: str, valid: Iterable[Any]) -> None:
    """Drop session values for a multiselect that aren't valid options (e.g. a
    restored config from different data), so Streamlit doesn't raise on render."""
    stored = st.session_state.get(key)
    if isinstance(stored, (list, tuple)):
        valid_set = set(valid)
        cleaned = [v for v in stored if v in valid_set]
        if len(cleaned) != len(stored):
            st.session_state[key] = cleaned


def wide_frame_warning(n_extra_fields: int, n_rows: int) -> str | None:
    """Warning for selections large enough to affect rerun latency."""
    if n_extra_fields < 50 and n_extra_fields * max(n_rows, 0) < 5_000_000:
        return None
    return (
        f"Keeping {n_extra_fields} additional fields across up to {n_rows:,} rows "
        "can slow the app noticeably. Keep only the measures and metadata you "
        "plan to use."
    )


def _row_body(host: DeltaGenerator) -> DeltaGenerator:
    """Indent to where the field-mapping pickers start (`MAP_ROW_W`'s name
    column), for a row that has no name of its own — the "Extra fields to
    keep" picker and the "Merge character boxes" toggle both describe the
    table above them rather than naming a new one, so they line up under the
    pickers rather than under the row-name label."""
    _, body = host.columns([MAP_ROW_W[0], 1 - MAP_ROW_W[0]], gap="small")
    return body


class _KeepOptions(NamedTuple):
    """A table's "fields to keep" picker: its options, their labels, the
    pre-kept ones, and the trial-level conditions' canonical names."""

    opts: list[Any]
    labels: dict[str, Any]
    default: list[Any]
    meta_dest_by_source: dict[str, Any]


def _keep_options(
    detected: list[Any],
    unclaimed: list[Any],
    *,
    mapped: set[Any],
    sample: pd.DataFrame,
) -> _KeepOptions:
    """The keep picker's options: the detected optional fields, then the
    unclaimed columns, with which of them start kept."""
    opts: list[Any] = []
    labels: dict[str, Any] = {}
    default: list[Any] = []
    meta_dest_by_source: dict[str, Any] = {}
    for d in detected:
        src = d["source"]
        opts.append(src)
        # The field's own name, as the file spells it (`Reduced_POS`, not the
        # canonical `reduced_pos`) — nothing is normalized yet. No category
        # badge: each table's picker is its own.
        labels[src] = src
        # Trial-level conditions and linguistic features are pre-kept. Not the
        # leftover measures: the ones the app uses are mapped on the *Reading
        # measures* lines above, and pre-keeping the rest (last-run dwell,
        # trial dwell/count, …) would only widen every table by default.
        # The eye is pre-kept too: without it, a recording of both eyes would
        # read as one scanpath, with nothing to choose an eye by. So are the
        # blink columns, which *Near a blink* works from, and the study's own
        # corrections, which decide a fixation's line.
        if (
            d["category"] in ("meta", "linguistic")
            or d["dest"] in {"eye", "is_fixation_adjusted", *BLINK_COLUMNS}
        ) and src not in mapped:
            default.append(src)
        if d["category"] == "meta":
            meta_dest_by_source[src] = d["dest"]
    for col in unclaimed:
        opts.append(col)
        labels.setdefault(col, col)
        if col in sample.columns and looks_like_condition(sample[col]):
            default.append(col)
    return _KeepOptions(opts, labels, default, meta_dest_by_source)


def _wizard_table_keep_picker(
    host: DeltaGenerator, draft: TableDraft
) -> tuple[set[Any], list[Any]]:
    """One table's "fields to keep" decision — directly under that table's own
    mapping. Everything not mapped above and not kept here is dropped at
    normalization; everything kept becomes available to filter trials by, sort
    by, color by, or show as an info chip later — one decision for all of
    them.

    Returns ``(kept_source_columns, meta_dest_fields)``: the first feeds
    ``compute_keep_columns(keep_columns=…)`` for this table; the second is
    this table's contribution to the cross-table trial-filter condition list
    (a source column detected as a trial-level "meta" condition, e.g.
    Hunting/Gathering or difficulty — kept by default).
    """
    if not draft.present:
        return set(), []
    raw, schema, spec = draft.raw, draft.schema, draft.spec
    prefix = spec.prefix
    # Categorize against the file's HEADER, not the frame — the frame
    # holds only the columns the plan parsed, and the whole job of the picker
    # below is to offer the ones it didn't. Naming one here adds it to the
    # plan, and the file is read again under it.
    header = uploads.uploaded_header(prefix)
    source = pd.DataFrame(columns=header) if header else raw
    cats = _c_categorize_columns(
        source,
        schema,
        spec.optional_fields,
        frame_fingerprint(source),
        (prefix, _schema_key(schema)),
    )
    detected = cats["detected_optional"]
    unclaimed = cats["unclaimed"]
    if not detected and not unclaimed:
        return set(), []
    host = _row_body(host)
    # A column already mapped (TRIAL_INDEX as the Trial ID) is never
    # pre-kept, and an unmapped one that reads as a condition or an item id is.
    mapped = set(cats["mapped"])
    sample = uploads.upload_sample(prefix, spec.read_kind)
    if sample.empty:
        sample = raw
    opts, labels, default, meta_dest_by_source = _keep_options(
        detected, unclaimed, mapped=mapped, sample=sample
    )

    key = f"wizard_keep_{prefix}"
    if key not in st.session_state:
        st.session_state[key] = list(default)
    # A currently mapped field can become an extra again when its mapping is cleared.
    _clean_multiselect_state(key, list(source.columns))

    row_label(
        host,
        f"Extra fields to keep — {spec.label}",
        "Columns not used in the mapping above. Keep the ones you want to "
        "filter trials by, sort by, color by or show in the trial summary. "
        "Columns left out are dropped when the dataset is added.",
    )
    # No bulk-select buttons: Streamlit puts "Select all" inside the dropdown
    # itself (`select_all`, on by default under 1000 options) and draws a ✕ to
    # clear, so the picker gets the whole row.
    # `wrap=True` — directly in a column, Streamlit keeps the chips on one row
    # that scrolls sideways, which hides most of a long default.
    chosen = set(
        mapping_editor(prefix).draw(
            host.multiselect,
            f"Extra fields to keep — {spec.label}",
            vocabulary=tuple(opts),
            options=opts,
            format_func=lambda s: labels.get(s, s),
            key=key,
            label_visibility="collapsed",
            wrap=True,
        )
    )
    warning = wide_frame_warning(len(chosen), len(raw))
    if warning:
        host.warning(warning)
    meta_fields = [meta_dest_by_source[s] for s in chosen if s in meta_dest_by_source]
    return chosen, meta_fields


#: Part 2 opens on **Start from**: an empty form, a dataset already added
#: (its mapping, kept fields, column derivation and recording setup, copied —
#: no file needed), or from a setup file saved with ⬇️ Download setup file.
_START_FROM_KEY = "wizard_start_from"
_START_SCRATCH = "An empty form"
_START_DATASET = "A dataset you added"
_START_FILE = "A setup file"
_COPY_FROM_KEY = "wizard_copy_from"
#: What the screen held before a setup was applied: ``{key: (present, value)}``,
#: which Undo — or going back to *An empty form* — puts back.
_RESTORE_UNDO_KEY = "_wizard_restore_undo"
#: A finished upload's own wizard choices that its stored entry keeps nowhere
#: else — the column derivation and the kept fields — so *A dataset you added*
#: can copy them too.
WIZARD_CHOICES_FIELD = "wizard_choices"


def _mapping_keys_from_schemas(schemas: dict[str, Any]) -> dict[str, Any]:
    """A stored dataset's mapping (`source_recipe`'s schemas, in its files' own
    column names) as the add screen's ``col_map_*`` widget values."""
    keys: dict[str, Any] = {}
    for kind, spec in _TABLES.items():
        schema, prefix = (schemas or {}).get(kind.value), spec.prefix
        if not isinstance(schema, dict):
            continue
        for field, value in mapping_choices(kind, schema, wizard=True).items():
            keys[f"{prefix}_{field}"] = value
    return keys


def _dataset_setup_config(name: str) -> dict[str, Any] | None:
    """``name``'s setup in a setup file's shape: its mapping as it stands now
    (✏️ Edit dataset keeps `source_recipe` current), its recording setup, and
    the derivation and kept fields it was added with."""
    entry = (st.session_state.get("_datasets") or {}).get(name)
    if not isinstance(entry, dict):
        return None
    choices = entry.get(WIZARD_CHOICES_FIELD)
    choices = choices if isinstance(choices, dict) else {}
    setup = entry.get("setup")
    recipe = stored_source_recipe(entry)
    return {
        "data_source": dataset_registry.dataset_display_name(name),
        # An older stored upload with no `source_recipe` gets one rebuilt
        # from its stored mapping (`column_names.stored_source_recipe`).
        "column_mapping": _mapping_keys_from_schemas(recipe.get("schemas") or {}),
        "experimental_setup": setup if isinstance(setup, dict) else None,
        "filename_derive": choices.get("filename_derive"),
        "keep_and_filter": choices.get("keep_and_filter"),
        "steps": list(recipe.get("steps") or []),
    }


_SETUP_CONFIG_SECTIONS = (
    "column_mapping",
    "experimental_setup",
    "filename_derive",
    "keep_and_filter",
    "canvas_px",
)


def _restored_derive_widgets(derive: dict[str, Any]) -> dict[str, Any]:
    """Rebuild the editable lines. Older files saved only the first line's controls."""
    saved = derive.get("widgets") or {}
    applied = derive.get("applied")
    lines = applied if isinstance(applied, list) else []
    saved_count = saved.get(_FILENAME_DERIVE_LINE_COUNT_KEY)
    count = (
        max(1, min(saved_count, max(len(saved), len(lines))))
        if type(saved_count) is int
        else max(1, len(lines))
    )
    enabled = saved.get("wizard_filename_split")
    draft = {
        "wizard_filename_split": bool(lines) if enabled is None else enabled,
        _FILENAME_DERIVE_LINE_COUNT_KEY: count,
    }
    fields = ("table", "column", "mode", "delimiter", "pattern", "lower")
    for index in range(count):
        line = (
            lines[index]
            if index < len(lines) and isinstance(lines[index], dict)
            else {}
        )
        for key, field in zip(_derive_line_keys(index), fields, strict=True):
            value = saved.get(key)
            draft[key] = line.get(field) if value is None else value
    return draft


def _clean_setup_config(config: dict[str, Any]) -> dict[str, Any]:
    """``config`` with every section that is not a table of values dropped, so
    a hand-edited or foreign file's bad section is skipped, not a crash."""
    clean = dict(config)
    for section in _SETUP_CONFIG_SECTIONS:
        if section in clean and not isinstance(clean[section], dict):
            clean.pop(section)
    if "steps" in clean and not isinstance(clean["steps"], list):
        clean.pop("steps")
    for section, field in (
        ("keep_and_filter", "wizard_keep_by_table"),
        ("filename_derive", "widgets"),
    ):
        part = clean.get(section)
        if isinstance(part, dict) and not isinstance(part.get(field), dict | None):
            clean[section] = {k: v for k, v in part.items() if k != field}
    derive = clean.get("filename_derive") or {}
    if "widgets" in derive or derive.get("applied"):
        clean["filename_derive"] = {
            **derive,
            "widgets": _restored_derive_widgets(derive),
        }
    return clean


def _setup_config_writes(config: dict[str, Any]) -> set[Any]:
    """Every session key :func:`_apply_setup_config` may write for ``config`` —
    what Undo has to be able to put back."""
    keys: set[Any] = set()
    if "experimental_setup" in config:
        keys.update(
            {
                "_wizard_restored_setup",
                "_wizard_setup_restored_applied",
                "_wizard_setup_recall",
                *_SETUP_RESTORE_WRITES,
            }
        )
    if "filename_derive" in config:
        keys.add(_FILENAME_DERIVE_APPLIED_KEY)
    keys.update(
        MappingDocument.read(config.get("column_mapping") or {}).keys_for_setup(
            clear=True
        )
    )
    widgets = (config.get("filename_derive") or {}).get("widgets")
    if isinstance(widgets, dict):
        keys.update(widgets)
    if "steps" in config:
        keys.add("wizard_aggregate_char_boxes")
    by_table = (config.get("keep_and_filter") or {}).get("wizard_keep_by_table")
    keys.update(f"wizard_keep_{prefix}" for prefix in by_table or {})
    return keys


def _applied_summary(config: dict[str, Any]) -> str:
    """What a setup filled in, in a phrase — for the line under *Start from*."""
    mapping = config.get("column_mapping") or {}
    tables = [
        _TABLES[kind].label
        for kind in _SCREEN_ORDER
        if any(
            key.startswith(f"{_TABLES[kind].prefix}_")
            and not key.endswith(("_header", "_upload", "_cell_confirm"))
            and value not in (None, "", [])
            for key, value in mapping.items()
        )
    ]
    parts = [f"column mapping ({', '.join(tables)})"] if tables else []
    by_table = (config.get("keep_and_filter") or {}).get("wizard_keep_by_table") or {}
    kept = sum(len(cols) for cols in by_table.values() if isinstance(cols, list))
    if kept:
        parts.append(plural(kept, "kept field"))
    applied = (config.get("filename_derive") or {}).get("applied")
    if isinstance(applied, list) and applied:
        parts.append(plural(len(applied), "column derivation"))
    if "aggregate_char_boxes" in (config.get("steps") or ()):
        parts.append("character-box merge")
    if isinstance(config.get("experimental_setup"), dict):
        parts.append("recording setup")
    return ", ".join(parts) if parts else "nothing this screen uses"


def _apply_filename_derive_section(fd: dict[str, Any]) -> None:
    """A setup's column derivation: the applied lines and the widgets' values."""
    if isinstance(fd.get("applied"), list):
        st.session_state[_FILENAME_DERIVE_APPLIED_KEY] = fd["applied"]
    widgets = fd.get("widgets")
    if isinstance(widgets, dict):
        for key, value in widgets.items():
            discard_editor_value(key)
            if value is not None:
                st.session_state[key] = value


def _apply_keep_section(kf: dict[str, Any]) -> None:
    """A setup's kept fields, as each table's keep picker value."""
    # The per-table picks are the source of truth.
    by_table = kf.get("wizard_keep_by_table")
    if isinstance(by_table, dict):
        for prefix, cols in by_table.items():
            if isinstance(cols, list):
                st.session_state[f"wizard_keep_{prefix}"] = list(cols)


def _apply_experimental_setup_section(config: dict[str, Any]) -> None:
    """A setup's recording setup, held for Recording setup to pre-answer."""
    # A plot config keeps the canvas in a sibling `canvas_px` section; merge
    # it in, or `_restored_setup_snapshot` would fall back to the class
    # default and pre-answer the screen with a monitor nobody measured.
    restored = dict(config["experimental_setup"])
    canvas = config.get("canvas_px")
    if isinstance(canvas, dict):
        for key, src in (("canvas_width", "width"), ("canvas_height", "height")):
            if canvas.get(src) is not None:
                restored.setdefault(key, canvas[src])
    st.session_state["_wizard_restored_setup"] = restored
    st.session_state.pop("_wizard_setup_restored_applied", None)


def _apply_setup_config(config: dict[str, Any], *, source: str, kind: str) -> None:
    """Fill the add screen in from a setup (``kind`` "file" or "dataset").

    Runs before the mapping widgets are drawn — from a button's callback, or
    from the file reader at the top of part 2 — so writing their keys is safe,
    and it overwrites: those widgets already exist from earlier runs, so
    ``setdefault`` would silently do nothing. What the keys held first is kept
    for Undo, once: applying a second setup still undoes to the screen before
    the first.
    """
    config = _clean_setup_config(config)
    held = dict(st.session_state.get(_RESTORE_UNDO_KEY) or {})
    for key in _setup_config_writes(config):
        if key not in held:
            held[key] = (key in st.session_state, st.session_state.get(key))
    st.session_state[_RESTORE_UNDO_KEY] = held
    seed_column_mapping(
        config.get("column_mapping"),
        overwrite=True,
        for_add=True,
        dataset=WIZARD_MAPPING_DATASET,
    )
    # Filename/column-derive settings + keep/filter-field choices. Both
    # sections are optional (older files lack them).
    if isinstance(config.get("filename_derive"), dict):
        _apply_filename_derive_section(config["filename_derive"])
    if isinstance(config.get("keep_and_filter"), dict):
        _apply_keep_section(config["keep_and_filter"])
    # The steps run on the uploaded tables (a list, possibly empty). A file
    # without the section predates it and leaves the switch as it is.
    if isinstance(config.get("steps"), list):
        st.session_state["wizard_aggregate_char_boxes"] = (
            "aggregate_char_boxes" in config["steps"]
        )
    setup_source = (st.session_state.get("_wizard_restored_meta") or {}).get(
        "setup_source"
    )
    if isinstance(config.get("experimental_setup"), dict):
        _apply_experimental_setup_section(config)
        setup_source = config.get("data_source") or source
    st.session_state["_wizard_restored_meta"] = {
        "column_mapping": config.get("column_mapping") or {},
        "data_source": config.get("data_source") or source,
        "setup_source": setup_source,
        "exported_at": config.get("exported_at"),
        "kind": kind,
        "applied": _applied_summary(config),
    }


def _undo_setup_restore() -> None:
    """Put the screen back as it was before a setup was applied."""
    for key, (present, value) in (
        st.session_state.pop(_RESTORE_UNDO_KEY, None) or {}
    ).items():
        if present:
            st.session_state[key] = value
        else:
            st.session_state.pop(key, None)
    st.session_state.pop("_wizard_restored_meta", None)
    st.session_state.pop("_wizard_config_last", None)


def _undo_and_start_from_scratch() -> None:
    """The applied line's Undo: the setup goes, and *Start from* goes back to
    *An empty form* with it."""
    _undo_setup_restore()
    st.session_state[_START_FROM_KEY] = _START_SCRATCH


def _start_from_changed() -> None:
    """Choosing *An empty form* after a setup was applied undoes it — that is
    what starting from an empty form means."""
    if st.session_state.get(_START_FROM_KEY) == _START_SCRATCH:
        _undo_setup_restore()


def _copy_dataset_setup(*, mapping_only: bool = False) -> None:
    """Copy the chosen dataset's mapping or its entire setup onto this screen."""
    name = st.session_state.get(_COPY_FROM_KEY)
    config = _dataset_setup_config(name) if name else None
    if name and config is not None:
        if mapping_only:
            config = {"column_mapping": config["column_mapping"]}
        _apply_setup_config(
            config, source=dataset_registry.dataset_display_name(name), kind="dataset"
        )


def _wizard_restore_config(host: DeltaGenerator) -> None:
    """*Start from → A setup file*: read the file once per upload and apply it
    (:func:`_apply_setup_config`), then rerun so the mapping widgets show it."""
    uploaded = host.file_uploader(
        "Setup file",
        type=["json"],
        key="wizard_config_restore",
        help="A file saved earlier with ⬇️ Download setup file, at the bottom of "
        "this screen.",
        label_visibility="collapsed",
        max_upload_size=upload_limit_mb(),
    )
    if uploaded is None:
        # Cleared: forget the last file, so choosing it again re-applies it.
        st.session_state.pop("_wizard_config_last", None)
        return
    # Once per upload, not per name + size — a revised file of the same length
    # is a different file (`upload_identity`).
    signature = upload_identity(uploaded)
    if st.session_state.get("_wizard_config_last") == signature:
        return
    st.session_state["_wizard_config_last"] = signature
    try:
        config = json.loads(uploaded.getvalue())
    except (ValueError, UnicodeDecodeError):
        host.warning(
            "This file could not be read as a setup file. Choose a JSON file saved "
            "with Download setup file."
        )
        return
    _setup_sections = (
        "data_source",
        "column_mapping",
        "experimental_setup",
        "filename_derive",
        "keep_and_filter",
        "steps",
    )
    if not isinstance(config, dict) or not any(k in config for k in _setup_sections):
        # An unrelated JSON must not report "Restored" with nothing restored.
        host.warning(
            "No saved setup was found in this file. Choose a file saved with Download"
            " setup file."
        )
        return
    _apply_setup_config(config, source=uploaded.name, kind="file")
    st.rerun()


def _render_start_from(host: DeltaGenerator) -> None:
    """Part 2's first line: start from an empty form, or from a setup that
    exists."""
    added = mapping_sources()
    options = [_START_SCRATCH, *([_START_DATASET] if added else []), _START_FILE]
    if st.session_state.get(_START_FROM_KEY) not in options:
        st.session_state[_START_FROM_KEY] = _START_SCRATCH
    row = host.container(
        key="wiz_start_from",
        horizontal=True,
        vertical_alignment="center",
        gap="small",
    )
    tip = tooltip(
        "Start from",
        "Copy a dataset's column mapping or its full setup, or load a saved "
        "setup file. You can edit the result or choose Undo.",
    )
    row.markdown(
        f'<span class="sps-fhelp" data-tip="{tip}" aria-label="{tip}">'
        '<span class="sps-flabel sps-flabel-help">Start from</span></span>',
        unsafe_allow_html=True,
        width="content",
    )
    choice = row.segmented_control(
        "Start from",
        options,
        key=_START_FROM_KEY,
        required=True,
        label_visibility="collapsed",
        on_change=_start_from_changed,
    )
    if choice == _START_DATASET:
        render_mapping_copy(
            row,
            added,
            prefix="wizard",
            on_copy=partial(_copy_dataset_setup, mapping_only=True),
        )
        row.button(
            "Copy its setup",
            key="wizard_copy_setup",
            on_click=_copy_dataset_setup,
            help="Copies its column mapping, kept fields, column derivation, "
            "character-box merge and recording setup to this screen. You still "
            "upload your files below.",
        )
    elif choice == _START_FILE:
        box = host.container(key="wiz_start_from_file")
        box.caption(
            f"A file saved earlier with **{ICONS['download']} Download setup "
            "file**, at the bottom of this screen."
        )
        _wizard_restore_config(box)
    _render_restored_config_caption(host)


def _render_restored_config_caption(host: DeltaGenerator) -> None:
    """Under *Start from*: what was applied, from where, with Undo."""
    meta = st.session_state.get("_wizard_restored_meta")
    if not meta:
        return
    source = meta.get("data_source")
    exported = meta.get("exported_at")
    bits = []
    if source:
        bits.append(f"from **{md_literal(source)}**")
    if exported:
        try:
            from datetime import datetime

            bits.append(f"saved {datetime.fromisoformat(exported):%Y-%m-%d %H:%M}")
        except (ValueError, TypeError):
            bits.append(f"saved {exported}")
    verb = "Copied" if meta.get("kind") == "dataset" else "Restored"
    detail = " · ".join(bits) if bits else "from a saved file"
    line = host.container(
        key="wiz_start_from_applied",
        horizontal=True,
        vertical_alignment="center",
        gap="small",
    )
    line.caption(
        f"{ICONS['success']} {verb} {detail}: {meta.get('applied') or 'the setup'}. "
        "Check it below.",
        width="content",
    )
    if st.session_state.get(_RESTORE_UNDO_KEY):
        line.button(
            "Undo",
            key="wizard_restore_undo",
            icon=ICONS["undo"],
            on_click=_undo_and_start_from_scratch,
            help="Put this screen back as it was before.",
        )


def _filename_derive_section() -> dict[str, Any] | None:
    """The ``filename_derive`` section for a saved config: the
    committed derivation (``_FILENAME_DERIVE_APPLIED_KEY``) plus the live
    widget values needed to redisplay the control on restore. ``None`` when
    nothing has been applied — an absent section is the honest "not used".

    Keep every line alongside the applied recipe so the restored editor can show it.
    """
    applied = st.session_state.get(_FILENAME_DERIVE_APPLIED_KEY)
    if not applied:
        return None
    count = st.session_state.get(_FILENAME_DERIVE_LINE_COUNT_KEY, 1)
    widgets = {
        key: st.session_state[key]
        for key in _derive_widget_keys(count)
        if key in st.session_state
    }
    widgets[_FILENAME_DERIVE_LINE_COUNT_KEY] = count
    return {"applied": applied, "widgets": widgets}


def _keep_and_filter_section() -> dict[str, Any] | None:
    """The ``keep_and_filter`` section for a saved config. ``None`` when nothing
    was touched.

    ``wizard_keep_by_table`` carries the per-table picks (one multiselect per
    table, ``wizard_keep_<prefix>``). Restoring them restores the trial filters
    too: the wizard derives those from the kept condition columns each time it
    draws. ``wizard_keep_extra`` is every kept field in one list, which an
    analysis result's recipe records. The section is optional and read
    defensively, so it needs no schema version.
    """
    by_table = {
        # Raw gaze has its own keep-picker too.
        prefix: list(st.session_state[key])
        for prefix in _WIZARD_MAPPING_PREFIXES
        if (key := f"wizard_keep_{prefix}") in st.session_state
    }
    if not by_table:
        return None
    return {
        "wizard_keep_by_table": by_table,
        "wizard_keep_extra": sorted({c for cols in by_table.values() for c in cols})
        or None,
    }


def _collect_column_mapping() -> dict[str, Any]:
    """The Add draft as setup fields, without headers, uploads or confirmation buttons."""
    return MappingDocument.read(st.session_state).keys_for_setup()


def _wizard_setup_config() -> dict[str, Any]:
    """The current wizard setup as a JSON-able dict: the column mapping plus
    provenance, in the schema the restore step (``_wizard_restore_config``) reads
    back. Lets a user save their mapping and re-apply it to similar data later."""
    from datetime import datetime

    from scanpath_studio import __version__

    # This setup file can be loaded through 🔗 Share → Settings file's uploader
    # too (which applies its setup, not its mapping), so it is a settings file
    # and carries that format's header.
    return envelope(
        SETTINGS_FILE,
        {
            "exported_at": datetime.now().isoformat(timespec="seconds"),
            "data_source": (st.session_state.get("wizard_dataset_name") or "").strip()
            or None,
            "column_mapping": _collect_column_mapping(),
            # The recording setup + its provenance, so a
            # re-applied setup file carries "the monitor was assumed" rather than
            # quietly re-deriving a number the recipient would read as measured.
            "experimental_setup": current_setup_section(),
            "filename_derive": _filename_derive_section(),
            "keep_and_filter": _keep_and_filter_section(),
            # What runs on the uploaded tables before they are mapped, in
            # `source_recipe["steps"]`'s codes.
            "steps": (
                ["aggregate_char_boxes"]
                if st.session_state.get("wizard_aggregate_char_boxes")
                else []
            ),
        },
        app=__version__,
    )


def current_setup_section() -> dict[str, Any] | None:
    """The ``experimental_setup`` section for a saved config, or ``None``.

    Shared by ``_wizard_setup_config`` and ``tabs._build_studio_config`` so both
    writers emit the same shape. Returns ``None`` when the wizard has not
    resolved a snapshot yet — an absent section reads as "unknown", which is
    what it is; an all-defaults one would read as an answer.
    """
    payload = st.session_state.get("_wizard_setup_snapshot")
    return dict(payload) if isinstance(payload, dict) else None


def _render_setup_download(host: DeltaGenerator) -> None:
    """Export the current column mapping as a JSON setup file, so it can be
    re-applied later via the wizard's *Start from → A setup file*. Rendered
    beside the **Add dataset** button."""
    host.download_button(
        # Short enough to sit on ONE line at the footer's button width — a
        # longer label wraps to two, making the pair unequal in height. What it
        # saves and how to load it back is on the tooltip.
        f"{ICONS['download']} Download setup file",
        data=json.dumps(_wizard_setup_config(), indent=2),
        file_name="scanpath_studio_setup.json",
        mime="application/json",
        key="wizard_setup_download",
        width="stretch",
        help="Save this column mapping and recording setup to reuse on similar "
        "data. Load it with *Start from → A setup file* at the top of part 2.",
    )


#: The wizard's footer row: the two things you do with a finished setup, side
#: by side at the same narrow width, with the rest of the line left empty — so
#: it reads as "two buttons".
FOOTER_ROW_W = (1.4, 1.4, 8.0)


#: Set by ✅ Add dataset's click; the add itself runs in `_wizard_footer`.
_WIZARD_ADD_KEY = "_wizard_add_requested"


def _request_wizard_add() -> None:
    """✅ Add dataset's ``on_click``. A callback runs before the page is drawn,
    while ``_wizard_finalize_payload`` is still the previous run's, so a field
    changed in the same message as the click would be lost. The request waits
    in session state instead, past any rerun an uploader causes, for the
    footer of the next run that draws the whole wizard. A click that lands
    after the wizard closed (a second click while the first add reloads)
    records nothing."""
    if not st.session_state.get("setup_complete", False):
        st.session_state[_WIZARD_ADD_KEY] = True


def _wizard_footer(
    host: DeltaGenerator,
    *,
    disabled: bool,
    help_text: str,
    on_add: Callable[[], None] | None = None,
    setup_file: bool = True,
) -> None:
    """⬇️ Download setup file · ✅ Add dataset, one line, matched widths.

    ✅ Add dataset's click is carried out here, by this run's ``on_add``:
    the add itself, or marking the empty required fields. It runs once this
    run has assembled the payload from every field on the page, and not at
    all if the button is disabled now.

    ``setup_file=False`` leaves the download out, for the MultiplEYE format:
    its tables are read the way the corpus lays them out, so there is no
    mapping of the user's files to save.

    One place for all three endings — blocked on required fields, blocked on a
    mapping the pipeline rejected, and finished — which is what keeps them the
    same size and the same colour. ✅ Add dataset is `primary` on every path:
    it is the page's one commit.

    The row is keyed so `styles.py` can widen the two button columns (and
    shrink the empty `_rest` one) on a narrow screen — `FOOTER_ROW_W`'s
    compact desktop width leaves each button too few pixels there, and the
    labels wrap to two lines.

    It has a real `st.divider()` above — heavier and more spaced
    (`WIZARD_FOOTER_DIVIDER_GAP`) than the mapping blocks' own hairline
    (`.sps-wiz-blockgap`) on purpose: this is the one commit for the *whole*
    wizard, not the end of the last part, and it should read as a clear break
    rather than one more row under it.
    """
    if st.session_state.pop(_WIZARD_ADD_KEY, False) and on_add and not disabled:
        on_add()
        st.rerun()
    host.divider(gap=WIZARD_FOOTER_DIVIDER_GAP)
    row = host.container(key="wizard_footer_row")
    save_col, add_col, _rest = row.columns(
        FOOTER_ROW_W, gap="small", vertical_alignment="center"
    )
    if setup_file:
        _render_setup_download(save_col)
    else:
        add_col = save_col
    add_col.button(
        f"{ICONS['confirm']} Add dataset",
        type="primary",
        key="wizard_finalize",
        disabled=disabled,
        on_click=_request_wizard_add,
        width="stretch",
        help=help_text,
    )


def _still_needed(host: DeltaGenerator, needed: str | None) -> None:
    """Name what still blocks ✅ Add dataset, in a quiet line under the footer,
    so it is known before the click."""
    if needed:
        host.caption(f"{ICONS['warning']} Still needed: {needed}")


# -----------------------------------------------------------------------------
# Part 3 · Recording setup
#
# Each group answers *how do you know?*, and every answer is recorded as a
# `Provenance` that travels with the dataset, so a reader downstream can tell a
# measured screen from an assumed one. It comes after the upload, so the screen
# can be estimated from the data. Each line starts on the answer that invents
# nothing (the screen estimated from the data, the physical size off, the text
# fitted to its boxes), says how it is known beside the value, and asks for the
# real value while it is an estimate or a default — but never holds up Add
# dataset. None of those starting answers is a silent default: an estimate is
# labelled one, and *off* hides what it cannot derive.
# -----------------------------------------------------------------------------

_SETUP_MODE_KEYS = {g: f"wizard_setup_{g}_mode" for g in SETUP_GROUPS}
#: The *Colors* line's answer and its two colors.
_SETUP_COLOR_KEYS = (
    "wizard_setup_colors_mode",
    "wizard_setup_text_color",
    "wizard_setup_background_color",
)
_SETUP_NUMBER_KEYS = {
    "screen": ("wizard_setup_screen_w", "wizard_setup_screen_h"),
    "geometry": ("wizard_setup_monitor_mm",),
    "text": (
        "wizard_setup_line_spacing",
        "wizard_setup_font_px",
        "wizard_setup_font_pt",
        "wizard_setup_font_unit",
    ),
}
#: The keys a restored setup's recording setup may write (`_apply_restored_setup`)
#: — what *Start from*'s Undo has to put back.
_SETUP_RESTORE_WRITES = (
    *_SETUP_MODE_KEYS.values(),
    *(key for group in _SETUP_NUMBER_KEYS.values() for key in group),
    "_wizard_setup_auto",
    "wizard_setup_font_mode",
    "wizard_setup_font_name",
    "wizard_setup_font_other",
    *_SETUP_COLOR_KEYS,
)

_SCREEN_KNOW = "I know the resolution"
_SCREEN_ESTIMATE = "Estimate from my data"
_SCREEN_DEFAULT = (
    f"Use a common default ({DEFAULT_FIGURE_SIZE[0]}×{DEFAULT_FIGURE_SIZE[1]})"
)

_GEOM_KNOW = "I know them"
# The stored answers keep their long wording: setup files name them.
# What the buttons say is `_SETUP_CHOICE_LABELS`.
_GEOM_DEFAULT = "Use typical lab values (screen 597 mm wide, viewed from 800 mm)"
_GEOM_SKIP = "Skip — I don't need visual-angle units"

_TEXT_BOXES = "Scale to the word boxes"
_TEXT_FONT = "I know the font size"
_TEXT_DEFAULT = "Use a default (16 px)"

# The fourth question: which typeface the text was shown in. Not a provenance
# group and not required — "I don't know" is a fine answer (a generic
# monospace), so it starts there and never holds up *Add dataset*.
_FONT_KNOW = "I know the font"
_FONT_UNKNOWN = "I don't know (generic monospace)"
#: The fonts offered under *I know the font* — 📄 Stimulus → Text's list
#: (`experimental_setup.FONT_CHOICES`), less the generic font, which is this
#: line's *Not sure*.
_KNOWN_FONT_CHOICES = [c for c in FONT_CHOICES if c != GENERIC_FONT]


# The fifth, on the font's terms: the colors of the text and its background.
_COLORS_KNOW = "I know the colors"
_COLORS_UNKNOWN = "I don't know (black on white)"


_SETUP_PROVENANCE = {
    _SCREEN_KNOW: Provenance.MEASURED,
    _SCREEN_ESTIMATE: Provenance.ESTIMATED,
    _SCREEN_DEFAULT: Provenance.ASSUMED,
    _GEOM_KNOW: Provenance.MEASURED,
    _GEOM_DEFAULT: Provenance.ASSUMED,
    _GEOM_SKIP: Provenance.SKIPPED,
    _TEXT_BOXES: Provenance.MEASURED,
    _TEXT_FONT: Provenance.MEASURED,
    _TEXT_DEFAULT: Provenance.ASSUMED,
}


def _recalled(field: str, fallback: _T) -> _T:
    """A value remembered from the previous dataset set up this session.

    Answers are recalled across datasets as *pre-filled values with
    the radio reset* — fast for a second export from the same lab, but the user
    still has to assert that the setup applies to this dataset too.
    """
    recall = st.session_state.get("_wizard_setup_recall") or {}
    return cast("_T", recall.get(field, fallback))


def _remember_setup(values: dict[str, Any]) -> None:
    """Stash this dataset's answers as pre-fill for the next one (values only)."""
    recall = dict(st.session_state.get("_wizard_setup_recall") or {})
    recall.update(values)
    st.session_state["_wizard_setup_recall"] = recall


#: How each answer reads as a button. The keys are the answers' stored values
#: (`_SETUP_PROVENANCE` reads them, and restored setups name them).
_SETUP_CHOICE_LABELS = {
    _SCREEN_KNOW: "I know it",
    _SCREEN_ESTIMATE: "Estimate from my data",
    _SCREEN_DEFAULT: f"Common {DEFAULT_FIGURE_SIZE[0]}×{DEFAULT_FIGURE_SIZE[1]}",
    _GEOM_KNOW: "I know it",
    _GEOM_DEFAULT: "Typical (597 mm)",
    _GEOM_SKIP: "Off",
    # 📄 Stimulus → Text's checkbox says the same.
    _TEXT_BOXES: "Fit to word boxes",
    _TEXT_FONT: "I know it",
    _TEXT_DEFAULT: "Default 16 px",
    _FONT_KNOW: "I know it",
    _FONT_UNKNOWN: "Not sure",
    _COLORS_KNOW: "I know them",
    _COLORS_UNKNOWN: "Not sure",
}
#: Each line's columns: its name · what will be saved and how it is known · the
#: answers to pick from.
_SETUP_ROW_W = (0.13, 0.47, 0.40)
#: The answers the add screen chose itself, ``{key: value}`` — re-chosen when
#: the data changes under them (a Words table arriving makes *Fit to the word
#: boxes* the answer), and dropped the moment anything else sets the key: the
#: user, or a setup *Start from* applied.
_SETUP_AUTO_KEY = "_wizard_setup_auto"
#: How each provenance is said beside a value, and in what colour: green for
#: what the user or the data said, orange for what the app had to assume.
_SETUP_BADGES: dict[str, tuple[str, Literal["green", "orange", "gray"], str]] = {
    "entered": ("You entered it", "green", "confirm"),
    "data": ("From your data", "green", "confirm"),
    "estimated": ("Estimated (lower bound)", "orange", "warning"),
    "assumed": ("Assumed", "orange", "warning"),
    "off": ("Off", "gray", "info"),
    "generic": ("Not set", "gray", "info"),
}


def _setup_badge(host: DeltaGenerator, kind: str, help_text: str | None = None) -> None:
    text, color, icon = _SETUP_BADGES[kind]
    host.badge(text, color=color, icon=ICONS[icon], help=help_text)


def _setup_row(
    host: DeltaGenerator | ModuleType, label: str, help_text: str
) -> tuple[DeltaGenerator, DeltaGenerator]:
    """One line of the Recording setup: its name, then the value and answer
    columns, returned for the caller to fill."""
    # A module host (``st``) types its widgets as ``Any``.
    label_col, value_col, how_col = cast(
        "list[DeltaGenerator]",
        host.columns(_SETUP_ROW_W, gap="small", vertical_alignment="center"),
    )
    row_label(label_col, label, help_text)
    return value_col, how_col


def _seed_setup_answer(key: str, value: str) -> None:
    """Start an unanswered line on ``value``, and keep it on the default while
    the app is still the one who chose it."""
    auto = dict(st.session_state.get(_SETUP_AUTO_KEY) or {})
    current = st.session_state.get(key)
    if key not in st.session_state or (key in auto and current == auto[key]):
        st.session_state[key] = value
        auto[key] = value
    else:
        auto.pop(key, None)  # someone else's answer now
    st.session_state[_SETUP_AUTO_KEY] = auto


def _setup_choice(
    host: DeltaGenerator, label: str, options: list[Any], key: str, editor: ModelMenu
) -> str | None:
    """A line's answers, as one row of buttons."""
    return editor.draw(
        host.segmented_control,
        label,
        options=options,
        vocabulary=tuple(options),
        key=key,
        required=True,
        format_func=lambda option: _SETUP_CHOICE_LABELS.get(option, option),
        label_visibility="collapsed",
    )


@dataclass(frozen=True, eq=False)
class _SetupForm:
    """What every line of the Recording setup form draws with."""

    host: DeltaGenerator | ModuleType
    editor: ModelMenu
    key_prefix: str
    #: The saved snapshot the ✏️ Edit dataset form starts from, else ``None``.
    initial: SetupSnapshot | None

    def mode_key(self, group: str) -> str:
        """The session key of a line's answer."""
        return f"{self.key_prefix}_setup_{group}_mode"


class _ScreenAnswer(NamedTuple):
    mode: str | None
    width: Any
    height: Any


class _GeometryAnswer(NamedTuple):
    mode: str | None
    monitor_mm: Any
    distance_mm: float


class _TextAnswer(NamedTuple):
    mode: str | None
    scale_to_boxes: bool
    base_font: Any
    line_spacing: Any
    font_family: str


def _seed_setup_modes(form: _SetupForm, *, has_boxes: bool) -> None:
    """Start the screen, geometry and text lines on their answers: the saved
    snapshot's on ✏️ Edit dataset, else the answers that invent nothing."""
    initial = form.initial
    screen_key = form.mode_key("screen")
    geom_key = form.mode_key("geometry")
    text_key = form.mode_key("text")
    if initial is not None:
        # The Data Management editor reuses this exact layout, seeded from the
        # saved snapshot once.
        screen_modes = {
            Provenance.MEASURED: _SCREEN_KNOW,
            Provenance.ESTIMATED: _SCREEN_ESTIMATE,
            Provenance.ASSUMED: _SCREEN_DEFAULT,
        }
        geometry_modes = {
            Provenance.MEASURED: _GEOM_KNOW,
            Provenance.ASSUMED: _GEOM_DEFAULT,
            Provenance.SKIPPED: _GEOM_SKIP,
        }
        text_mode = (
            _TEXT_BOXES
            if initial.scale_text_to_boxes and has_boxes
            else _TEXT_DEFAULT
            if initial.text_provenance is Provenance.ASSUMED
            else _TEXT_FONT
        )
        st.session_state.setdefault(
            screen_key, screen_modes.get(initial.screen_provenance, _SCREEN_KNOW)
        )
        st.session_state.setdefault(
            geom_key, geometry_modes.get(initial.geometry_provenance, _GEOM_DEFAULT)
        )
        st.session_state.setdefault(text_key, text_mode)
    else:
        # The answers that invent nothing. A restored setup has set its own
        # already, and the user's own picks are left alone.
        _seed_setup_answer(screen_key, _SCREEN_ESTIMATE)
        _seed_setup_answer(geom_key, _GEOM_SKIP)
        _seed_setup_answer(text_key, _TEXT_BOXES if has_boxes else _TEXT_DEFAULT)


def _screen_known(
    value_col: DeltaGenerator, form: _SetupForm, size: tuple[Any, Any]
) -> tuple[Any, Any]:
    """*I know the resolution*: the width × height boxes. Returns the size."""
    canvas_w, canvas_h = size
    key_prefix, editor = form.key_prefix, form.editor
    w_col, x_col, h_col, badge_col = value_col.columns(
        [0.3, 0.06, 0.3, 0.34], gap="xsmall", vertical_alignment="center"
    )
    canvas_w = editor.draw(
        w_col.number_input,
        "Width (px)",
        min_value=100,
        max_value=10000,
        value=int(canvas_w),
        key=f"{key_prefix}_setup_screen_w",
        label_visibility="collapsed",
    )
    x_col.markdown("×")
    canvas_h = editor.draw(
        h_col.number_input,
        "Height (px)",
        min_value=100,
        max_value=10000,
        value=int(canvas_h),
        key=f"{key_prefix}_setup_screen_h",
        label_visibility="collapsed",
    )
    _setup_badge(badge_col, "entered")
    return canvas_w, canvas_h


def _screen_estimated(
    value_col: DeltaGenerator,
    form: _SetupForm,
    *,
    measure: Callable[[], tuple[int, int]],
    has_data: bool,
) -> tuple[int, int]:
    """*Estimate from my data*: the estimated size, or the saved one on ✏️ Edit
    dataset with a **Re-estimate** button. Returns the size."""
    key_prefix, initial = form.key_prefix, form.initial
    # On ✏️ Edit dataset, a screen that was *saved* as an estimate
    # keeps the size it was saved with — a ✅ Save changes with nothing
    # touched must not rewrite the canvas of every figure. A fresh estimate
    # is one click away, and is made only then: it can read every row of
    # the files the dataset was added from.
    reestimate_key = f"{key_prefix}_setup_reestimate"
    saved = (
        (int(initial.canvas_width), int(initial.canvas_height))
        if initial is not None and initial.screen_provenance is Provenance.ESTIMATED
        else None
    )
    keep_saved = saved is not None and not st.session_state.get(reestimate_key)
    if keep_saved:
        canvas_w, canvas_h = saved
    else:
        canvas_w, canvas_h = measure()
    line = value_col.container(
        horizontal=True, vertical_alignment="center", gap="small"
    )
    if not has_data:
        line.caption(
            ("An estimate will appear after you upload a Fixations or Words table."),
            width="content",
        )
    else:
        line.markdown(f"**{canvas_w} × {canvas_h} px**", width="content")
    _setup_badge(
        line,
        "estimated",
        "Estimated from the extent of the word boxes and fixations. Text "
        "rarely fills the whole screen, so the real screen is probably "
        "larger. Choose *I know it* to enter it.",
    )
    if keep_saved:
        line.button(
            "Re-estimate",
            key=f"{key_prefix}_setup_reestimate_btn",
            icon=ICONS["refresh"],
            on_click=lambda: st.session_state.update({reestimate_key: True}),
            help="Estimate the screen again from this dataset's mapped data. "
            "Nothing changes until you save.",
        )
    elif has_data and (canvas_w, canvas_h) == saved:
        line.caption(
            f"Matches the current screen of {canvas_w} × {canvas_h} px.",
            width="content",
        )
    return canvas_w, canvas_h


def _setup_screen_line(
    form: _SetupForm,
    *,
    measure: Callable[[], tuple[int, int]],
    has_data: bool,
) -> _ScreenAnswer:
    """The *Screen* line: its answer and the resolution it gives."""
    initial = form.initial
    value_col, how_col = _setup_row(
        form.host,
        SETUP_GROUP_LABELS["screen"],
        "The presentation monitor's resolution in pixels. Figures are drawn in "
        "these coordinates.",
    )
    screen_mode = _setup_choice(
        how_col,
        SETUP_GROUP_LABELS["screen"],
        [_SCREEN_KNOW, _SCREEN_ESTIMATE, _SCREEN_DEFAULT],
        form.mode_key("screen"),
        form.editor,
    )
    canvas_w = (
        initial.canvas_width
        if initial is not None
        else _recalled("canvas_width", DEFAULT_FIGURE_SIZE[0])
    )
    canvas_h = (
        initial.canvas_height
        if initial is not None
        else _recalled("canvas_height", DEFAULT_FIGURE_SIZE[1])
    )
    if screen_mode == _SCREEN_KNOW:
        canvas_w, canvas_h = _screen_known(value_col, form, (canvas_w, canvas_h))
    elif screen_mode == _SCREEN_ESTIMATE:
        canvas_w, canvas_h = _screen_estimated(
            value_col, form, measure=measure, has_data=has_data
        )
    else:
        canvas_w, canvas_h = DEFAULT_FIGURE_SIZE
        line = value_col.container(
            horizontal=True, vertical_alignment="center", gap="small"
        )
        line.markdown(f"**{canvas_w} × {canvas_h} px**", width="content")
        _setup_badge(line, "assumed", "A common 1440p monitor, not this study's.")
    return _ScreenAnswer(screen_mode, canvas_w, canvas_h)


def _setup_geometry_line(form: _SetupForm) -> _GeometryAnswer:
    """The *Monitor width* line: its answer, the width and the viewing distance."""
    initial, editor = form.initial, form.editor
    # Nothing draws in degrees, so the only thing the physical size does is
    # turn a point-sized font into pixels (the DPI). The viewing distance is
    # not asked: the snapshot keeps the value it already had (the dataset's, or
    # the default) so anything that converts to degrees still finds one, and
    # its provenance says how the *width* is known.
    value_col, how_col = _setup_row(
        form.host,
        SETUP_GROUP_LABELS["geometry"],
        "The monitor's physical width (the visible display area, not the "
        "diagonal). It gives the screen's DPI, which converts a font size in "
        "points to pixels. With Off, a point size is read as pixels.",
    )
    geom_mode = _setup_choice(
        how_col,
        SETUP_GROUP_LABELS["geometry"],
        [_GEOM_KNOW, _GEOM_DEFAULT, _GEOM_SKIP],
        form.mode_key("geometry"),
        editor,
    )
    mon_mm = float(
        initial.monitor_width_mm
        if initial is not None
        else _recalled("monitor_width_mm", 597.0)
    )
    dist_mm = float(
        initial.viewing_distance_mm
        if initial is not None
        else _recalled("viewing_distance_mm", 800.0)
    )
    if geom_mode == _GEOM_KNOW:
        mon_col, badge_col = value_col.columns(
            [0.5, 0.5], gap="xsmall", vertical_alignment="bottom"
        )
        mon_mm = editor.draw(
            mon_col.number_input,
            "Monitor width (mm)",
            min_value=50.0,
            max_value=2000.0,
            value=mon_mm,
            key=f"{form.key_prefix}_setup_monitor_mm",
        )
        _setup_badge(badge_col, "entered")
    elif geom_mode == _GEOM_DEFAULT:
        mon_mm = 597.0
        line = value_col.container(
            horizontal=True, vertical_alignment="center", gap="small"
        )
        line.markdown("**597 mm wide**", width="content")
        _setup_badge(line, "assumed", "A typical lab monitor, not this study's.")
    else:
        line = value_col.container(
            horizontal=True, vertical_alignment="center", gap="small"
        )
        line.markdown("No monitor width", width="content")
        _setup_badge(
            line,
            "off",
            "This dataset has no DPI, so a font size in points is read as pixels.",
        )
    return _GeometryAnswer(geom_mode, mon_mm, dist_mm)


def _text_options(form: _SetupForm, *, has_boxes: bool) -> list[str]:
    """The *Text size* line's answers, with its answer kept among them."""
    text_key = form.mode_key("text")
    text_options = [_TEXT_FONT, _TEXT_DEFAULT]
    if has_boxes:
        # Only offered when there are boxes to scale to — otherwise it is an
        # option that silently does nothing.
        text_options.insert(0, _TEXT_BOXES)
    if st.session_state.get(text_key) not in text_options:
        # *Fit to word boxes* from a setup applied before the Words table:
        # the default stands in as the screen's own answer, so the boxes are
        # picked again the moment they arrive (`_seed_setup_answer`).
        st.session_state[text_key] = _TEXT_DEFAULT
        if form.initial is None:
            auto = dict(st.session_state.get(_SETUP_AUTO_KEY) or {})
            auto[text_key] = _TEXT_DEFAULT
            st.session_state[_SETUP_AUTO_KEY] = auto
    return text_options


def _text_line_spacing(
    value_col: DeltaGenerator, form: _SetupForm, line_spacing: float
) -> float:
    """*Scale to the word boxes*: the line-spacing box. Returns its value."""
    cap_col, spacing_col, badge_col = value_col.columns(
        [0.3, 0.22, 0.48], gap="xsmall", vertical_alignment="center"
    )
    cap_col.markdown("Line spacing", width="content")
    line_spacing = form.editor.draw(
        spacing_col.number_input,
        "Line spacing",
        min_value=1.0,
        max_value=10.0,
        value=min(max(line_spacing, 1.0), 10.0),
        step=0.5,
        key=f"{form.key_prefix}_setup_line_spacing",
        label_visibility="collapsed",
    )
    _setup_badge(
        badge_col,
        "data",
        "Each word is sized from its box: the distance between lines ÷ the "
        "line spacing.",
    )
    return line_spacing


def _text_font_size(
    value_col: DeltaGenerator,
    form: _SetupForm,
    *,
    dpi: float | None,
    base_font: int,
) -> int:
    """*I know the font size*: the size and its unit. Returns the size in px."""
    key_prefix, editor, initial = form.key_prefix, form.editor, form.initial
    unit_key = f"{key_prefix}_setup_font_unit"
    st.session_state.setdefault(unit_key, "pt")
    size_col, unit_col, note_col = value_col.columns(
        [0.26, 0.22, 0.52], gap="xsmall", vertical_alignment="center"
    )
    unit = editor.draw(
        unit_col.segmented_control,
        "Font unit",
        options=list(FONT_UNITS),
        key=unit_key,
        required=True,
        label_visibility="collapsed",
    )
    if unit == "pt":
        initial_size = float(_recalled("stimulus_font_pt", 12.0))
        if initial is not None:
            initial_size = (
                float(initial.base_font_size) * 72.0 / dpi
                if dpi
                else float(initial.base_font_size)
            )
        size = editor.draw(
            size_col.number_input,
            "Font size (pt)",
            min_value=FONT_PT_RANGE[0],
            max_value=FONT_PT_RANGE[1],
            value=min(max(initial_size, FONT_PT_RANGE[0]), FONT_PT_RANGE[1]),
            step=0.5,
            key=f"{key_prefix}_setup_font_pt",
            label_visibility="collapsed",
        )
    else:
        size = editor.draw(
            size_col.number_input,
            "Font size (px)",
            min_value=FONT_PX_RANGE[0],
            max_value=FONT_PX_RANGE[1],
            value=min(max(int(base_font), FONT_PX_RANGE[0]), FONT_PX_RANGE[1]),
            step=1,
            key=f"{key_prefix}_setup_font_px",
            label_visibility="collapsed",
        )
    # ``required=True`` on a seeded key: the unit is always one of the options.
    base_font = font_size_px(size, cast("str", unit), dpi)
    note = note_col.container(horizontal=True, vertical_alignment="center", gap="small")
    if unit == "pt" and dpi is None:
        note.markdown(f"read as **{base_font} px**", width="content")
        _setup_badge(
            note,
            "entered",
            "Points are converted to pixels with the monitor's width, set "
            "under *Monitor width → I know it*. Without it, the size is read "
            "as pixels.",
        )
    elif unit == "pt":
        note.markdown(f"= **{base_font} px** at {dpi:.0f} DPI", width="content")
        _setup_badge(note, "entered")
    else:
        _setup_badge(note, "entered")
    return base_font


def _setup_text_line(
    form: _SetupForm,
    *,
    has_boxes: bool,
    geometry: _GeometryAnswer,
    canvas_w: float,
) -> _TextAnswer:
    """The *Text size* line: its answer, the size, the line spacing and the
    typeface the font line starts from."""
    initial = form.initial
    # The same choices, units and words as 📄 Stimulus → Text — *Fit to
    # word boxes* with its line spacing, or a size in px or pt.
    value_col, how_col = _setup_row(
        form.host,
        SETUP_GROUP_LABELS["text"],
        "How big the reading text was drawn. Word labels use this size so the "
        "figure matches what the participant saw. **Fit to word boxes** takes "
        "it from the boxes: the distance between lines ÷ the line spacing. Line "
        "spacing is in font sizes (3 means a blank line above and below).",
    )
    text_options = _text_options(form, has_boxes=has_boxes)
    text_mode = _setup_choice(
        how_col, "Text size", text_options, form.mode_key("text"), form.editor
    )
    scale_to_boxes = True
    base_font = int(
        initial.base_font_size
        if initial is not None
        else _recalled("base_font_size", 16)
    )
    line_spacing = float(
        initial.line_spacing
        if initial is not None
        else _recalled(
            "line_spacing",
            st.session_state.get("global_line_spacing", DEFAULT_LINE_SPACING),
        )
    )
    font_family = str(
        initial.font_family
        if initial is not None
        else _recalled("font_family", FONT_FAMILY)
    )
    if text_mode == _TEXT_BOXES:
        scale_to_boxes = True
        line_spacing = _text_line_spacing(value_col, form, line_spacing)
    elif text_mode == _TEXT_FONT:
        scale_to_boxes = False
        # pt→px needs a DPI, which needs the physical width. With the physical
        # size off there is no honest DPI, so a point size is read as pixels.
        dpi = None
        if geometry.mode != _GEOM_SKIP and geometry.monitor_mm > 0:
            dpi = dpi_from_width(float(canvas_w), float(geometry.monitor_mm))
        base_font = _text_font_size(value_col, form, dpi=dpi, base_font=base_font)
    else:
        scale_to_boxes = False
        base_font = 16
        line = value_col.container(
            horizontal=True, vertical_alignment="center", gap="small"
        )
        line.markdown("**16 px**", width="content")
        _setup_badge(line, "assumed", "A common reading size, not this study's.")
    return _TextAnswer(text_mode, scale_to_boxes, base_font, line_spacing, font_family)


def _setup_font_line(form: _SetupForm, font_family: str) -> str:
    """The *Font* line. Returns the typeface's CSS family."""
    key_prefix, editor = form.key_prefix, form.editor
    font_key = form.mode_key("font")
    # Which typeface the words were shown in. The labels are drawn in it, so a
    # known font makes them match the stimulus letter for letter; the generic
    # monospace the browser picks otherwise can be several percent narrower.
    # The list is 📄 Stimulus → Text's, less its generic font (this
    # line's *Not sure*).
    value_col, how_col = _setup_row(
        form.host,
        "Font",
        "The typeface the text was shown in. Word labels are drawn in it to "
        "match the stimulus. *Not sure* uses a generic monospace font. You can "
        "change one figure's font under 📄 Stimulus → Text.",
    )
    current = font_choice(font_family)
    st.session_state.setdefault(
        font_key, _FONT_UNKNOWN if current == GENERIC_FONT else _FONT_KNOW
    )
    font_mode = _setup_choice(
        how_col, "Font", [_FONT_KNOW, _FONT_UNKNOWN], font_key, editor
    )
    if font_mode == _FONT_KNOW:
        name_key = f"{key_prefix}_setup_font_name"
        other_key = f"{key_prefix}_setup_font_other"
        st.session_state.setdefault(
            name_key,
            current if current in _KNOWN_FONT_CHOICES else _KNOWN_FONT_CHOICES[0],
        )
        name_col, other_col, badge_col = value_col.columns(
            [0.4, 0.34, 0.26], gap="xsmall", vertical_alignment="center"
        )
        picked = editor.draw(
            name_col.selectbox,
            "Font name",
            options=_KNOWN_FONT_CHOICES,
            key=name_key,
            label_visibility="collapsed",
        )
        typed = ""
        if picked == OTHER_FONT:
            st.session_state.setdefault(
                other_key,
                font_other_text(font_family) if current == OTHER_FONT else "",
            )
            typed = editor.draw(
                other_col.text_input,
                "Font name (other)",
                key=other_key,
                placeholder="e.g. Source Code Pro",
                label_visibility="collapsed",
            )
        # A selectbox over a non-empty list always holds one of its options.
        font_family = font_choice_css(cast("str", picked), typed)
        _setup_badge(
            badge_col,
            "entered",
            "Used when this font is installed on the computer showing the figure.",
        )
    else:
        font_family = FONT_FAMILY
        line = value_col.container(
            horizontal=True, vertical_alignment="center", gap="small"
        )
        line.markdown("Generic monospace", width="content")
        _setup_badge(line, "generic")
    return font_family


def _setup_colors_line(form: _SetupForm) -> tuple[str | None, str | None]:
    """The *Colors* line. Returns the text and background colors, ``None`` for
    both when they are not known."""
    key_prefix, initial = form.key_prefix, form.initial
    value_col, how_col = _setup_row(
        form.host,
        "Colors",
        "The colors of the text and of the screen behind it. Figures of this "
        "dataset start in them. *Not sure* keeps the figure's own colors, black "
        "on white unless you change them. You can change one figure's colors "
        "under 📄 Stimulus → Text and 📐 Figure.",
    )
    text = initial.text_color if initial else _recalled("text_color", None)
    background = (
        initial.background_color if initial else _recalled("background_color", None)
    )
    mode_key = form.mode_key("colors")
    known = initial is not None and (text or background)
    st.session_state.setdefault(mode_key, _COLORS_KNOW if known else _COLORS_UNKNOWN)
    mode = _setup_choice(
        how_col, "Colors", [_COLORS_KNOW, _COLORS_UNKNOWN], mode_key, form.editor
    )
    if mode != _COLORS_KNOW:
        line = value_col.container(
            horizontal=True, vertical_alignment="center", gap="small"
        )
        line.markdown("Black on white", width="content")
        _setup_badge(line, "generic")
        return None, None
    picked: list[str] = []
    line = value_col.container(
        horizontal=True, vertical_alignment="center", gap="small"
    )
    for name, label, color, default in (
        ("text_color", "Text", text, WORD_LABEL_COLOR),
        ("background_color", "Background", background, DEFAULT_BACKGROUND_COLOR),
    ):
        key = f"{key_prefix}_setup_{name}"
        st.session_state.setdefault(key, color or default)
        line.markdown(label, width="content")
        picked.append(
            form.editor.draw(
                line.color_picker,
                f"{label} color",
                key=key,
                label_visibility="collapsed",
            )
        )
    _setup_badge(line, "entered")
    return picked[0], picked[1]


def _setup_images_hint(host: DeltaGenerator | ModuleType) -> None:
    """When these settings can't redraw the stimulus, and what to use then."""
    where = (
        "add them under **Stimulus images** below"
        if dataset_registry.local_filesystem_enabled()
        else f"upload them in the Scanpath View, under **{ICONS['stimulus']} "
        "Stimulus → Stimulus image**"
    )
    host.caption(
        f"{ICONS['info']} Every word is drawn in this font and these colors, and "
        "only words in the Words table are drawn. If your stimuli mix fonts or "
        "colors, or show pictures or text without an interest area, use the "
        f"stimulus images instead: {where}."
    )


def _setup_nudge(
    nudge: DeltaGenerator, snapshot: SetupSnapshot, *, editing: bool
) -> None:
    """The ask for real values: only while a line is on an estimate or a
    default."""
    # Monitor width *off* is an answer, not a guess, so it is not one.
    guessed = [
        SETUP_GROUP_LABELS[group]
        for group, provenance in snapshot.provenance.items()
        if provenance in (Provenance.ESTIMATED, Provenance.ASSUMED)
    ]
    if guessed:
        nudge.caption(
            f"{ICONS['warning']} **{' and '.join(guessed)}** "
            + ("uses" if len(guessed) == 1 else "use")
            + " an estimated or default value. If you know the recorded "
            + ("value" if len(guessed) == 1 else "values")
            + ", choose *I know it*. These settings determine how figures are drawn."
            + (
                " You can also add the dataset now and change them later."
                if not editing
                else ""
            )
        )


def _publish_setup_groups(snapshot: SetupSnapshot, key_prefix: str) -> dict[str, Any]:
    """Write each group the user answered into the ``global_*`` keys. Returns
    the values to remember for the next dataset."""
    auto = st.session_state.get(_SETUP_AUTO_KEY) or {}

    def _chosen(group: str) -> bool:
        return f"{key_prefix}_setup_{group}_mode" not in auto

    recall: dict[str, Any] = {}
    if _chosen("screen") and snapshot.screen_provenance is not None:
        st.session_state["global_canvas_width"] = snapshot.canvas_width
        st.session_state["global_canvas_height"] = snapshot.canvas_height
        if snapshot.screen_provenance is Provenance.MEASURED:
            recall["canvas_width"] = snapshot.canvas_width
            recall["canvas_height"] = snapshot.canvas_height
    if _chosen("geometry") and snapshot.geometry_provenance not in (
        None,
        Provenance.SKIPPED,
    ):
        st.session_state["global_monitor_width_mm"] = snapshot.monitor_width_mm
        st.session_state["global_viewing_distance_mm"] = snapshot.viewing_distance_mm
        if snapshot.geometry_provenance is Provenance.MEASURED:
            recall["monitor_width_mm"] = snapshot.monitor_width_mm
            recall["viewing_distance_mm"] = snapshot.viewing_distance_mm
    if _chosen("text") and snapshot.text_provenance is not None:
        st.session_state.update(text_setup_values(snapshot))
        recall["base_font_size"] = snapshot.base_font_size
        recall["line_spacing"] = snapshot.line_spacing
    return recall


def _publish_setup(snapshot: SetupSnapshot, key_prefix: str) -> None:
    """Publish the snapshot for the save/restore and export writers, and each
    answered group's values into the wire-format ``global_*`` keys."""
    st.session_state["_wizard_setup_snapshot"] = (
        snapshot.to_dict() if snapshot.is_answered() else None
    )

    # Publish each group's values as soon as it is answered, into the
    # wire-format `global_*` keys the rest of the app reads — a user who has
    # just told us the resolution should see the canvas change now.
    # Only what the user entered is remembered for the next dataset: an
    # estimate or a default pre-filled into *I know it* would read as known.
    #
    # A line the screen answered itself writes nothing to the figure's
    # settings: those keys are shared. Leaving the screen, by adding the
    # dataset or by cancelling, puts back what they held when it opened
    # (`dataset_setup.restore_setup_before_wizard`), so the dataset you came from never
    # keeps this one's answers; the new dataset gets its whole recorded setup
    # each time it is opened (`dataset_setup.upload_setup_values`).
    recall = _publish_setup_groups(snapshot, key_prefix)
    # Its own question, always answered (Not sure is an answer).
    st.session_state["global_font_family"] = snapshot.font_family
    recall["font_family"] = snapshot.font_family
    if snapshot.text_color is not None:
        recall["text_color"] = snapshot.text_color
        recall["background_color"] = snapshot.background_color
    if recall:
        _remember_setup(recall)


def wizard_setup_step(
    host: DeltaGenerator | ModuleType,
    words_raw: pd.DataFrame | None,
    fix_raw: pd.DataFrame | None,
    *,
    has_boxes: bool,
    key_prefix: str = "wizard",
    initial: SetupSnapshot | None = None,
    publish: bool = True,
    estimate: Callable[[], tuple[int, int]] | None = None,
    has_data: bool = True,
) -> SetupSnapshot:
    """Render the Recording setup and resolve it to a snapshot.

    Five lines, each already answered with the answer that
    invents nothing: the screen **estimated** from the data, degrees of visual
    angle **off**, the text **fitted to the word boxes**, the font and the
    colors **not set**.
    Beside each value, how it is known (*You entered it*, *From your data*,
    *Estimated*, *Assumed*, *Off*), which is the provenance saved with the
    dataset. A line still on an estimate or a default says so above them,
    asking for the real value — but nothing waits on it: Add dataset is never
    held up by this part.

    ``estimate`` is a zero-argument callable giving the *Estimate from
    my data* size; when it is ``None``, ``words_raw`` / ``fix_raw`` must already
    carry canonical coordinates (the editor's stored frames) and are measured
    directly. ``has_data`` is False on the add screen before a Fixations or
    Words table is in: there is nothing yet to estimate from, so the line says
    so rather than showing the fallback size as an estimate.

    Writes the resolved values into the ``global_*`` wire-format keys. Safe to
    write here because the wizard owns the page: ``app.main``
    returns before the rail renders, so no widget on a ``global_*`` key exists
    this run.
    """
    form = _SetupForm(
        host, ModelMenu(owner=dataset_owner), key_prefix=key_prefix, initial=initial
    )
    _seed_setup_modes(form, has_boxes=has_boxes)

    # A line on an estimate or a default asks for the real value, above the
    # five — reserved first, filled once the answers are known.
    nudge = host.container()

    # --- Screen -------------------------------------------------------------
    screen = _setup_screen_line(
        form,
        measure=estimate
        if estimate is not None
        else partial(compute_canvas_size, words_raw, fix_raw),
        has_data=has_data,
    )

    # --- Monitor width ----------------------------------------------------
    geometry = _setup_geometry_line(form)

    # --- Text size ------------------------------------------------------------
    text = _setup_text_line(
        form, has_boxes=has_boxes, geometry=geometry, canvas_w=screen.width
    )

    # --- Font ------------------------------------------------------------------
    font_family = _setup_font_line(form, text.font_family)

    # --- Colors ----------------------------------------------------------------
    text_color, background_color = _setup_colors_line(form)
    _setup_images_hint(host)

    snapshot = SetupSnapshot(
        canvas_width=int(screen.width),
        canvas_height=int(screen.height),
        monitor_width_mm=float(geometry.monitor_mm),
        viewing_distance_mm=float(geometry.distance_mm),
        viewing_distance_provenance=(
            initial.viewing_distance_provenance
            if initial is not None
            else (
                _restored_setup_snapshot() or SetupSnapshot()
            ).viewing_distance_provenance
        ),
        base_font_size=int(text.base_font),
        font_family=font_family,
        line_spacing=float(text.line_spacing),
        scale_text_to_boxes=bool(text.scale_to_boxes),
        text_color=text_color,
        background_color=background_color,
        screen_provenance=cast("Provenance", _SETUP_PROVENANCE.get(screen.mode)),
        # `None` on an unanswered line, as the setup blockers expect.
        geometry_provenance=cast("Provenance", _SETUP_PROVENANCE.get(geometry.mode)),
        text_provenance=cast("Provenance", _SETUP_PROVENANCE.get(text.mode)),
    )

    # The ask for real values: only while a line is on an estimate or a
    # default.
    _setup_nudge(nudge, snapshot, editing=initial is not None)

    if publish:
        _publish_setup(snapshot, key_prefix)
    return snapshot


def _restored_setup_snapshot() -> SetupSnapshot | None:
    """The ``experimental_setup`` section of a restored setup JSON, if any.

    A restored setup file **does** pre-answer the Recording setup — it
    recorded a real choice once, and re-asking would be pedantry rather than
    rigour.

    But only for what it actually recorded. A file that carries a *screen*
    provenance without a canvas cannot pre-answer the screen: `from_dict` would
    fill 2560x1440 from the class default, and a `measured` badge on top of it
    would be the exact silent inheritance this whole part exists to prevent. In
    that case the screen group is not pre-answered
    (:func:`_restored_setup_answerable_groups`).
    """
    payload = st.session_state.get("_wizard_restored_setup")
    if not payload:
        return None
    return SetupSnapshot.from_dict(payload, fallback=SetupSnapshot())


def _restored_setup_answerable_groups() -> set[Any]:
    """Which groups a restored file may pre-answer — those it actually recorded.

    A plot config written by `tabs._build_studio_config` carries the physical
    geometry and typography but keeps the canvas in a sibling `canvas_px`
    section; when that is absent too, the screen size in the snapshot is the
    class default rather than anything the file stated, so the screen group is
    not pre-answered from it.
    """
    payload = st.session_state.get("_wizard_restored_setup") or {}
    groups = set(SETUP_GROUPS)
    if payload.get("canvas_width") is None or payload.get("canvas_height") is None:
        groups.discard("screen")
    width = payload.get("monitor_width_mm")
    provenance = payload.get("provenance")
    if isinstance(provenance, dict) and provenance.get("geometry") == "measured":
        try:
            width = float(cast("float | str", width))
        except (TypeError, ValueError):
            width = 0.0
        if not math.isfinite(width) or width <= 0:
            groups.discard("geometry")
    return groups


def _restore_setup_modes(snapshot: SetupSnapshot, answerable: set[Any]) -> None:
    """Set each answerable group's Recording-setup answer from the restored
    snapshot's provenance, as the setup's own answer rather than a default."""
    by_prov = {
        "screen": {
            Provenance.MEASURED: _SCREEN_KNOW,
            Provenance.ESTIMATED: _SCREEN_ESTIMATE,
            Provenance.ASSUMED: _SCREEN_DEFAULT,
        },
        "geometry": {
            Provenance.MEASURED: _GEOM_KNOW,
            Provenance.ASSUMED: _GEOM_DEFAULT,
            Provenance.SKIPPED: _GEOM_SKIP,
        },
        "text": {
            Provenance.MEASURED: _TEXT_FONT,
            Provenance.ASSUMED: _TEXT_DEFAULT,
        },
    }
    if snapshot.scale_text_to_boxes:
        by_prov["text"][Provenance.MEASURED] = _TEXT_BOXES
    auto = dict(st.session_state.get(_SETUP_AUTO_KEY) or {})
    for group, provenance in snapshot.provenance.items():
        if group not in answerable:
            continue
        label = by_prov.get(group, {}).get(provenance)
        if label is not None:
            for key in _SETUP_NUMBER_KEYS[group]:
                st.session_state.pop(key, None)
            if label == _TEXT_FONT:
                # A setup stores its measured font size in pixels.
                st.session_state["wizard_setup_font_unit"] = "px"
            st.session_state[_SETUP_MODE_KEYS[group]] = label
            # The setup's answer, not the screen's own default: kept.
            auto.pop(_SETUP_MODE_KEYS[group], None)
    st.session_state[_SETUP_AUTO_KEY] = auto


def _restore_setup_colors(snapshot: SetupSnapshot) -> None:
    """The *Colors* line, from the file's colors: none is *Not sure*."""
    colors = {
        "wizard_setup_text_color": snapshot.text_color,
        "wizard_setup_background_color": snapshot.background_color,
    }
    known = any(colors.values())
    st.session_state["wizard_setup_colors_mode"] = (
        _COLORS_KNOW if known else _COLORS_UNKNOWN
    )
    for key, color in colors.items():
        st.session_state.pop(key, None)
        if color is not None:
            st.session_state[key] = color


def _apply_restored_setup(snapshot: SetupSnapshot) -> None:
    """Pre-answer the Recording-setup radios from a restored file (once)."""
    if st.session_state.get("_wizard_setup_restored_applied"):
        return
    st.session_state["_wizard_setup_restored_applied"] = True
    answerable = _restored_setup_answerable_groups()
    _restore_setup_modes(snapshot, answerable)
    # The font question, from the file's font: a named one is "I know the font".
    choice = font_choice(snapshot.font_family)
    known = choice != GENERIC_FONT
    st.session_state["wizard_setup_font_mode"] = _FONT_KNOW if known else _FONT_UNKNOWN
    if known:
        st.session_state["wizard_setup_font_name"] = choice
        if choice == OTHER_FONT:
            st.session_state["wizard_setup_font_other"] = font_other_text(
                snapshot.font_family
            )
    _restore_setup_colors(snapshot)
    remembered = {
        "monitor_width_mm": snapshot.monitor_width_mm,
        "viewing_distance_mm": snapshot.viewing_distance_mm,
        "base_font_size": snapshot.base_font_size,
        "line_spacing": snapshot.line_spacing,
        "font_family": snapshot.font_family,
    }
    # Only remember a canvas the file actually carried; otherwise this would
    # write the class default into the live geometry as if it were the user's.
    if "screen" in answerable:
        remembered["canvas_width"] = snapshot.canvas_width
        remembered["canvas_height"] = snapshot.canvas_height
    _remember_setup(remembered)


# -----------------------------------------------------------------------------
# The MultiplEYE format
#
# A MultiplEYE session set has no identity columns: participant, session, trial
# and stimulus live in its folder and file names. So it is read the way the
# corpus lays it out (`datasets.multipleye_raw_frames` for a folder,
# `datasets.multipleye_frames_from_uploads` for files) instead of being mapped
# column by column. Its own config describes the screen it was shown on, which
# pre-answers Recording setup; a value the config does not give is left to the
# same answers a dataset of your own tables starts from.

#: Part 2's *Dataset format*: your own tables, or a MultiplEYE session set.
_FORMAT_KEY = "wizard_dataset_format"
FORMAT_GENERIC = "Generic"
FORMAT_MULTIPLEYE = "MultiplEYE"
_FORMAT_LABELS = {
    FORMAT_GENERIC: "Your own tables",
    FORMAT_MULTIPLEYE: "MultiplEYE session set",
}
#: Where a session set comes from: a folder (a local install only) or uploads.
MULTIPLEYE_FROM_KEY = "wizard_multipleye_from"
MULTIPLEYE_FROM_FOLDER = "folder"
MULTIPLEYE_FROM_UPLOAD = "upload"
_FROM_LABELS = {
    MULTIPLEYE_FROM_FOLDER: "Folder on this computer",
    MULTIPLEYE_FROM_UPLOAD: "Upload files",
}
#: The typed session-set folder.
MULTIPLEYE_DIR_KEY = "wizard_multipleye_dir"
_MULTIPLEYE_CONFIG_UPLOAD_KEY = "mpe_config_upload"
#: The screen whose values Recording setup was last pre-answered with.
_MULTIPLEYE_SETUP_APPLIED_KEY = "_wizard_multipleye_setup_applied"
#: What part 2 says before anything is chosen: a prompt, not an error.
_MULTIPLEYE_FOLDER_PROMPT = "Choose the MultiplEYE session set's folder to begin."
_MULTIPLEYE_UPLOAD_PROMPT = "Upload MultiplEYE scanpath or fixation CSVs to begin."

_MULTIPLEYE_STRUCTURE_MD = """\
**Expected layout**: a MultiplEYE session set. Participants, trials and screens
are read from the folder and file names, so there are no columns to map.
```
<folder>/
├─ scanpaths/                  # or fixations/
│  └─ <session>/               # one folder per reader session
│     └─ *.csv                 # one file per trial
├─ stimuli_<…>/
│  ├─ aoi_stimuli_<…>/         # character AOIs: <stimulus>_aoi.csv
│  ├─ config/config_*.py       # the screen and the font
│  ├─ config/*_lab_configuration.json
│  ├─ stimuli_images_<…>/      # page images (optional)
│  └─ …_comprehension_questions_*.xlsx   (optional)
├─ reading_measures/           # optional
└─ participant_data.csv        # optional
```
"""


def _multipleye_folder_signature(root: str) -> tuple[Any, ...]:
    """What the folder read is cached on besides its path.

    The folders it reads (a session's folder changes when a trial file is
    added, removed or renamed into it) and, by size and time, the small files
    it reads whole: the configs, the answer-layout versions, the participants
    and the questions workbook. A trial or AOI file rewritten in place under
    the same name is not seen until the server restarts."""
    base = Path(root)
    exports = [base / "scanpaths", base / "fixations", base / "reading_measures"]
    folders = [base, *exports, *base.glob("stimuli_*")]
    folders += [*base.glob("stimuli_*/aoi_stimuli_*"), *base.glob("stimuli_*/config")]
    for top in exports:
        try:
            folders += [Path(e.path) for e in os.scandir(top) if e.is_dir()]
        except OSError:
            continue
    files = [base / "participant_data.csv"]
    files += [
        *base.glob("stimuli_*/config/*.py"),
        *base.glob("stimuli_*/config/*.json"),
    ]
    files += [*base.glob("stimuli_*/config/stimulus_order_versions_*.csv")]
    files += [*base.glob("stimuli_*/multipleye_comprehension_questions_*.xlsx")]
    stamps = []
    for path, sized in [(f, False) for f in folders] + [(f, True) for f in files]:
        try:
            stat = path.stat()
        except OSError:
            stamps.append((str(path), None))
            continue
        stamps.append((str(path), stat.st_mtime_ns, stat.st_size if sized else None))
    return tuple(sorted(stamps, key=lambda s: s[0]))


@st.cache_data(show_spinner="Reading the MultiplEYE session set…", max_entries=4)
def _c_multipleye_folder(
    root: str,
    signature: tuple[Any, ...],  # noqa: ARG001 — the cache key
) -> tuple[pd.DataFrame, pd.DataFrame, MultiplEYEScreen]:
    from scanpath_studio.dataio.datasets import multipleye_raw_frames, multipleye_screen

    # Read once, and handed to the loader, so the frames are placed with the
    # same screen Recording setup is pre-answered from.
    screen = multipleye_screen(root)
    words, fixations = multipleye_raw_frames(root, screen=screen)
    return (*stamp_source((words, fixations)), screen)


@st.cache_data(show_spinner="Reading the MultiplEYE files…", max_entries=4)
def _c_multipleye_uploads(
    _fixations: pd.DataFrame,
    _aoi: pd.DataFrame | None,
    _questions: pd.DataFrame | None,
    _participants: pd.DataFrame | None,
    fingerprints: tuple[FrameKey, ...],  # noqa: ARG001 — the cache key
    screen: MultiplEYEScreen,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    from scanpath_studio.dataio.datasets import multipleye_frames_from_uploads

    return stamp_source(
        multipleye_frames_from_uploads(
            _fixations,
            _aoi,
            questions_df=_questions,
            participant_meta_df=_participants,
            screen=screen,
        )
    )


def _multipleye_screen_from_uploads(
    files: Iterable[UploadedFile] | None,
) -> MultiplEYEScreen:
    """The `datasets.MultiplEYEScreen` the uploaded config files describe."""
    from scanpath_studio.dataio.datasets import multipleye_screen_from_texts

    config = lab = None
    for file in files or ():
        name = str(getattr(file, "name", "")).lower()
        text = file.getvalue().decode("utf-8", errors="replace")
        if name.endswith(".json"):
            lab = lab or text
        elif name.endswith(".py"):
            config = config or text
    return multipleye_screen_from_texts(config, lab)


def _multipleye_folder_field(host: DeltaGenerator, *, active: bool) -> str:
    """*Session set folder*: the path box and the folder picker on one line.

    Titled like the add screen's other fields, with its help on the title's
    hover, and the picker beside the box rather than in a column of its own
    (which wraps under the box on a narrow screen). Returns the resolved folder,
    or ``""`` before one is typed."""
    # A pick from the folder dialog lands before the box is drawn: a widget's
    # key can't be written once it is.
    if picked := st.session_state.pop(f"{MULTIPLEYE_DIR_KEY}_picked", None):
        st.session_state[MULTIPLEYE_DIR_KEY] = picked
    help_text = (
        "The session set's folder: the one that holds scanpaths/ (or "
        "fixations/) and stimuli_*/."
    )
    row_label(host, "Session set folder", help_text)
    row = host.container(horizontal=True, vertical_alignment="center", gap="small")
    edit_model(
        row.text_input,
        "Session set folder",
        key=MULTIPLEYE_DIR_KEY,
        placeholder="/path/to/MultiplEYE_ZH_CH_Zurich_1_2025",
        help=help_text,
        label_visibility="collapsed",
        disabled=not active,
        width="stretch",
    )
    if row.button(
        f"{ICONS['folder']} {spoken('Choose the folder')}",
        key=f"{MULTIPLEYE_DIR_KEY}_browse",
        help="Choose the folder",
        disabled=not active,
        width="content",
    ):
        if chosen := dataset_registry.pick_directory_dialog():
            st.session_state[f"{MULTIPLEYE_DIR_KEY}_picked"] = chosen
            st.rerun()
        host.caption("Enter or paste the folder path.")
    typed = dataset_registry.local_folder_setting(MULTIPLEYE_DIR_KEY)
    resolved = dataset_registry.resolve_data_dir(typed)
    if resolved and resolved != typed:
        host.caption(f"Full path: `{resolved}`")
    if active:
        with host.expander("Expected files", expanded=False):
            st.markdown(_MULTIPLEYE_STRUCTURE_MD)
    return resolved


@dataclass(frozen=True, eq=False)
class _SessionSet:
    """What part 2 read for a MultiplEYE session set."""

    words: pd.DataFrame
    fixations: pd.DataFrame
    #: What the session set's config files say about the screen.
    screen: MultiplEYEScreen
    #: Where it came from, for ``source_recipe["multipleye"]``: its folder,
    #: ``{"root": None}`` for uploads.
    recipe: dict[str, str | None]
    #: Why it cannot be added yet, or ``None``.
    problem: str | None = None

    @classmethod
    def unread(
        cls, screen: MultiplEYEScreen, recipe: dict[str, str | None], problem: str
    ) -> _SessionSet:
        """A session set with no tables, and why."""
        return cls(pd.DataFrame(), pd.DataFrame(), screen, recipe, problem)


def _multipleye_from_folder(host: DeltaGenerator, *, active: bool) -> _SessionSet:
    """The folder field, and what it reads. The loader reads ``scanpaths/``,
    where each fixation is mapped to its word, falling back to
    ``fixations/``; question screens come along whenever the session set has
    what they need."""
    from scanpath_studio.dataio.datasets import MultiplEYEScreen

    root = _multipleye_folder_field(host, active=active)
    recipe = {"root": root}
    unread = partial(_SessionSet.unread, MultiplEYEScreen(), recipe)
    if not root:
        return unread(_MULTIPLEYE_FOLDER_PROMPT)
    if not Path(root).is_dir():
        return unread(f"There is no folder at `{root}`.")
    try:
        words, fixations, screen = _c_multipleye_folder(
            root, _multipleye_folder_signature(root)
        )
    except (OSError, ValueError, KeyError) as exc:
        return unread(f"Couldn't read a MultiplEYE session set from `{root}`: {exc}")
    # The loader's own ID for these tables, so normalization is keyed on the
    # read they came from rather than hashing them on every rerun.
    adopt_source(words, fixations)
    if fixations.empty:
        return unread(
            f"No MultiplEYE trial files under `{root}`. Open *Expected files* "
            "for the layout it looks for."
        )
    return _SessionSet(words, fixations, screen, recipe)


def _multipleye_from_uploads(host: DeltaGenerator, *, active: bool) -> _SessionSet:
    """The upload boxes, and what they read."""

    fix_df = uploads.read_uploaded_frame(
        uploader_label="Scanpath or fixation CSVs",
        upload_help="The per-trial *_scanpath.csv files (they map each "
        "fixation to its word) or *_fixation.csv files. Add as many as you like.",
        state_prefix="mpe_fix",
        multi=True,
        container=host,
    )
    aoi_df = uploads.read_uploaded_frame(
        uploader_label="Word AOI CSVs (optional)",
        upload_help="The per-stimulus *_aoi.csv files (character areas of "
        "interest). Without them there are fixations but no word boxes. For the "
        "comprehension-question screens, add the *_aoi_questions.csv files and "
        "stimulus_order_versions_*.csv here, and upload the *_fixation.csv "
        "files: the scanpath export has no question screens.",
        state_prefix="mpe_aoi",
        multi=True,
        container=host,
    )
    questions_df = uploads.read_uploaded_frame(
        uploader_label="Comprehension questions (optional)",
        upload_help="The multipleye_comprehension_questions_*.xlsx workbook, "
        "shown under the stimulus text.",
        state_prefix="mpe_questions",
        multi=False,
        container=host,
    )
    participant_df = uploads.read_uploaded_frame(
        uploader_label="participant_data.csv (optional)",
        upload_help="Participant metadata (age, gender, languages, …), shown "
        "beside each trial and usable as a filter.",
        state_prefix="mpe_participant",
        multi=False,
        container=host,
    )
    configs = host.file_uploader(
        "Configuration files (optional)",
        type=["py", "json"],
        accept_multiple_files=True,
        key=_MULTIPLEYE_CONFIG_UPLOAD_KEY,
        disabled=not active,
        max_upload_size=upload_limit_mb(),
        help="The session set's config_*.py and *_lab_configuration.json, "
        "both in stimuli_*/config/. They give the screen and the font. Without "
        "them the coordinates stay relative to the stimulus image.",
    )
    screen = _multipleye_screen_from_uploads(configs)
    # Uploads have no folder for a script to read them back from.
    recipe = {"root": None}
    unread = partial(_SessionSet.unread, screen, recipe)
    if fix_df.empty:
        return unread(_MULTIPLEYE_UPLOAD_PROMPT)

    def optional(frame: pd.DataFrame) -> pd.DataFrame | None:
        return frame if not frame.empty else None

    try:
        words, fixations = _c_multipleye_uploads(
            fix_df,
            optional(aoi_df),
            optional(questions_df),
            optional(participant_df),
            tuple(
                frame_fingerprint(f)
                for f in (fix_df, aoi_df, questions_df, participant_df)
            ),
            screen,
        )
    except (ValueError, KeyError, TypeError) as exc:
        return unread(f"Couldn't read these MultiplEYE files: {exc}")
    adopt_source(words, fixations)
    if fixations.empty:
        return unread(
            "No MultiplEYE file names recognized. Each should read "
            "`<session>_trial_<n>_<stimulus>_<scanpath|fixation>.csv`, e.g. "
            "`001_ZH_CH_1_ET1_trial_1_Lit_Alchemist_4_scanpath.csv`."
        )
    return _SessionSet(words, fixations, screen, recipe)


def _apply_multipleye_screen(screen: MultiplEYEScreen) -> None:
    """Pre-answer Recording setup from a session set's config, once per screen.

    Each value the config gives becomes the answer *I know it* holds: the
    monitor (only when the image size is known too, since the coordinates are
    placed on it then), the monitor's width and viewing distance, the font size
    in px and its typeface. A new session set first puts every line back on the
    answers that invent nothing, so a value the previous one gave does not
    outlive it."""
    marker = repr(screen)
    if st.session_state.get(_MULTIPLEYE_SETUP_APPLIED_KEY) == marker:
        return
    ss = st.session_state
    ss[_MULTIPLEYE_SETUP_APPLIED_KEY] = marker
    auto = dict(ss.get(_SETUP_AUTO_KEY) or {})
    for key in (
        *_SETUP_MODE_KEYS.values(),
        "wizard_setup_font_mode",
        "wizard_setup_font_name",
        "wizard_setup_font_other",
        *_SETUP_COLOR_KEYS,
        "wizard_setup_screen_w",
        "wizard_setup_screen_h",
        "wizard_setup_monitor_mm",
        "wizard_setup_font_unit",
        "wizard_setup_font_px",
        "wizard_setup_font_pt",
    ):
        ss.pop(key, None)
        auto.pop(key, None)
    remembered: dict[str, Any] = {}
    # The values reach the number boxes as their starting values
    # (`_recalled`), as a restored setup's do; only the answers are written.
    if screen.placed and screen.monitor_px is not None:
        ss[_SETUP_MODE_KEYS["screen"]] = _SCREEN_KNOW
        remembered["canvas_width"] = int(screen.monitor_px[0])
        remembered["canvas_height"] = int(screen.monitor_px[1])
    if screen.screen_size_cm is not None:
        ss[_SETUP_MODE_KEYS["geometry"]] = _GEOM_KNOW
        remembered["monitor_width_mm"] = float(screen.screen_size_cm[0]) * 10
    if screen.distance_cm is not None:
        remembered["viewing_distance_mm"] = float(screen.distance_cm) * 10
    if screen.font_px is not None:
        ss[_SETUP_MODE_KEYS["text"]] = _TEXT_FONT
        ss["wizard_setup_font_unit"] = "px"
        remembered["base_font_size"] = round(screen.font_px)
    if screen.font_family:
        choice = font_choice(screen.font_family)
        if choice != GENERIC_FONT:
            ss["wizard_setup_font_mode"] = _FONT_KNOW
            ss["wizard_setup_font_name"] = choice
            if choice == OTHER_FONT:
                ss["wizard_setup_font_other"] = font_other_text(screen.font_family)
        remembered["font_family"] = screen.font_family
    ss[_SETUP_AUTO_KEY] = auto
    _remember_setup(remembered)


@dataclass(frozen=True, eq=False)
class _NormalizedSessionSet:
    """A MultiplEYE session set after normalization, and what it was read with."""

    words: pd.DataFrame
    fixations: pd.DataFrame
    column_names: dict[str, ColumnNames]
    word_schema: dict[str, Any] | None
    fixation_schema: dict[str, Any]
    keep_words: set[Any] | None
    keep_fix: set[Any] | None
    #: Why it cannot be added yet, or ``None``.
    problem: str | None


def _multipleye_files_choice(s1: DeltaGenerator, *, active: bool) -> bool:
    """*Files*: a folder (a local install only) or uploads. Returns whether
    the session set is read from a folder."""
    local = dataset_registry.local_filesystem_enabled()
    if not local:
        # A folder path means nothing to a visitor of a shared server.
        st.session_state[MULTIPLEYE_FROM_KEY] = MULTIPLEYE_FROM_UPLOAD
    st.session_state.setdefault(MULTIPLEYE_FROM_KEY, MULTIPLEYE_FROM_FOLDER)
    if local:
        files_help = (
            "Folder on this computer reads the whole session set, with its "
            "reading measures, page images and config. Upload files takes the "
            "CSVs one by one."
        )
        row_label(s1, "Files", files_help)
        s1.segmented_control(
            "Files",
            list(_FROM_LABELS),
            key=MULTIPLEYE_FROM_KEY,
            required=True,
            format_func=_FROM_LABELS.__getitem__,
            disabled=not active,
            help=files_help,
            label_visibility="collapsed",
        )
    return bool(st.session_state.get(MULTIPLEYE_FROM_KEY) == MULTIPLEYE_FROM_FOLDER)


def _multipleye_keep_columns(
    words_raw: pd.DataFrame,
    word_schema: dict[str, Any] | None,
    fixation_schema: dict[str, Any],
) -> tuple[set[Any] | None, set[Any]]:
    """The (words, fixations) columns normalization keeps beyond the mapped
    ones: the corpus' facets and side data."""
    # Normalization keeps only named columns, so the corpus' facets and
    # side data are named here to survive it.
    keep_fix = compute_keep_columns(
        fixation_schema,
        keep_columns={
            "genre",
            "session",
            "participant",
            "is_practice",
            "trial_num",
            "image_path",
            "image_x",
            "image_y",
            "stimulus_font_px",
            "stimulus_font_family",
            "pp_age",
            "pp_gender",
            "pp_native_language",
            "pp_years_education",
            "pp_education_level",
            # A trial mixes reading pages and question screens, so what
            # tells them apart must survive too.
            "screen_kind",
        },
    )
    keep_words = (
        compute_keep_columns(
            word_schema,
            keep_columns={
                "genre",
                "comprehension_questions",
                "image_path",
                "image_x",
                "image_y",
                "stimulus_font_px",
                "stimulus_font_family",
                "screen_kind",
                "aoi_block",
                # The session set's own reading measures (`reading_measures/`,
                # a folder read), as EyeLink-named `IA_*` columns, for
                # Corpus Analysis.
                *(c for c in words_raw.columns if str(c).startswith("IA_")),
            },
        )
        if word_schema is not None
        else None
    )
    return keep_words, keep_fix


def _normalize_multipleye(read: _SessionSet) -> _NormalizedSessionSet:
    """Normalize a session set's tables, or say why they cannot be."""
    from scanpath_studio.dataio.datasets import (
        multipleye_fixation_schema,
        multipleye_word_schema,
    )

    words_raw, fix_raw = read.words, read.fixations
    problem = read.problem

    words_norm, fixations_norm = empty_words_frame(), empty_fixations_frame()
    column_names: dict[str, ColumnNames] = {}
    has_words = not words_raw.empty
    word_schema = multipleye_word_schema(words_raw) if has_words else None
    fixation_schema = multipleye_fixation_schema(fix_raw)
    keep_fix = keep_words = None
    if problem is None:
        keep_words, keep_fix = _multipleye_keep_columns(
            words_raw, word_schema, fixation_schema
        )
        try:
            pair = uploads.normalize_pair(
                words_raw if has_words else empty_words_frame(),
                word_schema,
                fix_raw,
                fixation_schema,
                keeps=(keep_words, keep_fix),
            )
            words_norm, fixations_norm = pair.words, pair.fixations
            column_names = pair.names
        except Exception as exc:
            # A rejected set is a blocked part, not a dead app: the fields above
            # stay on screen to fix it.
            problem = uploads.mapping_failure_problem(exc)
    return _NormalizedSessionSet(
        words_norm,
        fixations_norm,
        column_names,
        word_schema,
        fixation_schema,
        keep_words,
        keep_fix,
        problem,
    )


def _multipleye_read_summary(
    s1: DeltaGenerator, read: _SessionSet, norm: _NormalizedSessionSet
) -> None:
    """Under the session set's fields: why it cannot be added, or what it holds
    and what its config leaves out."""
    screen, problem = read.screen, norm.problem
    if problem is not None:
        prompt = problem in (_MULTIPLEYE_FOLDER_PROMPT, _MULTIPLEYE_UPLOAD_PROMPT)
        (s1.caption if prompt else s1.error)(problem)
        return
    words_norm, fixations_norm = norm.words, norm.fixations
    boxes = (
        f" · **{len(words_norm):,}** word boxes"
        if not read.words.empty
        else " · no word boxes (add the *_aoi.csv files for them)"
    )
    s1.success(
        f"**{fixations_norm['participant_id'].nunique()}** sessions · "
        f"**{fixations_norm['trial_id'].nunique()}** readings of "
        f"**{fixations_norm['text_id'].nunique()}** stimuli · "
        f"**{len(fixations_norm):,}** fixations" + boxes
    )
    if missing := screen.missing():
        s1.caption(
            f"{ICONS['info']} The session set's config doesn't give "
            + ", ".join(missing)
            + ". "
            + (
                "The coordinates stay relative to the stimulus image. "
                if not screen.placed
                else ""
            )
            + "Fill in what you know under Recording setup."
        )


def _multipleye_finalize_payload(
    read: _SessionSet,
    norm: _NormalizedSessionSet,
    *,
    filter_fields: list[str],
    setup_snapshot: SetupSnapshot,
) -> dict[str, Any]:
    """What ✅ Add dataset stores for a normalized session set."""
    has_words = not read.words.empty
    schemas = {
        "words": norm.word_schema,
        "fixations": norm.fixation_schema,
        "raw_gaze": None,
    }
    return {
        "words": norm.words,
        "fixations": norm.fixations,
        "raw_gaze": pd.DataFrame(),
        "filter_fields": filter_fields,
        "composite_trial_columns": [],
        "schemas": schemas,
        # Share → Code reads the session set's folder from here, and loads
        # it with `load_multipleye` (`code_snippet.multipleye_source`).
        "source_recipe": {"schemas": {}, "steps": [], "multipleye": read.recipe},
        # The loader-built frames' names: MultiplEYE's own files carry no
        # identity columns.
        "column_names": {
            table: names.to_payload() for table, names in norm.column_names.items()
        },
        "dropped_columns": {
            "words": dropped_columns(read.words, keep=norm.keep_words)
            if has_words
            else [],
            "fixations": dropped_columns(read.fixations, keep=norm.keep_fix),
            "raw_gaze": [],
        },
        "setup": setup_snapshot.to_dict(),
    }


def _render_multipleye_setup(
    body: DeltaGenerator,
    s1: DeltaGenerator,
    *,
    active: bool,
    part: Callable[[str], DeltaGenerator],
) -> UploadResult:
    """Parts 2 and 3 and the footer for the MultiplEYE format.

    Part 2 reads the session set from a folder (a local install only) or from
    uploaded files; Recording setup comes after it, pre-answered from the
    session set's config (`_apply_multipleye_screen`). The frames normalize like
    any dataset's and finalize through `_finalize_wizard_dataset`, so a
    MultiplEYE dataset is stored, listed, edited and removed like any other.
    Its ``source_recipe["multipleye"]`` records where it came from, which is
    what Share → Code reproduces (`code_snippet.multipleye_source`)."""
    from_folder = _multipleye_files_choice(s1, active=active)
    read = (_multipleye_from_folder if from_folder else _multipleye_from_uploads)(
        s1, active=active
    )
    words_raw, fix_raw, screen = read.words, read.fixations, read.screen

    norm = _normalize_multipleye(read)
    problem = norm.problem
    words_norm, fixations_norm = norm.words, norm.fixations
    has_words = not words_raw.empty

    if active:
        _multipleye_read_summary(s1, read, norm)

    s_setup = part("setup")
    _apply_multipleye_screen(screen)
    if active and problem is None and not screen.missing():
        s_setup.caption(
            f"{ICONS['success']} Filled in from the session set's config. Check "
            "it below."
        )
    setup_snapshot = wizard_setup_step(
        s_setup,
        words_norm,
        fixations_norm,
        has_boxes=has_words,
        has_data=problem is None,
    )
    setup_blockers = [
        SETUP_GROUP_LABELS[g] for g, p in setup_snapshot.provenance.items() if p is None
    ]

    s6 = body.container()
    if problem is not None:
        if active:
            _wizard_footer(
                s6,
                disabled=True,
                setup_file=False,
                help_text=problem,
            )
        return UploadResult(
            empty_words_frame(),
            empty_fixations_frame(),
            pd.DataFrame(),
            words_raw,
            fix_raw,
            [problem],
        )

    filter_fields = ["genre", "session", "is_practice"]
    st.session_state["wizard_filter_fields"] = filter_fields
    column_names = norm.column_names
    uploads.stash_active_mapping("words", norm.word_schema, column_names.get("words"))
    uploads.stash_active_mapping(
        "fixations", norm.fixation_schema, column_names.get("fixations")
    )
    if active:
        st.session_state["_wizard_finalize_payload"] = _multipleye_finalize_payload(
            read, norm, filter_fields=filter_fields, setup_snapshot=setup_snapshot
        )
        _wizard_footer(
            s6,
            disabled=bool(setup_blockers),
            setup_file=False,
            on_add=_finalize_wizard_dataset,
            help_text="Answer Recording setup first: " + ", ".join(setup_blockers)
            if setup_blockers
            else "Store this dataset and switch to it.",
        )
        if setup_blockers:
            _still_needed(s6, "Recording setup: " + ", ".join(setup_blockers))
    return UploadResult(
        words_norm, fixations_norm, pd.DataFrame(), words_raw, fix_raw, []
    )


#: Every mapping line is one grid: the table's name column, then four equal
#: picker cells. A table maps on three short lines rather than two long ones —
#: six pickers to a line would leave each one too narrow to read the column
#: name it holds. The name column is wider than its uploader overlay (13.5%,
#: `styles.py`) on purpose: the gap reads as breathing room between the divider
#: and the first picker.
MAP_ROW_W = (0.155, *([0.845 / 4] * 4))

#: What each table maps, line by line. Line 1 is the same for every table —
#: what identifies a row — so the tables' IDs line up down the page; then the
#: table's own fields, grouped by what they describe. The word box (a format
#: radio plus four coordinate selects that lay themselves out) takes a line of
#: its own, in one wide cell.
MAP_LINES = {
    "fix": (
        ("trial", "participant", "text_id", "screen_id"),
        ("x", "y", "word_id"),
        ("timestamp", "duration", "fixation_id"),
    ),
    "words": (
        ("trial", "participant", "text_id", "screen_id"),
        ("word_id", "text", "line", "word_order"),
        ("box",),
    ),
    "raw_gaze": (
        ("trial", "participant", "text_id", "screen_id"),
        ("x", "y", "timestamp"),
        ("word_id", "text"),
        ("eye", "pupil_area", "pupil_diameter"),
        ("screen_index", "canvas_width", "canvas_height"),
    ),
}

#: Fields few datasets need, by table, and the `MAP_LINES` line each joins when
#: it is in use: the event column of a table that holds more than fixations,
#: and the letter or offset a fixation placed by Word ID landed on. Otherwise
#: they wait under the table's *More fields*, with its time units.
MORE_FIELD_LINES: dict[str, dict[str, int]] = {
    "fix": {"event_type": 2, "landing_letter": 3, "landing_offset": 3},
}


def map_lines(slug: str, shown: Collection[str]) -> tuple[tuple[str, ...], ...]:
    """``MAP_LINES[slug]`` with the `MORE_FIELD_LINES` fields in ``shown``
    added to the lines they belong on."""
    lines = [list(line) for line in MAP_LINES[slug]]
    for key, index in MORE_FIELD_LINES.get(slug, {}).items():
        if key in shown:
            lines.extend([] for _ in range(index + 1 - len(lines)))
            lines[index].append(key)
    return tuple(tuple(line) for line in lines if line)


def more_fields_shown(
    slug: str, prefix: str, proposal: Mapping[str, Any]
) -> frozenset[str]:
    """The `MORE_FIELD_LINES` fields to draw on the table's own lines: those
    detection (or a saved mapping) filled, and those a restored setup holds.

    A field the person picked under *More fields* stays there, so it does not
    jump out from under the pointer once picked.
    """
    touched = st.session_state.get(TOUCHED_FIELDS_KEY, ())
    shown = set()
    for key in MORE_FIELD_LINES.get(slug, {}):
        state_key = f"{prefix}_{key}"
        held = st.session_state.get(state_key)
        if proposal.get(key) or (
            held not in (None, "", NONE_OPTION) and state_key not in touched
        ):
            shown.add(key)
    return frozenset(shown)


def more_fields_label(slug: str, shown: Collection[str], *, units: bool) -> str:
    """The *More fields* fold's title: what is under it."""
    folded = [key for key in MORE_FIELD_LINES.get(slug, {}) if key not in shown]
    return more_fields_title(
        folded, time_fields=(2 if slug == "fix" else 1) * units, missing_codes=True
    )


#: The AOI block's reading measures, seven to a line under the same
#: name column (thirteen fields on one line would leave each select a
#: sliver). Shared with the ✏️ Edit dataset grid.
MEASURE_ROW_W = (0.155, *([0.845 / 7] * 7))
#: The measures, split into those two lines: durations and the count first,
#: then the flags, the regression count and the landing measures.
MEASURE_ROWS = (READING_MEASURE_KEYS[:7], READING_MEASURE_KEYS[7:])

#: The metadata rows' own two-cell grid — same name-column width as
#: every other table's row 1, one wide cell for the id-column + keep-fields
#: picker stack (there is nothing to split across several picker cells here).
META_ROW_W = (0.155, 0.845)


def _map_cells(
    block: DeltaGenerator,
    first_row: Sequence[DeltaGenerator],
    lines: Sequence[tuple[str, ...]],
) -> dict[str, Any]:
    """``{field: cell}`` over one table's mapping lines (`MAP_LINES`).

    ``first_row`` is the line the uploader sits in, already drawn; the others
    are drawn here, under it, in order — screen order is creation order, so a
    table's lines stay together whatever fills them first.
    """
    cells = dict(zip(lines[0], first_row[1:]))
    for keys in lines[1:]:
        # Top-aligned, like line 1: every title line is one height
        # (`mapping_ui.field_head`), so the selects line up and a caption under
        # one hangs below it instead of pushing its neighbours' selects down.
        row = block.columns(
            META_ROW_W if keys == ("box",) else MAP_ROW_W,
            gap="small",
            vertical_alignment="top",
        )
        cells.update(zip(keys, row[1:]))
    return cells


def _mapping_blocker_links(groups: list[Any]) -> tuple[list[str], dict[str, Any]]:
    """Markdown links in each error and their ordered, available control targets."""
    lines, targets = [], {}
    for label, prefix, issues in groups:
        links = []
        for issue in issues:
            anchor = f"sps-map-{prefix}-{issue.fields[0]}"
            targets[anchor] = [f"{prefix}_{field}" for field in issue.fields]
            links.append(f"[{issue.message}](#{anchor})")
            if (
                prefix == "col_map_fix"
                and len(issue.fields) > 1
                and "word_id" in issue.fields
            ):
                word = "sps-map-col_map_fix-word-id"
                targets[word] = ["col_map_fix_word_id"]
                links.append(f"[Map Word ID](#{word})")
        if links:
            lines.append(f"{label}: " + " · ".join(links))
    return lines, targets


def _mapping_focus_script(targets: dict[str, Any]) -> str:
    """Keyboard or pointer activation opens a collapsed section and focuses its field."""
    return """<script>
    (() => {
      const doc = window.parent.document;
      const targets = TARGETS;
      doc._spsMappingLinks?.abort();
      const handler = new doc.defaultView.AbortController();
      doc._spsMappingLinks = handler;
      doc.addEventListener("click", event => {
        const anchor = event.target.closest?.("a");
        const keys = anchor && targets[anchor.hash.slice(1)];
        if (!keys) return;
        const inputs = keys.map(key => doc.querySelector(
          ".st-key-" + key + "_cell input:not([type=hidden])"
        )).filter(Boolean);
        const input = inputs.find(node => node.getClientRects().length) || inputs[0];
        if (!input) return;
        event.preventDefault();
        for (let node = input.parentElement; node; node = node.parentElement) {
          if (node.tagName === "DETAILS") node.open = true;
        }
        doc.defaultView.requestAnimationFrame(() => {
          input.scrollIntoView({block: "center"});
          input.focus({preventScroll: true});
        });
      }, {capture: true, signal: handler.signal});
      window.addEventListener("pagehide", () => handler.abort(), {once: true});
    })();
    </script>""".replace("TARGETS", json.dumps(targets))


def _mark_add_attempted() -> None:
    """Record that **✅ Add dataset** was pressed on a still-incomplete wizard.

    The red state is deliberately not shown on arrival: a required field the
    user has not reached yet is *unfilled*, not wrong. It turns red only once
    they have asked for the dataset to be added.
    """
    st.session_state[ADD_ATTEMPTED_KEY] = True


def _wizard_name_header(host: DeltaGenerator, *, active: bool) -> None:
    """The dataset's name, its own numbered part.

    The name is what the whole dataset is *called*, so it belongs to neither
    the upload nor the mapping — it leads the wizard, in its own keyed box that
    `styles.py` sizes up.
    """
    if not active:
        return
    st.session_state.setdefault("wizard_dataset_name", default_dataset_name())
    box = host.container(key="wiz_name_box")
    name_help = "Shown in the dataset list so you can switch back to it."
    # Titled *Name* like ✏️ Edit dataset's field and the setup guide's card,
    # in the same dotted-underline form as *Description* below it.
    row_label(box, "Name", name_help)
    box.text_input(
        "Name",
        key="wizard_dataset_name",
        help=name_help,
        placeholder="Name this dataset",
        max_chars=DATASET_NAME_MAX_CHARS,
        # Streamlit 1.65: a cleared name is not committed — the last one stays.
        required=True,
        label_visibility="collapsed",
    )
    # Optional, and edited later on ✏️ Edit dataset.
    description_help = (
        f"Shown under the dataset's name on the {ICONS['view_data']} Data "
        "Management page."
    )
    # The title carries its help as the dotted underline, not a `?` icon.
    row_label(box, "Description", description_help)
    box.text_area(
        "Description",
        key="wizard_dataset_description",
        placeholder="Optional: the participants, the texts, the language.",
        help=description_help,
        label_visibility="collapsed",
        height=68,
        # Streamlit 1.65: read only when Add dataset runs, so no rerun per edit.
        on_change="ignore",
    )

    dataset_credit.credit_fields(box, st.session_state, "wizard_credit")


def _wizard_statuses() -> dict[str, wizard_shell.StepStatus]:
    """Each step's badge, derived from session state alone.

    Deliberately cheap and frame-free: it runs at the *top* of the wizard, before
    any step body renders, because every step's badge needs it up front. The
    one thing not in session state is this run's validation result, so
    `_wizard_problems_last` carries the previous run's — one run behind. Any
    widget interaction
    reruns the script, so a badge is never stale for longer than that, and the
    **gate** on *Add dataset* is computed from live values at the end, never from
    this.
    """
    from scanpath_studio.dataio import metadata as metadata_mod

    S = wizard_shell.StepStatus
    ss = st.session_state
    uploaded_any = _uploads_attached()
    # Default to "pending" so the mapping step doesn't claim to be done before a
    # single validation pass has run.
    problems = ss.get("_wizard_problems_last", ["pending"])
    trial_mapped = bool(
        ss.get("col_map_trial_unified")
        or ss.get("col_map_fix_trial")
        or ss.get("col_map_words_trial")
    )
    setup_answered = all(ss.get(_SETUP_MODE_KEYS[g]) for g in SETUP_GROUPS)
    # "fields" has no widgets of its own — it reads whichever per-table keep
    # picker(s) exist (`wizard_keep_<prefix>`, one per mapped table).
    fields_touched = any(
        ss.get(f"wizard_keep_{prefix}") for prefix in _WIZARD_MAPPING_PREFIXES
    )

    def required(*, done: bool) -> wizard_shell.StepStatus:
        if done:
            return S.DONE
        # ACTION ("blocked on something specific") only once there is data to act
        # on; before that the step is simply not started.
        return S.ACTION if uploaded_any else S.TODO

    statuses = {
        "name": S.DONE if (ss.get("wizard_dataset_name") or "").strip() else S.TODO,
        "identity": required(done=trial_mapped),
        "geometry": required(done=uploaded_any and not problems),
        "setup": required(done=setup_answered),
        # Optional until a table is actually attached. Reads the parsed
        # frame, not the uploader widget — the frame is what survives a rerun.
        "readers": (
            S.DONE if ss.get(metadata_mod.RAW_SESSION_KEY) is not None else S.OPTIONAL
        ),
        # "fields" is not a numbered part (its pickers sit under each table's
        # mapping) — the key stays for any bookkeeping that badges it by name,
        # and it's OPTIONAL so it never blocks "data" from reaching DONE below.
        "fields": S.DONE if fields_touched else S.OPTIONAL,
    }
    # "identity"/"geometry" are *sections* nested inside the "data" part, so it
    # aggregates them — a part is only DONE when every required section under
    # it is, and only once something has been uploaded at all.
    statuses["data"] = (
        S.DONE
        if uploaded_any and all(statuses[k] is S.DONE for k in ("identity", "geometry"))
        else required(done=False)
    )
    return statuses


#: The line between two upload blocks.
_BLOCK_GAP = '<div class="sps-wiz-blockgap"></div>'


def _uploads_attached() -> bool:
    """Whether any of the three table uploaders holds a file."""
    return any(
        st.session_state.get(f"{prefix}_upload") for prefix in _WIZARD_MAPPING_PREFIXES
    )


def _upload_box(
    host: DeltaGenerator,
    spec: _TableSpec,
    *,
    active: bool,
    notes_host: DeltaGenerator,
) -> pd.DataFrame:
    """One table's uploader, in its row's name column, and what it read."""
    # The size/type line `st.file_uploader` prints under its own dropzone
    # ("5GB per file • CSV, TSV, …") doesn't fit this narrow column —
    # `styles.py` hides it there, so it is appended to the help text, which
    # reaches both the title's hover tooltip and the uploader's own help.
    help_text = f"{spec.upload_help} {upload_types_note()}"
    # The title reads like every mapping field's — dotted underline, the
    # description on hover (`.sps-fhelp`) — instead of Streamlit's own label +
    # native (~1s) help tooltip. It shows the row's short name: the narrow
    # row-name column is too tight for "Fixations table(s)", which would
    # ellipsise. The accessible name and the uploader's own tooltip still carry
    # the full label and help.
    name, subtitle = title_parts(spec.label)
    row_label(host, name, help_text, emphasis=True, subtitle=subtitle)
    frame = uploads.read_uploaded_frame(
        uploader_label=spec.upload_label,
        upload_help=help_text,
        state_prefix=spec.prefix,
        multi=spec.multi,
        container=host,
        kind=spec.read_kind,
        raw_gaze=spec.slug == "raw_gaze",
        label_visibility="collapsed",
        messages=notes_host,
    )
    if frame.empty:
        if active:
            _file_format(host, notes_host, spec, frame)
        return frame
    # The upload parses only the columns the mapping needs, so the frame's own
    # width is the *plan*, not the file's. Count the header, which is what the
    # user is being asked to check against their export.
    n_columns = len(uploads.uploaded_header(spec.prefix)) or len(frame.columns)
    # A small caption, like the metadata tables' own "✓ N identified", not a
    # full-width banner. The preview trigger and the count sit in one `stats`
    # container (`styles.py` turns it into a packed flex row, the same trick
    # `railbtn_*` uses) rather than `st.columns` — a ratio-based column always
    # reserves its ratio's share of the row even once its content is
    # `width="content"`-sized, which would leave a gap between the icon-sized
    # button and the text.
    stats = host.container(key=f"wiz_upload_stats_{spec.prefix}")
    if active:
        # A popover, not a hover-only reveal: `st.dataframe`'s canvas grid
        # (glide-data-grid) sizes itself once at mount via ResizeObserver and
        # never recovers from mounting inside a zero-size/hidden box, so it
        # would stay blank even once "shown". Streamlit doesn't render a
        # popover's body at all until opened, so the grid always mounts
        # visible. Icon-only trigger, matching the rail's other icon-only
        # popovers (⇅, ✏️); its label names it for screen readers, and
        # `styles.py` clips it.
        preview = stats.popover(
            "Preview the first rows",
            icon=ICONS["preview"],
            width="content",
            wrap=True,
            help="Preview — first rows",
            key=f"iconpop_preview_{spec.prefix}",
        )
        preview.caption("First rows:")
        preview.dataframe(frame.head(), width="stretch", hide_index=True)
    # Two short lines, not one that has to wrap mid-count in this narrow
    # column — and no leading "✓", which reads as a stray mark on a line of
    # its own.
    counts = stats.container(key=f"wiz_upload_counts_{spec.prefix}")
    counts.caption(plural(len(frame), spec.noun))
    counts.caption(plural(n_columns, "column"))
    # A zip holding both EyeLink reports reads only the ones this row takes —
    # say which, and where the rest go. Drawn beside the row (`notes_host`),
    # not in this narrow column.
    for note in uploads.upload_zip_notes(
        st.session_state.get(f"{spec.prefix}_upload"),
        spec.read_kind,
        uploads.upload_text_format(spec.prefix),
    ):
        notes_host.caption(f"{ICONS['info']} {note}")
    if active:
        _file_format(host, notes_host, spec, frame)
    return frame


def _file_format(
    host: DeltaGenerator,
    notes_host: DeltaGenerator,
    spec: _TableSpec,
    frame: pd.DataFrame,
) -> None:
    """The *File format* menu under a table's upload, drawn too when the files
    could not be read, since a setting there may be why, and what beside the
    row suggests changing it."""
    files = _uploads(spec.kind)
    if not files or not all(files):
        return
    try:
        form = uploads.upload_text_format(spec.prefix)
    except ValueError:  # a setup file's setting; the read said so
        form = None
    table_options_ui.file_format_menu(
        host.container(key=f"wiz_upload_format_{spec.prefix}"),
        spec.prefix,
        files,
        kind=spec.read_kind,
        form=None if uploads.large_upload_waits(files, spec.prefix) else form,
    )
    if form is not None and len(frame.columns):
        columns = uploads.uploaded_header(spec.prefix) or list(frame.columns)
        table_options_ui.file_format_hints(
            notes_host, spec.prefix, files, columns=columns, form=form
        )


def _render_table_rows(
    s2: DeltaGenerator, sections_host: DeltaGenerator, *, active: bool
) -> tuple[WizardDraft, dict[TableKind, _TableRows]]:
    """Each table's block, in screen order: its uploader in the first row's
    name column and, once it holds a file, the rows its pickers fill in later.

    Each table's uploader sits in its row-name column, so the row — and its
    uploader — has to exist before we know whether that table has data. A
    table's rows are reserved right under its upload (a table's rows stay
    adjacent, not batched by kind) before the next table's begin; screen order
    is creation order, so they stay there whatever fills them first.

    All three uploads are read here, before *Extract IDs*
    (reserved at the top of ``s2``) fills in, so its Table picker can offer
    each table that holds a file. Fixations and Words go in ``s2``; Raw gaze's
    block follows it in ``sections_host``, the container ``s2`` sits in.
    """
    tables: dict[TableKind, TableDraft] = {}
    rows: dict[TableKind, _TableRows] = {}
    for kind in _SCREEN_ORDER:
        spec = _TABLES[kind]
        # The Fixations block always renders a visible block (its
        # `min-height`, `styles.py`) even with nothing uploaded, so each
        # later block needs the line above it.
        if kind is TableKind.WORDS:
            s2.markdown(_BLOCK_GAP, unsafe_allow_html=True)
        # Each block is its own keyed container so the uploader —
        # `position: absolute` inside it, see `styles.py` — can center against
        # the *whole* block's height, not just row 1's (which the uploader
        # itself is taller than, defeating `vertical_alignment="center"`).
        host = sections_host if kind is TableKind.RAW_GAZE else s2
        block = host.container(key=f"wiz_map_block_{spec.prefix}")
        if kind is TableKind.RAW_GAZE:
            block.markdown(_BLOCK_GAP, unsafe_allow_html=True)
        # Which export goes in this row.
        note = _row_note(block, spec)
        # Line 1: the identity line every table opens with (`MAP_LINES`).
        first_row = block.columns(MAP_ROW_W, gap="small", vertical_alignment="top")
        raw = _upload_box(
            first_row[0].container(key=f"wiz_map_upload_{spec.prefix}"),
            spec,
            active=active,
            notes_host=note,
        )
        tables[kind] = TableDraft(
            kind, raw, present=not raw.empty, proposal={}, schema={}
        )
        if raw.empty:
            continue
        shown = more_fields_shown(
            spec.slug, spec.prefix, _proposed(tables[kind]).proposal
        )
        cells = _map_cells(block, first_row, map_lines(spec.slug, shown))
        measures, extra = (), None
        if kind is TableKind.WORDS:
            # The two measure lines and the character-box line, reserved here
            # so they sit under the box row, whatever fills first.
            measures = tuple(
                block.columns(MEASURE_ROW_W, gap="small", vertical_alignment="top")
                for _ in MEASURE_ROWS
            )
            extra = block.container()
        more = _more_fields_fold(block, spec, shown, active=active)
        # Then the table's "Extra fields to keep" picker, and what cleaning
        # finds in the columns it reads.
        rows[kind] = _TableRows(
            block,
            cells,
            more=more,
            keep=block.container(),
            checks=block.container(),
            measures=measures,
            extra=extra,
            shown=shown,
        )
    draft = WizardDraft(
        words=tables[TableKind.WORDS],
        fixations=tables[TableKind.FIXATIONS],
        raw_gaze=tables[TableKind.RAW_GAZE],
    )
    return draft, rows


def _time_fields(spec: _TableSpec) -> list[tuple[str, str]]:
    """``(field, label)`` of each of the table's time fields, in the order its
    lines draw them."""
    units = UNIT_KEYS[TableKind(spec.read_kind or spec.slug)]
    order = [key for line in MAP_LINES[spec.slug] for key in line]
    timed = [
        (str(field["key"]), str(field["label"]))
        for field in spec.field_specs
        if unit_key(str(field["key"])) in units
    ]
    return sorted(
        timed, key=lambda item: order.index(item[0]) if item[0] in order else len(order)
    )


def _more_fields_fold(
    block: DeltaGenerator,
    spec: _TableSpec,
    shown: Collection[str],
    *,
    active: bool,
) -> DeltaGenerator:
    """The table's *More fields* fold, under its lines and level with its
    pickers. A plain container in the collapsed review panel, which is an
    expander already."""
    units = bool(_time_fields(spec))
    _, body = block.columns(
        [MAP_ROW_W[0], 1 - MAP_ROW_W[0]], gap="small", vertical_alignment="top"
    )
    label = more_fields_label(spec.slug, shown, units=units)
    return body.expander(label) if active else body.container()


def _map_more_fields(table: TableDraft, rows: _TableRows) -> None:
    """Fill the table's *More fields*: the `MORE_FIELD_LINES` fields not on its
    lines, the unit of each time field it maps, then its missing-value codes."""
    spec = table.spec
    hidden = [
        key for key in MORE_FIELD_LINES.get(spec.slug, {}) if key not in rows.shown
    ]
    timed = [
        (key, label)
        for key, label in _time_fields(spec)
        if isinstance(table.schema.get(key), str)
    ]
    slots = len(hidden) + len(timed) + 1
    if not timed and _time_fields(spec):
        rows.more.caption("Map a time column to set its unit here.")
    cells = [
        cell
        for _ in range(-(-slots // 4))
        for cell in rows.more.columns(4, gap="small", vertical_alignment="top")
    ]
    for cell, key in zip(cells, hidden):
        table.map_fields(cell, [key])
    for cell, (key, label) in zip(cells[len(hidden) :], timed):
        time_unit_picker(
            cell,
            prefix=spec.prefix,
            field_key=key,
            field_label=label.split(" (")[0],
            column=str(table.schema[key]),
            proposed=table.proposal,
        )
    table_options_ui.missing_codes_field(cells[slots - 1], spec.prefix)


def _render_metadata_uploads(meta_host: DeltaGenerator, *, active: bool) -> None:
    """The participant, trial and text metadata tables: three more rows of
    the same "left = upload, right = mapping" format Fixations/AOI/Raw gaze
    use above, under a small **Metadata** heading. Only while
    `active`: the collapsed *Data & mapping* review panel would otherwise
    build the same widget keys as the 🗂️ Data page's section.
    """
    if not active:
        return
    meta_host.markdown(_BLOCK_GAP, unsafe_allow_html=True)
    # Its own keyed container, not just `meta_host` directly —
    # `emphasis=True` alone would read as a fourth table name beside
    # Fixations/AOI/Raw gaze above it, rather than the section heading
    # for the three rows below it. `styles.py` gives this specific title
    # its own, more prominent look instead of adding a third
    # `row_label` style shared with (and so muddying) every
    # other caller. Confined to the left column (`META_ROW_W[0]`, same
    # split `_row_body` uses) and centered within it, rather than
    # spanning — and centering across — the whole row: this heading
    # belongs to the Participants/Trials/Texts *titles* below it, which
    # live in that same narrow column, not to the wide mapping side.
    meta_heading_row = meta_host.columns(
        [META_ROW_W[0], 1 - META_ROW_W[0]], gap="small"
    )
    meta_heading = meta_heading_row[0].container(key="wiz_map_meta_heading")
    row_label(
        meta_heading,
        "Metadata",
        "Optional tables with one row per participant, trial or text. "
        "Their columns work like fields in the data, in filters, the trial "
        "summary, trial sorting, inspection and export.",
        emphasis=True,
    )

    from scanpath_studio.dataio import metadata as metadata_mod

    for grain in metadata_mod.Grain:
        if grain is not metadata_mod.Grain.PARTICIPANT:
            meta_host.markdown(_BLOCK_GAP, unsafe_allow_html=True)
        block = meta_host.container(key=f"wiz_map_block_meta_{grain}")
        row = block.columns(META_ROW_W, gap="small")
        # What the table is for, until one is attached.
        if not st.session_state.get(metadata_mod.upload_key(grain)):
            row[1].caption(META_ROW_CAPTIONS[grain])
        # The wizard matches metadata once, after normalization has settled
        # composite IDs and the readings contributed by all three tables.
        render_metadata_section(
            grain,
            None,
            host=row[1],
            live_join=False,
            upload_host=row[0].container(key=f"wiz_map_upload_meta_{grain}"),
        )


#: The identity fields after Trial ID that Fixations and Words share a row
#: for: ``(field, label, noun counted, help)``.
_SHARED_IDS = (
    (
        "participant",
        "Participant ID",
        "participant",
        "The participant column, or several columns combined. Leave empty for "
        "a single participant (Fixations) or boxes shared by all participants "
        "(Words).",
    ),
    (
        "text_id",
        "Text ID",
        "text",
        "The text column, or several columns combined. If trial order was "
        "randomized, map your item column here, since `TRIAL_INDEX` only "
        "orders a participant's trials. Leave empty to use the Trial ID (a "
        "repeated trial keeps the same text). When the Trial IDs differ, a "
        "Words table with no Participant ID is matched to trials by this "
        "column.",
    ),
)

#: Each table's own fields after the shared identity line, in the order its
#: stored mapping keeps them. Word ID comes first in both: the fixations
#: table's says which AOI a fixation hit, the Words table's which AOI a row
#: *is* — different columns, same slot, both read as identity. Then the
#: table's own id (Fixation ID, Word text) and its features; the box is a
#: format radio plus four coordinate selects that lay themselves out on a line
#: of their own.
_OWN_FIELDS = {
    TableKind.FIXATIONS: (
        "word_id",
        "fixation_id",
        "x",
        "y",
        "timestamp",
        "duration",
        "landing_letter",
        "landing_offset",
        "event_type",
    ),
    TableKind.WORDS: ("word_id", "text", "line", "word_order", "box"),
}


def _map_core_tables(
    draft: WizardDraft,
    rows: dict[TableKind, _TableRows],
    counts_host: DeltaGenerator,
) -> None:
    """Fixations' and Words' pickers, into the cells reserved under each
    upload: the identity line the two share, then each table's own fields.

    No per-block validation warnings: a required field that is empty turns red
    in place the moment ✅ Add dataset is pressed, and is listed above it — a
    sentence below the row would be a third copy.
    """
    core = draft.core
    # Line 1: Trial ID · Participant ID · Text ID · Screen ID.
    disjoint_trials = _wizard_trial_step(core, rows)
    # Screen ID (multipart trials) — a simple per-table field, not a
    # composite like Trial/Participant/Text, so it goes straight through
    # `_map_section` rather than `_render_identity_field`. Screen order
    # (`screen_index`) has no field on this screen: order within a
    # multipart trial comes from it when it is mapped and from first
    # appearance when it is not (multipart.normalize_screen_identity), so
    # the column stays auto-detected.
    for table in core:
        table.map_fields(rows[table.kind].cells["screen_id"], ["screen_id"])
    for field_key, label, noun, help_text in _SHARED_IDS:
        _wizard_participant_text_step(
            field_key, label, noun, help_text, core=core, rows=rows
        )
    # A Words table with no Participant ID is stimulus-level and
    # attaches by Text ID when the trial ids differ, so disjoint trial ids
    # are no mapping error there: the join is stated (or refused) above
    # Add dataset instead.
    if disjoint_trials and draft.words.schema.get("participant"):
        counts_host.warning(disjoint_trials)
    for table in core:
        for key in _OWN_FIELDS[table.kind]:
            if key in rows[table.kind].cells:
                table.map_fields(rows[table.kind].cells[key], [key])
        _map_more_fields(table, rows[table.kind])
    if draft.words.present:
        _map_word_extras(draft.words, rows[TableKind.WORDS])


def _map_word_extras(words: TableDraft, rows: _TableRows) -> None:
    """The Words table's lines under its box: the reading measures, then the
    merge-characters switch."""
    # The reading measures, two lines named once. Each is an optional field
    # seeded from its EyeLink name, so an IA report maps them all without a
    # click and a report without them leaves the lines empty rather than
    # hiding them behind a switch. No name in the row's first column: on this
    # screen it holds the AOI uploader, centred on the whole block, and a
    # label there would print over the file card. Each field names its
    # measure.
    for row, keys in zip(rows.measures, MEASURE_ROWS):
        for cell, key in zip(row[1:], keys):
            words.map_fields(cell, [key])
    # Line 3 of the AOI block. One row per *character* is a fact about this
    # table, so the question sits with the fields that describe it, not in a
    # later section the user reads after they have stopped thinking about the
    # AOI file. Indented to where the pickers above start (`_row_body`), not
    # the row-name label — this line has no name of its own, it describes the
    # AOI table above it.
    # `_render_table_rows` reserves the Words table's extra line.
    assert rows.extra is not None
    aoi_extra = _row_body(rows.extra)
    if switch(
        aoi_extra,
        "toggle",
        "Merge character boxes into word boxes",
        key="wizard_aggregate_char_boxes",
        help="For a Words table with one row per *character* (e.g. Chinese "
        "or Japanese): merge the characters sharing a Trial ID and "
        "Word ID into one word box.",
    ):
        # Only relevant once aggregating — a table whose rows are grouped into
        # sub-screen blocks that each restart their own word numbering (e.g. a
        # comprehension question's answer blocks) needs to say so, or two
        # blocks' word 0 would silently merge into one box (see
        # data.aggregate_char_boxes).
        words.map_fields(aoi_extra, ["block"])
        return
    # Rows of one word at different positions are what the switch is for, so
    # it says so when the table has them.
    several = _c_words_with_several_boxes(
        words.raw, words.schema, frame_fingerprint(words.raw), _schema_key(words.schema)
    )
    if several:
        aoi_extra.caption(
            merge_boxes_hint(several, screen_mapped=bool(words.schema.get("screen_id")))
        )


def _estimate_canvas(draft: WizardDraft) -> tuple[int, int]:
    """The *Estimate from data* screen size for the mapped tables.

    The estimate needs canonical coordinates, and nothing is normalized yet —
    it projects the mapped geometry columns rather than hand over the raw
    upload, whose `IA_LEFT` / `CURRENT_FIX_X` it cannot read."""
    words = draft.words.raw if draft.words.present else None
    fixations = draft.fixations.raw if draft.fixations.present else None
    return c_estimate_canvas(
        words,
        draft.words.mapping(),
        fixations,
        draft.fixations.mapping(),
        (frame_fingerprint(words), frame_fingerprint(fixations)),
        (
            geometry_key(draft.words.mapping(), WORD_GEOMETRY_FIELDS),
            geometry_key(draft.fixations.mapping(), FIX_GEOMETRY_FIELDS),
        ),
    )


def _table_keep(d: TableDraft, kept: dict[TableKind, set[Any]]) -> frozenset[str]:
    """What ``d`` keeps beyond its mapping: the extra fields picked for it,
    for Words and Fixations also the columns normalization reads by name."""
    if d.kind is TableKind.RAW_GAZE:
        return frozenset(kept[d.kind])
    return frozenset(compute_keep_columns({}, keep_columns=kept[d.kind]))


def _source_tables(
    draft: WizardDraft,
    schemas: Schemas,
    kept: dict[TableKind, set[Any]],
    uploaded_columns: dict[str, set[str]],
    *,
    aggregated: bool,
) -> SourceTables:
    """The uploaded tables as normalization receives them, with what each
    keeps (`_table_keep`). A column outside ``uploaded_columns`` was made from
    the files' text. A table with no rows, or left out of the dataset (no
    mapping in ``schemas``), is left out."""
    return SourceTables(
        {
            d.kind: SourceTable(
                d.raw,
                _table_keep(d, kept),
                frozenset(map(str, d.raw.columns)) - uploaded_columns[d.kind.value],
            )
            for d in draft
            if d.present and schemas.get(d.kind)
        },
        aggregate_char_boxes=aggregated,
    )


def _uploads(kind: TableKind) -> list[Any] | None:
    """The files in ``kind``'s upload box, or ``None`` when one is not an
    upload (a test's stand-in frame)."""
    spec = _TABLES[kind]
    uploaded = st.session_state.get(f"{spec.prefix}_upload")
    files = list(uploaded) if spec.multi and uploaded else [uploaded]
    return files if all(hasattr(f, "getvalue") for f in files) else None


def _kept_upload(sources: SourceTables, draft: WizardDraft) -> KeptUpload | None:
    """How ✏️ Edit dataset will read the files behind ``sources`` again: each
    table's columns, what it keeps and the lines that derived columns from it.
    Its files, and what their read took as text, join it only when ✅ Add
    dataset is carried out (`_with_copied_files`), so a rerun of the add
    screen neither copies them nor plans their reads again. ``None`` when a
    table has no upload to copy."""
    tables = {}
    for kind, table in sources.tables.items():
        spec, files = _TABLES[kind], _uploads(kind)
        if files is None:
            return None
        tables[kind] = KeptTable(
            token=new_token(),
            # Every column the files' headers name, read once per file.
            columns=tuple(
                map(
                    str,
                    uploads.upload_header(
                        files if spec.multi else files[0],
                        multi=spec.multi,
                        kind=spec.read_kind,
                        form=uploads.upload_text_format(spec.prefix),
                    ),
                )
            ),
            multi=spec.multi,
            read_kind=spec.read_kind,
            keep=table.keep,
            derive=draft[kind].derive,
        )
    return KeptUpload(tables, sources.aggregate_char_boxes) if tables else None


def _with_copied_files(payload: dict[str, Any]) -> dict[str, Any]:
    """``payload`` with its copy holding the uploaded files, compressed, and
    the columns their read took as text, under a loading card that counts the
    files — or without a copy, when an upload box no longer holds a table's
    files."""
    kept = kept_upload(payload)
    if kept is None:
        return payload
    by_table = {kind: _uploads(kind) for kind in kept.tables}
    if any(files is None for files in by_table.values()):
        return {k: v for k, v in payload.items() if k != KEPT_UPLOAD_KEY}
    total = sum(len(files or ()) for files in by_table.values())
    done = 0
    tables = {}
    with loading.card(
        st.empty(), key="wizard_copy_files", title="Keeping a copy of the files"
    ):
        for kind, table in kept.tables.items():
            spec, files = _TABLES[kind], by_table[kind] or []
            as_text = uploads.upload_text_columns(
                files if spec.multi else files[0],
                spec.prefix,
                multi=spec.multi,
                kind=spec.read_kind,
                raw_gaze=spec.slug == "raw_gaze",
            )
            packed: list[PackedFile] = []
            for upload in files:
                progress.report(done, total, detail=str(upload.name))
                packed.extend(
                    pack_files((KeptFile(str(upload.name), upload.getvalue()),))
                )
                done += 1
            tables[kind] = replace(table, as_text=as_text, files=tuple(packed))
        progress.report(total, total)
    return {**payload, KEPT_UPLOAD_KEY: replace(kept, tables=tables)}


def _render_sticky_bar() -> None:
    """The add screen's top row, which stays put while the page scrolls: the
    title, the setup help, and the way out."""
    # ONE row, and it stays put while the page scrolls: the title, the
    # setup help, and the way out. Nothing else stacks above the wizard.
    #
    # Keyed so `styles.py` can pin it; the CSS is scoped to this key alone,
    # so only the add-dataset screen gets a sticky bar.
    bar = st.container(key="wiz_sticky_bar")
    # Help and Cancel sit together at the right, each as wide as its
    # label, so the help pill is not a long empty pill beside the way out.
    title_col, actions_col = bar.columns([7.2, 3.6], vertical_alignment="center")
    help_col = cancel_col = actions_col.container(
        horizontal=True,
        horizontal_alignment="right",
        vertical_alignment="center",
        gap="small",
    )
    title_col.markdown(
        '<div class="sps-wiz-title">Set up your dataset</div>',
        unsafe_allow_html=True,
    )
    # A requested guide draws outside the sticky bar so it can float beside the form.
    render_spotlight_wizard_guide()
    # One ❓ popover for the setup guide and the docs — a popover, not a
    # dialog, since it is a two-item chooser with no modal weight to it.
    # "Setup help", not "Help": the nav's ❓ Help is on screen too, and this
    # one holds only the setup guide and the loading-data docs.
    # Its two entries are menu rows — tertiary, icon + label, left-aligned
    # — and the same kind of control as each other: a content-width
    # button stacked over a stretched link button would read as two
    # unrelated widgets of two different widths.
    with help_col.popover(
        f"{ICONS['help']} Setup help",
        key=WIZARD_HELP_KEY,
        on_change="rerun",
        width="content",
    ):
        render_wizard_guide_button(st)
        # A real `link_button`, not an in-app navigation: it opens in a new
        # tab and so cannot lose an in-progress upload the way switching
        # views would — the same reason the leave prompt exists.
        st.link_button(
            "Read the import guide ↗",
            f"{build_info().docs_url}guides/loading-data/",
            icon=ICONS["docs"],
            type="tertiary",
            help=(
                "Learn which tables you can import, how to map their columns, and how to "
                "enter the recording setup."
            ),
        )
    # The way out, on the row that stays on screen.
    #
    # Checked by return value, not `on_click` — arms the same leave-prompt
    # the nav-triggered leave uses (opened just below, in this same run),
    # rather than calling `app.leave_add_data_wizard` straight away, which
    # would discard an in-progress upload with no confirmation at all. It
    # has to be the return-value form here: `app.main`'s hold-the-view
    # prologue closes a `dialogs.LeaveSetup` at the top of every run
    # whenever the nav is already on 🗂️ Data — true for the whole time the
    # wizard is open — so an `on_click` callback (which runs *before* that
    # prologue) would see it closed before it opened. Arming it here, after
    # the prologue has already run this pass, is what makes it stick.
    if cancel_col.button(
        "✕ Cancel",
        key="cancel_add_data",
        # Secondary: a filled button here would put the page's loudest
        # control on the way out, at the top, before anything is added.
        type="secondary",
        help="Leave the wizard and go back to the dataset you were on.",
        width="content",
    ):
        dialogs.arm(dialogs.LeaveSetup(VIEW_DATA))
    if isinstance(leave := dialogs.armed(), dialogs.LeaveSetup):
        _leave_prompt_dialog(leave.destination)


def _render_review_panel() -> DeltaGenerator:
    """The collapsed *Data & mapping* review panel, returned as the parts' body."""
    panel = st.expander(f"{ICONS['data_mapping']} Data & mapping", expanded=False)
    if panel.button(
        f"{ICONS['settings']} Change dataset / mapping",
        key="wizard_reconfigure",
        help="Re-open the setup wizard.",
    ):
        st.session_state["setup_complete"] = False
        st.rerun()
    return panel


@dataclass(frozen=True, eq=False)
class _Parts:
    """Draws the wizard's linear parts into ``body``.

    `wizard_shell.part` while the wizard is active — a one-line numbered
    headline, no expander — and `step_panel`'s bold heading in the collapsed
    *Data & mapping* review panel, which is itself an expander."""

    body: DeltaGenerator
    statuses: dict[str, wizard_shell.StepStatus]
    active: bool

    def __call__(
        self,
        step_id: str,
        *,
        trailing: Callable[[DeltaGenerator], object] | None = None,
    ) -> DeltaGenerator:
        step = wizard_shell.STEPS_BY_ID[step_id]
        status = self.statuses.get(step_id, wizard_shell.StepStatus.TODO)
        if self.active:
            # No status badge: on the headline a ⚠️ would only nag about a field
            # visible on the same screen.
            return wizard_shell.part(self.body, step, trailing=trailing)
        return wizard_shell.step_panel(self.body, step, status)


def _render_format_choice(s1: DeltaGenerator, *, active: bool) -> None:
    """*Dataset format*: your own tables or a MultiplEYE session set."""
    # Your own tables are mapped column by column; a MultiplEYE session set is
    # read the way the corpus lays it out, and branches off here. Drawn on every
    # run, collapsed review panel included, so the choice survives it. The
    # choice is experimental: without it there is one format, and no row.
    if not multipleye_format_enabled():
        st.session_state[_FORMAT_KEY] = FORMAT_GENERIC
    st.session_state.setdefault(_FORMAT_KEY, FORMAT_GENERIC)
    if multipleye_format_enabled():
        format_help = (
            "Your own tables: upload your words, fixations or raw gaze and map "
            "their columns. MultiplEYE session set: a session set exported by the "
            "MultiplEYE project, read from its folder or its files. Participants, "
            "trials and screens come from the file names, so there is nothing to "
            "map."
        )
        row_label(s1, "Dataset format", format_help)
        s1.segmented_control(
            "Dataset format",
            list(_FORMAT_LABELS),
            key=_FORMAT_KEY,
            required=True,
            format_func=_FORMAT_LABELS.__getitem__,
            disabled=not active,
            help=format_help,
            label_visibility="collapsed",
        )


def _render_upload_intro(s1: DeltaGenerator, *, active: bool) -> None:
    """*Start from*, then the note that opens the upload rows."""
    if active:
        _render_start_from(s1)
    # === Data tables & column mapping: intro note ======================================
    # The run-locally tip keeps its always-created container: a *conditional*
    # child here shifts the element tree mid-parse and Streamlit leaves a
    # greyed-out ghost of the whole upload group on screen.
    intro = s1.container()
    if not active or _uploads_attached():
        return
    # A small caption near the part title, not a boxed alert — the
    # three tables below say the same thing at their own titles' hover, this
    # is just the nudge to open with.
    guide = intro.container(
        key="wiz_upload_intro",
        horizontal=True,
        vertical_alignment="center",
        gap="small",
    )
    guide.caption(
        f"{ICONS['upload']} Upload at least one of **Fixations**, "
        f"**{WORDS_TABLE_LABEL}**, or "
        "**Raw gaze** below to get started.",
        width="content",
    )
    # Before the first upload, not only in the hover help: a file in another
    # format is refused by the browser without a word.
    intro.caption(f"{ICONS['info']} Accepted: {upload_types_note()}", width="content")
    app_url = str(st.context.url or "")
    if not is_loopback_url(app_url):
        # Said from this server's own state, as the About line and the FAQ
        # do: a self-hosted server may keep a recovery copy, and only the
        # online demo is Community Cloud.
        kept = "a recovery copy is kept there" if persistence_enabled() else "not kept"
        intro.markdown(
            f"{ICONS['tip']} Uploads are processed on the server this app "
            "runs on (Streamlit Community Cloud, for the online demo) and "
            f"{kept}. **Working with your own data?** Use the "
            f"[desktop app]({CITATION['desktop_url']}) ↗ (Windows, macOS, "
            "Linux). It keeps your data on your computer and handles larger "
            "datasets than this hosted copy. Or install it with pip:\n\n"
            "```bash\npip install scanpath-studio\nscanpath-studio\n```"
        )
        # A dropped connection can hand the page a new, empty session
        # mid-upload (see `wizard_watch`).
        intro.caption(f"{ICONS['info']} {HOSTED_CONNECTION_NOTE}", width="content")


class _MappedTables(NamedTuple):
    """The upload rows once drawn and mapped."""

    draft: WizardDraft
    rows: dict[TableKind, _TableRows]
    #: What the files themselves held, per table, before any derivation.
    uploaded_columns: dict[str, set[str]]
    #: Reserved under the tables' blocks for the metadata rows.
    meta_host: DeltaGenerator


def _render_tables_and_mapping(s1: DeltaGenerator, *, active: bool) -> _MappedTables:
    """The per-table upload and mapping rows, with *Extract IDs*
    above them."""
    # === Data tables & column mapping: per-table upload + mapping rows ================

    # This screen's dropdowns hold column names, so their option lists
    # get to be wider than the selects they drop from (see the docstring — it is
    # per-screen because the menu is portalled out of our DOM and cannot be
    # scoped any other way).
    s1.markdown(mapping_menu_css(), unsafe_allow_html=True)

    # Reserve-then-fill, in reading order: the tables' blocks, then under them
    # the warning that Fixations and Words share no Trial ID
    # (`_map_core_tables`).
    sections_host = s1.container()
    counts_host = s1.container()

    # No heading: the part title above already says what this is.
    s2 = sections_host.container()

    # *Extract IDs* is the first thing in this part — reserved
    # here (screen order is creation order) and filled in further down, once
    # the uploads below it have actually run and there is something to derive
    # from.
    derive_host = s2.container()
    derive_gap = s2.container()
    draft, rows = _render_table_rows(s2, sections_host, active=active)
    # After all three tables' blocks, so whatever `_render_metadata_uploads`
    # fills into it later lands under them, however late it runs.
    meta_host = sections_host.container()

    # Everything below renders even with nothing uploaded — every guard
    # tolerates all three tables being empty (the same guards the
    # raw-gaze-only path needs), so there is nothing to special-case.
    #
    # Fixations and Words are proposed from the files as uploaded: the columns
    # *Extract IDs* makes reach their identity fields through
    # `_derived_id_proposals`.
    draft = draft.with_table(_proposed(draft.words))
    draft = draft.with_table(_proposed(draft.fixations))
    # What the files themselves held — a mapped column outside it was made from
    # the file names, which Share → Code has to name (its loader has no such
    # step). Read before the derive step below adds its columns.
    uploaded_columns = {d.kind.value: set(map(str, d.raw.columns)) for d in draft}

    # Column derivation must run *before* the identifier pickers so the
    # derived columns are mappable below. It renders inline, not behind a
    # popover, and any non-empty table is reason enough to offer it — it
    # derives from any uploaded column. It *renders* above the uploads, into
    # `derive_host`/`derive_gap`, reserved before either row so screen order
    # puts it first regardless of fill order.
    if not draft.nothing_uploaded:
        # The same nudge the top of the part shows before anything is
        # uploaded, repeated here above *Extract IDs* — once one
        # table is in, this is the next thing on
        # screen, and a reader who uploaded only one of the three tables
        # still benefits from the reminder that each is optional on its own
        # but at least one is required.
        derive_host.caption(
            f"{ICONS['upload']} Each table is optional; the dataset needs at least one."
        )
        draft = _wizard_filename_derive(derive_host, draft)
        derive_gap.markdown(_BLOCK_GAP, unsafe_allow_html=True)

    if draft.core:
        _map_core_tables(draft, rows, counts_host)

    # Raw gaze is proposed after the derivation, so a derived column named like
    # one of its fields is proposed for it.
    draft = draft.with_table(_proposed(draft.raw_gaze))
    if draft.raw_gaze.present:
        # Its lines (`MAP_LINES`), with no Duration: raw gaze has no such concept.
        for key, cell in rows[TableKind.RAW_GAZE].cells.items():
            draft.raw_gaze.map_fields(cell, [key])
        _map_more_fields(draft.raw_gaze, rows[TableKind.RAW_GAZE])
    return _MappedTables(draft, rows, uploaded_columns, meta_host)


def _render_keep_pickers(
    draft: WizardDraft, rows: dict[TableKind, _TableRows]
) -> dict[TableKind, set[Any]]:
    """Each present table's "Extra fields to keep" picker. Returns the kept
    columns per table, and records the trial-filter conditions they hold."""
    # Each table's "Extra fields to keep" decision sits directly under that
    # table's own mapping, in the row reserved for it. Raw gaze's offers every
    # unmapped column as a plain extra: there is no raw-gaze equivalent of
    # `saccade_amplitude` common enough to earn a canonical name
    # (`data.normalize` carries the kept columns through,
    # `data._carry_extra_columns`).
    kept: dict[TableKind, set[Any]] = {d.kind: set() for d in draft}
    filter_fields: list[Any] = []
    for d in draft:
        if d.present:
            kept[d.kind], meta_fields = _wizard_table_keep_picker(rows[d.kind].keep, d)
            filter_fields += meta_fields
    # The same dest field (e.g. "difficulty") can legitimately come from two
    # tables — `_wizard_table_keep_picker` decides per table, so de-dup here,
    # order-preserving.
    st.session_state["wizard_filter_fields"] = list(dict.fromkeys(filter_fields))
    return kept


def _clean_tables(
    draft: WizardDraft,
    rows: dict[TableKind, _TableRows],
    kept: dict[TableKind, set[Any]],
) -> WizardDraft:
    """Say under each table what looks like a missing-value code and which rows
    repeat, record its settings in its mapping, and return the tables cleaned
    under them, for the checks further down. The conversion takes the tables as
    uploaded and cleans them itself."""
    for d in draft:
        if d.present:
            d.schema.update(format_settings(uploads.upload_text_format(d.spec.prefix)))
            cleaned = table_options_ui.check_rows(
                _row_body(rows[d.kind].checks),
                d.spec.prefix,
                d.kind,
                d.raw,
                d.schema,
                keep=_table_keep(d, kept),
            )
            draft = draft.with_table(replace(d, raw=cleaned))
    return draft


class _MappingProblems(NamedTuple):
    """What blocks ✅ Add dataset in the tables' mappings."""

    #: ``(title, prefix, issues)`` per table that can block the add.
    groups: list[Any]
    #: One line per blocking table.
    problems: list[str]
    #: Raw gaze's own issues, which leave it out beside the other tables.
    raw_gaze_problems: list[str]


def _mapping_problems(draft: WizardDraft) -> _MappingProblems:
    """Each present table's mapping blockers, recorded for the step badges."""
    issues = {
        d.kind: mapping_blockers(d.kind.value, d.schema) for d in draft if d.present
    }
    # Raw gaze holds up the add only as the dataset's one table; beside the
    # others a broken raw-gaze mapping leaves it out, with a warning.
    raw_gaze_problems = [issue.message for issue in issues.get(TableKind.RAW_GAZE, [])]
    groups = [
        (d.spec.title, d.spec.prefix, issues[d.kind])
        for d in draft
        if d.present and (d.kind is not TableKind.RAW_GAZE or not draft.core)
    ]
    problems = [
        f"{label}: " + "; ".join(issue.message for issue in found)
        for label, _, found in groups
        if found
    ]
    st.session_state["_wizard_problems_last"] = list(problems)
    return _MappingProblems(groups, problems, raw_gaze_problems)


def _render_setup_part(part: _Parts, draft: WizardDraft) -> SetupSnapshot:
    """The *Recording setup* part, pre-answered from a restored setup."""
    # "Recording setup" is its own numbered part.
    s_setup = part("setup")
    restored_setup = _restored_setup_snapshot()
    if restored_setup is not None:
        _apply_restored_setup(restored_setup)
        meta = st.session_state.get("_wizard_restored_meta") or {}
        source = meta.get("setup_source", meta.get("data_source"))
        s_setup.caption(
            f"{ICONS['success']} Filled in from "
            + (f"**{md_literal(source)}**" if source else "the setup")
            + ". Check it below."
        )

    return wizard_setup_step(
        s_setup,
        draft.words.raw,
        draft.fixations.raw,
        has_boxes=draft.words.present,
        estimate=partial(_estimate_canvas, draft),
        has_data=bool(draft.core),
    )


class _ImagesPart(NamedTuple):
    """The *Stimulus images* part's typed folder and pattern, and where the
    line of how many rows they find an image for goes."""

    typed: tuple[str, str]
    note: DeltaGenerator


def _render_images_part(part: _Parts, *, active: bool) -> _ImagesPart | None:
    """Part 4, *Stimulus images*, on a local install only."""
    # Part 4, *Stimulus images*: optional, last, and only on a local
    # install, where a folder path means something. ✏️ Edit dataset asks the
    # same question with the same fields. How many rows it finds an image for
    # needs the normalized tables, so that line is filled further down.
    if not (active and dataset_registry.local_filesystem_enabled()):
        return None
    s_images = part("images")
    images_typed = app.render_stimulus_images_fields(
        s_images, WIZARD_IMAGES_FOLDER_KEY, WIZARD_IMAGES_PATTERN_KEY
    )
    return _ImagesPart(images_typed, s_images.container())


def _render_case_hint(s6: DeltaGenerator, draft: WizardDraft) -> None:
    """The note when the two tables' ids differ only in case."""
    # Ids that differ only in case attach nothing, and neither the join's
    # own line below nor the error that refuses it can say why.
    hint = case_only_hint(
        draft.words, draft.fixations, lowercase_offered=_regex_derive_applied()
    )
    if hint:
        s6.warning(hint)


def _render_problems_footer(
    s6: DeltaGenerator,
    mapping: _MappingProblems,
    setup_blockers: Sequence[str],
) -> None:
    """The footer while the mapping still has blockers: the button that marks
    them, and the blockers, linked to their fields once the user has tried."""
    problems = mapping.problems
    # "I pressed Add and nothing happened" needs an answer before and
    # after the click — and for some blockers there is
    # nothing else to see: a raw-gaze-only upload whose trial id cannot
    # be mapped has no required field on screen to turn red, so with no
    # message at all the button is a dead end.
    #
    # So the problems are stated: in a quiet line under the button
    # from the start, and red, linked to their fields, once the user
    # has tried.
    attempted = bool(st.session_state.get(ADD_ATTEMPTED_KEY))
    if attempted:
        links, targets = _mapping_blocker_links(mapping.groups)
        for line in links:
            s6.error(line)
        embed_html_iframe(_mapping_focus_script(targets), height=0)
    # Enabled, not disabled. A disabled button cannot be *tried*,
    # and "red when you try to add with it empty" needs the attempt: the
    # click sets ADD_ATTEMPTED_KEY, which is what turns every unmapped
    # required row red on the rerun. It still cannot finalize — the
    # caller returns the problems either way.
    _wizard_footer(
        s6,
        disabled=False,
        on_add=_mark_add_attempted,
        help_text="Some required fields are still empty. Click to mark them in red.",
    )
    if setup_blockers:
        problems_line = [
            *problems,
            "Recording setup: " + ", ".join(setup_blockers),
        ]
    else:
        problems_line = problems
    _still_needed(s6, None if attempted else " · ".join(problems_line))


class _Sources(NamedTuple):
    """The tables as normalization receives them, and their mapping."""

    draft: WizardDraft
    sources: SourceTables
    schemas: dict[str, dict[str, Any] | None]


def _wizard_sources(
    draft: WizardDraft,
    rows: dict[TableKind, _TableRows],
    *,
    uploaded: WizardDraft,
    kept: dict[TableKind, set[Any]],
    uploaded_columns: dict[str, set[str]],
    raw_gaze_problems: list[str],
) -> _Sources:
    """Record the complete mapping and assemble the tables to convert, from
    ``uploaded``; the draft returned, which the notes below read, is ``draft``
    with the Words table's character boxes merged when that is on."""
    # Record the mapping so the Data Inspection tab shows it once the wizard is
    # collapsed (active=False) and the tabs render with this upload.
    wizard_schemas = {
        d.kind.value: dict(d.schema) if d.present else None for d in draft
    }
    for table, schema in wizard_schemas.items():
        uploads.stash_active_mapping(table, schema)

    # Char→word aggregation: collapse character-level AOIs to one box per word
    # using the final word mapping, before normalization (which expects one row
    # per word box). The conversion merges them itself, from the tables as
    # uploaded, which the dataset keeps for ✏️ Edit dataset; the merged table
    # here is for the warnings below.
    aggregated = draft.words.present and bool(
        st.session_state.get("wizard_aggregate_char_boxes")
    )
    # Raw gaze holds up the add only as the dataset's one table (`problems`
    # above); beside the others a broken mapping leaves it out of the dataset.
    if draft.raw_gaze.present and raw_gaze_problems:
        rows[TableKind.RAW_GAZE].block.warning(
            "Raw gaze ignored: " + "; ".join(raw_gaze_problems)
        )
        wizard_schemas["raw_gaze"] = None
    sources = _source_tables(
        uploaded, wizard_schemas, kept, uploaded_columns, aggregated=aggregated
    )
    if aggregated:
        characters, word_key = draft.words.raw, _schema_key(draft.words.schema)
        words_raw = _c_aggregate_char_boxes(
            characters, draft.words.schema, frame_fingerprint(characters), word_key
        )
        # A fresh copy out of the cache each rerun, named by its input.
        assign_derived(words_raw, "aggregate_char_boxes", characters, word_key)
        # A table with no identifiable words still carries its upload and mapping.
        draft = draft.with_table(replace(draft.words, raw=words_raw))
    return _Sources(draft, sources, wizard_schemas)


def _conversion_failed(
    s6: DeltaGenerator, exc: Exception, draft: WizardDraft, *, active: bool
) -> UploadResult:
    """Block the add when the pipeline rejects a complete mapping."""
    # The mapping is complete but the pipeline rejects the combination
    # (see uploads.mapping_failure_problem). Blocked exactly like an
    # incomplete one: the wizard stays up, ✅ Add dataset stays off, and
    # the review step's badge reads from `_wizard_problems_last`.
    problem = uploads.mapping_failure_problem(exc)
    st.session_state["_wizard_problems_last"] = [problem]
    st.session_state["_composite_trial_columns"] = None
    if active:
        s6.error(problem)
        _wizard_footer(s6, disabled=True, help_text=problem)
    return UploadResult(
        empty_words_frame(),
        empty_fixations_frame(),
        pd.DataFrame(),
        draft.words.raw,
        draft.fixations.raw,
        [problem],
    )


def _render_normalization_notes(s6: DeltaGenerator, draft: WizardDraft) -> None:
    """What normalization left out of the Words and Fixations tables, and
    files read as one participant."""
    # A complete mapping can still meet rows it cannot
    # use — a numeric column that did not parse (a decimal-comma export, a
    # text column picked as a coordinate), a row with no trial id. The load
    # carries on without them, so say which and what was done, where the
    # other blockers are: directly above ✅ Add dataset.
    for d in (draft.words, draft.fixations):
        if not d.present:
            continue
        schema = (
            fixation_word_mapping(d.schema, draft.words.schema)
            if d is draft.fixations
            else d.schema
        )
        for line in _c_normalization_issues(
            d.raw,
            schema,
            frame_fingerprint(d.raw),
            _schema_key(schema),
            d.spec.title,
        ):
            s6.warning(f"{ICONS['warning']} {line}")
    # Several files read as one participant, for the two tables of readings.
    for d in (draft.fixations, draft.raw_gaze):
        if d.present:
            for line in _c_unnamed_participant_issues(
                d.raw,
                d.schema,
                frame_fingerprint(d.raw),
                _schema_key(d.schema),
                d.spec.title,
            ):
                s6.warning(f"{ICONS['warning']} {line}")
    # The fixations' own say so among their normalization notes above.
    gaze = draft.raw_gaze
    if gaze.present and SCREEN_SIZE_KEY in gaze.schema:
        for line in _c_screen_fraction_issues(
            gaze.raw,
            gaze.schema,
            frame_fingerprint(gaze.raw),
            _schema_key(gaze.schema),
            gaze.spec.title,
        ):
            s6.warning(f"{ICONS['warning']} {line}")


def _render_pair_notes(
    s6: DeltaGenerator, words_norm: pd.DataFrame, fixations_norm: pd.DataFrame
) -> None:
    """How the normalized Words and Fixations tables join, and where they
    do not."""
    # Text Word IDs are matched across the two tables, so what the match
    # left on no word is said here too; the load's own warning reaches only
    # the terminal.
    for line in _text_word_id_issues(words_norm, fixations_norm):
        s6.warning(f"{ICONS['warning']} {line}")
    join = st.session_state.get(uploads.STIMULUS_JOIN_KEY)
    # A screen only one table has loads as it is, so it is said here rather
    # than blocking ✅ Add dataset.
    for line in _screen_gap_notices(
        words_norm,
        fixations_norm,
        words_noted=join is not None and bool(join.unmatched),
    ):
        s6.warning(f"{ICONS['warning']} {line}")

    # A Words table with no Participant ID is shared by the readings
    # of its texts, so say which key attached it — the trial ID or the Text
    # ID — and how many readings got boxes. A join that reaches none never
    # gets here: `normalize_pair` raised, and the error above blocks the add.
    if join is not None:
        # Anything worth acting on — readings without boxes, Text IDs that
        # disagree with their boxes' — is a warning, never the green caption.
        if join.needs_warning:
            s6.warning(f"{ICONS['warning']} {join.describe()}")
        else:
            s6.caption(f"{ICONS['confirm']} {join.describe()}")

    if _readers_do_not_line_up(words_norm, fixations_norm):
        # The trial-id check above compares trial ids alone, so a pair of
        # tables that share every trial but spell the readers differently
        # passes it — and every scanpath would then draw over no text.
        s6.warning(
            f"{ICONS['warning']} The two tables share Trial IDs but no participants, "
            "so every scanpath would be drawn without its text. Check that "
            "**Participant ID** names the same participants, spelled the same "
            "way, in both tables."
        )


def _render_add_footer(
    s6: DeltaGenerator,
    prepared: _Sources,
    converted: Converted,
    *,
    setup_snapshot: SetupSnapshot,
    setup_blockers: Sequence[str],
    blocked: bool,
) -> None:
    """Stash the finished dataset for ✅ Add dataset, and draw the footer."""
    draft, sources, wizard_schemas = prepared
    # Stash the assembled, already-normalized dataset for ✅ Add dataset,
    # which the footer carries out once the button has asked for it
    # (`_request_wizard_add`). A real st.file_uploader can swallow an inline
    # `if button:` click (the click reruns, the uploader re-renders, and the
    # handler is never reached); the request is session state, so it
    # outlives that extra run.
    st.session_state["_wizard_finalize_payload"] = {
        # The frames, the mapping and what it read, the columns left out,
        # the recipe Share → Code loads the files with, and the tables as
        # uploaded, which ✏️ Edit dataset converts again
        # (`source_tables.stored_entry`).
        **stored_entry(
            sources, wizard_schemas, converted, _kept_upload(sources, draft)
        ),
        "filter_fields": list(st.session_state.get("wizard_filter_fields", [])),
        # The geometry this dataset was set up with, plus how each group
        # came to be known — without it, switching to a stored upload would
        # leave the canvas on the previous source's monitor.
        "setup": setup_snapshot.to_dict(),
        # What *Start from → A dataset you added* copies besides the
        # mapping and the setup: how columns were derived, and which
        # extra fields were kept.
        WIZARD_CHOICES_FIELD: {
            "filename_derive": _filename_derive_section(),
            "keep_and_filter": _keep_and_filter_section(),
        },
    }
    for table, names in converted.names.items():
        uploads.stash_active_mapping(table, wizard_schemas.get(table), names)
    # Files attached, and none gave a row — each says why beside its own
    # upload. "Upload a table to get started" would contradict a page that
    # already holds some, so the button's reason says what is really
    # wrong, and is said above it too: a disabled button's hover is easy
    # never to find.
    rowless = draft.nothing_uploaded and _uploads_attached()
    rowless_reason = (
        "None of the uploaded tables has any rows to add. The message beside "
        "each upload says why."
    )
    if rowless:
        s6.warning(
            f"{ICONS['warning']} **{ICONS['confirm']} Add dataset** is off: "
            + rowless_reason
        )
    if summary := _c_position_summary(
        converted.fixations, frame_fingerprint(converted.fixations)
    ):
        s6.warning(
            summary + ". Rows without positions stay in the tables. "
            "[Review X mapping](#sps-map-col_map_fix-x) · [Review Y mapping](#sps-map-col_map_fix-y)"
        )
        embed_html_iframe(
            _mapping_focus_script(
                {
                    f"sps-map-col_map_fix-{axis}": [f"col_map_fix_{axis}"]
                    for axis in ("x", "y")
                }
            ),
            height=0,
        )
    # The two things you can do with a finished setup share one row — save
    # it for next time, or add it — the same on all three endings.
    _wizard_footer(
        s6,
        disabled=blocked,
        on_add=_finalize_wizard_dataset,
        help_text=(
            rowless_reason
            if rowless
            else f"Upload a Fixations, {WORDS_TABLE_LABEL} or Raw gaze table "
            "above to get started."
            if draft.nothing_uploaded
            else "Answer Recording setup first: " + ", ".join(setup_blockers)
            if setup_blockers
            else "Store this dataset and switch to it."
        ),
    )
    if setup_blockers and not draft.nothing_uploaded:
        _still_needed(s6, "Recording setup: " + ", ".join(setup_blockers))


def render_data_setup(*, active: bool) -> UploadResult:
    """The Add-dataset wizard: the numbered parts of `wizard_shell.STEPS`, in
    order, then the footer. The parts are what the setup guide targets.

    ``active`` is the guided wizard; ``active=False`` is the compact collapsed
    *Data & mapping* review panel, where `wizard_shell.step_panel` draws each
    step as a plain heading (that panel is itself an expander, and Streamlit
    forbids nesting one inside another).

    The wizard draws closed steps too, so their uploaded files remain available.
    """
    statuses = _wizard_statuses()
    if active:
        _render_sticky_bar()
        # No progress chips: the parts are linear, so there is nothing to flip
        # between and a chip row would be a menu with one path through it.
        body = st.container()
    else:
        body = _render_review_panel()

    # The linear parts. `part()` while the wizard is active — a one-line
    # numbered headline, no expander — and `step_panel`'s bold heading in the
    # collapsed *Data & mapping* review panel, which is itself an expander.
    part = _Parts(body, statuses, active)

    # The dataset's **name** is its own numbered part — it
    # names the whole thing, so it belongs to neither the upload nor the
    # mapping — rendered first since nothing after it makes sense without one.
    s_name = part("name")
    _wizard_name_header(s_name, active=active)

    s1 = part("data")
    _render_format_choice(s1, active=active)
    if st.session_state.get(_FORMAT_KEY) == FORMAT_MULTIPLEYE:
        return _render_multipleye_setup(body, s1, active=active, part=part)
    _render_upload_intro(s1, active=active)
    draft, rows, uploaded_columns, meta_host = _render_tables_and_mapping(
        s1, active=active
    )
    kept = _render_keep_pickers(draft, rows)
    uploaded_draft = draft
    draft = _clean_tables(draft, rows, kept)
    mapping = _mapping_problems(draft)
    problems = mapping.problems

    # No auto-detect summary card: every field shows its own state in place —
    # the ✨ flag and the select's tint say detected-or-not per row, and a
    # genuinely missing required field turns red and is listed above ✅ Add
    # dataset.

    # The participant, trial and text metadata tables render as three more
    # rows of this same part — they are uploads, and they belong with the
    # others. Called down here, after the identity pickers have resolved the
    # real mapping, so the join report reads the up-to-date
    # schema rather than the `{}` an earlier call would have had to use.
    _render_metadata_uploads(meta_host, active=active)

    setup_snapshot = _render_setup_part(part, draft)
    images = _render_images_part(part, active=active)

    # The foot of the wizard: warnings and, once the user has tried, the red
    # blockers sit *directly above* **Add dataset** — a blocker listed a screen
    # away from the control it blocks is a blocker the user reads after
    # clicking. Before a click, one quiet "Still needed" line sits under it.
    # The foot trails every part, not just the upload/mapping one.
    s6 = body.container()

    setup_blockers: list[str] = [
        SETUP_GROUP_LABELS[g] for g, p in setup_snapshot.provenance.items() if p is None
    ]
    setup_blockers += _scale_fractions_to_setup(draft, setup_snapshot)
    # `nothing_uploaded` is its own term (not folded into `problems`/
    # `setup_blockers`): a restored setup config can answer every group with
    # nothing uploaded, which must still block — there is nothing to add.
    blocked = draft.nothing_uploaded or bool(problems) or bool(setup_blockers)
    both = draft.words.present and draft.fixations.present

    if active and both:
        _render_case_hint(s6, draft)

    # No review table: every figure is stated where it is decided — row counts
    # beside each upload, the trial count under the trial picker
    # (`_wizard_trial_step`), the mapped column beside its own field, and each
    # setup value beside its provenance. Repeating them here would make a
    # second screen out of things the user has just read.

    # No status badges on the part headlines above. Before a click, one quiet
    # "Still needed" line under ✅ Add dataset names what blocks it, since the
    # empty fields may sit far up a long page. The click sets
    # `ADD_ATTEMPTED_KEY`, which turns every unmapped required row **red in
    # place** and lists them, linked, above the button. `blocked` gates
    # finalizing.

    if problems:
        if active:
            _render_problems_footer(s6, mapping, setup_blockers)
        st.session_state["_composite_trial_columns"] = None
        return UploadResult(
            empty_words_frame(),
            empty_fixations_frame(),
            pd.DataFrame(),
            draft.words.raw,
            draft.fixations.raw,
            problems,
        )

    prepared = _wizard_sources(
        draft,
        rows,
        uploaded=uploaded_draft,
        kept=kept,
        uploaded_columns=uploaded_columns,
        raw_gaze_problems=mapping.raw_gaze_problems,
    )
    draft = prepared.draft
    try:
        converted = uploads.convert_tables(prepared.sources, prepared.schemas)
    except Exception as exc:
        return _conversion_failed(s6, exc, draft, active=active)
    words_norm, fixations_norm = converted.words, converted.fixations

    if images is not None:
        app.render_stimulus_images_preview(
            images.note, *images.typed, (words_norm, fixations_norm)
        )

    if active:
        _render_normalization_notes(s6, draft)
        if both:
            _render_pair_notes(s6, words_norm, fixations_norm)
        _render_add_footer(
            s6,
            prepared,
            converted,
            setup_snapshot=setup_snapshot,
            setup_blockers=setup_blockers,
            blocked=blocked,
        )

    return UploadResult(
        words_norm,
        fixations_norm,
        converted.raw_gaze,
        draft.words.raw,
        draft.fixations.raw,
        [],
    )


# -----------------------------------------------------------------------------
# Main application
# -----------------------------------------------------------------------------
