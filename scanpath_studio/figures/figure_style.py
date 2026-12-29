"""Figure defaults, shared by every surface that draws a scanpath.

The default font, monitor and colours, the colour and marker-size scales,
the fixation, saccade and marker styles, the plot background, each design
setting's bounds, the Plotly config every figure is drawn with, the
selectable palettes and the legend layout.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

# Default text font. A single generic family that renders (monospaced) on every
# platform including the Streamlit Cloud demo; the font field accepts any CSS
# font name or stack if you want the exact experiment font.
FONT_FAMILY = "monospace"

# Default text font of the charts that summarize data (Corpus Analysis and the
# Comparisons convergence chart), which draw no stimulus and so have no reason
# to take the stimulus font. "Source Sans" is the font Streamlit draws the app
# in, so in the app a chart reads as part of the page; a file opened elsewhere
# falls back to Source Sans 3 where it is installed, else the system sans-serif.
# Each name is quoted: an unquoted name with a number in it (Source Sans 3) is
# invalid CSS, and the browser then drops the whole list for its serif default.
CHART_FONT_FAMILY = "'Source Sans', 'Source Sans 3', 'Source Sans Pro', sans-serif"

# The canvas a figure falls back to when its source declares no screen and none
# is estimated from the data: an upload before its Recording-setup step, or data
# with no extent. It is a common 1440p monitor, the same size as OneStop's
# (`onestop.ONESTOP_MONITOR`, where that monitor is cited); a source's own
# screen is looked up in `dataset_setup.resolve_source_monitor`.
DEFAULT_FIGURE_SIZE = (2560, 1440)

# Reading text is drawn true-to-scale: one line of text fills ``1/line_spacing``
# of the line pitch (the word-box height that the data already encodes). OneStop
# rendered each line of text with one blank line above and one below it, so the
# line pitch is 3x the single-line height — hence a default line spacing of 3.
DEFAULT_LINE_SPACING = 3.0

COLORSCALES = [
    "Blues",
    "Greens",
    "Oranges",
    "Reds",
    "Purples",
    "Greys",
    "Viridis",
    "Plasma",
    "Inferno",
    "Magma",
    "Cividis",
    "Turbo",
    "Hot",
    "YlOrRd",
    "YlGnBu",
    "RdBu",
    "Spectral",
]

#: The scales that don't go steadily from light to dark (or back), so a color's
#: lightness doesn't say how large its value is: a tag for their name in the
#: menus, and the reason shown once one is picked.
COLORSCALE_NOTES = {
    "Turbo": (
        "rainbow",
        "Low and high values are both dark, so amounts are hard to compare.",
    ),
    "Spectral": (
        "rainbow",
        "Low and high values are both dark, so amounts are hard to compare.",
    ),
    "RdBu": (
        "two-sided",
        "Made for values above and below a midpoint, not for amounts.",
    ),
}

#: The layers with a colour bar of their own, by the start of its settings'
#: names (``<layer>_colorbar_…``, ``show_<layer>_colorbar``).
COLOR_BARS = ("fixation", "heatmap", "raw_gaze")

# Both colour scales open in Blues: one hue, light to dark, colourblind-safe.
DEFAULT_FIXATION_COLORSCALE = "Blues"
DEFAULT_HEATMAP_COLORSCALE = "Blues"

DEFAULT_MARKER_SIZE_RANGE = (8, 24)
# How fixation duration maps onto that size range. The three *fixed* scales map
# one duration range (ms, below) onto it for every figure, so a 200 ms fixation
# is the same size in any trial, comparison side, replay or export — EyeLink
# Data Viewer's convention. With "relative", each figure spans its own
# shortest-to-longest duration, so sizes only compare within it.
# √ is the default because a marker's size is its diameter: √duration makes the
# marker's area grow in step with duration.
MARKER_SIZE_SCALES = {
    "sqrt": "Square root (area tracks duration)",
    "linear": "Linear (diameter tracks duration)",
    "log": "Logarithmic",
    "relative": "Relative to this figure",
}
DEFAULT_MARKER_SIZE_SCALE = "sqrt"
DEFAULT_DURATION_SIZE_LEGEND = False
# 50–600 ms covers 99% of the bundled OneStop fixations (1st percentile 51 ms,
# 99th 448 ms), sits below the 80 ms short-fixation flag, and leaves the long
# tail distinguishable before it clamps. Durations outside it clamp to the
# smallest / largest marker.
DEFAULT_MARKER_DURATION_RANGE = (50, 600)
#: The duration-bounds widget's own limits (ms).
MARKER_DURATION_BOUNDS = (10, 3000)
DEFAULT_ORDER_FONT_SIZE = 10
ORDER_FONT_SIZE_BOUNDS = (6, 72)
DEFAULT_ORDER_FONT_COLOR = "#111111"
#: Where each fixation's index number sits relative to its marker → the
#: Plotly ``textposition`` that puts it there. "inside" centres it on the
#: marker, which reads best with a light label colour on large markers.
ORDER_LABEL_POSITIONS = {
    "above": "top center",
    "inside": "middle center",
    "below": "bottom center",
}
DEFAULT_ORDER_LABEL_POSITION = "above"


#: The fixation markers' and the saccades' opacity on every surface.
DEFAULT_FIXATION_OPACITY = 0.7
DEFAULT_SACCADE_OPACITY = 1.0

#: The fixation hover's fields when none are chosen, in the order its lead line
#: is written: "Fixation 41 · 336 ms · on “Droppings!” (word 27)".
DEFAULT_FIXATION_HOVER_FIELDS = ("order_in_trial", "duration_ms", "word_id")
#: The word hover's fields before its reading measure.
WORD_HOVER_BASE_FIELDS = ("text", "word_id", "line_idx")
#: The reading measure the word hover shows when none is chosen.
DEFAULT_WORD_HOVER_MEASURE = "total_fixation_duration_ms"


def default_word_hover_fields(
    measure: str | None = DEFAULT_WORD_HOVER_MEASURE,
) -> list[str]:
    """The word hover's fields when none are chosen: the word, its id and
    line, then ``measure`` when there is one."""
    return [*WORD_HOVER_BASE_FIELDS, *([measure] if measure else [])]


# Distinct mark for fixations that fall outside every word box ("out of text").
OUT_OF_TEXT_COLOR = "#d62728"  # red


@dataclass(frozen=True)
class FixationFlagCategory:
    label: str
    help: str
    has_threshold: bool = False
    #: Read from the annotations on fixations, not from the data.
    annotated: bool = False


FIXATION_FLAG_CATEGORIES = {
    "short": FixationFlagCategory(
        "Short", "Fixations shorter than the ms threshold.", has_threshold=True
    ),
    "long": FixationFlagCategory(
        "Long", "Fixations longer than the ms threshold.", has_threshold=True
    ),
    "oob": FixationFlagCategory(
        "Outside the text", "Fixations in no word box (gaps between lines count)."
    ),
    "blink": FixationFlagCategory(
        "Near a blink", "Fixations at or next to a blink; needs a blink column."
    ),
    "flagged": FixationFlagCategory(
        "Flagged", "Fixations you flagged for review.", annotated=True
    ),
    "tagged": FixationFlagCategory(
        "Tagged", "Fixations with one of the chosen tags, or any tag.", annotated=True
    ),
}
#: The marker each category's Highlight starts with. *Flagged* has the
#: color of the outline the page draws round a flagged item; the blue one round
#: a tagged item would be lost on the fixations' own blue.
FIXATION_FLAG_LOOKS = {
    "short": ("triangle-up-open", "#ff7f0e"),
    "long": ("square-open", "#9467bd"),
    "oob": ("x", OUT_OF_TEXT_COLOR),
    "blink": ("diamond-open", "#17becf"),
    "flagged": ("circle-open", "#D55E00"),
    "tagged": ("triangle-down-open", "#009E73"),
}
FIXATION_DURATION_FLAGS = frozenset(
    k for k, category in FIXATION_FLAG_CATEGORIES.items() if category.has_threshold
)
#: A duration flag's threshold, in ms, on the rail and in a link or settings
#: file: at most a minute, past which no fixation reaches.
FIXATION_FLAG_THRESHOLD_BOUNDS = (1, 60_000)
FIXATION_FLAG_MODES = ("Off", "Highlight", "Hide")
FIXATION_FLAG_MARKERS = {
    "x": "✕ Cross",
    "circle-open": "○ Circle",
    "diamond-open": "◇ Diamond",
    "square-open": "□ Square",
    "star": "★ Star",
    "triangle-up-open": "△ Triangle",
    "triangle-down-open": "▽ Triangle (down)",
}
#: What the word highlight calls the annotation columns it can mark.
ANNOTATED_WORDS = {
    "annotation_flagged": "flagged words",
    "annotation_tags": "tagged words",
}
#: How far each open shape is drawn beyond the marker it goes round, as a
#: multiple of the marker's diameter: enough for its sides to clear the
#: marker. A cross and a star are drawn on the marker's center instead.
FIXATION_RING_SCALES = {
    "circle-open": 1.0,
    "square-open": 1.0,
    "diamond-open": 1.1,
    "triangle-up-open": 1.8,
    "triangle-down-open": 1.8,
}

#: The marks of the fixations and words picked by hand.
DEFAULT_SELECTION_COLOR = "#FFC400"
DEFAULT_SELECTION_SYMBOL = "circle-open"
SELECTED_WORD_STYLES = ("Shade box", "Mark text", "Mark border", "Underline")
DEFAULT_SELECTED_WORD_STYLE = SELECTED_WORD_STYLES[0]


WORD_BOX_COLOR = "#6c757d"
#: The outline's opacity; 1 draws it solid.
WORD_BOX_LINE_OPACITY = 1.0
#: The word boxes' fill, drawn translucent (``WORD_BOX_FILL_OPACITY``) so it
#: tints the interest area without hiding the text, fixations or image under it.
WORD_BOX_FILL_COLOR = "#646464"
WORD_BOX_FILL_OPACITY = 0.05
# Black, matching the colourblind-safe default palette.
WORD_LABEL_COLOR = "#000000"
# Default colour for highlighted ("Mark text") reading text — vermillion,
# matching the colourblind-safe default palette. The visualization controls
# expose a picker that overrides it per figure.
HIGHLIGHTED_TEXT_COLOR = "#D55E00"
# Reddish purple, matching the colourblind-safe default palette.
SACCADE_COLOR = "#CC79A7"
TRENDLINE_COLOR = "#dc3545"
CURRENT_FIX_COLOR = "rgba(255, 127, 14, 0.6)"
CURRENT_FIX_OUTLINE = "#ff7f0e"
FIX_MARKER_OUTLINE = "#111"
#: One flat colour per comparison scanpath, A to D: blue, red, olive and deep
#: purple. Lightness as well as hue tells them apart, so every two stay apart
#: with a color-vision deficiency, also at the markers' own opacity
#: (``tests/test_viz_palette.py`` measures it, as for the palettes below).
COMPARISON_PALETTE = ["#1f77b4", "#e45756", "#a39800", "#3f007d"]
#: The most scanpaths one comparison draws: A, B and up to two more.
MAX_COMPARE_SCANPATHS = 4
#: Each comparison scanpath's letter, by index.
COMPARE_SIDE_LETTERS = "ABCD"
# The series of a chart, in turn: Okabe & Ito's blue, orange, green and
# vermillion, then six that stay apart from them and from each other with a
# color-vision deficiency. Its length is also the number of entries a scanpath's
# colour legend lists by name.
QUALITATIVE_PALETTE = [
    "#0072b2",
    "#e69f00",
    "#009e73",
    "#d55e00",
    "#84106b",
    "#947b42",
    "#00429c",
    "#8c1042",
    "#cc79a7",
    "#7b94ff",
]


def compare_palette_color(idx: int) -> str:
    """Default colour for comparison scanpath ``idx`` (A to D) — the single source of
    truth shared by the per-scanpath style controls (``controls._seed_compare_styles``
    / ``collect_compare_styles``) and the figure builders
    (``plots.comparison_scanpath_style``), so the swatch shown in the controls can
    never drift from what's drawn."""
    return COMPARISON_PALETTE[idx % len(COMPARISON_PALETTE)]


