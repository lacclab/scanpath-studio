"""Title and caption each have their own switch, and a link carries each one
on its own."""

from __future__ import annotations

import pytest
from streamlit.testing.v1 import AppTest

from tests.conftest import APP_SCRIPT


def _open(**params) -> AppTest:
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.query_params["source"] = "demo"
    for key, value in params.items():
        at.query_params[key] = value
    at.run()
    assert not at.exception, [e.message for e in at.exception]
    return at


@pytest.mark.timeout(240)
def test_each_switch_rides_the_link_on_its_own():
    at = _open(show_title="1", title_pattern="T")
    assert at.session_state["global_show_title"] is True
    assert at.session_state["global_show_caption"] is False


def _labels_popover_app() -> None:
    import streamlit as st

    from scanpath_studio.ui import controls

    for key, value in {
        "global_show_title": True,
        "global_show_caption": False,
        "global_title_pattern": "{participant_id} / {trial_id}",
        "global_caption_pattern": "",
    }.items():
        st.session_state.setdefault(key, value)
    labels = controls._plot_menu(
        st, "Labels", icon=":material/title:", slug="labels", lazy=True
    )
    controls._draw_labels_popover(
        fix_range_fixations=st.session_state["_fixations"],
        labels=labels,
        title_fields=None,
        words=None,
    )


@pytest.mark.parametrize(
    "fixations",
    [
        {"participant_id": ["p7"], "trial_id": ["t3"]},
        {"participant_id": [], "trial_id": []},
        {"x": [1.0]},
        None,
    ],
    ids=["one-trial", "empty", "no-id-columns", "none"],
)
def test_the_title_preview_reads_ids_off_the_fixations_without_a_fields_function(
    fixations,
):
    """Without `title_fields`, the open popover reads the trial's ids off the
    fixations it was handed, whatever shape they come in."""
    import pandas as pd

    at = AppTest.from_function(_labels_popover_app, default_timeout=60)
    at.session_state["_fixations"] = (
        None if fixations is None else pd.DataFrame(fixations)
    )
    at.session_state["plot_menu_labels"] = True
    at.run()
    assert not at.exception, [e.message for e in at.exception]
    if fixations and fixations.get("participant_id") == ["p7"]:
        shown = [*(m.value for m in at.markdown), *(c.value for c in at.caption)]
        assert "Title preview — **p7 / t3**" in shown
