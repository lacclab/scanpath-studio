"""One Download folder for every public corpus, chosen by the user."""

from __future__ import annotations

import os

import pytest

from scanpath_studio import cli
from scanpath_studio.shared.constants import (
    DOWNLOAD_DIR_ENV,
    DOWNLOAD_DIR_KEY,
    ONESTOP_REGIME_CHOICES,
)
from scanpath_studio.ui import app, dataset_registry
from tests.conftest import editor_key


def test_a_corpus_default_lands_in_the_download_folder(monkeypatch, tmp_path):
    monkeypatch.setenv(DOWNLOAD_DIR_ENV, str(tmp_path))
    assert dataset_registry.download_target("data/PoTeC") == str(tmp_path / "PoTeC")
    assert dataset_registry.download_target("data/OneStop") == str(tmp_path / "OneStop")


def test_a_pinned_absolute_default_is_left_alone(monkeypatch, tmp_path):
    monkeypatch.setenv(DOWNLOAD_DIR_ENV, str(tmp_path / "elsewhere"))
    pinned = str(tmp_path / "potec")
    assert dataset_registry.download_target(pinned) == pinned
    assert dataset_registry.download_target("") == ""


def test_unset_it_is_the_folder_downloads_always_used(monkeypatch):
    monkeypatch.delenv(DOWNLOAD_DIR_ENV, raising=False)
    assert dataset_registry.download_target(
        "data/PoTeC"
    ) == dataset_registry.resolve_data_dir("data/PoTeC")


@pytest.mark.parametrize(
    "extra", [["--download-dir", "D:/corpora"], ["--download-dir=D:/corpora"]]
)
def test_the_run_flag_sets_the_default_and_is_not_forwarded(monkeypatch, extra):
    monkeypatch.delenv(DOWNLOAD_DIR_ENV, raising=False)
    rest = cli._consume_download_dir([*extra, "--server.port", "8600"])
    assert rest == ["--server.port", "8600"]
    assert os.environ[DOWNLOAD_DIR_ENV] == "D:/corpora"


def test_the_run_flag_needs_a_folder():
    with pytest.raises(SystemExit):
        cli._consume_download_dir(["--download-dir"])


def test_the_choice_survives_a_restart_and_only_as_a_string():
    from scanpath_studio.dataio.persistence import _SESSION_KEYS, _restorable_session

    assert DOWNLOAD_DIR_KEY in _SESSION_KEYS
    assert _restorable_session({DOWNLOAD_DIR_KEY: "/corpora"}) == {
        DOWNLOAD_DIR_KEY: "/corpora"
    }
    assert DOWNLOAD_DIR_KEY not in _restorable_session({DOWNLOAD_DIR_KEY: 7})


@pytest.mark.timeout(180)
def test_the_data_page_box_follows_the_folder_until_edited(tmp_path):
    """Choosing a folder moves an untouched Data directory box with it; a box
    the user typed into keeps what they typed."""
    from streamlit.testing.v1 import AppTest

    from tests.conftest import APP_SCRIPT, pin_data_view

    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    at.session_state["data_source_choice"] = app.PUBLIC_DATASETS_CHOICE
    at.session_state["public_dataset_choice"] = "PoTeC — Potsdam Textbook Corpus"
    at.session_state[DOWNLOAD_DIR_KEY] = str(tmp_path / "first")
    pin_data_view(at, section="Dataset library")
    at.run()
    assert not at.exception, at.exception
    assert at.text_input(key=editor_key(at, "potec_dir")).value == str(
        tmp_path / "first" / "PoTeC"
    )
    folder = at.text_input(key=editor_key(at, DOWNLOAD_DIR_KEY))
    assert folder.value == str(tmp_path / "first")
    assert any(
        f"saves it to `{tmp_path / 'first' / 'PoTeC'}`" in str(i.value) for i in at.info
    )

    pin_data_view(
        at, section="Dataset library"
    )  # AppTest forgets the page between runs
    folder.set_value(str(tmp_path / "second")).run()
    assert not at.exception, at.exception
    assert at.text_input(key=editor_key(at, "potec_dir")).value == str(
        tmp_path / "second" / "PoTeC"
    )

    mine = str(tmp_path / "mine")
    pin_data_view(at, section="Dataset library")
    at.text_input(key=editor_key(at, "potec_dir")).set_value(mine).run()
    pin_data_view(at, section="Dataset library")
    at.text_input(key=editor_key(at, DOWNLOAD_DIR_KEY)).set_value(
        str(tmp_path / "third")
    ).run()
    assert not at.exception, at.exception
    assert at.text_input(key=editor_key(at, "potec_dir")).value == mine