def comparison_palette_style(name: str, idx: int) -> dict[str, Any]:
    """Comparison mark defaults for a named palette, shared by UI and API."""
    printing = name == "Print / grayscale"
    # In print, each scanpath is told apart by its grey, its line and whether
    # its markers are hollow, as colour cannot.
    grey = _PRINT_GREYS[idx % len(_PRINT_GREYS)]
    color = grey if printing else compare_palette_color(idx)
    return {
        "fixation_color": color,
        "saccade_color": color,
        "saccade_style": _PRINT_DASHES[idx % len(_PRINT_DASHES)]
        if printing
        else "solid",
        "hollow_fixations": printing and idx % 2 == 1,
    }


#: Print / grayscale's grey and saccade line per comparison scanpath, A to D.
_PRINT_GREYS = ("#242424", "#666666", "#242424", "#666666")
_PRINT_DASHES = ("solid", "dash", "dot", "dashdot")


#: Each comparison scanpath's default marker alpha, shared the same way: the
#: rail seeds ``cmp{idx}_fixation_opacity`` from it (``controls._seed_compare_styles``)
#: and the builder falls back to it (``plots.comparison_scanpath_style``), so
#: a headless ``compare_scanpaths`` / ``render --compare-participant …`` draws the app's
#: default. 0.7 matches the single-trial default, so overlaps show through.
COMPARE_FIXATION_OPACITY = 0.7


