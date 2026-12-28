"""The frames a caller hands the API, and the reading a call names.

A frame `api.load_scanpath_data` returned under the dataset's own column
names carries its map: `named_in` reads it canonically, `named_out` puts an
output back under those names, and `call_names` joins the maps of one call.
`require_normalized` refuses a raw table with a message that says what to do.
`resolve_trial` and `select_part` turn a call's participant, trial and screen
into one reading's rows, naming the unknown id and its closest spellings when
there is none. The API, the CLI and the settings-file reader share them.
"""

from __future__ import annotations

import difflib
import warnings
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, TypedDict, Unpack

import pandas as pd

from ..figures import chart_axes
from ..shared.keyword_check import check_keywords
from . import column_names as _cn
from . import data as _data
from .column_names import ColumnNames
from .data_fields import TableName
from .multipart import SCREEN_ID, part_catalog, screen_rows
from .text_files import AUTOMATIC, TextFormat

TableLike = pd.DataFrame | str | Path
TablesLike = TableLike | list["TableLike"]


def as_dataframe(
    table: TablesLike,
    label: str,
    *,
    plan_for: Callable[[Sequence[str]], _data.ReadPlan] | None = None,
    kind: TableName | None = None,
    text_format: TextFormat = AUTOMATIC,
) -> pd.DataFrame:
    """Read paths, archives or normalized caller frames for the API and recipes.

    What a read noticed about its files (rows it skipped, an encoding it had to
    guess) is a ``UserWarning``; the import screen shows the same lines."""
    if isinstance(table, pd.DataFrame):
        # A frame this API returned under the dataset's own names goes back to
        # the internal names it was normalized under, so loading it again
        # round-trips (a converted width sits beside a renamed left edge, which
        # no detection would pair up).
        return _cn.to_canonical_frame(table)
    items = _data.expand_table_inputs(table)
    for item in items:
        if not isinstance(item, pd.DataFrame) and not Path(item).is_file():
            raise FileNotFoundError(
                f"{label} table not found: {item} (looked in {Path.cwd()})"
            )
    # A zip holding both EyeLink reports gives each table its own.
    frame = _data.read_tables(
        items, plan_for=plan_for, kind=kind, text_format=text_format
    )
    for note in _data.pop_read_notes(frame):
        warnings.warn(f"{label}: {note}", UserWarning, stacklevel=3)
    return frame


def column_preview(frame: pd.DataFrame, limit: int = 40) -> str:
    """Comma-separated column names, truncated so a 100-column IA report stays
    readable in a traceback."""
    cols = [str(c) for c in frame.columns]
    shown = ", ".join(cols[:limit])
    if len(cols) > limit:
        shown += f", … (+{len(cols) - limit} more)"
    return shown


_NORMALIZED_ID_COLUMNS = ("participant_id", "trial_id")


def named_in(
    frame: pd.DataFrame | None,
    label: str,
    *,
    optional: bool = False,
    column_names: dict[str, Any] | None = None,
) -> tuple[pd.DataFrame, ColumnNames | None]:
    """``(canonical frame, its map)`` for a frame handed to the API.

    A frame :func:`load_scanpath_data` returned under the dataset's own names
    carries its map (`column_names.attach`); it is renamed back here, and the
    map is returned for the call's options, figure text and output frames. A
    canonical frame passes as it is, with no map. ``optional`` takes ``None``
    as the empty table."""
    layout = (column_names or {}).get(label)
    if isinstance(layout, ColumnNames) and isinstance(frame, pd.DataFrame):
        frame = layout.restore_layout(frame)
    found = _cn.frame_names(frame)
    frame = _cn.to_canonical_frame(frame)
    frame = (
        optional_frame(frame, label) if optional else require_normalized(frame, label)
    )
    return frame, (found[1] if found else None)


def named_out(
    frame: pd.DataFrame, table: str, names: ColumnNames | None
) -> pd.DataFrame:
    """An output frame in the names its inputs carried: a table that
    is the dataset's own under its whole map, else (``names`` already
    restricted by the caller) only its ids. Canonical inputs, canonical out."""
    if names is None or frame is None or not isinstance(frame, pd.DataFrame):
        return frame
    return _cn.attach(frame, table, names)


