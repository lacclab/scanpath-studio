"""The sample data downloads on first use instead of shipping in the package.

A copy without it is the package as a wheel installs it: `absent` points the
package folder and the download folder at empty folders, and `online` serves
an archive built from the repository's files on loopback, where the code
downloads from.
"""

from __future__ import annotations

import io
import os
import shutil
import socket
import subprocess
import sys
import tarfile
import threading
import time
import zipfile
from fnmatch import fnmatch
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

import scanpath_studio as sps
from scanpath_studio import cli
from scanpath_studio.dataio import data, datasets, sample_store
from scanpath_studio.shared.constants import (
    DEMO_CHOICE,
    DOWNLOAD_DIR_ENV,
    EXAMPLE_CHOICE,
    SYNTHETIC_CHOICE,
)
from tests.conftest import APP_SCRIPT, editor_key, pin_data_view, pin_view

REPO = Path(__file__).resolve().parents[1]
#: The package folder of this checkout, which holds the sample data.
CHECKOUT_SAMPLE = sample_store.package_folder()


@pytest.fixture(scope="module")
def built_archive(tmp_path_factory) -> Path:
    archive = tmp_path_factory.mktemp("archive") / sample_store.ARCHIVE_NAME
    sample_store.write_archive(CHECKOUT_SAMPLE, archive)
    return archive


@pytest.fixture
def absent(monkeypatch, tmp_path) -> Path:
    """No sample data in the package or downloaded; the folder a download
    makes."""
    package = tmp_path / "package" / "sample_data"
    package.mkdir(parents=True)
    monkeypatch.setattr(sample_store, "package_folder", lambda: package)
    monkeypatch.setenv(DOWNLOAD_DIR_ENV, str(tmp_path / "downloads"))
    return (tmp_path / "downloads" / sample_store.ARCHIVE_TAG).resolve()


@pytest.fixture
def served(tmp_path, monkeypatch):
    """An HTTP server on loopback serving ``tmp_path / "served"``; the
    archive's URL points at it. Yields the folder and the paths requested."""
    root = tmp_path / "served"
    root.mkdir()
    requests: list[str] = []

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(root), **kwargs)

        def do_GET(self):
            requests.append(self.path)
            super().do_GET()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_address[1]}/{sample_store.ARCHIVE_NAME}"
    monkeypatch.setattr(sample_store, "ARCHIVE_URL", url)
    yield root, requests
    server.shutdown()
    server.server_close()


@pytest.fixture
def online(absent, served, built_archive) -> list[str]:
    """The pinned archive on the server; the requests it received."""
    root, requests = served
    shutil.copy(built_archive, root / sample_store.ARCHIVE_NAME)
    return requests


