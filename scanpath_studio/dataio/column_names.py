"""The dataset's own column names, behind the canonical ones.

Normalization (`data.normalize`) rebuilds every table under canonical names —
`duration_ms`, `total_fixation_duration_ms`. A :class:`ColumnNames` is the
record of what each was called in the user's files, one per table of a
dataset: for each canonical column, the source column(s) it was read from and
how (`kind`). Normalization returns it with the table, from the reads that made
each column, so the two cannot disagree. Pure — no Streamlit, no I/O.

The canonical names stay the internal contract and every wire format's values;
this map is what a person is shown, what an export writes and what the API
accepts.
"""

from __future__ import annotations

import json
import re
from collections.abc import Container, Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, cast, overload

from ..shared.constants import SAMPLE_INDEX, WORD_KEY
from .data_fields import (
    BROUGHT_MEASURES,
    READING_MEASURE_COLUMNS,
    ROW_WORD_ORDER,
    SETTING_KEYS,
    TOTAL_SKIP,
    TableKind,
    unit_key,
)

if TYPE_CHECKING:
    import pandas as pd


def split_field_list(value: str) -> list[str]:
    """Column names in a comma-separated CLI argument or share link."""
    return [name.strip() for name in value.split(",") if name.strip()]


def json_field_list(value: str) -> list[str]:
    """An ordered JSON array of exact column names, including an empty selection."""
    fields = json.loads(value)
    if not isinstance(fields, list) or not all(
        isinstance(name, str) for name in fields
    ):
        raise ValueError("Expected a JSON array of column names.")
    return cast("list[str]", fields)


def encode_field_list(fields: Iterable[str]) -> tuple[str, bool]:
    """The shortest lossless CLI or URL form and whether it uses JSON."""
    names = list(fields)
    joined = ",".join(names)
    if joined and split_field_list(joined) == names:
        return joined, False
    return json.dumps(names, ensure_ascii=False, separators=(",", ":")), True


#: How a canonical column came to be.
MAPPED = "mapped"  # read from one source column, unchanged
COMPOSITE = "composite"  # several source columns joined (a composite id)
CONVERTED = "converted"  # read, then changed (a unit, edges → a box width)
GENERATED = "generated"  # the data had none, so the app made a stand-in
COMPUTED = "computed"  # derived by the app (measures, runs, angles …)
YOURS = "yours"  # carried through under its own name
KINDS = (MAPPED, COMPOSITE, CONVERTED, GENERATED, COMPUTED, YOURS)

#: Columns the app derives (measures.py, preprocessing.py, alignment.py,
#: data.normalize) when the data did not bring them. A column the dataset
#: *did* bring under one of these names is the user's: its map entry wins.
COMPUTED_COLUMNS: frozenset[str] = frozenset(
    {
        # data.normalize / harmonize_frames
        "order_in_trial",
        "order_in_screen",
        "right_to_left",
        # measures.compute_per_word_measures
        *READING_MEASURE_COLUMNS,
        TOTAL_SKIP,
        "gaze_duration_ms",
        "first_fix_x",
        "first_fix_y",
        # measures.enrich_fixations / materialize_runs
        "saccade_amplitude",
        "saccade_amplitude_source",
        "angle_incoming",
        "angle_outgoing",
        "progression",
        "is_regression",
        "run",
        "linerun",
        "word_runid",
        "word_run",
        "word_run_fix",
        "nrun",
        "reread",
        # preprocessing.preprocess_fixations / merge_short_fixations
        "excluded",
        "excluded_reason",
        "blink_before",
        "blink_after",
        "original_duration_ms",
        # alignment.correct
        "y_original",
        "y_correction",
        "alignment_agreement",
    }
)

#: What marks a column the app made, wherever a column is named on screen.
#: Text, not an icon: option labels cannot carry a Material icon, and literal
#: emoji are kept out of chrome (`tests/test_icons.py`).
COMPUTED_SUFFIX = " (computed)"

#: Where the open dataset's map lives in session state (stashed by
#: `uploads.stash_active_mapping`), one payload per table.
ACTIVE_COLUMN_NAMES_KEY = "_active_column_names"

#: Curated labels for columns the app makes. A reading measure's is its full
#: name (`data_fields.Measure.name`) — see `canonical_label`.
_CANONICAL_LABELS: dict[str, str] = {
    "order_in_trial": "Fixation order",
    "order_in_screen": "Fixation order on screen",
    "fixation_id": "Fixation #",
    "timestamp_ms": "Time (ms)",
    SAMPLE_INDEX: "Sample #",
    "participant_id": "Participant",
    "text_id": "Text",
    "combined_screen": "Combined screen",
    "line_idx": "Line",
    "text": "Word",
    "word_id": "Word #",
    WORD_KEY: "Word ID",
    "x": "X",
    "y": "Y",
    "saccade_amplitude": "Saccade amplitude (px)",
    "saccade_amplitude_source": "Saccade amplitude source",
    "angle_incoming": "Incoming angle (°)",
    "angle_outgoing": "Outgoing angle (°)",
    "progression": "Progression",
    "is_regression": "Regression",
    "right_to_left": "Right to left",
    "first_fix_x": "First fixation X",
    "first_fix_y": "First fixation Y",
    "gaze_duration_ms": "Gaze duration (ms)",
    TOTAL_SKIP: "Never fixated",
    "run": "Run",
    "linerun": "Line run",
    "word_runid": "Word run ID",
    "word_run": "Word run",
    "word_run_fix": "Fixation in word run",
    "nrun": "Runs on word",
    "reread": "Reread",
    "excluded": "Excluded",
    "excluded_reason": "Excluded because",
    "is_fixation_adjusted": "Moved to another word by the study",
    "blink_before": "Before a blink",
    "blink_after": "After a blink",
    "blink_around": "Blink around the fixation",
    "original_duration_ms": "Original duration (ms)",
    "y_original": "Y before correction",
    "y_correction": "Y correction",
    "alignment_agreement": "Algorithms agreeing on line",
}


