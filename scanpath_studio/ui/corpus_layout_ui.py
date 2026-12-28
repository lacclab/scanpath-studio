"""Corpus Analysis's *Chart layout* panel: one figure's titles, axes, legend,
marks, size and type, as a `corpus_style.CorpusStyle`.

Each view that draws a chart a recipe can redraw puts the panel in the page's
figure controls row. Its widgets are keyed by the view, so each chart keeps its
own layout, and what they set travels in the view's recipe (``figure``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, NamedTuple, cast

import streamlit as st

from ..figures import corpus_style
from ..figures.corpus_style import MAX_TITLE_CHARS, WORD_AXIS_KINDS, CorpusStyle
from ..figures.figure_style import (
    LEGEND_ARRANGEMENT_LABELS,
    LEGEND_ARRANGEMENTS,
    LEGEND_POSITION_LABELS,
    LEGEND_POSITIONS,
)
from ..shared.icons import ICONS
from .widget_model import edit_model

if TYPE_CHECKING:
    import pandas as pd
    import plotly.graph_objects as go
    from streamlit.delta_generator import DeltaGenerator

#: The text color the panel offers first: near-black, as print figures use.
_TEXT_COLOR = "#111111"
_TITLE_POSITIONS = {"side": "Beside the axis", "above": "Above the plot"}


class ChartLayout(NamedTuple):
    """A chart's style and the fonts it is drawn with."""

    style: CorpusStyle
    fonts: dict[str, Any]
    kind: str

    def window(self, table: pd.DataFrame) -> pd.DataFrame:
        """``table`` cut to the words the layout's x range draws."""
        return corpus_style.word_window(table, self.style, self.kind)

    def apply(self, fig: go.Figure) -> go.Figure:
        """``fig`` with the layout's style, in place."""
        return corpus_style.apply(fig, self.style, self.kind)

    def figure(
        self,
        fig: go.Figure,
        *,
        columns: list[str],
        colors: tuple[str, ...],
        **settings: object,
    ) -> dict[str, Any]:
        """The recipe's ``figure`` entry for ``fig``, drawn from a table with
        ``columns``: ``api.plot_corpus_figure``'s keyword arguments.

        A chart title left automatic is recorded as the one drawn, so the
        recipe's figure carries it though ``plot_corpus_figure`` would title
        the chart its own way; a chart drawn without one keeps the redraw's.
        """
        style = self.style.to_mapping()
        drawn = _title_text(fig)
        if self.style.chart_title is None and drawn and len(drawn) <= MAX_TITLE_CHARS:
            # The title drawn, which `plot_corpus_figure` would word its own way.
            style["chart_title"] = drawn
        return {
            "kind": self.kind,
            **settings,
            "colors": list(colors),
            **self.fonts,
            **style,
            "columns": [str(c) for c in columns],
        }


def _title_text(fig: go.Figure) -> str:
    title = fig.layout.title
    return str(title.text) if title and title.text else ""


def chart_layout(
    host: DeltaGenerator | None,
    *,
    key: str,
    kind: str,
    fonts: dict[str, Any],
    marks: bool = True,
) -> ChartLayout:
    """Draw a *Chart layout* panel in ``host`` and return what it sets.

    ``key`` names the view (its widgets' prefix); ``kind`` is the figure's
    ``plot_corpus_figure`` kind, which decides what the panel offers. ``fonts``
    are the page's canvas width and typography, which the panel's font
    settings override. ``marks=False`` leaves out the dot and line settings,
    for a chart drawn without dots (a categorical feature's boxes). Without a
    ``host`` the figure keeps its own layout.
    """
    if host is None:
        return ChartLayout(CorpusStyle(), dict(fonts), kind)
    with host.popover("Chart layout", icon=ICONS["axes"], key=f"{key}_layout"):
        st.caption(
            "Titles, axes and sizes of this chart. The recipe downloaded beside "
            "its table keeps them, so the figure can be redrawn."
        )
        size, fonts = _size_and_type(key, fonts)
        values: dict[str, object] = {
            **size,
            **_titles(key),
            **_axes(key, kind),
            **_legend(key, kind),
            **(_marks(key, kind) if marks else {}),
        }
        style = _checked(values)
    return ChartLayout(style, fonts, kind)


