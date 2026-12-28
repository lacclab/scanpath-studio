"""A dataset recorded as raw gaze alone is a first-class dataset.

It does not open as a blank plot: the 🔵 Raw gaze layer defaults on (it is the
only data in the dataset), the Illustration disclosure does not say "derived
from raw gaze" (nothing is derived), and the chips do not read "Total reading
time (s) = 0.0 · Number of fixations = 0" — measured zeros for things nobody
measured.

These tests build the raw-gaze-only fixture from the bundled demo's own raw
gaze (a short excerpt from one recording) and walk it through
every surface a fixation dataset works on: the API, the CLI, the code snippet,
the export bundle, and the app's Scanpath and Corpus views.

What is *not* here is fixation detection: nothing in the app turns samples into
fixations, and the tests pin that the surfaces say so rather than invent it.
"""

from __future__ import annotations

import io
import json
import shlex
import zipfile

import pandas as pd
import pytest

import scanpath_studio as sps
from scanpath_studio import api, cli
from scanpath_studio.analysis.illustration import illustration_reasons
from scanpath_studio.dataio.data import (
    empty_fixations_frame,
    empty_words_frame,
    raw_gaze_in_pool,
)
from scanpath_studio.dataio.data_fields import TableKind
from scanpath_studio.dataio.readings import reading_key
from scanpath_studio.figures import code_snippet as cs
from scanpath_studio.figures.figure_mode import Mode
from scanpath_studio.figures.link_defaults import expand
from scanpath_studio.shared.constants import (
    DEMO_CHOICE,
    RAW_GAZE_SEEDED_FOR_KEY,
    RAW_GAZE_SNAP_RESTORE_KEY,
)
from scanpath_studio.ui import tabs
from scanpath_studio.ui.app import seed_raw_gaze_default
from scanpath_studio.ui.trial_picker import combo_source
from tests.conftest import APP_SCRIPT, editor_key

LAYER = "global_show_raw_gaze"


@pytest.fixture(scope="module")
def raw_gaze() -> pd.DataFrame:
    """A short extract of one recorded reading for the single-trial cases."""
    samples = api.load_sample_raw_gaze(names="canonical")
    trial = samples["trial_id"].iloc[0]
    return samples[samples["trial_id"] == trial].head(100).copy()


@pytest.fixture(scope="module")
def gaze_file(raw_gaze, tmp_path_factory) -> str:
    path = tmp_path_factory.mktemp("raw_gaze") / "gaze.csv"
    raw_gaze[["participant_id", "unique_trial_id", "x", "y", "timestamp_ms"]].to_csv(
        path, index=False
    )
    return str(path)


@pytest.fixture(scope="module")
def two_trial_raw_gaze(raw_gaze) -> pd.DataFrame:
    """The same samples as a second reader's trial too, so a pool has two."""
    second = raw_gaze.assign(
        participant_id="p_other",
        trial_id=raw_gaze["trial_id"] + "_b",
        unique_trial_id=raw_gaze["trial_id"] + "_b",
        text_id=raw_gaze["trial_id"] + "_b",
    )
    return pd.concat([raw_gaze, second], ignore_index=True)


def _key(raw_gaze):
    return str(raw_gaze["participant_id"].iloc[0]), str(raw_gaze["trial_id"].iloc[0])


# -----------------------------------------------------------------------------
# (b) the Illustration disclosure — nothing is derived from samples
# -----------------------------------------------------------------------------


def test_raw_gaze_only_reader_and_text_reach_the_wizard_and_data_editor(
    raw_gaze, monkeypatch
):
    from scanpath_studio.dataio import metadata
    from scanpath_studio.ui import metadata_editor, trial_filters_ui

    reader, trial = _key(raw_gaze)
    text_id = str(raw_gaze["text_id"].iloc[0])
    state = {}
    monkeypatch.setattr(metadata_editor.st, "session_state", state)
    for grain, column, value in (
        ("participant", "participant_id", reader),
        ("trial", "trial_id", trial),
        ("text", "text_id", text_id),
    ):
        raw = metadata.Grain(grain).raw_key
        state[raw] = pd.DataFrame({column: [value], "label": ["match"]})
        state[f"{grain}_metadata_id_column"] = (
            column if grain == "participant" else [column]
        )
        state[f"{grain}_metadata_keep_fields"] = ["label"]
    metadata_editor.commit_deferred_metadata({"raw_gaze": raw_gaze})
    for grain in ("participant", "trial", "text"):
        attached = metadata.Grain(grain).session_key
        assert len(state[attached].report.matched) == 1
        assert state[attached].report.is_clean
    readings = trial_filters_ui.metadata_readings(None, None, raw_gaze)
    assert readings.to_records(index=False).tolist() == [(reader, trial, text_id)]


def test_editing_raw_gaze_preserves_the_text_mapping():
    from scanpath_studio.dataio import data, metadata

    source = pd.DataFrame(
        {"participant_id": ["r"], "trial_id": ["t"], "x": [1], "y": [2]}
    )
    samples = data.normalize(
        TableKind.RAW_GAZE, source, data.propose_raw_gaze_schema(source)
    ).frame
    remapped = data.remap_normalized_frame(
        samples, data.propose_raw_gaze_schema(samples), kind="raw_gaze"
    ).frame
    words = source.assign(text_id="passage", **{data.TEXT_ID_MAPPED: True})
    assert metadata.text_keys(metadata.recording_keys(remapped, words)) == {"passage"}


def test_raw_gaze_is_never_an_illustration_reason():
    import inspect

    assert "raw_gaze_only" not in inspect.signature(illustration_reasons).parameters
    assert illustration_reasons({}) == []


# -----------------------------------------------------------------------------
# (c) the chips — absent, not measured zeros
# -----------------------------------------------------------------------------


class TestSummaryRows:
    def test_a_raw_gaze_only_trial_counts_its_samples_and_nothing_else(self, raw_gaze):
        rows = tabs._summary_rows(
            empty_words_frame(), empty_fixations_frame(), raw_gaze
        )
        assert rows == [
            {"Field": "Number of gaze samples", "Value": f"{len(raw_gaze):,}"}
        ]

    def test_a_words_only_trial_has_no_reading_time_or_fixation_count(self):
        words, _ = sps.load_sample_data(names="canonical")
        pid, tid = words["participant_id"].iloc[0], words["trial_id"].iloc[0]
        trial_words = words[
            (words["participant_id"] == pid) & (words["trial_id"] == tid)
        ].drop(columns=["trial_dwell_time_ms"], errors="ignore")
        fields = [
            row["Field"]
            for row in tabs._summary_rows(trial_words, empty_fixations_frame())
        ]
        assert fields == ["Number of words"]

    def test_a_fixation_trial_keeps_every_row_it_had(self):
        words, fixations = sps.load_sample_data(names="canonical")
        pid, tid = fixations["participant_id"].iloc[0], fixations["trial_id"].iloc[0]

        def trial(frame):
            return frame[(frame["participant_id"] == pid) & (frame["trial_id"] == tid)]

        fields = [
            row["Field"] for row in tabs._summary_rows(trial(words), trial(fixations))
        ]
        assert fields == [
            "Total fixation time (s)",
            "Trial duration (s)",
            "Number of words",
            "Number of fixations",
            "Fixations in word boxes",
        ]

    def test_the_chip_strip_writes_the_sample_count_and_no_zeros(
        self, raw_gaze, monkeypatch
    ):
        written: list[str] = []
        monkeypatch.setattr(
            tabs.st, "markdown", lambda body, **kw: written.append(str(body))
        )
        tabs._render_trial_condition_chips(
            empty_words_frame(),
            empty_fixations_frame(),
            "p1",
            ["@reading_time_s", "@fixation_count", "@gaze_sample_count"],
            trial_raw_gaze=raw_gaze,
        )
        table = " ".join(written)
        assert ">Number of gaze samples</th>" in table
        assert f">{len(raw_gaze):,}</td>" in table
        assert "Total fixation time" not in table
        assert "Number of fixations" not in table