#: A mapped **role** — a field the add-dataset wizard asks for — is
#: named by its role wherever the app names a field (chips, trial filters,
#: figure text), with the dataset's own column in a tooltip
#: (:meth:`ColumnNames.source_tooltip`). The dataset's other columns keep their
#: own names. The mapping screens themselves offer the source columns
#: (:meth:`ColumnNames.label`).
ROLE_LABELS: dict[str, str] = {
    "participant_id": "Participant",
    "trial_id": "Trial",
    "unique_trial_id": "Trial",
    "text_id": "Text",
    "unique_text_id": "Text",
    "screen_id": "Screen",
    "word_id": "Word #",
    WORD_KEY: "Word ID",
    "text": "Word",
    "line_idx": "Line",
    "x": "X",
    "y": "Y",
    "width": "Width",
    "height": "Height",
    "duration_ms": "Duration (ms)",
    "timestamp_ms": "Time (ms)",
    "fixation_id": "Fixation #",
    "screen_fixation_id": "Fixation # on screen",
    "canvas_width": "Screen width",
    "canvas_height": "Screen height",
}

#: One-sentence descriptions of the bundled OneStop demo's own columns,
#: shown as a tooltip beside their (unchanged) names. Only what the repo's docs
#: state (the OneStop corpus' own documentation); a column not listed gets none.
DEMO_COLUMN_NOTES: dict[str, str] = {
    "difficulty_level": "The paragraph's version: Adv (Advanced) or Ele (Elementary).",
    "question_preview": "True when the question was shown before the paragraph "
    "(information seeking).",
    "repeated_reading_trial": "True when the paragraph is read for the second time.",
    "is_correct": "Whether the comprehension question was answered correctly.",
    "selected_answer": "The answer the participant chose.",
    "question": "The comprehension question of the trial.",
    "article_title": "The title of the article the paragraph comes from.",
    "TRIAL_INDEX": "The trial's position in the participant's session.",
    "is_in_aspan": "True for the words that answer the trial's question "
    "(the answer span).",
    "is_in_dspan": "True for the words of the distractor span.",
}

#: A short name for a highlight column in the figure's key.
HIGHLIGHT_NOTES: dict[str, str] = {
    "is_in_aspan": "answer span",
    "is_in_dspan": "distractor span",
    TOTAL_SKIP: "never fixated",
}


#: Canonical columns that can carry a copy of a partner's values — see
#: `ColumnNames.aliases`.
_ALIAS_PAIRS = (("trial_id", "unique_trial_id"), ("text_id", "unique_text_id"))

#: The note a time column read in another unit carries ("FPOGD, in ms"). A
#: figure drops it: its hover writes the unit after the value.
IN_MS = ", in ms"

#: The id columns a derived table (a summary, a saccade table) shares with the
#: dataset's own — the only ones it may carry under the file's names.
IDENTITY_COLUMNS = frozenset(
    {
        "participant_id",
        "trial_id",
        "unique_trial_id",
        "text_id",
        "unique_text_id",
        "screen_id",
        "word_id",
        WORD_KEY,
    }
)


def _text_word_id_entries(entry: SourceName | None, how: str) -> dict[str, Any]:
    """The entries for a Word ID read as text (:meth:`ColumnNames.with_rewrites`),
    from the ``word_id`` entry the schema implied; none unless that names the
    file's column."""
    if entry is None or entry.kind != MAPPED or len(entry.sources) != 1:
        return {}
    return {
        WORD_KEY: SourceName(entry.sources, MAPPED),
        "word_id": SourceName((), GENERATED, entry.display + how),
    }


def canonical_label(column: object) -> str:
    """A readable label for a column the app made (a measure, a run, an angle …)."""
    column = str(column)
    for measure in BROUGHT_MEASURES:
        if measure.column == column:
            return measure.name
    if column in _CANONICAL_LABELS:
        return _CANONICAL_LABELS[column]
    text = column.replace("_", " ").strip()
    return text[:1].upper() + text[1:]


