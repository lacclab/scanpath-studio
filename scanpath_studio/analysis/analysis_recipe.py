"""The analysis recipe — how one Corpus Analysis table was made.

A small JSON file downloaded beside each Corpus Analysis table. It records what
the table cannot say about itself: the app version, the dataset it was read
from, the trial filters that shaped the pool, the analysis choices (text,
screen, measure, aggregation, normalization, spread, minimum readers, group
definitions) and the counts behind the result.

It **references** the dataset by name and never embeds it: no table rows, and
no annotation notes (a *Starred trials only* or tag filter is recorded as the filter
it is, not as the annotations behind it). A view that draws its table as a
chart also records the chart (``figure``: its kind, colors, fonts and the
*Chart layout* style), so the recipe redraws the figure as well as the table.
The Scanpath View's settings file (🔗 Share → Settings file) holds that view's
styling and no filters; the recipe says so in ``excludes``.

Overview tables, word profiles and Per text's Measure vs feature can be rerun
with the original data and filter inputs, and their figures redrawn from the
table (`recipe_figure`).

Pure — no Streamlit; ``corpus_tab._render_tidy_downloads`` assembles the inputs.
"""

from __future__ import annotations

import math
from collections.abc import (
    Callable,
    Collection,
    Hashable,
    Iterable,
    Mapping,
    Sequence,
)
from typing import TYPE_CHECKING, Any, NamedTuple, cast, overload

import numpy as np
import pandas as pd

from ..dataio.data_fields import TableKind
from ..dataio.multipart import counted_once
from ..shared.documents import DocumentFormat, decode, envelope
from ..shared.session_keys import CorpusSection

if TYPE_CHECKING:
    from pathlib import Path

    from ..api import ScanpathData
    from ..dataio.caller_frames import TablesLike
    from ..dataio.data import ReadPlan
    from ..dataio.data_fields import Measure
    from ..dataio.derive_rules import Derived, DeriveLike
    from ..dataio.metadata import MetadataTable

#: What a recipe is, so a script can tell it from the figure settings file.
RECIPE_KIND = "scanpath-studio/analysis-recipe"
#: Bumped when a field changes meaning; adding a field does not bump it.
RECIPE_VERSION = 1
ANALYSIS_RECIPE = DocumentFormat(
    name="analysis recipe",
    version=RECIPE_VERSION,
    not_this="Unsupported analysis recipe kind or version.",
    version_key="version",
    kind=RECIPE_KIND,
)

OVERVIEW_VIEW = "Mean and range"
OVERVIEW_SD_VIEW = "Mean and SD"
OVERVIEW_MEAN_VIEW = "Mean"
#: Each Overview view, by the *Spread* it draws around the means.
OVERVIEW_VIEWS = {
    "Range": OVERVIEW_VIEW,
    "SD": OVERVIEW_SD_VIEW,
    "None": OVERVIEW_MEAN_VIEW,
}
#: The Texts destination's table of each text's own properties.
CHARACTERISTICS_VIEW = "Text characteristics"
#: Groups' view of both groups' word profiles on one chart.
OVERLAID_PROFILES_VIEW = "Overlaid word profiles"
#: Per text's view of each word's value against a linguistic feature.
FEATURE_VIEW = "Measure vs feature"
REPLAYABLE_VIEWS = (
    *((CorpusSection.OVERVIEW, view) for view in OVERVIEW_VIEWS.values()),
    (CorpusSection.TEXT_CHARACTERISTICS, CHARACTERISTICS_VIEW),
    (CorpusSection.PER_TEXT, "Cohort profile"),
    (CorpusSection.PER_TEXT, FEATURE_VIEW),
    (CorpusSection.GROUPS, "Difference word profile"),
    (CorpusSection.GROUPS, OVERLAID_PROFILES_VIEW),
)

#: What the recipe deliberately leaves out, written into every one.
EXCLUDES = {
    "figure_settings": (
        "The figure entry holds this chart's style. The Scanpath View's "
        "palette, canvas and fonts are in the settings file (Scanpath → "
        "Share → Settings file), which has no trial filters."
    ),
    "data": (
        "The recipe has no table rows or annotation notes. It names the "
        "dataset, which must be loaded to repeat the analysis."
    ),
}


@overload
def jsonable(value: Mapping[Any, Any]) -> dict[str, Any]: ...
@overload
def jsonable(value: object) -> object: ...
def jsonable(value: object) -> object:
    """``value`` with sets, tuples and numpy scalars made JSON-native.

    Sets are sorted (by their text) so the same analysis writes the same file.
    """
    if value is None or type(value) in (str, int, bool):
        return value
    if isinstance(value, _JSON_CONTAINERS):
        return _jsonable_container(value)
    return _jsonable_scalar(value)


#: The containers `jsonable` turns into a JSON object or array.
_JSON_CONTAINERS = (
    Mapping,
    set,
    frozenset,
    list,
    tuple,
    np.ndarray,
    pd.Index,
    pd.Series,
)


def _jsonable_container(
    value: Mapping[Any, Any]
    | set[Any]
    | frozenset[Any]
    | list[Any]
    | tuple[Any, ...]
    | np.ndarray
    | pd.Index
    | pd.Series,
) -> dict[str, Any] | list[Any]:
    """A mapping as a dict with text keys, any other container as a list —
    a set's items sorted by their text — each item made JSON-native."""
    if isinstance(value, Mapping):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (set, frozenset)):
        return [jsonable(v) for v in sorted(value, key=str)]
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    return [jsonable(v) for v in value.tolist()]


def _jsonable_scalar(value: object) -> object:
    """A numpy scalar as its Python value, a NaN as ``None``, a ``str`` /
    ``int`` / ``float`` / ``bool`` (or a subclass) as itself, anything else as
    its text."""
    if isinstance(value, np.bool_):
        return bool(value)
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        return None if np.isnan(value) else float(value)
    # After `np.floating`: a numpy float is a `float` too, and leaves as a plain one.
    if isinstance(value, float):
        return None if math.isnan(value) else value
    if isinstance(value, (str, int, bool)):
        return value
    return str(value)


def group_definition(label: str, spec: Mapping[Any, Any] | None) -> dict[str, Any]:
    """One cohort as ``{"label", "constraints"}`` — the spec the views used.

    ``spec`` is ``aggregation.group_mask``'s ``{column: allowed values}``; a
    composite key (a trial-metadata cohort's ``(participant_id, trial_id)``)
    keeps its columns as a list. An empty spec is the whole pool.
    """
    constraints = [
        {
            "field": list(col) if isinstance(col, tuple) else str(col),
            "values": jsonable(values),
        }
        for col, values in (spec or {}).items()
        if values is not None
    ]
    return {"label": str(label), "constraints": constraints}


