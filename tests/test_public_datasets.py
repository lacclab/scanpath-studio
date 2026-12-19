"""Public datasets are listed like any other dataset.

**Select dataset** offers a public corpus once its files are on this computer,
or while it is the open dataset (a link, a library row or a restored session
opens one that isn't). The Dataset library lists every one, reached from the +
menu's *Open a public dataset*; a corpus published as several datasets is one
row there, which asks for the variant when it is opened. A dataset not fetched
yet reads *Not downloaded*, or *Opens in the desktop app* on a server that
downloads nothing, in a neutral voice.
"""

from __future__ import annotations

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from scanpath_studio import app, dataset_registry, datasets, dialogs
from scanpath_studio.constants import (
    DATA_LIBRARY,
    DATA_STORAGE,
    DATA_WORKSPACE_KEY,
    DATASET_ALIASES_KEY,
    DEMO_CHOICE,
    MECO_RELEASE_CHOICES,
    ONESTOP_REGIME_CHOICES,
    POTEC_CHOICE,
)
from scanpath_studio.dataset_table import corpus_row_token
from scanpath_studio.icons import md_literal
from scanpath_studio.session_keys import COMPARE_SOURCE_STATE_KEY
from tests.conftest import (
    APP_SCRIPT,
    NAV_KEY,
    VIEW_DATA,
    armed_dialog,
    editor_key,
    pin_data_view,
)

pytestmark = pytest.mark.timeout(240)

ONESTOP_ROW = corpus_row_token("onestop")
MECO_ROW = corpus_row_token("meco")
ORDINARY = ONESTOP_REGIME_CHOICES["ordinary"]
SEEKING = ONESTOP_REGIME_CHOICES["information_seeking"]


@pytest.fixture
def nothing_downloaded(monkeypatch, tmp_path):
    """No public corpus on this computer, whatever the machine has fetched."""
    monkeypatch.setenv("SCANPATH_PUBLIC_DATASETS", "1")
    for const in (
        "POTEC_DEFAULT_DIR",
        "ONESTOP_PUBLIC_DEFAULT_DIR",
        "MECO_PUBLIC_DEFAULT_DIR",
    ):
        monkeypatch.setattr(dataset_registry, const, str(tmp_path / const.lower()))
    monkeypatch.setattr(datasets, "potec_present", lambda root: False)
    monkeypatch.setattr(datasets, "onestop_present", lambda *a, **k: False)
    monkeypatch.setattr(datasets, "meco_present", lambda *a, **k: False)


def _hosted(monkeypatch) -> None:
    monkeypatch.setenv(dataset_registry.LOCAL_FS_ENV, "0")


def _boot(
    *, view_library: bool = False, choice: str | None = None, **state: object
) -> AppTest:
    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    if choice is not None:
        at.session_state["data_source_choice"] = choice
    for key, value in state.items():
        at.session_state[key] = value
    if view_library:
        pin_data_view(at, section=DATA_LIBRARY)
    at.run()
    assert not at.exception, at.exception
    return at


def _picker(at: AppTest) -> list[str]:
    return list(at.selectbox(key="data_source_picker").options)


def _rows(at: AppTest) -> pd.DataFrame:
    return pd.DataFrame(at.session_state[app.DATASET_TABLE_ROWS_KEY]).set_index(
        "_token"
    )


def _click(at: AppTest, key: str) -> None:
    at.button(key=key).click()
    pin_data_view(at)
    at.run()
    assert not at.exception, at.exception


def _open_key(token: str) -> str:
    return f"dataset_open_{app._dataset_row_slug(token)}"


def _badges(at: AppTest) -> list[str]:
    return [str(m.value) for m in at.markdown if "-badge[" in str(m.value)]


