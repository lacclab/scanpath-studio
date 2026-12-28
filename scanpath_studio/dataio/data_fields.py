"""Each table, column-mapping field and reading measure, described once.

A **field** (:class:`Field`) is one question the add-dataset form asks of one
table — "which column is the Trial ID?" — keyed by its schema key, the name a
saved mapping, the CLI's ``--word-schema`` and the API's ``word_schema=`` use.
A **measure** (:class:`Measure`) is one quantity the Corpus Analysis pickers
offer; a per-word one a dataset can bring is also an optional Words-table field.

What the surfaces need is read from here: auto-detection
(`data.propose_word_schema` and siblings), the mapping form
(`mapping_ui.WORD_FIELD_SPECS` and siblings), what blocks a mapping
(`data.mapping_blockers`) and the API's account of it, the value previews and
number checks, and the measure pickers. Pure: no Streamlit, no pandas.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import KW_ONLY, dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Literal


class TableKind(StrEnum):
    """The tables a dataset is made of."""

    WORDS = "words"
    FIXATIONS = "fixations"
    RAW_GAZE = "raw_gaze"


#: A table's kind as the code passes it: the enum member, or its plain name.
TableName = TableKind | Literal["words", "fixations", "raw_gaze"]


class Value(StrEnum):
    """What a field's column holds: how the mapping form previews its first
    values, and whether EyeLink's ``.`` reads as missing there (:attr:`numeric`)."""

    #: An id spelled any way; a ``.`` is a label.
    LABEL = "label"
    #: An id that is a number (a Word ID may also be text, read as keys).
    NUMBERED = "numbered"
    #: A time, read in ms or converted from the unit its header names.
    TIME = "time"
    PIXELS = "pixels"
    #: A line or screen number.
    COUNT = "count"
    #: A reading measure, which `data._apply_reading_measures` reads itself.
    MEASURE = "measure"
    #: A quantity in the tracker's own units, shown as written.
    AMOUNT = "amount"
    TEXT = "text"

    @property
    def numeric(self) -> bool:
        return self in _NUMERIC_VALUES


_NUMERIC_VALUES = frozenset(
    {Value.NUMBERED, Value.TIME, Value.PIXELS, Value.COUNT, Value.AMOUNT}
)


class Place(StrEnum):
    """Where the mapping form puts a field."""

    MAIN = "main"
    #: Only a multipart dataset (one trial over several screens) or a table of
    #: sub-screen blocks that restart their numbering needs it: both optional and
    #: inert for an ordinary corpus, so the group stays closed unless in use.
    ADVANCED = "advanced"
    #: The reading measures' own group, so thirteen optional fields never
    #: stretch the required ones apart.
    MEASURE = "measure"
    #: Resolved from auto-detection, never drawn: per-screen bookkeeping only a
    #: multipart export carries, under the canonical names detection finds.
    RESOLVED = "resolved"
    #: Not on the form: auto-detection and an explicit mapping only.
    OFF = "off"


@dataclass(frozen=True)
class Field:
    """One column-mapping field of one table."""

    table: TableKind
    #: The schema key.
    key: str
    #: The field's name on the mapping form.
    label: str = ""
    #: The column names auto-detection tries, in priority order
    #: (`data.pick_column`); none for a field it never proposes.
    candidates: tuple[str, ...] = ()
    value: Value = Value.TEXT
    help: str = ""
    _: KW_ONLY
    #: What "missing …" calls the field when a mapping cannot do without it;
    #: ``None`` for an optional field.
    required: str | None = None
    #: Several columns can be picked and joined into one id.
    multi: bool = False
    #: What the column mapped to it should hold, said when most of its values
    #: are not numbers.
    holds: str = ""
    place: Place = Place.MAIN
    #: A table Scanpath Studio wrote keeps this field's text values in
    #: ``word_key``, which auto-detection tries on its own first.
    word_key: bool = False
    #: Auto-detection passes over a candidate whose column holds no value when
    #: a later candidate's does. A sample report writes a column per eye and a
    #: binocular average whatever was recorded, and leaves the ones it could
    #: not fill empty.
    skip_empty: bool = False


@dataclass(frozen=True)
class Alternatives:
    """A requirement that any one complete group of fields satisfies."""

    label: str
    #: Each group by name.
    groups: Mapping[str, tuple[str, ...]]
    #: The blocker's message when no group is complete.
    missing: str
    #: The mapping form's tooltip, where the requirement is one row.
    help: str = ""

    def met_by(self, schema: Mapping[str, object]) -> bool:
        """Whether ``schema`` maps every field of some group."""
        return any(all(schema.get(key) for key in g) for g in self.groups.values())


