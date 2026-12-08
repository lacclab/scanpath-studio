"""A link that opens a local app on one dataset, reading and figure.

`api.app_link` and ``scanpath-studio open`` write it. A script names the
figure in the API's own vocabulary — the keywords `api.plot_scanpath` takes —
and the app reads a link in the rail's: session keys behind URL params. This
module is the translation, figure keyword → the session keys the rail would
hold for it (:func:`options_state`), after which the Share → Link writer's own
sweep (`url_state.settings_params`) spells the params. So a link written here
and one copied from 🔗 Share are the same link for the same view, and the reader
(`url_state._apply_url_preset`) needs nothing new.

The way back — session keys → figure keywords — is the app's own
(`controls._collect_viz_settings` → `tabs._build_figure_settings`).
`tests/test_app_link.py` holds the two to each other; `tests/test_properties.py`
holds that every session key a link carries is the one the reader seeds.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from .constants import (
    BACKGROUND_PRESETS,
    DEFAULT_MARKER_SIZE_SCALE,
    FIXATION_FLAG_CATEGORIES,
    SACCADE_CLASS_COLORS,
    SACCADE_CLASS_EDITABLE,
    SACCADE_CLASS_ORDER,
    SACCADE_DASH_OPTIONS,
)
from .figure_fields import BY_NAME, Context
from .link_fields import LINK_FIELDS
from .session_keys import (
    PARAM_DATASET,
    PARAM_DATASET_DIGEST,
    PARAM_DATASET_ID,
    PARAM_MATCH,
    PARAM_MATCH_VIEW,
    REPLAY_FIXATIONS_PARAM,
)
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
    "crop_margin": ("global_crop_margin_auto", "global_crop_margin_px"),
    "coordinate_grid_spacing": (
        "global_coordinate_grid_auto",
        "global_coordinate_grid_spacing",
    ),
    **{
        f"{bar}_colorbar_length": (
            f"global_{bar}_colorbar_length_auto",
            f"global_{bar}_colorbar_length",
        )
        for bar in ("fixation", "heatmap")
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
    from .controls import BG_CUSTOM_CHOICE

    color = str(value)
    preset = next(
        (name for name, c in BACKGROUND_PRESETS.items() if c.lower() == color.lower()),
        None,
    )
    if preset is not None:
        return {"global_bg_choice": preset}
    return {"global_bg_choice": BG_CUSTOM_CHOICE, "global_bg_custom": color}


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
    return state


def _saccade_class_colors(value: Mapping[str, str] | None) -> dict[str, Any]:
    colors = {**SACCADE_CLASS_COLORS, **dict(value or {})}
    unknown = set(colors) - set(SACCADE_CLASS_COLORS)
    if unknown:
        raise ValueError(
            f"saccade_class_colors: unknown classes {sorted(unknown)}; expected "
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
            f"saccade_class_colors: the app can't recolour {', '.join(fixed)}; "
            f"a link carries {', '.join(SACCADE_CLASS_EDITABLE)}."
        )
    return {
        f"global_saccade_class_color_{cls}": str(colors[cls])
        for cls in SACCADE_CLASS_EDITABLE
    }


def _saccade_classes(value: Iterable[str]) -> dict[str, Any]:
    """In the rail's order; an unknown class is left for the reader's check
    to name."""
    classes = [str(cls) for cls in value]
    if not classes:
        raise ValueError(
            "saccade_classes=[] draws no saccades, which a link can't say: the "
            "app reads no class as every class. Pass show_saccades=False."
        )
    known = [cls for cls in SACCADE_CLASS_ORDER if cls in classes]
    return {
        "global_saccade_classes": known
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


def _fix_index_range(value: object) -> dict[str, Any]:
    """The fixation-index slider's window: 1-based, both ends inclusive."""
    from .figure_fields import fixation_window

    return {"single_fix_range": list(fixation_window(value))}


def _legend_layout(value: Mapping[str, Any] | None) -> dict[str, Any]:
    """The legends moved off *Auto*; a link says nothing of the others, as
    Share writes it."""
    from .plots import _legend_is_moved, normalize_legend_layout
    from .url_state import _legend_state

    state = {}
    for kind, spec in normalize_legend_layout(value).items():
        if _legend_is_moved(spec):
            state.update(_legend_state(kind, spec))
    return state


#: Keywords that become more than one session key, or a key in another form.
_CONVERTED: dict[str, Callable[[Any], dict[str, Any]]] = {
    "saccade_style": _saccade_style,
    "heatmap_metric": _heatmap_metric,
    "background_color": _background_color,
    "fixation_flags": _fixation_flags,
    "saccade_class_colors": _saccade_class_colors,
    "legend_layout": _legend_layout,
    "saccade_classes": _saccade_classes,
    "illustration_label": _illustration_label,
    "fix_index_range": _fix_index_range,
    # Word labels and the stimulus page are drawn under the 📄 Stimulus
    # switch, so asking for one asks for the switch too.
    "show_word_labels": lambda v: {
        "global_show_labels": bool(v),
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
    "background_image": "an image file; show_stimulus_image=True draws the "
    "dataset's own pages",
    "background_image_size": "the size of an image file",
    "background_image_origin": "the position of an image file",
    "word_heatmap_col": "a Corpus Analysis setting, not one of the Scanpath view's",
    "word_heatmap_title": "a Corpus Analysis setting, not one of the Scanpath view's",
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
            "background_image_b",
            "background_image_size_b",
            "background_image_origin_b",
        ),
        "a comparison's; a link from a script opens one reading",
    ),
}

