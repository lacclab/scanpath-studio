"""A link that opens a local app on one dataset, reading and figure.

`api.app_link` and ``scanpath-studio open`` write it. A script names the
figure in the API's own vocabulary — the keywords `api.plot_scanpath` takes —
and the app reads a link in the rail's: session keys behind URL params. This
module is the translation, figure keyword → the session keys the rail would
hold for it (:func:`options_state`), after which the Share → Link writer's own
sweep (`settings_params`) spells the params. So a link written here
and one copied from 🔗 Share are the same link for the same view, and the reader
(`url_state.apply_url_preset`) needs nothing new.

The way back for a figure the app draws — session keys → figure keywords — is
the app's own (`controls._collect_viz_settings` →
`rail_settings.build_figure_settings`). :func:`state_options` is the way back
for the code Share → Code writes to open the app: the keywords that name the
rail as it is set, whether or not the figure draws with each.
`tests/test_app_link.py` holds the two to each other; `tests/test_properties.py`
holds that every session key a link carries is the one the reader seeds.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from ..dataio.corpora import LINK_TOKENS, PUBLIC_DATASET_NAMES
from ..dataio.item_annotations import chosen_tags
from ..shared.constants import (
    AUTHOR_CHOICE,
    BUILTIN_SHOWN_NAMES,
    DEMO_CHOICE,
    HEBREW_SAMPLE_CHOICE,
    MANUAL_SAMPLE_CHOICE,
    ONESTOP_CHOICE,
    SYNTHETIC_CHOICE,
    drift_correction_enabled,
)
from ..shared.link_names import RENAMED_OPTIONS
from ..shared.session_keys import (
    COMPARE_EXTRA_PARAMS,
    COMPARE_PARAM,
    FIXATION_FLAG_TAGS,
    LEGEND_PARAMS,
    PARAM_CORPUS,
    PARAM_DATASET,
    PARAM_DATASET_DIGEST,
    PARAM_DATASET_ID,
    PARAM_LINK_DEFAULTS,
    PARAM_MATCH,
    PARAM_MATCH_VIEW,
    REPLAY_FIXATIONS_PARAM,
    URL_OPTIONAL_PARAMS,
)
from .compared_readings import parse_compare_value
from .figure_fields import BY_NAME, Context
from .figure_style import (
    BACKGROUND_PRESETS,
    COLOR_BARS,
    FIXATION_FLAG_CATEGORIES,
    NO_SACCADE_TYPES,
    PALETTES,
    SACCADE_CLASS_COLORS,
    SACCADE_CLASS_EDITABLE,
    SACCADE_CLASS_ORDER,
    SACCADE_DASH_OPTIONS,
    background_state,
)
from .settings_kinds import LINK_FIELDS, LINK_PARAMS
from .view_request import LINK_ALIASES, ViewRequest, encode_link

#: The host a link names: the app on this computer.
LOCAL_HOST = "localhost"
#: Streamlit's own port, and `scanpath-studio run`'s.
DEFAULT_PORT = 8501

#: Keywords whose ``None`` is the rail's *Auto* box: ``None`` ticks it, a
#: value unticks it and sets the value. Keyword → (Auto key, value key).
_AUTO_VALUE = {
    "heatmap_sigma_px": ("global_heatmap_sigma_auto", "global_heatmap_sigma_px"),
    "heatmap_opacity": ("global_heatmap_opacity_auto", "global_heatmap_opacity"),
    "crop_margin": ("global_crop_margin_auto", "global_crop_margin"),
    "coordinate_grid_spacing": (
        "global_coordinate_grid_auto",
        "global_coordinate_grid_spacing",
    ),
    **{
        f"{bar}_colorbar_length": (
            f"global_{bar}_colorbar_length_auto",
            f"global_{bar}_colorbar_length",
        )
        for bar in COLOR_BARS
    },
}

_LINE_STYLE_LABELS = {dash: label for label, dash in SACCADE_DASH_OPTIONS.items()}


def _saccade_style(value: object) -> dict[str, Any]:
    """The API's Plotly dash name (``"dash"``), or the rail's label (``"Dashed"``)."""
    text = str(value)
    if text in SACCADE_DASH_OPTIONS:
        return {"global_saccade_style": text}
    if text in _LINE_STYLE_LABELS:
        return {"global_saccade_style": _LINE_STYLE_LABELS[text]}
    raise ValueError(
        f"saccade_style={value!r}: expected one of "
        f"{', '.join(map(repr, SACCADE_DASH_OPTIONS.values()))}."
    )


def _heatmap_metric(value: object) -> dict[str, Any]:
    # The API's ``None`` is the rail's *Fixation count*.
    return {"global_heatmap_metric": "counts" if value is None else value}


def _background_color(value: object) -> dict[str, Any]:
    return dict(background_state(str(value)))


def _fixation_flags(value: Mapping[str, Mapping[str, Any]] | None) -> dict[str, Any]:
    """The API's flags name only the categories that are on; the rest are off."""
    flags = dict(value or {})
    unknown = set(flags) - set(FIXATION_FLAG_CATEGORIES)
    if unknown:
        raise ValueError(
            f"fixation_flags: unknown categories {sorted(unknown)}; expected "
            f"{', '.join(FIXATION_FLAG_CATEGORIES)}."
        )
    state = {}
    for cat, category in FIXATION_FLAG_CATEGORIES.items():
        spec = dict(flags.get(cat) or {})
        state[f"global_fixclass_{cat}_mode"] = str(spec.get("mode", "Off"))
        if category.has_threshold and spec.get("threshold_ms") is not None:
            threshold = float(spec["threshold_ms"])
            if not threshold.is_integer():
                raise ValueError(
                    f"fixation_flags: the {cat} threshold_ms={spec['threshold_ms']!r} "
                    "is not a whole number of ms, which the app's threshold is."
                )
            state[f"global_fixclass_{cat}_threshold_ms"] = int(threshold)
        for part in ("symbol", "color"):
            if spec.get(part):
                state[f"global_fixclass_{cat}_{part}"] = str(spec[part])
        if cat == "tagged" and spec.get("tags"):
            state[FIXATION_FLAG_TAGS] = chosen_tags(spec["tags"])
    return state


