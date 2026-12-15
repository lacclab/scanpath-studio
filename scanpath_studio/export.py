"""Configurable bulk export of figures and tabular data for filtered trials.

This module powers the "Bulk export" button. Users pick which artifacts they
want per trial (PNG, SVG, JSON plot config, fixations CSV/Parquet, per-word
measures CSV/Parquet), or each table once with every trial stacked in it
(*Combine all trials into one file*). Everything is packaged into a
single zip archive with a clean folder structure:

    bulk_export_<timestamp>.zip
    ├─ per_trial/
    │  ├─ <participant>__<trial>/
    │  │  ├─ figure.png
    │  │  ├─ figure.svg
    │  │  ├─ layers/                 (optional)
    │  │  │  ├─ word_boxes.svg
    │  │  │  ├─ fixations.svg
    │  │  │  ├─ saccades.svg
    │  │  │  └─ …                    (one per visible layer)
    │  │  ├─ plot_config.json
    │  │  ├─ fixations.csv (and/or .parquet)
    │  │  └─ measures.csv (and/or .parquet)
    │  ├─ ...
    ├─ aggregate/                 (combined tables, instead of the per-trial ones)
    │  ├─ all_fixations.csv (and/or .parquet)
    │  └─ all_measures.csv (and/or .parquet)
    └─ annotations.json          (optional)
"""

from __future__ import annotations

import io
import json
import re
import struct
import zipfile
import zlib
from collections.abc import Callable, Generator, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager, nullcontext, suppress
from contextvars import copy_context
from dataclasses import KW_ONLY, dataclass, field, replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path, PurePosixPath
from time import localtime, perf_counter
from typing import TYPE_CHECKING, Any, assert_never, cast

import pandas as pd

from . import chart_axes, dataset_credit
from .aggregation import (
    derived_tables,
    reader_summary_table,
)
from .citation import CORPORA, CREDIT_LINE, cite, corpus_for, software_apa
from .column_names import (
    ColumnNames,
    across_tables,
    as_written,
    columns_manifest,
    dictionary_lines,
    table_figure_labels,
    written_columns,
)
from .constants import CITATION, builtin_token, computed_measures_enabled
from .data import (
    brought_reading_measures,
    compute_word_metrics,
    frame_fingerprint,
    frames_held,
    shareable_frame,
    text_column,
    vouch_for_frames,
    with_onset_provenance,
)
from .export_dictionary import R_IMPORT, CsvDictionary
from .export_formats import (
    TABLE_FORMAT_LABELS,
    TABLE_FORMATS,
    ExportTableFormat,
    TableFileFormat,
    table_files,
)
from .export_formats import table_format as as_table_format
from .export_png import MAX_RGBA_PIXELS, compact_png
from .export_status import ExportStage, StatusCallback, emit_status
from .fields import panel_field
from .figure_fields import accepted
from .figure_style import (
    DEFAULT_CAPTION_COLOR,
    DEFAULT_CAPTION_FONT_SIZE,
    DEFAULT_PALETTE,
    DEFAULT_TITLE_FONT_SIZE,
    PLOTLY_CONFIG,
    PRINT_DPI_BOUNDS,
    PRINT_WIDTH_BOUNDS,
    UNIFORM_COLOR_FIELD,
)
from .file_citation import stamp as stamp_citation
from .file_citation import stamp_html
from .icons import ICONS
from .illustration import illustration_reasons, resolve_label_reasons
from .metadata import Grain
from .multipart import (
    SCREEN_ID,
    SCREEN_INDEX,
    part_catalog,
    screen_canvas_size,
    screen_rows,
)
from .plot_config import render_plot_config
from .plots import (
    SCANPATH_LAYER_ORDER,
    FigureSettings,
    category_vocabulary,
    make_scanpath_figure,
    plotly_literal,
    reading_stimulus_image,
    split_scanpath_layers,
    stimulus_image_settings,
)
from .progress import report as report_progress
from .readings import extract_trial

if TYPE_CHECKING:
    from os import PathLike
    from types import ModuleType

    import plotly.graph_objects as go

    from .experimental_setup import SetupSnapshot
    from .export_archive import DiskBundle
    from .export_retry import RetryPlan, UnitRetry
    from .metadata import MetadataTable
    from .widget_model import ModelMenu

    #: Draws one figure: ``(figure, format, width, height, scale) -> bytes``.
    _Renderer = Callable[[go.Figure, str, int, int, float], bytes]
    #: A built reading figure and the settings it was drawn with.
    _BuiltFigure = tuple[go.Figure, FigureSettings]
    #: One reading's word, fixation and raw-gaze tables.
    _Frames = tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]


def _local_stamp() -> str:
    """Now in this computer's local time, with its UTC offset said:
    ``2026-10-06 21:21:01 (UTC+03:00)``."""
    now = datetime.now().astimezone()
    offset = now.strftime("%z")
    return f"{now:%Y-%m-%d %H:%M:%S} (UTC{offset[:3]}:{offset[3:]})"


# --- A raster figure's print size --------------------------------------------
#: The units a print width is given in → millimetres per unit.
PRINT_UNITS = {"mm": 1.0, "in": 25.4}
#: The resolution a print width is drawn at when none is named.
DEFAULT_PRINT_DPI = 300
#: What the app's Export → Current figure PNG is drawn at without a print width
#: (`tabs._PNG_EXPORT_SCALE`): three pixels per figure pixel.
SCREEN_PNG_SCALE = 3


def print_width_px(width: float, unit: str = "mm", dpi: int = DEFAULT_PRINT_DPI) -> int:
    """The pixel width of a raster figure ``width`` ``unit`` wide at ``dpi``:
    180 mm at 600 dpi is 4,252 px."""
    if unit not in PRINT_UNITS:
        raise ValueError(f"Unknown width unit {unit!r}; use 'mm' or 'in'.")
    if not width or width <= 0 or not dpi or dpi <= 0:
        raise ValueError("A print width and its dpi must both be positive.")
    low, high = PRINT_WIDTH_BOUNDS
    if not low <= float(width) <= high:
        raise ValueError(f"A print width must be {low:g}–{high:g} {unit}.")
    low, high = PRINT_DPI_BOUNDS
    if not low <= float(dpi) <= high:
        raise ValueError(f"A print dpi must be {low}–{high}.")
    return max(1, round(float(width) * PRINT_UNITS[unit] / 25.4 * float(dpi)))


def print_scale(
    figure_width: int, width: float, unit: str = "mm", dpi: int = DEFAULT_PRINT_DPI
) -> float:
    """The ``scale`` that draws a ``figure_width``-px figure ``width`` ``unit``
    wide at ``dpi`` (the height follows the figure's own aspect)."""
    return print_width_px(width, unit, dpi) / float(figure_width)


def png_save_kwargs(
    width: float | None, unit: str = "mm", dpi: int | None = None
) -> dict[str, Any]:
    """The `api.save_figure` keywords that write the PNG Export → *Current
    figure* writes: the print width at its dpi, else the screen size at
    `SCREEN_PNG_SCALE` — so Share → Code writes the same pixel size."""
    if not width:
        return {"scale": SCREEN_PNG_SCALE}
    return {f"width_{unit}": float(width), "dpi": int(dpi or DEFAULT_PRINT_DPI)}


def set_png_dpi(path: str | PathLike[str], dpi: int) -> None:
    """Stamp ``dpi`` into a PNG's header (``pHYs``), so a layout program
    places it at its print size. The pixels are untouched."""
    path = Path(path)
    path.write_bytes(png_with_dpi(path.read_bytes(), dpi))


def png_with_dpi(data: bytes, dpi: int) -> bytes:
    """``data`` with a ``pHYs`` chunk for ``dpi`` before its image data,
    replacing one already there. Every other chunk, the compressed pixels
    included, is copied byte for byte, so stamping costs no re-encoding and
    leaves the image's own compression to `export_png.compact_png`."""
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("not a PNG")
    per_metre = int(dpi / 0.0254 + 0.5)
    body = struct.pack(">IIB", per_metre, per_metre, 1)
    chunk = (
        struct.pack(">I", len(body))
        + b"pHYs"
        + body
        + struct.pack(">I", zlib.crc32(b"pHYs" + body) & 0xFFFFFFFF)
    )
    parts, offset, placed = [data[:8]], 8, False
    while offset + 8 <= len(data):
        kind = data[offset + 4 : offset + 8]
        end = offset + 12 + int.from_bytes(data[offset : offset + 4], "big")
        if kind != b"pHYs":
            if kind == b"IDAT" and not placed:
                parts.append(chunk)
                placed = True
            parts.append(data[offset:end])
        offset = end
    if not placed:
        raise ValueError("no IDAT chunk")
    return b"".join(parts)


# --- Customizable export paths -----------------------------------------------
# Names the tool chooses are rarely how a user organizes figures for a paper, so
# the path of every artifact is a *pattern* over the trial's own fields, and a
# batch can be dropped straight into an existing folder structure.
DEFAULT_PATH_PATTERN = "per_trial/{participant_id}__{trial_id}/{artifact}.{ext}"
# A figure pulled into a paper or a slide loses its provenance the moment it
# leaves the app, so it can carry its own title and caption. Same substitution
# as the path patterns; empty means "no title / no caption".
DEFAULT_TITLE_PATTERN = "{participant_id} · {trial_id}"
DEFAULT_CAPTION_PATTERN = "{text_id} · {n_fixations} fixations · {settings}"


@dataclass(frozen=True)
class AllTrials:
    """Every trial the bundle is given.

    Attributes:
        ignore_filters: In the app, the whole dataset rather than the trials
            the filters keep; the README says which.
    """

    ignore_filters: bool = False


@dataclass(frozen=True)
class OneTrial:
    """One participant's reading of one trial.

    Attributes:
        participant: The participant id. ``None`` (nothing picked) matches no
            trial, as in every scope.
        trial: The trial id.
    """

    participant: str | None
    trial: str | None


@dataclass(frozen=True)
class OneParticipant:
    """Every trial one participant read.

    Attributes:
        participant: The participant id.
    """

    participant: str | None


@dataclass(frozen=True)
class OneText:
    """Every reading of one text.

    Attributes:
        text: The text id: its ``unique_text_id`` where the trials carry one,
            else its ``text_id``.
    """

    text: str | None


#: Which trials of the given frames a bundle covers.
Scope = AllTrials | OneTrial | OneParticipant | OneText


def scoped_trials(combos: pd.DataFrame, scope: Scope) -> pd.DataFrame:
    """The rows of ``combos`` (one per trial) that ``scope`` covers. Ids compare
    as text; a scope naming nothing covers nothing."""
    match scope:
        case AllTrials():
            return combos
        case OneTrial(participant=participant, trial=trial):
            required = {"participant_id": participant, "trial_id": trial}
        case OneParticipant(participant=participant):
            required = {"participant_id": participant}
        case OneText(text=text):
            text_col = text_column(combos)
            if text_col is None:
                return combos.iloc[0:0]
            required = {text_col: text}
        case _:
            assert_never(scope)
    for column, value in required.items():
        if column not in combos or value is None or value == "":
            return combos.iloc[0:0]
        keep: pd.Series = combos[column].notna() & combos[column].astype(str).eq(
            str(value)
        )
        combos = combos[keep]
    return combos


@dataclass
class ExportOptions:
    """What an export bundle holds: the choices of the app's **Export bundle**.

    By default a bundle holds a PNG and an SVG of every trial's figure and its
    settings file, and no tables.

    Attributes:
        include_png: A PNG of each figure.
        include_svg: An SVG of each figure.
        include_pdf: A PDF of each figure.
        include_html: An interactive HTML page of each figure. It needs no
            browser to build; PNG, SVG, PDF and TIFF need Chrome, Chromium or
            Edge.
        include_plot_config: Each figure's settings file, ``plot_config.json``,
            which reopens the figure in the app.
        include_annotations: The exported trials' favorites, tags and notes as
            one ``annotations.json``, the file 🗂️ Data → Annotations imports.
            Off by default, since notes can be personal.
        include_fixations: Each trial's fixations table.
        include_raw_gaze: Each trial's raw gaze samples, as recorded.
        include_measures: Each trial's words table with the reading measures
            the dataset brought. The bundle computes none.
        include_analysis_family: The app's computed measures, where they are
            enabled.
        combine_trials: Write each table once, every exported trial in it, as
            ``aggregate/all_<table>``, instead of one file per trial.
        separable_layers: Also write each layer of a figure (word boxes,
            fixations, saccades, heatmap, labels, stimulus image) as its own
            file under ``layers/``, in the chosen formats other than HTML, or
            SVG when there are none.
        table_format: ``"csv"``, ``"parquet"`` or ``"both"``.
        png_scale: The PNG and TIFF scale factor, 1 to 4, when no print width
            is set.
        path_pattern: Where each file goes in the ZIP. ``{artifact}`` and
            ``{ext}`` name the file; every other placeholder is a trial's field,
            such as ``{participant_id}``, or a metadata field, such as
            ``{trials.condition}``.
        title_pattern: A title drawn on each figure, with the same
            placeholders. Empty for none.
        caption_pattern: A caption, likewise.
        dataset_name: What ``{dataset_name}`` stands for, and the dataset the
            README names. ``"Sample data"``, the name the app's dataset list
            gives the sample data, also cites the corpus it comes from, unless
            a dataset of yours saved on this computer has that name.
        metadata_fields: The participant metadata fields written to
            ``metadata/participants.*``: ``None`` for every field, a tuple for
            those (beside the participant id), an empty tuple to leave the table
            out. Reader attributes can identify a person, so each field can be
            left out.
        trial_metadata_fields: The same for the trial metadata table.
        text_metadata_fields: The same for the text metadata table.
        html_self_contained: HTML figures embed the plotting library, so they
            open offline, about 4.8 MB larger each, instead of loading it from
            cdn.plot.ly.
        scope: The trials the bundle covers:
            [`AllTrials`][scanpath_studio.export.AllTrials],
            [`OneTrial`][scanpath_studio.export.OneTrial],
            [`OneParticipant`][scanpath_studio.export.OneParticipant] or
            [`OneText`][scanpath_studio.export.OneText].
        screens: Which screens of a multipart trial go in, by screen id, one
            id across trials (OneStop's ``"Paragraph"``). ``None`` for every
            screen; a trial showing none of them is left out.
        compact_pngs: Compress PNG figures and layers losslessly: the same
            pixels in a smaller file, for a slower build.
        print_width_mm: Size each PNG, TIFF, SVG and PDF figure to this print
            width in mm. ``None`` keeps each figure's own size.
        print_dpi: The PNG and TIFF resolution at ``print_width_mm``.
        include_tiff: A TIFF of each figure.
    """

    include_png: bool = True
    include_svg: bool = True
    include_pdf: bool = False
    include_html: bool = False
    include_plot_config: bool = True
    include_annotations: bool = False
    include_fixations: bool = False
    include_raw_gaze: bool = False
    include_measures: bool = False
    include_analysis_family: bool = False
    combine_trials: bool = False
    separable_layers: bool = False
    table_format: ExportTableFormat = "csv"
    png_scale: int = 2
    path_pattern: str = DEFAULT_PATH_PATTERN
    title_pattern: str = ""
    caption_pattern: str = ""
    dataset_name: str = ""
    metadata_fields: tuple[str, ...] | None = None
    trial_metadata_fields: tuple[str, ...] | None = None
    text_metadata_fields: tuple[str, ...] | None = None
    html_self_contained: bool = False
    scope: Scope = AllTrials()
    screens: tuple[str, ...] | None = None
    compact_pngs: bool = False
    print_width_mm: float | None = None
    print_dpi: int = DEFAULT_PRINT_DPI
    include_tiff: bool = False

    def metadata_fields_for(self, grain: Grain) -> tuple[str, ...] | None:
        """The fields of the attached ``grain`` table the bundle carries."""
        match grain:
            case Grain.PARTICIPANT:
                return self.metadata_fields
            case Grain.TRIAL:
                return self.trial_metadata_fields
            case Grain.TEXT:
                return self.text_metadata_fields
            case _:
                assert_never(grain)

    @property
    def export_unfiltered(self) -> bool:
        """Whether the bundle covers the whole dataset, ignoring the trial filters."""
        return isinstance(self.scope, AllTrials) and self.scope.ignore_filters

    def image_scale(self, fmt: str, width: int) -> float:
        if fmt in {"png", "tiff"}:
            if self.print_width_mm is None:
                return self.png_scale
            return print_scale(width, self.print_width_mm, "mm", self.print_dpi)
        if fmt == "pdf" and self.print_width_mm is not None:
            return self.print_width_mm / 25.4 * 96 / width
        return 1

    def any_table(self) -> bool:
        return (
            self.include_fixations
            or self.include_raw_gaze
            or self.include_measures
            or self.include_analysis_family
        )

    def table_formats(self) -> list[TableFileFormat]:
        return table_files(self.table_format)

    def figure_formats(self) -> list[str]:
        formats: list[str] = []
        if self.include_png:
            formats.append("png")
        if self.include_tiff:
            formats.append("tiff")
        if self.include_svg:
            formats.append("svg")
        if self.include_pdf:
            formats.append("pdf")
        if self.include_html:
            formats.append("html")
        return formats

    def raster_formats(self) -> list[str]:
        """Figure formats that need Kaleido/Chrome (everything but HTML)."""
        return [f for f in self.figure_formats() if f != "html"]

    def layer_formats(self) -> list[str]:
        """Formats for the per-layer breakdown — the selected non-HTML
        figure formats, or SVG when none was picked (vectors suit Illustrator).
        Empty when separable layers are off."""
        if not self.separable_layers:
            return []
        return self.raster_formats() or ["svg"]

    def needs_figure(self) -> bool:
        """Whether the export builds each trial's figure at all (combined figure
        formats, or the per-layer breakdown)."""
        return bool(self.figure_formats()) or self.separable_layers

    def needs_kaleido(self) -> bool:
        """Whether any figure render goes through Kaleido/Chrome (combined raster
        formats, or per-layer non-HTML formats)."""
        return bool(self.raster_formats()) or bool(self.layer_formats())


@dataclass
class ExportProgress:
    total_trials: int
    finished_trials: int = 0
    errors: list[str] = field(default_factory=list)
    # What the build produced, for the summary under it — every file in
    # the zip, and the figure files (combined figures and per-layer files)
    # written and failed, one per format per trial.
    files_written: int = 0
    figures_written: int = 0
    figures_failed: int = 0
    trials_skipped: int = 0
    retryable_figures: int = 0