def test_the_note_above_the_plot_says_nothing_is_detected():
    note = tabs._no_fixations_note(
        trial_has_fixations=False,
        trial_has_raw_gaze=True,
        raw_gaze_shown=True,
        animate_requested=True,
        compare_requested=False,
    )
    assert "Raw gaze only" in note
    assert "does not detect fixations" in note
    assert "timestamped screen positions" in note
    # Off → it says how to see them.
    assert "Turn on" in tabs._no_fixations_note(
        trial_has_fixations=False,
        trial_has_raw_gaze=True,
        raw_gaze_shown=False,
        animate_requested=False,
        compare_requested=False,
    )
    # One of the trial's screens is named as the screen.
    screen_note = tabs._no_fixations_note(
        trial_has_fixations=False,
        trial_has_raw_gaze=True,
        raw_gaze_shown=True,
        animate_requested=False,
        compare_requested=False,
        screen=True,
    )
    assert "no fixations on this screen" in screen_note
    assert "This screen has no fixations." in tabs._no_fixations_note(
        trial_has_fixations=False,
        trial_has_raw_gaze=False,
        raw_gaze_shown=False,
        animate_requested=True,
        compare_requested=False,
        screen=True,
    )
    # A trial with fixations says nothing.
    assert not tabs._no_fixations_note(
        trial_has_fixations=True,
        trial_has_raw_gaze=True,
        raw_gaze_shown=True,
        animate_requested=True,
        compare_requested=True,
    )


# -----------------------------------------------------------------------------
# (a) the per-dataset default, and the user's choice winning
# -----------------------------------------------------------------------------


class TestRawGazeDefault:
    RAW = ("Gaze", None)
    DEMO = (DEMO_CHOICE, None)

    def test_opening_a_samples_only_dataset_turns_the_layer_on(self):
        session = {LAYER: False}
        seed_raw_gaze_default(session, self.RAW, samples_only=True)
        assert session[LAYER] is True

    def test_an_explicit_off_on_that_dataset_sticks(self):
        session = {LAYER: False}
        seed_raw_gaze_default(session, self.RAW, samples_only=True)
        session[LAYER] = False  # the user switches it off
        seed_raw_gaze_default(session, self.RAW, samples_only=True)  # a rerun
        assert session[LAYER] is False

    def test_leaving_puts_back_what_the_next_dataset_had(self):
        session = {LAYER: False}
        seed_raw_gaze_default(session, self.RAW, samples_only=True)
        seed_raw_gaze_default(session, self.DEMO, samples_only=False)
        assert session[LAYER] is False
        assert RAW_GAZE_SNAP_RESTORE_KEY not in session
        # …and a never-set key goes back to absent, i.e. the factory default.
        session = {}
        seed_raw_gaze_default(session, self.RAW, samples_only=True)
        seed_raw_gaze_default(session, self.DEMO, samples_only=False)
        assert LAYER not in session

    def test_a_fixation_dataset_is_left_alone(self):
        session = {LAYER: True}
        seed_raw_gaze_default(session, self.DEMO, samples_only=False)
        assert session[LAYER] is True
        assert session[RAW_GAZE_SEEDED_FOR_KEY]

    def test_a_link_that_named_the_layer_wins(self):
        session = {LAYER: False}
        seed_raw_gaze_default(
            session, self.RAW, samples_only=True, link_names_layer=True
        )
        assert session[LAYER] is False

    def test_a_named_preset_or_reset_decides_again(self):
        from scanpath_studio.ui.controls import _forget_raw_gaze_default

        session = {LAYER: False}
        seed_raw_gaze_default(session, self.RAW, samples_only=True)
        session[LAYER] = False  # e.g. the Scanpath preset's own value
        _forget_raw_gaze_default(session)
        seed_raw_gaze_default(session, self.RAW, samples_only=True)
        assert session[LAYER] is True

    def test_the_decision_rides_the_recovery_cache(self):
        from scanpath_studio.dataio.persistence import _SESSION_KEYS

        assert {RAW_GAZE_SEEDED_FOR_KEY, RAW_GAZE_SNAP_RESTORE_KEY} <= _SESSION_KEYS

    def test_a_link_value_is_not_stashed_as_the_users(self):
        """The link overwrote nothing, so leaving has nothing to put back."""
        session = {LAYER: False}
        seed_raw_gaze_default(
            session, self.RAW, samples_only=True, link_names_layer=True
        )
        assert RAW_GAZE_SNAP_RESTORE_KEY not in session
        seed_raw_gaze_default(session, self.DEMO, samples_only=False)
        assert session[LAYER] is False

    def test_a_link_on_leaving_drops_an_old_stash_rather_than_writing_it(self):
        """Relaunch + link: the recovery cache still holds a stash from a
        raw-gaze visit, and a link with `show_raw_gaze=1` opens a fixation
        dataset — the link's value stands, the stash goes."""
        session = {
            LAYER: True,  # seeded by the link
            RAW_GAZE_SNAP_RESTORE_KEY: {"value": False},  # from the cache
            RAW_GAZE_SEEDED_FOR_KEY: "Gaze\x1fNone",
        }
        seed_raw_gaze_default(
            session, self.DEMO, samples_only=False, link_names_layer=True
        )
        assert session[LAYER] is True
        assert RAW_GAZE_SNAP_RESTORE_KEY not in session

    def test_a_link_belongs_to_the_dataset_it_was_opened_on(self):
        asked = []

        def link() -> bool:
            asked.append(1)
            return True

        session = {LAYER: False}  # the link said 0
        seed_raw_gaze_default(
            session, self.RAW, samples_only=True, link_names_layer=link
        )
        assert session[LAYER] is False
        # The user opens another raw-gaze-only dataset of their own.
        seed_raw_gaze_default(
            session, ("Other gaze", None), samples_only=True, link_names_layer=link
        )
        assert session[LAYER] is True
        # And the link is asked once, not on every decision or rerun.
        seed_raw_gaze_default(
            session, ("Other gaze", None), samples_only=True, link_names_layer=link
        )
        assert len(asked) == 1


# -----------------------------------------------------------------------------
# The trial pool — trials only the samples have are trials
# -----------------------------------------------------------------------------


class TestPool:
    def test_samples_only_trials_survive_beside_fixations(self, raw_gaze):
        words, fixations = sps.load_sample_data(names="canonical")
        extra = raw_gaze.assign(trial_id="samples_only", unique_trial_id="samples_only")
        gaze = pd.concat([raw_gaze, extra], ignore_index=True)
        kept = raw_gaze_in_pool(gaze, words, fixations, words, fixations)
        assert set(kept["trial_id"]) == {raw_gaze["trial_id"].iloc[0], "samples_only"}

    def test_a_filtered_out_trial_takes_its_samples_with_it(self, raw_gaze):
        words, fixations = sps.load_sample_data(names="canonical")
        _, tid = _key(raw_gaze)
        pool = fixations[fixations["trial_id"] != tid]
        kept = raw_gaze_in_pool(raw_gaze, words, fixations, words.iloc[0:0], pool)
        assert kept.empty

    def test_nothing_dropped_is_the_same_frame(self, raw_gaze):
        assert (
            raw_gaze_in_pool(
                raw_gaze, empty_words_frame(), empty_fixations_frame(), None, None
            )
            is raw_gaze
        )

    def test_the_picker_lists_a_samples_only_trial(self, raw_gaze):
        words, fixations = sps.load_sample_data(names="canonical")
        extra = raw_gaze.assign(trial_id="samples_only", unique_trial_id="samples_only")
        source = combo_source(fixations, words, extra)
        assert "samples_only" in set(source["trial_id"].astype(str))
        assert set(fixations["trial_id"]) <= set(source["trial_id"])
        # No raw-gaze-only trial → the very same frame, so the cache is unchanged.
        assert combo_source(fixations, words, raw_gaze) is fixations
        assert combo_source(empty_fixations_frame(), empty_words_frame(), raw_gaze) is (
            raw_gaze
        )


