"""In-app help for replaying a reading, following a task and setting up a dataset.

Three guides run on one engine: the sample replay offered on a first visit, the
task guides under ❓ Help → Task guides, and the setup guide beside the
add-dataset form. Each is a :class:`Guide` value — its steps, and through its
kind the labels and keys of its card (`_CARDS`), where it keeps its place and
what leaving it restores. One set of functions arms a guide (`_arm`), moves it
(`_move`), draws its card or folded tab (`_render_card`) and ends it (`_leave`).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from functools import partial
from typing import TYPE_CHECKING, assert_never, cast

import streamlit as st

from scanpath_studio.dataio import sample_store
from scanpath_studio.shared.build_info import build_info
from scanpath_studio.shared.session_keys import (
    CORPUS_GROUP_BY,
    CORPUS_MEASURE,
    CORPUS_SUBTAB,
    SINGLE_ANIMATE,
    SINGLE_COMPARE_TOGGLE,
    SINGLE_SCREEN_ID,
    SINGLE_TRIAL_ID,
    UI_MODE,
    CorpusSection,
)
from scanpath_studio.ui import dialogs, ui_mode
from scanpath_studio.ui.crash_report import guarded
from scanpath_studio.ui.html_embed import embed_html_iframe

from ..shared.constants import (
    DATA_CURRENT,
    DATA_INSPECTION_KEY,
    DATA_LIBRARY,
    DATA_WORKSPACE_KEY,
    DATA_WORKSPACE_REQUEST,
    DATASET_EDITOR_OPEN_KEY,
    DEMO_CHOICE,
    GUIDE_RETURN_KEY,
    SAMPLE_DATA_NAME,
    SUBTAB_ANNOTATIONS,
    SUBTAB_EXPORT,
    SUBTAB_SHARE,
    VIEW_CORPUS,
    VIEW_DATA,
    VIEW_SCANPATH,
    preprocessing_enabled,
)
from ..shared.icons import ICONS, spoken

if TYPE_CHECKING:  # pragma: no cover - typing only
    from collections.abc import Callable
    from types import ModuleType

    import pandas as pd
    from streamlit.delta_generator import DeltaGenerator

# Reuse the welcome preference so a browser that previously dismissed it stays quiet.
TOUR_OPTOUT_COOKIE = "sps_tour_optout"
_TOUR_OPTOUT_MAX_AGE = 365 * 24 * 60 * 60

# The trial filters live behind one funnel, and a *closed* Streamlit popover
# renders no body — so `tour_grp_narrow_by` is absent from the page until the
# funnel is clicked, and a step aimed at it would silently spotlight nothing. A
# step that points inside a popover names the trigger that opens it here, and
# the spotlight opens it (see `_popover_script`).
#
# Two selectors because the picker row has two layouts: `select_trial` drops the
# slider for a pool of one and gives the funnel its own trailing column
# (`railbtn_single_filter_solo`) — exactly the case a filter *causes*, so the
# tour must reach it there too.
FUNNEL_TRIGGER = (
    ".st-key-railbtn_single_filter button, .st-key-railbtn_single_filter_solo button"
)


class GuideKind(StrEnum):
    """Which card a guide draws. The value names the card's folded flag
    (``_guide_folded_<kind>``), its tab's keys and its remembered spot."""

    TOUR = "tour"
    TUTORIAL = "tutorial"
    WIZARD = "wizard"


class Gate(StrEnum):
    """A build setting a step is about; the step is left out where it is off."""

    PREPROCESSING = "preprocessing"
    LOCAL_FILES = "local_files"


@dataclass(frozen=True)
class Surface:
    """The view, tab and panel a step's target is drawn in, opened before the
    step points at it."""

    view: str = VIEW_SCANPATH
    subtab: str | None = None
    #: The published Corpus section, plus the summary unit when the step
    #: targets Texts or Participants in Overview.
    corpus_subtab: CorpusSection | None = None
    corpus_group_by: str | None = None
    #: The target lives on the 🗂️ Data page's **✏️ Edit dataset** screen
    #: rather than its overview, so opening the view is not enough: the
    #: editor has to be raised too, or the spotlight aims at a hidden container.
    dataset_editor: bool = False
    data_section: str = DATA_CURRENT
    #: The target is built inside a popover, so it is not in the page until
    #: that popover's trigger is clicked. The selector of the trigger; the
    #: spotlight opens it before it looks for the target (`_popover_script`).
    popover: str = ""


@dataclass(frozen=True)
class GuideStep:
    """One card of a guide and the control it spotlights.

    A step with a ``surface`` opens it before pointing; a step without one
    points at what is already on screen.
    """

    title: str
    body: str
    selector: str = ""
    surface: Surface | None = None
    gate: Gate | None = None
    #: The add screen's part this card describes. A guide whose steps name
    #: parts counts its progress in them (`_progress_text`).
    part: str | None = None

    @property
    def popover(self) -> str:
        """The trigger of the popover the target is built in, if it is in one."""
        return self.surface.popover if self.surface else ""


@dataclass(frozen=True)
class Guide:
    """A guide's steps; a task guide's are also there to read in Task guides."""

    kind: GuideKind
    id: str
    title: str
    steps: tuple[GuideStep, ...]
    docs_url: str = ""
    #: The steps point at Full-only controls, so starting it switches to Full.
    requires_full: bool = False


DOCS_URL = build_info().docs_url
DOCS_TUTORIALS_URL = f"{DOCS_URL}tutorials/"

#: The quick tour of the sample reading: a welcome, then one card for each
#: part of the Scanpath page, all on controls both modes draw.
SAMPLE_GUIDE = Guide(
    GuideKind.TOUR,
    "welcome",
    "Take a quick tour",
    (
        GuideStep(
            "Welcome to Scanpath Studio",
            "Scanpath Studio replays, plots and exports reading recordings from "
            "fixations, word boxes and raw gaze samples. This is a trial from the "
            "sample data. The next cards show where the replay, trial selection, "
            "presets, export and sharing, and the two interface modes live.",
        ),
        GuideStep(
            "The replay",
            "Fixations sit at their recorded positions, sized by duration and "
            "joined by saccades. **Pause**, then **›** (Next fixation) steps through "
            "them with each one's onset and duration; **Restart** replays the trial.",
            ".st-key-tour_grp_plot",
        ),
        GuideStep(
            "Pick a trial",
            "Switch trial and screen here, or step through trials with ◀ ▶. "
            "Full adds sorting and filtering by metadata, reading statistics or "
            "your annotations.",
            ".st-key-tour_grp_trial_picker",
        ),
        GuideStep(
            "Presets",
            "**Replay** plays back the trial, **Scanpath** is the static plot, "
            "**Heatmap** shades word boxes by summed fixation duration, "
            "**Illustration** is a schematic for papers, and **Gaze over time** "
            "plots position against time. **Palette** below sets the colors.",
            ".st-key-tour_grp_views",
        ),
        GuideStep(
            "Export and share",
            "**Export** downloads the figure or replay; Full also exports figures "
            "and tables for many trials. **Share** gives a link that reopens this "
            "view, the equivalent Python API or CLI call, or a settings file.",
            ".st-key-tour_grp_subtabs",
        ),
        GuideStep(
            "Essentials or Full",
            "**Full** adds fixation coloring by measure, fixation windows and "
            "saccade filters, axes, annotations, the Comparisons tab and "
            "multi-trial export. Switching keeps your settings.",
            f".st-key-{ui_mode.SWITCH_BOX_KEY}",
        ),
    ),
)