@dataclass(frozen=True)
class ExportSummary:
    """How a finished bundle reads — ``level`` is ``"success"``, ``"warning"``
    (some of it failed) or ``"error"`` (figures were asked for and none was
    made), and ``expand_errors`` opens the error list for the last."""

    level: str
    message: str
    expand_errors: bool


#: Session key of the current figure's *Self-contained HTML* choice — the figure's
#: and the replay's HTML follow it; the bundle asks its own
#: (``<key_prefix>_html_self_contained``).
HTML_SELF_CONTAINED_KEY = "export_html_self_contained"


def html_plotlyjs(*, self_contained: bool) -> bool | str:
    """``to_html``'s ``include_plotlyjs`` for a downloaded HTML file: the
    library embedded (opens offline), or loaded from cdn.plot.ly when opened."""
    return True if self_contained else "cdn"


def missing_browser_note(*, static_formats: bool) -> str:
    """The bundle's browser prerequisite, when it is unmet, else ``""``.

    The bundle draws PNG, SVG and PDF through Kaleido on the server, which
    needs Chrome, Chromium or Edge there; the current figure's PNG and SVG are
    saved by the reader's own browser and need none. Saying so up front keeps a
    machine without a browser from building a zip of failures. Asked only when
    ``static_formats`` are picked.
    """
    if not static_formats:
        return ""
    from .animation_export import chrome_available

    if chrome_available():
        return ""
    return (
        "PNG, SVG and PDF bundle figures need Chrome, Chromium or Edge on the "
        "computer running Scanpath Studio, and none was found. Pick **HTML**, "
        "which needs no browser, or install one. The PNG and SVG downloads of the "
        "current figure use your own browser."
    )


def summarize_export(progress: ExportProgress, size_bytes: int) -> ExportSummary:
    """What a built bundle holds and what failed, in one line.

    A generic "Ready" over a zip whose figures all failed would read as a
    success, with the failures one click away in an expander. The line counts
    what was made and what wasn't; a build whose requested figures all failed
    is an error, with its list open. The zip stays downloadable either way —
    the files it does hold are good.
    """

    def plural(n: int, word: str) -> str:
        return f"{n:,} {word}{'' if n == 1 else 's'}"

    parts = [
        f"{plural(progress.files_written, 'file')} · {size_bytes / 1_048_576:.1f} MB"
    ]
    asked = progress.figures_written + progress.figures_failed
    if asked:
        parts.append(f"{progress.figures_written:,} of {plural(asked, 'figure')} made")
    if progress.figures_failed:
        parts.append(f"{progress.figures_failed:,} failed")
    if progress.trials_skipped:
        parts.append(f"{plural(progress.trials_skipped, 'trial')} skipped (no data)")
    message = " · ".join(parts)
    if asked and not progress.figures_written:
        return ExportSummary(
            "error",
            f"No figures were made · {message}. The errors are listed below.",
            True,
        )
    if progress.errors:
        return ExportSummary("warning", f"Partly built · {message}", False)
    return ExportSummary("success", f"Ready · {message}", False)


def _safe_id(text: str) -> str:
    return "".join(c if c.isalnum() or c in "-_." else "_" for c in str(text))


# Placeholders every pattern gets on top of the trial's own columns.
_PATTERN_EXTRA_FIELDS = (
    "artifact",
    "ext",
    "n_fixations",
    "n_words",
    "reading_time_s",
    "settings",
)
_PLACEHOLDER_RE = re.compile(r"\{([^{}]*)\}")


def _settings_summary(settings: dict[str, Any]) -> str:
    """A one-line description of the settings that produced the figure."""
    layers = [
        name
        for name, key in (
            ("boxes", "show_words"),
            ("text", "show_word_labels"),
            ("fixations", "show_fixations"),
            ("saccades", "show_saccades"),
            ("heatmap", "show_heatmap"),
            ("raw gaze", "show_raw_gaze"),
        )
        if settings.get(key)
    ]
    parts = [f"layers: {', '.join(layers) or 'none'}"]
    color_by = settings.get("color_by")
    if color_by and color_by != UNIFORM_COLOR_FIELD:
        parts.append(f"color by {color_by}")
    palette = settings.get("palette", DEFAULT_PALETTE)
    if palette and palette != DEFAULT_PALETTE:
        parts.append(f"{palette} palette")
    return " · ".join(parts)


#: The fields that can hold *two* values at once, because an overlay
#: draws two readings into one frame. Each gains an ``_a`` / ``_b`` variant.
PAIRED_PATTERN_FIELDS = ("dataset_name", "participant_id", "trial_id", "text_id")

#: The tables a pattern can name a field of, as ``{table.field}``, and
#: the heading each gets in the *Available fields* list. The metadata tables
#: plus the two data tables' saved fields; a qualified name is what tells two
#: tables' ``font_size`` apart, and what keeps them out of the plain list.
TABLE_PATTERN_LABELS = {
    "participants": "Participants table",
    "trials": "Trials table",
    "texts": "Texts table",
    "fixations": "Fixations table",
    "words": "Words table",
}

#: Columns a data table always carries or the app derives — the trial's own
#: identity, geometry and timing, which the plain fields already cover or which
#: are not one value per trial. What is left is what the user kept.
_CORE_TABLE_COLUMNS = frozenset(
    {
        "participant_id",
        "trial_id",
        "text_id",
        "paragraph_id",
        "unique_trial_id",
        "unique_text_id",
        "unique_paragraph_id",
        "word_id",
        "text",
        "line_idx",
        "x",
        "y",
        "width",
        "height",
        "screen_id",
        "screen_index",
        "canvas_width",
        "canvas_height",
        "screen_timestamp_ms",
        "screen_fixation_id",
        "duration_ms",
        "timestamp_ms",
        "fixation_id",
        "order_in_trial",
        "pass_index",
        "saccade_type",
        "saccade_amplitude",
        "eye",
        "source_file",
        "TRIAL_INDEX",
        "trial_index",
    }
)


def _saved_table_fields(frame: pd.DataFrame | None) -> dict[str, Any]:
    """A data table's saved fields that hold one value for the whole trial.

    A field that varies within the trial (a word's surprisal, a fixation's
    pupil size) has no single value to put in a title, so it is not offered."""
    out: dict[str, Any] = {}
    if frame is None or getattr(frame, "empty", True):
        return out
    for column in frame.columns:
        name = str(column)
        if name.startswith("_") or name in _CORE_TABLE_COLUMNS:
            continue
        values = frame[column].dropna()
        if values.empty:
            continue
        try:
            distinct = values.unique()
        except TypeError:  # unhashable cells (lists, dicts)
            continue
        if len(distinct) != 1 or isinstance(distinct[0], (list, dict, set, tuple)):
            continue
        out[name] = distinct[0]
    return out


