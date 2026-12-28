"""Shared constants for the Scanpath Studio app.

What the data, source and session layers share: the columns the package
adds, the experimental-feature gates, the upload limits, the citation, each
data source's identity, the view labels, and the session and layout keys.
Figure defaults and palettes are in `figure_style`, the icon vocabulary in
`icons`, and the app theme in `styles`.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable, Mapping
from typing import TYPE_CHECKING, Protocol, TypedDict, TypeVar, cast

from .build_info import DOCS_ROOT
from .icons import ICONS

if TYPE_CHECKING:
    import pandas as pd

PACKAGE_NAME = "scanpath_studio"

#: On raw gaze imported with no clock: each sample's position in its trial, 1,
#: 2, … — in place of `timestamp_ms`, which such a table does not have
#: (`data.normalize`). A column the user sees and exports, the sample
#: number, so the plot can colour by order without calling it time.
SAMPLE_INDEX = "sample_index"

#: The recorded saccade leaving a fixation, on that fixation's row: its own
#: start and end points (screen px, like ``x`` / ``y``), duration and peak
#: velocity, as the tracker parsed it. Its amplitude is
#: ``next_saccade_amplitude_deg``. A dataset brings them (Data Viewer's
#: ``NEXT_SAC_*`` columns, the EyeLink import); the figure's "Recorded"
#: saccades and `preprocessing.saccade_table` read them.
RECORDED_SACCADE_ENDS = (
    "next_saccade_start_x",
    "next_saccade_start_y",
    "next_saccade_end_x",
    "next_saccade_end_y",
)
RECORDED_SACCADE_COLUMNS = (
    *RECORDED_SACCADE_ENDS,
    "next_saccade_duration_ms",
    "next_saccade_peak_velocity_deg_s",
)


def carries_recorded_saccades(frame: pd.DataFrame | None) -> bool:
    """Whether ``frame``'s fixations hold recorded saccades to draw: every
    `RECORDED_SACCADE_ENDS` column, each with a value somewhere (a Data Viewer
    export writes ``.`` for each one it lacks)."""
    return frame is not None and all(
        column in frame.columns and frame[column].notna().any()
        for column in RECORDED_SACCADE_ENDS
    )


#: A Word ID the data spells as text (``w1``, ``Hello_3``) rather than as a
#: number, as the file spells it. The numeric ``word_id`` every consumer joins
#: on is then the word's position in its text, one number for every reader
#: (`data.normalize`), and a fixation's is looked up through this key
#: (`data.match_text_word_ids`). A
#: column the user sees and exports, under the Word ID column's own name.
WORD_KEY = "word_key"


# --- On/off switches ----------------------------------------------------------
#: The one on/off vocabulary, read case-insensitively and trimmed, by every
#: switch a user types: ``SCANPATH_*`` environment variables, a link's on/off
#: params and the CLI's on/off values. Share writes ``1`` / ``0`` and a
#: settings file JSON ``true`` / ``false``; the rest are the obvious hand-typed
#: synonyms.
SWITCH_ON = frozenset({"1", "true", "yes", "on"})
SWITCH_OFF = frozenset({"0", "false", "no", "off"})


def parse_switch(raw: object) -> bool | None:
    """``True`` / ``False`` for a spelling in `SWITCH_ON` / `SWITCH_OFF`,
    ``None`` for anything else (unset, empty, a typo). Takes any value, not
    just text, because a settings file's JSON booleans arrive as ``bool``
    (read by their ``str``). Each caller decides
    what ``None`` means: a link or a CLI value refuses it, an environment
    variable falls back to its default."""
    if raw is None:
        return None
    text = str(raw).strip().lower()
    if text in SWITCH_ON:
        return True
    if text in SWITCH_OFF:
        return False
    return None


def env_switch(name: str, environ: Mapping[str, str] | None = None) -> bool | None:
    """`parse_switch` of the environment variable ``name``: ``None`` when it
    is unset or not an on/off spelling. Read at call time."""
    return parse_switch((os.environ if environ is None else environ).get(name))


# --- Experimental features ----------------------------------------------------
# Features that are built but not yet validated or fully integrated are off
# unless ``SCANPATH_EXPERIMENTAL`` is set; each gate below names one. This is a
# **visibility gate, not a removal**: the modules behind them stay where they
# are and stay importable.
#
# Polarity is the opposite of `dataset_registry.public_datasets_enabled`: these default
# **off** and the env var turns them on. Read at *call time*, which is both what
# lets a test toggle them and what stops a stale import-time read from making
# one surface disagree with another.
EXPERIMENTAL_ENV_VAR = "SCANPATH_EXPERIMENTAL"


def experimental_features_enabled() -> bool:
    """Whether the experimental features are exposed.

    Off unless ``SCANPATH_EXPERIMENTAL`` is on (`SWITCH_ON`). Every gate
    below reads this one switch.
    """
    return env_switch(EXPERIMENTAL_ENV_VAR) is True


def drift_correction_enabled() -> bool:
    """Whether vertical drift correction / line assignment is exposed.

    Turning it on adds the rail's drift-correction control, the Line
    assignment subtab and `render`'s ``--drift-correction`` flag. Off unless
    ``SCANPATH_EXPERIMENTAL`` is set: the algorithms work, but the subtab is
    unfinished. While it is off, an API call that asks for drift correction
    raises rather than returning uncorrected fixations.
    """
    return experimental_features_enabled()


def similarity_enabled() -> bool:
    """Whether NLD scanpath-similarity scoring is exposed under 🔬 Comparisons.

    Off unless ``SCANPATH_EXPERIMENTAL`` is set: NLD works, but three of the
    table's four metrics are not computed yet.
    """
    return experimental_features_enabled()


def preprocessing_enabled() -> bool:
    """Whether the soft-exclusion / merge pipeline is exposed **in the app**.

    Turning it on adds the 🗂️ Data page's Preprocessing panel. Off unless
    ``SCANPATH_EXPERIMENTAL`` is set: the pipeline is built and tested but not
    yet validated by hand.

    `api.preprocess_data` and `scanpath-studio analyze` are gated by
    `computed_measures_enabled` instead, which raises rather than hides.
    """
    return experimental_features_enabled()


def computed_measures_enabled() -> bool:
    """Whether the numbers Scanpath Studio works out itself are exposed.

    Off unless ``SCANPATH_EXPERIMENTAL`` is set, until each is validated by
    hand: the per-word reading measures (`api.compute_word_metrics`), the
    reader / trial summaries, the analysis tables and `scanpath-studio
    analyze`, the export bundle's measure family, and the Corpus Analysis views
    built on them (Reading summary, Progressive vs regressive, Landing-position
    curve, Participant summary table). Everything that shows the dataset's own
    values stays. Unlike the app-only gates, the API raises and the CLI
    refuses: a script that gets no number is better off than one that gets an
    unchecked one.
    """
    return experimental_features_enabled()


def sentence_analysis_enabled() -> bool:
    """Whether Corpus Analysis offers its **Per sentence** subtab.

    Off unless ``SCANPATH_EXPERIMENTAL`` is set: it works its numbers out from
    the fixation table, while the rest of the page shows only the measures the
    dataset brought, so a dataset with supplied measures and no fixations reads
    as 0 ms and skipped. Off, the subtab is not drawn and its table is never
    computed; `preprocessing.sentence_measures` is untouched
    (`api.analysis_tables` is gated by `computed_measures_enabled`).
    """
    return experimental_features_enabled()


def derived_analysis_tables_enabled() -> bool:
    """Whether the 🗂️ Data page's "🧮 Derived analysis tables" section (Sentences
    / Saccades / Trial summary / Participant summary / Characters) is exposed
    **in the app**.

    Off unless ``SCANPATH_EXPERIMENTAL`` is set, for the same reason as
    `preprocessing_enabled()`: built and tested, not yet validated by hand.
    Off, the section doesn't render *and* its backing computation
    (`data_page._c_derived_tables` — full reading-measure + saccade/sentence/reader
    aggregation) never runs, not just its display — a Data page rerun with the
    flag off does none of that work. Scope is the **app** only:
    `preprocessing.py`'s own table builders are untouched and still directly
    callable.
    """
    return experimental_features_enabled()


def data_checks_enabled() -> bool:
    """Whether the data checks are exposed as a feature of their own: the 🗂️
    Data page's *Data checks* panel (recording quality checks, the comparison
    with planned trials, the affected-readings review), ``api.check_data_health``
    and the CLI's ``check`` command.

    Off unless ``SCANPATH_EXPERIMENTAL`` is set: the checks are built and
    tested, but which of them earn a place in the default build is not yet
    settled. Off, the panel is not offered, the API raises and the CLI hides
    its command. The Scanpath view's notice when a check flags most of a table
    (`data_page.render_data_health_notice`) stays, since a column mapped to the
    wrong field still draws a plausible figure; it just doesn't point at the
    panel. ``data_health.py`` and ``study_checks.py`` stay importable.
    """
    return experimental_features_enabled()


def multipleye_format_enabled() -> bool:
    """Whether a MultiplEYE session set can be added as one: the Add-dataset
    wizard's *Dataset format* choice, ``datasets.load_multipleye`` and
    ``render --multipleye``.

    Off unless ``SCANPATH_EXPERIMENTAL`` is set. Off, a session set's files
    still load as your own tables; the reader in ``datasets.py`` stays
    importable, and a dataset already added this way still opens.
    """
    return experimental_features_enabled()


def eyelink_import_enabled() -> bool:
    """Whether EyeLink EDF recordings can be imported: ``eyelink.py``'s public
    entries, their ``api`` re-exports (``import_eyelink``, ``load_eyelink``)
    and ``api.add_eyelink_dataset``, and the CLI's ``import-eyelink`` command
    and ``render --eyelink-study``.

    Off unless ``SCANPATH_EXPERIMENTAL`` is set. Off, the entries raise and the
    CLI hides its command and flag; the code and its tests stay.
    """
    return experimental_features_enabled()


#: Per-file upload ceiling, in MB. Streamlit's own default is **200 MB**, which
#: is far under a real eye-tracking export — a single zipped fixation report for
#: one OneStop regime already runs to tens of MB, and a full corpus is orders
#: above that. Kept in sync with ``.streamlit/config.toml``'s
#: ``server.maxUploadSize``; `cli._max_upload_cli_flags` passes it explicitly
#: because that config file is resolved against the *launch* directory, so a
#: pip-installed console script started from anywhere else would silently fall
#: back to the 200 MB default. This is the transport limit only — what a machine can
#: actually parse is a separate question, which `data.UPLOAD_SIZE_WARN_BYTES`
#: answers for the memory-capped hosted demo.
UPLOAD_MAX_SIZE_MB = 5000

#: A deployment's own, lower ceiling, in MB, for each file and for a dataset's
#: files together (`uploads.admit_upload`) — set on the hosted demo (its
#: Community Cloud secrets, which Streamlit loads into the environment at
#: startup) so a visitor cannot send more than its container can load, while
#: every other install keeps :data:`UPLOAD_MAX_SIZE_MB`.
UPLOAD_LIMIT_ENV = "SCANPATH_MAX_UPLOAD_MB"


#: Column added when concatenating several files (multi-file upload, glob, or a
#: multi-member zip): the source file's stem. Lets datasets that key metadata in
#: the *filename* (one file per participant and/or per text, e.g. PoTeC's
#: `reader0_b0_scanpath.tsv`) recover it after concatenation — map it as (part
#: of) the Trial/Participant ID.
SOURCE_FILE_COLUMN = "source_file"

#: The file types every table upload box accepts (``zip`` wraps any of the
#: others; ``txt`` is a tab-separated report; ``xls`` is a legacy workbook or
#: EyeLink Data Viewer's text-in-an-``.xls`` export; ``rda``, ``rdata`` and
#: ``rds`` are R data files).
UPLOAD_FILE_TYPES = (
    "csv",
    "tsv",
    "txt",
    "dat",
    "parquet",
    "feather",
    "zip",
    "xlsx",
    "xls",
    "rda",
    "rdata",
    "rds",
)


#: A megabyte, for the unzipped sizes the app states and checks itself.
BYTES_PER_MB = 1_000_000


def configured_upload_limit_mb() -> int | None:
    """``SCANPATH_MAX_UPLOAD_MB`` as a positive whole number of MB, else ``None``.

    The raw deployment setting, before it meets the server's own limit — what
    ``scanpath-studio run`` hands the server.
    """
    raw = os.environ.get(UPLOAD_LIMIT_ENV, "").strip()
    try:
        limit = int(raw)
    except ValueError:
        return None
    return limit if limit > 0 else None


def upload_limit_mb() -> int | None:
    """The per-file cap every ``st.file_uploader`` passes as ``max_upload_size``.

    ``None`` — the server's own ``server.maxUploadSize`` — unless
    ``SCANPATH_MAX_UPLOAD_MB`` sets one, which is held to the server's limit so
    the browser never accepts a file the server then refuses. Read at call
    time, like the other deployment switches, so tests can toggle it.

    The per-widget cap is checked **in the browser**: Streamlit's upload route
    only enforces ``server.maxUploadSize``, which cannot change once the server
    runs. ``scanpath-studio run`` therefore passes the cap to the server too;
    on Community Cloud, where secrets load after the server config, a scripted
    client can still send up to the config file's limit.
    """
    limit = configured_upload_limit_mb()
    if limit is None:
        return None
    try:
        import streamlit as st

        server = int(st.get_option("server.maxUploadSize"))
    except Exception:
        server = UPLOAD_MAX_SIZE_MB
    return min(limit, server)


def upload_limit_label() -> str:
    """The per-file limit in force, as Streamlit writes it (``5GB``, ``200MB``)."""
    mb = upload_limit_mb() or UPLOAD_MAX_SIZE_MB
    return f"{mb // 1000}GB" if mb >= 1000 and mb % 1000 == 0 else f"{mb}MB"


class HasBytes(Protocol):
    """Anything holding a whole file's bytes, as an upload or a ``BytesIO``."""

    def getvalue(self) -> bytes:
        """The file's bytes."""
        ...


