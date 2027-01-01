"""The Scanpath View's Comparisons and Line assignment subtabs.

**Comparisons** draws the readings that share a field with the selected one
(the same text, the same participant, a condition) as a grid of panels or one
overlay, with their chip rows, and, behind the experimental flag, scores them
against the selected reading (NLD) with convergence curves. **Line
assignment** draws the vertical drift-correction algorithms side by side on the
selected reading. Both draw each panel through the main figure's true-scale
chart, with the rail's settings made comparable.

`tabs.render_single_trial_tab` opens them. A deep link's ``match=`` opens
Comparisons on a Match field (`match_from_link`), and the 🔗 Share link writes
the one chosen (`match_link_value`).
"""

from __future__ import annotations

import functools
import itertools
import re
from collections.abc import Callable, Collection, Hashable, Iterable
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Any, NamedTuple, TypeVar

import numpy as np
import pandas as pd
import streamlit as st

from scanpath_studio.analysis import alignment
from scanpath_studio.analysis.similarity import (
    METRICS,
    compute_similarity_table,
    has_recorded_onsets,
    nld_by_fixation_index,
    nld_by_time,
)
from scanpath_studio.dataio.column_names import (
    ROLE_LABELS,
    ColumnNames,
    active_all,
    active_figure_labels,
)
from scanpath_studio.dataio.data import (
    FrameKey,
    frame_cache,
    frame_fingerprint,
    text_column,
    user_columns,
    vouch_for_frames,
)
from scanpath_studio.dataio.multipart import SCREEN_ID, extract_part
from scanpath_studio.dataio.readings import trial_id_shown
from scanpath_studio.figures import chart_axes, overlay
from scanpath_studio.figures.figure_style import (
    CHART_FONT_FAMILY,
    DEFAULT_LINE_SPACING,
    PLOTLY_CONFIG,
    UNIFORM_COLOR_FIELD,
)
from scanpath_studio.figures.plots import (
    make_metric_convergence_figure,
    make_readings_overlay_figure,
    overlay_reading_color,
    replay_page_box,
)
from scanpath_studio.figures.rail_settings import build_figure_settings
from scanpath_studio.figures.settings_kinds import MATCH_COLUMN_BOUNDS
from scanpath_studio.shared import progress
from scanpath_studio.shared.constants import plural, similarity_enabled
from scanpath_studio.shared.icons import md_literal
from scanpath_studio.shared.session_keys import (
    MATCH_LINK_STATE_KEY,
    MATCH_SHARE_STATE_KEY,
    MULTI_N_COLS,
    MULTI_SHOW_SELECTED,
    MULTI_VIEW,
    MULTI_VIEW_GRID,
    MULTI_VIEW_OVERLAY,
    PARAM_MATCH,
)
from scanpath_studio.ui import loading
from scanpath_studio.ui.fields import panel_field, row_label, switch
from scanpath_studio.ui.tabs import (
    ChipReading,
    figure_alt,
    match_gaze_samples,
    panel_figure,
    render_matches_chip_table,
    render_true_scale_chart,
)
from scanpath_studio.ui.widget_model import ModelMenu, dataset_owner, edit_model

if TYPE_CHECKING:
    import plotly.graph_objects as go
    from pandas.io.formats.style import Styler
    from streamlit.delta_generator import DeltaGenerator

    from scanpath_studio.analysis.similarity import ScanpathMetric


def _best_model_indices(table: pd.DataFrame) -> dict[str, Any]:
    """Row index of the best-scoring model per *real* metric column.

    Min when the metric is lower-is-better, max otherwise. Placeholder metrics
    (``fn is None``) and all-NaN columns are skipped, so they get no entry.
    """
    best_index: dict[str, object] = {}
    for metric in METRICS:
        if metric.fn is None or metric.label not in table.columns:
            continue
        col = pd.to_numeric(table[metric.label], errors="coerce")
        if col.notna().any():
            best_index[metric.label] = (
                col.idxmin() if metric.lower_is_better else col.idxmax()
            )
    return best_index


def _metric_arrow(metric: ScanpathMetric) -> str:
    """Direction arrow for a metric header: ↓ when lower is more similar, ↑ when
    higher is."""
    return "↓" if metric.lower_is_better else "↑"


def _style_similarity_table(table: pd.DataFrame) -> Styler:
    """Format the similarity table and highlight the best model per metric.

    Each metric header gets a direction arrow (↓ lower-is-better / ↑
    higher-is-better) so it's clear which way means *more similar*. Placeholder
    metrics (all-NaN columns) render as "—"; for each real metric the
    best-scoring model's cell is tinted green.
    """
    # Header relabelling: "NLD" -> "NLD ↓", etc. Keep the original-label
    # best-index, then translate its keys to the arrowed headers for highlighting.
    header_map = {
        m.label: f"{m.label} {_metric_arrow(m)}"
        for m in METRICS
        if m.label in table.columns
    }
    best_index = _best_model_indices(table)
    best_by_header = {
        header_map[label]: idx
        for label, idx in best_index.items()
        if label in header_map
    }

    display = table.copy()
    for label in header_map:
        display[label] = display[label].map(
            lambda v: f"{v:.3f}" if pd.notna(v) else "—"
        )
    display = display.rename(columns=header_map)

    def _highlight(row: pd.Series) -> list[str]:
        styles = []
        for col in display.columns:
            style = ""
            if col in best_by_header and row.name == best_by_header[col]:
                style = "background-color: #d4edda; font-weight: 600;"
            styles.append(style)
        return styles

    return display.style.apply(_highlight, axis=1)


class PanelScreen(NamedTuple):
    """The screen and text a comparison panel is drawn with: the main figure's."""

    canvas_width: int
    canvas_height: int
    base_font_size: int
    font_family: str
    line_spacing: float = DEFAULT_LINE_SPACING
    scale_text_to_boxes: bool = True


def _comparison_base_settings(
    viz_settings: dict[str, Any], screen: PanelScreen
) -> dict[str, Any]:
    """The rail's figure settings for a grid panel, without raw gaze."""
    base_settings = build_figure_settings(viz_settings, effective_show_raw_gaze=False)
    base_settings["raw_gaze"] = None
    base_settings["line_spacing"] = screen.line_spacing
    base_settings["scale_text_to_boxes"] = screen.scale_text_to_boxes
    return base_settings


def _render_alignment_citations() -> None:
    with st.expander("Algorithm citations", expanded=False):
        st.markdown(
            "Primary source: Carr et al. (2021), *Behavior Research Methods*, "
            "[doi:10.3758/s13428-021-01554-0](https://doi.org/10.3758/s13428-021-01554-0)."
        )
        for method in alignment.ALGORITHMS:
            st.markdown(
                f"- **{alignment.method_label(method)}** — "
                f"{alignment.METHOD_CITATIONS[method]}"
            )


def _render_alignment_sensitivity(
    trial_fixations: pd.DataFrame, trial_words: pd.DataFrame
) -> None:
    """How far each algorithm moves this trial's fixations, as a table."""
    _, sensitivity_report = alignment.correction_sensitivity(
        trial_fixations, trial_words
    )
    st.markdown("**Vertical shifts for three methods**")
    st.dataframe(
        sensitivity_report.assign(
            algorithm=sensitivity_report["algorithm"].map(alignment.method_label)
        ),
        hide_index=True,
        width="stretch",
        column_config={
            "algorithm": st.column_config.TextColumn("Algorithm"),
            "average_y_correction": st.column_config.NumberColumn(
                "Mean vertical correction", format="%.1f px"
            ),
            "max_y_correction": st.column_config.NumberColumn(
                "Largest vertical correction", format="%.1f px"
            ),
        },
    )
    st.caption(
        "Shifts show how far fixations moved in pixels. Check large shifts against "
        "the original below."
    )


