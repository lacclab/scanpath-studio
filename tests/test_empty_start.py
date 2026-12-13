"""A copy on the user's own computer opens with no dataset; a hosted one opens
the default dataset. A link or a restored session opens what it names."""

from __future__ import annotations

import pytest
from streamlit.testing.v1 import AppTest

from scanpath_studio import persistence
from scanpath_studio.constants import (
    _VIEW_CORPUS,
    _VIEW_DATA,
    _VIEW_SCANPATH,
    AUTHOR_CHOICE,
    DATA_LIBRARY,
    DATA_WORKSPACE_KEY,
    DEMO_CHOICE,
    EXAMPLE_CHOICE,
    NO_DATASET_CHOICE,
)
from scanpath_studio.empty_start import OPEN_EMPTY_ENV, opens_empty
from tests.conftest import APP_SCRIPT, pin_data_view, pin_view

pytestmark = pytest.mark.timeout(240)

PANEL_BUTTONS = {
    "open_recordings_import",
    "open_recordings_draw",
    "open_recordings_example",
    "open_recordings_sample",
    "open_recordings_library",
}


@pytest.fixture
def desktop(monkeypatch):
    """A copy served on loopback alone, as the desktop app and
    ``scanpath-studio`` serve it."""
    monkeypatch.delenv(OPEN_EMPTY_ENV, raising=False)
    monkeypatch.setattr(persistence, "server_bound_to_loopback", lambda: True)


@pytest.fixture
def forced(monkeypatch):
    monkeypatch.setenv(OPEN_EMPTY_ENV, "1")


def _run(at: AppTest) -> AppTest:
    at.run()
    assert not at.exception, at.exception
    return at


def _fresh(**params: str) -> AppTest:
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.query_params.update(params)
    return _run(at)


def _keys(at: AppTest) -> set[str]:
    return {b.key for b in at.button}


def _shows_panel(at: AppTest) -> bool:
    return PANEL_BUTTONS <= _keys(at)


def _text(at: AppTest) -> str:
    return "\n".join(m.value for m in at.markdown)


class TestWhoOpensEmpty:
    def test_a_copy_on_loopback_with_its_folders_opens_empty(self, desktop):
        assert opens_empty()

    def test_a_server_others_can_reach_opens_the_default(self, monkeypatch):
        monkeypatch.delenv(OPEN_EMPTY_ENV, raising=False)
        assert not opens_empty()

    def test_a_loopback_server_with_its_folders_off_is_hosted(
        self, desktop, monkeypatch
    ):
        monkeypatch.setenv("SCANPATH_LOCAL_FS", "0")
        assert not opens_empty()

    @pytest.mark.parametrize(("value", "expected"), [("1", True), ("0", False)])
    def test_the_variable_decides_when_set(self, desktop, monkeypatch, value, expected):
        monkeypatch.setenv(OPEN_EMPTY_ENV, value)
        assert opens_empty() is expected


