"""Resolve a saved figure against the tables supplied to a script or the CLI."""

from __future__ import annotations

import contextlib
import warnings
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import cached_property
from pathlib import Path
from typing import Any, cast

import pandas as pd

from ..dataio.multipart import DatasetCanvas
from ..shared import documents
from ..shared.constants import (
    BUILTIN_SHOWN_NAMES,
    DEMO_CHOICE,
    EXAMPLE_CHOICE,
    builtin_source,
    preprocessing_enabled,
)
from ..shared.session_keys import SELECTION_STATE_KEYS
from .compared_readings import (
    COMPARED,
    ComparedReading,
    CompareScanpath,
    read_compared,
)
from .figure_defaults import expand_palette
from .figure_defaults import figure_options as builder_options
from .figure_fields import (
    BY_NAME,
    Color,
    Column,
    Many,
    Number,
    Pair,
    Switch,
    Text,
    fixation_window,
    parse,
    parse_text,
)
from .figure_mode import Mode
from .settings_document import PORTABLE_FIELDS, read_document, with_demo_screen
from .view_request import Comparison, ViewRequest


@dataclass(frozen=True)
class ReplayLabel:
    """A saved legend label and the reading for which its text was rendered."""

    pattern: str
    text: str | None
    reading: tuple[str, str]
    screen: str | None
    window: tuple[int, int] | None
    dataset: str

    def render(
        self,
        ids: tuple[str, str],
        tables: tuple[pd.DataFrame | None, pd.DataFrame | None],
        *,
        screen: str | None,
        window: tuple[int, int] | None,
        dataset: str,
    ) -> str:
        from .export import reading_label

        if self.text is not None and (ids, screen, window, dataset) == (
            self.reading,
            self.screen,
            self.window,
            self.dataset,
        ):
            return self.text
        return reading_label(self.pattern, *ids, *tables, dataset_name=dataset)