class TestThePickerListsWhatIsHere:
    def test_a_fresh_visit_offers_no_corpus_that_is_not_downloaded(
        self, nothing_downloaded
    ):
        at = _boot()
        entries = at.session_state["_data_source_entries"]
        for label in dataset_registry.public_dataset_registry():
            assert label not in entries
        assert not any("🌐" in option for option in _picker(at))
        # The library still lists every one of them.
        library = at.session_state[app.DATASET_LIBRARY_ENTRIES_KEY]
        assert set(dataset_registry.public_dataset_registry()) <= set(library)

    def test_a_downloaded_corpus_is_offered_under_its_own_name(
        self, nothing_downloaded, monkeypatch
    ):
        monkeypatch.setattr(
            datasets,
            "onestop_present",
            lambda root, *, regime="ordinary", **k: regime == "ordinary",
        )
        at = _boot()
        options = _picker(at)
        assert "🌐 OneStop · Ordinary reading" in options
        assert not any("Information seeking" in option for option in options)
        assert not any("PoTeC" in option for option in options)

    def test_a_link_to_a_corpus_not_downloaded_still_opens_it(self, nothing_downloaded):
        """The selected corpus is listed whatever its files: the link resolves
        exactly as it would if it were downloaded, with ⬇ Download on offer."""
        at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
        at.query_params["source"] = "corpus"
        at.query_params["corpus"] = "potec"
        at.run()
        assert not at.exception, at.exception
        assert at.session_state["data_source_choice"] == POTEC_CHOICE
        assert at.selectbox(key="data_source_picker").value == POTEC_CHOICE
        # Once another dataset is open, it leaves the picker again.
        at.session_state["_pending_source_choice"] = DEMO_CHOICE
        at.run()
        assert not at.exception, at.exception
        assert POTEC_CHOICE not in at.session_state["_data_source_entries"]

    def test_a_hosted_server_lists_none_it_cannot_fetch(
        self, nothing_downloaded, monkeypatch
    ):
        _hosted(monkeypatch)
        at = _boot(view_library=True)
        entries = set(at.session_state["_data_source_entries"])
        assert not entries & set(dataset_registry.public_dataset_registry())
        rows = _rows(at)
        assert rows.loc[POTEC_CHOICE, "Status"] == "Opens in the desktop app"
        assert rows.loc[ONESTOP_ROW, "Status"] == "Opens in the desktop app"

    def test_a_server_holding_a_corpus_offers_it(self, nothing_downloaded, monkeypatch):
        _hosted(monkeypatch)
        monkeypatch.setattr(datasets, "potec_present", lambda root: True)
        at = _boot()
        assert "🌐 PoTeC" in _picker(at)

    def test_switched_off_they_are_nowhere(self, monkeypatch):
        monkeypatch.setenv("SCANPATH_PUBLIC_DATASETS", "0")
        monkeypatch.setattr(datasets, "potec_present", lambda root: True)
        at = _boot(view_library=True)
        entries = set(at.session_state["_data_source_entries"])
        assert not entries & set(dataset_registry.public_dataset_registry())
        assert "Public" not in set(_rows(at)["Kind"])
        keys = {b.key for b in at.button}
        assert "data_open_public_dataset_btn" not in keys


class TestOpenAPublicDataset:
    def test_the_add_menu_opens_the_library_on_the_public_datasets(
        self, nothing_downloaded
    ):
        at = _boot()
        at.button(key="open_public_dataset_btn").click()
        at.run()
        assert not at.exception, at.exception
        assert at.session_state[NAV_KEY] == VIEW_DATA
        assert at.session_state[DATA_WORKSPACE_KEY] == DATA_LIBRARY
        assert at.session_state[app.DATASET_KIND_FILTER_KEY] == ["Public"]
        shown = {b.key for b in at.button if str(b.key).startswith("dataset_open_")}
        assert shown == {
            _open_key(POTEC_CHOICE),
            _open_key(ONESTOP_ROW),
            _open_key(MECO_ROW),
        }

    def test_the_data_page_menu_has_it_too(self, nothing_downloaded):
        at = _boot(view_library=True)
        at.session_state[app.DATASET_SEARCH_KEY] = "demo"
        at.button(key="data_open_public_dataset_btn").click()
        pin_data_view(at)
        at.run()
        assert not at.exception, at.exception
        # A search left in the box would hide them.
        assert at.session_state[app.DATASET_SEARCH_KEY] == ""
        assert at.session_state[app.DATASET_KIND_FILTER_KEY] == ["Public"]

    def test_more_are_on_the_way(self, nothing_downloaded):
        at = _boot(view_library=True)
        assert any(
            "More public datasets are being added" in str(c.value)
            and "template=dataset_suggestion.md" in str(c.value)
            for c in at.caption
        )


class TestOneMecoRow:
    def test_the_library_lists_meco_once_and_asks_for_the_release(
        self, nothing_downloaded
    ):
        at = _boot(view_library=True)
        rows = _rows(at)
        assert MECO_ROW in rows.index
        for label in MECO_RELEASE_CHOICES.values():
            assert label not in rows.index
        assert rows.loc[MECO_ROW, "Trials"] == sum(
            counts["Trials"]
            for counts in dataset_registry._MECO_RELEASE_COUNTS.values()
        )
        _click(at, _open_key(MECO_ROW))
        assert armed_dialog(at) == dialogs.ChooseVariant(MECO_ROW)
        labels = [b.label for b in at.button if str(b.key).startswith("variant_open_")]
        assert labels == [
            md_literal(dataset_registry.picker_name_for(token))
            for token in MECO_RELEASE_CHOICES.values()
        ]