def analysis_choices(
    *,
    section: str | None = None,
    view: str | None = None,
    group_by: str | None = None,
    text: tuple[str, Any] | None = None,
    all_texts: str | None = None,
    screen: object = None,
    word_version: Sequence[Any] | None = None,
    reader: object = None,
    measure: Measure | None = None,
    measures: Sequence[Measure] | None = None,
    aggregation: str | None = None,
    normalize: bool | None = None,
    spread: str | None = None,
    min_readers: int | None = None,
    feature: str | None = None,
    x_axis: str | None = None,
    groups: Sequence[dict[str, Any]] | None = None,
    flags: str | None = None,
) -> dict[str, Any]:
    """The choices that made one table, with what does not apply left out.

    ``all_texts`` is the text column of a table that pools the words of every
    text, in place of the one ``text``.

    ``flags`` says where the skip and regression flags came from when the
    app computed them rather than reading the dataset's own.

    ``measure`` is a ``data_fields.Measure`` (anything with ``key`` / ``label``
    / ``is_rate``). ``normalize`` is recorded as it was *applied*: the
    aggregation helpers never z-score a 0–1 rate, so a rate reads ``none``
    whatever the toggle says.
    """
    out: dict[str, Any] = {
        name: choice
        for name, choice in (
            ("section", section),
            ("view", view),
            ("group_by", group_by),
        )
        if choice
    }
    out.update(
        _target_choices(
            text=text,
            all_texts=all_texts,
            screen=screen,
            word_version=word_version,
            reader=reader,
        )
    )
    out.update(
        _measure_choices(
            measure=measure,
            measures=measures,
            aggregation=aggregation,
            normalize=normalize,
            spread=spread,
        )
    )
    if min_readers is not None:
        out["min_readers"] = int(min_readers)
    if spread and view == "Cohort profile":
        from .aggregation import MIN_SPREAD_READERS

        out["spread_min_readers"] = MIN_SPREAD_READERS
    out.update(
        (name, choice)
        for name, choice in (("feature", feature), ("x_axis", x_axis))
        if choice
    )
    if groups:
        out["groups"] = list(groups)
    if flags:
        out["flags"] = flags
    return out


def _target_choices(
    *,
    text: tuple[str, Any] | None,
    all_texts: str | None,
    screen: object,
    word_version: Sequence[Any] | None,
    reader: object,
) -> dict[str, Any]:
    """`analysis_choices`' ``text`` / ``screen`` / ``word_version`` /
    ``reader`` entries, for the ones given."""
    out: dict[str, Any] = {}
    if text is not None:
        out["text"] = {"field": str(text[0]), "id": jsonable(text[1])}
    elif all_texts is not None:
        out["text"] = {"field": str(all_texts), "all": True}
    if screen is not None:
        out["screen"] = jsonable(screen)
    if isinstance(word_version, str):
        out["word_version"] = {"content": word_version}
    elif word_version is not None:
        participant, trial = word_version
        out["word_version"] = {
            "participant_id": jsonable(participant),
            "trial_id": jsonable(trial),
        }
    if reader is not None:
        out["reader"] = jsonable(reader)
    return out


def _measure_choices(
    *,
    measure: Measure | None,
    measures: Sequence[Measure] | None,
    aggregation: str | None,
    normalize: bool | None,
    spread: str | None,
) -> dict[str, Any]:
    """`analysis_choices`' measure, aggregation, normalization and spread
    entries, for the ones given; the normalization and spread as applied."""
    out: dict[str, Any] = {}
    if measure is not None:
        out["measure"] = {"key": measure.key, "label": measure.label}
    if measures:
        out["measures"] = [{"key": m.key, "label": m.label} for m in measures]
    if aggregation:
        out["aggregation"] = aggregation
    if normalize is not None:
        rate = bool(getattr(measure, "is_rate", False))
        out["normalization"] = (
            "z-score per participant" if normalize and not rate else "none"
        )
    if spread:
        from .aggregation import effective_spread

        out["spread"] = effective_spread(spread, aggregation)
        if out["spread"] != spread:
            out["requested_spread"] = spread
    return out


