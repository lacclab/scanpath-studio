"""The analysis pool: the trial filters' reach beyond the Scanpath View.

The bar over the Corpus Analysis page (`render_analysis_pool_bar`: the pool's
counts and filters, with **Edit filters** opening the panel the Scanpath
funnel opens), the funnel's *filters on* look, the Scanpath View's
*Filtered:* line, the Data pages' scope caption, and the frames the filters
are offered from (`pool_filter_frames`). Every view reads the same
``filter_*`` keys, so the filters set in one narrow the others.
"""

from __future__ import annotations

from collections.abc import (
    Callable,
    Mapping,
)
from dataclasses import dataclass
from typing import (
    TYPE_CHECKING,
    Any,
)

import pandas as pd
import streamlit as st

from scanpath_studio.shared.constants import (
    plural,
)
from scanpath_studio.shared.icons import ICONS, md_literal
from scanpath_studio.ui.trial_filters_ui import (
    active_filter_items,
    chosen_eye,
    clear_trial_filters,
    eye_filter_item,
    format_filter_item,
    has_active_trial_filters,
    narrow_options,
    read_trial_filters,
    render_eye_choice,
    render_narrow_by,
    render_trial_filters,
)

if TYPE_CHECKING:
    from streamlit.delta_generator import DeltaGenerator


def funnel_state_css(*, active: bool) -> str:
    """The Scanpath funnel's *filters on* look: an accent outline and a dot.

    A style-only block, which Streamlit places outside the layout. CSS rather
    than a different label or key: either would remount the popover while it is
    open, which is exactly when a filter gets turned on.
    """
    if not active:
        return "<style></style>"
    button = ".st-key-iconpop_filter_trials button"
    return (
        f"<style>{button} {{ position: relative;"
        " border-color: var(--sps-accent) !important; }"
        f" {button}::after {{ content: ''; position: absolute; top: 3px;"
        " right: 3px; width: 7px; height: 7px; border-radius: 50%;"
        " background: var(--sps-accent); }</style>"
    )


def filter_scope_line(
    combos: pd.DataFrame,
    combos_all: pd.DataFrame,
    words_all: pd.DataFrame,
    fixations_all: pd.DataFrame,
) -> str | None:
    """The Scanpath view's *what the filters keep* line, or None when none is on.

    The counts are the trial picker's pool against the dataset's, so the slider's
    ``n/N`` can be read as a share of the whole dataset.
    """
    eye = chosen_eye()
    if not has_active_trial_filters() and eye is None:
        return None
    described = " · ".join(
        md_literal(format_filter_item(i))
        for i in _pool_filter_items(words_all, fixations_all, eye)
    )
    text = f"**Filtered:** {len(combos):,} of {plural(len(combos_all), 'trial')}"
    return f"{text} · {described}" if described else text


def _pool_filter_items(
    words_all: pd.DataFrame, fixations_all: pd.DataFrame, eye: str | None
) -> list[dict[str, Any]]:
    """Everything narrowing the main pool: the eye first, then the trial
    filters (`active_filter_items`)."""
    items = active_filter_items(words_all, fixations_all)
    return items if eye is None else [eye_filter_item(eye), *items]


def render_filter_scope(
    host: DeltaGenerator,
    combos: pd.DataFrame,
    combos_all: pd.DataFrame,
    words_all: pd.DataFrame,
    fixations_all: pd.DataFrame,
) -> None:
    """Draw `filter_scope_line` with a one-click way out, into ``host``.

    Shown in both modes: Essentials hides the funnel, not the filters a link
    or a Full-mode session set, so this line is the only sign of them there.
    """
    text = filter_scope_line(combos, combos_all, words_all, fixations_all)
    if text is None:
        return
    row = host.container(horizontal=True, vertical_alignment="center", gap="small")
    row.caption(f"{ICONS['trial_filter']} {text}", width="content")
    row.button(
        "Clear filters",
        icon=ICONS["close"],
        key="trial_filter_scope_clear",
        on_click=clear_trial_filters,
        help="Reset every trial filter.",
    )