@dataclass(frozen=True, eq=False)
class _AlignmentPanels:
    """What every Line assignment panel is drawn from."""

    words: pd.DataFrame
    fixations: pd.DataFrame
    screen: PanelScreen
    #: The rail's settings, pinned to a clean spatial view coloured by line.
    settings: dict[str, Any]
    #: Each fixation's line as loaded, which a panel counts its moves against.
    baseline: pd.Series
    show_connectors: bool

    def figure(
        self, fix: pd.DataFrame, *, connectors: pd.Series | None = None
    ) -> go.Figure:
        kwargs = dict(self.settings)
        if connectors is not None:
            kwargs["show_connectors"] = True
            kwargs["connector_y"] = tuple(pd.to_numeric(connectors, errors="coerce"))
        return panel_figure(
            self.words,
            fix,
            {
                "canvas_width": int(self.screen.canvas_width),
                "canvas_height": int(self.screen.canvas_height),
                "base_font_size": int(self.screen.base_font_size),
                "font_family": self.screen.font_family,
                "x_field": "x",
                "y_field": "y",
                "column_labels": active_figure_labels(
                    st.session_state, words=self.words.columns, fixations=fix.columns
                ),
                **kwargs,
            },
        )

    def cell_height(self, n_cols: int) -> int:
        """A uniform cell height, so panels line up (as Comparisons' do)."""
        probe = self.figure(self.fixations)
        fig_w = float(probe.layout.width or 900)
        fig_h = float(probe.layout.height or 600)
        aspect = fig_h / fig_w if fig_w else 0.5
        assumed_col_px = max(200, int(780 / max(1, n_cols)))
        return max(150, int(assumed_col_px * aspect) + 16)


_SHIFT_RING_THRESHOLD_PX = 0.5


def _moved_fixations_trace(
    corrected: pd.DataFrame, moved_mask: pd.Series
) -> go.Scatter:
    """Open red rings on the fixations a correction moved."""
    import plotly.graph_objects as go

    return go.Scatter(
        x=corrected.loc[moved_mask, "x"],
        y=corrected.loc[moved_mask, "y"],
        mode="markers",
        marker=dict(
            symbol="circle-open",
            size=16,
            color="#d62728",
            line=dict(width=2, color="#d62728"),
        ),
        name=f"Shift |Δy| > {_SHIFT_RING_THRESHOLD_PX:g} px",
        customdata=corrected.loc[moved_mask, "y_correction"].to_numpy(),
        hovertemplate="Vertical shift Δy %{customdata:+.1f} px<extra></extra>",
    )


def _alignment_panel_figure(
    panels: _AlignmentPanels, label: str, method: str | None
) -> go.Figure:
    """One panel's caption, drawn here, and its figure: the original
    scanpath when ``method`` is None, else that algorithm's correction."""
    trial_fixations = panels.fixations
    if method is None:
        st.caption(f"**{label}** · {plural(len(trial_fixations), 'fixation')}")
        return panels.figure(trial_fixations)
    corrected, line = alignment.correct(trial_fixations, panels.words, method=method)
    n_lines_used = int(line.dropna().nunique())
    disagreements = (
        (line.fillna(-1) != panels.baseline.fillna(-1)).sum()
        if len(panels.baseline) == len(line)
        else 0
    )
    st.caption(
        f"**{label}** · {plural(n_lines_used, 'line')} · "
        f"{plural(int(disagreements), 'disagreement')} with nearest line · "
        f"mean |Δy| {corrected['y_correction'].abs().mean():.1f} px"
    )
    fig = panels.figure(
        corrected,
        connectors=trial_fixations["y"] if panels.show_connectors else None,
    )
    moved_mask = corrected["y_correction"].abs().gt(_SHIFT_RING_THRESHOLD_PX)
    if moved_mask.any():
        fig.add_trace(_moved_fixations_trace(corrected, moved_mask))
    return fig


def _alignment_grid_shown() -> bool:
    """Only build the full set of figures on request."""
    show = panel_field(
        st,
        "toggle",
        "Show comparison grid",
        key="align_grid_show",
        help="Each method adds a panel. Turn off the grid for faster browsing.",
    )
    st.caption(
        f"Compare {len(alignment.ALGORITHMS)} line assignment methods, including the "
        "ten in [Carr et al. (2021)](https://doi.org/10.3758/s13428-021-01554-0). "
        "Colors mark lines. Apply a method under **Fixations → Drift correction**."
    )
    return bool(show)


def render_alignment_comparison_tab(
    trial_words: pd.DataFrame,
    trial_fixations: pd.DataFrame,
    *,
    screen: PanelScreen,
    viz_settings: dict[str, Any],
) -> None:
    """Side-by-side grid comparing the vertical drift-correction algorithms.

    One panel per algorithm (plus the uncorrected original), each snapping
    fixations to their assigned text line and colouring by line, so a researcher
    can see how the different methods assign fixations for this
    trial. The in-place version (a single algorithm applied on the main plot)
    lives in the Fixations popover; this subtab is the all-at-once comparison.
    """
    from scanpath_studio.analysis.measures import assign_fixation_lines

    if trial_fixations.empty or trial_words.empty:
        st.info(
            "Choose a trial with fixations and word boxes to compare line assignments."
        )
        _render_alignment_citations()
        return
    coordinates = trial_fixations.reindex(columns=["x", "y"]).to_numpy(
        dtype=float, na_value=np.nan
    )
    if not np.isfinite(coordinates).all(axis=1).any():
        st.info(
            "Line assignment needs at least one fixation with both X and Y coordinates."
        )
        _render_alignment_citations()
        return
    show_grid = _alignment_grid_shown()
    _render_alignment_citations()
    if not show_grid:
        return

    # The text lines we snap to (shared with the per-algorithm panels). Fewer than
    # two lines → nothing to correct, so just show the original.
    line_centers = alignment.line_centers(trial_words)
    single_line = len(line_centers) < 2
    if single_line:
        st.info(
            "Line assignment needs at least two text lines. Only the original scanpath "
            "is shown."
        )

    # Two `label | field` rows rather than two side-by-side stacks: the
    # rows below the grid toggle read as one form with it.
    n_cols = panel_field(
        st,
        "slider",
        "Panels per row",
        min_value=2,
        max_value=3,
        key="align_grid_ncols",
        disabled=single_line,
    )
    show_connectors = panel_field(
        st,
        "checkbox",
        "Show drift connectors",
        key="align_grid_connectors",
        disabled=single_line,
        help="Draw a faint line from each fixation's original position to its "
        "corrected (snapped) position in every panel.",
    )

    # Clean, comparable spatial view: pin axes to x/y, drop the heatmap / raw gaze
    # / labels / order numbers (illegible at grid scale), colour by line.
    panels = _AlignmentPanels(
        trial_words,
        trial_fixations,
        screen,
        {
            **_comparison_base_settings(viz_settings, screen),
            "show_heatmap": False,
            "show_raw_gaze": False,
            "show_text": False,
            "show_fixation_index": False,
            "fixation_flags": None,
            "color_by_line": True,
        },
        # The lines "color by line" shows (the nearest, or the study's own for
        # a fixation it moved), to count how many each algorithm changes.
        assign_fixation_lines(trial_fixations, trial_words),
        bool(show_connectors),
    )
    # Build the panel list: original first, then the methods (skipped when
    # there is only a single line, where they would all be no-ops).
    shown: list[tuple[str, str | None]] = [("Original (uncorrected)", None)]
    if single_line:
        n_cols = 1
    else:
        _render_alignment_sensitivity(trial_fixations, trial_words)
        shown += [(alignment.method_label(a), a) for a in alignment.ALGORITHMS]
    cell_h = panels.cell_height(n_cols)
    for start in range(0, len(shown), n_cols):
        grid_cols = st.columns(n_cols)
        for cell, (label, method) in zip(grid_cols, shown[start : start + n_cols]):
            with cell:
                render_true_scale_chart(
                    _alignment_panel_figure(panels, label, method),
                    key=f"align_{label.replace(' ', '_').replace('(', '').replace(')', '')}",
                    max_height=cell_h,
                )


# Per-fixation continuous quantities cannot select whole comparison trials.
_GEN_COL_EXCLUDE = {
    "x",
    "y",
    "duration_ms",
    "timestamp_ms",
    "saccade_amplitude",
    "order_in_trial",
    "first_fix_x",
    "first_fix_y",
    "noise_flag",
    # Per-fixation identifiers — grouping by these would make one "generation"
    # per fixation / word, not per scanpath, so they're never generation columns.
    "word_id",
    "fixation_id",
}
#: The grid draws one page of matches at a time, and every match is a
#: figure, so a page (and the selected trial's own panel, when it is shown)
#: is also the most figures the subtab builds in one run — the hard bound,
#: whatever the match count. 12 matches alone fill whole rows at 1–4 columns.
#: The pager reaches the rest.
_GEN_PAGE_SIZE = 12
#: The pager above the grid and the one below it; either moves both.
_GEN_PAGE_KEY = "multi_gen_page"
#: The match set the page number belongs to — another trial or field starts
#: again at page 1.
_GEN_PAGE_FOR_KEY = "_multi_gen_page_for"
# Score at most this many matches (bounds the NLD cost for a high-cardinality
# column like participant_id on a big corpus); the rest follow the ranked ones,
# unranked. Dead while similarity is gated off — nothing is scored.
_GEN_MAX_SCORE = 60