# Saccade line styles offered in the plot rail. Maps the friendly UI label to the
# Plotly ``line.dash`` value used in the figure builders.
SACCADE_DASH_OPTIONS = {
    "Solid": "solid",
    "Dashed": "dash",
    "Dotted": "dot",
    "Dash-dot": "dashdot",
}
# Saccade line width (px): default + the (min, max) the width slider allows.
DEFAULT_SACCADE_WIDTH = 2.0
SACCADE_WIDTH_BOUNDS = (0.5, 10.0)
#: The Smoothed heatmap's fixed blur σ (px): the box's limits and default.
HEATMAP_SIGMA_BOUNDS = (1.0, 500.0)
DEFAULT_HEATMAP_SIGMA_PX = 20.0
#: Snap to line: where on its text line a snapped fixation sits, in line
#: heights from the line's middle (negative = up). The default, −0.5, is the
#: line's top edge, just above the word.
DEFAULT_SNAP_POSITION = -0.5
SNAP_POSITION_BOUNDS = (-2.0, 2.0)

# Colour saccades by reading type. Each saccade (the segment from one
# fixation to the next) is classified into one of these reading-schematic
# classes by ``measures.classify_saccades`` and — in the "By type" colour mode —
# drawn as its own sub-trace with a small legend. ``other`` is the catch-all for
# saccades that can't be classified (an endpoint fell outside every word box); it
# isn't user-editable, so the palette UI exposes only the five reading classes.
# Order controls the legend order.
# An explicit empty filter in a settings file or script. Clearing the app's
# multiselect still means all types; this spelling carries the other choice.
NO_SACCADE_TYPES = "none"
SACCADE_CLASS_ORDER = [
    "forward",
    "skip",
    "refixation",
    "return_sweep",
    "regression",
    "other",
]
SACCADE_CLASS_LABELS = {
    "forward": "Forward",
    "skip": "Skip",
    "refixation": "Refixation",
    "return_sweep": "Return sweep",
    "regression": "Regression",
    "other": "Off the text",
}
# Okabe-Ito, matching the colourblind-safe default palette.
SACCADE_CLASS_COLORS = {
    "forward": "#009E73",  # bluish green — normal left-to-right progression
    "skip": "#56B4E9",  # sky blue — jumps over one or more words
    "refixation": "#CC79A7",  # reddish purple — lands back on the same word
    "return_sweep": "#E69F00",  # orange — long sweep to the next line
    "regression": "#D55E00",  # vermillion — moves backward
    # Dark grey — unclassifiable (off-text endpoint). A mid grey is what the
    # reddish purple looks like without a green cone.
    "other": "#595959",
}
# The five reading classes the palette UI lets the user recolour (``other`` is
# fixed grey).
SACCADE_CLASS_EDITABLE = SACCADE_CLASS_ORDER[:-1]