def _saccade_type_colors(value: Mapping[str, str] | None) -> dict[str, Any]:
    colors = {**SACCADE_CLASS_COLORS, **dict(value or {})}
    unknown = set(colors) - set(SACCADE_CLASS_COLORS)
    if unknown:
        raise ValueError(
            f"saccade_type_colors: unknown classes {sorted(unknown)}; expected "
            f"{', '.join(SACCADE_CLASS_EDITABLE)}."
        )
    # The rail colours every class but *other*, which keeps its stock grey.
    fixed = [
        cls
        for cls in SACCADE_CLASS_COLORS
        if cls not in SACCADE_CLASS_EDITABLE
        and str(colors[cls]).lower() != SACCADE_CLASS_COLORS[cls].lower()
    ]
    if fixed:
        raise ValueError(
            f"saccade_type_colors: the app can't recolour {', '.join(fixed)}; "
            f"a link carries {', '.join(SACCADE_CLASS_EDITABLE)}."
        )
    return {
        f"global_saccade_color_{cls}": str(colors[cls])
        for cls in SACCADE_CLASS_EDITABLE
    }


def _saccade_types(value: Iterable[str]) -> dict[str, Any]:
    """In the rail's order; an unknown class is left for the reader's check
    to name."""
    classes = [str(cls) for cls in value]
    if not classes:
        return {"global_saccade_types": [NO_SACCADE_TYPES]}
    known = [cls for cls in SACCADE_CLASS_ORDER if cls in classes]
    return {
        "global_saccade_types": known
        + [cls for cls in classes if cls not in SACCADE_CLASS_ORDER]
    }


def _illustration_label(value: object) -> dict[str, Any]:
    labels = {"auto": "Auto", "show": "Show", "hide": "Hide"}
    key = str(value).lower()
    if key not in labels:
        raise ValueError(
            f"illustration_label={value!r}: expected one of {', '.join(labels)}."
        )
    return {"global_illustration_label": labels[key]}


def _fixation_index_range(value: object) -> dict[str, Any]:
    """The fixation-index slider's window: 1-based, both ends inclusive."""
    from .figure_fields import fixation_window

    return {"single_fix_range": list(fixation_window(value))}


def _legend_layout(value: Mapping[str, Any] | None) -> dict[str, Any]:
    """The legends moved off *Auto*; a link says nothing of the others, as
    Share writes it."""
    from .plots import legend_is_moved, normalize_legend_layout

    state = {}
    for kind, spec in normalize_legend_layout(value).items():
        if legend_is_moved(spec):
            state.update(legend_state(kind, spec))
    return state


def _axis_title(axis: str) -> Callable[[object], dict[str, Any]]:
    """A chart axis's title: ``""`` turns its switch off, and text sets the
    title with the switch on."""

    def keys(value: object) -> dict[str, Any]:
        if value == "":
            return {f"global_show_{axis}_axis_title": False}
        return {
            f"global_{axis}_axis_title": str(value),
            f"global_show_{axis}_axis_title": True,
        }

    return keys