@dataclass(frozen=True)
class Measure:
    """One eye-movement measure the Corpus Analysis pickers offer.

    ``frame`` is the table it is read from: a per-word reading measure, keyed by
    ``word_id``, or a per-fixation measure. ``is_rate`` marks a 0/1 flag
    aggregated as a rate (skip, regression). A per-word measure a dataset can
    bring also has the optional Words-table field's ``short`` label, its full
    ``name`` and the column names auto-detection tries for it, first the one its
    help names: EyeLink Data Viewer's interest-area report name (``IA_*``) where
    the report has the measure.
    """

    key: str
    label: str
    frame: Literal[TableKind.WORDS, TableKind.FIXATIONS]
    column: str
    #: The axis label's unit: "ms", "px", "letters", or "" (a count or rate).
    unit: str
    _: KW_ONLY
    is_rate: bool = False
    short: str = ""
    name: str = ""
    candidates: tuple[str, ...] = ()
    #: A word nobody fixated has none: missing, never 0.
    unfixated_blank: bool = False

    @property
    def per_word(self) -> bool:
        """Whether it supports the per-word profile views."""
        return self.frame == TableKind.WORDS

    @property
    def schema_key(self) -> str:
        """The key of the Words-table field it is mapped from."""
        return f"measure_{self.key}"

    def value_label(self, *, normalize: bool) -> str:
        if normalize and not self.is_rate:
            return f"{self.label} (within-reader z-score, SD units)"
        return self.axis_label

    @property
    def axis_label(self) -> str:
        return f"{self.label} ({self.unit})" if self.unit else self.label


#: Whether a word was never fixated, in any pass. ``first_pass_skip_flag`` is
#: narrower: it also marks a word first reached by a regression.
TOTAL_SKIP = "total_skip_flag"

#: Every measure, keyed by its picker key — insertion order is the picker
#: order, and TFD is the default.
MEASURES: Mapping[str, Measure] = MappingProxyType(
    {
        m.key: m
        for m in (
            Measure(
                "tfd",
                "Total fixation duration — TFD",
                TableKind.WORDS,
                "total_fixation_duration_ms",
                "ms",
                short="TFD",
                name="Total fixation duration (dwell time), ms",
                candidates=(
                    "IA_DWELL_TIME",
                    "total_fixation_duration",
                    "TFD",
                    "dwell_time",
                ),
            ),
            Measure(
                "ffd",
                "First fixation duration — FFD",
                TableKind.WORDS,
                "first_fixation_duration_ms",
                "ms",
                short="FFD",
                name="First fixation duration, ms",
                candidates=(
                    "IA_FIRST_FIXATION_DURATION",
                    "first_fixation_duration",
                    "FFD",
                    "first_fixation_ms",
                ),
                unfixated_blank=True,
            ),
            Measure(
                "fprt",
                "First-pass reading time — FPRT",
                TableKind.WORDS,
                "first_pass_gaze_duration_ms",
                "ms",
                short="FPRT",
                name="First-pass reading time (gaze duration), ms",
                candidates=(
                    "IA_FIRST_RUN_DWELL_TIME",
                    "first_pass_gaze_duration",
                    "gaze_duration",
                    "FPRT",
                ),
                unfixated_blank=True,
            ),
            Measure(
                "rpd",
                "Regression-path duration — RPD",
                TableKind.WORDS,
                "regression_path_duration_ms",
                "ms",
                short="RPD",
                name="Regression-path (go-past) duration, ms",
                candidates=(
                    "IA_REGRESSION_PATH_DURATION",
                    "regression_path_duration",
                    "go_past",
                    "RPD",
                ),
                unfixated_blank=True,
            ),
            Measure(
                "nfix",
                "Fixations per word",
                TableKind.WORDS,
                "n_fixations",
                "",
                short="Fixation count",
                name="Number of fixations on the word",
                candidates=("IA_FIXATION_COUNT", "fixation_count", "n_fixations"),
            ),
            Measure(
                "skip",
                "Skip rate",
                TableKind.WORDS,
                "first_pass_skip_flag",
                "",
                is_rate=True,
                short="Skip",
                name="Skipped in first pass (0/1)",
                candidates=("IA_SKIP", "first_pass_skip_flag", "skipped", "skip_flag"),
            ),
            # Never a field of its own on the mapping form: it follows from the
            # fixation count (`measures.never_fixated`).
            Measure(
                "total_skip",
                "Total skip rate",
                TableKind.WORDS,
                TOTAL_SKIP,
                "",
                is_rate=True,
                short="Total skip",
                name="Never fixated (0/1)",
            ),
            Measure(
                "reg_in",
                "Regression-in rate",
                TableKind.WORDS,
                "regression_in_flag",
                "",
                is_rate=True,
                short="Regression in",
                name="Regressed into (0/1)",
                candidates=("IA_REGRESSION_IN", "regression_in_flag"),
            ),
            Measure(
                "reg_out",
                "Regression-out rate",
                TableKind.WORDS,
                "regression_out_flag",
                "",
                is_rate=True,
                short="Regression out",
                name="Regressed out of (0/1)",
                candidates=("IA_REGRESSION_OUT", "regression_out_flag"),
            ),
            Measure(
                "landing_position",
                "Initial landing position",
                TableKind.WORDS,
                "initial_landing_position",
                "letters",
                short="Landing position",
                name="Initial landing position, letters",
                candidates=(
                    "IA_FIRST_FIXATION_LANDING_POSITION",
                    "initial_landing_position",
                ),
            ),
            Measure(
                "landing_distance",
                "Centered landing distance",
                TableKind.WORDS,
                "initial_landing_distance",
                "letters",
                short="Landing distance",
                name="Centered initial landing distance, letters",
                candidates=("initial_landing_distance", "landing_distance"),
            ),
            Measure(
                "reg_in_count",
                "Regressions into word",
                TableKind.WORDS,
                "regression_in_count",
                "",
                short="Regressions in (n)",
                name="Number of regressions into the word",
                candidates=(
                    "IA_REGRESSION_IN_COUNT",
                    "regression_in_count",
                    "number_of_regressions_in",
                ),
            ),
            Measure(
                "second_pass",
                "Second-pass duration",
                TableKind.WORDS,
                "second_pass_duration_ms",
                "ms",
                short="Second pass",
                name="Second-pass duration, ms",
                candidates=("IA_SECOND_RUN_DWELL_TIME", "second_pass_duration"),
            ),
            Measure(
                "single_fix",
                "Single-fixation duration",
                TableKind.WORDS,
                "single_fixation_duration_ms",
                "ms",
                short="Single fixation",
                name="Single-fixation duration, ms",
                candidates=(
                    "IA_SINGLE_FIXATION_DURATION",
                    "single_fixation_duration",
                    "SFD",
                ),
                unfixated_blank=True,
            ),
            Measure(
                "fix_dur", "Fixation duration", TableKind.FIXATIONS, "duration_ms", "ms"
            ),
            # "px" is right: `saccade_amplitude` is always the pixel distance
            # between consecutive fixations. EyeLink's degree-valued amplitudes
            # normalize to `next_/prev_saccade_amplitude_deg` and never reach this
            # measure, so the axis label can't disagree with the data.
            Measure(
                "sacc_amp",
                "Saccade amplitude",
                TableKind.FIXATIONS,
                "saccade_amplitude",
                "px",
            ),
        )
    }
)

