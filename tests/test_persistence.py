from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import pytest

from scanpath_studio.dataio import persistence
from scanpath_studio.dataio.annotations import ANNOTATIONS_STATE_KEY
from scanpath_studio.dataio.data_fields import TableKind
from scanpath_studio.dataio.persistence import (
    cache_status,
    clear_local_state,
    forget_state,
    human_size,
    is_loopback_url,
    persistence_enabled,
    persistence_paused,
    restore_local_state,
    restore_state,
    restored_from_cache,
    restored_summary,
    save_local_state,
    save_state,
)
from scanpath_studio.shared.constants import (
    DATASET_ALIASES_KEY,
    DATASET_DESCRIPTIONS_KEY,
    GUIDE_RETURN_KEY,
    VIEW_CORPUS,
    VIEW_SCANPATH,
)
from scanpath_studio.shared.session_keys import DESIGN_PRESETS, SINGLE_COMPARE_TOGGLE
from tests.conftest import is_restored


def _dataset():
    return {
        "words": pd.DataFrame({"trial_id": ["t1"], "text": ["hello"]}),
        "fixations": pd.DataFrame({"trial_id": ["t1"], "duration_ms": [120]}),
        "raw_gaze": pd.DataFrame(),
        "filter_fields": ["condition"],
        "composite_trial_columns": ["participant", "item"],
        "schemas": {"words": {"trial": "trial_id"}},
    }


def _manifest(root):
    return json.loads((root / "manifest.json").read_text(encoding="utf-8"))


def _frame_files(root, name):
    """Where the manifest keeps one dataset's frames — a fresh name per write,
    so read from it rather than derived from the dataset's name."""
    frames = _manifest(root)["datasets"][name]["frames"]
    return {key: root / relative for key, relative in frames.items()}


def _sidecar(root):
    """The metadata tables' file the manifest names (versioned)."""
    return root / _manifest(root)["metadata"]["file"]


def test_enabled_only_for_loopback_without_override():
    assert persistence_enabled("http://localhost:8501", {})
    assert persistence_enabled("http://127.0.0.1:8501/path", {})
    assert not persistence_enabled("https://scanpath-studio.example", {})
    assert persistence_enabled(
        "https://public.example", {"SCANPATH_STUDIO_PERSIST": "1"}
    )
    assert not persistence_enabled(
        "http://localhost:8501", {"SCANPATH_STUDIO_PERSIST": "0"}
    )


class TestTheGateTrustsTheServerNotTheBrowser:
    """Inside a Streamlit server the gate reads ``server.address``.

    Never ``st.context.url``: Streamlit copies that from the browser's own
    message, so a peer on the network could connect to an all-interfaces server
    claiming ``http://localhost/`` and get the owner's cached datasets.
    """

    @pytest.fixture
    def serving(self, monkeypatch):
        from streamlit import config, runtime

        monkeypatch.setattr(runtime, "exists", lambda: True)
        before = config.get_option("server.address")
        yield lambda address: config.set_option("server.address", address)
        config.set_option("server.address", before)

    def test_a_claimed_localhost_url_is_not_enough(self, serving):
        serving(None)  # Streamlit's default: every interface
        assert not persistence_enabled("http://localhost:8501", {})
        serving("0.0.0.0")
        assert not persistence_enabled("http://127.0.0.1:8501", {})

    @pytest.mark.parametrize("address", ["127.0.0.1", "::1", "[::1]", "localhost"])
    def test_a_loopback_bound_server_persists(self, serving, address):
        serving(address)
        assert persistence_enabled("https://any.example", {})
        assert persistence.server_bound_to_loopback()

    def test_the_environment_still_wins_both_ways(self, serving):
        serving(None)
        assert persistence_enabled("", {"SCANPATH_STUDIO_PERSIST": "1"})
        serving("127.0.0.1")
        assert not persistence_enabled("", {"SCANPATH_STUDIO_PERSIST": "0"})

    def test_cache_status_reports_the_same_gate(self, serving, tmp_path):
        serving(None)
        assert not cache_status(tmp_path, url="http://localhost", environ={})["enabled"]
        serving("127.0.0.1")
        assert cache_status(tmp_path, url="", environ={})["enabled"]


def test_the_desktop_app_binds_loopback_so_it_keeps_its_cache():
    """The cache follows the bind address, so the launcher's is load-bearing."""
    import re
    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[1] / "desktop" / "launcher.py"
    ).read_text(encoding="utf-8")
    bound = re.findall(r'"--server\.address=([^"]+)"', source)
    assert bound, "desktop/launcher.py no longer passes --server.address"
    assert all(persistence._is_loopback_host(address) for address in bound), bound


def test_is_loopback_url_is_independent_of_persistence_overrides():
    assert is_loopback_url("http://localhost:8501")
    assert is_loopback_url("http://127.0.0.1:8501/path")
    assert is_loopback_url("http://[::1]:8501")
    assert not is_loopback_url("https://scanpath-studio.example")


def test_round_trip_datasets_settings_mappings_and_annotations(tmp_path):
    source = {
        "_datasets": {"My corpus": _dataset()},
        "data_source_choice": "My corpus",
        "global_show_heatmap": False,
        "global_word_hover_fields": ["text", "surprisal"],
        "col_map_fix_x": "gaze_x",
        "trial_annotations": {
            ("p1", "t1"): {"star": True, "tags": ["Review"], "note": "check"}
        },
        # Descriptions, for an upload and for a built-in alike.
        "_dataset_descriptions": {"My corpus": "A pilot.", "Bundled demo": ""},
    }
    assert save_state(source, tmp_path)
    restored = {}
    assert restore_state(restored, tmp_path)
    assert restored["_dataset_descriptions"] == {
        "My corpus": "A pilot.",
        "Bundled demo": "",
    }
    pd.testing.assert_frame_equal(
        restored["_datasets"]["My corpus"]["words"],
        source["_datasets"]["My corpus"]["words"],
    )
    assert restored["data_source_choice"] == "My corpus"
    assert restored["global_show_heatmap"] is False
    assert restored["global_word_hover_fields"] == ["text", "surprisal"]
    assert restored["col_map_fix_x"] == "gaze_x"
    # The store named no dataset and the upload has no such trial, so
    # the entry waits for the first built-in or corpus opened — not the upload.
    import scanpath_studio.dataio.annotations as annotations_mod

    annotations_mod.activate_dataset(restored, restored["data_source_choice"])
    assert restored["trial_annotations"] == {}
    annotations_mod.activate_dataset(restored, "Bundled demo")
    assert restored["trial_annotations"][("p1", "t1")]["note"] == "check"


def test_closing_during_a_guide_restores_original_view_and_keeps_user_edits(tmp_path):
    original = {
        "main_nav": VIEW_CORPUS,
        "single_animate": False,
        SINGLE_COMPARE_TOGGLE: True,
        "global_autoplay": False,
    }
    session = original.copy()
    assert save_state(session, tmp_path)
    session.update(
        {
            GUIDE_RETURN_KEY: original,
            "main_nav": VIEW_SCANPATH,
            "single_animate": True,
            SINGLE_COMPARE_TOGGLE: False,
            "global_autoplay": True,
        }
    )
    assert not save_state(session, tmp_path)

    session["single_trial_id"] = "second reading"
    assert save_state(session, tmp_path)
    restored = {}
    assert restore_state(restored, tmp_path)
    assert {key: restored[key] for key in original} == original
    assert restored["single_trial_id"] == "second reading"
    assert GUIDE_RETURN_KEY not in restored
    assert session["main_nav"] == VIEW_SCANPATH


class TestADatasetWithoutRawGaze:
    """A dataset with no raw gaze stores no raw-gaze file, and restores with
    the empty frame it had — from this cache and from one that still holds the
    empty file an earlier save wrote."""

    def test_no_raw_gaze_file_is_written(self, tmp_path):
        assert save_state({"_datasets": {"Corpus": _dataset()}}, tmp_path)
        entry = _manifest(tmp_path)["datasets"]["Corpus"]
        assert set(entry["frames"]) == {"words", "fixations"}
        assert entry["rows"] == {"words": 1, "fixations": 1, "raw_gaze": 0}
        assert not list((tmp_path / "datasets").glob("*raw_gaze*"))

        restored = {}
        assert restore_state(restored, tmp_path)
        gaze = restored["_datasets"]["Corpus"]["raw_gaze"]
        assert isinstance(gaze, pd.DataFrame) and gaze.empty
        assert cache_status(tmp_path)["datasets"][0]["rows"]["raw_gaze"] == 0

    def test_raw_gaze_with_rows_is_still_written(self, tmp_path):
        dataset = {**_dataset(), "raw_gaze": pd.DataFrame({"x": [1.0], "y": [2.0]})}
        assert save_state({"_datasets": {"Corpus": dataset}}, tmp_path)
        assert _frame_files(tmp_path, "Corpus")["raw_gaze"].is_file()
        restored = {}
        assert restore_state(restored, tmp_path)
        pd.testing.assert_frame_equal(
            restored["_datasets"]["Corpus"]["raw_gaze"], dataset["raw_gaze"]
        )

    def test_an_older_cache_with_the_empty_file_still_restores(self, tmp_path):
        assert save_state({"_datasets": {"Corpus": _dataset()}}, tmp_path)
        manifest = _manifest(tmp_path)
        legacy = "datasets/0123456789abcdef-raw_gaze.parquet"
        pd.DataFrame().to_parquet(tmp_path / legacy)
        manifest["datasets"]["Corpus"]["frames"]["raw_gaze"] = legacy
        (tmp_path / "manifest.json").write_text(json.dumps(manifest), "utf-8")

        restored = {}
        assert restore_state(restored, tmp_path)
        assert restored["_datasets"]["Corpus"]["raw_gaze"].empty
        assert not persistence.failed_datasets(restored)
        # The next save reuses the entry it restored, the old file with it.
        restored["global_show_heatmap"] = True
        assert save_state(restored, tmp_path)
        assert _frame_files(tmp_path, "Corpus")["raw_gaze"].is_file()


class TestAnnotationsModuleImport:
    """`scanpath_studio/__init__.py` has `from __future__ import annotations`,
    so the package attribute `annotations` is the `__future__` feature object:
    `from scanpath_studio import annotations` binds *that*, not the module in
    `dataio`, and every call on it raises AttributeError. The CLI's
    `cache` command imports persistence alone, which is exactly that state."""

    def _written_cache(self, tmp_path):
        import scanpath_studio.dataio.annotations as annotations_mod

        session: dict = {}
        annotations_mod.activate_dataset(session, "A")
        session[ANNOTATIONS_STATE_KEY][("p1", "t1")] = {
            "star": True,
            "tags": [],
            "note": "",
        }
        assert save_state(session, tmp_path)
        return tmp_path

    def test_cache_status_counts_annotations_in_a_fresh_interpreter(self, tmp_path):
        import subprocess
        import sys

        root = self._written_cache(tmp_path)
        probe = (
            "import json, sys; from pathlib import Path\n"
            "from scanpath_studio.dataio.persistence import cache_status\n"
            "s = cache_status(Path(sys.argv[1]))\n"
            "print(json.dumps([s['readable'], s['annotations']]))\n"
        )
        out = subprocess.run(
            [sys.executable, "-c", probe, str(root)],
            capture_output=True,
            text=True,
            check=True,
        )
        assert json.loads(out.stdout.strip().splitlines()[-1]) == [True, 1]

    def test_the_cli_cache_command_reads_it_in_a_fresh_interpreter(self, tmp_path):
        import os
        import subprocess
        import sys

        root = self._written_cache(tmp_path)
        out = subprocess.run(
            [sys.executable, "-m", "scanpath_studio", "cache", "--json"],
            capture_output=True,
            text=True,
            check=True,
            env={**os.environ, persistence.STATE_DIR_ENV_VAR: str(root)},
        )
        status = json.loads(out.stdout[out.stdout.index("{") :])
        assert status["readable"] is True
        assert status["annotations"] == 1

    def test_no_module_imports_the_submodule_the_fragile_way(self):
        import re
        from pathlib import Path

        package = Path(persistence.__file__).parents[1]
        fragile = re.compile(
            r"^\s*from\s+(\.\.|scanpath_studio)\s+import\s+[^\n]*\bannotations\b",
            re.MULTILINE,
        )
        offenders = [
            path.name
            for path in package.rglob("*.py")
            if fragile.search(path.read_text(encoding="utf-8"))
        ]
        assert not offenders, (
            f"{offenders}: use `import scanpath_studio.dataio.annotations as <alias>` "
            "or `from .annotations import …` instead"
        )


def _edit_from_process(
    cache, reader, restored, first_read, second_attempt, second_read, release
):
    import scanpath_studio.dataio.annotations as annotations_mod

    session = {}
    assert restore_state(session, cache)
    annotations_mod.activate_dataset(session, "Lab")
    session[ANNOTATIONS_STATE_KEY][(reader, "trial")] = {"note": reader}
    restored.wait(timeout=30)
    merge = persistence._merge_saved_annotations

    def at_snapshot(base, local, disk):
        if reader == "01":
            first_read.set()
            assert release.wait(timeout=30)
        else:
            second_read.set()
        return merge(base, local, disk)

    persistence._merge_saved_annotations = at_snapshot
    if reader == "02":
        assert first_read.wait(timeout=30)
        second_attempt.set()
    assert save_state(session, cache)


def test_two_processes_cannot_replace_the_same_annotation_snapshot(
    tmp_path, monkeypatch
):
    import multiprocessing
    import sys
    import types

    import scanpath_studio.dataio.annotations as annotations_mod

    base = {"data_source_choice": "Lab"}
    annotations_mod.activate_dataset(base, "Lab")
    assert save_state(base, tmp_path)
    ctx = multiprocessing.get_context("spawn")
    restored = ctx.Barrier(2)
    first_read, second_attempt, second_read, release = [ctx.Event() for _ in range(4)]
    workers = [
        ctx.Process(
            target=_edit_from_process,
            args=(
                tmp_path,
                reader,
                restored,
                first_read,
                second_attempt,
                second_read,
                release,
            ),
        )
        for reader in ("01", "02")
    ]
    # AppTest can leave a generated Streamlit script as __main__. Spawn only
    # needs this module's worker function, not a copy of that app session.
    with monkeypatch.context() as patch:
        patch.setitem(sys.modules, "__main__", types.ModuleType("__main__"))
        for worker in workers:
            worker.start()
    try:
        assert second_attempt.wait(timeout=30)
        # The first worker has read the old manifest and is waiting to publish.
        # Even the second worker's read must wait until that publication.
        assert not second_read.wait(timeout=0.5)
        release.set()
        for worker in workers:
            worker.join(timeout=30)
            assert worker.exitcode == 0
    finally:
        release.set()
        for worker in workers:
            if worker.is_alive():
                worker.terminate()
            worker.join(timeout=5)
    session = {}
    assert restore_state(session, tmp_path)
    annotations_mod.activate_dataset(session, "Lab")
    assert {
        reader: note["note"]
        for (reader, _), note in session[ANNOTATIONS_STATE_KEY].items()
    } == {"01": "01", "02": "02"}


@pytest.mark.parametrize("legacy", [False, True])
def test_read_only_cache_can_be_restored_with_or_without_a_lock_file(
    tmp_path, monkeypatch, legacy
):
    import errno
    from pathlib import Path

    assert save_state({"_datasets": {"Lab": _dataset()}}, tmp_path)
    sidecar = tmp_path / persistence._CACHE_LOCK_FILE
    if legacy:
        sidecar.unlink()
    original_open = Path.open

    def read_only(path, mode="r", *args, **kwargs):
        if path == sidecar and mode == "a+b":
            raise OSError(errno.EROFS, "read-only cache")
        return original_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", read_only)
    session = {}
    assert restore_state(session, tmp_path)
    assert "Lab" in session["_datasets"]


def test_unreadable_cache_lock_pauses_saving_until_reopened(tmp_path, monkeypatch):
    from pathlib import Path

    assert save_state({"_datasets": {"Lab": _dataset()}}, tmp_path)
    manifest = tmp_path / "manifest.json"
    saved = manifest.read_bytes()
    sidecar = tmp_path / persistence._CACHE_LOCK_FILE
    original_open = Path.open

    def unreadable(path, *args, **kwargs):
        if path == sidecar:
            raise PermissionError("Lock is unreadable")
        return original_open(path, *args, **kwargs)

    monkeypatch.setenv("SCANPATH_STUDIO_PERSIST", "1")
    monkeypatch.setattr(persistence, "state_directory", lambda: tmp_path)
    session = {}
    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", unreadable)
        assert not restore_local_state(session, "http://localhost")
    assert persistence.persistence_paused(session)
    assert "permission denied" in persistence.cache_failure(session)
    assert not save_local_state(session, "http://localhost")
    assert manifest.read_bytes() == saved
    fresh = {}
    assert restore_local_state(fresh, "http://localhost")
    assert "Lab" in fresh["_datasets"]