def humanize_column(column: str, *, unit: bool = True) -> str:
    """``total_fixation_duration_ms`` → "Total fixation duration (ms)", and
    ``participant_id`` → "Participant ID".

    ``unit=False`` drops the unit, for a hover row that writes it after the
    value, rather than read "… Duration Ms: 200 ms"."""
    text = str(column)
    if text in _CANONICAL_LABELS:
        # The app's own columns read as the rail names them.
        label = canonical_label(text)
        return label if unit else label.removesuffix(" (ms)")
    in_ms = text.endswith("_ms")
    if in_ms:
        text = text[: -len("_ms")]
    words = text.replace("_", " ").strip()
    title = re.sub(r"\bid\b", "ID", words[:1].upper() + words[1:], flags=re.IGNORECASE)
    return f"{title} (ms)" if in_ms and unit else title


#: How a position read as a fraction of the screen is noted: ``FPOGX`` +
#: this.
FRACTION_NOTE = " (fraction of the screen), in px"


@dataclass(frozen=True)
class SourceName:
    """What one canonical column was read from: its source column(s) and how."""

    sources: tuple[str, ...]
    kind: str = MAPPED
    note: str = ""

    @property
    def display(self) -> str:
        return " + ".join(self.sources)


@dataclass(frozen=True)
class ColumnNames:
    """One table's canonical column → :class:`SourceName` record."""

    entries: Mapping[str, SourceName] = field(default_factory=dict)

    # The precise names written by attach(), including collisions and omitted
    # aliases. Keep a reference alongside the table's descriptors for callers
    # who subsequently lose DataFrame.attrs in a merge. A canonical map has
    # no such record and cannot accidentally rename an input.
    _layout: str | None = field(default=None, repr=False, compare=False, kw_only=True)

    def with_layout(self, frame: object) -> ColumnNames:
        """Keep this API table's reversible header choices outside its attrs."""
        layout = getattr(frame, "attrs", {}).get(ATTRS_KEY)
        return replace(self, _layout=layout) if isinstance(layout, str) else self

    def restore_layout(self, frame: pd.DataFrame) -> pd.DataFrame:
        """Restore a detached table's names without guessing which columns changed."""
        if self._layout is None or ATTRS_KEY in frame.attrs:
            return frame
        record = json.loads(self._layout)
        for header, column in (record.get("renamed") or {}).items():
            if header in frame.columns and column in frame.columns:
                raise ValueError(
                    f"Both {header!r} and {column!r} name {column!r} after merging "
                    "the table. Rename the added column before plotting."
                )
        restored = frame.copy(deep=False)
        restored.attrs[ATTRS_KEY] = self._layout
        return restored

    def source(self, column: object) -> SourceName | None:
        return self.entries.get(str(column))

    def kind_of(self, column: object) -> str:
        entry = self.source(column)
        if entry is not None:
            return entry.kind
        return COMPUTED if str(column) in COMPUTED_COLUMNS else YOURS

    def display(self, column: object) -> str:
        """The name to show for ``column`` — the user's when there is one."""
        entry = self.source(column)
        return entry.display if entry is not None and entry.sources else str(column)

    def to_canonical(self, name: object) -> str:
        """The canonical column a user's ``name`` stands for (else ``name``)."""
        name = str(name)
        for column, entry in self.entries.items():
            if entry.sources == (name,) and entry.kind in (MAPPED, CONVERTED):
                return column
        return name

    def through(self, earlier: ColumnNames) -> ColumnNames:
        """This map with each source renamed by ``earlier``.

        ✏️ Edit dataset maps fields onto the stored frame's *canonical* columns,
        so a map built from that edit names canonical columns as its sources;
        read through the dataset's earlier map they are the user's names again.
        A source that was generated or converted stays so. Columns this map does
        not rebuild keep their earlier record.
        """
        out: dict[str, SourceName] = {}
        for column, entry in self.entries.items():
            sources: list[str] = []
            kind, note = entry.kind, entry.note
            for source in entry.sources:
                prior = earlier.entries.get(source)
                if prior is None:
                    sources.append(source)
                    continue
                sources.extend(prior.sources)
                if kind == MAPPED and prior.kind != MAPPED:
                    kind, note = prior.kind, prior.note
            out[column] = SourceName(tuple(sources), kind, note)
        for column, entry in earlier.entries.items():
            out.setdefault(column, entry)
        return ColumnNames(out)

    def label(self, column: object) -> str:
        """What a person is shown for ``column``.

        The user's own name when the column was read from their files; a
        curated label marked :data:`COMPUTED_SUFFIX` when the app made it; else
        the column's own name.
        """
        entry = self.source(column)
        kind = self.kind_of(column)
        if (
            entry is not None
            and entry.sources
            and kind in (MAPPED, COMPOSITE, CONVERTED)
        ):
            # A converted column says what it holds now: a box width is the
            # difference of two edges, not their sum, and a duration read in
            # seconds is in ms.
            if kind == CONVERTED and entry.note:
                return entry.note
            return entry.display
        if kind == GENERATED and str(column) == "timestamp_ms":
            # No onset in the data — the stand-in is the order, not ms.
            return "Fixation order" + COMPUTED_SUFFIX
        if kind in (COMPUTED, GENERATED):
            return canonical_label(column) + COMPUTED_SUFFIX
        return str(column)

    def field_label(self, column: object) -> str:
        """What ``column`` is called where the app names a *field* — a chip, a
        trial filter, a picker on the rail.

        A role the dataset mapped (:data:`ROLE_LABELS`) is named by its role,
        not by the source column; everything else as :meth:`label`.
        """
        column = str(column)
        if column in ROLE_LABELS and self.kind_of(column) not in (
            COMPUTED,
            GENERATED,
        ):
            return ROLE_LABELS[column]
        return self.label(column)

    def source_tooltip(self, column: object) -> str:
        """``"from RECORDING_SESSION_LABEL"`` for a role :meth:`field_label`
        names by its role, else ``""``."""
        column = str(column)
        entry = self.source(column)
        if column not in ROLE_LABELS or entry is None or not entry.sources:
            return ""
        if entry.kind == CONVERTED and entry.note:
            return f"from {entry.note}"
        if entry.kind not in (MAPPED, COMPOSITE):
            return ""
        return f"from {entry.display}"

    def figure_labels(self, columns: Iterable[str]) -> dict[str, str]:
        """``{column: label}`` for a figure's text (`FigureSettings.column_labels`).

        Every column the dataset brought, under its own name, except a mapped
        role (:data:`ROLE_LABELS`); those and the columns the app made are left
        out, so a figure keeps its short labels for them
        ("Fixation #", "FFD") rather than writing "(computed)" into a hover.
        Bookkeeping columns (`data.INTERNAL_COLUMNS`) are no figure's text. A
        column converted from one source (a duration read in seconds) is named
        by that source: the figure writes its unit after the value, and the
        note's "…, in ms" would say it twice.
        """
        from .data import INTERNAL_COLUMNS

        out: dict[str, str] = {}
        for column in columns:
            # A role is the figure's own plain word ("Duration", "Word #"),
            # not the source column.
            if (
                column in INTERNAL_COLUMNS
                or str(column) in ROLE_LABELS
                or self.kind_of(column) in (COMPUTED, GENERATED)
            ):
                continue
            entry = self.source(column)
            unit_conversion = (
                entry is not None
                and entry.kind == CONVERTED
                and entry.note.endswith(IN_MS)
            )
            out[str(column)] = (
                entry.note.removesuffix(IN_MS)
                if unit_conversion
                else self.label(column)
            )
        return out

    def merged(self, other: ColumnNames) -> ColumnNames:
        """Both tables' entries, this map's winning where both name a column."""
        return ColumnNames({**dict(other.entries), **dict(self.entries)})

    def option_labels(
        self,
        options: Iterable[Any],
        extra: Mapping[str, Any] | None = None,
        *,
        roles: bool = False,
    ) -> dict[str, str]:
        """``{option: label}`` for a picker; ``extra`` labels synthetic options
        (``"(uniform)"``, ``"line"``). A label two options share gets the
        internal name added, so a picker never shows two identical rows.
        ``roles=True`` names a mapped role by its role (:meth:`field_label`) —
        for the rail's pickers, not the mapping screens."""
        extra = dict(extra or {})
        name = self.field_label if roles else self.label
        labels = {o: extra.get(o) or name(o) for o in options}
        counts: dict[str, int] = {}
        for value in labels.values():
            counts[value] = counts.get(value, 0) + 1
        return {
            o: f"{label} · {o}" if counts[label] > 1 and label != str(o) else label
            for o, label in labels.items()
        }

    def sort_options(
        self, options: Iterable[Any], first: Container[Any] = ()
    ) -> list[Any]:
        """The user's columns first, the app's last; ``first`` stays in front.

        Stable within each group, so a curated order survives."""
        options = list(options)
        head = [o for o in options if o in first]
        rest = [o for o in options if o not in first]
        made = (COMPUTED, GENERATED)
        return (
            head
            + [o for o in rest if self.kind_of(o) not in made]
            + [o for o in rest if self.kind_of(o) in made]
        )

    def aliases(self, columns: Iterable[str]) -> set[str]:
        """Columns in ``columns`` that only repeat a partner from the same source.

        `unique_trial_id` mirrors `trial_id` and `unique_text_id`
        usually mirrors `text_id`; when both of a pair were read from one column
        of the user's file, a table needs to show it once.
        """
        present = {str(c) for c in columns}
        hidden: set[str] = set()
        for main, alias in _ALIAS_PAIRS:
            first, second = self.source(main), self.source(alias)
            if (
                main in present
                and alias in present
                and first is not None
                and second is not None
                and first.sources
                and first.sources == second.sources
            ):
                hidden.add(alias)
        return hidden

    def with_rewrites(self, table: str, rewrites: Iterable[Any]) -> ColumnNames:
        """This map with every column the load rewrote (``data.Rewrite``s for
        ``table``) marked converted: a padded id, a shifted word id, positions
        filled from word boxes are no longer what the file held under its name,
        so the column is labelled "<source><how>" and exported under its
        internal name.

        A rewrite of :data:`~scanpath_studio.shared.constants.WORD_KEY` is a Word ID
        read as text: the text is the file's column, so ``word_key`` takes
        the Word ID's source name, and ``word_id`` — the number the app gave
        each text id — becomes generated, "<source><how>" its note."""
        changed = dict(self.entries)
        for rewritten_table, column, how in rewrites or ():
            if rewritten_table == table and column == WORD_KEY:
                changed.update(_text_word_id_entries(changed.get("word_id"), how))
                continue
            entry = changed.get(column)
            if rewritten_table != table or entry is None or entry.kind != MAPPED:
                continue
            note = " + ".join(entry.sources) + how
            changed[column] = SourceName(entry.sources, CONVERTED, note)
        return ColumnNames(changed)

    def identity(self) -> ColumnNames:
        """This map's id columns only (:data:`IDENTITY_COLUMNS`).

        For a table the app derives — a summary, a saccade table, a character
        grid — whose other columns reuse a canonical name (`n_fixations`,
        `duration_ms`, `x`) for a value of their own: only its ids are the
        file's."""
        return self.restricted_to(IDENTITY_COLUMNS)

    def redundant_aliases(self, frame: pd.DataFrame) -> set[str]:
        """:meth:`aliases` that really repeat their partner in ``frame``.

        The map says both came from one column; the values decide, since a
        padded or suffixed id can part from its copy."""
        partners = {alias: main for main, alias in _ALIAS_PAIRS}
        return {
            alias
            for alias in self.aliases(frame.columns)
            if frame[alias].equals(frame[partners[alias]])
        }

    def export_headers(self, columns: Iterable[str]) -> dict[str, str]:
        """``{column: header}`` for a table written out.

        A column read from one column of the user's file is written under that
        column's name. One built from several (a composite trial id), converted
        (a box width from two edges, a duration read in seconds) or made by the
        app keeps its canonical name — its values are not what the file held
        under any one name — and the bundle's `columns.json` and README say
        where it came from. A header that would repeat another column's name
        keeps the canonical one. Columns not renamed are left out.
        """
        names = [str(c) for c in columns]
        taken = set(names)
        out: dict[str, str] = {}
        for column in names:
            entry = self.source(column)
            if entry is None or entry.kind != MAPPED or len(entry.sources) != 1:
                continue
            header = entry.sources[0]
            if header == column or header in taken:
                continue
            taken.add(header)
            out[column] = header
        return out

    def provenance(self, column: object) -> str:
        """Where ``column`` came from, in a sentence fragment (the README's)."""
        entry = self.source(column)
        kind = self.kind_of(column)
        sources = ", ".join(f"`{s}`" for s in entry.sources) if entry else ""
        note = entry.note if entry else ""
        if kind == MAPPED and sources:
            return f"your column {sources}"
        if kind == COMPOSITE:
            return f"joined from your columns {sources}"
        if kind == CONVERTED:
            return f"converted from your {sources}" + (f" ({note})" if note else "")
        if kind == GENERATED:
            return "made by Scanpath Studio" + (f" ({note})" if note else "")
        if kind == COMPUTED:
            return "computed by Scanpath Studio"
        return "your column, with its original name"

    def restricted_to(self, columns: Iterable[str]) -> ColumnNames:
        """Only the entries for ``columns`` — a frame's actual columns.

        After an edit, :meth:`through` keeps every earlier entry the edit did
        not rebuild, including one for a column the edit removed (a cleared
        reading measure); restricting to the saved frame drops those, so the
        record never names a column the dataset no longer has.
        """
        keep = {str(c) for c in columns}
        return ColumnNames({c: e for c, e in self.entries.items() if c in keep})

    def to_payload(self) -> dict[str, Any]:
        """A JSON-safe form, for a `_datasets` entry and the recovery cache."""
        return {
            column: {"sources": list(e.sources), "kind": e.kind, "note": e.note}
            for column, e in self.entries.items()
        }

    @property
    def scaled_from_fractions(self) -> bool:
        """Whether the X position was read as a fraction of the screen and
        scaled to pixels (`data.screen_fractions`)."""
        entry = self.entries.get("x")
        return entry is not None and entry.note.endswith(FRACTION_NOTE)

    @classmethod
    def from_payload(cls, payload: object) -> ColumnNames:
        """The inverse of :meth:`to_payload`; anything malformed reads as empty."""
        if not isinstance(payload, Mapping):
            return EMPTY
        entries: dict[str, SourceName] = {}
        for column, raw in payload.items():
            if not isinstance(raw, Mapping):
                return EMPTY
            kind = raw.get("kind", MAPPED)
            sources = raw.get("sources") or ()
            if kind not in KINDS or not isinstance(sources, Iterable):
                return EMPTY
            entries[str(column)] = SourceName(
                tuple(str(s) for s in sources), kind, str(raw.get("note") or "")
            )
        return cls(entries)