TUTORIALS = (
    Guide(
        GuideKind.TUTORIAL,
        "load_inspect",
        "Import and check a recording",
        (
            GuideStep(
                "Add your files",
                "In **Data Management → Dataset library**, choose **Add dataset → Import files**. "
                "Add a Fixations, Words or Raw gaze table, map its columns, and check the recording setup.",
                ".st-key-data_page_add",
                Surface(VIEW_DATA, data_section=DATA_LIBRARY),
            ),
            GuideStep(
                "Check the column mapping",
                "In **Current dataset**, open **Edit dataset → Data tables & column mapping**. Check that the participant, "
                "trial, and coordinates match your source columns. Save changes if you correct a mapping.",
                ".st-key-tutorial_column_mapping",
                Surface(VIEW_DATA, dataset_editor=True),
            ),
            GuideStep(
                "Check what loaded",
                "In **Current dataset → Overview**, check the participant and trial counts. "
                "Open **Tables** to inspect the records.",
                ".st-key-tutorial_data_inspection",
                Surface(VIEW_DATA),
            ),
            GuideStep(
                "Review preprocessing if needed",
                "Under **Edit dataset → Preprocessing**, you can exclude or merge short fixations. "
                "This is optional and is off by default.",
                ".st-key-tutorial_preprocessing",
                Surface(VIEW_DATA, dataset_editor=True),
                gate=Gate.PREPROCESSING,
            ),
        ),
        docs_url=f"{DOCS_URL}guides/loading-data/#add-your-own-data",
    ),
    Guide(
        GuideKind.TUTORIAL,
        "filter_annotate",
        "Filter and mark trials",
        (
            GuideStep(
                "Pick a reading",
                "In **Scanpath View**, choose a reading in **Select trial**.",
                ".st-key-tour_grp_trial_picker",
                Surface(),
            ),
            GuideStep(
                "Mark the trial",
                "Under **Annotations**, add a tag or a star. For a reading with "
                "several screens, choose whether the mark applies to one screen or the whole trial.",
                ".st-key-tutorial_annotations",
                Surface(subtab=SUBTAB_ANNOTATIONS),
            ),
            GuideStep(
                "Filter the trial list",
                "Open the filter beside **Select trial**. Under **By trial annotation**, "
                "include or exclude a tag, or show only starred trials. The trial picker now lists the matching readings.",
                ".st-key-tour_grp_narrow_by",
                Surface(popover=FUNNEL_TRIGGER),
            ),
        ),
        docs_url=f"{DOCS_TUTORIALS_URL}data-filtering/exclude-unsuitable-trials/",
        requires_full=True,
    ),
    Guide(
        GuideKind.TUTORIAL,
        "compare_readings",
        "Compare trials",
        (
            GuideStep(
                "Choose the first reading",
                "In **Scanpath View**, pick a trial with fixations. Choose the **Scanpath** tile for a static comparison.",
                ".st-key-tour_grp_trial_picker",
                Surface(),
            ),
            GuideStep(
                "Choose the second reading",
                "Turn on **Compare trials**. Choose a different reading with fixations in **Trial B**. "
                "If you only have one, choose another dataset under **Dataset B**.",
                ".st-key-tour_grp_view_modes",
                Surface(),
            ),
            GuideStep(
                "Compare the paths",
                "Open **Compare settings** and choose **Side by side** or **Overlay**. "
                "An overlay across datasets needs the same recording screen size.",
                ".st-key-tour_grp_view_modes",
                Surface(),
            ),
        ),
        docs_url=f"{DOCS_URL}guides/scanpath-visualization/controls/#compare",
        requires_full=True,
    ),
    Guide(
        GuideKind.TUTORIAL,
        "explore_corpus",
        "Analyze a corpus",
        (
            GuideStep(
                "Choose a text and a measure",
                "In **Texts**, select a dot or search for a text. Choose a reading measure, "
                "such as first fixation duration. The view uses the trials in your current selection.",
                ".st-key-tutorial_corpus_subtabs",
                Surface(
                    VIEW_CORPUS,
                    corpus_subtab=CorpusSection.OVERVIEW,
                    corpus_group_by="Text",
                ),
            ),
            GuideStep(
                "Read the result",
                "Open **Chart settings** and choose **Cohort profile**. Set **Aggregate** "
                "to how you want to combine the readings and check how many participants contributed.",
                ".st-key-tutorial_corpus_analysis",
                Surface(VIEW_CORPUS, corpus_subtab=CorpusSection.PER_TEXT),
            ),
            GuideStep(
                "Save the table and recipe",
                "Open **Download results**. Save the **CSV** for the values and the **JSON recipe** for the analysis choices. "
                "Keep the original dataset with them.",
                ".st-key-tutorial_corpus_analysis",
                Surface(VIEW_CORPUS, corpus_subtab=CorpusSection.PER_TEXT),
            ),
        ),
        docs_url=f"{DOCS_TUTORIALS_URL}corpus-analysis/analyze-one-text/",
    ),
    Guide(
        GuideKind.TUTORIAL,
        "publication_figure",
        "Export or reproduce a figure",
        (
            GuideStep(
                "Save the current figure",
                "In **Scanpath → Export**, choose a download format under **Current figure**. "
                "HTML keeps the figure interactive. Use **Cite** beside the download for the reference.",
                ".st-key-tutorial_export",
                Surface(subtab=SUBTAB_EXPORT),
            ),
            GuideStep(
                "Reproduce the figure in code",
                "Open **Share → Code**, choose **Python** or **CLI**, and copy the example. "
                "For an uploaded dataset, point it to your own files.",
                ".st-key-tutorial_share",
                Surface(subtab=SUBTAB_SHARE),
            ),
            GuideStep(
                "Share the settings",
                "Choose **Share → Settings file** to download the plot settings. Send your "
                "coauthor the source data separately so they can use the same reading.",
                ".st-key-tutorial_share",
                Surface(subtab=SUBTAB_SHARE),
            ),
        ),
        docs_url=f"{DOCS_URL}guides/exporting/#from-the-app-to-a-script",
    ),
)


_TUTORIAL_BY_ID = {tutorial.id: tutorial for tutorial in TUTORIALS}

WIZARD_HELP_KEY = "wizard_setup_help"

#: An overview, one card per part of the add screen in order, then the closing
#: Save card. Every part's container is keyed by `wizard_shell.part_key`, which
#: gives it a `.st-key-wiz_part_<id>` selector; finer targets reuse existing
#: widget keys.
SETUP_GUIDE = Guide(
    GuideKind.WIZARD,
    "wizard",
    "Setup guide",
    (
        GuideStep(
            f"{ICONS['datasets']} Set up your dataset",
            "You need at least one table of fixations, words or raw gaze. "
            "Measurements from the recording setup help place the text and gaze on screen.",
        ),
        GuideStep(
            "1 · Name & description",
            "Give the dataset a **Name**. It shows on the "
            f"{ICONS['view_data']} **Data Management** page and in the dataset "
            "picker. A **Description** is optional.",
            ".st-key-wiz_part_name",
            part="name",
        ),
        GuideStep(
            "2 · Data tables & column mapping",
            "Upload a table and check which column supplies each field. "
            "Use **Extra fields to keep** for other columns you need. "
            "Anything missing is listed above **Add dataset**.",
            ".st-key-wiz_part_data",
            part="data",
        ),
        GuideStep(
            "3 · Recording setup",
            "Choose *I know it* for values recorded during the experiment, "
            "such as the screen resolution or font size. Check any estimates "
            "and defaults before saving.",
            ".st-key-wiz_part_setup",
            part="setup",
        ),
        # The add screen's optional fourth part, drawn only on a local install.
        GuideStep(
            "4 · Stimulus images",
            "Optionally, give the path of your stimulus screenshots to display "
            "behind the scanpath, with a field name in braces such as "
            "`/images/{text_id}.png` to match each image to a text or trial.",
            ".st-key-wiz_part_images",
            part="images",
            gate=Gate.LOCAL_FILES,
        ),
        # The way out of the parts, not one more part — no `part`, so the
        # progress line reads "Last step" rather than "Part 5 of 4".
        GuideStep(
            f"{ICONS['confirm']} Save it",
            "Click **Add dataset**, then **Open in Scanpath View** or "
            "**Add another**. Use **Download setup file** to save the mapping "
            "and recording setup. When adding similar data, choose the saved "
            "file or this dataset under *Start from*.",
            ".st-key-wizard_footer_row",
        ),
    ),
)


def _local_files_enabled() -> bool:
    from .dataset_registry import local_filesystem_enabled

    return local_filesystem_enabled()


#: Which builds show a gated step. Read at *call* time, not at import,
#: so a test (or a session started with the env var) sees the current answer.
_STEP_GATES: dict[Gate, Callable[[], bool]] = {
    Gate.PREPROCESSING: preprocessing_enabled,
    Gate.LOCAL_FILES: _local_files_enabled,
}


def steps_of(guide: Guide) -> tuple[GuideStep, ...]:
    """The guide's steps this build can honestly walk.

    A step about a feature this build does not show is dropped rather than
    shown-and-skipped: it would otherwise spotlight a surface that does not
    exist, and count toward "step 3 of 7" for something the reader cannot do.
    """
    return tuple(
        step for step in guide.steps if step.gate is None or _STEP_GATES[step.gate]()
    )


def sample_reading_available() -> bool:
    """Whether the current dataset has a bundled sample reading to replay."""
    state = st.session_state
    source = state.get("_pending_source_choice") or state.get(
        "data_source_choice", DEMO_CHOICE
    )
    context = state.get("_tutorial_context") or {}
    return bool(
        source == DEMO_CHOICE
        and not state.get("_show_upload_wizard")
        and context.get("selected_has_fixations")
    )


def sample_replay_outside_scanpath(
    words: pd.DataFrame, fixations: pd.DataFrame, combos: pd.DataFrame
) -> bool:
    """Can the Scanpath selection replay when its trial picker is off screen?"""
    from ..dataio.data import trial_keys
    from ..dataio.multipart import PART_KEY, SCREEN_ID, extract_part
    from ..dataio.readings import extract_trial, split_reading_key

    if fixations.empty or combos.empty:
        return False
    selection = st.session_state.get("_share_selection") or {}
    participant = selection.get("participant_id")
    trial = selection.get("trial_id")
    screen = selection.get("screen_id")
    if trial is None:
        participant, trial = split_reading_key(st.session_state.get(SINGLE_TRIAL_ID))
        screen = st.session_state.get(SINGLE_SCREEN_ID)
    if participant is not None and trial is not None:
        rows = extract_trial(fixations, participant, trial)
        if rows.empty or (SCREEN_ID not in words and SCREEN_ID not in rows):
            return not rows.empty
        from ..dataio.dataset_overview import part_catalog_for_display

        catalog = part_catalog_for_display(
            extract_trial(words, participant, trial), rows
        )
        if catalog.empty:
            return True
        screens = catalog[SCREEN_ID].astype(str).tolist()
        screen = screen if screen in screens else screens[0]
        return (
            SCREEN_ID in rows
            and not extract_part(rows, participant, trial, screen).empty
        )
    # Before a first visit to the picker, its sort can choose any reading; and
    # any screen the picker could open must have recorded fixations.
    return trial_keys(combos).issubset(trial_keys(fixations)) and (
        SCREEN_ID not in words
        or (
            SCREEN_ID in fixations
            and bool(
                words.set_index(list(PART_KEY))
                .index.isin(fixations.set_index(list(PART_KEY)).index)
                .all()
            )
        )
    )