class TestAnnotationsPerDataset:
    """The cache keeps each dataset's annotations as its own."""

    STAR = {"star": True, "tags": ["Review"], "note": "A's note."}
    NOTE = {"star": False, "tags": [], "note": "B's note."}

    def test_stale_tab_keeps_its_note_and_cannot_remove_a_newer_dataset(
        self, tmp_path, monkeypatch
    ):
        import scanpath_studio.dataio.annotations as ann

        monkeypatch.setenv(persistence.STATE_DIR_ENV_VAR, str(tmp_path))
        monkeypatch.setenv(persistence.PERSIST_ENV_VAR, "1")
        url = "http://localhost"
        assert save_state({"_datasets": {"A": _dataset()}}, tmp_path)
        newer, older = {}, {}
        for tab in (newer, older):
            assert restore_state(tab, tmp_path)
            ann.activate_dataset(tab, "A")

        newer["_datasets"]["B"] = _dataset()
        assert save_local_state(newer, url)
        saved = (tmp_path / "manifest.json").read_bytes()
        for note in ("Check this fixation", "Keep this edit too"):
            older[ANNOTATIONS_STATE_KEY][("p1", "t1")] = {**self.NOTE, "note": note}
            assert not save_local_state(older, url)
            assert (tmp_path / "manifest.json").read_bytes() == saved
            assert ann.cache_payload(older)["datasets"]["A"][0]["note"] == note
            assert "this tab" in older[persistence.SAVE_CONFLICT_KEY]

        fresh = {}
        assert restore_state(fresh, tmp_path)
        assert set(fresh["_datasets"]) == {"A", "B"}
        pd.testing.assert_frame_equal(
            fresh["_datasets"]["B"]["words"], _dataset()["words"]
        )
        ann.activate_dataset(fresh, "A")
        assert not fresh[ANNOTATIONS_STATE_KEY]

    def test_two_local_sessions_merge_independent_edits_and_detect_a_conflict(
        self, tmp_path
    ):
        import scanpath_studio.dataio.annotations as ann

        base = {"data_source_choice": "Pilot"}
        ann.activate_dataset(base, "Pilot")
        base[ANNOTATIONS_STATE_KEY][("01", "a")] = dict(self.STAR)
        save_state(base, tmp_path)

        def reopen():
            state = {}
            assert restore_state(state, tmp_path)
            ann.activate_dataset(state, "Pilot")
            return state

        first, second = reopen(), reopen()
        first[ANNOTATIONS_STATE_KEY][("01", "b", "2")] = dict(self.NOTE)
        del second[ANNOTATIONS_STATE_KEY][("01", "a")]
        assert save_state(first, tmp_path) and save_state(second, tmp_path)
        assert reopen()[ANNOTATIONS_STATE_KEY] == {("01", "b", "2"): self.NOTE}

        first, second = reopen(), reopen()
        key = ("01", "b", "2")
        first[ANNOTATIONS_STATE_KEY][key] = dict(self.STAR)
        second[ANNOTATIONS_STATE_KEY][key] = {**self.NOTE, "note": "Reviewer B"}
        assert save_state(first, tmp_path)
        with pytest.raises(persistence.AnnotationConflictError, match="01 / b / 2"):
            save_state(second, tmp_path)
        assert second[ANNOTATIONS_STATE_KEY][key]["note"] == "Reviewer B"
        assert reopen()[ANNOTATIONS_STATE_KEY][key] == self.STAR

    def test_two_reviewers_on_different_trials_both_keep_their_notes(
        self, tmp_path, monkeypatch
    ):
        """Each tab's page, trial and plot settings are its own: the last save
        wins them, and they never stop two tabs' notes from merging."""
        import scanpath_studio.dataio.annotations as ann
        from scanpath_studio.dataio.dataset_identity import dataset_share_id

        monkeypatch.setenv(persistence.STATE_DIR_ENV_VAR, str(tmp_path))
        monkeypatch.setenv(persistence.PERSIST_ENV_VAR, "1")
        url = "http://localhost"
        base = {"_datasets": {"Pilot": _dataset()}, "data_source_choice": "Pilot"}
        dataset_share_id(base, "Pilot")  # as the Add-dataset wizard does
        ann.activate_dataset(base, "Pilot")
        assert save_state(base, tmp_path)

        def reopen():
            state = {}
            assert restore_state(state, tmp_path)
            ann.activate_dataset(state, "Pilot")
            return state

        a, b = reopen(), reopen()
        a.update(single_trial_id="01__b", main_nav="corpus", global_show_heatmap=True)
        a[ANNOTATIONS_STATE_KEY][("01", "b")] = dict(self.STAR)
        b.update(single_trial_id="01__c", global_show_heatmap=False)
        b[ANNOTATIONS_STATE_KEY][("01", "c")] = dict(self.NOTE)
        assert save_local_state(a, url)
        assert save_local_state(b, url)
        assert persistence.SAVE_CONFLICT_KEY not in b
        fresh = reopen()
        assert set(fresh[ANNOTATIONS_STATE_KEY]) == {("01", "b"), ("01", "c")}
        assert fresh["single_trial_id"] == "01__c"
        assert fresh["global_show_heatmap"] is False

        # Both tabs go on saving, each edit merged into the other's.
        b[ANNOTATIONS_STATE_KEY][("01", "d")] = dict(self.NOTE)
        assert save_local_state(b, url)
        a["single_trial_id"] = "01__e"
        a[ANNOTATIONS_STATE_KEY][("01", "e")] = dict(self.STAR)
        assert save_local_state(a, url)
        assert persistence.SAVE_CONFLICT_KEY not in a
        fresh = reopen()
        assert {key[1] for key in fresh[ANNOTATIONS_STATE_KEY]} == {"b", "c", "d", "e"}
        assert fresh["single_trial_id"] == "01__e"

    def test_an_unresolved_conflict_writes_no_files_on_each_rerun(
        self, tmp_path, monkeypatch
    ):
        import scanpath_studio.dataio.annotations as ann

        base = {"data_source_choice": "Pilot"}
        ann.activate_dataset(base, "Pilot")
        base[ANNOTATIONS_STATE_KEY][("01", "a")] = dict(self.STAR)
        assert save_state(base, tmp_path)
        first, second = {}, {}
        for tab in (first, second):
            assert restore_state(tab, tmp_path)
            ann.activate_dataset(tab, "Pilot")
        first[ANNOTATIONS_STATE_KEY][("01", "a")] = dict(self.NOTE)
        assert save_state(first, tmp_path)

        writes = []
        for name in ("_atomic_parquet", "_atomic_text"):
            monkeypatch.setattr(
                persistence, name, lambda *args, name=name: writes.append(name)
            )
        second["_datasets"] = {"Unsaved": _dataset()}
        second[ANNOTATIONS_STATE_KEY][("01", "a")] = {**self.NOTE, "note": "Mine"}
        for heatmap in (True, False, True):
            second["global_show_heatmap"] = heatmap  # a rerun with a change
            with pytest.raises(persistence.AnnotationConflictError):
                save_state(second, tmp_path)
        assert writes == []
        assert not (tmp_path / "datasets").exists() or not any(
            (tmp_path / "datasets").iterdir()
        )

    @pytest.mark.parametrize(
        "work",
        [
            {DATASET_DESCRIPTIONS_KEY: {"Pilot": "Reviewer A's words"}},
            {DATASET_ALIASES_KEY: {"Pilot": "Renamed by A"}},
            {DESIGN_PRESETS: {"A's design": {}}},
        ],
    )
    def test_another_tabs_work_on_its_datasets_still_conflicts(self, tmp_path, work):
        base = {"_datasets": {"Pilot": _dataset()}}
        assert save_state(base, tmp_path)
        a, b = {}, {}
        for tab in (a, b):
            assert restore_state(tab, tmp_path)
        a.update(work)
        assert save_state(a, tmp_path)
        b["global_show_heatmap"] = True
        with pytest.raises(persistence.RecoveryConflictError):
            save_state(b, tmp_path)

    def test_two_datasets_with_colliding_ids_round_trip_apart(self, tmp_path):
        import scanpath_studio.dataio.annotations as annotations_mod

        session: dict = {"data_source_choice": "B"}
        annotations_mod.activate_dataset(session, "A")
        session[ANNOTATIONS_STATE_KEY][("p1", "t1")] = dict(self.STAR)
        annotations_mod.activate_dataset(session, "B")
        session[ANNOTATIONS_STATE_KEY][("p1", "t1")] = dict(self.NOTE)
        assert save_state(session, tmp_path)
        manifest = json.loads((tmp_path / "manifest.json").read_text("utf-8"))
        assert set(manifest["annotations"]["datasets"]) == {"A", "B"}
        assert cache_status(tmp_path)["annotations"] == 2

        restored: dict = {}
        assert restore_state(restored, tmp_path)
        assert restored_summary(restored)["annotations"] == 2
        annotations_mod.activate_dataset(restored, restored["data_source_choice"])
        assert restored[ANNOTATIONS_STATE_KEY] == {("p1", "t1"): self.NOTE}
        annotations_mod.activate_dataset(restored, "A")
        assert restored[ANNOTATIONS_STATE_KEY] == {("p1", "t1"): self.STAR}

    def test_a_switch_is_a_change_the_cache_saves(self, tmp_path):
        import scanpath_studio.dataio.annotations as annotations_mod

        session: dict = {}
        annotations_mod.activate_dataset(session, "A")
        session[ANNOTATIONS_STATE_KEY][("p1", "t1")] = dict(self.STAR)
        assert save_state(session, tmp_path)
        annotations_mod.activate_dataset(session, "B")
        session[ANNOTATIONS_STATE_KEY][("p1", "t1")] = dict(self.NOTE)
        assert save_state(session, tmp_path)
        manifest = json.loads((tmp_path / "manifest.json").read_text("utf-8"))
        assert set(manifest["annotations"]["datasets"]) == {"A", "B"}

    def test_unassigned_annotations_go_to_the_dataset_it_had_open(self, tmp_path):
        """A manifest's unassigned annotations name no dataset. The session it
        restores opens on the dataset the manifest had selected, which adopts
        them; the next save writes them back under that name — once."""
        import scanpath_studio.dataio.annotations as annotations_mod

        manifest = {
            "schema": persistence.SCHEMA_VERSION,
            "datasets": {},
            "session": {"data_source_choice": "Bundled demo"},
            "annotations": {
                "datasets": {},
                "unassigned": [
                    {
                        "participant_id": "p1",
                        "trial_id": "t1",
                        "star": True,
                        "tags": ["Review"],
                        "note": "kept",
                    }
                ],
            },
        }
        (tmp_path / "manifest.json").write_text(json.dumps(manifest), "utf-8")
        assert cache_status(tmp_path)["annotations"] == 1

        session: dict = {}
        assert restore_state(session, tmp_path)
        assert restored_summary(session)["annotations"] == 1
        # `app.main` activates the selected dataset right after the restore.
        annotations_mod.activate_dataset(session, session["data_source_choice"])
        assert session[ANNOTATIONS_STATE_KEY][("p1", "t1")]["note"] == "kept"
        annotations_mod.activate_dataset(session, "Another dataset")
        assert session[ANNOTATIONS_STATE_KEY] == {}

        assert save_state(session, tmp_path)
        manifest = json.loads((tmp_path / "manifest.json").read_text("utf-8"))
        assert list(manifest["annotations"]["datasets"]) == ["Bundled demo"]
        assert "unassigned" not in manifest["annotations"]


def test_restore_is_once_only_and_does_not_overwrite_seeded_values(tmp_path):
    source = {"global_show_heatmap": True}
    save_state(source, tmp_path)
    restored = {"global_show_heatmap": False}
    assert restore_state(restored, tmp_path)
    assert restored["global_show_heatmap"] is False
    assert not restore_state(restored, tmp_path)


def test_setting_change_reuses_persisted_dataset_files(tmp_path):
    source = {
        "_datasets": {"Corpus": _dataset()},
        "global_show_heatmap": True,
    }
    assert save_state(source, tmp_path)
    frame_path = next((tmp_path / "datasets").glob("*-words.parquet"))
    before = frame_path.stat().st_mtime_ns

    source["global_show_heatmap"] = False

    assert save_state(source, tmp_path)
    assert frame_path.stat().st_mtime_ns == before


def test_concurrent_first_saves_only_publish_one_sessions_work(tmp_path, monkeypatch):
    monkeypatch.setenv(persistence.STATE_DIR_ENV_VAR, str(tmp_path))
    monkeypatch.setenv(persistence.PERSIST_ENV_VAR, "1")
    sessions = [
        {
            "_datasets": {f"Corpus {index}": _dataset()},
            "global_show_heatmap": bool(index % 2),
        }
        for index in range(4)
    ]

    with ThreadPoolExecutor(max_workers=4) as pool:
        saved = list(
            pool.map(lambda tab: save_local_state(tab, "http://localhost"), sessions)
        )

    assert saved.count(True) == 1
    restored = {}
    assert restore_state(restored, tmp_path)
    assert set(restored["_datasets"]) == {f"Corpus {saved.index(True)}"}
    assert all(
        persistence.SAVE_CONFLICT_KEY in tab
        for tab, won in zip(sessions, saved, strict=True)
        if not won
    )


def test_an_open_tab_cannot_recreate_work_cleared_from_another_session(tmp_path):
    tab = {"_datasets": {"A": _dataset()}}
    assert save_state(tab, tmp_path)
    assert clear_local_state(root=tmp_path)
    tab["global_show_heatmap"] = True
    with pytest.raises(persistence.RecoveryConflictError):
        save_state(tab, tmp_path)
    assert not (tmp_path / "manifest.json").exists()
    assert "A" in tab["_datasets"]


def test_local_save_failure_does_not_escape_into_the_app(tmp_path, monkeypatch):
    monkeypatch.setenv(persistence.PERSIST_ENV_VAR, "1")
    invalid_root = tmp_path / "not-a-directory"
    invalid_root.write_text("occupied", encoding="utf-8")
    monkeypatch.setattr(persistence, "state_directory", lambda: invalid_root)

    session = {}
    assert not save_local_state(session, "http://localhost:8501")
    assert session[persistence.SAVE_FAILED_KEY]
    monkeypatch.setattr(
        persistence, "state_directory", lambda: tmp_path / "working-cache"
    )
    assert save_local_state(session, "http://localhost:8501")
    assert persistence.SAVE_FAILED_KEY not in session


def test_forget_removes_only_known_cache_files(tmp_path):
    source = {"_datasets": {"Corpus": _dataset()}}
    save_state(source, tmp_path)
    unrelated = tmp_path / "keep.txt"
    unrelated.write_text("keep", encoding="utf-8")
    forget_state(tmp_path)
    assert unrelated.read_text(encoding="utf-8") == "keep"
    assert not (tmp_path / "manifest.json").exists()


# The cache is inspectable and controllable from outside itself. These
# pin the read-only status dict (app panel / CLI / api.cache_status all render
# it) and the two controls: pause saving, and forget what was saved.


def test_cache_status_describes_what_is_stored(tmp_path):
    session = {
        "_datasets": {"Corpus": _dataset()},
        "global_show_heatmap": True,
        "trial_annotations": {("p1", "t1"): {"star": True, "tags": [], "note": ""}},
    }
    save_state(session, tmp_path)

    # Explicit environ: the ambient one may carry SCANPATH_STUDIO_PERSIST from
    # another test or the developer's shell.
    status = cache_status(tmp_path, url="http://localhost:8501", environ={})

    assert status["enabled"] and status["exists"] and status["readable"]
    assert status["directory"] == str(tmp_path)
    assert [entry["name"] for entry in status["datasets"]] == ["Corpus"]
    # 1 word row + 1 fixation row + an empty raw-gaze frame.
    assert status["datasets"][0]["rows"] == {"words": 1, "fixations": 1, "raw_gaze": 0}
    assert status["rows"] == 2
    assert status["annotations"] == 1
    assert status["settings"] >= 1
    assert status["bytes"] > 0
    # The stored copy's own size, a part of the folder's.
    assert 0 < status["datasets"][0]["bytes"] < status["bytes"]
    assert status["saved_at"]


def test_cache_status_on_an_empty_and_a_hosted_deployment(tmp_path):
    empty = cache_status(tmp_path, url="http://localhost:8501", environ={})
    assert not empty["exists"] and not empty["readable"]
    assert empty["datasets"] == [] and empty["bytes"] == 0 and empty["rows"] == 0

    hosted = cache_status(tmp_path, url="https://scanpath-studio.example", environ={})
    assert not hosted["enabled"] and hosted["override"] == ""

    forced_off = cache_status(
        tmp_path,
        url="http://localhost:8501",
        environ={"SCANPATH_STUDIO_PERSIST": "0"},
    )
    assert not forced_off["enabled"] and forced_off["override"] == "off"


def test_cache_status_flags_an_unreadable_manifest(tmp_path):
    (tmp_path / "manifest.json").write_text("{ not json", encoding="utf-8")
    status = cache_status(tmp_path, url="http://localhost:8501", environ={})
    assert status["exists"] and not status["readable"]

    (tmp_path / "manifest.json").write_text('{"schema": 99}', encoding="utf-8")
    newer = cache_status(tmp_path, url="http://localhost:8501", environ={})
    # A newer schema is present but restore_state refuses it, so the panel must
    # not claim the session is safely stored.
    assert newer["exists"] and not newer["readable"] and newer["schema"] == 99