def call_names(
    given: dict[str, Any] | None = None, **maps: ColumnNames | None
) -> ColumnNames | None:
    """One map across the frames of a call (fixations', then words', then raw
    gaze's), or ``None`` when every frame was canonical. ``given`` is a
    ``column_names=`` argument (``ScanpathData.column_names``), which names
    canonical frames and wins over what the frames carry."""
    present = {table: names for table, names in maps.items() if names is not None}
    for table, names in (given or {}).items():
        present[table] = (
            names if isinstance(names, ColumnNames) else ColumnNames.from_payload(names)
        )
    return _cn.across_tables(present) if present else None


def require_normalized(frame: object, label: str) -> pd.DataFrame:
    """Guard the plotting entry points against raw / wrongly-typed input.

    The builders consume the *normalized* frames :func:`load_scanpath_data`
    returns; handing them a path or a raw table otherwise fails deep inside with
    a ``KeyError: 'participant_id'``."""
    if not isinstance(frame, pd.DataFrame):
        raise TypeError(
            f"{label} must be the normalized pandas DataFrame returned by "
            f"load_scanpath_data(), got {type(frame).__name__}. "
            "Call words, fixations = load_scanpath_data(words=…, fixations=…) "
            "first — it reads paths/globs and normalizes column names."
        )
    # A frame under the dataset's own names is processed canonically.
    frame = _cn.to_canonical_frame(frame)
    missing = [col for col in _NORMALIZED_ID_COLUMNS if col not in frame.columns]
    if missing:
        raise ValueError(
            f"{label} frame is not normalized: missing the canonical column(s) "
            f"{', '.join(missing)}. Its columns are: {column_preview(frame)}. "
            "Pass the frames returned by load_scanpath_data(...) (raw tables have "
            "to go through it first). A frame it returned under the dataset's own "
            "names loses that map when merged or concatenated with another table "
            "(pandas drops DataFrame.attrs there). For plots, pass "
            "column_names=data.column_names from the original load. Otherwise "
            "load with names='canonical'."
        )
    return frame


def optional_frame(frame: pd.DataFrame | None, label: str) -> pd.DataFrame:
    """``frame`` checked as normalized, or the empty canonical frame for ``None``.

    A dataset recorded as raw gaze alone has no words or fixations
    table, so the plotting entry points take ``None`` for either — the same
    empty canonical frame `load_scanpath_data` returns for a table it was not
    given."""
    if frame is None:
        return (
            _data.empty_words_frame()
            if label == "words"
            else _data.empty_fixations_frame()
        )
    return require_normalized(frame, label)