def _checked(values: dict[str, object]) -> CorpusStyle:
    """The style of the values its fields take; each refused one is named
    in the panel and left at the figure's own."""
    kept: dict[str, object] = {}
    for name, value in values.items():
        if value is None:
            continue
        try:
            corpus_style.from_mapping({name: value})
        except ValueError as exc:
            st.warning(f"{exc} The chart keeps its own.", icon=ICONS["warning"])
            continue
        kept[name] = value
    return corpus_style.from_mapping(kept)


def _number(
    host: DeltaGenerator,
    label: str,
    *,
    key: str,
    most: int,
    whole: bool = True,
    help: str | None = None,
) -> float | int | None:
    """A number input up to ``most`` that may be left blank (``None``: the
    figure's own)."""
    value = edit_model(
        host.number_input,
        label,
        key=key,
        value=None,
        # Streamlit refuses a float bound beside a whole one.
        min_value=1 if whole else 0.1,
        max_value=most if whole else float(most),
        step=1 if whole else None,
        placeholder="Auto",
        help=help,
    )
    if value is None:
        return None
    return int(value) if whole else float(value)


def _size_and_type(
    key: str, fonts: dict[str, Any]
) -> tuple[dict[str, object], dict[str, Any]]:
    """Width, height, font size, font and text color; the fonts with their
    overrides."""
    st.markdown("**Size and type**")
    width_col, first, second = st.columns(3)
    width = _number(
        width_col,
        "Width (px)",
        key=f"{key}_layout_width",
        most=4000,
        help=f"Left blank, the canvas's {fonts['canvas_width']} px. The page "
        "fits the chart to its column; a saved figure and the recipe keep it.",
    )
    height = _number(first, "Height (px)", key=f"{key}_layout_height", most=4000)
    font_size = _number(
        second,
        "Font size (px)",
        key=f"{key}_layout_font_size",
        most=200,
        help=f"Left blank, the canvas's {fonts['base_font_size']} px.",
    )
    family = edit_model(
        st.text_input,
        "Font",
        key=f"{key}_layout_font_family",
        max_chars=200,
        # The list's first family, as a person would name it.
        placeholder=str(fonts["font_family"]).split(",")[0].strip(" '\""),
        help="A CSS font list, such as Carlito, Calibri, sans-serif. Left "
        "blank, the app's font.",
    )
    custom = edit_model(
        st.toggle, "Text color", key=f"{key}_layout_font_color_on", value=False
    )
    color = edit_model(
        st.color_picker,
        "Color of titles, tick labels and legend",
        key=f"{key}_layout_font_color",
        value=_TEXT_COLOR,
        disabled=not custom,
    )
    out_fonts = dict(fonts)
    if width is not None:
        out_fonts["canvas_width"] = int(width)
    if font_size is not None:
        out_fonts["base_font_size"] = int(font_size)
    if family and str(family).strip():
        out_fonts["font_family"] = str(family).strip()
    return {"height": height, "font_color": color if custom else None}, out_fonts


def _title(key: str, label: str, name: str) -> str | None:
    """A title's toggle and text: ``""`` hidden, ``None`` automatic."""
    shown = edit_model(st.toggle, label, key=f"{key}_layout_{name}_on", value=True)
    text = edit_model(
        st.text_input,
        f"{label} text",
        key=f"{key}_layout_{name}",
        placeholder="Automatic",
        disabled=not shown,
        label_visibility="collapsed",
    )
    if not shown:
        return ""
    return str(text) if text else None


def _titles(key: str) -> dict[str, object]:
    st.markdown("**Titles**")
    out: dict[str, object] = {
        "chart_title": _title(key, "Chart title", "chart_title"),
        "x_axis_title": _title(key, "X axis title", "x_axis_title"),
        "y_axis_title": _title(key, "Y axis title", "y_axis_title"),
    }
    out["y_axis_title_position"] = (
        edit_model(
            st.segmented_control,
            "Y axis title",
            options=list(_TITLE_POSITIONS),
            format_func=_TITLE_POSITIONS.__getitem__,
            key=f"{key}_layout_y_axis_title_position",
            default="side",
            help="Above the plot, the title reads as one line, which fits a short chart.",
        )
        or "side"
    )
    return out


