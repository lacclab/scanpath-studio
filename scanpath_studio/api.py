"""Headless programmatic API for scanpath-studio.

The Streamlit app and this module share one pipeline (``data`` → ``measures``
→ ``plots``), so a figure produced here goes through the exact same builders as
the app and is pixel-identical *given the same settings*. The headless defaults
(``CANONICAL_FIGURE_DEFAULTS``) are the app's default *Scanpath* design —
fixations, saccades and the text — so a bare call draws the figure the app
opens on.
Typical use::

    import scanpath_studio as sps

    words, fixations = sps.load_scanpath_data("ia.csv", "fixations.csv")
    print(sps.list_trials(words, fixations))
    fig = sps.plot_scanpath(words, fixations, participant="p1", trial="t1")
    sps.save_figure(fig, "scanpath.html")   # or .png/.svg/.pdf (needs Chrome)

Every keyword accepted by :func:`plots.make_scanpath_figure` /
:func:`plots.make_scanpath_animation` can be overridden through
``plot_scanpath`` / ``animate_scanpath`` (e.g. ``show_heatmap=True``);
:func:`figure_options` lists them with their effective defaults. ``docs/agents.md``
is the task-oriented guide to this module for scripted / agent use.
"""

from __future__ import annotations

import difflib
import json
import logging
import math
import os
import sys
import warnings
import zipfile
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from dataclasses import field as dc_field
from functools import partial
from numbers import Integral
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any, NamedTuple, Self, assert_never, cast

import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio

# Install the bare-mode filter before importing modules that decorate cached
# functions. Inside the app Streamlit's diagnostics keep their normal behavior.
# Importing the API loads no Streamlit; the filter reads it only once
# something has loaded it.


def _streamlit_message(record: logging.LogRecord) -> bool:
    runtime = getattr(sys.modules.get("streamlit"), "runtime", None)
    if runtime is not None and runtime.exists():
        return True
    message = record.getMessage()
    return message != "No runtime found, using MemoryCacheStorageManager" and (
        "missing ScriptRunContext! This warning can be ignored when running in bare mode."
        not in message
    )


for _name in (
    "streamlit.runtime.caching.cache_data_api",
    "streamlit.runtime.scriptrunner_utils.script_run_context",
):
    logging.getLogger(_name).addFilter(_streamlit_message)

from .dataio import column_names as _cn  # noqa: E402
from .dataio import data as _data  # noqa: E402
from .dataio import text_files as _text_files  # noqa: E402
from .dataio.caller_frames import (  # noqa: E402
    TableLike,  # noqa: F401 - public table input alias
    TablesLike,
    as_dataframe,
    call_names,
    column_preview,
    draws_positions,
    list_screens,
    list_trials,  # noqa: F401
    named_in,
    named_out,
    require_normalized,
    resolve_trial,
    select_part,
)
from .dataio.column_names import ColumnNames  # noqa: E402
from .dataio.data_fields import (  # noqa: E402
    ALTERNATIVES,
    DELIMITER_KEY,
    DROP_REPEATED_KEY,
    ENCODING_KEY,
    FIELD,
    HEADER_KEY,
    MISSING_CODES_KEY,
    SCREEN_SIZE_KEY,
    SCREEN_SIZE_TABLES,
    TABLE_SETTING_KEYS,
    UNIT_KEYS,
    TableKind,
    TableName,
    column_fields,
)
from .dataio.data_fields import FIELDS as DATA_FIELDS  # noqa: E402
from .dataio.data_fields import Field as DataField  # noqa: E402
from .dataio.derive_rules import (  # noqa: E402
    Derivation,
    Derived,
    DeriveLike,
    check_all_used,
    derive_table,
    derived_schema,
    parse_derive,
)
from .dataio.experimental_setup import Provenance, SetupSnapshot  # noqa: E402

# Re-exported: the experimental EyeLink import (`constants.eyelink_import_enabled`).
from .dataio.eyelink import import_eyelink, load_eyelink  # noqa: E402, F401
from .dataio.item_annotations import (  # noqa: E402
    ANNOTATED_COLUMNS,
    FIXATIONS,
    WORDS,
    annotated_rules,
    annotated_table,
    highlighted_kinds,
    with_columns,
)
from .dataio.multipart import (  # noqa: E402
    SCREEN_ID,
    SCREEN_INDEX,
    DatasetCanvas,
    apply_trial_screens_manifest,
    extract_part,
    part_catalog,
    screen_canvas_size,
    screen_rows,
)

# Re-exported: what `add_dataset` and `remove_dataset` raise for a name that
# is already saved, or that is not.
from .dataio.persistence import (  # noqa: E402, F401
    StoredDatasetExistsError,
    StoredDatasetNotFoundError,
)
from .dataio.readings import fixation_range  # noqa: E402
from .dataio.setup_file import ImportSetup, SetupFileLike, read_setup_file  # noqa: E402
from .dataio.source_tables import (  # noqa: E402
    AGGREGATE_STEP,
    KEPT_UPLOAD_KEY,
    KeptFile,
    KeptTable,
    KeptUpload,
    file_columns,
    kept_for_copies,
    new_token,
    pack_files,
    read_as_text,
    recorded_lines,
)
from .dataio.table_cleaning import as_setting, without_codes  # noqa: E402
from .dataio.table_cleaning import missing_codes as read_codes  # noqa: E402
from .dataio.text_files import TextFormat  # noqa: E402
from .figures import chart_axes, corpus_style  # noqa: E402
from .figures import export as _export  # noqa: E402
from .figures import export_formats as _export_formats  # noqa: E402
from .figures.authoring import is_authored  # noqa: E402
from .figures.compared_readings import (  # noqa: E402
    ComparedReading,
    CompareScanpath,
    ReadingFiles,
)
from .figures.corpus_figures import (  # noqa: E402
    CORPUS_COLUMNS,
    OVERVIEW_SPREADS,
    individual_rows,
    make_corpus_overview_figure,
    make_density_scatter_figure,
    make_difference_profile_figure,
    make_distribution_figure,
    make_feature_scatter_figure,
    make_group_means_figure,
    make_landing_curve_figure,
    make_paired_bars_figure,
    make_progression_figure,
    make_ranked_groups_figure,
    make_small_multiples_figure,
    make_word_matrix_heatmap,
    make_word_profile_figure,
    make_word_rate_figure,
    trend_from_table,
)
from .figures.export import ExportOptions, annotate_figure, figure_text_style  # noqa: E402
from .figures.figure_defaults import (  # noqa: E402
    ANIMATION_FIGURE_PARAMS,
    CANONICAL_FIGURE_DEFAULTS,
    COMPARISON_FIGURE_PARAMS,
    REPLAY_ONLY_PARAMS,
    STATIC_FIGURE_PARAMS,
    animation_defaults,
    check_colorscales,
    expand_palette,
    figure_options,
    resolve_palette,
)
from .figures.figure_fields import (  # noqa: E402
    ComparisonWindow,
    comparison_window,
    fixation_window,
    parse,
    parse_all,
)
from .figures.figure_mode import Mode  # noqa: E402
from .figures.figure_output import (  # noqa: E402
    FigureOutput,
    Image,
    Interactive,
    PanelProof,
    PrintImage,
    Publication,
    Sizes,
    Video,
    figure_output,
)
from .figures.figure_style import (  # noqa: E402
    CHART_FONT_FAMILY,
    COMPARE_SIDE_LETTERS,
    FONT_FAMILY,
    MAX_COMPARE_SCANPATHS,
    PLOTLY_CONFIG,
    UNIFORM_COLOR_FIELD,
    comparison_palette_style,
)
from .figures.file_citation import stamp_file  # noqa: E402
from .figures.plots import (  # noqa: E402
    SCANPATH_LAYER_ORDER,
    FigureSettings,
    add_illustration_label,
    animation_clip_frame_ms,
    category_vocabulary,
    make_comparison_figure,
    make_scanpath_animation,
    make_scanpath_figure,
    parse_legend_spec,
    replay_page,
    resolve_trial_display_name,
    split_scanpath_layers,
    tagged_trace_layer,
)
from .figures.replay_frames import samples_in_fixation_window, timed_samples  # noqa: E402
from .shared import atomic_write  # noqa: E402
from .shared.build_info import BuildInfo  # noqa: E402
from .shared.constants import (  # noqa: E402
    DEFAULT_STIMULUS_IMAGE_PATTERN,
    EXPERIMENTAL_ENV_VAR,
    RECORDED_SACCADE_ENDS,
    carries_recorded_saccades,
    computed_measures_enabled,
    data_checks_enabled,
    drift_correction_enabled,
)
from .shared.file_lock import file_lock  # noqa: E402
from .shared.link_names import RENAMED_KEYWORDS  # noqa: E402
from .shared.updates import UpdateCheck  # noqa: E402

if TYPE_CHECKING:
    from .dataio.data_health import HealthFinding
    from .dataio.metadata import (
        Grain,
        MetadataTable,
        ParticipantMetadata,
        TextMetadata,
        TrialMetadata,
    )
    from .figures.saved_view import SavedView
    from .figures.view_request import Comparison


def build_authored_scanpath(
    text: str,
    events: pd.DataFrame | None = None,
    **layout_options: Any,  # noqa: ANN401 — layout_text's whole-number options
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Build normalized Words and Fixations frames from a hand-drawn scanpath.

    Args:
        text: The text to lay out as word boxes. Explicit line breaks are kept.
        events: The fixations, one row each, with the columns the app's *Draw a
            scanpath* table has (``fixation_id``, ``order_in_trial``, ``word_id``,
            ``x``, ``y``, ``duration_ms``). Left out, each word gets one fixation at its
            center.
        **layout_options: Passed to `authoring.layout_text` (``canvas_width``,
            ``margin``, ``character_width``, ``word_height``, ``line_height``, ``right_to_left``,
            and ``word_boxes``, a ``{word_id: (x, y, width, height)}`` of the words
            with a box of their own).

    Returns:
        The ``(words, fixations)`` frames, ready to plot.
    """
    from .figures.authoring import (
        AUTHORED_ATTR,
        DEFAULT_LAYOUT,
        authored_fixations,
        canvas_size,
        default_events,
        layout_text,
    )

    words = layout_text(text, **layout_options)
    if events is None:
        events = default_events(words)
    fixations = authored_fixations(words, events)
    screen = canvas_size(words, {**DEFAULT_LAYOUT, **layout_options})
    for frame in (words, fixations):
        frame.attrs[AUTHORED_ATTR] = True
        frame.attrs[RECORDED_SCREEN_ATTR] = screen
    return words, fixations


def sample_reading_draft(participant_id: str, trial_id: str) -> str:
    """One Sample data reading's paragraph as a drawing draft.

    The draft holds the paragraph in the lines the reader saw and the reader's
    fixations, as the app's *Draw a scanpath* opens it from **Draw this
    reading** or **Start from a Sample data reading**. Edit the JSON, then plot
    it with `load_authored_scanpath`, render it with the CLI's ``--authoring``,
    or open it in the app with **Load a saved draft**. The first call downloads
    the sample data (see `load_sample_data`). Text and fixations come from
    OneStop, so cite it when you publish a drawing made from them.

    Args:
        participant_id: The reader, as in `list_trials` of `load_sample_data`.
        trial_id: The trial, with or without the reader's ID in front:
            ``l7_183_2_2_5_Ele`` or ``2_2_5_Ele``.

    Returns:
        The draft, as the JSON the app's **Download draft (JSON)** saves.

    Raises:
        ValueError: The Sample data has no such reading.
        OSError: The sample data is not downloaded yet and the download failed.
    """
    from .dataio.datasets import download_sample_data
    from .figures.authoring import authoring_json
    from .figures.authoring import sample_reading_draft as _draft

    download_sample_data()
    text, layout, events = _draft(participant_id, trial_id)
    return authoring_json(text, events, layout=layout)


def load_authored_scanpath(
    source: str | Path,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Load every trial in a drawing draft as normalized Words and Fixations.

    Use `list_trials(words, fixations)` to see the participant and trial IDs.
    Pass `participant=` and `trial=` to `plot_scanpath` to draw one reading.

    Args:
        source: The JSON the app's **Download draft (JSON)** saves on *Draw a
            scanpath*: its path, or its text.

    Returns:
        The ``(words, fixations)`` frames. Each trial's timestamps start at zero.
        The optional ``trial_name`` and ``condition`` columns appear when supplied.
    """
    from .figures.authored_trials import parse_trials, trial_canvas, trial_frames

    raw = str(source)
    if raw.lstrip().startswith("{"):
        payload = raw
    else:
        payload = Path(source).read_text(encoding="utf-8")
    trials = parse_trials(payload)
    frames = trial_frames(trials)
    screen = trial_canvas(trials)
    for frame in frames:
        frame.attrs[RECORDED_SCREEN_ATTR] = screen
    return frames


# ---------------------------------------------------------------------------
# Schema diagnostics
#
# `data.validate_*_schema` says *what* is missing ("missing Trial ID"). A caller
# scripting against an unfamiliar table also needs *why*: which column names
# auto-detection looked for, which columns the table actually has, and the exact
# override to pass. The fields, what each table requires and the candidates come
# from `data_fields`; what is added here is how the API names each table.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _SchemaSpec:
    title: str
    noun: str
    param: str


_SCHEMA_SPECS: dict[TableKind, _SchemaSpec] = {
    TableKind.WORDS: _SchemaSpec("Words", "words", "word_schema"),
    TableKind.FIXATIONS: _SchemaSpec("Fixations", "fixations", "fixation_schema"),
    TableKind.RAW_GAZE: _SchemaSpec("Raw gaze", "raw gaze", "raw_gaze_schema"),
}


def _required_fields(kind: TableName) -> list[DataField]:
    """The fields whose absence makes ``data.validate_*_schema`` fail."""
    return [f for f in DATA_FIELDS[TableKind(kind)] if f.required is not None]


def _alternative_groups(kind: TableName) -> tuple[tuple[str, ...], ...]:
    """The groups of which one must be complete (the word box's two encodings)."""
    either = ALTERNATIVES.get(TableKind(kind))
    return tuple(either.groups.values()) if either else ()


class _EmptyReplayError(ValueError):
    """A reading has no events or timed samples to replay."""


class SchemaError(ValueError):
    """A table whose columns don't resolve onto the canonical fields.

    Still a ``ValueError`` with the same message, so ``except ValueError``
    callers are unaffected. The parts are kept apart for the CLI, whose
    users cannot pass ``word_schema=``: it keeps :attr:`detail` and replaces
    :attr:`hint` — the API-vocabulary "pass ``word_schema={…}``" line — with its
    own ``--word-schema`` one, built from :attr:`mapping` (the mapping skeleton,
    ``None`` when the fix is to correct a mapping rather than write one)."""

    def __init__(
        self,
        lines: list[str],
        hint: str,
        *,
        param: str,
        mapping: dict[str, Any] | None = None,
    ) -> None:
        self.detail = "\n".join(lines)
        self.hint = hint
        self.param = param
        self.mapping = mapping
        super().__init__(f"{self.detail}\n{hint}")


def _schema_skeleton_mapping(kind: TableName, schema: dict[str, Any]) -> dict[str, Any]:
    """What was detected, ``'<column>'`` for the rest. An explicit schema
    replaces auto-detection wholesale, so every required key has to be in it —
    not just the ones that failed."""
    keys = [f.key for f in _required_fields(kind)]
    if groups := _alternative_groups(kind):
        # Suggest whichever coordinate convention is closest to complete; a tie
        # goes to the first (the word box's origin + size).
        best = min(
            groups,
            key=lambda group: sum(1 for key in group if not schema.get(key)),
        )
        keys += [key for key in best if key not in keys]
    return {key: schema[key] if schema.get(key) else "<column>" for key in keys}


def _schema_skeleton(kind: TableName, schema: dict[str, Any]) -> str:
    """:func:`_schema_skeleton_mapping` as a copy-pasteable Python literal."""
    items = ", ".join(
        f"{key!r}: {value!r}"
        for key, value in _schema_skeleton_mapping(kind, schema).items()
    )
    return "{" + items + "}"


def _schema_columns(schema: dict[str, Any]) -> list[tuple[str, str]]:
    """``(schema key, column name)`` for every column a mapping names.

    Multi-column (composite) mappings — the trial / participant / text id may be
    a list, see :func:`data.trial_id_series` — expand to one pair per column."""
    pairs: list[tuple[str, str]] = []
    for key, value in column_fields(schema).items():
        if value is None:
            continue
        if isinstance(value, (list, tuple, set)):
            pairs.extend((key, str(col)) for col in value)
        else:
            pairs.append((key, str(value)))
    return pairs


def _check_mapped_columns(
    kind: TableName, frame: pd.DataFrame, schema: dict[str, Any]
) -> None:
    """Reject a schema that maps a column the table doesn't have.

    Only reachable with a caller-supplied schema — auto-detection only ever
    picks columns that exist. Without this check a mistyped mapping raises a
    bare ``KeyError: '<column>'`` from inside ``normalize``."""
    spec = _SCHEMA_SPECS[TableKind(kind)]
    present = {str(c) for c in frame.columns}
    missing = [(key, col) for key, col in _schema_columns(schema) if col not in present]
    if not missing:
        return
    plural = "" if len(missing) == 1 else "s"
    lines = [
        f"{spec.title} schema maps {len(missing)} column name{plural} the "
        f"{spec.noun} table doesn't have:"
    ]
    for key, column in missing:
        close = difflib.get_close_matches(column, sorted(present), n=3, cutoff=0.6)
        hint = f" (closest: {', '.join(repr(c) for c in close)})" if close else ""
        lines.append(f"  - {spec.param}[{key!r}] = {column!r}: no such column{hint}")
    lines.append(
        f"Columns present in the {spec.noun} table ({len(frame.columns)}): "
        f"{column_preview(frame)}"
    )
    raise SchemaError(
        lines,
        f"api.propose_schema(table, {kind!r}) returns the auto-detected mapping to "
        "start from.",
        param=spec.param,
    )


def _known_schema_keys(kind: TableName) -> set[str]:
    """Every key a ``kind`` column mapping can set."""
    table = TableKind(kind)
    settings: set[str] = {SCREEN_SIZE_KEY} if table in SCREEN_SIZE_TABLES else set()
    settings |= UNIT_KEYS[table] | TABLE_SETTING_KEYS
    return {f.key for f in DATA_FIELDS[table]} | {"block"} | settings


def _unknown_schema_keys(kind: TableName, schema: dict[str, Any]) -> list[str]:
    """The keys of ``schema`` that name no field (``x_pos`` for ``x``)."""
    known = _known_schema_keys(kind)
    return [key for key in schema if key not in known]


def _schema_error(
    kind: TableName,
    frame: pd.DataFrame,
    schema: dict[str, Any],
    problems: list[str],
    *,
    explicit: bool = False,
) -> SchemaError:
    """Build the ``ValueError`` for a table whose canonical fields don't resolve.

    Names every canonical field that could not be resolved, the candidate column
    names auto-detection tried for it, the columns the table actually has, and
    the explicit mapping to pass instead. ``explicit`` marks a schema the caller
    supplied — nothing was auto-detected, so the message points at the keys
    missing from *their* mapping rather than at failed detection."""
    spec = _SCHEMA_SPECS[TableKind(kind)]
    param = spec.param
    lines = [f"{spec.title} column mapping problems: {'; '.join(problems)}"]
    if sheet := frame.attrs.get("source_worksheet"):
        lines.append(
            f"Read worksheet {sheet!r}. Put the data sheet first or export it as CSV."
        )
    unknown = _unknown_schema_keys(kind, schema) if explicit else []
    if unknown:
        import difflib

        known = sorted(_known_schema_keys(kind))
        for key in unknown:
            close = difflib.get_close_matches(key, known, n=1) or [
                k for k in known if key.startswith(f"{k}_") or key.endswith(f"_{k}")
            ]
            hint = f" — did you mean {close[0]!r}?" if close else ""
            lines.append(f"{param} has a key that is not a field: {key!r}{hint}")
        lines.append(f"Fields: {', '.join(known)}")

    if explicit:
        bullets = [
            f"  - {f.required} ({param} key {f.key!r}): not set in the {param} you "
            f"passed. Auto-detection (used when {param} is omitted) looks for: "
            f"{', '.join(f.candidates)}"
            for f in _required_fields(kind)
            if not schema.get(f.key)
        ]
    else:
        bullets = [
            f"  - {f.required} ({param} key {f.key!r}): no column matched. "
            f"Looked for: {', '.join(f.candidates)}"
            for f in _required_fields(kind)
            if not schema.get(f.key)
        ]
    groups_missing = [
        (group, [key for key in group if not schema.get(key)])
        for group in _alternative_groups(kind)
    ]
    # A group requirement only fails when *every* alternative is incomplete.
    if groups_missing and all(missing for _, missing in groups_missing):
        alternatives = " or ".join(
            f"({', '.join(group)})" for group, _ in groups_missing
        )
        detail = "; ".join(
            f"({', '.join(group)}) is missing {', '.join(missing)}"
            for group, missing in groups_missing
        )
        unresolved = dict.fromkeys(
            key for _, missing in groups_missing for key in missing
        )
        looked = " | ".join(
            f"{key}: {', '.join(FIELD[TableKind(kind), key].candidates)}"
            for key in unresolved
        )
        looked_label = "Auto-detection looks for" if explicit else "Looked for"
        bullets.append(
            f"  - {ALTERNATIVES[TableKind(kind)].label} ({param} keys): need either "
            f"{alternatives} — {detail}.\n      {looked_label} → {looked}"
        )
    if bullets:
        lines.append(
            f"Missing from the {param} you passed:"
            if explicit
            else f"Could not find these columns in the {spec.noun} table:"
        )
        lines.extend(bullets)
    resolved = ", ".join(
        f"{key}={value!r}"
        for key, value in schema.items()
        if value is not None and key not in unknown
    )
    lines.append(
        f"Fields the {param} does set: {resolved or '(none)'}"
        if explicit
        else f"Fields that did resolve: {resolved or '(none)'}"
    )
    lines.append(
        f"Columns present in the {spec.noun} table ({len(frame.columns)}): "
        f"{column_preview(frame)}"
    )
    if not explicit:
        lines.append(
            "Matching ignores case and separators (IA_LEFT == ia_left == 'Ia Left') "
            "and takes the first candidate that matches; failing that, a vendor "
            "prefix or suffix on a known name (AOI_LEFT, LEFT_px) is tried next, "
            "accepted only when exactly one column qualifies."
        )
    hint = (
        f"An explicit {param} replaces auto-detection wholesale, so it needs every "
        f"required key, e.g. {param}={_schema_skeleton(kind, schema)} — "
        f"api.propose_schema(df, {kind!r}) returns the auto-detected mapping."
        if explicit
        else f"To override auto-detection pass the full mapping, e.g. "
        f"{param}={_schema_skeleton(kind, schema)} — "
        f"api.propose_schema(df, {kind!r}) returns what was detected."
    )
    return SchemaError(
        lines, hint, param=param, mapping=_schema_skeleton_mapping(kind, schema)
    )


def propose_schema(
    table: TablesLike,
    kind: str = "words",
    *,
    derive: DeriveLike | None = None,
    encoding: str | None = None,
    delimiter: str | None = None,
    header: bool = True,
) -> dict[str, Any]:
    """Find the column mapping auto-detection would use for a raw table.

    It is the mapping [`load_scanpath_data`][scanpath_studio.api.load_scanpath_data]
    infers, so it is the place to start when detection got a field wrong or could not
    find one: edit the dict and pass it back as ``word_schema=`` or ``fixation_schema=``.

    Args:
        table: A raw, not yet normalized table: a DataFrame, a path, a glob or a list of
            paths, as the loader takes.
        kind: ``"words"``, ``"fixations"`` or ``"raw_gaze"``.
        derive: Columns to make from the file names first, as
            [`load_scanpath_data`][scanpath_studio.api.load_scanpath_data]'s
            ``derive`` makes them, so the mapping can name them.
        encoding: The encoding of text files, as ``load_scanpath_data`` takes it. It
            is part of the mapping returned, as are the two below when given.
        delimiter: What separates the columns of text files.
        header: ``False`` when the first row of text files holds data.

    Returns:
        ``{canonical field: source column}``, with ``None`` for a field it could not
            find.

    Examples:
        ```python
        schema = sps.propose_schema("ia.csv", "words")
        schema["trial"] = "TRIAL_LABEL"
        words, fixations = sps.load_scanpath_data(
            "ia.csv", "fix.csv", word_schema=schema
        )
        ```
    """
    if kind not in _SCHEMA_SPECS:
        raise ValueError(
            f"Unknown kind {kind!r}; choose one of {', '.join(_SCHEMA_SPECS)}."
        )
    settings = _table_settings(
        missing_codes=None,
        drop_repeated_rows=False,
        encoding=encoding,
        delimiter=delimiter,
        header=header,
    )
    frame = as_dataframe(
        table,
        _SCHEMA_SPECS[TableKind(kind)].noun,
        kind=kind if kind in ("words", "fixations") else None,
        text_format=_text_format(None, settings),
    )
    rules = parse_derive(derive)
    derived = derive_table(frame, TableKind(kind), rules)
    check_all_used(rules, {TableKind(kind): derived})
    return _with_settings(derived_schema(None, derived, kind), settings)


#: The column vocabularies a loader can return frames in.
NAMES_SOURCE = "source"
NAMES_CANONICAL = "canonical"


class ScanpathData(tuple[pd.DataFrame, pd.DataFrame]):
    """The ``(words, fixations)`` frames ``load_scanpath_data`` returns, with their names.

    It is a tuple, so ``words, fixations = load_scanpath_data(…)`` unpacks it, and
    ``.words`` / ``.fixations`` name the two frames. ``column_names`` holds the
    dataset's own name for every canonical column, per table: ``{"words": ColumnNames,
    "fixations": ColumnNames}``.

    With ``names="source"`` (the default) the frames' columns are the dataset's own
    names and each frame carries its map, so any API function takes it, sliced, filtered
    or copied. After a merge that drops frame metadata, pass
    ``column_names=data.column_names`` to the figure builder. With ``names="canonical"`` they are
    the internal names, the same for every dataset.
    """

    column_names: dict[str, ColumnNames]

    def __new__(
        cls,
        words: pd.DataFrame | None,
        fixations: pd.DataFrame | None,
        column_names: Mapping[str, ColumnNames] | None = None,
    ) -> Self:
        # A loader given one table leaves the other ``None``; the tuple's element
        # type names the frames a load of both returns.
        frames = cast("tuple[pd.DataFrame, pd.DataFrame]", (words, fixations))
        data = cast("Self", super().__new__(cls, frames))
        data.column_names = dict(column_names or {})
        for table, frame in (("words", words), ("fixations", fixations)):
            if table in data.column_names:
                data.column_names[table] = data.column_names[table].with_layout(frame)
        return data

    def __getnewargs__(
        self,
    ) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, ColumnNames]]:
        return (self[0], self[1], self.column_names)

    @property
    def words(self) -> pd.DataFrame:
        return self[0]

    @property
    def fixations(self) -> pd.DataFrame:
        return self[1]

    def explain_fixation(
        self, participant: str, trial: str, order: int, *, screen: str | None = None
    ) -> dict[str, Any]:
        """Inspect a recorded fixation by its one-based parent trial order.

        Load with `include_source_cells=True` to keep original inputs and row numbers.
        The report describes file records after parsing, with the header excluded.
        """
        from .dataio.fixation_source import explain

        words = _cn.to_canonical_frame(self.words)
        fixations = _cn.to_canonical_frame(self.fixations)
        words, fixations, _, _, _ = select_part(
            words, fixations, participant, trial, screen
        )
        match = fixations.loc[fixations["order_in_trial"].eq(order)]
        if len(match) != 1:
            raise ValueError(
                f"No single fixation has order {order} on this reading and screen."
            )
        return explain(
            match.iloc[0], words, self.column_names.get("fixations", ColumnNames())
        )


def _check_names_choice(names: str) -> None:
    if names not in (NAMES_SOURCE, NAMES_CANONICAL):
        raise ValueError(
            f'names must be "{NAMES_SOURCE}" (the dataset\'s own column names) '
            f'or "{NAMES_CANONICAL}" (the internal ones), got {names!r}.'
        )


def _table_names(
    given: dict[str, Any] | None, table: str, carried: ColumnNames | None
) -> ColumnNames | None:
    """``table``'s own map for a call — from ``column_names=`` when given, else
    what its frame carried. A word option is read in the words table's names
    first: the merged map gives a shared column (``word_id``) the fixations'."""
    if given and table in given:
        names = given.get(table)
        if names is None:
            return None
        return (
            names if isinstance(names, ColumnNames) else ColumnNames.from_payload(names)
        )
    return carried


def load_scanpath_data(
    words: TablesLike | None = None,
    fixations: TablesLike | None = None,
    *,
    word_schema: dict[str, Any] | None = None,
    fixation_schema: dict[str, Any] | None = None,
    trial_screens_manifest: dict[str, Any] | None = None,
    image_root: str | Path | None = None,
    image_pattern: str = DEFAULT_STIMULUS_IMAGE_PATTERN,
    keep_columns: Iterable[str] | None = None,
    eye: str | None = None,
    derive: DeriveLike | None = None,
    screen_size: tuple[int, int] | str | None = None,
    merge_character_boxes: bool = False,
    missing_codes: Iterable[float] | None = None,
    drop_repeated_rows: bool = False,
    encoding: str | None = None,
    delimiter: str | None = None,
    header: bool = True,
    setup_file: SetupFileLike | None = None,
    names: str = NAMES_SOURCE,
    include_source_cells: bool = False,
    _row_counts: dict[str, Any] | None = None,
    _schemas: dict[str, Any] | None = None,
    _derived: dict[TableKind, Derived] | None = None,
) -> ScanpathData:
    """Load and normalize a Words table, a Fixations table, or both.

    Columns keep the names your files give them: ``CURRENT_FIX_DURATION``, not
    ``duration_ms``. A column Scanpath Studio built, converted, computed or changed
    keeps its internal name, and ``data.column_names`` records what every column was
    called. Every API function takes these frames, and every column option
    (``color_by=``, the hover fields …) takes either name.

    Columns are auto-detected from EyeLink, Gazepoint, Tobii, SMI, Pupil Labs, OGAMA,
    popEye and snake_case names. Normalization keeps the mapped fields and the recognized optional
    ones (eye, EyeLink's interest-area measures, linguistic features …) and drops the
    rest, unless ``keep_columns`` names them.

    Set ``include_source_cells=True`` to inspect original fixation cells with
    ``data.explain_fixation(participant, trial, order)``. It reports file data
    rows, parsed values, units and word assignments. Original cells are private
    columns of that opt-in fixation frame.

    - **One table is enough.** Leave out the table a dataset doesn't have: it comes back
      as an empty frame, and the plots skip that layer.
    - **Stimulus-level words.** A Words table without a participant column holds each
      text's word boxes once, and they are copied onto every trial in the fixations.
      Each trial is matched by its mapped trial ID, a stored legacy base ID, or
      its ``text_id`` (for trial IDs that embed the participant).
      Trials that match none raise a ``data.StimulusJoinWarning`` (a ``UserWarning``).
    - **Fixations missing coordinates** retain each recorded axis. Word boxes
      can supply missing positions for display when a word ID is available.
    - **Text word IDs.** A Word ID column with no numeric IDs (``w1``,
      ``Hello_3``) is read as keys, kept in a ``word_key`` column (under the column's
      own name with ``names="source"``). Each word's ``word_id`` is then its position
      in its text, 1, 2, … in the Words table's row order (the order of the reading
      that lists the most of the text), one number for every reader, and a
      fixation's is the number of the word with the same text ID in its trial —
      exactly the same text, else none. Automatic mode uses numbers when present,
      leaving nonnumeric cells blank. A manual word order matches all IDs as keys.
    - **Bookkeeping columns.** Columns named in ``data.INTERNAL_COLUMNS`` are the
      pipeline's own; ``data.drop_internal_columns`` removes them.

    Args:
        words: The Words table, one word box per row: a DataFrame; a ``.csv``, ``.tsv``, ``.txt``,
            ``.tab``, ``.parquet``, ``.feather``, ``.xlsx`` or ``.xls`` file, an R data
            file (``.rda``, ``.RData`` or ``.rds``), or a ``.zip`` of them; a glob pattern; or a list of paths. Several files (one per
            participant and/or text) are concatenated, with each file's stem in a
            ``source_file`` column.
        fixations: The Fixations table, in any form ``words`` takes.
        word_schema: A mapping from field to column name for the Words table, replacing
            auto-detection. Start from
            [`propose_schema`][scanpath_studio.api.propose_schema].
            Set `word_order` to `"@rows"` or a position column to use exact
            Word IDs as labels. Omit it for automatic ordering.
        fixation_schema: The same for the Fixations table.
        trial_screens_manifest: A nested parent-trial/parts definition, for datasets whose
            tables identify screens through arbitrary selector columns. Explicit
            ``screen_id`` / ``screen_index`` columns can instead be mapped in each
            schema.
        image_root: A local folder of stimulus images, one page per trial (or screen).
            Each row the pattern finds a file for gets it as its ``image_path``; a row
            without one keeps the ``image_path`` it had. ``show_stimulus_image=True``
            then draws the page under the figure.
            [`attach_stimulus_images`][scanpath_studio.api.attach_stimulus_images] does
            the same for frames already loaded.
        image_pattern: The file to look for under ``image_root``, with
            ``{placeholders}`` naming the rows' canonical columns: ``"{text_id}.png"``,
            ``"{participant_id}/{trial_id}.png"``.
        keep_columns: Further columns of your own to carry through under their own
            names, such as a pupil size or a detection confidence, from whichever table
            has them, so a figure can color, hover or plot by them. The app's *Extra
            fields to keep*; ``render --keep-columns``.
        eye: Keep the fixations of one eye, ``"L"`` or ``"R"``, of a recording
            that names each fixation's eye (a binocular EDF, SMI BeGaze's ``Eye L/R``,
            an ``EYE_USED`` column), numbered again 1, 2, … per reading. ``None`` or
            ``"Both"`` keeps every eye. The app's *Eye* trial filter; ``render --eye``.
        derive: Columns to make from each file's name (its ``source_file``) before
            the columns are mapped, for IDs that are only in the file names: the
            import screen's *Extract IDs*; ``render --derive``. A regex
            whose named groups become columns,
            ``r"(?P<participant>[^_]+)_fixations"``, reads the fixations' and raw
            gaze's file names, and passes over one it matches none of (with a
            warning when it matches nothing at all); a rule reads the Words
            table's only when it names it, as a Words file is often one for every
            reader.
            A dict sets more: ``{"pattern": …}`` or ``{"split": "_"}`` (columns
            ``source_file_1``, ``source_file_2``, …), with ``"table"``
            (``"words"``, ``"fixations"`` or ``"raw_gaze"``; every table when left
            out), ``"column"`` (another column to read than ``source_file``) and
            ``"lower": True`` (lowercase the values). A list applies its rules in
            order, each reading the columns made before it. A derived column named
            like an ID (``participant``, ``trial``, ``stimulus``, ``text_id`` …)
            fills that ID when the mapping leaves it empty; any derived column can
            also be named in ``word_schema`` / ``fixation_schema``.
        screen_size: The screen, ``(width, height)`` in px or ``"1920x1080"``, that
            fixation positions recorded as fractions of the screen (Gazepoint's
            ``FPOGX``, Pupil Labs' normalized positions) are scaled to, when the
            mapping gives no ``screen_size`` of its own. Left out, 2560 × 1440, and
            the load warns that it assumed it. Pixel positions are read as they are.
            The fixations record the screen, so a figure drawn from them is drawn
            on it. ``--screen-size`` on the command line.
        merge_character_boxes: Merge a Words table of one box per character, as
            in Chinese or Japanese, into one box per word: the boxes of each
            mapped word ID (within its trial, participant, text and screen) become
            the box around them. The import screen's *Merge character boxes into
            word boxes*; ``render --merge-character-boxes``.
        missing_codes: The numbers these files write for "no value", such as
            ``[-99]``: every cell holding one is read as missing. It applies to
            the number columns alone, never to the text of a word or the ID of a
            participant, trial, text or screen. A code only one table uses goes in
            that table's mapping instead, as ``"missing_codes": [-99]`` in
            ``word_schema`` or ``fixation_schema``. The load warns when a number column
            repeats a value that looks like a code. ``render --missing-code``.
        drop_repeated_rows: Leave out each row that repeats an earlier one of its
            table in every column loaded, as when a release holds the same rows
            twice. Fixations are compared only with a Timestamp or Fixation ID
            mapped: without one, two real fixations can be equal. Rows stay by
            default, and the load warns of them. As a table's own setting,
            ``"drop_repeated_rows": True`` in its mapping.
            ``render --drop-repeated-rows``.
        encoding: The encoding of text files not saved as UTF-8, by the name
            Python gives it (``"cp1255"`` for Hebrew on Windows). Left out, a
            file that is not UTF-8 is read as Western European, and the load warns.
            ``render --encoding``.
        delimiter: What separates the columns of text files, when it is not
            found: one character, or ``"space"`` for any run of spaces.
            ``render --delimiter``.
        header: ``False`` when the first row of text files holds data rather than
            column names. The columns are then ``column_1``, ``column_2``, …, for
            the mapping to name. ``render --no-header``. These three, too, can be
            a single table's settings, under the same names in its mapping.
        setup_file: A setup saved with the import screen's *Download setup file*:
            its path, or its contents as a dict. It loads the tables as that import
            did: each table's column mapping (where ``word_schema`` /
            ``fixation_schema`` is not given; fields it leaves out are auto-detected),
            its *Extract IDs* lines (before ``derive``'s rules), its
            kept fields (with ``keep_columns``, kept from whichever table has
            them) and its character-box merge, which ``merge_character_boxes``
            cannot turn off. ``render --setup-file``.
        names: ``"source"`` keeps the dataset's column names; ``"canonical"`` returns
            the internal names, the same for every dataset, for code that works across
            datasets.

    Returns:
        The normalized ``(words, fixations)`` frames, as a
            [`ScanpathData`][scanpath_studio.api.ScanpathData].

    Raises:
        ValueError: A required field can't be found. The message names the field, the
            column names auto-detection looked for, and the columns the table has.
        ValueError: ``image_root`` does not exist, or ``image_pattern`` is absolute or
            climbs out of it.
        ValueError: ``eye`` names an eye the fixations do not, or they name none.
        ValueError: A ``derive`` rule is malformed, or names a table that lacks
            its column or whose values its pattern matches none of.
        ValueError: ``setup_file`` is not JSON or holds no saved setup.
        FileNotFoundError: ``setup_file`` names no file. An ``OSError``.
        data.StimulusJoinError: A stimulus-level Words table shares neither a trial ID
            nor a ``text_id`` with any trial. A ``ValueError``.
        data.UnplacedFixationsError: The fixations have no x/y, and not one of their
            word IDs names a word: text IDs the Words table does not have, or numbers
            against a Words table of text IDs. A ``ValueError``.
    """
    _check_names_choice(names)
    if words is None and fixations is None:
        raise ValueError("Provide at least one of words= or fixations=.")
    if image_root is not None:
        _require_image_folder(image_root)
    # A frame this API already named is loaded under its internal names; its
    # own map then renames the new one back to the user's.
    prior = {
        table: found[1]
        for table, frame in (("words", words), ("fixations", fixations))
        if (found := _cn.frame_names(frame)) is not None
    }

    setup = None if setup_file is None else read_setup_file(setup_file)
    screen_size = _setup_screen(screen_size, setup)
    options = _LoadOptions(
        word_schema=_plan_schema(word_schema, setup),
        keep_columns=_setup_keep_columns(keep_columns, setup),
        include_source_cells=include_source_cells,
        trial_screens_manifest=trial_screens_manifest,
        screen_size=screen_size,
        derive=_setup_derive(setup) + parse_derive(derive),
        merge_character_boxes=merge_character_boxes
        or (setup is not None and setup.merge_character_boxes),
        setup=setup,
        settings=_table_settings(
            missing_codes=missing_codes,
            drop_repeated_rows=drop_repeated_rows,
            encoding=encoding,
            delimiter=delimiter,
            header=header,
        ),
    )
    given = {
        name: (table, schema)
        for name, table, schema in (
            ("words", words, word_schema),
            ("fixations", fixations, fixation_schema),
        )
        if table is not None
    }
    derived: dict[TableKind, Derived] = {} if _derived is None else _derived
    for name, (table, schema) in given.items():
        kind = TableKind(name)
        # The text plan reads the words verbatim: a word spelled "None" or
        # "NA" is a word, not a missing cell.
        plan = _text_plan(
            kind, _plan_schema(schema, setup, kind), _plan_schema(word_schema, setup)
        )
        frame = as_dataframe(
            table,
            name,
            plan_for=plan,
            kind=kind,
            text_format=_text_format(
                _plan_schema(schema, setup, kind), options.settings
            ),
        )
        derived[kind] = derive_table(frame, kind, options.derive)
    check_all_used(options.derive, derived)
    loaded = {
        name: _load_table(
            cast("TableName", name),
            derived[TableKind(name)],
            schema,
            options,
            row_counts=_row_counts,
        )
        for name, (_table, schema) in given.items()
    }
    if _schemas is not None:
        for name in ("words", "fixations"):
            _schemas[name] = loaded[name][1] if name in loaded else None
    pair = _data.harmonize_pair(
        *(
            loaded[name][0] if name in loaded else None
            for name in ("words", "fixations")
        )
    )
    words_frame = pair.words
    fixations_frame = _one_eye(pair.fixations, eye, "fixations")
    if image_root is not None:
        words_frame = _data.resolve_stimulus_image_paths(
            words_frame, image_root, image_pattern
        )
        fixations_frame = _data.resolve_stimulus_image_paths(
            fixations_frame, image_root, image_pattern
        )
    # What each column was called in these files, as normalization read them,
    # with the columns the fixups rewrote marked converted.
    maps = {
        table: names_map.through(prior[table]) if table in prior else names_map
        for table, names_map in pair.names.items()
    }
    if not include_source_cells:
        from .dataio.fixation_source import without_source_cells

        fixations_frame = without_source_cells(fixations_frame)
    if names == NAMES_SOURCE:
        words_frame = _cn.attach(words_frame, "words", maps.get("words"))
        fixations_frame = _cn.attach(
            fixations_frame, "fixations", maps.get("fixations")
        )
    if "fixations" in loaded and fixations_frame is not None:
        _mark_scaled_screen(
            fixations_frame, loaded["fixations"][1], loaded["fixations"][0].names
        )
    return ScanpathData(words_frame, fixations_frame, maps)


def _one_eye(frame: pd.DataFrame, eye: str | None, table: str) -> pd.DataFrame:
    """``frame``'s rows of ``eye`` (``data.choose_eye``), refusing an eye
    the table does not record: it would silently keep every row."""
    letter = _data.eye_named(eye)
    if letter is None or frame.empty:
        return frame
    if letter not in _data.eyes_in(frame):
        recorded = ", ".join(_data.eyes_in(frame)) or "no eye"
        raise ValueError(
            f"eye={eye!r}: the {table} record {recorded} (an eye column left "
            "out by keep_columns= names none). Leave eye= out to keep every row."
        )
    return _data.choose_eye(frame, letter)


@dataclass(frozen=True)
class _LoadOptions:
    """The ``load_scanpath_data`` arguments its tables are each read under."""

    word_schema: dict[str, Any] | None
    keep_columns: Iterable[str] | None
    include_source_cells: bool
    trial_screens_manifest: dict[str, Any] | None
    screen_size: tuple[int, int] | str | None
    derive: tuple[Derivation, ...] = ()
    merge_character_boxes: bool = False
    setup: ImportSetup | None = None
    #: The settings the keywords give each table's mapping (`_table_settings`).
    settings: Mapping[str, Any] = dc_field(default_factory=dict)


def _table_settings(
    *,
    missing_codes: Iterable[float] | None,
    drop_repeated_rows: bool,
    encoding: str | None,
    delimiter: str | None,
    header: bool,
) -> dict[str, Any]:
    """The loaders' keywords on how files are written and cleaned, as settings
    of a table's mapping: only those given. Raises ``ValueError`` for one that
    cannot be read."""
    settings: dict[str, Any] = {}
    if missing_codes is not None:
        settings[MISSING_CODES_KEY] = missing_codes
        settings[MISSING_CODES_KEY] = as_setting(read_codes(settings))
    if drop_repeated_rows:
        settings[DROP_REPEATED_KEY] = True
    form = _text_files.text_format(
        {
            ENCODING_KEY: encoding,
            DELIMITER_KEY: delimiter,
            HEADER_KEY: header,
        }
    )
    return {**settings, **_text_files.format_settings(form)}


def _with_settings(
    schema: dict[str, Any], settings: Mapping[str, Any]
) -> dict[str, Any]:
    """``schema`` with each of ``settings`` it does not set itself."""
    given = {k: v for k, v in settings.items() if schema.get(k) is None}
    return {**schema, **given} if given else schema


def _text_format(
    schema: dict[str, Any] | None, settings: Mapping[str, Any]
) -> TextFormat:
    """How a table's text files are written: its mapping's word, else the
    loader's keywords'."""
    return _text_files.text_format(_with_settings(schema or {}, settings))


def _setup_derive(setup: ImportSetup | None) -> tuple[Derivation, ...]:
    """The setup file's *Extract IDs* lines, as rules."""
    return () if setup is None else parse_derive(list(setup.derive))


def _setup_screen(
    screen_size: tuple[int, int] | str | None, setup: ImportSetup | None
) -> tuple[int, int] | str | None:
    """``screen_size``, else the screen the setup file's recording setup
    states: the import screen scales positions recorded as fractions of the
    screen to its *Recording setup* screen."""
    if screen_size is not None or setup is None or setup.recording is None:
        return screen_size
    return int(setup.recording.canvas_width), int(setup.recording.canvas_height)


def _setup_keep_columns(
    keep_columns: Iterable[str] | None, setup: ImportSetup | None
) -> Iterable[str] | None:
    """``keep_columns`` with the setup file's kept fields."""
    if setup is None or not setup.keep_columns:
        return keep_columns
    if isinstance(keep_columns, str):
        keep_columns = [keep_columns]
    return list(dict.fromkeys([*(keep_columns or ()), *setup.keep_columns]))


def _plan_schema(
    schema: dict[str, Any] | None,
    setup: ImportSetup | None,
    kind: TableKind = TableKind.WORDS,
) -> dict[str, Any] | None:
    """The mapping a table's files are read for: the caller's, else the setup
    file's saved fields."""
    if schema is not None or setup is None:
        return schema
    return setup.saved(kind)


def _with_screen_size(
    schema: dict[str, Any],
    screen_size: object,
    frame: pd.DataFrame,
    kind: TableKind = TableKind.FIXATIONS,
) -> dict[str, Any]:
    """``schema`` with ``screen_size=`` when ``frame``'s positions are
    fractions of the screen and the mapping gives no screen of its own."""
    if screen_size is None or schema.get(SCREEN_SIZE_KEY) not in (None, ""):
        return schema
    size = _data.declared_screen_size({SCREEN_SIZE_KEY: screen_size})
    # A missing-value code lies outside the screen, as no fraction does.
    if size is None or (
        _data.screen_fractions(without_codes(kind, frame, schema), schema) is None
    ):
        return schema
    return {**schema, SCREEN_SIZE_KEY: list(size)}


def _mark_scaled_screen(
    frame: pd.DataFrame, schema: dict[str, Any] | None, names_map: _cn.ColumnNames
) -> None:
    """Record on ``frame`` the screen its fractions were scaled to, so a figure
    drawn from it without a stated size is drawn on that screen
    (:data:`RECORDED_SCREEN_ATTR`), as the app draws it."""
    if names_map.scaled_from_fractions:
        frame.attrs[RECORDED_SCREEN_ATTR] = _data.fraction_screen(schema)[0]


def _load_table(
    name: TableName,
    derived: Derived,
    schema: dict[str, Any] | None,
    options: _LoadOptions,
    *,
    row_counts: dict[str, Any] | None,
) -> tuple[_data.Normalized, dict[str, Any]]:
    """One of ``load_scanpath_data``'s tables, ``"words"`` or ``"fixations"``,
    as read and given its derived columns (``derived``), mapped (``schema``,
    else auto-detected), checked and normalized, with the schema it was read
    under. Only fixations keep their source cells."""
    kind = TableKind(name)
    words = kind is TableKind.WORDS
    frame = derived.frame
    if schema is None and options.setup is not None:
        schema = options.setup.mapped(kind, frame)
    explicit = schema is not None
    schema = _with_settings(derived_schema(schema, derived, name), options.settings)
    if not words:
        schema = _with_screen_size(schema, options.screen_size, frame)
    _check_mapped_columns(name, frame, schema)
    problems = (
        _data.validate_word_schema(schema)
        if words
        else _data.validate_fixation_schema(schema)
    )
    if problems:
        raise _schema_error(name, frame, schema, problems, explicit=explicit)
    boxes = frame
    if words and options.merge_character_boxes:
        boxes = _data.aggregate_char_boxes(frame, schema)
    keep = _with_optional_fields(
        options.keep_columns,
        _data.WORD_OPTIONAL_FIELDS if words else _data.FIX_OPTIONAL_FIELDS,
    )
    normalized = _data.normalize(
        kind,
        boxes,
        schema if words else _data.fixation_word_mapping(schema, options.word_schema),
        keep_columns=keep,
        keep_source_cells=options.include_source_cells and not words,
    )
    # Counted, and matched to the manifest's screens, as merged word rows.
    if row_counts is not None:
        row_counts[name] = _data.input_row_counts(
            kind, boxes, schema, len(normalized.frame), keep_columns=keep
        )
    if options.trial_screens_manifest is not None:
        normalized = normalized._replace(
            frame=apply_trial_screens_manifest(
                normalized.frame, boxes, options.trial_screens_manifest, kind=name
            )
        )
    return normalized, schema


def _require_image_folder(image_root: str | Path) -> None:
    """Refuse a folder that is not there: a mistyped one would match nothing and
    draw no page, without a word."""
    folder = Path(image_root).expanduser()
    if not folder.is_dir():
        raise ValueError(
            f"image_root={str(image_root)!r} is not a folder"
            + (" (it is a file)." if folder.exists() else " (it does not exist).")
            + " Point it at the folder that holds the stimulus images."
        )


def attach_stimulus_images(
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    image_root: str | Path,
    image_pattern: str = DEFAULT_STIMULUS_IMAGE_PATTERN,
) -> ScanpathData:
    """Fill ``image_path`` from a folder of stimulus images, on frames already loaded.

    It is [`load_scanpath_data`][scanpath_studio.api.load_scanpath_data]'s
    ``image_root`` / ``image_pattern``, for frames that came from somewhere else, such
    as a corpus loader, which takes no folder. The rules are the same: the placeholders
    name the rows' canonical columns, and a row the pattern finds no file for keeps the
    ``image_path`` it had.

    Args:
        words: The words frame, or ``None``.
        fixations: The fixations frame, or ``None``.
        image_root: The folder of stimulus images.
        image_pattern: The file to look for under ``image_root``, as in
            ``load_scanpath_data``.

    Returns:
        New ``(words, fixations)`` frames, under the names they came in. The frames
            passed in are not modified.

    Raises:
        ValueError: ``image_root`` does not exist, or ``image_pattern`` is absolute or
            climbs out of it.

    Examples:
        ```python
        words, fixations = sps.attach_stimulus_images(
            *sps.load_potec("data/PoTeC", readers=[0], texts=["b0"]),
            "pages/",
            "{text_id}.png",
        )
        sps.plot_scanpath(words, fixations, show_stimulus_image=True)
        ```
    """
    _require_image_folder(image_root)
    words, word_names = named_in(words, "words", optional=True)
    fixations, fix_names = named_in(fixations, "fixations", optional=True)
    words = _data.resolve_stimulus_image_paths(words, image_root, image_pattern)
    fixations = _data.resolve_stimulus_image_paths(fixations, image_root, image_pattern)
    return ScanpathData(
        named_out(words, "words", word_names),
        named_out(fixations, "fixations", fix_names),
        {
            table: names
            for table, names in (("words", word_names), ("fixations", fix_names))
            if names is not None
        },
    )


def _with_optional_fields(
    keep_columns: Iterable[str] | None, registry: list[Any]
) -> set[Any] | None:
    """``keep_columns`` as the normalizers take it: ``None`` (every recognized
    optional field, nothing else) when none are named, else those names *plus*
    every optional field — a non-``None`` set would otherwise limit them."""
    if not keep_columns:
        return None
    if isinstance(keep_columns, str):
        keep_columns = [keep_columns]
    return {str(c) for c in keep_columns} | {entry[0] for entry in registry}


def load_participant_metadata(
    table: TablesLike,
    *,
    id_column: str | None = None,
    participants: pd.DataFrame | list[Any] | None = None,
) -> ParticipantMetadata:
    """Load a participant-level metadata table: one row per participant.

    Nothing is broadcast onto the words or fixations frames. Use
    `scanpath_studio.dataio.metadata.project` to attach chosen columns to a per-trial frame, or
    ``.values_for(pid)`` for one participant.

    Args:
        table: A DataFrame, or a path or glob to a CSV, TSV, Parquet, Excel or R data
            file, or a list of them, stacked into one table. It holds an ID column plus anything
            known about each participant (``native_language``, ``age``, a comprehension
            score).
        id_column: The participant ID column. Defaults to the first recognized spelling
            (``participant_id``, ``subject``, ``RECORDING_SESSION_LABEL``, …).
        participants: A normalized frame or a list of IDs to validate the join against.
            The result's ``.report`` then names the participants missing from either
            side.

    Returns:
        A `ParticipantMetadata`: the cleaned frame, a field registry (name, label,
            grain, dtype, missingness) and the join report.

    Examples:
        ```python
        words, fixations = sps.load_sample_data()
        meta = sps.load_participant_metadata("participants.csv", participants=fixations)
        meta.names  # ('native_language', 'age')
        ```
    """
    from .dataio.metadata import Grain

    return _load_metadata(
        Grain.PARTICIPANT, table, id_column=id_column, against=participants
    )


def load_trial_metadata(
    table: TablesLike,
    *,
    id_column: str | None = None,
    participant_column: str | None = None,
    trials: pd.DataFrame | None = None,
) -> TrialMetadata:
    """Load a trial-level metadata table: one row per trial.

    The sibling of
    [`load_participant_metadata`][scanpath_studio.api.load_participant_metadata], one
    grain down. Nothing is broadcast onto the words or fixations frames.

    Trial ID alone applies a row to every reader of that trial. Add
    participant_column to limit a row to one reader's trial.

    Args:
        table: A DataFrame or file(s), as `load_participant_metadata` takes, stacked
            into one table. It holds a trial ID column plus anything known about each
            trial (a list name, a condition, a per-trial comprehension score).
        id_column: The trial ID column. Defaults to the first recognized spelling
            (``trial_id``, ``item_id``, ``TRIAL_INDEX``, …).
        participant_column: The participant ID column, to key each row by participant
            and trial. Left out, rows are keyed by trial ID alone.
        trials: A normalized fixations or words frame, or any frame with
            ``participant_id`` and ``trial_id``, to validate the join against. The
            result's ``.report`` then names the trials missing from either side.

    Returns:
        A `TrialMetadata`: the cleaned frame, a field registry and the join report.

    Examples:
        ```python
        words, fixations = sps.load_sample_data()
        meta = sps.load_trial_metadata("readings.csv", trials=fixations)
        meta.names  # ('list_name', 'comprehension_score')
        ```
    """
    from .dataio.metadata import Grain

    return _load_metadata(
        Grain.TRIAL,
        table,
        id_column=id_column,
        against=trials,
        participant_column=participant_column,
    )


def load_text_metadata(
    table: TablesLike,
    *,
    id_column: str | list[str] | None = None,
    texts: pd.DataFrame | list[Any] | None = None,
) -> TextMetadata:
    """Load a text-level metadata table: one row per text.

    A text is a stimulus, not something one participant owns, so the table is never
    keyed by participant. Nothing is broadcast onto the words or fixations frames.

    Args:
        table: A DataFrame or file(s), as `load_participant_metadata` takes, stacked
            into one table. It holds a text ID column plus anything known about each
            text (genre, difficulty, a stimulus-level comprehension score).
        id_column: The text ID column, or several columns that build a composite ID, as
            the Text ID mapping can. Defaults to the first recognized
            spelling (``text_id``, ``paragraph_id``, ``stimulus_id``, …).
        texts: A normalized fixations or words frame, or any iterable of text IDs, to
            validate the join against. The result's ``.report`` then names the texts
            missing from either side.

    Returns:
        A `TextMetadata`: the cleaned frame, a field registry and the join report.

    Examples:
        ```python
        words, fixations = sps.load_sample_data()
        meta = sps.load_text_metadata("texts.csv", texts=words)
        meta.names  # ('genre', 'difficulty')
        ```
    """
    from .dataio.metadata import Grain

    return _load_metadata(Grain.TEXT, table, id_column=id_column, against=texts)


def _load_metadata(
    grain: Grain,
    table: TablesLike,
    *,
    id_column: str | list[str] | None,
    against: pd.DataFrame | Iterable[Any] | None,
    participant_column: str | None = None,
) -> MetadataTable:
    """Read and validate one metadata table at ``grain``: the body of
    `load_participant_metadata` and its siblings.

    ``against`` is the data to validate the join against — a normalized frame,
    whose ``grain`` ids are read off it, or the ids themselves.
    """
    from .dataio import metadata as _metadata

    frame = as_dataframe(
        table,
        f"{grain} metadata",
        plan_for=grain.read_plan(id_column, participant_column),
    )
    resolved = id_column or grain.infer_id_column(frame)
    if not resolved or any(
        c not in frame.columns for c in _metadata.trial_mapping_columns(resolved)
    ):
        raise ValueError(
            f"Could not find the {grain}-id column in the metadata table. "
            f"Columns: {column_preview(frame)}. Pass id_column= explicitly."
        )
    if participant_column and participant_column not in frame.columns:
        raise ValueError(
            f"participant_column={participant_column!r} is not in the metadata "
            f"table. Columns: {column_preview(frame)}."
        )
    if isinstance(against, pd.DataFrame):
        against = grain.loaded_keys(_cn.to_canonical_frame(against))
    return grain.build(
        frame,
        resolved,
        participant_column,
        source_name=getattr(table, "name", None) or f"{grain} metadata",
        keys=against,
    )


def load_sample_data(*, names: str = NAMES_SOURCE) -> ScanpathData:
    """Load the sample data, normalized and ready to plot.

    Four participants, 36 trials, two readers for each text, every trial with
    fixations. Each trial has the screens its reader saw (``screen_id``: Title on an
    article's first paragraph, Question_Preview for the readers who saw the question
    first, Paragraph, Questions, Answers, Feedback), each with the experiment's
    stimulus image. One more, QA, is the question and the answers as one screen: the
    question appeared first and the answers joined it. Its rows are the Questions and
    Answers rows again, so ``combined_screen`` is True on them: leave them out of
    anything that adds screens up. The answers' letters, a) to d), are only in the
    image, so draw an answer screen with ``show_stimulus_image=True,
    show_text=False``. The frames carry the recording's screen (2560×1440),
    so ``plot_scanpath`` draws them on it without a ``canvas_size``, as
    ``scanpath-studio render --sample`` does. The readings are a subset of OneStop
    Eye Movements (Berzak et al., 2025), the corpus to cite for them.

    The package does not ship the sample data: the first call downloads it
    (about 13 MB, once; see
    [`download_sample_data`][scanpath_studio.dataio.datasets.download_sample_data]),
    so it needs an internet connection.

    Args:
        names: ``"source"`` for the sample data's own column names, ``"canonical"`` for the
            internal ones (see
            [`load_scanpath_data`][scanpath_studio.api.load_scanpath_data]).

    Returns:
        The ``(words, fixations)`` frames, as a
            [`ScanpathData`][scanpath_studio.api.ScanpathData].

    Raises:
        OSError: The sample data is not downloaded yet and the download failed.
    """
    from .dataio.datasets import download_sample_data
    from .figures.code_snippet import SOURCE_DEMO, source_canvas

    data = load_scanpath_data(
        *_data.read_sample_tables(download_sample_data()), names=names
    )
    screen = source_canvas(SOURCE_DEMO)
    for frame in data:
        frame.attrs[RECORDED_SCREEN_ATTR] = screen
    return data


#: The `DataFrame.attrs` key a frame carries its dataset's recorded screen in,
#: ``(width, height)`` px — read when no ``canvas_size`` is passed.
RECORDED_SCREEN_ATTR = "scanpath_studio.recorded_screen"


def _recorded_screen(*frames: pd.DataFrame | None) -> tuple[int, int] | None:
    """The recorded screen one of ``frames`` carries (`load_sample_data`)."""
    for frame in frames:
        screen = getattr(frame, "attrs", {}).get(RECORDED_SCREEN_ATTR)
        if screen:
            if is_authored(frame):
                for candidate in frames:
                    if candidate is not None and (
                        size := screen_canvas_size(candidate)
                    ):
                        return size
            return int(screen[0]), int(screen[1])
    return None


def load_raw_gaze(
    table: TablesLike,
    *,
    raw_gaze_schema: dict[str, Any] | None = None,
    eye: str | None = None,
    derive: DeriveLike | None = None,
    screen_size: tuple[int, int] | str | None = None,
    missing_codes: Iterable[float] | None = None,
    drop_repeated_rows: bool = False,
    encoding: str | None = None,
    delimiter: str | None = None,
    header: bool = True,
    setup_file: SetupFileLike | None = None,
    names: str = NAMES_SOURCE,
    _row_counts: dict[str, Any] | None = None,
    _schemas: dict[str, Any] | None = None,
    _derived: dict[TableKind, Derived] | None = None,
) -> pd.DataFrame:
    """Load and normalize a raw, sample-level gaze table, for ``raw_gaze=``.

    Raw gaze is the third table [`plot_scanpath`][scanpath_studio.api.plot_scanpath] can
    draw, under the fixations: one row per eye-tracker sample, with a participant, a
    trial, ``x`` / ``y`` and usually a timestamp. Optional fields include the
    tracked eye, pupil area and pupil diameter in the recording's own units.
    ``plot_scanpath`` keeps the selected reading's samples. Use
    ``x_field="timestamp_ms", y_field="pupil_area"`` to inspect pupil area over time,
    and ``y_field="word_id"`` for the word whose box each sample falls in, whatever Word ID
    the table names. Samples outside every word box are not drawn.

    Args:
        table: A DataFrame, path, glob or list of paths, as
            [`load_scanpath_data`][scanpath_studio.api.load_scanpath_data] takes.
            Columns are auto-detected the same way.
        raw_gaze_schema: A mapping from field to column, replacing auto-detection. Start
            from ``propose_schema(table, "raw_gaze")``.
        eye: Keep the samples of one eye, ``"L"`` or ``"R"``, as
            [`load_scanpath_data`][scanpath_studio.api.load_scanpath_data]'s ``eye``
            keeps fixations. ``None`` or ``"Both"`` keeps every eye.
        derive: Columns to make from the file names, as
            [`load_scanpath_data`][scanpath_studio.api.load_scanpath_data]'s
            ``derive`` makes them; ``render --derive``. A rule for the words or
            fixations alone is skipped, so one list serves both loaders.
        screen_size: The screen, ``(width, height)`` in px, that positions recorded as
            fractions of the screen are scaled to, as
            [`load_scanpath_data`][scanpath_studio.api.load_scanpath_data]'s
            ``screen_size`` scales fixations.
        missing_codes: The numbers the files write for "no value", as
            [`load_scanpath_data`][scanpath_studio.api.load_scanpath_data] takes
            them, like the four below.
        drop_repeated_rows: Leave out each sample that repeats an earlier one, when
            a Timestamp is mapped.
        encoding: The encoding of text files not saved as UTF-8.
        delimiter: What separates the columns of text files, when it is not found.
        header: ``False`` when the first row of text files holds data.
        setup_file: A setup saved with the import screen's *Download setup file*,
            as [`load_scanpath_data`][scanpath_studio.api.load_scanpath_data]
            takes it: its Raw gaze mapping (where ``raw_gaze_schema`` is not
            given) and its *Extract IDs* lines.
        names: ``"source"`` keeps the table's column names; ``"canonical"`` returns the
            internal ones.

    Returns:
        The normalized samples.

    Examples:
        ```python
        raw_gaze = sps.load_raw_gaze("gaze_samples.csv")
        fig = sps.plot_scanpath(words, fixations, "p1", "t3", raw_gaze=raw_gaze)
        ```
    """
    _check_names_choice(names)
    setup = None if setup_file is None else read_setup_file(setup_file)
    screen_size = _setup_screen(screen_size, setup)
    settings = _table_settings(
        missing_codes=missing_codes,
        drop_repeated_rows=drop_repeated_rows,
        encoding=encoding,
        delimiter=delimiter,
        header=header,
    )
    frame = as_dataframe(
        table,
        "raw gaze",
        text_format=_text_format(
            _plan_schema(raw_gaze_schema, setup, TableKind.RAW_GAZE), settings
        ),
        plan_for=_text_plan(
            TableKind.RAW_GAZE,
            _plan_schema(raw_gaze_schema, setup, TableKind.RAW_GAZE),
        ),
    )
    rules = _setup_derive(setup) + parse_derive(derive)
    derived = derive_table(frame, TableKind.RAW_GAZE, rules)
    check_all_used(rules, {TableKind.RAW_GAZE: derived})
    if _derived is not None:
        _derived[TableKind.RAW_GAZE] = derived
    frame = derived.frame
    if raw_gaze_schema is None and setup is not None:
        raw_gaze_schema = setup.mapped(TableKind.RAW_GAZE, frame)
    explicit = raw_gaze_schema is not None
    schema = _with_screen_size(
        _with_settings(derived_schema(raw_gaze_schema, derived, "raw_gaze"), settings),
        screen_size,
        frame,
        TableKind.RAW_GAZE,
    )
    _check_mapped_columns("raw_gaze", frame, schema)
    problems = _data.validate_raw_gaze_schema(schema)
    if problems:
        raise _schema_error("raw_gaze", frame, schema, problems, explicit=explicit)
    normalized, names_map = _data.normalize(TableKind.RAW_GAZE, frame, schema)
    if _row_counts is not None:
        _row_counts["raw_gaze"] = _data.input_row_counts(
            TableKind.RAW_GAZE, frame, schema, len(normalized)
        )
    normalized = _one_eye(normalized, eye, "raw gaze samples")
    if _schemas is not None:
        _schemas["raw_gaze"] = schema
        _schemas["raw_gaze_names"] = names_map
    if names != NAMES_CANONICAL:
        normalized = _cn.attach(normalized, "raw_gaze", names_map)
    _mark_scaled_screen(normalized, schema, names_map)
    return normalized


def choose_eye(frame: pd.DataFrame, eye: str | None) -> pd.DataFrame:
    """The rows of one eye, ``"L"`` or ``"R"``, of a loaded fixations or raw gaze
    table that names each row's eye, its fixations numbered again 1, 2, … per
    reading.

    For a table already loaded, such as one from a corpus loader, which takes
    no ``eye=``; [`load_scanpath_data`][scanpath_studio.api.load_scanpath_data]'s
    ``eye`` does the same while loading. The table keeps its column names.

    Args:
        frame: Fixations or raw gaze samples, as the loaders return them.
        eye: ``"L"`` or ``"R"`` (``"left"`` / ``"right"`` in any case read
            the same). ``None`` or ``"Both"`` returns ``frame`` as it is, and
            so does a table that records no such eye, as one table of a
            dataset can hold an eye the other lacks.

    Returns:
        The rows of ``eye``.

    Raises:
        ValueError: ``eye`` names no eye.

    Examples:
        ```python
        words, fixations = sps.load_potec("data/PoTeC", download=True)
        fixations = sps.choose_eye(fixations, "R")
        ```
    """
    found = _cn.frame_names(frame)
    chosen = _data.choose_eye(_cn.to_canonical_frame(frame), eye)
    return chosen if found is None else _cn.attach(chosen, found[0], found[1])


def load_sample_raw_gaze(*, names: str = NAMES_SOURCE) -> pd.DataFrame:
    """Load recorded EyeLink gaze samples for every reading in the sample data.

    The table includes each sample while each screen of a reading was shown,
    with the screen it belongs to (``part`` / ``screen_index``), screen x/y in
    pixels, the tracked eye and pupil area in the tracker's units. Timestamps
    are milliseconds from trial recording start on the fixation report's clock.
    Samples with missing positions keep their timestamps; their pupil value is
    missing too, since the tracker measured nothing.

    Like [`load_sample_data`][scanpath_studio.api.load_sample_data], the first
    call downloads the sample data.

    Args:
        names: ``"source"`` or ``"canonical"``, as
            [`load_sample_data`][scanpath_studio.api.load_sample_data] takes.

    Returns:
        The normalized samples.

    Raises:
        OSError: The sample data is not downloaded yet and the download failed.
    """
    from .dataio.datasets import download_sample_data
    from .figures.code_snippet import SOURCE_DEMO, source_canvas

    samples = load_raw_gaze(
        _data.read_sample_raw_gaze(download_sample_data()), names=names
    )
    samples.attrs[RECORDED_SCREEN_ATTR] = source_canvas(SOURCE_DEMO)
    return samples


def check_data_health(
    words: pd.DataFrame | None = None,
    fixations: pd.DataFrame | None = None,
    raw_gaze: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Check durations, positions and word boxes for data problems.

    The checks look for fixations lasting 0 ms or less or with an infinite duration or
    onset, fixations and raw-gaze samples whose position is missing or infinite, word
    boxes with no area or no finite position, and per-screen screen sizes that are not
    finite and positive. Nothing is changed or dropped.

    Experimental (`constants.data_checks_enabled`): raises ``ValueError`` unless
    ``SCANPATH_EXPERIMENTAL=1``.

    Each row of the result is one check that found something:

    | Column | What it holds |
    | --- | --- |
    | ``table``, ``check``, ``problem`` | Where it looked, and what it found |
    | ``columns`` | The columns it read, in the names the frames carry |
    | ``rows``, ``of_rows`` | How many rows, of how many |
    | ``trials`` | The trials those rows fall in |
    | ``breakdown`` | The rows by kind |
    | ``severity`` | ``"note"`` for raw-gaze gaps (blinks, track loss) and for fixations recorded with no position at all and no Words table |
    | ``what_happens`` | What the app does with those rows |
    | ``examples`` | A few of them |

    Args:
        words: A normalized words frame from
            [`load_scanpath_data`][scanpath_studio.api.load_scanpath_data].
        fixations: A normalized fixations frame.
        raw_gaze: A normalized raw-gaze frame from
            [`load_raw_gaze`][scanpath_studio.api.load_raw_gaze].

    Returns:
        The findings; an empty frame when every check passed.

    Raises:
        ValueError: The experimental features are off.

    Examples:
        ```python
        words, fixations = sps.load_scanpath_data("ia.csv", "fixations.csv")
        print(sps.check_data_health(words, fixations))
        ```
    """
    if not data_checks_enabled():
        raise ValueError(
            "check_data_health is experimental and off by default. Set "
            f"{EXPERIMENTAL_ENV_VAR}=1 to use it anyway."
        )
    from .dataio.data_health import findings_frame

    return findings_frame(_health_findings(words, fixations, raw_gaze))


def _health_findings(
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    raw_gaze: pd.DataFrame | None,
) -> list[HealthFinding]:
    """`data_health.check_data_health` on frames in either naming, its findings
    naming the columns as the frames did. The CLI's ``check`` prints
    these; :func:`check_data_health` tabulates them."""
    from dataclasses import replace

    from .dataio.data_health import check_data_health as _check

    named = {}
    for table, frame in (
        ("words", words),
        ("fixations", fixations),
        ("raw_gaze", raw_gaze),
    ):
        found = _cn.frame_names(frame) if frame is not None else None
        named[table] = (
            _cn.to_canonical_frame(frame) if frame is not None else None,
            found[1] if found else None,
        )
    findings = _check(*(frame for frame, _names in named.values()))

    def _in_own_names(finding: HealthFinding) -> HealthFinding:
        # Name the columns and example fields as the frames did.
        names = named[finding.table][1]
        if names is None:
            return finding
        return replace(
            finding,
            columns=tuple(names.display(c) for c in finding.columns),
            examples=tuple(
                {names.display(k): v for k, v in row.items()}
                for row in finding.examples
            ),
        )

    return [_in_own_names(f) for f in findings]


def _require_computed_measures(name: str) -> None:
    """Refuse an experimental computation, naming the switch that enables it.

    These values are computed by Scanpath Studio rather than read from the
    dataset, and none is validated by hand yet. A script gets an error rather
    than an unchecked number.
    """
    if not computed_measures_enabled():
        raise ValueError(
            f"{name} is experimental and off by default: its values are computed "
            "by Scanpath Studio and have not been validated yet. Set "
            f"{EXPERIMENTAL_ENV_VAR}=1 to use it anyway."
        )


def compute_word_metrics(words: pd.DataFrame, fixations: pd.DataFrame) -> pd.DataFrame:
    """Per-word reading measures (FFD/FPRT/RPD/TFD, skips, regressions, …).

    Experimental: raises unless ``SCANPATH_EXPERIMENTAL=1``. Pre-aggregated
    columns in ``words`` (EyeLink IA exports) are preserved; anything missing is
    computed from fixations + word bounding boxes. Takes the normalized frames
    from [`load_scanpath_data`][scanpath_studio.api.load_scanpath_data], and
    answers in the names they carry.

    One row per word of each reading. On multi-screen data a word is one screen's
    word: the rows keep the words' screen ID and screen number, so they merge
    back onto ``words`` by participant, trial, screen and word ID."""
    _require_computed_measures("compute_word_metrics")
    words, word_names = named_in(words, "words")
    fixations, _fix_names = named_in(fixations, "fixations")
    return named_out(_data.compute_word_metrics(words, fixations), "words", word_names)


def list_texts(
    words: pd.DataFrame,
    fixations: pd.DataFrame | None = None,
    *,
    raw_gaze: pd.DataFrame | None = None,
    screen: str | None = None,
) -> pd.DataFrame:
    """The Texts table of 🗂️ Data Management, built from the recordings: one
    row per text, with its readers (*# Participants*), its words (*# Words*),
    the mean of each word feature over those words (*Mean word length
    (letters)*, counted from the words, and any feature the words bring,
    such as *Mean GPT-2 surprisal*) and the text itself.

    ``screen`` keeps one screen of each text, as the table's *Screen* picker
    does, such as ``"passage"`` without the question after it; a text
    without that screen keeps its row, with no words. ``fixations`` and
    ``raw_gaze`` add the texts that only they name and count the readers.
    """
    from .dataio.dataset_overview import Recordings, ids_from_data, stimuli_table
    from .dataio.metadata import recording_keys

    words, _word_names = named_in(words, "words", optional=True)
    if fixations is None:
        fixations = pd.DataFrame()
    else:
        fixations, _fix_names = named_in(fixations, "fixations", optional=True)
    if raw_gaze is not None:
        raw_gaze, _gaze_names = named_in(raw_gaze, "raw_gaze")
    return ids_from_data(
        "text",
        Recordings(words, fixations, raw_gaze),
        recording_keys(fixations, words, raw_gaze),
        lambda texts: stimuli_table(words, reading_texts=texts, screen=screen),
    )


def trial_summary(words: pd.DataFrame, fixations: pd.DataFrame) -> pd.DataFrame:
    """Exportable one-row-per-trial reading summary, as
    [`analysis_tables`][scanpath_studio.api.analysis_tables] builds it.

    Experimental: raises unless ``SCANPATH_EXPERIMENTAL=1``."""
    _require_computed_measures("trial_summary")
    from .analysis.aggregation import summary_inputs, trial_summary_table

    words, word_names = named_in(words, "words", optional=True)
    fixations, fix_names = named_in(fixations, "fixations", optional=True)
    names = call_names(fixations=fix_names, words=word_names)
    return named_out(
        trial_summary_table(*summary_inputs(words, fixations)),
        "trial_summary",
        names.identity() if names else None,
    )


def reader_summary(words: pd.DataFrame, fixations: pd.DataFrame) -> pd.DataFrame:
    """Exportable one-row-per-reader reading summary, as
    [`analysis_tables`][scanpath_studio.api.analysis_tables] builds it.

    Experimental: raises unless ``SCANPATH_EXPERIMENTAL=1``."""
    _require_computed_measures("reader_summary")
    from .analysis.aggregation import reader_summary_table, summary_inputs

    words, word_names = named_in(words, "words", optional=True)
    fixations, fix_names = named_in(fixations, "fixations", optional=True)
    names = call_names(fixations=fix_names, words=word_names)
    return named_out(
        reader_summary_table(*summary_inputs(words, fixations)),
        "reader_summary",
        names.identity() if names else None,
    )


def preprocess_data(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    *,
    enabled: bool = False,
    short_policy: str = "Off",
    short_threshold_ms: float = 80.0,
    merge_distance_chars: float = 1.0,
    discard_blink_adjacent: bool = False,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Apply the optional preprocessing stage and return words/fixations/QA.

    Experimental: raises unless ``SCANPATH_EXPERIMENTAL=1``."""
    _require_computed_measures("preprocess_data")
    if not enabled:
        return words, fixations, pd.DataFrame()

    from .analysis.measures import assign_fixations_to_words, enrich_fixations
    from .analysis.preprocessing import preprocess_fixations

    given_words = words
    words, _word_names = named_in(words, "words", optional=True)
    fixations, fix_names = named_in(fixations, "fixations", optional=True)

    assigned = (
        enrich_fixations(assign_fixations_to_words(fixations, words))
        if not fixations.empty
        else fixations
    )
    processed, report = preprocess_fixations(
        assigned,
        words,
        settings={
            "enabled": enabled,
            "short_policy": short_policy,
            "short_threshold_ms": short_threshold_ms,
            "merge_distance_chars": merge_distance_chars,
            "discard_blink_adjacent": discard_blink_adjacent,
        },
    )
    # The QA report is derived: it names its ids as the fixations do.
    return (
        given_words,
        named_out(processed, "fixations", fix_names),
        named_out(report, "cleaning_qa", fix_names.identity() if fix_names else None),
    )


def analysis_tables(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    *,
    pixels_per_degree: float | None = None,
    raw_gaze: pd.DataFrame | None = None,
) -> dict[str, pd.DataFrame]:
    """The tables ``scanpath-studio analyze`` writes, as a dict of frames.

    Experimental: raises unless ``SCANPATH_EXPERIMENTAL=1``.

    ``fixations``, ``saccades``, ``word_measures``, ``sentence_measures``,
    ``trial_summary``, ``reader_summary``, ``characters`` and ``cleaning_qa``.

    ``word_measures`` is the words table with the reading measures it
    *brought*: none are computed into it, and a words table that carries none
    leaves ``word_measures`` out. The sentence and summary tables are built
    from the per-word measures, brought or computed, as the 🗂️ Data page
    builds them (`aggregation.derived_tables`).
    """
    _require_computed_measures("analysis_tables")
    from .analysis.aggregation import derived_tables

    words, word_names = named_in(words, "words", optional=True)
    fixations, fix_names = named_in(fixations, "fixations", optional=True)
    if raw_gaze is not None:
        raw_gaze, _gaze_names = named_in(raw_gaze, "raw_gaze")
    derived = derived_tables(
        words, fixations, raw_gaze=raw_gaze, pixels_per_degree=pixels_per_degree
    )
    tables = {
        "fixations": derived.pop("fixations"),
        "saccades": derived.pop("saccades"),
        "word_measures": words,
        **derived,
    }
    if not _data.brought_reading_measures(words):
        del tables["word_measures"]
    # In the names the frames carried — the two tables that are the
    # dataset's own under their whole map, the derived ones by their ids only
    # (the export bundle's rule, `export._ARTIFACT_TABLE`).
    names = call_names(fixations=fix_names, words=word_names)
    if names is None:
        return tables
    own = {"fixations": fix_names, "word_measures": word_names}
    return {
        artifact: named_out(
            table,
            artifact,
            own[artifact] if artifact in own else names.identity(),
        )
        for artifact, table in tables.items()
    }


def alignment_sensitivity(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    methods: tuple[str, ...] = ("attach", "slice", "consensus"),
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Word-measure sensitivity and correction QA across line algorithms.

    A derived surface of vertical drift correction, so it is gated with
    it and raises rather than returning something that looks like a result.
    """
    if not drift_correction_enabled():
        raise ValueError(
            "alignment_sensitivity is experimental and off by default (vertical "
            "drift correction is not fully integrated yet). Set "
            f"{EXPERIMENTAL_ENV_VAR}=1 to enable it."
        )
    from .analysis.preprocessing import measure_sensitivity

    words, word_names = named_in(words, "words")
    fixations, fix_names = named_in(fixations, "fixations")
    names = call_names(fixations=fix_names, words=word_names)
    tables = measure_sensitivity(words, fixations, methods)
    if names is None:
        return tables
    ids = names.identity()
    merged, correction_report = tables
    return (
        named_out(merged, "alignment_sensitivity", ids),
        named_out(correction_report, "alignment_sensitivity", ids),
    )


def _require_corpus_columns(
    data: pd.DataFrame, kind: str, value_col: str, series_col: str, overview_spread: str
) -> None:
    if overview_spread not in OVERVIEW_SPREADS:
        raise ValueError("Choose 'range', 'sd' or 'none' for overview_spread.")
    names = {"<value>": value_col, "<series>": series_col}
    if kind not in CORPUS_COLUMNS:
        raise ValueError(f"kind must be one of {', '.join(CORPUS_COLUMNS)}.")
    if kind == "rates" and not {"skip_rate", "regression_in_rate"}.intersection(data):
        raise ValueError("A rates chart needs skip_rate or regression_in_rate.")
    columns = CORPUS_COLUMNS[kind]
    if overview_spread != "range":
        if kind not in ("overview", "ranked"):
            raise ValueError(
                f"Only overview and ranked figures accept overview_spread={overview_spread!r}."
            )
        columns = ("<series>", "<value>", *OVERVIEW_SPREADS[overview_spread])
    required = [names.get(column, column) for column in columns]
    missing = [column for column in required if column not in data.columns]
    if not missing:
        return
    hint = (
        f" Name the measure column with value_col= (--value-col on the CLI); "
        f"it is {value_col!r} now."
        if value_col in missing
        else ""
    )
    if series_col in missing:
        hint += " Name the grouping column with series_col= (--series-col on the CLI)."
    raise ValueError(
        f"A {kind!r} corpus figure reads the column(s) "
        f"{', '.join(repr(column) for column in missing)}, which the table doesn't "
        f"have. Columns present ({len(data.columns)}): {column_preview(data)}.{hint}"
    )


def run_analysis_recipe(
    recipe: dict[str, Any] | str | Path,
    words: pd.DataFrame,
    fixations: pd.DataFrame | None = None,
    *,
    raw_gaze: pd.DataFrame | None = None,
    participant_metadata: TablesLike | None = None,
    trial_metadata: TablesLike | None = None,
    text_metadata: TablesLike | None = None,
    annotations: str | Path | None = None,
    column_names: dict[str, Any] | None = None,
    compared_datasets: Mapping[str, DatasetLike] | None = None,
) -> pd.DataFrame:
    """Recreate a corpus overview, text characteristics, per-word cohort
    profile, measure vs feature table or two-group word profile.

    A two-group word profile whose groups came from several datasets (Groups →
    **Compare with datasets**) needs each other dataset's tables too, under
    the name the recipe's ``compared_datasets`` records.

    Args:
        recipe: The downloaded recipe JSON path or its decoded object.
        words: Normalized Words table from `load_scanpath_data` or a corpus loader.
        fixations: The matching normalized Fixations table, when present.
        raw_gaze: Normalized samples from `load_raw_gaze` when the text filter uses their IDs.
        participant_metadata: The original participant metadata table for a reader filter.
        trial_metadata: The original trial metadata table for a trial filter.
        text_metadata: The original text metadata table for a text filter.
        annotations: Path to the dataset's exported annotations JSON for a star or tag filter.
        column_names: Source column maps when supplying canonical frames.
        compared_datasets: The other datasets the recipe's groups were drawn
            from, ``{name: (words, fixations)}``, each as `load_scanpath_data`
            or a built-in loader returns it: the whole tables. The page's
            trial filters apply to ``words`` alone; each compared dataset is
            narrowed by the filters the recipe records for it, as in the app.

    Returns:
        The published table under the dataset's own output column names.

    Raises:
        ValueError: Unsupported recipe, missing filter fields, a compared
            dataset missing or extra, or mismatched result.

    Examples:
        ```python
        words, fixations = sps.load_sample_data()
        table = sps.run_analysis_recipe(
            "difference_profile_tfd.recipe.json",
            words,
            fixations,
            compared_datasets={"My study": sps.load_scanpath_data("ia.csv", "fix.csv")},
        )
        ```
    """
    from .analysis.analysis_recipe import analysis_recipe_table

    if isinstance(recipe, (str, Path)):
        recipe = json.loads(Path(recipe).read_bytes())
    words, word_names = named_in(words, "words", column_names=column_names)
    fixations, fix_names = named_in(
        fixations, "fixations", optional=True, column_names=column_names
    )
    samples, _ = named_in(
        raw_gaze, "raw_gaze", optional=True, column_names=column_names
    )
    table = analysis_recipe_table(
        recipe,
        words,
        fixations,
        raw_gaze=samples,
        metadata={
            "participant": participant_metadata,
            "trial": trial_metadata,
            "text": text_metadata,
        },
        annotations=annotations,
        compared=_canonical_datasets(compared_datasets),
    )
    headers = recipe["result"].get("headers")
    if headers is not None:
        if (
            not isinstance(headers, list)
            or len(headers) != len(table.columns)
            or any(not isinstance(header, str) or not header for header in headers)
            or len(set(headers)) != len(headers)
        ):
            raise ValueError("Invalid output column names in the analysis recipe.")
        table = table.set_axis(headers, axis="columns")
    else:
        names = call_names(column_names, words=word_names, fixations=fix_names)
        table = _cn.as_written(table, names.identity() if names else None)
    expected = recipe["result"].get("sha256")
    if expected is not None:
        import hashlib

        csv = table.to_csv(index=False, lineterminator="\n").encode("utf-8")
        if hashlib.sha256(csv).hexdigest() != expected:
            raise ValueError(
                "The reproduced CSV differs from the original. Check the source tables, import mapping, filter inputs and app version."
            )
    return table


#: One dataset's ``(words, fixations)``, as `combine_datasets` and
#: `run_analysis_recipe` take it; the fixations may be ``None``.
DatasetLike = tuple[pd.DataFrame, pd.DataFrame | None]


def _canonical_datasets(
    datasets: Mapping[str, DatasetLike] | None,
) -> dict[str, tuple[pd.DataFrame, pd.DataFrame | None]] | None:
    """Each dataset's tables under the canonical names, as checked inputs."""
    if datasets is None:
        return None
    out: dict[str, tuple[pd.DataFrame, pd.DataFrame | None]] = {}
    for name, tables in datasets.items():
        if not isinstance(tables, tuple) or len(tables) != 2:
            raise ValueError(f"Give dataset {name!r} as its (words, fixations) tables.")
        words, _ = named_in(tables[0], "words")
        fixations, _ = named_in(tables[1], "fixations", optional=True)
        out[str(name)] = (words, fixations)
    return out


def combine_datasets(datasets: Mapping[str, DatasetLike]) -> ScanpathData:
    """Stack several datasets into one pool to compare, as Corpus Analysis'
    Groups → **Compare with datasets** stacks them.

    Each row gets its dataset's name in a ``dataset`` column, which groups can
    split or filter by. The first dataset keeps its participant IDs; the
    others' read ``"<dataset> · <participant>"``, since two studies can reuse
    IDs for different readers. Text IDs are kept, so a text two datasets share
    is one text. A reading measure only some of the datasets carry is dropped,
    so every measure left compares all of them.

    Args:
        datasets: ``{name: (words, fixations)}``, each as `load_scanpath_data`
            or a built-in loader returns it, the pool's own dataset first. The
            fixations may be ``None``.

    Returns:
        The combined ``(words, fixations)``, under the canonical column names.

    Raises:
        ValueError: No dataset, a blank or repeated name, or a table that is
            not normalized.

    Examples:
        ```python
        words, fixations = sps.combine_datasets(
            {
                "Sample data": sps.load_sample_data(),
                "My study": sps.load_scanpath_data("ia.csv", "fix.csv"),
            }
        )
        words.groupby("dataset")["total_fixation_duration_ms"].mean()
        ```
    """
    from .analysis.aggregation import combine_datasets as combine

    tables = _canonical_datasets(datasets) or {}
    return ScanpathData(*combine(tables))


def plot_analysis_recipe(
    recipe: dict[str, Any] | str | Path,
    table: pd.DataFrame | str | Path,
) -> go.Figure:
    """Redraw the chart a Corpus Analysis recipe was saved beside, from its table.

    The recipe's ``figure`` entry holds the chart's kind, colors, fonts and its
    :material/grid_on: **Chart layout** style, as `plot_corpus_figure`'s keyword
    arguments, so the figure matches the one on screen. Recipes from the
    Overview, Text characteristics, a Cohort profile, Measure vs feature, Group means & difference,
    a Difference word profile and Overlaid word profiles carry one.

    Args:
        recipe: The downloaded recipe JSON path or its decoded object.
        table: The recipe's table: the CSV downloaded beside it (its path or
            frame), or what `run_analysis_recipe` returns.

    Returns:
        The figure.

    Raises:
        ValueError: The recipe has no figure, or its figure has a setting
            `plot_corpus_figure` does not take, or the table lacks the figure's
            columns.
    """
    from .analysis.analysis_recipe import read_recipe_table, recipe_figure

    if isinstance(recipe, (str, Path)):
        recipe = json.loads(Path(recipe).read_bytes())
    if isinstance(table, (str, Path)):
        table = read_recipe_table(recipe, table)
    table, kwargs = recipe_figure(recipe, table)
    return plot_corpus_figure(table, **kwargs)


def plot_corpus_figure(
    data: pd.DataFrame,
    *,
    kind: str,
    measure_label: str = "Value",
    series_col: str = "series",
    value_col: str = "value",
    as_percent: bool = False,
    overview_spread: str = "range",
    colors: Sequence[str] | None = None,
    canvas_width: int = 1000,
    base_font_size: int = 14,
    font_family: str = CHART_FONT_FAMILY,
    group_labels: Sequence[str] | None = None,
    feature_label: str = "Feature",
    categorical: bool = False,
    feature_line: str = "trend",
    feature_jitter: bool = False,
    highlight_rank: int | None = None,
    subject: str | None = None,
    spread_label: str = "SD",
    aggregate: str = "mean",
    distribution_kind: str = "violin",
    row_label: str | None = None,
    colorscale: str = "Blues",
    stimulus_settings: Mapping[str, Any] | None = None,
    height: int | None = None,
    chart_title: str | None = None,
    x_axis_title: str | None = None,
    y_axis_title: str | None = None,
    y_axis_title_position: str = "side",
    x_tick_count: int | None = None,
    y_tick_count: int | None = None,
    x_tick_step: float | None = None,
    y_tick_step: float | None = None,
    x_tick_suffix: str | None = None,
    y_tick_suffix: str | None = None,
    x_range: Sequence[float] | None = None,
    y_range: Sequence[float] | None = None,
    legend: Mapping[str, Any] | str | None = None,
    legend_names_colored: bool = False,
    font_color: str | None = None,
    marker_size: float | None = None,
    marker_opacity: float | None = None,
    trend_line_width: float | None = None,
    error_bar_thickness: float | None = None,
    error_bar_width: float | None = None,
    axis_lines: bool = False,
) -> go.Figure:
    """Draw a Corpus Analysis chart from a tidy table.

    The headless form of Corpus Analysis's figures, in the same colors. The
    style options are those of the app's :material/grid_on: **Chart layout**, and
    an analysis recipe's ``figure`` entry holds this call's keyword arguments
    (`plot_analysis_recipe`). Each style option left at its default keeps the
    figure's own choice.

    Args:
        data: The tidy table. ``kind="profile"`` reads ``word_id`` and ``value_col``
            (and optional ``lo`` / ``hi``), ``"distribution"`` reads ``value_col``, and
            ``"difference"`` reads ``word_id`` and ``diff``. An ``"overview"`` reads the
            group ID in ``series_col``, the mean in ``value_col``, and its observed
            minimum and maximum in ``lo`` and ``hi`` or sample SD in ``sd``
            (neither with ``overview_spread="none"``).
            It plots the 12 highest means. ``"ranked"`` reads the same table and
            plots every group side by side, from the lowest mean to the highest.
            ``"means"`` reads the group in ``series_col``, its mean in ``value_col``
            and optionally the length of its error bar to either side in
            ``error``, and draws one bar per group. ``"feature"`` reads each word's
            ``feature`` and its value in ``value_col`` (and optional ``word_text``
            for the hover).
            A ``"trend"`` reads ``trial_index``, ``value_col`` and optionally ``sem``.
            For a group trend, supply one summary row per trial position. To
            overlay individual lines, add rows with a ``participant_id`` and
            leave that column blank on the summary rows. A single participant
            or a summary alone can omit the column. A ``"time"`` chart reads
            ``x`` in place of ``trial_index``. In the app, **Code for this chart**
            supplies the input table for each kind.
        kind: ``"overview"``, ``"ranked"``, ``"means"``, ``"profile"``, ``"distribution"``, ``"difference"``,
            ``"feature"``, ``"trend"``, ``"time"``, ``"rates"``, ``"readers"``,
            ``"matrix"``, ``"stimulus"``, ``"density"``, ``"landing"``,
            ``"progression"`` or ``"bars"``. A feature chart shows a scatter
            with a trend line and Pearson r (or a line of means, see
            ``feature_line``) for a numeric feature or one box per category. A readers chart uses ``participant_id`` for each
            reader's rows and missing IDs for the optional cohort line.
        highlight_rank: The overview row to mark with a diamond, counting
            from 1 in descending order. Zero leaves room for the app's toolbar
            with no row selected. A ranked chart marks the same group: 1 is the
            highest mean, at its right end.
        subject: Text or screen named in a word profile's title.
        spread_label: Name of the band around a profile, or of a group mean's
            error bar in its hover label.
        aggregate: Statistic shown in profiles or group bars.
        distribution_kind: "violin" or "box".
        row_label: Heading for a word matrix's rows, or what a ranked chart's
            groups are, such as ``"Texts"``.
        colorscale: Color scale of a word matrix.
        stimulus_settings: Display settings for a word-box heatmap.
        measure_label: The measure's label, and the series' name when the table has no
            ``series_col``.
        series_col: The group ID for an overview, or the column naming each overlaid series.
        value_col: The column holding the values.
        as_percent: Display overview proportions as percentages on the axis and in
            hover labels. Supply values and bounds on the 0–1 scale.
        overview_spread: ``"range"`` draws the observed minimum to maximum.
            ``"sd"`` draws mean ± one standard deviation from the ``sd`` column.
            Leave SD blank for a single observation. ``"none"`` draws the values
            alone, such as means without their spread or the number of words in
            each text.
        colors: The series' colors, in order. Left out, the app's palette.
        canvas_width: The figure's width in px.
        base_font_size: The base font size in px, for tick labels, titles and legend.
        font_family: The font family, as CSS names it. Left out, the app's
            own font, Source Sans (the system's sans-serif where it is not
            installed), not the stimulus font.
        group_labels: A difference's two groups, A then B, as its color bar names them.
        feature_label: A measure vs feature chart's feature, as its x axis names it.
        categorical: Draw a measure vs feature chart's feature as categories
            (a box per category) rather than numbers.
        feature_line: What a numeric feature chart draws over its dots:
            ``"trend"``, a straight trend line with Pearson r; ``"mean"``, the mean
            of the words at each value of a whole-number feature, else in steps of
            equal width, leaving out a step with fewer than 3 words or 1 in 2,000
            of them; or ``"none"``.
        feature_jitter: Spread the dots of a whole-number feature, such as a number
            of letters, up to 0.3 to either side, so that they hide each other
            less. The line and the hover labels keep the recorded values.
        height: The figure's height in px. Left out, the figure's own.
        chart_title: The title above the chart. ``""`` hides it; left out, the
            figure's own.
        x_axis_title: The x axis's title. ``""`` hides it; left out, the figure's own.
        y_axis_title: The y axis's title. ``""`` hides it; left out, the figure's own.
        y_axis_title_position: ``"side"`` draws the y title rotated beside the axis;
            ``"above"`` draws it as one line above the plot, starting over the tick
            labels.
        x_tick_count: At most this many x ticks.
        y_tick_count: At most this many y ticks.
        x_tick_step: The distance between x ticks, in the axis's units.
        y_tick_step: The distance between y ticks, in the axis's units.
        x_tick_suffix: Text after each x tick label, such as ``" ms"``.
        y_tick_suffix: Text after each y tick label.
        x_range: ``(low, high)``. On a profile or a difference, the first and last
            word drawn (by ``word_id``); on an overview or a distribution, the x
            axis's limits.
        y_range: ``(low, high)``, the y axis's limits.
        legend: Where the legend goes, as ``render --legend`` spells it
            (``"top-right-inside,stacked,14"``: a position, then an arrangement and
            a text size in px) or as ``{"position", "arrangement", "size"}``.
        legend_names_colored: Draw the legend as each series' name in its own
            color after a dot, with no line or marker sample.
        font_color: The ``#rrggbb`` color of every title, tick label and legend.
        marker_size: The size in px of each dot (an overview's means, a profile's words).
        marker_opacity: The dots' opacity, above 0 and at most 1.
        trend_line_width: The width in px of a feature chart's trend line or line
            of means, whose dots are three times as wide.
        error_bar_thickness: The line width of an overview's, a ranked chart's or a
            group mean's error bars, in px.
        error_bar_width: The width in px of the caps on those error bars.
        axis_lines: Draw both axes as lines, with their ticks outside.

    Returns:
        The figure.

    Raises:
        ValueError: The table lacks a column its ``kind`` reads (the message names it
            and the columns present), ``kind`` is unknown, or a style option has a
            value it does not take.
    """
    kind = str(kind).lower()
    _require_corpus_columns(data, kind, value_col, series_col, overview_spread)
    if as_percent and kind not in _PERCENT_KINDS:
        raise ValueError(
            "Percentage formatting is available for overview, ranked and means figures."
        )
    if isinstance(legend, str):
        legend = parse_legend_spec(legend)
    style = corpus_style.from_mapping(
        {
            name: value
            for name, value in (
                ("height", height),
                ("chart_title", chart_title),
                ("x_axis_title", x_axis_title),
                ("y_axis_title", y_axis_title),
                ("y_axis_title_position", y_axis_title_position),
                ("x_tick_count", x_tick_count),
                ("y_tick_count", y_tick_count),
                ("x_tick_step", x_tick_step),
                ("y_tick_step", y_tick_step),
                ("x_tick_suffix", x_tick_suffix),
                ("y_tick_suffix", y_tick_suffix),
                ("x_range", x_range),
                ("y_range", y_range),
                ("legend", legend),
                ("legend_names_colored", legend_names_colored or None),
                ("font_color", font_color),
                ("marker_size", marker_size),
                ("marker_opacity", marker_opacity),
                ("trend_line_width", trend_line_width),
                ("error_bar_thickness", error_bar_thickness),
                ("error_bar_width", error_bar_width),
                ("axis_lines", axis_lines or None),
            )
            if value is not None
        }
    )
    data = corpus_style.word_window(data, style, kind)
    fonts = dict(
        canvas_width=canvas_width,
        base_font_size=base_font_size,
        font_family=font_family,
        colors=colors,
    )
    fig = _corpus_figure(
        data,
        kind,
        _CorpusColumns(measure_label, series_col, value_col),
        as_percent=as_percent,
        overview_spread=overview_spread,
        group_labels=group_labels,
        feature=_CorpusFeature(
            feature_label, categorical, feature_line, feature_jitter
        ),
        fonts=fonts,
        detail=_CorpusDetail(
            subject,
            spread_label,
            aggregate,
            distribution_kind,
            row_label,
            colorscale,
            stimulus_settings,
            highlight_rank,
            style.chart_title,
            style.x_axis_title,
        ),
    )
    if kind in ("trend", "time") and style.chart_title:
        # The trend builder already used this title and marks an empty result.
        style = replace(style, chart_title=None)
    return corpus_style.apply(fig, style, kind)


#: The kinds whose value axis can read as percentages.
_PERCENT_KINDS = ("overview", "ranked", "means")


class _CorpusFeature(NamedTuple):
    """A measure vs feature chart's feature, and how its words are drawn."""

    label: str
    categorical: bool
    line: str
    jitter: bool


class _CorpusColumns(NamedTuple):
    """What a corpus figure reads its values and series from."""

    measure_label: str
    series_col: str
    value_col: str


def _series(data: pd.DataFrame, columns: _CorpusColumns) -> dict[str, pd.DataFrame]:
    """The table's rows per overlaid series, by name, with the values in ``value``."""
    label, series_col, value_col = columns
    table = data.rename(columns={value_col: "value"})
    if series_col not in data:
        return {label: table}
    return {str(name): group for name, group in table.groupby(series_col, sort=False)}


class _CorpusDetail(NamedTuple):
    subject: str | None
    spread_label: str
    aggregate: str
    distribution_kind: str
    row_label: str | None
    colorscale: str
    stimulus_settings: Mapping[str, Any] | None
    highlight_rank: int | None
    title: str | None
    x_label: str | None


def _detail_figure(
    table: pd.DataFrame,
    kind: str,
    columns: _CorpusColumns,
    detail: _CorpusDetail,
    fonts: dict[str, Any],
    *,
    group_labels: Sequence[str] | None,
) -> go.Figure:
    """The charts which use their own palette and the stimulus plot."""
    fonts = {k: v for k, v in fonts.items() if k != "colors"}
    data = table.rename(columns={columns.value_col: "value"})
    label = columns.measure_label
    if kind in ("trend", "time"):
        return trend_from_table(
            data,
            trial_order=kind == "trend",
            label=label,
            title=detail.title,
            x_label=detail.x_label,
            fonts=fonts,
        )
    if kind == "matrix":
        return make_word_matrix_heatmap(
            data,
            row_col=columns.series_col,
            row_label=detail.row_label,
            measure_label=label,
            row_order=group_labels,
            colorscale=detail.colorscale,
            **fonts,
        )
    if kind == "readers":
        individual = individual_rows(data)
        cohort = data.loc[~individual, ["word_id", "value"]]
        return make_small_multiples_figure(
            data.loc[individual],
            measure_label=label,
            aggregate=detail.aggregate,
            cohort=cohort,
            **fonts,
        )
    if kind == "stimulus":
        from .figures.corpus_code import stimulus_figure

        return stimulus_figure(data, label, detail.stimulus_settings, fonts)
    return _summary_figure(data, kind, detail.aggregate, fonts)


def _summary_figure(
    data: pd.DataFrame, kind: str, aggregate: str, fonts: dict[str, Any]
) -> go.Figure:
    """Charts whose columns and axis titles follow directly from the measure."""
    if kind == "density":
        return make_density_scatter_figure(
            data,
            x_col="duration_ms",
            y_col="saccade_amplitude",
            x_label="Fixation duration (ms)",
            y_label="Incoming saccade amplitude (px)",
            **fonts,
        )
    if kind == "landing":
        return make_landing_curve_figure(data["value"].to_numpy(), **fonts)
    if kind == "progression":
        return make_progression_figure(data, **fonts)
    if kind == "rates":
        return make_word_rate_figure(data, **fonts)
    if kind == "bars":
        return make_paired_bars_figure(data, aggregate=aggregate, **fonts)
    raise ValueError(f"Unknown corpus figure kind {kind!r}.")


def _group_summary_figure(
    data: pd.DataFrame,
    kind: str,
    detail: _CorpusDetail,
    *,
    overview_spread: str,
    **options: Any,  # noqa: ANN401 — the builders' shared keywords
) -> go.Figure:
    """The charts of one value per group: the ranked list, every group side by
    side, and a bar each."""
    if kind == "means":
        return make_group_means_figure(
            data, spread_label=detail.spread_label, **options
        )
    options["overview_spread"] = overview_spread
    if kind == "ranked":
        fig = make_ranked_groups_figure(
            data, group_label=detail.row_label or "Groups", **options
        )
    else:
        fig = make_corpus_overview_figure(data, **options)
    if detail.highlight_rank is None or not fig.data:
        return fig
    if kind == "overview":
        # On touchscreens the toolbar stays visible above the first point.
        fig.update_layout(margin_t=32)
    if detail.highlight_rank:
        dots = len(fig.data[0].x)
        # A ranked chart's highest mean is its last dot.
        marked = (
            dots - detail.highlight_rank
            if kind == "ranked"
            else detail.highlight_rank - 1
        )
        fig.update_traces(
            marker_symbol=["diamond" if i == marked else "circle" for i in range(dots)]
        )
        if kind == "ranked" and 0 <= marked < dots:
            # One diamond among hundreds of dots needs more than its shape.
            color, size = fig.data[0].marker.color, fig.data[0].marker.size
            fig.update_traces(
                marker_color=["#111111" if i == marked else color for i in range(dots)],
                marker_size=[12 if i == marked else size for i in range(dots)],
                # Plotly fades and outlines dots of several sizes by default.
                marker_opacity=1,
                marker_line_width=0,
            )
    return fig


def _corpus_figure(
    data: pd.DataFrame,
    kind: str,
    columns: _CorpusColumns,
    *,
    as_percent: bool,
    overview_spread: str,
    group_labels: Sequence[str] | None,
    feature: _CorpusFeature,
    fonts: dict[str, Any],
    detail: _CorpusDetail,
) -> go.Figure:
    """`plot_corpus_figure`'s figure of ``kind``, before its style."""
    label = columns.measure_label
    if kind in _PERCENT_KINDS:
        return _group_summary_figure(
            data,
            kind,
            detail,
            overview_spread=overview_spread,
            group_col=columns.series_col,
            value_col=columns.value_col,
            as_percent=as_percent,
            measure_label=label,
            **fonts,
        )
    if kind == "profile":
        return make_word_profile_figure(
            _series(data, columns),
            measure_label=label,
            subject=detail.subject,
            spread_label=detail.spread_label,
            aggregate=detail.aggregate,
            **fonts,
        )
    if kind == "distribution":
        groups = {
            name: group["value"].dropna().to_numpy()
            for name, group in _series(data, columns).items()
        }
        return make_distribution_figure(
            groups, metric_label=label, kind=detail.distribution_kind, **fonts
        )
    if kind == "difference":
        if group_labels is not None and len(group_labels) != 2:
            raise ValueError("A difference needs two group labels.")
        label_a, label_b = group_labels or ("Group A", "Group B")
        return make_difference_profile_figure(
            data, measure_label=label, label_a=label_a, label_b=label_b, **fonts
        )
    if kind == "feature":
        return make_feature_scatter_figure(
            data.rename(columns={columns.value_col: "value"}),
            measure_label=label,
            feature_label=feature.label,
            categorical=feature.categorical,
            line=feature.line,
            jitter=feature.jitter,
            **fonts,
        )
    return _detail_figure(data, kind, columns, detail, fonts, group_labels=group_labels)


def _requested_window(value: object) -> tuple[int, int] | None:
    return fixation_window(value) if value is not None else None


def _apply_fixation_index_range(
    trial_fixations: pd.DataFrame,
    fixation_index_range: tuple[int, int] | None,
    pid: str,
    tid: str,
) -> pd.DataFrame:
    """Window the trial to fixations ``start..end`` of ``order_in_trial``.

    The headless form of the app's fixation-index slider: both bounds inclusive,
    1-based, and applied only to the frame that feeds the figure. Raises rather
    than silently drawing an empty scanpath when the window misses the trial."""
    if fixation_index_range is None:
        return trial_fixations
    lo, hi = fixation_index_range
    if trial_fixations.empty:
        return trial_fixations
    if "order_in_trial" not in trial_fixations.columns:
        raise ValueError(
            "fixation_index_range needs the 'order_in_trial' column, which "
            "load_scanpath_data() adds during normalization — pass the frames it "
            "returns."
        )
    windowed = chart_axes.fixation_window(trial_fixations, lo, hi)
    if windowed.empty:
        order = trial_fixations["order_in_trial"]
        raise ValueError(
            f"fixation_index_range=({lo}, {hi}) selects no fixations: participant={pid!r}, "
            f"trial={tid!r} has {len(trial_fixations)} fixations "
            f"(order_in_trial {int(order.min())}–{int(order.max())})."
        )
    return windowed


def _figure_kwargs(
    overrides: dict[str, Any], *, comparing: bool = False
) -> dict[str, Any]:
    settings = {
        **CANONICAL_FIGURE_DEFAULTS,
        **expand_palette(overrides, comparing=comparing),
    }
    if settings.get("heatmap_metric") == "counts":
        settings["heatmap_metric"] = None
    return settings


_NAMED_FIGURE_PARAMS = frozenset(
    {
        "canvas_size",
        "base_font_size",
        "font_family",
        "title",
        "caption",
        "screen",
        "raw_gaze",
        "illustration",
        "illustration_label",
        "fixation_index_range",
        "column_names",
    }
)


def _reject_unknown_options(
    overrides: dict[str, Any], valid: Collection[str], func_name: str
) -> None:
    """Fail on a misspelled/unsupported keyword, naming the closest valid ones.

    Forwarding blindly would surface as ``make_scanpath_figure() got an
    unexpected keyword argument`` — an internal name the caller never typed."""
    unknown = sorted(set(overrides) - set(valid))
    if not unknown:
        return
    parts = []
    for key in unknown:
        # The builders' named parameters too: `canvas=` means `canvas_size=`.
        if (name := RENAMED_KEYWORDS.get(key)) in {*valid, *_NAMED_FIGURE_PARAMS}:
            parts.append(f"{key!r} (it is now {name!r})")
            continue
        close = difflib.get_close_matches(
            key, sorted(set(valid) | _NAMED_FIGURE_PARAMS), n=3, cutoff=0.6
        )
        suffix = (
            f" (did you mean {', '.join(repr(c) for c in close)}?)" if close else ""
        )
        parts.append(f"{key!r}{suffix}")
    raise TypeError(
        f"{func_name}() got an unexpected keyword argument: {', '.join(parts)}. "
        f"help({func_name}) lists its parameters and figure_options() the "
        "figure options with their defaults."
    )


#: Figure options whose value names a column → (the table it is read from, its
#: CLI flag, the values that are not columns, what to do instead). The
#: builders look the column up and draw *nothing* when it is missing, so
#: without this check a misspelling would render a flat-coloured / unmarked
#: figure without a word.
_COLUMN_OPTIONS = {
    "color_by": (
        "fixations",
        "--color-by",
        (UNIFORM_COLOR_FIELD, "line"),
        f"Use {UNIFORM_COLOR_FIELD!r} for one flat color, 'line' to color by "
        "text line, or one of the columns below.",
    ),
    "highlight_column": (
        "words",
        "--highlight-column",
        (),
        "It names the boolean words column marking the text to highlight "
        "(total_skip_flag marks the words never fixated; annotation_flagged and "
        "annotation_tags come from add_annotations, or --annotations); pass "
        "None ('' on the CLI) to highlight nothing.",
    ),
}


#: The figure options whose value names one column, and those naming a
#: list of them — each takes the dataset's own name as well as the internal one.
_ONE_COLUMN_OPTIONS = (
    "color_by",
    "highlight_column",
    "heatmap_metric",
    "word_hover_measure",
    "heatmap_column",
    "x_field",
    "y_field",
)
_COLUMN_LIST_OPTIONS = ("word_hover_fields", "fixation_hover_fields")
#: …and of those, the ones naming a column of the words table.
_WORD_OPTIONS = frozenset(
    ("highlight_column", "word_hover_measure", "heatmap_column", "word_hover_fields")
)


def _canonical_options(
    overrides: dict[str, Any],
    names: ColumnNames | None,
    *,
    words: ColumnNames | None = None,
    raw_gaze: ColumnNames | None = None,
) -> dict[str, Any]:
    """``overrides`` with every column it names in the internal vocabulary —
    a word option in the words table's names (``words``) before the merged
    map's.

    ``heatmap_metric`` is checked here too: the heatmap weights by the fixation
    duration or counts fixations, and any other value — a misspelled column
    name, say — would silently count."""
    out = dict(overrides)

    def canonical(option: str, value: str) -> str:
        if words is not None and option in _WORD_OPTIONS:
            found = words.to_canonical(value)
            if found != str(value):
                return found
        found = names.to_canonical(value) if names is not None else value
        if found == value and raw_gaze is not None and option in ("x_field", "y_field"):
            return raw_gaze.to_canonical(value)
        return found

    if names is not None or words is not None or raw_gaze is not None:
        for option in _ONE_COLUMN_OPTIONS:
            if isinstance(out.get(option), str):
                out[option] = canonical(option, out[option])
        for option in _COLUMN_LIST_OPTIONS:
            if out.get(option) is not None and not isinstance(out[option], str):
                out[option] = [canonical(option, value) for value in out[option]]
    _check_heatmap_metric(out.get("heatmap_metric"), names)
    return out


def _check_heatmap_metric(metric: object, names: ColumnNames | None) -> None:
    """Refuse a ``heatmap_metric`` other than the fixation duration or
    ``"counts"``, naming the duration in the dataset's own names."""
    if metric in (None, "duration_ms", "counts"):
        return
    duration = (
        names.label("duration_ms")
        if names is not None and names.source("duration_ms")
        else "duration_ms"
    )
    raise ValueError(
        f"heatmap_metric={metric!r} (--heatmap-metric on the CLI) must be "
        f"the fixation duration ({duration!r}) or 'counts'."
    )


def _column_labels(
    names: ColumnNames | None,
    word_frame: pd.DataFrame | None,
    fixation_frame: pd.DataFrame | None,
    *,
    raw_gaze: pd.DataFrame | None = None,
    sample_names: ColumnNames | None = None,
    words: ColumnNames | None = None,
) -> dict[str, Any] | None:
    """`FigureSettings.column_labels` for frames that carried names — the
    figure's text in the dataset's own names, as the app writes it, a word
    column also under the words table's own name (`table_figure_labels`)."""
    if names is None:
        return None
    return _cn.table_figure_labels(
        {
            "fixations": names,
            "words": words or names,
            "raw_gaze": sample_names or names,
        },
        {
            table: frame.columns
            for table, frame in (
                ("fixations", fixation_frame),
                ("words", word_frame),
                ("raw_gaze", raw_gaze),
            )
            if frame is not None
        },
    )


def _check_column_options(
    overrides: dict[str, Any], *, words: pd.DataFrame, fixations: pd.DataFrame
) -> None:
    """Raise when an option the caller *named* points at no column.

    Only explicit values are checked. An empty table is not checked — there is
    nothing to color."""
    frames = {"words": words, "fixations": fixations}
    for name, (kind, flag, synthetic, advice) in _COLUMN_OPTIONS.items():
        value = overrides.get(name)
        if value is None or value == "" or value in synthetic:
            continue
        frame = frames[kind]
        present = [str(column) for column in frame.columns]
        if frame.empty or str(value) in present:
            continue
        # Internal helper columns (`_text_id_mapped`) are not the user's to name.
        visible = [column for column in present if not column.startswith("_")]
        close = difflib.get_close_matches(str(value), visible, n=3, cutoff=0.6)
        hint = f" Closest: {', '.join(repr(c) for c in close)}." if close else ""
        raise ValueError(
            f"{name}={value!r} ({flag} on the CLI) names no column of the "
            f"{kind} table.{hint} {advice} Columns present ({len(visible)}): "
            f"{column_preview(frame[visible])}."
        )
    _check_annotated_rules(overrides.get("fixation_flags"), fixations)


def _check_annotated_rules(
    flags: Mapping[str, Any] | None, fixations: pd.DataFrame
) -> None:
    """Raise when ``flags`` marks or hides annotated fixations and the table
    does not say which those are."""
    for rule in annotated_rules(flags):
        column = ANNOTATED_COLUMNS[rule]
        if not fixations.empty and column not in fixations.columns:
            raise ValueError(
                f"fixation_flags[{rule!r}] (--fixation-flags {rule}=… on the CLI) "
                f"marks {rule} fixations, and the fixations table has no "
                f"{column!r} column. Add it with add_annotations, or --annotations "
                "on the CLI."
            )


def _check_picked_items(
    overrides: dict[str, Any], *, words: pd.DataFrame, fixations: pd.DataFrame
) -> None:
    """Raise when ``selected_fixations`` or ``selected_words`` names an item
    the reading does not have. An empty table is not checked."""
    from .dataio.selection import fixation_names, names_of_words, picked_names

    if not (overrides.get("selected_fixations") or overrides.get("selected_words")):
        return
    numbered = (
        chart_axes.event_keys(_data.in_fixation_order(fixations)["order_in_trial"])
        if "order_in_trial" in fixations.columns
        else []
    )
    for name, present, what in (
        ("selected_fixations", fixation_names(numbered), "fixation numbers"),
        ("selected_words", names_of_words(words), "word IDs"),
    ):
        unknown = [
            item
            for item in picked_names(overrides.get(name))
            if present and item not in set(present)
        ]
        if unknown:
            raise ValueError(
                f"{name} (--{name.replace('_', '-')} on the CLI) names "
                f"{', '.join(map(repr, unknown[:5]))}, which this reading does not "
                f"have. Its {what} run from {present[0]!r} to {present[-1]!r}."
            )


def _apply_drift_correction(
    trial_words: pd.DataFrame,
    trial_fixations: pd.DataFrame,
    settings: dict[str, Any],
    *,
    method: str | None,
    connectors: bool,
    explicit: dict[str, Any],
) -> pd.DataFrame:
    """Snap fixations to their assigned text line, in place of the raw y.

    Mirrors what the app does on the static plot (``tabs.render_single_trial_tab``):
    run ``alignment.correct``, color the corrected fixations by line, and
    optionally draw original→corrected connectors. Returns the fixations to plot.
    """
    if method is None or str(method).lower() == "off":
        return trial_fixations
    # Raise rather than ignore. A share link degrades silently because a
    # human can see the figure and the rail; a script cannot, so quietly
    # returning uncorrected fixations under a stated `drift_correction=` would
    # be a wrong result with no signal. Name the env var so it is one step to fix.
    if not drift_correction_enabled():
        raise ValueError(
            "drift_correction is experimental and off by default (vertical "
            f"drift correction is not fully integrated yet). Set "
            f"{EXPERIMENTAL_ENV_VAR}=1 to enable it, or pass drift_correction=None."
        )
    from .analysis import alignment as _alignment  # local: pulls in scipy

    name = str(method).lower()
    if name not in _alignment.ALGORITHMS:
        raise ValueError(
            f"Unknown drift_correction {method!r}; choose one of "
            f"{', '.join(_alignment.ALGORITHMS)} (or None to leave the fixations "
            "uncorrected)."
        )
    if trial_fixations.empty or trial_words.empty:
        return trial_fixations
    original_y = tuple(pd.to_numeric(trial_fixations["y"], errors="coerce"))
    corrected, _ = _alignment.correct(trial_fixations, trial_words, method=name)
    # Colouring by line is what makes the correction legible; an explicit
    # `color_by_line=` still wins.
    if "color_by_line" not in explicit:
        settings["color_by_line"] = True
    if connectors:
        settings["show_connectors"] = True
        settings["connector_y"] = original_y
    return corrected


def _check_samples_on_words(
    settings: FigureSettings,
    readings: Iterable[tuple[pd.DataFrame | None, pd.DataFrame]],
) -> None:
    """Warn that a word-number axis leaves out the samples of a reading without
    word boxes to place them by. ``readings`` are each one's samples and words."""
    drawn = settings.show_raw_gaze and (
        chart_axes.WORD_NUMBER in (settings.x_field, settings.y_field)
    )
    if not drawn or not any(
        samples is not None
        and not samples.empty
        and not chart_axes.placeable_on_words(samples, words)
        for samples, words in readings
    ):
        return
    warnings.warn(
        "word_id puts a raw gaze sample on the word whose box it falls in. A "
        "reading here has no word boxes for its samples, so they are not drawn.",
        stacklevel=3,
    )


def _check_recorded_saccades(settings: FigureSettings, fixations: pd.DataFrame) -> None:
    """Warn that ``saccade_source="Recorded"`` draws the derived saccades on
    screen axes for fixations that carry no recorded ones, as the app does
    without a word for a link opened on such a dataset."""
    if (
        settings.saccade_source != "Recorded"
        or not settings.show_saccades
        or (settings.x_field, settings.y_field) != ("x", "y")
        or carries_recorded_saccades(fixations)
    ):
        return
    warnings.warn(
        'saccade_source="Recorded": these fixations carry no recorded saccades '
        f"(values in {', '.join(RECORDED_SACCADE_ENDS)}, or Data Viewer's "
        "NEXT_SAC_START_X / _Y and NEXT_SAC_END_X / _Y), so the saccades are "
        "drawn between consecutive fixations.",
        stacklevel=3,
    )


def _check_canvas_size(canvas_size: Iterable[object] | None) -> None:
    """Require a ``(width, height)`` pair: a string such as ``"1920x1080"`` would
    be read character by character into a 1 x 9 px canvas and draw an empty
    figure."""
    if canvas_size is None:
        return
    try:
        pair = not isinstance(canvas_size, str) and len(tuple(canvas_size)) == 2
    except TypeError:
        pair = False
    if not pair:
        raise ValueError(
            "canvas_size must be a (width, height) pair in pixels, e.g. "
            f"(2560, 1440); got {canvas_size!r} (--canvas WxH on the CLI)."
        )


#: What ``illustration=True`` sets: the app's *Illustration* design. An
#: option given beside it wins. Its raw-gaze rule depends on the data, so it is
#: `illustration_shows_raw_gaze`, not an entry here: a link carrying the preset
#: leaves the layer to the app, which applies the same rule.
ILLUSTRATION_PRESET = {
    "show_word_boxes": False,
    "show_text": True,
    "show_fixations": True,
    "show_fixation_index": False,
    "show_saccades": True,
    "show_saccade_arrows": False,
    "show_heatmap": False,
    "color_by": UNIFORM_COLOR_FIELD,
    "saccade_color_mode": "One color",
    "saccade_render_mode": "Arc",
    "fixation_snap_to_line": True,
    "fixation_opacity": 1.0,
}


def illustration_shows_raw_gaze(fixations: pd.DataFrame | None) -> bool:
    """Whether the Illustration design keeps the raw-gaze layer: it turns the
    layer off, as the app's does, except for a dataset with no fixations, whose
    samples are then all the figure has to draw."""
    return fixations is None or fixations.empty


def _declared_font_family(words: pd.DataFrame | None, font_family: str | None) -> str:
    """``font_family``, or, left out (``None``), the stimulus font the words
    declare (OneStop's Lucida Sans Typewriter), else the generic monospace —
    as the app's font control snaps to it."""
    if font_family is not None:
        return font_family
    from .dataio.data import declared_font_family

    return declared_font_family(words) or FONT_FAMILY


def figure_from_settings(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    settings: str | Path | Mapping[str, object],
    *,
    raw_gaze: pd.DataFrame | None = None,
    words_b: pd.DataFrame | None = None,
    fixations_b: pd.DataFrame | None = None,
    raw_gaze_b: pd.DataFrame | None = None,
    setup_b: SetupSnapshot | None = None,
    words_c: pd.DataFrame | None = None,
    fixations_c: pd.DataFrame | None = None,
    raw_gaze_c: pd.DataFrame | None = None,
    setup_c: SetupSnapshot | None = None,
    words_d: pd.DataFrame | None = None,
    fixations_d: pd.DataFrame | None = None,
    raw_gaze_d: pd.DataFrame | None = None,
    setup_d: SetupSnapshot | None = None,
    **overrides: Any,  # noqa: ANN401 — figure options take values of many types
) -> go.Figure:
    """Draw the reading saved by Share → Settings file or an export bundle.

    Pass the dataset's tables and either a settings filename or its decoded JSON
    object. The file supplies the reading, screen, fixation windows, view mode
    and figure options. Keyword overrides take precedence over saved values.
    For a comparison with another dataset, pass its tables as `words_b` and
    `fixations_b`. A saved comparison's scanpaths C and D are drawn with their
    own windows, styles and legend names; one from another dataset takes that
    dataset's tables as `words_c` / `fixations_c` (`_d` for D), and is left
    out with a warning without them. `extra_scanpaths` replaces C and D. Pass
    the raw gaze tables to replay samples from any reading, and `setup_b` /
    `setup_c` / `setup_d` to state another dataset's screen.

    Examples:
        ```python
        words, fixations = sps.load_sample_data()
        fig = sps.figure_from_settings(words, fixations, "scanpath_studio_settings.json")
        ```
    """
    from dataclasses import replace

    from .figures.saved_view import read_view

    requested_mode = overrides.pop("mode", None)
    view = read_view(
        settings,
        mode=Mode(requested_mode) if requested_mode is not None else None,
        trial_b=overrides.pop("trial_b", None),
    )
    selection = {
        key: overrides.pop(key)
        for key in ("participant", "trial", "screen")
        if key in overrides
    }
    view = replace(
        view,
        **{
            key: str(value) if value is not None else None if key == "screen" else ""
            for key, value in selection.items()
        },
    )
    fixations, report = view.prepare_fixations(words, fixations)
    view = view.resolve(words, fixations, raw_gaze)
    fig = _draw_saved_view(
        view,
        words,
        fixations,
        raw_gaze=raw_gaze,
        words_b=words_b,
        fixations_b=fixations_b,
        raw_gaze_b=raw_gaze_b,
        setup_b=setup_b,
        extra_tables={
            letter: tables
            for letter, tables in (
                (
                    "C",
                    _given(words_c, fixations_c, raw_gaze_c, setup_c),
                ),
                (
                    "D",
                    _given(words_d, fixations_d, raw_gaze_d, setup_d),
                ),
            )
            if tables
        },
        overrides=overrides,
    )
    if not report.empty:
        from .analysis.preprocessing import annotate_report, report_row

        pid, tid = resolve_trial(
            words,
            fixations,
            view.participant or None,
            view.trial or None,
            raw_gaze=raw_gaze,
        )
        annotate_report(fig, report_row(report, pid, tid))
    return fig


def _given(
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    raw_gaze: pd.DataFrame | None,
    setup: SetupSnapshot | None,
) -> dict[str, Any]:
    """The `CompareScanpath` fields a caller gave a saved C or D, by name."""
    fields = {
        "words": words,
        "fixations": fixations,
        "raw_gaze": raw_gaze,
        "setup": setup,
    }
    return {name: value for name, value in fields.items() if value is not None}


def _check_extra_tables(
    compare: Comparison, extra_tables: Mapping[str, Mapping[str, Any]]
) -> None:
    """Refuse a C's or D's tables (``words_c``, …) the file has no reading
    for, and a screen (``setup_c``) given without the tables it describes."""
    saved = {reading.letter for reading in compare.extras}
    for letter, tables in extra_tables.items():
        suffix = letter.lower()
        if letter not in saved:
            raise ValueError(
                f"The settings file draws no scanpath {letter}, so it has no use "
                f"for words_{suffix} / fixations_{suffix} / raw_gaze_{suffix} / "
                f"setup_{suffix}."
            )
        if not {"words", "fixations", "raw_gaze"} & set(tables):
            raise ValueError(
                f"setup_{suffix} states the screen of scanpath {letter}'s own "
                f"dataset, so pass its tables as words_{suffix} / "
                f"fixations_{suffix} too."
            )


def _with_saved_tables(
    reading: ComparedReading,
    scanpath: CompareScanpath,
    tables: Mapping[str, Any] | None,
) -> CompareScanpath:
    """A saved C or D as the tables its dataset was given for it, if any,
    named by its saved dataset and on its saved screen unless they state one."""
    if not tables:
        return scanpath
    from dataclasses import replace

    return replace(
        scanpath,
        **{"setup": SetupSnapshot.from_canvas(reading.canvas), **tables},
        dataset=reading.dataset,
    )


def _draw_saved_view(
    view: SavedView,
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    *,
    raw_gaze: pd.DataFrame | None,
    words_b: pd.DataFrame | None,
    fixations_b: pd.DataFrame | None,
    raw_gaze_b: pd.DataFrame | None,
    setup_b: SetupSnapshot | None,
    extra_tables: Mapping[str, Mapping[str, Any]],
    overrides: dict[str, Any],
) -> go.Figure:
    from .figures.saved_view import drawable_extras

    options: dict[str, Any] = dict(view.call_arguments(explicit=False))
    if isinstance(view.canvas, DatasetCanvas):
        options["canvas_size"] = view.canvas
    options.update(view.figure_options(overrides, view.mode))
    if "illustration_label" in overrides:
        options.pop("illustration_reasons", None)
    other = view.compare
    reading = (view.participant or None, view.trial or None)
    if other is not None:
        _saved_b_options(
            view, other, options, (words_b, fixations_b, raw_gaze_b), setup_b
        )
        target = (other.b.participant, other.b.trial)
        _check_extra_tables(other, extra_tables)
        # Called here, not in the helper: its warning's fixed stacklevel names
        # the caller of this function.
        extras = (
            ()
            if "extra_scanpaths" in options
            else drawable_extras(other, with_tables=frozenset(extra_tables))
        )
        _saved_extra_options(view, extras, options, extra_tables)
        if view.mode is Mode.COMPARISON:
            options.setdefault("layout", other.layout)
            options.setdefault("labels", other.labels)
            return compare_scanpaths(
                words,
                fixations,
                resolve_trial(words, fixations, *reading, raw_gaze=raw_gaze),
                target,
                raw_gaze=raw_gaze,
                raw_gaze_b=raw_gaze_b,
                **options,
            )
        options["trial_b"] = target
        for key, label in zip(("label_a", "label_b"), view.replay_labels, strict=False):
            options.setdefault(key, label)
    if view.mode.animates:
        return animate_scanpath(
            words,
            fixations,
            *reading,
            raw_gaze=raw_gaze,
            raw_gaze_b=raw_gaze_b,
            **options,
        )
    return plot_scanpath(words, fixations, *reading, raw_gaze=raw_gaze, **options)


def _saved_b_options(
    view: SavedView,
    compare: Comparison,
    options: dict[str, Any],
    tables_b: tuple[pd.DataFrame | None, pd.DataFrame | None, pd.DataFrame | None],
    setup_b: SetupSnapshot | None,
) -> None:
    """Add a saved comparison's scanpath B to ``options``: its dataset, its
    screen, and the tables its dataset was given (``tables_b``: ``words_b``,
    ``fixations_b``, ``raw_gaze_b``), which a B from another dataset needs."""
    words_b, fixations_b, raw_gaze_b = tables_b
    if (
        compare.b.dataset
        and words_b is None
        and fixations_b is None
        and not (view.mode.animates and raw_gaze_b is not None)
    ):
        raise ValueError(
            f"Pass the tables for scanpath B's dataset {compare.b.dataset!r} as words_b and fixations_b."
        )
    options.setdefault("compare_stimulus", compare.compare_stimulus)
    if compare.b.dataset:
        options.setdefault("dataset_b", compare.b.dataset)
    elif (
        view.editor_canvas
        and words_b is None
        and fixations_b is None
        and raw_gaze_b is None
    ):
        # The selected canvas states A's size. B can have another screen
        # in this dataset, with the dataset editor's size as its fallback.
        canvas_a = options.get("canvas_size")
        if canvas_a and not isinstance(canvas_a, DatasetCanvas):
            options.setdefault("setup", SetupSnapshot.from_canvas(canvas_a))
        options["canvas_size"] = view.editor_canvas
    saved_canvas_b = (
        compare.b.canvas
        if options.get("screen_b", compare.b.screen) == compare.b.screen
        else None
    )
    options.setdefault("setup_b", setup_b or SetupSnapshot.from_canvas(saved_canvas_b))
    if words_b is not None or fixations_b is not None:
        options.update(words_b=words_b, fixations_b=fixations_b)


def _saved_extra_options(
    view: SavedView,
    extras: Sequence[ComparedReading],
    options: dict[str, Any],
    extra_tables: Mapping[str, Mapping[str, Any]],
) -> None:
    """Add a saved comparison's drawable scanpaths C and D (``extras``) to
    ``options``, each on the tables its dataset was given (``extra_tables``,
    by letter)."""
    from .figures.saved_view import extra_scanpaths

    if extras:
        options["extra_scanpaths"] = [
            _with_saved_tables(reading, scanpath, extra_tables.get(reading.letter))
            for reading, scanpath in zip(
                extras,
                extra_scanpaths(extras, animates=view.mode.animates),
                strict=True,
            )
        ]


def plot_scanpath(
    words: pd.DataFrame | None = None,
    fixations: pd.DataFrame | None = None,
    participant: str | None = None,
    trial: str | None = None,
    *,
    screen: str | None = None,
    canvas_size: tuple[int, int] | None = None,
    base_font_size: int = 16,
    font_family: str | None = None,
    raw_gaze: pd.DataFrame | None = None,
    drift_correction: str | None = None,
    drift_connectors: bool = False,
    fixation_index_range: tuple[int, int] | None = None,
    illustration: bool = False,
    illustration_label: str = "auto",
    title: str = "",
    caption: str = "",
    column_names: dict[str, Any] | None = None,
    **figure_overrides: Any,  # noqa: ANN401 — figure options take values of many types
) -> go.Figure:
    """Build one trial's scanpath figure, by default in the app's Scanpath design.

    Every figure option is a keyword (``show_heatmap=True``, ``color_by="pass_index"``,
    ``x_field="order_in_trial"``), and
    [`figure_options`][scanpath_studio.api.figure_options] lists them with their
    defaults. An option naming a column takes either name: frames under the dataset's
    own column names, as ``load_scanpath_data`` returns them by default, are read
    through the map they carry. Use ``x_field="@elapsed_seconds"`` with
    ``y_field="x"`` or ``"y"`` to draw fixation durations against time since the
    reading's first recorded onset. Selecting a screen or index window keeps that origin.
    ``y_field="word_id"`` charts the word number of fixations and raw gaze samples alike:
    a fixation is on the word its Word ID names, and a gaze sample, or a fixation without
    a Word ID, on the word whose box it falls in.
    ``reverse_x_axis=True`` / ``reverse_y_axis=True`` run a chart's axis the other
    way, such as the first fixation at the top of ``y_field="order_in_trial"``; the
    screen view (``x`` by ``y``) keeps the stimulus as it was shown.

    Args:
        words: A normalized words frame from
            [`load_scanpath_data`][scanpath_studio.api.load_scanpath_data], or ``None``
            for a dataset recorded as raw gaze alone.
        fixations: The normalized fixations frame, or ``None`` likewise. A categorical
            ``color_by`` gives each label of its column in this whole frame a color,
            so a category keeps its color in every trial drawn from the same frame.
        participant: The participant ID. It may be left out when the frames hold one
            trial.
        trial: The trial ID. It may be left out when the frames hold one trial.
        screen: The screen of a multipart trial to draw. Left out, the first recorded
            screen; coordinate spaces are never concatenated.
        canvas_size: The monitor size in px, ``(width, height)``. Estimated from the
            data's extent by default; pass the real resolution (``(2560, 1440)`` for
            OneStop) to keep coordinates true to scale.
        base_font_size: The base font size in px.
        font_family: The font family. Left out, the font the data declares for
            its stimulus (OneStop's Lucida Sans Typewriter), else ``monospace``.
        raw_gaze: Samples from [`load_raw_gaze`][scanpath_studio.api.load_raw_gaze],
            filtered to the trial and drawn as recorded, under the fixations. It can be
            the only table: with ``words`` and ``fixations`` ``None``, the trial is
            looked up in the samples, the canvas is estimated from their extent, and the
            figure is the samples alone. No fixations are detected from them, so the
            fixation, saccade and heatmap layers stay empty.
        drift_correction: Experimental. Without ``SCANPATH_EXPERIMENTAL=1``, anything
            but ``None`` or ``"off"`` raises ``ValueError``.
        drift_connectors: Experimental, with ``drift_correction``.
        fixation_index_range: ``(start, end)``: draw only fixations ``start`` to ``end`` of
            the trial, 1-based and both inclusive. The app's **Filters & highlights** →
            **Fixations** → *Index range*.
        illustration: Apply the Illustration design: fixations snapped to their lines,
            arced saccades, one color for the fixations and one for the saccades, no
            heatmap or word boxes, and no raw gaze unless the dataset has no
            fixations. Keywords you pass still win.
        illustration_label: ``"auto"`` labels the figure an illustration when it no
            longer shows the data as recorded; ``"show"`` and ``"hide"`` decide it.
        title: A title band stamped onto the figure without shrinking the plot, like the
            app's *Title & labels*. Literal text, not the app's ``{trial_id}``-style
            pattern, since you know which trial it is.
        caption: A caption band, likewise.
        column_names: Pass ``data.column_names`` from the original load to restore
            source headers after a merge drops ``DataFrame.attrs``. For frames loaded
            with ``names="canonical"``, this also lets the options and figure text
            use the dataset's names.
        **figure_overrides: Any figure option, in place of the app's default. Three take
            a word of explanation:

            - ``palette=`` (``"default"``, ``"print"`` or ``"high-contrast"``, or the
              app's names) sets a group of colors at once. A color you pass explicitly
              wins.
            - ``show_stimulus_image=True`` draws the trial's own stimulus page under the
              scanpath, as the app's **Stimulus** → **Image** does: the ``image_path`` its
              rows carry (from ``load_scanpath_data(image_root=…)`` or
              [`attach_stimulus_images`][scanpath_studio.api.attach_stimulus_images];
              the sample data ships its pages), at its ``image_x`` / ``image_y``. A
              ``stimulus_image=`` you pass wins.
            - ``fixation_snap_to_line=True`` moves each fixation up or down onto its
              text line, keeping its x: its word's line, else the nearest.
              ``fixation_snap_position`` says where, in line heights from the line's
              middle (default −0.5, its top edge). The saccades' ends move with the
              markers, and it does nothing with ``show_fixations=False``.

    Returns:
        The Plotly figure.

    Raises:
        TypeError: An unknown keyword. The message names the closest valid ones.
        ValueError: A value an enumerated option does not take, or a ``color_by`` /
            ``highlight_column`` naming a column the trial's table doesn't have. The
            message names the closest ones.

    Warns:
        UserWarning: ``show_stimulus_image=True`` on a trial with no readable page (a
            PNG). The figure draws none.
    """
    if illustration:
        figure_overrides = {**ILLUSTRATION_PRESET, **figure_overrides}
    _reject_unknown_options(
        figure_overrides, STATIC_FIGURE_PARAMS | {"palette"}, "plot_scanpath"
    )
    _check_canvas_size(canvas_size)
    words, word_names = named_in(
        words, "words", optional=True, column_names=column_names
    )
    fixations, fix_names = named_in(
        fixations, "fixations", optional=True, column_names=column_names
    )
    raw_gaze, gaze_names = _named_samples(raw_gaze, column_names)
    names = call_names(
        column_names, fixations=fix_names, words=word_names, raw_gaze=gaze_names
    )
    word_side = _table_names(column_names, "words", word_names)
    sample_side = _table_names(column_names, "raw_gaze", gaze_names)
    figure_overrides = _canonical_options(
        figure_overrides, names, words=word_side, raw_gaze=sample_side
    )
    axes = (figure_overrides.get("x_field", "x"), figure_overrides.get("y_field", "y"))
    trial_words, trial_fixations, pid, tid, selected_screen = select_part(
        words,
        fixations,
        participant,
        trial,
        screen,
        raw_gaze=raw_gaze,
        elapsed_axis=chart_axes.ELAPSED in axes,
        positions_needed=draws_positions(axes),
    )
    if raw_gaze is not None:
        raw_gaze = _data.filter_raw_gaze(raw_gaze, [pid], [tid])
        raw_gaze = screen_rows(raw_gaze, selected_screen)
    _check_column_options(
        figure_overrides, words=trial_words, fixations=trial_fixations
    )
    _check_picked_items(figure_overrides, words=trial_words, fixations=trial_fixations)
    if isinstance(canvas_size, DatasetCanvas):
        canvas_size = canvas_size.for_screen(
            selected_screen, trial_words, trial_fixations, raw_gaze
        )
    full_fix_range = fixation_range(trial_fixations)
    if canvas_size is None:
        canvas_size = _estimated_canvas(
            trial_words, trial_fixations, raw_gaze, frames=(words, fixations)
        )
    # Window first, correct second — the app's order (tabs._slice_fix_range runs
    # before alignment.correct), so a windowed correction sees only the kept
    # fixations.
    fixation_index_range = _requested_window(fixation_index_range)
    trial_fixations = _apply_fixation_index_range(
        trial_fixations, fixation_index_range, pid, tid
    )
    settings = _figure_kwargs(figure_overrides)
    label_mode = _label_mode(illustration_label)
    if "illustration_reasons" not in figure_overrides:
        from .analysis.illustration import illustration_reasons, resolve_label_reasons

        settings["illustration_reasons"] = resolve_label_reasons(
            label_mode,
            illustration_reasons(
                {
                    **settings,
                    "align_algorithm": drift_correction,
                    "playback_speed": 1.0,
                },
                synthetic=is_authored(words, fixations, raw_gaze),
                fixation_index_range=fixation_range(trial_fixations),
                full_fixation_range=full_fix_range,
            ),
        )
    # Spatial fields are explicit kwargs of make_scanpath_figure, so they can't
    # ride along in **settings without a "multiple values" TypeError.
    x_field = settings.pop("x_field", "x")
    y_field = settings.pop("y_field", "y")
    trial_fixations = _apply_drift_correction(
        trial_words,
        trial_fixations,
        settings,
        method=drift_correction,
        connectors=drift_connectors,
        explicit=figure_overrides,
    )
    if raw_gaze is not None:
        settings.setdefault(
            "show_raw_gaze", not illustration or illustration_shows_raw_gaze(fixations)
        )
    render_settings = FigureSettings.from_mapping(
        settings,
        canvas_width=int(canvas_size[0]),
        canvas_height=int(canvas_size[1]),
        base_font_size=int(base_font_size),
        font_family=_declared_font_family(trial_words, font_family),
        x_field=x_field,
        y_field=y_field,
        column_labels=_column_labels(
            names,
            trial_words,
            trial_fixations,
            words=word_side,
            raw_gaze=raw_gaze,
            sample_names=sample_side,
        ),
        # Every reading's labels, not this trial's, so a category wears one
        # colour in every trial drawn from these frames, as in the app.
        color_categories=category_vocabulary(settings.get("color_by"), fixations),
    )
    if "saccade_source" in figure_overrides:
        _check_recorded_saccades(render_settings, trial_fixations)
    _check_samples_on_words(render_settings, [(raw_gaze, trial_words)])
    fig = make_scanpath_figure(
        trial_words,
        trial_fixations,
        settings=render_settings,
        raw_gaze=raw_gaze,
    )
    annotate_figure(
        fig, title=title, caption=caption, **figure_text_style(render_settings)
    )
    return fig


def _label_mode(illustration_label: str) -> str:
    """``illustration_label`` as the Illustration label's mode: ``"Auto"``,
    ``"Show"`` or ``"Hide"``."""
    label_mode = str(illustration_label).capitalize()
    if label_mode not in {"Auto", "Show", "Hide"}:
        raise ValueError("illustration_label must be 'auto', 'show', or 'hide'.")
    return label_mode


def _named_samples(
    raw_gaze: pd.DataFrame | None,
    column_names: dict[str, Any] | None = None,
) -> tuple[pd.DataFrame | None, ColumnNames | None]:
    """``named_in`` for a raw-gaze table a call may leave out: ``None`` stays
    ``None``, and one that is given must be normalized."""
    if raw_gaze is None:
        return None, None
    return named_in(raw_gaze, "raw_gaze", column_names=column_names)


def _estimated_canvas(
    trial_words: pd.DataFrame,
    trial_fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame | None,
    *,
    frames: tuple[pd.DataFrame | None, pd.DataFrame | None],
) -> tuple[int, int]:
    """The canvas of a trial drawn without a stated size: its screen's own
    canvas columns (words, then fixations, then samples), else the screen the
    whole ``frames`` recorded, else the extent of its data."""
    canvas_size = screen_canvas_size(trial_words)
    if canvas_size is None:
        canvas_size = screen_canvas_size(trial_fixations)
    if canvas_size is None and raw_gaze is not None:
        canvas_size = screen_canvas_size(raw_gaze)
    if canvas_size is None:
        canvas_size = _recorded_screen(*frames, raw_gaze)
    if canvas_size is None:
        # A trial with no fixations is sized from its samples, as the
        # app sizes a raw-gaze-only dataset's canvas.
        canvas_size = _data.compute_canvas_size(
            trial_words,
            trial_fixations
            if not trial_fixations.empty or raw_gaze is None
            else raw_gaze,
        )
    return canvas_size


def animate_scanpath(
    words: pd.DataFrame | None = None,
    fixations: pd.DataFrame | None = None,
    participant: str | None = None,
    trial: str | None = None,
    *,
    screen: str | None = None,
    screen_b: str | None = None,
    raw_gaze: pd.DataFrame | None = None,
    raw_gaze_b: pd.DataFrame | None = None,
    canvas_size: tuple[int, int] | None = None,
    base_font_size: int = 16,
    font_family: str | None = None,
    compact: bool | None = None,
    playback_speed: float = 1.0,
    autoplay: bool = True,
    fixation_index_range: tuple[int, int] | None = None,
    fixation_index_range_b: ComparisonWindow | None = None,
    illustration_label: str = "auto",
    title: str = "",
    caption: str = "",
    column_names: dict[str, Any] | None = None,
    trial_b: tuple[str, str] | None = None,
    dataset_b: str | None = None,
    setup: SetupSnapshot | None = None,
    setup_b: SetupSnapshot | None = None,
    extra_scanpaths: Sequence[CompareScanpath | tuple[str, str]] = (),
    **animation_overrides: Any,  # noqa: ANN401 — figure options take values of many types
) -> go.Figure:
    """Build the animated replay of one trial's scanpath, or of two to four on one
    clock.

    Save it with [`save_figure`][scanpath_studio.api.save_figure]: as
    interactive HTML, whose page keeps the replay's timing, or as a GIF or MP4,
    which keep the same timing. ``fig.show()``
    plays it on Plotly's frame queue, which runs slower than the reading did.

    The replay takes a subset of [`plot_scanpath`][scanpath_studio.api.plot_scanpath]'s
    options (``figure_options("animation")``), and the ones they share default alike, so
    the replay matches the static figure. Set ``show_fixations=False`` to replay the
    saccades alone. Pass timestamped raw gaze to reveal samples alongside fixations
    or to replay a samples-only recording. Set ``highlight_current_word=True``
    to outline each assigned word during its fixation. Keep the word labels
    visible. With both dots and lines off the words alone can carry the replay.
    Set ``gaze_spotlight=True`` to shade the screen except a circle around the
    current gaze.

    **Two scanpaths.** ``trial_b`` co-animates a second trial, like the app's Replay +
    Compare. Both readings are drawn in A's coordinates, so a co-animation is an
    overlay, and a trial from another dataset has to share A's screen. Name that dataset
    with ``dataset_b`` (or give its ``setup_b``), and the pair is checked the way
    [`compare_scanpaths`][scanpath_studio.api.compare_scanpaths] checks an overlay. B's
    frames passed without either are taken to be from A's dataset, as ``render`` passes
    them for ``--compare-participant`` / ``--compare-trial`` alone, and are not checked: two readings of one corpus
    can span different extents, and inferring a canvas from each would refuse pairs that
    shared a screen.

    **More than two.** ``extra_scanpaths`` co-animates scanpaths C and D after B, each
    a [`CompareScanpath`][scanpath_studio.api.CompareScanpath] or a
    ``(participant, trial)`` pair in A's frames, checked as B is: one with its own
    frames and a ``dataset`` or ``setup`` is held to A's screen. C and D replay their
    fixations only, never their samples, and one without fixations is left out with a
    ``UserWarning``.

    Args:
        words: As in [`plot_scanpath`][scanpath_studio.api.plot_scanpath].
        fixations: As in [`plot_scanpath`][scanpath_studio.api.plot_scanpath].
        participant: As in [`plot_scanpath`][scanpath_studio.api.plot_scanpath].
        trial: As in [`plot_scanpath`][scanpath_studio.api.plot_scanpath].
        raw_gaze: Normalized raw gaze samples with timestamps and screen positions.
            The current point disappears during tracking loss. Set ``gaze_hold=True``
            to hold it. Set ``gaze_history="trail"`` for a moving window
            (``gaze_trail_ms=250``), or ``"all"`` for full history. Both accept
            ``gaze_fade=True`` to fade earlier points with age.
        raw_gaze_b: B's samples when B comes from another dataset.
        screen: A's screen of a multipart trial, as in
            [`plot_scanpath`][scanpath_studio.api.plot_scanpath].
        screen_b: B's screen, looked up in B's own trial. Left out, its first recorded
            screen.
        canvas_size: A's monitor size, as in
            [`plot_scanpath`][scanpath_studio.api.plot_scanpath].
        base_font_size: The base font size in px.
        font_family: The font family. Left out, the font the data declares for
            its stimulus (OneStop's Lucida Sans Typewriter), else ``monospace``.
        playback_speed: The replay lasts the reading time divided by this. Any other
            value than ``1`` makes the automatic Illustration label say the timing was
            changed.
        compact: Build frames on demand in saved HTML and movie exports. The
            default uses this for trails and full histories when native frames would
            repeat more than one million sample positions. Use ``False`` to request
            every native Plotly frame for ``fig.show()`` or inspection.
        autoplay: Start the saved HTML's replay when it opens, at ``playback_speed``.
            ``False`` saves it paused, to start with ▶ Play. A GIF or MP4 always plays
            from its first frame.
        fixation_index_range: ``(start, end)``: replay only that window of the trial's
            fixations, 1-based and inclusive. In a co-animation it windows A only, as in
            the app, where A's slider never cuts B.
        fixation_index_range_b: B's window, in a co-animation. ``"all"`` keeps every fixation.
        illustration_label: As in [`plot_scanpath`][scanpath_studio.api.plot_scanpath].
        title: As in [`plot_scanpath`][scanpath_studio.api.plot_scanpath].
        caption: As in [`plot_scanpath`][scanpath_studio.api.plot_scanpath].
        column_names: As in [`plot_scanpath`][scanpath_studio.api.plot_scanpath].
        trial_b: B's ``(participant, trial)``. It is looked up in ``words_b`` /
            ``fixations_b`` when they are given, else in ``words`` / ``fixations``, as
            [`compare_scanpaths`][scanpath_studio.api.compare_scanpaths] takes it.
            An id those frames lack raises. A reading with neither fixations nor
            timestamped samples to replay leaves A's replay alone, with a
            ``UserWarning``.
        dataset_b: The name of B's dataset, when it is another one. The pair is then
            checked as an overlay, and B's participant IDs are prefixed with it, so a
            hover says which dataset the participant is from.
        setup: A's `experimental_setup.SetupSnapshot`, the screen the overlay check
            reads. A side without one is read off its data: the extent of that one
            trial, which rarely spans the whole screen, so state both when you know
            them.
        setup_b: B's.
        extra_scanpaths: Scanpaths C and D (at most two), co-animated after B, which
            they need.
        **animation_overrides: Any figure option the replay takes. Also:

            - ``words_b`` / ``fixations_b``: B's frames. Without ``trial_b`` they must
              hold one trial.
            - ``style_a`` / ``style_b``: each scanpath's style, with the keys
              [`compare_scanpaths`][scanpath_studio.api.compare_scanpaths] takes for
              markers and saccades (``fixation_color``, ``marker_size_range``, ``fixation_opacity``,
              ``hollow_fixations``, ``saccade_color``, ``saccade_style``, ``saccade_width``), so
              the replay and the static comparison draw each trial alike. A lone replay
              ignores them.
            - ``fixation_flags_b``: B's own fixation flags. ``None`` uses A's
              ``fixation_flags``, or ``style_b``'s when it names some.
            - ``show_stimulus_image=True`` draws the trial's own page, as in
              [`plot_scanpath`][scanpath_studio.api.plot_scanpath]. A co-animation draws
              one page, under the text it draws: B's when ``compare_stimulus="b"``, else
              A's.
            - ``palette=`` works here too. Colors it implies that the replay doesn't
              take are dropped rather than raising, since you named a look, not those
              keys.

    Returns:
        The animated Plotly figure.

    Raises:
        ValueError: The selected reading has neither visible fixations nor
            timestamped gaze samples to replay.
        ValueError: An option the replay does not take (the message names the valid
            ones), a style naming ``saccade_types`` (the replay has no saccade-class
            filter), or B frames holding several trials without ``trial_b``.
        MissingOnsetsError: Some fixation has no recorded start time and
            ``estimate_onsets`` is off. A ``ValueError``.
        IncomparableScreensError: B's dataset has a different canvas from A's. A
            ``ValueError``.
    """
    _check_canvas_size(canvas_size)
    if fixations is None and raw_gaze is None:
        raise _EmptyReplayError(
            "This dataset has no fixations to replay. Pass timestamped raw_gaze samples."
        )
    extras = _compare_scanpaths(extra_scanpaths, "A co-animation replays")
    styles_extra = _extra_styles(extras, animation_overrides.get("palette"))
    animation_overrides, named = _replay_options(
        animation_overrides,
        comparing=trial_b is not None
        or raw_gaze_b is not None
        or animation_overrides.get("fixations_b") is not None,
        styles_extra=styles_extra,
    )
    animation_overrides.setdefault(
        "show_raw_gaze", raw_gaze is not None or raw_gaze_b is not None
    )
    raw_gaze, gaze_names = _named_samples(raw_gaze, column_names)
    raw_gaze_b, _ = _named_samples(raw_gaze_b)
    words, word_names = named_in(
        words, "words", optional=True, column_names=column_names
    )
    fixations, fix_names = named_in(
        fixations, "fixations", optional=True, column_names=column_names
    )
    names = call_names(
        column_names, fixations=fix_names, words=word_names, raw_gaze=gaze_names
    )
    word_side = _table_names(column_names, "words", word_names)
    animation_overrides = _canonical_options(
        animation_overrides, names, words=word_side
    )
    named = _canonical_options(named, names, words=word_side)
    show_events = (
        animation_overrides.get("show_fixations", True)
        or animation_overrides.get("show_saccades", True)
        or (
            animation_overrides.get("highlight_current_word", False)
            and animation_overrides.get("show_text", True)
            and not animation_overrides.get("redact_text", False)
        )
    )
    # A spotlight follows the fixations unless samples are asked for.
    spotlight = bool(animation_overrides.get("gaze_spotlight", False))
    reading_a = _select_replay_a(
        _ReplayRequestA(
            participant=participant,
            trial=trial,
            screen=screen,
            window=fixation_index_range,
            setup=setup,
            canvas_size=canvas_size,
        ),
        (words, fixations, raw_gaze),
        named=named,
        positions_needed=show_events
        or (spotlight and not animation_overrides["show_raw_gaze"]),
    )
    request_b = _ReplayRequestB(
        trial=trial_b,
        words=animation_overrides.pop("words_b", None),
        fixations=animation_overrides.pop("fixations_b", None),
        raw_gaze=raw_gaze_b,
        screen=screen_b,
        dataset=dataset_b,
        setup=setup_b,
        window=fixation_index_range_b,
    )
    reading_b = _select_replay_b(request_b, reading_a, (words, fixations, raw_gaze))
    show_samples = animation_overrides["show_raw_gaze"]
    timed_a = timed_samples(reading_a.samples) if show_samples else None
    timed_b = timed_samples(reading_b.samples) if show_samples else None
    reading_b = _check_replay_content(
        reading_a,
        reading_b,
        timed=(timed_a, timed_b),
        wants_b=request_b.wanted,
        show_events=show_events or spotlight,
    )
    if trial_b is not None:
        _render_replay_labels(
            animation_overrides,
            (reading_a, reading_b),
            trial_b,
            screens=(screen, screen_b),
            dataset_b=dataset_b,
        )
    if dataset_b is not None:
        # As `compare_scanpaths` and the app do: B's readers carry their
        # dataset's name, so a hover says whose reader it is.
        reading_b = reading_b.qualified(dataset_b)
    if "compare_stimulus" in animation_overrides:
        animation_overrides["compare_stimulus"] = _compare_stimulus(
            animation_overrides["compare_stimulus"], 2 + len(extras)
        )
    if extras and not request_b.wanted:
        raise ValueError(
            "extra_scanpaths co-animates scanpaths after B, but there is no "
            "scanpath B. Pass trial_b=(participant, trial) too."
        )
    extra_readings = _co_animated_extras(
        extras,
        (words, fixations),
        reading_a.screen_a,
        (reading_a.words, reading_a.extent),
    )
    label_mode = _label_mode(illustration_label)
    if "illustration_reasons" not in animation_overrides:
        animation_overrides["illustration_reasons"] = _replay_illustration_reasons(
            {**animation_overrides, "playback_speed": playback_speed},
            label_mode,
            (reading_a, reading_b),
            extra_readings=extra_readings,
            frames=(
                words,
                fixations,
                raw_gaze,
                raw_gaze_b,
                request_b.words,
                request_b.fixations,
                *(
                    frame
                    for extra in extras
                    for frame in (extra.words, extra.fixations, extra.raw_gaze)
                ),
            ),
        )
    _check_replay_rules(
        [
            (reading_b.fixations, animation_overrides.get("fixation_flags_b")),
            *(
                (reading.fixations, extra.fixation_flags)
                for extra, reading in extra_readings
            ),
        ]
    )
    render_settings = FigureSettings.from_mapping(
        animation_overrides,
        canvas_width=int(reading_a.screen_a.setup.canvas_width),
        canvas_height=int(reading_a.screen_a.setup.canvas_height),
        base_font_size=int(base_font_size),
        font_family=_declared_font_family(reading_a.words, font_family),
        playback_speed=playback_speed,
        autoplay=autoplay,
        column_labels=_column_labels(
            names,
            reading_a.words,
            reading_a.fixations,
            words=word_side,
            raw_gaze=reading_a.samples,
            sample_names=_table_names(column_names, "raw_gaze", gaze_names),
        ),
        # A's whole frames and B's own, as the app colours a co-animation.
        color_categories=category_vocabulary(
            animation_overrides.get("color_by"),
            fixations,
            None
            if request_b.fixations is None
            else _cn.to_canonical_frame(request_b.fixations),
            *(
                _cn.to_canonical_frame(extra.fixations)
                for extra in extras
                if extra.fixations is not None
            ),
        ),
        labels_extra=tuple(
            extra.label or f"Scanpath {COMPARE_SIDE_LETTERS[position + 2]}"
            for position, (extra, _reading) in enumerate(extra_readings)
        ),
        styles_extra=tuple(
            styles_extra[reading.position] for _extra, reading in extra_readings
        ),
        fixation_flags_extra=tuple(
            extra.fixation_flags for extra, _reading in extra_readings
        ),
    )
    fig = make_scanpath_animation(
        reading_a.words,
        reading_a.fixations,
        settings=render_settings,
        compact=compact,
        raw_gaze=timed_a,
        raw_gaze_b=timed_b,
        fixations_b=reading_b.fixations,
        words_b=reading_b.words,
        fixations_extra=[reading.fixations for _extra, reading in extra_readings],
        words_extra=[reading.words for _extra, reading in extra_readings],
    )
    add_illustration_label(
        fig,
        animation_overrides.get("illustration_reasons"),
        text=render_settings.illustration_text,
    )
    annotate_figure(
        fig, title=title, caption=caption, **figure_text_style(render_settings)
    )
    return fig


def _replay_options(
    overrides: dict[str, Any],
    *,
    comparing: bool,
    styles_extra: Sequence[object],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """``animate_scanpath``'s figure options, checked: its ``palette`` spelled
    out, and an option the replay does not take, or a style naming saccade
    classes, refused. Returns the options over the static figure's defaults,
    and the ones the caller named."""
    valid = set(ANIMATION_FIGURE_PARAMS)
    explicit = set(overrides) - {"palette"}
    overrides = expand_palette(overrides, comparing=comparing)
    # Only the keys the caller named are held to the "is this supported?" rule;
    # a palette's extras (heatmap colorscale, highlight text colour, …) that the
    # animation has no parameter for are simply dropped.
    overrides = {k: v for k, v in overrides.items() if k in valid or k in explicit}
    unknown = explicit - valid
    if unknown:
        named = [
            f"{name} (it is now {RENAMED_KEYWORDS[name]})"
            if RENAMED_KEYWORDS.get(name) in valid
            else name
            for name in sorted(unknown)
        ]
        raise ValueError(
            f"animate_scanpath() does not support: {', '.join(named)}. "
            "figure_options('animation') lists the options it takes."
        )
    styles = [
        ("style_a", overrides.get("style_a")),
        ("style_b", overrides.get("style_b")),
        *(
            (f"extra_scanpaths[{position}].style", style)
            for position, style in enumerate(styles_extra)
        ),
    ]
    for side, style in styles:
        if isinstance(style, dict) and style.get("saccade_types") is not None:
            raise ValueError(
                f"{side}['saccade_types'] filters a comparison figure's "
                "saccades; the co-animation has no saccade-class filter. Drop "
                "it, or draw the pair with compare_scanpaths."
            )
    named = {k: v for k, v in overrides.items() if k in explicit}
    # Same defaults as the static figure for every option both builders share, so
    # `plot_scanpath` and `animate_scanpath` don't render the same trial
    # differently (the app feeds both from one settings dict).
    return {**animation_defaults(), **overrides}, named


@dataclass(frozen=True, eq=False)
class _ReplayA:
    """Scanpath A of `animate_scanpath`: its trial's frames on the selected
    screen and in its window, the whole reading's fixation range, the extent
    its screen is read off, and that screen, which every co-animated reading
    is held to."""

    pid: str
    tid: str
    selected_screen: str | None
    words: pd.DataFrame
    fixations: pd.DataFrame
    samples: pd.DataFrame | None
    window: tuple[int, int] | None
    full_range: tuple[int, int] | None
    extent: pd.DataFrame
    screen_a: _ScreenA


@dataclass(frozen=True)
class _ReplayRequestA:
    """The scanpath A ``animate_scanpath`` was asked to replay: its
    ``participant``, ``trial`` and ``screen``, its ``fixation_index_range``, and
    the ``setup`` / ``canvas_size`` that state its screen."""

    participant: str | None
    trial: str | None
    screen: str | None
    window: tuple[int, int] | None
    setup: SetupSnapshot | None
    canvas_size: tuple[int, int] | None


def _select_replay_a(
    request: _ReplayRequestA,
    tables: tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame | None],
    *,
    named: dict[str, Any],
    positions_needed: bool,
) -> _ReplayA:
    """A's reading for `animate_scanpath`, looked up in its whole ``(words,
    fixations, raw_gaze)``: the options the caller ``named`` checked against
    it, cut to its window, and its screen."""
    words, fixations, raw_gaze = tables
    setup, canvas_size = request.setup, request.canvas_size
    trial_words, trial_fixations, pid, tid, selected_screen = select_part(
        words,
        fixations,
        request.participant,
        request.trial,
        request.screen,
        raw_gaze=raw_gaze,
        positions_needed=positions_needed,
    )
    trial_samples = _compare_raw_gaze(raw_gaze, pid, tid, selected_screen)
    _check_column_options(named, words=trial_words, fixations=trial_fixations)
    dataset_canvas = canvas_size if isinstance(canvas_size, DatasetCanvas) else None
    if isinstance(canvas_size, DatasetCanvas):
        canvas_size = canvas_size.for_screen(
            selected_screen, trial_words, trial_fixations, trial_samples
        )
    full_fix_range = fixation_range(trial_fixations)
    window = _requested_window(request.window)
    trial_fixations = _apply_fixation_index_range(trial_fixations, window, pid, tid)
    trial_samples = _samples_in_window(
        trial_samples, trial_fixations, window, full_fix_range
    )
    # A's screen: a stated `setup`, else `canvas_size`, else read off the data —
    # the order `compare_scanpaths` resolves it in, and what the screen gate
    # reads.
    #
    # Only a reading with fixations has its samples windowed, which can leave
    # `None`; a reading without fixations still holds its samples frame.
    extent = (
        trial_fixations
        if not trial_fixations.empty or trial_samples is None
        else trial_samples
    )
    return _ReplayA(
        pid=pid,
        tid=tid,
        selected_screen=selected_screen,
        words=trial_words,
        fixations=trial_fixations,
        samples=trial_samples,
        window=window,
        full_range=full_fix_range,
        extent=extent,
        screen_a=_ScreenA(
            setup=_compare_setup(setup, canvas_size, trial_words, extent, side="setup"),
            known=setup is not None or canvas_size is not None,
            inferred=setup is None and canvas_size is None,
            dataset_canvas=dataset_canvas,
        ),
    )


def _samples_in_window(
    samples: pd.DataFrame | None,
    fixations: pd.DataFrame,
    window: tuple[int, int] | None,
    full_range: tuple[int, int] | None,
) -> pd.DataFrame | None:
    """A reading's samples cut to its windowed ``fixations``, when its window
    is narrower than the whole reading's ``full_range``."""
    if window is None or full_range is None or tuple(window) == full_range:
        return samples
    return samples_in_fixation_window(samples, fixations)


@dataclass(frozen=True, eq=False)
class _ReplayRequestB:
    """The scanpath B ``animate_scanpath`` was asked to co-animate: its
    ``trial_b``, ``words_b`` / ``fixations_b`` / ``raw_gaze_b``, ``screen_b``,
    ``dataset_b``, ``setup_b`` and ``fixation_index_range_b``."""

    trial: tuple[str, str] | None
    words: pd.DataFrame | None
    fixations: pd.DataFrame | None
    raw_gaze: pd.DataFrame | None
    screen: str | None
    dataset: str | None
    setup: SetupSnapshot | None
    window: ComparisonWindow | None

    @property
    def frames_given(self) -> bool:
        """Whether B came with frames of its own."""
        return any(f is not None for f in (self.words, self.fixations, self.raw_gaze))

    @property
    def second_dataset(self) -> bool:
        """Whether B is named as another dataset's, by its name or its screen."""
        return self.dataset is not None or self.setup is not None

    @property
    def wanted(self) -> bool:
        """Whether there is a scanpath B at all."""
        return self.trial is not None or self.frames_given


@dataclass(frozen=True, eq=False)
class _ReplayB:
    """Scanpath B of a co-animation, cut to one reading, screen and window,
    with the whole reading's fixation range; ``None`` frames when there is no
    B to replay."""

    words: pd.DataFrame | None
    fixations: pd.DataFrame | None
    samples: pd.DataFrame | None
    window: tuple[int, int] | None
    full_range: tuple[int, int] | None

    def qualified(self, dataset: str) -> Self:
        """B with its participant IDs prefixed by its ``dataset``'s name."""
        from .dataio.readings import qualify_for_compare

        words, fixations = (
            None if frame is None else qualify_for_compare(frame, dataset)
            for frame in (self.words, self.fixations)
        )
        return replace(self, words=words, fixations=fixations)


def _select_replay_b(
    request: _ReplayRequestB,
    reading_a: _ReplayA,
    tables_a: tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame | None],
) -> _ReplayB:
    """B's reading for `animate_scanpath`: looked up in its own frames, else
    in A's whole ``tables_a``, held to A's screen, and cut to its window."""
    if request.second_dataset and not request.frames_given:
        raise ValueError(
            "dataset_b / setup_b describe scanpath B's own dataset, but neither "
            "words_b nor fixations_b nor raw_gaze_b was passed. Pass B's frames too."
        )
    if (
        request.screen is not None
        and request.trial is None
        and not request.frames_given
    ):
        raise ValueError(
            "screen_b= picks scanpath B's screen, but there is no scanpath B."
        )
    words, fixations, raw_gaze = tables_a
    other_data = request.second_dataset or request.raw_gaze is not None
    b_samples = request.raw_gaze if other_data else raw_gaze
    words_b, fixations_b, samples_b = _second_reading(
        None if other_data else words,
        None if other_data else fixations,
        request.words,
        request.fixations,
        request.trial,
        screen_b=request.screen,
        raw_gaze=b_samples if request.wanted else None,
    )
    extent_b = (
        fixations_b if fixations_b is not None and not fixations_b.empty else samples_b
    )
    if extent_b is not None and not extent_b.empty:
        _check_replay_b_screen(
            request, reading_a, (words_b, fixations_b, samples_b), extent_b
        )
    full_range = fixation_range(fixations_b)
    requested = comparison_window(request.window) if fixations_b is not None else None
    window = None if requested == "all" else requested
    if window is not None and fixations_b is not None:
        pid_b, tid_b = (str(v) for v in (request.trial or ("B", "B")))
        fixations_b = _apply_fixation_index_range(fixations_b, window, pid_b, tid_b)
        samples_b = _samples_in_window(samples_b, fixations_b, window, full_range)
    return _ReplayB(words_b, fixations_b, samples_b, window, full_range)


def _check_replay_b_screen(
    request: _ReplayRequestB,
    reading_a: _ReplayA,
    frames_b: tuple[pd.DataFrame | None, pd.DataFrame | None, pd.DataFrame | None],
    extent_b: pd.DataFrame,
) -> None:
    """Refuse a co-animated B on another screen than A's: another dataset's
    held to the overlay gate, A's own only when both screens are known and
    differ. ``frames_b`` is B's words, fixations and samples, ``extent_b`` what
    its screen is read off."""
    screen_a = reading_a.screen_a
    words_b, fixations_b, samples_b = frames_b
    if request.second_dataset:
        _refuse_co_animation_across_screens(
            screen_a.setup,
            request.setup,
            (words_b, extent_b),
            a_inferred=screen_a.inferred,
        )
        return
    # One dataset, two screen sizes it knows of: refused as the app and
    # `compare_scanpaths`' overlay refuse them.
    setup_b = request.setup
    if screen_a.dataset_canvas is not None and setup_b is None:
        b_size = (
            screen_canvas_size(words_b)
            or screen_canvas_size(fixations_b)
            or screen_canvas_size(samples_b)
            or screen_a.dataset_canvas
        )
        setup_b = SetupSnapshot.from_canvas(b_size)
    same_b = _same_dataset_setup_b(
        screen_a.setup,
        setup_b,
        a_known=screen_a.known,
        words_a=reading_a.words,
        fixations_a=reading_a.extent,
        words_b=words_b,
        fixations_b=extent_b,
    )
    if same_b is not None:
        _refuse_co_animation_across_screens(
            screen_a.setup, same_b, (words_b, extent_b), a_inferred=False
        )


def _check_replay_content(
    reading_a: _ReplayA,
    reading_b: _ReplayB,
    *,
    timed: tuple[pd.DataFrame | None, pd.DataFrame | None],
    wants_b: bool,
    show_events: bool,
) -> _ReplayB:
    """Refuse a replay with nothing to draw, and leave out a B with nothing to
    replay, with a warning. ``timed`` is A's and B's timestamped samples."""
    timed_a, timed_b = timed
    if reading_a.fixations.empty and timed_a is None:
        where = (
            f"Screen {reading_a.selected_screen!r} of trial {reading_a.tid!r} "
            f"(participant {reading_a.pid!r})"
            if reading_a.selected_screen is not None
            else f"participant={reading_a.pid!r}, trial={reading_a.tid!r}"
        )
        raise _EmptyReplayError(
            f"{where} has no fixations to replay. "
            "Enable raw gaze with recorded timestamps and screen positions."
        )
    if (
        wants_b
        and (reading_b.fixations is None or reading_b.fixations.empty)
        and timed_b is None
    ):
        # As the app does: a B with nothing to replay leaves A's replay alone,
        # with a warning rather than an error, so a batch over pairs runs on.
        warnings.warn(
            "Scanpath B has no fixations or visible timed samples here, so only "
            "scanpath A is replayed. Pass raw_gaze with recorded timestamps and "
            "screen positions to replay B's samples.",
            stacklevel=3,
        )
        reading_b = replace(reading_b, words=None, fixations=None, samples=None)
    if not show_events and timed_a is None and timed_b is None:
        raise ValueError(
            "show_fixations=False and show_saccades=False leave nothing to replay without timestamped raw gaze."
        )
    return reading_b


def _render_replay_labels(
    options: dict[str, Any],
    readings: tuple[_ReplayA, _ReplayB],
    trial_b: tuple[str, str],
    *,
    screens: tuple[str | None, str | None],
    dataset_b: str | None,
) -> None:
    """Fill in a saved `ReplayLabel` (``label_a`` / ``label_b``) for the
    reading it labels as drawn: its ids, frames, requested screen and
    window."""
    from .figures.saved_view import ReplayLabel

    reading_a, reading_b = readings
    for key, ids, tables, page, window in (
        (
            "label_a",
            (reading_a.pid, reading_a.tid),
            (reading_a.words, reading_a.fixations),
            screens[0],
            reading_a.window,
        ),
        (
            "label_b",
            trial_b,
            (reading_b.words, reading_b.fixations),
            screens[1],
            reading_b.window,
        ),
    ):
        label = options.get(key)
        if isinstance(label, ReplayLabel):
            options[key] = label.render(
                ids,
                tables,
                screen=page,
                window=window,
                dataset=(dataset_b if key == "label_b" else None) or label.dataset,
            )


def _check_replay_rules(
    sides: Iterable[tuple[pd.DataFrame | None, Mapping[str, Any] | None]],
) -> None:
    """Hold each later scanpath's own fixation rules, given with its
    fixations, to `_check_annotated_rules`. One that draws under A's rules
    may lack the columns: another dataset's annotations are not read."""
    for fixations, flags in sides:
        if fixations is not None:
            _check_annotated_rules(flags, fixations)


def _replay_illustration_reasons(
    settings: dict[str, Any],
    label_mode: str,
    readings: tuple[_ReplayA, _ReplayB],
    *,
    extra_readings: Sequence[tuple[CompareScanpath, _ExtraReplay]],
    frames: Sequence[pd.DataFrame | None],
) -> list[str]:
    """The co-animation's Illustration label reasons under ``label_mode``:
    each reading's flags and window against its whole range, and whether any
    of ``frames`` is made up."""
    from .analysis.illustration import illustration_reasons, resolve_label_reasons

    reading_a, reading_b = readings
    reasons = illustration_reasons(
        settings,
        synthetic=is_authored(*frames),
        # The replay draws neither the snap nor the arcs.
        static=False,
        fixation_index_range=reading_a.window,
        full_fixation_range=reading_a.full_range,
        # B's own flags and window, when it co-animates.
        fixation_flags_b=settings.get("fixation_flags_b")
        if reading_b.fixations is not None
        else None,
        fixation_index_range_b=reading_b.window,
        full_fixation_range_b=reading_b.full_range,
        extra_filters=[
            (extra.fixation_flags, reading.window, reading.full_range)
            for extra, reading in extra_readings
        ],
    )
    return resolve_label_reasons(label_mode, reasons)


def _second_reading(
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    words_b: pd.DataFrame | None,
    fixations_b: pd.DataFrame | None,
    trial_b: tuple[str, str] | None,
    *,
    screen_b: str | None = None,
    raw_gaze: pd.DataFrame | None = None,
    screen_param: str = "screen_b",
) -> tuple[pd.DataFrame | None, pd.DataFrame | None, pd.DataFrame | None]:
    """Scanpath B's frames for a co-animation, cut to one reading, or C's or
    D's, whose screen parameter the messages name by ``screen_param``.

    The animation builder draws every row it is handed, so frames passed the
    way `compare_scanpaths` takes them — B's whole corpus — drew every fixation
    in it. ``trial_b`` picks the reading, in B's own frames when given and A's
    otherwise, as `compare_scanpaths` does; without it B's frames must hold one
    trial, since guessing among several would draw somebody else's reading.
    A multipart B keeps one screen, never all of them — each is its own
    coordinate space: ``screen_b``, else its first, as A without ``screen=``
    and the app's B navigator start.
    """
    if trial_b is None:
        supplied = [
            (label, frame)
            for label, frame in (
                ("fixations_b", fixations_b),
                ("words_b", words_b),
                ("raw_gaze_b", raw_gaze),
            )
            if frame is not None and not frame.empty
        ]
        if not supplied:
            return words_b, fixations_b, None
        label, source = supplied[0]
        pairs = require_normalized(source, label)[
            ["participant_id", "trial_id"]
        ].drop_duplicates()
        if len(pairs) > 1:
            raise ValueError(
                f"{label} holds {len(pairs)} trials, so the second scanpath is "
                "ambiguous. Pass trial_b=(participant, trial) to pick one — "
                "compare_scanpaths takes it the same way."
            )
        pid_b, tid_b = (str(value) for value in pairs.iloc[0])
    else:
        words_b = words if words_b is None else words_b
        fixations_b = fixations if fixations_b is None else fixations_b
        # B is looked up as `compare_scanpaths` looks it up: an id B's frames
        # do not have is refused by name; a reading they have without
        # fixations is B's, and the caller decides what to draw of it.
        pid_b, tid_b = resolve_trial(
            words_b,
            fixations_b,
            str(trial_b[0]),
            str(trial_b[1]),
            raw_gaze=raw_gaze,
        )

    def one_reading(frame: pd.DataFrame | None, label: str) -> pd.DataFrame | None:
        # `extract_part` masks afresh, as `caller_frames.select_trial` slices A. Not
        # `readings.extract_trial`: it hashes the caller's whole table to check
        # its position index, which one reading does not repay.
        if frame is None or frame.empty:
            return frame
        return extract_part(require_normalized(frame, label), pid_b, tid_b)

    trial_words_b = one_reading(words_b, "words_b")
    trial_fix_b = one_reading(fixations_b, "fixations_b")
    if trial_fix_b is not None:
        trial_fix_b = _data.with_onset_provenance(trial_fix_b)
    samples_b = _compare_raw_gaze(raw_gaze, pid_b, tid_b, None)
    catalog = part_catalog(trial_words_b, trial_fix_b, samples_b)
    if catalog.empty:
        if screen_b is not None:
            raise ValueError(
                f"{screen_param}= was supplied for a single-screen trial "
                f"(participant={pid_b!r}, trial={tid_b!r})."
            )
    else:
        available = catalog[SCREEN_ID].astype(str).tolist()
        if screen_b is not None and str(screen_b) not in available:
            raise ValueError(
                f"Unknown {screen_param}={str(screen_b)!r} for participant={pid_b!r}, "
                f"trial={tid_b!r}. "
                f"Available: {', '.join(repr(value) for value in available)}."
            )
        screen_b = str(screen_b) if screen_b is not None else available[0]
        trial_words_b, trial_fix_b = (
            None if frame is None else screen_rows(frame, screen_b)
            for frame in (trial_words_b, trial_fix_b)
        )
    return trial_words_b, trial_fix_b, screen_rows(samples_b, screen_b)


def _inferred_screen_hint(
    *,
    a_inferred: bool,
    b_inferred: bool,
    side: str = "B",
    setup_param: str = "setup_b",
) -> str:
    """How to state a screen that a refusal only read off the data.

    `setups_comparable` says the readings were *recorded* on different screens,
    but a screen nobody stated is the extent of that trial's data, which rarely
    spans the whole display — so the refusal names the parameter that states it.
    """
    if a_inferred and b_inferred:
        return (
            " Neither screen was stated, so both were read off the data, which "
            "rarely spans the whole screen; if they were shown on one, pass it as "
            f"setup= and {setup_param}=."
        )
    if a_inferred:
        return (
            " A's screen was read off its data, which rarely spans the whole "
            "screen; if both were shown on one, pass A's as setup= or canvas_size=."
        )
    if b_inferred:
        return (
            f" {side}'s screen was read off its data, which rarely spans the whole "
            f"screen; if both were shown on one, pass {side}'s as {setup_param}=."
        )
    return ""


def _same_dataset_setup_b(
    setup_a: SetupSnapshot,
    setup_b: SetupSnapshot | None,
    *,
    a_known: bool,
    words_a: pd.DataFrame | None,
    fixations_a: pd.DataFrame | None,
    words_b: pd.DataFrame | None,
    fixations_b: pd.DataFrame | None,
) -> SetupSnapshot | None:
    """B's screen when it is known to differ from A's, within one dataset.

    One dataset can hold screens of different sizes, so a same-dataset pair is
    gated too — but only on screens either side actually *knows*: a stated
    setup, or the selected screen's own canvas columns. Two data extents say
    nothing (two readings of one screen rarely span the same area). Returns
    B's snapshot when both are known and the canvases differ — the pair an
    overlay or co-animation must refuse — else ``None``. ``a_known`` is whether
    the caller stated A's screen.
    """
    a_known = (
        a_known
        or screen_canvas_size(words_a) is not None
        or screen_canvas_size(fixations_a) is not None
    )
    if setup_b is not None:
        resolved = setup_b
    elif own_b := screen_canvas_size(words_b) or screen_canvas_size(fixations_b):
        resolved = replace(
            setup_a, canvas_width=int(own_b[0]), canvas_height=int(own_b[1])
        )
    else:
        return None
    if not a_known or resolved.canvas == setup_a.canvas:
        return None
    return resolved


def _refuse_co_animation_across_screens(
    setup_a: SetupSnapshot,
    setup_b: SetupSnapshot | None,
    frames_b: tuple[pd.DataFrame | None, pd.DataFrame],
    *,
    a_inferred: bool,
    side: str = "B",
) -> None:
    """Refuse a co-animation of two datasets shown on different screens.

    A co-animation draws both readings on one clock in A's coordinates, which
    makes it an overlay, so it is held to `compare_scanpaths`'s overlay gate: the
    same `setups_comparable` predicate and the same error, with B's screen read
    off its data (``frames_b``: its words and fixations) when the caller did not
    state it. ``side`` is the reading's letter, C or D for a later one.
    """
    from .dataio.experimental_setup import IncomparableScreensError, setups_comparable

    words_b, fixations_b = frames_b
    setup_param = _reading_params(
        side, None if side == "B" else COMPARE_SIDE_LETTERS.index(side) - 2
    )["setup"]
    resolved_b = _compare_setup(
        setup_b,
        None,
        words_b if words_b is not None else pd.DataFrame(),
        fixations_b,
        side=setup_param,
    )
    comparable, note = setups_comparable(setup_a, resolved_b)
    if not comparable:
        hint = _inferred_screen_hint(
            a_inferred=a_inferred,
            b_inferred=setup_b is None,
            side=side,
            setup_param=setup_param,
        )
        raise IncomparableScreensError(
            f"{note} A co-animation replays both trials on one clock in one "
            "coordinate space, so none was drawn; compare them with "
            "compare_scanpaths(layout='side_by_side') (or 'stacked'), each drawn "
            f"to its own screen.{hint}",
            reason=note,
        )
    if note:
        # As in `compare_scanpaths`: matching canvases, but at least one screen
        # was never recorded — drawn, with the caveat where a script can see it.
        logging.getLogger(__name__).warning("animate_scanpath: %s", note)


@dataclass(frozen=True)
class _ExtraReplay:
    """Scanpath C's or D's frames for a co-animation, cut to one reading and
    window, with the window and the whole reading's fixation range the
    Illustration label compares."""

    words: pd.DataFrame | None
    fixations: pd.DataFrame
    window: tuple[int, int] | None
    full_range: tuple[int, int] | None
    position: int


def _co_animated_extras(
    extras: Sequence[CompareScanpath],
    frames_a: tuple[pd.DataFrame | None, pd.DataFrame | None],
    screen_a: _ScreenA,
    reading_a: tuple[pd.DataFrame | None, pd.DataFrame],
) -> list[tuple[CompareScanpath, _ExtraReplay]]:
    """Scanpaths C and D for `animate_scanpath`, each looked up and checked as
    B is: in its own frames when it has them, else A's (``frames_a``), and held
    to A's screen when another dataset's. ``reading_a`` is A's trial words and
    the extent its screen was read off. One without fixations is left out of
    the replay with a warning, since C's and D's samples are not replayed."""
    readings = []
    for position, extra in enumerate(extras):
        letter = COMPARE_SIDE_LETTERS[position + 2]
        params = _reading_params(letter, position)
        own = (
            _cn.to_canonical_frame(extra.words),
            _cn.to_canonical_frame(extra.fixations),
        )
        # Its samples alone make it another dataset's, as in
        # `compare_scanpaths`; the replay draws no samples of C's or D's.
        other = any(frame is not None for frame in (*own, extra.raw_gaze))
        if other and all(frame is None for frame in own):
            warnings.warn(
                f"Scanpath {letter} has only samples, which the replay does not "
                "draw for C or D, so it is left out of the replay.",
                stacklevel=3,
            )
            continue
        words_x, fixations_x, _samples = _second_reading(
            *((None, None) if other else frames_a),
            *own,
            _trial_pair(extra.trial, params["trial"]),
            screen_b=extra.screen,
            screen_param=params["screen"],
        )
        if fixations_x is None or fixations_x.empty:
            warnings.warn(
                f"Scanpath {letter} has no fixations here, so it is left out of "
                "the replay, which does not replay C's or D's samples.",
                stacklevel=3,
            )
            continue
        _check_extra_screen(extra, (words_x, fixations_x), screen_a, reading_a, letter)
        replay = _windowed_extra(extra, words_x, fixations_x, qualify=other)
        readings.append((extra, replace(replay, position=position)))
    return readings


def _check_extra_screen(
    extra: CompareScanpath,
    frames: tuple[pd.DataFrame | None, pd.DataFrame],
    screen_a: _ScreenA,
    reading_a: tuple[pd.DataFrame | None, pd.DataFrame],
    letter: str,
) -> None:
    """Refuse a co-animated C or D on another screen than A's, as B is
    refused: another dataset's whenever it names one, A's own only when both
    screens are known and differ."""
    words_x, fixations_x = frames
    other = extra.words is not None or extra.fixations is not None
    if other and (extra.dataset is not None or extra.setup is not None):
        _refuse_co_animation_across_screens(
            screen_a.setup,
            extra.setup,
            frames,
            a_inferred=screen_a.inferred,
            side=letter,
        )
        return
    setup = extra.setup
    if setup is None and screen_a.dataset_canvas is not None:
        # As B within one dataset: its own screen's canvas, else the
        # dataset's.
        setup = SetupSnapshot.from_canvas(
            (words_x is not None and screen_canvas_size(words_x))
            or screen_canvas_size(fixations_x)
            or screen_a.dataset_canvas
        )
    same = _same_dataset_setup_b(
        screen_a.setup,
        setup,
        a_known=screen_a.known,
        words_a=reading_a[0],
        fixations_a=reading_a[1],
        words_b=words_x,
        fixations_b=fixations_x,
    )
    if same is not None:
        _refuse_co_animation_across_screens(
            screen_a.setup, same, frames, a_inferred=False, side=letter
        )


def _windowed_extra(
    extra: CompareScanpath,
    words: pd.DataFrame | None,
    fixations: pd.DataFrame,
    *,
    qualify: bool,
) -> _ExtraReplay:
    """C's or D's reading cut to its own window, which A's never sets, and,
    when it is another dataset's (``qualify``), namespaced by that dataset's
    name when it gives one."""
    order = pd.to_numeric(
        fixations.get("order_in_trial", pd.Series(dtype=float)), errors="coerce"
    ).dropna()
    full_range = None if order.empty else (int(order.min()), int(order.max()))
    requested = comparison_window(extra.fixation_index_range)
    window = None if requested == "all" else requested
    if window is not None:
        pid, tid = (str(value) for value in extra.trial)
        fixations = _apply_fixation_index_range(fixations, window, pid, tid)
    if qualify and extra.dataset is not None:
        from .dataio.readings import qualify_for_compare

        fixations = qualify_for_compare(fixations, extra.dataset)
        if words is not None:
            words = qualify_for_compare(words, extra.dataset)
    return _ExtraReplay(words, fixations, window, full_range, position=0)


def render_trial_screens(
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    participant: str | None = None,
    trial: str | None = None,
    *,
    animate: bool = False,
    transition_mode: str = "instant",
    screens: Sequence[str] | None = None,
    **options: Any,  # noqa: ANN401 — figure options take values of many types
) -> dict[str, go.Figure]:
    """Render every screen of one multipart trial, each in its own coordinates.

    No saccade is ever drawn across a screen boundary.

    Args:
        words: The normalized words frame.
        fixations: The normalized fixations frame.
        participant: The participant ID.
        trial: The parent trial's ID.
        animate: Build replays with
            [`animate_scanpath`][scanpath_studio.api.animate_scanpath] instead of
            [`plot_scanpath`][scanpath_studio.api.plot_scanpath]'s figures.
        transition_mode: ``"instant"`` or ``"recorded"``. Each animated figure's
            ``layout.meta['transition_after_ms']`` records the delay before the next
            screen: zero for ``"instant"``, the observed parent-clock gap for
            ``"recorded"``.
        screens: Only these screen IDs (one may be given as a string), in the trial's
            order, as the app's **Export** → *Screens* does. ``None`` renders them all.
            Each figure's ``screen_index`` meta stays the screen's place in the trial.
        **options: Passed to [`plot_scanpath`][scanpath_studio.api.plot_scanpath] or
            [`animate_scanpath`][scanpath_studio.api.animate_scanpath].

    Returns:
        ``{screen_id: figure}`` in the trial's order, ready to save as per-screen files.
            A single-screen trial gives ``{"screen-1": figure}``. With
            ``animate=True``, a screen with no fixations to replay is left out,
            with a ``UserWarning`` naming it.

    Raises:
        ValueError: A screen ID the trial does not have, ``screens`` for a trial with
            no screens to choose from, a screen named in ``screens`` with no
            fixations to replay, or a replay of a trial no screen of which has any.
    """
    return _render_trial_screens(
        words,
        fixations,
        participant,
        trial,
        animate=animate,
        transition_mode=transition_mode,
        screens=screens,
        options=options,
    )


def _fixated_screens(fixations: pd.DataFrame | None, pid: str, tid: str) -> set[str]:
    """The screens of one reading that have at least one fixation."""
    frame = _cn.to_canonical_frame(fixations)
    if frame is None or frame.empty or SCREEN_ID not in frame:
        return set()
    own = (frame["participant_id"].astype(str) == str(pid)) & (
        frame["trial_id"].astype(str) == str(tid)
    )
    return set(frame.loc[own, SCREEN_ID].dropna().astype(str))


def _chosen_screens(
    screens: Sequence[str] | str | None, screen_ids: list[str], pid: str, tid: str
) -> set[str] | None:
    """The screens asked for, as IDs, or ``None`` for all; refuses one the
    trial does not have."""
    if screens is None:
        return None
    asked = [str(s) for s in ([screens] if isinstance(screens, str) else screens)]
    if missing := [s for s in asked if s not in screen_ids]:
        raise ValueError(
            f"Trial {tid!r} of participant {pid!r} has no screen "
            f"{', '.join(map(repr, missing))}; its screens are "
            f"{', '.join(screen_ids)}."
        )
    return set(asked)


def _leave_out_empty_replay(
    exc: ValueError, screen: str, *, replayable: bool, named: bool
) -> None:
    """Warn that a screen with nothing to replay is left out, or raise.

    A screen the recording missed loads with its word boxes and no fixations;
    its replay has nothing to play, so the trial's other screens are still
    drawn, and one asked for by name is refused. Any other failure is raised
    as it was."""
    if replayable or not isinstance(exc, _EmptyReplayError):
        raise exc
    if named:
        raise ValueError(f"{screen} has no fixations to replay.") from exc
    warnings.warn(
        f"{screen} has no fixations to replay; it was left out.",
        UserWarning,
        stacklevel=4,
    )


def _time_transition(previous: go.Figure, fig: go.Figure) -> None:
    """Record on ``previous`` how long the recording ran before ``fig``'s
    screen began, after its own last frame."""
    start = getattr(fig, "_scanpath_recording_start_ms", None)
    prev_meta = previous.layout.meta
    prev_start = getattr(previous, "_scanpath_recording_start_ms", None)
    times = prev_meta.get("scanpath_frame_times_ms")
    if start is not None and prev_start is not None and times:
        prev_meta["transition_after_ms"] = max(0.0, start - prev_start - times[-1])


def _render_trial_screens(
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    participant: str | None,
    trial: str | None,
    *,
    animate: bool,
    transition_mode: str,
    screens: Sequence[str] | None,
    options: dict[str, Any],
    screen_options: Callable[[str | None], dict[str, Any]] | None = None,
) -> dict[str, go.Figure]:
    if transition_mode not in {"instant", "recorded"}:
        raise ValueError("transition_mode must be 'instant' or 'recorded'.")
    raw_gaze = options.get("raw_gaze")
    pid, tid = resolve_trial(
        _cn.to_canonical_frame(words),
        _cn.to_canonical_frame(fixations),
        participant,
        trial,
        raw_gaze=_cn.to_canonical_frame(raw_gaze),
    )
    # Read here under the internal names; the renderers take the frames as
    # given and name their figures as they were named.
    catalog = _cn.to_canonical_frame(
        list_screens(words, fixations, pid, tid, raw_gaze=raw_gaze)
    )
    if catalog.empty:
        if screens is not None:
            raise ValueError(
                f"Trial {tid!r} of participant {pid!r} has no screens to choose from."
            )
        renderer = animate_scanpath if animate else plot_scanpath
        return {
            "screen-1": renderer(
                words,
                fixations,
                pid,
                tid,
                **(options | (screen_options(None) if screen_options else {})),
            )
        }

    screen_indices = dict(zip(catalog[SCREEN_ID].astype(str), catalog[SCREEN_INDEX]))
    screen_ids = list(screen_indices)
    chosen = _chosen_screens(screens, screen_ids, pid, tid)
    # The screens drawn, in the trial's order; a recorded transition runs to
    # the next one *drawn*, and the last drawn has none.
    drawn = [s for s in screen_ids if chosen is None or s in chosen]
    rendered: dict[str, go.Figure] = {}
    renderer = animate_scanpath if animate else plot_scanpath
    fixated = _fixated_screens(fixations, pid, tid) if animate else set()
    skipped = False
    previous = None
    for screen_id in drawn:
        try:
            fig = renderer(
                words,
                fixations,
                pid,
                tid,
                screen=screen_id,
                **(options | (screen_options(screen_id) if screen_options else {})),
            )
        except ValueError as exc:
            _leave_out_empty_replay(
                exc,
                f"Screen {screen_id!r} of trial {tid!r} (participant {pid!r})",
                replayable=not animate or screen_id in fixated,
                named=chosen is not None,
            )
            skipped = True
            continue
        existing_meta = fig.layout.meta if isinstance(fig.layout.meta, dict) else {}
        fig.update_layout(
            meta={
                **existing_meta,
                "participant_id": pid,
                "trial_id": tid,
                "screen_id": screen_id,
                "screen_index": int(screen_indices[screen_id]),
                "transition_mode": transition_mode,
                "transition_after_ms": 0.0,
            }
        )
        if animate and transition_mode == "recorded" and previous is not None:
            _time_transition(previous, fig)
        previous = fig
        rendered[screen_id] = fig
    if skipped and not rendered:
        raise ValueError(
            f"participant={pid!r}, trial={tid!r} has no fixations to replay "
            "on any screen."
        )
    return rendered


def _compare_setup(
    setup: SetupSnapshot | None,
    canvas_size: tuple[int, int] | None,
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    *,
    side: str,
) -> SetupSnapshot:
    """One side's `SetupSnapshot`, from an explicit one, a canvas, or the data.

    The provenance is the point, because the overlay gate reads it: a canvas the
    caller *stated* is ``MEASURED``, one inferred from the data extents is
    ``ESTIMATED``. Both count as knowing the screen; neither claims a physical
    display, which a comparison never uses.
    """
    if setup is not None:
        if not isinstance(setup, SetupSnapshot):
            raise TypeError(
                f"{side} must be an experimental_setup.SetupSnapshot, got "
                f"{type(setup).__name__}."
            )
        return setup
    provenance = Provenance.MEASURED
    if canvas_size is None:
        canvas_size = _recorded_screen(words, fixations)
    if canvas_size is None:
        provenance = Provenance.ESTIMATED
        canvas_size = screen_canvas_size(words) or screen_canvas_size(fixations)
        if canvas_size is None:
            canvas_size = _data.compute_canvas_size(words, fixations)
    return SetupSnapshot(
        canvas_width=int(canvas_size[0]),
        canvas_height=int(canvas_size[1]),
        screen_provenance=provenance,
    )


def compare_scanpaths(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    trial_a: tuple[str, str],
    trial_b: tuple[str, str],
    *,
    screen: str | None = None,
    screen_b: str | None = None,
    words_b: pd.DataFrame | None = None,
    fixations_b: pd.DataFrame | None = None,
    dataset_b: str = "Dataset B",
    raw_gaze: pd.DataFrame | None = None,
    raw_gaze_b: pd.DataFrame | None = None,
    layout: str = "overlay",
    compare_stimulus: str = "both",
    setup: SetupSnapshot | None = None,
    setup_b: SetupSnapshot | None = None,
    canvas_size: tuple[int, int] | None = None,
    labels: Sequence[str] | None = None,
    style_a: dict[str, Any] | None = None,
    style_b: dict[str, Any] | None = None,
    extra_scanpaths: Sequence[CompareScanpath | tuple[str, str]] = (),
    base_font_size: int = 16,
    font_family: str | None = None,
    fixation_index_range: tuple[int, int] | None = None,
    fixation_index_range_b: ComparisonWindow | None = None,
    drift_correction: str | None = None,
    title: str = "",
    caption: str = "",
    illustration_label: str = "auto",
    column_names: dict[str, Any] | None = None,
    **figure_overrides: Any,  # noqa: ANN401 — figure options take values of many types
) -> go.Figure:
    """Build a figure comparing two to four scanpaths: the app's **Compare** mode.

    **Multipart trials.** Each scanpath is one screen, never a whole multipart trial:
    every screen is its own coordinate space, so pooling them would draw saccades across
    page boundaries. ``list_screens()`` lists the screens.

    **A B without fixations.** B may be any reading ``list_trials`` lists: one only
    the words or the raw gaze has is drawn without a scanpath (its word boxes and
    samples), with a logged warning. Scanpath A needs fixations.

    **Two datasets.** ``words_b`` / ``fixations_b`` draw B from a *different* dataset.
    Two datasets can hold the same ``(participant_id, trial_id)``, so B's participant
    IDs are prefixed with ``dataset_b`` inside the merged frames. Without that, the
    figure could draw the wrong reading, or rows of both mixed into one. The frames you
    pass in are not modified; the prefix shows only inside the figure, in B's trace
    labels and in a ``participant_id`` hover field.

    **Numeric axes.** Set ``x_field`` and ``y_field`` to compare index, position,
    duration or other numeric fields on matching ranges: both readings in one
    panel for an overlay, or one panel each. ``reverse_x_axis`` /
    ``reverse_y_axis`` run either axis the other way. With ``show_saccades`` each
    reading's fixations are joined in reading order. Elapsed seconds start at
    each full reading's first recorded fixation onset.

    **The overlay gate.** An overlay with a screen-position axis (``x`` or ``y``)
    needs both readings on screens of the same size, or
    it raises ``ValueError`` (the app falls back to side by side). That holds across
    datasets, and within one when the two screens carry different ``canvas_width`` /
    ``canvas_height`` or ``setup_b`` states another screen. Pass
    ``layout="side_by_side"`` or ``"stacked"`` to compare readings from different
    screens; each panel is then drawn to its own. Nothing is rescaled.

    **Per-scanpath style.** ``style_a`` / ``style_b`` restyle one scanpath with these
    keys:

    | Key | What it sets | Left out |
    | --- | --- | --- |
    | ``fixation_color`` | Fixation markers and index numbers | The scanpath's palette color |
    | ``saccade_color`` | Saccade lines | The scanpath's palette color |
    | ``marker_size_range`` | Smallest and largest fixation markers | The figure's ``marker_size_range`` |
    | ``fixation_opacity``, ``hollow_fixations`` | Its fixation markers | Its default |
    | ``saccade_style``, ``saccade_width`` | Its saccade lines | Its default |
    | ``word_box_color`` | The outline of that reading's word boxes | Its ``fixation_color`` |
    | ``word_box_fill_color`` | Their fill | ``word_box_fill_color`` |
    | ``word_box_line_opacity``, ``word_box_fill_opacity`` | Their outline's and fill's opacity, 0–1 (0 hides it) | ``word_box_line_opacity``, ``word_box_fill_opacity`` |
    | ``raw_gaze_color`` | That reading's raw-gaze samples | Its ``fixation_color`` |
    | ``heatmap_colorscale`` | That reading's word-box heatmap color scale, on the range both share; two different scales get a color bar each | ``heatmap_colorscale`` |
    | ``fixation_flags``, ``saccade_types`` | That scanpath's own filters, in place of the figure's | The figure's |

    For a replay of two scanpaths, see
    [`animate_scanpath`][scanpath_studio.api.animate_scanpath] for the supported styles.

    **More than two.** ``extra_scanpaths`` adds scanpaths C and D, each a
    [`CompareScanpath`][scanpath_studio.api.CompareScanpath] or a bare
    ``(participant, trial)`` pair from A's dataset. Each is read as B is: its own
    frames make it another dataset's, it may lack fixations, its style takes the keys
    above, and an overlay holds its screen to A's too. An overlay splits a word-box
    heatmap into one strip per reading; a split layout draws one panel each.

    Args:
        words: The words frame holding both trials, or A's when ``words_b`` is given.
        fixations: The fixations frame, likewise.
        trial_a: A's ``(participant, trial)``.
        trial_b: B's ``(participant, trial)``.
        screen: A's screen of a multipart trial. Left out, its first recorded screen, as
            in [`plot_scanpath`][scanpath_studio.api.plot_scanpath].
        screen_b: B's screen, looked up in B's own frames, so it may be a later page or
            another dataset's.
        words_b: B's words frame, to draw B from another dataset. A table of B's
            dataset that is not passed is empty, never A's.
        fixations_b: B's fixations frame, likewise.
        dataset_b: The name B's participant IDs are prefixed with.
        raw_gaze: Samples from [`load_raw_gaze`][scanpath_studio.api.load_raw_gaze],
            drawn under each reading's scanpath in its color. It serves both readings of
            one dataset; across datasets it is A's. Passing it turns the layer on;
            ``show_raw_gaze=False`` keeps it off.
        raw_gaze_b: B's samples, across datasets. Alone, they are B's whole
            dataset: a samples-only recording, drawn without a scanpath.
        layout: ``"overlay"``, ``"side_by_side"`` or ``"stacked"``, in any
            spelling the app's menu or a link takes (``"side-by-side"``,
            ``"Side by side"``).
        compare_stimulus: Whose word boxes and text an overlay draws: ``"both"``
            (every reading's), or one reading's letter, ``"a"`` to ``"d"``. Two
            datasets' boxes coincide only when the text is identical. Split layouts
            ignore it, since each panel draws its own.
        setup: A's `experimental_setup.SetupSnapshot`, the screen the overlay gate
            reads.
        setup_b: B's.
        canvas_size: A's monitor size, when you only have a resolution. Left out with
            ``setup``, the canvas is read off the data.
        labels: The trace labels, one per scanpath, when not the composed defaults.
        style_a: A's style, with the keys above.
        style_b: B's style.
        extra_scanpaths: Scanpaths C and D (at most two), each a
            [`CompareScanpath`][scanpath_studio.api.CompareScanpath] or a
            ``(participant, trial)`` pair in A's frames.
        base_font_size: The base font size in px.
        font_family: The font family. Left out, the font the data declares for
            its stimulus (OneStop's Lucida Sans Typewriter), else ``monospace``.
        fixation_index_range: ``(start, end)``: draw only that window of both scanpaths'
            fixations.
        fixation_index_range_b: B's own window, as the app's B slider sets it. Pass
            ``"all"`` to keep every fixation on B when A has a window.
        drift_correction: Experimental, as in
            [`plot_scanpath`][scanpath_studio.api.plot_scanpath].
        illustration_label: As in [`plot_scanpath`][scanpath_studio.api.plot_scanpath]. An authored reading on either side labels the comparison.
        title: As in [`plot_scanpath`][scanpath_studio.api.plot_scanpath].
        caption: As in [`plot_scanpath`][scanpath_studio.api.plot_scanpath].
        column_names: As in [`plot_scanpath`][scanpath_studio.api.plot_scanpath]. A's
            names, or ``column_names``, name the options and the figure's text; either
            dataset's frames may come under their own names.
        **figure_overrides: Any figure option a comparison takes
            (``figure_options("comparison")``). Some act per scanpath:

            - ``fixation_flags`` and ``saccade_types`` filter both scanpaths, unless a
              style gives one its own.
            - ``stimulus_image`` is A's page. A split layout draws B's panel over
              ``stimulus_image_b`` (with ``stimulus_image_size_b`` /
              ``stimulus_image_origin_b``), and over nothing without it, never A's,
              since sharing a dataset says nothing about sharing a page.
            - ``show_stimulus_image=True`` takes each reading's own page from its rows:
              a split layout draws A's and B's, each in its panel, and an overlay the
              page of the text it draws (B's for ``compare_stimulus="b"``, else A's). An
              image passed explicitly wins.

    Returns:
        The Plotly figure.

    Raises:
        ValueError: ``fixations`` is ``None``: a dataset recorded as raw gaze alone
            has no scanpath to compare.
        ValueError: An overlay of two different screens (see the overlay gate), or a
            ``screen`` / ``screen_b`` the trial does not have or that names a screen of
            a single-screen trial.
        TypeError: An unknown keyword. The message names the closest valid ones.
    """
    _check_canvas_size(canvas_size)
    # Any spelling the app, a link or `render --compare-layout` takes.
    resolved_layout = parse("layout", layout)
    _reject_unknown_options(
        figure_overrides,
        COMPARISON_FIGURE_PARAMS | {"palette"},
        "compare_scanpaths",
    )
    if fixations is None:
        raise ValueError(
            "compare_scanpaths compares two readings' fixations, and this dataset "
            "has none (one recorded as raw gaze alone). Scanpath Studio does not "
            "detect fixations from gaze samples; draw each reading's samples with "
            "plot_scanpath(..., raw_gaze=...)."
        )
    extras = _compare_scanpaths(extra_scanpaths, "A comparison draws")
    names, word_side, sample_side = _compare_call_names(
        column_names,
        fixations,
        words,
        raw_gaze if raw_gaze is not None else raw_gaze_b,
    )
    figure_overrides = _canonical_options(
        figure_overrides, names, words=word_side, raw_gaze=sample_side
    )
    fields = figure_overrides.get("x_field", "x"), figure_overrides.get("y_field", "y")
    canonical_words, _ = named_in(
        words, "words", optional=True, column_names=column_names
    )
    canonical_fixations, _ = named_in(fixations, "fixations", column_names=column_names)
    raw_gaze, _ = _named_samples(raw_gaze, column_names)
    first = _CompareReading(
        letter="A",
        trial=trial_a,
        params=_reading_params("A"),
        words=canonical_words,
        fixations=canonical_fixations,
        raw_gaze=raw_gaze,
        screen=screen,
        setup=setup,
        window=_requested_window(fixation_index_range),
    )
    # B and the extras read alike: their own frames make them another
    # dataset's, namespaced by its name; without them they are A's dataset's.
    later = [
        CompareScanpath(
            trial=trial_b,
            words=words_b,
            fixations=fixations_b,
            dataset=dataset_b,
            screen=screen_b,
            raw_gaze=raw_gaze_b,
            setup=setup_b,
            fixation_index_range=fixation_index_range_b,
        ),
        *extras,
    ]
    readings = [first] + [
        _later_reading(spec, COMPARE_SIDE_LETTERS[idx + 1], first)
        for idx, spec in enumerate(later)
    ]
    # One screen per reading, each resolved in its own frames — the same
    # contract as `plot_scanpath`'s `screen`. Extracting whole parent trials
    # would pool every page of a multipart reading into one scanpath, saccades
    # across pages and all.
    for reading in readings:
        _select_compare_reading(reading, fields)
    _check_compare_fixations(readings)
    # Any reading may carry the column (two corpora need not share them), so
    # it is looked for across all of them.
    _check_column_options(
        figure_overrides,
        words=pd.concat([r.trial_words for r in readings], ignore_index=True),
        fixations=pd.concat([r.trial_fix for r in readings], ignore_index=True),
    )
    styles = (style_a, style_b, *(extra.style for extra in extras))
    for reading, style in zip(readings, styles, strict=False):
        flags = (style or {}).get("fixation_flags")
        if isinstance(flags, Mapping):
            _check_annotated_rules(flags, reading.trial_fix)

    screen_a = _compare_screen_a(setup, canvas_size, first)
    first.resolved = screen_a.setup
    gate_overlay = resolved_layout == "overlay" and chart_axes.in_screen_pixels(fields)
    for reading in readings[1:]:
        gated = _resolve_later_screen(reading, first, screen_a)
        if gate_overlay and gated:
            _gate_compare_overlay(reading, screen_a)

    for reading in readings:
        _finish_compare_reading(
            reading, _requested_window(fixation_index_range), fields, drift_correction
        )
    labels = _with_extra_labels(readings, labels, extras)
    merged_words, merged_fix, merged_raw = _merged_compare_frames(readings)
    settings = _figure_kwargs(
        dict(figure_overrides, style_a=style_a, style_b=style_b), comparing=True
    )
    label_mode = _label_mode(illustration_label)
    reasons = settings.pop("illustration_reasons", None)
    if any(r.raw_gaze is not None for r in readings):
        settings.setdefault("show_raw_gaze", True)
    render_settings = FigureSettings.from_mapping(
        {k: v for k, v in settings.items() if k in COMPARISON_FIGURE_PARAMS},
        canvas_width=int(screen_a.setup.canvas_width),
        canvas_height=int(screen_a.setup.canvas_height),
        base_font_size=int(base_font_size),
        font_family=_declared_font_family(canonical_words, font_family),
        layout=resolved_layout,
        compare_stimulus=_compare_stimulus(compare_stimulus, len(readings)),
        trial_labels=tuple(labels) if labels else None,
        column_labels=_column_labels(
            names,
            first.trial_words,
            first.trial_fix,
            words=word_side,
            raw_gaze=merged_raw,
            sample_names=sample_side,
        ),
        # Only the split layouts read these; an overlay that got here has
        # equal canvases anyway, so it is the same value either way.
        canvas_b=cast("SetupSnapshot", readings[1].resolved).canvas,
        canvases_extra=tuple(
            cast("SetupSnapshot", r.resolved).canvas for r in readings[2:]
        ),
        styles_extra=_extra_styles(extras, figure_overrides.get("palette")),
        # Every dataset's labels: a category wears one colour on each reading,
        # and the same one in every comparison of these frames.
        color_categories=category_vocabulary(
            settings.get("color_by"),
            canonical_fixations,
            *(r.fixations for r in readings[1:] if r.cross),
        ),
    )
    _check_samples_on_words(
        render_settings, [(r.trial_raw, r.trial_words) for r in readings]
    )
    if reasons is None:
        reasons = _compare_illustration_reasons(
            render_settings, label_mode, readings, drift_correction
        )
    fig = make_comparison_figure(
        merged_words,
        merged_fix,
        (first.figure_pid, first.tid),
        (readings[1].figure_pid, readings[1].tid),
        extra_trials=[(r.figure_pid, r.tid) for r in readings[2:]],
        settings=render_settings,
        raw_gaze=merged_raw,
    )
    annotate_figure(
        fig, title=title, caption=caption, **figure_text_style(render_settings)
    )
    add_illustration_label(fig, reasons, text=render_settings.illustration_text)
    return fig


def _compare_call_names(
    column_names: dict[str, Any] | None,
    fixations: pd.DataFrame,
    words: pd.DataFrame,
    raw_gaze: pd.DataFrame | None,
) -> tuple[ColumnNames | None, ColumnNames | None, ColumnNames | None]:
    """A comparison's column maps: the merged one, the words table's and the
    samples', from ``column_names`` or what A's frames carry."""
    # A's names name the figure's text and its options; every frame, A's or a
    # later reading's, is processed under the internal names.
    carried = {
        table: found[1]
        for table, frame in (
            ("fixations", fixations),
            ("words", words),
            ("raw_gaze", raw_gaze),
        )
        if (found := _cn.frame_names(frame)) is not None
    }
    return (
        call_names(column_names, **carried),
        _table_names(column_names, "words", carried.get("words")),
        _table_names(column_names, "raw_gaze", carried.get("raw_gaze")),
    )


def _check_compare_fixations(readings: Sequence[_CompareReading]) -> None:
    """Refuse a comparison whose scanpath A has no fixations, and log each
    later reading drawn without any."""
    first = readings[0]
    if first.trial_fix.empty:
        raise ValueError(
            f"No fixations for participant={first.pid!r}, trial={first.tid!r}: "
            "scanpath A needs fixations to compare. list_trials() also lists the "
            "trials only the words or the raw gaze has; draw one of those with "
            "plot_scanpath(), or pass it as trial_b."
        )
    for reading in readings[1:]:
        if reading.trial_fix.empty:
            # It is listed because its words or samples have it (`list_trials`),
            # so it is drawn without a scanpath, as the app draws it.
            logging.getLogger(__name__).warning(
                "compare_scanpaths: scanpath %s (participant=%r, trial=%r) has no "
                "fixations, so only its word boxes and samples are drawn.",
                reading.letter,
                reading.pid,
                reading.tid,
            )


def _compare_screen_a(
    setup: SetupSnapshot | None,
    canvas_size: tuple[int, int] | None,
    first: _CompareReading,
) -> _ScreenA:
    """Scanpath A's screen in a comparison: a stated ``setup``, else
    ``canvas_size`` (a dataset canvas yields to the selected screen's own),
    else read off A's trial."""
    dataset_canvas = canvas_size if isinstance(canvas_size, DatasetCanvas) else None
    if dataset_canvas is not None and first.selected is not None:
        canvas_size = first.own or canvas_size
    return _ScreenA(
        setup=_compare_setup(
            setup,
            canvas_size or first.own,
            first.trial_words,
            first.trial_fix,
            side="setup",
        ),
        known=setup is not None or canvas_size is not None or first.own is not None,
        inferred=setup is None and canvas_size is None,
        dataset_canvas=dataset_canvas,
    )


def _merged_compare_frames(
    readings: Sequence[_CompareReading],
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame | None]:
    """Keep each occurrence in its own slot for every layer."""
    from .dataio.readings import comparison_frame

    samples = [r.trial_raw for r in readings]
    return (
        comparison_frame(*(r.trial_words for r in readings)),
        comparison_frame(*(r.trial_fix for r in readings)),
        comparison_frame(*samples) if any(not f.empty for f in samples) else None,
    )


def _compare_illustration_reasons(
    settings: FigureSettings,
    label_mode: str,
    readings: Sequence[_CompareReading],
    drift_correction: str | None,
) -> list[str]:
    """Use each drawn path's own effective filter and actual fixation range."""
    from .analysis.illustration import illustration_reasons, resolve_label_reasons
    from .figures.plots import scanpath_styles

    styles = scanpath_styles(settings, len(readings))
    return resolve_label_reasons(
        label_mode,
        illustration_reasons(
            {"align_algorithm": drift_correction},
            static=False,
            extra_filters=[
                (
                    (style or {}).get("fixation_flags", settings.fixation_flags),
                    fixation_range(reading.trial_fix),
                    reading.full_range,
                )
                for reading, style in zip(readings, styles, strict=True)
                if not reading.trial_fix.empty
            ],
            synthetic=is_authored(
                *(
                    frame
                    for r in readings
                    for frame in (r.words, r.fixations, r.raw_gaze)
                )
            ),
        ),
    )


def _compare_scanpaths(
    extra_scanpaths: Sequence[CompareScanpath | tuple[str, str]], what: str
) -> list[CompareScanpath]:
    """``extra_scanpaths`` as `CompareScanpath` records, a bare pair read as a
    reading in A's frames. ``what`` opens the refusal of too many."""
    if len(extra_scanpaths) > MAX_COMPARE_SCANPATHS - 2:
        raise ValueError(
            f"{what} at most {MAX_COMPARE_SCANPATHS} scanpaths, so "
            f"extra_scanpaths takes at most {MAX_COMPARE_SCANPATHS - 2}; got "
            f"{len(extra_scanpaths)}."
        )
    records = []
    for position, extra in enumerate(extra_scanpaths):
        if isinstance(extra, CompareScanpath):
            records.append(extra)
            continue
        if isinstance(extra, str) or not isinstance(extra, (tuple, list)):
            raise TypeError(
                f"extra_scanpaths[{position}] must be a CompareScanpath or a "
                f"(participant, trial) pair; got {extra!r}."
            )
        pid, tid = _trial_pair(extra, f"extra_scanpaths[{position}]")
        records.append(CompareScanpath(trial=(pid, tid)))
    return records


def _compare_stimulus(value: object, count: int) -> str:
    """``compare_stimulus`` read, refusing the letter of a scanpath past the
    ``count`` drawn."""
    parsed = str(parse("compare_stimulus", value))
    if parsed != "both" and COMPARE_SIDE_LETTERS.index(parsed.upper()) >= count:
        raise ValueError(
            f"compare_stimulus={value!r} names scanpath {parsed.upper()}, but "
            f"only {count} scanpaths are drawn."
        )
    return parsed


def _extra_styles(
    extras: Sequence[CompareScanpath], palette: object
) -> tuple[dict[str, object] | None, ...]:
    """C's and D's styles read as ``style_b`` is (`figure_fields.parse_all`),
    each under its ``palette``'s colours for its letter, which the style's
    own keys override."""
    styles = parse_all({"styles_extra": tuple(extra.style for extra in extras)})[
        "styles_extra"
    ]
    parsed = list(cast("Sequence[dict[str, object] | None]", styles))
    if palette is None:
        return tuple(parsed)
    name = resolve_palette(palette)
    return tuple(
        {**comparison_palette_style(name, position + 2), **(style or {})}
        for position, style in enumerate(parsed)
    )


def _trial_pair(pair: object, param: str) -> tuple[str, str]:
    """``pair`` as a ``(participant, trial)`` of strings, or a refusal naming
    ``param``."""
    if isinstance(pair, str) or not isinstance(pair, Iterable):
        values: tuple[object, ...] = ()
    else:
        values = tuple(pair)
    if len(values) != 2:
        raise ValueError(
            f"{param} must be a (participant, trial) pair, e.g. "
            f"('l37_273', 'l37_273_2_1_1_Ele'); got {pair!r}. "
            "list_trials(words, fixations) lists the pairs."
        )
    return str(values[0]), str(values[1])


def _reading_params(letter: str, position: int | None = None) -> dict[str, str]:
    """The keywords a reading's own values came in, for its error messages."""
    if letter == "A":
        return {"trial": "trial_a", "screen": "screen", "setup": "setup"}
    if position is None:
        return {
            key: f"{key}_b" if key != "trial" else "trial_b"
            for key in ("trial", "screen", "setup", "raw_gaze")
        }
    return {
        key: f"extra_scanpaths[{position}].{key}"
        for key in ("trial", "screen", "setup", "raw_gaze")
    }


@dataclass
class _CompareReading:
    """One reading of a comparison, as `compare_scanpaths` walks them, A first:
    what was asked for, then what was resolved for it."""

    letter: str
    trial: object
    params: dict[str, str]
    words: pd.DataFrame
    fixations: pd.DataFrame
    raw_gaze: pd.DataFrame | None = None
    cross: bool = False
    dataset: str | None = None
    screen: str | None = None
    setup: SetupSnapshot | None = None
    window: ComparisonWindow | None = None
    full_range: tuple[int, int] | None = None
    trial_words: pd.DataFrame = dc_field(default_factory=pd.DataFrame)
    trial_fix: pd.DataFrame = dc_field(default_factory=pd.DataFrame)
    trial_raw: pd.DataFrame = dc_field(default_factory=pd.DataFrame)
    pid: str = ""
    tid: str = ""
    selected: str | None = None
    own: tuple[int, int] | None = None
    resolved: SetupSnapshot | None = None
    figure_pid: str = ""


@dataclass(frozen=True)
class _ScreenA:
    """Scanpath A's screen, as every later reading of a comparison is held to
    it: resolved, whether the caller or its data knows it, whether it was only
    read off the data, and a dataset canvas a same-dataset reading falls back
    on."""

    setup: SetupSnapshot
    known: bool
    inferred: bool
    dataset_canvas: DatasetCanvas | None


def _later_reading(
    spec: CompareScanpath, letter: str, first: _CompareReading
) -> _CompareReading:
    """Reading ``letter`` (B, C, D) of a comparison, from its request."""
    position = None if letter == "B" else COMPARE_SIDE_LETTERS.index(letter) - 2
    params = _reading_params(letter, position)
    # Its samples alone are a dataset of their own, as in `animate_scanpath`.
    cross = any(
        frame is not None for frame in (spec.words, spec.fixations, spec.raw_gaze)
    )
    own_words = _cn.to_canonical_frame(spec.words)
    own_fixations = _cn.to_canonical_frame(spec.fixations)
    # A table its dataset does not have is empty, never A's: its ids are
    # another corpus' and would name A's rows.
    if not cross:
        words, fixations = first.words, first.fixations
    else:
        words = _data.empty_words_frame() if own_words is None else own_words
        fixations = (
            _data.empty_fixations_frame() if own_fixations is None else own_fixations
        )
    raw_gaze = spec.raw_gaze
    if raw_gaze is not None:
        raw_gaze = require_normalized(raw_gaze, params["raw_gaze"])
    elif not cross:
        raw_gaze = first.raw_gaze
    return _CompareReading(
        letter=letter,
        trial=spec.trial,
        params=params,
        words=words,
        fixations=fixations,
        raw_gaze=raw_gaze,
        cross=cross,
        dataset=spec.dataset or f"Dataset {letter}",
        screen=spec.screen,
        setup=spec.setup,
        window=spec.fixation_index_range,
    )


def _select_compare_reading(reading: _CompareReading, fields: tuple[str, str]) -> None:
    """Cut ``reading``'s frames to its trial and screen."""
    pid, tid = _trial_pair(reading.trial, reading.params["trial"])
    (
        reading.trial_words,
        reading.trial_fix,
        reading.pid,
        reading.tid,
        reading.selected,
    ) = select_part(
        reading.words,
        reading.fixations,
        pid,
        tid,
        reading.screen,
        raw_gaze=reading.raw_gaze,
        screen_param=reading.params["screen"],
        elapsed_axis=chart_axes.ELAPSED in fields,
        positions_needed=draws_positions(fields),
    )
    reading.trial_raw = _compare_raw_gaze(
        reading.raw_gaze, reading.pid, reading.tid, reading.selected
    )
    reading.own = (
        screen_canvas_size(reading.trial_words)
        or screen_canvas_size(reading.trial_fix)
        or screen_canvas_size(reading.trial_raw)
    )
    reading.figure_pid = reading.pid


def _resolve_later_screen(
    reading: _CompareReading, first: _CompareReading, screen_a: _ScreenA
) -> bool:
    """Resolve a later reading's screen into ``reading.resolved``, and say
    whether an overlay must check it against A's.

    Another dataset's reading always is. One of A's dataset is only when both
    screens are known and differ: two readings of one corpus can span
    different extents, and inferring a canvas from each would refuse pairs
    that shared a screen. Not refused, its split panel is drawn to its own
    screen's canvas, else A's known one, else its own data's extent."""
    own = reading.own
    if screen_a.dataset_canvas is not None and not reading.cross:
        own = own or screen_a.dataset_canvas
    resolved = _compare_setup(
        reading.setup,
        own,
        reading.trial_words,
        reading.trial_fix,
        side=reading.params["setup"],
    )
    reading.resolved = resolved
    if reading.cross:
        return True
    same = _same_dataset_setup_b(
        screen_a.setup,
        resolved if own is not None else reading.setup,
        a_known=screen_a.known,
        words_a=first.trial_words,
        fixations_a=first.trial_fix,
        words_b=reading.trial_words,
        fixations_b=reading.trial_fix,
    )
    if same is not None:
        reading.resolved = same
        return True
    if reading.setup is None:
        if own is None and screen_a.known:
            reading.resolved = screen_a.setup
        elif own is not None:
            reading.resolved = replace(
                screen_a.setup, canvas_width=int(own[0]), canvas_height=int(own[1])
            )
    return False


def _gate_compare_overlay(reading: _CompareReading, screen_a: _ScreenA) -> None:
    """Refuse an overlay of ``reading`` on a screen of another size than A's."""
    from .dataio.experimental_setup import IncomparableScreensError, setups_comparable

    comparable, note = setups_comparable(
        screen_a.setup, cast("SetupSnapshot", reading.resolved)
    )
    if not comparable:
        # The reason says why; this says what happened here and how to ask
        # for the split in Python. `render` rewords it in its flags.
        hint = (
            _inferred_screen_hint(
                a_inferred=screen_a.inferred,
                b_inferred=reading.setup is None,
                side=reading.letter,
                setup_param=reading.params["setup"],
            )
            if reading.cross
            else ""
        )
        raise IncomparableScreensError(
            f"{note} So no overlay was drawn; pass layout='side_by_side' (or "
            f"'stacked') to compare them in separate panels, each drawn to "
            f"its own screen.{hint}",
            reason=note,
        )
    if note:
        # The canvases match but at least one corpus never recorded a screen,
        # so the overlay is drawn with a caveat rather than refused. A script
        # has no caption to read it in, so it goes to the logger — loud enough
        # to appear in a pipeline's output, quiet enough not to be an error.
        logging.getLogger(__name__).warning("compare_scanpaths: %s", note)


def _finish_compare_reading(
    reading: _CompareReading,
    window_a: tuple[int, int] | None,
    fields: tuple[str, str],
    drift_correction: str | None,
) -> None:
    """Namespace, window, drift-correct and place ``reading``'s frames as the
    figure draws them."""
    from .dataio.readings import qualified_participant, qualify_for_compare

    if reading.cross:
        dataset = cast("str", reading.dataset)
        reading.trial_words, reading.trial_fix, reading.trial_raw = (
            qualify_for_compare(frame, dataset)
            for frame in (reading.trial_words, reading.trial_fix, reading.trial_raw)
        )
        reading.figure_pid = qualified_participant(dataset, reading.pid)
    requested = comparison_window(reading.window)
    if reading.letter == "A":
        window = window_a
    elif requested is not None:
        window = requested
    else:
        # B follows A's window, as the app's B slider starts on it; C and D
        # have no slider and keep every fixation, in the replay as here.
        window = window_a if reading.letter == "B" else "all"
    reading.full_range = fixation_range(reading.trial_fix)
    reading.trial_fix = _apply_fixation_index_range(
        reading.trial_fix,
        None if window == "all" else window,
        reading.pid,
        reading.tid,
    )
    if drift_correction and drift_correction.lower() != "off":
        # Same contract as plot_scanpath — raise, don't silently skip.
        if not drift_correction_enabled():
            raise ValueError(
                "drift_correction is experimental and off by default. Set "
                f"{EXPERIMENTAL_ENV_VAR}=1 to enable it, or pass "
                "drift_correction=None."
            )
        from .analysis.alignment import correct

        reading.trial_fix, _ = correct(
            reading.trial_fix, reading.trial_words, drift_correction
        )
    reading.trial_fix, samples = chart_axes.comparison_coordinates(
        reading.trial_fix, reading.trial_raw, fields
    )
    reading.trial_raw = pd.DataFrame() if samples is None else samples


def _with_extra_labels(
    readings: list[_CompareReading],
    labels: Sequence[str] | None,
    extras: Sequence[CompareScanpath],
) -> Sequence[str] | None:
    """``labels``, with each C or D it leaves out named by its own ``label``;
    a reading named by neither takes its default."""
    if not any(extra.label for extra in extras):
        return labels
    given = list(labels or ())
    names = [
        resolve_trial_display_name(r.figure_pid, r.tid, r.trial_words, None, idx)
        for idx, r in enumerate(readings)
    ]
    names[: len(given)] = given
    for position, extra in enumerate(extras, start=2):
        if extra.label and position >= len(given):
            names[position] = extra.label
    return names


def _compare_raw_gaze(
    raw_gaze: pd.DataFrame | None, pid: str, tid: str, screen: str | None
) -> pd.DataFrame:
    """One comparison reading's samples — its trial's, and its screen's when the
    reading is one screen of a multipart trial."""
    if raw_gaze is None or raw_gaze.empty:
        return pd.DataFrame()
    samples = _data.filter_raw_gaze(raw_gaze, [pid], [tid])
    return screen_rows(samples, screen)


def publication_figure(
    figures: go.Figure | Mapping[str, go.Figure],
    *,
    name: str = "Untitled figure",
    width_mm: float = 170,
    layout: str = "stack",
) -> dict[str, Any]:
    """Prepare one Plotly figure to edit and export.

    Use the returned recipe with save_publication or open its JSON in Prepare figure.
    The recipe includes the plotted data and embedded images.
    """
    from .figures.publication import project, source

    def kind(fig: go.Figure) -> str:
        meta = fig.layout.meta or {}
        if isinstance(meta, dict):
            if meta.get("scanpath_frame_times_ms"):
                return "replay"
            if "scanpath_panels" in meta:
                return "scanpath"
        for trace in fig.data:
            if tagged_trace_layer(trace) is not None:
                return "scanpath"
            if trace.meta is None and trace.name in ("words", "saccades", "Raw gaze"):
                return "scanpath"
        return "chart"

    if isinstance(figures, go.Figure):
        return project(
            [source(figures, name, kind=kind(figures))], name=name, width_mm=width_mm
        )
    return project(
        (source(fig, title, kind=kind(fig)) for title, fig in figures.items()),
        name=name,
        width_mm=width_mm,
        layout=layout,
    )


def save_publication(recipe: dict[str, Any], path: str | Path) -> Path:
    """Save an editable publication project or its physical-size SVG, PDF, PNG, TIFF or MP4."""
    from .figures.publication import save

    return save(recipe, path)


def save_panel_proof(fig: go.Figure, path: str | Path, *, width_mm: float) -> Path:
    """Save a split comparison as an SVG with its manuscript width in millimetres.

    Both readings must have matching screen dimensions. The panel order, letters,
    shared scales, legends and relative size of the stimulus come from `compare_scanpaths`.
    """
    from .figures.panel_proof import svg

    path = Path(path)
    if path.suffix.lower() != ".svg":
        raise ValueError("A manuscript panel proof writes an .svg file.")
    payload = svg(fig, width_mm)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write.write_bytes(path, payload)
    return path


def save_figure(
    fig: go.Figure,
    path: str | Path,
    *,
    scale: float | None = None,
    width: int | None = None,
    height: int | None = None,
    width_mm: float | None = None,
    width_in: float | None = None,
    dpi: int | None = None,
    proof_width_mm: float | None = None,
    compact_png: bool = False,
    frame_cap: int | None = None,
) -> Path:
    """Save a figure as HTML, PNG, SVG or PDF, or a replay as GIF or MP4.

    The file carries the citation of Scanpath Studio in its metadata — PNG text
    chunks, an SVG ``<metadata>`` element, the PDF's document properties, the
    HTML page's ``<head>``, the GIF's comment and the MP4's tags — so a figure
    found later on its own still says how to cite it
    ([`cite`][scanpath_studio.api.cite] prints it). Nothing is drawn.

    Args:
        fig: The figure.
        path: The file to write: ``.html`` (interactive), ``.png``, ``.svg`` or
            ``.pdf`` (static), or ``.gif`` or ``.mp4`` for a replay from
            [`animate_scanpath`][scanpath_studio.api.animate_scanpath]. All but
            HTML render through Kaleido; see the [export
            FAQ](faq.md#export-fails) for its setup.
            Use ``.publication.json`` for an editable recipe or ``.publication.html``
            for the offline figure editor.
        scale: The size of the file against the figure's own: 2 for a static image and
            1 (the on-screen size) for a GIF or MP4 unless given. Beside ``width`` or
            ``height`` it multiplies them, and is 1 unless given.
        width: The image width in px. The whole figure is enlarged or shrunk to it,
            text, markers and lines included: ``width=2560, height=1440`` draws a
            2560 x 1440 screen at its own size, if the figure has no title or
            caption around it. The height follows the figure's shape unless given.
            Ignored for ``.html``; a GIF or MP4 refuses it, keeping the replay's own
            size.
        height: The image height in px, likewise. A width and height of another shape
            than the figure's leave room around a scanpath, and stretch a chart's axes.
        width_mm: A PNG's print width in mm, as the app's Export → *Current figure* sets
            it: 180 mm at 600 dpi is a 4,252 px wide PNG, its height following the
            figure's aspect, with the dpi written into the file. It replaces ``width``,
            ``height`` and ``scale``, which are refused beside it.
        width_in: The same in inches.
        dpi: The resolution for ``width_mm`` / ``width_in``. Default 300.
        proof_width_mm: Total manuscript width of a split comparison SVG, as in
            [`save_panel_proof`][scanpath_studio.api.save_panel_proof].
        compact_png: Compress the PNG losslessly, as the app's Export bundle does
            under *Smaller PNG files*: the same pixels and metadata in a smaller file,
            for a little more time. Only for ``.png``.
        frame_cap: Render a GIF or MP4 from at most this many images, as the
            app's Export → Current figure *Frame cap* does; the clip lasts as long.

    Returns:
        The path written.
    """
    sizes = Sizes(
        scale=scale,
        width=width,
        height=height,
        width_mm=width_mm,
        width_in=width_in,
        dpi=dpi,
        proof_width_mm=proof_width_mm,
        compact_png=compact_png,
        frame_cap=frame_cap,
    )
    spec = figure_output(path, sizes)
    match spec:
        case Publication(width_mm=mm, dpi=recipe_dpi):
            recipe = publication_figure(
                fig, name=Path(path).name.rsplit(".", 2)[0], width_mm=mm
            )
            if recipe_dpi is not None:
                recipe["dpi"] = recipe_dpi
            return save_publication(recipe, path)
        case PanelProof(width_mm=mm):
            return save_panel_proof(fig, path, width_mm=mm)
        case Video() if not fig.frames:
            raise ValueError("A GIF or MP4 is a replay, and this figure has no frames.")
        case Video() if animation_clip_frame_ms(fig) is None:
            raise ValueError(
                "A GIF or MP4 keeps a replay's timing, and this figure carries "
                "none: build it with animate_scanpath."
            )
        case _:
            pass
    path = Path(path)
    if not path.parent.is_dir():
        raise FileNotFoundError(
            f"Can't write {path}: the folder {path.parent} does not exist."
        )
    # Keep the existing figure until rendering, print metadata and citation
    # stamping have all succeeded. A sibling stage stays on the same filesystem.
    with TemporaryDirectory(dir=path.parent, prefix=".scanpath-figure-") as stage:
        staged = Path(stage) / path.name
        _write_figure(fig, staged, spec)
        staged.replace(path)
    return path


def _write_figure(fig: go.Figure, staged: Path, spec: FigureOutput) -> None:
    """Write ``fig`` to ``staged`` as ``spec`` says, citation and all."""
    match spec:
        case Interactive():
            _write_html(fig, staged)
            stamp_file(staged)
        case Image(fmt=fmt, width=width, height=height, scale=scale):
            layout = _export.sized_layout(_layout_size(fig), width, height, scale)
            staged.write_bytes(_static_bytes(fig, fmt, *layout))
        case PrintImage(print_width=value, unit=unit, dpi=given):
            dpi = int(given or _export.DEFAULT_PRINT_DPI)
            size = _layout_size(fig)
            scale = _export.print_scale(size[0], value, unit, dpi)
            staged.write_bytes(_static_bytes(fig, "png", *size, scale))
            _export.set_png_dpi(staged, dpi)
            stamp_file(staged)
        case Video(fmt=fmt, scale=scale, frame_cap=cap):
            from .figures.animation_export import export_animation

            staged.write_bytes(
                export_animation(fig, fmt=fmt, scale=scale, max_frames=cap)
            )
        case Publication() | PanelProof():
            raise AssertionError("save_figure writes these itself")
        case _:
            assert_never(spec)
    if isinstance(spec, Image | PrintImage) and spec.compact:
        # Last, over the finished file: it keeps the dpi and the citation.
        from .figures.export_png import compact_png as compress

        staged.write_bytes(compress(staged.read_bytes()))


def _layout_size(fig: go.Figure) -> tuple[float, float]:
    """The size in px ``fig`` is laid out at."""
    return (
        float(fig.layout.width or pio.defaults.default_width),
        float(fig.layout.height or pio.defaults.default_height),
    )


def _static_bytes(
    fig: go.Figure, fmt: str, width: float, height: float, scale: float
) -> bytes:
    """``fig`` laid out at ``width`` x ``height`` px and rendered by Kaleido at
    ``scale``."""
    return _export.render_static_figure_bytes(
        fig, fmt=fmt, width=width, height=height, scale=scale
    )


def _write_html(fig: go.Figure, staged: Path) -> None:
    """Write ``fig`` as an HTML page.

    An animation replays on the wall-clock player, which also autoplays it at
    the configured speed when asked. Plotly's own `auto_play` stays off — it
    ignores the frame duration. The frames are written packed and rebuilt by
    the page's own script, so a long replay writes a fraction of the bytes.
    Static figures are written as they are."""
    page = replay_page(fig)
    if page is not None:
        figure_dict, script = page
        pio.write_html(
            figure_dict,
            str(staged),
            validate=False,
            auto_play=False,
            post_script=script,
            config={**PLOTLY_CONFIG},
        )
    elif fig.frames:
        fig.write_html(str(staged), auto_play=False, config={**PLOTLY_CONFIG})
    else:
        fig.write_html(str(staged), config={**PLOTLY_CONFIG})


def _publish_layers(directory: Path, staged: Path, files: list[str], fmt: str) -> None:
    """Commit a completed render and retire only this format's recorded layer files."""
    manifest = f".scanpath-layers-{fmt}.json"
    with file_lock(directory / ".scanpath-layers.lock"):
        previous = directory / manifest
        old = (
            json.loads(previous.read_text(encoding="utf-8"))
            if previous.is_file()
            else []
        )
        known = {f"{layer}.{fmt}" for layer in SCANPATH_LAYER_ORDER}
        if not isinstance(old, list) or not all(
            isinstance(name, str) and name in known for name in old
        ):
            raise ValueError(f"Cannot identify the files owned by {previous}.")
        (staged / manifest).write_text(
            json.dumps(files, indent=2) + "\n", encoding="utf-8"
        )
        backups = staged / "previous"
        backups.mkdir()
        installed = []
        try:
            for name in sorted(set(files) | set(old) | {manifest}):
                target = directory / name
                if target.is_dir():
                    raise IsADirectoryError(target)
                if target.exists() or target.is_symlink():
                    target.replace(backups / name)
            for name in [*files, manifest]:
                (staged / name).replace(directory / name)
                installed.append(name)
        except BaseException:
            for name in installed:
                (directory / name).unlink(missing_ok=True)
            for original in backups.iterdir():
                original.replace(directory / original.name)
            raise


def save_figure_layers(
    fig: go.Figure,
    directory: str | Path,
    *,
    fmt: str = "svg",
    scale: float | None = None,
    width: int | None = None,
    height: int | None = None,
    width_mm: float | None = None,
    width_in: float | None = None,
    dpi: int | None = None,
    compact_png: bool = False,
) -> dict[str, Path]:
    """Save a scanpath figure as one file per layer, for editing.

    Each *visible* layer (stimulus image, heatmap, word boxes, labels, raw gaze,
    saccades, fixations, frame) is the full figure with only that layer's elements, on
    a transparent background, at the same size and axis ranges. The files line up when
    stacked in Illustrator or Inkscape, in that order from the bottom. The app's Export
    bundle writes the same files under *Layers as separate files*. A successful
    revision replaces this format's previous exported layers. An inventory in the
    directory identifies the owned files.

    Args:
        fig: A scanpath figure.
        directory: The folder to write ``<layer>.<fmt>`` into.
        fmt: ``svg``, ``pdf``, ``png`` or ``html``. ``svg`` and ``pdf`` are vector
            and the best to edit.
        scale: Passed to [`save_figure`][scanpath_studio.api.save_figure].
        width: Passed to [`save_figure`][scanpath_studio.api.save_figure].
        height: Passed to [`save_figure`][scanpath_studio.api.save_figure].
        width_mm: PNG print width in millimetres.
        width_in: PNG print width in inches.
        dpi: Resolution for the print width, shared by every layer.
        compact_png: Compress each PNG layer losslessly, as
            [`save_figure`][scanpath_studio.api.save_figure] does. Only for ``png``.

    Returns:
        ``{layer: Path}`` for each file written.
    """
    directory = Path(directory)
    fmt = fmt.lstrip(".").lower()
    if fmt not in {"html", "png", "svg", "pdf"}:
        raise ValueError("Choose html, png, svg or pdf for the layer format.")
    if compact_png and fmt != "png":
        raise ValueError("compact_png compresses PNG layers; choose fmt='png'.")
    if (width_mm is not None or width_in is not None) and fmt != "png":
        raise ValueError(
            "width_mm / width_in size PNG layers; choose fmt='png', or size "
            "the others with width, height and scale."
        )
    # Refuse the rest of what the format can't take before any layer renders.
    figure_output(
        f"layer.{fmt}",
        Sizes(
            scale=scale,
            width=width,
            height=height,
            width_mm=width_mm,
            width_in=width_in,
            dpi=dpi,
            compact_png=compact_png,
        ),
    )
    created = [path for path in (directory, *directory.parents) if not path.exists()]
    directory.mkdir(parents=True, exist_ok=True)
    written: dict[str, Path] = {}
    try:
        with TemporaryDirectory(dir=directory, prefix=".scanpath-layers-") as stage:
            staged = Path(stage)
            for layer, layer_fig in split_scanpath_layers(fig).items():
                name = f"{layer}.{fmt}"
                save_figure(
                    layer_fig,
                    staged / name,
                    scale=scale,
                    width=width,
                    height=height,
                    width_mm=width_mm,
                    width_in=width_in,
                    dpi=dpi,
                    compact_png=compact_png,
                )
                written[layer] = directory / name
            _publish_layers(directory, staged, [p.name for p in written.values()], fmt)
    except Exception:
        for path in created:
            if path.is_dir() and not any(path.iterdir()):
                path.rmdir()
        raise
    return written


def export_bundle(
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    path: str | Path,
    *,
    options: ExportOptions | None = None,
    raw_gaze: pd.DataFrame | None = None,
    canvas_size: tuple[int, int] | None = None,
    base_font_size: int = 16,
    font_family: str | None = None,
    metadata: Iterable[MetadataTable] = (),
    annotations: pd.DataFrame
    | list[dict[str, Any]]
    | dict[str, Any]
    | str
    | Path
    | None = None,
    column_names: dict[str, Any] | None = None,
    illustration: bool = False,
    illustration_label: str = "auto",
    playback_speed: float = 1.0,
    **figure_overrides: Any,  # noqa: ANN401 — figure options take values of many types
) -> Path:
    """Write many trials' figures, replay videos and tables into one ZIP, as the
    app's Export bundle.

    The bundle is the one the app's :material/file_export: **Export** →
    **Export bundle** builds from the same data and choices: a figure per trial
    (and per screen of a multipart trial) in each chosen format, a video of each
    trial's replay as MP4 or GIF when asked, the chosen tables, each figure's
    settings file, ``index.csv`` listing every file, ``README.md``,
    ``CITATION.bib`` and, for CSV tables, ``columns.json`` and
    ``read_csv.R``. A figure or video that fails is listed in ``index.csv``
    and the rest of the bundle is still written.

    Args:
        words: A normalized words frame from
            [`load_scanpath_data`][scanpath_studio.api.load_scanpath_data], or
            ``None`` for a dataset recorded as raw gaze alone.
        fixations: The normalized fixations frame, or ``None`` likewise.
        path: The ``.zip`` file to write. An existing file is replaced only once
            the new bundle is complete.
        options: What goes in, as an
            [`ExportOptions`][scanpath_studio.figures.export.ExportOptions]: the figure
            formats, tables, file names, trials and screens. Left out, a PNG
            and an SVG of every trial's figure and its settings file.
        raw_gaze: Samples from [`load_raw_gaze`][scanpath_studio.api.load_raw_gaze],
            drawn under each trial's fixations and written as a table when
            ``options.include_raw_gaze``.
        canvas_size: The monitor size in px, ``(width, height)``, as in
            [`plot_scanpath`][scanpath_studio.api.plot_scanpath]. A screen that
            records its own size keeps it.
        base_font_size: The base font size in px.
        font_family: The font family. Left out, the font the data declares,
            else ``monospace``.
        metadata: Tables from
            [`load_participant_metadata`][scanpath_studio.api.load_participant_metadata],
            [`load_trial_metadata`][scanpath_studio.api.load_trial_metadata] and
            [`load_text_metadata`][scanpath_studio.api.load_text_metadata], one
            per kind. Each is written under ``metadata/`` (narrowed by
            ``options.metadata_fields`` and its siblings), and their fields can
            be named in the file and title patterns, as ``{trials.condition}``.
        annotations: Stars, tags and notes to write as ``annotations.json``,
            in any form [`write_annotations`][scanpath_studio.api.write_annotations]
            takes. Passing annotations includes them when ``options`` is omitted.
            With explicit options, set ``include_annotations=True`` to write
            the exported trials' annotations. The figures mark the flagged and
            tagged items by them either way (``fixation_flags``,
            ``highlight_column``).
        column_names: The column map for frames loaded with
            ``names="canonical"``, as in
            [`plot_scanpath`][scanpath_studio.api.plot_scanpath]. The tables
            are written under the dataset's own column names either way.
        illustration: Apply the Illustration design, as in
            [`plot_scanpath`][scanpath_studio.api.plot_scanpath].
        illustration_label: ``"auto"``, ``"show"`` or ``"hide"``, as in
            [`plot_scanpath`][scanpath_studio.api.plot_scanpath].
        playback_speed: The videos' speed, as in
            [`animate_scanpath`][scanpath_studio.api.animate_scanpath]: 2 plays
            each trial twice as fast as it was read.
        **figure_overrides: Any [figure option](#figure-options), as
            [`plot_scanpath`][scanpath_studio.api.plot_scanpath] takes it, for
            every figure in the bundle, except ``connector_y`` and
            ``show_connectors``, which describe one reading's fixations. With
            ``options.include_mp4`` or ``include_gif``, also the options of
            [`animate_scanpath`][scanpath_studio.api.animate_scanpath] that
            change one scanpath's replay, such as ``trail_fixations``.
            ``estimate_onsets=True`` makes videos of trials whose fixations have
            no recorded start times, and ``index.csv`` notes each of them.

    Returns:
        The path written.

    Raises:
        TypeError: An unknown keyword, or an ``options.scope`` that is none of
            the five.
        ValueError: Options the app's panel would not offer or the data can't
            satisfy: a bundle with nothing in it, a scale, resolution or print
            width out of range, a file name pattern that names no trial field,
            a scope or screen no trial matches, a metadata field its table
            lacks, ``options.include_annotations`` without ``annotations``, or
            the computed measures while they are experimental.

    Warns:
        UserWarning: Some files failed to render. ``index.csv`` in the bundle
            lists them with the reason; videos and PNG, SVG and PDF figures need
            Chrome, Chromium or Edge (see the [export FAQ](faq.md#export-fails)).

    Examples:
        ```python
        words, fixations = sps.load_sample_data()
        sps.export_bundle(
            words,
            fixations,
            "bundle.zip",
            options=sps.ExportOptions(
                include_png=False,
                include_html=True,
                include_fixations=True,
                scope=sps.OneParticipant("l7_183"),
                screens=("Paragraph",),
                dataset_name="Sample data",
            ),
            show_heatmap=True,
        )
        ```
    """
    options = _bundle_options(options, annotations)
    path = _bundle_path(path)
    playback_speed = _bundle_playback_speed(playback_speed, options)
    figure_overrides = _bundle_figure_overrides(
        figure_overrides, illustration=illustration, options=options
    )
    _check_canvas_size(canvas_size)
    label_mode = _label_mode(illustration_label)
    read = options.include_annotations or highlighted_kinds(figure_overrides)
    records = _bundle_annotations(annotations) if read else None
    words, word_names = named_in(
        words, "words", optional=True, column_names=column_names
    )
    fixations, fix_names = named_in(
        fixations, "fixations", optional=True, column_names=column_names
    )
    raw_gaze, gaze_names = _named_samples(raw_gaze, column_names)
    names = call_names(
        column_names, fixations=fix_names, words=word_names, raw_gaze=gaze_names
    )
    table_names = {
        table: found
        for table, carried in (
            ("fixations", fix_names),
            ("words", word_names),
            ("raw_gaze", gaze_names),
        )
        if (found := _table_names(column_names, table, carried)) is not None
    }
    figure_overrides = _canonical_options(
        figure_overrides,
        names,
        words=table_names.get("words"),
        raw_gaze=table_names.get("raw_gaze"),
    )
    # The figures read the columns that the annotations add.
    _check_column_options(
        figure_overrides,
        words=words if records is None else with_columns(words),
        fixations=fixations if records is None else with_columns(fixations),
    )
    settings = _figure_kwargs(figure_overrides)
    if "illustration_reasons" not in figure_overrides:
        settings.pop("illustration_reasons", None)
    # What the app's settings file records beside the figure options.
    settings.update(
        illustration_label=label_mode,
        synthetic_source=is_authored(words, fixations, raw_gaze),
        title_pattern=options.title_pattern,
        caption_pattern=options.caption_pattern,
    )
    if options.video_formats():
        settings["playback_speed"] = playback_speed
    if raw_gaze is not None:
        settings.setdefault(
            "show_raw_gaze", not illustration or illustration_shows_raw_gaze(fixations)
        )
    from .dataio import metadata as _metadata

    tables = _metadata_by_grain(metadata)
    _check_metadata_fields(options, tables)
    # Every reading of the bundle is sliced out of these tables: each is
    # hashed once for the call, not once per step that keys on it.
    with _data.frames_held(words, fixations, raw_gaze):
        width, height = _bundle_canvas(words, fixations, raw_gaze, canvas_size)
        request = _export.ExportRequest(
            _bundle_trials(words, fixations, raw_gaze, tables),
            words,
            fixations,
            canvas_width=width,
            canvas_height=height,
            base_font_size=int(base_font_size),
            font_family=_declared_font_family(words, font_family),
            x_field=settings.pop("x_field", "x"),
            y_field=settings.pop("y_field", "y"),
            settings=settings,
            raw_gaze=raw_gaze,
            column_names=table_names,
            metadata={
                grain: table.frame
                for grain, table in tables.items()
                if not table.frame.empty
            },
            metadata_rows_for=partial(_metadata.pattern_rows, tables=tables),
            annotation_records=records,
            annotation_dataset=options.dataset_name or None,
        )
        progress = _write_bundle(request, options, path)
    summary = _export.summarize_export(progress, path.stat().st_size)
    if progress.missing_stimulus_images:
        count = progress.missing_stimulus_images
        warnings.warn(
            f"No readable stimulus image for {count:,} exported {'screen' if count == 1 else 'screens'}. "
            "Figures for those screens omit the image.",
            UserWarning,
            stacklevel=2,
        )
    if progress.errors:
        listed = "; ".join(progress.errors[:3])
        more = len(progress.errors) - 3
        warnings.warn(
            f"{summary.message}. index.csv in {path.name} lists what failed: "
            f"{listed}{f'; and {more} more' if more > 0 else ''}.",
            _BundleFailureWarning,
            stacklevel=2,
        )
    return path


def _bundle_path(path: str | Path) -> Path:
    """``path`` as a bundle's: a ``.zip`` file in a folder that exists."""
    path = Path(path)
    if path.suffix.lower() != ".zip":
        raise ValueError(f"An export bundle is a .zip file, not {path.name!r}.")
    if not path.parent.is_dir():
        raise FileNotFoundError(
            f"Can't write {path}: the folder {path.parent} does not exist."
        )
    return path


#: What a bundle without a video says to a replay's own option.
_NO_VIDEO = (
    "changes only the replay videos, and the bundle has none. Set "
    "options=ExportOptions(include_mp4=True) (on the command line, --formats "
    "mp4) to add them."
)


def _bundle_playback_speed(speed: float, options: ExportOptions) -> float:
    """The speed of a bundle's videos, refused where ``options`` ask for none."""
    speed = float(speed)
    if not math.isfinite(speed) or speed <= 0:
        raise ValueError(f"playback_speed is a number above 0; got {speed:g}.")
    if speed != 1.0 and not options.video_formats():
        raise ValueError(f"playback_speed {_NO_VIDEO}")
    return speed


def _bundle_figure_overrides(
    figure_overrides: dict[str, Any], *, illustration: bool, options: ExportOptions
) -> dict[str, Any]:
    """A bundle's figure options, over the Illustration design when asked
    for, refusing an unknown one, a replay's own where ``options`` ask for no
    video, and the one-reading drift connectors."""
    if illustration:
        figure_overrides = {**ILLUSTRATION_PRESET, **figure_overrides}
    _reject_unknown_options(
        figure_overrides,
        STATIC_FIGURE_PARAMS | REPLAY_ONLY_PARAMS | {"palette"},
        "export_bundle",
    )
    replay_only = sorted(REPLAY_ONLY_PARAMS & figure_overrides.keys())
    if replay_only and not options.video_formats():
        raise ValueError(f"{', '.join(replay_only)} {_NO_VIDEO}")
    if {"show_connectors", "connector_y"} & figure_overrides.keys():
        raise ValueError(
            "show_connectors and connector_y describe one reading's fixations. "
            "Use plot_scanpath for a figure with explicit drift connectors."
        )
    if {"selected_fixations", "selected_words"} & figure_overrides.keys():
        raise ValueError(
            "selected_fixations and selected_words name one reading's items. "
            "Use plot_scanpath for a figure that marks them."
        )
    return figure_overrides


def _write_bundle(
    request: _export.ExportRequest, options: ExportOptions, path: Path
) -> _export.ExportProgress:
    """Write ``request``'s bundle to ``path``, refusing a scope or screens no
    trial matches. It is staged beside ``path`` and moved there whole, so a
    failed bundle leaves no partial file."""
    if (
        isinstance(options.scope, _export.OneText)
        and _data.text_column(request.combos) is None
    ):
        raise ValueError(
            "These trials map no Text ID (their text ids are "
            "only trial ids), so the bundle can't be scoped by text."
        )
    if isinstance(options.scope, _export.SomeTrials) and (
        missing := options.scope.missing_from(request.combos)
    ):
        more = len(missing) - 3
        raise ValueError(
            f"SomeTrials names trials the data does not have: "
            f"{', '.join(map(str, missing[:3]))}"
            f"{f' and {more} more' if more > 0 else ''}."
        )
    if _export.scoped_trials(request.combos, options.scope).empty:
        raise ValueError(f"No trial matches the bundle's scope, {options.scope}.")
    with TemporaryDirectory(dir=path.parent, prefix=".scanpath-bundle-") as stage:
        staged = Path(stage) / path.name
        with zipfile.ZipFile(staged, "w", zipfile.ZIP_DEFLATED) as archive:
            _, progress = _export.bulk_export(request, options, sink=archive)
        if not progress.total_trials:
            raise ValueError(
                f"No trial shows the screens the bundle asks for, {options.screens}."
            )
        staged.replace(path)
    return progress


class _BundleFailureWarning(UserWarning):
    """Some of a written bundle's files failed; ``index.csv`` lists them."""


def _bundle_options(
    options: ExportOptions | None, annotations: object
) -> ExportOptions:
    """``options`` checked as the app's panel bounds them, with the annotations
    on when given and a script's every trial stated as the whole dataset (it
    has no trial filters)."""
    if options is None:
        options = ExportOptions(include_annotations=annotations is not None)
    _check_bundle_option_values(options)
    if options.include_annotations and annotations is None:
        raise ValueError(
            "options.include_annotations writes annotations.json: pass "
            "annotations= too."
        )
    if options.include_analysis_family:
        _require_computed_measures("options.include_analysis_family")
    if options.scope == _export.AllTrials():
        options = replace(options, scope=_export.AllTrials(ignore_filters=True))
    return options


def _check_bundle_option_values(options: ExportOptions) -> None:
    """Refuse a value of ``options`` the app's panel would not offer: a scope
    that is not one or names no trial, nothing to write, a string for a tuple
    of names, an unknown table format, or a scale, resolution or print width
    out of range."""
    if not isinstance(options.scope, _export.Scope):
        raise TypeError(
            "options.scope is AllTrials(), OneTrial(participant, trial), "
            "OneParticipant(participant), OneText(text) or SomeTrials(trials); "
            f"got {options.scope!r}."
        )
    if options.scope == _export.SomeTrials(()):
        raise ValueError("options.scope is SomeTrials([]), which names no trial.")
    if not options.writes_anything():
        raise ValueError(
            "The options ask for no figure, settings file, table or annotations: "
            "the bundle would be empty."
        )
    for name in (
        "screens",
        "metadata_fields",
        "trial_metadata_fields",
        "text_metadata_fields",
    ):
        if isinstance(value := getattr(options, name), str):
            raise TypeError(
                f"options.{name} is a tuple of names, such as ({value!r},); got "
                f"the string {value!r}."
            )
    if options.table_format not in _export_formats.TABLE_FORMATS:
        raise ValueError(
            f"options.table_format is {_export_formats.described()}; got "
            f"{options.table_format!r}."
        )
    for name, value, low, high in (
        ("png_scale", options.png_scale, 1, 4),
        ("dpi", options.dpi, 50, 1200),
        ("width_mm", options.width_mm, 1, 1000),
        ("video_scale", options.video_scale, *_export_formats.VIDEO_SCALE_BOUNDS),
        ("video_frame_cap", options.video_frame_cap, 1, math.inf),
    ):
        if value is not None and not low <= value <= high:
            bounds = f"at least {low}" if high == math.inf else f"{low} to {high}"
            raise ValueError(f"options.{name} is {bounds}; got {value}.")
    _check_video_options(options)


def _check_video_options(options: ExportOptions) -> None:
    """Refuse a frame cap that is not a whole number, and a size or cap for
    videos the bundle has none of."""
    cap = options.video_frame_cap
    if cap is not None and (isinstance(cap, bool) or not isinstance(cap, Integral)):
        raise ValueError(f"options.video_frame_cap is a whole number; got {cap!r}.")
    if options.video_formats():
        return
    for name, unset in (("video_scale", 1.0), ("video_frame_cap", None)):
        if getattr(options, name) != unset:
            raise ValueError(f"options.{name} {_NO_VIDEO}")


def _bundle_annotations(annotations: object) -> list[dict[str, Any]] | None:
    """The annotation records a bundle writes: ``annotations`` read as
    `write_annotations` reads them, or ``None`` for no ``annotations.json``."""
    if annotations is None:
        return None
    from .dataio.annotations import store_to_records

    return store_to_records(_annotation_entries(annotations)[0])


def _check_metadata_fields(
    options: ExportOptions, tables: dict[Grain, MetadataTable]
) -> None:
    """Refuse a metadata field the options name that its table lacks."""
    from .dataio import metadata as _metadata

    for grain in _metadata.Grain:
        fields = options.metadata_fields_for(grain)
        if not fields:
            continue
        table = tables.get(grain)
        if table is None:
            raise ValueError(
                f"The options pick {grain} metadata fields, but no {grain} "
                "metadata table was given."
            )
        unknown = sorted(set(fields) - set(table.names))
        if unknown:
            raise ValueError(
                f"The {grain} metadata has no field {', '.join(map(repr, unknown))}; "
                f"it has {', '.join(table.names)}."
            )


def _metadata_by_grain(metadata: Iterable[MetadataTable]) -> dict[Grain, MetadataTable]:
    """``metadata`` keyed by grain, refusing two tables of one kind."""
    tables: dict[Grain, MetadataTable] = {}
    for table in metadata:
        if table.grain in tables:
            raise ValueError(
                f"Two {table.grain} metadata tables were given; pass one of each kind."
            )
        tables[table.grain] = table
    return tables


def _bundle_trials(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame | None,
    tables: dict[Grain, MetadataTable],
) -> pd.DataFrame:
    """The trial list the app's bundle starts from: every trial any table has,
    in the trial picker's order, with the metadata fields joined on."""
    from .dataio import metadata as _metadata
    from .dataio.readings import bundle_readings

    combos = bundle_readings(fixations, words, raw_gaze)
    readings = (
        _metadata.recording_keys(fixations, words, raw_gaze)
        if _metadata.Grain.TEXT in tables
        else None
    )
    return _metadata.joined_trials(combos, tables, readings)


def _bundle_canvas(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame | None,
    canvas_size: tuple[int, int] | None,
) -> tuple[int, int]:
    """The bundle's canvas: the one given, the recorded screen, else one sized
    from the data's extent (the samples', when there are no fixations)."""
    if canvas_size is None:
        canvas_size = _recorded_screen(words, fixations, raw_gaze)
    if canvas_size is None:
        canvas_size = _data.compute_canvas_size(
            words, fixations if not fixations.empty or raw_gaze is None else raw_gaze
        )
    return int(canvas_size[0]), int(canvas_size[1])


#: What ``figure_code``'s ``compare_source_options`` takes (and the
#: ``source_options`` of each of its ``compare_extras``): B's table paths, their
#: mappings and the rules deriving columns from their file names, as
#: ``source_options`` takes A's.
_COMPARE_SOURCE_KEYS = (
    "words",
    "fixations",
    "raw_gaze",
    "word_schema",
    "fixation_schema",
    "raw_gaze_schema",
    "derive",
)


def _named_loader(loader: str, options: dict[str, Any], param: str) -> ReadingFiles:
    """The `ReadingFiles` of a built-in or public dataset, which ``param`` names
    by ``source`` as ``figure_code`` names A's, with its loader's options."""
    from .figures.code_snippet import dataset_loaders

    loaders = dataset_loaders()
    if not isinstance(loader, str) or loader not in loaders:
        raise ValueError(
            f"{param}['source'] must be one of {', '.join(loaders)}; got {loader!r}."
        )
    unknown = sorted(set(options) - set(loaders[loader]))
    if unknown:
        takes = ", ".join(loaders[loader]) or "no other option"
        raise ValueError(
            f"{param} with source={loader!r} takes {takes}; got "
            f"{', '.join(map(repr, unknown))}."
        )
    return ReadingFiles(
        loader=loader,
        loader_options=options,
        # The sample data has samples of its own.
        raw_gaze=() if loader == "demo" else None,
    )


def _snippet_compare_tables(
    options: Mapping[str, Any] | None,
    dataset: str,
    *,
    letter: str = "B",
    param: str = "compare_source_options",
) -> tuple[str, ReadingFiles]:
    """``(dataset, files)``: the dataset name and `ReadingFiles` of scanpath
    ``letter`` from ``figure_code``'s ``param``.

    Tables given with no ``dataset`` are another dataset all the same, named as
    ``render --compare-words`` names it. A table left out keeps its placeholder,
    so a mapping alone still maps it, and a raw-gaze mapping alone loads the
    reading's samples from theirs."""
    options = dict(options or {})
    if not options:
        return dataset, ReadingFiles()
    if (loader := options.pop("source", None)) is not None:
        return dataset or f"Dataset {letter}", _named_loader(loader, options, param)
    unknown = sorted(set(options) - set(_COMPARE_SOURCE_KEYS))
    if unknown:
        raise ValueError(
            f"{param} takes source or {', '.join(_COMPARE_SOURCE_KEYS)}; got "
            f"{', '.join(map(repr, unknown))}."
        )

    def paths(name: str) -> tuple[str, ...]:
        value = options.get(name) or ()
        return (
            (str(value),) if isinstance(value, (str, Path)) else tuple(map(str, value))
        )

    fields: dict[str, Any] = {
        "words": paths("words"),
        "fixations": paths("fixations"),
        "schemas": {
            option: dict(options[option])
            for option in ("word_schema", "fixation_schema", "raw_gaze_schema")
            if options.get(option)
        },
    }
    if derive := options.get("derive"):
        parse_derive(derive)  # a malformed rule is said here, not in the script
        rules = [derive] if isinstance(derive, (str, Mapping)) else list(derive)
        fields["derive"] = tuple(rules)
    if options.get("raw_gaze") or options.get("raw_gaze_schema"):
        fields["samples_only"] = not (fields["words"] or fields["fixations"])
        fields["raw_gaze"] = paths("raw_gaze")  # () keeps the placeholder
    return dataset or f"Dataset {letter}", ReadingFiles(**fields)


#: What each of ``figure_code``'s ``compare_extras`` takes beside its
#: ``trial``: a `CompareScanpath`'s fields, with the paths its tables are read
#: from in place of the frames, and a screen size in place of its setup.
_COMPARE_EXTRA_KEYS = (
    "trial",
    "screen",
    "label",
    "style",
    "fixation_index_range",
    "fixation_flags",
    "dataset",
    "canvas",
    "source_options",
)


def _snippet_extra(
    extra: Mapping[str, Any] | tuple[str, str], position: int
) -> ComparedReading:
    """One of ``figure_code``'s ``compare_extras``, C then D by ``position``,
    as the reading a recipe names."""
    param = f"compare_extras[{position}]"
    given = dict(extra) if isinstance(extra, Mapping) else {"trial": extra}
    unknown = sorted(set(given) - set(_COMPARE_EXTRA_KEYS), key=str)
    if unknown:
        raise ValueError(
            f"{param} takes {', '.join(_COMPARE_EXTRA_KEYS)}; got "
            f"{', '.join(map(repr, unknown))}."
        )
    participant, trial = _trial_pair(given.get("trial"), f"{param}['trial']")
    slot = position + 2
    dataset, files = _snippet_compare_tables(
        given.get("source_options"),
        str(given.get("dataset") or ""),
        letter=COMPARE_SIDE_LETTERS[slot],
        param=f"{param}['source_options']",
    )
    canvas = given.get("canvas")
    if canvas and not dataset:
        raise ValueError(
            f"{param}['canvas'] is the screen of a dataset of its own, so it "
            "needs 'dataset' or 'source_options'."
        )
    style = given.get("style")
    if (flags := given.get("fixation_flags")) is not None:
        style = {**(style or {}), "fixation_flags": flags}
    (style,) = parse_all({"styles_extra": (style,)})["styles_extra"]
    screen, label = given.get("screen"), given.get("label")
    return ComparedReading(
        participant=participant,
        trial=trial,
        screen=str(screen) if screen else None,
        dataset=dataset or None,
        canvas=_snippet_canvas(canvas, files),
        window=_requested_window(given.get("fixation_index_range")),
        slot=slot,
        label=str(label) if label else None,
        style=style,
        files=files,
    )


def _snippet_canvas(
    canvas: tuple[int, int] | None, files: ReadingFiles
) -> tuple[int, int] | None:
    """The screen of a reading of another dataset: the one given, else the one
    its dataset was recorded on, when ``figure_code`` names it by ``source``."""
    from .figures.code_snippet import source_canvas

    canvas = canvas or source_canvas(files.loader)
    return (int(canvas[0]), int(canvas[1])) if canvas else None


def _only_needed_samples(files: ReadingFiles) -> ReadingFiles:
    """``files`` without samples that lie beside words or fixations, which a
    figure draws only when asked to."""
    return files if files.samples_only else replace(files, raw_gaze=None)


def _a_draws_samples(
    source: str,
    source_options: Mapping[str, Any] | None,
    others: Iterable[ReadingFiles],
    *,
    only_needed: bool,
) -> bool:
    """Whether a comparison's raw-gaze layer loads A's samples too.

    Another dataset's samples alone do not say that A has any, and with
    ``only_needed`` A's are drawn only when they are all it has."""
    if only_needed:
        return source == "raw_gaze"
    return (
        source in ("demo", "example")
        or bool((source_options or {}).get("raw_gaze"))
        or all(files.raw_gaze is None for files in others)
    )


def _snippet_extras(
    extras: Sequence[Mapping[str, Any] | tuple[str, str]],
) -> tuple[ComparedReading, ...]:
    """``figure_code``'s ``compare_extras`` as the readings C and D."""
    most = MAX_COMPARE_SCANPATHS - 2
    if len(extras) > most:
        raise ValueError(f"compare_extras takes at most {most}; got {len(extras)}.")
    return tuple(_snippet_extra(extra, i) for i, extra in enumerate(extras))


def figure_code(
    *,
    kind: str = "static",
    source: str = "demo",
    source_options: dict[str, Any] | None = None,
    participant: str = "",
    trial: str = "",
    screen: str | None = None,
    compare: tuple[str, str] | None = None,
    compare_screen: str | None = None,
    compare_layout: str = "overlay",
    compare_stimulus: str = "both",
    compare_dataset: str = "",
    compare_canvas: tuple[int, int] | None = None,
    compare_labels: tuple[str, str] | None = None,
    compare_source_options: dict[str, Any] | None = None,
    compare_extras: Sequence[Mapping[str, Any] | tuple[str, str]] = (),
    canvas_size: tuple[int, int] | None = None,
    base_font_size: int = 16,
    font_family: str | None = None,
    title: str = "",
    caption: str = "",
    fixation_index_range: tuple[int, int] | None = None,
    fixation_index_range_b: ComparisonWindow | None = None,
    illustration_label: str = "auto",
    drift_correction: str | None = None,
    drift_connectors: bool = False,
    playback_speed: float = 1.0,
    autoplay: bool = True,
    flavor: str = "python",
    explicit: bool = False,
    output: str | None = None,
    **figure_overrides: Any,  # noqa: ANN401 — figure options take values of many types
) -> str:
    """Write the API or CLI code that reproduces a figure.

    The headless form of the app's **Share** → **Code**. Give
    it the arguments you would give [`plot_scanpath`][scanpath_studio.api.plot_scanpath]
    (``kind="static"``), [`animate_scanpath`][scanpath_studio.api.animate_scanpath]
    (``"animation"``) or [`compare_scanpaths`][scanpath_studio.api.compare_scanpaths]
    (``"comparison"``), and it returns the snippet that rebuilds that figure. Only the
    options that differ from [`figure_options`][scanpath_studio.api.figure_options] are
    written, so the snippet stays readable. `code_snippet.ReproductionCode` is the
    structured form.

    Args:
        kind: ``"static"``, ``"animation"`` or ``"comparison"``: the builder the snippet
            calls.
        source: How the data is loaded: ``"demo"``, ``"synthetic"``, ``"files"``,
            ``"potec"``, ``"onestop"``, ``"meco"``, ``"author"``, ``"raw_gaze"`` (a dataset
            recorded as raw gaze alone, whose samples at ``source_options["raw_gaze"]``
            are the data), or ``"unknown"`` for data a snippet can't name.
        source_options: That loader's arguments: ``{"root": …}``, ``{"words": [...],
            "fixations": [...]}`` and so on. With ``show_raw_gaze=True``, ``"raw_gaze"``
            (and an optional ``"raw_gaze_schema"``) names the raw-gaze files; the
            sample data uses its own.
        participant: The participant ID. Left empty, the snippet renders the first
            available trial, as ``render`` does.
        trial: The trial ID, likewise.
        screen: A's screen of a multipart trial (``screen=``, ``--screen``).
        compare: B's ``(participant, trial)``, for a comparison or a co-animation.
        compare_screen: B's screen (``screen_b=``, ``--compare-screen``).
        compare_layout: The comparison's layout, as
            [`compare_scanpaths`][scanpath_studio.api.compare_scanpaths] takes it.
        compare_stimulus: Whose stimulus an overlay draws, as
            [`compare_scanpaths`][scanpath_studio.api.compare_scanpaths] takes it.
        compare_dataset: The dataset B was loaded from, when it is a second one. Both
            forms then load B's own tables (``words_b=`` / ``fixations_b=`` /
            ``dataset_b=``, and ``--compare-words`` / ``--compare-fixations``), from
            ``compare_source_options``, else from the placeholder paths ``B_WORDS`` /
            ``B_FIXATIONS`` that you point at its files.
        compare_canvas: B's screen, ``(width, height)``, with ``compare_dataset``:
            written as ``setup_b=`` and ``--compare-canvas``, which a co-animation
            across datasets needs.
        compare_labels: The two trace labels, when they are not the composed defaults:
            ``labels=`` and ``--label-a`` / ``--label-b``.
        compare_source_options: How B's tables load when B is a second dataset, as
            ``source_options`` says it for A's files: ``"words"`` / ``"fixations"``
            / ``"raw_gaze"`` paths in place of the placeholders, and
            ``"word_schema"`` / ``"fixation_schema"`` / ``"raw_gaze_schema"`` mappings
            (``--compare-word-schema`` and its siblings), and ``"derive"``, the
            rules that make columns from B's file names (``derive=`` in its
            loads, ``--compare-derive``). For a built-in or public dataset, give
            ``"source"`` and its loader's options instead, as for A
            (``{"source": "potec", "root": …}``); the command still reads B from
            tables, so it keeps the placeholders. Without ``compare_dataset``, B is
            named ``"Dataset B"``, as ``render`` names it.
        compare_extras: Scanpaths C and D (at most two), drawn or co-animated after B
            (``extra_scanpaths=``, ``--compare-extra``). Each is a ``(participant,
            trial)`` pair, or a dict with that pair under ``"trial"`` and any of
            ``"screen"``, ``"label"``, ``"style"``, ``"fixation_index_range"`` and
            ``"fixation_flags"``, as
            [`CompareScanpath`][scanpath_studio.api.CompareScanpath] takes them. For
            one of another dataset, ``"dataset"`` names it, ``"canvas"`` is its screen
            and ``"source_options"`` says how its tables load, as ``compare_dataset``,
            ``compare_canvas`` and ``compare_source_options`` do for B (repeat B's to
            take C from B's dataset). A comparison draws one recorded as raw gaze
            alone unless ``show_raw_gaze=False``; other samples need
            ``show_raw_gaze=True``.
        canvas_size: The monitor size. Defaults to the screen ``render`` assumes for the
            source (the sample data's 2560×1440, PoTeC's 1680×1050, …), so both forms draw the
            same figure.
        base_font_size: As the builders take it.
        font_family: As the builders take it.
        title: As the builders take it.
        caption: As the builders take it.
        fixation_index_range: As the builders take it.
        fixation_index_range_b: B's window, with ``compare``, as
            [`compare_scanpaths`][scanpath_studio.api.compare_scanpaths] and
            [`animate_scanpath`][scanpath_studio.api.animate_scanpath] take it
            (``--compare-fixation-index-range``).
        illustration_label: As the builders take it.
        drift_correction: Experimental, as in
            [`plot_scanpath`][scanpath_studio.api.plot_scanpath].
        drift_connectors: Experimental, as in
            [`plot_scanpath`][scanpath_studio.api.plot_scanpath].
        playback_speed: As [`animate_scanpath`][scanpath_studio.api.animate_scanpath]
            takes it.
        autoplay: As [`animate_scanpath`][scanpath_studio.api.animate_scanpath] takes
            it.
        flavor: ``"python"``, ``"cli"``, or ``"both"`` (separated by a blank line).
        explicit: Write every option at its current value, not only the ones that differ
            from the defaults.
        output: The file the snippet saves. Defaults to ``scanpath.html`` for an
            animation and to a PNG otherwise.
        **figure_overrides: The figure options, as the builder takes them.

    Returns:
        The snippet. Anything neither form can reproduce (a raw-gaze table with no path
            to name, an uploaded stimulus image, B's rows from a second corpus) follows
            as ``# Note:`` comments, as the app's ⚠️ captions and the ``Note:`` lines
            ``render --print-code`` writes to stderr say it.

    Raises:
        ValueError: An unknown ``flavor``, a key ``compare_source_options`` or one of
            ``compare_extras`` does not take, or ``compare_extras`` for a figure that
            draws no B.
        TypeError: An option the builder does not take.

    Examples:
        ```python
        print(
            sps.figure_code(
                participant="l7_183",
                trial="l7_183_2_1_1_Ele",
                show_heatmap=True,
                flavor="cli",
            )
        )
        ```
    """
    from .figures import code_snippet as _snippet

    if flavor not in ("python", "cli", "both"):
        raise ValueError(f"flavor must be 'python', 'cli' or 'both', got {flavor!r}.")
    _reject_unknown_options(
        figure_overrides,
        set(figure_options(kind)) | {"palette"},
        "figure_code",
    )
    compare_dataset, files_b = _snippet_compare_tables(
        compare_source_options, compare_dataset
    )
    extras = _snippet_extras(compare_extras)
    # `compare_scanpaths` draws the samples of a C or D that has nothing else,
    # unless told not to.
    draws_extra_samples = (
        kind == "comparison"
        and "show_raw_gaze" not in figure_overrides
        and any(extra.files.samples_only for extra in extras)
    )
    if draws_extra_samples:
        figure_overrides["show_raw_gaze"] = True
        files_b, *files_extra = map(
            _only_needed_samples, (files_b, *(extra.files for extra in extras))
        )
        extras = tuple(
            replace(extra, files=files)
            for extra, files in zip(extras, files_extra, strict=True)
        )
    palette = figure_overrides.get("palette")
    if canvas_size is None:
        # `render` snaps these sources to their recorded screen while
        # `plot_scanpath` estimates one from the data, so leaving the canvas
        # unnamed would make the two flavours of one recipe disagree.
        canvas_size = _snippet.source_canvas(source)
    target = (
        _snippet.Comparison(
            b=ComparedReading(
                participant=str(compare[0]) if compare is not None else "",
                trial=str(compare[1]) if compare is not None else "",
                screen=None if compare_screen is None else str(compare_screen),
                dataset=str(compare_dataset) or None,
                canvas=_snippet_canvas(compare_canvas, files_b)
                if compare_dataset
                else None,
                files=files_b,
            ),
            extras=extras,
            layout=compare_layout,
            compare_stimulus=compare_stimulus,
            labels=(
                (str(compare_labels[0]), str(compare_labels[1]))
                if compare_labels
                else None
            ),
            primary_raw_gaze=_a_draws_samples(
                source,
                source_options,
                (files_b, *(extra.files for extra in extras)),
                only_needed=draws_extra_samples,
            ),
            palette=resolve_palette(palette) if extras and palette else None,
        )
        if compare is not None or kind == "comparison"
        else None
    )
    mode = Mode.from_builder(
        kind, second_reading=target is not None and bool(target.b.trial)
    )
    if extras and not mode.compares:
        raise ValueError(
            "compare_extras adds scanpaths C and D after B, so it needs "
            'kind="comparison", or kind="animation" with B in compare=.'
        )
    settings = figure_options(mode.builder) | expand_palette(
        figure_overrides, comparing=mode.compares
    )
    if mode is Mode.CO_REPLAY and target is not None:
        settings["compare_stimulus"] = target.compare_stimulus
        if target.labels:
            settings["label_a"], settings["label_b"] = target.labels
    state = _snippet.ViewRequest(
        mode=mode,
        settings=settings,
        participant=participant,
        trial=trial,
        screen=screen,
        canvas=canvas_size,
        base_font_size=base_font_size,
        font_family=font_family or "",
        # A font named here is a choice: written even when it is the default.
        font_named=font_family is not None,
        title=title,
        caption=caption,
        fixation_index_range=_requested_window(fixation_index_range),
        fixation_index_range_b=comparison_window(fixation_index_range_b)
        if compare is not None and mode.compares
        else None,
        illustration_label=illustration_label,
        drift_correction=drift_correction,
        drift_connectors=drift_connectors,
        playback_speed=playback_speed,
        autoplay=autoplay,
        compare=target if mode.compares else None,
    )
    code = _snippet.reproduction_code(
        _snippet.SnippetSource(
            kind=source, label=source, options=dict(source_options or {})
        ),
        state,
        explicit=explicit,
        output=output or _snippet.DEFAULT_OUTPUT.get(kind, "scanpath.png"),
    )
    cli = code.cli
    if code.cli_unsupported:
        cli += "\n# No `render` flag for: " + ", ".join(code.cli_unsupported)
    # The caveats apply to *both* snippets, so on "both" they are appended once
    # at the end rather than to each half — two identical blocks would read as
    # two different warnings.
    notes = "".join(f"\n# Note: {note}" for note in code.caveats)
    if flavor == "python":
        return code.python + notes
    if flavor == "cli":
        return cli + notes
    return f"{code.python}\n\n{cli}{notes}"


def bundle_code(
    *,
    source: str = "demo",
    source_options: dict[str, Any] | None = None,
    options: ExportOptions | None = None,
    canvas_size: tuple[int, int] | None = None,
    base_font_size: int = 16,
    font_family: str | None = None,
    metadata: Mapping[str, str | Path] | None = None,
    annotations: str | Path | None = None,
    illustration: bool = False,
    illustration_label: str = "auto",
    playback_speed: float = 1.0,
    flavor: str = "python",
    explicit: bool = False,
    output: str = "scanpath_export.zip",
    **figure_overrides: Any,  # noqa: ANN401 — figure options take values of many types
) -> str:
    """Write the API or CLI code that exports many trials' figures and videos.

    The headless form of **Code for this bundle** in the app's
    :material/file_export: **Export** → **Export bundle**, and
    [`figure_code`][scanpath_studio.api.figure_code] for more than one figure. It
    returns the code of an [`export_bundle`][scanpath_studio.api.export_bundle]
    call, or of the ``scanpath-studio export`` command, with the choices that
    differ from the defaults.

    Args:
        source: How the data is loaded, as
            [`figure_code`][scanpath_studio.api.figure_code] takes it.
        source_options: That loader's arguments, likewise.
        options: What goes in the bundle, as ``export_bundle`` takes it.
        canvas_size: As ``export_bundle`` takes it.
        base_font_size: As ``export_bundle`` takes it.
        font_family: As ``export_bundle`` takes it.
        metadata: The metadata tables' files, by kind: ``{"participant": path,
            "trial": path, "text": path}``.
        annotations: The annotations file, as ``export_bundle`` takes it.
        illustration: As ``export_bundle`` takes it.
        illustration_label: As ``export_bundle`` takes it.
        playback_speed: As ``export_bundle`` takes it.
        flavor: ``"python"``, ``"cli"``, or ``"both"`` (separated by a blank line).
        explicit: Write every option at its current value, not only the ones that
            differ from the defaults.
        output: The ZIP the code writes.
        **figure_overrides: The figure options, as ``export_bundle`` takes them.
            ``show_raw_gaze=True`` loads and draws the raw gaze, as it does
            unasked for ``source="raw_gaze"``.

    Returns:
        The code. What it can't name or do follows as ``# Note:`` comments.

    Raises:
        TypeError: An option ``export_bundle`` does not take.
        ValueError: An unknown ``flavor`` or kind of metadata, or ``options``
            that ``export_bundle`` refuses.

    Examples:
        ```python
        print(
            sps.bundle_code(
                options=sps.ExportOptions(scope=sps.OneParticipant("l7_183")),
                show_heatmap=True,
            )
        )
        ```
    """
    from .dataio.metadata import Grain
    from .figures import bundle_snippet as _bundle
    from .figures import code_snippet as _snippet

    if flavor not in ("python", "cli", "both"):
        raise ValueError(f"flavor must be 'python', 'cli' or 'both', got {flavor!r}.")
    if options is None:
        options = ExportOptions(include_annotations=annotations is not None)
    _check_bundle_option_values(options)
    playback_speed = _bundle_playback_speed(playback_speed, options)
    figure_overrides = _bundle_figure_overrides(
        figure_overrides, illustration=illustration, options=options
    )
    _label_mode(illustration_label)
    files = metadata or {}
    if unknown := sorted(set(files) - {str(grain) for grain in Grain}):
        raise ValueError(
            f"metadata takes {', '.join(Grain)}; got {', '.join(unknown)}."
        )
    for grain in Grain:
        if options.metadata_fields_for(grain) and grain not in files:
            raise ValueError(
                f"The options pick {grain} metadata fields, but no {grain} "
                "metadata table was given."
            )
    if source == _snippet.SOURCE_RAW_GAZE:
        figure_overrides.setdefault("show_raw_gaze", True)
    code = _bundle.bundle_code(
        _snippet.SnippetSource(
            kind=source, label=source, options=dict(source_options or {})
        ),
        _snippet.ViewRequest(
            settings=figure_options("static") | expand_palette(figure_overrides),
            canvas=canvas_size,
            base_font_size=base_font_size,
            font_family=font_family or "",
            font_named=font_family is not None,
            illustration_label=illustration_label,
            playback_speed=playback_speed,
        ),
        options,
        _bundle.BundleFiles(
            metadata={
                grain: _bundle.MetadataFile((str(files[grain]),))
                for grain in Grain
                if grain in files
            },
            annotations=None if annotations is None else str(annotations),
        ),
        explicit=explicit,
        output=output,
    )
    notes = "".join(f"\n# Note: {note}" for note in code.caveats)
    cli = code.cli
    if code.cli_unsupported:
        cli += "\n# No `export` flag for: " + ", ".join(code.cli_unsupported)
    parts = {"python": [code.python], "cli": [cli.lstrip()]}
    blocks = parts.get(flavor) or [*parts["python"], *parts["cli"]]
    return "\n\n".join(blocks) + notes


def cache_status() -> dict[str, Any]:
    """Describe the recovery cache a local run keeps, without launching the app.

    A local or desktop app stores completed uploaded datasets (with a compressed copy of
    the files a dataset was added from, where it keeps one), column mappings, view
    settings, saved designs, metadata tables and annotations under your cache folder, so
    a refresh or a restart resumes where it left off. A hosted deployment, such as the
    online demo, keeps none. The same information is on the app's **Data Management**
    page under *Dataset library*, and in ``scanpath-studio cache``.

    | Key | What it holds |
    | --- | --- |
    | ``enabled``, ``directory`` | Whether caching is on, and where |
    | ``exists``, ``readable`` | Whether its manifest is there and can be read |
    | ``datasets`` | Each stored dataset's name, per-frame row counts and size in bytes |
    | ``rows``, ``bytes``, ``saved_at`` | The totals, and when it was last written |
    | ``annotations``, ``designs``, ``metadata``, ``settings`` | What else is stored |
    | ``damaged`` | Each stored dataset whose entry or files are broken, with the reason. The app restores the others and keeps that one rather than dropping it |
    | ``damaged_metadata`` | Why the stored metadata tables would not restore; ``""`` when they would |

    Returns:
        The status, as a dict with the keys above. Delete the cache with
            [`clear_cache`][scanpath_studio.api.clear_cache].
    """
    from .dataio.persistence import cache_status as _cache_status

    return _cache_status(url="http://localhost")


def clear_cache() -> dict[str, Any]:
    """Delete the recovery cache.

    Removes only the files the app wrote (``manifest.json`` and the datasets' Parquet
    files); anything else in the folder is left alone. A *running* local app writes its
    session back out at its next change, so start it with ``scanpath-studio run
    --no-persist`` or ``SCANPATH_STUDIO_PERSIST=0`` to stop that.

    Returns:
        The cache's status afterwards, as
            [`cache_status`][scanpath_studio.api.cache_status] gives it.
    """
    from .dataio.persistence import clear_local_state

    clear_local_state()
    return cache_status()


def _stated_screen(
    setup: SetupSnapshot | None, canvas_size: tuple[int, int] | None
) -> tuple[int, int] | None:
    """The screen ``add_dataset`` was told: ``setup``'s, else ``canvas_size``."""
    if setup is None:
        return canvas_size
    return int(setup.canvas_width), int(setup.canvas_height)


def add_dataset(
    name: str,
    words: TablesLike | None = None,
    fixations: TablesLike | None = None,
    *,
    raw_gaze: TablesLike | None = None,
    word_schema: dict[str, Any] | None = None,
    fixation_schema: dict[str, Any] | None = None,
    raw_gaze_schema: dict[str, Any] | None = None,
    trial_screens_manifest: dict[str, Any] | None = None,
    keep_columns: Iterable[str] | None = None,
    derive: DeriveLike | None = None,
    merge_character_boxes: bool = False,
    missing_codes: Iterable[float] | None = None,
    drop_repeated_rows: bool = False,
    encoding: str | None = None,
    delimiter: str | None = None,
    header: bool = True,
    setup_file: SetupFileLike | None = None,
    canvas_size: tuple[int, int] | None = None,
    setup: SetupSnapshot | None = None,
    description: str | None = None,
    select: bool = True,
    replace: bool = False,
    _trial_metadata: TrialMetadata | pd.DataFrame | bool | None = None,
) -> str:
    """Add a dataset to the app's dataset list from a script.

    The tables load as [`load_scanpath_data`][scanpath_studio.api.load_scanpath_data]
    and [`load_raw_gaze`][scanpath_studio.api.load_raw_gaze] load them, and the
    dataset is saved where a local app keeps the datasets added with ➕ **Add
    dataset** (the recovery cache, see
    [`cache_status`][scanpath_studio.api.cache_status]). Start the app with
    ``scanpath-studio`` and it is in the list, opened unless ``select=False``. An
    app already open shows it once its browser tab is reloaded. The same as
    ``scanpath-studio add``.

    A copy of the files the tables were read from is saved in the cache with the
    dataset, so ✏️ **Edit dataset** can read them again under another mapping,
    every column included. It never leaves the app. A dataset with any table
    given as a data frame, or with a ``trial_screens_manifest``, keeps no copy:
    the editor then offers only the columns the dataset kept.

    It works for a local app only: the app on this computer, the desktop app, or a
    ``scanpath-studio run`` on this machine. A hosted app keeps no saved datasets.

    Args:
        name: The name the dataset list shows. A built-in source's name is refused.
        words: The Words table, in any form ``load_scanpath_data`` takes.
        fixations: The Fixations table, in the same forms.
        raw_gaze: The Raw gaze table, in the same forms. Any one of the three tables
            is enough.
        word_schema: The Words table's column mapping, replacing auto-detection, as
            ``load_scanpath_data`` takes it. The app shows it as the dataset's
            mapping, and ✏️ **Edit dataset** starts from it.
        fixation_schema: The same for the Fixations table.
        raw_gaze_schema: The same for the Raw gaze table, as ``load_raw_gaze`` takes
            it.
        trial_screens_manifest: As ``load_scanpath_data`` takes it.
        keep_columns: As ``load_scanpath_data`` takes it.
        derive: Columns to make from the file names, as ``load_scanpath_data``
            takes it. The dataset keeps the rules, so ✏️ **Edit dataset** makes the
            columns again and Share → Code writes them.
        merge_character_boxes: As ``load_scanpath_data`` takes it. ✏️ **Edit
            dataset** can turn it off again.
        missing_codes: The numbers the files write for "no value", as
            ``load_scanpath_data`` takes them, for all three tables.
        drop_repeated_rows: Leave out rows that repeat an earlier one, as
            ``load_scanpath_data`` does. ✏️ **Edit dataset** can change this and
            ``missing_codes``.
        encoding: The text files' encoding, as ``load_scanpath_data`` takes it.
        delimiter: What separates their columns, as ``load_scanpath_data`` takes it.
        header: Off when the first row of the text files holds data, as
            ``load_scanpath_data`` takes it.
        setup_file: A setup saved with the import screen's *Download setup file*,
            as ``load_scanpath_data`` takes it, for all three tables. Its recording
            setup is the dataset's when neither ``canvas_size`` nor ``setup`` is
            given and the file states a screen.
        canvas_size: The recording's screen, ``(width, height)`` px. Without it, the
            screen a table records is used, else one estimated from the extent of
            the data, as ➕ **Add dataset** suggests it. With ``replace``, leaving
            out both this and ``setup`` keeps the saved dataset's setup.
        setup: The full recording setup, an `experimental_setup.SetupSnapshot`
            (screen, monitor width, text size), in place of ``canvas_size``.
        description: The sentence the 🗂️ **Data** page shows under its name.
        select: Open the app on this dataset next time it starts.
        replace: Replace the tables of the saved dataset with this name, keeping its
            annotations, metadata tables, share links, and its description and
            recording setup unless new ones are given. Without it, a name already
            saved is an error.

    Returns:
        The name the dataset was saved under.

    Raises:
        ValueError: No table was given, a table can't be loaded (as
            ``load_scanpath_data`` raises), the name is empty, too long or a built-in
            source's, or the saved work can't be read or was written by another
            version. Nothing is saved then.
        StoredDatasetExistsError: A dataset with this name is already saved and
            ``replace`` is off. A ``ValueError``.
        TypeError: ``setup`` is not a ``SetupSnapshot``.
        RuntimeError: Saving is turned off (``SCANPATH_STUDIO_PERSIST=0``).

    Examples:
        ```python
        sps.add_dataset(
            "Pilot 3",
            words="pilot3/ia_report.csv",
            fixations="pilot3/fixation_report.csv",
            canvas_size=(1920, 1080),
        )
        ```
        Then run ``scanpath-studio`` and the app opens on *Pilot 3*. Reload a tab
        that is already open right away: changes made in it after the dataset was
        added are not saved, as when two tabs change the same saved work.
    """
    from .dataio import persistence as _persistence

    _check_add_arguments(
        (words, fixations, raw_gaze), canvas_size=canvas_size, setup=setup
    )
    # ``_trial_metadata`` is `add_eyelink_dataset`'s: the dataset's trial
    # table, a `TrialMetadata` or a frame keyed by ``participant_id`` and
    # ``trial_id``, stored where the app keeps one attached on the Data page.
    # ``None`` keeps a replaced dataset's; ``False`` drops it.
    drop_trial_metadata = _trial_metadata is False
    trial_payload = (
        None
        if drop_trial_metadata
        else _trial_metadata_payload(trial_metadata=_trial_metadata)
    )
    imported = None if setup_file is None else read_setup_file(setup_file)
    keep_columns = _setup_keep_columns(keep_columns, imported)
    if keep_columns is not None:
        given = [keep_columns] if isinstance(keep_columns, str) else keep_columns
        keep_columns = list(given)
    missing_codes = None if missing_codes is None else list(missing_codes)
    merge = words is not None and (
        merge_character_boxes
        or (imported is not None and imported.merge_character_boxes)
    )
    if setup is None and canvas_size is None and imported is not None:
        setup = imported.recording
    schemas: dict[str, Any] = {}
    derived: dict[TableKind, Derived] = {}
    # Positions recorded as fractions of the screen are scaled to the screen
    # the dataset is drawn on.
    screen = _stated_screen(setup, canvas_size)
    if words is not None or fixations is not None:
        loaded = load_scanpath_data(
            words,
            fixations,
            word_schema=word_schema,
            fixation_schema=fixation_schema,
            trial_screens_manifest=trial_screens_manifest,
            keep_columns=keep_columns,
            derive=derive,
            screen_size=screen,
            merge_character_boxes=merge,
            missing_codes=missing_codes,
            drop_repeated_rows=drop_repeated_rows,
            encoding=encoding,
            delimiter=delimiter,
            header=header,
            setup_file=imported,
            names=NAMES_CANONICAL,
            _schemas=schemas,
            _derived=derived,
        )
        words_df, fixations_df = loaded
        names = {
            table: names_map.to_payload()
            for table, names_map in loaded.column_names.items()
            if schemas.get(table)
        }
    else:
        words_df, fixations_df = (
            _data.empty_words_frame(),
            _data.empty_fixations_frame(),
        )
        names = {}
        schemas = {"words": None, "fixations": None}
    raw_gaze_df = pd.DataFrame()
    schemas["raw_gaze"] = None
    if raw_gaze is not None:
        raw_gaze_df = load_raw_gaze(
            raw_gaze,
            raw_gaze_schema=raw_gaze_schema,
            derive=derive,
            screen_size=screen,
            missing_codes=missing_codes,
            drop_repeated_rows=drop_repeated_rows,
            encoding=encoding,
            delimiter=delimiter,
            header=header,
            setup_file=imported,
            names=NAMES_CANONICAL,
            _schemas=schemas,
            _derived=derived,
        )
        names["raw_gaze"] = schemas.pop("raw_gaze_names").to_payload()
    keep_setup = setup is None and canvas_size is None
    if setup is None:
        extent_fixations = fixations_df if not fixations_df.empty else raw_gaze_df
        setup = _compare_setup(
            None, canvas_size, words_df, extent_fixations, side="setup"
        )
    # A Trial ID mapped to several columns is a composite id: the app keeps
    # which, read from the tables in the order `uploads.normalize_pair` reads them.
    trial_columns: list[Any] = []
    for table in ("words", "fixations", "raw_gaze"):
        schema = schemas.get(table)
        if schema and schema.get("trial"):
            trial_columns = _data.trial_mapping_columns(schema["trial"])
            break
    # How a script loads the files, in their own column names: a table given as
    # a frame this API already named was mapped under the internal names.
    recipe = _cn.stored_source_recipe({"schemas": schemas, "column_names": names})
    recipe["steps"] = [
        *([AGGREGATE_STEP] if merge else []),
        *(["trial_screens_manifest"] if trial_screens_manifest else []),
    ]
    recipe.update(_derive_recipe(derived, schemas))
    if keep := kept_for_copies(
        {kind: schemas.get(kind) for kind in TableKind},
        dict.fromkeys((TableKind.WORDS, TableKind.FIXATIONS), keep_columns or ()),
    ):
        recipe["keep"] = keep
    payload = {
        "words": words_df,
        "fixations": fixations_df,
        "raw_gaze": raw_gaze_df,
        "filter_fields": _condition_fields(
            {"words": words_df, "fixations": fixations_df}, schemas
        ),
        "composite_trial_columns": list(trial_columns)
        if len(trial_columns) > 1
        else [],
        "schemas": schemas,
        "source_recipe": recipe,
        "dropped_columns": {},
        "setup": setup.to_dict(),
        "column_names": names,
        **_kept_files(
            {
                TableKind.WORDS: (words, _plan_schema(word_schema, imported)),
                TableKind.FIXATIONS: (
                    fixations,
                    _plan_schema(fixation_schema, imported, TableKind.FIXATIONS),
                ),
                TableKind.RAW_GAZE: (
                    raw_gaze,
                    _plan_schema(raw_gaze_schema, imported, TableKind.RAW_GAZE),
                ),
            },
            keep_columns,
            trial_screens_manifest,
            derived,
            schemas=schemas,
            aggregate=merge,
        ),
    }
    _persistence.store_dataset(
        payload,
        name,
        description=description,
        select=select,
        replace=replace,
        keep_setup=keep_setup,
        trial_metadata=trial_payload,
        drop_trial_metadata=drop_trial_metadata,
    )
    return str(name).strip()


def _check_add_arguments(
    tables: tuple[TablesLike | None, ...],
    *,
    canvas_size: tuple[int, int] | None,
    setup: SetupSnapshot | None,
) -> None:
    """Refuse what ``add_dataset`` cannot save, before reading any table."""
    from .dataio import persistence as _persistence

    if not _persistence.persistence_enabled("http://localhost"):
        raise RuntimeError(
            f"Saving is turned off ({_persistence.PERSIST_ENV_VAR}=0), so the app "
            "would not see the dataset. Unset it to add one."
        )
    if all(table is None for table in tables):
        raise ValueError("Provide at least one of words=, fixations= or raw_gaze=.")
    if setup is not None and canvas_size is not None:
        raise ValueError("Pass setup= or canvas_size=, not both.")
    if setup is not None and not isinstance(setup, SetupSnapshot):
        raise TypeError(
            "setup must be an experimental_setup.SetupSnapshot, got "
            f"{type(setup).__name__}."
        )


def _text_plan(
    kind: TableKind,
    schema: dict[str, Any] | None,
    word_schema: dict[str, Any] | None = None,
) -> Callable[[Sequence[str]], _data.ReadPlan]:
    """How this API reads ``kind``'s files for the caller's ``schema`` — the
    one auto-detection proposes from the header without one: the word text
    verbatim and the ids as text, as a copy of the files records them
    (`_kept_files`)."""
    if kind is TableKind.WORDS:
        return lambda header: _data.verbatim_text_plan(header, schema)
    return lambda header: _data.identity_text_plan(
        header, schema, kind=kind, word_schema=word_schema
    )


def _derive_recipe(
    derived: Mapping[TableKind, Derived], schemas: Mapping[str, Any]
) -> dict[str, Any]:
    """The ``source_recipe`` keys for ``add_dataset``'s derived columns: the
    lines that made them, as the import screen records its own, and the ones
    the mapping names, as ``source_tables.source_recipe`` lists them."""
    mapped = {
        str(column)
        for kind, table in derived.items()
        if (schema := schemas.get(str(kind)))
        for value in column_fields(schema).values()
        if value
        for column in _data.trial_mapping_columns(value)
        if column in table.columns
    }
    lines = {kind: table.lines for kind, table in derived.items() if table.lines}
    return {
        "derived": sorted(mapped),
        **({"derive": recorded_lines(lines)} if lines else {}),
    }


def _kept_files(
    tables: dict[TableKind, tuple[TablesLike | None, dict[str, Any] | None]],
    keep_columns: Iterable[str] | None,
    trial_screens_manifest: dict[str, Any] | None,
    derived: Mapping[TableKind, Derived] | None = None,
    *,
    schemas: Mapping[str, Any] | None = None,
    aggregate: bool = False,
) -> dict[str, Any]:
    """``{KEPT_UPLOAD_KEY: copy}`` — a copy of the files `add_dataset` read
    the tables from, by table with the caller's mapping, which ✏️ Edit dataset
    reads again as the add read them, under an edited mapping (``schemas``, each
    table's mapping in full, states how its text files are written) — or ``{}`` when
    a converted copy would not give the dataset: any table given as a data
    frame, or the frames shaped by a trial-screens manifest after
    normalization."""
    if trial_screens_manifest:
        return {}
    kept = {}
    registries = {
        TableKind.WORDS: _data.WORD_OPTIONAL_FIELDS,
        TableKind.FIXATIONS: _data.FIX_OPTIONAL_FIELDS,
    }
    for kind, (table, schema) in tables.items():
        if table is None:
            continue
        items = _data.expand_table_inputs(table)
        if not all(isinstance(item, (str, os.PathLike)) for item in items):
            return {}
        read_kind = None if kind is TableKind.RAW_GAZE else kind
        form = _text_files.text_format((schemas or {}).get(str(kind), schema))
        files, headers = [], []
        for item in items:
            # Named as `data.read_tables` labels the file it reads, so reading
            # the copy again tags its rows the same (`data.source_labels`).
            file = KeptFile(_data.table_input_label(item), Path(item).read_bytes())
            headers.append(file_columns((file,), read_kind, form))
            # Compressed at once: the copy holds a fifth of the file or less.
            files.extend(pack_files((file,)))
        # What `load_scanpath_data` keeps; raw gaze keeps its own fields.
        keep = (
            _with_optional_fields(keep_columns, registries[kind])
            if kind in registries
            else None
        )
        kept[kind] = KeptTable(
            token=new_token(),
            columns=tuple(dict.fromkeys(c for header in headers for c in header)),
            multi=True,
            read_kind=read_kind,
            keep=None if keep is None else frozenset(keep),
            derive=derived[kind].lines if derived and kind in derived else (),
            # What the read took as text, each file planned over its header.
            as_text=read_as_text(
                map(_text_plan(kind, schema, tables[TableKind.WORDS][1]), headers)
            ),
            files=tuple(files),
        )
    return {KEPT_UPLOAD_KEY: KeptUpload(kept, aggregate)} if kept else {}


def _trial_metadata_payload(
    *,
    trial_metadata: TrialMetadata | pd.DataFrame | bool | None,
) -> dict[str, Any] | None:
    """``trial_metadata`` as the payload the app saves a trial table under."""
    from .dataio import metadata as _metadata

    if trial_metadata is None:
        return None
    if isinstance(trial_metadata, pd.DataFrame):
        trial_metadata = load_trial_metadata(
            trial_metadata, id_column="trial_id", participant_column="participant_id"
        )
    if (
        not isinstance(trial_metadata, _metadata.MetadataTable)
        or trial_metadata.grain is not _metadata.Grain.TRIAL
    ):
        got = (
            f"a {trial_metadata.grain} table"
            if isinstance(trial_metadata, _metadata.MetadataTable)
            else type(trial_metadata).__name__
        )
        raise TypeError(
            f"trial_metadata must be a TrialMetadata or a DataFrame, got {got}."
        )
    payload = _metadata.to_payload(trial_metadata)
    if payload is None:
        raise ValueError("The trial metadata table has no rows.")
    return payload


def add_eyelink_dataset(
    name: str,
    study_dir: str | Path,
    *,
    raw_gaze_participants: Iterable[str] | None = None,
    description: str | None = None,
    select: bool = True,
    replace: bool = False,
) -> str:
    """Add an EyeLink study folder to the app's dataset list (experimental).

    Reads the folder [`import_eyelink`][scanpath_studio.api.import_eyelink]
    wrote and saves it as [`add_dataset`][scanpath_studio.api.add_dataset]
    does: its fixations and word boxes, each screen's stimulus image, the
    tracker's display as the screen, and the trials' ``TRIAL_VAR`` values as the
    dataset's trial metadata table, which the app's trial filters offer.

    The app shows a screen only when both tables have it, so when the study has
    word boxes, a screen with fixations but no words (a question or a blank
    screen) is left out, as is one with words but no fixations; the description
    says how many. A study with no word boxes at all loads its fixations alone.
    The study folder keeps everything. With ``replace``, a study without
    ``TRIAL_VAR`` values drops the trial table the saved dataset had.

    Args:
        name: The name the dataset list shows.
        study_dir: The study folder.
        raw_gaze_participants: The participants whose raw gaze the dataset
            carries; none by default, since raw gaze is large. The study must
            have been imported with ``raw_gaze=True``. Their samples are kept
            on the screens kept for the fixations.
        description: The sentence the 🗂️ **Data** page shows under its name;
            by default it names the number of sessions and the folder.
        select: Open the app on this dataset next time it starts.
        replace: Replace the saved dataset with this name, as ``add_dataset``.

    Returns:
        The name the dataset was saved under.

    Raises:
        ValueError: ``SCANPATH_EXPERIMENTAL`` is not set, a named participant
            has no raw gaze in the study, or as ``add_dataset`` raises.
        FileNotFoundError: ``study_dir`` is not a study folder.
    """
    from .dataio import eyelink as _eyelink

    _eyelink.require_enabled("add_eyelink_dataset")
    study_dir = Path(study_dir).resolve()
    wanted = {str(p) for p in raw_gaze_participants or ()}
    # Raw gaze is large: only the named participants' is read.
    data = load_eyelink(study_dir, raw_gaze=wanted)
    sessions, display = len(data.notes), data.display
    if wanted:
        have = (
            set()
            if data.raw_gaze is None
            else set(data.raw_gaze["participant_id"].astype(str))
        )
        if wanted - have:
            raise ValueError(
                f"The study folder {study_dir} has no raw gaze for "
                f"{', '.join(sorted(wanted - have))}; import it with raw_gaze=True."
            )
    kept = _eyelink.shared_screens(
        data.words, data.fixations, data.raw_gaze if wanted else None
    )
    trials = data.trial_metadata
    # The loaded tables go before the dataset is saved, so a large study (its
    # unfiltered raw gaze above all) is not held twice.
    del data
    words, fixations = kept.words, kept.fixations
    note = None
    if kept.screens_left_out:
        note = (
            f"{kept.screens_left_out} screens without both words and fixations, "
            f"with {kept.fixations_left_out} fixations, were left out."
        )
    if not words.empty and not fixations.empty:
        # A reading with no fixation on any screen shown is not offered.
        readings = pd.MultiIndex.from_arrays(
            [fixations["participant_id"], fixations["trial_id"]]
        ).unique()
        trials = trials[
            pd.MultiIndex.from_arrays(
                [trials["participant_id"], trials["trial_id"]]
            ).isin(readings)
        ]
    if description is None:
        noun = "session" if sessions == 1 else "sessions"
        description = f"EyeLink import of {sessions} {noun} from {study_dir}"
    if note:
        description = f"{description.strip().rstrip('.')}. {note}"
    # Only the two key columns: the study's trials carry no TRIAL_VARs, and a
    # replaced dataset's stored trial table is dropped.
    has_variables = not trials.empty and len(trials.columns) > 2
    return add_dataset(
        name,
        words if not words.empty else None,
        fixations,
        raw_gaze=kept.raw_gaze,
        canvas_size=display,
        description=description,
        select=select,
        replace=replace,
        _trial_metadata=trials if has_variables else False,
    )


def remove_dataset(name: str, *, missing_ok: bool = False) -> bool:
    """Remove a dataset from the app's dataset list from a script.

    The counterpart of [`add_dataset`][scanpath_studio.api.add_dataset], and the
    same as the dataset's **Remove** on the 🗂️ **Data** page: its tables go, with
    its annotations, metadata tables, description and share ID. Any dataset you
    added counts, in the app or from a script; the built-in and public datasets
    can't be removed. When the app last had it open, it next opens on its default
    dataset. Reload a tab that is already open right away: changes made in it
    after the removal are not saved. The same as ``scanpath-studio remove``.

    Args:
        name: The name the dataset list shows, ignoring case.
        missing_ok: Return ``False`` when no dataset has the name, instead of
            raising.

    Returns:
        Whether a dataset was removed.

    Raises:
        StoredDatasetNotFoundError: No saved dataset has this name, and
            ``missing_ok`` is off. A ``LookupError``.
        ValueError: The saved work can't be read or was written by another
            version. Nothing is removed then.
        RuntimeError: Saving is turned off (``SCANPATH_STUDIO_PERSIST=0``).

    Examples:
        ```python
        sps.remove_dataset("Pilot 3")
        ```
    """
    from .dataio import persistence as _persistence

    if not _persistence.persistence_enabled("http://localhost"):
        raise RuntimeError(
            f"Saving is turned off ({_persistence.PERSIST_ENV_VAR}=0), so the app "
            "keeps no datasets to remove. Unset it to remove one."
        )
    try:
        _persistence.remove_stored_dataset(name)
    except StoredDatasetNotFoundError:
        if missing_ok:
            return False
        raise
    return True


@dataclass(frozen=True)
class AnnotationsWriteResult:
    """What [`write_annotations`][scanpath_studio.api.write_annotations] did.

    Attributes:
        dataset: The dataset's name, as the dataset list shows it.
        written: How many readings the annotations were written on.
        annotated: How many readings of the dataset are annotated now.
        unknown: The readings the dataset does not have, which were left out:
            ``participant_id``, ``trial_id`` and ``screen_id`` (blank on a whole
            trial). Empty when every reading was found.
        unknown_items: The fixations and words the dataset does not have on a
            reading it does, which were left out: ``participant_id``,
            ``trial_id``, ``screen_id``, and ``fixation_id`` and ``eye``, or
            ``word_id``. Empty when every one was found.
    """

    dataset: str
    written: int
    annotated: int
    unknown: pd.DataFrame
    unknown_items: pd.DataFrame


def _annotation_entries(annotations: object) -> tuple[dict[Any, Any], tuple[str, ...]]:
    """What ``write_annotations`` was given, as `annotations.frame_entries` /
    `record_entries` read it, and the `annotations.PARTS` it speaks for: a
    table one of them, a file's records all."""
    import scanpath_studio.dataio.annotations as _annotations

    def table_entries(
        table: pd.DataFrame,
    ) -> tuple[dict[Any, Any], tuple[str, ...]]:
        entries = _annotations.frame_entries(table)
        return entries, (_annotations.table_part(table.columns),)

    if isinstance(annotations, pd.DataFrame):
        return table_entries(_cn.to_canonical_frame(annotations))
    if isinstance(annotations, (str, Path)):
        path = Path(annotations).expanduser()
        if path.suffix.lower() == ".csv":
            return table_entries(_annotations.read_csv(path))
        document = _annotations.json_document(path.read_bytes())
        return _annotations.record_entries(document), _annotations.PARTS
    if isinstance(annotations, dict):
        return _annotations.record_entries(annotations), _annotations.PARTS
    if isinstance(annotations, (list, tuple)):
        return _annotations.record_entries(list(annotations)), _annotations.PARTS
    raise TypeError(
        "annotations must be a DataFrame, a list of annotation records, an "
        f"annotations file's contents or a path to one, not {type(annotations).__name__}."
    )


def _builtin_frames(token: str) -> tuple[pd.DataFrame, pd.DataFrame] | None:
    """A built-in dataset's words and fixations, for its annotations to be
    checked against and described from: the demo's (its sample data downloaded
    on first use) and the synthetic trial's. A public corpus is not loaded (it
    may not be downloaded, and is large), and a hand-drawn sample's readings
    are whatever the app's editor made of it, so those give ``None``."""
    from .shared.constants import DEMO_CHOICE, SYNTHETIC_CHOICE

    if token == DEMO_CHOICE:
        words, fixations = load_sample_data(names=NAMES_CANONICAL)
    elif token == SYNTHETIC_CHOICE:
        from .dataio.synthetic import load_synthetic_data

        words, fixations = load_scanpath_data(
            *load_synthetic_data(), names=NAMES_CANONICAL
        )
    else:
        return None
    return words, fixations


def read_annotations(dataset: str, table: str = "trials") -> pd.DataFrame:
    """Read what was annotated on a dataset: its trials, fixations or words.

    What the 🗂️ **Data** page's **Annotations** shows for a dataset, read from
    the app's saved work on this computer: what reviewers marked in the app,
    for an analysis to use. The dataset is one you added (in the app or with
    [`add_dataset`][scanpath_studio.api.add_dataset]), or a built-in or public
    one such as ``"Sample data"`` or ``"PoTeC"``.
    An app that is open saves an edit within moments of it being made.

    Args:
        dataset: The name the dataset list shows, ignoring case. The sample
            data is also found by its token, ``"Bundled demo"``.
        table: ``"trials"`` (the default) for the stars, tags and notes on
            readings, ``"fixations"`` or ``"words"`` for the flags and tags on
            single fixations or words.

    Returns:
        One row per annotated reading, fixation or word. Every table has
            ``participant_id``, ``trial_id`` and, on a dataset recorded over
            several screens, ``screen_id`` (blank on an annotation of the whole
            trial). Trials add ``star`` (bool), ``tags`` (a list of text)
            and ``note`` (text, ``""`` when none). Fixations add
            ``fixation_id``, ``eye``, ``flagged`` (bool) and ``tags``, then the
            fixation's ``order_in_trial``, ``timestamp_ms``, ``duration_ms``,
            ``x``, ``y``, and the ``word_id`` and ``text`` of its word. Words
            add ``word_id``, ``flagged`` and ``tags``, then the ``text_id`` and
            the word's ``text``. What describes the fixation or word comes from
            the dataset, and is blank where it doesn't record it, and on a
            public corpus, which is not loaded. Ids are text, spelled as the
            app lists them. The columns carry these names whatever the dataset
            calls its own, as the app's ``annotations.json`` does. Empty, with
            the same columns, when nothing is annotated.

    Raises:
        StoredDatasetNotFoundError: No saved, built-in or public dataset has
            this name. A ``LookupError``.
        ValueError: ``table`` is none of the three, or the saved work can't be
            read or was written by another version.

    Examples:
        ```python
        marked = sps.read_annotations("Pilot 3")
        excluded = marked[marked["tags"].map(lambda tags: "To exclude" in tags)]

        fixations = sps.read_annotations("Pilot 3", table="fixations")
        to_check = fixations[fixations["flagged"]]
        ```
    """
    from .dataio import persistence as _persistence
    from .dataio.annotations import PARTS, TRIALS, store_to_frame

    if table not in PARTS:
        raise ValueError(f"table must be one of {', '.join(PARTS)}, not {table!r}.")
    if table != TRIALS:
        return _persistence.stored_item_table(
            dataset, table, builtin_frames=_builtin_frames
        )[1]
    _, store, multipart = _persistence.stored_annotations(dataset)
    return store_to_frame(store, screens=multipart)


def write_annotations(
    dataset: str,
    annotations: pd.DataFrame | list[dict[str, Any]] | dict[str, Any] | str | Path,
    *,
    mode: str = "merge",
) -> AnnotationsWriteResult:
    """Save annotations on a dataset's trials, fixations or words from a script.

    A quality-control script can tag the readings it flags, and reviewers find
    them in the app — under the trial's **Annotations**, and with the ⭐ / tag trial
    filters. The dataset is one you added (in the app or with
    [`add_dataset`][scanpath_studio.api.add_dataset]), or a built-in or public
    one such as ``"Sample data"``; the annotations are saved with it on this
    computer, as the 🗂️ **Data** page's **Annotations → Import** saves an
    imported file.

    In ``"merge"`` mode the tags you give are added to the ones a reading,
    fixation or word has, and a star, note or flag replaces its own; what a
    row leaves blank, an empty note included, stays as it was. This differs from the app's **Import**, which
    adds new annotations and keeps or swaps one that differs. ``"replace"``
    makes the dataset's annotations exactly the ones given (a table replaces
    only its own kind: trials, fixations or words), and is refused when
    none of the ones given is in the dataset, so a file made for another
    dataset deletes nothing.

    Each reading is looked up in the dataset's tables, as the trial picker lists
    it. One the dataset does not have is left out and listed in the result's
    ``unknown``; a fixation or word it does not have is listed in
    ``unknown_items``. One given without its ``screen_id`` or ``eye`` is
    annotated on each screen and eye with that ID. A public corpus, and a hand-drawn sample you may have edited,
    are not loaded to check: every reading given is saved, and one the dataset
    lacks is never shown. A browser tab that has the app open shows the new annotations
    once reloaded. Edits made in it in the meantime are kept beside them, except
    an edit of the same reading, which the tab reports as a conflict.

    Args:
        dataset: The name the dataset list shows, ignoring case. The sample
            data is also found by its token, ``"Bundled demo"``.
        annotations: A table with ``participant_id``, ``trial_id`` (or
            ``unique_trial_id``, which wins when there are both, as the trial
            picker lists it), optionally ``screen_id``, and any of ``star`` (true/false), ``tags`` (a list,
            or text with tags separated by ``;``) and ``note``. With a
            ``fixation_id`` column (and an optional ``eye``), or else a
            ``word_id`` one, each row annotates that fixation or word instead,
            with ``flagged`` (true/false) and ``tags``. These are the tables
            [`read_annotations`][scanpath_studio.api.read_annotations] returns.
            Rows on the same reading or item add their tags together. Or the app's
            exported ``annotations.json``: its records, the parsed file, or the
            path to it, where two records on one reading must agree. ``favorite``,
            an older name of ``star``, is read too. A path ending in ``.csv``
            is read as a table.
        mode: ``"merge"`` (the default) or ``"replace"``.

    Returns:
        An [`AnnotationsWriteResult`][scanpath_studio.api.AnnotationsWriteResult]:
            how many readings were written, how many are annotated now, and the
            ones the dataset does not have.

    Raises:
        StoredDatasetNotFoundError: No saved, built-in or public dataset has
            this name. A ``LookupError``.
        ValueError: ``mode`` is neither ``"merge"`` nor ``"replace"``; the
            annotations are not in a form above (a missing id column, a star
            that is not true or false, two rows on one reading with different
            notes); ``"replace"`` names no reading the dataset has; or the saved
            work can't be read or was written by another version. Nothing is
            saved then.
        TypeError: ``annotations`` is none of the forms above.
        RuntimeError: Saving is turned off (``SCANPATH_STUDIO_PERSIST=0``).
        OSError: The dataset is the bundled demo, whose readings are read from
            its sample data, and that is not downloaded yet and the download
            failed (see
            [`load_sample_data`][scanpath_studio.api.load_sample_data]).
            Nothing is saved then.

    Examples:
        ```python
        words, fixations = sps.load_scanpath_data(
            "pilot3/ia_report.csv", "pilot3/fixation_report.csv", names="canonical"
        )
        counts = fixations.groupby(["participant_id", "trial_id"]).size()
        flagged = counts[counts < 20].reset_index()[["participant_id", "trial_id"]]
        flagged["tags"] = "Few fixations"
        result = sps.write_annotations("Pilot 3", flagged)
        print(result.written, "readings tagged;", len(result.unknown), "not found")
        ```
    """
    from .dataio import persistence as _persistence

    if mode not in ("merge", "replace"):
        raise ValueError(f"mode must be 'merge' or 'replace', not {mode!r}.")
    if not _persistence.persistence_enabled("http://localhost"):
        raise RuntimeError(
            f"Saving is turned off ({_persistence.PERSIST_ENV_VAR}=0), so the app "
            "would not see the annotations. Unset it to write them."
        )
    incoming, parts = _annotation_entries(annotations)
    done = _persistence.write_stored_annotations(
        dataset,
        incoming,
        replace=parts if mode == "replace" else (),
        builtin_frames=_builtin_frames,
    )
    return AnnotationsWriteResult(
        dataset=done.shown,
        written=len(done.known),
        annotated=len(done.after),
        unknown=pd.DataFrame(
            [_reading_ids(key) for key in done.unknown],
            columns=["participant_id", "trial_id", "screen_id"],
            dtype=object,
        ),
        unknown_items=pd.DataFrame(
            [{**_reading_ids(item.key), **item.mark} for item in done.left_out],
            columns=[
                "participant_id",
                "trial_id",
                "screen_id",
                "fixation_id",
                "eye",
                "word_id",
            ],
            dtype=object,
        ),
    )


def add_annotations(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    annotations: pd.DataFrame | list[dict[str, Any]] | dict[str, Any] | str | Path,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Put the flags and tags of an annotations file on the tables, for a figure
    to mark or hide the annotated fixations and words.

    Each table gains ``annotation_flagged`` (true or false) and
    ``annotation_tags`` (text, separated by ``;``), the columns an
    [`export_bundle`][scanpath_studio.api.export_bundle] table has. A figure
    reads them for the ``"flagged"`` and ``"tagged"`` rules of
    ``fixation_flags`` and for ``highlight_column="annotation_flagged"`` or
    ``"annotation_tags"``.

    Args:
        words: The words table, of one trial or many.
        fixations: The fixations table.
        annotations: The app's exported annotations (🗂️ **Data** →
            **Annotations → Export**), in any form
            [`write_annotations`][scanpath_studio.api.write_annotations] takes.

    Returns:
        The words and the fixations, each a copy with the two columns.

    Raises:
        ValueError: The annotations are not in a form ``write_annotations`` takes.
        TypeError: ``annotations`` is none of those forms.

    Examples:
        ```python
        words, fixations = sps.add_annotations(
            words, fixations, "pilot_3_annotations.json"
        )
        fig = sps.plot_scanpath(
            words,
            fixations,
            fixation_flags={"tagged": {"mode": "Highlight", "tags": ["Regression"]}},
            highlight_column="annotation_flagged",
        )
        ```
    """
    store = _annotation_entries(annotations)[0]
    words, word_names = named_in(words, "words", optional=True)
    fixations, fix_names = named_in(fixations, "fixations", optional=True)
    return (
        named_out(
            with_columns(annotated_table(WORDS, words, store)), "words", word_names
        ),
        named_out(
            with_columns(annotated_table(FIXATIONS, fixations, store)),
            "fixations",
            fix_names,
        ),
    )


def _reading_ids(key: tuple[str, ...]) -> dict[str, str | None]:
    """An annotation's reading key by column, the screen blank on a trial."""
    return {
        "participant_id": key[0],
        "trial_id": key[1],
        "screen_id": key[2] if len(key) > 2 else None,
    }


def app_link(
    dataset: str,
    participant: str | None = None,
    trial: str | None = None,
    *,
    screen: str | None = None,
    port: int = 8501,
    animate: bool = False,
    match: str | None = None,
    match_view: str | None = None,
    match_columns: int | None = None,
    match_selected: bool | None = None,
    trial_summary_fields: Sequence[str] | None = None,
    link_params: Mapping[str, str] | None = None,
    illustration: bool = False,
    eye: str | None = None,
    **figure_options: Any,  # noqa: ANN401 — figure options take values of many types
) -> str:
    """A link that opens the local app on a dataset, a reading and a figure.

    The link names the dataset as the app's dataset list shows it, the reading by
    its participant and trial IDs, and the figure by the options
    [`plot_scanpath`][scanpath_studio.api.plot_scanpath] takes, written as 🔗
    **Share → Link** writes the same view. Open it in a browser while the app runs
    on this computer (``scanpath-studio`` serves it at ``localhost:8501``), or let
    ``scanpath-studio open`` start the app and open it. The dataset is one added in
    the app or with [`add_dataset`][scanpath_studio.api.add_dataset], or one the
    app has itself: the sample data or a public corpus, named as its list shows
    it. The same as ``scanpath-studio open --print``.

    For a dataset saved on this computer the link also carries its share ID and
    a digest of its tables, as Share's does, so the app checks it is the same
    data. A script reads the saved tables to compute the digest. The
    versioned links from **Share → Code** already carry the sender's
    dataset reference, exact reading IDs and the defaults for omitted
    settings. Without a version, omitted settings keep their values in the
    app. The app reports a missing dataset when it opens the link.

    Args:
        dataset: The dataset's name in the app's dataset list, ignoring case.
        participant: The participant ID. Without it, a trial ID that only one
            participant has still opens that reading.
        trial: The trial ID. Without it, the app opens the participant's first
            trial, or the reading it last showed.
        screen: The screen ID of a trial recorded over several screens.
        port: The port the app listens on.
        animate: Open the replay instead of the static figure.
        match: Open the **Comparisons** subtab with this *Match field*: a
            column as the dataset names it (one kept with ``add_dataset``'s
            ``keep_columns``, say), or ``"same_text"`` / ``"same_participant"``
            for the two choices before the columns, which a dataset offers
            when it maps a Text ID. The link opens in Full,
            the only mode with that subtab. A field the dataset doesn't offer
            is ignored with a notice.
        match_view: The Comparisons subtab's *View* for ``match``: ``"grid"``
            (the default) or ``"overlay"``, every match on one figure.
        match_columns: Panels per row in the Comparisons grid for ``match``,
            1 to 4 (its *Columns*).
        match_selected: Whether the Comparisons grid for ``match`` draws the
            selected trial as its first panel, before the trials that match it
            (its *Show selected trial*, off by default).
        trial_summary_fields: The fields the trial summary above the plot
            shows, in order, by the app's field names: canonical columns
            such as ``"participant_id"`` or ``"text_id"``, other columns as
            the dataset names them, and summary fields such as
            ``"@fixation_count"``. ``[]`` shows none. A field the dataset
            lacks is left out.
        link_params: Additional **Share → Link** parameters as unescaped
            strings. **Share → Code** fills these in, including the version
            of the defaults and any explicitly compared readings. For example,
            ``{"compare": "p08:t12", "cmp_screen": "Questions"}`` adds a
            second reading from this dataset. Use ``match`` for the separate
            Comparisons subtab. Named figure options take precedence.
        illustration: The *Illustration* design, as ``plot_scanpath`` takes it;
            an option given beside it wins.
        eye: One eye, ``"L"`` or ``"R"``, of a recording with both: the app's
            *Eye* filter (``None`` or ``"Both"`` for every eye).
        **figure_options: Figure options, as ``plot_scanpath`` takes them, with
            its ``fixation_index_range`` and ``illustration_label``, plus ``palette``
            and the replay's ``anim_grid_step_ms``, ``anim_max_frames``,
            ``grow_fixations``, ``fade_fixations``, ``grow_start``,
            ``fade_opacity``, ``trail_fixations``, ``trail_length``,
            ``gaze_spotlight``, ``spotlight_size``, ``spotlight_shade``,
            ``estimate_onsets``, ``fixation_gap_ms``, ``playback_speed`` and ``autoplay``. ``None`` leaves the app's own
            value, except where it is a choice of its own (``heatmap_metric``
            counts fixations, ``fixation_flags`` turns them off). A link carries
            no file, so ``stimulus_image`` and its size and origin are
            refused (``show_stimulus_image=True`` draws the dataset's own
            pages). The app takes title and caption patterns in ``link_params``
            instead of literal ``title`` and ``caption`` options.

    Returns:
        The link, ``http://localhost:<port>/?…``.

    Raises:
        TypeError: An option a link can't carry, or no figure option at all. A
            ``match`` that is not a string.
        ValueError: An empty dataset name or ``match``, a screen without a
            trial, a port outside 1–65535, an unknown link parameter or a
            setting the app would ignore or clamp. For a versioned Share
            link the app checks the settings as it opens the view and warns
            about each invalid value.

    Examples:
        ```python
        sps.add_dataset("Pilot 3", words="ia.csv", fixations="fixations.csv")
        url = sps.app_link("Pilot 3", "p07", "t12", show_heatmap=True)
        import webbrowser; webbrowser.open(url)
        ```
    """
    from .dataio import persistence as _persistence
    from .figures.view_links import (
        LinkSource,
        checked_link_params,
        link_query,
        local_url,
        reading_id,
    )
    from .figures.view_request import ViewRequest
    from .shared.session_keys import (
        PARAM_DATASET_DIGEST,
        PARAM_DATASET_ID,
        PARAM_LINK_DEFAULTS,
    )

    options = (
        {**ILLUSTRATION_PRESET, **figure_options}
        if illustration
        else dict(figure_options)
    )
    if "palette" in options:
        options["palette"] = resolve_palette(options["palette"])
    check_colorscales(options)
    # A recipient's local dataset of the same name may be a different
    # recording. Keep the sender's identity so the app makes Share's check.
    shared = checked_link_params(link_params)
    from_share = PARAM_LINK_DEFAULTS in shared
    pinned_id = shared.pop(PARAM_DATASET_ID, None)
    pinned_digest = shared.pop(PARAM_DATASET_DIGEST, None)
    saving = not (
        from_share or pinned_id or pinned_digest
    ) and _persistence.persistence_enabled("http://localhost")
    reference = _persistence.stored_dataset_reference(dataset) if saving else None
    shown, share_id, digest = reference or (dataset, pinned_id, pinned_digest)
    query = link_query(
        ViewRequest(
            mode=Mode.from_flags(animate=animate, compare=False),
            participant=reading_id(participant, from_share=from_share),
            trial=reading_id(trial, from_share=from_share),
            screen=reading_id(screen, from_share=from_share) or None,
            settings=options,
            eye=_data.eye_named(eye),
        ),
        LinkSource(shown, share_id, digest),
        match=match,
        match_view=match_view,
        match_columns=match_columns,
        match_selected=match_selected,
        trial_summary_fields=trial_summary_fields,
        shared=shared,
        aliases=_persistence.stored_dataset_aliases() if saving else None,
    )
    return local_url(query, port)


def _condition_fields(frames: dict[str, Any], schemas: dict[str, Any]) -> list[str]:
    """The trial conditions a dataset offers as filters, as ➕ Add dataset
    picks them: every column the optional-field registry calls a trial-level
    "meta" field that the tables kept and the mapping did not use."""
    mapped = {
        str(column)
        for schema in schemas.values()
        if schema
        for value in column_fields(schema).values()
        if value
        for column in (value if isinstance(value, (list, tuple)) else [value])
    }
    fields: list[str] = []
    for registry, table in (
        (_data.WORD_OPTIONAL_FIELDS, "words"),
        (_data.FIX_OPTIONAL_FIELDS, "fixations"),
    ):
        frame = frames.get(table)
        if frame is None:
            continue
        for source, dest, _kind, category in registry:
            if (
                category == "meta"
                and source not in mapped
                and dest in frame.columns
                and dest not in fields
            ):
                fields.append(dest)
    return fields


def version_info() -> BuildInfo:
    """Return version and installation details without a network request.

    The same is in the app's Help → About & citation, and in ``scanpath-studio version``.

    | Field | What it holds |
    | --- | --- |
    | ``version`` | ``scanpath_studio.__version__``: the release itself (``"0.35.0"``), or between releases a PEP 440 version that sorts after it. ``"0.35.0.post3+g8f18219"`` is three commits after v0.35.0, at commit ``8f18219``; it ends ``.dirty`` with uncommitted changes |
    | ``release`` | The release it descends from (``scanpath_studio.__release__``) |
    | ``channel``, ``docs_url`` | ``"stable"`` or ``"dev"`` and the matching documentation URL |
    | ``distance`` | The commits since, ``None`` when unknown |
    | ``commit``, ``dirty`` | The commit, and whether there were uncommitted changes |
    | ``source`` | How it was worked out: ``"checkout"`` (``git describe``), ``"stamp"`` (a desktop bundle's build stamp), ``"vcs"`` (a ``pip install git+…``) or ``"release"`` |

    Returns:
        The build, as a `BuildInfo`. Its ``describe()`` says it in a sentence.
    """
    from .shared.build_info import build_info

    return build_info()


def check_for_updates(timeout: float = 5.0) -> UpdateCheck:
    """Check GitHub for a newer release.

    The one call here that uses the network, and only when made. It reads the latest
    release from ``api.github.com`` (drafts and pre-releases excluded), compares it with
    [`version_info`][scanpath_studio.api.version_info], and never raises. The same check
    is available under Help → About & citation → App details → *Check for updates* in a
    local install or the desktop app, and from ``scanpath-studio version --check``.

    | Field | What it holds |
    | --- | --- |
    | ``status`` | ``"up_to_date"``, ``"update_available"``, ``"ahead"`` (a development build past the latest release) or ``"error"`` (offline, no answer within ``timeout`` seconds, rate-limited, …) |
    | ``message`` | The status, in a sentence |
    | ``command`` | With an update available, the shell command that updates this install: ``pip install -U scanpath-studio``, ``uv tool upgrade scanpath-studio``, ``git pull``, … |
    | ``latest.url`` | The release notes |
    | ``download`` | In the desktop app, the archive for this computer |

    Args:
        timeout: How long to wait for GitHub, in seconds.

    Returns:
        The answer, as an `UpdateCheck`.
    """
    from .shared.updates import check_for_updates as _check

    return _check(timeout)


def cite(format: str = "bibtex", corpus: str | None = None) -> str:
    """Return a citation for Scanpath Studio and, optionally, a public corpus.

    The same entries as the app's Help → About & citation and *Cite* buttons, and
    ``scanpath-studio cite``. Every figure, replay and page `save_figure` writes
    also carries the citation in its file metadata.

    ```python
    print(sps.cite())                       # BibTeX
    print(sps.cite("apa", corpus="onestop"))  # APA, plus OneStop's reference
    ```

    Args:
        format: ``"bibtex"``, ``"apa"``, ``"ris"`` (Zotero, Mendeley, EndNote),
            ``"csl-json"``, or ``"credit"`` — one sentence to paste into a figure
            caption.
        corpus: A public corpus, such as ``"onestop"``, to add
            its citation after the software's; ``None`` for the software alone. An
            unknown name's error lists them all.

    Returns:
        The citation as text (APA without Markdown).

    Raises:
        ValueError: For an unknown ``format`` or ``corpus``.
    """
    from .shared.citation import cite as _cite

    return _cite(format, corpus)