def result_counts(
    table: pd.DataFrame | None, extra: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """What the table itself says about its size: rows, and readers when it
    names them. ``extra`` adds counts the view already computed (a cohort's
    readers and fixations), never recomputed here."""
    out: dict[str, Any] = {"rows": 0 if table is None else len(table)}
    if table is not None and "participant_id" in table.columns:
        out["readers"] = int(table["participant_id"].astype(str).nunique())
    if extra:
        out.update(jsonable(dict(extra)))
    return out


def build_analysis_recipe(
    *,
    app_version: str,
    dataset: Mapping[str, Any],
    trial_filters: Sequence[Mapping[str, Any]],
    pool: Mapping[str, Any],
    analysis: Mapping[str, Any],
    table_file: str,
    counts: Mapping[str, Any],
    exported_at: str | None = None,
    selection: Mapping[str, Any] | None = None,
    inputs: Mapping[str, Any] | None = None,
    figure: Mapping[str, Any] | None = None,
    compared_datasets: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """The recipe for one Corpus Analysis table.

    ``trial_filters`` is ``trial_filters_ui.active_filter_items`` — one
    ``{"field", "values" | "range"}`` entry per filter narrowing the pool (a
    range also carries ``"unknown": "kept" | "excluded"`` — what it does with
    the records that have no value); an
    empty list is an unfiltered pool. ``pool`` holds its trial and reader
    counts against the dataset's. ``figure`` is the chart drawn from the
    table: ``api.plot_corpus_figure``'s keyword arguments, plus ``columns``,
    the table's columns as the figure reads them (`recipe_figure`).
    ``compared_datasets`` are the datasets Groups stacked beside ``dataset``
    (each ``{"name", "source"}``, and ``inputs`` for a replayable table: how
    the runner reads its files); their rows' ``dataset`` field holds the name.
    """
    recipe = {
        **envelope(ANALYSIS_RECIPE, {}, app=str(app_version)),
        "exported_at": exported_at,
        "dataset": jsonable(dict(dataset)),
        "trial_filters": [
            {
                k: jsonable(v)
                for k, v in item.items()
                if k in ("field", "values", "range", "unknown")
            }
            for item in trial_filters
        ],
        "pool": jsonable(dict(pool)),
        "analysis": jsonable(dict(analysis)),
        "result": {"file": table_file, **jsonable(dict(counts))},
        "excludes": dict(EXCLUDES),
    }
    if inputs is not None:
        recipe["inputs"] = jsonable(inputs)
    if compared_datasets:
        recipe["compared_datasets"] = [jsonable(dict(d)) for d in compared_datasets]
    if selection is not None:
        recipe["selection"] = jsonable(selection)
    if figure is not None:
        recipe["figure"] = jsonable(dict(figure))
    if exported_at is None:
        del recipe["exported_at"]
    return recipe


def recipe_file_name(table_file: str) -> str:
    """``cohort_profile_tfd_3.csv`` → ``cohort_profile_tfd_3.recipe.json``."""
    stem = table_file[:-4] if table_file.lower().endswith(".csv") else table_file
    return f"{stem}.recipe.json"


def _object(value: object, what: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError(f"The recipe needs a JSON object for {what}.")
    return value


def _list(value: object, what: str, *, strings: bool = True) -> list[Any]:
    if not isinstance(value, list) or any(
        not isinstance(item, str if strings else (str, int, float, bool))
        for item in value
    ):
        raise ValueError(f"The recipe needs a list of values for {what}.")
    return value


def _predicates(
    spec: Mapping[str, Any], field: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    values = {}
    for name, allowed in _object(spec.get(field, {}), field).items():
        values[name] = _list(allowed, name, strings=False)
        if not values[name]:
            raise ValueError(f"The {name!r} filter has no selected values.")
    ranges = {}
    for name, bounds in _object(spec.get("ranges", {}), "ranges").items():
        if not (
            isinstance(bounds, list)
            and len(bounds) == 2
            and all(type(x) in (int, float) and np.isfinite(x) for x in bounds)
            and bounds[0] <= bounds[1]
        ):
            raise ValueError(f"Invalid numeric range for {name!r}.")
        ranges[name] = bounds
    return values, ranges


def _metadata_join_columns(
    grain: str, mapping: object, header: Collection[str]
) -> list[str]:
    canonical = f"{grain}_id"
    columns: list[str]
    if isinstance(mapping, list):
        columns = cast("list[str]", _list(mapping, f"{grain} metadata ID columns"))
        if (
            not columns
            or not all(columns)
            or (grain == "participant" and len(columns) != 1)
        ):
            raise ValueError(f"Invalid ID columns for {grain} metadata.")
    elif isinstance(mapping, str) and mapping:
        columns = [mapping]
    else:
        raise ValueError(
            f"The recipe is missing the ID column of its {grain} metadata."
        )
    if all(c in header for c in columns):
        return columns
    if canonical in header:
        return [canonical]
    raise ValueError(f"The {grain} metadata needs its ID columns {columns!r}.")


def _metadata_matches(
    grain: str,
    spec: Mapping[str, Any],
    supplied: TablesLike | None,
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    *,
    raw_gaze: pd.DataFrame | None,
) -> set[Any]:
    from ..dataio import data
    from ..dataio import metadata as md
    from ..dataio.caller_frames import as_dataframe

    if supplied is None:
        raise ValueError(
            f"The recipe requires the {grain} metadata table. Supply --{grain}-metadata."
        )
    mapping = spec.get("id_column")
    reader = spec.get("participant_column")
    if reader is not None and not isinstance(reader, str):
        raise ValueError("Invalid trial metadata participant ID column.")

    def plan(header: Sequence[str]) -> ReadPlan:
        columns = _metadata_join_columns(grain, mapping, header)
        return data.ReadPlan(
            identity=tuple(
                c for c in header if c in (*columns, "participant_id", reader)
            )
        )

    frame = as_dataframe(
        supplied,
        f"{grain} metadata",
        plan_for=plan,
    )
    columns = _metadata_join_columns(grain, mapping, frame.columns)
    values, ranges = _predicates(spec, "values")
    unknown = _object(spec.get("keep_unknown", {}), "keep_unknown")
    if any(type(v) is not bool or k not in ranges for k, v in unknown.items()):
        raise ValueError("Invalid Keep unknown values setting in the recipe.")
    if not (values or ranges):
        raise ValueError(f"The recipe has no predicate for {grain} metadata.")
    kwargs = dict(selections=values, ranges=ranges, keep_unknown=unknown)
    if grain == "participant":
        table = md.Grain.PARTICIPANT.build(
            frame, columns[0], keys=md.participant_ids(words, fixations)
        )
        matches = md.matching(table, **kwargs)
    elif grain == "text":
        table, matches = _text_metadata_matches(
            spec, frame, columns, words, fixations, raw_gaze=raw_gaze, kwargs=kwargs
        )
    else:
        table, matches = _trial_metadata_matches(
            frame, columns, reader, words, fixations, kwargs=kwargs
        )
    missing = (set(values) | set(ranges)) - set(table.names)
    if missing or matches is None:
        raise ValueError(
            f"The {grain} metadata lacks usable entries for {', '.join(sorted(missing or set(values) | set(ranges)))}."
        )
    return matches


def _text_metadata_matches(
    spec: Mapping[str, Any],
    frame: pd.DataFrame,
    columns: list[str],
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    *,
    raw_gaze: pd.DataFrame | None,
    kwargs: dict[str, Any],
) -> tuple[MetadataTable, set[Any] | None]:
    """The text metadata table and the readings of the texts it matches
    (``None`` when it matches nothing usable)."""
    from ..dataio import metadata as md

    col = spec.get("column")
    if col not in ("text_id", "unique_text_id") or col not in {*words, *fixations}:
        raise ValueError("The recipe's text filter needs its text ID column.")
    if spec.get("requires_raw_gaze") and (raw_gaze is None or raw_gaze.empty):
        raise ValueError(
            "This recipe uses text IDs from the Raw gaze table. Supply --raw-gaze."
        )
    readings = md.recording_keys(fixations, words, raw_gaze)
    table = md.Grain.TEXT.build(frame, columns, keys=md.text_keys(readings))
    texts = md.matching(table, **kwargs)
    matches = None if texts is None else md.readings_for_texts(readings, texts)
    return table, matches


def _trial_metadata_matches(
    frame: pd.DataFrame,
    columns: list[str],
    reader: str | None,
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    *,
    kwargs: dict[str, Any],
) -> tuple[MetadataTable, set[Any] | None]:
    """The trial metadata table and the trials it matches (``None`` when it
    matches nothing usable)."""
    from ..dataio import data
    from ..dataio import metadata as md

    keys = data.trial_keys(words) | data.trial_keys(fixations)
    if reader and reader not in frame:
        if "participant_id" not in frame:
            raise ValueError(
                f"The trial metadata needs its participant column {reader!r}."
            )
        reader = "participant_id"
    table = md.Grain.TRIAL.build(frame, columns, reader, keys=keys)
    return table, md.matching(table, keys=keys, **kwargs)


def _select_words(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    selection: Mapping[str, Any],
    metadata: Mapping[str, TablesLike | None],
    annotations: str | Path | None,
    *,
    raw_gaze: pd.DataFrame | None = None,
) -> pd.DataFrame:
    from ..dataio import data

    known = {
        "participants",
        "conditions",
        "ranges",
        "drop_unknown",
        "metadata",
        "annotations",
        "fixation_fields",
        "word_fields",
        "eye",
    }
    if unknown := set(selection) - known:
        raise ValueError(f"Unsupported recipe filter: {', '.join(sorted(unknown))}.")
    participants = selection.get("participants")
    if participants is not None:
        participants = set(_list(participants, "participants"))
    conditions, ranges = _predicates(selection, "conditions")
    drop_unknown = _list(selection.get("drop_unknown", []), "drop_unknown")
    if set(drop_unknown) - set(ranges):
        raise ValueError("The recipe excludes unknown values for a missing range.")
    _check_filter_fields(selection, words, fixations)
    participants, trial_keys = _metadata_selection(
        selection,
        metadata,
        words,
        fixations,
        participants=participants,
        raw_gaze=raw_gaze,
    )
    if missing := (set(conditions) | set(ranges)) - {*words, *fixations}:
        raise ValueError(
            f"Missing trial filter field(s): {', '.join(sorted(missing))}."
        )
    words, _ = data.filter_trials(
        words,
        fixations,
        participants=participants,
        metadata=conditions,
        ranges=ranges,
        drop_unknown=drop_unknown,
    )
    if trial_keys is not None:
        words = data.filter_frame_to_keys(words, trial_keys)
    annotation = _object(selection.get("annotations", {}), "annotations")
    if annotation:
        words = _annotated_words(words, annotation, annotations)
    return words


def _check_filter_fields(
    selection: Mapping[str, Any], words: pd.DataFrame, fixations: pd.DataFrame
) -> None:
    """Raise ``ValueError`` when a table lacks a field the recipe filters on."""
    for frame, key, flag in (
        (fixations, "fixation_fields", "--fixations"),
        (words, "word_fields", "--words"),
    ):
        required = set(_list(selection.get(key, []), key))
        if missing := required - set(frame if not frame.empty else ()):
            raise ValueError(
                f"Supply {flag} with the filter field(s) {', '.join(sorted(missing))}."
            )


def _metadata_selection(
    selection: Mapping[str, Any],
    metadata: Mapping[str, TablesLike | None],
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    *,
    participants: set[Any] | None,
    raw_gaze: pd.DataFrame | None,
) -> tuple[set[Any] | None, set[Any] | None]:
    """The participants and the trials the recipe's metadata filters keep —
    ``participants`` narrowed by the participant metadata, and the trial keys
    the other grains match (``None``: no narrowing)."""
    trial_keys = None
    for grain, spec in _object(selection.get("metadata", {}), "metadata").items():
        if grain not in metadata:
            raise ValueError(f"Unsupported metadata grain {grain!r}.")
        spec = _object(spec, grain)
        matches = _metadata_matches(
            grain, spec, metadata[grain], words, fixations, raw_gaze=raw_gaze
        )
        if grain == "participant":
            participants = matches if participants is None else participants & matches
        else:
            trial_keys = matches if trial_keys is None else trial_keys & matches
    return participants, trial_keys


def _annotated_words(
    words: pd.DataFrame,
    annotation: Mapping[str, Any],
    annotations: str | Path | None,
) -> pd.DataFrame:
    """``words`` cut to the trials the recipe's annotation filter keeps, read
    from the ``annotations`` JSON file."""
    from pathlib import Path

    from ..dataio import data
    from ..dataio.annotations import deserialize, select_keys

    if annotations is None:
        raise ValueError(
            "The recipe requires the dataset's annotations JSON. Supply --annotations."
        )
    if (
        set(annotation) - {"favorites_only", "required_tags", "excluded_tags"}
        or type(annotation.get("favorites_only", False)) is not bool
    ):
        raise ValueError("Invalid annotation filter in the recipe.")
    for key in ("required_tags", "excluded_tags"):
        _list(annotation.get(key, []), key)
    store = deserialize(Path(annotations).read_bytes())
    keys = select_keys(store, list(data.trial_keys(words)), **annotation)
    return data.filter_frame_to_keys(words, set(keys))


def _recipe_group(
    group: object, words: pd.DataFrame, fixations: pd.DataFrame
) -> dict[Any, Any]:
    from .aggregation import resolve_group_spec

    group = _object(group, "group")
    constraints = group.get("constraints")
    if not isinstance(constraints, list):
        raise ValueError("Each group needs a list of constraints.")
    spec = {}
    for constraint in constraints:
        constraint = _object(constraint, "group constraint")
        field = constraint.get("field")
        values = constraint.get("values")
        if isinstance(field, list):
            field = tuple(_list(field, "group ID columns"))
            if (
                not field
                or not isinstance(values, list)
                or any(
                    not isinstance(row, list) or len(row) != len(field)
                    for row in values
                )
            ):
                raise ValueError("Each composite group ID needs one value per column.")
            values = [tuple(_list(row, "group ID", strings=False)) for row in values]
        elif isinstance(field, str) and field:
            values = _list(values, "group values", strings=False)
        else:
            raise ValueError("A group constraint needs a field name.")
        if field in spec:
            raise ValueError(f"Repeated group constraint for {field!r}.")
        spec[field] = values
    result = resolve_group_spec(spec, words, fixations)
    if result.missing:
        raise ValueError(
            f"The group needs fields missing from the source tables: {result.missing}."
        )
    return result.spec


def analysis_recipe_table(
    recipe: Mapping[str, Any],
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    *,
    metadata: Mapping[str, TablesLike | None],
    annotations: str | Path | None,
    raw_gaze: pd.DataFrame | None = None,
    compared: Mapping[str, tuple[pd.DataFrame, pd.DataFrame | None]] | None = None,
) -> pd.DataFrame:
    """Apply the saved selection and reproduce one published analysis table.

    ``compared`` holds the normalized tables of each dataset the recipe's
    Groups compared beside its own (``compared_datasets``), by the name it
    records, whole; the trial filters apply to ``words`` alone, and each
    compared dataset's own recorded ``selection`` to it, as in the app."""
    recipe = decode(ANALYSIS_RECIPE, recipe)
    a = _object(recipe.get("analysis"), "analysis")
    view = (a.get("section"), a.get("view"))
    if view not in REPLAYABLE_VIEWS:
        raise ValueError(
            "The recipe runner supports Overview, Text characteristics, Per "
            "text → Cohort profile and "
            "Measure vs feature, and Groups → Difference word profile and "
            "Overlaid word profiles."
        )
    # A text's characteristics are its words' own: no reading measure.
    measure = None if view[1] == CHARACTERISTICS_VIEW else _recipe_measure(a, words)
    if not isinstance(recipe.get("trial_filters"), list):
        raise ValueError("The recipe needs a trial_filters list.")
    if "selection" not in recipe and recipe["trial_filters"]:
        raise ValueError(
            "This recipe was saved by an older version of Scanpath Studio and "
            "has no trial selection. Download the recipe again from Corpus "
            "Analysis."
        )
    # A recipe from an unfiltered pool may lack the selection it would
    # record as empty.
    selection = _object(recipe.get("selection", {}), "selection")
    if (eye := selection.get("eye")) is not None:
        # The fixations of the eye the table was made with (the app's Eye
        # filter); the words carry no eye.
        from ..dataio.data import choose_eye, eye_named, eyes_in

        if eye_named(str(eye)) not in eyes_in(fixations):
            raise ValueError(
                f"The recipe reads the fixations of eye {eye!r}, which these "
                "fixations do not record; keep their eye column."
            )
        fixations = choose_eye(fixations, str(eye))
        raw_gaze = None if raw_gaze is None else choose_eye(raw_gaze, str(eye))
    words = _select_words(
        words, fixations, selection, metadata, annotations, raw_gaze=raw_gaze
    )
    # As the app's Corpus Analysis pools them: each fixation and word once.
    words, fixations = counted_once(words), counted_once(fixations)
    if measure is None:
        table = _characteristics_table(a, words)
        _check_row_count(recipe, table)
        return table
    words, fixations = _with_compared(
        recipe, words, fixations, compared, eye=eye, measure=measure
    )
    if view[0] == CorpusSection.OVERVIEW:
        table = _overview_table(a, words, measure)
    elif view[1] == FEATURE_VIEW:
        table = _feature_table(a, words, measure)
    else:
        table = _profile_table(a, words, fixations, measure)
    _check_row_count(recipe, table)
    return table


def _recipe_measure(a: Mapping[str, Any], words: pd.DataFrame) -> Measure:
    """The recipe's reading measure, which ``words`` must have."""
    from .aggregation import MEASURES

    key = _object(a.get("measure"), "measure").get("key")
    measure = MEASURES.get(key) if isinstance(key, str) else None
    if not measure or not measure.per_word or measure.column not in words:
        raise ValueError(
            f"The Words table needs the recipe's mapped reading measure {key!r}."
        )
    return measure


def _check_row_count(recipe: Mapping[str, Any], table: pd.DataFrame) -> None:
    """Refuse a table with another number of rows than the recipe records."""
    expected = _object(recipe.get("result"), "result").get("rows")
    if type(expected) is not int or expected != len(table):
        raise ValueError(
            f"The analysis produced {len(table)} rows; the recipe records {expected}. Check the input data, mappings and filters."
        )


def _characteristics_table(a: Mapping[str, Any], words: pd.DataFrame) -> pd.DataFrame:
    """A Text characteristics recipe's table: each text's number of words and
    mean word features."""
    from ..dataio.dataset_overview import text_characteristics, text_screens

    screen = a.get("screen")
    if screen is not None and (
        not isinstance(screen, str) or screen not in text_screens(words)
    ):
        raise ValueError(f"No text has the recipe's screen {screen!r} after filtering.")
    return text_characteristics(words, screen=screen)


def compared_dataset_names(recipe: Mapping[str, Any]) -> list[str]:
    """The names of the datasets a recipe's Groups compared beside its own,
    in the order the app stacked them; none for a single dataset."""
    entries = recipe.get("compared_datasets") or []
    if not isinstance(entries, list):
        raise ValueError("The recipe needs a list for compared_datasets.")
    names = [_object(entry, "compared dataset").get("name") for entry in entries]
    if any(not isinstance(name, str) or not name for name in names):
        raise ValueError("Each compared dataset in the recipe needs a name.")
    return cast("list[str]", names)


def _compared_selections(recipe: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Each compared dataset's filters, as `aggregation.narrow_dataset`
    takes them, in `compared_dataset_names`' order; empty for one the app
    did not narrow."""
    from .aggregation import DATASET_SELECTION_KEYS

    selections = []
    for entry in recipe.get("compared_datasets") or []:
        selection = _object(
            _object(entry, "compared dataset").get("selection", {}), "selection"
        )
        if unknown := set(selection) - set(DATASET_SELECTION_KEYS):
            raise ValueError(
                f"Unsupported compared-dataset filter: {', '.join(sorted(unknown))}."
            )
        conditions, ranges = _predicates(selection, "conditions")
        kept: dict[str, Any] = {"conditions": conditions, "ranges": ranges}
        if "participants" in selection:
            kept["participants"] = _list(selection["participants"], "participants")
        selections.append(kept)
    return selections


def _with_compared(
    recipe: Mapping[str, Any],
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    compared: Mapping[str, tuple[pd.DataFrame, pd.DataFrame | None]] | None,
    *,
    eye: object,
    measure: Measure,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """``words`` and ``fixations`` with the recipe's compared datasets stacked
    beside them (`aggregation.combine_datasets`), each narrowed by its
    recorded ``selection`` (`aggregation.narrow_dataset`) and read with its
    fixations of ``eye``, as Groups stacked them; as they are for a recipe
    that compares none.
    Every compared dataset needs the recipe's ``measure``."""
    from ..dataio.data import choose_eye
    from .aggregation import combine_datasets, narrow_dataset

    names = compared_dataset_names(recipe)
    given = dict(compared or {})
    if not names:
        if given:
            raise ValueError(
                "The recipe compares no other dataset; leave out the compared tables."
            )
        return words, fixations
    missing = [name for name in names if name not in given]
    if missing or len(given) != len(names):
        raise ValueError(
            "The recipe compares the datasets "
            + ", ".join(repr(n) for n in names)
            + f"; pass the tables of each by that name (missing: {missing})."
        )
    primary = _object(recipe.get("dataset", {}), "dataset").get("name")
    if not isinstance(primary, str) or not primary or primary in names:
        raise ValueError("The recipe's dataset needs a name of its own.")
    letter = None if eye is None else str(eye)
    tables = {primary: (words, fixations)}
    for name, selection in zip(names, _compared_selections(recipe), strict=True):
        other_words, other_fixations = given[name]
        tables[name] = narrow_dataset(
            other_words,
            None if other_fixations is None else choose_eye(other_fixations, letter),
            selection,
        )
    words, fixations = combine_datasets(tables)
    if measure.column not in words:
        raise ValueError(
            "A compared dataset's Words table lacks the recipe's reading "
            f"measure {measure.key!r}, which every compared dataset needs."
        )
    return words, fixations


def _recipe_word_version(
    spec: object, words: pd.DataFrame, field: str, text_id: object, screen: object
) -> tuple[tuple[Hashable, ...], ...] | None:
    """Resolve a saved set of words, a legacy reading, or the default (most read)."""
    from .aggregation import word_version_options

    if spec is None:
        return None
    spec = _object(spec, "word_version")
    options = word_version_options(words, field, text_id, screen, include_single=True)
    if "content" in spec:
        content = spec["content"]
        if isinstance(content, str) and content in options:
            return options[content]
        raise ValueError(
            f"No word version of text {text_id!r} matches the saved word IDs and spellings after filtering."
        )
    wanted = (str(spec.get("participant_id")), str(spec.get("trial_id")))
    for version in options.values():
        if any((str(p), str(t)) == wanted for p, t in version):
            return version
    raise ValueError(
        f"No word version of text {text_id!r} was read by participant "
        f"{wanted[0]!r} in trial {wanted[1]!r} after filtering."
    )


def _overview_table(
    a: Mapping[str, Any], words: pd.DataFrame, measure: Measure
) -> pd.DataFrame:
    """An Overview recipe's table: each text's or participant's mean."""
    from .aggregation import corpus_overview

    if a.get("aggregation") != "mean" or set(a) - {
        "section",
        "view",
        "aggregation",
        "group_by",
        "measure",
    }:
        raise ValueError(
            "The overview recipe supports the mean of a recorded word measure, grouped by text or participant."
        )
    spread = next(s for s, view in OVERVIEW_VIEWS.items() if view == a.get("view"))
    return corpus_overview(words, measure, a.get("group_by"), spread=spread)


def _recipe_text(a: Mapping[str, Any], words: pd.DataFrame) -> _RecipeText:
    """The text and screen a Per text or Groups recipe reads, checked
    against the filtered Words table."""
    from .aggregation import text_screen_options

    text = _object(a.get("text"), "text")
    field, text_id = text.get("field"), text.get("id")
    if (
        not isinstance(field, str)
        or field not in words
        or not isinstance(text_id, (str, int, float))
    ):
        raise ValueError(
            "The recipe needs a text ID and its matching column in the Words table."
        )
    screen = a.get("screen")
    if screen is not None and str(screen) not in text_screen_options(
        words, field, text_id
    ):
        raise ValueError(
            f"Screen {screen!r} of text {text_id!r} is missing after filtering."
        )
    return _RecipeText(field, text_id, screen)


def _recipe_all_texts(a: Mapping[str, Any], words: pd.DataFrame) -> str | None:
    """The text column of a recipe that pools every text's words, checked
    against the Words table; ``None`` for a recipe of one text."""
    from ..dataio.dataset_overview import text_screens

    text = _object(a.get("text"), "text")
    if text.get("all") is not True:
        return None
    field = text.get("field")
    if not isinstance(field, str) or field not in words:
        raise ValueError(
            "The recipe needs the column of its text IDs in the Words table."
        )
    screen = a.get("screen")
    if screen is not None and screen not in text_screens(words):
        raise ValueError(f"No text has the recipe's screen {screen!r} after filtering.")
    return field


def _feature_table(
    a: Mapping[str, Any], words: pd.DataFrame, measure: Measure
) -> pd.DataFrame:
    """A Measure vs feature recipe's table: each word's value across readers
    beside its linguistic feature, in one text or in all of them."""
    from .aggregation import (
        COMPUTED_FEATURES,
        LINGUISTIC_FEATURES,
        feature_available,
        pooled_word_measure_vs_feature,
        word_measure_vs_feature,
    )

    label = a.get("feature")
    spec = LINGUISTIC_FEATURES.get(label) if isinstance(label, str) else None
    if spec is None:
        raise ValueError(f"Unsupported linguistic feature {label!r} in the recipe.")
    if not feature_available(words, spec[0]):
        needed = (
            f"the words' {COMPUTED_FEATURES[spec[0]][0]!r} column, which it is "
            "counted from"
            if spec[0] in COMPUTED_FEATURES
            else f"the {spec[0]!r} column"
        )
        raise ValueError(
            f"The Words table needs {needed} for the recipe's feature {label!r}."
        )
    agg, norm = a.get("aggregation"), a.get("normalization")
    if agg not in ("mean", "median", "sum"):
        raise ValueError("Unsupported aggregation in the measure vs feature recipe.")
    if norm not in ("none", "z-score per participant") or (
        measure.is_rate and norm != "none"
    ):
        raise ValueError("Unsupported normalization in the measure vs feature recipe.")
    if (field := _recipe_all_texts(a, words)) is not None:
        return pooled_word_measure_vs_feature(
            words,
            field,
            measure,
            spec[0],
            agg=agg,
            normalize=norm != "none",
            screen_id=a.get("screen"),
        )
    where = _recipe_text(a, words)
    version = _recipe_word_version(
        a.get("word_version"), words, where.field, where.text_id, where.screen
    )
    return word_measure_vs_feature(
        words,
        where.field,
        where.text_id,
        measure,
        spec[0],
        agg=agg,
        normalize=norm != "none",
        screen_id=where.screen,
        version=version,
    )


def _profile_table(
    a: Mapping[str, Any],
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    measure: Measure,
) -> pd.DataFrame:
    difference = a["view"] == "Difference word profile"
    two_groups = difference or a["view"] == OVERLAID_PROFILES_VIEW
    where = _recipe_text(a, words)
    options = _profile_options(a, measure, difference=difference)
    if two_groups:
        table = _two_group_table(
            a, words, fixations, measure, where=where, options=options
        )
    else:
        table = _cohort_table(a, words, measure, where, options)
    if options.min_readers > 1 or not difference:
        table = table.loc[table["enough"].eq(True)]
    return table


class _RecipeText(NamedTuple):
    """The text a profile recipe reads: its ID column, its ID and its screen."""

    field: str
    text_id: Any
    screen: Any


class _ProfileOptions(NamedTuple):
    """A profile recipe's aggregation, spread, normalization and minimum
    readers, checked."""

    agg: str
    spread: str | None
    normalization: str
    min_readers: int


def _cohort_table(
    a: Mapping[str, Any],
    words: pd.DataFrame,
    measure: Measure,
    where: _RecipeText,
    options: _ProfileOptions,
) -> pd.DataFrame:
    """A cohort profile recipe's table."""
    from .aggregation import cohort_word_profile

    version = _recipe_word_version(
        a.get("word_version"), words, where.field, where.text_id, where.screen
    )
    # Recipes without a separate spread threshold recorded both bounds
    # at the word's value for a single reader.
    spread_min = a.get("spread_min_readers", 1)
    if type(spread_min) is not int or spread_min not in (1, 2):
        raise ValueError("Unsupported minimum reader count for the spread band.")
    return cohort_word_profile(
        words,
        where.field,
        where.text_id,
        measure,
        agg=options.agg,
        spread=cast("str", options.spread),
        spread_min_readers=spread_min,
        normalize=options.normalization != "none",
        min_readers=options.min_readers,
        screen_id=where.screen,
        version=version,
    )


def _two_group_table(
    a: Mapping[str, Any],
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    measure: Measure,
    *,
    where: _RecipeText,
    options: _ProfileOptions,
) -> pd.DataFrame:
    """A difference or overlaid word profiles recipe's table."""
    from .aggregation import (
        group_word_difference,
        two_group_cohort_profiles,
        two_group_rows,
    )

    groups = a.get("groups")
    if not isinstance(groups, list) or len(groups) != 2:
        raise ValueError(f"A {a['view'].lower()} needs exactly two group definitions.")
    spec_a, spec_b = (_recipe_group(group, words, fixations) for group in groups)
    # Chosen over the two cohorts' readings, as the app chose it.
    version = _recipe_word_version(
        a.get("word_version"),
        two_group_rows(words, spec_a, spec_b),
        where.field,
        where.text_id,
        where.screen,
    )
    if a["view"] != OVERLAID_PROFILES_VIEW:
        return group_word_difference(
            words,
            where.field,
            where.text_id,
            measure,
            spec_a=spec_a,
            spec_b=spec_b,
            agg=options.agg,
            min_readers=options.min_readers,
            screen_id=where.screen,
            version=version,
        )
    # The labels name the chart's series: text from a file, kept link-free.
    label_a, label_b = (
        _figure_text(_object(group, "group").get("label"), "group label")
        for group in groups
    )
    return two_group_cohort_profiles(
        words,
        where.field,
        where.text_id,
        measure,
        spec_a=spec_a,
        spec_b=spec_b,
        agg=options.agg,
        spread=cast("str", options.spread),
        min_readers=options.min_readers,
        label_a=label_a,
        label_b=label_b,
        screen_id=where.screen,
        version=version,
    )


def _profile_options(
    a: Mapping[str, Any], measure: Measure, *, difference: bool
) -> _ProfileOptions:
    """The recipe's aggregation, spread, normalization and minimum readers,
    checked. Two groups' profiles are unnormalized, and a difference has no
    spread band."""
    from .aggregation import PROFILE_SPREADS

    agg, spread, norm, minimum = (
        a.get(k) for k in ("aggregation", "spread", "normalization", "min_readers")
    )
    if a["view"] in ("Difference word profile", OVERLAID_PROFILES_VIEW):
        if norm not in (None, "none") or (difference and spread is not None):
            raise ValueError(
                "Two groups' word profiles use unnormalized group values, and a "
                "difference has no spread band."
            )
        norm = "none"
    if agg not in ("mean", "median", "sum") or (
        not difference and spread not in PROFILE_SPREADS
    ):
        raise ValueError(
            "Unsupported aggregation or spread in the cohort profile recipe."
        )
    if norm not in ("none", "z-score per participant") or (
        measure.is_rate and norm != "none"
    ):
        raise ValueError("Unsupported normalization in the cohort profile recipe.")
    if type(minimum) is not int or minimum < 1:
        raise ValueError("Min participants per word must be a positive integer.")
    return _ProfileOptions(agg, spread, norm, minimum)


def _check_column_mapping(schema: object) -> None:
    """Raise ``ValueError`` unless ``schema`` maps each field to a source
    column, a list of them, or nothing. Its units and screen size are read
    with it (`data.declared_screen_size`)."""
    from ..dataio.data_fields import column_fields

    if any(
        v is not None
        and not isinstance(v, str)
        and not (isinstance(v, list) and all(isinstance(c, str) for c in v))
        for v in column_fields(_object(schema, "column mapping")).values()
    ):
        raise ValueError("A column mapping must name source columns.")


def _source_frames(
    words: TablesLike,
    fixations: TablesLike | None,
    raw_gaze: TablesLike | None,
    *,
    word_schema: dict[str, Any] | None,
    fixation_schema: dict[str, Any] | None,
    gaze_schema: dict[str, Any] | None,
) -> dict[TableKind, pd.DataFrame]:
    """The supplied source tables read as they were uploaded."""
    from ..dataio import data
    from ..dataio.caller_frames import as_dataframe
    from ..dataio.text_files import text_format

    frames = {}
    if fixations is not None:
        frames[TableKind.FIXATIONS] = as_dataframe(
            fixations,
            "fixations",
            kind="fixations",
            text_format=text_format(fixation_schema),
            plan_for=lambda header: data.identity_text_plan(
                header, fixation_schema, word_schema=word_schema
            ),
        )
    frames[TableKind.WORDS] = as_dataframe(
        words,
        "words",
        kind="words",
        text_format=text_format(word_schema),
        plan_for=lambda header: data.verbatim_text_plan(header, word_schema),
    )
    if raw_gaze is not None:
        frames[TableKind.RAW_GAZE] = as_dataframe(
            raw_gaze,
            "raw gaze",
            text_format=text_format(gaze_schema),
            plan_for=lambda header: data.identity_text_plan(
                header, gaze_schema, kind="raw_gaze"
            ),
        )
    return frames


def _derived_frames(
    frames: dict[TableKind, pd.DataFrame], recorded: object, extra: object
) -> dict[TableKind, Derived]:
    """``frames`` with the columns the recipe's own derive lines make (the
    lines the import screen applied), then those of the ``extra`` rules
    ``recipe --derive`` adds; the latter's are the columns each returned
    table records as derived."""
    from ..dataio.derive_rules import (
        check_all_used,
        derive_table,
        parse_derive,
    )

    try:
        recorded_rules = parse_derive(recorded)
    except ValueError as exc:
        raise ValueError(f"Invalid column derivation in the recipe: {exc}") from exc
    extra_rules = parse_derive(extra)
    first = {k: derive_table(f, k, recorded_rules) for k, f in frames.items()}
    for table in first.values():
        for missing in table.missed.values():
            raise ValueError(
                f"The recipe's column derivation needs {missing}, made from the "
                "file names when the table is read from files."
            )
    check_all_used(recorded_rules, first)
    second = {k: derive_table(t.frame, k, extra_rules) for k, t in first.items()}
    check_all_used(extra_rules, second)
    return second


def _frame(table: Derived | None) -> pd.DataFrame | None:
    return None if table is None else table.frame


def _filled_schema(
    schema: dict[str, Any] | None, table: Derived | None, kind: TableKind
) -> dict[str, Any] | None:
    """``schema`` with its empty IDs filled from the columns ``recipe
    --derive`` made, as ``load_scanpath_data(derive=…)`` fills them. The
    recipe's own lines fill nothing: the import screen mapped their columns
    already, and an ID left empty there was left empty on purpose."""
    from ..dataio.derive_rules import derived_schema

    if table is None or not table.columns:
        return schema
    return derived_schema(schema, table, str(kind))


def load_recipe_sources(
    recipe: Mapping[str, Any],
    words: TablesLike,
    fixations: TablesLike | None,
    raw_gaze: TablesLike | None = None,
    *,
    word_schema: dict[str, Any] | None = None,
    fixation_schema: dict[str, Any] | None = None,
    keep_columns: Iterable[str] | None = None,
    trial_screens_manifest: dict[str, Any] | None = None,
    derive: DeriveLike | None = None,
    screen_size: tuple[int, int] | None = None,
) -> tuple[ScanpathData, pd.DataFrame | None]:
    """Apply the recipe's upload mapping and wizard steps to the supplied
    source files. ``derive`` adds rules (``api.load_scanpath_data``'s) after
    the recipe's own derive lines; ``screen_size`` is
    ``api.load_scanpath_data``'s."""
    from .. import api
    from ..dataio.source_tables import AGGREGATE_STEP

    inputs = _object(_object(recipe, "recipe").get("inputs", {}), "inputs")
    schemas = _object(inputs.get("schemas", {}), "schemas")
    word_schema = word_schema if word_schema is not None else schemas.get("words")
    fixation_schema = (
        fixation_schema if fixation_schema is not None else schemas.get("fixations")
    )
    gaze_schema = schemas.get("raw_gaze")
    for schema in (word_schema, fixation_schema, gaze_schema):
        if schema is not None:
            _check_column_mapping(schema)
    steps = _list(inputs.get("steps", []), "steps")
    if any(s != AGGREGATE_STEP for s in steps):
        raise ValueError("Unsupported Words table preparation step in the recipe.")
    recorded = inputs.get("derive") or []
    recorded = [recorded] if isinstance(recorded, Mapping) else recorded
    if not isinstance(recorded, list):
        raise ValueError("Invalid column derivations in the recipe.")
    if recorded or derive:
        derived = _derived_frames(
            _source_frames(
                words,
                fixations,
                raw_gaze,
                word_schema=word_schema,
                fixation_schema=fixation_schema,
                gaze_schema=gaze_schema,
            ),
            recorded,
            derive,
        )
        words = derived[TableKind.WORDS].frame
        fixations = _frame(derived.get(TableKind.FIXATIONS))
        raw_gaze = _frame(derived.get(TableKind.RAW_GAZE))
        word_schema = _filled_schema(
            word_schema, derived.get(TableKind.WORDS), TableKind.WORDS
        )
        fixation_schema = _filled_schema(
            fixation_schema, derived.get(TableKind.FIXATIONS), TableKind.FIXATIONS
        )
        gaze_schema = _filled_schema(
            gaze_schema, derived.get(TableKind.RAW_GAZE), TableKind.RAW_GAZE
        )
    selection = _object(recipe.get("selection", {}), "selection")
    kept = set(_list(inputs.get("keep_columns", []), "keep_columns"))
    for key in ("word_fields", "fixation_fields"):
        kept.update(_list(selection.get(key, []), key))
    tables = api.load_scanpath_data(
        words,
        fixations,
        word_schema=word_schema,
        fixation_schema=fixation_schema,
        keep_columns=sorted(kept | set(keep_columns or ())),
        trial_screens_manifest=trial_screens_manifest,
        screen_size=screen_size,
        merge_character_boxes=AGGREGATE_STEP in steps,
    )
    samples = (
        api.load_raw_gaze(
            raw_gaze, raw_gaze_schema=gaze_schema, screen_size=screen_size
        )
        if raw_gaze is not None
        else None
    )
    return tables, samples


#: The figures a recipe's ``figure`` entry draws (``api.plot_corpus_figure``).
FIGURE_KINDS = (
    "overview",
    "ranked",
    "means",
    "profile",
    "distribution",
    "difference",
    "feature",
)


def _figure_text(value: object, what: str) -> str:
    from ..figures.corpus_style import safe_text

    return safe_text(value, what)


def _figure_switch(value: object, what: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"The recipe's figure {what} must be true or false.")
    return value


def _figure_size(value: object, what: str) -> int:
    if type(value) is not int or value <= 0:
        raise ValueError(f"The recipe's figure {what} must be a positive whole number.")
    return value


def _figure_colors(value: object, what: str) -> list[str]:
    from ..figures.settings_kinds import HEX_COLOR

    colors = cast("list[str]", _list(value, what))
    if not colors or not all(HEX_COLOR.fullmatch(c) for c in colors):
        raise ValueError(f"The recipe's figure {what} must be #rrggbb colors.")
    return colors


def _figure_labels(value: object, what: str) -> list[str]:
    labels = _list(value, what)
    if len(labels) != 2:
        raise ValueError(f"The recipe's figure {what} must name two groups.")
    return [_figure_text(label, what) for label in labels]


def _figure_kind(value: object, what: str) -> str:
    if value not in FIGURE_KINDS:
        raise ValueError(
            f"The recipe's figure {what} must be one of {', '.join(FIGURE_KINDS)}."
        )
    return cast("str", value)


#: Each of the figure entry's own settings and its reader.
_FIGURE_READERS: dict[str, Callable[[object, str], object]] = {
    "kind": _figure_kind,
    "measure_label": _figure_text,
    "series_col": _figure_text,
    "value_col": _figure_text,
    "as_percent": _figure_switch,
    "overview_spread": _figure_text,
    "colors": _figure_colors,
    "canvas_width": _figure_size,
    "base_font_size": _figure_size,
    "font_family": _figure_text,
    "group_labels": _figure_labels,
    "feature_label": _figure_text,
    "categorical": _figure_switch,
    "feature_line": _figure_text,
    "feature_jitter": _figure_switch,
    "row_label": _figure_text,
    "spread_label": _figure_text,
}


#: The figures whose ``series_col`` holds a group's ID on every row.
_GROUP_KINDS = ("overview", "ranked", "means")


def read_recipe_table(recipe: Mapping[str, Any], path: str | Path) -> pd.DataFrame:
    """The CSV a recipe was saved beside, a group summary's IDs read as
    text (``007`` stays ``007``)."""
    from ..dataio.data import ReadPlan, read_table

    figure = recipe.get("figure")
    series = figure.get("series_col") if isinstance(figure, Mapping) else None
    if isinstance(figure, Mapping) and figure.get("kind") in _GROUP_KINDS and series:
        columns = figure.get("columns")
        header = _object(recipe.get("result"), "result").get("headers")
        # The CSV's own name for the figure's group column, by position.
        if isinstance(columns, list) and isinstance(header, list) and series in columns:
            index = columns.index(series)
            series = header[index] if index < len(header) else series
        return read_table(path, plan=ReadPlan(identity=(str(series),)))
    return pd.read_csv(path)


def recipe_figure(
    recipe: Mapping[str, Any], table: pd.DataFrame
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """The recipe's table as its figure reads it, and the figure's
    ``api.plot_corpus_figure`` keyword arguments.

    ``table`` is the recipe's CSV, as downloaded or as `analysis_recipe_table`
    reproduced it under the dataset's column names: its columns are renamed to
    the ones the figure reads, in order. Raises ``ValueError`` when the recipe
    has no figure, or its figure has a setting the call does not take; the
    style options are checked by ``plot_corpus_figure``.
    """
    from ..figures.corpus_style import STYLE_FIELDS

    recipe = decode(ANALYSIS_RECIPE, recipe)
    if recipe.get("figure") is None:
        raise ValueError(
            "This recipe has no figure: its view draws no chart a recipe "
            "redraws, or an older version of Scanpath Studio saved it. Download "
            "the recipe again from Corpus Analysis."
        )
    figure = dict(_object(recipe["figure"], "figure"))
    columns = figure.pop("columns", None)
    if unknown := set(figure) - set(_FIGURE_READERS) - set(STYLE_FIELDS):
        raise ValueError(
            f"Unsupported figure setting(s) in the recipe: {', '.join(sorted(unknown))}."
        )
    if "kind" not in figure:
        raise ValueError("The recipe's figure needs its kind.")
    kwargs = {
        name: _FIGURE_READERS[name](value, name.replace("_", " "))
        if name in _FIGURE_READERS
        else value
        for name, value in figure.items()
    }
    if columns is not None:
        columns = _list(columns, "figure columns")
        if len(columns) != len(table.columns):
            raise ValueError(
                f"The figure reads {len(columns)} columns; the table has "
                f"{len(table.columns)}. Supply the CSV the recipe was saved beside."
            )
        table = table.set_axis(columns, axis="columns")
    return table, kwargs
