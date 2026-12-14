"""The Scanpath view says when trial filters narrow its pool, and undoes them."""

from __future__ import annotations

import pytest

from scanpath_studio.analysis_pool import funnel_state_css
from scanpath_studio.icons import md_literal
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
    assert "12 of 24 trials" in line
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
    from scanpath_studio.constants import (
        _VIEW_SCANPATH,
        DATA_INSPECTION_KEY,
        SUBTAB_ANNOTATIONS,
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
    assert at.session_state["main_nav"] == _VIEW_SCANPATH
    assert at.session_state["single_subtab"] == SUBTAB_ANNOTATIONS