def upload_identity(uploaded: HasBytes) -> tuple[str | None, str]:
    """Which upload this is: ``(file_id, sha256 of the bytes)``.

    An import that applies a file once — a settings or setup file — compares
    this with the identity it last applied, so an ordinary rerun is a no-op
    while a *fresh* upload applies again. The ``file_id`` Streamlit gives each
    upload event makes re-uploading the very same file count as fresh; the
    content hash makes a different file count as fresh even where no
    ``file_id`` exists. Name and size alone would do neither: two files can
    share both.
    """
    import hashlib

    digest = hashlib.sha256(uploaded.getvalue()).hexdigest()
    return cast("str | None", getattr(uploaded, "file_id", None)), digest


#: The software's authors as ``(given names, family names)``, in citation order.
#: The package ships without ``CITATION.cff``, so the app's citation is built
#: from these; ``tests/test_citation.py`` keeps them equal to the file's
#: ``authors``.
CITATION_AUTHORS = (
    ("Omer", "Shubi"),
    ("Maya", "Grossman"),
    ("Keren", "Gruteke Klein"),
    ("Deborah N.", "Jakobi"),
    ("Ella", "Lion"),
    ("Carlson", "Büth"),
    ("David R.", "Reich"),
    ("Lena", "Jäger"),
    ("Yevgeni", "Berzak"),
)