#: The per-word measures a dataset *brings*, in the mapping form's order:
#: the Corpus Analysis page shows these and computes none of them.
BROUGHT_MEASURES: tuple[Measure, ...] = tuple(
    MEASURES[key]
    for key in (
        "tfd",
        "ffd",
        "fprt",
        "rpd",
        "second_pass",
        "single_fix",
        "nfix",
        "skip",
        "reg_in",
        "reg_out",
        "reg_in_count",
        "landing_position",
        "landing_distance",
    )
)
READING_MEASURE_KEYS: tuple[str, ...] = tuple(m.schema_key for m in BROUGHT_MEASURES)
READING_MEASURE_COLUMNS: tuple[str, ...] = tuple(m.column for m in BROUGHT_MEASURES)
UNFIXATED_BLANK_MEASURES: tuple[str, ...] = tuple(
    m.column for m in BROUGHT_MEASURES if m.unfixated_blank
)


# --- Auto-detection candidates ----------------------------------------------
#
# Matching ignores case and separators and one trailing unit block (see
# `data.pick_column`), so a list names only *distinct* conventions — no
# ALL_CAPS / snake_case twins of the same name.

PARTICIPANT_CANDIDATES = (
    "participant_id",
    "unique_participant_id",  # EyeGenBench's own harmonized column name
    "subject_id",
    "participant",  # also SMI BeGaze's event export
    "participant_name",  # Tobii Pro Lab `Participant name` / Tobii Studio `ParticipantName`
    "recording_session_label",
    "reader_id",
    "user_id",
    "recording_name",  # Tobii Pro Lab — one recording per participant session
    "recording_id",  # Pupil Labs Neon
    "subject_name",  # OGAMA
    "uniform_id",  # MECO's popEye reports: a reader's id across labs
    "subid",  # popEye
)
TRIAL_CANDIDATES = (
    "unique_trial_id",
    "trial_id",
    "unique_paragraph_id",
    "paragraph_id",
    "text_id",
    "trial",
    "trial_index",
    "trial_number",  # SMI BeGaze event export `Trial Number`
    # One stimulus per trial is how Tobii, SMI and Gazepoint exports are
    # shaped, so the stimulus name is the trial key when nothing above exists.
    "presented_stimulus_name",  # Tobii Pro Lab
    "media_name",  # Tobii Studio `MediaName` / Gazepoint `MEDIA_NAME`
    "stimulus",  # SMI BeGaze
    # A Pupil Cloud section is the part of a recording an enrichment covers,
    # between its start and end events: the export's only trial-shaped key.
    "section_id",
)
SCREEN_ID_CANDIDATES = ("screen_id", "part_id", "page_id", "screen", "page", "part")
SCREEN_INDEX_CANDIDATES = (
    "screen_index",
    "part_index",
    "page_index",
    "screen_order",
    "page_number",
)
CANVAS_WIDTH_CANDIDATES = ("canvas_width", "screen_width", "monitor_width")
CANVAS_HEIGHT_CANDIDATES = ("canvas_height", "screen_height", "monitor_height")
# Which *text* (passage) a row belongs to: the real-world conventions for the
# canonical `text_id`.
TEXT_ID_CANDIDATES = (
    "unique_paragraph_id",
    "paragraph_id",
    "unique_text_id",
    "text_id",
    "presented_stimulus_name",  # Tobii Pro Lab — the stimulus *is* the text
    "media_name",  # Tobii Studio / Gazepoint
    "stimulus",  # SMI BeGaze
    # An EyeLink export's own item column (`item`, `ITEM_ID`, …) —
    # last, so a named text/paragraph column still wins.
    "item",
    "item_id",
)
TEXT_CANDIDATES = ("text", "IA_LABEL", "label", "word", "content", "token")
FIX_WORD_ID_CANDIDATES = (
    "word_id",
    "IA_ID",
    "ia_index",  # EyeGenBench's own harmonized column name
    "CURRENT_FIX_INTEREST_AREA_ID",
    "CURRENT_FIX_INTEREST_AREA_INDEX",
    "word_index_in_text",
    "word_index",
    "word_idx",  # MultiplEYE word index (resets per page)
    "char_idx",  # MultiplEYE character index
    "ianum",  # popEye
)