def _selects_whole_trials(fixations: pd.DataFrame, column: str) -> bool:
    """Whether ``column`` varies across readings but never within one."""
    try:
        if fixations[column].nunique(dropna=True) < 2:
            return False
        # A comparison field selects whole trials. Per-fixation fields such
        # as saccade type are invalid even when they are not in
        # `_GEN_COL_EXCLUDE`.
        if {"participant_id", "trial_id"} <= set(fixations.columns):
            within_trial = fixations.groupby(
                ["participant_id", "trial_id"], dropna=False
            )[column].nunique(dropna=True)
            if not within_trial.empty and within_trial.max() > 1:
                return False
    except TypeError:
        # A column holding unhashable values (e.g. a list / JSON column like
        # MultiplEYE's `comprehension_questions`) can't group scanpaths.
        return False
    return True


def _generation_column_options(fixations: pd.DataFrame) -> list[Any]:
    """Trial-level columns that can select a comparison set."""
    if fixations is None or fixations.empty:
        return []
    hints = (
        "generation",
        "model",
        "source",
        "system",
        "variant",
        "condition",
        "method",
        "decoding",
        "run",
        "sample",
    )
    cols = [
        c
        for c in user_columns(fixations)
        if c not in _GEN_COL_EXCLUDE and _selects_whole_trials(fixations, c)
    ]

    def _rank(col: str) -> tuple[Any, ...]:
        low = col.lower()
        if any(h in low for h in hints):
            return (0, col)
        if col in ("participant_id", "trial_id"):
            return (1, col)
        return (2, col)

    return sorted(cols, key=_rank)


@st.cache_data(show_spinner=False, max_entries=8)
def _c_generation_column_options(
    _fixations: pd.DataFrame,
    fixations_key: FrameKey,  # noqa: ARG001 — the cache key; the frame passes unhashed
) -> list[Any]:
    """`_generation_column_options`, once per pool: it groups the whole pool
    by reading for every field, so a rerun must not repeat it."""
    return _generation_column_options(_fixations)


#: The two Match choices that come before the dataset's fields.
_MATCH_SAME_TEXT = "@same_text"
_MATCH_SAME_PARTICIPANT = "@same_participant"
_MATCH_LABELS = {
    _MATCH_SAME_TEXT: "Same text — other participants",
    _MATCH_SAME_PARTICIPANT: "Same participant — other texts",
}
#: How a link (``?match=``) spells the two choices above.
_MATCH_LINK_SPELLINGS = {
    _MATCH_SAME_TEXT: "same_text",
    _MATCH_SAME_PARTICIPANT: "same_participant",
}
#: Ids and orderings the two choices above cover, or that select one trial:
#: never offered as a condition field of their own.
_MATCH_NOT_A_CONDITION = frozenset(
    {*ROLE_LABELS, "unique_paragraph_id", "TRIAL_INDEX", "trial_index"}
)


def _match_text_column(fixations: pd.DataFrame) -> str | None:
    """The column a trial's text is read from, for *Same text*: none on a
    dataset whose text ids are only its trial ids (`data.text_column`)."""
    return text_column(fixations)


def _match_options(fixations: pd.DataFrame, names: ColumnNames) -> list[str]:
    """The Comparisons subtab's *Match* choices: *Same text — other
    participants*, *Same participant — other texts*, then one entry per
    condition field under the dataset's own name, none twice."""
    options: list[str] = []
    if _match_text_column(fixations) and "participant_id" in fixations.columns:
        options += [_MATCH_SAME_TEXT, _MATCH_SAME_PARTICIPANT]
    seen: set[str] = set()
    text_col = _match_text_column(fixations)
    for column in _c_generation_column_options(fixations, frame_fingerprint(fixations)):
        if column in _MATCH_NOT_A_CONDITION or column == text_col:
            continue
        label = names.field_label(column)
        if label in seen:
            continue
        seen.add(label)
        options.append(column)
    return options


def match_from_link(value: str, options: list[str], names: ColumnNames) -> str | None:
    """The *Match* option a link's ``match=`` value names, or ``None``.

    Tried in order: an option exactly (a column's canonical name, or
    ``@same_text`` / ``@same_participant``), a column by the dataset's own name,
    then ``same_text`` / ``same_participant``.
    """
    value = str(value)
    if value in options:
        return value
    for option in options:
        if option not in _MATCH_LINK_SPELLINGS and names.display(option) == value:
            return option
    for option, spelled in _MATCH_LINK_SPELLINGS.items():
        if spelled == value and option in options:
            return option
    return None


def match_link_value(choice: str, options: list[str], names: ColumnNames) -> str:
    """How a link spells the *Match* ``choice``, one of ``options``.

    A column by the dataset's own name and the two choices before them as
    ``same_text`` / ``same_participant``, unless :func:`match_from_link` would
    read that spelling as another option; then the option itself.
    """
    spelled = _MATCH_LINK_SPELLINGS.get(choice) or names.display(choice)
    return spelled if match_from_link(spelled, options, names) == choice else choice


def _check_match_link(options: list[str], names: ColumnNames) -> None:
    """Apply a link's ``match=`` the first time the options are known, and keep
    saying so while it named none of them."""
    link = st.session_state.get(MATCH_LINK_STATE_KEY)
    if not link:
        return
    if not link.get("done"):
        link["done"] = True
        choice = match_from_link(link["value"], options, names)
        if choice is None:
            link["rejected"] = True
        else:
            st.session_state["multi_gen_col"] = choice
    if link.get("rejected"):
        from scanpath_studio.ui.url_state import warn_invalid_link_param

        warn_invalid_link_param(PARAM_MATCH, link["value"])


def _resolve_match(choice: str, fixations: pd.DataFrame) -> tuple[str, str | None]:
    """``(column to match, column that must differ)`` for a *Match* choice."""
    text_col = _match_text_column(fixations)
    if choice == _MATCH_SAME_TEXT and text_col:
        return text_col, "participant_id"
    if choice == _MATCH_SAME_PARTICIPANT and text_col:
        return "participant_id", text_col
    return choice, None


_Scores = TypeVar("_Scores")


def _scores(
    compute: Callable[
        [
            pd.DataFrame,
            pd.DataFrame,
            dict[Hashable, pd.DataFrame],
            tuple[FrameKey, FrameKey],
            tuple[tuple[Hashable, FrameKey], ...],
        ],
        _Scores,
    ],
    trial_fixations: pd.DataFrame,
    trial_words: pd.DataFrame,
    gens: dict[Hashable, pd.DataFrame],
    *,
    card: tuple[str, str],
) -> _Scores:
    """``compute``'s scores of each match against the selected reading, cached
    on every frame's fingerprint, under a card (its key and title) that shows
    only while they are being worked out."""
    key, title = card
    with loading.card(st.empty(), key=key, title=title, reveal_on_work=True):
        return compute(
            trial_fixations,
            trial_words,
            gens,
            (frame_fingerprint(trial_fixations), frame_fingerprint(trial_words)),
            tuple((name, frame_fingerprint(gen)) for name, gen in gens.items()),
        )


@st.cache_data(show_spinner=False, max_entries=8)
def _c_similarity_table(
    _trial_fixations: pd.DataFrame,
    _trial_words: pd.DataFrame,
    _gens: dict[Hashable, pd.DataFrame],
    fingerprints: tuple[FrameKey, FrameKey],  # noqa: ARG001 — the cache key
    gen_keys: tuple[tuple[Hashable, FrameKey], ...],  # noqa: ARG001 — the cache key
) -> pd.DataFrame:
    """`compute_similarity_table`, cached on ``fingerprints`` and ``gen_keys``."""
    progress.report()  # a miss is work: the scoring card may show
    return compute_similarity_table(_trial_fixations, _gens, _trial_words)