@pytest.fixture
def offline(monkeypatch) -> str:
    """The archive's URL on a loopback port nothing listens on."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    url = f"http://127.0.0.1:{port}/{sample_store.ARCHIVE_NAME}"
    monkeypatch.setattr(sample_store, "ARCHIVE_URL", url)
    return url


def _leftovers(folder: Path) -> list[str]:
    """What a download left beside its folder: nothing but the folder itself."""
    parent = folder.parent
    if not parent.is_dir():
        return []
    return sorted(p.name for p in parent.iterdir() if p != folder)


# The archive -----------------------------------------------------------------


def test_the_repository_files_are_the_pinned_archive(built_archive, tmp_path):
    """The archive is rebuilt byte for byte from the repository, so the files
    the tests and the hosted app read are the ones every download gets. New
    sample data fails here until it is published under a new tag and pinned."""
    assert sample_store.file_sha256(built_archive) == sample_store.ARCHIVE_SHA256
    assert built_archive.stat().st_size == sample_store.ARCHIVE_SIZE
    again = tmp_path / "again.zip"
    assert sample_store.write_archive(CHECKOUT_SAMPLE, again) == (
        sample_store.ARCHIVE_SHA256
    )


def test_the_archive_holds_the_onestop_subset_and_only_it(built_archive):
    with zipfile.ZipFile(built_archive) as archive:
        names = archive.namelist()
        infos = archive.infolist()
    assert names == sorted(names)
    assert {"ia.parquet", "fixations.parquet", "raw_gaze.parquet"} <= set(names)
    assert "images/manifest.csv" in names
    assert sum(name.startswith("images/") and name.endswith(".png") for name in names)
    assert not [n for n in names if "mixed_script" in n or n.startswith("coauthor")]
    assert {info.date_time for info in infos} == {(1980, 1, 1, 0, 0, 0)}
    assert {info.compress_type for info in infos} == {zipfile.ZIP_STORED}


def test_the_build_script_prints_the_pin(tmp_path):
    result = subprocess.run(
        [
            sys.executable,
            str(REPO / "scripts" / "build_sample_data_archive.py"),
            "--out",
            str(tmp_path),
            "--check",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert sample_store.ARCHIVE_SHA256 in result.stdout
    assert (tmp_path / sample_store.ARCHIVE_NAME).is_file()


# Where the sample data is read from -----------------------------------------


def test_the_package_folder_comes_first_then_the_download(
    absent, built_archive, monkeypatch
):
    assert sample_store.sample_folder() is None
    absent.mkdir(parents=True)
    with zipfile.ZipFile(built_archive) as archive:
        archive.extractall(absent)
    assert sample_store.sample_folder() == absent
    monkeypatch.setattr(sample_store, "package_folder", lambda: CHECKOUT_SAMPLE)
    assert sample_store.sample_folder() == CHECKOUT_SAMPLE


def test_an_archive_unzipped_into_a_folder_of_its_own_is_read(
    absent, built_archive, offline
):
    """An unzip tool that puts the files in a folder named after the archive
    leaves them one level down: the one folder inside is read, and nothing is
    downloaded. With two folders inside, neither is guessed at."""
    inner = _unpacked(built_archive, absent / "scanpath-studio-sample-data-v1")
    assert sample_store.sample_folder() == inner
    assert datasets.download_sample_data() == inner
    words, _ = data.load_sample_data()
    assert not words.empty
    (absent / "other").mkdir()
    assert sample_store.sample_folder() is None


def test_a_checkout_reads_its_own_files_without_the_network(offline):
    assert datasets.download_sample_data() == CHECKOUT_SAMPLE


def test_the_download_folder_follows_the_download_dir(monkeypatch, tmp_path):
    monkeypatch.setenv(DOWNLOAD_DIR_ENV, str(tmp_path / "corpora"))
    assert sample_store.download_folder() == (
        tmp_path / "corpora" / sample_store.ARCHIVE_TAG
    )
    monkeypatch.delenv(DOWNLOAD_DIR_ENV)
    monkeypatch.setenv("SCANPATH_STUDIO_DATA_HOME", str(tmp_path / "home"))
    assert sample_store.download_folder() == (
        tmp_path / "home" / "data" / sample_store.ARCHIVE_TAG
    )


def test_reading_never_downloads(absent, offline):
    """The readers say what is missing, and the app's loader answers with no
    tables, which it offers to download, rather than waiting on the network."""
    with pytest.raises(FileNotFoundError, match="isn't downloaded yet"):
        data.read_sample_tables()
    with pytest.raises(FileNotFoundError, match="isn't downloaded yet"):
        data.read_sample_raw_gaze()
    words, fixations = data.load_sample_data()
    assert words.empty and fixations.empty
    assert data.normalized_sample_raw_gaze()[1:] == (None, None)


# The download -----------------------------------------------------------------


def test_the_download_checks_and_unpacks_the_archive_once(online, absent, capsys):
    assert datasets.download_sample_data() == absent
    assert online == [f"/{sample_store.ARCHIVE_NAME}"]
    assert sample_store.holds_sample(absent)
    assert sorted(p.relative_to(absent).as_posix() for p in absent.rglob("*.*")) == [
        name for name, _ in sample_store.archive_files(CHECKOUT_SAMPLE)
    ]
    assert _leftovers(absent) == []
    assert "Downloading the sample data" in capsys.readouterr().err
    # Found from now on, with no second request.
    assert sample_store.sample_folder() == absent
    assert datasets.download_sample_data() == absent
    assert len(online) == 1


def test_an_archive_that_is_not_the_pinned_one_is_refused(
    absent, served, built_archive
):
    root, requests = served
    tampered = bytearray(built_archive.read_bytes())
    tampered[-1] ^= 0xFF
    (root / sample_store.ARCHIVE_NAME).write_bytes(bytes(tampered))
    with pytest.raises(OSError, match="SHA-256"):
        datasets.download_sample_data()
    assert requests
    assert not absent.exists()
    assert _leftovers(absent) == []
    assert sample_store.sample_folder() is None


def test_offline_the_download_says_what_to_do(absent, offline):
    with pytest.raises(OSError, match="Couldn't download the sample data") as error:
        datasets.download_sample_data()
    assert offline in str(error.value)
    assert "internet connection" in str(error.value)
    assert not absent.exists()
    assert _leftovers(absent) == []


def test_a_missing_asset_names_the_answer(absent, served):
    with pytest.raises(OSError, match="HTTP Error 404") as error:
        datasets.download_sample_data()
    assert "internet connection" not in str(error.value)


class _Body(io.BytesIO):
    """A response that streams its bytes with no ``Content-Length``, as a
    chunked one does, then, when ``endless``, zeros for as long as it is read."""

    headers: dict[str, str] = {}

    def __init__(self, data: bytes, *, endless: bool = False):
        super().__init__(data)
        self.endless = endless
        self.sent = 0

    def read1(self, size=-1):
        chunk = super().read1(min(size, 1 << 16))
        if not chunk and self.endless:
            chunk = bytes(min(size, 1 << 16))
        self.sent += len(chunk)
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def test_a_body_past_its_size_stops_being_written_at_once():
    written: list[bytes] = []
    with pytest.raises(datasets._WrongSizeError, match="more than 100,000 bytes"):
        datasets._read_body(
            _Body(b"", endless=True), written.append, detail="x", size=100_000
        )
    assert sum(map(len, written)) <= 100_000


@pytest.mark.parametrize("body", ["longer", "shorter"])
def test_an_archive_of_another_size_is_refused_as_it_arrives(
    absent, built_archive, monkeypatch, body
):
    """A server sending more than the pinned size is cut off there, however
    long it would go on; one sending less is refused too."""
    data = built_archive.read_bytes()
    response = _Body(data, endless=True) if body == "longer" else _Body(data[:-1])
    monkeypatch.setattr(
        datasets.urllib.request, "urlopen", lambda url, **kwargs: response
    )
    with pytest.raises(OSError, match="is not the archive") as error:
        datasets.download_sample_data()
    assert f"{sample_store.ARCHIVE_SIZE:,}" in str(error.value)
    assert response.sent <= sample_store.ARCHIVE_SIZE + (1 << 16)
    assert not absent.exists()
    assert _leftovers(absent) == []


def test_an_archive_announced_at_another_size_is_refused_unread(
    absent, served, built_archive
):
    root, requests = served
    (root / sample_store.ARCHIVE_NAME).write_bytes(built_archive.read_bytes() + b"x")
    with pytest.raises(OSError, match="is not the archive") as error:
        datasets.download_sample_data()
    assert f"{sample_store.ARCHIVE_SIZE + 1:,} bytes" in str(error.value)
    assert requests
    assert not absent.exists()
    assert _leftovers(absent) == []


def _unpacked(archive: Path, folder: Path) -> Path:
    folder.mkdir(parents=True)
    with zipfile.ZipFile(archive) as unpack:
        unpack.extractall(folder)
    return folder


def test_a_complete_copy_already_in_place_is_kept(tmp_path, built_archive):
    """Another process that renamed its copy into place first keeps it: a
    download never removes a folder that holds the sample."""
    folder = _unpacked(built_archive, tmp_path / sample_store.ARCHIVE_TAG)
    (folder / "first").write_text("kept")
    staging = _unpacked(built_archive, tmp_path / "work" / "files")
    datasets._move_into_place(staging, folder)
    assert (folder / "first").read_text() == "kept"


@pytest.mark.parametrize("left", ["empty", "partial"])
def test_a_folder_that_is_not_the_sample_is_replaced(tmp_path, built_archive, left):
    folder = tmp_path / sample_store.ARCHIVE_TAG
    folder.mkdir()
    if left == "partial":
        (folder / "ia.parquet").write_bytes(b"cut short")
    staging = _unpacked(built_archive, tmp_path / "work" / "files")
    datasets._move_into_place(staging, folder)
    assert sample_store.holds_sample(folder)
    assert (folder / "ia.parquet").read_bytes() != b"cut short"
    assert not staging.exists()


def test_a_download_removes_what_killed_downloads_left(online, absent):
    """A download's own folder outlives a process killed mid-download; the next
    download removes it, but not one another download is still writing to."""
    absent.parent.mkdir(parents=True)
    killed = absent.parent / f".{absent.name}-killed"
    live = absent.parent / f".{absent.name}-live"
    for work in (killed, live):
        (work / "files").mkdir(parents=True)
        (work / f"{sample_store.ARCHIVE_NAME}.part").write_bytes(b"x" * 10)
    then = time.time() - datasets._STALE_DOWNLOAD_S - 60
    for path in (killed, *killed.rglob("*")):
        os.utime(path, (then, then))
    datasets.download_sample_data()
    assert sample_store.holds_sample(absent)
    assert _leftovers(absent) == [live.name]


def test_a_download_unpacks_into_place_whole(online, absent, monkeypatch):
    """Files appear under the folder's name only once all are unpacked: a
    failure mid-unpack leaves no folder a later read would take as complete."""
    calls = 0
    real = zipfile.ZipFile.extract

    def extract(self, member, path=None, pwd=None):
        nonlocal calls
        calls += 1
        if calls == 3:
            raise OSError("disk full")
        return real(self, member, path, pwd)

    monkeypatch.setattr(zipfile.ZipFile, "extract", extract)
    with pytest.raises(OSError, match="disk full"):
        datasets.download_sample_data()
    assert not absent.exists()
    assert _leftovers(absent) == []


# The API and the CLI ------------------------------------------------------------


def test_the_api_downloads_on_first_use(online, absent):
    words, fixations = sps.load_sample_data()
    assert len(online) == 1
    assert not words.empty and not fixations.empty
    images = words["image_path"].dropna().unique()
    assert all(Path(path).is_relative_to(absent) for path in images)
    assert all(Path(path).is_file() for path in images)
    raw_gaze = sps.load_sample_raw_gaze()
    assert not raw_gaze.empty
    assert len(online) == 1
    assert sps.download_sample_data() == absent


def test_the_api_offline_raises_the_download_error(absent, offline):
    with pytest.raises(OSError, match="Couldn't download the sample data"):
        sps.load_sample_data()


def test_render_sample_downloads_on_first_use(online, absent, tmp_path, capsys):
    out = tmp_path / "sample.html"
    cli.main(["render", "--sample", "--screen", "Paragraph", "-o", str(out)])
    assert out.stat().st_size > 0
    assert len(online) == 1
    assert sample_store.holds_sample(absent)
    err = capsys.readouterr().err
    assert "Downloading the sample data" in err
    assert sample_store.ARCHIVE_URL in err


def test_render_sample_raw_gaze_downloads_on_first_use(online, tmp_path):
    out = tmp_path / "gaze.html"
    cli.main(
        [
            "render",
            "--sample",
            "--sample-raw-gaze",
            "--screen",
            "Paragraph",
            "-o",
            str(out),
        ]
    )
    assert out.stat().st_size > 0
    assert len(online) == 1


def test_render_sample_offline_exits_with_the_reason(absent, offline, tmp_path):
    with pytest.raises(SystemExit) as stop:
        cli.main(["render", "--sample", "-o", str(tmp_path / "x.html")])
    assert "Couldn't download the sample data" in str(stop.value.code)
    assert "internet connection" in str(stop.value.code)


def test_check_sample_downloads_on_first_use(online):
    cli.main(["check", "--sample"])
    assert len(online) == 1


# The app ---------------------------------------------------------------------


def _text(at) -> str:
    return "\n".join(m.value for m in at.markdown)


def _stored_upload() -> dict[str, pd.DataFrame]:
    """A small stored dataset of the user's, read from the checkout's copy of
    the sample data, which `absent` hides from the app only."""
    words = pd.read_parquet(CHECKOUT_SAMPLE / "ia.parquet").head(40)
    fixations = pd.read_parquet(CHECKOUT_SAMPLE / "fixations.parquet").head(40)
    return {"words": words, "fixations": fixations}


def _open_from_library(at, token: str) -> None:
    """Open ``token`` with its row's button in the Dataset library: the
    missing-sample panel shows no dataset picker."""
    from scanpath_studio.ui.app import _dataset_row_slug

    pin_data_view(at, section="Dataset library")
    at.run()
    at.button(key=f"dataset_open_{_dataset_row_slug(token)}").click().run()


def _rows(at) -> pd.DataFrame:
    from scanpath_studio.ui.app import DATASET_TABLE_ROWS_KEY

    return pd.DataFrame(at.session_state[DATASET_TABLE_ROWS_KEY]).set_index("_token")


def test_a_fresh_session_without_the_sample_data_opens_the_example_study(online):
    """Without the sample data a first visit opens the example study at once,
    downloading nothing, and Select dataset lists the sample data only once it
    is here; the Dataset library lists it all along."""
    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    at.session_state["_datasets"] = {"My study": _stored_upload()}
    at.run()
    assert not at.exception, at.exception
    assert online == []
    assert at.session_state["data_source_choice"] == EXAMPLE_CHOICE
    assert "isn't here yet" not in _text(at)
    assert at.session_state["_data_source_entries"] == [EXAMPLE_CHOICE, "My study"]
    assert DEMO_CHOICE in at.session_state["_dataset_library_entries"]


def test_a_link_to_the_sample_data_offers_it_before_it_is_here(online, absent):
    """``?source=demo`` still opens the sample data without it: the picker
    lists it while it is open and the panel offers the download. Once
    downloaded, the picker keeps it after another dataset is opened."""
    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    at.query_params["source"] = "demo"
    at.run()
    assert not at.exception, at.exception
    assert online == []
    assert at.session_state["data_source_choice"] == DEMO_CHOICE
    assert DEMO_CHOICE in at.session_state["_data_source_entries"]
    assert "isn't here yet" in _text(at)
    assert "sample data hasn't been downloaded yet" in _text(at)
    assert "has no trials to show" not in _text(at)
    at.button(key="sample_data_download_main").click().run()
    assert not at.exception, at.exception
    assert len(online) == 1
    assert sample_store.holds_sample(absent)
    assert "isn't here yet" not in _text(at)
    assert at.session_state["data_source_choice"] == DEMO_CHOICE
    at.selectbox(key="data_source_picker").select(EXAMPLE_CHOICE).run()
    assert not at.exception, at.exception
    assert at.session_state["data_source_choice"] == EXAMPLE_CHOICE
    assert at.session_state["_data_source_entries"] == [EXAMPLE_CHOICE, DEMO_CHOICE]


def test_the_sample_data_opened_from_the_library_offers_the_tour_once_here(online):
    """A fresh session opens the sample data from the Dataset library: no tour
    is offered for a reading that is not there, and the download brings the
    invitation."""
    from scanpath_studio.ui.app import VIEW_SCANPATH

    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    at.run()
    assert not at.exception, at.exception
    _open_from_library(at, DEMO_CHOICE)
    assert not at.exception, at.exception
    assert at.session_state["data_source_choice"] == DEMO_CHOICE
    # Back on Scanpath View as a first visit is, where the invitation shows;
    # pinning a view counts the visit as one that skipped it.
    pin_view(at, VIEW_SCANPATH)
    del at.session_state["tour_seen"]
    at.run()
    assert not at.exception, at.exception
    assert "isn't here yet" in _text(at)
    assert not [b for b in at.button if b.key == "sample_invitation_replay"]
    at.button(key="sample_data_download_main").click().run()
    assert not at.exception, at.exception
    assert len(online) == 1
    assert "isn't here yet" not in _text(at)
    assert [b for b in at.button if b.key == "sample_invitation_replay"]


def test_sample_data_from_open_your_recordings_downloads_it(online, monkeypatch):
    """A desktop session opening empty: **Sample data** opens it and starts
    its first download itself, then offers the tour the empty page held
    back."""
    from scanpath_studio.ui.empty_start import OPEN_EMPTY_ENV

    monkeypatch.setenv(OPEN_EMPTY_ENV, "1")
    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    at.run()
    assert not at.exception, at.exception
    assert online == []
    at.button(key="open_recordings_sample").click().run()
    assert not at.exception, at.exception
    assert len(online) == 1
    assert at.session_state["data_source_choice"] == DEMO_CHOICE
    assert "isn't here yet" not in _text(at)
    assert [b for b in at.button if b.key == "sample_invitation_replay"]


def test_without_the_sample_data_the_picker_drops_it_once_another_is_open(
    online,
):
    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    at.query_params["source"] = "demo"
    at.run()
    _open_from_library(at, EXAMPLE_CHOICE)
    assert not at.exception, at.exception
    assert at.session_state["data_source_choice"] == EXAMPLE_CHOICE
    assert online == []
    assert DEMO_CHOICE not in at.session_state["_data_source_entries"]
    assert DEMO_CHOICE in at.session_state["_dataset_library_entries"]


def test_a_failed_download_says_how_to_fetch_the_archive_by_hand(absent, offline):
    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    at.query_params["source"] = "demo"
    at.run()
    at.button(key="sample_data_download_main").click().run()
    assert not at.exception, at.exception
    (failure,) = [e.value for e in at.error if "Download failed" in e.value]
    assert "Couldn't download the sample data" in failure
    assert f"Download {offline} on another computer" in failure
    assert f"`{sample_store.ARCHIVE_TAG}` folder named above" in failure
    assert "copy them into" not in failure


# l7_183's reading of the demo's 2_2_2_Adv: 11 question-preview fixations
# before its paragraph (tests/test_demo_screens.py).
READER_B, TRIAL_B = "l7_183", "l7_183_2_2_2_Adv"


def test_a_link_comparing_with_the_demo_waits_for_the_sample_data(
    absent, built_archive
):
    """A link's B in the demo that names no screen opens on its paragraph,
    its window shifted by the fixations before it, which only the sample data
    can count: before it is downloaded B is not ready, and is seeded on the
    first run that finds it."""
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.query_params.update(
        ui="full",
        source="synthetic",
        participant="synthetic",
        trial_id="synthetic_2line_demo",
        compare=f"{READER_B}:{TRIAL_B}",
        cmp_source="demo",
        cmp_b_fix_range="3,10",
    )
    at.run().run()
    assert not at.exception, at.exception
    assert "single_compare_screen_id" not in at.session_state
    assert tuple(at.session_state["single_compare_fix_range"]) == (3, 10)
    _unpacked(built_archive, absent)
    at.run()
    assert not at.exception, at.exception
    assert at.session_state["single_compare_screen_id"] == "Paragraph"
    assert tuple(at.session_state["single_compare_fix_range"]) == (14, 21)


def _compare_with_the_absent_demo() -> AppTest:
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.query_params.update(
        ui="full",
        v="2",
        source="synthetic",
        compare=f"{READER_B}:{TRIAL_B}",
        cmp_source="demo",
        cmp_screen="Questions",
    )
    at.run().run()
    assert not at.exception, at.exception
    return at


def test_a_linked_b_waiting_for_the_sample_data_keeps_its_screen(absent, built_archive):
    at = _compare_with_the_absent_demo()
    _unpacked(built_archive, absent)
    for _ in range(2):
        at.run()
        assert not at.exception, at.exception
        compare = at.session_state["_share_selection"]["compare"]
        assert (compare["participant_id"], compare["trial_id"]) == (READER_B, TRIAL_B)
        assert at.session_state["single_compare_screen_id"] == "Questions"


def test_picking_another_dataset_for_b_drops_the_waiting_reading(absent):
    at = _compare_with_the_absent_demo()
    at.selectbox(key=editor_key(at, "cmp_dataset")).set_value("This dataset").run()
    assert not at.exception, at.exception
    assert "_pending_compare" not in at.session_state
    assert "single_compare_screen_id" not in at.session_state
    assert not [w for w in at.warning if "Couldn't restore" in w.value]


def test_scanpath_b_offers_the_sample_data_download_where_it_is_picked(online):
    """B's notice downloads the sample data itself: opening the demo as the
    main dataset would take it out of B's choices and lose the link's B."""
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.query_params.update(
        ui="full",
        source="synthetic",
        participant="synthetic",
        trial_id="synthetic_2line_demo",
        compare=f"{READER_B}:{TRIAL_B}",
        cmp_source="demo",
        cmp_b_fix_range="3,10",
    )
    at.run().run()
    assert not at.exception, at.exception
    assert "sample data isn't downloaded yet" in "\n".join(c.value for c in at.caption)
    at.button(key="compare_sample_data_download").click().run()
    assert not at.exception, at.exception
    assert len(online) == 1
    assert at.session_state["data_source_choice"] == SYNTHETIC_CHOICE
    assert at.session_state["cmp_dataset"] == DEMO_CHOICE
    assert at.session_state["single_compare_screen_id"] == "Paragraph"
    assert tuple(at.session_state["single_compare_fix_range"]) == (14, 21)
    assert not [b for b in at.button if b.key == "compare_sample_data_download"]


def test_scanpath_b_names_the_folder_when_its_download_fails(absent, offline):
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.query_params.update(
        ui="full",
        source="synthetic",
        participant="synthetic",
        trial_id="synthetic_2line_demo",
        compare=f"{READER_B}:{TRIAL_B}",
        cmp_source="demo",
    )
    at.run().run()
    at.button(key="compare_sample_data_download").click().run()
    assert not at.exception, at.exception
    (failure,) = [e.value for e in at.error if "Download failed" in e.value]
    assert f"Download {offline} on another computer" in failure
    assert f"unzip it into `{absent}`" in failure


def test_the_library_lists_the_sample_data_as_not_downloaded(online):
    """Its row reads *Not downloaded* until it is opened and downloaded, the
    way a public dataset's does."""
    from scanpath_studio.ui.app import _dataset_row_slug

    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    at.session_state["data_source_choice"] = SYNTHETIC_CHOICE
    pin_data_view(at, section="Dataset library")
    at.run()
    assert not at.exception, at.exception
    assert _rows(at).loc[DEMO_CHOICE, "Status"] == "Not downloaded"
    at.button(key=f"dataset_open_{_dataset_row_slug(DEMO_CHOICE)}").click()
    pin_data_view(at)
    at.run()
    assert not at.exception, at.exception
    assert at.session_state["data_source_choice"] == DEMO_CHOICE
    assert online == []
    at.button(key="sample_data_download_main").click().run()
    assert not at.exception, at.exception
    assert len(online) == 1
    pin_data_view(at, section="Dataset library")
    at.run()
    assert _rows(at).loc[DEMO_CHOICE, "Status"] == "Loaded"