@dataclass(frozen=True)
class SavedView(ViewRequest):
    """A view plus the editor choices that need the reading's data to resolve."""

    requested_comparison: bool = False
    preprocessing: dict[str, Any] = field(default_factory=dict)
    #: The saved dataset's name, as the app lists that dataset now.
    dataset_name: str = ""
    #: Whether the saved dataset is the sample data (`DEMO_CHOICE`).
    sample: bool = False
    #: Whether the saved dataset is the example study (`EXAMPLE_CHOICE`).
    example: bool = False
    patterns: dict[str, str] = field(default_factory=dict)
    replay_labels: tuple[ReplayLabel, ...] = ()
    original_reading: tuple[str, str, str | None] = ("", "", None)
    editor_canvas: DatasetCanvas | None = None
    resolved_text: frozenset[str] = frozenset()
    image_alignment: dict[str, float] = field(default_factory=dict)
    #: C's and D's label patterns, aligned with ``compare.extras``: their
    #: legend names where the file does not hold the names the app drew.
    extra_patterns: tuple[str, ...] = ()

    def figure_options(self, overrides: dict[str, Any], mode: Mode) -> dict[str, Any]:
        """Apply explicit settings over the saved view, including each side's own style."""
        expanded = expand_palette(overrides, comparing=mode.compares)
        supported = builder_options(mode.builder).keys() | overrides.keys()
        options = {
            **self.settings,
            **{key: value for key, value in expanded.items() if key in supported},
        }
        for side in ("style_a", "style_b"):
            if isinstance(style := expanded.get(side), dict):
                options[side] = {**(self.settings.get(side) or {}), **style}
        return options

    def prepare_fixations(
        self, words: pd.DataFrame, fixations: pd.DataFrame
    ) -> tuple[pd.DataFrame, pd.DataFrame]:
        if not self.preprocessing.get("enabled"):
            return fixations, pd.DataFrame()
        if not preprocessing_enabled():
            warnings.warn(
                "This file requests experimental preprocessing. It is disabled. Set SCANPATH_EXPERIMENTAL=1 to apply it.",
                UserWarning,
                stacklevel=2,
            )
            return fixations, pd.DataFrame()
        from ..dataio import column_names
        from ..dataio.data import preprocess_fixation_stage

        prepared, report = preprocess_fixation_stage(
            column_names.to_canonical_frame(words),
            column_names.to_canonical_frame(fixations),
            self.preprocessing,
        )
        names = column_names.frame_names(fixations)
        if names:
            prepared = column_names.attach(prepared, *names)
        return prepared, report

    def resolve(
        self,
        words: pd.DataFrame,
        fixations: pd.DataFrame,
        raw_gaze: pd.DataFrame | None = None,
    ) -> SavedView:
        """Render older text patterns and apply image nudges to a dataset-owned page."""
        same_reading = (
            self.participant,
            self.trial,
            self.screen,
        ) == self.original_reading
        view = (
            self
            if same_reading or self.editor_canvas is None
            else replace(self, canvas=self.editor_canvas)
        )
        if not same_reading:
            # The items picked by hand belong to the reading the file was saved on.
            view = replace(
                view,
                settings={
                    name: value
                    for name, value in view.settings.items()
                    if name not in SELECTION_STATE_KEYS
                },
            )
        view = view._with_extra_labels(words, fixations)
        patterns = {
            name: pattern
            for name, pattern in self.patterns.items()
            if not (same_reading and name in self.resolved_text)
        }
        if not any(patterns.values()) and not self.image_alignment:
            return view
        from ..dataio import caller_frames, column_names
        from .export import pattern_fields, render_pattern

        word_rows = column_names.to_canonical_frame(words)
        fix_rows = column_names.to_canonical_frame(fixations)
        page_words, page_fix, pid, tid, _ = caller_frames.select_part(
            word_rows,
            fix_rows,
            self.participant or None,
            self.trial or None,
            self.screen,
            raw_gaze=column_names.to_canonical_frame(raw_gaze),
            positions_needed=False,
        )
        b = self.compare.b if self.compare else None
        fields = pattern_fields(
            pid,
            tid,
            page_words,
            page_fix,
            self.settings,
            dataset_name=self.dataset_name,
            compare_row={
                "participant_id": b.participant,
                "trial_id": b.trial,
                "dataset_name": b.dataset or self.dataset_name,
            }
            if b
            else None,
        )
        text = {
            name: render_pattern(pattern, fields) for name, pattern in patterns.items()
        }
        options = view.settings.copy()
        if self.image_alignment and options.get("show_stimulus_image"):
            self._place_pages(options, page_words, page_fix, word_rows, fix_rows)
        return replace(view, settings=options, **text)

    def _with_extra_labels(
        self, words: pd.DataFrame, fixations: pd.DataFrame
    ) -> SavedView:
        """C's and D's legend names from their label patterns, rendered on
        each reading's own rows as the app renders them."""
        target = self.compare
        if target is None or not any(
            reading.label is None and pattern
            for reading, pattern in zip(
                target.extras, self.extra_patterns, strict=False
            )
        ):
            return self
        from ..dataio import caller_frames, column_names
        from .export import reading_label

        word_rows = column_names.to_canonical_frame(words)
        fix_rows = column_names.to_canonical_frame(fixations)
        extras = []
        for reading, pattern in zip(target.extras, self.extra_patterns, strict=True):
            if reading.label is None and pattern and not reading.dataset:
                page_words, page_fix, *_ = caller_frames.select_part(
                    word_rows,
                    fix_rows,
                    reading.participant,
                    reading.trial,
                    reading.screen,
                    positions_needed=False,
                )
                if reading.window and "order_in_trial" in page_fix:
                    page_fix = page_fix[
                        page_fix["order_in_trial"].between(*reading.window)
                    ]
                reading = replace(
                    reading,
                    label=reading_label(
                        pattern,
                        *reading.ids,
                        page_words,
                        page_fix,
                        dataset_name=self.dataset_name,
                    ),
                )
            extras.append(reading)
        return replace(self, compare=replace(target, extras=tuple(extras)))

    def _place_pages(
        self,
        options: dict[str, Any],
        page_words: pd.DataFrame,
        page_fix: pd.DataFrame,
        words: pd.DataFrame,
        fixations: pd.DataFrame,
    ) -> None:
        from ..dataio import caller_frames
        from .plots import reading_stimulus_image, stimulus_image_settings

        second = self.compare
        split = (
            self.mode is Mode.COMPARISON
            and second is not None
            and second.layout != "overlay"
        )
        use_b = second is not None and not split and second.compare_stimulus == "b"
        slots = {} if use_b else {"": (page_words, page_fix)}
        if second and not second.b.dataset and (split or use_b):
            b_words, b_fix, *_ = caller_frames.select_part(
                words,
                fixations,
                second.b.participant,
                second.b.trial,
                second.b.screen,
                positions_needed=False,
            )
            slots["_b" if split else ""] = (b_words, b_fix)
        for suffix, rows in slots.items():
            page = reading_stimulus_image(*rows)
            if page:
                placement = stimulus_image_settings(
                    {"show_stimulus_image": True, **self.image_alignment}, page[1], page
                )
                options.update(
                    {
                        f"{key}{suffix}": placement[key]
                        for key in (
                            "background_image",
                            "background_image_size",
                            "background_image_origin",
                        )
                    }
                )


