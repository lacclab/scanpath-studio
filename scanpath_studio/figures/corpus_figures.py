"""The Corpus Analysis figures, which ``api.plot_corpus_figure`` draws headless.

Each builder takes a tidy frame from ``aggregation.py`` plus the usual
``canvas_width`` / ``base_font_size`` / ``font_family`` and returns a
``go.Figure``. Empty input → a "(no data)" placeholder, matching
``make_trend_figure``.
"""

from __future__ import annotations

import html
import itertools
from collections.abc import Iterable, Sequence
from typing import Any

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from ..dataio.column_names import humanize_column
from .corpus_style import MEAN_TRACE, TREND_TRACE
from .figure_style import (
    CHART_FONT_FAMILY,
    COMPARISON_PALETTE,
    DEFAULT_FIXATION_COLOR,
    DEFAULT_HEATMAP_COLORSCALE,
    QUALITATIVE_PALETTE,
    TRENDLINE_COLOR,
)

# The public table kinds and their required columns, shared with the CLI.
# <series> and <value> stand for the two configurable column names.
CORPUS_COLUMNS = {
    "overview": ("<series>", "<value>", "lo", "hi"),
    "ranked": ("<series>", "<value>", "lo", "hi"),
    "means": ("<series>", "<value>"),
    "profile": ("word_id", "<value>"),
    "distribution": ("<value>",),
    "difference": ("word_id", "diff"),
    "feature": ("feature", "<value>"),
    "trend": ("trial_index", "<value>"),
    "time": ("x", "<value>"),
    "rates": ("word_id",),
    "matrix": ("word_id", "<series>", "<value>"),
    "readers": ("participant_id", "word_id", "<value>"),
    "density": ("duration_ms", "saccade_amplitude"),
    "progression": ("trial_id", "progressive", "regressive"),
    "landing": ("<value>",),
    "bars": ("measure", "group", "<value>"),
    "stimulus": ("word_id", "x", "y", "width", "height", "text", "<value>"),
}


def gap_runs(xs: Iterable[Any]) -> list[slice]:
    """Split ``xs`` (sorted) into runs with no gap: a new run starts where two
    whole-number ``xs`` are more than 1 apart — a trial the filters left out.
    Non-integer ``xs`` are one run."""
    xs = list(xs)
    try:
        whole = all(float(x).is_integer() for x in xs)
    except (TypeError, ValueError):
        whole = False
    if not whole:
        return [slice(0, len(xs))]
    cuts = [i for i in range(1, len(xs)) if float(xs[i]) - float(xs[i - 1]) > 1]
    bounds = [0, *cuts, len(xs)]
    return [slice(a, b) for a, b in itertools.pairwise(bounds)]


def break_at_gaps(xs: Iterable[Any], ys: Iterable[Any]) -> tuple[list[Any], list[Any]]:
    """``xs``/``ys`` with a ``None`` at every gap (see :func:`gap_runs`), so a
    Plotly line stops there instead of joining across it."""
    xs, ys = list(xs), list(ys)
    out_x: list[Any] = []
    out_y: list[Any] = []
    for i, run in enumerate(gap_runs(xs)):
        if i:
            out_x.append(None)
            out_y.append(None)
        out_x += xs[run]
        out_y += ys[run]
    return out_x, out_y


def make_trend_figure(
    df: pd.DataFrame,
    *,
    x_col: str,
    y_label: str,
    title: str,
    canvas_width: int,
    base_font_size: int,
    font_family: str,
    height: int = 340,
    x_label: str | None = None,
    break_gaps: bool = False,
) -> go.Figure:
    """Line+marker trend of ``value`` vs ``x_col``, with a ±SEM shaded band
    where ``df`` has a ``sem`` column.

    ``df`` has columns ``[x_col, "value"]`` and optionally ``"sem"`` (see
    ``aggregation.metric_by_trial_index``). Used by the Per reader and Groups
    subtabs for the trial-index trend. ``x_label`` titles the x axis — the
    caller's name for what ``x_col`` holds (a frame may call it ``x``, which
    is no title); without one, ``x_col`` humanized. ``break_gaps`` stops the
    line and band at a missing whole-number ``x`` (a filtered-out trial).
    """
    if x_label is None:
        x_label = x_col.replace("_", " ").capitalize()
    fig = go.Figure()
    font_settings = dict(family=font_family or CHART_FONT_FAMILY, size=base_font_size)
    if df is None or df.empty:
        fig.update_layout(
            template="plotly_white",
            font=font_settings,
            title=f"{title} (no data)",
            height=height,
        )
        return fig
    xs = df[x_col].to_numpy()
    ys = df["value"].to_numpy()
    if "sem" in df.columns:
        # Drawn first so the line sits on top.
        runs = gap_runs(xs) if break_gaps else [slice(0, len(xs))]
        fig.add_trace(_sem_band(xs, ys, df["sem"].to_numpy(), runs))
    line_x, line_y = break_at_gaps(xs, ys) if break_gaps else (xs, ys)
    fig.add_trace(
        go.Scatter(
            x=line_x,
            y=line_y,
            mode="lines+markers",
            line=dict(color=COMPARISON_PALETTE[0], width=2),
            marker=dict(size=5, color=COMPARISON_PALETTE[0]),
            name=y_label,
            hovertemplate=f"{x_label}: %{{x}}<br>{y_label}: %{{y:.1f}}<extra></extra>",
        )
    )
    fig.update_layout(
        height=height,
        width=canvas_width,
        autosize=False,
        margin=dict(l=60, r=10, t=40, b=45),
        template="plotly_white",
        font=font_settings,
        xaxis=dict(title=x_label),
        yaxis=dict(title=y_label),
        title=title,
        showlegend=False,
    )
    return fig


def _sem_band(
    xs: np.ndarray, ys: np.ndarray, sem: np.ndarray, runs: list[slice]
) -> go.Scatter:
    """The ±SEM band of a trend: one closed shape per unbroken run,
    ``None``-separated."""
    band_x: list[Any] = []
    band_y: list[Any] = []
    for i, run in enumerate(runs):
        if i:
            band_x.append(None)
            band_y.append(None)
        band_x += [*xs[run], *xs[run][::-1]]
        band_y += [*(ys[run] + sem[run]), *(ys[run] - sem[run])[::-1]]
    return go.Scatter(
        x=band_x,
        y=band_y,
        fill="toself",
        fillcolor="rgba(31,119,180,0.15)",
        line=dict(width=0),
        hoverinfo="skip",
        showlegend=False,
        name="±SEM",
    )


def individual_rows(table: pd.DataFrame) -> pd.Series:
    """A blank or missing participant ID marks a summary row."""
    ids = table["participant_id"]
    return ids.notna() & ids.ne("")