def render_pool_filters(
    host: DeltaGenerator,
    words_all: pd.DataFrame,
    fixations_all: pd.DataFrame,
    raw_gaze_all: pd.DataFrame | None,
) -> None:
    """Every trial filter, into ``host`` — the one panel both views open.

    The Scanpath picker's funnel and Corpus Analysis' *Edit filters*
    draw the same widgets under the same ``filter_*`` keys; only one view runs
    per rerun, so the keys never meet.
    """
    render_eye_choice(host)
    words, fixations = pool_filter_frames(words_all, fixations_all, raw_gaze_all)
    render_narrow_by(words, fixations, raw_gaze_all, text_host=host, part_host=host)
    render_trial_filters(words, fixations, raw_gaze_all, host=host)


def pool_filter_frames(
    words_all: pd.DataFrame,
    fixations_all: pd.DataFrame,
    raw_gaze_all: pd.DataFrame | None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The ``(words, fixations)`` the trial filters are offered from.

    A raw-gaze-only dataset's readers and trials are in its samples,
    so that is what the filters are offered from (and what `app.main` narrows
    with them); beside fixations or words the samples follow those tables'
    filters instead. Shared with the empty-pool panel's per-filter Clear,
    which re-derives the filters from the same frames.
    """
    if (
        words_all.empty
        and fixations_all.empty
        and raw_gaze_all is not None
        and not raw_gaze_all.empty
    ):
        return words_all, raw_gaze_all
    return words_all, fixations_all


def _count_noun(n: int, noun: str) -> str:
    return f"{n:,} {noun}{'' if n == 1 else 's'}"


def pool_count_text(
    trials: int, trials_total: int, readers: int, readers_total: int
) -> str:
    """``12 of 24 trials · 1 of 2 readers`` — the analysis pool against the
    dataset. An unnarrowed pool is just ``24 trials · 2 readers``; a
    dataset that names no readers leaves the reader half out."""
    whole = trials == trials_total and readers == readers_total
    parts = [(trials, trials_total, "trial")]
    if readers_total:
        parts.append((readers, readers_total, "participant"))
    return " · ".join(
        _count_noun(n, noun) if whole else f"{n:,} of {_count_noun(total, noun)}"
        for n, total, noun in parts
    )


def _n_unique_readers(combos: pd.DataFrame | None) -> int:
    if combos is None or combos.empty or "participant_id" not in combos:
        return 0
    return int(combos["participant_id"].astype(str).nunique())


def data_scope_text(
    combos: pd.DataFrame,
    combos_all: pd.DataFrame,
    words_all: pd.DataFrame,
    fixations_all: pd.DataFrame,
) -> str | None:
    """Explain an active Scanpath filter once, wherever its results are shown."""
    eye = chosen_eye()
    if not has_active_trial_filters() and eye is None:
        return None
    described = ", ".join(
        md_literal(format_filter_item(i))
        for i in _pool_filter_items(words_all, fixations_all, eye)
    )
    count = f"{len(combos):,} of {plural(len(combos_all), 'trial')}"
    note = f"Scanpath filters include {count}."
    return f"{note} {described}" if described else note


def render_data_scope(
    text: str | None, *, key: str, show_filter_reset: bool = True
) -> None:
    """Draw `data_scope_text` as a caption over the counts it describes."""
    if text:
        row = st.container(key=key, horizontal=True, vertical_alignment="center")
        row.caption(f"{ICONS['trial_filter']} {text}", width="content")
        if not show_filter_reset:
            # The no-matching-trials notice already offers a reset.
            return
        row.button(
            "Clear Scanpath filters",
            key=f"{key}_clear",
            icon=ICONS["reset"],
            on_click=clear_trial_filters,
            help="Reset the trial and eye filters across views. Comparison filters stay as they are.",
            size="small",
        )


@dataclass(frozen=True, eq=False)
class AnalysisPool:
    """The dataset's tables before the trial filters, and the readings in and
    before the pool: the trial picker's pool (``combos``) against the Export
    subtab's *All* (``combos_all``)."""

    words_all: pd.DataFrame
    fixations_all: pd.DataFrame
    raw_gaze_all: pd.DataFrame | None
    combos: pd.DataFrame
    combos_all: pd.DataFrame

    def narrow_options(self, what: str) -> list[str]:
        """The values the pool's **Narrow by** filter offers for ``what``
        (``"participant"`` or ``"text"``), as its panel lists them."""
        words, fixations = pool_filter_frames(
            self.words_all, self.fixations_all, self.raw_gaze_all
        )
        return narrow_options(what, words, fixations)


def render_analysis_pool_bar(
    host: DeltaGenerator,
    source: AnalysisPool,
    *,
    show_inclusion: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """The pool Corpus Analysis reads, on one line, with its filters.

    Filters set on the Scanpath view narrow this page too, so it says so —
    otherwise a reader filtered out there would simply be missing here. The
    counts are ``source``'s pool against its *All*, so all three views count
    the same trials, and **Edit filters** opens the Scanpath funnel's own
    panel.

    Returns what it showed — the filters and the counts — for the table recipes,
    so the file and the line on screen cannot disagree.
    """
    eye = chosen_eye()
    active = has_active_trial_filters() or eye is not None
    words_all, fixations_all = source.words_all, source.fixations_all
    pool = {
        "trials": len(source.combos),
        "trials_in_dataset": len(source.combos_all),
        "readers": _n_unique_readers(source.combos),
        "readers_in_dataset": _n_unique_readers(source.combos_all),
    }
    counts = pool_count_text(
        pool["trials"],
        pool["trials_in_dataset"],
        pool["readers"],
        pool["readers_in_dataset"],
    )
    items = _pool_filter_items(words_all, fixations_all, eye) if active else []
    described = " · ".join(md_literal(format_filter_item(i)) for i in items)
    text = f"**{counts}**"
    if described:
        text += f" · {described}"
    bar = host.container(
        key="corpus_pool_bar",
        horizontal=True,
        width="content",
        vertical_alignment="center",
        gap="small",
    )
    bar.markdown(text, width="content")
    pop = bar.popover(
        "Edit filters",
        icon=ICONS["trial_filter"],
        width="content",
        help="Choose which trials to include. Changes here also update the trial "
        "list in the Scanpath View.",
        key=_POOL_POPOVER_KEY,
        on_change="rerun",
    )
    if pop.open:
        render_pool_filters(
            pop.container(key="corpus_pool_filters"),
            words_all,
            fixations_all,
            source.raw_gaze_all,
        )
        if show_inclusion is not None:
            with pop:
                show_inclusion()
    if active:
        bar.button(
            "Clear",
            icon=ICONS["close"],
            key="corpus_pool_clear",
            on_click=_clear_pool_filters,
            width="content",
            help="Clear all trial filters, here and on the Scanpath View.",
        )
    return {
        "trial_filters": items,
        "pool": pool,
        "selection": _selection_with_eye(read_trial_filters().recipe, eye),
    }


def _selection_with_eye(
    selection: Mapping[str, object] | None, eye: str | None
) -> Mapping[str, object]:
    """The recipe's ``selection``, with the eye its fixations were read with.
    An unfiltered pool records an empty selection: every reading."""
    if eye is None:
        return dict(selection or {})
    return {**(selection or {}), "eye": eye}


_POOL_POPOVER_KEY = "corpus_pool_popover"


def _clear_pool_filters() -> None:
    """Unmount the filter inputs as they clear, discarding the browser's old values."""
    clear_trial_filters()
    st.session_state[_POOL_POPOVER_KEY] = False