EMPTY = ColumnNames({})


def active(session: Mapping[Any, Any], table: str) -> ColumnNames:
    """The open dataset's map for ``table``, read from a session mapping.

    Takes the session as an argument so this module stays free of Streamlit;
    callers pass ``st.session_state``.
    """
    stash = session.get(ACTIVE_COLUMN_NAMES_KEY) or {}
    return ColumnNames.from_payload(stash.get(table))


def active_all(session: Mapping[Any, Any]) -> ColumnNames:
    """The open dataset's map over all its tables, for a label any table can own.

    The fixations table's entries win, then the words table's (word-level
    fields such as surprisal are carried onto fixations), then raw gaze's.
    """
    return across_tables({table: active(session, table) for table in _TABLES})


def table_figure_labels(
    maps: Mapping[str, ColumnNames], columns: Mapping[str, Iterable[str]]
) -> dict[str, str]:
    """`FigureSettings.column_labels` for a figure drawn from several tables.

    One flat map cannot hold two names for one column — ``word_id`` is the AOI
    table's ``IA_ID`` and the fixation table's interest-area column — so the
    merged map's labels (fixations' winning) sit under the plain keys and a
    word column the words table names differently also under
    ``"words:<column>"``, which a word hover reads first (`plots._table_label`).
    Only the tables the figure is drawn from are consulted, so a words-only
    figure is labelled by the words table alone.
    """
    columns = {table: list(cols) for table, cols in columns.items()}
    drawn = {table: names for table, names in maps.items() if table in columns}
    out = across_tables(drawn).figure_labels(
        [column for cols in columns.values() for column in cols]
    )
    for table in (TableKind.WORDS, TableKind.RAW_GAZE):
        if table not in drawn:
            continue
        for column, label in drawn[table].figure_labels(columns[table]).items():
            if out.get(column) != label:
                out[f"{table}:{column}"] = label
    # A role normally reads simply "X" or "Y". When a fixation and a
    # sample come from differently named coordinates, the hover identifies
    # each source while preserving the plain role for axes and controls.
    for coordinate in ("x", "y"):
        headers = {
            table: source.sources[0]
            for table in (TableKind.FIXATIONS, TableKind.RAW_GAZE)
            if table in drawn
            and coordinate in columns[table]
            and (source := drawn[table].source(coordinate)) is not None
            and source.kind == MAPPED
            and len(source.sources) == 1
        }
        if len(set(headers.values())) > 1:
            for table, header in headers.items():
                if header.casefold() != coordinate:
                    out[f"{table}:{coordinate}"] = (
                        f"{ROLE_LABELS[coordinate]} ({header})"
                    )
    return out