def table_pattern_fields(
    trial_words: pd.DataFrame | None,
    trial_fixations: pd.DataFrame | None,
    metadata_rows: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """``{table: {"table.field": value}}`` for one trial.

    ``metadata_rows`` is this trial's row of each attached metadata table
    (``metadata.pattern_rows``); the fixations and Words tables contribute their
    saved fields that are constant within the trial. Grouped by table so the
    *Available fields* list can head each group; :func:`pattern_fields`
    flattens it."""
    tables: dict[str, dict[str, Any]] = {}
    for table, row in (metadata_rows or {}).items():
        if row:
            tables[table] = {f"{table}.{name}": value for name, value in row.items()}
    for table, frame in (("fixations", trial_fixations), ("words", trial_words)):
        saved = _saved_table_fields(frame)
        if saved:
            tables[table] = {f"{table}.{name}": value for name, value in saved.items()}
    return tables


def pattern_fields(
    participant: str,
    trial: str,
    trial_words: pd.DataFrame,
    trial_fixations: pd.DataFrame,
    settings: dict[str, Any],
    *,
    combo_row: dict[str, Any] | None = None,
    dataset_name: str = "",
    compare_row: dict[str, Any] | None = None,
    metadata_rows: dict[str, Any] | None = None,
    column_names: ColumnNames | None = None,
) -> dict[str, Any]:
    """Every value a filename / title / caption pattern can substitute.

    With ``column_names`` (the dataset's map), every field its file named is
    also reachable under that name — ``{RECORDING_SESSION_LABEL}`` and
    ``{participant_id}`` both work, so a pattern can be written in either
    vocabulary.

    The trial's own combo columns (participant, trial, text, conditions …) plus
    counts and the settings summary. Values are left raw here; path rendering
    sanitizes them, while titles and captions want them readable.

    **``dataset_name`` arrives as an argument, never read from here.** The app
    supplies the label shown in its picker. This function also runs headless under
    ``api.save_figure_layers`` and ``cli render``, where there is no session at
    all. Each caller supplies it.

    ``compare_row`` is the *other* reading in an overlay — two scanpaths in one
    frame, so a single ``{dataset_name}`` is ambiguous exactly where a title
    most wants to name both. Every field in :data:`PAIRED_PATTERN_FIELDS` gains
    an ``_a`` / ``_b`` variant, which are defined **always** (``_b`` empty when
    there is no second reading) so that a pattern written in compare mode still
    validates and renders on a single-trial figure instead of erroring on a
    surface the author cannot see.

    Every attached metadata table's fields and each data table's saved
    fields join as ``{table.field}`` (:func:`table_pattern_fields`) — qualified,
    so a trial table's ``font_size`` and a recorded ``font_size`` are both
    reachable, and none of the plain names above changes.
    """
    # The trial's row, less its bookkeeping (`_data_order`): a `_` column is the
    # app's, as `_saved_table_fields` already holds for the tables.
    fields: dict[str, Any] = {
        name: value
        for name, value in (combo_row or {}).items()
        if not str(name).startswith("_")
    }
    for table in table_pattern_fields(
        trial_words, trial_fixations, metadata_rows
    ).values():
        fields.update(table)
    if compare_row is None:
        settings = dict(settings)
        if trial_words.empty:
            settings.update(show_words=False, show_word_labels=False)
        if trial_fixations.empty:
            settings.update(show_fixations=False, show_saccades=False)
            if not settings.get("word_heatmap_col"):
                settings["show_heatmap"] = False
    fields.update(
        participant_id=participant,
        trial_id=trial,
        dataset_name=dataset_name,
        n_fixations=len(trial_fixations),
        n_words=len(trial_words),
        reading_time_s=_reading_time_s(trial_fixations),
        settings=_settings_summary(settings),
    )
    fields.setdefault("text_id", trial)
    for name in PAIRED_PATTERN_FIELDS:
        fields[f"{name}_a"] = fields.get(name, "")
        fields[f"{name}_b"] = (compare_row or {}).get(name, "")
    if column_names is not None:
        # The counts and the settings summary are the app's, whatever a column
        # of the same canonical name was called in the file.
        own = {"n_fixations", "n_words", "reading_time_s", "settings", "dataset_name"}
        named = [field for field in fields if field not in own]
        for canonical, header in column_names.export_headers(named).items():
            fields.setdefault(header, fields[canonical])
    return fields


def _reading_time_s(fixations: pd.DataFrame | None) -> float | str:
    """The reading's summed fixation time in seconds for a file name, or ""
    when its fixations have no durations (never a made-up 0.0)."""
    if fixations is None or "duration_ms" not in fixations.columns:
        return 0.0
    total = pd.to_numeric(fixations["duration_ms"], errors="coerce").sum(min_count=1)
    return "" if pd.isna(total) else round(float(total) / 1000.0, 1)


def reading_label(
    pattern: str,
    participant: str | None,
    trial: str | None,
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    *,
    dataset_name: str,
) -> str:
    """The legend label for one reading, using its displayed rows and dataset."""
    default = f"{participant} · {trial}"
    if not pattern or not participant or not trial:
        return default
    fields = pattern_fields(
        participant,
        trial,
        words if words is not None else pd.DataFrame(),
        fixations if fixations is not None else pd.DataFrame(),
        {},
        dataset_name=dataset_name,
    )
    return render_pattern(pattern, fields) or default


def pattern_error(pattern: str, fields: dict[str, Any]) -> str | None:
    """A human message naming any unknown placeholder, or ``None`` if valid.

    Validated up front (and shown live in the UI) rather than at export time —
    discovering a typo after a 200-trial render is the worst place to find it.
    """
    known = set(fields) | set(_PATTERN_EXTRA_FIELDS)
    unknown = [name for name in _PLACEHOLDER_RE.findall(pattern) if name not in known]
    if not unknown:
        return None
    return (
        f"Unknown field{'s' if len(unknown) > 1 else ''}: "
        f"{', '.join('{' + u + '}' for u in unknown)}. "
        + (
            f"Available: {', '.join('{' + k + '}' for k in sorted(known))}."
            if len(known) <= 25
            else f"{len(known)} fields are available; the app's Fields list shows them."
        )
    )


_DRIVE_PREFIX = re.compile(r"^[A-Za-z]:")
_WINDOWS_DEVICE = re.compile(
    r"(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³])", re.IGNORECASE
)
_WINDOWS_PATH_CHAR = re.compile(r'[<>:"|?*\x00-\x1f]')


def path_structure_error(pattern: str) -> str | None:
    """What is wrong with ``pattern``'s own text as a path inside the ZIP, or
    ``None``.

    The values put into ``{…}`` are sanitized one by one (:func:`render_pattern`),
    but the text around them is the pattern's: ``../{artifact}.{ext}`` would
    write a member outside the archive's root, and an empty pattern one with no
    name.
    Every member must be a relative path of named folders ending in a file
    name, so this refuses an empty pattern, a leading ``/`` or drive, a
    backslash (a separator to some unzip tools), and an empty, ``.`` or ``..``
    folder or file name. Checked before any figure is rendered, in the app and
    by :func:`bulk_export`.
    """
    text = str(pattern or "")
    probe = _PLACEHOLDER_RE.sub("x", text)
    if not probe.strip():
        return "The file path pattern is empty."
    if "\\" in probe:
        return (
            "Use `/` between folders. Some unzip tools read a backslash as a separator."
        )
    if probe.startswith("/") or _DRIVE_PREFIX.match(probe):
        return "The file path must be relative to the ZIP. Start it with a folder or file name."
    for part in probe.split("/"):
        if not part.strip():
            return "The file path has an empty folder or file name (`//`, or a trailing `/`)."
        if set(part) <= {"."}:
            return f"`{part}` can't be a folder or file name in the ZIP."
    return None


def _path_component(text: str) -> str:
    """One path segment, sanitized. ``.`` / ``..`` collapse so nothing escapes."""
    safe = _safe_id(text)
    return "_" if set(safe) <= {"."} else safe


def _portable_component(name: str) -> str:
    """Make a complete ZIP path component extractable on Windows as well."""
    name = _WINDOWS_PATH_CHAR.sub("_", name)
    stripped = name.rstrip(". ")
    name = stripped + "_" * (len(name) - len(stripped))
    if _WINDOWS_DEVICE.fullmatch(name.partition(".")[0].rstrip(" ")):
        return "_" + name
    return name


def render_pattern(
    pattern: str,
    fields: dict[str, Any],
    *,
    as_path: bool = False,
    multi_segment_fields: tuple[Any, ...] = (),
) -> str:
    """Substitute ``fields`` into ``pattern``.

    ``as_path`` sanitizes each substituted value, so a *data* value containing
    ``/`` or ``..`` becomes one flat segment and can't escape the folder the
    pattern describes; the pattern's own ``/`` stay real separators.
    ``multi_segment_fields`` names the tool-controlled fields allowed to expand
    into several segments (``artifact``, which carries ``layers/<name>``) — each
    of their segments is still sanitized individually. A missing or null value
    becomes ``na`` rather than failing the whole export.
    """

    def _sub(match: re.Match[str]) -> str:
        name = match.group(1)
        value = fields.get(name, "")
        if value is None or (isinstance(value, float) and pd.isna(value)):
            value = "na"
        text = str(value)
        if not as_path:
            return text
        if name in multi_segment_fields:
            return "/".join(_path_component(part) for part in text.split("/"))
        return _path_component(text)

    return _PLACEHOLDER_RE.sub(_sub, pattern)


#: The tables a bundle can write once across every trial, as
#: `aggregate/all_<table>` — each per-trial table artifact, and the reader
#: summary, which has no per-trial form.
_AGGREGATE_TABLES = (
    "fixations",
    "raw_gaze",
    "measures",
    "word_measures",
    "saccades",
    "sentence_measures",
    "trial_summary",
    "characters",
    "cleaning_qa",
    "reader_summary",
)
#: The attached metadata tables, as `metadata/<grain>`.
_METADATA_TABLES = ("participants", "trials", "texts")


def bundle_member_names(options: ExportOptions | None = None) -> list[str]:
    """The paths a bulk export writes for itself, whichever trials it holds.

    Reserved before any trial's file is named (:class:`ArchiveNames`), so a
    path pattern can never give a trial's file one of them — the README, its
    ``CITATION.bib``, the ``index.csv`` inventory, ``columns.json``, ``run_config.json``,
    ``annotations.json``, the combined tables and the metadata tables, in each
    table format. ``options`` narrows the combined tables to the ones a run
    with them can write; without it, every name a bundle can have.
    """
    formats = options.table_formats() if options is not None else ["csv", "parquet"]
    if options is None or (options.combine_trials and options.any_table()):
        combined = _AGGREGATE_TABLES
    elif options.include_analysis_family:
        combined = ("reader_summary",)
    else:
        combined = ()
    names: list[str] = [
        "README.md",
        "CITATION.bib",
        "index.csv",
        "columns.json",
        "read_csv.R",
        "run_config.json",
        "annotations.json",
    ]
    for fmt in formats:
        names += [f"aggregate/all_{table}.{fmt}" for table in combined]
        names += [f"metadata/{table}.{fmt}" for table in _METADATA_TABLES]
    return names


class ArchiveNames:
    """Every member name one ZIP has given out, so that no two collide.

    A bundle's own files are reserved up front (:func:`bundle_member_names`)
    and keep their names (:meth:`own`); a file the user's path pattern names
    takes the first free ``-2``, ``-3`` … variant of its name instead
    (:meth:`claim`) — so a pattern of ``README.md`` writes ``README-2.md``
    beside the README rather than a second ``README.md`` that hides it, and the
    inventory names the file it describes. Names compare without case, since
    unpacking on macOS or Windows merges ``README.md`` and ``readme.md`` into
    one file; and a file never takes a folder's name, nor a folder a file's,
    since the two cannot both be unpacked.
    """

    def __init__(self, reserved: Iterable[str] = ()) -> None:
        self._files: set[str] = set()
        self._folders: set[str] = set()
        self._reserved: set[str] = set()
        self._suffixes: dict[tuple[str, str, bool], int] = {}
        for path in reserved:
            self._take(path)
            self._reserved.add(path.casefold())

    def _take(self, path: str) -> None:
        key = path.casefold()
        self._files.add(key)
        parts = key.split("/")
        self._folders.update("/".join(parts[:end]) for end in range(1, len(parts)))

    def _free(self, parents: list[str], name: str, *, folder: bool) -> str:
        """``name`` under ``parents``, or its first free ``-N`` variant."""

        prefix = ("/".join(parents) + "/").casefold() if parents else ""

        def taken(candidate: str) -> bool:
            key = prefix + candidate.casefold()
            # A folder may be shared; only a file may not have its name.
            return key in self._files or (not folder and key in self._folders)

        if not taken(name):
            return name
        stem, dot, suffix = name.rpartition(".")
        base, tail = (stem, f".{suffix}") if dot and stem else (name, "")
        series = (prefix, name.casefold(), folder)
        n = self._suffixes.get(series, 2)
        while taken(f"{base}-{n}{tail}"):
            n += 1
        # Remember the candidate itself. A preview leaves it free, and a
        # disambiguated folder may be shared by subsequent files.
        self._suffixes[series] = n
        return f"{base}-{n}{tail}"

    def claim(self, path: str, *, record: bool = True) -> str:
        """``path``, made free of every name given out so far, and recorded.

        ``record=False`` only says what the name would be — for a file that
        failed, listed in the inventory without taking the name from the next.
        """
        parts = path.split("/")
        for index, name in enumerate(parts):
            parts[index] = self._free(
                parts[:index], name, folder=index < len(parts) - 1
            )
        path = "/".join(parts)
        if record:
            self._take(path)
        return path

    def own(self, path: str) -> str:
        """A bundle's own member: its reserved name, given out once.

        One that was not reserved is claimed like any other, so even a name
        missing from :func:`bundle_member_names` never becomes a duplicate.
        """
        key = path.casefold()
        if key in self._reserved:
            self._reserved.discard(key)
            return path
        return self.claim(path)


def resolve_export_path(
    pattern: str,
    fields: dict[str, Any],
    *,
    artifact: str,
    ext: str,
    used: ArchiveNames,
    record: bool = True,
) -> str:
    """The zip path for one artifact, made unique among the names in ``used``.

    Two trials can render to the same path (a pattern that omits the trial id,
    say), and a pattern can name a file as one of the bundle's own
    (``README.md``). Writing both would put two entries at one name in the zip
    and silently lose one, so the later file gets a ``-2`` suffix instead
    (:class:`ArchiveNames`). ``used`` records the name unless ``record`` is
    false.
    """
    path = render_pattern(
        pattern,
        {**fields, "artifact": artifact, "ext": ext},
        as_path=True,
        multi_segment_fields=("artifact",),
    ).lstrip("/")
    portable = "/".join(_portable_component(part) for part in path.split("/"))
    return used.claim(portable, record=record)


# --- Titles and captions on the exported figure ------------------------------
# Sized bands rather than Plotly's automatic title spacing: the scanpath figure
# is equal-aspect (`scaleanchor`), so anything that eats into the plot area
# shrinks the WHOLE plot — and the true-to-scale word labels, computed for the
# un-shrunk size, then no longer match their boxes. Same constraint the animation
# transport controls hit; same fix: grow the figure by exactly what the band
# takes, so the plot region is untouched.
# The bands follow the text's size: at the default 20 px title and 13 px
# caption they are a 46 px band and 22 px lines.
_TITLE_BAND_PAD_PX = 26
_CAPTION_LINE_FACTOR = 22 / 13
_CAPTION_PAD_PX = 12
#: The credit line: small, grey, right-aligned in a band of its own at the
#: very bottom, below any caption.
_CREDIT_FONT_PX = 10
_CREDIT_COLOR = "#8a8a8a"
_CREDIT_BAND_PX = 18


def annotate_figure(
    fig: go.Figure,
    *,
    title: str = "",
    caption: str = "",
    title_font_size: float = DEFAULT_TITLE_FONT_SIZE,
    caption_font_size: float = DEFAULT_CAPTION_FONT_SIZE,
    caption_color: str = DEFAULT_CAPTION_COLOR,
    show_credit: bool = False,
) -> None:
    """Stamp ``title`` / ``caption`` onto ``fig`` in place, without shrinking it.

    The figure grows by the height of each band and its margin grows to match, so
    the plotting area — and therefore the true-to-scale text — is byte-identical
    to the untitled figure. Both are drawn as written: ``<b>`` in a title shows
    as ``<b>``, and only a real newline starts a new caption line. The sizes are
    in px; each band grows with its text. ``show_credit`` adds the
    ``citation.CREDIT_LINE`` in a small band of its own below everything else.
    """
    if not title and not caption and not show_credit:
        return
    margin = fig.layout.margin
    height = fig.layout.height
    if title:
        band = round(float(title_font_size)) + _TITLE_BAND_PAD_PX
        fig.layout.margin.t = (margin.t or 0) + band
        if height:
            height += band
            fig.layout.height = height
        fig.update_layout(
            title=dict(
                text=plotly_literal(title),
                x=0.5,
                xanchor="center",
                y=1.0,
                yanchor="top",
                pad=dict(t=14),
                font=dict(size=int(title_font_size)),
            )
        )
    if caption:
        original_bottom = fig.layout.margin.b or 0
        line_px = round(float(caption_font_size) * _CAPTION_LINE_FACTOR)
        band = line_px * (caption.count("\n") + 1) + _CAPTION_PAD_PX
        fig.layout.margin.b = original_bottom + band
        if height:
            fig.layout.height = height + band
        # Anchored to the plot's bottom edge and pushed into the space just
        # added, so it never overlaps whatever already lived in that margin.
        fig.add_annotation(
            text=plotly_literal(caption).replace("\n", "<br>"),
            xref="paper",
            yref="paper",
            x=0,
            y=0,
            xanchor="left",
            yanchor="top",
            yshift=-(original_bottom + _CAPTION_PAD_PX // 2),
            showarrow=False,
            align="left",
            font=dict(size=int(caption_font_size), color=caption_color),
        )
    if show_credit:
        original_bottom = fig.layout.margin.b or 0
        fig.layout.margin.b = original_bottom + _CREDIT_BAND_PX
        if fig.layout.height:
            fig.layout.height = fig.layout.height + _CREDIT_BAND_PX
        fig.add_annotation(
            text=plotly_literal(CREDIT_LINE),
            xref="paper",
            yref="paper",
            x=1,
            y=0,
            xanchor="right",
            yanchor="top",
            yshift=-(original_bottom + 2),
            showarrow=False,
            font=dict(size=_CREDIT_FONT_PX, color=_CREDIT_COLOR),
        )


def figure_text_style(settings: FigureSettings | Mapping[str, Any]) -> dict[str, Any]:
    """``annotate_figure``'s text styling from a ``FigureSettings`` or a
    settings mapping (the app's ``viz_settings``); what is missing is the
    default."""
    if isinstance(settings, Mapping):
        get = settings.get
    else:

        def get(name: str, default: object) -> Any:  # noqa: ANN401 — a setting of any kind
            return getattr(settings, name, default)

    return dict(
        title_font_size=int(get("title_font_size", DEFAULT_TITLE_FONT_SIZE)),
        caption_font_size=int(get("caption_font_size", DEFAULT_CAPTION_FONT_SIZE)),
        caption_color=str(get("caption_color", DEFAULT_CAPTION_COLOR)),
        show_credit=bool(get("show_credit", False)),
    )


# Columns that hold a filesystem path from the machine the app ran on.
# `image_path` is a `passthrough` meta field on both schemas, so it survives
# normalization and rides into the exported fixation tables — and a fixations
# CSV is exactly the file that gets attached to a paper,
# posted to OSF, or mailed to a collaborator. `/Users/<name>/` discloses the OS
# account; the rest discloses the directory layout, including where a MultiplEYE
# corpus lives. The basename still identifies the stimulus, which is all the
# column is used for downstream.
#
# `source_file` is deliberately NOT here: it is an identity label, not a path.
# `data.source_labels` stores the file's stem, qualified only by the trailing
# folders that tell two same-named files apart — never the folders they share,
# so an absolute path's `/Users/<name>/…` prefix does not reach it.
_PATH_COLUMNS = ("image_path",)


def strip_local_paths(df: pd.DataFrame) -> pd.DataFrame:
    """Reduce path-bearing columns to their basename.

    Returns ``df`` unchanged (the same object) when it carries none of them, so
    the common case costs one membership test and no copy.
    """
    present = [c for c in _PATH_COLUMNS if c in df.columns]
    if not present:
        return df
    out = df.copy()
    for column in present:
        values = out[column]
        # `na_action="ignore"` is load-bearing: pandas evaluates the `other`
        # argument of `.where` eagerly, over every row including the missing
        # ones, and since pandas 3 `astype(str)` leaves NaN as a float instead
        # of stringifying it to "nan" — so the lambda would see a float.
        out[column] = values.where(
            values.isna(),
            values.astype(str).map(
                lambda text: PurePosixPath(text.replace("\\", "/")).name,
                na_action="ignore",
            ),
        )
    return out


#: The artifacts that *are* one of the dataset's tables (rows of it,
#: perhaps with computed columns added), and which one — so a fixation table's
#: `x` is named as the fixation file named it and a word table's `x` as the AOI
#: file did. Every other artifact is derived (a saccade table, a summary, a
#: character grid) and reuses canonical names for values of its own, so only its
#: id columns take the file's names (`ColumnNames.identity`).
_ARTIFACT_TABLE = {
    "fixations": "fixations",
    "raw_gaze": "raw_gaze",
    "measures": "words",
    "word_measures": "words",
}


def _write_table(
    zf: zipfile.ZipFile,
    path: str,
    df: pd.DataFrame,
    fmt: str,
    names: ColumnNames | None = None,
    *,
    hidden: set[str] | None = None,
    dictionary: CsvDictionary | None = None,
    table: str | None = None,
) -> None:
    # The pipeline's bookkeeping columns stay out of what is shared.
    df = strip_local_paths(shareable_frame(df, table=table))
    # And the columns the user's file named go out under those names.
    canonical = None
    if dictionary is not None and fmt == "csv":
        if hidden is None and names is not None:
            hidden = names.redundant_aliases(df)
        canonical = [name for name in df if not hidden or name not in hidden]
    df = as_written(df, names, hidden)
    if fmt == "parquet":
        buf = io.BytesIO()
        df.to_parquet(buf, index=False)
        data = buf.getvalue()
        zf.writestr(path, data)
        return
    # csv.writer sends complete rows to the member. Only a chunk of converted
    # values is kept in memory, even for a multi-gigabyte gaze table. A bare
    # name would date the member 1980-01-01; writestr dates the others now.
    info = zipfile.ZipInfo(path, localtime()[:6])
    info.compress_type = zf.compression
    with (
        zf.open(info, "w", force_zip64=True) as member,
        io.TextIOWrapper(member, encoding="utf-8", newline="") as text,
    ):
        df.to_csv(text, index=False, chunksize=5000)
    if dictionary is not None and canonical is not None:
        dictionary.record(path, canonical, df)


def _write_figure_file(zf: zipfile.ZipFile, path: str, data: bytes, fmt: str) -> None:
    # PNG already compresses its pixels. Level 3 keeps the additional ZIP pass cheap.
    zf.writestr(path, data, compresslevel=3 if fmt == "png" else None)


@contextmanager
def _figure_renderer(native_readings: int) -> Generator[_Renderer]:
    """Draw and cite native images. Multi-reading exports can reuse the plotting page."""
    from .animation_export import KALEIDO_LOCK, chromium_browser_path, warm_calc_fig

    with KALEIDO_LOCK if native_readings else nullcontext(), ExitStack() as stack:
        calc = None
        server = None
        if native_readings and (path := chromium_browser_path()) is not None:
            if native_readings > 1:
                # A startup failure can still use the ordinary Kaleido path.
                with suppress(Exception):
                    from .bulk_renderer import bulk_renderer

                    calc = stack.enter_context(bulk_renderer(path))
            if calc is None:
                with suppress(Exception):
                    import kaleido

                    kaleido.start_sync_server(path=path, silence_warnings=True)
                    calc = warm_calc_fig
                    server = kaleido

        def render(
            fig: go.Figure, fmt: str, width: int, height: int, scale: float
        ) -> bytes:
            try:
                if calc is not None:
                    data = calc(
                        fig,
                        {
                            "format": fmt,
                            "width": int(width),
                            "height": int(height),
                            "scale": scale,
                        },
                    )
                else:
                    data = fig.to_image(
                        format=fmt, width=int(width), height=int(height), scale=scale
                    )
            except Exception as exc:
                if "kaleido_scopes" in str(exc):
                    raise RuntimeError(
                        f"The installed browser opened before Kaleido’s plotting scripts were ready to draw the {fmt.upper()} file. "
                        "Let other exports finish and try again. HTML export also works offline with a self-contained file."
                    ) from exc
                raise
            return stamp_citation(bytes(data), fmt)

        try:
            yield render
        finally:
            if server is not None:
                with suppress(Exception):
                    server.stop_sync_server(silence_warnings=True)


def render_static_figure_bytes(
    fig: go.Figure,
    *,
    fmt: str,
    width: int,
    height: int,
    scale: float,
    status_callback: StatusCallback | None = None,
) -> bytes:
    """Render one static figure with observable indeterminate job stages."""
    from .animation_export import CHROME_INSTALL_HINT, chrome_available

    started = perf_counter()
    emit_status(
        status_callback,
        ExportStage.PREPARING,
        "Preparing figure and checking export settings…",
        started_at=started,
    )
    try:
        if not chrome_available():
            raise RuntimeError(CHROME_INSTALL_HINT)
        emit_status(
            status_callback,
            ExportStage.STARTING_RENDERER,
            "Starting the browser that draws the figure (this can take a few seconds)…",
            started_at=started,
        )
        with _figure_renderer(1) as render:
            emit_status(
                status_callback,
                ExportStage.RASTERIZING,
                f"Rendering {fmt.upper()}…",
                started_at=started,
            )
            data = render(fig, fmt.lower(), int(width), int(height), float(scale))
        emit_status(
            status_callback,
            ExportStage.FINALIZING,
            "Finishing the file…",
            started_at=started,
        )
        result = bytes(data)
        emit_status(
            status_callback,
            ExportStage.READY,
            "Ready to download.",
            started_at=started,
        )
        return result
    except Exception as exc:
        emit_status(
            status_callback,
            ExportStage.ERROR,
            "Export failed.",
            started_at=started,
            error=str(exc),
        )
        raise


def _drift_corrected_for_figure(
    fix: pd.DataFrame, words: pd.DataFrame, settings: dict[str, Any]
) -> tuple[pd.DataFrame, tuple[Any, ...] | None]:
    """Drift correction for one exported figure.

    Returns ``(figure_fixations, connector_y)``. When no algorithm is selected
    (``align_algorithm`` absent / ``"Off"`` — the default) or there is nothing to
    correct, hands back the very same frame object and ``None`` — a true no-op,
    mirroring ``tabs._drift_corrected``. Otherwise the returned frame has each
    fixation's ``y`` snapped to its assigned text line, and ``connector_y``
    carries the *original* y values when ``align_connectors`` is on (the faint
    original→corrected connector layer).

    Deliberate asymmetry: this feeds the **figure only** — the exported tables
    (fixations, measures, combined tables) stay uncorrected, because the correction
    is a view on the data, not a rewrite of it."""
    algorithm = settings.get("align_algorithm")
    if (
        not algorithm
        or str(algorithm) == "Off"
        or fix is None
        or fix.empty
        or words is None
        or words.empty
    ):
        return fix, None
    from .alignment import correct  # local: pulls in scipy only when used

    corrected, _ = correct(fix, words, method=str(algorithm).lower())
    connector_y = None
    if settings.get("align_connectors") and "y" in fix.columns:
        connector_y = tuple(pd.to_numeric(fix["y"], errors="coerce"))
    return corrected, connector_y


def _plot_config_dict(
    participant: str,
    trial: str,
    canvas_width: int,
    canvas_height: int,
    *,
    x_field: str,
    y_field: str,
    settings: dict[str, Any],
    screen_id: str | None = None,
    drift_applied: bool = False,
    base_font_size: int = 16,
    font_family: str = "monospace",
    setup: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The same restorable settings file as Share, for one exported figure."""
    return render_plot_config(
        {
            **settings,
            "color_by_line": bool(settings.get("color_by_line")) or drift_applied,
        },
        participant=participant,
        trial=trial,
        canvas_width=canvas_width,
        canvas_height=canvas_height,
        base_font_size=base_font_size,
        font_family=font_family,
        x_field=x_field,
        y_field=y_field,
        screen_id=screen_id,
        setup=setup,
    )


#: The *Trials to include* radio's choices, in order. *All* is the whole dataset,
#: ignoring the trial filters; *All filtered trials* the current selection.
_SCOPE_CHOICES = (
    "This trial",
    "All",
    "All filtered trials",
    "All trials of one participant",
    "All trials of one text",
)


def _bundle_editor(
    st: ModuleType, grain: Grain | None = None, participant_key: str | None = None
) -> ModelMenu:
    """Retire a dataset's export controls when their source or parent changes."""
    from .widget_model import ModelMenu, dataset_owner

    def owner() -> tuple[Any, ...]:
        state = st.session_state
        source = dataset_owner()
        if grain is not None:
            attached = state.get(grain.session_key)
            if attached is not None:
                # Joining or replacing a stored table creates a new frame.
                vouch_for_frames(attached.frame)
                return (
                    *source,
                    attached.source_name,
                    frame_fingerprint(attached.frame),
                    attached.id_columns,
                    attached.participant_column,
                )
        if participant_key is not None:
            return (*source, state.get(participant_key))
        return source

    return ModelMenu(owner=owner)


def _bundle_field(
    st: ModuleType,
    kind: str,
    label: str,
    *,
    grain: Grain | None = None,
    participant_key: str | None = None,
    **options: Any,  # noqa: ANN401 — the widget's own arguments, passed through
) -> Any:  # noqa: ANN401 — whatever the widget returns
    return panel_field(
        st, kind, label, editor=_bundle_editor(st, grain, participant_key), **options
    )


def _render_scope_picker(
    st: ModuleType,
    combos: pd.DataFrame,
    key_prefix: str,
    *,
    combos_all: pd.DataFrame | None = None,
    selected_participant: str | None = None,
    selected_trial: str | None = None,
) -> Scope:
    """Render the scope radio + dependent selectors, and return the scope.

    The whole-dataset choice lives inside the "Trials to include" radio (an
    extra "All" option that ignores the trial filters) rather than as a
    separate checkbox; both "All" choices are always offered, since they
    coincide only when no filter is active.
    """
    label = _bundle_editor(st).draw(
        st.radio,
        "Trials to include",
        options=list(_SCOPE_CHOICES),
        # Default to the filtered subset (respect what the user narrowed to).
        index=2,
        key=f"{key_prefix}_scope",
        format_func=lambda label: (
            "All trials, ignoring filters" if label == "All" else label
        ),
        horizontal=True,
        help="Pick the trials to export. *All trials, ignoring filters* also "
        "includes trials the trial filters hide.",
        label_visibility="collapsed",
    )
    active = combos_all if label == "All" and combos_all is not None else combos
    # The plan beside Build export counts only trials that have a selected
    # screen. A count here, before Screens, can promise files we won't write.
    return _pick_scope(
        st,
        label,
        active,
        key_prefix,
        selected_participant=selected_participant,
        selected_trial=selected_trial,
    )


def _pick_scope(
    st: ModuleType,
    label: str,
    active: pd.DataFrame,
    key_prefix: str,
    *,
    selected_participant: str | None,
    selected_trial: str | None,
) -> Scope:
    """The scope radio choice ``label`` names, with the selectors it needs."""
    if label in ("All", "All filtered trials"):
        return AllTrials(ignore_filters=label == "All")
    if label == "This trial":
        return _pick_trial(st, active, key_prefix, selected_participant, selected_trial)
    if label == "All trials of one participant":
        return OneParticipant(
            None if active.empty else _pick_participant(st, active, key_prefix)
        )
    return _pick_text(st, active, key_prefix)


def _scope_select(
    st: ModuleType,
    name: str,
    options: list[str],
    key: str,
    *,
    participant_key: str | None = None,
) -> str | None:
    if key in st.session_state and st.session_state[key] not in options:
        st.session_state[key] = options[0] if options else None
    return cast(
        "str | None",
        _bundle_field(
            st,
            "selectbox",
            name,
            options=options,
            key=key,
            vocabulary=tuple(options),
            participant_key=participant_key,
        ),
    )


def _pick_participant(
    st: ModuleType, active: pd.DataFrame, key_prefix: str
) -> str | None:
    ids = sorted(active["participant_id"].dropna().astype(str).unique())
    return _scope_select(st, "Participant", ids, f"{key_prefix}_scope_pid")


def _pick_trial(
    st: ModuleType,
    active: pd.DataFrame,
    key_prefix: str,
    selected_participant: str | None,
    selected_trial: str | None,
) -> OneTrial:
    """*This trial*: the one on screen, else a participant's trial picked here."""
    if active.empty:
        return OneTrial(None, None)
    if selected_participant is not None and selected_trial is not None:
        return OneTrial(str(selected_participant), str(selected_trial))
    pid = _pick_participant(st, active, key_prefix)
    trials = active.loc[
        active["participant_id"].astype(str) == str(pid), "trial_id"
    ].astype(str)
    return OneTrial(
        pid,
        _scope_select(
            st,
            "Trial",
            sorted(trials.unique()),
            f"{key_prefix}_scope_trial",
            participant_key=f"{key_prefix}_scope_pid",
        ),
    )


def _pick_text(st: ModuleType, active: pd.DataFrame, key_prefix: str) -> OneText:
    """*All trials of one text*, by the trials' text id."""
    text_col = text_column(active)
    if active.empty:
        return OneText(None)
    if text_col is None:
        st.info(
            "These trials map no Text ID (their text IDs are only "
            "trial IDs), so they can't be exported by text."
        )
        return OneText(None)
    texts = sorted(active[text_col].dropna().astype(str).unique())
    return OneText(_scope_select(st, "Text", texts, f"{key_prefix}_scope_text"))


@dataclass(frozen=True)
class NamingExample:
    """One selected file, under the trial's pattern or at a fixed bundle path."""

    fields: dict[str, Any]
    artifact: str = ""
    ext: str = ""
    fixed_path: str = ""


def _screen_folder(row: dict[str, Any]) -> str:
    screen = row.get(SCREEN_ID)
    if screen is None or pd.isna(screen):
        return ""
    return f"screen-{int(row[SCREEN_INDEX]):03d}-{_safe_id(screen)}"


_UNASSIGNED = "_unassigned_screen_rows"


def _unassigned_rows(frame: pd.DataFrame) -> pd.DataFrame:
    """Rows whose recorded screen is unknown, kept once in the trial's tables."""
    if SCREEN_ID not in frame:
        return frame
    ids = frame[SCREEN_ID]
    return frame.loc[ids.isna() | ids.astype("string").str.strip().eq("")]


def _unit_frames(
    participant: object,
    trial: object,
    screen: object,
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    *,
    raw_gaze: pd.DataFrame | None,
    elapsed_axis: bool = False,
    unassigned: bool = False,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """The single-screen tables shared by the filename example and bundle writer."""
    trial_words = extract_trial(words, participant, trial)
    trial_fix = extract_trial(fixations, participant, trial)
    trial_fix = with_onset_provenance(trial_fix)
    if elapsed_axis:
        trial_fix = chart_axes.with_origin(trial_fix)
    trial_gaze = (
        extract_trial(raw_gaze, participant, trial)
        if raw_gaze is not None and not raw_gaze.empty
        else pd.DataFrame()
    )
    if unassigned:
        return (
            _unassigned_rows(trial_words),
            _unassigned_rows(trial_fix),
            _unassigned_rows(trial_gaze),
        )
    if pd.notna(screen):
        trial_words = screen_rows(trial_words, str(screen))
        trial_fix = screen_rows(trial_fix, str(screen))
        trial_gaze = screen_rows(trial_gaze, str(screen))
    return trial_words, trial_fix, trial_gaze


@dataclass
class UnitFiles:
    """Per-reading artifact names committed by the plan, before rendering."""

    fields: dict[str, Any]
    paths: dict[tuple[str, str], str]


@dataclass
class _ExportReading:
    row: dict[str, Any]
    layout: UnitFiles | None
    frames: tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]
    width: int
    height: int
    settings: dict[str, Any]

    def can_build_ahead(self, options: ExportOptions) -> bool:
        # Only the figure specification is built ahead. Build images and dense
        # sample traces on demand. The full recording canvas before Plotly fits
        # it gives a conservative bound of 64 MiB for one RGBA surface.
        try:
            scale = max(
                (
                    options.image_scale(fmt, self.width)
                    for fmt in options.raster_formats()
                ),
                default=1,
            )
        except ValueError:
            # Each writer reports its own invalid print settings in the inventory.
            return False
        return (
            self.width * self.height * max(1, scale) ** 2 <= MAX_RGBA_PIXELS
            and sum(len(frame) for frame in self.frames) <= 10_000
            and not self.settings.get("background_image")
            and any(not frame.empty for frame in self.frames)
        )


def _figures_for_readings(
    readings: Iterable[_ExportReading],
    build: Callable[[_ExportReading], _BuiltFigure],
    worker: ThreadPoolExecutor | None,
    options: ExportOptions,
) -> Iterator[tuple[_ExportReading, Callable[[], _BuiltFigure]]]:
    """Overlap building the next Plotly figure with drawing this one in Chrome.

    The calling thread owns the trial slices, session-dependent settings, browser
    and ZIP. The single worker only builds Plotly figures. At most two ordinary
    readings are in flight. Drain them before building any oversized reading.
    Each result (including a build error) is consumed in archive order.
    """
    pending = None
    for reading in readings:
        if worker is None or not reading.can_build_ahead(options):
            if pending is not None:
                yield pending
                pending = None
            yield reading, partial(build, reading)
        else:
            previous = pending
            pending = reading, worker.submit(copy_context().run, build, reading).result
            if previous is not None:
                yield previous
                del previous
    if pending is not None:
        yield pending


def _plain_tables(
    options: ExportOptions,
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame,
) -> dict[str, pd.DataFrame]:
    return {
        name: frame
        for name, frame in (
            (
                "fixations",
                fixations
                if options.include_fixations or options.include_analysis_family
                else None,
            ),
            ("raw_gaze", raw_gaze if options.include_raw_gaze else None),
            (
                "word_measures" if options.include_analysis_family else "measures",
                words
                if (options.include_measures or options.include_analysis_family)
                and brought_reading_measures(words)
                else None,
            ),
        )
        if frame is not None and not frame.empty
    }


def _plan_unit(
    row: dict[str, Any],
    frames: _Frames,
    options: ExportOptions,
    *,
    settings: Mapping[str, Any],
    axes: tuple[str, str],
    names: ColumnNames | None,
    metadata_rows_for: Callable[..., dict[str, Any]] | None,
    members: ArchiveNames,
    paths: dict[tuple[str, str], str] | None = None,
    all_fields: bool = False,
) -> UnitFiles:
    pid, tid = row["participant_id"], row["trial_id"]
    words, fixations, raw_gaze = frames
    # The default path consumes only these two fields. A custom pattern or the
    # field picker can also use saved columns and attached metadata.
    if (
        not all_fields
        and options.path_pattern == DEFAULT_PATH_PATTERN
        and not options.title_pattern
        and not options.caption_pattern
    ):
        fields = {"participant_id": pid, "trial_id": tid}
    else:
        fields = pattern_fields(
            pid,
            tid,
            words,
            fixations,
            {
                **settings,
                "show_raw_gaze": bool(settings.get("show_raw_gaze"))
                and chart_axes.drawable_raw_samples(axes, raw_gaze, fixations),
            },
            combo_row=row,
            dataset_name=options.dataset_name,
            column_names=names,
            metadata_rows=metadata_rows_for(pid, tid, row.get("text_id"))
            if metadata_rows_for
            else None,
        )
    if paths is not None:
        # Retry keeps names already assigned by the original full-scope plan.
        return UnitFiles(fields, paths)
    requests = (
        []
        if row.get(_UNASSIGNED)
        else [("figure", fmt) for fmt in options.figure_formats()]
    )
    if options.include_plot_config and not row.get(_UNASSIGNED):
        requests.append(("plot_config", "json"))
    if not options.combine_trials:
        tables = _plain_tables(options, *frames)
        requests.extend(
            (table, fmt) for fmt in options.table_formats() for table in tables
        )
    screen = _screen_folder(row)
    return UnitFiles(
        fields,
        {
            (artifact, fmt): resolve_export_path(
                options.path_pattern,
                fields,
                artifact=f"screens/{screen}/{artifact}" if screen else artifact,
                ext=fmt,
                used=members,
            )
            for artifact, fmt in requests
        },
    )


def _readings_with_files(
    units: pd.DataFrame,
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame | None,
    options: ExportOptions,
    *,
    settings: Mapping[str, Any],
    axes: tuple[str, str],
    names: ColumnNames | None,
    metadata_rows_for: Callable[..., dict[str, Any]] | None,
    members: ArchiveNames,
) -> Iterator[tuple[dict[str, Any], UnitFiles | None, _Frames]]:
    """Assign the standard figure, configuration and table paths once across the scope."""
    for values in units.itertuples(index=False, name=None):
        row = dict(zip(units.columns, values, strict=True))
        frames = _unit_frames(
            row["participant_id"],
            row["trial_id"],
            row.get(SCREEN_ID),
            words,
            fixations,
            raw_gaze=raw_gaze,
            elapsed_axis=chart_axes.ELAPSED in axes,
            unassigned=row.get(_UNASSIGNED, False),
        )
        unit = (
            None
            if all(frame.empty for frame in frames)
            else _plan_unit(
                row,
                frames,
                options,
                settings=settings,
                axes=axes,
                names=names,
                metadata_rows_for=metadata_rows_for,
                members=members,
            )
        )
        yield row, unit, frames


def naming_example(
    options: ExportOptions,
    combos: pd.DataFrame,
    words: pd.DataFrame | None = None,
    fixations: pd.DataFrame | None = None,
    raw_gaze: pd.DataFrame | None = None,
    *,
    settings: dict[str, Any] | None = None,
    axes: tuple[str, str] = ("x", "y"),
    column_names: ColumnNames | None = None,
    metadata_rows_for: Callable[..., dict[str, Any]] | None = None,
) -> NamingExample:
    """First file in the selected scope, using the writer's fields and file order."""
    empty = pd.DataFrame()
    have_frames = words is not None or fixations is not None or raw_gaze is not None
    words = words if words is not None else empty
    fixations = fixations if fixations is not None else empty
    for position in range(len(combos)):
        units = export_units(
            combos.iloc[position : position + 1],
            words,
            fixations,
            raw_gaze,
            options.screens,
            include_unassigned=options.any_table(),
        )
        for row in cast("list[dict[str, Any]]", units.to_dict("records")):
            pid, tid = row["participant_id"], row["trial_id"]
            screen_folder = _screen_folder(row)
            trial_words, trial_fix, trial_gaze = _unit_frames(
                pid,
                tid,
                row.get(SCREEN_ID),
                words,
                fixations,
                raw_gaze=raw_gaze,
                elapsed_axis=chart_axes.ELAPSED in axes,
                unassigned=row.get(_UNASSIGNED, False),
            )
            if (
                have_frames
                and trial_words.empty
                and trial_fix.empty
                and trial_gaze.empty
            ):
                continue
            frames = trial_words, trial_fix, trial_gaze
            plan = _plan_unit(
                row,
                frames,
                options,
                settings=settings or {},
                axes=axes,
                names=column_names,
                metadata_rows_for=metadata_rows_for,
                members=ArchiveNames(),
                all_fields=True,
            )
            if plan.paths:
                artifact, ext = next(iter(plan.paths))
            elif options.combine_trials and (tables := _plain_tables(options, *frames)):
                artifact = next(iter(tables))
                return NamingExample(
                    plan.fields,
                    fixed_path=f"aggregate/all_{artifact}.{options.table_formats()[0]}",
                )
            elif options.any_table():
                continue
            else:
                return NamingExample(plan.fields, fixed_path="index.csv")
            if screen_folder:
                artifact = f"screens/{screen_folder}/{artifact}"
            return NamingExample(plan.fields, artifact, ext)
    fields = pattern_fields(
        "", "", empty, empty, settings or {}, dataset_name=options.dataset_name
    )
    fields.update(
        dict.fromkeys((c for c in combos.columns if not c.startswith("_")), "")
    )
    return NamingExample(fields)


def _metadata_fields(
    attached: MetadataTable | None, key: str, grain: str
) -> tuple[str, ...] | None:
    """Keep an explicit publication selection when the attached table changes."""
    import streamlit as st

    if attached is None or not attached.fields:
        return None
    labels = {field.name: field.label for field in attached.fields}
    names = list(labels)
    state = st.session_state
    selection_key = f"{key}_selection"
    stored = state.get(key)
    if selection_key not in state:
        # A session from before explicit selections were tracked can already
        # have a partial or cleared picker. Preserve that choice.
        state[selection_key] = (
            tuple(stored) if stored is not None and set(stored) != set(names) else None
        )
    selection = state[selection_key]
    allowed = set(names if selection is None else selection)
    current = [name for name in names if name in allowed]
    if stored is None or list(stored) != current:
        state[key] = current

    def remember_selection() -> None:
        state[selection_key] = tuple(state[key])

    _bundle_field(
        st,
        "multiselect",
        f"{grain.title()} fields to include",
        options=names,
        format_func=labels.__getitem__,
        key=key,
        vocabulary=tuple(labels.items()),
        grain=Grain(grain),
        on_change=remember_selection,
        help=f"The {grain} ID is included with the fields you choose.",
    )
    if selection and not current:
        st.caption(
            f"The attached {grain} table has none of your selected fields. "
            "Choose fields to include this table in the bundle."
        )
    return None if selection is None else tuple(current)


#: Each grain's stem in its export field picker's widget key.
_FIELD_PICKER_STEMS = {
    "participant": "meta",
    "trial": "trial_meta",
    "text": "text_meta",
}


def _render_metadata_field_picker(
    key_prefix: str, grain: str
) -> tuple[str, ...] | None:
    """The export's field picker for one grain's attached metadata table."""
    from scanpath_studio import metadata as md

    key = f"{key_prefix}_{_FIELD_PICKER_STEMS[grain]}_fields"
    return _metadata_fields(md.active(md.Grain(grain)), key, grain)


def _render_naming_options(
    st: ModuleType, options: ExportOptions, example: NamingExample, key_prefix: str
) -> str:
    """Show the selected path and keep a mistyped pattern in the field for editing."""
    fields = example.fields
    available = ", ".join(
        f"`{{{k}}}`" for k in sorted(set(fields) | set(_PATTERN_EXTRA_FIELDS))
    )
    heading, fields_slot = st.columns([4, 1], vertical_alignment="bottom")
    heading.markdown("### File naming")
    with fields_slot.popover(
        "Placeholders", help="The `{…}` fields the path pattern can use."
    ):
        st.markdown(available)
    path_pattern = _bundle_field(
        st,
        "text_input",
        "File path pattern",
        value=DEFAULT_PATH_PATTERN,
        key=f"{key_prefix}_path_pattern",
        help="Path inside the ZIP. Use `/` for folders and `{…}` placeholders.",
    )
    error = path_structure_error(path_pattern) or pattern_error(path_pattern, fields)
    if error:
        st.error(error)
        return ""
    if example.fixed_path:
        st.caption(f"Example: `{example.fixed_path}` (fixed bundle path)")
    elif example.artifact:
        plain, path = (
            resolve_export_path(
                path_pattern,
                fields,
                artifact=example.artifact,
                ext=example.ext,
                used=ArchiveNames(names),
            )
            for names in ((), bundle_member_names(options))
        )
        clash = (
            f" (`{plain}` is taken by another file in the bundle, so the next free "
            "name is used)"
            if path != plain
            else ""
        )
        st.caption(f"Example: `{path}`{clash}")
    return cast("str", path_pattern)


def _print_dimensions(
    options: ExportOptions, fmt: str, width: float, height: float
) -> dict[str, object]:
    if options.print_width_mm is None or fmt == "html":
        return {}
    return {
        "width_mm": options.print_width_mm,
        "height_mm": round(options.print_width_mm * height / width, 4),
        "dpi": options.print_dpi if fmt in {"png", "tiff"} else "",
    }


class _SettingsFailure(ValueError):
    """A figure file the bundle's own settings rule out. A retry keeps those
    settings, so it would fail the same way and is not offered for this file."""


MAX_RASTER_PIXELS = 64_000_000


def _print_raster(data: bytes, fmt: str, dpi: int | None) -> bytes:
    """Encode one rendered PNG as a cited print PNG or compressed TIFF."""
    from PIL import Image

    from .citation import file_metadata
    from .file_citation import stamp

    with Image.open(io.BytesIO(data)) as im:
        out = io.BytesIO()
        args = {"dpi": (dpi, dpi)} if dpi is not None else {}
        if fmt == "tiff":
            im.save(
                out,
                format="TIFF",
                compression="tiff_lzw",
                tiffinfo={270: file_metadata()["Comment"]},
                **args,
            )
        else:
            im.save(out, format="PNG", **args)
        return stamp(out.getvalue(), fmt)


def render_tiff(
    figure: go.Figure, *, width: int, height: int, scale: float, dpi: int | None
) -> bytes:
    """Write a single TIFF at the pixel size previewed in the export panel."""
    if width * height * scale**2 > MAX_RASTER_PIXELS:
        raise ValueError("Use a smaller raster width or DPI, or export as SVG.")
    with _figure_renderer(1) as render:
        data = render(figure, "png", width, height, scale)
    return _print_raster(data, "tiff", dpi)


def _bundle_image(
    renderer: _Renderer,
    figure: go.Figure,
    fmt: str,
    width: int,
    height: int,
    *,
    options: ExportOptions,
) -> bytes:
    """Set physical size without changing the layout of source text and markers."""
    from .panel_proof import size_svg

    mm = options.print_width_mm
    raster = fmt in {"png", "tiff"}
    scale = options.image_scale(fmt, width)
    if raster and width * height * scale**2 > MAX_RASTER_PIXELS:
        raise _SettingsFailure("Use a smaller raster width or DPI, or export as SVG.")
    data = renderer(figure, "png" if fmt == "tiff" else fmt, width, height, scale)
    if fmt == "svg" and mm is not None:
        return size_svg(data, width, height, mm)
    if fmt == "tiff" or fmt == "png" and mm is not None:
        data = _print_raster(data, fmt, options.print_dpi if mm is not None else None)
    return compact_png(data) if fmt == "png" and options.compact_pngs else data


def _render_bundle_figures(st: ModuleType, key_prefix: str) -> ExportOptions:
    """Collect formats and print settings before the optional tables and layers."""
    # Figures are the headline artifact, so they lead with a single
    # multi-select of formats (pills) rather than a column of checkboxes.
    st.markdown("### Figures")
    fig_formats = (
        _bundle_field(
            st,
            "pills",
            "Formats",
            options=["PDF", "SVG", "PNG", "TIFF", "HTML"],
            selection_mode="multi",
            default=["PDF"],
            key=f"{key_prefix}_figfmts",
            help=(
                "PDF and SVG are vector images, PNG and TIFF are pixel images, and HTML is "
                "interactive. Creating PDF, SVG, PNG or TIFF files requires Chrome, Chromium or"
                " Edge. HTML needs no additional browser installation."
            ),
        )
        or []
    )
    include_pdf = "PDF" in fig_formats
    include_svg = "SVG" in fig_formats
    include_png = "PNG" in fig_formats
    include_html = "HTML" in fig_formats
    # Asked only while HTML is picked, as for the current figure above.
    html_self_contained = include_html and bool(
        _bundle_field(
            st,
            "checkbox",
            "Self-contained HTML (opens offline, larger file)",
            display="Self-contained HTML",
            value=False,
            key=f"{key_prefix}_html_self_contained",
            help=(
                "Include the plotting library so the bundle's HTML figures open offline "
                "(adds about 4.8 MB per figure). Otherwise, an internet connection is "
                "needed when you open them."
            ),
        )
    )
    # The bundle's static figures need a browser on the server,
    # which the current figure's PNG/SVG do not — said only when it is
    # missing, and only while one of those formats is picked.
    include_tiff = "TIFF" in fig_formats
    if note := missing_browser_note(
        static_formats=include_pdf or include_svg or include_png or include_tiff
    ):
        st.warning(note, icon=ICONS["warning"])
    # Only surface the scale stepper when PNG is on, and keep it narrow
    # with `width` (columns would nest inside the row's own): a 1–4 stepper
    # stretched across the whole field column reads as a text box.
    width_mm = None
    dpi = DEFAULT_PRINT_DPI
    if any(f in fig_formats for f in ("PDF", "SVG", "PNG", "TIFF")):
        width_mm = _bundle_field(
            st,
            "number_input",
            "Print width (mm)",
            min_value=1.0,
            max_value=1000.0,
            value=None,
            key=f"{key_prefix}_print_width",
            help="Leave empty to keep each figure’s own size.",
        )
    if width_mm and (include_png or include_tiff):
        dpi = _bundle_field(
            st,
            "number_input",
            "Print resolution (dpi)",
            min_value=50,
            max_value=1200,
            value=DEFAULT_PRINT_DPI,
            key=f"{key_prefix}_print_dpi",
        )
    if (include_png or include_tiff) and not width_mm:
        png_scale = _bundle_field(
            st,
            "number_input",
            "Image scale" if include_tiff else "PNG scale",
            min_value=1,
            max_value=4,
            value=2,
            width=140,
            key=f"{key_prefix}_scale",
            help="Higher values give sharper images and larger files.",
        )
    else:
        png_scale = int(st.session_state.get(f"{key_prefix}_scale", 2))
    compact_pngs = include_png and _bundle_field(
        st,
        "toggle",
        "Smaller PNG files",
        key=f"{key_prefix}_compact_pngs",
        help="Uses lossless compression to reduce file size. Building the ZIP takes longer.",
    )

    return ExportOptions(
        include_png=include_png,
        include_tiff=include_tiff,
        print_width_mm=width_mm,
        print_dpi=int(dpi),
        include_svg=include_svg,
        include_pdf=include_pdf,
        include_html=include_html,
        html_self_contained=html_self_contained,
        png_scale=int(png_scale),
        compact_pngs=compact_pngs,
    )


def render_export_options(
    st_module: ModuleType,
    combos: pd.DataFrame,
    key_prefix: str = "export",
    *,
    combos_all: pd.DataFrame | None = None,
    title_pattern: str = "",
    caption_pattern: str = "",
    selected_participant: str | None = None,
    selected_trial: str | None = None,
    screen_options: list[str] | None = None,
    example_for: Callable[..., Any] = naming_example,
) -> ExportOptions:
    """Render the bulk-export options UI and return a populated ExportOptions.

    ``screen_options`` are the dataset's screen ids (:func:`screen_choices`);
    when there are any, a *Screens* picker narrows the bundle to some of them.

    ``combos`` is the currently filtered trial pool; ``combos_all`` (when given)
    is the whole loaded dataset. Picking the "All" scope switches the scope
    picker — and the export itself — to ``combos_all`` so the trial filters
    are ignored. ``title_pattern``/``caption_pattern`` come from the Scanpath
    rail's **📐 Figure** → **Title & labels** — this panel has no
    copy of that setting of its own.
    """
    st = st_module
    # No expander — the options are always displayed.
    with st.container():
        st.markdown("### Trials to include")
        # The whole-dataset choice lives inside the scope radio.
        scope = _render_scope_picker(
            st,
            combos,
            key_prefix,
            combos_all=combos_all,
            selected_participant=selected_participant,
            selected_trial=selected_trial,
        )
        screens = _render_screen_picker(st, screen_options or [], key_prefix)

        figures = _render_bundle_figures(st, key_prefix)
        st.markdown("### Also include")
        # Per-layer figure breakdown for publication editing.
        separable_layers = _bundle_field(
            st,
            "toggle",
            "Layers as separate files",
            value=False,
            key=f"{key_prefix}_layers",
            help="Export each visual layer as a separate file.",
        )
        # Layers are static vectors/rasters — HTML can't be split. When no
        # vector/raster format is picked, they fall back to SVG (which needs
        # Kaleido/Chrome, unlike the browser-free HTML the user chose), so warn.
        if separable_layers and not figures.raster_formats():
            st.caption(
                f"{ICONS['warning']} HTML figures can't be split, so the layers "
                "export as **SVG**, which needs Chrome, Chromium or Edge. Pick SVG, "
                "PDF, TIFF or PNG above to choose the layer format."
            )
        include_plot_config = _bundle_field(
            st,
            "toggle",
            "Settings file (JSON)",
            value=True,
            key=f"{key_prefix}_cfg",
            help="Include the figure's settings file.",
        )
        include_annotations = _bundle_field(
            st,
            "toggle",
            "Annotations (JSON)",
            value=False,
            key=f"{key_prefix}_annotations",
            help="Include the exported trials' favorites, tags and notes as "
            "annotations.json. You can import it on "
            f"{ICONS['view_data']} Data Management → Annotations.",
        )
        table_choices = ["Fixations", "Raw gaze", "Word measures"]
        if computed_measures_enabled():
            table_choices.append("Computed measures")
        tabular = (
            _bundle_field(
                st,
                "pills",
                "Tabular data",
                options=table_choices,
                vocabulary=tuple(table_choices),
                selection_mode="multi",
                default=[],
                key=f"{key_prefix}_tabular",
                help=(
                    "Choose the data tables to include. Word measures are the reading "
                    "measures provided in your dataset; the app does not compute them."
                ),
            )
            or []
        )
        include_fixations = "Fixations" in tabular
        include_raw_gaze = "Raw gaze" in tabular
        include_measures = "Word measures" in tabular
        include_analysis_family = "Computed measures" in tabular
        any_table = bool(tabular)
        if any_table:
            table_format = as_table_format(
                _bundle_field(
                    st,
                    "segmented_control",
                    "Table format",
                    options=list(TABLE_FORMATS),
                    format_func=TABLE_FORMAT_LABELS.__getitem__,
                    default="csv",
                    key=f"{key_prefix}_fmt",
                )
            )
            combine_trials = _bundle_field(
                st,
                "toggle",
                "Combine all trials into one file per table",
                value=False,
                key=f"{key_prefix}_combine",
                help="Write each table once under aggregate/, with all exported "
                "trials in it, instead of one file per trial.",
            )
        else:
            table_format = as_table_format(st.session_state.get(f"{key_prefix}_fmt"))
            combine_trials = bool(st.session_state.get(f"{key_prefix}_combine", False))

        metadata_fields, trial_metadata_fields, text_metadata_fields = (
            _render_metadata_field_picker(key_prefix, grain)
            for grain in _FIELD_PICKER_STEMS
        )
        naming_slot = st.container()
        if title_pattern or caption_pattern:
            st.caption(
                "The figures use the title and caption set in Plot controls under "
                f"**{ICONS['figure']} Figure** → **Title & labels**."
            )

    from .data_source import current_dataset_name

    options = replace(
        figures,
        include_plot_config=include_plot_config,
        include_annotations=include_annotations,
        include_fixations=include_fixations,
        include_raw_gaze=include_raw_gaze,
        include_measures=include_measures,
        include_analysis_family=include_analysis_family,
        combine_trials=combine_trials,
        separable_layers=separable_layers,
        table_format=table_format,
        title_pattern=title_pattern,
        caption_pattern=caption_pattern,
        # This panel only runs inside the app, so the picker's label is
        # available; `pattern_fields` itself stays session-free.
        dataset_name=current_dataset_name(),
        metadata_fields=metadata_fields,
        trial_metadata_fields=trial_metadata_fields,
        text_metadata_fields=text_metadata_fields,
        scope=scope,
        screens=screens,
    )
    pool = (
        combos_all if options.export_unfiltered and combos_all is not None else combos
    )
    with naming_slot:
        try:
            example = example_for(options, scoped_trials(pool, scope))
        except ValueError as error:
            st.error(str(error))
            options.path_pattern = ""
        else:
            options.path_pattern = _render_naming_options(
                st, options, example, key_prefix
            )
    return options


def _render_screen_picker(
    st: ModuleType, screen_options: list[str], key_prefix: str
) -> tuple[str, ...] | None:
    """The *Screens* row: which screens of each multipart trial go in. Nothing
    picked is every screen (``None``); drawn only for a dataset with screens."""
    if not screen_options:
        return None
    key = f"{key_prefix}_screens"
    # A pick from another dataset names screens this one does not have.
    held = st.session_state.get(key)
    if held is not None:
        kept = [screen for screen in held if screen in screen_options]
        if kept != list(held):
            st.session_state[key] = kept
    picked = (
        _bundle_field(
            st,
            "multiselect",
            "Screens",
            options=screen_options,
            key=key,
            vocabulary=tuple(screen_options),
            placeholder="All screens",
            help="Export only these screens of each trial. Leave empty for all "
            "screens. Trials that show none of the picked screens are left out.",
        )
        or []
    )
    return tuple(cast("list[str]", picked)) if picked else None


def _selected_metadata(
    frame: pd.DataFrame | None, fields: tuple[str, ...] | None, grain: Grain
) -> pd.DataFrame | None:
    """``frame`` narrowed to ``fields`` and its key, or ``None`` to drop it.

    ``fields is None`` keeps every column — the default, so nothing changes for
    a caller that never heard of the opt-out. An **empty** tuple means the user
    cleared the picker: the table is left out of the bundle entirely, rather
    than shipped as a bare list of ids. The key is the grain's id, and for a
    trial table whichever of ``participant_id`` / ``trial_id`` it was attached
    with, since a table shipped without its key cannot be joined back to
    anything.
    """
    if frame is None or fields is None:
        return frame
    if not fields:
        return None
    keys = ("participant_id", "trial_id") if grain is Grain.TRIAL else (grain.key,)
    keep = [name for name in keys if name in frame.columns]
    keep += [name for name in fields if name in frame.columns and name not in keep]
    return frame[keep] if keep else None


def _rows_in_scope(
    frame: pd.DataFrame | None,
    *,
    pairs: set[tuple[str, str]],
    texts: set[str],
    grain: str,
) -> pd.DataFrame | None:
    """``frame``'s rows about what the bundle exports, or ``None`` when none are.

    A bundle's metadata describes only its own readers, trials and texts:
    ``grain`` ``"participant"`` keeps the readers in ``pairs``, ``"trial"`` the
    readings — by the (reader, trial) pair when the table has a reader column,
    else by trial id — and ``"text"`` the texts in ``texts``. Ids compare as
    text, as the metadata module matches them. A table with no key column, or
    no matching row, is left out rather than shipped whole.
    """
    if frame is None or frame.empty:
        return None
    if grain == "participant":
        if "participant_id" not in frame.columns:
            return None
        mask = frame["participant_id"].astype(str).isin({p for p, _ in pairs})
    elif grain == "trial":
        if "trial_id" not in frame.columns:
            return None
        if "participant_id" in frame.columns:
            keys = pd.Series(
                list(
                    zip(
                        frame["participant_id"].astype(str),
                        frame["trial_id"].astype(str),
                        strict=True,
                    )
                ),
                index=frame.index,
                dtype=object,
            )
            mask = keys.isin(pairs)
        else:
            mask = frame["trial_id"].astype(str).isin({t for _, t in pairs})
    else:
        if "text_id" not in frame.columns:
            return None
        mask = frame["text_id"].astype(str).isin(texts)
    kept = frame[mask]
    return None if kept.empty else kept


def _unit_text_ids(combo_row: dict[str, Any], *frames: pd.DataFrame) -> set[str]:
    """Text metadata belonging to one export unit, using the recording tables' precedence."""
    from .metadata import recording_keys, text_keys

    recorded = cast("set[str]", text_keys(recording_keys(*frames)))
    if recorded:
        # Two equally ranked recorded IDs leave the reading unassigned. Its
        # combo row must never pick a winner or revive a synthetic trial ID.
        return recorded if len(recorded) == 1 else set()
    value = combo_row.get("text_id")
    return {str(value)} if pd.notna(value) else set()


#: `index.csv`'s columns, in order.
INVENTORY_COLUMNS = (
    "path",
    "artifact",
    "format",
    "participant_id",
    "trial_id",
    "screen_id",
    "status",
    "note",
    "width_mm",
    "height_mm",
    "dpi",
)


def write_inventory(
    zf: zipfile.ZipFile, inventory: list[dict[str, Any]], path: str = "index.csv"
) -> None:
    """Write ``index.csv``: one row per file in the bundle, plus each requested
    file that failed and each reading skipped. ``status`` is ``written``,
    ``failed`` or ``skipped``; a file type nobody asked for has no row."""
    frame = pd.DataFrame(inventory, columns=list(INVENTORY_COLUMNS))
    zf.writestr(path, frame.to_csv(index=False))


def screen_choices(*frames: pd.DataFrame | None) -> list[str]:
    """The screen ids ``frames`` carry, for the export's screen picker: in the
    order they are shown (their lowest ``screen_index``), then by id. Empty when
    no frame has screens."""
    parts = [
        # De-duplicated first: a raw-gaze table can hold millions of samples.
        frame[
            [c for c in (SCREEN_ID, SCREEN_INDEX) if c in frame.columns]
        ].drop_duplicates()
        for frame in frames
        if frame is not None and not frame.empty and SCREEN_ID in frame.columns
    ]
    if not parts:
        return []
    pairs = pd.concat(parts, ignore_index=True).dropna(subset=[SCREEN_ID])
    pairs[SCREEN_ID] = pairs[SCREEN_ID].astype(str).str.strip()
    pairs = pairs.loc[pairs[SCREEN_ID].ne("")]
    if SCREEN_INDEX not in pairs.columns:
        pairs[SCREEN_INDEX] = float("nan")
    pairs[SCREEN_INDEX] = pd.to_numeric(pairs[SCREEN_INDEX], errors="coerce")
    first = pairs.groupby(SCREEN_ID)[SCREEN_INDEX].min().reset_index()
    first = first.sort_values([SCREEN_INDEX, SCREEN_ID], na_position="last")
    return cast("list[str]", first[SCREEN_ID].tolist())


def export_units(
    combos: pd.DataFrame,
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame | None = None,
    screens: tuple[str, ...] | None = None,
    *,
    include_unassigned: bool = False,
) -> pd.DataFrame:
    """One row per **screen export unit**: each trial in ``combos``, or each of
    its screens when it is a multipart reading. ``combos`` is already scoped.

    ``screens`` (``ExportOptions.screens``) keeps only the units on those
    screen ids, so a trial without screens has none of them and is left out.
    """
    if not any(
        frame is not None and SCREEN_ID in frame
        for frame in (words, fixations, raw_gaze)
    ):
        return (combos if screens is None else combos.iloc[0:0]).reset_index(drop=True)
    rows: list[dict[str, Any]] = []
    for combo in cast("list[dict[str,Any]]", combos.to_dict("records")):
        participant, trial = combo["participant_id"], combo["trial_id"]
        parent_words = extract_trial(words, participant, trial)
        parent_fixations = extract_trial(fixations, participant, trial)
        parent_samples = (
            extract_trial(raw_gaze, participant, trial)
            if raw_gaze is not None and (SCREEN_ID in raw_gaze or include_unassigned)
            else None
        )
        catalog = part_catalog(parent_words, parent_fixations, parent_samples)
        if catalog.empty:
            rows.append(combo)
        else:
            for screen in cast("list[dict[str,Any]]", catalog.to_dict("records")):
                rows.append({**combo, **screen})
            if (
                include_unassigned
                and screens is None
                and any(
                    frame is not None and not _unassigned_rows(frame).empty
                    for frame in (parent_words, parent_fixations, parent_samples)
                )
            ):
                rows.append({**combo, SCREEN_ID: None, _UNASSIGNED: True})
    units = pd.DataFrame(rows)
    if _UNASSIGNED in units:
        units[_UNASSIGNED] = units[_UNASSIGNED].eq(True)
    if screens is None:
        return units
    if units.empty or SCREEN_ID not in units.columns:
        return units.iloc[0:0]
    chosen = {str(screen) for screen in screens}
    keep = units[SCREEN_ID].notna() & units[SCREEN_ID].astype(str).isin(chosen)
    return units[keep].reset_index(drop=True)


@dataclass(frozen=True)
class ExportPlan:
    """What a bundle will hold, worked out before it is built.

    ``layer_files`` is a ceiling: a screen writes one file per layer it
    actually draws, which is only known once its figure is built.
    """

    trials: int
    units: int
    figure_files: int
    layer_files: int


def count_export_units(
    combos: pd.DataFrame,
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame | None = None,
) -> int:
    """``len(export_units(...))`` — without walking every trial when no frame
    carries screens, the common case, where each trial is one unit."""
    return len(export_units(combos, words, fixations, raw_gaze))


def count_export(
    combos: pd.DataFrame,
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame | None = None,
    screens: tuple[str, ...] | None = None,
) -> tuple[int, int]:
    """``(trials, units)`` a bundle of ``combos`` exports: with ``screens``
    chosen, only the trials that show one of them count."""
    if screens is None:
        return len(combos), count_export_units(combos, words, fixations, raw_gaze)
    units = export_units(combos, words, fixations, raw_gaze, screens)
    if units.empty:
        return 0, 0
    trials = units[["participant_id", "trial_id"]].drop_duplicates()
    return len(trials), len(units)


def _keep_unit_trials(combos: pd.DataFrame, units: pd.DataFrame) -> pd.DataFrame:
    """``combos`` cut to the trials ``units`` still holds — after a screen
    choice, the trials the bundle actually exports."""
    if units.empty:
        return combos.iloc[0:0]
    keys = set(
        zip(
            units["participant_id"].astype(str),
            units["trial_id"].astype(str),
            strict=True,
        )
    )
    held = [
        (str(pid), str(tid)) in keys
        for pid, tid in zip(combos["participant_id"], combos["trial_id"], strict=True)
    ]
    return combos[held]


def plan_from_counts(trials: int, units: int, options: ExportOptions) -> ExportPlan:
    """:class:`ExportPlan` for known trial and unit counts — the formats'
    multiplication, apart from the (slower) unit expansion."""
    return ExportPlan(
        trials=trials,
        units=units,
        figure_files=units * len(options.figure_formats()),
        layer_files=units * len(SCANPATH_LAYER_ORDER) * len(options.layer_formats()),
    )


def describe_plan(plan: ExportPlan, *, total_trials: int | None = None) -> str:
    """One line for the panel: what Build export is about to write."""

    def plural(n: int, word: str) -> str:
        return f"{n:,} {word}{'' if n == 1 else 's'}"

    readings = plural(plan.trials, "trial")
    if total_trials is not None and plan.trials < total_trials:
        readings = f"{plan.trials:,} of {plural(total_trials, 'trial')}"
    if plan.units != plan.trials:
        readings += f" ({plural(plan.units, 'screen')})"
    parts = []
    if plan.figure_files:
        parts.append(plural(plan.figure_files, "figure file"))
    if plan.layer_files:
        parts.append(f"up to {plural(plan.layer_files, 'layer file')}")
    if not parts:
        return f"Exports {readings}."
    return f"Exports {readings}: {' and '.join(parts)}."


def _bundle_corpus(settings: Mapping[str, Any], dataset_name: str) -> str | None:
    """The public corpus a bundle's trials come from (`citation.corpus_for`).

    The app's export names its dataset by its token, ``data_source``. A
    script's names it only by ``ExportOptions.dataset_name``, as the app lists
    it, so a built-in source's shown name counts too, unless a dataset saved
    on this computer is listed under that name: then it is the user's own.
    """
    source = settings.get("data_source")
    if source:
        return corpus_for(source)
    if not dataset_name:
        return None
    from .persistence import stored_dataset_names

    return corpus_for(builtin_token(dataset_name, stored_dataset_names))


def _cite_lines(corpus: str | None) -> list[str]:
    """The README's *Cite* section: the software, and the corpus the trials
    come from when it is a public one (`citation.corpus_for`)."""
    lines = [
        "If you use these files in a publication, please cite Scanpath Studio"
        + (f" and {CORPORA[corpus].name}:" if corpus else ":"),
        "",
        f"- {software_apa()}",
    ]
    if corpus:
        lines.append(f"- {CORPORA[corpus].apa()}")
    lines += ["", "`CITATION.bib` has the same as BibTeX."]
    return lines


def _package_version() -> str:
    from scanpath_studio import __version__

    return cast("str", __version__)


def _plural(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def _scope_lines(
    options: ExportOptions, combos: pd.DataFrame, units: pd.DataFrame
) -> list[str]:
    """The README's *Scope* section: which trials the bundle was built from."""
    match options.scope:
        case OneTrial(participant=participant, trial=trial):
            chosen = f"one trial (participant {participant}, trial {trial})"
        case OneParticipant(participant=participant):
            chosen = f"one participant ({participant})"
        case OneText(text=text):
            chosen = f"one text ({text})"
        case AllTrials(ignore_filters=True):
            chosen = "the whole dataset, ignoring the trial filters"
        case AllTrials():
            chosen = "the trials passing the trial filters"
        case _:
            assert_never(options.scope)
    lines = []
    if options.dataset_name:
        lines.append(f"- Dataset: {options.dataset_name}")
    lines += [
        f"- Trials: {chosen}",
        f"- {_plural(len(combos), 'trial')}"
        + (f" ({_plural(len(units), 'screen')})" if len(units) != len(combos) else ""),
    ]
    if options.screens is not None:
        lines.append(f"- Screens: only {', '.join(options.screens)}")
    return lines


@dataclass(frozen=True, eq=False)
class ExportRequest:
    """What a bundle is built from, beside the :class:`ExportOptions` that pick
    its files: the trials and their tables, how each figure is drawn, and what
    travels with them.

    ``combos`` has one row per trial (``participant_id``, ``trial_id`` and the
    trial's other columns, ``text_id`` among them); the options' scope narrows
    it. ``canvas_*``, ``base_font_size``, ``font_family`` and ``x_field`` /
    ``y_field`` draw a figure that has no recorded screen of its own, and
    ``settings`` are the figure's options and the run's context (the data
    source, its references, the preprocessing).

    ``column_names`` is the dataset's map per table
    (``{"fixations": …, "words": …, "raw_gaze": …}``): each table is written
    with the columns its file named under those names, the README's data
    dictionary says where every column came from, and a ``columns.json``
    records the map; patterns accept either name. Without it the tables keep
    the internal names.

    ``metadata`` holds the attached metadata table of each grain, written to
    ``metadata/<grain>s.*`` narrowed to the readers, trials and texts exported
    and to the options' picked fields. ``metadata_rows_for(participant, trial,
    text_id)`` returns a trial's metadata-table rows for ``{table.field}``
    patterns (``metadata.pattern_rows`` in the app).

    ``annotation_records`` are the annotations written as ``annotations.json``
    when ``options.include_annotations`` is set, in
    ``annotations.current_records()``'s shape; only those on the exported
    trials go in, and a screen selection keeps each selected screen's notes and
    its parent trial's note. ``annotation_dataset`` is the dataset they were
    made on, which the file names.

    ``stimulus_image_resolver(words, fixations)`` finds a reading's stimulus
    page when the settings draw one (`plots.reading_stimulus_image` without
    it). ``color_categories`` is every label of a categorical ``color_by`` in
    the dataset (`plots.category_vocabulary`), which each figure assigns its
    category colours over, so the files match the figure on screen; without
    it they are read off ``fixations``. ``setup`` is the dataset's recorded
    setup (its monitor and where each part of it came from), which each
    settings file states.
    """

    combos: pd.DataFrame
    words: pd.DataFrame
    fixations: pd.DataFrame
    _: KW_ONLY
    canvas_width: int
    canvas_height: int
    base_font_size: int
    font_family: str
    x_field: str
    y_field: str
    settings: dict[str, Any]
    raw_gaze: pd.DataFrame | None = None
    column_names: Mapping[str, ColumnNames] | None = None
    metadata: Mapping[Grain, pd.DataFrame | None] = field(default_factory=dict)
    metadata_rows_for: Callable[..., dict[str, Any]] | None = None
    annotation_records: Sequence[dict[str, Any]] | None = None
    annotation_dataset: str | None = None
    stimulus_image_resolver: Callable[..., Any] | None = None
    color_categories: Sequence[str] | None = None
    setup: SetupSnapshot | None = None

    @property
    def axes(self) -> tuple[str, str]:
        return self.x_field, self.y_field


@dataclass(frozen=True)
class PreviousBundle:
    """A bundle built earlier from the same request and options, to repair
    rather than rebuild: its ZIP (bytes, or the session's copy on disk) and
    what building it produced."""

    data: bytes | DiskBundle
    progress: ExportProgress


@dataclass
class BundleContents:
    """File paths, data columns and release notes shown before a bundle is built."""

    files: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def bundle_contents(request: ExportRequest, options: ExportOptions) -> BundleContents:
    """Plan known files and columns without rendering a figure or creating a ZIP."""
    return _BundlePreview(request, options).build()


class _BundlePreview:
    """Accumulate the planned paths and headers, without building figures or tables."""

    def __init__(self, request: ExportRequest, options: ExportOptions) -> None:
        self.request = request
        self.options = options
        words, fixations, raw_gaze = request.words, request.fixations, request.raw_gaze
        self.units = export_units(
            scoped_trials(request.combos, options.scope),
            words,
            fixations,
            raw_gaze,
            options.screens,
            include_unassigned=options.any_table(),
        )
        self.maps = request.column_names or {}
        self.members = ArchiveNames(bundle_member_names(options))
        self.contents = BundleContents()
        self.pairs: set[tuple[str, str]] = set()
        self.texts: set[str] = set()
        self.combined: dict[str, dict[object, None]] = {}
        self.wrote_table = False
        self.includes_word_text = False
        self.metadata = _picked_metadata(request, options)
        self.hidden = {
            table: names.redundant_aliases(frame)
            for table, frame in (
                ("words", words),
                ("fixations", fixations),
                ("raw_gaze", raw_gaze),
            )
            if (names := self.maps.get(table)) and names.entries and frame is not None
        }

    def add(
        self,
        path: str,
        kind: str,
        row: Mapping[str, Any] | None = None,
        columns: Iterable[object] = (),
    ) -> None:
        row = row or {}
        self.contents.files.append(
            {
                "Path": path,
                "Contents": kind,
                "Participant": str(row.get("participant_id", "")),
                "Trial": str(row.get("trial_id", "")),
                "Screen": str(row[SCREEN_ID]) if pd.notna(row.get(SCREEN_ID)) else "",
                "Table columns": ", ".join(map(str, columns)),
            }
        )

    def build(self) -> BundleContents:
        request, options = self.request, self.options
        for path, kind in (
            ("README.md", "Bundle guide"),
            ("CITATION.bib", "Citation"),
            ("index.csv", "File inventory"),
        ):
            self.add(path, kind)
        for row, layout, frames in _readings_with_files(
            self.units,
            request.words,
            request.fixations,
            request.raw_gaze,
            options,
            settings=request.settings,
            axes=request.axes,
            names=across_tables(self.maps),
            metadata_rows_for=request.metadata_rows_for,
            members=self.members,
        ):
            if layout is not None:
                self.add_reading(row, layout, frames)
        self.add_tables()
        self.add_notes()
        return self.contents

    def add_reading(
        self, row: dict[str, Any], layout: UnitFiles, frames: _Frames
    ) -> None:
        text_metadata = self.metadata[Grain.TEXT]
        pid, tid = str(row["participant_id"]), str(row["trial_id"])
        self.pairs.add((pid, tid))
        if text_metadata is not None and not text_metadata.empty:
            self.texts.update(_unit_text_ids(row, *frames))
        headers = {}
        for artifact, frame in _plain_tables(self.options, *frames).items():
            table = _ARTIFACT_TABLE[artifact]
            if table == "words" and "text" in frame.columns:
                self.includes_word_text = True
            headers[artifact] = as_written(
                shareable_frame(frame, table=table),
                self.maps.get(table),
                self.hidden.get(table),
            ).columns
            if self.options.combine_trials:
                self.combined.setdefault(artifact, {}).update(
                    dict.fromkeys(headers[artifact])
                )
            self.wrote_table = True
        for (artifact, _fmt), path in layout.paths.items():
            self.add(path, artifact, row, headers.get(artifact, ()))

    def add_tables(self) -> None:
        for artifact, columns in self.combined.items():
            for fmt in self.options.table_formats():
                self.add(f"aggregate/all_{artifact}.{fmt}", artifact, columns=columns)
        for grain in Grain:
            frame = _rows_in_scope(
                self.metadata[grain], pairs=self.pairs, texts=self.texts, grain=grain
            )
            if frame is not None:
                for fmt in self.options.table_formats():
                    self.add(
                        f"metadata/{grain.plural}.{fmt}",
                        f"{grain.title()} metadata · {_plural(len(frame), 'row')}",
                        columns=frame.columns,
                    )
                self.wrote_table = True

    def add_notes(self) -> None:
        notes = (
            _annotations_in_scope(
                self.units, self.options.screens, self.request.annotation_records
            )
            if self.options.include_annotations
            else []
        )
        if notes:
            self.add("annotations.json", _plural(len(notes), "annotation record"))
        if self.wrote_table and (
            "csv" in self.options.table_formats()
            or any(names.entries for names in self.maps.values())
        ):
            self.add("columns.json", "Column dictionary")
        if self.wrote_table and "csv" in self.options.table_formats():
            self.add("read_csv.R", "R import example")
        if self.includes_word_text:
            self.contents.notes.append(
                "Word-measure tables include the recorded stimulus words. Figure text masking applies to figures only."
            )
        if self.options.needs_figure() and self.request.settings.get(
            "show_stimulus_image"
        ):
            self.contents.notes.append(
                "Figures can include the stimulus image where an image is available and permitted."
            )
        if self.options.separable_layers:
            self.contents.notes.append(
                "The figure's visible layers determine the additional layer files. Their final paths appear in index.csv."
            )
        if self.options.include_analysis_family:
            self.add("run_config.json", "Analysis settings")
            self.contents.notes.append(
                "Computed tables depend on each reading. The finished index lists them, and the column dictionary describes the CSV fields."
            )


def _picked_metadata(
    request: ExportRequest, options: ExportOptions
) -> dict[Grain, pd.DataFrame | None]:
    """Each grain's attached table, narrowed to the fields the options pick."""
    return {
        grain: _selected_metadata(
            request.metadata.get(grain), options.metadata_fields_for(grain), grain
        )
        for grain in Grain
    }


def _annotations_in_scope(
    units: pd.DataFrame,
    screens: tuple[str, ...] | None,
    annotation_records: Sequence[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    annotations_kept: list[dict[str, Any]] = []
    if annotation_records and not units.empty:
        from .annotations import records_in, records_to_store

        trials = zip(units["participant_id"], units["trial_id"], strict=True)
        annotations_kept = records_in(
            records_to_store(list(annotation_records)), trials
        )
        if screens is not None:
            selected = set(
                units[["participant_id", "trial_id", SCREEN_ID]]
                .astype(str)
                .itertuples(index=False, name=None)
            )
            annotations_kept = [
                record
                for record in annotations_kept
                if SCREEN_ID not in record
                or (record["participant_id"], record["trial_id"], record[SCREEN_ID])
                in selected
            ]
    return annotations_kept


def bulk_export(
    request: ExportRequest,
    options: ExportOptions,
    *,
    sink: zipfile.ZipFile | None = None,
    resume: PreviousBundle | None = None,
    progress_callback: Callable[[ExportProgress], None] | None = None,
    status_callback: StatusCallback | None = None,
) -> tuple[bytes | DiskBundle | None, ExportProgress]:
    """Build a zip archive of the selected artifacts and return its bytes.

    ``sink`` is an open ZIP to write into instead — the app's, on temporary
    disk (`export_archive.build_download`); the first return value is then
    ``None``.

    ``resume`` is a bundle built earlier from this same request and options:
    only its failed figure and layer files are drawn again, under the names it
    gave them, and every other file is copied from it. With none failed it is
    handed back as it is. A reading it holds that the request no longer has
    raises ``ValueError``.

    ``status_callback`` is invoked with each stage of the build, and with
    each reading drawn; ``progress_callback`` with an ExportProgress after
    every trial of a new bundle.

    Raises ``ValueError`` before any work when ``options.path_pattern`` is not
    a path that stays inside the ZIP (:func:`path_structure_error`).
    """
    # Every reading is sliced out of the same tables: a caller's own frames
    # (the API's, the CLI's) are hashed once for the whole bundle.
    with frames_held(request.words, request.fixations, request.raw_gaze):
        if resume is None:
            return write_bundle(
                request,
                options,
                sink=sink,
                progress_callback=progress_callback,
                status_callback=status_callback,
            )
        from .export_retry import retry_failed_figures

        return retry_failed_figures(
            request, options, resume, sink=sink, status_callback=status_callback
        )


def _bundle_cite_lines(refs: list[dict[str, Any]], corpus: str | None) -> list[str]:
    """The README's *Cite* section: the software, then the references the
    dataset carries, or the corpus's own when it carries none."""
    if refs:
        cite_lines = [f"- {software_apa()}"]
        for ref in refs:
            role = (
                "Dataset for the exported trials"
                if ref["side"] == "A"
                else "Second dataset in the on-screen comparison"
            )
            cite_lines.append(f"- {role}: {dataset_credit.reference_text(ref, 'apa')}")
        cite_lines.extend(("", "`CITATION.bib` contains the references in BibTeX."))
    else:
        cite_lines = _cite_lines(corpus)
    return cite_lines


@dataclass
class _ReadmeFacts:
    """What the bundle README's opening sections say, decided before any
    trial is written."""

    options: ExportOptions
    combos: pd.DataFrame
    units: pd.DataFrame
    cite_lines: list[str]
    has_annotations: bool
    #: Each written table's columns, as `columns.json` lists them.
    written: dict[str, list[dict[str, Any]]]
    maps: dict[str, ColumnNames]
    measures_wanted: bool
    #: The reading measures the dataset brought.
    brought: list[str]


def _bundle_readme_lines(facts: _ReadmeFacts) -> list[str]:
    """The bundle README's lines up to its reading measures; the writer adds
    the rest as it learns what the bundle holds."""
    options, combos, units = facts.options, facts.combos, facts.units
    written, maps = facts.written, facts.maps
    measures_wanted, brought = facts.measures_wanted, facts.brought
    measure_headers = {
        row["canonical"]: row["column"] for row in written.get("words", [])
    }
    return [
        "# Bulk export",
        f"Generated: {_local_stamp()}",
        "",
        f"Made with: {CITATION['title']}",
        f"Version: {_package_version()}",
        f"DOI: https://doi.org/{CITATION['doi']}",
        "",
        "## Cite",
        *facts.cite_lines,
        "",
        "## Scope",
        *_scope_lines(options, combos, units),
        "",
        "## Layout",
        "- `index.csv` lists every file in this bundle (its path, what it is, "
        "its participant, trial and screen), plus every requested file that "
        "failed (`status` = `failed`) or was skipped (`skipped`). File types "
        "you did not request are not listed.",
        "- `per_trial/<participant>__<trial>/` holds each trial's files, "
        "unless the File naming pattern put them elsewhere (`index.csv` has "
        "every path). A file whose name is already taken in the bundle has "
        "`-2`, `-3` … added to its name.",
        "- A trial shown on several screens adds `screens/screen-001-<id>/` "
        "inside its folder.",
        *(
            [
                "- `aggregate/` holds each table once, with all trials in this "
                "run (*Combine all trials into one file per table*)."
            ]
            if options.combine_trials and options.any_table()
            else (
                ["- `aggregate/` holds the reader summary across all trials."]
                if options.include_analysis_family
                else []
            )
        ),
        *(
            [
                "- `annotations.json` holds the favorites, tags and notes on "
                "these trials; import it on the app's Data Management page → Annotations."
            ]
            if facts.has_annotations
            else []
        ),
        "",
        "## Data dictionary",
        *(
            [
                "Columns keep the names they have in the dataset's files. A "
                "column Scanpath Studio built, converted or computed has its "
                "internal name. `columns.json` maps each column below to its "
                "internal name, for scripts that work across datasets. Columns "
                "not listed keep their names. Tables the app derives (summaries, "
                "saccades) use the dataset's names for the ids and the app's "
                "names for the values they add.",
                *dictionary_lines(written, maps),
                *(
                    ["", "Reading measures in the word tables:"]
                    if measures_wanted
                    else []
                ),
            ]
            if any(written.values())
            else [
                "Column names (Scanpath Studio's standard names):",
                "- participant_id, trial_id, text_id, word_id",
                "- screen_id, screen_index (multipart trials only)",
                "- x, y, width, height (word bounding boxes in screen px)",
                "- x, y, duration_ms, timestamp_ms (fixations)",
            ]
        ),
        *(
            [f"- {measure_headers.get(column, column)}" for column in brought]
            if brought
            else ["- (no reading measures; see below)"]
            if measures_wanted
            else []
        ),
        "",
        "## Reading measures",
        "The word tables carry the reading measures that came with the dataset, "
        "as mapped on the app's Data Management page. Scanpath Studio computes "
        "none of them.",
        *(
            [
                "",
                "This dataset has none, so the bundle has no word-measure table. "
                "To add them, map them in the app on Data Management → Edit "
                "dataset → Reading measures.",
            ]
            if measures_wanted and not brought
            else []
        ),
    ]


def write_bundle(
    request: ExportRequest,
    options: ExportOptions,
    *,
    sink: zipfile.ZipFile | None = None,
    retry: RetryPlan | None = None,
    progress_callback: Callable[[ExportProgress], None] | None = None,
    status_callback: StatusCallback | None = None,
) -> tuple[bytes | None, ExportProgress]:
    """:func:`bulk_export`'s writer. ``retry`` narrows it to the failed files
    of an earlier bundle, which :mod:`export_retry` then merges back in."""

    writer = _BundleWriter(
        request,
        options,
        retry=retry,
        progress_callback=progress_callback,
        status_callback=status_callback,
    )
    return writer.write(sink)


class _BundleWriter:
    """One archive, including the shared name registry and the running inventory."""

    def __init__(
        self,
        request: ExportRequest,
        options: ExportOptions,
        *,
        retry: RetryPlan | None,
        progress_callback: Callable[[ExportProgress], None] | None,
        status_callback: StatusCallback | None,
    ) -> None:
        self.request = request
        self.options = options
        self.retry = retry
        self.progress_callback = progress_callback
        self.status_callback = status_callback
        settings = request.settings
        words, fixations, raw_gaze = request.words, request.fixations, request.raw_gaze
        self.setup = request.setup.to_dict() if request.setup is not None else None
        pattern_problem = path_structure_error(options.path_pattern)
        if pattern_problem:
            raise ValueError(pattern_problem)
        self.color_categories = (
            category_vocabulary(settings.get("color_by"), fixations)
            if request.color_categories is None
            else tuple(request.color_categories)
        )
        self.column_labels = table_figure_labels(
            request.column_names or {},
            {
                table: frame.columns
                for table, frame in (
                    ("words", words),
                    ("fixations", fixations),
                    ("raw_gaze", raw_gaze),
                )
                if frame is not None
            },
        )
        self.combos = scoped_trials(request.combos, options.scope)
        self.units = export_units(
            self.combos,
            words,
            fixations,
            raw_gaze,
            options.screens,
            include_unassigned=options.any_table(),
        )
        if options.screens is not None:
            # Only the trials that show a chosen screen are exported — for the
            # annotations, the README and every per-trial table alike.
            self.combos = _keep_unit_trials(self.combos, self.units)
        if retry is not None:
            self.units = retry.select_units(self.units)
        # The annotations, cut to the exported trials once: the README says the
        # file is there exactly when the writer below writes it.
        self.annotations_kept = (
            _annotations_in_scope(
                self.units, options.screens, request.annotation_records
            )
            if options.include_annotations
            else []
        )
        self.whole = self.prepare_columns()
        self.progress = ExportProgress(total_trials=len(self.units))
        self.started = perf_counter()
        emit_status(
            status_callback,
            ExportStage.PREPARING,
            "Preparing trials and export manifest…",
            started_at=self.started,
        )

    def prepare_columns(self) -> dict[str, pd.DataFrame]:
        request = self.request
        words, fixations, raw_gaze = request.words, request.fixations, request.raw_gaze
        self.maps = {
            table: names
            for table, names in (request.column_names or {}).items()
            if names is not None and names.entries
        }
        self.every_table = across_tables(self.maps)
        # Each table's columns as written, decided once from the whole table so
        # every per-trial file of it has the same columns — and what `columns.json`
        # and the README then describe.
        whole = {
            table: shareable_frame(frame, table=table)
            for table, frame in (
                ("fixations", fixations),
                ("words", words),
                ("raw_gaze", raw_gaze),
            )
            if table in self.maps and frame is not None and not frame.empty
        }
        self.hidden = {
            table: self.maps[table].redundant_aliases(frame)
            for table, frame in whole.items()
        }

        return whole

    def describe_tables(self, whole: dict[str, pd.DataFrame]) -> None:
        options, words = self.options, self.request.words
        # The export writes the reading measures the dataset
        # brought and computes none — so with none, the word tables are left out
        # and the README says why.
        self.measures_wanted = (
            options.include_measures or options.include_analysis_family
        )
        self.brought = brought_reading_measures(words)
        # What the bundle's own tables are written as, for its README and its
        # `columns.json`: only the tables it writes.
        exported = {
            "fixations": options.include_fixations or options.include_analysis_family,
            "words": self.measures_wanted and bool(self.brought),
            "raw_gaze": options.include_raw_gaze,
        }
        self.written = {
            table: written_columns(frame, self.maps[table])
            for table, frame in whole.items()
            if exported[table]
        }

    def write(
        self, sink: zipfile.ZipFile | None
    ) -> tuple[bytes | None, ExportProgress]:
        buf = None
        if sink is None:
            buf = io.BytesIO()
            sink = zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED)
        self.zf = sink
        self.reserve_names()
        self.describe_tables(self.whole)
        self.write_preamble()
        self.metadata = _picked_metadata(self.request, self.options)
        self.write_readings()
        self.write_aggregates()
        self.write_metadata()
        self.write_annotations()
        self.finalize()
        self.progress.files_written = len(self.zf.namelist())
        self.zf.close()
        result = buf.getvalue() if buf is not None else None
        emit_status(
            self.status_callback,
            ExportStage.READY,
            "Export archive is ready.",
            started_at=self.started,
            completed=self.progress.finished_trials,
            total=self.progress.total_trials,
        )
        return result, self.progress

    def reserve_names(self) -> None:
        # Every member's name comes from one registry, with the bundle's own files
        # reserved first. A trial's file the path pattern names like one of them, or
        # like another trial's, gets a `-2` instead of a second member of that name —
        # which would hide the README behind a plot config, and leave the inventory
        # pointing at whichever one a reader happened to open.
        reserved = set(bundle_member_names(self.options))
        if self.retry is not None:
            reserved.update(self.retry.reserved)
        self.members = ArchiveNames(reserved)
        # The bundle's inventory, written last as `index.csv`: every file in it at
        # its actual path, and every requested file that failed, with the reading
        # and screen it belongs to.
        self.inventory: list[dict[str, Any]] = []

        # Each table's per-trial frames, stacked into `aggregate/all_<table>`
        # when the tables are combined. The family's words + fixations are kept
        # either way, for the reader summary, which only exists across trials.
        self.combined: dict[str, list[pd.DataFrame]] = {}
        self.family_words: list[pd.DataFrame] = []
        self.family_fixations: list[pd.DataFrame] = []
        # The readers, trials and texts the bundle actually holds — what its
        # metadata tables are narrowed to at the end.
        self.exported_pairs: set[tuple[str, str]] = set()
        self.exported_texts: set[str] = set()
        self.csv_dictionary = CsvDictionary()

    def record(
        self,
        path: str,
        artifact: str,
        status: str,
        unit: Mapping[str, object] | None = None,
        note: str = "",
        *,
        fmt: str | None = None,
        dimensions: Mapping[str, object] | None = None,
    ) -> None:
        self.inventory.append(
            {
                "path": path,
                "artifact": artifact,
                "format": PurePosixPath(path).suffix.lstrip(".")
                if fmt is None
                else fmt,
                "participant_id": (unit or {}).get("participant_id", ""),
                "trial_id": (unit or {}).get("trial_id", ""),
                "screen_id": (unit or {}).get("screen_id", ""),
                "status": status,
                "note": note,
                **(dimensions or {}),
            }
        )

    def write_preamble(self) -> None:
        settings = self.request.settings
        corpus = _bundle_corpus(settings, self.options.dataset_name)
        refs = settings.get("dataset_references") or []
        self.readme_lines = _bundle_readme_lines(
            _ReadmeFacts(
                options=self.options,
                combos=self.combos,
                units=self.units,
                cite_lines=_bundle_cite_lines(refs, corpus),
                has_annotations=bool(self.annotations_kept),
                written=self.written,
                maps=self.maps,
                measures_wanted=self.measures_wanted,
                brought=self.brought,
            )
        )
        self.readme_path = self.members.own("README.md")
        self.record(self.readme_path, "readme", "written")
        path = self.members.own("CITATION.bib")
        citations = (
            dataset_credit.cited_text("bibtex", refs)
            if refs
            else cite("bibtex", corpus)
        )
        self.zf.writestr(path, citations + "\n")
        self.record(path, "citation", "written")
        if self.options.include_analysis_family:
            path = self.members.own("run_config.json")
            self.zf.writestr(
                path,
                json.dumps(
                    {
                        "generated_at": datetime.now(UTC).isoformat(),
                        "settings": settings,
                        "preprocessing": settings.get("preprocessing", {}),
                    },
                    indent=2,
                    default=str,
                ),
            )
            self.record(path, "run_config", "written")

    def write_readings(self) -> None:
        options, retry, units = self.options, self.retry, self.units
        needs_kaleido = (
            options.needs_kaleido() if retry is None else retry.needs_kaleido()
        )
        emit_status(
            self.status_callback,
            (
                ExportStage.STARTING_RENDERER
                if needs_kaleido
                else ExportStage.ENCODING_WRITING
            ),
            (
                "Starting the browser that draws the figures…"
                if needs_kaleido
                else "Writing selected files…"
            ),
            started_at=self.started,
        )
        # One warm Kaleido browser for every trial's figure (see _figure_renderer)
        # instead of cold-starting Chrome on each render. HTML needs no browser, so
        # only spin Kaleido up when a raster/vector format was requested (combined
        # figure or the per-layer breakdown).
        readings = self.planned_readings()
        with (
            _figure_renderer(len(units) if needs_kaleido else 0) as render,
            ThreadPoolExecutor(max_workers=1)
            if needs_kaleido and len(units) > 1
            else nullcontext(None) as worker,
        ):
            for reading, get_figure in _figures_for_readings(
                self.reading_inputs(readings),
                self.build_figure,
                worker,
                options,
            ):
                # Stop may have been pressed after this reading was prepared.
                if worker is not None:
                    self.checkpoint()
                _ReadingWriter(self, reading, render).write(get_figure)

    def planned_readings(self) -> Iterable[tuple[dict[str, Any], UnitFiles | None]]:
        request, options, units = self.request, self.options, self.units
        if (
            options.separable_layers or options.include_analysis_family
        ) and self.retry is None:
            # Reserve all standard paths before the first layer or derived table can claim one.
            return [
                (row, plan)
                for row, plan, _frames in _readings_with_files(
                    units,
                    request.words,
                    request.fixations,
                    request.raw_gaze,
                    options,
                    settings=request.settings,
                    axes=request.axes,
                    names=self.every_table,
                    metadata_rows_for=request.metadata_rows_for,
                    members=self.members,
                )
            ]
        return (
            (dict(zip(units.columns, values, strict=True)), None)
            for values in units.itertuples(index=False, name=None)
        )

    def checkpoint(self) -> None:
        try:
            report_progress(
                self.progress.finished_trials,
                self.progress.total_trials,
                unit="screens",
            )
        except BaseException:
            self.zf.close()
            raise

    def reading_inputs(
        self, readings: Iterable[tuple[dict[str, Any], UnitFiles | None]]
    ) -> Iterator[_ExportReading]:
        request = self.request
        words, fixations, raw_gaze = request.words, request.fixations, request.raw_gaze
        settings, x_field, y_field = request.settings, request.x_field, request.y_field
        for combo, layout in readings:
            self.checkpoint()
            participant, trial = combo["participant_id"], combo["trial_id"]
            screen_id = combo.get(SCREEN_ID)
            trial_words, trial_fix, trial_raw_gaze = _unit_frames(
                participant,
                trial,
                screen_id,
                words,
                fixations,
                raw_gaze=raw_gaze,
                elapsed_axis=chart_axes.ELAPSED in (x_field, y_field),
                unassigned=combo.get(_UNASSIGNED, False),
            )

            frames = trial_words, trial_fix, trial_raw_gaze
            if all(frame.empty for frame in frames):
                yield _ExportReading(
                    combo,
                    layout,
                    frames,
                    request.canvas_width,
                    request.canvas_height,
                    settings,
                )
                continue
            # A screen's own canvas, for its figure and its plot config alike.
            unit_canvas = (
                screen_canvas_size(trial_words)
                or screen_canvas_size(trial_fix)
                or screen_canvas_size(trial_raw_gaze)
            )
            unit_width = int(unit_canvas[0] if unit_canvas else request.canvas_width)
            unit_height = int(unit_canvas[1] if unit_canvas else request.canvas_height)
            unit_settings = self.reading_settings(frames, unit_width, unit_height)
            yield _ExportReading(
                combo, layout, frames, unit_width, unit_height, unit_settings
            )

    def reading_settings(
        self, frames: _Frames, unit_width: int, unit_height: int
    ) -> dict[str, Any]:
        request = self.request
        settings, x_field, y_field = request.settings, request.x_field, request.y_field
        trial_words, trial_fix, _ = frames
        unit_settings = dict(settings)
        if "show_stimulus_image" in settings and (
            request.stimulus_image_resolver is not None
            or not settings.get("background_image")
        ):
            resolver = request.stimulus_image_resolver or reading_stimulus_image
            page = (
                resolver(trial_words, trial_fix)
                if settings.get("show_stimulus_image")
                and not settings.get("stimulus_image_upload_uri")
                else None
            )
            unit_settings.update(
                stimulus_image_settings(
                    settings,
                    (unit_width, unit_height),
                    page,
                )
            )
            # The resolver has already allowed or refused this page.
            # Never retry an app-refused server path in the builder.
            unit_settings["show_stimulus_image"] = False
        if "illustration_reasons" not in settings:
            reasons = illustration_reasons(
                {**unit_settings, "x_field": x_field, "y_field": y_field},
                data_source=settings.get("data_source"),
                synthetic=bool(settings.get("synthetic_source")),
                static=True,
            )
            unit_settings["illustration_reasons"] = resolve_label_reasons(
                str(settings.get("illustration_label", "Auto")).title(),
                reasons,
            )

        return unit_settings

    def build_figure(self, reading: _ExportReading) -> _BuiltFigure:
        request = self.request
        settings, x_field, y_field = request.settings, request.x_field, request.y_field
        base_font_size, font_family = request.base_font_size, request.font_family
        trial_words, trial_fix, trial_raw_gaze = reading.frames
        unit_settings = reading.settings
        unit_width, unit_height = reading.width, reading.height
        # Apply the drift correction to the
        # figure's fixations (a no-op when "Off"), so the batch
        # matches the corrected figure on screen. `trial_fix` itself
        # stays uncorrected — the tables below export the recording.
        fig_fix, connector_y = _drift_corrected_for_figure(
            trial_fix, trial_words, settings
        )
        render_values = {
            name: unit_settings[name]
            for name in accepted("static")
            if name in unit_settings
        }
        render_settings = FigureSettings.from_mapping(
            render_values,
            canvas_width=unit_width,
            canvas_height=unit_height,
            base_font_size=int(base_font_size),
            font_family=font_family,
            x_field=x_field,
            y_field=y_field,
            show_connectors=connector_y is not None,
            connector_y=connector_y,
            # A corrected figure colours by line, exactly as the
            # on-screen static path forces it (tabs.py's drift-
            # correction overrides) — else the batch differs in
            # colouring.
            color_by_line=bool(settings.get("color_by_line", False))
            or fig_fix is not trial_fix,
            color_categories=self.color_categories,
            column_labels=self.column_labels,
        )
        # The trial's own samples, as the live figure
        # gets them (the layer self-gates on `show_raw_gaze`).
        fig = make_scanpath_figure(
            trial_words,
            fig_fix,
            settings=render_settings,
            raw_gaze=trial_raw_gaze if not trial_raw_gaze.empty else None,
        )
        return fig, render_settings

    def write_table(
        self, path: str, artifact: str, frame: pd.DataFrame, fmt: TableFileFormat
    ) -> None:
        table = _ARTIFACT_TABLE.get(artifact)
        if table is not None and table in self.maps:
            names, hidden = self.maps[table], self.hidden.get(table)
        else:
            names, hidden = self.every_table.identity(), None
        _write_table(
            self.zf,
            path,
            frame,
            fmt,
            names,
            hidden=hidden,
            dictionary=self.csv_dictionary,
            table=_ARTIFACT_TABLE.get(artifact, "derived"),
        )

    def write_aggregates(self) -> None:
        # A reader summary has no per-trial form, so it is written across the
        # exported trials whether or not the tables are combined.
        if self.options.include_analysis_family and self.family_words:
            summary = reader_summary_table(
                pd.concat(self.family_words, ignore_index=True),
                pd.concat(self.family_fixations, ignore_index=True),
            )
            if not summary.empty:
                self.combined["reader_summary"] = [summary]
        stacked = {
            artifact: pd.concat(frames, ignore_index=True)
            for artifact, frames in self.combined.items()
        }
        for fmt in self.options.table_formats():
            for artifact, table in stacked.items():
                path = self.members.own(f"aggregate/all_{artifact}.{fmt}")
                self.write_table(path, artifact, table, fmt)
                self.record(path, artifact, "written")

    def write_metadata(self) -> None:
        # Each attached metadata table travels as its own per-grain file rather
        # than as columns smeared across the trial files — which keeps a reader's,
        # a reading's or a text's attributes distinguishable from the per-fixation
        # measurements on the way out, exactly as on the way in.
        for grain in Grain:
            frame = _rows_in_scope(
                self.metadata[grain],
                pairs=self.exported_pairs,
                texts=self.exported_texts,
                grain=grain,
            )
            if frame is None:
                continue
            for fmt in self.options.table_formats():
                path = self.members.own(f"metadata/{grain.plural}.{fmt}")
                _write_table(
                    self.zf,
                    path,
                    frame,
                    fmt,
                    dictionary=self.csv_dictionary,
                    table="metadata",
                )
                self.record(path, f"{grain}_metadata", "written")

    def write_annotations(self) -> None:
        # The exported trials' annotations, in the Data → Annotations file
        # format, so the bundle's notes can be imported back into the app.
        if self.annotations_kept:
            from .annotations import records_to_store, serialize

            data = serialize(
                records_to_store(self.annotations_kept),
                dataset=self.request.annotation_dataset,
            ).encode("utf-8")
            path = self.members.own("annotations.json")
            self.zf.writestr(path, data)
            self.record(path, "annotations", "written")

    def finalize(self) -> None:
        emit_status(
            self.status_callback,
            ExportStage.FINALIZING,
            "Compressing the zip archive…",
            started_at=self.started,
            completed=self.progress.finished_trials,
            total=self.progress.total_trials,
        )
        if self.csv_dictionary.files:
            path = self.members.own("read_csv.R")
            self.zf.writestr(path, R_IMPORT)
            self.record(path, "r_import", "written")
            self.readme_lines += [
                "",
                "## Reading CSV files in R",
                "",
                'From the extracted bundle folder, run `source("read_csv.R")` with jsonlite installed. '
                "The example reads one table. Edit its path to read another. "
                "`columns.json` records the written column types, measurement units where known, "
                "and how to interpret missing values.",
            ]
        if any(self.written.values()) or self.csv_dictionary.files:
            path = self.members.own("columns.json")
            self.zf.writestr(
                path,
                json.dumps(
                    columns_manifest(self.written) | self.csv_dictionary.manifest(),
                    indent=2,
                ),
            )
            self.record(path, "columns", "written")
        self.zf.writestr(self.readme_path, "\n".join(self.readme_lines))
        write_inventory(self.zf, self.inventory, self.members.own("index.csv"))


class _ReadingWriter:
    """Write one reading against its fixed layout, including partial retries."""

    def __init__(
        self, bundle: _BundleWriter, reading: _ExportReading, render: _Renderer
    ) -> None:
        self.bundle = bundle
        self.options = bundle.options
        self.reading = reading
        self.render = render
        combo = reading.row
        participant = combo["participant_id"]
        trial = combo["trial_id"]
        screen_id = combo.get(SCREEN_ID)
        self.screen_slug = _screen_folder(combo)
        self.slug = f"{_safe_id(participant)}__{_safe_id(trial)}"
        if self.screen_slug:
            self.slug += f"__{self.screen_slug}"
        self.unit_ids = {
            "participant_id": str(participant),
            "trial_id": str(trial),
            "screen_id": str(screen_id) if self.screen_slug else "",
        }

    def write(self, get_figure: Callable[[], _BuiltFigure]) -> None:
        progress = self.bundle.progress
        # Fixations, words and samples can each be the only recording.
        if all(frame.empty for frame in self.reading.frames):
            progress.finished_trials += 1
            progress.trials_skipped += 1
            progress.errors.append(f"{self.slug}: empty data, skipped")
            self.bundle.record(
                "", "reading", "skipped", self.unit_ids, "no data", fmt=""
            )
            if self.bundle.progress_callback:
                self.bundle.progress_callback(progress)
            return
        self.plan()
        self.write_figures(get_figure)
        if self.options.include_plot_config and not self.reading.row.get(_UNASSIGNED):
            self.write_config()
        self.write_tables()
        progress.finished_trials += 1
        if self.bundle.progress_callback:
            self.bundle.progress_callback(progress)
        emit_status(
            self.bundle.status_callback,
            ExportStage.ENCODING_WRITING,
            f"Wrote {progress.finished_trials} of {progress.total_trials}…",
            started_at=self.bundle.started,
            completed=progress.finished_trials,
            total=progress.total_trials,
        )

    def plan(self) -> None:
        combo = self.reading.row
        participant, trial = combo["participant_id"], combo["trial_id"]
        request = self.bundle.request
        text_metadata = self.bundle.metadata[Grain.TEXT]
        retry = self.bundle.retry
        self.bundle.exported_pairs.add((str(participant), str(trial)))
        if text_metadata is not None and not text_metadata.empty:
            self.bundle.exported_texts.update(
                _unit_text_ids(combo, *self.reading.frames)
            )

        self.retry_unit: UnitRetry | None = (
            retry.units[(str(participant), str(trial), self.unit_ids["screen_id"])]
            if retry is not None
            else None
        )
        self.layout = self.reading.layout or _plan_unit(
            combo,
            self.reading.frames,
            self.options,
            settings=request.settings,
            axes=request.axes,
            names=self.bundle.every_table,
            metadata_rows_for=request.metadata_rows_for,
            members=self.bundle.members,
            paths=self.retry_unit.paths if self.retry_unit is not None else None,
        )
        fields = self.layout.fields
        self.title = (
            render_pattern(self.options.title_pattern, fields)
            if self.options.title_pattern
            else ""
        )
        self.caption = (
            render_pattern(self.options.caption_pattern, fields)
            if self.options.caption_pattern
            else ""
        )

    def _path(self, artifact: str, ext: str) -> str:
        if (artifact, ext) in self.layout.paths:
            return self.layout.paths[artifact, ext]
        if self.screen_slug:
            artifact = f"screens/{self.screen_slug}/{artifact}"
        return resolve_export_path(
            self.options.path_pattern,
            self.layout.fields,
            artifact=artifact,
            ext=ext,
            used=self.bundle.members,
        )

    def record_failure(
        self, path: str, artifact: str, fmt: str, exc: BaseException
    ) -> None:
        progress = self.bundle.progress
        progress.figures_failed += 1
        if not isinstance(exc, _SettingsFailure):
            progress.retryable_figures += 1
        label = "layer" if artifact == "layers" else f"{fmt.upper()} {artifact}"
        progress.errors.append(f"{self.slug}: {label} export failed ({exc})")
        self.bundle.record(path, artifact, "failed", self.unit_ids, str(exc), fmt=fmt)

    def record_layer_set_failure(self, exc: BaseException) -> None:
        retry = self.retry_unit
        # Before a successful split we cannot know which layers exist.
        # If only named layers were retried, keep those exact names.
        failed = retry.layer_failures if retry is not None else [("layers", "", "")]
        for artifact, fmt, path in failed:
            self.record_failure(path, artifact, fmt, exc)

    def write_figures(self, get_figure: Callable[[], _BuiltFigure]) -> None:
        combo = self.reading.row
        progress = self.bundle.progress
        figure_formats = [
            fmt
            for fmt in self.options.figure_formats()
            if not combo.get(_UNASSIGNED)
            and (self.retry_unit is None or self.retry_unit.wants("figure", fmt))
        ]
        layer_formats = (
            self.options.layer_formats()
            if not combo.get(_UNASSIGNED)
            and (self.retry_unit is None or self.retry_unit.layer_failures)
            else []
        )
        if not (figure_formats or layer_formats):
            return
        emit_status(
            self.bundle.status_callback,
            ExportStage.RASTERIZING,
            f"Rendering {progress.finished_trials + 1} of {progress.total_trials}…",
            started_at=self.bundle.started,
            completed=progress.finished_trials,
            total=progress.total_trials,
        )
        try:
            fig, render_settings = get_figure()
            # Stamp the title/caption BEFORE measuring the output
            # size — the bands grow the figure, and rendering at the
            # pre-title size would crop them off.
            annotate_figure(
                fig,
                title=self.title,
                caption=self.caption,
                **figure_text_style(render_settings),
            )
        except Exception as exc:
            for fmt in figure_formats:
                self.record_failure(self._path("figure", fmt), "figure", fmt, exc)
            if layer_formats:
                self.record_layer_set_failure(exc)
            return
        # Render at the figure's own fitted size (not the raw
        # monitor canvas) so the exported reading text matches the
        # on-screen scale.
        out_w = int(fig.layout.width or self.reading.width)
        out_h = int(fig.layout.height or self.reading.height)
        for fmt in figure_formats:
            self.write_image(fig, "figure", fmt, (out_w, out_h))
        if layer_formats:
            self.write_layers(fig, layer_formats, (out_w, out_h))

    def write_layers(
        self, fig: go.Figure, layer_formats: list[str], size: tuple[int, int]
    ) -> None:
        try:
            names = self.retry_unit.layer_names if self.retry_unit is not None else None
            layers = (
                split_scanpath_layers(fig)
                if names is None
                else split_scanpath_layers(fig, only=names)
            )
        except Exception as exc:
            self.record_layer_set_failure(exc)
            return
        for layer_name, layer_fig in layers.items():
            artifact = f"layer:{layer_name}"
            for fmt in layer_formats:
                if self.retry_unit is not None and not self.retry_unit.wants(
                    artifact, fmt
                ):
                    continue
                self.write_image(layer_fig, artifact, fmt, size)

    def write_image(
        self, fig: go.Figure, artifact: str, fmt: str, size: tuple[int, int]
    ) -> None:
        # Layers reserve their path even on failure, so it stays available for retry.
        layer = artifact.removeprefix("layer:")
        path = self._path(f"layers/{layer}", fmt) if artifact != "figure" else None
        out_w, out_h = size
        try:
            if fmt == "html":
                # Browser-free + interactive; no Kaleido needed.
                data = stamp_html(
                    fig.to_html(
                        include_plotlyjs=html_plotlyjs(
                            self_contained=self.options.html_self_contained
                        ),
                        full_html=True,
                        config={**PLOTLY_CONFIG},
                    )
                ).encode("utf-8")
            else:
                data = _bundle_image(
                    self.render, fig, fmt, out_w, out_h, options=self.options
                )
            if path is None:
                path = self._path("figure", fmt)
            _write_figure_file(self.bundle.zf, path, data, fmt)
        except Exception as exc:
            self.record_failure(
                path if path is not None else self._path("figure", fmt),
                artifact,
                fmt,
                exc,
            )
            return
        self.bundle.record(
            path,
            artifact,
            "written",
            self.unit_ids,
            fmt=fmt,
            dimensions=_print_dimensions(self.options, fmt, out_w, out_h),
        )
        self.bundle.progress.figures_written += 1

    def write_config(self) -> None:
        request = self.bundle.request
        settings = request.settings
        participant, trial = (
            self.reading.row["participant_id"],
            self.reading.row["trial_id"],
        )
        screen_id = self.reading.row.get(SCREEN_ID)
        trial_words, trial_fix, trial_raw_gaze = self.reading.frames
        unit_width, unit_height = self.reading.width, self.reading.height
        x_field, y_field = request.axes
        unit_settings = self.reading.settings
        base_font_size, font_family = request.base_font_size, request.font_family
        # Same guard as _drift_corrected_for_figure: correction runs
        # when an algorithm is set and the trial has both frames.
        algorithm = settings.get("align_algorithm")
        drift_applied = (
            bool(algorithm)
            and str(algorithm) != "Off"
            and not trial_fix.empty
            and not trial_words.empty
        )
        cfg = _plot_config_dict(
            participant,
            trial,
            unit_width,
            unit_height,
            x_field=x_field,
            y_field=y_field,
            settings=unit_settings,
            screen_id=str(screen_id) if self.screen_slug else None,
            drift_applied=drift_applied,
            base_font_size=base_font_size,
            font_family=font_family,
            setup=self.bundle.setup,
        )
        # The title/caption are part of how the figure looked, so
        # the manifest records them verbatim alongside the settings.
        cfg["figure_text"] = {"title": self.title, "caption": self.caption}
        if not trial_raw_gaze.empty:
            cfg["raw_gaze"].update(
                available=True,
                points=len(trial_raw_gaze),
            )
        data = json.dumps(cfg, indent=2).encode("utf-8")
        path = self._path("plot_config", "json")
        self.bundle.zf.writestr(path, data)
        self.bundle.record(path, "plot_config", "written", self.unit_ids)

    def analysis_tables(self) -> dict[str, pd.DataFrame | None]:
        if not self.options.include_analysis_family or self.reading.row.get(
            _UNASSIGNED
        ):
            return {}
        settings = self.bundle.request.settings
        trial_words, trial_fix, trial_raw_gaze = self.reading.frames
        # The word table *is* the measures table — it carries
        # what the dataset brought, and nothing is computed. A trial with no
        # words, or a dataset that brought no measures, writes none.
        per_trial_measures = (
            trial_words
            if self.bundle.measures_wanted
            and self.bundle.brought
            and not trial_words.empty
            else None
        )
        derived = derived_tables(
            trial_words,
            trial_fix,
            raw_gaze=trial_raw_gaze,
            pixels_per_degree=settings.get("pixels_per_degree"),
            short_policy=(settings.get("preprocessing") or {}).get(
                "short_policy", "Off"
            ),
            reader_summary=False,
        )
        family: dict[str, pd.DataFrame | None] = {
            "fixations": derived.pop("fixations"),
            "word_measures": per_trial_measures,
            **derived,
        }
        return family

    def write_tables(self) -> None:
        trial_words, trial_fix, _ = self.reading.frames
        family = self.analysis_tables()
        # The family's word-enriched fixations and its word_measures stand
        # in for the plain Fixations / Word measures files (two members
        # with one name, and a reader keeps only one of them).
        tables = {
            **_plain_tables(self.options, *self.reading.frames),
            **{
                name: frame
                for name, frame in family.items()
                if frame is not None and not frame.empty
            },
        }
        if self.options.combine_trials:
            for artifact, table in tables.items():
                self.bundle.combined.setdefault(artifact, []).append(table)
        else:
            for fmt in self.options.table_formats():
                for artifact, table in tables.items():
                    path = self._path(artifact, fmt)
                    self.bundle.write_table(path, artifact, table, fmt)
                    self.bundle.record(
                        path, artifact, "written", self.unit_ids, fmt=fmt
                    )
        if family:
            # The measured words `derived_tables` summarized: cached by
            # fingerprint, so this is no second build.
            self.bundle.family_words.append(
                compute_word_metrics(trial_words, trial_fix)
                if not trial_fix.empty and not trial_words.empty
                else trial_words
            )
            self.bundle.family_fixations.append(
                cast("pd.DataFrame", family["fixations"])
            )