@pytest.mark.parametrize(
    ("schema", "readable"),
    [
        ("1", True),
        ("1.0", True),
        ('"1"', True),
        ("true", False),
        ("Infinity", False),
        ("NaN", False),
        ('"abc"', False),
        ("2", False),
    ],
)
def test_cache_status_reads_the_version_as_the_restore_does(tmp_path, schema, readable):
    """The panel says the work is stored exactly when the restore reads it, and
    a version that is not a number never crashes it."""
    manifest = f'{{"schema": {schema}, "datasets": {{}}}}'
    (tmp_path / "manifest.json").write_text(manifest, encoding="utf-8")
    status = cache_status(tmp_path, url="http://localhost:8501", environ={})
    assert status["exists"] and status["readable"] is readable
    session: dict = {}
    restore_state(session, tmp_path)
    assert (persistence.cache_failure(session) is None) is readable


def test_a_refusal_reads_as_a_clause_after_couldnt_be_read(tmp_path):
    """The reason is spliced into "…couldn't be read: <reason>"."""
    (tmp_path / "manifest.json").write_text('{"schema": 2}', encoding="utf-8")
    session: dict = {}
    assert not restore_state(session, tmp_path)
    assert persistence.cache_failure(session) == (
        "this saved work is from a newer version of Scanpath Studio (format 2; "
        "this one reads format 1). Update Scanpath Studio to open it"
    )
    (tmp_path / "manifest.json").write_text('{"datasets": {}}', encoding="utf-8")
    session = {}
    assert not restore_state(session, tmp_path)
    assert persistence.cache_failure(session) == (
        "its index file (manifest.json) is not one Scanpath Studio wrote"
    )


def test_an_index_nested_too_deep_to_read_is_damaged_not_a_crash(tmp_path):
    """`json.loads` recurses too: an index nested deeper than it reads is
    reported as damaged by every reader of it, never raised."""
    deep = '{"schema": 1, "datasets": {}, "x": ' + "[" * 100_000 + "]" * 100_000 + "}"
    (tmp_path / "manifest.json").write_text(deep, encoding="utf-8")
    assert (
        cache_status(tmp_path, url="http://localhost:8501", environ={})["readable"]
        is False
    )
    session: dict = {}
    assert not restore_state(session, tmp_path)
    assert persistence.cache_failure(session) == (
        "its index file (manifest.json) is damaged"
    )
    with pytest.raises(ValueError, match="is damaged"):
        persistence._read_manifest_for_update(tmp_path)


def test_a_paused_session_does_not_save(tmp_path, monkeypatch):
    """A session paused by a restore safeguard does not save."""
    import scanpath_studio.dataio.persistence as module

    monkeypatch.setenv("SCANPATH_STUDIO_PERSIST", "1")
    monkeypatch.setattr(module, "state_directory", lambda *a, **k: tmp_path)
    session = {"_datasets": {"Corpus": _dataset()}}

    assert save_local_state(session, "http://localhost:8501")
    session[module._PAUSED_KEY] = True
    assert persistence_paused(session)
    session["global_show_heatmap"] = False  # a change that would otherwise save
    assert not save_local_state(session, "http://localhost:8501")


def test_clear_local_state_deletes_files_and_session_bookkeeping(tmp_path, monkeypatch):
    import scanpath_studio.dataio.persistence as module

    monkeypatch.setenv("SCANPATH_STUDIO_PERSIST", "1")
    monkeypatch.setattr(module, "state_directory", lambda *a, **k: tmp_path)
    session = {"_datasets": {"Corpus": _dataset()}}
    save_local_state(session, "http://localhost:8501")

    clear_local_state(session)

    assert not (tmp_path / "manifest.json").exists()
    assert not cache_status(tmp_path, url="http://localhost:8501", environ={})["exists"]
    # The loaded data is untouched, and the next save rewrites from scratch.
    assert session["_datasets"]
    assert save_local_state(session, "http://localhost:8501")


def test_clear_saved_work_starts_over(tmp_path, monkeypatch):
    """The Data page's clear empties the session too, so the next
    run's save cannot write the old work back."""
    import scanpath_studio.dataio.persistence as module

    monkeypatch.setenv("SCANPATH_STUDIO_PERSIST", "1")
    monkeypatch.setattr(module, "state_directory", lambda *a, **k: tmp_path)
    session = {"_datasets": {"Corpus": _dataset()}}
    save_local_state(session, "http://localhost:8501")

    assert module.clear_saved_work(session)
    assert not (tmp_path / "manifest.json").exists()
    assert session == {}, "the session starts over"


def test_clear_local_state_survives_an_undeletable_cache(tmp_path, monkeypatch):
    """A locked cache file must not wedge Clear recovery / Reset everything.

    Those two actions are what a user reaches for when the session is already
    broken, so the disk half is best-effort: it reports ``False`` and the
    in-session bookkeeping is forgotten either way.
    """
    import scanpath_studio.dataio.persistence as module

    monkeypatch.setenv("SCANPATH_STUDIO_PERSIST", "1")
    monkeypatch.setattr(module, "state_directory", lambda *a, **k: tmp_path)
    session = {"_datasets": {"Corpus": _dataset()}}
    save_local_state(session, "http://localhost:8501")
    assert module._LAST_FINGERPRINT_KEY in session

    def _refuse(root):
        raise PermissionError(f"{root}/manifest.json is read-only")

    monkeypatch.setattr(module, "forget_state", _refuse)

    assert clear_local_state(session) is False
    assert module._LAST_FINGERPRINT_KEY not in session
    assert session["_datasets"]


def test_restored_flag_marks_only_a_session_that_got_data_back(tmp_path):
    source = {"_datasets": {"Corpus": _dataset()}}
    save_state(source, tmp_path)

    restored = {}
    assert restore_state(restored, tmp_path)
    assert restored_from_cache(restored)
    assert restored_summary(restored)["datasets"] == 1

    empty_cache = {}
    assert not restore_state(empty_cache, tmp_path / "elsewhere")
    assert not restored_from_cache(empty_cache)
    assert restored_summary(empty_cache) == {}