def _axes(key: str, kind: str) -> dict[str, object]:
    st.markdown("**Axes**")
    out: dict[str, object] = {}
    # The axis that names the groups has no ticks or range to set.
    named = {"overview": "y", "means": "x"}.get(kind)
    for axis in ("x", "y"):
        if axis == named:
            continue
        first, second, third = st.columns(3)
        out[f"{axis}_tick_count"] = _number(
            first,
            f"{axis.upper()} ticks",
            key=f"{key}_layout_{axis}_tick_count",
            most=50,
            help="At most this many ticks.",
        )
        out[f"{axis}_tick_step"] = _number(
            second,
            f"{axis.upper()} tick step",
            key=f"{key}_layout_{axis}_tick_step",
            most=1_000_000,
            whole=False,
            help="The distance between ticks, in the axis's units.",
        )
        suffix = edit_model(
            third.text_input,
            f"{axis.upper()} tick suffix",
            key=f"{key}_layout_{axis}_tick_suffix",
            placeholder="None",
        )
        out[f"{axis}_tick_suffix"] = suffix or None
        out[f"{axis}_range"] = _range(key, axis, kind)
    out["axis_lines"] = (
        edit_model(
            st.toggle,
            "Axis lines",
            key=f"{key}_layout_axis_lines",
            value=False,
            help="Both axes drawn as lines, with their ticks outside.",
        )
        or None
    )
    return out


def _range(key: str, axis: str, kind: str) -> list[float] | None:
    words = axis == "x" and kind in WORD_AXIS_KINDS
    low_label, high_label = (
        ("First word", "Last word") if words else (f"{axis.upper()} from", "to")
    )
    first, second = st.columns(2)
    low, high = (
        edit_model(
            column.number_input,
            label,
            key=f"{key}_layout_{axis}_range_{end}",
            value=None,
            placeholder="Auto",
            help="The word IDs to draw, both included." if words else None,
        )
        for column, label, end in (
            (first, low_label, "low"),
            (second, high_label, "high"),
        )
    )
    if low is None or high is None:
        return None
    return [float(cast("float", low)), float(cast("float", high))]


def _legend(key: str, kind: str) -> dict[str, object]:
    if kind not in ("profile", "distribution"):
        return {}
    st.markdown("**Legend**")
    first, second, third = st.columns(3)
    position = edit_model(
        first.selectbox,
        "Position",
        options=list(LEGEND_POSITIONS),
        format_func=LEGEND_POSITION_LABELS.__getitem__,
        key=f"{key}_layout_legend_position",
    )
    arrangement = edit_model(
        second.selectbox,
        "Arrangement",
        options=list(LEGEND_ARRANGEMENTS),
        format_func=LEGEND_ARRANGEMENT_LABELS.__getitem__,
        key=f"{key}_layout_legend_arrangement",
    )
    size = _number(third, "Text size (px)", key=f"{key}_layout_legend_size", most=200)
    colored = edit_model(
        st.toggle,
        "Names in series colors",
        key=f"{key}_layout_legend_names_colored",
        value=False,
        help="Each series' name after a dot, in its own color, with no sample line.",
    )
    spec = {"position": position, "arrangement": arrangement, "size": size}
    moved = position != "auto" or arrangement != "auto" or size is not None
    return {"legend": spec if moved else None, "legend_names_colored": colored or None}


def _marks(key: str, kind: str) -> dict[str, object]:
    if kind not in ("overview", "ranked", "means", "profile", "feature"):
        return {}
    st.markdown("**Marks**")
    first, second, third = st.columns(3)
    out: dict[str, object] = {}
    if kind != "means":
        out["marker_size"] = _number(
            first,
            "Dot size (px)",
            key=f"{key}_layout_marker_size",
            whole=False,
            most=100,
        )
    if kind == "feature":
        out["marker_opacity"] = _number(
            second,
            "Dot opacity",
            key=f"{key}_layout_marker_opacity",
            whole=False,
            most=1,
            help="From 0.1 to 1 (opaque).",
        )
        out["trend_line_width"] = _number(
            third,
            "Line (px)",
            key=f"{key}_layout_trend_line_width",
            whole=False,
            most=50,
        )
    if kind in ("overview", "ranked", "means"):
        out["error_bar_thickness"] = _number(
            second,
            "Error bar line (px)",
            key=f"{key}_layout_error_bar_thickness",
            whole=False,
            most=50,
        )
        out["error_bar_width"] = _number(
            third,
            "Error bar caps (px)",
            key=f"{key}_layout_error_bar_width",
            whole=False,
            most=100,
        )
    return out