#: Keywords that become more than one session key, or a key in another form.
_CONVERTED: dict[str, Callable[[Any], dict[str, Any]]] = {
    "saccade_style": _saccade_style,
    "heatmap_metric": _heatmap_metric,
    "background_color": _background_color,
    "fixation_flags": _fixation_flags,
    "saccade_type_colors": _saccade_type_colors,
    "legend_layout": _legend_layout,
    "saccade_types": _saccade_types,
    "illustration_label": _illustration_label,
    "fixation_index_range": _fixation_index_range,
    "x_axis_title": _axis_title("x"),
    "y_axis_title": _axis_title("y"),
    # Word labels and the stimulus page are drawn under the 📄 Stimulus
    # switch, so asking for one asks for the switch too.
    "show_text": lambda v: {
        "global_show_text": bool(v),
        **({"global_show_stimulus": True} if v else {}),
    },
    "show_stimulus_image": lambda v: {
        "global_show_stimulus_image": bool(v),
        **({"global_show_stimulus": True} if v else {}),
    },
}

# A scalar figure option uses its registered widget unless its value needs
# translating. Recording setup is supplied separately.
_SAME_VALUE = {
    field.name: field.state_key
    for field in LINK_FIELDS
    if (
        field.name in BY_NAME
        and not isinstance(BY_NAME[field.name], Context)
        and field.name not in {"show_legend", "compare_stimulus", "layout"}
        or field.name in {"palette", "playback_speed"}
    )
    and field.name not in (_CONVERTED.keys() | _AUTO_VALUE.keys() | {"color_by"})
}
#: Every figure keyword a link carries.
LINKED_OPTIONS = frozenset(
    {*_SAME_VALUE, *_AUTO_VALUE, *_CONVERTED, "color_by", "color_by_line"}
)

#: Figure keywords a link can't carry, and why — named in the error.
UNLINKABLE_OPTIONS = {
    "stimulus_image": "an image file; show_stimulus_image=True draws the "
    "dataset's own pages",
    "stimulus_image_size": "the size of an image file",
    "stimulus_image_origin": "the position of an image file",
    "heatmap_column": "a Corpus Analysis setting, not one of the Scanpath view's",
    "heatmap_title": "a Corpus Analysis setting, not one of the Scanpath view's",
    "connector_y": "computed by the app from the drift correction",
    "show_connectors": "computed by the app from the drift correction",
    "illustration_reasons": "computed by the app from the figure's settings",
    "title": "text the app writes from its own title pattern; set it in the app",
    "caption": "text the app writes from its own caption pattern; set it in the app",
    **dict.fromkeys(
        (
            "show_legend",
            "style_a",
            "style_b",
            "label_a",
            "label_b",
            "words_b",
            "fixations_b",
            "fixation_flags_b",
            "compare_stimulus",
            "stimulus_image_b",
            "stimulus_image_size_b",
            "stimulus_image_origin_b",
        ),
        "a comparison's; use the comparison parameters from Share in link_params",
    ),
}

#: Converted keywords whose ``None`` means nothing of its own: like every
#: plain keyword's, it leaves the app's value.
_NONE_KEEPS = frozenset(
    {
        "saccade_style",
        "background_color",
        "show_text",
        "show_stimulus_image",
        "saccade_types",
        "illustration_label",
        "fixation_index_range",
        "x_axis_title",
        "y_axis_title",
    }
)


def _validate_options(options: Mapping[str, Any]) -> None:
    unknown = sorted(set(options) - LINKED_OPTIONS)
    if unknown:
        reasons = [
            f"{name} ({UNLINKABLE_OPTIONS[name]})"
            for name in unknown
            if name in UNLINKABLE_OPTIONS
        ]
        others = [
            f"{name} (it is now {RENAMED_OPTIONS[name]})"
            if name in RENAMED_OPTIONS
            else name
            for name in unknown
            if name not in UNLINKABLE_OPTIONS
        ]
        parts = []
        if reasons:
            parts.append("a link can't carry " + "; ".join(reasons))
        if others:
            parts.append(
                f"no figure option is called {', '.join(others)} "
                "(api.figure_options() lists them)"
            )
        raise TypeError("app_link: " + ", and ".join(parts) + ".")