# Saccade colour modes. The five-way "By type" split is more than most
# figures need, so there's a middle option between one flat colour and the full
# reading-class breakdown: "Forward / regression", the distinction almost every
# reading paper actually draws. It reuses the same per-class machinery — the
# classes are just folded into two buckets before the segments are built, so it
# shares the colour pickers, the legend toggle and every surface.
SACCADE_COLOR_MODES = ("One color", "Forward / regression", "By type")
#: How one reading's raw gaze samples are coloured: along a scale by recorded
#: time (sample order without a clock), or all alike.
RAW_GAZE_COLOR_MODES = ("By time", "One color")
#: Where the saccade lines come from: consecutive fixations, or the tracker's
#: recorded saccade events (`constants.RECORDED_SACCADE_ENDS`).
SACCADE_SOURCES = ("Derived", "Recorded")
SACCADE_DIRECTION_CLASSES = ("forward", "regression")
# reading class → the bucket it is drawn in under "Forward / regression".
# ``other`` stays ``other`` (grey catch-all) so unclassifiable saccades aren't
# silently counted as progressive.
SACCADE_DIRECTION_FOLD = {
    "forward": "forward",
    "skip": "forward",
    "refixation": "forward",
    "return_sweep": "forward",
    "regression": "regression",
    "other": "other",
}
SACCADE_DIRECTION_LABELS = {
    "forward": "Forward",
    "regression": "Regression",
    "other": "Off the text",
}

