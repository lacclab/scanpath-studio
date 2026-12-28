from __future__ import annotations

import gc
import json
import os
import shutil
import sys
import weakref
from pathlib import Path

import pandas as pd
import pytest

from scanpath_studio.dataio import eyelink
from scanpath_studio.shared import progress
from tests.eyelink_fixtures import EXPECTED, SESSION, write_experiment

PIDS = ["p01", "p02", "p03"]
# A fixation line no reader can parse.
CORRUPT_LINE = "EFIX\tR\tbroken\n"


@pytest.fixture(autouse=True)
def _experimental(monkeypatch):
    monkeypatch.setenv("SCANPATH_EXPERIMENTAL", "1")


def _add_session(experiment: Path, pid: str) -> Path:
    """A copy of the fixture's session as ``results/<pid>/<pid>.asc``."""
    results = experiment / "results"
    target = results / pid
    shutil.copytree(results / SESSION, target)
    (target / f"{SESSION}.asc").rename(target / f"{pid}.asc")
    return target / f"{pid}.asc"


@pytest.fixture
def study(tmp_path) -> tuple[Path, Path]:
    """Three sessions in one experiment folder, and the study folder to write."""
    write_experiment(tmp_path)
    experiment = tmp_path / "exp"
    for pid in PIDS[1:]:
        _add_session(experiment, pid)
    return experiment, tmp_path / "study"


def _manifest(study_dir: Path) -> dict:
    return json.loads((study_dir / "manifest.json").read_text(encoding="utf-8"))


def _bump_mtime(path: Path) -> None:
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))


def test_import_writes_layout_and_manifest(study):
    experiment, study_dir = study
    report = eyelink.import_eyelink(experiment, study_dir, workers=1)
    assert report.study_dir == study_dir.resolve()
    assert sorted(report.imported) == PIDS
    assert report.skipped == [] and report.failed == {}
    for table in ("fixations", "words", "trial_metadata"):
        assert sorted(p.name for p in (study_dir / table).iterdir()) == [
            f"{pid}.parquet" for pid in PIDS
        ]
    assert not (study_dir / "raw_gaze").exists()
    assert not (study_dir / "asc").exists()
    fixations = pd.read_parquet(study_dir / "fixations" / "p02.parquet")
    assert (fixations["participant_id"] == "p02").all()
    assert len(fixations) == len(EXPECTED["fixations"])
    # Image paths are relative to the study folder, and every one is there.
    images = set(fixations["image_path"].dropna())
    assert images and all(p.startswith("images/") for p in images)
    assert all((study_dir / p).is_file() for p in images)
    manifest = _manifest(study_dir)
    assert manifest["version"] == 1
    assert manifest["display"] == list(EXPECTED["display"])
    entry = manifest["sessions"]["p02"]
    source = experiment / "results" / "p02" / "p02.asc"
    assert entry["source"] == str(source.resolve())
    assert entry["size"] == source.stat().st_size
    assert entry["mtime_ns"] == source.stat().st_mtime_ns
    assert entry["parser_version"] == eyelink.PARSER_VERSION
    assert entry["raw_gaze"] is False
    assert entry["status"] == "ok" and entry["error"] is None
    assert entry["notes"] == []


def test_rerun_skips_unchanged(study):
    experiment, study_dir = study
    eyelink.import_eyelink(experiment, study_dir, workers=1)
    written = (study_dir / "fixations" / "p01.parquet").stat().st_mtime_ns
    report = eyelink.import_eyelink(experiment, study_dir, workers=1)
    assert report.imported == [] and report.failed == {}
    assert sorted(report.skipped) == PIDS
    assert (study_dir / "fixations" / "p01.parquet").stat().st_mtime_ns == written
    rebuilt = eyelink.import_eyelink(experiment, study_dir, workers=1, rebuild=True)
    assert sorted(rebuilt.imported) == PIDS


def test_rerun_redoes_changed_and_new(study):
    experiment, study_dir = study
    eyelink.import_eyelink(experiment, study_dir, workers=1)
    _bump_mtime(experiment / "results" / "p02" / "p02.asc")
    _add_session(experiment, "p04")
    report = eyelink.import_eyelink(experiment, study_dir, workers=1)
    assert sorted(report.imported) == ["p02", "p04"]
    assert sorted(report.skipped) == ["p01", "p03"]
    assert sorted(_manifest(study_dir)["sessions"]) == [*PIDS, "p04"]