def _object(value: object, name: str) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"The settings file's {name} must be an object.")
    return value


def _number(value: object, name: str) -> float:
    """A saved option that must be a number, as ``float`` reads it."""
    if isinstance(value, (int, float, str)):
        with contextlib.suppress(ValueError, OverflowError):
            return float(value)
    raise ValueError(f"The settings file's {name} must be a number.")


def _window(selection: Mapping[str, object]) -> tuple[int, int] | None:
    window = selection.get("fixation_window")
    return fixation_window(window) if window is not None else None


def _font_size(options: Mapping[str, object]) -> int:
    value = options.get("base_font_size", 16)
    if type(value) is not int or value < 1:
        raise ValueError("base_font_size needs a positive integer.")
    return value


def _saved_canvas(value: object) -> tuple[int, int] | None:
    if value is None:
        return None
    size = _object(value, "canvas_px")
    width, height = size.get("width"), size.get("height")
    if type(width) is not int or type(height) is not int or min(width, height) < 1:
        raise ValueError("The saved canvas needs a positive integer width and height.")
    return width, height


def _with_demo_screen(
    selection: dict[str, Any], *, demo: bool
) -> tuple[dict[str, Any], int]:
    """`with_demo_screen`, with the sample data downloaded first when the shift
    is counted on its fixations: a demo reading that names no screen."""
    if (
        demo
        and selection.get("screen_id") in (None, "")
        and selection.get("trial_id") not in (None, "")
    ):
        from ..dataio.datasets import download_sample_data

        download_sample_data()
    return with_demo_screen(selection, demo=demo)


@dataclass(frozen=True)
class _SavedDatasets:
    """How the dataset names in a settings file read here.

    A file names a built-in source by its token or by the name the app showed
    when it was saved (`constants.builtin_source`). A dataset saved on this
    computer under that name is the user's own, and then the name means it:
    ``own`` holds the names their datasets are listed under.
    """

    #: The file's ``data_source``: scanpath A's dataset, and B's unless B
    #: names its own.
    source: object

    @cached_property
    def own(self) -> frozenset[str]:
        """The names the datasets saved on this computer are listed under.

        Read from the saved work at most once, and only when a name in the
        file is one a built-in source goes by.
        """
        from ..dataio.persistence import stored_dataset_names

        return stored_dataset_names()

    def is_demo(self, name: object) -> bool:
        """Whether ``name`` is the sample data."""
        return builtin_source(name, lambda: self.own) == DEMO_CHOICE

    def is_example(self, name: object) -> bool:
        """Whether ``name`` is the example study."""
        return builtin_source(name, lambda: self.own) == EXAMPLE_CHOICE

    def shown(self, name: object) -> str:
        """``name`` as the app lists that dataset now: a built-in source's
        token or earlier shown name becomes its `BUILTIN_SHOWN_NAMES` entry,
        so ``{dataset_name}`` expands as it does in the app."""
        text = str(name or "")
        source = builtin_source(text, lambda: self.own)
        return text if source is None else BUILTIN_SHOWN_NAMES[source]