# Fixation marker shape. Plotly symbol name → the label shown in the picker.
# Shape is a *second* encoding channel, and unlike hue it survives greyscale
# printing — so it pairs with the flat default colour (below) and the print /
# colourblind palettes.
FIXATION_SYMBOLS = {
    "circle": "● Circle",
    "square": "■ Square",
    "diamond": "◆ Diamond",
    "triangle-up": "▲ Triangle",
    "cross": "✚ Cross",
    "x": "✖ X",
    "star": "★ Star",
    "hexagon": "⬡ Hexagon",
    "heart": "♥ Heart",
}
DEFAULT_FIXATION_SYMBOL = "circle"

# Shapes Plotly's ``marker.symbol`` enum doesn't have. They're drawn as *text*
# glyphs instead — a Scatter in text mode, sized per point via an array
# ``textfont.size``, so duration→size still holds. Kept as a mapping so adding
# another glyph shape needs no new branch in the figure builder.
# Glyphs render at roughly half the visual weight of a marker of the same
# nominal size, so the sizes are scaled up to match the other shapes.
FIXATION_GLYPH_SYMBOLS = {"heart": "♥"}
FIXATION_GLYPH_SIZE_SCALE = 1.8

# The "Color fixations by" option meaning *don't* map a variable to hue.
# Marker size already encodes fixation duration, so colouring by duration too
# double-encodes one variable and spends the colour channel on nothing. The
# default is therefore one flat colour, and colour-by is an explicit opt-in for a
# *different* variable (surprisal, frequency, line, pass index).
UNIFORM_COLOR_FIELD = "(uniform)"
# Blue, matching the colourblind-safe default palette.
DEFAULT_FIXATION_COLOR = "#0072B2"

# Outline width (px) for hollow (outline-only) fixation markers.
HOLLOW_OUTLINE_WIDTH = 2.0


# Plot background. Default white; some analyses prefer a neutral gray. The
# rail's colour swatch takes any colour; one that matches no preset is stored
# as *Custom…*.
DEFAULT_BACKGROUND_COLOR = "#ffffff"
BACKGROUND_PRESETS = {
    "White": "#ffffff",
    "Light gray": "#e9ecef",
    "Gray": "#bdbdbd",
    "Black": "#000000",
}
#: The background choice that means "the colour in ``global_bg_custom``".
BG_CUSTOM_CHOICE = "Custom…"
#: Every value ``global_bg_choice`` can hold: the presets, then Custom….
BG_CHOICES = (*BACKGROUND_PRESETS, BG_CUSTOM_CHOICE)


def background_state(color: str) -> dict[str, str]:
    """The session keys that draw the figure on ``color``: the preset it is, or
    the custom color."""
    for name, preset in BACKGROUND_PRESETS.items():
        if preset.lower() == color.lower():
            return {"global_bg_choice": name}
    return {"global_bg_choice": BG_CUSTOM_CHOICE, "global_bg_custom": color}


#: Pixel positions and sizes beyond this magnitude are on no screen, and the
#: browser cannot draw them (an SVG transform of ``-1e+300`` is rejected): the
#: figure treats them as it treats an infinite value, as missing, and the import
#: warning and *Data checks* name them.
DRAWABLE_PX_LIMIT = 1_000_000.0

