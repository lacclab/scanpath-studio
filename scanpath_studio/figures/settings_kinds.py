"""What each saved setting is, and the one reader every way in shares.

A session key that holds a setting has one `Setting` in `SETTINGS`: a toggle,
a colour, a closed choice, a bounded number, a range… From it follow how a
link's text is read (`read_text`, `read_link_value`), how a link's number is
held to its control's range (`clamp`), and how a value from a settings file, a
design or the recovery cache is checked before it is seeded
(`sanitize_session_value`). Figure options take their kind, bounds and
choices from `figure_fields.FIELDS`; the table spells out only the editor's
own controls and the options whose control differs from the figure option.

`LINK_FIELDS` is every setting a link carries, with the param it is released
under and how its value is spelt there (`WireType`), which follows from the
setting. `LINK_PARAMS` maps every param a link can carry to the session key it sets,
in the order a link is read: when two params set one key, the first wins.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import Enum, StrEnum
from types import MappingProxyType
from typing import cast

from ..analysis.alignment import OPTIONS as ALIGN_OPTIONS
from ..dataio.column_names import encode_field_list, json_field_list, split_field_list
from ..dataio.item_annotations import chosen_tags
from ..dataio.selection import read_names, write_names
from ..shared.constants import EYE_CHOICES, parse_switch
from ..shared.link_names import LINK_ALIASES, option_name, state_key
from . import figure_fields as ff
from .figure_style import (
    BG_CHOICES,
    COLOR_BARS,
    COLORSCALES,
    CROP_MARGIN_BOUNDS,
    CUSTOM_PALETTE,
    FIXATION_FLAG_CATEGORIES,
    FIXATION_FLAG_MARKERS,
    FIXATION_FLAG_MODES,
    FIXATION_FLAG_THRESHOLD_BOUNDS,
    HEATMAP_SIGMA_BOUNDS,
    LEGEND_ARRANGEMENTS,
    LEGEND_KINDS,
    MARKER_DURATION_BOUNDS,
    NO_SACCADE_TYPES,
    ORDER_FONT_SIZE_BOUNDS,
    PALETTES,
    PLAYBACK_SPEED_OPTIONS,
    PRINT_DPI_BOUNDS,
    PRINT_WIDTH_BOUNDS,
    SACCADE_CLASS_EDITABLE,
    SACCADE_CLASS_ORDER,
    SACCADE_DASH_OPTIONS,
    SNAP_POSITION_BOUNDS,
    STIMULUS_IMAGE_OFFSET_BOUNDS,
    TICK_STEP_BOUNDS,
    canonical_legend_position,
)

#: The longest figure text (title, caption, Illustration label, legend label) a
#: link may carry, and the longest value any other param may. Far beyond
#: anything a figure shows; a longer value is a mangled or hostile link.
_MAX_LINK_TEXT_CHARS = 500
MAX_LINK_VALUE_CHARS = 2000

#: The exact option spellings the two compare `st.segmented_control`s hold.
#: A segmented control raises when session state carries a value outside its
#: options, so a link's spelling has to be checked before it is seeded.
_COMPARE_LAYOUT_OPTIONS = ("Overlay", "Side by side", "Stacked")
_COMPARE_STIMULUS_OPTIONS = ("Both", "A", "B")

# Widget bounds of the recording setup and the marker sizes, mirrored from
# `app.render_canvas_controls` and the rail's sliders.
_CANVAS_BOUNDS = (100, 10000)
_FONT_BOUNDS = (6, 72)
_MARKER_BOUNDS = (4, 40)

#: The one colour spelling every `st.color_picker` holds and every figure
#: builder accepts. The saved-config reader and the deep link both check
#: colours against it.
HEX_COLOR = re.compile(r"#[0-9A-Fa-f]{6}")

#: A markup tag: `<` + a letter (or `/` + a letter) up to the next `>`. Plotly
#: draws a small HTML subset in a figure's title and caption, and `<a href>` in
#: it is a working link. Requiring a letter after `<` keeps a literal `<->` or
#: `a < b` in a title intact.
_MARKUP_TAG = re.compile(
    r"</?(?:a|b|br|em|i|s|sub|sup|span|strong|u|img|iframe|script|style|svg)"
    r"(?=[\s/>])[^<>]*>",
    re.IGNORECASE,
)


def coerce_bool(v: object) -> bool:
    """A link's or settings file's on/off value (`constants.parse_switch`).
    Anything else raises, so ``?show_heatmap=maybe`` is reported, not read
    as on."""
    flag = parse_switch(v)
    if flag is None:
        raise ValueError(f"not an on/off value: {v!r}")
    return flag


def _parse_finite_float(v: object) -> float:
    """A number, raising on ``nan``, ``inf`` and anything that overflows to it
    (``1e309``) — no widget or figure can hold one."""
    number = float(str(v).strip())
    if not math.isfinite(number):
        raise ValueError(f"not a finite number: {v!r}")
    return number


def _parse_int(v: object) -> int:
    """A whole number; ``12.0`` reads as 12, ``12.5`` and non-finite values raise."""
    number = _parse_finite_float(v)
    if number != int(number):
        raise ValueError(f"not a whole number: {v!r}")
    return int(number)


def _parse_pair(v: object, parse: Callable[[str], float]) -> tuple[float, float]:
    parts = str(v).split(",")
    if len(parts) != 2:
        raise ValueError(f"not a lo,hi pair: {v!r}")
    a, b = (parse(x) for x in parts)
    return (min(a, b), max(a, b))


def _parse_int_range(v: object) -> tuple[float, float]:
    return _parse_pair(v, lambda x: int(_parse_finite_float(x)))


def _parse_float_range(v: object) -> tuple[float, float]:
    return _parse_pair(v, _parse_finite_float)


def parse_fixation_window(value: str) -> tuple[int, int]:
    # Released links accept either order for the two positive endpoints.
    return ff.fixation_window(value.split(","), order_bounds=True)


def _parse_saccade_types(v: object) -> list[str]:
    """The saccade reading-class filter carried by a Share link.

    Comma-separated class names (``regression,return_sweep``). An unknown name
    raises, so a link written against a build with different classes surfaces the
    reader's "Ignored the link's invalid …" warning instead of quietly showing a figure
    with the wrong saccades in it. The result is ordered by
    ``SACCADE_CLASS_ORDER`` to match what the multiselect writes.
    """
    names = [part.strip() for part in str(v).split(",") if part.strip()]
    if names == [NO_SACCADE_TYPES]:
        return names
    unknown = [n for n in names if n not in SACCADE_CLASS_ORDER]
    if unknown:
        raise ValueError(f"unknown saccade class: {', '.join(unknown)}")
    return [cls for cls in SACCADE_CLASS_ORDER if cls in set(names)]


#: The Comparisons grid's panels per row (its *Columns* slider).
MATCH_COLUMN_BOUNDS = (1, 4)
#: The params whose value is a list of fields: a link spells one with a comma
#: in it as a JSON array, under ``<param>_json``.
_FIELD_LIST_PARAMS = (
    "word_hover_fields",
    "fixation_hover_fields",
    "trial_summary_fields",
)


#: The params whose value is a list of names (`selection.write_names`): picked
#: fixations or words, or tags.
_NAME_LIST_PARAMS = (
    "selected_fixations",
    "selected_words",
    "fixclass_tagged_tags",
    "highlight_tags",
)


def _saccade_types_value(value: object) -> list[str]:
    """A stored class filter: the multiselect's list, or a link's text."""
    if isinstance(value, (list, tuple)):
        value = ",".join(str(item) for item in value)
    return _parse_saccade_types(value)


def _parse_hex_color(v: object) -> str:
    """A colour param → ``#rrggbb``, raising on anything else.

    A colour reaches Plotly straight from session state on the render path, so
    ``?fixation_index_font_color=zzz`` would raise inside the figure builder — before
    the picker that would have coerced it ever renders. Raising here instead
    turns a mangled link into the reader's "Ignored the link's invalid …" warning.
    """
    text = str(v).strip()
    if not HEX_COLOR.fullmatch(text):
        raise ValueError(f"not a #rrggbb color: {text!r}")
    return text


def strip_markup(v: object) -> str:
    """Remove active HTML tags from imported labels, preserving linguistic tags.

    For figure text that arrives from someone else — a share link, a saved
    config — which must not be able to put a clickable link to anywhere in the
    recipient's figure (``?title_pattern=<a href="…">Session expired</a>``).
    What a user types into the box themselves is theirs and is left alone. It
    repeats until nothing changes, so a tag split around another
    (``<<b>a href=…>``) cannot reassemble itself.
    """
    text = str(v)
    while True:
        stripped = _MARKUP_TAG.sub("", text)
        if stripped == text:
            return text
        text = stripped


def _parse_figure_text(v: object) -> str:
    """Figure text from a link: at most `_MAX_LINK_TEXT_CHARS`, markup stripped.

    A longer value raises, so a 20,000-character title becomes the reader's
    "Ignored the link's invalid …" notice instead of text drawn across the plot.
    """
    text = str(v)
    if len(text) > _MAX_LINK_TEXT_CHARS:
        raise ValueError(f"longer than {_MAX_LINK_TEXT_CHARS} characters")
    return strip_markup(text)


def parse_playback_speed(v: object) -> float:
    """A replay speed → the ⚙ Playback slider's own option.

    It is an `st.select_slider`, which raises on a value outside its options,
    so ``?playback_speed=3.3`` is rejected here (the "Ignored the link's invalid …"
    warning) rather than wedging the popover.
    """
    if not isinstance(v, (int, float, str)):
        raise TypeError(f"not a playback speed: {v!r}")
    speed = _float(v)
    for option in PLAYBACK_SPEED_OPTIONS:
        if math.isclose(speed, option):
            return option
    raise ValueError(f"not a playback speed the slider offers: {v!r}")


def _colorscale_value(value: object) -> str:
    """A colour scale the figure can draw: one of the menu's, matched ignoring
    case, or any other Plotly named scale (``Jet``, ``Viridis_r``), which a
    link has always drawn and the CLI and API accept."""
    text = str(value).strip()
    for name in COLORSCALES:
        if name.casefold() == text.casefold():
            return name
    from plotly.colors import get_colorscale
    from plotly.exceptions import PlotlyError

    try:
        get_colorscale(text)
    except PlotlyError as exc:
        raise ValueError(f"not a colour scale: {value!r}") from exc
    return text


def legend_size(value: object) -> int:
    """A legend's text size, clamped to its box's 6–72 px (``None`` = Auto
    passes before this is called)."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise TypeError(f"not a text size: {value!r}")
    try:
        size = int(value)
    except OverflowError:  # an infinite float
        raise ValueError(f"not a text size: {value!r}") from None
    return max(6, min(72, size))