# -----------------------------------------------------------------------------
# Headless API
# -----------------------------------------------------------------------------


class TestApi:
    def test_list_trials_takes_the_samples(self, raw_gaze):
        trials = sps.list_trials(raw_gaze=raw_gaze)
        assert list(trials.itertuples(index=False, name=None)) == [_key(raw_gaze)]

    def test_plot_scanpath_draws_the_samples_alone(self, raw_gaze):
        fig = sps.plot_scanpath(raw_gaze=raw_gaze)
        assert [trace.name for trace in fig.data] == ["Raw gaze"]
        assert len(fig.data[0].x) == len(raw_gaze)
        # Nothing derived, so no Illustration label.
        assert not [a for a in fig.layout.annotations if "Illustration" in str(a.text)]

    def test_plot_scanpath_over_words_without_fixations(self, raw_gaze):
        words, _ = sps.load_sample_data(names="canonical")
        pid, tid = _key(raw_gaze)
        fig = sps.plot_scanpath(words, None, pid, tid, raw_gaze=raw_gaze)
        names = [trace.name for trace in fig.data]
        assert "Raw gaze" in names and "words" in names

    def test_illustration_keeps_the_samples_when_they_are_all_there_is(self, raw_gaze):
        """As the app's Illustration does on a dataset without fixations."""
        words, _ = sps.load_sample_data(names="canonical")
        pid, tid = _key(raw_gaze)
        fig = sps.plot_scanpath(
            words, None, pid, tid, raw_gaze=raw_gaze, illustration=True
        )
        assert "Raw gaze" in [trace.name for trace in fig.data]

    def test_illustration_hides_the_samples_under_fixations(self, raw_gaze):
        words, fixations = sps.load_sample_data(names="canonical")
        pid, tid = _key(raw_gaze)

        def drawn(**options: object) -> list[str]:
            fig = sps.plot_scanpath(
                words, fixations, pid, tid, raw_gaze=raw_gaze, **options
            )
            return [trace.name for trace in fig.data]

        assert "Raw gaze" in drawn()
        assert "Raw gaze" not in drawn(illustration=True)
        assert "Raw gaze" in drawn(illustration=True, show_raw_gaze=True)

    def test_animate_scanpath_replays_samples_without_fixations(self, raw_gaze):
        gaze = raw_gaze.iloc[:4].assign(
            timestamp_ms=[105, 100, 105, 110], x=[2, 1, 3, 4], y=20
        )
        fig = sps.animate_scanpath(raw_gaze=gaze, anim_grid_step_ms=5)
        # The samples, then the time color bar on a trace no frame touches.
        assert [t.name for t in fig.data] == ["Raw gaze", "Raw gaze colorbar"]
        assert [t.marker.showscale for t in fig.data] == [False, True]
        assert {i for frame in fig.frames for i in frame.traces} == {0}
        assert not fig.data[0].showlegend
        assert list(fig.data[0].x) == [1]
        assert [list(frame.data[0].x) for frame in fig.frames] == [[1], [3], [4]]
        with pytest.raises(ValueError, match="timestamp"):
            sps.animate_scanpath(raw_gaze=gaze.drop(columns="timestamp_ms"))
        words, _ = sps.load_sample_data(names="canonical")
        pid, tid = _key(raw_gaze)
        with pytest.raises(ValueError, match="no fixations to replay"):
            sps.animate_scanpath(words, None, pid, tid)

    def test_the_raw_gaze_legend_entry_outlasts_tracking_loss(self, raw_gaze):
        gaze = raw_gaze.iloc[:4].assign(
            timestamp_ms=[100, 105, 110, 115], x=[1, None, None, 4], y=20
        )
        fig = sps.animate_scanpath(
            raw_gaze=gaze, anim_grid_step_ms=5, show_raw_gaze_legend=True
        )
        entries = [i for i, t in enumerate(fig.data) if t.showlegend]
        assert [fig.data[i].name for i in entries] == ["Raw gaze"]
        # The frames empty the sample trace during the loss; the entry is a
        # trace no frame touches, so Plotly keeps it in the legend.
        assert [] in [list(frame.data[0].x) for frame in fig.frames]
        assert not {i for frame in fig.frames for i in frame.traces} & set(entries)
        assert fig.data[entries[0]].legendgroup == fig.data[0].legendgroup
        assert fig.layout.legend.x <= 1 and fig.layout.legend.xanchor == "right"

    @pytest.mark.parametrize(
        ("mode", "hold", "expected"),
        [
            ("current", False, [[], [1], [], [3], [4], [4], [4], [], [8], []]),
            ("current", True, [[], [1], [1], [3], [4], [4], [4], [4], [8], [8]]),
            ("trail", False, [[], [1], [1], [3], [3, 4], [4], [], [], [8], [8]]),
            (
                "all",
                False,
                [
                    [],
                    [1],
                    [1],
                    [1, 3],
                    [1, 3, 4],
                    [1, 3, 4],
                    [1, 3, 4],
                    [1, 3, 4],
                    [1, 3, 4, 8],
                    [1, 3, 4, 8],
                ],
            ),
        ],
    )
    def test_raw_gaze_display_over_blinks_and_silence(
        self, raw_gaze, mode, hold, expected
    ):
        gaze = raw_gaze.iloc[:7].assign(
            timestamp_ms=[0, 10, 20, 30, 40, 80, 90],
            x=[None, 1, None, 3, 4, 8, None],
            y=10,
        )
        fig = sps.animate_scanpath(
            raw_gaze=gaze,
            anim_grid_step_ms=10,
            gaze_history=mode,
            gaze_trail_ms=20,
            gaze_hold=hold,
        )
        assert [list(fr.data[0].x) for fr in fig.frames] == expected
        assert list(fig.layout.meta["scanpath_frame_times_ms"]) == list(
            range(0, 91, 10)
        )

    def test_stepping_preserves_missing_rows_and_duplicate_timestamp_order(
        self, raw_gaze
    ):
        from scanpath_studio.figures import replay_frames

        gaze = raw_gaze.iloc[:8].assign(
            timestamp_ms=[2, 1, 2, 2, 3, 4, 5, 6],
            x=[None, 1, 2, None, None, 4, None, 6],
            y=5,
        )
        fig = sps.animate_scanpath(raw_gaze=gaze)
        run = fig.layout.meta[replay_frames.READINGS][0]
        assert run["missing_steps"] == [1, 3, 4, 6]
        assert run["missing_timestamps"] == [2, 2, 3, 5]
        assert run["timestamps"] == [1, 2, 4, 6]
        fixes = pd.DataFrame({"timestamp_ms": [3], "duration_ms": [2]})
        window = replay_frames.samples_in_fixation_window(
            replay_frames.timed_samples(gaze), fixes
        )
        indices, stamps = replay_frames.missing_steps(window)
        assert indices.tolist() == [0, 2]
        assert stamps.tolist() == [3, 5]

    def test_a_tracking_loss_only_window_and_recording_keep_their_steps(self):
        from scanpath_studio.dataio.synthetic import load_synthetic_data
        from scanpath_studio.figures import replay_frames

        words, fixes = load_synthetic_data()
        pid, tid = _key(fixes)
        gaze = pd.DataFrame(
            dict(
                participant_id=pid,
                trial_id=tid,
                timestamp_ms=[0, 10, 20, 100],
                x=[0, None, None, 2],
                y=10,
            )
        )
        fixes = fixes.iloc[:2].assign(
            timestamp_ms=[10, 100], duration_ms=[10, 10], order_in_trial=[1, 2]
        )
        for fig in (
            sps.animate_scanpath(
                words, fixes, raw_gaze=gaze, fixation_index_range=(1, 1)
            ),
            sps.animate_scanpath(
                raw_gaze=gaze.iloc[1:3], gaze_history="all", gaze_fade=True
            ),
        ):
            run = fig.layout.meta[replay_frames.READINGS][-1]
            assert run["timestamps"] == [] and run["missing_steps"] == [0, 1]
            assert run["missing_timestamps"] == [10, 20]
            assert all(not frame.data[-1].x for frame in fig.frames)

    def test_gaze_fade_scales_the_layer_opacity(self, raw_gaze):
        gaze = raw_gaze.iloc[:3].assign(timestamp_ms=[20, 30, 40], x=[1, 2, 3], y=10)
        kw = dict(
            raw_gaze=gaze,
            anim_grid_step_ms=10,
            raw_gaze_opacity=0.5,
            gaze_history="all",
        )
        plain = sps.animate_scanpath(**kw)
        assert plain.data[0].marker.opacity == 0.5
        assert plain.frames[-1].data[0].marker.opacity is None
        faded = sps.animate_scanpath(**kw, gaze_fade=True)
        assert list(faded.frames[-1].data[0].marker.opacity) == pytest.approx(
            [0.1, 0.3, 0.5]
        )

    def test_independent_recordings_can_share_ids_and_keep_their_own_clocks(self):
        samples_a = pd.DataFrame(
            dict(
                participant_id="reader",
                trial_id="reading",
                timestamp_ms=[400, 420],
                x=[11, 12],
                y=20,
                canvas_width=800,
                canvas_height=600,
            )
        )
        samples_b = samples_a.assign(timestamp_ms=[1000, 1010], x=[31, 32])
        fig = sps.animate_scanpath(
            raw_gaze=samples_a,
            raw_gaze_b=samples_b,
            dataset_b="Second",
            trial_b=_key(samples_b),
            anim_grid_step_ms=10,
        )
        assert [list(trace.x) for trace in fig.frames[0].data] == [[11], [31]]
        assert [list(trace.x) for trace in fig.frames[1].data] == [[11], [32]]
        assert [list(trace.x) for trace in fig.frames[2].data] == [[12], [32]]
        # B's samples cannot be replayed without a clock: A is, with a warning.
        with pytest.warns(UserWarning, match="only scanpath A is replayed"):
            alone = sps.animate_scanpath(
                raw_gaze=samples_a, raw_gaze_b=samples_b.drop(columns="timestamp_ms")
            )
        assert [list(trace.x) for trace in alone.frames[-1].data] == [[12]]
        with pytest.raises(ValueError, match="different screens"):
            sps.animate_scanpath(
                raw_gaze=samples_a,
                raw_gaze_b=samples_b.assign(canvas_width=1024),
                dataset_b="Second",
            )

    def test_one_sample_has_a_visible_movie_frame(self, raw_gaze):
        fig = sps.animate_scanpath(raw_gaze=raw_gaze.iloc[:1].assign(x=10, y=20))
        assert len(fig.frames) == 1
        assert list(fig.frames[0].data[0].x) == [10]
        assert api.animation_clip_frame_ms(fig) > 0

    def test_samples_preserve_the_lead_in_and_respect_a_fixation_window(self, raw_gaze):
        _, fixations = sps.load_sample_data(names="canonical")
        pid, tid = _key(raw_gaze)
        fixations = (
            fixations.loc[
                fixations["participant_id"].astype(str).eq(pid)
                & fixations["trial_id"].astype(str).eq(tid)
            ]
            .iloc[:2]
            .assign(timestamp_ms=[110, 130], duration_ms=10, order_in_trial=[1, 2])
        )
        samples = raw_gaze.iloc[:5].assign(
            timestamp_ms=[100, 110, 130, 140, 145], x=10, y=20
        )
        replay = sps.animate_scanpath(
            None, fixations, raw_gaze=samples, anim_grid_step_ms=10
        )
        assert replay.layout.meta["scanpath_fixation_steps"][0]["times"] == [10.0, 30.0]
        window = sps.animate_scanpath(
            None, fixations, raw_gaze=samples, fixation_index_range=(2, 2)
        )
        assert window.layout.meta["scanpath_fixation_steps"][-1]["timestamps"] == [
            130,
            140,
        ]

    def test_figure_code_writes_a_samples_only_recipe_that_runs(
        self, raw_gaze, tmp_path, gaze_file
    ):
        pid, tid = _key(raw_gaze)
        code = sps.figure_code(
            source="raw_gaze",
            source_options={"raw_gaze": [gaze_file]},
            participant=pid,
            trial=tid,
            show_raw_gaze=True,
            flavor="python",
            output=str(tmp_path / "rg.html"),
        )
        assert "words, fixations = None, None" in code
        assert "raw_gaze=raw_gaze" in code
        exec(compile(code, "<snippet>", "exec"), {})  # noqa: S102
        assert (tmp_path / "rg.html").is_file()