def list_trials(
    words: pd.DataFrame | None = None,
    fixations: pd.DataFrame | None = None,
    *,
    raw_gaze: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """List every plottable trial: one row per participant and trial.

    Every trial **any** table has, whether the words, the fixations or the raw gaze,
    appears once. The app's trial picker, ``render --list-trials`` and the export bundle
    list the same set. A trial a table lacks plots without that layer: one with words
    but no fixations draws its text alone, one with fixations but no words its scanpath
    over no word boxes.

    Args:
        words: The words frame, or ``None`` when the dataset has none.
        fixations: The fixations frame, or ``None``. Pass ``None`` for both for a
            dataset recorded as raw gaze alone.
        raw_gaze: A frame from [`load_raw_gaze`][scanpath_studio.api.load_raw_gaze].

    Returns:
        The participant and trial IDs, sorted by participant, then trial, under the
            names the frames carry.
    """
    words, word_names = named_in(words, "words", optional=True)
    fixations, fix_names = named_in(fixations, "fixations", optional=True)
    gaze_names = None
    if raw_gaze is not None:
        raw_gaze, gaze_names = named_in(raw_gaze, "raw_gaze")
    names = call_names(fixations=fix_names, words=word_names, raw_gaze=gaze_names)
    cols = ["participant_id", "trial_id"]
    combos = _data.trial_pool(fixations, words, raw_gaze)
    combos = combos.sort_values(cols).reset_index(drop=True)
    return named_out(combos, "trials", names.identity() if names else None)


def list_screens(
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    participant: str | None = None,
    trial: str | None = None,
    *,
    raw_gaze: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """List the ordered screens of multipart data, optionally for one trial.

    Screens can come from any of the three tables, including a screen on which
    the tracker recorded samples and no fixations.

    Args:
        words: The words frame, or ``None``.
        fixations: The fixations frame, or ``None``.
        participant: Narrow to this participant's trials.
        trial: Narrow to this trial.
        raw_gaze: A frame from [`load_raw_gaze`][scanpath_studio.api.load_raw_gaze].

    Returns:
        One row per screen, in order; an empty table for single-screen data.
    """
    words, word_names = named_in(words, "words", optional=True)
    fixations, fix_names = named_in(fixations, "fixations", optional=True)
    gaze_names = None
    if raw_gaze is not None:
        raw_gaze, gaze_names = named_in(raw_gaze, "raw_gaze")
    names = call_names(fixations=fix_names, words=word_names, raw_gaze=gaze_names)
    catalog = _data.dataset_part_catalog(words, fixations, raw_gaze)
    if participant is not None:
        catalog = catalog[catalog["participant_id"].astype(str) == str(participant)]
    if trial is not None:
        catalog = catalog[catalog["trial_id"].astype(str) == str(trial)]
    return named_out(
        catalog.reset_index(drop=True), "parts", names.identity() if names else None
    )


def matching_trials(
    combos: pd.DataFrame, participant: str | None, trial: str | None
) -> pd.DataFrame:
    """Every matching reading. Unknown IDs are reported even for a screen listing."""
    if combos.empty:
        raise ValueError(
            "The data holds no trial with both a participant and a trial id."
        )
    scoped = combos
    if participant is not None:
        scoped = scoped[scoped["participant_id"] == str(participant)]
        if scoped.empty:
            raise ValueError(
                f"No trial matches participant={participant!r}: that participant "
                f"id is not in the data. {_value_hint(combos, 'participant_id', participant)}"
            )
    if trial is not None:
        narrowed = scoped[scoped["trial_id"] == str(trial)]
        if narrowed.empty:
            if participant is None:
                raise ValueError(
                    f"No trial matches trial={trial!r}: that trial id is not in "
                    f"the data. {_value_hint(combos, 'trial_id', trial)}"
                )
            raise ValueError(
                f"No trial matches participant={participant!r}, trial={trial!r}: "
                f"participant {str(participant)!r} has {len(scoped)} "
                f"trial{'' if len(scoped) == 1 else 's'}, none of them {str(trial)!r}. {_value_hint(scoped, 'trial_id', trial)}"
            )
        scoped = narrowed
    return scoped


class TrialLookup(TypedDict, total=False):
    """`resolve_trial`'s keywords."""

    #: Pick the first match of an underspecified selection.
    default_first: bool
    #: Samples, so a trial only they cover is selectable.
    raw_gaze: pd.DataFrame | None


class TrialRows(TypedDict, total=False):
    """`select_trial`'s keywords."""

    #: Samples, so a trial only they cover is selectable.
    raw_gaze: pd.DataFrame | None
    #: Does the figure place fixations by screen position? (Default yes.)
    positions_needed: bool


class PartLookup(TrialRows, total=False):
    """`select_part`'s keywords."""

    #: The keyword the caller took the screen as, for its errors.
    screen_param: str
    #: Measure fixation times from the trial's start.
    elapsed_axis: bool


def resolve_trial(
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    participant: str | None,
    trial: str | None,
    **lookup: Unpack[TrialLookup],
) -> tuple[str, str]:
    """Resolve to one (participant_id, trial_id), validating what was given.

    A nonexistent participant/trial always raises — naming which of the two ids
    is unknown, a few valid values and the closest spellings. An underspecified
    selection matching several trials raises too, unless ``default_first`` picks
    the first match (the CLI's behavior, mirroring the app's default selection)
    — but never for a trial id that several participants share: the
    app's picker and its links refuse to guess the reader, so the CLI does too.
    ``raw_gaze`` makes the trials only its samples cover selectable.
    """
    check_keywords(lookup, TrialLookup, (), "resolve_trial")
    combos = _cn.to_canonical_frame(
        list_trials(words, fixations, raw_gaze=lookup.get("raw_gaze"))
    )
    scoped = matching_trials(combos, participant, trial)
    default_first = lookup.get("default_first", False)
    if len(scoped) > 1 and not (default_first and trial is None):
        preview = ", ".join(
            f"({pid!r}, {tid!r})"
            for pid, tid in scoped.head(5).itertuples(index=False, name=None)
        )
        if participant is None and trial is None:
            fix = "Pass participant= and trial=."
        elif participant is None:
            fix = (
                f"Trial {str(trial)!r} was read by {scoped['participant_id'].nunique()} "
                "participants — pass participant= too."
            )
        else:
            fix = (
                f"Participant {str(participant)!r} has {len(scoped)} trials — pass "
                "trial= too."
            )
        raise ValueError(
            f"Ambiguous selection: {len(scoped)} trials match "
            f"participant={participant!r}, trial={trial!r} (first few: {preview}). "
            f"{fix} list_trials(words, fixations) lists all "
            f"{len(combos)} trials."
        )
    row = scoped.iloc[0]
    return str(row["participant_id"]), str(row["trial_id"])


def _value_hint(
    combos: pd.DataFrame, column: str, wanted: object, limit: int = 5
) -> str:
    """ "Closest / available ids" tail for a failed trial lookup."""
    values = [str(v) for v in combos[column].drop_duplicates()]
    close = difflib.get_close_matches(str(wanted), values, n=3, cutoff=0.6)
    shown = ", ".join(repr(v) for v in values[:limit])
    more = f", … (+{len(values) - limit} more)" if len(values) > limit else ""
    hint = f"Available: {shown}{more}."
    if close:
        hint += f" Closest: {', '.join(repr(v) for v in close)}."
    return hint


def draws_positions(fields: tuple[str, str]) -> bool:
    """Does a figure on these axes place fixations by screen position?"""
    return any(field in chart_axes.POSITION_FIELDS for field in fields)


def select_trial(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    participant: str | None,
    trial: str | None,
    **rows: Unpack[TrialRows],
) -> tuple[pd.DataFrame, pd.DataFrame, str, str]:
    """One reading's words and fixations. ``positions_needed`` is whether the
    figure places fixations by screen position; a reading chart on other
    fields draws fixations without any."""
    check_keywords(rows, TrialRows, (), "select_trial")
    pid, tid = resolve_trial(
        words, fixations, participant, trial, raw_gaze=rows.get("raw_gaze")
    )
    trial_words, trial_fixations = _data.filter_data(
        words, fixations, {"participants": [pid], "trials": [tid]}
    )
    if (
        rows.get("positions_needed", True)
        and not trial_fixations.empty
        and trial_fixations["x"].isna().all()
    ):
        # AOI-sequence fixations whose coordinates couldn't be reconstructed:
        # either no words table was given, or the word/AoI ids matched no box.
        raise ValueError(
            f"Fixations for participant={pid!r}, trial={tid!r} have no usable "
            "coordinates. AOI-sequence datasets (no x/y) need a words table "
            "whose word/AOI ids match the fixations', so each fixation can be "
            "placed at its word box's center."
        )
    return trial_words, _data.with_onset_provenance(trial_fixations), pid, tid


def select_part(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    participant: str | None,
    trial: str | None,
    screen: str | None,
    **lookup: Unpack[PartLookup],
) -> tuple[pd.DataFrame, pd.DataFrame, str, str, str | None]:
    """Resolve one logical trial and, for multipart data, exactly one screen.

    ``screen_param`` is the keyword the caller took the screen as, so an error
    names the one to fix (``screen_b=`` for a comparison's second trial)."""
    check_keywords(lookup, PartLookup, (), "select_part")
    raw_gaze = lookup.get("raw_gaze")
    screen_param = lookup.get("screen_param", "screen")
    trial_words, trial_fixations, pid, tid = select_trial(
        words,
        fixations,
        participant,
        trial,
        raw_gaze=raw_gaze,
        positions_needed=lookup.get("positions_needed", True),
    )
    if lookup.get("elapsed_axis", False):
        trial_fixations = chart_axes.with_origin(trial_fixations)
    trial_samples = (
        _data.filter_raw_gaze(raw_gaze, [pid], [tid])
        if raw_gaze is not None and SCREEN_ID in raw_gaze
        else None
    )
    catalog = part_catalog(trial_words, trial_fixations, trial_samples)
    if catalog.empty:
        if screen is not None:
            raise ValueError(
                f"{screen_param}= names a screen, but participant={pid!r}, "
                f"trial={tid!r} has only one; leave {screen_param}= out."
            )
        return trial_words, trial_fixations, pid, tid, None
    available = catalog[SCREEN_ID].astype(str).tolist()
    selected = str(screen) if screen is not None else available[0]
    if selected not in available:
        raise ValueError(
            f"Unknown {screen_param}={selected!r} for participant={pid!r}, "
            f"trial={tid!r}. "
            f"Available: {', '.join(repr(value) for value in available)}."
        )
    return (
        screen_rows(trial_words, selected),
        screen_rows(trial_fixations, selected),
        pid,
        tid,
        selected,
    )