class TestOneOneStopRow:
    def test_the_library_lists_onestop_once(self, nothing_downloaded):
        at = _boot(view_library=True)
        rows = _rows(at)
        assert ONESTOP_ROW in rows.index
        for label in ONESTOP_REGIME_CHOICES.values():
            assert label not in rows.index
        row = rows.loc[ONESTOP_ROW]
        assert row["Dataset"] == "OneStop"
        assert row["Kind"] == "Public"
        assert row["Counts"] == "Published"
        # The release's readers; trials are the regimes' own, added up.
        assert row["Participants"] == 360
        assert row["Trials"] == sum(
            counts["Trials"]
            for counts in dataset_registry._ONESTOP_REGIME_COUNTS.values()
        )

    def test_opening_it_asks_for_the_regime(self, nothing_downloaded):
        at = _boot(view_library=True)
        _click(at, _open_key(ONESTOP_ROW))
        assert armed_dialog(at) == dialogs.ChooseVariant(ONESTOP_ROW)
        labels = [b.label for b in at.button if str(b.key).startswith("variant_open_")]
        # Each regime's dataset, under the name the picker gives it.
        assert labels == [
            md_literal(dataset_registry.picker_name_for(token))
            for token in ONESTOP_REGIME_CHOICES.values()
        ]
        # Nothing opened yet.
        assert at.session_state["data_source_choice"] == DEMO_CHOICE

    def test_a_renamed_regime_is_offered_under_its_new_name(self, nothing_downloaded):
        at = _boot(view_library=True, **{DATASET_ALIASES_KEY: {SEEKING: "Hunt"}})
        _click(at, _open_key(ONESTOP_ROW))
        label = at.button(key=f"variant_open_{app._dataset_row_slug(SEEKING)}").label
        assert label == "Hunt"

    @pytest.mark.parametrize("query", ["Ordinary", "information seeking"])
    def test_a_search_for_a_regime_finds_the_row(self, nothing_downloaded, query):
        at = _boot(view_library=True, **{app.DATASET_SEARCH_KEY: query})
        shown = {b.key for b in at.button if str(b.key).startswith("dataset_open_")}
        assert shown == {_open_key(ONESTOP_ROW)}

    def test_choosing_a_regime_opens_that_regime_s_dataset(self, nothing_downloaded):
        at = _boot(view_library=True)
        _click(at, _open_key(ONESTOP_ROW))
        at.button(key=f"variant_open_{app._dataset_row_slug(SEEKING)}").click()
        at.run()
        assert not at.exception, at.exception
        assert at.session_state["data_source_choice"] == SEEKING
        assert armed_dialog(at) is None
        pin_data_view(at, section=DATA_LIBRARY)
        at.run()
        row = _rows(at).loc[ONESTOP_ROW]
        assert row["_active"]
        assert any("Current: Information seeking" in badge for badge in _badges(at))

    def test_its_edit_button_edits_the_open_regime(self, nothing_downloaded):
        from scanpath_studio.constants import DATASET_EDITOR_OPEN_KEY

        at = _boot(view_library=True, choice=ORDINARY)
        _click(at, f"dataset_row_edit_{app._dataset_row_slug(ONESTOP_ROW)}")
        assert at.session_state[DATASET_EDITOR_OPEN_KEY]
        assert at.session_state["data_source_choice"] == ORDINARY

    def test_with_no_regime_open_its_edit_button_asks_which(self, nothing_downloaded):
        at = _boot(view_library=True)
        _click(at, f"dataset_row_edit_{app._dataset_row_slug(ONESTOP_ROW)}")
        assert armed_dialog(at) == dialogs.ChooseVariant(ONESTOP_ROW, edit=True)

    def test_on_a_hosted_server_it_says_where_it_opens(
        self, nothing_downloaded, monkeypatch
    ):
        _hosted(monkeypatch)
        at = _boot(view_library=True)
        _click(at, _open_key(ONESTOP_ROW))
        assert armed_dialog(at) == dialogs.UnreachableDataset(ONESTOP_ROW)
        assert at.session_state["data_source_choice"] == DEMO_CHOICE
        lines = [
            str(m.value)
            for m in at.markdown
            if "Install Scanpath Studio" in str(m.value)
        ]
        assert len(lines) == 1
        assert "OneStop" in lines[0] and "/install/" in lines[0]

    def test_on_a_hosted_server_one_with_no_download_says_so(
        self, nothing_downloaded, monkeypatch
    ):
        """A corpus read from a folder, with nothing to download, is never
        promised a download."""
        _hosted(monkeypatch)
        spec = dataset_registry.PUBLIC_DATASET_REGISTRY[POTEC_CHOICE]
        monkeypatch.setitem(
            dataset_registry.PUBLIC_DATASET_REGISTRY,
            POTEC_CHOICE,
            {**spec, "downloadable": False},
        )
        at = _boot(view_library=True)
        assert _rows(at).loc[POTEC_CHOICE, "Status"] == "Opens in the desktop app"
        _click(at, _open_key(POTEC_CHOICE))
        assert armed_dialog(at) == dialogs.UnreachableDataset(POTEC_CHOICE)
        (line,) = [
            str(m.value)
            for m in at.markdown
            if "Install Scanpath Studio" in str(m.value)
        ]
        assert "read from a folder" in line
        assert "download" not in line.replace("doesn't download", "").lower()