# -----------------------------------------------------------------------------
# CLI
# -----------------------------------------------------------------------------


class TestCli:
    def test_raw_gaze_alone_is_an_input(self, capsys, raw_gaze, gaze_file):
        cli.main(["render", "--raw-gaze", gaze_file, "--list-trials"])
        out = capsys.readouterr().out
        assert raw_gaze["trial_id"].iloc[0] in out

    def test_it_renders_the_samples(self, tmp_path, gaze_file):
        out = tmp_path / "rg.html"
        cli.main(["render", "--raw-gaze", gaze_file, "-o", str(out)])
        assert "Raw gaze" in out.read_text(encoding="utf-8")

    def test_illustration_keeps_the_samples_alone(self, tmp_path, gaze_file):
        out = tmp_path / "rg.html"
        cli.main(["render", "--raw-gaze", gaze_file, "--illustration", "-o", str(out)])
        assert '"name":"Raw gaze"' in out.read_text(encoding="utf-8")

    def test_illustration_over_fixations_hides_them_in_the_figure_and_its_code(
        self, tmp_path, gaze_file, raw_gaze, capsys
    ):
        pid, tid = _key(raw_gaze)
        out = tmp_path / "rg.html"
        args = ["render", "--sample", "--raw-gaze", gaze_file, "-p", pid, "-t", tid]
        cli.main([*args, "--illustration", "--print-code", "python", "-o", str(out)])
        assert '"name":"Raw gaze"' not in out.read_text(encoding="utf-8")
        # The printed recipe leaves the hidden samples out too, so it draws
        # what the command drew.
        assert "raw_gaze" not in capsys.readouterr().out

    @pytest.mark.parametrize(
        "flags",
        [
            ["--compare-participant", "p_other", "--compare-trial", "t_other"],
        ],
    )
    def test_the_fixation_modes_say_why_not(self, tmp_path, flags, gaze_file):
        with pytest.raises(SystemExit, match="does not turn into fixations"):
            cli.main(
                [
                    "render",
                    "--raw-gaze",
                    gaze_file,
                    "-o",
                    str(tmp_path / "rg.html"),
                    *flags,
                ]
            )

    def test_print_code_names_the_samples_as_the_data(
        self, tmp_path, capsys, gaze_file
    ):
        cli.main(
            [
                "render",
                "--raw-gaze",
                gaze_file,
                "-o",
                str(tmp_path / "rg.html"),
                "--print-code",
                "both",
            ]
        )
        out = capsys.readouterr().out
        assert "words, fixations = None, None" in out
        assert "--sample" not in out
        command = out[out.index("scanpath-studio render") :].replace("\\\n", " ")
        assert shlex.split(command)[:4] == [
            "scanpath-studio",
            "render",
            "--raw-gaze",
            gaze_file,
        ]

    def test_raw_gaze_beside_another_input_is_still_a_layer(self, gaze_file):
        with pytest.raises(SystemExit):
            cli.main(
                [
                    "render",
                    "--potec",
                    "nowhere",
                    "--sample",
                    "--raw-gaze",
                    gaze_file,
                    "-o",
                    "x.html",
                ]
            )


def test_the_share_snippet_of_an_uploaded_samples_only_dataset(raw_gaze):
    """Share → Code on an uploaded raw-gaze-only dataset: no two-table loader
    it could never have run, and the placeholder is said out loud."""
    from streamlit.testing.v1 import AppTest

    del raw_gaze  # the script builds its own session
    at = AppTest.from_function(_snippet_source_script, default_timeout=60)
    at.run()
    assert not at.exception, at.exception
    assert at.session_state["_kind"] == cs.SOURCE_RAW_GAZE


