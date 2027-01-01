"""The computation register.

Every operation that **derives or semantically changes a value** a user, an
export or an API consumer can see, recorded once with its formula, its units,
its missing-data behaviour, and how far it has actually been verified. Pure UI
layout and byte-preserving file I/O are out of scope; filtering, precedence and
assignment are in, because they change *which observations* a result stands for
even when no arithmetic happens.

This module is data, not behaviour. It exists so that

* ``tests/test_computations.py`` can assert the catalogue has not drifted from
  the code — every ``data_fields.MEASURES`` entry, every drift-correction
  algorithm and every similarity metric must map to an entry here, and every
  entry must point at a function that exists;
* the methodology page can be generated from one source rather than
  maintained in parallel with it (``python -m scanpath_studio.analysis.computations``).

**Verification tiers.** ``A`` a hand-calculated synthetic oracle · ``B`` an
independent reference implementation or corpus comparison · ``C`` property /
invariant tests · ``D`` cross-surface parity (UI, API, CLI, export agree).

**Status is deliberately conservative.** *Verified* means a semantic oracle
exists and passes — not that a line of code was executed. Tier B is
systematically absent: it needs an independent implementation to compare
against, which is not built yet. Every scientific measure therefore reads
*Partially verified* even where its hand oracle is exact, and that is the honest
state of the world rather than a gap to paper over. *Convention* marks a choice
that cannot be right or wrong, only documented — a display transform, a
tie-break, a default threshold.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

#: Bumped when an entry's *meaning* changes (a formula, a unit, a default), not
#: when prose is edited. Exported alongside results so a bundle can name the
#: methodology it was produced under.
REGISTER_VERSION = "2"

CATEGORY_IMPORTED = "Imported / precomputed"
CATEGORY_NORMALIZATION = "Normalization / inference"
CATEGORY_ASSIGNMENT = "Assignment / classification"
CATEGORY_PREPROCESSING = "Preprocessing"
CATEGORY_MEASURE = "Scientific measure"
CATEGORY_AGGREGATION = "Statistical aggregation"
CATEGORY_SIMILARITY = "Similarity"
CATEGORY_GEOMETRY = "Unit / coordinate conversion"
CATEGORY_DISPLAY = "Display / export transformation"

CATEGORIES: tuple[str, ...] = (
    CATEGORY_IMPORTED,
    CATEGORY_NORMALIZATION,
    CATEGORY_ASSIGNMENT,
    CATEGORY_PREPROCESSING,
    CATEGORY_MEASURE,
    CATEGORY_AGGREGATION,
    CATEGORY_SIMILARITY,
    CATEGORY_GEOMETRY,
    CATEGORY_DISPLAY,
)

STATUS_VERIFIED = "Verified"
STATUS_PARTIAL = "Partially verified"
STATUS_UNVERIFIED = "Unverified"
STATUS_CONVENTION = "Intentional convention"


@dataclass(frozen=True)
class Computation:
    """One derived value, with everything needed to reproduce and judge it."""

    id: str
    name: str
    category: str
    summary: str
    formula: str
    code: str
    output: str = ""
    unit: str = ""
    grouping: str = ""
    missing: str = ""
    precedence: str = ""
    tiers: str = ""
    status: str = STATUS_UNVERIFIED
    reference: str = ""
    consumers: tuple[str, ...] = field(default_factory=tuple)
    tests: tuple[str, ...] = field(default_factory=tuple)

    @property
    def module(self) -> str:
        return self.code.split(":", 1)[0]

    @property
    def symbol(self) -> str:
        return self.code.split(":", 1)[1] if ":" in self.code else ""


_UI = "UI"
_API = "API"
_CLI = "CLI"
_EXPORT = "Export"
_CORPUS = "Corpus Analysis"
_INSPECT = "Data Management"
# Surfaces that are off unless `SCANPATH_EXPERIMENTAL=1`, named as such so the
# register does not advertise a panel a user cannot open.
_UI_PREPROCESSING = "UI (Preprocessing panel — experimental)"
_INSPECT_DERIVED = "Data Management (derived tables — experimental)"
_API_EXPERIMENTAL = "API (experimental)"
# FFD / FPRT / RPD / single-fixation duration, on both paths: computed
# (`measures.compute_per_word_measures`) and imported
# (`data._blank_unfixated_measures`).
_UNFIXATED_MISSING = (
    "Never fixated ⇒ NaN, not 0, so a skipped word is left out of every mean. "
    "An imported 0 is blanked too, wherever the word's fixation count is 0 — "
    "or, with no count mapped, its total fixation duration is 0."
)


REGISTER: tuple[Computation, ...] = (
    # ------------------------------------------------------------------
    # Normalization / inference
    # ------------------------------------------------------------------
    Computation(
        id="norm.words",
        name="Word table normalization",
        category=CATEGORY_NORMALIZATION,
        summary="Map an arbitrary word or interest-area export onto the canonical word columns.",
        formula=(
            "For each canonical field, `pick_column` walks a candidate list and "
            "takes the first column that exists; the user's mapping overrides it. "
            "Unmapped optional fields are dropped unless listed in "
            "`WORD_OPTIONAL_FIELDS`."
        ),
        code="scanpath_studio/dataio/data.py:normalize",
        output="participant_id, trial_id, text_id, word_id, text, x, y, width, height",
        precedence="An explicit user mapping always beats auto-detection.",
        missing="A missing *required* field raises with the columns it looked for.",
        tiers="C, D",
        status=STATUS_PARTIAL,
        consumers=(_UI, _API, _CLI, _EXPORT),
        tests=("tests/test_data.py", "tests/test_column_mapping.py"),
    ),
    Computation(
        id="norm.fixations",
        name="Fixation table normalization",
        category=CATEGORY_NORMALIZATION,
        summary="Map an arbitrary fixation report onto the canonical columns.",
        formula=(
            "As `norm.words`, over the fixation candidate lists. `order_in_trial` "
            "uses recorded onsets for complete clocks and file order for incomplete ones. `fixation_id` is "
            "synthesized per trial when the export carries none."
        ),
        code="scanpath_studio/dataio/data.py:normalize",
        output="participant_id, trial_id, x, y, duration_ms, timestamp_ms, …",
        grouping="(participant_id, trial_id[, screen_id])",
        missing=(
            "Rows with no coordinates survive when a word/AoI id is mapped. With "
            "no Duration mapped every `duration_ms` is missing (not 0), and every "
            "time measure of that reading with it. A blank duration stays missing. "
            "A recorded zero keeps its value."
        ),
        tiers="C, D",
        status=STATUS_PARTIAL,
        consumers=(_UI, _API, _CLI, _EXPORT),
        tests=("tests/test_data.py",),
    ),
    Computation(
        id="norm.box_edges",
        name="Word box from edges",
        category=CATEGORY_NORMALIZATION,
        summary="Convert EyeLink IA edges to origin+size.",
        formula=(
            "x = IA_LEFT · y = IA_TOP · width = IA_RIGHT − IA_LEFT · "
            "height = IA_BOTTOM − IA_TOP."
        ),
        code="scanpath_studio/dataio/data.py:_read_word_boxes",
        output="x, y, width, height",
        unit="px (screen coordinates, y increasing downwards)",
        tiers="A, C",
        status=STATUS_VERIFIED,
        consumers=(_UI, _API, _CLI, _EXPORT),
        tests=("tests/test_word_box_geometry.py",),
    ),
    Computation(
        id="norm.trial_id_composite",
        name="Composite trial identity",
        category=CATEGORY_NORMALIZATION,
        summary="Build one unique trial id from several columns.",
        formula=(
            "The mapped Trial ID columns are joined in the order given, "
            "separated by `_`, after casting each to string. A `_` or `\\` "
            "inside a part is escaped with a `\\` first, so two different "
            "tuples never give the same id; parts with neither compose as a "
            "plain join."
        ),
        code="scanpath_studio/dataio/data.py:trial_id_series",
        output="trial_id",
        missing="A row missing any component keeps the literal string of that part.",
        tiers="C, D",
        status=STATUS_PARTIAL,
        consumers=(_UI, _API, _CLI),
        tests=("tests/test_trial_identity.py", "tests/test_composite_ids.py"),
    ),
    Computation(
        id="norm.flags",
        name="Flag coercion",
        category=CATEGORY_NORMALIZATION,
        summary="Read EyeLink's string booleans as booleans.",
        formula=(
            "Numbers go by `!= 0`. Strings are matched case-insensitively "
            "against `{'', '.', '0', '0.0', 'false', 'f', 'no', 'n', 'na', "
            "'nan', '-'}` → False; anything else → True."
        ),
        code="scanpath_studio/dataio/data.py:coerce_flag",
        output="bool",
        missing=(
            "NaN → False for an operational flag (blink, excluded). A supplied "
            "reading-measure flag (skip, regression in / out) keeps it missing "
            "instead — `''`, `'.'`, `'na'`, `'nan'`, `'-'` and NaN read as NA "
            "(`coerce_measure_flag`, a nullable boolean)."
        ),
        tiers="A, C",
        status=STATUS_VERIFIED,
        reference="Guards the `'.'`-as-missing convention in EyeLink IA reports.",
        consumers=(_UI, _API, _CLI, _EXPORT),
        tests=("tests/test_data.py",),
    ),
    Computation(
        id="norm.stimulus_broadcast",
        name="Stimulus-level word broadcast",
        category=CATEGORY_NORMALIZATION,
        summary="Share one stimulus' word boxes across every participant who read it.",
        formula=(
            "Words with no participant column are copied once per reading "
            "(participant × trial [× screen]) in the fixations, stamped with "
            "that reading's ids. Per reading, the boxes are those of the first "
            "words trial found by its trial ID, then an explicitly stored legacy "
            "base ID, then its Text ID (only a Text ID the fixations "
            "map, and never one the words give to more than one trial). A "
            "trial-ID match always stands; mapped Text IDs that disagree with "
            "it are warned about."
        ),
        code="scanpath_studio/dataio/data.py:broadcast_stimulus_words",
        missing=(
            "No fixations for a text ⇒ its words are not broadcast. Some "
            "readings (or screens of a multipart trial) unmatched ⇒ "
            "StimulusJoinWarning with the counts; none matched ⇒ "
            "StimulusJoinError, never an empty table."
        ),
        tiers="C",
        status=STATUS_PARTIAL,
        consumers=(_UI, _API, _CLI),
        tests=("tests/test_stimulus_join.py", "tests/test_dataset_support.py"),
    ),
    Computation(
        id="norm.reading_text_from_words",
        name="Reading texts from the Words table",
        category=CATEGORY_NORMALIZATION,
        summary=(
            "Give the fixations the Words table's Text ID when only the Words "
            "table maps one."
        ),
        formula=(
            "When the fixations map no Text ID (their text ID is the trial ID) "
            "and the Words table maps one, each reading (participant × trial) "
            "takes the one text its words name. All or nothing: if any reading's "
            "words name no text or several, every reading keeps its trial ID."
        ),
        code="scanpath_studio/dataio/data.py:adopt_reading_texts",
        missing=(
            "A reading with no words, or with words naming several texts ⇒ no "
            "reading takes a text, and the dataset names no texts on its "
            "fixations."
        ),
        tiers="C",
        status=STATUS_PARTIAL,
        consumers=(_UI, _API, _CLI),
        tests=("tests/test_stimulus_join.py", "tests/test_properties.py"),
    ),
    Computation(
        id="norm.aoi_center_placement",
        name="AoI-only fixation placement",
        category=CATEGORY_NORMALIZATION,
        summary=(
            "Place a fixation with no x/y in its word box: at a mapped landing "
            "letter or offset, else at the center."
        ),
        formula=(
            "y = word.y + height/2. x = word.x + width/2; with a landing letter n "
            "(1 = first letter), the centre of letter n on the word's glyph run "
            "(`word_glyph_span`), counted from the right on an RTL word: "
            "start + (n − ½)·advance; with a landing offset d px, word.x + d."
        ),
        code="scanpath_studio/dataio/data.py:harmonize_frames",
        unit="px",
        precedence="Only when x/y are absent; recorded coordinates always win.",
        missing=(
            "A landing letter outside 1..len(text), an offset outside the box, or a "
            "blank one ⇒ the center, counted in a load warning. "
            "No matching word box, or no word id (blank, or a text id that names "
            "no word) ⇒ the fixation keeps no coordinates — a missing id never "
            "matches a box with none. No x/y, text Word IDs involved "
            "(`norm.text_word_ids`) and not one fixation placed ⇒ "
            "UnplacedFixationsError, never an empty figure."
        ),
        tiers="A, C",
        status=STATUS_VERIFIED,
        consumers=(_UI, _API, _CLI),
        tests=(
            "tests/test_data.py",
            "tests/test_text_word_ids.py",
            "tests/test_within_word_placement.py",
        ),
    ),
    Computation(
        id="norm.text_word_ids",
        name="Text word IDs",
        category=CATEGORY_NORMALIZATION,
        summary="Read a Word ID column of text (w1, Hello_3) as keys, and number them.",
        formula=(
            "If any filled Word ID is nonnumeric, the column uses text keys. "
            "each cell, stripped, is kept in `word_key`. Words: `word_id` = 1, "
            "2, … per text (`text_id`, else the trial; and screen), one number "
            "for every reader: the keys of the reading that lists the most of "
            "them in its row order, then any other reading's keys in the order "
            "the table first lists them. Fixations: `word_id` = the `word_id` "
            "of the word whose key equals the fixation's exactly, in the same "
            "trial."
        ),
        code="scanpath_studio/dataio/data.py:match_text_word_ids",
        output="word_id, word_key",
        grouping="Words: (text_id[, screen_id]); fixations: (participant_id, trial_id[, screen_id])",
        precedence=(
            "Numeric columns keep their numbers. In a mixed column, every ID "
            "keeps its spelling, including numeric-looking IDs."
        ),
        missing=(
            "A blank cell or `.` is no key, so no number. A fixation key its "
            "trial does not list ⇒ no word, warned with the count. A text id "
            "never matches a number: numeric fixation ids against text word ids "
            "are set aside (warned), and with x/y the word is then assigned by "
            "geometry. A key a trial lists twice is one word."
        ),
        tiers="A, C",
        status=STATUS_VERIFIED,
        consumers=(_UI, _API, _CLI, _EXPORT),
        tests=("tests/test_text_word_ids.py",),
    ),
    Computation(
        id="norm.participant_metadata",
        name="Participant metadata join",
        category=CATEGORY_NORMALIZATION,
        summary="Attach a participant-level table without broadcasting it.",
        formula=(
            "Left join on string `participant_id`. Duplicate ids that agree "
            "are combined field by field (each field keeps the one non-missing "
            "value the rows hold); duplicate ids that **disagree** are dropped "
            "and reported, "
            "so no `groupby.first()` winner is ever invented. A field is "
            "projected onto the per-trial frame, never onto word/fixation rows."
        ),
        code="scanpath_studio/dataio/metadata.py:Grain",
        output="One column per registered field, at participant grain",
        missing="A participant with no row reads as missing everywhere, never as a default.",
        precedence="A real recorded column of the same name always wins.",
        tiers="A, C, D",
        status=STATUS_VERIFIED,
        consumers=(_UI, _API, _CLI, _EXPORT, _INSPECT),
        tests=("tests/test_metadata.py", "tests/test_metadata_duplicates.py"),
    ),
    # ------------------------------------------------------------------
    # Assignment / classification
    # ------------------------------------------------------------------
    Computation(
        id="assign.fixation_to_word",
        name="Fixation → word assignment",
        category=CATEGORY_ASSIGNMENT,
        summary="The single highest-risk step: which word a fixation counts for.",
        formula=(
            "1. Bounding-box containment against the trial's word boxes — the "
            "experiment's own rectangles (`geom.word_box_bounds`), so on a "
            "tiling corpus a fixation on the space *after* a word is credited to "
            "that word, as EyeLink's interest-area report credits it. Boxes are "
            "half-open, `x0 ≤ x < x1` and `y0 ≤ y < y1` "
            "(`measures.word_box_contains`), so a point on an edge two boxes "
            "share goes to the one that starts there — the next word, the line "
            "below — as EyeLink assigns it. "
            "2. Otherwise `word_id = NaN` (out of text). There is no snapping "
            "to a nearby word."
        ),
        code="scanpath_studio/analysis/measures.py:assign_fixations_to_words",
        output="word_id",
        grouping="(participant_id, trial_id[, screen_id]) — never across screens",
        missing="Unassignable fixations keep NaN and are excluded from word measures.",
        precedence=(
            "Runs only when the fixations carry no word id. A mapped `word_id` "
            "(on the sample data, EyeLink's `CURRENT_FIX_INTEREST_AREA_ID`) is "
            "used exactly as given, blanks included — nothing is computed and "
            "no blank is filled — unless `overwrite=True`. Geometry "
            "agrees with that column on all 3,208 of the sample data's EyeLink-assigned "
            "fixations."
        ),
        tiers="A, C",
        status=STATUS_PARTIAL,
        consumers=(_UI, _API, _CLI, _EXPORT, _CORPUS),
        tests=("tests/test_measures.py", "tests/test_synthetic.py"),
    ),
    Computation(
        id="assign.sample_to_word",
        name="Gaze sample to word assignment",
        category=CATEGORY_ASSIGNMENT,
        summary="Which word a raw gaze sample is on, for a chart by word number.",
        formula=(
            "The word whose box the sample falls in, by the rule of "
            "`assign.fixation_to_word`: half-open boxes exactly as the "
            "experiment defined them, and no snapping to a nearby word."
        ),
        code="scanpath_studio/figures/chart_axes.py:with_sample_words",
        output="word_id",
        grouping="(participant_id, trial_id[, screen_id]) — never across screens",
        missing=(
            "A sample outside every box, or without a position, has no word and "
            "is not drawn."
        ),
        precedence=(
            "Always from the word boxes: a mapped `word_id` is not read, since "
            "only the fixations' ids are matched to the words' numbers. The "
            "result is drawn and never written to the samples' table or an "
            "export of it."
        ),
        tiers="A",
        status=STATUS_PARTIAL,
        consumers=(_UI, _API, _CLI, _EXPORT),
        tests=("tests/test_word_number_axis.py",),
    ),
    Computation(
        id="assign.in_text",
        name="Out-of-text flag",
        category=CATEGORY_ASSIGNMENT,
        summary="Whether a fixation landed on any word of the stimulus.",
        formula=(
            "The fixation falls inside some word box (`word_box_bounds`, tested "
            "half-open by `word_box_contains`, as `assign.fixation_to_word` "
            "tests it). Box containment only, so a fixation the data's own "
            "`word_id` puts on a word but that lies outside every box still "
            "counts as out-of-text."
        ),
        code="scanpath_studio/analysis/measures.py:fixation_in_text_mask",
        output="bool mask",
        tiers="A, C",
        status=STATUS_VERIFIED,
        consumers=(_UI, _API, _CORPUS),
        tests=("tests/test_synthetic.py",),
    ),
    Computation(
        id="assign.line_cluster",
        name="Visual line clustering",
        category=CATEGORY_ASSIGNMENT,
        summary="Derive text lines from word-box geometry, not from `line_idx`.",
        formula=(
            "Word boxes are sorted by `y` and split wherever the gap between "
            "consecutive centers exceeds `tol_frac` (0.5) of the median box "
            "height. A word broken across lines, with one box over both, is on "
            "the first. Exists because `line_idx` is a constant in many IA exports."
        ),
        code="scanpath_studio/analysis/measures.py:cluster_word_lines",
        output="Line index per word",
        tiers="A, C",
        status=STATUS_PARTIAL,
        consumers=(_UI, _API, _CORPUS),
        tests=("tests/test_measures.py", "tests/test_synthetic.py"),
    ),
    Computation(
        id="assign.runs",
        name="Runs and passes",
        category=CATEGORY_ASSIGNMENT,
        summary="Trial run, line run, and per-word visit/pass indices.",
        formula=(
            "Consecutive fixations on the same word form one *visit*; the n-th "
            "visit to a word is its n-th pass. Line runs break whenever the "
            "assigned line changes."
        ),
        code="scanpath_studio/analysis/measures.py:materialize_runs",
        output=(
            "run, linerun, word_runid, word_run (the visit's pass number), "
            "word_run_fix, nrun, reread (word_run > 1)"
        ),
        grouping="Ordered by `timestamp_ms` within a trial",
        precedence=(
            "Always recomputed: an imported column under any of these names is "
            "replaced. An imported `pass_index` (EyeLink's `reread` is renamed "
            "to it on load) is a separate column and is kept as given — "
            "nothing computes `pass_index`."
        ),
        tiers="A, C",
        status=STATUS_PARTIAL,
        consumers=(_UI, _API, _EXPORT, _CORPUS),
        tests=("tests/test_measures.py",),
    ),
    Computation(
        id="assign.progression",
        name="Progression and regression flags",
        category=CATEGORY_ASSIGNMENT,
        summary="Whether the *outgoing* saccade moves forward in the text.",
        formula=(
            "`progression = sign(next word_id − word_id)`. "
            "`is_regression = word_id < running max word_id in the trial` — i.e. "
            "relative to the furthest word reached, not to the previous fixation."
        ),
        code="scanpath_studio/analysis/measures.py:enrich_fixations",
        output="progression ∈ {−1, 0, 1}, is_regression",
        grouping="Per trial, in timestamp order",
        missing="Unassigned fixations give progression 0.",
        tiers="A, C",
        status=STATUS_VERIFIED,
        consumers=(_UI, _API, _EXPORT, _CORPUS),
        tests=("tests/test_measures.py", "tests/test_synthetic.py"),
    ),
    Computation(
        id="assign.saccade_class",
        name="Saccade reading class",
        category=CATEGORY_ASSIGNMENT,
        summary="Label each outgoing saccade by its reading role.",
        formula=(
            "From the word and text line of the two fixations, in this order: "
            "refixation (same word), regression (up to an earlier line, or back "
            "within a line), return sweep (down to a later line), forward (the "
            "next word on the line), skip (two or more words ahead on the line); "
            "`other` when either fixation has no assigned word."
        ),
        code="scanpath_studio/analysis/measures.py:classify_saccades",
        output="(not stored — computed for each figure)",
        precedence=(
            "Always computed; an imported `saccade_type` / `NEXT_SAC_DIRECTION` "
            "(a direction) is not used."
        ),
        tiers="A, C",
        status=STATUS_PARTIAL,
        consumers=(_UI, _API, _EXPORT),
        tests=("tests/test_saccade_class_filter.py",),
    ),
    # ------------------------------------------------------------------
    # Scientific measures
    # ------------------------------------------------------------------
    Computation(
        id="measure.ffd",
        name="First fixation duration (FFD)",
        category=CATEGORY_MEASURE,
        summary="Duration of the first fixation on a word, even if the reader first reaches it on a return visit.",
        formula=(
            "Duration of the word's first fixation, whenever it comes — as "
            "EyeLink's `IA_FIRST_FIXATION_DURATION`, so a computed and an "
            "imported value mean the same. Not conditioned on first pass: a word "
            "first reached by a regression has an FFD and `first_pass_skip_flag = True`; "
            "filter on `first_pass_skip_flag` for first-pass-only analyses."
        ),
        code="scanpath_studio/analysis/measures.py:compute_per_word_measures",
        output="first_fixation_duration_ms",
        unit="ms",
        grouping="(participant, trial[, screen], word)",
        missing=_UNFIXATED_MISSING,
        precedence="A precomputed `IA_FIRST_FIXATION_DURATION` wins.",
        tiers="A, D",
        status=STATUS_PARTIAL,
        reference="Rayner (1998), standard reading-measure definitions.",
        consumers=(_UI, _API),
        tests=("tests/test_measures.py", "tests/test_synthetic.py"),
    ),
    Computation(
        id="measure.fprt",
        name="First-pass gaze duration (FPRT)",
        category=CATEGORY_MEASURE,
        summary="Sum of the fixations in the word's first visit.",
        formula=(
            "Sum of every fixation in the word's **first** run, i.e. before the "
            "gaze leaves the word for the first time — whenever that run starts "
            "(EyeLink's `IA_FIRST_RUN_DWELL_TIME`; not conditioned on first pass, "
            "as `measure.ffd`). A fixation outside every word ends the run, "
            "as it does for `measure.second_pass`."
        ),
        code="scanpath_studio/analysis/measures.py:compute_per_word_measures",
        output="first_pass_gaze_duration_ms",
        unit="ms",
        grouping="(participant, trial[, screen], word)",
        missing=_UNFIXATED_MISSING,
        precedence="A precomputed IA gaze duration wins.",
        tiers="A, D",
        status=STATUS_PARTIAL,
        reference="Rayner (1998).",
        consumers=(_UI, _API),
        tests=("tests/test_measures.py", "tests/test_synthetic.py"),
    ),
    Computation(
        id="measure.rpd",
        name="Regression-path duration (RPD / go-past)",
        category=CATEGORY_MEASURE,
        summary="First entry to the word until the gaze passes it to the right.",
        formula=(
            "Total time from the word's first fixation until the first fixation "
            "on a **later** word — every fixation in between, including a first "
            "visit to an earlier, skipped word during the regression. "
            "Matches EyeLink's `IA_REGRESSION_PATH_DURATION` on 1779 of the "
            "sample data's 1780 fixated words. Fixations outside every word "
            "neither extend nor close the window."
        ),
        code="scanpath_studio/analysis/measures.py:compute_per_word_measures",
        output="regression_path_duration_ms",
        unit="ms",
        grouping="(participant, trial[, screen], word)",
        missing=_UNFIXATED_MISSING,
        tiers="A",
        status=STATUS_PARTIAL,
        reference=(
            "Definitions differ across toolkits (go-past vs regression path); "
            "`eyekit` is the intended comparison. Unresolved until that "
            "cross-validation runs."
        ),
        consumers=(_UI, _API),
        tests=("tests/test_measures.py", "tests/test_synthetic.py"),
    ),
    Computation(
        id="measure.tfd",
        name="Total fixation duration (TFD)",
        category=CATEGORY_MEASURE,
        summary="All time spent on a word across the whole trial.",
        formula="Sum of every fixation assigned to the word, any pass.",
        code="scanpath_studio/analysis/measures.py:compute_per_word_measures",
        output="total_fixation_duration_ms",
        unit="ms",
        missing="Never fixated ⇒ 0 (the word *was* read past; it got no time).",
        precedence="A precomputed IA dwell time wins.",
        tiers="A, D",
        status=STATUS_PARTIAL,
        consumers=(_UI, _API),
        tests=("tests/test_measures.py", "tests/test_synthetic.py"),
    ),
    Computation(
        id="measure.nfix",
        name="Fixations per word",
        category=CATEGORY_MEASURE,
        summary="Count of fixations assigned to a word.",
        formula="Row count of the word's assigned fixations.",
        code="scanpath_studio/analysis/measures.py:compute_per_word_measures",
        output="n_fixations",
        missing="Never fixated ⇒ 0.",
        tiers="A",
        status=STATUS_VERIFIED,
        consumers=(_UI, _API),
        tests=("tests/test_synthetic.py",),
    ),
    Computation(
        id="measure.skip",
        name="Skip flag / skip rate",
        category=CATEGORY_MEASURE,
        summary="A word counts as skipped if the reader does not fixate it on the first pass, even if they look at it later.",
        formula="`first_pass_skip_flag = no fixation in the word's first pass`.",
        code="scanpath_studio/analysis/measures.py:compute_per_word_measures",
        output="first_pass_skip_flag",
        unit="rate when aggregated (0–1)",
        missing="A word fixated only after a regression still counts as skipped.",
        tiers="A",
        status=STATUS_VERIFIED,
        consumers=(_UI, _API),
        tests=("tests/test_measures.py", "tests/test_synthetic.py"),
    ),
    Computation(
        id="measure.total_skip",
        name="Total skip flag / total skip rate",
        category=CATEGORY_MEASURE,
        summary="A word counts as skipped only if the reader never fixates it, on any pass.",
        formula=(
            "`total_skip_flag = (n_fixations == 0)`; where the fixation count is "
            "missing, `total_fixation_duration_ms == 0`. A word first reached by "
            "a regression has `first_pass_skip_flag = True` and `total_skip_flag = False`."
        ),
        code="scanpath_studio/analysis/measures.py:never_fixated",
        output="total_skip_flag",
        unit="rate when aggregated (0–1)",
        missing=(
            "Neither a fixation count nor a total fixation duration for the "
            "word ⇒ missing; a Words table with neither column has no "
            "`total_skip_flag`."
        ),
        precedence=(
            "Always follows the dataset's own fixation count or total fixation "
            "duration when it has one."
        ),
        tiers="A",
        status=STATUS_VERIFIED,
        consumers=(_UI, _API, _CLI),
        tests=("tests/test_measures.py", "tests/test_reading_measures.py"),
    ),
    Computation(
        id="measure.regressions",
        name="Regression in/out flags",
        category=CATEGORY_MEASURE,
        summary="Whether a word was returned to, or left backwards.",
        formula=(
            "`regression_in_flag` — some later fixation lands on this word after "
            "the gaze had moved past it. `regression_out_flag` — a regression "
            "to an earlier word is made from this word during first pass, before "
            "the eyes first leave it forwards (EyeLink's `IA_REGRESSION_OUT`); "
            "a regression from it later in the trial does not count."
        ),
        code="scanpath_studio/analysis/measures.py:compute_per_word_measures",
        output="regression_in_flag, regression_out_flag",
        unit="rate when aggregated (0–1)",
        precedence="Precomputed IA regression flags win (see `norm.flags`).",
        tiers="A",
        status=STATUS_PARTIAL,
        consumers=(_UI, _API),
        tests=("tests/test_measures.py", "tests/test_synthetic.py"),
    ),
    Computation(
        id="measure.landing_position",
        name="Initial landing position",
        category=CATEGORY_MEASURE,
        summary="Where in the word the first fixation landed, in letters.",
        formula=(
            "`char_width = geom.word_char_advance`; "
            "`offset = first_fix_x − word.x` (LTR) or "
            "`word.x + n·advance − first_fix_x` (RTL); "
            "`landing_position = offset / char_width + 1` — so the first letter "
            "starts at 1 and its center is 1.5. Unclipped: on a tiling corpus "
            "the box's last cell is the space after the word, which belongs to "
            "it, so a first fixation there reads `n + 1` to `n + 2`."
        ),
        code="scanpath_studio/analysis/measures.py:compute_per_word_measures",
        output="initial_landing_position",
        unit="letters",
        missing=(
            "Never fixated, zero width, or no text ⇒ NaN. Measured from the "
            "word's first fixation, first pass or not (as `measure.ffd`)."
        ),
        precedence=(
            "The scale is `geom.word_char_advance`, not "
            "`width / len(text)`, which on a tiling corpus puts every landing "
            "~`(n+1)/n` too far into the word."
        ),
        tiers="A",
        status=STATUS_PARTIAL,
        reference=(
            "Assumes a monospaced advance within the word box — exact for the "
            "app's monospace default, approximate for proportional fonts."
        ),
        consumers=(_UI, _API),
        tests=("tests/test_measures.py",),
    ),
    Computation(
        id="measure.landing_distance",
        name="Centred landing distance",
        category=CATEGORY_MEASURE,
        summary="Landing position relative to the word's center.",
        formula=(
            "`landing_position − (1 + len(text) / 2)` — the glyphs span "
            "`[1, n + 1)`, so that is the word's center. The center of "
            "the *letters*, not of the box: a tiling box's trailing space "
            "would move it half a letter right."
        ),
        code="scanpath_studio/analysis/measures.py:compute_per_word_measures",
        output="initial_landing_distance",
        unit="letters (0 = word center, negative = left of center)",
        missing="As `measure.landing_position`.",
        tiers="A",
        status=STATUS_PARTIAL,
        consumers=(_UI, _API),
        tests=("tests/test_measures.py",),
    ),
    Computation(
        id="measure.second_pass",
        name="Second-pass duration",
        category=CATEGORY_MEASURE,
        summary="Time spent on the word during its second visit.",
        formula="Sum of the fixations in the word's second run.",
        code="scanpath_studio/analysis/measures.py:compute_per_word_measures",
        output="second_pass_duration_ms",
        unit="ms",
        missing=(
            "Fewer than two runs ⇒ 0. An imported blank "
            "`IA_SECOND_RUN_DWELL_TIME` becomes 0 too, where the fixation count "
            "is known."
        ),
        tiers="A",
        status=STATUS_PARTIAL,
        consumers=(_UI, _API),
        tests=("tests/test_measures.py",),
    ),
    Computation(
        id="measure.single_fix",
        name="Single-fixation duration",
        category=CATEGORY_MEASURE,
        summary="First-pass duration when the first pass was exactly one fixation.",
        formula="FFD when the word's first run has length 1, else NaN.",
        code="scanpath_studio/analysis/measures.py:compute_per_word_measures",
        output="single_fixation_duration_ms",
        unit="ms",
        missing=("A first run of more than one fixation ⇒ NaN. " + _UNFIXATED_MISSING),
        tiers="A",
        status=STATUS_PARTIAL,
        reference="Rayner (1998).",
        consumers=(_UI, _API),
        tests=("tests/test_measures.py",),
    ),
    Computation(
        id="measure.reg_in_count",
        name="Regressions into word",
        category=CATEGORY_MEASURE,
        summary="How many times the gaze came back to this word.",
        formula=(
            "Number of regressions into the word — entries from a later word "
            "(EyeLink's `IA_REGRESSION_IN_COUNT`). A re-entry from an *earlier* "
            "word is a new run but not a regression in."
        ),
        code="scanpath_studio/analysis/measures.py:compute_per_word_measures",
        output="regression_in_count",
        missing="Never regressed into ⇒ 0.",
        tiers="A",
        status=STATUS_PARTIAL,
        consumers=(_UI, _API),
        tests=("tests/test_measures.py",),
    ),
    Computation(
        id="fix.saccade_amplitude",
        name="Saccade amplitude",
        category=CATEGORY_MEASURE,
        summary="Distance between consecutive fixations — always pixels.",
        formula="`sqrt(dx² + dy²)` between consecutive fixations in the trial.",
        code="scanpath_studio/analysis/measures.py:enrich_fixations",
        output="saccade_amplitude",
        unit="px",
        grouping="Per trial, in timestamp order; the first fixation has none.",
        missing="First fixation of a trial ⇒ NaN.",
        precedence=(
            "A source column literally named `saccade_amplitude` is assumed to "
            "be pixels and kept. EyeLink's **degree**-valued "
            "`NEXT_SAC_AMPLITUDE` / `PREVIOUS_SAC_AMPLITUDE` normalize to "
            "`next_/prev_saccade_amplitude_deg` and never reach this column — "
            "they are different quantities *and* different saccades."
        ),
        tiers="A, C",
        status=STATUS_VERIFIED,
        consumers=(_UI, _API, _EXPORT, _CORPUS),
        tests=("tests/test_measures.py",),
    ),
    Computation(
        id="fix.angles",
        name="Saccade angles",
        category=CATEGORY_MEASURE,
        summary="Incoming and outgoing saccade direction.",
        formula=(
            "`angle_incoming = degrees(atan2(−dy, dx))` from the previous "
            "fixation; `angle_outgoing` is the next fixation's incoming angle. "
            "`−dy` because screen y grows downwards, so 0° is rightward and "
            "positive is up."
        ),
        code="scanpath_studio/analysis/measures.py:enrich_fixations",
        output="angle_incoming, angle_outgoing",
        unit="degrees (−180, 180]",
        missing="Trial edges ⇒ NaN.",
        tiers="A, C",
        status=STATUS_VERIFIED,
        consumers=(_UI, _API, _EXPORT),
        tests=("tests/test_measures.py",),
    ),
    Computation(
        id="fix.rebased_onsets",
        name="Rebased fixation onsets",
        category=CATEGORY_MEASURE,
        summary="Trial-relative onset times. Only a replay uses an estimated one.",
        formula=(
            "Onsets rebased so the trial starts at 0, from `timestamp_ms` where "
            "present. A missing onset between two recorded ones is placed by the "
            "durations, with the time left over shared equally between the "
            "pauses. Any other missing onset follows the previous fixation's end, "
            "after the replay's *Gap (ms)* (0 by default)."
        ),
        code="scanpath_studio/analysis/measures.py:reading_clock",
        output="Onset array",
        unit="ms",
        missing="Recorded onsets that run backwards beside missing ones ⇒ all estimated.",
        tiers="A, C",
        status=STATUS_PARTIAL,
        consumers=(_UI, _API, _CLI),
        tests=("tests/test_measures.py",),
    ),
    # ------------------------------------------------------------------
    # Preprocessing
    # ------------------------------------------------------------------
    Computation(
        id="pre.merge_short",
        name="Short-fixation merging",
        category=CATEGORY_PREPROCESSING,
        summary="Fold a short fixation into a neighbour within a character distance.",
        formula=(
            "A fixation below the short threshold is merged into the nearer "
            "adjacent fixation when that neighbour is within the merge distance, "
            "expressed in characters and converted to px via "
            "`geom.word_char_advance`. Durations add; position follows the "
            "survivor."
        ),
        precedence=(
            "The conversion reads the shared letter scale, so "
            '"within 1 character" means the same on every word.'
        ),
        code="scanpath_studio/analysis/preprocessing.py:merge_short_fixations",
        output="A reduced fixation frame",
        unit="ms threshold, characters distance",
        missing="Off by default; original rows stay available.",
        tiers="A, C",
        status=STATUS_PARTIAL,
        reference="A common cleaning step; thresholds are the user's choice.",
        consumers=(_UI_PREPROCESSING, _API, _CLI, _EXPORT),
        tests=("tests/test_preprocessing.py",),
    ),
    Computation(
        id="pre.exclude_short",
        name="Short/long fixation exclusion",
        category=CATEGORY_PREPROCESSING,
        summary="Soft-exclude fixations outside a duration window.",
        formula="Drop fixations shorter than / longer than the chosen bounds.",
        code="scanpath_studio/analysis/preprocessing.py:preprocess_fixations",
        unit="ms",
        missing="Soft: excluded rows are reported, not deleted from the source.",
        tiers="C",
        status=STATUS_PARTIAL,
        consumers=(_UI_PREPROCESSING, _API, _CLI, _EXPORT),
        tests=("tests/test_preprocessing.py",),
    ),
    Computation(
        id="pre.blink_adjacent",
        name="Blink-adjacent exclusion",
        category=CATEGORY_PREPROCESSING,
        summary="Drop fixations immediately before/after a blink.",
        formula=(
            "Exclude the rows flagged `is_blink`, the fixations beside them in "
            "the trial's onset order, and those the table itself puts beside a "
            "blink: `blink_before`, `blink_after`, or a `blink_around` "
            "(`CURRENT_FIX_BLINK_AROUND`) of BEFORE, AFTER or BOTH."
        ),
        code="scanpath_studio/analysis/preprocessing.py:preprocess_fixations",
        missing="None of these columns ⇒ the option has no effect.",
        tiers="C",
        status=STATUS_PARTIAL,
        consumers=(_UI_PREPROCESSING, _API, _CLI, _EXPORT),
        tests=("tests/test_preprocessing.py",),
    ),
    Computation(
        id="pre.cleaning_report",
        name="Cleaning report",
        category=CATEGORY_PREPROCESSING,
        summary="What the preprocessing pass would remove, and why.",
        formula="Counts per exclusion reason over the unfiltered frame.",
        code="scanpath_studio/analysis/preprocessing.py:cleaning_report",
        output="Cleaning report table",
        tiers="C",
        status=STATUS_PARTIAL,
        consumers=(_UI_PREPROCESSING, _API, _CLI, _EXPORT, _INSPECT_DERIVED),
        tests=("tests/test_preprocessing.py",),
    ),
    Computation(
        id="pre.sentence_measures",
        name="Sentence-level measures",
        category=CATEGORY_PREPROCESSING,
        summary="Per-sentence reading time and counts.",
        formula=(
            "Words are grouped into sentences by `infer_sentence_ids` "
            "(terminal punctuation). Each sentence's durations, fixation and "
            "run counts, go-past times and skip flag are then derived from the "
            "fixations on its words; the supplied word measures are not used, "
            "so a sentence with no fixations reads as skipped (which is why "
            "Corpus Analysis → Per sentence is experimental)."
        ),
        code="scanpath_studio/analysis/preprocessing.py:sentence_measures",
        output="Sentences table",
        unit="ms, counts",
        missing="Sentence inference is textual, not annotated — approximate.",
        tiers="C",
        status=STATUS_PARTIAL,
        consumers=(_CORPUS, _API, _CLI, _EXPORT, _INSPECT_DERIVED),
        tests=("tests/test_preprocessing.py",),
    ),
    Computation(
        id="pre.saccade_table",
        name="Saccade table",
        category=CATEGORY_PREPROCESSING,
        summary="One row per saccade, with amplitude, angle and class.",
        formula=(
            "Consecutive fixation pairs within a trial; amplitude in px, and in "
            "degrees only when `pixels_per_degree` is supplied. When the fixations "
            "carry the tracker's recorded saccades (`next_saccade_*`), each row "
            "also holds the one leaving its first fixation as `recorded_*`, "
            "copied as recorded."
        ),
        code="scanpath_studio/analysis/preprocessing.py:saccade_table",
        output="Saccades table",
        unit="px, deg (when geometry is known), ms",
        missing="Assumed geometry ⇒ the degree columns inherit that assumption.",
        tiers="C",
        status=STATUS_PARTIAL,
        consumers=(_API, _CLI, _EXPORT, _INSPECT_DERIVED),
        tests=("tests/test_preprocessing.py",),
    ),
    Computation(
        id="pre.character_grid",
        name="Character grid",
        category=CATEGORY_PREPROCESSING,
        summary="Per-character boxes derived from word boxes.",
        formula=(
            "Character `k` of a word spans `x + (k−1) × advance` to `x + k × "
            "advance`, where the advance is `geom.word_char_advance`."
        ),
        code="scanpath_studio/analysis/preprocessing.py:character_grid",
        unit="px",
        missing="Proportional fonts make this an approximation.",
        precedence=(
            "The advance is the shared letter scale, not `width / "
            "len(text)` — which on a tiling corpus stretched the glyph row "
            "across the trailing inter-word padding, so each character box after "
            "the first sat progressively further right than its glyph."
        ),
        tiers="A, C",
        status=STATUS_CONVENTION,
        consumers=(_API, _CLI, _EXPORT, _INSPECT_DERIVED),
        tests=("tests/test_preprocessing.py",),
    ),
    Computation(
        id="pre.rtl",
        name="Right-to-left detection",
        category=CATEGORY_PREPROCESSING,
        summary="Whether a word's script runs right to left.",
        formula="Unicode range test over the word's characters.",
        code="scanpath_studio/analysis/preprocessing.py:detect_right_to_left",
        output="right_to_left",
        tiers="A, C",
        status=STATUS_VERIFIED,
        consumers=(_UI, _API, _CORPUS),
        tests=("tests/test_preprocessing.py",),
    ),
    Computation(
        id="pre.sensitivity",
        name="Measure sensitivity",
        category=CATEGORY_PREPROCESSING,
        summary="How much the word measures move under different line assignments.",
        formula=(
            "Each trial's fixations are line-assigned by every method in "
            "`methods` (default `attach`, `slice`, `consensus`), FFD / FPRT / "
            "RPD / TFD are recomputed per method, and each word's spread (max − "
            "min across methods) is reported beside a per-trial correction "
            "report."
        ),
        code="scanpath_studio/analysis/preprocessing.py:measure_sensitivity",
        tiers="C",
        status=STATUS_PARTIAL,
        consumers=(_API_EXPERIMENTAL,),
        tests=("tests/test_preprocessing.py",),
    ),
    Computation(
        id="align.algorithms",
        name="Vertical drift correction",
        category=CATEGORY_PREPROCESSING,
        summary="Line-assignment algorithms, ported natively.",
        formula=(
            "The ten Carr et al. algorithms — `attach`, `chain`, `cluster`, "
            "`compare`, `merge`, `regress`, `segment`, `split`, `stretch`, "
            "`warp` — plus `slice` and a `consensus` vote over them. Each "
            "reassigns fixation *y* to a text line. Experimental."
        ),
        code="scanpath_studio/analysis/alignment.py:correct",
        output="Corrected fixation y (display only; exported tables stay raw)",
        missing="Off by default; the original coordinates are never overwritten.",
        tiers="B, C",
        status=STATUS_PARTIAL,
        reference=(
            "Carr, Pescuma, Furlan, Ktori & Crepaldi (2021), *Algorithms for the "
            "automated correction of vertical drift in eye-tracking data*, "
            "Behavior Research Methods. Ported from the reference implementation "
            "— the one entry with a genuine tier-B comparison."
        ),
        consumers=(_UI, _API, _CLI),
        tests=("tests/test_alignment.py", "tests/test_cli_drift.py"),
    ),
    # ------------------------------------------------------------------
    # Aggregation / statistics
    # ------------------------------------------------------------------
    Computation(
        id="agg.corpus_overview",
        name="Mean and range or standard deviation by text or participant",
        category=CATEGORY_AGGREGATION,
        summary="Compares a recorded word measure across the filtered corpus.",
        formula=(
            "Average the word values within each reading. For a participant, summarize "
            "those reading means. For a text, first average each participant’s readings "
            "of that text, then summarize the participant means. Show the mean "
            "alone, or with either the observed minimum and maximum or ±1 sample standard "
            "deviation (n − 1)."
        ),
        code="scanpath_studio/analysis/aggregation.py:corpus_overview",
        unit="same as the measure",
        grouping="Readings use participant and trial IDs across their screens. Text comparisons use a mapped Text ID.",
        missing="Only finite, reading-specific values contribute. Shared stimulus copies are excluded. A group with no values keeps its counts and has a blank mean. SD is blank with fewer than two contributing means.",
        tiers="A, C",
        status=STATUS_VERIFIED,
        consumers=(_CORPUS, _API, _CLI),
        tests=("tests/test_corpus_overview.py",),
    ),
    Computation(
        id="agg.measure_values",
        name="Measure value extraction",
        category=CATEGORY_AGGREGATION,
        summary="Pull one registered measure's values out of a frame.",
        formula=(
            "The `data_fields.MEASURES` entry names the frame (words or "
            "fixations), the column and the unit; values are coerced numeric and "
            "NaNs dropped."
        ),
        code="scanpath_studio/analysis/aggregation.py:measure_values",
        missing="Non-numeric entries become NaN and are dropped, not zeroed.",
        tiers="C, D",
        status=STATUS_PARTIAL,
        consumers=(_CORPUS, _API),
        tests=("tests/test_aggregation.py",),
    ),
    Computation(
        id="agg.aggregate_value",
        name="Central tendency",
        category=CATEGORY_AGGREGATION,
        summary="The Aggregate selector: mean / median / sum.",
        formula="`np.nanmean` · `np.nanmedian` · `np.nansum` over the values.",
        code="scanpath_studio/analysis/aggregation.py:aggregate_value",
        missing="NaN-skipping throughout; an all-NaN input gives NaN.",
        tiers="A, C",
        status=STATUS_VERIFIED,
        consumers=(_CORPUS, _API),
        tests=("tests/test_aggregation.py",),
    ),
    Computation(
        id="agg.spread",
        name="Spread band",
        category=CATEGORY_AGGREGATION,
        summary="The error band drawn around an aggregate.",
        formula=(
            "`SD` → ±1 sample std (ddof=1) · `SEM` → ±std/√n · `IQR` → the 25th "
            "and 75th percentiles · `Bootstrap CI` → `agg.bootstrap_ci`. With "
            "`agg='sum'`, SD/SEM/IQR fall back to the bootstrap: the spread of "
            "individual observations does not bracket a total. `None` draws no band."
        ),
        code="scanpath_studio/analysis/aggregation.py:spread_bounds",
        missing="Empty input or NaN center ⇒ a zero-width band.",
        tiers="A, C",
        status=STATUS_VERIFIED,
        consumers=(_CORPUS, _API),
        tests=("tests/test_aggregation.py",),
    ),
    Computation(
        id="agg.bootstrap_ci",
        name="Bootstrap confidence interval",
        category=CATEGORY_AGGREGATION,
        summary="Percentile bootstrap CI of the chosen aggregate.",
        formula=(
            "1000 resamples with replacement; the CI is the 2.5th and 97.5th "
            "percentiles of the resampled statistic."
        ),
        code="scanpath_studio/analysis/aggregation.py:bootstrap_ci",
        unit="same as the measure",
        missing="n < 2 ⇒ a degenerate interval at the point estimate.",
        precedence="Seeded (`seed=0`) — the same data gives the same interval.",
        tiers="A, C",
        status=STATUS_VERIFIED,
        reference="Percentile bootstrap; no bias correction.",
        consumers=(_CORPUS, _API),
        tests=("tests/test_aggregation.py",),
    ),
    Computation(
        id="agg.effect_size",
        name="Group means and difference",
        category=CATEGORY_AGGREGATION,
        summary="Two groups' means, their difference and Cohen's d.",
        formula=(
            "Each value is one participant's mean of the measure (pooled "
            "observations when the data names no participants). "
            "`mean_diff = mean(A) − mean(B)`. Cohen's *d* uses the pooled SD "
            "`sqrt(((nA−1)·varA + (nB−1)·varB) / (nA+nB−2))` with ddof=1, and "
            "is shown only when the groups share no participant."
        ),
        code="scanpath_studio/analysis/aggregation.py:group_mean_difference",
        output="mean_a, mean_b, mean_diff, cohen_d, n_a, n_b",
        grouping="One value per participant in each group",
        missing=(
            "n < 2 in either group ⇒ NaN *d*. A zero pooled SD gives "
            "**NaN**, not 0.0, so it cannot read as 'no effect' beside a "
            "non-zero mean difference."
        ),
        tiers="A, C",
        status=STATUS_PARTIAL,
        reference=(
            "**Descriptive only** — no significance test. A participant in both "
            "groups contributes to both means, so the groups are not "
            "independent samples."
        ),
        consumers=(_CORPUS, _API),
        tests=("tests/test_aggregation.py",),
    ),
    Computation(
        id="agg.group_mask",
        name="Group definition",
        category=CATEGORY_AGGREGATION,
        summary="Which rows belong to a cohort.",
        formula=(
            "A spec maps column → allowed values; the mask is the conjunction of "
            "membership tests. Two modes: split one field, or two independent "
            "filter sets. A key may be a tuple of columns matched as one "
            "composite key: a trial-metadata field resolves to the "
            "(participant, trial) readings its rows describe, a participant field to "
            "participant ids and a text field to text ids — the tables are never "
            "joined onto the frames."
        ),
        code="scanpath_studio/analysis/aggregation.py:group_mask",
        missing=(
            "A column (or any column of a composite key) absent from the frame "
            "contributes no constraint; a metadata selection that matches "
            "nothing selects no rows."
        ),
        tiers="A, C",
        status=STATUS_VERIFIED,
        consumers=(_CORPUS, _API),
        tests=("tests/test_aggregation.py",),
    ),
    Computation(
        id="agg.word_profile",
        name="Per-word cohort profile",
        category=CATEGORY_AGGREGATION,
        summary="A measure per word position, aggregated across participants.",
        formula=(
            "Two steps per word id, both with the chosen `agg.aggregate_value` "
            "(mean, median or sum): first within each participant, over their "
            "finite values from repeated readings of the text (z-scored within "
            "the participant first when **Z-score per participant** is on); then "
            "across those participant values, with the `agg.spread` band and "
            "`n` = the contributing participants. One screen of a multipart "
            "text at a time."
        ),
        code="scanpath_studio/analysis/aggregation.py:cohort_word_profile",
        missing=(
            "A word with no finite value keeps its row with `n = 0` and no value. "
            "A word with fewer participants than **Min participants per word** is "
            "marked `enough = False`, and the view hides it when that minimum is "
            "above 1."
        ),
        tiers="C",
        status=STATUS_PARTIAL,
        consumers=(_CORPUS, _API),
        tests=("tests/test_aggregation.py",),
    ),
    Computation(
        id="agg.word_rates",
        name="Skip / regression rate profile",
        category=CATEGORY_AGGREGATION,
        summary="Rate measures per word.",
        formula=(
            "Mean of the 0/1 flag over the participants who reported it — a "
            "proportion in [0, 1]. Each rate has its own participant count "
            "(`n_skip`, `n_regression_in`) and its own minimum-participants verdict."
        ),
        code="scanpath_studio/analysis/aggregation.py:word_rate_profile",
        unit="proportion",
        missing=(
            "A missing flag is no observation: it is left out of that rate and "
            "its participant count, never read as 0. A rate below the minimum "
            "participants is hidden; the word stays while its other rate stands. "
            "With the computed reading measures turned on and no flags in the "
            "dataset, the flags come from `measure.skip` and "
            "`measure.regressions`, measured over every word of the text's "
            "readings."
        ),
        tiers="A, C",
        status=STATUS_PARTIAL,
        consumers=(_CORPUS, _API),
        tests=("tests/test_aggregation.py",),
    ),
    Computation(
        id="agg.reader_summary",
        name="Per-participant summary",
        category=CATEGORY_AGGREGATION,
        summary="One row per participant: totals, means and rates.",
        formula=(
            "Counts and NaN-skipping means over that participant's rows. "
            "`mean_saccade_px` is the mean of `fix.saccade_amplitude` and is "
            "in pixels."
        ),
        code="scanpath_studio/analysis/aggregation.py:reader_summary_table",
        output="Participant summary table",
        unit="ms, px, counts, proportions",
        tiers="C, D",
        status=STATUS_PARTIAL,
        consumers=(_CORPUS, _EXPORT, _INSPECT, _API),
        tests=("tests/test_aggregation.py",),
    ),
    Computation(
        id="agg.trial_summary",
        name="Per-trial summary",
        category=CATEGORY_AGGREGATION,
        summary="One row per trial: reading time, counts, rates.",
        formula=(
            "Counts and sums over the trial's fixations and word measures. "
            "`reading_time_ms` is last fixation end − first fixation start; "
            "without recorded fixation onsets it is the summed fixation "
            "durations, and `reading_time_source` says it is an estimate. "
            "`wpm` = words ÷ reading time. A visit is an unbroken stretch of "
            "fixations on one word, ended by a fixation on another word or "
            "outside every word (`measures.word_visits`): `nrun` counts the "
            "visits, `first_pass_ms` adds up each word's first visit (the sum "
            "of the words' FPRT), `rereading_ms` every later one, and "
            "`refixation_rate` is the share of words whose first visit has "
            "more than one fixation."
        ),
        missing=(
            "No onset column ⇒ reading time and wpm are duration-based "
            "estimates, labeled as such — never the 0, 1, 2, … order numbers."
        ),
        code="scanpath_studio/analysis/aggregation.py:trial_summary_table",
        output="Trials table",
        unit="ms, counts",
        tiers="C, D",
        status=STATUS_PARTIAL,
        consumers=(_CORPUS, _EXPORT, _INSPECT, _API),
        tests=("tests/test_aggregation.py", "tests/test_properties.py"),
    ),
    Computation(
        id="agg.normalize",
        name="Normalized measure column",
        category=CATEGORY_AGGREGATION,
        summary="Rescale a measure for cross-participant comparison.",
        formula=(
            "Per-participant z-score, `(value − participant mean) / participant SD`, "
            "when **Z-score per participant** is on. The mean and SD span the "
            "participant's values in the view's selection; the two-group views "
            "take them before splitting the readings into groups, so a "
            "participant in both groups keeps the difference between them."
        ),
        code="scanpath_studio/analysis/aggregation.py:add_normalized_column",
        missing=(
            "A participant with zero variance (or one value) ⇒ 0, the participant's own "
            "mean; a missing value stays NaN."
        ),
        tiers="A, C",
        status=STATUS_PARTIAL,
        consumers=(_CORPUS,),
        tests=("tests/test_aggregation.py",),
    ),
    Computation(
        id="agg.landing_curve",
        name="Landing-position curve",
        category=CATEGORY_AGGREGATION,
        summary="Distribution of initial landing positions by word length.",
        formula=(
            "Histogram of the landing position as a *fraction of the word's "
            "interest area* — `(first_fix_x − word.x) / width` over the "
            "experiment's own box, i.e. `(measure.landing_position − 1)` over "
            "the box's `width / geom.word_char_advance` character cells (RTL "
            "counted from where the glyphs end, as the letter position is). "
            "Unclipped — binned per word length."
        ),
        code="scanpath_studio/analysis/aggregation.py:landing_positions",
        unit=(
            "fraction of the interest area (0–1 for a landing inside the box), "
            "or px with `as_fraction=False`"
        ),
        precedence=(
            "On a glyph-tight corpus the box is the glyph run, so 0 is "
            "the first letter's edge and 1 the last's. On a tiling corpus the "
            "box's last cell is the space after the word, so the glyphs fill "
            "`[0, n / (n + 1))` and a landing on that space reads just below 1, "
            "not clipped onto 1.0. A first fixation assigned from outside the box "
            "(by an imported `word_id`) reads below 0 or above 1 rather than "
            "being clipped onto an edge. The origin is the word's `x` and the "
            "scale is `geom.word_char_advance`."
        ),
        tiers="C",
        status=STATUS_PARTIAL,
        consumers=(_CORPUS,),
        tests=("tests/test_aggregation.py",),
    ),
    Computation(
        id="agg.over_time",
        name="Trend over time",
        category=CATEGORY_AGGREGATION,
        summary="A measure by trial index or fixation index.",
        formula="Aggregate per index position across the selection.",
        code="scanpath_studio/analysis/aggregation.py:metric_over_time",
        missing="Index positions with no data are gaps, not zeros.",
        tiers="C",
        status=STATUS_PARTIAL,
        consumers=(_CORPUS,),
        tests=("tests/test_aggregation.py",),
    ),
    # ------------------------------------------------------------------
    # Similarity
    # ------------------------------------------------------------------
    Computation(
        id="sim.nld",
        name="Normalized Levenshtein distance",
        category=CATEGORY_SIMILARITY,
        summary="Scanpath similarity over AoI sequences.",
        formula=(
            "`levenshtein(a, b) / max(len(a), len(b))` ∈ [0, 1]; 0 is identical. "
            "Two empty sequences give 0."
        ),
        code="scanpath_studio/analysis/similarity.py:normalized_levenshtein",
        unit="dimensionless (0–1)",
        missing="Experimental.",
        tiers="A, C",
        status=STATUS_VERIFIED,
        reference="Standard edit-distance scanpath comparison.",
        consumers=(_UI, _API),
        tests=("tests/test_similarity.py",),
    ),
    Computation(
        id="sim.aoi_sequence",
        name="AoI sequence",
        category=CATEGORY_SIMILARITY,
        summary="The symbol string an NLD comparison runs on.",
        formula=(
            "Assigned `word_id`s in fixation order, with unassigned fixations "
            "dropped and (optionally) immediate repeats collapsed."
        ),
        code="scanpath_studio/analysis/similarity.py:aoi_sequence",
        missing="A trial with no assigned fixations yields an empty sequence.",
        tiers="A, C",
        status=STATUS_VERIFIED,
        consumers=(_UI, _API),
        tests=("tests/test_similarity.py",),
    ),
    Computation(
        id="sim.windowed",
        name="NLD by fixation index / time",
        category=CATEGORY_SIMILARITY,
        summary="Similarity restricted to a window of the scanpath.",
        formula="`sim.nld` over the sub-sequence inside the index or time window.",
        code="scanpath_studio/analysis/similarity.py:nld_by_fixation_index",
        tiers="C",
        status=STATUS_PARTIAL,
        consumers=(_UI, _API),
        tests=("tests/test_similarity.py",),
    ),
    # ------------------------------------------------------------------
    # Unit / coordinate conversion
    # ------------------------------------------------------------------
    Computation(
        id="geom.pixels_per_degree",
        name="Pixels per degree of visual angle",
        category=CATEGORY_GEOMETRY,
        summary="The screen-geometry conversion every angular unit depends on.",
        formula=(
            "`px_per_mm = canvas_width_px / monitor_width_mm`; "
            "`mm_per_degree = 2 · viewing_distance_mm · tan(0.5°)`; "
            "`px_per_degree = px_per_mm · mm_per_degree`."
        ),
        code="scanpath_studio/dataio/experimental_setup.py:pixels_per_degree",
        unit="px / degree",
        missing="Any missing geometry ⇒ no conversion is offered at all.",
        precedence=(
            "**Provenance matters more than the number.** Every built-in corpus "
            "assumes its monitor size and viewing distance, so a degree-valued "
            "result inherits that — see the *Recording setup* panel."
        ),
        tiers="A, C",
        status=STATUS_VERIFIED,
        consumers=(_UI, _API, _CLI, _EXPORT),
        tests=("tests/test_experimental_setup.py",),
    ),
    Computation(
        id="geom.font_pt_to_px",
        name="Font point size to pixels",
        category=CATEGORY_GEOMETRY,
        summary="Typography conversion for true-scale text rendering.",
        formula="`px = pt · dpi / 72`.",
        code="scanpath_studio/dataio/experimental_setup.py:font_pt_to_px",
        unit="px",
        tiers="A, C",
        status=STATUS_VERIFIED,
        consumers=(_UI, _API, _CLI),
        tests=("tests/test_experimental_setup.py",),
    ),
    Computation(
        id="geom.word_box_bounds",
        name="Word interest-area edges",
        category=CATEGORY_GEOMETRY,
        summary="Where one word's interest area ends and the next begins.",
        formula=(
            "`x .. x + width` by `y .. y + height` — the experiment's own "
            "rectangles, unmodified. On a tiling corpus each box includes the "
            "space after its word."
        ),
        code="scanpath_studio/analysis/measures.py:word_box_bounds",
        unit="px",
        precedence=(
            "The boundary *between* words, for everything that tests a point "
            "against a box or draws one: `assign.fixation_to_word`, "
            "`assign.in_text`, the drawn outlines, the word heatmaps, the "
            "critical-span frame, drift correction and the model scanpaths. A "
            "position *inside* a word goes through `geom.word_char_advance` "
            "instead, and where its letters are through `geom.word_glyph_span`; the drawn word label is centered in the box."
        ),
        tiers="A, C",
        status=STATUS_PARTIAL,
        consumers=(_UI, _API, _CORPUS),
        tests=("tests/test_word_box_geometry.py", "tests/test_word_id_offset.py"),
    ),
    Computation(
        id="geom.word_box_space_px",
        name="Inter-word padding baked into each box",
        category=CATEGORY_GEOMETRY,
        summary="Detects a tiling layout that carries one trailing space per box.",
        formula=(
            "Median of `width / (len(text) + 1)` across one trial's words — the "
            "advance — reported only when the boxes are consistently that wide "
            "**and** actually tile (no gaps). Anything else ⇒ `0.0`, i.e. "
            "'these AOIs are glyph-tight — each box is its glyph run'."
        ),
        code="scanpath_studio/analysis/measures.py:word_box_space_px",
        unit="px",
        missing="No usable words ⇒ 0.0 (glyph-tight), never a guess.",
        precedence=(
            "Never moves a box edge; it only tells "
            "`geom.word_char_advance` and `geom.word_glyph_span` how many "
            "character cells a box holds."
        ),
        tiers="A, C",
        status=STATUS_VERIFIED,
        consumers=(_UI, _API, _EXPORT),
        tests=("tests/test_measures.py",),
    ),
    Computation(
        id="geom.word_char_advance",
        name="Character advance within a word",
        category=CATEGORY_GEOMETRY,
        summary="How wide one letter is — the scale for every within-word position.",
        formula=(
            "`width / (len(text) + 1)` when `geom.word_box_space_px` finds "
            "trailing padding, else `width / len(text)`."
        ),
        code="scanpath_studio/analysis/measures.py:word_char_advance",
        unit="px / character",
        missing="No `text`/`width` ⇒ NaN, and the letter measures report NaN.",
        precedence=(
            "The single accessor for the letter scale, as `geom.word_box_bounds` "
            "is for the boundary between words: `measure.landing_position`, "
            "`measure.landing_distance`, `agg.landing_curve` and the saccade "
            "table's launch/landing letter all read it. Deriving "
            "`width / len(text)` instead would be one advance too wide on a "
            "tiling corpus, by a factor that varies with word length."
        ),
        tiers="A, C",
        status=STATUS_VERIFIED,
        consumers=(_UI, _API, _EXPORT, _CORPUS),
        tests=("tests/test_measures.py",),
    ),
    Computation(
        id="geom.word_glyph_span",
        name="Where a word's glyphs are",
        category=CATEGORY_GEOMETRY,
        summary="The glyph run inside a word's box — where its letters are.",
        formula=(
            "Starts at `x` and runs `len(text) × geom.word_char_advance`: the "
            "whole box on a glyph-tight corpus, one advance short of it on a "
            "tiling one. No `text` ⇒ the box width."
        ),
        code="scanpath_studio/analysis/measures.py:word_glyph_span",
        unit="px",
        precedence=(
            "Not an interest area: `agg.landing_curve` measures a landing "
            "across it and mirrors an RTL one. Measured against "
            "OneStop's own Experiment Builder screens: each tiling box is "
            "centered on its word, half a space either side, so the run's "
            "`x` start is half an advance early there; the label uses the box "
            "center, the landing measures do not."
        ),
        tiers="A",
        status=STATUS_PARTIAL,
        consumers=(_UI, _API, _CORPUS),
        tests=("tests/test_word_box_geometry.py",),
    ),
    # ------------------------------------------------------------------
    # Display / export transformations
    # ------------------------------------------------------------------
    Computation(
        id="disp.marker_sizes",
        name="Fixation marker sizing",
        category=CATEGORY_DISPLAY,
        summary="Marker size encodes fixation duration on one fixed scale.",
        formula=(
            "Fixed scales (`marker_size_scale` = `sqrt`, the default; `linear`; "
            "`log`): `size = s_min + (s_max − s_min) · (f(d) − f(lo)) / "
            "(f(hi) − f(lo))`, with `d` clamped to the duration bounds "
            "`[lo, hi]` (`marker_duration_range`, default 50–600 ms) and `f` "
            "= √, identity or ln. `relative`: linear between the drawn set's "
            "own shortest and longest duration, so sizes compare only within "
            "one figure. **Display only** — "
            "never a recorded value."
        ),
        code="scanpath_studio/figures/plots.py:compute_marker_sizes",
        unit="px (marker diameter)",
        missing="A missing duration uses the midpoint of the marker size range.",
        precedence=(
            "One scale for single-trial figures, both comparison sides, replays "
            "and bulk exports, so a duration draws at one size in all of them; "
            "only the px range is per scanpath in Compare."
        ),
        tiers="C, D",
        status=STATUS_CONVENTION,
        consumers=(_UI, _API, _CLI, _EXPORT),
        tests=(
            "tests/test_duration_scale.py",
            "tests/test_plots.py",
            "tests/test_builder_parity.py",
        ),
    ),
    Computation(
        id="disp.axis_ranges",
        name="Axis ranges and inversion",
        category=CATEGORY_DISPLAY,
        summary="Screen coordinates, drawn the way the screen is.",
        formula=(
            "The y axis is inverted (`y_range = [max, min]`) so the figure "
            "matches the display; ranges come from the canvas, not the data, "
            "when a canvas size is known."
        ),
        code="scanpath_studio/figures/plots.py:compute_axis_ranges",
        unit="px",
        tiers="C, D",
        status=STATUS_CONVENTION,
        consumers=(_UI, _API, _CLI, _EXPORT),
        tests=("tests/test_plots.py",),
    ),
    Computation(
        id="disp.true_scale",
        name="True-scale text rendering",
        category=CATEGORY_DISPLAY,
        summary="One line of text fills its share of the recorded line pitch.",
        formula=(
            "A word label's font is `1/line_spacing` of the line pitch (the median "
            "line-to-line distance of the word boxes), capped so the words fit "
            "their box widths (`plots._width_fit_font`; the smaller wins), in "
            "data pixels converted at the figure's display scale. When the "
            "boxes are monospace words padded alike — half the gap to each "
            "neighbour — the font is read off them instead: one character cell "
            "is the slope of box width over word length "
            "(`plots._padded_monospace_font`), over the font's advance. The "
            "figure is drawn at its exact pixel size and scaled as one block."
        ),
        code="scanpath_studio/ui/tabs.py:render_true_scale_chart",
        # The spatial plot must stay on this path: `st.plotly_chart` loses the
        # scale guarantee (a developer rule, so not published).
        tiers="D",
        status=STATUS_CONVENTION,
        consumers=(_UI,),
        tests=("tests/test_plots.py",),
    ),
    Computation(
        id="disp.animation_timing",
        name="Replay timing",
        category=CATEGORY_DISPLAY,
        summary="How recorded time maps to playback time.",
        formula=(
            "Frames sit on a uniform reading-time grid over `fix.rebased_onsets`; "
            "the frame at reading time t is on screen once t / playback speed of "
            "wall time has passed, so a replay lasts reading span / speed. The "
            "player keeps that clock itself, skipping frames a display is too "
            "slow to show, and a GIF/MP4 lasts the same. A multipart replay "
            "changes screen at the boundary and draws no connector across "
            "canvases."
        ),
        code="scanpath_studio/figures/plots.py:make_scanpath_animation",
        unit="ms (recorded) → ms (playback)",
        precedence=(
            "Plotly's own frame queue is never the clock: it rounds every frame "
            "up to whole display ticks and the error accumulates. "
            "Without the player (`fig.show()`) the figure falls back to it."
        ),
        tiers="C, D",
        status=STATUS_CONVENTION,
        consumers=(_UI, _API, _CLI, _EXPORT),
        tests=("tests/test_replay_player.py", "tests/test_animation_export.py"),
    ),
    Computation(
        id="disp.illustration",
        name="Illustration disclosure",
        category=CATEGORY_DISPLAY,
        summary="When a figure stops being a faithful record.",
        formula=(
            "Views that no longer show the data as recorded — snapped "
            "fixations, arced saccades, hidden or windowed fixations, a replay "
            "not at real time, an authored scanpath — are labeled *Illustration*."
        ),
        code="scanpath_studio/analysis/illustration.py:illustration_reasons",
        tiers="C, D",
        status=STATUS_VERIFIED,
        consumers=(_UI, _API, _CLI, _EXPORT),
        tests=("tests/test_illustration.py", "tests/test_disclosure.py"),
    ),
)

#: Entries the default build does not compute: they need
#: ``SCANPATH_EXPERIMENTAL=1`` (`constants.computed_measures_enabled`,
#: `preprocessing_enabled`, `drift_correction_enabled`, `similarity_enabled`).
#: The page marks them, so it does not present experimental work as shipped.
EXPERIMENTAL_IDS = frozenset(
    {
        "measure.ffd",
        "measure.fprt",
        "measure.rpd",
        "measure.tfd",
        "measure.nfix",
        "measure.skip",
        "measure.regressions",
        "measure.landing_position",
        "measure.landing_distance",
        "measure.second_pass",
        "measure.single_fix",
        "measure.reg_in_count",
        "pre.merge_short",
        "pre.exclude_short",
        "pre.blink_adjacent",
        "pre.cleaning_report",
        "pre.sentence_measures",
        "pre.saccade_table",
        "pre.character_grid",
        "pre.sensitivity",
        "align.algorithms",
        "agg.reader_summary",
        "agg.trial_summary",
        "agg.landing_curve",
        "sim.nld",
        "sim.aoi_sequence",
        "sim.windowed",
    }
)

_TRACKER_ID = r"#?[A-Z]{2,5}-\d+"
_TRACKER_PATTERNS = (
    # "(ABC-25)", "(#ABC-21)", "(ABC-11/12)", "(ABC-61..66)", "(see ABC-8)"
    re.compile(
        rf"\s*\((?:see |cf\. )?{_TRACKER_ID}"
        rf"(?:\s*(?:[,/]|\.\.|and|&)\s*(?:{_TRACKER_ID}|\d+))*\)"
    ),
    # "only with SCANPATH_EXPERIMENTAL=1 — ABC-22)", "blanked, ABC-63)"
    re.compile(rf"\s*[—–,-]\s*{_TRACKER_ID}(?=\))"),
    # a sentence opening "#ABC-27: " or "#ABC-27 — "
    re.compile(rf"(?:^|(?<=\. )){_TRACKER_ID}(?::| —)\s+"),
)


def _public(text: str) -> str:
    """The register's text as the published page shows it: tracker ids are
    for the code and its history, not for a reader of the docs."""
    *inline, opening = _TRACKER_PATTERNS
    for pattern in inline:
        text = pattern.sub("", text)
    # Only a sentence whose opening id was dropped gets a capital again —
    # column names (`trial_id`) and formulas (`x .. x + width`) keep their case.
    text = opening.sub("\0", text)
    return re.sub("\0([a-z]?)", lambda m: m.group(1).upper(), text)


def _experimental_note(entry: Computation) -> list[str]:
    if entry.id not in EXPERIMENTAL_IDS:
        return []
    if entry.category == CATEGORY_MEASURE:
        body = (
            "Scanpath Studio does not compute this by default. A value your "
            "dataset brings is shown as given, defined by the software that "
            "exported it."
        )
    else:
        body = "Off by default; `SCANPATH_EXPERIMENTAL=1` turns it on."
    return ['!!! warning "Experimental"', "", f"    {body}", ""]


def entries_in(category: str) -> tuple[Computation, ...]:
    """Every register entry in one category, in declaration order."""
    return tuple(entry for entry in REGISTER if entry.category == category)


def measure_entry(column: str) -> Computation | None:
    """The reading-measure or fixation entry that defines ``column`` — the one
    whose ``output`` names it — or ``None`` for a value the register does not
    derive (a fixation's recorded duration). Lets the app quote the register's
    own summary and unit beside a measure instead of keeping a second copy."""
    for entry in REGISTER:
        if not entry.id.startswith(("measure.", "fix.")):
            continue
        if column in (part.strip() for part in entry.output.split(",")):
            return entry
    return None


def measure_description(column: str) -> str:
    """The short definition shown beside a measure in Corpus Analysis."""
    # The register describes both regression flags in one entry. A picker
    # shows one at a time, so describe the selected direction.
    if column == "regression_in_flag":
        return "A word counts when the reader moves back to it from a later word."
    if column == "regression_out_flag":
        return "A word counts when the reader moves back from it to an earlier word during the first pass."
    entry = measure_entry(column)
    if entry is None:
        return (
            "Duration of one fixation."
            if column == "duration_ms"
            else "As recorded in the data."
        )
    return _public(entry.summary)


def anchor(entry_id: str) -> str:
    """The page anchor of one entry — its id, so a link to ``measure.ffd``
    survives any rewording of the entry's name (``#measure-ffd``)."""
    return entry_id.replace(".", "-").replace("_", "-")


def to_markdown() -> str:
    """Render the register as its Markdown methodology page.

    Generated rather than hand-maintained so the documentation cannot drift
    from the catalogue the integrity tests check.
    """
    lines: list[str] = [
        "<!-- Generated by `python -m scanpath_studio.analysis.computations`. Do not edit. -->",
        "",
        "# Computations & methodology",
        "",
        f"Register version **{REGISTER_VERSION}** · "
        f"{len(REGISTER)} entries across {len(CATEGORIES)} categories.",
        "",
        "Every operation that derives or semantically changes a value you can "
        "see, export, or fetch through the API is listed here with its formula, "
        "its units, and how far it has actually been verified. Pure layout and "
        "byte-preserving file I/O are out of scope; filtering, precedence and "
        "assignment are in, because they change *which observations* a result "
        "stands for.",
        "",
        "## How to read the status column",
        "",
        "| Status | Means |",
        "| --- | --- |",
        "| **Verified** | A hand-calculated oracle or exact invariant exists and passes. |",
        "| **Partially verified** | Tested, but without an independent reference implementation. |",
        "| **Unverified** | Exercised by tests only for execution, not for meaning. |",
        "| **Intentional convention** | A choice that can only be documented, not proved. |",
        "",
        "Verification tiers: **A** hand-calculated synthetic oracle · **B** "
        "independent reference implementation · **C** property/invariant tests · "
        "**D** cross-surface parity (UI, API, CLI, export agree).",
        "",
        '!!! note "Tier B is largely absent, on purpose"',
        "",
        "    Comparing against an independent implementation "
        "[is planned](https://github.com/lacclab/scanpath-studio/issues/130). "
        "Scientific measures therefore read *Partially verified* even where "
        "their hand oracle is exact.",
        "",
        "Entries marked *experimental* are off by default "
        "(`SCANPATH_EXPERIMENTAL=1` turns them on). They are listed so that "
        "their definitions are on record.",
        "",
    ]
    for category in CATEGORIES:
        entries = entries_in(category)
        if not entries:
            continue
        lines += [f"## {category}", ""]
        for entry in entries:
            lines += [
                f"### `{entry.id}` — {entry.name} {{ #{anchor(entry.id)} }}",
                "",
                *_experimental_note(entry),
                _public(entry.summary),
                "",
            ]
            # An experimental entry keeps its heading and summary, which the
            # app's "Definition" links land on, and nothing a reader would have
            # to check against a build that does not compute it.
            if entry.id in EXPERIMENTAL_IDS:
                continue
            lines += [f"**Formula.** {_public(entry.formula)}", ""]
            # What a reader of the figures needs; where the code and its tests
            # are is the register's own business (`computations.py`).
            rows = [
                ("Output", _public(entry.output)),
                ("Unit", entry.unit),
                ("Grouping / ordering", _public(entry.grouping)),
                ("Missing & edge cases", _public(entry.missing)),
                ("Precedence & caveats", _public(entry.precedence)),
                ("Reference", _public(entry.reference)),
                ("Verification", f"tier {entry.tiers} — **{entry.status}**"),
            ]
            lines += ["| | |", "| --- | --- |"]
            for label, value in rows:
                if value:
                    lines.append(f"| **{label}** | {value} |")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main() -> None:  # pragma: no cover - thin CLI wrapper
    """Print the register as Markdown (`python -m scanpath_studio.analysis.computations`)."""
    print(to_markdown(), end="")


if __name__ == "__main__":  # pragma: no cover
    main()
