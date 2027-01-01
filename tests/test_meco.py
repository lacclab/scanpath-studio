"""MECO, the Multilingual Eye-movement Corpus (`meco.load_meco`).

The release is popEye's fixation reports as R files, with no positions of the
words. These tests hand the loader small reports made by hand, and check that
the fixations are the recorded ones, that no text is drawn, and the reports'
quirks it cleans up (rows saved twice, rows out of time order).
"""

from __future__ import annotations

import pandas as pd
import pytest

import scanpath_studio as sps
from scanpath_studio.dataio import corpora, meco, rda

WAVE_1 = meco.MECO_RELEASES["l2_wave1"]
WAVE_2 = meco.MECO_RELEASES["l2_wave2"]


def _report(lab: str, reader: str) -> pd.DataFrame:
    """One reader's four fixations, the last one off the text."""
    return pd.DataFrame(
        {
            "uniform_id": reader,
            "lang": lab,
            "itemid": 3,
            "trialid": 1,
            "fixid": [1, 2, 3, 4],
            "start": [250.0, 500.0, 750.0, 1000.0],
            "dur": 200.0,
            "xs": [122.5, 181.3, 140.0, 900.0],
            "ys": [108.0, 96.4, 157.0, 700.0],
            "line": [1.0, 1.0, 2.0, None],
            "ianum": [1.0, 2.0, 4.0, None],
            "ia": ["The", "wood", "It", None],
        }
    )


@pytest.fixture
def report() -> pd.DataFrame:
    """Three readers of two labs, one saved twice, out of time order."""
    readers = [
        _report("en", "en_1"),
        _report("en", "en_2"),
        _report("en", "en_2"),
        _report("du", "du_1"),
    ]
    return pd.concat(readers).sample(frac=1.0, random_state=0).reset_index(drop=True)


@pytest.fixture
def meco_root(tmp_path, monkeypatch, report):
    """A folder holding wave 1's report, read as the frame above."""
    return _save(tmp_path, monkeypatch, WAVE_1, report)


def _save(root, monkeypatch, wave, fixations):
    """``root``, holding ``wave``'s report, read as the given frame."""
    (root / wave.fixations).write_bytes(b"")
    monkeypatch.setattr(rda, "read_rda", lambda path: {"df": fixations.copy()})
    return root


@pytest.mark.parametrize(
    ("dataset", "lab"), [(meco.MECO.datasets[0], "ru"), (meco.MECO.datasets[1], "ch_s")]
)
def test_the_app_compare_and_python_keep_the_same_recorded_fields(
    dataset, lab, tmp_path, monkeypatch
):
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.dataio.experimental_setup import Provenance, setups_comparable
    from scanpath_studio.shared.constants import DOWNLOAD_DIR_ENV
    from scanpath_studio.ui import app, data_source
    from tests.conftest import APP_SCRIPT

    monkeypatch.setenv(DOWNLOAD_DIR_ENV, str(tmp_path))
    root = tmp_path / "MECO"
    root.mkdir()
    report = _report(lab, f"{lab}_1")
    if lab == "ch_s":
        report["line"] = float("nan")
    _save(root, monkeypatch, meco.MECO_RELEASES[dataset.variant], report)

    # Capture the normalized table the main view uses, including any edits to
    # the mapping. Compare and the public loader take a separate path.
    tables = []
    prepare = app._AppRun._prepare

    def capture(run, loaded):
        result = prepare(run, loaded)
        tables.append(result.fixations_all)
        return result

    monkeypatch.setattr(app._AppRun, "_prepare", capture)
    at = AppTest.from_file(APP_SCRIPT, default_timeout=90)
    at.session_state["data_source_choice"] = dataset.choice
    at.run()
    assert not at.exception, at.exception
    assert at.session_state["public_dataset_choice"] == dataset.choice
    expected = sps.load_meco(root, **dataset.options, names="canonical")
    other = data_source.load_secondary_dataset(dataset.choice)
    assert other is not None
    assert {"lang", "ia", "assigned_line"} <= set(expected.fixations)
    for table in (tables[-1], other.fixations):
        pd.testing.assert_frame_equal(table, expected.fixations, check_like=True)

    # Both waves include labs with smaller screens. Matching defaults permit
    # an overlay with a warning, even when the two canvases are identical.
    assert other.setup.canvas == (1920, 1080)
    assert other.setup.screen_provenance is Provenance.ASSUMED
    allowed, note = setups_comparable(other.setup, other.setup)
    assert allowed and "1920×1080" in note


def test_assumed_canvas_warns_for_the_same_wave_and_later_comparisons(monkeypatch):
    import streamlit as st

    from scanpath_studio.dataio.experimental_setup import Provenance, SetupSnapshot
    from scanpath_studio.shared.constants import DATASET_SETUP_OVERRIDES_KEY
    from scanpath_studio.ui import tabs

    label = meco.MECO.datasets[0].choice
    state = {"data_source_choice": label}
    monkeypatch.setattr(st, "session_state", state)
    empty = pd.DataFrame()
    canvas = meco.MECO.screen
    same = {"canvas": canvas}
    allowed, note = tabs._compare_setups_all(same, [], empty, empty, canvas)
    assert allowed and "default" in note

    # A and B's lab setup is known, but a reading from the other wave uses
    # the corpus default. The overlay should say which screen is unconfirmed.
    measured = SetupSnapshot(
        canvas_width=canvas[0],
        canvas_height=canvas[1],
        screen_provenance=Provenance.MEASURED,
    )
    state[DATASET_SETUP_OVERRIDES_KEY] = {label: measured.to_dict()}
    assert tabs._compare_setups_all(same, [], empty, empty, canvas) == (True, "")
    other = meco.MECO.datasets[1].choice
    for letter in ("C", "D"):
        extra = {
            "letter": letter,
            "dataset": other,
            "setup": tabs.snapshot_for(other, empty, empty),
        }
        allowed, note = tabs._compare_setups_all(same, [extra], empty, empty, canvas)
        assert allowed and f"Scanpath {letter}'s dataset" in note