def options_state(options: Mapping[str, Any]) -> dict[str, Any]:
    """The session keys the rail holds for these figure keywords.

    ``None`` for a keyword leaves the app's own value, as a keyword left out
    does, except where ``None`` is the API's own choice the rail can show: the
    fixation-count heatmap, no fixation flags, the stock saccade colours,
    every legend on *Auto*, and each *Auto* box.

    Raises:
        TypeError: A keyword that is no figure option a link carries.
        ValueError: A value that has no rail equivalent.
    """
    _validate_options(options)
    state: dict[str, Any] = {}
    for name, value in options.items():
        if name in _SAME_VALUE:
            # A link writes no empty value (`settings_params`): ``None`` and
            # ``""`` leave the app's own.
            if value not in (None, ""):
                state[_SAME_VALUE[name]] = (
                    list(value) if isinstance(value, (list, tuple)) else value
                )
        elif name in _AUTO_VALUE:
            auto_key, value_key = _AUTO_VALUE[name]
            state[auto_key] = value is None
            if value is not None:
                state[value_key] = value
        elif name in _CONVERTED:
            if value is None and name in _NONE_KEEPS:
                continue
            state.update(_CONVERTED[name](value))
    # The colour field: *line* is a choice of the same menu in the rail.
    if options.get("color_by_line"):
        state["global_color_by"] = "line"
    elif options.get("color_by") is not None:
        state["global_color_by"] = options["color_by"]
    return state


def _state_fixation_flags(state: Mapping[Any, Any]) -> dict[str, dict[str, Any]]:
    """The categories that are on, each as the API spells it."""
    flags = {}
    for cat in FIXATION_FLAG_CATEGORIES:
        prefix = f"global_fixclass_{cat}"
        mode = state.get(f"{prefix}_mode", "Off")
        if mode == "Off":
            continue
        flags[cat] = {"mode": mode} | {
            part: state[f"{prefix}_{part}"]
            for part in ("threshold_ms", "symbol", "color")
            if state.get(f"{prefix}_{part}") is not None
        }
        if cat == "tagged" and state.get(FIXATION_FLAG_TAGS):
            flags[cat]["tags"] = list(state[FIXATION_FLAG_TAGS])
    return flags


def _state_legend_layout(state: Mapping[Any, Any]) -> dict[str, dict[str, Any]]:
    """The legends moved off *Auto*."""
    from .plots import legend_is_moved, normalize_legend_layout

    layout = normalize_legend_layout(
        {
            kind: {
                "position": state.get(f"global_legend_{kind}_position") or "auto",
                "arrangement": state.get(f"global_legend_{kind}_arrangement") or "auto",
                "size": state.get(f"global_legend_{kind}_size"),
            }
            for kind in LEGEND_PARAMS.values()
        }
    )
    return {kind: spec for kind, spec in layout.items() if legend_is_moved(spec)}


def _state_axis_title(state: Mapping[Any, Any], axis: str) -> str | None:
    """``""`` for a title switched off, ``None`` for the field's own name."""
    if state.get(f"global_show_{axis}_axis_title") is False:
        return ""
    title = state.get(f"global_{axis}_axis_title")
    return str(title) if title else None


def _state_stimulus(state: Mapping[Any, Any]) -> dict[str, Any]:
    """What is drawn only under the 📄 Stimulus switch, which no keyword names."""
    on = state.get("global_show_stimulus") is not False
    out: dict[str, Any] = {} if on else {"highlight_style": "None"}
    for name in ("show_text", "show_stimulus_image"):
        if (shown := state.get(f"global_{name}")) is not None:
            out[name] = bool(shown and on)
    return out


def _state_converted(state: Mapping[Any, Any]) -> dict[str, Any]:
    """The `_CONVERTED` keywords the rail's ``state`` stands for, but for the
    fixation window, which belongs to one reading."""
    out: dict[str, Any] = {
        "fixation_flags": _state_fixation_flags(state),
        "legend_layout": _state_legend_layout(state),
    }
    for axis in ("x", "y"):
        if (title := _state_axis_title(state, axis)) is not None:
            out[f"{axis}_axis_title"] = title
    if style := state.get("global_saccade_style"):
        out["saccade_style"] = SACCADE_DASH_OPTIONS.get(style, style)
    if metric := state.get("global_heatmap_metric"):
        out["heatmap_metric"] = None if metric == "counts" else metric
    if choice := state.get("global_bg_choice"):
        out["background_color"] = BACKGROUND_PRESETS.get(
            choice, state.get("global_bg_custom")
        )
    if label := state.get("global_illustration_label"):
        out["illustration_label"] = str(label).lower()
    classes = state.get("global_saccade_types")
    if classes is not None:
        out["saccade_types"] = [c for c in classes if c != NO_SACCADE_TYPES]
    out["saccade_type_colors"] = {
        cls: state[key]
        for cls in SACCADE_CLASS_EDITABLE
        if (key := f"global_saccade_color_{cls}") in state
    }
    out.update(_state_stimulus(state))
    return out


