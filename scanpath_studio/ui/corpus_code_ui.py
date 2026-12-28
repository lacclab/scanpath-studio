"""Code for the chart immediately above this panel."""

from __future__ import annotations

from functools import partial

import streamlit as st

from ..figures.corpus_code import Chart, chart_archive


def render(chart: Chart, *, key: str) -> None:
    """Only prepare the chart inputs when someone asks for the code."""
    with st.expander(
        "Code for this chart", key=f"corpus_code_{key}", on_change="rerun"
    ) as panel:
        if not panel.open:
            return
        filename, payload = chart.download_input()
        code = chart.code(filename)
        st.caption(
            "Unzip the files and run either script in that folder, or save just the data "
            "alongside the code you copy. Both scripts redraw the chart from the saved values. "
            "Check the files for participant IDs and text before sharing."
        )
        with st.container(horizontal=True, vertical_alignment="center"):
            st.download_button(
                "Download code and data (.zip)",
                partial(chart_archive, filename, payload, code),
                file_name=filename.removesuffix(".parquet") + ".zip",
                mime="application/zip",
                key=f"corpus_scripts_{key}",
                on_click="ignore",
            )
            st.download_button(
                "Data only (.parquet)",
                payload,
                file_name=filename,
                mime="application/octet-stream",
                key=f"corpus_data_{key}",
                on_click="ignore",
            )
            language = st.segmented_control(
                "Code language",
                ["Python", "CLI"],
                default="Python",
                key=f"corpus_language_{key}",
                label_visibility="collapsed",
            )
        python = language != "CLI"
        snippet = code.python if python else code.cli
        st.code(snippet, language="python" if python else "bash")