def _saved_target(
    compared: tuple[ComparedReading, ...],
    names: _SavedDatasets,
    text: dict[str, Any],
    mode: Mode,
) -> tuple[Comparison | None, tuple[int, int] | None]:
    if not mode.compares:
        return None, None
    second = compared[0] if compared else None
    if second is None or not second.named:
        raise ValueError(
            "The saved comparison needs a participant and trial for scanpath B."
        )
    _refuse_problems(second)
    labels = text.get("labels")
    return Comparison(
        b=ComparedReading(
            second.participant,
            second.trial,
            screen=second.screen,
            dataset=names.shown(second.dataset) if second.dataset else None,
            canvas=second.canvas,
        ),
        labels=tuple(labels) if isinstance(labels, list) and len(labels) == 2 else None,
    ), second.window


def _refuse_problems(reading: ComparedReading) -> None:
    """Refuse a reading whose entry held a value that cannot be read."""
    if "canvas" in reading.problems:
        raise ValueError("The saved canvas needs a positive integer width and height.")
    if "fixation window" in reading.problems:
        raise ValueError(
            f"Scanpath {reading.letter}'s fixation_window needs two whole indices, "
            "the first no later than the second."
        )
    if "dataset" in reading.problems:
        raise ValueError(f"Scanpath {reading.letter}'s source needs text.")


def _saved_extras(
    compared: tuple[ComparedReading, ...],
    names: _SavedDatasets,
    styles: dict[str, object],
    text: dict[str, Any],
) -> tuple[ComparedReading, ...]:
    """Scanpaths C and D, each with its own style and its legend name as the
    app drew it (``figure_text.extra_labels``)."""
    labels = text.get("extra_labels")
    extras = []
    for position, reading in enumerate(compared[1:]):
        if not reading.named:
            break
        _refuse_problems(reading)
        label = (
            labels[position]
            if isinstance(labels, list)
            and position < len(labels)
            and isinstance(labels[position], str)
            else None
        )
        extras.append(
            replace(
                reading,
                dataset=names.shown(reading.dataset) if reading.dataset else None,
                style=styles.get(f"style_{reading.letter.lower()}") or None,
                label=label or None,
            )
        )
    return tuple(extras)


def drawable_extras(
    target: Comparison, *, with_tables: Collection[str] = ()
) -> tuple[ComparedReading, ...]:
    """The saved C and D a script draws: those of A's own dataset, and those
    of another whose letter is in ``with_tables`` (its tables were given). Any
    other is left out, with a warning."""
    drawn = []
    for reading in target.extras:
        if not reading.dataset or reading.letter in with_tables:
            drawn.append(reading)
            continue
        suffix = reading.letter.lower()
        warnings.warn(
            f"Scanpath {reading.letter} comes from another dataset "
            f"({reading.dataset}), so it is left out; pass its tables as "
            f"words_{suffix} / fixations_{suffix} to draw it.",
            UserWarning,
            stacklevel=3,
        )
    return tuple(drawn)


def extra_scanpaths(
    readings: Sequence[ComparedReading], *, animates: bool
) -> list[CompareScanpath]:
    """``extra_scanpaths`` for `api.compare_scanpaths` /
    `api.animate_scanpath`: scanpaths C and D, looked up in A's dataset until
    a caller gives one its own dataset's tables. A co-animation takes each
    reading's fixation flags apart from its look."""
    scanpaths = []
    for reading in readings:
        style = dict(reading.style or {})
        flags = style.pop("fixation_flags", None) if animates else None
        scanpaths.append(
            CompareScanpath(
                trial=reading.ids,
                screen=reading.screen,
                style=style or None,
                label=reading.label,
                fix_index_range=reading.window,
                fixation_flags=cast("dict[str, object] | None", flags),
            )
        )
    return scanpaths


