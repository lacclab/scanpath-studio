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

import argparse
import sys
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from scanpath_studio import api, cli
from scanpath_studio.dataio import corpora, datasets, onestop, potec
from scanpath_studio.dataio.corpora import CORPORA
from scanpath_studio.dataio.corpus_spec import PublicCorpus, PublicDataset
from scanpath_studio.dataio.onestop import ONESTOP
from scanpath_studio.figures import code_snippet
from scanpath_studio.shared.constants import (
    DATA_CURRENT,
    DATA_LIBRARY,
    DATA_WORKSPACE_KEY,
    DATASET_ALIASES_KEY,
    DATASET_EDITOR_OPEN_KEY,
    DEMO_CHOICE,
    DOWNLOAD_DIR_KEY,
    ONESTOP_REGIME_CHOICES,
    POTEC_CHOICE,
    VIEW_SCANPATH,
)
from scanpath_studio.shared.icons import md_literal
from scanpath_studio.shared.session_keys import COMPARE_SOURCE_STATE_KEY
from scanpath_studio.ui import app, data_source, dataset_registry, dialogs, url_state
from scanpath_studio.ui.dataset_table import corpus_row_token
from tests.conftest import (
    APP_SCRIPT,
    NAV_KEY,
    VIEW_DATA,
    armed_dialog,
    editor_key,
    empty_corpus_folders,
    pin_data_view,
    pin_view,
)

pytestmark = pytest.mark.timeout(240)

ONESTOP_ROW = corpus_row_token("onestop")
ORDINARY = ONESTOP_REGIME_CHOICES["ordinary"]
SEEKING = ONESTOP_REGIME_CHOICES["information_seeking"]


@pytest.fixture
def nothing_downloaded(monkeypatch, tmp_path):
    """No public corpus on this computer, whatever the machine has fetched."""
    monkeypatch.setenv("SCANPATH_PUBLIC_DATASETS", "1")
    empty_corpus_folders(monkeypatch, tmp_path)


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


LAB = PublicDataset("Lab study", "Lab study", "Files obtained from the lab.")
FOLDER_ONLY = PublicCorpus(
    key="lab",
    short=LAB.short,
    datasets=(LAB,),
    link="https://example.org/request",
    screen=(1200, 800),
    folder="data/Lab",
    folder_help="Choose the folder supplied by the lab.",
    expected_files=lambda: "**Expected files**: fix.csv",
    cli_help="Read fix.csv from DIR.",
    citation=potec.POTEC.citation,
    downloads=lambda _: False,
)


@pytest.fixture
def lab_files(tmp_path, monkeypatch):
    """An adapter with no download, no file list and no download keyword."""
    monkeypatch.setenv("SCANPATH_PUBLIC_DATASETS", "1")
    table = tmp_path / "fix.csv"
    table.write_text("participant_id,trial_id,x,y,duration_ms\nreader,page,10,20,100\n")
    module = SimpleNamespace(
        lab_present=lambda root: (Path(root) / "fix.csv").is_file(),
        lab_raw_frames=lambda root: (
            pd.DataFrame(),
            pd.read_csv(Path(root) / "fix.csv"),
        ),
        normalize_lab=lambda w, f, *, names: api.load_scanpath_data(
            None, f, names=names
        ),
        load_lab=lambda root, *, names: api.load_scanpath_data(
            None, Path(root) / "fix.csv", names=names
        ),
    )
    monkeypatch.setitem(sys.modules, "scanpath_studio.dataio.lab", module)
    monkeypatch.setattr(
        corpora, "_DATASETS", {**corpora._DATASETS, LAB.choice: (FOLDER_ONLY, LAB)}
    )
    monkeypatch.setattr(
        corpora, "CITATIONS", {**corpora.CITATIONS, "lab": FOLDER_ONLY.citation}
    )
    monkeypatch.setitem(
        dataset_registry.PUBLIC_DATASET_REGISTRY,
        LAB.choice,
        dataset_registry._registry_entry(FOLDER_ONLY, LAB),
    )
    monkeypatch.setattr(dataset_registry, "_project_root", lambda: tmp_path)
    return str(tmp_path)