def _dismiss_invitation() -> None:
    st.session_state.pop("_sample_invitation", None)
    st.session_state["_tour_dismissed"] = True
    st.session_state["_write_invitation_cookie"] = True


def _use_own_data() -> None:
    from .wizard import enter_add_data_wizard

    _dismiss_invitation()
    enter_add_data_wizard()


# The floating card: a keyed st.container pinned bottom-right via its
# `.st-key-tour_card` class. Plain strings (no .format) so the CSS braces
# don't need escaping. The card and its folded tab (`_GUIDE_MOVE_CSS`) stack at
# z-index 999995: above Streamlit's header (999990) and the Essentials | Full
# switch (`ui_mode.SWITCH_Z_INDEX`, which sits in the header's bar), so a tour
# never runs under either, and below Streamlit's popovers and modals (1000060
# and up).
_CARD_CSS = """
.st-key-tour_card {
    position: fixed;
    bottom: 1.25rem;
    right: 1.25rem;
    z-index: 999995;
    width: 410px;
    max-width: calc(100vw - 2.5rem);
    border-radius: 0.75rem;
    box-shadow: 0 8px 32px rgba(0, 0, 0, 0.3);
    padding: 1rem 1.25rem 0.6rem;
    /* `_guide_card` draws the card 1px tall, so nothing of it shows until this
       stylesheet applies; these rules give it its own height back. */
    height: auto !important;
    max-height: none !important;
    overflow: visible !important;
}
/* The card's slot in the page: the 1px Streamlit gives a fixed-height
   container, gone once the card itself is fixed out of the flow. */
[data-testid="stLayoutWrapper"]:has(> .st-key-tour_card) {
    height: auto !important;
    flex-basis: auto !important;
}
/* The card title is an <h2> for a valid page heading outline (see
   `_render_card_head`), sized like an <h4> so the card stays compact. */
.st-key-tour_card h2 {
    font-size: 24px !important;
    line-height: 1.3 !important;
    font-weight: 600 !important;
    letter-spacing: normal !important;
    padding: 0.25rem 1.5rem 0.75rem 0 !important;
    margin: 0 !important;
}
/* Close (✕) pinned to the card's top-right corner (top offset roughly matches
   the right one so it doesn't hug the edge). */
.st-key-tour_sp_close {
    position: absolute;
    top: 0.6rem;
    right: 0.5rem;
    width: auto;
    z-index: 1;
}
.st-key-tour_sp_close button {
    border: none !important;
    background: transparent !important;
    box-shadow: none !important;
    min-height: 0 !important;
    padding: 0.05rem 0.4rem !important;
    font-size: 1.05rem;
    line-height: 1;
    opacity: 0.55;
}
.st-key-tour_sp_close button:hover { opacity: 1; }
/* `box-shadow: none` above removes Streamlit's focus ring too, so draw one. */
.st-key-tour_sp_close button:focus-visible {
    opacity: 1;
    outline: 2px solid var(--sps-accent);
    outline-offset: 1px;
}
/* Vertical rhythm inside the card: body → progress → Back / Next footer (the
   gap around the progress bar is set on both sides — the column row is what
   actually carries it). The card's own bottom padding is trimmed to match. */
.st-key-tour_card [data-testid="stProgress"] {
    margin-top: 0.5rem;
    margin-bottom: 0.9rem;
}
.st-key-tour_card [data-testid="stHorizontalBlock"] { margin-top: 0.9rem; }
"""


def _card_colors_css() -> str:
    """The guide card's and its folded tab's colours, following the theme."""
    is_dark = st.context.theme.type == "dark"
    bg, border = ("#262730", "#41434e") if is_dark else ("#ffffff", "#d5d6d9")
    return (
        f'.st-key-tour_card, [class*="st-key-guide_pill_"] {{ background: {bg}; '
        f"border: 1px solid {border}; }}"
    )


# -----------------------------------------------------------------------------
# Moving and folding a guide card
# -----------------------------------------------------------------------------
# Every guide card — sample replay, task walkthrough or setup guide — can be
# dragged by its title to wherever it covers nothing, and folded (—) to a small
# tab that keeps its place. The guide's kind names the card: its folded flag,
# its buttons' keys and its remembered spot are its own. Arming a guide unfolds
# it.


def guide_folded(kind: GuideKind) -> bool:
    """Whether the ``kind`` guide is folded to its tab."""
    return bool(st.session_state.get(f"_guide_folded_{kind}"))


def _set_guide_folded(kind: GuideKind, *, folded: bool) -> None:
    st.session_state[f"_guide_folded_{kind}"] = folded


def _guide_card() -> DeltaGenerator:
    """The guide card's container, drawn 1px tall until `_CARD_CSS` applies.

    The card's stylesheet is raw HTML in a markdown block, which the browser
    draws only once Streamlit has fetched its HTML renderer, a separate script
    loaded on first use (seconds on a slow connection). The card's title, body
    and buttons need no such script and would otherwise show first, inline at
    the top of the page as if they were its heading. A fixed-height container
    clips its content without any stylesheet of ours, and `_CARD_CSS` releases
    the height in the same paint that pins the card.
    """
    return st.container(key="tour_card", height=1, border=False)


def _render_guide_pill(guide: Guide, progress: str) -> None:
    """The folded card: a tab naming the guide and where it is, with Open, and
    a ✕ that ends the guide without opening it again first."""
    kind, name = guide.kind, _CARDS[guide.kind].name
    with st.container(
        key=f"guide_pill_{kind}",
        horizontal=True,
        vertical_alignment="center",
        gap="small",
    ):
        st.markdown(f"**{guide.title}** · {progress}")
        st.button(
            "Open",
            key=f"guide_unfold_{kind}",
            on_click=_set_guide_folded,
            args=(kind,),
            kwargs={"folded": False},
            help=f"Open the {name} again.",
        )
        st.button(
            f"✕ {spoken(f'Close the {name}')}",
            key=f"guide_close_{kind}",
            help=f"Close the {name}",
            on_click=_leave,
            args=(guide,),
        )
        embed_html_iframe(_guide_drag_script(kind), height=0)


#: The card's title is its handle; the fold button sits in the corner, left of
#: the sample guide's ✕ where there is one. The folded tab is a fixed pill.
_GUIDE_MOVE_CSS = """
.st-key-tour_card h2 { cursor: move; -webkit-user-select: none; user-select: none; }
[class*="st-key-guide_fold_"] {
    position: absolute;
    top: 0.6rem;
    right: 0.5rem;
    width: auto;
    z-index: 1;
}
.st-key-tour_card:has(.st-key-tour_sp_close) [class*="st-key-guide_fold_"] {
    right: 2.3rem;
}
.st-key-tour_card:has(.st-key-tour_sp_close) h2 { padding-right: 3.6rem !important; }
[class*="st-key-guide_fold_"] button {
    border: none !important;
    background: transparent !important;
    box-shadow: none !important;
    min-height: 0 !important;
    padding: 0.05rem 0.4rem !important;
    font-size: 1.05rem;
    line-height: 1;
    opacity: 0.6;
}
[class*="st-key-guide_fold_"] button:hover { opacity: 1; }
[class*="st-key-guide_fold_"] button:focus-visible {
    opacity: 1;
    outline: 2px solid var(--sps-accent);
    outline-offset: 1px;
}
[class*="st-key-guide_pill_"] {
    position: fixed;
    bottom: 1.25rem;
    right: 1.25rem;
    z-index: 999995;
    width: auto;
    padding: 0.35rem 0.5rem 0.35rem 0.85rem;
    border-radius: 999px;
    box-shadow: 0 6px 24px rgba(0, 0, 0, 0.3);
    cursor: move;
    -webkit-user-select: none; user-select: none;
}
[class*="st-key-guide_pill_"] p { margin: 0; font-size: 0.88rem; white-space: nowrap; }
[class*="st-key-guide_pill_"] button { min-height: 1.8rem; padding: 0 0.6rem; }
/* The folded guide has a close button beside Open. */
[class*="st-key-guide_close_"] button {
    border: none !important;
    background: transparent !important;
    box-shadow: none !important;
    padding: 0 0.35rem !important;
    opacity: 0.6;
}
[class*="st-key-guide_close_"] button:hover { opacity: 1; }
[class*="st-key-guide_close_"] button:focus-visible {
    opacity: 1;
    outline: 2px solid var(--sps-accent);
    outline-offset: 1px;
}
/* The drag script's carrier: out of the tab's row, still loaded. */
[class*="st-key-guide_pill_"] [data-testid="stElementContainer"]:has(iframe) {
    position: absolute;
    width: 0;
    height: 0;
    overflow: hidden;
}
"""

