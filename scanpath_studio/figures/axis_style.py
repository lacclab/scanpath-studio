"""Titles, ticks and limits a user sets on a chart's two axes.

Any Plotly figure with cartesian axes takes them, such as the Scanpath
View's charts (another ``x_field`` / ``y_field`` than the screen's). Each value left at its default keeps what the figure's
builder drew, so a figure styled with defaults is the builder's own.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
import pandas as pd
import plotly.graph_objects as go

#: Where the y axis's title goes (`figure_style.Y_TITLE_POSITIONS`): rotated
#: beside the tick labels (Plotly's own place), or as one line above the
#: plot, left-aligned over the labels. A title too long for a short chart's
#: height fits above it.
YTitlePosition = Literal["side", "above"]

#: The annotation that draws a y title above the plot; styling again
#: replaces it rather than adding a second.
ABOVE_TITLE_NAME = "axis_style_y_title"

# A tick label's width per character, in ems: about a digit's in the usual
# sans-serif faces, a little over their average letter, and a monospace
# face's cell. The title above the plot starts over the widest label, so
# this only places it.
_CHAR_EM = 0.55
_MONO_CHAR_EM = 0.6
_MONO_FAMILIES = ("mono", "courier", "consolas", "menlo", "typewriter")
# Between the tick labels and the plot's edge, px: Plotly's standoff for a
# label with no tick mark, plus a little for one with.
_LABEL_GAP_PX = 6
# Over the plot's top edge, px, so the title clears the top tick label.
ABOVE_GAP_PX = 4


@dataclass(frozen=True, kw_only=True)
class AxisText:
    """What a user sets on one chart axis. ``None`` / ``""`` keeps the
    builder's own."""

    #: The axis title: ``None`` keeps the builder's, ``""`` hides it.
    title: str | None = None
    #: The distance between two ticks in the axis's units; it wins over
    #: ``tick_count``. An axis whose builder named its ticks ignores both.
    tick_step: float | None = None
    #: At most this many ticks, Plotly choosing round values.
    tick_count: int | None = None
    #: Text after each tick label, such as ``" s"``.
    tick_suffix: str = ""
    #: The axis's limits, low to high in its units. A reversed axis keeps
    #: running high to low between them.
    range: tuple[float, float] | None = None

    @property
    def is_default(self) -> bool:
        return self == AxisText()


def style_axes(
    fig: go.Figure,
    x: AxisText | None = None,
    y: AxisText | None = None,
    *,
    y_title_position: YTitlePosition = "side",
    color: str | None = None,
) -> go.Figure:
    """``fig`` with ``x`` and ``y`` applied to its axes, in place: to every
    panel's, in a figure of several.

    ``y_title_position="above"`` moves each y title, the builder's or
    ``y.title``, to one line above its plot, starting over the widest tick
    label, and grows the margins to hold it. ``color`` colours the tick
    labels and the titles; ``None`` keeps the figure's font colour."""
    x, y = x or AxisText(), y or AxisText()
    _drop_above_titles(fig)
    for name in _axis_names(fig, "x"):
        _style_axis(fig.layout[name], x, color)
    for name in _axis_names(fig, "y"):
        _style_axis(fig.layout[name], y, color)
    if not x.is_default:
        _room_for_last_x_label(fig)
    if y_title_position == "above":
        for name in _axis_names(fig, "y"):
            _move_y_title_above(fig, name, color)
    return fig


def _axis_names(fig: go.Figure, coordinate: str) -> list[str]:
    """The layout keys of ``fig``'s ``coordinate`` axes: ``xaxis``, then a
    subplot's ``xaxis2``, …"""
    prefix = f"{coordinate}axis"
    names = [
        key
        for key in fig.layout
        if key == prefix or (key.startswith(prefix) and key[len(prefix) :].isdigit())
    ]
    return sorted({prefix, *names}, key=lambda k: int(k[len(prefix) :] or 1))


def _axis_id(name: str) -> str:
    """``"y"`` for ``"yaxis"``, ``"y2"`` for ``"yaxis2"``: how a trace or an
    annotation names the axis."""
    return name[0] + name[len("xaxis") :]


