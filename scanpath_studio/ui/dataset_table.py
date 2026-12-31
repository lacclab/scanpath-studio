"""The row model behind 📂 Available datasets.

Pure — no Streamlit, no pandas — so what a row *says* can be tested without
booting the app. `app.render_dataset_table` builds one :class:`DatasetRow` per
dataset and draws it; everything that decides a cell's text lives here:

- **Counts or a reason.** A count is shown as a grouped integer (``2,400,788``)
  and only when something was actually counted or published. A missing count is
  never a ``0``, a ``None`` or a ``NaN`` on screen: it names why it is missing
  (:data:`NOT_LOADED`, :data:`NOT_REPORTED`, :data:`NOT_APPLICABLE`), or says
  :data:`UNKNOWN` when the evidence does not say which.
- **Sorting on the numbers, not the text.** :func:`sort_rows` orders by the
  integer value, and a missing value sorts last in either direction, so
  formatting a cell can never turn a numeric sort into a lexical one.
- **A status of its own.** The **Status** column says whether the dataset can
  be opened right now, and how fast — *Loaded*, *Available*, *Not
  downloaded*, *Opens in the desktop app* or *Needs setup*
  (:attr:`DatasetRow.status_label`) — and every row says it the same way,
  whichever dataset is open. Where a row's numbers came from (*loaded* vs
  *published*) is a different question, which the count columns' header
  explains (:data:`COUNTS_EXPLANATION`).
- **One row per corpus.** A corpus published as several datasets (one per
  variant) is one row, which asks for the variant when it is opened
  (:func:`catalogue_entries`, :attr:`DatasetRow.members`).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, cast

from scanpath_studio.shared.constants import DATASET_NAME_MAX_CHARS

#: The dataset table's count fields, in display order — and the only field names
#: a catalogue entry may publish figures under. A typo would otherwise
#: be dropped in silence; `tests/test_dataset_published_counts.py` checks every
#: declaration against this tuple.
DATASET_COUNT_FIELDS: tuple[str, ...] = (
    "Participants",
    "Texts",
    "Trials",
    "Screens",
    "Words",
    "Fixations",
    "Gaze points",
)

#: The four counts the table shows. The other three — Screens, Words and Gaze
#: points — are in the open dataset's Overview, under the table.
TABLE_COUNT_FIELDS: tuple[str, ...] = ("Participants", "Texts", "Trials", "Fixations")

#: The column that says how much space a dataset takes on this computer.
ON_DISK = "On disk"

NOT_LOADED = "Not counted"
NOT_REPORTED = "Not reported"
NOT_APPLICABLE = "Not applicable"
UNKNOWN = "Unknown"

#: Each missing-value label's meaning, for its hover text.
GAP_EXPLANATIONS: Mapping[str, str] = {
    NOT_LOADED: "Not counted yet. This dataset has not been opened, and it "
    "publishes no figures.",
    NOT_REPORTED: "The corpus' published figures don't include this one. Open "
    "the dataset to count it.",
    NOT_APPLICABLE: "This dataset has nothing of this kind to count.",
    UNKNOWN: "The data loaded, but this count could not be worked out from it.",
}

#: Why a loaded dataset can hold no value for a field: the table the count is
#: taken from is absent, which is a property of the dataset, not a gap in the
#: counting. Every other field left blank by a load is :data:`UNKNOWN`.
_NOT_APPLICABLE_WHEN_LOADED: Mapping[str, str] = {
    "Screens": "Every trial is a single screen.",
    "Words": "This dataset has no Words table.",
    "Fixations": "This dataset has no fixation table.",
    "Gaze points": "This dataset has no raw-gaze samples.",
}

#: The **Status** column's values: whether a row's dataset can be opened now,
#: asked of every row alike — never where its counts came from, which says
#: nothing about whether its files are still here. A dataset whose data is here
#: is either already read this session (opens at once) or still to be read
#: (opening reads its files, which takes a while on a large corpus).
LOADED = "Loaded"
AVAILABLE = "Available"
NOT_DOWNLOADED = "Not downloaded"
OPENS_IN_DESKTOP = "Opens in the desktop app"
NEEDS_SETUP = "Needs setup"

#: What each value of the **Status** column means, for its hover text.
STATUS_EXPLANATIONS: Mapping[str, str] = {
    LOADED: "Read this session, so it usually opens quickly.",
    AVAILABLE: "Its files are here. Opening it reads them, which can take a "
    "while for a large dataset.",
    NOT_DOWNLOADED: "Its files are not on this computer yet. Open it, then "
    "click **Download**.",
    OPENS_IN_DESKTOP: "This server can't download it or be pointed at its "
    "files. It opens in the desktop app or a pip install.",
    NEEDS_SETUP: "Its files were not found and it has no download. Open it "
    "and set its **Data directory** to their folder.",
}

#: The statuses that are a state, not a problem: a public dataset not fetched
#: yet. The table draws them in a neutral voice; *Needs setup* (files expected
#: and not found) keeps its warning.
NEUTRAL_STATUSES: frozenset[str] = frozenset({NOT_DOWNLOADED, OPENS_IN_DESKTOP})

#: Where a row's numbers come from, for the count columns' header.
COUNTS_EXPLANATION = (
    "Counted from the dataset's rows once it has been opened. Until then, the "
    "figures the corpus publishes."
)

#: What **On disk** counts, for the column's header.
ON_DISK_EXPLANATION = (
    "The space a dataset takes on this computer: the saved copy of one you "
    "added, or the downloaded files of a public one."
)

#: Kind is ordered by what a row is, not alphabetically, when it is sorted.
KIND_ORDER: tuple[str, ...] = ("Sample", "Hand-drawn", "Private", "Public")

#: Where a corpus row's token starts. A dataset name is the user's text and is
#: never this, so a corpus row's widgets can never share a key with a dataset's.
CORPUS_ROW_PREFIX = "\x00corpus:"

#: The counts a corpus row adds up over its variants: each variant's are its own
#: readings, so their sum is the corpus'. Participants and texts recur across
#: variants and are declared by the corpus itself.
_ADDITIVE_COUNTS: tuple[str, ...] = ("Trials", "Screens", "Words", "Fixations")


def corpus_row_token(family: str) -> str:
    """The token of the library row that stands for corpus ``family``."""
    return f"{CORPUS_ROW_PREFIX}{family}"


@dataclass(frozen=True)
class CatalogueEntry:
    """One public corpus as the Dataset library and the docs list it.

    A corpus published as one dataset is that dataset (``members`` is its own
    token); one published as several, one per variant, is one entry whose
    ``members`` are the variants' tokens and ``variants`` their labels, in the
    registry's order. ``counts`` are what the corpus publishes, by
    :data:`DATASET_COUNT_FIELDS`, and ``screen`` the recording screen in px
    (its variants', when they share one).
    """

    token: str
    name: str
    short: str
    members: tuple[str, ...]
    variants: tuple[str, ...] = ()
    variant_kind: str = ""
    language: str = ""
    counts: Mapping[str, int] = field(default_factory=dict)
    counts_source: str = ""
    download_size: str = ""
    provides: str = ""
    license: str = ""
    link: str = ""
    screen: tuple[int, int] | None = None
    #: The datasets declare different screens, so ``screen`` is ``None``.
    screens_differ: bool = False

    @property
    def variant_labels(self) -> dict[str, str]:
        """Each member's variant label, by token; empty for one dataset."""
        if not self.variants:
            return {}
        return dict(zip(self.members, self.variants, strict=True))


def _screens(specs: Sequence[Mapping[str, Any]]) -> set[tuple[int, int]]:
    """The recording screens ``specs`` declare."""
    monitors = [spec["monitor"] for spec in specs if spec.get("monitor")]
    return {(int(width), int(height)) for width, height in monitors}


def _screen(specs: Sequence[Mapping[str, Any]]) -> tuple[int, int] | None:
    """The recording screen every one of ``specs`` declares, else ``None``."""
    screens = _screens(specs)
    if len(screens) != 1 or not all(spec.get("monitor") for spec in specs):
        return None
    return screens.pop()


def _entry_text(spec: Mapping[str, Any], key: str) -> str:
    return str(spec.get(key) or "")


def _corpus_counts(
    declared: Mapping[str, int], members: Sequence[Mapping[str, Any]]
) -> dict[str, int]:
    """A corpus row's counts: what it declares, plus each additive count summed
    over its variants when every variant publishes it."""
    counts = dict(declared)
    for count_field in _ADDITIVE_COUNTS:
        values = [
            value
            for spec in members
            if isinstance(
                value := (spec.get("published_counts") or {}).get(count_field), int
            )
        ]
        if members and len(values) == len(members):
            counts.setdefault(count_field, sum(values))
    return {f: counts[f] for f in DATASET_COUNT_FIELDS if f in counts}


def catalogue_entries(
    registry: Mapping[str, Mapping[str, Any]],
    families: Mapping[str, Mapping[str, Any]],
) -> list[CatalogueEntry]:
    """The public corpora, one entry each, in the registry's order.

    A registry entry naming a ``family`` is one variant of that corpus: the
    corpus is listed once, where its first variant is, and its ``families``
    entry describes it. Every other entry is a corpus of its own.
    """
    entries: list[CatalogueEntry] = []
    seen: set[str] = set()
    for token, spec in registry.items():
        family = _entry_text(spec, "family")
        if not family or family not in families:
            entries.append(
                CatalogueEntry(
                    token=token,
                    name=token,
                    short=_entry_text(spec, "short") or token,
                    members=(token,),
                    language=_entry_text(spec, "language"),
                    counts=dict(spec.get("published_counts") or {}),
                    counts_source=_entry_text(spec, "published_counts_source"),
                    download_size=_entry_text(spec, "download_size"),
                    provides=_entry_text(spec, "provides"),
                    license=_entry_text(spec, "license"),
                    link=_entry_text(spec, "link"),
                    screen=_screen([spec]),
                )
            )
            continue
        if family in seen:
            continue
        seen.add(family)
        about = families[family]
        members = [t for t, s in registry.items() if s.get("family") == family]
        specs = [registry[t] for t in members]
        entries.append(
            CatalogueEntry(
                token=corpus_row_token(family),
                name=_entry_text(about, "name"),
                short=_entry_text(about, "short") or _entry_text(about, "name"),
                members=tuple(members),
                variants=tuple(
                    _entry_text(s, "variant") or t for t, s in zip(members, specs)
                ),
                variant_kind=_entry_text(about, "variant_kind"),
                language=_entry_text(about, "language"),
                counts=_corpus_counts(about.get("published_counts") or {}, specs),
                counts_source=_entry_text(about, "published_counts_source"),
                download_size=_entry_text(about, "download_size"),
                provides=_entry_text(about, "provides"),
                license=_entry_text(about, "license"),
                link=_entry_text(about, "link"),
                screen=_screen(specs),
                screens_differ=len(_screens(specs)) > 1,
            )
        )
    return entries


def short_name(name: str, limit: int = DATASET_NAME_MAX_CHARS) -> str:
    """``name`` cut to ``limit`` characters, an ellipsis marking the cut.

    For text that names a dataset in passing (a tooltip, a button's help). A
    name stored before the name fields had a limit can be any length.
    """
    name = str(name)
    return name if len(name) <= limit else name[: limit - 1].rstrip() + "…"


def format_count(value: int) -> str:
    """A count with thousands separators — ``2400788`` → ``"2,400,788"``."""
    return f"{int(value):,}"


@dataclass(frozen=True)
class DatasetRow:
    """What one dataset's row of the table shows.

    ``source`` is ``"loaded"`` / ``"published"`` / ``""``, and
    ``counts`` holds only that source's numbers (a row never mixes the two).
    ``measured`` says whether the session ever counted this dataset at all,
    which is what tells *Not counted* from *Unknown* on a row with no numbers.
    ``status`` is whether the dataset can be opened now — blank when it can
    (then ``loaded`` says :data:`LOADED` or :data:`AVAILABLE`), else
    :data:`NOT_DOWNLOADED` / :data:`OPENS_IN_DESKTOP` / :data:`NEEDS_SETUP` —
    deliberately a field of its own: it says what the app can do with the
    dataset right now, which is a different question from where its numbers
    came from.
    ``order`` is the row's place in the unsorted list, so the list returns to
    it and does not move when the open dataset changes.
    ``members`` are the datasets a corpus row stands for, one per variant —
    empty for a row that is one dataset — and ``current`` the one of them
    that is open, ``""`` when none is. ``search_names`` are the other names a
    search finds the row by: a corpus row's variants and their datasets.
    ``citation`` is the paper a public dataset comes from, as cited in a
    sentence, and ``""`` for a dataset with none.
    ``added`` marks a dataset the user added.
    ``disk_bytes`` is what the dataset takes on this computer, ``None`` when
    the app keeps no files of it, and ``folder`` where its download is, ``""``
    for a dataset the app did not download.
    """

    token: str
    name: str
    kind: str = ""
    language: str = ""
    source: str = ""
    counts: Mapping[str, int | None] = field(default_factory=dict)
    exceeds_published: tuple[str, ...] = ()
    active: bool = False
    measured: bool = False
    status: str = ""
    loaded: bool = False
    order: int = 0
    members: tuple[str, ...] = ()
    current: str = ""
    search_names: tuple[str, ...] = ()
    citation: str = ""
    added: bool = False
    disk_bytes: int | None = None
    folder: str = ""

    def value(self, count_field: str) -> int | None:
        value = self.counts.get(count_field)
        return None if value is None else int(value)

    def gap(self, count_field: str) -> str:
        """Why ``count_field`` has no value — ``""`` when it has one."""
        if self.value(count_field) is not None:
            return ""
        if self.source == "loaded":
            if count_field in _NOT_APPLICABLE_WHEN_LOADED:
                return NOT_APPLICABLE
            return UNKNOWN
        if self.source == "published":
            return NOT_REPORTED
        return UNKNOWN if self.measured else NOT_LOADED

    def gap_explanation(self, count_field: str) -> str:
        """The sentence behind :meth:`gap`, specific to the field where it can be."""
        gap = self.gap(count_field)
        if gap == NOT_APPLICABLE:
            return _NOT_APPLICABLE_WHEN_LOADED[count_field]
        return GAP_EXPLANATIONS.get(gap, "")

    def cell(self, count_field: str) -> str:
        """The cell's text: the grouped count, or the reason there is none."""
        value = self.value(count_field)
        return self.gap(count_field) if value is None else format_count(value)

    @property
    def disk_gap_explanation(self) -> str:
        """Why the row has no size on disk."""
        if self.status:
            return STATUS_EXPLANATIONS[self.status]
        if self.added:
            return "Not saved on this computer."
        return "Not measured for this dataset."

    @property
    def status_label(self) -> str:
        """The **Status** cell — :data:`LOADED` / :data:`AVAILABLE` unless a
        missing-files state says otherwise.

        Never derived from :attr:`source`: whether the numbers were
        counted or published says nothing about whether the files are here —
        and counts are remembered across sessions, so neither do they say
        whether this session has read the dataset (``loaded``).
        """
        return self.status or (LOADED if self.loaded else AVAILABLE)


def _text_key(row: DatasetRow, column: str) -> str | int | None:
    if column == "Dataset":
        return row.name.casefold() or None
    if column == "Language":
        return row.language.casefold() or None
    if column == "Status":
        return row.status_label.casefold()
    if column == "Kind":
        return KIND_ORDER.index(row.kind) if row.kind in KIND_ORDER else None
    raise ValueError(f"not a sortable column: {column!r}")


def sort_key(row: DatasetRow, column: str) -> str | int | None:
    """The value ``column`` sorts ``row`` on, or ``None`` for a missing one."""
    if column in DATASET_COUNT_FIELDS:
        return row.value(column)
    if column == ON_DISK:
        return row.disk_bytes
    return _text_key(row, column)


def default_descending(column: str) -> bool:
    """A count or size column sorts largest first; a text column A → Z."""
    return column == ON_DISK or column in DATASET_COUNT_FIELDS


def sort_rows(
    rows: Iterable[DatasetRow], column: str | None, *, descending: bool = False
) -> list[DatasetRow]:
    """``rows`` sorted on ``column``'s value, missing values last either way.

    ``column=None`` is the unsorted list — the order the datasets are offered
    in, which nothing in the table (least of all opening a dataset) changes.
    """
    rows = sorted(rows, key=lambda row: row.order)
    if column is None:
        return rows
    present = [row for row in rows if sort_key(row, column) is not None]
    missing = [row for row in rows if sort_key(row, column) is None]
    present.sort(
        key=lambda row: cast("str | int", sort_key(row, column)), reverse=descending
    )
    return present + missing


def next_sort(current: tuple[str, bool] | None, column: str) -> tuple[str, bool] | None:
    """A header click: default direction → reversed → back to unsorted."""
    first = default_descending(column)
    if current is None or current[0] != column:
        return (column, first)
    if current[1] == first:
        return (column, not first)
    return None


def filter_rows(
    rows: Iterable[DatasetRow],
    *,
    query: str = "",
    kinds: Sequence[str] = (),
) -> list[DatasetRow]:
    """The rows matching a name search and the Kind pick.

    An empty pick means "any", so the filters narrow only once something is
    chosen. The search is a case-insensitive substring of the name, or of one
    of the row's :attr:`DatasetRow.search_names`.
    """
    needle = query.strip().casefold()
    return [
        row
        for row in rows
        if (
            not needle
            or any(needle in name.casefold() for name in (row.name, *row.search_names))
        )
        and (not kinds or row.kind in kinds)
    ]


def row_record(row: DatasetRow) -> dict[str, Any]:
    """``row`` as a flat record — the table's inspection seam for tests.

    Keys follow the columns' names; a count is the integer or ``None`` (the
    *value*, never its formatted cell), and ``Counts`` is the source's badge
    word.
    """
    record = {
        "Kind": row.kind,
        "Dataset": row.name,
        "Language": row.language,
        "Counts": {"loaded": "Loaded", "published": "Published"}.get(row.source, ""),
    }
    for count_field in DATASET_COUNT_FIELDS:
        record[count_field] = row.value(count_field)
    record["Status"] = row.status_label
    record[ON_DISK] = row.disk_bytes
    record["_token"] = row.token
    record["_active"] = row.active
    record["_cells"] = {f: row.cell(f) for f in DATASET_COUNT_FIELDS}
    return record