class Citation(TypedDict):
    """The package's own citation fields; every value but ``year`` is text."""

    authors: str
    title: str
    doi: str
    license: str
    year: int
    url: str
    docs_url: str
    questions_url: str
    bug_report_url: str
    ideas_url: str
    desktop_url: str
    lab_url: str


CITATION: Citation = {
    "authors": ", ".join(f"{given} {family}" for given, family in CITATION_AUTHORS),
    # Title, DOI, license and year are CITATION.cff's `title`, `doi`, `license`
    # and the year of `date-released`, kept equal by tests/test_citation.py.
    "title": "Scanpath Studio",
    # The Zenodo *concept* DOI — resolves to the latest archived release.
    "doi": "10.5281/zenodo.22933884",
    "license": "GPL-3.0-only",
    "year": 2026,
    "url": "https://github.com/lacclab/scanpath-studio",
    "docs_url": DOCS_ROOT,
    # Where a user asks, reports, and gets the desktop app.
    "questions_url": "https://github.com/lacclab/scanpath-studio/discussions/categories/q-a",
    "bug_report_url": "https://github.com/lacclab/scanpath-studio/issues/new?template=bug_report.md",
    "ideas_url": "https://github.com/lacclab/scanpath-studio/discussions/new?category=ideas",
    "desktop_url": "https://github.com/lacclab/scanpath-studio/releases/latest",
    "lab_url": "https://lacclab.github.io/",
}


