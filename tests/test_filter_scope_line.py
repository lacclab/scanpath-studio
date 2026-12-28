"""The Scanpath view says when trial filters narrow its pool, and undoes them."""

from __future__ import annotations

import pytest

from scanpath_studio.shared.icons import md_literal
from scanpath_studio.ui.analysis_pool import funnel_state_css
from tests.conftest import APP_SCRIPT, editor_key, pin_view

streamlit_testing = pytest.importorskip("streamlit.testing.v1")


def _scope(at) -> list[str]:
    return [c.value for c in at.caption if "**Filtered:**" in c.value]


def test_funnel_css_marks_only_an_active_filter():
    assert "iconpop_filter_trials" in funnel_state_css(active=True)
    assert "::after" in funnel_state_css(active=True)
    # Still a style block when off, so the funnel's cell keeps its elements.
    assert funnel_state_css(active=False) == "<style></style>"


@pytest.mark.timeout(240)
def test_scanpath_view_names_active_filters_and_clears_them():
    at = streamlit_testing.AppTest.from_file(APP_SCRIPT)
    at.run(timeout=90)
    pin_view(at, "Scanpath")
    at.run(timeout=90)
    assert not at.exception, at.exception
    assert not _scope(at)
    assert "trial_filter_scope_clear" not in {b.key for b in at.button}

    # Through the widget, whose callback publishes the filter for this run.
    at.multiselect(key=editor_key(at, "filter_participants")).set_value(["l7_183"]).run(
        timeout=90
    )
    assert not at.exception, at.exception
    (line,) = _scope(at)
    assert "12 of 36 trials" in line
    assert md_literal("Participant: l7_183") in line

    stale = at.multiselect(key=editor_key(at, "filter_participants"))._widget_state
    at.button(key="trial_filter_scope_clear").click()
    at.run(timeout=90)
    assert not at.exception, at.exception
    assert not _scope(at)
    assert at.session_state["_trial_filters"].select_params()[0] is None

    from streamlit.proto.WidgetStates_pb2 import WidgetStates

    at._run(WidgetStates(widgets=[*at._tree.get_widget_states().widgets, stale]))
    assert not at.exception, at.exception
    assert not _scope(at)
    assert at.multiselect(key=editor_key(at, "filter_participants")).value == []
    assert at.session_state["_trial_filters"].select_params()[0] is None


@pytest.mark.timeout(240)
def test_empty_annotations_open_the_scanpath_annotations_subtab():
    from scanpath_studio.shared.constants import (
        DATA_INSPECTION_KEY,
        SUBTAB_ANNOTATIONS,
        VIEW_SCANPATH,
    )
    from tests.conftest import pin_data_view

    at = streamlit_testing.AppTest.from_file(APP_SCRIPT)
    at.run(timeout=90)
    pin_data_view(at)
    at.session_state[DATA_INSPECTION_KEY] = "Annotations"
    at.run(timeout=90)
    assert not at.exception, at.exception
    at.button(key="annotations_empty_open").click().run(timeout=90)
    assert not at.exception, at.exception
    assert at.session_state["main_nav"] == VIEW_SCANPATH
    assert at.session_state["single_subtab"] == SUBTAB_ANNOTATIONS


@pytest.mark.timeout(240)
def test_an_open_the_filters_hide_offers_to_clear_them_and_open():
    from scanpath_studio import api
    from scanpath_studio.ui.url_state import PENDING_TRIAL_KEY

    _, fixations = api.load_sample_data(names="canonical")
    other = fixations[fixations["participant_id"] != "l7_183"].iloc[0]
    at = streamlit_testing.AppTest.from_file(APP_SCRIPT)
    pin_view(at, "Scanpath")
    at.run(timeout=90)
    at.multiselect(key=editor_key(at, "filter_participants")).set_value(["l7_183"]).run(
        timeout=90
    )
    at.session_state[PENDING_TRIAL_KEY] = {
        "participant_id": str(other["participant_id"]),
        "trial_id": str(other["trial_id"]),
        "screen_id": None,
    }
    at.run(timeout=90)
    assert not at.exception, at.exception
    assert any(
        "is hidden by the trial filters" in warning.value for warning in at.warning
    )
    at.button(key="trial_miss_clear_open").click().run(timeout=90)
    assert not at.exception, at.exception
    assert not _scope(at)
    opened = at.session_state["single_trial_id"]
    assert str(other["participant_id"]) in opened
    assert str(other["trial_id"]) in opened
    assert not at.warning or all(
        "hidden by the trial filters" not in warning.value for warning in at.warning
    )