def test_parser_version_change_redoes_all(study, monkeypatch):
    experiment, study_dir = study
    eyelink.import_eyelink(experiment, study_dir, workers=1)
    monkeypatch.setattr(eyelink, "PARSER_VERSION", eyelink.PARSER_VERSION + 1)
    report = eyelink.import_eyelink(experiment, study_dir, workers=1)
    assert sorted(report.imported) == PIDS


def test_failed_session_reported_and_retried(study):
    experiment, study_dir = study
    asc = experiment / "results" / "p02" / "p02.asc"
    good = asc.read_bytes()
    asc.write_bytes(good + CORRUPT_LINE.encode())
    report = eyelink.import_eyelink(experiment, study_dir, workers=1)
    assert sorted(report.imported) == ["p01", "p03"]
    assert list(report.failed) == ["p02"] and report.failed["p02"]
    entry = _manifest(study_dir)["sessions"]["p02"]
    assert entry["status"] == "failed"
    assert entry["error"] == report.failed["p02"]
    assert not (study_dir / "fixations" / "p02.parquet").exists()
    # The failed session is not part of the study until it imports.
    assert eyelink.load_eyelink(study_dir).fixations[
        "participant_id"
    ].unique().tolist() == [
        "p01",
        "p03",
    ]

    asc.write_bytes(good)
    _bump_mtime(asc)
    retried = eyelink.import_eyelink(experiment, study_dir, workers=1)
    assert retried.imported == ["p02"] and retried.failed == {}
    assert sorted(retried.skipped) == ["p01", "p03"]
    assert _manifest(study_dir)["sessions"]["p02"]["status"] == "ok"


def test_duplicate_stems_refused(study):
    experiment, study_dir = study
    other = experiment.parent / "elsewhere"
    other.mkdir()
    shutil.copy(experiment / "results" / "p02" / "p02.asc", other / "p02.asc")
    with pytest.raises(ValueError, match="p02"):
        eyelink.import_eyelink([experiment, other], study_dir, workers=1)
    assert not study_dir.exists()


def test_folder_search_prefers_edf_over_its_asc(tmp_path):
    folder = tmp_path / "data"
    folder.mkdir()
    for name in ("a.edf", "a.asc", "b.asc", "notes.txt"):
        (folder / name).write_bytes(b"")
    assert [p.name for p in eyelink.study_sources(folder)] == ["a.edf", "b.asc"]


def test_session_dir_refused_with_several_sources(study):
    experiment, study_dir = study
    with pytest.raises(ValueError, match="experiment_dir"):
        eyelink.import_eyelink(
            experiment, study_dir, session_dir=experiment / "results" / "p01"
        )


def test_entries_are_gated(study, monkeypatch):
    experiment, study_dir = study
    monkeypatch.delenv("SCANPATH_EXPERIMENTAL")
    with pytest.raises(ValueError, match="SCANPATH_EXPERIMENTAL"):
        eyelink.import_eyelink(experiment, study_dir)
    with pytest.raises(ValueError, match="SCANPATH_EXPERIMENTAL"):
        eyelink.load_eyelink(study_dir)