def test_compare_looks_in_the_download_folder_too(monkeypatch, tmp_path):
    """Dataset B for a comparison is read before its own box ever renders (and
    after every restart), so it has to default to the same folder."""
    import streamlit as st

    from scanpath_studio.ui import data_source

    monkeypatch.setenv(DOWNLOAD_DIR_ENV, str(tmp_path))
    for key in ("potec_dir", "onestop_public_dir", "onestop_variant"):
        st.session_state.pop(key, None)
    root = data_source.Public("PoTeC — Potsdam Textbook Corpus").location()
    assert root == str(tmp_path / "PoTeC")
    root = data_source.Public(ONESTOP_REGIME_CHOICES["repeated"]).location()
    assert root == str(tmp_path / "OneStop")


def _fresh_folder_state(monkeypatch, folder) -> None:
    """Point every corpus at ``folder``'s default, with no box typed into."""
    import streamlit as st

    monkeypatch.setenv(DOWNLOAD_DIR_ENV, str(folder))
    monkeypatch.setenv(dataset_registry.LOCAL_FS_ENV, "1")
    for key in ("potec_dir", "onestop_public_dir", DOWNLOAD_DIR_KEY):
        st.session_state.pop(key, None)


def _write(path, size: int):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    return path


def _onestop_reports(root, regime: str) -> list:
    """Every report the regime's dataset reads, written into ``root``."""
    from scanpath_studio.dataio import onestop

    return [
        _write(onestop.onestop_report_path(root, kind, regime, part), 10)
        for part in onestop.onestop_regime_parts(regime)
        for kind in ("ia", "fixations")
    ]


def test_a_download_lists_its_files_and_the_ones_it_shares(monkeypatch, tmp_path):
    """Two OneStop regimes read the same all-regimes reports: both list those,
    and each its own Paragraph reports."""
    _fresh_folder_state(monkeypatch, tmp_path)
    folder = tmp_path / "OneStop"
    _onestop_reports(folder, "ordinary")
    _onestop_reports(folder, "repeated")
    # A lab export kept beside the download is not part of any of them.
    _write(folder / "lacclab" / "ia_Paragraph.csv.zip", 99)

    rows = {row.name: row for row in app.downloaded_public_datasets()}
    ordinary = dataset_registry.picker_name_for(ONESTOP_REGIME_CHOICES["ordinary"])
    repeated = dataset_registry.picker_name_for(ONESTOP_REGIME_CHOICES["repeated"])
    assert set(rows) == {ordinary, repeated}
    assert {p.name for p in rows[ordinary].files.keys() - rows[repeated].files} == {
        "ia_Paragraph_ordinary.csv.zip",
        "fixations_Paragraph_ordinary.csv.zip",
    }
    shared = rows[ordinary].files.keys() & rows[repeated].files
    assert "ia_Title.csv.zip" in {p.name for p in shared}
    assert set(rows[ordinary].files.values()) == {10}
    assert rows[ordinary].folder == str(folder)


def test_datasets_of_the_same_files_are_one_download(monkeypatch, tmp_path):
    """A MECO wave's languages all read its one report: one row under the
    wave's name, and deleting it deletes the report."""
    from scanpath_studio.dataio import meco

    _fresh_folder_state(monkeypatch, tmp_path)
    monkeypatch.delitem(app.st.session_state, "meco_dir", raising=False)
    folder = tmp_path / "MECO"
    spec = meco.MECO_RELEASES["l1_wave1"]
    _write(folder / spec.fixations_file, 10)

    (row,) = app.downloaded_public_datasets()
    assert row.name == "MECO · L1 · Wave 1"
    assert {p.name for p in row.files} == {spec.fixations_file}

    app._delete_downloads(row.name, {row.choice})
    assert app.st.session_state.pop(app.DOWNLOAD_DELETED_KEY) == (row.name, 10, "")
    assert not folder.exists()


def test_any_dataset_of_a_download_names_it(monkeypatch, tmp_path):
    """A report first noticed under one of its later languages is still deleted
    when the deletion's own look finds an earlier one."""
    from scanpath_studio.dataio import meco

    _fresh_folder_state(monkeypatch, tmp_path)
    monkeypatch.delitem(app.st.session_state, "meco_dir", raising=False)
    folder = tmp_path / "MECO"
    registry = dataset_registry.public_dataset_registry()
    for choice, dataset in registry.items():
        dataset_registry.dataset_files_present(choice, dataset)
    spec = meco.MECO_RELEASES["l1_wave1"]
    _write(folder / spec.fixations_file, 10)
    later = [
        dataset.choice
        for dataset in meco.MECO.datasets
        if dataset.options["release"] == "l1_wave1"
    ][-1]
    dataset_registry._remember_files_present(later, str(folder), present=True)

    (row,) = app.downloaded_public_datasets()
    assert row.choices == (later,)
    app._delete_downloads(row.name, {row.choice})
    assert app.st.session_state.pop(app.DOWNLOAD_DELETED_KEY) == (row.name, 10, "")
    assert not folder.exists()