# --- Data-source identity + main view labels --------------------------------
# Here rather than in app.py so url_state.py / wizard.py can import them without
# a cycle (app.py re-imports them for its own use and for tests).
UPLOAD_CHOICE = "Upload tables"
AUTHOR_CHOICE = "My scanpath"
MANUAL_SAMPLE_CHOICE = "Hand-drawn sample"
HEBREW_SAMPLE_CHOICE = "builtin:manual_sample_he"
MANUAL_SAMPLE_CHOICES = {
    MANUAL_SAMPLE_CHOICE: "Hand-drawn sample (English)",
    HEBREW_SAMPLE_CHOICE: "Hand-drawn sample (Hebrew)",
}
DEMO_CHOICE = "Bundled demo"
#: The selection while no dataset is open: a fresh desktop session, and where
#: leaving something with no dataset to go back to lands there
#: (`empty_start.opens_empty`). Never a picker entry, a link value or a
#: dataset's name.
NO_DATASET_CHOICE = "builtin:none"
#: The name the app, the CLI and the API show for `DEMO_CHOICE`. The token
#: itself keys annotation stores, saved sessions and ``?source=demo`` links, so
#: only the shown name is this one.
SAMPLE_DATA_NAME = "Sample data"
#: Each built-in source the dataset list shows under a name other than its
#: token → that name.
BUILTIN_SHOWN_NAMES = {
    **MANUAL_SAMPLE_CHOICES,
    DEMO_CHOICE: SAMPLE_DATA_NAME,
}
SYNTHETIC_CHOICE = "Synthetic test trial"
#: The app's own made-up datasets: nothing in them was recorded, so their
#: figures carry the Illustration label's "synthetic data" reason. Matched by
#: token, so a user's dataset whose name merely says "synthetic" is not one.
GENERATED_SOURCES = frozenset({SYNTHETIC_CHOICE, AUTHOR_CHOICE, *MANUAL_SAMPLE_CHOICES})
PUBLIC_DATASETS_CHOICE = "Public datasets"
POTEC_CHOICE = "PoTeC — Potsdam Textbook Corpus"
POTEC_DEFAULT_DIR = "data/PoTeC"
ONESTOP_CHOICE = "OneStop (local export)"
# The width of a letter in OneStop's experiment, in screen pixels.
ONESTOP_CELL_PX = 19
# OneStop's typeface, as its experiment drew every screen: Lucida Sans
# Typewriter in a 19 px letter cell (Berzak et al. 2025, Methods), and the
# experiment's own screen images show exactly that font. The size is the cell
# over the font's advance (1234 / 2048 em), so a label drawn in the font steps
# 19 px per letter as the images do. The font is not free to ship: where it is
# not installed the label falls back to the browser's monospace.
ONESTOP_FONT_FAMILY = "'Lucida Sans Typewriter', monospace"
ONESTOP_FONT_PX = ONESTOP_CELL_PX / (1234 / 2048)
# Where OneStop's experiment put its lines, in screen pixels: it draws the text
# 186 px down the screen, a line of the font is 38 px (31 above its baseline, 7
# below), and the lines are triple spaced. The titles, questions, paragraphs,
# answers and feedback are all on this grid.
ONESTOP_FIRST_BASELINE_PX = 186 + 31
ONESTOP_LINE_PITCH_PX = 3 * 38
# The left edge of OneStop's paragraphs, in screen pixels: where the experiment's
# draw commands put them.
ONESTOP_PARAGRAPH_LEFT_PX = 368
# The feedback word is its own image, cropped to its ink and centered on its area.
# The ink isn't in the middle of the word's letter cells, so the middle of the
# cells is this far from the middle of the area.
ONESTOP_FEEDBACK_CENTER_PX = {"CORRECT": -0.5, "INCORRECT": -1.0}
# Public OneStop (OSF download-on-demand) — distinct from the env-var
# ONESTOP_CHOICE server bundle. Each reading regime is its own dataset in the
# flat data-source picker, holding every part of that regime; these are their
# stored names, which `onestop.ONESTOP` builds its datasets from.
ONESTOP_PUBLIC_DEFAULT_DIR = "data/OneStop"
ONESTOP_REGIME_LABELS = {
    "ordinary": "Ordinary reading",
    "information_seeking": "Information seeking",
    "repeated": "Repeated reading",
    "information_seeking_repeated": "Information seeking (repeated)",
}
#: Regime → the registry label of that regime's dataset.
ONESTOP_REGIME_CHOICES = {
    regime: f"OneStop — {label}" for regime, label in ONESTOP_REGIME_LABELS.items()
}