def trend_from_table(
    table: pd.DataFrame,
    *,
    trial_order: bool,
    label: str,
    title: str | None,
    x_label: str | None,
    fonts: dict[str, Any],
) -> go.Figure:
    """Draw the summary and any individual lines saved alongside it.

    The summary rows have no participant ID. A trial table for a single
    participant can omit the ID column altogether.
    """
    summary = table
    individuals = None
    if trial_order and "participant_id" in table:
        individual = individual_rows(table)
        if not individual.all():
            summary = table[~individual]
            individuals = table[individual]
        elif table["participant_id"].nunique() > 1:
            raise ValueError(
                "A trend with multiple participants needs group summary rows. "
                "Leave participant_id blank on those rows or select one participant."
            )
    x_col = "trial_index" if trial_order else "x"
    fig = make_trend_figure(
        summary.sort_values(x_col, kind="stable"),
        x_col=x_col,
        x_label=x_label,
        y_label=label,
        title=title if title is not None else label,
        break_gaps=trial_order,
        **fonts,
    )
    if individuals is not None:
        for reader, rows in individuals.groupby("participant_id"):
            rows = rows.sort_values("trial_index", kind="stable")
            x, y = break_at_gaps(rows["trial_index"], rows["value"])
            fig.add_scatter(
                x=x,
                y=y,
                mode="lines",
                line=dict(color="rgba(150,150,150,0.35)", width=1),
                name=str(reader),
                showlegend=False,
                hoverinfo="skip",
            )
    return fig


def _hex_to_rgba(color: str, alpha: float) -> str:
    """``#rrggbb`` → ``rgba(r,g,b,alpha)`` for translucent spread bands. A
    non-hex colour (``rgb(...)`` / named) cannot take the alpha this way, so it
    returns a grey fallback for those."""
    c = str(color).lstrip("#")
    if len(c) == 6:
        try:
            r, g, b = (int(c[i : i + 2], 16) for i in (0, 2, 4))
            return f"rgba({r},{g},{b},{alpha})"
        except ValueError:
            pass
    return f"rgba(120,120,120,{alpha})"


def _no_data_figure(
    title: str, *, font_family: str, base_font_size: int, height: int = 340
) -> go.Figure:
    fig = go.Figure()
    fig.update_layout(
        template="plotly_white",
        font=dict(family=font_family or CHART_FONT_FAMILY, size=base_font_size),
        title=f"{title} (no data)",
        height=height,
    )
    return fig


def make_small_multiples_figure(
    per_reader: pd.DataFrame,
    *,
    measure_label: str,
    canvas_width: int,
    base_font_size: int,
    font_family: str,
    cohort: pd.DataFrame | None = None,
    aggregate: str = "mean",
    max_panels: int = 12,
    panel_height: int = 110,
) -> go.Figure:
    """Stacked per-reader word profiles — one panel per participant.

    ``per_reader`` is tidy ``[participant_id, word_id, value]`` (see
    ``aggregation.per_reader_word_measure``); panels share the X (reading order).
    ``cohort`` (``[word_id, value]``) draws a faint cohort-mean overlay in each
    panel. Caps at ``max_panels`` readers and titles the overflow (no silent cut).
    """
    from plotly.subplots import make_subplots

    if per_reader is None or per_reader.empty:
        return _no_data_figure(
            f"{measure_label} per participant",
            font_family=font_family,
            base_font_size=base_font_size,
        )
    readers = list(pd.unique(per_reader["participant_id"]))
    n_total = len(readers)
    readers = readers[:max_panels]
    n = len(readers)
    # Each panel's title (the reader id) sits in the gap above it, so the gap
    # is sized in pixels from the font rather than as a fixed fraction of the
    # figure: a fraction shrinks with few panels and the title lands on the
    # panel above's lowest tick row.
    title_gap_px = round(base_font_size * 2.2) + 6
    plot_px = panel_height * n + title_gap_px * (n - 1)
    fig = make_subplots(
        rows=n,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=title_gap_px / plot_px if n > 1 else 0.0,
        subplot_titles=[str(r) for r in readers],
    )
    cohort_xy = None
    if cohort is not None and not cohort.empty:
        c = cohort.sort_values("word_id")
        cohort_xy = (c["word_id"].to_numpy(), c["value"].to_numpy())
    for i, reader in enumerate(readers, start=1):
        sub = per_reader[per_reader["participant_id"] == reader].sort_values("word_id")
        if cohort_xy is not None:
            fig.add_trace(
                go.Scatter(
                    x=cohort_xy[0],
                    y=cohort_xy[1],
                    mode="lines",
                    line=dict(color="rgba(120,120,120,0.45)", width=1.2, dash="dot"),
                    name=f"Cohort {aggregate}",
                    showlegend=(i == 1),
                    hoverinfo="skip",
                ),
                row=i,
                col=1,
            )
        fig.add_trace(
            go.Scatter(
                x=sub["word_id"].to_numpy(),
                y=sub["value"].to_numpy(),
                mode="lines+markers",
                line=dict(color=COMPARISON_PALETTE[0], width=1.5),
                marker=dict(size=3, color=COMPARISON_PALETTE[0]),
                name=str(reader),
                showlegend=False,
                customdata=sub["word_text"].to_numpy() if "word_text" in sub else None,
                hovertemplate=(
                    "word %{x}"
                    + ("  %{customdata}" if "word_text" in sub else "")
                    + f"<br>{measure_label}: %{{y:.3~g}}<extra></extra>"
                ),
            ),
            row=i,
            col=1,
        )
    title = measure_label
    if n_total > n:
        title += f"<br><sup>showing {n} of {n_total} participants</sup>"
    margin_top = 50 + title_gap_px
    margin_bottom = 40
    fig.update_layout(
        height=plot_px + margin_top + margin_bottom,
        width=canvas_width,
        autosize=False,
        margin=dict(l=55, r=10, t=margin_top, b=margin_bottom),
        template="plotly_white",
        font=dict(family=font_family or CHART_FONT_FAMILY, size=base_font_size),
        title=title,
        legend=dict(orientation="h", yanchor="bottom", y=1.0, xanchor="right", x=1),
    )
    fig.update_xaxes(title_text="Word (reading order)", row=n, col=1)
    return fig