def test_nothing_downloaded_lists_nothing(monkeypatch, tmp_path):
    _fresh_folder_state(monkeypatch, tmp_path)
    assert app.downloaded_public_datasets() == []


def test_a_server_lists_no_downloads(monkeypatch, tmp_path):
    """Where the app may not touch local folders, the files are the server's."""
    from scanpath_studio.dataio import potec

    _fresh_folder_state(monkeypatch, tmp_path)
    monkeypatch.setenv(dataset_registry.LOCAL_FS_ENV, "0")
    monkeypatch.setattr(potec, "potec_present", lambda root: True)
    assert app.downloaded_public_datasets() == []


def test_deleting_a_download_keeps_what_others_use(monkeypatch, tmp_path):
    """Deleting one regime leaves the reports another still reads, and the
    last one takes them with it."""
    _fresh_folder_state(monkeypatch, tmp_path)
    folder = tmp_path / "OneStop"
    _onestop_reports(folder, "ordinary")
    _onestop_reports(folder, "repeated")
    ordinary = ONESTOP_REGIME_CHOICES["ordinary"]
    repeated = ONESTOP_REGIME_CHOICES["repeated"]

    app._delete_downloads("Ordinary", {ordinary})
    done = app.st.session_state.pop(app.DOWNLOAD_DELETED_KEY)
    assert done == ("Ordinary", 20, "")
    assert [row.choice for row in app.downloaded_public_datasets()] == [repeated]
    assert (folder / "ia_Title.csv.zip").is_file()

    app._delete_downloads("Repeated", {repeated})
    app.st.session_state.pop(app.DOWNLOAD_DELETED_KEY)
    assert app.downloaded_public_datasets() == []
    assert not folder.exists(), "an emptied folder goes too"


def test_a_folder_of_the_users_own_is_told_from_the_download_folder(
    monkeypatch, tmp_path
):
    _fresh_folder_state(monkeypatch, tmp_path / "downloads")
    assert app._in_download_folder(str(tmp_path / "downloads" / "PoTeC"))
    assert not app._in_download_folder(str(tmp_path / "mine" / "PoTeC"))


def test_a_corpus_download_is_measured_and_deleted_whole(monkeypatch, tmp_path):
    """OneStop's row counts a report its regimes share once, and deleting every
    regime at once leaves none of them."""
    _fresh_folder_state(monkeypatch, tmp_path)
    folder = tmp_path / "OneStop"
    reports = {*_onestop_reports(folder, "ordinary")}
    reports |= {*_onestop_reports(folder, "repeated")}
    regimes = [ONESTOP_REGIME_CHOICES[r] for r in ("ordinary", "repeated")]

    disk = app._DiskUse.now()
    assert disk.size(regimes) == 10 * len(reports)
    assert disk.folder(regimes) == str(folder)
    assert disk.size(["PoTeC"]) is None and disk.folder(["PoTeC"]) == ""

    # The files are listed and measured once, not on every rerun.
    with monkeypatch.context() as patched:
        patched.setattr(app, "_file_size", lambda path: pytest.fail(str(path)))
        assert app._DiskUse.now().size(regimes) == 10 * len(reports)

    app._delete_downloads("OneStop", regimes)
    done = app.st.session_state.pop(app.DOWNLOAD_DELETED_KEY)
    assert done == ("OneStop", 10 * len(reports), "")
    assert not folder.exists()


def test_removing_files_stays_inside_the_folder(tmp_path):
    from scanpath_studio.dataio import datasets

    root = tmp_path / "PoTeC"
    tsv = _write(root / "eyetracking_data" / "scanpaths" / "reader1.tsv", 7)
    mine = _write(root / "stimuli" / "my_notes.txt", 3)
    with pytest.raises(ValueError, match="is not a file"):
        datasets.remove_downloaded_files(root, [tsv, tmp_path / "elsewhere.tsv"])
    assert tsv.is_file(), "nothing goes when one path is outside"

    assert datasets.remove_downloaded_files(root, [tsv]) == 7
    assert not (root / "eyetracking_data").exists()
    assert mine.is_file() and root.is_dir(), "a folder that still holds files stays"


def test_potec_files_are_the_ones_its_download_writes(tmp_path):
    from scanpath_studio.dataio import potec

    root = tmp_path / "PoTeC"
    tsv = _write(root / "eyetracking_data" / "scanpaths" / "reader1.tsv", 1)
    aoi = _write(root / "stimuli" / "aoi_texts" / "b0.ias", 1)
    _write(root / "README.md", 1)
    assert potec.potec_files(root) == [tsv, aoi]