class TestFilesObtainedByTheUser:
    def test_missing_files_offer_a_folder_and_never_a_download(self, lab_files):
        at = _boot(view_library=True)
        assert _rows(at).loc[LAB.choice, "Status"] == "Needs setup"
        _click(at, _open_key(LAB.choice))
        assert any(
            FOLDER_ONLY.link in m.value and "Data directory" in m.value
            for m in at.markdown
        )
        assert not any(
            b.key in ("lab_download", "lab_download_main") for b in at.button
        )
        pin_data_view(at, section=DATA_LIBRARY)
        at.run()
        _click(at, f"dataset_row_edit_{app._dataset_row_slug(LAB.choice)}")
        assert at.session_state[DATASET_EDITOR_OPEN_KEY]
        box = at.text_input(key=editor_key(at, "lab_dir"))
        assert box.value == FOLDER_ONLY.folder
        pin_data_view(at)
        box.set_value(lab_files).run()
        assert not at.exception, at.exception
        assert any(lab_files in s.value for s in at.success)
        pin_data_view(at, section=DATA_LIBRARY)
        at.run()
        assert not at.exception, at.exception
        assert _rows(at).loc[LAB.choice, "Status"] == "Loaded"
        assert not any(
            b.key == f"dataset_row_remove_{app._dataset_row_slug(LAB.choice)}"
            for b in at.button
        )

    def test_compare_share_and_render_use_the_users_files(self, lab_files, monkeypatch):
        state = {DOWNLOAD_DIR_KEY: lab_files}
        monkeypatch.setattr(st, "session_state", state)
        ready, why = data_source.public_dataset_readiness(LAB.choice)
        assert not ready and "locate" in why and "download" not in why
        assert (
            url_state.second_dataset_load(LAB.choice).loader_options["root"]
            == FOLDER_ONLY.folder
        )
        state["lab_dir"] = lab_files
        compared = data_source.load_secondary_dataset(LAB.choice)
        assert compared is not None
        assert compared.fixations["participant_id"].tolist() == ["reader"]
        source = url_state._snippet_source(LAB.choice)
        assert source.options["root"] == lab_files
        assert "download" not in "".join(
            code_snippet._corpus_python(FOLDER_ONLY, source)
        )
        assert code_snippet._corpus_cli(FOLDER_ONLY, source) == ["--lab", lab_files]
        _, fixations, _, _ = cli._render_corpus(
            argparse.Namespace(lab=lab_files), corpus=FOLDER_ONLY
        )
        assert fixations["participant_id"].tolist() == ["reader"]
        assert not app._row_downloads(LAB.choice)
        assert FOLDER_ONLY.files(lab_files, LAB) == []
        with pytest.raises(ValueError, match="folder"):
            FOLDER_ONLY.download(lab_files, LAB)

    def test_compare_sees_files_copied_into_the_open_folder(
        self, lab_files, monkeypatch
    ):
        folder = Path(lab_files) / FOLDER_ONLY.folder
        folder.mkdir(parents=True)
        monkeypatch.setattr(st, "session_state", {})
        assert not data_source.public_dataset_readiness(LAB.choice)[0]
        (Path(lab_files) / "fix.csv").rename(folder / "fix.csv")
        dataset_registry._remember_files_present(LAB.choice, str(folder), present=True)
        assert data_source.public_dataset_readiness(LAB.choice)[0]

    @pytest.mark.parametrize("where", ["open", "library", "compare"])
    def test_a_missing_report_is_read_afresh_when_replaced(
        self, lab_files, monkeypatch, where
    ):
        monkeypatch.setattr(st, "session_state", {"lab_dir": lab_files})
        source = data_source.Public(LAB.choice)
        spec = dataset_registry.public_dataset_registry()[LAB.choice]

        def with_words(root):
            fixations = pd.read_csv(Path(root) / "fix.csv")
            words = fixations[["participant_id", "trial_id"]].assign(
                word_id=1, text="Hello", x=0, y=0, width=40, height=30
            )
            return words, fixations

        adapter = sys.modules["scanpath_studio.dataio.lab"]
        monkeypatch.setattr(adapter, "lab_raw_frames", with_words)
        monkeypatch.setattr(
            adapter,
            "normalize_lab",
            lambda w, f, *, names: api.load_scanpath_data(w, f, names=names),
        )

        def check_reader(reader):
            _, fixations = data_source.editable_public_frames(source, lab_files)
            assert fixations["participant_id"].tolist() == [reader]
            compared = data_source.load_secondary_dataset(LAB.choice)
            assert compared is not None
            assert compared.fixations["participant_id"].tolist() == [reader]
            grouped = data_source.corpus_dataset_frames(LAB.choice)
            assert grouped is not None
            assert grouped[0]["participant_id"].tolist() == [reader]

        assert dataset_registry.dataset_files_present(LAB.choice, spec)
        check_reader("reader")
        table = Path(lab_files) / "fix.csv"
        old = table.rename(table.with_suffix(".old"))
        if where == "open":
            dataset_registry._remember_files_present(
                LAB.choice, lab_files, present=False
            )
        elif where == "library":
            dataset_registry.forget_files_present()
            assert not dataset_registry.dataset_files_present(LAB.choice, spec)
        else:
            assert not data_source.public_dataset_readiness(LAB.choice, refresh=True)[0]

        table.write_text(old.read_text().replace("reader", "another"))
        dataset_registry.forget_files_present()
        assert dataset_registry.dataset_files_present(LAB.choice, spec)
        check_reader("another")

    @pytest.mark.parametrize("error", [OSError, FileNotFoundError, ValueError])
    def test_a_hosted_read_error_does_not_disclose_the_folder(
        self, lab_files, monkeypatch, error
    ):
        _hosted(monkeypatch)
        monkeypatch.setenv(dataset_registry.DATA_ROOT_ENV, lab_files)

        def unreadable(root):
            raise error(f"Cannot read {root}/fix.csv")

        monkeypatch.setattr(
            sys.modules["scanpath_studio.dataio.lab"], "lab_raw_frames", unreadable
        )
        at = _boot(choice=LAB.choice)
        assert any(
            "Couldn't load Lab study on this server" in e.value for e in at.error
        )
        for elements in (at.error, at.caption, at.success, at.info, at.markdown):
            assert all(lab_files not in str(e.value) for e in elements)

        errors = []
        monkeypatch.setattr(st, "session_state", {})
        monkeypatch.setattr(st, "error", errors.append)
        assert data_source.public_dataset_readiness(LAB.choice)[0]
        assert data_source.load_secondary_dataset(LAB.choice) is None
        assert data_source.corpus_dataset_frames(LAB.choice) is None
        assert all(lab_files not in message for message in errors)

    def test_a_server_never_reads_a_visitors_folder(self, lab_files, monkeypatch):
        _hosted(monkeypatch)
        at = _boot(choice=LAB.choice, lab_dir=lab_files)
        assert at.session_state["data_source_choice"] == DEMO_CHOICE
        assert not any(t.label == "Data directory" for t in at.text_input)
        note = next(m.value for m in at.markdown if FOLDER_ONLY.link in m.value)
        assert "Install Scanpath Studio" in note and "download" not in note
        monkeypatch.setattr(st, "session_state", {"lab_dir": lab_files})
        ready, why = data_source.public_dataset_readiness(LAB.choice)
        assert not ready and "desktop app" in why
        assert (
            url_state.second_dataset_load(LAB.choice).loader_options["root"]
            == FOLDER_ONLY.folder
        )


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
            onestop,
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
        monkeypatch.setattr(potec, "potec_present", lambda root: True)
        at = _boot()
        assert "🌐 PoTeC" in _picker(at)

    def test_switched_off_they_are_nowhere(self, monkeypatch):
        monkeypatch.setenv("SCANPATH_PUBLIC_DATASETS", "0")
        monkeypatch.setattr(potec, "potec_present", lambda root: True)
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
            _open_key(
                corpus_row_token(corpus.key)
                if corpus.family
                else corpus.datasets[0].choice
            )
            for corpus in CORPORA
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
            dataset.published_counts["Trials"] for dataset in ONESTOP.datasets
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
            potec, "potec_present", lambda root: asked.append(root) or False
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
        monkeypatch.setattr(potec, "potec_present", lambda root: True)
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
            onestop, "download_onestop", lambda root, **k: fetched.append(root)
        )
        monkeypatch.setattr(onestop, "onestop_present", lambda *a, **k: bool(fetched))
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

    def test_opening_the_library_asks_once(self, nothing_downloaded, monkeypatch):
        """Files deleted outside the app, or fetched in another tab, show when
        the library is opened: one check per corpus for the visit, none for a
        rerun while it is open."""
        asked: list[str] = []
        monkeypatch.setattr(
            potec, "potec_present", lambda root: asked.append(root) or False
        )
        at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
        at.run()
        assert not at.exception, at.exception
        before = len(asked)
        at.button(key="open_public_dataset_btn").click()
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
        monkeypatch.setitem(state, DATA_WORKSPACE_KEY, DATA_CURRENT)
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
        monkeypatch.setattr(potec, "potec_present", lambda root: True)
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
            onestop, "download_onestop", lambda root, **k: fetched.append(root)
        )
        monkeypatch.setattr(onestop, "onestop_present", lambda *a, **k: bool(fetched))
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
            choice=SEEKING, name=SEEKING, folder=fetched[0], files={}
        )
        monkeypatch.setattr(app, "downloaded_public_datasets", lambda: [row])
        monkeypatch.setattr(
            datasets,
            "remove_downloaded_files",
            lambda folder, own: fetched.clear() or 0,
        )
        at.session_state[dialogs.OPEN_DIALOG_KEY] = dialogs.DeleteDownload(
            corpus_row_token("onestop")
        )
        pin_data_view(at, section=DATA_LIBRARY)
        at.run()
        at.button(key="download_delete_confirm").click()
        at.run()
        assert not at.exception, at.exception
        assert not fetched
        pin_view(at, VIEW_SCANPATH)
        at.run()
        assert seeking not in self._options(at)