def state_options(state: Mapping[Any, Any]) -> dict[str, Any]:
    """The figure keywords for the rail's session keys: `options_state`'s way
    back, so code can name the view that is open.

    A key ``state`` lacks, or one holding no value, names no keyword. The
    fixation window is left out: it belongs to the reading, and only the caller
    knows whether it was chosen."""
    out = {
        name: state[key]
        for name, key in _SAME_VALUE.items()
        if state.get(key) not in (None, "")
    }
    if out.get("palette") not in PALETTES:
        out.pop("palette", None)  # *Custom*: the colours name themselves
    for name, (auto_key, value_key) in _AUTO_VALUE.items():
        if auto_key in state:
            out[name] = None if state[auto_key] else state.get(value_key)
    out.update(_state_converted(state))
    color_by = state.get("global_color_by")
    if color_by == "line":
        out["color_by_line"] = True
    elif color_by:
        out["color_by"] = color_by
    return out


def _check_link_values(params: Mapping[str, str]) -> None:
    """Refuse a value the app would ignore or clamp when it reads the link."""
    from .settings_kinds import (
        BOUNDS,
        MAX_LINK_VALUE_CHARS,
        read_link_value,
    )

    for param, raw in params.items():
        name = LINK_ALIASES.get(param, param)
        if len(str(raw)) > MAX_LINK_VALUE_CHARS:
            raise ValueError(
                f"{name} is {len(str(raw)):,} characters long; the app reads at "
                f"most {MAX_LINK_VALUE_CHARS:,} from a link."
            )
        if param not in LINK_PARAMS:
            continue
        try:
            state_key, value, clamped = read_link_value(param, raw)
        except (ValueError, TypeError, OverflowError) as exc:
            raise ValueError(
                f"The app can't read {name}={shown_link_value(raw)}: {exc}"
            ) from exc
        if clamped != value:
            lo, hi = BOUNDS[state_key]
            raise ValueError(f"{name}={raw} is outside the app's range {lo}–{hi}.")


# Share's additional parameters, under the current spellings. The dataset,
# primary reading, replay and Match have their own arguments. Neither a URL
# nor arbitrary app query parameters belong here.
EXTRA_LINK_PARAMS = {
    LINK_ALIASES.get(key, key): key
    for key in LINK_PARAMS.keys() | URL_OPTIONAL_PARAMS
    if key not in (PARAM_MATCH, PARAM_MATCH_VIEW, PARAM_DATASET, PARAM_CORPUS)
}


def checked_link_params(values: Mapping[str, str] | None) -> dict[str, str]:
    """Read the unescaped parameters written by Share → Code."""
    if values is None:
        return {}
    if not isinstance(values, Mapping):
        raise TypeError("link_params must map Share parameter names to strings.")
    params: dict[str, str] = {}
    for name, text in values.items():
        if name not in EXTRA_LINK_PARAMS:
            raise ValueError(f"Unknown or reserved Share parameter {name!r}.")
        if not isinstance(text, str):
            raise TypeError(f"link_params[{name!r}] must be a string.")
        key = EXTRA_LINK_PARAMS[name]
        if (gate := GATED_URL_PARAMS.get(key)) is not None and not gate():
            if PARAM_LINK_DEFAULTS in values:
                # As on the incoming link, leave disabled settings alone.
                continue
            raise ValueError(f"{name} is not enabled.")
        params[key] = text
    for key in (
        COMPARE_PARAM,
        *(side["trial"] for side in COMPARE_EXTRA_PARAMS.values()),
    ):
        if key in params and parse_compare_value(params[key]) is None:
            raise ValueError(
                f"{key} needs a participant and trial, as PARTICIPANT:TRIAL."
            )
    return params


@dataclass(frozen=True)
class LinkSource:
    """The local dataset name and its portable identity when one is available."""

    name: str
    share_id: str | None = None
    digest: str | None = None

    def params(self, aliases: Mapping[str, str] | None) -> dict[str, str]:
        name = str(self.name or "").strip()
        if not name:
            raise ValueError("Name the dataset the link opens.")
        builtin = (
            None
            if self.share_id or self.digest
            else builtin_source_params(name, aliases)
        )
        params = builtin or {PARAM_DATASET: name}
        if self.share_id:
            params[PARAM_DATASET_ID] = str(self.share_id)
        if self.digest:
            params[PARAM_DATASET_DIGEST] = str(self.digest)
        return params


