"""How a Corpus Analysis figure is styled: titles, axes, legend, marks, size.

One `CorpusStyle` holds the choices Corpus Analysis's *Chart layout* panel
makes, ``api.plot_corpus_figure``'s style keywords and ``scanpath-studio
corpus``'s flags take, and an analysis recipe's ``figure`` entry keeps, so the
figure a recipe redraws is the one on screen. Every field's default leaves the
builder's own choice in place.

``to_mapping`` writes only the fields that differ from their default, under
their own names; ``from_mapping`` reads them back, raising ``ValueError`` on an
unknown name or a value its field does not take. ``apply`` changes a built
figure in place.

Pure — no Streamlit.
"""

from __future__ import annotations

import html
import numbers
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass, fields
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, Literal, cast

import numpy as np

from .figure_style import (
    LEGEND_ARRANGEMENTS,
    Y_TITLE_POSITIONS,
    canonical_legend_position,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    import pandas as pd
    import plotly.graph_objects as go

#: A recipe's or a link's ``#rrggbb``.
_HEX = re.compile(r"#[0-9A-Fa-f]{6}")
#: A link in text read from a file: Plotly draws ``<a href>`` as a clickable
#: link, which a recipe someone sent must not put in the reader's figure. The
#: layout tags (``<br>``, ``<sup>``, …) the app's own titles use stay.
_LINK_TAG = re.compile(r"</?a(?=[\s/>])[^<>]*>", re.IGNORECASE)
#: The annotation that draws a legend of colored names.
LEGEND_NAMES_ANNOTATION = "corpus_legend_names"
#: The longest title a file may set.
MAX_TITLE_CHARS = 300
#: The kinds whose x axis counts words, where an ``x_range`` picks the words
#: drawn rather than the axis's limits.
WORD_AXIS_KINDS = ("profile", "difference")


@dataclass(frozen=True)
class CorpusStyle:
    """A corpus figure's style. ``None`` (and ``"side"`` / ``"auto"``) keep
    the figure's own choice.

    Titles: ``None`` keeps the figure's own, ``""`` hides it, any other text
    replaces it. ``marker_opacity`` runs from 0 (exclusive) to 1;
    ``trend_line_width`` is a measure vs feature chart's trend line or line of
    means;
    ``axis_lines`` draws both axes as lines with ticks outside them. ``legend`` is ``{"position", "arrangement", "size"}`` in the
    Scanpath View's legend vocabulary (`figure_style.LEGEND_POSITIONS`).
    ``x_range`` on a word axis (a profile, a difference) is the first and last
    word drawn; elsewhere, and for ``y_range``, the axis's limits.
    """

    height: int | None = None
    chart_title: str | None = None
    x_axis_title: str | None = None
    y_axis_title: str | None = None
    y_axis_title_position: Literal["side", "above"] = "side"
    x_tick_count: int | None = None
    y_tick_count: int | None = None
    x_tick_step: float | None = None
    y_tick_step: float | None = None
    x_tick_suffix: str | None = None
    y_tick_suffix: str | None = None
    x_range: tuple[float, float] | None = None
    y_range: tuple[float, float] | None = None
    legend: dict[str, Any] | None = None
    legend_names_colored: bool = False
    font_color: str | None = None
    marker_size: float | None = None
    marker_opacity: float | None = None
    trend_line_width: float | None = None
    error_bar_thickness: float | None = None
    error_bar_width: float | None = None
    axis_lines: bool = False

    def to_mapping(self) -> dict[str, Any]:
        """The fields that differ from their default, JSON-ready."""
        default = CorpusStyle()
        out = {}
        for name, value in asdict(self).items():
            if value != getattr(default, name):
                out[name] = list(value) if isinstance(value, tuple) else value
        return out

    @property
    def is_default(self) -> bool:
        """Whether every field keeps the figure's own choice."""
        return not self.to_mapping()


def _label(name: str) -> str:
    """A field's name as an error message spells it."""
    return name.replace("_", " ").capitalize()


#: The style's field names, in declaration order.
STYLE_FIELDS = tuple(f.name for f in fields(CorpusStyle))


def safe_text(value: object, what: str) -> str:
    """Figure text read from a file or a flag: at most `MAX_TITLE_CHARS`,
    without links."""
    if not isinstance(value, str):
        raise ValueError(f"{what} must be text.")
    if len(value) > MAX_TITLE_CHARS:
        raise ValueError(f"{what} is longer than {MAX_TITLE_CHARS} characters.")
    while (stripped := _LINK_TAG.sub("", value)) != value:
        value = stripped
    return value


def _is_number(value: object, *, whole: bool = False) -> bool:
    """A JSON number (a numpy one too), not a ``bool``; ``whole``: an integer."""
    kind = numbers.Integral if whole else numbers.Real
    return isinstance(value, kind) and not isinstance(value, (bool, np.bool_))


def _positive(value: object, what: str, *, whole: bool = False) -> float:
    if not _is_number(value, whole=whole):
        raise ValueError(f"{what} must be a {'whole ' if whole else ''}number.")
    number = cast("float", value)
    if not number > 0 or number == float("inf"):
        raise ValueError(f"{what} must be positive.")
    return number


def _pair(value: object, what: str) -> tuple[float, float]:
    if (
        not isinstance(value, (list, tuple))
        or len(value) != 2
        or not all(_is_number(v) for v in value)
    ):
        raise ValueError(f"{what} must be two numbers, low then high.")
    low, high = float(value[0]), float(value[1])
    if not (abs(low) < float("inf") and abs(high) < float("inf")) or low >= high:
        raise ValueError(f"{what} must run from a lower to a higher finite number.")
    return low, high


def _legend(value: object) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError("legend must be an object with position, arrangement, size.")
    if unknown := set(value) - {"position", "arrangement", "size"}:
        raise ValueError(f"Unknown legend setting(s): {', '.join(sorted(unknown))}.")
    position = canonical_legend_position(value.get("position"))
    if position is None:
        raise ValueError(f"Unknown legend position {value.get('position')!r}.")
    arrangement = value.get("arrangement") or "auto"
    if arrangement not in LEGEND_ARRANGEMENTS:
        raise ValueError(f"Unknown legend arrangement {arrangement!r}.")
    size = value.get("size")
    if size is not None:
        size = int(_positive(size, "The legend's text size", whole=True))
    return {"position": position, "arrangement": arrangement, "size": size}


def _choice(value: object, what: str) -> str:
    if value not in Y_TITLE_POSITIONS:
        raise ValueError(f"{what} must be one of {', '.join(Y_TITLE_POSITIONS)}.")
    return cast("str", value)


def _color(value: object, what: str) -> str:
    if not isinstance(value, str) or not _HEX.fullmatch(value):
        raise ValueError(f"{what} must be a #rrggbb color.")
    return value


def _switch(value: object, what: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{what} must be true or false.")
    return value


def _opacity(value: object, what: str) -> float:
    number = _number(value, what)
    if number > 1:
        raise ValueError(f"{what} must be at most 1.")
    return number


def _whole(value: object, what: str) -> int:
    return int(_positive(value, what, whole=True))


def _number(value: object, what: str) -> float:
    return float(_positive(value, what))


#: Each field's reader: its value checked, or ``ValueError``.
_READERS: dict[str, Callable[[object, str], object]] = {
    "height": _whole,
    "chart_title": safe_text,
    "x_axis_title": safe_text,
    "y_axis_title": safe_text,
    "y_axis_title_position": _choice,
    "x_tick_count": _whole,
    "y_tick_count": _whole,
    "x_tick_step": _number,
    "y_tick_step": _number,
    "x_tick_suffix": safe_text,
    "y_tick_suffix": safe_text,
    "x_range": _pair,
    "y_range": _pair,
    "legend": lambda value, _what: _legend(value),
    "legend_names_colored": _switch,
    "font_color": _color,
    "marker_size": _number,
    "marker_opacity": _opacity,
    "trend_line_width": _number,
    "error_bar_thickness": _number,
    "error_bar_width": _number,
    "axis_lines": _switch,
}


def from_mapping(values: Mapping[str, object] | None) -> CorpusStyle:
    """A `CorpusStyle` from its fields by name (`CorpusStyle.to_mapping`'s
    inverse). Raises ``ValueError`` on an unknown field or a bad value."""
    values = dict(values or {})
    if unknown := set(values) - set(STYLE_FIELDS):
        raise ValueError(
            f"Unknown figure style option(s): {', '.join(sorted(unknown))}."
        )
    checked = {
        name: None if value is None else _READERS[name](value, _label(name))
        for name, value in values.items()
    }
    if checked.get("y_axis_title_position") is None:
        checked.pop("y_axis_title_position", None)
    return CorpusStyle(**cast("dict[str, Any]", checked))


def word_window(
    table: pd.DataFrame, style: CorpusStyle, kind: str, *, column: str = "word_id"
) -> pd.DataFrame:
    """``table`` cut to the words ``style.x_range`` keeps, on a word axis."""
    if style.x_range is None or kind not in WORD_AXIS_KINDS or column not in table:
        return table
    low, high = style.x_range
    return table.loc[table[column].between(low, high)]


def apply(fig: go.Figure, style: CorpusStyle, kind: str) -> go.Figure:
    """Apply ``style`` to a built corpus figure of ``kind``, in place."""
    if style.height is not None:
        fig.update_layout(height=style.height)
    if style.font_color is not None:
        fig.update_layout(
            font_color=style.font_color, legend_font_color=style.font_color
        )
    _apply_title(fig, style)
    _apply_axes(fig, style, kind)
    if style.axis_lines:
        _apply_axis_lines(fig, style)
    _apply_marks(fig, style, kind)
    legend = style.legend or {"position": "auto", "arrangement": "auto", "size": None}
    if style.legend_names_colored:
        _colored_names(fig, legend)
    elif style.legend is not None:
        _apply_legend(fig, legend)
    return fig


def _apply_title(fig: go.Figure, style: CorpusStyle) -> None:
    if style.chart_title is None:
        return
    margin = fig.layout.margin
    if style.chart_title:
        fig.update_layout(title_text=style.chart_title)
    else:
        # The top margin held the title; a figure without one keeps a little.
        fig.update_layout(title_text=None, margin_t=min(margin.t or 10, 10))


def _apply_axes(fig: go.Figure, style: CorpusStyle, kind: str) -> None:
    from .axis_style import AxisText, style_axes

    word_axis = kind in WORD_AXIS_KINDS
    x, y = (
        AxisText(
            title=getattr(style, f"{axis}_axis_title"),
            tick_step=getattr(style, f"{axis}_tick_step"),
            tick_count=getattr(style, f"{axis}_tick_count"),
            tick_suffix=getattr(style, f"{axis}_tick_suffix") or "",
            # A word axis's range picks the words drawn (`word_window`);
            # Plotly pads the axis around them.
            range=None
            if axis == "x" and word_axis
            else getattr(style, f"{axis}_range"),
        )
        for axis in ("x", "y")
    )
    if x.is_default and y.is_default and style.y_axis_title_position == "side":
        return
    style_axes(
        fig, x, y, y_title_position=style.y_axis_title_position, color=style.font_color
    )


#: The name of a measure vs feature chart's trend line trace.
TREND_TRACE = "trend"
#: The name of its line of means.
MEAN_TRACE = "mean"
#: Axis lines' color where the style sets no text color.
_AXIS_LINE_COLOR = "#444444"


def _apply_dots(trace: go.Scatter | go.Scattergl, style: CorpusStyle) -> None:
    """A markers trace's dot size and opacity."""
    if style.marker_size is not None:
        trace.marker.size = style.marker_size
    if style.marker_opacity is not None:
        trace.marker.opacity = style.marker_opacity


def _apply_axis_lines(fig: go.Figure, style: CorpusStyle) -> None:
    """Both axes drawn as lines, in the text color, with ticks outside."""
    color = style.font_color or _AXIS_LINE_COLOR
    lines = dict(
        showline=True,
        linecolor=color,
        linewidth=1.5,
        ticks="outside",
        tickcolor=color,
        tickwidth=1.5,
        zeroline=False,
    )
    fig.update_xaxes(**lines)
    fig.update_yaxes(**lines)


def _apply_marks(fig: go.Figure, style: CorpusStyle, kind: str) -> None:
    for trace in fig.data:
        if trace.type not in ("scatter", "scattergl", "bar"):
            continue
        line = kind == "feature" and trace.name in (TREND_TRACE, MEAN_TRACE)
        if trace.type != "bar" and "markers" in (trace.mode or "") and not line:
            _apply_dots(trace, style)
        if style.trend_line_width is not None and line:
            trace.line.width = style.trend_line_width
            if "markers" in trace.mode:
                trace.marker.size = 3 * style.trend_line_width
        for bars in (trace.error_x, trace.error_y):
            if bars is None or bars.array is None:
                continue
            if style.error_bar_thickness is not None:
                bars.thickness = style.error_bar_thickness
            if style.error_bar_width is not None:
                bars.width = style.error_bar_width


#: Each spot's anchor point on the plot: x, y and their anchors.
_SPOTS: dict[str, tuple[float, float, str, str]] = {
    "top-left": (0, 1, "left", "top"),
    "top-center": (0.5, 1, "center", "top"),
    "top-right": (1, 1, "right", "top"),
    "left": (0, 0.5, "left", "middle"),
    "right": (1, 0.5, "right", "middle"),
    "bottom-left": (0, 0, "left", "bottom"),
    "bottom-center": (0.5, 0, "center", "bottom"),
    "bottom-right": (1, 0, "right", "bottom"),
}
_ROW_SPOTS = ("top-center", "bottom-center")
_FLIP = {"left": "right", "right": "left", "top": "bottom", "bottom": "top"}


def _legend_place(position: str) -> dict[str, Any]:
    """A legend's x, y and anchors in paper units for a `LEGEND_POSITIONS`
    value other than ``auto``."""
    spot, _, side = position.rpartition("-")
    x, y, xanchor, yanchor = _SPOTS[spot]
    if side == "outside":
        # Just past the plot's edge on the spot's side, facing away from it.
        if spot in ("left", "right"):
            x, xanchor = (-0.02 if spot == "left" else 1.02), _FLIP[xanchor]
        else:
            y, yanchor = (1.02 if y == 1 else -0.12), _FLIP[yanchor]
    return {"x": x, "y": y, "xanchor": xanchor, "yanchor": yanchor}


def _arrangement(spec: Mapping[str, Any]) -> str:
    """``stacked`` or ``side-by-side`` (``auto`` where Plotly decides)."""
    position, arrangement = str(spec["position"]), spec.get("arrangement", "auto")
    if arrangement == "auto" and position != "auto":
        spot = position.rpartition("-")[0]
        return "side-by-side" if spot in _ROW_SPOTS else "stacked"
    return str(arrangement)


def _apply_legend(fig: go.Figure, spec: Mapping[str, Any]) -> None:
    """Place the legend at ``spec``'s spot, inside or outside the plot."""
    config: dict[str, Any] = {}
    if spec["position"] != "auto":
        config.update(_legend_place(str(spec["position"])))
        config["bgcolor"] = "rgba(255,255,255,0.75)"
    arrangement = _arrangement(spec)
    if arrangement != "auto":
        config["orientation"] = "h" if arrangement == "side-by-side" else "v"
    if spec.get("size"):
        config["font"] = {"size": spec["size"]}
    # Placed, not shown: a figure with one series keeps it hidden.
    fig.update_layout(legend=config)


def _series_colors(fig: go.Figure) -> list[tuple[str, str]]:
    """Each legend entry's name and its line's (else its markers') color."""
    entries = []
    for trace in fig.data:
        if trace.showlegend is False or not trace.name or trace.type != "scatter":
            continue
        color = (trace.line and trace.line.color) or (
            trace.marker and trace.marker.color
        )
        if isinstance(color, str):
            entries.append((str(trace.name), color))
    return entries


def _colored_names(fig: go.Figure, spec: Mapping[str, Any]) -> None:
    """The legend as each series' name after a dot, in the series' color,
    at ``spec``'s spot: no line or marker sample beside it."""
    entries = _series_colors(fig)
    if not entries:
        return
    position = str(spec["position"])
    place = _legend_place("top-right-inside" if position == "auto" else position)
    joiner = "&nbsp;&nbsp;&nbsp;" if _arrangement(spec) == "side-by-side" else "<br>"
    text = joiner.join(
        f'<span style="color:{color}">\u25cf {html.escape(name)}</span>'
        for name, color in entries
    )
    font = {"size": spec["size"]} if spec.get("size") else {}
    if position.startswith("top-") and position.endswith("-outside"):
        place.update(
            _above_plot(
                fig,
                entries,
                spec,
                xanchor=place["xanchor"],
                stacked=joiner == "<br>",
            )
        )
    fig.update_layout(showlegend=False)
    fig.add_annotation(
        name=LEGEND_NAMES_ANNOTATION,
        text=text,
        xref="paper",
        yref="paper",
        showarrow=False,
        align=place["xanchor"] if place["xanchor"] != "center" else "center",
        font=font,
        **place,
    )


#: One line of annotation text per this many font sizes, as Plotly spaces
#: ``<br>`` lines.
_LINE_HEIGHT = 1.3


def _above_plot(
    fig: go.Figure,
    entries: list[tuple[str, str]],
    spec: Mapping[str, Any],
    *,
    xanchor: str,
    stacked: bool,
) -> dict[str, Any]:
    """Where names above the plot go: their last row on the band a y title
    drawn above the plot sits on, earlier rows over it, and a top margin
    grown to hold them all. Names whose last row would run into that title
    go one row higher instead."""
    from .axis_style import ABOVE_GAP_PX, grow_margin, resolved_font

    font = resolved_font(fig, SimpleNamespace(size=spec.get("size") or None))
    rows = [f"\u25cf {name}" for name, _ in entries]
    if not stacked:
        # One row, three spaces between names.
        rows = ["   ".join(rows)]
    title_size = _crowded_y_title_size(fig, rows, font, xanchor)
    # Clear of the title's row: one line of the title's own font.
    lift = _LINE_HEIGHT * title_size if title_size else 0.0
    line = _LINE_HEIGHT * font["size"]
    # The same height one above-the-plot y title asks for, plus a line for
    # each row over it.
    grow_margin(
        fig, "t", 1.5 * font["size"] + line * (len(rows) - 1) + lift + ABOVE_GAP_PX
    )
    return {"y": 1, "yanchor": "bottom", "yshift": ABOVE_GAP_PX + lift}


#: A proportional font's usual character width, in font sizes: the overlap
#: check takes a typical width, since a wide guess would lift names that fit.
_TYPICAL_CHAR_EM = 0.5
#: Plotly's margins, px, where a figure sets none, and its width.
_PLOTLY_SIDE_MARGIN, _PLOTLY_WIDTH = 80, 700


def _crowded_y_title_size(
    fig: go.Figure, rows: list[str], font: dict[str, Any], xanchor: str
) -> float | None:
    """The font size of the y title drawn above the plot at its top left
    when the names' last row, anchored at ``xanchor`` along the plot's top,
    reaches it, as near as widths can be told without drawing them; else
    None."""
    from .axis_style import ABOVE_TITLE_NAME, resolved_font, text_px

    titles = [
        note
        for note in fig.layout.annotations or ()
        if str(note.name or "").startswith(ABOVE_TITLE_NAME)
    ]
    if not titles:
        return None
    title = titles[0]
    title_font = resolved_font(fig, title.font)
    margin = fig.layout.margin
    plot_px = (
        (fig.layout.width or _PLOTLY_WIDTH)
        - (margin.l if margin.l is not None else _PLOTLY_SIDE_MARGIN)
        - (margin.r if margin.r is not None else _PLOTLY_SIDE_MARGIN)
    )
    # A block of rows is as wide as its widest row, and centred or aligned
    # within that width like the rows' anchor.
    width = max(text_px(row, font, em=_TYPICAL_CHAR_EM) for row in rows)
    last = text_px(rows[-1], font, em=_TYPICAL_CHAR_EM)
    block_start = {"left": 0.0, "center": (plot_px - width) / 2}.get(
        xanchor, plot_px - width
    )
    offset = {"left": 0.0, "center": (width - last) / 2}.get(xanchor, width - last)
    title_end = (title.xshift or 0) + text_px(
        str(title.text), title_font, em=_TYPICAL_CHAR_EM
    )
    if title_end + font["size"] / 2 > block_start + offset:
        return float(title_font["size"])
    return None