#: Converted keywords whose ``None`` means nothing of its own: like every
#: plain keyword's, it leaves the app's value.
_NONE_KEEPS = frozenset(
    {
        "saccade_style",
        "background_color",
        "show_word_labels",
        "show_stimulus_image",
        "saccade_classes",
        "illustration_label",
        "fix_index_range",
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
        others = [name for name in unknown if name not in UNLINKABLE_OPTIONS]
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


def _check_link_values(params: Mapping[str, str]) -> None:
    """Refuse a value the app would ignore or clamp when it reads the link."""
    from . import url_state as us

    for param, raw in params.items():
        name = LINK_ALIASES.get(param, param)
        if len(str(raw)) > us._MAX_LINK_VALUE_CHARS:
            raise ValueError(
                f"{name} is {len(str(raw)):,} characters long; the app reads at "
                f"most {us._MAX_LINK_VALUE_CHARS:,} from a link."
            )
        if param not in us._URL_PRESETS:
            continue
        state_key, coerce = us._URL_PRESETS[param]
        try:
            value = coerce(raw)
            if value is not None and state_key in us._CHOICE_STATE_PARSERS:
                value = us._CHOICE_STATE_PARSERS[state_key](value)
        except (ValueError, TypeError, OverflowError) as exc:
            raise ValueError(
                f"The app can't read {name}={us._shown_link_value(raw)}: {exc}"
            ) from exc
        if us._clamp_url_value(state_key, value) != value:
            lo, hi = us._URL_BOUNDED[state_key]
            raise ValueError(f"{name}={raw} is outside the app's range {lo}–{hi}.")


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
        from .session_keys import MATCH_VIEW_LINK_VALUES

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


def link_query(
    view: ViewRequest,
    source: LinkSource,
    *,
    match: str | None = None,
    match_view: str | None = None,
    aliases: Mapping[str, str] | None = None,
) -> str:
    """The query string of a link to ``dataset``'s reading, URL-encoded, no ``?``.

    The params are the ones 🔗 Share → Link writes for the same view: the
    dataset by name (with its share ID and the digest of its tables, when
    given; a dataset the app has itself by its ``?source=``, see
    `builtin_source_params`), the reading, the Comparisons subtab's *Match
    field* when ``match`` names one, then the figure settings.
    """
    from .url_state import settings_params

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
    state = options_state(view.settings)
    if state:
        # A link with layer switches and no duration scale is read as one
        # written before the fixed scale existed (`_apply_url_preset`), so the
        # scale always travels beside them, as Share writes it.
        state.setdefault("global_marker_size_scale", DEFAULT_MARKER_SIZE_SCALE)
    settings = settings_params(state)
    _check_link_values(settings)
    params.update(settings)
    if view.mode.animates:
        params["tab"] = "animation"
        # A linked replay draws fixations unless it says not to, as Share
        # writes it (`_build_share_query`).
        if params.get("show_fixations") == "0":
            params[REPLAY_FIXATIONS_PARAM] = "0"
    return encode_link(params)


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
    from .app import picker_name_for, public_dataset_registry
    from .url_state import (
        _SHAREABLE_SOURCES,
        CORPUS_SOURCE_TOKEN,
        PARAM_CORPUS,
        registry_corpus_slugs,
    )

    registry = public_dataset_registry()
    wanted = name.casefold()

    def named(choice: str) -> bool:
        shown = (
            choice,
            picker_name_for(choice, registry),
            aliases.get(choice) if aliases else None,
        )
        return any(str(n).casefold() == wanted for n in shown if n)

    for choice, token in _SHAREABLE_SOURCES.items():
        if named(choice):
            return {"source": token}
    for label, slug in registry_corpus_slugs().items():
        if named(label):
            return {"source": CORPUS_SOURCE_TOKEN, PARAM_CORPUS: slug}
    return None


def reading_id(value: object) -> str:
    """An ID as the app spells it (`data.stable_id`): ``101.0`` is ``"101"``."""
    import pandas as pd

    from .data import stable_id

    return "" if value in (None, "") else str(stable_id(pd.Series([value])).iloc[0])


def local_url(query: str, port: int = DEFAULT_PORT) -> str:
    """``query`` on the app at ``localhost:port``."""
    port = int(port)
    if not 0 < port < 65536:
        raise ValueError(f"port={port} is not a TCP port (1–65535).")
    return f"http://{LOCAL_HOST}:{port}/?{query}"