#: Drags the card by its title (the folded tab from anywhere but its button)
#: and puts it back where it was last left — in this tab's `sessionStorage`,
#: so a reload keeps it and a new tab starts where the card's CSS puts it.
#: Listens on the card's container, which survives a step change, rather than
#: on the title, which a new step's text can replace. ``transform: none``
#: un-centres the welcome card once it has been moved.
_GUIDE_DRAG_SCRIPT = """<script>
(function () {
  const doc = window.parent.document;
  const win = doc.defaultView;
  const KEY = "sps_guide_pos___KIND__";
  const PILL = ".st-key-guide_pill___KIND__";
  const SEL = ".st-key-tour_card, " + PILL;
  const place = (el, x, y) => {
    const r = el.getBoundingClientRect();
    x = Math.min(Math.max(0, x), Math.max(0, win.innerWidth - r.width));
    y = Math.min(Math.max(0, y), Math.max(0, win.innerHeight - r.height));
    el.style.left = x + "px";
    el.style.top = y + "px";
    el.style.right = "auto";
    el.style.bottom = "auto";
    el.style.transform = "none";
  };
  // A card being drawn is meant to be seen: drop a ✕'s instant-hide style
  // left from an earlier guide (a tutorial card draws no listener to do it).
  doc.getElementById("tour-instant-hide")?.remove();
  let tries = 0;
  (function wire() {
    const el = doc.querySelector(SEL);
    if (!el) {
      if (++tries < 30) setTimeout(wire, 100);
      return;
    }
    try {
      const saved = JSON.parse(win.sessionStorage.getItem(KEY) || "null");
      if (saved) place(el, saved[0], saved[1]);
    } catch (e) {}
    if (el.dataset.spsDrag) return;
    el.dataset.spsDrag = "1";
    el.addEventListener("keydown", (event) => {
      if (event.key !== "Escape" || event.defaultPrevented) return;
      const close = el.querySelector('.st-key-tour_sp_close button, .st-key-tutorial_exit button, ' +
        '.st-key-wizard_sp_exit button, .st-key-wizard_sp_done button, [class*="st-key-guide_close_"] button');
      if (close) {
        event.preventDefault();
        close.click();
      }
    });
    el.addEventListener("pointerdown", (ev) => {
      if (ev.button !== 0 || ev.target.closest("button, input, label, a")) return;
      if (!el.matches(PILL) && !ev.target.closest("h2")) return;
      const r = el.getBoundingClientRect();
      const dx = ev.clientX - r.left, dy = ev.clientY - r.top;
      const move = (e) => place(el, e.clientX - dx, e.clientY - dy);
      const up = () => {
        doc.removeEventListener("pointermove", move);
        doc.removeEventListener("pointerup", up);
        const r2 = el.getBoundingClientRect();
        try {
          win.sessionStorage.setItem(KEY, JSON.stringify([r2.left, r2.top]));
        } catch (e) {}
      };
      doc.addEventListener("pointermove", move);
      doc.addEventListener("pointerup", up);
      ev.preventDefault();
    });
  })();
})();
</script>"""


def _guide_drag_script(kind: str) -> str:
    """`_GUIDE_DRAG_SCRIPT` for the ``kind`` guide's card and tab."""
    return _GUIDE_DRAG_SCRIPT.replace("__KIND__", kind)


def _request_sample_exit(*, return_to_view: bool = True) -> None:
    st.session_state["_sample_exit"] = return_to_view


def restore_sample_on_rerun() -> None:
    """Restore the plot before widgets mount when the guide closed on the last run."""
    if "_sample_exit" in st.session_state:
        _exit_spotlight(return_to_view=st.session_state.pop("_sample_exit"))


def _data_location() -> dict[str, object]:
    """Remember the Data Management tab, its inspection panel and an open editor."""
    state = st.session_state
    return {
        DATA_WORKSPACE_KEY: state.get(DATA_WORKSPACE_REQUEST)
        or state.get(DATA_WORKSPACE_KEY, DATA_CURRENT),
        DATA_INSPECTION_KEY: state.get(DATA_INSPECTION_KEY, "Overview"),
        DATASET_EDITOR_OPEN_KEY: bool(state.get(DATASET_EDITOR_OPEN_KEY)),
    }


def _restore_guide_location(original: dict[str, object]) -> None:
    """Apply the user's settings through the same paths as their controls."""
    if CORPUS_SUBTAB in original:
        from .corpus_navigation import request_route

        request_route()
    for key, value in original.items():
        if key == DATA_WORKSPACE_KEY:
            # The tab may still belong to the previous page's widget tree.
            # The Data page consumes this request before mounting its tabs.
            st.session_state[DATA_WORKSPACE_REQUEST] = value
        else:
            st.session_state[key] = value


_CORPUS_KEYS = (CORPUS_SUBTAB, CORPUS_GROUP_BY, CORPUS_MEASURE)
_DATA_KEYS = (DATA_WORKSPACE_KEY, DATA_INSPECTION_KEY, DATASET_EDITOR_OPEN_KEY)


def _corpus_location() -> dict[str, object]:
    """The Corpus section, unit and measure the user had chosen."""
    return {k: st.session_state[k] for k in _CORPUS_KEYS if k in st.session_state}


def _exit_spotlight(*, return_to_view: bool = True) -> None:
    """Undo the sample guide's temporary plot choices and return to its caller."""
    state = st.session_state
    state["tour_mode"] = None
    state.pop("_sample_restart", None)
    original = state.pop(GUIDE_RETURN_KEY, {})
    if not return_to_view:
        for key in ("main_nav", *_CORPUS_KEYS, *_DATA_KEYS):
            original.pop(key, None)
    _restore_guide_location(original)


def _dismiss_listener_script(
    selector: str | None, exit_keys: tuple[str, ...], index: int
) -> str:
    """Hide the guide immediately while a busy app handles its close button.

    ``index`` is written into the text so each step draws the carrier afresh:
    Streamlit keeps a frame whose text did not change, and a button only a
    later step draws (the setup guide's Done) would go unwired."""
    outline_clear = (
        f"{selector} {{ outline: none !important; animation: none !important; }}"
        if selector
        else ""
    )
    hide_css = (
        '.st-key-tour_card, [class*="st-key-guide_pill_"] { display: none !important; } '
        + outline_clear
    )
    btn_selectors = [f".st-key-{k} button" for k in exit_keys]
    return f"""<script>
    (function () {{  // step {index}
        const doc = window.parent.document;
        doc.getElementById("tour-instant-hide")?.remove();  // clear stale hide
        const hide = () => {{
            const s = doc.createElement("style");
            s.id = "tour-instant-hide";
            s.textContent = {hide_css!r};
            doc.head.appendChild(s);
        }};
        let tries = 0;
        (function wire() {{
            const btns = {btn_selectors!r}
                .map((sel) => doc.querySelector(sel)).filter(Boolean);
            if (!btns.length) {{
                if (++tries < 20) setTimeout(wire, 100);
                return;
            }}
            btns.forEach((b) => {{
                if (b.dataset.tourHideWired) return;
                b.dataset.tourHideWired = "1";
                b.addEventListener("click", hide, {{ once: true }});
            }});
        }})();
    }})();
    </script>"""


def _highlight_css(selector: str, accent: str) -> str:
    """Outline the control named in the current guide step."""
    if not selector:
        return ""
    return f"""
{selector} {{
    outline: 3px solid {accent};
    outline-offset: 3px;
    border-radius: 0.5rem;
    animation: tour-pulse 1.6s ease-in-out infinite;
}}
@media (prefers-reduced-motion: reduce) {{
    {selector} {{ animation: none; }}
}}
@keyframes tour-pulse {{
    0%, 100% {{ box-shadow: 0 0 0 0 color-mix(in srgb, {accent} 50%, transparent); }}
    50% {{ box-shadow: 0 0 14px 7px color-mix(in srgb, {accent} 25%, transparent); }}
}}
"""


_CARD_OVER_POPOVER_CSS = ".st-key-tour_card { z-index: 1000070; }"


def _all_popover_triggers() -> str:
    """One selector matching every popover trigger the tour knows how to open.

    Derived from the steps themselves rather than listed, so a step that starts
    opening a second popover is closed again by the steps after it for free.
    """
    declared = {
        step.popover
        for guide in (SAMPLE_GUIDE, SETUP_GUIDE, *TUTORIALS)
        for step in guide.steps
    }
    return ", ".join(sorted(trigger for trigger in declared if trigger))