def _legend_position(value: object) -> str:
    """A legend's position, one of `LEGEND_POSITIONS`."""
    position = canonical_legend_position(value)
    if position is None:
        raise ValueError(f"not a legend position: {value!r}")
    return position


def _float(value: float | str) -> float:
    """``float(value)``, with an integer too large for a float (a hand edit's
    run of digits) refused as the ``ValueError`` every reader here catches."""
    try:
        return float(value)
    except OverflowError:
        raise ValueError("not a finite number: too large") from None


def _bounded_number(value: object, lo: float | None, hi: float | None) -> float:
    """``value`` as a finite number of the bounds' type, clamped to them."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise TypeError(f"not a number: {value!r}")
    number = _float(value)
    if not math.isfinite(number):
        raise ValueError(f"not a finite number: {value!r}")
    if lo is not None:
        number = max(lo, number)
    if hi is not None:
        number = min(hi, number)
    return int(number) if _whole((lo, hi)) else number


# --- The kinds of setting ---------------------------------------------------


class Spelling(Enum):
    """How a value is matched against a `Choice`'s options."""

    #: An option as it is, or a string equal to one ignoring case.
    CASE = "case"
    #: An option exactly as it is spelt.
    EXACT = "exact"
    #: Text trimmed, hyphens read as spaces, matched ignoring case.
    WORDS = "words"
    #: Text trimmed, matched ignoring case.
    TRIM = "trim"
    #: Text trimmed, matched exactly.
    TRIM_EXACT = "trim_exact"