def _with_demo_b(selection: dict[str, Any], names: _SavedDatasets) -> dict[str, Any]:
    """``selection``, a bundled-demo B that names no screen opening its
    paragraph (`_with_demo_screen`)."""
    entries = selection.get(COMPARED)
    if not (isinstance(entries, list) and entries and isinstance(entries[0], dict)):
        return selection
    second, _ = _with_demo_screen(
        entries[0], demo=names.is_demo(entries[0].get("source") or names.source)
    )
    return {**selection, COMPARED: [second, *entries[1:]]}


def _replay_labels(
    selection: dict[str, Any],
    second: ComparedReading | None,
    names: _SavedDatasets,
    styles: object,
    other: Comparison | None,
) -> tuple[ReplayLabel, ...]:
    sides = [
        (
            (
                str(selection.get("participant_id", "")),
                str(selection.get("trial_id", "")),
            ),
            selection.get("screen_id") or None,
            _window(selection),
            selection.get("source"),
        ),
        (
            second.ids if second else ("", ""),
            second.screen if second else None,
            second.window if second else None,
            second.dataset if second else None,
        ),
    ]
    return tuple(
        ReplayLabel(
            pattern=str(_object(styles[i], "compare style").get("label_pattern") or "")
            if isinstance(styles, list) and i < len(styles)
            else "",
            text=other.labels[i] if other and other.labels else None,
            reading=reading,
            screen=screen,
            window=window,
            dataset=names.shown(source or names.source),
        )
        for i, (reading, screen, window, source) in enumerate(sides)
    )


def _saved_styles(styles: object, mode: Mode, flags: object) -> dict[str, object]:
    from .plots import SideStyle

    if not mode.compares or not isinstance(styles, list):
        return {}
    options: dict[str, object] = {}
    for side, raw in zip(
        ("style_a", "style_b", "style_c", "style_d"), styles, strict=False
    ):
        values = _object(raw, side)
        style = {
            k: v
            for k, v in values.items()
            if k in SideStyle.__dataclass_fields__ and v not in ("", None)
        }
        if "saccade_style" in style:
            style["saccade_style"] = parse("saccade_style", style["saccade_style"])
        if isinstance(flags, dict) and isinstance(style.get("fixation_flags"), dict):
            # Released files saved the shared marker with A and only B's
            # classification rules with B. Merge the appearance by category.
            style["fixation_flags"] = {
                name: {
                    **{
                        k: v
                        for k, v in _object(flags.get(name), name).items()
                        if k in ("symbol", "color")
                    },
                    **_object(rule, name),
                }
                for name, rule in style["fixation_flags"].items()
            }
        if mode.animates:
            style.pop("saccade_classes", None)
        if side == "style_b" and mode.animates and "fixation_flags" in style:
            options["fixation_flags_b"] = style["fixation_flags"]
        options[side] = style
    return options


def _saved_field(name: str, value: object) -> object:
    """Validate JSON values before passing them to a figure builder."""
    if value is None:
        return None
    match BY_NAME.get(name):
        case Switch() if not isinstance(value, bool):
            raise ValueError(f"{name} needs true or false.")
        case Number():
            return parse_text(name, str(value))
        case Pair():
            if not isinstance(value, list) or len(value) != 2:
                raise ValueError(f"{name} needs a pair of numbers.")
            return tuple(parse_text(name, str(bound)) for bound in value)
        case Many() if not isinstance(value, list) or not all(
            isinstance(item, str) for item in value
        ):
            raise ValueError(f"{name} needs a list of names.")
        case Column() | Color() | Text() if not isinstance(value, str):
            raise ValueError(f"{name} needs text.")
    return parse(name, value)


