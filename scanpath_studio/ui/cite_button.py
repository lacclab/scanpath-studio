"""The **Cite** popover shared by the export and sharing controls.

One popover with what a reader of the file needs to credit it: a sentence for a
figure caption, the APA reference, the BibTeX entry, and ``.bib`` / ``.ris``
files for a citation manager. When the trials come from a public corpus
(`corpora.citation_key` on the session's dataset), the corpus is cited alongside.

Nothing in it reruns the app: the entries are code blocks with Streamlit's own
copy button, and the two downloads pass ``on_click="ignore"``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import streamlit as st

from ..dataio import dataset_credit
from ..dataio.corpora import CITATIONS
from ..shared.icons import ICONS

if TYPE_CHECKING:
    from types import ModuleType

    from streamlit.delta_generator import DeltaGenerator


def render_cite_button(
    host: DeltaGenerator | ModuleType, *, key: str, what: str = "this figure"
) -> None:
    """Draw the **Cite** popover in ``host``; ``key`` keeps its two download
    buttons apart from another Cite button's on the same page, and ``what``
    names the thing being cited in its first line."""
    refs = dataset_credit.references(st.session_state)
    with host.popover(
        "Cite",
        icon=ICONS["cite"],
        help=f"How to credit Scanpath Studio when you use {what}.",
        width="content",
    ):
        names = [
            CITATIONS[ref["corpus"]].name
            if ref.get("corpus")
            else (ref["fields"].get("title") or ref["name"])
            for ref in refs
        ]
        data = " and " + " and ".join(names) if names else ""
        st.markdown(
            f"Using {what} in a paper, a poster or a talk? Please cite "
            f"Scanpath Studio{data}. The export bundle includes the references in CITATION.bib."
        )
        st.caption("Figure credit")
        st.code(
            dataset_credit.cited_text("credit", refs), language=None, wrap_lines=True
        )
        st.caption("APA")
        st.code(dataset_credit.cited_text("apa", refs), language=None, wrap_lines=True)
        st.caption("BibTeX")
        st.code(dataset_credit.cited_text("bibtex", refs), language="bibtex")
        row = st.container(horizontal=True)
        row.download_button(
            "BibTeX (.bib)",
            data=dataset_credit.cited_text("bibtex", refs) + "\n",
            file_name="scanpath_studio.bib",
            mime="application/x-bibtex",
            icon=ICONS["download"],
            key=f"{key}_cite_bib",
            on_click="ignore",
        )
        row.download_button(
            "RIS (.ris)",
            data=dataset_credit.cited_text("ris", refs) + "\n",
            file_name="scanpath_studio.ris",
            mime="application/x-research-info-systems",
            icon=ICONS["download"],
            key=f"{key}_cite_ris",
            on_click="ignore",
            help="For Zotero, Mendeley or EndNote.",
        )