def _snippet_source_script():
    import streamlit as st

    from scanpath_studio import api
    from scanpath_studio.dataio.data import empty_fixations_frame, empty_words_frame
    from scanpath_studio.ui.url_state import _snippet_source

    st.session_state["_datasets"] = {
        "Gaze": {
            "words": empty_words_frame(),
            "fixations": empty_fixations_frame(),
            "raw_gaze": api.load_sample_raw_gaze(names="canonical"),
        }
    }
    st.session_state["_kind"] = _snippet_source("Gaze").kind


# -----------------------------------------------------------------------------
# Export bundle
# -----------------------------------------------------------------------------


def test_the_bundle_draws_and_writes_a_samples_only_trial(raw_gaze):
    from scanpath_studio.figures.export import ExportOptions, ExportRequest, bulk_export
    from scanpath_studio.ui.trial_picker import build_combo_options

    combos, _, _ = build_combo_options(raw_gaze)
    # The layer switch is all the batch needs; every other option takes the
    # builder default.
    settings = {"show_raw_gaze": True}
    data, progress = bulk_export(
        ExportRequest(
            combos,
            empty_words_frame(),
            empty_fixations_frame(),
            canvas_width=2560,
            canvas_height=1440,
            base_font_size=16,
            font_family="Arial",
            x_field="x",
            y_field="y",
            settings=settings,
            raw_gaze=raw_gaze,
        ),
        ExportOptions(
            include_png=False,
            include_svg=False,
            include_html=True,
            include_raw_gaze=True,
        ),
    )
    assert not progress.errors, progress.errors
    names = zipfile.ZipFile(io.BytesIO(data)).namelist()
    figure = next(name for name in names if name.endswith("figure.html"))
    table = next(name for name in names if name.endswith("raw_gaze.csv"))
    archive = zipfile.ZipFile(io.BytesIO(data))
    assert "Raw gaze" in archive.read(figure).decode("utf-8")
    assert len(pd.read_csv(io.BytesIO(archive.read(table)))) == len(raw_gaze)


def test_the_bundle_exports_multipart_samples_one_screen_at_a_time(
    two_screen_raw_gaze,
):
    """A samples-only trial takes its screens from its samples, so each screen is
    its own folder and figure rather than both coordinate spaces pooled; a trial
    with fixations beside it keeps its own screens."""
    from scanpath_studio.dataio.synthetic import make_multipart_synthetic_data
    from scanpath_studio.figures.export import ExportOptions, ExportRequest, bulk_export
    from scanpath_studio.ui.trial_picker import build_combo_options

    gaze = two_screen_raw_gaze.assign(
        canvas_width=[640 if s == "s1" else 800 for s in two_screen_raw_gaze.screen_id],
        canvas_height=[
            480 if s == "s1" else 600 for s in two_screen_raw_gaze.screen_id
        ],
    )
    words, fixations = make_multipart_synthetic_data()
    combos = pd.concat(
        [api.list_trials(words, fixations), build_combo_options(gaze)[0]],
        ignore_index=True,
    )
    data, progress = bulk_export(
        ExportRequest(
            combos,
            words,
            fixations,
            canvas_width=2560,
            canvas_height=1440,
            base_font_size=16,
            font_family="Arial",
            x_field="x",
            y_field="y",
            settings={"show_raw_gaze": True},
            raw_gaze=gaze,
        ),
        ExportOptions(
            include_png=False,
            include_svg=False,
            include_html=True,
            include_raw_gaze=True,
            include_plot_config=True,
        ),
    )
    assert not progress.errors, progress.errors
    assert progress.total_trials == 4
    archive = zipfile.ZipFile(io.BytesIO(data))
    names = archive.namelist()
    for screen, (width, height) in {"s1": (640, 480), "s2": (800, 600)}.items():
        folder = next(
            n.rsplit("/", 1)[0]
            for n in names
            if n.endswith(f"-{screen}/raw_gaze.csv") and "/screens/" in n
        )
        table = pd.read_csv(io.BytesIO(archive.read(f"{folder}/raw_gaze.csv")))
        assert len(table) == int((gaze["screen_id"] == screen).sum())
        config = json.loads(archive.read(f"{folder}/plot_config.json"))
        assert config["canvas_px"] == {"width": width, "height": height}
    assert any("screen-001-intro/" in n for n in names)


# -----------------------------------------------------------------------------
# The app — the Scanpath and Corpus views on a raw-gaze-only dataset
# -----------------------------------------------------------------------------


def _stored(words, fixations, gaze) -> dict:
    return {
        "words": words,
        "fixations": fixations,
        "raw_gaze": gaze,
        "filter_fields": [],
        "composite_trial_columns": [],
    }


@pytest.fixture
def figures(monkeypatch):
    """Every spatial figure the Scanpath view draws, in order."""
    drawn: list = []
    real = tabs.render_true_scale_chart

    def spy(fig, *args, **kwargs):
        drawn.append(fig)
        return real(fig, *args, **kwargs)

    monkeypatch.setattr(tabs, "render_true_scale_chart", spy)
    return drawn