def _match_params(match: str | None, match_view: str | None) -> dict[str, str]:
    params: dict[str, str] = {}
    if match is not None:
        if not isinstance(match, str):
            raise TypeError(f"match is a field name, not {type(match).__name__}.")
        if not match.strip():
            raise ValueError("Name the field match= matches on, or leave it out.")
        params[PARAM_MATCH] = match
    if match_view is not None:
        from ..shared.session_keys import MATCH_VIEW_LINK_VALUES

        if match is None:
            raise ValueError("match_view= is the view of a match=: pass match= too.")
        match_kind = str(match_view).strip().lower()
        if match_kind not in MATCH_VIEW_LINK_VALUES:
            raise ValueError(
                f"match_view is one of {', '.join(MATCH_VIEW_LINK_VALUES)}; "
                f"got {match_view!r}."
            )
        params[PARAM_MATCH_VIEW] = match_kind
    return params


def _view_chrome(
    *,
    match: str | None,
    match_columns: int | None,
    match_selected: bool | None,
    trial_summary_fields: Sequence[str] | None,
) -> dict[str, object]:
    """The session keys a link sets for the page around the figure: the
    Comparisons grid's columns and its selected trial, and the trial summary's
    fields."""
    from ..shared.session_keys import (
        MULTI_N_COLS,
        MULTI_SHOW_SELECTED,
        TRIAL_SUMMARY_FIELDS,
    )

    chrome: dict[str, object] = {}
    if match_columns is not None:
        if isinstance(match_columns, bool) or not isinstance(match_columns, int):
            raise TypeError("match_columns is a whole number of panels per row.")
        if match is None:
            raise ValueError("match_columns= lays out a match=: pass match= too.")
        chrome[MULTI_N_COLS] = match_columns
    if match_selected is not None:
        if not isinstance(match_selected, bool):
            raise TypeError("match_selected is True or False.")
        if match is None:
            raise ValueError("match_selected= lays out a match=: pass match= too.")
        chrome[MULTI_SHOW_SELECTED] = match_selected
    if trial_summary_fields is not None:
        if isinstance(trial_summary_fields, str) or not all(
            isinstance(name, str) for name in trial_summary_fields
        ):
            raise TypeError("trial_summary_fields is a list of field names.")
        chrome[TRIAL_SUMMARY_FIELDS] = list(trial_summary_fields)
    return chrome


def _merge_settings(
    shared: Mapping[str, str] | None, settings: Mapping[str, str]
) -> dict[str, str]:
    """Give explicit options precedence over the parameters from Share."""
    # A fields list has two spellings. An explicit empty list or a name
    # with a comma uses JSON and must displace the plain spelling too.
    overridden = {LINK_PARAMS[key] for key in settings if key in LINK_PARAMS}
    params: dict[str, str] = {
        key: value
        for key, value in (shared or {}).items()
        if LINK_PARAMS.get(key) not in overridden
    }
    params.update(settings)
    # For versioned Share links the app validates each field as it opens
    # the view. A caption over the limit, for example, earns a warning
    # without preventing the other settings and readings from opening.
    if PARAM_LINK_DEFAULTS not in params:
        _check_link_values(params)
    return params


def link_query(
    view: ViewRequest,
    source: LinkSource,
    *,
    match: str | None = None,
    match_view: str | None = None,
    match_columns: int | None = None,
    match_selected: bool | None = None,
    trial_summary_fields: Sequence[str] | None = None,
    shared: Mapping[str, str] | None = None,
    aliases: Mapping[str, str] | None = None,
) -> str:
    """The query string of a link to ``dataset``'s reading, URL-encoded, no ``?``.

    Start with any additional Share settings from `checked_link_params`.
    The explicit arguments then set the
    dataset by name (with its share ID and the digest of its tables, when
    given; a dataset the app has itself by its ``?source=``, see
    `builtin_source_params`), the reading, the Comparisons subtab's *Match
    field* when ``match`` names one (and the grid's ``match_columns`` and
    ``match_selected``), the trial summary's fields, then the figure settings.
    """

    params = source.params(aliases)
    if view.participant:
        params["participant"] = view.participant
    if view.trial:
        params["trial_id"] = view.trial
    if view.screen:
        if not view.trial:
            raise ValueError("A screen belongs to a trial: pass trial= with screen=.")
        params["screen"] = view.screen
    params.update(_match_params(match, match_view))
    chrome = _view_chrome(
        match=match,
        match_columns=match_columns,
        match_selected=match_selected,
        trial_summary_fields=trial_summary_fields,
    )
    settings = {
        **settings_params(chrome),
        **settings_params(options_state(view.settings)),
    }
    params.update(_merge_settings(shared, settings))
    if view.eye:
        params.update(settings_params({"single_eye": view.eye}))
    if view.mode.animates:
        params["tab"] = "animation"
        # A linked replay draws fixations unless it says not to, as Share
        # writes it (`_build_share_query`).
        if params.get("show_fixations") == "0":
            params.setdefault(REPLAY_FIXATIONS_PARAM, "0")
    return encode_link(params)