def active_figure_labels(
    session: Mapping[Any, Any], **columns: Iterable[str]
) -> dict[str, str]:
    """:func:`table_figure_labels` for the open dataset — ``columns`` keyed by
    table (``words=…``, ``fixations=…``)."""
    return table_figure_labels(
        {table: active(session, table) for table in _TABLES}, columns
    )


#: The tables a dataset's map covers, in the order their entries win.
_TABLES = (TableKind.FIXATIONS, TableKind.WORDS, TableKind.RAW_GAZE)


def across_tables(maps: Mapping[str, ColumnNames]) -> ColumnNames:
    """One map from a dataset's per-table maps (fixations', then words', then
    raw gaze's entries win) — what :func:`active_all` reads from the session,
    for a dataset held elsewhere (Compare's B, `SecondaryDataset.column_names`)."""
    out = EMPTY
    for table in _TABLES:
        if table in maps:
            out = out.merged(maps[table])
    return out


# --- What a written table calls its columns ----------------------------------

#: The `columns.json` format a bundle writes beside its tables.
COLUMNS_FILE_SCHEMA = 1


def _written_plan(
    frame: pd.DataFrame, names: ColumnNames
) -> tuple[set[str], dict[str, str]]:
    """``(left out, renamed)`` for writing ``frame``: the `unique_*` aliases that
    only repeat their partner, and each remaining column's header."""
    hidden = names.redundant_aliases(frame)
    kept = [c for c in frame.columns if c not in hidden]
    return hidden, names.export_headers(kept)