#: Each regime dataset's ``?source=`` token. Its own per regime, because the
#: token also names Compare's dataset B (``cmp_source``), which carries no
#: regime of its own.
ONESTOP_REGIME_SOURCE_TOKENS = {
    regime: f"onestop_{regime}" for regime in ONESTOP_REGIME_LABELS
}

#: The data-source labels that are not public corpora's, which no added dataset
#: may take (`corpora.RESERVED_SOURCE_NAMES` adds those).
FIXED_SOURCE_NAMES = frozenset(
    {
        UPLOAD_CHOICE,
        AUTHOR_CHOICE,
        *BUILTIN_SHOWN_NAMES,
        *BUILTIN_SHOWN_NAMES.values(),
        SYNTHETIC_CHOICE,
        PUBLIC_DATASETS_CHOICE,
        NO_DATASET_CHOICE,
        ONESTOP_CHOICE,
    }
)


_Name = TypeVar("_Name")


def is_listed(name: str, names: Iterable[str]) -> bool:
    """Whether ``name``, in any case, is one of the dataset ``names``."""
    wanted = name.strip().casefold()
    return any(wanted == str(listed).strip().casefold() for listed in names)


def builtin_source(name: object, own: Callable[[], Iterable[str]]) -> str | None:
    """The token of the built-in source a dataset name read from a file names,
    else ``None``.

    A file a user saved names its dataset as the app showed it when it was
    saved: the settings file's ``data_source``, an export bundle's dataset
    name. A file can therefore carry the token or the shown name
    (`BUILTIN_SHOWN_NAMES`); either, in any case, is read as the source.

    ``own`` returns the names the user's own datasets are listed under. One of
    them may hold a token or a shown name, saved before the name was reserved,
    and then a file naming it means that dataset, as an annotation file naming
    a saved dataset means it (`persistence._annotation_dataset`). ``own`` is
    called only for a name a built-in source goes by, so a name that is no
    built-in's never reads the saved work. A name the app itself holds
    (``data_source_choice``) is already a token and is compared as it is,
    never through this.
    """
    if not isinstance(name, str):
        return None
    wanted = name.strip().casefold()
    token = next(
        (
            key
            for key, shown in BUILTIN_SHOWN_NAMES.items()
            if wanted in (key.casefold(), shown.casefold())
        ),
        None,
    )
    if token is None or is_listed(name, own()):
        return None
    return token


def builtin_token(name: _Name, own: Callable[[], Iterable[str]]) -> _Name | str:
    """`builtin_source`, or ``name`` itself when it names none.

    A dataset of the user's own can be named exactly as a token, so whether
    the result *is* a built-in source is asked of `builtin_source`.
    """
    return builtin_source(name, own) or name


VIEW_SCANPATH = "Scanpath Visualization"
VIEW_CORPUS = "Corpus Analysis"
# The third top-level view — everything about the dataset *itself* (source,
# location, column mapping, contents, recording setup, preprocessing).
VIEW_DATA = "Data"

#: The dataset table's remembered headline counts, `{token: {...}}`.
#: A session-state key that also travels in the recovery cache's manifest, so it
#: lives here rather than in `app`: `persistence` writes it and `app` fills it,
#: and `persistence` cannot import `app` (that is the cycle `app` already
#: avoids by importing `persistence` one way).
DATASET_COUNTS_STORE_KEY = "_dataset_counts_store"