#: How much of a rejected value the reader's notice echoes back.
_NOTICE_VALUE_CHARS = 80


#: URL params that belong to a gated feature. Each maps to the predicate
#: that says whether it is exposed; while it isn't, the param is neither read nor
#: emitted. Kept *in* the contract (`session_keys.py` still pins it, the parser
#: still knows how to read it) — this is a visibility gate, not a wire-format
#: change, so turning the flag on makes existing links work again.
GATED_URL_PARAMS = {
    "align_algorithm": drift_correction_enabled,
    "align_connectors": drift_correction_enabled,
}


# data_choice → ?source= value, for the built-in sources a URL can fully rebuild.
# Private uploads travel by reference to files the recipient already holds.
# Public corpora are covered by the generic `corpus` token below instead of
# one entry each. Mirrors the `source` handling in `main()`.
AUTHORING_LINK_SOURCES = {
    "author": AUTHOR_CHOICE,
    "manual_sample": MANUAL_SAMPLE_CHOICE,
    "manual_sample_he": HEBREW_SAMPLE_CHOICE,
}
#: The datasets every build ships, by token: `app._source_token_choice` opens
#: them from a link as they are, and Share writes the same tokens.
BUILTIN_LINK_SOURCES = {
    "demo": DEMO_CHOICE,
    "synthetic": SYNTHETIC_CHOICE,
}
#: ``?source=`` tokens of datasets the app no longer has, and their names:
#: a link that names one says so (`app._linked_source_choice`).
REMOVED_LINK_SOURCES = {"example": "Example study"}
SHAREABLE_SOURCES = {
    **{choice: token for token, choice in AUTHORING_LINK_SOURCES.items()},
    **{choice: token for token, choice in BUILTIN_LINK_SOURCES.items()},
    ONESTOP_CHOICE: "onestop",
    **{choice: token for token, choice in LINK_TOKENS.items()},
}


CORPUS_SOURCE_TOKEN = "corpus"

# What gets slugged is the entry's **stable identifier** — its registry `short`
# — never its display label, which carries em-dashes and is the thing most
# likely to be reworded. A link has to survive a rewording.


def slugify_corpus(value: str) -> str:
    """Lowercase, ASCII-safe, hyphen-joined form of a corpus identifier."""
    return re.sub(r"[^a-z0-9]+", "-", str(value).strip().lower()).strip("-")


def corpus_slug(label: str, spec: Mapping[str, Any]) -> str:
    """The ``?corpus=`` slug for one `public_dataset_registry()` entry, or ``""``.

    Empty for an identifier with nothing sluggable in it (one written in a
    non-Latin script): not shareable is honest, and is already a supported
    state.
    """
    return slugify_corpus(str(spec.get("short") or label))


def shown_link_value(raw: object) -> str:
    """A link value as the reader's notice echoes it, cut to a readable length."""
    text = str(raw)
    if len(text) > _NOTICE_VALUE_CHARS:
        return f"{text[:_NOTICE_VALUE_CHARS]}… ({len(text):,} characters)"
    return text


def legend_state(kind: str, spec: dict[str, Any]) -> dict[str, Any]:
    """One legend's three session keys, from a parsed spec."""
    return {
        f"global_legend_{kind}_position": spec.get("position", "auto"),
        f"global_legend_{kind}_arrangement": spec.get("arrangement", "auto"),
        f"global_legend_{kind}_size": spec.get("size"),
    }