def grow_margin(fig: go.Figure, side: str, px: float) -> None:
    """At least ``px`` of margin on ``side``. Plotly's automargin grows a
    margin for an axis's labels and title, never for an annotation or the
    half of the last x label past the plot's right edge."""
    current = fig.layout.margin[side]
    if current is None or current < px:
        fig.layout.margin[side] = math.ceil(px)


def _room_for_last_x_label(fig: go.Figure) -> None:
    """Margin right of the plot for half of the last x tick label, which is
    centred on its tick, so a range that ends on a tick keeps its label."""
    for name in _axis_names(fig, "x"):
        labels = tick_labels(fig, _axis_id(name))
        if labels:
            font = resolved_font(fig, fig.layout[name].tickfont)
            grow_margin(fig, "r", text_px(labels[-1], font) / 2 + _LABEL_GAP_PX)


def _style_axis(
    axis: go.layout.XAxis | go.layout.YAxis, text: AxisText, color: str | None
) -> None:
    update: dict[str, Any] = {}
    if text.title is not None:
        update["title_text"] = text.title or None
    # An axis whose builder named its ticks (category rows drawn at 0..n-1)
    # keeps them: a step or count would number them instead.
    if axis.tickmode == "array" or axis.tickvals is not None:
        update["tickmode"] = "array"
    elif text.tick_step is not None and text.tick_step > 0:
        update.update(tickmode="linear", dtick=text.tick_step, tick0=axis.tick0 or 0)
    elif text.tick_count is not None and text.tick_count > 0:
        update.update(tickmode="auto", nticks=int(text.tick_count))
    if text.tick_suffix:
        update["ticksuffix"] = text.tick_suffix
    if text.range is not None:
        low, high = sorted(float(v) for v in text.range)
        update["range"] = (high, low) if _reversed(axis) else (low, high)
        if axis.autorange is not None:
            update["autorange"] = False
    if color:
        update.update(tickfont_color=color, title_font_color=color)
    if update:
        axis.update(update)


def _reversed(axis: go.layout.XAxis | go.layout.YAxis) -> bool:
    if axis.autorange == "reversed":
        return True
    limits = axis.range
    return bool(limits is not None and len(limits) == 2 and limits[0] > limits[1])


def _is_above_title(note: go.layout.Annotation) -> bool:
    return str(note.name or "").startswith(ABOVE_TITLE_NAME)


def _drop_above_titles(fig: go.Figure) -> None:
    """Take each y title drawn above a plot back to its axis, so styling a
    figure again starts from the builder's titles."""
    notes = fig.layout.annotations or ()
    above = [note for note in notes if _is_above_title(note)]
    if not above:
        return
    fig.layout.annotations = [note for note in notes if not _is_above_title(note)]
    for note in above:
        axis = fig.layout[str(note.name)[len(ABOVE_TITLE_NAME) + 1 :]]
        if not axis.title.text:
            axis.title.text = note.text


def _move_y_title_above(fig: go.Figure, name: str, color: str | None) -> None:
    axis = fig.layout[name]
    title = axis.title.text if axis.title else None
    if not title:
        return
    font = resolved_font(fig, axis.title.font)
    tick_font = resolved_font(fig, axis.tickfont)
    if color:
        font["color"] = color
    label_px = max(
        (text_px(label, tick_font) for label in tick_labels(fig, _axis_id(name))),
        default=0.0,
    )
    axis.update(title_text=None)
    fig.add_annotation(
        name=f"{ABOVE_TITLE_NAME}:{name}",
        text=title,
        xref=f"{axis.anchor or 'x'} domain",
        yref=f"{_axis_id(name)} domain",
        x=0,
        y=1,
        xanchor="left",
        yanchor="bottom",
        xshift=-(label_px + _LABEL_GAP_PX) if axis.showticklabels is not False else 0,
        yshift=ABOVE_GAP_PX,
        showarrow=False,
        align="left",
        font=font,
    )
    grow_margin(fig, "t", 1.5 * font["size"] + ABOVE_GAP_PX)
    grow_margin(fig, "l", label_px + _LABEL_GAP_PX + 2)