#: Display labels can change without moving a dataset or any of its attached tables.
DATASET_ALIASES_KEY = "_dataset_display_aliases"

#: ``{dataset token: description}``, every description the user
#: wrote (on the add wizard or ✏️ Edit dataset), for any kind of dataset. One
#: small dict persisted as a recovery-cache session key, *not* a field on an
#: upload's ``_datasets`` entry: every non-frame field there is part of the
#: cache's dataset identity, so editing one sentence would rewrite every
#: upload's Parquet files. Here for the same import-cycle reason as above.
DATASET_DESCRIPTIONS_KEY = "_dataset_descriptions"

#: ``{dataset token: {"folder": str, "pattern": str}}``, the local
#: folder of stimulus images each dataset was pointed at (the add screen's and
#: ✏️ Edit dataset's *Stimulus images*), for any kind of dataset. Kept beside
#: the store like the descriptions, for the same reason. A machine-local path,
#: so it is in the recovery cache — which is local itself — and never on a
#: share link or in a settings file.
DATASET_STIMULUS_IMAGES_KEY = "_dataset_stimulus_images"
#: The filename pattern a dataset starts with when none was given.
DEFAULT_STIMULUS_IMAGE_PATTERN = "{text_id}.png"

#: ``{dataset token: SetupSnapshot.to_dict()}`` — the recording setup the user
#: saved on ✏️ Edit dataset for a **built-in or public** dataset, in place of
#: the one the corpus declares (which is never rewritten). An upload keeps its
#: setup on its own ``_datasets`` entry instead. A recovery-cache session key,
#: like the descriptions, for the same reason.
DATASET_SETUP_OVERRIDES_KEY = "_dataset_setup_overrides"
#: Which dataset's own setup the ``global_*`` setup keys hold now — a saved
#: override, or an added dataset's recorded setup — and what they held before
#: it was applied: put back when that dataset is left or its override is reset
#: (the same stash-and-restore shape as the font snap). Both
#: persisted, so a relaunch onto the dataset does not stash the override as its
#: own "before".
SETUP_OVERRIDE_FOR_KEY = "_setup_override_for"
SETUP_OVERRIDE_RESTORE_KEY = "_setup_override_restore"
#: The ``global_*`` keys an override writes (and its restore puts back).
SETUP_OVERRIDE_SESSION_KEYS = (
    "global_canvas_width",
    "global_canvas_height",
    "global_monitor_width_mm",
    "global_viewing_distance_mm",
    "global_display_dpi",
    "global_base_font_size",
    "global_use_stimulus_font_pt",
    "global_font_family",
    "global_line_spacing",
    "global_scale_text_to_boxes",
    "global_text_color",
    "global_bg_choice",
    "global_bg_custom",
)

#: The folder every public corpus downloads into, each in a subfolder
#: (``<folder>/PoTeC``), set on the 🗂️ Data page. A recovery-cache session key
#: so the choice survives a restart; never in a link, since it is a local path
#: (see `session_keys.PARAM_CORPUS`). Unset, `DOWNLOAD_DIR_ENV` decides, then
#: the checkout's ``data/`` or the per-user data home.
DOWNLOAD_DIR_KEY = "download_dir"
DOWNLOAD_DIR_ENV = "SCANPATH_STUDIO_DOWNLOAD_DIR"

#: The raw-gaze layer's per-dataset default (`app.seed_raw_gaze_default`):
#: the dataset it was last decided for, and the value that decision overwrote.
#: Recovery-cache session keys, so a relaunch onto the same dataset does not
#: decide again over the user's own choice; here for the import-cycle reason
#: above (`persistence`, `controls` and `app` all read them).
RAW_GAZE_SEEDED_FOR_KEY = "_raw_gaze_seeded_for"
RAW_GAZE_SNAP_RESTORE_KEY = "_raw_gaze_snap_restore"
#: …and the dataset an open deep link's `show_raw_gaze` belongs to — the first
#: one decided while the link was on the URL. Session-only: a link is a visit.
RAW_GAZE_LINK_FOR_KEY = "_raw_gaze_link_for"

#: Session navigation within Data Management. The editor occupies Current dataset.
DATA_WORKSPACE_KEY = "data_workspace"
DATA_WORKSPACE_REQUEST = "_requested_data_workspace"
#: The native Help menu visits another page, which clears the Data tab widget.
DATA_WORKSPACE_LAST = "_last_data_workspace"
DATA_CURRENT = "Current dataset"
DATA_LIBRARY = "Dataset library"
DATA_STORAGE = "Saved work"
DATA_INSPECTION_KEY = "data_inspection_panel"
DATA_RUN_SHEETS_KEY = "_data_run_sheets"
DATASET_EDITOR_OPEN_KEY = "_dataset_editor_open"
#: The settings to restore when an in-app guide ends or the session reopens.
GUIDE_RETURN_KEY = "_guide_return"
DATA_OVERVIEW_KEY = "data_overview"
DATA_EDITOR_KEY = "data_dataset_editor"
DATA_EDITOR_OFFSCREEN_KEY = "data_dataset_editor_offscreen"

