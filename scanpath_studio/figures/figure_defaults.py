"""The figure options each API builder takes, at the app's default design.

`figure_options` lists them per builder (static, comparison, animation) with
the defaults a bare `api.plot_scanpath` call draws; `expand_palette` reads a
``palette=`` preset and every enumerated option before a builder sees them.
The API, the settings-file reader, the code snippets and the app's figure
rail all read the option sets from here, so none of them imports the API
for them.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from .figure_fields import (
    FIELDS,
    Context,
    FigureSettings,
    accepted,
    limits,
    parse_all,
    second_scanpath_only,
    value_type,
)
from .figure_fields import choices as option_choices
from .figure_mode import Mode
from .figure_style import (
    DEFAULT_BACKGROUND_COLOR,
    DEFAULT_FIXATION_HOVER_FIELDS,
    SACCADE_CLASS_ORDER,
    comparison_palette_style,
    default_word_hover_fields,
    palette_settings,
)

# The headless rendering is the app's default *Scanpath* design:
# fixations, saccades and the text, with word boxes, the heatmap and fixation
# numbers off (controls._VIZ_WIDGET_DEFAULTS), so a bare `plot_scanpath` /
# `render` draws the figure the app opens on. Turn a layer on with its keyword
# (`show_heatmap=True`). `heatmap_metric="counts"` is translated to the
# figure-level `None` in `api._figure_kwargs`, like rail_settings.build_figure_settings.
#
# Every option tracks the app's own default (controls._VIZ_WIDGET_DEFAULTS →
# controls._collect_viz_settings → rail_settings.build_figure_settings), so the same
# call renders the same picture headless as on screen. `figure_options()`
# prints the merged result.
FIGURE_CONTEXT_FIELDS = frozenset(
    {"canvas_width", "canvas_height", "base_font_size", "font_family"}
)
STATIC_FIGURE_PARAMS = frozenset(accepted("static")) - FIGURE_CONTEXT_FIELDS
#: Scanpaths C and D's own settings, which `extra_scanpaths` sets (one
#: `CompareScanpath` each), so they are not also loose keywords.
EXTRA_SCANPATH_FIELDS = frozenset(
    {
        "labels_extra",
        "styles_extra",
        "canvases_extra",
        "stimulus_images_extra",
        "fixation_flags_extra",
    }
)
#: `layout`, `compare_stimulus`, `trial_labels` and `canvas_b` are named
#: parameters of `compare_scanpaths`, so they are not also loose keywords.
COMPARISON_FIGURE_PARAMS = frozenset(accepted("comparison")) - (
    FIGURE_CONTEXT_FIELDS
    | EXTRA_SCANPATH_FIELDS
    | {"layout", "compare_stimulus", "trial_labels", "canvas_b"}
)

ANIMATION_FIGURE_PARAMS = (
    frozenset(accepted("animation"))
    - FIGURE_CONTEXT_FIELDS
    - EXTRA_SCANPATH_FIELDS
    - {"playback_speed", "autoplay"}
) | {"fixations_b", "words_b"}

#: The options that change one reading's replay and no still figure: what an
#: export bundle's videos take beside the options of its figures.
REPLAY_ONLY_PARAMS = frozenset(
    name
    for name in ANIMATION_FIGURE_PARAMS - STATIC_FIGURE_PARAMS
    if not second_scanpath_only(name)
)

#: Every figure option at the app's default *Scanpath* design: the builders'
#: own default (`FigureSettings`), and below, the ones the app opens on with
#: another. ``show_raw_gaze`` is not among them: a call draws raw gaze when
#: it passes the samples (`plot_scanpath`'s ``raw_gaze``).
CANONICAL_FIGURE_DEFAULTS: dict[str, Any] = FigureSettings.defaults(
    option.name
    for option in FIELDS
    if not isinstance(option, Context) and option.name != "show_raw_gaze"
) | dict(
    show_word_boxes=False,
    show_fixation_index=False,
    show_heatmap=False,
    heatmap_metric="duration_ms",
    saccade_types=list(SACCADE_CLASS_ORDER),
    background_color=DEFAULT_BACKGROUND_COLOR,
    fit_to_monitor=True,
    # The A/B legend is on, as in the app.
    show_legend=True,
    word_hover_fields=default_word_hover_fields(),
    fixation_hover_fields=list(DEFAULT_FIXATION_HOVER_FIELDS),
)


def resolve_palette(value: object) -> str:
    """The `figure_style.PALETTES` name ``value`` stands for: the app's name
    (``"Print / grayscale"``) or its short name (``"print"``), any case.
    Raises ``ValueError`` otherwise."""
    from .plots import normalize_palette

    return normalize_palette(value)


def check_colorscales(overrides: dict[str, Any]) -> None:
    """Name the option when Plotly doesn't know a color scale, rather than let
    Plotly raise its own lower-cased ``PlotlyError`` from inside the builder."""
    from plotly.colors import get_colorscale
    from plotly.exceptions import PlotlyError

    for key in ("heatmap_colorscale", "fixation_colorscale"):
        value = overrides.get(key)
        if not isinstance(value, str):
            continue
        try:
            get_colorscale(value)
        except PlotlyError:
            raise ValueError(
                f"{key}={value!r} is not a Plotly color scale. Any named scale "
                "works, e.g. Viridis, Greens, Blues, Cividis; append _r to "
                "reverse one."
            ) from None


def expand_palette(
    overrides: dict[str, Any], *, comparing: bool = False
) -> dict[str, Any]:
    """Expand a ``palette=`` override into the color kwargs it stands for.

    ``palette`` names a set of color defaults tuned for a medium — screen,
    colorblind viewers, a black & white print, a projector. It's a *preset*, so
    any color the caller also passes explicitly wins over it::

        sps.plot_scanpath(w, f, palette="Print / grayscale")
        sps.plot_scanpath(w, f, palette="Default (colorblind-safe)", saccade_color="#000")

    The palette itself isn't a figure kwarg, so it's consumed here rather than
    forwarded. Raises on an unknown name — a silent fallback to the default
    palette would quietly produce the wrong figure for a print run.

    Every enumerated option is read here too (`figure_fields.parse_all`):
    ``heatmap_norm="log"`` is ``"Log"``, and a value that is none of the
    choices raises rather than drawing the default.
    """
    overrides = parse_all(overrides)
    check_colorscales(overrides)
    name = overrides.get("palette")
    if name is None:
        return overrides
    name = resolve_palette(name)  # "print", "high-contrast", any case or spelling
    expanded = dict(overrides)
    expanded.pop("palette")
    # `word_label_color` is `text_color` on the figure builders.
    settings = palette_settings(name)
    settings["text_color"] = settings.pop("word_label_color")
    for key, value in settings.items():
        expanded.setdefault(key, value)
    if comparing:
        for idx, side in enumerate(("style_a", "style_b")):
            expanded[side] = {
                **comparison_palette_style(name, idx),
                **(expanded.get(side) or {}),
            }
    return expanded


def figure_options(kind: str = "static", *, choices: bool = False) -> dict[str, Any]:
    """List figure options and their default values.

    The defaults follow the app's Scanpath design. Some accepted keywords affect
    only certain views. For example, ``fixation_index_font_color`` sets the fixation index
    color for a single scanpath. With two scanpaths, each index takes its
    scanpath's fixation color. The *Figure options* table lists the views and
    matching ``render`` flags.

    Args:
        kind: ``"static"`` for [`plot_scanpath`][scanpath_studio.api.plot_scanpath],
            ``"animation"`` for
            [`animate_scanpath`][scanpath_studio.api.animate_scanpath] (which takes a
            subset), or ``"comparison"`` for
            [`compare_scanpaths`][scanpath_studio.api.compare_scanpaths].
        choices: Map each name to a dict describing it instead:

            - ``"default"``: the default value.
            - ``"choices"``: the tuple of values an enumerated option takes
              (``heatmap_norm``: ``("Linear", "Log")``), or ``None`` for a free one.
              An enumerated option takes any spelling of a choice, ignoring case,
              spaces, ``-`` and ``_``, so the CLI's ``"log"`` and ``"mark-border"``
              work, and raises ``ValueError`` listing them for anything else.
            - ``"type"``: the kind of value: ``"switch"``, ``"number"``,
              ``"integer"``, ``"color"``, ``"choice"``, ``"column"`` (a column's
              name), ``"text"``, ``"pair"`` (two numbers), ``"names"`` (a list of
              names), ``"mapping"``, ``"table"`` or ``"context"`` (one the
              function works out itself; the description says how).
            - ``"bounds"``: ``(low, high)`` for a number held to a range (an
              opacity's ``(0.0, 1.0)``), else ``None``. A value outside raises
              ``ValueError``.
            - ``"flags"``: the ``render`` flags that set it; empty for none.
            - ``"description"``: what it does, in the words of the flag that
              changes its default, or in the registry's own for an option no
              flag sets.

    Returns:
        ``{name: default}``, or ``{name: details}`` with ``choices``, sorted by
        name.

    Raises:
        ValueError: An unknown ``kind``.

    Examples:
        ```python
        {k: v for k, v in sps.figure_options().items() if k.startswith("show_")}
        ```
    """
    mode = Mode.from_builder(kind)
    if mode is Mode.STATIC:
        params = STATIC_FIGURE_PARAMS
        defaults = FigureSettings.defaults(params) | CANONICAL_FIGURE_DEFAULTS
    elif mode.animates:
        params = ANIMATION_FIGURE_PARAMS
        defaults = FigureSettings.defaults(params) | animation_defaults()
    else:
        # `compare_scanpaths` validates against this set, and its TypeError
        # points the caller here — so it has to be answerable.
        params = COMPARISON_FIGURE_PARAMS
        defaults = FigureSettings.defaults(params) | {
            key: value
            for key, value in CANONICAL_FIGURE_DEFAULTS.items()
            if key in COMPARISON_FIGURE_PARAMS
        }
    options = {}
    for name in sorted(params):
        if name in defaults:
            # Some public defaults are ordered field lists. Return an independent
            # value so callers can edit the option reference without changing the
            # canonical defaults used by every later plot.
            options[name] = deepcopy(defaults[name])
        else:  # pragma: no cover - every option is a FigureSettings field
            options[name] = None
    if choices:
        return {
            name: _option_details(name, default) for name, default in options.items()
        }
    return options


def _option_details(name: str, default: object) -> dict[str, Any]:
    """``figure_options(choices=True)``'s entry for the option ``name``."""
    from ..cli import option_description
    from .code_snippet import option_flags

    return {
        "default": default,
        "choices": option_choices(name),
        "type": value_type(name),
        "bounds": limits(name),
        "flags": option_flags(name),
        "description": option_description(name, default),
    }


def animation_defaults() -> dict[str, Any]:
    """The canonical defaults the animation builder can actually take."""
    return {
        key: value
        for key, value in CANONICAL_FIGURE_DEFAULTS.items()
        if key in ANIMATION_FIGURE_PARAMS
    }