def _saved_options(
    options: dict[str, Any], mode: Mode, styles: object
) -> dict[str, Any]:
    allowed = builder_options(mode.builder).keys() & PORTABLE_FIELDS
    result = {key: _saved_field(key, options[key]) for key in allowed if key in options}
    if "legend_layout" in options:
        result["legend_layout"] = options["legend_layout"]
    # Auto editors keep the last manual number in a file. The builder takes
    # None for Auto, including on a trial whose data has a different range.
    for key, auto in (
        ("heatmap_sigma_px", "heatmap_sigma_auto"),
        ("heatmap_opacity", "heatmap_opacity_auto"),
        ("coordinate_grid_spacing", "coordinate_grid_auto"),
        ("crop_margin", "crop_margin_auto"),
    ):
        if key in allowed and options.get(auto) is True:
            result[key] = None
    # A chart axis's title is typed text (blank: the field's name) behind its
    # own switch; the builder takes "" for a hidden title and None for the
    # field's name.
    for key in ("x_axis_title", "y_axis_title"):
        if key in allowed and (key in result or f"show_{key}" in options):
            shown = options.get(f"show_{key}", True) is not False
            result[key] = (result.get(key) or None) if shown else ""
    if not options.get("show_stimulus", True):
        result.update(show_word_labels=False, show_stimulus_image=False)
    result.update(
        {
            side: style
            for side, style in _saved_styles(
                styles, mode, options.get("fixation_flags")
            ).items()
            if side not in ("style_c", "style_d")
        }
    )
    if not result.get("illustration_reasons"):
        result.pop("illustration_reasons", None)
    return result


def _saved_picked(selection: Mapping[str, object], mode: Mode) -> dict[str, Any]:
    """The fixations and words picked in the saved reading, which only its
    still figure marks."""
    if mode is not Mode.STATIC:
        return {}
    return {
        name: _saved_field(name, selection[name])
        for name in SELECTION_STATE_KEYS
        if selection.get(name)
    }