# The two keys the Data page's outer container is built with — visible when
# that view is active, off-screen otherwise.
#
# The setup widgets (the loaders' directory input and ⬇ Download button)
# *drive* the load on every rerun, and Streamlit drops the key of a widget that
# did not render. A page body would only execute while its view is selected,
# so the page is rendered every run either way and simply hidden — `styles.py`
# gives the off-screen key `display: none` — rather than splitting every loader
# into a render/resolve pair.
DATA_PAGE_KEY = "data_setup_page"
DATA_PAGE_OFFSCREEN_KEY = "data_setup_page_offscreen"
#: Pixels above and below a divider between the data page's stages. The page's
#: own block gap already spaces them, so Streamlit's 32 px default would double it.
DATA_PAGE_DIVIDER_GAP = 11
#: Pixels above and below the divider over the dataset editor's Save row, wider
#: than the mapping blocks' own hairline (`.sps-wiz-blockgap`): it is the break
#: before the page's one commit, not another block gap.
WIZARD_FOOTER_DIVIDER_GAP = 22

#: The view the user answered *Keep setting up* for. The prompt is
#: suppressed while the nav sits on exactly that view, so choosing to stay does
#: not re-ask on every rerun; clicking a *different* view asks again. Session
#: state only, never a wire format.
WIZARD_STAY_KEY = "_wizard_leave_acknowledged"

#: Set by the dataset table's ✏️ Edit button to the dataset it opened, so
#: the Column mapping section below can say that is why the page changed under
#: the user. Read once and cleared; session state only, never a wire format.
FOCUS_MAPPING_KEY = "_focus_column_mapping"

# ONE column grid for every control row stacked above the plot — A's trial row
# and, in Compare mode, B's (plus the page skeleton that stands in for them while
# loading). Four tracks: **dataset** (the dataset picker and its + menu),
# **trial** (the row's own dropdown), **scrub** (the wide middle — the trial
# slider), **actions** (the right-hand `railbtn_*` pills, which `styles.py`
# packs flush right; the filters are one icon there).
#
# It is a shared constant rather than a repeated literal because the rows are
# built in several functions across two modules, and rows that each own their
# weights drift out of alignment. Tracks span by *summing* the weights they
# cover, never by inventing a second set; a `st.columns` of merged weights
# differs from the separate-track boundary by a fraction of one gutter (~3 px at
# the default 1 rem), which is below the threshold where an eye reads two edges
# as unaligned.
#
# Widths, not pixels: Streamlit shares the row minus its gutters out by weight,
# so the grid holds at every window size. The dataset track is as wide as the
# trial track: two datasets under comparison are told apart by that label. The
# weights favour the scrubber, and `styles.py` puts floors under the other three
# tracks. The actions track is a fixed width: its pills are a fixed width, and a
# proportional track would grow with the window and leave an empty gap to the
# left of ◀. Its weight is nominal. The dataset and trial tracks shrink with the
# window down to a floor that still shows a name in full. So a wide window gives
# its extra width to the scrubber, and a narrow one takes it from the scrubber
# first. Every row of this grid gets the same floors, so the rows still line up.
SELECTOR_ROW_GRID = [2.6, 2.3, 5.1, 1.0]

#: The minimum width of each `SELECTOR_ROW_GRID` track, in rem. `None` is no
#: floor (the scrubber). The actions floor fits A's ◀ ▶ ⇅ 🔎 ✏️ — five pills,
#: about 15rem with their gaps. The dataset floor fits "Sample data" in the
#: dataset dropdown beside its + menu and table button, and the trial floor
#: fits a OneStop trial id.
#: `styles.py` caps the two picker floors at a share of the row
#: (`SELECTOR_ROW_FLOOR_CAPS`) where the row can't wrap: the loading
#: skeleton's grid. A row narrow enough to wrap keeps the whole floors.
SELECTOR_ROW_FLOORS_REM = (17.75, 12.5, None, 15.0)

#: The share of the row that caps each picker floor, as a percentage.
SELECTOR_ROW_FLOOR_CAPS = (27, 20, None, None)

#: The three-track shape, for a selector row with no scrubber — a one-trial
#: pool, A's or Compare's B. Built by merging the trial and scrub tracks, so its
#: outer boundaries still line up with the four-track rows (which is the whole
#: point of sharing one grid — see the note at the top of this block).
SELECTOR_ROW_TRIO = [
    SELECTOR_ROW_GRID[0],
    SELECTOR_ROW_GRID[1] + SELECTOR_ROW_GRID[2],
    SELECTOR_ROW_GRID[3],
]