_TRIAL_HELP = (
    "The column that identifies each trial. If none does alone, pick several "
    "(e.g. participant + text + repeated reading); their values are joined "
    "into one ID. Pick the same columns in every table so trials line up."
)


def _shared(table: TableKind) -> tuple[Field, ...]:
    """The participant, trial and screen fields, which every table opens with."""
    return (
        Field(
            table,
            "participant",
            "Participant ID",
            PARTICIPANT_CANDIDATES,
            Value.LABEL,
            {
                TableKind.WORDS: "Which participant produced this row. Omit for "
                "word boxes shared by all participants.",
                TableKind.FIXATIONS: "Which participant produced this fixation. "
                "Leave empty for a single participant.",
                TableKind.RAW_GAZE: "Which participant produced this gaze sample. "
                "Leave empty for a single participant.",
            }[table],
        ),
        Field(
            table,
            "trial",
            "Trial ID",
            TRIAL_CANDIDATES,
            Value.LABEL,
            _TRIAL_HELP,
            required="Trial ID",
            multi=True,
        ),
        Field(
            table,
            "screen_id",
            "Screen ID",
            SCREEN_ID_CANDIDATES,
            Value.LABEL,
            {
                TableKind.WORDS: "Which screen of a multi-screen trial this word is "
                "on. Leave empty for one-screen trials.",
                TableKind.FIXATIONS: "Which screen of a multi-screen trial this "
                "fixation is on. Map it in the Words table too.",
                TableKind.RAW_GAZE: "Which screen of a multi-screen trial this "
                "sample is on.",
            }[table],
            place=Place.ADVANCED,
        ),
    )


def _canvas(table: TableKind) -> tuple[Field, ...]:
    """The two per-screen canvas fields."""
    return (
        Field(
            table,
            "canvas_width",
            "Screen canvas width",
            CANVAS_WIDTH_CANDIDATES,
            Value.PIXELS,
            "Recorded canvas width in pixels; must be constant within a screen.",
            holds="screen widths in pixels",
            place=Place.RESOLVED,
        ),
        Field(
            table,
            "canvas_height",
            "Screen canvas height",
            CANVAS_HEIGHT_CANDIDATES,
            Value.PIXELS,
            "Recorded canvas height in pixels; must be constant within a screen.",
            holds="screen heights in pixels",
            place=Place.RESOLVED,
        ),
    )


def _box_edge(key: str, label: str, candidates: tuple[str, ...], holds: str) -> Field:
    return Field(TableKind.WORDS, key, label, candidates, Value.PIXELS, holds=holds)


def _measure_field(m: Measure) -> Field:
    """A measure a dataset brings, as an optional Words-table field.

    Its label is the short one, as the measures share two lines; the full name
    and the column it is detected from are the hover. The app's own canonical
    name is a candidate too, right after the first unless it is the first, so
    a table the app itself wrote (an exported words.csv, a normalized frame
    handed to the API) keeps its measures instead of having the key proposed
    empty — which `data._apply_reading_measures` reads as "absent"."""
    first, *rest = m.candidates
    source = f"EyeLink's `{first}`" if first.startswith("IA_") else f"`{first}`"
    return Field(
        TableKind.WORDS,
        m.schema_key,
        m.short,
        tuple(dict.fromkeys((first, m.column, *rest))),
        Value.MEASURE,
        f"{m.name}. Detected from {source} or a similarly named column. Leave "
        "empty if your report doesn't have it.",
        place=Place.MEASURE,
    )