def read_view(
    settings: str | Path | Mapping[str, object],
    *,
    mode: Mode | None = None,
    trial_b: tuple[str, str] | None = None,
    animate: bool = False,
) -> SavedView:
    """Decode an app or bundle settings file without opening any referenced data."""
    try:
        payload = (
            documents.loads(Path(settings).read_bytes())
            if isinstance(settings, (str, Path))
            else settings
        )
    except RecursionError:
        raise ValueError("The settings file is nested too deeply to read.") from None
    notes: list[str] = []
    document = read_document(payload, notes)
    for note in notes:
        warnings.warn(note, UserWarning, stacklevel=2)
    options = _object(document.get("settings"), "settings")
    selection = _object(document.get("selection"), "selection")
    if not options and not selection:
        raise ValueError("The file contains no figure settings or selected reading.")
    names = _SavedDatasets(document.get("data_source"))
    selection, _ = _with_demo_screen(selection, demo=names.is_demo(names.source))
    rendered = _object(document.get("rendered_view"), "rendered_view")
    recorded_mode = Mode(str(rendered.get("mode", document.get("mode", "static"))))
    mode = mode or recorded_mode
    if animate:
        mode = Mode.from_flags(animate=True, compare=mode.compares)
    if not mode.compares:
        selection = {k: v for k, v in selection.items() if k != COMPARED}
    original = read_compared(_with_demo_b(selection, names))
    original_b = original[0] if original else None
    if trial_b is not None:
        entries = selection.get(COMPARED)
        first = entries[0] if isinstance(entries, list) and entries else None
        first = first if isinstance(first, dict) else {}
        same = original_b is not None and tuple(map(str, trial_b)) == original_b.ids
        selection = {
            **selection,
            COMPARED: [
                {
                    **first,
                    "canvas_px": first.get("canvas_px") if same else None,
                    "participant_id": trial_b[0],
                    "trial_id": trial_b[1],
                },
                *(entries[1:] if isinstance(entries, list) else ()),
            ],
        }
    compared = read_compared(_with_demo_b(selection, names))
    text = _object(document.get("figure_text"), "figure_text")
    styles = document.get("compare")
    other, window_b = _saved_target(compared, names, text, mode)
    if other is not None:
        other = replace(
            other,
            extras=_saved_extras(
                compared,
                names,
                _saved_styles(styles, mode, options.get("fixation_flags")),
                text,
            ),
        )
    if other is not None:
        other = replace(
            other,
            layout=str(
                parse(
                    "layout", rendered.get("layout", options.get("layout", "overlay"))
                )
            ),
            compare_stimulus=str(
                parse(
                    "compare_stimulus",
                    rendered.get(
                        "compare_stimulus", options.get("compare_stimulus", "both")
                    ),
                )
            ),
        )
    algorithm = options.get("drift_correction", "off")
    screen_id = selection.get("screen_id")
    screen = str(screen_id) if screen_id not in (None, "") else None
    size = _saved_canvas(document.get("canvas_px"))
    rendered_canvas = _saved_canvas(rendered.get("canvas_px"))
    editor_canvas = (
        DatasetCanvas(*size)
        if size and (rendered_canvas or document.get("app"))
        else None
    )
    return SavedView(
        extra_patterns=tuple(
            str(styles[reading.slot].get("label_pattern") or "")
            if isinstance(styles, list)
            and reading.slot < len(styles)
            and isinstance(styles[reading.slot], dict)
            else ""
            for reading in other.extras
        )
        if other is not None
        else (),
        replay_labels=_replay_labels(selection, original_b, names, styles, other)
        if mode.compares
        else (),
        requested_comparison=Mode(str(document.get("mode", "static"))).compares,
        preprocessing=_object(document.get("preprocessing"), "preprocessing"),
        dataset_name=names.shown(names.source),
        sample=names.is_demo(names.source),
        example=names.is_example(names.source),
        original_reading=(
            str(selection.get("participant_id", "")),
            str(selection.get("trial_id", "")),
            screen,
        ),
        resolved_text=frozenset(text),
        patterns={
            name: str(options.get(f"{name}_pattern") or "")
            for name in ("title", "caption")
            if options.get(f"show_{name}", False)
        },
        image_alignment={
            key: _number(options[key], key)
            for key, default in (
                ("stimulus_image_scale", 1),
                ("stimulus_image_offset_x", 0),
                ("stimulus_image_offset_y", 0),
            )
            if key in options and options[key] != default
        },
        mode=mode,
        settings={
            **_saved_options(options, mode, styles),
            **_saved_picked(selection, mode),
        },
        participant=str(selection.get("participant_id", "")),
        trial=str(selection.get("trial_id", "")),
        screen=screen,
        editor_canvas=editor_canvas,
        canvas=rendered_canvas or editor_canvas or size,
        base_font_size=_font_size(options),
        font_family=str(options.get("font_family") or ""),
        font_named=bool(options.get("font_family")),
        illustration_label=str(options.get("illustration_label", "auto")).lower(),
        title=str(text.get("title") or ""),
        caption=str(text.get("caption") or ""),
        fix_index_range=_window(selection),
        # A captured comparison has two independent sliders. A single
        # reading promoted to a comparison keeps the API’s shared window.
        fix_index_range_b="all"
        if mode is Mode.COMPARISON
        and recorded_mode.compares
        and original_b is not None
        and bool(original_b.trial)
        and window_b is None
        else window_b,
        compare=other,
        drift_correction=None
        if str(algorithm).lower() in {"off", "none"}
        else str(algorithm),
        drift_connectors=bool(options.get("drift_connectors")),
        autoplay=bool(options.get("autoplay", True)),
        playback_speed=_number(options.get("playback_speed", 1.0), "playback_speed"),
    )
