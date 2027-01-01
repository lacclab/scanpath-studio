"""Plotly figure builders for scanpath visualization."""

from __future__ import annotations

import base64
import colorsys
import copy
import functools
import hashlib
import html
import itertools
import math
import pickle
import re
import struct
import warnings
from collections.abc import Callable, Generator, Iterable, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, NamedTuple, TypeVar, cast, overload
from unicodedata import bidirectional

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.validator_cache import ValidatorCache

from ..analysis.illustration import MANUAL_LABEL_REASON
from ..analysis.measures import has_durations, missing_onsets_text
from ..dataio.column_names import humanize_column
from ..dataio.data import display_mask, in_fixation_order
from ..dataio.item_annotations import (
    TAGS_COLUMN,
    chosen_tags,
    flagged_rows,
    tagged_rows,
)
from ..dataio.multipart import SCREEN_ID
from ..dataio.readings import comparison_rows
from ..dataio.selection import fixation_names, names_of_words
from ..shared import js_assets, progress
from ..shared.constants import RECORDED_SACCADE_ENDS, SAMPLE_INDEX, WORD_KEY
from ..ui.styles import APP_THEME
from . import chart_axes, overlay, replay_frames
from .axis_style import ABOVE_TITLE_NAME, AxisText, YTitlePosition, style_axes

# Re-exported: scripts copied from the gallery's "Across the experiment" recipe
# import the trend chart from this module.
from .corpus_figures import make_trend_figure  # noqa: F401
from .figure_fields import FigureSettings, choice_key
from .figure_fields import parse as parse_field
from .figure_style import (
    ANNOTATED_WORDS,
    CANVAS_PAD_FRACTION,
    CANVAS_PAD_MIN_PX,
    CHART_FONT_FAMILY,
    COMPARE_FIXATION_OPACITY,
    COMPARE_SIDE_LETTERS,
    COMPARISON_PALETTE,
    CURRENT_FIX_COLOR,
    CURRENT_FIX_OUTLINE,
    CURRENT_WORD_FILL,
    CURRENT_WORD_OUTLINE,
    DEFAULT_COLORBAR_THICKNESS,
    DEFAULT_FIXATION_COLOR,
    DEFAULT_FIXATION_HOVER_FIELDS,
    DEFAULT_FIXATION_OPACITY,
    DEFAULT_FIXATION_OUTLINE_COLOR,
    DEFAULT_FIXATION_OUTLINE_WIDTH,
    DEFAULT_FIXATION_SYMBOL,
    DEFAULT_FONT_COLOR,
    DEFAULT_GRID_FONT_SIZE,
    DEFAULT_MARKER_DURATION_RANGE,
    DEFAULT_MARKER_SIZE_RANGE,
    DEFAULT_MARKER_SIZE_SCALE,
    DEFAULT_ORDER_LABEL_POSITION,
    DEFAULT_SACCADE_WIDTH,
    DEFAULT_SNAP_POSITION,
    DRAWABLE_PX_LIMIT,
    FIX_MARKER_OUTLINE,
    FIXATION_FLAG_CATEGORIES,
    FIXATION_GLYPH_SIZE_SCALE,
    FIXATION_GLYPH_SYMBOLS,
    FIXATION_RING_SCALES,
    FONT_FAMILY,
    HIGHLIGHTED_TEXT_COLOR,
    HOLLOW_OUTLINE_WIDTH,
    LEGEND_ARRANGEMENTS,
    LEGEND_KINDS,
    LEGEND_POSITIONS,
    MARKER_SIZE_SCALES,
    MAX_COMPARE_SCANPATHS,
    ORDER_LABEL_POSITIONS,
    OUT_OF_TEXT_COLOR,
    QUALITATIVE_PALETTE,
    SACCADE_CLASS_COLORS,
    SACCADE_CLASS_LABELS,
    SACCADE_CLASS_ORDER,
    SACCADE_DIRECTION_CLASSES,
    SACCADE_DIRECTION_FOLD,
    SACCADE_DIRECTION_LABELS,
    SPOTLIGHT_SHADE_COLOR,
    UNIFORM_COLOR_FIELD,
    WORD_BOX_COLOR,
    WORD_BOX_FILL_COLOR,
    WORD_BOX_FILL_OPACITY,
    WORD_BOX_LINE_OPACITY,
    canonical_legend_position,
    compare_palette_color,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Iterator

    import numpy.typing as npt

COLORBAR_LEN_FRACTION = 0.33


def _order_textposition(position: str) -> str:
    """The Plotly ``textposition`` that puts a fixation's index number
    ``position`` ("above", "inside" or "below") its marker; any spelling
    `figure_fields.parse` reads, else ``ValueError``."""
    return ORDER_LABEL_POSITIONS[str(parse_field("fixation_index_position", position))]


#: The palettes' short names: no spaces or brackets, so a shell needs
#: no quotes — `render --palette print`. The app's own names work too.
PALETTE_SLUGS = {
    "default": "Default (colorblind-safe)",
    "print": "Print / grayscale",
    "high-contrast": "High contrast",
}
_PALETTE_ALIASES = {
    "colorblindsafe": "Default (colorblind-safe)",
    "grayscale": "Print / grayscale",
}


def normalize_palette(value: object) -> str:
    """The palette ``value`` names — its app name, short name (``print``) or
    any spelling of either — else ``ValueError`` listing them."""
    from .figure_style import PALETTES

    key = choice_key(value)
    for name in PALETTES:
        if choice_key(name) == key:
            return name
    for slug, name in PALETTE_SLUGS.items():
        if choice_key(slug) == key:
            return name
    if key in _PALETTE_ALIASES:
        return _PALETTE_ALIASES[key]
    raise ValueError(
        f"Unknown palette {value!r}; choose one of {', '.join(PALETTE_SLUGS)} "
        f"({', '.join(PALETTES)})."
    )


def palette_slug(name: str) -> str:
    """A palette's short name, for a command line."""
    return next((slug for slug, full in PALETTE_SLUGS.items() if full == name), name)


def _sample_colorscale_colors(
    values: Iterable[object], colorscale: str, cmin: float | None, cmax: float | None
) -> object:
    """Map numeric values to concrete CSS colours via a named Plotly colorscale.

    Used for hollow markers: Plotly can render a colorscale on a marker *fill*
    but not on its outline, so the gradient is sampled to literal colours that
    can sit on ``marker.line.color``. Falls back to a single outline colour if
    sampling is unavailable.
    """
    try:
        from plotly.colors import sample_colorscale
    except Exception:
        return FIX_MARKER_OUTLINE
    vals = pd.to_numeric(pd.Series(list(values)), errors="coerce")
    lo = float(cmin) if cmin is not None else float(vals.min())
    hi = float(cmax) if cmax is not None else float(vals.max())
    if not np.isfinite(lo) or not np.isfinite(hi) or hi <= lo:
        norm = [0.5] * len(vals)
    else:
        norm = ((vals.clip(lo, hi) - lo) / (hi - lo)).fillna(0.0).tolist()
    try:
        return sample_colorscale(colorscale, norm)
    except Exception:
        return FIX_MARKER_OUTLINE


def _make_hollow(marker: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of a fixation marker dict rendered as outline-only.

    The fill colour is moved onto the outline (so the colour is preserved) and
    the fill itself is made transparent. Numeric colorscale colours are sampled
    to concrete CSS colours because Plotly can't map a colorscale onto an
    outline. The colorbar is dropped in hollow mode (it needs the coloured fill).
    """
    m = dict(marker)
    color = m.get("color")
    colorscale = m.get("colorscale")
    if colorscale is not None and color is not None and not isinstance(color, str):
        outline_color = _sample_colorscale_colors(
            color, colorscale, m.get("cmin"), m.get("cmax")
        )
    else:
        outline_color = color if color is not None else FIX_MARKER_OUTLINE
    line = dict(m.get("line") or {})
    line["color"] = outline_color
    line["width"] = HOLLOW_OUTLINE_WIDTH
    m["line"] = line
    m["color"] = "rgba(0,0,0,0)"
    m["colorscale"] = None
    m["showscale"] = False
    m["colorbar"] = None
    return m


#: The numeric columns a figure places, sizes or times things by.
_PLOTTED_NUMBERS = ("x", "y", "width", "height", "duration_ms", "timestamp_ms")
#: A word whose box has an infinite edge has no box to draw.
_WORD_BOX_COLUMNS = ("x", "y", "width", "height")
#: The plotted numbers in screen pixels, where a value beyond
#: `DRAWABLE_PX_LIMIT` is as unplaceable as an infinite one.
_PIXEL_NUMBERS = frozenset(_WORD_BOX_COLUMNS)


@overload
def _finite_for_plotting(
    frame: pd.DataFrame,
    extra: Iterable[str] = (),
    *,
    drop_on: Iterable[str] = (),
) -> pd.DataFrame: ...


@overload
def _finite_for_plotting(
    frame: None,
    extra: Iterable[str] = (),
    *,
    drop_on: Iterable[str] = (),
) -> None: ...


def _finite_for_plotting(
    frame: pd.DataFrame | None,
    extra: Iterable[str] = (),
    *,
    drop_on: Iterable[str] = (),
) -> pd.DataFrame | None:
    """``frame`` with ±inf in its plotted numbers read as missing.

    Data checks reports such rows and keeps them in every table; the figure
    cannot place, size or time them, so it draws them as it draws a missing
    value — no marker and no saccade to or from them, the smallest marker for a
    duration, a replay timed by durations. A pixel position or size beyond
    `DRAWABLE_PX_LIMIT` is read the same way: the browser rejects the SVG it
    would make. A row infinite in a ``drop_on`` column is left out (a word
    box). Copies only when there is one."""
    from ..dataio.fixation_source import without_source_cells

    frame = without_source_cells(frame)
    if frame is None or frame.empty:
        return frame
    numbers = {
        c: pd.to_numeric(frame[c], errors="coerce").astype(float)
        for c in dict.fromkeys((*_PLOTTED_NUMBERS, *extra))
        if c in frame.columns
    }
    infinite = {
        c: (v.abs() > DRAWABLE_PX_LIMIT) if c in _PIXEL_NUMBERS else np.isinf(v)
        for c, v in numbers.items()
    }
    infinite = {c: m for c, m in infinite.items() if m.any()}
    if not infinite:
        return frame
    out = frame.copy()
    drop = pd.Series(False, index=frame.index)
    for column, mask in infinite.items():
        out[column] = numbers[column].mask(mask)
        if column in drop_on:
            drop |= mask
    return out[~drop] if drop.any() else out


#: What a redacted letter becomes: a block, or the full-width placeholder for a
#: full-width (CJK) letter, so the masked text keeps each word's length and the
#: letter widths the font fit reads (`_latin_advance`, `_width_fit_font`).
_REDACTED_CHAR = "█"
_REDACTED_FULLWIDTH_CHAR = "〓"


@overload
def redact_word_text(words: pd.DataFrame) -> pd.DataFrame: ...


@overload
def redact_word_text(words: None) -> None: ...


def redact_word_text(words: pd.DataFrame | None) -> pd.DataFrame | None:
    """``words`` with every letter of its ``text`` masked, for ``redact_text``.

    Masked at the builders' door, so no layer of the figure — the labels, the
    word and fixation hovers, the HTML a figure is saved as — carries a word.
    The direction each word was written in is kept as ``right_to_left``, which
    the masked text no longer shows."""
    if words is None or words.empty or "text" not in words.columns:
        return words
    out = words.copy()
    present = words["text"].notna()
    text = words["text"].where(present, "").astype(str)
    out["right_to_left"] = _word_label_rtl(words)
    masked = text.map(
        lambda word: "".join(
            _REDACTED_FULLWIDTH_CHAR if _is_fullwidth(ch) else _REDACTED_CHAR
            for ch in cast("str", word)
        )
    )
    out["text"] = masked.where(present, words["text"])
    return without_word_keys(out)


@overload
def without_word_keys(frame: pd.DataFrame) -> pd.DataFrame: ...


@overload
def without_word_keys(frame: None) -> None: ...


def without_word_keys(frame: pd.DataFrame | None) -> pd.DataFrame | None:
    """``frame`` without its text Word IDs, for ``redact_text``.

    A text Word ID often spells its word (``Hello_3``), so a figure that masks
    the words draws neither table's: the hovers then name each word by its
    number, and no hover field can show one."""
    if frame is None or WORD_KEY not in frame.columns:
        return frame
    return frame.drop(columns=WORD_KEY)


def compute_axis_ranges(
    canvas_width: int,
    canvas_height: int,
    *frames_with_xy: tuple[pd.DataFrame | None, str, str],
    word_frames: Iterable[pd.DataFrame] = (),
    fit_to_monitor: bool = False,
    crop_margin: float | None = None,
    x_limits: tuple[float, float] | None = None,
    y_limits: tuple[float, float] | None = None,
) -> tuple[
    list[Any], list[Any], float | None, float | None, float | None, float | None
]:
    """Compute padded x/y ranges from any number of (frame, x_col, y_col) tuples,
    with an axis given its own ``(low, high)`` limits shown exactly so.

    ``x_limits`` / ``y_limits`` (the ``x_range`` / ``y_range`` figure options)
    replace that axis's range whatever ``fit_to_monitor`` and ``crop_margin``
    say; ``y_limits`` is ``(top, bottom)`` and returned inverted like the rest.
    The data mins/maxs are the data's own either way.
    """
    x_range, y_range, *extent = _fitted_axis_ranges(
        canvas_width,
        canvas_height,
        *frames_with_xy,
        word_frames=word_frames,
        fit_to_monitor=fit_to_monitor,
        crop_margin=crop_margin,
    )
    if x_limits is not None:
        x_range = [float(x_limits[0]), float(x_limits[1])]
    if y_limits is not None:
        y_range = [float(y_limits[1]), float(y_limits[0])]
    x_min, x_max, y_min, y_max = extent
    return x_range, y_range, x_min, x_max, y_min, y_max


def _fitted_axis_ranges(
    canvas_width: int,
    canvas_height: int,
    *frames_with_xy: tuple[pd.DataFrame | None, str, str],
    word_frames: Iterable[pd.DataFrame] = (),
    fit_to_monitor: bool = False,
    crop_margin: float | None = None,
) -> tuple[
    list[Any], list[Any], float | None, float | None, float | None, float | None
]:
    """Compute padded x/y ranges from any number of (frame, x_col, y_col) tuples.

    word_frames contribute box-extent bounds: x, x+width and y, y+height.
    Falls back to (0..canvas_width, canvas_height..0) when there's no data.
    Returns: x_range, y_range (y inverted), and the unpadded mins/maxs.

    With ``fit_to_monitor`` the range always spans the full virtual monitor
    (0..canvas_width, canvas_height..0) regardless of where the data sits, so the
    whole presentation screen is shown and the scanpath appears at its true
    on-monitor position rather than the view cropping to the data extent. The
    returned data mins/maxs still describe the actual data (they size the
    smoothed heatmap grid), so only the visible window changes.

    Cropped, the data is padded by ``crop_margin`` screen px on every side, or
    — ``None``, the default — by 5% of its extent on each axis, at least
    ``CANVAS_PAD_MIN_PX``.
    """
    x_candidates: list[Any] = []
    y_candidates: list[Any] = []

    for df, x_col, y_col in frames_with_xy:
        if df is None or df.empty:
            continue
        if x_col in df.columns:
            x_candidates.extend([df[x_col].min(), df[x_col].max()])
        if y_col in df.columns:
            y_candidates.extend([df[y_col].min(), df[y_col].max()])

    for df in word_frames:
        if df is None or df.empty:
            continue
        x_candidates.extend([df["x"].min(), (df["x"] + df["width"]).max()])
        y_candidates.extend([df["y"].min(), (df["y"] + df["height"]).max()])

    x_range = [0, canvas_width]
    y_range = [canvas_height, 0]
    x_candidates = [v for v in x_candidates if pd.notna(v) and np.isfinite(v)]
    y_candidates = [v for v in y_candidates if pd.notna(v) and np.isfinite(v)]
    if not x_candidates or not y_candidates:
        return x_range, y_range, None, None, None, None

    x_min, x_max = float(min(x_candidates)), float(max(x_candidates))
    y_min, y_max = float(min(y_candidates)), float(max(y_candidates))

    if fit_to_monitor:
        # Show the whole monitor; the scanpath keeps its true on-screen position.
        # Real data mins/maxs are still returned (heatmap-grid extent).
        return [0, canvas_width], [canvas_height, 0], x_min, x_max, y_min, y_max

    if crop_margin is not None:
        pad_x = pad_y = max(float(crop_margin), 0.0)
    else:
        x_span = max(x_max - x_min, 1.0)
        y_span = max(y_max - y_min, 1.0)
        pad_x = max(CANVAS_PAD_MIN_PX, CANVAS_PAD_FRACTION * x_span)
        pad_y = max(CANVAS_PAD_MIN_PX, CANVAS_PAD_FRACTION * y_span)
    x_range = [x_min - pad_x, x_max + pad_x]
    y_range = [y_max + pad_y, y_min - pad_y]
    return x_range, y_range, x_min, x_max, y_min, y_max


@dataclass(frozen=True)
class CoordinateGridTicks:
    """Deterministic, zero-anchored screen-coordinate tick contract."""

    major_spacing: float
    minor_spacing: float
    x_values: tuple[float, ...]
    x_labels: tuple[str, ...]
    y_values: tuple[float, ...]
    y_labels: tuple[str, ...]


def _nice_grid_spacing(raw: float) -> float:
    """Round a positive interval up to the 1/2/5×10ⁿ sequence."""
    exponent = math.floor(math.log10(max(raw, 1e-12)))
    unit = 10.0**exponent
    normalized = raw / unit
    for candidate in (1.0, 2.0, 5.0, 10.0):
        if normalized <= candidate:
            return candidate * unit
    return 10.0 * unit


def _anchored_grid_values(lo: float, hi: float, spacing: float) -> tuple[float, ...]:
    """Ticks clipped to ``lo..hi`` and anchored at global screen coordinate 0."""
    lo, hi = min(lo, hi), max(lo, hi)
    first = math.ceil((lo - spacing * 1e-9) / spacing)
    last = math.floor((hi + spacing * 1e-9) / spacing)
    count = max(0, last - first + 1)
    if count > 10_000:
        raise ValueError(
            "Coordinate-grid spacing creates more than 10,000 ticks; choose a larger interval."
        )
    return tuple(round(index * spacing, 10) for index in range(first, last + 1))


def _grid_label(value: float) -> str:
    return f"{value:g}"


def coordinate_grid_ticks(
    x_range: Sequence[float],
    y_range: Sequence[float],
    *,
    spacing: float | None = None,
    rendered_width: int = 900,
    rendered_height: int = 650,
    monitor_bounds: tuple[float, float, float, float] | None = None,
) -> CoordinateGridTicks:
    """Return screen-X/Y grid ticks without changing either visible range.

    ``spacing=None`` chooses one shared 1/2/5×10ⁿ major interval for both axes.
    Manual intervals stay exact. Labels are thinned when the rendered display
    could not fit them, while the underlying tick/grid positions remain stable.
    ``monitor_bounds`` is accepted to make the coordinate frame explicit; ticks
    are intentionally clipped to the *visible* ranges and always anchored at
    screen zero, so cropped/full-monitor transitions cannot shift the grid.
    """
    if len(x_range) != 2 or len(y_range) != 2:
        raise ValueError("Coordinate-grid ranges must each contain two values.")
    if monitor_bounds is not None and len(monitor_bounds) != 4:
        raise ValueError("monitor_bounds must be (x_min, x_max, y_min, y_max).")
    x_span = abs(float(x_range[1]) - float(x_range[0]))
    y_span = abs(float(y_range[1]) - float(y_range[0]))
    if spacing is None:
        target_x = x_span / max(float(rendered_width) / 90.0, 1.0)
        target_y = y_span / max(float(rendered_height) / 70.0, 1.0)
        major = _nice_grid_spacing(max(target_x, target_y, 1.0))
    else:
        major = float(spacing)
        if not math.isfinite(major) or major <= 0:
            raise ValueError(
                "Coordinate-grid spacing must be a positive finite number."
            )
    x_values = _anchored_grid_values(float(x_range[0]), float(x_range[1]), major)
    y_values = _anchored_grid_values(float(y_range[0]), float(y_range[1]), major)

    def _labels(
        values: tuple[float, ...], pixels: int, minimum_px: int
    ) -> tuple[str, ...]:
        capacity = max(int(pixels) // minimum_px, 1)
        stride = max(1, math.ceil(len(values) / capacity))
        return tuple(
            _grid_label(value) if index % stride == 0 else ""
            for index, value in enumerate(values)
        )

    return CoordinateGridTicks(
        major_spacing=major,
        minor_spacing=major / 5.0,
        x_values=x_values,
        x_labels=_labels(x_values, rendered_width, 68),
        y_values=y_values,
        y_labels=_labels(y_values, rendered_height, 42),
    )


_GRID_LEFT_RESERVE_PX = 52
_GRID_BOTTOM_RESERVE_PX = 36
_GRID_TICK_FONT_PX = DEFAULT_GRID_FONT_SIZE  # legible after true-scale downscaling


def _grid_reserves(
    *, show: bool, font_px: float = _GRID_TICK_FONT_PX
) -> tuple[int, int]:
    """The (left, bottom) margin the coordinate grid's tick labels take: the
    default's, grown in step with a larger tick font."""
    if not show:
        return 0, 0
    grow = max(1.0, float(font_px) / _GRID_TICK_FONT_PX)
    return round(_GRID_LEFT_RESERVE_PX * grow), round(_GRID_BOTTOM_RESERVE_PX * grow)


def _coordinate_grid_axis_options(
    ticks: CoordinateGridTicks, *, axis: str, font_size: float = _GRID_TICK_FONT_PX
) -> dict[str, Any]:
    """Plotly axis options for one restrained major/minor coordinate grid."""
    values = ticks.x_values if axis == "x" else ticks.y_values
    labels = ticks.x_labels if axis == "x" else ticks.y_labels
    return dict(
        showticklabels=True,
        showgrid=True,
        tickmode="array",
        tickvals=list(values),
        ticktext=list(labels),
        ticks="outside",
        ticklen=4,
        tickwidth=1,
        tickcolor="#667085",
        tickfont=dict(size=font_size, color="#475467"),
        gridcolor="rgba(71,84,103,0.22)",
        gridwidth=1,
        zeroline=True,
        zerolinecolor="rgba(16,24,40,0.42)",
        zerolinewidth=1.25,
        minor=dict(
            showgrid=True,
            dtick=ticks.minor_spacing,
            gridcolor="rgba(71,84,103,0.09)",
            gridwidth=0.5,
            ticks="",
        ),
    )


def _apply_coordinate_grid_axes(
    xaxis: dict[str, Any],
    yaxis: dict[str, Any],
    *,
    show: bool,
    spacing: float | None,
    x_range: Sequence[float],
    y_range: Sequence[float],
    rendered_width: int,
    rendered_height: int,
    font_size: float = _GRID_TICK_FONT_PX,
) -> None:
    """Mutate spatial axis dicts only when the optional grid is enabled."""
    if not show:
        return
    ticks = coordinate_grid_ticks(
        x_range,
        y_range,
        spacing=spacing,
        rendered_width=rendered_width,
        rendered_height=rendered_height,
    )
    xaxis.update(_coordinate_grid_axis_options(ticks, axis="x", font_size=font_size))
    yaxis.update(_coordinate_grid_axis_options(ticks, axis="y", font_size=font_size))


# The largest size a spatial figure is laid out at, whatever the recorded screen's.
# Marker sizes, line widths and labels are in the figure's own pixels, so one layout
# size gives them the same look on every screen. Both dims shrink together, so
# boxes/text/fixations keep one true scale. It doesn't limit the size on screen or in a
# file: the app scales the finished figure to the window
# (tabs.render_true_scale_chart), and an export scales it to the size asked for.
_DISPLAY_MAX_HEIGHT = 690
_DISPLAY_MAX_WIDTH = 960


def fit_display_size(
    canvas_width: int,
    canvas_height: int,
    x_range: list[Any],
    y_range: list[Any],
    *,
    spatial_axes: bool,
) -> tuple[int, int]:
    """Return (width, height) for `fig.update_layout` so the plot fits onscreen.

    With `scaleanchor="x", scaleratio=1` the plot domain shrinks to the data
    aspect ratio, leaving large blank vertical strips when the figure box is
    the full monitor height. We match the figure box to the actual plot
    domain — and additionally clamp both dims so the whole plot fits in one
    viewport without scrolling. Numeric charts have their own readable display size.
    """
    if not spatial_axes:
        return _DISPLAY_MAX_WIDTH, 540
    x_span = x_range[1] - x_range[0]
    y_span = y_range[0] - y_range[1]  # y_range is inverted [y_max, y_min]
    if x_span <= 0 or y_span <= 0:
        return canvas_width, canvas_height
    aspect = x_span / y_span
    w, h = canvas_width, round(canvas_width / aspect)
    # Shrink (preserving aspect) until both dims fit the viewport caps.
    if h > _DISPLAY_MAX_HEIGHT:
        h = _DISPLAY_MAX_HEIGHT
        w = round(h * aspect)
    if w > _DISPLAY_MAX_WIDTH:
        w = _DISPLAY_MAX_WIDTH
        h = round(w / aspect)
    return max(w, 100), max(h, 100)


#: The title/caption styling: `export.annotate_figure` reads it, never a
#: builder, so a figure cache keys no rebuild on it.
TEXT_STYLE_FIELDS = (
    "title_font_size",
    "caption_font_size",
    "caption_color",
    "show_credit",
)

# Extra figure size (px) reserved OUTSIDE the equal-aspect plot region for a
# right-side colorbar or a top legend. Without this, Plotly's automargin shrinks
# the scaleanchor'd plot domain to fit them — and because the word labels are
# sized for the full fitted_w x fitted_h plot region, a shrunken plot leaves the
# text overflowing the boxes. Mirroring the CONTROLS_MARGIN_PX trick the
# animation uses for its transport controls, we instead grow the figure by
# the reserve and pin it as an explicit margin, so the plot region stays exactly
# fitted_w x fitted_h whether or not a colorbar/legend is shown.
_COLORBAR_RESERVE_PX = 160
_LEGEND_RESERVE_PX = 60
# Top reserve for the overlay-comparison figure's title + A/B legend (same idea
# as _LEGEND_RESERVE_PX, but the title needs a touch more room).
_OVERLAY_TOP_PX = 64
#: The Compare A/B legend is the only thing naming the two readings, so
#: it reads larger than the figure's body text (overlay, split and co-animation).
_COMPARE_LEGEND_FONT_SCALE = 1.3


#: Room between the plot, or what sits under it, and a legend below it.
_LEGEND_GAP_PX = 8


def _legend_rows_height(labels: Sequence[str], width: int, font_size: int) -> int:
    """The height a horizontal legend of ``labels`` takes when it wraps at
    ``width``: each entry is its swatch and its text, at about 0.6 em a
    character, and each row a line and a half of the font."""
    rows, used = 1, 0.0
    for label in labels:
        entry = 40 + 0.6 * font_size * len(str(label))
        if used and used + entry > width:
            rows, used = rows + 1, 0.0
        used += entry
    return int(rows * font_size * 1.5 + 10 + _LEGEND_GAP_PX)


def _compare_legend_font(
    base_font_size: float | None, font_family: str | None = None
) -> dict[str, Any]:
    """The A/B legend's font in every Compare figure."""
    font: dict[str, Any] = {
        "size": round(float(base_font_size or 16) * _COMPARE_LEGEND_FONT_SCALE)
    }
    if font_family:
        font["family"] = font_family
    return font


# A horizontal colorbar sits below the plot, so it reserves bottom (not right).
_COLORBAR_BOTTOM_PX = 96


def _decoration_margins(
    fitted_w: int,
    fitted_h: int,
    *,
    legend: bool,
    colorbar_right: bool = False,
    colorbar_below: bool = False,
    bottom: int = 0,
    coordinate_grid: bool = False,
    coordinate_grid_font_size: float = _GRID_TICK_FONT_PX,
) -> dict[str, Any]:
    """Grow a spatial figure so a right/bottom colorbar + top legend sit in
    reserved margin instead of stealing space from the equal-aspect plot region.

    Returns ``{"width", "height", "margin"}`` for ``fig.update_layout``: the plot
    region stays ``fitted_w x fitted_h`` (so the true-to-scale word labels keep
    matching the boxes); ``bottom`` reserves additional space below the plot for
    transport controls (the animation figure); ``colorbar_right`` /
    ``colorbar_below`` reserve room for a vertical / horizontal colour bar —
    both, when the fixations' and the heatmap's bars point different ways.
    """
    right = _COLORBAR_RESERVE_PX if colorbar_right else 0
    cb_bottom = _COLORBAR_BOTTOM_PX if colorbar_below else 0
    top = _LEGEND_RESERVE_PX if legend else 0
    left, grid_bottom = _grid_reserves(
        show=coordinate_grid, font_px=coordinate_grid_font_size
    )
    return {
        "width": fitted_w + left + right,
        "height": fitted_h + top + bottom + cb_bottom + grid_bottom,
        "margin": dict(l=left, r=right, t=top, b=bottom + cb_bottom + grid_bottom),
    }


def _colorbar_reserves(*bars: tuple[bool, str]) -> dict[str, bool]:
    """``colorbar_right`` / ``colorbar_below`` for `_decoration_margins`, from
    each bar's ``(drawn, orientation)``."""
    return {
        "colorbar_right": any(on and o != "Horizontal" for on, o in bars),
        "colorbar_below": any(on and o == "Horizontal" for on, o in bars),
    }


def _colorbar_dict(
    title: str,
    *,
    orientation: str = "Vertical",
    tickangle: int = 0,
    tickfont_size: int = 12,
    thickness: int = DEFAULT_COLORBAR_THICKNESS,
    length: float | None = None,
) -> dict[str, Any]:
    """A styled Plotly colorbar dict (vertical right / horizontal below), with
    rotatable, sizable tick labels and a slim bar. ``thickness`` is in px;
    ``length`` a fraction of the plot's side, ``None`` the orientation's own."""
    horizontal = orientation == "Horizontal"
    cb: dict[str, Any] = dict(
        title=dict(
            text=title,
            side="top" if horizontal else "right",
            font=dict(size=max(10, int(tickfont_size) + 1)),
        ),
        thickness=int(thickness),
        tickangle=int(tickangle),
        tickfont=dict(size=int(tickfont_size)),
        outlinewidth=0,
    )
    if horizontal:
        cb.update(
            orientation="h",
            x=0.5,
            xanchor="center",
            y=-0.04,
            yanchor="top",
            lenmode="fraction",
            len=0.6 if length is None else float(length),
        )
    else:
        cb.update(
            x=1.02,
            xanchor="left",
            y=0.5,
            yanchor="middle",
            lenmode="fraction",
            len=COLORBAR_LEN_FRACTION if length is None else float(length),
        )
    return cb


def _colorbar_style(
    settings: FigureSettings, bar: Literal["fixation", "heatmap", "raw_gaze"]
) -> dict[str, Any]:
    """The :func:`_colorbar_dict` keywords of one of the `COLOR_BARS`, from
    the figure's settings."""
    return {
        key: getattr(settings, f"{bar}_colorbar_{key}")
        for key in ("orientation", "tickangle", "tickfont_size", "thickness", "length")
    }


#: The axis and legend text on a dark background, unless a colour was chosen.
FONT_COLOR_ON_DARK = "#f2f2f2"


def _is_dark(color: str | None) -> bool:
    """Whether ``color`` is dark enough that near-black text is hard to read."""
    lab = _color_lab(color) if color else None
    return lab is not None and lab[0] < 50


def _figure_font(settings: FigureSettings) -> dict[str, Any]:
    """The figure's body font: its family, the house font when unset, at the
    base size, in the axis and legend text colour. A new dict each call, so a
    caller can restyle its copy."""
    font = dict(
        family=settings.font_family or FONT_FAMILY, size=settings.base_font_size
    )
    # The white template the figures start from draws its text in the
    # default colour already; only another one is written out.
    if settings.font_color and settings.font_color.lower() != DEFAULT_FONT_COLOR:
        font["color"] = settings.font_color
    elif _is_dark(settings.background_color):
        font["color"] = FONT_COLOR_ON_DARK
    return font


def _typed_axis_title(title: str | None) -> str | None:
    """A typed axis title, ``None`` (the field's name) when it is only
    spaces, as the app's box and a link read it; ``""`` stays hidden."""
    return title if not title or title.strip() else None


def _style_chart_axes(fig: go.Figure, settings: FigureSettings) -> go.Figure:
    """A chart's axis titles, ticks and limits as the settings set them; the
    builder's own where they are left at their defaults."""
    style_axes(
        fig,
        AxisText(
            title=_typed_axis_title(settings.x_axis_title),
            tick_step=settings.x_tick_step,
            tick_suffix=settings.x_tick_suffix,
            range=settings.chart_x_range,
        ),
        AxisText(
            title=_typed_axis_title(settings.y_axis_title),
            tick_step=settings.y_tick_step,
            tick_suffix=settings.y_tick_suffix,
            range=settings.chart_y_range,
        ),
        y_title_position=cast("YTitlePosition", settings.y_axis_title_position),
    )
    # A split comparison names each panel on its top edge: a y title above
    # the plot goes over the name.
    lift = _panel_names_px(fig)
    if not lift:
        return fig
    for note in fig.layout.annotations or ():
        if str(note.name or "").startswith(ABOVE_TITLE_NAME):
            note.yshift = float(note.yshift or 0) + lift
            top = note.yshift + 1.5 * float(note.font.size or settings.base_font_size)
            fig.layout.margin.t = max(float(fig.layout.margin.t or 0), math.ceil(top))
    return fig


def _colorbar_owners(fig: go.Figure) -> list[Any]:
    """Every object drawing a colour bar on ``fig``, in trace order: a trace
    with its own scale (``go.Heatmap``) or a trace's marker."""
    owners = []
    for trace in fig.data:
        if getattr(trace, "showscale", None):
            owners.append(trace)
            continue
        marker = getattr(trace, "marker", None)
        if marker is not None and getattr(marker, "showscale", None):
            owners.append(marker)
    return owners


def _arrange_colorbars(fig: go.Figure) -> None:
    """Give each of several colour bars its own place.

    `_colorbar_dict` puts every bar of one orientation at one spot, so a
    heatmap's scale and the fixations' would be drawn over each other. With two or
    more pointing the same way, vertical bars stand side by side to the right
    of the plot and horizontal ones stack below it, the figure growing by the
    room they take — the plot region, and so the true-to-scale text, keep
    their size. A bar alone in its orientation keeps its geometry exactly (a
    vertical and a horizontal bar each already have their reserved margin).
    Each bar is its own mapping (variable, units, palette, range): none is
    merged into another, so every scale stays readable.
    """
    owners = _colorbar_owners(fig)
    below = [o for o in owners if o.colorbar.orientation == "h"]
    right = [o for o in owners if o.colorbar.orientation != "h"]
    layout = fig.layout
    if len(below) > 1:
        first = below[0].colorbar
        tick_px = float(first.tickfont.size or 12)
        rotated = abs(float(first.tickangle or 0)) > 30
        # Title above the bar, the bar, its tick labels below.
        row_px = 56.0 + 2.0 * tick_px + (2.0 * tick_px if rotated else 0.0)
        height = float(layout.height or 450)
        top, bottom = float(layout.margin.t or 0), float(layout.margin.b or 0)
        plot_h = max(height - top - bottom, 1.0)
        base_y = float(first.y if first.y is not None else -0.04)
        for i, owner in enumerate(below):
            owner.colorbar.y = base_y - i * row_px / plot_h
        grow = (len(below) - 1) * row_px
        fig.update_layout(height=height + grow, margin=dict(b=bottom + grow))
    if len(right) > 1:
        first = right[0].colorbar
        tick_px = float(first.tickfont.size or 12)
        # The bar, its tick labels, then its title read sideways.
        step_px = 70.0 + 3.0 * tick_px
        # Every spatial builder sizes its figure; Plotly's own default otherwise.
        width = float(layout.width or 700)
        left, margin_r = float(layout.margin.l or 0), float(layout.margin.r or 0)
        plot_w = max(width - left - margin_r, 1.0)
        base_x = float(first.x if first.x is not None else 1.02)
        for i, owner in enumerate(right):
            owner.colorbar.x = base_x + i * step_px / plot_w
        new_right = (
            max(margin_r, float(_COLORBAR_RESERVE_PX)) + (len(right) - 1) * step_px
        )
        fig.update_layout(
            width=width + (new_right - margin_r), margin=dict(r=new_right)
        )


# Text in Plotly is sized in screen pixels with no native "data unit" mode, so
# to keep word labels true-to-scale we convert a real (monitor-pixel) font size
# into the figure's screen pixels using the same scale the boxes/fixations use.
_MIN_LABEL_PX = 1.0

# Advance-width / em of a monospaced glyph, used to back the box *width* cap that
# stops long words from colliding when the on-screen font is a touch wider than
# the one the experiment was rendered in. Latin monospace (DejaVu Sans Mono,
# Courier, …) ≈ 0.6 em; in a full-width CJK monospace (Noto Sans Mono CJK) the CJK
# glyphs are a full square (1.0 em) while Latin glyphs are half-width (0.5 em).
# Reading stimuli are monospaced (OneStop, MultiplEYE), so summing per-character
# advances recovers a per-word em (≈ the font size) even for mixed CJK+Latin runs
# (a Chinese paragraph with an English URL), which a single global aspect can't.
_MONO_ASPECT = 0.6
_CJK_LATIN_ASPECT = 0.5
_FULLWIDTH_ASPECT = 1.0
_WIDTH_FIT_MARGIN = 0.92  # leave a sliver of horizontal padding inside each box


def _is_fullwidth(ch: str) -> bool:
    """Whether ``ch`` is an East-Asian wide / full-width glyph (≈ 1 em advance)."""
    o = ord(ch)
    return (
        0x1100 <= o <= 0x115F  # Hangul Jamo
        or 0x2E80 <= o <= 0x303E  # CJK radicals / Kangxi / CJK symbols & punct
        or 0x3041 <= o <= 0x33FF  # Hiragana, Katakana, CJK symbols
        or 0x3400 <= o <= 0x4DBF  # CJK Unified Ext A
        or 0x4E00 <= o <= 0x9FFF  # CJK Unified
        or 0xA000 <= o <= 0xA4CF  # Yi
        or 0xAC00 <= o <= 0xD7A3  # Hangul syllables
        or 0xF900 <= o <= 0xFAFF  # CJK compatibility
        or 0xFF00 <= o <= 0xFF60  # full-width forms
        or 0xFFE0 <= o <= 0xFFE6  # full-width signs
    )


#: How far below its box's middle a label drawn in a CJK font is anchored, in
#: ems. Plotly centres a text label with one fixed shift for every font, which
#: puts the baseline of Noto Sans (Mono) CJK about 0.15 em higher than the line
#: a page typeset in it sits on: on MultiplEYE's stimulus images (28 px), every
#: line's labels drew 4 px above the image's own text, Chinese and Latin words
#: alike.
_CJK_FONT_LABEL_DROP_EM = 0.15

#: How far below its anchor Plotly puts the baseline of a "middle center" text,
#: in ems, whatever the font.
_PLOTLY_MIDDLE_BASELINE_EM = 0.25


#: Full-width punctuation, which a browser trims when two stand side by side.
_FULLWIDTH_PUNCTUATION = re.compile(
    "[\u2018\u2019\u201c\u201d\u3000-\u303f\uff01-\uff0f\uff1a-\uff20"
    "\uff3b-\uff40\uff5b-\uff65]"
)
#: Word joiner: no width, no line break, and it keeps two marks from touching.
_WORD_JOINER = "\u2060"


def _keep_punctuation_width(text: str) -> str:
    """``text`` with a word joiner between each two adjacent full-width marks.

    Chrome trims the space between two full-width punctuation marks side by
    side (CSS ``text-spacing-trim``), so ``），`` draws half an em narrower
    than the full em each mark takes on a stimulus page. A label centred in
    its box then slides toward the middle on both sides of the pair. The
    joiner is invisible and has no width, but the marks no longer touch, so
    each keeps its em."""
    if len(text) < 2:
        return text
    out = [text[0]]
    for prev, ch in itertools.pairwise(text):
        if _FULLWIDTH_PUNCTUATION.match(prev) and _FULLWIDTH_PUNCTUATION.match(ch):
            out.append(_WORD_JOINER)
        out.append(ch)
    return "".join(out)


def _label_drop_em(font_family: str | None) -> float:
    """`_CJK_FONT_LABEL_DROP_EM` when the label font is a CJK one (its first
    family names CJK), else 0."""
    first = str(font_family or "").split(",", 1)[0]
    return _CJK_FONT_LABEL_DROP_EM if "cjk" in first.lower() else 0.0


def _word_label_y(words: pd.DataFrame, em: float, *, drop_em: float = 0.0) -> pd.Series:
    """Where each word label is anchored: ``drop_em`` below its box's middle —
    except a word that declares the baseline it was drawn on
    (``stimulus_baseline_px``), which is anchored so that its letters stand
    there. ``em`` is the label's font size in data px.

    A baseline outside the word's own box is not one the word stood on, so it
    is not used. One on the box's bottom edge is: letters may end where their
    box does."""
    from ..analysis.measures import word_box_bounds

    _, top, _, bottom = word_box_bounds(words)
    middle = pd.Series((top + bottom) / 2 + drop_em * em, index=words.index)
    if "stimulus_baseline_px" not in words.columns:
        return middle
    baseline = pd.to_numeric(words["stimulus_baseline_px"], errors="coerce")
    return (baseline - _PLOTLY_MIDDLE_BASELINE_EM * em).where(
        (baseline >= top) & (baseline <= bottom), middle
    )


def _latin_advance(words: pd.DataFrame) -> float:
    """Per-em advance of *Latin* glyphs for this corpus' font.

    In a full-width CJK monospace (Noto Sans Mono CJK — MultiplEYE) Latin glyphs
    are half-width (0.5 em); in a plain Latin monospace (Courier/DejaVu — OneStop)
    they're ≈ 0.6 em. Detected from whether the labels are CJK-heavy, so a Chinese
    corpus' embedded English isn't measured with the wrong cell width.
    """
    if "text" not in words.columns:
        return _MONO_ASPECT
    # dropna first: with the Arrow `str` dtype, `.astype(str)` leaves a NaN as a
    # float (it doesn't stringify it), which would break the join + char scan.
    text = "".join(words["text"].dropna().astype(str).tolist())
    if not text:
        return _MONO_ASPECT
    wide = sum(_is_fullwidth(ch) for ch in text)
    return _CJK_LATIN_ASPECT if wide >= 0.3 * len(text) else _MONO_ASPECT


def _line_pitch(words: pd.DataFrame) -> float | None:
    """Median line-to-line distance (data px) of the word boxes.

    The true-to-scale font budget is a fraction of the *line pitch* (the gap
    between consecutive baselines), not the box height: some corpora (MultiplEYE)
    draw AOI boxes tight around the glyph (height ≈ font), while the line slot is
    much taller. OneStop's boxes tile the lines (height == pitch), so there the
    two are the same. Falls back to the
    median box height when there's only one line or geometry is missing.
    """
    if words.empty or "y" not in words.columns or "height" not in words.columns:
        return None
    from ..analysis.measures import cluster_word_lines

    heights = pd.to_numeric(words["height"], errors="coerce")
    y_center = pd.to_numeric(words["y"], errors="coerce") + heights.fillna(0) / 2.0
    centers = y_center.groupby(cluster_word_lines(words)).median().sort_values()
    if len(centers) >= 2:
        pitch = float(centers.diff().dropna().median())
        if pitch > 0:
            return pitch
    box_h = float(heights.median()) if heights.notna().any() else None
    return box_h if box_h and box_h > 0 else None


def _width_fit_font(words: pd.DataFrame) -> float | None:
    """Largest font (data px) at which every word still fits its box width.

    Word boxes hug the rendered text, so a word's box width equals the sum of its
    glyph advances. Each glyph advances 1 em (full-width CJK) or ``_latin_advance``
    em (Latin), so ``box_width / Σ advances`` recovers the em ≈ the font size — per
    word, which is correct even for a CJK word boxed beside a half-width Latin URL
    (a single global aspect would size the line from the narrowest run). The
    tightest words bind, so we take a low quantile (robust to one odd box). For an
    all-Latin corpus this reduces exactly to ``(box_width / n) / aspect``.
    Returns None when there's no text/width to measure.
    """
    if "width" not in words.columns or "text" not in words.columns:
        return None
    latin_adv = _latin_advance(words)
    widths = pd.to_numeric(words["width"], errors="coerce")
    ems = []
    for text, width in zip(words["text"], widths):
        # Skip a NaN label (Arrow `str` keeps it a float, not "nan") or NaN width:
        # neither belongs in the quantile.
        if pd.isna(text) or not np.isfinite(width):
            continue
        units = sum(
            _FULLWIDTH_ASPECT if _is_fullwidth(c) else latin_adv for c in str(text)
        )
        if units > 0:
            ems.append(width / units)
    if not ems:
        return None
    tight = float(pd.Series(ems).quantile(0.05))
    return tight * _WIDTH_FIT_MARGIN if tight > 0 else None


# A monospace word box is its glyphs plus the same padding on every word — half
# the gap to each neighbour (a space, plus any extra word spacing). Line-start
# words carry only the right half, and a fixation cross's box none, so a box
# agrees when it carries the full padding, half of it or none, and most of a
# trial's boxes must agree before the font is read off them.
_PADDED_MIN_AGREEMENT = 0.8
_PADDED_MIN_WORDS = 5
_PADDED_TOL = 0.02  # of one cell, or 1.5 data px, whichever is larger


def _padded_monospace_font(words: pd.DataFrame) -> float | None:
    """The font (data px) of a monospace layout whose boxes are padded alike:
    the character cell (:func:`_padded_monospace_layout`) over the font's
    advance. ``None`` when the layout is not one."""
    layout = _padded_monospace_layout(words)
    return None if layout is None else layout[0] / _latin_advance(words)


def _padded_monospace_layout(words: pd.DataFrame) -> tuple[float, float] | None:
    """``(cell, padding)`` in data px of a monospace layout padded alike.

    Each box is ``n_chars`` cells plus a padding shared by every word, so the
    cell is the slope of box width against word length and the font is that
    cell over the font's advance — exact, with no margin to guess: the padding
    *is* the margin. The slope is read from the *regular* boxes only, leaving
    out each line's first box (it carries only the right half of the padding)
    and any box starting where another does (a fixation cross over the first
    word), since on a short screen those few would tip a median. ``None`` when
    the boxes do not agree (proportional fonts, too few words or lengths,
    full-width text), so the caller falls back to :func:`_width_fit_font`.
    """
    boxes = _padded_box_measures(words)
    if boxes is None:
        return None
    frame, chars, x, width, ok = boxes
    regular = _regular_padded_boxes(frame, x, ok)
    lengths = np.unique(chars[regular])
    if regular.sum() < _PADDED_MIN_WORDS - 1 or len(lengths) < 2:
        return None
    typical = np.array([np.median(width[regular & (chars == n)]) for n in lengths])
    i, j = np.triu_indices(len(lengths), k=1)
    cell = float(np.median((typical[j] - typical[i]) / (lengths[j] - lengths[i])))
    if not np.isfinite(cell) or cell <= 0:
        return None
    pad = float(np.median(width[regular] - chars[regular] * cell))
    if pad < -0.5 * cell:
        return None
    tol = max(1.5, _PADDED_TOL * cell)
    glyphs = chars[ok] * cell
    agree = (
        (np.abs(width[ok] - glyphs - pad) <= tol)
        | (np.abs(width[ok] - glyphs - pad / 2) <= tol)
        | (np.abs(width[ok] - glyphs) <= tol)
    )
    if agree.mean() < _PADDED_MIN_AGREEMENT:
        return None
    return cell, pad


class _PaddedBoxes(NamedTuple):
    """The word boxes a padded monospace layout is read from: the words with
    text, each one's length in characters, left edge and width, and whether
    all three are usable."""

    frame: pd.DataFrame
    chars: np.ndarray
    x: np.ndarray
    width: np.ndarray
    ok: np.ndarray


def _padded_box_measures(words: pd.DataFrame) -> _PaddedBoxes | None:
    """The boxes `_padded_monospace_layout` reads, or ``None`` without the
    columns, with full-width text, or with too few usable boxes."""
    if not {"x", "width", "text"} <= set(words.columns):
        return None
    frame = words.dropna(subset=["text"])
    text = frame["text"].astype(str)
    if any(_is_fullwidth(ch) for ch in "".join(text.tolist())):
        return None
    chars = text.str.len().to_numpy(dtype=float)
    x = pd.to_numeric(frame["x"], errors="coerce").to_numpy(dtype=float)
    width = pd.to_numeric(frame["width"], errors="coerce").to_numpy(dtype=float)
    ok = (chars > 0) & np.isfinite(width) & (width > 0) & np.isfinite(x)
    if ok.sum() < _PADDED_MIN_WORDS:
        return None
    return _PaddedBoxes(frame, chars, x, width, ok)


def _regular_padded_boxes(
    frame: pd.DataFrame, x: np.ndarray, ok: np.ndarray
) -> np.ndarray:
    """The usable boxes that carry the full padding: not a line's first box,
    and not one starting where another does."""
    regular = ok.copy()
    if {"y", "height"} <= set(frame.columns):
        from ..analysis.measures import cluster_word_lines

        lines = np.asarray(cluster_word_lines(frame))
        for line in pd.unique(lines[ok]):
            on_line = np.flatnonzero(ok & (lines == line))
            regular[on_line[x[on_line] <= x[on_line].min()]] = False
    shared_start = pd.Series(x).duplicated(keep=False).to_numpy()
    regular &= ~shared_start
    return regular


def _word_label_x(words: pd.DataFrame) -> np.ndarray:
    """Where each word label is centred: the middle its letters are declared to
    have had (``stimulus_center_px``), when that is inside the word's box; else
    as its box says (`_boxed_label_x`)."""
    from ..analysis.measures import word_box_bounds

    label_x = _boxed_label_x(words)
    if "stimulus_center_px" not in words.columns:
        return label_x
    left, _, right, _ = word_box_bounds(words)
    center = pd.to_numeric(words["stimulus_center_px"], errors="coerce").to_numpy(
        dtype=float
    )
    return np.where((center >= left) & (center <= right), center, label_x)


def _boxed_label_x(words: pd.DataFrame) -> np.ndarray:
    """Where a word's box puts its label: centred on the box's middle — except a
    line's first word in a padded monospace layout.

    There the box carries only the right half of the padding (the line starts
    at the text), so the word sat flush with the box's left edge in the
    experiment; centring it in the box would shift it right by a quarter of the
    gap.
    Such a word is centred on its own letters instead, starting at ``x``.
    Right-to-left words and every other layout keep the box's middle.
    """
    from ..analysis.measures import cluster_word_lines, word_box_bounds

    x0, _, x1, _ = word_box_bounds(words)
    label_x = (x0 + x1) / 2.0
    layout = _padded_monospace_layout(words) if len(words) else None
    if layout is None or not {"y", "height"} <= set(words.columns):
        return label_x
    cell, pad = layout
    chars = words["text"].astype(str).str.len().to_numpy(dtype=float)
    width = x1 - x0
    half_padded = np.abs(width - chars * cell - pad / 2) <= max(1.5, _PADDED_TOL * cell)
    ltr = ~_word_label_rtl(words).to_numpy()
    lines = np.asarray(cluster_word_lines(words))
    first = np.zeros(len(words), dtype=bool)
    for line in pd.unique(lines):
        on_line = np.flatnonzero(lines == line)
        first[on_line[x0[on_line] <= np.nanmin(x0[on_line])]] = True
    flush = first & half_padded & ltr & (chars > 0)
    label_x = label_x.copy()
    label_x[flush] = x0[flush] + chars[flush] * cell / 2.0
    return label_x


def _display_scale(
    x_range: list[Any], y_range: list[Any], fitted_w: int, fitted_h: int
) -> float:
    """Screen px per data unit for a fixed-size, equal-aspect spatial plot.

    With ``scaleratio=1`` the x and y mappings are identical; we take the min so
    rounding can never make text/markers sized through this overflow the boxes.
    Returns 1.0 for degenerate ranges.
    """
    x_span = x_range[1] - x_range[0]
    y_span = y_range[0] - y_range[1]  # y_range is inverted [y_max, y_min]
    if x_span <= 0 or y_span <= 0:
        return 1.0
    return min(fitted_w / x_span, fitted_h / y_span)


def _declared_font_px(words: pd.DataFrame) -> float | None:
    """The stimulus font size (data px) the words declare, or ``None``."""
    if words.empty or "stimulus_font_px" not in words.columns:
        return None
    px = pd.to_numeric(words["stimulus_font_px"], errors="coerce").dropna()
    px = px[px > 0]
    return float(px.iloc[0]) if not px.empty else None


def _word_label_font_px(
    words: pd.DataFrame,
    *,
    scale: float,
    line_spacing: float,
    manual_font_px: float,
    scale_text_to_boxes: bool,
) -> float:
    """Word-label font size in *screen* px so the text stays true-to-scale.

    The experiment's font lives in monitor pixels. To keep the rendered glyphs
    the same physical fraction of the (data-space) word boxes at any display
    size, the font is expressed in data px and multiplied by ``scale`` (screen
    px per data unit):

    - ``scale_text_to_boxes`` (default): one line of text fills
      ``1 / line_spacing`` of the **line pitch** (the median line-to-line distance
      from the data, see :func:`_line_pitch`) — *not* the raw box height, which is
      only equal to the pitch when the boxes tile the lines. For OneStop the boxes
      tile the lines (pitch == height) and ``line_spacing == 3`` (one blank line
      above + below), so the budget is height / 3; for corpora whose AOI
      boxes hug the glyph (MultiplEYE), the pitch is the right, larger budget. The
      size is *also* capped so the longest words still fit their box width (see
      :func:`_width_fit_font`), which keeps the font from colliding; the smaller of
      the two wins.
      **Except** when the boxes hold their word plus the same padding, half the
      gap to each neighbour (:func:`_padded_monospace_font`): then the font is
      read off the boxes exactly,
      and neither the line-spacing guess nor the fit's safety margin applies —
      each would shrink such text by its own few percent.
      **And before either**, a size the dataset declares on its words
      (``stimulus_font_px``, the font its stimulus was drawn in) is exact on
      every screen, including one whose few boxes cannot give it (a one-word
      feedback screen).
    - otherwise / no usable boxes: ``manual_font_px`` is treated as the real
      monitor font size and scaled the same way.
    """
    font_data_px = float(manual_font_px)
    declared = _declared_font_px(words) if scale_text_to_boxes else None
    if declared:
        return max(declared * scale, _MIN_LABEL_PX)
    exact = _padded_monospace_font(words) if scale_text_to_boxes else None
    if exact:
        font_data_px = exact
    elif scale_text_to_boxes and not words.empty and "height" in words.columns:
        pitch = _line_pitch(words)
        height_fit = pitch / line_spacing if (pitch and line_spacing > 0) else None
        width_fit = _width_fit_font(words)
        candidates = [c for c in (height_fit, width_fit) if c and c > 0]
        if candidates:
            font_data_px = min(candidates)
    return max(font_data_px * scale, _MIN_LABEL_PX)


def _resolve_marker_colors(
    color_data: pd.Series | None,
    *,
    is_numeric_color: bool,
    uniform_color: str | None = DEFAULT_FIXATION_COLOR,
    vocabulary: Iterable[str] | None = None,
) -> tuple[object, list[Any]]:
    """Return (marker_color, category_legend) for the fixation scatter trace.

    - Numeric color_data is passed straight through (Plotly maps it via colorscale).
    - Categorical color_data is mapped to a discrete palette so the picker has
      visible effect, its colours assigned over ``vocabulary`` when given
      (`FigureSettings.color_categories`); the returned legend is a list of
      (category, hex) pairs the caller can render as legend-only scatter traces.
    - No color_data (the uniform default, or a `color_by` column that isn't
      in the frame) paints every marker ``uniform_color``.
    """
    if color_data is None:
        return uniform_color, []
    if is_numeric_color:
        return color_data, []
    colors, legend = _shared_category_colors([color_data], vocabulary=vocabulary)
    return colors[0], legend


def _color_vocabulary(
    settings: FigureSettings, color_by: str | None, *, color_by_line: bool
) -> tuple[str, ...] | None:
    """The labels a figure's category colours are assigned over: the dataset's
    (`FigureSettings.color_categories`) for a ``color_by`` column, none for
    colour-by-line, whose "Line N" labels are the figure's own."""
    if color_by_line or color_by == "line":
        return None
    return settings.color_categories


def _fixation_category_labels(
    fixations: pd.DataFrame,
    words: pd.DataFrame | None,
    color_by: str | None,
    *,
    color_by_line: bool = False,
) -> pd.Series | None:
    """The discrete label each fixation is coloured by, or ``None`` when the
    colouring is not discrete (uniform, numeric, or a column the frame lacks).

    The same labels the static figure draws: ``"Line N"`` / ``"No line"``
    for colour-by-line, against ``words``' own geometry; a categorical column's
    values as strings, ``"(missing)"`` for a gap. Aligned to ``fixations``.
    """
    if fixations.empty:
        return None
    if color_by_line or color_by == "line":
        if words is None or words.empty:
            return None
        from ..analysis.measures import assign_fixation_lines

        line_ids = assign_fixation_lines(fixations, words)
        return line_ids.map(
            lambda v: f"Line {int(v) + 1}" if pd.notna(v) else "No line"
        )
    if (
        not color_by
        or color_by == UNIFORM_COLOR_FIELD
        or color_by not in fixations.columns
        or pd.api.types.is_numeric_dtype(fixations[color_by])
    ):
        return None
    return fixations[color_by]


#: Fill colours for categories. Okabe & Ito's six mid-tone hues, then fourteen
#: more, each the colour of moderate chroma (lightness 30–78) farthest from the
#: ones before it and from the missing-value greys, measured as CIELAB ΔE under
#: normal vision and simulated deuteranopia and protanopia (Machado et al.,
#: 2009). Any two are ≥ 23 ΔE*ab apart for normal vision and ≥ 13 under either
#: simulation; the greys are ≥ 26 from all of them.
_CATEGORY_PALETTE = (
    "#e69f00",
    "#56b4e9",
    "#009e73",
    "#0072b2",
    "#d55e00",
    "#cc79a7",
    "#7b3121",
    "#bdc573",
    "#84106b",
    "#7b94ff",
    "#00429c",
    "#947b42",
    "#8c1042",
    "#4acede",
    "#94ce9c",
    "#8c4a00",
    "#ce9c42",
    "#846394",
    "#5a734a",
    "#005a52",
)
#: The missing-value grey, and the one used when a scanpath is drawn in it.
_CATEGORY_MISSING = ("#777777", "#aaaaaa")
#: A palette colour this close (ΔE*ab) to a scanpath's own colour is not used:
#: the scanpath's outline would vanish into the fill.
_CATEGORY_AVOID_DELTA_E = 15.0
#: Past the palette, how far (ΔE*ab) a label's own colour must be from every
#: colour already given before it is taken.
_CATEGORY_FALLBACK_DELTA_E = 10.0
#: How many turns round the hue circle a label past the palette tries for a
#: colour that far from the others.
_CATEGORY_HUE_TURNS = 64
#: Past this many labels a label takes its hash colour without that search:
#: each turn is a ΔE pass over every colour given, and this many colours of the
#: hash colours' lightness and chroma no longer all stay that far apart.
_CATEGORY_SEARCH_LIMIT = 60


def _color_lab(color: str) -> tuple[float, float, float] | None:
    """CIELAB (D65) of a ``#rgb`` / ``#rrggbb`` / ``rgb(…)`` colour, else ``None``."""
    text = str(color).strip().lower()
    try:
        if text.startswith("#") and len(text) in (4, 7):
            digits = text[1:] if len(text) == 7 else "".join(c * 2 for c in text[1:])
            channels = [int(digits[i : i + 2], 16) / 255 for i in (0, 2, 4)]
        elif text.startswith(("rgb(", "rgba(")):
            parts = text[text.index("(") + 1 : text.rindex(")")].split(",")
            channels = [float(part) / 255 for part in parts[:3]]
        else:
            return None
    except ValueError:
        return None
    r, g, b = (
        c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels
    )
    xyz = (
        (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047,
        0.2126 * r + 0.7152 * g + 0.0722 * b,
        (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883,
    )
    fx, fy, fz = (t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116 for t in xyz)
    return cast(
        "tuple[float, float, float]", (116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz))
    )


def _label_digest(label: str) -> bytes:
    return hashlib.sha256(label.encode("utf-8")).digest()


#: The palette's colours in CIELAB, one row each.
_CATEGORY_PALETTE_LABS = np.array([_color_lab(color) for color in _CATEGORY_PALETTE])


def _palette_slot(label: str) -> int:
    """The ``_CATEGORY_PALETTE`` slot the label's hash prefers."""
    return int.from_bytes(_label_digest(label)[4:8], "big") % len(_CATEGORY_PALETTE)


def _label_hash_color(
    label: str, used: np.ndarray, *, search: bool = True
) -> tuple[str, tuple[float, float, float]]:
    """A colour from the label's own hash, for labels past the palette, with its
    CIELAB. Turned around the hue circle until it is
    ``_CATEGORY_FALLBACK_DELTA_E`` from every ``used`` colour (CIELAB rows), or
    the farthest of ``_CATEGORY_HUE_TURNS`` turns; without ``search``, the
    first turn as it is."""
    digest = _label_digest(label)
    hue = int.from_bytes(digest[:2], "big") / 65536
    light = 0.39 + 0.13 * digest[2] / 255
    saturation = 0.55 + 0.22 * digest[3] / 255
    best: tuple[str, tuple[float, float, float]] | None = None
    best_gap = -1.0
    for _ in range(_CATEGORY_HUE_TURNS):
        rgb = colorsys.hls_to_rgb(hue, light, saturation)
        color = "#" + "".join(f"{round(255 * channel):02x}" for channel in rgb)
        lab = cast("tuple[float, float, float]", _color_lab(color))
        if not search:
            return color, lab
        gap = (
            float(np.sqrt(((used - lab) ** 2).sum(axis=1)).min())
            if len(used)
            else math.inf
        )
        if gap >= _CATEGORY_FALLBACK_DELTA_E:
            return color, lab
        if gap > best_gap:
            best, best_gap = (color, lab), gap
        hue = (hue + 0.381966) % 1
    return cast("tuple[str, tuple[float, float, float]]", best)


@functools.lru_cache(maxsize=128)
def _assigned_category_colors(
    known: tuple[str, ...], extra: tuple[str, ...], avoid: tuple[str, ...]
) -> dict[str | None, str]:
    """:func:`_category_color_map`'s assignment over sorted ``known`` labels,
    then sorted ``extra`` ones, cached: every figure of one dataset passes the
    same vocabulary, so it is assigned once. ``extra`` is settled after
    ``known`` and so moves none of its colours."""
    avoid_labs = [lab for lab in map(_color_lab, avoid) if lab is not None]
    missing = next(c for c in _CATEGORY_MISSING if c not in avoid)
    size = len(_CATEGORY_PALETTE)
    if avoid_labs:
        gaps = np.sqrt(
            ((_CATEGORY_PALETTE_LABS[:, None, :] - np.array(avoid_labs)) ** 2).sum(
                axis=2
            )
        ).min(axis=1)
        free = {slot for slot in range(size) if gaps[slot] >= _CATEGORY_AVOID_DELTA_E}
    else:
        free = set(range(size))
    mapping: dict[str | None, str] = {}
    # The avoided colours and every colour given so far, one CIELAB row each,
    # filled as colours are given: each search reads it without rebuilding it.
    used = np.empty((len(avoid_labs) + 1 + len(known) + len(extra), 3))
    count = len(avoid_labs)
    if count:
        used[:count] = avoid_labs

    def give(
        name: str | None, color: str, lab: Sequence[float] | np.ndarray | None
    ) -> None:
        nonlocal count
        mapping[name] = color
        used[count] = lab
        count += 1

    give(None, missing, _color_lab(missing))
    for group in (known, extra):
        preferred = {name: _palette_slot(name) for name in group}
        waiting = []
        for name in group:
            if preferred[name] in free:
                free.discard(preferred[name])
                give(
                    name,
                    _CATEGORY_PALETTE[preferred[name]],
                    _CATEGORY_PALETTE_LABS[preferred[name]],
                )
            else:
                waiting.append(name)
        for name in waiting:
            if free:
                slot = next(
                    (preferred[name] + step) % size
                    for step in range(1, size + 1)
                    if (preferred[name] + step) % size in free
                )
                free.discard(slot)
                give(name, _CATEGORY_PALETTE[slot], _CATEGORY_PALETTE_LABS[slot])
            else:
                # `mapping` holds the missing grey besides the labels.
                search = len(mapping) <= _CATEGORY_SEARCH_LIMIT
                give(name, *_label_hash_color(name, used[:count], search=search))
    return mapping


def _category_color_map(
    labels: Iterable[str | None],
    avoid: Iterable[str] = (),
    vocabulary: Iterable[str] | None = None,
) -> dict[str | None, str]:
    """Each label's fill colour: deterministic, and distinct within one figure.

    The colours are assigned over ``vocabulary`` — every label the coloured
    column takes in the dataset (`category_vocabulary`) — when given, so a label
    wears one colour in every figure of the dataset; else over the figure's own
    ``labels``. A label's hash names its preferred ``_CATEGORY_PALETTE`` slot.
    Labels that share a slot are settled in sorted order: the first keeps it,
    the others take the next free slot after it. A slot close to an ``avoid``
    colour is never used. Past the palette's size a label takes its own hash
    colour, kept apart from those already given for the first
    ``_CATEGORY_SEARCH_LIMIT`` labels and taken as it is after them. A label of
    ``labels`` the vocabulary lacks is settled after the vocabulary's, in a
    colour none of theirs has where one is left. ``None`` (a missing value) is
    grey.
    """
    present = {label for label in labels if label is not None}
    if vocabulary is None:
        known = tuple(sorted(present))
        extra: tuple[str, ...] = ()
    else:
        known = tuple(sorted({str(label) for label in vocabulary}))
        extra = tuple(sorted(present.difference(known)))
    avoid_key = tuple(sorted({str(color).strip().lower() for color in avoid if color}))
    return dict(_assigned_category_colors(known, extra, avoid_key))


def category_vocabulary(
    column: str | None, *frames: pd.DataFrame | None
) -> tuple[str, ...] | None:
    """Every label ``column`` takes across ``frames``, as text and sorted.

    The `FigureSettings.color_categories` for figures coloured by ``column``,
    so each category keeps one colour in all of them. ``None`` when ``column``
    colours by no categories: unset, the uniform colour, colour-by-line, or a
    column no frame carries as text."""
    if not column or column in (UNIFORM_COLOR_FIELD, "line"):
        return None
    labels: set[str] = set()
    found = False
    for frame in frames:
        if frame is None or column not in frame.columns:
            continue
        values = frame[column]
        if pd.api.types.is_numeric_dtype(values):
            continue
        found = True
        # The figure's own labels are the column as text (`_shared_category_colors`).
        distinct = pd.Series(values.dropna().unique(), dtype=object)
        labels.update(distinct.astype("string").dropna().tolist())
    return tuple(sorted(labels)) if found else None


def _shared_category_colors(
    labels: Sequence[pd.Series | None],
    avoid: Iterable[str] = (),
    vocabulary: Iterable[str] | None = None,
) -> tuple[list[list[str] | None], list[tuple[str, str]]]:
    """One category→colour mapping across several scanpaths (Compare, the dual
    replay), so a category wears the same colour on A and on B.

    The categories' texts determine their colours, independently of row order
    (:func:`_category_color_map`, over ``vocabulary`` when given), and no two
    categories share one. ``avoid`` names the scanpaths' own colours, which
    outline their markers: a category never fills in one, or that scanpath's
    outline would vanish into its fill. Returns each scanpath's per-row colours
    (``None`` where it had no labels) and the shared legend, which lists only
    the labels drawn.
    """
    labels = [
        None
        if col is None
        else col.astype("string").astype(object).where(col.notna(), None)
        for col in labels
    ]
    present = [series for series in labels if series is not None]
    if not present:
        return [None] * len(labels), []
    order = list(pd.unique(pd.concat(present, ignore_index=True)))
    cat_to_color = _category_color_map(
        order, [color for color in avoid if color], vocabulary
    )
    missing = "(missing)"
    while missing in cat_to_color:
        missing = f"{missing} (no value)"
    colors = [
        None if series is None else [cat_to_color[val] for val in series]
        for series in labels
    ]
    return colors, [
        (missing if val is None else val, cat_to_color[val]) for val in order
    ]


#: The ``meta`` marking a colour-category legend entry where the scanpath's
#: own entries share the legend (a comparison, a replay).
_COLORS_LEGEND_META = "legend:colors"


def _add_category_legend(
    fig: go.Figure,
    legend: Sequence[tuple[str, str]],
    color_label: str,
    *,
    outline: Mapping[str, Any] | None = None,
    meta: str | None = _COLORS_LEGEND_META,
) -> None:
    """Legend-only entries naming each colour category (``label: value``), with
    a "… +N more" entry past the qualitative palette's length. Each swatch has
    the markers' ``outline`` (a thin dark one by default) and every entry the
    ``meta``."""
    limit = len(QUALITATIVE_PALETTE)
    line = dict(color=FIX_MARKER_OUTLINE, width=0.5) if outline is None else outline
    for category, color in list(legend)[:limit]:
        fig.add_trace(
            go.Scatter(
                x=[None],
                y=[None],
                mode="markers",
                marker=dict(size=10, color=color, line=dict(line)),
                name=category
                if color_label == "line"
                else f"{_column_name(color_label)}: {category}",
                showlegend=True,
                hoverinfo="skip",
                meta=meta or {"scanpath_layer": "fixations", "scanpath_role": "legend"},
            )
        )
    if len(legend) > limit:
        fig.add_trace(
            go.Scatter(
                x=[None],
                y=[None],
                mode="markers",
                marker=dict(size=10, color="#cccccc"),
                name=f"… +{len(legend) - limit} more",
                showlegend=True,
                hoverinfo="skip",
                meta=meta or {"scanpath_layer": "fixations", "scanpath_role": "legend"},
            )
        )


#: How much larger (font px) the outline layer behind a glyph marker is: a text
#: glyph takes no stroke, so its outline is a second, larger glyph drawn under it.
_GLYPH_DIAMETER_PER_STROKE_PX = 2 * FIXATION_GLYPH_SIZE_SCALE
#: The outline-only form of each glyph shape, for hollow markers.
_HOLLOW_GLYPHS = {"♥": "♡"}


def _recorded_flags(recorded: np.ndarray) -> bool | list[bool]:
    """Which onsets are recorded, for a page script: one flag for the reading,
    or one per fixation when they differ."""
    if len(recorded) and recorded.any() and not recorded.all():
        return [bool(known) for known in recorded]
    return bool(len(recorded) and recorded.all())


def _publication_events(
    rows: pd.DataFrame,
    *,
    spatial: bool,
    side: str = "",
    keys: list[str] | None = None,
    fixation_gap_ms: float = 0.0,
) -> dict[str, Any]:
    """Point identities and displayed-reading times, independent of marker labels.

    A replay passes its ``fixation_gap_ms``, so both name one time."""
    from ..analysis.measures import reading_clock

    clock = reading_clock(rows, fixation_gap_ms=fixation_gap_ms)
    order = rows.get("order_in_trial")
    if order is None:
        order = pd.Series(range(1, len(rows) + 1))
    return {
        "scanpath_layer": "fixations",
        "scanpath_role": "event",
        "publication_event": keys if keys is not None else chart_axes.event_keys(order),
        "publication_order": order.tolist(),
        "publication_spatial": spatial,
        "publication_onset": clock.onsets.tolist(),
        "publication_recorded_clock": _recorded_flags(clock.recorded),
        "publication_reading": side,
    }


def _glyph_scatter_traces(
    x: pd.Series,
    y: pd.Series,
    marker: dict[str, Any],
    glyph: str,
    **top: Any,  # noqa: ANN401 — the top layer's Plotly trace keywords
) -> list[go.Scatter]:
    """Draw a fixation ``marker`` dict as text glyphs (the ♥), bottom first.

    Plotly's marker-symbol enum has no heart, so every builder draws one as
    text, from the marker dict it would otherwise have used, keeping what that
    dict says: duration→size (an array ``textfont.size``, scaled by
    ``FIXATION_GLYPH_SIZE_SCALE``), the colour (a colorscale is sampled to
    literal colours — ``textfont.color`` takes none), the opacity, and a
    non-default outline (Compare's A/B cue) as a larger glyph underneath in the
    outline colour. A hollow marker becomes the outline glyph (♡) in its
    outline colour. ``top`` goes onto the glyph layer (name, hover, legend);
    the outline layer under it takes no hover and no legend entry.

    The replay uses the same glyph layers for the base figure and its frame
    template, so the player only has to move their positions.
    """
    return cast(
        "list[go.Scatter]",
        _glyph_layer_traces(x, y, _glyph_layers(marker, glyph, len(x)), **top),
    )


_DEFAULT_OUTLINES = frozenset({FIX_MARKER_OUTLINE, DEFAULT_FIXATION_OUTLINE_COLOR})


def _glyph_layers(marker: dict[str, Any], glyph: str, n: int) -> list[dict[str, Any]]:
    """What :func:`_glyph_scatter_traces` draws, bottom first, minus positions.

    One dict per layer — ``text`` / ``textfont`` / ``opacity`` — with the
    colours sampled and the sizes scaled, for ``n`` fixations."""
    sizes = np.asarray(marker.get("size"), dtype=float) * FIXATION_GLYPH_SIZE_SCALE
    sizes = np.broadcast_to(sizes, (n,)) if sizes.ndim == 0 else sizes
    color = marker.get("color")
    line = marker.get("line") or {}
    layers: list[tuple[str, object, np.ndarray]] = []
    if isinstance(color, str) and color == "rgba(0,0,0,0)":
        layers.append(
            (
                _HOLLOW_GLYPHS.get(glyph, glyph),
                line.get("color") or FIX_MARKER_OUTLINE,
                sizes,
            )
        )
    else:
        if (
            marker.get("colorscale") is not None
            and color is not None
            and not isinstance(color, str)
        ):
            color = _sample_colorscale_colors(
                color, marker["colorscale"], marker.get("cmin"), marker.get("cmax")
            )
        elif color is not None and not isinstance(color, str):
            color = list(color)
        outline = line.get("color")
        # A glyph skips the default hairline (either spelling) and an
        # outline whose width is 0; any other outline is a ring behind it.
        width = float(line.get("width") or 0)
        if (
            isinstance(outline, str)
            and width > 0
            and (
                outline.lower() not in _DEFAULT_OUTLINES
                or width > DEFAULT_FIXATION_OUTLINE_WIDTH
            )
        ):
            layers.append(
                (glyph, outline, sizes + _GLYPH_DIAMETER_PER_STROKE_PX * width)
            )
        layers.append((glyph, color, sizes))
    opacity = float(marker.get("opacity", 1.0))
    return [
        dict(
            text=[char] * n,
            textfont=dict(color=layer_color, size=list(layer_sizes)),
            opacity=opacity,
        )
        for char, layer_color, layer_sizes in layers
    ]


def _glyph_layer_traces(
    x: pd.Series | list[Any],
    y: pd.Series | list[Any],
    layers: list[dict[str, Any]],
    *,
    make: Callable[..., Any] = go.Scatter,
    **top: object,
) -> list[Any]:
    """:func:`_glyph_layers`' layers drawn at ``x``/``y``; ``top`` on the last.

    ``make=dict`` returns the traces unvalidated, for a replay frame template."""
    traces = []
    for i, layer in enumerate(layers):
        is_top = i == len(layers) - 1
        traces.append(
            make(
                x=x,
                y=y,
                mode="text",
                text=layer["text"],
                textfont=layer["textfont"],
                textposition="middle center",
                opacity=layer["opacity"],
                **(
                    top
                    if is_top
                    else dict(
                        hoverinfo="skip",
                        showlegend=False,
                        legendgroup=top.get("legendgroup"),
                        meta={
                            "scanpath_layer": "fixations",
                            "scanpath_role": "outline",
                        },
                    )
                ),
            )
        )
    return traces


def _glyph_colorbar_trace(
    marker: dict[str, Any], values: Iterable[object]
) -> go.Scatter | None:
    """The colour bar a glyph marker's numeric colouring would have drawn.

    A text glyph carries no colorscale, so the bar rides on an invisible
    two-point marker trace pinned to the same range."""
    if not marker.get("showscale") or marker.get("colorscale") is None:
        return None
    numeric = pd.to_numeric(pd.Series(list(values)), errors="coerce")
    lo = marker.get("cmin")
    hi = marker.get("cmax")
    lo = float(numeric.min()) if lo is None else float(lo)
    hi = float(numeric.max()) if hi is None else float(hi)
    if not (np.isfinite(lo) and np.isfinite(hi)):
        return None
    return go.Scatter(
        x=[None, None],
        y=[None, None],
        mode="markers",
        marker=dict(
            color=[lo, hi],
            colorscale=marker["colorscale"],
            cmin=lo,
            cmax=hi,
            showscale=True,
            colorbar=marker.get("colorbar"),
            size=0,
        ),
        name="color scale",
        meta={"scanpath_layer": "fixations", "scanpath_role": "scale"},
        showlegend=False,
        hoverinfo="skip",
    )


def _marker_symbol(symbol: str | None) -> str:
    """A ``marker.symbol`` Plotly will accept.

    The glyph shapes (♥) aren't in Plotly's symbol enum — the static
    figure draws them as text instead — so anywhere that *must* hand Plotly a
    marker symbol falls back to the default rather than raising.
    """
    if not symbol or symbol in FIXATION_GLYPH_SYMBOLS:
        return DEFAULT_FIXATION_SYMBOL
    return symbol


def _duration_bounds(duration_range: Iterable[float]) -> tuple[float, float]:
    """The fixed scale's (lo, hi) in ms, ordered and never empty."""
    lo, hi = sorted(float(v) for v in duration_range)
    lo = max(lo, 1.0)  # log needs a positive floor; no fixation is shorter
    return lo, max(hi, lo + 1.0)


def _scale_transform(scale: str) -> Callable[[npt.ArrayLike], Any]:
    try:
        return {"sqrt": np.sqrt, "linear": lambda d: d, "log": np.log}[scale]
    except KeyError:
        raise ValueError(
            f"Unknown marker_size_scale {scale!r}; choose one of "
            f"{', '.join(MARKER_SIZE_SCALES)}."
        ) from None


def compute_marker_sizes(
    durations: pd.Series,
    size_range: tuple[float, float] = DEFAULT_MARKER_SIZE_RANGE,
    scale: str = DEFAULT_MARKER_SIZE_SCALE,
    duration_range: tuple[float, float] = DEFAULT_MARKER_DURATION_RANGE,
    relative_bounds: tuple[float, float] | None = None,
) -> np.ndarray:
    """Map fixation durations to marker sizes (px diameter).

    A fixed ``scale`` ("sqrt" / "linear" / "log") maps ``duration_range`` (ms)
    onto ``size_range`` through that curve, the same for every figure: a
    duration at or below the lower bound gets the smallest marker, at or above
    the upper bound the largest, so a fixation's size never depends on the
    other fixations drawn beside it. ``"relative"`` is linear between this
    set's own shortest and longest durations, which is why it is only
    comparable within one figure.

    A fixation with no duration (a scanpath that has none) gets the middle
    size: it is neither short nor long.
    """
    read = pd.to_numeric(pd.Series(durations), errors="coerce")
    unknown = read.isna().to_numpy()
    filled = read.fillna(0)
    min_size, max_size = size_range
    middle = (min_size + max_size) / 2
    if unknown.all():
        return np.full(len(filled), middle, dtype=float)
    if scale == "relative":
        known = filled[~unknown]
        d_min, d_max = relative_bounds or (float(known.min()), float(known.max()))
        if d_max - d_min > 0:
            sizes = np.interp(filled, (d_min, d_max), (min_size, max_size))
        else:
            sizes = np.full(len(filled), middle, dtype=float)
        return np.where(unknown, middle, sizes)
    transform = _scale_transform(scale)
    lo, hi = _duration_bounds(duration_range)
    clipped = np.clip(filled.to_numpy(dtype=float), lo, hi)
    f_lo, f_hi = float(transform(lo)), float(transform(hi))
    frac = (transform(clipped) - f_lo) / (f_hi - f_lo)
    return np.where(unknown, middle, min_size + frac * (max_size - min_size))


def _settings_size_scale(settings: FigureSettings) -> dict[str, Any]:
    """The duration-scale keywords of :func:`compute_marker_sizes`."""
    return {
        "scale": settings.marker_size_scale,
        "duration_range": settings.marker_duration_range,
    }


def _comparison_duration_scale(
    settings: FigureSettings, tracks: Iterable[Track]
) -> dict[str, Any]:
    """Use the extents of the fixations every track draws for relative sizing:
    a fixation its track's flags *Hide* is left out of the extent."""
    scale = _settings_size_scale(settings)
    if settings.marker_size_scale != "relative":
        return scale
    durations = []
    for track in tracks:
        fix = track.shown_fixations
        if fix.empty:
            continue
        durations.append(pd.to_numeric(fix["duration_ms"], errors="coerce").dropna())
    if durations:
        series = pd.concat(durations, ignore_index=True)
        if not series.empty:
            scale["relative_bounds"] = (float(series.min()), float(series.max()))
    return scale


def _duration_key_references(
    duration_range: Iterable[float],
) -> list[tuple[float, str]]:
    """The durations a size key draws, each with its label.

    The lower bound (labelled ``≤``, because everything below it clamps) plus
    the round values 100/200/400/800/1600 ms that fall strictly between the
    bounds — at most three of those, so the key stays compact. The upper
    bound's circle, the largest, is left out: it would dwarf the rest of the key.
    It is drawn only when nothing falls between the bounds, so the key always
    shows two sizes."""
    lo, hi = _duration_bounds(duration_range)
    inner = [d for d in (100, 200, 400, 800, 1600) if lo < d < hi][:3]
    if not inner and hi - lo > 2:
        inner = [round((lo + hi) / 2)]
    refs = [(lo, f"≤{lo:g}")]
    refs += [(float(d), f"{d:g}") for d in inner]
    if len(refs) < 2:
        refs.append((hi, f"≥{hi:g}"))
    last_d, last_label = refs[-1]
    refs[-1] = (last_d, f"{last_label} ms")
    return refs


# Name of the size key's label annotations, so the layer split can find them.
_SIZE_KEY_NAME = "duration_size_key"
# The Illustration stamp shares the size key's bottom-right corner.
_ILLUSTRATION_LABEL_NAME = "illustration_label"


def _stack_bottom_right(fig: go.Figure) -> None:
    """Lift the Illustration stamp above the duration size key when both are drawn.

    Both sit in the plot's bottom-right corner, and either can be added first
    (the public builders stamp the label inside ``make_scanpath_figure`` and add
    the key after; the app's replay does the reverse), so each calls this once
    it is on the figure. The key's height is read off its own circles — the
    only pixel-sized circles in paper coordinates — so the stamp clears the
    largest one at any size range."""
    key_top = [
        float(sh.y1)
        for sh in fig.layout.shapes or ()
        if sh.type == "circle"
        and sh.yref == "paper"
        and sh.ysizemode == "pixel"
        # Only a key inside the bottom-right corner shares the stamp's spot.
        and sh.xanchor == 1
        and sh.yanchor == 0
        and float(sh.x1) <= 0
        and float(sh.y0) >= 0
    ]
    if not key_top:
        return
    for ann in fig.layout.annotations or ():
        if ann.name == _ILLUSTRATION_LABEL_NAME:
            ann.yshift = max(key_top) + 4.0


# --- Legend layout (where each legend sits) ---------------------------------
#
# Each legend *kind* can be moved to a spot of its own, sized, and laid out as a
# stack or a row, on top of its own layer's show/hide switch. A kind left on
# "auto" throughout is drawn in its default place. A kind moved anywhere gets its
# own Plotly legend (``legend2`` …), and a spot outside the plot grows the figure
# on that side, so the equal-aspect plot region — and the true-to-scale text with
# it — keeps its size (the same rule as `_decoration_margins`).

#: The size key's own spot when left on "auto": inside, bottom-right.
_SIZE_KEY_AUTO_POSITION = "bottom-right-inside"
#: A moved legend's spot when only its arrangement or size was set.
_LEGEND_AUTO_POSITION = "top-right-outside"
_LEGEND_IDS = {"compare": "legend2", "saccades": "legend3", "colors": "legend4"}
_LEGEND_GAP_PX = 8
#: Every legend's text: entries, group titles and the size key's labels.
LEGEND_TEXT_COLOR = "#000000"

#: Spots whose legend reads as a row by default; the rest stack.
_ROW_SPOTS = ("top-center", "bottom-center")


def _legend_text_color(fig: go.Figure) -> str:
    """The legends' and keys' text colour: the figure's font colour when
    `_figure_font` wrote one (chosen, or light on a dark background), else
    black."""
    chosen = fig.layout.font.color if fig.layout.font else None
    return str(chosen) if chosen else LEGEND_TEXT_COLOR


def _legend_panel(text: str, background: str | None, opacity: float) -> str:
    """The translucent panel behind a legend drawn over the plot: white, or
    black under light text on a dark ``background``, so the text stays
    readable on it."""
    shade = 0 if _is_dark(background) and not _is_dark(text) else 255
    return f"rgba({shade},{shade},{shade},{opacity:g})"


def normalize_legend_layout(layout: Mapping[str, Any] | None) -> dict[str, Any]:
    """``{kind: {"position", "arrangement", "size"}}`` with every kind present.

    Unknown kinds, positions and arrangements, and a size that is not a
    positive whole number, raise ``ValueError`` rather than being dropped, so
    a typo in a script or a link can't quietly draw the default. ``size`` is
    the legend's text size in px, or ``None`` for the figure's own.
    """
    out: dict[str, dict[str, str | int | None]] = {
        kind: {"position": "auto", "arrangement": "auto", "size": None}
        for kind in LEGEND_KINDS
    }
    for kind, spec in dict(layout or {}).items():
        if kind not in out:
            raise ValueError(
                f"Unknown legend {kind!r}; expected one of {', '.join(LEGEND_KINDS)}."
            )
        spec = dict(spec or {})
        unknown = set(spec) - {"position", "arrangement", "size"}
        if unknown:
            raise ValueError(
                f"Unknown legend setting(s) {sorted(unknown)} for {kind!r}; "
                "expected position, arrangement, size."
            )
        position = canonical_legend_position(spec.get("position"))
        if position is None:
            raise ValueError(
                f"Legend position {spec.get('position')!r} for {kind!r}; "
                f"expected one of {', '.join(LEGEND_POSITIONS)}."
            )
        arrangement = str(spec.get("arrangement") or "auto")
        if arrangement not in LEGEND_ARRANGEMENTS:
            raise ValueError(
                f"Legend arrangement {arrangement!r} for {kind!r}; expected one "
                f"of {', '.join(LEGEND_ARRANGEMENTS)}."
            )
        size = spec.get("size")
        if size is not None:
            try:
                size = int(size)
            except (TypeError, ValueError, OverflowError):
                raise ValueError(
                    f"Legend size {size!r} for {kind!r} must be a whole number."
                ) from None
            if size <= 0:
                raise ValueError(f"Legend size for {kind!r} must be positive.")
        out[kind] = {"position": position, "arrangement": arrangement, "size": size}
    return out


def parse_legend_spec(text: str) -> dict[str, Any]:
    """``"right-outside,stacked,14"`` → ``{"position", "arrangement"?, "size"?}``.

    The spelling shared by ``render --legend KIND=…``, the ``legend_<kind>``
    link parameters and the code snippet: a position first (``<spot>-outside``
    or ``<spot>-inside``, or ``auto``), then an
    arrangement and a text size in either order, each recognised by its
    value. Raises ``ValueError`` on anything else.
    """
    head, *rest = [part.strip().lower() for part in str(text).split(",")]
    spec: dict[str, Any] = {"position": head or "auto"}
    for part in (p for p in rest if p):
        if part in LEGEND_ARRANGEMENTS:
            spec["arrangement"] = part
        elif part.isdigit():
            spec["size"] = int(part)
        else:
            raise ValueError(
                f"{part!r} is neither an arrangement "
                f"({', '.join(LEGEND_ARRANGEMENTS[1:])}) nor a text size."
            )
    # Validates the position against `LEGEND_POSITIONS`.
    spec["position"] = normalize_legend_layout({"compare": spec})["compare"]["position"]
    return spec


def legend_spec_text(spec: Mapping[str, Any]) -> str:
    """The inverse of :func:`parse_legend_spec`, for a normalized entry."""
    parts = [str(spec["position"])]
    if spec.get("arrangement", "auto") != "auto":
        parts.append(str(spec["arrangement"]))
    if spec.get("size") is not None:
        parts.append(str(int(spec["size"])))
    return ",".join(parts)


def legend_is_moved(spec: Mapping[str, object]) -> bool:
    return (
        spec["position"] != "auto"
        or spec["arrangement"] != "auto"
        or spec["size"] is not None
    )


def _trace_legend_kind(trace: go.Scatter | go.Heatmap, *, comparing: bool) -> str:
    if trace.legendgroup == "saccade_type":
        return "saccades"
    if trace.meta == _COLORS_LEGEND_META or not comparing:
        return "colors"
    return "compare"


def _legend_extent(
    names: list[str],
    font_px: float,
    *,
    horizontal: bool,
    max_width: float | None = None,
    row_gap: float = 0.0,
) -> tuple[float, float]:
    """A legend's estimated ``(width, height)`` in px, for reserving room.

    A row wider than ``max_width`` wraps as Plotly wraps it: every entry then
    takes the widest entry's width, so the row becomes a grid of as many of
    those cells as fit, and the legend is as tall as its rows, ``row_gap``
    apart."""
    row = max(font_px * 1.3, 20.0) + 4.0
    widths = [40.0 + 0.6 * font_px * len(str(n)) for n in names] or [0.0]
    if not horizontal:
        return max(widths) + 10.0, row * len(names) + 10.0
    if max_width is None or sum(widths) + 10.0 <= max_width:
        return sum(widths) + 10.0, row + 10.0
    cell = max(widths)
    per_row = max(1, min(len(widths), int((max_width - 10.0) // cell)))
    rows = math.ceil(len(widths) / per_row)
    return per_row * cell + 10.0, rows * row + (rows - 1) * row_gap + 10.0


def _placed_legend_extent(
    fig: go.Figure, position: str, names: list[str], font_px: float, *, horizontal: bool
) -> tuple[float, float]:
    """`_legend_extent` for a legend going to ``position``, wrapped where
    Plotly wraps it: at the plot's width while the legend's anchor is over the
    plot (every top and bottom spot, and the sides inside), and at half the
    figure's width beside it.

    Beside the plot, the figure — and so the width the legend wraps at — keeps
    growing as later legends and the size key are placed, until the row may
    not wrap at all: the reserve is the unwrapped row's width and the tallest
    wrap at the figure's width now. A figure of no set width is never wrapped.
    """
    if not fig.layout.width:
        return _legend_extent(names, font_px, horizontal=horizontal)
    plot_w, _plot_h, _margin = _plot_px(fig)
    edge, _along, outside = _spot_parts(position)
    if not (outside and edge in ("left", "right")):
        return _legend_extent(names, font_px, horizontal=horizontal, max_width=plot_w)
    row_w, _row_h = _legend_extent(names, font_px, horizontal=horizontal)
    _w, h = _legend_extent(
        names,
        font_px,
        horizontal=horizontal,
        max_width=float(fig.layout.width) / 2.0,
    )
    return row_w, h


def _plot_px(fig: go.Figure) -> tuple[float, float, dict[str, float]]:
    """The plot region's ``(width, height)`` in px, and the margins."""
    m = fig.layout.margin
    margin = {k: float(getattr(m, k) or 0) for k in ("l", "r", "t", "b")}
    width = float(fig.layout.width or 0) - margin["l"] - margin["r"]
    height = float(fig.layout.height or 0) - margin["t"] - margin["b"]
    return max(width, 1.0), max(height, 1.0), margin


def _grow(fig: go.Figure, side: str, px: float) -> None:
    """Add ``px`` of margin on one side, growing the figure by as much, so the
    plot region keeps its size."""
    if not px or not fig.layout.width or not fig.layout.height:
        return
    m = fig.layout.margin
    setattr(m, side, float(getattr(m, side) or 0) + px)
    if side in ("l", "r"):
        fig.layout.width = float(fig.layout.width) + px
    else:
        fig.layout.height = float(fig.layout.height) + px


def _free_top_px(fig: go.Figure, margin: Mapping[str, Any]) -> float:
    """The top margin a legend above the plot may stand in: all of it, less a
    replay's transport band, which an HTML page takes back (`replay_page`)."""
    return float(margin["t"]) - _transport_band(fig.layout)[0]


def _spot_parts(position: str) -> tuple[str, str, bool]:
    """``"top-center-outside"`` → ``("top", "center", outside=True)``.

    The first part is the edge the spot sits on (``top`` / ``bottom`` /
    ``left`` / ``right``), the second where along it (``left`` / ``center`` /
    ``right`` on the top and bottom edges, ``middle`` on the sides).
    """
    spot, _, side = position.rpartition("-")
    if spot in ("left", "right"):
        return spot, "middle", side == "outside"
    edge, _, along = spot.partition("-")
    return edge, along, side == "outside"


def _legend_horizontal(position: str, arrangement: str) -> bool:
    """Whether a legend at ``position`` runs as a row: its arrangement when
    one is set; on *Auto* a row at the middle of the top or bottom edge, and a
    stack elsewhere — down the side on the left and right."""
    if arrangement != "auto":
        return arrangement == "side-by-side"
    return position.rpartition("-")[0] in _ROW_SPOTS


#: Where along a box its anchor sits: Plotly's ``xanchor`` / ``yanchor``.
_ANCHOR_SHARE = {
    "left": 0.0,
    "center": 0.5,
    "right": 1.0,
    "bottom": 0.0,
    "middle": 0.5,
    "top": 1.0,
}


def _boxes_overlap(a: tuple[float, ...], b: tuple[float, ...]) -> bool:
    """Whether two ``(x0, y0, x1, y1)`` px boxes share more than an edge."""
    return (
        a[0] < b[2] - 0.5
        and b[0] < a[2] - 0.5
        and a[1] < b[3] - 0.5
        and b[1] < a[3] - 0.5
    )


class _LegendSlots:
    """What each spot around the plot already holds, so the legends and the
    size key that share one stack instead of overlapping.

    An outside spot stacks away from the plot, beyond whatever the margin on
    that side held before any legend moved (axis ticks, a colour bar, the
    transport controls) — or, above the plot, beyond the default legend while
    it still has entries. An inside spot stacks in toward the plot's middle.
    """

    def __init__(
        self, fig: go.Figure, *, top_start: float = 0.0, inset: float | None = None
    ) -> None:
        _plot_w, _plot_h, margin = _plot_px(fig)
        self.base = dict(margin)
        # Above the plot, legends stand on the content's top, not the edge.
        self.inset = _content_top_inset(fig) if inset is None else inset
        self.top_start = _panel_names_px(fig) + top_start - self.inset
        # How far each spot's boxes reach, stacked end to end ...
        self.used: dict[str, float] = {}
        # ... and how much further clearing other spots' boxes has carried
        # them, which every later box at the spot inherits until the carry
        # alone would push one out of the figure.
        self.carry: dict[str, float] = {}
        # The first legend's height on each outside edge, which a size key on
        # that edge is centred against.
        self.rows: dict[str, Any] = {}
        # Every box placed so far, in px from the plot's bottom-left corner.
        self.boxes: list[Any] = []

    @classmethod
    def of(cls, fig: go.Figure) -> _LegendSlots:
        """The figure's slots, as `apply_legend_layout` left them, or fresh."""
        slots = cast("_LegendSlots | None", getattr(fig, "_sps_legend_slots", None))
        if slots is None:
            slots = cls(fig, top_start=_default_legend_height(fig))
            fig._sps_legend_slots = slots
        return slots

    def place(
        self,
        fig: go.Figure,
        position: str,
        w: float,
        h: float,
        *,
        gap: float,
        pad: float = 0.0,
    ) -> dict[str, Any]:
        """Claim a ``w`` x ``h`` px box at ``position``; return where it goes.

        The answer is a paper point (``x``, ``y``), which side of the box sits
        on it (``xanchor`` / ``yanchor``), and a px offset from that point
        (``dx`` / ``dy``, y up). An outside spot grows the figure on its side
        so the plot region keeps its size.

        ``pad`` is empty space inside the box along its edges (the size key's);
        given, a box first on an outside top or bottom spot is centred on the
        legend already on that edge — it moves toward the plot by up to the gap
        plus that padding — so the two read as one row.
        """
        _plot_w, _plot_h, margin = _plot_px(fig)
        edge, along, outside = _spot_parts(position)
        stack = self.used.get(position, 0.0)
        used = stack + self.carry.get(position, 0.0)
        out = {"dx": 0.0, "dy": 0.0}
        if edge in ("top", "bottom"):
            row = self.rows.get(edge)
            if outside and not used and pad and row is not None:
                used = -min(max((h - row) / 2.0, 0.0), gap + pad)
            elif outside and not used and not pad:
                self.rows.setdefault(edge, h)
            out["x"] = {"left": 0.0, "center": 0.5, "right": 1.0}[along]
            out["xanchor"] = along
            if not outside and along != "center":
                out["dx"] = gap if along == "left" else -gap
            self.used[position] = stack + h + gap
            if edge == "top":
                out["y"] = 1.0
                if outside:
                    out["yanchor"] = "bottom"
                    out["dy"] = self.top_start + gap + used
                    need = self.top_start + gap + used + h
                    _grow(fig, "t", max(0.0, need - _free_top_px(fig, margin)))
                else:
                    out["yanchor"] = "top"
                    out["dy"] = -(gap + used)
            else:
                out["y"] = 0.0
                if outside:
                    out["yanchor"] = "top"
                    out["dy"] = -(self.base["b"] + gap + used)
                    need = self.base["b"] + gap + used + h
                    _grow(fig, "b", max(0.0, need - margin["b"]))
                else:
                    out["yanchor"] = "bottom"
                    out["dy"] = gap + used
            return self._clear(fig, position, out, w, h, gap=gap)
        # The left and right sides: a legend runs down the side, centred.
        out["y"], out["yanchor"] = 0.5, "middle"
        self.used[position] = stack + w + gap
        side = "l" if edge == "left" else "r"
        out["x"] = 0.0 if edge == "left" else 1.0
        if outside:
            out["xanchor"] = "right" if edge == "left" else "left"
            reach = self.base[side] + gap + used
            out["dx"] = -reach if edge == "left" else reach
            _grow(fig, side, max(0.0, reach + w - margin[side]))
        else:
            out["xanchor"] = edge
            out["dx"] = gap + used if edge == "left" else -(gap + used)
        return self._clear(fig, position, out, w, h, gap=gap)

    def claim(
        self,
        fig: go.Figure,
        position: str,
        out: dict[str, Any],
        size: tuple[float, float],
        *,
        gap: float,
    ) -> dict[str, Any]:
        """Record a ``size`` (w, h) px box its owner put at ``out`` itself,
        outside the spot's stack: moved clear of the boxes placed before it
        like any other, so the boxes placed after it clear it in turn, but
        neither taking the spot's carry nor adding to it."""
        carry = self.carry.pop(position, None)
        out = self._clear(fig, position, out, *size, gap=gap)
        self.carry.pop(position, None)
        if carry is not None:
            self.carry[position] = carry
        return out

    @staticmethod
    def _off_figure(fig: go.Figure, x0: float, y0: float, w: float, h: float) -> bool:
        """Whether a box at (``x0``, ``y0``) px from the plot's corner reaches
        past the figure's edge."""
        plot_w, plot_h, m = _plot_px(fig)
        return (
            x0 < -m["l"] - 0.5
            or y0 < -m["b"] - 0.5
            or x0 + w > plot_w + m["r"] + 0.5
            or y0 + h > plot_h + m["t"] + 0.5
        )

    def _clear(
        self,
        fig: go.Figure,
        position: str,
        out: dict[str, Any],
        w: float,
        h: float,
        *,
        gap: float,
    ) -> dict[str, Any]:
        """Move a box just placed at ``position`` clear of the boxes placed
        before it, at other spots too: away from the plot from an outside spot,
        toward its middle from an inside one. Each spot stacks its own boxes,
        so two spots on one edge (or round one corner) meet only when a box is
        wide or tall for the plot; then the later one makes room, carrying the
        rest of its spot's stack with it, and an outside one grows the figure
        as far as it moved. An inside box that its own move would carry out of
        the figure stays where its spot put it; one that its spot's carry alone
        puts out of the figure goes back to its place in the stack, and the
        spot gives the carry up."""
        plot_w, plot_h, _margin = _plot_px(fig)
        x0 = out["x"] * plot_w + out["dx"] - _ANCHOR_SHARE[out["xanchor"]] * w
        y0 = out["y"] * plot_h + out["dy"] - _ANCHOR_SHARE[out["yanchor"]] * h
        edge, _along, outside = _spot_parts(position)
        away = {"top": (0, 1), "bottom": (0, -1), "left": (-1, 0), "right": (1, 0)}
        sx, sy = away[edge] if outside else tuple(-v for v in away[edge])
        carry = self.carry.get(position, 0.0)
        start = (x0, y0)
        moved = 0.0
        for _ in range(len(self.boxes)):
            box = (x0, y0, x0 + w, y0 + h)
            hit = next((b for b in self.boxes if _boxes_overlap(box, b)), None)
            if hit is None:
                break
            if sx:
                step = (hit[2] + gap - x0) if sx > 0 else (x0 + w - (hit[0] - gap))
            else:
                step = (hit[3] + gap - y0) if sy > 0 else (y0 + h - (hit[1] - gap))
            x0, y0, moved = x0 + sx * step, y0 + sy * step, moved + step
        if (moved or carry) and not outside and self._off_figure(fig, x0, y0, w, h):
            # Overlapping a neighbour beats being clipped: undo the box's own
            # move, and the spot's carry too when that alone puts it out.
            back = carry if self._off_figure(fig, *start, w, h) else 0.0
            x0, y0 = start[0] - sx * back, start[1] - sy * back
            moved = -back
        self.boxes.append((x0, y0, x0 + w, y0 + h))
        self.carry[position] = carry + moved
        if not moved:
            return out
        out = {**out, "dx": out["dx"] + sx * moved, "dy": out["dy"] + sy * moved}
        if outside:
            margin = _plot_px(fig)[2]
            if edge == "top":
                need = y0 + h - plot_h - _free_top_px(fig, margin)
                _grow(fig, "t", max(0.0, need))
            elif edge == "bottom":
                _grow(fig, "b", max(0.0, -y0 - margin["b"]))
            elif edge == "left":
                _grow(fig, "l", max(0.0, -x0 - margin["l"]))
            else:
                _grow(fig, "r", max(0.0, x0 + w - plot_w - margin["r"]))
        return out


def _default_legend_traces(fig: go.Figure) -> list[Any]:
    """The traces still listed in the figure's default legend."""
    return [
        t
        for t in fig.data
        if t.legend in (None, "legend") and t.showlegend is not False and t.name
    ]


def _default_legend_entries(fig: go.Figure) -> list[Any]:
    """The names still listed in the figure's default legend, after its title."""
    names = [trace.name for trace in _default_legend_traces(fig)]
    title = fig.layout.legend.title.text
    return [title, *names] if title and names else names


#: What Plotly puts between the rows of a legend whose entries are groups of
#: their own, as the default legend's readings are (its ``tracegroupgap``).
_LEGEND_GROUP_GAP_PX = 10.0


def _default_legend_height(fig: go.Figure) -> float:
    """The default legend's height above the plot (0 once it is empty), so a
    legend moved above the plot sits beyond it rather than over it. A row too
    long for the plot's width wraps, and is counted as the rows it takes."""
    names = _default_legend_entries(fig)
    if not names:
        return 0.0
    legend_font = fig.layout.legend.font.size if fig.layout.legend.font else None
    font_px = float(legend_font or (fig.layout.font and fig.layout.font.size) or 12)
    plot_w, _plot_h, _margin = _plot_px(fig)
    height = _legend_extent(
        names,
        font_px,
        horizontal=True,
        max_width=plot_w,
        row_gap=_LEGEND_GROUP_GAP_PX,
    )[1]
    if any(t.legendgrouptitle.text for t in _default_legend_traces(fig)):
        # A group's title stands over its entries, in Plotly's larger size.
        height += max(1.1 * font_px * 1.3, 16.0) + 4.0
    return height


#: The ``name`` of a split comparison's panel titles ("A · …" / "B · …").
_PANEL_NAME = "panel_name"


def _panel_names_px(fig: go.Figure) -> float:
    """The height of the row of panel names on the plot's top edge — a split
    comparison's — or 0. Anything placed above the plot stands beyond it."""
    sizes = [
        float(a.font.size or 16)
        for a in fig.layout.annotations
        if a.name == _PANEL_NAME and float(a.y or 0) >= 1.0
    ]
    return max(sizes) * 1.3 + _LEGEND_GAP_PX if sizes else 0.0


def _content_top_inset(fig: go.Figure) -> float:
    """How far, in px, the topmost thing drawn sits below the plot's top edge.

    The plot region reaches past the text (the screen, or a margin of padding
    round the text), so a legend placed on the plot's edge would float well
    above the text. Legends above the plot sit on this line instead: the top of
    the highest word box, label, fixation or saccade — a marker's or a label's
    top, not its centre, or a legend's background would wash out the top of the
    highest fixation. 0 for a figure of several panels, without a fixed y range, or
    whose content reaches the edge.
    """
    if getattr(fig, "_grid_ref", None) is not None or _panel_names_px(fig):
        return 0.0
    y_range = fig.layout.yaxis.range
    if not y_range or y_range[0] == y_range[1]:
        return 0.0
    r0, r1 = float(y_range[0]), float(y_range[1])
    _plot_w, plot_h, _margin = _plot_px(fig)
    top = None
    for ys, above_px in _drawn_tops(fig):
        paper = (ys - r0) / (r1 - r0) + above_px / plot_h
        paper = paper[paper.notna()]
        if not paper.empty:
            highest = float(paper.max())
            top = highest if top is None else max(top, highest)
    # Limits that leave everything below the plot give no line to sit on.
    if top is None or top < 0:
        return 0.0
    return float((1.0 - min(1.0, top)) * plot_h)


def _drawn_tops(
    fig: go.Figure,
) -> Generator[tuple[pd.Series, pd.Series | float], None, None]:
    """Each trace's and data-anchored shape's y values on the main y axis, with
    how far (px) each reaches above its y: half a marker, or half a label."""
    for trace in fig.data:
        if getattr(trace, "yaxis", None) not in (None, "y"):
            continue
        y = getattr(trace, "y", None)
        if y is None:
            continue
        ys = pd.to_numeric(pd.Series(list(y)), errors="coerce")
        yield ys, _trace_reach_above(trace, ys)
    for shape in fig.layout.shapes or ():
        if shape.yref not in (None, "y") or str(shape.name or "").endswith("frame"):
            continue
        yield pd.to_numeric(pd.Series([shape.y0, shape.y1]), errors="coerce"), 0.0


def _trace_reach_above(trace: go.Scatter, ys: pd.Series) -> pd.Series:
    """How far (px) each of a trace's points reaches above its y: half its
    marker, and at least half its label's font."""
    mode = str(getattr(trace, "mode", "") or "")
    above = pd.Series(0.0, index=ys.index)
    if "markers" in mode and trace.marker is not None:
        size = trace.marker.size
        if size is not None:
            sizes = pd.to_numeric(
                pd.Series(
                    list(size)
                    if isinstance(size, (list, tuple)) or hasattr(size, "tolist")
                    else [size] * len(ys)
                ),
                errors="coerce",
            ).fillna(0.0)
            if len(sizes) == len(ys):
                sizes.index = ys.index
                above = above.combine(sizes / 2.0, max)
    if "text" in mode and trace.textfont is not None:
        font = trace.textfont.size
        if isinstance(font, (int, float)):
            above = above.clip(lower=float(font) / 2.0)
    return above


def apply_legend_layout(
    fig: go.Figure,
    layout: Mapping[str, Any] | None,
    *,
    comparing: bool = False,
    show_colors: bool = True,
    show_highlight: bool = True,
) -> go.Figure:
    """Move each legend kind the user placed into a Plotly legend of its own.

    Kinds still on "auto" stay in the figure's default ``legend``, except the
    saccade types, which always have their own; the size key
    is placed by :func:`_add_duration_size_key`, not here. Legends sharing a
    spot stack one beyond the other, and an outside spot grows the figure on
    its side by what it holds.
    """
    if not show_colors:
        # Fixation colors → Show off: the entries stay on the figure's traces
        # (their markers still draw), only their legend lines go.
        for trace in fig.data:
            if _trace_legend_kind(trace, comparing=comparing) == "colors":
                trace.showlegend = False
    # One text colour for every legend, the default one included (the
    # template's own is a grey-blue).
    fig.update_layout(legend_font_color=_legend_text_color(fig))
    specs = _drawn_legend_specs(layout)
    moved = {
        kind
        for kind in ("compare", "saccades", "colors")
        if legend_is_moved(specs[kind])
    }
    names = _moved_legend_names(fig, moved, comparing=comparing)
    # The legend's title heads the readings, wherever they are listed.
    title = fig.layout.legend.title.text if names.get("compare") else None
    if title:
        names["compare"].insert(0, title)
        fig.layout.legend.title.text = None
    inset, default_h = _settle_default_legend(fig)
    slots = _LegendSlots(fig, top_start=default_h, inset=inset)
    fig._sps_legend_slots = slots
    _place_highlight_key(fig, specs["highlight"], slots, show=show_highlight)
    base_font = float((fig.layout.font and fig.layout.font.size) or 12)
    for kind in ("compare", "saccades", "colors"):
        if kind not in moved or not names[kind]:
            continue
        cfg = _moved_legend_config(
            fig, kind, specs[kind], names[kind], slots=slots, base_font=base_font
        )
        if title and kind == "compare":
            cfg["title"] = {
                "text": title,
                "font": {"size": specs[kind]["size"] or base_font},
            }
        fig.update_layout({_LEGEND_IDS[kind]: cfg})
    return fig


def _drawn_legend_specs(layout: Mapping[str, Any] | None) -> dict[str, Any]:
    """`normalize_legend_layout`, with the saccade types a row at their "auto"
    spot unless an arrangement is set.

    The types share one group, which Plotly stacks as a column in the default
    legend: far taller than the strip kept above the plot, so the plot would
    shrink under text sized in pixels. A legend of their own lists them as one
    row after their title, whatever else the default legend names."""
    specs = normalize_legend_layout(layout)
    saccades = specs["saccades"]
    if saccades["position"] == "auto" and saccades["arrangement"] == "auto":
        saccades["arrangement"] = "side-by-side"
    return specs


def _moved_legend_names(
    fig: go.Figure, moved: set[str], *, comparing: bool
) -> dict[str, Any]:
    """Point each trace of a ``moved`` legend kind at that kind's own legend, and
    return the entries (group titles and trace names) each kind lists."""
    names: dict[str, Any] = {kind: [] for kind in moved}
    titled: set[Any] = set()
    for trace in fig.data:
        kind = _trace_legend_kind(trace, comparing=comparing)
        if kind not in moved:
            continue
        trace.legend = _LEGEND_IDS[kind]
        if trace.showlegend is False:
            continue
        title = trace.legendgrouptitle.text if trace.legendgrouptitle else None
        if title and trace.legendgroup not in titled:
            titled.add(trace.legendgroup)
            names[kind].append(title)
        if trace.name:
            names[kind].append(trace.name)
    return names


def _settle_default_legend(fig: go.Figure) -> tuple[float, float]:
    """Lower the default legend onto the top of the content and size the top
    band for it; return ``(inset, default legend height)``."""
    # The legends above the plot stand on the top of what is drawn — the text, the
    # boxes, the fixations — rather than on the plot's edge, which can sit well above
    # it. The default legend is lowered onto that line, and its strip above the plot
    # (exactly that reserve on the single-trial figures, the readings overlay and the
    # Compare overlay; a title is added later, in a band of its own) fits the part that
    # extends above the plot, including wrapped rows. On the side-by-side and stacked
    # layouts it holds the panels' names and, above them, the default legend while it
    # has entries.
    _plot_w, plot_h, margin = _plot_px(fig)
    inset = _content_top_inset(fig)
    default_h = _default_legend_height(fig)
    if default_h and inset and fig.layout.legend.yanchor == "bottom":
        fig.layout.legend.y = 1.0 + (_LEGEND_GAP_PX - inset) / plot_h
    if (
        margin["t"] in (_LEGEND_RESERVE_PX, _OVERLAY_TOP_PX)
        and getattr(fig, "_grid_ref", None) is None
    ):
        needed = max(0.0, default_h + _LEGEND_GAP_PX - inset) if default_h else 0.0
        _grow(fig, "t", needed - margin["t"])
        if default_h:
            fig.layout.legend.y = 1.0 + (_LEGEND_GAP_PX - inset) / plot_h
    names_px = _panel_names_px(fig)
    if names_px:
        _grow(fig, "t", names_px + default_h - margin["t"])
    return inset, default_h


def _moved_legend_config(
    fig: go.Figure,
    kind: str,
    spec: Mapping[str, Any],
    names: list[str],
    *,
    slots: _LegendSlots,
    base_font: float,
) -> dict[str, Any]:
    """Place one moved legend at its spot among ``slots`` and return its Plotly
    legend settings."""
    position = _LEGEND_AUTO_POSITION if spec["position"] == "auto" else spec["position"]
    horizontal = _legend_horizontal(position, spec["arrangement"])
    font_px = float(spec["size"] or base_font)
    w, h = _placed_legend_extent(fig, position, names, font_px, horizontal=horizontal)
    at = slots.place(fig, position, w, h, gap=_LEGEND_GAP_PX)
    plot_w, plot_h, _margin = _plot_px(fig)
    cfg: dict[str, Any] = {
        "orientation": "h" if horizontal else "v",
        "bgcolor": _legend_panel(
            _legend_text_color(fig), fig.layout.paper_bgcolor, 0.75
        ),
        "xanchor": at["xanchor"],
        "yanchor": at["yanchor"],
        "x": at["x"] + at["dx"] / plot_w,
        "y": at["y"] + at["dy"] / plot_h,
    }
    if horizontal:
        # A grouped legend gives each group a column of its own, so the
        # saccade types would still stack; "normal" runs them as one row.
        cfg["traceorder"] = "normal"
        # Plotly's larger group title would make the row taller than measured.
        for trace in fig.data:
            if trace.legend == _LEGEND_IDS[kind] and trace.legendgrouptitle.text:
                trace.legendgrouptitle.font.size = font_px
    font: dict[str, Any] = {"color": _legend_text_color(fig)}
    cfg["font"] = font
    if spec["size"]:
        font["size"] = font_px
    return cfg


def _size_key_layout(layout: Mapping[str, Any] | None) -> dict[str, Any]:
    """The size key's resolved spot, arrangement and label size."""
    spec = normalize_legend_layout(layout)["size_key"]
    position = spec["position"]
    position = _SIZE_KEY_AUTO_POSITION if position == "auto" else position
    if spec["arrangement"] == "auto":
        # A row — except down the side of the plot.
        stacked = _spot_parts(position)[0] in ("left", "right")
    else:
        stacked = spec["arrangement"] == "stacked"
    return {"position": position, "stacked": stacked, "size": spec["size"]}


def _add_duration_size_key(
    fig: go.Figure,
    size_range: tuple[int, int],
    scale: str,
    duration_range: tuple[float, float],
    *,
    font_family: str | None = None,
    legend_layout: Mapping[str, Any] | None = None,
) -> None:
    """Draw the fixed duration scale's key: reference circles labelled in ms.

    Pixel-sized shapes anchored to a corner of the plot (paper coordinates), so
    each circle is exactly the diameter a fixation of that duration gets — at
    any canvas size and through every export path, since they are layout
    shapes rather than a trace. ``legend_layout``'s ``size_key`` entry picks the
    spot (inside bottom-right by default), a row or a column, and the labels'
    size; the circles themselves never scale, since their size *is* the key.
    An outside spot grows the figure so the plot region keeps its size, and a
    spot a moved legend already holds stacks the key beyond it.
    Nothing is drawn for the relative scale: its sizes mean something only
    inside one figure."""
    if scale == "relative":
        return
    placement = _size_key_layout(legend_layout)
    refs = _duration_key_references(duration_range)
    sizes = [
        float(v)
        for v in compute_marker_sizes(
            pd.Series([d for d, _ in refs]), size_range, scale, duration_range
        )
    ]
    label_font = float(placement["size"] or 10)
    label_px = 1.6 * label_font
    biggest = max(sizes)
    pad = _SIZE_KEY_PAD_PX
    n = len(refs)
    # The key's own box, in px, origin bottom-left and y up: where each circle's
    # centre and each label sit inside it.
    if placement["stacked"]:
        row = max(biggest, label_px) + 6.0
        label_w = 0.6 * label_font * max(len(label) for _, label in refs)
        w = pad + biggest + 6.0 + label_w + pad
        h = 2 * pad + n * row
        centres = [(pad + biggest / 2, h - pad - (i + 0.5) * row) for i in range(n)]
        labels = [(pad + biggest + 6.0, cy, "left") for _, cy in centres]
    else:
        slot = max(biggest, 3.0 * label_font) + 8.0
        w = 2 * pad + n * slot
        h = pad + label_px + biggest + pad
        cy = pad + label_px + biggest / 2.0
        centres = [(pad + (i + 0.5) * slot, cy) for i in range(n)]
        labels = [(cx, pad + label_px / 2.0, "center") for cx, _ in centres]
    # What under the key must stay clear of the content: its lowest label's
    # text, not the box's own padding.
    clear = min(y for _x, y, _align in labels) - label_font / 2.0
    left, bottom, ax, ay = _size_key_anchor(
        fig, placement["position"], w, h, clear=clear
    )
    # Collected and added in one assignment: each `add_shape` re-validates every
    # shape already on the figure — the word boxes and heatmap rects.
    circles = []
    for (_, label), size, (cx, cy), (lx, ly, align) in zip(
        refs, sizes, centres, labels
    ):
        r = size / 2.0
        circles.append(
            dict(
                type="circle",
                xref="paper",
                yref="paper",
                xsizemode="pixel",
                ysizemode="pixel",
                xanchor=ax,
                yanchor=ay,
                x0=left + cx - r,
                x1=left + cx + r,
                y0=bottom + cy - r,
                y1=bottom + cy + r,
                line=dict(color="#555555", width=1),
                fillcolor="rgba(120,120,120,0.35)",
                layer="above",
                # Rides the fixations layer of a separable export.
                name=_shape_layer_tag("fixations"),
            )
        )
        fig.add_annotation(
            x=ax,
            y=ay,
            xref="paper",
            yref="paper",
            xshift=left + lx,
            yshift=bottom + ly,
            text=label,
            showarrow=False,
            xanchor=align,
            yanchor="middle",
            font=dict(
                size=label_font,
                color=_legend_text_color(fig),
                family=font_family or FONT_FAMILY,
            ),
            name=_SIZE_KEY_NAME,
        )
    fig.layout.shapes = (*(fig.layout.shapes or ()), *circles)
    _stack_bottom_right(fig)


def _size_key_anchor(
    fig: go.Figure, position: str, w: float, h: float, *, clear: float = 8.0
) -> tuple[Any, ...]:
    """``(left, bottom, anchor_x, anchor_y)``: where the size key's box goes.

    ``left`` / ``bottom`` are px from the paper anchor to the box's bottom-left
    corner. The spot is claimed through the figure's `_LegendSlots`, so a
    legend already there is stacked past, and an outside spot grows the figure.
    Inside, the key keeps to the plot's edge: its own padding is its gap.

    Above the plot, the key always sits right on the screen's top line: its
    labels' text (``clear`` px above the box's bottom) `_SIZE_KEY_LINE_GAP_PX`
    over it — never lowered onto the text below. A legend already there that
    it would cover lifts it just clear, and a legend placed after it clears it.
    A split comparison has no one screen line, and its panels' names sit on the
    plot's edge: there the key stacks above them like any legend.
    """
    edge, along, outside = _spot_parts(position)
    if edge == "top" and outside and not _panel_names_px(fig):
        bottom = _SIZE_KEY_LINE_GAP_PX - clear
        _plot_w, _plot_h, margin = _plot_px(fig)
        _grow(fig, "t", max(0.0, bottom + h - _free_top_px(fig, margin)))
        # The box claimed is the drawn part, inside the key's empty padding.
        pad = _SIZE_KEY_PAD_PX
        inward = {"left": pad, "center": 0.0, "right": -pad}[along]
        at = _LegendSlots.of(fig).claim(
            fig,
            position,
            {
                "x": {"left": 0.0, "center": 0.5, "right": 1.0}[along],
                "xanchor": along,
                "dx": inward,
                "y": 1.0,
                "yanchor": "bottom",
                "dy": bottom + pad,
            },
            (w - 2 * pad, h - 2 * pad),
            gap=float(_LEGEND_GAP_PX),
        )
        left = at["dx"] - inward - {"left": 0.0, "center": w / 2.0, "right": w}[along]
        return left, at["dy"] - pad, at["x"], 1.0
    gap = 0.0 if not outside else float(_LEGEND_GAP_PX)
    at = _LegendSlots.of(fig).place(fig, position, w, h, gap=gap, pad=_SIZE_KEY_PAD_PX)
    left = at["dx"] - {"left": 0.0, "center": w / 2.0, "right": w}[at["xanchor"]]
    bottom = at["dy"] - {"bottom": 0.0, "middle": h / 2.0, "top": h}[at["yanchor"]]
    return left, bottom, at["x"], at["y"]


#: How far above the screen's top line the key's labels stand.
_SIZE_KEY_LINE_GAP_PX = 3.0
#: The empty space inside the size key's box, round its circles and labels.
_SIZE_KEY_PAD_PX = 8.0


# "Linear reading" mode: draw saccades as upward arcs instead of straight
# connectors. The apex rises by _ARCH_FRAC of the saccade's horizontal span; each
# arc is sampled into _ARCH_SAMPLES points so it stays smooth in the true-scale
# embed. `arch_frac=None` (the default everywhere) keeps the straight connectors.
_ARCH_FRAC = 0.28
_ARCH_SAMPLES = 20


def _arch_control_point(
    x0: float, y0: float, x1: float, y1: float, frac: float
) -> tuple[float, float]:
    """Control point of the quadratic Bézier arch drawn between two fixations.

    Single source of truth for the arch geometry: ``_arch_points`` samples the
    curve it defines and ``_arch_point_and_tangent`` (the arrowheads)
    evaluates the same curve, so the marker can never drift off the drawn line.
    Screen y grows downward, so the control point sits *above* the chord."""
    return (x0 + x1) / 2.0, min(y0, y1) - frac * abs(x1 - x0)


def _arch_points(
    x0: float, y0: float, x1: float, y1: float, frac: float, *, n: int = _ARCH_SAMPLES
) -> tuple[list[Any], list[Any]]:
    """Sample a quadratic Bézier arch from (x0,y0) to (x1,y1), bulging upward.

    Screen y grows downward, so the control point is *above* the chord (smaller
    y). Returns (xs, ys) of length ``n`` including both endpoints. A NaN endpoint
    propagates to NaN samples, which Plotly simply skips."""
    cx, cy = _arch_control_point(x0, y0, x1, y1, frac)
    ts = np.linspace(0.0, 1.0, n)
    xs = ((1 - ts) ** 2) * x0 + 2 * (1 - ts) * ts * cx + (ts**2) * x1
    ys = ((1 - ts) ** 2) * y0 + 2 * (1 - ts) * ts * cy + (ts**2) * y1
    return xs.tolist(), ys.tolist()


def _arch_apex_y(x0: float, y0: float, x1: float, y1: float, frac: float) -> float:
    """Topmost (smallest) ``y`` reached by the drawn arch — its true apex.

    Minimises ``y(t)`` over the SAME quadratic ``_arch_points`` samples and
    ``_arch_point_and_tangent`` evaluates, instead of reading off one sampled
    parameter. Writing the curve as ``y(t) = y0 + 2t(cy - y0) + t^2 * d`` with
    ``d = y0 - 2*cy + y1`` gives the closed-form extremum ``t* = (y0 - cy)/d`` and
    the value ``y0 - (y0 - cy)^2 / d``. The control point is at or above both
    endpoints (``cy <= min(y0, y1)``), so ``d >= 0`` and ``t*`` always lands in
    ``[0, 1]``.

    For a level saccade the peak is at ``t = 0.5``, but as the endpoints diverge
    in ``y`` it slides toward the higher one and rises well above the ``t = 0.5``
    point — so an apex read off ``t = 0.5`` would let a wide, steeply-sloped arc
    clip against the top of the view.
    """
    _, cy = _arch_control_point(x0, y0, x1, y1, frac)
    denom = y0 - 2.0 * cy + y1
    if denom <= 0.0:
        # Degenerate: zero rise and level endpoints — the "arch" is a flat line.
        return min(y0, y1)
    t = (y0 - cy) / denom
    if t <= 0.0:
        return y0
    if t >= 1.0:
        return y1
    return y0 - (y0 - cy) ** 2 / denom


def _extend_segment(
    xs: list[Any],
    ys: list[Any],
    start: tuple[float, float],
    end: tuple[float, float],
    arch_frac: float | None,
) -> None:
    """Append one saccade segment from ``start`` to ``end`` (each an ``(x, y)``
    point; straight, or an arch when ``arch_frac``) to the None-separated
    ``xs``/``ys`` accumulators."""
    x0, y0 = start
    x1, y1 = end
    if arch_frac is None:
        xs.extend([x0, x1, None])
        ys.extend([y0, y1, None])
    else:
        ax, ay = _arch_points(x0, y0, x1, y1, arch_frac)
        xs.extend(ax + [None])
        ys.extend(ay + [None])


def _saccade_segments(
    fix_df: pd.DataFrame,
    x_col: str,
    y_col: str,
    arch_frac: float | None = None,
) -> tuple[list[Any], list[Any]]:
    """Return concatenated x/y arrays separated by None for a single saccade trace.

    ``arch_frac`` draws each segment as an upward arc instead of a straight
    line."""
    if len(fix_df) < 2:
        return [], []
    ordered = in_fixation_order(fix_df)
    return _ordered_saccade_segments(
        ordered[x_col].tolist(), ordered[y_col].tolist(), arch_frac
    )


def _ordered_saccade_segments(
    x_vals: list[Any], y_vals: list[Any], arch_frac: float | None
) -> tuple[list[Any], list[Any]]:
    """One segment per consecutive pair in reading order, in a single trace."""
    xs: list[Any] = []
    ys: list[Any] = []
    for i in range(len(x_vals) - 1):
        _extend_segment(
            xs,
            ys,
            (x_vals[i], y_vals[i]),
            (x_vals[i + 1], y_vals[i + 1]),
            arch_frac,
        )
    return xs, ys


def _saccade_segments_by_class(
    fix_df: pd.DataFrame,
    x_col: str,
    y_col: str,
    classes: pd.Series,
    arch_frac: float | None = None,
) -> dict[str, Any]:
    """Group saccade segments by reading class → ``{class: (xs, ys)}``.

    Each segment (fixation i → i+1) takes the class of its *departing* fixation
    (``classes[i]``), so it matches ``measures.classify_saccades``. Segments with
    no class (``None``/NaN — the last fixation, or an unclassifiable one) fall
    into ``"other"`` so they still draw. Each class's arrays are None-separated,
    ready for one Scatter trace per class. ``arch_frac`` arcs each segment."""
    if len(fix_df) < 2:
        return {}
    ordered = in_fixation_order(fix_df)
    cls = classes.reindex(ordered.index).tolist()
    x_vals = ordered[x_col].tolist()
    y_vals = ordered[y_col].tolist()
    out: dict[str, Any] = {}
    for i in range(len(ordered) - 1):
        c = cls[i]
        if pd.isna(c):
            c = "other"
        xs, ys = out.setdefault(c, ([], []))
        _extend_segment(
            xs,
            ys,
            (x_vals[i], y_vals[i]),
            (x_vals[i + 1], y_vals[i + 1]),
            arch_frac,
        )
    return out


#: The column a snapped copy of the fixations carries its line in, so "color
#: by line" reads the line a fixation is drawn on rather than guessing it again
#: from a y the snap may have put on the edge between two lines.
_SNAP_LINE_COLUMN = "_snap_line"


def _snap_fixations_to_lines(
    fixations: pd.DataFrame,
    words: pd.DataFrame,
    y_field: str,
    position: float = DEFAULT_SNAP_POSITION,
) -> pd.DataFrame:
    """A copy of ``fixations`` with each fixation moved up or down onto its
    text line, keeping its own x.

    A fixation's line is its word's: the data's own ``word_id`` when the
    fixations carry one, else the box it lands in (`assign_fixations_to_words`).
    A fixation on no word takes the line nearest its y, as
    `measures.assign_fixation_lines` picks it. Lines are the word boxes
    clustered by height (`measures.cluster_word_lines`), each spanning the mean
    top to the mean bottom of its boxes. ``position`` places the fixation on
    that span, in line heights from its middle: 0 centers it, −0.5 is the top
    edge (the default), +0.5 the bottom edge.

    Render-only: the heatmaps, the axis ranges and every measure keep the
    recorded positions. A fixation with no line to go to (boxes with no
    geometry) keeps its recorded y. The line rides in ``_SNAP_LINE_COLUMN``.
    """
    out = fixations.copy()
    if out.empty or words is None or words.empty:
        return out
    from ..analysis.measures import (
        assign_fixations_to_words,
        cluster_word_lines,
        word_box_bounds,
    )

    _, top, _, bottom = word_box_bounds(words)
    word_lines = cluster_word_lines(words)
    spans = (
        pd.DataFrame(
            {"line": word_lines.to_numpy(), "top": top, "bottom": bottom},
            index=words.index,
        )
        .dropna()
        .groupby("line")[["top", "bottom"]]
        .mean()
    )
    if spans.empty:
        return out
    spans.index = spans.index.astype(float)
    line = pd.Series(np.nan, index=out.index, dtype=float)
    if "word_id" in words.columns:
        # Boxes with no id are no target: a NaN key would match every fixation
        # on no word.
        known = words["word_id"].notna()
        line_of_word = dict(
            zip(
                _word_id_keys(words.loc[known, "word_id"]),
                word_lines[known].astype(float),
            )
        )
        if "word_id" in out.columns and out["word_id"].notna().any():
            word = out["word_id"]
        else:
            word = assign_fixations_to_words(out, words)["word_id"]
        on_word = word.notna()
        line[on_word] = _word_id_keys(word[on_word]).map(line_of_word)
    middles = (spans["top"] + spans["bottom"]) / 2.0
    y = pd.to_numeric(out[y_field], errors="coerce").to_numpy(dtype=float)
    free = line.isna().to_numpy() & np.isfinite(y)
    if free.any():
        gaps = np.abs(y[free, None] - middles.to_numpy(dtype=float)[None, :])
        line[free] = spans.index.to_numpy()[gaps.argmin(axis=1)]
    snapped = line.map(middles) + float(position) * line.map(
        spans["bottom"] - spans["top"]
    )
    out[y_field] = snapped.where(snapped.notna(), out[y_field])
    out[_SNAP_LINE_COLUMN] = line.where(snapped.notna())
    return out


# Saccades shorter than this fraction of the fixation-extent diagonal get no
# direction arrow — their heading is sub-pixel noise (refixations on one word).
_ARROW_MIN_LEN_FRAC = 0.005

# Bézier parameter at which a mid-saccade arrowhead sits on an arched saccade.
_ARROW_ARCH_T = 0.5


class _ArrowHeads(NamedTuple):
    """Direction arrowheads: each tip's point, its heading in Plotly's
    ``marker.angle`` degrees, and the px it stands back from the point along
    that heading (``None``: every tip is on its point)."""

    x: list[Any]
    y: list[Any]
    angle: list[Any]
    standoff: list[float] | None = None


class _EndArrows(NamedTuple):
    """How arrowheads at the saccades' ends meet the fixation markers:
    ``radii``, the px radius of the marker each saccade lands on, by the index
    of the fixation it leaves; the arrowheads' ``length`` in px; and the
    figure's ``scale``, in px per data unit."""

    radii: dict[Any, float]
    length: float
    scale: float = 1.0

    def reach(self, index: object) -> float:
        """How far back from its end, in data units, the arrowhead of the
        saccade leaving fixation ``index`` stretches."""
        return (self.radii.get(index, 0.0) + self.length) / self.scale


def _arch_point_and_tangent(
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    frac: float,
    *,
    t: float = _ARROW_ARCH_T,
) -> tuple[float, float, float, float]:
    """Point on the drawn arch at Bézier parameter ``t``, plus the curve's tangent.

    Evaluates the very curve ``_arch_points`` samples (same
    ``_arch_control_point``), so an arrowhead placed here lands exactly on the
    rendered line. Returns ``(x, y, dx, dy)`` where ``(dx, dy)`` is the
    (unnormalized) tangent B'(t).

    Note the quadratic's identity at ``t=0.5``: B'(0.5) == P1 - P0, i.e. the
    tangent at the parameter midpoint is parallel to the chord regardless of the
    control point. So arcing a saccade moves the arrowhead *up onto* the curve
    without rotating it — which is exactly right, the curve really is
    chord-parallel there."""
    cx, cy = _arch_control_point(x0, y0, x1, y1, frac)
    u = 1.0 - t
    px = u * u * x0 + 2 * u * t * cx + t * t * x1
    py = u * u * y0 + 2 * u * t * cy + t * t * y1
    tx = 2 * u * (cx - x0) + 2 * t * (x1 - cx)
    ty = 2 * u * (cy - y0) + 2 * t * (y1 - cy)
    return px, py, tx, ty


def _arch_end_heading(
    ends: tuple[float, float, float, float], frac: float, reach: float
) -> tuple[float, float]:
    """The heading of an arrowhead at an arch's end: along the chord of the
    arch's last ``reach`` data units, which it covers. The tangent at the end
    point would lift the arrowhead off a short, strongly curved arch."""
    x1, y1 = ends[2:]
    xs, ys = _arch_points(*ends, frac)
    back = [(x1 - x, y1 - y) for x, y in zip(xs, ys, strict=True)]
    second_half = back[len(back) // 2 : -1]
    return next(
        (d for d in reversed(second_half) if np.hypot(*d) >= reach), second_half[0]
    )


def _arrow_tip(
    ends: tuple[float, float, float, float],
    arch_frac: float | None,
    reach: float | None,
) -> tuple[float, float, float]:
    """One arrowhead's ``(x, y, angle)`` on the saccade from ``ends[:2]`` to
    ``ends[2:]`` as it is drawn: at its middle, or with a ``reach``
    (`_EndArrows.reach`) at its end."""
    x0, y0, x1, y1 = ends
    dx, dy = x1 - x0, y1 - y0
    if reach is not None:
        x, y = x1, y1
        if arch_frac is not None:
            dx, dy = _arch_end_heading(ends, arch_frac, reach)
    elif arch_frac is None:
        x, y = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    else:
        x, y, dx, dy = _arch_point_and_tangent(x0, y0, x1, y1, arch_frac)
    # marker.angle is clockwise from up; screen-up is decreasing data y
    # (the y-axis is drawn reversed), so negate the heading's dy.
    return x, y, float(np.degrees(np.arctan2(dx, -dy)))


def _landing_radii(
    fixations: pd.DataFrame,
    shown: pd.DataFrame,
    sizes: np.ndarray,
    outline: float,
) -> dict[Any, float]:
    """The px radius of the marker each saccade between ``fixations`` lands
    on, by the index of the fixation it leaves. ``sizes`` are the ``shown``
    fixations' marker diameters and ``outline`` their line's width, half of
    which lies outside the marker; a saccade landing on a fixation that isn't
    shown has 0."""
    reach = (np.asarray(sizes, dtype=float) + outline) / 2.0
    radii = dict(zip(shown.index, reach.tolist(), strict=True))
    return {
        leaves: radii.get(lands, 0.0)
        for leaves, lands in itertools.pairwise(in_fixation_order(fixations).index)
    }


def _saccade_arrow_rows(
    fix_df: pd.DataFrame,
    x_col: str,
    y_col: str,
    arch_frac: float | None = None,
    at_end: _EndArrows | None = None,
) -> tuple[_ArrowHeads, list[int]]:
    """The saccades' arrowheads plus each one's saccade index.

    They sit at the saccades' middles or, with ``at_end``, at their ends,
    touching the fixation markers. Arrowheads are dropped
    for micro/degenerate saccades, so the arrays are shorter than the saccade
    count and the position alone doesn't say which saccade an arrow belongs to —
    ``segment_index[j]`` is the index of the departing fixation, which is what
    lets the animated replay reveal each arrow with its own saccade.
    """
    if len(fix_df) < 2:
        return _ArrowHeads([], [], []), []
    ordered = in_fixation_order(fix_df)
    xv = pd.to_numeric(ordered[x_col], errors="coerce").to_numpy()
    yv = pd.to_numeric(ordered[y_col], errors="coerce").to_numpy()
    # Suppress arrowheads on micro-saccades: a sub-pixel refixation has a
    # well-defined midpoint but its direction is just noise, so a full-size
    # arrow would point a random way. Threshold scales with the data extent so
    # it's dataset-agnostic.
    finite = np.isfinite(xv) & np.isfinite(yv)
    if finite.any():
        x_ext = float(np.nanmax(xv[finite]) - np.nanmin(xv[finite]))
        y_ext = float(np.nanmax(yv[finite]) - np.nanmin(yv[finite]))
        min_len = np.hypot(x_ext, y_ext) * _ARROW_MIN_LEN_FRAC
    else:
        min_len = 0.0
    tip_x: list[Any] = []
    tip_y: list[Any] = []
    angles: list[Any] = []
    seg_index: list[int] = []
    for i in range(len(ordered) - 1):
        x0, y0, x1, y1 = xv[i], yv[i], xv[i + 1], yv[i + 1]
        if not np.isfinite((x0, y0, x1, y1)).all():
            continue
        seg_len = float(np.hypot(x1 - x0, y1 - y0))
        if seg_len == 0.0 or seg_len < min_len:
            continue
        reach = None if at_end is None else at_end.reach(ordered.index[i])
        x, y, angle = _arrow_tip((x0, y0, x1, y1), arch_frac, reach)
        tip_x.append(x)
        tip_y.append(y)
        angles.append(angle)
        seg_index.append(i)
    standoff = None
    if at_end is not None:
        standoff = [at_end.radii.get(ordered.index[i], 0.0) for i in seg_index]
    return _ArrowHeads(tip_x, tip_y, angles, standoff), seg_index


def _saccade_arrow_markers(
    fix_df: pd.DataFrame,
    x_col: str,
    y_col: str,
    arch_frac: float | None = None,
) -> tuple[list[Any], list[Any], list[Any]]:
    """Arrowhead position + rotation for each saccade, for a marker trace.

    Returns (mid_x, mid_y, angle_deg) with one entry per consecutive-fixation
    segment: a marker at the segment midpoint, rotated to point along the gaze
    direction. Angles follow Plotly's ``marker.angle`` convention (degrees
    clockwise from "up") and account for the reversed y-axis — data y grows
    downward on screen — so they read correctly on the plot.

    ``arch_frac`` must be the same value the segment builders got: in Arc
    mode the marker moves to the *arch's* midpoint and takes the arc's
    tangent there, instead of floating below the curve at the straight chord's
    midpoint. ``None`` (the default everywhere) keeps the straight-chord
    placement.
    """
    heads, _ = _saccade_arrow_rows(fix_df, x_col, y_col, arch_frac)
    return heads.x, heads.y, heads.angle


_RGB_FUNCTION = re.compile(
    r"rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*(?:,[^)]*)?\)"
)


def replay_saccade_opacity(settings: FigureSettings) -> float:
    """The replay's saccade line and arrowhead opacity: the figure's, dimmed
    by ``fade_opacity`` while earlier fixations fade, since one line trace
    takes one opacity. Every surface that sets the replay's saccade opacity
    reads it here, so a later stamp never undoes the fade."""
    fade = settings.fade_fixations and settings.show_fixations
    return settings.saccade_opacity * (settings.fade_opacity if fade else 1.0)


def _faded_and_full(color: str, alpha: float) -> tuple[str, str] | None:
    """A fixation number's colour at ``alpha`` and at full strength, for a
    replay that fades earlier fixations; ``None`` for a colour that takes no
    alpha (a CSS name), whose numbers then stay as they are."""
    try:
        return color_with_alpha(color, alpha), color_with_alpha(color, 1.0)
    except ValueError:
        return None


def color_with_alpha(color: str, alpha: float) -> str:
    """``color`` as ``rgba(r,g,b,alpha)`` — a fill drawn at its own opacity.

    Takes ``#rrggbb``, ``#rgb`` or ``rgb(…)`` / ``rgba(…)`` (whose own alpha is
    replaced). Anything else raises ``ValueError`` naming it, rather than
    quietly drawing some other colour.
    """
    channels = _rgb_channels(color)
    if channels is None:
        raise ValueError(
            f"{color!r} is not a color a fill can take: use #rrggbb, #rgb or "
            "rgb(r, g, b)."
        )
    r, g, b = channels
    return f"rgba({r},{g},{b},{alpha})"


def _rgb_channels(color: object) -> tuple[int, int, int] | None:
    """A ``#rrggbb``, ``#rgb`` or ``rgb(…)`` / ``rgba(…)`` color's red, green
    and blue, ``None`` for any other."""
    text = str(color).strip()
    match = re.fullmatch(r"#([0-9A-Fa-f]{3}|[0-9A-Fa-f]{6})", text)
    if match:
        digits = match.group(1)
        if len(digits) == 3:
            digits = "".join(c * 2 for c in digits)
        r, g, b = (int(digits[i : i + 2], 16) for i in (0, 2, 4))
        return r, g, b
    match = _RGB_FUNCTION.fullmatch(text)
    if match and all(int(v) <= 255 for v in match.groups()):
        r, g, b = map(int, match.groups())
        return r, g, b
    return None


def build_word_boxes(
    words: pd.DataFrame,
    color: str = WORD_BOX_COLOR,
    fill_color: str = WORD_BOX_FILL_COLOR,
    fill_opacity: float = WORD_BOX_FILL_OPACITY,
    line_opacity: float = WORD_BOX_LINE_OPACITY,
) -> list[Any]:
    """Rectangles for the word interest areas.

    Drawn from ``measures.word_box_rectangles`` — the experiment's own rectangles —
    so what's on screen is exactly what ``assign_fixations_to_words`` assigns
    against. On a tiling corpus each outline therefore runs on across the space
    after its word, and the word *label* is centred in it.
    ``color`` is the outline, drawn at ``line_opacity`` (0 = no outline); the
    fill is ``fill_color`` at ``fill_opacity`` (0 = no fill). Each is its own
    alpha, so one never fades the other. A fully opaque outline keeps ``color``
    as given, so any colour Plotly accepts still works there.
    """
    from ..analysis.measures import word_box_rectangles

    fill = color_with_alpha(fill_color, fill_opacity)
    if line_opacity < 1:
        color = color_with_alpha(color, line_opacity)
    shapes = []
    bounds, _ = word_box_rectangles(words)
    for x0, y0, x1, y1 in zip(*bounds, strict=True):
        shapes.append(
            dict(
                type="rect",
                x0=x0,
                y0=y0,
                x1=x1,
                y1=y1,
                line=dict(color=color, width=1),
                fillcolor=fill,
                # Tag the layer so split_scanpath_layers can separate the
                # word boxes from the (visually similar) heatmap rects.
                name=_shape_layer_tag("word_boxes"),
            )
        )
    return shapes


# Bold-frame overlay for critical-span words; rendered on top of regular word
# boxes only when the trial was shown with a preview question (Hunting condition).
_CRITICAL_FRAME_COLOR = "#000000"  # black — high-contrast frame, readable over heatmaps
_CRITICAL_FRAME_WIDTH = 2
_CRITICAL_TEXT_COLOR = (
    HIGHLIGHTED_TEXT_COLOR  # dark pink — used when highlight_style="Mark text"
)


def build_critical_span_overlay(
    words: pd.DataFrame,
    column: str = "is_in_aspan",
    color: str = _CRITICAL_FRAME_COLOR,
) -> list[Any]:
    """Return outline shapes for the highlighted span (``column``, default the
    OneStop answer span ``is_in_aspan``), outlined in ``color``.

    Each visual line that contains highlighted words gets its own outline
    rectangle, going from the *first* to the *last* highlighted word on that
    line (not the whole line). Returns [] when the column is missing or no
    words match.
    """
    if not column or column not in words.columns:
        return []
    mask = display_mask(words[column])
    if not mask.any():
        return []
    from ..analysis.measures import cluster_word_lines, word_box_bounds

    # The visual lines are those colour-by-line draws, clustered over the
    # whole text: `line_idx` is often a constant in IA exports.
    span = words[mask].copy()
    span["_line_id"] = cluster_word_lines(words)[mask]

    span_x0, _, span_x1, _ = word_box_bounds(span)
    span["_box_x0"], span["_box_x1"] = span_x0, span_x1

    shapes = []
    for _, group in span.groupby("_line_id"):
        x0 = float(group["_box_x0"].min())
        x1 = float(group["_box_x1"].max())
        y0 = float(group["y"].min())
        y1 = float((group["y"] + group["height"]).max())
        shapes.append(
            dict(
                type="rect",
                x0=x0,
                y0=y0,
                x1=x1,
                y1=y1,
                line=dict(color=color, width=_CRITICAL_FRAME_WIDTH),
                fillcolor="rgba(0,0,0,0)",
                layer="above",
                # The critical-span outline rides the word-boxes layer.
                name=_shape_layer_tag("word_boxes"),
            )
        )
    return shapes


#: The column `_span_borders` hands `build_critical_span_overlay` its mask in.
_SPAN_MASK = "_highlighted"


def highlighted_words(
    words: pd.DataFrame, column: str | None, tags: Collection[str] | str | None = None
) -> pd.Series | None:
    """Which of ``words`` a true/false ``column`` marks, or, for the
    annotations' tags column, which have one of ``tags`` (or any tag);
    ``None`` without the column."""
    if not column or column not in words.columns:
        return None
    if column == TAGS_COLUMN:
        return tagged_rows(words, tags)
    return display_mask(words[column])


def _span_borders(
    fig: go.Figure,
    words: pd.DataFrame,
    settings: FigureSettings,
    *,
    xref: str = "x",
    yref: str = "y",
) -> list[dict[str, Any]]:
    """Outline the displayed stimulus and add its legend entry once."""
    mask = highlighted_words(words, settings.highlight_column, settings.highlight_tags)
    if settings.highlight_style != "Mark border" or mask is None:
        return []
    shapes = build_critical_span_overlay(
        words.assign(**{_SPAN_MASK: mask}),
        _SPAN_MASK,
        color=settings.highlight_border_color,
    )
    if shapes:
        _add_highlight_key(fig, settings, settings.highlight_border_color, swatch="▢")
    return [dict(shape, xref=xref, yref=yref) for shape in shapes]


def _selected_word_mask(words: pd.DataFrame, settings: FigureSettings) -> np.ndarray:
    """Which of ``words`` are picked by hand (``selected_words``)."""
    wanted = set(settings.selected_words or ())
    if not wanted or words.empty:
        return np.zeros(len(words), dtype=bool)
    return np.array([name in wanted for name in names_of_words(words)])


def _with_redacted_picks(
    settings: FigureSettings, readable: pd.DataFrame, redacted: pd.DataFrame
) -> FigureSettings:
    """``settings`` with the picked words named as the ``redacted`` table names
    them: a text Word ID, which can spell its word, is gone from it."""
    if not settings.selected_words:
        return settings
    renamed = dict(zip(names_of_words(readable), names_of_words(redacted), strict=True))
    picked = [renamed[name] for name in settings.selected_words if name in renamed]
    return replace(settings, selected_words=picked)


def _selected_word_shapes(
    words: pd.DataFrame, settings: FigureSettings
) -> list[dict[str, Any]]:
    """The marks on the words picked by hand, one per box: a tint and an
    outline (*Shade box*), an outline, or a line under the word. *Mark text*
    is drawn by the labels (`_word_label_traces`), and by an outline while the
    figure draws no readable words."""
    style, color = settings.selected_word_style, settings.selected_word_color
    drawn_by_text = (
        settings.show_text and not settings.redact_text and "text" in words.columns
    )
    if style == "Mark text" and drawn_by_text:
        return []
    picked = _selected_word_mask(words, settings)
    if not picked.any():
        return []
    from ..analysis.measures import word_box_rectangles

    common = dict(layer="above", name=_shape_layer_tag("word_boxes"))
    shapes: list[dict[str, Any]] = []
    for x0, y0, x1, y1 in zip(*word_box_rectangles(words[picked])[0], strict=True):
        if style == "Underline":
            line = dict(color=color, width=3)
            shapes.append(
                dict(type="line", x0=x0, y0=y1, x1=x1, y1=y1, line=line, **common)
            )
            continue
        box = dict(type="rect", x0=x0, y0=y0, x1=x1, y1=y1, **common)
        fill = color_with_alpha(color, 0.22 if style == "Shade box" else 0)
        shapes.append(
            dict(box, fillcolor=fill, line=dict(color=_SELECTION_EDGE, width=5))
        )
        shapes.append(
            dict(box, fillcolor=_TRANSPARENT, line=dict(color=color, width=2.5))
        )
    return shapes


# --- Separable-layer export -------------------------------------------------
# The scanpath figure is a single flattened image, but publication workflows want
# to restyle each layer in Illustrator / Inkscape. `split_scanpath_layers` returns
# one figure per layer, each a copy of the full figure with only that layer's
# elements kept and everything else removed — so the layouts (axis ranges, size,
# equal-aspect scaleanchor) stay byte-identical and the exported files register
# perfectly when stacked. Every element is tagged with its layer: shapes carry a
# `_LAYER_SHAPE_TAG`-prefixed `name`, traces are classified by their (stable) name,
# and the single `layout.image` is the stimulus.
_LAYER_SHAPE_TAG = "__sps_layer:"
# Stacking order (bottom → top) for the exported layers: the stimulus, then the
# samples, then the scanpath, the order make_scanpath_figure and the comparison
# add their traces in. The word boxes and the frame are layout shapes, so this is
# only their place in the exported stack.
SCANPATH_LAYER_ORDER = (
    "stimulus_image",
    "heatmap",
    "word_boxes",
    "labels",
    "raw_gaze",
    "saccades",
    "fixations",
    "frame",
)
_TRANSPARENT = "rgba(0,0,0,0)"


def _shape_layer_tag(layer: str) -> str:
    """The `name` marker stamped on a shape so its layer survives into the figure."""
    return f"{_LAYER_SHAPE_TAG}{layer}"


def _shape_layer(shape: object) -> str | None:
    """Layer of a tagged shape, or None for an untagged one."""
    name = cast("str | None", getattr(shape, "name", None)) or ""
    if name.startswith(_LAYER_SHAPE_TAG):
        return name[len(_LAYER_SHAPE_TAG) :]
    return None


def _trace_layer(trace: go.Scatter | go.Heatmap) -> str:
    """Read the layer assigned by the builder, including older string tags.

    Only figures saved before layer tags need a lookup by legend text.
    """
    return tagged_trace_layer(trace) or _named_trace_layer(trace.name or "")


def tagged_trace_layer(trace: go.Scatter | go.Heatmap) -> str | None:
    """Layer stamped by a Studio builder, absent on legacy and custom traces."""
    if isinstance(trace.meta, dict):
        layer = trace.meta.get("scanpath_layer")
        if isinstance(layer, str) and layer in SCANPATH_LAYER_ORDER:
            return layer
        if "publication_order" in trace.meta:
            return "fixations"
    if trace.meta == _COLORS_LEGEND_META:
        return "fixations"
    meta = trace.meta
    if isinstance(meta, str) and meta in SCANPATH_LAYER_ORDER:
        return meta
    return None


def _named_trace_layer(name: str) -> str:
    """`_trace_layer` by a trace's name alone."""
    low = name.lower()
    if name == "words":
        return "labels"
    if low in {"fixation heatmap", "heatmap colorbar"}:
        return "heatmap"
    if name == "Raw gaze":
        return "raw_gaze"
    if name in ("saccades", "saccade direction", "Fixation sequence") or name in set(
        SACCADE_CLASS_LABELS.values()
    ):
        return "saccades"
    return "fixations"


def split_scanpath_layers(
    fig: go.Figure, *, only: set[str] | None = None
) -> dict[str, go.Figure]:
    """Split a `make_scanpath_figure` result into one figure per visible layer.

    Returns ``{layer_name: figure}`` in bottom-to-top draw order, keeping only the
    layers that actually have elements. Each returned figure is a copy of ``fig``
    with (a) only that layer's traces/shapes/images kept and (b) a transparent
    paper/plot background, so stacking the exported files in a vector editor
    reproduces the combined figure exactly (identical axis ranges + size ⇒ perfect
    registration). ``only`` limits which layer figures are copied, as when
    retrying one failed layer from a bundle."""
    # Which layers are present, and each trace's layer (computed once).
    trace_layers = [_trace_layer(tr) for tr in fig.data]
    shape_layers = [_shape_layer(sh) for sh in (fig.layout.shapes or ())]
    present = set(trace_layers) | {s for s in shape_layers if s}
    if fig.layout.images:
        present.add("stimulus_image")

    if only is not None:
        present.intersection_update(only)
    out: dict[str, go.Figure] = {}
    for layer in SCANPATH_LAYER_ORDER:
        if layer not in present:
            continue
        g = copy.deepcopy(fig)
        g.data = tuple(tr for tr, tl in zip(g.data, trace_layers) if tl == layer)
        g.layout.shapes = tuple(
            sh for sh, sl in zip(g.layout.shapes or (), shape_layers) if sl == layer
        )
        g.layout.images = fig.layout.images if layer == "stimulus_image" else ()
        # The duration size key's ms labels belong with its circles, which ride
        # the fixations layer; every other annotation (title text, the
        # Illustration stamp) stays on each layer.
        if layer != "fixations":
            g.layout.annotations = tuple(
                a for a in (g.layout.annotations or ()) if a.name != _SIZE_KEY_NAME
            )
        # Transparent background so the layers overlay cleanly when re-stacked.
        g.update_layout(paper_bgcolor=_TRANSPARENT, plot_bgcolor=_TRANSPARENT)
        out[layer] = g
    return out


_HOVER_MEASURE_LABELS: dict[str, str] = {
    "total_fixation_duration_ms": "TFD",
    "first_fixation_duration_ms": "FFD",
    "first_pass_gaze_duration_ms": "FPRT",
    "regression_path_duration_ms": "RPD",
    "n_fixations": "Fixations",
}

#: `FigureSettings.column_labels` for the build in progress. The three
#: builders set it (`_labelled_columns`) and the helpers that write a column's
#: name into the figure read it (`_column_title`, `_hover_label`), so the dozen
#: helpers in between keep their signatures. Empty outside a build.
_COLUMN_LABELS: ContextVar[Mapping[str, str] | None] = ContextVar(
    "scanpath_column_labels", default=None
)


@contextmanager
def _labelled_columns(labels: Mapping[str, str] | None) -> Generator[None]:
    """Make ``labels`` the column names one figure build writes."""
    token = _COLUMN_LABELS.set(dict(labels or {}))
    try:
        yield
    finally:
        _COLUMN_LABELS.reset(token)


def _column_name(column: str) -> str:
    """A column's name in a legend entry: the dataset's own, else the
    column's own."""
    labels = _COLUMN_LABELS.get() or dict[str, str]()
    return labels.get(column, str(column))


#: Axis titles for the recorded fields whose names don't say what they measure
#: or in what unit: the title for a generic name, and what a dataset's own name
#: is followed by. A recorded timestamp is on the dataset's own clock, unlike
#: the fixation charts' seconds since the trial's first fixation onset.
_RECORDED_AXIS_TITLES = {
    "timestamp_ms": ("Recorded time (ms)", "recorded time, ms"),
    "pupil_area": ("Pupil area (tracker units)", "pupil area, tracker units"),
    "pupil_diameter": (
        "Pupil diameter (tracker units)",
        "pupil diameter, tracker units",
    ),
}


def _chart_axis_title(field: str, table: str | None = None) -> str:
    label = _column_title(field, table)
    if field in chart_axes.POSITION_FIELDS:
        direction = "Horizontal" if field == "x" else "Vertical"
        return (
            f"{direction} screen position (px)"
            if label.lower() == field
            else f"{label} ({direction.lower()} position, px)"
        )
    if field in _RECORDED_AXIS_TITLES:
        title, measure = _RECORDED_AXIS_TITLES[field]
        generic = {field, humanize_column(field).lower()}
        return title if label.lower() in generic else f"{label} ({measure})"
    return label


def _trace_has_points(trace: go.Scatter) -> bool:
    if trace.x is None or trace.y is None:
        return False
    x, y = (pd.to_numeric(np.asarray(v), errors="coerce") for v in (trace.x, trace.y))
    return bool((np.isfinite(x) & np.isfinite(y)).any())


def _chart_axis_reversed(settings: FigureSettings, coordinate: str, field: str) -> bool:
    """Whether a chart axis runs high to low: screen Y does by default, and
    the figure's *reverse* switch for that axis flips whichever way it runs."""
    usual = coordinate == "y" and field == "y"
    flipped = settings.reverse_x_axis if coordinate == "x" else settings.reverse_y_axis
    return usual != flipped


def _chart_axis_range(
    traces: Iterable[object], coordinate: str, *, reverse: bool
) -> tuple[float, float] | None:
    """One numeric extent shared by the chart and each separately saved layer."""
    bounds = []
    for trace in traces:
        values = getattr(trace, coordinate, None)
        if values is None:
            continue
        array = pd.to_numeric(np.asarray(values), errors="coerce")
        finite = array[np.isfinite(array)]
        if len(finite):
            bounds.extend((float(finite.min()), float(finite.max())))
    if not bounds:
        return None
    low, high = min(bounds), max(bounds)
    pad = (high - low) * 0.06 if high > low else max(abs(low) * 0.01, 0.5)
    limits = (low - pad, high + pad)
    return limits[::-1] if reverse else limits


def _column_title(column: str, table: str | None = None) -> str:
    """A column's name in a figure's titles: the dataset's own, else
    the column humanized."""
    if column == chart_axes.ELAPSED:
        return chart_axes.ELAPSED_LABEL
    return _table_label(column, table) or humanize_column(column)


def _table_label(field: str, table: str | None) -> str | None:
    """``field``'s label in ``table`` when the build names it: the
    ``"<table>:<field>"`` entry first — a word table and a fixation table can
    call one canonical column differently (``word_id``) — then the plain one."""
    labels = _COLUMN_LABELS.get() or dict[str, str]()
    if table is not None and f"{table}:{field}" in labels:
        return labels[f"{table}:{field}"]
    return labels.get(field)


def _hover_label(field: str, table: str | None = None) -> str:
    """Readable label for an arbitrary hover column.

    The dataset's own name when the build has one, as ``table``
    names it; else a short label for the app's own columns, else the column
    humanized without its unit (the row writes the unit after the value)."""
    own = _table_label(field, table)
    if own is not None:
        return own
    aliases = {
        "text": "Word",
        "word_id": "Word #",
        WORD_KEY: "Word ID",
        "line_idx": "Line #",
        "order_in_trial": "Fixation #",
        "duration_ms": "Duration",
        "timestamp_ms": "Timestamp",
        chart_axes.ELAPSED: chart_axes.ELAPSED_LABEL,
    }
    return aliases.get(
        field,
        _HOVER_MEASURE_LABELS.get(field, humanize_column(field, unit=False)),
    )


def plotly_literal(value: str) -> str:
    """``value`` as Plotly text that draws its own characters.

    Plotly reads a text or hover string as its pseudo-HTML, so a stimulus
    token ``<b>bold</b>`` would draw bold and ``x<br>y`` would break the line.
    Escaping ``&``, ``<`` and ``>`` — the entities Plotly decodes back — keeps
    the dataset's characters on screen, and ``%{`` is written ``&#37;{`` so a
    name placed in a hover template is not read as a template field. Applied
    once, to data values and user text only, at the figure boundary: the
    tables, exports and the app's own markup (a hover's ``<br>``) are left as
    they are."""
    return html.escape(value, quote=False).replace("%{", "&#37;{")


def _plotly_literal_values(series: pd.Series) -> pd.Series:
    """A hover column with its strings made literal (:func:`plotly_literal`);
    numbers, missing values and anything else pass through untouched."""
    if pd.api.types.is_numeric_dtype(series) or pd.api.types.is_bool_dtype(series):
        return series
    return series.map(
        lambda value: plotly_literal(value) if isinstance(value, str) else value,
        na_action="ignore",
    )


def _fixation_order_labels(ordered: pd.DataFrame) -> list[str]:
    """The fixation-number labels of a replay trail, one per row of ``ordered``.

    The trial's own ``order_in_trial``, as the static figure, the comparison
    and every hover show it — so a later screen of a multipart trial, a
    fixation window or a *Hide* keeps its gaps (501, 502 …) instead of
    renumbering what is left 1..n. A row without an index gets no label, as
    on the static figure. Only a frame with no usable index at all (no column,
    or nothing numeric in it) falls back to the ordinal 1..n."""
    n = len(ordered)
    if "order_in_trial" in ordered.columns:
        values = pd.to_numeric(ordered["order_in_trial"], errors="coerce")
        if values.notna().any():
            return [
                ""
                if pd.isna(value)
                else str(int(value))
                if float(value).is_integer()
                else f"{value:g}"
                for value in values.tolist()
            ]
    return [str(j + 1) for j in range(n)]


#: The fields the fixation hover's lead line can write, in its order:
#: "Fixation 41 · 336 ms · on “Droppings!” (word 27)". Any other chosen
#: field follows as a ``Label: value`` row.
FIXATION_HEAD_FIELDS = ("order_in_trial", "duration_ms", "word_id")


def _hover_number(value: str | float) -> str:
    """A hover number without a trailing ``.0`` (``27.0`` → ``27``)."""
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return str(value)
    return f"{number:.0f}" if float(number).is_integer() else f"{number:g}"


def _fixation_hover_head(
    frame: pd.DataFrame, head: Sequence[str], words: pd.DataFrame | None
) -> pd.Series:
    """The fixation hover's lead line, one string per row.

    Name the assigned word by its text when the trial has unique word
    IDs. The recorded assignment can differ from the box at this position."""
    word_text, word_name = _hover_word_labels(head, words)
    columns = {field: frame[field].tolist() for field in head}
    outside = _hover_outside_text(frame, head, words)
    lines = []
    for i in range(len(frame)):
        parts = []
        if "order_in_trial" in columns:
            value = columns["order_in_trial"][i]
            if pd.notna(value):
                parts.append(f"Fixation {_hover_number(value)}")
        if "duration_ms" in columns:
            value = columns["duration_ms"][i]
            if pd.notna(value):
                parts.append(f"{_hover_number(value)} ms")
        if "word_id" in columns:
            parts.append(
                _hover_word_part(
                    columns["word_id"][i], word_text, word_name, outside=outside[i]
                )
            )
        lines.append(" · ".join(parts))
    return pd.Series(lines, index=frame.index, dtype=object)


def _hover_word_labels(
    head: Sequence[str], words: pd.DataFrame | None
) -> tuple[dict[float, str], dict[float, str]]:
    """Each word id's text and its own (textual) Word ID, for the hover's lead
    line: both empty unless the hover names the word and the word table's ids
    are unique."""
    word_text: dict[float, str] = {}
    word_name: dict[float, str] = {}
    if (
        "word_id" in head
        and words is not None
        and not words.empty
        and "word_id" in words.columns
    ):
        ids = pd.to_numeric(words["word_id"], errors="coerce")
        if ids.notna().all() and ids.is_unique:
            if "text" in words.columns:
                word_text = dict(zip(ids.astype(float), words["text"].astype(str)))
            if WORD_KEY in words.columns:
                word_name = {
                    word: str(key)
                    for word, key in zip(ids.astype(float), words[WORD_KEY])
                    if pd.notna(key)
                }
    return word_text, word_name


def _hover_outside_text(
    frame: pd.DataFrame, head: Sequence[str], words: pd.DataFrame | None
) -> list[bool]:
    """Per row, whether a fixation lies outside every word box."""
    # A fixation with no word id is "outside the text" only when it is outside
    # every word box: the data's own assignment can be blank inside one.
    outside = [False] * len(frame)
    if (
        "word_id" in head
        and words is not None
        and not words.empty
        and {"x", "y"} <= set(frame.columns)
    ):
        from ..analysis.measures import fixation_in_text_mask

        outside = (~fixation_in_text_mask(frame, words)).tolist()
    return outside


def _hover_word_part(
    raw: str | float,
    word_text: dict[float, str],
    word_name: dict[float, str],
    *,
    outside: bool,
) -> str:
    """Name the assigned word or distinguish a blank ID from an outside point."""
    value = pd.to_numeric(raw, errors="coerce")
    if pd.isna(value):
        return "outside the text" if outside else "no word assigned"
    text = word_text.get(float(value))
    name = word_name.get(float(value))
    word = plotly_literal(name) if name is not None else f"word {_hover_number(value)}"
    return (
        f"assigned to “{plotly_literal(text)}” ({word})"
        if text
        else f"assigned to {word}"
    )


def _hover_cell(value: object) -> object:
    """One hover value as shown: a missing one is "—" (Plotly would print
    ``null``), a fraction is cut to four significant digits."""
    if value is None:
        return "—"
    try:
        if pd.isna(value):
            return "—"
    except (TypeError, ValueError):
        return value
    if isinstance(value, (float, np.floating)):
        return f"{value:.0f}" if float(value).is_integer() else f"{value:.4g}"
    return value


def _hover_cells(series: pd.Series) -> pd.Series:
    """:func:`_hover_cell` over a hover column."""
    return series.astype(object).map(_hover_cell)


def _hover_payload(
    frame: pd.DataFrame,
    fields: Sequence[str],
    *,
    line_display: pd.Series | None = None,
    table: str | None = None,
    fixation: bool = False,
    words: pd.DataFrame | None = None,
) -> tuple[np.ndarray | None, str]:
    """Plotly customdata + template for a user-selected field list;
    ``table`` says whose names label the rows.

    ``fixation=True`` writes the fixation number, duration and word as one
    plain lead line, the word by its text from ``words``; any other
    chosen field follows as a ``Label: value`` row."""
    valid = [
        field
        for field in fields
        if field in frame.columns or (field == "line_idx" and line_display is not None)
    ]
    if not valid:
        return None, "<extra></extra>"
    values: list[pd.Series] = []
    rows: list[str] = []
    if fixation:
        head = [field for field in FIXATION_HEAD_FIELDS if field in valid]
        if head:
            values.append(_fixation_hover_head(frame, head, words))
            rows.append("%{customdata[0]}")
            valid = [field for field in valid if field not in head]
    for idx, field in enumerate(valid, start=len(values)):
        if (
            field == "word_id"
            and WORD_KEY not in valid
            and WORD_KEY in frame.columns
            and frame[WORD_KEY].notna().any()
        ):
            # Text Word IDs: the id the data spells, not the number the app
            # gave it to order and match the words by.
            field = WORD_KEY
        series = (
            line_display
            if field == "line_idx" and line_display is not None
            else frame[field]
        )
        if fixation and field == "timestamp_ms":
            series = chart_axes.recorded_onsets(frame)
        values.append(_hover_cells(_plotly_literal_values(series)))
        suffix = " ms" if field.endswith("_ms") else ""
        label = _hover_label(field, "fixations" if fixation else table)
        rows.append(f"{plotly_literal(label)}: %{{customdata[{idx}]}}{suffix}")
    customdata = pd.concat(values, axis=1).to_numpy(dtype=object)
    return customdata, "<br>".join(rows) + "<extra></extra>"


#: The highlight key's annotation, so it is drawn once a figure.
_HIGHLIGHT_KEY_NAME = "highlight_key"
#: Where the highlight key sits on *Auto*, and how far in from the corner.
_HIGHLIGHT_KEY_AUTO_POSITION = "bottom-left-inside"
_HIGHLIGHT_KEY_INSET_PX = 6


def _add_highlight_key(
    fig: go.Figure, settings: FigureSettings, color: str, *, swatch: str = "■"
) -> None:
    """Name the highlighted words on the figure itself: a swatch in
    the highlight's colour and "Highlighted: is_in_aspan (answer span)", in
    the plot's bottom-left corner. Drawn once however many panels mark words."""
    if any(a.name == _HIGHLIGHT_KEY_NAME for a in fig.layout.annotations or ()):
        return
    from ..dataio.column_names import HIGHLIGHT_NOTES

    column = str(settings.highlight_column)
    note = HIGHLIGHT_NOTES.get(column)
    name = ANNOTATED_WORDS.get(column) or _column_name(column)
    if column == TAGS_COLUMN and (tags := chosen_tags(settings.highlight_tags)):
        note = plotly_literal(", ".join(tags))
    text = (
        f'<span style="color:{color}">{swatch}</span> Highlighted: '
        f"{plotly_literal(name)}" + (f" ({note})" if note else "")
    )
    fig.add_annotation(
        x=0,
        y=0,
        xref="paper",
        yref="paper",
        xanchor="left",
        yanchor="bottom",
        xshift=_HIGHLIGHT_KEY_INSET_PX,
        yshift=_HIGHLIGHT_KEY_INSET_PX,
        text=text,
        showarrow=False,
        align="left",
        font=dict(size=12, color=_legend_text_color(fig)),
        bgcolor=_legend_panel(_legend_text_color(fig), fig.layout.paper_bgcolor, 0.75),
        name=_HIGHLIGHT_KEY_NAME,
    )


def _place_highlight_key(
    fig: go.Figure, spec: Mapping[str, Any], slots: _LegendSlots, *, show: bool
) -> None:
    """The text-highlight note's Legends row: hide it, or move and size it.

    On *Auto* it stays where `_add_highlight_key` drew it, the plot's
    bottom-left corner, and claims that corner's slot, so a legend or size key
    moved there stacks above it. It is one line, so its arrangement does not
    apply."""
    notes = [a for a in fig.layout.annotations or () if a.name == _HIGHLIGHT_KEY_NAME]
    if not notes:
        return
    if not show:
        fig.layout.annotations = [
            a for a in fig.layout.annotations if a.name != _HIGHLIGHT_KEY_NAME
        ]
        return
    note = notes[0]
    if spec["size"]:
        note.font.size = float(spec["size"])
    font_px = float(note.font.size or 12)
    plain = re.sub(r"<[^>]+>", "", str(note.text or ""))
    w = 0.6 * font_px * len(plain) + 12.0
    h = font_px * 1.4 + 8.0
    if spec["position"] == "auto":
        at = slots.place(
            fig, _HIGHLIGHT_KEY_AUTO_POSITION, w, h, gap=_HIGHLIGHT_KEY_INSET_PX
        )
    else:
        at = slots.place(fig, spec["position"], w, h, gap=_LEGEND_GAP_PX)
    note.update(
        x=at["x"],
        y=at["y"],
        xanchor=at["xanchor"],
        yanchor=at["yanchor"],
        xshift=at["dx"],
        yshift=at["dy"],
    )


#: A redaction block's height, in ems of the label font: about a letter's
#: ascender-to-baseline, so a block covers where the word was drawn without
#: touching the line above or below.
_REDACTION_BLOCK_EM = 0.7
#: The blocks' corner radius, as a share of the block's height (capped at half
#: its width, so a one-letter word stays a rounded block).
_REDACTION_CORNER_SHARE = 0.35
#: Points along each rounded corner's quarter circle.
_REDACTION_CORNER_STEPS = 6


def _redaction_traces(
    words: pd.DataFrame,
    centres: tuple[np.ndarray, np.ndarray],
    *,
    block_height: float,
    color: str | Sequence[str],
    underline: np.ndarray | None = None,
) -> list[go.Scatter]:
    """A solid, round-cornered block over each word's letters, where its
    label would be, centred on ``centres`` (x, y).

    As wide as the word's glyph run (`measures.word_glyph_span`) — not its
    interest area, which on a tiling corpus carries the space after it — and
    centred where the label is centred, so the blocks keep the gaps between
    words. One filled trace per colour (a highlighted span is its own), each
    block a closed outline between ``None`` separators. The plot's equal
    aspect keeps the corners' arcs, drawn in data units, circular."""
    from ..analysis.measures import word_glyph_span

    centre_x, centre_y = centres
    _, run = word_glyph_span(words)
    half_w = run / 2.0
    half_h = block_height / 2.0
    colors = (
        np.asarray(color, dtype=object)
        if not isinstance(color, str)
        else np.full(len(words), color, dtype=object)
    )
    ok = np.isfinite(centre_x) & np.isfinite(centre_y) & np.isfinite(run) & (run > 0)
    traces = []
    if underline is not None:
        marked = ok & underline
        left = centre_x[marked] - half_w[marked]
        right = centre_x[marked] + half_w[marked]
        y = centre_y[marked] + half_h * 1.5
        gaps = np.full(len(y), None)
        traces.append(
            go.Scatter(
                x=np.column_stack((left, right, gaps)).ravel(),
                y=np.column_stack((y, y, gaps)).ravel(),
                mode="lines",
                line=dict(color=color, width=1),
                hoverinfo="skip",
                showlegend=False,
                name="words",
                meta={"scanpath_layer": "labels", "scanpath_role": "word"},
            )
        )
    # Each corner's quarter circle, counter-clockwise from the (+x, +y) one;
    # `side_x` / `side_y` say which way each corner's centre sits from the
    # block's middle.
    arc = np.linspace(0.0, np.pi / 2.0, _REDACTION_CORNER_STEPS)
    theta = np.concatenate([quarter * np.pi / 2.0 + arc for quarter in range(4)])
    side_x = np.repeat([1.0, -1.0, -1.0, 1.0], _REDACTION_CORNER_STEPS)
    side_y = np.repeat([1.0, 1.0, -1.0, -1.0], _REDACTION_CORNER_STEPS)
    for fill in pd.unique(colors[ok]):
        pick = ok & (colors == fill)
        w = half_w[pick][:, None]
        radius = np.minimum(
            np.minimum(_REDACTION_CORNER_SHARE * block_height, w), half_h
        )
        xs = centre_x[pick][:, None] + side_x * (w - radius) + radius * np.cos(theta)
        ys = (
            centre_y[pick][:, None]
            + side_y * (half_h - radius)
            + radius * np.sin(theta)
        )
        gap = np.full((pick.sum(), 1), None, dtype=object)
        xs = np.hstack([xs.astype(object), xs[:, :1], gap]).ravel()
        ys = np.hstack([ys.astype(object), ys[:, :1], gap]).ravel()
        traces.append(
            go.Scatter(
                x=xs,
                y=ys,
                mode="lines",
                fill="toself",
                fillcolor=fill,
                line=dict(width=0, color=fill),
                hoverinfo="skip",
                showlegend=False,
                name="words",
                meta={"scanpath_layer": "labels", "scanpath_role": "word"},
            )
        )
    return traces


def _first_strong_rtl(word: object) -> bool | None:
    """Whether a word's first strong character is right to left; ``None`` for
    a word without one (a number, punctuation)."""
    for char in str(word):
        direction = bidirectional(char)
        if direction in ("L", "R", "AL"):
            return direction != "L"
    return None


def _neutral_word_rtl(words: pd.DataFrame, strong: Sequence[bool | None]) -> np.ndarray:
    """The direction a word without a strong character takes from its context.

    Within each reading's visual line, in reading order (Word ID): the
    direction of the strong words on both sides when they agree, else the
    line's own — its first strong word's, or failing that the passage's first
    strong word's, else left to right. A side with no strong word counts as
    the line's direction. Unicode resolves a neutral character between strong
    ones the same way.
    """
    from ..analysis.measures import cluster_word_lines
    from ..dataio.multipart import grouping_columns

    out = np.zeros(len(words), dtype=bool)
    keys = grouping_columns(words)
    groups = (
        words.groupby(keys, sort=False, dropna=False).indices.values()
        if keys
        else [np.arange(len(words))]
    )
    word_ids = (
        pd.to_numeric(words["word_id"], errors="coerce").to_numpy(dtype=float)
        if "word_id" in words
        else np.arange(len(words), dtype=float)
    )
    for positions in groups:
        positions = np.asarray(positions)
        if all(strong[p] is not None for p in positions):
            continue
        positions = positions[np.argsort(word_ids[positions], kind="stable")]
        passage = next((strong[p] for p in positions if strong[p] is not None), False)
        lines = (
            cluster_word_lines(words.iloc[positions]).to_numpy()
            if {"y", "height"} <= set(words.columns)
            else np.zeros(len(positions), dtype=int)
        )
        for line in pd.unique(lines):
            on_line = positions[lines == line]
            known = [strong[p] for p in on_line]
            base = next((d for d in known if d is not None), passage)
            for i, position in enumerate(on_line):
                if known[i] is not None:
                    continue
                before = next((d for d in reversed(known[:i]) if d is not None), base)
                after = next((d for d in known[i + 1 :] if d is not None), base)
                out[position] = before if before == after else base
    return out


def _word_label_rtl(words: pd.DataFrame) -> pd.Series:
    """Whether each word is drawn right to left.

    A word takes the direction of its first strong character (Unicode's
    bidirectional classes). A word with none, such as a number or a
    punctuation mark, takes the dataset's ``right_to_left`` when it records
    one (as ``redact_word_text`` does for the text it masks), else its
    direction among its neighbours on the line and its passage
    (:func:`_neutral_word_rtl`).
    """
    strong = [
        None if direction is None else bool(direction)
        for direction in words["text"].fillna("").map(_first_strong_rtl)
    ]
    if "right_to_left" in words:
        for position, recorded in enumerate(words["right_to_left"]):
            if strong[position] is None and pd.notna(recorded):
                strong[position] = bool(recorded)
    if all(direction is not None for direction in strong):
        return pd.Series(strong, index=words.index, dtype=bool)
    context = _neutral_word_rtl(words, strong)
    return pd.Series(
        [
            context[position] if direction is None else direction
            for position, direction in enumerate(strong)
        ],
        index=words.index,
        dtype=bool,
    )


def _word_label_traces(
    fig: go.Figure,
    words: pd.DataFrame,
    settings: FigureSettings,
    font_px: float,
    px_per_unit: float = 1.0,
) -> list[go.Scatter]:
    """The reading text's traces: each word centred in its box, or where
    it declares it stood (`_word_label_x`, `_word_label_y`), with the word hover,
    at ``font_px`` screen px (``px_per_unit`` screen px per data unit), styled by
    the figure's text, highlight, hover and redaction settings.

    ``redact_text`` draws a solid block over each word's letters instead
    (`_redaction_traces`; the caller has masked the text with
    `redact_word_text`), and the hover rides on invisible markers. A marked
    or underlined span's key goes on ``fig`` itself (`_add_highlight_key`)."""
    if words.empty or "text" not in words.columns:
        return []
    customdata, hover = _word_label_hover(words, settings)
    label_color = settings.text_color
    underline = None
    marked = _marked_words(words, settings)
    if marked is not None and settings.highlight_style == "Underline":
        underline = marked
        _add_highlight_key(fig, settings, settings.text_color, swatch="━")
    elif marked is not None:
        label_color = np.where(
            marked, settings.highlight_text_color, settings.text_color
        ).tolist()
        _add_highlight_key(fig, settings, settings.highlight_text_color)
    if settings.selected_word_style == "Mark text" and not settings.redact_text:
        picked = _selected_word_mask(words, settings)
        if picked.any():
            label_color = np.where(
                picked, settings.selected_word_color, label_color
            ).tolist()
    # The label is centred in its word's box, as the data defines it, or on the
    # middle the word declares (`_word_label_x`: a padded layout's line-start word
    # sits flush left, as it was shown). Never centre it on the glyph run
    # instead: on a tiling corpus (the box carries the following space) that
    # draws every word flush left.
    # Centred text needs no LTR/RTL anchor; the Unicode direction isolates stay —
    # they are about *shaping* mixed Hebrew/Arabic + punctuation, not placement.
    rtl = _word_label_rtl(words)
    label_x = _word_label_x(words)
    # The word drawn as its own characters (not as Plotly markup),
    # escaped before the direction isolates wrap it; the hover's `%{text}`
    # reads this same string, so it shows the word literally too.
    label_text = [
        f"\u2067{plotly_literal(value)}\u2069" if is_rtl else plotly_literal(value)
        for value, is_rtl in zip(
            words["text"].astype(str).map(_keep_punctuation_width), rtl
        )
    ]
    em = font_px / (px_per_unit or 1.0)
    font_family = settings.font_family or FONT_FAMILY
    label_y = _word_label_y(
        words,
        em,
        drop_em=0.0 if settings.redact_text else _label_drop_em(font_family),
    )
    traces = []
    if settings.redact_text:
        traces = _redaction_traces(
            words,
            (label_x, label_y.to_numpy(dtype=float)),
            block_height=_REDACTION_BLOCK_EM * em,
            color=label_color,
            underline=underline,
        )
        # The hover stays on each word's middle, on a marker nobody sees.
        drawn = dict(
            mode="markers",
            marker=dict(size=max(float(font_px), 4.0), opacity=0),
        )
    else:
        drawn = dict(
            mode="text",
            textposition="middle center",
            textfont=dict(
                color=label_color,
                size=font_px,
                family=font_family,
                # The weight each word declares it was drawn in, so a bold
                # stimulus line (OneStop's title) is labelled in bold too.
                weight=word_font_weights(words),
                lineposition=np.where(underline, "under", "none").tolist()
                if underline is not None
                else None,
            ),
        )
    trace = go.Scatter(
        x=label_x,
        y=label_y,
        text=label_text,
        showlegend=False,
        hovertemplate=hover,
        customdata=customdata,
        name="words",
        meta={"scanpath_layer": "labels", "scanpath_role": "word"},
        **drawn,
    )
    return [*traces, trace]


#: A weight given by name, as CSS spells it.
_NAMED_FONT_WEIGHTS = {"normal": 400, "bold": 700}


def word_font_weights(words: pd.DataFrame) -> list[int] | None:
    """Each word's declared font weight (``stimulus_font_weight``), as Plotly's
    ``textfont.weight`` takes it, or ``None`` when no word declares one.

    A number is a CSS weight, held to 1–1000; ``"normal"`` and ``"bold"`` are
    400 and 700. A word with a blank or unreadable value is regular (400):
    Plotly's per-word weights take no blank."""
    if words.empty or "stimulus_font_weight" not in words.columns:
        return None
    raw = words["stimulus_font_weight"]
    text = raw.astype(str).str.strip().str.casefold()
    named = text.map(_NAMED_FONT_WEIGHTS)
    numeric = pd.to_numeric(raw, errors="coerce").clip(1, 1000).round()
    weights = numeric.where(numeric.notna(), named)
    if weights.isna().all():
        return None
    return [int(w) for w in weights.fillna(_NAMED_FONT_WEIGHTS["normal"])]


def _marked_words(words: pd.DataFrame, settings: FigureSettings) -> np.ndarray | None:
    """Which words the text highlight marks in their labels (``highlight_column``
    under the *Mark text* or *Underline* style), ``None`` for none."""
    mask = highlighted_words(words, settings.highlight_column, settings.highlight_tags)
    if mask is None or settings.highlight_style not in ("Mark text", "Underline"):
        return None
    marked = mask.to_numpy(dtype=bool)
    return marked if marked.any() else None


def _word_label_hover(
    words: pd.DataFrame, settings: FigureSettings
) -> tuple[pd.DataFrame | np.ndarray | None, str]:
    """The word labels' ``customdata`` and hover template: the chosen
    ``word_hover_fields``, else the word, its id and line and the one
    ``word_hover_measure``."""
    if "word_id" not in words.columns:
        return None, "Word: %{text}<extra></extra>"
    from ..analysis.measures import cluster_word_lines

    # The source ``line_idx`` is often a constant (OneStop IA exports rarely
    # carry a real per-word line number), so infer the visual line from
    # word-box geometry — same clustering the by-line coloring uses — and
    # show it 1-based.
    line_display = (cluster_word_lines(words) + 1).rename("line")
    if settings.word_hover_fields is not None:
        return _hover_payload(
            words, settings.word_hover_fields, line_display=line_display, table="words"
        )
    # No field list (the API's default, and old deep links): the three
    # fixed identity lines plus the single optional measure.
    keyed = WORD_KEY in words.columns and words[WORD_KEY].notna().any()
    customdata_parts: list[pd.Series] = [
        _plotly_literal_values(words[WORD_KEY if keyed else "word_id"]),
        line_display,
    ]
    word_line = "Word ID: %{customdata[0]}" if keyed else "Word #%{customdata[0]}"
    hover = f"Word: %{{text}}<br>{word_line}<br>Line #%{{customdata[1]}}"
    measure = settings.word_hover_measure
    if measure and measure in words.columns:
        label = _table_label(measure, "words") or _HOVER_MEASURE_LABELS.get(
            measure, measure
        )
        suffix = " ms" if measure.endswith("_ms") else ""
        hover += f"<br>{label}: %{{customdata[2]}}{suffix}"
        customdata_parts.append(_plotly_literal_values(words[measure]))
    return pd.concat(customdata_parts, axis=1), hover + "<extra></extra>"


_IMAGE_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}


def _image_to_data_uri(src: str | None) -> str | None:
    """A ``data:`` URI for an image path, or pass through an existing one.

    Returns None for a missing / unreadable file so the background-image layer
    simply doesn't draw (e.g. an uploaded MultiplEYE dataset has no image path)."""
    if not src:
        return None
    text = str(src)
    if text.startswith("data:"):
        return text
    path = Path(text)
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    mime = _IMAGE_MIME.get(path.suffix.lower(), "image/png")
    return f"data:{mime};base64," + base64.b64encode(raw).decode("ascii")


def png_pixel_size(src: str | None) -> tuple[int, int] | None:
    """(width, height) of a PNG from its header, without Pillow; None otherwise."""
    if not src:
        return None
    try:
        with open(src, "rb") as fh:
            head = fh.read(24)
    except (OSError, ValueError):
        return None
    if len(head) == 24 and head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
        width, height = struct.unpack(">II", head[16:24])
        if width and height:
            return int(width), int(height)
    return None


@overload
def _first_present(
    frame: pd.DataFrame | None, column: str, *, numeric: Literal[True]
) -> float | None: ...
@overload
def _first_present(
    frame: pd.DataFrame | None, column: str, *, numeric: Literal[False]
) -> str | None: ...
def _first_present(
    frame: pd.DataFrame | None, column: str, *, numeric: bool
) -> str | float | None:
    """The first non-null value of ``column`` — a ``str``, or a ``float`` when
    ``numeric`` — or ``None`` when the frame has none."""
    if frame is None or column not in frame.columns:
        return None
    values = frame[column]
    if numeric:
        values = pd.to_numeric(values, errors="coerce")
    values = values.dropna()
    if values.empty:
        return None
    return float(values.iloc[0]) if numeric else str(values.iloc[0])


def stimulus_page_key(reading: Mapping[str, Any]) -> tuple[str, str, str | None]:
    """Identify a single presentation within a dataset, including its screen."""
    screen = reading.get(SCREEN_ID)
    return (
        str(reading.get("participant_id", "")),
        str(reading.get("trial_id", "")),
        None if pd.isna(screen) or screen == "" else str(screen),
    )


def place_stimulus_image(
    page: tuple[str, tuple[float, float], tuple[float, float]],
    settings: Mapping[str, Any],
) -> tuple[str, tuple[float, float], tuple[float, float]]:
    """Apply the same scale and translation to any page owned by this dataset."""
    path, (width, height), (ox, oy) = page
    scale = float(settings.get("stimulus_image_scale", 1.0)) or 1.0
    return (
        path,
        (width * scale, height * scale),
        (
            ox + float(settings.get("stimulus_image_offset_x", 0.0)),
            oy + float(settings.get("stimulus_image_offset_y", 0.0)),
        ),
    )


def stimulus_image_settings(
    settings: Mapping[str, Any],
    canvas_size: tuple[int, int],
    page: tuple[str, tuple[int, int], tuple[float, float]] | None,
) -> dict[str, Any]:
    """Place the requested stimulus page, including an upload and manual offsets."""
    image = None
    size = None
    origin = None
    if settings.get("show_stimulus_image"):
        if upload := settings.get("stimulus_image_upload_uri"):
            page = (str(upload), canvas_size, (0.0, 0.0))
        if page is not None:
            image, size, origin = place_stimulus_image(page, settings)
    return {
        "stimulus_image": image,
        "stimulus_image_size": size,
        "stimulus_image_origin": origin,
        "stimulus_image_opacity": settings.get("stimulus_image_opacity", 1.0),
    }


def reading_stimulus_image(
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    *,
    allow: Callable[[str | None], str | None] | None = None,
) -> tuple[str, tuple[int, int], tuple[float, float]] | None:
    """One reading's own stimulus page: ``(path, size, origin)``, or ``None``.

    The per-trial (per-screen) ``image_path`` lives on the reading's rows, the
    words' first and then the fixations'. The page is offered only when the file
    exists and its pixel size is readable (a PNG). Its origin (``image_x`` /
    ``image_y``, where the centred stimulus sat on the monitor) places it to
    align with the fixations, which carry the same offset; without one it sits
    at ``(0, 0)``.

    ``allow`` vets the path before anything opens it, returning the one to read
    or ``None``: the app passes its rule on what its server may read
    (`tabs._servable_image_path`). The headless surfaces read the caller's own
    disk and pass none. One function for the app and for every builder's
    ``show_stimulus_image``, so the two cannot place a page apart.
    """
    path = _first_present(words, "image_path", numeric=False) or _first_present(
        fixations, "image_path", numeric=False
    )
    if allow is not None:
        path = allow(path)
    size = png_pixel_size(path)
    if path is None or size is None:
        return None
    # Coalesce on presence, not truthiness — 0 is a real origin, and `or`
    # would replace the words' (0, 0) with the fixations' own value.
    origin = tuple(
        next(
            (
                value
                for value in (
                    _first_present(words, column, numeric=True),
                    _first_present(fixations, column, numeric=True),
                )
                if value is not None
            ),
            0.0,
        )
        for column in ("image_x", "image_y")
    )
    return path, size, cast("tuple[float, float]", origin)


def _reading_label(words: pd.DataFrame | None, fixations: pd.DataFrame | None) -> str:
    """``participant='…', trial='…'`` for whichever frame names the reading."""
    for frame in (fixations, words):
        if frame is None or frame.empty:
            continue
        ids = [
            f"{column.removesuffix('_id')}={frame[column].iloc[0]!r}"
            for column in ("participant_id", "trial_id", SCREEN_ID)
            if column in frame.columns and pd.notna(frame[column].iloc[0])
        ]
        if ids:
            return ", ".join(ids)
    return "this reading"


def _found_page(frames: Sequence[pd.DataFrame | None]) -> _PageImage | None:
    """One reading's own page for `_with_stimulus_pages`, or ``None`` with a
    warning that names the reading."""
    found = reading_stimulus_image(*frames)
    if found is None:
        warnings.warn(
            f"show_stimulus_image: {_reading_label(*frames)} has no stimulus "
            "image to draw — its rows name no image_path, or the file it "
            "names is missing or not a PNG. Point image_root= at the folder "
            "(load_scanpath_data, attach_stimulus_images; render "
            "--image-root), or pass the page as stimulus_image=.",
            UserWarning,
            stacklevel=4,
        )
        return None
    path, (width, height), (x0, y0) = found
    return path, (float(width), float(height)), (float(x0), float(y0))


def _with_stimulus_pages(
    settings: FigureSettings,
    page: tuple[pd.DataFrame | None, pd.DataFrame | None],
    page_b: tuple[pd.DataFrame | None, pd.DataFrame | None] | None = None,
    *,
    pages_extra: Sequence[tuple[pd.DataFrame | None, pd.DataFrame | None]] = (),
) -> FigureSettings:
    """``settings`` with ``show_stimulus_image`` resolved: ``page``'s
    reading fills ``stimulus_image*``, ``page_b``'s the split comparison's
    ``stimulus_image*_b`` and each of ``pages_extra`` its panel's entry of
    ``stimulus_images_extra``, each only where the caller left it empty.

    A reading with no page draws none and says so in a ``UserWarning``, the
    way the loaders report what they could not read: a script cannot see a
    missing layer, and a batch over trials should not stop for one."""
    if not settings.show_stimulus_image:
        return settings

    updates: dict[str, Any] = {}
    for suffix, frames in (("", page), ("_b", page_b)):
        if frames is None or getattr(settings, f"stimulus_image{suffix}"):
            continue
        found = _found_page(frames)
        if found is None:
            continue
        path, size, origin = found
        updates[f"stimulus_image{suffix}"] = path
        updates[f"stimulus_image_size{suffix}"] = size
        updates[f"stimulus_image_origin{suffix}"] = origin
    images = _extra_pages(settings, pages_extra)
    if images != tuple(settings.stimulus_images_extra):
        updates["stimulus_images_extra"] = images
    return settings.with_overrides(**updates) if updates else settings


def _extra_pages(
    settings: FigureSettings,
    pages_extra: Sequence[tuple[pd.DataFrame | None, pd.DataFrame | None]],
) -> tuple[_PageImage | None, ...]:
    """``stimulus_images_extra`` with each of ``pages_extra``'s readings'
    own page filled in where the caller left its entry empty."""
    images: list[_PageImage | None] = list(settings.stimulus_images_extra)
    images += [None] * (len(pages_extra) - len(images))
    for position, frames in enumerate(pages_extra):
        given = images[position]
        if given is None or given[0] is None:
            images[position] = _found_page(frames)
    return tuple(images)


def _stimulus_image_spec(
    stimulus_image: str | None,
    stimulus_image_size: tuple[float, float] | None,
    stimulus_image_origin: tuple[float, float] | None,
    stimulus_image_opacity: float = 1.0,
) -> dict[str, Any] | None:
    """The ``layout.image`` dict for the stimulus-page background.

    The rendered page sits at data coordinates ``(origin_x, origin_y)`` →
    ``(+image_w, +image_h)`` UNDER every other layer; the coords are where the
    (centered) stimulus appeared on the monitor, so the image aligns exactly and
    sidesteps CJK/RTL font rendering. ``stimulus_image_origin`` defaults to
    ``(0, 0)``; ``yanchor="top"`` + the reversed y-axis put the image's top-left
    there. ``stimulus_image_opacity`` dims a busy stimulus so the AOIs/scanpath
    read over it (1.0 = opaque). Returns ``None`` when there is nothing to draw
    (no image, no size, or an unreadable path), so callers can just skip it.
    """
    if not (stimulus_image and stimulus_image_size):
        return None
    uri = _image_to_data_uri(stimulus_image)
    if not uri:
        return None
    image_w, image_h = stimulus_image_size
    origin_x, origin_y = stimulus_image_origin or (0.0, 0.0)
    return dict(
        source=uri,
        xref="x",
        yref="y",
        x=origin_x,
        y=origin_y,
        sizex=image_w,
        sizey=image_h,
        sizing="stretch",
        layer="below",
        xanchor="left",
        yanchor="top",
        opacity=float(stimulus_image_opacity),
    )


class _Cell(NamedTuple):
    """A panel's place in a subplot grid, as ``fig.add_trace`` takes it;
    ``None`` / ``None`` on a figure without subplots."""

    row: int | None = None
    col: int | None = None


_FIGURE_CELL = _Cell()


#: A stimulus page as :func:`_add_stimulus_image` takes it: image, size, origin.
_PageImage = tuple[str | None, tuple[float, float] | None, tuple[float, float] | None]
#: One entry of a ``*_extra`` setting (`_extra_entry`).
_Entry = TypeVar("_Entry")


def _stimulus_page(settings: FigureSettings) -> _PageImage:
    """The figure's own stimulus page, A's in a comparison."""
    return (
        settings.stimulus_image,
        settings.stimulus_image_size,
        settings.stimulus_image_origin,
    )


def _add_stimulus_image(
    fig: go.Figure,
    settings: FigureSettings,
    page: _PageImage | None = None,
    cell: _Cell = _FIGURE_CELL,
) -> None:
    """Add a stimulus page under everything, at the figure's page opacity:
    ``page``, by default the figure's own. ``cell`` binds it to one subplot's
    axes (the split comparison figure)."""
    spec = _stimulus_image_spec(
        *(page or _stimulus_page(settings)), settings.stimulus_image_opacity
    )
    if spec is not None:
        fig.add_layout_image(spec, row=cell.row, col=cell.col)


def _visible_saccade_types(classes: Iterable[str] | None) -> set[str] | None:
    """The types a reading draws. None includes every type, and an empty filter hides all."""
    if classes is None:
        return None
    chosen = set(classes)
    return None if chosen.issuperset(SACCADE_CLASS_ORDER) else chosen


def _add_saccade_layer(
    fig: go.Figure, view: _StaticView, settings: FigureSettings
) -> bool:
    """Add the saccade lines (+ optional direction arrowheads) to ``fig``.

    Connects consecutive fixations in time order, where they are drawn
    (``view.drawn``). The reading classes come from the recorded positions —
    a ``saccade_class`` column the pipeline added, else
    ``measures.classify_saccades`` — whenever the colour mode or the class
    filter (:func:`_visible_saccade_types`) needs them. "By type" and
    "Forward / regression" draw a sub-trace per class
    (:func:`_add_class_saccades`); otherwise one trace in ``saccade_color``.
    The filter drops the hidden classes' segments before the two-way fold, so
    "show only regressions" means the same thing in every colour mode, and
    the arrowheads honour it too. They take ``saccade_color`` in every mode:
    they encode direction, the line colour encodes type. With
    ``saccade_render_mode="Arc"`` each saccade is an upward arch. Drawn
    before the fixation markers so the dots sit on top.

    With ``saccade_source="Recorded"`` and fixations that carry recorded
    saccades, each line runs from a recorded saccade's own start to its end
    instead (`_recorded_saccade_ends`), in the class of the fixation it
    leaves; fixations without the columns keep the derived lines.

    Returns ``True`` when legend entries were added, so the caller reserves
    margin for the legend.
    """
    if not (view.spatial and settings.show_saccades and len(view.fixations) > 1):
        return False
    # The classes and the arrowheads look fixations up by index, which a table
    # joined from several can repeat.
    view = replace(
        view,
        fixations=view.fixations.reset_index(drop=True),
        drawn=view.drawn.reset_index(drop=True),
    )
    by_class = settings.saccade_color_mode in ("By type", "Forward / regression")
    keep = _visible_saccade_types(settings.saccade_types)
    classes = None
    if by_class or keep is not None:
        classes = view.fixations.get("saccade_class")
        if classes is None:
            from ..analysis.measures import classify_saccades

            classes = classify_saccades(view.fixations, view.words)
    arch_frac = _ARCH_FRAC if settings.saccade_render_mode == "Arc" else None
    x_field, y_field = view.fields
    recorded, segs = _layer_segments(view, settings, classes, keep, arch_frac)
    legend = by_class and _add_class_saccades(fig, segs or {}, settings)
    if not by_class:
        sx, sy = (
            _saccade_segments(view.drawn, x_field, y_field, arch_frac)
            if segs is None
            else _joined_segments(segs)
        )
        if sx:
            fig.add_trace(
                go.Scatter(
                    x=sx,
                    y=sy,
                    mode="lines",
                    line=_saccade_line(settings.saccade_color, settings),
                    opacity=settings.saccade_opacity,
                    hoverinfo="skip",
                    showlegend=False,
                    name="saccades",
                    meta={"scanpath_layer": "saccades", "scanpath_role": "sequence"},
                )
            )
    if settings.show_saccade_arrows:
        at_end = _static_end_arrows(view, settings)
        heads = (
            _saccade_arrows(view.drawn, arch_frac, classes, keep, at_end)
            if recorded is None
            else _recorded_arrows(recorded, arch_frac, classes, keep, at_end)
        )
        if heads.x:
            fig.add_trace(
                go.Scatter(
                    x=heads.x,
                    y=heads.y,
                    mode="markers",
                    marker=_arrow_marker(heads, settings.saccade_color, settings),
                    opacity=settings.saccade_opacity,
                    hoverinfo="skip",
                    showlegend=False,
                    name="saccade direction",
                    meta={"scanpath_layer": "saccades", "scanpath_role": "sequence"},
                )
            )
    return legend


#: One class's saccade lines: x and y, each segment's points then ``None``.
_Segment = tuple[list[float | None], list[float | None]]


def _layer_segments(
    view: _StaticView,
    settings: FigureSettings,
    classes: pd.Series | None,
    keep: set[str] | None,
    arch_frac: float | None,
) -> tuple[pd.DataFrame | None, dict[str, _Segment] | None]:
    """What the saccade layer draws: the recorded saccades' ends (``None``
    when it draws the derived saccades) and the lines by class, without the
    classes ``keep`` leaves out (``None`` when nothing needs the classes)."""
    recorded = _recorded_saccades(settings, view.fixations, view.drawn)
    segs: dict[str, _Segment] | None = None
    if recorded is not None:
        segs = _ends_by_class(recorded, classes, arch_frac)
    elif classes is not None:
        segs = cast(
            "dict[str, _Segment]",
            _saccade_segments_by_class(view.drawn, *view.fields, classes, arch_frac),
        )
    if segs is not None and keep is not None:
        segs = {c: s for c, s in segs.items() if c in keep}
    return recorded, segs


def _recorded_saccades(
    settings: FigureSettings, fixations: pd.DataFrame, drawn: pd.DataFrame
) -> pd.DataFrame | None:
    """The recorded saccades' ends to draw (`_recorded_saccade_ends`), or
    ``None`` when the figure draws the derived saccades: ``saccade_source`` is
    "Derived", or this reading's fixations carry no recorded saccades (the
    columns are missing, or empty in every row, as for a session its tracker
    parsed no saccades in)."""
    if settings.saccade_source != "Recorded" or not set(RECORDED_SACCADE_ENDS) <= set(
        fixations.columns
    ):
        return None
    ends = _recorded_saccade_ends(fixations, drawn)
    return None if ends.empty else ends


def _recorded_saccade_ends(
    fixations: pd.DataFrame, drawn: pd.DataFrame
) -> pd.DataFrame:
    """Each recorded saccade's ends where it is drawn: columns ``x0, y0, x1,
    y1``, one row per fixation a recorded saccade leaves, indexed as that
    fixation and in time order. ``drawn`` is ``fixations`` where the markers
    are drawn.

    Snap to line and drift correction move the fixations, not the recorded
    saccades, so each saccade's start moves as the fixation it leaves did and
    its end as the next fixation did, which keeps the lines on the drawn
    markers' lines."""
    recorded = fixations
    fixations = in_fixation_order(recorded)
    sx, sy, ex, ey = (
        pd.to_numeric(fixations[column], errors="coerce")
        for column in RECORDED_SACCADE_ENDS
    )
    dx = pd.Series(0.0, index=fixations.index)
    dy = pd.Series(0.0, index=fixations.index)
    if drawn.index.equals(recorded.index):
        placed = drawn.reindex(fixations.index)
        recorded_y = fixations.get("y_original", fixations["y"])
        dx = (_numeric(placed["x"]) - _numeric(fixations["x"])).fillna(0.0)
        dy = (_numeric(placed["y"]) - _numeric(recorded_y)).fillna(0.0)
    next_dx = dx.shift(-1)
    next_dy = dy.shift(-1)
    ends = pd.DataFrame(
        {"x0": sx + dx, "y0": sy + dy, "x1": ex + next_dx, "y1": ey + next_dy}
    )
    # The saccade leaving the reading's last fixation lands on none of its
    # fixations: it has no reading class, and the derived lines have none.
    return ends.dropna()


def _numeric(values: pd.Series) -> pd.Series:
    return pd.Series(
        pd.to_numeric(values, errors="coerce"), index=values.index, dtype=float
    )


def _ends_by_class(
    ends: pd.DataFrame, classes: pd.Series | None, arch_frac: float | None
) -> dict[str, _Segment]:
    """``ends``' segments grouped by the class of the fixation each leaves →
    ``{class: (xs, ys)}``, as `_saccade_segments_by_class`; with no classes
    they are all ``"other"``."""
    out: dict[str, _Segment] = {}
    for index, x0, y0, x1, y1 in ends.itertuples(name=None):
        c = classes.get(index) if classes is not None else None
        xs, ys = out.setdefault("other" if pd.isna(c) else str(c), ([], []))
        _extend_segment(xs, ys, (x0, y0), (x1, y1), arch_frac)
    return out


def _static_end_arrows(
    view: _StaticView, settings: FigureSettings
) -> _EndArrows | None:
    """How the static figure's arrowheads meet its markers, or ``None`` while
    they sit at the saccades' middles."""
    if settings.saccade_arrow_position != "End":
        return None
    radii: dict[Any, float] = {}
    if settings.show_fixations:
        rows = _shown_fixations(view, settings).rows
        sizes = _fixation_sizes(rows, settings)
        outline = _outline_width(settings, hollow=settings.hollow_fixations)
        radii = _landing_radii(view.drawn, rows, sizes, outline)
    return _EndArrows(radii, settings.saccade_arrow_size, view.scale)


def _recorded_arrows(
    ends: pd.DataFrame,
    arch_frac: float | None,
    classes: pd.Series | None,
    keep: set[str] | None,
    at_end: _EndArrows | None = None,
) -> _ArrowHeads:
    """The arrowheads of recorded saccades, as `_saccade_arrows` places them on
    derived ones: none on a saccade too short to have a direction, nor on one
    of the classes ``keep`` leaves out."""
    if ends.empty:
        return _ArrowHeads([], [], [])
    points = ends[["x0", "x1"]].to_numpy(), ends[["y0", "y1"]].to_numpy()
    extent = np.hypot(np.ptp(points[0]), np.ptp(points[1]))
    min_len = extent * _ARROW_MIN_LEN_FRAC
    tip_x: list[float] = []
    tip_y: list[float] = []
    angles: list[float] = []
    standoff: list[float] = []
    for index, x0, y0, x1, y1 in ends.itertuples(name=None):
        if keep is not None and classes is not None:
            c = classes.get(index)
            if ("other" if pd.isna(c) else c) not in keep:
                continue
        length = float(np.hypot(x1 - x0, y1 - y0))
        if length == 0.0 or length < min_len:
            continue
        reach = None if at_end is None else at_end.reach(index)
        x, y, angle = _arrow_tip((x0, y0, x1, y1), arch_frac, reach)
        tip_x.append(x)
        tip_y.append(y)
        angles.append(angle)
        if at_end is not None:
            standoff.append(at_end.radii.get(index, 0.0))
    return _ArrowHeads(tip_x, tip_y, angles, None if at_end is None else standoff)


def _saccade_line(color: str, settings: FigureSettings) -> dict[str, Any]:
    """A saccade trace's line: ``color`` at the figure's width and dash."""
    return dict(color=color, width=settings.saccade_width, dash=settings.saccade_style)


def _joined_segments(segs: dict[str, Any]) -> tuple[list[Any], list[Any]]:
    """The classes that survived a filter, drawn in one colour: their
    None-separated arrays joined, the reading classes first. Their order
    within the trace doesn't render."""
    sx: list[Any] = []
    sy: list[Any] = []
    for cls_name in [
        *SACCADE_CLASS_ORDER,
        *(c for c in segs if c not in SACCADE_CLASS_ORDER),
    ]:
        seg = segs.get(cls_name)
        if seg:
            sx.extend(seg[0])
            sy.extend(seg[1])
    return sx, sy


def _add_class_saccades(
    fig: go.Figure, segs: dict[str, Any], settings: FigureSettings
) -> bool:
    """One sub-trace per reading class, each in its colour, keyed in a
    "Saccade type" legend; "Forward / regression" first folds the classes
    into those two buckets, keyed as "Saccade direction" ("Forward" takes the
    forward class's colour, which is what the picker shows for it). Returns
    whether the key shows (``show_saccade_type_legend``)."""
    # Merged over the full defaults so a class the settings omit (notably the
    # non-editable "other" catch-all: the rail's palette carries only the five
    # reading classes) keeps its own colour rather than the uniform one.
    palette = {**SACCADE_CLASS_COLORS, **(settings.saccade_type_colors or {})}
    if settings.saccade_color_mode == "Forward / regression":
        folded: dict[str, Any] = {}
        for cls_name, (fx, fy) in segs.items():
            bucket = SACCADE_DIRECTION_FOLD.get(cls_name, "other")
            bx, by = folded.setdefault(bucket, ([], []))
            bx.extend(fx)
            by.extend(fy)
        segs = folded
        order = [*SACCADE_DIRECTION_CLASSES, "other"]
        labels, title = SACCADE_DIRECTION_LABELS, "Saccade direction"
    else:
        order, labels, title = SACCADE_CLASS_ORDER, SACCADE_CLASS_LABELS, "Saccade type"
    drawn = [c for c in order if segs.get(c) and segs[c][0]]
    for cls_name in drawn:
        sx, sy = segs[cls_name]
        fig.add_trace(
            go.Scatter(
                x=sx,
                y=sy,
                mode="lines",
                line=_saccade_line(
                    palette.get(cls_name, settings.saccade_color), settings
                ),
                opacity=settings.saccade_opacity,
                hoverinfo="skip",
                # The key is optional: off, the coloured sub-traces stay.
                showlegend=settings.show_saccade_type_legend,
                legendgroup="saccade_type",
                legendgrouptitle_text=title,
                name=labels.get(cls_name, cls_name),
                meta={"scanpath_layer": "saccades", "scanpath_role": "sequence"},
            )
        )
    return settings.show_saccade_type_legend and bool(drawn)


def _saccade_arrows(
    fixations: pd.DataFrame,
    arch_frac: float | None,
    classes: pd.Series | None,
    keep: set[str] | None,
    at_end: _EndArrows | None = None,
) -> _ArrowHeads:
    """Each saccade's arrowhead on screen axes (`_saccade_arrow_rows`): on the
    drawn line (``arch_frac`` as the segments), without the arrows of the
    classes ``keep`` leaves out."""
    heads, segments = _saccade_arrow_rows(fixations, "x", "y", arch_frac, at_end)
    if segments and classes is not None and keep is not None:
        mask = _arrow_class_mask(fixations, classes, keep, segments)

        def kept(values: list[Any]) -> list[Any]:
            return list(itertools.compress(values, mask))

        standoff = None if heads.standoff is None else kept(heads.standoff)
        heads = _ArrowHeads(kept(heads.x), kept(heads.y), kept(heads.angle), standoff)
    return heads


def _arrow_marker(
    heads: _ArrowHeads, color: str, settings: FigureSettings
) -> dict[str, Any]:
    """The direction arrowheads' marker: ``color``, at the figure's arrow size.
    The standoff is in px, as the fixation markers are, so arrows at the
    saccades' ends keep touching the markers at every zoom."""
    marker = dict(
        symbol="arrow",
        size=settings.saccade_arrow_size,
        angle=heads.angle,
        angleref="up",
        color=color,
        line=dict(width=0),
    )
    if heads.standoff is not None:
        marker["standoff"] = heads.standoff
    return marker


def _sample_value(coordinate: str, field: str) -> str:
    """How a sample's hover writes its value on an axis: a word number whole,
    anything else to two decimals."""
    whole = field == chart_axes.WORD_NUMBER
    return f"%{{{coordinate}}}" if whole else f"%{{{coordinate}:.2f}}"


def _add_raw_gaze_layer(
    fig: go.Figure,
    raw_gaze: pd.DataFrame | None,
    settings: FigureSettings,
    fixations: pd.DataFrame | None = None,
) -> bool:
    """Add the raw-gaze sample-point scatter, coloured by ``raw_gaze_color_mode``.

    Returns ``True`` if the trace was added with a legend entry
    (``show_raw_gaze_legend``), so the caller can mark the legend active (it
    reserves margin for the legend). ``raw_gaze`` is ``None`` when
    the samples are not drawn. *One color* draws every sample in
    ``raw_gaze_color``. *By time* maps ``timestamp_ms`` onto Viridis; samples
    imported without a clock carry ``sample_index`` instead and are coloured by
    that order, with the legend titled *Sample order*. Samples with neither take
    ``raw_gaze_color``. The scale has its own colour bar (`_raw_gaze_scale`).
    The hover names the time or the sample number in either mode, and never
    gives a sample number in milliseconds.
    """
    fields = (settings.x_field, settings.y_field)
    if raw_gaze is None or not chart_axes.drawable_raw_samples(
        fields, raw_gaze, fixations
    ):
        return False
    # What a sample is ordered by, which its hover says in either mode.
    order: pd.Series | None = None
    when = ""
    if "timestamp_ms" in raw_gaze.columns:
        order = raw_gaze["timestamp_ms"]
        when = "<br>Timestamp: %{customdata} ms"
    elif SAMPLE_INDEX in raw_gaze.columns:
        order = raw_gaze[SAMPLE_INDEX]
        when = "<br>Sample #: %{customdata}"
    on_scale = order is not None and settings.raw_gaze_color_mode != "One color"
    # A scale over the samples' order is named: untitled it would read as time.
    legend_title = (
        "Sample order" if on_scale and "timestamp_ms" not in raw_gaze else None
    )
    fig.add_trace(
        go.Scatter(
            x=raw_gaze[fields[0]],
            y=raw_gaze[fields[1]],
            mode="markers",
            marker=dict(
                size=settings.raw_gaze_marker_size,
                color=order if on_scale else settings.raw_gaze_color,
                colorscale="Viridis" if on_scale else None,
                opacity=settings.raw_gaze_opacity,
                showscale=False,
            )
            | (_raw_gaze_scale(raw_gaze, settings) if on_scale else {}),
            hovertemplate=(
                f"Raw gaze<br>{plotly_literal(_column_title(fields[0], 'raw_gaze'))}: {_sample_value('x', fields[0])}"
                f"<br>{plotly_literal(_column_title(fields[1], 'raw_gaze'))}: {_sample_value('y', fields[1])}"
                + when
                + "<extra></extra>"
            ),
            customdata=order,
            legendgroup="raw_gaze" if legend_title else None,
            legendgrouptitle_text=legend_title,
            name="Raw gaze",
            meta={"scanpath_layer": "raw_gaze", "scanpath_role": "sample"},
            showlegend=settings.show_raw_gaze_legend,
        )
    )
    return settings.show_raw_gaze_legend


#: The replay trace that carries the samples' colour bar.
_GAZE_COLORBAR_NAME = "Raw gaze colorbar"


def _raw_gaze_scale(raw_gaze: pd.DataFrame, settings: FigureSettings) -> dict[str, Any]:
    """The marker keywords that span the samples' colours over all of
    ``raw_gaze`` and draw their bar: the time since the first sample, or the
    sample order without a clock.

    No bar where an axis of the plot already is that time or order, and nothing
    for samples of one moment."""
    timed = "timestamp_ms" in raw_gaze
    order = pd.to_numeric(
        raw_gaze["timestamp_ms" if timed else SAMPLE_INDEX], errors="coerce"
    )
    lo, hi = float(order.min()), float(order.max())
    if not lo < hi:
        return {}
    limits = dict(cmin=lo, cmax=hi)
    fields = (settings.x_field, settings.y_field)
    if not settings.show_raw_gaze_colorbar or chart_axes.ordered_axis(fields):
        return limits
    style = _colorbar_style(settings, "raw_gaze")
    if not timed:
        return limits | dict(
            showscale=True, colorbar=_colorbar_dict("Sample order", **style)
        )
    # A tracker's clock starts anywhere, so the ticks count from the first sample.
    seconds = (hi - lo) / 1000
    step = _nice_grid_spacing(seconds / 4)
    ticks = np.arange(0, seconds * (1 + 1e-9), step)
    bar = _colorbar_dict("Time since first sample (s)", **style) | dict(
        tickmode="array",
        tickvals=(lo + ticks * 1000).tolist(),
        ticktext=[f"{tick:g}" for tick in ticks],
    )
    return limits | dict(showscale=True, colorbar=bar)


# Fixation classification (viz-only): SHORT / LONG / OUTSIDE-THE-TEXT /
# BLINK-ADJACENT, each Off / Highlight / Hide. Thresholds come from the
# caller's flags dict; these are the fallbacks the app's own controls default to.
_FIX_FLAG_SHORT_MS = 80.0
_FIX_FLAG_LONG_MS = 800.0


def _past_duration(
    fixations: pd.DataFrame, category: str, spec: Mapping[str, Any]
) -> pd.Series:
    """The *Short* or *Long* fixations, by the flag's own threshold."""
    duration = pd.to_numeric(
        fixations.get("duration_ms", pd.Series(np.nan, index=fixations.index)),
        errors="coerce",
    )
    if category == "short":
        found = duration.lt(float(spec.get("threshold_ms", _FIX_FLAG_SHORT_MS)))
    else:
        found = duration.gt(float(spec.get("threshold_ms", _FIX_FLAG_LONG_MS)))
    return found.fillna(False)


def _fixation_flag_masks(
    fixations: pd.DataFrame,
    words: pd.DataFrame,
    flags: dict[str, Any] | None,
    *,
    modes: Collection[str] = ("Hide", "Highlight"),
) -> dict[str, pd.Series]:
    """Boolean mask per fixation-flag category, over ``fixations``' index.

    Keyed by `FIXATION_FLAG_CATEGORIES`' names, or ``{}`` when nothing
    is flagged. *Flagged* and *Tagged* read the annotation columns
    (`item_annotations.annotated_table`). Outside-the-text uses the fixation's screen coordinates — without word boxes
    no fixation counts as outside the text. Shared by the static figure and the
    animated replay so the two classify identically.
    """
    if not flags or fixations.empty:
        return {}
    active = {name for name, spec in flags.items() if spec.get("mode") in modes}
    masks = {}
    for category in ("short", "long"):
        if category in active:
            masks[category] = _past_duration(fixations, category, flags[category])
    if "oob" in active:
        from ..analysis.measures import fixation_in_text_mask

        masks["oob"] = (
            ~fixation_in_text_mask(fixations, words)
            if not words.empty
            else pd.Series(False, index=fixations.index)
        )
    if "blink" in active:
        from ..dataio.data import near_blink

        masks["blink"] = near_blink(fixations)
    if "flagged" in active:
        masks["flagged"] = flagged_rows(fixations)
    if "tagged" in active:
        masks["tagged"] = tagged_rows(fixations, flags["tagged"].get("tags"))
    return masks


def discard_flagged_fixations(
    fixations: pd.DataFrame,
    words: pd.DataFrame,
    flags: dict[str, Any] | None,
) -> pd.DataFrame:
    """Drop the fixations whose flag mode is *Hide* (viz-only).

    Changes only what is DRAWN — the returned frame feeds the markers, the
    fixation-index labels and the marker-size scaling; reading measures and
    exports are untouched. Returns ``fixations`` itself when nothing is dropped.
    """
    masks = _fixation_flag_masks(fixations, words, flags, modes=("Hide",))
    if not masks:
        return fixations
    drop = pd.Series(False, index=fixations.index)
    for category, mask in masks.items():
        if (flags or {}).get(category, {}).get("mode") == "Hide":
            drop = drop | mask
    if not drop.any():
        return fixations
    from ..dataio.data import with_near_blink, with_onset_provenance

    return with_near_blink(with_onset_provenance(fixations))[~drop]


def _staircase(
    path: pd.DataFrame, fields: tuple[str, str]
) -> tuple[np.ndarray, np.ndarray]:
    """A position-over-time chart's sequence line as the usual staircase: flat
    at each fixation's position from its onset to its end, then a jump to the
    next fixation's onset, the saccade. A fixation without a duration is one
    point on the line, at its onset."""
    x_field, y_field = fields
    onset = path[chart_axes.ELAPSED].to_numpy(dtype=float)
    duration = pd.to_numeric(
        path.get("duration_ms", pd.Series(np.nan, index=path.index)), errors="coerce"
    ).to_numpy(float)
    end = onset + np.where(duration >= 0, duration / 1000, 0.0)
    times = np.column_stack((onset, end)).ravel()
    position_field = y_field if x_field == chart_axes.ELAPSED else x_field
    positions = np.repeat(path[position_field].to_numpy(dtype=float), 2)
    return (times, positions) if x_field == chart_axes.ELAPSED else (positions, times)


def _chart_lines(
    ordered: pd.DataFrame,
    fields: tuple[str, str],
    *,
    show_saccades: bool,
    show_fixations: bool,
    saccade_color: str,
    saccade_style: str,
    saccade_width: float,
    opacity: float,
    fixation_color: str | None,
) -> Iterator[go.Scatter]:
    x_field, y_field = fields
    if show_saccades and len(ordered) > 1:
        # Reading order: the fixation index where the table has one, else the
        # onset order the caller already sorted the rows into. A fixation with
        # no value on an axis is left out, so the line joins its neighbours.
        path = (
            ordered.sort_values("order_in_trial", kind="stable")
            if "order_in_trial" in ordered
            else ordered
        )
        placed = np.isfinite(
            path[list(fields)].apply(pd.to_numeric, errors="coerce").to_numpy(float)
        ).all(axis=1)
        path = path[placed]
        x, y = (
            _staircase(path, fields)
            if chart_axes.position_chart(fields, chart_axes.ELAPSED)
            else (path[x_field].to_numpy(), path[y_field].to_numpy())
        )
        yield go.Scatter(
            x=x,
            y=y,
            mode="lines",
            line=dict(color=saccade_color, width=saccade_width, dash=saccade_style),
            opacity=opacity,
            name="Fixation sequence",
            meta={"scanpath_layer": "saccades", "scanpath_role": "sequence"},
            showlegend=False,
            hoverinfo="skip",
        )
    if show_fixations and chart_axes.position_chart(fields, chart_axes.ELAPSED):
        onset = ordered[chart_axes.ELAPSED].to_numpy(dtype=float)
        duration = ordered["duration_ms"].to_numpy(dtype=float)
        end = onset + np.where(duration >= 0, duration / 1000, np.nan)
        position_field = y_field if x_field == chart_axes.ELAPSED else x_field
        pos = ordered[position_field].to_numpy(dtype=float)
        gaps = np.full(len(ordered), np.nan)
        time_segments = np.column_stack((onset, end, gaps)).ravel()
        positions = np.column_stack((pos, pos, gaps)).ravel()
        horizontal = x_field == chart_axes.ELAPSED
        yield go.Scatter(
            x=time_segments if horizontal else positions,
            y=positions if horizontal else time_segments,
            mode="lines",
            line=dict(width=3, color=fixation_color),
            name="Fixation duration",
            meta={"scanpath_layer": "fixations", "scanpath_role": "duration"},
            hoverinfo="skip",
            showlegend=False,
        )


def _add_word_labels(
    fig: go.Figure,
    words: pd.DataFrame,
    settings: FigureSettings,
    scale: float,
    cell: _Cell = _FIGURE_CELL,
) -> None:
    """The reading text true to scale: ``scale`` screen px per data unit sizes
    the labels (:func:`_word_label_font_px`), drawn by
    :func:`_word_label_traces`."""
    font_px = _word_label_font_px(
        words,
        scale=scale,
        line_spacing=settings.line_spacing,
        manual_font_px=settings.base_font_size,
        scale_text_to_boxes=settings.scale_text_to_boxes,
    )
    for trace in _word_label_traces(fig, words, settings, font_px, scale):
        fig.add_trace(trace, row=cell.row, col=cell.col)


def _spatial_axes(
    x_range: Sequence[float],
    y_range: Sequence[float],
    settings: FigureSettings,
    rendered: tuple[int, int],
    *,
    anchor: str = "x",
    **extra: object,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The screen axes of a scanpath panel: no ticks or grid but the coordinate
    grid's (drawn ``rendered`` px wide and tall), each held to its domain, and
    ``y`` scaled 1:1 to the ``anchor`` axis. ``extra`` goes on both."""
    hidden = dict(showticklabels=False, showgrid=False, zeroline=False, title=None)
    xaxis = dict(hidden, range=x_range, constrain="domain", **extra)
    yaxis = dict(
        hidden,
        range=y_range,
        constrain="domain",
        scaleanchor=anchor,
        scaleratio=1,
        **extra,
    )
    _apply_coordinate_grid_axes(
        xaxis,
        yaxis,
        show=settings.show_coordinate_grid,
        spacing=settings.coordinate_grid_spacing,
        font_size=settings.coordinate_grid_font_size,
        x_range=x_range,
        y_range=y_range,
        rendered_width=rendered[0],
        rendered_height=rendered[1],
    )
    return xaxis, yaxis


def _plot_frame(
    x_range: Sequence[float],
    y_range: Sequence[float],
    settings: FigureSettings,
    **refs: str,
) -> dict[str, Any]:
    """The plot border round the axis ranges, its own layer (a registration
    guide). ``refs`` (``xref`` / ``yref``) binds it to one panel's axes."""
    return dict(
        type="rect",
        **refs,
        x0=x_range[0],
        y0=y_range[1],
        x1=x_range[1],
        y1=y_range[0],
        line=dict(color=settings.plot_frame_color, width=1),
        fillcolor="rgba(0,0,0,0)",
        name=_shape_layer_tag("frame"),
    )


#: The ``layout.meta`` key of a static figure's Arc saccade room above the
#: screen, in px of its height. The app's figure fits the window by the rest
#: of its height (`tabs.render_true_scale_chart`), so arcs grow the figure
#: downward instead of shrinking it.
ARC_HEADROOM_META = "arc_headroom_px"


@dataclass(frozen=True)
class _StaticView:
    """What the static figure's layers draw from besides its settings: the
    frames on the axes' terms, and the view they are drawn in.

    ``fixations`` keep their recorded positions — the heatmap, the reading
    classes and the flags read those — while ``drawn`` holds the same rows
    where the markers and saccades go, moved onto their text lines under Snap
    to line. ``raw_gaze`` is ``None`` when the samples are not drawn.
    ``data_extent`` is the data's own ``(x_min, x_max, y_min, y_max)``, each
    ``None`` where unknown (all of them on a chart); ``fitted`` is the plot's
    display size and ``scale`` its screen px per data unit (1 on a chart).
    ``headroom`` is how many of the fitted height's px the Arc saccades' room
    above the screen adds (`_arc_headroom`)."""

    words: pd.DataFrame
    fixations: pd.DataFrame
    drawn: pd.DataFrame
    raw_gaze: pd.DataFrame | None
    fields: tuple[str, str]
    x_range: list[Any]
    y_range: list[Any]
    data_extent: tuple[float | None, ...]
    fitted: tuple[int, int]
    scale: float
    headroom: int = 0

    @property
    def spatial(self) -> bool:
        """Screen axes, as against a chart of two fields."""
        return self.fields == ("x", "y")


def _fixations_on_clock(
    fig: go.Figure,
    fixations: pd.DataFrame,
    fields: tuple[str, str],
    origin: float,
) -> pd.DataFrame:
    """The fixations on a clock axis's terms: their recorded onsets, and on
    an elapsed-time axis the seconds since ``origin``, the first one. A
    reading with no recorded onset draws no fixations there, and ``fig``
    says why."""
    if not fixations.empty and pd.isna(origin):
        fig.add_annotation(
            x=0.5,
            y=0.95,
            xref="paper",
            yref="paper",
            text="This reading has no recorded fixation onsets.",
            showarrow=False,
        )
        fixations = fixations.iloc[:0]
    if "timestamp_ms" in fixations:
        onsets = chart_axes.recorded_onsets(fixations)
        fixations = fixations.assign(timestamp_ms=onsets)
        if chart_axes.ELAPSED in fields:
            fixations[chart_axes.ELAPSED] = (onsets - origin) / 1000
    return fixations


def _raw_gaze_on_clock(
    raw_gaze: pd.DataFrame | None,
    fields: tuple[str, str],
    origin: float,
    settings: FigureSettings,
) -> pd.DataFrame | None:
    """The raw samples on an elapsed-time axis: seconds since ``origin``, the
    first fixation onset — or ``None``, not drawn, with no onset to count
    from. Unchanged on any other axis."""
    if (
        raw_gaze is None
        or chart_axes.ELAPSED not in fields
        or not settings.show_raw_gaze
        or not chart_axes.raw_axes_available(fields, raw_gaze)
    ):
        return raw_gaze
    if pd.isna(origin):
        return None
    return raw_gaze.assign(
        **{chart_axes.ELAPSED: (raw_gaze["timestamp_ms"] - origin) / 1000}
    )


def _static_ranges(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame | None,
    settings: FigureSettings,
) -> tuple[list[Any], list[Any], tuple[float | None, ...]]:
    """The axis ranges and the data's own extent (`compute_axis_ranges`) on
    screen axes. A chart takes the canvas's, and no extent: its axes are set
    from what was drawn (`_chart_axis_layout`)."""
    if (settings.x_field, settings.y_field) != ("x", "y"):
        return [0, settings.canvas_width], [settings.canvas_height, 0], (None,) * 4
    x_range, y_range, *extent = compute_axis_ranges(
        settings.canvas_width,
        settings.canvas_height,
        (fixations, "x", "y"),
        (raw_gaze, "x", "y"),
        word_frames=[words] if not words.empty else [],
        fit_to_monitor=settings.fit_to_monitor,
        crop_margin=settings.crop_margin,
        x_limits=settings.x_range,
        y_limits=settings.y_range,
    )
    return x_range, y_range, tuple(extent)


def _snapped_fixations(
    fixations: pd.DataFrame, words: pd.DataFrame, settings: FigureSettings
) -> pd.DataFrame:
    """Where the fixations are drawn: each moved up or down onto its text line
    under Snap to line (part of the "linear reading" mode), else where
    recorded.

    Snapping is a Fixations setting, greyed with that layer, so it applies only
    while the fixations are drawn: with the markers off the saccades run
    between the recorded positions and nothing is labelled snapped
    (``illustration_reasons``). The axis ranges and the heatmaps keep the
    recorded positions; only the drawn saccades and markers move, and the Arc
    headroom, which must follow them (`_arc_headroom`)."""
    if not (
        settings.fixation_snap_to_line
        and settings.show_fixations
        and (settings.x_field, settings.y_field) == ("x", "y")
        and not fixations.empty
        and not words.empty
    ):
        return fixations
    return _snap_fixations_to_lines(
        fixations, words, settings.y_field, settings.fixation_snap_position
    )


def _arc_headroom(
    drawn: pd.DataFrame,
    fields: tuple[str, str],
    y_range: list[Any],
    window: tuple[tuple[float, float] | None, tuple[float, float] | None] | None = None,
) -> list[Any]:
    """``y_range`` grown upward to hold the tallest saccade arch over
    ``drawn``, plus 2% of the view.

    Arc mode's arches rise above the fixations (to smaller y — the axis is
    inverted), so a wide top-line saccade's apex would be clipped. Each
    segment's exact Bézier apex keeps the room tight, taken over the
    positions the connectors are drawn from: Snap to line lifts their
    endpoints (to a line's top edge, by default), so arcs over the recorded
    positions would under-reserve. The range only ever grows — past the
    screen's top edge, in the whole-monitor view, when an arc reaches it — so
    without a set window the screen is always shown whole and a schematic arc
    is never cut off.

    ``window`` is an axis range the user set, ``(x_limits, y_limits)``: then
    only the saccades with both ends inside it count, so a window on part of
    the text is not stretched to hold arcs drawn outside it. The window acts
    as a crop: an arc that crosses its edge is clipped there."""
    if len(drawn) <= 1:
        return y_range
    fo = in_fixation_order(drawn)
    fxv = pd.to_numeric(fo[fields[0]], errors="coerce").to_numpy(dtype=float)
    fyv = pd.to_numeric(fo[fields[1]], errors="coerce").to_numpy(dtype=float)
    apex = np.inf
    for i in range(len(fo) - 1):
        x0, y0, x1, y1 = fxv[i], fyv[i], fxv[i + 1], fyv[i + 1]
        if not np.isfinite((x0, y0, x1, y1)).all():
            continue
        if window is not None and not (
            _in_limits(x0, window[0])
            and _in_limits(x1, window[0])
            and _in_limits(y0, window[1])
            and _in_limits(y1, window[1])
        ):
            continue
        # The curve's true peak, not its t=0.5 point — for endpoints that
        # differ in y the parabola crests higher than the midpoint sample.
        apex = min(apex, _arch_apex_y(x0, y0, x1, y1, _ARCH_FRAC))
    if not np.isfinite(apex):
        return y_range
    margin = 0.02 * abs(y_range[0] - y_range[1])
    return [y_range[0], min(y_range[1], apex - margin)]


def _in_limits(value: float, limits: tuple[float, float] | None) -> bool:
    """Whether ``value`` lies within ``limits`` (``None`` = no limit set)."""
    if limits is None:
        return True
    lo, hi = sorted(float(v) for v in limits)
    return lo <= value <= hi


def _static_view(
    fig: go.Figure,
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    raw_gaze: pd.DataFrame | None,
    settings: FigureSettings,
) -> _StaticView:
    """Where one reading's layers draw: the frames on the axes' terms, the
    axis ranges, and the display size fixed up front, so the data-to-screen
    scale is known before the true-to-scale word labels are sized."""
    fields = (settings.x_field, settings.y_field)
    if any(field in chart_axes.CLOCK_FIELDS for field in fields):
        origin = chart_axes.origin_ms(fixations)
        fixations = _fixations_on_clock(fig, fixations, fields, origin)
        raw_gaze = _raw_gaze_on_clock(raw_gaze, fields, origin, settings)
    raw = raw_gaze if settings.show_raw_gaze else None
    x_range, y_range, extent = _static_ranges(words, fixations, raw, settings)
    drawn = _snapped_fixations(fixations, words, settings)
    spatial = fields == ("x", "y")
    size = (settings.canvas_width, settings.canvas_height)
    headroom = 0
    if spatial and settings.show_saccades and settings.saccade_render_mode == "Arc":
        plain = fit_display_size(*size, x_range, y_range, spatial_axes=True)
        window = (
            (settings.x_range, settings.y_range)
            if settings.x_range is not None or settings.y_range is not None
            else None
        )
        y_range = _arc_headroom(drawn, fields, y_range, window)
        roomy = fit_display_size(*size, x_range, y_range, spatial_axes=True)
        # Only while the room grows the figure downward at the same width.
        if roomy[0] == plain[0]:
            headroom = roomy[1] - plain[1]
    fitted = fit_display_size(*size, x_range, y_range, spatial_axes=spatial)
    scale = _display_scale(x_range, y_range, *fitted) if spatial else 1.0
    return _StaticView(
        words,
        fixations,
        drawn,
        raw,
        fields,
        x_range,
        y_range,
        extent,
        fitted,
        scale,
        headroom,
    )


def _add_stimulus_layers(
    fig: go.Figure, words: pd.DataFrame, settings: FigureSettings, scale: float
) -> list[dict[str, Any]]:
    """The stimulus under a scanpath on screen axes: the page image and the
    word labels on ``fig``, and the word boxes and the highlight spans'
    borders returned, for the layout's shapes. The boxes (the "Bounding
    boxes" layer) and the span borders are independent: with the boxes off
    only the span outline is drawn."""
    _add_stimulus_image(fig, settings)
    if words.empty:
        return []
    shapes = (
        list(
            build_word_boxes(
                words,
                color=settings.word_box_color,
                fill_color=settings.word_box_fill_color,
                fill_opacity=settings.word_box_fill_opacity,
                line_opacity=settings.word_box_line_opacity,
            )
        )
        if settings.show_word_boxes
        else []
    )
    shapes.extend(_span_borders(fig, words, settings))
    shapes.extend(_selected_word_shapes(words, settings))
    if settings.show_text:
        _add_word_labels(fig, words, settings, scale)
    return shapes


def _heatmap_extent(view: _StaticView) -> tuple[float, ...]:
    """The heatmap grid's ``(x_min, x_max, y_min, y_max)``: the data's own
    extent, any side it lacks taken from the fixations."""
    xs, ys = (view.fixations[field] for field in view.fields)
    left, right, top, bottom = view.data_extent
    return (
        float(xs.min()) if left is None else left,
        float(xs.max()) if right is None else right,
        float(ys.min()) if top is None else top,
        float(ys.max()) if bottom is None else bottom,
    )


def _add_words_only_heatmap(
    fig: go.Figure, words: pd.DataFrame, settings: FigureSettings
) -> tuple[bool, list[dict[str, Any]]]:
    """A words-only dataset's heatmap (no fixation report), from the words
    frame's own pre-aggregated measures: the column ``heatmap_column``
    names, titled ``heatmap_title`` — the corpus "word difficulty on the
    stimulus" view tints by any aggregate or rate this way — else the count
    or the dwell, as ``heatmap_metric`` picks. Returns whether there was a
    column to draw, and the tints."""
    if words.empty:
        return False, []
    column = settings.heatmap_column
    if column is not None and column in words.columns:
        measure = _WordMeasure(plotly_literal(settings.heatmap_title or "Value"))
    else:
        measure = _word_measure(settings)
        column = (
            "total_fixation_duration_ms" if measure is _WORD_DWELL else "n_fixations"
        )
        if column not in words.columns:
            return False, []
    values = pd.to_numeric(words[column], errors="coerce").fillna(0.0)
    return True, _draw_word_value_heatmap(
        fig, words, [float(v) for v in values], settings, measure
    )


def _add_heatmap_layer(
    fig: go.Figure, view: _StaticView, settings: FigureSettings
) -> tuple[bool, list[dict[str, Any]]]:
    """The heatmap on screen axes, from the fixations: Gaussian-smoothed, the
    word boxes tinted, or — on a page with no words — a density grid. With no
    fixations it falls back to the words frame's own measures
    (`_add_words_only_heatmap`). Returns whether a heatmap is drawn, for its
    colour bar's margin, and the word-box tints, for the layout's shapes."""
    if not (view.spatial and settings.show_heatmap):
        return False, []
    if view.fixations.empty:
        return _add_words_only_heatmap(fig, view.words, settings)
    if settings.heatmap_style == "Smoothed":
        _add_interpolated_heatmap(fig, view.fixations, settings, _heatmap_extent(view))
        return True, []
    if not view.words.empty:
        return True, _add_word_level_heatmap(fig, view.words, view.fixations, settings)
    _add_density_heatmap(fig, view.fixations, settings, _heatmap_extent(view))
    return True, []


def _add_drift_connectors(
    fig: go.Figure, view: _StaticView, settings: FigureSettings
) -> None:
    """Drift connectors: one faint grey vertical segment per fixation, from
    its original y (``connector_y``) to its drift-corrected one. A single
    Scatter with ``None`` separators, so it scales with the true-scale embed,
    drawn before the fixation markers so the dots sit on top."""
    if not (
        view.spatial
        and settings.show_connectors
        and settings.connector_y is not None
        and not view.fixations.empty
    ):
        return
    xs, y_corr = (
        pd.to_numeric(view.fixations[field], errors="coerce").to_numpy(dtype=float)
        for field in view.fields
    )
    y_orig = np.asarray(settings.connector_y, dtype=float)
    seg_x: list[Any] = []
    seg_y: list[Any] = []
    for xi, yo, yc in zip(xs, y_orig, y_corr):
        if not (np.isfinite(xi) and np.isfinite(yo) and np.isfinite(yc)):
            continue
        seg_x += [xi, xi, None]
        seg_y += [yo, yc, None]
    if seg_x:
        fig.add_trace(
            go.Scatter(
                x=seg_x,
                y=seg_y,
                mode="lines",
                line=dict(color="rgba(110,110,110,0.9)", width=1),
                opacity=0.3,
                hoverinfo="skip",
                showlegend=False,
                name="drift",
                meta={"scanpath_layer": "fixations", "scanpath_role": "drift"},
            )
        )


class _ShownFixations(NamedTuple):
    """The fixations a static figure draws: ``rows``, the drawn positions in
    onset order without those a Hide flag drops; ``positions``, the rows'
    places in the recorded frame; and each flag's ``masks`` over it."""

    rows: pd.DataFrame
    positions: pd.Index
    masks: dict[str, pd.Series]
    event_keys: list[str]


def _shown_fixations(view: _StaticView, settings: FigureSettings) -> _ShownFixations:
    """Classify the recorded positions, then select the same rows of the drawn
    frame — by position, which also holds with duplicate indices."""
    flags = settings.fixation_flags or {}
    masks = _fixation_flag_masks(view.fixations, view.words, flags)
    ordered = in_fixation_order(view.fixations.reset_index(drop=True))
    positions = ordered.index
    keys = pd.Series(chart_axes.event_keys(ordered["order_in_trial"]), index=positions)
    for category, mask in masks.items():
        if flags.get(category, {}).get("mode") == "Hide":
            positions = positions[~mask.to_numpy()[positions]]
    return _ShownFixations(
        view.drawn.iloc[positions], positions, masks, keys.loc[positions].tolist()
    )


class _FixationColor(NamedTuple):
    """What the fixation markers are coloured by: one value per row (``None``
    for a single colour), the label the legend and colour bar name, and
    whether the values run on a colour scale."""

    values: pd.Series | None
    label: str
    numeric: bool


def _fixation_color(
    rows: pd.DataFrame,
    words: pd.DataFrame,
    settings: FigureSettings,
    *,
    snapped: bool = True,
) -> _FixationColor:
    """Colour by line tints each fixation by the text line it lands on (the
    line it was snapped to, under Snap to line) as "Line N" categories, so the
    legend reads "Line 1", "Line 2", …; ``color_by="line"`` is the rail's own
    spelling of it (its "line" option, a share link's ``color_by=line``), so
    the API and CLI colour by line too rather than falling through to a
    missing column. The uniform field maps no variable to hue — size already
    encodes duration — nor does a column the rows lack; any other column
    colours by its values."""
    color_by = settings.color_by
    if (settings.color_by_line or color_by == "line") and not words.empty:
        from ..analysis.measures import assign_fixation_lines

        line_ids = (
            rows[_SNAP_LINE_COLUMN]
            if snapped and _SNAP_LINE_COLUMN in rows.columns
            else assign_fixation_lines(rows, words)
        )
        labels = line_ids.map(
            lambda v: f"Line {int(v) + 1}" if pd.notna(v) else "No line"
        )
        return _FixationColor(labels, "line", numeric=False)
    if (
        color_by is None
        or color_by == UNIFORM_COLOR_FIELD
        or color_by not in rows.columns
    ):
        return _FixationColor(None, UNIFORM_COLOR_FIELD, numeric=False)
    values = rows[color_by]
    return _FixationColor(values, color_by, pd.api.types.is_numeric_dtype(values))


def _fixation_scale(
    settings: FigureSettings,
    label: str,
    limits: tuple[float, float] | None,
    colorbar: dict[str, Any] | None,
    *,
    numeric: bool = True,
) -> dict[str, Any]:
    """The metric's scale and optional colorbar. A replay fixes its limits over the complete trail."""
    return dict(
        colorscale=settings.fixation_colorscale if numeric else None,
        cmin=limits[0] if limits else None,
        cmax=limits[1] if limits else None,
        showscale=colorbar is not None,
        colorbar=_colorbar_dict(_column_title(label), **colorbar)
        if colorbar is not None
        else None,
    )


def _styled_fixation_marker(
    settings: FigureSettings,
    sizes: Sequence[float] | np.ndarray,
    fill: object,
    *,
    opacity: float | str | None,
    hollow: bool,
    side_color: str | None = None,
    **scale: object,
) -> dict[str, Any]:
    """A fixation marker's shared appearance, including its reading's outline under a colour mapping."""
    line = (
        dict(color=side_color, width=1.4)
        if side_color is not None
        else dict(
            color=settings.fixation_outline_color, width=settings.fixation_outline_width
        )
    )
    marker = dict(
        size=sizes,
        symbol=_marker_symbol(settings.fixation_symbol),
        color=fill,
        line=line,
        opacity=float(DEFAULT_FIXATION_OPACITY if opacity is None else opacity),
        **scale,
    )
    return _make_hollow(marker) if hollow else marker


def _outline_width(
    settings: FigureSettings, *, hollow: bool, side_color: str | None = None
) -> float:
    """The px width of the line `_styled_fixation_marker` draws round a marker."""
    marker = _styled_fixation_marker(
        settings, [], None, opacity=None, hollow=hollow, side_color=side_color
    )
    return float(marker["line"]["width"])


def _fixation_sizes(rows: pd.DataFrame, settings: FigureSettings) -> np.ndarray:
    """The marker diameters (px) of the fixations a static figure draws."""
    return compute_marker_sizes(
        rows["duration_ms"],
        settings.marker_size_range,
        **_settings_size_scale(settings),
    )


def _fixation_marker(
    rows: pd.DataFrame, color: _FixationColor, settings: FigureSettings
) -> tuple[dict[str, Any], list[Any]]:
    """The fixation markers' style — sized by duration, coloured by ``color``
    with a colour bar for a numeric one while ``show_fixation_colorbar`` — and
    the legend entries a discrete colouring names."""
    marker_color, category_legend = _resolve_marker_colors(
        color.values,
        is_numeric_color=color.numeric,
        uniform_color=settings.fixation_color,
        vocabulary=_color_vocabulary(
            settings, settings.color_by, color_by_line=settings.color_by_line
        ),
    )
    sizes = _fixation_sizes(rows, settings)
    bar = (
        _colorbar_style(settings, "fixation")
        if color.numeric and settings.show_fixation_colorbar
        else None
    )
    marker = _styled_fixation_marker(
        settings,
        sizes,
        marker_color,
        opacity=settings.fixation_opacity,
        hollow=settings.hollow_fixations,
        **_fixation_scale(
            settings,
            color.label,
            settings.fixation_color_range,
            bar,
            numeric=color.numeric,
        ),
    )
    return marker, category_legend


def _fixation_hover_fields(
    rows: pd.DataFrame, view: _StaticView, settings: FigureSettings
) -> list[str]:
    """The fixation hover's fields: ``fixation_hover_fields``, else the index,
    duration and word. A chart's default hover adds its coordinates, and the
    onset when the rows carry a clock; a custom selection keeps exactly the
    fields the reader asked for."""
    chosen = settings.fixation_hover_fields
    fields = list(DEFAULT_FIXATION_HOVER_FIELDS) if chosen is None else list(chosen)
    if view.spatial or (
        chosen is not None and tuple(fields) != DEFAULT_FIXATION_HOVER_FIELDS
    ):
        return fields
    fields = list(dict.fromkeys([*fields, *view.fields, "x", "y"]))
    if chart_axes.has_clock(rows):
        fields = list(dict.fromkeys([*fields, "timestamp_ms"]))
    return fields


def _add_fixation_markers(
    fig: go.Figure,
    view: _StaticView,
    shown: _ShownFixations,
    marker: dict[str, Any],
    settings: FigureSettings,
) -> None:
    """The fixation markers, labelled with their index under ``show_fixation_index``.

    A shape Plotly's marker enum doesn't carry (♥) is drawn as text from the
    same marker dict (`_glyph_scatter_traces`); its index labels then move to
    a trace of their own, since one Scatter has one text field."""
    rows = shown.rows
    x, y = (rows[field] for field in view.fields)
    customdata, hovertemplate = _hover_payload(
        rows,
        _fixation_hover_fields(rows, view, settings),
        fixation=True,
        words=view.words,
    )
    shared = dict(
        hovertemplate=hovertemplate,
        customdata=customdata,
        meta=_publication_events(rows, spatial=view.spatial, keys=shown.event_keys),
        name="Fixations",
        showlegend=False,
    )
    order_text = dict(
        textfont=dict(
            color=settings.fixation_index_font_color,
            size=settings.fixation_index_font_size,
            family=_figure_font(settings)["family"],
        ),
        textposition=_order_textposition(settings.fixation_index_position),
    )
    glyph = FIXATION_GLYPH_SYMBOLS.get(settings.fixation_symbol or "")
    if not glyph:
        fig.add_trace(
            go.Scatter(
                x=x,
                y=y,
                mode="markers+text" if settings.show_fixation_index else "markers",
                marker=marker,
                text=rows["order_in_trial"] if settings.show_fixation_index else None,
                **order_text,
                **shared,
            )
        )
        return
    for trace in _glyph_scatter_traces(x, y, marker, glyph, **shared):
        fig.add_trace(trace)
    # A marker drawing a colour scale carries the values it maps as its colour.
    bar = _glyph_colorbar_trace(marker, marker["color"])
    if bar is not None:
        fig.add_trace(bar)
    if settings.show_fixation_index:
        fig.add_trace(
            go.Scatter(
                x=x,
                y=y,
                mode="text",
                text=rows["order_in_trial"],
                **order_text,
                hoverinfo="skip",
                name="Fixation index",
                meta={"scanpath_layer": "fixations", "scanpath_role": "number"},
                showlegend=False,
            )
        )


#: The size of a highlight mark drawn on a fixation's center, in px.
_CENTER_MARK_PX = 13


def _mark_size(symbol: str, sizes: object, gap: float) -> float | list[float]:
    """The size a highlight's ``symbol`` is drawn at on markers of ``sizes``
    (px diameters): an open shape goes round each one, ``gap`` px off it, and
    a cross or a star sits on its center at one size."""
    scale = FIXATION_RING_SCALES.get(symbol)
    if scale is None:
        return _CENTER_MARK_PX
    around = (np.asarray(sizes, dtype=float) + 2 * gap) * scale
    drawn = np.maximum(around, _CENTER_MARK_PX).round(2).tolist()
    return cast("float | list[float]", drawn)


def _flag_marker(
    flag: Mapping[str, Any],
    sizes: object,
    *,
    outline: str = "#ffffff",
    width: float = 1,
) -> dict[str, Any]:
    """A Highlight rule's marks on fixation markers of ``sizes``."""
    symbol = str(flag.get("symbol") or "x")
    if symbol in FIXATION_RING_SCALES:
        width = 2.5
    return dict(
        symbol=symbol,
        size=_mark_size(symbol, sizes, 3),
        color=flag.get("color") or OUT_OF_TEXT_COLOR,
        # Plotly fades markers whose sizes are a list, unless told.
        opacity=1,
        line=dict(color=outline, width=width),
    )


def _add_flag_highlights(
    fig: go.Figure,
    view: _StaticView,
    shown: _ShownFixations,
    settings: FigureSettings,
    sizes: np.ndarray,
) -> bool:
    """Mark the shown fixations each Highlight flag catches, classified on
    their recorded positions; returns whether any joined the legend.
    ``sizes`` are the shown markers' diameters."""
    flags = settings.fixation_flags or {}
    x_field, y_field = view.fields
    added = False
    for category, flag in FIXATION_FLAG_CATEGORIES.items():
        spec = flags.get(category, {})
        if spec.get("mode") != "Highlight":
            continue
        caught = shown.masks[category].to_numpy()[shown.positions]
        hits = shown.rows.iloc[caught]
        if hits.empty:
            continue
        added = True
        fig.add_trace(
            go.Scatter(
                x=hits[x_field],
                y=hits[y_field],
                mode="markers",
                marker=_flag_marker(spec, sizes[caught]),
                name=flag.label,
                meta={"scanpath_layer": "fixations", "scanpath_role": "highlight"},
                showlegend=True,
                hovertemplate=(
                    f"{flag.label} fixation<br>{plotly_literal(_column_title(x_field))}: %{{x:.5g}}"
                    f"<br>{plotly_literal(_column_title(y_field))}: %{{y:.5g}}"
                    "<extra></extra>"
                ),
            )
        )
    return added


#: The dark edge under a selection's mark, so its color shows on any marker,
#: text or page.
_SELECTION_EDGE = "rgba(17,17,17,0.55)"


def _add_selected_fixations(
    fig: go.Figure,
    view: _StaticView,
    shown: _ShownFixations,
    settings: FigureSettings,
    sizes: np.ndarray,
) -> None:
    """Mark the shown fixations picked by hand (``selected_fixations``), in
    their own shape and color. The marks take no part in the legend."""
    wanted = set(settings.selected_fixations or ())
    if not wanted:
        return
    picked = np.array([name in wanted for name in fixation_names(shown.event_keys)])
    if not picked.any():
        return
    hits = shown.rows.iloc[picked]
    symbol, color = settings.selected_fixation_symbol, settings.selected_fixation_color
    size = _mark_size(symbol, sizes[picked], 5)
    marks = (
        [
            dict(color=_SELECTION_EDGE, line=dict(width=6)),
            dict(color=color, line=dict(width=3)),
        ]
        if symbol in FIXATION_RING_SCALES
        else [dict(color=color, line=dict(color=_SELECTION_EDGE, width=2))]
    )
    for mark in marks:
        fig.add_trace(
            go.Scatter(
                x=hits[view.fields[0]],
                y=hits[view.fields[1]],
                mode="markers",
                # Plotly fades markers whose sizes are a list, unless told.
                marker=dict(symbol=symbol, size=size, opacity=1, **mark),
                name="Selected",
                meta={"scanpath_layer": "fixations", "scanpath_role": "highlight"},
                showlegend=False,
                hoverinfo="skip",
            )
        )


def _add_fixation_layers(
    fig: go.Figure, view: _StaticView, settings: FigureSettings
) -> tuple[bool, bool]:
    """The fixations: on a chart, the sequence line joining them (in place of
    the screen's saccade segments) and their duration bars; then the markers,
    the colour legend and the Highlight flags' marks. Returns whether legend
    entries were added and whether the markers carry a colour scale."""
    sequence = settings.show_saccades and not view.spatial
    if view.fixations.empty or not (settings.show_fixations or sequence):
        return False, False
    shown = _shown_fixations(view, settings)
    for line in _chart_lines(
        shown.rows,
        view.fields,
        show_saccades=sequence,
        show_fixations=settings.show_fixations,
        saccade_color=settings.saccade_color,
        saccade_style=settings.saccade_style,
        saccade_width=settings.saccade_width,
        opacity=settings.saccade_opacity,
        fixation_color=settings.fixation_color,
    ):
        fig.add_trace(line)
    if not settings.show_fixations:
        return False, False
    color = _fixation_color(shown.rows, view.words, settings)
    marker, category_legend = _fixation_marker(shown.rows, color, settings)
    _add_fixation_markers(fig, view, shown, marker, settings)
    _add_category_legend(
        fig,
        category_legend,
        color.label,
        outline=dict(
            color=settings.fixation_outline_color,
            width=settings.fixation_outline_width,
        ),
        meta=None,
    )
    sizes = np.asarray(marker["size"], dtype=float)
    highlighted = _add_flag_highlights(fig, view, shown, settings, sizes)
    _add_selected_fixations(fig, view, shown, settings, sizes)
    return bool(category_legend) or highlighted, color.numeric


#: Index fields, whose chart axis steps by whole numbers.
_INDEX_FIELDS = frozenset(
    {"order_in_trial", "order_in_screen", "fixation_id", "word_id"}
)


def _index_ticks(view: _StaticView, field: str) -> dict[str, Any]:
    """Whole-number ticks from 1, about ten across, for an index field's axis:
    over the fixations, or the samples of a reading with no fixation."""
    rows = view.raw_gaze if view.fixations.empty else view.fixations
    if field not in _INDEX_FIELDS or rows is None or field not in rows:
        return {}
    span = pd.to_numeric(rows[field], errors="coerce")
    extent = span.max() - span.min()
    if pd.isna(extent) or not np.isfinite(extent):
        return {}
    return dict(tick0=1, dtick=max(1, math.ceil(extent / 10)))


def _chart_axis_layout(
    fig: go.Figure, view: _StaticView, settings: FigureSettings
) -> tuple[dict[str, Any], dict[str, Any]]:
    """A chart's two axes, ticked and titled by their fields — as the raw
    samples' when no fixation is drawn — over the range of what ``fig``
    draws, reversed as the settings ask."""
    hidden: dict[str, Any] = dict(
        showticklabels=False, showgrid=False, zeroline=False, title=None
    )
    axes = (dict(hidden), dict(hidden))
    table = "raw_gaze" if view.fixations.empty or not settings.show_fixations else None
    for coordinate, field, axis in zip(("x", "y"), view.fields, axes, strict=True):
        axis.update(
            showticklabels=True,
            showgrid=True,
            title=_chart_axis_title(field, table),
            range=_chart_axis_range(
                fig.data,
                coordinate,
                reverse=_chart_axis_reversed(settings, coordinate, field),
            ),
            **_index_ticks(view, field),
        )
    return axes


def _static_decoration(
    view: _StaticView,
    settings: FigureSettings,
    *,
    raw_gaze_bar: bool,
    fixation_bar: bool,
    heatmap_bar: bool,
    legend: bool,
) -> dict[str, Any]:
    """The figure's size and margins. On screen axes the plot keeps its fitted
    size, and each colour bar (``raw_gaze_bar`` when it is drawn,
    ``fixation_bar`` / ``heatmap_bar`` when the layer has a scale) and the
    ``legend`` get margin of their own, so none shrinks the
    equal-aspect plot and the word labels stay matched to their boxes."""
    width, height = view.fitted
    if not view.spatial:
        return {
            "width": width,
            "height": height,
            "margin": dict(l=78, r=32, t=28, b=68),
        }
    return _decoration_margins(
        width,
        height,
        **_colorbar_reserves(
            (raw_gaze_bar, settings.raw_gaze_colorbar_orientation),
            (
                settings.show_fixation_colorbar and fixation_bar,
                settings.fixation_colorbar_orientation,
            ),
            (
                settings.show_heatmap_colorbar and heatmap_bar,
                settings.heatmap_colorbar_orientation,
            ),
        ),
        legend=legend,
        coordinate_grid=settings.show_coordinate_grid,
        coordinate_grid_font_size=settings.coordinate_grid_font_size,
    )


def _render_scanpath_figure(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    *,
    settings: FigureSettings,
    raw_gaze: pd.DataFrame | None = None,
) -> go.Figure:
    """One reading's static scanpath, its layers from the bottom up — the
    stimulus, the raw gaze, the heatmap, the saccades, the drift connectors,
    the fixations — then its axes, and margins that keep each colour bar and
    the legend off the plot."""
    fig = go.Figure(layout=dict(template="plotly_white"))
    view = _static_view(fig, words, fixations, raw_gaze, settings)
    # Every layout shape, in drawing order, goes on the figure once at the end:
    # each `update_layout(shapes=…)` / `add_shape` on a figure that has shapes
    # re-validates all of them, so adding the boxes, the heatmap and the frame
    # one after another would cost a second on a 150-word page.
    shapes = (
        _add_stimulus_layers(fig, view.words, settings, view.scale)
        if view.spatial
        else []
    )
    legend = _add_raw_gaze_layer(fig, view.raw_gaze, settings, view.fixations)
    raw_gaze_bar = bool(_colorbar_owners(fig))
    heatmap_drawn, heatmap_shapes = _add_heatmap_layer(fig, view, settings)
    shapes += heatmap_shapes
    legend |= _add_saccade_layer(fig, view, settings)
    _add_drift_connectors(fig, view, settings)
    fixation_legend, numeric_color = _add_fixation_layers(fig, view, settings)
    if view.spatial:
        # automargin off: the colour bars and legend live in the margin
        # `_static_decoration` reserves, so Plotly must not also shrink the
        # equal-aspect plot domain to fit them.
        xaxis, yaxis = _spatial_axes(
            view.x_range, view.y_range, settings, view.fitted, automargin=False
        )
        if settings.show_plot_frame:
            shapes.append(_plot_frame(view.x_range, view.y_range, settings))
    else:
        xaxis, yaxis = _chart_axis_layout(fig, view, settings)
    decoration = _static_decoration(
        view,
        settings,
        raw_gaze_bar=raw_gaze_bar,
        fixation_bar=numeric_color,
        heatmap_bar=heatmap_drawn,
        legend=legend or fixation_legend,
    )
    fig.update_layout(
        height=decoration["height"],
        width=decoration["width"],
        autosize=False,
        margin=decoration["margin"],
        xaxis=xaxis,
        yaxis=yaxis,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        # None leaves the template's default white; a hex value paints both the
        # plotting area and the surrounding paper (e.g. a neutral gray).
        plot_bgcolor=settings.background_color,
        paper_bgcolor=settings.background_color,
        font=_figure_font(settings),
    )
    # One assignment, no merge: nothing else in the build puts a shape on.
    fig.layout.shapes = (*(fig.layout.shapes or ()), *shapes)
    if not view.spatial:
        _style_chart_axes(fig, settings)
    if view.headroom:
        fig.update_layout(
            meta={**(fig.layout.meta or {}), ARC_HEADROOM_META: view.headroom}
        )
    add_illustration_label(
        fig, settings.illustration_reasons, text=settings.illustration_text
    )
    return fig


def add_illustration_label(
    fig: go.Figure, reasons: Sequence[str] | None, *, text: str = ""
) -> go.Figure:
    """Stamp a figure and its metadata when it is schematic or transformed.

    ``text`` replaces the drawn wording; empty draws "Illustration · <reasons>".
    The reasons are recorded in the metadata either way."""
    reasons = [str(reason) for reason in (reasons or []) if reason]
    if not reasons:
        return fig
    fig.add_annotation(
        x=1,
        y=0,
        xref="paper",
        yref="paper",
        xanchor="right",
        yanchor="bottom",
        text=plotly_literal(str(text).strip())
        # A label the user switched on with nothing detected says
        # "Illustration" alone; "· manual label" would tell a reader nothing.
        or (
            "Illustration"
            if reasons == [MANUAL_LABEL_REASON]
            else "Illustration · " + "; ".join(reasons)
        ),
        showarrow=False,
        font=dict(size=10, color="#5f6368"),
        bgcolor="rgba(255,255,255,0.82)",
        borderpad=3,
        name=_ILLUSTRATION_LABEL_NAME,
    )
    _stack_bottom_right(fig)
    metadata = dict(fig.layout.meta or {})
    metadata["illustration"] = True
    metadata["illustration_reasons"] = reasons
    fig.update_layout(meta=metadata)
    return fig


# Alternative heatmap normalization. The colour of a heatmap cell maps
# LINEARLY between its z-range endpoints, so a few very-hot words (dwell times are
# heavy-tailed) can wash out the rest. "Log" instead maps colour to log1p(value),
# compressing the top of the range so mid-range words stay distinguishable. The
# transform is applied to the *values and the range endpoints together*, so the
# raw-unit `heatmap_color_range` slider keeps its meaning; only the colour curve changes.
def _apply_heatmap_norm(values: npt.ArrayLike, norm: str) -> np.ndarray:
    """Transform heatmap values for the chosen normalization.

    ``Log`` returns ``log1p(max(value, 0))`` (heavy-tail compression); anything
    else is the identity. Accepts a scalar or an array; returns the same shape."""
    arr = np.asarray(values, dtype=float)
    if norm == "Log":
        return np.log1p(np.clip(arr, 0.0, None))
    return arr


#: The duration-weighted word-box heatmap's colour-bar title: a box maps the
#: *summed* duration of its fixations, which a fixation-duration colour bar
#: beside it must not be mistaken for.
_WORD_DWELL_TITLE = "Dwell time per word (ms)"

#: The least room a log colour bar's last two ticks keep, as a share of the bar.
_LOG_TICK_GAP = 0.05


def _heatmap_ticks(
    z_min: float, z_max: float, norm: str, *, counts: bool = False, unit: float = 1.0
) -> dict[str, Any]:
    """Tick positions share the colour transform, labels keep the recorded units,
    of which the transform saw one in ``unit``. The largest ticks crowd together
    on a log scale, so one whose label would run into the last is left out."""
    if norm != "Log" or not np.isfinite(z_min + z_max) or z_min >= z_max:
        return {}
    lo, hi = np.expm1([z_min, z_max]) * unit
    last = np.expm1(z_max - _LOG_TICK_GAP * (z_max - z_min)) * unit
    step = _nice_grid_spacing((hi - lo) / 4)
    if counts:
        step = max(step, 1.0)
    ticks = [
        lo,
        *(x for x in np.arange(np.ceil(lo / step) * step, hi, step) if lo < x < last),
        hi,
    ]
    return {
        "tickmode": "array",
        "tickvals": np.log1p(np.divide(ticks, unit)).tolist(),
        "ticktext": [_three_figures(v) for v in ticks],
    }


def _three_figures(value: float) -> str:
    """``value`` to three significant figures, whole from 100 up."""
    return f"{value:.0f}" if abs(value) >= 100 else f"{value:.3g}"


def _heatmap_title(base: str, norm: str) -> str:
    """Colour-bar title, marked ``(log)`` when the log normalization is active."""
    return f"{base} (log)" if norm == "Log" else base


def _heatmap_scope(limits: str, settings: FigureSettings) -> str:
    """The colour bar title's second line: the scale's ``limits``, and whether
    they are this trial's own or fixed."""
    scope = "fixed range" if settings.heatmap_color_range is not None else "this trial"
    return f"<br>{limits} · {scope}"


#: Each heatmap style's own opacity, kept while ``heatmap_opacity`` is unset.
#: "Density" is the Word boxes style drawn without word boxes.
HEATMAP_STYLE_OPACITY = {"Word boxes": 0.5, "Density": 0.35, "Smoothed": 0.45}


def heatmap_style_opacity(style: str, opacity: float | None = None) -> float:
    """The heatmap's opacity: ``opacity`` when set, else ``style``'s own."""
    return HEATMAP_STYLE_OPACITY[style] if opacity is None else float(opacity)


def _on_white(color: str | None) -> tuple[int, int, int]:
    """The red, green and blue a CSS ``color`` shows on a white page: white for
    none, a transparent one or one that is not a color."""
    from PIL import ImageColor

    text = str(color or "").strip().lower()
    alpha = 1.0
    # Pillow reads every form but a fourth value after three.
    if match := re.fullmatch(r"(rgb|hsl)a?\((.*,.*,.*),\s*(\d*\.?\d+)(%?)\s*\)", text):
        text = f"{match[1]}({match[2]})"
        alpha = float(match[3]) / (100 if match[4] else 1)
    try:
        r, g, b, *rest = ImageColor.getrgb(re.sub(r"^(rgb|hsl)a\(", r"\1(", text))
    except ValueError:
        return 255, 255, 255
    alpha = min(rest[0] / 255 if rest else alpha, 1.0)
    r, g, b = (round(alpha * min(v, 255) + (1 - alpha) * 255) for v in (r, g, b))
    return r, g, b


def _colorscale_as_drawn(
    colorscale: str, opacity: float, background: str | None
) -> list[tuple[float, str]]:
    """``colorscale`` as a layer of ``opacity`` shows it over ``background``.

    Plotly draws every colour bar opaque, so the heatmap's own scale beside a
    see-through heatmap would name a lower value for each colour. A stimulus
    image under the heatmap has no one colour, so the bar shows the figure's
    background there too, on a white page where that is see-through."""
    behind = _on_white(background)
    stops = []
    for position, color in go.scatter.Marker(colorscale=colorscale).colorscale:
        channels = _rgb_channels(color)
        if channels is None:
            stops.append((float(position), str(color)))
            continue
        mixed = (
            round(opacity * front + (1 - opacity) * back)
            for front, back in zip(channels, behind, strict=True)
        )
        stops.append((float(position), "rgb({},{},{})".format(*mixed)))
    return stops


def _heatmap_colorbar_marker(
    colorscale: str,
    z_range: tuple[float, float],
    style: str,
    settings: FigureSettings,
    colorbar: dict[str, Any],
) -> dict[str, Any]:
    """The marker of the empty trace that carries a heatmap's colour bar: the
    scale as the ``style`` heatmap shows it, over its ``z_range``."""
    low, high = z_range
    return {
        "colorscale": _colorscale_as_drawn(
            colorscale,
            heatmap_style_opacity(style, settings.heatmap_opacity),
            settings.background_color,
        ),
        "showscale": settings.show_heatmap_colorbar,
        "cmin": low,
        "cmax": high,
        "colorbar": colorbar,
    }


def _add_grid_heatmap_colorbar(
    fig: go.Figure,
    style: str,
    z_range: tuple[float, float],
    settings: FigureSettings,
    colorbar: dict[str, Any],
) -> None:
    """The colour bar of a ``go.Heatmap`` grid, in a trace of its own: the
    grid's scale is the one its cells are filled from."""
    if not settings.show_heatmap_colorbar:
        return
    fig.add_trace(
        go.Scatter(
            x=[None],
            y=[None],
            mode="markers",
            marker=_heatmap_colorbar_marker(
                settings.heatmap_colorscale, z_range, style, settings, colorbar
            ),
            showlegend=False,
            hoverinfo="skip",
            name="Fixation heatmap colorbar",
            meta={"scanpath_layer": "heatmap"},
        )
    )


class _WordMeasure(NamedTuple):
    """What a word-box heatmap's colour bar names: its title and, for one
    reading's own counts or dwell, the unit its range is quoted in (empty for
    a caller's own values, such as a cohort aggregate)."""

    title: str
    unit: str = ""


_FIXATION_COUNT = _WordMeasure("Fixation count", "fixations")
_WORD_DWELL = _WordMeasure(_WORD_DWELL_TITLE, "ms")


def _word_measure(settings: FigureSettings) -> _WordMeasure:
    """The word heatmap's measure: summed dwell under the duration metric,
    else the fixation count."""
    return _WORD_DWELL if settings.heatmap_metric == "duration_ms" else _FIXATION_COUNT


def _add_word_level_heatmap(
    fig: go.Figure,
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    settings: FigureSettings,
) -> list[dict[str, Any]]:
    """Tint each word box by the fixations in it, counted or summed by
    ``heatmap_metric``; returns the tint rects for the caller to put on the
    figure (`_draw_word_value_heatmap`)."""
    measure = _word_measure(settings)
    weights = fixations["duration_ms"] if measure is _WORD_DWELL else None
    values = _word_heatmap_values(words, fixations, weights)
    word_values = _word_id_keys(words["word_id"]).map(values).fillna(0).tolist()
    return _draw_word_value_heatmap(fig, words, word_values, settings, measure)


def _tint_rects(
    words: pd.DataFrame,
    raw: np.ndarray,
    colorscale: str,
    z_range: tuple[float, float],
    settings: FigureSettings,
) -> tuple[list[dict[str, Any]], np.ndarray]:
    """The heatmap rects and their values: each word box with a value above zero in ``raw``
    (one per row of ``words``), filled from ``colorscale`` at its place on
    ``z_range`` once the figure's normalization has mapped it, at the word-box
    heatmap's opacity. A word with disjoint boxes gets the same value
    on each piece. Keep that correspondence when the editor recolours it."""
    from plotly.colors import sample_colorscale

    from ..analysis.measures import word_box_rectangles

    bounds, owners = word_box_rectangles(words)
    raw = raw[owners]
    active = raw > 0
    values = raw[active]
    if not values.size:
        return [], values
    z_min, z_max = z_range
    positions = np.clip(
        (_apply_heatmap_norm(values, settings.heatmap_norm) - z_min)
        / max(z_max - z_min, 1e-9),
        0,
        1,
    )
    # One call for every box: each call looks the scale up by name again.
    colors = sample_colorscale(colorscale, positions.tolist())
    boxes = zip(*(bound[active] for bound in bounds), strict=True)
    shapes = [
        dict(
            type="rect",
            x0=x0,
            y0=y0,
            x1=x1,
            y1=y1,
            line=dict(width=0),
            fillcolor=color,
            opacity=heatmap_style_opacity("Word boxes", settings.heatmap_opacity),
            layer="below",
            name=_shape_layer_tag("heatmap"),
        )
        for (x0, y0, x1, y1), color in zip(boxes, colors, strict=True)
    ]
    return shapes, values


def _draw_word_value_heatmap(
    fig: go.Figure,
    words: pd.DataFrame,
    word_values: list[Any],
    settings: FigureSettings,
    measure: _WordMeasure,
) -> list[dict[str, Any]]:
    """Add the heatmap's colour bar to ``fig`` and return its tint rects
    (`_tint_rects`), one value per word, on ``heatmap_color_range`` or from zero to
    the largest.

    The rects are returned, not added: the builder sets every layout shape on
    the figure in one assignment, since each addition re-validates every shape
    already there."""
    # Nonzero test on the RAW values (a word with no dwell stays uncoloured);
    # the colour position then maps through the chosen normalization.
    raw = np.asarray(word_values, dtype=float)
    vals = raw[raw > 0]
    if not vals.size:
        return []
    norm = settings.heatmap_norm
    # Auto starts at 0: an empty word is the bottom of the scale.
    z_min_raw, z_max_raw = settings.heatmap_color_range or (0.0, float(vals.max()))
    z_min = float(_apply_heatmap_norm(z_min_raw, norm))
    z_max = float(_apply_heatmap_norm(z_max_raw, norm))
    heatmap_shapes, tint_values = _tint_rects(
        words, raw, settings.heatmap_colorscale, (z_min, z_max), settings
    )
    show = settings.show_heatmap_colorbar
    if not (show or measure.unit):
        return heatmap_shapes
    scale_title = _heatmap_title(measure.title, norm)
    # A caller supplying its own values can be drawing a cohort aggregate.
    # Only the per-reading count/dwell heatmaps carry this scope.
    if measure.unit:
        scale_title += _heatmap_scope(
            f"{z_min_raw:g}–{z_max_raw:g} {measure.unit}", settings
        )
    carrier = go.Scatter(
        x=[None],
        y=[None],
        mode="markers",
        marker=_heatmap_colorbar_marker(
            settings.heatmap_colorscale,
            (z_min, z_max),
            "Word boxes",
            settings,
            _colorbar_dict(scale_title, **_colorbar_style(settings, "heatmap"))
            | _heatmap_ticks(
                z_min, z_max, norm, counts=measure.title == "Fixation count"
            ),
        ),
        showlegend=False,
        hoverinfo="skip",
        # Keep this carrier with the coloured word boxes in a layer export.
        name="heatmap colorbar",
        # The UI can pin exactly the raw limits this reading drew,
        # including when its visible colours use a log transform.
        meta={
            "scanpath_layer": "heatmap",
            "word_heatmap_range": (z_min_raw, z_max_raw),
            "publication_heatmap": {
                "measure": measure.title,
                "norm": norm,
                "values": tint_values.tolist(),
                "tag": _shape_layer_tag("heatmap"),
            },
        }
        if measure.unit
        else {"scanpath_layer": "heatmap"},
    )
    if show:
        fig.add_trace(carrier)
    else:
        # An editor can turn on a shared scale without adding a trace to the live plot.
        fig.update_layout(
            meta={
                **(fig.layout.meta or {}),
                "publication_hidden_heatmap": carrier.to_plotly_json(),
            }
        )
    return heatmap_shapes


def _heatmap_points(
    fixations: pd.DataFrame, fields: tuple[str, str], metric: str | None
) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """The fixations' placed positions ``(x, y)``, read from ``fields``, and
    each one's weight — its duration under the duration ``metric``, else 1 —
    or ``None`` when none is placed."""
    xs, ys = (pd.to_numeric(fixations[field], errors="coerce") for field in fields)
    valid = xs.notna() & ys.notna()
    if not valid.any():
        return None
    if metric == "duration_ms":
        w = (
            pd.to_numeric(fixations["duration_ms"], errors="coerce")
            .reindex(fixations.index)
            .fillna(0.0)[valid]
            .to_numpy()
        )
    else:
        w = np.ones(int(valid.sum()))
    return xs[valid].to_numpy(), ys[valid].to_numpy(), w


def _add_density_heatmap(
    fig: go.Figure,
    fixations: pd.DataFrame,
    settings: FigureSettings,
    extent: Sequence[float],
) -> None:
    """The word-box style drawn without word boxes: a 40×40 count/duration
    grid over ``extent`` (x_min, x_max, y_min, y_max).

    A go.Heatmap rather than go.Histogram2d so the colour mapping can go
    through _apply_heatmap_norm — Plotly's Histogram2d bins internally and
    can't be log-scaled."""
    points = _heatmap_points(
        fixations, (settings.x_field, settings.y_field), settings.heatmap_metric
    )
    if points is None:
        return
    xv, yv, w = points
    x_min, x_max, y_min, y_max = extent
    x_edges = np.linspace(x_min, x_max, 41)
    y_edges = np.linspace(y_min, y_max, 41)
    hist, _, _ = np.histogram2d(xv, yv, bins=[x_edges, y_edges], weights=w)
    grid = hist.T  # rows index y, cols index x — the orientation go.Heatmap wants
    if np.max(grid) <= 0:
        return
    norm, heatmap_color_range = settings.heatmap_norm, settings.heatmap_color_range
    z = np.where(grid > 0, _apply_heatmap_norm(grid, norm), np.nan)
    z_min, z_max = (
        map(
            float,
            _apply_heatmap_norm(np.asarray(heatmap_color_range, dtype=float), norm),
        )
        if heatmap_color_range
        else (float(np.nanmin(z)), float(np.nanmax(z)))
    )
    counts = settings.heatmap_metric != "duration_ms"
    ticks = _heatmap_ticks(z_min, z_max, norm, counts=counts)
    if z_min == z_max:  # one value sits mid-scale, as Plotly's own range has it
        ticks = {
            "tickmode": "array",
            "tickvals": [z_min],
            "ticktext": [f"{np.expm1(z_min) if norm == 'Log' else z_min:.5g}"],
        }
        z_min, z_max = z_min - 0.5, z_max + 0.5
    base_title = "Fixation density" if counts else "Dwell time per cell (ms)"
    fig.add_trace(
        go.Heatmap(
            x=(x_edges[:-1] + x_edges[1:]) / 2.0,
            y=(y_edges[:-1] + y_edges[1:]) / 2.0,
            z=z,
            colorscale=settings.heatmap_colorscale,
            opacity=heatmap_style_opacity("Density", settings.heatmap_opacity),
            showscale=False,
            zmin=z_min,
            zmax=z_max,
            hoverinfo="skip",
            name="Fixation heatmap",
            meta={"scanpath_layer": "heatmap", "scanpath_role": "heatmap"},
        )
    )
    _add_grid_heatmap_colorbar(
        fig,
        "Density",
        (z_min, z_max),
        settings,
        _colorbar_dict(
            _heatmap_title(base_title, norm), **_colorbar_style(settings, "heatmap")
        )
        | ticks,
    )


# Past this radius the 3-sigma kernel's normalising sum is taken from the
# Gaussian integral (exact to float precision at that sigma) instead of an array.
_KERNEL_EXACT_SUM_RADIUS = 100_000


def _gaussian_kernel_1d(sigma: float, max_radius: int | None = None) -> np.ndarray:
    """Normalized 1-D Gaussian kernel, truncated at 3 sigma.

    ``max_radius`` builds only the central taps, still normalized over the full
    3-sigma kernel, so a short axis pays for the taps it can reach rather than
    for sigma.
    """
    radius = max(1, round(sigma * 3))
    keep = radius if max_radius is None else max(0, min(radius, max_radius))
    offsets = np.arange(-keep, keep + 1)
    kernel = np.exp(-(offsets**2) / (2.0 * sigma * sigma))
    if keep == radius:
        total = kernel.sum()
    elif radius <= _KERNEL_EXACT_SUM_RADIUS:
        full = np.arange(-radius, radius + 1)
        total = np.exp(-(full**2) / (2.0 * sigma * sigma)).sum()
    else:
        total = (
            sigma
            * math.sqrt(2.0 * math.pi)
            * math.erf((radius + 0.5) / (sigma * math.sqrt(2.0)))
        )
    return kernel / total


def _blur_axis(grid: np.ndarray, sigma: float, axis: int) -> np.ndarray:
    """Zero-padded Gaussian blur along one axis; the output keeps ``grid``'s shape.

    ``np.convolve(mode="same")`` returns the *kernel's* length when the kernel
    is longer than the axis, which would shift the density off its coordinates
    on a short grid. Padding by the kernel radius and taking the ``valid`` part pins
    the length. Taps further out than the axis is long only ever meet the zero
    padding, so they are never built: the result is identical and the cost is
    bounded by the axis length, not by sigma.
    """
    kernel = _gaussian_kernel_1d(sigma, max_radius=grid.shape[axis] - 1)
    radius = len(kernel) // 2
    pad = [(0, 0)] * grid.ndim
    pad[axis] = (radius, radius)
    padded = np.pad(grid, pad)
    return np.apply_along_axis(
        lambda v: np.convolve(v, kernel, mode="valid"), axis, padded
    )


def _gaussian_blur_2d(
    grid: np.ndarray, sigma_rows: float, sigma_cols: float
) -> np.ndarray:
    """Separable Gaussian blur (a numpy-only stand-in for scipy.ndimage).

    Zero padding beyond the grid; the output always has the input's shape.
    """
    out = grid.astype(float)
    if out.size == 0:
        return out
    if sigma_rows and sigma_rows > 0:
        out = _blur_axis(out, sigma_rows, 0)
    if sigma_cols and sigma_cols > 0:
        out = _blur_axis(out, sigma_cols, 1)
    return out


# Smoothed-heatmap tuning. The Gaussian sigma defaults to a fraction of the
# larger data span — enough to merge a fixation cluster into one smooth blob
# without bleeding across neighbouring text lines.
_INTERP_GRID = 240  # cells along the wider axis
_INTERP_SIGMA_FRAC = 0.02  # sigma as a fraction of the larger data span
_INTERP_MIN_SIGMA_PX = 8.0


def interpolated_sigma_px(x_span: float, y_span: float) -> float:
    """The Smoothed heatmap's automatic Gaussian σ, in px: 2% of the data's
    larger span (fixations, word boxes and shown raw gaze), at least 8 px."""
    return max(_INTERP_MIN_SIGMA_PX, _INTERP_SIGMA_FRAC * max(x_span, y_span))


# The Smoothed heatmap's log scale counts in this share of the scale's top.
_SMOOTHED_LOG_UNIT = 0.1
_INTERP_FLOOR_FRAC = 0.02  # cells below this share of the scale render transparent
_INTERP_MIN_CELLS = 10  # cells along the narrower axis, at least
_INTERP_MIN_SPAN_PX = 2.0 * _INTERP_MIN_SIGMA_PX  # narrower than this is widened


def _interp_grid_shape(x_span: float, y_span: float) -> tuple[int, int]:
    """(nx, ny) cells: _INTERP_GRID on the wider axis, a proportional share on
    the other, each within [_INTERP_MIN_CELLS, _INTERP_GRID]."""
    wide = max(x_span, y_span)
    narrow = min(x_span, y_span)
    share = round(_INTERP_GRID * narrow / wide) if wide > 0 else _INTERP_GRID
    n_narrow = int(min(_INTERP_GRID, max(_INTERP_MIN_CELLS, share)))
    if x_span >= y_span:
        return _INTERP_GRID, n_narrow
    return n_narrow, _INTERP_GRID


def _add_interpolated_heatmap(
    fig: go.Figure,
    fixations: pd.DataFrame,
    settings: FigureSettings,
    extent: Sequence[float],
) -> None:
    """Smooth, word-box-independent fixation heatmap (Gaussian-smoothed).

    Bins the fixations onto a fine grid over ``extent`` (x_min, x_max, y_min,
    y_max), weighted by duration under the duration metric, then spreads each
    with a Gaussian (`_smoothed_grid`) — the classic eye-movement heatmap (cf.
    PyGaze's gaze plotter). The colours run over ``heatmap_color_range``, or from
    zero to the figure's peak. Empty cells render transparent so the reading
    text stays legible underneath.
    """
    points = _heatmap_points(
        fixations, (settings.x_field, settings.y_field), settings.heatmap_metric
    )
    if points is None:
        return
    x_centres, y_centres, blurred = _smoothed_grid(
        points, extent, settings.heatmap_sigma_px
    )
    peak = float(blurred.max())
    if peak <= 0:
        return
    lo, hi = settings.heatmap_color_range or (0.0, peak)
    # Near-zero cells -> NaN so Plotly renders them transparent (only populated
    # regions get tinted, keeping the text readable): near zero on the scale, so
    # figures on one fixed range draw a value alike. The rest maps through the
    # chosen normalization, in tenths of the scale's top: on a log of the ms
    # themselves the faint rim of a fixation would be nearly as dark as its middle.
    top = hi if hi > 0 else peak  # a fixed range may end at zero
    unit = top * _SMOOTHED_LOG_UNIT if settings.heatmap_norm == "Log" else 1.0
    z = np.where(blurred < top * _INTERP_FLOOR_FRAC, np.nan, blurred)
    z = _apply_heatmap_norm(z / unit, settings.heatmap_norm)
    z_min, z_max = _apply_heatmap_norm([lo / unit, hi / unit], settings.heatmap_norm)
    counts = settings.heatmap_metric != "duration_ms"
    title = _heatmap_title(
        "Smoothed fixation count" if counts else "Smoothed dwell time (ms)",
        settings.heatmap_norm,
    )
    limits = f"{_three_figures(lo)}–{_three_figures(hi)}"
    title += _heatmap_scope(f"{limits} {'fixations' if counts else 'ms'}", settings)
    fig.add_trace(
        go.Heatmap(
            x=x_centres,
            y=y_centres,
            z=z,
            colorscale=settings.heatmap_colorscale,
            opacity=heatmap_style_opacity("Smoothed", settings.heatmap_opacity),
            showscale=False,
            zmin=z_min,
            zmax=z_max,
            hoverinfo="skip",
            name="Fixation heatmap",
            meta={
                "scanpath_layer": "heatmap",
                "scanpath_role": "heatmap",
                # The raw limits, which the UI can keep for other trials.
                "smoothed_heatmap_range": (lo, hi),
            },
        )
    )
    _add_grid_heatmap_colorbar(
        fig,
        "Smoothed",
        (z_min, z_max),
        settings,
        _colorbar_dict(title, **_colorbar_style(settings, "heatmap"))
        | _heatmap_ticks(z_min, z_max, settings.heatmap_norm, unit=unit),
    )


def heatmap_data_extent(
    fixations: pd.DataFrame,
    words: pd.DataFrame | None,
    raw_gaze: pd.DataFrame | None,
) -> tuple[float, float, float, float] | None:
    """The ``(x_min, x_max, y_min, y_max)`` a static figure of these frames
    smooths its heatmap over on screen axes, ``None`` with nothing placed.
    ``raw_gaze`` is the samples the figure draws."""
    *_, x_min, x_max, y_min, y_max = compute_axis_ranges(
        1,
        1,
        (fixations, "x", "y"),
        (raw_gaze, "x", "y"),
        word_frames=[] if words is None else [words],
    )
    if x_min is None or x_max is None or y_min is None or y_max is None:
        return None
    return x_min, x_max, y_min, y_max


def smoothed_heatmap_peak(
    fixations: pd.DataFrame,
    words: pd.DataFrame | None,
    raw_gaze: pd.DataFrame | None = None,
    *,
    metric: str,
    sigma_px: float | None,
) -> float | None:
    """The largest value of a trial's Smoothed heatmap on screen axes, where
    its colours end while the range is automatic; ``None`` when it draws none.
    ``raw_gaze`` is the samples the figure draws, which widen the automatic
    blur."""
    points = _heatmap_points(fixations, ("x", "y"), metric)
    extent = heatmap_data_extent(fixations, words, raw_gaze)
    if points is None or extent is None:
        return None
    peak = float(_smoothed_grid(points, extent, sigma_px)[2].max())
    return peak if peak > 0 else None


def _smoothed_grid(
    points: tuple[np.ndarray, np.ndarray, np.ndarray],
    extent: Sequence[float],
    sigma_px: float | None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The weighted ``points`` (x, y, weight) binned over ``extent`` and
    spread with a Gaussian of ``sigma_px`` (``None``: from the data,
    `interpolated_sigma_px`): the cells' x and y centres, and the grid, rows
    indexing y.

    Each point counts with its whole weight in its own cell and with less the
    further a cell is from it, so the values keep the weights' unit (ms, or
    fixations) whatever the size of the cells and figures can share a scale."""
    xs, ys, w = points
    x_min, x_max, y_min, y_max = extent
    x_span = max(x_max - x_min, 1.0)
    y_span = max(y_max - y_min, 1.0)
    sigma_px = float(sigma_px or interpolated_sigma_px(x_span, y_span))
    # An axis with (next to) no extent — coincident fixations, one row or one
    # column of a fixation-only import — is widened around its centre to the
    # blob's own size (±3 sigma), so the edges match the span the cells and the
    # sigma are computed from, and the blob is round rather than a sliver.
    min_span = max(_INTERP_MIN_SPAN_PX, 6.0 * sigma_px)
    if x_max - x_min < _INTERP_MIN_SPAN_PX:
        x_mid = (x_min + x_max) / 2.0
        x_min, x_max, x_span = x_mid - min_span / 2, x_mid + min_span / 2, min_span
    if y_max - y_min < _INTERP_MIN_SPAN_PX:
        y_mid = (y_min + y_max) / 2.0
        y_min, y_max, y_span = y_mid - min_span / 2, y_mid + min_span / 2, min_span
    # The cell budget sits on the wider axis and the other gets its share of it,
    # so neither axis, nor the grid, outgrows _INTERP_GRID (squared): a tall,
    # narrow reading must not ask for 240 cells across and 96,000 down.
    nx, ny = _interp_grid_shape(x_span, y_span)
    x_edges = np.linspace(x_min, x_max, nx + 1)
    y_edges = np.linspace(y_min, y_max, ny + 1)
    # histogram2d returns shape (nx, ny); transpose so rows index y, cols index x
    # (the orientation go.Heatmap's z expects).
    hist, _, _ = np.histogram2d(xs, ys, bins=[x_edges, y_edges], weights=w)
    sigma_rows, sigma_cols = sigma_px / (y_span / ny), sigma_px / (x_span / nx)
    blurred = _gaussian_blur_2d(hist.T, sigma_rows=sigma_rows, sigma_cols=sigma_cols)
    # The blur keeps the sum of the weights; a point's share in its own cell is
    # the product of the two kernels' middle taps.
    own_share = math.prod(
        _gaussian_kernel_1d(sigma, max_radius=0)[0]
        for sigma in (sigma_rows, sigma_cols)
    )
    return (
        (x_edges[:-1] + x_edges[1:]) / 2.0,
        (y_edges[:-1] + y_edges[1:]) / 2.0,
        blurred / own_share,
    )


# =============================================================================
# Scanpath animation — one or two scanpaths on a shared real reading-time clock
# =============================================================================

# Floor on the ▶ Play button's own per-frame duration: ~one 60 fps display frame.
# That duration only drives Plotly's frame queue, which is what a figure plays on
# where the wall-clock player isn't embedded (`fig.show()`); every HTML surface
# replays on `animation_player_post_script` instead.
_ANIM_MIN_FRAME_MS = 16
# Animation frames sit on a UNIFORM time grid (one every
# _ANIM_GRID_STEP_MS of reading) rather than one per fixation onset, so the
# slider scrubs linearly through seconds regardless of how fixations cluster or
# how many scanpaths overlay. The grid coarsens past _ANIM_MAX_FRAMES so a long
# reading doesn't emit thousands of frames (which would balloon the GIF/MP4
# export); quantization is then at most one grid step.
_ANIM_GRID_STEP_MS = 100.0
_ANIM_MAX_FRAMES = 360

# Vertical space (px) reserved ABOVE the animation plot for the transport
# controls (play / pause / restart buttons + the time slider with its "Elapsed"
# readout). The figure is grown by this much (plus a small safety buffer) and
# the controls are placed in the top margin, so Plotly's automargin never has
# to shrink the equal-aspect plot to fit them — which would make the word boxes
# smaller than the true-to-scale label font computed for fitted_h. Keeps the
# animation plot the SAME size as the static one.
CONTROLS_MARGIN_PX = 116
_CONTROLS_SAFETY_PX = 24
# On an HTML page (`replay_page`) those controls are hidden and their band
# taken back, and the player draws its own one-row toolbar of this height
# ABOVE the figure instead — outside it, so the plot keeps the static
# figure's size, and above the title and any legend over the plot.
REPLAY_TOOLBAR_PX = 32


def _transport_band(layout: Mapping[str, Any] | None) -> tuple[float, float]:
    """``(top margin, height)`` in px that a replay's own transport controls take.

    ``(0, 0)`` for a layout without them — a static figure, or a replay with
    no frames. ``layout`` is a figure's layout or its ``to_dict()``'s."""
    if layout is None:
        return 0.0, 0.0

    def get(obj: object, key: str) -> Any:  # noqa: ANN401 — a layout's own value
        if obj is None:
            return None
        return obj.get(key) if isinstance(obj, Mapping) else getattr(obj, key, None)

    meta = get(layout, "meta") or {}
    if isinstance(meta, dict):
        if meta.get(_REPLAY_META_TOOLBAR):
            return 0.0, 0.0  # This page already replaced the control strip.
        transport = meta.get(_REPLAY_META_BAND)
        if isinstance(transport, dict):
            return float(transport["margin"]), float(transport["height"])
    # Compatibility with replays captured before the control band had
    # its own dimensions.
    has_play = any(
        get(button, "name") == "play"
        for menu in get(layout, "updatemenus") or ()
        for button in get(menu, "buttons") or ()
    )
    if not has_play:
        return 0.0, 0.0
    top = float(get(get(layout, "margin"), "t") or 0)
    band = min(top, float(CONTROLS_MARGIN_PX))
    return band, band + _CONTROLS_SAFETY_PX


class MissingOnsetsError(ValueError):
    """A replay was asked of fixations without a recorded start time, and not
    allowed to estimate one (``estimate_onsets``).

    ``reason`` is the surface-neutral sentence that says how many lack one."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(
            f"{self.reason} Pass estimate_onsets=True to replay them at start "
            "times estimated from the durations and the recorded start times."
        )


def _require_onsets(specs: Sequence[dict[str, Any]], settings: FigureSettings) -> None:
    """Refuse to time a replay by onsets nobody recorded, unless ``settings``
    allow it. A replay that draws no fixation event has no rows here."""
    if settings.estimate_onsets:
        return
    if missing := missing_onsets_text(spec["ordered"] for spec in specs):
        raise MissingOnsetsError(f"{missing}.")


def _scanpath_anim_specs(
    entries: Sequence[tuple[pd.DataFrame | None, str | None, str | None]],
    marker_size_range: tuple[float, float],
    scale: str = DEFAULT_MARKER_SIZE_SCALE,
    duration_range: tuple[float, float] = DEFAULT_MARKER_DURATION_RANGE,
    *,
    size_ranges: Sequence[tuple[float, float]] | None = None,
    fixation_gap_ms: float = 0.0,
) -> list[dict[str, Any]]:
    """Build per-scanpath animation specs from (fixations, color, label) entries.

    Empty/None fixations are skipped. Onsets are the recorded ``timestamp_ms``
    rebased to each reading's first fixation, so multiple scanpaths share one
    *real reading-time* clock. Onsets the data doesn't give — missing, or
    the 0,1,2,… row index ``data.normalize`` synthesises when the
    source has no timestamp column — are estimated by
    :func:`measures.reading_clock`, with ``fixation_gap_ms`` between the
    fixations no recorded onset places. Marker sizes use the figure's duration scale; under the
    relative scale they span the COMBINED durations, so equal durations still
    render at equal sizes across the two scanpaths.

    ``size_ranges`` (one per entry, default ``marker_size_range`` for each)
    gives each scanpath its own size range, as Compare's per-scanpath *Size*
    does: the duration scale stays shared — one duration is one *fraction* of
    the range on either side — and each side maps that fraction onto its own.
    """
    from ..analysis.measures import paced_durations, reading_clock

    if size_ranges is None:
        size_ranges = [marker_size_range] * len(entries)
    specs: list[dict[str, Any]] = []
    recorded: list[pd.Series] = []
    for side, ((fix_df, color, label), size_range) in enumerate(
        zip(entries, size_ranges)
    ):
        if fix_df is None or fix_df.empty:
            continue
        ordered = in_fixation_order(fix_df).reset_index(drop=True)
        # The replay and the reading summary use the same onset provenance.
        clock = reading_clock(ordered, fixation_gap_ms=fixation_gap_ms)
        dur = paced_durations(ordered)
        recorded.append(pd.to_numeric(ordered["duration_ms"], errors="coerce"))
        specs.append(
            dict(
                side=side,
                ordered=ordered,
                dur=dur,
                onsets=clock.onsets,
                recorded_clock=clock.all_recorded,
                recorded_onsets=clock.recorded,
                recorded_flags=_recorded_flags(clock.recorded),
                start_ms=clock.start_ms,
                fixation_gap_ms=fixation_gap_ms,
                end=float(np.max(clock.onsets + dur.to_numpy())),
                color=color,
                label=label,
                size_range=tuple(size_range),
            )
        )
    if specs:
        # Each duration's place on the shared scale, 0..1, then sized in its
        # own scanpath's range — identical to sizing the combined durations in
        # one range whenever the two ranges agree.
        fractions = compute_marker_sizes(
            pd.concat(recorded, ignore_index=True),
            (0.0, 1.0),
            scale,
            duration_range,
        )
        cursor = 0
        for s in specs:
            n = len(s["dur"])
            low, high = s["size_range"]
            s["sizes"] = low + np.asarray(
                fractions[cursor : cursor + n], dtype=float
            ) * (high - low)
            cursor += n
    return specs


def _anim_frame_duration_ms(frame_step_ms: float, playback_speed: float) -> int:
    """▶ Play's own per-frame duration: one grid step at the playback speed.

    Floored at ``_ANIM_MIN_FRAME_MS``. The only part of a replay the speed
    changes besides ``layout.meta`` — which is what lets `set_replay_clock`
    re-time a built replay."""
    return int(max(frame_step_ms / max(playback_speed, 1e-6), _ANIM_MIN_FRAME_MS))


def _anim_timeline(
    specs: Sequence[Mapping[str, Any]],
    *,
    grid_step_ms: float | None = None,
    max_frames: int | None = None,
) -> tuple[list[float], float, float]:
    """Uniform time-grid frame timeline across all scanpaths.

    Returns ``(frame_times, frame_step_ms, reading_span_ms)``. Frames are
    emitted on a **uniform time grid** — one every ``step`` ms, where ``step`` is
    ``grid_step_ms`` unless that would exceed ``max_frames`` frames (then it
    coarsens) — so the slider scrubs linearly through reading time no matter how
    fixations cluster or how many scanpaths overlay (the union of onset sets is
    meaningless for >1 reader). ``frame_step_ms`` is that exact step (``0.0`` with
    no frames). None of it depends on the playback speed: ▶ Play's own per-frame
    duration is :func:`_anim_frame_duration_ms` of the step, used only where the
    wall-clock player isn't embedded, and the player shows frame k once
    ``frame_times[k] / playback_speed`` has elapsed, so a replay takes
    ``reading_span_ms / playback_speed``. The speed never changes frame
    *content*: every fixation whose onset ≤ t shows at time t. All readings are
    rebased to t=0; ``reading_span_ms`` is the longest reading's span. Returns an
    empty grid when there is nothing to animate.

    Both knobs are user-facing: they trade smoothness against
    frame count, which is what the GIF/MP4 export size and render time are made
    of. Defaults are ``_ANIM_GRID_STEP_MS`` / ``_ANIM_MAX_FRAMES``.
    """
    step_pref = float(grid_step_ms if grid_step_ms else _ANIM_GRID_STEP_MS)
    cap = int(max_frames if max_frames else _ANIM_MAX_FRAMES)
    reading_span_ms: float = max((s["end"] for s in specs), default=0.0)
    if reading_span_ms == 0 and any("times" in s for s in specs):
        return [0.0], 0.0, 0.0
    if not specs or reading_span_ms <= 0:
        return [], 0.0, reading_span_ms
    # The cap counts every frame, the one at t=0 included, so a limit of 120
    # gives at most 120 frames: `cap` frames span `cap - 1` steps. Two frames —
    # the start and the end — is the least a replay can have.
    step = max(step_pref, reading_span_ms / max(cap - 1, 1))
    # The steps it takes to reach the end; the tolerance keeps a span that is a
    # whole number of steps, give or take float rounding, from gaining a step.
    n_steps = max(math.ceil(reading_span_ms / step - 1e-6), 1)
    # The final frame lands exactly on the reading end, so it reveals everything.
    frame_times = [k * step for k in range(n_steps)] + [reading_span_ms]
    return frame_times, step, reading_span_ms


class _ReplayLayers:
    """Register a completed trace alongside its initial appearance at a stable figure index.

    Plotly animations reveal positions in fixed-length arrays. Only the fields
    in the terminal trace are sent with a frame. Names, hover and other static
    styling stay on the figure, including an arrowhead's angle.
    """

    def __init__(self, fig: go.Figure) -> None:
        self.fig = fig
        self.traces: list[dict[str, Any]] = []
        self.indices: list[int] = []

    def add(
        self,
        trace: dict[str, Any],
        *,
        visible: int = 1,
        initial: dict[str, Any] | None = None,
        **base: object,
    ) -> int:
        index = len(self.fig.data)
        self.traces.append(trace)
        self.indices.append(index)
        if initial is None:
            hidden = [None] * (len(trace["x"]) - visible)
            initial = {axis: trace[axis][:visible] + hidden for axis in ("x", "y")}
        self.fig.add_trace(go.Scatter({**trace, **initial, **base}))
        return index


def _time_scope(
    fixations: Sequence[pd.DataFrame | None], samples: Sequence[pd.DataFrame | None]
) -> str:
    """Name the replay origin, which can precede the first fixation."""
    active = [f for f in fixations if f is not None and not f.empty]
    gaze = [s for s in samples if s is not None and "_gaze_time_bounds" in s.attrs]
    if active and gaze:
        return "Replay"
    sides = {
        (
            "Window"
            if chart_axes.SCREEN_START in frame.attrs
            else "Screen"
            if SCREEN_ID in frame or frame.attrs.get("_gaze_screen")
            else "Trial"
        )
        for frame in active or gaze
    }
    return sides.pop() if len(sides) == 1 else "Replay"


def animation_timeline_summary(
    fixations_list: Sequence[pd.DataFrame | None],
    playback_speed: float,
    *,
    grid_step_ms: float | None = None,
    max_frames: int | None = None,
    raw_gaze_list: Sequence[pd.DataFrame | None] = (),
    fixation_gap_ms: float = 0.0,
) -> dict[str, Any]:
    """What the chosen frame grid actually produces, without building the figure.

    The grid step and the frame cap are user controls, so the UI has to show
    their consequence — frame count, the effective step, and whether the cap
    *coarsened* the requested step, which must never happen silently.

    Returns ``{"n_frames", "step_ms", "requested_step_ms", "max_frames",
    "coarsened", "frame_duration_ms", "reading_span_ms", "playback_ms",
    "recorded_clock", "end_to_end", "n_fixations", "n_estimated",
    "time_scope"}`` — ``max_frames`` being the limit in force, so a caller
    can name it. ``recorded_clock`` is ``True`` only when every scanpath plays
    on its recorded onsets; otherwise ``reading_span_ms`` is (at least partly)
    estimated, which the side panel must not call a trial duration.
    ``n_estimated`` of the ``n_fixations`` have no recorded onset, and
    ``end_to_end`` is ``True`` when the span is the summed fixation time.
    ``playback_ms`` is what the replay actually takes: the wall-clock player
    (:func:`animation_player_post_script`) reaches the last frame once
    ``reading_span_ms / playback_speed`` has elapsed, so that is the time the
    side panel quotes and a GIF/MP4 lasts. The span is zero for a single sample.
    """
    requested = float(grid_step_ms if grid_step_ms else _ANIM_GRID_STEP_MS)
    specs = _scanpath_anim_specs(
        [(f, None, None) for f in fixations_list],
        DEFAULT_MARKER_SIZE_RANGE,
        fixation_gap_ms=fixation_gap_ms,
    )
    onsets_known = [s["recorded_onsets"] for s in specs]
    end_to_end = _end_to_end(specs)
    samples = [replay_frames.timed_samples(frame) for frame in raw_gaze_list]
    specs += replay_frames.sample_clocks(specs, samples, bounds_only=True)
    frame_times, frame_step_ms, reading_span_ms = _anim_timeline(
        specs, grid_step_ms=grid_step_ms, max_frames=max_frames
    )
    n_frames = len(frame_times)
    step = (frame_times[1] - frame_times[0]) if n_frames > 1 else float(reading_span_ms)
    return {
        "n_frames": n_frames,
        "step_ms": float(step),
        "requested_step_ms": requested,
        "max_frames": int(max_frames if max_frames else _ANIM_MAX_FRAMES),
        "coarsened": bool(n_frames > 1 and step > requested + 1e-6),
        "frame_duration_ms": _anim_frame_duration_ms(frame_step_ms, playback_speed),
        "reading_span_ms": float(reading_span_ms),
        "playback_ms": float(reading_span_ms) / max(playback_speed, 1e-6),
        "recorded_clock": _recorded_clock(specs),
        "end_to_end": end_to_end,
        "n_fixations": sum(len(known) for known in onsets_known),
        "n_estimated": sum(int((~known).sum()) for known in onsets_known),
        "time_scope": _time_scope(fixations_list, samples),
    }


def _recorded_clock(specs: Iterable[Mapping[str, Any]]) -> bool | None:
    """Whether the replay's clock is recorded time: ``True`` when every
    scanpath has all its own onsets, ``False`` when each one has estimated
    onsets, ``None`` for a mix — or nothing to play."""
    flags = {bool(s["recorded_clock"]) for s in specs}
    return flags.pop() if len(flags) == 1 else None


def _end_to_end(specs: Iterable[Mapping[str, Any]]) -> bool:
    """Whether every scanpath's fixations play one right after the other, so
    the replay's span is their summed fixation time."""
    return all(
        "recorded_onsets" in s
        and not s["recorded_onsets"].any()
        and not s["fixation_gap_ms"]
        for s in specs
    )


# The replay's clock: every HTML surface (`tabs._true_scale_plot_html`,
# `tabs._animation_html`, `api.save_figure`) embeds `assets/replay/player.js`,
# which shows whichever frame the wall clock has reached, reading the frame
# times, the speed and the autoplay intent off `fig.layout.meta`, where
# `make_scanpath_animation` stamps them. The file says why Plotly's own ▶ Play
# cannot keep time.
_AUTOPLAY_META_FLAG = "scanpath_autoplay"
_REPLAY_META_TIMES = "scanpath_frame_times_ms"
_REPLAY_META_SPEED = "scanpath_playback_speed"
# Set only on an HTML page's copy of the layout (`replay_page`): the height
# in px of the toolbar the player draws in place of the figure's own controls.
_REPLAY_META_TOOLBAR = "scanpath_toolbar"
_REPLAY_META_BAND = "scanpath_transport"

_REPLAY_PLAYER_JS = js_assets.read("replay/player.js").replace(
    "__FRAME_AT_TIME__", replay_frames.FRAME_AT_JS
)


def animation_player_post_script(fig: go.Figure | dict[str, Any]) -> str | None:
    """The replay player for an animated scanpath, or ``None`` if there is none.

    Pass it to ``fig.to_html(post_script=…)`` / ``write_html(post_script=…)``
    (with ``auto_play=False``) for any figure :func:`make_scanpath_animation`
    built — or its ``to_dict()``; ``None`` — for a static figure, or a replay
    with no frames — is what those calls take for "no script".

    The player keeps the replay on the wall clock: at every display tick it
    shows the last frame whose reading time ``elapsed × playback_speed`` has
    reached, so a replay takes ``reading span / playback_speed`` exactly — a slow
    tick skips frames instead of pushing every later one back — and a background
    tab pauses it. It takes the ▶ Play button over (the button's own command is
    switched off with ``execute: false``, Plotly's hook for exactly this, and the
    click still arrives as ``plotly_buttonclicked``); Pause, Restart and the time
    slider keep their own commands, and any of them stops the clock. Autoplay
    starts it on load, from the first frame, unless the page asks for reduced
    motion (``prefers-reduced-motion``).

    On a page :func:`replay_page` wrote, the figure's own controls are hidden
    and the player draws a one-row toolbar (``REPLAY_TOOLBAR_PX`` tall) above
    the figure instead: ▶ Play, ⏸ Pause, ⟲ Restart, a time slider and the
    readout, with the figure's own labels. It goes in the element with id
    ``<plot id>-transport`` when the page has one, else straight above the plot.

    The player waits for Plotly and either the page's on-demand frame reader
    or the named frames attached after ``newPlot`` by a plain Plotly export.

    Without the script — ``fig.show()``, or a plain ``write_html`` — the figure
    still plays on Plotly's own queue, at the frame duration the ▶ Play button
    carries.
    """
    if isinstance(fig, dict):  # a figure's `to_dict()`
        meta = (fig.get("layout") or {}).get("meta")
    else:
        meta = getattr(fig.layout, "meta", None)
    if not isinstance(meta, dict) or not meta.get(_REPLAY_META_TIMES):
        return None
    return _REPLAY_PLAYER_JS


# The replay's frames, as its HTML page carries them. Every frame
# restates every animated trace at full length, ~33 KB a
# frame however little changed, so a 2,001-frame replay would be a 66 MB page.
# The page instead carries frame 0 whole and the changes after it
# (`pack_replay_frames`), which `assets/replay/frames.js` decodes; the file
# documents the delta nodes.
_PACKED_FRAMES_TOKEN = "__SCANPATH_PACKED_FRAMES__"
_REPLAY_FRAMES_JS = js_assets.read("replay/frames.js")

_ABSENT = object()


def _same_value(a: object, b: Any) -> bool:  # noqa: ANN401 — read as `a`'s type once that matches
    """Whether two figure values serialize to the same JSON value.

    Strict where JSON is: ``True`` is not ``1``. Errs towards *different* —
    a value judged different is merely carried again, never lost.
    """
    if type(a) is not type(b):
        return False
    if isinstance(a, np.ndarray):
        return _same_array(a, b)
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_same_value(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)):
        return _same_sequence(a, b)
    try:
        same = bool(a == b)
    except (TypeError, ValueError):
        return False
    return same and (not isinstance(a, float) or a != 0.0 or _same_sign(a, b))


def _same_array(a: np.ndarray, b: np.ndarray) -> bool:
    """`_same_value` for two arrays: dtype and shape, then the bytes, or each
    element for an object array."""
    if a.dtype != b.dtype or a.shape != b.shape:
        return False
    if a.dtype.hasobject:
        return _same_value(a.tolist(), b.tolist())
    return a.tobytes() == b.tobytes()


def _same_sequence(
    a: list[Any] | tuple[Any, ...], b: list[Any] | tuple[Any, ...]
) -> bool:
    """`_same_value` for two lists or two tuples, element by element."""
    if _sequence_differs(a, b):
        return False
    kinds = list(map(type, a))
    if kinds != list(map(type, b)):
        return False
    kind_set = set(kinds)
    if any(k in (list, tuple, dict, np.ndarray) for k in kind_set):
        return all(_same_value(x, y) for x, y in zip(a, b))
    # `==` holds -0.0 equal to 0.0, which JSON writes apart. Only an array
    # holding a zero pays for the sign check.
    if any(issubclass(k, float) for k in kind_set) and 0.0 in a:
        return all(
            not isinstance(x, float) or x != 0.0 or _same_sign(x, y)
            for x, y in zip(a, b)
        )
    return True


def _sequence_differs(
    a: list[Any] | tuple[Any, ...], b: list[Any] | tuple[Any, ...]
) -> bool:
    """Whether two sequences' lengths or Python `!=` already tell them apart; an
    element without a truth value leaves an ndarray inside undecided, and makes
    anything else (`pd.NA`) different."""
    if len(a) != len(b):
        return True
    try:
        if a != b:  # C speed for the common case: plain numbers and strings
            return True
    except ValueError:  # an ndarray inside: no truth value
        pass
    except TypeError:  # `pd.NA` against anything else: no truth value either
        return True
    return False


def _same_sign(a: float, b: float) -> bool:
    return math.copysign(1.0, a) == math.copysign(1.0, b)


def _frame_delta(prev: object, cur: object) -> list[Any] | None:
    """``cur`` as a change to ``prev`` — the delta node `_REPLAY_FRAMES_JS` applies."""
    if isinstance(cur, dict) and isinstance(prev, dict):
        changed = {}
        for key, value in cur.items():
            node = _frame_delta(prev.get(key, _ABSENT), value)
            if node is not None:
                changed[key] = node
        dropped = [key for key in prev if key not in cur]
        if dropped:
            return [1, changed, dropped]
        return [1, changed] if changed else None
    if prev is not _ABSENT and _same_value(prev, cur):
        return None
    if isinstance(cur, list) and isinstance(prev, list) and len(cur) == len(prev):
        slots = [i for i, (a, b) in enumerate(zip(prev, cur)) if not _same_value(a, b)]
        # A patch costs an index per slot; past half the array, restate it.
        if 2 * len(slots) < len(cur):
            return [2, slots, [cur[i] for i in slots]]
    return [0, cur]


def pack_replay_frames(frames: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Delta-encode a replay's frames for `_REPLAY_FRAMES_JS`.

    ``frames`` are the figure's ``to_dict()["frames"]`` (or the same as plain
    JSON values). Each packed frame keeps its own keys (``name``, ``traces``, …)
    and replaces ``data`` with ``p``: one delta node per trace against that
    trace's state in the frame before — the trace index is ``traces[i]``, or
    ``i`` without it. Frame 0 has no frame before it, so it is carried whole.
    Values are carried as they are, so serializing the result the way
    ``to_html`` serializes frames (``to_json_plotly``) writes each exactly as
    the frames would have.
    """
    state: dict[Any, Any] = {}
    packed = []
    for frame in frames:
        data = frame.get("data")
        # A frame whose `data` is null keeps it as it was.
        out = {k: v for k, v in frame.items() if k != "data" or data is None}
        if data is not None:
            traces = frame.get("traces")
            nodes = []
            for i, trace in enumerate(data):
                slot = traces[i] if traces is not None else i
                nodes.append(_frame_delta(state.get(slot, _ABSENT), trace))
                state[slot] = trace
            out["p"] = nodes
        packed.append(out)
    return packed


def replay_page(
    fig: go.Figure | dict[str, Any], *, toolbar: bool = True
) -> tuple[dict[str, Any], str] | None:
    """A replay as its HTML page carries it: ``(figure dict, post_script)``.

    The dict is the figure without its ``frames``. The browser builds the requested
    frame from fixation onsets or :func:`pack_replay_frames`' deltas and runs
    :func:`animation_player_post_script`'s player — a 2,001-frame replay's page
    is under 1 MB rather than 66 MB. Serialize the dict with
    ``to_html(…, validate=False, post_script=script)``; ``auto_play`` does not
    matter, since plotly.py sees no frames. ``fig`` may be a figure or its
    ``to_dict()``, which is not modified. ``None`` for a figure with no player (a
    static figure, or a replay with no frames): serialize that one as it is.

    With ``toolbar`` (the default) the figure's own transport controls are
    hidden and their band above the plot taken back — the page's figure is
    :func:`replay_page_box`'s size, the static figure's — and the player draws
    its compact toolbar above the figure in their place. ``toolbar=False``
    keeps the figure's own controls, drawn by Plotly.

    The figure itself keeps its frames and its controls: `api.animate_scanpath`,
    the GIF/MP4 export and ``fig.show()`` use them as they are.
    """
    player = animation_player_post_script(fig)
    if player is None:
        return None
    if not isinstance(fig, dict) and not fig.frames:
        return None
    fig_dict = fig if isinstance(fig, dict) else fig.to_dict()
    frames = fig_dict.get("frames") or []
    if not frames:
        return None
    layout = fig_dict.get("layout") or {}
    if toolbar:
        fig_dict = {**fig_dict, "layout": _toolbar_layout(layout)}
    compact = (layout.get("meta") or {}).get(replay_frames.COMPACT)
    if not compact and any(
        frame.get("baseframe") or not _packable(frame) for frame in frames
    ):
        # Plotly resolves inherited frames and non-list trace indices itself.
        return fig_dict, player
    if not (fig_dict["layout"].get("meta") or {}).get(_REPLAY_META_TOOLBAR):
        # The native controls emit their click/seek events. The player draws
        # the requested frame; Plotly has no list of named frames to animate.
        layout = dict(fig_dict["layout"])
        for group, field in (("updatemenus", "buttons"), ("sliders", "steps")):
            layout[group] = [
                {
                    **item,
                    field: [
                        {**control, "execute": False} for control in item.get(field, [])
                    ],
                }
                for item in layout.get(group, [])
            ]
        fig_dict = {**fig_dict, "layout": layout}
    if compact:
        from plotly.io.json import to_json_plotly

        terminal = _script_json(to_json_plotly(frames[0]))
        script = f"document.getElementById('{{plot_id}}')._spsTerminal = {terminal};"
        return {
            k: v for k, v in fig_dict.items() if k != "frames"
        }, script + "\n" + player
    page = {key: value for key, value in fig_dict.items() if key != "frames"}
    return page, _packed_frames_script(frames) + "\n" + player


def _toolbar_layout(layout: Mapping[str, Any] | None) -> dict[str, Any]:
    """``layout`` for a page whose player draws the toolbar: the figure's own
    controls hidden — still there for the player to read their labels — their
    band taken back, and the toolbar's height on ``meta``. A copy; nested values
    are shared, and only the ones that change are copied."""
    layout = dict(layout or {})
    margin_px, height_px = _transport_band(layout)
    if not margin_px and not height_px:
        return layout
    for key in ("updatemenus", "sliders"):
        layout[key] = [{**item, "visible": False} for item in layout.get(key) or ()]
    margin = dict(layout.get("margin") or {})
    margin["t"] = _px_like(margin.get("t"), float(margin.get("t") or 0) - margin_px)
    layout["margin"] = margin
    if layout.get("height"):
        height = layout["height"]
        layout["height"] = _px_like(height, float(height) - height_px)
    layout["meta"] = {
        **(layout.get("meta") or {}),
        _REPLAY_META_TOOLBAR: REPLAY_TOOLBAR_PX,
    }
    return layout


def _px_like(original: object, value: float) -> float:
    """``value`` as an ``int`` when ``original`` was one and it is whole."""
    if isinstance(original, int) and float(value).is_integer():
        return int(value)
    return value


def replay_page_box(fig: go.Figure | dict[str, Any]) -> tuple[int, int, int]:
    """``(width, height, toolbar)`` in px of ``fig`` on its HTML page.

    For a replay :func:`replay_page` draws with its toolbar, the figure without
    its own controls' band and the toolbar's height; for anything else, the
    figure's own size and 0. ``fig`` may be a figure or its ``to_dict()``."""
    if isinstance(fig, dict):
        layout = fig.get("layout") or {}
        frames = fig.get("frames")
        width, height = layout.get("width"), layout.get("height")
    else:
        layout, frames = fig.layout, fig.frames
        width, height = layout.width, layout.height
    width, height = int(width or 900), int(height or 600)
    if not frames or animation_player_post_script(fig) is None:
        return width, height, 0
    _margin_px, height_px = _transport_band(layout)
    if not height_px:
        return width, height, 0
    return width, round(height - height_px), REPLAY_TOOLBAR_PX


def _packable(frame: Mapping[str, Any]) -> bool:
    """Whether `pack_replay_frames` can address ``frame``'s traces by index."""
    data = frame.get("data")
    traces = frame.get("traces")
    if data is not None and not isinstance(data, (list, tuple)):
        return False
    return traces is None or (
        isinstance(traces, (list, tuple))
        and all(isinstance(i, int) and not isinstance(i, bool) for i in traces)
    )


def _packed_frames_script(frames: Sequence[Mapping[str, Any]]) -> str:
    """`_REPLAY_FRAMES_JS` carrying ``frames``, packed."""
    from plotly.io.json import to_json_plotly

    packed = _script_json(to_json_plotly(pack_replay_frames(frames)))
    return _REPLAY_FRAMES_JS.replace(_PACKED_FRAMES_TOKEN, packed)


def _script_json(value: str) -> str:
    # Inside a <script>: no `<` may close it, and plotly.py substitutes
    # `{plot_id}` across the whole script — both only ever occur inside a JSON
    # string, where the escapes decode to the same text.
    return value.replace("<", "\\u003c").replace("{plot_id}", "\\u007bplot_id}")


def animation_clip_frame_ms(fig: go.Figure) -> float | None:
    """How long a GIF/MP4 of ``fig`` holds each frame to last as long as its replay.

    The replay takes ``reading span / playback_speed`` — its last frame's
    reading time over the speed stamped on ``layout.meta`` — and a clip spreads
    that evenly over the frames. ``None`` for a figure
    :func:`make_scanpath_animation` didn't build."""
    meta = getattr(fig.layout, "meta", None)
    if not isinstance(meta, dict):
        return None
    times = meta.get(_REPLAY_META_TIMES)
    speed = meta.get(_REPLAY_META_SPEED)
    if not times or not speed or speed <= 0:
        return None
    if len(times) == 1:
        return float(_ANIM_MIN_FRAME_MS)
    return float(times[-1]) / float(speed) / len(times)


def _replay_terminal(traces: list[Any], indices: list[Any]) -> dict[str, Any]:
    """The replay's last frame, every animated trace drawn in full.

    Validated once, here: Plotly's coercions (a trace's ``type``, a named
    colorscale spelled out) then ride into every frame derived from it, and the
    frames need no validation of their own (`_set_replay_frames`).
    """
    return go.Frame(data=traces, traces=indices, name="terminal").to_plotly_json()


def _set_replay_frames(fig: go.Figure, frames: Sequence[dict[str, Any]]) -> None:
    """Give ``fig`` its replay ``frames`` without Plotly validating them again.

    A replay restates every animated trace at full length on each of its
    hundreds of frames, and ``fig.frames = …`` validates every element of every
    array: most of a replay's build time. Each frame is derived from the
    terminal frame, validated once, and changes only positions, sizes, colours
    and opacities, so validating it again changes nothing, which
    ``tests/test_plots.py`` pins by assigning the frames through Plotly's own
    setter and comparing the figure's JSON. Plotly's ``_validate=False`` reaches
    a figure's data and layout but not its frames, so each frame is built with
    it and the list is set on the figure itself. Each frame's traces are
    parented as Plotly parents a validated frame's, so ``fig.frames[k].data[i]``
    reads each frame's traces, and validation is back on for later edits.

    The frames were built sharing what they have in common, and a figure handed
    to a script must take an edit to one frame without it reaching the next, as
    Plotly's own copies do: each frame gets its own copy, by a pickle round trip,
    which copies plain lists and dicts several times faster than
    ``copy.deepcopy``. Should Plotly keep its frames elsewhere, its own setter
    takes them.
    """
    validator = ValidatorCache.get_validator("frame", "data")
    built = []
    for shared in frames:
        spec = pickle.loads(pickle.dumps(shared, protocol=pickle.HIGHEST_PROTOCOL))
        frame = go.Frame(spec, _validate=False)
        frame._compound_array_props["data"] = [
            validator.get_trace_class(trace.get("type", "scatter"))(_parent=frame)
            for trace in spec.get("data") or ()
        ]
        frame._validate = True
        built.append(frame)
    fig._frame_objs = built
    if len(fig.frames) != len(built):
        fig.frames = list(frames)


def replay_figure(figure: Mapping[str, Any]) -> go.Figure:
    """A replay's ``to_dict()`` (or `replay_frames.expand_figure`'s) as a figure.

    ``go.Figure(figure)``, but the frames, all derived from the replay's
    validated terminal frame, are set by `_set_replay_frames` rather than
    validated again: at 2,000 frames that validation takes seconds."""
    rest = {key: value for key, value in figure.items() if key != "frames"}
    fig = go.Figure(rest)
    _set_replay_frames(fig, figure.get("frames") or ())
    return fig


def _replay_clock_meta(
    frame_times: Sequence[float], playback_speed: float, *, autoplay: bool
) -> dict[str, Any]:
    """The replay's ``layout.meta``: the clock the player reads, and autoplay."""
    return {
        _AUTOPLAY_META_FLAG: bool(autoplay and frame_times),
        _REPLAY_META_TIMES: frame_times,
        _REPLAY_META_SPEED: float(playback_speed),
    }


def set_replay_clock(
    fig: go.Figure, frame_step_ms: float, *, playback_speed: float, autoplay: bool
) -> None:
    """Re-time a replay in place: a new playback speed and autoplay, same frames.

    The frames depend on neither; only ▶ Play's own frame duration and the
    clock on ``layout.meta`` do, so the app builds a replay once
    and stamps these onto the copy each cache hit returns. ``frame_step_ms`` is
    the exact grid step :func:`build_scanpath_replay` returned with the figure —
    the rounded frame times on ``layout.meta`` could truncate Play's duration to
    a different whole millisecond. The result is byte-identical to building the
    replay at that speed and autoplay. Only the clock's keys change: anything
    else on ``layout.meta`` (the Illustration label's) stays where it is.
    """
    meta = fig.layout.meta if isinstance(fig.layout.meta, dict) else {}
    times = list(meta.get(_REPLAY_META_TIMES) or [])
    if times:
        fig.layout.updatemenus = _animation_play_buttons(
            _anim_frame_duration_ms(frame_step_ms, playback_speed)
        )
    fig.layout.meta = {
        **meta,
        **_replay_clock_meta(times, playback_speed, autoplay=autoplay),
    }


#: The replay's transport controls are app chrome, drawn in the app's font.
_REPLAY_UI_FONT = APP_THEME["font"]


def _animation_play_buttons(frame_duration: float) -> list[dict[str, Any]]:
    """Play / Pause / Restart buttons.

    Each carries a ``name`` the replay player looks for: on every HTML surface
    :func:`animation_player_post_script` takes ▶ Play over and runs the frames on
    the wall clock, so Play's own ``frame_duration`` drives only a
    figure shown without it (``fig.show()``).

    Frames step with ``redraw=False``: every animated trace is full length with
    not-yet-reached fixations masked to ``None``, so
    advancing a frame only changes point positions — Plotly updates just those
    few traces instead of redrawing the whole figure (the static word boxes +
    labels) every frame. A full redraw of the scanpath figure costs ~50 ms, which
    on a long trial dwarfs the per-frame budget. Transitions are 0 so frames snap
    into place (no tweening), and the constant array length means a new
    fixation/number appears on its mark instead of gliding in from the corner.
    """
    return [
        dict(
            type="buttons",
            showactive=False,
            # A horizontal row above the plot. The scrubber shares this top
            # transport band to keep playback controls together.
            direction="right",
            y=1.0,
            x=0.0,
            xanchor="left",
            yanchor="bottom",
            pad=dict(b=12, l=8),
            # The app's font, not the figure's (often a monospace
            # stimulus font), so the buttons read as the app's own.
            font=dict(family=_REPLAY_UI_FONT),
            buttons=[
                dict(
                    label="▶ Play",
                    name="play",
                    method="animate",
                    args=[
                        None,
                        dict(
                            frame=dict(duration=frame_duration, redraw=False),
                            fromcurrent=True,
                            transition=dict(duration=0),
                        ),
                    ],
                ),
                dict(
                    label="⏸ Pause",
                    name="pause",
                    method="animate",
                    args=[
                        [None],
                        dict(
                            frame=dict(duration=0, redraw=False),
                            mode="immediate",
                            transition=dict(duration=0),
                        ),
                    ],
                ),
                dict(
                    label="⟲ Restart",
                    name="restart",
                    method="animate",
                    args=[
                        ["0"],
                        dict(
                            frame=dict(duration=0, redraw=True),
                            mode="immediate",
                            transition=dict(duration=0),
                        ),
                    ],
                ),
            ],
        )
    ]


# The replay readout's name for its clock: a trial's own time only when
# the data recorded the onsets. An exported replay carries no other note, so
# the readout itself says when any of them is estimated.
_REPLAY_CLOCK_PREFIX = {
    True: "Trial time ",
    False: "Estimated time ",
    None: "Partly estimated time ",
}


def replay_readout_color(background: str | None) -> str:
    """The time readout's color, in a replay and in a movie of it."""
    return FONT_COLOR_ON_DARK if _is_dark(background) else "#444"


def _animation_time_slider(
    frame_times: Sequence[float],
    total_ms: float,
    *,
    recorded_clock: bool | None = True,
    scope: str = "Trial",
    background: str | None = None,
) -> list[dict[str, Any]]:
    """Linear time-scrubber slider, its readout legible on ``background``.

    Frame times sit on a uniform grid, so the handle moves linearly through
    reading time. Each step's label is **"elapsed / total s"** (e.g. "1.2 /
    30.0s"), surfaced in the single ``currentvalue`` readout — meaningful for any
    number of overlaid scanpaths, unlike a fixation index. A long reading would
    render a wall of overlapping numbers if every step drew a tick + label, so the
    per-step tick ruler (``ticklen``/``minorticklen`` = 0) and per-step labels
    (transparent ``font``) are hidden; the readout is the one time display.
    """
    total_s = total_ms / 1000.0
    prefix = _REPLAY_CLOCK_PREFIX[recorded_clock]
    if recorded_clock:
        prefix = f"{scope} time "
    return [
        dict(
            active=0,
            # Share the top transport band with Play / Pause / Restart.
            yanchor="bottom",
            xanchor="left",
            ticklen=0,
            minorticklen=0,
            # Per-step labels feed the readout but must not pile up under the
            # track, so draw them fully transparent.
            font=dict(color="rgba(0,0,0,0)"),
            currentvalue=dict(
                font=dict(
                    size=14,
                    color=replay_readout_color(background),
                    family=_REPLAY_UI_FONT,
                ),
                # The trial's own clock, first fixation onward —
                # or, without onsets, what stands in for it.
                prefix=prefix,
                visible=True,
                xanchor="right",
            ),
            transition=dict(duration=0),
            pad=dict(b=12),
            len=0.6,
            x=0.38,
            y=1.0,
            steps=[
                dict(
                    args=[
                        [str(k)],
                        dict(
                            frame=dict(duration=0, redraw=True),
                            mode="immediate",
                            transition=dict(duration=0),
                        ),
                    ],
                    label=f"{frame_times[k] / 1000:.1f} / {total_s:.1f} s",
                    method="animate",
                )
                for k in range(len(frame_times))
            ],
        )
    ]


def _replay_colors(
    specs: list[dict[str, Any]],
    words: pd.DataFrame,
    settings: FigureSettings,
    *,
    dual: bool,
) -> tuple[list[Any], str]:
    """Resolve each trail's fill and its legend before revealing any fixation.

    A co-replay shares its palette and numeric range across readings. On a lone
    replay the figure's uniform colour, when supplied, is the trail colour.
    """
    for spec in specs:
        spec.update(marker_colors=None, marker_extra={})
    field = None if settings.color_by == UNIFORM_COLOR_FIELD else settings.color_by
    by_line = settings.color_by_line or field == "line"
    title = field or ""
    if not specs or not settings.show_fixations or not (field or by_line):
        return [], title
    vocabulary = _color_vocabulary(settings, field, color_by_line=by_line)
    if dual:
        fill = _co_replay_fill(
            specs, field, by_line=by_line, vocabulary=vocabulary, title=title
        )
    else:
        fill = _lone_replay_fill(
            specs[0], words, settings, vocabulary=vocabulary, title=title
        )
    if not isinstance(fill, _NumericFill):
        return fill
    values, field, title = fill
    limits = settings.fixation_color_range or (float(values.min()), float(values.max()))
    for i, spec in enumerate(specs):
        spec["marker_colors"] = list(spec["ordered"][field])
        bar = (
            _colorbar_style(settings, "fixation")
            if settings.show_fixation_colorbar and i == 0
            else None
        )
        spec["marker_extra"] = _fixation_scale(settings, title, limits, bar)
    return [], title


class _NumericFill(NamedTuple):
    """A replay's fixations coloured on a scale: the values the range spans, the
    column each trail reads, and the colour bar's title."""

    values: pd.Series
    field: str
    title: str


def _co_replay_fill(
    specs: list[dict[str, Any]],
    field: str | None,
    *,
    by_line: bool,
    vocabulary: tuple[str, ...] | None,
    title: str,
) -> tuple[list[Any], str] | _NumericFill:
    """A co-replay's category fills, one palette across readings, with their
    ``(legend, title)``; or the numeric values its shared colour scale spans."""
    labels = [
        _fixation_category_labels(
            s["ordered"], s["words"], field, color_by_line=by_line
        )
        for s in specs
    ]
    colors, legend = _shared_category_colors(
        labels, avoid=[s["color"] for s in specs], vocabulary=vocabulary
    )
    if legend:
        for spec, fill in zip(specs, colors):
            if fill is not None:
                spec["marker_colors"] = fill
        return legend, "line" if by_line else title
    if not field or not all(
        field in s["ordered"] and pd.api.types.is_numeric_dtype(s["ordered"][field])
        for s in specs
    ):
        return [], title
    values = pd.concat([s["ordered"][field] for s in specs])
    if not values.notna().any():
        return [], title
    return _NumericFill(values, field, title)


def _lone_replay_fill(
    spec: dict[str, Any],
    words: pd.DataFrame,
    settings: FigureSettings,
    *,
    vocabulary: tuple[str, ...] | None,
    title: str,
) -> tuple[list[Any], str] | _NumericFill:
    """A lone replay's category fill with its ``(legend, title)``, as the static
    figure colours it; or the numeric values its colour scale spans."""
    color = _fixation_color(spec["ordered"], words, settings, snapped=False)
    if color.values is None:
        return [], title
    if not color.numeric:
        colors, legend = _shared_category_colors([color.values], vocabulary=vocabulary)
        spec["marker_colors"] = colors[0]
        return legend, color.label
    return _NumericFill(color.values, color.label, color.label)


def _add_replay_trail(
    layers: _ReplayLayers,
    spec: dict[str, Any],
    x: list[Any],
    y: list[Any],
    settings: FigureSettings,
    *,
    dual: bool,
    own_entries: bool,
) -> None:
    """The fixation trail and its order labels share a reveal, including glyph outlines."""
    style = spec["style"]
    fill = spec["marker_colors"]
    marker = spec["marker"] = _styled_fixation_marker(
        settings,
        list(spec["sizes"]),
        spec["color"] if fill is None else fill,
        side_color=spec["color"] if dual and fill is not None else None,
        opacity=style["fixation_opacity"] if dual else settings.fixation_opacity,
        hollow=style["hollow_fixations"] if dual else settings.hollow_fixations,
        **spec["marker_extra"],
    )
    fields = settings.fixation_hover_fields
    customdata, hover = _hover_payload(
        spec["ordered"],
        list(DEFAULT_FIXATION_HOVER_FIELDS) if fields is None else list(fields),
        fixation=True,
        words=spec["words"],
    )
    label = spec["label"]
    legend: dict[str, Any] = dict(
        name=label,
        meta=_publication_events(
            spec["ordered"],
            spatial=True,
            side=COMPARE_SIDE_LETTERS[spec["side"]] if dual else "",
            fixation_gap_ms=spec["fixation_gap_ms"],
        ),
        showlegend=dual and settings.show_legend and not own_entries,
        hovertemplate=(label + "<br>" if dual else "") + hover,
    )
    glyph = FIXATION_GLYPH_SYMBOLS.get(settings.fixation_symbol or "")
    if glyph:
        trails = _glyph_layer_traces(
            x, y, _glyph_layers(marker, glyph, len(x)), make=dict, customdata=customdata
        )
    else:
        trails = [
            dict(
                x=x,
                y=y,
                mode="markers",
                marker=marker,
                text=spec["order_text"],
                customdata=customdata,
            )
        ]
    for i, trace in enumerate(trails):
        top = legend if i == len(trails) - 1 else {}
        spec["idx_trails"].append(layers.add(trace, legendgroup=label, **top))
    if settings.show_fixation_index:
        spec["idx_order"] = layers.add(
            dict(
                x=x,
                y=y,
                mode="text",
                text=spec["order_text"],
                textfont=dict(
                    color=spec["text_color"],
                    size=settings.fixation_index_font_size,
                    family=settings.font_family or FONT_FAMILY,
                ),
                textposition=_order_textposition(settings.fixation_index_position),
            ),
            showlegend=False,
            legendgroup=label,
            meta={"scanpath_layer": "fixations", "scanpath_role": "number"},
            hoverinfo="skip",
        )


def _add_replay_track(
    layers: _ReplayLayers,
    spec: dict[str, Any],
    settings: FigureSettings,
    *,
    dual: bool,
    own_entries: bool,
) -> None:
    """Register one reading's trail, saccades, current fixation and flag overlays, in draw order."""
    ordered = spec["ordered"]
    x, y = ordered["x"].tolist(), ordered["y"].tolist()
    label, style = spec["label"], spec["style"]
    spec.update(
        order_text=_fixation_order_labels(ordered),
        text_color=spec["color"] if dual else settings.fixation_index_font_color,
        idx_trails=[],
        idx_order=None,
        idx_sac=None,
        idx_arrow=None,
        arrow_seg=[],
        idx_curr=None,
        idx_flags=[],
    )
    if settings.show_fixations:
        _add_replay_trail(
            layers, spec, x, y, settings, dual=dual, own_entries=own_entries
        )
    if settings.show_saccades:
        color = style["saccade_color"] if dual else settings.saccade_color
        line = (
            dict(color=color, width=style["saccade_width"], dash=style["saccade_style"])
            if dual
            else _saccade_line(color, settings)
        )
        show_label = dual and settings.show_legend and not settings.show_fixations
        sx, sy = _ordered_saccade_segments(x, y, None)
        common: dict[str, Any] = dict(
            opacity=replay_saccade_opacity(settings),
            meta="saccades",
            legendgroup=label,
            hoverinfo="skip",
        )
        spec["idx_sac"] = layers.add(
            dict(x=sx, y=sy, mode="lines", line=line),
            visible=0,
            name=label if show_label else "saccades",
            showlegend=show_label,
            **common,
        )
        if settings.show_saccade_arrows:
            at_end = None
            if settings.saccade_arrow_position == "End":
                radii: dict[Any, float] = {}
                if settings.show_fixations:
                    outline = spec["marker"]["line"]["width"]
                    radii = _landing_radii(ordered, ordered, spec["sizes"], outline)
                at_end = _EndArrows(radii, settings.saccade_arrow_size)
            heads, spec["arrow_seg"] = _saccade_arrow_rows(
                ordered, "x", "y", at_end=at_end
            )
            if heads.x:
                spec["idx_arrow"] = layers.add(
                    dict(x=heads.x, y=heads.y, mode="markers"),
                    visible=0,
                    marker=_arrow_marker(heads, color, settings),
                    name="saccade direction",
                    showlegend=False,
                    **common,
                )
    if not settings.show_fixations:
        return
    current = dict(
        color=CURRENT_FIX_COLOR,
        line=dict(
            color=spec["color"] if dual else CURRENT_FIX_OUTLINE,
            width=2.5 if dual else 2,
        ),
    )
    spec["idx_curr"] = layers.add(
        dict(
            x=x[-1:],
            y=y[-1:],
            mode="markers",
            marker=dict(size=[float(spec["sizes"][-1]) + 8], **current),
        ),
        initial=dict(
            x=x[:1], y=y[:1], marker=dict(size=[float(spec["sizes"][0]) + 8], **current)
        ),
        showlegend=False,
        legendgroup=label,
        meta={"scanpath_layer": "fixations", "scanpath_role": "current"},
        hoverinfo="skip",
    )
    masks = _fixation_flag_masks(
        ordered, spec["words"], spec["flags"], modes=("Highlight",)
    )
    for category, mask in masks.items():
        hit = mask.to_numpy()
        if not hit.any():
            continue
        flag = FIXATION_FLAG_CATEGORIES[category].label
        spec["idx_flags"].append(
            layers.add(
                dict(
                    x=[v if keep else None for v, keep in zip(x, hit)],
                    y=[v if keep else None for v, keep in zip(y, hit)],
                    mode="markers",
                    marker=_flag_marker(spec["flags"][category], spec["sizes"]),
                ),
                name=f"{label} · {flag}" if dual else flag,
                meta={"scanpath_layer": "fixations", "scanpath_role": "highlight"},
                legendgroup=label,
                showlegend=True,
                hovertemplate=f"{flag} fixation<br>x %{{x:.0f}}, y %{{y:.0f}}<extra></extra>",
            )
        )


def _render_scanpath_animation(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    *,
    settings: FigureSettings,
    compact: bool | None = None,
    raw_gaze: pd.DataFrame | None = None,
    raw_gaze_b: pd.DataFrame | None = None,
    fixations_b: pd.DataFrame | None = None,
    words_b: pd.DataFrame | None = None,
    fixations_extra: Sequence[pd.DataFrame | None] = (),
    words_extra: Sequence[pd.DataFrame | None] = (),
) -> tuple[go.Figure, float]:
    """Frame-by-frame scanpath replay on a real reading-time clock.

    Returns the figure and the exact grid step its frames sit on, which
    :func:`set_replay_clock` needs to re-time it.

    Pass ``fixations_b`` (and optionally ``words_b``) to overlay a SECOND
    scanpath animated on the same clock, and ``fixations_extra`` /
    ``words_extra`` for a third and fourth (C, D), each read as B is and styled
    by the ``*_extra`` settings. Every scanpath is rebased to its first
    fixation's ``timestamp_ms``, so they share *real reading time* including the
    saccade/blink gaps between fixations; the frames sit on one uniform time
    grid across all scanpaths (:func:`_anim_timeline`), and the shorter reading
    finishes first and holds while the longer keeps going. The wall-clock player
    every HTML surface embeds (:func:`animation_player_post_script`) shows each
    frame once its reading time over ``playback_speed`` has elapsed, so the
    whole replay takes
    ``reading_span / playback_speed`` — exactly the ``playback_ms``
    :func:`animation_timeline_summary` reports (and the side panel quotes).

    With two scanpaths each trail wears its own style — ``style_a`` /
    ``style_b``, resolved exactly as :func:`make_comparison_figure` resolves
    them (colour, size range, opacity, hollow markers and the saccade line's
    colour, dash and width; the comparison palette where a style names none) —
    order numbers are tinted per-scanpath, and an optional A/B legend
    (``show_legend``) names them; word boxes/labels come from
    ``words`` (scanpath A), so the overlay is meaningful for two readings of the
    same text. With one scanpath it is the single replay (order numbers honour
    ``fixation_index_font_color``, no legend).

    The single replay honours the same fixation-colouring options as
    :func:`make_scanpath_figure`: ``color_by`` (numeric → ``fixation_colorscale``
    pinned to the whole trial's range so colours stay stable as the trail grows,
    categorical → discrete palette + legend), ``color_by_line``, and an optional
    colorbar (styled by the ``fixation_colorbar_*`` settings, like the static
    figure). The dual overlay
    colours as :func:`make_comparison_figure` does: the metric (on one range
    shared by both readings) or one shared category→colour mapping fills the
    markers, and each reading's flat A/B colour becomes its marker outline.

    The static figure's word-label, arrow and flag options apply here too:

    - ``highlight_style`` colors or underlines the words flagged by
      ``highlight_column``, or draws a border around the span.
    - ``show_saccade_arrows`` adds the direction arrowheads, each revealed with
      the saccade it belongs to rather than all at frame zero;
    - ``fixation_flags`` applies the fixation-flag classification
      (:func:`_fixation_flag_masks`): *Hide* drops those fixations from the
      replay entirely, *Highlight* overlays them in their flag marker as the
      replay reaches them.

    ``layout.meta`` carries the replay's clock (each frame's reading time and the
    speed) and, with ``autoplay`` (default on), the intent to start on
    load *at the configured playback speed*; the player reads both. The figure
    itself is always built paused — autoplay is the embedder's to start.
    """
    show_fixations = settings.show_fixations
    show_saccades = settings.show_saccades
    fade = settings.fade_fixations and show_fixations
    # Every scanpath's frames, A first; C's and D's samples are not replayed.
    all_fixations: list[pd.DataFrame | None] = [
        fixations,
        fixations_b,
        *fixations_extra,
    ]
    count = len(all_fixations)
    all_words: list[pd.DataFrame | None] = [
        words,
        words_b,
        *(_extra_entry(words_extra, idx) for idx in range(2, count)),
    ]
    labels = _replay_labels(settings, count)
    fig = go.Figure()
    layers = _ReplayLayers(fig)
    font_settings = _figure_font(settings)

    samples = [raw_gaze, raw_gaze_b, *([None] * (count - 2))]
    follow_words = (
        settings.highlight_current_word
        and settings.show_text
        and not settings.redact_text
    )
    if not (show_fixations or show_saccades or follow_words):
        # Only a spotlight still reads the fixations, where no samples play.
        all_fixations = [
            f if f is None or (settings.gaze_spotlight and gaze is None) else f.iloc[:0]
            for f, gaze in zip(all_fixations, samples)
        ]
    view = _replay_view(all_fixations, all_words, samples, settings)
    stimulus_words = _replay_stimulus_words(
        words, all_fixations, all_words, samples, settings=settings
    )
    shapes = _add_stimulus_layers(fig, stimulus_words, settings, view.scale)
    scene = _cast_replay(
        _ReplayCanvas(fig, layers, settings, labels, samples),
        words,
        all_fixations,
        all_words,
        compact=compact,
    )
    timeline = [*scene.specs, *scene.sample_clocks]
    spotlight = settings.gaze_spotlight and bool(timeline)
    light = _add_spotlight(scene, view, shapes) if spotlight else None
    if follow_words:
        _add_word_highlights(scene, stimulus_words)
    sample_indices = _add_replay_traces(scene)

    if compact:
        progress.report(2, 4, unit="stages", detail="Preparing recorded playback times")
    frame_times, frame_step_ms, reading_span_ms = _anim_timeline(
        timeline,
        grid_step_ms=settings.anim_grid_step_ms,
        max_frames=settings.anim_max_frames,
    )

    if compact is None:
        compact = _replay_exceeds_point_budget(
            frame_times, scene.sample_clocks, settings
        )

    if compact:
        progress.report(3, 4, unit="stages", detail="Preparing the playback template")
    readings = []
    if frame_times:
        readings = _replay_readings(
            scene, frame_times, sample_indices, light=light, fade=fade, compact=compact
        )
    if follow_words and not (
        show_fixations or show_saccades or spotlight or scene.sample_clocks
    ):
        replay_frames.require_word_playback(readings)

    if settings.show_plot_frame:
        shapes.append(_plot_frame(view.x_range, view.y_range, settings))

    sliders = (
        _animation_time_slider(
            frame_times,
            reading_span_ms,
            recorded_clock=_recorded_clock(timeline),
            scope=_time_scope(all_fixations, samples),
            background=settings.background_color,
        )
        if frame_times
        else []
    )
    updatemenus = (
        _animation_play_buttons(
            _anim_frame_duration_ms(frame_step_ms, settings.playback_speed)
        )
        if frame_times
        else []
    )
    _lay_out_replay(
        scene,
        view,
        font_settings,
        shapes=shapes,
        sliders=sliders,
        updatemenus=updatemenus,
    )
    _arrange_colorbars(fig)
    _stamp_replay_meta(scene, frame_times, readings, compact=compact)
    if compact:
        progress.report(4, 4, unit="stages", detail="Replay ready")
    return fig, frame_step_ms


def _replay_labels(settings: FigureSettings, count: int) -> tuple[str, ...]:
    """Each of a replay's ``count`` scanpaths' names, made literal for Plotly."""
    return tuple(
        plotly_literal(label)
        for label in (
            settings.label_a,
            settings.label_b,
            *(
                _extra_entry(settings.labels_extra, idx)
                or f"Scanpath {COMPARE_SIDE_LETTERS[idx]}"
                for idx in range(2, count)
            ),
        )
    )


class _ReplayView(NamedTuple):
    """Where a replay is framed: its axis ranges, the plot's fitted size, and
    the data→screen scale its word labels are sized in."""

    x_range: list[Any]
    y_range: list[Any]
    fitted_w: int
    fitted_h: int
    scale: float


def _replay_view(
    all_fixations: Sequence[pd.DataFrame | None],
    all_words: Sequence[pd.DataFrame | None],
    samples: Sequence[pd.DataFrame | None],
    settings: FigureSettings,
) -> _ReplayView:
    """Frame a replay on every scanpath's fixations, samples and words."""
    word_frames = [w for w in all_words if w is not None and not w.empty]
    x_range, y_range, *_ = compute_axis_ranges(
        settings.canvas_width,
        settings.canvas_height,
        *((frame, "x", "y") for frame in all_fixations),
        *((frame, "x", "y") for frame in samples),
        word_frames=word_frames,
        fit_to_monitor=settings.fit_to_monitor,
        crop_margin=settings.crop_margin,
        x_limits=settings.x_range,
        y_limits=settings.y_range,
    )

    # Fix the display size first so word labels are sized in the data->screen
    # scale (true-to-scale text); the same fitted_w/fitted_h drive the layout.
    fitted_w, fitted_h = fit_display_size(
        settings.canvas_width,
        settings.canvas_height,
        x_range,
        y_range,
        spatial_axes=True,
    )
    scale = _display_scale(x_range, y_range, fitted_w, fitted_h)
    return _ReplayView(x_range, y_range, fitted_w, fitted_h, scale)


def _replay_stimulus_words(
    words: pd.DataFrame,
    all_fixations: Sequence[pd.DataFrame | None],
    all_words: Sequence[pd.DataFrame | None],
    samples: Sequence[pd.DataFrame | None],
    *,
    settings: FigureSettings,
) -> pd.DataFrame:
    """The words whose stimulus the replay draws."""
    # Which reading's stimulus the replay draws. The replay has ONE stimulus
    # layer, so "both" means A's here rather than stacking a second identical
    # set of rectangles onto a same-dataset co-animation. Naming a later
    # scanpath is the one that matters: a cross-dataset co-animation would
    # otherwise run that scanpath's trace over A's text.
    stimulus_words = words
    drawn = _compare_stimulus_sides(settings.compare_stimulus, len(all_fixations))
    named = drawn.index(True) if drawn.count(True) == 1 else 0
    named_fix = all_fixations[named]
    if named and (
        (named_fix is not None and not named_fix.empty) or samples[named] is not None
    ):
        named_words = all_words[named]
        stimulus_words = words.iloc[:0] if named_words is None else named_words
    return stimulus_words


class _ReplayCanvas(NamedTuple):
    """What a replay draws into: the figure and its animated layers, the
    settings, each scanpath's name, and each one's raw gaze samples."""

    fig: go.Figure
    layers: _ReplayLayers
    settings: FigureSettings
    labels: tuple[str, ...]
    samples: list[pd.DataFrame | None]


@dataclass(frozen=True)
class _ReplayCast:
    """A replay's readings once flagged, styled and timed, with what they are
    drawn into: the specs of the scanpaths with fixations, each scanpath's
    style, the raw gaze sample clocks, and whether several readings share it."""

    canvas: _ReplayCanvas
    words: pd.DataFrame
    specs: list[dict[str, Any]]
    styles: list[dict[str, Any]]
    sample_clocks: list[dict[str, Any]]
    dual: bool


def _replay_flags(
    words: pd.DataFrame,
    all_words: Sequence[pd.DataFrame | None],
    settings: FigureSettings,
) -> tuple[list[pd.DataFrame], list[dict[str, Any]], list[dict[str, Any] | None]]:
    """Each scanpath's word boxes and fixation flags, and its style override."""
    count = len(all_words)
    # Fixation flags, mirroring the static figure: *Hide* drops
    # the flagged rows before the specs are built, so they vanish from the trail,
    # the saccade polyline, the index labels and the marker-size scaling. Applied
    # AFTER `_replay_view` frames the axes, exactly as in `make_scanpath_figure` — the view
    # is framed on the trial as recorded, not on what survives the filter.
    flags = settings.fixation_flags or {}
    # A later scanpath is flagged against its own word boxes when it brought
    # them, else against A's (the overlay draws A's boxes, and two readings of
    # one text share them).
    entry_words = [
        words,
        *(w if (w is not None and not w.empty) else words for w in all_words[1:]),
    ]
    style_overrides = scanpath_styles(settings, count)
    # A later scanpath carries its own flags when it was given any — as
    # `fixation_flags_b` / `fixation_flags_extra`, or (the comparison's
    # spelling) on its style.
    own_flags = [
        settings.fixation_flags_b,
        *(_extra_entry(settings.fixation_flags_extra, idx) for idx in range(2, count)),
    ]
    entry_flags = [flags]
    for idx, given in enumerate(own_flags, start=1):
        override = style_overrides[idx]
        if given is None and isinstance(override, dict):
            given = override.get("fixation_flags")
        entry_flags.append(flags if given is None else (given or {}))
    return entry_words, entry_flags, style_overrides


def _cast_replay(
    canvas: _ReplayCanvas,
    words: pd.DataFrame,
    all_fixations: list[pd.DataFrame | None],
    all_words: Sequence[pd.DataFrame | None],
    *,
    compact: bool | None,
) -> _ReplayCast:
    """Flag, style and time each scanpath the replay draws."""
    settings, samples = canvas.settings, canvas.samples
    entry_words, entry_flags, style_overrides = _replay_flags(
        words, all_words, settings
    )
    all_fixations = [
        discard_flagged_fixations(frame, entry_words[idx], entry_flags[idx])
        if entry_flags[idx] and frame is not None
        else frame
        for idx, frame in enumerate(all_fixations)
    ]

    # The co-animation draws each scanpath in its own style, exactly as the
    # static comparison resolves it (`comparison_scanpath_style`: the rail's
    # per-scanpath colour, size range, opacity, hollow and saccade line). A lone
    # scanpath keeps the figure-wide settings below.
    dual = (
        sum(
            (f is not None and not f.empty) or gaze is not None
            for f, gaze in zip(all_fixations, samples)
        )
        > 1
    )
    styles = [
        comparison_scanpath_style(
            idx, style, default_marker_size_range=settings.marker_size_range
        )
        for idx, style in enumerate(style_overrides)
    ]
    entries = [
        (frame, style["fixation_color"], label)
        for frame, style, label in zip(all_fixations, styles, canvas.labels)
    ]
    if compact:
        progress.report(0, 4, unit="stages", detail="Preparing the reading")
    specs = _scanpath_anim_specs(
        entries,
        settings.marker_size_range,
        size_ranges=[
            style["marker_size_range"] if dual else settings.marker_size_range
            for style in styles
        ],
        fixation_gap_ms=settings.fixation_gap_ms,
        **_settings_size_scale(settings),
    )
    _require_onsets(specs, settings)
    # Side indices keep the right words and flags even when just B has fixations.
    for spec in specs:
        side = spec["side"]
        spec.update(
            words=entry_words[side],
            flags=entry_flags[side],
            style=styles[side],
            # Flag geometry can fall back to A. Assigned words cannot.
            assignment_words=all_words[side],
        )
    sample_clocks = replay_frames.sample_clocks(specs, samples)
    if compact:
        progress.report(1, 4, unit="stages", detail="Drawing fixation layers")
    if not dual and specs:
        # A lone scanpath always wears the canonical single-replay colour,
        # whether it arrived as `fixations` or (degenerately) only as
        # `fixations_b`, so the trail never silently renders in the B colour.
        # Honour the caller's uniform fixation colour when one is
        # given, so the replay matches the static figure (and the palette).
        specs[0]["color"] = settings.fixation_color or COMPARISON_PALETTE[0]
    return _ReplayCast(canvas, words, specs, styles, sample_clocks, dual)


#: The trace that shades the screen around the current gaze.
SPOTLIGHT_NAME = "Gaze spotlight"


def spotlight_fill(settings: FigureSettings) -> str:
    """The color of the gaze spotlight's shade, which no frame restates."""
    return color_with_alpha(SPOTLIGHT_SHADE_COLOR, settings.spotlight_shade)


def _add_spotlight(
    scene: _ReplayCast, view: _ReplayView, shapes: list[dict[str, Any]]
) -> dict[str, Any]:
    """Shade the screen over the stimulus and under the scanpaths, and return
    what the frames need to leave the current gaze clear
    (`replay_frames.spotlight`), its ``slot`` still the figure's trace index.

    The stimulus's own shapes (the word boxes) go under the traces, so the
    shade covers them too."""
    for shape in shapes:
        shape["layer"] = "between"
    settings = scene.canvas.settings
    index = scene.canvas.layers.add(
        dict(x=[None], y=[None]),
        visible=0,
        mode="lines",
        line=dict(width=0),
        fill="toself",
        fillcolor=spotlight_fill(settings),
        showlegend=False,
        name=SPOTLIGHT_NAME,
        meta={"scanpath_layer": "labels", "scanpath_role": "spotlight"},
        hoverinfo="skip",
    )
    (x0, x1), (y0, y1) = sorted(view.x_range), sorted(view.y_range)
    radius = settings.spotlight_size * settings.canvas_width / 2
    return replay_frames.spotlight(index, (x0, y0, x1, y1), radius)


def _add_word_highlights(scene: _ReplayCast, stimulus: pd.DataFrame) -> None:
    """One moving box per reader, under the dots and over the displayed words.

    Co-replays share a single stimulus. A reader's other page can have the
    same IDs for different words, so require matching text and screen bounds.
    """
    visible = replay_frames.word_regions(stimulus)
    if not visible:
        return
    regions = set(visible.values())
    for spec in scene.specs:
        words = spec["assignment_words"]
        if words is None or words.empty:
            continue
        local = visible if words is stimulus else replay_frames.word_regions(words)
        boxes = {key: region[1:] for key, region in local.items() if region in regions}
        if not boxes:
            continue
        color, fill = CURRENT_WORD_OUTLINE, CURRENT_WORD_FILL
        if scene.dual:
            color = spec["color"]
            tint = _faded_and_full(color, 0.18)
            fill = tint[0] if tint else _TRANSPARENT
        spec["word_boxes"] = boxes
        spec["idx_word"] = scene.canvas.layers.add(
            dict(x=[None] * 5, y=[None] * 5),
            visible=0,
            mode="lines",
            line=dict(color=color, width=2),
            fill="toself",
            fillcolor=fill,
            showlegend=False,
            legendgroup=spec["label"],
            name="Current word",
            meta={"scanpath_layer": "labels", "scanpath_role": "highlight"},
            hoverinfo="skip",
        )


def _add_replay_traces(scene: _ReplayCast) -> list[int]:
    """Draw every trace of a replay as it stands at frame zero, with its legend
    entries; return the figure index of each raw gaze sample trace."""
    fig, layers, settings = scene.canvas.fig, scene.canvas.layers, scene.canvas.settings
    specs, dual = scene.specs, scene.dual
    category_legend, color_label = _replay_colors(
        specs, scene.words, settings, dual=dual
    )
    glyph = FIXATION_GLYPH_SYMBOLS.get(settings.fixation_symbol or "")
    sample_indices = [
        _add_replay_sample_trace(scene, clock["side"]) for clock in scene.sample_clocks
    ]
    own_entries = bool(category_legend) or bool(glyph)
    for spec in specs:
        _add_replay_track(layers, spec, settings, dual=dual, own_entries=own_entries)
    _add_replay_legend_entries(scene, sample_indices, own_entries=own_entries)
    _add_category_legend(fig, category_legend, color_label)
    if settings.show_fixations and glyph and specs:
        bar = _glyph_colorbar_trace(specs[0]["marker"], specs[0]["marker_colors"] or ())
        if bar is not None:
            fig.add_trace(bar)
    return sample_indices


def _add_replay_sample_trace(scene: _ReplayCast, side: int) -> int:
    """Draw scanpath ``side``'s raw gaze at its first sample; return the
    figure index its trace starts at."""
    fig, settings, labels = scene.canvas.fig, scene.canvas.settings, scene.canvas.labels
    side_samples = cast("pd.DataFrame", scene.canvas.samples[side])
    dual = scene.dual
    index = len(fig.data)
    if side_samples.empty:
        # A blink can fill the whole selected window. Its timestamps are
        # still navigable, with no marker to place on the stimulus.
        name = f"{labels[side]} · raw gaze" if dual else "Raw gaze"
        fig.add_trace(
            go.Scatter(
                x=[],
                y=[],
                mode="markers",
                name=name,
                meta="raw_gaze",
                legendgroup=labels[side] if dual else None,
                showlegend=False,
            )
        )
    elif dual:
        style = scene.styles[side]
        _add_comparison_raw_gaze_trace(
            fig,
            side_samples.iloc[:1],
            labels[side],
            style.get("raw_gaze_color") or style["fixation_color"],
            settings.with_overrides(x_field="x", y_field="y"),
        )
    else:
        _add_raw_gaze_layer(
            fig,
            side_samples.iloc[:1],
            settings.with_overrides(x_field="x", y_field="y"),
        )
    return index


def _add_replay_legend_entries(
    scene: _ReplayCast, sample_indices: Sequence[int], *, own_entries: bool
) -> None:
    """The raw gaze swatches and the readings' own legend entries."""
    fig, settings = scene.canvas.fig, scene.canvas.settings
    dual = scene.dual
    # Legend and colour-bar traces sit outside the animated trace slots.
    # A blink empties a sample trace, and Plotly drops an empty trace's legend
    # entry, so raw gaze is named by a swatch no frame touches.
    raw_gaze_entries = settings.show_legend if dual else settings.show_raw_gaze_legend
    for clock, idx in zip(scene.sample_clocks, sample_indices):
        trace = fig.data[idx]
        trace.showlegend = False
        if raw_gaze_entries:
            # Clicking the swatch hides the samples it names. A group is set
            # only here: any group turns Plotly's legend order to "grouped",
            # which spaces out every other entry.
            trace.legendgroup = trace.legendgroup or "raw_gaze"
            style = scene.styles[clock["side"]]
            color = (
                style.get("raw_gaze_color") or style["fixation_color"]
                if dual
                else _RAW_GAZE_LEGEND_COLOR
                if _samples_by_time(settings, dual=dual)
                else settings.raw_gaze_color
            )
            fig.add_trace(_raw_gaze_legend_entry(trace, color, settings))
    if (
        dual
        and settings.show_legend
        and not (settings.show_fixations or settings.show_saccades)
    ):
        for spec in scene.specs:
            if "idx_word" in spec:
                fig.add_trace(
                    _track_legend_entry(
                        spec["label"], spec["color"], "square", coloured=False
                    )
                )
    if settings.show_fixations and dual and settings.show_legend and own_entries:
        for spec in scene.specs:
            fig.add_trace(
                _track_legend_entry(
                    spec["label"],
                    spec["color"],
                    settings.fixation_symbol,
                    coloured=spec["marker_colors"] is not None,
                )
            )


def _replay_exceeds_point_budget(
    frame_times: Sequence[float],
    sample_clocks: Sequence[Mapping[str, Any]],
    settings: FigureSettings,
) -> bool:
    """Whether a replay's frames would hold too many raw gaze points to store
    natively."""
    # A native Plotly figure stores every occurrence of a sample in a frame.
    # Above this budget, saved replays reconstruct the same frames on demand.
    point_count = 0
    if settings.gaze_history in {"all", "trail"}:
        grid = np.asarray(frame_times)
        for clock in sample_clocks:
            times = clock["times"]
            counts = np.searchsorted(times, grid, side="right")
            if settings.gaze_history == "trail":
                counts -= np.searchsorted(
                    times, grid - settings.gaze_trail_ms, side="right"
                )
            point_count += int(counts.sum())
    return point_count > 1_000_000


def _replay_gaze_colorbar(scale: dict[str, Any]) -> go.Scatter:
    """The colour bar of a replay's samples, in a trace no frame touches: a
    blink empties the sample trace, and Plotly drops an empty trace's bar."""
    return go.Scatter(
        x=[None],
        y=[None],
        mode="markers",
        marker=dict(colorscale="Viridis", **scale),
        showlegend=False,
        hoverinfo="skip",
        name=_GAZE_COLORBAR_NAME,
        meta={"scanpath_layer": "raw_gaze"},
    )


def _aim_spotlight(
    scene: _ReplayCast,
    readings: list[dict[str, Any]],
    slots: Mapping[int, int],
    light: dict[str, Any] | None,
) -> None:
    """Have the gaze spotlight follow each scanpath: its raw gaze samples when
    they play, else its fixations. ``readings`` holds the fixation scripts,
    then the sample scripts."""
    if light is None:
        return
    light = {**light, "slot": slots[light["slot"]]}
    sampled = {clock["side"] for clock in scene.sample_clocks}
    for spec, run in zip(scene.specs, readings):
        if spec["side"] not in sampled:
            run["spotlight"] = light
            run["gaze"] = [
                [
                    v if math.isfinite(v) else None
                    for v in pd.to_numeric(spec["ordered"][axis], errors="coerce")
                    .to_numpy(dtype=float, na_value=np.nan)
                    .tolist()
                ]
                for axis in ("x", "y")
            ]
    for run in readings[len(scene.specs) :]:
        run["spotlight"] = light


def _replay_readings(
    scene: _ReplayCast,
    frame_times: Sequence[float],
    sample_indices: Sequence[int],
    *,
    light: dict[str, Any] | None,
    fade: bool,
    compact: bool,
) -> list[dict[str, Any]]:
    """Each reading's replay script, with the figure's frames set from them;
    a compact replay keeps only the terminal frame."""
    fig, layers, settings = scene.canvas.fig, scene.canvas.layers, scene.canvas.settings
    dual = scene.dual
    slots = {idx: slot for slot, idx in enumerate(layers.indices)}
    readings = [
        replay_frames.reading(
            s,
            slots,
            redact=settings.redact_text,
            comparing=dual,
            grow=settings.grow_fixations and settings.show_fixations,
            fade=fade,
            order_colors=(
                _faded_and_full(s["text_color"], settings.fade_opacity)
                if fade
                else None
            ),
            grow_start=settings.grow_start,
            fade_opacity=settings.fade_opacity,
            trail=settings.trail_length if settings.trail_fixations else None,
        )
        for s in scene.specs
    ]
    for clock, idx in zip(scene.sample_clocks, sample_indices):
        samples_for_side = cast("pd.DataFrame", scene.canvas.samples[clock["side"]])
        readings.append(_sample_reading(scene, clock))
        layers.traces.append(dict(x=[], y=[]))
        if _samples_by_time(settings, dual=dual) and not samples_for_side.empty:
            # A replay is on screen axes, whatever the static chart's are.
            scale = _raw_gaze_scale(
                samples_for_side, settings.with_overrides(x_field="x", y_field="y")
            )
            bar = {
                key: scale.pop(key) for key in ("showscale", "colorbar") if key in scale
            }
            fig.data[idx].marker.update(scale)
            if bar:
                fig.add_trace(_replay_gaze_colorbar(scale | bar))
        layers.indices.append(idx)
    _aim_spotlight(scene, readings, slots, light)
    terminal = _replay_terminal(layers.traces, layers.indices)
    if scene.sample_clocks or any(
        "word_slot" in run or "spotlight" in run for run in readings
    ):
        initial = replay_frames.at_time(terminal, readings, 0.0, "0")
        for idx, trace in zip(initial["traces"], initial["data"]):
            fig.data[idx].update(trace)
    if compact:
        _set_replay_frames(fig, [terminal])
    else:
        frames = []
        for k, time_ms in enumerate(frame_times):
            progress.report(k + 1, len(frame_times), unit="frames")
            frames.append(replay_frames.at_time(terminal, readings, time_ms, str(k)))
        _set_replay_frames(fig, frames)
    return readings


def _samples_by_time(settings: FigureSettings, *, dual: bool) -> bool:
    """Whether a replay colours its samples by time: one reading's do in *By
    time*; two readings' samples take their scanpath's colour."""
    return not dual and settings.raw_gaze_color_mode != "One color"


def _sample_reading(scene: _ReplayCast, clock: Mapping[str, Any]) -> dict[str, Any]:
    """The replay script of one scanpath's raw gaze samples."""
    settings, dual = scene.canvas.settings, scene.dual
    samples_for_side = cast("pd.DataFrame", scene.canvas.samples[clock["side"]])
    reading = dict(
        times=[],
        sample_times=clock["times"].tolist(),
        sample_slot=len(scene.canvas.layers.traces),
        history=settings.gaze_history,
        interval=settings.gaze_trail_ms,
        hold=settings.gaze_hold,
        fade=settings.gaze_fade,
        opacity=settings.raw_gaze_opacity,
        label=scene.canvas.labels[clock["side"]] if dual else "",
        timestamps=samples_for_side["timestamp_ms"].tolist(),
        x=samples_for_side["x"].tolist(),
        y=samples_for_side["y"].tolist(),
        time_color=_samples_by_time(settings, dual=dual),
    )
    missing, missing_times = replay_frames.missing_steps(samples_for_side)
    if missing.size:
        reading.update(
            missing_steps=missing.tolist(),
            missing_timestamps=missing_times.tolist(),
            origin=clock["origin"],
        )
    # The point's own lifetime, for the current point and for the spotlight on it.
    current = settings.gaze_history == "current"
    if (current or settings.gaze_spotlight) and not (current and settings.gaze_hold):
        reading["valid_until"] = (
            samples_for_side["_valid_until_ms"].to_numpy() - clock["origin"]
        ).tolist()
    return reading


def _lay_out_replay(
    scene: _ReplayCast,
    view: _ReplayView,
    font_settings: dict[str, Any],
    *,
    shapes: list[dict[str, Any]],
    sliders: list[dict[str, Any]],
    updatemenus: list[dict[str, Any]],
) -> None:
    """Size the replay figure round its fitted plot and set its layout."""
    fig, settings, labels = scene.canvas.fig, scene.canvas.settings, scene.canvas.labels
    specs, dual = scene.specs, scene.dual
    fitted_w, fitted_h = view.fitted_w, view.fitted_h
    # fitted_w / fitted_h come from `_replay_view` (so the label scale matched).
    # ALL transport controls (play/pause/restart buttons + the time slider with
    # its elapsed-time readout) sit ABOVE the plot in the top margin. Critically,
    # the figure is made tall enough that the plot region stays >= fitted_h after
    # Plotly's automargin reserves space for those controls — otherwise the
    # equal-aspect (`scaleanchor`) plot would shrink to fit the leftover height,
    # making the word boxes smaller than the true-to-scale label font computed
    # for fitted_h. CONTROLS_MARGIN_PX is that reserve.
    # A single replay's colorbars get the same treatment on the right
    # (the dual-overlay legend overlays the plot, so it needs no reserve).
    # A HORIZONTAL colorbar stays below the plot, so it takes bottom
    # reserve rather than right — the same trade `_decoration_margins` makes for
    # the static figure.
    bars = _colorbar_reserves(
        (
            bool(specs and specs[0].get("marker_extra", {}).get("showscale")),
            settings.fixation_colorbar_orientation,
        ),
        (
            any(
                getattr(t.marker, "showscale", None)
                for t in fig.data
                if t.name == _GAZE_COLORBAR_NAME
            ),
            settings.raw_gaze_colorbar_orientation,
        ),
    )
    right_reserve = _COLORBAR_RESERVE_PX if bars["colorbar_right"] else 0
    top_reserve = CONTROLS_MARGIN_PX if updatemenus else 0
    safety = _CONTROLS_SAFETY_PX if updatemenus else 0
    bottom_reserve = _COLORBAR_BOTTOM_PX if bars["colorbar_below"] else 0
    grid_left, grid_bottom = _grid_reserves(
        show=settings.show_coordinate_grid,
        font_px=settings.coordinate_grid_font_size,
    )
    # More than two readings name more than a corner of the plot holds, so
    # their legend goes under the plot, in a margin of its own.
    legend_font = _compare_legend_font(settings.base_font_size, settings.font_family)
    legend_below = dual and len(labels) > 2 and settings.show_legend
    legend_offset = bottom_reserve + grid_bottom
    if legend_below:
        bottom_reserve += _legend_rows_height(labels, fitted_w, legend_font["size"])
    xaxis, yaxis = _spatial_axes(
        view.x_range, view.y_range, settings, (fitted_w, fitted_h), automargin=False
    )
    # Keep the spare height for the transport controls above the plot.
    yaxis["constraintoward"] = "bottom"
    layout = dict(
        height=(fitted_h + top_reserve + bottom_reserve + grid_bottom + safety),
        width=fitted_w + grid_left + right_reserve,
        autosize=False,
        margin=dict(
            l=grid_left,
            r=right_reserve,
            t=top_reserve,
            b=bottom_reserve + grid_bottom,
        ),
        xaxis=xaxis,
        yaxis=yaxis,
        template="plotly_white",
        plot_bgcolor=settings.background_color,
        paper_bgcolor=settings.background_color,
        font=font_settings,
        shapes=shapes,
        sliders=sliders,
        updatemenus=updatemenus,
    )
    # An unplaced legend makes Plotly shrink the axes after the stimulus font
    # has been sized. Float every replay legend inside the fixed-size plot.
    if dual or any(trace.showlegend for trace in fig.data):
        layout["legend"] = dict(
            orientation="h",
            yanchor="top",
            y=0.99,
            xanchor="right",
            x=0.99,
            bgcolor=_legend_panel(
                font_settings.get("color") or LEGEND_TEXT_COLOR,
                settings.background_color,
                0.7,
            ),
            bordercolor="#cccccc",
            borderwidth=1,
        )
        if dual:
            layout["legend"]["font"] = legend_font
        if legend_below:
            layout["legend"].update(
                yanchor="top",
                y=-(legend_offset + _LEGEND_GAP_PX) / fitted_h,
                xanchor="left",
                x=0,
            )
    fig.update_layout(**layout)


def _stamp_replay_meta(
    scene: _ReplayCast,
    frame_times: Sequence[float],
    readings: list[dict[str, Any]],
    *,
    compact: bool,
) -> None:
    """Put the replay's clock, its recording start and its readings on the
    figure."""
    fig, settings = scene.canvas.fig, scene.canvas.settings
    specs, dual, sample_clocks = scene.specs, scene.dual, scene.sample_clocks
    # The replay's clock — each frame's reading time and the speed — for
    # the wall-clock player every HTML surface embeds, plus the autoplay
    # intent, which that player reads on load (Plotly's own `auto_play` ignores
    # the frame duration). No frames → no times, so no player and no autoplay.
    fig.layout.meta = _replay_clock_meta(
        list(map(float, frame_times)),
        settings.playback_speed,
        autoplay=settings.autoplay,
    )
    if not dual and sample_clocks:
        fig._scanpath_recording_start_ms = sample_clocks[0]["origin"]
    elif not dual and specs and specs[0]["recorded_clock"]:
        fig._scanpath_recording_start_ms = float(
            specs[0]["ordered"]["timestamp_ms"].iloc[0]
        )
    if readings:
        fig.layout.meta = {
            **fig.layout.meta,
            _REPLAY_META_BAND: {
                "margin": CONTROLS_MARGIN_PX,
                "height": CONTROLS_MARGIN_PX + _CONTROLS_SAFETY_PX,
            },
            replay_frames.READINGS: readings,
            **({replay_frames.COMPACT: True} if compact else {}),
        }


def resolve_trial_display_name(
    participant: str,
    trial_id: str,
    trial_words: pd.DataFrame,
    trial_labels: tuple[str, str] | None,
    idx: int,
) -> str:
    """Scanpath ``idx``'s name as written; the builders make it literal
    (:func:`plotly_literal`) where they draw it."""
    if trial_labels is not None and len(trial_labels) > idx:
        return trial_labels[idx]
    text_id = None
    if "text_id" in trial_words.columns and not trial_words.empty:
        text_id = trial_words["text_id"].iloc[0]
    text_str = str(text_id) if text_id is not None else ""
    trial_str = str(trial_id)
    contains_text = text_str and text_str.lower() in trial_str.lower()
    if text_str:
        return (
            f"{text_str} · {participant}"
            if contains_text
            else f"{text_str} · {participant} (trial {trial_str})"
        )
    return f"{trial_str} · {participant}"


def comparison_scanpath_style(
    idx: int,
    override: dict[str, Any] | None = None,
    *,
    default_marker_size_range: tuple[int, int] = DEFAULT_MARKER_SIZE_RANGE,
) -> dict[str, Any]:
    """Resolve the per-scanpath style for a comparison trace.

    Defaults are the two flat colours of ``COMPARISON_PALETTE``;
    ``override`` (from the rail's per-scanpath styling panel) wins per key.
    """
    base = {
        "fixation_color": compare_palette_color(idx),
        "saccade_color": compare_palette_color(idx),
        "saccade_style": "solid",
        "saccade_width": DEFAULT_SACCADE_WIDTH,
        "marker_size_range": default_marker_size_range,
        "hollow_fixations": False,
        "fixation_opacity": COMPARE_FIXATION_OPACITY,
    }
    if override:
        # Drop falsy values (None / "") so a blank colour can't override the
        # palette default and reach Plotly as a dark/None marker colour. The
        # filters can be empty, and zero opacity hides the layer.
        base.update(
            {
                k: v
                for k, v in override.items()
                if v
                or (
                    k
                    in COMPARE_FILTER_STYLE_KEYS
                    | COMPARE_BOX_OPACITY_STYLE_KEYS
                    | {"fixation_opacity"}
                    and v is not None
                )
            }
        )
    return base


#: The style keys that carry a scanpath's own *filters* rather than its
#: look. A comparison draws each reading under its own — the figure-level
#: ``fixation_flags`` / ``saccade_types`` apply to a scanpath whose style names
#: none, so one setting filters both and a style entry overrides it per side.
COMPARE_FILTER_STYLE_KEYS = frozenset({"fixation_flags", "saccade_types"})
#: A scanpath's own word-box opacities, which follow the figure's
#: ``word_box_line_opacity`` / ``word_box_fill_opacity`` until named. 0 is kept:
#: it hides that scanpath's outline or fill.
COMPARE_BOX_OPACITY_STYLE_KEYS = frozenset(
    {"word_box_line_opacity", "word_box_fill_opacity"}
)


@dataclass(frozen=True, eq=False)
class SideStyle:
    """One scanpath's look and filters in a comparison.

    Each value is the scanpath's style entry (``style_a`` / ``style_b``), else
    its side's palette default (:func:`comparison_scanpath_style`), else the
    figure's own setting: the word boxes' outline and the raw gaze take the
    scanpath's colour, their fill, opacities and the heatmap scale the figure's.
    ``fixation_opacity`` is kept as given and read as a number only where markers are
    drawn, so a value that is not one fails only a figure that draws them.
    """

    fixation_color: str
    saccade_color: str
    saccade_style: str
    saccade_width: float
    marker_size_range: tuple[int, int]
    hollow_fixations: bool
    fixation_opacity: float | str
    word_box_color: str
    word_box_fill_color: str
    word_box_line_opacity: float
    word_box_fill_opacity: float
    raw_gaze_color: str
    heatmap_colorscale: str
    fixation_flags: dict[str, dict[str, object]] | None
    saccade_types: Iterable[str] | None

    @classmethod
    def resolve(
        cls, idx: int, override: dict[str, Any] | None, settings: FigureSettings
    ) -> SideStyle:
        style = comparison_scanpath_style(
            idx, override, default_marker_size_range=settings.marker_size_range
        )
        color = style["fixation_color"]
        return cls(
            fixation_color=color,
            saccade_color=style["saccade_color"],
            saccade_style=style["saccade_style"],
            saccade_width=style["saccade_width"],
            marker_size_range=style["marker_size_range"],
            hollow_fixations=bool(style["hollow_fixations"]),
            fixation_opacity=style["fixation_opacity"],
            word_box_color=style.get("word_box_color") or color,
            word_box_fill_color=style.get("word_box_fill_color")
            or settings.word_box_fill_color,
            # 0 is an answer here: that scanpath's outline or fill is hidden.
            word_box_line_opacity=style.get(
                "word_box_line_opacity", settings.word_box_line_opacity
            ),
            word_box_fill_opacity=style.get(
                "word_box_fill_opacity", settings.word_box_fill_opacity
            ),
            raw_gaze_color=style.get("raw_gaze_color") or color,
            heatmap_colorscale=(
                style.get("heatmap_colorscale") or settings.heatmap_colorscale
            ),
            fixation_flags=style.get("fixation_flags", settings.fixation_flags),
            saccade_types=style.get("saccade_types", settings.saccade_types),
        )


@dataclass(frozen=True, eq=False)
class Track:
    """One scanpath of a comparison: its rows, its name and its style.

    ``side`` is A through D (``""`` in the readings overlay) and ``name``
    the label its traces carry, drawn as given: every builder escapes it with
    :func:`plotly_literal`. ``category_colors`` is one colour per fixation
    from the figure's shared category mapping, or ``None`` when the fixations
    are not coloured by a category.
    """

    side: str
    name: str
    words: pd.DataFrame
    fixations: pd.DataFrame
    style: SideStyle
    raw_gaze: pd.DataFrame | None = None
    category_colors: list[str] | None = None

    @functools.cached_property
    def shown_fixations(self) -> pd.DataFrame:
        """The fixations this track draws: its own without those its *Hide*
        flags drop."""
        fixations = self.fixations
        if self.category_colors is not None:
            # Category colours follow the original row positions through Hide.
            fixations = fixations.assign(_category_color=self.category_colors)
        flags = _active_flags(self.style)
        if not flags or fixations.empty:
            return fixations
        return discard_flagged_fixations(fixations, self.words, flags)

    def word_boxes(self) -> list[dict[str, Any]]:
        """This reading's word boxes, outlined and filled in its style."""
        return build_word_boxes(
            self.words,
            color=self.style.word_box_color,
            fill_color=self.style.word_box_fill_color,
            fill_opacity=self.style.word_box_fill_opacity,
            line_opacity=self.style.word_box_line_opacity,
        )


@dataclass(frozen=True, eq=False)
class TrackScales:
    """What every track of one figure shares, so a value draws alike on each:
    the duration→size scale (:func:`compute_marker_sizes`' keywords), the
    fixation colour range, and the fixations' colour-bar style with the index
    of the one track that draws it (``None``: no track does)."""

    duration: dict[str, Any]
    color_range: tuple[float, float] | None
    colorbar: dict[str, Any]
    colorbar_track: int | None

    def for_track(self, idx: int) -> TrackScales:
        """The scales track ``idx`` draws with: only ``colorbar_track`` draws
        the one colour bar."""
        return (
            self if idx == self.colorbar_track else replace(self, colorbar_track=None)
        )


def _active_flags(style: SideStyle) -> dict[str, dict[str, Any]]:
    """The fixation-flag categories ``style`` turns on."""
    # Only the categories doing something: the rail always sends all four, so
    # an untouched set must cost nothing (the classification scans the boxes).
    return {
        cat: spec
        for cat, spec in (style.fixation_flags or {}).items()
        if isinstance(spec, dict) and str(spec.get("mode") or "Off") != "Off"
    }


def _arrow_class_mask(
    fixations: pd.DataFrame, saccade_types: pd.Series, keep: set[Any], aseg: list[Any]
) -> list[bool]:
    """Which arrowheads belong to a visible saccade class.

    An arrowhead belongs to the saccade leaving fixation ``aseg[j]`` in time
    order, which is exactly how ``_saccade_segments_by_class`` keys a segment —
    so the filter drops arrows for hidden saccades instead of leaving them
    floating over nothing."""
    ordered_cls = saccade_types.reindex(in_fixation_order(fixations).index).tolist()
    return [
        (
            "other"
            if i >= len(ordered_cls) or pd.isna(ordered_cls[i])
            else ordered_cls[i]
        )
        in keep
        for i in aseg
    ]


def _comparison_raw_gaze(
    raw_gaze: pd.DataFrame | None, slot: int, trial: tuple[str, str], *, show: bool
) -> pd.DataFrame | None:
    """Samples of this track, if present and enabled."""
    if not show or raw_gaze is None or raw_gaze.empty:
        return None
    rows = comparison_rows(raw_gaze, slot, trial)
    return _finite_for_plotting(rows) if not rows.empty else None


def _add_comparison_raw_gaze_trace(
    fig: go.Figure,
    samples: pd.DataFrame | None,
    display_name: str,
    color: str,
    settings: FigureSettings,
    *,
    row: int | None = None,
    col: int | None = None,
) -> None:
    """One reading's raw-gaze samples in a comparison figure.

    Drawn in that scanpath's own colour (its style's ``raw_gaze_color``, else
    its fixation colour) rather than the single-trial figure's time scale: two
    clouds on one Viridis ramp could not be told apart in an overlay, and the
    A/B colour is the cue every other comparison layer keeps.
    Size and opacity are the 🔵 Raw gaze settings, as on the single figure. The
    trace joins its scanpath's legend group, so toggling A in the legend hides
    A's samples with it.
    """
    fields = settings.x_field, settings.y_field
    # Elapsed seconds have already been projected against this reading's origin.
    if (
        samples is None
        or not chart_axes.raw_axes_available(fields, samples)
        or any(field not in samples for field in fields)
    ):
        return
    if not (np.isfinite(samples[fields[0]]) & np.isfinite(samples[fields[1]])).any():
        return
    if "timestamp_ms" in samples.columns:
        customdata, when = samples["timestamp_ms"], "<br>Timestamp: %{customdata} ms"
    elif SAMPLE_INDEX in samples.columns:  # no clock: the sample's number
        customdata, when = samples[SAMPLE_INDEX], "<br>Sample #: %{customdata}"
    else:
        customdata, when = None, ""
    trace = go.Scatter(
        x=samples[fields[0]],
        y=samples[fields[1]],
        mode="markers",
        marker=dict(
            size=settings.raw_gaze_marker_size,
            color=color,
            opacity=settings.raw_gaze_opacity,
        ),
        hovertemplate=(
            f"Raw gaze · {display_name}<br>{plotly_literal(_column_title(fields[0], 'raw_gaze'))}: {_sample_value('x', fields[0])}"
            f"<br>{plotly_literal(_column_title(fields[1], 'raw_gaze'))}: {_sample_value('y', fields[1])}"
            + when
            + "<extra></extra>"
        ),
        customdata=customdata,
        name=f"{display_name} · raw gaze",
        meta="raw_gaze",
        legendgroup=display_name,
        showlegend=bool(settings.show_legend),
    )
    fig.add_trace(trace, row=row, col=col)


def _add_track_raw_gaze(
    fig: go.Figure, track: Track, settings: FigureSettings, cell: _Cell = _FIGURE_CELL
) -> None:
    """:func:`_add_comparison_raw_gaze_trace` for one track."""
    _add_comparison_raw_gaze_trace(
        fig,
        track.raw_gaze,
        track.name,
        track.style.raw_gaze_color,
        settings,
        row=cell.row,
        col=cell.col,
    )


# The legend swatch of samples coloured by time on Viridis: the ramp's middle.
_RAW_GAZE_LEGEND_COLOR = "#21918c"


def _raw_gaze_legend_entry(
    trace: go.Scatter, color: str, settings: FigureSettings
) -> go.Scatter:
    """The legend swatch for a replay's raw-gaze trace, in its legend group so
    clicking it still hides the samples."""
    return go.Scatter(
        x=[None],
        y=[None],
        mode="markers",
        marker=dict(
            size=settings.raw_gaze_marker_size,
            color=color,
            opacity=settings.raw_gaze_opacity,
        ),
        name=trace.name,
        meta={"scanpath_layer": "raw_gaze", "scanpath_role": "legend"},
        legendgroup=trace.legendgroup,
        showlegend=True,
        hoverinfo="skip",
    )


def _track_legend_entry(
    label: str, color: str, symbol: str | None, *, coloured: bool
) -> go.Scatter:
    """Reading identity when a marker's glyph or colour fill cannot serve as its swatch."""
    return go.Scatter(
        x=[None],
        y=[None],
        mode="markers",
        marker=dict(
            size=10,
            symbol=_marker_symbol(symbol),
            color="#ffffff" if coloured else color,
            line=dict(
                color=color if coloured else FIX_MARKER_OUTLINE,
                width=2 if coloured else 0.5,
            ),
        ),
        name=label,
        meta={"scanpath_layer": "fixations", "scanpath_role": "legend"},
        legendgroup=label,
        showlegend=True,
        hoverinfo="skip",
    )


def _add_comparison_fixation_trace(
    fig: go.Figure,
    track: Track,
    settings: FigureSettings,
    scales: TrackScales,
    cell: _Cell = _FIGURE_CELL,
) -> None:
    """Add one track's saccades and fixation markers.

    Saccades and markers are separate traces (mirroring the single-trial figure)
    so the track's saccade colour, line style and width and its hollow markers
    all apply, and the figure's ``show_saccades`` / ``show_saccade_arrows`` /
    ``show_fixation_index`` toggles take effect, as does its one ``saccade_opacity``
    (lines and arrows alike).

    Fixation colour: by default the track's flat colour (the A/B cue). When
    ``color_by`` names a numeric column, the marker **fill** is coloured by
    that metric on the scale every track shares (``scales.color_range``; the
    ``scales.colorbar_track`` draws the one colour bar) and the track's
    colour becomes the marker **outline**, so the readings stay distinguishable
    while still showing the metric. ``track.category_colors`` is the discrete
    counterpart, one literal colour per fixation from the figure's shared
    category→colour mapping (:func:`_shared_category_colors`), drawn the same
    way. Order numbers are tinted to the track's colour either way.

    ``fixation_symbol`` sets the marker shape — shape is the channel that
    survives a greyscale print, which is exactly what comparison figures get
    used for. A glyph shape (♥) is drawn as text, as on the static figure
    (:func:`_glyph_scatter_traces`), its A/B outline a larger glyph beneath.

    ``show_fixations=False`` drops the marker trace, and with it the
    fixation-index labels that ride on it as marker text — the same thing the
    toggle does on the static figure. The saccade and arrow layers keep their
    own toggles, so a lines-only comparison is still reachable. That is what
    makes a comparison *heatmap* readable: two full sets of markers would bury
    the split word boxes.

    The track's own filters (``style.fixation_flags`` /
    ``style.saccade_types``) apply as the static figure applies them — *Hide*
    drops markers and their index labels (the saccades still bridge across
    them), *Highlight* overlays its marker, and hidden saccade classes lose
    their line and arrow. Both classify against ``track.words``.

    ``scales.duration`` is shared, so under a fixed scale one duration draws at
    one size on every track; only the size *range* is the track's own.
    """
    trial_fix = track.fixations
    if trial_fix.empty:
        return
    fields = (settings.x_field, settings.y_field)
    show_fixations = settings.show_fixations
    spatial = fields == ("x", "y")
    _add_comparison_saccades(fig, track, settings, scales, cell)

    if spatial and not show_fixations:
        return

    trial_fix = track.shown_fixations
    if trial_fix.empty:
        return
    flags = _active_flags(track.style)
    if not spatial:
        _add_comparison_chart_lines(fig, track, settings, cell)
    if not show_fixations:
        return
    look = _comparison_fixation_look(track, settings, scales)
    for trace in _comparison_fixation_traces(track, settings, look):
        fig.add_trace(trace, row=cell.row, col=cell.col)
    if not flags:
        return
    _add_comparison_flag_overlays(
        fig,
        track,
        settings,
        flags,
        sizes=np.asarray(look.marker["size"], dtype=float),
        cell=cell,
    )


def _comparison_saccade_types(
    track: Track, settings: FigureSettings, keep: set[str] | None
) -> pd.Series | None:
    """Each fixation's saccade class, when the track hides some classes from a
    spatial figure's saccade lines or arrows; else ``None``."""
    trial_fix = track.fixations
    class_series = None
    spatial = (settings.x_field, settings.y_field) == ("x", "y")
    if (
        spatial
        and keep is not None
        and (settings.show_saccades or settings.show_saccade_arrows)
    ):
        existing = trial_fix.get("saccade_class")
        if existing is not None:
            class_series = existing
        else:
            from ..analysis.measures import classify_saccades

            class_series = classify_saccades(trial_fix, track.words)
    return class_series


def _comparison_saccade_segments(
    trial_fix: pd.DataFrame,
    recorded: pd.DataFrame | None,
    class_series: pd.Series | None,
    keep: set[str] | None,
    *,
    arch_frac: float | None,
) -> tuple[list[Any], list[Any]]:
    """The track's saccade line, as None-separated ``(xs, ys)``, without the
    hidden classes' segments."""
    if recorded is not None:
        sx, sy = _joined_segments(
            {
                c: seg
                for c, seg in _ends_by_class(recorded, class_series, None).items()
                if keep is None or c in keep
            }
        )
    elif class_series is not None and keep is not None:
        segs = _saccade_segments_by_class(trial_fix, "x", "y", class_series, arch_frac)
        sx, sy = [], []
        for cls_name, (cx, cy) in segs.items():
            if cls_name in keep:
                sx.extend(cx)
                sy.extend(cy)
    else:
        sx, sy = _saccade_segments(trial_fix, "x", "y", arch_frac)
    return sx, sy


def _track_sizes(track: Track, scales: TrackScales) -> np.ndarray:
    """The marker diameters (px) of the fixations a comparison track draws."""
    return compute_marker_sizes(
        track.shown_fixations["duration_ms"],
        track.style.marker_size_range,
        **scales.duration,
    )


def _track_end_arrows(
    track: Track, settings: FigureSettings, scales: TrackScales
) -> _EndArrows | None:
    """`_static_end_arrows` of a comparison track, whose saccades are straight."""
    if settings.saccade_arrow_position != "End":
        return None
    radii: dict[Any, float] = {}
    if settings.show_fixations:
        sizes = _track_sizes(track, scales)
        colored = track.category_colors is not None or _numeric_color_column(
            track.shown_fixations, settings.color_by
        )
        outline = _outline_width(
            settings,
            hollow=track.style.hollow_fixations,
            side_color=track.style.fixation_color if colored else None,
        )
        radii = _landing_radii(track.fixations, track.shown_fixations, sizes, outline)
    return _EndArrows(radii, settings.saccade_arrow_size)


def _add_comparison_saccades(
    fig: go.Figure,
    track: Track,
    settings: FigureSettings,
    scales: TrackScales,
    cell: _Cell,
) -> None:
    """Add a spatial comparison track's saccade line and direction arrows."""
    trial_fix = track.fixations
    style, display_name = track.style, track.name
    spatial = (settings.x_field, settings.y_field) == ("x", "y")
    keep = _visible_saccade_types(style.saccade_types)
    class_series = _comparison_saccade_types(track, settings, keep)

    # Comparison figures always draw straight connectors (no Arc mode here); bind
    # it once so the segments and the arrowheads can never disagree.
    arch_frac: float | None = None
    recorded = _recorded_saccades(settings, trial_fix, trial_fix) if spatial else None
    if spatial and settings.show_saccades and len(trial_fix) > 1:
        sx, sy = _comparison_saccade_segments(
            trial_fix, recorded, class_series, keep, arch_frac=arch_frac
        )
        if sx:
            fig.add_trace(
                go.Scatter(
                    x=sx,
                    y=sy,
                    mode="lines",
                    line=dict(
                        color=style.saccade_color,
                        width=style.saccade_width,
                        dash=style.saccade_style,
                    ),
                    opacity=settings.saccade_opacity,
                    name=display_name,
                    meta="saccades",
                    legendgroup=display_name,
                    showlegend=False,
                    hoverinfo="skip",
                ),
                row=cell.row,
                col=cell.col,
            )
    if spatial and settings.show_saccade_arrows and len(trial_fix) > 1:
        at_end = _track_end_arrows(track, settings, scales)
        heads = (
            _saccade_arrows(trial_fix, arch_frac, class_series, keep, at_end)
            if recorded is None
            else _recorded_arrows(recorded, arch_frac, class_series, keep, at_end)
        )
        if heads.x:
            fig.add_trace(
                go.Scatter(
                    x=heads.x,
                    y=heads.y,
                    mode="markers",
                    marker=_arrow_marker(heads, style.saccade_color, settings),
                    opacity=settings.saccade_opacity,
                    meta="saccades",
                    legendgroup=display_name,
                    showlegend=False,
                    hoverinfo="skip",
                ),
                row=cell.row,
                col=cell.col,
            )


def _add_comparison_chart_lines(
    fig: go.Figure, track: Track, settings: FigureSettings, cell: _Cell
) -> None:
    """A reading chart's saccade and fixation lines for one track."""
    style = track.style
    for line in _chart_lines(
        track.shown_fixations,
        (settings.x_field, settings.y_field),
        show_saccades=settings.show_saccades,
        show_fixations=settings.show_fixations,
        saccade_color=style.saccade_color,
        saccade_style=style.saccade_style,
        saccade_width=style.saccade_width,
        opacity=settings.saccade_opacity,
        fixation_color=style.fixation_color,
    ):
        line.legendgroup = track.name
        fig.add_trace(line, row=cell.row, col=cell.col)


class _FixationLook(NamedTuple):
    """How a comparison track's fixation markers draw: the marker, whether a
    numeric column fills it, the order labels' font and position, and the
    hover's data, template and publication events."""

    marker: dict[str, Any]
    metric_color: bool
    order_font: dict[str, Any]
    order_position: str
    customdata: np.ndarray | None
    hovertemplate: str
    events: dict[str, Any]


def _comparison_fixation_look(
    track: Track, settings: FigureSettings, scales: TrackScales
) -> _FixationLook:
    """Resolve a comparison track's fixation marker, order labels and hover."""
    trial_fix = track.shown_fixations
    style, fixation_color = track.style, track.style.fixation_color
    spatial = (settings.x_field, settings.y_field) == ("x", "y")
    sizes = _track_sizes(track, scales)
    # Metric colouring ("Color fixations by") when a numeric column is chosen:
    # colour the FILL by the metric (shared colorscale/range across both
    # scanpaths) and keep the per-scanpath flat colour as the marker OUTLINE so
    # A/B stay distinguishable. Otherwise the fill is the flat per-scanpath colour.
    color_by = settings.color_by
    metric_color = _numeric_color_column(trial_fix, color_by)
    fill = fixation_color
    scale = {}
    if metric_color:
        fill = trial_fix[color_by]
        colorbar = None if scales.colorbar_track is None else scales.colorbar
        scale = _fixation_scale(
            settings, cast("str", color_by), scales.color_range, colorbar
        )
    elif track.category_colors is not None:
        fill = trial_fix["_category_color"].tolist()
    marker = _styled_fixation_marker(
        settings,
        sizes,
        fill,
        opacity=style.fixation_opacity,
        hollow=style.hollow_fixations,
        side_color=fixation_color
        if metric_color or track.category_colors is not None
        else None,
        **scale,
    )
    order_font = _figure_font(settings)
    order_font["color"] = fixation_color
    if settings.fixation_index_font_size is not None:
        order_font["size"] = settings.fixation_index_font_size
    order_position = _order_textposition(settings.fixation_index_position)
    # The hover fields (the "Hover fields" multiselect under 👁️ Fixations)
    # reach the comparison figure too, so the control is not inert while
    # comparing. Same fallback list the static + animation builders use
    # when nothing is explicitly chosen, so the three render paths agree.
    hover_fields = (
        list(DEFAULT_FIXATION_HOVER_FIELDS)
        if settings.fixation_hover_fields is None
        else list(settings.fixation_hover_fields)
    )
    customdata, hovertemplate = _hover_payload(
        trial_fix, hover_fields, fixation=True, words=track.words
    )
    events = _publication_events(trial_fix, spatial=spatial, side=track.side)
    return _FixationLook(
        marker,
        metric_color,
        order_font,
        order_position,
        customdata,
        hovertemplate,
        events,
    )


def _comparison_fixation_traces(
    track: Track, settings: FigureSettings, look: _FixationLook
) -> list[Any]:
    """A comparison track's fixation markers, their order labels and colour
    bar, and the legend entry naming the track when its markers cannot."""
    trial_fix = track.shown_fixations
    display_name, fixation_color = track.name, track.style.fixation_color
    fields = (settings.x_field, settings.y_field)
    color_by = settings.color_by
    marker, metric_color = look.marker, look.metric_color
    glyph = FIXATION_GLYPH_SYMBOLS.get(settings.fixation_symbol or "")
    # The trace's own legend swatch would mislead under category colours (it
    # shows the first fixation's category) and cannot draw a glyph (♥), so in
    # either case a separate entry names the scanpath.
    own_entry = track.category_colors is not None or bool(glyph)
    if glyph:
        # ♥ as text, as on the static figure (`_glyph_scatter_traces`);
        # the index labels and a numeric colour bar get traces of their own.
        traces = _glyph_scatter_traces(
            trial_fix[fields[0]],
            trial_fix[fields[1]],
            marker,
            glyph,
            name=display_name,
            legendgroup=display_name,
            showlegend=False,
            hovertemplate=f"{display_name}<br>{look.hovertemplate}",
            customdata=look.customdata,
            meta=look.events,
        )
        if settings.show_fixation_index:
            traces.append(
                go.Scatter(
                    x=trial_fix[fields[0]],
                    y=trial_fix[fields[1]],
                    mode="text",
                    text=trial_fix["order_in_trial"],
                    textposition=look.order_position,
                    textfont=look.order_font,
                    name=f"{display_name} · index",
                    meta={"scanpath_layer": "fixations", "scanpath_role": "number"},
                    legendgroup=display_name,
                    showlegend=False,
                    hoverinfo="skip",
                )
            )
        bar = _glyph_colorbar_trace(marker, trial_fix[color_by] if metric_color else ())
        if bar is not None:
            traces.append(bar)
    else:
        traces = [
            go.Scatter(
                x=trial_fix[fields[0]],
                y=trial_fix[fields[1]],
                mode="markers+text" if settings.show_fixation_index else "markers",
                marker=marker,
                name=display_name,
                legendgroup=display_name,
                showlegend=settings.show_legend and not own_entry,
                text=trial_fix["order_in_trial"]
                if settings.show_fixation_index
                else None,
                textposition=look.order_position,
                textfont=look.order_font,
                hovertemplate=f"{display_name}<br>{look.hovertemplate}",
                customdata=look.customdata,
                meta=look.events,
            )
        ]
    if settings.show_legend and own_entry:
        traces.append(
            _track_legend_entry(
                display_name,
                fixation_color,
                settings.fixation_symbol,
                coloured=metric_color or track.category_colors is not None,
            )
        )
    return traces


def _add_comparison_flag_overlays(
    fig: go.Figure,
    track: Track,
    settings: FigureSettings,
    flags: dict[str, dict[str, Any]],
    *,
    sizes: np.ndarray,
    cell: _Cell,
) -> None:
    """Overlay the track's *Highlight* fixation flags in their flag markers.
    ``sizes`` are the track's shown markers' diameters."""
    trial_fix, words = track.shown_fixations, track.words
    display_name, fixation_color = track.name, track.style.fixation_color
    fields = (settings.x_field, settings.y_field)
    overlay = _fixation_flag_masks(trial_fix, words, flags, modes=("Highlight",))
    for cat in FIXATION_FLAG_CATEGORIES:
        spec = flags.get(cat, {})
        if spec.get("mode") != "Highlight" or cat not in overlay:
            continue
        caught = overlay[cat].to_numpy(dtype=bool)
        hits = trial_fix[caught]
        if hits.empty:
            continue
        name = FIXATION_FLAG_CATEGORIES[cat].label
        fig.add_trace(
            go.Scatter(
                x=hits[fields[0]],
                y=hits[fields[1]],
                mode="markers",
                marker=_flag_marker(
                    spec, sizes[caught], outline=fixation_color, width=1.5
                ),
                name=f"{display_name} · {name}",
                meta={"scanpath_layer": "fixations", "scanpath_role": "highlight"},
                legendgroup=display_name,
                showlegend=settings.show_legend,
                hovertemplate=(
                    f"{display_name} · {name} fixation<br>"
                    f"{plotly_literal(_chart_axis_title(fields[0]))}: %{{x:.2f}}<br>"
                    f"{plotly_literal(_chart_axis_title(fields[1]))}: %{{y:.2f}}<extra></extra>"
                ),
            ),
            row=cell.row,
            col=cell.col,
        )


def _add_track(
    fig: go.Figure,
    track: Track,
    settings: FigureSettings,
    scales: TrackScales,
    cell: _Cell = _FIGURE_CELL,
) -> None:
    """One track in its panel: its raw gaze, then its scanpath over it."""
    _add_track_raw_gaze(fig, track, settings, cell)
    _add_comparison_fixation_trace(fig, track, settings, scales, cell)


def _word_id_keys(values: pd.Series) -> pd.Series:
    """Word ids as join keys that mean the same thing on both frames.

    The words table and the fixations table routinely disagree on dtype: word
    boxes carry an integer ``word_id`` while a fixation's is a float, because it
    is NaN wherever the fixation landed outside every box. A plain ``str()`` then
    yields ``"7"`` on one side and ``"7.0"`` on the other, so a keyed join
    silently matches nothing, leaving the comparison heatmap empty. Whole
    numbers lose the decimal tail here; anything non-numeric
    keeps its stripped string, so datasets with string word ids still join.
    """
    numeric = pd.to_numeric(values, errors="coerce")
    integral = numeric.notna() & (numeric % 1 == 0)
    text = values.astype(str).str.strip()
    if not integral.any():
        return text
    return text.mask(integral, numeric.where(integral, 0).astype("int64").astype(str))


def _word_heatmap_values(
    words: pd.DataFrame, fixations: pd.DataFrame, weights: pd.Series | None
) -> dict[str, float]:
    """Count or sum dwell by the fixation's word. A recorded blank stays blank."""
    if words.empty or fixations.empty or "word_id" not in words:
        return {}
    from ..analysis.measures import assign_fixations_to_words

    ids = assign_fixations_to_words(fixations, words)["word_id"]
    valid = ids.notna()
    keys = _word_id_keys(ids[valid])
    if weights is None:
        return cast("dict[str, float]", keys.value_counts().to_dict())
    return cast(
        "dict[str, float]",
        pd.to_numeric(weights[valid], errors="coerce").groupby(keys).sum().to_dict(),
    )


class WordHeatmap(NamedTuple):
    """A comparison's word-box heatmap: each reading's value per word key, on
    one transformed colour range, and the colour bar's title."""

    values: list[dict[str, float]]
    z_min: float
    z_max: float
    title: str


#: A comparison drawing no heatmap.
_NO_HEATMAP = WordHeatmap([], 0.0, 1.0, "")


def _comparison_word_heatmap_data(
    readings: Sequence[tuple[pd.DataFrame, pd.DataFrame]],
    *,
    metric: str | None,
    heatmap_color_range: tuple[float, float] | None,
    heatmap_norm: str,
) -> WordHeatmap:
    """Each reading's word values, from its ``(words, fixations)``, and one
    shared transformed colour range."""
    value_maps: list[dict[str, float]] = []
    all_values: list[float] = []
    duration_weighted = metric == "duration_ms"
    for words, fixations in readings:
        values = _word_heatmap_values(
            words,
            fixations,
            fixations.get("duration_ms") if duration_weighted else None,
        )
        value_maps.append(values)
        all_values.extend(value for value in values.values() if value > 0)
    if heatmap_color_range is not None:
        raw_min, raw_max = map(float, heatmap_color_range)
    elif all_values:
        # Auto starts at 0, as the single-trial word heatmap does.
        raw_min, raw_max = 0.0, max(all_values)
    else:
        raw_min, raw_max = 0.0, 1.0
    z_min = float(_apply_heatmap_norm(raw_min, heatmap_norm))
    z_max = float(_apply_heatmap_norm(raw_max, heatmap_norm))
    if z_max <= z_min:
        z_max = z_min + 1.0
    title = _WORD_DWELL_TITLE if duration_weighted else "Fixation count"
    return WordHeatmap(value_maps, z_min, z_max, title)


def _comparison_heatmap_shapes(
    words: pd.DataFrame,
    values: dict[str, float],
    colorscale: str,
    heatmap: WordHeatmap,
    settings: FigureSettings,
) -> list[dict[str, Any]]:
    """Tint each word box by one reading's ``values`` on the comparison's
    shared colour range (`_tint_rects`)."""
    if words.empty or not values or "word_id" not in words.columns:
        return []
    raw = _word_id_keys(words["word_id"]).map(values).fillna(0).to_numpy(dtype=float)
    shapes, _ = _tint_rects(
        words, raw, colorscale, (heatmap.z_min, heatmap.z_max), settings
    )
    return shapes


def _strip_rect(rect: dict[str, Any], part: int, parts: int) -> dict[str, Any]:
    """The ``part``-th of ``parts`` equal vertical strips of a word-box tint,
    from the left. Only the interior cuts move, so the outer edges stay the
    box's own."""
    left, right = rect["x0"], rect["x1"]
    out = dict(rect)
    if part > 0:
        out["x0"] = left + (right - left) * part / parts
    if part < parts - 1:
        out["x1"] = left + (right - left) * (part + 1) / parts
    return out


def _comparison_heatmap_colorbar_trace(
    *,
    colorscale: str,
    z_min: float,
    z_max: float,
    title: str,
    settings: FigureSettings,
) -> go.Scatter:
    norm = settings.heatmap_norm
    return go.Scatter(
        x=[None],
        y=[None],
        mode="markers",
        marker=_heatmap_colorbar_marker(
            colorscale,
            (z_min, z_max),
            "Word boxes",
            settings,
            _colorbar_dict(
                _heatmap_title(title, norm), **_colorbar_style(settings, "heatmap")
            )
            | _heatmap_ticks(z_min, z_max, norm, counts=title == "Fixation count"),
        ),
        showlegend=False,
        hoverinfo="skip",
        name="comparison heatmap colorbar",
        meta="heatmap",
    )


def _comparison_heatmap_colorbar_traces(
    tracks: Sequence[Track],
    heatmap: WordHeatmap,
    settings: FigureSettings,
    *,
    overlay: bool,
) -> list[go.Scatter]:
    """The comparison heatmap's colour bar(s): none when no word is tinted, one
    while the scanpaths share a colour scale, else one per scanpath on the same
    range (`_arrange_colorbars` sets them side by side). The overlay's titles
    say which strip of each box is whose."""
    if not (settings.show_heatmap_colorbar and any(heatmap.values)):
        return []
    scales = [track.style.heatmap_colorscale for track in tracks]
    letters = [track.side for track in tracks]
    if len(tracks) == 2:
        strips: Sequence[str] = ("left", "right")
        shared_note = " · A left half, B right"
    else:
        strips = [f"strip {n}" for n in range(1, len(tracks) + 1)]
        shared_note = f" · {', '.join(letters)} left to right"
    sides = (
        [f"{strip} {letter}" for strip, letter in zip(strips, letters)]
        if overlay
        else letters
    )
    if len(set(scales)) == 1:
        named = [(scales[0], shared_note if overlay else "")]
    else:
        named = [(scale, f" · {side}") for scale, side in zip(scales, sides)]
    return [
        _comparison_heatmap_colorbar_trace(
            colorscale=scale,
            z_min=heatmap.z_min,
            z_max=heatmap.z_max,
            title=heatmap.title + suffix,
            settings=settings,
        )
        for scale, suffix in named
    ]


@dataclass(frozen=True, eq=False)
class _Comparison:
    """Two tracks ready to draw, with what a comparison adds to them: the
    shared scales, the word-box heatmap, the shared category legend, and which
    colour bars take room."""

    tracks: tuple[Track, ...]
    scales: TrackScales
    heatmap: WordHeatmap
    category_legend: list[tuple[str, str]]
    category_label: str
    colorbar_right: bool
    colorbar_below: bool


def _comparison_color_range(
    tracks: Sequence[Track], settings: FigureSettings
) -> tuple[float, float] | None:
    """The fixation colour range every track shares: the figure's, else, when
    colouring by a numeric column, the extent of the values the tracks draw."""
    if settings.fixation_color_range is not None:
        return settings.fixation_color_range
    color_by = settings.color_by
    shown = [
        track.shown_fixations[color_by]
        for track in tracks
        if _numeric_color_column(track.fixations, color_by)
    ]
    values = pd.concat(shown) if shown else pd.Series(dtype=float)
    finite = values[np.isfinite(values)]
    if not finite.empty:
        return (float(finite.min()), float(finite.max()))
    return None


def _numeric_color_column(fixations: pd.DataFrame, color_by: str | None) -> bool:
    """Whether ``color_by`` colours ``fixations`` by a numeric column."""
    return bool(
        color_by
        and color_by != "line"
        and color_by in fixations.columns
        and pd.api.types.is_numeric_dtype(fixations[color_by])
    )


def _colorbar_track(tracks: Sequence[Track], settings: FigureSettings) -> int | None:
    """The index of the first track that draws its fixations filled by a
    numeric column — the one to draw the figure's colour bar — else ``None``
    (the bar or the fixations off, no numeric *Color by*, nothing left to
    draw, or only hollow markers, which carry no bar)."""
    if not (settings.show_fixations and settings.show_fixation_colorbar):
        return None
    return next(
        (
            idx
            for idx, track in enumerate(tracks)
            if not track.style.hollow_fixations
            and _numeric_color_column(track.fixations, settings.color_by)
            and np.isfinite(track.shown_fixations[settings.color_by]).any()
        ),
        None,
    )


def _comparison_tracks(
    pages: Sequence[tuple[pd.DataFrame, pd.DataFrame]],
    trials: Sequence[tuple[str, str]],
    settings: FigureSettings,
    raw_gaze: pd.DataFrame | None,
) -> _Comparison:
    """Each compared reading (A, B and up to two more) as a track, and what the
    comparison shares across them.

    On reading-chart axes each track's fixations and samples are projected on
    the chart's fields (elapsed seconds from the reading's own first onset), and
    a field that is numeric in one dataset and text in the other is coerced.
    """
    fields = (settings.x_field, settings.y_field)
    spatial = fields == ("x", "y")
    overrides = scanpath_styles(settings, len(trials))
    tracks = []
    for idx, trial in enumerate(trials):
        participant, trial_id = trial
        words, fixations = pages[idx]
        trial_words = _finite_for_plotting(words, drop_on=_WORD_BOX_COLUMNS)
        trial_fix = in_fixation_order(_finite_for_plotting(fixations))
        if settings.redact_text:
            trial_words, trial_fix = (
                redact_word_text(trial_words),
                without_word_keys(trial_fix),
            )
        samples = _comparison_raw_gaze(
            raw_gaze, idx, trial, show=settings.show_raw_gaze
        )
        if not spatial:
            trial_fix, samples = chart_axes.comparison_coordinates(
                trial_fix, samples, fields, trial_words
            )
            if chart_axes.drawable_fixations(fields, trial_fix):
                # A field can be numeric in one dataset and text in the other.
                trial_fix = trial_fix.assign(
                    **{
                        field: pd.to_numeric(trial_fix[field], errors="coerce")
                        for field in fields
                    }
                )
            else:
                trial_fix = trial_fix.iloc[:0]
        name = resolve_trial_display_name(
            participant, trial_id, trial_words, settings.trial_labels, idx
        )
        tracks.append(
            Track(
                side=COMPARE_SIDE_LETTERS[idx],
                name=plotly_literal(name),
                words=trial_words,
                fixations=trial_fix,
                raw_gaze=samples,
                style=SideStyle.resolve(idx, overrides[idx], settings),
            )
        )
    color_by, color_by_line = settings.color_by, settings.color_by_line
    # A categorical column or colour-by-line: one category→colour mapping for
    # both readings, each reading's lines against its own word boxes.
    category_colors, category_legend = _shared_category_colors(
        [
            _fixation_category_labels(
                t.fixations, t.words, color_by, color_by_line=color_by_line
            )
            for t in tracks
        ],
        avoid=[t.style.fixation_color for t in tracks],
        vocabulary=_color_vocabulary(settings, color_by, color_by_line=color_by_line),
    )
    tracks = tuple(
        replace(t, category_colors=colors)
        for t, colors in zip(tracks, category_colors, strict=True)
    )
    heatmap = (
        _comparison_word_heatmap_data(
            [(t.words, t.fixations) for t in tracks],
            metric=settings.heatmap_metric,
            heatmap_color_range=settings.heatmap_color_range,
            heatmap_norm=settings.heatmap_norm,
        )
        if settings.show_heatmap and spatial
        else _NO_HEATMAP
    )
    bar_track = _colorbar_track(tracks, settings)
    reserves = _colorbar_reserves(
        (bar_track is not None, settings.fixation_colorbar_orientation),
        (
            bool(settings.show_heatmap and settings.show_heatmap_colorbar)
            and any(heatmap.values),
            settings.heatmap_colorbar_orientation,
        ),
    )
    return _Comparison(
        tracks=tracks,
        scales=TrackScales(
            duration=_comparison_duration_scale(settings, tracks),
            color_range=_comparison_color_range(tracks, settings),
            colorbar=_colorbar_style(settings, "fixation"),
            colorbar_track=bar_track,
        ),
        heatmap=heatmap,
        category_legend=category_legend,
        category_label=("line" if (color_by_line or color_by == "line") else color_by)
        or "",
        colorbar_right=reserves["colorbar_right"],
        colorbar_below=reserves["colorbar_below"],
    )


def _chart_comparison(cmp: _Comparison, settings: FigureSettings) -> go.Figure:
    """The readings on reading-chart axes: all in one panel for an overlay,
    else one panel each on shared numeric ranges."""
    from plotly.subplots import make_subplots

    tracks = cmp.tracks
    fields = (settings.x_field, settings.y_field)
    overlaid = settings.layout == "overlay"
    is_stacked = settings.layout == "stacked"
    count = len(tracks)
    rows, cols = (1, 1) if overlaid else (count, 1) if is_stacked else (1, count)
    titles = [f"{track.side} · {track.name}" for track in tracks]
    fig = make_subplots(
        rows=rows,
        cols=cols,
        # One panel names both readings, so it still says which is which
        # with the legend off; a line each keeps two long names in its width.
        subplot_titles=["<br>".join(titles)] if overlaid else titles,
        horizontal_spacing=0.13,
        vertical_spacing=0.18,
    )
    fig.update_annotations(name=_PANEL_NAME)
    # Each panel's readings with nothing on these axes, keyed by panel.
    empty: dict[_Cell, list[str]] = {}
    for idx, track in enumerate(tracks):
        cell = (
            _Cell(1, 1)
            if overlaid
            else _Cell(idx + 1, 1)
            if is_stacked
            else _Cell(1, idx + 1)
        )
        first_trace = len(fig.data)
        _add_track(fig, track, settings, cmp.scales.for_track(idx), cell)
        drawn = any(_trace_has_points(t) for t in fig.data[first_trace:])
        empty.setdefault(cell, [])
        if not drawn:
            empty[cell].append(track.side)
    for (row, col), sides in empty.items():
        if not sides:
            continue
        # An overlay panel holding one empty reading names it; a panel
        # with nothing drawn at all says so plainly.
        partial = overlaid and len(sides) == 1
        fig.add_annotation(
            text=(
                f"No data for {sides[0]} on these axes"
                if partial
                else "No data on these axes"
            ),
            x=0.5,
            y=0.5,
            xref="x domain",
            yref="y domain",
            row=row,
            col=col,
            showarrow=False,
        )
    sample_axis = all(track.fixations.empty for track in tracks)
    for coord, field, update in zip(
        ("x", "y"), fields, (fig.update_xaxes, fig.update_yaxes), strict=True
    ):
        limits = _chart_axis_range(
            fig.data, coord, reverse=_chart_axis_reversed(settings, coord, field)
        )
        tick_options = {}
        if limits and field in {
            "order_in_trial",
            "order_in_screen",
            "fixation_id",
            "word_id",
            SAMPLE_INDEX,
        }:
            tick_options = dict(
                tick0=1, dtick=max(1, math.ceil(abs(limits[1] - limits[0]) / 10))
            )
        update(
            title_text=_chart_axis_title(field, "raw_gaze" if sample_axis else None),
            **tick_options,
            range=limits,
            showgrid=True,
            zeroline=False,
            automargin=True,
        )
    if settings.show_fixations:
        _add_category_legend(fig, cmp.category_legend, cmp.category_label)
    fig.update_layout(
        width=1000,
        height=400 * len(tracks) if is_stacked else 480,
        template="plotly_white",
        font=_figure_font(settings),
        plot_bgcolor=settings.background_color,
        paper_bgcolor=settings.background_color,
        margin=dict(t=90 if overlaid else 62, l=70, r=55, b=70),
    )
    return _style_chart_axes(fig, settings)


def _split_comparison(cmp: _Comparison, settings: FigureSettings) -> go.Figure:
    """One panel per reading on screen axes, in a row (side by side) or a
    column (stacked).

    Each panel computes its **own** axis ranges from its reading's words and
    fixations, which is what lets the panels sit in different coordinate
    spaces at all.

    The stimulus-page background image is added to every panel. B may come
    from another corpus, so B's panel takes ``stimulus_image_b`` (and its
    size/origin) when given; otherwise it shows A's page on a same-dataset
    comparison (``canvas_b`` unset) and none across datasets. C and D read
    ``stimulus_images_extra`` / ``canvases_extra`` the same way.

    Likewise ``canvas_b``: B's screen, defaulting to A's. It feeds B's axis
    ranges *and* its label-fitting pair, so B's reading text stays true-to-scale
    on **B's** monitor rather than being sized against A's.
    """
    from plotly.subplots import make_subplots

    tracks, heatmap = cmp.tracks, cmp.heatmap
    is_stacked = settings.layout == "stacked"
    panel_canvas, panel_ranges, (total_width, total_height) = _split_geometry(
        tracks, settings
    )
    panel_images = _split_panel_images(settings, len(tracks))
    # A colour bar gets its own reserved band — below the panels when horizontal,
    # to their right when vertical — so the figure grows by it rather
    # than Plotly's automargin shrinking the panels under text already sized for
    # them (the single-trial figure's `_decoration_margins` rule).
    bottom_px = _COLORBAR_BOTTOM_PX if cmp.colorbar_below else 0
    right_px = _COLORBAR_RESERVE_PX if cmp.colorbar_right else 0
    grid_left, grid_bottom = _grid_reserves(
        show=settings.show_coordinate_grid,
        font_px=settings.coordinate_grid_font_size,
    )
    # The top band holds the panels' names on their top edge and, above them,
    # the legend's own row; it is sized once the legend's entries are known, and
    # the figure grows by it, so it never takes height from the panels.
    figure_width = total_width + grid_left + right_px
    figure_height = total_height + bottom_px + grid_bottom
    plot_area = (max(total_width, 1), max(total_height, 1))
    titles = [f"{track.side} · {track.name}" for track in tracks]
    count = len(tracks)
    if is_stacked:
        fig = make_subplots(
            rows=count,
            cols=1,
            # The 40 px gap per panel `_split_geometry` reserves.
            vertical_spacing=0.08 if count == 2 else 0.16 / count,
            subplot_titles=titles,
        )
    else:
        fig = make_subplots(
            rows=1,
            cols=count,
            horizontal_spacing=0.04 if count == 2 else 0.08 / count,
            subplot_titles=titles,
        )
    fig.update_annotations(name=_PANEL_NAME)

    all_shapes: list[Any] = []
    for idx, track in enumerate(tracks):
        cell = _Cell(idx + 1, 1) if is_stacked else _Cell(1, idx + 1)
        suffix = "" if idx == 0 else str(idx + 1)
        xref, yref = f"x{suffix}", f"y{suffix}"
        x_range, y_range = panel_ranges[idx]
        # This panel's data→screen scale, from the subplot space it actually
        # gets in the final figure: its domain's share of the plot area, then
        # the equal-aspect constraint, which shrinks whichever side has room
        # to spare.
        x_domain = fig.layout[f"xaxis{suffix}"].domain
        y_domain = fig.layout[f"yaxis{suffix}"].domain
        panel_scale = _display_scale(
            x_range,
            y_range,
            (x_domain[1] - x_domain[0]) * plot_area[0],
            (y_domain[1] - y_domain[0]) * plot_area[1],
        )

        # Stimulus-page background image, one per panel, UNDER every trace —
        # the cell binds it to this panel's axes. B may carry its own; on a
        # same-dataset pair it falls back to A's (see `_split_panel_images`).
        _add_stimulus_image(fig, settings, panel_images[idx], cell)
        if settings.show_heatmap:
            all_shapes.extend(
                dict(rect, xref=xref, yref=yref)
                for rect in _comparison_heatmap_shapes(
                    track.words,
                    heatmap.values[idx],
                    track.style.heatmap_colorscale,
                    heatmap,
                    settings,
                )
            )
        if settings.show_word_boxes and not track.words.empty:
            all_shapes.extend(
                dict(box, xref=xref, yref=yref) for box in track.word_boxes()
            )
        all_shapes.extend(
            _span_borders(fig, track.words, settings, xref=xref, yref=yref)
        )
        if settings.show_plot_frame:
            all_shapes.append(
                _plot_frame(x_range, y_range, settings, xref=xref, yref=yref)
            )
        # The panel's text under its scanpath, as on a single reading's figure.
        if settings.show_text:
            _add_word_labels(fig, track.words, settings, panel_scale, cell)
        _add_track(fig, track, settings, cmp.scales.for_track(idx), cell)
        xaxis, yaxis = _spatial_axes(
            x_range,
            y_range,
            settings,
            (
                round((x_range[1] - x_range[0]) * panel_scale),
                round((y_range[0] - y_range[1]) * panel_scale),
            ),
            anchor=xref,
        )
        fig.update_layout(**{f"xaxis{suffix}": xaxis, f"yaxis{suffix}": yaxis})

    if settings.show_heatmap:
        for trace in _comparison_heatmap_colorbar_traces(
            tracks, heatmap, settings, overlay=False
        ):
            fig.add_trace(trace)
    _add_category_legend(fig, cmp.category_legend, cmp.category_label)

    fig.update_layout(
        height=figure_height,
        width=figure_width,
        autosize=False,
        margin=dict(l=grid_left, r=right_px, t=0, b=bottom_px + grid_bottom),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            xanchor="right",
            x=1,
            font=_compare_legend_font(settings.base_font_size, settings.font_family),
        ),
        template="plotly_white",
        plot_bgcolor=settings.background_color,
        paper_bgcolor=settings.background_color,
        font=_figure_font(settings),
        shapes=all_shapes,
    )
    # Both rows are placed in px above the panels' top edge — a paper fraction
    # would rise with a tall stacked figure, out of the band and into the
    # title's, which `export.annotate_figure` adds above it.
    names_row_px = _panel_names_px(fig)
    legend_px = _default_legend_height(fig)
    top_px = names_row_px + legend_px
    fig.update_layout(
        height=figure_height + top_px,
        margin_t=top_px,
        legend_y=1.0 + names_row_px / plot_area[1],
        meta={
            **(fig.layout.meta or {}),
            "scanpath_panels": {
                "layout": settings.layout,
                "canvases": panel_canvas,
                "fixation_range": cmp.scales.color_range,
                "heatmap_color_range": _heatmap_limits(heatmap, settings),
                "labels": titles,
            },
        },
    )
    return fig


def _split_geometry(
    tracks: Sequence[Track], settings: FigureSettings
) -> tuple[
    list[tuple[int, int]], list[tuple[list[float], list[float]]], tuple[int, int]
]:
    """Each split panel's screen and axis ranges, and the panels' size together.

    A panel's screen is its reading's: B's is ``canvas_b`` and C's and D's
    their ``canvases_extra`` entry, each falling back to A's, which is every
    same-dataset comparison. Its axis ranges come from its own words and
    fixations.

    The size is chosen before anything is sized against it, from each panel's
    share of its screen. Panels that share a screen reuse the last panel's
    fit. *Different* screens can't be reconciled that way: the panels then
    get the widest / tallest fit of them all, so none is clipped. (Which is
    also why the caption in `tabs._render_comparison_figure` says sizes are not
    comparable across panels — each panel is true-to-scale on its own monitor.)
    The word labels are *not* sized from this fit: they are sized from the
    subplot space each panel finally gets."""
    canvas_width, canvas_height = settings.canvas_width, settings.canvas_height
    is_stacked = settings.layout == "stacked"
    count = len(tracks)
    own_canvases = _own_canvases(settings, count)
    panel_canvas = [
        (int(own[0]), int(own[1])) if own else (canvas_width, canvas_height)
        for own in own_canvases
    ]
    panel_ranges: list[tuple[list[float], list[float]]] = []
    panel_fits: list[tuple[int, int]] = []
    for track, (panel_cw, panel_ch) in zip(tracks, panel_canvas):
        x_range, y_range, *_ = compute_axis_ranges(
            panel_cw,
            panel_ch,
            (track.fixations, "x", "y"),
            (track.raw_gaze, "x", "y"),
            word_frames=[track.words] if not track.words.empty else [],
            fit_to_monitor=settings.fit_to_monitor,
            crop_margin=settings.crop_margin,
            x_limits=settings.x_range,
            y_limits=settings.y_range,
        )
        panel_ranges.append((x_range, y_range))
        panel_fits.append(
            fit_display_size(
                panel_cw if is_stacked else panel_cw // count,
                panel_ch,
                x_range,
                y_range,
                spatial_axes=True,
            )
        )
    if all(own is None for own in own_canvases):
        panel_w, panel_h = panel_fits[-1]
    else:
        panel_w = max(fit[0] for fit in panel_fits)
        panel_h = max(fit[1] for fit in panel_fits)
    size = (
        (panel_w, panel_h * count + 40 * (count - 1))
        if is_stacked
        else (panel_w * count, panel_h)
    )
    return panel_canvas, panel_ranges, size


def _own_canvases(settings: FigureSettings, count: int) -> list[tuple[int, int] | None]:
    """Each of ``count`` panels' own screen, ``None`` where it shares A's."""
    return [
        None,
        settings.canvas_b,
        *(_extra_entry(settings.canvases_extra, idx) for idx in range(2, count)),
    ][:count]


def _split_panel_images(settings: FigureSettings, count: int = 2) -> list[_PageImage]:
    """Each split panel's stimulus page as ``(image, size, origin)``, A's first.

    Inheriting A's page is right for a same-dataset pair (two readings of the
    same text) and *wrong* across datasets — a PoTeC panel with a OneStop page
    under it is a picture of two different things. So a panel with its own
    screen (``canvas_b`` / ``canvases_extra``, i.e. a cross-dataset reading)
    draws only an image explicitly given for it, and otherwise draws none."""
    image_a = _stimulus_page(settings)
    given: list[_PageImage | None] = [
        image_a,
        (
            settings.stimulus_image_b,
            settings.stimulus_image_size_b,
            settings.stimulus_image_origin_b,
        ),
        *(_extra_entry(settings.stimulus_images_extra, idx) for idx in range(2, count)),
    ][:count]
    own_canvases = _own_canvases(settings, count)
    images: list[_PageImage] = [image_a]
    for idx in range(1, count):
        own = given[idx]
        if own is not None and own[0] is not None:
            images.append(own)
        elif own_canvases[idx] is None:
            images.append(image_a)
        else:
            images.append((None, None, None))
    return images


def _heatmap_limits(
    heatmap: WordHeatmap, settings: FigureSettings
) -> list[float] | None:
    """The word heatmap's value range as the panels' metadata records it, in the
    metric's own units (a log scale's limits back from log space), or ``None``
    without a heatmap."""
    if not settings.show_heatmap:
        return None
    if settings.heatmap_norm == "Log":
        return [float(np.expm1(heatmap.z_min)), float(np.expm1(heatmap.z_max))]
    return [heatmap.z_min, heatmap.z_max]


def _compare_stimulus_sides(value: str | None, count: int = 2) -> tuple[bool, ...]:
    """``compare_stimulus`` → whether each of ``count`` scanpaths draws its
    stimulus: ``"a"`` … ``"d"`` names the one that does, anything else is all.

    Tolerant of an unrecognised value on purpose: this reads a share-link param
    and a saved config, and drawing every set of boxes is the honest fallback —
    it shows what is there rather than silently hiding one reading's AOIs. A
    letter past ``count`` names no scanpath here, so it falls back the same way.
    """
    normalized = str(value or "both").strip().lower()
    letters = COMPARE_SIDE_LETTERS.lower()[:count]
    if len(normalized) == 1 and normalized in letters:
        return tuple(letter == normalized for letter in letters)
    return (True,) * count


def scanpath_styles(
    settings: FigureSettings, count: int
) -> list[dict[str, Any] | None]:
    """Each of ``count`` comparison scanpaths' style override, A first."""
    styles = [settings.style_a, settings.style_b, *settings.styles_extra]
    return [styles[idx] if idx < len(styles) else None for idx in range(count)]


def _extra_entry(values: Sequence[_Entry], idx: int) -> _Entry | None:
    """Scanpath ``idx``'s entry in one of the ``*_extra`` settings (``idx`` ≥ 2
    counts from C), ``None`` where the sequence stops short."""
    position = idx - 2
    return values[position] if 0 <= position < len(values) else None


def _add_overlay_heatmap(
    fig: go.Figure, cmp: _Comparison, settings: FigureSettings
) -> list[dict[str, Any]]:
    """The overlay's word heatmap: one set of boxes split into one vertical
    strip per reading, A's leftmost (halves for two). Adds its colour bars to
    ``fig`` and returns the boxes, for the layout's shapes."""
    if not settings.show_heatmap:
        return []
    tracks, heatmap = cmp.tracks, cmp.heatmap
    reference_words = next(
        (track.words for track in tracks if not track.words.empty), pd.DataFrame()
    )
    shapes: list[dict[str, Any]] = []
    for part, (track, values) in enumerate(zip(tracks, heatmap.values)):
        shapes.extend(
            _strip_rect(rect, part, len(tracks))
            for rect in _comparison_heatmap_shapes(
                reference_words,
                values,
                track.style.heatmap_colorscale,
                heatmap,
                settings,
            )
        )
    for trace in _comparison_heatmap_colorbar_traces(
        tracks, heatmap, settings, overlay=True
    ):
        fig.add_trace(trace)
    return shapes


def _overlay_comparison(cmp: _Comparison, settings: FigureSettings) -> go.Figure:
    """Both readings on one pair of screen axes, over the stimulus of the
    reading ``compare_stimulus`` names (both by default)."""
    tracks = cmp.tracks
    fig = go.Figure()
    # Stimulus-page background image, UNDER both scanpaths.
    _add_stimulus_image(fig, settings)
    # Every layout shape, in drawing order, set once at the end — as the static
    # figure does: each addition re-validates every shape already there.
    layout_shapes = _add_overlay_heatmap(fig, cmp, settings)

    x_range, y_range, *_ = compute_axis_ranges(
        settings.canvas_width,
        settings.canvas_height,
        *((track.fixations, "x", "y") for track in tracks),
        *((track.raw_gaze, "x", "y") for track in tracks),
        word_frames=[track.words for track in tracks if not track.words.empty],
        fit_to_monitor=settings.fit_to_monitor,
        crop_margin=settings.crop_margin,
        x_limits=settings.x_range,
        y_limits=settings.y_range,
    )
    # Both trials are overlaid on one shared canvas, so one display scale sizes
    # every word label true-to-scale (geometry is identical across the readings).
    fitted_w, fitted_h = fit_display_size(
        settings.canvas_width,
        settings.canvas_height,
        x_range,
        y_range,
        spatial_axes=True,
    )
    scale = _display_scale(x_range, y_range, fitted_w, fitted_h)

    draws_stimulus = _compare_stimulus_sides(settings.compare_stimulus, len(tracks))
    # The layers from the bottom up, as on a single reading's figure: every
    # reading's text, then every reading's samples, then the scanpaths. A
    # reading's text or redaction blocks drawn after an earlier scanpath would
    # cover its fixations, and a sample cloud another reading's.
    for track, drawn in zip(tracks, draws_stimulus, strict=True):
        if settings.show_word_boxes and drawn:
            layout_shapes += track.word_boxes()
        if settings.show_text and drawn:
            _add_word_labels(fig, track.words, settings, scale)
    for track in tracks:
        _add_track_raw_gaze(fig, track, settings)
    for idx, track in enumerate(tracks):
        _add_comparison_fixation_trace(fig, track, settings, cmp.scales.for_track(idx))
    # Keep the selected outlines above both readings' word-box fills.
    for track, drawn in zip(tracks, draws_stimulus, strict=True):
        if drawn:
            layout_shapes.extend(_span_borders(fig, track.words, settings))
    _add_category_legend(fig, cmp.category_legend, cmp.category_label)
    if settings.show_plot_frame:
        layout_shapes.append(_plot_frame(x_range, y_range, settings))

    # The optional top A/B legend gets reserved space above the plot so it
    # doesn't shrink the equal-aspect plot region (same fix as
    # make_scanpath_figure); with the legend hidden (the default) there is no
    # top band. A horizontal colour bar sits below the plot, so it reserves a
    # band there; a vertical one hangs off the right edge with no reserve.
    legend_on = settings.show_legend or bool(cmp.category_legend)
    top_px = _OVERLAY_TOP_PX if legend_on else 0
    bottom_px = _COLORBAR_BOTTOM_PX if cmp.colorbar_below else 0
    grid_left, grid_bottom = _grid_reserves(
        show=settings.show_coordinate_grid,
        font_px=settings.coordinate_grid_font_size,
    )
    xaxis, yaxis = _spatial_axes(
        x_range, y_range, settings, (fitted_w, fitted_h), automargin=False
    )
    fig.update_layout(
        height=fitted_h + top_px + bottom_px + grid_bottom,
        width=fitted_w + grid_left,
        autosize=False,
        showlegend=legend_on,
        margin=dict(l=grid_left, r=0, t=top_px, b=bottom_px + grid_bottom),
        xaxis=xaxis,
        yaxis=yaxis,
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="right",
            x=1,
            font=_compare_legend_font(settings.base_font_size, settings.font_family),
        ),
        template="plotly_white",
        plot_bgcolor=settings.background_color,
        paper_bgcolor=settings.background_color,
        font=_figure_font(settings),
    )
    fig.layout.shapes = (*(fig.layout.shapes or ()), *layout_shapes)
    return fig


def _render_comparison_figure(cmp: _Comparison, settings: FigureSettings) -> go.Figure:
    """Two scanpaths as tracks — overlaid on one pair of axes, or one panel each.

    The layouts differ only in where the tracks go: every track is drawn by the
    same functions, in its own `SideStyle`, on scales the two share.
    """
    if (settings.x_field, settings.y_field) != ("x", "y"):
        return _chart_comparison(cmp, settings)
    if settings.layout in {"side_by_side", "stacked"}:
        return _split_comparison(cmp, settings)
    return _overlay_comparison(cmp, settings)


# =============================================================================
# Line figure: metric convergence
# =============================================================================


def make_metric_convergence_figure(
    series: dict[str, Any],
    *,
    x_title: str,
    y_title: str,
    title: str,
    canvas_width: int,
    base_font_size: int,
    font_family: str,
    height: int = 340,
    y_range: tuple[float, float] = (0.0, 1.02),
    highlight_x_range: tuple[float, float] | None = None,
) -> go.Figure:
    """Line chart of a metric (one line per series) over a cumulative x axis.

    ``series`` maps a name to ``(xs, ys)``. Used by the Comparisons subtab to
    show how each matching reading's NLD vs. the selected scanpath evolves as
    more of the reading is included — either by cumulative fixation index or by
    elapsed time.
    Optionally shades ``highlight_x_range`` (e.g. the selected fixation window).
    """
    fig = go.Figure()
    font_settings = dict(family=font_family or CHART_FONT_FAMILY, size=base_font_size)
    has_data = False
    for i, (name, xy) in enumerate(series.items()):
        xs, ys = xy
        if not len(xs):
            continue
        has_data = True
        color = QUALITATIVE_PALETTE[i % len(QUALITATIVE_PALETTE)]
        fig.add_trace(
            go.Scatter(
                x=list(xs),
                y=list(ys),
                mode="lines+markers",
                name=str(name),
                line=dict(color=color, width=2),
                marker=dict(size=4, color=color),
                hovertemplate=(
                    f"{name}<br>{x_title}: %{{x}}<br>{y_title}: %{{y:.3f}}"
                    "<extra></extra>"
                ),
            )
        )
    if has_data and highlight_x_range is not None:
        lo, hi = highlight_x_range
        if hi > lo:
            fig.add_vrect(x0=lo, x1=hi, fillcolor="#6c757d", opacity=0.10, line_width=0)
    fig.update_layout(
        height=height,
        width=canvas_width,
        autosize=False,
        margin=dict(l=55, r=10, t=40, b=45),
        template="plotly_white",
        font=font_settings,
        xaxis=dict(title=x_title),
        yaxis=dict(title=y_title, range=list(y_range)),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        title=title,
    )
    if not has_data:
        fig.add_annotation(
            text="No data", showarrow=False, x=0.5, y=0.5, xref="paper", yref="paper"
        )
    return fig


def _resolve_figure_settings(
    settings: FigureSettings | Mapping[str, Any] | None,
    overrides: Mapping[str, Any],
) -> FigureSettings:
    """Resolve a settings object, the overrides on top; with none given, the
    canonical figure defaults apply under them."""
    return FigureSettings.from_mapping(settings, **dict(overrides))


def _counted_when_untimed(
    settings: FigureSettings, fixations: pd.DataFrame | None
) -> FigureSettings:
    """``settings`` with the heatmap counting fixations when they have no
    durations to add up: a dwell-time heatmap of no durations is blank."""
    placed = fixations is not None and not fixations.empty
    if (
        placed
        and settings.heatmap_metric == "duration_ms"
        and not has_durations(fixations)
    ):
        # A range pinned on a timed reading is in ms, not in fixations.
        return replace(settings, heatmap_metric="counts", heatmap_color_range=None)
    return settings


def make_scanpath_figure(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    *,
    settings: FigureSettings | Mapping[str, Any] | None = None,
    raw_gaze: pd.DataFrame | None = None,
    **overrides: object,
) -> go.Figure:
    """Build a static scanpath from one shared rendering-settings object.

    Keyword overrides remain useful for focused programmatic calls and tests;
    application code should pass ``settings=FigureSettings(...)`` so the same
    object can flow unchanged through UI, export, and headless surfaces.
    """
    resolved = _resolve_figure_settings(settings, overrides)
    resolved = _with_stimulus_pages(resolved, (words, fixations))
    resolved = _counted_when_untimed(resolved, fixations)
    fields_xy = (resolved.x_field, resolved.y_field)
    words = _finite_for_plotting(words, drop_on=_WORD_BOX_COLUMNS)
    if resolved.redact_text:
        readable, words = words, redact_word_text(words)
        fixations = without_word_keys(fixations)
        resolved = _with_redacted_picks(resolved, readable, words)
    fixations = _finite_for_plotting(fixations, fields_xy)
    if SAMPLE_INDEX in fields_xy:
        raw_gaze = chart_axes.with_sample_index(raw_gaze)
    if chart_axes.WORD_NUMBER in fields_xy:
        fixations = chart_axes.with_fixation_words(fixations, words)
        if raw_gaze is not None:
            raw_gaze = chart_axes.with_sample_words(raw_gaze, words)
    raw_gaze = _finite_for_plotting(raw_gaze, fields_xy)
    sample_fields = (*chart_axes.SAMPLE_FIELDS, chart_axes.WORD_NUMBER)
    if any(f in sample_fields and f not in fixations for f in fields_xy):
        if chart_axes.ELAPSED in fields_xy:
            fixations = chart_axes.with_origin(fixations)
        fixations = fixations.iloc[:0]
    with _labelled_columns(resolved.column_labels):
        fig = _render_scanpath_figure(
            words,
            fixations,
            settings=resolved,
            raw_gaze=raw_gaze,
        )
    _arrange_colorbars(fig)
    apply_legend_layout(
        fig,
        resolved.legend_layout,
        show_colors=resolved.show_color_legend,
        show_highlight=resolved.show_highlight_legend,
    )
    if resolved.show_fixations:
        maybe_add_duration_key(fig, resolved, resolved.marker_size_range, fixations)
    return fig


def make_scanpath_animation(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    *,
    settings: FigureSettings | Mapping[str, Any] | None = None,
    compact: bool | None = None,
    raw_gaze: pd.DataFrame | None = None,
    raw_gaze_b: pd.DataFrame | None = None,
    fixations_b: pd.DataFrame | None = None,
    words_b: pd.DataFrame | None = None,
    fixations_extra: Sequence[pd.DataFrame | None] = (),
    words_extra: Sequence[pd.DataFrame | None] = (),
    **overrides: object,
) -> go.Figure:
    """Build an animated replay from the shared rendering settings.

    ``fixations_b`` co-animates a second scanpath on the same clock, and
    ``fixations_extra`` up to two more (C, D); ``words_b`` / ``words_extra``
    are their own word boxes, for a reading of another text."""
    fig, _frame_step_ms = build_scanpath_replay(
        words,
        fixations,
        settings=settings,
        compact=compact,
        raw_gaze=raw_gaze,
        raw_gaze_b=raw_gaze_b,
        fixations_b=fixations_b,
        words_b=words_b,
        fixations_extra=fixations_extra,
        words_extra=words_extra,
        **overrides,
    )
    return fig


def build_scanpath_replay(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    *,
    settings: FigureSettings | Mapping[str, Any] | None = None,
    compact: bool | None = None,
    raw_gaze: pd.DataFrame | None = None,
    raw_gaze_b: pd.DataFrame | None = None,
    fixations_b: pd.DataFrame | None = None,
    words_b: pd.DataFrame | None = None,
    fixations_extra: Sequence[pd.DataFrame | None] = (),
    words_extra: Sequence[pd.DataFrame | None] = (),
    **overrides: object,
) -> tuple[go.Figure, float]:
    """:func:`make_scanpath_animation`, returning the grid step with the figure.

    ``(figure, frame_step_ms)``: pass the step to :func:`set_replay_clock` to
    re-time the replay at another speed or autoplay without rebuilding a
    frame."""
    if 2 + len(fixations_extra) > MAX_COMPARE_SCANPATHS:
        raise ValueError(
            f"A co-animation replays at most {MAX_COMPARE_SCANPATHS} scanpaths; "
            f"got {2 + len(fixations_extra)}."
        )
    extra_words: list[pd.DataFrame | None] = list(words_extra)
    extra_words += [None] * (len(fixations_extra) - len(extra_words))
    words_extra = extra_words[: len(fixations_extra)]
    resolved = _resolve_figure_settings(settings, overrides)
    # A replay marks no item picked by hand.
    resolved = replace(resolved, selected_words=None)
    raw_gaze = replay_frames.timed_samples(raw_gaze) if resolved.show_raw_gaze else None
    raw_gaze_b = (
        replay_frames.timed_samples(raw_gaze_b) if resolved.show_raw_gaze else None
    )
    has_b = (
        fixations_b is not None and not fixations_b.empty
    ) or raw_gaze_b is not None
    # The replay draws one page, under the text it draws: the named
    # scanpath's when `compare_stimulus` puts its words on screen, else A's.
    pages = [
        (words, fixations),
        (words_b, fixations_b),
        *zip(words_extra, fixations_extra),
    ]
    drawn = _compare_stimulus_sides(resolved.compare_stimulus, len(pages))
    shown = drawn.index(True) if drawn.count(True) == 1 else 0
    shown_fix = pages[shown][1]
    if shown and not (
        (shown_fix is not None and not shown_fix.empty) or (shown == 1 and has_b)
    ):
        shown = 0
    resolved = _with_stimulus_pages(resolved, pages[shown])
    words = _finite_for_plotting(words, drop_on=_WORD_BOX_COLUMNS)
    words_b = _finite_for_plotting(words_b, drop_on=_WORD_BOX_COLUMNS)
    words_extra = [
        _finite_for_plotting(frame, drop_on=_WORD_BOX_COLUMNS) for frame in words_extra
    ]
    fixations_extra = list(fixations_extra)
    if resolved.redact_text:
        words, words_b = redact_word_text(words), redact_word_text(words_b)
        words_extra = [redact_word_text(frame) for frame in words_extra]
        fixations = without_word_keys(fixations)
        fixations_b = without_word_keys(fixations_b)
        fixations_extra = [without_word_keys(frame) for frame in fixations_extra]
    fixations = _finite_for_plotting(fixations)
    fixations_b = _finite_for_plotting(fixations_b)
    fixations_extra = [_finite_for_plotting(frame) for frame in fixations_extra]
    with _labelled_columns(resolved.column_labels):
        fig, frame_step_ms = _render_scanpath_animation(
            words,
            fixations,
            compact=compact,
            settings=resolved,
            raw_gaze=raw_gaze,
            raw_gaze_b=raw_gaze_b,
            fixations_b=fixations_b,
            words_b=words_b,
            fixations_extra=fixations_extra,
            words_extra=words_extra,
        )
    all_fixations = (fixations, fixations_b, *fixations_extra)
    apply_legend_layout(
        fig,
        resolved.legend_layout,
        comparing=has_b or any(f is not None and not f.empty for f in fixations_extra),
        show_colors=resolved.show_color_legend,
        show_highlight=resolved.show_highlight_legend,
    )
    size_range = replay_size_key_range(
        resolved, fixations, fixations_b, fixations_extra=fixations_extra
    )
    if size_range is not None:
        maybe_add_duration_key(fig, resolved, size_range, *all_fixations)
    if has_b:
        overlay.caption(
            fig,
            overlay.warning(
                pages,
                replace(resolved, compare_stimulus="ABCD"[shown].lower()),
                replay=True,
                samples=(raw_gaze, raw_gaze_b),
            ),
        )
    return fig, frame_step_ms


def replay_size_key_range(
    settings: FigureSettings,
    fixations: pd.DataFrame | None,
    fixations_b: pd.DataFrame | None = None,
    *,
    fixations_extra: Sequence[pd.DataFrame | None] = (),
) -> tuple[int, int] | None:
    """The size range a replay's duration key draws, or ``None`` for no key.

    A lone replay's is the figure's ``marker_size_range``. A co-animation sizes
    each scanpath in its own style's range, and one key serves them all only
    while those agree — as on the static comparison."""
    if not settings.show_fixations:
        return None
    all_fixations = (fixations, fixations_b, *fixations_extra)
    drawn = [f is not None and not f.empty for f in all_fixations]
    if sum(drawn) < 2:
        return tuple(settings.marker_size_range)
    styles = scanpath_styles(settings, len(all_fixations))
    ranges = {
        tuple(
            comparison_scanpath_style(
                idx, style, default_marker_size_range=settings.marker_size_range
            )["marker_size_range"]
        )
        for idx, style in enumerate(styles)
        if drawn[idx]
    }
    return cast("tuple[int, int]", ranges.pop()) if len(ranges) == 1 else None


def _comparison_size_range(
    settings: FigureSettings, count: int = 2
) -> tuple[int, int] | None:
    """The one size range every scanpath's style draws in, or ``None`` when
    their ranges differ (Compare's own per-scanpath Size)."""
    ranges = {
        tuple(
            comparison_scanpath_style(
                idx, style, default_marker_size_range=settings.marker_size_range
            )["marker_size_range"]
        )
        for idx, style in enumerate(scanpath_styles(settings, count))
    }
    return cast("tuple[int, int]", ranges.pop()) if len(ranges) == 1 else None


def _require_one_screen_per_reading(
    pages: Sequence[tuple[pd.DataFrame, pd.DataFrame]],
    readings: Sequence[tuple[str, str]],
) -> None:
    """Refuse a comparison reading that spans several screens.

    Every screen of a multipart trial is its own coordinate space, so one
    scanpath drawn from two of them joins its last fixation on one page to the
    first on the next — a saccade nobody made. Callers cut each reading to one
    screen first (`multipart.extract_part`); this is the guard that keeps a new
    caller from forgetting to.
    """
    for slot, (participant, trial) in enumerate(readings):
        label = COMPARE_SIDE_LETTERS[slot]
        for rows in pages[slot]:
            if SCREEN_ID not in rows:
                continue
            screens = rows[SCREEN_ID].dropna().astype(str).unique()
            if len(screens) > 1:
                shown = ", ".join(repr(value) for value in screens[:5])
                raise ValueError(
                    f"Scanpath {label} (participant={participant!r}, "
                    f"trial={trial!r}) spans {len(screens)} screens ({shown}). "
                    "Each screen is its own coordinate space, so a comparison "
                    "draws one screen per scanpath: cut each trial to one "
                    "screen first (multipart.extract_part, or "
                    "compare_scanpaths' screen= / screen_b=)."
                )


#: The colour of the selected reading in an overlay of several: the others
#: take ``_CATEGORY_PALETTE`` in turn, so it stays the one drawn in black.
OVERLAY_SELECTED_COLOR = "#111111"
#: The most readings one overlay draws: one colour each, none repeated.
OVERLAY_MAX_READINGS = 1 + len(_CATEGORY_PALETTE)


def overlay_reading_color(idx: int) -> str:
    """Reading ``idx``'s colour in :func:`make_readings_overlay_figure`."""
    return OVERLAY_SELECTED_COLOR if idx == 0 else _CATEGORY_PALETTE[idx - 1]


def _fit_overlay_axes(fig: go.Figure, settings: FigureSettings) -> None:
    """Limit an overlay chart's axes to the readings on it, or to the limits
    the settings give, each running the way it does on a single trial's chart."""
    for coordinate, field, typed, update in (
        ("x", settings.x_field, settings.chart_x_range, fig.update_xaxes),
        ("y", settings.y_field, settings.chart_y_range, fig.update_yaxes),
    ):
        reverse = _chart_axis_reversed(settings, coordinate, field)
        if typed is None:
            limits = _chart_axis_range(fig.data, coordinate, reverse=reverse)
        else:
            low, high = sorted(float(v) for v in typed)
            limits = (high, low) if reverse else (low, high)
        update(range=limits)


def make_readings_overlay_figure(
    words: pd.DataFrame,
    readings: Sequence[tuple[str, pd.DataFrame]],
    *,
    legend_title: str | None = None,
    settings: FigureSettings | Mapping[str, Any] | None = None,
    **overrides: object,
) -> go.Figure:
    """Several readings on one figure, each in its own colour and named in the
    legend — the Comparisons subtab's overlay.

    ``readings`` is ``(name, fixations)`` per reading, the selected one first;
    ``words`` is the selected reading's, drawn once under all of them on screen
    axes. Each reading's fixations and connecting line take
    :func:`overlay_reading_color`; on both, every reading is sized on one
    duration scale, so a size means one duration across the figure. The figure's
    own layers that belong to one reading (heatmap, raw gaze, colour by line or
    by a category) are left off: here colour says which reading a fixation is.
    ``legend_title`` heads the legend, for names that don't say what they are.

    Raises ``ValueError`` for more than :data:`OVERLAY_MAX_READINGS` readings.
    """
    if len(readings) > OVERLAY_MAX_READINGS:
        raise ValueError(
            f"An overlay draws at most {OVERLAY_MAX_READINGS} readings, one "
            f"colour each; got {len(readings)}."
        )
    resolved = _resolve_figure_settings(settings, overrides)
    fields = (resolved.x_field, resolved.y_field)
    # A computed axis (elapsed seconds) becomes a column of each reading, timed
    # from its own first fixation.
    readings = [
        (name, chart_axes.comparison_coordinates(fix, None, fields)[0])
        for name, fix in readings
    ]
    frames = [
        _finite_for_plotting(fix, fields) for _name, fix in readings if not fix.empty
    ]
    pooled = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    # The base draws the words, the axes and their ranges over every reading's
    # fixations, and none of the readings itself.
    base = replace(
        resolved,
        show_fixations=False,
        show_saccades=False,
        show_saccade_arrows=False,
        show_fixation_index=False,
        show_heatmap=False,
        show_raw_gaze=False,
        color_by_line=False,
        color_by=None,
        # The legends are placed once, when the readings are on the figure.
        legend_layout=None,
    )
    fig = make_scanpath_figure(words, pooled, settings=base)
    numeric_color = (
        resolved.color_by
        if resolved.color_by not in (None, UNIFORM_COLOR_FIELD, "line")
        and resolved.color_by in pooled
        and pd.api.types.is_numeric_dtype(pooled[resolved.color_by])
        else None
    )
    # Each reading is drawn with its own colour, no order labels and its own
    # legend entry, and none of the figure's fixation filters.
    drawn = replace(
        resolved,
        show_fixation_index=False,
        fixation_index_font_size=None,
        fixation_index_position=DEFAULT_ORDER_LABEL_POSITION,
        show_legend=True,
        color_by=numeric_color,
        fixation_flags=None,
        saccade_types=None,
    )
    tracks = [
        Track(
            side="",
            name=plotly_literal(name),
            words=words,
            fixations=_finite_for_plotting(fix, fields),
            style=SideStyle.resolve(
                idx,
                {
                    "fixation_color": overlay_reading_color(idx),
                    "saccade_color": overlay_reading_color(idx),
                },
                drawn,
            ),
        )
        for idx, (name, fix) in enumerate(readings)
    ]
    # One size and one colour scale for every reading, so a size or a colour
    # means one value.
    scales = TrackScales(
        duration=_comparison_duration_scale(drawn, tracks),
        color_range=_comparison_color_range(tracks, drawn),
        colorbar=_colorbar_style(drawn, "fixation"),
        colorbar_track=_colorbar_track(tracks, drawn),
    )
    with _labelled_columns(resolved.column_labels):
        for idx, track in enumerate(tracks):
            first_trace = len(fig.data)
            _add_comparison_fixation_trace(fig, track, drawn, scales.for_track(idx))
            # With its fixations hidden a reading still has its legend entry,
            # on its line.
            added = fig.data[first_trace:]
            if added and not any(trace.showlegend for trace in added):
                added[0].update(name=track.name, showlegend=True)
    if fields != ("x", "y"):
        _fit_overlay_axes(fig, resolved)
    fig.update_layout(
        showlegend=True,
        legend_title=dict(text=legend_title, font=dict(size=resolved.base_font_size)),
    )
    if scales.colorbar_track is not None and fields == ("x", "y"):
        # Room for the bar beside or below the plot, as the static figure
        # keeps it, so the plot and its true-to-scale text keep their size.
        layout = fig.layout
        if drawn.fixation_colorbar_orientation == "Horizontal":
            fig.update_layout(
                height=layout.height + _COLORBAR_BOTTOM_PX,
                margin=dict(b=layout.margin.b + _COLORBAR_BOTTOM_PX),
            )
        else:
            fig.update_layout(
                width=layout.width + _COLORBAR_RESERVE_PX,
                margin=dict(r=layout.margin.r + _COLORBAR_RESERVE_PX),
            )
    _arrange_colorbars(fig)
    if fields == ("x", "y"):
        # A strip of its own for the readings' legend, sized below: Plotly would
        # otherwise take the room from the plot, whose text keeps its size.
        _grow(fig, "t", _LEGEND_RESERVE_PX - float(fig.layout.margin.t or 0))
    # Placed as Compare places its A/B legend, clear of the figure's toolbar.
    apply_legend_layout(
        fig,
        resolved.legend_layout,
        comparing=True,
        show_colors=False,
        show_highlight=resolved.show_highlight_legend,
    )
    return fig


def make_comparison_figure(
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    trial_a: tuple[str, str],
    trial_b: tuple[str, str],
    *,
    settings: FigureSettings | Mapping[str, Any] | None = None,
    raw_gaze: pd.DataFrame | None = None,
    extra_trials: Sequence[tuple[str, str]] = (),
    **overrides: object,
) -> go.Figure:
    """Build a comparison of scanpath A, B and up to two more from the shared
    rendering settings.

    ``extra_trials`` are scanpaths C and D, keyed like ``trial_a`` / ``trial_b``
    into the same frames; their per-scanpath settings are the ``*_extra``
    fields of :class:`FigureSettings`.

    ``raw_gaze`` holds any reading's samples, keyed like ``words``
    and ``fixations``; with ``show_raw_gaze`` each reading's are drawn under its
    scanpath, in its colour.

    Each scanpath must be one screen: a frame holding several screens of one
    multipart reading raises ``ValueError`` rather than pooling coordinate
    spaces (and drawing saccades across page boundaries)."""
    trials = (trial_a, trial_b, *(tuple(trial) for trial in extra_trials))
    if len(trials) > MAX_COMPARE_SCANPATHS:
        raise ValueError(
            f"A comparison draws at most {MAX_COMPARE_SCANPATHS} scanpaths; "
            f"got {len(trials)}."
        )
    pages = [
        (comparison_rows(words, i, r), comparison_rows(fixations, i, r))
        for i, r in enumerate(trials)
    ]
    _require_one_screen_per_reading(pages, trials)
    resolved = _resolve_figure_settings(settings, overrides)
    resolved = replace(
        resolved,
        layout=str(parse_field("layout", resolved.layout)),
        # Picked items are one reading's: a comparison marks none.
        selected_words=None,
    )
    # A single shared heatmap needs comparable units on every track.
    for _, events in pages:
        resolved = _counted_when_untimed(resolved, events)
    if resolved.show_stimulus_image and (resolved.x_field, resolved.y_field) == (
        "x",
        "y",
    ):
        if resolved.layout in {"side_by_side", "stacked"}:
            # Each split panel over its own reading's page.
            resolved = _with_stimulus_pages(
                resolved,
                pages[0],
                pages[1],
                pages_extra=pages[2:],
            )
        else:
            # One page under the overlay's one stimulus layer: the reading
            # whose text is drawn (`compare_stimulus`), A's for "both".
            drawn = _compare_stimulus_sides(resolved.compare_stimulus, len(trials))
            shown = drawn.index(True) if drawn.count(True) == 1 else 0
            resolved = _with_stimulus_pages(resolved, pages[shown])
    note = None
    fields = (resolved.x_field, resolved.y_field)
    if resolved.layout == "overlay" and (fields == ("x", "y") or "word_id" in fields):
        note = overlay.warning(
            pages,
            resolved,
            replay=False,
            word_axis="word_id" in fields,
        )
    with _labelled_columns(resolved.column_labels):
        cmp = _comparison_tracks(pages, trials, resolved, raw_gaze)
        fig = _render_comparison_figure(cmp, resolved)
    _arrange_colorbars(fig)
    apply_legend_layout(
        fig,
        resolved.legend_layout,
        comparing=True,
        show_colors=resolved.show_color_legend,
        show_highlight=resolved.show_highlight_legend,
    )
    # One key serves every scanpath only while they share a size range; with
    # per-scanpath ranges (Compare's own Size) one duration is several sizes.
    size_range = _comparison_size_range(resolved, len(trials))
    if (
        resolved.show_fixations
        and resolved.show_duration_size_legend
        and size_range is not None
        and (
            (resolved.x_field, resolved.y_field) == ("x", "y")
            or any(
                t.hovertemplate and t.name == t.legendgroup and _trace_has_points(t)
                for t in fig.data
            )
        )
    ):
        maybe_add_duration_key(fig, resolved, size_range, fixations)
    overlay.caption(fig, note)
    return fig


def maybe_add_duration_key(
    fig: go.Figure,
    settings: FigureSettings,
    size_range: tuple[int, int],
    *fixation_frames: pd.DataFrame | None,
) -> None:
    """Add the duration-size key when the figure draws fixation markers on a
    fixed scale and the caller asked for it (``show_duration_size_legend``)."""
    if (
        not settings.show_duration_size_legend
        or settings.marker_size_scale == "relative"
    ):
        return
    # A key needs a fixation with a duration: without any, every marker is
    # the middle size and the key would claim a scale nothing is drawn on.
    if not any(has_durations(f) for f in fixation_frames):
        return
    _add_duration_size_key(
        fig,
        size_range,
        settings.marker_size_scale,
        settings.marker_duration_range,
        font_family=settings.font_family,
        legend_layout=settings.legend_layout,
    )