_WORD_FIELDS = (
    *_shared(TableKind.WORDS),
    # `screen_index` is not on the form, and the form does not carry it from the
    # proposal into the schema it returns. The *column* is still load-bearing:
    # `multipart.normalize_screen_identity` derives it from first appearance,
    # and the public corpora's loaders stamp it straight onto the frames
    # — neither goes through a mapping.
    Field(
        TableKind.WORDS,
        "screen_index",
        candidates=SCREEN_INDEX_CANDIDATES,
        value=Value.COUNT,
        place=Place.OFF,
    ),
    *_canvas(TableKind.WORDS),
    Field(
        TableKind.WORDS,
        "text_id",
        "Text ID",
        TEXT_ID_CANDIDATES,
        Value.LABEL,
        "Groups words by the text they belong to, for filtering and selection. If "
        "empty, the trial ID is used.",
    ),
    Field(
        TableKind.WORDS,
        "word_id",
        "Word ID",
        # `word_idx` / `char_idx` are MultiplEYE's word- and character-level
        # indices (word_idx first so word-level boxes win over per-character ones).
        ("word_id", "IA_ID", "ia_index", "word_index", "aoi", "word_idx", "char_idx"),
        Value.NUMBERED,
        "ID of each word (interest area): a number, or text such as w1. Fixations "
        "are matched by ID. Unless you map Word order, numeric IDs set the "
        "order and text IDs follow the table's row order.",
        required="Word ID",
        holds="each word's ID",
        word_key=True,
    ),
    Field(
        TableKind.WORDS,
        "word_order",
        "Word order",
        ("word_order",),
        Value.COUNT,
        "Leave automatic to use numeric IDs when present. Choose Row order or a column of distinct whole numbers per screen to preserve mixed IDs as labels and set their positions separately.",
        holds="each word's position in the passage",
    ),
    Field(
        TableKind.WORDS,
        "text",
        "Word text",
        TEXT_CANDIDATES,
        help="The word's text; drawn on the stimulus and shown in tooltips.",
    ),
    Field(
        TableKind.WORDS,
        "line",
        "Line index",
        ("line_idx", "line", "line_index", "IA_LINE_ID"),
        Value.COUNT,
        "The recorded line number, kept as metadata. Text-line colors and tooltips "
        "use lines identified from the Y positions of word boxes.",
        holds="each word's line number",
    ),
    # `top_left_x` / `top_left_y` are MultiplEYE's box origin (paired with
    # width/height).
    _box_edge(
        "x",
        "Box x (top-left)",
        ("x", "left", "top_left_x"),
        "each word box's left edge in pixels",
    ),
    _box_edge(
        "y",
        "Box y (top-left)",
        ("y", "top", "top_left_y"),
        "each word box's top edge in pixels",
    ),
    _box_edge("width", "Box width", ("width",), "each word box's width in pixels"),
    _box_edge("height", "Box height", ("height",), "each word box's height in pixels"),
    _box_edge(
        "left",
        "Box left",
        ("IA_LEFT", "left", "start_x", "top_left_x"),
        "each word box's left edge in pixels",
    ),
    _box_edge(
        "right",
        "Box right",
        ("IA_RIGHT", "right", "end_x"),
        "each word box's right edge in pixels",
    ),
    _box_edge(
        "top",
        "Box top",
        ("IA_TOP", "top", "start_y", "top_left_y"),
        "each word box's top edge in pixels",
    ),
    _box_edge(
        "bottom",
        "Box bottom",
        ("IA_BOTTOM", "bottom", "end_y"),
        "each word box's bottom edge in pixels",
    ),
    # Only meaningful alongside "Merge character boxes into word boxes" — a
    # table whose rows are grouped into sub-blocks that each restart their own
    # numbering (e.g. a comprehension question's stem / target / distractor
    # answer blocks). Without it, two blocks' word 0 would aggregate into one
    # merged box.
    Field(
        TableKind.WORDS,
        "block",
        "AOI block",
        value=Value.LABEL,
        help="Groups word boxes whose numbering restarts within a screen (e.g. a "
        "question's stem, target and distractor blocks). Leave empty for ordinary "
        "screens. Used only when merging character boxes into word boxes.",
        place=Place.ADVANCED,
    ),
    *(_measure_field(m) for m in BROUGHT_MEASURES),
)