def make_word_matrix_heatmap(
    df: pd.DataFrame,
    *,
    row_col: str,
    measure_label: str,
    canvas_width: int,
    base_font_size: int,
    font_family: str,
    value_col: str = "value",
    colorscale: str = DEFAULT_HEATMAP_COLORSCALE,
    row_order: Iterable[Any] | None = None,
    height: int | None = None,
    row_label: str | None = None,
) -> go.Figure:
    """Word × {reader|group} heatmap.

    ``df`` is long ``[row_col, word_id, value_col]``; rows become Y, ``word_id``
    X, ``value_col`` the color. ``row_order`` pins the row order (e.g. Group A
    above Group B). Bright columns = universally hard words; bright rows = a
    uniformly slow reader. ``row_label`` names the rows (the dataset's own name
    for ``row_col``); without one, ``row_col`` humanized.
    """
    if row_label is None:
        row_label = humanize_column(row_col)
    if df is None or df.empty:
        return _no_data_figure(
            f"{measure_label} by {row_label} × word",
            font_family=font_family,
            base_font_size=base_font_size,
        )
    # Retain all-missing columns and rows. Only real word IDs belong on the
    # axis, each one cell wide even when the IDs are not consecutive.
    matrix = df.dropna(subset=[row_col, "word_id"]).pivot_table(
        index=row_col, columns="word_id", values=value_col, aggfunc="mean", dropna=False
    )
    if row_order is not None:
        keep = [r for r in row_order if r in matrix.index]
        matrix = matrix.reindex(keep)
    fig = go.Figure(
        go.Heatmap(
            z=matrix.to_numpy(dtype=float, na_value=np.nan),
            hoverongaps=False,
            showscale=bool(matrix.notna().any().any()),
            x=[int(c) if float(c).is_integer() else c for c in matrix.columns],
            y=[str(r) for r in matrix.index],
            colorscale=colorscale,
            colorbar=dict(title=measure_label),
            hovertemplate="word %{x}<br>%{y}<br>"
            + measure_label
            + ": %{z:.1f}<extra></extra>",
        )
    )
    n_rows = max(len(matrix.index), 1)
    fig.update_layout(
        height=height or min(900, max(270, 26 * n_rows + 120)),
        width=canvas_width,
        autosize=False,
        margin=dict(l=120, r=10, t=50, b=45),
        template="plotly_white",
        font=dict(family=font_family or CHART_FONT_FAMILY, size=base_font_size),
        title=f"{measure_label} — {row_label} × word",
        xaxis=dict(title="Word (reading order)", type="category", showgrid=False),
        yaxis=dict(
            title=row_label, type="category", showgrid=False, autorange="reversed"
        ),
    )
    if matrix.isna().any().any():
        fig.update_layout(
            plot_bgcolor="#d1d5db",
            title_subtitle_text="Gray cells have no value. Recorded zeros use the color scale.",
            margin_t=75,
        )
    return fig