def _popover_script(trigger: str) -> str:
    """Open the popover this step points inside, and close the last step's.

    A closed Streamlit popover renders **no body**: the *narrow the pool* steps
    point at a container that only exists while the funnel is open, and with
    the funnel closed the spotlight would retry and then give up in silence —
    no highlight, no scroll, no error, and the card still advancing.

    Opening it is the one piece of state the tour touches, and it is chrome, not
    data: no widget inside is read or written, so the tutorial's promise that it
    "never changes a filter" holds. Clicking is gated on ``aria-expanded`` so a
    funnel the user already opened is left alone (a second click would close
    it), and every *other* trigger the tour opens is closed, so the panel from
    the previous step cannot sit over this step's target.
    """
    others = _all_popover_triggers()
    if not (trigger or others):
        return ""
    return f"""<script>
                (function () {{
                    const doc = window.parent.document;
                    const win = doc.defaultView;
                    const wanted = {trigger!r};
                    const all = {others!r};
                    // Only ever click a trigger that is really on screen.
                    // Streamlit keeps a 0x0 twin of the picker row in the DOM,
                    // so a plain querySelector can land on a button nobody can
                    // see — the same trap `_scroll_into_view_script` documents.
                    const visible = (el) => {{
                        const r = el.getBoundingClientRect();
                        if (!r.width || !r.height) return false;
                        const cs = win.getComputedStyle(el);
                        return cs.visibility !== "hidden" && cs.display !== "none";
                    }};
                    let tries = 0;
                    (function attempt() {{
                        if (wanted) {{
                            const target = [...doc.querySelectorAll(wanted)]
                                .find(visible);
                            if (!target) {{
                                // Riding out the first run, where the card
                                // streams to the browser well before the picker
                                // row it points at (see render_spotlight_tour).
                                if (++tries < 200) setTimeout(attempt, 150);
                                return;
                            }}
                            if (target.getAttribute("aria-expanded") !== "true") {{
                                target.click();
                            }}
                        }}
                        if (!all) return;
                        for (const other of doc.querySelectorAll(all)) {{
                            if (wanted && other.matches(wanted)) continue;
                            if (other.getAttribute("aria-expanded") === "true"
                                    && visible(other)) {{
                                other.click();
                            }}
                        }}
                    }})();
                }})();
                </script>"""


#: What covers the top of the page: Streamlit's fixed header, and the sticky
#: bar of the add-dataset wizard and of ✏️ Edit dataset (`styles.py` makes each
#: bar's `stLayoutWrapper` the sticky element).
_TOP_OVERLAYS = (
    '[data-testid="stHeader"], '
    '[data-testid="stLayoutWrapper"]:has(> .st-key-wiz_sticky_bar), '
    '[data-testid="stLayoutWrapper"]:has(> .st-key-dataset_editor_bar)'
)


def _scroll_into_view_script(selector: str) -> str:
    """Centre `selector`'s first *visible* match within its own scroller.

    Match the first visible element (inactive tab panels hold invisible duplicates), and scroll
    the nearest scrollable ancestor instead of calling `scrollIntoView` (which
    moves the document).

    Every step points at something in the page or on the nav bar, where
    ``findVisible()`` answers correctly on its own.

    The scroller's top is not all on screen: Streamlit's fixed header and the
    wizard's sticky bar (`_TOP_OVERLAYS`) cover it. Measured from the
    scroller's own top, the setup guide's part 2 would land under both — its
    title and first fields hidden, the card over what was left — so a target
    lands below them, and one taller than the room left is aligned by its top.
    """
    return f"""<script>
                (function () {{
                    const doc = window.parent.document;
                    const win = doc.defaultView;
                    const findVisible = () =>
                        [...doc.querySelectorAll({selector!r})].find((e) => {{
                            const r = e.getBoundingClientRect();
                            if (r.width === 0 || r.height === 0) return false;
                            const cs = win.getComputedStyle(e);
                            return cs.visibility !== "hidden" && cs.display !== "none";
                        }});
                    // Where the uncovered viewport starts: below the fixed
                    // header, and below a sticky bar where it rests (its `top`
                    // + height), whether or not it is stuck yet.
                    const coveredTo = () => {{
                        let bottom = 0;
                        for (const el of doc.querySelectorAll({_TOP_OVERLAYS!r})) {{
                            const r = el.getBoundingClientRect();
                            if (!r.width || !r.height) continue;
                            const cs = win.getComputedStyle(el);
                            if (cs.position === "fixed") {{
                                bottom = Math.max(bottom, r.bottom);
                            }} else if (cs.position === "sticky") {{
                                bottom = Math.max(
                                    bottom, (parseFloat(cs.top) || 0) + r.height);
                            }}
                        }}
                        return bottom;
                    }};
                    let tries = 0;
                    (function attempt() {{
                        const el = findVisible();
                        if (!el) {{
                            if (++tries < 20) setTimeout(attempt, 150);
                            return;
                        }}
                        for (let box = el.parentElement; box; box = box.parentElement) {{
                            const cs = win.getComputedStyle(box);
                            if (/(auto|scroll|overlay)/.test(cs.overflowY)
                                    && box.scrollHeight > box.clientHeight + 4) {{
                                const r = el.getBoundingClientRect();
                                const b = box.getBoundingClientRect();
                                const top = Math.max(b.top, coveredTo());
                                const room = b.top + box.clientHeight - top;
                                const slack = 8;
                                if (r.top >= top - slack
                                        && r.bottom <= top + room + slack) {{
                                    return;  // already visible within its scroller
                                }}
                                box.scrollTop += r.top - top
                                    - Math.max(0, (room - r.height) / 2);
                                return;
                            }}
                        }}
                    }})();
                }})();
                </script>"""


def _scroll_page_script(selector: str) -> str:
    """Scroll the page to `selector`'s first visible match once its view draws.

    A task guide's step may have just opened another view, which takes a full
    run to draw, so this waits for the target for up to 30 s.
    """
    return f"""<script>
                (function () {{
                    const doc = window.parent.document;
                    let tries = 0;
                    (function findAndScroll() {{
                        const el = [...doc.querySelectorAll({selector!r})].find((e) => {{
                            const r = e.getBoundingClientRect();
                            const s = window.getComputedStyle(e);
                            return r.width && r.height && s.display !== "none"
                                && s.visibility !== "hidden";
                        }});
                        if (!el) {{
                            if (++tries < 200) setTimeout(findAndScroll, 150);
                            return;
                        }}
                        el.scrollIntoView({{
                            behavior: doc.defaultView.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth",
                            block: "center"
                        }});
                    }})();
                }})();
                </script>"""


# A replay that was already open can be paused, finished, or mid-trial. Its
# iframe might be reused, so mounting a replay with autoplay would not alone
# replay that reading. Use the player's own controls once, as it becomes ready.
_RESTART_SAMPLE_SCRIPT = """<script>
(() => {
    const parentDoc = window.parent.document;
    const stage = ".st-key-tour_grp_plot iframe[tabindex='0']";
    let attempts = 0;
    function replay() {
        const frame = parentDoc.querySelector(stage);
        const bar = frame?.contentDocument?.querySelector('[data-sps-transport]');
        const play = bar?.querySelector('[data-name="play"]');
        const restart = bar?.querySelector('[data-name="restart"]');
        if (play && restart) {
            restart.click();
            play.click();
        } else if (++attempts < 200) {
            window.setTimeout(replay, 150);
        }
    }
    replay();
})();
</script>"""

#: Focus the setup guide's heading once its launching popover has closed.
_FOCUS_SETUP_GUIDE_SCRIPT = """<script>
    (() => {
        const doc = window.parent.document;
        let attempts = 0;
        function focusGuide() {
            const heading = doc.querySelector(".st-key-tour_card h2");
            const launch = doc.querySelector(".st-key-wizard_guide_replay button");
            if (heading && !launch?.checkVisibility()) {
                heading.tabIndex = -1;
                heading.focus({preventScroll: true});
            } else if (++attempts < 120) {
                window.requestAnimationFrame(focusGuide);
            }
        }
        window.requestAnimationFrame(focusGuide);
    })();
    </script>"""


#: The setup guide is a floating card over the wizard, dragged by its title to
#: wherever it covers nothing and folded to a small tab, like the welcome
#: tour's and the tutorials' cards. The page keeps room at its foot, so
#: whatever the card covers at the bottom can still be scrolled clear of it.
_WIZARD_GUIDE_PAGE_CSS = """
[data-testid="stMainBlockContainer"] { padding-bottom: 16rem !important; }
@media (max-width: 44rem) {
    .st-key-tour_card {
        position: relative !important; inset: auto !important; transform: none !important;
        width: 100% !important; max-width: 100% !important; max-height: 45dvh; overflow-y: auto;
    }
}
"""


@dataclass(frozen=True)
class _Card:
    """How a guide's card is labelled and keyed."""

    #: "the {name}" on the folded tab's Open and ✕, and on a corner ✕.
    name: str
    #: "Minimize the {fold_name}" on the — button.
    fold_name: str
    #: Prefix of the card's own buttons' keys: ``{keys}next``, ``{keys}done``….
    keys: str
    back: str = "Back"
    next: str = "Next"
    #: The footer's exit button; a card without one closes from a ✕ in its
    #: corner, and leaves Back out on its first step rather than disable it.
    exit: str = ""
    exit_on_last: bool = True
    #: Head the card with the guide's title, and each step's title under it.
    names_guide: bool = False
    #: The buttons whose click hides the card at once, before a busy app
    #: answers (`_dismiss_listener_script`), and whether the step's highlight
    #: goes with it.
    dismiss: tuple[str, ...] = ()
    dismiss_highlight: bool = False
    #: A flag arming the guide sets, and the script the card's next draw runs once.
    first_draw: tuple[str, str] = ("", "")
    page_css: str = ""