# `location_x` / `location_y` are MultiplEYE's fixation pixel coordinates.
# Tobii Pro Lab: `Fixation point X [DACS px]`; Tobii Studio: `FixationPointX
# (MCSpx)`; SMI BeGaze: `Position X [px]` / `Fixation Position X`; Pupil Labs
# Neon: `fixation x [px]`. Gazepoint's FPOGX and Pupil Core's `norm_pos_x` are
# screen *fractions* (0–1), not pixels — matched so the column is found, and
# scaled to the screen by `data.screen_fractions` at load.
_FIX_FIELDS = (
    *_shared(TableKind.FIXATIONS),
    # Off the form, as in the Words table.
    Field(
        TableKind.FIXATIONS,
        "screen_index",
        candidates=SCREEN_INDEX_CANDIDATES,
        value=Value.COUNT,
        place=Place.OFF,
    ),
    # No *Screen-local timestamp* on the form: it would be a second clock for the
    # same fixations, and the parent-trial timestamp already orders every screen.
    # Detection still carries it for the corpora that ship one.
    Field(
        TableKind.FIXATIONS,
        "screen_timestamp",
        candidates=(
            "screen_timestamp_ms",
            "screen_time_ms",
            "page_timestamp_ms",
            "local_timestamp_ms",
        ),
        value=Value.TIME,
        place=Place.OFF,
    ),
    Field(
        TableKind.FIXATIONS,
        "screen_fixation_id",
        "Screen-local fixation ID",
        (
            "screen_fixation_id",
            "screen_fixation_index",
            "page_fixation_id",
            "local_fixation_id",
        ),
        Value.LABEL,
        "Optional fixation number that restarts on each screen. The trial-wide "
        "fixation ID is kept as well.",
        place=Place.RESOLVED,
    ),
    *_canvas(TableKind.FIXATIONS),
    Field(
        TableKind.FIXATIONS,
        "text_id",
        "Text ID",
        TEXT_ID_CANDIDATES,
        Value.LABEL,
        "Groups fixations by the text/passage they belong to, for filtering and "
        "selection.",
    ),
    Field(
        TableKind.FIXATIONS,
        "fixation_id",
        "Fixation ID",
        (
            "fixation_id",  # also Pupil Labs Neon `fixation id`
            "CURRENT_FIX_INDEX",
            "CURRENT_FIX_NUM",
            "fixation_index",  # also Tobii Studio `FixationIndex`
            "fix_index",  # EyeGenBench's own harmonized column name
            "eye_movement_type_index",  # Tobii Pro Lab
            "FPOGID",  # Gazepoint
            "count_in_trial",  # OGAMA
            "fixid",  # popEye
        ),
        Value.NUMBERED,
        "Sequential fixation number within a trial. Defaults to row order.",
        holds="fixation numbers",
    ),
    Field(
        TableKind.FIXATIONS,
        "timestamp",
        "Timestamp (ms)",
        (
            "timestamp_ms",
            "CURRENT_FIX_START",
            "CURRENT_FIX_START_TIME",
            "CURRENT_FIX_TIME",
            "CURRENT_FIX_ONSET",
            "onset",  # MultiplEYE fixation onset (ms)
            "fixation_start",  # SMI BeGaze `Fixation Start [ms]`
            "event_start_trial_time",  # SMI BeGaze `Event Start Trial Time [ms]`
            "start_timestamp",  # Pupil Labs Core `start_timestamp` / Neon `start timestamp [ns]`
            "recording_timestamp",  # Tobii Pro Lab `Recording timestamp [ms]` / Studio `RecordingTimestamp`
            "FPOGS",  # Gazepoint — seconds
            "start_time",  # OGAMA `StartTime`
            "start",  # popEye
        ),
        Value.TIME,
        "Fixation start time (ms), on one clock for the whole trial. Orders "
        "fixations and times the replay. If empty, row order is used.",
        holds="fixation start times",
    ),
    Field(
        TableKind.FIXATIONS,
        "duration",
        "Duration (ms)",
        (
            "duration_ms",
            "CURRENT_FIX_DURATION",
            "CURRENT_FIX_LEN",
            "duration",  # also SMI `Duration [ms]`, Pupil Labs `duration [ms]` / `duration`
            "fixation_duration",  # SMI BeGaze `Fixation Duration [ms]`
            "fix_duration",  # EyeGenBench's own harmonized column name
            "eye_movement_event_duration",  # Tobii Pro Lab (current name)
            "gaze_event_duration",  # Tobii Pro Lab (older) / Tobii Studio `GazeEventDuration`
            "FPOGD",  # Gazepoint — seconds, not ms (`time_unit_ms` converts)
            "dur",  # popEye
        ),
        Value.TIME,
        "Fixation length in milliseconds; sets marker size and the dwell-time heatmap."
        " If your data has no durations (a model's predicted scanpath, hand-placed"
        " fixations), leave it empty: duration measures then read as missing.",
        holds="fixation durations",
    ),
    Field(
        TableKind.FIXATIONS,
        "x",
        "X coordinate",
        (
            "x",
            "CURRENT_FIX_X",
            "FPOGX",
            "location_x",
            "fixation_point_x",
            "fixation_x",
            "position_x",
            "fixation_position_x",
            "norm_pos_x",
            "xs",  # popEye: as recorded (`xn` is after its drift correction)
        ),
        Value.PIXELS,
        "Horizontal fixation position in pixels. If your data has word IDs but no"
        " coordinates, leave X and Y empty and map Word ID to use word-box centers.",
        holds="horizontal gaze positions in pixels",
    ),
    Field(
        TableKind.FIXATIONS,
        "y",
        "Y coordinate",
        (
            "y",
            "CURRENT_FIX_Y",
            "FPOGY",
            "location_y",
            "fixation_point_y",
            "fixation_y",
            "position_y",
            "fixation_position_y",
            "norm_pos_y",
            "ys",  # popEye
        ),
        Value.PIXELS,
        "Vertical fixation position in pixels. If your data has word IDs but no "
        "coordinates, leave X and Y empty and map Word ID instead.",
        holds="vertical gaze positions in pixels",
    ),
    Field(
        TableKind.FIXATIONS,
        "word_id",
        "Word ID",
        FIX_WORD_ID_CANDIDATES,
        Value.NUMBERED,
        "The fixated word's ID, matching the number or text in the Words table "
        "exactly. When mapped, this determines word assignment instead of position. "
        "If your data has no X/Y coordinates, map Word ID to place fixations at "
        "word-box centers.",
        holds="the ID of the word fixated",
        word_key=True,
    ),
    Field(
        TableKind.FIXATIONS,
        "landing_letter",
        "Landing letter",
        ("landing_letter", "landing_letter_index"),
        Value.COUNT,
        "Optional, for fixations placed by Word ID without X/Y: the letter of the "
        "word the fixation landed on, 1 for its first letter. The fixation is "
        "drawn over that letter instead of at the word's center.",
        holds="letter positions within words",
    ),
    Field(
        TableKind.FIXATIONS,
        "landing_offset",
        "Landing offset (px)",
        ("landing_offset", "landing_offset_px"),
        Value.PIXELS,
        "Optional, for fixations placed by Word ID without X/Y: how far right of "
        "the word box's left edge the fixation landed, in pixels.",
        holds="horizontal offsets within word boxes in pixels",
    ),
    # Exports of gaze samples or of every eye event put saccades, blinks and
    # samples in the same table as fixations. This field is on the form, and
    # the import says what it left out, so a wrong pick is seen and undone.
    Field(
        TableKind.FIXATIONS,
        "event_type",
        "Event type",
        (
            "eye_movement_type",  # Tobii Pro Lab
            "category",  # SMI BeGaze event statistics
            "eyemovementtype",  # GazePlotter's segmented-duration CSV
        ),
        Value.TEXT,
        "Optional, for a table that holds more than fixations: the column that "
        "names each row's event. Only rows whose value is Fixation (or 0) are "
        "read; with a Fixation ID mapped as well, the rows of one fixation (one "
        "per gaze sample, with the same ID, duration and position) are read as "
        "one fixation.",
        holds="event names such as Fixation and Saccade",
    ),
    # There is deliberately no noise-flag field: it would silently drop fixations
    # with no UI to undo it.
)