@dataclass(frozen=True)
class Toggle:
    """On or off: a link's ``1``/``0`` (`coerce_bool`), stored as a bool."""


@dataclass(frozen=True)
class Color:
    """``#rrggbb``. ``blank_ok``: a stored ``""`` (one scanpath's box, fill or
    raw-gaze colour following the figure's) is kept; a link never carries it."""

    blank_ok: bool = False


@dataclass(frozen=True)
class Text:
    """Free text: a string. From a link at most `_MAX_LINK_TEXT_CHARS`, with
    its markup stripped."""


@dataclass(frozen=True)
class DataField:
    """A column of the data, or unset: the rail heals it against the data."""


@dataclass(frozen=True)
class Choice:
    """One of ``options``, returned as the option is spelt.

    ``link`` is how a link's text is matched and ``stored`` how a value from
    a file or the cache is; ``what`` names the setting in a refused link's
    error. ``blank_ok``: a stored ``""`` is kept (it follows the figure's own
    value); a link never carries it."""

    options: tuple[str, ...]
    link: Spelling = Spelling.CASE
    what: str = "widget's options"
    stored: Spelling = Spelling.CASE
    blank_ok: bool = False


@dataclass(frozen=True)
class Bounded:
    """A number clamped to its control's ``bounds``: whole iff both bounds
    are. ``field`` is the figure option whose hard limits a link's text is
    held to (`figure_fields.parse_text`). ``blank_ok``: ``None`` is a value
    the control takes (the print width's blank)."""

    bounds: tuple[float, float]
    field: str | None = None
    blank_ok: bool = False


@dataclass(frozen=True)
class Range:
    """Two numbers, sorted; ``bounds`` clamps both (whole numbers iff the
    bounds are). Without bounds the rail draws the range as given."""

    bounds: tuple[float, float] | None = None
    #: Two equal ends are refused: an axis range needs a width.
    distinct: bool = False


def _distinct(setting: Range, pair: tuple[float, float]) -> tuple[float, float]:
    if setting.distinct and pair[0] == pair[1]:
        raise ValueError(f"a range needs two different ends: {pair!r}")
    return pair


def _whole(bounds: tuple[float | None, float | None] | None) -> bool:
    """Whether a control with these bounds takes whole numbers only: both
    bounds are ints. A range with no bounds takes any number."""
    return bounds is not None and all(isinstance(b, int) for b in bounds)


@dataclass(frozen=True)
class Window:
    """The fixation window: two whole numbers, re-expanded to each reading."""


@dataclass(frozen=True)
class Custom:
    """Where no other kind fits: ``read`` turns a link's text into the value,
    and ``check`` (if any) holds the value, from a link or stored, to what
    the control takes. Without ``check`` a stored value passes as it is."""

    read: Callable[[str], object] = str
    check: Callable[[object], object] | None = None


Setting = Toggle | Color | Text | DataField | Choice | Bounded | Range | Window | Custom