# Packaging ---------------------------------------------------------------------


def _package_data_patterns() -> list[str]:
    import tomllib

    config = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    return config["tool"]["setuptools"]["package-data"]["scanpath_studio"]


def _subset_files() -> list[str]:
    return sorted(
        path.relative_to(CHECKOUT_SAMPLE.parent).as_posix()
        for pattern in sample_store.REPOSITORY_ONLY
        for path in CHECKOUT_SAMPLE.glob(pattern)
    )


def test_no_package_data_pattern_takes_the_subset():
    subset = _subset_files()
    assert len(subset) == len(sample_store.archive_files(CHECKOUT_SAMPLE)) + 2
    shipped = [
        name
        for name in subset
        for pattern in _package_data_patterns()
        if fnmatch(name, pattern)
    ]
    assert shipped == []


def test_the_wheel_ships_the_small_examples_but_not_the_subset(tmp_path):
    """Built the way publish.yml builds it: the sdist, then the wheel from it,
    from a copy of the checkout's files, so nothing a local build left behind
    (an ``.egg-info``, ``build/``) can add files."""
    uv = shutil.which("uv")
    git = shutil.which("git")
    if uv is None or git is None:
        pytest.skip("building the wheel needs uv and git")
    listed = subprocess.run(
        [git, "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=REPO,
        capture_output=True,
        check=True,
    ).stdout.decode()
    keep = ("scanpath_studio/", "pyproject.toml", "MANIFEST.in", "README.md")
    source = tmp_path / "source"
    wanted = [
        name
        for name in filter(None, listed.split("\0"))
        if (name.startswith(keep) or name in ("LICENSE", "NOTICE"))
        and (REPO / name).is_file()
    ]
    for name in wanted:
        (source / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO / name, source / name)
    subprocess.run(
        [uv, "build", "--out-dir", str(tmp_path / "dist"), str(source)],
        capture_output=True,
        check=True,
    )
    (wheel,) = (tmp_path / "dist").glob("*.whl")
    names = zipfile.ZipFile(wheel).namelist()
    assert not set(_subset_files()) & set(names)
    assert not [n for n in names if "sample_data/images/" in n]
    assert "scanpath_studio/sample_data/mixed_script_words.csv" in names
    assert "scanpath_studio/sample_data/coauthor/README.md" in names
    assert "scanpath_studio/sample_data/example_study/raw_gaze.parquet" in names
    assert "scanpath_studio/dataio/sample_store.py" in names
    (sdist,) = (tmp_path / "dist").glob("*.tar.gz")
    with tarfile.open(sdist) as archive:
        members = archive.getnames()
    subset = ("/sample_data/ia.parquet", "/sample_data/raw_gaze.parquet")
    assert not [m for m in members if m.endswith(subset)]
    assert [m for m in members if m.endswith("/example_study/raw_gaze.parquet")]