#: Crop to data's automatic margin: 5% of the data's extent on each axis, at
#: least this many screen px (`plots.compute_axis_ranges`).
CANVAS_PAD_MIN_PX = 20.0
CANVAS_PAD_FRACTION = 0.05
#: Crop to data's own margin, in screen px: where the box starts once
#: *Auto* is unticked, and the range a link or settings file is held to.
DEFAULT_CROP_MARGIN_PX = 50.0
CROP_MARGIN_BOUNDS = (0.0, 2000.0)
#: The distance between two chart ticks, in the axis's units: an index's,
#: a duration's in ms, a time's in s or a position's in px.
TICK_STEP_BOUNDS = (0.001, 100_000.0)
#: Where a chart's y-axis title goes: rotated beside the tick labels, or as
#: one line above the plot (`axis_style`).
Y_TITLE_POSITIONS = ("side", "above")
#: The print width and dpi every surface accepts: Export → Current figure's
#: boxes, a link or settings file (clamped), `render` and `save_figure` (refused
#: outside them).
PRINT_WIDTH_BOUNDS = (1.0, 2000.0)
PRINT_DPI_BOUNDS = (50, 2400)
#: The stimulus image's nudge from its place, in screen px, on the rail and in a
#: link or settings file.
STIMULUS_IMAGE_OFFSET_BOUNDS = (-5000.0, 5000.0)

# --- Figure design settings ----------------------------------------------------
# Each `*_BOUNDS` is the range the rail, a link, a settings file and `render`
# hold its setting to.
#: The heatmap's opacity once set by hand; unset, each style keeps its own
#: (`plots.HEATMAP_STYLE_OPACITY`). The rail's box starts from Word boxes'.
DEFAULT_HEATMAP_OPACITY = 0.5
HEATMAP_OPACITY_BOUNDS = (0.05, 1.0)
#: The export title and caption (`export.annotate_figure`), in px.
DEFAULT_TITLE_FONT_SIZE = 20
TITLE_FONT_SIZE_BOUNDS = (8, 48)
DEFAULT_CAPTION_FONT_SIZE = 13
CAPTION_FONT_SIZE_BOUNDS = (6, 36)
DEFAULT_CAPTION_COLOR = "#555555"
#: The static figure's border round the plot area.
DEFAULT_PLOT_FRAME_COLOR = "#000000"
#: The figure's own text (axis titles, tick labels, legends, colour bars):
#: the colour of Plotly's white template, which the figures start from.
DEFAULT_FONT_COLOR = "#2a3f5f"
#: The saccades' direction arrowheads, in px.
DEFAULT_SACCADE_ARROW_SIZE = 12.0
# The replay's growing fixation starts at this share of its full size, and a
# faded one keeps this share of its opacity.
DEFAULT_GROW_START = 0.15
DEFAULT_FADE_OPACITY = 0.3
#: How many fixations before the current one a replay's trail keeps, and the
#: most it can be set to keep.
DEFAULT_TRAIL_LENGTH = 3
TRAIL_LENGTH_BOUNDS = (0, 100)
#: The replay's pause (ms) between two fixations no recorded onset places, and
#: the longest it can be set to.
DEFAULT_FIXATION_GAP_MS = 0
FIXATION_GAP_BOUNDS = (0, 1000)
#: The replay's gaze spotlight: its width as a share of the screen's, how
#: strongly the rest of the screen is shaded, and the color of that shade.
DEFAULT_SPOTLIGHT_SIZE = 0.15
SPOTLIGHT_SIZE_BOUNDS = (0.02, 1.0)
DEFAULT_SPOTLIGHT_SHADE = 0.65
SPOTLIGHT_SHADE_COLOR = "#000000"
CURRENT_WORD_OUTLINE = "#B56C00"
CURRENT_WORD_FILL = "rgba(255,193,38,0.32)"
#: The replay speeds the ⚙ Playback slider offers. A link's or settings file's
#: ``playback_speed`` must be one of them: the slider raises on any other value.
PLAYBACK_SPEED_OPTIONS = (0.25, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 6.0, 8.0)
SACCADE_ARROW_SIZE_BOUNDS = (4.0, 40.0)
#: The outline round a filled fixation marker; a width of 0 draws none. The
#: colour is `FIX_MARKER_OUTLINE`, spelt out for a colour picker.
DEFAULT_FIXATION_OUTLINE_WIDTH = 0.5
FIXATION_OUTLINE_WIDTH_BOUNDS = (0.0, 5.0)
DEFAULT_FIXATION_OUTLINE_COLOR = "#111111"
#: The coordinate grid's tick labels, in px.
DEFAULT_GRID_FONT_SIZE = 18
GRID_FONT_SIZE_BOUNDS = (6, 36)
#: A colour bar's thickness in px, and its length as a fraction of the plot's
#: side (unset: a third of the height upright, 0.6 of the width lying down).
DEFAULT_COLORBAR_THICKNESS = 14
COLORBAR_THICKNESS_BOUNDS = (4, 40)
DEFAULT_COLORBAR_LENGTH = 0.33
COLORBAR_LENGTH_BOUNDS = (0.1, 1.0)