@st.cache_data(show_spinner=False, max_entries=8)
def _c_convergence(
    _trial_fixations: pd.DataFrame,
    _trial_words: pd.DataFrame,
    _gens: dict[Hashable, pd.DataFrame],
    fingerprints: tuple[FrameKey, FrameKey],  # noqa: ARG001 — the cache key
    gen_keys: tuple[tuple[Hashable, FrameKey], ...],  # noqa: ARG001 — the cache key
) -> tuple[
    dict[Hashable, tuple[list[int], list[float]]],
    dict[Hashable, tuple[list[float], list[float]]],
]:
    """Each match's cumulative NLD against the selected reading, by fixation
    index and by time, cached on ``fingerprints`` and ``gen_keys``."""
    progress.report()  # a miss is work: the scoring card may show
    return (
        {
            name: nld_by_fixation_index(_trial_fixations, gen, _trial_words)
            for name, gen in _gens.items()
        },
        {
            name: nld_by_time(_trial_fixations, gen, _trial_words)
            for name, gen in _gens.items()
        },
    )


def _collect_generations(
    fixations_pool: pd.DataFrame,
    trial_fixations: pd.DataFrame,
    gen_col: str,
    selected: tuple[Hashable, Hashable],
    *,
    differ_col: str | None = None,
) -> dict[tuple[Any, ...], pd.DataFrame]:
    """Trials matching the selected trial's ``gen_col`` value.

    The comparison column is a selector, not a grouping dimension: choosing
    ``participant_id`` shows that reader's other trials, while choosing
    ``text_id`` shows other readings of the same text. Each returned item is one
    trial and the selected trial itself is always excluded. ``differ_col``
    also drops every trial that shares the selected trial's value there —
    *Same text — other participants* drops the participant's own rereading.

    Keyed by the ``(participant_id, trial_id)`` pair, never by a label:
    ids may contain the separator a label joins them with, so ``(p1, "t1 ·
    t2")`` and ``("p1 · t1", t2)`` would read alike and one would replace the
    other. Labels are made where they are shown (:func:`_reading_labels`).

    Every match, in :func:`_reading_order` — the grid pages through them,
    so nothing here is cut.
    """
    if (
        gen_col not in fixations_pool.columns
        or gen_col not in trial_fixations.columns
        or fixations_pool.empty
        or trial_fixations.empty
    ):
        return {}
    pool = fixations_pool
    if SCREEN_ID in trial_fixations.columns and not trial_fixations.empty:
        if SCREEN_ID not in pool.columns:
            return {}
        active_screen = str(trial_fixations[SCREEN_ID].iloc[0])
        pool = pool[pool[SCREEN_ID].astype(str) == active_screen]
    selected_values = trial_fixations[gen_col].dropna().unique()
    if len(selected_values) != 1:
        return {}
    pool = pool[pool[gen_col] == selected_values[0]]
    if differ_col is not None and differ_col in trial_fixations.columns:
        own = trial_fixations[differ_col].dropna().unique()
        if differ_col in pool.columns and len(own):
            pool = pool[~pool[differ_col].isin(own)]
    if {"participant_id", "trial_id"} <= set(pool.columns):
        selected_participant, selected_trial = selected
        pool = pool[
            ~(
                (pool["participant_id"] == selected_participant)
                & (pool["trial_id"] == selected_trial)
            )
        ]
    candidates: dict[tuple[Any, ...], pd.DataFrame] = {}
    for reading, group in pool.groupby(
        ["participant_id", "trial_id"], dropna=False, sort=False
    ):
        if group.empty:
            continue
        candidates[reading] = group
    return dict(sorted(candidates.items(), key=lambda item: _reading_order(item[0])))


_VIEW_GRID = MULTI_VIEW_GRID
_VIEW_OVERLAY = MULTI_VIEW_OVERLAY
#: The Comparisons subtab's *View* choices, the default first.
_COMPARISON_VIEWS = (_VIEW_GRID, _VIEW_OVERLAY)


def _overlay_refusal(
    axes: tuple[str, str],
    trial_fixations: pd.DataFrame,
    frames: list[pd.DataFrame],
    text_col: str | None,
) -> str | None:
    """Why the Comparisons overlay cannot draw the selected trial with
    ``frames``, else ``None``. On screen axes every reading is drawn over the
    selected trial's word boxes, so each must read its text; a reading chart
    has no boxes. On the session clock readings recorded apart would each take
    a sliver of one long axis."""
    if "timestamp_ms" in axes:
        return (
            "An overlay on the session clock puts readings recorded at different "
            f"times far apart on one axis. Choose {chart_axes.ELAPSED_LABEL} to overlay them."
        )
    if axes == ("x", "y") and not _all_read_the_selected_text(
        trial_fixations, frames, text_col
    ):
        remedy = (
            "match on the text"
            if text_col is not None
            else "map a Text ID to match on the text"
        )
        return (
            "An overlay on the screen draws every reading over the selected "
            f"trial's word boxes, so it needs readings of the same text. Showing "
            f"the grid: {remedy}, or choose chart axes such as Fixation "
            "order by Word ID."
        )
    return None


def _render_comparison_overlay(
    page: _MatchPage,
    *,
    axes: tuple[str, str],
    options: dict[str, Any],
    text_col: str | None,
) -> None:
    """The Comparisons overlay: the selected trial and the page's matches on
    one figure, each in its own colour (`overlay_reading_color`, the colours
    the chip table names its rows in) and named in the legend as its panel
    would be. A reading that cannot be placed on ``axes`` keeps its colour and
    is said to be missing."""
    trial_fixations = page.selected.fixations
    captions = page.captions
    matches = [(name, page.candidates[name]) for name in page.names]
    readings = [(captions[page.selected.key], trial_fixations)]
    missing = []
    for name, fix in matches:
        label = captions[name]
        nld = page.nld_by_gen.get(name)
        if nld is not None and pd.notna(nld):
            label = f"{label} · NLD {nld:.2f}"
        if chart_axes.drawable_fixations(axes, fix):
            readings.append((label, fix))
        else:
            # An empty frame holds its place, so the colours stay the chips'.
            readings.append((label, fix.iloc[:0]))
            missing.append(captions[name])
    if "word_id" in axes and not _all_read_the_selected_text(
        trial_fixations, [fix for _name, fix in matches], text_col
    ):
        st.warning(
            "These readings are of different texts. An overlay puts them on one "
            "word axis, so word *n* of one text sits on word *n* of another. "
            "Match on the text, or set **View** to **Grid**."
        )
    # The overlay draws no raw gaze: its colours name readings.
    overlay_fig = make_readings_overlay_figure(
        page.selected.words,
        readings,
        legend_title=page.names_title,
        **{k: v for k, v in options.items() if k != "raw_gaze"},
    )
    render_true_scale_chart(
        overlay_fig,
        key="multi_overlay",
        max_height=_panel_height(overlay_fig, _GRID_WIDTH_PX),
    )
    if missing:
        st.caption(
            "Not drawn, without a value on both axes: " + ", ".join(missing) + "."
        )


def _all_read_the_selected_text(
    trial_fixations: pd.DataFrame,
    frames: Iterable[pd.DataFrame],
    text_col: str | None,
) -> bool:
    """Whether every match reads the selected trial's one text — what the
    similarity scores need, since they compare word sequences."""
    if text_col is None:
        return False
    own = trial_fixations[text_col].dropna().astype(str).unique()
    return len(own) == 1 and all(
        text_col in fix.columns
        and fix[text_col].dropna().astype(str).nunique() == 1
        and str(fix[text_col].dropna().astype(str).iloc[0]) == str(own[0])
        for fix in frames
    )


def _gen_page_caption(first: int, last: int, total: int) -> str:
    """What the grid shows, and how to see the rest."""
    if total <= _GEN_PAGE_SIZE:
        return f"{total} match." if total == 1 else f"{total} matches."
    span = f"{first}–{last}" if last > first else f"{first}"
    return f"Showing {span} of {total} matches. Pick a page to see more."