def spell(choice: Choice, value: object, spelling: Spelling) -> str:
    """``value`` as one of ``choice``'s options, matched by ``spelling``."""
    if spelling in (Spelling.CASE, Spelling.EXACT):
        for option in choice.options:
            if option == value:
                return option
        if spelling is Spelling.CASE and isinstance(value, str):
            for option in choice.options:
                if option.casefold() == value.casefold():
                    return option
        raise ValueError(f"not one of the {choice.what}: {value!r}")
    # Raising rather than falling back to a default turns a mangled link into
    # the reader's "Ignored the link's invalid …" warning instead of a wedged
    # widget. Words read a hyphen as a space, so the CLI's
    # `--compare-layout side-by-side` and the link agree on one spelling.
    name = str(value).strip()
    words = spelling is Spelling.WORDS
    key = name.replace("-", " ") if words else name
    for option in choice.options:
        if (
            option == key
            if spelling is Spelling.TRIM_EXACT
            else option.lower() == key.lower()
        ):
            return option
    raise ValueError(f"unknown {choice.what} {str(value) if words else name!r}")


# --- The table --------------------------------------------------------------

# Figure options with no scalar control of their own: composite settings,
# data the caller supplies, or drawing results. Compound settings such as
# fixation flags have individual controls.
_WITHOUT_SCALAR_CONTROL = frozenset(
    {
        "background_color",
        "stimulus_image",
        "stimulus_image_b",
        "stimulus_images_extra",
        "stimulus_image_origin",
        "stimulus_image_origin_b",
        "stimulus_image_size",
        "stimulus_image_size_b",
        "canvas_b",
        "canvases_extra",
        "color_by_line",
        "color_categories",
        "column_labels",
        "compare_stimulus",
        "connector_y",
        "fixation_flags",
        "fixation_flags_b",
        "fixation_flags_extra",
        "illustration_reasons",
        "label_a",
        "label_b",
        "labels_extra",
        "layout",
        "legend_layout",
        "saccade_type_colors",
        "show_connectors",
        "show_legend",
        "style_a",
        "style_b",
        "styles_extra",
        "trial_labels",
        "heatmap_column",
        "heatmap_title",
    }
)


def _figure_setting(option: ff.Field) -> Setting | None:
    """A figure option's control, where the option's kind says what it is."""
    match option:
        case ff.Switch():
            return Toggle()
        case ff.Color():
            return Color()
        case ff.Choice(values=values):
            return Choice(values)
        case ff.Number(bounds=(lo, hi)):
            return Bounded((lo, hi), field=option.name)
    return None


#: The figure options' controls, in the figure registry's order. ``None``
#: where `_settings` spells the control out.
_FIGURE: Mapping[str, Setting | None] = MappingProxyType(
    {
        state_key(option.name): _figure_setting(option)
        for option in ff.FIELDS
        if option.name not in _WITHOUT_SCALAR_CONTROL
    }
)


def _tag_list(v: object) -> list[str]:
    """A highlight's stored tags. Anything but text or a list of it is refused:
    read as no tags, it would mark every tagged item."""
    if not isinstance(v, (str, list, tuple, set, frozenset)):
        raise TypeError(f"not a list of tags: {v!r}")
    return chosen_tags(v)


def _words(name: str, what: str) -> Choice:
    """The figure option ``name``'s menu, a link's text read as words."""
    return Choice(ff.choice(name).values, link=Spelling.WORDS, what=what)


#: Each comparison scanpath's own keys, A to D.
_SIDES = ("cmp0", "cmp1", "cmp2", "cmp3")