_CARDS = {
    GuideKind.TOUR: _Card(
        name="sample guide",
        fold_name="sample guide",
        keys="tour_sp_",
        dismiss=("tour_sp_done", "tour_sp_close"),
        dismiss_highlight=True,
        first_draw=("_sample_restart", _RESTART_SAMPLE_SCRIPT),
    ),
    GuideKind.TUTORIAL: _Card(
        name="guide",
        fold_name="tutorial",
        keys="tutorial_",
        exit="Exit",
        names_guide=True,
    ),
    GuideKind.WIZARD: _Card(
        name="setup guide",
        fold_name="setup guide",
        keys="wizard_sp_",
        back="← Back",
        next="Next →",
        exit="Close guide",
        exit_on_last=False,
        # A busy upload can finish after the user closes the guide.
        dismiss=("wizard_sp_exit", "wizard_sp_done"),
        first_draw=("_focus_setup_guide", _FOCUS_SETUP_GUIDE_SCRIPT),
        page_css=_WIZARD_GUIDE_PAGE_CSS,
    ),
}


# -----------------------------------------------------------------------------
# The engine: arm, move, draw and leave a guide
# -----------------------------------------------------------------------------

#: Where the sample and setup guides keep their step. Each task guide keeps its
#: own in ``tutorial_progress``, so a task resumes where it was left.
_STEP_KEYS = {GuideKind.TOUR: "tour_step", GuideKind.WIZARD: "wizard_guide_step"}

#: ``tour_mode`` while each guide runs. A task guide is named by
#: ``tutorial_active`` instead.
_TOUR_MODES = {
    GuideKind.TOUR: "spotlight",
    GuideKind.TUTORIAL: None,
    GuideKind.WIZARD: "wizard",
}


def _position(guide: Guide) -> int:
    """The step ``guide`` is on, clamped to the steps this build shows."""
    if guide.kind is GuideKind.TUTORIAL:
        stored = _tutorial_progress().get(guide.id, 0)
    else:
        stored = st.session_state.get(_STEP_KEYS[guide.kind], 0)
    return max(0, min(stored, len(steps_of(guide)) - 1))


def _go(guide: Guide, index: int) -> None:
    """Put ``guide`` on step ``index``, clamped, and open where that step is."""
    steps = steps_of(guide)
    index = max(0, min(index, len(steps) - 1))
    if guide.kind is GuideKind.TUTORIAL:
        _tutorial_progress()[guide.id] = index
    else:
        st.session_state[_STEP_KEYS[guide.kind]] = index
    surface = steps[index].surface
    if surface is not None:
        _open_surface(surface)


def _move(guide: Guide, delta: int) -> None:
    """Back (``-1``) or Next (``1``)."""
    _go(guide, _position(guide) + delta)


def _arm(guide: Guide, index: int) -> None:
    """Show ``guide``, unfolded, on step ``index``."""
    _go(guide, index)
    _set_guide_folded(guide.kind, folded=False)
    st.session_state["tour_mode"] = _TOUR_MODES[guide.kind]


def _leave(guide: Guide, *, done: bool = False) -> None:
    """End ``guide`` from its ✕, Exit, Done or folded tab."""
    match guide.kind:
        case GuideKind.TOUR:
            # Restored before the next run's widgets mount (`restore_sample_on_rerun`).
            _request_sample_exit()
        case GuideKind.TUTORIAL:
            if done:
                _tutorial_completed()[guide.id] = True
            _restore_tutorial_return()
        case GuideKind.WIZARD:
            # Only the card goes: the form beside it stays as it is.
            st.session_state["tour_mode"] = None
            return
        case _:
            assert_never(guide.kind)
    # The view behind the card changes, so the whole page redraws.
    st.session_state["_guide_navigation_requested"] = True


def _navigate_from_guide(action: Callable[[], None]) -> None:
    """Apply navigation in a widget callback, before any target widgets mount."""
    action()
    st.session_state["_guide_navigation_requested"] = True


def _rerun_after_guide_navigation() -> None:
    # A fragment can disappear as a result of its own callback (Exit or Done).
    # Its parent must still redraw the view, even if the button is gone.
    if st.session_state.pop("_guide_navigation_requested", False):
        st.rerun(scope="app")


def _tutorial_progress() -> dict[str, int]:
    return cast("dict[str, int]", st.session_state.setdefault("tutorial_progress", {}))


def _tutorial_completed() -> dict[str, bool]:
    return cast(
        "dict[str, bool]", st.session_state.setdefault("tutorial_completed", {})
    )


def _progress_text(steps: tuple[GuideStep, ...], index: int) -> str:
    """Where the guide is: "Step 2 of 3".

    A guide whose cards describe the add screen's parts counts in those parts
    ("2 · Data tables & column mapping" is part 2), not in cards: neither the
    overview card nor the closing Save card is a part, and a card count under a
    "2 ·" heading would contradict the parts the screen numbers.
    """
    n_parts = sum(1 for step in steps if step.part)
    if not n_parts:
        return f"Step {index + 1} of {len(steps)}"
    if steps[index].part:
        return f"Part {index} of {n_parts}"
    return "Last step · save" if index else f"Overview · {n_parts} parts"


def _style(css: str) -> None:
    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)


def _render_card(guide: Guide) -> None:
    """``guide``'s card on its current step, or the tab it is folded to.

    Folded, the tab alone: no highlight, and nothing scrolled. A step whose
    surface is not on screen offers to open it instead of spotlighting it.
    """
    card = _CARDS[guide.kind]
    steps = steps_of(guide)
    index = _position(guide)
    step = steps[index]
    progress = _progress_text(steps, index)
    if guide_folded(guide.kind):
        _style(_card_colors_css() + _GUIDE_MOVE_CSS + card.page_css)
        _render_guide_pill(guide, progress)
        return
    surface_open = step.surface is None or _surface_is_open(step.surface)
    selector = step.selector if surface_open else ""
    accent = st.get_option("theme.primaryColor") or "#1f77b4"
    over_popover = _CARD_OVER_POPOVER_CSS if step.popover else ""
    _style(
        _CARD_CSS
        + _card_colors_css()
        + _GUIDE_MOVE_CSS
        + card.page_css
        + over_popover
        + _highlight_css(selector, accent)
    )
    with _guide_card():
        _render_card_head(guide, step)
        st.markdown(step.body)
        if not surface_open:
            st.button(
                "Open this panel",
                key=f"{card.keys}open_surface",
                type="primary",
                width="stretch",
                on_click=_open_surface,
                args=(step.surface,),
            )
        st.progress((index + 1) / len(steps), text=progress)
        if guide.docs_url:
            st.markdown(f"[Read the guide online ↗]({guide.docs_url})")
        _render_footer(guide, index, len(steps))
        for script in _card_scripts(guide, step, index, selector):
            embed_html_iframe(script, height=0)


def _render_card_head(guide: Guide, step: GuideStep) -> None:
    """The card's title and the buttons pinned to its top-right corner: — to
    fold it, beside a ✕ on a card with no exit in its footer."""
    card = _CARDS[guide.kind]
    # <h2> for a valid heading outline; sized down via `.st-key-tour_card h2`.
    st.markdown(f"## {guide.title if card.names_guide else step.title}")
    if not card.exit:
        st.button(
            f"✕ {spoken(f'Close the {card.name}')}",
            key=f"{card.keys}close",
            wrap=True,
            help=f"Close the {card.name} and return to your work.",
            on_click=_leave,
            args=(guide,),
        )
    st.button(
        f"— {spoken(f'Minimize the {card.fold_name}')}",
        key=f"guide_fold_{guide.kind}",
        on_click=_set_guide_folded,
        args=(guide.kind,),
        kwargs={"folded": True},
        help=f"Minimize the {card.fold_name} to a small tab. Drag it by its title to move it.",
    )
    if card.names_guide:
        st.markdown(f"**{step.title}**")


def _render_footer(guide: Guide, index: int, n: int) -> None:
    """Back, the footer's exit where the card has one, then Next or Done."""
    card = _CARDS[guide.kind]
    last = index == n - 1
    width = "stretch" if card.exit else "content"
    columns = st.columns(3 if card.exit else 2)
    if index or card.exit:
        columns[0].button(
            card.back,
            key=f"{card.keys}back",
            disabled=index == 0,
            width=width,
            on_click=_move,
            args=(guide, -1),
        )
    if card.exit and (card.exit_on_last or not last):
        columns[1].button(
            card.exit,
            key=f"{card.keys}exit",
            width=width,
            on_click=_leave,
            args=(guide,),
        )
    if last:
        columns[-1].button(
            "Done",
            key=f"{card.keys}done",
            type="primary",
            width=width,
            on_click=_leave,
            args=(guide,),
            kwargs={"done": True},
        )
    else:
        columns[-1].button(
            card.next,
            key=f"{card.keys}next",
            type="primary",
            width=width,
            on_click=_move,
            args=(guide, 1),
        )


def _card_scripts(
    guide: Guide, step: GuideStep, index: int, selector: str
) -> list[str]:
    """The card's zero-height script carriers on step ``index``: drag, instant
    hide, the step's popover, scrolling to its target, and a one-off script
    after arming."""
    card = _CARDS[guide.kind]
    scripts = [_guide_drag_script(guide.kind)]
    if card.dismiss:
        outline = selector if card.dismiss_highlight else None
        scripts.append(_dismiss_listener_script(outline, card.dismiss, index))
    if step.surface is not None:
        scripts.append(_popover_script(step.popover))
    if selector:
        scroll = _scroll_page_script if step.surface else _scroll_into_view_script
        scripts.append(scroll(selector))
    flag, script = card.first_draw
    if flag and st.session_state.pop(flag, False):
        scripts.append(script)
    return [script for script in scripts if script]