# Tobii Pro Lab `Gaze point X [DACS px]`, Tobii Studio `GazePointX`, Pupil Labs
# Neon `gaze x [px]`, SMI raw IDF `L POR X [px]`, EyeLink Data Viewer's sample
# report `AVERAGE_GAZE_X` / `LEFT_GAZE_X` / `RIGHT_GAZE_X`. The binocular
# average comes first, then the left eye, then the right; an empty column is
# skipped (`Field.skip_empty`), so a monocular report, whose average and
# unrecorded eye are all missing, maps the eye it recorded.
_RAW_GAZE_FIELDS = (
    *_shared(TableKind.RAW_GAZE),
    Field(
        TableKind.RAW_GAZE,
        "screen_index",
        "Screen number",
        SCREEN_INDEX_CANDIDATES,
        Value.COUNT,
        "The order in which the screens appeared in this trial, starting at 1.",
    ),
    *_canvas(TableKind.RAW_GAZE),
    # Text ID and Word ID round out the row to the identity fields the other
    # tables map. Both optional: a raw-gaze-only dataset with no such column
    # works without them (see `data.normalize`).
    Field(
        TableKind.RAW_GAZE,
        "text_id",
        "Text ID",
        TEXT_ID_CANDIDATES,
        Value.LABEL,
        "Groups gaze samples by the text/passage they belong to. If unmapped, the "
        "trial ID is used.",
    ),
    Field(
        TableKind.RAW_GAZE,
        "word_id",
        "Word ID",
        FIX_WORD_ID_CANDIDATES,
        Value.NUMBERED,
        "Which word/AOI each gaze sample landed on, if your export has it. A "
        "chart by word number uses the word box each sample falls in instead.",
    ),
    Field(
        TableKind.RAW_GAZE,
        "text",
        "Word text",
        TEXT_CANDIDATES,
        help="Optional word/label associated with the sample.",
    ),
    Field(
        TableKind.RAW_GAZE,
        "x",
        "X coordinate",
        (
            "x",
            "FPOGX",
            "gaze_x",
            "gaze_point_x",
            "average_gaze_x",
            "l_por_x",
            "left_gaze_x",
            "r_por_x",
            "right_gaze_x",
        ),
        Value.PIXELS,
        "Gaze pixel X at this timepoint. With a column for each eye and one for "
        "their average, the average is proposed when it holds values, else the "
        "eye that was recorded.",
        required="X",
        skip_empty=True,
    ),
    Field(
        TableKind.RAW_GAZE,
        "y",
        "Y coordinate",
        (
            "y",
            "FPOGY",
            "gaze_y",
            "gaze_point_y",
            "average_gaze_y",
            "l_por_y",
            "left_gaze_y",
            "r_por_y",
            "right_gaze_y",
        ),
        Value.PIXELS,
        "Gaze pixel Y at this timepoint. With a column for each eye and one for "
        "their average, the average is proposed when it holds values, else the "
        "eye that was recorded.",
        required="Y",
        skip_empty=True,
    ),
    Field(
        TableKind.RAW_GAZE,
        "timestamp",
        "Timestamp (ms)",
        (
            "timestamp",  # also Pupil Labs Neon `timestamp [ns]`
            "time",  # also SMI raw IDF `Time`, Gazepoint `TIME`
            "ms",
            "timestamp_ms",
            "time_ms",
            "recording_timestamp",  # Tobii Pro Lab / Tobii Studio
        ),
        Value.TIME,
        "Sample time (ms); orders the gaze path. If unmapped, samples keep their row "
        "order and are numbered 1, 2, … per trial, with no time.",
    ),
    Field(
        TableKind.RAW_GAZE,
        "eye",
        "Tracked eye",
        ("eye", "EYE_TRACKED", "EYE_USED"),
        help="The eye that produced each sample.",
    ),
    Field(
        TableKind.RAW_GAZE,
        "pupil_area",
        "Pupil area",
        ("pupil_area",),
        Value.AMOUNT,
        "Pupil area in the units reported by the tracker.",
    ),
    Field(
        TableKind.RAW_GAZE,
        "pupil_diameter",
        "Pupil diameter",
        ("pupil_diameter",),
        Value.AMOUNT,
        "Pupil diameter in the units reported by the tracker.",
    ),
)

#: Every table's fields, in the order auto-detection reports them.
FIELDS: Mapping[TableKind, tuple[Field, ...]] = MappingProxyType(
    {
        TableKind.WORDS: _WORD_FIELDS,
        TableKind.FIXATIONS: _FIX_FIELDS,
        TableKind.RAW_GAZE: _RAW_GAZE_FIELDS,
    }
)
FIELD: Mapping[tuple[TableKind, str], Field] = MappingProxyType(
    {(f.table, f.key): f for table in FIELDS.values() for f in table}
)
#: A schema key's :class:`Value`, which is the same in every table.
VALUES: Mapping[str, Value] = MappingProxyType(
    {f.key: f.value for table in FIELDS.values() for f in table}
)
#: The schema keys whose values are numbers, and which therefore read
#: EyeLink's ``.`` as missing.
NUMERIC_SCHEMA_FIELDS = frozenset(key for key, value in VALUES.items() if value.numeric)