def _settings() -> dict[str, Setting | None]:
    """Every setting a link carries. The editor's own controls follow the
    figure options; within each wire kind they are in the order a link
    writes them."""
    flag_mode = Choice(
        tuple(FIXATION_FLAG_MODES), link=Spelling.WORDS, what="fixation-flag mode"
    )
    return {
        **_FIGURE,
        # The editor's own controls.
        **dict.fromkeys(
            map(
                state_key,
                [
                    "heatmap_opacity_auto",
                    "fixation_colorbar_length_auto",
                    "heatmap_colorbar_length_auto",
                    "raw_gaze_colorbar_length_auto",
                    "show_stimulus",
                    "drift_connectors",
                    "heatmap_sigma_auto",
                    "show_title",
                    "show_caption",
                    "show_x_axis_title",
                    "show_y_axis_title",
                    "coordinate_grid_auto",
                    "crop_margin_auto",
                    "preproc_enabled",
                    "preproc_blink_adjacent",
                    "show_legend",
                    "use_stimulus_font_pt",
                    "show_chips",
                    "match_selected",
                    "fix_range_all_trials",
                    "cmp_a_hollow_fixations",
                    "cmp_b_hollow_fixations",
                    "cmp_c_hollow_fixations",
                    "cmp_d_hollow_fixations",
                ],
            ),
            Toggle(),
        ),
        "export_figure_width_unit": Choice(
            ("mm", "in"), link=Spelling.WORDS, what="width unit", stored=Spelling.WORDS
        ),
        # A blank print width keeps the figure's own size.
        "export_figure_width": Bounded(PRINT_WIDTH_BOUNDS, blank_ok=True),
        "export_figure_dpi": Bounded(PRINT_DPI_BOUNDS),
        # The picker matches case-insensitively, as `cli.render
        # --drift-correction` does.
        "global_drift_correction": Choice(
            ALIGN_OPTIONS,
            link=Spelling.TRIM,
            what="drift-correction algorithm",
            stored=Spelling.TRIM,
        ),
        "global_palette": Choice((*PALETTES, CUSTOM_PALETTE)),
        "global_bg_choice": Choice(BG_CHOICES),
        "global_bg_custom": Color(),
        "global_illustration_label": Choice(("Auto", "Show", "Hide")),
        "global_preproc_short_policy": Choice(
            ("Off", "Merge", "Merge then discard", "Discard")
        ),
        "global_title_pattern": Text(),
        "global_caption_pattern": Text(),
        "single_compare_layout": Choice(
            _COMPARE_LAYOUT_OPTIONS,
            link=Spelling.WORDS,
            what="compare layout",
            stored=Spelling.WORDS,
        ),
        "single_compare_stimulus": Choice(
            _COMPARE_STIMULUS_OPTIONS,
            link=Spelling.WORDS,
            what="compare stimulus source",
            stored=Spelling.WORDS,
        ),
        "single_eye": Choice(
            EYE_CHOICES, link=Spelling.WORDS, what="eye", stored=Spelling.WORDS
        ),
        "single_data_panel": Choice(
            ("Off", "Fixations", "AOIs"),
            link=Spelling.WORDS,
            what="data panel",
            stored=Spelling.WORDS,
        ),
        # The trial summary's fields, in order; the picker drops one the
        # dataset lacks. An empty list shows no field.
        "trial_chip_fields": Custom(read=split_field_list),
        "multi_n_cols": Bounded(MATCH_COLUMN_BOUNDS),
        **{f"global_saccade_color_{kind}": Color() for kind in SACCADE_CLASS_EDITABLE},
        **{
            f"global_fixclass_{c}_{part}": setting
            for c in FIXATION_FLAG_CATEGORIES
            for part, setting in (
                ("mode", flag_mode),
                (
                    "symbol",
                    Choice(
                        tuple(FIXATION_FLAG_MARKERS),
                        link=Spelling.TRIM_EXACT,
                        what="fixation-flag marker",
                    ),
                ),
                ("color", Color()),
            )
        },
        # Each scanpath's style: "" follows the figure's colour or scale.
        **{
            f"{side}_{name}": setting
            for side in _SIDES
            for name, setting in (
                ("fixation_color", Color()),
                ("saccade_color", Color()),
                (
                    "saccade_style",
                    Choice(
                        tuple(SACCADE_DASH_OPTIONS),
                        link=Spelling.TRIM,
                        what="line style",
                    ),
                ),
                ("label_pattern", Text()),
                ("word_box_color", Color(blank_ok=True)),
                ("word_box_fill_color", Color(blank_ok=True)),
                ("raw_gaze_color", Color(blank_ok=True)),
                (
                    "heatmap_colorscale",
                    Choice(
                        tuple(COLORSCALES),
                        link=Spelling.EXACT,
                        what="app's color scales",
                        blank_ok=True,
                    ),
                ),
            )
        },
        # B's, C's and D's own filters (A's are the rail's `global_*`).
        **{
            f"{side}_saccade_types": Custom(check=_saccade_types_value)
            for side in _SIDES[1:]
        },
        **{
            f"{side}_fixclass_{c}_mode": flag_mode
            for side in _SIDES[1:]
            for c in FIXATION_FLAG_CATEGORIES
        },
        **{
            f"{side}_fixclass_{kind}_threshold_ms": Bounded(
                FIXATION_FLAG_THRESHOLD_BOUNDS
            )
            for side in ("global", *_SIDES[1:])
            for kind in ("short", "long")
        },
        # The editor's own ranges. Mirrors the widgets
        # (`app.render_canvas_controls`, the rail, the Export subtab's boxes).
        "global_preproc_short_threshold_ms": Bounded((1.0, 500.0)),
        "global_preproc_merge_distance_chars": Bounded((0.25, 10.0)),
        "global_stimulus_image_offset_x": Bounded(STIMULUS_IMAGE_OFFSET_BOUNDS),
        "global_stimulus_image_offset_y": Bounded(STIMULUS_IMAGE_OFFSET_BOUNDS),
        "global_stimulus_image_scale": Bounded((0.25, 3.0)),
        "global_monitor_width_mm": Bounded((100.0, 3000.0)),
        "global_viewing_distance_mm": Bounded((100.0, 3000.0)),
        "global_display_dpi": Bounded((20.0, 1000.0)),
        "global_stimulus_font_pt": Bounded((4.0, 144.0)),
        # Each scanpath's style keys, held as the figure option of that name.
        **{
            f"{side}_{key}": _FIGURE[f"global_{key}"]
            for side in _SIDES
            for key in (
                "saccade_width",
                "fixation_opacity",
                "word_box_line_opacity",
                "word_box_fill_opacity",
            )
        },
        "single_fix_range": Window(),
        "single_compare_fix_range": Window(),
        # C's and D's (`session_keys.COMPARE_EXTRA_FIX_RANGES`).
        **{f"single_compare{slot}_fix_range": Window() for slot in (2, 3)},
        **{f"{side}_marker_size_range": Range(_MARKER_BOUNDS) for side in _SIDES},
        # Figure options whose control differs from the option.
        "global_canvas_width": Bounded(_CANVAS_BOUNDS),
        "global_canvas_height": Bounded(_CANVAS_BOUNDS),
        "global_base_font_size": Bounded(_FONT_BOUNDS),
        **dict.fromkeys(("global_font_family", "global_highlight_column"), Custom()),
        **dict.fromkeys(
            (
                "global_color_by",
                "global_word_hover_measure",
                "global_x_field",
                "global_y_field",
            ),
            DataField(),
        ),
        "global_illustration_text": Text(),
        **dict.fromkeys(
            ("global_word_hover_fields", "global_fixation_hover_fields"),
            Custom(read=split_field_list),
        ),
        "global_saccade_types": Custom(check=_saccade_types_value),
        **dict.fromkeys(
            ("global_fixation_colorscale", "global_heatmap_colorscale"),
            Custom(check=_colorscale_value),
        ),
        # The fixations and words picked by hand, by name.
        **dict.fromkeys(
            ("single_selected_fixations", "single_selected_words"),
            Custom(read=read_names),
        ),
        **dict.fromkeys(
            ("global_fixclass_tagged_tags", "global_highlight_tags"),
            Custom(read=read_names, check=_tag_list),
        ),
        "global_selected_word_style": _words("selected_word_style", "word mark"),
        "single_playback_speed": Custom(check=parse_playback_speed),
        "global_heatmap_style": Choice(
            ff.choice("heatmap_style").values,
            link=Spelling.EXACT,
            stored=Spelling.EXACT,
        ),
        "global_saccade_style": Choice(tuple(SACCADE_DASH_OPTIONS)),
        "global_marker_size_scale": _words("marker_size_scale", "marker size scale"),
        "global_fixation_index_position": _words(
            "fixation_index_position", "order label position"
        ),
        "global_gaze_history": _words("gaze_history", "gaze history"),
        **{
            f"global_{bar}_colorbar_orientation": _words(
                f"{bar}_colorbar_orientation", "color bar orientation"
            )
            for bar in COLOR_BARS
        },
        "global_heatmap_metric": Choice(("duration_ms", "counts")),
        # The controls' own ranges, for numbers the figure takes unbounded.
        "global_heatmap_sigma_px": Bounded(HEATMAP_SIGMA_BOUNDS),
        "global_line_spacing": Bounded((1.0, 10.0)),
        "global_fixation_index_font_size": Bounded(ORDER_FONT_SIZE_BOUNDS),
        "global_anim_grid_step_ms": Bounded((20, 500)),
        "global_anim_max_frames": Bounded((30, 2000)),
        "global_fixation_snap_position": Bounded(SNAP_POSITION_BOUNDS),
        "global_coordinate_grid_spacing": Bounded((10.0, 5000.0)),
        "global_crop_margin": Bounded(CROP_MARGIN_BOUNDS),
        **{
            f"global_{bar}_colorbar_tickfont_size": Bounded((6, 20))
            for bar in COLOR_BARS
        },
        "global_marker_size_range": Range(_MARKER_BOUNDS),
        "global_marker_duration_range": Range(MARKER_DURATION_BOUNDS),
        "global_fixation_color_range": Range(),
        "global_heatmap_color_range": Range(),
        # The screen view's own axis limits: absent while the axis is Auto.
        "global_x_range": Range(distinct=True),
        "global_y_range": Range(distinct=True),
        # A chart axis's title (blank: the field's name), shown unless its
        # switch is off; its ticks (a blank step lets Plotly choose) and its
        # limits, absent while the axis fits what is drawn.
        **dict.fromkeys(
            (
                "global_x_axis_title",
                "global_y_axis_title",
                "global_x_tick_suffix",
                "global_y_tick_suffix",
            ),
            Text(),
        ),
        **{
            f"global_{axis}_tick_step": Bounded(
                TICK_STEP_BOUNDS, field=f"{axis}_tick_step", blank_ok=True
            )
            for axis in ("x", "y")
        },
        "global_chart_x_range": Range(distinct=True),
        "global_chart_y_range": Range(distinct=True),
    }