# -----------------------------------------------------------------------------
# The sample replay
# -----------------------------------------------------------------------------


def _arm_tour() -> None:
    """Replay the selected bundled reading in its current interface mode."""
    if not sample_reading_available():
        return
    state = st.session_state
    if state.get("tutorial_active"):
        _restore_tutorial_return()
    view = state.get("main_nav", VIEW_SCANPATH)
    if state.get("tour_mode") != "spotlight":
        original = {"main_nav": view}
        if view == VIEW_CORPUS and CORPUS_SUBTAB in state:
            original.update(_corpus_location())
        elif view == VIEW_DATA:
            original.update(_data_location())
        state[GUIDE_RETURN_KEY] = original
    # This guide follows one reader's fixation markers, including when the
    # original view was a heatmap or a replay showing only saccades.
    desired = {
        SINGLE_ANIMATE: True,
        SINGLE_COMPARE_TOGGLE: False,
        "global_show_fixations": True,
        "global_autoplay": True,
    }
    for key, value in desired.items():
        previous = state.get(key, key in {"global_show_fixations", "global_autoplay"})
        if previous != value:
            state[GUIDE_RETURN_KEY].setdefault(key, previous)
            state[key] = value
    if state.get("_sample_invitation"):
        _dismiss_invitation()
    state["main_nav"] = VIEW_SCANPATH
    state["tour_seen"] = True
    state["_sample_restart"] = True
    _arm(SAMPLE_GUIDE, 0)


#: The first-visit notice's greeting, beside its Take a quick tour button.
SAMPLE_INVITATION_TEXT = (
    f"{ICONS['app']} **Welcome!** This is a reading from the sample data."
)


def maybe_show_welcome_tour(
    active_view: str | None = None, *, offer: bool = True
) -> None:
    """Offer the sample on a fresh demo visit, in the page beside the work.

    ``offer`` false (no dataset is open) keeps the first visit's offer for
    the first run that has a dataset to offer it over.
    """
    from ..dataio.persistence import session_was_restored

    state = st.session_state
    view = active_view or state.get("main_nav", VIEW_SCANPATH)
    if state.pop("_write_invitation_cookie", False):
        embed_html_iframe(
            f'<script>window.parent.document.cookie = "{TOUR_OPTOUT_COOKIE}=1; '
            f'max-age={_TOUR_OPTOUT_MAX_AGE}; path=/; SameSite=Lax";</script>',
            height=0,
        )
    if state.get("tour_mode") == "wizard" and not state.get("_show_upload_wizard"):
        _leave(SETUP_GUIDE)
    # Until the sample data is downloaded there is no sample reading to offer,
    # so the first visit's offer waits for it rather than being spent.
    if (
        offer
        and not state.get("tour_seen")
        and sample_store.sample_folder() is not None
    ):
        state["tour_seen"] = True
        if (
            view == VIEW_SCANPATH
            and not st.context.is_embedded
            and not ui_mode.has_link_params(st.query_params)
            and not session_was_restored(state)
            and not state.get("_tour_dismissed")
            and st.context.cookies.get(TOUR_OPTOUT_COOKIE) != "1"
            and sample_reading_available()
        ):
            state["_sample_invitation"] = True
    if view != VIEW_SCANPATH or not sample_reading_available():
        state.pop("_sample_invitation", None)
        if state.get("tour_mode") == "spotlight":
            _request_sample_exit(return_to_view=False)
            st.rerun(scope="app")
        return
    if state.get("tutorial_active"):
        state.pop("_sample_invitation", None)
    if not state.get("_sample_invitation"):
        return
    # A light notice, as wide as the page, like the app's other notices: a
    # greeting, the two ways forward, and a ✕ at the far end. Essentials
    # already plays the replay, so the first action names what it adds: the
    # guided tour of that replay.
    with st.container(
        key="sample_invitation",
        horizontal=True,
        vertical_alignment="center",
        gap="small",
    ):
        st.markdown(SAMPLE_INVITATION_TEXT, width="content")
        st.button(
            "Take a quick tour",
            key="sample_invitation_replay",
            icon=ICONS["tutorials"],
            type="primary",
            on_click=_arm_tour,
        )
        st.button(
            "Import my data",
            key="sample_invitation_import",
            icon=ICONS["upload"],
            on_click=_use_own_data,
        )
        st.space("stretch")
        st.button(
            spoken("Dismiss"),
            key="sample_invitation_dismiss",
            icon=ICONS["close"],
            type="tertiary",
            on_click=_dismiss_invitation,
        )


@st.fragment
@guarded()
def render_spotlight_tour() -> None:
    """The sample guide's card, beside the plot it points at."""
    _rerun_after_guide_navigation()
    if st.session_state.get("tour_mode") == "spotlight":
        _render_card(SAMPLE_GUIDE)


# -----------------------------------------------------------------------------
# Use-case tutorials
# -----------------------------------------------------------------------------


def build_tutorial_context(
    words: pd.DataFrame | None,
    fixations: pd.DataFrame | None,
    combos: pd.DataFrame | None,
) -> dict[str, object]:
    """The trial picker covers every table. Compare and Corpus require more."""
    import pandas as pd

    from scanpath_studio.analysis.aggregation import available_measures

    return {
        "n_trials": len(combos) if combos is not None else 0,
        # Dataset B has independent filters and includes the packaged sources.
        # A single A reading with fixations can be compared across datasets.
        "has_fixations": fixations is not None and not fixations.empty,
        # Only the Words table's own measures count.
        "has_word_measures": bool(
            words is not None
            and not words.empty
            and available_measures(words, pd.DataFrame(), per_word_only=True)
        ),
    }


def tutorial_availability(
    tutorial: Guide,
    context: dict[str, object],
    *,
    needs_add_button: bool = False,
) -> tuple[bool, str]:
    """Whether this walkthrough can reach its controls in the current session."""
    if context.get("wizard_open"):
        return False, "Finish adding your dataset, or use Setup help in the form."
    if tutorial.id == "load_inspect":
        if needs_add_button and context.get("editor_open"):
            return False, (
                "In **Data Management → Current dataset**, save or cancel your open edit "
                "to use **Add dataset**."
            )
        return True, ""
    if tutorial.id == "compare_readings":
        return (
            bool(context.get("n_trials") and context.get("has_fixations")),
            "For the first reading, choose a dataset that contains fixations.",
        )
    if tutorial.id == "explore_corpus":
        return (
            bool(context.get("has_word_measures")),
            "To try this, map a reading measure in your Words table.",
        )
    return bool(context.get("n_trials")), "Open a dataset with at least one trial."


def filtered_reason(tutorial: Guide, context: dict[str, object]) -> str | None:
    """Say how to start a walkthrough that the trial filters rule out."""
    unfiltered = context.get("unfiltered")
    if not isinstance(unfiltered, dict) or tutorial_availability(tutorial, context)[0]:
        return None
    if not tutorial_availability(tutorial, unfiltered)[0]:
        return None
    if tutorial.id == "compare_readings":
        return "Widen the trial filters to include a reading with fixations."
    if tutorial.id == "explore_corpus":
        return "Widen the trial filters to include readings with a mapped word measure."
    return "Widen the trial filters to include at least one reading."


def _start_use_case(tutorial_id: str, *, restart: bool = False) -> None:
    """Start on the first unfinished step and remember where the guide was opened."""
    state = st.session_state
    tutorial = _TUTORIAL_BY_ID.get(tutorial_id)
    if (
        tutorial is None
        or not tutorial_availability(
            tutorial, state.get("_tutorial_context", {}), needs_add_button=True
        )[0]
    ):
        return
    if state.get("tour_mode") == "spotlight":
        _exit_spotlight()
    if state.get("tutorial_active"):
        _restore_tutorial_return()
    state[GUIDE_RETURN_KEY] = {
        "main_nav": state.get("main_nav", VIEW_SCANPATH),
        "single_subtab": _current_subtab(),
        **_corpus_location(),
        **_data_location(),
        UI_MODE: ui_mode.current_mode(),
    }
    if tutorial.requires_full:
        state[UI_MODE] = ui_mode.ADVANCED
    if _tutorial_completed().pop(tutorial_id, False) or restart:
        _tutorial_progress()[tutorial_id] = 0
    _arm(tutorial, _position(tutorial))
    state["tutorial_active"] = tutorial_id


def _restore_tutorial_return() -> None:
    """Leave from any step, including a paused guide, with the original view and mode."""
    location = st.session_state.pop(GUIDE_RETURN_KEY, {})
    _restore_guide_location(location)
    st.session_state["tutorial_active"] = None


def change_tutorial_mode(mode: str) -> None:
    """Honor an explicit mode change while the viewer follows a task."""
    active = _TUTORIAL_BY_ID.get(st.session_state.get("tutorial_active"))
    if active is None:
        return
    if active.requires_full and mode == ui_mode.SIMPLE:
        _restore_tutorial_return()
    else:
        st.session_state[GUIDE_RETURN_KEY][UI_MODE] = mode