@pytest.mark.timeout(240)
class TestScanpathView:
    NAME = "Gaze"

    def _open(self, gaze, *, words=None, fixations=None, demo_first=True):
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
        if demo_first:
            # The demo's layer default (off) is already in session when the
            # raw-gaze dataset is opened.
            at.run()
        at.session_state["_datasets"] = {
            self.NAME: _stored(
                empty_words_frame() if words is None else words,
                empty_fixations_frame() if fixations is None else fixations,
                gaze,
            )
        }
        at.session_state["data_source_choice"] = self.NAME
        at.run()
        assert not at.exception, at.exception
        return at

    def test_it_opens_showing_the_samples(self, raw_gaze, figures):
        at = self._open(raw_gaze)
        assert at.session_state[LAYER] is True
        figure = figures[-1]
        assert [trace.name for trace in figure.data] == ["Raw gaze"]
        assert not [
            a for a in figure.layout.annotations if "Illustration" in str(a.text)
        ]
        chips = " ".join(
            m.value for m in at.markdown if '<table class="sps-chip-table"' in m.value
        )
        assert ">Number of gaze samples</th>" in chips
        assert f">{len(raw_gaze):,}</td>" in chips
        assert ">0.0</td>" not in chips and "Number of fixations" not in chips
        captions = " ".join(c.value for c in at.caption)
        assert "Raw gaze only" in captions
        assert "does not detect fixations" in captions
        # The fixation layers grey with the reason, keeping their values.
        assert at.toggle(key=editor_key(at, "global_show_fixations")).disabled
        assert at.toggle(key=editor_key(at, "global_show_saccades")).disabled

        # The user's own choice wins: off stays off across reruns…
        at.toggle(key=editor_key(at, LAYER)).set_value(False).run()
        at.run()
        assert at.session_state[LAYER] is False
        # …and leaving for the demo puts back the demo's own value.
        at.session_state["data_source_choice"] = DEMO_CHOICE
        at.run()
        assert not at.exception, at.exception
        assert at.session_state[LAYER] is False

    def test_animate_on_replays_a_samples_only_recording(self, raw_gaze):
        at = self._open(raw_gaze, demo_first=False)
        at.toggle(key=editor_key(at, "single_animate")).set_value(True).run()
        assert not at.exception, at.exception
        assert at.session_state[tabs.SNIPPET_STATE_KEY].mode.animates
        assert (
            not at.toggle(key=editor_key(at, "global_show_fixations")).value
            or at.toggle(key=editor_key(at, "global_show_fixations")).disabled
        )
        assert "screen_id" in raw_gaze
        assert any("Playback" in c.value and "Screen" in c.value for c in at.caption)

    def test_a_recording_with_only_tracking_loss_opens_its_replay(self, raw_gaze):
        at = self._open(
            raw_gaze.iloc[:3].assign(x=float("nan"), y=float("nan")), demo_first=False
        )
        at.toggle(key=editor_key(at, "single_animate")).set_value(True).run()
        assert not at.exception, at.exception
        assert at.session_state[tabs.SNIPPET_STATE_KEY].mode.animates
        assert not at.selectbox(key=editor_key(at, "global_gaze_history")).disabled
        assert "screen_id" in raw_gaze
        assert any("Playback" in c.value and "Screen" in c.value for c in at.caption)

    def test_raw_only_secondary_reading_follows_the_gaze_switch(self, raw_gaze):
        from streamlit.testing.v1 import AppTest

        from scanpath_studio.dataio.experimental_setup import Provenance, SetupSnapshot
        from scanpath_studio.dataio.synthetic import (
            make_synthetic_fixations,
            make_synthetic_words,
        )
        from scanpath_studio.ui.data_source import COMPARE_SOURCE_KEY

        at = AppTest.from_file(APP_SCRIPT, default_timeout=90)
        setup = SetupSnapshot(screen_provenance=Provenance.MEASURED).to_dict()
        at.session_state["_datasets"] = {
            "A": {
                **_stored(
                    make_synthetic_words(), make_synthetic_fixations(), pd.DataFrame()
                ),
                "setup": setup,
            },
            "B": {
                **_stored(empty_words_frame(), empty_fixations_frame(), raw_gaze),
                "setup": setup,
            },
        }
        at.session_state["data_source_choice"] = "A"
        at.session_state["single_compare_toggle"] = True
        at.session_state["single_animate"] = True
        at.session_state[COMPARE_SOURCE_KEY] = "B"
        at.run()
        assert not at.exception, at.exception
        assert at.session_state[tabs.SNIPPET_STATE_KEY].mode is Mode.REPLAY
        gaze_switch = at.toggle(key=editor_key(at, LAYER))
        assert not gaze_switch.value and not gaze_switch.disabled

        gaze_switch.set_value(True).run()
        assert not at.exception, at.exception
        state = at.session_state[tabs.SNIPPET_STATE_KEY]
        assert state.mode is Mode.CO_REPLAY
        assert state.compare.b.dataset == "B"
        at.toggle(key=editor_key(at, LAYER)).set_value(False).run()
        assert not at.exception, at.exception
        assert at.session_state[tabs.SNIPPET_STATE_KEY].mode is Mode.REPLAY
        assert at.selectbox(key=editor_key(at, COMPARE_SOURCE_KEY)).value == "B"

    def test_gaze_playback_settings_survive_switching_the_display(self, raw_gaze):
        from urllib.parse import parse_qsl

        at = self._open(raw_gaze, demo_first=False)
        at.toggle(key=editor_key(at, "single_animate")).set_value(True).run()
        history = "global_gaze_history"
        assert at.selectbox(key=editor_key(at, history)).value == "current"
        assert not at.checkbox(key=editor_key(at, "global_gaze_hold")).value
        assert at.checkbox(key=editor_key(at, "global_grow_fixations")).disabled
        at.checkbox(key=editor_key(at, "global_gaze_hold")).set_value(True).run()
        at.selectbox(key=editor_key(at, history)).set_value("trail").run()
        assert at.number_input(key=editor_key(at, "global_gaze_trail_ms")).value == 250
        at.number_input(key=editor_key(at, "global_gaze_trail_ms")).set_value(500).run()
        at.checkbox(key=editor_key(at, "global_gaze_fade")).set_value(True).run()
        at.selectbox(key=editor_key(at, history)).set_value("all").run()
        query = dict(parse_qsl(at.session_state["_share_query_current"][0]))
        assert {
            k: query[k]
            for k in ("gaze_history", "gaze_fade", "gaze_trail_ms", "gaze_hold")
        } == {
            "gaze_history": "all",
            "gaze_fade": "1",
            "gaze_trail_ms": "500",
            "gaze_hold": "1",
        }
        at.toggle(key=editor_key(at, "single_animate")).set_value(False).run()
        at.toggle(key=editor_key(at, "single_animate")).set_value(True).run()
        assert at.selectbox(key=editor_key(at, history)).value == "all"
        at.selectbox(key=editor_key(at, history)).set_value("current").run()
        assert at.checkbox(key=editor_key(at, "global_gaze_hold")).value
        assert not at.exception, at.exception

    def test_every_samples_only_trial_is_pickable(self, two_trial_raw_gaze):
        at = self._open(two_trial_raw_gaze, demo_first=False)
        trials = set(at.selectbox(key=editor_key(at, "single_trial_id")).options)
        assert len(trials) == 2

    def test_raw_gaze_beside_fixations_keeps_its_own_trials(self, raw_gaze):
        words, fixations = api.load_scanpath_data(
            *sps.load_sample_data(names="canonical"), names="canonical"
        )
        extra = raw_gaze.assign(trial_id="samples_only", unique_trial_id="samples_only")
        at = self._open(
            pd.concat([raw_gaze, extra], ignore_index=True),
            words=words,
            fixations=fixations,
            demo_first=False,
        )
        options = at.selectbox(key=editor_key(at, "single_trial_id")).options
        assert any("samples_only" in str(option) for option in options)
        # A dataset with fixations keeps the factory default.
        assert at.session_state[LAYER] is False

    def test_the_share_link_round_trips_the_trial_and_the_layer(self, raw_gaze):
        """The link names the samples-only trial and the raw-gaze layer, and a
        recipient who has the same dataset open lands on both — including a
        sender's explicit *off*, which the dataset default must not override."""
        from urllib.parse import parse_qsl

        from streamlit.testing.v1 import AppTest

        at = self._open(raw_gaze, demo_first=False)
        at.toggle(key=editor_key(at, LAYER)).set_value(False).run()
        query, _ = at.session_state["_share_query_current"]
        params = dict(parse_qsl(query))
        pid, tid = _key(raw_gaze)
        assert params["trial_id"] == tid
        assert expand(params)["show_raw_gaze"] == "0"

        recipient = AppTest.from_file(APP_SCRIPT, default_timeout=180)
        for name, value in params.items():
            recipient.query_params[name] = value
        recipient.session_state["_datasets"] = {
            self.NAME: _stored(empty_words_frame(), empty_fixations_frame(), raw_gaze)
        }
        recipient.session_state["data_source_choice"] = self.NAME
        recipient.run()
        assert not recipient.exception, recipient.exception
        assert recipient.session_state["single_trial_id"] == reading_key(pid, tid)
        assert recipient.session_state[LAYER] is False

    def test_corpus_analysis_says_what_it_needs(self, raw_gaze):
        from scanpath_studio.shared.constants import VIEW_CORPUS
        from tests.conftest import pin_view

        at = self._open(raw_gaze, demo_first=False)
        pin_view(at, VIEW_CORPUS)
        at.run()
        assert not at.exception, at.exception
        text = " ".join(i.value for i in at.info)
        assert "add a Words table with per-word measures" in text
        assert "Raw gaze samples do not include per-word reading measures" in text

    def test_the_heatmap_greys_only_with_neither_fixations_nor_words(self, raw_gaze):
        """No fixations and no words: nothing for the heatmap to draw. Words
        alone keep it live — it draws from the word boxes' own measures."""
        at = self._open(raw_gaze, demo_first=False)
        assert at.toggle(key=editor_key(at, "global_show_heatmap")).disabled
        words, _ = api.load_scanpath_data(
            *sps.load_sample_data(names="canonical"), names="canonical"
        )
        pid, tid = _key(raw_gaze)
        trial_words = words[
            (words["participant_id"] == pid) & (words["trial_id"] == tid)
        ]
        at = self._open(raw_gaze, words=trial_words, demo_first=False)
        assert not at.toggle(key=editor_key(at, "global_show_heatmap")).disabled
        assert at.toggle(key=editor_key(at, "global_show_fixations")).disabled


# -----------------------------------------------------------------------------
# list_trials, multipart samples, the layer switched off
# -----------------------------------------------------------------------------