class TestOnlyARealRecoveryIsAnnounced:
    """Every rerun writes the cache, so a session that has only ever changed
    view settings still leaves a manifest behind. Restoring one is not
    "recovering your last session", and saying so is worst right after clearing
    the cache by hand, where the toast would read as "clearing it did
    nothing"."""

    def test_settings_alone_restore_silently(self, tmp_path, monkeypatch):
        monkeypatch.setattr(persistence, "state_directory", lambda *a, **k: tmp_path)
        save_state({"global_show_heatmap": True}, tmp_path)
        restored = {}

        # The mechanism ran — silence is about the announcement, not the data …
        assert restore_state(restored, tmp_path)
        assert restored["global_show_heatmap"] is True
        # … and it is the app-facing wrapper that decides whether to say so.
        assert not restored_from_cache(restored)
        assert not restore_local_state({}, "http://localhost:8501")
        assert restored_summary(restored) == {
            "datasets": 0,
            "annotations": 0,
            "designs": 0,
            "metadata": 0,
        }

    def test_an_annotation_is_worth_announcing(self, tmp_path):
        save_state(
            {ANNOTATIONS_STATE_KEY: {("p1", "t1"): {"favorite": True, "tags": ["a"]}}},
            tmp_path,
        )
        restored = {}

        assert restore_state(restored, tmp_path)
        assert restored_from_cache(restored)
        assert restored_summary(restored)["annotations"] == 1

    def test_a_saved_design_is_worth_announcing(self, tmp_path):
        save_state({DESIGN_PRESETS: {"Mine": {"global_show_heatmap": True}}}, tmp_path)
        restored = {}

        assert restore_state(restored, tmp_path)
        assert restored_from_cache(restored)
        assert restored_summary(restored)["designs"] == 1

    def test_what_this_session_already_had_is_not_counted_as_recovered(self, tmp_path):
        """Restoring is a `setdefault`, so a dataset, annotation store or design
        library already in the session keeps its own — nothing came back."""
        save_state(
            {
                "_datasets": {"Corpus": _dataset()},
                DESIGN_PRESETS: {"Mine": {}},
                ANNOTATIONS_STATE_KEY: {("p1", "t1"): {"favorite": True}},
            },
            tmp_path,
        )
        live = {
            "_datasets": {"Corpus": _dataset()},
            DESIGN_PRESETS: {"Mine": {}},
            ANNOTATIONS_STATE_KEY: {},
        }

        assert restore_state(live, tmp_path)
        assert not restored_from_cache(live)

    def test_clearing_the_cache_takes_the_announcement_with_it(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.setattr(persistence, "state_directory", lambda *a, **k: tmp_path)
        save_state({"_datasets": {"Corpus": _dataset()}}, tmp_path)
        restored = {}
        assert restore_state(restored, tmp_path)

        clear_local_state(restored)
        assert not restored_from_cache(restored)
        assert restored_summary(restored) == {}


def test_human_size_reads_as_a_file_size():
    assert human_size(0) == "0 B"
    assert human_size(900) == "900 B"
    assert human_size(2048) == "2.0 KB"
    assert human_size(5 * 1024 * 1024) == "5.0 MB"


def test_upgrade_from_a_manifest_without_row_counts(tmp_path):
    """A cache written before ``rows`` existed must not report 0 rows.

    ``restore_state`` seeds ``_LAST_DATASET_ENTRIES_KEY`` from the manifest and
    ``save_state`` re-emits those entries verbatim whenever the frames are
    unchanged — so a row-less entry would otherwise survive every later save and
    the panel would read "1 dataset · 0 rows · <size> on disk" forever.
    """
    session = {"_datasets": {"Corpus": _dataset()}, "global_show_heatmap": True}
    save_state(session, tmp_path)

    # Rewrite the manifest the way an older writer did, with no row counts.
    path = tmp_path / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    for entry in manifest["datasets"].values():
        entry.pop("rows", None)
    path.write_text(json.dumps(manifest), encoding="utf-8")

    legacy = cache_status(tmp_path, url="http://localhost:8501", environ={})
    assert legacy["readable"]
    # Unknown, NOT zero — the size is real, so a 0 would contradict it.
    assert legacy["rows"] is None

    restored = {}
    assert restore_state(restored, tmp_path)
    restored["global_show_heatmap"] = False  # a settings-only change → reuse path
    assert save_state(restored, tmp_path)

    healed = cache_status(tmp_path, url="http://localhost:8501", environ={})
    assert healed["rows"] == 2
    assert healed["datasets"][0]["rows"] == {"words": 1, "fixations": 1, "raw_gaze": 0}
    # The backfill must not have rewritten the frames — it only counts them.
    assert (tmp_path / "datasets").is_dir()


def test_setup_snapshot_survives_a_cache_round_trip(tmp_path):
    """The per-dataset `setup` key must ride the recovery cache.

    Without it a restored session would reopen an uploaded corpus with no
    geometry — the exact hole the snapshot exists to close — and the compare
    figure would have nothing to draw B's panel to scale with.
    """
    from scanpath_studio.dataio.experimental_setup import Provenance, SetupSnapshot

    snapshot = SetupSnapshot(
        canvas_width=1680,
        canvas_height=1050,
        monitor_width_mm=474.0,
        screen_provenance=Provenance.MEASURED,
        geometry_provenance=Provenance.SKIPPED,
        text_provenance=Provenance.ASSUMED,
    )
    payload = _dataset()
    payload["setup"] = snapshot.to_dict()
    assert save_state({"_datasets": {"Corpus": payload}}, tmp_path)

    restored = {}
    assert restore_state(restored, tmp_path)
    stored = restored["_datasets"]["Corpus"]["setup"]
    assert SetupSnapshot.from_dict(stored) == snapshot


def test_a_cache_written_before_the_setup_key_still_restores(tmp_path):
    """An older cache has no `setup` at all; it must degrade, not raise."""
    from scanpath_studio.dataio.experimental_setup import SetupSnapshot

    assert save_state({"_datasets": {"Corpus": _dataset()}}, tmp_path)
    restored = {}
    assert restore_state(restored, tmp_path)
    entry = restored["_datasets"]["Corpus"]
    assert "setup" not in entry
    fallback = SetupSnapshot(canvas_width=999)
    assert SetupSnapshot.from_dict(entry.get("setup"), fallback=fallback) == fallback


def test_legacy_upload_gains_a_stable_id_and_renames_without_rewriting_frames(tmp_path):
    from scanpath_studio.dataio.dataset_identity import (
        dataset_share_id,
        resolve_dataset_reference,
    )
    from scanpath_studio.shared.constants import DATASET_ALIASES_KEY

    session = {"_datasets": {"Corpus": _dataset()}, "data_source_choice": "Corpus"}
    assert save_state(session, tmp_path)
    restored = {}
    assert restore_state(restored, tmp_path)
    identifier = dataset_share_id(restored, "Corpus")
    original_files = _frame_files(tmp_path, "Corpus")
    restored[DATASET_ALIASES_KEY] = {"Corpus": "Renamed"}
    assert save_state(restored, tmp_path)
    assert _frame_files(tmp_path, "Corpus") == original_files
    reopened = {}

    def check_link_before_restoring_settings():
        assert resolve_dataset_reference(reopened, "Old name", identifier) == "Corpus"
        assert resolve_dataset_reference(reopened, "Renamed") == "Corpus"
        return {"main_nav"}

    assert restore_state(
        reopened, tmp_path, skip_session_keys=check_link_before_restoring_settings
    )
    assert dataset_share_id(reopened, "Corpus") == identifier
    assert resolve_dataset_reference(reopened, "Renamed", identifier) == "Corpus"
    assert reopened[DATASET_ALIASES_KEY] == {"Corpus": "Renamed"}
    assert persistence.cache_status(root=tmp_path)["datasets"][0]["name"] == "Renamed"
    original_files["words"].unlink()
    assert persistence.cache_status(root=tmp_path)["damaged"][0]["name"] == "Renamed"


def test_discarding_a_damaged_upload_without_attachments_releases_its_label(tmp_path):
    from scanpath_studio.dataio.dataset_identity import DATASET_IDS_KEY
    from scanpath_studio.shared.constants import DATASET_ALIASES_KEY

    saved = {
        "_datasets": {"original": _dataset()},
        DATASET_ALIASES_KEY: {"original": "New label"},
        DATASET_IDS_KEY: {"original": "abcd"},
    }
    assert save_state(saved, tmp_path)
    _frame_files(tmp_path, "original")["words"].unlink()
    session = {}
    assert restore_state(session, tmp_path)
    assert persistence.discard_failed_dataset(session, "original", tmp_path)
    assert not session[DATASET_ALIASES_KEY]
    assert not session[DATASET_IDS_KEY]


def test_same_dataset_cache_choice_is_distinct_from_an_upload_with_that_name(tmp_path):
    from scanpath_studio.shared.session_keys import (
        COMPARE_SOURCE_STATE_KEY,
        SAME_DATASET,
    )

    legacy = {COMPARE_SOURCE_STATE_KEY: "This dataset"}
    assert (
        persistence._restorable_session(legacy)[COMPARE_SOURCE_STATE_KEY]
        == SAME_DATASET
    )
    session = {"_datasets": {"This dataset": _dataset()}, **legacy}
    assert save_state(session, tmp_path)
    reopened = {}
    assert restore_state(reopened, tmp_path)
    assert reopened[COMPARE_SOURCE_STATE_KEY] == "This dataset"


class TestRememberedDatasetCounts:
    """A dataset's headline counts are computed once and remembered.

    What matters is the *invalidation*, not the store: a remembered
    count is a number on screen that claims to describe the data, so it must
    never outlive the rows it was taken from.
    """

    @staticmethod
    def _frames():
        import pandas as pd

        words = pd.DataFrame(
            {
                "participant_id": ["p1", "p1", "p2"],
                "trial_id": ["t1", "t1", "t2"],
                "word_id": [0, 1, 0],
                "text": ["the", "cat", "sat"],
                "x": [10.0, 60.0, 10.0],
                "y": [10.0, 10.0, 50.0],
                "width": [40.0, 40.0, 40.0],
                "height": [20.0, 20.0, 20.0],
            }
        )
        fixations = pd.DataFrame(
            {
                "participant_id": ["p1", "p1", "p2"],
                "trial_id": ["t1", "t1", "t2"],
                "x": [20.0, 70.0, 20.0],
                "y": [15.0, 15.0, 55.0],
                "duration_ms": [200.0, 180.0, 220.0],
            }
        )
        return words, fixations

    def test_counted_once_then_reused(self, monkeypatch):
        import streamlit as st

        from scanpath_studio.shared.constants import DATASET_COUNTS_STORE_KEY
        from scanpath_studio.ui import app

        st.session_state.pop(DATASET_COUNTS_STORE_KEY, None)
        words, fixations = self._frames()
        calls = []
        real = app._dataset_counts

        def _counting(_words, _fixations, _raw_gaze, _key):
            calls.append(_key)
            return real(_words, _fixations, _raw_gaze, _key)

        monkeypatch.setattr(app, "_dataset_counts", _counting)
        first = app.remembered_dataset_counts("corpus", words, fixations)
        second = app.remembered_dataset_counts("corpus", words, fixations)
        assert first == second
        assert first["Participants"] == 2
        assert first["Trials"] == 2
        assert first["Words"] == 3
        assert len(calls) == 1, "the second listing recomputed the counts"

    def test_an_unloaded_dataset_shows_what_was_remembered(self):
        import streamlit as st

        from scanpath_studio.shared.constants import DATASET_COUNTS_STORE_KEY
        from scanpath_studio.ui import app

        st.session_state.pop(DATASET_COUNTS_STORE_KEY, None)
        words, fixations = self._frames()
        app.remembered_dataset_counts("corpus", words, fixations)
        # The payoff: a corpus opened earlier keeps its row without being read.
        assert app.remembered_dataset_counts("corpus", None, None)["Trials"] == 2
        # …and one never opened stays blank rather than guessed at.
        assert app.remembered_dataset_counts("never-opened", None, None) == {}

    def test_changed_rows_are_recounted(self):
        """The staleness guard: same name, different data — recount."""
        import streamlit as st

        from scanpath_studio.shared.constants import DATASET_COUNTS_STORE_KEY
        from scanpath_studio.ui import app

        st.session_state.pop(DATASET_COUNTS_STORE_KEY, None)
        words, fixations = self._frames()
        app.remembered_dataset_counts("corpus", words, fixations)
        trimmed = fixations.iloc[:2]
        assert app.remembered_dataset_counts("corpus", words, trimmed)["Fixations"] == 2

    def test_a_removed_dataset_loses_its_row(self):
        import streamlit as st

        from scanpath_studio.shared.constants import DATASET_COUNTS_STORE_KEY
        from scanpath_studio.ui import app

        st.session_state.pop(DATASET_COUNTS_STORE_KEY, None)
        words, fixations = self._frames()
        app.remembered_dataset_counts("corpus", words, fixations)
        app.remembered_dataset_counts("other", words, fixations)
        app.forget_dataset_counts(keep={"other"})
        assert app.remembered_dataset_counts("corpus", None, None) == {}
        assert app.remembered_dataset_counts("other", None, None)["Trials"] == 2
        app.forget_dataset_counts()
        assert app.remembered_dataset_counts("other", None, None) == {}

    @staticmethod
    def _restart(session: dict, root) -> tuple[dict, tuple]:
        """Save ``session`` and restore it as the next session does; the
        restored session and its ``corpus`` frames."""
        import streamlit as st

        from scanpath_studio.shared.constants import DATASET_COUNTS_STORE_KEY

        assert persistence.save_state(session, root)
        restored: dict = {}
        assert persistence.restore_state(restored, root)
        st.session_state[DATASET_COUNTS_STORE_KEY] = restored.get(
            DATASET_COUNTS_STORE_KEY, {}
        )
        stored = restored["_datasets"]["corpus"]
        return restored, (stored["words"], stored["fixations"], stored["raw_gaze"])

    @staticmethod
    def _named(origin: str, *frames) -> None:
        """Name ``frames`` by a token of their own, as the session that made
        them does."""
        import uuid

        from scanpath_studio.dataio.data import assign_fingerprint

        token = uuid.uuid4().hex
        for label, frame in enumerate(frames):
            assign_fingerprint(frame, (origin, token, label))

    @staticmethod
    def _counted(monkeypatch) -> list:
        """The counts taken from now on, one item each."""
        from scanpath_studio.ui import app

        calls: list = []
        real = app._dataset_counts
        monkeypatch.setattr(
            app, "_dataset_counts", lambda *args: calls.append(args) or real(*args)
        )
        return calls

    def test_a_dataset_just_added_is_not_counted_again_after_restarts(
        self, monkeypatch, tmp_path
    ):
        """Before the first save a new dataset is named by how the session made
        it; its counts are saved under the names its tables come back with."""
        import streamlit as st

        from scanpath_studio.shared.constants import DATASET_COUNTS_STORE_KEY
        from scanpath_studio.ui import app

        st.session_state.pop(DATASET_COUNTS_STORE_KEY, None)
        words, fixations = self._frames()
        self._named("added", words, fixations)
        assert app.remembered_dataset_counts("corpus", words, fixations)["Trials"] == 2
        session = {
            "_datasets": {
                "corpus": {**_dataset(), "words": words, "fixations": fixations}
            },
            DATASET_COUNTS_STORE_KEY: st.session_state[DATASET_COUNTS_STORE_KEY],
        }
        calls = self._counted(monkeypatch)
        for _ in range(2):
            session, frames = self._restart(session, tmp_path)
            assert app.remembered_dataset_counts("corpus", *frames)["Trials"] == 2
            assert not calls, "a restart counted the dataset again"

    def test_a_dataset_saved_before_its_count_keeps_it_across_a_restart(
        self, monkeypatch, tmp_path
    ):
        """Counted after an earlier save wrote it, and saved again without
        being written again, it keeps its counts as well."""
        import streamlit as st

        from scanpath_studio.shared.constants import DATASET_COUNTS_STORE_KEY
        from scanpath_studio.ui import app

        st.session_state.pop(DATASET_COUNTS_STORE_KEY, None)
        words, fixations = self._frames()
        self._named("added", words, fixations)
        session = {
            "_datasets": {
                "corpus": {**_dataset(), "words": words, "fixations": fixations}
            }
        }
        assert persistence.save_state(session, tmp_path)
        written = _manifest(tmp_path)["datasets"]["corpus"]
        app.remembered_dataset_counts("corpus", words, fixations)
        session[DATASET_COUNTS_STORE_KEY] = st.session_state[DATASET_COUNTS_STORE_KEY]
        calls = self._counted(monkeypatch)
        _, frames = self._restart(session, tmp_path)
        assert _manifest(tmp_path)["datasets"]["corpus"] == written
        assert app.remembered_dataset_counts("corpus", *frames)["Trials"] == 2
        assert not calls, "a restart counted the dataset again"

    def test_a_dataset_edited_after_a_restart_is_counted_again(
        self, monkeypatch, tmp_path
    ):
        import streamlit as st

        from scanpath_studio.shared.constants import DATASET_COUNTS_STORE_KEY
        from scanpath_studio.ui import app

        words, fixations = self._frames()
        session = {
            "_datasets": {
                "corpus": {**_dataset(), "words": words, "fixations": fixations}
            }
        }
        session, (words, fixations, _) = self._restart(session, tmp_path)
        app.remembered_dataset_counts("corpus", words, fixations)
        # What ✏️ Edit dataset's ✅ Save changes stores: new tables, named once.
        fewer = fixations.iloc[:2].copy()
        self._named("edited", words, fewer)
        calls = self._counted(monkeypatch)
        assert app.remembered_dataset_counts("corpus", words, fewer)["Fixations"] == 2
        assert len(calls) == 1
        session["_datasets"]["corpus"] = {
            **session["_datasets"]["corpus"],
            "fixations": fewer,
        }
        session[DATASET_COUNTS_STORE_KEY] = st.session_state[DATASET_COUNTS_STORE_KEY]
        _, frames = self._restart(session, tmp_path)
        assert app.remembered_dataset_counts("corpus", *frames)["Fixations"] == 2
        assert len(calls) == 1, "the edit's counts were taken again after a restart"

    def test_counts_of_tables_since_replaced_are_not_carried_over(
        self, monkeypatch, tmp_path
    ):
        """Counts remembered for tables the dataset no longer holds describe
        other rows: the restored dataset is counted again."""
        import streamlit as st

        from scanpath_studio.shared.constants import DATASET_COUNTS_STORE_KEY
        from scanpath_studio.ui import app

        st.session_state.pop(DATASET_COUNTS_STORE_KEY, None)
        words, fixations = self._frames()
        self._named("added", words, fixations)
        app.remembered_dataset_counts("corpus", words, fixations)
        fewer = fixations.iloc[:2].copy()
        self._named("edited", fewer)
        session = {
            "_datasets": {"corpus": {**_dataset(), "words": words, "fixations": fewer}},
            DATASET_COUNTS_STORE_KEY: st.session_state[DATASET_COUNTS_STORE_KEY],
        }
        calls = self._counted(monkeypatch)
        _, frames = self._restart(session, tmp_path)
        assert app.remembered_dataset_counts("corpus", *frames)["Fixations"] == 2
        assert len(calls) == 1, "the restored dataset took the old tables' counts"

    def test_a_restart_reuses_the_counts_of_the_frames_it_restored(
        self, monkeypatch, tmp_path
    ):
        """Frames read back from the recovery cache are named by their files,
        so their counts survive the next restart: the key goes through the
        cache's JSON and still matches the frames that come back."""
        import streamlit as st

        from scanpath_studio.shared.constants import DATASET_COUNTS_STORE_KEY
        from scanpath_studio.ui import app

        words, fixations = self._frames()
        session = {
            "_datasets": {
                "corpus": {**_dataset(), "words": words, "fixations": fixations}
            }
        }
        session, frames = self._restart(session, tmp_path)
        app.remembered_dataset_counts("corpus", *frames)
        session[DATASET_COUNTS_STORE_KEY] = st.session_state[DATASET_COUNTS_STORE_KEY]
        _, frames = self._restart(session, tmp_path)
        calls = []
        monkeypatch.setattr(
            app, "_dataset_counts", lambda *args: calls.append(args) or {}
        )
        assert app.remembered_dataset_counts("corpus", *frames)["Trials"] == 2
        assert not calls, "the restored entry did not match the restored rows"

    def test_a_first_count_is_saved_on_its_own(self, tmp_path):
        """A run that only counts a dataset still changes what is worth saving."""
        from scanpath_studio.shared.constants import DATASET_COUNTS_STORE_KEY

        session = {"_datasets": {"corpus": _dataset()}}
        assert persistence.save_state(session, tmp_path)
        entry = {"key": ["k"], "counts": {"Trials": 1}}
        session[DATASET_COUNTS_STORE_KEY] = {"corpus": entry}
        assert persistence.save_state(session, tmp_path)
        assert _manifest(tmp_path)["dataset_counts"] == {"corpus": entry}

    def test_another_build_counts_rows_named_alike_again(self, monkeypatch):
        """An assigned fingerprint names rows by how this build made them, so
        counts remembered by another version of the app are not reused."""
        import streamlit as st

        import scanpath_studio
        from scanpath_studio.dataio.data import assign_fingerprint
        from scanpath_studio.shared.constants import DATASET_COUNTS_STORE_KEY
        from scanpath_studio.ui import app

        st.session_state.pop(DATASET_COUNTS_STORE_KEY, None)
        words, fixations = self._frames()
        made = ("derived", "a step", "same name", 0)
        assign_fingerprint(fixations, made)
        monkeypatch.setattr(scanpath_studio, "__version__", "1.0.0", raising=False)
        assert (
            app.remembered_dataset_counts("corpus", words, fixations)["Fixations"] == 3
        )
        # The next version's step keeps two of the rows under the same name.
        fewer = fixations.iloc[:2].copy()
        assign_fingerprint(fewer, made)
        monkeypatch.setattr(scanpath_studio, "__version__", "1.1.0", raising=False)
        assert app.remembered_dataset_counts("corpus", words, fewer)["Fixations"] == 2

    def test_counts_taken_from_the_demo_standing_in_are_dropped(self):
        """A corpus that isn't on disk is shown as the demo; counts remembered
        under its name from the demo's rows are not the corpus' counts, and
        counts from a load of the real corpus are."""
        import streamlit as st

        from scanpath_studio.shared.constants import DATASET_COUNTS_STORE_KEY
        from scanpath_studio.ui import app, dataset_registry

        corpus = "Some corpus"
        words, fixations = self._frames()

        def listed_with_the_demo_standing_in() -> dict:
            st.session_state["_data_source_entries"] = [corpus]
            st.session_state[dataset_registry.PLACEHOLDER_SHOWN_KEY] = True
            try:
                app._dataset_table_rows(
                    active=corpus,
                    words=words,
                    fixations=fixations,
                    raw_gaze=None,
                    disk=app._DiskUse(),
                )
            finally:
                st.session_state.pop("_data_source_entries", None)
                st.session_state.pop(dataset_registry.PLACEHOLDER_SHOWN_KEY, None)
            return app.remembered_dataset_counts(corpus, None, None)

        st.session_state.pop(DATASET_COUNTS_STORE_KEY, None)
        app.remembered_dataset_counts(corpus, words, fixations.iloc[:2])
        assert listed_with_the_demo_standing_in()["Fixations"] == 2
        app.remembered_dataset_counts(corpus, words, fixations)
        assert listed_with_the_demo_standing_in() == {}

    def test_they_round_trip_through_the_recovery_cache(self, tmp_path):
        from scanpath_studio.dataio import persistence
        from scanpath_studio.shared.constants import DATASET_COUNTS_STORE_KEY

        remembered = {"corpus": {"key": ["a", "b"], "counts": {"Trials": 2}}}
        session = {
            "data_source_choice": "corpus",
            DATASET_COUNTS_STORE_KEY: dict(remembered),
        }
        persistence.save_state(session, tmp_path)
        restored: dict = {}
        assert persistence.restore_state(restored, tmp_path)
        assert restored[DATASET_COUNTS_STORE_KEY] == remembered
        # …and forgetting the cache forgets them.
        persistence.clear_local_state(restored, tmp_path)
        assert DATASET_COUNTS_STORE_KEY not in restored


class TestARestoredTableIsNamedByItsFile:
    """A stored dataset's tables come back named by the files they are read
    from, never hashed: every session restoring one manifest gives them one
    name, and a dataset written again gets another, so nothing cached for its
    old tables is served for the new."""

    @staticmethod
    def _restored(root) -> dict:
        session: dict = {}
        assert persistence.restore_state(session, root)
        return session["_datasets"]["study"]

    @staticmethod
    def _names(entry: dict) -> list:
        from scanpath_studio.dataio.data import frame_fingerprint

        return [frame_fingerprint(entry[k]) for k in ("words", "fixations")]

    def test_two_restores_give_one_name_and_hash_nothing(self, tmp_path, monkeypatch):
        from scanpath_studio.dataio import data

        assert save_state({"_datasets": {"study": _dataset()}}, tmp_path)
        hashed: list = []
        real = data._compute_frame_fingerprint
        monkeypatch.setattr(
            data, "_compute_frame_fingerprint", lambda f: hashed.append(f) or real(f)
        )
        first, second = self._restored(tmp_path), self._restored(tmp_path)
        assert first["words"] is not second["words"]
        assert self._names(first) == self._names(second)
        assert all(isinstance(name, data.Assigned) for name in self._names(first))
        assert not hashed, "a restored table was hashed"

    def test_a_remapped_dataset_saved_again_is_new_to_every_cache(self, tmp_path):
        """✏️ Edit dataset's ✅ Save changes, then a save and a restore: the
        tables come back under new names, and a result cached on the old ones
        is not served for them."""
        import streamlit as st

        from scanpath_studio.dataio.data import frame_fingerprint
        from tests.test_remap import TestStimulusLevelWordsRemap as Remap

        entry, pending = Remap()._entry_and_pending(*Remap()._stored())
        assert save_state({"_datasets": {"study": entry}}, tmp_path)
        session: dict = {}
        assert restore_state(session, tmp_path)
        before = session["_datasets"]["study"]
        # Fixations X remapped onto their Y.
        pending["fixations"] = {**pending["fixations"], "x": "y"}
        problems, saved = Remap._apply(before, pending)
        assert not problems
        session["_datasets"]["study"] = saved
        assert save_state(session, tmp_path)
        after = self._restored(tmp_path)
        assert self._names(after)[1] != self._names(before)[1]

        @st.cache_data(show_spinner=False)
        def x_total(name, _fixations: pd.DataFrame) -> float:
            return float(_fixations["x"].sum())

        totals = [
            x_total(frame_fingerprint(e["fixations"]), e["fixations"])
            for e in (before, after)
        ]
        assert totals == [before["fixations"]["x"].sum(), after["fixations"]["y"].sum()]
        assert totals[0] != totals[1]

    def test_the_legacy_clock_a_restore_drops_is_part_of_the_name(self, tmp_path):
        """The same file read with and without its screen clock is two tables."""
        entry = {
            **_dataset(),
            "fixations": pd.DataFrame(
                {"trial_id": ["t1"], "duration_ms": [120], "screen_timestamp_ms": [3]}
            ),
            "schemas": {"fixations": {"trial": "trial_id"}},
        }
        assert save_state({"_datasets": {"study": entry}}, tmp_path)
        dropped = self._restored(tmp_path)
        manifest = _manifest(tmp_path)
        schemas = manifest["datasets"]["study"]["metadata"]["schemas"]
        schemas["fixations"]["screen_timestamp"] = "screen_timestamp_ms"
        (tmp_path / "manifest.json").write_text(json.dumps(manifest), "utf-8")
        kept = self._restored(tmp_path)
        assert "screen_timestamp_ms" not in dropped["fixations"]
        assert "screen_timestamp_ms" in kept["fixations"]
        assert self._names(dropped)[0] == self._names(kept)[0]
        assert self._names(dropped)[1] != self._names(kept)[1]

    def test_a_file_replaced_where_it_was_is_another_table(self, tmp_path):
        """Written under the name the manifest gives it, another table is not
        taken for the one read from there before."""
        assert save_state({"_datasets": {"study": _dataset()}}, tmp_path)
        before = self._restored(tmp_path)
        path = _frame_files(tmp_path, "study")["fixations"]
        pd.DataFrame({"trial_id": ["t1", "t1"], "duration_ms": [90, 80]}).to_parquet(
            path
        )
        after = self._restored(tmp_path)
        assert after["fixations"]["duration_ms"].tolist() == [90, 80]
        assert self._names(after)[0] == self._names(before)[0]
        assert self._names(after)[1] != self._names(before)[1]

    def test_a_file_rewritten_at_its_size_and_time_is_another_table(self, tmp_path):
        """Rewritten from outside at the same size, with its old modification
        time put back, a file still gives another table another name."""
        import os

        assert save_state({"_datasets": {"study": _dataset()}}, tmp_path)
        before = self._restored(tmp_path)
        path = _frame_files(tmp_path, "study")["fixations"]
        old = path.stat()
        # Written the way a save writes it, so only the value differs.
        pd.DataFrame({"trial_id": ["t1"], "duration_ms": [121]}).to_parquet(
            path, index=False
        )
        os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns))
        assert (path.stat().st_size, path.stat().st_mtime_ns) == (
            old.st_size,
            old.st_mtime_ns,
        )
        after = self._restored(tmp_path)
        assert after["fixations"]["duration_ms"].tolist() == [121]
        assert self._names(after)[1] != self._names(before)[1]

    def test_a_save_never_hashes_a_table_nobody_named(self, monkeypatch):
        """Re-keying counts for the next session reads the tables'
        fingerprints; a table outside the registry would be hashed on every
        save, so its dataset's counts are left as they are."""
        from scanpath_studio.dataio import data

        tables = _dataset()
        counts = {
            "study": {
                "key": persistence.counts_key(
                    map(data.frame_fingerprint, (tables["words"], None, None))
                ),
                "counts": {"words": 1},
            }
        }
        hashed: list = []
        real = data._compute_frame_fingerprint
        monkeypatch.setattr(
            data, "_compute_frame_fingerprint", lambda f: hashed.append(f) or real(f)
        )
        session = {"_datasets": {"study": tables}}
        entries = {"study": {"frames": {"words": "frames/x-words.parquet"}}}
        rekeyed = persistence._counts_as_restored(session, Path(), entries, counts)
        assert rekeyed == counts
        assert not hashed

    def test_two_restores_give_one_dataset_identity(self, tmp_path):
        """What a save compares to decide a dataset is unchanged follows its
        tables' names, not where they sit in memory, which a later table can
        take over once they are freed."""
        assert save_state({"_datasets": {"study": _dataset()}}, tmp_path)
        identities = []
        for _ in range(2):
            session: dict = {}
            assert restore_state(session, tmp_path)
            [(_name, tables, _metadata)] = persistence._dataset_identity(session)
            # The empty raw gaze table has no name, so it goes by its address.
            identities.append([t for t in tables if t[0] != "raw_gaze"])
        assert identities[0] == identities[1]
        assert all(isinstance(table[1], str) for table in identities[0])