def as_written(
    frame: pd.DataFrame, names: ColumnNames | None, hidden: set[str] | None = None
) -> pd.DataFrame:
    """``frame`` as a bundle writes it: each column the user's file named under
    that name (`ColumnNames.export_headers`), and a `unique_*` alias that only
    repeats its partner left out. The same object when nothing changes.

    ``hidden`` is the aliases to leave out, decided once for the whole table
    (:meth:`ColumnNames.redundant_aliases`) so every per-trial file of it has
    the same columns; without it, ``frame`` decides."""
    if names is None or not names.entries:
        return frame
    if hidden is None:
        hidden, headers = _written_plan(frame, names)
    else:
        hidden = {c for c in hidden if c in frame.columns}
        headers = names.export_headers([c for c in frame.columns if c not in hidden])
    if hidden:
        frame = frame.drop(columns=sorted(hidden))
    return frame.rename(columns=headers) if headers else frame


def written_columns(
    frame: pd.DataFrame, names: ColumnNames | None
) -> list[dict[str, Any]]:
    """What :func:`as_written` makes of ``frame``'s mapped columns, one row each:
    the header written, the internal (canonical) name, its kind, its sources and
    note. Columns the map does not record are written under their own names and
    are not listed."""
    if names is None or not names.entries:
        return []
    hidden, headers = _written_plan(frame, names)
    rows = []
    for column in frame.columns:
        entry = names.source(column)
        if column in hidden or entry is None:
            continue
        rows.append(
            {
                "column": headers.get(column, column),
                "canonical": column,
                "kind": entry.kind,
                "sources": list(entry.sources),
                "note": entry.note,
            }
        )
    return rows