def test_load_eyelink_round_trip_and_participants_filter(study):
    experiment, study_dir = study
    eyelink.import_eyelink(experiment, study_dir, workers=1)
    data = eyelink.load_eyelink(study_dir)
    assert sorted(data.fixations["participant_id"].unique()) == PIDS
    assert len(data.fixations) == 3 * len(EXPECTED["fixations"])
    assert sorted(data.trial_metadata["participant_id"].unique()) == PIDS
    assert data.display == EXPECTED["display"]
    assert data.raw_gaze is None
    assert data.notes == {pid: [] for pid in PIDS}
    for frame in (data.fixations, data.words):
        paths = frame["image_path"].dropna()
        assert all(Path(p).is_absolute() and Path(p).is_file() for p in paths)

    # The frames match the session read directly, image paths aside.
    direct = eyelink.session_tables(
        experiment / "results" / "p02" / "p02.asc", image_dir=study_dir / "images"
    )
    for got, want in ((data.fixations, direct.fixations), (data.words, direct.words)):
        got = got[got["participant_id"] == "p02"].reset_index(drop=True)
        pd.testing.assert_frame_equal(
            got.drop(columns="image_path"),
            want.drop(columns="image_path"),
            check_dtype=False,
        )
        assert [Path(p).resolve() for p in got["image_path"].dropna()] == [
            Path(p).resolve() for p in want["image_path"].dropna()
        ]

    some = eyelink.load_eyelink(study_dir, participants=["p03", "p01"])
    assert sorted(some.fixations["participant_id"].unique()) == ["p01", "p03"]
    assert sorted(some.notes) == ["p01", "p03"]
    with pytest.raises(ValueError, match="p09"):
        eyelink.load_eyelink(study_dir, participants=["p09"])


def test_different_displays_leave_the_study_without_one(study):
    experiment, study_dir = study
    asc = experiment / "results" / "p03" / "p03.asc"
    asc.write_text(
        asc.read_text(encoding="utf-8").replace(
            "DISPLAY_COORDS 0 0 1279 1023", "DISPLAY_COORDS 0 0 1919 1079"
        ),
        encoding="utf-8",
    )
    report = eyelink.import_eyelink(experiment, study_dir, workers=1)
    assert _manifest(study_dir)["display"] is None
    assert any("1920×1080" in note for note in report.notes["p03"])
    assert report.notes["p01"] == []
    data = eyelink.load_eyelink(study_dir)
    assert data.display is None
    assert any("1920×1080" in note for note in data.notes["p03"])
    # Read alone, the session's display is the study's.
    assert eyelink.load_eyelink(study_dir, participants=["p03"]).display == (1920, 1080)


def test_workers_do_not_run_the_parents_main_script(study, tmp_path, monkeypatch):
    """A Streamlit app, a notebook or an unguarded script as ``__main__`` must
    not run again in each worker."""
    experiment, study_dir = study
    script = tmp_path / "unguarded_main.py"
    script.write_text("raise SystemExit('the main script ran in a worker')\n")
    main = type(sys)("__main__")
    main.__file__ = str(script)
    monkeypatch.setitem(sys.modules, "__main__", main)
    report = eyelink.import_eyelink(experiment, study_dir, workers=2)
    assert report.failed == {}
    assert sorted(report.imported) == PIDS
    assert sys.modules["__main__"] is main


def test_parallel_matches_serial(study, tmp_path):
    experiment, study_dir = study
    serial_dir = tmp_path / "serial"
    eyelink.import_eyelink(experiment, serial_dir, workers=1)
    report = eyelink.import_eyelink(experiment, study_dir, workers=2)
    assert sorted(report.imported) == PIDS
    serial = eyelink.load_eyelink(serial_dir)
    parallel = eyelink.load_eyelink(study_dir)
    for name in ("fixations", "words", "trial_metadata"):
        a = getattr(serial, name).drop(columns="image_path", errors="ignore")
        b = getattr(parallel, name).drop(columns="image_path", errors="ignore")
        pd.testing.assert_frame_equal(a, b)
    assert sorted(p.name for p in (serial_dir / "images").iterdir()) == sorted(
        p.name for p in (study_dir / "images").iterdir()
    )


def test_progress_callback_counts(study, monkeypatch):
    experiment, study_dir = study
    calls, reported = [], []
    monkeypatch.setattr(
        progress,
        "report",
        lambda done, total, *, unit, detail: reported.append(
            (done, total, unit, detail)
        ),
    )
    eyelink.import_eyelink(
        experiment,
        study_dir,
        workers=1,
        progress=lambda done, total, pid: calls.append((done, total, pid)),
    )
    assert [(done, total) for done, total, _ in calls] == [(1, 3), (2, 3), (3, 3)]
    assert sorted(pid for _, _, pid in calls) == PIDS
    assert reported == [(d, t, "sessions", pid) for d, t, pid in calls]