class TestNeutralStatus:
    def test_a_dataset_not_downloaded_says_so_without_a_warning(
        self, nothing_downloaded
    ):
        at = _boot(view_library=True)
        assert _rows(at).loc[POTEC_CHOICE, "Status"] == "Not downloaded"
        badges = _badges(at)
        assert any(
            b.startswith(":gray-badge[") and "Not downloaded" in b for b in badges
        )
        assert not any("orange" in b and "download" in b.lower() for b in badges)

    def test_on_a_hosted_server_it_opens_in_the_desktop_app(
        self, nothing_downloaded, monkeypatch
    ):
        _hosted(monkeypatch)
        at = _boot(view_library=True)
        badges = _badges(at)
        assert any(
            b.startswith(":gray-badge[") and "Opens in the desktop app" in b
            for b in badges
        )
        _click(at, _open_key(POTEC_CHOICE))
        assert armed_dialog(at) == dialogs.UnreachableDataset(POTEC_CHOICE)
        lines = [
            str(m.value)
            for m in at.markdown
            if "Install Scanpath Studio" in str(m.value)
        ]
        assert len(lines) == 1 and "PoTeC" in lines[0]


class TestFilesAreAskedAfterOnce:
    """Whether a corpus' files are here is asked once a session and folder, and
    asked again once a download, a deletion or the open corpus' own loader
    says they changed, and once each time the Dataset library is opened."""

    def test_a_rerun_does_not_ask_again(self, nothing_downloaded, monkeypatch):
        asked: list[str] = []
        monkeypatch.setattr(
            datasets, "potec_present", lambda root: asked.append(root) or False
        )
        at = _boot(view_library=True)
        assert len(asked) == 1
        at.run()
        assert not at.exception, at.exception
        assert len(asked) == 1

    def test_the_open_corpus_finds_files_put_there_by_hand(
        self, nothing_downloaded, monkeypatch
    ):
        at = _boot()
        assert POTEC_CHOICE not in at.session_state["_data_source_entries"]
        monkeypatch.setattr(datasets, "potec_present", lambda root: True)
        monkeypatch.setattr(
            app.data_source,
            "editable_public_frames",
            lambda source, root: app.load_sample_data(),
        )
        at.session_state["_pending_source_choice"] = POTEC_CHOICE
        at.run()
        assert not at.exception, at.exception
        # Another dataset open: still offered, as files that are here.
        at.session_state["_pending_source_choice"] = DEMO_CHOICE
        at.run()
        assert not at.exception, at.exception
        assert POTEC_CHOICE in at.session_state["_data_source_entries"]
        assert (
            at.session_state[dataset_registry.DATA_SOURCE_STATUS_KEY][POTEC_CHOICE]
            == ""
        )

    def test_a_download_asks_again(self, nothing_downloaded, monkeypatch):
        """OneStop's regimes share the all-regimes reports, so downloading one
        can bring another's files: every corpus is asked again."""
        monkeypatch.setenv(dataset_registry.LOCAL_FS_ENV, "1")
        fetched: list[str] = []
        monkeypatch.setattr(
            datasets, "download_onestop", lambda root, **k: fetched.append(root)
        )
        monkeypatch.setattr(datasets, "onestop_present", lambda *a, **k: bool(fetched))
        monkeypatch.setattr(
            app.data_source,
            "editable_public_frames",
            lambda source, root: app.load_sample_data(),
        )
        at = _boot(choice=ORDINARY)
        assert SEEKING not in at.session_state["_data_source_entries"]
        at.button(key="onestop_ordinary_download").click()
        at.run()
        assert not at.exception, at.exception
        assert fetched
        assert SEEKING in at.session_state["_data_source_entries"]

    @pytest.mark.parametrize(
        ("section", "button"),
        [
            (None, "open_public_dataset_btn"),
            (DATA_STORAGE, "storage_browse_library"),
        ],
    )
    def test_opening_the_library_asks_once(
        self, nothing_downloaded, monkeypatch, section, button
    ):
        """Files deleted outside the app, or fetched in another tab, show when
        the library is opened: one check per corpus for the visit, none for a
        rerun while it is open."""
        asked: list[str] = []
        monkeypatch.setattr(
            datasets, "potec_present", lambda root: asked.append(root) or False
        )
        at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
        if section is not None:
            pin_data_view(at, section=section)
        at.run()
        assert not at.exception, at.exception
        before = len(asked)
        at.button(key=button).click()
        pin_data_view(at)
        at.run()
        assert not at.exception, at.exception
        assert at.session_state[DATA_WORKSPACE_KEY] == DATA_LIBRARY
        assert len(asked) == before + 1
        pin_data_view(at)
        at.run()
        assert not at.exception, at.exception
        assert len(asked) == before + 1

    def test_switching_to_the_library_tab_asks_again(self, monkeypatch):
        state = app.st.session_state
        monkeypatch.setitem(
            state, dataset_registry.FILES_PRESENT_KEY, {(POTEC_CHOICE, ""): True}
        )
        monkeypatch.setitem(state, DATA_WORKSPACE_KEY, DATA_STORAGE)
        app._on_data_workspace_change()
        assert dataset_registry.FILES_PRESENT_KEY in state
        state[DATA_WORKSPACE_KEY] = DATA_LIBRARY
        app._on_data_workspace_change()
        assert dataset_registry.FILES_PRESENT_KEY not in state