def columns_manifest(tables: Mapping[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """The `columns.json` a bundle carries: ``{table: written_columns(…)}``, so a
    script can map every file back to the internal names."""
    return {
        "schema": COLUMNS_FILE_SCHEMA,
        "tables": {table: rows for table, rows in tables.items() if rows},
    }


def dictionary_lines(
    tables: Mapping[str, list[dict[str, Any]]], names: Mapping[str, ColumnNames]
) -> list[str]:
    """The README's data dictionary: for each table's :func:`written_columns`,
    the header written and where it came from, in markdown."""
    titles = {
        "fixations": "Fixations",
        "words": "Words (interest areas)",
        "raw_gaze": "Raw gaze",
    }
    lines: list[str] = []
    for table, rows in tables.items():
        if not rows:
            continue
        lines += ["", f"### {titles.get(table, table)}"]
        for row in rows:
            written, column = row["column"], row["canonical"]
            internal = "" if written == column else f" (internally `{column}`)"
            lines.append(f"- `{written}`{internal}: {names[table].provenance(column)}")
    return lines


def _traced_columns(value: object, names: ColumnNames) -> tuple[list[str], bool, bool]:
    """``(columns, made, traced)`` for one schema field's stored column(s).

    ``columns`` are the source columns they were read from; ``made`` says one
    was made by the app, ``traced`` that one is converted from several sources
    (right − left), which only the edges can say."""
    from .data import trial_mapping_columns

    columns: list[str] = []
    made = traced = False
    for column in trial_mapping_columns(value):
        entry = names.source(column)
        if entry is None:
            columns.append(str(column))
        elif entry.kind in (GENERATED, COMPUTED) or not entry.sources:
            made = True
        elif entry.kind == CONVERTED and len(entry.sources) != 1:
            traced = True  # right − left: only the edges say it
        else:
            columns.extend(entry.sources)
    return columns, made, traced


def _restate_edges(
    out: dict[str, Any],
    unresolved: list[str],
    schema: Mapping[str, Any],
    names: ColumnNames,
) -> list[str]:
    """Restate, in ``out``, a box read from edges as those edges.

    Such a box is stored as x/y/width/height, its width and height computed as
    right − left. Returns ``unresolved`` without width and height once they
    are restated."""
    width, height = (
        names.source(schema.get(side) or "") for side in ("width", "height")
    )
    if not (
        {"width", "height"} <= set(unresolved)
        and width is not None
        and height is not None
        and len(width.sources) == len(height.sources) == 2
        and isinstance(out.get("x"), str)
        and isinstance(out.get("y"), str)
    ):
        return unresolved
    out.update(
        left=out["x"],
        top=out["y"],
        right=width.sources[0],
        bottom=height.sources[0],
        x=None,
        y=None,
        width=None,
        height=None,
    )
    return [k for k in unresolved if k not in ("width", "height")]


def source_schema(
    schema: Mapping[str, Any] | None, names: ColumnNames
) -> tuple[dict[str, Any] | None, tuple[str, ...]]:
    """``schema`` restated in the dataset's own files' column names.

    ✏️ Edit dataset maps fields onto the stored frame's *canonical* columns
    (``{"trial": "trial_id", "x": "x"}``), which say nothing to a script that
    reads the original files. Read through ``names`` — the map from before
    that edit — each becomes the column(s) it was read from, so the result can
    be handed to ``api.load_scanpath_data`` over those files (Share → Code). A
    column the app *made* (a generated stand-in, a computed value) maps to
    nothing, which makes the loader make it again; a box stored as
    ``x/y/width/height`` but read from edges is restated as those edges.

    Returns ``(schema, unresolved)``: the fields that could not be traced back,
    left as they were, for the caller to name.
    """
    from .data import declared_unit_of

    if schema is None:
        return None, ()
    out: dict[str, Any] = {}
    unresolved: list[str] = []
    for key, value in schema.items():
        if key in SETTING_KEYS or (key == "word_order" and value == ROW_WORD_ORDER):
            # A unit, screen size or row-order choice is not an input
            # column. A blank unit leaves a unit restated from its column's
            # source in place.
            if value or key not in out:
                out[key] = value
            continue
        if not value:
            out[key] = value
            continue
        columns, made, traced = _traced_columns(value, names)
        if traced:
            out[key] = value
            unresolved.append(str(key))
        elif made:
            out[key] = None
        elif isinstance(value, str) and len(columns) == 1:
            out[key] = columns[0]
            # A column read in a declared unit is restated with it: its
            # header does not say it.
            unit = declared_unit_of(names.source(value))
            if unit and not schema.get(unit_key(key)):
                out[unit_key(key)] = unit
        else:
            out[key] = columns
    return out, tuple(_restate_edges(out, unresolved, schema, names))


def stored_source_recipe(stored: Mapping[str, Any]) -> dict[str, Any]:
    """A stored dataset's ``source_recipe`` — how a script loads its files.

    Written when the dataset is added (`source_tables.source_recipe`) and kept
    current by ✏️ Edit dataset; read by Share → Code
    (`code_snippet.upload_source`). A stored dataset with no recipe (one saved
    by an older version) gets one read off its stored mapping through its
    column-name map, which is right unless one of its files used a canonical
    column name for a different field.
    """
    recipe = stored.get("source_recipe")
    if isinstance(recipe, Mapping):
        out = dict(recipe)
        # The wizard keeps the committed split/regex lines separately from
        # the mapped column names. Ignore unapplied edits and disabled lines.
        choices = stored.get("wizard_choices") or {}
        derivation = choices.get("filename_derive") or {}
        enabled = (derivation.get("widgets") or {}).get("wizard_filename_split", True)
        if out.get("derived") and enabled and derivation.get("applied"):
            out["derive"] = derivation["applied"]
        return out
    names = stored.get("column_names") or {}
    schemas: dict[str, Any] = {}
    unresolved: dict[str, Any] = {}
    for table, schema in (stored.get("schemas") or {}).items():
        schemas[table], missing = source_schema(
            schema, ColumnNames.from_payload(names.get(table))
        )
        if missing:
            unresolved[table] = list(missing)
    return {"schemas": schemas, "unresolved": unresolved}


def is_multipleye_entry(stored: object) -> bool:
    """Whether a stored dataset was added as a MultiplEYE session set: its
    ``source_recipe`` records the session set (``"multipleye"``), not a
    mapping of the user's files."""
    recipe = stored.get("source_recipe") if isinstance(stored, Mapping) else None
    return isinstance(recipe, Mapping) and isinstance(recipe.get("multipleye"), Mapping)


# --- A frame that carries its own names ---------------------------------------

#: The `DataFrame.attrs` key a frame under the dataset's own names carries its
#: map in (`attach`). pandas 3 keeps `attrs` through filtering, `loc`, `copy`,
#: `assign` and `groupby`, so a script can slice the frame it loaded and hand it
#: back to the API. `merge` and `concat` keep them only when every input carries
#: the same `attrs`: a frame joined with a table of the user's own loses its map,
#: and `caller_frames.require_normalized` says how to get it back.
ATTRS_KEY = "scanpath_studio.columns"


@overload
def attach(
    frame: pd.DataFrame, table: str, names: ColumnNames | None
) -> pd.DataFrame: ...
@overload
def attach(frame: None, table: str, names: ColumnNames | None) -> None: ...
def attach(
    frame: pd.DataFrame | None, table: str, names: ColumnNames | None
) -> pd.DataFrame | None:
    """``frame`` under the dataset's own names (:func:`as_written`), carrying
    its map in ``attrs`` so :func:`to_canonical_frame` can undo it. A frame
    with no names to apply comes back as it was."""
    if frame is None or names is None or not names.entries:
        return frame
    hidden, headers = _written_plan(frame, names)
    partners = {alias: main for main, alias in _ALIAS_PAIRS}
    out = as_written(frame, names, hidden)
    # One JSON string, not a nested dict: pandas deep-copies `attrs` on every
    # operation, and walking a dict of dicts makes a script's per-trial loop
    # over a corpus 2-3x slower; a string is copied for nothing.
    record = {
        "table": table,
        "names": names.to_payload(),
        "renamed": {header: column for column, header in headers.items()},
        "aliases": {alias: partners[alias] for alias in hidden},
    }
    out.attrs = {**frame.attrs, ATTRS_KEY: json.dumps(record)}
    return out


def _record(frame: object) -> dict[str, Any] | None:
    """The record :func:`attach` left on ``frame``, else ``None``."""
    raw = getattr(frame, "attrs", {}).get(ATTRS_KEY)
    if not isinstance(raw, str):
        return None
    try:
        record = json.loads(raw)
    except ValueError:
        return None
    return record if isinstance(record, dict) else None


def frame_names(frame: object) -> tuple[str, ColumnNames] | None:
    """``(table, map)`` a frame under the dataset's own names carries, else
    ``None`` (a canonical frame, or any other table)."""
    record = _record(frame)
    if record is None:
        return None
    return str(record.get("table", "")), ColumnNames.from_payload(record.get("names"))


@overload
def to_canonical_frame(frame: pd.DataFrame) -> pd.DataFrame: ...
@overload
def to_canonical_frame(frame: None) -> None: ...
def to_canonical_frame(frame: pd.DataFrame | None) -> pd.DataFrame | None:
    """A frame :func:`attach` named, back under the canonical names it is
    processed in — the inverse every API function applies on entry. Any other
    frame is returned unchanged."""
    record = _record(frame)
    if frame is None or record is None:
        return frame
    renamed = {
        header: column
        for header, column in (record.get("renamed") or {}).items()
        if header in frame.columns and column not in frame.columns
    }
    out = frame.rename(columns=renamed) if renamed else frame.copy(deep=False)
    for alias, main in (record.get("aliases") or {}).items():
        if alias not in out.columns and main in out.columns:
            out[alias] = out[main]
    out.attrs = {k: v for k, v in frame.attrs.items() if k != ATTRS_KEY}
    return out