def test_failure_message_names_the_error(study):
    experiment, study_dir = study
    asc = experiment / "results" / "p02" / "p02.asc"
    asc.write_bytes(asc.read_bytes() + CORRUPT_LINE.encode())
    report = eyelink.import_eyelink(experiment, study_dir, workers=1)
    assert report.failed["p02"] == (
        "ValueError: The ASC file has a line that cannot be read: "
        f"{CORRUPT_LINE.strip()!r}"
    )


def test_corrupt_session_fails_alone_in_the_pool(study):
    experiment, study_dir = study
    asc = experiment / "results" / "p02" / "p02.asc"
    asc.write_bytes(asc.read_bytes() + CORRUPT_LINE.encode())
    report = eyelink.import_eyelink(experiment, study_dir, workers=2)
    assert sorted(report.imported) == ["p01", "p03"]
    assert list(report.failed) == ["p02"]


def test_pool_keeps_no_finished_session(study, monkeypatch):
    """Each session's tables are released once written, so a study's memory
    does not grow with its size."""
    experiment, study_dir = study
    _add_session(experiment, "p04")
    _add_session(experiment, "p05")
    written = []
    real = eyelink._write_session

    def write(study_dir, pid, tables):
        gc.collect()
        assert [ref() for ref in written] == [None] * len(written)
        written.append(weakref.ref(tables))
        real(study_dir, pid, tables)

    monkeypatch.setattr(eyelink, "_write_session", write)
    report = eyelink.import_eyelink(experiment, study_dir, workers=2)
    assert len(report.imported) == 5 and len(written) == 5


def test_write_error_fails_only_that_session(study, monkeypatch):
    experiment, study_dir = study
    real = eyelink._replace_atomically

    def replace(path, write):
        if path.name == "p02.parquet" and path.parent.name == "words":
            raise OSError("disk full")
        real(path, write)

    monkeypatch.setattr(eyelink, "_replace_atomically", replace)
    report = eyelink.import_eyelink(experiment, study_dir, workers=1)
    assert sorted(report.imported) == ["p01", "p03"]
    assert report.failed == {"p02": "OSError: disk full"}
    assert not list(study_dir.rglob("p02.parquet"))
    assert _manifest(study_dir)["sessions"]["p02"]["status"] == "failed"


@pytest.mark.parametrize(
    ("version", "says"), [(2, "is from a newer version"), ("two", "not one")]
)
def test_a_study_folder_this_version_does_not_read_is_named(tmp_path, version, says):
    study_dir = tmp_path / "study"
    study_dir.mkdir()
    manifest = {"version": version, "display": None, "sessions": {}}
    (study_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match=says) as refused:
        eyelink.load_eyelink(study_dir)
    assert str(refused.value).startswith(f"{study_dir.resolve()}: ")


def test_unsafe_participant_ids_refused(study, tmp_path):
    experiment, study_dir = study
    eyelink.import_eyelink(experiment, study_dir, workers=1)
    manifest = _manifest(study_dir)
    manifest["sessions"]["../evil"] = manifest["sessions"]["p01"]
    (study_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match=r"\.\./evil"):
        eyelink.load_eyelink(study_dir)

    folder = tmp_path / "dots"
    folder.mkdir()
    shutil.copy(experiment / "results" / "p01" / "p01.asc", folder / "..asc")
    with pytest.raises(ValueError, match="participant id"):
        eyelink.import_eyelink(folder, tmp_path / "other", workers=1)


def test_image_paths_outside_the_study_dropped(study):
    experiment, study_dir = study
    eyelink.import_eyelink(experiment, study_dir, workers=1)
    path = study_dir / "fixations" / "p01.parquet"
    frame = pd.read_parquet(path)
    frame["image_path"] = frame["image_path"].astype(object)
    outside_png = study_dir.parent / "outside.png"
    frame.loc[0, "image_path"] = str(outside_png)
    frame.loc[1, "image_path"] = "../outside.png"
    frame.to_parquet(path, index=False)
    data = eyelink.load_eyelink(study_dir, participants=["p01"])
    paths = data.fixations["image_path"]
    assert pd.isna(paths.iloc[0]) and pd.isna(paths.iloc[1])
    assert all(
        Path(p).resolve().is_relative_to(study_dir.resolve()) for p in paths.dropna()
    )
    dropped = [n for n in data.notes["p01"] if "outside the study folder" in n]
    assert len(dropped) == 2