# --- The Plotly config every figure is drawn with ------------------------------
# plotly.js 3 defaults `showSendToCloud` to true: the modebar's "Share chart…"
# button uploads the whole figure — words, coordinates, hover fields — to
# cloud.plotly.com. Nothing in Scanpath Studio sends data anywhere unasked, and
# its own Share means something else, so every figure turns the button off:
# the app's embeds and charts, the HTML it writes, and the docs site's figures.
# Merge it into any other config: ``{**PLOTLY_CONFIG, "responsive": False}``.
PLOTLY_CONFIG: dict[str, Any] = {"showSendToCloud": False}


# --- Selectable palettes -----------------------------------------------------
# These figures don't only get looked at on the screen they were made on: they go
# into papers (printed, sometimes in black & white) and are read by colourblind
# viewers. One palette can't serve all of that, so the colour defaults are a
# *choice* rather than a constant.
#
# A palette is a preset, not a second rendering path: picking one writes the
# ordinary per-element colour keys, so every existing picker still overrides it
# and every surface (deep link, Save & restore, CLI, API) carries the resulting
# colours with no new plumbing. ``palette_settings`` returns the figure-kwarg
# form; ``controls.apply_palette`` writes the session keys.
#
# Rules each non-default palette follows:
#   * hues distinguishable under deuteranopia/protanopia (no red-vs-green pair
#     carrying meaning on its own), and
#   * **lightness** ordered as well as hue, so the figure still reads after a
#     greyscale conversion. Marker shape and the two-way saccade mode are the
#     redundant channels when colour alone can't carry it.
PALETTES: dict[str, dict[str, Any]] = {
    # Okabe & Ito's eight-colour set — the de-facto standard for qualitative
    # colourblind-safe encoding — plus single-hue Blues scales, which vary in
    # lightness only and so survive every common deficiency. This is the
    # default a fresh session opens with.
    "Default (colorblind-safe)": {
        "description": "Okabe–Ito hues and Blues scales, chosen to stay "
        "distinguishable with common color-vision deficiencies.",
        "fixation_color": DEFAULT_FIXATION_COLOR,
        "fixation_colorscale": DEFAULT_FIXATION_COLORSCALE,
        "heatmap_colorscale": DEFAULT_HEATMAP_COLORSCALE,
        "saccade_color": SACCADE_COLOR,
        "saccade_type_colors": dict(SACCADE_CLASS_COLORS),
        "word_label_color": WORD_LABEL_COLOR,
        "highlight_text_color": HIGHLIGHTED_TEXT_COLOR,
        "background_color": DEFAULT_BACKGROUND_COLOR,
    },
    # Lightness-only encoding: everything survives a black & white print or
    # photocopy, because nothing depends on hue at all.
    "Print / grayscale": {
        "description": "Grays for a black-and-white print. In Compare, A uses filled marks and solid lines. B uses hollow marks and dashed lines.",
        "fixation_color": "#1a1a1a",
        "fixation_colorscale": "Greys",
        "heatmap_colorscale": "Greys",
        "saccade_color": "#7a7a7a",
        "saccade_type_colors": {
            # Ordered by lightness, darkest = the thing you're looking for.
            "forward": "#a6a6a6",
            "skip": "#8a8a8a",
            "refixation": "#5e5e5e",
            "return_sweep": "#c4c4c4",
            "regression": "#000000",
            "other": "#d9d9d9",
        },
        "word_label_color": "#333333",
        "highlight_text_color": "#000000",
        "background_color": "#ffffff",
    },
    # Maximum separation from the background and from each other — projectors,
    # low-quality displays, and low-vision viewers.
    "High contrast": {
        "description": "Saturated, dark-on-white hues for projectors and "
        "low-contrast displays.",
        "fixation_color": "#0033cc",
        "fixation_colorscale": "Cividis",
        "heatmap_colorscale": "Cividis",
        "saccade_color": "#cc0000",
        "saccade_type_colors": {
            # Each at least 4.5:1 on white, and light or dark as well as hued:
            # with red-green deficiency a dark green and a dark red are one
            # brown, a dark teal and a bright red are not.
            "forward": "#0a5952",
            "skip": "#1c6be4",
            "refixation": "#801b86",
            "return_sweep": "#4e2908",
            "regression": "#df2a05",
            "other": "#181818",
        },
        "word_label_color": "#000000",
        "highlight_text_color": "#cc0066",
        "background_color": "#ffffff",
    },
}
DEFAULT_PALETTE = "Default (colorblind-safe)"