def _open_surface(surface: Surface) -> None:
    """Open the view, tab and panel ``surface`` names, from a widget callback
    that runs before any of them mount; the page then redraws around the card."""
    state = st.session_state
    state["_guide_navigation_requested"] = True
    state["main_nav"] = surface.view
    if surface.subtab is not None:
        state["single_subtab"] = surface.subtab
    if surface.corpus_subtab is not None:
        from .corpus_navigation import request_route

        request_route()
        state[CORPUS_SUBTAB] = surface.corpus_subtab
    if surface.corpus_group_by is not None:
        state["corpus_group_by"] = surface.corpus_group_by
    if surface.view == VIEW_DATA:
        if surface.dataset_editor:
            state[DATASET_EDITOR_OPEN_KEY] = True
        elif surface.data_section == DATA_CURRENT or state.get(DATASET_EDITOR_OPEN_KEY):
            from .app import open_dataset_panel

            open_dataset_panel("Overview")
            # Going Back to Add files can leave the editor. Its normal leave
            # prompt keeps an unfinished edit on screen until the user decides.
            if state.get(DATASET_EDITOR_OPEN_KEY):
                return
        state[DATA_WORKSPACE_REQUEST] = surface.data_section


_KNOWN_VIEWS = (VIEW_SCANPATH, VIEW_CORPUS, VIEW_DATA)


def _surface_is_open(surface: Surface) -> bool:
    """Is the view (and subtab) ``surface`` names the one on screen?

    Each known view is compared as itself; only an unknown ``main_nav`` value
    counts as Scanpath. Folding the Data page into Scanpath would report a
    ``view=VIEW_DATA`` step "not open" *while the user stands on the Data
    page*, offering to open the panel they are looking at and withholding its
    spotlight.
    """
    state = st.session_state
    current_view = state.get("main_nav", VIEW_SCANPATH)
    if current_view not in _KNOWN_VIEWS:
        current_view = VIEW_SCANPATH
    if current_view != surface.view:
        return False
    if surface.view == VIEW_DATA and (
        state.get(DATA_WORKSPACE_KEY, DATA_CURRENT) != surface.data_section
        or (
            surface.data_section == DATA_CURRENT
            and not surface.dataset_editor
            and state.get(DATA_INSPECTION_KEY, "Overview") != "Overview"
        )
    ):
        return False
    # On the Data page, "which screen" is part of the answer — an
    # editor step is not open while the overview is showing, and vice versa.
    if (
        surface.view == VIEW_DATA
        and surface.data_section == DATA_CURRENT
        and bool(state.get(DATASET_EDITOR_OPEN_KEY)) != surface.dataset_editor
    ):
        return False
    if (
        surface.corpus_subtab is not None
        and state.get(CORPUS_SUBTAB, CorpusSection.OVERVIEW) != surface.corpus_subtab
    ):
        return False
    if (
        surface.corpus_group_by is not None
        and state.get("corpus_group_by") != surface.corpus_group_by
    ):
        return False
    return surface.subtab is None or _current_subtab() == surface.subtab


def _current_subtab() -> str:
    """The selected per-trial subtab, defaulting to the mode's first one."""
    first = SUBTAB_EXPORT if ui_mode.is_simple() else SUBTAB_ANNOTATIONS
    return str(st.session_state.get("single_subtab", first))


def maybe_show_tutorial_library() -> None:
    """Open Task guides after this run has resolved its dataset and filters."""
    if isinstance(dialogs.armed(), dialogs.TaskGuides):
        dialogs.close()
        _tutorial_library_dialog()


def stash_tutorial_context(context: dict[str, object]) -> None:
    """Save the small availability snapshot the guide fragments read."""
    context["editor_open"] = bool(st.session_state.get(DATASET_EDITOR_OPEN_KEY))
    st.session_state["_tutorial_context"] = context


@st.dialog(f"{ICONS['tutorials']} Task guides", width="medium")
@guarded()
def _tutorial_library_dialog() -> None:
    """Each row can be read locally, even when its walkthrough is unavailable."""
    _rerun_after_guide_navigation()
    context = st.session_state.get("_tutorial_context", {})
    st.markdown("Choose a task to read the steps or follow a walkthrough in the app.")
    _sample_tour_entry()
    for tutorial in TUTORIALS:
        _tutorial_entry(tutorial, context)


def _sample_tour_entry() -> None:
    available = sample_reading_available()
    title = f"{SAMPLE_GUIDE.title} · {SAMPLE_DATA_NAME}"
    with st.expander(title if available else f"{title} · Outline only"):
        if available:
            st.button(
                "Start tour",
                key="tutorial_start_welcome",
                type="primary",
                help="Replay the selected sample reading. Close the tour to return to your view.",
                on_click=_navigate_from_guide,
                args=(_arm_tour,),
            )
        else:
            st.caption(
                f"In **Scanpath View**, open **{SAMPLE_DATA_NAME}** and select a trial with fixations. "
                "For a trial with several screens, choose a screen with fixations."
            )
        st.markdown(
            "\n".join(
                f"{i}. **{step.title}**" for i, step in enumerate(SAMPLE_GUIDE.steps, 1)
            )
        )
        st.markdown(
            f"[Read the tour guide online ↗]({DOCS_URL}install/#replay-a-sample-reading)"
        )


def _tutorial_entry(tutorial: Guide, context: dict[str, object]) -> None:
    """Show progress and availability before asking the reader to open a task."""
    steps = steps_of(tutorial)
    available, reason = tutorial_availability(tutorial, context, needs_add_button=True)
    completed = bool(_tutorial_completed().get(tutorial.id))
    paused = not completed and tutorial.id in _tutorial_progress()
    title = tutorial.title
    if not available:
        title += " · Steps only"
    elif completed:
        title += " · Completed"
    elif paused:
        title += f" · {_progress_text(steps, _position(tutorial))}"
    elif tutorial.requires_full:
        title += " · Full mode"

    with st.expander(title):
        if available:
            _walkthrough_actions(tutorial, paused=paused, completed=completed)
        else:
            st.caption(filtered_reason(tutorial, context) or reason)
            if tutorial.requires_full:
                st.caption("Uses Full mode.")
        st.markdown("\n".join(f"{i}. {step.body}" for i, step in enumerate(steps, 1)))
        st.markdown(f"[Read the guide online ↗]({tutorial.docs_url})")


def _walkthrough_actions(tutorial: Guide, *, paused: bool, completed: bool) -> None:
    switch = tutorial.requires_full and ui_mode.is_simple()
    if paused:
        label = "Resume in Full" if switch else "Resume walkthrough"
    elif completed:
        label = "Start again in Full" if switch else "Start again"
    else:
        label = "Open in Full" if switch else "Show me in the app"

    with st.container(horizontal=True, vertical_alignment="center"):
        st.button(
            label,
            type="primary",
            key=f"tutorial_start_{tutorial.id}",
            help="Follow the steps on screen. Exit returns you to your starting view.",
            on_click=_navigate_from_guide,
            args=(partial(_start_use_case, tutorial.id),),
        )
        if paused and _position(tutorial) > 0:
            st.button(
                "Restart in Full" if switch else "Restart walkthrough",
                key=f"tutorial_restart_{tutorial.id}",
                help="Start at step 1 instead of resuming at your saved step.",
                on_click=_navigate_from_guide,
                args=(partial(_start_use_case, tutorial.id, restart=True),),
            )
    if switch:
        st.caption("This walkthrough switches to Full. Exit returns you to Essentials.")


@st.fragment
@guarded()
def render_use_case_tutorial() -> None:
    """Render the active guide and return to its launching view on Exit or Done."""
    _rerun_after_guide_navigation()
    tutorial = _TUTORIAL_BY_ID.get(st.session_state.get("tutorial_active"))
    if tutorial is None:
        return
    context = st.session_state.get("_tutorial_context") or {}
    available, reason = tutorial_availability(
        tutorial, context, needs_add_button=_position(tutorial) == 0
    )
    if available:
        _render_card(tutorial)
        return
    st.info(
        f"**{tutorial.title}** is paused. {filtered_reason(tutorial, context) or reason}"
    )
    st.button("Exit guide", key="tutorial_exit", on_click=_leave, args=(tutorial,))


# -----------------------------------------------------------------------------
# On-demand guide to the Add dataset wizard
# -----------------------------------------------------------------------------


def _arm_wizard_guide() -> None:
    """Open the optional setup guide at its first step."""
    st.session_state[WIZARD_HELP_KEY] = False
    st.session_state["_focus_setup_guide"] = True
    _arm(SETUP_GUIDE, 0)


@st.fragment
@guarded()
def render_spotlight_wizard_guide() -> None:
    """Show the requested setup step alongside the editable form."""
    if st.session_state.get("tour_mode") == "wizard":
        _render_card(SETUP_GUIDE)


def render_wizard_guide_button(host: DeltaGenerator | ModuleType) -> None:
    """A button inside the wizard that (re)opens the setup guide from step 1.

    ``host`` is a container, or the ``streamlit`` module itself to draw inside
    the caller's ``with`` block."""
    cast("DeltaGenerator", host).button(
        "Show setup guide",
        key="wizard_guide_replay",
        icon=ICONS["help"],
        # A menu row in the wizard's *Setup help* popover, matching the
        # documentation link beneath it.
        type="tertiary",
        help="Walk through the dataset setup, step by step.",
        on_click=_arm_wizard_guide,
    )
