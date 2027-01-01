"""Local troubleshooting answers and the project's GitHub support routes."""

from __future__ import annotations

import platform

import streamlit as st

from scanpath_studio.dataio import persistence
from scanpath_studio.shared.build_info import INSTALL_KINDS, build_info, install_kind
from scanpath_studio.shared.constants import CITATION, drift_correction_enabled
from scanpath_studio.shared.icons import ICONS
from scanpath_studio.ui.crash_report import guarded


def _storage_answer() -> str:
    """Describe this session's recovery state and the relevant next action."""
    local = persistence.server_bound_to_loopback()
    location = (
        "Your files are processed on this computer."
        if local
        else "Your files are processed on this server. Use the desktop app to keep uploads on your computer."
    )
    saving = persistence.persistence_enabled(str(st.context.url or ""))
    backups = (
        "Keep your original files. Before refreshing, export annotations from "
        "**Data Management → Current dataset → Annotations** and plot settings from "
        "**Scanpath → Share → Settings file**."
    )
    if not saving:
        recovery = f"Uploads stay in memory for this session. {backups}"
    elif st.session_state.get(persistence.SAVE_CONFLICT_KEY) or st.session_state.get(
        persistence.SAVE_FAILED_KEY
    ):
        recovery = f"The app couldn’t update the recovery copy. Your unsaved edits are still in this tab. {backups}"
    elif persistence.persistence_paused(st.session_state):
        recovery = f"Recovery saving is paused for this session. {backups} Reload to retry the saved copy."
    else:
        recovery = (
            "A recovery copy keeps your datasets, settings and annotations between visits. "
            "In **Data Management → Dataset library**, open **Storage settings → "
            "Clear saved session…** to remove it."
        )
    return f"{location} {recovery}"


def troubleshooting_items() -> list[tuple[str, str]]:
    """Short answers available offline, with links into this edition's documentation."""
    docs = build_info().docs_url
    items = [
        (
            "The fixations don’t line up with the words.",
            "Check that the Words and Fixations tables describe the same trial and "
            "screen, with coordinates in pixels measured from the same origin. "
            "Correct any offset or scale difference in the source files before importing "
            "again. If only the figure’s framing is wrong, check **Screen** under "
            "**Data Management → Current dataset → Edit dataset → Recording setup**. "
            f"[Files and units]({docs}guides/loading-data/#tables)",
        ),
        (
            "An imported column is mapped to the wrong field.",
            "Open **Data Management → Current dataset → Edit dataset**. Under "
            "**Data tables & column mapping**, choose the right column and save your "
            "changes. The editor can usually show columns you skipped during import. "
            "If the column is missing from the list, import the original files under "
            "a new dataset name.",
        ),
        (
            "Corpus Analysis shows no reading measures.",
            "Check which dataset and trials are selected. Word summaries need a Words "
            "table with a per-word measure such as first fixation duration. "
            "Participant fixation charts can use the Fixations table alone. For an "
            "imported dataset, open **Data Management → Current dataset → Edit dataset** "
            "and map that column under **Words → Reading measures**. "
            f"[Reading measures]({docs}guides/loading-data/#reading-measures)",
        ),
        (
            "My coauthor can’t open my shared view.",
            "Links carry settings. Sample data and available public corpora open directly. "
            "For uploads, use **Download setup file** in **Data Management → Current "
            "dataset → Edit dataset**. Send it with the data files. Your coauthor "
            "uses **Add dataset → Import files → Start from → A setup file**, imports "
            "under the name in the link and reopens it at their app’s address. "
            f"[Sharing a view]({docs}guides/scanpath-visualization/controls/#under-the-plot)",
        ),
        (
            "Where is my data stored? Will it survive a refresh?",
            f"{_storage_answer()} [Privacy and storage]({docs}about/#privacy)",
        ),
        (
            "A PDF, image bundle or video won’t export.",
            "These exports need Chrome, Chromium or Edge on the computer running "
            "Scanpath Studio. Install one locally or ask the server administrator. "
            "For a figure you can save now, choose **HTML** or use **PNG** or **SVG** "
            "under the current plot. "
            f"[Export troubleshooting]({docs}faq/#export-fails)",
        ),
    ]
    if drift_correction_enabled():
        items.append(
            (
                "What does drift correction change?",
                "In Full mode, **Fixations → Drift correction** moves the displayed "
                "fixations to their estimated text lines. Your table keeps the recorded "
                "coordinates. Open **Line assignment** to compare the ten methods from "
                "Carr et al. (2021).",
            )
        )
    return items


def environment_details() -> str:
    """Version and system details the user can copy into a bug report."""
    from scanpath_studio import __version__

    where = "this computer" if persistence.server_bound_to_loopback() else "a server"
    kind = install_kind()
    return "\n".join(
        (
            f"Scanpath Studio {__version__}",
            f"Installed with: {INSTALL_KINDS.get(kind, kind)}",
            f"Running on: {where}",
            f"OS: {platform.platform(terse=True)} ({platform.machine()})",
            f"Python {platform.python_version()} · Streamlit {st.__version__}",
        )
    )


@st.dialog(f"{ICONS['feedback']} Troubleshooting & feedback", width="medium")
@guarded()
def feedback_dialog() -> None:
    # The button is true for one dialog run. Back shows the answers again
    # without storing a report or reopening it on the next Help visit.
    if st.session_state.get("help_report_bug"):
        _bug_report()
        return

    st.markdown("Choose a problem to see what to try. These answers work offline.")
    for problem, answer in troubleshooting_items():
        with st.expander(problem):
            st.markdown(answer)

    st.markdown("**Contact the project on GitHub**")
    with st.container(horizontal=True, gap="small"):
        st.link_button(
            "Ask a question ↗",
            CITATION["questions_url"],
            help="Browse existing questions or ask one in GitHub Discussions.",
        )
        st.button(
            "Report a bug",
            key="help_report_bug",
            help="Review the details you can include before opening GitHub.",
        )
        st.link_button(
            "Suggest an improvement ↗",
            CITATION["ideas_url"],
            help="Start a discussion in the Ideas section on GitHub.",
        )


def _bug_report() -> None:
    st.markdown("**Prepare a bug report**")
    st.markdown(
        "Describe what you did, what you expected and what happened instead. "
        "Copy the details below into the **Background** section on GitHub."
    )
    st.code(environment_details(), language=None, wrap_lines=True)
    st.caption(
        "GitHub issues are public. Leave out participant IDs and private data. "
        "The app doesn’t send these details to GitHub."
    )
    with st.container(horizontal=True):
        st.link_button(
            "Open bug report on GitHub ↗",
            CITATION["bug_report_url"],
            type="primary",
            help="Open the issue template in a new tab. Paste the details there.",
        )
        st.button("Back to answers", key="help_back_to_answers")