def test_rerun_with_an_experiment_folder_redoes_the_session(tmp_path):
    """Read first without the experiment folder (no session folder, so no
    words), then with it: the session is read again, now with its words."""
    asc = write_experiment(tmp_path)
    loose = tmp_path / "loose"
    loose.mkdir()
    shutil.copy(asc, loose / asc.name)
    study_dir = tmp_path / "study"
    first = eyelink.import_eyelink(loose / asc.name, study_dir, workers=1)
    assert first.imported == ["p01"]
    assert pd.read_parquet(study_dir / "words" / "p01.parquet").empty
    entry = _manifest(study_dir)["sessions"]["p01"]
    assert entry["experiment_dir"] is None and entry["session_dir"] is None
    again = eyelink.import_eyelink(
        loose / asc.name, study_dir, workers=1, experiment_dir=tmp_path / "exp"
    )
    assert again.imported == ["p01"] and again.skipped == []
    assert len(pd.read_parquet(study_dir / "words" / "p01.parquet"))
    entry = _manifest(study_dir)["sessions"]["p01"]
    assert entry["experiment_dir"] == str((tmp_path / "exp").resolve())
    assert entry["session_folder"] == str(asc.parent.resolve())
    # Unchanged since: skipped.
    third = eyelink.import_eyelink(
        loose / asc.name, study_dir, workers=1, experiment_dir=tmp_path / "exp"
    )
    assert third.skipped == ["p01"]


def test_another_recording_of_a_participant_is_refused(study):
    experiment, study_dir = study
    eyelink.import_eyelink(experiment, study_dir, workers=1)
    other = experiment.parent / "elsewhere"
    other.mkdir()
    shutil.copy(experiment / "results" / "p02" / "p02.asc", other / "p02.asc")
    stored = experiment / "results" / "p02" / "p02.asc"
    with pytest.raises(ValueError, match="holds participant") as refused:
        eyelink.import_eyelink(other / "p02.asc", study_dir, workers=1)
    assert str(stored.resolve()) in str(refused.value)
    assert str((other / "p02.asc").resolve()) in str(refused.value)
    assert _manifest(study_dir)["sessions"]["p02"]["source"] == str(stored.resolve())
    report = eyelink.import_eyelink(
        other / "p02.asc", study_dir, workers=1, rebuild=True
    )
    assert report.imported == ["p02"]
    entry = _manifest(study_dir)["sessions"]["p02"]
    assert entry["source"] == str((other / "p02.asc").resolve())


