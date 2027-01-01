"""A copy on the user's own computer opens with no dataset; a hosted one opens
the default dataset. A link or a restored session opens what it names."""

from __future__ import annotations

import json

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from scanpath_studio import api
from scanpath_studio.dataio import persistence, sample_store
from scanpath_studio.shared.constants import (
    AUTHOR_CHOICE,
    DATA_LIBRARY,
    DATA_WORKSPACE_KEY,
    DEMO_CHOICE,
    NO_DATASET_CHOICE,
    SUBTAB_EXPORT,
    VIEW_CORPUS,
    VIEW_DATA,
    VIEW_SCANPATH,
    drift_correction_enabled,
)
from scanpath_studio.ui import app, dataset_registry, dialogs, ui_mode
from scanpath_studio.ui.empty_start import (
    OPEN_EMPTY_ENV,
    YOUR_DATASETS_SHOWN,
    opens_empty,
)
from scanpath_studio.ui.tabs import subtab_labels_for
from tests.conftest import (
    APP_SCRIPT,
    SUBTAB_KEY,
    keys_around,
    pin_data_view,
    pin_view,
)

pytestmark = pytest.mark.timeout(240)

PANEL_BUTTONS = {
    "open_recordings_import",
    "open_recordings_draw",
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


@pytest.fixture
def saving(monkeypatch, tmp_path):
    """Saving on, into a cache folder of the test's own."""
    root = tmp_path / "cache"
    monkeypatch.setenv(persistence.STATE_DIR_ENV_VAR, str(root))
    monkeypatch.setenv(persistence.PERSIST_ENV_VAR, "1")
    return root


@pytest.fixture
def confirm_inline(monkeypatch):
    """AppTest does not run an `st.dialog` body; drawn inline, the real
    Remove button can be clicked."""
    monkeypatch.setattr(
        app, "_delete_confirmation_dialog", app._delete_confirmation_dialog.__wrapped__
    )


def _upload(text: str) -> dict:
    words, fixations = api.build_authored_scanpath(text)
    return {
        "words": words.assign(participant_id="reader", trial_id="t1"),
        "fixations": fixations.assign(participant_id="reader", trial_id="t1"),
        "raw_gaze": pd.DataFrame(),
        "filter_fields": [],
        "composite_trial_columns": [],
    }


def _with_datasets(*names: str, **state) -> AppTest:
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.session_state["_datasets"] = {name: _upload(f"Read {name}") for name in names}
    for key, value in state.items():
        at.session_state[key] = value
    return _run(at)


def _remove(at: AppTest, token: str) -> None:
    """Data Management's Remove, through the confirmation's own button."""
    pin_data_view(at, section=DATA_LIBRARY)
    _run(at)
    at.session_state[dialogs.OPEN_DIALOG_KEY] = dialogs.RemoveDataset(token)
    _run(at)
    at.button(key="dataset_delete_confirm").click()
    _run(at)
    assert token not in at.session_state["_datasets"]


def _saved_session(root) -> dict:
    return json.loads((root / "manifest.json").read_text())["session"]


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


def _shows_the_scanpath_page_without_a_scanpath(at: AppTest) -> None:
    """The Scanpath page as it is with a dataset — the picker row and the
    Plot controls rail — with the panel where the figure stands."""
    picker = at.selectbox(key="data_source_picker")
    assert picker.value is None
    assert picker.placeholder == "No dataset open"
    assert at.button(key="open_data_tables_btn").disabled
    trial = at.selectbox(key="single_no_dataset_trial")
    assert trial.disabled and not trial.options
    assert at.button(key="single_no_dataset_prev_trial").disabled
    assert at.button(key="single_no_dataset_next_trial").disabled
    # The row's ⇅ 🔎 ✏️ and Essentials' ＋ More, each in its usual cell, and
    # the ◫ over the figure's corner.
    popovers = {p.key: p for p in at.get("popover")}
    for key, cell in (
        ("iconpop_sort_trial_single_no_dataset", "railbtn_single_sort"),
        ("iconpop_no_dataset_filter_trials", "adv_only_trial_filters"),
        ("iconpop_no_dataset_chip_fields", "adv_only_chip_fields"),
        ("iconpop_more_no_dataset_picker", "simple_only_picker_more"),
    ):
        assert popovers[key].proto.popover.disabled, key
        assert cell in keys_around(at, key), key
    assert at.button(key="no_dataset_data_panel_toggle").disabled
    assert "figure_tools" in keys_around(at, "no_dataset_data_panel_toggle")
    # The mode's subtabs under the frame, the open one saying what it needs.
    simple = at.session_state[ui_mode.UI_MODE] == ui_mode.SIMPLE
    labels = subtab_labels_for(
        simple=simple, line_assignment=drift_correction_enabled()
    )
    assert [t.label for t in at.tabs][: len(labels)] == labels
    note = "Open a dataset to export." if simple else "Open a dataset to annotate"
    assert any(c.value.startswith(note) for c in at.caption)
    assert "scanpath_rail" in keys_around(at, "plot_controls_header")
    # The panel stands in the figure's frame, and no figure is built.
    assert "no_dataset_figure" in keys_around(at, "open_recordings_panel")
    assert not at.get("plotly_chart")
    # Nothing a link, Share or the next dataset reads.
    assert "single_trial_id" not in at.session_state
    assert "_share_selection" not in at.session_state
    assert "single_subtab" not in at.session_state
    assert "single_trial_sort" not in at.session_state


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


class TestSavedFigures:
    """Export → **Saved figures** opens what the browser kept, so it is there
    with a dataset open or without one."""

    @staticmethod
    def _expander(at: AppTest):
        return next(e for e in at.expander if e.label == "Saved figures")

    def test_export_offers_them_without_a_dataset(self, desktop):
        at = _fresh()
        at.session_state["single_no_dataset_subtab"] = SUBTAB_EXPORT
        at.session_state["saved_figures"] = True
        _run(at)
        assert _shows_panel(at)
        assert self._expander(at).get("bidi_component")

    def test_export_offers_them_beside_the_current_figure(self):
        at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
        at.session_state[SUBTAB_KEY] = SUBTAB_EXPORT
        at.session_state["saved_figures"] = True
        _run(at)
        assert self._expander(at).get("bidi_component")
        labels = [e.label for e in at.expander]
        assert labels.index("Saved figures") > labels.index("Prepare figure for export")
        # Browsing them leaves the current figure's own downloads in place.
        assert any(m.value == "#### Current figure" for m in at.markdown)
        assert at.get("download_button") or "single_save_button" in _keys(at)


class TestFirstVisit:
    def test_the_desktop_opens_on_open_your_recordings(self, desktop):
        at = _fresh()
        assert at.session_state["data_source_choice"] == NO_DATASET_CHOICE
        assert _shows_panel(at)
        assert "Open your recordings" in _text(at)
        assert (
            "Import fixations, interest areas (word boxes) and raw gaze samples "
            "from any eye tracker. The files stay on this computer."
        ) in _text(at)
        _shows_the_scanpath_page_without_a_scanpath(at)
        # Nothing to tour yet, and the first visit's offer is kept for later.
        assert "sample_invitation_replay" not in _keys(at)
        assert "tour_seen" not in at.session_state

    def test_a_rerun_stays_empty(self, forced):
        at = _run(_fresh())
        assert at.session_state["data_source_choice"] == NO_DATASET_CHOICE
        assert _shows_panel(at)

    def test_a_hosted_copy_opens_the_default_dataset(self):
        at = _fresh()
        assert at.session_state["data_source_choice"] == DEMO_CHOICE
        assert not _shows_panel(at)
        assert at.selectbox(key="data_source_picker")

    def test_a_link_opens_what_it_names(self, desktop):
        at = _fresh(source="demo")
        assert at.session_state["data_source_choice"] == DEMO_CHOICE
        assert not _shows_panel(at)

    def test_a_link_to_a_dataset_the_app_no_longer_has_says_so(self):
        at = _fresh(source="example")
        assert at.session_state["data_source_choice"] == DEMO_CHOICE
        (note,) = (w.value for w in at.warning)
        assert "Example study, which is no longer part of the app" in note

    @pytest.mark.parametrize(
        "link", [{"source": "example"}, {"source": "demo", "cmp_source": "example"}]
    )
    def test_a_link_that_compares_with_such_a_dataset_opens_only_a(self, link):
        at = _fresh(**link, compare="p02:ferry", cmp3="p03:ferry")
        assert not at.session_state["single_compare_toggle"]
        (note,) = (w.value for w in at.warning if "Example study" in w.value)
        assert ("Only scanpath A is open" in note) == ("cmp_source" in link)

    def test_the_only_dataset_of_a_hosted_copy_stays(self, confirm_inline):
        at = _fresh()
        pin_data_view(at, section=DATA_LIBRARY)
        _run(at)
        at.session_state[dialogs.OPEN_DIALOG_KEY] = dialogs.RemoveDataset(DEMO_CHOICE)
        _run(at)
        assert at.button(key="dataset_delete_confirm").disabled

    def test_a_link_without_a_source_opens_the_default(self, forced):
        at = _fresh(trial_id="anything")
        assert at.session_state["data_source_choice"] != NO_DATASET_CHOICE

    def test_corpus_analysis_shows_the_panel_where_its_charts_stand(self, forced):
        at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
        pin_view(at, VIEW_CORPUS)
        _run(at)
        assert _shows_panel(at)
        assert at.selectbox(key="data_source_picker").value is None
        assert "no_dataset_charts" in keys_around(at, "open_recordings_panel")
        assert not at.get("plotly_chart")

    def test_full_mode_while_empty_changes_no_setting(self, forced):
        """Full draws the Playback settings' sliders too; drawn before their
        defaults were seeded, they would write their minimum."""
        at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
        at.session_state[ui_mode.UI_MODE] = ui_mode.ADVANCED
        at.session_state[ui_mode.CHOSEN_KEY] = True
        _run(at)
        _run(at)
        assert at.session_state["global_anim_quality"] == "Standard"
        assert at.session_state["_quick_view_selection"] == "scanpath"
        _shows_the_scanpath_page_without_a_scanpath(at)

    def test_essentials_while_empty_keeps_its_row_and_subtabs(self, forced):
        at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
        at.session_state[ui_mode.UI_MODE] = ui_mode.SIMPLE
        at.session_state[ui_mode.CHOSEN_KEY] = True
        _run(at)
        _shows_the_scanpath_page_without_a_scanpath(at)

    def test_the_dataset_picker_opens_any_dataset(self, forced):
        at = _fresh()
        at.selectbox(key="data_source_picker").select(DEMO_CHOICE)
        _run(at)
        assert at.session_state["data_source_choice"] == DEMO_CHOICE
        assert not _shows_panel(at)
        assert at.selectbox(key="data_source_picker").value == DEMO_CHOICE

    def test_a_preset_picked_while_empty_carries_to_the_first_dataset(self, forced):
        at = _fresh()
        assert at.session_state["_quick_view_selection"] == "scanpath"
        at.button(key="viz_view_heatmap").click()
        _run(at)
        assert at.session_state["data_source_choice"] == NO_DATASET_CHOICE
        at.button(key="open_recordings_sample").click()
        _run(at)
        assert at.session_state["_quick_view_selection"] == "heatmap"

    def test_a_setting_changed_while_empty_stays_in_the_custom_figure(self, forced):
        at = _fresh()
        at.session_state["global_text_color"] = "#ff0000"
        _run(at)
        assert at.session_state["_quick_view_selection"] == "custom"
        at.button(key="viz_view_heatmap").click()
        _run(at)
        at.button(key="open_recordings_sample").click()
        _run(at)
        width = at.session_state["global_canvas_width"]
        at.button(key="viz_view_custom").click()
        _run(at)
        assert at.session_state["global_text_color"] == "#ff0000"
        assert at.session_state["global_canvas_width"] == width

    def test_the_first_dataset_seeds_what_the_empty_rail_seeded(self, forced):
        # The empty tables offer no measures to hover; the first dataset's
        # hover list is the one a session opened on it would have.
        at = _fresh()
        assert (
            "total_fixation_duration_ms"
            not in (at.session_state["global_word_hover_fields"])
        )
        at.button(key="open_recordings_sample").click()
        _run(at)
        _run(at)
        opened = AppTest.from_file(APP_SCRIPT, default_timeout=180)
        opened.query_params["source"] = "demo"
        _run(opened)
        assert (
            at.session_state["global_word_hover_fields"]
            == opened.session_state["global_word_hover_fields"]
        )
        assert at.session_state["_quick_view_selection"] == "scanpath"

    def test_after_a_relaunch_the_first_dataset_still_seeds_afresh(
        self, forced, saving
    ):
        _fresh()
        at = _fresh()
        at.button(key="open_recordings_sample").click()
        _run(at)
        _run(at)
        assert (
            "total_fixation_duration_ms"
            in (at.session_state["global_word_hover_fields"])
        )

    def test_data_management_says_no_dataset_is_open(self, forced):
        at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
        pin_data_view(at)
        _run(at)
        assert "No dataset open" in _text(at)
        assert not _shows_panel(at)
        assert {
            "data_empty_import",
            "data_empty_library",
            "data_empty_sample",
        } <= _keys(at)
        # Add dataset still offers import and drawing.
        assert {"add_data_btn", "create_manual_scanpath_btn"} <= _keys(at)

    def test_data_management_import_keeps_the_empty_session_as_the_return_point(
        self, forced
    ):
        at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
        pin_data_view(at)
        _run(at)
        at.button(key="data_empty_import").click().run()
        assert not at.exception, at.exception
        assert at.session_state["_show_upload_wizard"]
        assert at.session_state["_prev_source"] == NO_DATASET_CHOICE

    def test_data_management_opens_all_datasets_without_a_stale_search(self, forced):
        at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
        at.session_state[app.DATASET_SEARCH_KEY] = "old name"
        at.session_state[app.DATASET_KIND_FILTER_KEY] = ["Public"]
        pin_data_view(at)
        _run(at)
        at.button(key="data_empty_library").click()
        pin_data_view(at)
        _run(at)
        assert at.session_state[DATA_WORKSPACE_KEY] == DATA_LIBRARY
        assert not at.session_state[app.DATASET_SEARCH_KEY]
        assert not at.session_state[app.DATASET_KIND_FILTER_KEY]
        assert "saved_open_annotations" not in _keys(at)
        assert "saved_open_settings" not in _keys(at)
        assert any("Open a dataset to see how" in c.value for c in at.caption)

    def test_data_management_opens_the_local_sample(self, forced):
        at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
        pin_data_view(at)
        _run(at)
        sample = at.button(key="data_empty_sample")
        assert sample.label == "Open sample data"
        sample.click()
        pin_data_view(at)
        _run(at)
        assert at.session_state["data_source_choice"] == DEMO_CHOICE
        assert "data_inspect_trial" in _keys(at)


class TestThePanelsWaysOut:
    def test_import_files_opens_the_wizard_and_cancel_comes_back(self, forced):
        at = _fresh()
        at.button(key="open_recordings_import").click()
        _run(at)
        assert at.session_state["_show_upload_wizard"] is True
        assert at.session_state["main_nav"] == VIEW_DATA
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
        # A draft stays in the session: it closes, it does not cancel.
        assert at.button(key="cancel_authoring").label == "✕ Close"
        next(b for b in at.button if b.label == "Try a sentence").click()
        _run(at)
        at.button(key="cancel_authoring").click()
        _run(at)
        assert at.session_state["data_source_choice"] == NO_DATASET_CHOICE
        assert _shows_panel(at)
        assert at.button(key="open_recordings_draw").label == "Resume drawing"

    @pytest.mark.parametrize("removed", [False, True])
    def test_sample_data_opens_it(self, forced, removed):
        """Also after its row was removed from the dataset list this session."""
        at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
        if removed:
            at.session_state[app.HIDDEN_DATASETS_KEY] = [DEMO_CHOICE]
        _run(at)
        assert _shows_panel(at)
        at.button(key="open_recordings_sample").click()
        _run(at)
        assert at.session_state["data_source_choice"] == DEMO_CHOICE
        assert not _shows_panel(at)
        assert at.selectbox(key="data_source_picker").value == DEMO_CHOICE

    def test_dataset_library_opens_it(self, forced):
        at = _fresh()
        at.button(key="open_recordings_library").click()
        _run(at)
        assert at.session_state["main_nav"] == VIEW_DATA
        assert at.session_state[DATA_WORKSPACE_KEY] == DATA_LIBRARY

    def test_a_selection_that_is_gone_closes_rather_than_opening_the_sample(
        self, forced
    ):
        at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
        at.session_state["data_source_choice"] = "A dataset that was removed"
        _run(at)
        assert at.session_state["data_source_choice"] == NO_DATASET_CHOICE
        assert _shows_panel(at)


class TestYourDatasets:
    def test_removing_the_open_dataset_leaves_the_others_one_click_away(
        self, forced, confirm_inline
    ):
        at = _with_datasets("Pilot A", "Pilot B", data_source_choice="Pilot A")
        _remove(at, "Pilot A")
        assert at.session_state["data_source_choice"] == NO_DATASET_CHOICE
        pin_view(at, VIEW_SCANPATH)
        _run(at)
        assert _shows_panel(at)
        # The picker no longer shows the dataset just removed.
        assert at.selectbox(key="data_source_picker").value is None
        yours = at.button(key="open_recordings_yours_0")
        assert yours.label == "Pilot B"
        yours.click()
        _run(at)
        assert at.session_state["data_source_choice"] == "Pilot B"
        assert not _shows_panel(at)

    def test_a_handful_are_named_and_all_datasets_lists_the_rest(self, forced):
        names = [f"Study {n}" for n in range(YOUR_DATASETS_SHOWN + 2)]
        at = _with_datasets(*names)
        shown = {k for k in _keys(at) if k.startswith("open_recordings_yours_")}
        assert len(shown) == YOUR_DATASETS_SHOWN
        at.session_state[app.DATASET_SEARCH_KEY] = "left over"
        at.button(key="open_recordings_all_datasets").click()
        _run(at)
        assert at.session_state["main_nav"] == VIEW_DATA
        assert at.session_state[DATA_WORKSPACE_KEY] == DATA_LIBRARY
        assert at.session_state[app.DATASET_SEARCH_KEY] == ""
        assert not at.session_state[app.DATASET_KIND_FILTER_KEY]

    def test_without_any_there_is_no_line_for_them(self, forced):
        at = _fresh()
        assert not any(k.startswith("open_recordings_yours_") for k in _keys(at))
        assert "open_recordings_all_datasets" not in _keys(at)

    def test_the_dataset_library_lists_every_dataset_once_you_have_one(self, forced):
        # Where public datasets are offered, which is when it would show them alone.
        assert (
            dataset_registry.public_datasets_enabled()
            and dataset_registry.public_dataset_registry()
        )
        at = _with_datasets("Pilot A")
        at.button(key="open_recordings_library").click()
        _run(at)
        assert at.session_state[DATA_WORKSPACE_KEY] == DATA_LIBRARY
        assert not at.session_state[app.DATASET_KIND_FILTER_KEY]


class TestWhereTheFilesGo:
    def test_a_copy_on_this_computer_says_they_stay_here(self, forced):
        assert "The files stay on this computer." in _text(_fresh())

    def test_a_server_does_not_claim_it(self, forced, monkeypatch):
        monkeypatch.setenv("SCANPATH_LOCAL_FS", "0")
        assert "stay on this computer" not in _text(_fresh())


class TestSavedWhileEmpty:
    def test_a_change_made_while_empty_survives_a_reload(self, forced, saving):
        at = _fresh()
        pin_view(at, VIEW_CORPUS)
        _run(at)
        assert _saved_session(saving)["main_nav"] == VIEW_CORPUS
        reloaded = _fresh()
        assert reloaded.session_state["main_nav"] == VIEW_CORPUS
        assert reloaded.session_state["data_source_choice"] == NO_DATASET_CHOICE
        assert _shows_panel(reloaded)

    def test_a_dataset_removed_while_empty_stays_removed(
        self, forced, saving, confirm_inline
    ):
        at = _with_datasets("Pilot A", "Pilot B")
        assert at.session_state["data_source_choice"] == NO_DATASET_CHOICE
        _remove(at, "Pilot A")
        reloaded = _fresh()
        assert set(reloaded.session_state["_datasets"]) == {"Pilot B"}

    def test_no_dataset_is_never_saved_as_the_selection(
        self, forced, saving, confirm_inline
    ):
        at = _with_datasets("Pilot A", data_source_choice="Pilot A")
        assert _saved_session(saving)["data_source_choice"] == "Pilot A"
        _remove(at, "Pilot A")
        assert at.session_state["data_source_choice"] == NO_DATASET_CHOICE
        assert "data_source_choice" not in _saved_session(saving)
        assert NO_DATASET_CHOICE not in (saving / "manifest.json").read_text()


def test_a_reload_restores_the_dataset_once_one_is_open(forced, monkeypatch):
    """The empty start is a first visit's: a session that opened a dataset
    reopens it, as the recovery cache restores any session."""
    monkeypatch.setenv(persistence.PERSIST_ENV_VAR, "1")
    at = _fresh()
    at.button(key="open_recordings_sample").click()
    _run(at)
    pin_view(at, VIEW_SCANPATH)
    _run(at)
    reloaded = _fresh()
    assert reloaded.session_state["data_source_choice"] == DEMO_CHOICE
    assert not _shows_panel(reloaded)


class TestSampleDataNotDownloaded:
    """The sample data selected (a link, a restored session) before it is
    downloaded: the Scanpath View with its download where the figure goes."""

    @pytest.fixture
    def absent(self, monkeypatch, tmp_path):
        package = tmp_path / "package" / "sample_data"
        package.mkdir(parents=True)
        monkeypatch.setattr(sample_store, "package_folder", lambda: package)
        monkeypatch.setenv(sample_store.DOWNLOAD_DIR_ENV, str(tmp_path / "dl"))

    def test_data_management_names_the_download_before_a_click(self, absent, forced):
        at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
        pin_data_view(at)
        _run(at)
        sample = at.button(key="data_empty_sample")
        assert sample.label == "Download sample data (13 MB)"
        assert "Download about 13 MB once" in sample.help
        assert at.session_state["data_source_choice"] == NO_DATASET_CHOICE

    def test_the_page_keeps_its_picker_and_offers_the_download(self, absent):
        at = _fresh(source="demo")
        assert at.session_state["data_source_choice"] == DEMO_CHOICE
        assert at.selectbox(key="data_source_picker").value == DEMO_CHOICE
        assert "sample_data_download_main" in _keys(at)
        assert at.selectbox(key="single_no_dataset_trial").disabled
        assert "isn't here yet" in _text(at)
        assert not _shows_panel(at)