class TestTheRecoveryToastPhrase:
    """The toast names what came back and points to the Dataset library."""

    @staticmethod
    def _recap(**counts):
        from scanpath_studio.ui.app import _restored_recap

        return _restored_recap({persistence._RESTORED_PAYLOAD_KEY: counts})

    def test_one_kind_reads_as_a_count(self):
        assert self._recap(datasets=1) == "1 dataset"
        assert self._recap(datasets=3) == "3 datasets"

    def test_zero_counts_are_left_out_rather_than_padded(self):
        """The panel legitimately shows "0 designs"; a sentence should not."""
        assert self._recap(datasets=2, annotations=0, designs=0) == "2 datasets"

    def test_several_kinds_read_as_a_list(self):
        assert (
            self._recap(datasets=2, annotations=1, designs=4)
            == "2 datasets, 1 annotation and 4 presets"
        )

    def test_nothing_to_report_still_reads_as_a_sentence(self):
        assert self._recap() == "your last session"

    def test_metadata_tables_are_named_in_the_toast(self):
        """A restored participant table is something a user would
        recognise coming back, so the toast says so."""
        assert self._recap(datasets=1, metadata=2) == "1 dataset and 2 metadata tables"


class TestAMalformedCacheNeverStopsTheApp:
    """The manifest is a file on disk, so any JSON can be in it.

    A wrong shape must not escape as an ``AttributeError`` the restore does not
    catch, and restored values must not be seeded unchecked into widgets that
    refuse them — either would crash the app on every launch, before any
    control that could reset the cache. Each case below is one such shape.
    """

    @staticmethod
    def _write(root, manifest) -> None:
        (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    @staticmethod
    def _manifest(**sections):
        return {
            "schema": 1,
            "datasets": {},
            "session": {},
            "annotations": [],
            **sections,
        }

    def test_a_manifest_that_is_not_an_object_is_ignored(self, tmp_path):
        for manifest in ([], None, "x", 3):
            self._write(tmp_path, manifest)
            session = {}
            assert not restore_state(session, tmp_path)
            assert "_datasets" not in session

    def test_a_malformed_dataset_entry_costs_only_that_dataset(self, tmp_path):
        """It does not abandon the whole restore: it is held back — kept,
        verbatim, for the next save — and everything else restores."""
        self._write(
            tmp_path,
            self._manifest(
                datasets={"x": "str"}, session={"global_show_heatmap": True}
            ),
        )
        session = {}
        assert restore_state(session, tmp_path)
        assert "_datasets" not in session
        assert session["global_show_heatmap"] is True
        assert list(persistence.failed_datasets(session)) == ["x"]
        assert not persistence.persistence_paused(session)
        assert persistence.save_state(session, tmp_path)
        manifest = json.loads((tmp_path / "manifest.json").read_text())
        assert manifest["datasets"] == {"x": "str"}

    def test_malformed_annotation_records_are_skipped(self, tmp_path):
        good = {"participant_id": "p1", "trial_id": "t1", "star": True}
        self._write(
            tmp_path, self._manifest(annotations={"unassigned": ["x", 5, good]})
        )
        session = {}
        assert restore_state(session, tmp_path)
        import scanpath_studio.dataio.annotations as annotations_mod

        annotations_mod.activate_dataset(session, "Bundled demo")
        assert list(session[ANNOTATIONS_STATE_KEY]) == [("p1", "t1")]

        # Neither an object of something else nor a bare list of records
        # restores anything.
        for stored in ({"a": 1}, [good]):
            self._write(tmp_path, self._manifest(annotations=stored))
            session = {}
            assert restore_state(session, tmp_path)
            assert session[ANNOTATIONS_STATE_KEY] == {}

    def test_values_a_widget_refuses_are_clamped_or_dropped(self, tmp_path):
        self._write(
            tmp_path,
            self._manifest(
                session={
                    "global_fixation_opacity": 7,
                    "global_stimulus_image_opacity": -1,
                    "global_marker_size_range": "abc",
                    "global_fixation_index_font_color": "zzz",
                    "global_canvas_width": "wide",
                    "global_show_heatmap": "yes",
                    "global_heatmap_style": "Bogus",
                    "global_line_spacing": float("nan"),
                    "global_text_color": "#123456",
                    "col_map_fix_x": "gaze_x",
                    # Not a key this module writes — a foreign manifest must not
                    # be able to seed arbitrary session state.
                    "_show_upload_wizard": True,
                }
            ),
        )
        session = {}
        assert restore_state(session, tmp_path)
        assert session["global_fixation_opacity"] == 1.0
        assert session["global_stimulus_image_opacity"] == 0.1
        for dropped in (
            "global_marker_size_range",
            "global_fixation_index_font_color",
            "global_canvas_width",
            "global_show_heatmap",
            "global_heatmap_style",
            "global_line_spacing",
            "_show_upload_wizard",
        ):
            assert dropped not in session, dropped
        assert session["global_text_color"] == "#123456"
        assert session["col_map_fix_x"] == "gaze_x"

    def test_a_range_comes_back_as_the_tuple_the_widget_writes(self, tmp_path):
        save_state({"global_marker_size_range": (30, 8)}, tmp_path)
        session = {}
        assert restore_state(session, tmp_path)
        assert session["global_marker_size_range"] == (8, 30)

    def test_a_malformed_design_library_keeps_its_good_designs(self, tmp_path):
        self._write(
            tmp_path,
            self._manifest(
                session={
                    DESIGN_PRESETS: {
                        "ok": {
                            "global_show_fixations": False,
                            "global_fixation_opacity": "not-a-number",
                        },
                        "bad": "x",
                    }
                }
            ),
        )
        session = {}
        assert restore_state(session, tmp_path)
        # A design's bad value is dropped, its good ones kept.
        assert session[DESIGN_PRESETS]["ok"]["global_show_fixations"] is False
        assert "global_fixation_opacity" not in session[DESIGN_PRESETS]["ok"]
        assert "bad" not in session[DESIGN_PRESETS]

    def test_a_key_renamed_since_the_save_restores_under_its_new_name(self, tmp_path):
        """In the session and in each saved design alike."""
        old = {
            "global_show_fix": False,
            "global_anim_autoplay": False,
            "global_heatmap_range": [10.0, 50.0],
            "global_show_words": False,
            "cmp1_fix_color": "#040506",
            "cmp1_opacity": 0.4,
            "global_show_compare_legend": False,
            "global_saccade_class_color_skip": "#010203",
        }
        self._write(
            tmp_path,
            self._manifest(session={**old, DESIGN_PRESETS: {"Mine": old}}),
        )
        session = {}
        assert restore_state(session, tmp_path)
        new = {
            "global_show_fixations": False,
            "global_autoplay": False,
            "global_heatmap_color_range": (10.0, 50.0),
            "global_show_word_boxes": False,
            "cmp1_fixation_color": "#040506",
            "cmp1_fixation_opacity": 0.4,
            "global_show_legend": False,
            "global_saccade_color_skip": "#010203",
        }
        assert {key: session.get(key) for key in new} == new
        assert not old.keys() & session.keys()
        design = session[DESIGN_PRESETS]["Mine"]
        assert {key: design.get(key) for key in new} == new
        assert not old.keys() & design.keys()

    @pytest.mark.parametrize("bad", [[], "x", None, 3])
    def test_a_malformed_credits_value_costs_only_the_credits(self, tmp_path, bad):
        from scanpath_studio.dataio import dataset_credit

        self._write(
            tmp_path,
            self._manifest(
                session={
                    "global_show_heatmap": True,
                    dataset_credit.STORE_KEY: bad,
                    DATASET_DESCRIPTIONS_KEY: {"A": "Pilot readings"},
                }
            ),
        )
        session = {}
        assert restore_state(session, tmp_path)
        assert session["global_show_heatmap"] is True
        assert session[DATASET_DESCRIPTIONS_KEY] == {"A": "Pilot readings"}
        assert dataset_credit.STORE_KEY not in session

    def test_a_malformed_credit_costs_only_that_dataset(self, tmp_path):
        from scanpath_studio.dataio import dataset_credit

        credits = {"A": {"title": "Pilot"}, "B": "x", "C": None}
        self._write(
            tmp_path, self._manifest(session={dataset_credit.STORE_KEY: credits})
        )
        session = {}
        assert restore_state(session, tmp_path)
        assert session[dataset_credit.STORE_KEY] == {"A": {"title": "Pilot"}}


class TestTheRestoreCrashLoopBreaker:
    """A restore that breaks the app must not break every launch.

    Each session writes its own marker before the cache is applied and clears
    it when a run that applied it reaches the epilogue (`save_local_state`). A
    session that finds a broken one — its run raised, its process is gone, or
    it ran past the timeout — opens without the cache, keeps the files, pauses
    saving so they stay, and clears the marker so the next reload tries again.
    A marker whose session is still opening is another tab at work.
    """

    @pytest.fixture
    def cache(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SCANPATH_STUDIO_PERSIST", "1")
        monkeypatch.setattr(persistence, "state_directory", lambda *a, **k: tmp_path)
        save_state({"_datasets": {"Corpus": _dataset()}}, tmp_path)
        return tmp_path

    @staticmethod
    def _markers(cache):
        return persistence._restore_markers(cache)

    def test_a_run_that_finishes_clears_the_marker(self, cache):
        session = {}
        assert restore_local_state(session, "http://localhost:8501")
        assert len(self._markers(cache)) == 1  # applied, not yet known to render
        save_local_state(session, "http://localhost:8501")
        assert not self._markers(cache)

    def test_two_tabs_opening_at_once_both_restore(self, cache):
        """The second tab finds the first one's marker while it is still
        opening: that is a tab at work, not a crash."""
        first, second = {}, {}
        assert restore_local_state(first, "http://localhost:8501")
        assert restore_local_state(second, "http://localhost:8501")
        assert second["_datasets"]
        assert not persistence_paused(second)
        assert not persistence.consume_restore_skipped(second)
        assert len(self._markers(cache)) == 2
        save_local_state(first, "http://localhost:8501")
        save_local_state(second, "http://localhost:8501")
        assert not self._markers(cache)

    @pytest.mark.parametrize(
        "how", ["raised", "process gone", "timed out", "clock set back", "old build"]
    )
    def test_a_broken_session_s_marker_skips_the_next_restore(self, cache, how):
        broken = {}
        restore_local_state(broken, "http://localhost:8501")
        (marker,) = self._markers(cache)
        record = json.loads(marker.read_text("utf-8"))
        if how == "raised":
            persistence.abandon_restore(broken)
        elif how == "process gone":
            marker.write_text(json.dumps({**record, "pid": _a_dead_pid()}), "utf-8")
        elif how in ("timed out", "clock set back"):
            off = persistence._RESTORE_RUN_TIMEOUT_S + 1
            started = record["started"] + (-off if how == "timed out" else off)
            marker.write_text(json.dumps({**record, "started": started}), "utf-8")
        else:
            marker.write_text("2026-12-01T10:00:00", "utf-8")
        session = {}
        assert not restore_local_state(session, "http://localhost:8501")
        assert persistence.consume_restore_skipped(session)
        assert not self._markers(cache)

    def test_nothing_to_restore_leaves_no_marker(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SCANPATH_STUDIO_PERSIST", "1")
        monkeypatch.setattr(persistence, "state_directory", lambda *a, **k: tmp_path)
        assert not restore_local_state({}, "http://localhost:8501")
        assert not (tmp_path / persistence.RESTORE_MARKER_NAME).exists()

    def test_a_launch_after_one_whose_run_raised_skips_the_restore(self, cache):
        manifest = (cache / "manifest.json").read_text(encoding="utf-8")
        crashed = {}
        restore_local_state(crashed, "http://localhost:8501")
        persistence.abandon_restore(crashed)  # its run raised

        session = {}
        assert not restore_local_state(session, "http://localhost:8501")
        assert "_datasets" not in session
        assert persistence_paused(session)
        assert persistence.consume_restore_skipped(session)
        assert not persistence.consume_restore_skipped(session)  # said once
        # The stored copy is untouched, and this session cannot overwrite it.
        session["global_show_heatmap"] = True
        assert not save_local_state(session, "http://localhost:8501")
        assert (cache / "manifest.json").read_text(encoding="utf-8") == manifest

        # One strike: the marker went with the skip, so a reload tries again.
        again = {}
        assert restore_local_state(again, "http://localhost:8501")
        assert again["_datasets"]

    @pytest.mark.parametrize("ending", ["returns", "stops"])
    def test_every_run_that_ends_without_an_error_clears_the_marker(
        self, cache, monkeypatch, ending
    ):
        """`run_app` drops the marker whichever way a run ends cleanly, so a
        run that returns before the epilogue's save leaves no marker behind."""
        from types import SimpleNamespace

        from streamlit.runtime.scriptrunner_utils.exceptions import StopException

        from scanpath_studio.ui import app, crash_report

        session = {}

        def main():
            restore_local_state(session, "http://localhost:8501")
            if ending == "stops":
                raise StopException()

        monkeypatch.setattr(app, "main", main)
        monkeypatch.setattr(crash_report, "st", SimpleNamespace(session_state=session))
        if ending == "stops":
            with pytest.raises(StopException):
                crash_report.run_app()
        else:
            crash_report.run_app()
        assert session["_datasets"]
        assert not self._markers(cache)

    def test_a_folder_that_cannot_be_synced_still_saves(self, cache, monkeypatch):
        """Some network and shared mounts refuse to sync a folder; the rename
        has published the file by then, so the save stands."""
        import os
        import stat

        real_fsync = os.fsync

        def fsync(descriptor):
            if stat.S_ISDIR(os.fstat(descriptor).st_mode):
                raise OSError(5, "Input/output error")
            real_fsync(descriptor)

        session = {}
        restore_local_state(session, "http://localhost:8501")
        session["_datasets"] = {**session["_datasets"], "Lab 2": _dataset()}
        with monkeypatch.context() as patch:
            patch.setattr(persistence.os, "fsync", fsync)
            assert save_local_state(session, "http://localhost:8501")
        fresh = {}
        assert restore_local_state(fresh, "http://localhost:8501")
        assert "Lab 2" in fresh["_datasets"]

    def test_clearing_the_cache_takes_the_marker_with_it(self, cache):
        restore_local_state({}, "http://localhost:8501")
        clear_local_state({}, cache)
        assert not self._markers(cache)


def _a_dead_pid() -> int:
    """The pid of a process that has exited."""
    import subprocess
    import sys

    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    return child.pid


def test_a_restore_that_crashes_the_app_does_not_crash_the_next_launch(
    tmp_path, monkeypatch
):
    """End to end: launch one dies after restoring; launch two opens."""
    streamlit_testing = pytest.importorskip("streamlit.testing.v1")
    from scanpath_studio.ui import app
    from tests.conftest import APP_SCRIPT

    monkeypatch.setenv("SCANPATH_STUDIO_PERSIST", "1")
    monkeypatch.setenv("SCANPATH_STUDIO_STATE_DIR", str(tmp_path))
    save_state({"global_show_heatmap": True}, tmp_path)
    manifest = (tmp_path / "manifest.json").read_text(encoding="utf-8")

    real = app.render_top_menu

    def broken(*args, **kwargs):
        raise RuntimeError("a restored value this build cannot draw")

    monkeypatch.setattr(app, "render_top_menu", broken)
    first = streamlit_testing.AppTest.from_file(APP_SCRIPT, default_timeout=180)
    first.run()
    assert first.exception  # the crash the breaker exists for

    monkeypatch.setattr(app, "render_top_menu", real)
    second = streamlit_testing.AppTest.from_file(APP_SCRIPT, default_timeout=180)
    second.run()
    assert not second.exception, [e.message for e in second.exception]
    assert any("didn't finish opening" in t.value for t in second.toast)
    assert (tmp_path / "manifest.json").read_text(encoding="utf-8") == manifest


class TestMetadataTablesInTheRecoveryCache:
    """Attached participant / trial / text tables survive a refresh.

    Otherwise a refresh would bring the dataset back and silently drop every
    table attached to it — and with them every metadata field in the filter
    funnel, the chip picker and the trial-sort popover.

    The tables belong to a dataset — the session keys hold the
    selected one's (``OWNER_KEY``), the cache files them under its name, and a
    restore returns them to that dataset, reaching the session keys once it is
    selected (``activate_dataset``, which ``app.main`` runs every run)."""

    @staticmethod
    def _attached():
        from scanpath_studio.dataio import metadata as md

        return {
            md.OWNER_KEY: "study",
            md.SESSION_KEY: md.Grain.PARTICIPANT.build(
                pd.DataFrame(
                    {
                        "participant_id": ["p1", "p2"],
                        "age": [30, 41],
                        "L1": ["he", "en"],
                    }
                ),
                "participant_id",
                source_name="readers.csv",
            ),
            md.TRIAL_SESSION_KEY: md.Grain.TRIAL.build(
                pd.DataFrame({"trial_id": ["t1", "t2"], "condition": ["easy", "hard"]}),
                "trial_id",
                source_name="trials.csv",
            ),
            md.TEXT_SESSION_KEY: md.Grain.TEXT.build(
                pd.DataFrame({"text_id": ["x1"], "genre": ["news"]}),
                "text_id",
                source_name="texts.csv",
            ),
        }

    def test_all_three_grains_round_trip(self, tmp_path):
        from scanpath_studio.dataio import metadata as md

        session = {"_datasets": {"study": _dataset()}, **self._attached()}
        assert save_state(session, tmp_path)
        restored = {}
        assert restore_state(restored, tmp_path)
        md.activate_dataset(restored, "study")

        for key, source in (
            (md.SESSION_KEY, "readers.csv"),
            (md.TRIAL_SESSION_KEY, "trials.csv"),
            (md.TEXT_SESSION_KEY, "texts.csv"),
        ):
            assert restored[key].names == session[key].names
            assert restored[key].source_name == source
        assert list(restored[md.SESSION_KEY].frame["age"]) == [30, 41]
        assert list(restored[md.TRIAL_SESSION_KEY].frame["condition"]) == [
            "easy",
            "hard",
        ]
        assert restored_summary(restored)["metadata"] == 3
        assert restored_from_cache(restored)

    def test_restored_tables_are_marked_so_the_empty_uploader_keeps_them(
        self, tmp_path
    ):
        """The Data page reads an empty uploader as "detach"; a restored table
        has no file in it, so it has to be told apart."""
        from scanpath_studio.dataio import metadata as md

        save_state(self._attached(), tmp_path)
        restored = {}
        restore_state(restored, tmp_path)
        md.activate_dataset(restored, "study")
        for grain in ("participant", "trial", "text"):
            assert is_restored(restored, grain)
        assert restored[md.RAW_SESSION_KEY] is restored[md.SESSION_KEY].frame

    def test_a_table_already_attached_is_not_overwritten(self, tmp_path):
        from scanpath_studio.dataio import metadata as md

        save_state(self._attached(), tmp_path)
        own = md.Grain.PARTICIPANT.build(
            pd.DataFrame({"participant_id": ["p9"], "hand": ["left"]}),
            "participant_id",
            source_name="mine.csv",
        )
        restored = {md.OWNER_KEY: "study", md.SESSION_KEY: own}
        restore_state(restored, tmp_path)
        assert restored[md.SESSION_KEY] is own
        assert not is_restored(restored, "participant")
        assert restored_summary(restored)["metadata"] == 2

    def test_attaching_or_changing_a_table_is_a_change_worth_saving(self, tmp_path):
        from scanpath_studio.dataio import metadata as md

        session = {"global_show_heatmap": True, md.OWNER_KEY: "study"}
        assert save_state(session, tmp_path)
        assert not save_state(session, tmp_path)
        session.update(self._attached())
        assert save_state(session, tmp_path)
        # Rebuilt from the same rows — what the Data page does on every render,
        # and the participant re-join on every run — is *not* a change …
        session[md.SESSION_KEY] = md.Grain.PARTICIPANT.build(
            session[md.SESSION_KEY].frame, "participant_id", source_name="readers.csv"
        )
        assert not save_state(session, tmp_path)
        # … but a different row is.
        session[md.TEXT_SESSION_KEY] = md.Grain.TEXT.build(
            pd.DataFrame({"text_id": ["x1"], "genre": ["fiction"]}),
            "text_id",
            source_name="texts.csv",
        )
        assert save_state(session, tmp_path)
        restored = {}
        restore_state(restored, tmp_path)
        md.activate_dataset(restored, "study")
        assert list(restored[md.TEXT_SESSION_KEY].frame["genre"]) == ["fiction"]

    def test_a_manifest_without_metadata_still_restores(self, tmp_path):
        """An older manifest, written before metadata tables were cached,
        lacks the key."""
        from scanpath_studio.dataio import metadata as md

        save_state({"_datasets": {"study": _dataset()}}, tmp_path)
        manifest = json.loads((tmp_path / "manifest.json").read_text("utf-8"))
        assert "metadata" not in manifest
        restored = {}
        assert restore_state(restored, tmp_path)
        assert md.SESSION_KEY not in restored
        assert restored_summary(restored)["metadata"] == 0

    def test_a_payload_that_no_longer_builds_is_skipped(self, tmp_path):
        from scanpath_studio.dataio import metadata as md

        save_state(self._attached(), tmp_path)
        path = _sidecar(tmp_path)
        payloads = json.loads(path.read_text("utf-8"))
        payloads["datasets"]["study"]["participant"]["records"] = [{"no_id": 1}]
        path.write_text(json.dumps(payloads), "utf-8")
        restored = {}
        assert restore_state(restored, tmp_path)
        md.activate_dataset(restored, "study")
        assert md.SESSION_KEY not in restored
        assert md.TRIAL_SESSION_KEY in restored

    def test_the_tables_are_not_rewritten_on_every_settings_change(self, tmp_path):
        """The manifest is rewritten on every layer toggle and trial switch; a
        trial table can run to tens of thousands of rows, so it lives beside the
        manifest and is written only when its content changes."""
        session = {"global_show_heatmap": True, **self._attached()}
        assert save_state(session, tmp_path)
        sidecar = _sidecar(tmp_path)
        manifest = json.loads((tmp_path / "manifest.json").read_text("utf-8"))
        assert manifest["metadata"]["tables"] == [
            "study:participant",
            "study:trial",
            "study:text",
        ]
        # Mark the file (trailing whitespace is still valid JSON): a rewrite
        # would drop the mark.
        sidecar.write_text(sidecar.read_text("utf-8") + " ", "utf-8")
        session["global_show_heatmap"] = False
        assert save_state(session, tmp_path)
        assert _sidecar(tmp_path) == sidecar
        assert sidecar.read_text("utf-8").endswith(" ")

    def test_a_reordered_table_is_a_change(self, tmp_path):
        from scanpath_studio.dataio import metadata as md

        session = self._attached()
        save_state(session, tmp_path)
        frame = session[md.TRIAL_SESSION_KEY].frame.iloc[::-1]
        session[md.TRIAL_SESSION_KEY] = md.Grain.TRIAL.build(
            frame.reset_index(drop=True), "trial_id", source_name="trials.csv"
        )
        assert save_state(session, tmp_path)

    def test_detaching_every_table_removes_the_file(self, tmp_path):
        session = self._attached()
        save_state(session, tmp_path)
        sidecar = _sidecar(tmp_path)
        assert sidecar.is_file()
        for key in list(session):
            if not key.startswith("_local_persistence"):
                session.pop(key)
        session["global_show_heatmap"] = True
        assert save_state(session, tmp_path)
        assert not sidecar.exists()
        manifest = json.loads((tmp_path / "manifest.json").read_text("utf-8"))
        assert "metadata" not in manifest

    def test_a_missing_file_costs_the_tables_not_the_datasets(self, tmp_path):
        from scanpath_studio.dataio import metadata as md

        save_state({"_datasets": {"study": _dataset()}, **self._attached()}, tmp_path)
        _sidecar(tmp_path).unlink()
        restored = {}
        assert restore_state(restored, tmp_path)
        assert "study" in restored["_datasets"]
        assert md.SESSION_KEY not in restored
        assert restored_summary(restored)["metadata"] == 0

    @pytest.mark.parametrize("damage", ["corrupt", "missing", "unreadable"])
    def test_a_file_that_will_not_read_is_held_back_not_overwritten(
        self, tmp_path, damage
    ):
        """The next save must not delete the unreadable tables, and the
        failure is said."""
        from scanpath_studio.dataio import metadata as md

        save_state({"_datasets": {"study": _dataset()}, **self._attached()}, tmp_path)
        sidecar = _sidecar(tmp_path)
        good = sidecar.read_text("utf-8")
        if damage == "corrupt":
            sidecar.write_text("{not json", "utf-8")
        elif damage == "missing":
            sidecar.unlink()
        else:
            sidecar.unlink()
            sidecar.mkdir()  # reading it raises IsADirectoryError
        restored = {}
        assert restore_state(restored, tmp_path)
        assert "study" in restored["_datasets"]
        assert persistence.failed_metadata(restored)
        assert persistence.cache_failure(restored) is None
        restored["global_show_heatmap"] = True
        assert save_state(restored, tmp_path)
        manifest = json.loads((tmp_path / "manifest.json").read_text("utf-8"))
        assert manifest["metadata"]["file"] == sidecar.name
        if damage == "corrupt":
            assert sidecar.read_text("utf-8") == "{not json"
        # Repaired, a retry brings the tables back and saving them resumes.
        if sidecar.is_dir():
            sidecar.rmdir()
        sidecar.write_text(good, "utf-8")
        assert persistence.retry_failed_metadata(restored, tmp_path) is None
        assert persistence.failed_metadata(restored) is None
        md.activate_dataset(restored, "study")
        assert md.SESSION_KEY in restored

    def test_an_older_tab_cannot_discard_files_used_by_a_newer_save(self, tmp_path):
        writer = {"_datasets": {"study": _dataset()}, **self._attached()}
        assert save_state(writer, tmp_path)
        paths = [_frame_files(tmp_path, "study")["words"], _sidecar(tmp_path)]
        contents = {path: path.read_bytes() for path in paths}
        for path in paths:
            path.unlink()
        older = {}
        assert restore_state(older, tmp_path)
        assert "study" in persistence.failed_datasets(older)
        assert persistence.failed_metadata(older)

        for path, data in contents.items():
            path.write_bytes(data)
        writer["global_show_heatmap"] = True
        assert save_state(writer, tmp_path)
        assert not persistence.discard_failed_dataset(older, "study", tmp_path)
        assert not persistence.discard_failed_metadata(older, tmp_path)
        assert {path: path.read_bytes() for path in paths} == contents
        assert "study" in persistence.failed_datasets(older)
        assert persistence.failed_metadata(older)

    def test_removing_the_held_back_file_touches_nothing_else(self, tmp_path):
        save_state({"_datasets": {"study": _dataset()}, **self._attached()}, tmp_path)
        sidecar = _sidecar(tmp_path)
        sidecar.write_text("{not json", "utf-8")
        restored = {}
        restore_state(restored, tmp_path)
        assert save_state(restored, tmp_path)  # held back: pointer kept
        assert persistence.retry_failed_metadata(restored, tmp_path)  # still bad
        assert persistence.discard_failed_metadata(restored, tmp_path)
        assert not sidecar.exists()
        assert persistence.failed_metadata(restored) is None
        assert "study" in restored["_datasets"]
        # The removal reaches the manifest, so the next launch is clean.
        assert save_state(restored, tmp_path)
        manifest = json.loads((tmp_path / "manifest.json").read_text("utf-8"))
        assert "metadata" not in manifest
        relaunched = {}
        restore_state(relaunched, tmp_path)
        assert persistence.failed_metadata(relaunched) is None

    def test_clearing_the_cache_removes_the_file(self, tmp_path):
        save_state(self._attached(), tmp_path)
        sidecar = _sidecar(tmp_path)
        forget_state(tmp_path)
        assert not sidecar.exists()

    def test_cache_status_counts_the_tables(self, tmp_path):
        save_state(self._attached(), tmp_path)
        status = cache_status(tmp_path, environ={})
        assert status["metadata"] == 3
        assert status["damaged_metadata"] == ""

    def test_cache_status_names_a_missing_tables_file(self, tmp_path):
        save_state(self._attached(), tmp_path)
        _sidecar(tmp_path).unlink()
        status = cache_status(tmp_path, environ={})
        assert "missing" in status["damaged_metadata"]


def test_restoring_datasets_reports_each_one(tmp_path):
    """The restore card counts datasets as they are read back."""
    from scanpath_studio.shared import progress

    assert save_state({"_datasets": {"My corpus": _dataset()}}, tmp_path)
    with progress.task(("t", "restore"), title="Restoring") as task:
        assert restore_state({}, tmp_path)
    snap = task.snapshot()
    assert (snap.done, snap.total, snap.unit) == (1, 1, "datasets")


class TestTheFilesADatasetKeptACopyOf:
    """A dataset that kept a copy of the files it was added from keeps it
    through the recovery cache: each table's files in one Parquet file named
    by the copy's own token, written once and read only when ✏️ Edit dataset
    needs them."""

    @staticmethod
    def _entry():
        from tests.test_remap import TestEditingADatasetThatKeptItsUpload as Kept

        raw_w, raw_f = Kept._raw()
        return Kept()._entry(words=raw_w, fixations=raw_f)

    @staticmethod
    def _copy_files(root, name="study"):
        tables = _manifest(root)["datasets"][name]["sources"]["tables"]
        return {table: root / record["file"] for table, record in tables.items()}

    @staticmethod
    def _mtimes(files):
        return {table: path.stat().st_mtime_ns for table, path in files.items()}

    def test_they_restore_unread_and_the_dataset_can_still_be_edited(self, tmp_path):
        from dataclasses import replace

        from scanpath_studio.dataio.source_tables import KEPT_UPLOAD_KEY, kept_upload
        from tests.test_remap import TestEditingADatasetThatKeptItsUpload as Kept

        entry = self._entry()
        copy = kept_upload(entry)
        entry[KEPT_UPLOAD_KEY] = replace(
            copy,
            tables={
                kind: replace(table, as_text=frozenset({"tr"}))
                for kind, table in copy.tables.items()
            },
        )
        assert save_state({"_datasets": {"study": entry}}, tmp_path)
        restored = {}
        assert restore_state(restored, tmp_path)
        back = restored["_datasets"]["study"]
        kept, before = kept_upload(back), kept_upload(entry)
        assert kept is not None and before is not None
        assert kept.signature() == before.signature()
        for kind, table in before.tables.items():
            again = kept.tables[kind]
            # Left on disk until a read needs them.
            assert again.files is None and again.path is not None
            assert again.load() == table.load()
            assert (again.columns, again.keep, again.derive, again.as_text) == (
                table.columns,
                table.keep,
                table.derive,
                table.as_text,
            )

        problems, saved = Kept._apply(
            back, {"fixations": {**Kept._FIXATIONS, "duration": "dur_alt"}}
        )
        assert not problems
        assert sorted(saved["fixations"]["duration_ms"]) == [190, 200, 220, 250]

    def test_one_recorded_before_the_columns_read_as_text_reads_its_mappings(
        self, tmp_path
    ):
        """A copy the cache recorded without the columns the add read as text
        reads the ids its mapping names as text, and nothing else."""
        from scanpath_studio.dataio.source_tables import (
            kept_upload,
            table_from_record,
            table_record,
        )

        table = next(iter(kept_upload(self._entry()).tables.values()))
        record = table_record(table)
        del record["as_text"]
        assert table_from_record(record, tmp_path / "files.parquet").as_text == set()

    def test_once_saved_they_are_read_from_the_cache_not_held_in_memory(self, tmp_path):
        """The live dataset's copy is read from the cache's files as soon as
        a saved index names them: the same copy, the same bytes."""
        from scanpath_studio.dataio.source_tables import kept_upload

        entry = self._entry()
        before = kept_upload(entry)
        uploaded = {kind: table.load() for kind, table in before.tables.items()}
        assert all(table.files is not None for table in before.tables.values())
        assert save_state({"_datasets": {"study": entry}}, tmp_path)
        after = kept_upload(entry)
        assert after.signature() == before.signature()
        files = self._copy_files(tmp_path)
        for kind, table in after.tables.items():
            assert table.files is None
            assert table.path == files[str(kind)]
            assert table.load() == uploaded[kind]

    def test_one_read_from_the_cache_that_a_save_cannot_keep_is_held_in_memory(
        self, tmp_path, monkeypatch
    ):
        """Read before the files it was read from are removed, so it lasts
        until the app closes, as ✏️ Edit dataset says."""
        from scanpath_studio.dataio.source_tables import kept_upload

        assert save_state({"_datasets": {"study": self._entry()}}, tmp_path)
        files = self._copy_files(tmp_path)
        restored = {}
        assert restore_state(restored, tmp_path)
        back = restored["_datasets"]["study"]
        uploaded = {kind: t.load() for kind, t in kept_upload(back).tables.items()}

        def refuse(table):
            raise OSError("No space left on device")

        monkeypatch.setattr(persistence, "table_record", refuse)
        back["fixations"] = back["fixations"].copy()
        assert save_state(restored, tmp_path)
        assert not any(path.exists() for path in files.values())
        kept = kept_upload(back)
        assert persistence.copy_unsaved(kept)
        for kind, table in kept.tables.items():
            assert table.files is not None
            assert table.load() == uploaded[kind]

    def test_they_are_named_by_the_copys_token(self, tmp_path):
        """Not by the frames' token, so a save that rewrites the frames names
        the same copy files; and like the frames' files, so a version that
        knows nothing of the copy removes them rather than leaving litter."""
        from scanpath_studio.dataio.source_tables import kept_upload

        entry = self._entry()
        assert save_state({"_datasets": {"study": entry}}, tmp_path)
        frames = {
            path.name.split("-")[0] for path in _frame_files(tmp_path, "study").values()
        }
        for kind, path in self._copy_files(tmp_path).items():
            token = kept_upload(entry).tables[TableKind(kind)].token
            assert path.name == f"{token}-{kind}.parquet"
            assert persistence._FRAME_FILE_RE.match(path.name)
            assert token not in frames

    def test_a_restored_or_remapped_dataset_never_writes_them_again(self, tmp_path):
        from tests.test_remap import TestEditingADatasetThatKeptItsUpload as Kept

        assert save_state({"_datasets": {"study": self._entry()}}, tmp_path)
        files = self._copy_files(tmp_path)
        written = self._mtimes(files)
        restored = {}
        assert restore_state(restored, tmp_path)
        restored["global_show_heatmap"] = False
        assert save_state(restored, tmp_path)
        assert self._copy_files(tmp_path) == files
        assert self._mtimes(files) == written

        frames = _frame_files(tmp_path, "study")
        problems, saved = Kept._apply(
            restored["_datasets"]["study"],
            {"fixations": {**Kept._FIXATIONS, "duration": "dur_alt"}},
        )
        assert not problems
        restored["_datasets"]["study"] = saved
        assert save_state(restored, tmp_path)
        assert _frame_files(tmp_path, "study") != frames
        assert self._copy_files(tmp_path) == files
        assert self._mtimes(files) == written

    def test_a_replaced_dataset_takes_its_old_copy_with_it(self, tmp_path):
        session = {"_datasets": {"study": self._entry()}}
        assert save_state(session, tmp_path)
        old = set(self._copy_files(tmp_path).values())
        session["_datasets"] = {"study": self._entry()}
        assert save_state(session, tmp_path)
        on_disk = set((tmp_path / "datasets").glob("*.parquet"))
        assert not old & on_disk
        assert set(self._copy_files(tmp_path).values()) <= on_disk

    def test_a_copy_whose_files_are_gone_costs_the_copy_not_the_dataset(self, tmp_path):
        """What a version that knows nothing of the copy leaves behind."""
        from scanpath_studio.dataio.source_tables import kept_upload

        assert save_state({"_datasets": {"study": self._entry()}}, tmp_path)
        for path in self._copy_files(tmp_path).values():
            path.unlink()
        restored = {}
        assert restore_state(restored, tmp_path)
        back = restored["_datasets"]["study"]
        assert kept_upload(back) is None
        assert not back["fixations"].empty
        restored["global_show_heatmap"] = False
        assert save_state(restored, tmp_path)
        assert "sources" not in _manifest(tmp_path)["datasets"]["study"]

    def test_a_copy_that_cannot_be_written_costs_the_copy_not_the_dataset(
        self, tmp_path, monkeypatch, caplog
    ):
        """The dataset is saved without it, nothing half-written is left, and
        later saves do not try again."""
        from scanpath_studio.dataio.source_tables import kept_upload

        calls = []

        def full_disk(files, destination):
            calls.append(destination)
            Path(destination).write_bytes(b"half")
            raise OSError("No space left on device")

        monkeypatch.setattr(persistence, "save_files", full_disk)
        entry = self._entry()
        session = {"_datasets": {"study": entry}}
        with caplog.at_level("WARNING", logger=persistence.__name__):
            assert save_state(session, tmp_path)
        assert "Could not save the files a dataset was added from" in caplog.text
        assert len(calls) == 1
        stored = _manifest(tmp_path)["datasets"]["study"]
        assert "sources" not in stored
        on_disk = {path.name for path in (tmp_path / "datasets").iterdir()}
        assert on_disk == {
            path.name for path in _frame_files(tmp_path, "study").values()
        }
        assert persistence.copy_unsaved(kept_upload(entry))

        session["global_show_heatmap"] = False
        assert save_state(session, tmp_path)
        assert len(calls) == 1
        restored = {}
        assert restore_state(restored, tmp_path)
        assert kept_upload(restored["_datasets"]["study"]) is None
        assert not restored["_datasets"]["study"]["fixations"].empty

    def test_the_index_holds_how_to_read_them_and_none_of_their_values(self, tmp_path):
        assert save_state({"_datasets": {"study": self._entry()}}, tmp_path)
        tables = _manifest(tmp_path)["datasets"]["study"]["sources"]["tables"]
        fixations = tables["fixations"]
        assert fixations["columns"] == [
            "subj",
            "tr",
            "fx",
            "fy",
            "dur",
            "dur_alt",
            "FPOGD",
            "private",
        ]
        assert fixations["read_kind"] == "fixations"
        # The private column's values, as JSON strings: a token is hex.
        assert not any(f'"{v}"' in json.dumps(tables) for v in ("a1", "b2", "c3"))

    def test_cache_status_counts_their_bytes(self, tmp_path):
        assert save_state({"_datasets": {"study": self._entry()}}, tmp_path)
        frames_only = sum(
            p.stat().st_size for p in _frame_files(tmp_path, "study").values()
        )
        copies = sum(p.stat().st_size for p in self._copy_files(tmp_path).values())
        status = cache_status(root=tmp_path)
        assert status["datasets"][0]["bytes"] == frames_only + copies


def test_column_names_survive_a_cache_round_trip(tmp_path):
    """The column-name map is a plain payload on the entry, so the
    manifest carries it like `setup` — a restored upload keeps its names."""
    names = {
        "fixations": {
            "duration_ms": {
                "sources": ["CURRENT_FIX_DURATION"],
                "kind": "mapped",
                "note": "",
            }
        }
    }
    payload = _dataset()
    payload["column_names"] = names
    assert save_state({"_datasets": {"Corpus": payload}}, tmp_path)
    restored = {}
    assert restore_state(restored, tmp_path)
    assert restored["_datasets"]["Corpus"]["column_names"] == names


def test_a_built_in_datasets_own_setup_survives_a_cache_round_trip(tmp_path):
    """The recording setup a user saved for the demo or a public corpus, and
    which dataset the figure holds it for with what it replaced: all three,
    or a relaunch would stash the override as the "before" it puts back."""
    from scanpath_studio.dataio.experimental_setup import SetupSnapshot
    from scanpath_studio.shared.constants import (
        DATASET_SETUP_OVERRIDES_KEY,
        SETUP_OVERRIDE_FOR_KEY,
        SETUP_OVERRIDE_RESTORE_KEY,
    )

    own = SetupSnapshot(monitor_width_mm=400.0).to_dict()
    session = {
        DATASET_SETUP_OVERRIDES_KEY: {"Bundled demo": own, "junk": "not a setup"},
        SETUP_OVERRIDE_FOR_KEY: "Bundled demo",
        SETUP_OVERRIDE_RESTORE_KEY: {
            "global_monitor_width_mm": 597.0,
            "global_font_family": None,
            "not_a_setup_key": 1,
        },
    }
    assert save_state(session, tmp_path)
    restored = {}
    assert restore_state(restored, tmp_path)
    assert restored[DATASET_SETUP_OVERRIDES_KEY] == {"Bundled demo": own}
    assert restored[SETUP_OVERRIDE_FOR_KEY] == "Bundled demo"
    assert restored[SETUP_OVERRIDE_RESTORE_KEY] == {
        "global_monitor_width_mm": 597.0,
        "global_font_family": None,
    }


class TestEachCachedDatasetRestoresOnItsOwn:
    """One damaged dataset must not block every dataset's recovery, nor let the
    next automatic save write the empty session over the manifest. Each
    dataset restores on its own, a failed one is kept (entry and files) through
    every save until it is retried or removed, and a cache that cannot be read
    at all pauses saving — while an absent or cleared cache saves normally.
    """

    URL = "http://localhost:8501"

    @pytest.fixture
    def cache(self, tmp_path, monkeypatch):
        """A temporary cache holding `good` and `damaged` — never the real one."""
        import scanpath_studio.dataio.annotations as annotations_mod

        monkeypatch.setenv("SCANPATH_STUDIO_PERSIST", "1")
        monkeypatch.setattr(persistence, "state_directory", lambda *a, **k: tmp_path)
        session = {
            "_datasets": {"good": _dataset(), "damaged": _dataset()},
            "global_show_heatmap": True,
            DESIGN_PRESETS: {"Mine": {"global_show_word_boxes": False}},
        }
        note = {"star": False, "tags": [], "note": "mine"}
        annotations_mod.activate_dataset(session, "good")
        session[ANNOTATIONS_STATE_KEY][("p1", "t1")] = dict(note)
        annotations_mod.activate_dataset(session, "damaged")
        session[ANNOTATIONS_STATE_KEY][("p1", "t1")] = dict(note)
        assert save_state(session, tmp_path)
        return tmp_path

    @staticmethod
    def _files(root, name):
        return _frame_files(root, name)

    @staticmethod
    def _manifest(root):
        return _manifest(root)

    def _damage(self, root):
        """Only `damaged`'s word table goes missing."""
        words = self._files(root, "damaged")["words"]
        backup = words.read_bytes()
        words.unlink()
        return words, backup

    def test_the_healthy_dataset_settings_and_notes_come_back(self, cache):
        import scanpath_studio.dataio.annotations as annotations_mod

        self._damage(cache)
        session = {}
        assert restore_local_state(session, self.URL)
        assert list(session["_datasets"]) == ["good"]
        assert session["global_show_heatmap"] is True
        assert DESIGN_PRESETS in session
        failed = persistence.failed_datasets(session)
        assert list(failed) == ["damaged"]
        assert "missing" in failed["damaged"]
        assert persistence.cache_failure(session) is None
        # A partial failure is not a reason to stop saving the rest.
        assert not persistence_paused(session)
        # Both datasets' notes restored, the held-back one's under its name.
        records = annotations_mod.dataset_records(session)
        assert set(records) == {"good", "damaged"}

    def test_the_next_save_keeps_the_failed_entry_and_its_files(self, cache):
        words, _ = self._damage(cache)
        before = self._manifest(cache)["datasets"]["damaged"]
        session = {}
        restore_local_state(session, self.URL)
        session["global_show_heatmap"] = False  # an ordinary change → a save
        assert save_local_state(session, self.URL)
        datasets = self._manifest(cache)["datasets"]
        assert set(datasets) == {"good", "damaged"}
        assert datasets["damaged"] == before  # verbatim
        others = self._files(cache, "damaged")
        assert others["fixations"].is_file()
        assert all(path.is_file() for path in self._files(cache, "good").values())
        assert not words.exists()  # nothing invented, either

        # …and the following launch still holds it back rather than losing it.
        again = {}
        restore_local_state(again, self.URL)
        assert list(persistence.failed_datasets(again)) == ["damaged"]

    def test_retry_reads_it_once_its_file_is_back(self, cache):
        words, backup = self._damage(cache)
        session = {}
        restore_local_state(session, self.URL)
        assert persistence.retry_failed_datasets(session)  # still missing
        words.write_bytes(backup)
        assert persistence.retry_failed_datasets(session) == {}
        assert set(session["_datasets"]) == {"good", "damaged"}
        assert persistence.failed_datasets(session) == {}
        session["global_show_heatmap"] = False
        assert save_local_state(session, self.URL)
        assert set(self._manifest(cache)["datasets"]) == {"good", "damaged"}

    def test_remove_from_cache_deletes_its_entry_and_files(self, cache):
        self._damage(cache)
        session = {}
        restore_local_state(session, self.URL)
        assert persistence.discard_failed_dataset(session, "damaged")
        assert not any(p.exists() for p in self._files(cache, "damaged").values())
        assert save_local_state(session, self.URL)
        assert set(self._manifest(cache)["datasets"]) == {"good"}
        assert all(path.is_file() for path in self._files(cache, "good").values())

    def test_a_dataset_re_added_under_its_name_replaces_the_failed_copy(self, cache):
        self._damage(cache)
        session = {}
        restore_local_state(session, self.URL)
        session["_datasets"] = {**session["_datasets"], "damaged": _dataset()}
        assert save_local_state(session, self.URL)
        assert persistence.failed_datasets(session) == {}
        again = {}
        restore_local_state(again, self.URL)
        assert set(again["_datasets"]) == {"good", "damaged"}

    def test_cache_status_names_the_damaged_dataset(self, cache):
        self._damage(cache)
        status = cache_status(cache, url=self.URL)
        assert status["readable"]
        assert [entry["name"] for entry in status["datasets"]] == ["good"]
        assert [entry["name"] for entry in status["damaged"]] == ["damaged"]
        assert "missing" in status["damaged"][0]["reason"]

    def test_an_unreadable_manifest_pauses_saving_until_cleared(self, cache):
        manifest_path = cache / "manifest.json"
        manifest_path.write_text("{ not json", encoding="utf-8")
        session = {}
        assert not restore_local_state(session, self.URL)
        assert (
            persistence.cache_failure(session)
            == "its index file (manifest.json) is damaged"
        )
        assert persistence_paused(session)
        session["global_show_heatmap"] = False
        assert not save_local_state(session, self.URL)
        assert manifest_path.read_text(encoding="utf-8") == "{ not json"

        # Clearing it on purpose: nothing left to protect, so saving resumes.
        clear_local_state(session, cache)
        assert persistence.cache_failure(session) is None
        assert not persistence_paused(session)
        assert save_local_state(session, self.URL)
        assert self._manifest(cache)["session"]["global_show_heatmap"] is False

    def test_retrying_an_unreadable_manifest_restores_it_once_fixed(self, cache):
        manifest_path = cache / "manifest.json"
        good_text = manifest_path.read_text(encoding="utf-8")
        manifest_path.write_text("[]", encoding="utf-8")
        session = {}
        restore_local_state(session, self.URL)
        assert persistence.cache_failure(session)
        manifest_path.write_text(good_text, encoding="utf-8")
        assert persistence.retry_cache_restore(session, self.URL)
        assert persistence.cache_failure(session) is None
        assert not persistence_paused(session)
        assert set(session["_datasets"]) == {"good", "damaged"}

    def test_no_cache_and_a_cleared_cache_save_normally(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SCANPATH_STUDIO_PERSIST", "1")
        monkeypatch.setattr(persistence, "state_directory", lambda *a, **k: tmp_path)
        fresh = {}
        assert not restore_local_state(fresh, self.URL)
        assert persistence.cache_failure(fresh) is None
        assert not persistence_paused(fresh)
        fresh["_datasets"] = {"new": _dataset()}
        assert save_local_state(fresh, self.URL)

        clear_local_state(fresh, tmp_path)
        cleared = {}
        assert not restore_local_state(cleared, self.URL)
        assert persistence.cache_failure(cleared) is None
        assert not persistence_paused(cleared)
        cleared["global_show_heatmap"] = True
        assert save_local_state(cleared, self.URL)

    def test_a_frame_path_outside_the_cache_is_not_read(self, cache):
        manifest = self._manifest(cache)
        manifest["datasets"]["damaged"]["frames"]["words"] = "../../elsewhere.parquet"
        (cache / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        session = {}
        restore_local_state(session, self.URL)
        assert (
            "outside the cache folder"
            in persistence.failed_datasets(session)["damaged"]
        )
        # …and removing it never deletes outside the cache folder either.
        assert persistence.discard_failed_dataset(session, "damaged")


def test_the_saved_size_of_each_dataset_is_known_after_a_save_and_a_restore(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("SCANPATH_STUDIO_STATE_DIR", str(tmp_path))
    session = {"_datasets": {"Corpus": _dataset()}}
    assert persistence.saved_dataset_bytes(session) == {}
    save_state(session, tmp_path)
    on_disk = sum(path.stat().st_size for path in (tmp_path / "datasets").iterdir())
    assert persistence.saved_dataset_bytes(session) == {"Corpus": on_disk}
    restored: dict = {}
    persistence.restore_state(restored, tmp_path)
    assert persistence.saved_dataset_bytes(restored) == {"Corpus": on_disk}
    persistence.forget_state(tmp_path)
    assert persistence.saved_dataset_bytes(restored) == {}


def test_the_app_names_a_damaged_dataset_and_keeps_it(tmp_path, monkeypatch):
    """A damaged entry survives the next save and has recovery actions on every page."""
    streamlit_testing = pytest.importorskip("streamlit.testing.v1")
    from tests.conftest import APP_SCRIPT, pin_data_view

    monkeypatch.setenv("SCANPATH_STUDIO_PERSIST", "1")
    monkeypatch.setenv("SCANPATH_STUDIO_STATE_DIR", str(tmp_path))
    save_state({"_datasets": {"good": _dataset(), "damaged": _dataset()}}, tmp_path)
    _frame_files(tmp_path, "damaged")["words"].unlink()

    at = streamlit_testing.AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.run()
    assert not at.exception, [e.message for e in at.exception]
    assert "good" in at.session_state["_datasets"]
    warnings = " ".join(str(w.value) for w in at.warning)
    assert "couldn't be restored" in warnings
    labels = [b.label for b in at.button]
    assert "Retry" in labels and "Remove saved copy" in labels
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert set(manifest["datasets"]) == {"good", "damaged"}

    pin_data_view(at, section="Dataset library")
    at.run()
    assert not at.exception, [e.message for e in at.exception]

    next(b for b in at.button if b.key == "cache_recovery_remove_0").click().run()
    assert not at.exception, [e.message for e in at.exception]
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert set(manifest["datasets"]) == {"good"}


def _metadata_notice_app():
    import streamlit as st

    from scanpath_studio.ui import app

    st.session_state.setdefault(
        "_local_persistence_failed_metadata",
        {"pointer": {"file": "metadata.json"}, "reason": "its file is not valid JSON"},
    )
    app.render_cache_recovery_notice(st, "http://127.0.0.1:8501", key="probe")


def test_the_page_names_held_back_metadata_tables_with_their_actions():
    """The held-back tables are said, with Retry and a
    Remove from cache scoped to them."""
    streamlit_testing = pytest.importorskip("streamlit.testing.v1")
    at = streamlit_testing.AppTest.from_function(_metadata_notice_app)
    at.run()
    assert not at.exception, [e.message for e in at.exception]
    (warning,) = at.warning
    assert "metadata tables" in warning.value and "not valid JSON" in warning.value
    assert {b.key for b in at.button} == {
        "probe_retry_metadata",
        "probe_remove_metadata",
    }


class TestASaveIsAllOrNothing:
    """A save that fails part-way must leave the previous session whole.

    Replacing files in place, one at a time, would let a failure in between
    leave the old manifest naming new Words beside old Fixations, or old
    settings beside new metadata, and the next launch would restore that
    mixture as if it were a session. Every changed file is written under a new
    name and the manifest naming them is swapped in last, so a restart sees the
    whole old state or the whole new one.
    """

    OLD = {"trial": "old", "age": 30, "heatmap": False}
    NEW = {"trial": "new", "age": 40, "heatmap": True}

    @staticmethod
    def _session(trial: str, age: int, heatmap: bool) -> dict:
        from scanpath_studio.dataio import metadata as md

        def dataset(name):
            rows = {"trial_id": [f"{name}-{trial}"]}
            return {
                "words": pd.DataFrame({**rows, "word_id": [1]}),
                "fixations": pd.DataFrame({**rows, "duration_ms": [100]}),
                "raw_gaze": pd.DataFrame({**rows, "x": [1.0]}),
            }

        return {
            "_datasets": {"A": dataset("A"), "B": dataset("B")},
            "global_show_heatmap": heatmap,
            md.OWNER_KEY: "A",
            md.SESSION_KEY: md.Grain.PARTICIPANT.build(
                pd.DataFrame({"participant_id": ["p"], "age": [age]}), "participant_id"
            ),
        }

    def _save_replacement(self, root) -> bool:
        session = {}
        assert restore_state(session, root)
        session.update(self._session(**self.NEW))
        return save_state(session, root)

    @staticmethod
    def _expected(state: dict) -> dict:
        trial = state["trial"]
        return {
            "frames": {
                name: {key: [f"{name}-{trial}"] for key in persistence._FRAME_KEYS}
                for name in ("A", "B")
            },
            "age": [state["age"]],
            "heatmap": state["heatmap"],
            "held_back": ({}, None),
        }

    @staticmethod
    def _restored(root) -> dict:
        """What a restart brings back, in the shape of `_expected`."""
        from scanpath_studio.dataio import metadata as md

        session: dict = {}
        assert restore_state(session, root)
        md.activate_dataset(session, "A")
        return {
            "frames": {
                name: {
                    key: payload[key]["trial_id"].tolist()
                    for key in persistence._FRAME_KEYS
                }
                for name, payload in session["_datasets"].items()
            },
            "age": session[md.SESSION_KEY].frame["age"].tolist(),
            "heatmap": session["global_show_heatmap"],
            # Nothing may be held back as missing either: a mixture announced
            # as a damaged dataset is still not the previous session.
            "held_back": (
                persistence.failed_datasets(session),
                persistence.failed_metadata(session),
            ),
        }

    @staticmethod
    def _on_disk(root) -> set[str]:
        files = {f"datasets/{path.name}" for path in (root / "datasets").iterdir()}
        return files | {path.name for path in root.glob("metadata*.json")}

    @staticmethod
    def _writes(monkeypatch, fail_at=None, mode="fails"):
        """Record the cache's file writes; make write number ``fail_at`` fail.

        ``fails``: that write raises instead of writing. ``killed``: it
        completes, then the process dies — so nothing cleans up after it.
        """
        calls: list[str] = []

        class Injected(OSError):
            pass

        def kill(path):
            return None

        for name in ("_atomic_parquet", "_atomic_text"):
            original = getattr(persistence, name)

            def wrapped(source, destination, _original=original):
                calls.append(destination.name)
                if len(calls) == fail_at and mode == "fails":
                    raise Injected(f"disk full writing {destination.name}")
                _original(source, destination)
                if len(calls) == fail_at:
                    monkeypatch.setattr(persistence, "_unlink_quietly", kill)
                    raise Injected(f"killed after writing {destination.name}")

            monkeypatch.setattr(persistence, name, wrapped)
        return calls, Injected

    def test_a_clean_save_restores_the_new_state(self, tmp_path):
        save_state(self._session(**self.OLD), tmp_path)
        assert self._save_replacement(tmp_path)
        assert self._restored(tmp_path) == self._expected(self.NEW)

    @pytest.mark.parametrize("mode", ["fails", "killed"])
    def test_a_failure_at_any_write_restores_one_whole_state(
        self, tmp_path, monkeypatch, mode
    ):
        counted = tmp_path / "count"
        save_state(self._session(**self.OLD), counted)
        with monkeypatch.context() as patch:
            writes, _ = self._writes(patch)
            assert self._save_replacement(counted)
        # Both datasets' three frames, the metadata tables, then the manifest.
        assert len(writes) == 8 and writes[-1] == "manifest.json"

        for fail_at in range(1, len(writes) + 1):
            root = tmp_path / f"{mode}-{fail_at}"
            save_state(self._session(**self.OLD), root)
            before = self._on_disk(root)
            with monkeypatch.context() as patch:
                _, injected = self._writes(patch, fail_at, mode)
                with pytest.raises(injected):
                    self._save_replacement(root)
            committed = mode == "killed" and fail_at == len(writes)
            expected = self._expected(self.NEW if committed else self.OLD)
            assert self._restored(root) == expected, (mode, fail_at, writes)
            if mode == "fails":
                # The failed attempt took its own files away with it.
                assert self._on_disk(root) == before, (fail_at, writes)

    @staticmethod
    def _age(root, relatives) -> None:
        import os
        import time

        stale = time.time() - persistence._STALE_AFTER_S - 60
        for relative in relatives:
            os.utime(root / relative, (stale, stale))

    def test_an_interrupted_saves_leftovers_go_once_stale(self, tmp_path, monkeypatch):
        """A killed save leaves files no manifest names. The first save of a
        later session removes them, once they are old enough not to be another
        process's save still in flight — and not before."""
        save_state(self._session(**self.OLD), tmp_path)
        with monkeypatch.context() as patch:
            writes, injected = self._writes(patch, fail_at=4, mode="killed")
            with pytest.raises(injected):
                self._save_replacement(tmp_path)
        left = {f"datasets/{name}" for name in writes}

        young: dict = {}
        restore_state(young, tmp_path)
        young["global_show_heatmap"] = True
        assert save_state(young, tmp_path)
        referenced = set(young[persistence._LAST_REFERENCED_KEY])
        assert self._on_disk(tmp_path) - referenced == left, "too young to go"

        self._age(tmp_path, left)
        later: dict = {}
        restore_state(later, tmp_path)
        later["global_show_heatmap"] = False
        assert save_state(later, tmp_path)
        assert self._on_disk(tmp_path) == set(later[persistence._LAST_REFERENCED_KEY])
        assert self._restored(tmp_path)["frames"] == self._expected(self.OLD)["frames"]

    def test_two_sessions_sharing_the_cache_leave_each_others_files(self, tmp_path):
        """A refused save leaves even aged files available to the tab that added them."""
        tab_a = {"_datasets": {"Corpus": _dataset()}}
        assert save_state(tab_a, tmp_path)
        tab_b = {}
        assert restore_state(tab_b, tmp_path)
        tab_a["_datasets"]["Added"] = _dataset()
        assert save_state(tab_a, tmp_path)
        added = _frame_files(tmp_path, "Added")
        self._age(tmp_path, [path.relative_to(tmp_path) for path in added.values()])

        tab_b["global_show_heatmap"] = False
        with pytest.raises(persistence.RecoveryConflictError):
            save_state(tab_b, tmp_path)
        assert all(path.is_file() for path in added.values())
        tab_a["global_show_heatmap"] = False
        assert save_state(tab_a, tmp_path)
        assert _frame_files(tmp_path, "Added") == added, "reused, not re-encoded"

    def test_a_save_removes_the_versions_it_replaced(self, tmp_path):
        from scanpath_studio.dataio import metadata as md

        session = self._session(**self.OLD)
        assert save_state(session, tmp_path)
        for trial, age in (("two", 31), ("three", 32)):
            new = self._session(trial, age, True)
            session["_datasets"]["A"] = new["_datasets"]["A"]
            session[md.SESSION_KEY] = new[md.SESSION_KEY]
            assert save_state(session, tmp_path)
            referenced = set(session[persistence._LAST_REFERENCED_KEY])
            assert self._on_disk(tmp_path) == referenced
            assert len(list((tmp_path / "datasets").iterdir())) == 6
            assert len(list(tmp_path.glob("metadata*.json"))) == 1
        restored = self._restored(tmp_path)
        assert restored["frames"]["A"]["words"] == ["A-three"]
        assert restored["age"] == [32]

    def test_adding_a_dataset_leaves_the_others_files_alone(self, tmp_path):
        session = {"_datasets": {"Corpus": _dataset()}}
        assert save_state(session, tmp_path)
        files = _frame_files(tmp_path, "Corpus")
        stamps = {key: path.stat().st_mtime_ns for key, path in files.items()}
        session["_datasets"] = {**session["_datasets"], "Second": _dataset()}
        assert save_state(session, tmp_path)
        assert _frame_files(tmp_path, "Corpus") == files
        assert {key: path.stat().st_mtime_ns for key, path in files.items()} == stamps
        assert set(_manifest(tmp_path)["datasets"]) == {"Corpus", "Second"}

    def test_reused_files_that_vanished_are_written_again(self, tmp_path):
        """Another tab's save can remove files this session still names; the
        next save writes them afresh rather than naming a missing file."""
        session = {"_datasets": {"Corpus": _dataset()}, "global_show_heatmap": True}
        assert save_state(session, tmp_path)
        for path in _frame_files(tmp_path, "Corpus").values():
            path.unlink()
        session["global_show_heatmap"] = False
        assert save_state(session, tmp_path)
        assert all(path.is_file() for path in _frame_files(tmp_path, "Corpus").values())
        restored: dict = {}
        assert restore_state(restored, tmp_path)
        assert persistence.failed_datasets(restored) == {}
        pd.testing.assert_frame_equal(
            restored["_datasets"]["Corpus"]["words"], _dataset()["words"]
        )

    def test_a_slug_named_cache_restores_and_moves_on(self, tmp_path):
        """The older layout — frames named after the dataset's slug, the tables
        in `metadata.json` — still restores, and the first save that rewrites a
        file retires the old one."""
        import hashlib

        assert save_state(self._session(**self.OLD), tmp_path)
        manifest = _manifest(tmp_path)
        for name, entry in manifest["datasets"].items():
            slug = hashlib.sha256(name.encode("utf-8")).hexdigest()[:20]
            for key, relative in entry["frames"].items():
                legacy = f"datasets/{slug}-{key}.parquet"
                (tmp_path / relative).rename(tmp_path / legacy)
                entry["frames"][key] = legacy
        (tmp_path / manifest["metadata"]["file"]).rename(
            tmp_path / persistence.METADATA_FILE
        )
        manifest["metadata"]["file"] = persistence.METADATA_FILE
        (tmp_path / "manifest.json").write_text(json.dumps(manifest), "utf-8")
        legacy_files = self._on_disk(tmp_path)

        assert self._restored(tmp_path) == self._expected(self.OLD)
        status = cache_status(tmp_path, environ={})
        assert status["readable"] and not status["damaged"]
        assert status["metadata"] == 1 and status["damaged_metadata"] == ""

        session: dict = {}
        restore_state(session, tmp_path)
        session["_datasets"]["A"] = self._session(**self.NEW)["_datasets"]["A"]
        assert save_state(session, tmp_path)
        on_disk = self._on_disk(tmp_path)
        assert on_disk == set(session[persistence._LAST_REFERENCED_KEY])
        # B is reused where it was; A and the tables went to new files, and
        # their old ones with the manifest that named them.
        b_frames = set(_manifest(tmp_path)["datasets"]["B"]["frames"].values())
        assert legacy_files & on_disk == b_frames
        restored = self._restored(tmp_path)
        assert restored["frames"]["A"]["words"] == ["A-new"]
        assert restored["frames"]["B"]["words"] == ["B-old"]
        assert restored["age"] == [30]

    def test_clearing_the_cache_removes_every_version(self, tmp_path, monkeypatch):
        save_state(self._session(**self.OLD), tmp_path)
        with monkeypatch.context() as patch:
            _, injected = self._writes(patch, fail_at=7, mode="killed")
            with pytest.raises(injected):
                self._save_replacement(tmp_path)
        assert len(self._on_disk(tmp_path)) == 14  # both saves' frames and tables
        forget_state(tmp_path)
        assert not (tmp_path / "datasets").exists()
        assert not list(tmp_path.glob("metadata*.json"))
        assert cache_status(tmp_path, environ={})["bytes"] == 0


def test_an_older_dataset_takes_its_texts_from_the_words_on_restore(tmp_path):
    """A dataset stored before the fixations took their texts from the Words
    table: its fixations' trial-id texts are replaced as it is restored."""
    from scanpath_studio.dataio import data

    ids = {"participant_id": ["r1", "r2"], "trial_id": ["t1", "t2"]}
    stored = {
        **_dataset(),
        "words": pd.DataFrame(
            {**ids, "text_id": ["A", "A"], data.TEXT_ID_MAPPED: True}
        ),
        "fixations": pd.DataFrame(
            {**ids, "text_id": ["t1", "t2"], data.TEXT_ID_MAPPED: False}
        ),
    }
    assert save_state({"_datasets": {"Corpus": stored}}, tmp_path)
    restored = {}
    assert restore_state(restored, tmp_path)
    fixations = restored["_datasets"]["Corpus"]["fixations"]
    assert fixations["text_id"].tolist() == ["A", "A"]
    assert data.text_column(fixations) == "text_id"


def test_a_dataset_saved_with_spelled_out_eyes_reads_them_as_l_and_r(
    tmp_path, monkeypatch
):
    """A dataset stored before eye columns were read as L / R restores with
    them, so the Eye filter, links and ``--eye`` find its eyes."""
    from scanpath_studio import api

    monkeypatch.setenv(persistence.STATE_DIR_ENV_VAR, str(tmp_path))
    monkeypatch.setenv(persistence.PERSIST_ENV_VAR, "1")
    fixations = pd.DataFrame(
        {
            "participant_id": ["p"] * 4,
            "trial_id": ["t"] * 4,
            "x": [10, 14, 200, 206],
            "y": [100] * 4,
            "duration_ms": [110, 110, 120, 120],
            "timestamp_ms": [1000, 1000, 1250, 1250],
            "EYE_USED": ["LEFT", "RIGHT", "LEFT", "RIGHT"],
        }
    )
    api.add_dataset("Both eyes", fixations=fixations)
    stored = [
        path
        for path in tmp_path.rglob("*.parquet")
        if "eye" in pd.read_parquet(path).columns
    ]
    assert stored
    for path in stored:
        frame = pd.read_parquet(path)
        frame["eye"] = frame["eye"].map({"L": "LEFT", "R": "RIGHT"})
        frame.to_parquet(path)
    session: dict = {}
    assert persistence.restore_state(session, tmp_path)
    restored = session["_datasets"]["Both eyes"]["fixations"]
    assert sorted(restored["eye"].unique()) == ["L", "R"]