def test_figure_code_distinguishes_assumed_and_explicit_screens():
    source = {"source": "meco", "root": "data/MECO"}
    options = dict(
        kind="comparison",
        source="meco",
        source_options={"root": "data/MECO"},
        compare=("p2", "t2"),
        compare_source_options=source,
        compare_extras=[{"trial": ("p3", "t3"), "source_options": source}],
    )
    assert sps.figure_code(**options).count("sps.Provenance.ASSUMED") == 3
    explicit = sps.figure_code(
        **options, canvas_size=(1280, 720), compare_canvas=(1280, 720)
    )
    assert explicit.count("sps.Provenance.ASSUMED") == 1
    assert "canvas_size=(1280, 720)" in explicit


class TestReadings:
    def test_a_trial_is_the_reader_and_the_text(self, meco_root):
        _, fixations = meco.load_meco(meco_root, names="canonical")
        assert set(fixations["trial_id"]) == {"en_1-3", "en_2-3", "du_1-3"}
        assert set(fixations["text_id"]) == {"3"}

    def test_fixations_are_where_they_were_recorded(self, meco_root):
        _, raw = meco.meco_raw_frames(meco_root)
        _, fixations = meco.load_meco(meco_root, names="canonical")
        assert fixations["x"].tolist() == raw["xs"].tolist()
        assert fixations["y"].tolist() == raw["ys"].tolist()

    def test_the_lab_and_the_assigned_word_and_line_are_kept(self, meco_root):
        _, fixations = meco.load_meco(meco_root)
        assert set(fixations["lang"]) == {"en", "du"}
        reading = fixations[fixations["trial"] == "en_1-3"]
        assert reading["ia"].tolist()[:3] == ["The", "wood", "It"]
        assert reading["assigned_line"].tolist()[:3] == [1, 1, 2]

    def test_a_fixation_off_the_text_has_no_word(self, meco_root):
        _, fixations = meco.meco_raw_frames(meco_root)
        reading = fixations[fixations["trial"] == "en_1-3"]
        assert reading["ianum"].isna().tolist() == [False] * 3 + [True]

    def test_recordings_without_a_reader_id_are_left_out(self, tmp_path, monkeypatch):
        pilot = _report("da", "da_1").assign(uniform_id=None)
        both = pd.concat([_report("da", "da_1"), pilot], ignore_index=True)
        _save(tmp_path, monkeypatch, WAVE_2, both)
        _, fixations = meco.load_meco(tmp_path, release="l2_wave2")
        assert set(fixations["trial"]) == {"da_1-3"}

    def test_rows_saved_twice_are_kept_once_and_in_time_order(self, meco_root):
        _, fixations = meco.load_meco(meco_root, names="canonical")
        for _, reading in fixations.groupby("trial_id"):
            assert reading["fixation_id"].tolist() == [1, 2, 3, 4]
            assert reading["timestamp_ms"].is_monotonic_increasing

    def test_a_figure_shows_the_recorded_fixations_and_no_text(self, meco_root):
        """MECO publishes no word positions, so none are made up."""
        words, fixations = meco.load_meco(meco_root)
        assert words.empty
        figure = sps.plot_scanpath(words, fixations, "du_1", "du_1-3")
        drawn = next(trace for trace in figure.data if trace.name == "Fixations")
        assert list(drawn.x) == [122.5, 181.3, 140.0, 900.0]
        assert list(drawn.y) == [108.0, 96.4, 157.0, 700.0]
        assert not any("text" in (trace.mode or "") for trace in figure.data)
        assert [shape.name for shape in figure.layout.shapes] == ["__sps_layer:frame"]


class TestFiles:
    def test_a_missing_report_says_how_to_get_it(self, tmp_path):
        assert not meco.meco_present(tmp_path)
        assert meco.meco_files(tmp_path) == []
        with pytest.raises(FileNotFoundError, match="download=True"):
            meco.load_meco(tmp_path)

    def test_the_download_fetches_each_pinned_report_once(self, tmp_path, monkeypatch):
        fetched = []

        def fetch(url, dest, *, detail, size):
            fetched.append(size)
            dest.write_bytes(b"")

        monkeypatch.setattr(meco, "fetch_to_file", fetch)
        root = tmp_path / "MECO"
        for _ in range(2):
            meco.download_meco(root)
        assert fetched == [32_816_760]
        assert meco.meco_present(root)
        assert not meco.meco_present(root, release="l2_wave2")
        meco.download_meco(root, release="l2_wave2")
        assert fetched[1:] == [38_399_136]
        assert meco.meco_files(root, release="l2_wave2") == [root / WAVE_2.fixations]

    def test_an_unknown_release_lists_the_ones_there_are(self, tmp_path):
        with pytest.raises(ValueError, match="l2_wave1, l2_wave2"):
            meco.load_meco(tmp_path, release="l3")

    def test_each_wave_cites_its_own_paper(self):
        first, second = (dataset.choice for dataset in meco.MECO.datasets)
        assert corpora.citation_key(first) == "meco"
        assert corpora.citation_key(second) == "meco_l2_wave2"
        assert corpora.in_text_citation([first, second]) == (
            "Kuperman et al., 2023; Kuperman et al., 2025"
        )