def make_word_profile_figure(
    profiles: dict[str, Any],
    *,
    measure_label: str,
    subject: str | None = None,
    canvas_width: int,
    base_font_size: int,
    font_family: str,
    spread_label: str = "SD",
    colors: Sequence[str] | None = None,
    height: int = 380,
    aggregate: str = "mean",
) -> go.Figure:
    """Cohort word profile(s): mean line + shaded spread band.

    ``profiles`` maps a label → ``[word_id, value, lo, hi]`` (see
    ``aggregation.cohort_word_profile``). One entry draws the "average reader of
    this text" with uncertainty; several overlay (e.g. two groups). When the
    text and screen are known, ``subject`` names them above the labelled axes.
    """
    entries = [
        (str(k), v)
        for k, v in (profiles or {}).items()
        if v is not None and not v.empty
    ]
    if not entries:
        return _no_data_figure(
            f"{measure_label} word profile",
            font_family=font_family,
            base_font_size=base_font_size,
            height=height,
        )
    fig = go.Figure()
    single = len(entries) == 1
    for i, (label, prof) in enumerate(entries):
        prof = prof.sort_values("word_id")
        xs = prof["word_id"].to_numpy()
        supported = prof["value"].notna()
        if "enough" in prof:
            supported &= prof["enough"]
        ys = prof["value"].where(supported).to_numpy()
        color_choices = tuple(colors or COMPARISON_PALETTE)
        color = color_choices[i % len(color_choices)]
        rgba = _hex_to_rgba(color, 0.15)
        if {"lo", "hi"} <= set(prof.columns):
            lo = prof["lo"].to_numpy()
            hi = prof["hi"].to_numpy()
            # Runs use positions in the word catalog: IDs need not be consecutive.
            covered = supported & np.isfinite(lo) & np.isfinite(hi)
            if "n" in prof:
                covered &= prof["n"].ge(2)
            positions = np.flatnonzero(covered)
            for run in np.split(positions, np.flatnonzero(np.diff(positions) > 1) + 1):
                if run.size:
                    fig.add_trace(
                        go.Scatter(
                            x=np.concatenate([xs[run], xs[run][::-1]]),
                            y=np.concatenate([hi[run], lo[run][::-1]]),
                            fill="toself",
                            fillcolor=rgba,
                            line=dict(width=0),
                            hoverinfo="skip",
                            showlegend=False,
                            name=f"{label} {spread_label}",
                        )
                    )
        fig.add_trace(
            go.Scatter(
                x=xs,
                y=ys,
                mode="lines+markers",
                line=dict(color=color, width=2),
                marker=dict(size=4, color=color),
                name=label,
                showlegend=not single,
                customdata=prof["word_text"].to_numpy()
                if "word_text" in prof
                else None,
                text=prof["n"].to_numpy() if "n" in prof else None,
                hovertemplate=(
                    "word %{x}"
                    + ("  %{customdata}" if "word_text" in prof else "")
                    + ("<br>Readers n = %{text}" if "n" in prof else "")
                    + f"<br>{measure_label}: %{{y:.3~g}}<extra></extra>"
                ),
            )
        )
    band = f", {spread_label} band" if any(t.fill == "toself" for t in fig.data) else ""
    if (
        single
        and {"n", "lo", "hi"} <= set(entries[0][1].columns)
        and entries[0][1]["n"].max() == 1
    ):
        band = " · One reader per word · between-reader spread unavailable"
    title = (
        f"{html.escape(subject)}<br><sup>{aggregate.capitalize()} across participants{band}</sup>"
        if subject
        else f"{measure_label}<br><sup>By word · cohort {aggregate}{band}</sup>"
    )
    fig.update_layout(
        height=height,
        width=canvas_width,
        autosize=False,
        margin=dict(l=60, r=10, t=65, b=45),
        template="plotly_white",
        font=dict(family=font_family or CHART_FONT_FAMILY, size=base_font_size),
        title=title,
        xaxis=dict(title="Word (reading order)"),
        yaxis=dict(title=measure_label),
        showlegend=not single,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    return fig


#: What a measure vs feature chart draws over its dots.
FEATURE_LINES = ("trend", "mean", "none")
#: A chart with more dots than this is drawn on a canvas (WebGL): the browser
#: slows down on that many separate shapes.
_CANVAS_DOTS = 5000
#: How far ``jitter`` moves a dot to either side of its whole number.
_JITTER = 0.3
_MEAN_LINE_COLOR = "#111111"


def _whole_numbers(x: np.ndarray) -> bool:
    return bool(x.size) and bool(np.all(x == np.round(x)))


def _feature_trace(dots: int) -> type[go.Scatter | go.Scattergl]:
    """The trace type of a chart with this many dots. Its line takes the same
    one: Plotly draws every canvas trace over every SVG one, so an SVG line
    would lie under canvas dots."""
    return go.Scattergl if dots > _CANVAS_DOTS else go.Scatter


def _feature_dots(
    x: np.ndarray,
    y: np.ndarray,
    *,
    text: np.ndarray | None,
    labels: tuple[str, str],
    color: str,
    jitter: bool,
) -> go.Scatter | go.Scattergl:
    """One dot per word, smaller and fainter the more there are, so that
    thousands of them still show where most words lie."""
    drawn = x
    if jitter and _whole_numbers(x):
        # The same offsets on every draw, so a chart redraws identically.
        drawn = x + np.random.default_rng(0).uniform(-_JITTER, _JITTER, x.size)
    custom = [x] if text is None else [x, text]
    feature_label, measure_label = labels
    return _feature_trace(x.size)(
        x=drawn,
        y=y,
        mode="markers",
        marker=dict(
            size=6 if x.size <= 2000 else 4,
            color=color,
            opacity=float(np.clip(round(3500 / max(x.size, 1), 2), 0.08, 0.6)),
        ),
        name="words",
        customdata=np.stack([np.asarray(c, dtype=object) for c in custom], axis=-1),
        hovertemplate=(
            f"{feature_label}: %{{customdata[0]:.2f}}<br>{measure_label}: %{{y:.1f}}"
            + ("" if text is None else "<br>%{customdata[1]}")
            + "<extra></extra>"
        ),
    )


def _mean_by_feature(x: np.ndarray, y: np.ndarray) -> pd.DataFrame:
    """The mean of ``y`` along ``x``, as ``[x, mean, n]``: at each value of a
    whole-number feature with at most 40 of them, else in steps of equal, round
    width (at most 21), each at the mean ``x`` of its words, so that no mean
    lies beyond the words it is about.

    A step with fewer than 3 words, or than 1 in 2,000 of them, is left out:
    its mean would be about those few words.
    """
    step = x
    if np.ptp(x) > 0 and not (_whole_numbers(x) and np.unique(x).size <= 40):
        rough = float(np.ptp(x)) / 20
        scale = 10.0 ** np.floor(np.log10(rough))
        width = next(
            m * scale for m in (1, 2, 5, 10) if m * scale >= rough * (1 - 1e-9)
        )
        step = np.floor(x / width + 0.5)
    means = (
        pd.DataFrame({"x": x, "y": y})
        .groupby(step)
        .agg(x=("x", "mean"), mean=("y", "mean"), n=("y", "size"))
        .reset_index(drop=True)
    )
    return means.loc[means["n"] >= max(3, round(x.size / 2000))]


def _mean_line(
    x: np.ndarray, y: np.ndarray, *, labels: tuple[str, str]
) -> go.Scatter | go.Scattergl:
    means = _mean_by_feature(x, y)
    return _feature_trace(x.size)(
        x=means["x"],
        y=means["mean"],
        mode="lines+markers",
        line=dict(color=_MEAN_LINE_COLOR, width=2),
        marker=dict(color=_MEAN_LINE_COLOR, size=6),
        name=MEAN_TRACE,
        customdata=means["n"],
        hovertemplate=(
            f"{labels[0]}: %{{x:.4~g}}<br>Mean {labels[1]}: %{{y:.1f}}"
            "<br>%{customdata:,} words<extra></extra>"
        ),
    )


def make_feature_scatter_figure(
    df: pd.DataFrame,
    *,
    measure_label: str,
    feature_label: str,
    categorical: bool,
    canvas_width: int,
    base_font_size: int,
    font_family: str,
    height: int = 400,
    colors: Sequence[str] | None = None,
    line: str = "trend",
    jitter: bool = False,
) -> go.Figure:
    """Per-word measure vs a bundled linguistic feature.

    Numeric feature → scatter, its dots in ``colors[0]``, with the ``line``
    chosen (`FEATURE_LINES`): an OLS trend with Pearson r and n inside the
    plot, or the mean of the words at each value (`_mean_by_feature`).
    ``jitter`` spreads the dots of a whole-number feature sideways; the lines
    and the hover keep the values. Categorical feature (POS) → one box per
    category.
    """
    if line not in FEATURE_LINES:
        raise ValueError(f"feature_line must be one of {', '.join(FEATURE_LINES)}.")
    if df is None or df.empty or "feature" not in df.columns:
        return _no_data_figure(
            f"{measure_label} vs {feature_label}",
            font_family=font_family,
            base_font_size=base_font_size,
            height=height,
        )
    font_settings = dict(family=font_family or CHART_FONT_FAMILY, size=base_font_size)
    fig = go.Figure()
    if categorical:
        cats = sorted(df["feature"].dropna().astype(str).unique())
        for i, cat in enumerate(cats):
            vals = df.loc[df["feature"].astype(str) == cat, "value"].dropna().to_numpy()
            if vals.size:
                fig.add_trace(
                    go.Box(
                        y=vals,
                        name=cat,
                        boxpoints="outliers",
                        marker_color=QUALITATIVE_PALETTE[i % len(QUALITATIVE_PALETTE)],
                    )
                )
        fig.update_layout(
            xaxis=dict(title=feature_label),
            yaxis=dict(title=measure_label),
            showlegend=False,
        )
        title = f"{measure_label} by {feature_label}"
    else:
        x = pd.to_numeric(df["feature"], errors="coerce").to_numpy()
        y = pd.to_numeric(df["value"], errors="coerce").to_numpy()
        ok = ~(np.isnan(x) | np.isnan(y))
        x, y = x[ok], y[ok]
        fig.add_trace(
            _feature_dots(
                x,
                y,
                text=df.loc[ok, "word_text"].to_numpy() if "word_text" in df else None,
                labels=(feature_label, measure_label),
                color=colors[0] if colors else COMPARISON_PALETTE[0],
                jitter=jitter,
            )
        )
        stats = None
        if line == "mean" and x.size:
            fig.add_trace(_mean_line(x, y, labels=(feature_label, measure_label)))
        elif line == "trend" and x.size >= 2 and np.std(x) > 0:
            slope, intercept = np.polyfit(x, y, 1)
            xs = np.array([x.min(), x.max()])
            fig.add_trace(
                _feature_trace(x.size)(
                    x=xs,
                    y=slope * xs + intercept,
                    mode="lines",
                    line=dict(color=TRENDLINE_COLOR, width=2, dash="dash"),
                    name=TREND_TRACE,
                    hoverinfo="skip",
                )
            )
            stats = (float(np.corrcoef(x, y)[0, 1]), x.size)
        fig.update_layout(
            xaxis=dict(title=feature_label),
            yaxis=dict(title=measure_label),
            showlegend=False,
        )
        if stats is not None:
            _add_correlation_label(fig, *stats)
        title = f"{measure_label} vs {feature_label}"
    fig.update_layout(
        height=height,
        width=canvas_width,
        autosize=False,
        margin=dict(l=60, r=10, t=45, b=50),
        template="plotly_white",
        font=font_settings,
        title=title,
    )
    return fig


#: The annotation that states a measure vs feature chart's r and n.
CORRELATION_ANNOTATION = "corpus_feature_correlation"


def _add_correlation_label(fig: go.Figure, r: float, n: int) -> None:
    """``r`` and ``n`` inside the plot, in the top corner the trend line
    leaves free: the left for a rising line, the right for a falling one.
    Inside the plot, they stay when the chart's title is hidden or retitled."""
    side = "left" if r >= 0 else "right"
    fig.add_annotation(
        name=CORRELATION_ANNOTATION,
        text=f"r = {r:.2f}, n = {n}",
        xref="paper",
        yref="paper",
        x=0.02 if side == "left" else 0.98,
        y=0.98,
        xanchor=side,
        yanchor="top",
        showarrow=False,
        bgcolor="rgba(255,255,255,0.75)",
    )


def make_word_rate_figure(
    df: pd.DataFrame,
    *,
    canvas_width: int,
    base_font_size: int,
    font_family: str,
    height: int = 360,
) -> go.Figure:
    """Skip / regression-in rate per word — lollipop bars."""
    if df is None or df.empty:
        return _no_data_figure(
            "Skip / regression-in rate per word",
            font_family=font_family,
            base_font_size=base_font_size,
            height=height,
        )
    df = df.sort_values("word_id")
    xs = df["word_id"].to_numpy()
    fig = go.Figure()
    series = [
        ("Skip rate", "skip_rate", COMPARISON_PALETTE[0]),
        ("Regression-in rate", "regression_in_rate", COMPARISON_PALETTE[1]),
    ]
    for name, col, color in series:
        if col not in df.columns:
            continue
        ys = pd.to_numeric(df[col], errors="coerce").to_numpy()
        fig.add_trace(
            go.Bar(
                x=xs,
                y=ys,
                name=name,
                marker_color=color,
                opacity=0.8,
                hovertemplate="word %{x}<br>" + name + ": %{y:.0%}<extra></extra>",
            )
        )
    fig.update_layout(
        height=height,
        width=canvas_width,
        autosize=False,
        margin=dict(l=55, r=10, t=45, b=45),
        template="plotly_white",
        font=dict(family=font_family or CHART_FONT_FAMILY, size=base_font_size),
        title="Skip / regression-in rate per word",
        xaxis=dict(title="Word (reading order)"),
        yaxis=dict(title="Rate", tickformat=".0%"),
        barmode="group",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    return fig


OVERVIEW_VISIBLE_ROWS = 12

#: What an overview draws around each dot, and the columns it reads for it.
OVERVIEW_SPREADS = {"range": ("lo", "hi"), "sd": ("sd",), "none": ()}


def _overview_range(
    rows: pd.DataFrame, value_col: str, *, as_percent: bool
) -> tuple[pd.Series, pd.Series]:
    """Check observed bounds and return their distances above and below the mean."""
    mean, lo, hi = (
        rows[[value_col, "lo", "hi"]].to_numpy(dtype=float, na_value=np.nan).T
    )
    if not np.isfinite([mean, lo, hi]).all():
        raise ValueError(
            "Each measured overview row needs a finite mean, minimum (lo) and maximum (hi)."
        )
    if as_percent and ((lo < 0).any() or (hi > 1).any()):
        raise ValueError(
            "Supply overview percentages as proportions from 0 to 1, including their bounds."
        )
    if ((mean < lo) & ~np.isclose(mean, lo, rtol=1e-12, atol=0)).any() or (
        (mean > hi) & ~np.isclose(mean, hi, rtol=1e-12, atol=0)
    ).any():
        raise ValueError(
            "An overview mean must fall between its minimum (lo) and maximum (hi)."
        )
    return (rows["hi"] - rows[value_col]).clip(lower=0), (
        rows[value_col] - rows["lo"]
    ).clip(lower=0)


def _overview_sd(rows: pd.DataFrame, value_col: str, *, as_percent: bool) -> pd.Series:
    """A missing sample SD leaves a dot without a bar. Never clip mean ± SD."""
    mean, sd = rows[[value_col, "sd"]].to_numpy(dtype=float, na_value=np.nan).T
    if not np.isfinite(mean).all() or np.isinf(sd).any() or (sd < 0).any():
        raise ValueError(
            "An overview needs finite means and nonnegative, finite SDs or blanks."
        )
    if as_percent and ((mean < 0).any() or (mean > 1).any() or (sd > 1).any()):
        raise ValueError("Supply overview means and SDs as proportions from 0 to 1.")
    return rows["sd"]


def _measured_groups(
    table: pd.DataFrame,
    group_col: str,
    value_col: str,
    *,
    as_percent: bool,
    spread: str,
) -> tuple[pd.DataFrame, tuple[pd.Series, pd.Series] | None]:
    """An overview table's groups with a value, highest first and checked,
    and how far each one's bar runs above and below its mean (``None``:
    ``spread`` draws none)."""
    if spread not in OVERVIEW_SPREADS:
        raise ValueError("Choose 'range', 'sd' or 'none' for overview_spread.")
    stats = [value_col, *OVERVIEW_SPREADS[spread]]
    measured = table[[group_col, *stats]].copy()
    measured[stats] = measured[stats].apply(pd.to_numeric)
    measured = measured.dropna(subset=stats, how="all")
    if measured.empty:
        return measured, None
    if measured[group_col].isna().any():
        raise ValueError("Each measured overview row needs a group ID.")
    measured = measured.sort_values(value_col, ascending=False, kind="stable")
    if spread == "sd":
        sd = _overview_sd(measured, value_col, as_percent=as_percent)
        return measured, (sd, sd)
    if spread == "range":
        return measured, _overview_range(measured, value_col, as_percent=as_percent)
    values = measured[value_col].to_numpy(dtype=float, na_value=np.nan)
    if not np.isfinite(values).all():
        raise ValueError("Each overview row needs a finite value.")
    if as_percent and ((values < 0) | (values > 1)).any():
        raise ValueError("Supply overview percentages as proportions from 0 to 1.")
    return measured, None


def _group_hover(
    rows: pd.DataFrame, names: list[str], axis: str, *, as_percent: bool, spread: str
) -> tuple[list[tuple[Any, ...]], str]:
    """Each group's hover data and the template that reads it, with the mean
    on ``axis``."""
    fmt, what, detail = ".1%" if as_percent else ".4~g", "Mean ", ""
    custom: list[tuple[Any, ...]]
    if spread == "none":
        custom = [(name,) for name in names]
        # A count shows every digit: 12,345 words.
        fmt, what = ".1%" if as_percent else ",.6~g", ""
    elif spread == "sd":
        sd_fmt = ".1%" if as_percent else ".4g"
        labels = [
            "SD unavailable" if pd.isna(sd) else f"SD {sd:{sd_fmt}}"
            for sd in rows["sd"]
        ]
        custom = list(zip(names, labels, strict=True))
        detail = "<br>%{customdata[1]}"
    else:
        custom = list(zip(names, rows["lo"], rows["hi"], strict=True))
        detail = f"<br>Range %{{customdata[1]:{fmt}}} to %{{customdata[2]:{fmt}}}"
    return custom, (
        f"<b>%{{customdata[0]}}</b><br>{what}%{{{axis}:{fmt}}}{detail}<extra></extra>"
    )


#: A ranked chart names its groups under the axis up to this many; past it
#: the names would run into each other, and the axis counts them instead.
_NAMED_GROUPS = 30


def make_ranked_groups_figure(
    table: pd.DataFrame,
    *,
    group_col: str,
    value_col: str = "value",
    measure_label: str,
    group_label: str = "Groups",
    canvas_width: int,
    base_font_size: int,
    font_family: str,
    colors: Sequence[str] | None = None,
    as_percent: bool = False,
    overview_spread: str = "range",
) -> go.Figure:
    """Every group of an overview table side by side, from the lowest value to
    the highest, with the same means and bars as `make_corpus_overview_figure`.
    ``group_label`` names them on the x axis (*Texts*)."""
    measured, bars = _measured_groups(
        table, group_col, value_col, as_percent=as_percent, spread=overview_spread
    )
    if measured.empty:
        return _no_data_figure(
            measure_label, font_family=font_family, base_font_size=base_font_size
        )
    rows = measured.iloc[::-1]
    names = rows[group_col].astype(str).tolist()
    count = len(rows)
    named = count <= _NAMED_GROUPS
    color = colors[0] if colors else DEFAULT_FIXATION_COLOR
    custom, hover = _group_hover(
        rows, names, "y", as_percent=as_percent, spread=overview_spread
    )
    fig = go.Figure(
        go.Scatter(
            x=list(range(1, count + 1)),
            y=rows[value_col],
            mode="markers",
            marker=dict(size=int(np.clip(900 // count, 5, 10)), color=color),
            error_y=dict(
                type="data",
                symmetric=False,
                array=bars[0].iloc[::-1],
                arrayminus=bars[1].iloc[::-1],
                # Bars that touch each other are drawn pale, without caps, so
                # that the dots stand out from them.
                color=color if named else _hex_to_rgba(color, 0.3),
                thickness=1.5,
                width=4 if named else 0,
            )
            if bars is not None
            else None,
            customdata=custom,
            hovertemplate=hover,
        )
    )
    fig.update_layout(
        template="plotly_white",
        width=canvas_width,
        height=380,
        margin=dict(l=60, r=15, t=32, b=50),
        font=dict(family=font_family or CHART_FONT_FAMILY, size=base_font_size),
        showlegend=False,
    )
    fig.update_xaxes(
        title_text=f"{group_label} (n = {count:,}), from lowest to highest",
        range=[0.5 - 0.01 * count, count + 0.5 + 0.01 * count],
        automargin=True,
        showgrid=False,
        zeroline=False,
    )
    if named:
        fig.update_xaxes(
            tickmode="array",
            tickvals=list(range(1, count + 1)),
            ticktext=[
                label if len(label) <= 28 else label[:27] + "…" for label in names
            ],
        )
    fig.update_yaxes(
        title_text=measure_label,
        automargin=True,
        tickformat="~%" if as_percent else None,
    )
    return fig


def make_group_means_figure(
    table: pd.DataFrame,
    *,
    group_col: str,
    value_col: str = "value",
    measure_label: str,
    spread_label: str = "SD",
    canvas_width: int,
    base_font_size: int,
    font_family: str,
    colors: Sequence[str] | None = None,
    as_percent: bool = False,
    height: int = 380,
) -> go.Figure:
    """One bar per group, in the table's order: its mean, with an error bar
    ``error`` long on either side where the table has one. ``spread_label``
    says what that length is (SEM, SD)."""
    rows = table.assign(**{value_col: pd.to_numeric(table[value_col])})
    rows = rows.loc[np.isfinite(rows[value_col].to_numpy(dtype=float, na_value=np.nan))]
    if rows.empty:
        return _no_data_figure(
            measure_label, font_family=font_family, base_font_size=base_font_size
        )
    names = rows[group_col].astype(str).tolist()
    if len(set(names)) < len(names):
        raise ValueError("Each group needs a name of its own.")
    if as_percent and not rows[value_col].between(0, 1).all():
        raise ValueError("Supply group percentages as proportions from 0 to 1.")
    palette = tuple(colors or COMPARISON_PALETTE)
    fmt = ".1%" if as_percent else ".4~g"
    notes, bars = [""] * len(rows), None
    if "error" in rows:
        bars = pd.to_numeric(rows["error"])
        error = bars.to_numpy(dtype=float, na_value=np.nan)
        if np.isinf(error).any() or (error < 0).any():
            raise ValueError("A group's error must be zero or more, or blank.")
        error_fmt = ".1%" if as_percent else ".4g"
        notes = [
            f"<br>{spread_label} unavailable"
            if np.isnan(e)
            else f"<br>±{e:{error_fmt}} {spread_label}"
            for e in error
        ]
    fig = go.Figure(
        go.Bar(
            x=names,
            y=rows[value_col],
            width=0.6,
            marker_color=[palette[i % len(palette)] for i in range(len(rows))],
            error_y=dict(
                type="data", array=bars, color=_MEAN_LINE_COLOR, thickness=1.5, width=8
            )
            if bars is not None
            else None,
            customdata=notes,
            hovertemplate=(
                f"<b>%{{x}}</b><br>Mean %{{y:{fmt}}}%{{customdata}}<extra></extra>"
            ),
        )
    )
    fig.update_layout(
        template="plotly_white",
        width=canvas_width,
        height=height,
        margin=dict(l=60, r=15, t=32, b=40),
        font=dict(family=font_family or CHART_FONT_FAMILY, size=base_font_size),
        showlegend=False,
    )
    fig.update_xaxes(type="category", automargin=True)
    fig.update_yaxes(
        title_text=measure_label,
        automargin=True,
        tickformat="~%" if as_percent else None,
    )
    return fig


def make_corpus_overview_figure(
    table: pd.DataFrame,
    *,
    group_col: str,
    value_col: str = "value",
    measure_label: str,
    canvas_width: int,
    base_font_size: int,
    font_family: str,
    colors: Sequence[str] | None = None,
    as_percent: bool = False,
    overview_spread: str = "range",
) -> go.Figure:
    """Rank groups by value, highest first: means with the observed range or one
    sample SD either side, or with ``overview_spread="none"`` a single value
    each, as a text has one number of words."""
    measured, bars = _measured_groups(
        table, group_col, value_col, as_percent=as_percent, spread=overview_spread
    )
    if measured.empty:
        return _no_data_figure(
            measure_label, font_family=font_family, base_font_size=base_font_size
        )
    rows = measured.head(OVERVIEW_VISIBLE_ROWS)
    names = rows[group_col].astype(str).tolist()
    color = colors[0] if colors else DEFAULT_FIXATION_COLOR
    custom, hover = _group_hover(
        rows, names, "x", as_percent=as_percent, spread=overview_spread
    )
    fig = go.Figure(
        go.Scatter(
            x=rows[value_col],
            y=list(range(len(rows))),
            mode="markers",
            marker=dict(size=10, color=color),
            error_x=dict(
                type="data",
                symmetric=False,
                array=bars[0].head(len(rows)),
                arrayminus=bars[1].head(len(rows)),
                color=color,
                thickness=1.5,
                width=4,
            )
            if bars is not None
            else None,
            customdata=custom,
            hovertemplate=hover,
        )
    )
    truncated = len(rows) < len(measured)
    fig.update_layout(
        template="plotly_white",
        width=canvas_width,
        height=max(195, 82 + 25 * len(rows)),
        margin=dict(l=10, r=25, t=34 if truncated else 12, b=40),
        font=dict(family=font_family or CHART_FONT_FAMILY, size=base_font_size),
        title=dict(
            text=f"Highest {len(rows)} of {len(measured):,} "
            + ("values" if bars is None else "means"),
            font_size=base_font_size,
        )
        if truncated
        else None,
        showlegend=False,
    )
    fig.update_yaxes(
        tickmode="array",
        tickvals=list(range(len(rows))),
        ticktext=[label if len(label) <= 28 else label[:27] + "…" for label in names],
        range=[len(rows) - 0.5, -0.5],
        automargin=True,
        showgrid=False,
        zeroline=False,
    )
    fig.update_xaxes(
        title_text=measure_label,
        automargin=True,
        tickformat="~%" if as_percent else None,
    )
    return fig


def make_distribution_figure(
    groups: dict[str, Any],
    *,
    metric_label: str,
    canvas_width: int,
    base_font_size: int,
    font_family: str,
    kind: str = "violin",
    colors: Sequence[str] | None = None,
    height: int = 380,
) -> go.Figure:
    """Overlaid metric distributions — one violin/box per group."""
    arrays = [
        (str(name), np.asarray(arr, dtype="float64"))
        for name, arr in (groups or {}).items()
        if arr is not None and len(arr)
    ]
    if not arrays:
        return _no_data_figure(
            f"{metric_label} distribution",
            font_family=font_family,
            base_font_size=base_font_size,
            height=height,
        )
    fig = go.Figure()
    for i, (name, arr) in enumerate(arrays):
        color_choices = tuple(colors or QUALITATIVE_PALETTE)
        color = color_choices[i % len(color_choices)]
        if kind == "box":
            fig.add_trace(
                go.Box(
                    y=arr,
                    name=name,
                    marker_color=color,
                    boxmean=True,
                    boxpoints="outliers",
                )
            )
        else:
            fig.add_trace(
                go.Violin(
                    y=arr,
                    name=name,
                    line_color=color,
                    opacity=0.7,
                    box_visible=True,
                    meanline_visible=True,
                    spanmode="hard",
                    points=False,
                )
            )
    fig.update_layout(
        height=height,
        width=canvas_width,
        autosize=False,
        margin=dict(l=60, r=10, t=45, b=40),
        template="plotly_white",
        font=dict(family=font_family or CHART_FONT_FAMILY, size=base_font_size),
        title=f"{metric_label} distribution",
        yaxis=dict(title=metric_label),
        showlegend=False,
    )
    return fig


def make_density_scatter_figure(
    df: pd.DataFrame,
    *,
    x_col: str,
    y_col: str,
    x_label: str,
    y_label: str,
    canvas_width: int,
    base_font_size: int,
    font_family: str,
    height: int = 420,
) -> go.Figure:
    """2D density of two per-fixation measures — the oculomotor scatter."""
    if df is None or df.empty or not {x_col, y_col} <= set(df.columns):
        return _no_data_figure(
            f"{y_label} vs {x_label}",
            font_family=font_family,
            base_font_size=base_font_size,
            height=height,
        )
    x = pd.to_numeric(df[x_col], errors="coerce").to_numpy()
    y = pd.to_numeric(df[y_col], errors="coerce").to_numpy()
    ok = ~(np.isnan(x) | np.isnan(y))
    x, y = x[ok], y[ok]
    fig = go.Figure(
        go.Histogram2d(
            x=x,
            y=y,
            colorscale=DEFAULT_HEATMAP_COLORSCALE,
            nbinsx=40,
            nbinsy=40,
            colorbar=dict(title="Fixations"),
            hovertemplate=f"{x_label}: %{{x}}<br>{y_label}: %{{y}}<br>count: %{{z}}<extra></extra>",
        )
    )
    fig.update_layout(
        height=height,
        width=canvas_width,
        autosize=False,
        margin=dict(l=60, r=10, t=45, b=50),
        template="plotly_white",
        font=dict(family=font_family or CHART_FONT_FAMILY, size=base_font_size),
        title=f"{y_label} vs {x_label} (n = {x.size})",
        xaxis=dict(title=x_label),
        yaxis=dict(title=y_label),
    )
    return fig


def make_progression_figure(
    df: pd.DataFrame,
    *,
    canvas_width: int,
    base_font_size: int,
    font_family: str,
    height: int = 380,
) -> go.Figure:
    """Progressive vs regressive saccade counts per trial + regression share."""
    from plotly.subplots import make_subplots

    if df is None or df.empty:
        return _no_data_figure(
            "Progressive vs regressive saccades",
            font_family=font_family,
            base_font_size=base_font_size,
            height=height,
        )
    df = df.copy()
    labels = [str(t) for t in df["trial_id"].to_numpy()]
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(
        go.Bar(
            x=labels,
            y=df["progressive"].to_numpy(),
            name="Progressive",
            marker_color=COMPARISON_PALETTE[0],
        ),
        secondary_y=False,
    )
    fig.add_trace(
        go.Bar(
            x=labels,
            y=df["regressive"].to_numpy(),
            name="Regressive",
            marker_color=COMPARISON_PALETTE[1],
        ),
        secondary_y=False,
    )
    if "regression_share" in df.columns:
        fig.add_trace(
            go.Scatter(
                x=labels,
                y=df["regression_share"].to_numpy(),
                name="Regression share",
                mode="lines+markers",
                line=dict(color="#555", width=2),
                marker=dict(size=5),
            ),
            secondary_y=True,
        )
    fig.update_layout(
        height=height,
        width=canvas_width,
        autosize=False,
        margin=dict(l=55, r=55, t=45, b=80),
        template="plotly_white",
        font=dict(family=font_family or CHART_FONT_FAMILY, size=base_font_size),
        title="Progressive vs regressive saccades per trial",
        barmode="stack",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    fig.update_xaxes(title_text="Trial", tickangle=-40)
    fig.update_yaxes(title_text="Saccade count", secondary_y=False)
    fig.update_yaxes(
        title_text="Regression share", tickformat=".0%", secondary_y=True, range=[0, 1]
    )
    return fig


def make_paired_bars_figure(
    df: pd.DataFrame,
    *,
    canvas_width: int,
    base_font_size: int,
    font_family: str,
    height: int = 380,
    aggregate: str = "mean",
) -> go.Figure:
    """Side-by-side group bars per measure, no error bars.

    ``df`` is ``[measure, group, value, …]`` (see
    ``aggregation.paired_group_summary``); ``aggregate`` names what ``value``
    is, for the title. One subplot per measure so differing units keep their
    own scale.
    """
    from plotly.subplots import make_subplots

    if df is None or df.empty:
        return _no_data_figure(
            f"Group {aggregate}s",
            font_family=font_family,
            base_font_size=base_font_size,
            height=height,
        )
    measures = list(dict.fromkeys(df["measure"]))
    groups = list(dict.fromkeys(df["group"]))
    fig = make_subplots(
        rows=1, cols=len(measures), subplot_titles=measures, horizontal_spacing=0.08
    )
    for gi, group in enumerate(groups):
        color = COMPARISON_PALETTE[gi % len(COMPARISON_PALETTE)]
        for mi, measure in enumerate(measures, start=1):
            sub = df[(df["measure"] == measure) & (df["group"] == group)]
            if sub.empty:
                continue
            row = sub.iloc[0]
            fig.add_trace(
                go.Bar(
                    x=[group],
                    y=[row["value"]],
                    name=group,
                    marker_color=color,
                    legendgroup=group,
                    showlegend=(mi == 1),
                    hovertemplate=f"{group}<br>{measure}: %{{y:.2f}}<extra></extra>",
                ),
                row=1,
                col=mi,
            )
    fig.update_layout(
        height=height,
        width=canvas_width,
        autosize=False,
        margin=dict(l=55, r=10, t=55, b=40),
        template="plotly_white",
        font=dict(family=font_family or CHART_FONT_FAMILY, size=base_font_size),
        title=f"Group {aggregate}s per measure",
        legend=dict(orientation="h", yanchor="bottom", y=1.04, xanchor="right", x=1),
        barmode="group",
    )
    return fig


def make_landing_curve_figure(
    values: np.ndarray,
    *,
    canvas_width: int,
    base_font_size: int,
    font_family: str,
    as_fraction: bool = True,
    height: int = 360,
) -> go.Figure:
    """Preferred-viewing-location curve — landing-position histogram.

    ``values`` come from ``aggregation.landing_positions``: fractions of the
    experiment's word box, unclipped, so a landing assigned from beside
    the box shows as a bar outside 0–1 instead of a spike on the edge.
    """
    arr = np.asarray(values, dtype="float64")
    arr = arr[~np.isnan(arr)]
    if arr.size == 0:
        return _no_data_figure(
            "Landing position within words",
            font_family=font_family,
            base_font_size=base_font_size,
            height=height,
        )
    nbins = 20 if as_fraction else 30
    fig = go.Figure(
        go.Histogram(
            x=arr,
            nbinsx=nbins,
            marker_color=COMPARISON_PALETTE[0],
            marker_line=dict(color="white", width=0.4),
            hovertemplate="landing %{x}<br>count: %{y}<extra></extra>",
        )
    )
    x_title = (
        "Landing position within the word's interest area (0 = start, 1 = end)"
        if as_fraction
        else "Landing distance from word start (px)"
    )
    fig.update_layout(
        height=height,
        width=canvas_width,
        autosize=False,
        margin=dict(l=55, r=10, t=45, b=50),
        template="plotly_white",
        font=dict(family=font_family or CHART_FONT_FAMILY, size=base_font_size),
        title=f"Landing-position curve (n = {arr.size})",
        xaxis=dict(title=x_title),
        yaxis=dict(title="Count"),
    )
    return fig


def make_difference_profile_figure(
    df: pd.DataFrame,
    *,
    measure_label: str,
    label_a: str = "Group A",
    label_b: str = "Group B",
    canvas_width: int,
    base_font_size: int,
    font_family: str,
    colors: Sequence[str] | None = None,
    height: int = 380,
) -> go.Figure:
    """Per-word A−B difference profile, diverging color + zero line."""
    if df is None or df.empty or "diff" not in df.columns:
        return _no_data_figure(
            f"{measure_label} difference by word",
            font_family=font_family,
            base_font_size=base_font_size,
            height=height,
        )
    df = df.sort_values("word_id")
    xs = df["word_id"].to_numpy()
    diffs = pd.to_numeric(df["diff"], errors="coerce").to_numpy()
    vmax = np.nanmax(np.abs(diffs)) if np.isfinite(diffs).any() else 1.0
    vmax = vmax if vmax > 0 else 1.0
    difference_colors = tuple(colors or (COMPARISON_PALETTE[1], COMPARISON_PALETTE[0]))
    colorscale = [
        [0.0, difference_colors[1 % len(difference_colors)]],
        [0.5, "#f7f7f7"],
        [1.0, difference_colors[0]],
    ]
    fig = go.Figure(
        go.Bar(
            x=xs,
            y=diffs,
            marker=dict(
                color=diffs,
                colorscale=colorscale,
                cmin=-vmax,
                cmax=vmax,
                colorbar=dict(title=f"{label_a} − {label_b}"),
            ),
            customdata=df["word_text"].to_numpy() if "word_text" in df else None,
            hovertemplate=(
                "word %{x}"
                + ("  %{customdata}" if "word_text" in df else "")
                + f"<br>Δ {measure_label}: %{{y:.3~g}}<extra></extra>"
            ),
        )
    )
    fig.add_hline(y=0, line=dict(color="#333", width=1))
    fig.update_layout(
        height=height,
        width=canvas_width,
        autosize=False,
        margin=dict(l=60, r=10, t=50, b=45),
        template="plotly_white",
        font=dict(family=font_family or CHART_FONT_FAMILY, size=base_font_size),
        title=f"{measure_label}: {label_a} − {label_b} by word",
        xaxis=dict(title="Word (reading order)"),
        yaxis=dict(title=f"Δ {measure_label}"),
    )
    return fig