def resolved_font(fig: go.Figure, own: object) -> dict[str, Any]:
    """``own`` font's family, size and colour, each the figure's where unset."""
    base = fig.layout.font
    template = fig.layout.template.layout.font if fig.layout.template else None

    def pick(name: str) -> object:
        for font in (own, base, template):
            value = getattr(font, name, None) if font is not None else None
            if value is not None:
                return value
        return None

    size = pick("size")
    return {
        "family": pick("family"),
        "size": float(size) if isinstance(size, (int, float)) else 12.0,
        "color": pick("color"),
    }


def text_px(text: str, font: dict[str, Any], *, em: float = _CHAR_EM) -> float:
    """About how wide ``text`` is drawn in ``font``, in px: ``em`` font sizes
    a character, or a monospace font's own width. The default errs wide, as
    room kept for a label should."""
    family = str(font["family"] or "").lower()
    first = family.split(",", 1)[0]
    if any(m in first for m in _MONO_FAMILIES):
        em = _MONO_CHAR_EM
    return len(text) * em * float(font["size"])


def tick_labels(fig: go.Figure, axis_id: str) -> list[str]:
    """The tick labels ``fig``'s axis ``axis_id`` (``"x"``, ``"y2"``, …)
    draws, as near as Plotly's own choice can be told without drawing it: a
    category axis's names, else round values over the axis's range."""
    axis = fig.layout[f"{axis_id[0]}axis{axis_id[1:]}"]
    if axis.showticklabels is False:
        return []
    suffix = axis.ticksuffix or ""
    prefix = axis.tickprefix or ""
    if axis.tickvals is not None:
        texts = axis.ticktext if axis.ticktext is not None else axis.tickvals
        return [f"{prefix}{t}{suffix}" for t in texts]
    values = list(_axis_values(fig, axis_id))
    numbers = pd.to_numeric(pd.Series(values, dtype=object), errors="coerce")
    if axis.type == "category" or (len(values) and numbers.isna().all()):
        names = axis.categoryarray if axis.categoryarray is not None else values
        return [f"{prefix}{n}{suffix}" for n in dict.fromkeys(str(v) for v in names)]
    limits = axis.range
    if limits is None or len(limits) != 2:
        finite = numbers[np.isfinite(numbers.astype(float))]
        if finite.empty:
            return []
        limits = (float(finite.min()), float(finite.max()))
    low, high = sorted(float(v) for v in limits)
    if axis.tickmode == "linear" and axis.dtick:
        step = float(axis.dtick)
        start = float(axis.tick0 or 0)
    else:
        step = _round_step(high - low, int(axis.nticks or 0) or 5)
        start = 0.0
    if not (step > 0 and math.isfinite(step)) or (high - low) / step > 1000:
        return []
    first = math.ceil((low - start) / step - 1e-9)
    last = math.floor((high - start) / step + 1e-9)
    decimals = max(0, -math.floor(math.log10(step) + 1e-9))
    return [
        f"{prefix}{_number(start + k * step, decimals)}{suffix}"
        for k in range(first, last + 1)
    ]


def _axis_values(fig: go.Figure, axis_id: str) -> Iterable[object]:
    coordinate = axis_id[0]
    for trace in fig.data:
        if (getattr(trace, f"{coordinate}axis", None) or coordinate) != axis_id:
            continue
        values = getattr(trace, coordinate, None)
        if values is not None:
            yield from np.asarray(values, dtype=object).ravel()


def _round_step(span: float, count: int) -> float:
    """A step of 1, 2, 2.5 or 5 times a power of ten giving about ``count``
    ticks over ``span``, as Plotly picks its own."""
    if not (span > 0 and math.isfinite(span)):
        return 0.0
    raw = span / max(count, 1)
    power = 10 ** math.floor(math.log10(raw))
    return next(m * power for m in (1, 2, 2.5, 5, 10) if m * power >= raw)


def _number(value: float, decimals: int) -> str:
    if abs(value) >= 10_000:
        return f"{value / 1000:g}k"
    text = f"{value:.{decimals}f}"
    return "0" if float(text) == 0 else text