#: Settings a link carries in params of their own (each legend's
#: ``legend_<kind>``, the figure mode) or not at all (whether a fixation
#: window was set by hand).
_UNLINKED: dict[str, Setting] = {
    **dict.fromkeys(
        (
            "single_animate",
            "single_compare_toggle",
            "single_fix_range_user_set",
            "single_compare_fix_range_user_set",
            "single_compare2_fix_range_user_set",
            "single_compare3_fix_range_user_set",
        ),
        Toggle(),
    ),
    **{
        key: setting
        for kind in LEGEND_KINDS
        for key, setting in (
            (f"global_legend_{kind}_position", Custom(check=_legend_position)),
            (f"global_legend_{kind}_arrangement", Choice(LEGEND_ARRANGEMENTS)),
            (f"global_legend_{kind}_size", Custom(check=legend_size)),
        )
    },
}
_LINKED = _settings()
if None in _LINKED.values():
    raise RuntimeError("a figure option has no setting in `_settings`")

#: Every session key that holds a setting, and what that setting is.
SETTINGS: Mapping[str, Setting] = MappingProxyType(
    cast("dict[str, Setting]", {**_LINKED, **_UNLINKED})
)


#: The settings whose control has a range: ``key → (lo, hi)``.
BOUNDS: Mapping[str, tuple[float, float]] = MappingProxyType(
    {
        key: bounds
        for key, setting in SETTINGS.items()
        if isinstance(setting, (Bounded, Range))
        and (bounds := setting.bounds) is not None
    }
)


