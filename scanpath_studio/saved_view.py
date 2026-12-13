"""Resolve a saved figure against the tables supplied to a script or the CLI."""

from __future__ import annotations

import contextlib
import json
import warnings
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from functools import cached_property
from pathlib import Path
from typing import Any

import pandas as pd

from .constants import (
    BUILTIN_SHOWN_NAMES,
    DEMO_CHOICE,
    EXAMPLE_CHOICE,
    builtin_token,
    preprocessing_enabled,
)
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
from .multipart import DatasetCanvas
from .settings_document import PORTABLE_FIELDS, read_document, with_demo_screen
from .view_request import CompareTarget, ViewRequest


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

    def figure_options(self, overrides: dict[str, Any], mode: Mode) -> dict[str, Any]:
        """Apply explicit settings over the saved view, including each side's own style."""
        from . import api

        expanded = api._expand_palette(overrides, comparing=mode.compares)
        supported = api.figure_options(mode.builder).keys() | overrides.keys()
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
        from . import column_names
        from .data import preprocess_fixation_stage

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
        patterns = {
            name: pattern
            for name, pattern in self.patterns.items()
            if not (same_reading and name in self.resolved_text)
        }
        if not any(patterns.values()) and not self.image_alignment:
            return view
        from . import api, column_names
        from .export import pattern_fields, render_pattern

        word_rows = column_names.to_canonical_frame(words)
        fix_rows = column_names.to_canonical_frame(fixations)
        page_words, page_fix, pid, tid, _ = api._select_part(
            word_rows,
            fix_rows,
            self.participant or None,
            self.trial or None,
            self.screen,
            raw_gaze=column_names.to_canonical_frame(raw_gaze),
            positions_needed=False,
        )
        b = self.compare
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
        options = self.settings.copy()
        if self.image_alignment and options.get("show_stimulus_image"):
            self._place_pages(options, page_words, page_fix, word_rows, fix_rows)
        return replace(view, settings=options, **text)

    def _place_pages(
        self,
        options: dict[str, Any],
        page_words: pd.DataFrame,
        page_fix: pd.DataFrame,
        words: pd.DataFrame,
        fixations: pd.DataFrame,
    ) -> None:
        from . import api
        from .plots import reading_stimulus_image, stimulus_image_settings

        second = self.compare
        split = (
            self.mode is Mode.COMPARISON
            and second is not None
            and second.layout != "overlay"
        )
        use_b = second is not None and not split and second.compare_stimulus == "b"
        slots = {} if use_b else {"": (page_words, page_fix)}
        if second and not second.dataset and (split or use_b):
            b_words, b_fix, *_ = api._select_part(
                words,
                fixations,
                second.participant,
                second.trial,
                second.screen,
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
        from .datasets import download_sample_data

        download_sample_data()
    return with_demo_screen(selection, demo=demo)


@dataclass(frozen=True)
class _SavedDatasets:
    """How the dataset names in a settings file read here.

    A file names a built-in source by its token or by the name the app showed
    when it was saved (`constants.builtin_token`). A dataset saved on this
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
        from .persistence import stored_dataset_names

        return stored_dataset_names()

    def is_demo(self, name: object) -> bool:
        """Whether ``name`` is the sample data."""
        return builtin_token(name, lambda: self.own) == DEMO_CHOICE

    def is_example(self, name: object) -> bool:
        """Whether ``name`` is the example study."""
        return builtin_token(name, lambda: self.own) == EXAMPLE_CHOICE

    def shown(self, name: object) -> str:
        """``name`` as the app lists that dataset now: a built-in source's
        token or earlier shown name becomes its `BUILTIN_SHOWN_NAMES` entry,
        so ``{dataset_name}`` expands as it does in the app."""
        text = str(name or "")
        return BUILTIN_SHOWN_NAMES.get(builtin_token(text, lambda: self.own), text)


def _saved_target(
    selection: dict[str, Any],
    names: _SavedDatasets,
    text: dict[str, Any],
    mode: Mode,
) -> tuple[CompareTarget | None, tuple[int, int] | None]:
    if not mode.compares:
        return None, None
    other = _object(selection.get("compare"), "selection.compare")
    if any(other.get(key) in (None, "") for key in ("participant_id", "trial_id")):
        raise ValueError(
            "The saved comparison needs a participant and trial for scanpath B."
        )
    dataset = str(other.get("source") or "")
    other, _ = _with_demo_screen(other, demo=names.is_demo(dataset or names.source))
    labels = text.get("labels")
    return CompareTarget(
        participant=str(other["participant_id"]),
        trial=str(other["trial_id"]),
        screen=other.get("screen_id"),
        dataset=names.shown(dataset),
        labels=tuple(labels) if isinstance(labels, list) and len(labels) == 2 else None,
        canvas=_saved_canvas(other.get("canvas_px")),
    ), _window(other)


def _replay_labels(
    selection: dict[str, Any],
    second: dict[str, Any],
    names: _SavedDatasets,
    styles: object,
    other: CompareTarget | None,
) -> tuple[ReplayLabel, ...]:
    second, _ = _with_demo_screen(
        second, demo=names.is_demo(second.get("source") or names.source)
    )
    return tuple(
        ReplayLabel(
            pattern=str(_object(styles[i], "compare style").get("label_pattern") or "")
            if isinstance(styles, list) and i < len(styles)
            else "",
            text=other.labels[i] if other and other.labels else None,
            reading=(
                str(side.get("participant_id", "")),
                str(side.get("trial_id", "")),
            ),
            screen=side.get("screen_id") or None,
            window=_window(side),
            dataset=names.shown(side.get("source") or names.source),
        )
        for i, side in enumerate((selection, second))
    )


def _saved_styles(styles: object, mode: Mode, flags: object) -> dict[str, object]:
    from .plots import SideStyle

    if not mode.compares or not isinstance(styles, list):
        return {}
    options: dict[str, object] = {}
    for side, raw in zip(("style_a", "style_b"), styles, strict=False):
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
    from .api import figure_options

    allowed = figure_options(mode.builder).keys() & PORTABLE_FIELDS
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
    if not options.get("show_stimulus", True):
        result.update(show_word_labels=False, show_stimulus_image=False)
    result.update(_saved_styles(styles, mode, options.get("fixation_flags")))
    if not result.get("illustration_reasons"):
        result.pop("illustration_reasons", None)
    return result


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
            json.loads(Path(settings).read_bytes())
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
    original_b = (
        _object(selection.get("compare"), "selection.compare") if mode.compares else {}
    )
    if trial_b is not None:
        selection = {
            **selection,
            "compare": {
                **original_b,
                "canvas_px": original_b.get("canvas_px")
                if trial_b
                == (
                    str(original_b.get("participant_id")),
                    str(original_b.get("trial_id")),
                )
                else None,
                "participant_id": trial_b[0],
                "trial_id": trial_b[1],
            },
        }
    text = _object(document.get("figure_text"), "figure_text")
    other, window_b = _saved_target(selection, names, text, mode)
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
    styles = document.get("compare")
    size = _saved_canvas(document.get("canvas_px"))
    rendered_canvas = _saved_canvas(rendered.get("canvas_px"))
    editor_canvas = (
        DatasetCanvas(*size)
        if size and (rendered_canvas or document.get("app"))
        else None
    )
    return SavedView(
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
        settings=_saved_options(options, mode, styles),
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
        and original_b.get("trial_id") not in (None, "")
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