def test_a_session_left_writing_is_redone(study, monkeypatch):
    experiment, study_dir = study
    states = []
    real = eyelink._write_session

    def spy(study_dir_, pid, tables):
        states.append(_manifest(study_dir_)["sessions"][pid]["status"])
        real(study_dir_, pid, tables)

    monkeypatch.setattr(eyelink, "_write_session", spy)
    eyelink.import_eyelink(experiment, study_dir, workers=1)
    # Marked before its files are written, so a crash leaves it "writing".
    assert states == ["writing"] * len(PIDS)
    manifest = _manifest(study_dir)
    manifest["sessions"]["p02"]["status"] = "writing"
    (study_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    report = eyelink.import_eyelink(experiment, study_dir, workers=1)
    assert report.imported == ["p02"]
    assert sorted(report.skipped) == ["p01", "p03"]


def test_missing_pymovements_stops_before_any_session(study, monkeypatch):
    experiment, study_dir = study
    monkeypatch.setitem(sys.modules, "pymovements", None)
    with pytest.raises(ImportError, match=r"scanpath-studio\[edf\]"):
        eyelink.import_eyelink(experiment, study_dir, workers=1)
    assert not (study_dir / "manifest.json").exists()


def test_missing_edf2asc_stops_before_any_session(tmp_path, monkeypatch):
    folder = tmp_path / "edf"
    folder.mkdir()
    (folder / "p01.edf").write_bytes(b"")
    (folder / "p02.edf").write_bytes(b"")
    monkeypatch.setenv(eyelink.EDF2ASC_ENV, str(tmp_path / "nowhere" / "edf2asc"))
    with pytest.raises(eyelink.Edf2AscNotFoundError):
        eyelink.import_eyelink(folder, tmp_path / "study", workers=1)
    assert not (tmp_path / "study" / "manifest.json").exists()


def test_failure_without_a_message_is_its_type():
    assert eyelink._failure(MemoryError()) == "MemoryError"
    assert eyelink._failure(ValueError("bad")) == "ValueError: bad"


@pytest.mark.parametrize(("cpus", "expected"), [(1, 1), (2, 1), (8, 2), (None, 1)])
def test_raw_gaze_workers_never_exceed_the_cpus(monkeypatch, cpus, expected):
    monkeypatch.setattr(os, "cpu_count", lambda: cpus)
    assert eyelink.default_workers(raw_gaze=True) == expected
    assert eyelink.default_workers(raw_gaze=False) == max(1, (cpus or 1) - 1)


def test_image_paths_worked_out_once_per_image(study, monkeypatch):
    """A study's image paths are a few files over many rows: each is made
    relative, then absolute, once, and the frames hold them as categories."""
    experiment, study_dir = study
    calls = {"relative": [], "absolute": []}
    relative, absolute = eyelink._relative_image, eyelink._absolute_image

    def count_relative(path, root):
        calls["relative"].append(path)
        return relative(path, root)

    def count_absolute(path, root):
        calls["absolute"].append(path)
        return absolute(path, root)

    monkeypatch.setattr(eyelink, "_relative_image", count_relative)
    monkeypatch.setattr(eyelink, "_absolute_image", count_absolute)
    eyelink.import_eyelink(experiment, study_dir, workers=1)
    stored = pd.read_parquet(study_dir / "fixations" / "p01.parquet")
    assert isinstance(stored["image_path"].dtype, pd.CategoricalDtype)
    data = eyelink.load_eyelink(study_dir)
    for frame in (data.fixations, data.words):
        assert isinstance(frame["image_path"].dtype, pd.CategoricalDtype)
    # Once per image per table per session, never once per row.
    unique = sum(
        frame.loc[frame["participant_id"] == pid, "image_path"].nunique()
        for frame in (data.fixations, data.words)
        for pid in PIDS
    )
    rows = sum(
        frame["image_path"].notna().sum() for frame in (data.fixations, data.words)
    )
    assert rows > unique
    assert len(calls["relative"]) == len(calls["absolute"]) == unique


def test_sessions_with_other_images_stay_categorical():
    one = pd.DataFrame({"x": [1, 2], "image_path": pd.Categorical(["a", None])})
    two = pd.DataFrame({"x": [3], "image_path": pd.Categorical(["b"])})
    joined = eyelink._concat([one, two], ["x", "image_path"])
    assert isinstance(joined["image_path"].dtype, pd.CategoricalDtype)
    assert joined["image_path"].tolist()[0::2] == ["a", "b"]
    assert pd.isna(joined["image_path"].iloc[1])


def test_shared_screens_keeps_screens_both_tables_have():
    words = pd.DataFrame(
        {
            "participant_id": ["a", "a", "b"],
            "trial_id": ["1", "1", "1"],
            "screen_id": ["screen_1", "screen_1", "screen_1"],
        }
    )
    fixations = pd.DataFrame(
        {
            "participant_id": ["a", "a", "a", "b"],
            "trial_id": ["1", "1", "1", "2"],
            "screen_id": ["screen_1", "screen_2", "screen_2", "screen_1"],
        }
    )
    gaze = fixations.loc[fixations.index.repeat(2)].reset_index(drop=True)
    kept = eyelink.shared_screens(words, fixations, gaze)
    assert kept.words.index.tolist() == [0, 1]
    assert kept.fixations.index.tolist() == [0]
    assert len(kept.raw_gaze) == 2
    # a/1/screen_2 and b/2/screen_1 (fixations only), b/1/screen_1 (words only).
    assert (kept.screens_left_out, kept.fixations_left_out) == (3, 3)
    # Nothing to leave out: the frames themselves, not copies.
    same = eyelink.shared_screens(kept.words.iloc[:1], kept.fixations, None)
    assert same.fixations is kept.fixations and same.raw_gaze is None
    assert same.screens_left_out == 0