#: The multipart screen navigator's track, appended at the right end of a trial
#: row (after ◀ ▶ ⇅ 🔎) when the dataset has screens: a narrow dropdown + ◀ ▶,
#: so the screens need no row of their own under each trial row. Its
#: width is mostly its floor (`SELECTOR_SCREEN_FLOOR_REM`); the weight is
#: nominal, like the actions track's.
SELECTOR_SCREEN_TRACK = 1.0

#: Marks the Scanpath View's data panel column while the panel is closed, so
#: the stylesheet hides it and the figure takes the whole row. (An empty
#: container would leave no element to find.)
DATA_PANEL_CLOSED_CLASS = "sps-panel-closed"

#: The screen track's minimum width, in rem: the screen navigator
#: (`SELECTOR_SCREEN_PICKER_REM`), then the row's ⇅ 🔎 ✏️ (~9.5rem, measured
#: 154px) and the gaps around them, with room to spare so the dropdown shows a
#: whole value ("3/6 · Paragraph"). Below it the "Screen" label wraps and the
#: dropdown shows a character or two.
SELECTOR_SCREEN_FLOOR_REM = 28.75

#: The screen navigator's own width inside that track, in rem: an ~8rem
#: dropdown, which keeps its "Screen" label on one line, beside its ~5rem ◀ ▶
#: pair. Fixed rather than "what the menus leave", because B's row has no ✏️:
#: taking the difference would make B's navigator wider than A's, right under
#: it.
SELECTOR_SCREEN_PICKER_REM = 13.75

#: The screen navigator's width once its row wraps, in rem. The screen tail
#: then has a line to itself, so the dropdown shows a whole value
#: ("3/6 · Paragraph") instead of the width it shares with ⇅ 🔎 ✏️ on one line.
SELECTOR_SCREEN_PICKER_WRAPPED_REM = 17.0

#: With a screen track, the actions track keeps only ◀ ▶: its floor, in rem.
SELECTOR_STEPS_FLOOR_REM = 5.2

#: The least the trial scrubber is squeezed to before a selector row wraps.
SELECTOR_SCRUB_MIN_REM = 7.5
#: How wide a selector row must be to stay on one line: every floor of its
#: widest shape (dataset · trial · scrubber · ◀ ▶ · screen + ⇅ 🔎 ✏️) plus
#: the 1rem gaps between its five columns. Wider, the row keeps one line and
#: compresses (the scrubber gives first); narrower, it wraps, the screen and
#: action cluster moving to a line of their own rather than running past the
#: column into the plot-controls rail.
SELECTOR_ROW_WRAP_REM = (
    SELECTOR_ROW_FLOORS_REM[0]
    + SELECTOR_ROW_FLOORS_REM[1]
    + SELECTOR_SCRUB_MIN_REM
    + SELECTOR_STEPS_FLOOR_REM
    + SELECTOR_SCREEN_FLOOR_REM
    + 4 * 1.0
)

#: The trial-identity check screens a sample of trials by default. The
#: 🗂️ Data page's *Check every trial* button sets this session flag to ask for
#: the full census instead. UI-only — it is deliberately not wire format, so it
#: travels in neither a share link nor a saved config.
TRIAL_IDENTITY_FULL_KEY = "_trial_identity_full_scan"


def plural(count: int, noun: str, plural_noun: str | None = None) -> str:
    """``"1 trial"`` / ``"3 trials"`` — a count with its noun agreeing.

    For a caption, in place of ``trial(s)``. ``plural_noun`` is for a noun that
    does not take an *s* (``"entry"`` → ``"entries"``).
    """
    word = noun if count == 1 else (plural_noun or f"{noun}s")
    return f"{count:,} {word}"


#: The longest dataset name the name fields accept. A name stored before the
#: limit loads as it is; the dataset table shortens it on screen.
DATASET_NAME_MAX_CHARS = 80


#: The Scanpath view's subtab labels. Named because the set is not fixed: Line
#: assignment is offered only while drift correction is exposed, so the
#: tabs are built as a list and mapped back by label. They live here rather than
#: in `tabs` because the tutorial steps in `tour` open a subtab by its label too,
#: and `tests/conftest.py` imports them rather than repeating the strings.
SUBTAB_ANNOTATIONS = f"{ICONS['annotations']} Annotations"
SUBTAB_STIMULUS = f"{ICONS['stimulus']} Stimulus & context"
SUBTAB_COMPARISONS = f"{ICONS['comparisons']} Comparisons"
SUBTAB_LINE_ASSIGNMENT = f"{ICONS['line_assignment']} Line assignment"
SUBTAB_EXPORT = f"{ICONS['export']} Export"
SUBTAB_SHARE = f"{ICONS['share']} Share"
SUBTAB_MORE = f"{ICONS['add']} More"


#: The eye choice that keeps every eye of a recording that names each
#: fixation's eye (`data.choose_eye`).
BOTH_EYES = "Both"
#: What the Eye filter offers: every eye, or one of the two as the data names
#: them once read (`data.read_eye`).
EYE_CHOICES = (BOTH_EYES, "L", "R")