class TestCompareOffersWhatIsHere:
    """Compare's dataset B follows **Select dataset**: a public corpus is offered
    once its files are here, or while B is drawn from it."""

    def _options(self, at: AppTest) -> list[str]:
        key = editor_key(at, COMPARE_SOURCE_STATE_KEY)
        return list(at.selectbox(key=key).options)

    def test_a_corpus_not_downloaded_is_not_offered(self, nothing_downloaded):
        at = _boot(single_compare_toggle=True)
        options = " ".join(self._options(at))
        assert "PoTeC" not in options and "OneStop" not in options

    def test_a_downloaded_corpus_is(self, nothing_downloaded, monkeypatch):
        monkeypatch.setattr(datasets, "potec_present", lambda root: True)
        at = _boot(single_compare_toggle=True)
        assert any("PoTeC" in option for option in self._options(at))

    def test_the_corpus_b_is_drawn_from_stays(self, nothing_downloaded):
        at = _boot(
            single_compare_toggle=True, **{COMPARE_SOURCE_STATE_KEY: POTEC_CHOICE}
        )
        assert any("PoTeC" in option for option in self._options(at))
        assert at.session_state[COMPARE_SOURCE_STATE_KEY] == POTEC_CHOICE

    def test_they_follow_a_download_and_a_deleted_download(
        self, nothing_downloaded, monkeypatch
    ):
        """Compare asks again when **Select dataset** does: a download or
        Delete download shows in its options in the same session."""
        monkeypatch.setenv(dataset_registry.LOCAL_FS_ENV, "1")
        fetched: list[str] = []
        monkeypatch.setattr(
            datasets, "download_onestop", lambda root, **k: fetched.append(root)
        )
        monkeypatch.setattr(datasets, "onestop_present", lambda *a, **k: bool(fetched))
        monkeypatch.setattr(
            app.data_source,
            "editable_public_frames",
            lambda source, root: app.load_sample_data(),
        )
        seeking = dataset_registry.picker_name_for(SEEKING)
        at = _boot(choice=ORDINARY, single_compare_toggle=True)
        assert seeking not in self._options(at)
        at.button(key="onestop_ordinary_download").click()
        at.run()
        assert not at.exception, at.exception
        assert seeking in self._options(at)

        row = app.DownloadedDataset(
            choice=SEEKING, name=SEEKING, folder=fetched[0], own=(), shared=()
        )
        monkeypatch.setattr(app, "downloaded_public_datasets", lambda: [row])
        monkeypatch.setattr(
            datasets,
            "remove_downloaded_files",
            lambda folder, own: fetched.clear() or 0,
        )
        at.session_state[dialogs.OPEN_DIALOG_KEY] = dialogs.DeleteDownload(SEEKING)
        at.run()
        at.button(key="saved_here_delete_confirm").click()
        at.run()
        assert not at.exception, at.exception
        assert not fetched
        assert seeking not in self._options(at)