#: The units a time column can be declared in, each with its label. A
#: declared unit beats the one a header names (``dur [s]``); without one the
#: header's unit, a vendor's documented unit, or milliseconds is used.
TIME_UNITS: Mapping[str, str] = MappingProxyType(
    {
        "ms": "milliseconds",
        "s": "seconds",
        "us": "microseconds",
        "ns": "nanoseconds",
    }
)
#: A time field's unit is stored in the column mapping beside it, under its
#: key plus this suffix (``duration_unit``), so it is saved, shared and passed
#: to ``api.load_scanpath_data`` / ``render --fixation-schema`` with the mapping.
UNIT_SUFFIX = "_unit"


def unit_key(field_key: str) -> str:
    """The mapping key that declares ``field_key``'s unit."""
    return f"{field_key}{UNIT_SUFFIX}"


#: Each table's unit keys: one per time field.
UNIT_KEYS: Mapping[TableKind, frozenset[str]] = MappingProxyType(
    {
        table: frozenset(unit_key(f.key) for f in fields if f.value is Value.TIME)
        for table, fields in FIELDS.items()
    }
)
#: Every unit key of every table: mapping entries that name a unit, not a column.
ALL_UNIT_KEYS = frozenset(key for keys in UNIT_KEYS.values() for key in keys)

#: The mapping entry giving the screen, ``[width, height]`` in px, that X/Y
#: positions recorded as fractions of the screen are scaled to. Stored with
#: the mapping beside the columns, like a unit, so a saved dataset, a settings
#: file and ``api.load_scanpath_data`` all read the positions alike.
SCREEN_SIZE_KEY = "screen_size"
#: The tables whose X/Y may be screen fractions: gaze positions, not boxes.
SCREEN_SIZE_TABLES = frozenset({TableKind.FIXATIONS, TableKind.RAW_GAZE})
#: The mapping entry listing the numbers a table writes for a missing value
#: (``[-99]``), and the one that removes rows repeating an earlier one. How a
#: table is cleaned before it is read (`table_cleaning`), stored with its
#: mapping like a unit.
MISSING_CODES_KEY = "missing_codes"
DROP_REPEATED_KEY = "drop_repeated_rows"
#: The mapping entries stating how a table's text file is written, where the
#: file alone does not say (`text_files`): its encoding, its separator, and
#: whether its first row holds the column names.
ENCODING_KEY = "encoding"
DELIMITER_KEY = "delimiter"
HEADER_KEY = "first_row_names"
TEXT_FORMAT_KEYS = (ENCODING_KEY, DELIMITER_KEY, HEADER_KEY)
#: The settings every table's mapping can hold.
TABLE_SETTING_KEYS = frozenset(
    {MISSING_CODES_KEY, DROP_REPEATED_KEY, *TEXT_FORMAT_KEYS}
)
#: Mapping entries that set how columns are read rather than name a column.
SETTING_KEYS = ALL_UNIT_KEYS | {SCREEN_SIZE_KEY} | TABLE_SETTING_KEYS


# An explicit choice in the Words mapping, independent of the file's headers.
ROW_WORD_ORDER = "@rows"


def column_fields(schema: Mapping[str, Any]) -> dict[str, Any]:
    """``schema`` without its settings (:data:`SETTING_KEYS`): the entries
    that name columns."""
    return {
        k: v
        for k, v in schema.items()
        if k not in SETTING_KEYS and not (k == "word_order" and v == ROW_WORD_ORDER)
    }


#: The requirement a table meets with any one complete group of fields.
ALTERNATIVES: Mapping[TableKind, Alternatives] = MappingProxyType(
    {
        TableKind.WORDS: Alternatives(
            "Word box",
            MappingProxyType(
                {
                    "origin": ("x", "y", "width", "height"),
                    "edges": ("left", "right", "top", "bottom"),
                }
            ),
            "missing Word box (its edges, or x/y with width and height)",
            "Bounding box of each word/AOI. Edges: left/right/top/bottom (EyeLink "
            "IA_*). Origin + size: x/y/width/height.",
        ),
        TableKind.FIXATIONS: Alternatives(
            "Fixation location",
            MappingProxyType({"position": ("x", "y"), "word": ("word_id",)}),
            "missing X and Y, or a Word ID to place each fixation at its word's center",
        ),
    }
)

#: The word box's row on the mapping form, among :data:`FORM_ORDER`'s keys.
BOX_ROW = "box"
#: Each table's rows on the mapping form, in order.
FORM_ORDER: Mapping[TableKind, tuple[str, ...]] = MappingProxyType(
    {
        TableKind.WORDS: (
            "participant",
            "trial",
            "screen_id",
            "word_id",
            "word_order",
            "text",
            "text_id",
            "line",
            "block",
            "canvas_width",
            "canvas_height",
            BOX_ROW,
            *READING_MEASURE_KEYS,
        ),
        TableKind.FIXATIONS: (
            "participant",
            "trial",
            "screen_id",
            "x",
            "y",
            "duration",
            "timestamp",
            "fixation_id",
            "screen_fixation_id",
            "event_type",
            "text_id",
            "word_id",
            "landing_letter",
            "landing_offset",
            "canvas_width",
            "canvas_height",
        ),
        TableKind.RAW_GAZE: tuple(f.key for f in _RAW_GAZE_FIELDS),
    }
)


def keys_placed(place: Place) -> frozenset[str]:
    """The schema keys any table puts in ``place``."""
    return frozenset(
        f.key for table in FIELDS.values() for f in table if f.place is place
    )