# --- The link ---------------------------------------------------------------


class WireType(StrEnum):
    """How a link spells a setting's value."""

    TOGGLE = "toggle"
    VALUE = "value"
    INT = "int"
    FLOAT = "float"
    INT_RANGE = "int_range"
    FLOAT_RANGE = "float_range"


def _wire_type(setting: Setting) -> WireType:
    """How a link spells ``setting``. A number's bounds decide it: int
    literals are whole numbers on the wire, and the released-fields fixture
    pins every param's group."""
    match setting:
        case Toggle():
            return WireType.TOGGLE
        case Bounded(bounds=bounds):
            return WireType.INT if _whole(bounds) else WireType.FLOAT
        case Range(bounds=bounds):
            return WireType.INT_RANGE if _whole(bounds) else WireType.FLOAT_RANGE
        case Window():
            return WireType.INT_RANGE
        # A replay speed is a number, which the slider snaps to its option.
        case Custom(check=check) if check is parse_playback_speed:
            return WireType.FLOAT
    return WireType.VALUE


def _encode_list(
    key: str, value: tuple[object, ...] | list[object]
) -> tuple[str, str] | None:
    """A list of values on the wire: the param that carries it and its text."""
    names = [str(item) for item in value]
    if key in _NAME_LIST_PARAMS:
        return (key, write_names(names)) if names else None
    if key in _FIELD_LIST_PARAMS:
        fields, as_json = encode_field_list(names)
        return f"{key}_json" if as_json else key, fields
    return key, ",".join(names)


@dataclass(frozen=True)
class LinkField:
    """One setting on the wire: the option it sets, its released param, its
    session key and how its value is spelt."""

    name: str
    released: str
    state_key: str
    kind: WireType

    def encode(self, value: object) -> tuple[str, str] | None:
        """Encode a present editor value, including an explicitly disabled layer."""
        key = self.released
        match self.kind:
            case WireType.TOGGLE:
                return key, "1" if value else "0"
            case WireType.INT_RANGE | WireType.FLOAT_RANGE:
                return (
                    (key, f"{value[0]},{value[1]}")
                    if isinstance(value, (tuple, list)) and len(value) == 2
                    else None
                )
            case WireType.VALUE | WireType.INT:
                if isinstance(value, (tuple, list)):
                    return _encode_list(key, value)
                if value == "":
                    return None
        return None if value is None else (key, str(value))


def _link_fields() -> tuple[LinkField, ...]:
    released = {name: old for old, name in LINK_ALIASES.items()}
    fields = (
        LinkField(name, released.get(name, name), key, _wire_type(setting))
        for key, setting in SETTINGS.items()
        if key not in _UNLINKED
        for name in (option_name(key),)
    )
    # A link writes the figure options first, then the editor's own controls
    # grouped by wire kind; the sort is stable, so each keeps `SETTINGS` order.
    kinds = list(WireType)
    return tuple(
        sorted(
            fields,
            key=lambda f: 0 if f.state_key in _FIGURE else 1 + kinds.index(f.kind),
        )
    )


#: Every setting a link carries, in the order Share writes them.
LINK_FIELDS = _link_fields()


def released_fields(kind: WireType) -> Mapping[str, str]:
    """The released parameters of one encoding, mapped to their editor controls."""
    return MappingProxyType(
        {field.released: field.state_key for field in LINK_FIELDS if field.kind is kind}
    )


#: Link params read by their own rule rather than their setting's.
_LINK_READERS: Mapping[str, Callable[[str], object]] = MappingProxyType(
    {
        "word_hover_fields_json": json_field_list,
        "fixation_hover_fields_json": json_field_list,
        "trial_summary_fields_json": json_field_list,
    }
)

#: Every param a link can carry that sets a control, and the session key it
#: sets, in reading order: a hover list's plain spelling before its JSON one.
LINK_PARAMS: Mapping[str, str] = MappingProxyType(
    {
        **{
            link.released: link.state_key
            for kind in WireType
            for link in LINK_FIELDS
            if link.kind is kind
        },
        "word_hover_fields_json": "global_word_hover_fields",
        "fixation_hover_fields_json": "global_fixation_hover_fields",
        "trial_summary_fields_json": "trial_chip_fields",
    }
)