def _render_gen_pager(
    ranked: list[Any], *, top: bool, match_set: tuple[Any, ...] = (), note: str = ""
) -> list[Any]:
    """The Comparisons grid's page of ``ranked``, and its pager.

    ``top`` draws the count line with a pager beside it and returns the page's
    readings; the second call, under the grid, edits the same page. A new
    ``match_set`` — another trial,
    field or screen — starts again at page 1. One page needs no pager.
    """
    n_pages = max(1, -(-len(ranked) // _GEN_PAGE_SIZE))
    count_col = None
    if top:
        match_set = (*dataset_owner(), *(str(part) for part in match_set))
        if st.session_state.get(_GEN_PAGE_FOR_KEY) != match_set:
            st.session_state[_GEN_PAGE_FOR_KEY] = match_set
            st.session_state[_GEN_PAGE_KEY] = 1
        st.session_state[_GEN_PAGE_KEY] = min(
            st.session_state.get(_GEN_PAGE_KEY, 1), n_pages
        )
        count_col, pager_host = st.columns([3, 2], vertical_alignment="center")
    elif n_pages == 1:
        return ranked
    else:
        pager_host = st
    page = 1
    if n_pages > 1:
        bar = pager_host.container(horizontal=True, horizontal_alignment="right")
        editor = ModelMenu(owner=partial(dataset_owner, _GEN_PAGE_FOR_KEY))
        page = editor.draw(
            bar.pagination,
            n_pages,
            key=(_GEN_PAGE_KEY, "__top" if top else "__bottom"),
            vocabulary=n_pages,
        )
    first = (page - 1) * _GEN_PAGE_SIZE
    shown = ranked[first : first + _GEN_PAGE_SIZE]
    if count_col is not None:
        count_col.caption(
            _gen_page_caption(first + 1, first + len(shown), len(ranked)) + note
        )
    return shown


_DIGIT_RUN = re.compile(r"([0-9]+)")


def _reading_order(reading: tuple[Any, ...]) -> tuple[Any, ...]:
    """A reading's place in the Comparisons grid: by participant, then trial,
    as text with its numbers read as numbers — participant 2 before 10,
    which matters once the grid pages. Ids of mixed types, or a missing one,
    still sort, and the text itself breaks a tie (``7`` / ``007``)."""

    return tuple(
        key for part in map(str, reading) for key in (_natural_key(part), part)
    )


#: Ids longer than this are split afresh each time rather than remembered, so
#: the process-wide memo below stays small whatever a dataset's ids look like.
_NATURAL_KEY_MEMO_MAX_LEN = 128


def _natural_key(text: str) -> tuple[Any, ...]:
    """``text`` split into runs of digits (compared as numbers) and the rest.
    Remembered for ordinary ids: the grid re-sorts every match on each rerun,
    and the ids repeat."""
    if len(text) <= _NATURAL_KEY_MEMO_MAX_LEN:
        return _natural_key_memo(text)
    return _split_natural(text)


def _split_natural(text: str) -> tuple[Any, ...]:
    return tuple(
        (0, int(run), "") if run[0] in "0123456789" else (1, 0, run)
        for run in _DIGIT_RUN.split(text)
        if run
    )


_natural_key_memo = functools.lru_cache(maxsize=16384)(_split_natural)


#: A reading's key in a set of labels: its ``(participant_id, trial_id)``.
_Reading = TypeVar("_Reading", bound=Hashable)


def _distinct_labels(
    labels: dict[_Reading, str], qualify: Callable[[_Reading, str], str]
) -> dict[_Reading, str]:
    """``labels`` with each one that several readings share made unique —
    ``qualify(reading, label)``, then a counter if even that is taken. A label
    only one reading has is kept, and no qualified one lands on it."""
    seen: dict[str, int] = {}
    for label in labels.values():
        seen[label] = seen.get(label, 0) + 1
    used = {label for label, n in seen.items() if n == 1}
    distinct: dict[_Reading, str] = {}
    for reading, label in labels.items():
        if seen[label] > 1:
            qualified = candidate = qualify(reading, label)
            n = 2
            while candidate in used:
                candidate = f"{qualified} ({n})"
                n += 1
            label = candidate
        used.add(label)
        distinct[reading] = label
    return distinct


def _reading_labels(readings: Iterable[tuple[Any, ...]]) -> dict[Any, Any]:
    """``participant · trial`` for each ``(participant_id, trial_id)`` — the
    similarity table's rows and the convergence lines. Two readings whose ids
    join to the same text are spelled out instead."""
    return _distinct_labels(
        {reading: " · ".join(map(str, reading)) for reading in readings},
        lambda reading, _label: f"participant {reading[0]}, trial {reading[1]}",
    )


def _comparison_trial_words(
    words_pool: pd.DataFrame, trial_fixations: pd.DataFrame
) -> pd.DataFrame:
    """Word boxes for one comparison candidate, including its active screen."""
    if words_pool.empty or trial_fixations.empty:
        return words_pool.iloc[0:0]
    row = trial_fixations.iloc[0]
    screen = (
        str(row[SCREEN_ID])
        if SCREEN_ID in trial_fixations.columns and SCREEN_ID in words_pool.columns
        else None
    )
    return extract_part(
        words_pool,
        row["participant_id"],
        row["trial_id"],
        screen,
    )


def _shared_chart_range(frames: list[pd.DataFrame], field: str) -> list[float] | None:
    """One padded ``[min, max]`` of ``field`` over ``frames``, or ``None``.

    ``None`` when no frame has a finite value there, so the caller keeps each
    panel's own autorange."""
    values = (
        pd.concat(
            [pd.to_numeric(f[field], errors="coerce") for f in frames if field in f],
            ignore_index=True,
        )
        if any(field in f for f in frames)
        else pd.Series(dtype=float)
    )
    values = values[np.isfinite(values)]
    if values.empty:
        return None
    low, high = float(values.min()), float(values.max())
    pad = max((high - low) * 0.02, 0.5)
    return [low - pad, high + pad]


def _comparison_panel_settings(base_settings: dict[str, Any]) -> dict[str, Any]:
    """Comparable grid settings without hiding the main plot's stimulus text."""
    settings = {
        **base_settings,
        "show_heatmap": False,
        "show_raw_gaze": False,
        "color_by_line": False,
        "fixation_flags": None,
        "show_fixation_index": False,
    }
    # The builders read `color_by="line"` as colour-by-line too, so the
    # rail's "line" has to be neutralised here or the switch-off above is moot.
    if settings.get("color_by") == "line":
        settings["color_by"] = UNIFORM_COLOR_FIELD
    return settings


def _match_panel_caption(choice: str, fix: pd.DataFrame, text_col: str | None) -> str:
    """A Comparisons panel's name: what tells it apart under the
    *Match* choice — its participant for *Same text*, its text for *Same
    participant* — else the trial as the trial picker writes it."""
    first = fix.iloc[0]
    if choice == _MATCH_SAME_TEXT:
        return str(first["participant_id"])
    if (
        choice == _MATCH_SAME_PARTICIPANT
        and text_col is not None
        and text_col in fix.columns
    ):
        return f"Text {first[text_col]}"
    return trial_id_shown(first["trial_id"], fix)


def _named_by_participant(
    choice: str, readings: Collection[tuple[Any, ...]], selected: tuple[str, str]
) -> bool:
    """Whether the ``readings`` on the page are named by their participant.

    *Same text* names them so. So does a condition match whose readings are
    all one trial (several readers' readings filed under one trial id, matched
    on a field they share), which the trial's id would name alike."""
    if choice in (_MATCH_SAME_TEXT, _MATCH_SAME_PARTICIPANT):
        return choice == _MATCH_SAME_TEXT
    trials = {reading[1] for reading in readings}
    return len(trials) == 1 and (len(readings) > 1 or selected[1] in trials)


def _participant_title(participants: Iterable[object]) -> str | None:
    """What heads names that are bare participant ids: *Participant* when any
    of them is a number, which says nothing on its own, else nothing."""
    named = all(any(map(str.isalpha, str(pid))) for pid in participants)
    return None if named else "Participant"


def _panel_captions(
    choice: str,
    panels: dict[tuple[Any, ...], pd.DataFrame],
    text_col: str | None,
    reading_labels: dict[Any, Any],
    selected: SelectedReading,
) -> dict[Any, str]:
    """:func:`_match_panel_caption` for the selected reading and each match on
    the page, made unique: a caption two of them share — one participant's two
    readings of a text, two readers' trials of one id — names its reading as
    well. The selected reading's is marked *(selected)*."""
    by_participant = _named_by_participant(choice, panels, selected.key)
    caption_choice = _MATCH_SAME_TEXT if by_participant else choice
    captions = _distinct_labels(
        {
            reading: _match_panel_caption(caption_choice, fix, text_col)
            for reading, fix in {selected.key: selected.fixations, **panels}.items()
        },
        # A reading's label starts with its participant.
        lambda reading, caption: (
            reading_labels[reading]
            if by_participant
            else f"{caption} ({reading_labels[reading]})"
        ),
    )
    captions[selected.key] = f"{captions[selected.key]} (selected)"
    return captions


class SelectedReading(NamedTuple):
    """The reading the Scanpath View shows, which Comparisons matches others to."""

    participant: str
    trial: str
    words: pd.DataFrame
    fixations: pd.DataFrame
    #: Its samples, for the chip table's gaze-sample count.
    raw_gaze: pd.DataFrame | None = None

    @property
    def key(self) -> tuple[str, str]:
        """Its ``(participant_id, trial_id)``, as the matches are keyed."""
        return self.participant, self.trial


class ComparisonPool(NamedTuple):
    """The filtered readings Comparisons draws its matches from."""

    words: pd.DataFrame
    fixations: pd.DataFrame
    #: Their samples, for the chip table's gaze-sample count.
    raw_gaze: pd.DataFrame | None = None


def _comparison_refusal(reading: SelectedReading, *, on_chart: bool) -> str | None:
    """Why the selected reading has nothing to match, or None."""
    if reading.fixations.empty:
        return "This trial has no fixations. Pick another trial."
    if reading.words.empty and not on_chart:
        return (
            "This trial has no word boxes. Pick another trial, or choose chart "
            "axes such as Fixation order by Word ID."
        )
    return None


#: The widths of the *Match field* menu and the *Columns* slider, in px.
_MATCH_FIELD_PX = 250
_COLUMNS_SLIDER_PX = 110


class _MatchRow(NamedTuple):
    """The Comparisons subtab's top row, as the user set it."""

    choice: str
    overlay_chosen: bool
    columns_host: DeltaGenerator
    show_selected_host: DeltaGenerator


def _render_match_row(match_options: list[str], names: ColumnNames) -> _MatchRow:
    """Publish Match to Share and reserve both grid controls until we know
    whether the selected readings can share an overlay."""
    match_labels = {
        **names.option_labels(match_options, roles=True),
        **_MATCH_LABELS,
    }
    # A stored choice that is not among the options (an older session's
    # `participant_id`) is dropped.
    if st.session_state.get("multi_gen_col") not in match_options:
        st.session_state.pop("multi_gen_col", None)

    # The menu and slider have fixed widths. The other settings fit their
    # content, so in a narrow window the last settings wrap
    # onto the next line instead of losing part of their labels.
    settings = st.container(horizontal=True, vertical_alignment="center", gap="medium")

    def _setting() -> DeltaGenerator:
        """A place in the row for one label and its widget, kept together."""
        return settings.container(
            horizontal=True, vertical_alignment="center", width="content", gap="small"
        )

    match_host = _setting()
    match_help = (
        "Find trials with the same value within the current screen and trial filters."
    )
    row_label(match_host, "Match field", match_help)
    choice = ModelMenu(owner=dataset_owner).draw(
        match_host.selectbox,
        "Match field",
        vocabulary=tuple((value, match_labels[value]) for value in match_options),
        options=match_options,
        format_func=match_labels.__getitem__,
        key="multi_gen_col",
        help=match_help,
        label_visibility="collapsed",
        width=_MATCH_FIELD_PX,
    )
    # A required selectbox always has a choice from this nonempty list.
    if choice is None:
        choice = match_options[0]
    st.session_state[MATCH_SHARE_STATE_KEY] = match_link_value(
        choice, match_options, names
    )
    view_help = (
        "Grid draws each match in its own panel. Overlay draws the selected "
        "trial and the page's matches on one figure, each in its own colour."
    )
    view_host = _setting()
    row_label(view_host, "View", view_help)
    # A deselected segment (or no choice yet) is the grid.
    if st.session_state.get(MULTI_VIEW) not in _COMPARISON_VIEWS:
        st.session_state[MULTI_VIEW] = _VIEW_GRID
    edit_model(
        view_host.segmented_control,
        "View",
        options=list(_COMPARISON_VIEWS),
        key=MULTI_VIEW,
        help=view_help,
        label_visibility="collapsed",
    )
    overlay_chosen = st.session_state.get(MULTI_VIEW) == _VIEW_OVERLAY
    return _MatchRow(choice, overlay_chosen, _setting(), _setting())


def _grid_columns(row: _MatchRow, *, overlay: bool) -> int:
    """Keep the saved width available when an overlay falls back to the grid."""
    help_text = (
        "Switch to Grid to change the number of panels per row."
        if overlay
        else "Panels per row, in the grid."
    )
    row_label(row.columns_host, "Columns", help_text)
    st.session_state.setdefault(MULTI_N_COLS, 2)
    return edit_model(
        row.columns_host.slider,
        "Columns",
        min_value=MATCH_COLUMN_BOUNDS[0],
        max_value=MATCH_COLUMN_BOUNDS[1],
        key=MULTI_N_COLS,
        disabled=overlay,
        help=help_text,
        label_visibility="collapsed",
        width=_COLUMNS_SLIDER_PX,
    )


def _render_show_selected(row: _MatchRow, *, overlay_drawn: bool) -> bool:
    """*Show selected trial*: whether the grid opens with the selected trial's
    own panel. Grey under an overlay, which always draws that trial, but not
    under the grid that stands in for a refused one."""
    return bool(
        switch(
            row.show_selected_host,
            "checkbox",
            "Show selected trial",
            editor=ModelMenu(),
            key=MULTI_SHOW_SELECTED,
            disabled=overlay_drawn,
            help="Draws the selected trial as the grid's first panel, before its "
            "matches. The overlay always draws it.",
        )
    )


def _match_scope(reading: SelectedReading, field: str, names: ColumnNames) -> str:
    """Show the value the selected trial contributes and the screen restriction."""
    fix = reading.fixations
    values = fix[field].dropna().unique() if field in fix else []
    value = md_literal(values[0]) if len(values) == 1 else "No single value"
    label = md_literal(names.field_label(field))
    parts = [f"{label} **{value}**"]
    if SCREEN_ID in fix:
        parts.append(f"Screen **{md_literal(fix[SCREEN_ID].iloc[0])}**")
    parts.append("Within the trial filters")
    return " · ".join(parts)


def _comparison_matches(
    reading: SelectedReading,
    pool_fixations: pd.DataFrame,
    gen_col: str,
    differ_col: str | None,
) -> dict[Any, Any]:
    """The pool's readings that match the selected one on ``gen_col``.

    Masks and groups the whole pool, so the matches are kept until the pool,
    the selected reading or the Match choice changes.
    """

    def _matches() -> dict[Any, Any]:
        found = _collect_generations(
            pool_fixations,
            reading.fixations,
            gen_col,
            (reading.participant, reading.trial),
            differ_col=differ_col,
        )
        # Each match is named by its own rows, not by the pool it was cut
        # from: a filter that keeps a reading keeps its scores (`_scores`).
        vouch_for_frames(found)
        return found

    return frame_cache(
        "comparison_matches",
        (
            frame_fingerprint(pool_fixations),
            frame_fingerprint(reading.fixations),
            gen_col,
            str(reading.participant),
            str(reading.trial),
            differ_col,
        ),
        _matches,
    )


@dataclass(frozen=True, eq=False)
class _ComparisonPanels:
    """What every Comparisons panel is drawn from."""

    screen: PanelScreen
    #: The rail's settings, made comparable (`_comparison_panel_settings`).
    settings: dict[str, Any]
    #: The pool, whose columns the panels' labels name.
    pool: ComparisonPool
    color_categories: tuple[str, ...] | None
    #: The rail's axes; a panel whose frame lacks either draws screen x / y.
    axes: tuple[str, str]

    def options(self, fields: tuple[str, str]) -> dict[str, Any]:
        return {
            "canvas_width": int(self.screen.canvas_width),
            "canvas_height": int(self.screen.canvas_height),
            "base_font_size": int(self.screen.base_font_size),
            "font_family": self.screen.font_family,
            "x_field": fields[0],
            "y_field": fields[1],
            "column_labels": active_figure_labels(
                st.session_state,
                words=self.pool.words.columns,
                fixations=self.pool.fixations.columns,
            ),
            "color_categories": self.color_categories,
            **self.settings,
        }

    def figure(
        self,
        words: pd.DataFrame,
        fix: pd.DataFrame,
        x_range: list[float] | None = None,
    ) -> go.Figure:
        # Computed axes (elapsed seconds) count as present when the frame
        # has what they are computed from.
        x_field, y_field = (
            self.axes if chart_axes.drawable_fixations(self.axes, fix) else ("x", "y")
        )
        fig = panel_figure(words, fix, self.options((x_field, y_field)))
        if x_range is not None and (x_field, y_field) == self.axes:
            fig.update_xaxes(range=x_range, autorange=False)
        return fig


class _ScoredMatches(NamedTuple):
    """The matches in the grid's order, and their NLD when they are scored."""

    #: The selected reading's text column, which every scored match shares.
    text_col: str | None
    scoring: bool
    table: pd.DataFrame
    nld_by_gen: dict[Any, Any]
    ranked: list[Any]


def _score_matches(
    reading: SelectedReading, candidates: dict[Any, Any]
) -> _ScoredMatches:
    """Score the matches against the selected scanpath — at most
    `_GEN_MAX_SCORE` of them. The NLD annotates each grid panel and orders
    the grid and the table; the full table is shown beneath the grid.

    With similarity gated off (the experimental flag) nothing is scored,
    and the grid is in `_reading_order`.
    """
    trial_fixations = reading.fixations
    text_col = text_column(trial_fixations)
    # Scoring (experimental) only, and only the matches it would score:
    # the check is a Python loop, so walking every match would cost a
    # rerun seconds on a large corpus.
    head = (
        dict(itertools.islice(candidates.items(), _GEN_MAX_SCORE))
        if similarity_enabled()
        else {}
    )
    scoring = bool(head) and _all_read_the_selected_text(
        trial_fixations, head.values(), text_col
    )
    table = (
        _scores(
            _c_similarity_table,
            trial_fixations,
            reading.words,
            head,
            card=("comparison_scores", "Scoring the matches"),
        )
        if scoring
        else pd.DataFrame()
    )
    nld_by_gen = (
        dict(zip(table["Model"], table["NLD"])) if "NLD" in table.columns else {}
    )

    # Rank by similarity (lowest NLD = most similar; unscored/NaN last).
    # Every key here is a `(participant_id, trial_id)` reading; the
    # labels below are only how it is written.
    if scoring:
        ranked = sorted(
            candidates,
            key=lambda n: (
                pd.isna(nld_by_gen.get(n)),
                nld_by_gen.get(n) if pd.notna(nld_by_gen.get(n)) else 0.0,
            ),
        )
    else:
        ranked = list(candidates)  # already in `_reading_order`
    return _ScoredMatches(text_col, scoring, table, nld_by_gen, ranked)


@dataclass(frozen=True, eq=False)
class _MatchPage:
    """The page of matches on screen, beside the selected reading."""

    selected: SelectedReading
    #: The page's readings, in the grid's order.
    names: list[Any]
    candidates: dict[Any, Any]
    #: Each reading's name, the selected one's included.
    captions: dict[Any, str]
    #: What the names are, where they don't say it themselves.
    names_title: str | None
    words: dict[Any, pd.DataFrame]
    nld_by_gen: dict[Any, Any]
    #: Draw the page on one figure rather than in a grid.
    overlay: bool


def _on_words(
    reading: SelectedReading,
    candidates: dict[Any, Any],
    page_words: dict[Any, pd.DataFrame],
) -> tuple[SelectedReading, dict[Any, Any]]:
    """The selected reading and the page's matches with the word each fixation
    is on, as the main plot's word-number axis places them."""
    placed = {
        name: chart_axes.with_fixation_words(candidates[name], words)
        for name, words in page_words.items()
    }
    fixations = chart_axes.with_fixation_words(reading.fixations, reading.words)
    return reading._replace(fixations=fixations), {**candidates, **placed}


def _render_match_chips(page: _MatchPage, pool_raw_gaze: pd.DataFrame | None) -> None:
    """The chips above the plot, for the selected trial and the page's
    matches — one row each, so they compare down each column."""
    chip_fields = st.session_state.get("trial_chip_fields") or []
    if not chip_fields:
        return
    count_samples = "@gaze_sample_count" in chip_fields
    selected = page.selected
    render_matches_chip_table(
        chip_fields,
        [
            (
                page.captions[selected.key],
                ChipReading(
                    selected.words,
                    selected.fixations,
                    selected.participant,
                    raw_gaze=selected.raw_gaze,
                ),
            ),
            *(
                (
                    page.captions[name],
                    ChipReading(
                        page.words[name],
                        page.candidates[name],
                        name[0],
                        gaze_samples=(
                            match_gaze_samples(pool_raw_gaze, page.candidates[name])
                            if count_samples
                            else None
                        ),
                    ),
                )
                for name in page.names
            ),
        ],
        colors=(
            [overlay_reading_color(i) for i in range(len(page.names) + 1)]
            if page.overlay
            else None
        ),
        # The Participant chip's own column says it already.
        names_title=None if "participant_id" in chip_fields else page.names_title,
    )


#: The width the Comparisons panels are sized for, in px: the page's main
#: column on a common laptop screen. A wider column scales each panel to the
#: height cap; a narrower one leaves a little room under it.
_GRID_WIDTH_PX = 1200


def _panel_height(fig: go.Figure, width_px: int) -> int:
    """The height cap, in px, of ``fig`` drawn at most ``width_px`` wide at
    its own aspect, with room for the frame. A capped panel is never drawn
    larger than its own size."""
    width, height, toolbar = replay_page_box(fig)
    return int(min(width_px, width) * height / (width or 1)) + toolbar + 24


def _render_match_grid(
    panels: _ComparisonPanels, page: _MatchPage, n_cols: int, *, show_selected: bool
) -> None:
    """The page's matches, one true-scale panel each, ``n_cols`` to a row,
    after the selected trial's own when ``show_selected``."""
    on_chart = panels.axes != ("x", "y")
    # On chart axes the page's panels share one X range, so a longer
    # scanpath reads as longer rather than as the same width squeezed. Not
    # on an absolute clock: readings recorded apart would each fill a sliver.
    # Limits the user typed are already every panel's own.
    page_x_range = (
        _shared_chart_range(
            [page.candidates[name] for name in page.names] + [page.selected.fixations],
            panels.axes[0],
        )
        if on_chart
        and panels.axes[0] != "timestamp_ms"
        and panels.settings.get("chart_x_range") is None
        else None
    )
    if page_x_range is not None and panels.settings.get("reverse_x_axis"):
        page_x_range = page_x_range[::-1]
    # Each row's cells take its tallest panel's height at the column's
    # width: the row's panels line up, none is shrunk below its column, and
    # an axis range that crops them to the text leaves no band of the full
    # screen's height below the row.
    col_px = max(360, _GRID_WIDTH_PX // max(1, n_cols))
    # With no chip table above to head them, numbers would read as panel numbers.
    if page.names_title and not (
        page.overlay or st.session_state.get("trial_chip_fields")
    ):
        st.caption("Named by participant.")

    if page.overlay:
        return
    selected = page.selected
    # Each panel's reading, tables and iframe key. A match's key is its place on
    # the page (dict order is stable), so two labels differing only by spaces
    # can't collide.
    shown = [
        (name, page.words[name], page.candidates[name], f"multi_gen_{index}")
        for index, name in enumerate(page.names)
    ]
    if show_selected:
        shown.insert(
            0,
            (selected.key, selected.words, selected.fixations, "multi_gen_selected"),
        )
    for start in range(0, len(shown), n_cols):
        row = shown[start : start + n_cols]
        figures = [panels.figure(words, fix, page_x_range) for _, words, fix, _ in row]
        cell_h = max(_panel_height(fig, col_px) for fig in figures)
        for cell, (name, _, _, key), fig in zip(st.columns(n_cols), row, figures):
            with cell:
                nld = page.nld_by_gen.get(name)
                trial_label = page.captions[name]
                if nld is not None and pd.notna(nld):
                    st.caption(f"**{trial_label}** · NLD {nld:.2f}")
                else:
                    st.caption(f"**{trial_label}**")
                render_true_scale_chart(fig, key=key, max_height=cell_h)


def _render_convergence_chart(
    curves: dict[Any, Any], x_title: str, title: str, screen: PanelScreen
) -> None:
    fig = make_metric_convergence_figure(
        curves,
        x_title=x_title,
        y_title="NLD",
        title=title,
        canvas_width=520,
        base_font_size=int(screen.base_font_size),
        font_family=CHART_FONT_FAMILY,
    )
    st.plotly_chart(  # noqa: TID251 — a chart, no screen coordinates
        fig,
        width="stretch",
        config={**PLOTLY_CONFIG, "responsive": True},
        alt=figure_alt(fig, "NLD convergence chart"),
    )


def _untimed_curves_note(selected: pd.DataFrame, left_out: int, total: int) -> str:
    """Why *NLD vs time* has no curve for ``left_out`` of ``total`` matches."""
    if not left_out:
        return ""
    if not has_recorded_onsets(selected):
        return (
            "**NLD vs time** needs a recorded start time for every fixation, "
            "and the selected trial lacks some or all of them."
        )
    return (
        f"**NLD vs time** leaves out {left_out} of {total} trials: they lack a "
        "recorded start time for some or all fixations."
    )


def _render_match_similarity(
    page: _MatchPage,
    table: pd.DataFrame,
    reading_labels: dict[Any, Any],
    screen: PanelScreen,
) -> None:
    """The scored matches' similarity table, and the page's NLD convergence."""
    st.markdown("#### Similarity")
    shown = table.assign(Model=[reading_labels[name] for name in table["Model"]])
    st.dataframe(
        _style_similarity_table(shown.rename(columns={"Model": "Trial"})),
        hide_index=True,
        width="stretch",
    )

    # Cumulative NLD convergence over the full scanpaths, for the page on
    # screen: it matches the grid and stays bounded on a high-cardinality
    # column.
    st.markdown("#### Convergence")
    st.caption("Cumulative NLD by fixation and time. Lower is more similar.")
    conv_gens = {name: page.candidates[name] for name in page.names}
    by_fixation, by_time = _scores(
        _c_convergence,
        page.selected.fixations,
        page.selected.words,
        conv_gens,
        card=("comparison_curves", "Drawing the convergence curves"),
    )
    fix_curves = {reading_labels[name]: curve for name, curve in by_fixation.items()}
    # An empty curve has no recorded time to be drawn over.
    time_curves = {
        reading_labels[name]: curve for name, curve in by_time.items() if curve[0]
    }

    conv_cols = st.columns(2)
    with conv_cols[0]:
        _render_convergence_chart(
            fix_curves, "Cumulative fixation index", "NLD vs fixation index", screen
        )
    with conv_cols[1]:
        if time_curves:
            _render_convergence_chart(
                time_curves, "Elapsed reading time (s)", "NLD vs time", screen
            )
        if note := _untimed_curves_note(
            page.selected.fixations, len(conv_gens) - len(time_curves), len(conv_gens)
        ):
            st.caption(note)


def _render_match_pager(
    reading: SelectedReading,
    scored: _ScoredMatches,
    match: tuple[str, str | None],
    n_matches: int,
) -> list[Any]:
    """The page the pager shows, drawn above the grid with its count line.

    ``match`` is the field the matches share and the one they must differ on.
    """
    gen_col, differ_col = match
    trial_fixations = reading.fixations
    # One page of matches at a time — each is a figure.
    return _render_gen_pager(
        scored.ranked,
        top=True,
        match_set=(
            reading.participant,
            reading.trial,
            trial_fixations[SCREEN_ID].iloc[0]
            if SCREEN_ID in trial_fixations and not trial_fixations.empty
            else None,
            gen_col,
            differ_col,
        ),
        note=(
            f" The first {_GEN_MAX_SCORE} are ranked by NLD; the rest follow."
            if scored.scoring and n_matches > _GEN_MAX_SCORE
            else ""
        ),
    )


def render_multiple_comparison_tab(
    reading: SelectedReading,
    pool: ComparisonPool,
    *,
    screen: PanelScreen,
    viz_settings: dict[str, Any],
    color_categories: tuple[str, ...] | None = None,
) -> None:
    """Render the **Comparisons** subtab.

    Shows other trials whose selected comparison-field value matches the main
    trial. The field decides the set: text id yields other readings of the text,
    participant id yields that reader's other texts, and so on.

    ``color_categories`` is the dataset's `FigureSettings.color_categories`, so
    each panel colours a category as the main figure does.
    """
    # Written again below once a field is chosen, so an early return leaves
    # Share no field from an earlier reading.
    st.session_state.pop(MATCH_SHARE_STATE_KEY, None)
    names = active_all(st.session_state)
    match_options = _match_options(pool.fixations, names)
    _check_match_link(match_options, names)
    # A reading chart places fixations by their own fields, so only the screen
    # view needs the trial's word boxes.
    axes = (viz_settings.get("x_field", "x"), viz_settings.get("y_field", "y"))
    refusal = _comparison_refusal(reading, on_chart=axes != ("x", "y"))
    if refusal:
        st.info(refusal)
        return
    if not match_options:
        st.info(
            "No field to match trials on."
            if _match_text_column(pool.fixations) is not None
            else "No field to match trials on: map a Text ID to match readings "
            "of the same text."
        )
        return
    row = _render_match_row(match_options, names)
    gen_col, differ_col = _resolve_match(row.choice, pool.fixations)
    st.caption(_match_scope(reading, gen_col, names))
    candidates = _comparison_matches(reading, pool.fixations, gen_col, differ_col)
    if not candidates:
        _render_show_selected(row, overlay_drawn=False)
        _grid_columns(row, overlay=row.overlay_chosen)
        st.info(
            "No other trial matches. Choose another match field or broaden the trial filters."
        )
        return

    # Reuse the user's viz toggles but force a clean, comparable view: turn off
    # heatmap / raw gaze / by-line / flags (they group by (participant_id,
    # trial_id) against trial_words and would mis-render). The axes follow the
    # rail's, so a chart of fixation order x word id compares readings as the
    # plot above draws one; a panel whose frame lacks either field falls back
    # to screen x / y.
    panels = _ComparisonPanels(
        screen,
        _comparison_panel_settings(_comparison_base_settings(viz_settings, screen)),
        pool,
        color_categories,
        axes,
    )

    with st.container():
        scored = _score_matches(reading, candidates)
        reading_labels = _reading_labels([reading.key, *candidates])

        st.markdown("#### Matching trials")
        grid_names = _render_match_pager(
            reading, scored, (gen_col, differ_col), len(candidates)
        )
        captions = _panel_captions(
            row.choice,
            {name: candidates[name] for name in grid_names},
            scored.text_col,
            reading_labels,
            reading,
        )
        page_words = {
            name: _comparison_trial_words(pool.words, candidates[name])
            for name in grid_names
        }
        overlay_refusal = (
            _overlay_refusal(
                axes,
                reading.fixations,
                [candidates[name] for name in grid_names],
                scored.text_col,
            )
            if row.overlay_chosen
            else None
        )
        if (
            row.overlay_chosen
            and not overlay_refusal
            and (axes == ("x", "y") or "word_id" in axes)
        ):
            mismatch = overlay.mismatch(
                [
                    (reading.words, reading.fixations),
                    *((page_words[name], candidates[name]) for name in grid_names),
                ],
                word_axis="word_id" in axes,
            )
            if mismatch:
                overlay_refusal = (
                    f"{mismatch}. The grid keeps each reading with its own words."
                )
        if overlay_refusal:
            st.info(overlay_refusal)
        if chart_axes.WORD_NUMBER in axes:
            reading, candidates = _on_words(reading, candidates, page_words)
        page = _MatchPage(
            reading,
            grid_names,
            candidates,
            captions,
            _participant_title([reading.participant, *(pid for pid, _ in grid_names)])
            if _named_by_participant(row.choice, grid_names, reading.key)
            else None,
            page_words,
            scored.nld_by_gen,
            row.overlay_chosen and overlay_refusal is None,
        )
        show_selected = _render_show_selected(row, overlay_drawn=page.overlay)
        n_cols = _grid_columns(row, overlay=page.overlay)
        _render_match_chips(page, pool.raw_gaze)
        if page.overlay:
            _render_comparison_overlay(
                page,
                axes=axes,
                options=panels.options(axes),
                text_col=scored.text_col,
            )
        _render_match_grid(panels, page, n_cols, show_selected=show_selected)
        _render_gen_pager(scored.ranked, top=False)

        # The scoring half of this panel — the similarity table (three of its
        # four metrics still read "Not yet computed") and the convergence
        # plots — is behind the experimental flag. The comparison grid above
        # stays; only the scoring comes off it.
        if scored.scoring:
            _render_match_similarity(page, scored.table, reading_labels, screen)