# Not a palette — the honest answer when the live colours match none of them.
# A palette only *presets* the individual colour keys, so the moment one of those
# pickers is changed the selector would otherwise keep naming a palette the figure
# no longer uses. Deliberately kept OUT of ``PALETTES`` so the registry stays the
# set of things that can actually be applied: `--palette` choices, the API's
# expansion, and the deep link all iterate `PALETTES` and must not offer this.
CUSTOM_PALETTE = "Custom"


def palette_tile_key(name: str) -> str:
    return "viz_palette_" + re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def palette_settings(name: str) -> dict[str, Any]:
    """Figure-kwarg colour settings for palette ``name`` (falls back to Default).

    Returns a fresh dict (nested ``saccade_type_colors`` copied too), so callers
    can mutate the result without corrupting the registry.
    """
    entry = PALETTES.get(name) or PALETTES[DEFAULT_PALETTE]
    settings = {k: v for k, v in entry.items() if k != "description"}
    settings["saccade_type_colors"] = dict(settings["saccade_type_colors"])
    return settings


# --- Legend layout ------------------------------------------------------------
# Where each legend sits (Figure → Legends; `plots.apply_legend_layout`).
# The values are wire format — share links, saved configs, `render --legend` —
# so never rename one.

#: The legends a figure can draw, in the order the controls list them.
LEGEND_KINDS = ("compare", "saccades", "colors", "size_key", "highlight")
#: What the controls call each legend.
LEGEND_KIND_LABELS = {
    "compare": "Compare (A/B)",
    "saccades": "Saccade types",
    "colors": "Fixation colors",
    "size_key": "Fixation sizes",
    "highlight": "Text highlight",
}
#: The eight spots a legend can take around the plot — each corner, the middle
#: of the top and bottom edges, and the middle of the left and right sides
#: (where a legend runs down the side).
LEGEND_SPOTS = (
    "top-left",
    "top-center",
    "top-right",
    "left",
    "right",
    "bottom-left",
    "bottom-center",
    "bottom-right",
)
LEGEND_SPOT_LABELS = {
    "top-left": "Top left",
    "top-center": "Top center",
    "top-right": "Top right",
    "left": "Left",
    "right": "Right",
    "bottom-left": "Bottom left",
    "bottom-center": "Bottom center",
    "bottom-right": "Bottom right",
}
#: Where a legend can go: *Auto*, or a spot outside the plot (the figure grows
#: to make room) or inside it (over the plot), spelled ``<spot>-<side>``.
LEGEND_POSITIONS = (
    "auto",
    *(f"{spot}-outside" for spot in LEGEND_SPOTS),
    *(f"{spot}-inside" for spot in LEGEND_SPOTS),
)
LEGEND_POSITION_LABELS = {
    "auto": "Auto",
    **{
        f"{spot}-{side}": f"{label}, {side}"
        for side in ("outside", "inside")
        for spot, label in LEGEND_SPOT_LABELS.items()
    },
}


def canonical_legend_position(value: object) -> str | None:
    """``value`` as one of `LEGEND_POSITIONS` (empty reads as ``auto``), or
    ``None`` when it is not one."""
    text = str(value or "auto").strip().lower()
    return text if text in LEGEND_POSITIONS else None


#: How a legend's items run: one under the other, or side by side.
LEGEND_ARRANGEMENTS = ("auto", "stacked", "side-by-side")
LEGEND_ARRANGEMENT_LABELS = {
    "auto": "Auto",
    "stacked": "Stacked",
    "side-by-side": "Side by side",
}