def test_list_trials_lists_each_trial_any_table_has_once(raw_gaze):
    """The union, as the app's picker lists it. A trial whose words are gone is
    still listed for its fixations (not dropped by a words∩fixations rule), its
    samples add no second entry, and a trial only the samples have is added."""
    words, fixations = api.load_scanpath_data(
        *sps.load_sample_data(names="canonical"), names="canonical"
    )
    pid, tid = _key(raw_gaze)
    every = sps.list_trials(words, fixations)
    words = words[~((words["participant_id"] == pid) & (words["trial_id"] == tid))]
    without = sps.list_trials(words, fixations)
    assert len(without) == len(every)
    assert (pid, tid) in set(without.itertuples(index=False, name=None))
    assert len(sps.list_trials(words, fixations, raw_gaze=raw_gaze)) == len(without)
    extra = raw_gaze.assign(trial_id="samples_only", unique_trial_id="samples_only")
    assert len(sps.list_trials(words, fixations, raw_gaze=extra)) == len(without) + 1


@pytest.fixture(scope="module")
def two_screen_raw_gaze(raw_gaze) -> pd.DataFrame:
    """The extract split over two screens. The demo's samples carry their own
    screen, so both the screen and its position are rewritten together."""
    half = len(raw_gaze) // 2
    screens = ["s1"] * half + ["s2"] * (len(raw_gaze) - half)
    positions = [1] * half + [2] * (len(raw_gaze) - half)
    return raw_gaze.assign(screen_id=screens, screen_index=positions)


def test_compare_reader_filter_keeps_a_samples_only_recording(
    two_trial_raw_gaze, monkeypatch
):
    from scanpath_studio.dataio.experimental_setup import SetupSnapshot
    from scanpath_studio.dataio.trial_filters import Participants, TrialFilters
    from scanpath_studio.ui.data_source import SecondaryDataset

    combos = api.list_trials(None, None, raw_gaze=two_trial_raw_gaze)
    source = SecondaryDataset(
        "recordings",
        empty_words_frame(),
        empty_fixations_frame(),
        combos,
        SetupSnapshot(),
        raw_gaze=two_trial_raw_gaze,
    )
    monkeypatch.setitem(tabs.st.session_state, "single_animate", True)
    filters = TrialFilters((Participants(("p_other",), ("cmpfilter_participants",)),))
    assert tabs._narrow_secondary(source, filters).combos[
        "participant_id"
    ].tolist() == ["p_other"]


def test_recorded_screen_gap_uses_the_raw_sample_clock(raw_gaze):
    gaze = raw_gaze.iloc[:4].assign(
        screen_id=["first", "first", "second", "second"],
        screen_index=[1, 1, 2, 2],
        timestamp_ms=[101, 111, 151, 161],
        x=10,
        y=20,
    )
    figures = sps.render_trial_screens(
        None, None, *_key(gaze), animate=True, raw_gaze=gaze, transition_mode="recorded"
    )
    assert figures["first"].layout.meta["transition_after_ms"] == 40
    assert figures["second"].layout.meta["transition_after_ms"] == 0


def test_multipart_samples_draw_one_screen_at_a_time(two_screen_raw_gaze):
    pid, tid = _key(two_screen_raw_gaze)
    parts = sps.list_screens(None, None, pid, tid, raw_gaze=two_screen_raw_gaze)
    assert list(parts["screen_id"]) == ["s1", "s2"]
    first = sps.plot_scanpath(raw_gaze=two_screen_raw_gaze)
    second = sps.plot_scanpath(raw_gaze=two_screen_raw_gaze, screen="s2")
    n_first = int((two_screen_raw_gaze["screen_id"] == "s1").sum())
    assert len(first.data[0].x) == n_first
    assert len(second.data[0].x) == len(two_screen_raw_gaze) - n_first
    with pytest.raises(ValueError, match="Unknown screen"):
        sps.plot_scanpath(raw_gaze=two_screen_raw_gaze, screen="s9")


def test_screen_with_only_samples_is_listed_drawn_and_exported():
    from scanpath_studio.dataio.synthetic import make_multipart_synthetic_data
    from scanpath_studio.figures.export import ExportOptions, ExportRequest, bulk_export

    words, fix = make_multipart_synthetic_data()
    pid, tid = _key(fix)
    # Only the last screen has events. The sample file has no mapped Text ID
    # or ordinal, and lists the overlapping screen second.
    words, fix = (f[f.screen_id.eq("question")] for f in (words, fix))
    source = pd.DataFrame(
        {
            "participant_id": pid,
            "trial_id": tid,
            "screen_id": ["intro", "intro", "question"],
            "x": [12, None, 19],
            "y": [13, None, 20],
            "timestamp_ms": [0, 1, 500],
            "canvas_width": [640, 640, None],
            "canvas_height": [480, 480, None],
            "pupil_area": [100, 0, 110],
        },
        index=[7, 8, 10],
    )
    samples = api.load_raw_gaze(source, names="canonical")
    catalog = api.list_screens(words, fix, raw_gaze=samples)
    assert catalog.screen_id.tolist() == ["intro", "question"]
    assert catalog.screen_index.tolist() == [1, 2]
    assert catalog.text_id.iloc[1] == words.text_id.iat[0]
    fig = api.plot_scanpath(
        words, fix, pid, tid, screen="intro", raw_gaze=samples, fit_to_monitor=True
    )
    assert not any(t.name == "Fixations" for t in fig.data)
    assert list(fig.layout.xaxis.range) == [0, 640]
    assert list(fig.layout.yaxis.range) == [480, 0]
    trace = next(t for t in fig.data if t.name == "Raw gaze")
    assert list(trace.customdata) == [0, 1]
    payload, progress = bulk_export(
        ExportRequest(
            api.list_trials(words, fix, raw_gaze=samples),
            words,
            fix,
            canvas_width=800,
            canvas_height=600,
            base_font_size=16,
            font_family="Arial",
            x_field="x",
            y_field="y",
            settings={},
            raw_gaze=samples,
        ),
        ExportOptions(
            include_png=False,
            include_svg=False,
            include_html=False,
            include_raw_gaze=True,
        ),
    )
    assert not progress.errors
    with zipfile.ZipFile(io.BytesIO(payload)) as bundle:
        paths = [path for path in bundle.namelist() if path.endswith("/raw_gaze.csv")]
        assert len(paths) == 2
        for path in paths:
            table = pd.read_csv(bundle.open(path))
            screen = table.screen_id.unique().item()
            assert f"-{screen}/" in path
            assert (
                table.pupil_area.tolist()
                == source.loc[source.screen_id.eq(screen), "pupil_area"].tolist()
            )


@pytest.mark.parametrize("combine", [False, True])
def test_unassigned_rows_are_exported_exactly_once(combine):
    from scanpath_studio.dataio.synthetic import example_import_tables
    from scanpath_studio.figures.export import ExportOptions, ExportRequest, bulk_export

    words, events = api.load_scanpath_data(*example_import_tables(), names="canonical")
    pid, tid = _key(events)
    source = pd.DataFrame(
        {
            "participant_id": pid,
            "trial_id": tid,
            "screen_id": ["  ", "a", None, "b"],
            "x": [1, 2, 3, 4],
            "y": 10,
            "timestamp_ms": [10, 11, 12, 13],
        }
    )
    samples = api.load_raw_gaze(source, names="canonical")
    parts = api.list_screens(words, events, pid, tid, raw_gaze=samples)
    assert parts.screen_id.tolist() == ["a", "b"] and parts.screen_index.tolist() == [
        1,
        2,
    ]
    combos = api.list_trials(words, events, raw_gaze=samples)
    payload, progress = bulk_export(
        ExportRequest(
            combos,
            words,
            events,
            raw_gaze=samples,
            canvas_width=800,
            canvas_height=600,
            base_font_size=16,
            font_family="Arial",
            x_field="x",
            y_field="y",
            settings={},
        ),
        ExportOptions(
            include_png=False,
            include_svg=False,
            include_html=False,
            include_measures=False,
            include_fixations=True,
            include_raw_gaze=True,
            combine_trials=combine,
        ),
    )
    assert not progress.errors
    with zipfile.ZipFile(io.BytesIO(payload)) as bundle:
        gaze_tables = [
            pd.read_csv(bundle.open(path))
            for path in bundle.namelist()
            if path.endswith(("raw_gaze.csv", "all_raw_gaze.csv"))
        ]
        assert sorted(pd.concat(gaze_tables).timestamp_ms) == [10, 11, 12, 13]
        if not combine:
            assert sorted(
                pd.read_csv(
                    bundle.open(
                        next(
                            p
                            for p in bundle.namelist()
                            if p.endswith("/raw_gaze.csv") and "/screens/" not in p
                        )
                    )
                ).timestamp_ms
            ) == [10, 12]
        fixation_tables = [
            pd.read_csv(bundle.open(path))
            for path in bundle.namelist()
            if path.endswith("fixations.csv")
        ]
        assert len(pd.concat(fixation_tables)) == len(events)