class TestFirstVisit:
    def test_the_desktop_opens_on_open_your_recordings(self, desktop):
        at = _fresh()
        assert at.session_state["data_source_choice"] == NO_DATASET_CHOICE
        assert _shows_panel(at)
        assert "Open your recordings" in _text(at)
        # No selector row, rail or figure, and nothing loaded.
        assert not any(s.key == "data_source_picker" for s in at.selectbox)
        assert not at.get("plotly_chart")
        assert "single_trial_id" not in at.session_state
        # Nothing to tour yet, and the first visit's offer is kept for later.
        assert "sample_invitation_replay" not in _keys(at)
        assert "tour_seen" not in at.session_state

    def test_a_rerun_stays_empty(self, forced):
        at = _run(_fresh())
        assert at.session_state["data_source_choice"] == NO_DATASET_CHOICE
        assert _shows_panel(at)

    def test_a_hosted_copy_opens_the_default_dataset(self):
        at = _fresh()
        assert at.session_state["data_source_choice"] in (DEMO_CHOICE, EXAMPLE_CHOICE)
        assert not _shows_panel(at)
        assert at.selectbox(key="data_source_picker")

    @pytest.mark.parametrize(("source", "choice"), [("example", EXAMPLE_CHOICE)])
    def test_a_link_opens_what_it_names(self, desktop, source, choice):
        at = _fresh(source=source)
        assert at.session_state["data_source_choice"] == choice
        assert not _shows_panel(at)

    def test_a_link_without_a_source_opens_the_default(self, forced):
        at = _fresh(trial_id="anything")
        assert at.session_state["data_source_choice"] != NO_DATASET_CHOICE

    def test_corpus_analysis_shows_the_same_panel(self, forced):
        at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
        pin_view(at, _VIEW_CORPUS)
        _run(at)
        assert _shows_panel(at)
        assert not at.get("plotly_chart")

    def test_data_management_says_no_dataset_is_open(self, forced):
        at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
        pin_data_view(at)
        _run(at)
        assert "No dataset open" in _text(at)
        assert not _shows_panel(at)
        # Add dataset still offers import and drawing.
        assert {"add_data_btn", "create_manual_scanpath_btn"} <= _keys(at)


class TestThePanelsWaysOut:
    def test_import_files_opens_the_wizard_and_cancel_comes_back(self, forced):
        at = _fresh()
        at.button(key="open_recordings_import").click()
        _run(at)
        assert at.session_state["_show_upload_wizard"] is True
        assert at.session_state["main_nav"] == _VIEW_DATA
        assert at.session_state["_prev_source"] == NO_DATASET_CHOICE
        at.button(key="cancel_add_data").click()
        _run(at)
        at.button(key="wizard_leave_discard").click()
        _run(at)
        assert at.session_state["data_source_choice"] == NO_DATASET_CHOICE
        assert not at.session_state["_show_upload_wizard"]

    def test_draw_a_scanpath_opens_the_canvas_and_cancel_comes_back(self, forced):
        at = _fresh()
        at.button(key="open_recordings_draw").click()
        _run(at)
        assert at.session_state["data_source_choice"] == AUTHOR_CHOICE
        assert "cancel_authoring" in _keys(at)
        at.button(key="cancel_authoring").click()
        _run(at)
        assert at.session_state["data_source_choice"] == NO_DATASET_CHOICE
        assert _shows_panel(at)

    def test_example_study_opens_it(self, forced):
        at = _fresh()
        at.button(key="open_recordings_example").click()
        _run(at)
        assert at.session_state["data_source_choice"] == EXAMPLE_CHOICE
        assert not _shows_panel(at)
        assert at.selectbox(key="data_source_picker").value == EXAMPLE_CHOICE

    def test_dataset_library_opens_it(self, forced):
        at = _fresh()
        at.button(key="open_recordings_library").click()
        _run(at)
        assert at.session_state["main_nav"] == _VIEW_DATA
        assert at.session_state[DATA_WORKSPACE_KEY] == DATA_LIBRARY

    def test_a_selection_that_is_gone_closes_rather_than_opening_an_example(
        self, forced
    ):
        at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
        at.session_state["data_source_choice"] = "A dataset that was removed"
        _run(at)
        assert at.session_state["data_source_choice"] == NO_DATASET_CHOICE
        assert _shows_panel(at)


def test_a_reload_restores_the_dataset_once_one_is_open(forced, monkeypatch):
    """The empty start is a first visit's: a session that opened a dataset
    reopens it, as the recovery cache restores any session."""
    monkeypatch.setenv(persistence.PERSIST_ENV_VAR, "1")
    at = _fresh()
    at.button(key="open_recordings_example").click()
    _run(at)
    pin_view(at, _VIEW_SCANPATH)
    _run(at)
    reloaded = _fresh()
    assert reloaded.session_state["data_source_choice"] == EXAMPLE_CHOICE
    assert not _shows_panel(reloaded)