def _read_number(setting: Bounded | Range, raw: str) -> object:
    match setting:
        case Bounded(field=str() as name):
            return ff.parse_text(name, raw)
        case Bounded():
            whole = _whole(setting.bounds)
            return _parse_int(raw) if whole else _parse_finite_float(raw)
        case Range():
            whole = _whole(setting.bounds)
            pair = _parse_int_range(raw) if whole else _parse_float_range(raw)
            return _distinct(setting, pair)


def read_text(key: str, raw: str) -> object:
    """``raw``, a link's text, as the setting ``key`` holds it; ``ValueError``
    (or ``TypeError`` / ``OverflowError``) when the control can't take it."""
    value: object
    match setting := SETTINGS[key]:
        case Toggle():
            value = coerce_bool(raw)
        case Color():
            value = _parse_hex_color(raw)
        case Text():
            value = _parse_figure_text(raw)
        case DataField():
            value = str(raw)
        case Choice():
            value = spell(setting, spell(setting, raw, setting.link), setting.stored)
        case Bounded() | Range():
            value = _read_number(setting, raw)
        case Window():
            value = parse_fixation_window(raw)
        case Custom(read=read, check=check):
            value = read(raw)
            if check is not None and value is not None:
                value = check(value)
    return value


def clamp(key: str, value: object) -> object:
    """A value read from a link held to its control's range: a number, or
    both ends of a range (sorted). Anything else is returned as it is."""
    bounds = BOUNDS.get(key)
    if bounds is None:
        return value
    lo, hi = bounds
    if isinstance(value, (tuple, list)) and len(value) == 2:
        a, b = max(lo, min(value[0], hi)), max(lo, min(value[1], hi))
        return (min(a, b), max(a, b))
    number = cast("float", value)
    return max(lo, min(number, hi))


def read_link_value(param: str, raw: str) -> tuple[str, object, object]:
    """A link param's text read for its control: ``(session key, value,
    value clamped to the control's range)``. ``ValueError`` (or ``TypeError``
    / ``OverflowError``) when the control can't take it."""
    if len(str(raw)) > MAX_LINK_VALUE_CHARS:
        raise ValueError(f"longer than {MAX_LINK_VALUE_CHARS} characters")
    key = LINK_PARAMS[param]
    reader = _LINK_READERS.get(param)
    value = reader(raw) if reader is not None else read_text(key, raw)
    return key, value, clamp(key, value)


def _pair(value: object) -> tuple[object, object]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise TypeError(f"not a two-number range: {value!r}")
    return value[0], value[1]


def _check_pair(setting: Range | Window, value: object) -> object:
    a, b = _pair(value)
    match setting:
        case Range(bounds=(lo, hi)):
            a, b = _bounded_number(a, lo, hi), _bounded_number(b, lo, hi)
            return _distinct(setting, (min(a, b), max(a, b)))
        case Range():
            a, b = _bounded_number(a, None, None), _bounded_number(b, None, None)
            return _distinct(setting, (min(a, b), max(a, b)))
    a, b = int(_bounded_number(a, None, None)), int(_bounded_number(b, None, None))
    return (min(a, b), max(a, b))


def _check_type(value: object, kind: tuple[type, ...], what: str) -> object:
    if not isinstance(value, kind):
        raise TypeError(f"not {what}: {value!r}")
    return value


#: What a stored toggle, text or data field must be.
_STORED_TYPES: Mapping[type, tuple[tuple[type, ...], str]] = MappingProxyType(
    {
        Toggle: ((bool,), "a switch value"),
        Text: ((str,), "text"),
        DataField: ((str, type(None)), "a field name"),
    }
)


def sanitize_session_value(key: str, value: object) -> object:
    """A stored session value as it may be seeded, or ``ValueError``/``TypeError``.

    For a settings file, a design and the recovery cache, which have no link
    text to read: the caller drops a value this rejects rather than seeding
    it, so one bad entry costs the user that one setting, never the launch.
    Numbers and ranges are clamped to their widget's bounds (a range comes
    back as a sorted tuple, the shape the widgets write); colours must be
    ``#rrggbb``; toggles must be booleans; closed vocabularies must name an
    option. A key with no setting — a trial id, a mapping — passes through
    unchanged.
    """
    match setting := SETTINGS.get(key):
        case Color(blank_ok=blank_ok):
            text = _check_type(value, (str,), "a color")
            value = text if blank_ok and text == "" else _parse_hex_color(text)
        case Bounded(blank_ok=True) if value is None:
            pass
        case Bounded(bounds=(lo, hi)):
            value = _bounded_number(value, lo, hi)
        case Range() | Window() if value is not None or isinstance(setting, Range):
            value = _check_pair(setting, value)
        case Toggle() | Text() | DataField():
            _check_type(value, *_STORED_TYPES[type(setting)])
        case Choice(blank_ok=True) if value == "":
            pass
        case Choice() if value is not None:
            value = spell(setting, value, setting.stored)
        case Custom(check=check) if check is not None and value is not None:
            value = check(value)
    return value