def test_render_lists_the_screens_of_multipart_samples(
    two_screen_raw_gaze, tmp_path, capsys
):
    path = tmp_path / "gaze.csv"
    two_screen_raw_gaze.to_csv(path, index=False)
    cli.main(
        [
            "render",
            "--raw-gaze",
            str(path),
            "--raw-gaze-schema",
            '{"participant": "participant_id", "trial": "trial_id", '
            '"screen_id": "screen_id", "x": "x", "y": "y", '
            '"timestamp": "timestamp_ms"}',
            "--list-screens",
        ]
    )
    out = capsys.readouterr().out
    assert "s1" in out and "s2" in out


def test_the_layer_switched_off_is_written_out(raw_gaze, tmp_path, gaze_file):
    """`plot_scanpath` turns the layer on for the frame it is handed, so on a
    samples-only source *off* must be written, in both flavours."""
    state = cs.ViewRequest(
        mode=Mode.STATIC,
        settings={**api.figure_options("static"), "show_raw_gaze": False},
        participant=_key(raw_gaze)[0],
        trial=_key(raw_gaze)[1],
    )
    source = cs.SnippetSource(
        kind=cs.SOURCE_RAW_GAZE, options={"raw_gaze": [gaze_file]}
    )
    code = cs.reproduction_code(source, state)
    assert "show_raw_gaze=False" in code.python
    assert "--no-show-raw-gaze" in code.cli
    assert not code.cli_unsupported
    # …and both draw no samples.
    assert not sps.plot_scanpath(raw_gaze=raw_gaze, show_raw_gaze=False).data
    out = tmp_path / "off.html"
    cli.main(["render", "--raw-gaze", gaze_file, "--no-raw-gaze", "-o", str(out)])
    assert '"name":"Raw gaze"' not in out.read_text(encoding="utf-8").replace(" ", "")


def test_render_joins_metadata_against_the_samples(
    raw_gaze, tmp_path, capsys, gaze_file
):
    """With raw gaze as the only input the metadata tables join against its
    readers and trials, not against the empty fixations."""
    pid, _ = _key(raw_gaze)
    readers = tmp_path / "readers.csv"
    readers.write_text(f"participant_id,age\n{pid},30\n", encoding="utf-8")
    cli.main(
        [
            "render",
            "--raw-gaze",
            gaze_file,
            "--participant-metadata",
            str(readers),
            "--list-trials",
        ]
    )
    err = capsys.readouterr().err
    assert "for 1 participant." in err, err


# -----------------------------------------------------------------------------
# A link is one visit; trials with words and samples but no fixations
# -----------------------------------------------------------------------------


class TestLinkIsOneVisit:
    RAW = ("Gaze", None)

    def test_a_preset_after_a_link_turns_the_layer_back_on(self):
        from scanpath_studio.ui.controls import _forget_raw_gaze_default

        session = {LAYER: False}  # the link said 0
        seed_raw_gaze_default(
            session, self.RAW, samples_only=True, link_names_layer=True
        )
        assert session[LAYER] is False
        # A built-in quick view: writes the preset's False, drops the link
        # params (so the link no longer names the layer), forgets the decision.
        _forget_raw_gaze_default(session)
        seed_raw_gaze_default(
            session, self.RAW, samples_only=True, link_names_layer=False
        )
        assert session[LAYER] is True

    def test_back_to_the_linked_dataset_does_not_drop_the_next_stash(self):
        """A (linked, off) → C (raw-gaze-only) → A → D (fixations): D keeps
        what it had before C turned the layer on."""
        session = {LAYER: False}

        def seed(name, samples_only):
            seed_raw_gaze_default(
                session, (name, None), samples_only=samples_only, link_names_layer=True
            )

        seed("A", True)
        assert session[LAYER] is False
        seed("C", True)
        assert session[LAYER] is True
        seed("A", True)  # an ordinary visit now — the link was spent on C
        seed("D", False)
        assert session[LAYER] is False


def _words_and_samples_without_fixations(raw_gaze):
    """The demo with the raw-gaze trial's fixations removed: that trial has
    words and samples, and every other trial has fixations."""
    words, fixations = api.load_scanpath_data(
        *sps.load_sample_data(names="canonical"), names="canonical"
    )
    pid, tid = _key(raw_gaze)
    fixations = fixations[
        ~((fixations["participant_id"] == pid) & (fixations["trial_id"] == tid))
    ]
    return words, fixations


def test_the_api_lists_and_draws_a_words_and_samples_trial(raw_gaze):
    words, fixations = _words_and_samples_without_fixations(raw_gaze)
    pid, tid = _key(raw_gaze)
    trials = sps.list_trials(words, fixations, raw_gaze=raw_gaze)
    assert (pid, tid) in set(trials.itertuples(index=False, name=None))
    fig = sps.plot_scanpath(words, fixations, pid, tid, raw_gaze=raw_gaze)
    names = [trace.name for trace in fig.data]
    assert "Raw gaze" in names and "words" in names


def test_list_parts_decides_per_trial(raw_gaze, two_screen_raw_gaze):
    """In a dataset with fixations for other trials, a samples-only trial
    keeps both of its screens headlessly, as it does in the app."""
    words, fixations = api.load_scanpath_data(
        *sps.load_sample_data(names="canonical"), names="canonical"
    )
    samples = two_screen_raw_gaze.assign(
        trial_id="samples_only", unique_trial_id="samples_only"
    )
    pid = str(samples["participant_id"].iloc[0])
    parts = sps.list_screens(words, fixations, pid, "samples_only", raw_gaze=samples)
    assert list(parts["screen_id"]) == ["s1", "s2"]
    second = sps.plot_scanpath(
        words, fixations, pid, "samples_only", raw_gaze=samples, screen="s2"
    )
    assert len(second.data[0].x) == int((samples["screen_id"] == "s2").sum())


def test_no_raw_gaze_without_a_table_warns(tmp_path, capsys):
    cli.main(["render", "--sample", "--no-raw-gaze", "-o", str(tmp_path / "x.html")])
    assert "--no-raw-gaze hides the raw-gaze layer" in capsys.readouterr().err


@pytest.mark.timeout(240)
class TestRound3App(TestScanpathView):
    def test_the_app_lists_the_trial_the_api_lists(self, raw_gaze):
        words, fixations = _words_and_samples_without_fixations(raw_gaze)
        at = self._open(raw_gaze, words=words, fixations=fixations, demo_first=False)
        _, tid = _key(raw_gaze)
        from tests.conftest import picker_trial_id

        options = at.selectbox(key=editor_key(at, "single_trial_id")).options
        assert tid in {picker_trial_id(option) for option in options}

    def test_the_no_fixations_note_is_said_once_per_popover(self, raw_gaze):
        at = self._open(raw_gaze, demo_first=False)
        captions = [c.value for c in at.caption]
        note = [c for c in captions if "This screen has no fixations." in c]
        heat = [c for c in captions if "no fixations and no word boxes" in c]
        # Fixations, Saccades and Filter: one each.
        assert len(note) == 3, note
        assert len(heat) == 1, heat