def _legend_query(params: dict[str, Any], state: Mapping[str, Any]) -> None:
    """Write ``legend_<kind>`` for each legend moved off Auto (the inverse)."""
    from .plots import legend_is_moved, legend_spec_text, normalize_legend_layout

    layout = {
        kind: {
            "position": state.get(f"global_legend_{kind}_position") or "auto",
            "arrangement": state.get(f"global_legend_{kind}_arrangement") or "auto",
            "size": state.get(f"global_legend_{kind}_size"),
        }
        for kind in LEGEND_PARAMS.values()
    }
    try:
        layout = normalize_legend_layout(layout)
    except (ValueError, TypeError):
        return
    for param, kind in LEGEND_PARAMS.items():
        if legend_is_moved(layout[kind]):
            params[param] = legend_spec_text(layout[kind])


def settings_params(state: Mapping[Any, Any]) -> dict[str, str]:
    """The link params for the figure settings in ``state`` (session keys →
    values), as Share → Link writes them.

    The settings half of `_build_share_query`, with nothing in it that needs a
    running app, so `view_links.link_query` writes a link from a script with
    the same code. Settings a link carries only beside a comparison, a trial
    or a source are pruned by the caller, which knows whether it has one.
    """
    params: dict[str, str] = {}
    missing = object()
    for option in LINK_FIELDS:
        gate = GATED_URL_PARAMS.get(option.released)
        if gate is not None and not gate():
            continue
        value = state.get(option.state_key, missing)
        if value is not missing and (encoded := option.encode(value)):
            key, value = encoded
            params[key] = value
    _legend_query(params, state)
    return params


_FIELD_BY_KEY = {field.state_key: field for field in LINK_FIELDS}


def option_params(name: str, value: object) -> dict[str, str]:
    """The link parameters one editable keyword writes, in current spelling.

    Share → Code checks every keyword separately. Look up its few fields
    directly instead of sweeping all the settings for every keyword.
    """
    state = options_state({name: value})
    params: dict[str, str] = {}
    if name == "legend_layout":
        _legend_query(params, state)
    for key, setting in state.items():
        if (field := _FIELD_BY_KEY.get(key)) and (encoded := field.encode(setting)):
            param, text = encoded
            params[LINK_ALIASES.get(param, param)] = text
    return params


def corpus_slugs(registry: Mapping[str, Mapping[str, Any]]) -> dict[str, str]:
    """Only emit identifiers that uniquely name one corpus."""
    claimed: dict[str, list[Any]] = {}
    for label, spec in registry.items():
        if slug := corpus_slug(label, spec):
            claimed.setdefault(slug, []).append(str(label))
    return {labels[0]: slug for slug, labels in claimed.items() if len(labels) == 1}


def builtin_source_params(
    name: str, aliases: Mapping[str, str] | None = None
) -> dict[str, str] | None:
    """The params 🔗 Share writes for a dataset the app ships or downloads
    itself, named as its list shows it (ignoring case), or ``None``.

    The app reads ``?dataset=`` as a dataset someone added, so a link naming the
    bundled demo or a public corpus that way finds nothing of that name. These
    sources travel as ``?source=`` instead (``?source=corpus&corpus=…`` for a
    public corpus), as Share writes them. The list shows a public corpus by its
    short name (``PoTeC``) and a renamed one by its new name, from ``aliases``
    (``{source: name}``); its full registry label is accepted too.
    """
    registry = {
        choice: {"short": short} for choice, short in PUBLIC_DATASET_NAMES.items()
    }
    wanted = name.casefold()

    def named(choice: str) -> bool:
        shown = (
            choice,
            PUBLIC_DATASET_NAMES.get(choice, BUILTIN_SHOWN_NAMES.get(choice, choice)),
            aliases.get(choice) if aliases else None,
        )
        return any(str(n).casefold() == wanted for n in shown if n)

    for choice, token in SHAREABLE_SOURCES.items():
        if named(choice):
            return {"source": token}
    for label, slug in corpus_slugs(registry).items():
        if named(label):
            return {"source": CORPUS_SOURCE_TOKEN, PARAM_CORPUS: slug}
    return None


def reading_id(value: object, *, from_share: bool = False) -> str:
    """An ID as the app spells it (`data.stable_id`): ``101.0`` is ``"101"``."""
    import pandas as pd

    from ..dataio.data import stable_id

    # Share already normalized the whole column. "1" and "1.0" in the
    # same text column may name different readings.
    if from_share and isinstance(value, str):
        return value
    return "" if value in (None, "") else str(stable_id(pd.Series([value])).iloc[0])


def local_url(query: str, port: int = DEFAULT_PORT) -> str:
    """``query`` on the app at ``localhost:port``."""
    port = int(port)
    if not 0 < port < 65536:
        raise ValueError(f"port={port} is not a TCP port (1–65535).")
    return f"http://{LOCAL_HOST}:{port}/?{query}"
